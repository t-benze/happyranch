"""Declarative host-admission causes, parsed by check_admission_causes.py only.

No runtime consumer. Bounds describe existing ownership, not automatic expiry:
unknown host identity can remain closed indefinitely until fresh proof exists.
A 60-second retry interval is not a 60-second clearing guarantee.
"""

from __future__ import annotations

ADMISSION_CAUSES = {
    "measurement_unhealthy": {
        "clearer": "runtime.orchestrator.host_supervisor:ResidueAccountant.handle_successful_reprobe",
        "clear_call": "_recompute_best_effort_block_locked",
        "max_duration": "Conditional: exact cause/generation reprobe; no finite bound while measurement is unknown.",
    },
    "guaranteed_cleanup_residue": {
        "clearer": "runtime.orchestrator.host_supervisor:ResidueAccountant.handle_survivor_exit",
        "clear_call": "_recompute_block_locked",
        "max_duration": "Conditional: all guaranteed survivors proven exited or acknowledged with verified evidence.",
    },
    "survivor_threshold_exceeded": {
        "clearer": "runtime.orchestrator.host_supervisor:ResidueAccountant.handle_survivor_exit",
        "clear_call": "_recompute_block_locked",
        "max_duration": "Conditional: verified survivor count drops to policy threshold; no expiry for live survivors.",
    },
    "cleanup_discovery": {
        "clearer": "runtime.daemon.host_cleanup_recovery:HostCleanupRecovery._discover",
        "clear_call": "handle_successful_reprobe",
        "max_duration": "Conditional: complete bounded spool discovery; recovery retries at intervals up to 60 seconds.",
    },
    "task_cleanup_capture_pending": {
        "clearer": "runtime.daemon.host_cleanup_recovery:HostCleanupRecovery.bind_orgs.capture_task_boundary",
        "clear_call": "handle_successful_reprobe",
        "max_duration": "Conditional: all startup task boundaries captured; recovery retries until capture succeeds.",
    },
    "cleanup_arm_pending": {
        "clearer": "runtime.daemon.host_cleanup_recovery:HostCleanupRecovery.arm",
        "clear_call": "handle_successful_reprobe",
        "max_duration": "Conditional: arm publication completes, or retained pending record recovers; no unsafe expiry.",
    },
    "cleanup_binding_unavailable": {
        "clearer": "runtime.daemon.host_cleanup_recovery:HostCleanupRecovery.returned",
        "clear_call": "handle_successful_reprobe",
        "generation": "bind_generation",
        "max_duration": "Conditional: quiescent original attempt retires and exact bind generation compare-clears (#2048); otherwise recovery owns it.",
    },
    "cleanup_arm_unavailable": {
        "clearer": "runtime.daemon.host_cleanup_recovery:HostCleanupRecovery.turn",
        "clear_call": "handle_successful_reprobe",
        "max_duration": "Conditional: pending arm reconciles with positive no-launch/native proof; retries up to 60 seconds apart.",
    },
    "cleanup_identity_unavailable": {
        "clearer": "runtime.daemon.host_cleanup_recovery:HostCleanupRecovery.turn",
        "clear_call": "handle_successful_reprobe",
        "max_duration": "Conditional: complete remembered identity proof; missing coverage may remain closed indefinitely.",
    },
    "cleanup_incomplete": {
        "clearer": "runtime.daemon.host_cleanup_recovery:HostCleanupRecovery.turn",
        "clear_call": "handle_successful_reprobe",
        "max_duration": "Conditional: exact native cleanup and durable closure proof; retries up to 60 seconds apart.",
    },
    "cleanup_exception": {
        "clearer": "runtime.daemon.host_cleanup_recovery:HostCleanupRecovery.turn",
        "clear_call": "handle_successful_reprobe",
        "max_duration": "Conditional: exact native cleanup and durable closure proof; retries up to 60 seconds apart.",
    },
    "cleanup_pending": {
        "clearer": "runtime.daemon.host_cleanup_recovery:HostCleanupRecovery.turn",
        "clear_call": "handle_successful_reprobe",
        "max_duration": "Conditional: exact native cleanup and durable closure proof; retries up to 60 seconds apart.",
    },
    "cleanup_retry_unavailable": {
        "clearer": "runtime.daemon.host_cleanup_recovery:HostCleanupRecovery.turn",
        "clear_call": "handle_successful_reprobe",
        "max_duration": "Conditional: subsequent recovery succeeds with complete proof; retries up to 60 seconds apart.",
    },
    "cleanup_return_unavailable": {
        "clearer": "runtime.daemon.host_cleanup_recovery:HostCleanupRecovery.turn",
        "clear_call": "handle_successful_reprobe",
        "max_duration": "Conditional: retained returned record reconciles and retires; no expiry without proof.",
    },
    "cleanup_publication_unavailable": {
        "clearer": "runtime.daemon.host_cleanup_recovery:HostCleanupRecovery.turn",
        "clear_call": "handle_successful_reprobe",
        "max_duration": "Conditional: retained unpublished closure is reconciled and retired; retries up to 60 seconds apart.",
    },
    "cleanup_failed": {
        "clearer": "runtime.daemon.host_cleanup_recovery:HostCleanupRecovery.turn",
        "clear_call": "handle_successful_reprobe",
        "max_duration": "Conditional: retained cleanup record obtains exact native proof and retires; no unsafe expiry.",
    },
}

# Dynamic gate assignments only forward causes already checked at producers.
DYNAMIC_CAUSES = {
    "runtime/orchestrator/host_supervisor.py:ResidueAccountant.evaluate:reason":
        "Forwards _gate_reason, whose closing assignments are scanned against this registry.",
    "runtime/orchestrator/host_supervisor.py:ResidueAccountant.note_measurement_failure:reason":
        "Forwards the reason argument; every note_measurement_failure producer is scanned across runtime.",
    "runtime/orchestrator/host_supervisor.py:ResidueAccountant._recompute_block_locked:next(iter(self._cleanup_causes.values()))[1]":
        "Replays a stored cause inserted only by the scanned note_measurement_failure boundary.",
}
