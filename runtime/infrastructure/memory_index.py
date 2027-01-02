"""Private derived Memory files. Only a current grant can open its ledger and vectors."""
from __future__ import annotations

from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass
import fcntl
import math
import os
from pathlib import Path
import re
import secrets
import stat
import struct
from typing import Callable, Iterator, Literal

from pydantic import BaseModel, ConfigDict, Field

from runtime.infrastructure import memory_consent as authority
from runtime.infrastructure.learnings_store import MemoryStore
from runtime.infrastructure.memory_consent import ConsentError
from runtime.infrastructure.memory_embeddings import destination
from runtime.org_secrets.content import refuse
from runtime.org_secrets.names import SecretError
from runtime.org_secrets.store import store_for
from runtime.orchestrator._paths import OrgPaths
from runtime.orchestrator.agent_def import parse_agent_text

MAX_RECORDS = 1024
MAX_VISITS = 100_000
MAX_RECORD_BYTES = 64 * 1024
MAX_LEDGER_BYTES = 512 * 1024
MAX_SCAN_BYTES = 16 * 1024 * 1024
_PREFIX = "memory-index-"
_FILE = re.compile(r"memory-index-([0-9a-f]{32})-(ledger|[0-9a-f]{32})(\.tmp)?")


class Work(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    attempt: str = Field(pattern="^[a-f0-9]{32}$")
    state: Literal["pending", "usable", "failed", "unfinished", "stale"] = "pending"
    issue: str | None = None


class Record(Work):
    revision: str
    stamp: authority.Stamp
    replacement: Work | None = None

    @property
    def work(self) -> Work:
        return self.replacement or self


class Ledger(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    records: dict[str, Record] = Field(default_factory=dict, max_length=MAX_RECORDS)
    stopped: bool = False


@dataclass(frozen=True, repr=False)
class Note:
    revision: str
    stamp: authority.Stamp
    text: str


@dataclass(repr=False)
class Scope:
    root: Path
    agent: str
    consent: authority.Consent
    cipher: authority.Cipher
    sealed: bytes

    @property
    def grant(self) -> authority.Grant:
        return self.consent.grants[self.agent]

    @property
    def memory(self) -> Path:
        return self.root / "workspaces" / self.agent / "memory"

    def _binding(self, name: str) -> bytes:
        return b"\0".join((b"memory-index-v1", self.cipher[1], self.agent.encode(),
                           self.consent.connection.model_dump_json().encode(),
                           self.grant.model_dump_json().encode(), name.encode()))

    @contextmanager
    def directory(self) -> Iterator[int]:
        with authority._directory(self.root, write=False) as directory:
            if directory is None:
                raise ConsentError("storage_unavailable", 503)
            yield directory

    def _name(self, suffix: str) -> str:
        name = f"{_PREFIX}{self.grant.id}-{suffix}"
        if not _FILE.fullmatch(name):
            raise ConsentError("index_unavailable", 503)
        return name

    def _read(self, suffix: str, limit: int) -> bytes:
        name = self._name(suffix)
        with self.directory() as directory:
            fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
            with os.fdopen(fd, "rb") as stream:
                info = os.fstat(fd)
                if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > limit + 28:
                    raise ValueError
                data = stream.read(limit + 29)
                if len(data) != info.st_size:
                    raise ValueError
        return self.cipher[0].decrypt(data[:12], data[12:], self._binding(name))

    @contextmanager
    def fence(self, inventory: authority.Inventory) -> Iterator[None]:
        # content_snapshot already opened this fixed inode. A shared lease
        # excludes independent OrgSecrets._locked writers without entering
        # their thread mutex or calling the key service. Never create a
        # missing lock or wait on a writer while holding roster gates.
        with self.directory() as directory:
            fd = os.open("store.lock", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise ConsentError("screening_unavailable", 503)
            try:
                fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
            except BlockingIOError:
                # A concurrent admission read also takes the exclusive
                # lock. Require a fresh observation before any handoff.
                raise ConsentError("history_unavailable") from None
            authority.check_inventory(inventory)
            yield
        finally:
            os.close(fd)

    @contextmanager
    def _stage(self, suffix: str, plain: bytes) -> Iterator[Callable[[], None]]:
        name = self._name(suffix)
        nonce = os.urandom(12)
        data = nonce + self.cipher[0].encrypt(nonce, plain, self._binding(name))
        temporary = self._name(secrets.token_hex(16)) + ".tmp"
        with self.directory() as directory:
            fd = os.open(temporary, os.O_WRONLY | os.O_NOFOLLOW | os.O_CREAT | os.O_EXCL,
                         0o600, dir_fd=directory)
            try:
                with os.fdopen(fd, "wb") as stream:
                    stream.write(data)
                    stream.flush()
                    os.fsync(stream.fileno())

                def commit() -> None:
                    os.replace(temporary, name, src_dir_fd=directory, dst_dir_fd=directory)

                yield commit
                os.fsync(directory)
            finally:
                try:
                    os.unlink(temporary, dir_fd=directory)
                except FileNotFoundError:
                    pass

    def load(self) -> Ledger:
        return self.load_existing() or Ledger()

    def load_existing(self) -> Ledger | None:
        try:
            return Ledger.model_validate_json(self._read("ledger", MAX_LEDGER_BYTES))
        except FileNotFoundError:
            return None
        except Exception:
            raise ConsentError("index_unavailable", 503) from None

    def stage(self, ledger: Ledger) -> AbstractContextManager[Callable[[], None]]:
        data = ledger.model_dump_json().encode()
        if len(data) > MAX_LEDGER_BYTES or len(ledger.records) > MAX_RECORDS:
            raise ConsentError("index_limit")
        return self._stage("ledger", data)

    def save(self, ledger: Ledger) -> None:
        with self.stage(ledger) as commit:
            commit()

    def publish(self, record: Record, vector: list[float]) -> None:
        if len(vector) != self.consent.connection.dimensions:
            raise ConsentError("incompatible_service")
        with self._stage(record.attempt, struct.pack(f"!{len(vector)}d", *vector)) as commit:
            commit()

    def vector(self, record: Record) -> tuple[float, ...] | None:
        try:
            values = struct.unpack(f"!{self.consent.connection.dimensions}d",
                                   self._read(record.attempt, 8192 * 8))
            if 0 < math.hypot(*values) < math.inf:
                return values
        except Exception:
            pass
        return None

    def discard(self, record: Work) -> None:
        if isinstance(record, Record) and record.replacement:
            self.discard(record.replacement)
        with self.directory() as directory:
            try:
                os.unlink(self._name(record.attempt), dir_fd=directory)
            except FileNotFoundError:
                pass

    def notes(self, bearer: str, only: set[str] | None = None) -> tuple[dict[str, Note], int, authority.Inventory]:
        """Read raw files once. Reject ambiguous alias families and changed inputs."""
        inventory: authority.Inventory = {}
        definition = OrgPaths(self.root).agents_dir / f"{self.agent}.md"
        text = authority.read_agent_definition(definition, inventory)
        parse_agent_text(text, expected_name=self.agent)
        memory = self.memory
        legacy = memory.with_name("learnings")
        if memory.resolve() != memory or authority._observe(legacy) is not None or not bearer:
            raise ConsentError("history_unavailable")
        inventory[legacy] = None
        inventory[memory] = authority._observe(memory)
        paths: dict[int, Path | None] = {}
        total = 0
        wanted = None if only is None else {int(k[4:]) for k in only}
        if inventory[memory] is not None:
            with os.scandir(memory) as entries:
                for count, entry in enumerate(entries, 1):
                    if count > MAX_VISITS:
                        raise ConsentError("history_limit")
                    match = MemoryStore._ID_FILE_RE.match(entry.name)
                    if not match or not entry.name.endswith(".md"):
                        continue
                    number = int(match[1])
                    if wanted is not None and number not in wanted:
                        continue
                    total += 1
                    if total > MAX_RECORDS:
                        raise ConsentError("index_limit")
                    paths[number] = None if number in paths else Path(entry.path)

        # Bypass the per-command admission cache. A secret may have changed
        # since this work was queued, even when the note has not.
        secret_path = self.root / "secrets/store.json"
        before = authority._observe(secret_path)
        screen = store_for(self.root).content_snapshot()
        after = inventory[secret_path] = authority._observe(secret_path)
        # Org Secrets fchmods its file on every read. Ignore only that
        # ctime change across our own read. Writers replace the inode.
        if (before and before[:2] + before[3:]) != (after and after[:2] + after[3:]):
            raise ConsentError("screening_unavailable", 503)
        if screen.availability != "available":
            raise ConsentError("screening_unavailable", 503)
        key = self.consent.api_key
        fields = self.consent.connection.model_dump(exclude_none=True, exclude={"version", "dimensions"})
        target = destination(**fields)
        refuse(screen, key, *fields.values(), target.authority, target.path)
        store = MemoryStore(memory)
        notes = {}
        remaining = MAX_SCAN_BYTES
        for number, path in sorted(paths.items()):
            if path is None:
                continue
            try:
                stamp = inventory[path] = authority._observe(path)
                fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
                with os.fdopen(fd, "rb") as stream:
                    info = os.fstat(fd)
                    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                            or authority._stamp(info) != stamp or info.st_size > MAX_RECORD_BYTES):
                        continue
                    raw = stream.read(MAX_RECORD_BYTES + 1)
                if len(raw) != info.st_size:
                    continue
                remaining -= len(raw)
                if remaining < 0:
                    raise ConsentError("history_limit")
                item, revision = store.parse_revision(raw)
                store._validate_entry_structure(item)
                if (item.id not in (f"MEM-{number:03d}", f"LRN-{number:03d}")
                        or store.path_for(item.id, item.slug) != path
                        or item.scope != "agent" or item.read_status != "valid"
                        or item.authored_by not in (None, self.agent)
                        or item.promoted_to is not None or item.inherited_from is not None
                        or item.provenance not in ("experiential", "reflective")
                        or not isinstance(item.title, str) or not item.title.strip()
                        or not item.body.strip() or (only is not None and item.id not in only)):
                    continue
                payload = item.title + "\n" + item.body
                if len(payload.encode()) > 8192 or key in payload or bearer in payload:
                    continue
                refuse(screen, payload, item.title, item.body)
                notes[item.id] = Note(revision, stamp, payload)
            except ConsentError:
                raise
            except (SecretError, ValueError, OSError, UnicodeError, TypeError, RecursionError):
                continue
        authority.check_inventory(inventory)
        return notes, total - len(notes), inventory


def open_scope(root: Path, agent: str, expected: str | None = None) -> Scope:
    data = authority.snapshot(root)
    consent, cipher = authority.open_consent(root, data)
    if not consent or not cipher or agent not in consent.grants:
        raise ConsentError("invalid_selection")
    if expected is not None and consent.grants[agent].id != expected:
        raise ConsentError("stale_revision")
    return Scope(root, agent, consent, cipher, data)


def purge(root: Path, consent: authority.Consent | None) -> None:
    """Only unlink our own stale grant files, including interrupted native stages."""
    keep = {grant.id for grant in consent.grants.values()} if consent else set()
    with authority._directory(root, write=False) as directory:
        if directory is None:
            return
        changed = False
        with os.scandir(directory) as entries:
            for count, entry in enumerate(entries, 1):
                if count > 256 * (MAX_RECORDS + 2) + 1024:
                    raise ConsentError("storage_limit")
                match = _FILE.fullmatch(entry.name)
                if match and (match[1] not in keep or match[3]):
                    os.unlink(entry.name, dir_fd=directory)
                    changed = True
        if changed:
            os.fsync(directory)
