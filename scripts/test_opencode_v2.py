"""Focused OpenCode transport checks; see docs/operations/local-ci.md."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import sys
from typing import Any
from unittest.mock import patch

import pytest

from runtime.adapters.opencode import OpencodeAdapter
from runtime.daemon.org_state import OrgState
from runtime.models import ThreadInvocationStatus
from runtime.orchestrator import executors
from runtime.orchestrator.executors import ExecutorResult, OpencodeExecutor
from runtime.orchestrator.thread_move import current_thread_preparation
from runtime.orchestrator.throttle import ProviderThrottle
from scripts.test_thread_prompt_size import drive, org as org, seed


@pytest.mark.parametrize("adapter", [None, OpencodeAdapter()])
@pytest.mark.parametrize("resume", [None, "ses_synthetic"])
def test_process_transport(tmp_path: Path, adapter: Any, resume: str | None) -> None:
    child = tmp_path / "opencode"
    child.write_text(f"#!{sys.executable}\n" + '''import hashlib, json, os, sys
payload = sys.stdin.read().encode()
print(json.dumps({"argv": sys.argv[1:], "cwd": os.getcwd(),
                  "pwd": os.environ.get("PWD"), "probe": os.environ.get("SYNTHETIC_PROBE"),
                  "stdin_sha256": hashlib.sha256(payload).hexdigest(), "stdin_bytes": len(payload)}))
print(json.dumps({"type": "step_finish", "sessionID": "ses_synthetic", "part": {
    "tokens": {"input": 11, "output": 7, "reasoning": 3, "cache": {"read": 5, "write": 0}}}}))
''')
    child.chmod(0o700)
    executor = OpencodeExecutor(str(child), model_arg=["-m", "{model}"], adapter=adapter)
    with patch.object(executors, "_resolve_binary", return_value=str(child)), \
         patch.dict(os.environ, {"PWD": "/stale-parent", "SYNTHETIC_PROBE": "synthetic"}):
        result = executor.run(tmp_path, "界\n" * 100_000, model="provider/model", reasoning_effort="high",
                              resume_session_id=resume, timeout_seconds=5)
        spec = executor.build_launch_spec(workspace=tmp_path, prompt="payload", model="provider/model",
                                          reasoning_effort="high", resume_session_id=resume)
    assert result.success
    observed = json.loads(result.stdout_tail.splitlines()[0])
    expected = ["run", "-m", "provider/model#high"] + (["-s", resume] if resume else [])
    expected += ["--standalone", "--format", "json"]
    assert observed["argv"] == expected
    assert list(spec.argv) == [str(child), *expected]
    assert observed["cwd"] == observed["pwd"] == spec.cwd == spec.env["PWD"] == str(tmp_path)
    assert observed["probe"] == spec.env["SYNTHETIC_PROBE"] == "synthetic"
    payload = (executors._SESSION_LIFETIME_PREAMBLE + "界\n" * 100_000).encode()
    assert observed["stdin_sha256"] == hashlib.sha256(payload).hexdigest()
    assert observed["stdin_bytes"] == len(payload)
    assert result.agent_session_id == "ses_synthetic"
    usage = result.token_usage
    assert usage is not None
    assert (usage.input_tokens, usage.output_tokens, usage.reasoning_tokens,
            usage.cache_read_tokens, usage.cache_creation_tokens) == (11, 7, 3, 5, 0)


@pytest.mark.parametrize("error,event_type,returncode,rate_limited", [
    pytest.param({"type": "provider.rate-limit", "message": "Too Many Requests", "status": 429}, "error", 1, True, id="typed-429"),
    pytest.param({"type": "provider.rate-limit", "message": "Please retry later"}, "error", 1, True, id="typed-no-status"),
    pytest.param({"type": "unknown", "message": "Too Many Requests", "status": 429}, "error", 1, True, id="status-429"),
    pytest.param({"type": "provider.quota", "message": "rate limit quota exhausted", "status": 429}, "error", 1, False, id="quota"),
    pytest.param({"type": "provider.auth", "message": "rate limit authentication failed", "status": 429}, "error", 1, False, id="auth"),
    pytest.param({"type": "provider.no-route", "message": "rate limit route unavailable", "status": 429}, "error", 1, False, id="no-route"),
    pytest.param({"type": "unknown", "message": "Service unavailable", "status": 503}, "error", 1, False, id="ordinary-error"),
    pytest.param({"type": "provider.rate-limit", "message": "Too Many Requests", "status": 429}, "text", 1, False, id="non-error-event"),
    pytest.param({"type": "provider.rate-limit", "message": "Too Many Requests", "status": 429}, "error", 0, True, id="success-no-replay"),
    pytest.param({"type": "unknown", "message": "rate limit reached"}, "error", 1, True, id="legacy-message"),
])
def test_throttle_result_boundary(
    tmp_path: Path, error: dict, event_type: str, returncode: int, rate_limited: bool,
) -> None:
    event = {"type": event_type, "timestamp": 1730000000000,
             "sessionID": "ses_synthetic", "error": error}
    child = tmp_path / "opencode"
    calls = tmp_path / "calls"
    child.write_text(f"#!{sys.executable}\n" +
                     "import pathlib, sys\n"
                     "sys.stdin.read()\n"
                     f"with pathlib.Path({str(calls)!r}).open('a') as log: log.write('launch\\n')\n"
                     f"print({json.dumps(event)!r})\n"
                     f"sys.exit({returncode})\n")
    child.chmod(0o700)
    executor = OpencodeExecutor(str(child))
    # Exercise the shipping retry guard with a bounded zero-delay schedule.
    throttle = ProviderThrottle(ceiling_default=1, backoff_seconds=(0,))
    with patch.object(executors, "_resolve_binary", return_value=str(child)), \
         patch("runtime.orchestrator.throttle.get_throttle", return_value=throttle):
        result = executor.run(tmp_path, "synthetic", timeout_seconds=5)
    assert result.success is (returncode == 0)
    assert result.returncode == returncode
    assert result.rate_limited is rate_limited
    assert result.failure_category == (None if returncode == 0 else "provider_nonzero")
    assert len(calls.read_text().splitlines()) == (2 if rate_limited and returncode else 1)


@pytest.mark.parametrize("signature,evicted", [
    ({"type": "error", "sessionID": "", "error": {"type": "unknown", "message": "Session not found"}}, True),
    ({"type": "error", "sessionID": "", "error": {"type": "provider.no-route", "message": "Session not found"}}, False),
    ({"type": "error", "sessionID": "", "error": {"type": "unknown", "message": "Unauthorized: Session not found"}}, False),
    ({"type": "error", "sessionID": "ses_other", "error": {"type": "unknown", "message": "Session not found"}}, False),
    ({"type": "text", "sessionID": "", "error": {"type": "unknown", "message": "Session not found"}}, False),
    (None, False),
])
async def test_eviction_invalidation_before_one_fresh_retry(
    org: OrgState, signature: dict | None, evicted: bool,
) -> None:
    definition = org.root / "org/agents/worker.md"
    definition.write_text(definition.read_text().replace("executor: claude", "executor: opencode"))
    token = seed(org, history=["DELIVERED"], required=["REQUIRED"], resume=True)

    class Provider:
        def __init__(self) -> None:
            self.calls: list[dict] = []
            self.sessions: list[tuple] = []

        def run(self, **kwargs: Any) -> ExecutorResult:
            self.calls.append(kwargs)
            self.sessions.append(org.db.get_thread_session("THR-size", "worker"))
            owner = current_thread_preparation()
            assert owner is not None
            owner.retry_schedule("provider", ())
            owner.before_selflaunch()
            kwargs["on_started"](424242)
            # Keep fallback failure real: it must not retry again or restore the evicted id.
            output = json.dumps({"timestamp": 1730000000000, **signature}) if signature is not None else "malformed JSON"
            return ExecutorResult(success=False, duration_seconds=0, returncode=1,
                                  stdout_tail=output, stderr_tail="", session_id="synthetic-runtime")

    provider = Provider()
    await drive(org, token, provider)
    assert provider.calls[0]["resume_session_id"] == "synthetic-sid"
    assert len(provider.calls) == (2 if evicted else 1)
    if evicted:
        assert provider.sessions == [("synthetic-sid", 1), (None, 1)]
        assert not provider.calls[1].get("resume_session_id")
        assert "DELIVERED" in provider.calls[1]["prompt"] and "REQUIRED" in provider.calls[1]["prompt"]
    assert org.db.get_thread_session("THR-size", "worker") == ((None, 1) if evicted else ("synthetic-sid", 1))
    assert org.db.get_reply_delivery_state("THR-size", "worker").acknowledged_through_seq == 1
    assert org.db.get_invocation_any_status(token).status == ThreadInvocationStatus.FAILED
