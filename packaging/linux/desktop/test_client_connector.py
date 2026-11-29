"""Linux client compatibility with the shipping connector; synthetic authority."""
from __future__ import annotations

from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import importlib.util
import io
from pathlib import Path
import socket
import sys
import threading
import time
import unittest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from runtime.remote_access.forwarding import HttpLoopbackForwarder, LoopbackTarget
from runtime.remote_access.httpd import BaseConnectorHandler, serve_decision
from runtime.remote_access.models import Decision, RemoteRequest

SPEC = importlib.util.spec_from_file_location("client_session", Path(__file__).with_name("client_session.py"))
client = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(client)


class ShippingConnectorTests(unittest.TestCase):
    def setUp(self) -> None:
        observed = self.observed = []

        class Upstream(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                self.send_response(200)  # Shipping daemon responses also add Server/Date.
                self.send_header("Content-Length", "2")
                self.end_headers()
                self.wfile.write(b"{}")

            def log_message(self, *args: object) -> None:
                pass

        upstream = self.server(Upstream)
        forwarder = HttpLoopbackForwarder(LoopbackTarget("127.0.0.1", upstream.server_port))

        class Connector(BaseConnectorHandler):
            def serve_request(self, request: RemoteRequest, now: datetime) -> None:
                observed.append(request)  # BaseConnectorHandler used the real parse_request.
                response = forwarder.forward_once("GET", "/api/v1/health", None, (), None,
                                                  "synthetic-daemon-authority")
                serve_decision(self, Decision(True, "", "", response=response))

        connector = self.server(Connector)

        def dial(deadline: float, acquire: object = None) -> socket.socket:
            stream = socket.create_connection(connector.server_address, timeout=max(0.01, deadline - time.monotonic()))
            if acquire is not None and not acquire(stream):
                stream.close(); raise client.ClientError("cancelled")
            return stream

        self.session = client.ClientSession(Path("/synthetic-unused-prefix"))
        self.session.dial = dial  # Test-side transport adapter, no shipped hook.
        self.session._bearer = "hrpin_1_" + "b" * 64
        self.addCleanup(self.session.stop)

    def server(self, handler: type[BaseHTTPRequestHandler]) -> ThreadingHTTPServer:
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        server.daemon_threads = False  # server_close also joins owned request workers.
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
        thread.start()

        def stop() -> None:
            server.shutdown()
            server.server_close()
            thread.join(3)
            self.assertFalse(thread.is_alive())

        self.addCleanup(stop)
        return server

    def call(self) -> object:
        call = client._runtime.RemoteCall(self.session.dial,self.session.release,self.session._credential)
        self.addCleanup(call.close)
        return call

    def test_health_with_shipping_connector_response(self) -> None:
        with self.session.dial(time.monotonic() + 3) as stream:
            wire = client.Wire(stream, time.monotonic() + 3)
            wire.send(b"GET /api/v1/health HTTP/1.1\r\nHost: home:443\r\nConnection: close\r\n\r\n")
            _, headers = wire.head(repeated=True)
            for name in (b"server", b"date"):
                self.assertEqual(wire.raw_head.lower().count(b"\r\n" + name + b":"), 2)
            wire.body(headers, lambda _: None, 8192)
        error = None
        try:
            self.session.health()
        except client.ClientError as exc:
            error = str(exc)
        self.assertIsNone(error, "native health must accept the shipping connector response")
        self.assertFalse(hasattr(self.session,"open_runtime"))

    def test_canonical_upload_with_shipping_connector_parser(self) -> None:
        for body in (b"",b"body\x00\xff",b"body"):
            with self.subTest(size=len(body)):
                response = self.call().send("POST","/upload",{
                    "Connection":"close, transfer-encoding, content-length",
                    "Transfer-Encoding":"chunked", "Expect":"100-continue"},body)
                self.assertEqual(response.status,200)
                while response.read1(): pass
                response.close()
                request = self.observed[-1]
                self.assertEqual(request.body,body or None)
                framing = [(h.name,h.value) for h in request.headers if h.name in {"content-length","transfer-encoding"}]
                self.assertEqual(framing,[("content-length",str(len(body)))])

    def test_invalid_structured_upload_never_reaches_connector(self) -> None:
        for method,target,headers in (("POST","//refused",{}),("POST","/refused",{"bad header":"x"}),
                                       ("POST","/refused",{"x":"bad\r\n"}),("POST\r\nGET","/refused",{})):
            with self.subTest(target=target), self.assertRaises(client.ClientError):
                self.call().send(method,target,headers,b"body")
        self.assertFalse(self.observed)

    def test_upload_limit_with_shipping_connector(self) -> None:
        body = b"x"*(64*1024*1024+1)
        for source in (body,io.BytesIO(body)):
            with self.subTest(streamed=not isinstance(source,bytes)), self.assertRaisesRegex(client.ClientError,"^bodyTooLarge$"):
                self.call().send("POST","/refused",{},source)
        self.assertFalse(self.observed,"oversized native payload must never reach the connector")


if __name__ == "__main__":
    unittest.main(verbosity=2)
