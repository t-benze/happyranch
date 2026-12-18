"""THR-438 B01–B15. Ordinary ASGI app, synthetic credentials and isolated SQLite."""
from __future__ import annotations

import argparse
import asyncio
from collections.abc import Iterator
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
from runtime.daemon import dream_inputs
from runtime.infrastructure.kb_store import KBStore
from runtime.org_secrets.names import SecretError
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
        self.org.sessions.set_active("TASK-test", "manager", "foreign", org_slug="beta")
        self.org.sessions.set_active("TASK-recovery", "manager", "recovery", org_slug="alpha")
        self.db.insert_task(TaskRecord(id="TASK-recovery", assigned_agent="manager", team="retiring",
            brief="Recovery", status=TaskStatus.IN_PROGRESS, current_session_id="recovery"))
        self.assertTrue(self.org.sessions.mark_recovery_session("TASK-recovery", "manager", "recovery"))
        for op in ("cleanup-plan", "cleanup-apply", "import-plan", "import-apply", "restore"):
            r = await self.client.post(self.prefix + op, headers={"Authorization": ""}, json={})
            self.assertEqual(r.status_code, 401)
            for proof in ({"session_id": "synthetic-worker"}, {"session_id": "stale"}, {"agent": "manager"},
                          {"session_id": "foreign"}, {"session_id": "recovery"},
                          {"session_id": ""}, {"thread_id": "partial"}, {"invocation_token": "synthetic"}):
                await self.call(op, 403, params=proof)
            await self.call(op, 403, params={}, agent="founder")
        await self.call("cleanup-plan", params={})
        self.pending(1)
        p = (await self.call("import-plan"))["plan"]
        await self.apply(dict(p, org="beta"), 409)
        await self.apply(p, params={})
        self.assertEqual(self.db.get_audit_logs("kb:oak")[0]["agent"], "founder")
        p = (await self.call("cleanup-plan", params={}))["plan"]
        p["org"] = "beta"
        await self.apply(p, 409)
        p = (await self.call("cleanup-plan"))["plan"]
        await self.apply(p, params={})
        self.assertEqual(self.db.get_audit_logs("kb:copy")[0]["agent"], "founder")
        for slug in ("cleanup", "restore", "import-legacy"):
            self.seed(slug, slug)
            self.assertEqual((await self.client.get(self.base + "/kb/" + slug)).json()["body"], slug)

    async def test_preview_cannot_apply_via_import(self) -> None:
        self.pairs()
        plan = (await self.call("cleanup-plan"))["plan"]
        self.assertEqual([a["slug"] for a in plan["actions"]], ["copy"])
        before = self.snapshot()
        await self.call("restore", 422, plan=plan, expect_digest=digest(plan))
        await self.call("cleanup-apply", 422, plan=plan)
        await self.call("import-apply", 409, plan=plan, expect_digest=digest(plan))
        self.assertEqual(self.snapshot(), before)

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

    async def test_b02_delimited_prose(self) -> None:
        self.pairs()
        for slug, text in (("warning", "Do not use in production."), ("mapping", "Warning: unsafe"),
                           ("mixed", "title: Copy\nwarning: unsafe"), ("broken", "title: [")):
            self.seed(slug, f"---\n{text}\n---\nRecipe")
        p = (await self.call("cleanup-plan"))["plan"]
        with self.subTest(check="automatic"):
            self.assertEqual([a["slug"] for a in p["actions"]], ["copy"])
        with self.subTest(check="manual"):
            p["actions"] = [edge("warning", "canon", "duplicate")]
            self.assertEqual((await self.call("cleanup-plan", 422, plan=p))["code"], "kb_plan_invalid")
            self.assertEqual((await self.apply(p, 422))["code"], "kb_plan_invalid")

    async def test_b03_reference_forms(self) -> None:
        self.pairs()
        self.seed("reader", "[the recipe][rule]\n\n[rule]: ./copy.md\n\n"
                            "See happyranch kb get --org=alpha wrong.")
        p = (await self.call("cleanup-plan"))["plan"]
        with self.subTest(check="preview"):
            self.assertEqual(p["protected"], ["copy", "wrong"])
        p["actions"] = [edge("copy", "canon", "duplicate"), edge("wrong", "right")]
        receipt = await self.apply(p)
        self.assertEqual((receipt["counts"]["skipped"], receipt["counts"]["retired"]), (2, 0))
        self.assertFalse(self.db.get_audit_logs_by_action("kb_retired"))
        for slug in ("copy", "wrong"):
            self.assertTrue((self.root / f"{slug}.md").is_file())

    async def test_b03_nested_and_encoded_links(self) -> None:
        self.pairs()
        self.seed("reader", "> [the recipe][rule]\n>\n> [rule]: ./copy\n\n[previous](./%77rong)")
        p = (await self.call("cleanup-plan"))["plan"]
        with self.subTest(check="preview"):
            self.assertEqual(p["protected"], ["copy", "wrong"])
        p["actions"] = [edge("copy", "canon", "duplicate"), edge("wrong", "right")]
        result = await self.apply(p)
        self.assertEqual((result["counts"]["skipped"], result["counts"]["retired"]), (2, 0))
        self.assertFalse(self.db.get_audit_logs_by_action("kb_retired"))
        for slug in ("copy", "wrong"):
            self.assertEqual((await self.client.get(self.base + "/kb/" + slug)).status_code, 200)

    async def test_b03_rendered_links(self) -> None:
        self.pairs()
        url = self.base + "/kb"
        for n, body in enumerate(("[current](/orgs/alpha/kb/%63opy)", "[old](./&#111;ld)",
                                  "[previous][use this]\n\n[use\nthis]: ./wrong")):
            result = await self.client.post(url, json=dict(agent="worker", slug=f"reader-{n}",
                title=f"Reader {n}", type="note", topic="ops", body=body, force_new_sibling=True))
            self.assertEqual(result.status_code, 200)
        p = (await self.call("cleanup-plan"))["plan"]
        with self.subTest(check="preview"):
            self.assertEqual(p["protected"], ["copy", "old", "wrong"])
        p["actions"] = [edge("copy", "canon", "duplicate"), edge("wrong", "right"), edge("old", "new", "superseded")]
        counts = (await self.apply(p))["counts"]
        with self.subTest(check="apply"):
            self.assertEqual((counts["skipped"], counts["retired"]), (3, 0))
        for slug in ("copy", "old", "wrong"):
            with self.subTest(slug=slug):
                self.assertEqual((await self.client.get(url + "/" + slug)).status_code, 200)
        self.assertFalse(self.db.get_audit_logs_by_action("kb_retired"))

    async def test_b03_link_variants(self) -> None:
        self.pairs()
        for body in (
            "[x](/orgs/alpha/%6bb/%63op%79?view=1#top)",
            "See https://example.org/orgs/alpha/KB/%63opy.",
            "[x](../kb/&#x63;opy#top)",
            "[x](<&period;&sol;%63opy.md> \"title\")",
            "[x](./&#37;63opy)",
            "[x][USE\t This]\n\n> - [use\n>   this]:\n>     ./&#99;opy",
            "[Use &amp; &#49;][]\n\n[use &amp; &#49;]: <./&#x63;opy>",
            "[Straße]\n\n[STRASSE]: ./&#99;opy",
            "[x][a & b]\n\n[a &amp; b]: ./&#99;opy",
            "[x][rule]\n\n[rule]: https://example.org\n[rule]: ./&#99;opy",
        ):
            with self.subTest(body=body):
                self.seed("reader", body)
                p = (await self.call("cleanup-plan"))["plan"]
                self.assertEqual(p["protected"], ["copy"])
                self.assertEqual((await self.apply(p))["counts"]["skipped"], 1)
        self.assertFalse(self.db.get_audit_logs_by_action("kb_retired"))

    async def test_b03_slug_tokens(self) -> None:
        self.seed("canon", "Recipe")
        self.seed("copy", "Recipe")
        self.seed("spare", "A different note")
        for body in (
            "**https://example.org/orgs/alpha/kb/%63opy**",
            "| doc |\n| --- |\n|https://example.org/orgs/alpha/kb/%63opy|",
            "See https://example.org/orgs/alpha/kb/%63opy]",
            "Please copy the text.",
            "Encoded\r&amp;#37;2563opy!",
        ):
            with self.subTest(body=body):
                self.seed("reader", body + "\nspare-part unspare spare2")
                p = (await self.call("cleanup-plan"))["plan"]
                self.assertEqual([a["slug"] for a in p["actions"]], ["copy"])
                self.assertEqual(p["protected"], ["copy"])
                self.assertEqual(p["protection_reasons"]["copy"], "slug_token")
                counts = (await self.apply(p))["counts"]
                self.assertEqual((counts["skipped"], counts["retired"]), (1, 0))
                self.assertEqual((await self.client.get(self.base + "/kb/%63opy")).status_code, 200)
                self.assertFalse(self.db.get_audit_logs_by_action("kb_retired"))

    async def test_b02_legacy_pointer(self) -> None:
        self.seed("oak", "ordinary")
        path = self.seed("oak\n", "historical", title="Legacy")
        path.write_text(path.read_text().replace("slug: oak\n\n", 'slug: "oak\\n"\n'))
        mem = MemoryStore(self.org.root / "workspaces/other/memory")
        mem.write_entry(MemoryItem("MEM-001", "first", "First", "ops", "Advice"), "other")
        mem.promote("MEM-001", "oak\n", "other")
        self.assertEqual(mem.read_entry("MEM-001").promoted_to, "oak\n")
        for op in ("cleanup-plan", "import-plan"):
            with self.subTest(op=op):
                p = (await self.call(op))["plan"]
                self.assertEqual((p["pointers"], p["protected"]), (["oak\n"], ["oak\n"]))
        r = await self.client.post(self.base + "/kb", json=dict(agent="worker", slug="elm\n",
            title="Elm", type="note", topic="ops", body="New"))
        self.assertEqual((r.status_code, r.json()["detail"]["code"]), (400, "invalid_slug"))
        mem.write_entry(MemoryItem("MEM-002", "bad", "Bad", "ops", "Advice"), "other")
        mem.promote("MEM-002", "oak\n\n", "other")
        for op in ("cleanup-plan", "import-plan"):
            self.assertEqual((await self.call(op, 409))["code"], "kb_plan_stale")

    async def test_b02_legacy_names(self) -> None:
        for slug, twin in (("oak", "canon"), ("ash", "zinc")):
            self.seed(twin, twin)
            path = self.seed(slug + "\n", twin)
            path.write_text(path.read_text().replace(f"slug: {slug}\n\n", f'slug: "{slug}\\n"\n'))
            entry = await self.client.get(self.base + "/kb/" + slug + "%0A")
            self.assertEqual(entry.json()["slug"], slug + "\n")
        self.pending(1)
        for op in ("cleanup-plan", "import-plan"):
            with self.subTest(op=op):
                p = (await self.call(op))["plan"]
                self.assertEqual(p["protected"], ["ash\n", "canon", "oak\n", "zinc"])
                self.assertEqual(p["protection_reasons"], {
                    "ash\n": "non_actionable", "oak\n": "non_actionable",
                    "canon": "slug_token", "zinc": "slug_token",
                })
                self.assertEqual(p["actions"], [])

    async def test_b08_collection_names(self) -> None:
        url = self.base + "/kb"
        for slug, twin in (("search", "canon"), ("stats", "zinc")):
            self.seed(twin, twin)
            body = dict(agent="worker", slug=slug, title=slug, type="note", topic="ops",
                        body=twin, force_new_sibling=True, supersedes=twin)
            self.assertEqual((await self.client.post(url, json=body)).status_code, 200)
        self.assertIn("entries", (await self.client.get(url + "/stats")).json())
        self.assertIn("hits", (await self.client.get(url + "/search?q=zinc")).json())
        self.seed("spare", "Spare", extra="supersedes: search\n")
        p = (await self.call("cleanup-plan"))["plan"]
        with self.subTest(check="automatic"):
            self.assertEqual(p["actions"], [])
            self.assertEqual(p["protected"], ["canon", "search", "stats", "zinc"])
            self.assertEqual(p["protection_reasons"], {
                "search": "non_actionable", "stats": "non_actionable",
                "canon": "slug_token", "zinc": "slug_token",
            })
        for source, target in (("search", "canon"), ("spare", "stats")):
            with self.subTest(source=source):
                bad = dict((await self.call("cleanup-plan"))["plan"], actions=[edge(source, target)])
                self.assertEqual((await self.call("cleanup-plan", 422, plan=bad))["code"], "kb_plan_invalid")
                self.assertEqual((await self.apply(bad, 422))["code"], "kb_plan_invalid")
        await self.apply(dict(p, actions=[edge("spare", "canon")]))
        retired = await self.client.get(url + "/spare")
        self.assertEqual(retired.status_code, 410)
        target = retired.json()["detail"]["survivor_slug"]
        self.assertEqual((await self.client.get(url + "/" + target)).json()["slug"], "canon")

    async def test_b03_protection(self) -> None:
        self.pairs()
        for i, kind in enumerate(("ruling", "RULING", "RuLiNg", "ADR", "adr", "aDr")):
            self.seed("pin-" + str(i), "Recipe", kind=kind)
        self.seed("founder-note", "Recipe", author="founder")
        self.seed("linked", "Recipe")
        self.seed("pointer", "Recipe")
        self.seed("wiki", "Recipe")
        self.seed("scheme", "Recipe")
        self.seed("related", "Recipe")
        self.seed("zz-last", "[see](linked.md) [[kb:wiki]] [other](kb://scheme)", extra="related_entries: [related]\n")
        for n in range(65):
            self.seed(f"page-{n}", f"distinct {n}")
        mem = MemoryStore(self.org.root / "workspaces/other/memory")
        mem.write_entry(MemoryItem("MEM-001", "first", "First", "ops", "Advice"), "other")
        r = await self.client.post(self.base + "/agents/other/memory/entries/MEM-001/promote",
                                   json={"kb_slug": "pointer"})
        self.assertEqual(r.status_code, 200)
        p = (await self.call("cleanup-plan"))["plan"]
        self.assertEqual(len(p["protected"]), 12)
        p["actions"] = [edge(s, "canon", "duplicate") for s in [*p["protected"], "copy"]]
        reviewed = (await self.call("cleanup-plan", plan=p))["plan"]
        self.assertEqual(reviewed["protected"], p["protected"])
        self.assertEqual(reviewed["actions"], p["actions"])
        receipt = await self.apply(p)
        self.assertEqual(receipt["counts"]["skipped"], 12)
        self.assertEqual([e["task_id"] for e in self.db.get_audit_logs_by_action("kb_retired")], ["kb:copy"])
        for slug in p["protected"]:
            self.assertTrue((self.root / (slug + ".md")).exists())
        current = (await self.call("cleanup-plan"))["plan"]
        (mem.root / "MEM-002-bad.md").write_text("broken")
        await self.apply(current, 409)
        await self.call("cleanup-plan", 409)

    async def test_b04_locked_drift(self) -> None:
        self.pairs()
        self.pending(1)
        for kind in ("import", "cleanup"):
            p = (await self.call(kind + "-plan"))["plan"]
            async with self.org.kb_lock:
                task = asyncio.create_task(self.client.post(self.prefix + kind + "-apply", params=self.manager,
                                                            json=dict(plan=p, expect_digest=digest(p))))
                await asyncio.sleep(.02)
                self.assertFalse(task.done())
                path = self.root / "canon.md"
                path.write_bytes(path.read_bytes() + b" ")
            after = self.snapshot()
            self.assertEqual((await task).json()["detail"]["code"], "kb_plan_stale")
            self.assertEqual(after, self.snapshot())
            await self.apply(p, 409)

        # Queue retirement ahead of promotion while both wait for the DB gate.
        p = (await self.call("cleanup-plan"))["plan"]
        mem = MemoryStore(self.org.root / "workspaces/worker/memory")
        mem.write_entry(MemoryItem("MEM-001", "race", "Race", "ops", "Advice"), "worker")
        async with self.org.db_lock:
            retire = asyncio.create_task(self.apply(p))
            for _ in range(100):
                if self.org.teams_lock.locked():
                    break
                await asyncio.sleep(.01)
            self.assertTrue(self.org.teams_lock.locked())
            promote = asyncio.create_task(self.client.post(self.base + "/agents/worker/memory/entries/MEM-001/promote",
                                                         json={"kb_slug": "copy"}))
            await asyncio.sleep(.04)
        await retire
        self.assertEqual((await promote).status_code, 404)
        self.assertIsNone(mem.read_entry("MEM-001").promoted_to)

    async def test_b04_promotion_refusal(self) -> None:
        self.pairs()
        await self.apply((await self.call("cleanup-plan"))["plan"])
        workspace = self.org.root / "workspaces/worker"
        legacy = workspace / "learnings"
        (workspace / "memory").rename(legacy)
        before = {p.name: p.read_bytes() for p in legacy.iterdir()}
        for target in ("copy", "missing"):
            r = await self.client.post(self.base + "/agents/worker/memory/entries/MEM-001/promote",
                                       json={"kb_slug": target})
            self.assertEqual((r.status_code, r.json()["detail"]["error"]), (404, "kb_slug_not_found"))
            self.assertFalse((workspace / "memory").exists())
            self.assertEqual({p.name: p.read_bytes() for p in legacy.iterdir()}, before)
        self.assertFalse(self.db.get_audit_logs_by_action("memory_promoted"))

    async def test_b07_supersedes_edit(self) -> None:
        self.seed("old", "Original")
        self.seed("other", "Unrelated")
        url = self.base + "/kb"
        body = dict(agent="worker", slug="new", title="New", topic="ops", type="note",
                    body="Replacement", supersedes="old")
        self.assertEqual((await self.client.post(url, json=body)).status_code, 200)
        before = (self.root / "new.md").read_bytes()
        p = (await self.call("cleanup-plan"))["plan"]
        self.assertEqual([a["slug"] for a in p["actions"]], ["old"])
        await self.apply(p)
        for path, change in (("/other", {"slug": "other"}), ("/new", {"supersedes": "missing"}),
                             ("", {"slug": "extra", "force_new_sibling": True})):
            r = await self.client.post(url + path, json=body | change)
            self.assertEqual((r.status_code, r.json()["detail"]["code"]), (400, "invalid_supersedes"))
        r = await self.client.post(url + "/new", json=body | {"body": "Revised"})
        self.assertEqual(r.status_code, 200, r.text)
        saved = (await self.client.get(url + "/new")).json()
        self.assertEqual((saved["supersedes"], saved["body"].strip()), ("old", "Revised"))
        audit, = self.db.get_audit_logs_by_action("kb_updated")
        self.assertEqual(audit["task_id"], "kb:new")
        self.assertEqual(audit["payload"]["before_sha256"], sha256(before).hexdigest())
        self.assertEqual(audit["payload"]["revision_sha256"], sha256((self.root / "new.md").read_bytes()).hexdigest())

    async def test_b05_invalid_graph(self) -> None:
        self.pairs()
        p = (await self.call("cleanup-plan"))["plan"]
        for edges in ([edge("old", "old")], [edge("old", "new"), edge("new", "old")],
                      [edge("old", "wrong"), edge("wrong", "right")], [edge("old", "absent")],
                      [edge("old", "right"), edge("old", "new")], [edge("old", "new", "duplicate")],
                      [edge("old", "new", "stale")], [edge("old", "new") | {"evidence": ""}]):
            refusal = await self.call("cleanup-plan", 422, plan=dict(p, actions=p["actions"] + edges))
            self.assertEqual(refusal["code"], "kb_plan_invalid")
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
        self.pairs()
        self.seed("wrong", "Vanished77", extra=f"authored_at: '{datetime.now(timezone.utc).isoformat()}'\n")
        url = self.base + "/kb"
        async def visibility(expected: int) -> None:
            self.assertTrue(await self.org.dashboard_projection.warm(self.db, KBStore(self.root), self.org.teams))
            projection = (await self.client.get(self.base + "/dashboard/summary")).json()
            self.assertEqual(projection["narrative_counts"]["kb_added_today"], expected)
            self.assertEqual(sum(x["meta"] == "wrong" for x in projection["updates_this_week"]), expected)
            self.assertEqual(sum(e["slug"] == "wrong" for e in (await self.client.get(url)).json()["entries"]), expected)
            for query, count in (("Vanished77", expected), ("right", 1)):
                search = await self.client.post(self.base + "/agents/worker/memory/entries/search",
                                               json={"query": query, "include_kb": True})
                self.assertEqual(len(search.json()["hits"]), count)
                self.assertEqual(len((await self.client.get(url + "/search?q=" + query)).json()["hits"]), count)
        await visibility(1)
        p = (await self.call("cleanup-plan"))["plan"]
        p["actions"].append(edge("wrong", "right"))
        await self.apply(p)
        self.assertEqual((await self.client.post(url + "/reindex")).status_code, 200)
        await visibility(0)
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

    async def test_b09_bare_cr_archive(self) -> None:
        self.seed("canon", "one\ntwo")
        path = self.seed("copy", "one\ntwo")
        raw = path.read_bytes().replace(b"\n", b"\r")
        path.write_bytes(raw)
        plan = (await self.call("cleanup-plan"))["plan"]
        self.assertEqual(plan["active"]["copy"], sha256(raw).hexdigest())
        self.assertEqual([a["slug"] for a in plan["actions"]], ["copy"])
        result = await self.apply(plan)
        self.assertEqual(result["counts"]["retired"], 1)
        url = self.base + "/kb/copy"
        retired = await self.client.get(url)
        self.assertEqual(retired.status_code, 410)
        aid = retired.json()["detail"]["archive_id"]
        self.assertEqual((self.root / ".retired" / aid / path.name).read_bytes(), raw)
        receipt = await self.call("restore", archive_id=aid)
        self.assertEqual(path.read_bytes(), raw)
        self.assertEqual((await self.client.get(url)).status_code, 200)
        before = self.snapshot()
        self.assertEqual(await self.call("restore", archive_id=aid), receipt)
        self.assertEqual(self.snapshot(), before)
        move, reversal = self.db.get_audit_logs("kb:copy")
        self.assertEqual((move["action"], reversal["action"]), ("kb_retired", "kb_restored"))
        self.assertEqual(reversal["payload"]["reverses_audit_id"], move["id"])

    async def test_b09_parsed_title_admission(self) -> None:
        self.seed("canon", "Recipe")
        # The stored spelling passes a raw-only check, but the parsed title
        # would fail admission when restoring into the original index.
        self.seed("copy", "Recipe", title=r'"Synthetic\x20marker"')
        store_for(self.org.root).mutate("create", "SYNTH_NAME", "Synthetic marker", operation())
        refusal = await self.call("cleanup-plan", 409)
        self.assertEqual(refusal["code"], "org_secret_content_refused")

    async def interrupted_projection(self) -> tuple[str, Path]:
        self.pairs()
        p = (await self.call("cleanup-plan"))["plan"]
        aid, = (await self.apply(p))["archives"]
        archived = self.root / ".retired" / aid / "copy.md"
        unlink = Path.unlink

        def fail_archive(path: Path, *args: object, **kwargs: object) -> None:
            if path == archived:
                raise OSError("synthetic unlink failure")
            unlink(path, *args, **kwargs)

        with patch.object(Path, "unlink", fail_archive):
            failure = await self.call("restore", 500, archive_id=aid)
        self.assertEqual((failure["stage"], failure["committed"]), ("restore_projection", 1))
        self.assertTrue(archived.samefile(self.root / "copy.md"))
        return aid, archived

    async def test_b09_projection_retry(self) -> None:
        aid, archived = await self.interrupted_projection()
        receipt = await self.call("restore", archive_id=aid)
        with self.subTest(check="unlink"):
            self.assertFalse(archived.exists())
        with self.subTest(check="index"):
            self.assertIn("`copy`", (self.root / "_index.md").read_text())
        self.assertEqual(await self.call("restore", archive_id=aid), receipt)
        self.assertEqual([e["payload"] for e in self.db.get_audit_logs_by_action("kb_restored")], [receipt])

    async def test_b09_current_generation(self) -> None:
        _, leftover = await self.interrupted_projection()
        url = self.base + "/kb/copy"
        edit = dict(agent="worker", slug="copy", title="Copy", topic="ops", type="note", body="Edited")
        self.assertEqual((await self.client.post(url, json=edit)).status_code, 200)
        revised = (self.root / "copy.md").read_bytes()
        p = (await self.call("cleanup-plan"))["plan"]
        p["actions"] = [edge("copy", "right")]
        self.db.execute("CREATE TEMP TRIGGER stop_move BEFORE INSERT ON audit_log WHEN NEW.action='kb_retired' "
                        "BEGIN SELECT RAISE(ABORT,'synthetic'); END")
        self.assertEqual((await self.apply(p, 500))["stage"], "retirement_audit")
        self.db.execute("DROP TRIGGER stop_move")
        current, = [path for path in self.root.glob(".retired/*/copy.md") if path != leftover]
        glob = Path.glob

        def old_first(path: Path, pattern: str) -> Iterator[Path]:
            return iter(sorted(glob(path, pattern), key=lambda item: item != leftover))

        with patch.object(Path, "glob", old_first):
            for phase in ("unaudited", "audited"):
                if phase == "audited":
                    self.assertEqual((await self.apply(p))["archives"], [current.parent.name])
                response = await self.client.get(url)
                self.assertEqual(response.status_code, 410)
                link = response.json()["detail"]
                with self.subTest(phase=phase):
                    self.assertEqual((link["archive_id"], link["survivor_slug"]), (current.parent.name, "right"))
        await self.call("restore", archive_id=link["archive_id"])
        self.assertEqual((await self.client.get(url)).status_code, 200)
        self.assertEqual((self.root / "copy.md").read_bytes(), revised)
        self.assertEqual(len(self.db.get_audit_logs_by_action("kb_restored")), 2)

    async def test_b10_reversal_key(self) -> None:
        # TASK-22483: only the reversal field name matches, even with a bare-CR file.
        self.seed("canon", "one\ntwo")
        path = self.seed("copy", "one\ntwo")
        raw = path.read_bytes().replace(b"\n", b"\r")
        path.write_bytes(raw)
        KBStore(self.root).regenerate_index()
        store = store_for(self.org.root)
        store.mutate("create", "SYNTH_NAME", "verses_aud", operation())
        preview = await self.call("cleanup-plan")
        self.assertEqual([a["slug"] for a in preview["plan"]["actions"]], ["copy"])
        refusal = await self.call("cleanup-apply", 409, plan=preview["plan"], expect_digest=preview["digest"])
        self.assertEqual(refusal["code"], "org_secret_content_refused")
        self.assertNotIn("verses_aud", str(refusal))
        store.mutate("replace", "SYNTH_NAME", "unrelated marker", operation())
        aid, = (await self.apply(preview["plan"]))["archives"]
        await self.call("restore", archive_id=aid)
        self.assertEqual(path.read_bytes(), raw)

    async def test_b10_reversal_json(self) -> None:
        self.pairs()
        plan = (await self.call("cleanup-plan"))["plan"]
        plan["actions"].append(edge("wrong", "right"))
        # Match only canonical JSON on the second reversal, including its real audit ID.
        last = self.db.execute("SELECT COALESCE(MAX(id), 0) FROM audit_log").fetchone()[0]
        marker = f'"reverses_audit_id":{last + 2},"revision_sha256":"{plan["active"]["wrong"]}"'
        store = store_for(self.org.root)
        store.mutate("create", "SYNTH_NAME", marker, operation())
        self.assertEqual((await self.apply(plan, 409))["code"], "org_secret_content_refused")
        store.mutate("replace", "SYNTH_NAME", "unrelated marker", operation())
        _, aid = (await self.apply(plan))["archives"]
        receipt = await self.call("restore", archive_id=aid)
        self.assertIn(marker, json.dumps(receipt, sort_keys=True, separators=(",", ":")))

    async def test_b10_single_restore_index(self) -> None:
        for slug in ("alpha", "bravo", "charlie", "delta"):
            self.seed(slug, "Shared rule")
        KBStore(self.root).regenerate_index()
        plan = (await self.call("cleanup-plan"))["plan"]
        plan["actions"] = [edge("bravo", "alpha"), edge("charlie", "alpha")]
        # Only restoring bravo alone puts its title directly above delta.
        marker = "bravo\n- `delta`"
        store = store_for(self.org.root)
        store.mutate("create", "SYNTH_NAME", marker, operation())
        preview = await self.call("cleanup-plan", plan=plan)
        refusal = await self.apply(preview["plan"], 409)
        self.assertEqual(refusal["code"], "org_secret_content_refused")
        self.assertNotIn(marker, refusal["message"])
        store.mutate("replace", "SYNTH_NAME", "unrelated marker", operation())
        bravo, _ = (await self.apply(preview["plan"]))["archives"]
        await self.call("restore", archive_id=bravo)
        self.assertIn(marker, (self.root / "_index.md").read_text())

    async def test_b10_admission(self) -> None:
        self.pairs()
        self.pending(1)
        self.pending(2)
        clean = (await self.call("cleanup-plan"))["plan"]
        clean["actions"].append(edge("wrong", "right"))
        imp = (await self.call("import-plan"))["plan"]
        store = store_for(self.org.root)
        with patch.object(store, "_read", side_effect=SecretError("store_unavailable", 503)):
            self.assertEqual((await self.call("cleanup-plan", 503, plan=clean))["code"], "store_unavailable")
            self.assertEqual((await self.apply(clean, 503))["code"], "store_unavailable")
        for n, (p, value) in enumerate(((clean, "wrong 界"), (clean, "Reviewed E3"), (clean, "`canon` — canon"),
                                       (imp, "Rationale 2"), (imp, "oak-2"), (imp, "requested_slug: oak"),
                                       (imp, "`oak-2` — Entry 2"))):
            store.mutate("replace" if n else "create", "SYNTH_NAME", value, operation())
            if p is clean:
                refusal = await self.call("cleanup-plan", 409, plan=p)
                self.assertEqual(refusal["code"], "org_secret_content_refused")
            self.assertEqual((await self.apply(p, 409))["code"], "org_secret_content_refused")
        store.mutate("replace", "SYNTH_NAME", "unrelated marker", operation())
        await self.apply(clean)
        aid = self.db.get_audit_logs("kb:wrong")[0]["payload"]["archive_id"]
        for value in ("wrong 界", "`wrong` — wrong"):
            store.mutate("replace", "SYNTH_NAME", value, operation())
            self.assertEqual((await self.call("restore", 409, archive_id=aid))["code"], "org_secret_content_refused")

    async def test_b11_inventory(self) -> None:
        for n in range(201):
            self.pending(n)
        p = (await self.call("import-plan"))["plan"]
        self.assertEqual(p, (await self.call("import-plan"))["plan"])
        self.assertEqual([a["id"] for a in p["allocations"]], list(range(1, 202)))
        self.assertEqual(p["counts"]["collisions"], 200)
        self.assertNotIn("Rationale", str(p))
        await self.apply(p)
        end = datetime.now(timezone.utc) + timedelta(seconds=1)
        prompt = dream_inputs.assemble("", "", SimpleNamespace(window_start=end-timedelta(hours=1),
            window_end=end, agent_name="manager"), self.org.root / "workspaces/manager", "", self.db, 200)
        self.assertLessEqual(len(prompt.encode()), 65536)
        self.assertIn("audit omitted", prompt)
        self.assertLessEqual(prompt.count("kb_published") + prompt.count("kb_import_completed"), 200)
        self.assertNotIn("Rationale", prompt)
        self.assertFalse(self.db.get_audit_logs_by_action("dream_completed"))

    async def test_b11_line_endings(self) -> None:
        self.seed("canon", "first\nsecond")
        self.pending(1)
        self.db.execute("UPDATE dream_kb_candidates SET body_markdown='first\r\nsecond'")
        self.db.commit()
        projection = (await self.call("import-plan"))["plan"]
        expected = [dict(slug="oak", survivor_slug="canon", reason="duplicate")]
        with self.subTest(check="projection"):
            self.assertEqual(projection["actions"], expected)
        await self.apply(projection)
        cleanup = (await self.call("cleanup-plan"))["plan"]
        with self.subTest(check="no-new-pair"):
            self.assertEqual(cleanup["actions"], projection["actions"])
        body = dict(agent="worker", slug="zebra", title="Zebra", topic="ops", type="note",
                    body="first\rsecond", force_new_sibling=True)
        self.assertEqual((await self.client.post(self.base + "/kb", json=body)).status_code, 200)
        p = (await self.call("cleanup-plan"))["plan"]
        with self.subTest(check="posted"):
            self.assertEqual(p["actions"], expected + [dict(slug="zebra", survivor_slug="canon", reason="duplicate")])
        for slug, ending in (("oak", b"\r\n"), ("zebra", b"\r")):
            raw = (self.root / f"{slug}.md").read_bytes()
            self.assertTrue(raw.endswith(b"first" + ending + b"second\n"))
            self.assertEqual(p["active"][slug], sha256(raw).hexdigest())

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
        # An incomplete legacy acceptance lacks the new requested_slug stamp.
        # Never allocate a second copy while that prior effect is unresolved.
        self.seed("oak", "Independent edit", extra="source_task: DREAM-001\n", kind="precedent", title="Entry 1")
        self.assertEqual((await self.call("import-plan"))["plan"]["allocations"][0]["slug"], "oak-2")
        for body in ("Rule 1", "Rule 1\n"):
            self.seed("oak", body, extra="source_task: DREAM-001\n", kind="precedent", title="Entry 1")
            await self.call("import-plan", 409)

    async def test_b12_blank_line_accept(self) -> None:
        self.pending(1)
        for body in ("\nRule 1", "\n\nRule 1\n", "\r\nRule 1\r\n"):
            with self.subTest(body=body):
                self.db.execute("UPDATE dream_kb_candidates SET body_markdown=?", (body,))
                self.db.commit()
                self.seed("oak", "Rule 1\n", extra="source_task: DREAM-001\n", kind="precedent", title="Entry 1")
                plan = (await self.call("import-plan"))["plan"]
                self.assertEqual(plan["allocations"][0]["slug"], "oak-2")
                self.seed("oak", body if body.endswith("\n") else body + "\n",
                          extra="source_task: DREAM-001\n", kind="precedent", title="Entry 1")
                self.assertEqual((await self.call("import-plan", 409))["code"], "kb_plan_stale")
                self.assertFalse((self.root / "oak-2.md").exists())
                self.assertFalse(self.db.get_audit_logs_by_action("kb_published"))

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
        published = self.db.execute("SELECT task_id FROM audit_log WHERE action='kb_published' ORDER BY id").fetchall()
        self.assertEqual([row[0] for row in published], ["kb:oak-3", "kb:oak-4", "kb:oak-5"])
        for i, owner in enumerate(("worker", "worker", "other"), 1):
            slug = f"oak-{i+2}"
            data = self.db.get_audit_logs("kb:" + slug)[0]["payload"]
            self.assertEqual((data["source"], data["author_id"], data["actor_id"], data["candidate_id"]),
                             ("import", owner, "manager", i))
            self.assertEqual(sha256((self.root / (slug + ".md")).read_bytes()).hexdigest(), data["revision_sha256"])
        self.assertFalse([c for c in self.db.list_dream_kb_candidates() if c.status == "pending"])
        await self.apply(p, 409)

    async def test_b14_manifest_creation(self) -> None:
        self.pairs()
        p = (await self.call("cleanup-plan"))["plan"]
        p["actions"].append(edge("wrong", "right"))
        mkstemp = tempfile.mkstemp
        allowed = set()

        def fail_manifest(*args, **kwargs):
            if kwargs.get("prefix") == "manifest." and Path(kwargs["dir"]) not in allowed:
                raise OSError("synthetic manifest creation failure")
            return mkstemp(*args, **kwargs)

        for committed in (0, 1):
            with patch.object(tempfile, "mkstemp", fail_manifest):
                failure = await self.apply(p, 500)
            self.assertEqual((failure["stage"], failure["committed"]), ("archive", committed))
            self.assertEqual(len(self.db.get_audit_logs_by_action("kb_retired")), committed)
            self.assertFalse(self.db.get_audit_logs("kb:~cleanup"))
            empty, = [d for d in (self.root / ".retired").iterdir() if not any(d.iterdir())]
            unknown = empty / "unknown"
            unknown.write_text("preserve")
            self.assertEqual((await self.apply(p, 409))["code"], "kb_plan_stale")
            unknown.unlink()
            if not committed:
                self.assertEqual((await self.call("cleanup-plan", plan=p))["digest"], digest(p))
            allowed.add(empty)

        receipt = await self.apply(p)
        self.assertEqual(len(set(receipt["archives"])), 2)
        self.assertEqual(len(list(self.root.glob(".retired/*/*.md"))), 2)
        self.assertEqual(len(self.db.get_audit_logs_by_action("kb_retired")), 2)
        self.assertEqual(len(self.db.get_audit_logs("kb:~cleanup")), 1)

    async def test_b14_drifted_write(self) -> None:
        await self.drifted_restore(rollover=False)

    async def test_b14_drifted_age(self) -> None:
        await self.drifted_restore(rollover=True)

    async def drifted_restore(self, *, rollover: bool) -> None:
        self.pairs()
        now = datetime.now(timezone.utc)
        self.seed("other", "Unrelated", extra=f"updated_at: '{now.date() - timedelta(days=90)}'\n")
        original = (self.root / "wrong.md").read_bytes()
        p = (await self.call("cleanup-plan"))["plan"]
        p["actions"] = [edge("wrong", "right"), edge("old", "new")]
        self.db.execute("CREATE TEMP TRIGGER stop_kb BEFORE INSERT ON audit_log WHEN NEW.action='kb_retired' "
                        "BEGIN SELECT RAISE(ABORT,'synthetic'); END")
        failure = await self.apply(p, 500)
        self.assertEqual((failure["stage"], failure["committed"]), ("retirement_audit", 0))
        self.db.execute("DROP TRIGGER stop_kb")
        r = await self.client.get(self.base + "/kb/wrong")
        self.assertEqual(r.status_code, 410)
        aid = r.json()["detail"]["archive_id"]
        self.assertFalse(self.db.get_audit_logs("kb:wrong"))
        if rollover:
            self.enterContext(patch("runtime.daemon.kb_maintenance.command_time", return_value=now + timedelta(days=1)))
            self.assertIn("other", (await self.call("cleanup-plan"))["plan"]["flags"]["stale"])
        else:
            r = await self.client.post(self.base + "/kb", json=dict(agent="worker", slug="fresh", title="Fresh",
                                        type="note", topic="ops", body="More", force_new_sibling=True))
            self.assertEqual(r.status_code, 200)
        self.assertEqual((await self.apply(p, 409))["code"], "kb_plan_stale")
        archived = self.root / ".retired" / aid / "wrong.md"
        archived.write_bytes(original + b"!")
        self.assertEqual((await self.call("restore", 409, archive_id=aid))["code"], "kb_plan_stale")
        archived.write_bytes(original)
        store = store_for(self.org.root)
        store.mutate("create", "SYNTH_NAME", "wrong 界", operation())
        with self.subTest(check="admission"):
            self.assertEqual((await self.call("restore", 409, archive_id=aid))["code"], "org_secret_content_refused")
        store.mutate("replace", "SYNTH_NAME", "unrelated marker", operation())
        receipt = await self.call("restore", archive_id=aid, params={})
        self.assertEqual(await self.call("restore", archive_id=aid), receipt)
        self.assertEqual((self.root / "wrong.md").read_bytes(), original)
        retired, restored = self.db.get_audit_logs("kb:wrong")
        self.assertEqual((retired["action"], retired["agent"], retired["payload"]["run_id"]),
                         ("kb_retired", "manager", digest(p)))
        self.assertEqual((restored["action"], restored["agent"], restored["payload"]["reverses_audit_id"]),
                         ("kb_restored", "founder", retired["id"]))
        self.assertTrue((self.root / "old.md").is_file())
        self.assertFalse(self.db.get_audit_logs("kb:old"))
        self.assertFalse(self.db.get_audit_logs("kb:~cleanup"))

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
            if kind == "cleanup":
                self.assertEqual((await self.client.get(self.base + "/kb/wrong")).status_code, 410)
            else:
                orphan = self.root / "oak-2.md"
                original = orphan.read_bytes()
                orphan.write_bytes(original.replace(b"type: precedent", b"type: ruling"))
                await self.apply(p, 409)
                orphan.write_bytes(original.replace(b"type: precedent", b"type: reference"))
                await self.apply(p, 409)
                orphan.write_bytes(original)
                residual = (await self.call("import-plan"))["plan"]["allocations"]
                self.assertEqual([a["slug"] for a in residual], ["oak-2"])
            self.db.execute("DROP TRIGGER stop_kb")
            self.db.execute(f"CREATE TEMP TRIGGER stop_summary BEFORE INSERT ON audit_log "
                            f"WHEN NEW.action='kb_{kind}_completed' BEGIN SELECT RAISE(ABORT,'synthetic'); END")
            self.assertEqual((await self.apply(p, 500))["committed"], 2)
            self.assertFalse(self.db.get_audit_logs("kb:~" + kind))
            self.db.execute("DROP TRIGGER stop_summary")
            await self.apply(p)
            self.assertEqual(len(self.db.get_audit_logs_by_action(action)), 2)
        self.assertEqual(len(list(self.root.glob(".retired/*/*.md"))), 2)
        self.assertFalse((self.root / "oak-3.md").exists())
        aid = self.db.get_audit_logs("kb:wrong")[0]["payload"]["archive_id"]
        self.db.execute("CREATE TEMP TRIGGER stop_restore BEFORE INSERT ON audit_log "
                        "WHEN NEW.action='kb_restored' BEGIN SELECT RAISE(ABORT,'synthetic'); END")
        before = self.snapshot()
        self.assertEqual((await self.call("restore", 500, archive_id=aid))["stage"], "restore_audit")
        self.assertEqual(self.snapshot(), before)
        self.db.execute("DROP TRIGGER stop_restore")
        await self.call("restore", archive_id=aid)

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
        result = await asyncio.to_thread(invoke, "cleanup", "--dry-run", "--out", plan)
        self.assertEqual(json.loads(Path(plan).read_text()), result["plan"])
        reviewed = await asyncio.to_thread(invoke, "cleanup", "--from-file", plan)
        self.assertEqual(reviewed, result)
        for args in (("cleanup", "--apply"), ("restore",)):
            with self.subTest(args=args), self.assertRaises(SystemExit):
                await asyncio.to_thread(invoke, *args)
        await asyncio.to_thread(invoke, "cleanup", "--from-file", plan, "--apply", "--expect-digest", result["digest"])
        await asyncio.to_thread(invoke, "restore", self.db.get_audit_logs("kb:copy")[0]["payload"]["archive_id"])
        self.pending(1)
        imp = await asyncio.to_thread(invoke, "import-legacy", "--dry-run", "--out", plan)
        await asyncio.to_thread(invoke, "import-legacy", "--apply", "--from-file", plan, "--expect-digest", imp["digest"])
        self.assertEqual(paths, [self.prefix + op for op in
            ("cleanup-plan", "cleanup-plan", "cleanup-apply", "restore", "import-plan", "import-apply")])
