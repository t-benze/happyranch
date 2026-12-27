from __future__ import annotations

import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

import yaml

_RESERVED_ORG_SLUGS = frozenset({"_pending", "_archive"})
_SLUG_RE = re.compile(r"^[a-z0-9-]{1,40}$")

_DEFAULT_HOME = Path.home() / ".happyranch"


# Daemon-state path locators. These live here (not in runtime.daemon.paths) so
# the top-level cli/ package can import them without reaching into
# runtime.daemon. runtime/daemon/paths.py re-exports them so existing daemon
# call sites stay unchanged. They depend only on os/pathlib — no daemon import,
# so importing runtime.runtime never pulls in the daemon package.
def daemon_home() -> Path:
    """Return the directory the daemon stores its state in.

    Honors the ``HAPPYRANCH_DAEMON_HOME`` environment variable for tests; falls
    back to ``~/.happyranch/``.
    """
    override = os.environ.get("HAPPYRANCH_DAEMON_HOME")
    return Path(override) if override else _DEFAULT_HOME


def port_file() -> Path:
    return daemon_home() / "daemon.port"


def token_file() -> Path:
    return daemon_home() / "daemon.token"


def read_token() -> str | None:
    path = token_file()
    if not path.exists():
        return None
    return path.read_text().strip()


class RuntimeDir:
    """A multi-org runtime container.

    The container itself has no slug — orgs live under ``orgs/<slug>/`` and
    each org's slug is its directory name. The container's ``happyranch.yaml``
    marker only carries ``schema_version: 2`` and ``type: multi-org-runtime``.
    """

    def __init__(self, path: Path) -> None:
        self._path = path.resolve()

    @property
    def root(self) -> Path:
        return self._path

    @property
    def marker_file(self) -> Path:
        return self._path / "happyranch.yaml"

    @property
    def orgs_dir(self) -> Path:
        return self._path / "orgs"

    def is_valid(self) -> bool:
        return self.marker_file.exists()

    def iter_org_roots(self) -> Iterator[tuple[str, Path]]:
        """Yield ``(slug, org_root)`` for every valid org subdirectory.

        Reserved names (``_pending``, ``_archive``) are skipped. A directory
        without ``org/teams.yaml`` is treated as not-yet-initialized and
        skipped silently — this is what lets ``happyranch orgs init`` materialize
        the skeleton lazily.
        """
        if not self.orgs_dir.is_dir():
            return
        for entry in sorted(self.orgs_dir.iterdir()):
            if not entry.is_dir():
                continue
            if entry.name in _RESERVED_ORG_SLUGS:
                continue
            if not _SLUG_RE.match(entry.name):
                continue
            if not (entry / "org" / "teams.yaml").is_file():
                continue
            yield entry.name, entry

    @classmethod
    def init(cls, path: Path) -> RuntimeDir:
        instance = cls(path)
        instance.root.mkdir(parents=True, exist_ok=True)
        instance.orgs_dir.mkdir(parents=True, exist_ok=True)
        if not instance.marker_file.exists():
            instance.marker_file.write_text(yaml.safe_dump({
                "schema_version": 2,
                "type": "multi-org-runtime",
                "created_at": datetime.now(timezone.utc).isoformat().replace(
                    "+00:00", "Z"
                ),
            }, sort_keys=False))
        return instance

    @classmethod
    def load(cls, path: Path) -> RuntimeDir:
        instance = cls(path)
        if not instance.is_valid():
            raise ValueError(
                f"{path} is not a valid HappyRanch runtime directory "
                f"(missing {instance.marker_file})"
            )
        cls.validate_marker(path, instance.marker_file.read_text())
        return instance

    @staticmethod
    def validate_marker(path: Path, text: str) -> None:
        """Apply the same schema check to a descriptor-verified source marker."""
        data = yaml.safe_load(text) or {}
        version = data.get("schema_version")
        if version != 2:
            raise ValueError(
                f"runtime at {path} is schema_version {version!r}; "
                f"only schema_version 2 (multi-org) is supported. "
                f"re-init from scratch with `happyranch init <new-path>`."
            )
