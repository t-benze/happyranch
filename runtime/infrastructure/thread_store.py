"""Filesystem writes for thread transcripts under <runtime>/orgs/<slug>/threads/."""
from __future__ import annotations

import os
import tempfile
from datetime import datetime
from pathlib import Path

import yaml

from runtime.org_secrets.matching import Snapshot
from runtime.org_secrets.output import current_snapshot, mask


class ThreadStore:
    def __init__(self, root: Path) -> None:
        self._root = root
        root.mkdir(parents=True, exist_ok=True)

    def path_for(self, thread_id: str) -> Path:
        return self._root / f"{thread_id}.md"

    def write_transcript(
        self,
        *,
        thread_id: str,
        subject: str,
        started_at: datetime,
        archived_at: datetime,
        participants: list[str],
        turns_used: int,
        forwarded_from_id: str | None,
        summary: str,
        rendered_transcript: str,
        messages: list | None = None,
        guest_labels: dict[str, str] | None = None,
    ) -> Path:
        snapshot = current_snapshot(self._root.parent)
        subject, summary = mask(subject, snapshot), mask(summary, snapshot)
        rendered_transcript = (render_transcript_body(messages, guest_labels=guest_labels, snapshot=snapshot)
                               if messages is not None else mask(rendered_transcript, snapshot))
        frontmatter = {
            "thread_id": thread_id,
            "subject": subject,
            "started_at": started_at.isoformat(),
            "archived_at": archived_at.isoformat(),
            "participants": participants,
            "forwarded_from_id": forwarded_from_id,
            "turns_used": turns_used,
        }
        fm_text = yaml.safe_dump(frontmatter, sort_keys=False).strip()
        body = (
            "---\n"
            f"{fm_text}\n"
            "---\n\n"
            "# Summary\n\n"
            f"{summary}\n\n"
            f"{rendered_transcript}\n"
        )
        target = self.path_for(thread_id)
        fd, tmp_name = tempfile.mkstemp(dir=self._root, prefix=f".{thread_id}.", suffix=".md.tmp")
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(body.encode("utf-8"))
            os.replace(tmp_name, target)
        except Exception:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)
            raise
        return target


def _inline_code(text: str) -> str:
    return f"`{text.replace('`', "'")}`"


def _render_attachments_for_transcript(m, snapshot: Snapshot | None = None) -> list[str]:
    attachments = getattr(m, "attachments", []) or []
    if not attachments:
        return []
    lines = ["Attachments:"]
    for attachment in attachments:
        size = (
            f" ({attachment.size_bytes} bytes)"
            if attachment.size_bytes is not None
            else ""
        )
        lines.append(
            f"- {_inline_code(mask(attachment.display_name, snapshot) if snapshot else attachment.display_name)} "
            f"(`artifact:{attachment.artifact_name}`){size}"
        )
    return lines


def render_transcript_body(messages: list, *, guest_labels: dict[str, str] | None = None,
                           snapshot: Snapshot | None = None) -> str:
    """Render a chronological list of ThreadMessage into markdown."""
    lines: list[str] = ["# Transcript", ""]
    def prose(text: str) -> str:
        return mask(text, snapshot) if snapshot is not None else text
    for m in messages:
        speaker = prose(guest_labels[m.speaker]) if m.speaker in (guest_labels or {}) else m.speaker
        ts = m.created_at.isoformat() if hasattr(m.created_at, "isoformat") else str(m.created_at)
        kind_name = m.kind.value if hasattr(m.kind, "value") else str(m.kind)
        if kind_name == "message":
            header = f"## Message {m.seq} — {speaker} · {ts}"
            lines.append(header)
            lines.append(prose(m.body_markdown or ""))
            lines.extend(_render_attachments_for_transcript(m, snapshot))
            lines.append("")
        elif kind_name == "decline":
            lines.append(f"## Message {m.seq} — {speaker} · {ts}")
            lines.append(f"> 👁 declined: {prose(m.decline_reason or '')}")
            lines.append("")
        elif kind_name == "system":
            payload = m.system_payload or {}
            tag = payload.get("kind_tag", "system")
            if tag == "participant_added":
                rendered = f"founder added {payload.get('agent_name')} to the thread"
            elif tag == "participant_removed":
                rendered = f"founder removed {payload.get('agent_name')} from the thread"
            elif tag == "task_dispatched":
                tgt = payload.get("target_agent")
                tid = payload.get("task_id")
                brief = prose(payload.get("brief_preview", ""))
                rendered = f"system: dispatched {tid} to {tgt}" + (
                    f" — {brief}" if brief else ""
                )
            elif tag == "task_completed":
                tid = payload.get("task_id")
                orig = payload.get("original_task_id")
                rendered = f"**Task {tid} completed**" + (
                    f" (chain root {orig})" if orig and orig != tid else ""
                )
                summary = prose(payload.get("final_output_summary") or "").strip()
                if summary:
                    rendered += f" · {summary[:240]}"
                output = payload.get("final_output_dir")
                if output:
                    rendered += f" · `{prose(output)}`"
            elif tag == "task_failed":
                tid = payload.get("task_id")
                orig = payload.get("original_task_id")
                rendered = f"**Task {tid} failed**" + (
                    f" (chain root {orig})" if orig and orig != tid else ""
                )
                annotations: list[str] = []
                if payload.get("cancelled"):
                    annotations.append("founder-cancelled")
                revisit_task_id = payload.get("revisit_task_id")
                if revisit_task_id:
                    annotations.append(f"revisiting as {revisit_task_id}")
                else:
                    chain_len = payload.get("revisit_chain_length", 1)
                    if chain_len and chain_len > 1:
                        annotations.append("no further revisits")
                if annotations:
                    rendered += " · " + "; ".join(annotations)
            elif tag == "task_escalated":
                tid = payload.get("task_id")
                orig = payload.get("original_task_id")
                rendered = f"**Task {tid} escalated**" + (
                    f" (chain root {orig})" if orig and orig != tid else ""
                )
                reason = prose(payload.get("reason") or "").strip()
                if reason:
                    rendered += f" · {reason[:240]}"
            elif tag == "turn_cap_extended":
                rendered = (
                    f"system: turn cap extended from {payload.get('prior_cap')} "
                    f"to {payload.get('new_cap')}"
                )
            elif tag == "archived":
                rendered = "system: thread archived"
            elif tag in ("thread_guest_invited", "thread_guest_ended"):
                rendered = prose(m.body_markdown or f"system: {tag}")
            else:
                rendered = f"system: {prose(tag)}"
            lines.append(f"## Message {m.seq} — {speaker} · {ts}")
            lines.append(f"> {rendered}")
            lines.append("")
    return "\n".join(lines)
