"""THR-362 D1. Synthetic guest history across the registration schema boundary."""
from __future__ import annotations

import asyncio
from contextlib import closing
import inspect
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

from runtime.infrastructure.database import Database
from runtime.infrastructure.db.schema import SchemaMixin
from runtime.infrastructure.db.thread_guests import ThreadGuestError
from scripts.test_agent_retirement import (
    DaemonState, RuntimeDir, Settings, ThreadRecord, discussion, fixture,
    guardian_test_scope, initialize_fresh_org_database,
)

BASE = "2c36e2ee11451c8e3e6ff69ff28b78e5f0c40ffd"
THREAD = "THR-901"
TABLES = ("external_agents", "external_agent_grants", "external_grant_posts",
          "external_grant_uploads", "external_grant_closed_ops")


def check_source() -> None:
    for owner in (Database, SchemaMixin, initialize_fresh_org_database, DaemonState, fixture):
        if not Path(inspect.getfile(inspect.unwrap(owner))).resolve().is_relative_to(Path.cwd()):
            raise RuntimeError(f"mixed fixture and product sources for {owner.__name__}")


async def seed(root: Path) -> tuple[str, str, str]:
    async with fixture(root) as (org, client):
        await discussion(org, client, "finished")
        db = org.db
        db.upsert_org_setting("synthetic", "{}")
        db.insert_thread(ThreadRecord(id=THREAD, subject="Guest history"))
        codes = [db.invite_thread_guest(THREAD, app_id="codex_desktop")["invite_code"]
                 for _ in range(3)]
        active, revoked = [db.join_thread_guest(THREAD, f"G-{n}", codes[n-1], {})["guest_token"]
                           for n in (1, 2)]
        db.revoke_thread_guest(THREAD, "G-2")
        source = org.root / "guests/codex_desktop/files/G-1/out/example.txt"
        source.write_bytes(b"synthetic")
        db.upload_thread_guest_attachment(active, source.name, file_service=org.thread_file_uploads)
        check_guests(db, active, revoked)
        return active, revoked, codes[2]


def check_guests(db: Database, active: str, revoked: str) -> None:
    if db.authenticate_thread_guest(active)["guest_id"] != "G-1":
        raise AssertionError("wrong guest")
    try:
        db.authenticate_thread_guest(revoked)
    except ThreadGuestError as error:
        if str(error) != "this guest seat has ended":
            raise
    else:
        raise AssertionError("revoked guest accepted")


async def reopen(root: Path, controls: tuple[str, str, str] | None = None) -> None:
    with guardian_test_scope(), patch.dict(os.environ, HAPPYRANCH_DAEMON_HOME=str(root / "home")):
        state = DaemonState.from_runtime(RuntimeDir.load(root / "runtime"), Settings())
        try:
            org = state.orgs["alpha"]
            org.workflow_authority.verify_admission_ready()
            if controls:
                active, revoked, invite = controls
                check_guests(org.db, active, revoked)
                org.db.join_thread_guest(THREAD, "G-3", invite, {})
        finally:
            await state.close_all()


def verify_reopen(before: dict, after: dict) -> None:
    # Every attachment makes two native writer admission/settlement pairs.
    # Check this on the unmodified base as well as each candidate load.
    old = before["audit_log"]
    if [row[3] for row in after["audit_log"][len(old):]] != ["team_move_native_writer"] * 4:
        raise AssertionError("unexpected startup audit delta")
    for table, rows in before.items():
        retained = after[table][:len(old)] if table == "audit_log" else after[table]
        if retained != rows:
            raise AssertionError(f"history changed in {table}")


def history(conn: sqlite3.Connection) -> dict:
    tables = ("tasks", "threads", "thread_messages", "task_thread_links", "thread_guests",
              "thread_scoped_attachments", "org_settings", "audit_log", "thread_invocations")
    return {name: conn.execute(f"SELECT * FROM {name} ORDER BY 1, 2").fetchall() for name in tables}


def layout(conn: sqlite3.Connection) -> dict:
    result = {}
    for kind, name, owner, sql in conn.execute("SELECT type,name,tbl_name,sql FROM sqlite_schema"):
        if owner not in TABLES:
            continue
        ddl = " ".join(line.split("--")[0] for line in sql.splitlines()) if sql else ""
        info = [tuple(ddl.split())]
        for pragma in (["table_xinfo", "foreign_key_list", "index_list"] if kind == "table"
                       else ["index_xinfo"]):
            info.append(conn.execute(f"PRAGMA {pragma}('{name}')").fetchall())
        result[kind, name] = info
    return result


class RegistrationStorageTests(unittest.TestCase):
    def test_fresh_and_upgraded_layout(self) -> None:
        check_source()
        spec = Path("docs/specs/2026-12-15-registered-external-agents.md").read_text()
        with closing(sqlite3.connect(":memory:")) as reference:
            reference.executescript(spec.split("```sql\n", 1)[1].split("```", 1)[0])
            expected = layout(reference)
        self.assertEqual(sum(name.startswith("idx_") for _, name in expected), 11)
        with tempfile.TemporaryDirectory() as directory:
            scratch = Path(directory)
            for upgraded in (False, True):
                root = scratch / ("legacy" if upgraded else "fresh")
                database = root / "runtime/orgs/alpha/happyranch.db"
                if upgraded:
                    controls = self.seed_base(scratch, root)
                else:
                    controls = asyncio.run(seed(root))
                with closing(sqlite3.connect(database)) as conn:
                    self.assertEqual(layout(conn), {} if upgraded else expected)
                    original = history(conn)
                    self.assertTrue(all(original.values()))
                    objects = conn.execute("SELECT * FROM sqlite_schema ORDER BY rowid").fetchall()
                for _ in range(3 if upgraded else 2):
                    asyncio.run(reopen(root))
                    with closing(sqlite3.connect(database)) as conn:
                        self.assertEqual(layout(conn), expected)
                        self.assertFalse(conn.execute("PRAGMA foreign_key_check").fetchall())
                        self.assertTrue(set(objects) <= set(conn.execute("SELECT * FROM sqlite_schema")))
                        current = history(conn)
                        verify_reopen(original, current)
                        original = current
                asyncio.run(reopen(root, controls))

    def test_constraints_and_ended_deadline(self) -> None:
        with tempfile.TemporaryDirectory() as scratch:
            path = Path(scratch) / "org.db"
            with closing(Database(path)) as db:
                for tid in (THREAD, "THR-902"):
                    db.insert_thread(ThreadRecord(id=tid, subject="Control"))
            with closing(sqlite3.connect(path)) as conn:
                conn.execute("PRAGMA foreign_keys=ON")
                conn.execute("BEGIN")
                self.exercise_constraints(conn)
                conn.rollback()
                for table in TABLES:
                    self.assertEqual(conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone(), (0,))

    def exercise_constraints(self, conn: sqlite3.Connection) -> None:
        agents, grants, posts, uploads, closed = TABLES

        def insert(table, row):
            conn.execute(f"INSERT INTO {table} ({','.join(row)}) VALUES ({','.join('?' for _ in row)})",
                         tuple(row.values()))

        def reject(table, legal, code, detail, **change):
            with self.subTest(table=table, change=list(change), constraint=code):
                conn.execute("SAVEPOINT probe")
                try:
                    with self.assertRaises(sqlite3.IntegrityError) as error:
                        insert(table, legal | change)
                    self.assertEqual(error.exception.sqlite_errorname, "SQLITE_CONSTRAINT_" + code)
                    self.assertIn(detail, str(error.exception))
                    insert(table, legal)
                finally:
                    conn.execute("ROLLBACK TO probe")
                    conn.execute("RELEASE probe")

        def required(table, row, names):
            for field in names.split():
                reject(table, row, "NOTNULL", f"{table}.{field}", **{field: None})

        created = dict(created_at="1970-01-01T00:00:00Z", created_by="founder")
        agent = dict(**created, agent_id="EA-1", name="One", state="ended", create_key="one")
        insert(agents, agent)
        other = dict(agent, agent_id="EA-2", name="Two", create_key="two")
        required(agents, other, "name create_key setup_rev state created_by created_at")
        reject(agents, other, "PRIMARYKEY", "external_agents.agent_id", agent_id="EA-1")
        reject(agents, other, "UNIQUE", "external_agents.create_key", create_key="one")
        for key in ("state", "ended_cause"):
            reject(agents, other, "CHECK", key, **{key: "other"})
        insert(agents, other)
        for field, state in (("setup_sha256", "pending"), ("token_sha256", "claimed")):
            row = dict(agent, state=state, agent_id=state, create_key=state, **{field: "occupied"})
            insert(agents, row)
            neighbor = dict(row, agent_id=state+"2", create_key=state+"2", **{field: "distinct"})
            reject(agents, neighbor, "UNIQUE", f"{agents}.{field}", **{field: "occupied"})

        grant = dict(**created, agent_id="EA-1", thread_id=THREAD, grant_id=1, state="ended",
                     invite_key="first", expires_at="1970-01-01T00:00:01Z", expires_ms=1000)
        insert(grants, grant)
        second = dict(grant, grant_id=2, invite_key="second", expires_at="1970-01-01T00:00:02Z", expires_ms=2000)
        required(grants, second, "agent_id thread_id invite_key state read_from_seq created_by created_at "
                 "expires_at expires_ms last_read_seq")
        for key in ("state", "ended_cause"):
            reject(grants, second, "CHECK", key, **{key: "other"})
        for field in ("agent_id", "thread_id"):
            reject(grants, second, "FOREIGNKEY", "FOREIGN KEY", **{field: "missing"})
        reject(grants, second, "PRIMARYKEY", f"{grants}.grant_id", grant_id=1)
        reject(grants, second, "UNIQUE", f"{grants}.invite_key", invite_key="first")
        reject(grants, second, "UNIQUE", f"{grants}.expires_ms", expires_ms=1000,
               expires_at="1970-01-01T00:00:01.000+00:00")
        insert(grants, second)
        insert(grants, dict(grant, grant_id=3, thread_id="THR-902"))
        insert(grants, dict(grant, grant_id=4, agent_id="EA-2"))
        insert(grants, dict(grant, grant_id=5, state="invited", invite_key="third", expires_ms=3000,
                            expires_at="1970-01-01T00:00:03Z"))
        for state in ("invited", "joined"):
            reject(grants, dict(grant, grant_id=6, invite_key="fourth", expires_ms=4000,
                                expires_at="1970-01-01T00:00:04Z"), "UNIQUE",
                   f"{grants}.agent_id, {grants}.thread_id", state=state)

        item = dict(grant_id=1, created_at=created["created_at"], op_key="a-long-key", body_sha256="content")
        post = dict(item, thread_id=THREAD, seq=1)
        upload = dict(item, upload_id=1, attachment_id="att-1")
        close = dict(grant_id=1, op_key="closed-key", closed_at=created["created_at"])
        for table, first, neighbor in (
            (posts, post, dict(post, seq=2, op_key="next-key")),
            (uploads, upload, dict(upload, upload_id=2, attachment_id="att-2", op_key="next-key")),
            (closed, close, dict(close, op_key="next-key")),
        ):
            insert(table, first)
            required(table, neighbor, " ".join(k for k in neighbor if k != "upload_id"))
            reject(table, neighbor, "FOREIGNKEY", "FOREIGN KEY", grant_id=99)
            reject(table, neighbor, "PRIMARYKEY" if table == closed else "UNIQUE",
                   f"{table}.grant_id, {table}.op_key", op_key=first["op_key"])
            if table == uploads:
                reject(table, neighbor, "UNIQUE", f"{table}.attachment_id", attachment_id="att-1")
                reject(table, neighbor, "PRIMARYKEY", f"{table}.upload_id", upload_id=1)
            if table == posts:
                reject(table, neighbor, "PRIMARYKEY", f"{table}.thread_id, {table}.seq", seq=1)
            insert(table, dict(neighbor, grant_id=2, op_key=first["op_key"]))

    def seed_base(self, scratch: Path, root: Path) -> tuple[str, str, str]:
        base = scratch / "base"
        base.mkdir()
        archive = scratch / "base.tar"
        with archive.open("wb") as out:
            subprocess.run(["git", "archive", "--format=tar", BASE], stdout=out, check=True, timeout=20)
        with tarfile.open(archive) as tar:
            tar.extractall(base, filter="data")
        # The isolated child loads this driver by path but imports only from the export.
        # Synthetic controls travel in an anonymous pipe and never enter test output.
        read, write = os.pipe()
        with os.fdopen(read) as reader, os.fdopen(write, "w") as writer:
            child = subprocess.run(
                [sys.executable, "-I", "-B", "-c",
                 "import runpy,sys; sys.path.insert(0,'.'); runpy.run_path(sys.argv[1],run_name='__main__')",
                 str(Path(__file__).resolve()), str(root), str(write)], cwd=base, pass_fds=(write,),
                capture_output=True, timeout=30)
            writer.close()
            self.assertEqual(child.returncode, 0, "base producer failed")
            controls = reader.read().splitlines()
        self.assertEqual(len(controls), 3)
        return tuple(controls)


if __name__ == "__main__":
    check_source()
    target = Path(sys.argv[2])
    values = asyncio.run(seed(target))
    path = target / "runtime/orgs/alpha/happyranch.db"
    with closing(sqlite3.connect(path)) as base_conn:
        before = history(base_conn)
    asyncio.run(reopen(target))
    with closing(sqlite3.connect(path)) as base_conn:
        verify_reopen(before, history(base_conn))
    with os.fdopen(int(sys.argv[3]), "w") as channel:
        channel.write("\n".join(values))
