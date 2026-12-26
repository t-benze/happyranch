"""Schedules — CLI for schedule management and agent callbacks (THR-105).

Founder/operator: list, show, pause, cancel, renew, edit.
Agent callbacks: create (autonomous arming), spawn (fire dispatch).
Single-line invocations that POST to the daemon which enforces
self-target, capability gates, and validation server-side.

User-facing label: Schedules.  Internal primitive: Schedule / SCHEDULE-NNN.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import UTC, date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from cli import _shared
from cli import identities
from cli._shared import _ok, resolve_org_slug
from cli.client.client import OpcClient


def _client_and_org(args: argparse.Namespace) -> tuple[OpcClient, str]:
    client = OpcClient.from_env()
    slug = resolve_org_slug(
        args_org=args.org,
        available=_shared._fetch_available_orgs(client),
    )
    return client, slug


TODOS_BASE = "/schedules"

_WEEKDAYS = {
    "MO": "Monday", "TU": "Tuesday", "WE": "Wednesday", "TH": "Thursday",
    "FR": "Friday", "SA": "Saturday", "SU": "Sunday",
}


def _local(value, zone: str) -> datetime | None:
    try:
        instant = datetime.fromisoformat(value)
        return instant.astimezone(ZoneInfo(zone)) if instant.tzinfo and zone else None
    except (TypeError, ValueError, KeyError, OverflowError):
        return None


def _date(value: date) -> str:
    return f"{value:%b} {value.day}, {value.year}"


def _time(value: datetime) -> str:
    return f"{_date(value)} · {value:%H:%M} {value.tzinfo}"


def _repeat(rule: dict, kind: str, zone: str) -> str | None:
    if not isinstance(rule, dict) or rule.get("tz") != zone:
        return None
    clock = rule.get("time")
    if not isinstance(clock, str) or not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", clock):
        return None
    if kind == "weekly":
        day = str(rule.get("day")).lower()
        label = next((name for name in _WEEKDAYS.values() if name[:3].lower() == day), None)
        return f"Every {label} at {clock} {zone}" if label else None
    freq = str(rule.get("freq"))
    unit = {"DAILY": "day", "WEEKLY": "week", "MONTHLY": "month", "YEARLY": "year"}.get(freq)
    interval = rule.get("interval", 1)
    if not unit or not isinstance(interval, int) or interval < 1:
        return None
    cadence = f"Every {unit}" if interval == 1 else f"Every {interval} {unit}s"
    days = rule.get("byday")
    if freq == "MONTHLY" and rule.get("bymonthday"):
        day = rule["bymonthday"]
        if not isinstance(day, int) or not 1 <= day <= 31:
            return None
        suffix = {1: "st", 2: "nd", 3: "rd"}.get(day % 10, "th") if day not in (11, 12, 13) else "th"
        cadence += f" on the {day}{suffix}"
    elif freq in ("WEEKLY", "MONTHLY"):
        if not isinstance(days, list) or not days or any(str(d) not in _WEEKDAYS for d in days):
            return None
        labels = ", ".join(_WEEKDAYS[d] for d in days)
        if freq == "MONTHLY":
            if rule.get("ordinal") not in ("first", "second", "third", "fourth", "fifth", "last"):
                return None
            cadence += f" on the {rule['ordinal']} {labels}"
        else:
            cadence += f" on {labels}"
    elif freq == "YEARLY" and rule.get("anchor_date"):
        cadence += f" on {date.fromisoformat(rule['anchor_date']):%b %d}"
    cadence += f" at {clock} {zone}"
    count = rule.get("count")
    if count is not None:
        if not isinstance(count, int) or count < 1 or rule.get("until"):
            return None
        cadence += " · Stop after 1 task is created" if count == 1 else f" · Stop after {count} tasks are created"
    elif rule.get("until"):
        cadence += f" · Ends on {_date(date.fromisoformat(rule['until']))} (inclusive)"
    return cadence


def _print_schedule(s: dict, names: dict, *, detail: bool = False) -> None:
    zone = s.get("timezone")
    due = _local(s.get("fire_at"), zone)
    updated = _local(s.get("updated_at"), zone)
    review = _local(s.get("expires_at"), zone) if s.get("indefinite") == 0 else None
    once = s["kind"] == "one_shot"
    status = s["status"]
    ids = s.get("spawned_task_ids") or []
    count = s.get("fire_count")
    created = (once and status == "fired" and s.get("active") == 0 and count == 1
               and len(ids) == 1 and re.fullmatch(r"TASK-\d+", str(ids[0])))
    try:
        cadence = None if once else _repeat(s.get("recurrence"), s["kind"], zone)
    except (TypeError, ValueError):
        cadence = None
    now = datetime.now(UTC)
    previous = _local(s.get("last_fired_at"), zone)
    coherent = due and s.get("active") == 1 and (
        count == 0 and not ids and not s.get("last_fired_at") and not s.get("recurrence")
        if once else cadence and (not s.get("last_fired_at") or previous and previous < due)
    )
    upcoming = coherent and status == "armed" and due > now
    creating = (coherent and status == "firing" and updated and due <= updated <= now
                and (now - due).total_seconds() < 15)
    ended = not once and (status in ("expired", "fired") or
                           status == "failed" and s.get("error") == "recurrence_no_candidate")
    label = {"paused": "Paused", "cancelled": "Cancelled"}.get(status, "Needs attention")
    if upcoming:
        label = "Scheduled"
    elif creating:
        label = "Creating task…"
    elif created:
        label = "Task created"
    elif ended:
        label = "Schedule ended"
        if status == "expired" and s["kind"] == "recurring" and s.get("active") == 0 and review and cadence:
            label = "Stopped because it wasn’t renewed"

    print(f"# {s['schedule_id']} — {identities.display(names, s['agent_name'])} · {label}")
    print(f"  What the agent will do: {s['normalized_brief']}")
    if detail:
        print(f"  Original request: {s['source_instruction']}")
    print("  Once" if once else f"  Repeats · {cadence or 'Timing unavailable'}")
    if upcoming:
        print(f"  {'Scheduled for' if once else 'Next run'} {_time(due)}")
    elif once and due:
        print(f"  Set time · {_time(due)}")
    if not once and review and status in ("armed", "paused", "firing"):
        print(f"  Renew by {_time(review)}")
    if (status == "failed" and not ended or status == "timeout" or status == "firing" and not creating
            or once and status == "fired" and not created or status == "armed" and due and due <= now):
        print("  We couldn’t confirm the task started. Check task history.")
    elif s.get("error") and status != "failed":
        print("  Earlier schedule issue · We couldn’t confirm the task started. Check task history.")
    print(f"  Tasks created: {count} · Task history ({s['schedule_id']}): {', '.join(ids) or 'No linked tasks'}")
    if detail:
        for field, title in (("created_at", "Created"), ("updated_at", "Updated")):
            stamp = _local(s.get(field), zone)
            if stamp:
                print(f"  {title}: {_time(stamp)}")


# ── management commands ─────────────────────────────────────────────────

def cmd_schedules_list(args: argparse.Namespace) -> None:
    identities.validate_address(args.agent)
    client, slug = _client_and_org(args)
    filter_agent = identities.filter_target(client, slug, args.agent)
    params = {"limit": args.limit}
    if args.agent:
        params["agent"] = filter_agent
    if args.status:
        params["status"] = args.status
    r = client.get(f"/api/v1/orgs/{slug}{TODOS_BASE}", params=params)
    if not _ok(r):
        return
    schedules = r.json().get("schedules", [])
    if args.json:
        print(json.dumps(schedules, indent=2))
        return
    names = identities.labels(client, slug)
    if not schedules:
        print("(no schedules)")
        return
    for schedule in schedules:
        _print_schedule(schedule, names)


def cmd_schedules_show(args: argparse.Namespace) -> None:
    client, slug = _client_and_org(args)
    r = client.get(f"/api/v1/orgs/{slug}{TODOS_BASE}/{args.schedule_id}")
    if not _ok(r):
        return
    body = r.json()
    if args.json:
        print(json.dumps(body, indent=2))
        return
    names = identities.labels(client, slug)
    _print_schedule(body, names, detail=True)


def cmd_schedules_pause(args: argparse.Namespace) -> None:
    client, slug = _client_and_org(args)
    r = client.post(f"/api/v1/orgs/{slug}{TODOS_BASE}/{args.schedule_id}/pause")
    if not _ok(r):
        return
    body = r.json()
    print(f"ok: {body['schedule_id']} paused (status={body['status']})")


def cmd_schedules_cancel(args: argparse.Namespace) -> None:
    client, slug = _client_and_org(args)
    r = client.post(f"/api/v1/orgs/{slug}{TODOS_BASE}/{args.schedule_id}/cancel")
    if not _ok(r):
        return
    body = r.json()
    print(f"ok: {body['schedule_id']} cancelled (status={body['status']})")


def cmd_schedules_renew(args: argparse.Namespace) -> None:
    client, slug = _client_and_org(args)
    path = f"/api/v1/orgs/{slug}{TODOS_BASE}/{args.schedule_id}/renew"
    r = client.post(path, json={"indefinite": True}) if args.indefinite else client.post(path)
    if not _ok(r):
        return
    body = r.json()
    mode = "indefinite" if body["indefinite"] else "renewed"
    print(f"ok: {body['schedule_id']} {mode} (status={body['status']})")


def _edit_payload_from_file(path: str) -> dict:
    try:
        body = json.loads(Path(path).read_text())
    except (OSError, ValueError) as exc:
        print(f"Error reading {path}: {exc}", file=sys.stderr)
        sys.exit(1)
    if not isinstance(body, dict):
        print("error: edit payload must be a JSON object", file=sys.stderr)
        sys.exit(1)
    return body


def cmd_schedules_edit(args: argparse.Namespace) -> None:
    client, slug = _client_and_org(args)
    body = _edit_payload_from_file(args.from_file)
    r = client.patch(f"/api/v1/orgs/{slug}{TODOS_BASE}/{args.schedule_id}", json=body)
    if not _ok(r):
        return
    resp = r.json()
    print(f"ok: {resp['schedule_id']} edited (status={resp['status']})")


# ── agent spawn callback ────────────────────────────────────────────────

def _spawn_payload_from_file(path: str) -> dict:
    try:
        body = json.loads(Path(path).read_text())
    except (OSError, ValueError) as exc:
        print(f"Error reading {path}: {exc}", file=sys.stderr)
        sys.exit(1)
    if not isinstance(body, dict):
        print("error: schedules spawn payload must be a JSON object", file=sys.stderr)
        sys.exit(1)
    return body


def cmd_schedules_spawn(args: argparse.Namespace) -> None:
    if not args.org:
        print("error: --org <slug> is required for agent callbacks", file=sys.stderr)
        sys.exit(1)
    client = OpcClient.from_env()
    body = _spawn_payload_from_file(args.from_file)
    r = client.post(
        f"/api/v1/orgs/{args.org}/schedules/{args.schedule_id}/spawn",
        json=body,
    )
    if not _ok(r):
        return
    resp = r.json()
    spawned = resp.get("spawned_task_ids", [])
    print(
        f"ok: {resp['schedule_id']} status={resp['status']} "
        f"spawned={len(spawned)} {spawned}"
    )


# ── agent create callback ───────────────────────────────────────────────

def _create_payload_from_file(path: str) -> dict:
    try:
        body = json.loads(Path(path).read_text())
    except (OSError, ValueError) as exc:
        print(f"Error reading {path}: {exc}", file=sys.stderr)
        sys.exit(1)
    if not isinstance(body, dict):
        print("error: schedules create payload must be a JSON object", file=sys.stderr)
        sys.exit(1)
    return body


def cmd_schedules_create(args: argparse.Namespace) -> None:
    if not args.org:
        print("error: --org <slug> is required for agent callbacks", file=sys.stderr)
        sys.exit(1)
    client = OpcClient.from_env()
    body = _create_payload_from_file(args.from_file)
    r = client.post(
        f"/api/v1/orgs/{args.org}/schedules",
        json=body,
    )
    if not _ok(r):
        return
    resp = r.json()
    print(
        f"ok: {resp['schedule_id']} kind={resp['kind']} "
        f"status={resp['status']} agent={resp['agent_name']}"
    )


# ── register ────────────────────────────────────────────────────────────

def register(sub) -> None:
    # ── founder/operator management surface: todos ──────────────────
    p_todos = sub.add_parser("todos", help="Schedules — list/show/pause/cancel/renew/edit schedules")
    todos_sub = p_todos.add_subparsers(dest="todos_command", required=True)

    p_list = todos_sub.add_parser("list", help="List schedules")
    p_list.add_argument("--org", default=None)
    p_list.add_argument("--agent")
    p_list.add_argument("--status")
    p_list.add_argument("--limit", type=int, default=50)
    p_list.add_argument("--json", action="store_true")
    p_list.set_defaults(func=cmd_schedules_list)

    p_show = todos_sub.add_parser("show", help="Show a schedule")
    p_show.add_argument("--org", default=None)
    p_show.add_argument("schedule_id")
    p_show.add_argument("--json", action="store_true")
    p_show.set_defaults(func=cmd_schedules_show)

    p_pause = todos_sub.add_parser("pause", help="Pause a schedule. A paused schedule cannot be resumed.", description="Pause a schedule. A paused schedule cannot be resumed.")
    p_pause.add_argument("--org", default=None)
    p_pause.add_argument("schedule_id")
    p_pause.set_defaults(func=cmd_schedules_pause)

    p_cancel = todos_sub.add_parser("cancel", help="Cancel schedule. This stops future runs. Tasks already created will continue.", description="Cancel schedule. This stops future runs. Tasks already created will continue.")
    p_cancel.add_argument("--org", default=None)
    p_cancel.add_argument("schedule_id")
    p_cancel.set_defaults(func=cmd_schedules_cancel)

    p_renew = todos_sub.add_parser("renew", help="Renew a schedule review window")
    p_renew.add_argument("--org", default=None)
    p_renew.add_argument("schedule_id")
    p_renew.add_argument("--indefinite", action="store_true")
    p_renew.set_defaults(func=cmd_schedules_renew)

    p_edit = todos_sub.add_parser("edit", help="Edit timing for a schedule")
    p_edit.add_argument("--org", default=None)
    p_edit.add_argument("schedule_id")
    p_edit.add_argument("--from-file", required=True)
    p_edit.set_defaults(func=cmd_schedules_edit)

    # ── agent fire callback: schedules spawn ──────────────────────
    p_sched = sub.add_parser(
        "schedules",
        help="Agent callbacks to create schedules and start tasks",
    )
    sched_sub = p_sched.add_subparsers(dest="schedule_spawn_command", required=True)
    p_spawn = sched_sub.add_parser(
        "spawn", help="Create a root task for a scheduled run",
    )
    p_spawn.add_argument("--org", required=True)
    p_spawn.add_argument("--schedule-id", required=True)
    p_spawn.add_argument("--from-file", required=True)
    p_spawn.set_defaults(func=cmd_schedules_spawn)

    # ── agent create callback: schedules create ──────────────────
    p_create = sched_sub.add_parser(
        "create", help="Create a one-time or repeating schedule from JSON",
    )
    p_create.add_argument("--org", required=True)
    p_create.add_argument("--from-file", required=True)
    p_create.set_defaults(func=cmd_schedules_create)
