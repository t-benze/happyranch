"""Small native account panel. Credentials never cross into the web document."""
from __future__ import annotations

import importlib.util
from pathlib import Path
import sys
import threading


def sibling(name: str) -> object:
    identity = "_happyranch_" + name
    if identity not in sys.modules:
        spec = importlib.util.spec_from_file_location(identity, Path(__file__).with_name(name + ".py"))
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        sys.modules[identity] = module
    return sys.modules[identity]


class AccountPanel:
    def __init__(self) -> None:
        from gi.repository import GLib, Gtk
        self.GLib, self.Gtk = GLib, Gtk
        self.locale, self.protocol = sibling("app_locale"), sibling("account_signin")
        self.account = self.protocol.Account()
        self.closed, self.busy = False, False
        self.closer = None
        self.last_projection = None
        self.box = Gtk.Expander(label=self.locale.account_text("title"))
        self.content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.content.set_border_width(12)
        self.box.add(self.content)
        self.status = Gtk.Label()
        self.status.set_line_wrap(True)
        self.content.pack_start(self.status, False, False, 0)
        self.warning = Gtk.Label()
        self.warning.set_line_wrap(True)
        self.content.pack_start(self.warning, False, False, 0)
        self.buttons = Gtk.Box(spacing=6)
        self.content.pack_start(self.buttons, False, False, 0)
        self.timer = GLib.timeout_add(200, self.render)
        self.render()
        self.run(self.account.restore)

    def run(self, operation: object) -> None:
        if self.closed or self.busy:
            return
        self.busy = True
        self.render()
        def work() -> None:
            try:
                operation()
            except Exception:
                # No exception text/tracebacks, request bytes or custody enter GTK.
                with self.account.lock:
                    if not self.account.closed:
                        self.account.state = "protocol"
                        self.account._publish()
            finally:
                self.busy = False
                if not self.closed:
                    self.GLib.idle_add(self.render)
        if not self.account._thread(work):
            self.busy = False

    def render(self) -> bool:
        if self.closed:
            return False
        text, snapshot = self.locale.account_text, self.account.snapshot()
        projection = (self.locale.current()["current"], snapshot, self.busy)
        if projection == self.last_projection:
            return True
        self.last_projection = projection
        self.box.set_label(text("title"))
        state = snapshot["state"]
        self.status.set_text(text(state) + (" · " + snapshot["label"] if state == "signed_in" else ""))
        notices = []
        if state == "signed_in":
            notices.append(text("saved" if snapshot["saved"] else "memory_only"))
        if snapshot["notice"]:
            notices.append(text(snapshot["notice"]))
        if snapshot["removal_uncertain"]:
            notices.append(text("removal_uncertain"))
        self.warning.set_text("\n".join(notices))
        for child in self.buttons.get_children():
            self.buttons.remove(child)
            child.destroy()
        def button(key: str, action: object, enabled: bool = True) -> None:
            widget = self.Gtk.Button(label=text(key))
            widget.set_sensitive(enabled)
            widget.connect("clicked", lambda _button: action())
            self.buttons.pack_start(widget, False, False, 0)
        if state == "waiting":
            button("cancel", self.account.cancel)
        elif state in ("unavailable", "protocol", "rate_limited"):
            button("retry", lambda: self.run(self.account.retry), not self.busy)
        elif state == "signed_in":
            button("recheck", lambda: self.run(self.account.recheck), not self.busy)
        elif state != "checking":
            button("sign_in", lambda: self.run(self.account.start), not self.busy)
        if snapshot["label"]:
            button("sign_out", lambda: self.run(self.account.sign_out), not self.busy)
        self.content.show_all()
        return True

    def close(self) -> None:
        if not self.closed:
            self.closed = True
            self.GLib.source_remove(self.timer)
            self.account.request_close()
            self.closer = threading.Thread(target=self.account.close, daemon=False)
            self.closer.start()

    def wait_closed(self) -> None:
        """Join the custody drain after GTK exits, before process exit/relaunch."""
        self.close()
        self.closer.join()
