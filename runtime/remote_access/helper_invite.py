"""Bounded stdlib pipe transport for the fixed helper's private B10/B11 workers.

The existing ready/commit exchange carries the live-caller hook to the Gio
parent. It creates no listener and adds no connector IPC verb or authority.
"""
from __future__ import annotations

import json
import os
import re
import select
import subprocess
import sys
import time
from typing import Callable

METHODS = {'IssueInvite': 'issue-invite', 'CancelInvite': 'cancel-invite', 'RecoverInvite': 'recover-invite'}
OUTCOMES = frozenset({'complete', 'refused', 'uncertain', 'partial_cleanup'})


def _pairs(items: list[tuple[str, object]]) -> dict:
    result: dict = {}
    for key, value in items:
        if key in result:
            raise ValueError('unavailable')
        result[key] = value
    return result


def read_frame(fd: int, deadline: float, *, limit: int = 4096) -> dict:
    data = bytearray()
    while len(data) <= limit:
        remaining = deadline - time.monotonic()
        if remaining <= 0 or not select.select([fd], [], [], remaining)[0]:
            raise TimeoutError('expired')
        value = os.read(fd, 1)
        if not value:
            raise ValueError('unavailable')
        data.extend(value)
        # Keep the existing default's byte boundary; new secret frames have
        # an exact limit, including the newline, even with JSON whitespace.
        if limit != 4096 and len(data) > limit:
            raise ValueError('unavailable')
        if value == b'\n':
            result = json.loads(data, object_pairs_hook=_pairs)
            if type(result) is not dict or time.monotonic() >= deadline:
                raise ValueError('unavailable')
            return result
    raise ValueError('unavailable')


def confirm(deadline: float) -> None:
    """Child live hook: B11 releases its journal; issuance retains B10 lock order."""
    if time.monotonic() >= deadline:
        raise TimeoutError('expired')
    print('{"result":"ready"}', flush=True)
    value = read_frame(sys.stdin.fileno(), deadline)
    if set(value) != {'commit'} or value['commit'] is not True:
        raise ValueError('refused')


def effect(command: tuple[str, ...], request: dict,
           before_commit: Callable[[], None]) -> dict:
    if request.get('method') == 'RefreshHomeAddress':
        return _refresh_effect(command, request, before_commit)
    deadline = request['deadline']
    process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                               stderr=subprocess.DEVNULL, env={}, cwd='/')
    try:
        process.stdin.write(json.dumps(request).encode() + b'\n')
        process.stdin.flush()
        # Issuance may expire the minter's existing <=128 usable keys, with
        # before/after live checks for each. B11 keeps its original bound.
        frames = (2048 if request.get('method') == 'RefreshHomeAddress' else
                  272 if request.get('method') == 'IssueInvite' else 16)
        for _ in range(frames):  # Finite boundaries on the SAME deadline, never a retry.
            value = (read_frame(process.stdout.fileno(), deadline, limit=6144)
                     if request.get('method') == 'IssueInvite' else
                     read_frame(process.stdout.fileno(), deadline))
            if value == {'result': 'ready'}:
                before_commit()
                if time.monotonic() >= deadline:
                    raise TimeoutError('expired')
                process.stdin.write(b'{"commit":true}\n')
                process.stdin.flush()
                continue
            process.stdin.close()
            if process.wait(timeout=max(.001, deadline - time.monotonic())) != 0:
                raise ValueError('unavailable')
            if time.monotonic() >= deadline:
                raise TimeoutError('expired')
            return value
        raise ValueError('unavailable')
    finally:
        if process.poll() is None:
            process.kill()
        process.wait()
        process.stdout.close()
        if not process.stdin.closed:
            process.stdin.close()


class RefreshUnsettled(ValueError):
    """No positive holder acknowledgement; the public slot must stay closed."""


class _RefreshFrames:
    """Retain a partial private proof when its effect deadline expires."""

    def __init__(self, fd: int) -> None:
        self.fd, self.data, self.invalid = fd, bytearray(), False

    def read(self, deadline: float | None = None) -> dict | None:
        if self.invalid:
            raise ValueError('unavailable')
        try:
            while True:
                if self.data.endswith(b'\n'):
                    value = json.loads(self.data, object_pairs_hook=_pairs)
                    if type(value) is not dict:
                        raise ValueError('unavailable')
                    self.data.clear()
                    return value
                if len(self.data) >= 4096:
                    raise ValueError('unavailable')
                if deadline is not None:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0 or not select.select([self.fd], [], [], remaining)[0]:
                        raise TimeoutError('expired')
                value = os.read(self.fd, 1)
                if not value:
                    if self.data:
                        raise ValueError('unavailable')
                    return None
                self.data.extend(value)
        except TimeoutError:
            raise  # Cleanup resumes with the same bytes, without effect authority.
        except Exception:
            self.invalid = True
            raise


def _refresh_effect(command: tuple[str, ...], request: dict,
                    before_commit: Callable[[], None]) -> dict:
    """Refresh-only transport: TERM requests custody cleanup, never bare KILL.

    After cancellation, frame draining/reaping can outlive the effect deadline.
    This grants no commit acknowledgement or new effect/compensation budget.
    EOF or a direct child's exit cannot substitute for a settlement frame.
    """
    process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                               stderr=subprocess.DEVNULL, env={}, cwd='/')
    settled, outcome, contacted = False, 'uncertain', False
    frames = _RefreshFrames(process.stdout.fileno())
    try:
        try:
            process.stdin.write(json.dumps(request).encode() + b'\n')
            process.stdin.flush()
            for _ in range(2048):
                value = frames.read(request['deadline'])
                if value == {'result': 'ready'}:
                    contacted = True
                    before_commit()
                    if time.monotonic() >= request['deadline']:
                        raise TimeoutError('expired')
                    process.stdin.write(b'{"commit":true}\n')
                    process.stdin.flush()
                    continue
                if value == {'result': 'not_started'} and not contacted:
                    settled, outcome = True, 'refused'
                    break
                if (value is not None and set(value) == {'result', 'outcome'} and value['result'] == 'settled'
                        and value['outcome'] in ('complete', 'rolled_back', 'uncertain')):
                    settled, outcome = True, value['outcome']
                    break
                frames.invalid = True
                raise ValueError('unavailable')
            else:
                raise ValueError('unavailable')
        except Exception:
            if process.poll() is None:
                process.terminate()
            process.stdin.close()
            # The holder consumes no further live acknowledgements. Its final
            # frame follows positive native reaping and owned-unit settlement.
            # Use bounded frames/bytes; no new effect deadline is manufactured.
            for _ in range(2048):
                value = frames.read()
                if value is None:
                    break
                if value == {'result': 'ready'}:
                    contacted = True
                    continue  # Never acknowledge another effect after expiry.
                if value == {'result': 'not_started'} and not contacted:
                    settled = True
                    break
                if (set(value) == {'result', 'outcome'}
                        and value['result'] == 'settled'
                        and value['outcome'] in ('complete', 'rolled_back', 'uncertain')):
                    settled = True
                    break
                frames.invalid = True
                raise ValueError('unavailable')
        # A closed proof is terminal. Additional bytes, including a second
        # otherwise valid frame, cannot be silently accepted as holder proof.
        if os.read(process.stdout.fileno(), 1):
            frames.invalid = True
        if process.wait() != 0 or not settled or frames.invalid:
            raise RefreshUnsettled('home_refresh_unsettled')
        if time.monotonic() >= request['deadline']:
            outcome = 'uncertain'
        return dict(outcome=outcome)
    except Exception:
        raise RefreshUnsettled('home_refresh_unsettled') from None
    finally:
        try:
            if process.poll() is None:
                process.terminate()
            try:
                # A cancelling holder may still be flushing its bounded output.
                # Drain without retaining it so a full pipe cannot block reaping.
                while os.read(process.stdout.fileno(), 4096):
                    pass
            finally:
                process.wait()  # Custody outlives the public effect deadline.
        finally:
            process.stdout.close()
            if not process.stdin.closed:
                process.stdin.close()


def validate_issued(value: dict) -> None:
    """Closed secret-bearing reply, validated only in memory; no diagnostics."""
    now = time.time()
    if (type(value) is not dict or set(value) != {'result', 'invite', 'expires_at'}
            or value['result'] != 'complete' or type(value['invite']) is not str
            or len(value['invite']) > 5500
            or re.fullmatch(r'hrinvite2:[A-Za-z0-9_-]+', value['invite']) is None
            or type(value['expires_at']) is not int
            or not now < value['expires_at'] <= now + 300):
        raise ValueError('unavailable')
