"""Task lifecycle, control, telemetry, and task-scoped agent callbacks."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from urllib.parse import quote

import httpx

from cli import _shared
from cli import identities
from cli._shared import _fmt_ts, _ok, resolve_org_slug
from cli.client.client import DaemonNotRunning, DaemonStateInconsistent, OpcClient
from runtime.infrastructure.db.task_reconciliation import (
    ReconciliationError, ReconciliationResponse, identifier, request_body, require, strict_json,
)
from runtime.orchestrator.task_failure import task_failure_note


def _lineage_response(response: httpx.Response) -> None:
    try:
        body = response.json()
    except ValueError:
        body = {"detail": {"code": "invalid_response"}}
    print(json.dumps(body, ensure_ascii=False))
    if not response.is_success or (isinstance(body, dict) and body.get("valid") is False):
        raise SystemExit(1)


def _lineage_local_error() -> None:
    print(json.dumps({"detail": {"code": "invalid_request"}}))
    raise SystemExit(2)


def cmd_preparation_recovery(args: argparse.Namespace) -> None:
    from runtime.infrastructure.db.tasks import repository_preparation_command, RepositoryPreparationError
    try:
        identifier(args.task_id)
        body = None
        if args.action == "reconcile-preparation":
            path = Path(args.from_file)
            require(path.is_absolute(), "invalid_request", 422)
            with path.open("rb") as stream:
                raw = stream.read(16385)
            body = repository_preparation_command(raw)
        client = OpcClient.from_env()
        slug = resolve_org_slug(args_org=args.org, available=_shared._fetch_available_orgs(client))
        url = f"/api/v1/orgs/{quote(slug, safe='')}/tasks/{quote(args.task_id, safe='')}/{args.action}"
        if body is None:
            params = {"operation_key": args.operation_key} if args.operation_key is not None else {}
            _lineage_response(client.get(url, params=params))
        else:
            # One send only. Transport/COMMIT ambiguity requires inspect with
            # this SAME operation key; never automatically reapply/new-key.
            _lineage_response(client.post(url, json=body))
    except (OSError, ReconciliationError, RepositoryPreparationError):
        _lineage_local_error()
    except (DaemonNotRunning, DaemonStateInconsistent, httpx.HTTPError):
        print(json.dumps({"detail": {"code": "transport_unavailable", "committed": None, "readback_required": True}}))
        raise SystemExit(1) from None


def cmd_reconcile_failed_continuation(args: argparse.Namespace) -> None:
    try:
        path = Path(args.from_file)
        require(path.is_absolute() and path.is_file(), "invalid_request", 422)
        with path.open("rb") as stream:
            raw = stream.read(16385)
        require(len(raw) <= 16384, "invalid_request", 422)
        body = request_body(raw)
        identifier(args.task_id)
    except (OSError, ReconciliationError):
        _lineage_local_error()
    try:
        client = OpcClient.from_env()
        slug = resolve_org_slug(args_org=args.org, available=_shared._fetch_available_orgs(client))
        response = client.post(
            f"/api/v1/orgs/{quote(slug, safe='')}/tasks/{quote(args.task_id, safe='')}/reconcile-failed-continuation",
            json=body,
        )
        if response.status_code >= 500:
            try:
                detail = response.json().get("detail", {})
                code = detail.get("code") if isinstance(detail, dict) else None
            except (ValueError, AttributeError):
                code = None
            # Only closed service codes are reflected; never echo an arbitrary
            # server body into a diagnostic about a potentially committed write.
            safe_codes = {"database_busy", "storage_unavailable", "control_unavailable",
                          "commit_uncertain", "rollback_uncertain"}
            print(json.dumps({"detail": {"code": code if type(code) is str and code in safe_codes else "storage_unavailable",
                              "committed": None, "readback_required": True}}))
            raise SystemExit(1)
        if response.is_success:
            try:
                ReconciliationResponse.model_validate(strict_json(response.content))
            except (ValueError, ReconciliationError):
                print(json.dumps({"detail": {"code": "invalid_response", "committed": None, "readback_required": True}}))
                raise SystemExit(1) from None
        _lineage_response(response)
    except (DaemonNotRunning, DaemonStateInconsistent, httpx.HTTPError):
        print(json.dumps({"detail": {"code": "transport_unavailable", "committed": None, "readback_required": True}}))
        raise SystemExit(1) from None


def cmd_verify_retry_link(args: argparse.Namespace) -> None:
    import re

    query = {"mode": args.mode}
    selectors = ("target_agent", "failed_child_id", "operation_key", "existing_successor_id",
                 "current_descendant_id", "thread_id", "operator_task_id", "version")
    query.update({name: getattr(args, name) for name in selectors if getattr(args, name) is not None})
    required = {"retry": {"mode", "target_agent"}, "receipt": {"mode", "operation_key"},
                "preflight": {"mode", "version", "operation_key", "existing_successor_id",
                              "current_descendant_id", "thread_id", "operator_task_id"}}[args.mode]
    optional = {"failed_child_id"} if args.mode == "retry" else set()
    try:
        identifier(args.task_id)
        require(required <= set(query) <= required | optional, "invalid_request", 422)
        for value in query.values():
            identifier(value)
        require((args.session_id is not None) == (args.mode == "preflight"), "invalid_request", 422)
        if args.mode != "retry":
            require(re.fullmatch(r"[A-Za-z0-9._:-]{1,128}", args.operation_key) is not None, "invalid_request", 422)
        if args.mode == "preflight":
            identifier(args.session_id)
            require(args.version in ("1", "2"), "invalid_request", 422)
    except ReconciliationError:
        _lineage_local_error()
    try:
        client = OpcClient.from_env()
        slug = resolve_org_slug(args_org=args.org, available=_shared._fetch_available_orgs(client))
        headers = {"X-HappyRanch-Task-Session": args.session_id} if args.mode == "preflight" else {}
        _lineage_response(client.get(
            f"/api/v1/orgs/{quote(slug, safe='')}/tasks/{quote(args.task_id, safe='')}/retry-verification",
            params=query, headers=headers,
        ))
    except (DaemonNotRunning, DaemonStateInconsistent, httpx.HTTPError):
        print(json.dumps({"detail": {"code": "transport_unavailable"}}))
        raise SystemExit(1) from None


def task_selection_arguments(parser: argparse.ArgumentParser, *, clear: bool = False) -> None:
    for field in ("model", "reasoning-effort"):
        group = parser.add_mutually_exclusive_group()
        group.add_argument("--" + field, default=None, help="Task override; omit for the agent default (revisit: carry)")
        if clear:
            group.add_argument("--clear-" + field + "-override", action="store_true", help="Clear the saved task override")


def task_selection_payload(args: argparse.Namespace, body: dict | None = None) -> dict:
    """Validate local syntax before connecting; executor choices are server-owned."""
    from runtime.adapters import validate_builtin_reasoning_effort
    payload = dict(body or {})
    for field in ("model", "reasoning_effort"):
        value = getattr(args, field, None)
        clear = getattr(args, "clear_" + field + "_override", False)
        if clear and value is not None:
            raise SystemExit(f"--{field.replace('_', '-')} and its clear flag are mutually exclusive")
        if clear:
            payload[field] = None
        elif value is not None:
            payload[field] = value
        selected = payload.get(field)
        if selected is not None:
            if not isinstance(selected, str) or not selected.strip():
                raise SystemExit(f"{field} must be a non-empty string or null")
            if field == "reasoning_effort":
                try:
                    validate_builtin_reasoning_effort(selected)
                except ValueError as exc:
                    raise SystemExit(str(exc)) from exc
    return payload


def cmd_run(args: argparse.Namespace) -> None:
    """Submit a task and return immediately.

    The CLI does not stream events. Use `happyranch tail <task_id>` to attach to
    a running task, or `happyranch details <task_id>` for a snapshot.
    """
    selection = task_selection_payload(args)
    identities.validate_address(args.owner)
    if args.brief_file:
        try:
            brief = Path(args.brief_file).expanduser().read_text(encoding="utf-8")
        except OSError as exc:
            print(f"Error reading brief file {args.brief_file}: {exc}")
            sys.exit(1)
    else:
        brief = args.brief
    if not brief.strip():
        print("Error: brief is empty")
        sys.exit(1)
    try:
        client = OpcClient.from_env()
    except (DaemonNotRunning, DaemonStateInconsistent) as exc:
        print(f"Error: {exc}")
        sys.exit(1)

    slug = resolve_org_slug(
        args_org=args.org, available=_shared._fetch_available_orgs(client),
    )
    payload: dict = {"brief": brief, **selection}
    if args.team:
        payload["team"] = args.team
    if args.owner:
        payload["owner"] = identities.resolve_targets(client, slug, [args.owner], context="task_owner")[0]
    # Handle --attach references.
    attachments_list = (
        getattr(args, "attachments", None)
        if hasattr(args, "attachments") and isinstance(getattr(args, "attachments", None), list)
        else None
    )
    if attachments_list:
        payload_attachments: list[dict] = []
        for ref in attachments_list:
            parts = ref.split(":", 1)
            storage_key = parts[0]
            display_name = parts[1] if len(parts) > 1 else None
            item = {"storage_key": storage_key}
            if display_name:
                item["display_name"] = display_name
            payload_attachments.append(item)
        payload["attachments"] = payload_attachments
    from cli.commands.task_attributes import creation_values, transport_failure
    try:
        if getattr(args, "attr", None):
            payload["attributes"] = creation_values(client, f"/api/v1/orgs/{slug}", args.attr, args.session_id)
        r = client.post(f"/api/v1/orgs/{slug}/tasks", json=payload)
    except httpx.HTTPError:
        transport_failure()
    if not _ok(r):
        return
    task_id = r.json()["task_id"]
    print(f"Submitted {task_id}. Attach with: happyranch tail {task_id}")



def cmd_tail(args: argparse.Namespace) -> None:
    """Reattach to a running task and stream its events until terminal."""
    try:
        client = OpcClient.from_env()
    except (DaemonNotRunning, DaemonStateInconsistent) as exc:
        print(f"Error: {exc}")
        sys.exit(1)
    slug = resolve_org_slug(
        args_org=args.org, available=_shared._fetch_available_orgs(client),
    )
    _stream_task_events(client, slug, args.task_id)



def _stream_task_events(client: OpcClient, slug: str, task_id: str) -> None:
    import json as _json

    import httpx

    try:
        for payload in client.stream("GET", f"/api/v1/orgs/{slug}/tasks/{task_id}/events"):
            try:
                event = _json.loads(payload)
            except _json.JSONDecodeError:
                print(payload)
                continue
            etype = event.get("type", "?")
            print(f"[{etype}] {event}")
            if etype in ("task_complete", "task_blocked", "task_failed"):
                return
    except httpx.HTTPStatusError as exc:
        # OpcClient.stream calls raise_for_status(), so a 404 (e.g. unknown
        # task id from `happyranch tail`) lands here. Surface a clean message instead
        # of an httpx traceback.
        print(f"Error: stream failed for {task_id} ({exc.response.status_code})")
        sys.exit(1)
    except KeyboardInterrupt:
        print(f"\nDetached. Reattach with: happyranch tail {task_id}")



def _print_pause(pause: dict) -> None:
    print(f"Root pause: {pause['root_task_id']} {pause['control_state']} "
          f"(generation {pause['generation']}, lifecycle {pause['lifecycle_status']})")
    for blocker in pause['blockers']:
        print(f"  {blocker['kind']}: {blocker['task_id']} {blocker.get('job_id') or ''} {blocker['reason']}")
    if not pause['evidence_complete']:
        print("  Execution evidence is incomplete.")


def cmd_pause_control(args: argparse.Namespace) -> None:
    import json
    try:
        client = OpcClient.from_env()
    except (DaemonNotRunning, DaemonStateInconsistent) as exc:
        print(f"Error: {exc}")
        sys.exit(1)
    slug = resolve_org_slug(args_org=args.org, available=_shared._fetch_available_orgs(client))
    generation = args.expected_generation
    if generation is None:
        response = client.get(f"/api/v1/orgs/{slug}/tasks/{args.task_id}")
        if not _ok(response):
            sys.exit(1)
        generation = response.json()['pause']['generation']
    response = client.post(f"/api/v1/orgs/{slug}/tasks/{args.task_id}/{args.pause_action}",
                           json={"expected_generation": generation})
    # Conflicts are presented once. Never read and retry a stale toggle.
    if not _ok(response):
        sys.exit(1)
    body = response.json()
    if args.json:
        print(json.dumps(body, indent=2))
    else:
        print("Control changed." if body['changed'] else "Control unchanged.")
        _print_pause(body['pause'])


def _cmd_pause_overview(args: argparse.Namespace, client: OpcClient, slug: str) -> None:
    import json
    cursor = None
    seen = set()
    while True:
        params = {"limit": args.limit}
        if cursor is not None:
            params['before'] = cursor
        response = client.get(f"/api/v1/orgs/{slug}/tasks/pause-overview", params=params)
        if not _ok(response):
            sys.exit(1)
        body = response.json()
        if args.json:
            print(json.dumps(body, indent=2))
        else:
            print(f"Task pause overview — {slug} — {body['observed_at']}")
            for name in ('unheld_runnable', 'pausing', 'paused', 'terminal_drain', 'unavailable_roots'):
                print(name.replace('_', ' ') + ':')
                for pause in body[name]:
                    _print_pause(pause)
            print("Counts: " + (json.dumps(body['counts']) if body['counts'] is not None else "unavailable for this bounded snapshot"))
            print("This overview does not establish that restarting is safe; other roots and background sessions can start.")
        cursor = body['next_cursor']
        if not args.all_pages or cursor is None:
            return
        if cursor in seen:
            print("Error: repeated overview cursor")
            sys.exit(1)
        seen.add(cursor)


def cmd_cleanup_owner_idle(args: argparse.Namespace) -> None:
    """Return a task-bound snapshot. Only an explicit idle=true permits action."""
    try:
        client = OpcClient.from_env()
        slug = resolve_org_slug(args_org=args.org, available=_shared._fetch_available_orgs(client))
        agent = identities.filter_target(client, slug, args.agent)
        response = client.get(
            f"/api/v1/orgs/{quote(slug, safe='')}/tasks/{quote(args.task_id, safe='')}/jobs/owner-idle/receipt",
            params={"agent": agent, "session_id": args.session_id},
        )
        if not _ok(response):
            raise SystemExit(1)
        body = strict_json(response.content)
        binding = dict(task_id=args.task_id, agent=agent, session_id=args.session_id)
        if (set(body) != binding.keys() | {"idle", "sessions", "jobs", "reasons"}
                or any(body[key] != value for key, value in binding.items())
                or any(not isinstance(body[key], list) for key in ("sessions", "jobs", "reasons"))
                or body["idle"] is not (not body["reasons"] and not body["sessions"] and not body["jobs"])):
            raise ValueError("owner_idle_response_mismatch")
        print(json.dumps(body, separators=(",", ":")) if args.json else
              "idle" if body["idle"] else "busy or unknown")
    except (DaemonNotRunning, DaemonStateInconsistent, httpx.HTTPError, ValueError, ReconciliationError) as exc:
        print("Error: owner_idle_unknown", file=sys.stderr)
        raise SystemExit(1) from exc


def cmd_session_deadline(args: argparse.Namespace) -> None:
    """Read the current ordinary attempt's retained deadline, or refuse."""
    try:
        client = OpcClient.from_env()
        slug = resolve_org_slug(args_org=args.org, available=_shared._fetch_available_orgs(client))
        agent = identities.filter_target(client, slug, args.agent)
        response = client.get(
            f"/api/v1/orgs/{quote(slug, safe='')}/tasks/{quote(args.task_id, safe='')}/session-deadline",
            params={"agent": agent, "session_id": args.session_id},
        )
        if not _ok(response):
            raise SystemExit(1)
        body = response.json()
        if (not isinstance(body, dict) or body.get("task_id") != args.task_id
                or body.get("session_id") != args.session_id or body.get("agent") != agent
                or not isinstance(body.get("deadline_at"), str)):
            raise ValueError("session_deadline_response_mismatch")
        print(json.dumps(body, separators=(",", ":")) if args.json else body["deadline_at"])
    except (DaemonNotRunning, DaemonStateInconsistent, httpx.HTTPError, ValueError) as exc:
        print(f"Error: session deadline unavailable: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc


def cmd_tasks(args: argparse.Namespace) -> None:
    """List recent tasks."""
    roots = getattr(args, "roots", False)
    compact = getattr(args, "cleanup_census", False) is True
    if compact and (not args.agent or not args.json or not args.all_pages or roots
                    or args.pause_overview or getattr(args, "status", None) or getattr(args, "block_kind", None)):
        print("Error: --cleanup-census requires --agent --all-pages --json without other views/filters", file=sys.stderr)
        raise SystemExit(2)
    export = getattr(args, "export", None)
    attribute_params = {name: getattr(args, name, []) for name in ("attr_min", "attr_max", "attr_set", "attr_not_set")}
    roots_options = any(attribute_params.values()) or getattr(args, "before", None) is not None or export
    if ((roots_options and not roots)
        or (getattr(args, "output", None) is not None and not export)
        or (export and (args.all_pages or args.json or args.pause_overview))
        or (args.pause_overview and (roots or roots_options))):
        print("Error: attribute filters, --before and --export require --roots; --output requires --export; "
              "export conflicts with --all-pages/--json/--pause-overview; roots conflicts with --pause-overview.",
              file=sys.stderr)
        raise SystemExit(2)
    identities.validate_address(args.agent)
    try:
        client = OpcClient.from_env()
    except (DaemonNotRunning, DaemonStateInconsistent) as exc:
        print(f"Error: {exc}", file=sys.stderr if roots else sys.stdout)
        sys.exit(1)
    if getattr(args, "pause_overview", False) and not args.org:
        print("Error: tasks --pause-overview requires explicit --org")
        sys.exit(2)
    try:
        slug = resolve_org_slug(
            args_org=args.org, available=_shared._fetch_available_orgs(client),
        )
    except httpx.HTTPError as exc:
        if not roots:
            raise
        print(f"Error: task read unavailable: {str(exc)[:512]}", file=sys.stderr)
        raise SystemExit(1) from exc
    if getattr(args, "pause_overview", False):
        return _cmd_pause_overview(args, client, slug)

    filter_agent = identities.filter_target(client, slug, args.agent)
    params: dict = {"limit": args.limit}
    if compact:
        params["cleanup_census"] = True
    if getattr(args, "status", None):
        params["status"] = args.status
    if getattr(args, "block_kind", None):
        params["block_kind"] = args.block_kind
    agent = filter_agent
    if isinstance(agent, str) and agent:
        params["assigned_agent"] = agent
    if roots:
        params.update({key: values for key, values in attribute_params.items() if values})
    if export:
        if args.before is not None:
            params["before"] = args.before
        return _cmd_roots_export(args, client, slug, params)
    all_pages = getattr(args, "all_pages", False) is True
    tasks: list[dict] = []
    seen_ids: set[str] = set()
    seen_cursors: set[str] = set()
    cursor: str | None = getattr(args, "before", None) if roots else None
    if cursor is not None:
        seen_cursors.add(cursor)
    while True:
        page_params = dict(params)
        if cursor is not None:
            page_params["before"] = cursor
        try:
            r = client.get(f"/api/v1/orgs/{slug}/tasks" + ("/roots" if roots else ""), params=page_params)
        except httpx.HTTPError as exc:
            if not roots:
                raise
            print(f"Error: task read unavailable: {str(exc)[:512]}", file=sys.stderr)
            raise SystemExit(1) from exc
        if not _ok(r):
            if compact:
                raise SystemExit(1)
            return
        body = r.json()
        if compact and (not isinstance(body, dict) or "next_cursor" not in body):
            print("Error: cleanup census pagination is incomplete", file=sys.stderr)
            raise SystemExit(1)
        page = body.get("tasks") if isinstance(body, dict) else None
        next_cursor = body.get("next_cursor") if isinstance(body, dict) else None
        if not isinstance(page, list) or any(not isinstance(row, dict) for row in page):
            print("Error: task pagination returned malformed entries", file=sys.stderr)
            sys.exit(1)
        for row in page:
            task_id = row.get("task_id")
            if not isinstance(task_id, str) or not task_id or task_id in seen_ids:
                print("Error: task pagination returned duplicate or malformed ids", file=sys.stderr)
                sys.exit(1)
            if compact and (
                set(row) != {"task_id", "assigned_agent", "status", "completed_at", "cleanup_marker"}
                or row.get("assigned_agent") != agent
                or not isinstance(row.get("status"), str)
                or not isinstance(row.get("cleanup_marker"), str)
                or (row.get("completed_at") is not None and not isinstance(row["completed_at"], str))
            ):
                print("Error: cleanup census returned malformed or foreign entries", file=sys.stderr)
                raise SystemExit(1)
            seen_ids.add(task_id)
            tasks.append(row)
        if compact and next_cursor is not None and (not page or next_cursor != page[-1]["task_id"]):
            print("Error: cleanup census cursor does not match page", file=sys.stderr)
            raise SystemExit(1)
        if not all_pages or next_cursor is None:
            break
        if not isinstance(next_cursor, str) or not next_cursor or next_cursor in seen_cursors:
            print("Error: task pagination cursor did not advance", file=sys.stderr)
            sys.exit(1)
        seen_cursors.add(next_cursor)
        cursor = next_cursor
    if all_pages:
        tasks.sort(key=lambda row: row["task_id"])
    if roots and not all_pages and next_cursor is not None:
        print(f"Next page: --before {next_cursor}", file=sys.stderr)
    if getattr(args, "json", False) is True:
        import json as _json
        print(_json.dumps(tasks, separators=(",", ":")) if compact else _json.dumps(tasks, indent=2))
        return
    if not tasks:
        print("No tasks found.")
        return
    print(f"{'ID':<12} {'Team':<16} {'Status':<22} {'Agent':<18} Brief")
    print("-" * 102)
    names = identities.labels(client, slug)
    for t in tasks:
        brief = t["brief"][:40] + "..." if len(t["brief"]) > 40 else t["brief"]
        agent = identities.display(names, t.get("assigned_agent"))
        status = t["status"]
        if t.get("block_kind"):
            status = f"{status}({t['block_kind']})"
        # Revisit marker — appended after the brief so row widths stay stable
        # for non-revisit rows. `↩` is a U+21A9 leftwards arrow with hook.
        if t.get("revisit_of_task_id"):
            brief = f"{brief}  ↩ {t['revisit_of_task_id']}"
        if roots:
            for key, presence in sorted(t.get("attribute_values", {}).items()):
                value = json.dumps(presence["value"], ensure_ascii=False) if presence["present"] else "<not-set>"
                brief += f"  {key}={value}"
        team = t.get("team") or "-"
        if t.get("pause", {}).get("effective_hold"):
            _print_pause(t["pause"])
        print(f"{t['task_id']:<12} {team:<16} {status:<22} {agent:<18} {brief}")


def _cmd_roots_export(args: argparse.Namespace, client: OpcClient, slug: str, params: dict) -> None:
    """Write one successful server body byte-for-byte; diagnostics use stderr."""
    try:
        response = client.get(f"/api/v1/orgs/{slug}/tasks/roots/export", params={**params, "format": args.export})
        if not response.is_success:
            print(f"Error: task export HTTP {response.status_code}: {response.text[:512]}", file=sys.stderr)
            raise SystemExit(1)
        if args.output is not None:
            Path(args.output).write_bytes(response.content)
        elif hasattr(sys.stdout, "buffer"):
            sys.stdout.buffer.write(response.content)
        else:
            sys.stdout.write(response.content.decode("utf-8"))
        cursor = response.headers.get("X-HappyRanch-Next-Cursor")
        print(f"Export limit={response.headers.get('X-HappyRanch-Export-Limit')} "
              f"page_full={response.headers.get('X-HappyRanch-Page-Full')}"
              + (f"; next page: --before {cursor}" if cursor else ""), file=sys.stderr)
    except (httpx.HTTPError, OSError) as exc:
        print(f"Error: task export unavailable: {str(exc)[:512]}", file=sys.stderr)
        raise SystemExit(1) from exc



def _print_work_status(ws: dict) -> None:
    """Render the derived work-status summary (TASK-5522) compactly.

    Always distinguishes the heartbeat/liveness observation from an actual
    agent-written update: the heartbeat line is explicitly labeled with its
    freshness, and the update line comes ONLY from a real ``progress`` audit
    receipt — never from a heartbeat. States that cannot claim a receipt say
    so explicitly instead of implying activity.
    """
    label = ws.get("label") or ws.get("state") or "unknown"
    print(f"Work status: {label}")
    if not ws.get("applicable"):
        reason = ws.get("reason")
        if reason:
            print(f"  Reason:     {reason}")
        return
    if ws.get("session_start_ts"):
        print(f"  Start:      {_fmt_ts(ws['session_start_ts'])}")
    hb = ws.get("heartbeat") or {}
    if hb.get("timestamp"):
        freshness = hb.get("freshness") or "unavailable"
        print(f"  Heartbeat:  {_fmt_ts(hb['timestamp'])} ({freshness})")
    elif hb.get("freshness") == "unavailable":
        print("  Heartbeat:  none observed")
    prog = ws.get("latest_progress")
    if prog and prog.get("timestamp"):
        msg = prog.get("message")
        if msg:
            clipped = msg if len(msg) <= 80 else msg[:77] + "..."
            print(f'  Update:     {_fmt_ts(prog["timestamp"])} — "{clipped}"')
        else:
            print(f"  Update:     {_fmt_ts(prog['timestamp'])} (content unavailable)")
    elif ws.get("reason") == "history_truncated":
        print("  Update:     Update unavailable (task history too large)")
    else:
        # Explicit actionable no-substantive-update state — never silence.
        print("  Update:     No substantive update recorded")


_TERMINAL_JOB_STATUSES = frozenset({"completed", "failed", "rejected"})


def _finished_jobs_waiting(task: dict, body: dict) -> str | None:
    """Mirror the web finished-jobs qualifier (TaskDetailPage, PR #1233).

    A job-parked in_progress task whose blocking jobs are ALL terminal is no
    longer waiting on jobs: it waits to be resumed. Display only; block_kind
    is left untouched. Returns None to keep the ordinary output.
    """
    if task.get("status") != "in_progress" or task.get("block_kind") != "blocked_on_job":
        return None
    jobs = body.get("blocked_on_jobs")
    if not isinstance(jobs, list) or not jobs or not all(
        isinstance(entry, dict) and entry.get("status") in _TERMINAL_JOB_STATUSES for entry in jobs
    ):
        return None
    pause = body.get("pause")
    held = isinstance(pause, dict) and pause.get("effective_hold") is True
    return "jobs finished · held by root pause" if held else "jobs finished · resume pending"


def cmd_details(args: argparse.Namespace) -> None:
    """Show status of a specific task."""
    try:
        client = OpcClient.from_env()
    except (DaemonNotRunning, DaemonStateInconsistent) as exc:
        print(f"Error: {exc}")
        sys.exit(1)
    slug = resolve_org_slug(
        args_org=args.org, available=_shared._fetch_available_orgs(client),
    )
    r = client.get(f"/api/v1/orgs/{slug}/tasks/{args.task_id}")
    if r.status_code == 404:
        print(f"Task {args.task_id} not found.")
        sys.exit(1)
    if not _ok(r):
        return
    body = r.json()
    if getattr(args, "json", False):
        import json
        print(json.dumps(body, indent=2))
        return
    task = body["task"]
    if body.get("pause"):
        _print_pause(body["pause"])

    names = identities.labels(client, slug)

    # Revisit header: shown only when this task IS a revisit.
    if task.get("revisit_of_task_id"):
        prior = body.get("predecessor_prior_status") or "unknown"
        print(f"Revisit of: {task['revisit_of_task_id']}  (predecessor: {prior})")
        chain = body.get("revisit_chain") or []
        if len(chain) > 1:
            # walk_revisit_chain returns [task, predecessor, ..., original].
            # Reverse so the oldest predecessor is leftmost and ← reads
            # "created from": original ← ... ← current (this).
            display = list(reversed(chain))
            display[-1] = f"{display[-1]} (this)"
            print(f"Chain:      {' ← '.join(display)}")

    if task.get("originating_thread_id"):
        print(f"Thread:     {task['originating_thread_id']}")
        print(f"Origin task: {task['originating_task_id']}")
    if task.get("dispatched_from_thread_id"):
        print(f"Dispatched: {task['dispatched_from_thread_id']}")

    print(f"Task:       {task['task_id']}")
    print(f"Team:       {task.get('team', '-')}")
    print(f"Status:     {task['status']}")
    print(f"Agent:      {identities.display(names, task.get('assigned_agent'))}")
    print(f"Brief:      {task['brief']}")
    print(f"Created:    {_fmt_ts(task['created_at'])}")
    print(f"Updated:    {_fmt_ts(task['updated_at'])}")
    # Work-status summary (TASK-5522): derived server-side from the task
    # record + audit rows. Rendered when the envelope carries it; falls back
    # to the legacy heartbeat line for older daemons/fixtures.
    ws = body.get("work_status")
    if isinstance(ws, dict):
        _print_work_status(ws)
    elif task["status"] == "in_progress" and task.get("last_heartbeat"):
        # Liveness — useful only while a subprocess is alive. After terminal
        # transitions the heartbeat is stale by definition (queue worker
        # cancelled the heartbeat coroutine on completion), so suppress to
        # avoid implying the task is still moving.
        print(f"Heartbeat:  {_fmt_ts(task['last_heartbeat'])}")
    if task.get("block_kind"):
        print(f"Block kind: {task['block_kind']}")
    if body.get("blocked_on_jobs"):
        print("Blocked on jobs:")
        for entry in body["blocked_on_jobs"]:
            print(f"  {entry['job_id']}  {entry['status']}")
    finished = _finished_jobs_waiting(task, body)
    if finished:
        print(f"Waiting:    {finished}")
    if body.get("active_chain"):
        chain = body["active_chain"]
        total_legs = 1 + len(chain.get("legs", []))
        current_idx = chain.get("step_index", 0)
        print(f"\nCurrent workflow chain (step {current_idx + 1} of {total_legs}):")
        # First leg is the implicit decision.agent/prompt — only the first_leg_expect_verdict
        # is captured in active_chain (the agent name/brief live in the orchestration_step
        # audit row referenced by step_audit_id, not in active_chain).
        first_marker = "▶" if current_idx == 0 else "✓"
        first_verdict_note = (
            f" (expecting: {chain['first_leg_expect_verdict']})"
            if chain.get("first_leg_expect_verdict") else ""
        )
        print(f"  {first_marker} Leg 1  (first leg — see orchestration_step audit){first_verdict_note}")
        for i, leg in enumerate(chain.get("legs", []), start=2):
            if current_idx == i - 1:
                marker = "▶"
            elif current_idx >= i:
                marker = "✓"
            else:
                marker = "⋯"
            verdict_note = (
                f" (expecting: {leg['expect_verdict']})"
                if leg.get("expect_verdict") else ""
            )
            agent = identities.display(names, leg.get("agent", ""))
            prompt_excerpt = (leg.get("prompt") or "")[:40]
            print(f"  {marker} Leg {i}  {agent:<14} {prompt_excerpt}{verdict_note}")
    escalation_reason = body.get("escalation_reason")
    has_escalation_group = (
        task.get("status") == "escalated"
        and isinstance(escalation_reason, dict)
        and (escalation_reason.get("secondary") or escalation_reason.get("decision_requested"))
    )
    if has_escalation_group:
        if escalation_reason.get("primary"):
            print(f"Escalation reason: {escalation_reason['primary']}")
        if escalation_reason.get("decision_requested"):
            print(f"Decision requested: {escalation_reason['decision_requested']}")
            print(f"Recommendation: {escalation_reason['recommendation']}")
        if escalation_reason.get("secondary"):
            print(f"Automatic escalation: {escalation_reason['secondary']}")
    elif task.get("note"):
        note = task_failure_note(task["note"]) if task["status"] == "failed" else task["note"]
        print(f"Note:       {note}")
    if body.get("results"):
        print(f"\nResults ({len(body['results'])}):")
        full = getattr(args, "full", False)
        for r_ in body["results"]:
            header = f"  - [{identities.display(names, r_['agent'])}] confidence={r_['confidence_score']}"
            if full:
                print(header)
                for line in (r_["output_summary"] or "").splitlines() or [""]:
                    print(f"      {line}")
            else:
                print(f"{header}  {r_['output_summary'][:80]}")
    if body.get("audit_log"):
        print(f"\nAudit log ({len(body['audit_log'])} entries):")
        for log in body["audit_log"]:
            line = (
                f"  {_fmt_ts(log['timestamp'])}  {identities.display(names, log['agent']):20s}  {log['action']}"
            )
            # Inline the progress message so a long-running task's history
            # reads as a story instead of a sequence of identical "progress"
            # rows. Other actions stay terse — payload is in `happyranch audit --json`.
            if log["action"] == "progress":
                msg = (log.get("payload") or {}).get("message", "")
                if msg:
                    line += f"  {msg}"
            print(line)

    # Revisit footer: shown only when this task HAS been revisited.
    direct = body.get("direct_revisits") or []
    if direct:
        print(f"\nRevisited as: {', '.join(direct)}")



def cmd_audit(args: argparse.Namespace) -> None:
    """Show filtered audit-log entries via the daemon."""
    import json as _json

    identities.validate_address(args.agent)
    try:
        client = OpcClient.from_env()
    except (DaemonNotRunning, DaemonStateInconsistent) as exc:
        print(f"Error: {exc}")
        sys.exit(1)

    slug = resolve_org_slug(
        args_org=args.org, available=_shared._fetch_available_orgs(client),
    )
    filter_agent = identities.filter_target(client, slug, args.agent)
    params: dict[str, str | int] = {}
    if args.task_id is not None:
        params["task_id"] = args.task_id
    if args.agent is not None:
        params["agent"] = filter_agent
    if args.action is not None:
        params["action"] = args.action
    if args.since is not None:
        params["since"] = args.since
    all_pages = getattr(args, "all_pages", False) is True
    if args.limit is not None:
        params["limit"] = args.limit
    elif all_pages:
        params["limit"] = 1000

    entries: list[dict] = []
    seen_ids: set[int] = set()
    seen_cursors: set[str] = set()
    cursor: str | None = None
    while True:
        page_params = dict(params)
        if cursor is not None:
            page_params["cursor"] = cursor
        r = client.get(f"/api/v1/orgs/{slug}/audit", params=page_params)
        if not _ok(r):
            return
        body = r.json()
        page = body.get("entries") if isinstance(body, dict) else None
        next_cursor = body.get("next_cursor") if isinstance(body, dict) else None
        if not isinstance(page, list) or any(not isinstance(row, dict) for row in page):
            print("Error: audit pagination returned malformed entries", file=sys.stderr)
            sys.exit(1)
        for row in page:
            row_id = row.get("id")
            if not isinstance(row_id, int) or isinstance(row_id, bool) or row_id in seen_ids:
                print("Error: audit pagination returned duplicate or malformed ids", file=sys.stderr)
                sys.exit(1)
            seen_ids.add(row_id)
            entries.append(row)
        if not all_pages or next_cursor is None:
            break
        if not isinstance(next_cursor, str) or not next_cursor or next_cursor in seen_cursors:
            print("Error: audit pagination cursor did not advance", file=sys.stderr)
            sys.exit(1)
        seen_cursors.add(next_cursor)
        cursor = next_cursor

    if all_pages:
        entries.sort(key=lambda row: row["id"])

    if args.json:
        print(_json.dumps(entries, indent=2))
        return

    if not entries:
        print("No audit entries match the filters.")
        return

    print(f"{'Timestamp':<20} {'Task':<10} {'Agent':<22} {'Action':<22} Payload")
    print("-" * 120)
    names = identities.labels(client, slug)
    for e in entries:
        ts = _fmt_ts(e.get("timestamp"))
        task = e.get("task_id") or "-"
        agent = identities.display(names, e.get("agent"))
        action = e.get("action") or "-"
        payload = e.get("payload")
        payload_s = _json.dumps(payload, separators=(",", ":")) if payload else "-"
        if len(payload_s) > 60:
            payload_s = payload_s[:57] + "..."
        print(f"{ts:<20} {task:<10} {agent:<22} {action:<22} {payload_s}")



# ── Token-usage presentation helpers (THR-015 Track B, spec §2/§3/§6/§7) ──
#
# Phase-1 leg B is a pure presentation surface over the existing rollup route.
# The cutover that separates frozen pre-fix history from the model-population
# fix (Track A, PR #83 / merge 3292962) is a SINGLE module-level constant — it
# never appears in SQL, only re-labels NULL-model rows at render time (O2).
# Founder gave no exact daemon-deploy timestamp; the merge instant is the
# documented safe lower bound (any earlier row definitely ran old code) and is
# trivially changeable here.
MODEL_FIX_CUTOVER_TS = "2026-06-12T15:38:50Z"


def _churn(row: dict) -> int:
    """A rollup row's churn = ``churn_tokens`` (input + normalized output).

    The churn invariant lives in one place: ``cache_read``/``cache_creation``
    never participate in ranking, thresholds, or sort. Prefers the explicit
    ``churn_tokens`` computed column; falls back to ``total_tokens`` for
    backward compat with older daemon responses. Raw-field fallback preserves
    the old sum when neither computed total is supplied by an older daemon.
    """
    churn = row.get("churn_tokens")
    if churn is not None:
        return churn
    total = row.get("total_tokens")
    if total is not None:
        return total
    return (
        (row.get("input_tokens") or 0)
        + (row.get("output_tokens") or 0)
        + (row.get("reasoning_tokens") or 0)
    )


def over_threshold(row: dict, n: int) -> bool:
    """Return True iff a rollup row's churn strictly exceeds ``n``.

    The single passive predicate behind ``--over-threshold`` (spec §3.3) and
    the future would-alert seam (§7). The comparison lives here and nowhere
    else so the read-only query and any later alerter cannot drift apart.
    """
    return _churn(row) > n


def _parse_cutover_ts(value: str):
    """Parse an ISO-8601 timestamp to an aware datetime for cutover compares.

    DB rows stamp ``created_at`` as ``...+00:00``; ``MODEL_FIX_CUTOVER_TS`` uses
    ``Z``. A lexicographic string compare would mislabel rows at the boundary
    ('+' < 'Z'), so both sides are parsed to datetimes. Mirrors the canonical
    idiom in ``cli/_shared.py:_fmt_ts``.
    """
    from datetime import datetime, timezone
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def classify_model(row: dict) -> str:
    """Render the Model label for a by-agent/by-thread rollup row.

    Consumes Leg A's 7 cutover-INDEPENDENT classification primitives and
    applies the spec-§2/§6 precedence. Pure presentation — token totals stay
    authoritative regardless of the label.
    """
    model_distinct = row.get("model_distinct") or 0
    non_null = row.get("non_null_sessions") or 0
    null_codex = row.get("null_codex_sessions") or 0
    null_claude = row.get("null_claude_sessions") or 0
    null_present = (null_codex + null_claude) > 0

    if non_null > 0:
        # one or more observed (non-NULL) models on this rollup
        if model_distinct > 1 or null_present:
            return "(mixed)"
        return row.get("model_any") or "(mixed)"

    # every session on this rollup has a NULL model
    if null_codex > 0 and null_claude > 0:
        return "(mixed)"            # all-NULL spanning codex + claude
    if null_codex > 0:
        return "(cli-unreported)"   # codex emits no model field, ever (O1)
    if null_claude > 0:
        # claude NULLs split on the cutover: frozen pre-fix history vs a
        # post-fix anomaly worth investigating (parser-drift canary, §2/§6)
        max_ts = row.get("null_claude_max_created_at")
        if (
            max_ts is not None
            and _parse_cutover_ts(max_ts) >= _parse_cutover_ts(MODEL_FIX_CUTOVER_TS)
        ):
            return "(unknown — ANOMALY)"
        return "(unknown — pre-fix)"
    return "(unknown)"              # no sessions at all (defensive)


def cmd_tokens(args: argparse.Namespace) -> None:
    """Show per-session token usage rows or rollup aggregates via the daemon.

    Default view is the most recent N (20 by default) ``session_token_usage``
    rows, descending by ``created_at``. ``--by-*`` switches to a rollup keyed
    by that scope (``--by-purpose`` decomposes by ``invocation_purpose``).
    ``--top N`` ranks a rollup by churn DESC and slices to N; ``--over-threshold
    N`` keeps only groups whose churn strictly exceeds N (applied before
    ``--top``). The by-agent/by-thread rollups gain a ``Model`` column
    classified from Leg A's primitives (``--by-purpose``/``--by-task`` have
    none). ``--json`` emits raw JSON for any view.

    Two complementary metrics are displayed:

    * **Churn** (``churn_tokens``) = input + normalized output — the cache-
      excluded "fresh work" cost. This is what rankings, thresholds, and the
      ``--top`` / ``--over-threshold`` flags use. Cache reads are a cache-
      effectiveness signal, not fresh consumption.
    * **AllTokens** (``context_tokens``) = churn + cache_read + cache_creation —
      the cache-inclusive total of all recorded token fields, useful for
      cross-executor comparisons where Claude separates cache from input while
      Codex includes it."""
    import json as _json

    identities.validate_address(args.agent)
    try:
        client = OpcClient.from_env()
    except (DaemonNotRunning, DaemonStateInconsistent) as exc:
        print(f"Error: {exc}")
        sys.exit(1)

    slug = resolve_org_slug(
        args_org=args.org, available=_shared._fetch_available_orgs(client),
    )
    filter_agent = identities.filter_target(client, slug, args.agent)

    filters = dict(
        task_id=args.task_id,
        agent=filter_agent,
        since=args.since,
        scope_type=args.scope_type,
        scope_id=args.scope_id,
        thread_id=args.thread_id,
        purpose=args.purpose,
    )

    any_rollup = (
        args.by_agent or args.by_task or args.by_thread
        or args.by_purpose
    )
    # --top / --over-threshold rank or filter rollup GROUPS; they are
    # meaningless on the per-row listing (spec §3.1/§3.3).
    if args.top is not None and not any_rollup:
        print("Error: --top requires a --by-* rollup flag")
        sys.exit(2)
    if args.over_threshold is not None and not any_rollup:
        print("Error: --over-threshold requires a --by-* rollup flag")
        sys.exit(2)

    if any_rollup:
        if args.by_agent:
            group_by, header_label, key, label_width = "agent", "Agent", "agent", 22
        elif args.by_task:
            group_by, header_label, key, label_width = "task", "Task", "task_id", 14
        elif args.by_thread:
            group_by, header_label, key, label_width = "thread", "Thread", "thread_id", 14
        else:
            group_by, header_label, key, label_width = "purpose", "Purpose", "purpose", 20
        # Model classification only exists on the by-agent/by-thread
        # rollups (Leg A emits the primitives there only); purpose/task have
        # no Model column (spec §3.2).
        show_model = group_by in ("agent", "thread")

        rollup = client.aggregate_tokens(
            slug=slug, group_by=group_by,
            **filters,
        )
        # Passive threshold predicate FIRST (§3.3), then churn rank-cut (§3.1).
        if args.over_threshold is not None:
            rollup = [r for r in rollup if over_threshold(r, args.over_threshold)]
        if args.top is not None:
            # churn DESC; ties: sessions DESC then group-key ASC for stability.
            rollup = sorted(
                rollup,
                key=lambda r: (-_churn(r), -(r.get("sessions") or 0), r.get(key) or ""),
            )[: args.top]

        if args.json:
            print(_json.dumps(rollup, indent=2))
            return
        if not rollup:
            if args.over_threshold is not None:
                print(f"No {group_by} over {args.over_threshold:,} tokens in window.")
            else:
                print("No token usage rows match the filters.")
            return
        if show_model:
            model_width = 22
            print(
                f"{header_label:<{label_width}} {'Model':<{model_width}} {'Sessions':>8} "
                f"{'Input':>12} {'Output':>12} {'CacheR':>12} {'Churn':>14} {'AllTokens':>14}"
            )
            print("-" * (label_width + 1 + model_width + 1 + 8 + 1 + 12 + 1 + 12 + 1 + 12 + 1 + 14 + 1 + 14))
        else:
            print(
                f"{header_label:<{label_width}} {'Sessions':>8} "
                f"{'Input':>12} {'Output':>12} {'CacheR':>12} {'Churn':>14} {'AllTokens':>14}"
            )
            print("-" * (label_width + 1 + 8 + 1 + 12 + 1 + 12 + 1 + 12 + 1 + 14 + 1 + 14))
        names = identities.labels(client, slug) if group_by == "agent" else {}
        for r in rollup:
            inp = r.get("input_tokens") or 0
            out = r.get("output_tokens") or 0
            cr = r.get("cache_read_tokens") or 0
            churn = _churn(r)
            ctx = r.get("context_tokens")
            if ctx is None:
                ccr = r.get("cache_creation_tokens") or 0
                ctx = churn + cr + ccr
            label = identities.display(names, r.get(key)) if group_by == "agent" else r.get(key) or "-"
            if show_model:
                print(
                    f"{label:<{label_width}} {classify_model(r):<{model_width}} "
                    f"{r['sessions']:>8} "
                    f"{inp:>12,} {out:>12,} {cr:>12,} {churn:>14,} {ctx:>14,}"
                )
            else:
                print(
                    f"{label:<{label_width}} {r['sessions']:>8} "
                    f"{inp:>12,} {out:>12,} {cr:>12,} {churn:>14,} {ctx:>14,}"
                )
        return

    rows = client.list_tokens(
        slug=slug,
        since=args.since, limit=args.limit if args.limit is not None else 20,
        task_id=args.task_id, agent=filter_agent, scope_type=args.scope_type,
        scope_id=args.scope_id, thread_id=args.thread_id,
        purpose=args.purpose,
    )
    if args.json:
        print(_json.dumps(rows, indent=2))
        return
    if not rows:
        print("No token usage rows match the filters.")
        return
    print(
        f"{'Created':<20} {'Task':<10} {'Agent':<22} {'Exec':<10} "
        f"{'Input':>12} {'Output':>12} {'CacheR':>12} {'Churn':>14} {'AllTokens':>14}"
    )
    print("-" * (20 + 1 + 10 + 1 + 22 + 1 + 10 + 1 + 12 + 1 + 12 + 1 + 12 + 1 + 14 + 1 + 14))
    names = identities.labels(client, slug)
    for r in rows:
        ts = _fmt_ts(r.get("created_at"))
        inp = r.get("input_tokens") or 0
        out = r.get("output_tokens") or 0
        rea = r.get("reasoning_tokens") or 0
        cr = r.get("cache_read_tokens") or 0
        ccr = r.get("cache_creation_tokens") or 0
        churn = _churn(r)
        ctx = r.get("context_tokens")
        if ctx is None:
            ctx = inp + out + rea + cr + ccr
        print(
            f"{ts:<20} {(r.get('task_id') or '-'):<10} "
            f"{identities.display(names, r.get('agent')):<22} {(r.get('executor') or '-'):<10} "
            f"{inp:>12,} {out:>12,} {cr:>12,} {churn:>14,} {ctx:>14,}"
        )



def _completion_payload_from_file(path: str) -> tuple[str, dict]:
    """Load a completion payload from a JSON file.

    Agents use this path because multi-line bash commands (backslash
    continuations) count as separate subcommands under Claude Code's
    permission model, which breaks the narrow ``Bash(happyranch:*)`` allow rule.
    Writing a JSON file and invoking `happyranch report-completion --from-file
    <path>` keeps the tool call a single line.

    Returns ``(task_id, body)`` shaped for the daemon's completion endpoint.

    THR-229 checkpoint C2: when the payload carries a v2
    ``manager_self_evaluation`` the affected transport is decoded with the
    repository's strict decoder *before* the ordinary lossy parse is trusted,
    so duplicate JSON members, UTF-16/32, a BOM, non-finite numbers and
    invalid JSON are rejected at the wire boundary with no durable write and
    no raw-content echo.  Omission versus an explicit ``null`` is preserved
    (membership check, never truthiness).
    """
    import json as _json

    from runtime.models import decode_authority_policy_v2_json

    _shared.require_absolute_payload_path(path, kind="completion")
    with open(path, "rb") as f:
        raw = f.read()
    strict: dict | None = None
    try:
        strict = decode_authority_policy_v2_json(raw)
    except ValueError:
        strict = None
    data = _json.loads(raw)
    # Classify the transport from the lossless-enough ordinary parse and
    # require the strict decode whenever the payload declares v2 evidence; a
    # strict failure (duplicate member, BOM, non-finite number, invalid
    # UTF-8) then refuses with a bounded message that never echoes content.
    _mse = data.get("manager_self_evaluation") if isinstance(data, dict) else None
    if isinstance(_mse, dict) and _mse.get("contract_id") == "authority_policy_v2":
        if strict is None:
            raise ValueError(
                "v2 manager_self_evaluation transport must be strict UTF-8 JSON "
                "with no duplicate members, BOM, or non-finite numbers"
            )
        data = strict
    required = ["task_id", "session_id", "agent", "status", "summary"]
    missing = [k for k in required if not data.get(k)]
    if missing:
        raise ValueError(f"completion file missing keys: {missing}")
    body = {
        "session_id": data["session_id"],
        "agent": data["agent"],
        "status": data["status"],
        "confidence": data.get("confidence", 80),
        "output_summary": data["summary"],
        "risks_flagged": data.get("risks") or [],
        "dependencies": data.get("dependencies") or [],
        "suggested_reviewer_focus": data.get("reviewer_focus") or [],
    }
    if data.get("output_dir"):
        body["output_dir"] = data["output_dir"]
    # Worker-reported verdict for inline delegation chains. Free string;
    # omit when the task is not part of a chain or the worker has no verdict.
    if data.get("verdict") is not None:
        body["verdict"] = data["verdict"]
    # Task owners include eligible worker roots. The server validates
    # authored escalations and composes their causal reason.
    if data.get("decision") is not None:
        body["decision"] = data["decision"]
    # Preserve the caller's exact supplied evaluation value for daemon-side
    # validation. Explicit null/false/empty/invalid values are not omission.
    if "manager_self_evaluation" in data:
        body["manager_self_evaluation"] = data["manager_self_evaluation"]
    # Agents self-blocking on jobs pass `waiting_on_job_ids` so the daemon's
    # block-on-jobs branch (run_step's self-blocked handler) transitions the
    # task to BLOCKED+BLOCKED_ON_JOB instead of the legacy self-escalate path.
    # Forward when explicitly present (membership check, NOT truthiness) so
    # the daemon sees an explicit `[]` and can reject it with the documented
    # 400 empty_waiting_on_job_ids — otherwise a malformed payload silently
    # bypasses the block-on-jobs contract.
    if "waiting_on_job_ids" in data:
        body["waiting_on_job_ids"] = data["waiting_on_job_ids"]
    # Push-PR local CI evidence. Forward the top-level object verbatim
    # so the server can validate it before persistence.
    if data.get("local_ci") is not None:
        body["local_ci"] = data["local_ci"]
    return data["task_id"], body



def cmd_report_completion(args: argparse.Namespace) -> None:
    """Agent callback: report task completion to the daemon."""
    if not args.org:
        print("error: --org <slug> is required for agent callbacks", file=sys.stderr)
        sys.exit(1)
    try:
        client = OpcClient.from_env()
    except (DaemonNotRunning, DaemonStateInconsistent) as exc:
        print(f"Error: {exc}")
        sys.exit(1)

    import json as _json
    if args.from_file:
        try:
            task_id, body = _completion_payload_from_file(args.from_file)
        except (OSError, _json.JSONDecodeError, ValueError) as exc:
            print(f"Error reading completion file {args.from_file}: {exc}")
            sys.exit(1)
    else:
        missing = [
            flag for flag, val in [
                ("--task-id", args.task_id), ("--session-id", args.session_id),
                ("--agent", args.agent), ("--status", args.status),
                ("--summary", args.summary),
            ] if not val
        ]
        if missing:
            print(
                f"Error: missing required args: {', '.join(missing)} "
                f"(or pass --from-file <path>)"
            )
            sys.exit(1)
        task_id = args.task_id
        body = {
            "session_id": args.session_id,
            "agent": args.agent,
            "status": args.status,
            "confidence": args.confidence,
            "output_summary": args.summary,
            "risks_flagged": args.risks or [],
            "dependencies": args.dependencies or [],
            "suggested_reviewer_focus": args.reviewer_focus or [],
        }
        if args.output_dir:
            body["output_dir"] = args.output_dir
    r = client.post(f"/api/v1/orgs/{args.org}/tasks/{task_id}/completion", json=body)
    if not _ok(r):
        return
    if (body.get('decision') or {}).get('action') == 'workflow_start':
        receipt = r.json()
        if receipt.get('workflow_runs'):
            print(json.dumps(receipt, ensure_ascii=False))



def cmd_progress(args: argparse.Namespace) -> None:
    """Agent callback: emit a mid-task progress note.

    Single-arg flow only — message text is short enough that a JSON file
    isn't needed. The Bash(happyranch:*) baseline allow rule matches the whole
    invocation as one line.
    """
    if not args.org:
        print("error: --org <slug> is required for agent callbacks", file=sys.stderr)
        sys.exit(1)
    try:
        client = OpcClient.from_env()
    except (DaemonNotRunning, DaemonStateInconsistent) as exc:
        print(f"Error: {exc}")
        sys.exit(1)
    r = client.post(
        f"/api/v1/orgs/{args.org}/tasks/{args.task_id}/progress",
        json={
            "session_id": args.session_id,
            "agent": args.agent,
            "message": args.message,
        },
    )
    if not _ok(r):
        return




def cmd_recall(args: argparse.Namespace) -> None:
    """Fetch a task's brief, canonical outcome, and optionally output files.

    Prints the daemon's JSON response as-is — agents consume it through the
    start-task skill, humans pipe it to ``jq``. A 404 is treated as an error
    and the process exits 1 so agent scripts can detect missing tasks.
    """
    import json as _json

    try:
        client = OpcClient.from_env()
    except (DaemonNotRunning, DaemonStateInconsistent) as exc:
        print(f"Error: {exc}")
        sys.exit(1)
    slug = resolve_org_slug(
        args_org=args.org, available=_shared._fetch_available_orgs(client),
    )
    params: dict[str, str] = {}
    if args.tree:
        params["tree"] = "true"
    if args.fetch_output:
        params["include_output"] = "true"
    r = client.get(f"/api/v1/orgs/{slug}/tasks/{args.task_id}/recall", params=params)
    if r.status_code == 404:
        print(f"Task {args.task_id} not found.")
        sys.exit(1)
    if not _ok(r):
        return
    print(_json.dumps(r.json(), indent=2))



def cmd_resolve_escalation(args: argparse.Namespace) -> None:
    client = OpcClient.from_env()
    slug = resolve_org_slug(
        args_org=args.org, available=_shared._fetch_available_orgs(client),
    )
    # THR-080: supersede requires a brief for the successor task.
    # Read from --brief-file (preferred, single-line callback pattern) or
    # --brief (inline).
    brief = ""
    if args.decision == "supersede":
        if args.brief_file:
            try:
                # File-system reads are in-bounds for the CLI; the
                # callback payload is single-line per MEM-124.
                brief = open(args.brief_file).read().strip()
            except OSError as exc:
                print(f"Error: cannot read brief file '{args.brief_file}': {exc}")
                sys.exit(1)
        elif args.brief:
            brief = args.brief.strip()
        if not brief:
            print(
                "Error: --decision supersede requires a successor brief. "
                "Pass --brief-file <path> (preferred) or --brief '<text>'."
            )
            sys.exit(1)
    payload = {"decision": args.decision, "rationale": args.rationale, "brief": brief}
    if args.as_agent:
        payload["actor"] = args.as_agent
    r = client.post(
        f"/api/v1/orgs/{slug}/tasks/{args.task_id}/resolve-escalation",
        json=payload,
    )
    if not _ok(r):
        return
    body = r.json()
    print(f"ok: {args.task_id} -> {body['new_status']}")



def cmd_cancel(args: argparse.Namespace) -> None:
    """Cancel a task and (by default) its delegated subtree.

    Defaults attribution to the founder; an agent can attribute the cancel to
    itself via ``--as-agent`` (advisory — see the daemon cancel route).
    """
    try:
        client = OpcClient.from_env()
    except (DaemonNotRunning, DaemonStateInconsistent) as exc:
        print(f"Error: {exc}")
        sys.exit(1)
    slug = resolve_org_slug(
        args_org=args.org, available=_shared._fetch_available_orgs(client),
    )
    payload = {"rationale": args.rationale or "", "cascade": not args.no_cascade}
    if args.as_agent:
        payload["actor"] = args.as_agent
    r = client.post(
        f"/api/v1/orgs/{slug}/tasks/{args.task_id}/cancel",
        json=payload,
    )
    if r.status_code == 404:
        print(f"Task {args.task_id} not found.")
        sys.exit(1)
    if r.status_code == 409:
        detail = {}
        try:
            detail = r.json().get("detail", {})
        except ValueError:
            pass
        if detail.get("code") == "task_already_terminal":
            print(
                f"Task {args.task_id} is already {detail.get('current_status')}; "
                "nothing to cancel."
            )
            sys.exit(1)
        # fall through to generic error handler
    if not _ok(r):
        return
    body = r.json()
    cancelled = body.get("cancelled") or []
    killed = body.get("killed") or []
    print(f"Cancelled {len(cancelled)} task(s): {', '.join(cancelled)}")
    if killed:
        for k in killed:
            if "pid" in k:
                print(f"  SIGTERM -> {k['task_id']} ({k['agent']}, pid={k['pid']})")
            else:
                print(f"  Cancellation delivered -> {k['task_id']} ({k['agent']})")
    else:
        print("  No live subprocesses attached.")



def cmd_revisit(args: argparse.Namespace) -> None:
    """Founder action: spawn a NEW root task that inherits a terminal
    predecessor's brief, with the team manager gated on an audit-log-backed
    context header. TTY-gated — no --yes bypass."""
    selection = task_selection_payload(args)
    if args.session_timeout_seconds is not None and args.session_timeout_seconds <= 0:
        raise SystemExit("--session-timeout-seconds must be a positive integer")
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        print("happyranch revisit requires an interactive terminal (no --yes bypass).")
        sys.exit(1)

    if args.note_file:
        try:
            note: str | None = Path(args.note_file).expanduser().read_text(encoding="utf-8")
        except OSError as exc:
            print(f"Error reading note file {args.note_file}: {exc}")
            sys.exit(1)
        if not note.strip():
            print("Error: note is empty")
            sys.exit(1)
    else:
        note = args.note

    print(f"About to revisit {args.task_id} (founder-initiated).")
    print("This creates a NEW root task that inherits the original brief.")
    print(
        f"The existing lineage rooted at {args.task_id} stays frozen "
        "(read-only history)."
    )
    print(
        "The team manager for the new root can inspect the old lineage via "
        "`happyranch details` / `happyranch audit` / `happyranch recall`."
    )
    reply = input("Continue? [y/N] ").strip().lower()
    if reply not in ("y", "yes"):
        print("Aborted.")
        sys.exit(1)

    try:
        client = OpcClient.from_env()
    except (DaemonNotRunning, DaemonStateInconsistent) as exc:
        print(f"Error: {exc}")
        sys.exit(1)

    slug = resolve_org_slug(
        args_org=args.org, available=_shared._fetch_available_orgs(client),
    )
    payload: dict = {"founder_note": note, **selection}
    if args.session_timeout_seconds is not None:
        payload["session_timeout_seconds"] = args.session_timeout_seconds
    r = client.post(
        f"/api/v1/orgs/{slug}/tasks/{args.task_id}/revisit",
        json=payload,
    )
    if r.status_code == 404:
        print(f"Task {args.task_id} not found.")
        sys.exit(1)
    if r.status_code == 409:
        detail = {}
        try:
            detail = r.json().get("detail", {})
        except ValueError:
            pass
        if detail.get("code") == "cannot_revisit":
            print(
                f"Cannot revisit {args.task_id}: "
                f"predecessor {detail.get('predecessor_root_task_id')} "
                f"is {detail.get('predecessor_status')}."
            )
            sys.exit(1)
    if not _ok(r):
        return
    body = r.json()
    new_id = body["new_root_task_id"]
    print(
        f"Created {new_id} (predecessor: {body['predecessor_root_task_id']}, "
        f"flagged: {body['flagged_task_id']})."
    )
    print(f"Submitted {new_id}. Attach with: happyranch tail {new_id}")



def register(sub) -> None:
    for action in ("preparation-recovery", "reconcile-preparation"):
        command = sub.add_parser(action, help="Original-owner repository preparation evidence; no retry allocation")
        command.add_argument("task_id")
        command.add_argument("--org", default=None)
        command.add_argument("--json", action="store_true", help="Responses are always JSON")
        if action == "reconcile-preparation":
            command.add_argument("--from-file", required=True)
        else:
            command.add_argument("--operation-key", default=None, help="Read back SAME original operation after transport ambiguity")
        command.set_defaults(func=cmd_preparation_recovery, action=action)

    reconcile = sub.add_parser("reconcile-failed-continuation", help="Closed v1 THR299/TASK10725 or v2 THR291/TASK13286 receipt; preserve body/key on uncertainty; no task allocation")
    reconcile.add_argument("task_id")
    reconcile.add_argument("--org", default=None)
    reconcile.add_argument("--from-file", required=True)
    reconcile.set_defaults(func=cmd_reconcile_failed_continuation)

    verify = sub.add_parser("verify-retry-link", help="Nonmutating advisory retry, preflight, or historical receipt")
    verify.add_argument("task_id")
    verify.add_argument("--org", default=None)
    verify.add_argument("--mode", choices=("retry", "preflight", "receipt"), required=True)
    verify.add_argument("--json", action="store_true", help="Responses are always JSON")
    for name in ("target-agent", "failed-child-id", "operation-key", "existing-successor-id",
                 "current-descendant-id", "thread-id", "operator-task-id", "version", "session-id"):
        verify.add_argument("--" + name, default=None,
                            help="Closed lexical 1 (THR299) or 2 (THR291); preflight only" if name == "version" else None)
    verify.set_defaults(func=cmd_verify_retry_link)
    for action in ("pause", "resume"):
        parser = sub.add_parser(action, help=f"{action.title()} a root task's future admissions")
        parser.add_argument("task_id")
        parser.add_argument("--org", default=None)
        parser.add_argument("--expected-generation", type=int, default=None)
        parser.add_argument("--json", action="store_true")
        parser.set_defaults(func=cmd_pause_control, pause_action=action)
    p_run = sub.add_parser("run", help="Run a task")
    p_run.add_argument("--org", default=None, help="Org slug (or set HAPPYRANCH_ORG_SLUG; auto-inferred when only one org)")
    p_run.add_argument(
        "--team", default=None,
        help="Team to route the task to (default: org task_default_team; legacy engineering)",
    )
    p_run.add_argument(
        "--owner", default=None,
        help="Assign a current name/permanent ID of an active executable agent; required for a human-managed team",
    )
    p_run_brief = p_run.add_mutually_exclusive_group(required=True)
    p_run_brief.add_argument("--brief", help="Task description (inline string)")
    p_run_brief.add_argument(
        "--brief-file",
        help="Path to a file whose contents become the task brief",
    )
    p_run.add_argument(
        "--attach",
        action="append",
        default=None,
        metavar="STORAGE_KEY[:DISPLAY_NAME]",
        help=(
            "Reference a pre-uploaded task attachment by storage_key, "
            "optionally overriding the display name with :NAME. "
            "May be repeated."
        ),
        dest="attachments",
    )
    p_run.add_argument("--attr", action="append", default=None, metavar="KEY=VALUE",
                       help="This task's own initial attribute; repeat for multiple keys")
    p_run.add_argument("--session-id", default=None, help="Current agent proof for attribute discovery")
    task_selection_arguments(p_run)
    p_run.set_defaults(func=cmd_run)

    p_details = sub.add_parser("details", help="Show task details")
    p_details.add_argument("--org", default=None, help="Org slug (or set HAPPYRANCH_ORG_SLUG; auto-inferred when only one org)")
    p_details.add_argument("task_id", help="Task ID (e.g. TASK-001)")
    p_details.add_argument(
        "--full",
        action="store_true",
        help="Show full per-step output summaries (no 80-char truncation)",
    )
    p_details.add_argument("--json", action="store_true", help="Emit the complete details response")
    p_details.set_defaults(func=cmd_details)

    p_tail = sub.add_parser("tail", help="Stream events for an existing task")
    p_tail.add_argument("--org", default=None, help="Org slug (or set HAPPYRANCH_ORG_SLUG; auto-inferred when only one org)")
    p_tail.add_argument("task_id", help="Task ID")
    p_tail.set_defaults(func=cmd_tail)

    cleanup = sub.add_parser("cleanup", help="Read workspace cleanup evidence")
    idle = cleanup.add_subparsers(required=True).add_parser("owner-idle", help="Check current task owner activity")
    idle.add_argument("--org", required=True)
    idle.add_argument("--agent", required=True, help="Current task owner name/permanent ID")
    idle.add_argument("--task-id", required=True)
    idle.add_argument("--session-id", required=True)
    idle.add_argument("--json", action="store_true")
    idle.set_defaults(func=cmd_cleanup_owner_idle)

    p_deadline = sub.add_parser("session-deadline", help="Read current ordinary session launch deadline")
    p_deadline.add_argument("task_id", help="Current task ID")
    p_deadline.add_argument("--org", required=True, help="Org slug")
    p_deadline.add_argument("--agent", required=True, help="Current task owner name/permanent ID")
    p_deadline.add_argument("--session-id", required=True, help="Current runtime session ID")
    p_deadline.add_argument("--json", action="store_true", help="Include native attempt and audit identity")
    p_deadline.set_defaults(func=cmd_session_deadline)

    p_tasks = sub.add_parser("tasks", help="List recent tasks")
    p_tasks.add_argument("--org", default=None, help="Org slug (or set HAPPYRANCH_ORG_SLUG; auto-inferred when only one org)")
    p_tasks.add_argument("--limit", type=int, default=20, help="Max tasks to show")
    p_tasks.add_argument("--agent", default=None, help="Filter by current name/permanent ID; historical IDs remain queryable")
    p_tasks.add_argument(
        "--all-pages", action="store_true",
        help="Follow task keyset pages to exhaustion; --limit is the page size",
    )
    p_tasks.add_argument("--cleanup-census", action="store_true", help="Compact cleanup fields; requires --agent --all-pages --json")
    p_tasks.add_argument("--json", action="store_true", help="Emit raw JSON")
    p_tasks.add_argument("--roots", action="store_true", help="List roots only; opt in to attribute filters/export")
    p_tasks.add_argument("--before", default=None, help="Roots cursor: last task ID of the preceding page")
    for option in ("min", "max", "set", "not-set"):
        p_tasks.add_argument("--attr-" + option, action="append", default=[],
                            metavar="KEY=NUMBER" if option in ("min", "max") else "KEY",
                            help="Repeatable roots attribute predicate; all predicates AND together")
    p_tasks.add_argument("--export", choices=("json", "csv"), help="Export one roots page; default20/max1000 rows")
    p_tasks.add_argument("--output", default=None, metavar="PATH", help="Write exact export bytes after success (otherwise stdout)")
    p_tasks.add_argument(
        "--status", default=None,
        help="Filter by task status (e.g. in_progress, escalated, completed, "
             "failed, pending, cancelled, superseded)",
    )
    p_tasks.add_argument(
        "--block-kind", dest="block_kind", default=None,
        help="Filter by block kind (delegated, blocked_on_job); "
             "most useful with --status in_progress",
    )
    p_tasks.add_argument("--pause-overview", action="store_true", help="Read the org-scoped task pause overview; requires --org")
    p_tasks.set_defaults(func=cmd_tasks)

    p_audit = sub.add_parser("audit", help="Show filtered audit-log entries")
    p_audit.add_argument("--org", default=None, help="Org slug (or set HAPPYRANCH_ORG_SLUG; auto-inferred when only one org)")
    p_audit.add_argument("task_id", nargs="?", default=None,
                         help="Optional task id to filter by (e.g. TASK-007)")
    p_audit.add_argument("--agent", default=None, help="Filter by current name/permanent ID")
    p_audit.add_argument("--action", default=None,
                         help="Filter by action (session_start, session_end, completion_report, ...)")
    p_audit.add_argument("--since", default=None,
                         help="ISO-8601 timestamp; only entries at or after this time")
    p_audit.add_argument("--limit", type=int, default=None,
                         help="Cap to the most recent N entries")
    p_audit.add_argument(
        "--all-pages", action="store_true",
        help=("Follow the audit keyset cursor to exhaustion; --limit becomes "
              "the bounded page size (default 1000)"),
    )
    p_audit.add_argument("--json", action="store_true",
                         help="Emit raw JSON instead of the human-readable table")
    p_audit.set_defaults(func=cmd_audit)

    p_tokens = sub.add_parser(
        "tokens",
        help="Show scoped per-session token usage and rollups",
    )
    p_tokens.add_argument("--org", default=None,
                          help="Org slug (or set HAPPYRANCH_ORG_SLUG; auto-inferred when only one org)")
    p_tokens.add_argument("--task-id", dest="task_id", default=None,
                          help="Filter by task id (e.g. TASK-007)")
    p_tokens.add_argument("--agent", default=None, help="Filter by current name/permanent ID")
    p_tokens.add_argument("--since", default=None,
                          help="ISO-8601 date or timestamp; only rows at or after this time")
    p_tokens.add_argument("--scope-type", dest="scope_type", default=None,
                          choices=["task", "thread"],
                          help="Filter by usage scope type")
    p_tokens.add_argument("--scope-id", dest="scope_id", default=None,
                          help="Filter by scope id, e.g. TASK-007 or THR-001")
    p_tokens.add_argument("--thread-id", dest="thread_id", default=None,
                          help="Filter by direct or task-attributed thread id")
    p_tokens.add_argument("--purpose", default=None,
                          help="Filter by thread invocation purpose")
    p_tokens.add_argument("--limit", type=int, default=None,
                          help="Cap to the most recent N rows (default: 20; ignored for rollups)")
    p_tokens.add_argument("--top", type=int, default=None,
                          help="Rank a --by-* rollup by churn (total) DESC and keep the top N")
    p_tokens.add_argument("--over-threshold", dest="over_threshold", type=int, default=None,
                          help="Keep only --by-* groups whose churn (total) strictly exceeds N")
    p_tokens.add_argument("--json", action="store_true",
                          help="Emit raw JSON instead of the human-readable table")
    p_tokens_group = p_tokens.add_mutually_exclusive_group()
    p_tokens_group.add_argument("--by-agent", dest="by_agent", action="store_true",
                                help="Rollup: one row per agent")
    p_tokens_group.add_argument("--by-task", dest="by_task", action="store_true",
                                help="Rollup: one row per task")
    p_tokens_group.add_argument("--by-thread", dest="by_thread", action="store_true",
                                help="Rollup: one row per thread")
    p_tokens_group.add_argument("--by-purpose", dest="by_purpose", action="store_true",
                                help="Rollup: one row per invocation purpose")
    p_tokens.set_defaults(func=cmd_tokens)

    p_recall = sub.add_parser(
        "recall",
        help="Recall a task: brief, outcome, optional output contents",
    )
    p_recall.add_argument("--org", default=None, help="Org slug (or set HAPPYRANCH_ORG_SLUG; auto-inferred when only one org)")
    p_recall.add_argument("task_id", help="Task ID (e.g. TASK-001)")
    p_recall.add_argument("--tree", action="store_true",
                          help="Include the full subtree of child tasks")
    p_recall.add_argument("--fetch-output", dest="fetch_output",
                          action="store_true",
                          help="Inline output file contents (capped at 200KB)")
    p_recall.set_defaults(func=cmd_recall)

    p_rep = sub.add_parser("report-completion", help="Agent callback: report task completion")
    p_rep.add_argument("--org", required=True, help="Org slug (required for agent callbacks)")
    p_rep.add_argument(
        "--from-file", dest="from_file", default=None,
        help="Path to a JSON file containing the completion payload. "
             "Preferred by agents — keeps the tool call a single line so "
             "Claude Code's Bash(happyranch:*) allow rule matches. Keys: task_id, "
             "session_id, agent, status, summary (required), plus optional "
             "confidence, risks, dependencies, reviewer_focus.",
    )
    p_rep.add_argument("--task-id", default=None)
    p_rep.add_argument("--session-id", default=None)
    p_rep.add_argument("--agent", default=None)
    p_rep.add_argument("--status", default=None, choices=["completed", "blocked"])
    p_rep.add_argument("--confidence", type=int, default=80)
    p_rep.add_argument("--summary", default=None)
    p_rep.add_argument("--risks", action="append", default=[])
    p_rep.add_argument("--dependencies", action="append", default=[])
    p_rep.add_argument("--reviewer-focus", action="append", default=[], dest="reviewer_focus")
    p_rep.add_argument("--output-dir", dest="output_dir", default=None,
                       help="Relative path to the output directory under the agent workspace")
    p_rep.set_defaults(func=cmd_report_completion)

    p_prog = sub.add_parser(
        "progress", help="Agent callback: emit a mid-task progress note"
    )
    p_prog.add_argument("--org", required=True, help="Org slug (required for agent callbacks)")
    p_prog.add_argument("--task-id", required=True)
    p_prog.add_argument("--session-id", required=True)
    p_prog.add_argument("--agent", required=True)
    p_prog.add_argument(
        "--message", required=True,
        help="Short, human-readable description of the current step "
             "(e.g. 'Phase 3 of 6: tests passing'). Quote it as one shell arg.",
    )
    p_prog.set_defaults(func=cmd_progress)

    p_resolve = sub.add_parser("resolve-escalation", help="Resolve an escalated task")
    p_resolve.add_argument("--org", default=None, help="Org slug (or set HAPPYRANCH_ORG_SLUG; auto-inferred when only one org)")
    p_resolve.add_argument("--task-id", required=True)
    p_resolve.add_argument("--decision", required=True, choices=["supersede", "continue"])
    p_resolve.add_argument("--rationale", default="")
    p_resolve.add_argument(
        "--brief-file", default=None,
        help="Path to file containing the successor brief (required for --decision supersede). "
             "Preferred over --brief for the single-line callback pattern.",
    )
    p_resolve.add_argument(
        "--brief", default=None,
        help="Inline successor brief text (required for --decision supersede). "
             "Prefer --brief-file for multi-line briefs.",
    )
    p_resolve.add_argument(
        "--as-agent", default=None, metavar="NAME",
        help="Attribute the resolution to this agent instead of the founder "
             "(advisory; recorded in the audit log and task note)",
    )
    p_resolve.set_defaults(func=cmd_resolve_escalation)

    p_cancel = sub.add_parser(
        "cancel",
        help="Cancel a task: SIGTERMs live subprocesses and cascades down the subtree",
    )
    p_cancel.add_argument("task_id", help="Task ID to cancel (e.g. TASK-052)")
    p_cancel.add_argument(
        "--org", default=None,
        help="Org slug (or set HAPPYRANCH_ORG_SLUG; auto-inferred when only one org)",
    )
    p_cancel.add_argument(
        "--rationale", default="",
        help="Optional note recorded on every cancelled row",
    )
    p_cancel.add_argument(
        "--no-cascade", action="store_true",
        help="Cancel only this task, not its descendants "
             "(dangerous: leaves any live children parentless)",
    )
    p_cancel.add_argument(
        "--as-agent", default=None, metavar="NAME",
        help="Attribute the cancellation to this agent instead of the founder "
             "(advisory; recorded in the audit log and task note)",
    )
    p_cancel.set_defaults(func=cmd_cancel)

    p_revisit = sub.add_parser(
        "revisit",
        help=(
            "Spawn a NEW root that inherits a terminal predecessor's brief "
            "(founder; TTY-gated)"
        ),
    )
    p_revisit.add_argument("--org", default=None, help="Org slug (or set HAPPYRANCH_ORG_SLUG; auto-inferred when only one org)")
    p_revisit.add_argument("task_id", help="Any task id in the lineage to revisit")
    p_revisit_note = p_revisit.add_mutually_exclusive_group()
    p_revisit_note.add_argument(
        "--note", default=None,
        help="Optional founder hint surfaced to the team manager in the first-step prompt header",
    )
    p_revisit_note.add_argument(
        "--note-file", default=None,
        help="Path to a file whose contents become the founder note (mutually exclusive with --note)",
    )
    p_revisit.add_argument(
        "--session-timeout-seconds", type=int, default=None, dest="session_timeout_seconds",
        help=(
            "Per-task subprocess timeout in seconds. Persisted on the new root and "
            "inherited by every delegated child. Omit to inherit from "
            "the predecessor (which itself falls through to org/Settings)."
        ),
    )
    task_selection_arguments(p_revisit, clear=True)
    p_revisit.set_defaults(func=cmd_revisit)

    # ── Task attachment commands (THR-109) ─────────────────────────────────

    p_attach_upload = sub.add_parser(
        "attach-upload",
        help="Upload a file to the task-attachment private store",
    )
    p_attach_upload.add_argument(
        "--org", default=None,
        help="Org slug (or set HAPPYRANCH_ORG_SLUG; auto-inferred when only one org)",
    )
    p_attach_upload.add_argument(
        "--file", required=True,
        help="Path to the file to upload",
    )
    p_attach_upload.add_argument(
        "--as-agent", default="founder",
        help="Attribute the upload to this agent name",
    )
    p_attach_upload.set_defaults(func=cmd_attach_upload)

    p_attach_show = sub.add_parser(
        "attach-show",
        help="List task attachments",
    )
    p_attach_show.add_argument(
        "--org", default=None,
        help="Org slug (or set HAPPYRANCH_ORG_SLUG; auto-inferred when only one org)",
    )
    p_attach_show.add_argument("task_id", help="Task ID (e.g. TASK-001)")
    p_attach_show.set_defaults(func=cmd_attach_show)

    p_attach_download = sub.add_parser(
        "attach-download",
        help="Download a task attachment's bytes",
    )
    p_attach_download.add_argument(
        "--org", default=None,
        help="Org slug (or set HAPPYRANCH_ORG_SLUG; auto-inferred when only one org)",
    )
    p_attach_download.add_argument("task_id", help="Task ID (e.g. TASK-001)")
    p_attach_download.add_argument(
        "storage_key",
        help="Storage key returned by attach-upload (e.g. mockup_png-abc123)",
    )
    p_attach_download.add_argument(
        "--output", "-o", default=None,
        help="Output file path (default: storage_key last path component)",
    )
    p_attach_download.set_defaults(func=cmd_attach_download)


# ── Task attachment commands (THR-109) ────────────────────────────────────────


def cmd_attach_upload(args: argparse.Namespace) -> None:
    import mimetypes

    try:
        client = OpcClient.from_env()
    except (DaemonNotRunning, DaemonStateInconsistent) as exc:
        print(f"Error: {exc}")
        sys.exit(1)

    slug = resolve_org_slug(
        args_org=args.org, available=_shared._fetch_available_orgs(client),
    )

    file_path = Path(args.file).expanduser()
    if not file_path.is_file():
        print(f"Error: {args.file} is not a regular file")
        sys.exit(1)

    content = file_path.read_bytes()
    content_type = mimetypes.guess_type(str(file_path))[0]
    filename = file_path.name

    files = {"file": (filename, content, content_type or "application/octet-stream")}
    r = client.request(
        "POST",
        f"/api/v1/orgs/{slug}/tasks/attachments",
        files=files,
        params={"agent": args.as_agent},
    )
    if not _ok(r):
        return
    body = r.json()
    print(f"Uploaded {filename}")
    print(f"  storage_key: {body['storage_key']}")
    print(f"  display_name: {body['display_name']}")
    print(f"  size_bytes: {body['size_bytes']}")
    print(f"  content_type: {body['content_type']}")


def cmd_attach_show(args: argparse.Namespace) -> None:
    try:
        client = OpcClient.from_env()
    except (DaemonNotRunning, DaemonStateInconsistent) as exc:
        print(f"Error: {exc}")
        sys.exit(1)

    slug = resolve_org_slug(
        args_org=args.org, available=_shared._fetch_available_orgs(client),
    )

    r = client.get(f"/api/v1/orgs/{slug}/tasks/{args.task_id}/attachments")
    if not _ok(r):
        return
    body = r.json()
    attachments = body.get("attachments", [])
    if not attachments:
        print("No attachments.")
        return
    for a in attachments:
        print(
            f"  [{a['storage_key']}] {a['display_name']} "
            f"({a.get('content_type', '?')}, {a.get('size_bytes', '?')} bytes)"
        )


def cmd_attach_download(args: argparse.Namespace) -> None:
    try:
        client = OpcClient.from_env()
    except (DaemonNotRunning, DaemonStateInconsistent) as exc:
        print(f"Error: {exc}")
        sys.exit(1)

    slug = resolve_org_slug(
        args_org=args.org, available=_shared._fetch_available_orgs(client),
    )

    r = client.get(
        f"/api/v1/orgs/{slug}/tasks/{args.task_id}/attachments/{args.storage_key}"
    )
    if not _ok(r):
        return
    output = Path(args.output) if args.output else Path(args.storage_key.split("/")[-1])
    output = output.expanduser()
    output.write_bytes(r.content)
    print(f"Downloaded to {output}")
