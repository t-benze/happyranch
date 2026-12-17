"""THR-438 B01–B15. Ordinary ASGI app, synthetic credentials and isolated SQLite."""
from __future__ import annotations

import argparse
import asyncio
from contextlib import redirect_stdout, redirect_stderr
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import io
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from cli.commands import kb
from runtime.infrastructure.learnings_store import MemoryItem, MemoryStore
from runtime.models import DreamKbCandidate, DreamRecord, DreamStatus, TaskRecord, TaskStatus
from runtime.org_secrets.store import store_for
from scripts.test_agent_retirement import fixture, rows
from scripts.test_org_secrets import MemoryKeyring, OSKeyring, operation


def digest(plan: dict) -> str:
    return sha256(json.dumps(plan, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def edge(source: str, target: str, reason: str = "contradicted") -> dict:
    return dict(slug=source, survivor_slug=target, reason=reason, evidence="Reviewed E3")


class KBMaintenance(unittest.IsolatedAsyncioTestCase):
    base = "/api/v1/orgs/alpha"
    prefix = base + "/kb/~maintenance/"
    manager = {"session_id": "synthetic-manager"}

    async def asyncSetUp(self) -> None:
        keys = MemoryKeyring()
        self.enterContext(patch.object(OSKeyring, "read", lambda key: keys.read(key)))
        self.enterContext(patch.object(OSKeyring, "create", lambda key: keys.create(key)))
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.org, self.client = await self.enterAsyncContext(fixture(self.tmp / "isolated"))
        self.db = self.org.db
        self.root = self.org.root / "kb"
        self.root.mkdir(exist_ok=True)
        for agent in ("worker", "manager"):
            sid = "synthetic-" + agent
            self.db.insert_task(TaskRecord(id="TASK-" + agent, assigned_agent=agent, team="retiring",
                brief="Synthetic", status=TaskStatus.IN_PROGRESS, current_session_id=sid))
            self.org.sessions.set_active("TASK-" + agent, agent, sid, org_slug="alpha")

    def snapshot(self) -> tuple:
        return ({p.relative_to(self.root): p.read_bytes() if p.is_file() else None
                 for p in self.root.rglob("*")}, [rows(self.org, t) for t in
                 ("audit_log", "dreams", "dream_kb_candidates", "kb_views")])

    def seed(self, slug: str, body: str, *, topic: str = "ops", kind: str = "reference",
             author: str = "worker", extra: str = "", title: str = "") -> Path:
        path = self.root / (slug + ".md")
        path.write_bytes((f"---\nslug: {slug}\ntitle: {title or slug}\ntype: {kind}\ntopic: {topic}\n"
                          f"authored_by: {author}\n{extra}---\n\n{body}").encode())
        return path

    def pairs(self) -> None:
        self.seed("canon", "Recipe")
        self.seed("copy", "---\ntitle: Copy\n---\n Recipe   ")
        for slug in ("old", "new", "wrong", "right"):
            self.seed(slug, slug + " 界\r\ntrailing spaces  ")

    def pending(self, n: int, slug: str = "oak") -> None:
        now = datetime.now(timezone.utc) - timedelta(days=n)
        agent = "worker" if n % 2 else "other"
        did = f"DREAM-{n:03}"
        self.db.insert_dream(DreamRecord(id=did, agent_name=agent, local_date=now.date().isoformat(),
            scheduled_for=now, window_end=now, status=DreamStatus.COMPLETED, kb_candidate_count=1))
        self.db.insert_dream_kb_candidate(DreamKbCandidate(dream_id=did, agent_name=agent, slug=slug,
            title=f"Entry {n}", topic="ops", rationale=f"Rationale {n}", body_markdown=f"Rule {n}"))

    async def call(self, op: str, status: int = 200, *, params: dict | None = None, **body: object) -> dict:
        before = self.snapshot() if status in (403, 409, 422, 503) or op.endswith("-plan") else None
        r = await self.client.post(self.prefix + op, params=self.manager if params is None else params, json=body)
        self.assertEqual(r.status_code, status, (op, r.text[:180]))
        if before is not None:
            self.assertEqual(self.snapshot(), before)
        if status != 200:
            return r.json()["detail"]
        if op.endswith("-plan"):
            self.assertEqual(r.json()["digest"], digest(r.json()["plan"]))
        return r.json()

    async def apply(self, plan: dict, status: int = 200, **extra: object) -> dict:
        return await self.call(plan["kind"] + "-apply", status, plan=plan, expect_digest=digest(plan), **extra)

    async def test_b01_actor_and_org(self) -> None:
        self.pairs()
        for op in ("cleanup-plan", "cleanup-apply", "import-plan", "import-apply", "restore"):
            r = await self.client.post(self.prefix + op, headers={"Authorization": ""}, json={})
            self.assertEqual(r.status_code, 401)
            for proof in ({"session_id": "synthetic-worker"}, {"session_id": "stale"}, {"agent": "manager"},
                          {"session_id": ""}, {"thread_id": "partial"}, {"invocation_token": "synthetic"}):
                await self.call(op, 403, params=proof)
            await self.call(op, 403, params={}, agent="founder")
        p = (await self.call("cleanup-plan", params={}))["plan"]
        p["org"] = "beta"
        await self.apply(p, 409)
        p = (await self.call("cleanup-plan"))["plan"]
        await self.apply(p, params={})
        self.assertEqual(self.db.get_audit_logs("kb:copy")[0]["agent"], "founder")
        for slug in ("cleanup", "restore", "import-legacy"):
            self.seed(slug, slug)
            self.assertEqual((await self.client.get(self.base + "/kb/" + slug)).json()["body"], slug)

    async def test_b02_flags_normalization(self) -> None:
        self.pairs()
        today = datetime.now(timezone.utc).date()
        for n in (90, 91):
            self.seed(f"age-{n}", f"rule {n}", title="Twin",
                      extra=f"updated_at: '{today - timedelta(days=n)}'\n")
        self.seed("other", "Recipe", topic="elsewhere")
        self.seed("case", "recipe")
        self.seed("stop", "Recipe.")
        self.seed("before", "Outdated")
        self.seed("after", "[missing](gone.md)", extra="supersedes: before\n")
        p = (await self.call("cleanup-plan"))["plan"]
        self.assertEqual(p, (await self.call("cleanup-plan"))["plan"])
        self.assertEqual({a["slug"] for a in p["actions"]}, {"copy", "before"})
        self.assertEqual(p["flags"]["stale"], ["age-91"])
        self.assertIn("after", p["flags"]["dead_reference"])
        self.assertIn("age-90", p["flags"]["near_title"])

    async def test_b03_protection(self) -> None:
        self.pairs()
        for i, kind in enumerate(("ruling", "RULING", "RuLiNg", "ADR", "adr", "aDr")):
            self.seed("pin-" + str(i), "Recipe", kind=kind)
        self.seed("founder-note", "Recipe", author="founder")
        self.seed("linked", "Recipe")
        self.seed("pointer", "Recipe")
        self.seed("zz-last", "[see](linked.md)")
        mem = MemoryStore(self.org.root / "workspaces/other/memory")
        mem.write_entry(MemoryItem("MEM-001", "first", "First", "ops", "Advice"), "other")
        r = await self.client.post(self.base + "/agents/other/memory/entries/MEM-001/promote",
                                   json={"kb_slug": "pointer"})
        self.assertEqual(r.status_code, 200)
        p = (await self.call("cleanup-plan"))["plan"]
        self.assertEqual(len(p["protected"]), 9)
        p["actions"] = [edge(s, "canon", "duplicate") for s in [*p["protected"], "copy"]]
        receipt = await self.apply(p)
        self.assertEqual(receipt["counts"]["skipped"], 9)
        self.assertEqual([e["task_id"] for e in self.db.get_audit_logs_by_action("kb_retired")], ["kb:copy"])
        for slug in p["protected"]:
            self.assertTrue((self.root / (slug + ".md")).exists())
        (mem.root / "MEM-002-bad.md").write_text("broken")
        await self.call("cleanup-plan", 409)

    async def test_b04_locked_drift(self) -> None:
        self.pairs()
        p = (await self.call("cleanup-plan"))["plan"]
        async with self.org.kb_lock:
            task = asyncio.create_task(self.client.post(self.prefix + "cleanup-apply", params=self.manager, json=dict(plan=p, expect_digest=digest(p))))
            await asyncio.sleep(.02)
            self.assertFalse(task.done())
            path = self.root / "canon.md"
            path.write_bytes(path.read_bytes() + b" ")
        # Compare after the concurrent write in a separate request.
        self.assertEqual((await task).json()["detail"]["code"], "kb_plan_stale")
        await self.apply(p, 409)

    async def test_b05_invalid_graph(self) -> None:
        self.pairs()
        p = (await self.call("cleanup-plan"))["plan"]
        for edges in ([edge("old", "old")], [edge("old", "new"), edge("new", "old")],
                      [edge("old", "wrong"), edge("wrong", "right")], [edge("old", "absent")],
                      [edge("old", "right"), edge("old", "new")], [edge("old", "new", "duplicate")],
                      [edge("old", "new", "stale")], [edge("old", "new") | {"evidence": ""}]):
            refusal = await self.apply(dict(p, actions=p["actions"] + edges), 422)
            self.assertEqual(refusal["code"], "kb_plan_invalid")

    async def test_b06_cap(self) -> None:
        for n in range(31):
            for label in ("a", "b"):
                self.seed(f"{label}-{n}", str(n))
        p = (await self.call("cleanup-plan"))["plan"]
        self.assertEqual((await self.apply(p, 422))["code"], "kb_plan_over_cap")
        p["actions"].pop()
        result = await self.apply(p)
        self.assertEqual((result["counts"]["retired"], result["counts"]["remaining"]), (30, 1))
        self.assertEqual(len(list(self.root.glob(".retired/*/*.md"))), 30)
        p = (await self.call("cleanup-plan"))["plan"]
        self.assertEqual((await self.apply(p))["counts"]["retired"], 1)

    async def retire(self) -> dict:
        self.pairs()
        p = (await self.call("cleanup-plan"))["plan"]
        p["actions"] += [edge("old", "new", "superseded"), edge("wrong", "right")]
        return await self.apply(p, confirmation_ref="Synthetic review")

    async def test_b07_archives(self) -> None:
        result = await self.retire()
        self.assertEqual(result["counts"]["retired"], 3)
        self.assertEqual({p.stem for p in self.root.glob("*.md")}, {"_index", "canon", "new", "right"})
        events = self.db.get_audit_logs_by_action("kb_retired")
        self.assertEqual(len(events), 3)
        for row in events:
            data = row["payload"]
            self.assertEqual(set(data), set("v actor_id slug reason survivor_slug archive_id run_id before_sha256".split()))
            self.assertEqual((row["task_id"], row["agent"], data["run_id"]),
                             ("kb:" + data["slug"], "manager", result["run_id"]))
            folder = self.root / ".retired" / data["archive_id"]
            self.assertEqual(json.loads((folder / "manifest.json").read_text())["slug"], data["slug"])
            self.assertEqual(sha256((folder / (data["slug"] + ".md")).read_bytes()).hexdigest(), data["before_sha256"])
        self.assertEqual(self.db.get_audit_logs("kb:~cleanup")[0]["payload"]["confirmation_ref"], "Synthetic review")

    async def test_b08_visibility(self) -> None:
        await self.retire()
        url = self.base + "/kb"
        r = await self.client.get(url + "/wrong", headers={"X-HappyRanch-Surface": "cli"})
        self.assertEqual(r.status_code, 410)
        self.assertEqual(set(r.json()["detail"]), {"code", "survivor_slug", "archive_id"})
        self.assertEqual(r.json()["detail"]["survivor_slug"], "right")
        self.assertEqual((await self.client.get(url + "/missing")).status_code, 404)
        self.assertFalse(self.db.kb_view_stats())
        self.assertEqual((await self.client.get(url + "/search?q=wrong")).json()["hits"], [])
        self.assertNotIn("wrong", (self.root / "_index.md").read_text())
        body = dict(agent="worker", slug="wrong", title="Again", type="note", topic="ops", body="X", force_new_sibling=True)
        self.assertEqual((await self.client.post(url, json=body)).status_code, 409)
        self.assertEqual((await self.client.post(url + "/wrong", json=body)).status_code, 404)
        self.seed("wrong-2", "other")
        self.pending(1, "wrong")
        self.assertEqual((await self.call("import-plan"))["plan"]["allocations"][0]["slug"], "wrong-3")

    async def test_b09_restore(self) -> None:
        await self.retire()
        event = self.db.get_audit_logs("kb:wrong")[0]
        aid = event["payload"]["archive_id"]
        raw = (self.root / ".retired" / aid / "wrong.md").read_bytes()
        path = self.root / "wrong.md"
        path.write_bytes(raw)
        self.assertEqual((await self.call("restore", 409, archive_id=aid))["code"], "kb_restore_slug_occupied")
        path.unlink()
        receipt = await self.call("restore", archive_id=aid)
        state = self.snapshot()
        self.assertEqual(await self.call("restore", archive_id=aid), receipt)
        self.assertEqual(state, self.snapshot())
        self.assertEqual(path.read_bytes(), raw)
        self.assertTrue(raw.endswith("界\r\ntrailing spaces  ".encode()))
        self.assertEqual(self.db.get_audit_logs("kb:wrong")[-1]["payload"]["reverses_audit_id"], event["id"])
        p = (await self.call("cleanup-plan"))["plan"]
        p["actions"] = [edge("wrong", "right")]
        await self.apply(p)
        self.assertNotEqual(self.db.get_audit_logs("kb:wrong")[-1]["payload"]["archive_id"], aid)

    async def test_b10_admission(self) -> None:
        self.pairs()
        self.pending(1)
        self.pending(2)
        clean = (await self.call("cleanup-plan"))["plan"]
        clean["actions"].append(edge("wrong", "right"))
        imp = (await self.call("import-plan"))["plan"]
        store = store_for(self.org.root)
        for n, (p, value) in enumerate(((clean, "wrong 界"), (clean, "Reviewed E3"), (clean, "`canon` — canon"),
                                       (imp, "Rationale 2"), (imp, "oak-2"), (imp, "requested_slug: oak"),
                                       (imp, "`oak-2` — Entry 2"))):
            store.mutate("replace" if n else "create", "SYNTH_NAME", value, operation())
            self.assertEqual((await self.apply(p, 409))["code"], "org_secret_content_refused")
        store.mutate("replace", "SYNTH_NAME", "unrelated marker", operation())
        await self.apply(clean)
        aid = self.db.get_audit_logs("kb:wrong")[0]["payload"]["archive_id"]
        for value in ("wrong 界", "`wrong` — wrong"):
            store.mutate("replace", "SYNTH_NAME", value, operation())
            self.assertEqual((await self.call("restore", 409, archive_id=aid))["code"], "org_secret_content_refused")

    async def test_b11_inventory(self) -> None:
        for n in range(61):
            self.pending(n)
        p = (await self.call("import-plan"))["plan"]
        self.assertEqual(p, (await self.call("import-plan"))["plan"])
        self.assertEqual([a["id"] for a in p["allocations"]], list(range(1, 62)))
        self.assertEqual(p["counts"]["collisions"], 60)
        self.assertNotIn("Rationale", str(p))

    async def test_b12_digest(self) -> None:
        self.pending(1)
        p = (await self.call("import-plan"))["plan"]
        await self.call("import-apply", 422, plan=p)
        await self.call("import-apply", 409, plan=p, expect_digest="0" * 64)
        p["allocations"][0]["slug"] = "different"
        await self.apply(p, 409)
        p = (await self.call("import-plan"))["plan"]
        self.db.execute("UPDATE dream_kb_candidates SET rationale='changed'")
        self.db.commit()
        await self.apply(p, 409)
        self.pending(2)
        await self.apply(p, 409)

    async def test_b13_order(self) -> None:
        self.seed("oak", "original")
        (self.root / ".retired/older").mkdir(parents=True)
        (self.root / ".retired/older/oak-2.md").write_text("reserved")
        for n in (9, 21, 40):
            self.pending(n)
        before = rows(self.org, "dreams")
        p = (await self.call("import-plan"))["plan"]
        await self.apply(p)
        events = self.db.get_audit_logs("kb:~import")
        self.assertEqual(len(events), 1)
        self.assertEqual(rows(self.org, "dreams"), before)
        for i, owner in enumerate(("worker", "worker", "other"), 1):
            slug = f"oak-{i+2}"
            data = self.db.get_audit_logs("kb:" + slug)[0]["payload"]
            self.assertEqual((data["source"], data["author_id"], data["actor_id"], data["candidate_id"]),
                             ("import", owner, "manager", i))
            self.assertEqual(sha256((self.root / (slug + ".md")).read_bytes()).hexdigest(), data["revision_sha256"])
        self.assertFalse([c for c in self.db.list_dream_kb_candidates() if c.status == "pending"])
        await self.apply(p, 409)

    async def test_b14_failure_receipts(self) -> None:
        self.pairs()
        self.pending(1)
        self.pending(2)
        for kind, action, target in (("cleanup", "kb_retired", "wrong"), ("import", "kb_published", "oak-2")):
            p = (await self.call(kind + "-plan"))["plan"]
            if kind == "cleanup":
                p["actions"].append(edge("wrong", "right"))
            self.db.execute(f"CREATE TEMP TRIGGER stop_kb BEFORE INSERT ON audit_log WHEN NEW.action='{action}' "
                            f"AND NEW.task_id='kb:{target}' BEGIN SELECT RAISE(ABORT,'synthetic'); END")
            self.assertEqual((await self.apply(p, 500))["committed"], 1)
            self.assertFalse(self.db.get_audit_logs("kb:~" + kind))
            self.db.execute("DROP TRIGGER stop_kb")
            await self.apply(p)
            self.assertEqual(len(self.db.get_audit_logs_by_action(action)), 2)
        self.assertEqual(len(list(self.root.glob(".retired/*/*.md"))), 2)
        self.assertFalse((self.root / "oak-3.md").exists())

    async def test_b15_cli(self) -> None:
        self.pairs()
        parser = argparse.ArgumentParser()
        kb.register(parser.add_subparsers())
        loop = asyncio.get_running_loop()
        paths = []

        def post(path: str, **kwargs: object) -> object:
            paths.append(path)
            return asyncio.run_coroutine_threadsafe(self.client.post(path, **kwargs), loop).result()

        def invoke(*args: str) -> dict:
            with redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()), patch.object(
                    kb.OpcClient, "from_env", return_value=SimpleNamespace(post=post)):
                parsed = parser.parse_args(["kb", *args, "--org", "alpha", "--session-id", "synthetic-manager"])
                parsed.func(parsed)
                return json.loads(out.getvalue())

        plan = str(self.tmp / "plan.json")
        result = await asyncio.to_thread(invoke, "cleanup", "--out", plan)
        await asyncio.to_thread(invoke, "cleanup", "--from-file", plan, "--apply", "--expect-digest", result["digest"])
        await asyncio.to_thread(invoke, "restore", self.db.get_audit_logs("kb:copy")[0]["payload"]["archive_id"])
        self.pending(1)
        imp = await asyncio.to_thread(invoke, "import-legacy", "--dry-run", "--out", plan)
        await asyncio.to_thread(invoke, "import-legacy", "--apply", "--from-file", plan, "--expect-digest", imp["digest"])
        self.assertEqual(paths, [self.prefix + op for op in
            ("cleanup-plan", "cleanup-apply", "restore", "import-plan", "import-apply")])
