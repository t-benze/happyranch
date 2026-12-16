"""Filesystem writes for private dream transcripts."""
from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import Any

import yaml

from runtime.org_secrets.matching import Snapshot
from runtime.org_secrets.output import current_snapshot, mask, mask_rendered


_MAX_TRANSCRIPT_BYTES = 1024 * 1024


class InvalidDreamTranscript(ValueError):
    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(f"{code}: {message}")


class DreamStore:
    def __init__(self, root: Path) -> None:
        self._root = root
        root.mkdir(parents=True, exist_ok=True)

    def path_for(self, dream_id: str) -> Path:
        return self._root / f"{dream_id}.md"

    @classmethod
    def validate_transcript(cls, **fields: Any) -> None:
        """Measure both unmasked sections and the exact YAML before any write."""
        encoded = cls._format(**fields).encode("utf-8")
        if len(encoded) > _MAX_TRANSCRIPT_BYTES:
            raise InvalidDreamTranscript(
                "transcript_too_large",
                f"transcript is {len(encoded)} bytes, max {_MAX_TRANSCRIPT_BYTES}",
            )

    def write_transcript(
        self,
        *,
        dream_id: str,
        agent_name: str,
        local_date: str,
        window_start: str | None,
        window_end: str,
        summary: str,
        transcript_markdown: str,
        new_learnings_count: int,
        kb_candidate_count: int,
        founder_thread_id: str | None,
    ) -> Path:
        self.validate_transcript(
            dream_id=dream_id,
            agent_name=agent_name,
            local_date=local_date,
            window_start=window_start,
            window_end=window_end,
            summary=summary,
            transcript_markdown=transcript_markdown,
            new_learnings_count=new_learnings_count,
            kb_candidate_count=kb_candidate_count,
            founder_thread_id=founder_thread_id,
        )
        snapshot = current_snapshot(self._root.parent)
        body = self._format(
            dream_id=dream_id, agent_name=agent_name, local_date=local_date,
            window_start=window_start, window_end=window_end,
            summary=mask(summary, snapshot), transcript_markdown=mask(transcript_markdown, snapshot),
            new_learnings_count=new_learnings_count, kb_candidate_count=kb_candidate_count,
            founder_thread_id=founder_thread_id,
            snapshot=snapshot,
        )
        encoded = body.encode('utf-8')
        target = self.path_for(dream_id)
        fd, tmp_name = tempfile.mkstemp(dir=self._root, prefix=f".{dream_id}.", suffix=".tmp")
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(encoded)
            os.replace(tmp_name, target)
        except Exception:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)
            raise
        return target

    def read_transcript(self, dream_id: str) -> str:
        return self.path_for(dream_id).read_text(encoding="utf-8")

    @staticmethod
    def _format(
        *,
        dream_id: str,
        agent_name: str,
        local_date: str,
        window_start: str | None,
        window_end: str,
        summary: str,
        transcript_markdown: str,
        new_learnings_count: int,
        kb_candidate_count: int,
        founder_thread_id: str | None,
        snapshot: Snapshot | None = None,
    ) -> str:
        frontmatter = {
            "dream_id": dream_id,
            "agent_name": agent_name,
            "local_date": local_date,
            "window_start": window_start,
            "window_end": window_end,
            "new_learnings_count": new_learnings_count,
            "kb_candidate_count": kb_candidate_count,
            "founder_thread_id": founder_thread_id,
        }
        fm_text = yaml.safe_dump(frontmatter, sort_keys=False).strip()
        parts = [(f"---\n{fm_text}\n", True),
                 (f"---\n\n# Summary\n\n{summary}\n\n# Transcript\n\n{transcript_markdown}\n", False)]
        return mask_rendered(parts, snapshot) if snapshot is not None else ''.join(text for text, _ in parts)
