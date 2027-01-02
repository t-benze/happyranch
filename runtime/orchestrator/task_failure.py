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
    text = payload.get("final_output_summary")
    if not isinstance(text, str):
        return ""
    if text == codex_failure(None, None) or any(text == codex_failure(code, None) for code in CODEX_REASONS):
        return text
    if re.fullmatch(r"Codex exited with status -?[0-9]{1,3}", text):
        return text
    return ""
