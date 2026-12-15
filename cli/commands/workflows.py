"""Current sequential transports and retained cutover CLI."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import httpx

from cli import _shared
from cli._shared import require_absolute_payload_path, resolve_org_slug
from cli.client.client import DaemonNotRunning, DaemonStateInconsistent, OpcClient


def _print_error(response) -> None:
    code = None
    try:
        detail = response.json().get("detail")
        if isinstance(detail, dict):
            code = detail.get("code")
    except (AttributeError, ValueError):
        pass
    print(
        f"error ({response.status_code}): {code or response.text}",
        file=sys.stderr,
    )
    raise SystemExit(1)


def _founder_client() -> OpcClient:
    try:
        return OpcClient.from_env()
    except (DaemonNotRunning, DaemonStateInconsistent) as exc:
        print(f"error: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc


def cmd_workflow_cutover(args: argparse.Namespace) -> None:
    body = None
    if args.cutover_command == "request":
        absolute = require_absolute_payload_path(args.from_file, kind="workflow-cutover")
        try:
            body = json.loads(Path(absolute).read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            print("error: cannot read workflow cutover JSON payload", file=sys.stderr)
            raise SystemExit(1) from exc
        if not isinstance(body, dict):
            print("error: workflow cutover payload must be a JSON object", file=sys.stderr)
            raise SystemExit(1)
    try:
        client = _founder_client()
        slug = resolve_org_slug(args_org=args.org, available=_shared._fetch_available_orgs(client))
        base = f"/api/v1/orgs/{slug}/workflows/cutover"
        if args.cutover_command == "request":
            response = client.post(base + "/requests", json=body)
        elif args.cutover_command == "downgrade-preflight":
            response = client.get(base + "/downgrade-preflight")
        else:
            response = client.get(base)
    except httpx.HTTPError as exc:
        print("error: workflow cutover transport failed; retry requests with the same body/key", file=sys.stderr)
        raise SystemExit(1) from exc
    if response.status_code != 200:
        _print_error(response)
    result = response.json()
    if args.json:
        print(json.dumps(result, sort_keys=True))
    else:
        projection = result.get("projection", result)
        print(f"{projection['org_slug']}: {projection['state']} generation={projection['generation']}")
        if "eligible" in result:
            print(f"downgrade eligible: {str(result['eligible']).lower()}")
        for blocker in result.get("blockers", []):
            print(f"{blocker['code']}: {blocker['owner']} — {blocker['required_action']}")
    if args.cutover_command == "downgrade-preflight" and not result["eligible"]:
        raise SystemExit(1)


def cmd_workflow_create(args: argparse.Namespace) -> None:
    from runtime.runtime import port_file

    path = require_absolute_payload_path(args.from_file, kind="workflow-create")
    try:
        org = resolve_org_slug(args_org=args.org, available=[])
        with Path(path).open("rb") as source:
            raw = source.read(131073)
        if len(raw) > 131072:
            print("error: request_too_large", file=sys.stderr)
            raise SystemExit(2)
        port = port_file().read_text().strip()
        if not port.isascii() or not port.isdecimal() or not 0 < int(port) <= 65535:
            raise ValueError("daemon_port_unavailable")
        with httpx.Client(base_url=f"http://127.0.0.1:{port}", trust_env=False, timeout=30.0,
                          headers={"X-HappyRanch-Surface": "cli", "Content-Type": "application/json"}) as client:
            response = client.put(f"/api/v1/orgs/{org}/workflows/sequential/authoring/v1/agent/create",
                                  params={"session_id": args.session_id}, content=raw)
        if response.status_code != 200:
            _print_error(response)
        print(json.dumps(response.json(), ensure_ascii=False, sort_keys=True, separators=(",", ":")))
    except (OSError, ValueError, httpx.HTTPError):
        print("error: workflow create unavailable. Preserve the original bytes and operation key.", file=sys.stderr)
        raise SystemExit(2) from None


def register(sub: argparse._SubParsersAction) -> None:
    from cli.commands.workflow_sequential_cancel_close import register as register_cancel_close
    register_cancel_close(sub)
    workflows = sub.add_parser("workflows", help="Current sequential workflows and retained cutover state")
    workflow_sub = workflows.add_subparsers(dest="workflows_command", required=True)
    authoring = workflow_sub.add_parser('authoring', help='Team-manager workflow creation')
    create_help = ('Create a new Disabled org workflow from a current team-manager task session. '
                   'Only the Founder can edit, retire or Allow runs.')
    create = authoring.add_subparsers(required=True).add_parser('create', help=create_help, description=create_help)
    create.add_argument('--org', required=True)
    create.add_argument('--session-id', required=True)
    create.add_argument('--from-file', required=True, help='Absolute path to canonical org-workflow-save@1 JSON '
                        'with identity null and base_version 0')
    create.add_argument('--json', action='store_true', required=True)
    create.set_defaults(func=cmd_workflow_create)
    from cli.commands.workflow_sequential_transport import cmd_workflow_sequential
    sequential_help = ('Compose Start@1 or eligible @2 preset and org runs. '
                       'Submit via completion. Founder authoring is HTTP-only.')
    sequential = workflow_sub.add_parser('sequential', help=sequential_help, description=sequential_help)
    sequential_sub = sequential.add_subparsers(dest='sequential_command', required=True)
    for form in ('repository-preflight', 'repository-resolve', 'repository-bind', 'finalize'):
        command = sequential_sub.add_parser(form, help='Original @1 selected sessions only; unavailable to generic @2 runs')
        command.add_argument('--org', required=True)
        command.add_argument('--session-id', required=True)
        command.add_argument('--json', action='store_true', required=True)
        if form != 'repository-preflight':
            command.add_argument('--from-file', required=True)
        command.set_defaults(func=cmd_workflow_sequential)
    from cli.commands.workflow_sequential_start import cmd_workflow_sequential_start_compose
    compose = sequential_sub.add_parser('start-compose', help='Compose a pinned FINAL decision, @2 selects 1-8 preset or org runs with explicit eligible roles in one GET')
    compose.add_argument('--org', required=True)
    compose.add_argument('--session-id', required=True)
    compose.add_argument('--from-file', required=True)
    compose.add_argument('--json', action='store_true', required=True)
    compose.set_defaults(func=cmd_workflow_sequential_start_compose)
    from cli.commands.workflow_sequential_source import cmd_source_runs
    source = sequential_sub.add_parser('source-runs', help='Read one page of your current source unfinished-run headers')
    source.add_argument('--org', required=True)
    source.add_argument('--session-id', required=True)
    source.add_argument('--cursor')
    source.add_argument('--json', action='store_true', required=True)
    source.set_defaults(func=cmd_source_runs)
    cutover = workflow_sub.add_parser("cutover", help="Request and inspect workflow cutover")
    cutover_sub = cutover.add_subparsers(dest="cutover_command", required=True)
    for form in ("show", "request", "downgrade-preflight"):
        command = cutover_sub.add_parser(form)
        command.add_argument("--org", required=True)
        command.add_argument("--json", action="store_true")
        if form == "request":
            command.add_argument("--from-file", required=True)
        command.set_defaults(func=cmd_workflow_cutover)
