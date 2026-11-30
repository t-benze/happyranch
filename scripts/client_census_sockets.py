"""Independent process-owned socket observations for the manual client census."""
from __future__ import annotations

import os
from pathlib import Path
import platform
import re
import socket
import struct
import subprocess
import sys


def linux_process(path: Path) -> dict:
    fields = (path / "stat").read_text().rsplit(")", 1)[1].split()
    return {"ppid": int(fields[1]), "start": fields[19], "state": fields[0]}


def process_table() -> dict[int, dict]:
    if sys.platform == "linux":
        rows = {}
        for path in Path("/proc").iterdir():
            if not path.name.isdecimal():
                continue
            try:
                rows[int(path.name)] = linux_process(path)
            except FileNotFoundError:
                continue
        return rows
    result = subprocess.run(["/bin/ps", "-axo", "pid=,ppid=,lstart="], capture_output=True, text=True, timeout=10, check=True)
    return {int(p): {"ppid": int(parent), "start": start} for p, parent, start in
            (line.strip().split(None, 2) for line in result.stdout.splitlines())}


def descendants(root: int, table: dict[int, dict]) -> set[int]:
    if root not in table:
        raise RuntimeError("census root disappeared")
    owned = {root}
    while True:
        expanded = owned | {pid for pid, row in table.items() if row["ppid"] in owned}
        if expanded == owned:
            return owned
        owned = expanded


def endpoint(raw: str, ipv6: bool) -> str:
    address, port = raw.split(":")
    data = bytes.fromhex(address)
    data = b"".join(data[i:i+4][::-1] for i in range(0, 16, 4)) if ipv6 else data[::-1]
    ip = socket.inet_ntop(socket.AF_INET6 if ipv6 else socket.AF_INET, data)
    return f"[{ip}]:{int(port, 16)}" if ipv6 else f"{ip}:{int(port, 16)}"


def linux_sockets(pid: int, result: list[dict]) -> None:
    root = Path(f"/proc/{pid}")
    owned: dict[str, list[str]] = {}
    for fd in (root / "fd").iterdir():
        try:
            target = os.readlink(fd)
        except FileNotFoundError:
            continue
        if target.startswith("socket:["):
            owned.setdefault(target[8:-1], []).append(fd.name)
    for family in ("tcp", "tcp6", "udp", "udp6", "unix"):
        for line in (root / "net" / family).read_text().splitlines()[1:]:
            fields = line.split()
            inode = fields[6] if family == "unix" else fields[9]
            if inode not in owned:
                continue
            row = dict(pid=pid, fds=owned[inode], inode=inode, family=family)
            if family == "unix":
                row.update(local=fields[7] if len(fields) > 7 else "", state=fields[5],
                           listener=bool(int(fields[3], 16) & 0x10000) and fields[5] == "01")
            else:
                row.update(local=endpoint(fields[1], family.endswith("6")),
                           remote=endpoint(fields[2], family.endswith("6")), state=fields[3],
                           listener=family.startswith("tcp") and fields[3] == "0A")
            result.append(row)


def darwin_unix_info(pid: int, fd: str) -> dict:
    """Read kernel socket roles; unsupported ABIs and failed queries stay unresolved."""
    import ctypes

    evidence = dict(source="libproc/PROC_PIDFDSOCKETINFO", resolved=False)
    # XNU bsd/sys/proc_info.h: LP64 socket_fdinfo is 792 bytes on both
    # supported Darwin architectures. Never load Darwin's library on Linux.
    if (sys.platform != "darwin" or platform.machine() not in ("arm64", "x86_64")
            or sys.byteorder != "little" or ctypes.sizeof(ctypes.c_void_p) != 8):
        return dict(evidence, error="unsupported Darwin socket ABI")
    if not fd.isdecimal() or not 0 <= int(fd) <= 0x7fffffff:
        return dict(evidence, error="unresolved descriptor")
    try:
        library = ctypes.CDLL("/usr/lib/libproc.dylib", use_errno=True)
        query = library.proc_pidfdinfo
        query.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_void_p, ctypes.c_int]
        query.restype = ctypes.c_int
        buffer = ctypes.create_string_buffer(792)
        ctypes.set_errno(0)
        size = query(pid, int(fd), 3, buffer, len(buffer))
        if size != len(buffer):
            return dict(evidence, error="incomplete socket_fdinfo", bytes_returned=size, errno=ctypes.get_errno())
    except (OSError, AttributeError, ValueError, OverflowError) as error:
        return dict(evidence, error=type(error).__name__)
    # Fixed-width ABI offsets, including proc_fileinfo (24) and vinfo_stat
    # (136). soi_proto starts at 264; un_sockinfo has two uint64 handles and
    # two SOCK_MAXADDRLEN (255) address unions. Keep the full bound union:
    # a pathname such as ->0x1234 must never be mistaken for no bound name.
    data = buffer.raw
    return dict(evidence, resolved=True, family=struct.unpack_from("<i", data, 184)[0],
                options=struct.unpack_from("<H", data, 188)[0],
                state=struct.unpack_from("<H", data, 192)[0],
                kind=struct.unpack_from("<i", data, 256)[0],
                conn_so=hex(struct.unpack_from("<Q", data, 264)[0]),
                conn_pcb=hex(struct.unpack_from("<Q", data, 272)[0]),
                bound_addr_hex=data[280:535].hex())


def darwin_sockets(pids: set[int]) -> tuple[list[dict], dict]:
    # -Ts exposes TCP state; Darwin may omit all T fields for Unix sockets.
    # Retain the unabridged selected-PID lsof fields as native evidence.
    commands, output = [], []
    # Separate selectors: -a -i -U would intersect disjoint socket families.
    for selector in ("-i", "-U"):
        argv = ["/usr/sbin/lsof", "-nP", "-a", "-p", ",".join(map(str, sorted(pids))), selector, "-Tfs", "-FpfntPT"]
        proc = subprocess.run(argv, capture_output=True, text=True, timeout=15)
        commands.append(dict(argv=argv, exit_code=proc.returncode, stdout=proc.stdout, stderr=proc.stderr))
        if proc.returncode not in (0, 1) or proc.stderr:
            raise RuntimeError("native lsof observation failed")
        output.extend(proc.stdout.splitlines())
    rows, current, pid = [], None, None
    for field in output:
        if not field:
            continue
        if field[0] == "p":
            pid = int(field[1:])
        elif field[0] == "f":
            current = {"pid": pid, "fd": field[1:], "flags": []}
            rows.append(current)
        elif current is not None:
            if field[0] == "T":
                current["flags"].append(field[1:])
            else:
                current[field[0]] = field[1:]
    result = []
    for row in rows:
        if row.get("t") not in ("IPv4", "IPv6", "unix"):
            continue
        protocol = row.get("P", "unix").lower()
        state = next((flag[3:] for flag in row["flags"] if flag.startswith("ST=")), "")
        listener = state == "LISTEN" or any("ACCEPTCONN" in flag for flag in row["flags"])
        name = row.get("n", "")
        remote = name.split("->", 1)[1] if "->" in name else ""
        kernel = {}
        if row["t"] == "unix":
            # NAME is ambiguous: even the whole ->0x... can be a bound path.
            # Exclude only an independently proven unnamed connected socket.
            kernel = darwin_unix_info(row["pid"], row["fd"])
            peer = re.fullmatch(r"->0x([0-9a-fA-F]+)", name)
            connected = (kernel["resolved"] and kernel["family"] == 1 and kernel["kind"] == 3
                         and not kernel["options"] & 0x0002  # Darwin SO_ACCEPTCONN
                         and kernel["state"] & 0x0002  # SOI_S_ISCONNECTED
                         and not kernel["state"] & 0x200c  # connecting/disconnecting/disconnected
                         and int(kernel["conn_so"], 16) != 0
                         and peer and int(peer[1], 16) != 0
                         and int(kernel["conn_pcb"], 16) == int(peer[1], 16)
                         and not any(bytes.fromhex(kernel["bound_addr_hex"])))
            listener = listener or not connected
        result.append(dict(pid=row["pid"], fd=row["fd"], family=protocol, local=name.split("->", 1)[0],
                           remote=remote, state=state, listener=listener, flags=row["flags"],
                           **({"unix_kernel": kernel} if row["t"] == "unix" else {})))
    return result, dict(commands=commands)


def snapshot(root: int, known: dict[int, dict]) -> dict:
    before = process_table()
    pids = descendants(root, before)
    # A descendant that escaped/reparented is still ours; never lose it at exit.
    for pid, row in known.items():
        if pid in before and before[pid]["start"] == row["start"]:
            pids.add(pid)
    known.update({pid: before[pid] for pid in pids})
    terminal = {}
    if sys.platform == "linux":
        sockets = []
        for pid in sorted(pids):
            try:
                # Append while reading so an exit in a later table cannot
                # discard a listener already observed in an earlier table.
                linux_sockets(pid, sockets)
            except (FileNotFoundError, ProcessLookupError, PermissionError):
                # Refused shipping launches can exit while the adapter is
                # paused. Linux denies /proc/<zombie>/fd after releasing its
                # descriptors. Require positive exit evidence; an unreadable
                # live owner or a reused PID must still fail the census.
                try:
                    current = linux_process(Path(f"/proc/{pid}"))
                except (FileNotFoundError, ProcessLookupError):
                    terminal[str(pid)] = dict(before[pid], exit_observation="proc entry disappeared")
                else:
                    if current["start"] != before[pid]["start"] or current["state"] not in ("Z", "X"):
                        raise
                    terminal[str(pid)] = dict(current, exit_observation="terminal state; descriptors released")
        raw = None
    else:
        sockets, raw = darwin_sockets(pids)
    after = process_table()
    exited = {}
    for pid in pids:
        current = after.get(pid)
        if current is None:
            exited[str(pid)] = before[pid]
        elif (current["start"], current["ppid"]) != (before[pid]["start"], before[pid]["ppid"]):
            raise RuntimeError("process identity changed during paused census")
        elif str(pid) in terminal and current.get("state") not in ("Z", "X"):
            raise RuntimeError("terminal process identity changed during paused census")
    if descendants(root, after) - pids:
        raise RuntimeError("process tree grew during paused census")
    return dict(root=root, processes={str(pid): before[pid] for pid in sorted(pids)},
                terminal_processes=terminal, exited_during_sample=exited,
                listeners=[row for row in sockets if row["listener"]],
                established_tcp=[row for row in sockets if row["family"].startswith("tcp") and row["state"] in ("01", "ESTABLISHED")],
                udp=[row for row in sockets if row["family"].startswith("udp")], sockets=sockets, lsof=raw)


def check_clean(row: dict, upstream: str | None) -> None:
    if row["listeners"]:
        raise RuntimeError("PRODUCT DEFECT: client tree owns a TCP or Unix listener")
    for connection in row["established_tcp"]:
        if connection["remote"] != upstream:
            raise RuntimeError("client tree established TCP to an undeclared endpoint")


def check_oracle(row: dict, abstract: bool) -> None:
    listeners = row["listeners"]
    assert any(item["family"].startswith("tcp") for item in listeners), "oracle missed TCP"
    assert any(item["family"] == "unix" and item["local"].startswith("/") for item in listeners), "oracle missed filesystem Unix"
    if abstract:
        assert any(item["family"] == "unix" and item["local"].startswith("@") for item in listeners), "oracle missed abstract Unix"
