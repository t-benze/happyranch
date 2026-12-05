"""Task-session-only repository observation and explicit immutable subject binding.

Only the selected live code-change invocation may observe its own configured
clone. The resolve receipt alone grants no editing. bind returns only after positive
subject/hold COMMIT; U4c mounts the own-current task-session transport.
"""
from __future__ import annotations

from runtime.infrastructure.async_work import joined_thread

import hashlib
import os
import sqlite3
from collections.abc import Callable
from pathlib import Path
import stat
import subprocess
import time
from typing import Any

from runtime.workflows.repository_artifact_objects import (
    _Budget, _DIR_FLAGS, _absent, _config, _directory, _git_environment, _names, _regular, _same,
)
from runtime.workflows.repository_artifacts import WorkflowRepositoryError, _oid
from runtime.workflows.sequential_definition import CompiledDefinition, parse_start
from runtime.workflows.sequential_dispatch import _cancelled, _discover_result, _native_task
from runtime.workflows.sequential_engine import SequentialRefusal, _bound_agents, check_evidence_size
from runtime.workflows.sequential_history import _ReadBudget, _WIRE_TOKENS, _bytes, _parse, _sql_budget
from runtime.workflows.sequential_repository_records import (
    RepositoryChangeSubject, RepositoryPreflightCause, RepositoryPreflightReceipt,
    RepositoryPreflightRequest, read_repository_preflight,
)


class _ObservationHeld(ValueError):
    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


def _repository_layout(git: int, budget: _Budget) -> None:
    """Refuse config/object indirection before Git and at the closing bookend."""
    for name in ('commondir', 'gitdir'):
        _absent(git, name, budget)
    for name, forbidden in (('info', 'grafts'), ('refs', 'replace')):
        try:
            with _directory(git, name, budget) as child:
                _absent(child, forbidden, budget)
        except FileNotFoundError:
            continue
    try:
        packed_refs = _regular(git, 'packed-refs', budget, 65536)
    except FileNotFoundError:
        packed_refs = b''
    if b' refs/replace/' in packed_refs:
        raise _ObservationHeld('repository_unavailable')
    with _directory(git, 'objects', budget) as objects:
        for name in _names(objects, budget):
            with _directory(objects, name, budget) as child:
                if name == 'info':
                    for forbidden in ('alternates', 'http-alternates'):
                        _absent(child, forbidden, budget)
                # Git must not follow a loose-object, pack or metadata symlink.
                # Inspect names/types only; no source/object content is read.
                for filename in _names(child, budget):
                    if not stat.S_ISREG(os.stat(filename, dir_fd=child,
                                               follow_symlinks=False).st_mode):
                        raise _ObservationHeld('repository_unavailable')
    # Shallow history is allowed: it does not redirect config or object storage.


def _git(repository: Path, args: tuple[str, ...], deadline: float,
         refusal: str = 'repository_unavailable') -> str:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise _ObservationHeld('repository_unavailable')
    # Only two fixed metadata/commit-existence commands reach this function.
    # No fetch, source content, hooks, shell, credentials or arbitrary ref input.
    result = subprocess.run(['/usr/bin/git', '--no-replace-objects',
        '--git-dir=' + str(repository / '.git'), '--work-tree=' + str(repository), *args],
        env=_git_environment(), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL, timeout=remaining, check=False)
    if result.returncode != 0:
        raise _ObservationHeld(refusal)
    if not 0 < len(result.stdout) <= 128:
        raise _ObservationHeld('repository_unavailable')
    return result.stdout.decode('ascii', errors='strict').rstrip('\n')


def _observe(org_root: Path, org_slug: str, principal: str, origin: str | None,
             request: RepositoryPreflightRequest) -> RepositoryChangeSubject:
    if origin is None or not 0 < len(origin.encode('utf8')) <= 4096:
        raise _ObservationHeld('unsupported_repository_scope')
    budget = _Budget()
    repository = org_root / 'workspaces' / principal / 'repos' / request.repo_key
    root = os.open(org_root, _DIR_FLAGS)
    try:
        with (_directory(root, 'workspaces', budget) as workspaces,
              _directory(workspaces, principal, budget) as workspace,
              _directory(workspace, 'repos', budget) as repos,
              _directory(repos, request.repo_key, budget) as repo,
              _directory(repo, '.git', budget) as git):
            before_repo, before_git = os.fstat(repo), os.fstat(git)
            _repository_layout(git, budget)
            raw = _regular(git, 'config', budget, 65536)
            try:
                observed_origin = _config(raw, 'sha1')
            except WorkflowRepositoryError:
                # Recognize a valid SHA256 config only to give the F8 cause.
                _config(raw, 'sha256')
                raise _ObservationHeld('unsupported_repository_format') from None
            if observed_origin != origin:
                raise _ObservationHeld('repository_changed')
            if _git(repository, ('rev-parse', '--show-object-format=storage'), budget.deadline) != 'sha1':
                raise _ObservationHeld('unsupported_repository_format')
            try:
                _oid(request.base, 'sha1')
                origin_digest = hashlib.sha256(observed_origin.encode('utf8')).hexdigest()
                subject = RepositoryChangeSubject(repository_id='workflow-repository:' + hashlib.sha256(
                    _bytes([org_slug, request.repo_key, origin_digest])).hexdigest(),
                    repo_key=request.repo_key, origin_digest=origin_digest, object_format='sha1',
                    base=request.base, scope=request.scope)
            except ValueError:
                raise _ObservationHeld('unsupported_repository_scope') from None
            _repository_layout(git, budget)
            if _git(repository, ('rev-parse', '--verify', request.base + '^{commit}'), budget.deadline,
                    'unsupported_repository_scope') != request.base:
                raise _ObservationHeld('unsupported_repository_scope')
            budget.check()
            _repository_layout(git, budget)
            if (_regular(git, 'config', budget, 65536) != raw
                    or not _same(before_repo, os.fstat(repo)) or not _same(before_git, os.fstat(git))
                    or not _same(before_repo, repository.stat(follow_symlinks=False))
                    or not _same(before_git, (repository / '.git').stat(follow_symlinks=False))):
                raise _ObservationHeld('repository_changed')
            return subject
    except (OSError, WorkflowRepositoryError):
        raise _ObservationHeld('repository_unavailable') from None
    finally:
        os.close(root)


class SequentialRepositoryPreflight:
    """Worker-thread binding service; U4c forwards without changing replay semantics."""

    def __init__(self, org: Any) -> None:
        self.org = org

    def _selected(self, task_id: str, principal: str, session_id: str,
                  request: RepositoryPreflightRequest, *,
                  allow_held: bool = False,
                  consume: Callable[[sqlite3.Connection, dict, dict, CompiledDefinition,
                                     _ReadBudget, dict, str | None], None] | None = None
                  ) -> tuple[dict, str | None]:
        dispatcher = self.org.workflow_sequential_dispatch
        capture = self.org.workflow_authority.capture_admission()
        budget = _ReadBudget()
        # Account for the authority decoder below and admission's decoder.
        for _ in range(2):
            budget.reserve(48 * len(capture.ready.snapshot_bytes) + 512)
            for _ in _WIRE_TOKENS.finditer(capture.ready.snapshot_bytes):
                budget.step()

        async def select() -> tuple[dict, str | None]:
            async with self.org.workflow_authority._async_writer_lock:
                async with self.org.teams_lock:
                    async with self.org.db_lock:
                        def select_native() -> Any:
                            with self.org.workflow_authority.admission_writer(capture) as conn:
                                with _sql_budget(conn, budget):
                                    run, visit, compiled = dispatcher._entry(conn, task_id, budget=budget)
                                    task = _native_task(conn, task_id)
                                    store = getattr(self.org.db, '_task_pause_store', None)
                                    live = [] if store is None else [inv for inv in store._live.values()
                                        if inv.owner == 'sequential' and inv.workflow_dispatcher is dispatcher
                                        and (inv.task.id, inv.agent, inv.session_id) == (task_id, principal, session_id)]
                                    if (len(live) != 1 or live[0].orch is not self.org.orchestrator
                                            or live[0].orch._paths.root != self.org.root
                                            or run['state'] not in (('active', 'held') if allow_held else ('active',))
                                            or run['active_visit_id'] != visit['id']
                                            or visit['selected'] != 1
                                            or visit['state'] != ('held' if run['state'] == 'held' else 'running')
                                            or (visit['principal'], visit['session_id']) != (principal, session_id)
                                            or task['status'] != 'in_progress' or visit['result_id'] is not None
                                            or _discover_result(conn, visit) is not None
                                            or _cancelled(conn, run, visit)):
                                        raise SequentialRefusal('sequential_repository_session_unavailable')
                                    start = _parse(run['start_bytes'], parse_start, budget)
                                    bound = _bound_agents(compiled, start, capture)
                                    node = next(node for node in compiled.definition.nodes if node.id == visit['node_id'])
                                    if (node.output_contract.type != 'code-change@1'
                                            or bound[node.role]['name'] != principal):
                                        raise SequentialRefusal('sequential_repository_session_unavailable')
                                    origin = bound[node.role]['repos'].get(request.repo_key)
                                    budget.work(len(bound) + len(live))
                                    context = dict(org_slug=self.org.slug, run_id=run['id'], visit_id=visit['id'],
                                        task_id=task_id, principal=principal, session_id=session_id,
                                        definition_digest=compiled.pin.definition_digest, start_digest=run['start_digest'],
                                        authority_generation=capture.ready.generation,
                                        authority_digest=capture.ready.snapshot_digest)
                                    if consume is not None:
                                        consume(conn, run, visit, compiled, budget, context, origin)
                                    budget.check()
                                    return context, origin
                        return await joined_thread(select_native)
        return dispatcher._on_loop(select())

    def resolve(self, *, task_id: str, principal: str, session_id: str,
                request: RepositoryPreflightRequest) -> bytes:
        """Authenticate before probing, revalidate before returning private metadata.

        Scope is the selected task's declaration, checked for supported syntax;
        current role eligibility/configuration supplies no effective-access proof.
        No file/network await or Git command occurs inside admission ownership.
        """
        context, origin = self._selected(task_id, principal, session_id, request)
        subject, cause = None, None
        try:
            subject = _observe(self.org.root, self.org.slug, principal, origin, request)
        except _ObservationHeld as exc:
            cause = exc.code
        except (OSError, UnicodeError, subprocess.SubprocessError, WorkflowRepositoryError):
            cause = 'repository_unavailable'
        current, current_origin = self._selected(task_id, principal, session_id, request)
        if current != context or current_origin != origin:
            raise SequentialRefusal('sequential_repository_authority_changed')
        receipt = RepositoryPreflightReceipt(format='workflow-sequential-repository-preflight@1',
            **context, request_digest=hashlib.sha256(_bytes(request.model_dump())).hexdigest(),
            disposition='resolved' if subject is not None else 'Held', subject=subject,
            cause=None if cause is None else RepositoryPreflightCause(code=cause,
                next_owner='accountable_manager', action='resolve_cause_before_editing_no_automatic_retry'))
        raw = _bytes(receipt.model_dump())
        read_repository_preflight(raw)
        return raw

    def bind(self, *, task_id: str, principal: str, session_id: str,
             request: RepositoryPreflightRequest) -> bytes:
        """Observe off-loop, then bind/replay/hold in a fresh short selected writer.

        resolve's closing no-follow observation precedes fresh admission capture;
        no filesystem work or await occurs in the evidence transaction. These
        are cooperative bookends, never a racing-rename fence. Return only after
        the admission context has positively committed, including on replay.
        """
        from runtime.workflows.sequential_definition import _json
        from runtime.workflows.sequential_repository_subject import (
            read_repository_subject, repository_hold_body, repository_hold_id, same_subject, subject_id,
        )
        from runtime.workflows.sequential_run_validation import validate_selected_run_uncommitted
        saved_hold: list[bytes] = []

        def replay_hold(conn: sqlite3.Connection, run: dict, visit: dict, compiled: CompiledDefinition,
                        budget: _ReadBudget, context: dict, origin: str | None) -> None:
            if run['state'] != 'held':
                return
            from runtime.workflows.sequential_business_hold import read_hold_rows
            validate_selected_run_uncommitted(conn, org_slug=self.org.slug, run_id=run['id'], scope='evidence')
            rows = read_hold_rows(conn, run['id'], budget)
            if len(rows) != 1:
                raise SequentialRefusal('sequential_repository_hold_unavailable')
            value = read_repository_preflight(_bytes(_json(rows[0]['evidence_bytes'], 16384)['observation']))
            if value.request_digest != hashlib.sha256(_bytes(request.model_dump())).hexdigest():
                raise SequentialRefusal('sequential_repository_hold_conflict')
            saved_hold.append(rows[0]['evidence_bytes'])

        self._selected(task_id, principal, session_id, request, allow_held=True, consume=replay_hold)
        if saved_hold:
            return saved_hold[0]  # Historical acknowledgement; never releases editing.
        raw = self.resolve(task_id=task_id, principal=principal, session_id=session_id, request=request)
        receipt = read_repository_preflight(raw)
        # Repeat the exact current observation immediately before fresh admission.
        # Both Git commands and their filesystem bookends stay outside ownership.
        context, origin = self._selected(task_id, principal, session_id, request)
        observed = None
        try:
            observed = _observe(self.org.root, self.org.slug, principal, origin, request)
        except _ObservationHeld as exc:
            if receipt.disposition != 'Held' or receipt.cause.code != exc.code:
                raise SequentialRefusal('sequential_repository_observation_changed') from None
        except (OSError, UnicodeError, subprocess.SubprocessError, WorkflowRepositoryError):
            if receipt.disposition != 'Held' or receipt.cause.code != 'repository_unavailable':
                raise SequentialRefusal('sequential_repository_observation_changed') from None
        if observed != receipt.subject:
            raise SequentialRefusal('sequential_repository_observation_changed')
        result: list[bytes] = []

        def consume(conn: sqlite3.Connection, run: dict, visit: dict, compiled: CompiledDefinition,
                    budget: _ReadBudget, current: dict, current_origin: str | None) -> None:
            original_context = {key: getattr(receipt, key) for key in context}
            if (current != context or current != original_context or current_origin != origin):
                raise SequentialRefusal('sequential_repository_authority_changed')
            validate_selected_run_uncommitted(conn, org_slug=self.org.slug, run_id=run['id'], scope='session')
            bound = read_repository_subject(conn, run, compiled, budget)
            if receipt.disposition == 'Held' or bound is not None and not same_subject(bound.subject, receipt.subject):
                cause = receipt.cause.code if receipt.cause is not None else 'sequential_repository_subject_changed'
                key = repository_hold_id(run['id'], visit['id'])
                body = repository_hold_body(run=run, visit=visit, compiled=compiled, receipt=receipt,
                    bound_digest=None if bound is None else hashlib.sha256(_bytes(bound.model_dump())).hexdigest(), cause=cause)
                value = _bytes(body)
                check_evidence_size(value)
                changed_visit = conn.execute("UPDATE workflow_seq_visits SET state='held' WHERE id=? AND run_id=? "
                    "AND state='running' AND selected=1 AND session_id=? AND result_id IS NULL",
                    (visit['id'], run['id'], session_id))
                changed_run = conn.execute("UPDATE workflow_seq_runs SET state='held' WHERE id=? AND state='active' "
                    'AND active_visit_id=? AND cas=? AND event_count=? AND last_event_id=?',
                    (run['id'], visit['id'], run['cas'], run['event_count'], run['last_event_id']))
                if changed_visit.rowcount != 1 or changed_run.rowcount != 1:
                    raise SequentialRefusal('sequential_repository_selection_changed')
                visit_id, kind = visit['id'], 'observation'
            elif bound is not None:
                # Preserve original issuer/authority bytes even on a correction visit.
                result.append(_bytes(bound.model_dump()))
                return
            else:
                key, visit_id, kind, value = subject_id(run['id']), None, 'preflight', raw
            inserted = conn.execute('INSERT INTO workflow_seq_evidence '
                '(id,run_id,visit_id,kind,evidence_bytes,evidence_digest) VALUES(?,?,?,?,?,?)',
                (key, run['id'], visit_id, kind, value, hashlib.sha256(value).hexdigest()))
            if inserted.rowcount != 1:
                raise SequentialRefusal('sequential_repository_selection_changed')
            validate_selected_run_uncommitted(conn, org_slug=self.org.slug, run_id=run['id'], scope='evidence',
                                              evidence_ids=(key,))
            result.append(value)

        self._selected(task_id, principal, session_id, request, consume=consume)
        return result[0]  # No editing release or durable-Held claim before COMMIT.
