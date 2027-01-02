"""Filesystem writes for thread transcripts under <runtime>/orgs/<slug>/threads/."""
from __future__ import annotations

import os
import tempfile
from datetime import datetime
from pathlib import Path

import yaml

from runtime.orchestrator.task_failure import task_failure_detail
from runtime.org_secrets.matching import Snapshot
from runtime.org_secrets.output import current_snapshot, mask, mask_rendered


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
        discussion_cards: dict[int, dict] | None = None,
        guest_labels: dict[str, str] | None = None,
    ) -> Path:
        snapshot = current_snapshot(self._root.parent)
        subject, summary = mask(subject, snapshot), mask(summary, snapshot)
        transcript_parts = (_transcript_parts(messages, guest_labels=guest_labels, snapshot=snapshot,
                                              discussion_cards=discussion_cards)
                            if messages is not None else [(mask(rendered_transcript, snapshot), False)])
        frontmatter = {
            "thread_id": thread_id,
            "subject": subject,
            "started_at": started_at.isoformat(),
            "archived_at": archived_at.isoformat(),
            "participants": participants,
            "forwarded_from_id": forwarded_from_id,
            "turns_used": turns_used,
        }
        # Serialize subject separately so its rendering remains prose while
        # every native frontmatter value retains its original exact bytes.
        parts = [("---\n", False)]
        for key, value in frontmatter.items():
            parts.append((yaml.safe_dump({key: value}, sort_keys=False), key != 'subject'))
        parts.append((f"---\n\n# Summary\n\n{summary}\n\n", False))
        parts.extend(transcript_parts)
        parts.append(("\n", False))
        body = mask_rendered(parts, snapshot)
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


def _transcript_parts(messages: list, *, guest_labels: dict[str, str] | None,
                      snapshot: Snapshot | None,
                      discussion_cards: dict[int, dict] | None = None) -> list[tuple[str, bool]]:
    parts: list[tuple[str, bool]] = [("# Transcript\n", False)]

    def prose(text: str) -> str:
        return mask(text, snapshot) if snapshot is not None else text

    for m in messages:
        guest = m.speaker in (guest_labels or {})
        speaker = prose(guest_labels[m.speaker]) if guest else m.speaker
        ts = m.created_at.isoformat() if hasattr(m.created_at, "isoformat") else str(m.created_at)
        kind_name = m.kind.value if hasattr(m.kind, "value") else str(m.kind)
        if kind_name not in {"message", "decline", "system"}:
            continue
        parts.extend([("\n## Message ", False), (str(m.seq), True), (" — ", False),
                      (speaker, not guest), (" · ", False), (ts, True), ("\n", False)])
        if kind_name == "message":
            if discussion_cards and (card := discussion_cards.get(m.id)):
                for role in ("selected", "root"):
                    ref = card[role]
                    if role == "selected" and ref["task_id"] == card["root"]["task_id"]:
                        continue
                    parts.extend([(f"- {role}: [", False), (ref["task_id"], True),
                                  ("](", False), (ref["href"], True), (") · ", False),
                                  (ref["status"], True), ("\n", False)])
                parts.append(("\n", False))
            parts.append((prose(m.body_markdown or ""), False))
            attachments = getattr(m, "attachments", []) or []
            if attachments:
                parts.append(("\nAttachments:", False))
            for attachment in attachments:
                parts.extend([(f"\n- {_inline_code(prose(attachment.display_name))} (`artifact:", False),
                              (attachment.artifact_name, True), ("`)", False)])
                if attachment.size_bytes is not None:
                    parts.extend([(" (", False), (str(attachment.size_bytes), True), (" bytes)", False)])
        elif kind_name == "decline":
            parts.append((f"> 👁 declined: {prose(m.decline_reason or '')}", False))
        else:
            payload = m.system_payload or {}
            tag = payload.get("kind_tag", "system")
            parts.append(("> ", False))
            if tag in {"participant_added", "participant_removed"}:
                action = "added" if tag == "participant_added" else "removed"
                direction = "to" if tag == "participant_added" else "from"
                parts.extend([(f"founder {action} ", False), (str(payload.get('agent_name')), True),
                              (f" {direction} the thread", False)])
            elif tag == "task_dispatched":
                parts.extend([("system: dispatched ", False), (str(payload.get('task_id')), True),
                              (" to ", False), (str(payload.get('target_agent')), True)])
                brief = prose(payload.get("brief_preview", ""))
                if brief:
                    parts.append((f" — {brief}", False))
            elif tag in {"task_completed", "task_failed", "task_escalated"}:
                tid, orig = payload.get("task_id"), payload.get("original_task_id")
                action = tag.removeprefix('task_')
                parts.extend([("**Task ", False), (str(tid), True), (f" {action}**", False)])
                if orig and orig != tid:
                    parts.extend([(" (chain root ", False), (str(orig), True), (")", False)])
                if tag == "task_completed":
                    summary = prose(payload.get("final_output_summary") or "").strip()
                    if summary:
                        parts.append((f" · {summary[:240]}", False))
                    output = payload.get("final_output_dir")
                    if output:
                        parts.append((f" · `{prose(output)}`", False))
                elif tag == "task_escalated":
                    from runtime.orchestrator.escalation_reason import escalation_preview
                    reason = escalation_preview(payload, mask_prose=prose)
                    if reason:
                        parts.append((f" · {reason}", False))
                else:
                    detail = task_failure_detail(payload)
                    if detail:
                        parts.append((f" · {prose(detail)}", False))
                    annotations: list[tuple[str, bool]] = []
                    if payload.get("cancelled"):
                        annotations.append(("founder-cancelled", False))
                    revisit = payload.get("revisit_task_id")
                    if revisit:
                        if annotations:
                            annotations.append(("; ", False))
                        annotations.extend([("revisiting as ", False), (str(revisit), True)])
                    elif payload.get("revisit_chain_length", 1) and payload.get("revisit_chain_length", 1) > 1:
                        if annotations:
                            annotations.append(("; ", False))
                        annotations.append(("no further revisits", False))
                    if annotations:
                        parts.append((" · ", False))
                        parts.extend(annotations)
            elif tag == "turn_cap_extended":
                parts.extend([("system: turn cap extended from ", False), (str(payload.get('prior_cap')), True),
                              (" to ", False), (str(payload.get('new_cap')), True)])
            elif tag == "archived":
                parts.append(("system: thread archived", False))
            elif tag in ("thread_guest_invited", "thread_guest_ended"):
                parts.append((prose(m.body_markdown or f"system: {tag}"), False))
            else:
                parts.append((f"system: {prose(tag)}", False))
        parts.append(("\n", False))
    return parts


def render_transcript_body(messages: list, *, guest_labels: dict[str, str] | None = None,
                           snapshot: Snapshot | None = None) -> str:
    """Render a chronological list of ThreadMessage into markdown."""
    parts = _transcript_parts(messages, guest_labels=guest_labels, snapshot=snapshot)
    return mask_rendered(parts, snapshot) if snapshot is not None else ''.join(text for text, _ in parts)
