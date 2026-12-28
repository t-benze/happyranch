"""Private child data only. No session, executor or ordinary prompt inputs."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from runtime.infrastructure.subthread_history import (
    Pager, SubthreadHistory, encode, identifier, require,
)

LIMIT = 524288


@dataclass(frozen=True, repr=False)
class Reply:
    discussion: str
    id: str
    speaker: str
    text: str


@dataclass(frozen=True, repr=False)
class Admission:
    """Supplied only by the live owner, including the exact committed prefix."""
    digest: str
    discussion: str
    attempt: str
    invitees: tuple[str, ...]
    question: str
    phase: str
    speaker: str
    remaining: int
    replies: tuple[Reply, ...]
    nominating_reply_id: str | None = None


class SubthreadAttempt:
    def __init__(self, history: SubthreadHistory, current: Callable[[], Admission]) -> None:
        self._current = current
        self._history = history
        self._grant = g = current()
        scope = history.scope
        require(type(g) is Admission and g.digest == history.digest and identifier(g.discussion) and identifier(g.attempt))
        require(type(g.invitees) is tuple and 0 < len(g.invitees) <= len(scope.common)
                and len(set(g.invitees)) == len(g.invitees) and set(g.invitees) <= set(scope.common))
        audience = (scope.lead, *g.invitees)
        require(type(g.remaining) is int and 0 <= g.remaining <= 2)
        require(g.speaker in audience and g.phase in ("opening", "follow_up", "summary"))
        require(type(g.replies) is tuple and len(g.replies) <= len(g.invitees) + 2)
        require(all(type(r) is Reply for r in g.replies))
        if g.phase != "follow_up":
            require(g.nominating_reply_id is None)
        if g.phase == "opening":
            require(g.speaker in g.invitees and len(g.replies) <= g.invitees.index(g.speaker))
            # Declines may leave gaps, never repeated or reordered openings.
            earlier = iter(g.invitees[:g.invitees.index(g.speaker)])
            require(all(r.speaker in earlier for r in g.replies))
        elif g.phase == "summary":
            require(g.speaker == scope.lead)
        else:
            # The owner selects the winning nomination. Another opening can
            # follow it, including one from the selected target.
            require(g.replies and g.remaining < 2)
            require(g.nominating_reply_id is not None and identifier(g.nominating_reply_id))
            if g.remaining == 0:
                # Only the first follow-up can nominate a second one.
                require(len(g.replies) >= 2 and g.replies[-1].id == g.nominating_reply_id)
            openings = g.replies if g.remaining else g.replies[:-1]
            ordered = iter(g.invitees)
            require(all(r.speaker in ordered for r in openings))
            require(any(r.id == g.nominating_reply_id and r.speaker != g.speaker for r in g.replies))
        ids = set()
        replies = []
        for r in g.replies:
            require(r.discussion == g.discussion and identifier(r.id) and r.id not in ids
                    and r.speaker in audience)
            ids.add(r.id)
            replies.append(dict(id=r.id, speaker=r.speaker, text=r.text))
        length = 0
        for text in (g.question, *(r.text for r in g.replies)):
            require(type(text) is str)
            length += len(text)
            if length > LIMIT:
                raise ValueError("prompt_too_large")
            require(text.strip())
        self._mandatory = dict(question=g.question, discussion=g.discussion,
                               lead=scope.lead, invitees=g.invitees, speaker=g.speaker,
                               phase=g.phase, remaining=g.remaining, replies=replies)
        self._pages = Pager(history, self._mandatory)
        self._ready = False

    def render(self) -> bytes:
        require(not self._ready and self._current() == self._grant)
        rows = self._history._snapshot.rows
        header = encode(self._mandatory)[:-1] + b',"history":['
        window = []
        used = len(header)

        def suffix(omitted: int) -> bytes:
            return b'],"omitted":' + encode(omitted) + b'}'

        if used + len(suffix(len(rows))) > LIMIT:
            raise ValueError("prompt_too_large")
        for seq, speaker, text in reversed(rows):
            row = encode(dict(seq=seq, speaker=speaker, text=text))
            used += len(row) + bool(window)
            if used + len(suffix(len(rows) - len(window) - 1)) > LIMIT:
                break
            window.append(row)
        data = header + b",".join(reversed(window)) + suffix(len(rows) - len(window))
        self._history.verify((self._mandatory, data))
        require(self._current() == self._grant)
        self._ready = True
        return data

    def page(self, cursor: str | None = None) -> bytes:
        self._check_page()
        return self._read_page(cursor)

    def _check_page(self) -> None:
        require(self._ready and self._current() == self._grant)

    def _read_page(self, cursor: str | None) -> bytes:
        """The pump keeps the gate from _check_page through its final poll and this read."""
        data = self._pages.page(cursor)
        require(self._current() == self._grant)
        return data
