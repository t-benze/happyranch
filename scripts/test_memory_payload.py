"""Focused memory and KB checks with isolated test orgs and offline clients."""
from __future__ import annotations

import argparse
import asyncio
from contextlib import AsyncExitStack, asynccontextmanager, redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
from functools import partial
import hashlib
import io
import json
import os
from pathlib import Path
import re
import sqlite3
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
import yaml

from cli.commands import kb, learning
from runtime.daemon.routes import kb as kb_routes
from runtime.infrastructure.kb_store import KBStore, KBEntry, InvalidSlug
from scripts.test_dream_scheduling import DreamSchedulingTests
from runtime.daemon.routes import agents
from runtime.daemon.routes._org_dep import resolve_org
from runtime.daemon.sessions import SessionTracker
from runtime.infrastructure.database import Database
from runtime.models import DreamRecord, DreamStatus, TaskRecord, TaskStatus
from runtime.infrastructure.learnings_store import InvalidLearningEntry, MemoryItem, MemoryStore


D = "2026-01-02"
Z = "2026-01-02T03:04:05Z"
ISO = "2026-01-02T03:04:05+00:00"


class PayloadFixture(unittest.TestCase):
    entries = "/api/v1/orgs/synthetic/agents/synthetic/memory/entries/"
    correction = "Correction --- second opinion"

    def setUp(self) -> None:
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.root = root
        (root / "org").mkdir()
        (root / "kb").mkdir()
        self.kb = KBStore(root / "kb")
        self.store = MemoryStore(root / "workspaces/synthetic/memory")
        self.store.root.mkdir(parents=True)
        self.db = Database(root / "audit.db")
        self.addCleanup(self.db.close)
        org = SimpleNamespace(root=root, db=self.db, sessions=SessionTracker(), db_lock=asyncio.Lock())
        org.kb_lock = asyncio.Lock()
        app = FastAPI()
        app.include_router(kb_routes.router, prefix="/api/v1/orgs/{slug}")
        app.include_router(agents.router, prefix="/api/v1/orgs/{slug}")
        app.dependency_overrides[resolve_org] = lambda: org
        self.enterContext(patch.dict(os.environ, HAPPYRANCH_DAEMON_HOME=str(root)))
        (root / "daemon.token").write_text("synthetic")
        self.client = self.enterContext(TestClient(app, headers={"Authorization": "Bearer synthetic"}))
        self.parser = argparse.ArgumentParser()
        groups = self.parser.add_subparsers()
        learning.register(groups)
        kb.register(groups)

    def __enter__(self):
        self.setUp()
        return self

    def __exit__(self, *args):
        self.doCleanups()

    def snapshot(self):
        from scripts.test_agent_retirement import files, rows
        return (files(self.root / "workspaces"), files(self.root / "kb"),
                rows(self, "audit_log"), rows(self, "kb_views"), self.store.root.exists())

    def run_payload(self, group, verb, text, rejected=None):
        path = self.root / ("payload.md" if group == "kb" else "payload.yaml")
        path.write_bytes(text.encode())
        argv = [group, verb, "--org", "synthetic", "--agent", "synthetic"]
        if verb == "update":
            argv.append("dated" if group == "kb" else "MEM-001")
        args = self.parser.parse_args([*argv, "--from-file", str(path)])
        responses = []
        self.client.event_hooks["response"] = [responses.append]
        before = self.snapshot()
        with (patch.object(kb.OpcClient, "from_env", return_value=self.client),
              patch.object(learning._shared, "_fetch_available_orgs", return_value=["synthetic"]),
              patch.object(self.client, "request", wraps=self.client.request) as attempts,
              redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()) as err):
            if rejected is not None:
                with self.assertRaises(SystemExit) as caught:
                    args.func(args)
                self.assertEqual(caught.exception.code, 1)
                self.assertEqual(out.getvalue(), "")
                self.assertNotIn("Traceback", err.getvalue())
                self.assertIn(f"field '{rejected}'", err.getvalue())
                if rejected != "slug":
                    self.assertIn("quote", err.getvalue().lower())
                attempts.assert_not_called()
                self.assertEqual(responses, [])
                self.assertEqual(self.snapshot(), before)
                return
            args.func(args)
        attempts.assert_called_once()
        self.assertEqual(len(responses), 1)
        response, = responses
        self.assertEqual(response.status_code, 201 if group != "kb" and verb == "add" else 200)
        self.assertEqual(response.request.method, "PUT" if group != "kb" and verb == "update" else "POST")
        self.assertIn("ok:", out.getvalue())
        return response.request


class MemoryGetTests(PayloadFixture):
    def test_yaml_date_cli_roundtrip(self):
        for group, scalar in (("memory", D), ("learning", Z)):
            for verb in ("add", "update"):
                for prefix in ("\ufeffbody: ", "body:\n  ", "body: &t\n  "):
                    tail = scalar + " #123 follow-up"
                    for raw, expected in ((tail, None), (f'"{tail}"', tail), (D, D), (Z, None),
                                          (f'"{Z}"', Z), ("JSON", Z)):
                        with self.subTest(group=group, verb=verb, prefix=prefix, raw=raw), PayloadFixture() as case:
                            if verb == "update":
                                case.store.write_entry(MemoryItem("MEM-001", "note-1", "Old", "ci",
                                                                  "Original sentinel\n"), "synthetic")
                                case.store.regenerate_index()
                            text = prefix + raw + "\nslug: note-1\ntitle: Test\ntopic: ci\n"
                            if raw == "JSON":
                                text = json.dumps(dict(body=Z, slug="note-1", title="Test", topic="ci"))
                            request = case.run_payload(group, verb, text, "body" if expected is None else None)
                            if expected is not None:
                                self.assertEqual(json.loads(request.content)["body"], expected)
                                self.assertEqual(case.store.read_entry("MEM-001").body, expected + "\n")
                                self.assertEqual((case.store.root / "_index.md").read_text().count("MEM-001"), 1)
                                self.assertEqual([r["action"] for r in case.db.get_audit_logs("AGENT-synthetic")],
                                                 ["memory_added" if verb == "add" else "memory_updated"])


    def add(self, n: int, **fields) -> None:
        item = MemoryItem(f"MEM-{n:03}", f"note-{n}", "Title", "topic", f"Advice {n} 界\n\n", **fields)
        self.store.write_entry(item, "synthetic")

    def read(self, key: str, *flags: str) -> tuple[str, dict]:
        args = self.parser.parse_args(["memory", "get", "--org", "synthetic",
                                       "--agent", "synthetic", key, *flags])
        responses = []
        self.client.event_hooks["response"] = [responses.append]
        with patch.object(learning, "_learning_client", return_value=self.client), redirect_stdout(io.StringIO()) as out:
            args.func(args)
        self.assertEqual(responses[-1].status_code, 200)
        with self.subTest(requests=key):
            self.assertEqual(len(responses), 1)
        return out.getvalue(), responses[-1].json()

    def test_status_before_body(self) -> None:
        self.add(1, source_task="TASK-101")
        self.add(2, source_task="DREAM-201")
        self.add(3, lifecycle="evicted")
        self.add(4)
        self.store.promote("MEM-004", "current", "synthetic")
        self.add(5, provenance="inherited", imported_at="2026-01-01", inherited_from={
            "archive_id": "archive", "archive_version": 1, "archive_item_id": "item",
            "source_id": "original", "source_dates": [
                {"reference_id": "ref", "authored_at": None, "observed_at": None}],
        })
        self.add(6)
        path = self.store.path_for("MEM-006", "note-6")
        path.write_text(path.read_text().replace("lifecycle: valid\n", ""))
        self.add(7, supersedes="LRN-002")
        self.add(8, supersedes="MEM-007")
        baseline = set("id slug title topic tags body source_task related_to supersedes promoted_to "
                       "authored_by authored_at updated_by updated_at lifecycle provenance inherited_from "
                       "imported_at salience last_verified age_days".split())
        warning = "historical only, check current guidance before acting"
        cases = [
            ("valid", "reported source: TASK-101"),
            ("superseded", warning),
            ("evicted", warning),
            ("promoted pointer", "pointer: read KB current for current content"),
            ("valid", "provenance: inherited"),
            ("unknown", "reported source: unknown"),
        ]
        for n, (status, cue) in enumerate(cases, 1):
            mid = f"MEM-{n:03}"
            body = self.store.path_for(mid, f"note-{n}").read_text().split("\n---\n\n")[1]
            for key in (mid, f"LRN-{n:03}", f"note-{n}"):
                with self.subTest(n=n, key=key):
                    text, api = self.read(key)
                    self.assertTrue(text.endswith(body + "\n"))
                    header = text[:-len(body)-1]
                    self.assertIn("status: " + status, header)
                    self.assertIn(cue, header)
                    self.assertEqual(api["status"], status)
                    for field in ("status", "guidance", "reported_source", "replacement",
                                  "inherited_from", "imported_at", "last_verified"):
                        self.assertLess(list(api).index(field), list(api).index("body"))
                    if n in (2, 3, 4):
                        self.assertEqual(api["guidance"], cue)
                    if n == 2:
                        self.assertEqual(api["replacement"], "MEM-008")
                        self.assertIn("replacement: MEM-008", header)
                        self.assertIn("reported source: DREAM-201", header)
                    if n == 5:
                        self.assertIn("original", header)
                        self.assertIn("imported_at:", header)
                    self.assertEqual(api["body"].encode(), body.encode())
                    self.assertTrue(baseline <= api.keys())
                    self.assertEqual(json.loads(self.read(key, "--json")[0]), api)
        rows = [r for r in self.db.get_audit_logs("AGENT-synthetic") if r["action"] == "memory_read"]
        self.assertEqual(len(rows), 36)
        self.assertTrue(all(set(row["payload"]) == {"id", "slug"} for row in rows))

    def test_instilled_status_before_body(self) -> None:
        from scripts.verify_knowledge_instill import fixture, submit

        with fixture() as f:
            mid = submit(f, items=["item-1"]).results[0].memory_id
            source = next(f.memory.root.glob(f"{mid}-*.md"))
            (self.store.root / source.name).write_bytes(source.read_bytes())
        front, body = (self.store.root / source.name).read_text().split("\n---\n\n", 1)
        self.assertNotIn("lifecycle:", front)
        self.assertNotIn("content_updated_at:", front)
        for key in (mid, mid.replace("MEM-", "LRN-"), source.stem[len(mid)+1:]):
            with self.subTest(key=key):
                text, api = self.read(key)
                self.assertEqual(api["status"], "unknown")
                self.assertIsNone(api["content_updated_at"])
                self.assertEqual(api["provenance"], "inherited")
                self.assertEqual(api["inherited_from"]["source_id"], "source")
                self.assertEqual(api["body"], body)
                self.assertTrue(text.endswith(body + "\n"))
                header = text[:-len(body)-1]
                self.assertIn("status: unknown", header)
                self.assertIn("provenance: inherited", header)
                self.assertIn('"source_id": "source"', header)
                self.assertIn(api["imported_at"], header)

    def test_slug_suffix_collision(self) -> None:
        for n, slug in ((4, "check"), (5, "5-check"), (6, "6-check")):
            self.store.write_entry(MemoryItem(
                f"MEM-{n:03}", slug, "Title", "topic", f"Advice {n}",
                supersedes="MEM-004" if n == 5 else None,
            ), "synthetic")
        # Put the suffix matches first regardless of filesystem enumeration order.
        glob = Path.glob
        with patch.object(Path, "glob", lambda root, pattern: iter(sorted(glob(root, pattern), reverse=True))):
            for key in ("MEM-004", "LRN-004", "check"):
                with self.subTest(key=key):
                    text, api = self.read(key)
                    self.assertEqual(api["id"], "MEM-004")
                    self.assertEqual(api["status"], "superseded")
                    self.assertEqual(api["replacement"], "MEM-005")
                    self.assertEqual(api["body"], "Advice 4\n")
                    self.assertTrue(text.endswith("Advice 4\n\n"))
                    self.assertIn("historical only, check current guidance before acting", text.split("Advice")[0])
                    self.assertIn("replacement: MEM-005", text.split("Advice")[0])

    def test_replacement_identity(self) -> None:
        self.add(1)
        self.add(2, supersedes="LRN-001")
        path = self.store.path_for("MEM-002", "note-2")
        for role in ("candidate", "intermediate"):
            if role == "intermediate":
                self.add(3, supersedes="MEM-002")
            original = path.read_text()
            with self.subTest(role=role, case="mismatched id"):
                path.write_text(original.replace("id: MEM-002", "id: MEM-999"))
                text, api = self.read("MEM-001")
                self.assertEqual(api["replacement"], "ambiguous")
                self.assertIn("replacement: ambiguous", text)
            path.write_text(original)
            for duplicate in ("MEM-002", "LRN-002"):
                # The old file from a rename may have no supersedes link.
                old = self.store.path_for(duplicate, "old")
                old.write_text(f"---\nid: {duplicate}\nslug: old\n---\n\nOld\n")
                with self.subTest(role=role, duplicate=duplicate):
                    text, api = self.read("LRN-001")
                    self.assertEqual(api["replacement"], "ambiguous")
                    self.assertIn("replacement: ambiguous", text)
                old.unlink()
        path.rename(self.store.path_for("LRN-002", "note-2"))
        self.assertEqual(self.read("MEM-001")[1]["replacement"], "MEM-003")

    def test_posted_fork_with_inline_dashes(self) -> None:
        titles = ("Original", "Correction", "Correction --- second opinion")
        for n, title in enumerate(titles, 1):
            response = self.client.post("/api/v1/orgs/synthetic/agents/synthetic/memory/entries/", json={
                "slug": f"note-{n}", "title": title, "topic": "topic",
                "body": f"Advice {n}\n---\nDetails\n",
                "supersedes": "MEM-001" if n > 1 else None,
            })
            self.assertEqual(response.status_code, 201)
            self.assertEqual(response.json()["id"], f"MEM-{n:03}")

        for n, title in enumerate(titles, 1):
            for key in (f"MEM-{n:03}", f"LRN-{n:03}", f"note-{n}"):
                with self.subTest(key=key):
                    text, api = self.read(key)
                    self.assertEqual(api["body"], f"Advice {n}\n---\nDetails\n")
                    self.assertEqual(api["title"], title)
                    self.assertEqual(api["status"], "superseded" if n == 1 else "valid")
                    if n == 1:
                        self.assertEqual(api["replacement"], "ambiguous")
                        self.assertIn("replacement: ambiguous", text)

    def post_note(self, n: int, **fields: object) -> dict:
        payload = dict(slug=f"note-{n}", title="Original", topic="topic",
                       body=f"Advice {n}\n---\nDetails\n")
        payload.update(fields)
        created = datetime(2026, 1, n, tzinfo=timezone.utc)
        with patch("runtime.infrastructure.learnings_store.command_time", return_value=created):
            response = self.client.post(self.entries, json=payload)
        self.assertEqual(response.status_code, 201, response.text)
        self.assertEqual(response.json()["id"], f"MEM-{n:03}")
        stamp = created.strftime("%Y-%m-%dT%H:%M:%SZ")
        return dict(payload, id=f"MEM-{n:03}", authored_by="synthetic", authored_at=stamp,
                    content_updated_at=stamp, lifecycle="valid")

    def assert_note(self, note: dict, replacement: str = "none found") -> None:
        mid, slug = note["id"], note["slug"]
        expected = {"source_task": None, "supersedes": None, "promoted_to": None, **note}
        with self.subTest(file=mid):
            path = self.store.root / f"{mid}-{slug}.md"
            self.assertEqual(list(self.store.root.glob(f"*-{mid[4:]}-*.md")), [path])
            front, body = path.read_bytes().split(b"\n---\n\n", 1)
            self.assertEqual(body, note["body"].encode())
            metadata = yaml.safe_load(front)
            for name, value in expected.items():
                if name != "body":
                    self.assertEqual(metadata.get(name), value, name)
        for key in (mid, "LRN-" + mid[4:], slug):
            with self.subTest(key=key):
                text, api = self.read(key)
                self.assertEqual(api["replacement"], replacement)
                self.assertEqual(api["status"], "promoted pointer" if note.get("promoted_to") else note["lifecycle"])
                self.assertEqual(api["reported_source"], expected["source_task"])
                self.assertEqual({k: api[k] for k in expected}, expected)
                self.assertTrue(text.endswith(note["body"] + "\n"))
                if note["lifecycle"] in ("superseded", "evicted"):
                    self.assertIn("historical only, check current guidance before acting", text)
                    self.assertIn("replacement: " + replacement, text)

    def test_repeated_put_preserves_retirement(self) -> None:
        original = self.post_note(1, body="Advice 1\n")
        self.post_note(2, supersedes="MEM-001")
        edit = dict(slug="note-1", title=self.correction, topic="topic", body="Advice 1\n")
        for day in (3, 4):
            with patch("runtime.infrastructure.learnings_store.datetime", wraps=datetime) as clock:
                clock.now.return_value = datetime(2026, 1, day, tzinfo=timezone.utc)
                response = self.client.put(self.entries + "MEM-001", json=edit)
            with self.subTest(day=day):
                self.assertEqual(response.status_code, 200, response.text)
                original.update(edit, lifecycle="superseded", content_updated_at=f"2026-01-0{day}T00:00:00Z")
                self.assert_note(original, "MEM-002")

    def test_retired_inline_intermediate_and_fork(self) -> None:
        first = self.post_note(1)
        middle = self.post_note(2, title=self.correction, source_task="TASK-12", supersedes="MEM-001")
        third = self.post_note(3, supersedes="MEM-002")
        first["lifecycle"] = middle["lifecycle"] = "superseded"
        self.assert_note(first, "MEM-003")
        self.assert_note(middle, "MEM-003")
        self.assert_note(third)
        fourth = self.post_note(4, supersedes="MEM-001")
        self.assert_note(first, "ambiguous")
        self.assert_note(middle, "MEM-003")
        self.assert_note(fourth)

    def test_retire_inline_slug_in_place(self) -> None:
        first = self.post_note(1, slug="check---this", source_task="TASK-12")
        self.post_note(2, supersedes="MEM-001")
        self.assert_note(dict(first, lifecycle="superseded"), "MEM-002")

    def test_inline_lifecycle(self) -> None:
        self.post_note(1)
        note = self.post_note(2, title=self.correction, source_task="TASK-12", supersedes="MEM-001")
        for state in ("evicted", "valid"):
            response = self.client.patch(self.entries + "LRN-002/lifecycle",
                                         json={"lifecycle": state, "reason": "fixture"})
            self.assertEqual(response.status_code, 200, response.text)
            self.assert_note(dict(note, lifecycle=state))

    def test_inline_promotion(self) -> None:
        self.post_note(1)
        note = self.post_note(2, title=self.correction, source_task="TASK-12", supersedes="MEM-001")
        kb = self.store.root.parents[2] / "kb"
        kb.mkdir(exist_ok=True)
        (kb / "current.md").write_text("Current guidance\n")
        response = self.client.post(self.entries + "MEM-002/promote", json={"kb_slug": "current"})
        self.assertEqual(response.status_code, 200, response.text)
        stamp = response.json()["updated_at"]
        stub = f"See KB precedent: `current`.\n\n_Promoted from local learning MEM-002 on {stamp}._\n"
        self.assert_note(dict(note, promoted_to="current", body=stub))

    def test_put_preserves_omitted_source_and_link(self) -> None:
        first = self.post_note(1)
        note = self.post_note(2, title=self.correction, source_task="TASK-12", supersedes="MEM-001")
        restored = self.client.patch(self.entries + "MEM-001/lifecycle",
                                     json={"lifecycle": "valid", "reason": "fixture"})
        self.assertEqual(restored.status_code, 200)
        edit = dict(slug="renamed---note", title=self.correction, topic="topic", body="Edited\n")
        for fields in ({}, {"supersedes": None, "source_task": None}):
            with self.subTest(fields=fields):
                response = self.client.put(self.entries + "LRN-002", json={**edit, **fields})
                self.assertEqual(response.status_code, 200, response.text)
                note.update(edit, content_updated_at=response.json()["updated_at"], **fields)
                self.assert_note(note)
                self.assert_note(first, "none found" if fields else "MEM-002")

    def test_put_after_partial_restore(self) -> None:
        self.post_note(1, title="Plain note")
        note = self.post_note(2, title="Plain note", source_task="TASK-12", supersedes="LRN-001")
        root = self.store.root
        backup = root.rename(root.with_name("backup"))
        root.mkdir()
        path = root / "MEM-002-note-2.md"
        original = (backup / path.name).read_bytes()
        edit = dict(slug="note-2", title="Plain note", topic="topic", body="Edited")
        for key in ("MEM-002", "LRN-002"):
            with self.subTest(key=key):
                path.write_bytes(original)
                self.assert_note(note)
                before = {p.name: p.read_bytes() for p in root.iterdir()}
                audits = self.db.get_audit_logs("AGENT-synthetic")
                explicit = self.client.put(self.entries + key, json=dict(edit, supersedes="LRN-001"))
                self.assertEqual(explicit.status_code, 400, explicit.text)
                self.assertEqual(explicit.json()["detail"], {"error": "unknown_supersedes"})
                self.assertEqual({p.name: p.read_bytes() for p in root.iterdir()}, before)
                self.assertEqual(self.db.get_audit_logs("AGENT-synthetic"), audits)
                self.assertEqual(path.read_bytes(), original)
                response = self.client.put(self.entries + key, json=edit)
                self.assertEqual(response.status_code, 200, response.text)
                self.assert_note(dict(note, body="Edited\n", content_updated_at=response.json()["updated_at"]))

        missing = self.client.put(self.entries + "MEM-001", json=edit)
        self.assertEqual(missing.status_code, 404, missing.text)
        self.assertEqual(missing.json()["detail"], {"error": "id_not_found", "id": "MEM-001"})

    def test_add_unknown_predecessor(self) -> None:
        response = self.client.post(self.entries, json=dict(
            slug="note", title="New", topic="topic", body="Advice", supersedes="MEM-999"))
        self.assertEqual(response.status_code, 400, response.text)
        self.assertEqual(response.json()["detail"], {"error": "unknown_supersedes"})
        self.assertEqual(list(self.store.root.iterdir()), [])
        self.assertEqual(self.db.get_audit_logs("AGENT-synthetic"), [])

    def test_yaml_date_identity(self):
        for raw, mid in ((D, D), (Z, ISO)):
            with self.subTest(raw=raw), PayloadFixture() as case:
                path = case.store.path_for("MEM-001", "legacy")
                path.write_text(f"---\nid: {raw}\nslug: 2026-02-03\ntitle: Advice\ntopic: topic\n"
                                "salience: 0\nauthored_at: 2020-01-01\n---\nBody\n")
                before = case.snapshot()[0]
                search = case.client.post(self.entries + "search", json={"query": "Advice"})
                get = case.client.get(self.entries + "MEM-001")
                self.assertEqual((search.status_code, get.status_code), (200, 200))
                hit, = search.json()["hits"]
                for row in (hit, get.json()):
                    self.assertEqual((row["id"], row["slug"]), (mid, "2026-02-03"))
                self.assertEqual([(r["action"], r["payload"]) for r in case.db.get_audit_logs("AGENT-synthetic")], [
                    ("memory_search", dict(agent="synthetic", memory_ids=[mid], hit_count=1, kb_hit_count=0)),
                    ("memory_read", dict(id=mid, slug="2026-02-03"))])
                self.assertEqual(case.store.render_memory_digest("").digest_ids, ())
                self.assertEqual(case.snapshot()[0], before)
                for field, body in ((f"related_to: [{raw}]", "Advice"), (f"supersedes: {raw}", "Advice"),
                                    ("", f"({mid})"), ("", "Advice")):
                    case.store.path_for("MEM-002", "ref").write_text(
                        f"---\nid: MEM-002\nslug: ref\n{field}\n---\n{body}\n")
                    result = case.store.compact(dry_run=True)
                    if field or body != "Advice":
                        self.assertEqual([s for s in result.skipped if s["id"] == mid],
                                         [dict(id=mid, reason="referenced_by_others")])
                    else:
                        self.assertEqual([c.id for c in result.candidates], [mid])

    def test_yaml_date_rename(self):
        for raw, mid in ((D, D), (Z, ISO)):
            with self.subTest(raw=raw), PayloadFixture() as case:
                for n in (1, 2):
                    case.store.path_for(f"MEM-{n:03}", f"legacy-{n}").write_text(
                        f"---\nid: {raw}\nslug: legacy-{n}\ntitle: Advice\ntopic: topic\n---\nOriginal {n}\n")
                payload = dict(slug="changed", title="Edited", topic="topic", body="First")
                response = case.client.put(self.entries + "LRN-001", json=payload)
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(response.json()["id"], mid)
                self.assertTrue(case.store.path_for("MEM-001", "changed").is_file())
                self.assertFalse(case.store.path_for("MEM-001", "legacy-1").exists())
                self.assertEqual(case.store.next_id(), "MEM-003")
                self.assertEqual(len(case.store.list_entries()), 2)
                self.assertIn("Edited", (case.store.root / "_index.md").read_text())
                self.assertEqual(case.client.get(self.entries + "MEM-001").json()["id"], mid)
                before = case.snapshot()
                collision = case.client.put(self.entries + "MEM-002", json=payload | {"body": "Second"})
                self.assertEqual(collision.status_code, 409)
                self.assertEqual(collision.json()["detail"]["error"], "slug_exists")
                self.assertEqual(case.snapshot(), before)
                self.assertEqual(case.store.read_entry("MEM-001").body, "First\n")
                self.assertEqual(case.store.read_entry("MEM-002").body, "Original 2\n")

    def test_yaml_date_collection_shape(self):
        from runtime.infrastructure.memory_migration import migrate_workspace

        for field in ("tags", "related_to"):
            for action in ("get", "patch", "migrate"):
                with self.subTest(field=field, action=action), PayloadFixture() as case:
                    path = case.store.path_for("MEM-001", "legacy")
                    mid, value = "MEM-001", D
                    if action == "migrate":
                        legacy = case.store.root.rename(case.store.root.with_name("learnings"))
                        path = legacy / "LRN-001-legacy.md"
                        mid, value = "LRN-001", Z
                    path.write_text(f"---\nid: {mid}\nslug: legacy\ntitle: Note\ntopic: ci\n{field}: {value}\n---\nBody\n")
                    before = case.snapshot()
                    if action == "patch":
                        response = case.client.patch(self.entries + mid + "/lifecycle",
                                                     json=dict(lifecycle="superseded", reason="Review"))
                        self.assertEqual(response.status_code, 400)
                        self.assertEqual(response.json()["detail"]["error"], "invalid_metadata")
                    else:
                        with self.assertRaises(InvalidLearningEntry) as error:
                            if action == "get":
                                case.store.read_with_replacement(mid)
                            else:
                                migrate_workspace(legacy.parent)
                        self.assertEqual(error.exception.code, "invalid_metadata")
                        if action == "get":
                            with TestClient(case.client.app, headers=case.client.headers,
                                            raise_server_exceptions=False) as client:
                                refused = client.get(self.entries + mid)
                            self.assertEqual(refused.status_code, 400)
                            self.assertEqual(refused.json()["detail"]["error"], "invalid_metadata")
                    self.assertEqual(case.snapshot(), before)
        path = self.store.path_for("MEM-001", "legacy")
        path.write_text(f"---\nid: MEM-001\nslug: legacy\ntitle: Note\ntopic: ci\n"
                        f"tags: &dates [{D}, {Z}, '{Z}']\nrelated_to: *dates\n---\nBody\n")
        response = self.client.patch(self.entries + "MEM-001/lifecycle",
                                     json=dict(lifecycle="superseded", reason="Review"))
        self.assertEqual(response.status_code, 200)
        saved = yaml.safe_load(path.read_text().split("---")[1])
        for field in ("tags", "related_to"):
            self.assertEqual(saved[field], [D, ISO, Z])

    def test_retained_scalar_collections(self):
        from runtime.config import Settings
        from runtime.infrastructure.memory_migration import migrate_workspace
        from runtime.orchestrator.workspace_adapters import PersistentWorkspaceSetup

        payload = dict(slug="extra", title="Extra", topic="ci", body="New")
        for field, tag in (("related_to: MEM-002", ""), ("tags: ci", "ci"), ("tags: ''", ""),
                           ("tags: off", "off"), ("tags: 123", "123")):
            with PayloadFixture() as case:
                source = case.store.path_for("MEM-001", "legacy")
                source.write_text(f"---\nid: MEM-001\nslug: legacy\ntitle: Legacy\ntopic: ci\n{field}\n"
                                  "salience: 0\nauthored_at: 2020-01-01\n---\nAdvice\n")
                before = source.read_bytes()
                peer = case.store.path_for("MEM-002", "peer")
                peer.write_text("---\nid: MEM-002\nslug: peer\ntitle: Peer\ntopic: ci\n"
                                "salience: 0\nauthored_at: 2020-01-01\n---\nPeer\n")
                with self.subTest(field=field, action="bootstrap"):
                    PersistentWorkspaceSetup(Settings()).ensure(source.parent.parent, "synthetic")
                    index = (source.parent / "_index.md").read_text()
                    tags = f"  [tags: {tag}]" if tag else ""
                    self.assertIn(f"`MEM-001` — Legacy{tags}  (experiential, salience 0)", index)
                    self.assertEqual(source.read_bytes(), before)
                with self.subTest(field=field, action="add"):
                    added = case.client.post(self.entries, json=payload)
                    self.assertEqual(added.status_code, 201, added.text)
                    self.assertEqual(source.read_bytes(), before)
                with self.subTest(field=field, action="update"):
                    edited = case.client.put(self.entries + "MEM-002", json=dict(payload, slug="peer"))
                    self.assertEqual(edited.status_code, 200, edited.text)
                    self.assertEqual(case.store.read_entry("MEM-002").body, "New\n")
                    self.assertEqual(source.read_bytes(), before)
                with self.subTest(field=field, action="compact"):
                    result = case.store.compact(dry_run=False)
                    if field.startswith("related_to"):
                        self.assertIn(dict(id="MEM-002", reason="referenced_by_others"), result.skipped)
                        self.assertEqual(result.evicted, [])
                    else:
                        self.assertEqual(result.evicted, ["MEM-002"])
                    self.assertEqual(source.read_bytes(), before)
                with self.subTest(field=field, action="target"):
                    response = case.client.patch(self.entries + "MEM-001/lifecycle",
                                                 json=dict(lifecycle="evicted", reason="Review"))
                    self.assertEqual(response.status_code, 400)
                    self.assertEqual(response.json()["detail"]["error"], "invalid_metadata")
                    self.assertEqual(source.read_bytes(), before)
                    legacy = source.parent.rename(source.parent.with_name("learnings"))
                    snapshot = case.snapshot()
                    with self.assertRaises(InvalidLearningEntry) as error:
                        migrate_workspace(legacy.parent)
                    self.assertEqual(error.exception.code, "invalid_metadata")
                    self.assertEqual(case.snapshot(), snapshot)

        for field in ("related_to: 2026-01-02", "tags: 2026-01-02T03:04:05Z"):
            with self.subTest(field=field), PayloadFixture() as case:
                source = case.store.path_for("MEM-001", "legacy")
                source.write_text(f"---\nid: MEM-001\nslug: legacy\n{field}\n---\nAdvice\n")
                snapshot = case.snapshot()
                refused = case.client.post(self.entries, json=payload)
                self.assertEqual(refused.status_code, 400)
                self.assertEqual(refused.json()["detail"]["error"], "invalid_metadata")
                self.assertEqual(case.snapshot(), snapshot)

    def test_carried_supersedes_on_restore_and_promotion(self):
        for field in (f"lifecycle: {D}", "lifecycle: paused", "tags: ci", "lifecycle: valid"):
            for operation in ("restore", "promote"):
                with self.subTest(field=field, operation=operation), PayloadFixture() as case:
                    source = case.store.path_for("MEM-001", "legacy")
                    source.write_text("---\nid: MEM-001\nslug: legacy\ntitle: Legacy\ntopic: ci\n"
                                      f"{field}\n---\nAdvice\n")
                    before = source.read_bytes()
                    state = "evicted" if operation == "restore" else "valid"
                    case.store.path_for("MEM-002", "peer").write_text(
                        "---\nid: MEM-002\nslug: peer\ntitle: Peer\ntopic: ci\n"
                        f"supersedes: MEM-001\nlifecycle: {state}\n---\nPeer\n")
                    url = self.entries + "MEM-002"
                    if operation == "restore":
                        response = case.client.patch(url + "/lifecycle", json=dict(lifecycle="valid", reason="Review"))
                        action = "memory_lifecycle_changed"
                    else:
                        case.kb.write_entry(KBEntry("current", "Current", "reference", "ci", "Body"), "synthetic")
                        response = case.client.post(url + "/promote", json={"kb_slug": "current"})
                        action = "memory_promoted"
                    self.assertEqual(response.status_code, 200, response.text)
                    saved = case.store.read_entry("MEM-002")
                    self.assertEqual((saved.supersedes, saved.lifecycle), ("MEM-001", "valid"))
                    self.assertEqual(saved.promoted_to, "current" if operation == "promote" else None)
                    self.assertEqual(source.read_bytes(), before)
                    rows = case.db.get_audit_logs("AGENT-synthetic")
                    self.assertEqual([(r["action"], r["payload"]["id"]) for r in rows], [(action, "MEM-002")])

    def test_supersession_requires_known_lifecycle(self):
        for state in (D, "paused", "null", "valid", None):
            for verb in ("post", "put"):
                with self.subTest(state=state, verb=verb), PayloadFixture() as case:
                    field = "" if state is None else f"lifecycle: {state}\n"
                    case.store.path_for("MEM-001", "legacy").write_text(
                        "---\nid: MEM-001\nslug: legacy\ntitle: Legacy\ntopic: ci\n"
                        f"{field}---\nAdvice\n")
                    case.store.path_for("MEM-002", "peer").write_text(
                        "---\nid: MEM-002\nslug: peer\ntitle: Peer\ntopic: ci\n---\nPeer\n")
                    case.store.regenerate_index()
                    before = case.snapshot()
                    payload = dict(slug="extra", title="Extra", topic="ci", body="New", supersedes="MEM-001")
                    response = (case.client.post(self.entries, json=payload) if verb == "post" else
                                case.client.put(self.entries + "MEM-002", json=payload))
                    if state not in (None, "valid"):
                        self.assertEqual(response.status_code, 400, response.text)
                        self.assertEqual(response.json()["detail"]["error"], "invalid_lifecycle")
                        self.assertEqual(case.snapshot(), before)
                        continue
                    self.assertEqual(response.status_code, 201 if verb == "post" else 200, response.text)
                    self.assertEqual(case.store.read_entry("MEM-001").lifecycle, "superseded")
                    self.assertEqual(case.store.read_entry("extra").supersedes, "MEM-001")
                    rows = case.db.get_audit_logs("AGENT-synthetic")
                    self.assertEqual([r["action"] for r in rows], [
                        "memory_lifecycle_changed", "memory_added" if verb == "post" else "memory_updated"])
                    audit = rows[0]["payload"]
                    self.assertEqual((audit["id"], audit["from_lifecycle"], audit["to_lifecycle"], audit["source"]),
                                     ("MEM-001", "valid", "superseded", "supersedes"))

    def test_retained_index_metadata(self):
        from runtime.config import Settings
        from runtime.infrastructure.memory_migration import migrate_workspace
        from runtime.orchestrator.workspace_adapters import PersistentWorkspaceSetup

        for fields, visible, dream_error in (
            ("topic: ci\ntags: {}", True, "invalid_metadata"),
            ("topic: ci\nrelated_to: {}", True, "invalid_metadata"),
            ("topic: ci\ntags: {ci: true}", True, "invalid_metadata"),
            ("topic: ci\nrelated_to: {MEM-002: peer}", True, "invalid_metadata"),
            ("topic: ci\nrelated_to: {MEM-002: peer, 2026-01-02: old}", True, "invalid_metadata"),
            ("topic: ci\nrelated_to: {MEM-002: peer, off: old}", True, "invalid_metadata"),
            ("topic: ci\ntags: !!set {ci: null}", True, "invalid_metadata"),
            ("topic: ci\nrelated_to: !!omap [{MEM-002: peer}, {2026-01-02: old}]", True, "invalid_metadata"),
            ("topic: ci\nrelated_to: !!pairs [{MEM-002: peer}, {off: old}]", True, "invalid_metadata"),
            ("topic: ci\ntags: !!omap [{ci: label}]", True, "invalid_metadata"),
            ("topic: ci\ntags: !!pairs [{ci: label}]", True, "invalid_metadata"),
            ("topic: ci\ninherited_from: {}", False, "invalid_inherited_from"),
            ("topic: ci\ninherited_from: {source_id: 2026-01-02}", False, "invalid_inherited_from"),
            ("topic: ci\ntags: [ci, 7]", False, "invalid_metadata"),
            ("topic: off", False, "invalid_metadata"),
        ):
            with PayloadFixture() as case, TestClient(case.client.app, headers=case.client.headers,
                                                      raise_server_exceptions=False) as client:
                body = "Advice" if "MEM-002: peer" in fields else "See MEM-002"
                source = case.store.path_for("MEM-001", "legacy")
                source.write_text(f"---\nid: MEM-001\nslug: legacy\ntitle: Legacy\n{fields}\n"
                                  f"salience: 0\nauthored_at: 2020-01-01\n---\n{body}\n")
                before = source.read_bytes()
                case.store.path_for("MEM-002", "peer").write_text(
                    "---\nid: MEM-002\nslug: peer\ntitle: Peer\ntopic: ci\n"
                    "salience: 0\nauthored_at: 2020-01-01\n---\nPeer\n")
                payload = dict(slug="extra", title="Extra", topic="ci", body="New")
                for action in ("bootstrap", "post", "put"):
                    with self.subTest(fields=fields, action=action):
                        if action == "bootstrap":
                            PersistentWorkspaceSetup(Settings()).ensure(source.parent.parent, "synthetic")
                        elif action == "post":
                            added = client.post(self.entries, json=payload)
                            self.assertEqual(added.status_code, 201, added.text)
                        else:
                            edited = client.put(self.entries + "MEM-002", json=dict(payload, slug="peer"))
                            self.assertEqual(edited.status_code, 200, edited.text)
                            self.assertEqual(case.store.read_entry("MEM-002").body, "New\n")
                        index = (source.parent / "_index.md").read_text()
                        self.assertEqual("MEM-001" in index, visible)
                        if "tags: {ci:" in fields or "tags: !!" in fields:
                            self.assertIn("`MEM-001` — Legacy  [tags: ci]", index)
                        if "MEM-002: peer" in fields and "old" in fields:
                            self.assertEqual(case.store.read_entry("MEM-001").related_to,
                                             ["MEM-002", "off" if "off:" in fields else D])
                        self.assertIn("MEM-002", index)
                        self.assertEqual(source.read_bytes(), before)
                with self.subTest(fields=fields, action="dream"):
                    strict = MemoryStore(source.parent, for_dream=True)
                    with self.assertRaises(InvalidLearningEntry) as error:
                        strict.read_revision(source)
                    self.assertEqual(error.exception.code, dream_error)
                with self.subTest(fields=fields, action="reference"):
                    result = case.store.compact(dry_run=False)
                    self.assertIn(dict(id="MEM-002", reason="referenced_by_others"), result.skipped)
                    self.assertEqual(result.evicted, [])
                    self.assertEqual(source.read_bytes(), before)
                with self.subTest(fields=fields, action="target"):
                    snapshot = case.snapshot()
                    refused = client.put(self.entries + "MEM-001", json=dict(payload, slug="legacy"))
                    self.assertEqual(refused.status_code, 400)
                    self.assertEqual(refused.json()["detail"]["error"], "invalid_metadata")
                    self.assertEqual(case.snapshot(), snapshot)
                with self.subTest(fields=fields, action="migration"):
                    # Exercise the original metadata even if a broken PUT edited it.
                    source.write_bytes(before)
                    legacy = source.parent.rename(source.parent.with_name("learnings"))
                    snapshot = case.snapshot()
                    with self.assertRaises(InvalidLearningEntry) as error:
                        migrate_workspace(legacy.parent)
                    self.assertEqual(error.exception.code, "invalid_metadata")
                    self.assertEqual(case.snapshot(), snapshot)

    def test_retained_scalar_access(self):
        for field, tags, links in (("related_to: MEM-002\nprovenance: directive", [], ["MEM-002"]),
                                   ("tags: ci", ["ci"], []), ("tags: ''", [], [])):
            with PayloadFixture() as case, TestClient(case.client.app, headers=case.client.headers,
                                                      raise_server_exceptions=False) as client:
                source = case.store.path_for("MEM-001", "legacy")
                source.write_text(f"---\nid: MEM-001\nslug: legacy\ntitle: Legacy\ntopic: ci\n{field}\n---\nAdvice\n")
                case.store.path_for("MEM-002", "peer").write_text(
                    "---\nid: MEM-002\nslug: peer\ntitle: Peer\ntopic: ci\n---\nPeer\n")
                before = source.read_bytes()
                with self.subTest(field=field, action="get"):
                    response = client.get(self.entries + "MEM-001")
                    self.assertEqual(response.status_code, 200, response.text)
                    self.assertEqual((response.json()["tags"], response.json()["related_to"]), (tags, links))
                    self.assertEqual(source.read_bytes(), before)
                if links:
                    with self.subTest(field=field, action="search"):
                        found = client.post(self.entries + "search", json={"query": "Advice"})
                        self.assertEqual(found.status_code, 200)
                        self.assertEqual([h["id"] for h in found.json()["hits"]], ["MEM-001"])
                    with self.subTest(field=field, action="digest"):
                        digest = case.store.render_memory_digest("Advice")
                        self.assertEqual(digest.full_body_ids, ("MEM-001",))
                        self.assertIn("Advice", digest.text)
                        self.assertEqual(source.read_bytes(), before)
                with self.subTest(field=field, action="put"):
                    snapshot = case.snapshot()
                    refused = client.put(self.entries + "MEM-001",
                                         json=dict(slug="legacy", title="Edited", topic="ci", body="New"))
                    self.assertEqual(refused.status_code, 400, refused.text)
                    self.assertEqual(refused.json()["detail"]["error"], "invalid_metadata")
                    self.assertEqual(case.snapshot(), snapshot)

    def test_yaml_date_memory_fence(self):
        path = self.store.path_for("MEM-001", "legacy")
        path.write_text(f"---\nid: MEM-001\nslug: legacy\ntitle: Test --- note\ntopic: ci\n"
                        f"updated_at: {Z}\n---\nBody\n---\nMore\n")
        note = self.client.get(self.entries + "MEM-001")
        self.assertEqual(note.status_code, 200, note.text)
        self.assertEqual((note.json()["title"], note.json()["updated_at"], note.json()["body"]),
                         ("Test --- note", ISO, "Body\n---\nMore\n"))

    def test_yaml_date_migration_refuses_invalid_id(self):
        from runtime.infrastructure.memory_migration import check_workspace_content, migrate_workspace
        legacy = self.store.root.rename(self.store.root.with_name("learnings"))
        path = legacy / "LRN-001-legacy.md"
        path.write_text(f"---\nid: {D}\nslug: legacy\n---\nAdvice\n")
        before = self.snapshot()
        for call in (check_workspace_content, migrate_workspace):
            with self.subTest(call=call.__name__):
                with self.assertRaises(InvalidLearningEntry) as error:
                    call(legacy.parent)
                self.assertEqual(error.exception.code, "invalid_filename")
                self.assertEqual(self.snapshot(), before)
        path.write_text(f"---\nid: LRN-001\nslug: legacy\ntitle: Legacy\ntopic: {D}\ntags: [{Z}]\n---\nAdvice\n")
        (legacy / "LRN-002-ref.md").write_text(
            "---\nid: LRN-002\nslug: ref\ntopic: ci\nrelated_to: [LRN-001]\n---\nSee LRN-001\n")
        before = self.snapshot()
        check_workspace_content(legacy.parent)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(migrate_workspace(legacy.parent)["count"], 2)
        self.assertFalse(legacy.exists())
        for key in ("LRN-001", "MEM-001"):
            note = self.store.read_entry(key)
            self.assertEqual((note.id, note.topic, note.tags), ("MEM-001", D, [ISO]))
        ref = self.store.read_entry("MEM-002")
        self.assertEqual((ref.related_to, ref.body), (["MEM-001"], "See MEM-001\n"))
        self.assertIn("`MEM-001` — Legacy", (self.store.root / "_index.md").read_text())
        after = self.snapshot()
        replay = migrate_workspace(legacy.parent)
        self.assertEqual((replay["reason"], replay["count"]), ("already_migrated", 0))
        self.assertEqual(after, self.snapshot())

    def test_yaml_date_search_order(self):
        older = "2026-01-02T01:00:00+02:00"
        newer = "2026-01-02T01:00:00"
        for n, stamp in enumerate((older, D, newer), 1):
            self.store.path_for(f"MEM-{n:03}", f"note-{n}").write_text(
                f"---\nid: MEM-{n:03}\nslug: note-{n}\ntitle: Advice\ntopic: ci\nupdated_at: {stamp}\n---\nBody\n")
        self.kb.write_entry(KBEntry("peer", "Advice", "reference", "ci", "Body"), "synthetic")
        expected = [("MEM-003", newer), ("MEM-002", D), ("MEM-001", older)]
        for limit in (1, 2, 3, 4):
            with self.subTest(store_limit=limit):
                hits = self.store.search("Advice", limit=limit)
                self.assertEqual([(h.id, h.updated_at) for h in hits], expected[:limit])
            with self.subTest(http_limit=limit):
                result = self.client.post(self.entries + "search", json=dict(query="Advice", limit=limit, include_kb=True))
                self.assertEqual(result.status_code, 200)
                rows = result.json()["hits"]
                self.assertEqual([(r["id"], r["updated_at"]) for r in rows], (expected + [("peer", None)])[:limit])
                audit = self.db.get_audit_logs("AGENT-synthetic")[-1]
                self.assertEqual(audit["payload"], dict(agent="synthetic", memory_ids=[mid for mid, _ in expected[:limit]],
                                                        hit_count=min(limit, 3), kb_hit_count=int(limit == 4)))

    def test_yaml_date_index_and_recency(self):
        self.post_note(1)
        path = self.store.path_for("MEM-002", "later")
        for topic in ("2026-01-03\ntags: [2026-01-04]", "topic"):
            with self.subTest(topic=topic):
                path.write_text(f"---\nid: MEM-002\nslug: later\ntitle: Later\ntopic: {topic}\n"
                                "updated_at: 2026-01-02T01:00:00+01:00\n---\nAdvice\n")
                if topic != "topic":
                    self.store.regenerate_index()
                    index = (self.store.root / "_index.md").read_text()
                    fragment = "## 2026-01-03 (1)\n\n- `MEM-002` — Later  [tags: 2026-01-04]  (experiential, salience 50)"
                    self.assertEqual(index.count(fragment), 1)
                    self.assertLess(index.index(fragment), index.index("## topic (1)"))
                digest = self.store.render_memory_digest("")
                self.assertEqual(digest.digest_ids, ("MEM-002", "MEM-001"))
                self.assertLess(digest.text.index("MEM-002"), digest.text.index("MEM-001"))

    def test_yaml_date_nested_rewrite(self):
        path = self.store.path_for("MEM-001", "note-1")
        verified = "2026-01-02T03:04:05.123456+01:00"
        path.write_text(f"""---
id: MEM-001
slug: note-1
title: Advice
topic: ci
tags: [{D}, {Z}, '{Z}']
authored_at: {D}
updated_at: {Z}
imported_at: {Z}
content_updated_at: 2026-01-01
last_verified: {verified}
provenance: inherited
inherited_from:
  archive_id: archive
  archive_version: 1
  archive_item_id: item
  source_id: original
  source_dates: [&a {{reference_id: ref, authored_at: {D}, observed_at: {Z}}}, *a,
                 {{reference_id: other, authored_at: null, observed_at: '{Z}'}}]
---
Body
""")
        source = dict(reference_id="ref", authored_at=D, observed_at=ISO)
        origin = dict(archive_id="archive", archive_version=1, archive_item_id="item", source_id="original",
                      source_dates=[source, source, dict(reference_id="other", authored_at=None, observed_at=Z)])
        retained = dict(authored_at=D, imported_at=ISO, inherited_from=origin, last_verified=verified, tags=[D, ISO, Z])
        url = self.entries + "MEM-001"
        entry = vars(self.store.read_entry("MEM-001"))
        json.dumps(entry)
        for row in (entry, self.client.get(url).json(), self.client.get(self.entries).json()["entries"][0],
                    self.client.post(self.entries + "search", json={"query": "Advice"}).json()["hits"][0]):
            self.assertEqual((row["inherited_from"], row["imported_at"], row["updated_at"]), (origin, ISO, ISO))
            if "body" in row:
                self.assertEqual({key: row[key] for key in retained}, retained)
                self.assertEqual(row["content_updated_at"], "2026-01-01")
        payload = dict(slug="note-1", title="New", body="Edited", topic="ci", tags=[D, ISO, Z])

        def saved():
            fm = yaml.safe_load(path.read_text().split("---")[1])
            self.assertEqual({key: fm[key] for key in retained}, retained)
            self.assertIs(type(fm["inherited_from"]["archive_version"]), int)
            return fm

        self.assertEqual(self.client.put(url, json=payload).status_code, 200)
        edit = saved()["content_updated_at"]
        self.assertNotIn(edit, ("2026-01-01", ISO))
        self.assertEqual(edit, saved()["updated_at"])
        for state in ("superseded", "valid"):
            self.assertEqual(self.client.patch(url + "/lifecycle", json=dict(lifecycle=state, reason="Review")).status_code, 200)
            self.assertEqual((saved()["lifecycle"], saved()["content_updated_at"]), (state, edit))
        self.assertEqual([r["action"] for r in self.db.get_audit_logs("AGENT-synthetic")][-3:],
                         ["memory_updated", "memory_lifecycle_changed", "memory_lifecycle_changed"])
        self.kb.write_entry(KBEntry("current", "Current", "reference", "ci", "Body"), "synthetic")
        self.assertEqual(self.client.post(url + "/promote", json={"kb_slug": "current"}).status_code, 200)
        self.assertEqual((saved()["promoted_to"], saved()["content_updated_at"]), ("current", edit))
        self.assertIn("See KB precedent: `current`", path.read_text())
        before = self.snapshot()
        locked = self.client.put(url, json=payload)
        self.assertEqual((locked.status_code, locked.json()["detail"]["error"]), (409, "promoted_locked"))
        self.assertEqual(before, self.snapshot())
        path.write_text("---\nid: MEM-001\ntags: [ci, 7]\n---\nBody\n")
        self.assertEqual(self.store.list_entries(), [])

    def test_compact_inline_note(self) -> None:
        self.post_note(1)
        note = self.post_note(2, title=self.correction, source_task="TASK-12", supersedes="MEM-001", salience=5)
        response = self.client.post(self.entries + "compact", json={"dry_run": False, "stale_days": 0})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn("MEM-002", response.json()["evicted"])
        self.assert_note(dict(note, lifecycle="evicted"))

    def test_replacement_start_identity(self) -> None:
        self.add(1, lifecycle="superseded")
        self.add(2)
        self.add(3, supersedes="MEM-002")
        start = self.store.path_for("MEM-001", "note-1")
        start.write_text(start.read_text().replace("id: MEM-001", "id: MEM-002"))
        for key in ("MEM-001", "LRN-001", "note-1"):
            with self.subTest(key=key):
                text, api = self.read(key)
                self.assertEqual(api["body"], "Advice 1 界\n\n")
                self.assertEqual(api["replacement"], "ambiguous")
                self.assertIn("replacement: ambiguous", text)

        self.store.path_for("MEM-002", "note-2").rename(self.store.path_for("LRN-002", "note-2"))
        for key in ("MEM-002", "LRN-002", "note-2"):
            with self.subTest(key=key):
                _, api = self.read(key)
                self.assertEqual(api["body"], "Advice 2 界\n\n")
                self.assertEqual(api["replacement"], "MEM-003")
        self.store.path_for("MEM-002", "copy").write_text("---\nid: MEM-002\n---\n\nCopy\n")
        self.assertEqual(self.read("note-2")[1]["replacement"], "ambiguous")

    def test_overflow_in_replacement_scan(self) -> None:
        self.add(1)
        self.add(2, supersedes="MEM-001", salience=42)
        path = self.store.path_for("MEM-002", "note-2")
        path.write_text(path.read_text().replace("salience: 42", "salience: .inf"))
        text, api = self.read("MEM-001")
        self.assertEqual(api["replacement"], "ambiguous")
        self.assertEqual(api["body"], "Advice 1 界\n\n")
        self.assertTrue(text.endswith(api["body"] + "\n"))
        self.assertIn("replacement: ambiguous", text)
        rows = [r["payload"] for r in self.db.get_audit_logs("AGENT-synthetic") if r["action"] == "memory_read"]
        self.assertEqual(rows, [{"id": "MEM-001", "slug": "note-1"}])

    def test_unusable_verification(self) -> None:
        self.add(1, last_verified=20261201)
        raw, api = self.read("note-1", "--json")
        self.assertEqual(api["last_verified"], 20261201)
        self.assertEqual(json.loads(raw)["last_verified"], 20261201)
        text, _ = self.read("note-1")
        self.assertIn("last verified: unknown\n", text)
        self.assertTrue(text.endswith("Advice 1 界\n\n\n"))

    def test_no_invented_replacement(self) -> None:
        self.add(1, lifecycle="superseded")
        for result in ("none found", "ambiguous"):
            if result == "ambiguous":
                self.add(2, supersedes="MEM-001")
                self.add(3, supersedes="LRN-001")
            for key in ("MEM-001", "LRN-001", "note-1"):
                with self.subTest(result=result, key=key):
                    text, api = self.read(key)
                    self.assertEqual(api.get("replacement"), result)
                    self.assertIn(f"replacement: {result}", text.split("Advice")[0])
                    self.assertNotIn("MEM-002", text)
                    self.assertNotIn("MEM-003", text)

    def test_edit_clock_and_verification(self) -> None:
        now = datetime.now(timezone.utc)
        with patch("runtime.infrastructure.learnings_store.command_time", return_value=now - timedelta(days=30)):
            self.add(1, last_verified=(now - timedelta(days=20)).isoformat())
        text, api = self.read("MEM-001")
        self.assertIn("edited 30 days ago", text)
        self.assertFalse(api["verification_historical"])
        with patch("runtime.infrastructure.learnings_store.datetime", wraps=datetime) as clock:
            clock.now.return_value = now - timedelta(days=10)
            self.store.update_entry("MEM-001", MemoryItem("MEM-001", "note-1", "Title", "topic", "Edit"), "synthetic")
        self.add(2, supersedes="MEM-001")
        for state in ("superseded", "evicted", "valid"):
            if state != "superseded":
                self.store.set_lifecycle("MEM-001", state, agent="synthetic", reason="fixture")
            text, api = self.read("LRN-001")
            self.assertEqual(api["status"], state)
            self.assertEqual(api["age_days"], 0)
            self.assertEqual(api["last_verified_age_days"], 20)
            self.assertTrue(api["verification_historical"])
            self.assertIn("edited 10 days ago", text)
            self.assertIn("historical, does not cover current text", text)
        path = self.store.path_for("MEM-001", "note-1")
        path.write_text("".join(line for line in path.read_text().splitlines(True)
                                if not line.startswith("content_updated_at:")))
        self.store.set_lifecycle("MEM-001", "evicted", agent="synthetic", reason="fixture")
        text, api = self.read("note-1")
        self.assertIsNone(api["content_updated_at"])
        self.assertIn("last change (edit or status change): 0 days ago", text)
        self.assertNotIn("edited ", text)


class MemoryPayloadTests(unittest.TestCase):
    def invoke(
        self, group: str, verb: str, raw: str, suffix: str = ".yaml",
        extra_args: tuple[str, ...] = (),
    ) -> tuple:
        parser = argparse.ArgumentParser(prog="happyranch")
        learning.register(parser.add_subparsers(dest="command"))
        client = Mock()
        response = Mock(status_code=200)
        response.json.return_value = {"id": "MEM-001", "path": "memory/synthetic.md"}
        client.post.return_value = client.request.return_value = response
        stdout, stderr = io.StringIO(), io.StringIO()
        code = 0
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / ("payload" + suffix)
            path.write_text(raw, encoding="utf-8")
            argv = [group, verb, "--org", "synthetic", "--agent", "synthetic"]
            if verb == "update":
                argv.append("MEM-001")
            argv.extend(["--from-file", str(path)])
            argv.extend(extra_args)
            args = parser.parse_args(argv)
            with (
                patch.object(learning, "_learning_client", return_value=client),
                patch.object(learning._shared, "_fetch_available_orgs", return_value=["synthetic"]),
                redirect_stdout(stdout), redirect_stderr(stderr),
            ):
                try:
                    args.func(args)
                except SystemExit as exc:
                    code = exc.code
        return code, stdout.getvalue(), stderr.getvalue(), client

    def test_reject_unquoted_string_comments(self) -> None:
        cases = [
            ("body", "body: 2026-01-02\n  03:04:05Z\n"),
            ("tags", f"tags:\n  - &t\n    {Z}\n"),
            ("metadata.note", "metadata:\n  note: ci # note\n"),
            ("metadata.note", f"metadata:\n  note: {Z}\n"),
            ("tags", f"title: {D}\ntags: [{Z}, '{Z}']\n"),
            ("tags", "tags:\n  - ci # comment\n"),
            ("body", f"slug: note\ntitle: Test\ntopic: ci\nbody: {D} #123 follow-up\n"),
            ("title", f"title: {Z} #123 follow-up\n"),
            ("body", "body:\n  Keep #123\n"),
            ("body", "\ufeffbody: Keep #123\n"),
            ("title", "title: Fix PR #123 regression\n"),
            ("topic", "topic: ci  # note\n"),
            ("body", "body: Keep #123 intact\n"),
            ("title", '"title": Fix PR #123 regression\n'),
            ("title", "  title: Fix PR #123 regression\n"),
            ("title", "title: &label Fix PR #123 regression\n"),
            ("title", "title: !!str Fix PR #123 regression\n"),
        ]
        for group in ("memory", "learning"):
            for verb in ("add", "update"):
                for field, raw in cases:
                    with self.subTest(group=group, verb=verb, raw=raw):
                        code, stdout, stderr, client = self.invoke(group, verb, raw)
                        self.assertEqual(code, 1)
                        self.assertIn(f"field '{field}'", stderr)
                        self.assertIn("quote", stderr.lower())
                        self.assertEqual(stdout, "")
                        self.assertNotIn("Traceback", stderr)
                        client.post.assert_not_called()
                        client.request.assert_not_called()

    def test_yaml_values_reach_write_intact(self) -> None:
        cases = [
            ('title: "Fix PR #123 regression"\n', {"title": "Fix PR #123 regression"}),
            ("title: 'Fix PR #123 regression' # note\n", {"title": "Fix PR #123 regression"}),
            ("topic: ci#note\n", {"topic": "ci#note"}),
            ("title: Ordinary title   \n", {"title": "Ordinary title"}),
            ("title: Keep\u00a0\n", {"title": "Keep\u00a0"}),
            ("title: Keep\u3000\n", {"title": "Keep\u3000"}),
            ("body: |\n  title: Fix PR #123 regression\n", {"body": "title: Fix PR #123 regression\n"}),
            ("body: >\n  Fix PR #123\n  regression\n", {"body": "Fix PR #123 regression\n"}),
            ("title: Fix PR\n  regression\n", {"title": "Fix PR regression"}),
            ("topic: &label ci\nslug: *label\n", {"topic": "ci", "slug": "ci"}),
            ("title: !!str Ordinary title\n", {"title": "Ordinary title"}),
            ('metadata:\n  note: "ci # note"\n', {"metadata": {"note": "ci # note"}}),
            ("topic: &label ci\nslug: *label # note\n", {"topic": "ci", "slug": "ci"}),
            (f"body: |\n  {Z} #123\n", {"body": f"{Z} #123\n"}),
            (f"title: {D}\ntags: [{D}, '{Z}']\n", {"title": D, "tags": [D, Z]}),
            (f"title: {ISO}\nsalience: 20\n", {"title": ISO, "salience": 20}),
            ("tags: [ci, cli] # note\n", {"tags": ["ci", "cli"]}),
        ]
        for group in ("memory", "learning"):
            for verb in ("add", "update"):
                for raw, expected in cases:
                    with self.subTest(group=group, verb=verb, raw=raw):
                        code, stdout, _, client = self.invoke(group, verb, raw)
                        self.assertEqual(code, 0)
                        self.assertIn("ok:", stdout)
                        write = client.post if verb == "add" else client.request
                        write.assert_called_once()
                        self.assertEqual(write.call_args.kwargs["json"], expected)

    def test_json_payloads_reach_write_intact(self) -> None:
        expected = {"slug": "synthetic", "title": "Fix PR #123 regression", "topic": "ci", "body": "Notes #123"}
        cases = [(json.dumps(expected, indent=2), ".json"),
                 (json.dumps(expected, indent=2), ".JSON"),
                 (" \n" + json.dumps(expected, indent=2), ".yaml")]
        for group in ("memory", "learning"):
            for verb in ("add", "update"):
                for raw, suffix in cases:
                    with self.subTest(group=group, verb=verb, suffix=suffix):
                        code, stdout, _, client = self.invoke(group, verb, raw, suffix)
                        self.assertEqual(code, 0)
                        self.assertIn("ok:", stdout)
                        write = client.post if verb == "add" else client.request
                        write.assert_called_once()
                        self.assertEqual(write.call_args.kwargs["json"], expected)

    def test_salience_and_supersedes_forwarding(self) -> None:
        payload = {"salience": 20, "supersedes": "MEM-007"}
        for group in ("memory", "learning"):
            for verb in ("add", "update"):
                for flags, expected in (
                    ((), payload),
                    (("--salience", "-5", "--supersedes", "MEM-008"),
                     {"salience": -5, "supersedes": "MEM-008"}),
                ):
                    with self.subTest(group=group, verb=verb, flags=flags):
                        code, _, _, client = self.invoke(
                            group, verb, json.dumps(payload), extra_args=flags)
                        self.assertEqual(code, 0)
                        write = client.post if verb == "add" else client.request
                        self.assertEqual(write.call_args.kwargs["json"], expected)


def historical_kb(root):
    root.mkdir(exist_ok=True)
    path = root / "dated.md"
    path.write_text(f"---\nslug: dated\ntitle: {D}\ntype: reference\ntopic: {Z}\ntags: [{D}, {Z}, '{Z}']\n"
                    f"authored_by: original\nauthored_at: {D}\nupdated_at: {Z}\nsource_task: {D}\n---\nNeutral\n")
    return path


class KBPayloadTests(PayloadFixture):
    endpoint = "/api/v1/orgs/synthetic/kb"

    def test_yaml_date_dashboard_refresh(self):
        from runtime.infrastructure.audit_logger import AuditLogger
        from runtime.orchestrator.dashboard_projection import DashboardProjectionManager

        manager = DashboardProjectionManager("synthetic", self.root)
        teams = SimpleNamespace(teams=lambda: [])
        day = (datetime.now(timezone.utc) - timedelta(days=1)).date().isoformat()

        def seed(slug, suffix):
            self.kb.path_for(slug).write_text(
                f"---\nslug: {slug}\ntitle: Advice\ntopic: ci\ntype: reference\nauthored_at: {day}{suffix}\n---\nBody\n")

        seed("aware", "T03:04:05Z")
        self.assertTrue(asyncio.run(manager.warm(self.db, self.kb, teams)))
        self.assertEqual([r["meta"] for r in manager.get_projection().payload["updates_this_week"]], ["aware"])
        seed("date", "")
        seed("naive", "T04:00:00")
        seed("offset", "T01:00:00+02:00")
        AuditLogger(self.db).log_learning_promoted(agent="synthetic", id="MEM-001", kb_slug="promoted")
        self.assertTrue(asyncio.run(manager.warm(self.db, self.kb, teams)))
        for projection in (manager.get_projection(), manager.load_from_disk()):
            rows = projection.payload["updates_this_week"]
            self.assertEqual([r["meta"] for r in rows], ["promoted", "naive", "aware", "date", "offset"])
            self.assertTrue(all(datetime.fromisoformat(r["timestamp"]).tzinfo for r in rows))
        self.assertEqual(self.kb.read_entry("date").authored_at, day)
        self.assertEqual(self.kb.read_entry("offset").authored_at, day + "T01:00:00+02:00")

    def test_unusable_kb_display_fields(self):
        path = self.kb.path_for("legacy")
        for field in ("topic: off", "title: off", "slug: 7", "updated_at: 2026-02-30"):
            with self.subTest(field=field):
                header = dict(slug="legacy", title="Legacy", type="reference", topic="ci", updated_at=Z)
                key, value = field.split(": ")
                header[key] = value
                path.write_text("---\n" + "".join(f"{k}: {v}\n" for k, v in header.items())
                                + "---\nBody\n")
                before = path.read_bytes()
                self.assertEqual(self.kb.list_entries(), [])
                self.assertEqual(self.kb.find_near_duplicates("Legacy", []), [])
                self.assertEqual(self.kb.search("Body"), [])
                self.assertEqual(path.read_bytes(), before)

    def test_yaml_date_kb_fence(self):
        path = self.kb.path_for("dated")
        header = "---\nslug: dated\ntitle: Test --- note\ntype: reference\ntopic: ci\n"
        path.write_text(header + f"updated_at: {Z}\n---\nBody\n")
        original = path.read_bytes()
        listing = self.client.get(self.endpoint).json()["entries"]
        self.assertEqual([row["slug"] for row in listing], ["dated"])
        detail = self.client.get(self.endpoint + "/dated").json()
        self.assertEqual((detail["updated_at"], detail["title"], detail["body"]), (ISO, "Test --- note", "Body\n"))
        hits = self.client.get(self.endpoint + "/search", params={"q": "Test"}).json()["hits"]
        self.assertEqual([row["slug"] for row in hits], ["dated"])
        self.assertEqual(self.client.post(self.endpoint + "/reindex").status_code, 200)
        self.assertIn("- `dated` — Test --- note", (path.parent / "_index.md").read_text())
        self.assertEqual(path.read_bytes(), original)
        self.run_payload("kb", "update", original.decode(), "updated_at")

    def test_yaml_date_store(self):
        from scripts.test_agent_retirement import files
        path = historical_kb(self.kb.root)
        endpoint = self.endpoint

        def peer(slug, stamp="", tags="[]"):
            (path.parent / f"{slug}.md").write_text(
                f"---\nslug: {slug}\ntitle: Other\ntype: reference\ntopic: ci\ntags: {tags}\n{stamp}---\nNeutral\n")

        peer("peer")
        before = files(path.parent)
        expected = dict(title=D, topic=ISO, tags=[D, ISO, Z], authored_at=D, updated_at=ISO, source_task=D)
        for row in (vars(self.kb.read_entry("dated")), self.client.get(endpoint + "/dated").json()):
            self.assertEqual({key: row[key] for key in expected}, expected)
        self.assertEqual(self.db.kb_view_stats(), [])
        self.assertEqual(self.client.get(endpoint + "/dated", headers={"X-HappyRanch-Surface": "cli"}).status_code, 200)
        self.assertEqual(self.db.kb_view_stats()[0]["view_count"], 1)
        self.assertEqual([e.slug for e in self.kb.list_entries(topic=ISO)], ["dated"])
        listing = self.client.get(endpoint, params={"topic": ISO}).json()["entries"]
        self.assertEqual([e["slug"] for e in listing], ["dated"])
        self.assertEqual([(x.slug, x.score) for x in self.kb.search(D)], [("dated", 10)])
        self.assertEqual(self.client.get(endpoint + "/search", params={"q": D}).json()["hits"][0]["score"], 10)
        self.assertEqual([(x.slug, x.similarity) for x in self.kb.find_near_duplicates(D, [])], [("dated", 1.0)])
        self.kb.check_proposed()
        self.assertEqual(self.client.post(endpoint + "/reindex").status_code, 200)
        after = files(path.parent)
        index = after.pop("_index.md").decode()
        self.assertEqual(before, after)
        self.assertIn(f"## {ISO}\n\n- `dated` — {D}", index)
        self.assertIn("## ci\n\n- `peer` — Other", index)
        peer("naive", "authored_at: 2026-01-02T01:00:00\n")
        peer("offset", "authored_at: 2026-01-02T01:30:00+02:00\n")
        peer("invalid", "authored_at: invalid\n", "[ci, 7]")
        self.assertEqual(self.kb.read_entry("invalid").tags, [])
        for seconds, names in ((0, ["naive", "dated"]), (1, ["naive"])):
            cutoff = datetime(2026, 1, 2, second=seconds, tzinfo=timezone.utc)
            self.assertEqual(self.kb.count_entries_created_since(cutoff), len(names))
            created = self.kb.list_entries_created_since(cutoff)
            self.assertEqual([item["slug"] for item in created], names)
            self.assertEqual([item["created_at"] for item in created], ["2026-01-02T01:00:00", D][:len(names)])
        result = self.client.post(self.entries + "search", json={"query": D, "include_kb": True}).json()
        self.assertNotIn("kb_search_unavailable", result.get("warnings", []))
        self.assertEqual([(hit["id"], hit["source"]) for hit in result["hits"]], [("dated", "kb")])
        audit, = self.db.get_audit_logs("AGENT-synthetic")
        self.assertEqual((audit["action"], audit["payload"]), ("memory_search", dict(
            agent="synthetic", memory_ids=[], hit_count=0, kb_hit_count=1)))
        peer("scalar", tags=D)
        self.assertEqual(self.kb.read_entry("scalar").tags, [D])
        payload = dict(agent="synthetic", slug="dated", title=Z, type="reference", topic=ISO, body="Edit")
        self.assertEqual(self.client.post(endpoint + "/dated", json=payload).status_code, 200)
        updated = self.kb.read_entry("dated")
        self.assertEqual((updated.authored_by, updated.authored_at, updated.updated_by, updated.title),
                         ("original", D, "synthetic", Z))
        self.assertIsInstance(updated.updated_at, str)
        self.assertNotEqual(updated.updated_at, ISO)
        self.assertEqual(self.client.post(endpoint, json=dict(payload, slug="sibling", title="New")).status_code, 200)
        index = (path.parent / "_index.md").read_text()
        self.assertIn(f"- `dated` — {Z}", index)
        self.assertIn("- `sibling` — New", index)
        self.kb.delete_entry("sibling")
        self.kb.regenerate_index()
        self.assertNotIn("`sibling`", (path.parent / "_index.md").read_text())
        self.assertEqual(updated, self.kb.read_entry("dated"))
        with PayloadFixture() as case:
            case.kb.path_for(D).write_text(f"---\nslug: {D}\ntitle: Plain\ntype: {D}\ntopic: ci\n---\nBody")
            self.assertEqual(case.client.get(endpoint + "/" + D).json()["slug"], D)
            self.assertEqual([e.slug for e in case.kb.list_entries(type=D)], [D])
            self.assertEqual([e.slug for e in case.kb.search("Plain")], [D])
            with self.assertRaises(InvalidSlug):
                case.kb.write_entry(KBEntry(ISO, "Title", "type", "ci", "Body"), "synthetic")

    def test_yaml_date_cli(self):
        for verb in ("add", "update"):
            cases = [(prefix + value + " #123 follow-up", "title", None, [])
                     for prefix in ("\ufeff---\ntitle: ", "---\ntitle:\n  ") for value in (D, Z)]
            cases.extend([
                (f"---\ntitle: &t\n  {Z} #123 follow-up", "title", None, []),
                (f"---\ntitle: &t\n  {Z}", "title", None, []),
                ("---\ntitle: 2026-01-02\n  03:04:05Z", "title", None, []),
                (f"---\ntitle: {D} --- #123 follow-up", "title", None, []),
                (f"---\ntitle: Test --- {Z} #123 follow-up", "title", None, []),
                (f'---\ntitle: "{D} --- #123 follow-up"', None, f"{D} --- #123 follow-up", []),
                ("---\ntitle: Plain\ntopic: ci # note", "topic", None, []),
                (f"---\ntitle: {Z}", "title", None, []),
                (f"---\ntitle: Plain\ntags: [{D}, {Z}, '{Z}']", "tags", None, []),
                (f"---\ntitle: {D}", None, D, []),
                ("---\ntitle: 'Plain'\ntags: ci", None, "Plain", ["ci"]),
                ("---\ntitle: Plain\ntags: [ci, 7]", "tags", None, []),
            ])
            for title in (f'"{Z} #123 follow-up"', f"|-\n  {Z} #123 follow-up"):
                cases.append((f"\ufeff---\ntitle: {title}\ntags: [{D}, '{Z}']", None,
                              f"{Z} #123 follow-up", [D, Z]))
            for header, rejected, expected, tags in cases:
                with self.subTest(verb=verb, header=header), PayloadFixture() as case:
                    if verb == "update":
                        case.kb.write_entry(KBEntry("dated", "Old", "reference", "ci", "Original"), "synthetic")
                        case.kb.regenerate_index()
                    body = D + " #123 follow-up\n"
                    text = header + "\nslug: dated\ntype: reference\n"
                    if "topic:" not in header:
                        text += "topic: ci\n"
                    if " --- " in header:
                        text = "---\nslug: dated\ntype: reference\ntopic: ci\n" + header.split("\n", 1)[1] + "\n"
                    request = case.run_payload("kb", verb, text + "---\n" + body, rejected)
                    if rejected is None:
                        self.assertEqual(request.url.path, self.endpoint + ("/dated" if verb == "update" else ""))
                        wire = json.loads(request.content)
                        self.assertEqual((wire["title"], wire["tags"], wire["body"]), (expected, tags, body))
                        entry = case.kb.read_entry("dated")
                        self.assertEqual((entry.title, entry.tags, entry.body), (expected, tags, body))
                        self.assertIn(f"- `dated` — {expected}", (case.kb.root / "_index.md").read_text())
                        self.assertEqual(case.db.get_audit_logs("AGENT-synthetic"), [])
        self.run_payload("kb", "update", "---\nslug: other\ntitle: Title\ntype: reference\ntopic: ci\n---\nBody",
                         "slug")


class DreamReviewTests(unittest.IsolatedAsyncioTestCase):
    """Offline THR-438 replays with the production app and fresh per-test storage."""
    api = "/api/v1/orgs/alpha"
    end = datetime(2026, 12, 16, 12, tzinfo=timezone.utc)
    private = "privatecorrection"

    @asynccontextmanager
    async def fresh(self):
        async with AsyncExitStack() as stack:
            case = DreamReviewTests()
            case.enterContext = stack.enter_context
            case.enterAsyncContext = stack.enter_async_context
            await case.asyncSetUp()
            yield case

    async def asyncSetUp(self):
        from scripts.test_agent_retirement import fixture
        from scripts.test_org_secrets import MemoryKeyring, OSKeyring
        backend = MemoryKeyring()
        self.enterContext(patch.object(OSKeyring, "read", lambda key: backend.read(key)))
        self.enterContext(patch.object(OSKeyring, "create", lambda key: backend.create(key)))
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.org, self.client = await self.enterAsyncContext(fixture(self.tmp / "org"))
        self.db = self.org.db
        (self.org.root / "org/config.yaml").write_text("memory_compaction:\n  enabled: false\n")
        self.ws = self.org.root / "workspaces/worker"
        (self.ws / "AGENTS.md").write_text("Synthetic role.\n")
        (self.ws / "CLAUDE.md").symlink_to("AGENTS.md")
        self.store = MemoryStore(self.ws / "memory")
        for n, agent in enumerate(("worker", "other"), 1):
            self.task(n, self.end - timedelta(minutes=1), agent)
            self.db.insert_task(TaskRecord(id=f"TASK-{n + 110}", assigned_agent=agent,
                status=TaskStatus.IN_PROGRESS, brief="Review", current_session_id=agent + "-session"))
            self.org.sessions.set_active(f"TASK-{n + 110}", agent, agent + "-session", org_slug="alpha")
        self.task(3, self.end, status=TaskStatus.IN_PROGRESS)
        self.dream()
        self.note(1)
        self.note(2)
        self.store.regenerate_index()

    def task(self, n, when, owner="worker", status=TaskStatus.COMPLETED, brief="routing", note="Fact B"):
        self.db.insert_task(TaskRecord(id=f"TASK-{n}", assigned_agent=owner, status=status,
                                      brief=brief, note=note, completed_at=when))

    def dream(self, did="DRM-001", owner="worker", **kwargs):
        self.db.insert_dream(DreamRecord(id=did, agent_name=owner, local_date=(self.end - timedelta(days=int(did[-3:]) - 1)).date().isoformat(),
            scheduled_for=self.end, window_end=self.end, status=kwargs.pop("status", DreamStatus.RUNNING),
            **kwargs))

    def note(self, n, body="Fact A", topic="routing", when=None, **kwargs):
        stamp = (when or self.end - timedelta(hours=n)).isoformat()
        item = MemoryItem(f"MEM-{n:03}", f"note-{n}", f"Title {n}", topic, body,
                          updated_at=stamp, tags=["preserved"], **kwargs)
        path = self.store.path_for(item.id, item.slug)
        path.write_text(self.store._serialize(item))
        return path

    def revision(self, n):
        return hashlib.sha256(self.store.path_for(f"MEM-{n:03}", f"note-{n}").read_bytes()).hexdigest()

    @staticmethod
    def malformed_history(original):
        for scalar in ("!!int ''", "!!bool maybe", "!!int"):
            yield scalar, original.replace(b"---\n", f"---\nsalience: {scalar}\n".encode(), 1)
        yield "tag", original.replace(b"- preserved", br'- "\uD800"')
        yield "title", re.sub(rb"(?m)^title: .*", lambda _: br'title: "\uD800"', original)
        # Bodies are literal Markdown, so use the invalid UTF-8 bytes of the surrogate.
        yield "body", original + b"\xed\xa0\x80"
        yield "nested", original.replace(b"---\n", b'---\ninherited_from: {source_id: x, archive_id: a, '
            b'archive_version: 1, archive_item_id: i, source_dates: [{reference_id: "\\uD800"}]}\n', 1)

    def proposal(self, n=1, kind="correct"):
        p = dict(kind=kind, target_id=f"MEM-{n:03}", revision=self.revision(n), evidence=["TASK-1"])
        if kind == "correct":
            p["body"] = self.private + " Fact B"
        if kind == "supersede":
            p.update(replacement_id="MEM-002", replacement_revision=self.revision(2))
        return p

    def snapshot(self):
        from scripts.test_agent_retirement import files, rows
        return ([files(self.org.root / d) for d in ("workspaces", "threads", "dreams", "kb")],
                [rows(self.org, t) for t in ("threads", "thread_messages", "dreams",
                                             "dream_kb_candidates", "audit_log")])

    @staticmethod
    def mixed():
        return dict(summary="Quiet", learnings=[dict(slug="extra", title="Fresh", topic="new", body="Extra")],
            founder_thread=dict(needed=True, subject="Review", body_markdown="Check"),
            kb_candidates=[dict(slug="candidate", title="Shared", topic="new",
                                rationale="Useful", body_markdown="Candidate")])

    async def complete(self, proposals, did="DRM-001", mixed=False, status=200):
        payload = self.mixed() if mixed else dict(summary="Quiet")
        if proposals is not None:
            payload["memory_proposals"] = proposals
        r = await self.client.post(f"{self.api}/dreams/{did}/complete", json=payload)
        self.assertEqual(r.status_code, status, r.text)
        return r

    async def review(self, action="list", pid="DRM-001.1", agent="worker", sid="worker-session", status=200):
        url = f"{self.api}/agents/{agent}/memory/proposals"
        if action != "list":
            url += "/" + pid
        write = action in ("apply", "dismiss")
        r = await self.client.request("POST" if write else "GET", url + ("/" + action if write else ""),
                                      params={"session_id": sid} if sid else {})
        self.assertEqual(r.status_code, status, r.text)
        return r.json()

    async def cli(self, *argv, status=200):
        from cli.commands import dreams, kb, tasks
        parser = argparse.ArgumentParser()
        groups = parser.add_subparsers()
        kb.register(groups)
        tasks.register(groups)
        dreams.register(groups)
        learning.register(groups)
        loop = asyncio.get_running_loop()
        responses = []
        def request(method, path, **kwargs):
            r = asyncio.run_coroutine_threadsafe(self.client.request(method, path, **kwargs), loop).result(8)
            responses.append(r)
            return r
        transport = SimpleNamespace(get=partial(request, "GET"), post=partial(request, "POST"))
        args = parser.parse_args([*argv, "--org", "alpha"])
        with patch.object(learning.OpcClient, "from_env", return_value=transport), \
                patch.object(learning, "_learning_client", return_value=transport), \
                redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()) as err:
            if status == 200:
                await asyncio.to_thread(args.func, args)
            else:
                with self.assertRaises(SystemExit) as raised:
                    await asyncio.to_thread(args.func, args)
                self.assertEqual(raised.exception.code, 1)
                self.assertNotIn(self.private, out.getvalue() + err.getvalue())
        self.responses = responses
        if argv[0] in ("audit", "dreams") and "complete" not in argv:
            self.assertTrue(responses and all(r.status_code == status for r in responses))
        else:
            self.assertEqual([r.status_code for r in responses], [status])
        return out.getvalue()

    def audits(self):
        return [(r["action"], r["payload"]) for r in self.db.get_audit_logs("AGENT-worker")
                if r["action"] in ("memory_updated", "memory_lifecycle_changed")]

    async def prompt(self, did: str = "DRM-100", start: datetime | None = None,
                     overflow: bool = False, failure: str | None = None,
                     completion: dict | None = None) -> str | None:
        from runtime.daemon import dream_runner
        self.dream(did, status=DreamStatus.PENDING, window_start=start)
        prompts = []
        loop = asyncio.get_running_loop()
        def capture(**kw):
            prompts.append(kw["prompt"])
            if completion is not None:
                request = self.client.post(f"{self.api}/dreams/{did}/complete", json=completion)
                response = asyncio.run_coroutine_threadsafe(request, loop).result(8)
                self.assertEqual(response.status_code, 200, response.text)
            return SimpleNamespace(success=True)
        with patch("runtime.infrastructure.db.audit.datetime", wraps=datetime) as audit_clock, \
                patch.object(dream_runner, "resolve_managed_skills_index",
                          return_value="SKILLS" + ("界" * 22000 if overflow else "")):
            audit_clock.now.return_value = self.end + timedelta(days=2)
            await dream_runner.run_dream(org_state=self.org, dream_id=did, settings=self.org.settings,
                executor_factory=lambda *_: SimpleNamespace(run=capture))
        if overflow or failure:
            reason = "dream_prompt_too_large" if overflow else failure
            self.assertEqual(prompts, [])
            dream = self.db.get_dream(did)
            self.assertEqual((dream.status, dream.error), (DreamStatus.FAILED, reason))
            self.assertIsNotNone(dream.ended_at)
            self.assertEqual([r["payload"] for r in self.db.get_audit_logs(did)
                              if r["action"] == "dream_failed"], [{"reason": reason}])
            return
        self.assertEqual(len(prompts), 1, self.db.get_dream(did).error)
        self.assertLessEqual(len(prompts[0].encode()), 65536)
        self.assertIn("SKILLS", prompts[0])
        return prompts[0]

    async def test_private_proposal_notice_in_ordinary_task_prompt(self) -> None:
        from runtime.orchestrator.workspace_adapters import _memory_bootstrap_section

        orch = self.org.orchestrator
        other = self.ws.parent / "other"
        (other / "AGENTS.md").write_text("Synthetic role.\n")
        (other / "CLAUDE.md").symlink_to("AGENTS.md")

        class Captured(Exception):
            pass

        def render(agent: str = "worker") -> str:
            tid = "TASK-111" if agent == "worker" else "TASK-112"
            with patch.object(orch, "_current_time_line", return_value="2026-12-16T12:00Z"), \
                    patch.object(orch, "_launch_agent_with_scratch", side_effect=Captured) as launch, \
                    self.assertRaises(Captured):
                orch._run_agent_impl(tid, agent, "", runtime_session_id=agent + "-session")
            return launch.call_args.kwargs["full_prompt"]

        baseline = render()
        self.assertNotIn("memory proposals list", baseline)
        other_baseline = render("other")
        await self.complete([self.proposal(), self.proposal(2, "retire")])
        batch = self.ws / ".memory-proposals/DRM-001.json"
        original = batch.read_bytes()
        # Neither a foreign batch in another workspace nor an unfinished dream counts.
        (other / ".memory-proposals").mkdir()
        (other / ".memory-proposals" / batch.name).write_bytes(original)
        self.dream("DRM-002")
        batch.with_name("DRM-002.json").write_bytes(original.replace(b"DRM-001", b"DRM-002"))
        notice = "2 memory suggestions pending - memory proposals list"
        prompt = render()
        self.assertEqual(prompt.splitlines().count(notice), 1)
        self.assertEqual(prompt.replace(notice + "\n", ""), baseline)
        self.assertEqual(len(prompt.encode()) - len(baseline.encode()), len(notice) + 1)
        bootstrap = "\n".join(_memory_bootstrap_section(self.ws)) + "\n"
        self.assertLessEqual(len(bootstrap.encode()), 4096)
        self.assertNotIn(notice, (self.ws / "AGENTS.md").read_text())
        self.assertEqual(render("other"), other_baseline)
        self.assertEqual(len((await self.review())["proposals"]), 2)

        # A second valid pending row must not produce a partial notice.
        for bad_id in (None, "DRM-999.1", "DRM-001.2"):
            with self.subTest(bad_id=bad_id):
                rows = json.loads(original)
                if bad_id is None:
                    del rows[0]["id"]
                else:
                    rows[0]["id"] = bad_id
                malformed = json.dumps(rows).encode()
                batch.write_bytes(malformed)
                self.assertEqual(render(), baseline)
                self.assertEqual(batch.read_bytes(), malformed)

        correction, retirement = json.loads(original)
        supersession = dict(self.proposal(kind="supersede"), id=correction["id"],
                            owner=correction["owner"], dream_id=correction["dream_id"], status="pending")
        missing_body = correction.copy()
        del missing_body["body"]
        for case, rows, expected in (
            ("unpaired surrogate", [dict(correction, body="\ud800")], baseline),
            ("unknown status beside pending", [dict(correction, status="unknown"), retirement], baseline),
            ("missing correction body", [missing_body], baseline),
            ("null body", [dict(correction, body=None)], baseline),
            ("blank body", [dict(correction, body=" ")], baseline),
            ("empty evidence", [dict(correction, evidence=[])], baseline),
            ("damaged beside retirement", [dict(correction, body=None), retirement], baseline),
            ("oversize UTF-8 body", [dict(correction, body="🌱" * 8193)], baseline),
            ("bad evidence ID", [dict(correction, evidence=["TASK-1", "TASK-x"])], baseline),
            ("bad target", [dict(correction, target_id="MEM-x")], baseline),
            ("bad revision", [dict(correction, revision="A" * 64)], baseline),
            ("bad replacement", [dict(supersession, replacement_id=None)], baseline),
            ("bad replacement revision", [dict(supersession, replacement_revision="")], baseline),
            ("valid supersession", [supersession, retirement], prompt),
            ("valid Unicode", [dict(correction, body="修正 🌱"), retirement], prompt),
            ("already decided", [dict(correction, status="applied")], baseline),
        ):
            with self.subTest(case=case):
                stored = json.dumps(rows, ensure_ascii=True).encode()
                batch.write_bytes(stored)
                actual = render()
                self.assertEqual(batch.read_bytes(), stored)
                self.assertEqual(actual, expected)
        batch.write_bytes(original)

        await self.review("dismiss")
        self.assertIn("1 memory suggestion pending - memory proposals list\n", render())
        remaining = batch.read_bytes()
        batch.write_bytes(b"invalid JSON")
        self.assertEqual(render(), baseline)
        batch.write_bytes(remaining)
        await self.review("dismiss", "DRM-001.2")
        self.assertEqual(render(), baseline)

        # One damaged batch suppresses the notice even beside another published dream.
        decided = batch.read_bytes()
        await self.complete([self.proposal(2, "retire")], did="DRM-002")
        second = batch.with_name("DRM-002.json")
        valid = second.read_bytes()
        for case, data, expected in (
            ("valid correction beside retirement", [correction], prompt),
            ("object batch", {}, baseline),
            ("string batch", "", baseline),
            ("retirement with body", [dict(correction, kind="retire")], baseline),
        ):
            with self.subTest(case=case):
                stored = json.dumps(data).encode()
                batch.write_bytes(stored)
                actual = render()
                self.assertEqual(batch.read_bytes(), stored)
                self.assertEqual(second.read_bytes(), valid)
                self.assertEqual(actual, expected)
        batch.write_bytes(decided)
        await self.review("dismiss", "DRM-002.1")

        # The five-slot limit applies to each dream, not the owner's total.
        self.dream("DRM-003")
        await self.complete([self.proposal()] * 5, did="DRM-003")
        third = batch.with_name("DRM-003.json")
        five = third.read_bytes()
        self.assertIn("5 memory suggestions pending - memory proposals list\n", render())
        self.assertEqual(third.read_bytes(), five)
        self.dream("DRM-004")
        await self.complete([self.proposal()], did="DRM-004")
        self.assertIn("6 memory suggestions pending - memory proposals list\n", render())

        rows = json.loads(five)
        rows.append(dict(rows[-1], id="DRM-003.6"))
        malformed = json.dumps(rows).encode()
        third.write_bytes(malformed)
        self.assertEqual(render(), baseline)
        self.assertEqual(third.read_bytes(), malformed)

    async def test_private_proposal_notice_for_returning_workflow_owner(self) -> None:
        from runtime.infrastructure.workflow_task_ownership import adopt_sequential_wait_set_uncommitted
        from runtime.orchestrator import run_step, task_pause
        from runtime.workflows.recovery import classify_task

        self.ws = self.ws.parent / "keeper"
        (self.ws / "AGENTS.md").write_text("Synthetic role.\n")
        (self.ws / "CLAUDE.md").symlink_to("AGENTS.md")
        self.store = MemoryStore(self.ws / "memory")
        self.note(1)
        self.task(4, self.end - timedelta(minutes=1), "keeper")
        self.dream("DRM-002", "keeper")
        await self.complete([dict(self.proposal(), evidence=["TASK-4"])], did="DRM-002")

        self.db.insert_task(TaskRecord(id="TASK-5", assigned_agent="keeper", brief="Return to inbox"))
        with self.db._lock, self.db._conn as conn:
            conn.execute("INSERT INTO workflow_seq_source_wait_sets VALUES (?,?,?,?)",
                         ("wait-5", "alpha", "TASK-5", "keeper"))
            adopt_sequential_wait_set_uncommitted(self.db, "TASK-5", "wait-5")
        self.assertEqual(classify_task(self.db, "TASK-5", org_slug="alpha").kind, "seq_source_wait_set")

        orch = self.org.orchestrator
        invocation = task_pause.TaskInvocation(orch, self.db.get_task("TASK-5"), "keeper", "return-session")
        invocation.prepare()
        self.addCleanup(task_pause.release_live, invocation)
        # Stop before provider launch and exercise the final rebuild with fresh role guidance.
        with (
            patch.object(task_pause, "current_invocation", return_value=invocation),
            patch.object(orch, "_launch_agent_with_scratch", side_effect=StopIteration) as launch,
            self.assertRaises(StopIteration),
        ):
            orch._run_agent_impl("TASK-5", "keeper", "Initial guidance")
        initial = launch.call_args.kwargs["full_prompt"]
        with (
            patch.object(run_step, "_build_agent_prompt", return_value="Updated guidance"),
            patch.object(launch.call_args.kwargs["executor"], "build_launch_spec") as spec,
        ):
            invocation.final_prompt()
        final = spec.call_args.kwargs["prompt"]
        self.assertIn("Updated guidance", final)
        for stage, prompt in (("initial", initial), ("final", final)):
            with self.subTest(stage=stage):
                self.assertEqual(prompt.splitlines().count("1 memory suggestion pending - memory proposals list"), 1)
                self.assertNotIn(self.private, prompt)

    async def test_duplicate(self):
        self.note(1, when=self.end - timedelta(days=3))
        self.note(2, body="New duplicate")
        prompt = await self.prompt()
        p = self.proposal(kind="supersede")
        for marker in ("TASK-1", "MEM-001", "MEM-002", "Fact A", "New duplicate",
                       p["revision"], p["replacement_revision"]):
            self.assertIn(marker, prompt)
        before = self.snapshot()[0][0]
        payload = self.tmp / "completion.json"
        payload.write_text(json.dumps(dict(summary="Quiet", memory_proposals=[p])))
        await self.cli("dreams", "complete", "--dream-id", "DRM-001", "--from-file", str(payload))
        for key, value in before.items():
            self.assertEqual(self.snapshot()[0][0][key], value)
        self.assertEqual(len((await self.review())["proposals"]), 1)
        row = await self.review("show")
        self.assertEqual(row, dict(p, id="DRM-001.1", owner="worker", dream_id="DRM-001", status="pending"))
        await self.review("apply")
        store = MemoryStore(self.store.root)
        old, replacement = store.read_with_replacement("MEM-001")
        self.assertEqual((old.lifecycle, replacement), ("superseded", "MEM-002"))
        self.assertEqual(store.read_entry(replacement).supersedes, old.id)
        self.assertEqual(len(list(store.root.glob("MEM-*.md"))), 2)
        self.assertIn("MEM-002", (store.root / "_index.md").read_text())
        direct = await self.client.get(self.api + "/agents/worker/memory/entries/MEM-001")
        self.assertEqual(direct.json()["replacement"], "MEM-002")
        self.assertEqual([(a, b["id"], b["source"], b["dream_id"]) for a, b in self.audits()], [
            ("memory_lifecycle_changed", "MEM-001", "dream", "DRM-001"),
            ("memory_updated", "MEM-002", "dream", "DRM-001")])

    async def test_successor_conflict(self) -> None:
        self.note(3)
        await self.edit(3, supersedes="MEM-002")
        entries = self.api + "/agents/worker/memory/entries/"
        restored = await self.client.patch(entries + "MEM-002/lifecycle",
            json=dict(lifecycle="valid", reason="Restored"))
        self.assertEqual(restored.status_code, 200, restored.text)
        for did in ("DRM-001", "DRM-002"):
            with self.subTest(dream=did):
                if did == "DRM-002":
                    # Only inactive/legacy states on the path back to the target.
                    self.dream(did)
                    self.note(2, lifecycle_recorded=True)
                    self.note(3, supersedes="MEM-002", lifecycle="evicted")
                    self.note(1, supersedes="MEM-003", lifecycle_recorded=False)
                    self.store.regenerate_index()
                await self.complete([self.proposal(kind="supersede")], did)
                before = self.snapshot()
                conflict = await self.review("apply", did + ".1", status=409)
                self.assertEqual(conflict["detail"]["code"], "replacement_conflict")
                self.assertTrue(before == self.snapshot())
                self.assertEqual((await self.review("show", did + ".1"))["status"], "pending")
                direct = await self.client.get(entries + "MEM-001")
                self.assertEqual(direct.status_code, 200)
                self.assertEqual(direct.json()["replacement"], "none found")

    async def test_correct_retire_dismiss(self):
        prompt = await self.prompt()
        for marker in ("Fact A", "Fact B", "TASK-1", self.revision(1)):
            self.assertIn(marker, prompt)
        await self.complete([self.proposal(), self.proposal(2, "retire"), self.proposal(2, "retire")])
        flags = ["--agent", "worker", "--session-id", "worker-session"]
        async def run(action, n):
            return json.loads(await self.cli("memory", "proposals", action, f"DRM-001.{n}", *flags))
        shown = await run("show", 1)
        self.assertEqual((shown["body"], shown["evidence"]), (self.private + " Fact B", ["TASK-1"]))
        before = [p.read_bytes() for p in sorted(self.store.root.iterdir())]
        await run("dismiss", 2)
        self.assertEqual([p.read_bytes() for p in sorted(self.store.root.iterdir())], before)
        self.assertEqual(self.audits(), [])
        await run("apply", 1)
        await run("apply", 3)
        self.assertEqual(json.loads(await self.cli("memory", "proposals", "list", *flags))["proposals"], [])
        fresh = MemoryStore(self.store.root)
        note = fresh.read_entry("MEM-001")
        self.assertEqual((note.id, note.tags, note.body), ("MEM-001", ["preserved"], shown["body"] + "\n"))
        self.assertEqual(fresh.read_entry("MEM-002").lifecycle, "evicted")
        self.assertNotIn("MEM-002", (fresh.root / "_index.md").read_text())
        for n, status in enumerate(("applied", "dismissed", "applied"), 1):
            self.assertEqual((await self.review("show", f"DRM-001.{n}"))["status"], status)
            await self.review("apply", f"DRM-001.{n}", status=409)
        self.assertEqual(self.audits(), [
            ("memory_updated", dict(id="MEM-001", slug_changed=False, source="dream", dream_id="DRM-001")),
            ("memory_lifecycle_changed", dict(id="MEM-002", from_lifecycle="valid", to_lifecycle="evicted",
                                             reason="owner approved retirement", source="dream", dream_id="DRM-001"))])

    async def edit(self, n=1, **fields):
        body = dict(slug=f"note-{n}", title=f"Title {n}", topic="routing", body="Intervention", tags=["preserved"])
        r = await self.client.put(f"{self.api}/agents/worker/memory/entries/MEM-{n:03}", json=body | fields)
        self.assertEqual(r.status_code, 200, r.text)

    async def test_stale(self):
        prompt = await self.prompt()
        p = self.proposal()
        self.assertIn(p["revision"], prompt)
        await self.edit()
        await self.complete([p])
        self.assertEqual((await self.review("show"))["revision"], p["revision"])
        async def stale(pid):
            before = self.snapshot()
            self.assertEqual((await self.review("apply", pid, status=409))["detail"]["code"], "stale_revision")
            self.assertTrue(self.snapshot() == before)
        await stale("DRM-001.1")
        self.dream("DRM-006")
        await self.complete([self.proposal(kind="supersede")], "DRM-006")
        for n in (1, 2):
            with self.subTest(nonfinite_endpoint=n):
                path = self.store.path_for(f"MEM-{n:03}", f"note-{n}")
                original = path.read_bytes()
                path.write_bytes(original.replace(b"---\n", b"---\nsalience: .inf\n", 1))
                try:
                    await stale("DRM-006.1")
                    self.assertEqual((await self.review("show", "DRM-006.1"))["status"], "pending")
                finally:
                    path.write_bytes(original)
        with patch("runtime.infrastructure.learnings_store.datetime", wraps=datetime) as clock:
            clock.now.return_value = self.end
            await self.edit()
            for i, change in enumerate(("body", "metadata", "replacement", "lifecycle"), 2):
                did = f"DRM-{i:03}"
                self.dream(did)
                await self.complete([self.proposal(kind="supersede")], did)
                if change == "lifecycle":
                    r = await self.client.patch(self.api + "/agents/worker/memory/entries/MEM-001/lifecycle",
                        json=dict(lifecycle="evicted", reason="Changed"))
                    self.assertEqual(r.status_code, 200)
                elif change == "replacement":
                    await self.edit(2)
                else:
                    await self.edit(body="Same second", salience=12 if change == "metadata" else 50)
                await stale(did + ".1")

    async def test_malformed_admission(self):
        proposal = self.proposal()
        path = self.store.path_for("MEM-001", "note-1")
        original = path.read_bytes()
        for shape, broken in self.malformed_history(original):
            with self.subTest(shape=shape):
                path.write_bytes(broken)
                before = self.snapshot()
                result = await self.complete([proposal], mixed=True, status=422)
                self.assertEqual(result.json()["detail"]["code"], "unknown_target")
                self.assertTrue(before == self.snapshot())
        path.write_bytes(original)
        await self.complete([proposal], mixed=True)
        self.assertEqual((await self.review("show"))["status"], "pending")

    async def test_malformed_apply(self):
        number = 200
        for kind, n in (("correct", 1), ("supersede", 1), ("supersede", 2), ("supersede", 3)):
            path = self.note(n)
            original = path.read_bytes()
            for shape, broken in self.malformed_history(original):
                with self.subTest(kind=kind, record=n, shape=shape):
                    self.note(1)
                    self.note(2)
                    path.write_bytes(original)
                    number += 1
                    did = f"DRM-{number}"
                    self.dream(did)
                    await self.complete([self.proposal(kind=kind)], did)
                    if n == 3:
                        broken = broken.replace(b"---\n", b"---\nsupersedes: MEM-999\n", 1)
                    path.write_bytes(broken)
                    before = self.snapshot()
                    result = await self.review("apply", did + ".1", status=409)
                    code = "replacement_conflict" if n == 3 else "stale_revision"
                    self.assertEqual(result["detail"]["code"], code)
                    self.assertTrue(before == self.snapshot())
                    self.assertEqual((await self.review("show", did + ".1"))["status"], "pending")
                    if n == 3:
                        direct = await self.client.get(self.api + "/agents/worker/memory/entries/MEM-001")
                        self.assertEqual(direct.status_code, 200)
                        self.assertEqual(direct.json()["replacement"], "ambiguous")
                    path.write_bytes(original)
                    self.assertEqual((await self.review("apply", did + ".1"))["status"], "applied")

    async def test_index_encoding_preflight(self):
        proposal = self.proposal()
        await self.complete([proposal])
        self.dream("DRM-002")
        render = MemoryStore._index_content
        for action in ("apply", "mixed"):
            with self.subTest(action=action):
                before = self.snapshot()
                with patch.object(MemoryStore, "_index_content", lambda store, rows: render(store, rows) + "\ud800"):
                    if action == "apply":
                        error = await self.review("apply", status=422)
                    else:
                        error = (await self.complete([proposal], "DRM-002", mixed=True, status=422)).json()
                self.assertEqual(error["detail"]["code"], "invalid_request")
                self.assertTrue(before == self.snapshot())
                self.assertEqual((await self.review("show"))["status"], "pending")
        await self.complete([proposal], "DRM-002", mixed=True)
        self.assertEqual((await self.review("apply"))["status"], "applied")

    async def test_waiting_writer(self):
        for n in (1, 2):
            did = f"DRM-{n:03}"
            if n == 2:
                self.dream(did)
            await self.complete([self.proposal(kind="supersede")], did)
            original = self.org.db_lock.acquire
            queued = asyncio.Queue()
            async def observe():
                queued.put_nowait(True)
                return await original()
            async with asyncio.timeout(5):
                async with self.org.db_lock:
                    with patch.object(self.org.db_lock, "acquire", observe):
                        writer = asyncio.create_task(self.edit(n))
                        await queued.get()
                        apply = asyncio.create_task(self.review("apply", did + ".1", status=409))
                        await queued.get()
                await writer
                self.assertEqual((await apply)["detail"]["code"], "stale_revision")
            self.assertEqual(len(self.audits()), n)
            self.assertEqual(self.store.read_entry(f"MEM-{n:03}").body, "Intervention\n")
            self.assertEqual((await self.review("show", did + ".1"))["status"], "pending")

    async def test_decision_race(self):
        await self.complete([self.proposal(), self.proposal(2)])
        for n, other in enumerate(("apply", "dismiss"), 1):
            pid = f"DRM-001.{n}"
            url = self.api + "/agents/worker/memory/proposals/" + pid + "/"
            count = len(self.audits())
            results = await asyncio.gather(*(self.client.post(url + op, params={"session_id":"worker-session"})
                                             for op in (other, "apply")))
            self.assertEqual(sorted(r.status_code for r in results), [200, 409])
            state = next(r.json()["status"] for r in results if r.status_code == 200)
            self.assertEqual((await self.review("show", pid))["status"], state)
            await self.review("apply", pid, status=409)
            self.assertEqual(len(self.audits()), count + (state == "applied"))
            self.assertEqual(self.private in self.store.read_entry(f"MEM-{n:03}").body, state == "applied")

    async def test_protected(self):
        for i, (n, key) in enumerate(((n, k) for k in ("directive", "kb") for n in (1, 2)), 1):
            did = f"DRM-{i:03}"
            if i > 1:
                self.dream(did)
            self.note(1)
            self.note(2)
            p = self.proposal(kind="supersede")
            ordinary = self.store.path_for(f"MEM-{n:03}", f"note-{n}")
            raw = ordinary.read_bytes()
            if key == "directive":
                self.note(n, provenance="directive")
            else:
                self.store.promote(f"MEM-{n:03}", "pointer", "worker")
            protected = ordinary.read_bytes()
            current = self.proposal(kind="supersede")
            before = self.snapshot()
            r = await self.complete([current], did, True, 422)
            self.assertEqual(r.json()["detail"]["code"], "protected_memory")
            self.assertTrue(before == self.snapshot())
            ordinary.write_bytes(raw)
            await self.complete([p, current], did)
            ordinary.write_bytes(protected)
            before = self.snapshot()
            for j in (1, 2):
                result = await self.review("apply", f"{did}.{j}", status=409)
                self.assertEqual(result["detail"]["code"], "protected_memory")
                self.assertTrue(before == self.snapshot())

    def admission_state(self):
        from scripts.test_agent_retirement import files, rows
        return (self.snapshot(), self.store.root.exists(), (self.ws / "learnings").exists(),
                files(self.org.root / "kb"), rows(self.org, "kb_views"))

    async def admitted(self, marker, endpoint, payload, method="POST", store=MemoryStore):
        from scripts.test_org_secrets import store_for, operation
        secrets = store_for(self.org.root)
        if marker:
            secrets.mutate("create", "SYNTH_NAME", marker, operation())
        request = partial(self.client.request, method, self.api + endpoint, json=payload)
        with (patch.object(store, "_atomic_write", autospec=True, side_effect=store._atomic_write) as writes,
              patch("runtime.org_secrets.content.datetime", wraps=datetime) as clock):
            clock.now.return_value = self.end
            if marker:
                before = self.admission_state()
                for _ in range(2):
                    response = await request()
                    self.assertEqual(response.status_code, 409, response.text)
                    self.assertEqual(response.json()["detail"]["code"], "org_secret_content_refused")
                    self.assertNotIn(marker, response.text)
                    writes.assert_not_called()
                    self.assertEqual(before, self.admission_state())
                secrets.mutate("replace", "SYNTH_NAME", "unmatched-synthetic", operation())
            response = await request()
            self.assertEqual(response.status_code, 200, response.text)
            self.assertGreater(writes.call_count, 0)
        return response.json()

    def check_evictions(self, ids, automatic, retained_duplicate=False):
        reason = "compaction (auto_trigger)" if automatic else "compaction (dry_run=False)"
        rows = [(r["agent"], r["payload"]) for r in self.db.get_audit_logs("AGENT-worker")
                if r["action"] == "memory_lifecycle_changed"]
        self.assertEqual(rows, [("worker", dict(id=mid, from_lifecycle="valid", to_lifecycle="evicted",
                                                reason=reason, source="compaction")) for mid in ids])
        for mid in ids:
            self.assertEqual(self.store.read_entry(mid).lifecycle, "evicted")
            index = (self.store.root / "_index.md").read_text()
            if retained_duplicate:
                self.assertEqual(index.count(f"`{mid}`"), 1)
            else:
                self.assertNotIn(mid, index)

    async def manual(self, marker, target="MEM-003", malformed=False):
        from scripts.test_agent_retirement import rows
        (self.org.root / "org/config.yaml").write_text("memory_compaction:\n  enabled: true\n")
        endpoint = "/agents/worker/memory/entries/compact"
        result = await self.admitted(marker, endpoint, dict(dry_run=False))
        self.assertEqual(result["evicted"], [target])
        self.assertEqual(result["errors"], ["MEM-001: parse_error_on_apply"] if malformed else [])
        if malformed:
            self.assertIn(dict(id="MEM-001", reason="parse_error_on_apply"), result["skipped"])
        self.check_evictions([target], False)
        self.assertEqual(self.db.get_dream("DRM-001").status, DreamStatus.RUNNING)
        for table in ("threads", "thread_messages", "dream_kb_candidates"):
            self.assertEqual(rows(self.org, table), [])
        with patch.object(MemoryStore, "_atomic_write", autospec=True, side_effect=MemoryStore._atomic_write) as writes:
            replay = await self.client.post(self.api + endpoint, json=dict(dry_run=False))
        self.assertEqual(replay.status_code, 200)
        self.assertEqual(replay.json()["evicted"], [])
        self.assertTrue(all(args[1].name == "_index.md" for args, _ in writes.call_args_list))
        self.check_evictions([target], False)

    async def reflections(self, marker, payload, first, evicted=(), *, retained_duplicate=False):
        from scripts.test_agent_retirement import rows
        endpoint = "/dreams/DRM-001/complete"
        await self.admitted(marker, endpoint, payload)
        dream = self.db.get_dream("DRM-001")
        self.assertEqual(dream.status, DreamStatus.COMPLETED)
        self.assertEqual(dream.new_learnings_count, len(payload["learnings"]))
        for n, note in enumerate(payload["learnings"], first):
            path = self.store.path_for(f"MEM-{n:03}", note["slug"])
            self.assertEqual(list(self.store.root.glob(f"*-{note['slug']}.md")), [path])
            self.assertEqual(self.store.read_entry(f"MEM-{n:03}").body, note["body"] + "\n")
        for table in ("threads", "thread_messages", "dream_kb_candidates"):
            self.assertEqual(len(rows(self.org, table)), 1)
        row, = self.db.list_dream_kb_candidates(dream_id="DRM-001")
        self.assertEqual((row.status, row.promoted_kb_slug), ("promoted", payload["kb_candidates"][0]["slug"]))
        self.assertEqual(list((self.org.root / "dreams").glob("*.md")), [Path(dream.transcript_path)])
        self.assertIn(dream.founder_thread_id, Path(dream.transcript_path).read_text())
        self.assertEqual([r["action"] for r in self.db.get_audit_logs("DRM-001")],
                         ["dream_founder_thread_created", "dream_completed"])
        self.check_evictions(evicted, True, retained_duplicate)
        after = self.admission_state()
        replay = await self.client.post(self.api + endpoint, json=payload)
        self.assertEqual((replay.status_code, replay.json()["detail"]["code"]), (400, "dream_not_running"))
        self.assertEqual(self.admission_state(), after)

    def stale(self, n, topic="routing"):
        return self.note(n, topic=topic, salience=0, authored_at="2020-01-01T00:00:00Z")

    def alias(self, n, slug, topic="routing"):
        item = self.store.read_entry(f"MEM-{n:03}")
        item.slug, item.topic = slug, topic
        self.store.path_for(f"LRN-{n:03}", slug).write_text(self.store._serialize(item))

    def auto(self):
        (self.org.root / "org/config.yaml").write_text(
            "memory_compaction:\n  enabled: true\n  auto_trigger_entry_count: 1\n  max_evictions_per_run: 1\n")

    async def test_yaml_date_manual_admission(self):
        for heading, marker in ((ISO.replace("T", " "), ISO), (ISO, ISO), ("routing", "routing")):
            with self.subTest(heading=heading):
                async with self.fresh() as case:
                    first, second = case.stale(1), case.note(2)
                    case.store.regenerate_index()
                    index = case.store.root / "_index.md"
                    index.write_text(index.read_text().replace("## routing (2)", f"## {heading} (2)"))
                    if marker == ISO:
                        for path in (first, second):
                            path.write_text(path.read_text().replace("topic: routing", f"topic: {Z}"))
                    before = second.read_bytes()
                    await case.manual(f"## {marker} (1)", "MEM-001")
                    self.assertEqual(second.read_bytes(), before)
                    self.assertIn(f"## {marker} (1)\n\n- `MEM-002`", index.read_text())
                    self.assertEqual(index.read_text().count("`MEM-"), 1)
        self.stale(1)
        await self.manual("## routing (2)", "MEM-001")

    async def test_duplicate_id_dream_intermediate_index(self):
        await self.duplicates(5, "two")

    async def test_duplicate_id_dream_final_index(self):
        await self.duplicates(6, "two")

    async def test_duplicate_id_manual_compaction(self):
        await self.duplicates(4, "manual")

    async def test_duplicate_id_dream_compaction(self):
        await self.duplicates(4, "auto")

    async def duplicates(self, count, mode):
        for n in (1, 2):
            self.alias(n, f"old-{n}")
        if mode != "two":
            self.stale(3)
        marker = f"## routing ({count})"
        payload = self.mixed()
        if mode == "manual":
            await self.manual(marker)
        elif mode == "auto":
            self.auto()
            await self.reflections(marker, payload, 4, ["MEM-003"])
        else:
            payload["learnings"][0]["topic"] = "routing"
            payload["learnings"].append(dict(payload["learnings"][0], slug="second"))
            await self.reflections(marker, payload, 3)
        index = (self.store.root / "_index.md").read_text()
        self.assertIn("## routing (6)" if mode == "two" else "## routing (4)", index)
        if mode == "auto":
            self.assertIn("## new (1)", index)
        for n in (1, 2):
            self.assertEqual(index.count(f"`MEM-{n:03}`"), 2)
            self.assertEqual(len(list(self.store.root.glob(f"*-{n:03}-*.md"))), 2)

    async def test_yaml_date_sweep_slug_conflict(self):
        self.auto()
        path = self.stale(1)
        path.write_text(path.read_text().replace("slug: note-1", f"slug: '{D}'")
                        .replace("'2020-01-01T00:00:00Z'", "2020-01-01"))
        original = path.read_bytes()
        payload = self.mixed()
        second = dict(payload["learnings"][0], slug=D, topic="routing")
        payload["learnings"].append(second)
        before = self.admission_state()
        with patch.object(MemoryStore, "_atomic_write", autospec=True, side_effect=MemoryStore._atomic_write) as writes:
            for slug in (D, D, "01-02"):
                second["slug"] = slug
                response = await self.client.post(f"{self.api}/dreams/DRM-001/complete", json=payload)
                self.assertEqual(response.status_code, 422, response.text)
                self.assertEqual(response.json()["detail"]["code"], "slug_exists")
                writes.assert_not_called()
                self.assertEqual(self.admission_state(), before)
        second["slug"] = "distinct"
        await self.reflections(None, payload, 3, ["MEM-001"], retained_duplicate=True)
        self.assertEqual(path.read_bytes(), original)
        self.assertEqual(self.store.read_entry(D).lifecycle, "evicted")

    async def test_duplicate_id_migration_only_index(self):
        self.alias(1, "alias-7")
        alias = self.store.path_for("LRN-001", "alias-7")
        alias.write_text(alias.read_text().replace("title: Title 1", "title: Alias"))
        self.store.root.rename(self.ws / "learnings")
        payload = self.mixed()
        payload["learnings"][0]["topic"] = "routing"
        marker = ("## routing (3)\n\n- `MEM-002` — Title 2  [tags: preserved]  "
                  "(experiential, salience 50)\n- `MEM-001` — Alias")
        await self.reflections(marker, payload, 3)
        self.assertFalse((self.ws / "learnings").exists())
        index = (self.store.root / "_index.md").read_text()
        self.assertIn("## routing (4)", index)
        self.assertLess(index.index("— Alias"), index.index("— Title 1"))

    async def test_duplicate_id_compaction_ownership(self):
        glob = Path.glob
        for reverse in (False, True):
            for mode in ("collision", "audit", "copy"):
                with self.subTest(reverse=reverse, mode=mode):
                    async with self.fresh() as case:
                        # Let both stale candidates through the cap in the audit case.
                        (case.org.root / "org/config.yaml").write_text("memory_compaction:\n  enabled: true\n")
                        source = case.note(1, when=datetime(2020, 1, 1, tzinfo=timezone.utc), salience=0,
                                           authored_at="2020-01-01").rename(case.store.path_for("MEM-001", "0-stale-5"))
                        slug = "0-stale-5" if mode == "audit" else D
                        source.write_text(source.read_text().replace("slug: note-1", f"slug: {slug}"))
                        sibling = case.store.path_for("MEM-001", D)
                        if mode != "copy":
                            field = "provenance: directive" if mode == "collision" else "lifecycle: superseded"
                            sibling.write_text(f"---\nid: MEM-001\nslug: {D}\ntitle: Other\ntopic: routing\n"
                                               f"salience: 0\nupdated_at: 2020-01-01\n{field}\n---\nDistinct\n")
                        case.store.regenerate_index()
                        before = case.snapshot()
                        original = source.read_bytes()
                        retained = sibling.read_bytes() if sibling.exists() else None

                        def ordered(path, pattern, **kwargs):
                            return iter(sorted(glob(path, pattern, **kwargs), reverse=reverse))

                        url = case.api + "/agents/worker/memory/entries/compact"
                        for attempt in range(2):
                            with patch.object(Path, "glob", ordered):
                                response = await case.client.post(url, json={"dry_run": False})
                            self.assertEqual(response.status_code, 200, response.text)
                            result = response.json()
                            if retained:
                                self.assertEqual(sibling.read_bytes(), retained)
                            if mode != "audit":
                                self.assertEqual(source.read_bytes(), original)
                            self.assertEqual(result["evicted"], [] if attempt or mode == "collision" else ["MEM-001"])
                            if mode == "collision":
                                self.assertEqual(case.snapshot(), before)
                                continue
                            changed = source if mode == "audit" else sibling
                            self.assertEqual(yaml.safe_load(changed.read_text().split("---")[1])["lifecycle"], "evicted")
                            if mode == "audit" and not attempt:
                                self.assertEqual([c["current_lifecycle"] for c in result["candidates"]],
                                                 ["valid", "superseded"])
                            rows = [r["payload"] for r in case.db.get_audit_logs("AGENT-worker")
                                    if r["action"] == "memory_lifecycle_changed"]
                            self.assertEqual(rows, [dict(id="MEM-001", from_lifecycle="valid", to_lifecycle="evicted",
                                                         reason="compaction (dry_run=False)", source="compaction")])

    async def test_commented_memory_fence_is_skipped(self):
        for field in ("title: off", "title: null", "scope: null", "provenance: off",
                      "salience: null", "updated_at: 2026-02-30"):
            for automatic in (False, True):
                with self.subTest(field=field, automatic=automatic):
                    async with self.fresh() as case:
                        case.auto()
                        source = case.store.path_for("MEM-001", "note-1")
                        title = "" if field.startswith("title:") else "title: Old\n"
                        salience = "" if field.startswith("salience:") else "salience: 0\n"
                        source.write_text("--- # frontmatter\nid: MEM-001\nslug: note-1\ntopic: ci\n"
                                          f"{title}{salience}{field}\nauthored_at: 2020-01-01\n---\nOld\n")
                        before = source.read_bytes()
                        case.stale(2)
                        entries = case.api + "/agents/worker/memory/entries/"
                        if automatic:
                            added = await case.client.post(entries, json=case.mixed()["learnings"][0])
                            self.assertEqual(added.status_code, 201, added.text)
                            self.assertIn("MEM-003", (source.parent / "_index.md").read_text())
                        else:
                            for dry in (True, False):
                                response = await case.client.post(entries + "compact", json={"dry_run": dry})
                                self.assertEqual(response.status_code, 200, response.text)
                                result = response.json()
                                self.assertEqual([c["id"] for c in result["candidates"]], ["MEM-002"])
                                self.assertEqual(result["evicted"], [] if dry else ["MEM-002"])
                                self.assertIn(dict(id=source.name, reason="parse_error"), result["skipped"])
                        self.assertEqual(source.read_bytes(), before)
                        self.assertNotIn("MEM-001", (source.parent / "_index.md").read_text())
                        case.check_evictions(["MEM-002"], automatic)

    async def test_nontext_id_keeps_outgoing_links(self):
        for mid in ("null", "7"):
            with self.subTest(mid=mid):
                async with self.fresh() as case:
                    source = case.store.path_for("MEM-001", "note-1")
                    source.write_text(f"---\nid: {mid}\nslug: note-1\ntitle: Old\ntopic: ci\n"
                                      "salience: 0\nauthored_at: 2026-01-02\nrelated_to: [MEM-002]\n---\nOld\n")
                    peer = case.stale(2)
                    case.stale(3)
                    before = source.read_bytes(), peer.read_bytes()
                    for dry in (True, False):
                        result = case.store.compact(dry_run=dry)
                        self.assertEqual([c.id for c in result.candidates], ["MEM-003"])
                        self.assertEqual(result.evicted, [] if dry else ["MEM-003"])
                        self.assertIn(dict(id="MEM-002", reason="referenced_by_others"), result.skipped)
                        self.assertEqual((source.read_bytes(), peer.read_bytes()), before)

    async def test_historical_header_matrix(self):
        from runtime.config import Settings
        from runtime.orchestrator.workspace_adapters import PersistentWorkspaceSetup

        complex_link = "related_to: !!pairs [{? [MEM-002] : peer}]"
        for field in ("id: null", "id: 7", complex_link,
                      "related_to: {MEM-002: peer, 2026-01-02: old}", "related_to: {MEM-002: peer, off: old}",
                      "related_to: !!omap [{MEM-002: peer}]", "related_to: !!pairs [{MEM-002: peer}]",
                      "tags: !!omap [{ci: label}]", "tags: !!pairs [{ci: label}]",
                      "tags: !!set {ci: null}", "topic: off", "slug/path", "surrogate"):
            async with self.fresh() as case:
                (case.org.root / "org/config.yaml").write_text("memory_compaction:\n  enabled: true\n")
                store = KBStore(case.org.root / "kb")
                store.root.mkdir(exist_ok=True)
                store.write_entry(KBEntry("peer", "Peer", "reference", "ci", "Peer"), "worker")
                payload = case.mixed()
                if field in ("topic: off", "slug/path", "surrogate"):
                    source = store.path_for("legacy")
                    if field == "slug/path":
                        payload["kb_candidates"][0]["slug"] = D
                        header = f"slug: {D}\nrequested_slug: {D}\nsource_task: DRM-001\ntopic: retained"
                    else:
                        header = "slug: legacy\ntopic: off"
                    opening, title = "---", "Old"
                    if field == "surrogate":
                        opening, title = "--- # frontmatter", r'"\uD800"'
                        store.regenerate_index()
                        header = "slug: legacy\ntopic: ci"
                    source.write_text(f"{opening}\n{header}\ntitle: {title}\ntype: reference\n"
                                      f"updated_at: {Z}\n---\nLegacy body\n")
                else:
                    source = case.store.path_for("MEM-001", "note-1")
                    identity = "" if field.startswith("id:") else "id: MEM-001\n"
                    body = "Old" if field.startswith("related_to") else "See MEM-002"
                    source.write_text(f"---\n{identity}slug: note-1\ntitle: Old\ntopic: ci\n"
                                      f"authored_at: 2026-01-02\n{field}\n---\n{body}\n")
                    case.stale(2)
                before = source.read_bytes()
                entries = case.api + "/agents/worker/memory/entries/"
                kb = case.api + "/kb"
                note = dict(slug="additional", title="Additional", topic="ci", body="More")
                article = dict(note, type="reference", agent="worker")
                with self.subTest(field=field, action="setup"):
                    PersistentWorkspaceSetup(Settings()).ensure(case.ws, "worker")
                    self.assertIn("MEM-002", (case.store.root / "_index.md").read_text())
                    self.assertEqual(source.read_bytes(), before)
                for dry in (True, False):
                    with self.subTest(field=field, dry=dry):
                        response = await case.client.post(entries + "compact", json={"dry_run": dry})
                        self.assertEqual(response.status_code, 200, response.text)
                        self.assertEqual(response.json()["candidates"], [])
                        self.assertEqual(response.json()["evicted"], [])
                        if field == complex_link:
                            self.assertIn(dict(id=source.name, reason="parse_error"), response.json()["skipped"])
                        elif field.startswith(("id:", "related_to:", "tags:")):
                            self.assertIn(dict(id="MEM-002", reason="referenced_by_others"),
                                          response.json()["skipped"])
                        case.check_evictions([], False)
                        self.assertEqual(source.read_bytes(), before)
                for method, url, data, status in (
                    ("POST", entries + "search", {"query": "Title"}, 200),
                    ("POST", entries, note, 201),
                    ("PUT", entries + "MEM-002", dict(note, slug="note-2"), 200),
                    ("GET", kb, None, 200),
                    ("GET", kb + "/search?q=legacy", None, 200),
                    ("POST", kb + "/reindex", None, 200),
                    ("POST", kb, article, 200),
                    ("POST", kb + "/peer", dict(article, slug="peer", title="Edited"), 200),
                    ("POST", case.api + "/dreams/DRM-001/complete", payload, 200),
                ):
                    with self.subTest(field=field, method=method, url=url):
                        response = await case.client.request(method, url, json=data)
                        self.assertEqual(response.status_code, status, response.text)
                        self.assertEqual(source.read_bytes(), before)
                        if field == "surrogate" and method == "POST" and url.startswith(kb):
                            index = (store.root / "_index.md").read_text()
                            self.assertNotIn("`legacy`", index)
                            self.assertIn("`peer` — Edited" if url.endswith("/peer") else "`peer` — Peer", index)
                            if not url.endswith("/reindex"):
                                self.assertIn("`additional` — Additional", index)
                with self.subTest(field=field, action="publication"):
                    index = (store.root / "_index.md").read_text()
                    self.assertIn("`peer` — Edited", index)
                    self.assertIn("`additional` — Additional", index)
                    self.assertNotIn("`legacy` — Old", index)
                    slug = payload["kb_candidates"][0]["slug"]
                    self.assertIn(f"`{slug}` — Shared", index)
                    await case.check_dream_publication(slug)
                    self.assertEqual(source.read_bytes(), before)

    async def test_compaction_requires_known_lifecycle(self):
        for value in (D, "null", "paused", None):
            for mode in ("preview", "apply", "auto"):
                with self.subTest(lifecycle=value, mode=mode):
                    async with self.fresh() as case:
                        case.auto()
                        path = case.stale(1)
                        field = "" if value is None else f"lifecycle: {value}\n"
                        path.write_text(path.read_text().replace("---\n", "---\n" + field, 1))
                        before = path.read_bytes()
                        entries = case.api + "/agents/worker/memory/entries/"
                        if value is not None:
                            patch_result = await case.client.patch(entries + "MEM-001/lifecycle",
                                json=dict(lifecycle="evicted", reason="Review"))
                            self.assertEqual(patch_result.status_code, 400)
                            self.assertEqual(path.read_bytes(), before)
                        eligible = ["MEM-001"] if value is None else []
                        evicted = [] if mode == "preview" else eligible
                        if mode == "auto":
                            response = await case.client.post(entries, json=case.mixed()["learnings"][0])
                            self.assertEqual(response.status_code, 201, response.text)
                            self.assertEqual(case.store.read_entry("MEM-003").slug, "extra")
                        else:
                            response = await case.client.post(entries + "compact", json={"dry_run": mode == "preview"})
                            self.assertEqual(response.status_code, 200, response.text)
                            result = response.json()
                            self.assertEqual(result["errors"], [])
                            self.assertEqual(result["evicted"], evicted)
                            self.assertEqual([c["id"] for c in result["candidates"]], eligible)
                        case.check_evictions(evicted, mode == "auto")
                        if not evicted:
                            self.assertEqual(path.read_bytes(), before)
                            self.assertIn("MEM-001", (case.store.root / "_index.md").read_text())

    async def test_yaml_date_compaction_identity(self):
        (self.org.root / "org/config.yaml").write_text("memory_compaction:\n  enabled: true\n")
        for n, mid in ((1, "MEM-002"), (2, D)):
            path = self.stale(n)
            path.write_text(path.read_text().replace(f"id: MEM-{n:03}", f"id: {mid}"))
        before = self.snapshot()
        url = self.api + "/agents/worker/memory/entries/compact"
        with patch.object(MemoryStore, "_atomic_write", autospec=True, side_effect=MemoryStore._atomic_write) as writes:
            for _ in range(2):
                response = await self.client.post(url, json={"dry_run": False})
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(response.json()["evicted"], [])
                self.assertEqual([c["id"] for c in response.json()["candidates"]], ["MEM-002", D])
                self.assertEqual(self.snapshot(), before)
                writes.assert_not_called()
        for n, prefix in ((1, "LRN"), (2, "MEM")):
            path = self.stale(n)
            if prefix == "LRN":
                path.rename(self.store.path_for("LRN-001", "note-1"))
            else:
                path.write_text(path.read_text().replace("id: MEM-002", "id: LRN-002"))
        result = await self.client.post(url, json={"dry_run": False})
        self.assertEqual(result.json()["evicted"], ["MEM-001", "LRN-002"])
        self.check_evictions(["MEM-001", "LRN-002"], False)

    async def test_duplicate_id_migration_order(self):
        # Force opposite directory enumerations without changing the files
        # yielded by the filesystem. The migrated filename breaks the tie.
        glob = Path.glob
        for slug, count, reverse in (("alias-7", 4, False), ("z-last", 2, True)):
            with self.subTest(slug=slug):
                async with self.fresh() as case:
                    case.alias(1, slug)
                    case.stale(1)
                    case.store.root.rename(case.ws / "learnings")
                    case.auto()
                    payload = case.mixed()
                    payload["learnings"].append(dict(payload["learnings"][0], slug="second", topic="routing"))

                    def ordered(path, pattern, **kwargs):
                        return iter(sorted(glob(path, pattern, **kwargs), reverse=reverse))

                    with patch.object(Path, "glob", ordered):
                        await case.reflections(f"## routing ({count})", payload, 3,
                                               ["MEM-001"] if reverse else [], retained_duplicate=True)
                    self.assertFalse((case.ws / "learnings").exists())
                    self.assertEqual(case.store.read_entry("MEM-001").slug, min(slug, "note-1"))
                    self.assertEqual(case.store.read_entry(slug).lifecycle, "valid")
                    self.assertEqual(case.store.read_entry("note-1").lifecycle, "evicted" if reverse else "valid")
                    index = (case.store.root / "_index.md").read_text()
                    self.assertIn(f"## routing ({3 if reverse else 4})", index)
                    self.assertEqual(index.count("`MEM-001`"), 1 if reverse else 2)

    async def test_yaml_date_historical_layouts(self):
        for layout, count in (("dream", 3), ("manual", 3), ("migration", 4), ("malformed", 5), ("put", 3)):
            for marker in (None, f"## routing ({count})"):
                with self.subTest(layout=layout, marker=marker):
                    async with self.fresh() as case:
                        await case.historical(layout, marker)

    async def historical(self, layout, marker):
        if layout in ("dream", "manual", "put"):
            self.alias(1, "old", "legacy" if layout == "put" else "routing")
        expected = 3
        if layout == "dream":
            await self.reflections(marker, self.mixed(), 3)
        elif layout == "manual":
            self.stale(3, "other")
            await self.manual(marker)
        elif layout == "migration":
            for n, topic in ((1, "routing"), (2, "other")):
                path = self.stale(n, topic)
                path.write_text(path.read_text().replace(f"id: MEM-{n:03}", f"id: MEM-{3-n:03}"))
            self.note(3)
            self.alias(3, "old")
            self.store.root.rename(self.ws / "learnings")
            self.auto()
            payload = self.mixed()
            payload["learnings"].append(dict(payload["learnings"][0], slug="second", topic="routing"))
            await self.reflections(marker, payload, 4, ["MEM-001", "MEM-002"])
            self.assertFalse((self.ws / "learnings").exists())
        elif layout == "malformed":
            path = self.stale(1)
            self.alias(1, "old")
            path.write_text("missing frontmatter")
            self.stale(3)
            self.note(4)
            for n in (2, 4):
                self.alias(n, f"old-{n}")
            await self.manual(marker, malformed=True)
            expected = 5
        else:
            original = self.store.path_for("MEM-001", "note-1").read_bytes()
            await self.admitted(marker, "/agents/worker/memory/entries/LRN-001",
                                dict(slug="old", title="Changed", body="Edited", topic="routing"), "PUT")
            self.assertEqual(self.store.path_for("MEM-001", "note-1").read_bytes(), original)
            self.assertIn("Edited", self.store.path_for("LRN-001", "old").read_text())
            self.assertEqual([r["payload"]["id"] for r in self.db.get_audit_logs("AGENT-worker")
                              if r["action"] == "memory_updated"], ["MEM-001"])
        index = (self.store.root / "_index.md").read_text()
        self.assertIn(f"## routing ({expected})", index)
        self.assertEqual(index.split(f"## routing ({expected})")[1].split("\n## ")[0].count("- `MEM-"), expected)

    async def test_yaml_date_kb_path_admission(self):
        for candidate in (False, True):
            with self.subTest(candidate=candidate):
                async with self.fresh() as case:
                    store = KBStore(case.org.root / "kb")
                    store.root.mkdir(exist_ok=True)
                    path = store.path_for("legacy")
                    path.write_text(f"---\nslug: {D}\nrequested_slug: {D}\nsource_task: DRM-001\n"
                                    "title: Old\ntopic: retained\ntype: reference\n---\nOld\n")
                    original = path.read_bytes()
                    store.regenerate_index()
                    if candidate:
                        endpoint, payload = "/dreams/DRM-001/complete", case.mixed()
                        payload["kb_candidates"][0]["slug"] = D
                    else:
                        endpoint = "/kb"
                        payload = dict(agent="worker", slug=D, title="New", type="reference", topic="ci", body="Body")
                    await case.admitted("## retained", endpoint, payload, store=KBStore)
                    self.assertEqual(path.read_bytes(), original)
                    self.assertEqual(store.read_entry(D).title, "Shared" if candidate else "New")
                    index = (store.root / "_index.md").read_text()
                    self.assertIn("## retained\n\n- `2026-01-02` — Old", index)
                    self.assertEqual(index.count("`2026-01-02`"), 2)
                    if candidate:
                        await case.check_dream_publication(D)
                        # Replay preparation after an install with the actual same-file receipt.
                        published = store.path_for(D).read_bytes()
                        entry = KBEntry(D, "Shared", "precedent", "new", "Candidate")
                        writes, replay = store.prepare_batch([entry], "worker", dream_id="DRM-001")
                        self.assertEqual([(w.reused, w.content) for w in writes], [(True, published)])
                        self.assertEqual(replay, index)
                        self.assertEqual(path.read_bytes(), original)

    async def test_yaml_date_kb_admission(self):
        for candidate in (False, True):
            with self.subTest(candidate=candidate):
                async with self.fresh() as case:
                    path = historical_kb(case.org.root / "kb")
                    original = path.read_bytes()
                    if candidate:
                        endpoint, payload, slug = "/dreams/DRM-001/complete", case.mixed(), "candidate"
                    else:
                        slug = "sibling"
                        endpoint = "/kb"
                        payload = dict(agent="worker", slug=slug, title="New", type="reference", topic="ci", body="Body")
                    await case.admitted(f"## {ISO}", endpoint, payload, store=KBStore)
                    self.assertEqual(path.read_bytes(), original)
                    self.assertEqual(sorted(p.stem for p in path.parent.glob("*.md")), sorted(["_index", "dated", slug]))
                    index = (path.parent / "_index.md").read_text()
                    self.assertIn(f"## {ISO}\n\n- `dated` — {D}", index)
                    self.assertEqual(index.count(f"`{slug}`"), 1)
                    if candidate:
                        await case.check_dream_publication(slug)

    async def check_dream_publication(self, slug):
        row, = self.db.list_dream_kb_candidates(dream_id="DRM-001")
        self.assertEqual((row.status, row.slug, row.promoted_kb_slug), ("promoted", slug, slug))
        store = KBStore(self.org.root / "kb")
        entry = store.read_entry(slug)
        self.assertEqual((entry.source_task, entry.requested_slug, entry.authored_by, entry.type),
                         ("DRM-001", slug, "worker", "precedent"))
        self.assertEqual([(s.source_task, s.requested_slug) for s in store.list_entries()
                          if s.title == "Shared"], [("DRM-001", slug)])
        event, = self.db.get_audit_logs("kb:" + slug)
        self.assertEqual(event["action"], "kb_published")
        self.assertEqual(event["payload"]["candidate_id"], row.id)
        self.assertEqual(event["payload"]["revision_sha256"],
                         hashlib.sha256(store.path_for(slug).read_bytes()).hexdigest())
        after = self.admission_state()
        response = await self.client.post(f"{self.api}/dreams/candidates/{row.id}/accept")
        self.assertEqual(response.status_code, 410)
        self.assertEqual(after, self.admission_state())

    async def test_compound(self):
        from scripts.test_agent_retirement import rows
        from scripts.test_org_secrets import store_for, operation
        for n in range(3, 7):
            self.note(n)
        batch = [self.proposal(n) for n in range(1, 7)]
        secrets = store_for(self.org.root)
        marker = "synthetic-blocked-value"
        secrets.mutate("create", "SYNTH_NAME", marker, operation())
        cases = [("proposal_limit", batch), ("org_secret_content_refused", [batch[0], batch[1] | dict(body=marker)])]
        for code, field, value in [
            ("invalid_revision", "revision", None), ("invalid_revision", "revision", "old"),
            ("invalid_target", "target_id", None), ("unknown_target", "target_id", "MEM-999"),
            ("invalid_kind", "kind", "publish"), ("invalid_body", "body", None),
            ("invalid_revision", "replacement_revision", None),
            *(("invalid_evidence", "evidence", v) for v in (None, [], [" "], ["TASK-2"], ["TASK-3"], ["TASK-999"]))]:
            last = self.proposal(3, "supersede") if field == "replacement_revision" else batch[1].copy()
            if value is None:
                last.pop(field)
            else:
                last[field] = value
            cases.append((code, [batch[0], last]))
        before = self.snapshot()
        for code, items in cases:
            r = await self.complete(items, mixed=True, status=409 if code.startswith("org_secret") else 422)
            self.assertEqual(r.json()["detail"]["code"], code)
            self.assertTrue(marker not in r.text and before == self.snapshot())
        invalid = self.mixed()
        invalid["memory_proposals"] = batch[:5]
        invalid["learnings"][0]["slug"] = "bad slug"
        r = await self.client.post(self.api + "/dreams/DRM-001/complete", json=invalid)
        self.assertEqual(r.status_code, 422)
        self.assertEqual(r.json()["detail"]["code"], "invalid_slug")
        self.assertTrue(before == self.snapshot())
        for value in ("Extra", "## new (1)"):
            secrets.mutate("replace", "SYNTH_NAME", value, operation())
            r = await self.complete(batch[:5], mixed=True, status=409)
            self.assertEqual(r.json()["detail"]["code"], "org_secret_content_refused")
            self.assertTrue(before == self.snapshot())
        secrets.mutate("replace", "SYNTH_NAME", marker, operation())
        await self.complete(batch[:5], mixed=True)
        self.assertEqual(len((await self.review())["proposals"]), 5)
        self.assertEqual([p["revision"] for p in batch], [self.revision(n) for n in range(1, 7)])
        self.assertEqual([len(rows(self.org, t)) for t in ("threads", "thread_messages", "dream_kb_candidates")], [1, 1, 1])
        self.assertEqual(self.db.get_dream("DRM-001").new_learnings_count, 1)
        self.assertEqual(len(list(self.store.root.glob("MEM-*.md"))), 7)
        after = self.snapshot()
        await self.complete(batch[:5], mixed=True, status=400)
        self.assertTrue(after == self.snapshot())


    def publication_snapshot(self):
        from scripts.test_org_secrets import publication_state
        return publication_state(self.org)

    @staticmethod
    def candidate(slug: str = "oak", **changes: object) -> dict:
        return dict(dict(slug=slug, title=slug.title() + " guide", topic="ops",
                         rationale="Why" + slug, body_markdown=slug.title() + "Body\n"), **changes)

    async def add(self, slug: str, **changes: object) -> bytes:
        r = await self.client.post(self.api + "/kb", json=dict(dict(slug=slug, agent="worker",
            title="Existing", topic="ops", type="reference", body="Seed\n", force_new_sibling=True), **changes))
        self.assertEqual(r.status_code, 200)
        return (self.org.root / "kb" / (slug + ".md")).read_bytes()

    def index(self) -> None:
        root = self.org.root / "kb"
        groups = {}
        for path in root.glob("*.md"):
            if path.name != "_index.md":
                fm = yaml.safe_load(path.read_bytes().split(b"\n---\n", 1)[0])
                groups.setdefault(fm["topic"], {})[path.stem] = fm["title"]
        expected = "# Knowledge Base Index\n"
        for topic, entries in sorted(groups.items()):
            expected += "\n## " + topic + "\n\n"
            expected += "".join(f"- `{name}` — {title}\n"
                                for name, title in sorted(entries.items()))
        self.assertTrue((root / "_index.md").read_bytes() == expected.encode())

    async def published(self, did: str, requested: list, actual: list, owner: str = "worker") -> None:
        dream = self.db.get_dream(did)
        self.assertEqual(dream.summary, "Quiet")
        self.assertEqual((dream.status, dream.kb_candidate_count), (DreamStatus.COMPLETED, len(actual)))
        self.assertIsNotNone(dream.ended_at)
        self.assertIn(f"kb_candidate_count: {len(actual)}", Path(dream.transcript_path).read_text())
        audit = [r["payload"] for r in self.db.get_audit_logs(did) if r["action"] == "dream_completed"]
        self.assertEqual(audit, [dict(new_learnings_count=dream.new_learnings_count,
            kb_candidate_count=len(actual), founder_thread_id=dream.founder_thread_id)])
        rows = [c for c in self.db.list_dream_kb_candidates(dream_id=did) if c.status != "rejected"]
        rows.sort(key=lambda c: c.id)
        self.assertEqual([c.promoted_kb_slug for c in rows], actual)
        listing = (await self.client.get(self.api + "/kb")).json()["entries"]
        for c, fields, slug in zip(rows, requested, actual, strict=True):
            self.assertEqual((c.status, c.agent_name), ("promoted", owner))
            self.assertEqual({k: getattr(c, k) for k in fields}, fields)
            raw = (self.org.root / "kb" / (slug + ".md")).read_bytes()
            header, content = raw.split(b"\n---\n\n", 1)
            self.assertEqual(content, fields["body_markdown"].encode())
            fm = yaml.safe_load(header)
            self.assertEqual((fm["slug"], fm["type"], fm["source_task"], fm.get("tags", [])),
                             (slug, "precedent", did, []))
            for stamp in ("authored", "updated"):
                self.assertEqual(fm[stamp + "_by"], owner)
                self.assertTrue(fm[stamp + "_at"].endswith("Z"))
            self.assertTrue(all(x.encode() not in raw for x in (self.private, fields["rationale"])))
            entry = (await self.client.get(self.api + "/kb/" + slug)).json()
            self.assertEqual((entry["title"], entry["topic"], entry["body"]),
                             (fields["title"], fields["topic"], fields["body_markdown"]))
            self.assertIn(slug, [e["slug"] for e in listing])
            hits = (await self.client.get(self.api + "/kb/search",
                    params={"q": fields["body_markdown"].strip()[-24:], "limit": 100})).json()["hits"]
            self.assertIn(slug, [h["slug"] for h in hits])
            events = self.db.get_audit_logs("kb:" + slug)
            self.assertEqual([(e["action"], e["agent"], e["payload"]) for e in events], [
                ("kb_published", owner, dict(v=1, source="dream", actor_id=owner, author_id=owner,
                    requested_slug=fields["slug"], slug=slug, dream_id=did, candidate_id=c.id,
                    revision_sha256=hashlib.sha256(raw).hexdigest()))])
        if actual:
            self.index()

    async def submit(self, did: str, names: list, targets: list, **extra: object) -> None:
        items = [self.candidate(n) if isinstance(n, str) else n for n in names]
        with patch.object(os, "replace", wraps=os.replace) as replace_file:
            r = await self.client.post(f"{self.api}/dreams/{did}/complete",
                                       json=dict(summary="Quiet", kb_candidates=items, **extra))
        self.assertEqual(sum(Path(call.args[1]) == self.org.root / "kb/_index.md"
                             for call in replace_file.call_args_list), int(bool(items)))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json(), dict(dream_id=did, status="completed",
                                        founder_thread_id=self.db.get_dream(did).founder_thread_id))
        await self.published(did, items, targets)

    async def test_mixed_dream_publishes_two(self) -> None:
        await self.mixed_publication(via_cli=True)

    async def test_mixed_dream_publishes_two_http(self) -> None:
        await self.mixed_publication(via_cli=False)

    async def mixed_publication(self, *, via_cli: bool) -> None:
        from scripts.test_agent_retirement import files, rows, fixture
        from scripts.test_org_secrets import publication_state
        beta, _ = await self.enterAsyncContext(fixture(self.tmp / "beta", slug="beta"))
        isolated = publication_state(beta)
        self.db.insert_audit_log("kb:old", "worker", "historical", {"stamp": "preserve"})
        history = rows(self.org, "audit_log")
        items = [self.candidate(), self.candidate("pine", body_markdown="---\ntype: ruling\n---\nPineBody\n")]
        self.db.execute("CREATE TEMP TRIGGER no_pending BEFORE INSERT ON dream_kb_candidates "
                        "WHEN NEW.status!='promoted' BEGIN SELECT RAISE(ABORT,'pending'); END")
        for n in (101, 102):
            did = f"DREAM-{n}"
            self.dream(did)
            payload = dict(self.mixed(), kb_candidates=items, memory_proposals=[self.proposal()])
            payload["learnings"][0]["slug"] += str(n)
            before = self.revision(1)
            if via_cli and n == 101:
                candidates = []
                for item in items:
                    target = self.tmp / item["slug"]
                    local = dict(item, body_path=str(target))
                    target.write_text(local.pop("body_markdown"))
                    candidates.append(local)
                data = self.tmp / "d.json"
                data.write_text(json.dumps(dict(payload, kb_candidates=candidates)))
                await self.cli("dreams", "complete", "--dream-id", did, "--from-file", str(data))
                self.assertEqual(json.loads(self.responses[0].request.content), payload)
            else:
                r = await self.client.post(f"{self.api}/dreams/{did}/complete", json=payload)
                self.assertEqual(r.status_code, 200)
            response = self.responses[0] if via_cli and n == 101 else r
            self.assertEqual(response.json(), dict(dream_id=did, status="completed",
                             founder_thread_id=self.db.get_dream(did).founder_thread_id))
            await self.published(did, items, ["oak", "pine"] if n == 101 else ["oak-2", "pine-2"])
            self.assertTrue(rows(self.org, "audit_log")[:len(history)] == history)
            self.assertTrue(isolated == publication_state(beta))
            self.assertEqual(before, self.revision(1))
            self.assertEqual(len(list(self.store.root.glob("MEM-*.md"))), n-98)
            self.assertIn("Fresh", (self.store.root / "_index.md").read_text())
            self.assertEqual(len((await self.review())["proposals"]), 1)
            self.assertTrue((self.ws / ".memory-proposals" / (did + ".json")).is_file())
            await self.review(sid="other-session", status=403)
            thread = self.db.get_dream(did).founder_thread_id
            self.assertEqual(len(rows(self.org, "thread_messages")), n-100)
            start, sent = self.db.get_audit_logs(thread)
            self.assertEqual((start["action"], sent["action"]), ("thread_started", "thread_message_sent"))
            self.assertEqual(self.db.get_audit_logs(did)[0]["action"], "dream_founder_thread_created")
            self.assertEqual(start["payload"], dict(subject="Review", initial_recipients=["@founder"],
                forwarded_from_id=None, composed_by="worker", composed_from_task_id=None, composed_from_dream_id=did))
            self.assertEqual(sent["payload"], dict(seq=1, kind="message"))
            self.assertEqual(self.db.get_audit_logs(did)[0]["payload"], dict(founder_thread_id=thread))
            state = self.publication_snapshot()
            replay = await self.client.post(f"{self.api}/dreams/{did}/complete", json=payload)
            self.assertEqual((replay.status_code, replay.json()["detail"]["code"]), (400, "dream_not_running"))
            self.assertTrue(state == self.publication_snapshot())
            kb = files(self.org.root / "kb")
            await self.review("dismiss", did + ".1")
            self.assertTrue(kb == files(self.org.root / "kb"))
        await self.submit("DRM-001", [], [])
        self.assertTrue(kb == files(self.org.root / "kb"))

    async def agent_changes(self) -> list:
        path = self.tmp / "entry.md"
        def write(slug: str, title: str, tags: list, body: str) -> None:
            path.write_text("---\n" + yaml.safe_dump(dict(slug=slug, title=title, topic="ops",
                tags=tags, type="reference")) + "---\n\n" + body)
        async def add(*options: str, code: str = "") -> None:
            before = self.publication_snapshot()
            await self.cli("kb", "add", "--agent", "worker", "--from-file", str(path), *options,
                           status=409 if code else 200)
            if code:
                self.assertTrue(before == self.publication_snapshot())
                expected = {"code": code}
                if code == "near_duplicate":
                    expected["suggestion"] = "update"
                self.assertEqual(self.responses[0].json()["detail"], expected)
            self.index()
        root = self.org.root / "kb"
        tags = ["red", "blue"]
        write("oak", "Oak guide", tags, "OakBody\n")
        await add()
        original = (root / "oak.md").read_bytes()
        write("oak", "Changed", [], "Changed\n")
        await add(code="slug_exists")
        await add("--force-new-sibling", code="slug_exists")
        write("elm", "  OAK GUIDE  ", [], "Elm\n")
        await add(code="near_duplicate")
        write("elm", "XYZ", tags, "Elm\n")
        await add(code="near_duplicate")
        await add("--force-new-sibling")
        self.assertEqual((root / "oak.md").read_bytes(), original)
        write("oak", "Changed", [], "Changed\n")
        await self.cli("kb", "update", "oak", "--agent", "peer", "--from-file", str(path))
        entry = (await self.client.get(self.api + "/kb/oak")).json()
        self.assertEqual((entry["authored_by"], entry["updated_by"], entry["title"], entry["body"]),
                         ("worker", "peer", "Changed", "Changed\n"))
        self.assertEqual(entry["authored_at"], yaml.safe_load(original.split(b"\n---\n")[0])["authored_at"])
        self.index()
        self.assertFalse(self.db.list_dream_kb_candidates())
        return [original, (root / "elm.md").read_bytes(), (root / "oak.md").read_bytes()]

    async def test_agent_add_conflicts_and_explicit_update(self) -> None:
        await self.agent_changes()
        before = self.publication_snapshot()
        r = await self.client.post(self.api + "/kb/oak", json=dict(agent="peer", slug="elm",
            topic="ops", type="reference", title="Mismatch", body="Other"))
        self.assertEqual((r.status_code, r.json()["detail"]["code"]), (400, "slug_mismatch"))
        self.assertTrue(before == self.publication_snapshot())

    async def test_writer_bytes_validation_and_audits(self) -> None:
        a, b, c = [hashlib.sha256(raw).hexdigest() for raw in await self.agent_changes()]
        for slug, digest in (("oak", a), ("elm", b)):
            logs = self.db.get_audit_logs("kb:" + slug)
            self.assertEqual(len(logs), 2 if slug == "oak" else 1)
            self.assertEqual(logs[0]["payload"], dict(v=1, source="agent", actor_id="worker",
                author_id="worker", slug=slug, requested_slug=slug, dream_id=None, candidate_id=None,
                revision_sha256=digest))
        update = self.db.get_audit_logs("kb:oak")[1]
        self.assertEqual((update["action"], update["agent"], update["payload"]), ("kb_updated", "peer",
            dict(v=1, source="agent", actor_id="peer", slug="oak", before_sha256=a, revision_sha256=c)))
        valid = "界"*10922 + "x\n"
        await self.add("full", body=valid)
        for key, value, code in (("body", "x"+valid, "entry_too_large"), ("slug","bad name","invalid_slug"),
                ("slug","a"*65,"invalid_slug"), ("title","","missing_frontmatter"),
                ("supersedes","absent","invalid_supersedes")):
            data = dict(slug="second", title="Second", type="reference", body="test",
                        topic="ops", agent="worker", force_new_sibling=True)
            data[key] = value
            cases = [("/kb", data)]
            if key != "supersedes":
                second = self.candidate("second")
                second["body_markdown" if key == "body" else key] = value
                cases.append(("/dreams/DRM-001/complete", dict(self.mixed(), kb_candidates=[self.candidate(), second])))
            for endpoint, data in cases:
                before = self.publication_snapshot()
                r = await self.client.post(self.api + endpoint, json=data)
                self.assertEqual((r.status_code, r.json()["detail"]["code"]), (413 if key == "body" else 400, code))
                self.assertTrue(before == self.publication_snapshot())
        await self.submit("DRM-001", [self.candidate("a"*64, body_markdown=valid)], ["a"*64])

    async def test_dream_rejects_trailing_lf_before_allocation(self) -> None:
        await self.add("oak")
        payload = dict(self.mixed(), memory_proposals=[self.proposal()],
                       kb_candidates=[self.candidate("pine"), self.candidate() | {"slug": "oak\n"}])
        before = self.publication_snapshot()
        response = await self.client.post(self.api + "/dreams/DRM-001/complete", json=payload)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["detail"]["code"], "invalid_slug")
        self.assertTrue(before == self.publication_snapshot())

    async def test_kb_exact_legacy_slug_lookup_and_delete(self) -> None:
        original = await self.add("oak")
        root = self.org.root / "kb"
        legacy = root / "oak\n.md"
        raw = b'---\nslug: "oak\\n"\ntitle: Legacy\ntype: reference\ntopic: ops\n---\n\nOld\n'
        legacy.write_bytes(raw)
        url = self.api + "/kb/oak%0A"
        params = dict(agent="manager", as_founder=True, confirm=True)
        entry = dict(slug="oak\n", title="New", type="reference", topic="ops", body="New\n", agent="worker")
        for path in (self.api + "/kb", url):
            response = await self.client.post(path, json=entry)
            self.assertEqual((response.status_code, response.json()["detail"]["code"]), (400, "invalid_slug"))
        for path, slug, body in ((url, "oak\n", "Old\n"), (self.api + "/kb/oak", "oak", "Seed\n")):
            response = await self.client.get(path)
            self.assertEqual(response.status_code, 200)
            self.assertEqual((response.json()["slug"], response.json()["body"]), (slug, body))
        self.assertEqual(legacy.read_bytes(), raw)
        deleted = await self.client.delete(url, params=params)
        self.assertEqual(deleted.status_code, 200)
        self.assertEqual(deleted.json()["slug"], "oak\n")
        self.assertFalse(legacy.exists())
        for path, expected in ((url, 404), (self.api + "/kb/bad%20slug", 400)):
            for response in (await self.client.get(path), await self.client.delete(path, params=params)):
                self.assertEqual(response.status_code, expected)
        self.index()
        legacy.symlink_to("oak.md")
        self.assertEqual((await self.client.get(url)).status_code, 404)
        self.assertEqual((await self.client.delete(url, params=params)).status_code, 404)
        self.assertTrue(legacy.is_symlink())
        self.assertEqual((root / "oak.md").read_bytes(), original)

    async def test_kb_update_allocated_hyphen_slug(self) -> None:
        original = await self.add("oak--")
        await self.submit("DRM-001", ["oak--"], ["oak---2"])
        root = self.org.root / "kb"
        target = root / "oak---2.md"
        before = target.read_bytes()
        path = self.tmp / "edit.md"
        path.write_text("---\nslug: oak---2\ntitle: Oak---edited\ntype: precedent\ntopic: ops\n"
                        "source_task: DRM-001\n---\n\nUpdated\n---\nBody\n")
        await self.cli("kb", "update", "oak---2", "--agent", "peer", "--from-file", str(path))
        entry = (await self.client.get(self.api + "/kb/oak---2")).json()
        self.assertEqual((entry["title"], entry["body"], entry["authored_by"], entry["updated_by"]),
                         ("Oak---edited", "Updated\n---\nBody\n", "worker", "peer"))
        self.assertEqual((root / "oak--.md").read_bytes(), original)
        self.index()
        published, updated = self.db.get_audit_logs("kb:oak---2")
        digest = hashlib.sha256(before).hexdigest()
        self.assertEqual(published["payload"]["revision_sha256"], digest)
        self.assertEqual((updated["action"], updated["agent"], updated["payload"]), ("kb_updated", "peer",
            dict(v=1, source="agent", actor_id="peer", slug="oak---2", before_sha256=digest,
                 revision_sha256=hashlib.sha256(target.read_bytes()).hexdigest())))

    async def test_allocates_lowest_free_names(self) -> None:
        stem = "a"*62
        long = stem+"aa"
        originals = {slug: await self.add(slug, title="Oak guide")
                     for slug in ("oak", "oak-2", "oak-4", long, stem+"bb")}
        await self.submit("DRM-001", ["oak", self.candidate("oak-3", title="Oak guide")], ["oak-3", "oak-3-2"])
        self.dream("DRM-002")
        await self.submit("DRM-002", ["oak", "search", "stats", "reindex", long, stem+"bb"],
                          ["oak-5", "search-2", "stats-2", "reindex-2", stem+"-2", stem+"-3"])
        for n in range(4, 10):
            await self.add(stem+"-"+str(n))
        self.dream("DRM-003")
        await self.submit("DRM-003", [long, "oak---branch"], ["a"*61+"-10", "oak---branch"])
        # Preserve legal trailing hyphens and leave archived slugs reserved.
        archive = self.org.root / "kb/.retired/fixture"
        archive.mkdir(parents=True)
        (archive / "ash.md").write_bytes(b"archived")
        await self.add("ash-2")
        await self.add("oak-")
        self.dream("DRM-004")
        await self.submit("DRM-004", ["ash", "oak-"], ["ash-3", "oak--2"])
        self.assertEqual((archive / "ash.md").read_bytes(), b"archived")
        self.assertIn("entries", (await self.client.get(self.api + "/kb/stats")).json())
        self.assertTrue((await self.client.post(self.api + "/kb/reindex")).json()["ok"])
        for slug, raw in originals.items():
            self.assertEqual((self.org.root / "kb" / (slug+".md")).read_bytes(), raw)


    async def test_review_tombstones_authenticated(self) -> None:
        from runtime.models import DreamKbCandidate
        await self.add("seed")
        for state in ("pending", "rejected", "promoted", "superseded"):
            self.db.insert_dream_kb_candidate(DreamKbCandidate(dream_id="DRM-001", agent_name="worker",
                status=state, **self.candidate(state)))
        before = self.publication_snapshot()
        for cid in [c.id for c in self.db.list_dream_kb_candidates()] + [9999]:
            for action in ("accept", "dismiss"):
                path = f"{self.api}/dreams/candidates/{cid}/{action}"
                for auth in (None, "Bearer invalid"):
                    request = self.client.build_request("POST", path)
                    del request.headers["authorization"]
                    if auth:
                        request.headers["authorization"] = auth
                    self.assertEqual((await self.client.send(request)).status_code, 401)
                    self.assertTrue(before == self.publication_snapshot())
                for _ in range(2):
                    r = await self.client.post(path)
                    self.assertEqual((r.status_code, r.json()), (410, {"detail":{"code":"kb_review_retired"}}))
                    self.assertTrue(before == self.publication_snapshot())

    async def test_history_61_dreams_no_actionable_pending(self) -> None:
        from runtime.models import DreamKbCandidate
        await self.add("oak-2")
        self.db.update_dream("DRM-001", status=DreamStatus.COMPLETED, kb_candidate_count=3)
        for n in range(1, 61):
            date = self.end - timedelta(days=n)
            self.db.insert_dream(DreamRecord(id=f"DREAM-{100+n}", agent_name="worker" if n != 30 else "other",
                local_date=date.date().isoformat(), scheduled_for=date, window_end=date,
                status=DreamStatus.COMPLETED, kb_candidate_count=3 if n == 60 else 0))
        for did in ("DRM-001", "DREAM-160"):
            for state in ("pending", "promoted", "rejected"):
                self.db.insert_dream_kb_candidate(DreamKbCandidate(dream_id=did, agent_name="worker",
                    status=state, promoted_kb_slug="oak-2" if state=="promoted" else None, **self.candidate(state)))
        before = self.publication_snapshot()
        url = self.api + "/dreams"
        rows = (await self.client.get(url + "?limit=61&include_candidates=pending")).json()["dreams"]
        self.assertEqual([r["dream_id"] for r in rows], ["DRM-001"]+[f"DREAM-{100+i}" for i in range(1,61)])
        self.assertTrue(all(r["pending_kb_candidate_count"] == 0 and r["pending_kb_candidates"] == [] for r in rows))
        default_page = (await self.client.get(url)).json()["dreams"]
        self.assertEqual([r["dream_id"] for r in default_page], [r["dream_id"] for r in rows[:50]])
        self.assertTrue(all(r["pending_kb_candidate_count"] == 0 for r in default_page))
        self.assertEqual(len((await self.client.get(url + "?agent=other")).json()["dreams"]), 1)
        recent = json.loads(await self.cli("dreams","status"))["recent"]
        self.assertEqual([r["dream_id"] for r in recent], [r["dream_id"] for r in rows[:20]])
        self.assertEqual(recent[0]["kb_candidate_count"], 3)
        self.assertEqual(json.loads(await self.cli("dreams","list","--limit","61","--json")),
                         [{k:v for k,v in r.items() if k!="pending_kb_candidates"} for r in rows])
        for row in (rows[0], rows[-1]):
            self.assertEqual(row["kb_candidate_count"], 3)
            detail = json.loads(await self.cli("dreams","show",row["dream_id"],"--json"))
            by_status = {c["status"]: c for c in detail["kb_candidates"]}
            self.assertEqual({(c["id"], c["slug"], c["status"]) for c in detail["kb_candidates"]},
                             {(c.id, c.slug, c.status) for c in self.db.list_dream_kb_candidates(dream_id=row["dream_id"])})
            self.assertEqual(by_status["promoted"]["promoted_kb_slug"], "oak-2")
            self.assertEqual(by_status["pending"]["publication"], "historical_unpublished")
            self.assertIsNone(by_status["rejected"]["promoted_kb_slug"])
            self.assertNotIn("body_markdown", json.dumps(detail))
        self.assertTrue(before == self.publication_snapshot())

    async def test_kb_cutover_contract(self) -> None:
        from scripts.generate_openapi_snapshot import _summarize
        root = Path(__file__).resolve().parents[1] / "tests/contract"
        schema = _summarize((await self.client.get("/openapi.json")).json())
        self.assertTrue(schema == json.loads((root/"openapi.json").read_bytes()))
        routes = json.loads((root/"route-classification.json").read_bytes())
        for action in ("accept", "dismiss"):
            path = "/api/v1/orgs/{slug}/dreams/candidates/{candidate_id}/" + action
            self.assertEqual(routes["included"].count("POST "+path), 1)
            self.assertIn("410", schema["paths"][path]["POST"]["responses"])
            self.assertNotIn("200", schema["paths"][path]["POST"]["responses"])
        self.assertIn(["include_candidates", "query"],schema["paths"]["/api/v1/orgs/{slug}/dreams"]["GET"]["params"])

    async def test_kb_audit_scope_roundtrip(self) -> None:
        end = datetime.now(timezone.utc) + timedelta(minutes=5)
        before = self.db.dream_activity({"worker"}, end)
        await self.agent_changes()
        await self.add("task-001")
        self.assertEqual(self.db.dream_activity({"worker"}, end), before)
        await self.submit("DRM-001", ["oak"], ["oak-2"], founder_thread=self.mixed()["founder_thread"])
        for scope in ("TASK-1","AGENT-worker","artifact:oak","config:working_hours"):
            self.db.insert_audit_log(scope,"worker","control")
        for filters in ({}, {"action":"kb_published"}, {"agent":"peer"}, {"task_id":"kb:oak"},
                        {"task_id":"kb:oak","action":"kb_published","agent":"worker"},
                        {"task_id":"oak"}, {"task_id":"TASK-001"}):
            expected = [r["id"] for r in self.db.execute("SELECT * FROM audit_log ORDER BY id").fetchall()
                        if all(r[k]==v for k,v in filters.items())]
            seen = []
            cursor = None
            while True:
                params = dict(filters, limit=2, include_thread_origin=True)
                if cursor:
                    params["cursor"] = cursor
                result = (await self.client.get(self.api+"/audit",params=params)).json()
                for row in result["entries"]:
                    self.assertNotIn(row["id"], seen)
                    seen.append(row["id"])
                    self.assertEqual(row.get("_thread_dream_id"),"DRM-001" if row["task_id"].startswith("THR-") else None)
                cursor = result.get("next_cursor")
                if not cursor:
                    break
            self.assertEqual(sorted(seen), expected)
            if filters == {"task_id":"kb:oak"}:
                result = json.loads(await self.cli("audit","kb:oak","--all-pages","--limit","2","--json"))
                self.assertEqual([r["id"] for r in result], expected)
                self.assertEqual(len(expected), 2)

    async def test_two_dreams_race_agent_add(self) -> None:
        from runtime.infrastructure.kb_store import KBStore
        from scripts.test_agent_retirement import fixture
        async with fixture(self.tmp/"other-org", slug="beta") as (beta, client):
            for n, agent_first in enumerate((True, False)):
                name = ("oak","pine")[n]
                first, second = f"DREAM-{101+n}", f"DREAM-{201+n}"
                self.dream(first)
                self.dream(second, owner="other")
                entered, release = threading.Event(), threading.Event()
                write = KBStore._atomic_write
                def hold(store: KBStore, path: Path, content: str, **kwargs) -> None:
                    if store.root == self.org.root/"kb" and path.stem == name:
                        entered.set()
                        self.assertTrue(release.wait(6))
                    write(store, path, content, **kwargs)
                direct = dict(agent="worker", slug=name, title=name+" starter",
                              type="reference", topic="ops", body="Agent\n", force_new_sibling=True)
                requests = [("/kb", direct)] + [(f"/dreams/{did}/complete", dict(summary="Quiet",
                    kb_candidates=[self.candidate(name, body_markdown=did+"\n")])) for did in (first, second)]
                order = [0,1,2] if agent_first else [1,0,2]
                jobs = []
                with patch.object(KBStore,"_atomic_write",hold):
                    try:
                        for i in order:
                            endpoint, data = requests[i]
                            jobs.append(asyncio.create_task(self.client.post(self.api+endpoint,json=data)))
                            if len(jobs)==1:
                                self.assertTrue(await asyncio.to_thread(entered.wait,3))
                                self.assertTrue(self.org.db_lock.locked() and self.org.kb_lock.locked())
                            await asyncio.sleep(0)
                        self.assertEqual((await client.post("/api/v1/orgs/beta/kb", json=direct)).status_code,200)
                        self.assertTrue((beta.root/"kb"/(name+".md")).exists())
                    finally:
                        release.set()
                        results = await asyncio.wait_for(asyncio.gather(*jobs),10)
                self.assertEqual([r.status_code for r in results],[200,200 if agent_first else 409,200])
                if not agent_first:
                    self.assertEqual(results[1].json()["detail"]["code"],"slug_exists")
                events = self.db.get_audit_logs_by_action("kb_published")
                winners = [e for e in events if e["task_id"].split(":")[1].startswith(name)]
                self.assertEqual([e["payload"]["dream_id"] for e in winners],
                                 ([None] if agent_first else []) + [first, second])
                if agent_first:
                    self.assertTrue((self.org.root / "kb" / (name + ".md")).read_bytes().endswith(b"Agent\n"))
                for i, actual in zip((1,2), ([name+"-2",name+"-3"] if agent_first else [name,name+"-2"])):
                    await self.published((first, second)[i-1],requests[i][1]["kb_candidates"],[actual],
                                         "worker" if i==1 else "other")

    def completion_state(self) -> tuple:
        from contextlib import closing
        with closing(sqlite3.connect(self.db.db_path)) as c:
            c.execute("BEGIN")
            return (c.execute("SELECT status FROM dreams").fetchone()[0],
                    c.execute("SELECT count(*) FROM dream_kb_candidates").fetchone()[0],
                    c.execute("SELECT count(*) FROM audit_log WHERE action LIKE 'kb_%' OR action LIKE 'dream_%'").fetchone()[0])

    async def test_completion_commits_provenance_once(self) -> None:
        payload = dict(self.mixed(), kb_candidates=[self.candidate(),self.candidate("pine")])
        url = self.api+"/dreams/DRM-001/complete"
        initial = self.completion_state()
        for table, condition in (("dream_kb_candidates","NEW.slug='pine'"),
                ("audit_log","NEW.action='kb_published' AND NEW.task_id='kb:pine'"),
                ("audit_log","NEW.action='dream_completed'"), ("audit_log","NEW.action='dream_founder_thread_created'")):
            self.db.execute(f"CREATE TEMP TRIGGER refuse BEFORE INSERT ON {table} WHEN {condition} "
                            "BEGIN SELECT RAISE(ABORT,'synthetic'); END")
            try:
                with self.assertRaisesRegex(sqlite3.IntegrityError, "synthetic"):
                    await self.client.post(url,json=payload)
            finally:
                self.db.execute("DROP TRIGGER refuse")
            self.assertEqual(self.completion_state(),initial)
            self.assertTrue((self.org.root/"kb/pine.md").exists())
            payload["learnings"] = []
        # A same-ID retry after rollback must reuse the exact installed files.
        original_files = {p.name: (p.stat().st_mtime_ns, p.read_bytes()) for p in
                          (self.org.root / "kb").glob("[op]*.md")}
        self.assertEqual((await self.client.post(url, json=payload)).status_code, 200)
        await self.published("DRM-001", payload["kb_candidates"], ["oak", "pine"])
        self.assertTrue(original_files == {p.name: (p.stat().st_mtime_ns, p.read_bytes()) for p in
                                          (self.org.root / "kb").glob("[op]*.md")})
        for path, action in (("/kb","kb_published"),("/kb/new","kb_updated")):
            previous = self.db.get_audit_logs("kb:new")
            self.db.execute(f"CREATE TEMP TRIGGER refuse BEFORE INSERT ON audit_log WHEN NEW.action='{action}' "
                            "BEGIN SELECT RAISE(ABORT,'synthetic'); END")
            with self.assertRaisesRegex(sqlite3.IntegrityError, "synthetic"):
                await self.client.post(self.api+path,json=dict(agent="worker",slug="new",title="Other",
                    type="reference",topic="ops",body="Text",force_new_sibling=True))
            self.db.execute("DROP TRIGGER refuse")
            self.assertEqual(self.db.get_audit_logs("kb:new"), previous)
            if path=="/kb" and not (self.org.root/"kb/new.md").exists():
                await self.add("new")


    async def test_dream_executor_settlement_during_publication(self) -> None:
        from runtime.daemon import dream_runner
        from runtime.infrastructure.kb_store import KBStore
        from runtime.orchestrator.host_supervisor import build_default_host_supervisor
        from runtime.platform.passthrough_backend import PassthroughBackend
        from runtime.platform.session_backend import BackendPrepareError, LaunchSpec

        loop = asyncio.get_running_loop()
        install = KBStore.install
        acquire = self.org.db_lock.acquire
        for n, (error, status, action, supervised) in enumerate((
            ("timed out", DreamStatus.TIMEOUT, "dream_timeout", False),
            ("executor failed", DreamStatus.FAILED, "dream_failed", False),
            ("", DreamStatus.FAILED, "dream_failed", False),
            ("session prepare_failure before launch", DreamStatus.FAILED, "dream_failed", True),
        )):
            result = SimpleNamespace(success=not error, error=error, session_id="synthetic")
            timings = ("late", "installing", "completed") if supervised else ("late", "installing")
            for i, timing in enumerate(timings):
                callback_first = timing != "late"
                with self.subTest(reason="supervisor" if supervised else error or "no_callback", timing=timing):
                    did = f"DREAM-{101 + 3*n + i}"
                    item = self.candidate(f"oak-{n}-{i}")
                    payload = dict(summary="Quiet", kb_candidates=[item], memory_proposals=[self.proposal()])
                    self.dream(did, status=DreamStatus.PENDING)
                    url = f"{self.api}/dreams/{did}/complete"
                    installed, release = threading.Event(), threading.Event()
                    callbacks = []

                    def pause(store, writes, index):
                        install(store, writes, index)
                        if timing == "installing":
                            installed.set()
                            self.assertTrue(release.wait(8))

                    def execute(**kwargs):
                        if callback_first:
                            callbacks.append(asyncio.run_coroutine_threadsafe(
                                self.client.post(url, json=payload), loop))
                            if timing == "completed":
                                callbacks[0].result(8)
                            else:
                                self.assertTrue(installed.wait(8))
                            if supervised:
                                raise OSError("synthetic executor failure after callback submission")
                        return result

                    async def contend():
                        # Release the installed callback when settlement queues behind it.
                        if installed.is_set():
                            release.set()
                        return await acquire()

                    executor = SimpleNamespace(run=Mock(side_effect=execute),
                        build_launch_spec=lambda **kw: LaunchSpec(argv=("synthetic",)))
                    host = None
                    if supervised:
                        backend = PassthroughBackend()
                        if not callback_first:
                            backend.prepare = Mock(side_effect=BackendPrepareError("synthetic"))
                        host = build_default_host_supervisor(backend=backend, publisher=lambda receipt: None)
                    with patch.object(KBStore, "install", pause), patch.object(self.org.db_lock, "acquire", contend), \
                            patch.object(dream_runner, "resolve_managed_skills_index", return_value="SKILLS"):
                        try:
                            await dream_runner.run_dream(org_state=self.org, dream_id=did,
                                settings=self.org.settings, executor_factory=lambda *_: executor, host_supervisor=host)
                        finally:
                            release.set()
                        if supervised and not callback_first:
                            executor.run.assert_not_called()
                        if callback_first:
                            self.assertEqual(len(callbacks), 1)
                            response = await asyncio.wrap_future(callbacks[0])
                            self.assertEqual(response.status_code, 200)
                            await self.published(did, [item], [item["slug"]])
                            self.assertEqual(self.db.get_last_successful_dream("worker").id, did)
                            self.assertIn(did + ".1", [p["id"] for p in (await self.review())["proposals"]])
                        else:
                            dream = self.db.get_dream(did)
                            self.assertEqual((dream.status, dream.error), (status, error or "no_callback"))
                            before = self.publication_snapshot()
                            response = await self.client.post(url, json=payload)
                            self.assertEqual((response.status_code, response.json()["detail"]["code"]),
                                             (400, "dream_not_running"))
                            self.assertTrue(before == self.publication_snapshot())
                    terminal = [e["action"] for e in self.db.get_audit_logs(did)
                                if e["action"] in ("dream_completed", "dream_timeout", "dream_failed")]
                    self.assertEqual(terminal, ["dream_completed" if callback_first else action])

    async def test_completion_commits_after_cancellation(self) -> None:
        from runtime.infrastructure.kb_store import KBStore
        payload = dict(self.mixed(), kb_candidates=[self.candidate(), self.candidate("pine")])
        url = self.api + "/dreams/DRM-001/complete"

        initial = self.completion_state()
        entered, release = threading.Event(), threading.Event()
        write = KBStore._atomic_write
        def hold(store: KBStore, path: Path, content: str, **kwargs) -> None:
            if path.name=="_index.md":
                entered.set()
                self.assertTrue(release.wait(5))
            write(store,path,content,**kwargs)
        observations = []
        trace = []
        original = asyncio.to_thread
        async def observe(func, *args, **kwargs):
            if getattr(func, "__name__", "") != "finish_completion":
                return await original(func,*args,**kwargs)
            def record(sql: str) -> None:
                statement = sql.strip().upper()
                trace.append(statement)
                if statement.startswith("COMMIT") or statement.startswith("INSERT INTO AUDIT_LOG") and "KB:PINE" in statement:
                    observations.append(self.completion_state())
            def run() -> None:
                with self.db.observe_trace(record) as observer:
                    func(*args,**kwargs)
                    self.assertFalse(observer.failed)
            return await original(run)
        with patch.object(KBStore,"_atomic_write",hold), patch.object(asyncio,"to_thread",observe):
            task = asyncio.create_task(self.client.post(url,json=payload))
            try:
                self.assertTrue(await original(entered.wait,3))
                task.cancel()
            finally:
                release.set()
                with self.assertRaises(asyncio.CancelledError):
                    await task
        self.assertEqual(observations,[initial,initial])
        self.assertEqual(sum(s.startswith("BEGIN") for s in trace),1)
        self.assertEqual(sum(s.startswith("COMMIT") for s in trace),1)
        transaction = trace[next(i for i,s in enumerate(trace) if s.startswith("BEGIN")):
                            next(i for i,s in enumerate(trace) if s.startswith("COMMIT"))]
        self.assertEqual(sum(s.startswith("INSERT INTO DREAM_KB_CANDIDATES") for s in transaction), 2)
        self.assertEqual(sum(s.startswith("UPDATE DREAMS") for s in transaction), 1)
        for action, count in (("KB_PUBLISHED",2), ("DREAM_COMPLETED",1), ("DREAM_FOUNDER_THREAD_CREATED",1)):
            self.assertEqual(sum(s.startswith("INSERT INTO AUDIT_LOG") and action in s for s in transaction), count)
        await self.published("DRM-001",payload["kb_candidates"],["oak","pine"])
        self.assertFalse((self.org.root/"kb/oak-2.md").exists())
        self.assertEqual(len(self.db.get_audit_logs_by_action("thread_started")), 1)
        self.assertEqual(len(self.db.get_audit_logs_by_action("thread_message_sent")), 1)

    async def test_kb_install_recovery(self) -> None:
        from runtime.infrastructure.kb_store import KBStore
        write = KBStore._atomic_write
        root = self.org.root/"kb"
        data = dict(summary="Quiet",kb_candidates=[self.candidate(),self.candidate("pine")])
        url = self.api+"/dreams/DRM-001/complete"
        await self.add("oak")
        for changed in (False,True):
            def broken(store: KBStore, path: Path, content: str, **options) -> None:
                if path.name=="pine.md":
                    if changed:
                        (root/"oak-2.md").write_bytes((root/"oak-2.md").read_bytes()+b"Edited\n")
                    raise OSError("second file")
                write(store,path,content,**options)
            with patch.object(KBStore,"_atomic_write",broken),self.assertRaisesRegex(OSError,"second file"):
                await self.client.post(url,json=data)
            self.assertEqual((root/"oak-2.md").exists(),changed)
            self.assertEqual(self.db.get_dream("DRM-001").status,DreamStatus.RUNNING)
            self.assertFalse(self.db.list_dream_kb_candidates())
            self.assertFalse(self.db.get_audit_logs("kb:oak-2"))
        def index_fault(store: KBStore, path: Path, content: str, **options) -> None:
            if path.name=="_index.md":
                raise OSError("index")
            write(store,path,content,**options)
        with patch.object(KBStore,"_atomic_write",index_fault), self.assertLogs(level="WARNING"):
            self.assertEqual((await self.client.post(url,json=data)).status_code,200)
        self.assertTrue((root/"oak-2.md").read_bytes().endswith(b"Edited\n"))
        self.assertEqual((await self.client.post(self.api+"/kb/reindex")).status_code,200)
        await self.published("DRM-001",data["kb_candidates"],["oak-3","pine"])

    async def test_candidate_collision(self) -> None:
        from runtime.models import DreamKbCandidate
        from scripts.test_agent_retirement import rows
        for n, retry in enumerate(([], None), 1):
            did = f"DRM-{n:03}"
            with self.subTest(dream=did):
                payload = self.mixed()
                payload["learnings"][0]["slug"] = f"extra-{n}"
                candidate = payload["kb_candidates"][0]
                candidate["body_markdown"] += "\n"
                if n == 1:
                    await self.add("candidate")
                    payload["kb_candidates"].append(dict(candidate, body_markdown="Different"))
                else:
                    self.dream(did)
                    self.db.insert_dream_kb_candidate(DreamKbCandidate(
                        dream_id=did, agent_name="worker", status="rejected", **candidate))
                rejected = rows(self.org, "dream_kb_candidates")
                before = self.publication_snapshot()
                payload["memory_proposals"] = [self.proposal()]
                endpoint = f"{self.api}/dreams/{did}/complete"
                result = await self.client.post(endpoint, json=payload)
                self.assertEqual(result.status_code, 422, result.text)
                self.assertEqual(result.json()["detail"]["code"], "duplicate_candidate_slug")
                self.assertTrue(before == self.publication_snapshot())
                self.assertEqual(self.db.get_dream(did).status, DreamStatus.RUNNING)
                payload["kb_candidates"] = [dict(candidate, slug="pine" if n == 1 else "unique")]
                if retry is None:
                    del payload["memory_proposals"]
                else:
                    payload["memory_proposals"] = retry
                result = await self.client.post(endpoint, json=payload)
                self.assertEqual(result.status_code, 200, result.text)
                self.assertEqual(self.db.get_dream(did).status, DreamStatus.COMPLETED)
                self.assertEqual(len(rows(self.org, "threads")), n)
                self.assertEqual(len(self.db.list_dream_kb_candidates(dream_id=did)), n)
                self.assertEqual(len(list(self.store.root.glob("MEM-*.md"))), 2 + n)
                self.assertEqual((await self.review())["proposals"], [])
                await self.review("apply", did + ".1", status=404)

                self.assertTrue(rows(self.org, "dream_kb_candidates")[:len(rejected)] == rejected)
                await self.published(did, payload["kb_candidates"], ["pine" if n == 1 else "unique"])

    async def test_transcript_preflight(self) -> None:
        from scripts.test_agent_retirement import rows
        endpoint = self.api + "/dreams/DRM-001/complete"
        payload = dict(self.mixed(), memory_proposals=[self.proposal()])
        before = self.snapshot()
        payload["summary"] = "界" * 175000
        result = await self.client.post(endpoint, json=payload)
        self.assertEqual(result.status_code, 422)
        self.assertEqual(result.json()["detail"]["code"], "transcript_too_large")
        self.assertTrue(before == self.snapshot())
        self.assertFalse((self.ws / ".memory-proposals").exists())
        self.assertEqual(self.db.get_dream("DRM-001").status, DreamStatus.RUNNING)

        payload["summary"] = "Quiet"
        result = await self.client.post(endpoint, json=payload)
        self.assertEqual(result.status_code, 200, result.text)
        dream = self.db.get_dream("DRM-001")
        self.assertEqual(dream.status, DreamStatus.COMPLETED)
        self.assertIn(dream.founder_thread_id, Path(dream.transcript_path).read_text())
        for table in ("threads", "thread_messages", "dream_kb_candidates"):
            self.assertEqual(len(rows(self.org, table)), 1)
        self.assertEqual(len(list(self.store.root.glob("MEM-*.md"))), 3)
        self.assertEqual(len((await self.review())["proposals"]), 1)

    async def test_reflection_without_proposals(self) -> None:
        payload = self.mixed()
        payload["learnings"][0]["slug"] = "bad slug"
        before = self.snapshot()
        result = await self.client.post(self.api + "/dreams/DRM-001/complete", json=payload)
        self.assertEqual(result.status_code, 422)
        self.assertEqual(result.json()["detail"]["code"], "invalid_slug")
        self.assertTrue(before == self.snapshot())

    async def test_transcript_retry(self) -> None:
        from runtime.infrastructure.dream_store import DreamStore
        for n, retry in enumerate((None, []), 1):
            did = f"DRM-{n:03}"
            with self.subTest(retry=retry):
                if n > 1:
                    self.dream(did)
                with patch.object(DreamStore, "write_transcript", side_effect=OSError("transcript failed")):
                    with self.assertRaisesRegex(OSError, "transcript failed"):
                        await self.complete([self.proposal()], did)
                self.assertEqual(self.db.get_dream(did).status, DreamStatus.RUNNING)
                await self.review("show", did + ".1", status=404)
                await self.complete(retry, did)
                self.assertEqual(self.db.get_dream(did).status, DreamStatus.COMPLETED)
                self.assertNotIn(did + ".1", [p["id"] for p in (await self.review())["proposals"]])
                before = self.snapshot()
                await self.review("apply", did + ".1", status=404)
                self.assertTrue(before == self.snapshot())

    async def test_legacy_completion(self):
        # Raw captures from cbd2ab91 with a fixed memory clock and fresh IDs.
        from scripts.test_agent_retirement import rows
        with patch("runtime.org_secrets.content.datetime", wraps=datetime) as clock:
            clock.now.return_value = self.end
            response = await self.complete([], mixed=True)
        self.assertFalse((self.ws / ".memory-proposals").exists())
        self.assertEqual(response.content,
            b'{"dream_id":"DRM-001","status":"completed","founder_thread_id":"THR-001"}')
        for path, expected in (
            (self.org.root / "dreams/DRM-001.md", "71029c0d73f5817c994f1cfb60c25712e9f2ab7735f38072bfc0dbc3515e8aad"),
            (self.store.root / "MEM-003-extra.md", "3065f1e252d83c2cf8d5a4ef1901b30e74352b1244336498a95773742e567013"),
            (self.store.root / "_index.md", "ab00e986daf95f8250c7b08c1106b8adce3e01d68c3de696895157e3904a8878"),
        ):
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), expected)
        self.assertEqual([len(rows(self.org, t)) for t in ("threads", "thread_messages", "dream_kb_candidates")], [1, 1, 1])
        dream = self.db.get_dream("DRM-001")
        self.assertEqual((dream.new_learnings_count, dream.kb_candidate_count), (1, 1))
        self.assertEqual([r["action"] for r in self.db.get_audit_logs("DRM-001")],
                         ["dream_founder_thread_created", "dream_completed"])

    async def test_legacy_preflight(self) -> None:
        await self.check_legacy_preflight("MEM")

    async def test_lrn_preflight(self) -> None:
        await self.check_legacy_preflight("LRN")

    async def check_legacy_preflight(self, prefix: str) -> None:
        from scripts.test_agent_retirement import rows

        p = self.proposal()
        legacy = self.ws / "learnings"
        self.store.root.rename(legacy)
        if prefix == "LRN":
            for source in legacy.glob("MEM-*.md"):
                source.write_text(source.read_text().replace("id: MEM-", "id: LRN-"))
                source.rename(legacy / source.name.replace("MEM-", "LRN-"))
            p.update(target_id="LRN-001", revision=hashlib.sha256(
                (legacy / "LRN-001-note-1.md").read_bytes()).hexdigest())
        before = self.snapshot()
        r = await self.complete([p] * 6, mixed=True, status=422)
        self.assertEqual(r.json()["detail"]["code"], "proposal_limit")
        self.assertTrue(before == self.snapshot() and not self.store.root.exists())
        path = legacy / f"{prefix}-002-note-2.md"
        original = path.read_bytes()
        id_line = f"id: {prefix}-002".encode()
        for shape, broken in (
            ("numeric tag", original.replace(b"- preserved", b"- 123")),
            *self.malformed_history(original),
            ("NUL", original.replace(b"slug: note-2", br'slug: "note\0two"')),
            ("separator", original.replace(b"slug: note-2", b"slug: note/two")),
            ("backslash", original.replace(b"slug: note-2", br"slug: note\two")),
            ("long slug", original.replace(b"slug: note-2", b"slug: " + b"x" * 65)),
            ("ID separator", original.replace(id_line, b"id: MEM-002/sub")),
            ("long temp name", original.replace(id_line, b"id: MEM-" + b"1" * 236)),
        ):
            with self.subTest(shape=shape):
                self.assertNotEqual(broken, original)
                path.write_bytes(broken)
                malformed = self.snapshot()
                r = await self.complete([p], mixed=True, status=422)
                self.assertEqual(r.json()["detail"]["code"], "invalid_memory_migration")
                self.assertTrue(malformed == self.snapshot() and not self.store.root.exists())
        path.write_bytes(original)
        threads = len(rows(self.org, "threads"))
        await self.complete([p], mixed=True)
        self.assertTrue(self.store.root.is_dir())
        self.assertEqual(len(rows(self.org, "threads")), threads + 1)
        for n, slug in enumerate(("note-1", "note-2", "extra"), 1):
            mid = f"{prefix}-{n:03}" if n < 3 else "MEM-003"
            response = await self.client.get(f"{self.api}/agents/worker/memory/entries/{mid}")
            self.assertEqual(response.status_code, 200)
            self.assertEqual((response.json()["id"], response.json()["slug"]), (f"MEM-{n:03}", slug))

    async def test_migration_destination_collision(self) -> None:
        legacy = self.ws / "learnings"
        self.store.root.rename(legacy)
        first = (legacy / "MEM-001-note-1.md").read_bytes()
        alias = first.replace(b"id: MEM-", b"id: LRN-") + b"Only legacy copy\n"
        (legacy / "LRN-001-note-1.md").write_bytes(alias)
        before = self.snapshot()
        response = await self.complete(None, status=422)
        self.assertEqual(response.json()["detail"]["code"], "invalid_memory_migration")
        self.assertEqual(self.snapshot(), before)
        self.assertFalse(self.store.root.exists())
        self.assertFalse((self.ws / ".memory-proposals").exists())

    async def test_migration_carried_name_collision(self) -> None:
        proposal = self.proposal()
        legacy = self.ws / "learnings"
        self.store.root.rename(legacy)
        path = legacy / "MEM-002-note-2.md"
        path.write_text(path.read_text().replace("slug: note-2", "slug: changed"))
        (legacy / "mem-002-CHANGED.md").write_bytes(b"Only stray copy")
        before = self.snapshot()
        response = await self.complete([proposal], mixed=True, status=422)
        self.assertEqual(response.json()["detail"]["code"], "invalid_memory_migration")
        self.assertEqual(self.snapshot(), before)
        self.assertFalse(self.store.root.exists())
        self.assertFalse((self.ws / ".memory-proposals").exists())

    async def test_mem_reflection_conflict(self) -> None:
        await self.check_migrated_slug("MEM", conflict=True)

    async def test_lrn_reflection_conflict(self) -> None:
        await self.check_migrated_slug("LRN", conflict=True)

    async def test_mem_reflection_available(self) -> None:
        await self.check_migrated_slug("MEM", conflict=False)

    async def test_lrn_reflection_available(self) -> None:
        await self.check_migrated_slug("LRN", conflict=False)

    async def check_migrated_slug(self, prefix: str, *, conflict: bool) -> None:
        from scripts.test_agent_retirement import rows

        proposal = self.proposal()
        legacy = self.ws / "learnings"
        self.store.root.rename(legacy)
        path = legacy / "MEM-002-note-2.md"
        path.write_text(path.read_text().replace("id: MEM-", f"id: {prefix}-"))
        path = path.rename(legacy / f"{prefix}-002-note-2.md")
        payload = self.mixed()
        url = f"{self.api}/dreams/DRM-001/complete"
        if conflict:
            payload["memory_proposals"] = [proposal]
            original = path.read_text()
            for slug in ("extra", "prior-extra"):
                path.write_text(original.replace("slug: note-2", f"slug: {slug}"))
                before = self.snapshot()
                response = await self.client.post(url, json=payload)
                self.assertEqual(response.status_code, 422, response.text)
                self.assertEqual(response.json()["detail"]["code"], "slug_exists")
                self.assertEqual(self.snapshot(), before)
                self.assertFalse(self.store.root.exists())
                self.assertFalse((self.ws / ".memory-proposals").exists())
            payload["learnings"][0]["slug"] = "available"
        else:
            path.rename(legacy / f"{prefix}-002-extra.md")
        response = await self.client.post(url, json=payload)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(len(rows(self.org, "threads")), 1)
        self.assertEqual([p.name for p in sorted(self.store.root.glob("MEM-*.md"))], [
            "MEM-001-note-1.md",
            "MEM-002-prior-extra.md" if conflict else "MEM-002-note-2.md",
            "MEM-003-available.md" if conflict else "MEM-003-extra.md",
        ])

    async def test_save_failure(self):
        batch = [self.proposal(), self.proposal(2)]
        replace = os.replace
        def fail(src, dest):
            if Path(dest).parent.name == ".memory-proposals":
                raise OSError("synthetic publication failure")
            replace(src, dest)
        before = self.snapshot()
        with patch.object(os, "replace", fail):
            r = await self.complete(batch, mixed=True, status=503)
        self.assertTrue(before == self.snapshot())
        self.assertEqual(r.json()["detail"]["code"], "proposal_save_failed")
        self.assertEqual(self.db.get_dream("DRM-001").status, DreamStatus.RUNNING)
        self.assertEqual((await self.review())["proposals"], [])
        self.assertEqual(list((self.ws / ".memory-proposals").iterdir()), [])
        await self.complete(batch, mixed=True)
        self.assertEqual(len((await self.review())["proposals"]), 2)

    async def test_cancel_mixed(self):
        import threading
        from runtime.daemon.routes import dreams
        from scripts.test_agent_retirement import rows
        payload = self.mixed()
        payload["learnings"].append(dict(payload["learnings"][0], slug="second"))
        payload["memory_proposals"] = [self.proposal()]
        entered, release = threading.Event(), threading.Event()
        write = MemoryStore.write_entry
        def pause(store, item, agent):
            entered.set()
            self.assertTrue(release.wait(5) and self.org.db_lock.locked())
            return write(store, item, agent)
        with patch.object(MemoryStore, "write_entry", pause):
            task = asyncio.create_task(dreams.complete_dream("alpha", "DRM-001",
                dreams.DreamCompleteBody(**payload), self.org, None))
            try:
                self.assertTrue(await asyncio.to_thread(entered.wait, 4))
                task.cancel()
                await asyncio.sleep(0)
                self.assertTrue(self.org.db_lock.locked() and not task.done())
            finally:
                release.set()
            with self.assertRaises(asyncio.CancelledError):
                await task
        self.assertEqual(self.db.get_dream("DRM-001").new_learnings_count, 2)
        self.assertEqual(len((await self.review())["proposals"]), 1)
        self.assertEqual(self.db.get_dream("DRM-001").status, DreamStatus.COMPLETED)
        self.assertTrue((self.org.root / "dreams/DRM-001.md").is_file())
        self.assertEqual(len(list(self.store.root.glob("MEM-*.md"))), 4)
        self.assertEqual([len(rows(self.org, t)) for t in ("threads", "thread_messages", "dream_kb_candidates")], [1, 1, 1])
        before = self.snapshot()
        await self.complete([self.proposal()], mixed=True, status=400)
        self.assertTrue(before == self.snapshot())

    async def test_privacy(self):
        await self.complete([self.proposal()], mixed=True)
        self.dream("DRM-002", "other")
        other = self.org.root / "workspaces/other/memory"
        path = self.store.path_for("MEM-001", "note-1")
        (other / path.name).write_bytes(path.read_bytes())
        await self.complete([dict(self.proposal(), evidence=["TASK-2"], body="Other private")], "DRM-002")
        before = self.snapshot()
        for action in ("list", "show", "apply", "dismiss"):
            key = [] if action == "list" else ["DRM-001.1"]
            for sid in ("other-session", "expired-session"):
                await self.cli("memory", "proposals", action, *key, "--agent", "worker", "--session-id", sid, status=403)
            await self.review(action, sid=None, status=422)
            if key:
                await self.review(action, agent="other", sid="other-session", status=404)
        view = await self.review(agent="other", sid="other-session")
        self.assertTrue(self.private not in str(view) and len(view["proposals"]) == 1)
        self.assertEqual((await self.review("show", "DRM-002.1", "other", "other-session"))["body"], "Other private")
        for endpoint in ("/dreams", "/dreams/DRM-001", "/dreams/status"):
            self.assertNotIn(self.private, (await self.client.get(self.api + endpoint)).text)
        self.assertNotIn(self.private, str(before[0][1:]) + str(before[1]))
        self.org.sessions.clear("TASK-111", "worker")
        await self.review(status=403)
        self.assertTrue(before == self.snapshot())

    async def test_malformed_retrieval(self) -> None:
        from runtime.orchestrator import orchestrator

        class Prepared(Exception):
            pass

        runner = self.org.orchestrator
        path = self.note(2, lifecycle="evicted", source_task="TASK-2")
        original = path.read_bytes()
        strict_cases = (
            ("tag", original.replace(b"- preserved", br'- "\uD800"')),
            ("source_task", original.replace(b"source_task: TASK-2", br'source_task: "\uDFFF"')),
            ("constructor", original.replace(b"- preserved", b"- !!bool maybe")),
            ("normalization", original.replace(b"---\n", b"---\nsalience: bad\n", 1)),
        )
        for field, broken in strict_cases:
            self.assertNotEqual(original, broken)
            path.write_bytes(broken)
            with self.subTest(field=field, reader="strict"):
                before = self.snapshot()
                with self.assertRaises(InvalidLearningEntry):
                    self.store.write_entry(MemoryItem("MEM-003", "extra", "Extra", "routing", "Body"), "worker")
                with self.assertRaises(InvalidLearningEntry):
                    self.store.compact(dry_run=False)
                self.assertEqual(self.snapshot(), before)

        active = self.note(2).read_bytes()
        for field, broken in (
            *strict_cases,
            ("body bytes", original + b"\xed\xa0\x80"),
            ("header bytes", active.replace(b"Title 2", b"\xff")),
            ("numeric tag", active.replace(b"- preserved", b"- 123")),
            ("scalar tags", active.replace(b"tags:\n- preserved", b"tags: preserved")),
            ("mapping tags", active.replace(b"tags:\n- preserved", b"tags: {x: 1}")),
            ("title", active.replace(b"title: Title 2", b"title: null")),
            ("topic", active.replace(b"topic: routing", b"topic: [routing]")),
            ("provenance", active.replace(b"---\n", b"---\nprovenance: {}\n", 1)),
            ("updated_at", re.sub(rb"(?m)^updated_at: .*", b"updated_at: [1]", active)),
        ):
            self.assertNotIn(broken, (active, original))
            path.write_bytes(broken)
            with self.subTest(field=field, reader="task"):
                with (
                    patch.object(orchestrator, "resolve_managed_skills_index", side_effect=Prepared),
                    patch.object(runner, "_observe_memory_collection", wraps=runner._observe_memory_collection) as seen,
                    self.assertRaises(Prepared),
                ):
                    runner._run_agent_impl("TASK-3", "worker", "routing")
                renders = [c.kwargs["render"] for c in seen.call_args_list if c.args == ("expectation",)]
                self.assertEqual([render.digest_ids for render in renders], [("MEM-001",)])
            with self.subTest(field=field, reader="list"):
                r = await self.client.get(self.api + "/agents/worker/memory/entries/")
                self.assertEqual(r.status_code, 200)
                self.assertEqual([row["id"] for row in r.json()["entries"]], ["MEM-001"])
            with self.subTest(field=field, reader="search"):
                r = await self.client.post(self.api + "/agents/worker/memory/entries/search",
                                           json={"query": "routing"})
                self.assertEqual(r.status_code, 200)
                self.assertEqual([hit["id"] for hit in r.json()["hits"]], ["MEM-001"])
            self.assertEqual(path.read_bytes(), broken)
        # Equal score, timestamp and title exercise both ID tie-breakers.
        neighbor = self.store.path_for("MEM-001", "note-1").read_bytes()
        for field, valid, expected in (
            ("YAML date", re.sub(rb"(?m)^updated_at: .*", b"updated_at: 2026-12-15", active), "MEM-002"),
            ("historical ID", neighbor.replace(b"id: MEM-001", b"id: 7"), 7),
        ):
            with self.subTest(field=field):
                path.write_bytes(valid)
                response = await self.client.post(self.api + "/agents/worker/memory/entries/search",
                                                  json={"query": "routing"})
                self.assertEqual(response.status_code, 200)
                self.assertCountEqual([hit["id"] for hit in response.json()["hits"]], ["MEM-001", expected])

    async def test_retrieval(self):
        from runtime.infrastructure.audit_logger import AuditLogger
        from runtime.orchestrator.workspace_adapters import _memory_bootstrap_section
        def render():
            store = MemoryStore(self.store.root)
            return (store.search("routing"), store.search(self.private),
                    store.render_memory_digest("routing"), _memory_bootstrap_section(self.ws))
        before = render()
        self.assertFalse(before[1])
        await self.complete([self.proposal(), self.proposal(2, "retire"), self.proposal()])
        self.assertEqual(render(), before)
        await self.review("dismiss")
        self.assertEqual(render(), before)
        await self.edit()
        self.assertEqual(self.audits(), [("memory_updated", {"id":"MEM-001", "slug_changed":False})])
        log = AuditLogger(self.db)
        observer = self.org.memory_collection
        invocation = observer.begin("TASK-111", "worker", recovery=False)
        observer.observe(invocation, "identity", session_id="worker-session", executor="claude",
                         task_type="task", population="root", parent_task_id=None, parent_known=True,
                         model=None, invocation_purpose="worker_execution")
        log.log_session_start("TASK-111", "worker", "synthetic", session_id="worker-session", invocation_purpose="worker_execution")
        observer.observe(invocation, "launched")
        log.log_memory_digest_impression(agent="worker", task_id="TASK-111", session_id="worker-session",
                                         digest_ids=["MEM-001"], budget=1500)
        for verb, url, kwargs in [("GET", "entries/MEM-001", {}), ("POST", "entries/search", {"json":{"query":"routing"}})]:
            r = await self.client.request(verb, self.api + "/agents/worker/memory/" + url,
                                          params={"session_id":"worker-session"}, **kwargs)
            self.assertEqual(r.status_code, 200, r.text)
        self.note(3)
        r = await self.client.patch(self.api + "/agents/worker/memory/entries/MEM-003/lifecycle",
                                    json=dict(lifecycle="evicted", reason="Ordinary"))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.audits()[-1], ("memory_lifecycle_changed", dict(id="MEM-003",
            from_lifecycle="valid", to_lifecycle="evicted", reason="Ordinary", source="manual")))
        report = log.compute_memory_telemetry_report()
        self.assertFalse(report["diagnostic_errors"])
        self.assertEqual(sum(v["credited_searches"] for v in report["session_lifecycle"]["by_kind"].values()), 1)
        self.assertEqual(report["read_counts"]["worker"]["MEM-001"]["operations"], 1)
        self.dream("DRM-002")
        await self.complete([self.proposal()], "DRM-002")
        await self.review("apply", "DRM-002.1")
        await self.review("apply", "DRM-001.2")
        after = log.compute_memory_telemetry_report()
        for key in ("read_counts", "diagnostic_errors", "by_session_kind"):
            self.assertEqual(report[key], after[key])

    async def test_sources(self):
        start = self.end - timedelta(days=1)
        tick = timedelta(microseconds=1)
        for i, when in enumerate((start - tick, start, start + tick, self.end - tick, self.end, self.end + tick), 20):
            self.task(i, when, brief="b" * 125 + f"full{i}", note="a" * 165 + f"summary{i}")
        self.task(30, start, owner="other", note="FOREIGN")
        self.task(31, start, status=TaskStatus.IN_PROGRESS, note="UNFINISHED")
        (self.ws / "task_history.md").write_text("# Task History: worker\n\n"
            "- **TASK-23** (2026-12-16, completed) — wrong\n  - Output: `raw.md`\n"
            "- **TASK-21** (2026-12-15, completed) — " + "z" * 21000 + "\n")
        (self.ws / "raw.md").write_text("TRANSCRIPT")
        for did, bound in (("DRM-100", None), ("DRM-101", start.astimezone(timezone(timedelta(hours=8))))):
            prompt = await self.prompt(did, bound)
            self.assertEqual(re.findall(r"TASK-\d+", prompt), ["TASK-23", "TASK-1", "TASK-22", "TASK-21"])
            for i in (21, 22, 23):
                self.assertIn("b" * 125 + f"full{i}", prompt)
                self.assertIn("a" * 165 + f"summary{i}", prompt)
            for marker in ("wrong", "raw.md", "TRANSCRIPT", "FOREIGN", "UNFINISHED", "omitted"):
                self.assertNotIn(marker, prompt)

    async def test_yaml_date_dream_inherited_times(self):
        index = self.store.root / "_index.md"
        for n, imported, authored, observed in ((1, Z, "null", f"'{Z}'"), (2, f"'{Z}'", D, Z)):
            path = self.note(n)
            path.write_text(path.read_text().replace("---\n", f"""---
provenance: inherited
authored_at: {D}
imported_at: {imported}
inherited_from:
  archive_id: archive
  archive_version: 1
  archive_item_id: item-{n}
  source_id: original
  source_dates: [{{reference_id: ref, authored_at: {authored}, observed_at: {observed}}}]
""", 1))
        self.store.regenerate_index()
        proposals = [self.proposal(1), self.proposal(2)]
        await self.complete(proposals, mixed=True)
        with self.subTest(stage="completion"):
            self.assertIn(f"item `item-1`; imported {ISO}.", index.read_text())
            self.assertIn(f"item `item-2`; imported {Z}.", index.read_text())
        for n, proposal in enumerate(proposals, 1):
            with self.subTest(stage="apply", n=n):
                self.assertEqual(self.revision(n), proposal["revision"])
                applied = await self.review("apply", f"DRM-001.{n}")
                self.assertEqual(applied["status"], "applied")
                path = self.store.path_for(proposal["target_id"], f"note-{n}")
                _, header, body = path.read_text().split("---", 2)
                self.assertEqual(body.strip(), proposal["body"])
                saved = yaml.safe_load(header)
                self.assertEqual(saved["provenance"], "inherited")
                self.assertEqual(saved["authored_at"], D)
                self.assertEqual(saved["imported_at"], ISO if n == 1 else Z)
                self.assertEqual(saved["inherited_from"], dict(
                    archive_id="archive", archive_version=1, archive_item_id=f"item-{n}", source_id="original",
                    source_dates=[dict(reference_id="ref", authored_at=None if n == 1 else D,
                                       observed_at=Z if n == 1 else ISO)]))
        self.assertEqual(self.audits(), [
            ("memory_updated", dict(id=p["target_id"], slug_changed=False, source="dream", dream_id="DRM-001"))
            for p in proposals])
        self.assertIn(f"item `item-1`; imported {ISO}.", index.read_text())
        self.assertIn(f"item `item-2`; imported {Z}.", index.read_text())

    async def test_yaml_date_strict_revision(self):
        strict = MemoryStore(self.store.root, for_dream=True)
        path = self.note(1)
        original = re.sub(r"(?m)^updated_at: .*", "updated_at: 2026-12-16T11:00:00Z\nauthored_at: 2026-12-16",
                          path.read_text())
        for n, key in enumerate(("id", "slug", "title", "topic", "lifecycle", "provenance",
                                 "scope", "tags", "related_to"), 101):
            with self.subTest(key=key):
                value = f"[{Z}]" if key in ("tags", "related_to") else Z
                text = re.sub(rf"(?m)^{key}:.*\n(?:- preserved\n)?", "", original)
                path.write_text(text.replace("---\n", f"---\n{key}: {value}\n", 1))
                with self.assertRaises(InvalidLearningEntry) as error:
                    strict.read_entry("MEM-001")
                self.assertEqual(error.exception.code, "invalid_metadata")
                prompt = await self.prompt(f"DRM-{n}")
                self.assertIn("notes malformed 1 (2026-12-16..2026-12-16)", prompt)
                self.assertNotIn("MEM-001", prompt)
                self.assertIn("MEM-002", prompt)
                before = self.snapshot()
                response = await self.complete([self.proposal()], mixed=True, status=422)
                self.assertEqual(response.json()["detail"]["code"], "unknown_target")
                self.assertEqual(before, self.snapshot())
        raw = original.replace("title: Title 1", f"title: '{Z}'").replace("\n", "\r\n").encode()
        path.write_bytes(raw)
        token = hashlib.sha256(raw).hexdigest()
        self.assertEqual(strict.parse_revision(raw)[1], token)
        self.assertEqual(strict.read_revision(path)[1], token)
        prompt = await self.prompt()
        self.assertIn(token, prompt)
        self.assertEqual(strict.read_entry("MEM-001").title, Z)
        self.assertIn('"id": "MEM-001"', prompt)
        await self.complete([dict(self.proposal(), revision=token)])
        path.write_bytes(raw.replace(b"\r\n", b"\n"))
        self.assertNotEqual(strict.read_revision(path)[1], token)
        before = self.snapshot()
        self.assertEqual((await self.review("apply", status=409))["detail"]["code"], "stale_revision")
        self.assertEqual((await self.review("show"))["status"], "pending")
        self.assertEqual(before, self.snapshot())

    async def test_yaml_date_migration(self):
        legacy = self.store.root.rename(self.ws / "learnings")
        (legacy / "LRN-003-legacy.md").write_text(f"---\nid: {D}\nslug: legacy\n---\nAdvice\n")
        before = self.admission_state()
        result = await self.complete([], mixed=True, status=422)
        self.assertEqual(result.json()["detail"]["code"], "invalid_memory_migration")
        self.assertEqual(before, self.admission_state())

    async def test_malformed_note(self) -> None:
        path = self.note(3, "Invalid historical note", "unrelated", self.end - timedelta(days=20))
        path.write_text(path.read_text().replace("- preserved", "- 123"))
        self.assertEqual(self.store.read_entry("MEM-003").tags, [123])
        prompt = await self.prompt()
        self.assertIn("notes malformed 1 (2026-11-26..2026-11-26)", prompt)
        self.assertIn("MEM-001", prompt)
        self.assertNotIn("MEM-003", prompt)
        self.assertNotIn("Invalid historical note", prompt)

    async def test_malformed_completion(self) -> None:
        from scripts.test_agent_retirement import rows
        (self.org.root / "org/config.yaml").write_text(
            "memory_compaction:\n  enabled: true\n  auto_trigger_entry_count: 1\n")
        tables = ("threads", "thread_messages", "dream_kb_candidates")
        path = self.note(3, "Broken history", when=self.end - timedelta(days=365))
        old = path.read_bytes()
        recent = self.note(3, "Broken history", when=self.end - timedelta(days=20)).read_bytes()
        for n, (shape, original) in enumerate((
            ("bad salience", old.replace(b"title: Title 3", b"title: Title 3\nsalience: bad")),
            ("colon", old.replace(b"title: Title 3", b"title: bad: title")),
            ("numeric tag", old.replace(b"- preserved", b"- 123")),
            ("infinite", old.replace(b"title: Title 3", b"title: Title 3\nsalience: .inf")),
            *self.malformed_history(recent),
        )):
            self.note(1)
            path.write_bytes(original)
            for reflect in (False, True):
                with self.subTest(shape=shape, reflection=reflect):
                    candidate = self.note(4, when=self.end - timedelta(days=365), salience=1)
                    untouched = candidate.read_bytes()
                    counts = [len(rows(self.org, t)) for t in tables]
                    did = f"DRM-{100 + 2 * n + int(reflect)}"
                    payload = dict(summary="Quiet")
                    if reflect:
                        correction = self.proposal()
                        payload = self.mixed()
                        payload["learnings"][0]["slug"] = f"fresh-{n}"
                        payload["memory_proposals"] = [correction, self.proposal(2, "retire")]
                    prompt = await self.prompt(did, completion=payload)
                    date = "2025-12-16" if n < 4 else "2026-11-26"
                    self.assertIn(f"notes malformed 1 ({date}..{date})", prompt)
                    self.assertIn("MEM-001", prompt)
                    self.assertIn("MEM-002", prompt)
                    self.assertNotIn("Broken history", prompt)
                    dream = self.db.get_dream(did)
                    self.assertEqual((dream.status, dream.new_learnings_count), (DreamStatus.COMPLETED, int(reflect)))
                    self.assertIn("Quiet", Path(dream.transcript_path).read_text())
                    self.assertEqual(path.read_bytes(), original)
                    self.assertEqual(candidate.read_bytes(), untouched)
                    self.assertEqual([len(rows(self.org, t)) for t in tables],
                                     [count + int(reflect) for count in counts])
                    pending = (await self.review())["proposals"]
                    if not reflect:
                        self.assertEqual(pending, [])
                        continue
                    self.assertEqual([p["id"] for p in pending], [did + ".1", did + ".2"])
                    self.assertEqual((await self.review("show", did + ".1"))["status"], "pending")
                    self.assertEqual(self.revision(1), correction["revision"])
                    self.assertEqual(self.store.read_entry(f"fresh-{n}").body, "Extra\n")
                    index = self.store.root / "_index.md"
                    self.assertIn("Fresh", index.read_text())
                    self.assertNotIn("MEM-003", index.read_text())
                    self.assertEqual((await self.review("apply", did + ".1"))["status"], "applied")
                    self.assertEqual(self.store.read_entry("MEM-001").body, correction["body"] + "\n")
                    self.assertEqual(self.audits()[-1], ("memory_updated", dict(
                        id="MEM-001", slug_changed=False, source="dream", dream_id=did)))
                    self.assertNotIn("MEM-003", index.read_text())
                    self.assertEqual((await self.review("dismiss", did + ".2"))["status"], "dismissed")
                    self.assertEqual(self.store.read_entry("MEM-002").lifecycle, "valid")
                    self.assertEqual((await self.review())["proposals"], [])
                    self.assertEqual(path.read_bytes(), original)

    async def assert_private_preparation(self, did: str) -> None:
        from scripts.test_agent_retirement import rows
        for table in ("dreams", "audit_log"):
            self.assertNotIn(self.private, str(rows(self.org, table)))
        for path in ("", "/status", "/" + did):
            response = await self.client.get(self.api + "/dreams" + path)
            self.assertEqual(response.status_code, 200)
            self.assertIn(did, response.text)
            self.assertNotIn(self.private, response.text)

    async def test_malformed_instructions(self) -> None:
        for n, field in enumerate(("title: Title 3\nsalience: ", "title: bad: ")):
            with self.subTest(field=field):
                did = f"DRM-{100 + n}"
                path = self.note(3, self.private, when=self.end - timedelta(days=20))
                path.write_text(path.read_text().replace("title: Title 3", field + self.private))
                prompt = await self.prompt(did)
                self.assertIn("notes malformed 1 (2026-11-26..2026-11-26)", prompt)
                self.assertIn("MEM-001", prompt)
                self.assertIn("MEM-002", prompt)
                self.assertNotIn("MEM-003", prompt)
                self.assertNotIn(self.private, prompt)
                self.assertNotIn(self.private, (self.ws / "AGENTS.md").read_text())
                await self.assert_private_preparation(did)

    async def test_instruction_failure(self) -> None:
        with patch("runtime.daemon.dream_runner.refresh_session_instructions",
                   side_effect=RuntimeError(self.private)):
            await self.prompt(failure="materialization_failed")
        await self.assert_private_preparation("DRM-100")

    async def test_prompt_refusal(self) -> None:
        from runtime.orchestrator.active_authority_policy import RESERVED_TEAM_POLICY_HEADER
        self.note(1, self.private + "\n" + RESERVED_TEAM_POLICY_HEADER)
        await self.prompt(failure="dream_prompt_preparation_failed")
        self.assertNotIn(self.private, str(self.db.get_audit_logs("DRM-100")))

    async def test_related(self):
        old = self.end - timedelta(days=20)
        self.note(2, "Recent unrelated", "misc", authored_at=(self.end - timedelta(hours=2)).isoformat())
        self.note(3, "Old edited", "archived", authored_at=old.isoformat(), lifecycle="superseded")
        crlf = self.note(4, "Old related  \n\n", "misc", old)
        crlf.write_bytes(crlf.read_bytes().replace(b"\n", b"\r\n"))
        self.note(5, "Excluded", "no", old)
        self.note(6, "Old by routing search", "other", old - timedelta(days=1))
        foreign = MemoryItem("MEM-007", "note", "Title", "routing", "Foreign note",
                             updated_at=(self.end - timedelta(hours=1)).isoformat())
        (self.org.root / "workspaces/other/memory/MEM-007-note.md").write_text(self.store._serialize(foreign))
        prompt = await self.prompt()
        section = prompt.split("Memory notes:\n")[1].split("Recent audit:\n")[0]
        records = [json.loads(line) for line in section.splitlines()]
        self.assertEqual([r["id"] for r in records], ["MEM-001", "MEM-002", "MEM-003", "MEM-004", "MEM-006"])
        for row, n, body in zip(records, (1, 2, 3, 4, 6),
                                ("Fact A\n", "Recent unrelated\n", "Old edited\n",
                                 "Old related  \n\n", "Old by routing search\n"), strict=True):
            self.assertEqual(prompt.count(row["id"]), 1)
            self.assertEqual(row["body"], body)
            self.assertEqual(row["lifecycle"], "superseded" if n == 3 else "valid")
            self.assertEqual(row["revision"], self.revision(n))
        self.assertNotIn("Excluded", prompt)
        self.assertNotIn("Foreign note", prompt)
        self.assertNotIn("MEM-007", prompt)

    def test_dream_records_fetch_under_database_lock(self) -> None:
        from runtime.daemon.dream_inputs import _records

        args = ("worker", self.end - timedelta(days=1), self.end)
        self.task(4, self.end - timedelta(hours=1))
        events = [self.db.insert_audit_log("AGENT-worker", "worker", action)
                  for action in ("first", "second")]
        with self.db._conn as conn:
            conn.executemany("UPDATE audit_log SET timestamp=? WHERE id=?",
                             [(args[1].isoformat(), event) for event in events])

        # SQLite invokes the row factory during fetch, after execute returns.
        observed = []
        def observe(cursor: sqlite3.Cursor, values: tuple) -> sqlite3.Row:
            row = sqlite3.Row(cursor, values)
            observed.append((row["id"], self.db._lock._is_owned()))
            return row

        original = conn.row_factory
        try:
            conn.row_factory = observe
            records = _records(self.db, *args)
        finally:
            conn.row_factory = original
        self.assertCountEqual(observed, [(key, True) for key in ("TASK-1", "TASK-4", *events)])
        self.assertEqual(_records(conn, *args), records)
        self.assertEqual(_records(None, *args), ([], []))

    async def test_omissions(self):
        start = self.end - timedelta(days=7)
        for day in (10, 11, 14):
            self.task(day + 30, self.end.replace(day=day), brief="界" * 11000)
        (self.ws / "task_history.md").write_text("# Task History: worker\n\n"
            "- **TASK-40** (2026-12-10, completed) — old\n- malformed\n"
            "- **TASK-44** (2026-12-14, completed) — recent\n- **TASK-1** (2026-12-16, completed) — today\n")
        for n in range(201):
            row = self.db.insert_audit_log("AGENT-worker", "worker", f"event-{n:03}")
            self.db.execute("UPDATE audit_log SET timestamp=? WHERE id=?", (start.isoformat(), row))
        self.db.commit()
        prompt = await self.prompt(start=start)
        for value in ("tasks omitted 2 (2026-12-10..2026-12-11)", "TASK-44", "TASK-1",
                      "history gap 1 (2026-12-11..2026-12-11)", "history malformed 1 (unknown)",
                      "audit omitted 1 (2026-12-09..2026-12-09)", "event-200"):
            self.assertIn(value, prompt)
        self.assertEqual(prompt.count("界"), 11000)
        for value in ("TASK-40", "TASK-41", "event-000"):
            self.assertNotIn(value, prompt)
        await self.prompt("DRM-101", overflow=True)

    async def test_exact_bytes(self):
        from runtime.daemon.dream_runner import build_dream_prompt
        from runtime.orchestrator.org_config import OrgConfig
        def make():
            return build_dream_prompt(org_slug="alpha", dream=self.db.get_dream("DRM-001"), workspace=self.ws,
                task_history="", recent_audit=[], org_config=OrgConfig(), db=self.db,
                managed_skills_index="SKILLS", repo_refresh_note="REFRESH", active_policy_section="POLICY")
        def size(prompt):
            return len(prompt[prompt.index("Memory notes:\n"):prompt.index("Recent audit:\n")].encode())
        self.note(2, "界")
        padding = 24576 - size(make())
        self.note(2, "界" + "x" * padding)
        exact = make()
        self.assertEqual(size(exact), 24576)
        self.assertIn("MEM-002", exact)
        self.assertNotIn("notes omitted", exact)
        self.note(2, "界" + "x" * (padding + 1))
        prompt = make()
        self.assertTrue("MEM-002" not in prompt and "notes omitted 1" in prompt and size(prompt) <= 24576)
        self.assertIn("MEM-001", prompt)
        self.note(2, "Small again")
        self.task(50, self.end - timedelta(hours=2), note="界")
        extra = 65536 - len(make().encode())
        self.db.update_task("TASK-50", note="界" + "x" * extra)
        exact = make()
        self.assertEqual(len(exact.encode()), 65536)
        self.assertIn("TASK-50", exact)
        self.assertNotIn("omitted", exact)
        self.db.update_task("TASK-50", note="界" + "x" * (extra + 1))
        prompt = make()
        self.assertLessEqual(len(prompt.encode()), 65536)
        self.assertNotIn("TASK-50", prompt)
        for marker in ("tasks omitted 1", "SKILLS", "REFRESH", "POLICY", "TASK-1"):
            self.assertIn(marker, prompt)

        # A single note too large even with the entire notes budget available.
        self.db.update_task("TASK-50", note="Small again")
        self.note(2, "Outside window", when=self.end)
        self.note(1, "Oversized" + "界" * 22000)
        prompt = make()
        self.assertIn("Memory notes:\nnotes omitted 1 (2026-12-16..2026-12-16)\nRecent audit:", prompt)
        self.assertNotIn("Oversized", prompt)
        self.assertLessEqual(len(prompt.encode()), 65536)


if __name__ == "__main__":
    unittest.main()
