"""Supported-DIY local pairing ceremony engine (THR-097 Unit 3A).

The customer-owned-network (DIY) lane pairs a client device to a home through
an EXPLICIT LOCAL ceremony, matching the inherited THR-034 wire contract the
signed macOS ``ClientBridge`` already speaks:

1. **Issue** — the home operator runs ``pair --device <name>``; the engine
   mints a SHORT-LIVED, SINGLE-USE pairing code (8 alphanumeric chars, like
   the legacy Swift ``RealPairingStore``) and persists only its sha256 digest.
2. **Redeem** — the away client sends ``POST /pair`` with the code in the
   body (the THR-034 contract). On success the engine consumes the code and
   issues a per-device ``hrpair_<hex>`` credential, persisting only its
   digest and recording a ``DeviceAuthorization`` at a MONOTONIC epoch.
   Re-pairing the same device mints a NEW credential at a HIGHER epoch —
   the old authority is invalidated (its digest is replaced and epoch
   rollback is rejected). An expired, consumed, or unknown code denies
   identically (no credential-existence oracle).
3. **Enforce** — every subsequent request presents
   ``X-HappyRanch-Device-Credential``; :class:`PairingCredentialVerifier`
   (a production :class:`DeviceProofVerifier` for the DIY lane) checks the
   digest against the current trust state. Absent / unknown / revoked /
   expired / removed credentials ALL deny with the identical category —
   the connector never reveals whether a device exists.
4. **Revoke / remove / recover** — ``revoke`` (one device or all) closes
   live streams through the authoritative ``RevocationCoordinator`` and
   persists the monotonic revocation epoch (survives restart);
   ``remove_device`` REVOKES FIRST (live streams close, epoch advances,
   persisted) and THEN deletes the record — a removed/lost device can never
   retain an open stream and the revocation survives restart; factory-reset
   recovery is an explicit operator action (delete BOTH snapshot+anchor
   files) handled by the CLI, per the store's crash-consistency contract.

Security properties (fixed invariants, THR-034 ceiling preserved):

- Only sha256 digests of codes/credentials are ever persisted, logged, or
  rendered; raw values exist once (issue print, redeem response) and never
  in argv, env, logs, diagnostics, errors, fixtures, or audit.
- The daemon bearer is never involved in pairing; it is read by the
  connector only on the final 127.0.0.1 hop (unchanged gateway contract).
- No existence oracle: denied pairings are externally identical for
  absent/unknown/expired/consumed/removed/revoked credentials.
- Epochs are monotonic; persisted revocation survives restart and replay of
  an older trust snapshot is rejected by the companion anchor.
- Every ceremony mutation (issue/redeem/revoke/remove) is serialized in-
  process AND across processes: load, generation validation, snapshot
  publication, and anchor publication are ONE owner-only inter-process
  transaction boundary (fcntl.flock on ``<state>.lock``, TASK-6045 finding
  1) — concurrent redemption of one code yields EXACTLY ONE credential,
  concurrent mutations in separate processes are never lost, and the
  snapshot+anchor pair is always published consistently (never an
  interleaved/corrupt pair).
"""
from __future__ import annotations

import hashlib
import secrets
import threading
import time
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from typing import Callable, ContextManager

from runtime.remote_access.authorization import (
    AuthorizationVerdict,
    DeviceAuthorization,
    PendingApproval,
    PendingPairing,
    RevocationSignal,
    TrustState,
)
from runtime.remote_access.identity import (
    ConnectorIdentity,
    DeviceProof,
    ProofVerdict,
)
from runtime.remote_access.revocation import RevocationCoordinator, RevocationIncomplete
from runtime.remote_access.state import TrustStateStore
from runtime.remote_access.state_store import AtomicFileTrustStateStore, MAX_PINNED_DEVICES, StateStoreError
from runtime.remote_access.streams import StreamCloseError, StreamRegistry

# THR-034 wire contract constants (match the legacy Swift store so the
# existing macOS ClientBridge works unchanged).
CREDENTIAL_PREFIX = "hrpair_"
CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no 0/O/1/I — human-friendly
CODE_LENGTH = 8
DEFAULT_CODE_TTL_SECONDS = 300  # 5 minutes (matches RealPairingStore)
DEFAULT_CREDENTIAL_TTL_DAYS = 365
_CREDENTIAL_RANDOM_BYTES = 16  # 32 hex chars after the prefix


def _sha256(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def generate_pairing_code(*, rng: Callable[[int], str] | None = None) -> str:
    """A fresh short-lived pairing code (8 chars from a confusion-free
    alphabet). ``rng`` is a test seam returning a fixed string."""
    if rng is not None:
        return rng(CODE_LENGTH)
    return "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))


def generate_device_credential(*, rng: Callable[[int], str] | None = None) -> str:
    """A fresh per-device ``hrpair_`` credential (never persisted raw)."""
    if rng is not None:
        return f"{CREDENTIAL_PREFIX}{rng(_CREDENTIAL_RANDOM_BYTES)}"
    return f"{CREDENTIAL_PREFIX}{secrets.token_hex(_CREDENTIAL_RANDOM_BYTES)}"


@dataclass(frozen=True)
class DeviceInfo:
    """Operator-facing redacted device record (never digests/credentials)."""

    device_id: str
    authorization_epoch: int
    expires_at: datetime
    revoked: bool
    paired: bool
    credential_digest_present: bool


@dataclass(frozen=True)
class PairingIssued:
    """Outcome of ``pair --device``: the one-time code (printed ONCE by the
    CLI, never logged) plus its expiry. The digest is what is stored."""

    device_name: str
    code: str
    expires_at: datetime


@dataclass(frozen=True)
class RevokeOutcome:
    """Outcome of a revocation: the applied epoch and whether every live
    stream closed (mirrors ``RevocationIncomplete`` semantics without
    leaking stream ids)."""

    epoch: int
    complete: bool
    device_id: str | None


class PairingError(Exception):
    """Pairing ceremony failure (fail closed)."""


class PairingManager:
    """The local pairing ceremony + credential lifecycle for the DIY lane.

    All state persists through the approved ``TrustStateStore`` (digests
    only; atomic owner-only files; companion monotonic anchor). ``now_fn``
    is injectable for deterministic tests.
    """

    def __init__(
        self,
        *,
        state_store: TrustStateStore,
        identity: ConnectorIdentity,
        now_fn: Callable[[], datetime] | None = None,
        code_ttl_seconds: int = DEFAULT_CODE_TTL_SECONDS,
        credential_ttl_days: int = DEFAULT_CREDENTIAL_TTL_DAYS,
        registry: StreamRegistry | None = None,
        signal: RevocationSignal | None = None,
    ) -> None:
        self._state_store = state_store
        self._identity = identity
        self._now_fn = now_fn or (lambda: datetime.now(timezone.utc))
        self._code_ttl_seconds = code_ttl_seconds
        self._credential_ttl_days = credential_ttl_days
        self._registry = registry or StreamRegistry()
        self._signal = signal
        # Serializes every state-mutating ceremony operation (issue/redeem/
        # revoke/remove) in this process; the store's owner-only inter-process
        # transaction (``TrustStateStore.transaction()``) additionally
        # serializes them across processes (TASK-6045 finding 1) — the
        # load->mutate->publish sequence is ONE serialized mutation boundary,
        # so concurrent redemption (ThreadingHTTPServer threads OR separate
        # CLI/connector processes) yields EXACTLY ONE credential and can
        # never lose/corrupt state (TASK-6039 finding 4 / TASK-6044 finding 1).
        self._tx_lock = threading.Lock()

    # ── state access ──────────────────────────────────────────────────────

    def load_state(self) -> TrustState:
        return self._state_store.load()

    # ── ceremony: issue / redeem ──────────────────────────────────────────

    def issue_pairing_code(self, device_name: str) -> PairingIssued:
        """Mint a single-use, expiring pairing code for *device_name* and
        persist ONLY its digest. The raw code is returned once for the CLI
        to print; it is never stored or logged. Serialized with every other
        ceremony mutation — in-process under ``_tx_lock`` AND across
        processes through the store's owner-only inter-process transaction
        (TASK-6045 finding 1): load, generation validation, snapshot
        publication, and anchor publication are ONE serialized mutation
        boundary, so a concurrent issue in ANOTHER process can never lose
        this mutation to last-writer-wins."""
        with self._tx_lock:
            name = self._validate_device_name(device_name)
            now = self._now_fn()
            code = generate_pairing_code()
            with self._state_store.transaction() as tx:
                state = tx.state
                state.pending_pairings[name] = PendingPairing(
                    code_digest=_sha256(code),
                    expires_at=now + timedelta(seconds=self._code_ttl_seconds),
                    consumed=False,
                )
            return PairingIssued(
                device_name=name,
                code=code,
                expires_at=state.pending_pairings[name].expires_at,
            )

    def redeem_pairing(self, code: str) -> str | None:
        """Redeem a one-time code (THR-034 ``POST /pair`` contract).

        Validates digest, expiry, and single-use; consumes the token;
        records a ``DeviceAuthorization`` at the next monotonic epoch with a
        fresh credential (re-pairing the same device replaces the old
        authority — epoch advances, old digest replaced); returns the raw
        credential exactly once. Any failure (unknown, expired, consumed,
        blank, or an inter-process store failure) returns ``None`` —
        externally identical (no existence oracle).

        SERIALIZED: the whole load->mutate->publish runs under the ceremony
        transaction lock AND the store's owner-only inter-process
        transaction, so concurrent redemption of the SAME code — threads OR
        separate processes — yields EXACTLY ONE credential (the second
        caller observes the consumed code), and concurrent redemption of
        different codes can never lose or corrupt persisted state. The
        deny path (``abort``) has no side effect: no pair write, no
        generation bump."""
        with self._tx_lock:
            if not code or not code.strip():
                return None
            now = self._now_fn()
            digest = _sha256(code)
            try:
                with self._state_store.transaction() as tx:
                    state = tx.state
                    pending = self._find_pending(state, digest, now)
                    if pending is None:
                        tx.abort()
                        return None
                    # Single-use consumption is durable BEFORE the credential
                    # is usable: a replayed code denies identically to an
                    # unknown one.
                    name = _find_name(state, digest)
                    state.pending_pairings[name] = PendingPairing(
                        code_digest=pending.code_digest,
                        expires_at=pending.expires_at,
                        consumed=True,
                    )
                    credential = generate_device_credential()
                    next_epoch = max(state.pairing_epoch, state.revocation_epoch) + 1
                    device = DeviceAuthorization(
                        device_id=name,
                        tenant_id=self._identity.tenant_id,
                        home_id=self._identity.home_id,
                        authorization_epoch=next_epoch,
                        expires_at=now + timedelta(days=self._credential_ttl_days),
                        credential_digest=_sha256(credential),
                    )
                    state.apply_pairing(device)
                    # Supported-DIY is multi-device: every successfully paired
                    # device is a current device (do not let the last-paired
                    # device shadow earlier ones via ``current_device_id``).
                    state.current_device_id = None
                return credential
            except StateStoreError:
                # The store is contended/unusable: fail closed with the
                # identical deny (never mint a credential from uncommitted
                # state, never overwrite the newer state). The code is still
                # pending; the client may retry.
                return None

    # ── revocation / removal / recovery ───────────────────────────────────

    def revoke(self, device_id: str | None = None) -> RevokeOutcome:
        """Revoke one device (lost-device flow) or ALL devices, through the
        authoritative ``RevocationCoordinator`` transaction: live streams
        close (fail closed) BEFORE the persisted state change, and the epoch
        advances monotonically. ``device_id=None`` revokes every device.
        Returns the applied epoch and closure completeness. Serialized with
        every other ceremony mutation — in-process under ``_tx_lock`` AND
        across processes through the store's inter-process transaction (the
        epoch computation, the coordinator transaction, and the persisted
        publication are ONE serialized boundary; a concurrent revoke in
        another process can never be lost)."""
        with self._tx_lock:
            with self._state_store.transaction() as tx:
                state = tx.state
                next_epoch = max(state.pairing_epoch, state.revocation_epoch) + 1
                coordinator = RevocationCoordinator(state, self._registry, signal=self._signal)
                try:
                    if device_id is None:
                        coordinator.revoke(next_epoch)
                    else:
                        # Per-device revocation runs the SAME authoritative
                        # transaction shape: every live stream closes
                        # (conservative, fail closed — device-level stream
                        # attribution is a later refinement), then the targeted
                        # per-device state change.
                        coordinator.revoke_device(device_id, next_epoch)
                except RevocationIncomplete as exc:
                    # Deny side applied; closure imperfect. The applied epoch
                    # is committed (durable) BEFORE the failure is surfaced —
                    # never claim full success, never lose the applied deny.
                    tx.commit()
                    raise PairingError(
                        f"revocation epoch {exc.applied_epoch} applied; "
                        f"{len(exc.stream_ids)} stream(s) failed to close"
                    ) from exc
                return RevokeOutcome(
                    epoch=state.revocation_epoch, complete=True, device_id=device_id
                )

    def remove_device(self, device_id: str) -> None:
        """Remove a paired device AND its credential entirely (credential
        removal / lost-device recovery).

        REVOKE-FIRST (TASK-6039 reviewer [HIGH] finding 3): the device is
        revoked through the authoritative ``RevocationCoordinator``
        transaction — live streams close fail-closed and the revocation
        epoch advances (persisted, survives restart) — BEFORE the authority
        record and its credential digest are deleted. A removed/lost device
        can never retain an open stream, and the revocation is durable even
        if the process dies mid-removal. The removed credential thereafter
        denies identically to an absent one (no existence oracle). The whole
        flow is one inter-process serialized mutation boundary (TASK-6045
        finding 1): a concurrent remove/revoke in another process is never
        lost.

        If a live stream fails to close, the removal fails closed with
        ``PairingError`` (the device is revoked and the epoch is COMMITTED —
        durable — but the record is NOT deleted while closure is uncertain);
        the supervisor rotates the sealed registry on its next reconciliation
        and the operator retries."""
        with self._tx_lock:
            with self._state_store.transaction() as tx:
                state = tx.state
                next_epoch = max(state.pairing_epoch, state.revocation_epoch) + 1
                coordinator = RevocationCoordinator(state, self._registry, signal=self._signal)
                try:
                    coordinator.revoke_device(device_id, next_epoch)
                except RevocationIncomplete as exc:
                    tx.commit()
                    raise PairingError(
                        f"removal epoch {exc.applied_epoch} applied; "
                        f"{len(exc.stream_ids)} stream(s) failed to close"
                    ) from exc
                state.devices.pop(device_id, None)
                state.pending_pairings.pop(device_id, None)
                if state.current_device_id == device_id:
                    state.current_device_id = None

    def list_devices(self) -> list[DeviceInfo]:
        """Redacted operator-facing device list — NEVER digests or
        credentials; only present/absent booleans."""
        state = self.load_state()
        now = self._now_fn()
        return [
            DeviceInfo(
                device_id=device.device_id,
                authorization_epoch=device.authorization_epoch,
                expires_at=device.expires_at,
                revoked=device.revoked,
                paired=not device.revoked and now <= device.expires_at,
                credential_digest_present=device.credential_digest is not None,
            )
            for device in sorted(state.devices.values(), key=lambda d: d.device_id)
        ]

    def pairing_status(self) -> dict:
        """Truthful, secret-free lifecycle summary for the operator/UI."""
        state = self.load_state()
        now = self._now_fn()
        devices = self.list_devices()
        return {
            "connector_identity": {
                "tenant_id": self._identity.tenant_id,
                "home_id": self._identity.home_id,
                "connector_id": self._identity.connector_id,
            },
            "pairing_epoch": state.pairing_epoch,
            "revocation_epoch": state.revocation_epoch,
            "devices": [
                {
                    "device_id": d.device_id,
                    "state": "revoked" if d.revoked else ("paired" if d.paired else "expired"),
                    "authorization_epoch": d.authorization_epoch,
                    "expires_at": d.expires_at.isoformat(),
                }
                for d in devices
            ],
            "pending_pairings": [
                {
                    "device": name,
                    "expires_at": p.expires_at.isoformat(),
                    "consumed": p.consumed,
                    "state": "consumed" if p.consumed else ("expired" if now > p.expires_at else "pending"),
                }
                for name, p in sorted(state.pending_pairings.items())
            ],
        }

    # ── verifier ──────────────────────────────────────────────────────────

    def credential_verifier(self) -> "PairingCredentialVerifier":
        """A production :class:`DeviceProofVerifier` for the DIY lane bound to
        the CURRENT persisted trust state."""
        return PairingCredentialVerifier(self.load_state())

    def find_device_by_credential(self, credential: str) -> DeviceAuthorization | None:
        """Resolve a presented credential to its paired device by digest;
        returns None for absent/revoked/expired (identical deny path)."""
        if not credential or not credential.strip():
            return None
        digest = _sha256(credential)
        state = self.load_state()
        now = self._now_fn()
        for device in state.devices.values():
            if device.credential_digest != digest:
                continue
            if device.revoked or now > device.expires_at:
                return None
            return device
        return None

    @staticmethod
    def _validate_device_name(device_name: str) -> str:
        name = (device_name or "").strip()
        if not name:
            raise PairingError("device name must be non-empty")
        if len(name) > 64:
            raise PairingError("device name too long")
        return name

    def _find_pending(self, state: TrustState, digest: str, now: datetime) -> PendingPairing | None:
        """Return the pending pairing whose digest matches, only when NOT
        consumed and NOT expired; anything else (unknown/consumed/expired)
        is identical ``None`` (no existence oracle)."""
        for pending in state.pending_pairings.values():
            if pending.code_digest != digest:
                continue
            if pending.consumed or now > pending.expires_at:
                return None
            return pending
        return None


def _find_name(state: TrustState, digest: str) -> str:
    for name, pending in state.pending_pairings.items():
        if pending.code_digest == digest:
            return name
    raise PairingError("pending pairing not found")  # unreachable after _find_pending


class PairingCredentialVerifier:
    """Production device-proof verifier for the Supported-DIY lane.

    The adapter resolves the presented ``X-HappyRanch-Device-Credential`` to
    the paired device (``PairingManager.find_device_by_credential`` — digest
    match, revoked/expiry fail closed) and builds the proof with the RESOLVED
    device identity. This verifier then re-checks the resolved record
    (defense in depth at the seam): the device must exist, carry a
    credential digest, not be revoked or expired, and match the proof's
    audience. Unknown, revoked, expired, removed, and digest-less records
    ALL return ``identity_unestablished`` — the connector never reveals
    whether a device exists (contract §8 no-existence-oracle;
    CRED-003/CRED-003b discipline).
    """

    def __init__(self, state: TrustState) -> None:
        self._state = state

    def verify(self, proof: DeviceProof, connector_identity: ConnectorIdentity, now: datetime) -> ProofVerdict:
        del connector_identity
        device = self._state.devices.get(proof.device_id)
        if device is None or device.credential_digest is None:
            return ProofVerdict(ok=False, reason="identity_unestablished")
        if device.revoked or now > device.expires_at:
            return ProofVerdict(ok=False, reason="identity_unestablished")
        if device.tenant_id != proof.tenant_id or device.home_id != proof.home_id:
            return ProofVerdict(ok=False, reason="identity_unestablished")
        return ProofVerdict(ok=True)


@dataclass(frozen=True)
class RedeemedInvite:
    """Private one-use handle; excluded from ordinary repr/diagnostics."""

    generation: int
    completion_handle: str = field(repr=False)
    comparison_phrase: str
    expires_at: datetime


class PinnedPairingManager:
    """Connector-owned managed ceremony; construct ONCE at connector startup.

    The future root helper calls only status/issue_invite_record/approve_pending/
    reject_pending/revoke_device. Authentication and root-peer IPC belong to 3a;
    this in-process object is never an app, HTTP or bearer-admin surface.
    Store paths and identity are connector-owned constructor configuration.
    """

    def __init__(
        self, *, state_store: "AtomicFileTrustStateStore", identity: ConnectorIdentity,
        registry: StreamRegistry, now_fn: Callable[[], datetime] | None = None,
        ceremony_admission: Callable[[], None] | None = None,
    ) -> None:
        self._store = state_store
        self._identity = identity
        self._registry = registry
        self._now_fn = now_fn or (lambda: datetime.now(timezone.utc))
        self._ceremony_admission = ceremony_admission
        self._lock = threading.RLock()
        self._in_revoke = threading.local()
        self._delivery: dict[str, str] = {}
        self._burned_invite: tuple[str, int] | None = None
        # Restart cannot recover a private handle or undelivered bearer. Burn
        # unfinished authority durably; a grant awaiting delivery is revoked.
        with self._store.transaction() as tx:
            state = tx.state
            if state.connector_identity != identity:
                raise PairingError("identity_unestablished")
            if state.delivery is not None:
                epoch = max(state.pairing_epoch, state.revocation_epoch) + 1
                state._revoke_device(state.delivery.device_id, epoch)
            if any(x is not None for x in (state.invite_record, state.pending_approval, state.delivery)):
                state.invite_record = state.pending_approval = state.delivery = None
            else:
                tx.abort()

    @staticmethod
    def _tuple(stable_node_id: str, control_plane_id: str) -> tuple[str, str]:
        from runtime.remote_access.state_store import _require_identity_text
        return (_require_identity_text(control_plane_id), _require_identity_text(stable_node_id))

    def _burn(self, state: TrustState) -> None:
        if state.delivery is not None:
            epoch = max(state.pairing_epoch, state.revocation_epoch) + 1
            state._revoke_device(state.delivery.device_id, epoch)
        state.invite_record = state.pending_approval = state.delivery = None
        self._delivery.clear()

    @staticmethod
    def _expect_deadline(deadline: float | None) -> None:
        if deadline is not None and time.monotonic() >= deadline:
            raise PairingError("authorization_expired")

    def _ceremonies_open(self) -> bool:
        try:
            if self._ceremony_admission is not None:
                self._ceremony_admission()
            return True
        except Exception:
            return False

    def issue_invite_record(self, invite_secret_digest: str, expires_at: datetime,
                            *, expected_generation: int | None = None, deadline: float | None = None) -> int:
        """Replace the active ceremony; only the received digest is persisted."""
        from runtime.remote_access.authorization import InviteRecord
        from runtime.remote_access.state_store import _digest
        _digest(invite_secret_digest)
        with self._lock, self._store.transaction() as tx:
            if not self._ceremonies_open():
                raise PairingError("invite_denied")
            self._expect_generation(tx.generation, expected_generation)
            self._expect_deadline(deadline)
            now = self._now_fn()
            if deadline is not None and isinstance(expires_at, datetime) and expires_at.tzinfo is not None and expires_at <= now:
                raise PairingError("authorization_expired")
            if not isinstance(expires_at, datetime) or expires_at.tzinfo is None or not now < expires_at <= now + timedelta(minutes=5):
                raise PairingError("invite_denied")
            self._burn(tx.state)
            tx.state.invite_record = InviteRecord(invite_secret_digest, expires_at, tx.generation)
            tx.commit()
            self._burned_invite = None
            return tx.generation

    def invalidate_invite(self, *, expected_generation: int, deadline: float | None = None) -> int:
        """Consume the current ceremony, including any undelivered grant."""
        with self._lock, self._store.transaction() as tx:
            self._expect_generation(tx.generation, expected_generation)
            self._expect_deadline(deadline)
            self._burn(tx.state)
            tx.commit()
            return tx.generation

    def revoke_all(self, *, expected_generation: int, deadline: float | None = None) -> int:
        """Burn ceremony, then use the existing durable deny/close transaction.

        Each transaction compares the preceding committed generation. A racing
        external writer refuses rather than inheriting snapshot authority; prior
        denies are never rolled back. Expiry stops new writes, not cleanup of
        committed work. Cleanup failure on one device must not prevent denial
        and closure of the remaining devices.
        """
        if getattr(self._in_revoke, "active", False):
            raise RuntimeError("re-entrant revocation transaction rejected")
        with self._lock:
            with self._store.transaction() as tx:
                self._expect_generation(tx.generation, expected_generation)
                self._expect_deadline(deadline)
                devices = tuple(tx.state.devices)
                self._burn(tx.state)
                tx.commit()
                generation = tx.generation
                epoch = tx.state.revocation_epoch
            failures: list[str] = []
            # Separate-process removal can leave a live attributed owner until
            # supervisor reconciliation. Fence and acknowledge those owners too,
            # after the committed burn and outside the trust flock. Like current
            # device cleanup, this must finish even if authorization now expires.
            self._in_revoke.active = True
            try:
                self._registry.close_removed_devices(set(devices), epoch)
            except StreamCloseError as error:
                failures.extend(error.stream_ids)
            finally:
                self._in_revoke.active = False
            for device_id in devices:
                try:
                    result = self.revoke_device(device_id, expected_generation=generation, deadline=deadline)
                    epoch = result.epoch
                except RevocationIncomplete as error:
                    epoch = error.applied_epoch
                    failures.extend(error.stream_ids)
                generation += 1
            if failures:
                raise RevocationIncomplete(epoch, failures)
            return generation

    def redeem(
        self, invite_secret: str, stable_node_id: str, control_plane_id: str, now: datetime,
        *, device_label: str = "",
    ) -> RedeemedInvite | None:
        """Consume first, then bind the actual identity. Never restore an invite."""
        import hmac
        if not isinstance(invite_secret, str) or not invite_secret or len(invite_secret) > 256:
            return None
        try:
            invite_digest = _sha256(invite_secret)
        except UnicodeError:
            return None
        matched_invite: tuple[str, int] | None = None
        try:
            with self._lock, self._store.transaction() as tx:
                if not self._ceremonies_open():
                    tx.abort()
                    return None
                state = tx.state
                invite = state.invite_record
                if invite is None or not hmac.compare_digest(invite.secret_digest, invite_digest):
                    tx.abort()
                    return None
                matched_invite = (invite.secret_digest, invite.generation)
                if matched_invite == self._burned_invite:
                    tx.abort()
                    return None
                # Publication can fail before replacing either durable file.
                # Fence the match before writing so no retry can reuse it.
                self._burned_invite = matched_invite
                state.invite_record = None
                try:
                    pin = self._tuple(stable_node_id, control_plane_id)
                except StateStoreError:
                    tx.commit()
                    return None
                if (not isinstance(now, datetime) or now.tzinfo is None or now >= invite.expires_at
                        or state.pending_approval is not None or state.delivery is not None):
                    tx.commit()
                    return None
                handle = secrets.token_hex(32)
                phrase_digest = _sha256(control_plane_id + "\0" + stable_node_id + "\0" + handle)
                phrase = "pair-" + "-".join(phrase_digest[i:i+4] for i in range(0, 16, 4))
                state.pending_approval = PendingApproval(
                    tx.generation, pin[0], pin[1], _sha256(handle), phrase, invite.expires_at,
                    device_label=device_label,
                )
                tx.commit()  # no handle escapes before the anchored write succeeds
                return RedeemedInvite(tx.generation, handle, phrase, invite.expires_at)
        except StateStoreError:
            if matched_invite is not None:
                try:
                    with self._lock, self._store.transaction() as tx:
                        invite = tx.state.invite_record
                        if invite is not None and (invite.secret_digest, invite.generation) == matched_invite:
                            self._burn(tx.state)
                        else:
                            tx.abort()  # never burn a freshly issued replacement
                except StateStoreError:
                    # A persistent fault may prevent durable burn. The local
                    # fence remains, and startup burns any persisted invite
                    # before this owner can admit another ceremony.
                    pass
            return None

    @staticmethod
    def _matches(pending: "PendingApproval | None", generation: int, pin: tuple[str, str]) -> bool:
        return (pending is not None and type(generation) is int
                and pending.generation == generation
                and type(pin) is tuple and len(pin) == 2
                and (pending.control_plane_id, pending.stable_node_id) == pin)

    def mutation_lock(self) -> ContextManager[None]:
        """Serialize helper capture/handshake with all local ceremony writers.

        This is the manager lock, never the auto-publishing file transaction.
        Cross-process changes are checked in each actual mutation transaction.
        """
        return self._lock

    @staticmethod
    def _expect_generation(actual: int, expected: int | None) -> None:
        if expected is not None and actual != expected + 1:
            raise PairingError("trust_changed")

    def approve_pending(self, expected_pending_generation: int, expected_tuple: tuple[str, str],
                        *, expected_generation: int | None = None) -> str | None:
        """Approve only the tuple captured BEFORE fresh human authentication."""
        with self._lock, self._store.transaction() as tx:
            if not self._ceremonies_open():
                tx.abort()
                return None
            self._expect_generation(tx.generation, expected_generation)
            state = tx.state
            pending = state.pending_approval
            if not self._matches(pending, expected_pending_generation, expected_tuple):
                tx.abort()
                return None
            now = self._now_fn()
            pinned_count = sum(not device.re_pair_required for device in state.devices.values())
            if now >= pending.expires_at or pinned_count >= MAX_PINNED_DEVICES:
                self._burn(state)
                tx.commit()
                return None
            epoch = max(state.pairing_epoch, state.revocation_epoch) + 1
            device_id = secrets.token_hex(16)
            credential = f"hrpin_{epoch}_{secrets.token_hex(32)}"
            state.apply_pairing(DeviceAuthorization(
                device_id=device_id, tenant_id=self._identity.tenant_id, home_id=self._identity.home_id,
                authorization_epoch=epoch, expires_at=now + timedelta(days=DEFAULT_CREDENTIAL_TTL_DAYS),
                credential_digest=_sha256(credential), control_plane_id=pending.control_plane_id,
                stable_node_id=pending.stable_node_id,
                device_label=pending.device_label,
            ))
            state.current_device_id = None
            state.pending_approval = None
            state.delivery = replace(pending, device_id=device_id)
            tx.commit()  # durability BEFORE the bearer can become deliverable
            self._delivery[device_id] = credential
            return device_id

    def reject_pending(self, expected_pending_generation: int, expected_tuple: tuple[str, str],
                       *, expected_generation: int | None = None) -> bool:
        with self._lock, self._store.transaction() as tx:
            self._expect_generation(tx.generation, expected_generation)
            if not self._matches(tx.state.pending_approval, expected_pending_generation, expected_tuple):
                tx.abort()
                return False
            self._burn(tx.state)
            return True

    def complete(self, completion_handle: str, stable_node_id: str, control_plane_id: str, now: datetime) -> str | None:
        """One-use fetch, same node/control-plane and private handle; no recovery."""
        import hmac
        if (not isinstance(completion_handle, str) or len(completion_handle) != 64
                or any(c not in "0123456789abcdef" for c in completion_handle)
                or not isinstance(now, datetime) or now.tzinfo is None):
            return None
        try:
            with self._lock, self._store.transaction() as tx:
                if not self._ceremonies_open():
                    tx.abort()
                    return None
                state = tx.state
                delivery = state.delivery
                if (delivery is None or not hmac.compare_digest(delivery.handle_digest, _sha256(completion_handle))
                        or (delivery.control_plane_id, delivery.stable_node_id) != (control_plane_id, stable_node_id)):
                    tx.abort()
                    return None
                device = state.devices[delivery.device_id]
                credential = self._delivery.get(delivery.device_id)
                if now >= delivery.expires_at or device.revoked or credential is None:
                    self._burn(state)
                    tx.commit()
                    return None
                state.delivery = None
                tx.commit()  # consume fetch BEFORE exposing the credential
                self._delivery.pop(delivery.device_id, None)
                return credential
        except StateStoreError:
            return None

    def revoke_device(self, device_id: str, *, expected_generation: int | None = None,
                      deadline: float | None = None) -> RevokeOutcome:
        """Persist invalidation, then close ONLY this device before success."""
        if getattr(self._in_revoke, "active", False):
            raise RuntimeError("re-entrant revocation transaction rejected")
        with self._lock:
            state = self._store.load()
            if device_id not in state.devices:
                raise PairingError("device_denied")
            captured_epochs = (state.pairing_epoch, state.revocation_epoch)
            epoch = max(captured_epochs) + 1

            def persist() -> None:
                # Do not hold the file lock across transport callbacks. Recheck
                # the captured epoch under EX; a concurrent writer cannot lose
                # its update or turn this snapshot into mutation authority.
                with self._store.transaction() as tx:
                    self._expect_generation(tx.generation, expected_generation)
                    self._expect_deadline(deadline)
                    current = tx.state
                    if ((current.pairing_epoch, current.revocation_epoch) != captured_epochs
                            or device_id not in current.devices):
                        raise PairingError("trust_changed")
                    current._revoke_device(device_id, epoch)
                    if current.delivery is not None and current.delivery.device_id == device_id:
                        current.delivery = None
                    tx.commit()
                self._delivery.pop(device_id, None)

            self._in_revoke.active = True
            try:
                RevocationCoordinator(state, self._registry).revoke_device(device_id, epoch, persist=persist)
            finally:
                self._in_revoke.active = False
            return RevokeOutcome(epoch, True, device_id)

    def admit(self, credential: str, stable_node_id: str, control_plane_id: str, now: datetime) -> "AuthorizationVerdict":
        from runtime.remote_access.authorization import admit
        return admit(self._store, credential, stable_node_id, control_plane_id, now)

    def status(self) -> dict:
        """Secret-free labels/tuple/fingerprint/phrase; never digests or handles."""
        import html
        state = self._store.load()
        pending = state.pending_approval
        now = self._now_fn()
        def labels(control_plane_id: str | None, stable_node_id: str | None) -> dict:
            return {
                "control_plane_label": html.escape(control_plane_id or ""),
                "device_label": html.escape(stable_node_id or ""),
                "stable_id_fingerprint": _sha256(stable_node_id) if stable_node_id is not None else None,
            }
        return {
            "pending": None if pending is None else {
                "generation": pending.generation,
                "tuple": (pending.control_plane_id, pending.stable_node_id),
                **labels(pending.control_plane_id, pending.stable_node_id),
                "comparison_phrase": pending.comparison_phrase,
                "expires_at": pending.expires_at.isoformat(),
                "state": "expired" if now >= pending.expires_at else "pending-approval",
            },
            "devices": [{
                "device_id": d.device_id, **labels(d.control_plane_id, d.stable_node_id),
                "epoch": d.authorization_epoch, "expires_at": d.expires_at.isoformat(),
                "state": ("re-pair-required" if d.re_pair_required else "revoked" if d.revoked
                          else "expired" if now >= d.expires_at else "paired"),
            } for d in sorted(state.devices.values(), key=lambda d: d.device_id)],
            "re_pair_required_count": sum(d.re_pair_required for d in state.devices.values()),
        }
