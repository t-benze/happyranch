"""Focused memory CLI payload checks; no daemon or live memory writes."""
from __future__ import annotations

import argparse
import asyncio
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
import io
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from cli.commands import learning
from runtime.daemon.routes import agents
from runtime.daemon.routes._org_dep import resolve_org
from runtime.daemon.sessions import SessionTracker
from runtime.infrastructure.database import Database
from runtime.infrastructure.learnings_store import MemoryItem, MemoryStore


class MemoryGetTests(unittest.TestCase):
    def setUp(self) -> None:
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (root / "org").mkdir()
        self.store = MemoryStore(root / "workspaces/synthetic/memory")
        self.store.root.mkdir(parents=True)
        self.db = Database(root / "audit.db")
        self.addCleanup(self.db.close)
        org = SimpleNamespace(root=root, db=self.db, sessions=SessionTracker(), db_lock=asyncio.Lock())
        app = FastAPI()
        app.include_router(agents.router, prefix="/api/v1/orgs/{slug}")
        app.dependency_overrides[resolve_org] = lambda: org
        self.enterContext(patch.dict(os.environ, HAPPYRANCH_DAEMON_HOME=str(root)))
        (root / "daemon.token").write_text("synthetic")
        self.client = self.enterContext(TestClient(app, headers={"Authorization": "Bearer synthetic"}))
        self.parser = argparse.ArgumentParser()
        learning.register(self.parser.add_subparsers())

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
            ("metadata:\n  note: ci # note\n", {"metadata": {"note": "ci"}}),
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


if __name__ == "__main__":
    unittest.main()
