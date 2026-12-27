"""Static SPA mount + SPA fallback.

In production the daemon serves the React build from ``web/dist/``. The mount
location is resolvable in two ways, in order:

1. ``HAPPYRANCH_WEB_DIST`` environment variable (used by tests).
2. ``<repo>/web/dist`` relative to this source file.

If neither resolves, the daemon renders a small placeholder telling the founder
to run ``scripts/build_web.sh``.

Routing model:

- ``/assets/*`` → ``StaticFiles`` (real asset bytes).
- ``GET /`` → ``index.html``.
- Any other ``GET`` that lands at the 404 exception handler with a non-``/api``
  path → falls back to ``index.html`` so React Router can own the route.

We deliberately do NOT mount ``StaticFiles`` at ``/``. Mounting at ``/`` would
intercept ``POST /api/v1/.../`` (the trailing-slash variant) and return 405
instead of letting FastAPI's slash-redirect emit a 307 to ``/api/v1/...``.
The exception-handler approach only fires when the request actually 404s,
preserving normal FastAPI routing semantics for every method on every path.
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
from typing import TYPE_CHECKING

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

if TYPE_CHECKING:
    from runtime.config import Settings


_VIEWER = "thread-viewer-v1.html"
_VIEWER_SHA256 = "81d6d43b80ec5b1772aee0ed3450935201b5b8667a23128b3bad01bbafa284a3"
_VIEWER_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
        "img-src data:; font-src data:; connect-src 'none'; frame-src 'none'; worker-src 'none'; "
        "object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'self'; sandbox allow-scripts"
    ),
    "Server-Timing": f'viewer;desc="{_VIEWER_SHA256}"',
    "Permissions-Policy": "fullscreen=()",
    "Connection-Allowlist": "();report-to=localcheck",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff",
}

_PLACEHOLDER_HTML = """<!doctype html>
<html><head><meta charset="utf-8"><title>HappyRanch — web UI not built</title>
<style>body{font-family:system-ui;background:#0b0d10;color:#e6e6e6;padding:3rem;max-width:42rem;margin:0 auto;line-height:1.5}
code{background:#1a1d22;padding:.15rem .4rem;border-radius:.25rem}</style></head>
<body><h1>HappyRanch web UI is not built</h1>
<p>Run the following from the repo root, then refresh:</p>
<pre><code>scripts/build_web.sh</code></pre>
<p>Or, for development, run <code>npm run dev</code> in the <code>web/</code> directory.</p>
</body></html>
"""


def _resolve_dist_dir(settings: "Settings | None" = None) -> Path | None:
    # 1. HAPPYRANCH_WEB_DIST override (highest precedence).
    override = os.environ.get("HAPPYRANCH_WEB_DIST")
    if override:
        p = Path(override)
        return p if p.is_dir() else None
    # 2. Canonical project root via Settings (configurable, survives
    #    source-location changes).  Falls back to the source-relative
    #    parents[3] only when no Settings object is available (test
    #    harnesses that don't construct one).
    if settings is not None:
        candidate = settings.project_root / "web" / "dist"
        return candidate if candidate.is_dir() else None
    # 3. Legacy: source-relative (kept for back-compat with callers
    #    that don't thread settings through).
    repo_root = Path(__file__).resolve().parents[3]
    candidate = repo_root / "web" / "dist"
    return candidate if candidate.is_dir() else None


def _is_spa_route(path: str) -> bool:
    """True if a 404 on this path should fall back to index.html."""
    if path.startswith("/api/"):
        return False
    if path.startswith("/assets/"):
        return False
    # Answered only by the browser's attachment worker; without it, a plain 404
    # (never the app page in place of file bytes).
    if path.startswith("/attachment-stream/"):
        return False
    return True


def register(app: FastAPI, settings: "Settings | None" = None) -> None:
    """Attach SPA static mount or placeholder to the FastAPI app.

    Call this AFTER all API routers are registered.
    """
    dist = _resolve_dist_dir(settings=settings)

    # Reserve the data-free document even without a build. Return a response
    # directly: raising 404 would allow the static or SPA fallback to run.
    @app.get("/" + _VIEWER, include_in_schema=False)
    def _thread_viewer() -> Response:
        if dist is None:
            return Response(status_code=404)
        try:
            with (dist / _VIEWER).open("rb") as source:
                data = source.read(16_385)
        except OSError:
            return Response(status_code=404)
        if len(data) > 16_384 or hashlib.sha256(data).hexdigest() != _VIEWER_SHA256:
            return Response(status_code=503)
        return Response(data, media_type="text/html", headers=_VIEWER_HEADERS)

    if dist is not None:
        assets_dir = dist / "assets"
        if assets_dir.is_dir():
            app.mount(
                "/assets",
                StaticFiles(directory=str(assets_dir)),
                name="assets",
            )
        index_path = dist / "index.html"

        @app.get("/", include_in_schema=False)
        def _spa_root() -> FileResponse:
            return FileResponse(str(index_path))

        @app.exception_handler(StarletteHTTPException)
        async def _spa_or_404(request: Request, exc: StarletteHTTPException):
            if request.method == "GET" and exc.status_code == 404:
                # Serve root-level static files (favicon, manifests, etc.)
                file_path = dist / request.url.path.lstrip("/")
                if file_path.is_file():
                    return FileResponse(str(file_path))
                if _is_spa_route(request.url.path):
                    return FileResponse(str(index_path))
            return JSONResponse(
                status_code=exc.status_code,
                content={"detail": exc.detail},
            )
    else:

        @app.get("/", include_in_schema=False)
        def _placeholder_root() -> HTMLResponse:
            return HTMLResponse(_PLACEHOLDER_HTML)

        @app.exception_handler(StarletteHTTPException)
        async def _placeholder_or_404(request: Request, exc: StarletteHTTPException):
            if (
                request.method == "GET"
                and exc.status_code == 404
                and _is_spa_route(request.url.path)
            ):
                return HTMLResponse(_PLACEHOLDER_HTML)
            return JSONResponse(
                status_code=exc.status_code,
                content={"detail": exc.detail},
            )
