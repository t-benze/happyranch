"""Thread operations (compose, reply, decline, dispatch, forward, ...)."""
from __future__ import annotations

import argparse
import mimetypes
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import httpx

from cli import _shared
from cli import identities
from cli._shared import _fmt_ts, _ok, resolve_org_slug
from cli.client.client import OpcClient
from cli.client.thread_files import (
    LEGACY_BYTES, MAX_BYTES, ThreadFiles, TransferError, control_for, download, precheck, proof_headers, refusal,
)

_SAFE_ARTIFACT_CHARS = re.compile(r"[^A-Za-z0-9._-]+")


def _transfer_error(exc: Exception) -> None:
    print(f"error: {exc if isinstance(exc, TransferError) else 'file transfer failed; check original operation status'}", file=sys.stderr)
    raise SystemExit(exc.exit_code if isinstance(exc, TransferError) else 4)


def _prepare_private_files(client: OpcClient, slug: str, payload: dict, paths: list[Path],
                           agent: str, thread_id: str | None, shared: bool) -> bool:
    """True means files are Ready and a single JSON file_commit send is needed."""
    if not paths:
        return False
    transfer = ThreadFiles(client, slug, control_for(payload, agent=agent, thread_id=thread_id))
    try:
        precheck(paths, limit=LEGACY_BYTES if shared else MAX_BYTES)
        if shared:
            return False
        if len(paths) + len(payload.get("attachments") or []) > 5:
            raise TransferError("too_many_attachments: max_files=5", 2)
        if payload.get("file_commit") is not None:
            raise TransferError("--attach cannot be combined with a supplied file_commit", 2)
        if not transfer.enabled():
            try:
                precheck(paths, limit=LEGACY_BYTES)
            except TransferError as exc:
                raise TransferError(f"{exc}; large private files require an upgraded daemon with enabled, configured uploads", 2) from None
            return False
        destination = {"draft_id": str(uuid4())}
        if thread_id is not None:
            destination.update(kind="thread", thread_id=thread_id)
        else:
            destination.update(kind="compose", recipients=payload["recipients"])
        # Generated once for this invocation, before any upload/send effects.
        send_id = str(uuid4())
        for path in paths:
            transfer.upload(path, destination)
        payload["file_commit"] = dict(version=1, send_id=send_id, operation_ids=list(transfer.operations))
        return True
    except KeyboardInterrupt:
        confirmed = transfer.cancel_all()
        if not confirmed:
            transfer.recovery_receipt()
        raise SystemExit(130 if confirmed else 5) from None
    except Exception as exc:
        if not transfer.cancel_all():
            transfer.recovery_receipt()
            _transfer_error(TransferError("upload cleanup unconfirmed; Check status with the original operation IDs", 5))
        _transfer_error(exc)


def _post_thread_message(client: OpcClient, slug: str, path: str, payload: dict,
                         *, agent: str, thread_id: str | None = None) -> httpx.Response:
    if not payload.get("file_commit"):
        return client.post(path, json=payload)
    try:
        transfer = ThreadFiles(client, slug, control_for(payload, agent=agent, thread_id=thread_id))
        return transfer.post_message(path, payload)
    except (TransferError, httpx.HTTPError) as exc:
        _transfer_error(exc)


def _safe_artifact_basename(path: Path) -> str:
    cleaned = _SAFE_ARTIFACT_CHARS.sub("-", path.name).strip(".-")
    return cleaned or "attachment.bin"


def _artifact_name_for_attach(
    thread_id: str | None,
    path: Path,
    *,
    collision_index: int = 1,
) -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    prefix = thread_id or "thread-draft"
    suffix = f"{collision_index}-" if collision_index > 1 else ""
    return f"{prefix}-{stamp}-{suffix}{_safe_artifact_basename(path)}"


def _merge_uploaded_attachments(
    *,
    client: OpcClient,
    slug: str,
    payload: dict,
    attach_paths: list[Path] | None,
    agent: str,
    thread_id: str | None,
    use_shared_artifacts: bool = False,
    preflight_done: bool = False,
) -> dict:
    """Merge --attach files into the payload as attachment refs.

    By default, uses thread-scoped attachments when thread_id is available
    (TASK-1616). Set use_shared_artifacts=True for the explicit cross-task
    handoff escape hatch.
    """
    if attach_paths and identities.needs_text_delivery(payload.get("body_markdown") or ""):
        identities.fail("Not sent: compatible file delivery is unavailable for this action; input retained")
    if not preflight_done:
        identities.preflight_body(client, slug, payload.get("body_markdown"),
                                  thread_id=thread_id, agent=agent if agent != 'founder' else None)
    if _prepare_private_files(client, slug, payload, attach_paths or [], agent, thread_id, use_shared_artifacts):
        return payload
    refs = list(payload.get("attachments") or [])
    for path in attach_paths or []:
        if thread_id is not None and not use_shared_artifacts:
            # Thread-scoped upload (default for reply/send/post-as-agent).
            try:
                info = client.upload_thread_attachment(
                    slug=slug,
                    thread_id=thread_id,
                    local_path=path,
                    agent=agent,
                )
            except httpx.HTTPStatusError as exc:
                _transfer_error(TransferError(refusal(exc.response), 1))
            refs.append({
                "attachment_id": info["attachment_id"],
                "display_name": path.name,
                "content_type": mimetypes.guess_type(path.name)[0],
            })
        else:
            # Shared artifact upload (explicit escape hatch or compose).
            artifact_name = _artifact_name_for_attach(thread_id, path)
            info = client.put_artifact(
                slug=slug,
                local_path=path,
                name=artifact_name,
                agent=agent, thread_id=thread_id, purpose="thread attachment", retention="default",
            )
            refs.append({
                "generation": info["generation"],
                "artifact_name": info["name"],
                "display_name": path.name,
                "content_type": mimetypes.guess_type(path.name)[0],
            })
    if refs or attach_paths:
        payload["attachments"] = refs
    return payload


def cmd_threads_tui(args: argparse.Namespace) -> None:
    """Stub left in place for `happyranch threads` (no subcommand).

    The Textual TUI was removed in favor of the web UI. This handler now
    prints a one-liner pointing the founder at `happyranch web` and exits 0 so
    muscle memory typing `happyranch threads` doesn't error.
    """
    del args  # unused
    print("happyranch threads — the TUI was removed. Use `happyranch web` for the threads inbox.")
    print("CLI subcommands (compose, list, show, send, …) still work — see `happyranch threads --help`.")



def _submit_naming_file_message(client, slug, payload, paths, *, thread_id=None, task=False, shared=False):
    agent = payload["composer"] if task else "founder"
    transfer = ThreadFiles(client, slug, control_for(payload, agent=agent, thread_id=thread_id))
    try:
        precheck(paths, limit=LEGACY_BYTES if shared else MAX_BYTES)
        if len(paths) + len(payload.get("attachments") or []) > 5:
            raise TransferError("too_many_attachments: max_files=5", 2)
        if paths and payload.get("file_commit"):
            raise TransferError("--attach cannot be combined with a supplied file_commit", 2)
        native = bool(paths and not shared and transfer.enabled())
        if paths and not native:
            precheck(paths, limit=LEGACY_BYTES)
    except TransferError as exc:
        _transfer_error(exc)
    extras = ()
    if native:
        operation = "upload" if task else "ready"
        extras = ("compose-as-agent-ready",) if task else ("upload-private", "ready-status")
    elif payload.get("file_commit"):
        operation = "ready"
        extras = () if task else ("ready-status",)
    elif paths and thread_id is None:
        operation = "multipart"
    else:
        operation = "references"
        if paths:
            extras = ("upload-shared" if shared else "upload-private-reference",)
    path = identities.text_delivery_path(
        client, slug, payload.get("body_markdown") or "", recipients=payload.get("recipients"),
        thread_id=thread_id, task_compose=operation if task else None, agent=agent if task else None,
        file_operation=operation, extra_operations=extras,
    )
    base, generation_path = path.split("/naming-delivery/v1/", 1)
    receiver = f"{base}/naming-delivery/v1/{generation_path.split('/', 1)[0]}"
    if native:
        draft_id, send_id = str(uuid4()), str(uuid4())
        prepared = payload if task else {**payload, "draft_id": draft_id}
        params = {"mode": "private-ready", "draft_id": draft_id, "send_id": send_id} if task else None
        comparison, recipients = identities.naming_comparison(client, path, prepared, params=params)
        transfer.pin_naming_receiver(receiver, comparison, task=task)
        destination = (dict(kind="thread", draft_id=draft_id, thread_id=thread_id) if thread_id else
                       dict(kind="compose", draft_id=draft_id, recipients=recipients))
        try:
            for source in paths:
                transfer.upload(source, destination)
        except (TransferError, httpx.HTTPError, KeyboardInterrupt) as exc:
            transfer.recovery_receipt()
            _transfer_error(exc)
        payload["file_commit"] = dict(version=1, send_id=send_id, operation_ids=list(transfer.operations))
        if not task:
            sources = dict.fromkeys(transfer.operations, comparison)
            try:
                comparison, _ = identities.naming_comparison(
                    client, path, {**payload, "draft_id": draft_id, "sources": sources},
                )
            except (SystemExit, KeyboardInterrupt):
                # Finalize succeeded, but no send was attempted. Keep the
                # original generation and Ready operations for status/cancel.
                transfer.recovery_receipt(state="ready")
                raise
            transfer.pin_naming_receiver(receiver, comparison)
    elif operation == "multipart":
        from contextlib import ExitStack

        mode = "shared" if shared else "private"
        metadata = payload if task else {**payload, "multipart": mode}
        comparison, _ = identities.naming_comparison(
            client, path, metadata, params={"mode": f"{mode}-multipart"} if task else None,
        )
        headers = proof_headers(transfer.control) if task else None
        with ExitStack() as opened:
            files = [
                ("files", (source.name, opened.enter_context(source.open("rb")),
                           mimetypes.guess_type(source.name)[0] or "application/octet-stream"))
                for source in paths
            ]
            return identities.post_text_delivery(
                client, path, payload, comparison=comparison, files=files, headers=headers,
                params={"shared_uploads": "true"} if shared else None,
            )
    else:
        comparison, _ = identities.naming_comparison(client, path, payload)
        transfer.pin_naming_receiver(receiver, comparison, task=task)
        refs = list(payload.get("attachments") or [])
        for source in paths:
            content_type = mimetypes.guess_type(source.name)[0] or "application/octet-stream"
            upload_path = f"{receiver}/threads/shared-attachment" if shared else path.removesuffix("/send") + "/attachments"
            params = {"name": _artifact_name_for_attach(thread_id, source)} if shared else {}
            try:
                with source.open("rb") as opened:
                    response = client.post(upload_path, files={"file": (source.name, opened, content_type)},
                        params=params, headers={"X-HappyRanch-Naming-Comparison": comparison}, follow_redirects=False)
                response.raise_for_status()
                uploaded = response.json()
                reference = (dict(artifact_name=uploaded["name"], generation=uploaded["generation"])
                             if shared else dict(attachment_id=uploaded["attachment_id"]))
            except (httpx.HTTPError, OSError, KeyError, TypeError, ValueError):
                identities.fail("Not sent: upload was not acknowledged; input retained")
            refs.append(dict(**reference, display_name=source.name, content_type=content_type))
        if refs:
            payload["attachments"] = refs
    if payload.get("file_commit"):
        try:
            return transfer.post_message(path, payload, thread_id=thread_id)
        except (TransferError, httpx.HTTPError) as exc:
            _transfer_error(exc)
    return identities.post_text_delivery(client, path, payload, comparison=comparison)


def cmd_threads_compose(args: argparse.Namespace) -> None:
    import json as _json
    import sys
    from pathlib import Path
    attach_paths: list[Path] = getattr(args, "attach", None) or []
    if args.recipients:
        identities.validate_recipients(
            [r.strip() for r in args.recipients.split(",") if r.strip()], human_lookup=True,
        )
    use_shared: bool = getattr(args, "shared", False)
    if getattr(args, "task_id", None):
        if not args.from_file:
            identities.fail("--from-file is required for agent-initiated compose", code=2)
        _shared.require_absolute_payload_path(args.from_file, kind="thread-compose")
        try:
            payload = _json.loads(Path(args.from_file).read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            identities.fail(f"cannot read compose payload: {exc}", code=2)
        identities.validate_message_payload(payload, recipients=True, human_lookup=True)
    else:
        identities.validate_body(args.body)
        if not (args.subject and args.recipients and (args.body or attach_paths)):
            identities.fail("--subject, --recipients, and --body or --attach required for founder compose", code=2)
    client = OpcClient.from_env()
    slug = resolve_org_slug(args_org=args.org, available=_shared._fetch_available_orgs(client))
    # Agent-initiated compose: requires --from-file with a JSON payload that
    # includes `composer` + task binding flags supplied on the CLI.
    if getattr(args, "task_id", None):
        payload["task_id"] = args.task_id
        if args.session_id:
            payload["session_id"] = args.session_id

        if not all(isinstance(payload.get(key), str) and payload[key]
                   for key in ("composer", "task_id", "session_id")):
            # Preserve native model/binding errors, without associated uploads
            # or accidentally applying the Founder body policy to partial input.
            _ok(client.post(f"/api/v1/orgs/{slug}/threads/compose-as-agent", json=payload))
            return
        body_markdown = payload.get("body_markdown") or ""
        if identities.needs_text_delivery(body_markdown, payload["recipients"]):
            if attach_paths or payload.get("attachments") or payload.get("file_commit"):
                r = _submit_naming_file_message(client, slug, payload, attach_paths, task=True, shared=use_shared)
            else:
                delivery_path = identities.text_delivery_path(
                    client, slug, body_markdown, recipients=payload["recipients"], task_compose="text",
                    agent=payload["composer"],
                )
                comparison, _ = identities.naming_comparison(client, delivery_path, payload)
                r = identities.post_text_delivery(client, delivery_path, payload, comparison=comparison)
        else:
            payload["recipients"] = identities.preflight_body(
                client, slug, payload.get("body_markdown"), recipients=payload["recipients"], agent=payload.get("composer"))
            protocol_files = _prepare_private_files(client, slug, payload, attach_paths, payload["composer"], None, use_shared)
            if attach_paths and not protocol_files:
                # Legacy multipart path when the capability is off or --shared.
                import mimetypes as _mime
                files = []
                for p in attach_paths:
                    ct = _mime.guess_type(p.name)[0] or "application/octet-stream"
                    files.append(("files", (p.name, p.open("rb"), ct)))
                data = {"body": _json.dumps(payload)}
                r = client.post(
                    f"/api/v1/orgs/{slug}/threads/compose-as-agent",
                    files=files, data=data, params={"shared_uploads":"true"} if use_shared else {},
                )
            else:
                r = _post_thread_message(client, slug,
                    f"/api/v1/orgs/{slug}/threads/compose-as-agent", payload, agent=payload["composer"])
        if not _ok(r):
            return
        body = r.json()
        print(
            f"{body['thread_id']}  started={_fmt_ts(body['started_at'])}  "
            f"composed_by={body['composed_by']}  "
            f"pending={body['pending_replies']}"
        )
        return

    # Founder path.
    recipients = [r.strip() for r in args.recipients.split(",") if r.strip()]
    payload = {
        "subject": args.subject,
        "recipients": recipients,
        "body_markdown": args.body or "",
    }

    if attach_paths and identities.needs_text_delivery(payload["body_markdown"], recipients):
        r = _submit_naming_file_message(client, slug, payload, attach_paths, shared=use_shared)
    else:
        delivery_path = (identities.text_delivery_path(client, slug, payload["body_markdown"], recipients=recipients)
                         if not attach_paths else None)
        if delivery_path is None:
            payload["recipients"] = identities.preflight_body(
                client, slug, payload.get("body_markdown"), recipients=payload["recipients"])
            protocol_files = _prepare_private_files(client, slug, payload, attach_paths, "founder", None, use_shared)
        if delivery_path is not None:
            r = identities.post_text_delivery(client, delivery_path, payload)
        elif attach_paths and not protocol_files:
            # Legacy multipart path when the capability is off or --shared.
            import mimetypes as _mime
            files = []
            for p in attach_paths:
                ct = _mime.guess_type(p.name)[0] or "application/octet-stream"
                files.append(("files", (p.name, p.open("rb"), ct)))
            data = {"body": _json.dumps(payload)}
            r = client.post(
                f"/api/v1/orgs/{slug}/threads",
                files=files, data=data, params={"shared_uploads":"true"} if use_shared else {},
            )
        else:
            r = _post_thread_message(client, slug, f"/api/v1/orgs/{slug}/threads", payload, agent="founder")
    if not _ok(r):
        return
    body = r.json()
    print(
        f"{body['thread_id']}  started={_fmt_ts(body['started_at'])}  "
        f"pending={body['pending_replies']}"
    )



def cmd_threads_list(args: argparse.Namespace) -> None:
    client = OpcClient.from_env()
    slug = resolve_org_slug(
        args_org=args.org, available=_shared._fetch_available_orgs(client),
    )
    params: dict = {"limit": args.limit}
    if args.status:
        params["status"] = args.status
    r = client.get(f"/api/v1/orgs/{slug}/threads", params=params)
    if not _ok(r):
        return
    for t in r.json()["threads"]:
        print(
            f"{t['thread_id']:10s}  {t['status']:12s}  "
            f"turns={t['turns_used']}/{t['turn_cap']}  "
            f"{_fmt_ts(t['started_at'])}  {t['subject'][:60]}"
        )



def _validate_resolution_payload(payload: dict) -> None:
    """Share the strict additive object shape across send/reply/decline."""
    resolution = payload.get("resolution")
    if resolution is not None and (
        not isinstance(resolution, dict) or set(resolution) - {"next_owner"}
        or (resolution.get("next_owner") is not None and not isinstance(resolution["next_owner"], str))
    ):
        identities.fail("resolution must be an object with optional string/null next_owner", code=2)


def cmd_threads_reply(args: argparse.Namespace) -> None:
    import json as _json
    _shared.require_absolute_payload_path(args.from_file, kind="thread-reply")
    try:
        body = _json.loads(Path(args.from_file).read_text())
    except (OSError, ValueError) as exc:
        print(f"Error reading {args.from_file}: {exc}")
        sys.exit(1)
    identities.validate_message_payload(body)
    _validate_resolution_payload(body)
    client = OpcClient.from_env()
    slug = resolve_org_slug(
        args_org=args.org, available=_shared._fetch_available_orgs(client),
    )
    thread_id = args.thread_id or body.get("thread_id", "")
    body = _merge_uploaded_attachments(
        client=client,
        slug=slug,
        payload=body,
        attach_paths=getattr(args, "attach", None),
        agent=body.get("speaker", ""),
        thread_id=thread_id,
        use_shared_artifacts=getattr(args, "shared", False),
    )
    r = _post_thread_message(client, slug, f"/api/v1/orgs/{slug}/threads/{thread_id}/reply", body,
                             agent=body.get("speaker", ""), thread_id=thread_id)
    if not _ok(r):
        return
    resp = r.json()
    print(f"ok: reply seq={resp['seq']} on {resp['thread_id']}")



def cmd_threads_decline(args: argparse.Namespace) -> None:
    import json as _json
    client = OpcClient.from_env()
    slug = resolve_org_slug(
        args_org=args.org, available=_shared._fetch_available_orgs(client),
    )
    _shared.require_absolute_payload_path(args.from_file, kind="thread-decline")
    try:
        body = _json.loads(Path(args.from_file).read_text())
    except (OSError, ValueError) as exc:
        print(f"Error reading {args.from_file}: {exc}")
        sys.exit(1)
    _validate_resolution_payload(body)
    thread_id = args.thread_id or body.get("thread_id", "")
    r = client.post(f"/api/v1/orgs/{slug}/threads/{thread_id}/decline", json=body)
    if not _ok(r):
        return
    resp = r.json()
    print(f"ok: declined on {resp['thread_id']}")



def cmd_threads_dispatch(args: argparse.Namespace) -> None:
    import json as _json
    _shared.require_absolute_payload_path(args.from_file, kind="thread-dispatch")
    try:
        body = _json.loads(Path(args.from_file).read_text())
    except (OSError, ValueError) as exc:
        print(f"Error reading {args.from_file}: {exc}")
        sys.exit(1)
    from cli.commands.tasks import task_selection_payload
    if not isinstance(body, dict):
        raise SystemExit("thread dispatch payload must be an object")
    body = task_selection_payload(args, body)
    client = OpcClient.from_env()
    slug = resolve_org_slug(args_org=args.org, available=_shared._fetch_available_orgs(client))
    thread_id = args.thread_id or body.get("thread_id", "")
    from cli.commands.task_attributes import creation_values, _local_error, transport_failure
    import httpx
    try:
        if getattr(args, "attr", None):
            existing = body.get("attributes", {})
            if not isinstance(existing, dict):
                _local_error("attributes", "expected_object")
            supplied = creation_values(client, f"/api/v1/orgs/{slug}", args.attr, None)
            for key in supplied.keys() & existing.keys():
                _local_error(key, "duplicate_key")
            body["attributes"] = {**existing, **supplied}
        r = client.post(f"/api/v1/orgs/{slug}/threads/{thread_id}/dispatch", json=body)
    except httpx.HTTPError:
        transport_failure()
    if not _ok(r):
        return
    resp = r.json()
    superseded = resp.get("superseded_task_id")
    if superseded:
        print(
            f"ok: dispatched {resp['task_id']} from"
            f" {resp['dispatched_from_thread_id']}"
            f" -> supersedes {superseded}"
        )
    else:
        print(
            f"ok: dispatched {resp['task_id']} from"
            f" {resp['dispatched_from_thread_id']}"
        )
    print(_json.dumps({key: resp.get(key) for key in (
        "effective_model", "effective_reasoning_effort", "model_source", "reasoning_effort_source",
    )}, ensure_ascii=False))



def cmd_threads_resolve_escalation(args: argparse.Namespace) -> None:
    import json as _json
    _shared.require_absolute_payload_path(args.from_file, kind="thread-resolve-escalation")
    try:
        body = _json.loads(Path(args.from_file).read_text())
    except (OSError, ValueError) as exc:
        print(f"Error reading {args.from_file}: {exc}")
        sys.exit(1)
    if not isinstance(body, dict):
        raise SystemExit("thread resolve-escalation payload must be an object")
    client = OpcClient.from_env()
    slug = resolve_org_slug(args_org=args.org, available=_shared._fetch_available_orgs(client))
    thread_id = args.thread_id or body.get("thread_id", "")
    r = client.post(f"/api/v1/orgs/{slug}/threads/{thread_id}/resolve-escalation", json=body)
    if not _ok(r):
        return
    resp = r.json()
    replayed = " (replayed)" if resp.get("replayed") else ""
    print(f"ok: resolved {resp['task_id']} -> {resp['new_status']}{replayed}")


def cmd_threads_show(args: argparse.Namespace) -> None:
    import json as _json
    client = OpcClient.from_env()
    slug = resolve_org_slug(
        args_org=args.org, available=_shared._fetch_available_orgs(client),
    )
    r = client.get(f"/api/v1/orgs/{slug}/threads/{args.thread_id}")
    if not _ok(r):
        return
    data = r.json()
    if args.json:
        print(_json.dumps(data, indent=2))
        return
    names = identities.labels(client, slug)
    names.update({guest["id"]: guest["label"] for guest in data.get("guests", [])})
    print(f"Thread: {data['thread_id']} — {data['subject']}")
    print(f"  status: {data['status']}  turns: {data['turns_used']}/{data['turn_cap']}")
    print(f"  participants: {', '.join(identities.display(names, p) for p in data.get('participants', []))}")
    if data.get("forwarded_from_id"):
        print(f"  forwarded from: {data['forwarded_from_id']}")
    print()
    for m in data.get("messages", []):
        kind = m["kind"]
        head = f"--- seq {m['seq']} — {identities.display(names, m['speaker'])} · {kind}"
        print(head)
        if card := m.get("discussion_card"):
            for role in ("selected", "root"):
                ref = card[role]
                if role == "selected" and ref["task_id"] == card["root"]["task_id"]:
                    continue
                print(f"  {role}: {ref['task_id']} ({ref['status']}) {ref['href']}")
        if m.get("body_markdown"):
            print(m["body_markdown"])
        elif m.get("decline_reason"):
            print(f"  declined: {m['decline_reason']}")
        elif m.get("system_payload"):
            print(f"  system: {m['system_payload']}")
        for attachment in m.get("attachments", []):
            size = attachment.get("size_bytes")
            size_text = f" ({size}B)" if size is not None else ""
            lifecycle = attachment.get("lifecycle") or {}
            if lifecycle.get("state") in ("recoverable","deleted","storage_missing","reconciliation_pending"):
                print(f"  unavailable: {attachment['display_name']}; {lifecycle.get('state')}; "
                      f"expired on {lifecycle.get('expired_on') or lifecycle.get('expires_at')}; "
                      f"owner {lifecycle.get('owner')}; reason {lifecycle.get('reason')}; "
                      f"recoverable until {lifecycle.get('recoverable_until')}")
                continue
            print(
                f"  attachment: {attachment['display_name']} "
                f"[artifact:{attachment['artifact_name']}]{size_text}"
            )
        print()



def cmd_threads_send(args: argparse.Namespace) -> None:
    import json as _json
    try:
        payload = _json.loads(Path(args.from_file).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print(f"Error reading {args.from_file}: {exc}")
        sys.exit(1)
    identities.validate_message_payload(payload)
    _validate_resolution_payload(payload)
    # Agent-initiated send (THR-069): when --task-id is provided, attach
    # the binding fields so the daemon attributes to the agent.
    # FINDING 1 (REVISE): --session-id is REQUIRED when --task-id is supplied
    # (and vice versa), matching post-as-agent's required binding semantics.
    task_id: str | None = getattr(args, "task_id", None)
    session_id: str | None = getattr(args, "session_id", None)
    if task_id is not None or session_id is not None:
        if task_id is None:
            print(
                "error: --task-id is required when --session-id is provided for agent-attributed send",
                file=sys.stderr,
            )
            sys.exit(2)
        if session_id is None:
            print(
                "error: --session-id is required when --task-id is provided for agent-attributed send",
                file=sys.stderr,
            )
            sys.exit(2)
        if not args.from_file:
            print(
                "error: --from-file is required for agent-initiated send",
                file=sys.stderr,
            )
            sys.exit(2)
        _shared.require_absolute_payload_path(args.from_file, kind="thread-send")
        payload["task_id"] = task_id
        payload["session_id"] = session_id
        # When task_id is present, the payload must carry a composer field.
        composer = payload.get("composer", "")
        if not composer:
            print(
                "error: --from-file payload must include 'composer' for agent-initiated send",
                file=sys.stderr,
            )
            sys.exit(2)
        agent = composer
    else:
        agent = payload.get("composer") if all(isinstance(payload.get(k), str) and payload[k]
                 for k in ("composer", "task_id", "session_id")) else "founder"
    client = OpcClient.from_env()
    slug = resolve_org_slug(
        args_org=args.org, available=_shared._fetch_available_orgs(client),
    )
    binding_values = [payload.get(k) for k in ("composer", "task_id", "session_id")]
    malformed_binding = any(v is not None for v in binding_values) and not all(isinstance(v, str) and v for v in binding_values)
    text = payload.get("body_markdown")
    paths = getattr(args, "attach", None) or []
    has_files = paths or payload.get("attachments") or payload.get("file_commit")
    if not malformed_binding and has_files and isinstance(text, str) and identities.needs_text_delivery(text):
        if agent != "founder" or payload.get("resolution"):
            identities.fail("Not sent: compatible file delivery is unavailable for this send; input retained")
        r = _submit_naming_file_message(client, slug, payload, paths, thread_id=args.thread_id,
                                       shared=getattr(args, "shared", False))
        if _ok(r):
            print(_json.dumps(r.json(), indent=2))
        return
    delivery_path = None
    if (not malformed_binding and isinstance(text, str) and not getattr(args, "attach", None)
            and not any(payload.get(key) for key in ("attachments", "file_commit", "resolution"))):
        delivery_path = identities.text_delivery_path(
            client, slug, text, thread_id=args.thread_id, agent=agent if agent != "founder" else None,
        )
    if delivery_path is not None:
        r = identities.post_text_delivery(client, delivery_path, payload)
        if _ok(r):
            print(_json.dumps(r.json(), indent=2))
        return
    payload = payload if malformed_binding else _merge_uploaded_attachments(
        client=client,
        slug=slug,
        payload=payload,
        attach_paths=getattr(args, "attach", None),
        agent=agent,
        thread_id=args.thread_id,
        use_shared_artifacts=getattr(args, "shared", False),
    )
    r = _post_thread_message(client, slug, f"/api/v1/orgs/{slug}/threads/{args.thread_id}/send", payload,
                             agent=agent, thread_id=args.thread_id)
    if not _ok(r):
        return
    print(_json.dumps(r.json(), indent=2))



def cmd_threads_invite(args: argparse.Namespace) -> None:
    import json as _json
    identities.validate_address(args.agent, human_lookup=True)
    client = OpcClient.from_env()
    slug = resolve_org_slug(
        args_org=args.org, available=_shared._fetch_available_orgs(client),
    )
    target = identities.agent_target(client, slug, args.agent, lifecycles={"active"}, human_lookup=True)
    r = client.post(
        f"/api/v1/orgs/{slug}/threads/{args.thread_id}/invite",
        json={"agent_name": target},
    )
    if not _ok(r):
        return
    print(_json.dumps(r.json(), indent=2))



def cmd_threads_remove_participant(args: argparse.Namespace) -> None:
    import json as _json
    identities.validate_address(args.agent, human_lookup=True)
    client = OpcClient.from_env()
    slug = resolve_org_slug(
        args_org=args.org, available=_shared._fetch_available_orgs(client),
    )
    target = identities.agent_target(client, slug, args.agent, lifecycles={"active", "terminated"}, human_lookup=True)
    r = client.post(
        f"/api/v1/orgs/{slug}/threads/{args.thread_id}/remove-participant",
        json={"agent_name": target},
    )
    if not _ok(r):
        return
    print(_json.dumps(r.json(), indent=2))


def cmd_threads_extend(args: argparse.Namespace) -> None:
    import json as _json
    client = OpcClient.from_env()
    slug = resolve_org_slug(
        args_org=args.org, available=_shared._fetch_available_orgs(client),
    )
    r = client.post(
        f"/api/v1/orgs/{slug}/threads/{args.thread_id}/extend",
        json={"new_cap": args.new_cap},
    )
    if not _ok(r):
        return
    print(_json.dumps(r.json(), indent=2))



def cmd_threads_archive(args: argparse.Namespace) -> None:
    import json as _json
    client = OpcClient.from_env()
    slug = resolve_org_slug(
        args_org=args.org, available=_shared._fetch_available_orgs(client),
    )
    try:
        payload = _json.loads(Path(args.from_file).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print(f"Error reading {args.from_file}: {exc}")
        sys.exit(1)
    r = client.post(
        f"/api/v1/orgs/{slug}/threads/{args.thread_id}/archive", json=payload,
    )
    if not _ok(r):
        return
    print(_json.dumps(r.json(), indent=2))



def cmd_threads_resume(args: argparse.Namespace) -> None:
    import json as _json
    client = OpcClient.from_env()
    slug = resolve_org_slug(
        args_org=args.org, available=_shared._fetch_available_orgs(client),
    )
    r = client.post(
        f"/api/v1/orgs/{slug}/threads/{args.thread_id}/resume",
    )
    if not _ok(r):
        return
    print(_json.dumps(r.json(), indent=2))



def cmd_threads_abort_replies(args: argparse.Namespace) -> None:
    import json as _json
    client = OpcClient.from_env()
    slug = resolve_org_slug(
        args_org=args.org, available=_shared._fetch_available_orgs(client),
    )
    r = client.post(
        f"/api/v1/orgs/{slug}/threads/{args.thread_id}/abort-replies",
    )
    if not _ok(r):
        return
    print(_json.dumps(r.json(), indent=2))


def cmd_threads_attest_abort_predecessor(args: argparse.Namespace) -> None:
    import json as _json
    client = OpcClient.from_env()
    slug = resolve_org_slug(
        args_org=args.org, available=_shared._fetch_available_orgs(client),
    )
    r = client.post(
        f"/api/v1/orgs/{slug}/threads/{args.thread_id}/abort-predecessors/"
        f"{args.invocation_id}/attest",
        json={"reason": args.reason},
    )
    if not _ok(r):
        return
    print(_json.dumps(r.json(), indent=2))


def cmd_threads_attachments_list(args: argparse.Namespace) -> None:
    import json as _json
    import sys
    client = OpcClient.from_env()
    slug = resolve_org_slug(
        args_org=args.org, available=_shared._fetch_available_orgs(client),
    )
    agent: str | None = getattr(args, "agent", None)
    invocation_token: str | None = getattr(args, "invocation_token", None)
    from_file: str | None = getattr(args, "from_file", None)
    if from_file:
        try:
            proof = _json.loads(Path(from_file).read_text())
        except (OSError, ValueError) as exc:
            print(f"Error reading {from_file}: {exc}", file=sys.stderr)
            sys.exit(1)
        agent = proof.get("agent", "")
        invocation_token = proof.get("invocation_token", "")
        thread_id = proof.get("thread_id") or args.thread_id or ""
    else:
        thread_id = args.thread_id or ""
    if not thread_id:
        print("error: --thread-id is required (or --from-file with thread_id)", file=sys.stderr)
        sys.exit(2)
    if not agent:
        print(
            "error: --agent is required (or --from-file with agent).\n"
            "  Agent callers must provide proof of thread participation.\n"
            "  Use --agent founder for bearer-only founder access.",
            file=sys.stderr,
        )
        sys.exit(2)
    if agent != "founder" and not invocation_token:
        print(
            "error: --invocation-token is required for agent access.\n"
            "  Use --from-file with invocation_token or --invocation-token directly.",
            file=sys.stderr,
        )
        sys.exit(2)
    r = client.list_thread_attachments(
        slug=slug,
        thread_id=thread_id,
        agent=agent,
        invocation_token=invocation_token,
    )
    # list_thread_attachments returns {"attachments": [...]}
    data = r if isinstance(r, dict) else r
    if not data.get("attachments"):
        print("(no thread-scoped attachments)")
        return
    for a in data["attachments"]:
        size = a.get("size_bytes")
        size_text = f" {size}B" if size is not None else ""
        print(
            f"{a['attachment_id']}  {a['display_name']}{size_text}"
            f"  ({a.get('content_type', 'unknown')})"
        )


def cmd_threads_attachments_get(args: argparse.Namespace) -> None:
    import json as _json
    import sys
    client = OpcClient.from_env()
    slug = resolve_org_slug(
        args_org=args.org, available=_shared._fetch_available_orgs(client),
    )
    agent: str | None = getattr(args, "agent", None)
    invocation_token: str | None = getattr(args, "invocation_token", None)
    from_file: str | None = getattr(args, "from_file", None)
    if from_file:
        try:
            proof = _json.loads(Path(from_file).read_text())
        except (OSError, ValueError) as exc:
            print(f"Error reading {from_file}: {exc}", file=sys.stderr)
            sys.exit(1)
        agent = proof.get("agent", "")
        invocation_token = proof.get("invocation_token", "")
        thread_id = proof.get("thread_id") or args.thread_id or ""
        attachment_id = proof.get("attachment_id") or args.attachment_id or ""
    else:
        thread_id = getattr(args, "thread_id", None) or ""
        attachment_id = getattr(args, "attachment_id", None) or ""
    if not thread_id:
        print("error: --thread-id is required (or --from-file with thread_id)", file=sys.stderr)
        sys.exit(2)
    if not attachment_id:
        print("error: attachment_id is required (or --from-file with attachment_id)", file=sys.stderr)
        sys.exit(2)
    if not agent:
        print(
            "error: --agent is required (or --from-file with agent).\n"
            "  Agent callers must provide proof of thread participation.\n"
            "  Use --agent founder for bearer-only founder access.",
            file=sys.stderr,
        )
        sys.exit(2)
    if agent != "founder" and not invocation_token:
        print(
            "error: --invocation-token is required for agent access.\n"
            "  Use --from-file with invocation_token or --invocation-token directly.",
            file=sys.stderr,
        )
        sys.exit(2)
    out_path = Path(args.output)
    try:
        count = download(client, slug=slug, thread_id=thread_id, attachment_id=attachment_id,
                         output=out_path, agent=agent, invocation_token=invocation_token)
    except KeyboardInterrupt:
        print("download interrupted; no complete file saved", file=sys.stderr)
        raise SystemExit(130) from None
    except (TransferError, httpx.HTTPError, OSError) as exc:
        _transfer_error(exc)
    print(f"Saved {count}B to {out_path}")


def cmd_threads_file_operation(args: argparse.Namespace) -> None:
    """Control proofs are read from a file, never emitted in progress/receipts."""
    import json
    if args.from_file:
        _shared.require_absolute_payload_path(args.from_file, kind="thread-file-control")
        try:
            with Path(args.from_file).open("rb") as source:
                raw = source.read(65_537)
            if len(raw) > 65_536:
                raise ValueError
            body = json.loads(raw)
            allowed = {"version", "proof", "destination"} if args.file_action == "upload" else {"version", "proof"}
            if not isinstance(body, dict) or set(body) - allowed:
                raise ValueError
        except (ValueError, OSError):
            _transfer_error(TransferError("cannot read file control JSON object", 2))
    elif args.agent == "founder":
        body = {"version": 1, "proof": {"kind": "founder"}}
    else:
        _transfer_error(TransferError("use --from-file with Control JSON, or --agent founder", 2))
    control = {key: body.get(key) for key in ("version", "proof")}
    client = OpcClient.from_env()
    slug = resolve_org_slug(args_org=args.org, available=_shared._fetch_available_orgs(client))
    transfer = ThreadFiles(client, slug, control)
    naming_generation = getattr(args, "naming_generation", None)
    if naming_generation:
        from uuid import UUID

        try:
            if str(UUID(naming_generation)) != naming_generation or control["proof"]["kind"] == "invocation":
                raise ValueError
        except (KeyError, ValueError):
            identities.fail("Invalid naming generation or proof kind", code=2)
        transfer.pin_naming_receiver(
            f"/api/v1/orgs/{slug}/naming-delivery/v1/{naming_generation}", "",
            task=control["proof"]["kind"] == "task",
        )
    try:
        if args.file_action == "upload":
            if not isinstance(body.get("destination"), dict):
                raise TransferError("upload --from-file must include destination", 2)
            if not transfer.enabled():
                raise TransferError("operation uploads unavailable; use --attach for legacy files up to 10485760 bytes", 2)
            result = transfer.upload(args.file, body["destination"])
        elif args.file_action == "cancel":
            transfer.operations = [args.operation_id]
            result = transfer.cancel(args.operation_id)
        else:
            result = transfer.status(args.operation_id, send=args.file_action == "send-status")
    except KeyboardInterrupt:
        confirmed = transfer.cancel_all()
        if not confirmed:
            transfer.recovery_receipt()
        raise SystemExit(130 if confirmed else 5) from None
    except Exception as exc:
        if not transfer.cancel_all():
            transfer.recovery_receipt()
            _transfer_error(TransferError("upload cleanup unconfirmed; Check status with the original operation IDs", 5))
        _transfer_error(exc)
    print(json.dumps(result))
    if args.file_action == "cancel" and result.get("state") not in ("cancelled", "failed", "expired"):
        raise SystemExit(5)


def cmd_threads_forward(args: argparse.Namespace) -> None:
    import json as _json
    from datetime import datetime
    if args.recipients:
        identities.validate_recipients([r.strip() for r in args.recipients.split(",") if r.strip()])
    client = OpcClient.from_env()
    slug = resolve_org_slug(
        args_org=args.org, available=_shared._fetch_available_orgs(client),
    )
    note = ""
    if args.note_file:
        with Path(args.note_file).open(encoding="utf-8", newline="") as note_file:
            note = note_file.read()
    source = args.source
    if source.startswith("THR-"):
        from cli.thread_forward import build_forward_body_from_thread
        from runtime.models import ThreadMessage, ThreadMessageKind
        thr_resp = client.get(f"/api/v1/orgs/{slug}/threads/{source}")
        if not _ok(thr_resp):
            return
        thr = thr_resp.json()
        msgs = [
            ThreadMessage(
                thread_id=source, seq=m["seq"], speaker=m["speaker"],
                kind=ThreadMessageKind(m["kind"]),
                body_markdown=m.get("body_markdown"),
                decline_reason=m.get("decline_reason"),
                system_payload=m.get("system_payload"),
                created_at=datetime.fromisoformat(m["created_at"]),
            )
            for m in thr.get("messages", [])
        ]
        quoted = build_forward_body_from_thread(
            source_id=source, messages=msgs, subject=thr["subject"],
            guest_labels={guest["id"]: guest["label"] for guest in thr.get("guests", [])},
        )
        kind = "thread"
        default_subject = f"Fwd: {thr['subject']}"
    else:
        print("error: --source must start with THR-")
        sys.exit(2)

    body = quoted + note
    recipients = identities.preflight_body(client, slug, body, recipients=
        [r.strip() for r in args.recipients.split(",") if r.strip()])
    payload = {
        "subject": args.subject or default_subject,
        "recipients": recipients,
        "body_markdown": body,
        "forwarded_from_id": source,
        "forwarded_from_kind": kind,
    }
    r = client.post(f"/api/v1/orgs/{slug}/threads", json=payload)
    if not _ok(r):
        return
    print(_json.dumps(r.json(), indent=2))



def cmd_threads_guests(args: argparse.Namespace) -> None:
    """Founder seat commands; codes are printed once and never written to files."""
    client = OpcClient.from_env()
    slug = resolve_org_slug(args_org=args.org, available=_shared._fetch_available_orgs(client))
    path = f"/api/v1/orgs/{slug}/threads/{args.thread_id}"
    if args.guest_command == "list":
        response = client.get(path)
        if _ok(response):
            for guest in response.json().get("guests", []):
                print(f"{guest['id']}  {guest['label']}  {guest['state']}  expires={guest['expires_at']}  "
                      f"last_seen={guest['last_seen_at'] or '—'}  read_to={guest['last_read_seq']}")
        return
    if args.guest_command == "invite":
        response = client.post(path + "/guests", json={
            "app_id": args.app, "expires": args.expires, "from_now": args.from_now,
        })
    else:
        response = client.post(path + f"/guests/{args.guest_id}/{args.guest_command}")
    if _ok(response):
        data = response.json()
        if args.guest_command in ("invite", "new-code"):
            print(data["prompt"])
        else:
            print(f"{data['id']}  {data['label']}  {data['state']}")


def register(sub) -> None:
    transfer_help = ("Private --attach uses two 2 MiB passes when large uploads are enabled (max 1000000000 bytes/file, 5 refs). "
                     "Old/off servers keep the 10 MiB legacy path; --shared stays 10 MiB. "
                     "Progress goes to stderr; JSON results/recovery IDs go to stdout. "
                     "Transfer exits: 0 confirmed success/status read (inspect state), 2 local input/unsupported daemon/limit, "
                     "3 confirmed server refusal, 4 safe transient failure, 5 uncertain/held (check status; never automatically resend), "
                     "130 confirmed user cancellation. Legacy commands keep their existing exits. "
                     "Transfers use 10s connect and 120s read/write inactivity timeouts. "
                     "Get verifies Content-Length and SHA-256 ETag before atomic save; no Range resume.")
    p_threads = sub.add_parser("threads", help="Thread operations (compose, reply, decline, dispatch)", epilog=transfer_help)
    p_threads.add_argument("--org", default=None, help="Org slug (or set HAPPYRANCH_ORG_SLUG; auto-inferred when only one org)")
    p_threads.set_defaults(func=cmd_threads_tui)
    threads_sub = p_threads.add_subparsers(dest="threads_command", required=False)
    guests = threads_sub.add_parser("guests", help="Founder: manage desktop guest seats")
    guest_sub = guests.add_subparsers(dest="guest_command", required=True)
    for action in ("invite", "list", "new-code", "revoke"):
        command = guest_sub.add_parser(action)
        command.add_argument("thread_id")
        command.add_argument("--org", default=None, help="Org slug")
        if action == "invite":
            command.add_argument("--app", required=True, choices=("codex_desktop", "claude_desktop"))
            command.add_argument("--expires", default="24h", choices=("1h", "24h", "7d"))
            command.add_argument("--from-now", action="store_true")
        elif action != "list":
            command.add_argument("guest_id", help="Seat ID, G-n")
        command.set_defaults(func=cmd_threads_guests)

    p_threads_compose = threads_sub.add_parser(
        "compose", help="Compose a new thread (founder direct or agent-initiated)", epilog=transfer_help,
    )
    p_threads_compose.add_argument("--org", default=None, help="Org slug")
    p_threads_compose.add_argument(
        "--from-file", default=None, dest="from_file",
        help="JSON payload (required for agent-initiated compose)",
    )
    p_threads_compose.add_argument(
        "--task-id", default=None, dest="task_id",
        help="Active task binding for agent-initiated compose",
    )
    p_threads_compose.add_argument(
        "--session-id", default=None, dest="session_id",
        help="Active session id (required with --task-id)",
    )
    # Legacy founder-direct flags (still supported, no --from-file needed):
    p_threads_compose.add_argument("--subject", default=None)
    p_threads_compose.add_argument(
        "--recipients", default=None,
        help="Comma-separated current names/permanent IDs; founder is a human inbox target",
    )
    p_threads_compose.add_argument(
        "--body", default=None,
        help="Opening message body (founder path)",
    )
    p_threads_compose.add_argument("--attach", action="append", type=Path, default=None)
    p_threads_compose.add_argument(
        "--shared", action="store_true", default=False,
        help="Store attachments in shared org artifacts instead of thread-scoped (cross-task handoff escape hatch)",
    )
    p_threads_compose.set_defaults(func=cmd_threads_compose)

    p_threads_list = threads_sub.add_parser("list", help="List threads")
    p_threads_list.add_argument("--org", default=None, help="Org slug")
    p_threads_list.add_argument("--status", default=None, help="Filter by status (open|archived)")
    p_threads_list.add_argument("--limit", type=int, default=50)
    p_threads_list.set_defaults(func=cmd_threads_list)

    p_threads_reply = threads_sub.add_parser("reply", help="Agent callback: post a reply to a thread", epilog=transfer_help)
    p_threads_reply.add_argument("--org", default=None, help="Org slug")
    p_threads_reply.add_argument("--thread-id", dest="thread_id", default=None)
    p_threads_reply.add_argument("--from-file", required=True)
    p_threads_reply.add_argument("--attach", action="append", type=Path, default=None)
    p_threads_reply.add_argument(
        "--shared", action="store_true", default=False,
        help="Store attachments in shared org artifacts instead of thread-scoped",
    )
    p_threads_reply.set_defaults(func=cmd_threads_reply)

    p_threads_decline = threads_sub.add_parser("decline", help="Agent callback: decline a thread turn")
    p_threads_decline.add_argument("--org", default=None, help="Org slug")
    p_threads_decline.add_argument("--thread-id", dest="thread_id", default=None)
    p_threads_decline.add_argument("--from-file", required=True)
    p_threads_decline.set_defaults(func=cmd_threads_decline)

    p_threads_dispatch = threads_sub.add_parser("dispatch", help="Agent callback: dispatch a task from a thread")
    p_threads_dispatch.add_argument("--org", default=None, help="Org slug")
    p_threads_dispatch.add_argument("--thread-id", dest="thread_id", default=None)
    p_threads_dispatch.add_argument("--from-file", required=True)
    p_threads_dispatch.add_argument("--attr", action="append", default=None, metavar="KEY=VALUE",
                                    help="Initial attribute; repeat distinct keys, including across file/flags")
    from cli.commands.tasks import task_selection_arguments
    task_selection_arguments(p_threads_dispatch)
    p_threads_dispatch.set_defaults(func=cmd_threads_dispatch)

    p_threads_resolve = threads_sub.add_parser(
        "resolve-escalation", help="Agent callback: supersede an escalated task from a thread",
    )
    p_threads_resolve.add_argument("--org", default=None, help="Org slug")
    p_threads_resolve.add_argument("--thread-id", dest="thread_id", default=None)
    p_threads_resolve.add_argument("--from-file", required=True)
    p_threads_resolve.set_defaults(func=cmd_threads_resolve_escalation)

    p_threads_show = threads_sub.add_parser("show", help="Show a thread's metadata + transcript")
    p_threads_show.add_argument("--org", default=None, help="Org slug")
    p_threads_show.add_argument("thread_id")
    p_threads_show.add_argument("--json", action="store_true")
    p_threads_show.set_defaults(func=cmd_threads_show)

    p_threads_send = threads_sub.add_parser(
        "send",
        help="Send a follow-up message to a thread (founder or agent-in-task)",
        epilog=transfer_help,
    )
    p_threads_send.add_argument("--org", default=None, help="Org slug")
    p_threads_send.add_argument("--thread-id", dest="thread_id", required=True)
    p_threads_send.add_argument("--from-file", dest="from_file", required=True)
    p_threads_send.add_argument(
        "--task-id", default=None, dest="task_id",
        help="Active task binding for agent-initiated send",
    )
    p_threads_send.add_argument(
        "--session-id", default=None, dest="session_id",
        help="Active session id (required with --task-id)",
    )
    p_threads_send.add_argument("--attach", action="append", type=Path, default=None)
    p_threads_send.add_argument(
        "--shared", action="store_true", default=False,
        help="Store attachments in shared org artifacts instead of thread-scoped",
    )
    p_threads_send.set_defaults(func=cmd_threads_send)

    p_threads_invite = threads_sub.add_parser("invite", help="Founder: invite a participant to a thread")
    p_threads_invite.add_argument("--org", default=None, help="Org slug")
    p_threads_invite.add_argument("--thread-id", dest="thread_id", required=True)
    p_threads_invite.add_argument("--agent", required=True)
    p_threads_invite.set_defaults(func=cmd_threads_invite)

    p_threads_remove = threads_sub.add_parser(
        "remove-participant", help="Founder: remove an active or terminated participant from an open thread",
    )
    p_threads_remove.add_argument("--org", default=None, help="Org slug")
    p_threads_remove.add_argument("--thread-id", dest="thread_id", required=True)
    p_threads_remove.add_argument("--agent", required=True, help="Current name or permanent agent ID")
    p_threads_remove.set_defaults(func=cmd_threads_remove_participant)

    p_threads_extend = threads_sub.add_parser("extend", help="Founder: raise a thread's turn cap")
    p_threads_extend.add_argument("--org", default=None, help="Org slug")
    p_threads_extend.add_argument("--thread-id", dest="thread_id", required=True)
    p_threads_extend.add_argument("--new-cap", dest="new_cap", type=int, required=True)
    p_threads_extend.set_defaults(func=cmd_threads_extend)

    p_threads_archive = threads_sub.add_parser("archive", help="Founder: archive a thread (Phase A -> B)")
    p_threads_archive.add_argument("--org", default=None, help="Org slug")
    p_threads_archive.add_argument("--thread-id", dest="thread_id", required=True)
    p_threads_archive.add_argument("--from-file", dest="from_file", required=True)
    p_threads_archive.set_defaults(func=cmd_threads_archive)

    p_threads_resume = threads_sub.add_parser(
        "resume", help="Founder: reopen an archived thread",
    )
    p_threads_resume.add_argument("--org", default=None, help="Org slug")
    p_threads_resume.add_argument("--thread-id", dest="thread_id", required=True)
    p_threads_resume.set_defaults(func=cmd_threads_resume)

    p_threads_abort = threads_sub.add_parser(
        "abort-replies", help="Founder: abort all pending reply invocations for a thread",
    )
    p_threads_abort.add_argument("--org", default=None, help="Org slug")
    p_threads_abort.add_argument("--thread-id", dest="thread_id", required=True)
    p_threads_abort.set_defaults(func=cmd_threads_abort_replies)

    p_threads_attest = threads_sub.add_parser(
        "attest-abort-predecessor",
        help=("Founder: attest one founder-aborted reply invocation settled so it stops "
              "blocking that agent's new replies on the thread (failed_cleanup stays recorded)"),
    )
    p_threads_attest.add_argument("--org", default=None, help="Org slug")
    p_threads_attest.add_argument("--thread-id", dest="thread_id", required=True)
    p_threads_attest.add_argument("--invocation-id", dest="invocation_id", type=int, required=True)
    p_threads_attest.add_argument("--reason", required=True, help="Why you judge it settled (recorded)")
    p_threads_attest.set_defaults(func=cmd_threads_attest_abort_predecessor)

    p_threads_attachments = threads_sub.add_parser(
        "attachments", help="Thread-scoped attachment operations", epilog=transfer_help,
    )
    att_sub = p_threads_attachments.add_subparsers(dest="att_command", required=True)

    send_status = threads_sub.add_parser("message-status", aliases=["send-status"], help="Reconcile the original private-file send ID", epilog=transfer_help)
    controls = [(send_status, "send-status")]
    for action in ("upload", "status", "cancel"):
        controls.append((att_sub.add_parser(action, help=f"Private file operation: {action}", epilog=transfer_help), action))
    for command, action in controls:
        command.add_argument("--org", default=None)
        command.add_argument("--from-file", help="Absolute Control JSON path (version, proof); upload also requires destination")
        command.add_argument("--agent", choices=("founder",), help="Founder bearer proof; agents use --from-file")
        if action == "upload":
            command.add_argument("--file", type=Path, required=True)
        else:
            command.add_argument("--naming-generation", help="Original compatible receiver generation from the custody receipt")
            command.add_argument("operation_id", help="Original send UUID" if action == "send-status" else "Original operation UUID")
        command.set_defaults(func=cmd_threads_file_operation, file_action=action)

    p_att_list = att_sub.add_parser("list", help="List thread-scoped attachments for a thread")
    p_att_list.add_argument("--org", default=None, help="Org slug")
    p_att_list.add_argument("--thread-id", dest="thread_id")
    p_att_list.add_argument(
        "--from-file", default=None, dest="from_file",
        help="JSON payload with thread_id, agent, invocation_token (agent path)",
    )
    p_att_list.add_argument("--agent", default=None, help="Agent name (alternative to --from-file)")
    p_att_list.add_argument(
        "--invocation-token", default=None, dest="invocation_token",
        help="Thread invocation token (alternative to --from-file)",
    )
    p_att_list.set_defaults(func=cmd_threads_attachments_list)

    p_att_get = att_sub.add_parser("get", help="Download and verify a thread-scoped attachment", epilog=transfer_help)
    p_att_get.add_argument("--org", default=None, help="Org slug")
    p_att_get.add_argument("--thread-id", dest="thread_id")
    p_att_get.add_argument("attachment_id", nargs="?")
    p_att_get.add_argument(
        "--from-file", default=None, dest="from_file",
        help="JSON payload with thread_id, attachment_id, agent, invocation_token (agent path)",
    )
    p_att_get.add_argument("--agent", default=None, help="Agent name (alternative to --from-file)")
    p_att_get.add_argument(
        "--invocation-token", default=None, dest="invocation_token",
        help="Thread invocation token (alternative to --from-file)",
    )
    p_att_get.add_argument("--output", "-o", dest="output", required=True)
    p_att_get.set_defaults(func=cmd_threads_attachments_get)

    p_threads_forward = threads_sub.add_parser("forward", help="Founder: forward a thread into a new thread")
    p_threads_forward.add_argument("--org", default=None, help="Org slug")
    p_threads_forward.add_argument("--source", required=True, help="THR-NNN")
    p_threads_forward.add_argument("--recipients", required=True, help="comma-separated current names/permanent IDs")
    p_threads_forward.add_argument("--note-file", dest="note_file", default=None)
    p_threads_forward.add_argument("--subject", default=None)
    p_threads_forward.set_defaults(func=cmd_threads_forward)


# Dormant C1-13 human tool: register_release is intentionally NOT called by
# register above, cli/main, or any alternate bootstrap.
def register_release(subparser: argparse._SubParsersAction) -> None:
    """Future integration point for the existing threads subparser only."""
    from cli.thread_delivery_release_requests import identifier, hex_digest

    def safe_id(value: str) -> str:
        try:
            return identifier(value)
        except ValueError:
            raise argparse.ArgumentTypeError("expected an ASCII release identity") from None

    def safe_key(value: str) -> str:
        try:
            return identifier(value, key=True)
        except ValueError:
            raise argparse.ArgumentTypeError("expected an ASCII operation key, 1..128 characters") from None

    def safe_digest(value: str) -> str:
        try:
            return hex_digest(value)
        except ValueError:
            raise argparse.ArgumentTypeError("expected a lowercase SHA256 digest") from None

    def native_integer(value: str) -> int:
        if re.fullmatch(r"[1-9][0-9]{0,18}", value) is None or int(value) >= 2**63:
            raise argparse.ArgumentTypeError("expected a positive native INTEGER")
        return int(value)

    parser = subparser.add_parser("release", help="Human risk release (dormant source; not installed)")
    commands = parser.add_subparsers(dest="release_command", required=True)
    for name in ("capability", "preview", "apply", "show"):
        command = commands.add_parser(name)
        command.add_argument("--org", required=True, type=safe_id)
        command.set_defaults(func=cmd_threads_release)
        if name != "capability":
            command.add_argument("--operation-key", required=True, type=safe_key)
        if name == "preview":
            command.add_argument("--thread-id", required=True, type=safe_id)
            command.add_argument("--invocation-id", required=True, type=native_integer)
            command.add_argument("--agent-id", required=True, type=safe_id)
            command.add_argument("--owner-session-id", required=True, type=safe_id,
                                 help="Historical subject SID; never caller execution authority")
            command.add_argument("--preparation-id", required=True, type=safe_id)
            command.add_argument("--token-digest", required=True, type=safe_digest)
        if name == "apply":
            command.add_argument("--expected-digest", required=True, type=safe_digest)
            command.add_argument("--confirm-risk-override", required=True, action="store_true",
                                 help="Accept all four saved preview risks for this operation")


def _release_emit(value: dict, *, status: int, interpretation: str) -> None:
    from cli.thread_delivery_release_requests import RESPONSE_LIMIT
    from runtime.infrastructure.thread_delivery_release import canonical
    raw = canonical({"http_status": status, "interpretation": interpretation, "result": value})
    if len(raw) + 1 > RESPONSE_LIMIT:
        _release_failure("release_output_bound")
    print(raw.decode("ascii"))


def _release_failure(code: str, *, exit_code: int = 1, status: int | None = None) -> None:
    import json
    print(json.dumps({"code": code, "http_status": status, "next_action": "preserve_key_and_show_same_key"}),
          file=sys.stderr)
    raise SystemExit(exit_code)


def _release_result(response: object, *, kind: str, key: str | None,
                    selection: object = None, command: object = None,
                    disposition: str | None = None) -> dict:
    from cli.thread_delivery_release_requests import (
        capability_result, operation_result, preview_result, strict_json,
    )
    if response.status_code == 202:
        # Actual accepted/in-flight always wins over even a misleading body.
        _release_failure("accepted_in_flight", exit_code=3, status=202)
    if response.status_code != 200:
        # No raw error body or exception can become absence or safe retry.
        _release_failure("release_refused_or_unknown", status=response.status_code)
    try:
        value = strict_json(response.content)
        if kind == "capability":
            return capability_result(value)
        if kind == "preview":
            return preview_result(value, selection)
        operation_result(value, key, command)
        if disposition is not None and value["disposition"] != disposition:
            raise ValueError("release_disposition_mismatch")
        return value
    except (ValueError, TypeError, KeyError, UnicodeError, RecursionError):
        _release_failure("invalid_or_incomplete_release_response", status=response.status_code)


def cmd_threads_release(args: argparse.Namespace) -> None:
    """Dormant handler: local validation AND positive custody precede client."""
    import httpx
    from cli.thread_delivery_release_requests import (
        PrivateReleaseRequests, command_from_preview, identifier, preview_result,
        strict_json,
    )
    from runtime.infrastructure.thread_delivery_release import (
        PreviewRequest, ReleaseCommand, canonical, decode,
    )

    kind, key = args.release_command, getattr(args, "operation_key", None)
    selection = command = None
    expected_disposition = None
    request_bytes = None
    try:
        slug = identifier(args.org)
        if key is not None:
            identifier(key, key=True)
        if kind not in {"capability", "preview", "apply", "show"}:
            raise ValueError("invalid_release_action")
        cache = PrivateReleaseRequests(slug)
        if kind == "preview":
            selection = decode(PreviewRequest, canonical({"version": 1,
                "operation_key": key, "mode": "human_risk_override", "selection": {
                    "org_slug": slug, "thread_id": args.thread_id, "invocation_id": args.invocation_id,
                    "agent_id": args.agent_id, "session_id": args.owner_session_id,
                    "preparation_id": args.preparation_id, "token_digest": args.token_digest,
                }}).decode("utf8"))
            cache.save(key, "selection", selection.model_dump(mode="json"))
            request_bytes = cache.read(key, "selection")
        elif kind == "apply":
            selection = decode(PreviewRequest, cache.read(key, "selection").decode("utf8"))
            saved = preview_result(strict_json(cache.read(key, "preview")), selection)
            if args.confirm_risk_override is not True or saved["preview_digest"] != args.expected_digest:
                raise ValueError("release_confirmation_mismatch")
            command = command_from_preview(saved)
            expected_disposition = saved["disposition"]
            cache.save(key, "apply", command.model_dump(mode="json"))
            request_bytes = cache.read(key, "apply")
            if decode(ReleaseCommand, request_bytes.decode("utf8")) != command:
                raise ValueError("release_saved_command_mismatch")
        elif kind == "show":
            try:
                command = decode(ReleaseCommand, cache.read(key, "apply").decode("utf8"))
            except FileNotFoundError:
                pass  # A strict historical read cannot claim absent local intent.
    except (OSError, ValueError, TypeError, KeyError, UnicodeError, RecursionError):
        _release_failure("local_release_selection_or_custody_failed", exit_code=2)

    try:
        client = OpcClient.from_env()
    except Exception:
        _release_failure("release_transport_unavailable")
    try:
        try:
            if kind == "capability":
                response = client.thread_delivery_release_capability(slug)
            elif kind == "show":
                response = client.thread_delivery_release_show(slug, key)
            elif kind == "preview":
                response = client.thread_delivery_release_preview(slug, request_bytes)
            else:
                response = client.thread_delivery_release_apply(slug, request_bytes)
        except httpx.TransportError:
            if kind not in {"preview", "apply"}:
                _release_failure("release_transport_unknown")
            # One read only. Never resend/rekey/poll; failed/absent readback
            # does not resolve the uncertain original request.
            try:
                response = client.thread_delivery_release_show(slug, key)
            except httpx.TransportError:
                _release_failure("release_readback_unknown")
            if kind == "preview":
                if response.status_code == 202:
                    _release_failure("accepted_in_flight", exit_code=3, status=202)
                _release_failure("preview_transport_unknown", status=response.status_code)
            kind = "show"
        value = _release_result(response, kind=kind, key=key, selection=selection,
                                command=command, disposition=expected_disposition)
        if kind == "preview":
            try:
                cache.save(key, "preview", value)
                cache.read(key, "preview")
            except (OSError, ValueError, TypeError, KeyError, UnicodeError, RecursionError):
                _release_failure("local_release_preview_custody_failed", exit_code=2)
        interpretation = ("complete_read" if kind in {"capability", "preview"} else
                          "matched_committed_operation_history" if command is not None else
                          "strict_historical_read_without_saved_intent")
        _release_emit(value, status=response.status_code, interpretation=interpretation)
    finally:
        primary = sys.exc_info()[1]
        try:
            client.close()
        except Exception:
            if primary is None:
                _release_failure("release_transport_close_unavailable")
