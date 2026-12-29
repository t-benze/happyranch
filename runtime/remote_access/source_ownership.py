"""Private source claim and inert staging only. No service or activation authority."""
from __future__ import annotations

import os
from contextlib import contextmanager
from dataclasses import replace
from typing import Callable

from . import source_inventory, source_record
from .home_activation_txn import HomeActivationTransactionStore, TRANSACTION_PATH
from .source_record import ANCHOR, NAME, STATE, Conflict, Intent, Stage


class _SourceStore(HomeActivationTransactionStore):
    """Use the activation directory flock and A5 no-replace/CAS writer.

    The later trusted caller must supply an independent live launch and fresh
    authorization check. An inventory result or a persisted ID cannot do so.
    """

    @contextmanager
    def _parent(self, path):
        if path not in (TRANSACTION_PATH, '/' + STATE + '/' + NAME, '/' + STATE + '/' + ANCHOR):
            raise Conflict()
        with self._io._publication_parent(STATE) as parent:
            self._io._check_directory(parent[0], STATE, (0o700, self._io.root_owner))
            yield parent

    def _transition(self, intent: Intent, verify: Callable[[], Intent], *, abandon: bool):
        if type(intent) is not Intent or intent.phase != 'intent' or os.geteuid() != 0:
            raise Conflict()
        intent.encode()
        with self._exclusive() as parent:
            previous = source_record.current(parent, self._io.root_owner)
            if abandon:
                if previous != intent:
                    raise Conflict()
                result = replace(intent, phase='abandoned')
            else:
                if intent.generation != source_record.release_epoch(parent, self._io.root_owner) + 1:
                    raise Conflict()
                if previous and any(getattr(previous, field) == getattr(intent, field) for field in
                                    ('launch', 'operation', 'home_id', 'connector_id', 'control_plane_id')):
                    raise Conflict()
                result = intent
            prefix = self._io.root / source_inventory.PREFIX
            if source_inventory.inspect(prefix, held=parent, expected=previous) != 'free-matching':
                raise Conflict()
            # Recheck the *same* operation after the potentially slow native reads.
            observed = verify()
            if type(observed) is not Intent or observed.encode() != intent.encode():
                raise Conflict()
            if source_record.current(parent, self._io.root_owner) != previous:
                raise Conflict()
            self._publish_record('/' + STATE + '/' + NAME, result.encode(),
                                 expected=previous, parse=Intent.parse, held=parent)
            # Losing the writer between publications leaves an irrevocable veto.
            self._publish_record('/' + STATE + '/' + ANCHOR, result.anchor(),
                                 expected=previous.anchor() if previous else None, parse=bytes, held=parent)
            if source_record.current(parent, self._io.root_owner) != result:
                raise Conflict()

    def claim(self, intent: Intent, verify: Callable[[], Intent]) -> None:
        self._transition(intent, verify, abandon=False)

    def abandon(self, intent: Intent, verify: Callable[[], Intent]) -> None:
        self._transition(intent, verify, abandon=True)

    def stage(self, intent: Intent, verify: Callable[[], Intent]) -> Stage:
        """Only the trusted live owner may cross the irreversible staging boundary."""
        from .source_provision import _provision

        with self._exclusive() as parent:
            return _provision(self._io, parent, intent, verify, observe=False)

    def readback(self, intent: Intent, verify: Callable[[], Intent]) -> Stage:
        """Fresh observation only. Never finish a partial publication."""
        from .source_provision import _provision

        with self._exclusive() as parent:
            return _provision(self._io, parent, intent, verify, observe=True)
