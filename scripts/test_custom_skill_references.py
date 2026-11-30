"""Focused text-package checks using the existing no-launch synthetic org venue."""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import shutil
import sqlite3
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import httpx

from scripts.test_agent_retirement import PREFIX, fixture
from scripts.test_org_secrets import MemoryKeyring, operation
from runtime.models import TaskRecord, TaskStatus
from runtime.org_secrets.keyring import OSKeyring
from runtime.org_secrets.store import store_for
from runtime.orchestrator._paths import OrgPaths
from runtime.orchestrator.workspace_adapters import _build_custom_skill_canonical_specs
from runtime.skills.canonical_store import CanonicalSkillStore
from runtime.skills.symlink_materializer import SymlinkMaterializer

SKILL = "---\nname: reference-guide\ndescription: Reference guidance\n---\nRead references/checklist.md.\n"
REFS = [{"path": "references/checklist.md", "content": "# Checklist\nReview 文本.\n"}]
BODY = {"slug": "reference-guide", "name": "Reference guide", "skill_md": SKILL, "references": REFS}


def seed(org, agent: str = "worker") -> str:
    task_id, sid = f"TASK-reference-{agent}", f"sess-reference-{agent}"
    org.db.insert_task(TaskRecord(id=task_id, assigned_agent=agent, team="retiring",
        brief="Author synthetic reference guidance.", status=TaskStatus.IN_PROGRESS,
        current_session_id=sid))
    org.sessions.set_active(task_id, agent, sid, org_slug=org.slug)
    return sid


class ReferencePackages(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="skill-references-")
        self.root = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)

    async def test_human_versions_detail_replay_and_legacy(self) -> None:
        async with fixture(self.root / "org") as (org, client):
            first = await client.post(PREFIX + "/custom-skills", json={**BODY, "references": []})
            self.assertEqual(first.status_code, 201, first.text)
            sid = first.json()["skill_id"]
            single_hash = hashlib.sha256(SKILL.encode()).hexdigest()
            self.assertEqual(first.json()["content_hash"], single_hash)
            row = org.db.execute("SELECT * FROM custom_skill_versions").fetchone()
            self.assertTrue(row["content_artifact_key"].endswith("/SKILL.md"))
            self.assertEqual((await client.get(PREFIX + f"/custom-skills/{sid}")).json().get("reference_files", []), [])
            second = await client.post(PREFIX + f"/custom-skills/{sid}/versions", json=BODY)
            self.assertEqual(second.status_code, 201, second.text)
            multi_hash = second.json()["content_hash"]
            self.assertNotEqual(multi_hash, single_hash)
            # Independent artifact grammar: exact bytes, including Unicode and field order.
            expected = ('{"format":"happyranch-custom-skill/1","references":'
                '{"references/checklist.md":"# Checklist\\nReview 文本.\\n"},"skill_md":'
                + json.dumps(SKILL, ensure_ascii=False) + '}').encode()
            self.assertEqual(multi_hash, hashlib.sha256(expected).hexdigest())
            row = org.db.execute("SELECT * FROM custom_skill_versions ORDER BY id DESC").fetchone()
            self.assertIsNone(row["references_manifest"])
            self.assertIsNone(row["assets_manifest"])
            artifact = OrgPaths(org.root).artifacts_dir / row["content_artifact_key"]
            self.assertEqual(artifact.read_bytes(), expected)
            detail = (await client.get(PREFIX + f"/custom-skills/{sid}")).json()
            self.assertEqual(detail["reference_files"], [{**REFS[0], "size_bytes": len(REFS[0]["content"].encode())}])
            before = list(OrgPaths(org.root).artifacts_dir.rglob("*"))
            replay = await client.post(PREFIX + f"/custom-skills/{sid}/versions", json=BODY)
            self.assertEqual((replay.status_code, replay.json()["detail"]["code"]), (409, "version_content_exists"))
            self.assertEqual(list(OrgPaths(org.root).artifacts_dir.rglob("*")), before)
            self.assertEqual(artifact.read_bytes(), expected)
            changed = [{**REFS[0], "content": "Changed reference only."}]
            third = await client.post(PREFIX + f"/custom-skills/{sid}/versions", json={**BODY, "references": changed})
            self.assertEqual(third.status_code, 201, third.text)
            self.assertNotEqual(third.json()["content_hash"], multi_hash)
            self.assertEqual(artifact.read_bytes(), expected)

    async def test_agent_origin_manager_and_assigned_maintainer_append(self) -> None:
        async with fixture(self.root / "org") as (org, client):
            worker = seed(org)
            manager = seed(org, "manager")
            founder_header = client.headers.pop("Authorization")
            for number, session in enumerate((worker, worker, manager)):
                response = await client.post(PREFIX + "/skills/agent", params={"session_id": session},
                    json={**BODY, "references": [{**REFS[0], "content": f"Revision {number}"}]})
                self.assertEqual(response.status_code, 201, response.text)
                self.assertEqual(response.json()["version"]["validation_state"], "valid")
                self.assertTrue(response.json()["version"]["content_artifact_key"].endswith("/package.json"))
                self.assertTrue(response.json()["provenance"]["task_brief_digest"])
            client.headers["Authorization"] = founder_header
            human = await client.post(PREFIX + "/custom-skills", json={**BODY, "slug": "human-guide",
                "skill_md": SKILL.replace("reference-guide", "human-guide")})
            self.assertEqual(human.status_code, 201, human.text)
            skill_id = human.json()["skill_id"]
            assignment = await client.put(PREFIX + f"/custom-skills/{skill_id}/maintainer",
                json={"maintainer_agent": "worker", "expected_maintainer_agent": None})
            self.assertEqual(assignment.status_code, 200, assignment.text)
            client.headers.pop("Authorization")
            append = await client.post(PREFIX + "/custom-skills/agent-create", params={"session_id": worker},
                json={**BODY, "slug": "human-guide", "skill_md": SKILL.replace("reference-guide", "human-guide"),
                      "references": [{**REFS[0], "content": "Maintainer update"}]})
            self.assertEqual(append.status_code, 201, append.text)

    async def test_rejected_packages_leave_no_rows_or_artifacts(self) -> None:
        invalid = [(path, [{"path": path, "content": "text"}]) for path in (
            "../escape.md", "/references/a.md", "references/../a.md", "references/a/b.md",
            "references\\a.md", "references//a.md", "references/.hidden.md", "references/a.py",
            "references/a.sh", "references/a.bin", "references/", "assets/a.md", "references/a.md/",
            "references/a\x00.md", "references/é.md", "references/" + "x" * 200 + ".md")]
        invalid += [("duplicate", REFS + REFS),
            ("case-collision", REFS + [{"path": "references/Checklist.md", "content": "text"}]),
            ("nul", [{**REFS[0], "content": "binary\x00text"}]),
            ("control", [{**REFS[0], "content": "binary\x01text"}]),
            ("del-control", [{**REFS[0], "content": "binary\x7ftext"}]),
            ("non-utf8", [{**REFS[0], "content": "\ud800"}]),
            ("non-text", [{**REFS[0], "content": [255]}]),
            ("symlink", [{**REFS[0], "symlink": "/etc/passwd"}]),
            ("oversize", [{**REFS[0], "content": "x" * 65537}]),
            ("total", [{"path": f"references/{n}.md", "content": "x" * 65536} for n in range(4)]),
            ("count", [{"path": f"references/{n}.md", "content": "x"} for n in range(21)]),
            ("mapping", {"a.md": "text"})]
        async with fixture(self.root / "org") as (org, client):
            session = seed(org)
            existing = await client.post(PREFIX + "/custom-skills", json={**BODY, "references": []})
            self.assertEqual(existing.status_code, 201, existing.text)
            skill_id = existing.json()["skill_id"]
            assignment = await client.put(PREFIX + f"/custom-skills/{skill_id}/maintainer",
                json={"maintainer_agent": "worker", "expected_maintainer_agent": None})
            self.assertEqual(assignment.status_code, 200, assignment.text)
            for route in ("/custom-skills", f"/custom-skills/{skill_id}/versions", "/skills/agent"):
                headers = client.headers.pop("Authorization") if route == "/skills/agent" else None
                for index, (label, refs) in enumerate(invalid):
                    with self.subTest(route=route, rule=label):
                        before = org.db.execute("SELECT COUNT(*) FROM custom_skill_versions").fetchone()[0]
                        paths = list(OrgPaths(org.root).artifacts_dir.rglob("*"))
                        body = {**BODY, "references": refs}
                        if route == "/custom-skills":
                            body.update(slug=f"candidate-{index}", skill_md=SKILL.replace("reference-guide", f"candidate-{index}"))
                        response = await client.post(PREFIX + route, params={"session_id": session}, content=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
                        self.assertEqual(response.status_code, 422, label)
                        self.assertEqual(response.json()["detail"]["code"], "invalid_package")
                        self.assertEqual(org.db.execute("SELECT COUNT(*) FROM custom_skill_versions").fetchone()[0], before)
                        self.assertEqual(list(OrgPaths(org.root).artifacts_dir.rglob("*")), paths)
                if headers:
                    client.headers["Authorization"] = headers

    async def test_secret_admission_for_every_write(self) -> None:
        backend = MemoryKeyring()
        with patch.object(OSKeyring, "read", lambda value: backend.read(value)), patch.object(OSKeyring, "create", lambda value: backend.create(value)):
            async with fixture(self.root / "org") as (org, client):
                session = seed(org)
                existing = await client.post(PREFIX + "/custom-skills", json={**BODY, "references": []})
                skill_id = existing.json()["skill_id"]
                assignment = await client.put(PREFIX + f"/custom-skills/{skill_id}/maintainer",
                    json={"maintainer_agent": "worker", "expected_maintainer_agent": None})
                self.assertEqual(assignment.status_code, 200, assignment.text)
                sentinel = "synthetic-secret-for-reference-admission"
                store_for(org.root).mutate("create", "SYNTH_REFERENCE", sentinel, operation())
                for route in ("/custom-skills", f"/custom-skills/{skill_id}/versions", "/skills/agent"):
                    if route == "/skills/agent":
                        client.headers.pop("Authorization")
                    body = {**BODY, "skill_md": SKILL + "New candidate.\n",
                        "references": REFS + [{"path": "references/context.txt", "content": sentinel}]}
                    if route == "/custom-skills":
                        body.update(slug="secret-guide", skill_md=SKILL.replace("reference-guide", "secret-guide"))
                    response = await client.post(PREFIX + route, params={"session_id": session}, json=body)
                    self.assertEqual(response.status_code, 409)
                    self.assertEqual(response.json()["detail"]["code"], "org_secret_content_refused")
                self.assertEqual(org.db.execute("SELECT COUNT(*) FROM custom_skill_versions").fetchone()[0], 1)

    async def test_materialization_recovery_and_relocated_org(self) -> None:
        async with fixture(self.root / "org") as (org, client):
            created = await client.post(PREFIX + "/custom-skills", json=BODY)
            self.assertEqual(created.status_code, 201, created.text)
            skill_id, version = created.json()["skill_id"], created.json()["version_id"]
            eligibility = await client.put(PREFIX + f"/custom-skills/{skill_id}/eligibility",
                headers={"If-Match": str(version)}, json=[{"scope_type": "org", "scope_target": None, "effect": "allow"}])
            self.assertEqual(eligibility.status_code, 200, eligibility.text)
            with patch.dict(os.environ, {"HAPPYRANCH_CANONICAL_STORE_ROOT": str(self.root / "original-canonical")}):
                original_store = CanonicalSkillStore()
                original_specs = _build_custom_skill_canonical_specs(store=original_store, org_root=org.root, db=org.db,
                    slug="alpha", agent_name="worker", team="retiring", task_id=None, session_id=None, session_context="task")
                self.assertEqual(len(original_specs), 1)
                recovery = await client.post(PREFIX + "/skills/recover", json={"slug": "reference-guide",
                    "version": str(version), "content_hash": created.json()["content_hash"]})
                self.assertEqual(recovery.status_code, 409, recovery.text)
                self.assertIn("valid", recovery.text)
            root = org.root
            conn = sqlite3.connect(self.root / "copy.db")
            org.db._conn.backup(conn)
            conn.close()
            artifact_key = org.db.execute("SELECT content_artifact_key FROM custom_skill_versions").fetchone()[0]
            artifacts = OrgPaths(root).artifacts_dir
            moved = self.root / "relocated"
            shutil.copytree(artifacts, OrgPaths(moved).artifacts_dir)
        shutil.rmtree(root)
        self.assertFalse(root.exists())
        shutil.move(str(self.root / "copy.db"), str(moved / "happyranch.db"))
        conn = sqlite3.connect(moved / "happyranch.db")
        conn.row_factory = sqlite3.Row
        try:
            store = CanonicalSkillStore(root=self.root / "canonical")
            specs = _build_custom_skill_canonical_specs(store=store, org_root=moved, db=conn,
                slug="alpha", agent_name="worker", team="retiring", task_id=None, session_id=None, session_context="task")
            self.assertEqual(len(specs), 1)
            spec = specs[0]
            workspace = self.root / "workspace"
            materializer = SymlinkMaterializer(store)
            for provider in (".agents/skills", ".claude/skills"):
                materializer.materialize_skill(spec["slug"], spec["version"], spec["content_hash"], workspace, provider)
                path = workspace / provider / "reference-guide"
                self.assertEqual((path / "SKILL.md").read_text(), SKILL)
                self.assertTrue((path / REFS[0]["path"]).is_file(), "Materialized reference is missing")
                self.assertEqual((path / REFS[0]["path"]).read_text(), REFS[0]["content"])
            # A changed reference changes the immutable artifact hash: fail closed.
            artifact = OrgPaths(moved).artifacts_dir / artifact_key
            artifact.write_bytes(artifact.read_bytes().replace(b"Checklist", b"Tampered!"))
            specs = _build_custom_skill_canonical_specs(store=store, org_root=moved, db=conn,
                slug="alpha", agent_name="worker", team="retiring", task_id=None, session_id=None, session_context="task")
            self.assertEqual(specs, [])
        finally:
            conn.close()

    async def test_exact_limits_and_invalid_document_evidence(self) -> None:
        async with fixture(self.root / "org") as (org, client):
            refs = [{"path": f"references/{n}.txt", "content": "x" * 65536} for n in range(3)]
            refs += [{"path": "references/last.md", "content": "x" * (262144 - len(SKILL.encode()) - 3 * 65536)}]
            response = await client.post(PREFIX + "/custom-skills", json={**BODY, "references": refs})
            self.assertEqual(response.status_code, 201, response.text)
            self.assertEqual(response.json()["validation_state"], "valid")
            skill_id = response.json()["skill_id"]
            valid_pointer = response.json()["version_id"]
            invalid = await client.post(PREFIX + f"/custom-skills/{skill_id}/versions",
                json={**BODY, "skill_md": "Missing frontmatter", "references": REFS})
            self.assertEqual(invalid.status_code, 201, invalid.text)
            self.assertEqual(invalid.json()["validation_state"], "invalid")
            self.assertEqual(invalid.json()["current_version_id"], valid_pointer)
            for body in ({**BODY, "skill_md": "x" * 65537}, {**BODY, "assets": {"script.sh": "text"}}):
                refused = await client.post(PREFIX + f"/custom-skills/{skill_id}/versions", json=body)
                self.assertEqual(refused.status_code, 422, refused.text)
                self.assertEqual(refused.json()["detail"]["code"], "invalid_package")
            twenty = [{"path": f"references/{n}.md", "content": "text"} for n in range(20)]
            accepted = await client.post(PREFIX + f"/custom-skills/{skill_id}/versions", json={**BODY, "references": twenty})
            self.assertEqual(accepted.status_code, 201, accepted.text)
            self.assertEqual(accepted.json()["validation_state"], "valid")

    async def test_cli_sends_reference_records(self) -> None:
        from cli.commands.skills import cmd_skills_create
        package_file = self.root / "package.json"
        package_file.write_text(json.dumps(BODY), encoding="utf-8")
        port = self.root / "daemon.port"
        port.write_text("12345")
        received = []
        def handle(request: httpx.Request) -> httpx.Response:
            if request.method == "GET":
                return httpx.Response(200, json={"orgs": [{"slug": "alpha"}]})
            self.assertNotIn("Authorization", request.headers)
            received.append(json.loads(request.content))
            return httpx.Response(201, json={"skill": {"id": "synthetic"}, "version": {
                "id": 1, "content_hash": "f" * 64, "validation_state": "valid"}, "hidden_reason": "no_eligibility_policy"})
        real_client = httpx.Client
        with patch("cli.client.client.port_file", return_value=port), patch("httpx.Client", side_effect=lambda **kw: real_client(**kw, transport=httpx.MockTransport(handle))), redirect_stdout(io.StringIO()):
            args = argparse.Namespace(from_file=str(package_file), session_id="synthetic-session", org="alpha")
            cmd_skills_create(args)
            package_file.write_text(json.dumps({**BODY, "references": [{"path": "references/script.sh", "content": "text"}]}))
            with self.assertRaises(SystemExit) as refused, redirect_stderr(io.StringIO()):
                cmd_skills_create(args)
            self.assertEqual(refused.exception.code, 1)
        self.assertEqual(received, [BODY])


if __name__ == "__main__":
    unittest.main()
