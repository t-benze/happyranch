"""Whole-record, UTC-window inputs for a single private dream."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path
import re

import yaml

from runtime.infrastructure.learnings_store import MemoryStore, _compaction_timestamp
from runtime.org_secrets.output import current_snapshot, mask
from runtime.orchestrator.active_authority_policy import assert_no_reserved_team_policy_header

PROMPT_BYTES = 65536
NOTES_BYTES = 24576


class PromptTooLarge(ValueError):
    pass


def window(dream):
    end = _compaction_timestamp(dream.window_end)
    return _compaction_timestamp(dream.window_start) or end - timedelta(days=1), end


def _notice(label, dates):
    if not dates:
        return ""
    known = [d for d in dates if d is not None]
    span = f"{min(known)}..{max(known)}" if known else "unknown"
    if known and len(known) != len(dates):
        span += ", unknown"
    return f"{label} {len(dates)} ({span})\n"


def _history_notice(history, tasks):
    # The generated file is a capped, shortened index. Only DB times can
    # establish eligibility, including on either boundary day.
    seen = set()
    malformed = 0
    for line in history.splitlines():
        if not line.strip() or line.startswith(("# Task History", "  - Outcome:", "  - Output:")):
            continue
        match = re.match(r"^- \*\*(TASK-\d+)\*\* \((\d{4}-\d\d-\d\d), ", line)
        if match:
            try:
                seen.add((match[1], date.fromisoformat(match[2])))
                continue
            except ValueError:
                pass
        malformed += 1
    missing = [stamp.date() for stamp, row in tasks if (row["id"], stamp.date()) not in seen]
    return _notice("history gap", missing) + _notice("history malformed", [None]*malformed)


def _records(db, owner, start, end):
    if db is None:
        return [], []
    # Pad ISO date bounds for offsets, then compare exact instants including
    # microseconds. No task result, transcript, output file or audit prose.
    bounds = (owner, (start - timedelta(days=1)).date().isoformat(),
              (end + timedelta(days=2)).date().isoformat())
    tasks = db.execute(
        """SELECT id, completed_at, brief, note AS output_summary FROM tasks
           WHERE assigned_agent=? AND status='completed' AND completed_at>=? AND completed_at<?""",
        bounds).fetchall()
    audit = db.execute(
        """SELECT id, timestamp, action, task_id FROM audit_log
           WHERE agent=? AND timestamp>=? AND timestamp<?""", bounds).fetchall()

    def eligible(rows, key):
        result = []
        for row in rows:
            stamp = _compaction_timestamp(row[key])
            if stamp is not None and start <= stamp < end:
                result.append((stamp, dict(row)))
        return sorted(result, key=lambda pair: (pair[0], pair[1]["id"]), reverse=True)

    return eligible(tasks, "completed_at"), eligible(audit, "timestamp")


def _malformed_date(raw: bytes) -> date | None:
    """Recover only top-level ISO dates from the same broken frontmatter."""
    parts = re.split(r"(?m)^---$", raw.decode("utf-8", errors="replace").replace("\r\n", "\n"), maxsplit=2)
    if len(parts) != 3 or parts[0]:
        return None
    stamps = (_compaction_timestamp(value.strip().strip("'\""))
              for value in re.findall(r"(?m)^(?:updated_at|authored_at):(.+)$", parts[1]))
    return max((stamp.date() for stamp in stamps if stamp is not None), default=None)


def _notes(workspace, tasks, start, end):
    store = MemoryStore(workspace / ("memory" if (workspace / "memory").exists() else "learnings"))
    terms = set()
    for _, task in tasks:
        for field in ("brief", "output_summary"):
            terms.update(store._search_terms((task[field] or "").lower()))
    topics = set()
    candidates = []
    malformed = []
    for path in store._entry_paths():
        try:
            raw = path.read_bytes()
        except FileNotFoundError:
            malformed.append(None)
            continue
        try:
            item, revision = store.parse_revision(raw)
            dates = (_compaction_timestamp(item.updated_at), _compaction_timestamp(item.authored_at))
            stamp = max((d for d in dates if d is not None), default=None)
            if stamp and stamp >= end:
                continue
            fields = (item.id, item.title, item.topic, item.lifecycle, item.provenance, *item.tags)
            if not all(isinstance(value, str) for value in fields):
                malformed.append(stamp.date() if stamp else None)
                continue
            recent = stamp is not None and start <= stamp
            if recent:
                topics.add(item.topic.lower())
            candidates.append((stamp, item, revision, recent))
        except (ValueError, TypeError, AttributeError, OverflowError, yaml.YAMLError):
            malformed.append(_malformed_date(raw))
    notes = []
    for stamp, item, revision, recent in candidates:
        if recent or item.topic.lower() in topics or store._term_match_score(item, terms):
            notes.append((stamp, dict(id=item.id, lifecycle=item.lifecycle, revision=revision,
                topic=item.topic, provenance=item.provenance, promoted=bool(item.promoted_to), body=item.body)))
    notes.sort(key=lambda pair: pair[0] or datetime.min.replace(tzinfo=timezone.utc), reverse=True)
    return notes, _notice("notes malformed", malformed)


class _Section:
    """Choose the longest newest-first prefix including its exact omission footer."""

    def __init__(self, title, label, records, snapshot, *, extra="", cap=None):
        self.header = title + ":\n" + extra
        self.label = label
        self.days = [stamp.date() if stamp else None for stamp, _ in records]
        self.lines = []
        size = 0
        for _, row in records[:cap]:
            line = mask(json.dumps(row, ensure_ascii=False, default=str), snapshot) + "\n"
            size += len(line.encode())
            if size > PROMPT_BYTES:
                break
            self.lines.append(line)

    def render(self, budget):
        size = len(self.header.encode())
        count = 0
        for line in self.lines:
            size += len(line.encode())
            if size > budget:
                break
            count += 1
        while count >= 0:
            text = self.header + "".join(self.lines[:count]) + _notice(self.label, self.days[count:])
            if len(text.encode()) <= budget:
                return text
            count -= 1
        raise PromptTooLarge()

    def minimum(self):
        return len((self.header + _notice(self.label, self.days)).encode())


def assemble(prefix, suffix, dream, workspace: Path, history, db, audit_cap):
    start, end = window(dream)
    tasks, audit = _records(db, dream.agent_name, start, end)
    notes, extra = _notes(workspace, tasks, start, end)
    snapshot = current_snapshot(workspace.parent.parent)
    sources = _Section("Task history", "tasks omitted", tasks, snapshot,
                       extra=_history_notice(history, tasks))
    memory = _Section("Memory notes", "notes omitted", notes, snapshot, extra=extra)
    events = _Section("Recent audit", "audit omitted", audit, snapshot, cap=audit_cap)
    remaining = PROMPT_BYTES - len((prefix + suffix).encode())
    note_text = memory.render(min(NOTES_BYTES, remaining - sources.minimum() - events.minimum()))
    remaining -= len(note_text.encode())
    task_text = sources.render(remaining - events.minimum())
    audit_text = events.render(remaining - len(task_text.encode()))
    data = task_text + note_text + audit_text
    assert_no_reserved_team_policy_header(data, source="dream records")
    return prefix + data + suffix
