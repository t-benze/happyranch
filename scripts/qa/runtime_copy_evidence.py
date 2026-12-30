"""Closed projections for restart evidence. Private handoff is never a report."""
from __future__ import annotations

import math
import re

if __package__:
    from .runtime_copy_recorder import LIMITS, STEPS
else:
    from runtime_copy_recorder import LIMITS, STEPS


def project(value: object, schema: object) -> object:
    """Only declared positions survive. An unexpected type is unknown."""
    if value is None:
        return None
    if isinstance(schema, dict):
        return ({key: project(value[key], rule) for key, rule in schema.items() if key in value}
                if type(value) is dict else None)
    if isinstance(schema, list):
        return [project(item, schema[0]) for item in value] if type(value) is list else None
    if schema is bool:
        return value if type(value) is bool else None
    if schema is int:
        return value if type(value) is int and -(2**63) <= value < 2**63 else None
    if schema is float:
        return value if type(value) in (int, float) and 0 <= value < 2**63 and math.isfinite(value) else None
    if type(value) is not str:
        return None
    if isinstance(schema, re.Pattern):
        return value if schema.fullmatch(value) else None
    return value if value in schema else None


def fields(names: str, rule: object = bool) -> dict:
    return dict.fromkeys(names.split(), rule)


QUERY_LINE = (r'offline|running|degraded|starting|initializing|maintenance|stopping|unknown|\[redacted\]|'
              r'Failed to connect to bus: (?:No such file or directory|Connection refused|No medium found|No data available)|'
              r'Failed to connect to system scope bus via local transport: No such file or directory')
QUERY = re.compile(rf'(?:(?:{QUERY_LINE})(?:\n|$)){{0,4}}')
OUTCOME = ('PASS', 'FAIL', 'NOT RUN', 'NOT EXERCISED')
ERRORS = set("""JSONDecodeError OSError PermissionError FileNotFoundError ProcessLookupError TimeoutExpired
TimeoutError ValueError RuntimeError KeyError TypeError OperationalError DatabaseError IntegrityError
FileExistsError URLError ConnectionError UnicodeDecodeError other""".split())
FAILURES = ERRORS | set("""integrity_companion_failed integrity_companion_cleanup_unresolved
synthetic_copy_failed venue_failed_before_observations runtime_tree_deletion_failed
active_not_registered adapter_artifact_hash_changed adapter_executable_not_absolute adapter_not_captured
binary_registry_outside_copy_view capture_source_unreadable cleanup_spool_contains_database
cleanup_spool_symlink cleanup_spool_unsupported_entry configuration_outside_copy_view
configuration_symlink_escapes_capture copied_endpoint_present copy_crash_not_sigkill
copy_mount_identity_mismatch daemon_not_serving daemon_observations_unavailable delegated_root_mismatch
delegated_root_not_evacuated delegated_root_occupied delegation_unavailable diagnostic_cgroup_path_invalid
diagnostic_cgroup_root_unexpected diagnostic_scope_budget_exceeded diagnostic_scope_name_invalid
evidence_inside_runtime_tree evidence_multiply_linked evidence_overlaps_live_state evidence_requires_json
external_adapter_copy_failed external_adapter_missing external_adapter_outside_hidden_home
foreign_scope_member host_manager_endpoint_visible host_manager_socket_reused host_pid_check_unavailable
host_pid_signalable host_pid_visible host_system_manager_reachable host_system_manager_visible
insufficient_target_space integrity_log_unavailable invalid_adapter_artifact invalid_adapter_entry
invalid_adapter_store invalid_owned_signal invalid_qa_task_id invalid_smoke_identity
live_admission_observation_unavailable live_audit_unavailable live_binding_entry_budget_exceeded
live_database_outside_home live_native_binding_ambiguous live_process_observation_failed
live_unit_observation_failed manager_peer_not_private namespace_not_private namespace_root_not_delegated_root
native_backend_unavailable native_probe_failed not_bwrap_pid_namespace not_exact_delegated_scope
org_admission_observation_unavailable outer_signal_scope_unavailable owned_scope_members_unavailable
owned_scope_root_still_occupied pre_smoke_cgroup_diagnostic_unavailable private_adapter_hash_changed
private_adapter_missing private_adapter_mount_mismatch private_bus_failed private_cgroup_identity_changed
private_cgroup_namespace_not_ready private_manager_failed private_manager_not_running
producer_interface_changed qa_host_credentials qa_host_pid_visible qa_requires_bwrap qa_requires_private_bus
qa_requires_private_namespaces quarantine_not_complete registered_runtime_not_captured registry_missing_active
registry_missing_registered required_controllers_not_delegated required_subtree_controllers_unavailable
runtime_copy_jobs_disabled runtime_outside_copy_view runtime_tree_contains_mount
runtime_tree_crosses_filesystem runtime_tree_identity_changed runtime_tree_size_unavailable
runtime_tree_still_present signal_child_identity_unavailable signal_outside_owned_scope
signal_scope_unqualified smoke_agent_missing smoke_org_held_or_unloaded smoke_requires_agent_without_repos
smoke_requires_builtin_executor sqlite_backup_deadline sqlite_copy_failed supervisor_leaf_mismatch
system_bus_address_invalid system_bus_transport_unsupported system_manager_endpoint_check_unavailable
system_manager_marker_preexists target_already_exists target_outside_qa_root target_overlaps_live
unfinished_executor_still_present unfinished_session_not_observed unfinished_session_recovery_unobserved
unfinished_session_setup_failed unfinished_task_create_failed unsafe_copy_binary_registry unsafe_copy_home
unsafe_live_home_mode_owner unsafe_mount_view unsafe_sqlite_error_path
""".split())
HOLD = set("""org_database_busy org_database_corrupt org_database_full org_database_interrupted
org_database_io org_database_unavailable org_filesystem_unavailable org_load_refused
org_startup_unavailable runtime_attachment_unavailable profile_org_unavailable profile_startup_unavailable
startup_attachment_held runner_admission_closed profile_consumer_changed profile_consumer_unloaded
profile_dependency_incoherent profile_operation_missing profile_operation_incoherent profile_operation_members_unknown
profile_org_database_unavailable profile_org_filesystem_unavailable profile_org_refused unclassified_inherited_hold
profile_coordinator_unavailable profile_generation_stale unavailable none""".split())
READER = {
    **fields('schema_only pending operational acquisition transaction deadline_predicate eligible defer_attempted '
             'installed light_pending'),
    **fields('first_wait_steps locator_steps light_reads discoveries locators', int),
    'selection': ('light', 'full', 'reused'), 'degraded_audit': ('degraded',),
    'final_audit': ('validated', 'unavailable'),
    'error': {**fields('sqlite_code steps limit', int), **fields('deadline_reached interrupted original_meter'),
              'stage': ('wait', 'closed', 'resumed', 'receipt', 'reader'),
              'dimension': ('deadline', 'sql'), 'cause': ('exhaustion', 'absent', 'other')}}
TRACE = {'ready_reason': ('key_locked', 'store_unavailable'), **fields('joined in_flight'), **fields('last refusal missing', STEPS),
         'steps': dict.fromkeys((*STEPS, 'receipt', 'publisher'), bool)}
OBSERVATION = {
    **fields('session_present marker_present marker_valid task_match digest_match scope_flag claim_match timely '
             'identity live generation membership'), **dict.fromkeys(LIMITS, bool),
    'status': ('pending', 'in_progress', 'completed', 'failed', 'blocked', 'cancelled', 'escalated'),
    'trace': TRACE}
VALIDATION = {**fields('started_degraded background_finished'), 'validation_seconds': float,
              'reason': ('coding_startup_validation_pending', 'coding_startup_validation_exhausted',
                         'coding_startup_validation_invalid')}
SIGNAL = {'operation': ('kill', 'terminate'), **fields('direct_popen_child within_owned_cgroup')}
SITE = {'file': re.compile(r'runtime/[A-Za-z0-9_/]+[.]py'), 'function': re.compile(r'[A-Za-z0-9_<>]+'), 'line': int}
SLUG = re.compile('[a-z0-9-]{1,40}')
DIAGNOSTIC = {'org': SLUG, 'category': HOLD, 'detail_code': HOLD, 'startup_step': SITE['function'],
              'exception_class': ERRORS | {'OrgConsistencyError', 'ProfileCoordinatorError'},
              'startup_stack': [SITE], 'startup_site': re.compile(r'runtime/[A-Za-z0-9_/]+[.]py:[0-9]+')}
CAPACITY = {**fields('source_bytes external_adapter_bytes margin_bytes needed_bytes available_bytes', int),
            'target_is_tmpfs': bool, 'warning': ('tmpfs_target_quota_may_reduce_available_space',)}
CONTROLLERS = re.compile(r'(?:(?:cpu|cpuset|io|memory|pids|hugetlb|rdma|misc|dmem) ?){0,9}')
LIMIT = re.compile(r'[0-9]{1,20}|max|infinity|\[redacted\]')
CGROUP = {
    'phase': ('task', 'light', 'native_probe_before_smoke'), 'diagnostic_failure': ERRORS,
    'backend_root': ('/sys/fs/cgroup',), 'expected': dict.fromkeys(LIMITS, int),
    'levels': [{'depth': int, 'files': {name: {'exists': bool, 'errno': int,
                'value': LIMIT if name in LIMITS else CONTROLLERS}
                for name in (*LIMITS, 'cgroup.controllers', 'cgroup.subtree_control')}}],
    'systemctl_properties': {**fields('MemoryHigh MemoryMax TasksMax', LIMIT),
        'Delegate': ('yes', 'no', '[redacted]'), 'DelegateControllers': CONTROLLERS,
        'control_group_matches_requested': bool},
    **fields('systemctl_exit_code cgroup2_mount_count', int),
    **fields('proc_self_cgroup_observed envelope_applied'),
    'enforcement_detail': re.compile(r"envelope-applied|\[redacted\]|(?:(?:memory[.](?:high|max)|pids[.]max)="
                                     r"(?:None|'[0-9]{1,20}'|'max') [(]want [0-9]{1,20}[)](?:; )?){1,3}")}
LIVE = {**fields('daemon_identity_unchanged admission_observed admission_before admission_after '
                 'unit_set_unchanged session_process_set_unchanged all_differences_attributed'),
        **fields('units_added units_removed session_processes_before session_processes_after', int),
        **fields('health_before health_after', ERRORS | {'observed', 'unavailable', 'missing_admission'}),
        'failure': ERRORS, 'changed_session_attribution': ('not_needed','normal_live_lifecycle','FAIL_unattributed')}
DIFFERENCE = {
    **fields('row_sha256 session_sha256', re.compile('[a-f0-9]{64}')),
    **fields('audit_id start_audit_id invocation_row_id', int), **fields('attributed native_unit_unchanged'),
    'scope_id': re.compile('(?:TASK|THR)-[A-Za-z0-9_-]+'), 'direction': ('removed','added'),
    'kind': ('unit','process'), 'source': ('read_only_live_lifecycle',),
    'action': ('session_start','session_end','active_session_process_churn','thread_started','thread_consumed')}


def boot(local: bool) -> dict:
    from runtime.daemon.admission_causes import ADMISSION_CAUSES
    kinds = 'host org agent session'
    blocks = {'by_kind': fields(kinds, int), 'reason_codes': fields(kinds, [set(ADMISSION_CAUSES)]),
              **fields('truncated unavailable')}
    held = {'reason': HOLD, 'reader': READER}
    validation = VALIDATION.copy()
    schema = {
        **fields('boot_seconds admission_open_seconds max_loop_gap_seconds', float),
        **fields('orgs_loaded orgs_loaded_after_validation orgs_held orgs_held_after_validation '
                 'thread_submit_http task_submit_http cgroup_diagnostics_before_smoke', int),
        **fields('thread_reply task_launch task_completion', OUTCOME),
        **fields('smoke_org_nonheld historical_owner_fields_manually_rewritten startup_observer_incomplete'),
        'failure': FAILURES, 'startup_reads': [READER], 'unfinished_observation': OBSERVATION,
        'scope_blocks': {'admission_wait': blocks, 'after_smoke': blocks, 'wait_timed_out': bool},
        'unfinished_session': {'native_scope': bool, 'status_before_crash': ('in_progress',), 'started_in_copy': bool},
        'unfinished_session_recovery': {'outcome': OUTCOME, 'same_session': bool, 'status_after_restart': ('failed',),
                                        'restart_failure_audits': int, 'seconds': float},
        'held_orgs': [held], 'held_orgs_after_validation': [held], 'coding_startup_validation': [validation]}
    if local:
        held.update(org=SLUG, startup_diagnostics=[DIAGNOSTIC])
        validation.update(org=SLUG)
        schema.update(held_org_startup_diagnostics=[DIAGNOSTIC], held_org_reason=HOLD,
                      loop_freeze_diagnostics=[dict(stale_seconds=float, stacks=[dict(event_loop=bool, stack=[SITE])])],
                      cgroup_diagnostics=[CGROUP], task_launch_diagnostic=CGROUP, thread_reply_diagnostic=CGROUP)
    return schema


def evidence(result: dict, *, local: bool) -> dict:
    schema = {
        **boot(local), 'unfinished_session_setup': boot(local), 'end_to_end': OUTCOME,
        'phase': ('companion','capacity_preflight','capture','adapter_capture','capture_path_validation','working_copy','private_venue'),
        'safety': ('QUARANTINE-REQUIRED',), 'last_setup_checkpoint': ('inner_entered','controllers_enabled','copy_path_validated'),
        'controller_setup_phase': ('namespace_root_check','root_evacuation_readback','enable_owned_root_subtree_control',
                                   'subtree_control_readback','complete'),
        'venue_refusal': FAILURES,
        **fields('quarantine_implemented daemon_reaped private_manager_reaped private_bus_reaped bwrap_reaped '
                 'scope_child_reaped no_outside_owned_scope_signal owned_scope_inactive owned_unit_absent '
                 'owned_cgroup_absent namespace_processes_quiescent retain_for_diagnosis delete_requested runtime_tree_deleted'),
        **fields('scope_observation_failure teardown_observation_failure teardown_space_observation_failure', ERRORS),
        **fields('database_backups capture_bytes external_adapter_files venue_exit_code systemd_scope_exit_code '
                 'bwrap_exit_code failure_errno venue_failure_errno private_manager_exit_code private_bus_exit_code '
                 'daemon_exit_code copy_crash_exit_code system_systemctl_exit_code private_systemctl_exit_code '
                 'active_private_units_before_manager_exit runtime_tree_deletion_errno runtime_tree_bytes_before_delete '
                 'bytes_freed target_free_bytes_before target_free_bytes_after', int),
        'integrity_lifecycle': {'status': OUTCOME,
            **fields('copy shutdown copy_build_match tasks_idle helpers_idle jobs_idle'),
            'boots': [{**fields('pending attached configured full deferred light registered matched mismatched suppressed', int),
                       **fields('validation zero_proved load_before_light_attach')}],
            'companion': {'status': OUTCOME, 'outcome': ('incomplete',), **fields('build_match reaped'),
                          **fields('pages rows', int)},
            **fields('monitor_clear_close_before_shutdown_complete raw_log_exported'), 'error_class': ERRORS},
        'live_comparison': LIVE, 'capacity_preflight': CAPACITY,
        'preflight': {**fields('pid_private user_private cgroup_private ipc_private net_private uts_private '
                               'host_pid_invisible copy_mount_verified quarantine_verified delegated_cgroup_verified '
                               'private_loopback_ready private_manager private_bus host_system_manager_hidden'),
                      'controller_setup': {**fields('root_empty cpu_enabled memory_enabled pids_enabled'),
                                           'owned_members_moved': int}, 'native_backend': ('LinuxSystemdBackend',)}}
    if local:
        from runtime.platform.session_backend import Capability, CapabilityLevel
        schema.update(live_comparison={**LIVE, 'differences': [DIFFERENCE]},
            owned_signal_audit=[SIGNAL], outer_owned_signal_audit=[SIGNAL], launcher_owned_signal_audit=[SIGNAL],
            delegated_controllers=[CONTROLLERS], qualification_cgroup_diagnostics=[CGROUP],
            selected_backend_class=('LinuxSystemdBackend','MacOSProcessGroupBackend','PassthroughBackend'),
            backend_probe_reports=[dict(phase=('qualification','factory'), healthy=bool,
                backend_class=('LinuxSystemdBackend','MacOSProcessGroupBackend'), outcome=('report','probe_raised'),
                capabilities=dict.fromkeys(Capability, set(CapabilityLevel)), missing_controllers=[CONTROLLERS],
                reason=('healthy','unclassified_private_detail','user_manager_unreachable','cgroup_v2_unreadable',
                        'controllers_missing','scope_probe_failed','probe_failed','scope_not_materialized'))])
        schema['preflight']['native_capabilities'] = [set(Capability)]
        for key in ('system_manager_endpoints_before_marker', 'system_manager_endpoints_after_user_manager'):
            proof = result.get('preflight')
            paths = proof.get(key) if type(proof) is dict else None
            if type(paths) is not dict:
                continue
            endpoints = {k: ('absent','unconnectable') for k in paths
                         if re.fullmatch(r'systemd_private|system_bus_socket|system_bus_address_[0-9]{1,4}', k)}
            schema['preflight'][key] = dict(endpoints, system_bus_address=('unset','checked'))
        schema['systemctl_qualification_queries'] = [dict(manager=('system','user'), exit_code=int, exception=ERRORS,
            stdout_excerpt=QUERY, stderr_excerpt=QUERY)]
    safe = project(result, schema)
    if local:
        for row in (safe, safe.get('unfinished_session_setup')):
            if row and 'held_org_reason' in row and row.get('held_orgs') is not None:
                causes = {item.get('reason') for item in row['held_orgs'] if item and item.get('reason')}
                row['held_org_reason'] = '; '.join(sorted(causes)) if causes else 'none'
    if safe.get('failure') is None and 'failure' in result:
        safe['failure'] = 'other'
    return safe
