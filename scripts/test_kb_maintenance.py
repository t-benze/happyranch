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
from runtime.daemon import dream_inputs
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
        return await self.call("import-apply", status, plan=plan, expect_digest=digest(plan), **extra)

    async def test_b01_actor_and_org(self) -> None:
        self.pairs()
        self.org.sessions.set_active("TASK-test", "manager", "foreign", org_slug="beta")
        self.org.sessions.set_active("TASK-recovery", "manager", "recovery", org_slug="alpha")
        self.db.insert_task(TaskRecord(id="TASK-recovery", assigned_agent="manager", team="retiring",
            brief="Recovery", status=TaskStatus.IN_PROGRESS, current_session_id="recovery"))
        self.assertTrue(self.org.sessions.mark_recovery_session("TASK-recovery", "manager", "recovery"))
        for op in ("cleanup-plan", "import-plan", "import-apply"):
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
        for slug in ("cleanup", "restore", "import-legacy"):
            self.seed(slug, slug)
            self.assertEqual((await self.client.get(self.base + "/kb/" + slug)).json()["body"], slug)

    async def test_preview_only(self) -> None:
        self.pairs()
        plan = (await self.call("cleanup-plan"))["plan"]
        self.assertEqual([a["slug"] for a in plan["actions"]], ["copy"])
        before = self.snapshot()
        for op in ("cleanup-apply", "restore"):
            with self.subTest(op=op):
                response = await self.client.post(self.prefix + op, params=self.manager,
                    json=dict(plan=plan, expect_digest=digest(plan)))
                self.assertEqual(response.status_code, 404)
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

    async def test_b03_reference_forms(self) -> None:
        self.pairs()
        self.seed("reader", "[the recipe][rule]\n\n[rule]: ./copy.md\n\n"
                            "See happyranch kb get --org=alpha wrong.")
        p = (await self.call("cleanup-plan"))["plan"]
        with self.subTest(check="preview"):
            self.assertEqual(p["protected"], ["copy", "wrong"])

    async def test_b03_nested_and_encoded_links(self) -> None:
        self.pairs()
        self.seed("reader", "> [the recipe][rule]\n>\n> [rule]: ./copy\n\n[previous](./%77rong)")
        p = (await self.call("cleanup-plan"))["plan"]
        with self.subTest(check="preview"):
            self.assertEqual(p["protected"], ["copy", "wrong"])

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
        (mem.root / "MEM-002-bad.md").write_text("broken")
        await self.call("cleanup-plan", 409)

    async def test_b04_locked_drift(self) -> None:
        self.pairs()
        self.pending(1)
        p = (await self.call("import-plan"))["plan"]
        async with self.org.kb_lock:
            task = asyncio.create_task(self.client.post(self.prefix + "import-apply", params=self.manager, json=dict(plan=p, expect_digest=digest(p))))
            await asyncio.sleep(.02)
            self.assertFalse(task.done())
            path = self.root / "canon.md"
            path.write_bytes(path.read_bytes() + b" ")
        after = self.snapshot()
        self.assertEqual((await task).json()["detail"]["code"], "kb_plan_stale")
        self.assertEqual(after, self.snapshot())
        await self.apply(p, 409)

    async def test_b04_promotion_refusal(self) -> None:
        workspace = self.org.root / "workspaces/worker"
        legacy = workspace / "learnings"
        (workspace / "memory").rename(legacy)
        before = {p.name: p.read_bytes() for p in legacy.iterdir()}
        r = await self.client.post(self.base + "/agents/worker/memory/entries/MEM-001/promote",
                                   json={"kb_slug": "missing"})
        self.assertEqual((r.status_code, r.json()["detail"]["error"]), (404, "kb_slug_not_found"))
        self.assertFalse((workspace / "memory").exists())
        self.assertEqual({p.name: p.read_bytes() for p in legacy.iterdir()}, before)
        self.assertFalse(self.db.get_audit_logs_by_action("memory_promoted"))

    async def test_b05_invalid_graph(self) -> None:
        self.pairs()
        p = (await self.call("cleanup-plan"))["plan"]
        for edges in ([edge("old", "old")], [edge("old", "new"), edge("new", "old")],
                      [edge("old", "wrong"), edge("wrong", "right")], [edge("old", "absent")],
                      [edge("old", "right"), edge("old", "new")], [edge("old", "new", "duplicate")],
                      [edge("old", "new", "stale")], [edge("old", "new") | {"evidence": ""}]):
            refusal = await self.call("cleanup-plan", 422, plan=dict(p, actions=p["actions"] + edges))
            self.assertEqual(refusal["code"], "kb_plan_invalid")

    async def test_b09_bare_cr_preview(self) -> None:
        self.seed("canon", "one\ntwo")
        path = self.seed("copy", "one\ntwo")
        raw = path.read_bytes().replace(b"\n", b"\r")
        path.write_bytes(raw)
        plan = (await self.call("cleanup-plan"))["plan"]
        self.assertEqual(plan["active"]["copy"], sha256(raw).hexdigest())
        self.assertEqual([a["slug"] for a in plan["actions"]], ["copy"])

    async def test_b09_parsed_title_admission(self) -> None:
        self.seed("canon", "Recipe")
        # The stored spelling passes a raw-only check.
        self.seed("copy", "Recipe", title=r'"Synthetic\x20marker"')
        store_for(self.org.root).mutate("create", "SYNTH_NAME", "Synthetic marker", operation())
        refusal = await self.call("cleanup-plan", 409)
        self.assertEqual(refusal["code"], "org_secret_content_refused")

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
        for n, (p, value) in enumerate(((clean, "wrong 界"), (clean, "Reviewed E3"), (clean, "`canon` — canon"),
                                       (imp, "Rationale 2"), (imp, "oak-2"), (imp, "requested_slug: oak"),
                                       (imp, "`oak-2` — Entry 2"))):
            store.mutate("replace" if n else "create", "SYNTH_NAME", value, operation())
            refusal = await self.call("cleanup-plan", 409, plan=p) if p is clean else await self.apply(p, 409)
            self.assertEqual(refusal["code"], "org_secret_content_refused")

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

    async def test_b14_failure_receipts(self) -> None:
        self.pairs()
        self.pending(1)
        self.pending(2)
        p = (await self.call("import-plan"))["plan"]
        self.db.execute("CREATE TEMP TRIGGER stop_kb BEFORE INSERT ON audit_log WHEN NEW.action='kb_published' "
                        "AND NEW.task_id='kb:oak-2' BEGIN SELECT RAISE(ABORT,'synthetic'); END")
        self.assertEqual((await self.apply(p, 500))["committed"], 1)
        self.assertFalse(self.db.get_audit_logs("kb:~import"))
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
        self.db.execute("CREATE TEMP TRIGGER stop_summary BEFORE INSERT ON audit_log "
                        "WHEN NEW.action='kb_import_completed' BEGIN SELECT RAISE(ABORT,'synthetic'); END")
        self.assertEqual((await self.apply(p, 500))["committed"], 2)
        self.assertFalse(self.db.get_audit_logs("kb:~import"))
        self.db.execute("DROP TRIGGER stop_summary")
        await self.apply(p)
        self.assertEqual(len(self.db.get_audit_logs_by_action("kb_published")), 2)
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
        result = await asyncio.to_thread(invoke, "cleanup", "--dry-run", "--out", plan)
        self.assertEqual(json.loads(Path(plan).read_text()), result["plan"])
        reviewed = await asyncio.to_thread(invoke, "cleanup", "--from-file", plan)
        self.assertEqual(reviewed, result)
        for args in (("cleanup", "--apply"), ("restore", "archive")):
            with self.subTest(args=args), redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as error:
                    parser.parse_args(["kb", *args, "--org", "alpha"])
                self.assertEqual(error.exception.code, 2)
        self.pending(1)
        imp = await asyncio.to_thread(invoke, "import-legacy", "--dry-run", "--out", plan)
        await asyncio.to_thread(invoke, "import-legacy", "--apply", "--from-file", plan, "--expect-digest", imp["digest"])
        self.assertEqual(paths, [self.prefix + op for op in
            ("cleanup-plan", "cleanup-plan", "import-plan", "import-apply")])
