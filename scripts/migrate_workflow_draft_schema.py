#!/usr/bin/env python3
"""Shared org-database path validation; the migration command is retired."""
from __future__ import annotations

import re
import sys

import yaml
from pathlib import Path

# A direct script invocation must use this checkout's release code.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from runtime.runtime import RuntimeDir  # noqa: E402


def resolve_org_database(runtime_root: Path, slug: str) -> Path:
    if (not runtime_root.is_absolute() or re.fullmatch(r'[a-z0-9-]{1,40}', slug) is None
            or slug in {'_pending', '_archive'}):
        raise ValueError('invalid_runtime_root_or_org_slug')
    root = runtime_root.resolve(strict=True)
    marker = root / 'happyranch.yaml'
    if marker.is_symlink() or not marker.is_file():
        raise ValueError('invalid_runtime_marker')
    data = yaml.safe_load(marker.read_text())
    if (not isinstance(data, dict) or type(data.get('schema_version')) is not int
            or data['schema_version'] != 2 or data.get('type') != 'multi-org-runtime'):
        raise ValueError('invalid_runtime_marker')
    runtime = RuntimeDir.load(root)
    org = runtime.orgs_dir / slug
    # A symlink may redirect to another org or even runtime-audit.db. Refuse it.
    if (runtime.orgs_dir.is_symlink() or org.is_symlink() or not org.is_dir()
            or org.resolve(strict=True) != root / 'orgs' / slug
            or (org / 'org').is_symlink() or (org / 'org' / 'teams.yaml').is_symlink()
            or not (org / 'org' / 'teams.yaml').is_file()):
        raise ValueError('not_an_initialized_org')
    path = org / 'happyranch.db'
    if path.is_symlink() or not path.is_file() or path.stat().st_nlink != 1:
        raise ValueError('missing_or_nonorg_database')
    return path
