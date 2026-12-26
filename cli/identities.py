"""Human addressing and current presentation; proof/callback IDs never enter here."""
from __future__ import annotations

import re
import sys

import httpx

from cli._shared import _ok
from runtime.identities.naming_v2 import valid_agent_label

_LABEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", re.ASCII)
_CANONICAL_ID = re.compile(r"[a-z0-9_]{1,64}", re.ASCII)


def fail(message: str, *, code: int = 1):
    print(f"error: {message}", file=sys.stderr)
    raise SystemExit(code)


def validate_address(address: str | None, *, human_lookup: bool = False) -> None:
    if human_lookup and valid_agent_label(address):
        return
    if address is not None and (not isinstance(address, str) or (
            _LABEL.fullmatch(address) is None and not (address.isascii() and _CANONICAL_ID.fullmatch(address.lower())))):
        if human_lookup:
            fail("target must be a valid current name or permanent ID; use one argument for a name with spaces", code=2)
        fail("target must be a current ASCII name or permanent ID (1–64 characters, no spaces)", code=2)


def validate_rename(payload: object, *, founder: bool = False) -> dict:
    # Reject rather than discard any extra key, including actor binding keys.
    if not isinstance(payload, dict) or set(payload) != {"addressable_name", "expected_name_revision"}:
        fail("rename requires exactly addressable_name and expected_name_revision; no identity binding keys", code=2)
    label = payload["addressable_name"]
    revision = payload["expected_name_revision"]
    if founder:
        if not isinstance(label, str) or _LABEL.fullmatch(label) is None:
            fail("Founder's name must be 1–64 ASCII letters, digits, underscores or hyphens, starting with a letter or digit", code=2)
    elif not valid_agent_label(label):
        fail("name must be 1–64 Unicode characters, starting with a letter or number; attached marks, underscores, hyphens and internal spaces are allowed", code=2)
    if type(revision) is not int or revision <= 0:
        fail("expected_name_revision must be a positive integer", code=2)
    return payload


def identity_rows(client, slug: str) -> list[dict]:
    """Optional read-only presentation. A failed projection never gates ID reads."""
    try:
        response = client.get(f"/api/v1/orgs/{slug}/identities")
        if response.status_code != 200:
            return []
        body = response.json()
        rows = body.get("identities") if isinstance(body, dict) else None
        return rows if isinstance(rows, list) and all(isinstance(row, dict) for row in rows) else []
    except (httpx.RequestError, ValueError):
        return []


def labels(client, slug: str) -> dict[str, str]:
    return {row["canonical_id"]: f"{row['addressable_name']} · {row['canonical_id']}"
            for row in identity_rows(client, slug)
            if row.get("naming_status") == "ready" and row.get("addressable_name")
            and row.get("canonical_id")}


def display(names: dict[str, str], canonical_id: str | None) -> str:
    return names.get(canonical_id, canonical_id or "-")


def needs_text_delivery(body: str, recipients: list[str] | None = None) -> bool:
    from runtime.infrastructure.thread_mentions import scan_message_mentions

    return (any(not _LABEL.fullmatch(address) and not (
                address.isascii() and _CANONICAL_ID.fullmatch(address.lower()))
                for address in (raw.removeprefix("@") for raw in recipients or []))
            or any(mention.needs_compatible_receiver for mention in scan_message_mentions(body)))


def text_delivery_path(client, slug: str, body: str, *, recipients: list[str] | None = None,
                       thread_id: str | None = None, task_compose: str | None = None, agent: str | None = None,
                       file_operation: str | None = None, extra_operations: tuple[str, ...] = ()) -> str | None:
    """Choose the versioned receiver before any draft reaches the transport."""
    from urllib.parse import quote
    from uuid import UUID
    from runtime.infrastructure.thread_mentions import scan_message_mentions

    if not needs_text_delivery(body, recipients):
        return None
    mentions = scan_message_mentions(body)
    explicit = [address.removeprefix("@") for address in recipients or []]
    if any(not (valid_agent_label(address) or (
            address.isascii() and _CANONICAL_ID.fullmatch(address.lower()))) for address in explicit):
        fail("Not sent: invalid To address; use a current name or a permanent ID", code=2)

    action = "send" if thread_id else "compose"
    operation = f"compose-as-agent-{task_compose}" if task_compose else f"{action}-{file_operation or 'text'}"
    base = f"/api/v1/orgs/{slug}/naming-delivery/v1"
    try:
        response = client.get(f"{base}/identities", follow_redirects=False)
        response.raise_for_status()
        payload = response.json()
        capability = payload["naming_delivery"]
        generation = capability["generation"]
        operations = capability["operations"]
        if (type(capability["version"]) is not int or capability["version"] != 1
                or str(UUID(generation)) != generation or not isinstance(payload["identities"], list)
                or not isinstance(operations, list) or not {"resolve", operation, *extra_operations}.issubset(operations)):
            raise ValueError("invalid naming receiver")
    except (httpx.HTTPError, KeyError, TypeError, AttributeError, ValueError):
        fail("Not sent: compatible naming receiver unavailable; input retained")

    # One reply per original occurrence, in order. Malformed body syntax stays
    # for authoritative send validation so an observed former To wins.
    combined = explicit + [mention.address for mention in mentions if not mention.invalid]
    context = ({"context": "thread_recipient", "thread_id": thread_id}
               if agent and thread_id else {"context": "lookup"})
    roster: set[str] = set()
    ignored: list[str] = []
    targets: list[str] = []
    excluded_self = False
    warn = agent and not any(m.invalid for m in mentions)
    for start in range(0, len(combined), 128):
        chunk = combined[start:start + 128]
        try:
            preflight = client.post(
                f"{base}/{generation}/identities/resolve", follow_redirects=False,
                json={"addresses": chunk, **context},
            )
            preflight.raise_for_status()
            rows = preflight.json()["resolutions"]
            if ([row["address"] for row in rows] != chunk
                    or any(not isinstance(row.get("eligible"), bool) for row in rows)):
                raise ValueError("invalid naming reply")
        except (httpx.HTTPError, KeyError, TypeError, AttributeError, ValueError):
            fail("Not sent: naming preflight unavailable; input retained")
        for index, row in enumerate(rows, start):
            _former(row)
            if not warn:
                continue
            identity = row.get("identity") or {}
            target = identity.get("canonical_id")
            if index < len(explicit):
                # Preview canonical To without rewriting the submitted addresses.
                if target:
                    roster.add(target)
                continue
            if target == "founder":
                continue
            mention = mentions[index - len(explicit)]
            # Bound send checks membership in the versioned resolver.
            if target == agent:
                excluded_self = True
            elif (target and row["eligible"] and identity.get("lifecycle") == "active"
                  and (thread_id or target in roster)):
                if target not in targets:
                    targets.append(target)
            elif not mention.bracketed:
                ignored.append(mention.address)
    if warn:
        _warn_agent_audience(ignored, targets, excluded_self)
    receiver = f"{base}/{generation}/threads"
    if thread_id:
        return f"{receiver}/{quote(thread_id, safe='')}/send"
    return f"{receiver}/compose-as-agent" if task_compose else receiver


def require_text_for_brackets(body: str | None) -> None:
    from runtime.infrastructure.thread_mentions import scan_message_mentions

    if any(mention.bracketed for mention in scan_message_mentions(body)):
        fail("Not sent: bracketed mentions require compatible ordinary text delivery; input retained")


def naming_comparison(client, path: str, payload: dict, *, params: dict | None = None) -> tuple[str, list[str]]:
    from uuid import UUID

    try:
        response = client.post(f"{path}/preflight", json=payload, params=params, follow_redirects=False)
        response.raise_for_status()
        data = response.json()
        comparison = data["comparison"]
        recipients = data["recipients"]
        if (str(UUID(comparison)) != comparison or not isinstance(recipients, list)
                or any(not isinstance(value, str) for value in recipients)):
            raise ValueError("invalid naming comparison")
    except (httpx.HTTPError, KeyError, TypeError, AttributeError, ValueError):
        fail("Not sent: naming preflight refused or unavailable; input retained")
    return comparison, recipients


def post_text_delivery(client, path: str, payload: dict, *, comparison: str | None = None,
                       files=None, headers=None, params=None) -> httpx.Response:
    import json

    request_headers = dict(headers or {})
    if comparison:
        request_headers["X-HappyRanch-Naming-Comparison"] = comparison
    data = {"files": files, "data": {"body": json.dumps(payload)}} if files else {"json": payload}
    try:
        response = client.post(path, follow_redirects=False, headers=request_headers, params=params, **data)
    except httpx.RequestError:
        fail("Delivery unknown: the receiver did not acknowledge the send; input retained", code=5)
    if (response.status_code >= 500 and response.status_code != 503) or response.is_redirect:
        fail("Delivery unknown: the receiver did not acknowledge the send; input retained", code=5)
    if response.status_code >= 400:
        try:
            detail = response.json()["detail"]
            code = detail["code"]
        except (KeyError, TypeError, ValueError):
            fail("Delivery unknown: the receiver did not acknowledge the send; input retained", code=5)
        if ((response.status_code == 503 and code != "naming_unavailable")
                or (comparison and response.status_code == 409 and code == "naming_comparison_required")):
            fail("Delivery unknown: the receiver did not acknowledge the send; input retained", code=5)
        print(f"Not sent ({code}); input retained", file=sys.stderr)
    return response


def _resolutions(client, slug: str, addresses: list[str], *, context: str, thread_id=None, body_preflight=False):
    payload = {"addresses": addresses, "context": context}
    if thread_id is not None:
        payload["thread_id"] = thread_id
    try:
        response = client.post(f"/api/v1/orgs/{slug}/identities/resolve", json=payload)
    except httpx.RequestError:
        if body_preflight:
            raise
        return None
    if response.status_code in (404, 503):
        # 404 unknown_thread still belongs to the final action owner. This is
        # also compatible with a daemon lacking the optional naming surface.
        return None
    _ok(response)
    rows = response.json().get("resolutions")
    if not isinstance(rows, list) or len(rows) != len(addresses) or any(
            not isinstance(row, dict) or row.get("address") != address
            for row, address in zip(rows, addresses)):
        fail("invalid identity resolution response")
    return rows


def _former(row: dict) -> None:
    if row.get("status") == "former_name":
        identity = row.get("identity") or {}
        fail(f"former name {row['address']!r}; current name is {identity.get('addressable_name')!r} "
             f"(ID {identity.get('canonical_id')}); no target forwarded")


def resolve_targets(client, slug: str, addresses: list[str], *, context="lookup",
                    thread_id=None, kind=None, lifecycles=None, historical=False, human_lookup=False) -> list[str]:
    if not addresses:
        return []
    for address in addresses:
        validate_address(address, human_lookup=human_lookup)
    result = []
    for start in range(0, len(addresses), 128):
        chunk = addresses[start:start + 128]
        rows = _resolutions(client, slug, chunk, context=context, thread_id=thread_id)
        for index, address in enumerate(chunk):
            row = rows[index] if rows is not None else {"status": "naming_unavailable"}
            _former(row)
            status = row.get("status")
            if status == "resolved" and row.get("eligible"):
                identity = row.get("identity") or {}
                if (kind is not None and identity.get("kind") != kind) or (
                        lifecycles is not None and identity.get("lifecycle") not in lifecycles):
                    fail(f"ineligible target {address!r} for this action")
                result.append(identity["canonical_id"])
            elif _CANONICAL_ID.fullmatch(address) and (
                    status == "naming_unavailable" or historical and status == "unknown_identity"):
                # Existing ID admission/historical queries remain the owner’s
                # responsibility. No historical-record mining or label guess.
                result.append(address)
            else:
                fail(f"{status}: {address!r}; inspect `happyranch identities list`")
    return result


def agent_target(client, slug: str, address: str, *, lifecycles=None, historical=False,
                 human_lookup=False) -> str:
    return resolve_targets(client, slug, [address], kind="agent", lifecycles=lifecycles,
                           historical=historical, human_lookup=human_lookup)[0]


def preflight_body(
    client, slug: str, body: str | None, *, recipients: list[str] | None = None,
    thread_id: str | None = None, agent: str | None = None,
) -> list[str] | None:
    """Read-only whole-input preview before associated uploads, never authority.

    Founder writers reject unknown/ineligible intentions. Agent warnings describe
    conditional audience; the final existing binding/action validates authority.
    Literal-only bodies perform no body naming classification.
    """
    from difflib import get_close_matches
    from runtime.infrastructure.thread_mentions import parse_mentions
    validate_body(body)
    if recipients is not None:
        validate_recipients(recipients)
    tokens = parse_mentions(body)
    explicit = [a.removeprefix('@') for a in recipients or []]
    all_tokens = explicit + tokens if tokens else []
    all_rows: list[dict] = []
    known_ids: set[str] | None = None
    known_lifecycles: dict[str, str] = {}

    def known_body_id(address: str) -> bool:
        nonlocal known_ids
        if address.lower() == "founder":
            return True
        if known_ids is None:
            known_lifecycles.update({row["canonical_id"]: row["lifecycle"] for row in identity_rows(client, slug)
                                     if row.get("kind") == "agent" and isinstance(row.get("canonical_id"), str)
                                     and row.get("lifecycle") in ("active", "pending", "terminated")})
            known_ids = set(known_lifecycles)
        return address.lower() in known_ids

    unavailable: list[str] = []
    for start in range(0, len(all_tokens), 128):
        chunk = all_tokens[start:start + 128]
        try:
            rows = _resolutions(client, slug, chunk, context="lookup", body_preflight=True)
        except httpx.RequestError:
            rows = None
        for row in rows or []:
            _former(row)
        for index, address in enumerate(chunk):
            row = rows[index] if rows is not None else {"address": address, "status": "naming_unavailable"}
            all_rows.append(row)
            if row.get('status') == 'naming_unavailable' and not known_body_id(address):
                unavailable.append(address)
    if unavailable:
        fail("naming service is unavailable; current-name addressing cannot be checked; "
             "retry, or use a known permanent ID for the intended recipient")
    # Explicit To owns its existing404/native CLI target diagnostics. All
    # observed Former inputs above precede those and the new body diagnostic.
    resolved = resolve_recipients(client, slug, recipients) if recipients is not None else None
    roster = set(resolved or []) - {'@founder', 'founder'}
    if thread_id is not None and tokens:
        response = client.get(f"/api/v1/orgs/{slug}/threads/{thread_id}")
        if response.status_code != 200:
            return resolved  # final action preserves lifecycle/not-found errors
        roster = set(response.json().get('participants') or [])
    if agent:
        roster.add(agent)  # new agent compose implicitly includes its composer
    invalid: list[str] = []
    valid: list[str] = []
    self_only = False
    for token, row in zip(tokens, all_rows[len(explicit):]):
        identity = row.get('identity') or {}
        canonical_id = identity.get('canonical_id')
        if row.get('status') == 'naming_unavailable' and known_body_id(token):
            canonical_id = token.lower()
        if canonical_id == 'founder':
            continue
        elif canonical_id in roster and (identity.get('lifecycle') == 'active' or (row.get('status') == 'naming_unavailable' and known_lifecycles.get(canonical_id) == 'active')):
            if canonical_id == agent:
                self_only = True
            elif canonical_id not in valid:
                valid.append(canonical_id)
        else:
            invalid.append(token)
    if invalid and not agent:
        choices = sorted({value for row in identity_rows(client, slug)
                          if row.get('canonical_id') in roster and row.get('lifecycle') == 'active'
                          for value in (row.get('canonical_id'), row.get('addressable_name'))
                          if isinstance(value, str)})
        suggestions = get_close_matches(invalid[0], choices, n=3, cutoff=0.4)
        fail(f"invalid_body_mention: @{invalid[0]}; select an eligible recipient in To and use "
             f"their current name or permanent ID" + (f"; closest: {', '.join(suggestions)}" if suggestions else ""))
    if agent:
        _warn_agent_audience(invalid, valid, self_only)
    # Founder-only and quote-only require no extra informational lookup/warning.
    return resolved


def _warn_agent_audience(invalid: list[str], valid: list[str], excluded_self: bool) -> None:
    if invalid or excluded_self:
        ignored = ', '.join('@' + token[:64] + ('…' if len(token) > 64 else '') for token in invalid[:8]) or 'none'
        if excluded_self:
            ignored += ' (self is recognized and excluded)'
        audience = ("current-message canonical targets: " + ', '.join(valid) if valid else
                    "conditional fallback: recipients minus speaker outside an exchange; "
                    "inside an exchange, frozen cohort intersect recipients minus speaker (possibly empty)")
        print(f"warning: ignored body intentions: {ignored}; {audience}. "
              "Final binding, roster and exchange state are revalidated by the action. "
              "Independent prior due catch-up may wake others; pending_replies is not audience proof.", file=sys.stderr)


def filter_target(client, slug: str, address: str | None) -> str | None:
    if address is None:
        return None
    return resolve_targets(client, slug, [address], historical=True)[0]


def validate_recipients(addresses: list[str], *, human_lookup: bool = False) -> None:
    if not isinstance(addresses, list) or not addresses:
        fail("recipients must be a nonempty list of current names/permanent IDs", code=2)
    for address in addresses:
        if not isinstance(address, str):
            fail("recipient must be a string", code=2)
        validate_address(address[1:] if address.startswith("@") else address, human_lookup=human_lookup)


def resolve_recipients(client, slug: str, addresses: list[str]) -> list[str]:
    validate_recipients(addresses)
    tokens = [address[1:] if address.startswith("@") else address for address in addresses]
    ids = resolve_targets(client, slug, tokens, context="thread_recipient")
    # Preserve the established human literal, never a founder participant.
    return ["@founder" if target == "founder" else target for target in ids]


def validate_body(body: str | None) -> None:
    if body is not None and not isinstance(body, str):
        fail("body_markdown must be a string", code=2)


def validate_message_payload(payload: object, *, recipients: bool = False, human_lookup: bool = False) -> None:
    if not isinstance(payload, dict):
        fail("message payload must be a JSON object", code=2)
    validate_body(payload.get("body_markdown"))
    if recipients:
        validate_recipients(payload.get("recipients"), human_lookup=human_lookup)
