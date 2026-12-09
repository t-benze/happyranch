"""Process-local stability notices on the existing host-session health surface.

The loop only stamps a heartbeat. A dedicated thread observes in-memory facts;
it never probes a backend, enters Database._lock, or schedules loop/DB work.
"""
from __future__ import annotations

import asyncio
from collections import Counter
from dataclasses import dataclass
import logging
import sys
import threading
import time
from typing import Any

from runtime.org_secrets.diagnostics import mask_text

logger = logging.getLogger(__name__)
ADMISSION_SECONDS = 60.0
BOOT_SECONDS = 60.0
FREEZE_SECONDS = 2.0
HEARTBEAT_SECONDS = 0.25
POLL_SECONDS = 0.5
MAX_NOTICES = 64


@dataclass
class _Episode:
    since: float
    details: dict[str, Any]
    announced: bool = False


class RuntimeHealthMonitor:
    """One observer per serving process, independent of lock diagnostics.

    Keeping a separate thread means a slow lock-watchdog handler/stack report
    cannot suppress loop-freeze detection. No owner/admission state is changed.
    """

    def __init__(self, *, boot_origin: float | None = None) -> None:
        self._boot_origin = time.monotonic() if boot_origin is None else boot_origin
        self._state: Any = None
        self._loop_thread: int | None = None
        self._heartbeat_at: float | None = None
        self._heartbeat_handle: asyncio.TimerHandle | None = None
        self._serving_at: float | None = None
        self._boot_complete = False
        self._slow_boot_reported = False
        self._episodes: dict[str, _Episode] = {}
        # One resolved summary per fixed kind, so a freeze remains observable
        # after HTTP resumes and the active notice has cleared.
        self._resolved: dict[str, dict[str, Any]] = {}
        self._mutex = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._watch, name='runtime-health-watchdog', daemon=True)
        self._thread.start()

    def bind(self, state: Any) -> None:
        self._state = state
        state.runtime_health = self

    def watch_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop_thread = threading.get_ident()

        def beat() -> None:
            if not self._stop.is_set():
                self._heartbeat_at = time.monotonic()
                self._heartbeat_handle = loop.call_later(HEARTBEAT_SECONDS, beat)

        beat()

    def serving(self) -> None:
        self._serving_at = time.monotonic()

    def stop(self) -> None:
        # No join on the event loop or shutdown critical path. The thread owns
        # only in-memory diagnostics and exits on its next stop observation.
        self._stop.set()
        if self._heartbeat_handle is not None:
            self._heartbeat_handle.cancel()

    def snapshot(self, *, public: bool = False) -> dict[str, Any]:
        with self._mutex:
            counts: Counter[str] = Counter()
            active = []
            for key, episode in self._episodes.items():
                if episode.announced:
                    kind = key.split(':', 1)[0]
                    counts[kind] += 1
                    if not public and len(active) < MAX_NOTICES:
                        active.append(dict(episode.details, kind=kind, since_monotonic=episode.since))
            resolved = {kind: ({name: notice[name] for name in ('duration_seconds', 'resolved_monotonic')}
                               if public else dict(notice))
                        for kind, notice in self._resolved.items()}
        count = sum(counts.values())
        result = {'active_count': count, 'by_kind': dict(counts),
                  'stopped': self._stop.is_set(), 'last_resolved': resolved}
        if not public:
            result['notices'] = active[:MAX_NOTICES]
            result['truncated'] = count > MAX_NOTICES
        return result

    def _update(self, key: str, details: dict[str, Any] | None, threshold: float, now: float) -> None:
        action = None
        with self._mutex:
            episode = self._episodes.get(key)
            if details is None:
                episode = self._episodes.pop(key, None)
                if episode is not None and episode.announced:
                    self._resolved[key.split(':', 1)[0]] = dict(
                        episode.details, duration_seconds=round(now - episode.since, 3),
                        resolved_monotonic=now)
                    action = 'cleared'
            else:
                if episode is None:
                    episode = _Episode(now, details)
                    self._episodes[key] = episode
                episode.details = details
                if not episode.announced and now - episode.since >= threshold:
                    episode.announced = True
                    action = 'blocked'
        if action is None or episode is None:
            return
        # Publish the notice before logging: a broken handler cannot lose the
        # visible episode or cause repeated warnings on every watchdog tick.
        detail = mask_text(str(episode.details))[:1024]
        if action == 'cleared':
            logger.info('Runtime health cleared episode=%s duration=%.3fs details=%s',
                        mask_text(key)[:1024], now - episode.since, detail)
        else:
            stack = self._loop_stack() if key == 'loop_freeze' else ''
            logger.warning('Runtime health WARNING episode=%s duration=%.3fs details=%s%s',
                           mask_text(key)[:1024], now - episode.since, detail, stack)

    def _loop_stack(self) -> str:
        frame = sys._current_frames().get(self._loop_thread)
        locations = []
        # Code locations only: no source text (which can contain SQL literals),
        # locals, exception text, arguments or frame reprs.
        while frame is not None and len(locations) < 32:
            locations.append(f'{frame.f_code.co_filename}:{frame.f_lineno} in {frame.f_code.co_name}')
            frame = frame.f_back
        return '\nloop stack:\n' + mask_text('\n'.join(reversed(locations)) or '<thread frame unavailable>')

    def sample(self) -> None:
        now = time.monotonic()
        heartbeat = self._heartbeat_at
        frozen = heartbeat is not None and now - heartbeat > FREEZE_SECONDS
        self._update('loop_freeze', {'cause': 'heartbeat_stale', 'stale_seconds': round(now - heartbeat, 3)}
                     if frozen else None, 0, now)
        state = self._state
        facts = state.admission_health_snapshot() if state is not None else None
        self._update('observation_unavailable',
                     {'cause': 'admission_observation_busy'} if state is not None and facts is None else None,
                     ADMISSION_SECONDS, now)
        if facts is not None:
            blocks = facts['blocks']
            overflow = dict(facts.get('scope_overflow', {}))
            with self._mutex:
                tracked = {key for key in self._episodes if '_admission:' in key and not key.endswith(':overflow')}
            for key, details in blocks.items():
                if key not in tracked and len(tracked) >= MAX_NOTICES:
                    kind = key.split('_admission:', 1)[0]
                    overflow[kind] = overflow.get(kind, 0) + 1
                    continue
                tracked.add(key)
                self._update(key, details, ADMISSION_SECONDS, now)
            for kind, count in overflow.items():
                if count:
                    self._update(kind + '_admission:overflow', {'kind': kind,
                        'cause': 'scope_details_truncated', 'omitted_count': count}, ADMISSION_SECONDS, now)
            with self._mutex:
                previous = tuple(self._episodes)
            for key in previous:
                if key.startswith(('host_admission:', 'org_admission:', 'agent_admission:', 'session_admission:')) and key not in blocks:
                    # A capped list cannot positively observe an omitted scope's clearance.
                    kind = key.split('_admission:', 1)[0]
                    if not overflow.get(kind, 0):
                        self._update(key, None, 0, now)
        if self._boot_complete:
            return
        serving = self._serving_at
        boot_age = now - self._boot_origin
        held = facts is not None and facts['org_held']
        host_blocked = facts is None or facts['host_blocked']
        slow = serving is not None and serving - self._boot_origin > BOOT_SECONDS
        reason = ('org_held' if held else
                  'startup_incomplete' if serving is None and boot_age >= BOOT_SECONDS else
                  'host_admission_closed' if host_blocked and boot_age >= ADMISSION_SECONDS else
                  'slow_boot' if slow and not self._slow_boot_reported else None)
        if reason is not None:
            self._update('boot', {'cause': reason, 'boot_seconds': round(boot_age, 3)}, 0, now)
            self._slow_boot_reported = self._slow_boot_reported or slow
        elif serving is not None and facts is not None and not held and not host_blocked and not frozen:
            self._update('boot', None, 0, now)
            self._boot_complete = True

    def _watch(self) -> None:
        while not self._stop.wait(POLL_SECONDS):
            try:
                self.sample()
            except Exception:
                # Observation/logging failure never retires the detector or
                # changes admission. Unavailable reads preserve prior notices.
                continue
