"""Linux job scope identity and positive closure; never owns an org fence."""
from __future__ import annotations

import logging
import os
from pathlib import Path
import sys
import time
import uuid

from runtime.daemon.job_guardian import read_process_record, write_record
from runtime.platform.linux_systemd import LinuxSystemdBackend
from runtime.platform.session_backend import Capability, CapabilityLevel


def prepare_job_scope(stderr_path: str, job_id: str) -> str | None:
    """OPTION A fallback is allowed only before attempting any job launch."""
    if sys.platform != 'linux':
        return None
    backend = LinuxSystemdBackend()
    report = backend.probe()
    scoped = (report.healthy and report.capabilities.get(Capability.KILLS_TREE_GUARANTEED)
              == CapabilityLevel.GUARANTEED)
    unit = f'happyranch-job-{uuid.uuid4().hex}.scope' if scoped else None
    write_record(Path(stderr_path + '.containment.json'), dict(
        format='job-containment@1', job_id=job_id,
        mode='linux-scope' if scoped else 'pgid-sid-fallback', unit=unit))
    if not scoped:
        message = 'job containment: Linux scope backend unavailable; OPTION A pgid/sid fallback\n'
        # Saved stderr is also returned by the ordinary output/receipt endpoints.
        with open(stderr_path, 'ab') as stream:
            stream.write(message.encode())
        logging.getLogger(__name__).warning('%s: %s', job_id, message.strip())
    return unit


def bind_job_scope(unit: str) -> dict[str, str]:
    """Called inside the guardian, before it can launch the script."""
    backend = LinuxSystemdBackend()
    state = backend._cleanup_unit(unit, time.monotonic() + 2)
    scope = dict(unit=unit, cgroup=state.cgroup, invocation_id=state.invocation)
    validate_job_scope(scope)
    if (state.result != 'ok' or state.active != 'active'
            or backend._proc_cgroup(os.getpid()) != state.cgroup):
        raise OSError('job_scope_membership_unproven')
    return scope


def validate_job_scope(scope: object) -> dict[str, str]:
    if not isinstance(scope, dict) or set(scope) != {'unit', 'cgroup', 'invocation_id'}:
        raise ValueError('job_scope_identity_unavailable')
    unit, cg, invocation = (scope[key] for key in ('unit', 'cgroup', 'invocation_id'))
    if (not all(isinstance(value, str) for value in (unit, cg, invocation))
            or not unit.startswith('happyranch-job-') or not unit.endswith('.scope')
            or uuid.UUID(hex=unit[15:-6]).hex != unit[15:-6]
            or not cg.startswith('/') or len(cg) > 4096
            or any(part in ('', '.', '..') for part in cg.split('/')[1:])
            or not cg.endswith('/happyranch.slice/' + unit)
            or uuid.UUID(hex=invocation).hex != invocation):
        raise ValueError('job_scope_identity_unavailable')
    return scope


def job_scope_empty(identity: dict, *, deadline: float | None = None) -> bool:
    """Read errors and replaced units refuse, including after daemon restart."""
    try:
        scope = validate_job_scope(identity['scope'])
        backend = LinuxSystemdBackend()
        deadline = min(deadline, time.monotonic() + 2) if deadline is not None else time.monotonic() + 2
        # A host reboot destroys the recorded scope. Still require fresh native
        # absence, never apply an old boot's invocation to a current live unit.
        boot = backend._boot_id()
        if not boot or backend._cgroup_v2_controllers() is None:
            return False
        boot_matches = identity['boot_id'] == boot
        observation = backend._observe_cleanup(scope['unit'], scope['cgroup'], deadline,
            expected_invocation=scope['invocation_id'])
        return (observation.quiescent and observation.boot_id == boot
                and backend._cgroup_v2_controllers() is not None and (boot_matches or
                observation.unit_result == 'not_found' and observation.cgroup_result == 'absent'))
    except Exception:
        return False


def cleanup_job_scope(stderr_path: str, job_id: str, unit: str, pid: int) -> bool:
    """Stop only this launched generation, then independently prove emptiness."""
    try:
        identity = read_process_record(Path(stderr_path + '.process.json'), job_id)
        scope = validate_job_scope(identity['scope'])
        if identity['pid'] != pid or scope['unit'] != unit:
            return False
        backend = LinuxSystemdBackend()
        state = backend._cleanup_unit(unit, time.monotonic() + 2)
        if (identity['boot_id'] == backend._boot_id() and state.result == 'ok'
                and state.invocation == scope['invocation_id'] and state.cgroup == scope['cgroup']):
            backend._teardown_and_verify(unit, scope['cgroup'], grace=1)
        empty = job_scope_empty(identity)
    except Exception:
        empty = False
    if not empty:
        logging.getLogger(__name__).warning('%s: job scope closure unproven; retaining fence custody', job_id)
    return empty


def scope_script_exit(stderr_path: str, job_id: str, pid: int) -> int | None:
    """A scope guardian publishes the script result before whole-scope KILL."""
    from runtime.daemon.job_guardian import read_record
    try:
        value = read_record(Path(stderr_path + '.result.json'))
        code = value.get('exit_code')
        if (value.get('format') == 'job-scope-result@1' and value.get('job_id') == job_id
                and value.get('pid') == pid and type(code) is int and -64 <= code <= 255):
            return code
    except (OSError, ValueError, RecursionError):
        pass
    return None
