"""Closed task diagnostics shared by the writer and thread renderers."""

from __future__ import annotations

import re

CODEX_REASONS = {"cyber_policy": "Provider policy restriction"}


def codex_failure(code: object, returncode: int | None) -> str:
    if isinstance(code, str) and code in CODEX_REASONS:
        return f"{code} — {CODEX_REASONS[code]}"
    if returncode is None:
        return "Codex exit status unavailable"
    return f"Codex exited with status {returncode}"


def task_failure_detail(payload: dict) -> str:
    """Never treat a prefix of a historical summary as a safe diagnosis."""
    if payload.get("cancelled") or payload.get("status") != "failed":
        return ""
    return _codex_failure_detail(payload.get("final_output_summary"))


def _codex_failure_detail(text: object) -> str:
    if not isinstance(text, str):
        return ""
    if text == codex_failure(None, None) or any(text == codex_failure(code, None) for code in CODEX_REASONS):
        return text
    if re.fullmatch(r"Codex exited with status -?[0-9]{1,3}", text):
        return text
    return ""


def task_failure_note(note: str) -> str:
    """Keep carrier provenance, checking the complete leaf before display."""
    start = 0
    marker = "; causal_reason="
    while note.startswith("carrier chain leg ", start):
        boundary = note.find(marker, start)
        if boundary < 0:
            break
        start = boundary + len(marker)
    reason = note[start:]
    if re.match(r"\s*(agent session failed|cyber_policy|Codex exit)", reason, re.IGNORECASE):
        return note[:start] + (_codex_failure_detail(reason) or "Failed")
    return note
