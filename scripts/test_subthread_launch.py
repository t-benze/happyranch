"""Run directly with uv run --frozen python scripts/test_subthread_launch.py."""
from __future__ import annotations

import os
from dataclasses import replace
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4


def exercise(root: Path) -> None:
    if (__name__ != "__main__" or os.environ.get("HOME") != str(root)
            or os.environ.get("HAPPYRANCH_DAEMON_HOME") != str(root / "daemon")):
        raise RuntimeError("standalone private fixture required")
    from runtime.config import settings
    from runtime.orchestrator import executor_binary_registry as binaries, executors
    from runtime.orchestrator._paths import OrgPaths
    from runtime.orchestrator.executor_registry import build_executor, get_registry
    from runtime.orchestrator.subthread_launch import ChildLaunch, build_child_launch
    from runtime.orchestrator.team_move import DeferredTeamMove, PermanentAgentIdentity
    from runtime.org_secrets.diagnostics import SessionEnvironment, mask_text, session_diagnostics
    from runtime.org_secrets.keyring import OSKeyring
    from runtime.org_secrets.names import SecretError
    from runtime.org_secrets.session import EnvironmentBudgetRefused, refresh_session_spec
    from runtime.org_secrets.store import _STORES, store_for
    from runtime.platform.session_backend import LaunchSpec

    check = TestCase()
    paths = OrgPaths(root / "orgs" / "orchard")
    other = OrgPaths(root / "orgs" / "grove")
    lead = PermanentAgentIdentity("orchard", "lead")
    invitee = PermanentAgentIdentity("orchard", "invitee")
    for org in paths, other:
        org.agents_dir.mkdir(parents=True)
        for name in "lead", "invitee":
            (org.workspaces_dir / name).mkdir(parents=True)

    def assign(name: str = "lead", profile: str = "codex", extra: str = "") -> None:
        (paths.agents_dir / f"{name}.md").write_text(
            f"---\nname: {name}\nteam: fruit\nrole: worker\nexecutor: {profile}\n"
            f"{extra}---\nprivate role instructions\n"
        )

    def inert(path: Path) -> str:
        path.write_bytes(b"fixture only")
        path.chmod(0o700)
        return str(path)

    settings.codex_cli_path = inert(root / "codex")
    first = inert(root / "registered path ; one")
    second = inert(root / "registered path ; two")
    assign()
    assign("invitee", extra="model: private-next\nreasoning_effort: X_high-2\n")
    settings.builtin_model_aliases = {"codex": ["private-next"]}
    remote_off = "CODEX_INTERNAL_APP_SERVER_REMOTE_CONTROL_DISABLED"
    ambient = dict(os.environ)
    workspace = paths.workspaces_dir / "lead"
    parent = "prior-parent-session"
    marker = "parent #19 only"
    pipes = (subprocess.PIPE,) * 3

    def build(who: PermanentAgentIdentity = lead, *, org: OrgPaths = paths,
              sid: str | None = None) -> ChildLaunch:
        return build_child_launch(paths=org, identity=who, session_id=(
            f"sess-{uuid4().hex}" if sid is None else sid
        ))

    def expect(spec: LaunchSpec, who: PermanentAgentIdentity, sid: str, binary: str,
               mode: str = "workspace-write", value: str = "apple-bound") -> None:
        from runtime.orchestrator.subthread_launch import _ChildLaunchSpec

        cwd = paths.workspaces_dir / who.agent_id
        cache = cwd / ".happyranch/cache"
        check.assertIsInstance(spec, LaunchSpec)
        check.assertIs(type(spec), _ChildLaunchSpec)
        check.assertTrue(value not in repr(spec), "private environment")
        check.assertTrue(spec.argv == (
            binary, "-c", f'sandbox_mode="{mode}"', "-c",
            "sandbox_workspace_write.network_access=true", "app-server", "--stdio",
        ), "child argv")
        check.assertTrue(spec.cwd == str(cwd), "cwd")
        check.assertEqual((spec.stdin, spec.stdout, spec.stderr), pipes)
        check.assertTrue(spec.text is False, "binary child streams")
        check.assertTrue(isinstance(spec.env, SessionEnvironment), "diagnostic custody")
        check.assertTrue(spec.env.org_root == paths.root and spec.env.secret_values == (value,),
                         "org and value custody")
        check.assertTrue(spec.env == {
            **ambient, remote_off: "1", "HAPPYRANCH_ORG_SLUG": "orchard", "HAPPYRANCH_RUNTIME_SESSION_ID": sid,
            "FRUIT_NOTE": value, "PWD": str(cwd), "PYTHONDONTWRITEBYTECODE": "1",
            "XDG_CACHE_HOME": str(cache / "xdg"), "UV_CACHE_DIR": str(cache / "uv"),
            "PIP_CACHE_DIR": str(cache / "pip"), "npm_config_cache": str(cache / "npm"),
            "NODE_COMPILE_CACHE": str(cache / "node-compile"), "GOCACHE": str(cache / "go-build"),
        }, "complete child environment")

    def ordinary(resume: str | None) -> None:
        executor = build_executor("codex", settings, paths)
        inputs = dict(workspace=workspace, prompt=marker, org_slug="orchard", model="gpt-5",
                      reasoning_effort="high", resume_session_id=resume)
        spec = executor.build_launch_spec(**inputs)
        prefix = [first, "exec"] + (["resume", parent] if resume else [])
        sandbox = ["-c", 'sandbox_mode="workspace-write"'] if resume else ["--sandbox", "workspace-write"]
        expected = prefix + ["-m", "gpt-5", "-c", 'model_reasoning_effort="high"'] + sandbox + [
            "-c", "sandbox_workspace_write.network_access=true", "--skip-git-repo-check", "--json", "-",
        ]
        check.assertTrue(spec.argv == tuple(expected), "ordinary argv")
        check.assertIs(spec.text, True)
        check.assertTrue(remote_off not in spec.env, "ordinary transport environment")
        check.assertEqual((spec.stdin, spec.stdout, spec.stderr), pipes)
        with patch.object(executors, "_run_command") as transport:
            executor.run(**inputs)
        args, kwargs = transport.call_args
        check.assertTrue(args[0] == expected and kwargs["session_prompt"] == marker)
        text = kwargs["input_text"]
        check.assertTrue(text.startswith("<session-lifetime>") and "FRUIT_NOTE" in text
                         and "apple-bound" not in text and text.endswith(marker), "ordinary stdin")

    @session_diagnostics(new_session=True)
    def sequence() -> None:
        with check.assertRaisesRegex(executors.ExecutorBinaryBlocked, "not registered"):
            build()
        binaries.set_binary("codex", first)
        sid = f"sess-{uuid4().hex}"
        # Only the data fields consumed by refresh, no admission or grant.
        context = SimpleNamespace(state=SimpleNamespace(kind="thread"))
        with patch.dict(os.environ, {remote_off: "0"}):
            opening = build(sid=sid).spec
            renewed = refresh_session_spec(opening, context)
            check.assertEqual((opening.env.get(remote_off) == "1", renewed.env.get(remote_off) == "1"),
                              (True, True), "remote control disabled at build and refresh")
            check.assertTrue(os.environ[remote_off] == "0", "ambient transport unchanged")
        expect(opening, lead, sid, first)
        expect(renewed, lead, sid, first)
        # With no ambient marker, the ordinary environment alone fits exactly.
        limit = sum(len(os.fsencode(k)) + len(os.fsencode(v)) + 10
                    for k, v in opening.env.items() if k != remote_off)
        with patch.object(os, "sysconf", return_value=2 * limit):
            ordinary(None)
            for attempt in (build, lambda: refresh_session_spec(opening, context)):
                with check.assertRaisesRegex(EnvironmentBudgetRefused, "environment_budget_exceeded"):
                    attempt()
        print("child remote control disabled and budgeted at build and refresh OK")
        files = {}
        for name, body in (("AGENTS.md", "ambient instructions"), ("history", marker),
                           ("saved-session", parent), (".happyranch/cache/previous", "foreign-provider-history")):
            path = workspace / name
            path.write_text(body)
            files[path] = body
        ordinary(parent)
        binaries.set_binary("codex", second)
        seen = {sid}
        for who, model, effort in [(invitee, "private-next", "X_high-2"), (lead, None, None),
                                   (lead, "gpt-5", "high")]:
            if model == "gpt-5":
                assign(extra="model: gpt-5\nreasoning_effort: high\n")
            sid = f"sess-{uuid4().hex}"
            with patch.object(executors, "_session_preamble", side_effect=AssertionError("preamble")):
                child = build(who, sid=sid)
            check.assertTrue((child.identity, child.profile, child.model, child.reasoning_effort)
                             == (who, "codex", model, effort), "assigned selection")
            expect(child.spec, who, sid, second)
            seen.add(child.spec.env["HAPPYRANCH_RUNTIME_SESSION_ID"])
            check.assertTrue("apple-bound" not in repr(child))
        check.assertEqual(len(seen), 4)
        check.assertTrue(all(p.read_text() == body for p, body in files.items()) and os.environ == ambient)
        binaries.set_binary("codex", first)
        ordinary(parent)
        print("opening, directed lead, summary and ordinary fresh/resume OK")

        store.mutate("replace", "FRUIT_NOTE", "plum-bound", str(uuid4()))
        refreshed = refresh_session_spec(child.spec, context)
        expect(refreshed, lead, sid, second, value="plum-bound")
        check.assertTrue(mask_text("apple-bound plum-bound") == "[REDACTED] [REDACTED]")
        with patch.dict(os.environ, {"LOAD": "x" * (1024 * 1024)}):
            for attempt in (build, lambda: refresh_session_spec(refreshed, context)):
                with check.assertRaisesRegex(EnvironmentBudgetRefused, "environment_budget_exceeded"):
                    attempt()
        _STORES.pop(paths.root)
        with patch.object(OSKeyring, "read", side_effect=SecretError("key_locked", 423)):
            with check.assertRaisesRegex(SecretError, "key_locked"):
                build()
            with check.assertRaisesRegex(DeferredTeamMove, "org_secrets_locked"):
                refresh_session_spec(refreshed, context)
        # Break only this fixture's store file, then restore it for selection.
        data = paths.root / "secrets/store.json"
        saved = data.read_bytes()
        data.write_bytes(b"{}")
        try:
            with check.assertRaisesRegex(SecretError, "store_unavailable"):
                build()
            with check.assertRaisesRegex(DeferredTeamMove, "org_secrets_locked"):
                refresh_session_spec(refreshed, context)
        finally:
            data.write_bytes(saved)
        print("final refresh, masking, budget, locked and unavailable store OK")

    def selection() -> None:
        binaries.set_binary("codex", first)
        for mode in "workspace-write", "read-only", "danger-full-access":
            settings.codex_sandbox_mode = mode
            sid = f"sess-{uuid4().hex}"
            expect(build(sid=sid).spec, lead, sid, first, mode, "plum-bound")
        for mode in "", "unknown", 'workspace-write"\nfoo="1', "read-only ":
            settings.codex_sandbox_mode = mode
            with check.assertRaisesRegex(ValueError, "sandbox"):
                build()
        settings.codex_sandbox_mode = "workspace-write"
        for extra in ("model: Private-next", "model: 'gpt-5 --bad'", "reasoning_effort: 5",
                      "reasoning_effort: 'high '", "reasoning_effort: " + "a" * 33):
            assign(extra=extra + "\n")
            with check.assertRaisesRegex(ValueError, "selection|assignment"):
                build()
        settings.builtin_model_aliases["codex"].append("unsafe\nname")
        assign(extra='model: "unsafe\\nname"\n')
        with check.assertRaisesRegex(ValueError, "unsafe child model"):
            build()
        for token in "a", "A" + "b" * 31:
            assign(extra=f"reasoning_effort: {token}\n")
            result = build()
            check.assertTrue(result.model is None and result.reasoning_effort == token)
        assign(extra="model: o3\n")
        result = build()
        check.assertTrue(result.model == "o3" and result.reasoning_effort is None)
        stale = Path(inert(root / "stale"))
        binaries.set_binary("codex", str(stale))
        stale.chmod(0o600)
        with check.assertRaisesRegex(executors.ExecutorBinaryBlocked, "not executable"):
            build()
        for path in ("codex", str(root / "missing"), str(root)):
            binaries.set_binary("codex", path)
            with check.assertRaisesRegex(executors.ExecutorBinaryBlocked, "not executable"):
                build()
        binaries.set_binary("codex", second)
        sid = f"sess-{uuid4().hex}"
        expect(build(sid=sid).spec, lead, sid, second, value="plum-bound")
        for profile in "codex-copy", "pi":
            assign(profile=profile)
            with check.assertRaisesRegex(ValueError, "profile"):
                build()
        binaries.set_binary("pi", first)
        pi = build_executor("pi", settings, paths).build_launch_spec(workspace=workspace, prompt=marker)
        check.assertTrue(remote_off not in pi.env, "other executor transport environment")
        check.assertTrue(pi.text and pi.argv == (first, "-p", "--mode", "json"))
        assign()
        with patch("runtime.adapters.get_first_party_adapter", return_value=None):
            with check.assertRaisesRegex(ValueError, "adapter"):
                build()
        registry = get_registry()
        original = registry.get_profile("codex")
        for invalid in (None, replace(original, kind="custom"),
                        replace(original, command_adapter_id="custom-adapter:lookalike")):
            with patch.object(registry, "get_profile", return_value=invalid):
                with check.assertRaisesRegex(ValueError, "profile"):
                    build()
        for bad in "", parent, "sess-" + "0" * 32 + "\n":
            with check.assertRaisesRegex(ValueError, "session"):
                build(sid=bad)
        with check.assertRaisesRegex(ValueError, "workspace"):
            build(org=other)
        with check.assertRaisesRegex(ValueError, "workspace"):
            build(PermanentAgentIdentity("orchard", "../lead"))
        (paths.agents_dir / "invitee.md").rename(paths.agents_dir / "inactive")
        with check.assertRaisesRegex(ValueError, "assignment"):
            build(invitee)
        workspace.rename(workspace.with_name("old"))
        with check.assertRaisesRegex(ValueError, "workspace"):
            build()
        workspace.symlink_to(other.workspaces_dir / "lead", target_is_directory=True)
        with check.assertRaisesRegex(ValueError, "workspace"):
            build()
        print("settings, registration, profiles, identity and workspace OK")

    with (patch.object(OSKeyring, "read", return_value=None),
          patch.object(OSKeyring, "create", return_value=bytes(range(32)))):
        # Fresh private stores must be initialized under the synthetic keyring.
        store = store_for(paths.root)
        store.mutate("create", "FRUIT_NOTE", "apple-bound", str(uuid4()))
        store_for(other.root).mutate("create", "FRUIT_NOTE", "pear-bound", str(uuid4()))
        sequence()
        _STORES.pop(paths.root)
        with patch.object(OSKeyring, "read", return_value=bytes(range(32))):
            selection()


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    with TemporaryDirectory(dir=os.environ["TMPDIR"]) as tmp:
        root = Path(tmp).resolve()
        os.environ.clear()
        os.environ.update(HOME=str(root), TMPDIR=str(root), PATH=str(root), HAPPYRANCH_DAEMON_HOME=str(root / "daemon"),
                          HAPPYRANCH_RUNTIME_SESSION_ID="prior-hint", HAPPYRANCH_ORG_SLUG="grove")
        with patch.object(subprocess, "Popen", side_effect=AssertionError("unexpected process")):
            exercise(root)
