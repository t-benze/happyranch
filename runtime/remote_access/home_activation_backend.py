"""Guarded activation composition, mounted by the fixed root helper.

Public lifecycle calls use the fixed helper admission gate. Recovery follows the
Ruling 12/12a verify/publication path, with only the scoped F3 firewall reconciliation
after joined recovery; it never replays activation effects.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import pwd
import stat
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Callable, Iterator

from runtime.remote_access.source_record import _admitted_operation, _check_release
from runtime.remote_access.home_activation import (
    ACTIVATION_PATH, IDENTITY_KEYS, INVITE_CONFIG_PATH, HomeActivationReceipt, HomeActivationStore, _generation,
)
from runtime.remote_access.home_activation_coordinator import ActivationRefused, HomeActivationCoordinator
from runtime.remote_access.home_activation_owner import HomeActivationOwner
from runtime.remote_access.home_activation_prepare import HomeActivationPrepare
from runtime.remote_access.home_activation_recovery import HomeActivationRecovery, RecoveryRefused
from runtime.remote_access.home_activation_txn import HomeActivationTransactionStore
from runtime.remote_access.home_live_config import HomeLiveConfigOwner
from runtime.remote_access.home_observer import HomeObserver
from runtime.remote_access.installer import ManagedInstaller, UNITS
from runtime.remote_access.helper_owner import bootstrap_owner
from runtime.remote_access.helper_lifecycle import log_enable_refusal, log_lifecycle_failure
from runtime.remote_access.helper_generation import PREPARATION_CATEGORIES, GenerationUnavailable
from runtime.remote_access.headscale_service import HeadscaleServiceError
from runtime.remote_access.host_firewall import inspect_ufw
from runtime.remote_access.home_firewall import HomeLANFirewall


class EnablePreparationRefused(Exception):
    """Typed provenance minted only at the actual preparation call."""

    def __init__(self, category: str) -> None:
        self.category = category
        super().__init__('preparation refused')


class _OperationTransactions(HomeActivationTransactionStore):
    """Borrow the SAME held flock for nested calls by this operation's thread.

    Other threads refuse nonblocking; independent objects/processes still hit the
    original directory flock. The unchanged coordinator keeps its lock contexts.
    """

    def __init__(self, *, io: ManagedInstaller) -> None:
        super().__init__(root=io.root, root_owner=io.root_owner)
        self._installer = io
        self._mutex = threading.RLock()
        self._depth = 0
        self._directory: int | None = None

    @contextmanager
    def locked(self) -> Iterator[int]:
        if not self._mutex.acquire(blocking=False):
            raise ActivationRefused()
        try:
            if self._depth:
                if self._directory is None:
                    raise ActivationRefused()
                _check_release()
                yield self._directory
            else:
                with super().locked() as parent, self._installer._borrow_release(parent):
                    self._depth = 1
                    self._directory = parent
                    try:
                        yield parent
                    finally:
                        self._depth = 0
                        self._directory = None
        finally:
            self._mutex.release()


class HomeActivationBackend:
    def __init__(self, *, io: ManagedInstaller | None = None, deadline: float | None = None) -> None:
        self._io = io or ManagedInstaller()
        self._deadline = deadline
        self._transactions = _OperationTransactions(io=self._io)
        self._prepare = HomeActivationPrepare(io=self._io)
        self._prepare._transactions = self._transactions

    def _firewall(self) -> HomeLANFirewall:
        return HomeLANFirewall(self._transactions, deadline=self._deadline)

    def _compose(self, receipt: HomeActivationReceipt, *, defer_policy_expiry: bool = False,
                 allow_due_leaf: bool = False) -> tuple[
            HomeActivationCoordinator, HomeActivationRecovery, HomeObserver]:
        binding = dict(expected_generation=receipt.activation_generation,
                       expected_operation_id=receipt.operation_id)
        config = HomeLiveConfigOwner(io=self._io, **binding)
        owner = HomeActivationOwner(io=self._io, config_owner=config,
                                    defer_policy_expiry=defer_policy_expiry, allow_due_leaf=allow_due_leaf, **binding)
        coordinator = HomeActivationCoordinator(owner=owner, root=self._io.root,
                                                root_owner=self._io.root_owner)
        recovery = HomeActivationRecovery(owner=owner, admin=owner._admin,
            root=self._io.root, root_owner=self._io.root_owner)
        coordinator._transactions = recovery._transactions = self._transactions
        observer = HomeObserver(owner=owner, admin=owner._admin, root=self._io.root)
        return coordinator, recovery, observer

    def enable(self, *, expected_generation: int, authenticated: bool,
               _defer_policy_expiry: bool = False,
               _refresh_staged_policy: bool = False) -> HomeActivationReceipt:
        activation_admitted = False
        try:
            _generation(expected_generation)
            if authenticated is not True or os.geteuid() != 0:
                raise ActivationRefused()
            with self._transactions.locked():
                receipts = self._prepare._receipts
                with receipts._parent(ACTIVATION_PATH) as (parent, check):
                    self._io._headscale_no_pending(parent, "home-activation.json")
                    try:
                        os.stat("home-activation.json", dir_fd=parent, follow_symlinks=False)
                    except FileNotFoundError:
                        exists = False
                    else:
                        exists = True
                    check()
                transaction = self._transactions.read_optional()
                if not exists:
                    if transaction is not None:
                        raise ActivationRefused()
                    self._prepare.prepare(expected_generation=expected_generation, authenticated=authenticated)
                receipt = receipts.read(expected_generation=expected_generation)
                if (receipt.phase not in ("prepared", "activating", "joined")
                        or receipt.local_node_stable_id is not None or receipt.home_endpoint is not None):
                    raise ActivationRefused()
                if transaction is not None:
                    if transaction.matches(receipt):
                        activation_admitted = True
                        coordinator, _, _ = self._compose(receipt)
                        # Ruling 17: retain the actual protected binding.
                        coordinator._pending()
                        coordinator._fail(receipt)
                        raise ActivationRefused("failed_uncertain")
                    # B7's fresh prepared generation reaches the coordinator's
                    # existing first-intent replacement; all other pairs refuse.
                    if not (receipt.phase == "prepared"
                            and transaction.phase == "failed_uncertain"
                            and transaction.activation_generation < receipt.activation_generation
                            and all(getattr(transaction, key) == getattr(receipt, key) for key in IDENTITY_KEYS)
                            and transaction.operation_id != receipt.operation_id):
                        raise ActivationRefused()
                    self._firewall().cleanup()
                if receipt.phase != "prepared":
                    raise ActivationRefused()
                if exists or _refresh_staged_policy:
                    # A prepared retry must publish a fresh envelope, rather
                    # than carry an expired policy into activation. This owner
                    # only validates retained inputs; it performs no effects.
                    inspection, _, _ = self._compose(receipt, defer_policy_expiry=True)
                    if inspection._owner.verify("preflight", receipt) is not True:
                        raise ActivationRefused()
                    self._io._renew_policy_locked(fresh_auth=True)
                    # Discard captured pre-renewal provenance. The actual
                    # coordinator below re-reads it with strict expiry checks.
                coordinator, _, observer = self._compose(receipt, defer_policy_expiry=_defer_policy_expiry)
                activation_admitted = True
                coordinator.run(receipt)
                self._firewall().enable()
                return coordinator.publish_ready(expected_generation=expected_generation, observer=observer)
        except Exception:
            # Includes lost add replies/commits: the durable intent keeps the
            # exact subnet/spec available to cleanup and the next invocation.
            try:
                _generation(expected_generation)
                if activation_admitted and authenticated is True and os.geteuid() == 0:
                    with self._transactions.locked():
                        txn = self._transactions.read_optional()
                        current = self._prepare._receipts.current()
                        if (txn is not None and current is not None and txn.matches(current)
                                and txn.activation_generation == expected_generation):
                            self._firewall().cleanup()
            except Exception as error:
                _log_activation_failure(error)
            raise ActivationRefused() from None

    def recover(self, *, expected_generation: int, expected_operation_id: str,
                fresh_authenticated: bool) -> HomeActivationReceipt:
        try:
            if fresh_authenticated is not True or os.geteuid() != 0:
                raise ActivationRefused()
            with self._transactions.locked():
                receipt = self._prepare._receipts.read(expected_generation=expected_generation)
                if receipt.operation_id != expected_operation_id:
                    raise ActivationRefused()
                _, recovery, observer = self._compose(receipt)
                recovered = recovery.recover(expected_generation=expected_generation,
                    expected_operation_id=expected_operation_id, fresh_authenticated=fresh_authenticated,
                    observation_owner=observer._owner)
                if recovered.phase == 'ready':
                    self._firewall().enable()
                return recovered
        except RecoveryRefused as error:
            if str(error) == 'retry_later':
                raise EnablePreparationRefused('activation-retry-later') from None
            raise ActivationRefused() from None
        except Exception:
            raise ActivationRefused() from None


class HelperLifecycleBackend:
    """Existing bundled root child, selected only by the fixed helper.

    No paths, identities or effect flags come from a D-Bus caller. The helper
    sends its own authenticated UID and previously captured protected snapshot.
    Each child revalidates the snapshot; B6 also checks operation under its flock.
    """

    def __init__(self, io: ManagedInstaller) -> None:
        self.io = io
        self.store = HomeActivationStore(root=io.root, root_owner=io.root_owner)

    def _policy_quiescence(self) -> list[str]:
        from runtime.remote_access.policy_renew_units import SERVICE_NAME, TIMER_NAME
        residue = []
        for name in (TIMER_NAME, SERVICE_NAME):
            keys = ('ActiveState', 'SubState', 'Job')
            if name == SERVICE_NAME:
                keys += ('MainPID', 'ControlPID', 'ControlGroup')
            try:
                props = self.io.manager.show_properties(name, keys)
                if (props.get('ActiveState') not in ('inactive', 'failed')
                        or props.get('SubState') not in ('dead', 'failed') or props.get('Job') != ''
                        or name == SERVICE_NAME and any(props.get(k) != v for k, v in
                            (('MainPID', '0'), ('ControlPID', '0'), ('ControlGroup', '')))):
                    raise ActivationRefused()
            except Exception as error:
                log_lifecycle_failure(error, action='disable', step='policy-quiescence',
                                      item=1 if name == TIMER_NAME else 2)
                residue.append(name + ': quiescence unconfirmed')
        relative = 'etc/systemd/system/happyranch-managed.target.wants'
        try:
            with self.io._publication_parent(relative) as (parent, check):
                try:
                    os.stat(TIMER_NAME, dir_fd=parent, follow_symlinks=False)
                except FileNotFoundError:
                    pass
                else:
                    residue.append('/' + relative + '/' + TIMER_NAME)
                check()
        except FileNotFoundError:
            pass
        except Exception as error:
            log_lifecycle_failure(error, action='disable', step='policy-quiescence')
            residue.append('/' + relative + '/' + TIMER_NAME + ': absence unconfirmed')
        return residue

    def _stop_policy(self) -> list[str]:
        from runtime.remote_access.policy_renew_units import SERVICE_NAME, TIMER_NAME
        residue = []
        timer_owned = False
        for name in (TIMER_NAME, SERVICE_NAME):
            try:
                props = self.io.manager.show_properties(name, ('LoadState', 'FragmentPath', 'DropInPaths'))
                loaded = props.get('LoadState') == 'loaded'
                if (props.get('LoadState') not in ('loaded', 'not-found') or props.get('DropInPaths') != ''
                        or props.get('FragmentPath') != (str(self.io.root / 'usr/lib/systemd/system' / name) if loaded else '')):
                    raise ActivationRefused()
                if name == TIMER_NAME:
                    timer_owned = True
                if loaded:
                    _check_release()
                    self.io.manager.stop(name, timeout=50.0)
            except Exception as error:
                log_lifecycle_failure(error, action='disable', step='policy-stop',
                                      item=1 if name == TIMER_NAME else 2)
                residue.append(name + ': stop unconfirmed')
        if timer_owned:
            try:
                _check_release()
                self.io.manager.disable(TIMER_NAME)
            except Exception as error:
                log_lifecycle_failure(error, action='disable', step='policy-disable')
                residue.append(TIMER_NAME + ': disable unconfirmed')
        return residue + self._policy_quiescence()

    def policy_status(self, uid: int) -> dict:
        """Read-only aggregate for the existing B15 policy dimension."""
        from datetime import datetime, timezone
        from runtime.remote_access import installer
        from runtime.remote_access.policy import PolicyEnvelope, PolicyError, RoutePolicyConsumer
        from runtime.remote_access.policy_renew_units import SERVICE_NAME, TIMER_NAME, fresh_auth_renewal_candidate
        self.capture('RetryPolicyRenewal', uid)
        self.io._service_owner = self.io._account(create=False)
        if self.io._service_owner is None:
            raise ActivationRefused()
        with self.io._publication_parent() as (parent, check):
            self.io._headscale_no_pending(parent, 'install-transaction.json')
            try:
                os.stat('install-transaction.json', dir_fd=parent, follow_symlinks=False)
            except FileNotFoundError:
                pass
            else:
                check()
                return {'policy': 'uncertain'}
            self.io._policy_renewal_pending(parent)
            raw = self.io._read_file(parent, 'policy.json', owner=(self.io.root_owner[0], self.io._service_owner[1]), mode=0o640)
            provision = self.io._read_file(parent, 'provision.json', owner=self.io.root_owner, mode=0o600)
            self.io._validate_install_record('provision.json', provision)
            if self.io._json(provision).get('digests', {}).get('policy.json') != hashlib.sha256(raw).hexdigest():
                raise ActivationRefused()
            check()
        envelope = PolicyEnvelope.model_validate(self.io._json(raw))
        consumer = RoutePolicyConsumer.from_envelope(envelope)
        source = Path(installer.__file__).with_name('route_policy.json')
        with self.io._input_parent(source) as parent:
            shipped = self.io._json(self.io._read_file(parent, source.name, owner=self.io.root_owner))
        now = datetime.now(timezone.utc)
        if fresh_auth_renewal_candidate(envelope, shipped, now=now) is None:
            return {'policy': 'renewal_failed'}
        try:
            consumer.require_current(now)
        except PolicyError:
            return {'policy': 'expired'}
        service = self.io.manager.show_properties(SERVICE_NAME, ('ActiveState', 'SubState', 'Result'))
        timer = self.io.manager.show_properties(TIMER_NAME, ('ActiveState', 'SubState', 'UnitFileState'))
        state = ('renewing' if service.get('ActiveState') in ('active', 'activating') else
                 'current' if service.get('Result') == 'success' and timer == dict(
                     ActiveState='active', SubState='waiting', UnitFileState='enabled') else 'renewal_failed')
        return {'policy': state}

    def setup_status(self, uid: int) -> dict:
        """Display only: no generation token, mutation admission or repair."""
        receipt = self.store.current()
        if receipt is None:
            captured = json.loads(self.capture('Enable', uid))
            return {'setup': 'prepared_no_receipt' if captured['prestate'] == 'prepared' else 'off'}
        if receipt.release_uid != uid:
            raise ActivationRefused()
        if receipt.phase != 'ready':
            return {'setup': 'failed_uncertain' if receipt.phase == 'failed_uncertain' else 'setup_unverified'}
        preparing = self.io._headscale_preparing
        try:
            self.io._service_owner = self.io._account(create=False)
            self.io._headscale_owner = self.io._headscale_shape()
            self.io._headscale_preparing = True
            if self.io._headscale_publication() is None:
                return {'setup': 'partial_cleanup'}
            # Keep ordinary inventory's closed state set, including on Status.
            if self.io.inventory().state != 'owned-activated':
                return {'setup': 'setup_unverified'}
            for name in ('happyranch-headscale.service', UNITS[2], UNITS[3], UNITS[0], UNITS[1]):
                if self.io.manager.show_properties(name, ('ActiveState',)).get('ActiveState') != 'active':
                    return {'setup': 'runtime_unavailable'}
            if self.policy_status(uid)['policy'] not in ('current', 'renewing'):
                return {'setup': 'renewal_failed'}
            return {'setup': 'ready'}
        except FileNotFoundError:
            return {'setup': 'partial_cleanup'}
        except Exception:
            return {'setup': 'setup_unverified'}
        finally:
            self.io._headscale_preparing = preparing

    def address_status(self, uid: int) -> dict:
        """Read-only comparison using the installer's publication and LAN rules.

        No capture, token input, transaction, service effect or publication.
        Missing publication supplies no fact; refused reads fail closed.
        """
        from runtime.remote_access import headscale_service, home_headscale
        owner = self.io._headscale_owner
        try:
            from runtime.remote_access.home_address_refresh import _address_recovery_status
            recovery = _address_recovery_status(self.io, uid)
            if recovery is not None:
                return {'address': recovery}
            receipt = self.store.current()
            if receipt is not None and receipt.release_uid != uid:
                raise ActivationRefused()
            self.io._headscale_owner = self.io._headscale_shape()
            with self.io._home_preparation_custody():
                publication = self.io._headscale_publication()
            if publication is None:
                return {'address': 'unknown'}
            current = home_headscale.select_lan_dial_ip(*headscale_service.collect_lan_inventory())
            return {'address': 'current' if current == publication['dial_ip'] else 'changed'}
        except Exception:
            return {'address': 'failed'}
        finally:
            self.io._headscale_owner = owner

    def replacement_status(self) -> dict:
        """Read-only offer predicate; admission still captures its own inventory.

        Do not use capture('Enable'): its preparation custody is unnecessary
        here. Receipt presence refuses before inspecting installer generations.
        replacement_inventory neither reads the release token nor stops/writes.
        """
        if self.store.current() is not None:
            return {'can_replace_failed': False}
        candidate = self.io.replacement_inventory()
        return {'can_replace_failed': (
            candidate.installation.state == 'known-failed-or-partial'
            and (candidate.journal_generation or candidate.inventory_generation) is not None)}

    def capture(self, method: str, uid: int) -> str:
        with self.store._parent(ACTIVATION_PATH) as (parent, check):
            epoch = self.io._release_epoch(parent)
            identity = os.fstat(parent)
            check()
        if method == 'RefreshHomeAddress':
            from runtime.remote_access.home_address_refresh import HomeAddressRefresh
            return HomeAddressRefresh.capture(self.io, uid)
        from runtime.remote_access.home_address_refresh import refuse_unsettled, read_record
        refuse_unsettled(self.io)
        if method in ('IssueInvite', 'CancelInvite', 'RecoverInvite'):
            if self.store.current() is None:
                # Absence alone is not a clean/off proof. Reuse strict
                # retained staging recognition before refusing any invite.
                self.capture('Enable', uid)
                raise GenerationUnavailable('not_applicable')
            if method == 'IssueInvite':
                from runtime.remote_access.home_refresh_fence import CeremonyFence
                CeremonyFence(root=self.io.root, root_owner=self.io.root_owner).require_open()
            from runtime.remote_access.helper_invite_backend import HelperInviteBackend
            return HelperInviteBackend(self.io).capture(uid)
        try:
            refresh_record = read_record(self.io)
        except FileNotFoundError:
            refresh_record = None  # Ordinary first Enable before its protected parent exists.
        if refresh_record is not None:
            from runtime.remote_access.home_refresh_fence import require_inventory
            require_inventory(self.io)
        receipt = self.store.current()
        activation = None
        generation = None
        replacement = None
        configuration = None
        prestate = None
        inventory = None
        if receipt is not None:
            if receipt.release_uid != uid:
                raise ActivationRefused()
            if method in ('Enable', 'Disable') and receipt.phase == 'ready':
                # Read-only refusal classification. This never admits old state
                # into inventory, stop, cleanup, reconnect or trust paths.
                from runtime.remote_access.home_headscale import LEGACY_HOME_CONTROL_URL
                service = self.io._account(create=False)
                if service is not None:
                    try:
                        with self.io._publication_parent() as (parent, check):
                            sidecar = self.io._json(self.io._read_file(parent, 'sidecar.json',
                                owner=(self.io.root_owner[0], service[1]), mode=0o640))
                            check()
                    except FileNotFoundError:
                        # B6 may already have removed this member. Absence is
                        # no legacy match; the existing lifecycle checks below
                        # still decide whether partial cleanup can continue.
                        sidecar = {}
                    if sidecar.get('ControlURL') == LEGACY_HOME_CONTROL_URL:
                        raise GenerationUnavailable('turn_off_then_on')
            if method == 'Enable' and receipt.phase == 'ready':
                # B6 can retain this receipt after partial cleanup. Reuse the
                # existing strict publication verifier before prompting again.
                preparing = self.io._headscale_preparing
                try:
                    self.io._service_owner = self.io._account(create=False)
                    self.io._headscale_owner = self.io._headscale_shape()
                    self.io._headscale_preparing = True
                    if self.io._headscale_publication() is None:
                        raise ActivationRefused()
                finally:
                    self.io._headscale_preparing = preparing
            activation = dict(generation=receipt.activation_generation, operation=receipt.operation_id,
                              home_id=receipt.home_id, control_plane_id=receipt.control_plane_id,
                              connector_id=receipt.connector_id)
            generation = receipt.activation_generation
        elif method == 'Enable':
            from runtime.remote_access.invite_issuer import HomeInviteConfigRecord
            try:
                with self.io._publication_parent() as (parent, check):
                    with self.store._record(INVITE_CONFIG_PATH, allow_absent=True) as data:
                        config = None if data is None else HomeInviteConfigRecord.parse(data)
                        configuration = None if data is None else hashlib.sha256(data).hexdigest()
                    check()
            except FileNotFoundError:
                # Prove the entire config directory is safely absent. Missing
                # parents inside a present generation never mean clean.
                with self.io._publication_parent('etc') as (parent, check):
                    self.io._refuse_provision_entry(parent, 'happyranch')
                    check()
                config = None
            if config is not None:
                if config.release_uid != uid:
                    raise ActivationRefused()
                prestate = 'prepared'
            else:
                candidate = self.io.inventory()
                if candidate.state == 'clean':
                    self.io._home_staging_residue(clean=True)
                    prestate = 'clean'
                else:
                    if candidate.state == 'known-failed-or-partial':
                        raise ActivationRefused()
                    with self.io._publication_parent() as (parent, check):
                        raw = self.io._json(self.io._read_file(parent, 'sidecar.json',
                            owner=(self.io.root_owner[0], self.io._account(create=False)[1]), mode=0o640))
                        check()
                    candidate = self.io._home_staged_inventory(post_disable='home_binding' in raw)
                    if self.io._check_release_record()['uid'] != uid:
                        raise ActivationRefused()
                    prestate = candidate.detail
                with self.io._home_preparation_custody():
                    inventory = hashlib.sha256(json.dumps(dict(
                        source_epoch=(identity.st_dev, identity.st_ino, epoch),
                        inventory=self.io._replacement_snapshot(),
                        headscale=self.io._headscale_publication(), issuer=self.io._issuer_receipt()),
                        sort_keys=True, separators=(',', ':')).encode()).hexdigest()
            generation = 0
        if method == 'ReplaceFailed':
            if receipt is not None:
                # Home activation has its own recovery; it is never an installer
                # replacement candidate. This refuses before admission/effects.
                raise GenerationUnavailable('not_applicable')
            candidate = self.io.replacement_inventory()
            replacement = candidate.journal_generation or candidate.inventory_generation
            if candidate.installation.state != 'known-failed-or-partial':
                if candidate.installation.state in ('clean', 'modern', 'owned', 'owned-activated', 'healthy-manual'):
                    raise GenerationUnavailable('not_applicable')
                # Exact prepared home staging may be deliberately rejected by
                # the installer replacement inventory. The existing Enable
                # capture can recognize it without executing anything.
                self.capture('Enable', uid)
                raise GenerationUnavailable('not_applicable')
            if replacement is None:
                raise GenerationUnavailable('inventory')
        if method == 'Disable' and receipt is None:
            # Prove recognized absence/preparation through the existing strict
            # capture. Unsafe leftovers retain their own refusal category.
            self.capture('Enable', uid)
            raise GenerationUnavailable('not_applicable')
        result = dict(uid=uid, activation=activation, generation=generation,
                      replacement=replacement, configuration=configuration)
        if method == 'Enable' and receipt is None:
            result.update(prestate=prestate, inventory=inventory)
        return json.dumps(result, sort_keys=True, separators=(',', ':'))

    def _enable_staging(self, uid: int, prestate: str, directory: int, deadline: float | None) -> None:
        def check() -> None:
            _check_release()
            if deadline is None or not time.monotonic() < deadline:
                raise ActivationRefused()

        check()
        owner = bootstrap_owner(uid)
        rows = [row for row in pwd.getpwall() if row.pw_uid == owner.uid]
        if owner.uid != uid or len(rows) != 1:
            raise ActivationRefused()
        check()
        if prestate == 'clean':
            self.io.provision(release_user=rows[0].pw_name, data_home=owner.data_home)
        else:
            release = self.io._check_release_record()
            if (release['uid'], release['user'], Path(release['data_home'])) != (
                    uid, rows[0].pw_name, owner.data_home):
                raise ActivationRefused()
        check()
        try:
            self.io.prepare_headscale()
        except HeadscaleServiceError as error:
            if type(error.category) is str and error.category in PREPARATION_CATEGORIES:
                raise EnablePreparationRefused(error.category) from None
            raise
        check()
        self.io.publish_home_units(_activation_directory=directory)
        check()
        self.io.publish_invite_config(_activation_directory=directory)
        check()

    def _recorded_firewall(self, uid: int, result: dict, *, live_timeout: float | None = None) -> dict:
        try:
            if self.store.current() is not None and self.store.current().release_uid == uid:
                ports = HomeLANFirewall(HomeActivationTransactionStore(
                    root=self.io.root, root_owner=self.io.root_owner)).status(
                        timeout=.001 if live_timeout is None else live_timeout, live=live_timeout is not None)
                if ports is not None:
                    result['ports'] = ports
                    if live_timeout is not None and any(state in ('unverified', 'blocked_by_existing')
                                                        for state in ports.values()):
                        result['firewall'] = 'unverified'
        except Exception:
            pass  # Missing F3 evidence never erases setup or the F2 advice.
        return result

    def dispatch(self, method: str, uid: int, step: str, expected: str | None, *,
                 revoke_succeeded: bool = False, deadline: float | None = None,
                 before_commit: Callable[[], None] | None = None) -> dict:
        with self.store._parent(ACTIVATION_PATH) as (_, check):
            check()
        if method not in ('Enable', 'ReplaceFailed', 'Disable', 'RetryPolicyRenewal', 'RefreshHomeAddress') or type(uid) is not int or uid < 1000:
            raise ActivationRefused()
        if type(revoke_succeeded) is not bool or (revoke_succeeded and (method, step) != ('Disable', 'cleanup')):
            raise ActivationRefused()
        if step == 'capture':
            if expected is not None:
                raise ActivationRefused()
            return {'snapshot': self.capture(method, uid)}
        if method == 'RefreshHomeAddress' and step == 'settlement' and expected is None:
            from runtime.remote_access.home_address_refresh import original_settled
            return {'settled': original_settled(self.io, uid)}
        if method == 'ReplaceFailed' and step == 'status' and expected is None:
            return self.replacement_status()
        if method == 'RetryPolicyRenewal' and step == 'status' and expected is None:
            return self.policy_status(uid)
        if method == 'Enable' and step == 'address' and expected is None:
            return self.address_status(uid)
        if method == 'Enable' and step == 'firewall' and expected is None:
            remaining = 2.0 if deadline is None else deadline - time.monotonic()
            try:
                receipt = self.store.current()
            except Exception:
                receipt = None  # Unknown custody supplies no address-scoped evidence.
            dial_ip = receipt.dial_ip if receipt is not None and receipt.release_uid == uid else None
            result = {'firewall': inspect_ufw(timeout=min(1.0, remaining / 2), dial_ip=dial_ip)}
            remaining = 1.0 if deadline is None else deadline - time.monotonic()
            return self._recorded_firewall(uid, result,
                live_timeout=min(1.0, remaining / 2) if remaining > .1 else None)
        if method == 'Enable' and step == 'status' and expected is None:
            # Reuse this already-required child: late optional advice can run
            # out of time without losing the protected journal's effects.
            return self._recorded_firewall(uid, self.setup_status(uid))
        if type(expected) is not str or self.capture(method, uid) != expected:
            raise ActivationRefused()
        if method == 'RefreshHomeAddress' and step == 'refresh':
            if deadline is None or before_commit is None:
                raise ActivationRefused()
            from runtime.remote_access.home_address_refresh import HomeAddressRefresh
            return HomeAddressRefresh(self.io, deadline=deadline, before_commit=before_commit).run(uid, expected)
        if method == 'RetryPolicyRenewal' and step == 'renew':
            if deadline is None or before_commit is None or time.monotonic() >= deadline:
                raise ActivationRefused()
            before_commit()
            # Public entry holds the existing flock across P1 recovery/publication.
            def before_renew() -> None:
                if self.capture(method, uid) != expected:
                    raise ActivationRefused()
                before_commit()
            self.io.renew_policy(fresh_auth=True, _before_renew=before_renew)
            if self.capture(method, uid) != expected:
                raise ActivationRefused()
            before_commit()
            return {'outcome': 'complete'}
        snapshot = json.loads(expected)
        if method == 'Disable' and step == 'cleanup':
            cleanup_backend = HomeActivationBackend(io=self.io, deadline=deadline)
            with self.io._release_operation() as directory:
                if directory is None or self.capture(method, uid) != expected:
                    raise ActivationRefused()
                residue = self._policy_quiescence()
                if residue:
                    return {'outcome': 'partial_cleanup', 'residue': residue}
                if self.store.current() is None:
                    raise ActivationRefused()
                # The short-lived firewall owner also lends this description to UFW.
                cleanup_backend._transactions._directory = directory
                try:
                    cleanup_backend._firewall().cleanup()
                finally:
                    cleanup_backend._transactions._directory = None
                result = self.io.cleanup_headscale(expected_release_uid=uid,
                    expected_home_id=snapshot['activation']['home_id'],
                    expected_control_plane_id=snapshot['activation']['control_plane_id'],
                    expected_connector_id=snapshot['activation']['connector_id'], expected_generation=snapshot['generation'],
                    expected_operation_id=snapshot['activation']['operation'], revoke_succeeded=revoke_succeeded)
            if result.get('state') == 'partial_cleanup':
                return {'outcome': 'partial_cleanup', 'residue': ['owned units: reset unconfirmed']}
            if result.get('state') != 'removed':
                raise ActivationRefused()
            return {'outcome': 'off', 'residue': []}
        backend = HomeActivationBackend(io=self.io, deadline=deadline)
        with backend._transactions.locked() as directory:
            from runtime.remote_access.home_address_refresh import refuse_unsettled, _refresh_pending
            refuse_unsettled(self.io)
            if self.capture(method, uid) != expected:
                raise ActivationRefused()
            _refresh_pending(self.io, retire=True)
            if method == 'Enable' and step == 'enable':
                from runtime.remote_access.policy_renew_units import SERVICE_NAME, render_previous_service, render_service
                from runtime.remote_access.home_unit_publication import publish_home_unit
                def require_upgrade() -> None:
                    if self.capture(method, uid) != expected:
                        raise ActivationRefused()
                    if deadline is not None and time.monotonic() >= deadline:
                        raise ActivationRefused()
                    upgrade_receipt = self.store.current()
                    if upgrade_receipt is not None:
                        from runtime.remote_access.home_activation_owner import HomeTokenSourceVerifier
                        HomeTokenSourceVerifier(self.io).require(upgrade_receipt)
                    props = self.io.manager.show_properties(SERVICE_NAME, (
                        'FragmentPath', 'DropInPaths', 'NeedDaemonReload', 'LoadState'))
                    if props != dict(FragmentPath=str(self.io.root / 'usr/lib/systemd/system' / SERVICE_NAME),
                                     DropInPaths='', NeedDaemonReload='no', LoadState='loaded'):
                        raise ActivationRefused()
                # Authenticated helper child, same captured G/O and held flock.
                # Republish only the one exact previous product rendering.
                with self.io._publication_parent('usr/lib/systemd/system') as (parent, check):
                    previous = self.io._read_file(parent, SERVICE_NAME, owner=self.io.root_owner, mode=0o644)
                    check()
                if previous != render_service().encode():
                    publish_home_unit(self.io, SERVICE_NAME, legacy=render_previous_service().encode(),
                                      home=render_service().encode(), require=require_upgrade)
                    _check_release()
                    self.io.manager.daemon_reload()
                current = self.store.current()
                if current is not None and current.phase == 'ready':
                    # Ordinary boot-equivalent start, never activation replay.
                    coordinator, _, _ = backend._compose(current)
                    try:
                        from runtime.remote_access.home_admission import HomeProfileAdmission
                        from runtime.remote_access.policy_renew_units import TIMER_NAME
                        def require_ready() -> None:
                            if (deadline is None or time.monotonic() >= deadline
                                    or self.capture(method, uid) != expected
                                    or HomeProfileAdmission(self.io).require(ordinary=True).receipt != current):
                                raise ActivationRefused()
                            if time.monotonic() >= deadline:
                                raise ActivationRefused()

                        require_ready()
                        if self.io.inventory().state != 'owned-activated':
                            raise ActivationRefused()
                        units = coordinator._owner._managed_fragments(require_home=True)
                        from runtime.remote_access.installer import managed_units, previous_connector_unit
                        with self.io._publication_parent() as (parent, check):
                            connector = self.io._json(self.io._read_file(parent, 'connector.json',
                                owner=(self.io.root_owner[0], self.io._service_owner[1]), mode=0o640))
                            check()
                        current_unit = managed_units(self.io.layout, connector_config=connector)[UNITS[0]]
                        if units[UNITS[0]] != current_unit:
                            publish_home_unit(self.io, UNITS[0], legacy=previous_connector_unit(current_unit).encode(),
                                              home=current_unit.encode(), require=require_ready)
                            _check_release()
                            self.io.manager.daemon_reload()
                            require_ready()
                            coordinator._owner._managed_fragments(require_home=True)
                        # Restore the exact Wants link before starting the target.
                        relative = 'etc/systemd/system/happyranch-managed.target.wants'
                        with self.io._publication_parent(relative) as (parent, check):
                            try:
                                info = os.stat(TIMER_NAME, dir_fd=parent, follow_symlinks=False)
                            except FileNotFoundError:
                                require_ready()
                                _check_release()
                                self.io.manager.enable(TIMER_NAME)
                                info = os.stat(TIMER_NAME, dir_fd=parent, follow_symlinks=False)
                            if (not stat.S_ISLNK(info.st_mode) or info.st_nlink != 1
                                    or (info.st_uid, info.st_gid) != self.io.root_owner
                                    or os.readlink(TIMER_NAME, dir_fd=parent) not in (
                                        '../' + TIMER_NAME, '/usr/lib/systemd/system/' + TIMER_NAME,
                                        str(self.io.root / 'usr/lib/systemd/system' / TIMER_NAME))):
                                raise ActivationRefused()
                            check()
                        def require_reset() -> None:
                            require_ready()
                            coordinator._owner._managed_fragments(require_home=True)
                        self.io._reset_failed_home_units(require=require_reset)
                        self.io._reset_failed_headscale_unit(require=require_reset, removed=False)
                        for name in ('happyranch-headscale.service', UNITS[2], UNITS[3], UNITS[0], UNITS[1]):
                            require_ready()
                            if self.io.manager.show_properties(name, ('ActiveState',)).get('ActiveState') != 'active':
                                # Missing enablement after a partial Disable is not
                                # boot-equivalent; do not reopen that admission.
                                from runtime.remote_access.home_activation import OWNED_LINK, OWNED_LINK_TARGET
                                link_name = name if name == 'happyranch-headscale.service' else UNITS[2]
                                link = (Path(OWNED_LINK) if name == 'happyranch-headscale.service' else
                                        Path('/etc/systemd/system/multi-user.target.wants') / link_name)
                                with self.io._publication_parent(str(link.parent).lstrip('/')) as (parent, check):
                                    target = os.readlink(link_name, dir_fd=parent)
                                    allowed = {OWNED_LINK_TARGET} if name == 'happyranch-headscale.service' else {
                                        '../' + link_name, str(self.io.root / 'etc/systemd/system' / link_name)}
                                    if target not in allowed:
                                        raise ActivationRefused()
                                    check()
                                _check_release()
                                self.io.manager.start(name, timeout=45 if name.endswith('headscale.service') else 250)
                        if coordinator._owner.verify('joined', current) is not True:
                            raise ActivationRefused()
                        # Enabling a timer does not start it on an active target.
                        require_ready()
                        coordinator._owner._managed_fragments(require_home=True)
                        keys = ('ActiveState', 'SubState', 'UnitFileState')
                        active = dict(ActiveState='active', SubState='waiting', UnitFileState='enabled')
                        def timer_active() -> bool:
                            timer = self.io.manager.show_properties(TIMER_NAME, keys)
                            if timer == active:
                                return True
                            # The verified oneshot can be waiting for our flock.
                            # Never wait for it while Enable still holds that lock.
                            return (timer == dict(active, SubState='running')
                                and self.io.manager.show_properties(SERVICE_NAME,
                                    ('ActiveState', 'SubState', 'Result')) == dict(
                                        ActiveState='activating', SubState='start', Result='success'))

                        if not timer_active():
                            require_ready()
                            _check_release()
                            self.io.manager.start(TIMER_NAME)
                        require_ready()
                        if not timer_active():
                            raise ActivationRefused()
                        backend._firewall().enable()
                    except Exception:
                        raise EnablePreparationRefused('ready-restart-failed-turn-off') from None
                elif current is not None and current.phase == 'failed_uncertain':
                    transaction = backend._transactions.read_optional()
                    if (transaction is None or not transaction.matches(current)
                            or not (transaction.phase == 'failed_uncertain'
                                    or (transaction.phase == 'joined'
                                        and transaction.recovery_observation is not None))):
                        raise ActivationRefused()
                    current = backend.recover(expected_generation=snapshot['generation'],
                        expected_operation_id=snapshot['activation']['operation'], fresh_authenticated=True)
                else:
                    if current is None and snapshot.get('prestate') != 'prepared':
                        self._enable_staging(uid, snapshot['prestate'], directory, deadline)
                    if deadline is not None and time.monotonic() >= deadline:
                        raise ActivationRefused()
                    current = backend.enable(expected_generation=snapshot['generation'], authenticated=True,
                        _defer_policy_expiry=current is None and snapshot.get('prestate') in ('staged-inert', 'post-disable'),
                        _refresh_staged_policy=current is None and snapshot.get('prestate') == 'prepared')
                if deadline is not None and time.monotonic() >= deadline:
                    raise ActivationRefused()
                return {'outcome': current.phase, 'residue': []}
            if method == 'ReplaceFailed' and step == 'replace':
                self.io.begin_replacement(expected_release_uid=uid,
                                          expected_generation=snapshot['replacement'])
                return {'outcome': 'off', 'residue': []}
            if method == 'Disable' and step == 'stop':
                residue = self._stop_policy()
                try:
                    self.io._service_owner = self.io._account(create=False)
                    with self.io._publication_parent() as (parent, check):
                        self.io._headscale_no_pending(parent, 'install-transaction.json')
                        try:
                            transaction = self.io._read_file(parent, 'install-transaction.json', owner=self.io.root_owner, mode=0o600)
                        except FileNotFoundError:
                            transaction = None
                        check()
                    if transaction is not None:
                        self.io._recover_policy_renewal(transaction)
                except Exception as error:
                    log_lifecycle_failure(error, action='disable', step='policy-journal')
                    residue.append('/etc/happyranch/install-transaction.json')
                # Renewal residue vetoes B6, never the independently owned
                # remote-unit safety stop (including after failed revocation).
                try:
                    self.io.stop_and_confirm(disabling=True)
                except Exception as error:
                    log_lifecycle_failure(error, action='disable', step='owned-stop')
                    residue.append('owned remote units: stop unconfirmed')
                try:
                    from runtime.remote_access import headscale_service
                    from runtime.remote_access.home_unit_gate import HomeUnitGate
                    receipt = self.store.current()
                    gate = HomeUnitGate(expected_release_uid=uid, expected_home_id=receipt.home_id,
                        expected_control_plane_id=receipt.control_plane_id, expected_connector_id=receipt.connector_id,
                        expected_generation=receipt.activation_generation, root=self.io.root, root_owner=self.io.root_owner)
                    gate.inspect()
                    account = self.io._headscale_receipt()
                    self.io._headscale_cleanup_identity(account)
                    if self.io._headscale_owner is None:
                        raise ActivationRefused()
                    name = headscale_service.UNIT
                    props = self.io.manager.show_properties(name, ('LoadState', 'FragmentPath', 'DropInPaths'))
                    loaded = props.get('LoadState') == 'loaded'
                    if (props.get('LoadState') not in ('loaded', 'not-found') or props.get('DropInPaths') != ''
                            or props.get('FragmentPath') != (str(self.io.root / 'etc/systemd/system' / name) if loaded else '')):
                        raise ActivationRefused()
                    if loaded:
                        _check_release()
                        self.io.manager.stop(name, timeout=50.0)
                    self.io._headscale_stopped()
                except Exception as error:
                    log_lifecycle_failure(error, action='disable', step='headscale-stop')
                    residue.append('happyranch-headscale.service: stop unconfirmed')
                try:
                    # B6 owns its receipted Headscale link. Disable the other exact
                    # recognized remote units here, only after native stop proof.
                    for name in (UNITS[2], UNITS[0], UNITS[1], UNITS[3]):
                        if self.io.inventory().state not in ('owned', 'owned-activated'):
                            raise ActivationRefused()
                        self.io._confirm_quiescent()
                        if self.io.manager.show_properties(name, ('LoadState',)).get('LoadState') != 'not-found':
                            _check_release()
                            self.io.manager.disable(name)
                    self.io._confirm_quiescent()
                    self.io._headscale_stopped()
                except Exception as error:
                    log_lifecycle_failure(error, action='disable', step='owned-disable')
                    residue.append('owned remote units: quiescence unconfirmed')
                residue.extend(self._policy_quiescence())
                if residue:
                    return {'outcome': 'partial_cleanup', 'residue': residue}
                return {'outcome': 'in_progress', 'residue': []}
        raise ActivationRefused()


def _log_activation_failure(error: Exception) -> None:
    """Keep only the class and innermost shipped source location in local syslog."""
    try:
        import re
        import syslog

        # Closed product wrappers retain the original failure as context even
        # when suppressing its text. Project one cause, without formatting it.
        seen = {id(error)}
        for _ in range(8):
            cause = error.__cause__
            if cause is None and error.__suppress_context__:
                cause = error.__context__
            if cause is None or id(cause) in seen:
                break
            seen.add(id(cause))
            error = cause
        root = Path(__file__).parent.parent
        source, stage = None, 'unverified'
        stages = {'_account': 'account', 'prepare_headscale': 'headscale-preparation',
            'publish_home_units': 'unit-publication', 'publish_invite_config': 'invite-publication',
            '_check_directory': 'custody', '_read_file': 'custody', '_record': 'custody',
            '_managed_fragments': 'unit-inventory', 'renew_policy': 'policy-renewal',
            '_renew_policy_locked': 'policy-renewal', 'recover': 'recovery', 'verify': 'verification',
            'perform': 'activation-effect', 'start': 'unit-start', 'enable': 'enable'}
        trace = error.__traceback__
        while trace is not None:
            try:
                relative = Path(trace.tb_frame.f_code.co_filename).relative_to(root)
            except ValueError:
                pass
            else:
                # Only source-relative identifiers; never an absolute/user path.
                path = f'runtime/{relative.as_posix()}'
                if (len(path) <= 160 and
                        re.fullmatch(r'(?:[a-z_][a-z0-9_]*/)*[a-z_][a-z0-9_]*\.py', relative.as_posix())):
                    source = f'{path}:{trace.tb_lineno}'
                    stage = stages.get(trace.tb_frame.f_code.co_name, stage)
            trace = trace.tb_next
        name = type(error).__name__
        name = name if re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]{0,63}', name) else 'Exception'
        if source is not None:
            syslog.syslog(syslog.LOG_WARNING,
                f'remote-access-activation-failure exception={name} source={source} step=enable stage={stage}')
    except Exception:
        pass  # Diagnostic loss preserves the original closed failure.


def helper_main() -> int:
    """Closed private input from the fixed helper; never an operator CLI."""
    request, deadline = None, None
    try:
        if len(sys.argv) != 1 or os.geteuid() != 0:
            raise ActivationRefused()
        raw = sys.stdin.buffer.readline(4097)
        if len(raw) > 4096:
            raise ActivationRefused()
        request = json.loads(raw)
        if type(request) is not dict:
            raise ActivationRefused()
        fields = {'method', 'uid', 'step', 'expected', 'deadline'}
        if (request.get('method'), request.get('step')) == ('Disable', 'cleanup'):
            fields.add('revoke_succeeded')
        if set(request) != fields:
            raise ActivationRefused()
        deadline = request.pop('deadline')
        if type(deadline) not in (int, float) or not math.isfinite(deadline) or deadline <= time.monotonic():
            raise ActivationRefused()
        # Existing command runner; every root/systemd step gets the ORIGINAL remainder.
        from runtime.remote_access.service_manager import SystemdServiceManager, _default_run
        def run(argv: list[str], timeout: float = 10.0, **kwargs: object) -> tuple[int, str]:
            if getattr(io, '_home_refresh_read_only', False):
                # Post-deadline custody has no effect authority. Only exact
                # owned-unit property reads can prove a PID-1 job settled.
                from runtime.remote_access.home_address_refresh import run_native, _UNITS
                if (len(argv) < 3 or argv[:2] != ['systemctl', 'show']
                        or argv[2] not in _UNITS or kwargs
                        or any(not arg.startswith('--property=') for arg in argv[3:])):
                    raise ActivationRefused()
                return run_native(argv, timeout=min(timeout, 5.0), deadline=time.monotonic() + 5.0,
                    custody_fd=io._home_refresh_custody_fd)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise ActivationRefused()
            # The fixed child has an empty environment: Python's default
            # executable search omits /usr/sbin on Debian/Ubuntu.
            if argv[0] in ('useradd', 'userdel', 'groupdel'):
                argv = ['/usr/sbin/' + argv[0], *argv[1:]]
            if request.get('method') == 'RefreshHomeAddress' and request.get('step') == 'refresh':
                from runtime.remote_access.home_address_refresh import run_native
                return run_native(argv, timeout=min(timeout, remaining), deadline=deadline,
                    custody_fd=getattr(io, '_home_refresh_custody_fd', None), **kwargs)
            return _default_run(argv, timeout=min(timeout, remaining), **kwargs)
        manager = SystemdServiceManager(system=True, run=run)
        io = ManagedInstaller(layout='deb', manager=manager, run=run)
        with _admitted_operation(request):
            if request['method'] == 'RefreshHomeAddress' and request['step'] == 'refresh':
                from runtime.remote_access.home_address_refresh import hold_refresh
                from runtime.remote_access.helper_invite import confirm
                def refresh() -> int:
                    result = HelperLifecycleBackend(io).dispatch(**request, deadline=deadline,
                        before_commit=lambda: confirm(deadline))
                    if time.monotonic() >= deadline:
                        raise ActivationRefused()
                    print(json.dumps(result, sort_keys=True, separators=(',', ':')), flush=True)
                    return 0
                return hold_refresh(io, deadline, refresh)
            if request['method'] in ('IssueInvite', 'CancelInvite', 'RecoverInvite'):
                from runtime.remote_access.helper_invite import confirm
                from runtime.remote_access.helper_invite_backend import HelperInviteBackend
                result = HelperInviteBackend(io).dispatch(**request, deadline=deadline,
                                                          before_commit=lambda: confirm(deadline))
            elif request['method'] == 'RetryPolicyRenewal':
                from runtime.remote_access.helper_invite import confirm
                result = HelperLifecycleBackend(io).dispatch(**request, deadline=deadline,
                    before_commit=lambda: confirm(deadline))
            else:
                result = HelperLifecycleBackend(io).dispatch(**request, deadline=deadline)
            if time.monotonic() >= deadline:
                raise ActivationRefused()
            print(json.dumps(result, sort_keys=True, separators=(',', ':')))
            return 0
    except Exception as error:
        if (type(request) is dict and request.get('method') in ('Disable', 'ReplaceFailed')
                and request.get('step') in ('capture', 'stop', 'cleanup', 'replace')):
            log_lifecycle_failure(error, action='disable' if request['method'] == 'Disable' else 'replace-failed',
                                  step=request['step'])
        if (type(request) is dict and request.get('method') in (
                'Enable', 'Disable', 'ReplaceFailed', 'IssueInvite', 'CancelInvite', 'RecoverInvite', 'RefreshHomeAddress')
                and request.get('step') == 'capture'):
            if request['method'] == 'Enable':
                log_enable_refusal(error, child=True)
            from runtime.remote_access.helper_generation import host_state_category
            print(json.dumps({'refusal': host_state_category(error)}))
        elif (type(request) is dict and request.get('method') == 'Enable'
                and request.get('step') == 'enable'):
            _log_activation_failure(error)
            if (type(error) is EnablePreparationRefused and deadline is not None
                    and time.monotonic() < deadline and type(error.category) is str
                    and error.category in PREPARATION_CATEGORIES):
                print(json.dumps({'preparationFailure': error.category}, separators=(',', ':')))
            else:
                if deadline is not None and time.monotonic() < deadline:
                    print('{"preparationFailure":"activation-unverified"}')
        return 1  # No raw paths, keys, credentials or exception text leave this child.


if __name__ == '__main__':
    raise SystemExit(helper_main())
