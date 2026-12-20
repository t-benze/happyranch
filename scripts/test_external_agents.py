"""THR-362 synthetic upgrade, registration lifecycle and history checks."""
from __future__ import annotations

import asyncio
from contextlib import closing
from datetime import datetime, timedelta, timezone
import hashlib
import inspect
import json
import os
import re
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


class RegistrationLifecycleTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "org.db"
        self.db = Database(self.path)
        self.addCleanup(lambda: self.db.close())
        self.now = datetime(2026, 12, 20, tzinfo=timezone.utc)
        clock = patch("runtime.infrastructure.database._now", side_effect=lambda: self.now)
        clock.start()
        self.addCleanup(clock.stop)

    def restart(self):
        self.db.close()
        self.db = Database(self.path)

    def test_late_create_and_rotation(self):
        db = self.db
        self.assertIsNone(db.external_agent_by_key("K"))
        first, code = db.start_external_agent("J", "  Élan ")
        self.assertEqual(first["label"], "Élan (external EA-1)")
        for name in ("", "  ", "x" * 41, "界" * 41):
            with self.assertRaisesRegex(ValueError, "^invalid_name$"):
                db.start_external_agent("K", name)
        with self.assertRaisesRegex(ValueError, "^name_taken$"):
            db.start_external_agent("K", "éLAN")
        self.assertIsNone(db.external_agent_by_key("K"))
        self.now += timedelta(seconds=12)
        rotated, fresh = db.replace_external_code("EA-1", 1)
        self.assertEqual(rotated["setup_rev"], 2)
        self.assertEqual(datetime.fromisoformat(rotated["setup_expires_at"]), self.now + timedelta(seconds=600))
        self.assertTrue(db.redeem_external_code(code) is None)
        for method in (db.cancel_external_agent, db.replace_external_code):
            with self.assertRaisesRegex(ValueError, "^setup_changed$") as caught:
                method("EA-1", 1)
            self.assertEqual(caught.exception.current, rotated)
        ended = db.cancel_external_agent("EA-1", 2)
        self.assertEqual(db.cancel_external_agent("EA-1", 1), ended)
        self.assertTrue(db.redeem_external_code(fresh) is None)
        self.restart()
        second, _ = self.db.start_external_agent("K", " éLAN ")
        self.assertEqual(second["agent_id"], "EA-2")
        for key, facts in (("J", ended), ("K", second)):
            self.assertTrue(self.db.start_external_agent(key, "changed") == (facts, None))
            self.assertEqual(self.db.external_agent_by_key(key), facts)
            self.assertEqual(self.db.external_agent(facts["agent_id"]), facts)
            self.assertTrue(facts.keys().isdisjoint({"create_key", "setup_sha256", "token_sha256"}))
        self.assertEqual(self.db.list_external_agents(), ([ended, second], None))
        self.assertEqual([r["action"] for r in self.db.get_audit_logs("external_agents:EA-1")],
                         ["external_agent_registration_started", "external_agent_code_replaced",
                          "external_agent_ended"])

    def test_one_claim_and_confirmation(self):
        db = self.db
        facts, code = db.start_external_agent("K", "界" * 40)
        self.assertTrue(bool(re.fullmatch(r"hrsetup_[A-Z2-7]{26}", code)))
        self.assertTrue(db.execute("SELECT setup_sha256 FROM external_agents").fetchone()[0]
                        == hashlib.sha256(code.encode()).hexdigest())
        login = db.redeem_external_code(code)
        self.assertTrue(bool(re.fullmatch(r"hrext_[a-zA-Z0-9_-]{43}", login)))
        self.assertTrue(db.redeem_external_code(code) is None)
        self.assertTrue(tuple(db.execute("SELECT setup_sha256,token_sha256 FROM external_agents").fetchone())
                        == (None, hashlib.sha256(login.encode()).hexdigest()))
        for state in ("claimed", "registered"):
            self.assertEqual(db.external_contact(login)["state"], state)
            with self.assertRaisesRegex(ValueError, "^name_taken$"):
                db.start_external_agent("J", facts["name"])
            for method in (db.cancel_external_agent, db.replace_external_code):
                with self.assertRaisesRegex(ValueError, "^setup_changed$"):
                    method("EA-1", 1)
            confirmed = db.external_contact(login, confirm=True)
            self.assertEqual(confirmed["state"], "registered")
        saved = db.external_agent("EA-1")
        self.now += timedelta(days=1)
        self.restart()
        self.db.sweep_external_agents(0)
        self.assertEqual(self.db.external_contact(login, confirm=True), confirmed)
        self.assertEqual(self.db.external_agent("EA-1"), {**saved, "last_seen_at": self.now.isoformat()})
        logs = self.db.get_audit_logs("external_agents:EA-1")
        self.assertEqual([(r["agent"], r["action"]) for r in logs],
                         [("founder", "external_agent_registration_started"),
                          ("external:EA-1", "external_agent_claimed"),
                          ("external:EA-1", "external_agent_registered")])
        for row in logs:
            self.assertEqual(row["payload"]["label"], facts["label"])
            self.assertTrue(all(secret not in str(row) for secret in (
                code, login, hashlib.sha256(code.encode()).hexdigest(), hashlib.sha256(login.encode()).hexdigest())))
        for table in TABLES[1:]:
            self.assertFalse(self.db.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone())

    def test_unswept_deadline(self):
        for ordinal, effect in enumerate(("reuse", "reuse_claimed", "replace", "cancel", "redeem", "me", "confirm")):
            name = f"case{ordinal}"
            db = self.db
            original, code = db.start_external_agent(name, name)
            agent = original["agent_id"]
            login = db.redeem_external_code(code) if effect in ("reuse_claimed", "me", "confirm") else None
            self.now += timedelta(seconds=600)
            with self.subTest(effect=effect):
                if effect.startswith("reuse"):
                    created, _ = db.start_external_agent(name + "2", name)
                    self.assertNotEqual(created["agent_id"], agent)
                elif effect in ("replace", "cancel"):
                    method = db.cancel_external_agent if effect == "cancel" else db.replace_external_code
                    with self.assertRaisesRegex(ValueError, "^setup_changed$") as caught:
                        method(agent, 1)
                    self.assertEqual(caught.exception.current["ended_cause"], "setup_lapsed")
                elif effect == "redeem":
                    self.assertTrue(db.redeem_external_code(code) is None)
                else:
                    self.assertIsNone(db.external_contact(login, confirm=effect == "confirm"))
                self.assertEqual(db.external_agent_by_key(name)["ended_cause"], "setup_lapsed")
                self.assertTrue(db.redeem_external_code(code) is None)
                if login:
                    self.assertIsNone(db.external_contact(login))
                self.restart()
                for _ in range(2):
                    self.db.sweep_external_agents(0)
                row = self.db.execute("SELECT setup_sha256,token_sha256 FROM external_agents WHERE agent_id=?",
                                      (agent,)).fetchone()
                self.assertTrue(tuple(row) == (None, None))
                ends = [r for r in self.db.get_audit_logs("external_agents:" + agent)
                        if r["action"] == "external_agent_ended"]
                self.assertEqual(len(ends), 1)
                self.assertEqual(ends[0]["agent"], "daemon")
                self.assertEqual(ends[0]["payload"]["ended_grant_count"], 0)

    def test_staged_failure_and_commit_refusal(self):
        def snapshot(conn):
            return [conn.execute(f"SELECT * FROM {table} ORDER BY 1").fetchall()
                    for table in ("org_settings", "external_agents", "audit_log")]

        for fault in ("audit", "commit"):
            for effect in ("start", "replace", "cancel", "claim", "confirm", "pending", "claimed"):
                with self.subTest(effect=effect, fault=fault):
                    key = fault + effect
                    db = self.db
                    if effect != "start":
                        agent, code = db.start_external_agent(key, key)
                        identity = agent["agent_id"]
                    if effect in ("confirm", "claimed"):
                        login = db.redeem_external_code(code)
                    if effect in ("pending", "claimed"):
                        self.now += timedelta(seconds=600)
                    operation = {
                        "start": lambda: db.start_external_agent(key, key),
                        "replace": lambda: db.replace_external_code(identity, 1),
                        "cancel": lambda: db.cancel_external_agent(identity, 1),
                        "claim": lambda: db.redeem_external_code(code),
                        "confirm": lambda: db.external_contact(login, confirm=True),
                        "pending": lambda: db.sweep_external_agents(0),
                        "claimed": lambda: db.sweep_external_agents(0),
                    }[effect]
                    with closing(sqlite3.connect(self.path)) as other:
                        baseline = snapshot(other)
                        execute = db.execute
                        fired = []

                        def refuse():
                            self.assertTrue(db.in_transaction)
                            self.assertTrue(snapshot(other) == baseline)
                            staged = [list(map(tuple, execute(f"SELECT * FROM {table} ORDER BY 1").fetchall()))
                                      for table in ("org_settings", "external_agents", "audit_log")]
                            self.assertTrue(staged[1] != baseline[1])
                            self.assertEqual(staged[0] != baseline[0], effect == "start")
                            self.assertEqual(len(staged[2]) - len(baseline[2]), int(fault == "commit"))
                            expected_state, action = {
                                "start": ("pending", "registration_started"),
                                "replace": ("pending", "code_replaced"),
                                "cancel": ("ended", "ended"),
                                "claim": ("claimed", "claimed"),
                                "confirm": ("registered", "registered"),
                                "pending": ("ended", "ended"),
                                "claimed": ("ended", "ended"),
                            }[effect]
                            record = execute("SELECT * FROM external_agents WHERE create_key=?", (key,)).fetchone()
                            self.assertEqual(record["state"], expected_state)
                            self.assertEqual(record["setup_rev"], 2 if effect == "replace" else 1)
                            self.assertEqual(bool(record["setup_sha256"]), expected_state == "pending")
                            self.assertEqual(bool(record["token_sha256"]), expected_state in ("claimed", "registered"))
                            if expected_state == "ended":
                                self.assertEqual(record["ended_at"], self.now.isoformat())
                                self.assertEqual(record["ended_cause"], "cancelled" if effect == "cancel" else "setup_lapsed")
                            if fault == "commit":
                                log = execute("SELECT * FROM audit_log ORDER BY id DESC LIMIT 1").fetchone()
                                self.assertEqual(log["task_id"], "external_agents:" + record["agent_id"])
                                self.assertEqual(log["action"], "external_agent_" + action)
                                self.assertEqual(json.loads(log["payload"])["state"], expected_state)
                            fired.append(True)
                            raise OSError("staged refusal")

                        def observe(sql, parameters=()):
                            if fault == "audit" and sql.startswith("INSERT INTO audit_log"):
                                refuse()
                            return execute(sql, parameters)

                        with patch.object(db, "execute", observe), patch.object(
                                db, "commit", refuse if fault == "commit" else db.commit):
                            with self.assertRaisesRegex(OSError, "staged refusal"):
                                operation()
                        self.assertEqual(fired, [True])
                        self.assertFalse(db.in_transaction)
                        self.assertTrue(snapshot(other) == baseline)
                        result = operation()
                        self.assertEqual(len(snapshot(other)[2]), len(baseline[2]) + 1)
                    if effect == "claim":
                        self.assertEqual(db.external_contact(result, confirm=True)["state"], "registered")
                    if effect in ("start", "replace"):
                        pending = db.external_agent_by_key(key)
                        db.cancel_external_agent(pending["agent_id"], pending["setup_rev"])
                    self.restart()


    def test_busy_writer_crosses_deadline(self):
        from concurrent.futures import ThreadPoolExecutor
        import threading

        for effect in ("replace", "cancel", "redeem", "confirm"):
            with self.subTest(effect=effect), closing(sqlite3.connect(self.path)) as other, \
                    ThreadPoolExecutor(max_workers=1) as workers:
                db = self.db
                agent, code = db.start_external_agent(effect, effect)
                identity = agent["agent_id"]
                if effect == "confirm":
                    login = db.redeem_external_code(code)
                operation = {
                    "replace": lambda: db.replace_external_code(identity, 1),
                    "cancel": lambda: db.cancel_external_agent(identity, 1),
                    "redeem": lambda: db.redeem_external_code(code),
                    "confirm": lambda: db.external_contact(login, confirm=True),
                }[effect]
                attempted = threading.Event()
                acquired = []
                execute = db.execute

                def contender():
                    def observe(sql):
                        if sql == "BEGIN IMMEDIATE":
                            attempted.set()
                    with db.observe_trace(observe):
                        return operation()

                def track(sql, parameters=()):
                    result = execute(sql, parameters)
                    if sql == "BEGIN IMMEDIATE":
                        acquired.append(self.now)
                    return result

                other.execute("BEGIN IMMEDIATE")
                with patch.object(db, "execute", track):
                    work = workers.submit(contender)
                    try:
                        self.assertTrue(attempted.wait(2))
                        self.assertFalse(work.done())
                        self.assertFalse(acquired)
                        self.now += timedelta(seconds=601)
                    finally:
                        other.rollback()
                    if effect in ("cancel", "replace"):
                        with self.assertRaisesRegex(ValueError, "^setup_changed$"):
                            work.result(timeout=3)
                    else:
                        self.assertTrue(work.result(timeout=3) is None)
                self.assertEqual(acquired, [self.now])
                self.assertEqual(other.execute("SELECT ended_cause FROM external_agents WHERE agent_id=?",
                                               (identity,)).fetchone(), ("setup_lapsed",))

    def test_registration_audit_pages(self):
        from types import SimpleNamespace
        from runtime.daemon.routes.audit import list_audit
        from runtime.orchestrator.dashboard_summary import compute_recent_activity

        db = self.db
        org = SimpleNamespace(db=db)
        db.insert_thread(ThreadRecord(id=THREAD, subject="Control"))
        db.execute("UPDATE threads SET composed_from_dream_id='DRM-1' WHERE id=?", (THREAD,))
        db.commit()
        controls = [("TASK-77", "session_start"), (THREAD, "thread_guest_invited"),
                    ("guests:codex_desktop", "guest_setup"), ("JOB-9", "job_submitted"),
                    ("config:models", "config_changed")]
        for scope, action in controls:
            db.insert_audit_log(scope, "worker", action)
        db.start_external_agent("first", "TASK-77")
        _, code = db.replace_external_code("EA-1", 1)
        db.external_contact(db.redeem_external_code(code), confirm=True)
        db.start_external_agent("second", "THR-901")
        db.cancel_external_agent("EA-2", 1)
        for scope, count in ((None, 11), ("external_agents:EA-1", 4), ("external_agents:EA-2", 2)):
            cursor = None
            entries = []
            for _ in range(7):
                result = list_audit("alpha", org, task_id=scope, cursor=cursor, limit=2, include_thread_origin=True)
                entries += result["entries"]
                cursor = result["next_cursor"]
                if cursor is None:
                    break
            self.assertIsNone(cursor)
            self.assertEqual(len(entries), count)
            self.assertEqual(len({e["id"] for e in entries}), count)
            for entry in entries:
                if scope:
                    self.assertEqual(entry["task_id"], scope)
                self.assertEqual(entry.get("_thread_dream_id"), "DRM-1" if entry["task_id"] == THREAD else None)
        self.assertEqual([row.task_id for row in compute_recent_activity(db, n=20)], ["TASK-77"])
        self.assertEqual([r["action"] for r in db.get_audit_logs("TASK-77")], ["session_start"])

    def test_history_tail_and_drain(self):
        import time

        db = self.db
        db.execute("WITH RECURSIVE n(i) AS (VALUES(1) UNION ALL SELECT i+1 FROM n WHERE i<10000) "
                   "INSERT INTO external_agents(agent_id,name,create_key,state,ended_cause,created_by,created_at,ended_at) "
                   "SELECT 'EA-'||i,'old'||i,'key'||i,'ended','cancelled','founder',?,? FROM n",
                   (self.now.isoformat(), self.now.isoformat()))
        db.execute("INSERT INTO org_settings(section,value_json,updated_at) VALUES('external_agent_counter','10000',?)",
                   (self.now.isoformat(),))
        db.execute("WITH RECURSIVE n(i) AS (VALUES(1) UNION ALL SELECT i+1 FROM n WHERE i<500000) "
                   "INSERT INTO audit_log(task_id,agent,action,payload,timestamp) "
                   "SELECT 'config:other','worker','synthetic','{}','2025-01-01T00:00:00Z' FROM n")
        db.commit()
        opened = time.monotonic()
        self.restart()
        print(f"D4 reopen_s={time.monotonic()-opened:.3f}")
        db = self.db
        for i in range(1000):
            name = "Élan" if i == 998 else f"{i:04}" + "界" * 36
            agent, code = db.start_external_agent(f"live{i}", name)
            if i == 0:
                for rev in range(1, 101):
                    agent, code = db.replace_external_code(agent["agent_id"], rev)
            if i % 3:
                login = db.redeem_external_code(code)
                if i % 3 == 2:
                    db.external_contact(login, confirm=True)
        self.assertEqual(agent["agent_id"], "EA-11000")
        self.assertEqual(db.start_external_agent("key1", "éLAN")[0]["name"], "old1")
        self.assertEqual(db.external_agent_by_key("key10000")["name"], "old10000")
        self.assertIsNone(db.external_agent_by_key("missing"))
        self.assertEqual(db.external_agent("EA-11000"), agent)
        self.assertIsNone(db.external_agent("EA-11001"))
        for column, index in (("setup_sha256", "idx_external_agents_setup"),
                              ("token_sha256", "idx_external_agents_token")):
            plan = db.execute(f"EXPLAIN QUERY PLAN SELECT agent_id,name,state,setup_expires_at "
                              f"FROM external_agents INDEXED BY {index} WHERE {column} IS NOT NULL LIMIT 4097")
            self.assertIn("SEARCH", plan.fetchone()[3])
        costs = {"steps": 0, "rows": 0, "bytes": 0}

        def steps():
            costs["steps"] += 100
            return 0

        def measure(cursor, values):
            costs["rows"] += 1
            costs["bytes"] += sum(len(v.encode()) if isinstance(v, str) else 8 for v in values)
            return original(cursor, values)

        with db._lock:
            original = db._conn.row_factory
            try:
                db._conn.row_factory = measure
                db._conn.set_progress_handler(steps, 100)
                start = time.monotonic()
                with self.assertRaisesRegex(ValueError, "^name_taken$"):
                    db.start_external_agent("conflict", "éLAN")
                print("D4 conflict", costs, f"seconds={time.monotonic()-start:.4f}")
            finally:
                db._conn.set_progress_handler(None, 0)
                db._conn.row_factory = original
        self.assertEqual(costs["rows"], 1000)
        self.assertLess(costs["steps"], 30000)
        cursor = 0
        identities = []
        size = 0
        for _ in range(86):
            page, cursor = db.list_external_agents(cursor)
            size += len(json.dumps(page, ensure_ascii=False).encode())
            identities.extend(r["agent_id"] for r in page)
            if cursor is None:
                break
        self.assertIsNone(cursor)
        self.assertEqual(identities, [f"EA-{i}" for i in range(1, 11001)])
        print(f"D4 list rows={len(identities)} json_bytes={size}")
        self.assertEqual(len(db.query_audit_logs(task_id="external_agents:EA-10001", limit=200)[0]), 101)
        self.assertEqual(len(db.query_audit_logs(limit=100)[0]), 100)
        self.now += timedelta(seconds=600)
        cursor = 0
        # At most 22 full row pages and 21 full end batches, plus a restart and EOF.
        for tick in range(70):
            if tick == 23:
                self.restart()
                db = self.db
                cursor = 0
            cursor = db.sweep_external_agents(cursor)
            if not cursor:
                break
        self.assertEqual(cursor, 0)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM external_agents WHERE ended_cause='setup_lapsed'").fetchone()[0], 667)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM external_agents WHERE state='registered'").fetchone()[0], 333)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM audit_log WHERE action='external_agent_ended'").fetchone()[0], 667)
        self.assertEqual(db.external_agent_by_key("live999")["ended_cause"], "setup_lapsed")
        print(f"D4 drain ticks={tick+1}")


    def test_name_scan_exhaustion(self):
        db = self.db
        # Populate the supported threshold with unique synthetic credential digests.
        with closing(sqlite3.connect(self.path)) as other:
            other.executemany(
                "INSERT INTO external_agents(agent_id,name,create_key,state,created_by,created_at,setup_sha256,"
                "setup_expires_at) VALUES(?,?,?,'pending','founder',?,?,?)",
                ((f"EA-{i}", f"N{i}", f"K{i}", self.now.isoformat(), hashlib.sha256(str(i).encode()).hexdigest(),
                  (self.now + timedelta(minutes=10)).isoformat()) for i in range(1, 4096)),
            )
            other.execute("INSERT INTO org_settings(section,value_json,updated_at) VALUES('external_agent_counter','4095',?)",
                          (self.now.isoformat(),))
            other.commit()
        for i in (4096, 4097):
            self.assertEqual(db.start_external_agent(f"K{i}", f"N{i}")[0]["agent_id"], f"EA-{i}")
        with self.assertRaisesRegex(ValueError, "^try_again$"):
            db.start_external_agent("next", "unused")
        self.assertEqual(db.get_org_setting("external_agent_counter"), "4097")
        self.assertIsNone(db.external_agent_by_key("next"))
        self.assertEqual(db.start_external_agent("K4097", "unused")[0]["name"], "N4097")
        self.assertEqual(db.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0], 2)
        db.cancel_external_agent("EA-4096", 1)
        self.assertEqual(db.start_external_agent("next", "unused")[0]["agent_id"], "EA-4098")

    def test_scheduler_retries_failed_org(self):
        from types import SimpleNamespace
        import threading
        from scripts.test_database_lock_liveness import private_org
        from runtime.daemon.thread_breaker_scheduler import thread_breaker_scheduler_loop

        async def run():
            with private_org() as (a, _), private_org() as (b, _):
                orgs = {"alpha": a, "beta": b}
                for slug, org in orgs.items():
                    org.slug = slug
                    org.root = self.path.parent / slug
                    org.db_lock = asyncio.Lock()
                    org.db.insert_thread(ThreadRecord(id=THREAD, subject="Guest"))
                    org.db.invite_thread_guest(THREAD, app_id="claude_desktop")
                    org.db.execute("UPDATE thread_guests SET invite_expires_at='2000-01-01T00:00:00+00:00'")
                    org.db.commit()
                    for i in range(65):
                        _, code = org.db.start_external_agent(f"k{i}", f"name{i}")
                        if i % 2:
                            org.db.redeem_external_code(code)
                self.now += timedelta(minutes=10)
                seen = []
                main = threading.get_ident()
                original = a.db.sweep_external_agents
                healthy = b.db.sweep_external_agents
                first = True

                def sweep(org, method, after):
                    nonlocal first
                    seen.append((org.slug, after, threading.get_ident() != main, org.db_lock.locked()))
                    if first:
                        first = False
                        raise sqlite3.OperationalError("synthetic unavailable")
                    return method(after)

                class StopTick(BaseException):
                    pass

                rounds = 0
                def snapshot():
                    nonlocal rounds
                    rounds += 1
                    if rounds == 6:
                        raise StopTick
                    return orgs

                state = SimpleNamespace(orgs_snapshot=snapshot)
                service = SimpleNamespace(probe=lambda: None, ready=lambda: False)
                with patch.object(a.db, "sweep_external_agents", lambda after: sweep(a, original, after)), \
                        patch.object(b.db, "sweep_external_agents", lambda after: sweep(b, healthy, after)), \
                        patch("runtime.org_secrets.store.store_for", return_value=service), \
                        patch("runtime.daemon.thread_breaker_scheduler.publish_thread_event") as publish, \
                        self.assertLogs("runtime.daemon.thread_breaker_scheduler", level="ERROR") as logged:
                    with self.assertRaises(StopTick):
                        await asyncio.wait_for(thread_breaker_scheduler_loop(state, interval_seconds=0), 10)
                self.assertEqual(len(logged.records), 1)
                self.assertIn("external registration sweep failed for org alpha", logged.records[0].getMessage())
                self.assertEqual(publish.await_count, 2)
                self.assertEqual([s for s, *_ in seen], ["alpha", "beta"] * 5)
                self.assertTrue(all(worker and locked for _, _, worker, locked in seen))
                self.assertEqual([pos for _, pos, *_ in seen], [0, 0, 0, 32, 32, 64, 64, 0, 0, 0])
                for org in orgs.values():
                    self.assertFalse(org._runner_tasks)
                    self.assertEqual(org.db.list_thread_guests(THREAD)[0]["state"], "ended")
                    self.assertEqual(org.db.execute("SELECT COUNT(*) FROM external_agents WHERE state='ended'").fetchone()[0], 65)
                    self.assertEqual(org.db.execute(
                        "SELECT COUNT(*) FROM audit_log WHERE action='external_agent_ended'").fetchone()[0], 65)
        asyncio.run(run())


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
