"""One private, non-serving transfer from the installed helper to PID 1's worker."""
from __future__ import annotations

import array
import hashlib
import importlib.util
import json
import os
from contextlib import ExitStack, closing
from pathlib import Path
import select
import socket
import struct
import sys
import threading
import time
from types import ModuleType
from typing import Callable

HERE = Path(__file__).parent
PREFIX = HERE.parent.parent
ADDRESS = b'\0happyranch-source-proof-v1'
FRAME = struct.Struct('!32s32s16sd')  # running build, observations, operation, original expiry


def _load(name: str, path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location('happyranch_fixed_' + name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


if __name__ == '__main__':
    sys.dont_write_bytecode = True
    with (PREFIX / 'source-home-manifest.json').open('rb') as stream:
        _boot_build = hashlib.sha256(stream.read((4 << 20) + 1)).digest()
if 'happyranch_fixed_source_record' not in sys.modules:
    _load('source_record', HERE / 'source_record.py')
if 'inventory' not in globals():  # Standalone PID 1 entry, outside the helper snapshot.
    inventory = _load('source_inventory', HERE / 'source_inventory.py')
    proof = _load('source_proof', PREFIX / 'bin/source_proof.py')
require = proof.require
HELPER, WATCHER = inventory.HELPER, inventory.WATCHER


def build() -> bytes:
    return hashlib.sha256(inventory._file(PREFIX / inventory.MANIFEST)).digest()


def backend(pinned: bytes) -> ModuleType:
    """Only a complete, manifest-bound installed consumer can receive a launch.

    No such activation backend is in this package. An extra file on disk,
    a release backend, or a successful health probe cannot enable it.
    """
    manifest = inventory._file(PREFIX / inventory.MANIFEST)
    require(hashlib.sha256(manifest).digest() == pinned)
    name = 'source_activation.py'
    mode, digest = json.loads(manifest)['members'][inventory.SIBLINGS + name]
    require(mode == 0o644 and inventory._file(HERE / name, mode=mode, digest='sha256') == digest)
    consumer = _load('source_activation', HERE / name)
    require(callable(consumer.preflight) and callable(consumer.hold))
    return consumer


def _peer(stream: socket.socket, unit: str, stack: ExitStack) -> tuple[int, Callable]:
    pid, uid, _ = struct.unpack('3i', stream.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
    require(uid == 0 and pid > 1)
    _, live, _ = proof._pin(stack, pid, uid)
    inventory.running_unit(unit, pid)
    live()
    return pid, live


def transfer(arm: proof.Arm, pinned: bytes, operation: bytes,
             recheck: Callable, commit: Callable) -> None:
    # Bind before starting the single fixed unit. A squatter causes refusal.
    with ExitStack() as stack:
        server = stack.enter_context(socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET))
        server.settimeout(5)
        server.bind(ADDRESS)
        server.listen(1)
        arm.resolve()
        inventory._query('/usr/bin/systemctl', '--system', '--no-ask-password', 'start', WATCHER)
        peer = stack.enter_context(server.accept()[0])
        server.close()
        peer.settimeout(10)
        pid, live = _peer(peer, WATCHER, stack)
        recheck(pid)
        live()
        frame = FRAME.pack(pinned, arm.evidence(), operation, arm._deadline)
        fds = array.array('i', [arm._channel.fileno(), arm._pidfd])
        require(peer.sendmsg([frame], [(socket.SOL_SOCKET, socket.SCM_RIGHTS, fds)]) == len(frame))
        # Exactly one reader at a time on the shared daemon channel. The
        # receiver has independently pinned and challenged it before ACK.
        require(peer.recv(18) == b'A' + operation)
        recheck(pid)
        live()
        peer.setblocking(False)
        commit(peer, operation)
        peer.settimeout(5)
        require(peer.recv(18) == b'T' + operation)
        live()


def _receive(peer: socket.socket, pinned: bytes, live: Callable,
             exit_evidence: proof.Lifetime.ExitEvidence) -> tuple[proof.Lifetime, bytes] | None:
    fds = array.array('i')
    frame, ancillary, flags, _ = peer.recvmsg(FRAME.size, socket.CMSG_SPACE(2 * fds.itemsize),
                                              socket.MSG_CMSG_CLOEXEC)
    try:
        for level, kind, data in ancillary:
            if (level, kind) == (socket.SOL_SOCKET, socket.SCM_RIGHTS):
                fds.frombytes(data)
        if not frame and not ancillary and not flags & (socket.MSG_TRUNC | socket.MSG_CTRUNC):
            live()
            return None
        require(len(fds) == 2 and len(ancillary) == 1 and not flags & (socket.MSG_TRUNC | socket.MSG_CTRUNC))
        build_id, evidence, operation, expires = FRAME.unpack(frame)
        require(build_id == pinned == build() and time.monotonic() < expires)
        live()
        channel = socket.socket(fileno=fds[0])
        pidfd = fds[1]
        del fds[:]
    finally:
        for fd in fds:
            os.close(fd)
    owner = None
    try:
        owner = proof.Lifetime(channel, pidfd, evidence, exit_evidence)
        require(time.monotonic() < expires)
        peer.sendall(b'A' + operation)
        # Only a live, authenticated helper can withdraw an uncommitted
        # offer cleanly. Malformed packets and timeouts remain failures.
        packet = peer.recv(18)
        if not packet:
            owner.close()
            live()
            return None
        require(packet == b'C' + operation and time.monotonic() < expires)
        # The daemon can withdraw during manifest I/O. Revalidate serving
        # last, then check the original lease and send without waiting.
        require(pinned == build() and time.monotonic() < expires)
        peer.setblocking(False)
        owner.resolve()
        require(time.monotonic() < expires)
        peer.sendall(b'T' + operation)
        return owner, operation
    except BaseException:
        if owner is not None:
            owner.close()
        if exit_evidence.withdrawn:
            # A concurrent expiry or changed build still fails the unit.
            peer.close()
            require(pinned == build() and time.monotonic() < expires)
        raise


def watch() -> None:
    require(os.geteuid() == 0 and os.getppid() == 1 and sys.flags.isolated and len(sys.argv) == 1)
    pinned = build()
    require(pinned == _boot_build)
    failed = threading.Event()
    with closing(proof.Lifetime.ExitEvidence()) as exit_evidence:
        try:
            _watch(pinned, exit_evidence, failed)
        except proof.SourceRefused:
            # Both proof and peer are closed before waiting, so the helper
            # can settle and release admission even during a long drain.
            require(exit_evidence.withdrawn and exit_evidence.fd is not None)
            require(select.select([exit_evidence.fd], [], [], 60)[0] and not failed.is_set())


def _watch(pinned: bytes, exit_evidence: proof.Lifetime.ExitEvidence, failed: threading.Event) -> None:
    with ExitStack() as stack:
        peer = stack.enter_context(socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET))
        peer.settimeout(30)
        peer.connect(ADDRESS)
        _, live = _peer(peer, HELPER, stack)
        inventory.running_unit(WATCHER, os.getpid())
        consumer = backend(pinned)
        received = _receive(peer, pinned, live, exit_evidence)
        if received is None:
            return
        owner, operation = received
    try:
        # No listening socket, replay, restart recovery or generic verifier
        # protocol. Only the fixed in-process consumer can use this proof.
        def hold() -> None:
            try:
                consumer.hold(owner, operation)
            except BaseException:
                failed.set()

        worker = threading.Thread(target=hold, daemon=True)
        worker.start()
        while worker.is_alive():
            worker.join(0.25)
            owner.resolve()
        require(not failed.is_set())
    finally:
        owner.close()


def main() -> None:
    try:
        watch()
    except Exception:
        raise SystemExit(1) from None


if __name__ == '__main__':
    main()
