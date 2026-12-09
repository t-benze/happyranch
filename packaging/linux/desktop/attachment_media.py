"""Opt-in native media: explicit Gst graph, bounded RangeReader, GTK overlay.

Nothing imports Gst until the enabled capability is inspected. GTK never waits
for a pipeline or reader. Streaming/control workers never wait for GTK.
"""
from __future__ import annotations

import importlib.util
import json
import math
from pathlib import Path
import re
import secrets
import sys
import threading
import time
from types import ModuleType

_spec = importlib.util.spec_from_file_location("_happyranch_attachment_transfer", Path(__file__).with_name("attachment_transfer.py"))
_transfer = sys.modules.get(_spec.name)
if _transfer is None:
    _transfer = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(_transfer)
    sys.modules[_spec.name] = _transfer

COMMANDS = frozenset("attachment.media." + name for name in (
    "register", "play", "pause", "seek", "volume", "surface", "retire"))
EVENT = "attachment.media.state"
READ = 65536
MAX_PULL = 2097152
METADATA = 8388608
PACKET = 524288
ELEMENTS = ("appsrc", "typefind", "wavparse", "mpegaudioparse", "mpg123audiodec",
            "matroskademux", "qtdemux", "vp8dec", "vp9dec", "opusdec", "queue",
            "audioconvert", "audioresample", "volume", "pulsesink", "videoconvert", "gdkpixbufsink", "capsfilter")
_process = ModuleType("_happyranch_attachment_players")
_process.slot = threading.BoundedSemaphore(1)
_process = sys.modules.setdefault(_process.__name__, _process)


def number(value: object, low: float, high: float) -> bool:
    return type(value) in (int, float) and low <= value <= high and math.isfinite(value)


def arguments(raw: str) -> object:
    """Same closed JSON rules, with finite fractional media coordinates/time."""
    if len(raw.encode("utf-8")) > 3072:
        raise ValueError("media argument limit")
    def pairs(items: list) -> dict:
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError("duplicate media key")
            result[key] = value
        return result
    def constant(_value: str) -> None:
        raise ValueError("nonfinite media number")
    def walk(item: object, depth: int = 0) -> None:
        if depth > 16:
            raise ValueError("media argument depth")
        if isinstance(item, str):
            item.encode("utf-8", errors="strict")
        elif isinstance(item, dict):
            for key, value in item.items():
                walk(key, depth + 1)
                walk(value, depth + 1)
        elif isinstance(item, list):
            for value in item:
                walk(value, depth + 1)
        elif isinstance(item, float) and not math.isfinite(item):
            raise ValueError("nonfinite media number")
    value = json.loads(raw, object_pairs_hook=pairs, parse_constant=constant)
    walk(value)
    return value


class MediaBridge:
    """One registration process-wide, including players still retiring."""

    def __init__(self, app: object) -> None:
        self.app = app
        self.active = None
        self.subscribed = False
        self.retired: set[str] = set()
        self.Gst = None
        self.availability = None
        self.overlay = self.layer = None
        self.gtk_thread = threading.get_ident()

    def status(self) -> dict:
        if self.availability is None:
            reason = None
            try:
                import gi
                try:
                    gi.require_version("Gst", "1.0")
                    from gi.repository import Gst
                except (ValueError, ImportError):
                    reason = "typelibMissing"
                if reason is None:
                    Gst.init(None)
                    if any(Gst.ElementFactory.find(name) is None for name in ELEMENTS):
                        reason = "elementsMissing"
                    else:
                        self.Gst = Gst
            except (ImportError, OSError, RuntimeError):
                reason = "bindingsMissing"
            self.availability = {"version": 1, "available": reason is None, "reason": reason}
        return dict(self.availability)

    def attach(self) -> object:
        """GTK logical coordinates; GDK applies device scale, WebKit zoom is ours."""
        Gtk, view = self.app.Gtk, self.app.view
        self.overlay = Gtk.Overlay()
        self.overlay.add(view)
        self.layer = Gtk.Fixed()
        self.layer.set_can_focus(False)
        self.layer.set_hexpand(True)
        self.layer.set_vexpand(True)
        self.overlay.add_overlay(self.layer)
        self.overlay.set_overlay_pass_through(self.layer, True)
        for signal in ("size-allocate", "notify::zoom-level", "notify::scale-factor", "hide", "unmap", "map"):
            view.connect(signal, lambda *_: self.render())
        view.connect("show", lambda *_: self.render())
        return self.overlay

    def remove(self, player: object) -> bool:
        if player.image is not None:
            parent = player.image.get_parent()
            if parent is not None:
                parent.remove(player.image)
            player.image.destroy()
            player.image = None
        return False

    def retire(self, reason: str, *, document: bool = True) -> None:
        # Called both by GTK and local-service supervision. No synchronous GTK
        # work off its thread, no Gst call under the target ownership lock.
        with self.app.target_lock:
            player = self.active
            if document:
                self.subscribed = False
            if document or reason == "targetChanged":
                self.retired.clear()
            if player is not None:
                player.reader.cancel(reason)  # BEFORE waking any waiter.
                player.delivery.cancel()
                player.stop.set()
                player.wake.set()
        if player is not None:
            if threading.get_ident() == self.gtk_thread:
                self.remove(player)
            else:
                self.app.GLib.idle_add(self.remove, player)

    def tick(self, player: object) -> bool:
        return self.active is player and self.render()

    def render(self) -> bool:
        player = self.active
        if player is None:
            return False
        if player.stop.is_set() or player.done.is_set() or player.error is not None:
            self.remove(player)
        elif player.image is not None:
            view = self.app.view
            with player.lock:
                rect, sink = player.rect, player.video_sink
            visible = rect is not None and rect["visible"] and view.get_mapped()
            if not visible or sink is None:
                player.image.hide()
                player.paint_key = None
            else:
                zoom = view.get_zoom_level()
                x, y = round(rect["x"] * zoom), round(rect["y"] * zoom)
                width, height = round(rect["width"] * zoom), round(rect["height"] * zoom)
                right, bottom = min(x + width, view.get_allocated_width()), min(y + height, view.get_allocated_height())
                left, top = max(0, x), max(0, y)
                frame = sink.get_property("last-pixbuf")
                if frame is None or right <= left or bottom <= top:
                    player.image.hide()
                    player.paint_key = None
                else:
                    # Bound native display copies too. Larger placements retain
                    # their rectangle but render at most a 1920x1080 image.
                    fit = min(width / frame.get_width(), height / frame.get_height(),
                              1920 / frame.get_width(), 1080 / frame.get_height())
                    w, h = max(1, round(frame.get_width() * fit)), max(1, round(frame.get_height() * fit))
                    key = (hash(frame), x, y, w, h, left, top, right, bottom)
                    if key != player.paint_key:
                        from gi.repository import GdkPixbuf
                        scaled = frame.scale_simple(w, h, GdkPixbuf.InterpType.BILINEAR) if (w, h) != (frame.get_width(), frame.get_height()) else frame
                        px, py = x + (width - w) // 2, y + (height - h) // 2
                        cx, cy = max(left, px), max(top, py)
                        cw, ch = min(right, px + w) - cx, min(bottom, py + h) - cy
                        if cw > 0 and ch > 0:
                            clipped = scaled.new_subpixbuf(cx - px, cy - py, cw, ch)
                            player.image.set_from_pixbuf(clipped)
                            self.layer.move(player.image, cx, cy)
                            player.image.show()
                        else:
                            player.image.hide()
                        player.paint_key = key
        if self.subscribed and player.current():
            raw = json.dumps(player.snapshot())
            if raw != player.published and not player.event_pending:
                player.published = raw
                player.event_pending = True
                def delivered(view: object, result: object, _data: object) -> None:
                    player.event_pending = False
                    try:
                        view.call_async_javascript_function_finish(result)
                    except self.app.GLib.Error:
                        pass
                if not self.app.emit_event(EVENT, raw, delivered, player.delivery):
                    player.event_pending = False
        return not player.stop.is_set() and (not player.done.is_set() or player.event_pending)

    def command(self, item: dict, value: object, reply: object) -> None:
        app = self.app

        def reject(code: str, recovery: str = "none", **extra: object) -> None:
            reply.return_error_message(json.dumps(dict(code=code, effect="none", recovery=recovery, **extra)))

        def finish(result: dict) -> None:
            reply.return_value(app.JSC.Value.new_string(value.get_context(), json.dumps(result)))

        if not getattr(app, "attachment_media_enabled", False):
            reject("unsupportedCommand")
            return
        if set(item) != {"token", "command", "data"} or type(item["data"]) is not str:
            raise ValueError("invalid media envelope")
        args = arguments(item["data"])
        action = item["command"].rsplit(".", 1)[-1]
        extra = {"register": {"path", "sizeBytes", "expectedETag", "targetGeneration"},
                 "seek": {"seconds", "seekSequence"}, "volume": {"level", "muted"},
                 "surface": {"x", "y", "width", "height", "visible"}}
        expected = {"version"} | (extra["register"] if action == "register" else {"handle"} | extra.get(action, set()))
        if (type(args) is not dict or set(args) != expected or type(args["version"]) is not int or args["version"] != 1):
            raise ValueError("invalid media arguments")
        if action == "register":
            try:
                path = _transfer.attachment_path(args["path"])
            except _transfer.AttachmentError:
                raise ValueError("invalid media path") from None
            if (type(args["sizeBytes"]) is not int or not 0 <= args["sizeBytes"] <= 1000000000
                    or type(args["targetGeneration"]) is not str
                    or args["expectedETag"] is not None and (type(args["expectedETag"]) is not str
                        or not re.fullmatch(r'"sha256-[a-f0-9]{64}"', args["expectedETag"]))):
                raise ValueError("invalid media source")
            status = self.status()
            if not status["available"]:
                reject("unavailable", reason=status["reason"])
                return
            with app.target_lock:
                if args["targetGeneration"] != app.generation or app.daemon is None:
                    reject("stateChanged", "refresh")
                    return
                if (self.active is not None and not self.active.done.is_set()
                        or not _process.slot.acquire(blocking=False)):
                    reject("busy", "explicitRetry")
                    return
                try:
                    if self.active is not None:
                        self.retire("cancelled", document=False)
                    player = Player(self, args, path)
                    self.active = player
                    if self.layer is not None:
                        player.image = app.Gtk.Image()
                        player.image.set_can_focus(False)
                        player.image.set_no_show_all(True)
                        self.layer.put(player.image, 0, 0)
                    threading.Thread(target=player.run, name="attachment-media-control", daemon=False).start()
                except Exception:
                    _process.slot.release()
                    raise
            app.GLib.timeout_add(16, self.tick, player)
            finish(player.snapshot())
            return
        handle = args["handle"]
        if type(handle) is not str or not re.fullmatch(r"[a-f0-9]{32}", handle):
            raise ValueError("invalid media handle")
        if action == "retire" and handle in self.retired:
            finish(dict(version=1, handle=handle, retired=True))
            return
        player = self.active
        if player is None or handle != player.handle or not player.current():
            reject("stateChanged", "refresh")
            return
        if action == "seek" and (not number(args["seconds"], 0, 1000000000)
                or type(args["seekSequence"]) is not int or not 0 <= args["seekSequence"] <= 9007199254740991):
            raise ValueError("invalid media seek")
        if action == "volume" and (not number(args["level"], 0, 1) or type(args["muted"]) is not bool):
            raise ValueError("invalid media volume")
        if action == "surface" and (type(args["visible"]) is not bool
                or not all(number(args[k], -32768 if k in {"x", "y"} else 0, 32768) for k in ("x", "y", "width", "height"))):
            raise ValueError("invalid media surface")
        if action == "retire":
            if len(self.retired) >= 64:
                self.retired.pop()
            self.retired.add(handle)
            self.retire("cancelled", document=False)
            finish(dict(version=1, handle=handle, retired=True))
            return
        with player.lock:
            if action in {"play", "pause"}:
                player.intent = "playing" if action == "play" else "paused"
                if action == "play" and player.ended:
                    player.replay = True
            elif action == "seek":
                if player.duration is None or not player.seekable:
                    reject("unavailable", "explicitRetry", reason="seekUnavailable")
                    return
                if args["seekSequence"] > player.seek_sequence:
                    player.seek_sequence = args["seekSequence"]
                    player.pending_seek = (player.seek_sequence, min(args["seconds"], player.duration))
                    # This explicit seek supersedes any earlier EOS replay.
                    player.replay = False
                    player.seeking = True
            elif action == "volume":
                player.level, player.muted = args["level"], args["muted"]
            elif action == "surface":
                player.rect = {key: args[key] for key in ("x", "y", "width", "height", "visible")}
            player.sequence += 1
            player.wake.set()
        if action == "surface":
            self.render()
        finish(player.snapshot())


class Player:
    def __init__(self, bridge: MediaBridge, args: dict, path: str) -> None:
        self.bridge, self.app = bridge, bridge.app
        app = self.app
        self.document, self.token, self.generation, self.target = app.document, app.bridge_token, app.generation, app.daemon
        self.stop, self.done, self.wake = threading.Event(), threading.Event(), threading.Event()
        self.lock = threading.RLock()
        self.delivery = app.Gio.Cancellable()
        self.event_pending = False
        self.handle = secrets.token_hex(16)
        self.size, self.expected_etag = args["sizeBytes"], args["expectedETag"]
        self.path = path
        self.reader = _transfer.RangeReader(self.target, path, current=self.current, owner_lock=app.target_lock,
            expected=(self.size, self.expected_etag) if self.expected_etag is not None else None)
        self.sequence, self.seek_sequence = 1, -1
        self.last_snapshot = None
        self.intent, self.error = "paused", None
        self.preparing, self.buffering, self.seeking, self.ended = True, True, False, False
        self.time, self.duration, self.seekable, self.video_size = 0.0, None, False, None
        self.level, self.muted, self.rect = 1.0, False, None
        self.pending_seek, self.replay = None, False
        self.pipeline = self.source = self.video_sink = self.volume = None
        self.image = self.paint_key = self.published = None
        self.offset, self.read_epoch, self.metadata_bytes, self.read_bytes = 0, 0, 0, 0
        self.read_started = None
        self.application_peak = 0
        self.tracks: set[str] = set()

    def current(self) -> bool:
        app = self.app
        return (self.bridge.active is self and not self.stop.is_set() and not app.closed and self.document == app.document
                and self.token == app.bridge_token and self.generation == app.generation and self.target is app.daemon)

    def snapshot(self) -> dict:
        with self.lock:
            state = dict(version=1, handle=self.handle, intent=self.intent,
                        preparing=self.preparing, buffering=self.buffering, seeking=self.seeking,
                        seekSequence=None if self.seek_sequence < 0 else self.seek_sequence,
                        time=self.time, duration=self.duration, seekable=self.duration is not None and self.seekable,
                        video=self.video_size, ended=self.ended, error=self.error, level=self.level, muted=self.muted)
            if self.last_snapshot is not None and state != self.last_snapshot:
                self.sequence += 1
            self.last_snapshot = dict(state)
            return {**state, "sequence": self.sequence}

    def fail(self, category: str) -> None:
        with self.lock:
            if self.error is None and not self.stop.is_set():
                self.error = category
                self.preparing = self.buffering = self.seeking = False
                self.sequence += 1
        # Never acquire target_lock while holding the state lock GTK reads.
        if self.error is not None:
            self.reader.cancel()
            self.wake.set()

    def need_data(self, source: object, requested: int) -> None:
        Gst = self.bridge.Gst
        if self.stop.is_set() or self.error is not None:
            return
        length = READ if requested == 4294967295 else requested
        if not 1 <= length <= MAX_PULL:
            self.fail("unsupported")
            return
        # One preallocated exact-length Gst pull buffer; fill with sequential
        # 64KiB validated slices, never an additional 2MiB Python aggregate.
        start, epoch, reader = self.offset, self.read_epoch, self.reader
        length = min(length, max(0, self.size - start))
        if not length:
            source.emit("end-of-stream")
            return
        buffer = Gst.Buffer.new_allocate(None, length, None)
        filled = 0
        self.read_started = time.monotonic()
        try:
            while filled < length:
                reader.check()
                if epoch != self.read_epoch:
                    return
                wanted = min(READ, length - filled)
                if self.preparing and self.metadata_bytes + wanted > METADATA:
                    self.fail("unsupported")
                    return
                data = reader.read(start + filled, wanted)
                if epoch != self.read_epoch:
                    return
                if reader.total != self.size or self.expected_etag is not None and reader.etag != self.expected_etag:
                    self.fail("sourceChanged")
                    return
                self.expected_etag = reader.etag
                # Include network piece, reader slice, GI fill copy, the whole
                # pull buffer, appsrc's queued bytes and BOTH compressed queues
                # including threshold overshoot and a blocked incoming packet in the high water.
                owned = length + source.get_property("current-level-bytes") + 3 * READ + 2 * (READ + 2 * PACKET)
                self.application_peak = max(self.application_peak, owned)
                if owned > METADATA or len(data) != wanted:
                    self.fail("internal")
                    return
                buffer.fill(filled, data)
                filled += len(data)
                self.read_bytes += len(data)
                if self.preparing:
                    self.metadata_bytes += len(data)
                del data
            if epoch != self.read_epoch:
                return
            buffer.offset, buffer.offset_end = start, start + filled
            self.offset = start + filled
            source.emit("push-buffer", buffer)
        except _transfer.AttachmentError as exc:
            if epoch != self.read_epoch:
                return
            code = str(exc)
            self.fail("busy" if code == "busy" else "access" if code in {
                "authenticationRequired", "accessDenied", "notFound"} else "sourceChanged" if code in {
                "sourceChanged", "invalidResponse", "incompleteBody", "rangeNotSatisfiable"} else "connection")
        except Exception:
            self.fail("internal")
        finally:
            if epoch == self.read_epoch:
                self.read_started = None

    def seek_data(self, _source: object, offset: int) -> bool:
        if self.stop.is_set() or self.error is not None or not 0 <= offset <= self.size:
            return False
        with self.app.target_lock:
            if self.stop.is_set() or self.error is not None:
                return False
            # An obsolete blocking read is cancelled before exposing a new
            # reader. need-data is serialized by appsrc; epochs drop its late
            # completion without another read or push. Identity stays pinned.
            self.reader.cancel()
            self.reader = _transfer.RangeReader(self.target, self.path, current=self.current,
                owner_lock=self.app.target_lock,
                expected=(self.size, self.expected_etag) if self.expected_etag is not None else None)
            self.offset = offset
            self.read_started = None
            self.read_epoch += 1
        return True

    def element(self, name: str) -> object:
        element = self.bridge.Gst.ElementFactory.make(name, None)
        if element is None:
            raise RuntimeError("missing media element")
        self.pipeline.add(element)
        return element

    def link_track(self, pad: object, caps: object = None) -> None:
        Gst = self.bridge.Gst
        try:
            caps = caps or pad.get_current_caps() or pad.query_caps(None)
            info = caps.get_structure(0)
            name = info.get_name()
            codec = None
            if name == "audio/x-raw":
                if info.get_value("format") not in {"U8", "S16LE", "S24LE", "S32LE", "F32LE", "F64LE"}:
                    raise ValueError("unsupported PCM")
            elif name == "audio/mpeg" and info.get_value("mpegversion") == 1 and info.get_value("layer") == 3:
                codec = "mpg123audiodec"
            elif name == "audio/x-opus":
                codec = "opusdec"
            elif name in {"video/x-vp8", "video/x-vp9"}:
                codec = "vp8dec" if name == "video/x-vp8" else "vp9dec"
            else:
                raise ValueError("unsupported track")
            video = name.startswith("video/")
            kind = "video" if video else "audio"
            if kind in self.tracks:
                raise ValueError("multiple tracks")
            self.tracks.add(kind)
            if video:
                w, h = info.get_value("width"), info.get_value("height")
                if type(w) is not int or type(h) is not int or not 1 <= w <= 1920 or not 1 <= h <= 1080:
                    raise ValueError("unsupported video dimensions")
                with self.lock:
                    self.video_size = dict(width=w, height=h)
            if not video:
                rate, channels = info.get_value("rate"), info.get_value("channels")
                if (type(rate) is not int or not 1 <= rate <= 192000
                        or type(channels) is not int or not 1 <= channels <= 8):
                    raise ValueError("unsupported audio dimensions")
            elements = [self.element("queue")]
            elements[0].set_property("max-size-bytes", READ)
            elements[0].set_property("max-size-buffers", 1)
            elements[0].set_property("max-size-time", 0)
            if codec:
                decoder = self.element(codec)
                if decoder.find_property("threads"):
                    decoder.set_property("threads", 2)
                elements.append(decoder)
            raw = self.element("capsfilter")
            raw.set_property("caps", Gst.Caps.from_string(
                "video/x-raw,width=(int)[1,1920],height=(int)[1,1080]" if video else
                "audio/x-raw,rate=(int)[1,192000],channels=(int)[1,8]"))
            elements.append(raw)
            if video:
                elements.extend([self.element("videoconvert"), self.element("gdkpixbufsink")])
                sink = elements[-1]
                sink.set_property("post-messages", False)
                self.video_sink = sink
            else:
                elements.extend([self.element("audioconvert"), self.element("audioresample"),
                                 self.element("volume"), self.element("pulsesink")])
                self.volume = elements[-2]
                sink = elements[-1]
            sink.set_property("sync", True)
            sink.set_property("enable-last-sample", False)
            def bounded(_pad: object, probe: object) -> object:
                if probe.type & Gst.PadProbeType.BUFFER_LIST:
                    packets = probe.get_buffer_list()
                    size = sum(packets.get(i).get_size() for i in range(packets.length()))
                else:
                    packet = probe.get_buffer()
                    size = packet.get_size() if packet is not None else 0
                if size > PACKET:
                    self.fail("unsupported")
                    return Gst.PadProbeReturn.DROP
                return Gst.PadProbeReturn.OK
            pad.add_probe(Gst.PadProbeType.BUFFER | Gst.PadProbeType.BUFFER_LIST, bounded)
            for first, second in zip(elements, elements[1:]):
                if not first.link(second):
                    raise ValueError("track link failed")
            if pad.link(elements[0].get_static_pad("sink")) != Gst.PadLinkReturn.OK:
                raise ValueError("demux link failed")
            for element in reversed(elements):
                element.sync_state_with_parent()
        except ValueError:
            self.fail("unsupported")
        except Exception:
            self.fail("internal")

    def have_type(self, finder: object, _probability: int, caps: object) -> None:
        try:
            name = caps.get_structure(0).get_name()
            factory = {"audio/x-wav": "wavparse", "audio/mpeg": "mpegaudioparse",
                       "video/webm": "matroskademux", "audio/webm": "matroskademux",
                       "video/quicktime": "qtdemux"}.get(name)
            if factory is None:
                self.fail("unsupported")
                return
            parser = self.element(factory)
            if factory in {"wavparse", "mpegaudioparse"}:
                parser.get_static_pad("src").add_probe(self.bridge.Gst.PadProbeType.EVENT_DOWNSTREAM,
                    self.parsed_caps)
            else:
                parser.connect("pad-added", lambda _, pad: self.link_track(pad))
            if not finder.link(parser):
                raise RuntimeError("container link failed")
            parser.sync_state_with_parent()
        except Exception:
            self.fail("internal")

    def parsed_caps(self, pad: object, probe: object) -> object:
        Gst = self.bridge.Gst
        event = probe.get_event()
        if event.type == Gst.EventType.CAPS and not self.tracks:
            self.link_track(pad, event.parse_caps())
        return Gst.PadProbeReturn.OK

    def run(self) -> None:
        Gst = self.bridge.Gst
        try:
            self.pipeline = Gst.Pipeline.new(None)
            # A Pulse server may replace its clock during a flushed seek. Keep
            # both sinks slaved to one stable monotonic pipeline clock.
            self.pipeline.use_clock(Gst.SystemClock.obtain())
            self.source = source = self.element("appsrc")
            source.set_property("stream-type", 2)
            source.set_property("format", Gst.Format.BYTES)
            source.set_property("size", self.size)
            source.set_property("blocksize", READ)
            source.set_property("max-bytes", READ)
            source.set_property("block", True)
            source.connect("need-data", self.need_data)
            source.connect("seek-data", self.seek_data)
            finder = self.element("typefind")
            finder.connect("have-type", self.have_type)
            if not source.link(finder):
                raise RuntimeError("source link failed")
            if self.size == 0:
                self.reader.read_empty()
                self.fail("unsupported")
            else:
                self.pipeline.set_state(Gst.State.PAUSED)
            bus = self.pipeline.get_bus()
            applied_intent, applied_volume = "paused", None
            inflight = None
            while not self.stop.is_set() and self.error is None:
                # Serialize only this non-I/O check with reader replacement;
                # cancellation of an obsolete seek reader is not a new fault.
                with self.app.target_lock:
                    self.reader.check()
                self.wake.wait(.025)
                self.wake.clear()
                # Drain observations. No callback can change playing intent or
                # issue a seek; all state changes flow through this one worker.
                while True:
                    msg = bus.pop()
                    if msg is None:
                        break
                    if msg.type == Gst.MessageType.ERROR:
                        error, _debug = msg.parse_error()
                        self.fail("unavailable" if error.domain == "gst-resource-error-quark" else "unsupported")
                    elif msg.type == Gst.MessageType.EOS:
                        with self.lock:
                            if not self.seeking and self.pending_seek is None:
                                self.ended = True
                                self.sequence += 1
                result, state, _pending = self.pipeline.get_state(0)
                stable = result in {Gst.StateChangeReturn.SUCCESS, Gst.StateChangeReturn.NO_PREROLL}
                ok, duration = self.pipeline.query_duration(Gst.Format.TIME)
                can_seek = False
                ready = stable and self.tracks and state in {Gst.State.PAUSED, Gst.State.PLAYING}
                if ready:
                    query = Gst.Query.new_seeking(Gst.Format.TIME)
                    can_seek = self.pipeline.query(query) and query.parse_seeking()[1]
                with self.lock:
                    if ok and 0 < duration < Gst.CLOCK_TIME_NONE:
                        self.duration = duration / Gst.SECOND
                    if ready:
                        self.preparing = False
                        self.seekable = self.duration is not None and can_seek
                    self.buffering = self.preparing or (self.intent == "playing" and self.read_started is not None
                        and time.monotonic() - self.read_started > .1)
                    seek = self.pending_seek
                    self.pending_seek = None
                    if self.replay:
                        seek = (self.seek_sequence, 0.0)
                        self.replay = False
                    intent = self.intent
                    volume = self.level, self.muted
                if seek is not None:
                    inflight = seek
                    # Gst's synchronous seek can wait for the streaming pull.
                    # Interrupt that read before entering Gst, even if its later
                    # seek-data callback has not run yet. Cached seeks may not
                    # emit seek-data, so retain a usable pinned replacement.
                    if not self.seek_data(source, self.offset):
                        break
                    # KEY_UNIT avoids the MP3 ACCURATE prefix scan. Never use
                    # seek completion as an instruction to resume playback.
                    accepted = self.pipeline.seek_simple(Gst.Format.TIME,
                        Gst.SeekFlags.FLUSH | Gst.SeekFlags.KEY_UNIT, round(seek[1] * Gst.SECOND))
                    with self.lock:
                        if seek[0] == self.seek_sequence:
                            self.ended = False
                            self.seeking = bool(accepted)
                            self.sequence += 1
                    if not accepted:
                        self.fail("unsupported")
                    stable = False
                # Re-read intent AFTER the potentially blocking seek. A pause
                # arriving during that seek always wins over the older intent.
                with self.lock:
                    intent = self.intent
                desired = Gst.State.PLAYING if intent == "playing" else Gst.State.PAUSED
                if intent != applied_intent or stable and state != desired:
                    self.pipeline.set_state(desired)
                    applied_intent = intent
                if self.volume is not None and volume != applied_volume:
                    self.volume.set_property("volume", volume[0])
                    self.volume.set_property("mute", volume[1])
                    applied_volume = volume
                position_ok, position = self.pipeline.query_position(Gst.Format.TIME)
                with self.lock:
                    newest = inflight is None or inflight[0] == self.seek_sequence and self.pending_seek is None
                    if stable and newest:
                        if position_ok and 0 <= position < Gst.CLOCK_TIME_NONE:
                            new_time = position / Gst.SECOND
                            if new_time != self.time:
                                self.time = new_time
                                self.sequence += 1
                        if self.seeking:
                            self.seeking = False
                            self.sequence += 1
                        inflight = None
        except _transfer.AttachmentError:
            if not self.stop.is_set():
                self.fail("connection")
        except Exception:
            self.fail("internal")
        finally:
            # Cancel FIRST. NULL may wait for need-data/seek-data, but neither
            # streaming callback waits for GTK, and cancel interrupts its IO.
            self.reader.cancel()
            self.wake.set()
            if self.pipeline is not None:
                self.pipeline.set_state(Gst.State.NULL)
            self.video_sink = self.volume = self.source = self.pipeline = None
            self.done.set()
            _process.slot.release()
