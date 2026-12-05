"""Standalone GTK/WebKit smoke using a synthetic HTTP runtime, never a daemon."""
from __future__ import annotations

from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path
import hashlib
import errno
import io
import importlib.util
import json
import logging
import os
import tempfile
import threading
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("WebKit2", "4.1")
from gi.repository import Gdk, Gio, GLib, Gtk

import client_ui as client_owner
import host_bridge as connection_owner
from client_ui import ClientUI
from test_client_model import Session
from test_connection_cli import Bus as LifecycleBus

INVITE = "hrinvite2:synthetic_bridge_invite_canary"


class HostBus(LifecycleBus):
    """Test-side system-bus stub; production keeps its fixed system address."""
    def __init__(self):
        super().__init__()
        device = {"label": "Synthetic &amp; device", "fingerprint": "a" * 24,
                  "comparison_phrase": "synthetic comparison"}
        self.snapshot = dict(phase="ready", ready=True, devices=[device], pending=device, selected=device)
        self.calls, self.held = [], []
        self.error = self.status_error = None
        self.ack = None
        self.hold = False
        self.closed = False

    def is_closed(self):
        return self.closed

    def close(self, *_args):
        self.closed = True

    def call(self, name, path, interface, method, args, result_type, flags, timeout, cancel, callback, data):
        self.calls.append((name, path, interface, method, args, result_type.dup_string(), flags, timeout))
        error = self.status_error if method == "Status" else self.error
        result = Gio.DBusError.new_for_dbus_error(error, "synthetic-secret-canary") if error else None
        raw = json.dumps(self.snapshot) if method in ("Status", "NextDevice") else (
            self.ack if self.ack is not None else
            json.dumps(dict(result="complete", invite=INVITE, expires_at=int(time.time()) + 200))
            if method == "IssueInvite" else '"accepted"' if method in ("Enable", "Disable") else '"ok"')
        if method in ("ApprovePending", "RejectPending", "RevokeSelected") and not error:
            # Only a later Status may communicate this state to the web.
            self.snapshot = {**self.snapshot, "phase": "paused", "ready": False}
        deliver = lambda: (callback(self, (raw, result), data), False)[1]
        if self.hold:
            self.held.append(deliver)
        else:
            GLib.idle_add(deliver)

    def call_finish(self, result):
        raw, error = result
        if error:
            raise error
        return GLib.Variant("(s)", (raw,))

    def send_message_with_reply(self, message: object, flags: object, timeout: int,
                                cancel: object, callback: object, data: object) -> int:
        serial = self.next_serial
        self.next_serial += 1
        message.set_serial(serial)
        def reply(_bus: object, result: tuple, _data: object) -> None:
            raw, error = result
            incoming = (message.new_method_error_literal(Gio.DBusError.get_remote_error(error), "synthetic")
                        if error else message.new_method_reply())
            incoming.set_sender(self.reply_owner)
            incoming.set_destination(self.get_unique_name())
            if not error:
                incoming.set_body(GLib.Variant("(s)", (raw,)))
            self.incoming(incoming)
            callback(self, incoming, data)
        self.call(message.get_destination(), message.get_path(), message.get_interface(), message.get_member(),
                  None, GLib.VariantType.new("(s)"), Gio.DBusCallFlags.ALLOW_INTERACTIVE_AUTHORIZATION,
                  timeout, cancel, reply, data)
        return serial


class NativeHostTests(unittest.TestCase):
    """Real admission/transport/projection without requiring a display server.

    Only the native invite display sink and the external D-Bus peer are doubles;
    GTKTests below exercises the actual widgets and complete web facade.
    """

    def setUp(self) -> None:
        self.bus, self.outcomes, self.displayed, self.events = HostBus(), [], [], []
        self.window = connection_owner.HostBridge.__new__(connection_owner.HostBridge)
        window = self.window
        window.Gio, window.GLib = Gio, GLib
        window.connection, window.cancellable = self.bus, Gio.Cancellable()
        window.protocol = connection_owner._contract.Protocol(Path(__file__).parents[3] / "protocol/native-connection-bridge.v1.json")
        window.busy, window.closed, window.active, window.generation = False, False, True, 1
        window.client_document = object()
        window.client = SimpleNamespace(prompt=None, model=SimpleNamespace(
            confirming_target=False, host_prompt_document=None))
        window.host_status_waiters = None
        window.host_subscribed, window.host_event_pending, window.host_sequence = True, False, 0
        window.view = SimpleNamespace(get_uri=lambda: "happyranch-app://app/",
            call_async_javascript_function=lambda *args: self.events.append(args[2].unpack()["raw"]))
        window.window = SimpleNamespace(get_display=lambda: SimpleNamespace(is_closed=lambda: False))
        window.show_invite = lambda *args: self.displayed.append(args)
        window.operation_owner = window.cancel_request = None
        window.host_timer, window.host_snapshot = None, None
        window.host_epoch = 0
        window.enable_subscribers, window.enable_owner, window.enable_observer = {}, None, None
        generation = window.generation
        current = lambda: window.active and not window.closed and window.generation == generation
        subscriber = dict(current=current, visible=lambda: True, emit=self.events.append, window=window.window)
        window.subscribers = {window.client_document: subscriber}
        request = window.host_request
        def host_request(method, finish):
            generation = window.generation
            def current():
                return window.active and not window.closed and generation == window.generation
            request(method, lambda *args: finish(*args) if current() else None,
                    owner=window.client_document, current=current, window=window.window)
        window.host_request = host_request


    def drain(self) -> None:
        context = GLib.MainContext.default()
        while context.pending():
            context.iteration(False)

    def request(self, method: str) -> tuple:
        self.outcomes.clear()
        self.window.host_request(method, lambda *args: self.outcomes.append(args))
        self.drain()
        self.assertEqual(len(self.outcomes), 1)
        return self.outcomes[0]

    def test_lifecycle_mapping_admission_and_observation(self) -> None:
        for command, method, timeout in (("host.enable", "Enable", 122000),
                                         ("host.turnOff", "Disable", 302000),
                                         ("host.createInvite", "IssueInvite", 122000)):
            with self.subTest(command=command):
                self.bus.calls.clear()
                self.assertEqual(connection_owner._contract.HOST_METHODS[command], method)
                result, = self.request(method)
                self.window.protocol.result(command, result)
                call, = self.bus.calls
                self.assertEqual(call, ("ai.happyranch.RemoteAccess1", "/ai/happyranch/RemoteAccess1",
                    "ai.happyranch.RemoteAccess1", method, None, "(s)",
                    Gio.DBusCallFlags.ALLOW_INTERACTIVE_AUTHORIZATION, timeout))
                if method == "Enable":
                    observer = self.window.enable_observer
                    self.assertEqual(observer.deadline - observer.started, 482)
                    self.assertEqual(observer.cutoff - observer.started, 480)
                self.assertFalse(self.bus.closed)
                if method != "IssueInvite":
                    self.assertEqual(result, dict(effect="unknown", hostDenial="unknown", hostCleanup="unknown",
                        localCleanup="notApplicable", networkCleanup="unknown", inviteState="unknown",
                        expiresAt=None, host=None, client=None))
                    self.assertEqual(self.events, [])  # accepted never fabricates an observation.
                else:
                    self.assertEqual((result["inviteState"], result["host"], result["client"]), ("issued", None, None))
                    self.assertIsInstance(result["expiresAt"], str)
        self.assertEqual(self.request("Status")[0]["setup"], "ready")
        self.assertEqual(json.loads(self.events[-1])["snapshot"]["setup"], "ready")
        for method in ("ReplaceFailed", "CancelInvite", "RecoverInvite", "RetryPolicyRenewal", "RefreshHomeAddress"):
            calls = list(self.bus.calls)
            self.assertEqual(self.request(method), (None, "unavailable"))
            self.assertEqual(self.bus.calls, calls)

    def test_lifecycle_denial_loss_late_and_document_fence(self) -> None:
        for method in ("Enable", "Disable", "IssueInvite"):
            for remote, code, effect in (
                    ("ai.happyranch.RemoteAccess1.Error.denied", "permissionDenied", "none"),
                    ("org.freedesktop.DBus.Error.NoReply", "outcomeUnknown", "unknown"),
                    ("org.freedesktop.DBus.Error.Timeout", "outcomeUnknown", "unknown"),
                    ("org.freedesktop.DBus.Error.Cancelled", "outcomeUnknown", "unknown")):
                with self.subTest(method=method, remote=remote):
                    self.bus.error, self.bus.calls = remote, []
                    result = self.request(method)
                    self.assertEqual(result, (None, code) if effect == "none" else (None, code, effect))
                    self.assertEqual([call[3] for call in self.bus.calls], [method])
                    self.assertEqual(self.displayed, [])
            self.bus.error, self.bus.calls, self.bus.hold = None, [], True
            with patch.object(connection_owner._contract.time, "monotonic", return_value=0):
                self.window.host_request(method, lambda *args: self.outcomes.append(args))
            self.outcomes.clear()
            with patch.object(connection_owner._contract.time, "monotonic", return_value=1000):
                self.bus.held.pop()()
            self.assertEqual(self.outcomes, [(None, "outcomeUnknown", "unknown")])
            self.assertEqual(len(self.bus.calls), 1)
            self.outcomes.clear()
            self.bus.calls.clear()
            self.window.host_request(method, lambda *args: self.outcomes.append(args))
            self.window.generation += 1
            self.bus.held.pop()()
            self.assertEqual((self.outcomes, self.displayed), ([], []))
            self.assertEqual(len(self.bus.calls), 1)
            self.window.busy, self.bus.hold = False, False
            self.window.client.model.host_prompt_document = None

    def test_invite_validator_and_secret_outputs(self) -> None:
        # Keep the +301s invalid frame outside the 300s window across callbacks.
        clock = patch.object(time, "time", return_value=time.time())
        clock.start()
        self.addCleanup(clock.stop)
        frame = dict(result="complete", invite=INVITE, expires_at=int(time.time()) + 200)
        invalid = ["{", json.dumps(frame) + " " * 6144, '"accepted"',
                   json.dumps(frame).replace('"result": "complete"', '"result":"complete","result":"complete"')]
        for key, value in (("result", "ready"), ("invite", "hrinvite2:hrinvite2:bad"),
                           ("invite", "hrinvite2:" + "x" * 5500), ("invite", "hrinvite2:bad\n"),
                           ("expires_at", True), ("expires_at", time.time() + 200),
                           ("expires_at", int(time.time())), ("expires_at", int(time.time()) + 301),
                           ("extra", INVITE)):
            invalid.append(json.dumps({**frame, key: value}))
        invalid.extend(json.dumps({k: v for k, v in frame.items() if k != missing}) for missing in frame)
        output, errors, logs = io.StringIO(), io.StringIO(), io.StringIO()
        handler = logging.StreamHandler(logs)
        previous_level = logging.getLogger().level
        logging.getLogger().setLevel(logging.DEBUG)
        self.addCleanup(logging.getLogger().setLevel, previous_level)
        logging.getLogger().addHandler(handler)
        self.addCleanup(logging.getLogger().removeHandler, handler)
        with redirect_stdout(output), redirect_stderr(errors):
            for index, raw in enumerate(invalid):
                with self.subTest(frame=index):
                    self.bus.ack, self.bus.calls = raw, []
                    self.assertEqual(self.request("IssueInvite"), (None, "outcomeUnknown", "unknown"))
                    self.assertEqual(self.displayed, [])
                    self.assertEqual([call[3] for call in self.bus.calls], ["IssueInvite"])
            self.bus.ack = json.dumps(frame)
            result, = self.request("IssueInvite")
            self.assertEqual(self.displayed[0][:2], (INVITE, frame["expires_at"]))
            self.assertGreater(self.displayed[0][2], time.monotonic())
            self.assertEqual(result["expiresAt"], time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(frame["expires_at"])))
            self.assertNotIn(INVITE, json.dumps(result))
            self.assertEqual(self.request("Status")[0]["inviteState"], "unknown")
        self.assertNotIn(INVITE, "".join(self.events) + output.getvalue() + errors.getvalue() + logs.getvalue())

    def test_headless_and_prompt_busy_before_dispatch(self) -> None:
        for method in ("Enable", "Disable", "IssueInvite"):
            for display in (None, SimpleNamespace(is_closed=lambda: True)):
                with self.subTest(headless=method, display=display), \
                        patch.object(self.window.window, "get_display", return_value=display):
                    self.assertEqual(self.request(method), (None, "unavailable", "none", "nativePermission"))
                    self.assertEqual(self.bus.calls, [])
            for owner, field in ((self.window.client, "prompt"), (self.window.client.model, "confirming_target"),
                                  (self.window.client.model, "host_prompt_document")):
                with self.subTest(method=method, reserved=field):
                    setattr(owner, field, object())
                    self.assertEqual(self.request(method), (None, "busy"))
                    self.assertEqual(self.bus.calls, [])
                    setattr(owner, field, None)
            self.bus.hold = True
            self.window.host_request(method, lambda *args: self.outcomes.append(args))
            self.assertIs(self.window.client.model.host_prompt_document, self.window.client_document)
            for conflicting in ("Status", "Enable", "Disable", "IssueInvite"):
                self.assertEqual(self.request(conflicting), (None, "busy"))
            self.assertEqual([call[3] for call in self.bus.calls], [method])
            self.bus.held.pop()()
            self.assertFalse(self.window.busy)
            self.assertIsNone(self.window.client.model.host_prompt_document)
            self.bus.calls.clear()
            self.bus.hold = False
            self.drain()


class GTKTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not Gtk.init_check()[0]:
            raise unittest.SkipTest("GTK desktop unavailable")
        cls.app = Gtk.Application(application_id="org.happyranch.ClientSmoke")
        cls.app.register(None)

    def setUp(self):
        self.ui = ClientUI(self.app, None, Path("/synthetic"), lambda en, zh: en)
        self.addCleanup(self.ui.shutdown)

    def pump(self, predicate):
        deadline = time.monotonic() + 10
        context = GLib.MainContext.default()
        while not predicate() and time.monotonic() < deadline:
            while context.pending():
                context.iteration(False)
            time.sleep(0.01)
        self.assertTrue(predicate(), "GTK/WebKit result did not arrive")

    def test_native_attachment_media_interleaved_video_paused_seek(self):
        """MP4 interleave must preroll both real sinks after every paused seek."""
        import app_scheme_webkit as native
        from test_app_scheme import AttachmentTests
        gi.require_version("Gst", "1.0")
        from gi.repository import Gst
        Gst.init(None)
        peer = AttachmentTests()
        peer.setUp()
        self.addCleanup(peer.doCleanups)
        handle_request = peer.server.RequestHandlerClass.handle_request
        def delayed_request(handler):
            if "/attachments/" in handler.path:
                time.sleep(0.005)  # Expose ordering hidden by immediate loopback responses.
            return handle_request(handler)
        peer.server.RequestHandlerClass.handle_request = delayed_request
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            media = root / "tail.mp4"
            encoder = Gst.parse_launch(
                'mp4mux faststart=false interleave-time=2000000000 name=m ! filesink location="' + str(media) + '" '
                'videotestsrc num-buffers=360 pattern=ball ! '
                'video/x-raw,format=I420,width=1280,height=720,framerate=30/1 ! '
                'vp9enc deadline=1 cpu-used=8 threads=2 keyframe-max-dist=30 ! '
                'capssetter caps="video/x-vp9,chroma-format=(string)4:2:0" ! queue ! m.video_0 '
                'audiotestsrc num-buffers=360 samplesperbuffer=1600 ! '
                'audio/x-raw,rate=48000,channels=2 ! audioconvert ! opusenc ! queue ! m.audio_0')
            try:
                encoder.set_state(Gst.State.PLAYING)
                message = encoder.get_bus().timed_pop_filtered(
                    20 * Gst.SECOND, Gst.MessageType.EOS | Gst.MessageType.ERROR)
                self.assertIsNotNone(message, "private encoder must finish")
                self.assertEqual(message.type, Gst.MessageType.EOS)
            finally:
                encoder.set_state(Gst.State.NULL)
            peer.data = media.read_bytes()
            self.assertGreater(peer.data.index(b"moov"), peer.data.index(b"mdat"))
            bundle = root / "bundle"
            bundle.mkdir()
            (bundle / "index.html").write_text("<!doctype html><title>Paused video seeks</title>")
            scheme = native.AppScheme(bundle, peer.server.server_port, root / "web", attachment_media=True)
            window = Gtk.ApplicationWindow(application=self.app)
            window.set_default_size(900, 650)
            window.add(scheme.container)
            window.show_all()
            try:
                def evaluate(source):
                    values = []
                    def done(view, result, _data):
                        try:
                            values.append(json.loads(view.call_async_javascript_function_finish(result).to_json(0)))
                        except GLib.Error as exc:
                            values.append(exc)
                    scheme.view.call_async_javascript_function(source, -1, None, None, None, None, done, None)
                    self.pump(lambda: bool(values))
                    if isinstance(values[0], Exception):
                        raise values[0]
                    return values[0]
                def call(action, **args):
                    return evaluate("return JSON.parse(await happyranchConnection.call(" + json.dumps("attachment.media." + action)
                        + "," + json.dumps(json.dumps(dict(version=1, handle=player.handle, **args))) + "));")
                scheme.view.load_uri(native.ORIGIN + "/")
                self.pump(lambda: scheme.bridge_token is not None)
                args = dict(version=1, path="/api/v1/orgs/test/threads/THR-1/attachments/file", sizeBytes=len(peer.data),
                    expectedETag='"sha256-' + hashlib.sha256(peer.data).hexdigest() + '"', targetGeneration=scheme.generation)
                evaluate("return JSON.parse(await happyranchConnection.call('attachment.media.register',"
                         + json.dumps(json.dumps(args)) + "));")
                player = scheme.attachment_media.active
                self.pump(lambda: not player.preparing or player.error is not None)
                self.assertIsNone(player.error)
                rect = dict(x=10, y=20, width=640, height=360)
                call("surface", **rect, visible=True)
                self.pump(lambda: player.image.get_visible())
                for _ in range(2):
                    call("surface", **rect, visible=False)
                    self.assertFalse(player.image.get_visible())
                    call("surface", **rect, visible=True)
                    self.assertTrue(player.image.get_visible(), "paused unchanged frame must reappear")
                scheme.view.hide()
                self.pump(lambda: not scheme.view.get_mapped())
                self.pump(lambda: not player.image.get_visible())
                scheme.view.show()
                self.pump(lambda: scheme.view.get_mapped())
                self.pump(lambda: player.image.get_visible())
                call("surface", **rect, visible=False)
                call("seek", seconds=3.0, seekSequence=0)
                self.pump(lambda: not player.seeking or player.error is not None)
                self.assertFalse(player.image.get_visible())
                call("surface", **rect, visible=True)
                self.assertTrue(player.image.get_visible(), "seek while hidden must show its new frame")
                self.assertEqual(player.intent, "paused")
                call("play")
                self.pump(lambda: player.time > 0.9 or player.error is not None)
                call("pause")
                for seq, seconds in ((1, 1.2), (2, 6.0), (3, 10.8)):
                    call("seek", seconds=seconds, seekSequence=seq)
                    self.pump(lambda: not player.seeking or player.error is not None)
                    self.assertIsNone(player.error)
                    self.assertEqual(player.intent, "paused")
                    self.assertAlmostEqual(player.time, seconds, delta=1.1)
                self.assertLessEqual(player.application_peak, 8388608)
            finally:
                scheme.close()
                if scheme.attachment_media.active is not None:
                    self.assertTrue(scheme.attachment_media.active.done.wait(1), "no GTK callback needed to stop")
                window.destroy()

    def test_native_attachment_media_controls_and_retirement(self):
        """Real facade, scheme, reader and Pulse output; use a PRIVATE audio bus."""
        import wave
        import app_scheme_webkit as native
        from test_app_scheme import AttachmentTests
        peer = AttachmentTests()
        peer.setUp()
        self.addCleanup(peer.doCleanups)
        content = io.BytesIO()
        with wave.open(content, "wb") as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(16000)
            wav.writeframes(b"\x00\x10" * 48000)
        peer.data = content.getvalue()
        peer.mode = "wait"
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            bundle = root / "bundle"
            bundle.mkdir()
            (bundle / "index.html").write_text("<!doctype html><title>Native media</title><p>Private player</p>")
            scheme = native.AppScheme(bundle, peer.server.server_port, root / "web", attachment_media=True)
            window = Gtk.ApplicationWindow(application=self.app)
            window.add(scheme.container)
            window.show_all()
            try:
                def evaluate(source):
                    values = []
                    def done(view, result, _data):
                        try:
                            values.append(json.loads(view.call_async_javascript_function_finish(result).to_json(0)))
                        except GLib.Error as exc:
                            values.append(exc)
                    scheme.view.call_async_javascript_function(source, -1, None, None, None, None, done, None)
                    self.pump(lambda: bool(values))
                    if isinstance(values[0], Exception):
                        raise values[0]
                    return values[0]
                def call(action, **args):
                    data = dict(version=1, handle=player.handle, **args)
                    return evaluate("return JSON.parse(await happyranchConnection.call(" + json.dumps("attachment.media." + action)
                                    + "," + json.dumps(json.dumps(data)) + ")); ")
                scheme.view.load_uri(native.ORIGIN + "/")
                self.pump(lambda: scheme.bridge_token is not None)
                self.assertTrue(scheme.status()["attachment_media"]["available"])
                args = dict(version=1, path="/api/v1/orgs/test/threads/THR-1/attachments/file", sizeBytes=len(peer.data),
                            expectedETag='"sha256-' + hashlib.sha256(peer.data).hexdigest() + '"', targetGeneration=scheme.generation)
                registered = evaluate("window.states=[];window.readyState=new Promise(resolve=>window.resolveReady=resolve);"
                    "happyranchConnection.on('attachment.media.state',raw=>{const s=JSON.parse(raw);states.push(s);if(!s.preparing)resolveReady(s);});"
                    "return JSON.parse(await happyranchConnection.call('attachment.media.register'," + json.dumps(json.dumps(args)) + "));")
                player = scheme.attachment_media.active
                self.assertEqual(registered["handle"], player.handle)
                self.assertEqual(registered["intent"], "paused")
                self.pump(peer.arrived.is_set)
                self.pump(lambda: player.published is not None)
                self.assertTrue(evaluate("return states.some(s=>s.preparing);"))
                peer.mode = "normal"
                peer.release.set()
                ready = evaluate("return await readyState;")
                self.assertGreater(ready["sequence"], registered["sequence"], "metadata advances state sequence")
                call("volume", level=0.25, muted=True)
                self.pump(lambda: player.error is not None or not player.preparing)
                self.assertIsNone(player.error)
                self.assertAlmostEqual(player.duration, 3, places=1)
                self.assertEqual(player.intent, "paused")
                for seq, seconds in ((1, 0.3), (2, 1.5), (3, 2.7)):
                    call("seek", seconds=seconds, seekSequence=seq)
                    self.pump(lambda: player.error is not None or not player.seeking)
                    self.assertIsNone(player.error)
                    self.assertEqual(player.intent, "paused")
                    self.assertAlmostEqual(player.time, seconds, delta=0.15)
                # Overlapping seek/seek/pause in one page turn, plus a stale ID.
                evaluate("await Promise.all(["
                    "happyranchConnection.call('attachment.media.seek',JSON.stringify({version:1,handle:" + json.dumps(player.handle) + ",seconds:0.6,seekSequence:4})),"
                    "happyranchConnection.call('attachment.media.seek',JSON.stringify({version:1,handle:" + json.dumps(player.handle) + ",seconds:2.1,seekSequence:5})),"
                    "happyranchConnection.call('attachment.media.pause',JSON.stringify({version:1,handle:" + json.dumps(player.handle) + "}))]);return true;")
                self.pump(lambda: not player.seeking)
                self.assertEqual(player.intent, "paused")
                self.assertAlmostEqual(player.time, 2.1, delta=0.15)
                call("seek", seconds=0, seekSequence=4)
                self.assertEqual(player.seek_sequence, 5)
                call("volume", level=0.5, muted=False)
                call("play")
                self.pump(lambda: player.error is not None or player.ended)
                self.assertIsNone(player.error)
                call("play")
                self.pump(lambda: not player.ended and player.time < 1)
                call("pause")
                self.assertEqual(player.intent, "paused")
                # A second seek must interrupt an older held read before Gst's
                # synchronous seek waits for that streaming callback to return.
                peer.mode = "wait"
                peer.release.clear()
                peer.arrived.clear()
                call("seek", seconds=0.6, seekSequence=6)
                self.pump(peer.arrived.is_set)
                before = len(peer.requests)
                call("seek", seconds=1.5, seekSequence=7)
                def replacement_requested() -> bool:
                    return any(headers.get("range", "").startswith("bytes=48044-")
                               for _, headers, _ in peer.requests[before:])
                deadline = time.monotonic() + 1
                self.pump(lambda: replacement_requested() or time.monotonic() >= deadline)
                self.assertTrue(replacement_requested(), "newest seek must cancel the held obsolete read")
                call("pause")
                peer.mode = "normal"
                peer.release.set()
                self.pump(lambda: not player.seeking or player.error is not None)
                self.assertIsNone(player.error)
                self.assertEqual(player.intent, "paused")
                self.assertAlmostEqual(player.time, 1.5, delta=0.15)
                # Reach EOS, then force all ordinary facade calls to be accepted
                # before the worker consumes them, just as the reviewer did.
                Gst = scheme.attachment_media.Gst
                playing_transitions = []
                def observe_state(_bus, message, _data):
                    if message.type == Gst.MessageType.STATE_CHANGED and message.src == player.pipeline:
                        if message.parse_state_changed()[1] == Gst.State.PLAYING:
                            playing_transitions.append(True)
                    return Gst.BusSyncReply.PASS
                bus = player.pipeline.get_bus()
                bus.set_sync_handler(observe_state, None)
                try:
                    def reach_eos(seq):
                        call("seek", seconds=player.duration, seekSequence=seq)
                        self.pump(lambda: not player.seeking)
                        call("play")
                        self.pump(lambda: player.ended or player.error is not None)
                        self.assertIsNone(player.error)
                    reach_eos(101)
                    # Move Gst to PAUSED before the queued batch so the bus
                    # observer detects any accidental restart, even transient.
                    call("pause")
                    self.pump(lambda: player.pipeline.get_state(0)[1] == Gst.State.PAUSED)
                    playing_transitions.clear()
                    with player.lock:
                        call("play")
                        call("seek", seconds=0.75, seekSequence=102)
                        call("pause")
                        self.assertEqual(player.pending_seek, (102, 0.75))
                    self.pump(lambda: not player.seeking or player.error is not None)
                    with self.subTest(sequence="EOS Play/Seek(102,0.75)/Pause accepted before consumption"):
                        self.assertIsNone(player.error)
                        self.assertEqual(player.snapshot()["seekSequence"], 102)
                        self.assertAlmostEqual(player.time, 0.75, delta=0.15)
                        self.assertEqual(player.intent, "paused")
                        self.assertFalse(playing_transitions, "queued Play/Seek/Pause must never start playback")
                    reach_eos(103)
                    with player.lock:
                        call("play")
                        call("seek", seconds=0.75, seekSequence=104)
                    self.pump(lambda: not player.seeking or player.error is not None)
                    with self.subTest(sequence="EOS Play/Seek while playing"):
                        self.assertIsNone(player.error)
                        self.assertEqual(player.snapshot()["seekSequence"], 104)
                        self.assertAlmostEqual(player.time, 0.75, delta=0.15)
                    self.pump(lambda: player.time > 0.8 or player.error is not None)
                    call("pause")
                    reach_eos(105)
                    call("pause")
                    with player.lock:
                        call("seek", seconds=0.3, seekSequence=106)
                        call("seek", seconds=1.5, seekSequence=107)
                    self.pump(lambda: not player.seeking or player.error is not None)
                    with self.subTest(sequence="rapid paused EOS seeks"):
                        self.assertIsNone(player.error)
                        self.assertEqual(player.snapshot()["seekSequence"], 107)
                        self.assertAlmostEqual(player.time, 1.5, delta=0.15)
                        self.assertEqual(player.intent, "paused")
                finally:
                    bus.set_sync_handler(None, None)
                before = len(peer.requests)
                call("retire")
                call("retire")
                self.pump(player.done.is_set)
                self.assertIsNone(player.image)
                self.assertEqual(len(peer.requests), before)
                self.assertLessEqual(player.application_peak, 8388608)
                self.assertLessEqual(player.metadata_bytes, 8388608)
                self.assertTrue(evaluate("return states.length > 0 && states.every(s=>s.handle===" + json.dumps(player.handle) + ");"))
            finally:
                scheme.close()
                if scheme.attachment_media.active is not None:
                    self.assertTrue(scheme.attachment_media.active.done.wait(2), "worker ends without GTK callbacks")
                window.destroy()

    def test_native_attachment_save_dialog_bridge_and_retirement(self):
        from app_scheme_webkit import AppScheme, LocalDaemon, ORIGIN
        from test_app_scheme import AttachmentTests
        peer = AttachmentTests()
        peer.setUp()
        self.addCleanup(peer.doCleanups)
        with tempfile.TemporaryDirectory(prefix="hr-native-save-") as directory:
            root = Path(directory)
            bundle = root / "bundle"
            bundle.mkdir()
            (bundle / "index.html").write_text("<!doctype html><title>Save fixture</title><p>Native Save</p>")
            for language in ("en", "zh-CN"):
                scheme = AppScheme(bundle, peer.server.server_port, root / language, attachment_save=True)
                scheme.locale = {"current": language, "persisted": False}
                window = Gtk.ApplicationWindow(application=self.app)
                window.add(scheme.view)
                window.show_all()
                try:
                    def evaluate(source):
                        values = []
                        def done(view, result, _data):
                            values.append(json.loads(view.call_async_javascript_function_finish(result).to_json(0)))
                        scheme.view.call_async_javascript_function(source, -1, None, None, None, None, done, None)
                        self.pump(lambda: bool(values))
                        return values[0]
                    scheme.view.load_uri(ORIGIN + "/")
                    self.pump(lambda: scheme.bridge_token is not None)
                    def start(number):
                        evaluate("window.results=[];window.progress=[];window.offProgress=happyranchConnection.on('attachment.saveProgress',raw=>progress.push(JSON.parse(raw)));"
                            "const state=JSON.parse(await happyranchConnection.call('app.status','{}'));"
                            "happyranchConnection.call('attachment.save',JSON.stringify({version:1,requestId:'00000000-0000-0000-0000-" + f"{number:012d}" + "',"
                            "targetGeneration:state.generation,path:'/api/v1/orgs/test/threads/THR-1/attachments/file',"
                            "name:'../文\\\\file.bin',sizeBytes:" + str(len(peer.data)) + "})).then(raw=>results.push(JSON.parse(raw)));return null;")
                        self.pump(lambda: scheme.attachment_saves.dialog is not None)
                        dialog = scheme.attachment_saves.dialog
                        self.assertEqual(dialog.get_title(), "保存附件" if language == "zh-CN" else "Save attachment")
                        self.assertFalse(dialog.get_do_overwrite_confirmation())
                        self.assertNotIn("/", dialog.get_current_name())
                        return dialog
                    dialog = start(1)
                    output = os.environ.get("HAPPYRANCH_SAVE_OUTPUT")
                    if output:
                        display = dialog.get_window()
                        image = Gdk.pixbuf_get_from_window(display, 0, 0, dialog.get_allocated_width(), dialog.get_allocated_height())
                        image.savev(str(Path(output) / ("save-dialog-" + language + ".png")), "png", [], [])
                    destination = root / (language + ".bin")
                    dialog.set_current_folder(str(destination.parent))
                    dialog.set_current_name(destination.name)
                    self.pump(lambda: dialog.get_filename() == str(destination))
                    dialog.response(Gtk.ResponseType.ACCEPT)
                    self.pump(lambda: evaluate("return results.length;") == 1)
                    self.assertEqual(evaluate("return results[0].result;"), "saved")
                    self.assertEqual(destination.read_bytes(), peer.data)
                    self.assertGreater(evaluate("return progress.length;"), 0)
                    raw = evaluate("return JSON.stringify(results)+JSON.stringify(progress);")
                    for private in (str(root), "synthetic-attachment-bearer", "127.0.0.1"):
                        self.assertNotIn(private, raw)
                    evaluate("offProgress();return null;")
                    # Dialog cancellation has one terminal result and no file.
                    dialog = start(2)
                    dialog.response(Gtk.ResponseType.CANCEL)
                    self.pump(lambda: evaluate("return results.length;") == 1)
                    self.assertEqual(evaluate("return results[0].result;"), "cancelled")
                    evaluate("offProgress();return null;")
                    # Real bridge cancellation while the upstream holds headers.
                    peer.mode = "stall"
                    peer.arrived.clear()
                    dialog = start(3)
                    cancelled = root / (language + "-cancelled.bin")
                    dialog.set_current_folder(str(cancelled.parent))
                    dialog.set_current_name(cancelled.name)
                    self.pump(lambda: dialog.get_filename() == str(cancelled))
                    dialog.response(Gtk.ResponseType.ACCEPT)
                    self.pump(peer.arrived.is_set)
                    evaluate("await happyranchConnection.call('attachment.cancelSave','{\"version\":1,\"requestId\":\"00000000-0000-0000-0000-000000000003\"}');return null;")
                    self.pump(lambda: evaluate("return results.length;") == 1)
                    self.assertEqual(evaluate("return results[0].result;"), "cancelled")
                    self.assertFalse(cancelled.exists())
                    self.assertEqual(list(root.glob(".happyranch-save-*.part")), [])
                    evaluate("offProgress();return null;")
                    # Chooser response performs no lstat on GTK. While the
                    # worker's first filesystem step stalls, GTK can cancel.
                    import app_scheme_webkit as native_save
                    transfer = native_save._attachment_save._transfer
                    peer.mode = "normal"
                    entered, released = threading.Event(), threading.Event()
                    identity = transfer.destination_identity
                    def slow_identity(path, **kwargs):
                        entered.set()
                        released.wait(.6)
                        return identity(path, **kwargs)
                    dialog = start(7)
                    slow = root / (language + "-slow.bin")
                    dialog.set_current_folder(str(slow.parent))
                    dialog.set_current_name(slow.name)
                    self.pump(lambda: dialog.get_filename() == str(slow))
                    with patch.object(transfer, "destination_identity", slow_identity):
                        began = time.monotonic()
                        dialog.response(Gtk.ResponseType.ACCEPT)
                        try:
                            self.assertLess(time.monotonic() - began, .3, "chooser response must not wait for lstat")
                            self.pump(entered.is_set)
                            self.assertLess(time.monotonic() - began, .3, "GTK must keep pumping while worker lstat stalls")
                            evaluate("await happyranchConnection.call('attachment.cancelSave','{\"version\":1,\"requestId\":\"00000000-0000-0000-0000-000000000007\"}');return null;")
                        finally:
                            released.set()
                        self.pump(lambda: evaluate("return results.length;") == 1)
                    self.assertEqual(evaluate("return results[0].code;"), "cancelled")
                    self.assertFalse(slow.exists())
                    evaluate("offProgress();return null;")
                    # In-place local service replacement retires the open
                    # chooser before reset, with the same document/generation.
                    scheme.local_daemon = scheme.daemon
                    generation = scheme.generation
                    dialog = start(8)
                    before = len(peer.requests)
                    scheme.local_service_changed("starting")
                    self.pump(lambda: evaluate("return results.length;") == 1)
                    self.assertEqual(evaluate("return results[0].code;"), "targetChanged")
                    self.assertIsNone(scheme.attachment_saves.dialog)
                    self.assertEqual(scheme.generation, generation)
                    self.assertEqual(len(peer.requests), before)
                    scheme.local_service_changed("running", f"http://127.0.0.1:{peer.server.server_port}/", True)
                    evaluate("offProgress();return null;")
                    peer.mode = "stall"
                    # A committed target switch ends this exact operation and
                    # settles it without replaying its request on the new target.
                    peer.arrived.clear()
                    dialog = start(4)
                    switched = root / (language + "-switched.bin")
                    dialog.set_current_folder(str(switched.parent))
                    dialog.set_current_name(switched.name)
                    self.pump(lambda: dialog.get_filename() == str(switched))
                    dialog.response(Gtk.ResponseType.ACCEPT)
                    self.pump(peer.arrived.is_set)
                    scheme.select_target(None, owner_saves=())
                    self.pump(lambda: evaluate("return results.length;") == 1)
                    self.assertEqual(evaluate("return results[0].code;"), "targetChanged")
                    self.assertFalse(switched.exists())
                    self.assertEqual(list(root.glob(".happyranch-save-*.part")), [])
                    scheme.select_target(LocalDaemon(peer.server.server_port), owner_saves=())
                    peer.arrived.clear()
                    dialog = start(5)
                    navigated = root / (language + "-navigated.bin")
                    dialog.set_current_folder(str(navigated.parent))
                    dialog.set_current_name(navigated.name)
                    self.pump(lambda: dialog.get_filename() == str(navigated))
                    dialog.response(Gtk.ResponseType.ACCEPT)
                    self.pump(peer.arrived.is_set)
                    scheme.view.load_uri(ORIGIN + "/next")
                    self.pump(lambda: not scheme.attachment_saves.worker.is_alive())
                    self.pump(lambda: scheme.bridge_token is not None)
                    self.pump(lambda: scheme.attachment_saves.active is None)
                    self.assertFalse(navigated.exists())
                    self.assertEqual(list(root.glob(".happyranch-save-*.part")), [])
                    peer.arrived.clear()
                    dialog = start(6)
                    closed = root / (language + "-closed.bin")
                    dialog.set_current_folder(str(closed.parent))
                    dialog.set_current_name(closed.name)
                    self.pump(lambda: dialog.get_filename() == str(closed))
                    dialog.response(Gtk.ResponseType.ACCEPT)
                    self.pump(peer.arrived.is_set)
                    window.destroy()
                    self.pump(lambda: not scheme.attachment_saves.worker.is_alive())
                    self.assertFalse(closed.exists())
                    self.assertEqual(list(root.glob(".happyranch-save-*.part")), [])
                    peer.mode = "normal"
                finally:
                    scheme.close()
                    if scheme.attachment_saves.worker:
                        scheme.attachment_saves.worker.join(1)
                        self.assertFalse(scheme.attachment_saves.worker.is_alive())
                    window.destroy()

    def test_native_attachment_snapshot_question_consent_and_retirement(self):
        import app_scheme_webkit as native
        from test_app_scheme import AttachmentTests
        transfer = native._attachment_save._transfer
        peer = AttachmentTests()
        peer.setUp()
        peer.data = b"verified attachment"
        self.addCleanup(peer.doCleanups)
        mutations = [(kind, moment) for kind in ("replace", "edit")
                     for moment in ("beforeQuestion", "atQuestion", "afterAnswer")]
        endings = [(reason, state) for reason in ("cancel", "target", "navigate", "local", "close")
                   for state in ("snapshot", "question")]
        cases = mutations + endings + [("close", "newDecision"), ("cancelClose", "question"),
                                       ("answerClose", "question"), ("closeAnswer", "question"),
                                       ("decline", "question"), ("arrival", "snapshot"),
                                       ("freeArrival", "snapshot"), ("folderMove", "question")]
        for language in ("en", "zh-CN"):
            for kind, moment in cases:
                with self.subTest(language=language, kind=kind, moment=moment), tempfile.TemporaryDirectory() as directory:
                    root = Path(directory)
                    bundle = root / "bundle"
                    bundle.mkdir()
                    (bundle / "index.html").write_text("<!doctype html><title>Native consent</title>")
                    chosen = root / "Downloads"
                    folder = root / "chosen-folder"
                    folder.mkdir()
                    chosen.symlink_to(folder, target_is_directory=True)
                    # Literal markup-looking text must stay literal in the question.
                    destination = chosen / '<文 & "file">.bin'
                    free = kind in ("arrival", "freeArrival")
                    if not free:
                        destination.write_bytes(b"consented")
                    scheme = native.AppScheme(bundle, peer.server.server_port, root / "web", attachment_save=True)
                    scheme.locale = {"current": language, "persisted": False}
                    closing = kind in ("close", "cancelClose", "answerClose", "closeAnswer")
                    # Only one Gtk.Application may export its profiler on the
                    # process's shared bus connection. Quit the suite's app,
                    # then replace it in teardown after the shutdown checks.
                    application = self.app
                    self.assertTrue(application.get_is_registered())
                    window = Gtk.ApplicationWindow(application=application)
                    window.add(scheme.view)
                    window.show_all()
                    entered, release = threading.Event(), threading.Event()
                    workers, handles = [], []
                    identity, save = transfer.destination_identity, transfer.save
                    def assert_folder_closed(handle, message):
                        fd, opened = handle
                        try:
                            current = os.fstat(fd)
                        except OSError as error:
                            self.assertEqual(error.errno, errno.EBADF)
                        else:
                            # GTK/WebKit threads may reuse a closed fd number.
                            # A leaked snapshot still refers to its original folder.
                            self.assertNotEqual((current.st_dev, current.st_ino),
                                                (opened.st_dev, opened.st_ino), message)
                    before = len([r for r in peer.requests if "/attachments/" in r[0]])
                    def shutdown(_application=None):
                        scheme.close()
                        application.quit()
                    def stopped_worker():
                        # Observe shutdown before dispatching any queued GTK idle.
                        release.set()
                        worker = scheme.attachment_saves.worker
                        worker.join(2)
                        self.assertFalse(worker.daemon)
                        self.assertFalse(worker.is_alive(), "Save worker must end after GTK quits without another callback")
                        for handle in handles:
                            assert_folder_closed(handle, "snapshot folder must close before GTK resumes")
                        self.assertEqual(len([r for r in peer.requests if "/attachments/" in r[0]]), before)
                        self.assertEqual(destination.read_bytes(), b"consented")
                        self.assertFalse(list(folder.glob(".happyranch-save-*.part")))
                    def evaluate(source):
                        values = []
                        def done(view, result, _data):
                            values.append(json.loads(view.call_async_javascript_function_finish(result).to_json(0)))
                        scheme.view.call_async_javascript_function(source, -1, None, None, None, None, done, None)
                        self.pump(lambda: bool(values))
                        return values[0]
                    def start(number, path):
                        args = dict(version=1, requestId=f"00000000-0000-0000-0000-{number:012d}",
                            targetGeneration=scheme.generation,
                            path="/api/v1/orgs/test/threads/THR-1/attachments/file",
                            name=path.name, sizeBytes=len(peer.data))
                        evaluate("window.results=[];happyranchConnection.call('attachment.save'," + json.dumps(json.dumps(args))
                            + ").then(raw=>results.push(JSON.parse(raw)),raw=>results.push({retired:JSON.parse(raw).code}));return null;")
                        self.pump(lambda: scheme.attachment_saves.dialog is not None)
                        dialog = scheme.attachment_saves.dialog
                        dialog.set_current_folder(str(path.parent))
                        dialog.set_current_name(path.name)
                        self.pump(lambda: dialog.get_filename() == str(path))
                        # The pre-fix GTK path may ask its built-in question.
                        # Accept it to reach the regression boundary; shipping
                        # code disables that signal and asks after the snapshot.
                        dialog.connect("confirm-overwrite", lambda _dialog: Gtk.FileChooserConfirmation.ACCEPT_FILENAME)
                        return dialog
                    def mutate():
                        if kind == "edit":
                            destination.write_bytes(b"unconsented update")
                        else:
                            update = folder / "editor-update"
                            update.write_bytes(b"unconsented update")
                            os.replace(update, destination)
                    def snapshot(path, **kwargs):
                        self.assertIsNot(threading.current_thread(), threading.main_thread())
                        if kwargs.get("directory") is not None:
                            fd = kwargs["directory"]
                            handles.append((fd, os.fstat(fd)))
                        if Path(path).name != destination.name:
                            return identity(path, **kwargs)
                        if kind == "arrival":
                            entered.set()
                            self.assertTrue(release.wait(4))
                            return identity(path, **kwargs)
                        result = identity(path, **kwargs)
                        if moment in ("snapshot", "beforeQuestion"):
                            entered.set()
                            self.assertTrue(release.wait(4))
                        return result
                    def saving(*args, **kwargs):
                        if kind == "answerClose":
                            # Hold the accepted transfer before any GET so close
                            # can retire it even if the worker wins scheduling.
                            entered.set()
                            self.assertTrue(release.wait(4))
                        if moment == "afterAnswer":
                            mutate()
                        return save(*args, **kwargs)
                    try:
                        scheme.view.load_uri(native.ORIGIN + "/")
                        self.pump(lambda: scheme.bridge_token is not None)
                        with patch.object(transfer, "destination_identity", snapshot), patch.object(transfer, "save", saving):
                            dialog = start(1, destination)
                            if moment == "newDecision":
                                # Retire during construction, before selected stores
                                # its newer Event. The worker's entry check must
                                # reject cancellation instead of waiting on it.
                                event = threading.Event
                                newer = []
                                def retiring_event():
                                    decision = event()
                                    if not newer:
                                        newer.append(decision)
                                        shutdown()
                                    return decision
                                def select_and_quit(_application):
                                    dialog.response(Gtk.ResponseType.ACCEPT)
                                application.connect("activate", select_and_quit)
                                # FileChooser delivers ACCEPT asynchronously. Keep
                                # this test-side patch through that delivery, scoped
                                # to the Save module rather than Python/GTK threads.
                                with patch.object(native._attachment_save, "threading",
                                        SimpleNamespace(Event=retiring_event, Thread=threading.Thread)):
                                    self.assertEqual(application.run([]), 0)
                                self.assertIs(scheme.attachment_saves.active["decision"], newer[0])
                                self.assertFalse(newer[0].is_set())
                                self.assertFalse(handles, "cancel before worker entry must not open a folder")
                                stopped_worker()
                                continue
                            began = time.monotonic()
                            # A response directly exercises the shipping GTK signal;
                            # built-in GTK overwrite confirmation is separately checked.
                            dialog.response(Gtk.ResponseType.ACCEPT)
                            self.assertLess(time.monotonic() - began, .3)
                            self.pump(lambda: scheme.attachment_saves.worker is not None or scheme.attachment_saves.active is None)
                            if scheme.attachment_saves.worker is not None:
                                workers.append(scheme.attachment_saves.worker)
                            if moment in ("snapshot", "beforeQuestion"):
                                self.pump(entered.is_set)
                                self.assertFalse(dialog.get_sensitive(), "chooser stays open and inactive during snapshot")
                                self.assertEqual(len([r for r in peer.requests if "/attachments/" in r[0]]), before)
                                self.assertFalse(list(folder.glob(".happyranch-save-*.part")))
                                if kind in ("replace", "edit", "arrival", "freeArrival"):
                                    mutate()
                                if kind not in ("cancel", "target", "navigate", "local", "close"):
                                    release.set()
                            if kind in ("cancel", "target", "navigate", "local", "close", "cancelClose", "answerClose", "closeAnswer"):
                                if moment == "question":
                                    self.pump(lambda: getattr(scheme.attachment_saves, "question", None) is not None
                                              or scheme.attachment_saves.active is None)
                                    self.assertIsNotNone(getattr(scheme.attachment_saves, "question", None), "native question precedes every overwrite")
                                    self.assertEqual(len([r for r in peer.requests if "/attachments/" in r[0]]), before)
                                if closing:
                                    if kind == "cancelClose":
                                        evaluate("await happyranchConnection.call('attachment.cancelSave','{\"version\":1,\"requestId\":\"00000000-0000-0000-0000-000000000001\"}');return null;")
                                    question = scheme.attachment_saves.question
                                    def close_and_quit(_application):
                                        if kind == "answerClose":
                                            question.response(Gtk.ResponseType.ACCEPT)
                                        scheme.close()
                                        if kind == "closeAnswer":
                                            question.response(Gtk.ResponseType.ACCEPT)
                                        application.quit()
                                    application.connect("activate", close_and_quit)
                                    self.assertEqual(application.run([]), 0)
                                    self.assertTrue(handles, "question/blocked snapshot must own an actual folder")
                                    stopped_worker()
                                    continue
                                if kind == "cancel":
                                    evaluate("await happyranchConnection.call('attachment.cancelSave','{\"version\":1,\"requestId\":\"00000000-0000-0000-0000-000000000001\"}');return null;")
                                elif kind == "target":
                                    scheme.select_target(None, owner_saves=())
                                elif kind == "navigate":
                                    scheme.invalidate_document()
                                elif kind == "local":
                                    scheme.local_daemon = scheme.daemon
                                    scheme.local_service_changed("starting")
                                else:
                                    scheme.close()
                                self.pump(lambda: scheme.attachment_saves.active is None)
                                self.assertIsNone(getattr(scheme.attachment_saves, "question", None))
                                self.assertEqual(len([r for r in peer.requests if "/attachments/" in r[0]]), before)
                                if kind in ("cancel", "target", "local"):
                                    self.pump(lambda: evaluate("return results.length;") == 1)
                                    self.assertEqual(evaluate("return results[0].code;"), "cancelled" if kind == "cancel" else "targetChanged")
                                if kind == "cancel" and moment == "snapshot":
                                    # The first worker remains blocked. A later Save
                                    # can complete while the old snapshot is blocked.
                                    later = start(2, chosen / "later.bin")
                                    self.assertTrue(workers[0].is_alive())
                                    later.response(Gtk.ResponseType.ACCEPT)
                                    self.pump(lambda: scheme.attachment_saves.active is None)
                                    workers.append(scheme.attachment_saves.worker)
                                    self.assertTrue(workers[0].is_alive())
                                    self.assertEqual(evaluate("return results[0].result;"), "saved")
                                    self.assertEqual((chosen / "later.bin").read_bytes(), peer.data)
                                if kind == "navigate" and moment == "question":
                                    scheme.view.load_uri(native.ORIGIN + "/?new-document")
                                    self.pump(lambda: scheme.bridge_token is not None)
                                    later = start(2, chosen / "after-navigation.bin")
                                    later.response(Gtk.ResponseType.ACCEPT)
                                    self.pump(lambda: scheme.attachment_saves.active is None)
                                    workers.append(scheme.attachment_saves.worker)
                                    self.assertEqual(evaluate("return results[0].result;"), "saved")
                                    self.assertEqual((chosen / "after-navigation.bin").read_bytes(), peer.data)
                                    self.assertEqual(destination.read_bytes(), b"consented")
                                release.set()
                                continue
                            if kind == "freeArrival":
                                self.pump(lambda: scheme.attachment_saves.active is None)
                                self.assertEqual(evaluate("return results[0].code;"), "destinationChanged")
                                self.assertEqual(destination.read_bytes(), b"unconsented update")
                                continue
                            self.pump(lambda: getattr(scheme.attachment_saves, "question", None) is not None
                                      or scheme.attachment_saves.active is None)
                            question = getattr(scheme.attachment_saves, "question", None)
                            self.assertIsNotNone(question, "only a snapshot-specific native answer grants overwrite consent")
                            self.assertEqual(question.get_property("text"), "替换此文件？" if language == "zh-CN" else "Replace this file?")
                            self.assertEqual(question.get_property("secondary-text"), destination.name)
                            self.assertFalse(question.get_property("secondary-use-markup"))
                            self.assertIs(question.get_default_widget(), question.get_widget_for_response(Gtk.ResponseType.CANCEL))
                            self.assertEqual(len([r for r in peer.requests if "/attachments/" in r[0]]), before)
                            self.assertFalse(list(folder.glob(".happyranch-save-*.part")))
                            if kind == "decline":
                                output = os.environ.get("HAPPYRANCH_SAVE_OUTPUT")
                                if output:
                                    self.pump(question.get_mapped)
                                    painted = []
                                    GLib.timeout_add(100, lambda: (painted.append(True), False)[1])
                                    self.pump(lambda: bool(painted))
                                    image = Gdk.pixbuf_get_from_window(question.get_window(), 0, 0,
                                        question.get_allocated_width(), question.get_allocated_height())
                                    image.savev(str(Path(output) / ("replace-question-" + language + ".png")), "png", [], [])
                                question.response(Gtk.ResponseType.CANCEL)
                                self.pump(dialog.get_sensitive)
                                self.assertIs(scheme.attachment_saves.dialog, dialog)
                                self.assertEqual(len([r for r in peer.requests if "/attachments/" in r[0]]), before)
                                self.assertEqual(destination.read_bytes(), b"consented")
                                dialog.set_current_name("new-name.bin")
                                self.pump(lambda: dialog.get_filename() == str(chosen / "new-name.bin"))
                                dialog.response(Gtk.ResponseType.ACCEPT)
                                workers.append(scheme.attachment_saves.worker)
                            elif kind == "arrival":
                                question.response(Gtk.ResponseType.CANCEL)
                                self.pump(dialog.get_sensitive)
                                self.assertEqual(destination.read_bytes(), b"unconsented update")
                                dialog.response(Gtk.ResponseType.CANCEL)
                            else:
                                if moment == "atQuestion":
                                    mutate()
                                if kind == "folderMove":
                                    folder.rename(root / "moved-folder")
                                    folder.mkdir()
                                    destination.write_bytes(b"replacement folder file")
                                question.response(Gtk.ResponseType.ACCEPT)
                            self.pump(lambda: scheme.attachment_saves.active is None)
                            if kind in ("replace", "edit"):
                                self.assertEqual(evaluate("return results[0].code;"), "destinationChanged")
                                self.assertEqual(destination.read_bytes(), b"unconsented update")
                            elif kind == "decline":
                                self.assertEqual(evaluate("return results[0].result;"), "saved")
                                self.assertEqual((chosen / "new-name.bin").read_bytes(), peer.data)
                            elif kind == "folderMove":
                                self.assertEqual(evaluate("return results[0].result;"), "saved")
                                self.assertEqual((root / "moved-folder" / destination.name).read_bytes(), peer.data)
                                self.assertEqual(destination.read_bytes(), b"replacement folder file")
                    finally:
                        release.set()
                        scheme.close()
                        # Explicit recovery only after the shutdown assertions:
                        # the old-production red proof must not strand Python.
                        if scheme.attachment_saves.active is not None:
                            scheme.attachment_saves.active["decision"].set()
                        if scheme.attachment_saves.worker is not None:
                            workers.append(scheme.attachment_saves.worker)
                        for worker in workers:
                            worker.join(2)
                            self.assertFalse(worker.is_alive())
                        context = GLib.MainContext.default()
                        while context.pending():
                            context.iteration(False)
                        for handle in handles:
                            assert_folder_closed(handle, "late/declined snapshot folder handle must close")
                        window.destroy()
                        scheme = window = None
                        if closing:
                            type(self).app = Gtk.Application(application_id="org.happyranch.ClientSmoke")
                            self.assertTrue(self.app.register(None))
                        import gc
                        gc.collect()

    def test_main_bridge_status_event_and_frame_navigation_refusal(self) -> None:
        from app_scheme_webkit import AppScheme, ORIGIN
        import app_scheme_webkit as main_owner
        with tempfile.TemporaryDirectory(prefix="hr-main-bridge-") as directory:
            root = Path(directory)
            spec = importlib.util.spec_from_file_location("webkit_locale", Path(__file__).with_name("app_locale.py"))
            store = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(store)
            environment = patch.dict(os.environ, XDG_CONFIG_HOME=str(root / "config"), LANG="en_US.UTF-8")
            environment.start()
            self.addCleanup(environment.stop)
            dependency = patch.object(main_owner, "_locale", store, create=True)
            dependency.start()
            self.addCleanup(dependency.stop)
            bundle = root / "bundle"
            bundle.mkdir()
            (bundle / "index.html").write_text('<!doctype html><title>Synthetic Main</title><script src="/early.js"></script><p>Main</p>')
            (bundle / "early.js").write_text("window.early=null;happyranchConnection.call('app.status','{}').then(raw=>early=JSON.parse(raw));")
            scheme = AppScheme(bundle, None, root / "data")
            window = Gtk.ApplicationWindow(application=self.app)
            window.add(scheme.view)
            window.show_all()
            try:
                def evaluate(source: str) -> object:
                    values = []
                    def done(view: object, result: object, _data: object) -> None:
                        values.append(json.loads(view.call_async_javascript_function_finish(result).to_json(0)))
                    scheme.view.call_async_javascript_function(source, -1, None, None, None, None, done, None)
                    self.pump(lambda: bool(values))
                    return values[0]
                scheme.view.load_uri(ORIGIN + "/")
                self.pump(lambda: scheme.bridge_token is not None)
                self.assertTrue(evaluate("return typeof window.webkit?.messageHandlers?.appBridge === 'undefined';"))
                self.pump(lambda: evaluate("return window.early!==null;"))
                self.assertEqual(evaluate("return window.early.schema;"), 2)
                status = evaluate("return JSON.parse(await happyranchConnection.call('app.status','{}'));")
                self.assertEqual((status["schema"], status["state"], status["target"]), (2, "no_target", None))
                evaluate("window.localeLog=[];window.offLocale=happyranchConnection.on('app.stateChanged',raw=>localeLog.push(['event',JSON.parse(raw).locale]));return null;")
                self.pump(lambda: evaluate("return localeLog.length;") == 1)
                evaluate("localeLog=[];for(const locale of ['zh-CN','en']) happyranchConnection.call('app.locale.set',JSON.stringify({schema:2,locale})).then(raw=>localeLog.push(['reply',JSON.parse(raw).locale]));return null;")
                self.pump(lambda: evaluate("return localeLog.length;") == 4)
                self.assertEqual(evaluate("return localeLog;"), [
                    ["reply", {"current": "zh-CN", "persisted": True}], ["event", {"current": "zh-CN", "persisted": True}],
                    ["reply", {"current": "en", "persisted": True}], ["event", {"current": "en", "persisted": True}]])
                self.pump(lambda: not main_owner._locale_process.busy)
                path = root / "config/happyranch/locale"
                self.assertEqual(path.read_bytes(), b"en\n")
                with patch.object(store.os, "replace", side_effect=OSError("synthetic write failure")):
                    evaluate("localeLog=[];happyranchConnection.call('app.locale.set','{\"schema\":2,\"locale\":\"zh-CN\"}').then(raw=>localeLog.push(['reply',JSON.parse(raw).locale]));return null;")
                    self.pump(lambda: evaluate("return localeLog.length;") == 2)
                self.assertEqual(evaluate("return localeLog;"), [[kind, {"current": "zh-CN", "persisted": False}] for kind in ("reply", "event")])
                self.assertEqual(path.read_bytes(), b"en\n")
                self.pump(lambda: not main_owner._locale_process.busy)
                self.assertEqual(evaluate("try {await happyranchConnection.call('app.locale.set','{\"schema\":2,\"locale\":\"en\",\"locale\":\"zh-CN\"}');return null;}catch(raw){return JSON.parse(raw);}"),
                    {"code": "invalidRequest", "effect": "none", "recovery": "none"})
                self.assertEqual(evaluate("return localeLog.length;"), 2)
                self.assertEqual(path.read_bytes(), b"en\n")
                evaluate("offLocale();return null;")
                self.pump(lambda: not scheme.subscribed)
                self.assertEqual(evaluate("return JSON.parse(await happyranchConnection.call('app.locale.set','{\"schema\":2,\"locale\":\"en\"}')).locale;"),
                    {"current": "en", "persisted": True})
                self.pump(lambda: not main_owner._locale_process.busy)
                self.assertEqual(evaluate("return localeLog.length;"), 2, "unsubscribed setter must drain without publication")
                calls = []
                def dispatch(command: str, document: object, finish: object, **args: object) -> None:
                    calls.append((command, document, args))
                    finish(None, {"code": "incompatible", "side": "host"} if command == "client.commitSwitch"
                           else "owner_save_unknown")
                scheme.client_dispatch = dispatch
                self.assertEqual(evaluate("try {await happyranchConnection.call('client.commitSwitch','{}');return null;}"
                    " catch(raw) {return JSON.parse(raw);}"),
                    {"code": "incompatible", "side": "host", "effect": "none", "recovery": "refresh"})
                self.assertEqual(evaluate("try {await happyranchConnection.call('client.connectSaved',"
                    "'{\"computerRef\":\"opaque-saved-ref\"}');return null;} catch(raw) {return JSON.parse(raw).code;}"),
                    "owner_save_unknown")
                self.assertEqual(calls, [("client.commitSwitch", scheme.document, {}),
                    ("client.connectSaved", scheme.document, {"computerRef": "opaque-saved-ref"})])
                self.assertEqual(evaluate("try {await happyranchConnection.call('client.commitSwitch','{\"invite\":\"synthetic\"}');"
                    "return null;} catch(raw) {return JSON.parse(raw).code;}"), "unsupportedCommand")
                self.assertEqual(len(calls), 2)
                evaluate("window.events=[];window.unsubscribe=happyranchConnection.on('app.stateChanged', raw=>events.push(JSON.parse(raw)));return null;")
                self.pump(lambda: scheme.subscribed)
                scheme.select_target(None, owner_saves=())
                self.pump(lambda: evaluate("return events.some(item=>item.generation!==" + json.dumps(status["generation"]) + ");"))
                self.assertEqual(evaluate("return events.at(-1);"), scheme.status())
                evaluate("const frame=document.createElement('iframe');frame.srcdoc='<script>parent.happyranchConnection.call(\"app.status\",\"{}\")<\\/script>';document.body.append(frame);return null;")
                self.pump(lambda: scheme.bridge_token is None)
                self.assertFalse(scheme.subscribed)
                self.assertEqual(evaluate("try {await happyranchConnection.call('app.status','{}');return 'admitted';} catch (raw) {return JSON.parse(raw).code;}"), "documentChanged")
                self.assertEqual(evaluate("try {await happyranchConnection.call('client.commitSwitch','{}');return 'admitted';}"
                    " catch(raw) {return JSON.parse(raw).code;}"), "documentChanged")
                self.assertEqual(len(calls), 2)
                scheme.view.load_uri(ORIGIN + "/")
                self.pump(lambda: scheme.bridge_token is not None)
                scheme.view.load_uri("about:blank")
                self.pump(lambda: scheme.bridge_token is None)
            finally:
                scheme.close()
                window.destroy()

    def test_host_invite_sheet_copy_expiry_and_close(self):
        parent = Gtk.ApplicationWindow(application=self.app)
        self.addCleanup(parent.destroy)
        invite, expiry = getattr(self, "refresh_issue", (INVITE, int(time.time()) + 200))
        for chinese in (False, True):
            owner = SimpleNamespace(Gtk=Gtk, GLib=GLib, window=parent, invite_sheet=None,
                                    tr=lambda en, zh: zh if chinese else en)
            clipboard = Gtk.Clipboard.get_default(parent.get_display())
            for close in (False, True):
                primary = Gtk.Clipboard.get(Gdk.SELECTION_PRIMARY)
                primary.set_text("other-app-primary", -1)
                clipboard.set_text("other-app-content", -1)
                sheet = connection_owner.InviteSheet(owner, invite, expiry, time.monotonic() + 120)
                owner.invite_sheet = sheet
                self.addCleanup(sheet.close)
                self.assertEqual(sheet.label.get_text(), invite)
                # Exercise GTK's real focus and key-binding handlers, including
                # the label action shared by Ctrl+C and its context Copy.
                for action in ("focus", "select-all", "ctrl-a", "ctrl-c", "label-copy"):
                    if action == "focus":
                        sheet.label.grab_focus()
                    elif action == "select-all":
                        sheet.label.select_region(0, -1)
                    elif action in ("ctrl-a", "ctrl-c"):
                        key = Gdk.KEY_a if action == "ctrl-a" else Gdk.KEY_c
                        event = Gdk.Event.new(Gdk.EventType.KEY_PRESS)
                        event.window = sheet.dialog.get_window()
                        event.send_event = True
                        event.time = Gdk.CURRENT_TIME
                        event.state = Gdk.ModifierType.CONTROL_MASK
                        event.keyval = key
                        event.set_device(parent.get_display().get_default_seat().get_keyboard())
                        sheet.dialog.emit("key-press-event", event)
                    else:
                        sheet.label.emit("copy-clipboard")
                    for selection, expected in ((primary, "other-app-primary"),
                                                (clipboard, "other-app-content")):
                        with self.subTest(chinese=chinese, close=close, action=action, selection=expected):
                            self.assertEqual(selection.wait_for_text(), expected)
                    self.assertFalse(sheet.copied)
                with self.subTest(chinese=chinese, close=close, label="flags"):
                    self.assertFalse(sheet.label.get_selectable())
                    self.assertFalse(sheet.label.get_can_focus())
                    self.assertIsNot(sheet.dialog.get_focus(), sheet.label)
                with patch.object(connection_owner.time, "time", return_value=expiry - 125):
                    self.assertTrue(sheet.tick())
                self.assertIn("2:05", sheet.expiry.get_text())
                self.assertIn(time.strftime("%Y-%m-%d", time.localtime(expiry)), sheet.expiry.get_text())
                labels = [w.get_text() for w in sheet.dialog.get_content_area().get_children() if isinstance(w, Gtk.Label)]
                self.assertTrue(any(("Linux 机主" if chinese else "Linux owner") in text for text in labels))
                self.assertTrue(any(("关闭不会取消" if chinese else "Closing does not cancel") in text for text in labels))
                self.assertEqual(sheet.dialog.get_default_widget(), sheet.dialog.get_widget_for_response(Gtk.ResponseType.CLOSE))
                sheet.copy.clicked()
                self.assertTrue(sheet.copied)
                self.assertEqual(clipboard.wait_for_text(), invite)
                with self.subTest(chinese=chinese, close=close, action="explicit-copy-primary"):
                    self.assertEqual(primary.wait_for_text(), "other-app-primary")
                if close:
                    sheet.dialog.response(Gtk.ResponseType.CLOSE)
                    self.assertIsNone(owner.invite_sheet)
                else:
                    with patch.object(connection_owner.time, "time", return_value=expiry):
                        self.assertFalse(sheet.tick())
                    self.assertEqual(sheet.expiry.get_text(), "邀请已过期" if chinese else "Invite expired")
                self.assertEqual((sheet.text, sheet.label.get_text()), ("", ""))
                self.assertFalse(sheet.copy.get_sensitive())
                self.assertFalse(sheet.copied)
                self.assertNotEqual(clipboard.wait_for_text(), invite)
                with self.subTest(chinese=chinese, close=close, action="ending-primary"):
                    self.assertEqual(primary.wait_for_text(), "other-app-primary")
                sheet.close()
            for ending in ("close", "expiry"):
                sheet = connection_owner.InviteSheet(owner, invite, expiry, time.monotonic() + 120)
                owner.invite_sheet = sheet
                self.addCleanup(sheet.close)
                sheet.copy.clicked()
                clipboard.set_text("new-other-app-content", -1)
                if ending == "close":
                    sheet.close()
                else:
                    with patch.object(connection_owner.time, "time", return_value=expiry):
                        sheet.tick()
                self.assertEqual(clipboard.wait_for_text(), "new-other-app-content")
                sheet.close()
            for deadline, expires_at in ((0, expiry), (time.monotonic() + 120, 0)):
                with self.assertRaises(ValueError):
                    connection_owner.InviteSheet(owner, invite, expires_at, deadline)
                self.assertIsNone(owner.invite_sheet)

        # The helper request has completed, but the native invite belongs to
        # its original document until that document retires.
        bridge = connection_owner.HostBridge.__new__(connection_owner.HostBridge)
        bridge.Gtk, bridge.GLib, bridge.tr = Gtk, GLib, lambda en, zh: en
        bridge.subscribers, bridge.host_timer, bridge.invite_sheet = {}, None, None
        bridge.enable_subscribers, bridge.enable_owner, bridge.enable_observer = {}, None, None
        document = bridge.operation_owner = object()
        bridge.cancel_request = None
        bridge.show_invite(invite, expiry, time.monotonic() + 120, parent)
        sheet = bridge.invite_sheet
        self.addCleanup(sheet.close)
        bridge.operation_owner = None
        sheet.copy.clicked()
        bridge.detach(object())
        self.assertEqual(sheet.label.get_text(), invite)
        bridge.detach(document)
        self.assertEqual((sheet.text, sheet.label.get_text()), ("", ""))
        self.assertFalse(sheet.dialog.get_visible())
        self.assertNotEqual(sheet.clipboard.wait_for_text(), invite)

    def test_updated_target_requires_native_confirmation(self):
        invite = SimpleNamespace(home_id="synthetic-home", control_plane_id="control", home_endpoint="100.64.0.2:443",
                                 control_url="https://control.invalid", dial_ip="192.168.1.41", ca_der=b"synthetic-DER")
        for accept in (False, True):
            consent = []
            self.ui.recovery_target(invite, consent.append)
            dialog = self.ui.prompt
            label = next(widget for widget in dialog.get_content_area().get_children() if isinstance(widget, Gtk.Label))
            for field in (invite.home_id, invite.control_plane_id, invite.control_url, invite.dial_ip,
                          invite.home_endpoint, hashlib.sha256(invite.ca_der).hexdigest()):
                self.assertIn(field, label.get_text())
            self.assertIn("invitation will not be redeemed", label.get_text())
            self.assertEqual(dialog.get_default_widget(), dialog.get_widget_for_response(Gtk.ResponseType.CANCEL))
            self.assertEqual(consent, [])
            dialog.response(Gtk.ResponseType.OK if accept else Gtk.ResponseType.CANCEL)
            self.assertEqual(consent, [accept])

    def test_native_prompt_defaults(self):
        pasted = []
        self.ui.paste(pasted.append)
        self.assertIsNotNone(self.ui.prompt)
        entry = next(widget for widget in self.ui.prompt.get_content_area().get_children()
                     if isinstance(widget, Gtk.Entry))
        self.assertFalse(entry.get_visibility())
        entry.set_text("synthetic-invite-canary")
        self.ui.prompt.response(Gtk.ResponseType.CANCEL)
        self.assertEqual(pasted, [None])
        self.assertEqual(entry.get_text(), "")
        consent = []
        self.ui.target(SimpleNamespace(home_id="synthetic-home", control_plane_id="control", home_endpoint="home:443", ca_der=b"synthetic-DER"),
                       lambda *args: consent.append(args))
        save = next(w for w in self.ui.prompt.get_content_area().get_children() if isinstance(w, Gtk.CheckButton))
        self.assertFalse(save.get_active())
        save.set_active(True)
        self.ui.prompt.response(Gtk.ResponseType.OK)
        self.assertEqual(consent, [(True, True)])
        results = []
        self.ui.confirm_stop("synthetic-host", results.append)
        self.ui.prompt.response(Gtk.ResponseType.CANCEL)
        self.assertEqual(results, [False])


        with tempfile.TemporaryDirectory() as directory:
            prefix = Path(directory)
            desktop = prefix / 'share/happyranch/desktop'
            desktop.mkdir(parents=True)
            for version in ('v1', 'v2'):
                (desktop / f'native-connection-bridge.{version}.json').write_bytes(
                    (Path(__file__).parents[3] / f'protocol/native-connection-bridge.{version}.json').read_bytes())
            parent = Gtk.ApplicationWindow(application=self.app)
            self.addCleanup(parent.destroy)
            self.ui.parent = parent
            for locale in ('en', 'zh-CN'):
                self.ui.tr = lambda en, zh: zh if locale == 'zh-CN' else en
                bridge = connection_owner.HostBridge(self.ui, prefix, self.ui.tr)
                results = []
                with patch.object(connection_owner._contract, 'request_host') as dispatch:
                    bridge.host_request('RefreshHomeAddress', lambda *args: results.append(args),
                        owner=self, current=lambda: True, window=parent, main_action=True)
                    dialog = self.ui.prompt
                    self.assertIsNotNone(dialog)
                    self.pump(lambda: dialog.get_mapped())
                    self.assertIs(dialog.get_default_widget(), dialog.get_widget_for_response(Gtk.ResponseType.CANCEL))
                    dispatch.assert_not_called()
                    target = os.environ.get('REFRESH_NATIVE_SCREENSHOTS')
                    if target:
                        destination = Path(target)
                        destination.mkdir(parents=True, exist_ok=True)
                        painted = []
                        dialog.queue_draw()
                        GLib.timeout_add(200, lambda: (painted.append(True), False)[1])
                        self.pump(lambda: bool(painted))
                        dialog.get_display().sync()
                        width, height = dialog.get_window().get_width(), dialog.get_window().get_height()
                        pixbuf = Gdk.pixbuf_get_from_window(dialog.get_window(), 0, 0, width, height)
                        self.assertIsNotNone(pixbuf)
                        pixbuf.savev(str(destination / ('native-confirmation-' + locale + '.png')), 'png', [], [])
                    dialog.response(Gtk.ResponseType.CANCEL)
                    dispatch.assert_not_called()
                    self.assertEqual(results, [(None, 'permissionDenied', 'none', 'nativePermission')])
                    self.assertFalse(bridge.busy)


if __name__ == "__main__":
    unittest.main(verbosity=2)
