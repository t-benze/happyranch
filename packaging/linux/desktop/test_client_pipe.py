"""Inherited-pipe stream behavior using the existing executable peer fixture."""
from __future__ import annotations

import os
import signal
import threading
import time
import unittest

import test_client as fixtures

client = fixtures.client


class PipeTests(unittest.TestCase):
    setUp = fixtures.ClientTests.setUp
    joined = fixtures.ClientTests.joined
    paired = fixtures.ClientTests.paired
    requests = fixtures.ClientTests.requests
    call = fixtures.ClientTests.call

    def test_binary_credit_isolation_and_stream_limit(self) -> None:
        self.paired()
        body = bytes(range(256)) * 1024
        (self.prefix / "reply").write_bytes(b"HTTP/1.1 200 OK\r\nContent-Length: " + str(len(body)).encode() + b"\r\n\r\n" + body)
        response = self.call("GET", "/large")
        # Leave this body unread while a sibling completes independently.
        (self.prefix / "reply").unlink()
        self.session.health()
        received = bytearray()
        while chunk := response.read1(997):
            received.extend(chunk)
        self.assertEqual(received, body)
        response.close()
        quiet = [self.call("GET", "/hold") for _ in range(32)]
        with self.assertRaises(client.ClientError):
            self.session.dial(time.monotonic() + 1)
        quiet.pop().close()
        self.session.health()
        for response in quiet:
            response.close()
        self.assertFalse(self.session._streams)

    def test_response_bounds_and_framing_close_owned_stream(self) -> None:
        self.paired()
        for raw in (b"Content-Length: 134217729\r\n\r\n",
                    b"Transfer-Encoding: chunked\r\n\r\n8000001\r\n",
                    b"Transfer-Encoding: chunked\r\n\r\n0\r\nX-Trailer: denied\r\n\r\n",
                    b"Content-Length: 0\r\nTransfer-Encoding: chunked\r\n\r\n",
                    b"Content-Type: text/plain\r\nContent-Type: text/event-stream\r\n\r\n"):
            (self.prefix / "reply").write_bytes(b"HTTP/1.1 200 OK\r\n"+raw)
            with self.subTest(raw=raw), self.assertRaisesRegex(client.ClientError,"^protocol$"):
                if raw.startswith(b"Content-Length: 134217729"):
                    self.call("GET","/bounds")
                else:
                    response = self.call("GET","/bounds")
                    response.read1()
            self.assertFalse(self.session._streams)

    def test_transport_failure_cannot_become_successful_eof(self) -> None:
        self.paired()
        (self.prefix / "fail-close").touch()
        (self.prefix / "reply").write_bytes(b"HTTP/1.1 200 OK\r\n\r\npartial")
        response = self.call("GET", "/lost")
        with self.assertRaises(OSError):
            while response.read1():
                pass
        self.assertFalse(self.session._streams)

    def test_pending_open_abort_keeps_sibling_and_owner(self) -> None:
        (self.prefix / "mode").write_text("hang-open")
        self.joined()
        acquired = threading.Event()
        held, errors = [], []

        def acquire(stream: object) -> bool:
            held.append(stream)
            acquired.set()
            return True

        def dial() -> None:
            try:
                self.session.dial(time.monotonic() + 5, acquire)
            except client.ClientError as error:
                errors.append(str(error))

        worker = threading.Thread(target=dial)
        worker.start()
        self.assertTrue(acquired.wait(1))
        self.session.release(held[0])
        worker.join(1)
        self.assertFalse(worker.is_alive())
        self.assertEqual(errors, ["peerUnavailable"])
        # Native pairing on a sibling still works after cancelling the first open.
        self.session.pair()
        self.assertFalse(self.session.complete())
        self.assertTrue(self.session.complete())
        self.session.health()

    def test_saved_updates_and_quiet_stream_share_one_reader(self) -> None:
        self.session.join(self.invite, save_intent=True)
        self.session.pair()
        self.session.complete()
        self.session.complete()
        before = self.session.saved_record()
        response = self.call("GET", "/hold")
        ended = threading.Event()
        reader = threading.Thread(target=lambda: (response.read1(), ended.set()))
        reader.start()
        os.kill(self.session._process.pid, signal.SIGUSR1)
        deadline = time.monotonic() + 2
        while self.session.saved_record().network_state == before.network_state and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertNotEqual(self.session.saved_record().network_state, before.network_state)
        self.session.health()
        self.assertFalse(ended.is_set(), "quiet SSE must remain open")
        sid = response.socket.sid
        response.close()
        self.assertTrue(ended.wait(1), "abort must wake the same owned remote stream")
        reader.join(1)
        deadline = time.monotonic()+1
        closed = self.prefix / "closed-streams"
        while time.monotonic()<deadline and (not closed.exists() or str(sid) not in closed.read_text().splitlines()):
            time.sleep(0.01)
        self.assertIn(str(sid),closed.read_text().splitlines(),"abort must reach the helper's remote owner")
        self.assertFalse(self.session._streams)


if __name__ == "__main__":
    unittest.main(verbosity=2)
