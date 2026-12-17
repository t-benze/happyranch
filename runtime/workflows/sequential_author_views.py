"""Founder-only views of immutable original receipts and active heads."""
from __future__ import annotations

import os
import sqlite3
from contextlib import ExitStack
from typing import Any, Callable

from runtime.workflows.sequential_authoring import _operation, _one, audit_record
from runtime.workflows.sequential_coding_evidence import _current_authority
from runtime.workflows.sequential_engine import _engine_rows
from runtime.workflows.sequential_history import (
    _ReadBudget, _bytes, _json, _require, _sql_budget, read_sequential_history, read_sequential_layout,
)
from runtime.workflows.sequential_release import STAGED_GENERIC
from runtime.workflows.sequential_setup_history import current_settings, read_setup_history
from runtime.workflows.sequential_views import ProjectionRefusal


def _heads(conn: sqlite3.Connection, slug: str, budget: _ReadBudget, after: str,
           *, columns: tuple[str, ...] | None = None) -> list[dict]:
    # Seek once per identity on both unique indexes. A missing partner is
    # corruption, never a reason to omit an authored head from the catalog.
    rows = []
    cursor = after
    for _ in range(3):
        found = _engine_rows(conn, 'workflow_seq_definitions', budget,
            "rowid=(SELECT rowid FROM workflow_seq_definitions WHERE identity>? AND identity>='org/' "
            "AND identity<'org0' ORDER BY identity LIMIT 1)", (cursor,), columns=('identity',))
        links = _engine_rows(conn, 'workflow_seq_author_versions', budget,
            'rowid=(SELECT rowid FROM workflow_seq_author_versions WHERE org_slug=? AND identity>? '
            'ORDER BY identity LIMIT 1)', (slug, cursor), columns=('identity',))
        _require(found == links, 'author_link_conflict')
        if not found:
            break
        cursor = found[0]['identity']
        head = _engine_rows(conn, 'workflow_seq_definitions', budget,
            'rowid=(SELECT rowid FROM workflow_seq_definitions WHERE identity=? ORDER BY version DESC LIMIT 1)',
            (cursor,), columns=columns)
        _require(len(head) == 1, 'author_link_conflict')
        rows.append(head[0])
    return rows


def _project(conn: sqlite3.Connection, slug: str, budget: _ReadBudget, row: dict, detail: bool) -> dict | None:
    identity, version = row['identity'], row['version']
    preset = STAGED_GENERIC.get((identity, version))
    graph = _json(row['definition_bytes'], 1048576)
    result = dict(identity=identity, version=version, definition_id=row['id'],
                  definition_digest=row['definition_digest'], source_digest=row['source_digest'],
                  name=graph['description'], node_count=len(graph['nodes']))
    retired = _engine_rows(conn, 'workflow_seq_retirements', budget, 'org_slug=? AND identity=?', (slug, identity))
    link = None
    if preset:
        # _check authenticates both literal package hashes via reserved_pin.
        # Do not read package files while holding the publisher lock.
        _require(preset.pin.definition_digest == row['definition_digest'], 'author_pin_conflict')
        result.update(origin='release', actions=['view'], node_names=[n['id'] for n in graph['nodes']],
                      path_count=sum(len(n['outcomes']) for n in graph['nodes']))
        if detail:
            result['definition'] = graph
    elif identity.startswith('org/'):
        # The retirement audit verifies the saved document. Only visible heads need a copy for display.
        links = _engine_rows(conn, 'workflow_seq_author_versions', budget,
            'rowid=(SELECT rowid FROM workflow_seq_author_versions WHERE org_slug=? AND identity=? '
            'ORDER BY version DESC LIMIT 1)', (slug, identity), omit=('document_bytes',) if retired else ())
        _require(len(links) == 1, 'author_link_conflict')
        link = links[0]
        if link['version'] != version and detail:
            return None
        current = current_settings(conn, slug, identity, budget)
        _require(link['definition_id'] == row['id'] and len(current) == 1
                 and current[0]['definition_id'] == row['id'], 'author_settings_conflict')
    else:
        return None
    if retired:
        audit_record(conn, slug, 'retirements', retired[0], budget)
        return None
    if link is not None:
        # The creator belongs to version one, including after a Founder edit.
        first = link if version == 1 else _one(conn, 'workflow_seq_author_versions', budget,
            'org_slug=? AND identity=? AND version=1', (slug, identity))
        original = _operation(conn, slug, first['operation_key'], budget, first['principal'])
        _require(original is not None and original[1]['definition_id'] == first['definition_id']
                 and original[1]['action'] == 'save', 'author_link_conflict')
        creator = original[1].get('provenance')
        result['created_by'] = (dict(kind='agent', agent_id=creator['agent_id'], task_id=creator['task_id'])
                                if creator else dict(kind='founder'))
        doc = _json(link['document_bytes'], 98304)
        result.update(origin='org', actions=['view', 'edit'], node_names=[n['name'].strip() for n in doc['nodes']],
                      path_count=sum(len(n['paths']) for n in doc['nodes']))
        if detail:
            result.update(document=doc, high_water=link['high_water'],
                          resolved=[_json(n['responsibilities'][1].encode(), 16384) for n in graph['nodes']])
    if identity.startswith('org/') or identity == 'release/happyranch/coding':
        result['actions'].append('retire')
    return result


def _list_revision(conn: sqlite3.Connection, slug: str) -> tuple | None:
    """Observe the whole pinned database, including native and retained readers."""
    from runtime.infrastructure.workflow_schema_load import _bookend, _default_policy

    # Compare data_version only on the very same connection. total_changes
    # covers its own DML. The bookend also binds schema, attachments, SQLite
    # options and limits. File stamps are extra invalidators, never the proof.
    state = _bookend(conn)
    if (state is None or not conn.in_transaction or not _default_policy()
            or conn.row_factory not in (None, sqlite3.Row)):
        return None
    try:
        if (conn.execute('PRAGMA main.journal_mode').fetchone()[0] != 'wal'
                or conn.execute('SELECT 1 FROM sqlite_temp_schema LIMIT 1').fetchone()):
            return None
        path = conn.execute('PRAGMA database_list').fetchone()[2]
        files = []
        for name in (path, path + '-wal'):
            info = os.stat(name)
            files.append((info.st_dev, info.st_ino, info.st_size, info.st_ctime_ns, info.st_mtime_ns))
    except (OSError, sqlite3.Error, TypeError, IndexError, ValueError):
        return None
    return os.getpid(), slug, state, tuple(files)


def _read(conn: sqlite3.Connection, slug: str, budget: _ReadBudget, kind: str, key: str,
          *, cache_owner: Any = None) -> dict:
    layout = read_sequential_layout(conn, deadline=budget.deadline)
    _require(layout.authoring, 'migration_required')
    full_checked = False

    def _check(ids: set[str], *, catalog: bool = False, include_current: bool = True) -> None:
        nonlocal full_checked
        checked = read_setup_history(conn, expected_org_slug=slug, deadline=budget.deadline,
                                     definition_ids=frozenset(ids), catalog=catalog, include_current=include_current)
        # The compatibility reader covers every definition in this request's pinned snapshot.
        if checked is None and not full_checked:
            revision = previous = None
            if kind == 'list' and not layout.pending and cache_owner is not None:
                revision = _list_revision(conn, slug)
                previous = getattr(cache_owner, '_author_list_revision', None)
                cache_owner._author_list_revision = None
            if revision is None or revision != previous:
                read_sequential_history(conn, expected_org_slug=slug, deadline=budget.deadline)
            if revision is not None and revision == _list_revision(conn, slug):
                cache_owner._author_list_revision = revision
            full_checked = True

    if kind == 'operation':
        original = _operation(conn, slug, key, budget)
        if original is None:
            raise ProjectionRefusal('operation_not_found', 404)
        _check({original[1]['definition_id']}, include_current=False)
        return original[1]
    if kind == 'detail':
        rows = _engine_rows(conn, 'workflow_seq_definitions', budget, 'id=?', (key,))
        if rows:
            _check({key})
            result = _project(conn, slug, budget, rows[0], True)
            if result:
                return result
        raise ProjectionRefusal('workflow_not_found', 404)
    rows = _heads(conn, slug, budget, key)
    after = rows[1]['identity'] if len(rows) > 2 else None
    rows = rows[:2]
    if not key:
        _check(set(), catalog=True)
        for pin in STAGED_GENERIC:
            rows.extend(_engine_rows(conn, 'workflow_seq_definitions', budget, 'identity=? AND version=?', pin))
    result = []
    for row in rows:
        _check({row['id']})
        item = _project(conn, slug, budget, row, False)
        if item:
            result.append(item)
    return dict(workflows=result, next_after=after)


async def read_authoring(org: Any, kind: str, key: str, revalidate: Callable[[], None]) -> dict:
    authority, budget = org.workflow_authority, _ReadBudget()
    _require(authority._db is org.db and authority._org_slug == org.slug
             and org.db._task_ownership_org == org.slug, 'author_owner_invalid')
    capture = authority.capture_admission()
    async with authority._async_writer_lock, org.teams_lock, org.db_lock:
        with ExitStack() as locks:
            for name in capture.profile_names:
                locks.enter_context(authority._profile_coordinator.profile_read(name))
            locks.enter_context(authority._publisher_lock)
            # A joined transaction may contain writes that later roll back
            # without changing total_changes. Never reuse or publish from it.
            cache_owner = None
            if kind == 'list':
                locks.enter_context(org.db._lock)
                if not org.db._conn.in_transaction:
                    cache_owner = authority
            conn = locks.enter_context(org.db.coherent_read_view())
            locks.enter_context(_sql_budget(conn, budget))
            revalidate()
            _current_authority(conn, authority, capture, budget)
            result = _read(conn, org.slug, budget, kind, key, cache_owner=cache_owner)
            budget.reserve(96 * len(_bytes(result)) + 4096)
            _current_authority(conn, authority, capture, budget)
            revalidate()
            return result
