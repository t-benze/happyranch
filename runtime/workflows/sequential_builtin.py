"""Qualified, definition-only registration of the literal reviewed catalog.

Missing defaults mean Disabled and unset roles. This owner never allocates
settings, admission, runs or tasks, and never repairs a conflicting definition.
"""
from __future__ import annotations

import sqlite3
from typing import Any

from runtime.orchestrator.producer_move import native_writer, owner_for
from runtime.workflows.coding_builtin import _Deferred, _NativeCensusBudget, _RegistrationPhase
from runtime.workflows.coding_authority_history import _Budget
from runtime.workflows.sequential_definition import CompiledDefinition, GenericCompiledDefinition
from runtime.workflows.sequential_engine import _engine_rows, _identity
from runtime.workflows.sequential_history import _ReadBudget, _sql_budget
from runtime.workflows.sequential_task_history import read_write_history
from runtime.workflows.sequential_setup_history import read_setup_history
from runtime.workflows.sequential_release import (
    MANIFEST, STAGED_GENERIC, check_release_links, reserved_pin, manifest_entry, select_bundled_release, staged_entry, select_staged_release,
)

# Compatibility projection of the public @1 manifest; staged v3 is deliberately absent.
PRESET_CATALOG = tuple((entry.pin.identity, entry.pin.version,
    entry.pin.source_digest, entry.pin.definition_digest) for entry in MANIFEST.values())


def preset_catalog() -> tuple[CompiledDefinition | GenericCompiledDefinition, ...]:
    """Read public and registration-only staged resources outside database scopes."""
    return (tuple(select_bundled_release(entry.pin) for entry in MANIFEST.values())
            + tuple(select_staged_release(entry.pin) for entry in STAGED_GENERIC.values()))


def inspect_definition(conn: sqlite3.Connection, compiled: CompiledDefinition | GenericCompiledDefinition,
                       budget: _ReadBudget) -> tuple[dict, bool]:
    """Shared live/offline exact immutable-row selection; no writes."""
    pin = compiled.pin
    if isinstance(compiled, GenericCompiledDefinition):
        staged_entry(pin)
    else:
        manifest_entry(pin)
    definitions = _engine_rows(conn, 'workflow_seq_definitions', budget,
        'definition_digest=? OR (identity=? AND version=?) OR id=?',
        (pin.definition_digest, pin.identity, pin.version, _identity('definition', pin.definition_digest)))
    definition = dict(id=_identity('definition', pin.definition_digest), identity=pin.identity,
        version=pin.version, definition_bytes=compiled.raw, definition_digest=pin.definition_digest,
        source_digest=pin.source_digest, compiler_pin=pin.compiler, validator_pin=pin.validator,
        interpreter_pin=pin.interpreter, capability_pin=pin.capabilities)
    if definitions:
        # Compatible existing publishers may use another immutable row ID.
        definition['id'] = definitions[0]['id']
        if len(definitions) != 1 or definitions[0] != definition:
            raise ValueError('sequential_coding_definition_conflict')
    canonical = reserved_pin(definition['id'], compiled)
    if canonical is None:
        raise ValueError('sequential_coding_definition_conflict')
    check_release_links(conn, definition['id'], canonical)
    return definition, bool(definitions)


class SequentialBuiltinStore:
    def __init__(self, org: Any) -> None:
        self.org, self.db = org, org.db
        self.catalog = preset_catalog()

    def ensure_registered(self) -> None:
        """One attempt after real load/recovery; exact existing rows write zero.

        Definition registration uses the existing bounded native census/safety
        owner without moving its implementation or changing its module globals.
        Its live reservation is nondurable: definition bytes are the only DML.
        Publisher and database locks serialize the original readiness capture,
        reservation and owning transaction; no authority is published here.
        """
        db, authority = self.db, self.org.workflow_authority
        budget = _ReadBudget()
        retained = _Budget()
        phase = _RegistrationPhase(authority, db)
        try:
            with phase.publisher, phase.database:
                if db._conn.in_transaction:
                    raise ValueError('sequential_builtin_caller_transaction')
                phase.capture(db)
                # Legacy orgs stay legacy; an absent DB/table never proves freshness.
                if db._conn.execute("SELECT 1 FROM sqlite_schema WHERE name='workflow_seq_schema_versions'").fetchone() is None:
                    return
                with db.workflow_schema_transaction() as conn, _sql_budget(conn, budget):
                    pending = [compiled for compiled in self.catalog
                               if not inspect_definition(conn, compiled, budget)[1]]
                if not pending:
                    return
                if self.org._startup_publication_held or self.org._startup_authority_error is not None:
                    return
                ready = authority.verify_admission_ready()
                pointer = authority._pointer(db._conn, authority.namespace)
                admission = owner_for(db)
                if admission is None:
                    raise ValueError('sequential_builtin_native_owner_unavailable')
                census, states = _NativeCensusBudget(), {}
                native = self.org.workflow_coding_builtin
                # No transaction/lease is open while the actual file/cache readiness
                # is checked above. Subsequent qualification is SQL-only.
                with phase.transaction as conn, _sql_budget(conn, budget):
                    if conn is not phase.conn:
                        raise RuntimeError('sequential_builtin_connection_changed')
                    try:
                        after = native._native_suffix(conn, census, states, 0)
                        native._safety(conn, admission, states, census)
                    except _Deferred as exc:
                        phase.refusal = exc
                        raise
                phase.committed = True
                before = set(admission.writers)
                with native_writer(db, publisher='builtin_sequential_registration', durable=False):
                    added = set(admission.writers) - before
                    if owner_for(db) is not admission or len(added) != 1:
                        raise ValueError('sequential_builtin_native_owner_changed')
                    own = added.pop()
                    reservation = admission.writers[own]
                    if reservation != dict(owner_id=own, publisher='builtin_sequential_registration', agents=(), teams=()):
                        raise ValueError('sequential_builtin_native_owner_changed')
                    with db.workflow_schema_transaction() as conn:
                        with _sql_budget(conn, budget):
                            existing = [inspect_definition(conn, compiled, budget) for compiled in self.catalog]
                        definition_ids = frozenset(row['id'] for row, exists in existing if exists)
                        selected = read_setup_history(conn, expected_org_slug=self.org.slug,
                            definition_ids=definition_ids,
                            definition_identities=frozenset(item.pin.identity for item in self.catalog),
                            deadline=budget.deadline)
                        if selected is None:
                            with _sql_budget(conn, budget):
                                settings = frozenset(row['id'] for identity in {item.pin.identity for item in self.catalog}
                                    for row in _engine_rows(conn, 'workflow_seq_settings', budget,
                                        'org_slug=? AND definition_identity=?', (self.org.slug, identity)))
                            selected = read_write_history(conn, expected_org_slug=self.org.slug,
                                definition_ids=definition_ids, settings_ids=settings,
                                retained_budget=retained, deadline=budget.deadline)
                        if not selected.history.layout.sequential or selected.history.layout.ownership != 2:
                            raise ValueError('sequential_builtin_storage_required')
                        with _sql_budget(conn, budget):
                            after = native._native_suffix(conn, census, states, after)
                            native._safety(conn, admission, states, census, own=own)
                            if (authority._pointer(conn, authority.namespace) != pointer
                                    or authority._cache.get(ready.namespace) != (ready.generation, ready.snapshot_digest)):
                                raise ValueError('sequential_builtin_authority_changed')
                            changes, inserted = conn.total_changes, 0
                            for compiled in pending:
                                definition, exists = inspect_definition(conn, compiled, budget)
                                if not exists:
                                    columns = ','.join(definition)
                                    conn.execute(f'INSERT INTO workflow_seq_definitions ({columns}) '
                                        f'VALUES ({",".join("?" for _ in definition)})', tuple(definition.values()))
                                    inserted += 1
                            # Scoped source qualification authenticated catalog
                            # current settings/pins and the literal INSERT trigger/schema.
                            # Only compiled catalog bytes were appended. Verify that
                            # exact delta, not another full retained-history scan on
                            # the SAME bounded ledger (or a replenished allowance).
                            for compiled in pending:
                                if not inspect_definition(conn, compiled, budget)[1]:
                                    raise ValueError('sequential_builtin_target_missing')
                            if (conn.total_changes - changes != inserted
                                    or conn.execute('PRAGMA foreign_key_check(workflow_seq_definitions)').fetchone() is not None):
                                raise ValueError('sequential_builtin_target_mismatch')
                            native._native_suffix(conn, census, states, after)
                            native._safety(conn, admission, states, census, own=own)
                            if (owner_for(db) is not admission or admission.writers.get(own) is not reservation
                                    or authority._pointer(conn, authority.namespace) != pointer):
                                raise ValueError('sequential_builtin_qualification_changed')
                            budget.check()
        except _Deferred as exc:
            # Only the original preflight cutover refusal may leave ordinary
            # loading available. Reuse CodingBuiltinStore's positive proof of
            # cursor closure, rollback, connection identity and BOTH lock exits.
            # Native uncertainty and every later writer-phase refusal propagate.
            if str(exc) != 'cutover_in_progress' or not phase.rolled_back(db, exc):
                raise
            native._warn_deferred(exc)
