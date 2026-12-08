"""Declarative host-admission causes, validated by check_admission_causes.py.

The accountant reads scope policies at construction. Bounds are not expiry:
unknown host identity can remain closed indefinitely until fresh proof exists.
A 60-second retry interval is not a 60-second clearing guarantee.
"""

from __future__ import annotations

ADMISSION_CAUSES = {
    "measurement_unhealthy": {
        "scope_policy": 'attributed',
        "allowed_scopes": ['host', 'agent', 'session'],
        "attribution_owner": 'runtime.daemon.host_cleanup_recovery:HostCleanupRecovery._owner',
        "narrowing_proof_owner": 'runtime.daemon.host_cleanup_recovery:HostCleanupRecovery._narrow',
        "fallback_scope": 'host',
        "clearer": "runtime.orchestrator.host_supervisor:ResidueAccountant.handle_successful_reprobe",
        "clear_call": "_recompute_best_effort_block_locked",
        "max_duration": "Conditional: exact cause/generation reprobe; no finite bound while measurement is unknown.",
    },
    "guaranteed_cleanup_residue": {
        "scope_policy": 'attributed',
        "allowed_scopes": ['host', 'agent'],
        "attribution_owner": 'runtime.daemon.host_cleanup_recovery:HostCleanupRecovery._owner',
        "narrowing_proof_owner": 'runtime.daemon.host_cleanup_recovery:HostCleanupRecovery._narrow',
        "fallback_scope": 'host',
        "clearer": "runtime.orchestrator.host_supervisor:ResidueAccountant.handle_survivor_exit",
        "clear_call": "_recompute_block_locked",
        "max_duration": "Conditional: all guaranteed survivors proven exited or acknowledged with verified evidence.",
    },
    "survivor_threshold_exceeded": {
        "scope_policy": 'host',
        "allowed_scopes": ['host'],
        "attribution_owner": 'host infrastructure',
        "narrowing_proof_owner": 'none (host/org infrastructure cannot narrow)',
        "fallback_scope": 'host',
        "clearer": "runtime.orchestrator.host_supervisor:ResidueAccountant.handle_survivor_exit",
        "clear_call": "_recompute_block_locked",
        "max_duration": "Conditional: verified survivor count drops to policy threshold; no expiry for live survivors.",
    },
    "cleanup_discovery": {
        "scope_policy": 'host',
        "allowed_scopes": ['host'],
        "attribution_owner": 'host infrastructure',
        "narrowing_proof_owner": 'none (host/org infrastructure cannot narrow)',
        "fallback_scope": 'host',
        "clearer": "runtime.daemon.host_cleanup_recovery:HostCleanupRecovery._discover",
        "clear_call": "handle_successful_reprobe",
        "max_duration": "Conditional: complete bounded spool discovery; recovery retries at intervals up to 60 seconds.",
    },
    "task_cleanup_capture_pending": {
        "scope_policy": 'org',
        "allowed_scopes": ['host', 'org'],
        "attribution_owner": 'HostCleanupRecovery.bind_orgs current-startup root inventory, held-org fences and captured org/database',
        "narrowing_proof_owner": 'none (host/org infrastructure cannot narrow)',
        "fallback_scope": 'host',
        "clearer": "runtime.daemon.host_cleanup_recovery:HostCleanupRecovery.bind_orgs.capture_task_boundary",
        "clear_call": "handle_successful_reprobe",
        "max_duration": "Conditional: complete accounted startup inventory clears host token; each loaded org retries its own boundary capture. Known held orgs keep their existing org-admission fences.",
    },
    "cleanup_arm_pending": {
        "scope_policy": 'proven',
        "allowed_scopes": ['host', 'agent'],
        "attribution_owner": 'runtime.daemon.host_cleanup_recovery:HostCleanupRecovery._owner',
        "narrowing_proof_owner": 'runtime.daemon.host_cleanup_recovery:HostCleanupRecovery._narrow',
        "fallback_scope": 'host',
        "clearer": "runtime.daemon.host_cleanup_recovery:HostCleanupRecovery.arm",
        "clear_call": "handle_successful_reprobe",
        "max_duration": "Conditional: arm publication completes, or retained pending record recovers; no unsafe expiry.",
    },
    "cleanup_binding_unavailable": {
        "scope_policy": 'proven',
        "allowed_scopes": ['host', 'agent'],
        "attribution_owner": 'runtime.daemon.host_cleanup_recovery:HostCleanupRecovery._owner',
        "narrowing_proof_owner": 'runtime.daemon.host_cleanup_recovery:HostCleanupRecovery._narrow',
        "fallback_scope": 'host',
        "clearer": "runtime.daemon.host_cleanup_recovery:HostCleanupRecovery.returned",
        "clear_call": "handle_successful_reprobe",
        "generation": "bind_generation",
        "max_duration": "Conditional: quiescent original attempt retires and exact bind generation compare-clears (#2048); otherwise recovery owns it.",
    },
    "cleanup_arm_unavailable": {
        "scope_policy": 'proven',
        "allowed_scopes": ['host', 'agent'],
        "attribution_owner": 'runtime.daemon.host_cleanup_recovery:HostCleanupRecovery._owner',
        "narrowing_proof_owner": 'runtime.daemon.host_cleanup_recovery:HostCleanupRecovery._narrow',
        "fallback_scope": 'host',
        "clearer": "runtime.daemon.host_cleanup_recovery:HostCleanupRecovery.turn",
        "clear_call": "handle_successful_reprobe",
        "max_duration": "Conditional: pending arm reconciles with positive no-launch/native proof; retries up to 60 seconds apart.",
    },
    "cleanup_identity_unavailable": {
        "scope_policy": 'host',
        "allowed_scopes": ['host'],
        "attribution_owner": 'host infrastructure',
        "narrowing_proof_owner": 'none (host/org infrastructure cannot narrow)',
        "fallback_scope": 'host',
        "clearer": "runtime.daemon.host_cleanup_recovery:HostCleanupRecovery.turn",
        "clear_call": "handle_successful_reprobe",
        "max_duration": "Conditional: complete remembered identity proof; missing coverage may remain closed indefinitely.",
    },
    "cleanup_incomplete": {
        "scope_policy": 'attributed',
        "allowed_scopes": ['host', 'agent'],
        "attribution_owner": 'runtime.daemon.host_cleanup_recovery:HostCleanupRecovery._owner',
        "narrowing_proof_owner": 'runtime.daemon.host_cleanup_recovery:HostCleanupRecovery._narrow',
        "fallback_scope": 'host',
        "clearer": "runtime.daemon.host_cleanup_recovery:HostCleanupRecovery.turn",
        "clear_call": "handle_successful_reprobe",
        "max_duration": "Conditional: exact native cleanup and durable closure proof; retries up to 60 seconds apart.",
    },
    "cleanup_exception": {
        "scope_policy": 'attributed',
        "allowed_scopes": ['host', 'agent'],
        "attribution_owner": 'runtime.daemon.host_cleanup_recovery:HostCleanupRecovery._owner',
        "narrowing_proof_owner": 'runtime.daemon.host_cleanup_recovery:HostCleanupRecovery._narrow',
        "fallback_scope": 'host',
        "clearer": "runtime.daemon.host_cleanup_recovery:HostCleanupRecovery.turn",
        "clear_call": "handle_successful_reprobe",
        "max_duration": "Conditional: exact native cleanup and durable closure proof; retries up to 60 seconds apart.",
    },
    "cleanup_pending": {
        "scope_policy": 'proven',
        "allowed_scopes": ['host', 'agent'],
        "attribution_owner": 'runtime.daemon.host_cleanup_recovery:HostCleanupRecovery._owner',
        "narrowing_proof_owner": 'runtime.daemon.host_cleanup_recovery:HostCleanupRecovery._narrow',
        "fallback_scope": 'host',
        "clearer": "runtime.daemon.host_cleanup_recovery:HostCleanupRecovery.turn",
        "clear_call": "handle_successful_reprobe",
        "max_duration": "Conditional: exact native cleanup and durable closure proof; retries up to 60 seconds apart.",
    },
    "cleanup_retry_unavailable": {
        "scope_policy": 'attributed',
        "allowed_scopes": ['host', 'agent'],
        "attribution_owner": 'runtime.daemon.host_cleanup_recovery:HostCleanupRecovery._owner',
        "narrowing_proof_owner": 'runtime.daemon.host_cleanup_recovery:HostCleanupRecovery._narrow',
        "fallback_scope": 'host',
        "clearer": "runtime.daemon.host_cleanup_recovery:HostCleanupRecovery.turn",
        "clear_call": "handle_successful_reprobe",
        "max_duration": "Conditional: subsequent recovery succeeds with complete proof; retries up to 60 seconds apart.",
    },
    "cleanup_return_unavailable": {
        "scope_policy": 'attributed',
        "allowed_scopes": ['host', 'agent'],
        "attribution_owner": 'runtime.daemon.host_cleanup_recovery:HostCleanupRecovery._owner',
        "narrowing_proof_owner": 'runtime.daemon.host_cleanup_recovery:HostCleanupRecovery._narrow',
        "fallback_scope": 'host',
        "clearer": "runtime.daemon.host_cleanup_recovery:HostCleanupRecovery.turn",
        "clear_call": "handle_successful_reprobe",
        "max_duration": "Conditional: retained returned record reconciles and retires; no expiry without proof.",
    },
    "cleanup_publication_unavailable": {
        "scope_policy": 'attributed',
        "allowed_scopes": ['host', 'agent'],
        "attribution_owner": 'runtime.daemon.host_cleanup_recovery:HostCleanupRecovery._owner',
        "narrowing_proof_owner": 'runtime.daemon.host_cleanup_recovery:HostCleanupRecovery._narrow',
        "fallback_scope": 'host',
        "clearer": "runtime.daemon.host_cleanup_recovery:HostCleanupRecovery.turn",
        "clear_call": "handle_successful_reprobe",
        "max_duration": "Conditional: retained unpublished closure is reconciled and retired; retries up to 60 seconds apart.",
    },
    "cleanup_failed": {
        "scope_policy": 'attributed',
        "allowed_scopes": ['host', 'agent'],
        "attribution_owner": 'runtime.daemon.host_cleanup_recovery:HostCleanupRecovery._owner',
        "narrowing_proof_owner": 'runtime.daemon.host_cleanup_recovery:HostCleanupRecovery._narrow',
        "fallback_scope": 'host',
        "clearer": "runtime.daemon.host_cleanup_recovery:HostCleanupRecovery.turn",
        "clear_call": "handle_successful_reprobe",
        "max_duration": "Conditional: retained cleanup record obtains exact native proof and retires; no unsafe expiry.",
    },
}

# Dynamic gate assignments only forward causes already checked at producers.
DYNAMIC_CAUSES = {
    "runtime/orchestrator/host_supervisor.py:ResidueAccountant.note_measurement_failure:reason":
        "Every note_measurement_failure producer is scanned; runtime validates registered policy.",
    "runtime/orchestrator/host_supervisor.py:ResidueAccountant._evaluate_locked:matching[0].reason":
        "Replays the registered immutable cause table and derived survivor causes.",
    "runtime/orchestrator/host_supervisor.py:ResidueAccountant._recompute_block_locked:self._blocks[0].reason if self._blocks else None":
        "Aggregate representative of the same registered immutable causes.",
}

# Exact dynamic forwarding sites; the checker rejects other expressions.
DYNAMIC_SCOPES = {
    "runtime/orchestrator/host_supervisor.py:ResidueAccountant.note_measurement_failure:scope": {
        "allowed_scopes": ["host", "org", "agent", "session"],
        "justification": "Immutable cause construction after _validated_scope and no-narrowing-on-raise enforcement.",
    },
    "runtime/orchestrator/host_supervisor.py:ResidueAccountant._recompute_block_locked:scope": {
        "allowed_scopes": ["host", "agent"],
        "justification": "Derived guaranteed survivor scope from its retained validated ownership; cross-org/unknown uses literal host.",
    },
    "runtime/daemon/host_cleanup_recovery.py:HostCleanupRecovery._narrow:cleanup_scope(record, observation)": {
        "allowed_scopes": ["host", "agent"],
        "justification": "Fresh exact record/native proof and disk equality under _io; atomic token/revision compare-update.",
    },
    "runtime/daemon/host_cleanup_recovery.py:HostCleanupRecovery.finished:cleanup_scope(current, observation)": {
        "allowed_scopes": ["host", "agent"],
        "justification": "Current validated owner plus complete finish observation; existing wider cause cannot narrow at raise.",
    },
    "runtime/orchestrator/host_supervisor.py:_AttemptContext.finalize_once:scope": {
        "allowed_scopes": ["host", "agent"],
        "justification": "cleanup_scope validates original registered record against exact finish receipt; legacy stays host.",
    },
}

CAUSE_IDENTITIES = {
    "legacy": {"scope": "host", "clearer": "runtime.orchestrator.host_supervisor:ResidueAccountant.handle_successful_reprobe"},
    "sample:legacy": {"scope": "host", "clearer": "runtime.orchestrator.host_supervisor:HostSessionSupervisor.reconcile_legacy_sample"},
    "sample:<record_id>": {"scope": "agent/host", "clearer": "runtime.daemon.host_cleanup_recovery:HostCleanupRecovery._clear_sample"},
}
