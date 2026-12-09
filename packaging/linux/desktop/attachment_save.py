"""Gated Main bridge adapter for native GTK Save. No web caller ships here."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import re
import sys
import threading

_spec = importlib.util.spec_from_file_location("_happyranch_attachment_transfer", Path(__file__).with_name("attachment_transfer.py"))
_transfer = sys.modules.get(_spec.name)
if _transfer is None:
    _transfer = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(_transfer)
    sys.modules[_spec.name] = _transfer

COMMANDS = frozenset({"attachment.save", "attachment.cancelSave"})


class SaveBridge:
    def __init__(self, app: object) -> None:
        self.app = app
        self.active = None
        self.dialog = None
        self.worker = None
        self.question = None
        self.subscribed = False
        self.seen: set[str] = set()

    def retire(self, reason: str) -> None:
        with self.app.target_lock:
            self.subscribed = False
            self.seen.clear()
            if self.active is not None:
                self.active["ownership"]["retired"] = True
                self.active["reader"].cancel(reason)
                # The GTK loop may stop before the queued dismissal runs.
                # Cancel first so a waking worker cannot start a transfer.
                self.active["decision"].set()
            dialog = self.dialog
        if dialog is not None:
            def dismiss() -> bool:
                if self.dialog is dialog:
                    dialog.response(self.app.Gtk.ResponseType.CANCEL)
                return False
            self.app.GLib.idle_add(dismiss)

    def command(self, item: dict, value: object, reply: object, parse: object) -> None:
        app = self.app
        if not getattr(app, "attachment_save_enabled", False):
            reply.return_error_message('{"code":"unsupportedCommand","effect":"none","recovery":"none"}')
            return
        if set(item) != {"token", "command", "data"} or type(item["data"]) is not str:
            raise ValueError("invalid Save envelope")
        args = parse(item["data"], 3072)
        common = {"version", "requestId"}
        expected = common if item["command"] == "attachment.cancelSave" else common | {"targetGeneration", "path", "name", "sizeBytes"}
        if (type(args) is not dict or set(args) != expected or type(args["version"]) is not int
                or args["version"] != 1 or type(args["requestId"]) is not str
                or not re.fullmatch(r"[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}", args["requestId"])):
            raise ValueError("invalid Save arguments")
        if item["command"] == "attachment.cancelSave":
            if self.active is not None and self.active["id"] == args["requestId"]:
                self.active["reader"].cancel()
                if self.dialog is not None:
                    self.dialog.response(app.Gtk.ResponseType.CANCEL)
            reply.return_value(app.JSC.Value.new_string(value.get_context(), '{"version":1}'))
            return
        if (type(args["name"]) is not str or not 1 <= len(args["name"]) <= 200
                or type(args["sizeBytes"]) is not int or not 0 <= args["sizeBytes"] <= 1000000000
                or type(args["targetGeneration"]) is not str):
            raise ValueError("invalid Save source")
        try:
            path = _transfer.attachment_path(args["path"])
        except _transfer.AttachmentError:
            raise ValueError("invalid Save path") from None
        if args["requestId"] in self.seen:
            raise ValueError("duplicate Save request")
        if self.active is not None or len(self.seen) >= 256:
            reply.return_error_message('{"code":"busy","effect":"none","recovery":"explicitRetry"}')
            return
        document, token, generation, target = app.document, app.bridge_token, app.generation, app.daemon
        ownership = {"retired": False}

        def current() -> bool:
            with app.target_lock:
                return (not ownership["retired"] and not app.closed and document == app.document and token == app.bridge_token
                        and generation == app.generation and target is app.daemon)

        if args["targetGeneration"] != generation or target is None:
            reply.return_error_message('{"code":"stateChanged","effect":"none","recovery":"refresh"}')
            return
        reader = _transfer.RangeReader(target, path, current=current, owner_lock=app.target_lock)
        self.seen.add(args["requestId"])
        operation = self.active = {"id": args["requestId"], "reader": reader, "settled": False,
                                   "progress": None, "scheduled": False, "ownership": ownership,
                                   "decision": threading.Event(), "accepted": False, "state": "chooser"}

        def finish(result: dict) -> bool:
            if operation["settled"]:
                return False
            operation["settled"] = True
            operation["decision"].set()
            if self.active is operation:
                if self.question is not None:
                    self.question.destroy()
                    self.question = None
                if self.dialog is not None:
                    self.dialog.destroy()
                    self.dialog = None
            if self.active is operation:
                self.active = None
            # Progress is target-bound. A terminal cancellation may settle the
            # original call in the same still-admitted document after a switch;
            # navigation/app close retire even this callback.
            if (not app.closed and document == app.document and token == app.bridge_token
                    and reader.reason not in {"documentChanged", "appClosed"}):
                result = {"version": 1, "requestId": operation["id"], **result}
                reply.return_value(app.JSC.Value.new_string(value.get_context(), json.dumps(result)))
            return False

        def progress(count: int, total: int) -> None:
            # Coalesce to one queued GTK callback even when JavaScript stalls.
            with app.target_lock:
                operation["progress"] = {"version": 1, "requestId": operation["id"], "bytes": count, "total": total}
                if operation["scheduled"]:
                    return
                operation["scheduled"] = True
            def emit() -> bool:
                with app.target_lock:
                    operation["scheduled"] = False
                    if current() and not operation["settled"]:
                        app.emit_event("attachment.saveProgress", json.dumps(operation["progress"]))
                return False
            app.GLib.idle_add(emit)

        zh = app.locale["current"] == "zh-CN"
        dialog = self.dialog = app.Gtk.FileChooserDialog(title="保存附件" if zh else "Save attachment",
            transient_for=app.view.get_toplevel(), action=app.Gtk.FileChooserAction.SAVE)
        dialog.add_buttons("取消" if zh else "Cancel", app.Gtk.ResponseType.CANCEL,
                           "保存" if zh else "Save", app.Gtk.ResponseType.ACCEPT)
        dialog.set_do_overwrite_confirmation(False)
        dialog.set_current_name(_transfer.safe_name(args["name"]))
        dialog.set_modal(True)

        def cancelled() -> None:
            reason = reader.reason if reader.stop.is_set() else "cancelled"
            finish({"result": "cancelled" if reason == "cancelled" else "failed",
                    "code": reason, "bytes": 0, "total": None})

        def ready(snapshot: object) -> bool:
            # Handles belong exclusively to the worker, even if this callback
            # arrives after cancellation and a later Save has already started.
            if operation["settled"]:
                operation["decision"].set()
                return False
            if not current() or reader.stop.is_set():
                cancelled()
                return False
            if snapshot.consent is None:
                accept()
                return False
            operation["state"] = "question"
            question = self.question = app.Gtk.MessageDialog(transient_for=dialog,
                modal=True, message_type=app.Gtk.MessageType.QUESTION,
                buttons=app.Gtk.ButtonsType.NONE,
                text="替换此文件？" if zh else "Replace this file?")
            # The name is plain text, never GTK markup.
            question.format_secondary_text(snapshot.name)
            question.add_buttons("保留现有文件" if zh else "Keep existing file", app.Gtk.ResponseType.CANCEL,
                                 "替换" if zh else "Replace", app.Gtk.ResponseType.ACCEPT)
            question.set_default_response(app.Gtk.ResponseType.CANCEL)

            def answered(_question: object, response: int) -> None:
                if operation["settled"]:
                    return
                self.question = None
                question.destroy()
                if not current() or reader.stop.is_set():
                    cancelled()
                elif response == app.Gtk.ResponseType.ACCEPT:
                    accept()
                else:
                    # Wake this snapshot worker to close its folder, then let
                    # the chooser take a fresh snapshot on the next selection.
                    operation["decision"].set()
            question.connect("response", answered)
            question.show_all()
            return False

        def accept() -> None:
            operation["state"] = "transfer"
            operation["accepted"] = True
            self.dialog = None
            dialog.destroy()
            operation["decision"].set()

        def resume_chooser() -> bool:
            if not operation["settled"]:
                if not current() or reader.stop.is_set():
                    cancelled()
                else:
                    operation["state"] = "chooser"
                    dialog.set_sensitive(True)
            return False

        def selected(_dialog: object, response: int) -> None:
            if operation["settled"]:
                return
            if response != app.Gtk.ResponseType.ACCEPT:
                reader.cancel()
                cancelled()
                return
            if operation["state"] != "chooser":
                return
            destination = dialog.get_filename()
            if not current() or destination is None or reader.stop.is_set():
                cancelled()
                return
            operation["state"] = "snapshot"
            dialog.set_sensitive(False)
            # Each attempt has a distinct event: a late declined/cancelled
            # worker cannot inherit the answer to a later selection.
            decision = operation["decision"] = threading.Event()
            operation["accepted"] = False

            def work() -> None:
                snapshot = None
                result = None
                try:
                    reader.check()
                    snapshot = _transfer.DestinationSnapshot(destination)
                    reader.check()
                    if operation["settled"]:
                        return
                    app.GLib.idle_add(ready, snapshot)
                    decision.wait()
                    reader.check()
                    if operation["settled"] or not operation["accepted"]:
                        return
                    result = _transfer.save(reader, destination, snapshot.consent,
                        empty=args["sizeBytes"] == 0, progress=progress, snapshot=snapshot)
                except _transfer.AttachmentError as error:
                    result = {"result": "cancelled" if str(error) == "cancelled" else "failed",
                              "code": str(error), "bytes": 0, "total": None}
                except OSError:
                    result = {"result": "failed", "code": "destinationChanged", "bytes": 0, "total": None}
                except Exception:
                    result = {"result": "failed", "code": "saveFailed", "bytes": 0, "total": None}
                finally:
                    if snapshot is not None:
                        try:
                            snapshot.close()
                        except OSError:
                            result = {"result": "failed", "code": "saveUncertain" if result is not None
                                      and result["result"] == "saved" else "saveFailed",
                                      "bytes": result["bytes"] if result is not None else 0,
                                      "total": result["total"] if result is not None else None}
                    if result is not None:
                        app.GLib.idle_add(finish, result)
                    elif not operation["settled"]:
                        app.GLib.idle_add(resume_chooser)
            # A cancelled snapshot never owns admission for a later Save.
            # The worker retains/ultimately closes any late folder handle.
            self.worker = threading.Thread(target=work, name="attachment-save", daemon=False)
            try:
                self.worker.start()
            except RuntimeError:
                finish({"result": "failed", "code": "saveFailed", "bytes": 0, "total": None})
        dialog.connect("response", selected)
        dialog.show_all()
