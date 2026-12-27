"""Fixed unprivileged one-shot probe. Stdin is the already confirmed socket."""
import json
import os
import socket
import time


def _object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError
    return result


def healthy(sock):
    if os.geteuid() < 1000 or sock.getpeername()[0] != "127.0.0.1":
        return False
    deadline = time.monotonic() + 2
    sock.settimeout(2)
    sock.sendall(b"GET /api/v1/health HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n")
    raw = bytearray()
    while len(raw) <= 65536:
        sock.settimeout(max(0, deadline - time.monotonic()))
        part = sock.recv(4096)
        if not part:
            break
        raw.extend(part)
    head, _, body = bytes(raw).partition(b"\r\n\r\n")
    if len(raw) > 65536 or len(head) > 8192:
        return False
    status, *headers = head.lower().split(b"\r\n")
    if status != b"http/1.1 200 ok":
        return False
    fields = _object([line.split(b":", 1) for line in headers])
    if (b"transfer-encoding" in fields or fields[b"content-length"].strip() != str(len(body)).encode()
            or fields[b"content-type"].strip() != b"application/json"):
        return False
    data = json.loads(body, object_pairs_hook=_object)
    current, minimum = data["api_contract"]["current"], data["api_contract"]["min_client"]
    return (data["status"] == "ok" and type(current) is type(minimum) is int
            and minimum == 1 <= current and isinstance(data["active_runtime"], str)
            and bool(data["active_runtime"]))


if __name__ == "__main__":
    try:
        with socket.socket(fileno=0) as connection:
            raise SystemExit(0 if healthy(connection) else 1)
    except Exception:
        raise SystemExit(1) from None
