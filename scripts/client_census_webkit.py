"""Optional preinstalled offscreen WebKit owner in the adapter census root."""
from __future__ import annotations

import os


def start() -> tuple[object | None, dict]:
    os.environ["GSETTINGS_BACKEND"] = "memory"
    try:
        import gi
        gi.require_version("Gtk", "3.0")
        gi.require_version("WebKit2", "4.1")
        from gi.repository import Gtk, WebKit2, GLib
    except (ImportError, ValueError) as error:
        return None, dict(status="NOT RUN", reason=f"preinstalled GI/WebKit unavailable: {type(error).__name__}")
    initialized = Gtk.init_check([])
    if not (initialized[0] if isinstance(initialized, tuple) else initialized):
        return None, dict(status="NOT RUN", reason="Gtk.init_check failed with the existing display; no Xvfb installed")
    window, view = Gtk.OffscreenWindow(), WebKit2.WebView()
    # Offscreen windows have no GL surface on the existing Wayland backend.
    # Keep the real WebKit owners while using its supported software renderer.
    view.get_settings().set_hardware_acceleration_policy(WebKit2.HardwareAccelerationPolicy.NEVER)
    window.add(view)
    window.show_all()
    loop, state = GLib.MainLoop(), {"loaded": False}

    def changed(_view: object, event: object) -> None:
        if event == WebKit2.LoadEvent.FINISHED:
            state["loaded"] = True
            loop.quit()

    view.connect("load-changed", changed)
    timeout = GLib.timeout_add(8000, lambda: (loop.quit(), False)[1])
    view.load_html("<html><body>client census</body></html>", "about:blank")
    loop.run()
    if state["loaded"]:
        GLib.source_remove(timeout)
        return (window, view), dict(status="PASS", loaded=True, renderer="software", kind="offscreen static page; real WebKit descendant owners")
    window.destroy()
    raise RuntimeError("preinstalled offscreen WebKit load did not finish within eight seconds")
