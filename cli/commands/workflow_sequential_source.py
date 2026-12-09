"""Read-only own-current-source continuation over the existing SID CLI audience."""
from __future__ import annotations

import argparse
import sys

import httpx

from cli._shared import resolve_org_slug
from runtime.runtime import port_file
from runtime.workflows.sequential_source_pages import SourceRunsPage, source_after


def source_page(client: httpx.Client, org: str, sid: str, cursor: str | None) -> SourceRunsPage:
    params = [('session_id', sid)] + ([] if cursor is None else [('cursor', cursor)])
    with client.stream('GET', f'/api/v1/orgs/{org}/workflows/sequential/source-runs', params=params) as response:
        raw = bytearray()
        for chunk in response.iter_bytes():
            if len(raw) + len(chunk) > 262144:
                raise ValueError('sequential_source_page_too_large')
            raw.extend(chunk)
        if response.status_code != 200:
            raise ValueError('sequential_source_page_refused')
        value = SourceRunsPage.model_validate_json(bytes(raw), strict=True)
        if value.org_slug != org:
            raise ValueError('sequential_source_page_invalid')
        source_after(value.next_cursor, value.org_slug, value.source_task_id)
        return value


def cmd_source_runs(args: argparse.Namespace) -> None:
    try:
        org = resolve_org_slug(args_org=args.org, available=[])
        port = port_file().read_text().strip()
        if not port.isascii() or not port.isdecimal() or not 0 < int(port) <= 65535:
            raise ValueError('daemon_port_unavailable')
        with httpx.Client(base_url=f'http://127.0.0.1:{port}',
                headers={'X-HappyRanch-Surface': 'cli'}, timeout=30.0) as client:
            page = source_page(client, org, args.session_id, args.cursor)
    except (OSError, ValueError, TypeError, httpx.HTTPError):
        print('error: sequential_source_page_unavailable', file=sys.stderr)
        raise SystemExit(2) from None
    print(page.model_dump_json())
