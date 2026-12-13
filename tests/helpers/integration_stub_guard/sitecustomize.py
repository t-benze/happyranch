"""Imported only by the isolated test parent and its Python descendants."""
from __future__ import annotations

import os

if __name__ == "sitecustomize" and "PYTEST_CURRENT_TEST" in os.environ and "HAPPYRANCH_TEST_PARENT_MANIFEST" not in os.environ:
    os.write(2, b"integration test parent identity missing\n")
    os._exit(86)

if __name__ == "sitecustomize" and "HAPPYRANCH_TEST_PARENT_MANIFEST" in os.environ:
    try:
        from guard import install
        install()
    except Exception:
        # sitecustomize normally logs and continues after exceptions. Refuse
        # before pytest, a daemon, or a callback can run without the fence.
        os.write(2, b"integration stub identity unavailable\n")
        os._exit(86)

    if os.environ.get("CHAIN_HANG_CAPTURE") == "1":
        try:
            import sys
            if sys.orig_argv[1:3] == ["-m", "runtime.daemon"]:
                from pathlib import Path
                from tests.helpers.chain_hang import register
                register(Path(os.environ["HAPPYRANCH_DAEMON_HOME"]))
        except Exception:
            pass  # Optional diagnostics must not affect startup.
