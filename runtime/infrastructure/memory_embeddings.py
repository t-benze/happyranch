"""One bounded embeddings exchange. No ambient credentials, proxy or HTTP client logs."""
from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from ipaddress import IPv4Address, IPv6Address, ip_address, ip_network
import json
import math
import re
import socket
import ssl

import certifi
import h11


TIMEOUT_SECONDS = 5
MAX_RESPONSE = 256 * 1024
MAX_WIDTH = 8192
OPENAI_WIDTHS = {"text-embedding-3-small": 1536, "text-embedding-3-large": 3072}
QWEN_HOSTS = {
    "beijing": "dashscope.aliyuncs.com",
    "singapore": "dashscope-intl.aliyuncs.com",
    "hong-kong": "cn-hongkong.dashscope.aliyuncs.com",
}


class EmbeddingError(Exception):
    """Only fixed categories cross the transport boundary."""

    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


@dataclass(frozen=True, repr=False)
class Destination:
    host: str
    authority: str
    port: int
    path: str
    model: str
    width: int | None


def destination(provider: str, model: str, *, region: str = "", base_url: str = "") -> Destination:
    width = None
    if provider == "openai":
        base_url = "https://api.openai.com/v1"
        width = OPENAI_WIDTHS[model]
    elif provider == "qwen":
        base_url = f"https://{QWEN_HOSTS[region]}/compatible-mode/v1"
        width = 1024
    elif provider != "custom":
        raise EmbeddingError("invalid_request")

    # Only unambiguous ASCII authorities and unescaped path segments. Never
    # reinterpret userinfo, relative segments, query data or a fragment.
    # Avoid urlsplit's process-wide cache of caller input.
    match = re.fullmatch(
        r"https://(\[[a-fA-F0-9:]+\]|[A-Za-z0-9.-]+)(?::([1-9][0-9]{0,4}))?"
        r"((?:/[A-Za-z0-9._~-]+)*/?)", base_url,
    )
    if not match:
        raise EmbeddingError("unsafe_destination")
    name, explicit_port, path = match.groups()
    host = name.strip("[]").lower()
    port = int(explicit_port or "443")
    authority = name.lower() + (f":{port}" if explicit_port else "")
    if (port > 65535 or len(host) > 253 or ("[" in name and ":" not in name)
            or any(part in (".", "..") for part in path.split("/"))):
        raise EmbeddingError("unsafe_destination")
    try:
        literal = ip_address(host)
    except ValueError:
        labels = host.split(".")
        if (len(labels) < 2 or not labels[-1][:1].isalpha()
                or labels[-1] in {"local", "localhost", "internal"}
                or not all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", s) for s in labels)):
            raise EmbeddingError("unsafe_destination") from None
    else:
        _require_public(literal)
    return Destination(host, authority, port, path.removesuffix("/") + "/embeddings", model, width)


def _require_public(address: IPv4Address | IPv6Address) -> None:
    if (not address.is_global or address.is_multicast or address.is_reserved
            or address == ip_address("168.63.129.16")):
        raise EmbeddingError("unsafe_destination")
    # Restrict IPv6 to global unicast, excluding transition tunnels, mapped
    # addresses and special allocations across supported Python versions.
    if isinstance(address, IPv6Address) and (
        address not in ip_network("2000::/3") or address in ip_network("2001::/23")
        or address in ip_network("2002::/16") or address in ip_network("3fff::/20")
    ):
        raise EmbeddingError("unsafe_destination")


def _resolve(target: Destination) -> str:
    answers = socket.getaddrinfo(target.host, target.port, type=socket.SOCK_STREAM)
    if not answers:
        raise EmbeddingError("connection_failed")
    for _, _, _, _, addr in answers:
        _require_public(ip_address(addr[0]))
    return str(ip_address(answers[0][4][0]))


def _tls() -> ssl.SSLContext:
    # PROTOCOL_TLS_CLIENT requires a verified chain and hostname. Load only
    # the packaged CA bundle, ignoring environment CA and key-log overrides.
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_verify_locations(cafile=certifi.where())
    return context


def _unique_object(pairs: list[tuple[str, object]]) -> dict:
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError
    return obj


def parse_json(body: bytearray) -> object:
    def invalid_constant(_: str):
        raise ValueError

    return json.loads(body.decode("utf-8"), object_pairs_hook=_unique_object, parse_constant=invalid_constant)


def _vector(body: bytearray, target: Destination) -> list[float]:
    result = parse_json(body)
    if not isinstance(result, dict) or result.get("model") != target.model or "error" in result:
        raise ValueError
    data = result.get("data")
    if not isinstance(data, list) or len(data) != 1 or not isinstance(data[0], dict):
        raise ValueError
    index = data[0].get("index")
    values = data[0].get("embedding")
    if (type(index) is not int or index != 0 or not isinstance(values, list)
            or not 1 <= len(values) <= MAX_WIDTH
            or (target.width is not None and len(values) != target.width)
            or not all(type(v) in (int, float) and math.isfinite(v) for v in values)):
        raise ValueError
    norm = math.hypot(*values)
    if not norm or not math.isfinite(norm):
        raise ValueError
    return values


def _check_response(response: h11.Response) -> None:
    status = response.status_code
    if status in (401, 403):
        raise EmbeddingError("invalid_key")
    if status in (402, 429):
        raise EmbeddingError("quota")
    if status in (408, 504):
        raise EmbeddingError("timeout")
    if status >= 500:
        raise EmbeddingError("service_unavailable")
    if status != 200:
        raise EmbeddingError("incompatible_service")
    for name, value in response.headers:
        if name == b"content-length" and int(value) > MAX_RESPONSE:
            raise ValueError
        if name == b"content-encoding" and value.lower() != b"identity":
            raise ValueError


async def _read(connection: h11.Connection, reader: asyncio.StreamReader) -> bytearray:
    body = bytearray()
    remaining = MAX_RESPONSE
    while True:
        event = connection.next_event()
        if event is h11.NEED_DATA:
            chunk = await reader.read(min(16384, remaining + 1))
            remaining -= len(chunk)
            if remaining < 0:
                raise ValueError
            connection.receive_data(chunk)
        elif isinstance(event, h11.Response):
            _check_response(event)
        elif isinstance(event, h11.Data):
            body.extend(event.data)
        elif isinstance(event, h11.EndOfMessage):
            return body
        else:
            raise ValueError


async def embed(target: Destination, api_key: str, text: str, *,
                dispatch: Callable[[Callable[[], None]], Awaitable[None]]) -> list[float]:
    """One bounded exchange, also cancellable by an earlier caller deadline."""
    async with asyncio.timeout(TIMEOUT_SECONDS):
        return await _exchange(target, api_key, text, dispatch=dispatch)


async def _exchange(target: Destination, api_key: str, text: str, *,
                    dispatch: Callable[[Callable[[], None]], Awaitable[None]]) -> list[float]:
    if not text or len(text) > 8192 or len(text.encode()) > 8192 or not 1 <= len(api_key) <= 4096:
        raise EmbeddingError("invalid_request")
    payload = json.dumps({"model": target.model, "input": text, "encoding_format": "float"}).encode()
    try:
        address = await asyncio.to_thread(_resolve, target)
        context = await asyncio.to_thread(_tls)
        reader, writer = await asyncio.open_connection(
            address, target.port, ssl=context, server_hostname=target.host,
            flags=socket.AI_NUMERICHOST, limit=16384,
        )
        try:
            peer = writer.get_extra_info("peername")
            if not peer or peer[:2] != (address, target.port):
                raise EmbeddingError("unsafe_destination")
            connection = h11.Connection(h11.CLIENT)
            headers = [
                ("Host", target.authority), ("Authorization", "Bearer " + api_key),
                ("Content-Type", "application/json"), ("Content-Length", str(len(payload))),
                ("Accept-Encoding", "identity"), ("Connection", "close"),
            ]
            # Construct the complete request before entering the caller's
            # commit boundary. Never hold its gates over drain or a response.
            request = b"".join((
                connection.send(h11.Request(method="POST", target=target.path, headers=headers)),
                connection.send(h11.Data(data=payload)),
                connection.send(h11.EndOfMessage()),
            ))
            await dispatch(lambda: writer.write(request))
            await writer.drain()
            body = await _read(connection, reader)
        finally:
            # Never leave a pooled socket or wait on an untrusted TLS close.
            writer.transport.abort()
        return await asyncio.to_thread(_vector, body, target)
    except ssl.SSLError:
        raise EmbeddingError("tls_error") from None
    except TimeoutError:
        raise EmbeddingError("timeout") from None
    except OSError:
        raise EmbeddingError("connection_failed") from None
    except (h11.ProtocolError, ValueError, OverflowError, RecursionError):
        raise EmbeddingError("incompatible_service") from None
