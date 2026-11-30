"""Agent secret reads: live server identity, fresh store, committed audit.

No request identity is authoritative. All synchronous leases end before ASGI
sends bytes; no await occurs inside a binding/move/database lease.
"""
from __future__ import annotations

from contextlib import contextmanager, ExitStack
from dataclasses import dataclass
from pathlib import Path
import re
import time
from typing import Any, Iterator

from runtime.daemon.org_state import _OrgBusyError
from runtime.infrastructure.database import Database
from runtime.models import TaskStatus
from runtime.org_secrets.names import SecretError, validate_name
from runtime.org_secrets.session import session_values
from runtime.org_secrets.store import OrgSecrets
from runtime.runtime import daemon_home


class BindingRefused(Exception):
    def __init__(self, reason: str) -> None:
        self.reason = reason


@dataclass(frozen=True)
class Binding:
    org: Any
    agent: str
    session: str
    workspace: Path
    task: str | None = None
    thread: str | None = None
    invocation: int | None = None


@contextmanager
def _lease(lock: Any, deadline: float) -> Iterator[None]:
    remaining = deadline - time.monotonic()
    if remaining <= 0 or not lock.acquire(timeout=remaining):
        raise BindingRefused('stale')
    try:
        yield
    finally:
        lock.release()


def _workspace(org: Any, agent: str) -> Path:
    workspace = org.orchestrator._paths.workspaces_dir / agent
    expected = org.root / 'workspaces' / agent
    if (workspace != expected or workspace.resolve() != expected.absolute()
            or not workspace.is_dir() or Path(agent).name != agent):
        raise BindingRefused('workspace_mismatch')
    return workspace


def _context(org: Any, sid: str, deadline: float) -> tuple:
    try:
        return org.sessions.secret_read_context(sid, timeout=max(0, deadline - time.monotonic()))
    except (TimeoutError, KeyError):
        raise BindingRefused('stale') from None


@contextmanager
def _binding(state: Any, sid: Any, token: Any) -> Iterator[Binding]:
    if sid is None:
        raise BindingRefused('missing')
    if not isinstance(sid, str) or not re.fullmatch(r'sess-[a-f0-9]{32}', sid):
        raise BindingRefused('invalid')
    if token is not None and (not isinstance(token, str) or not 1 <= len(token) <= 256):
        raise BindingRefused('invalid')
    with ExitStack() as leases:
        deadline = time.monotonic() + 2
        try:
            orgs = leases.enter_context(state.capture_orgs())
            captured = state._capture_attachments()
        except _OrgBusyError:
            raise BindingRefused('attachment_changed') from None
        # Follow the existing binding -> move -> SQLite order. Capture all
        # loaded candidates rather than choosing an ambient/path tenant.
        contexts = {}
        for slug, org in sorted(orgs.items()):
            contexts[slug] = _context(org, sid, deadline)
            matching = contexts[slug][1]
            if len(matching) > 1:
                raise BindingRefused('ambiguous')
            for task, agent, lease in matching:
                leases.enter_context(_lease(lease, deadline))
        for slug, org in sorted(orgs.items()):
            move = getattr(org.db, '_team_move_coordinator', None)
            if move is not None:
                leases.enter_context(_lease(move.gate, deadline))
        for slug, org in sorted(orgs.items()):
            leases.enter_context(_lease(org.db._lock, deadline))
        try:
            state._assert_attachments_unchanged(captured)
        except _OrgBusyError:
            raise BindingRefused('attachment_changed') from None
        candidates: list[Binding] = []
        reasons: list[str] = []
        token_matches = False
        for slug, org in sorted(orgs.items()):
            if token is not None:
                invocation = org.db.get_invocation_any_status(token)
                if invocation is not None and invocation.session_id == sid:
                    token_matches = True
            renewed = _context(org, sid, deadline)
            if renewed != contexts[slug]:
                raise BindingRefused('stale')
            context, matching = renewed
            if context is not None and token is None:
                verified_org, task_id, agent = context
                task = org.db.get_task(task_id)
                if verified_org != slug or not any((task, actor) == (task_id, agent) for task, actor, _ in matching):
                    reasons.append('stale')
                elif task is None or task.assigned_agent != agent or task.current_session_id != sid:
                    reasons.append('stale')
                elif task.cancelled_at is not None or task.status == TaskStatus.CANCELLED:
                    reasons.append('cancelled')
                elif task.status != TaskStatus.IN_PROGRESS:
                    reasons.append('terminal')
                else:
                    candidates.append(Binding(org, agent, sid, _workspace(org, agent), task=task_id))
            move = getattr(org.db, '_team_move_coordinator', None)
            admission = getattr(move, 'threads', None)
            if admission is not None:
                owners = tuple(admission.live.values())
                for owner in owners:
                    if owner.session_id != sid or (token is not None and owner.inv.invocation_token != token):
                        continue
                    inv = org.db.get_pending_invocation(owner.inv.invocation_token)
                    thread = org.db.get_thread(owner.inv.thread_id)
                    if inv is None:
                        reasons.append('invocation_ended')
                    elif thread is None or thread.status != 'open':
                        reasons.append('thread_closed')
                    elif not org.db.is_thread_participant(owner.inv.thread_id, owner.identity.agent_id):
                        reasons.append('participant_removed')
                    elif inv.session_id != sid or owner.identity.org_slug != slug:
                        reasons.append('invalid')
                    else:
                        from runtime.orchestrator.team_move import DeferredTeamMove
                        try:
                            admission.revalidate_uncommitted(owner)
                        except DeferredTeamMove:
                            reasons.append('stale')
                        else:
                            candidates.append(Binding(org, owner.identity.agent_id, sid,
                                _workspace(org, owner.identity.agent_id), thread=inv.thread_id, invocation=inv.id))
            if not candidates:
                if org.db._conn.execute('SELECT 1 FROM tasks WHERE current_session_id=?', (sid,)).fetchone():
                    reasons.append('stale')
                inv = org.db._conn.execute('SELECT status FROM thread_invocations WHERE session_id=?', (sid,)).fetchone()
                if inv is not None:
                    reasons.append('stale' if inv['status'] == 'pending' else 'invocation_ended')
        if len(candidates) > 1:
            raise BindingRefused('ambiguous')
        if not candidates:
            if token is not None and not token_matches:
                raise BindingRefused('invalid')
            raise BindingRefused(reasons[0] if reasons else 'stale')
        binding = candidates[0]
        yield binding


def _audit(binding: Binding | None, name: str | None, outcome: str, reason: str | None = None) -> None:
    payload = dict(name=name, outcome=outcome,
        org_slug=binding.org.slug if binding else None, agent_id=binding.agent if binding else None,
        session_id=binding.session if binding else None, task_id=binding.task if binding else None,
        thread_id=binding.thread if binding else None, invocation_id=binding.invocation if binding else None,
        binding_reason=reason)
    try:
        db = binding.org.db if binding else Database(daemon_home() / 'runtime-audit.db')
    except Exception:
        raise SecretError('audit_unavailable', 503) from None
    try:
        with db._lock:
            # A read must not commit or roll back another owner's transaction.
            if db._conn.in_transaction:
                raise SecretError('audit_unavailable', 503)
            try:
                db.insert_audit_log(binding.task or binding.thread if binding else '',
                    binding.agent if binding else 'unknown', 'org_secret_fetch', payload)
            except Exception:
                try:
                    db._conn.rollback()
                except Exception:
                    pass  # Refuse release even when the failed writer cannot recover.
                raise SecretError('audit_unavailable', 503) from None
    finally:
        if binding is None:
            db.close()


def read_secret(state: Any, body: dict | None, *, listing: bool = False) -> bytes | dict:
    """Called after bearer/policy admission; all errors have closed codes."""
    binding = None
    name = None
    expected = {'session_id', 'org', 'invocation_token'} | (set() if listing else {'name'})
    try:
        if not isinstance(body, dict) or body.keys() != expected:
            raise SecretError('invalid_request')
        if not listing:
            value = body['name']
            if isinstance(value, str) and re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]{0,127}', value):
                name = value
            validate_name(value)
        if body['org'] is not None and (not isinstance(body['org'], str) or len(body['org']) > 128):
            raise SecretError('invalid_request')
        with _binding(state, body['session_id'], body['invocation_token']) as binding:
            try:
                if body['org'] is not None and body['org'] != binding.org.slug:
                    raise SecretError('org_mismatch', 403)
                if listing:
                    return {'names': OrgSecrets(binding.org.root, probe=False).names()}
            except Exception as exc:
                code = exc.code if isinstance(exc, SecretError) else 'store_unavailable'
                if not listing:
                    outcome = code if code in {'org_mismatch', 'unknown_name', 'key_locked'} else 'store_unavailable'
                    _audit(binding, name, outcome)
                raise SecretError(code, exc.status if isinstance(exc, SecretError) else 503) from None
        # Never retain binding/move/DB leases while waiting behind a cold
        # keyring probe or another store/cache owner. The same two-second
        # deadline covers cache, instance mutex and file-lock acquisition.
        failure = None
        try:
            values = session_values(binding.org.slug, binding.workspace, fresh=True,
                deadline=time.monotonic() + 2)
            if name not in values:
                raise SecretError('unknown_name', 404)
            result = values[name].encode('utf-8')
        except Exception as exc:
            failure = exc if isinstance(exc, SecretError) else SecretError('store_unavailable', 503)
        # Revocation/end/detach may win during the unprotected store read.
        # Resolve again in the original binding -> move -> DB order, then
        # protect that exact live identity through audit COMMIT and return.
        with _binding(state, body['session_id'], body['invocation_token']) as renewed:
            if renewed.org is not binding.org or renewed != binding:
                raise BindingRefused('stale')
            binding = renewed
            if failure is not None:
                code = failure.code
                outcome = code if code in {'unknown_name', 'key_locked'} else 'store_unavailable'
                _audit(binding, name, outcome)
                raise failure
            _audit(binding, name, 'read_authorized')
            return result
    except BindingRefused as exc:
        if not listing:
            _audit(None, name, 'binding_refused', exc.reason)
        raise SecretError('binding_refused', 409) from None
    except SecretError as exc:
        if binding is None and not listing:
            _audit(None, name, exc.code if exc.code in {'invalid_request', 'invalid_name', 'reserved_name'} else 'store_unavailable')
        raise
    except Exception:
        if not listing:
            _audit(binding, name, 'store_unavailable')
        raise SecretError('store_unavailable', 503) from None
