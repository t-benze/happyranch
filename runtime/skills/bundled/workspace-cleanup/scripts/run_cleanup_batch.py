#!/usr/bin/env python3
"""Durable bounded batch driver for the bundled workspace cleanup runner."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
from typing import Any

sys.dont_write_bytecode = True
from prepare_cleanup import (CAP, EVIDENCE_CAP, acknowledgement, canonical_record,
                             create_attempt, digest, evidence_context, validate_coverage,
                             beneath, history_input, native_inputs, native_capture_failure,
                             validate_eligibility, write_json)


_ROW_KEYS = {
    "candidate", "containing", "kind", "allocated_bytes", "argv",
    "started_at", "ended_at", "terminal", "exit_code", "receipt",
    "stdout", "stderr", "error", "ordinal", "attempt_sha256", "eligible_sha256",
}
_PRE_ACTION_DECISIONS = {"refused", "report_only", "inventory_only"}
_REMOVAL_DECISIONS = {"removed_cache", "removed_worktree"}
_ANOMALY_DECISIONS = {"removed_with_anomaly", "isolation_anomaly"}
_MEASUREMENT_KEYS = {
    "path", "apparent_bytes_before", "allocated_bytes_before",
    "apparent_bytes_after", "allocated_bytes_after",
    "filesystem_free_before", "filesystem_free_after", "filesystem_free_delta",
}


def _utc_now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat()


def _load_manifest(path: Path) -> list[dict[str, Any]]:
    text = path.read_text(encoding="utf-8")
    try:
        value = json.loads(text)
    except json.JSONDecodeError:
        value = [json.loads(line) for line in text.splitlines() if line.strip()]
    if isinstance(value, dict):
        value = [value]
    if not isinstance(value, list):
        raise ValueError("manifest must be a JSON array or JSONL rows")
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in value:
        if not isinstance(item, dict) or set(item) != {
            "candidate", "containing", "kind", "allocated_bytes",
        }:
            raise ValueError("manifest row has an invalid schema")
        candidate = item["candidate"]
        containing = item["containing"]
        kind = item["kind"]
        size = item["allocated_bytes"]
        if (not isinstance(candidate, str) or not candidate.startswith("/")
                or not isinstance(containing, str) or not containing.startswith("/")
                or kind not in {"worktree", "cache"}
                or isinstance(size, bool) or not isinstance(size, int) or size < 0):
            raise ValueError("manifest row contains an invalid value")
        if candidate in seen:
            raise ValueError("manifest contains a duplicate candidate")
        seen.add(candidate)
        rows.append(dict(item))
    return sorted(
        rows,
        key=lambda row: (
            0 if row["kind"] == "worktree" else 1,
            -row["allocated_bytes"],
            row["candidate"],
        ),
    )


def _command(runner: Path, item: dict[str, Any]) -> list[str]:
    return ["bash", str(runner), item["candidate"], item["containing"]]


def _timestamp(value: Any) -> dt.datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else None


def _integer(value: Any, *, negative: bool = False) -> bool:
    return (not isinstance(value, bool) and isinstance(value, int)
            and (negative or value >= 0))


def _measurement_receipt(
    receipt: dict[str, Any], *, allow_unavailable_after: bool = False,
) -> bool:
    if not _MEASUREMENT_KEYS <= set(receipt):
        return False
    if not isinstance(receipt["path"], str) or not receipt["path"].startswith("/"):
        return False
    for key in _MEASUREMENT_KEYS - {"path", "filesystem_free_delta"}:
        value = receipt[key]
        if (value is None and not (
                allow_unavailable_after and key in {
                    "apparent_bytes_after", "allocated_bytes_after",
                })) or (value is not None and not _integer(value)):
            return False
    return _integer(receipt["filesystem_free_delta"], negative=True)


def _anomaly_measurements(receipt: dict[str, Any]) -> bool:
    expected = _MEASUREMENT_KEYS | {
        "decision", "anomaly", "residual_locations", "measurement_error",
    }
    if (set(receipt) != expected
            or not _measurement_receipt(receipt, allow_unavailable_after=True)):
        return False
    locations = receipt["residual_locations"]
    if not isinstance(locations, dict) or set(locations) != {
        "original", "isolated_candidate", "isolation_directory_residue",
    }:
        return False
    location_keys = {
        "path", "exists", "identity", "apparent_bytes", "allocated_bytes", "measurement_error",
    }
    for value in locations.values():
        if not isinstance(value, dict) or set(value) != location_keys:
            return False
        if not isinstance(value["path"], str) or (value["exists"] is not None and type(value["exists"]) is not bool):
            return False
        identity = value['identity']
        if identity is not None and (not isinstance(identity, list) or len(identity) != 4
                                     or any(not _integer(v) for v in identity)):
            return False
        error = value["measurement_error"]
        if error is not None and (not isinstance(error, str) or not error):
            return False
        for key in ("apparent_bytes", "allocated_bytes"):
            if value[key] is not None and not _integer(value[key]):
                return False
    error = receipt["measurement_error"]
    if error is not None and (not isinstance(error, str) or not error):
        return False
    return ((receipt["apparent_bytes_after"] is None) == (error is not None)
            and (receipt["allocated_bytes_after"] is None) == (error is not None))


def _valid_receipt(
    receipt: Any, exit_code: int, item: dict[str, Any],
) -> bool:
    if not isinstance(receipt, dict):
        return False
    decision = receipt.get("decision")
    if decision in _PRE_ACTION_DECISIONS:
        return (exit_code == 2 and set(receipt) == {"decision", "reason"}
                and isinstance(receipt.get("reason"), str) and bool(receipt["reason"]))
    if decision in _REMOVAL_DECISIONS:
        expected = (
            "removed_worktree" if item["kind"] == "worktree" else "removed_cache"
        )
        return (decision == expected and receipt.get("path") == item["candidate"]
                and exit_code == 0
                and set(receipt) == _MEASUREMENT_KEYS | {"decision"}
                and _measurement_receipt(receipt))
    if decision in _ANOMALY_DECISIONS:
        return (receipt.get("path") == item["candidate"]
                and (decision != "isolation_anomaly" or item["kind"] == "cache")
                and exit_code == 3 and _anomaly_measurements(receipt)
                and isinstance(receipt.get("anomaly"), str)
                and bool(receipt["anomaly"]))
    return False


def _safe_terminal_row(
    row: Any, item: dict[str, Any], runner: Path, number: int,
) -> None:
    if not isinstance(row, dict) or set(row) != _ROW_KEYS:
        raise ValueError(f"journal row {number} has an invalid schema")
    for key in ("candidate", "containing", "kind", "allocated_bytes"):
        if row[key] != item[key] or type(row[key]) is not type(item[key]):
            raise ValueError(f"journal row {number} does not match the manifest")
    if row["argv"] != _command(runner, item):
        raise ValueError(f"journal row {number} has stale argv")
    started = _timestamp(row["started_at"])
    ended = _timestamp(row["ended_at"])
    if started is None or ended is None or ended < started or row["terminal"] is not True:
        raise ValueError(f"journal row {number} has invalid terminal timestamps")
    exit_code = row["exit_code"]
    if isinstance(exit_code, bool) or not isinstance(exit_code, int):
        raise ValueError(f"journal row {number} has invalid exit code")
    if row["stdout"] is not None or not isinstance(row["stderr"], str):
        raise ValueError(f"journal row {number} has invalid captured output")
    if row["error"] is not None:
        raise ValueError(f"journal row {number} records an unsafe halted outcome")
    if not _valid_receipt(row["receipt"], exit_code, item):
        raise ValueError(f"journal row {number} has an exit/receipt mismatch")
    if exit_code not in (0, 2):
        raise ValueError(f"journal row {number} records an anomaly halt")


def _completed_candidates(
    path: Path, manifest: list[dict[str, Any]], runner: Path,
    context: dict[str, Any], *, recovery: bool = False,
) -> set[str]:
    # Do not return any partial skip set. Whole namespace and journal join first.
    rows = validate_coverage(context, manifest, recovery=recovery)
    by_candidate = {item["candidate"]: item for item in manifest}
    for number, row in enumerate(rows, 1):
        _safe_terminal_row(row, by_candidate[row['candidate']], runner, number)
    return {row['candidate'] for row in rows}


def _append_durable(handle: Any, row: dict[str, Any]) -> tuple[int, int]:
    prefix = Path(handle.name).read_bytes()
    encoded = (json.dumps(row, sort_keys=True, separators=(",", ":")) + "\n").encode()
    if len(prefix) + len(encoded) > EVIDENCE_CAP:
        raise ValueError('journal_cap')
    handle.write(encoded.decode())
    handle.flush()
    os.fsync(handle.fileno())
    if Path(handle.name).read_bytes() != prefix + encoded:
        raise ValueError('journal_byte_verification_failed')
    return len(prefix), len(prefix) + len(encoded)


def _receipt(stdout: str) -> dict[str, Any] | None:
    try:
        value = json.loads(stdout)
    except json.JSONDecodeError:
        return None
    return value if isinstance(value, dict) and isinstance(value.get("decision"), str) else None


def _text(value: str | bytes | None) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return value


def _group_exists(process_group: int) -> bool:
    """Retain live or unknown groups, excluding positively observed dead members."""
    try:
        os.killpg(process_group, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    # killpg(0) also succeeds for zombies awaiting their parent's waitpid.
    # They cannot execute or retain descriptors; a normal receipt must not
    # become an anomaly merely because an exited descendant is not yet reaped.
    # Include Linux threads: an exited leader can still have live siblings.
    # Any incomplete observation remains residue, including a still-existing
    # group absent from the table.
    try:
        result = subprocess.run(
            ['ps', '-A', *(['-L'] if sys.platform == 'linux' else []), '-o', 'pgid=,stat='], stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, text=True, timeout=0.5,
        )
        if result.returncode or len(result.stdout) > 1 << 20:
            return True
        found = False
        for line in result.stdout.splitlines():
            fields = line.split()
            if len(fields) != 2 or not fields[0].isascii() or not fields[0].isdigit():
                return True
            if int(fields[0]) == process_group:
                found = True
                if fields[1][0] not in {'Z', 'X'}:
                    return True
        if found:
            return False
    except (OSError, subprocess.SubprocessError, UnicodeError):
        return True
    try:
        os.killpg(process_group, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _terminate_group(
    process: subprocess.Popen[str], stdout: str | bytes | None, stderr: str | bytes | None,
    *, grace_seconds: float = 0.1,
) -> tuple[str, str, str]:
    process_group = process.pid
    try:
        os.killpg(process_group, signal.SIGTERM)
    except ProcessLookupError:
        pass
    # Outer capture gives the batch time to reconcile its separately owned
    # candidate group before escalation. Candidate capture children inherit it.
    deadline = time.monotonic() + grace_seconds
    while _group_exists(process_group) and time.monotonic() < deadline:
        process.poll()
        time.sleep(0.01)
    try:
        os.killpg(process_group, signal.SIGKILL)
    except ProcessLookupError:
        pass
    drain_unknown = False
    try:
        tail_stdout, tail_stderr = process.communicate(timeout=2.0)
    except subprocess.TimeoutExpired as exc:
        try:
            os.killpg(process_group, signal.SIGKILL)
        except ProcessLookupError:
            pass
        try:
            tail_stdout, tail_stderr = process.communicate(timeout=2.0)
        except subprocess.TimeoutExpired as final:
            tail_stdout, tail_stderr = final.stdout or exc.stdout, final.stderr or exc.stderr
            drain_unknown = True
            for stream in (process.stdout, process.stderr):
                if stream is not None:
                    stream.close()
            process.poll()
    # communicate returns the whole stream, including TimeoutExpired's prefix.
    captured_stdout = _text(tail_stdout) if tail_stdout is not None else _text(stdout)
    captured_stderr = _text(tail_stderr) if tail_stderr is not None else _text(stderr)
    deadline = time.monotonic() + 2.0
    while _group_exists(process_group) and time.monotonic() < deadline:
        try:
            os.killpg(process_group, signal.SIGKILL)
        except ProcessLookupError:
            break
        time.sleep(0.05)
    error = (
        "timeout_group_survival_unverified"
        if drain_unknown or _group_exists(process_group) else "timeout_group_terminated"
    )
    return captured_stdout, captured_stderr, error


def _halt_reason(row: dict[str, Any]) -> str | None:
    exit_code = row["exit_code"]
    receipt = row["receipt"]
    if row["error"] is not None:
        return row["error"]
    if isinstance(exit_code, int) and exit_code < 0:
        return "runner_signal"
    if exit_code == 3:
        if (_valid_receipt(receipt, exit_code, row)
                and receipt.get("decision") in _ANOMALY_DECISIONS):
            return str(receipt["decision"])
        return "exit_3_unclassified"
    if not isinstance(exit_code, int) or not _valid_receipt(receipt, exit_code, row):
        return "unclassifiable_outcome"
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--journal", type=Path, required=True)
    parser.add_argument("--history-exclusions", type=Path, required=True)
    parser.add_argument("--evidence-dir", type=Path, required=True)
    parser.add_argument("--only-candidate")
    parser.add_argument("--only-containing")
    parser.add_argument(
        "--runner", type=Path,
        default=Path(__file__).with_name("run_cleanup_candidate.sh"),
    )
    parser.add_argument("--max-candidates", type=int, default=100)
    parser.add_argument("--deadline-seconds", type=float, default=2400.0)
    parser.add_argument("--candidate-timeout-seconds", type=float, default=300.0)
    args = parser.parse_args(argv)
    if (args.max_candidates < 1 or args.deadline_seconds <= 0
            or args.candidate_timeout_seconds <= 0):
        parser.error("bounds must be positive")
    try:
        if args.runner.resolve() != Path(__file__).with_name('run_cleanup_candidate.sh').resolve():
            raise ValueError('runner_must_be_shipping_source')
        args.runner = args.runner.resolve()
        context = evidence_context(args.manifest, args.history_exclusions, args.journal, args.evidence_dir)
        rows = _load_manifest(args.manifest)
        if len(rows) > CAP:
            raise ValueError('frozen_manifest_cap')
        _, exclusions = history_input(args.history_exclusions)
        if any(beneath(Path(row[k]), old) or beneath(old, Path(row[k]))
               for row in rows for k in ('candidate', 'containing') for old in exclusions):
            raise ValueError('manifest_history_overlap')
        if (args.only_candidate is not None and sum(
                row['candidate'] == args.only_candidate and row['containing'] == args.only_containing
                for row in rows) != 1) or (args.only_candidate is None and args.only_containing is not None):
            raise ValueError('direct_literal_identity_not_in_manifest')
        args.evidence_dir.mkdir(parents=True, exist_ok=True)
        namespace = args.evidence_dir / 'attempts'
        prior_invocation = namespace.exists() or namespace.is_symlink() or args.journal.exists()
        namespace.mkdir(exist_ok=True)
        completed = _completed_candidates(args.journal, rows, args.runner, context,
                                          recovery=prior_invocation)
    except (OSError, ValueError, TypeError, KeyError, json.JSONDecodeError) as exc:
        print(f"invalid input: {exc}", file=sys.stderr)
        return 2
    if not args.runner.is_file():
        print("runner is not a regular file", file=sys.stderr)
        return 2

    started = time.monotonic()
    invoked = 0
    stop_reason = "complete"
    exit_code = 0
    args.journal.parent.mkdir(parents=True, exist_ok=True)
    with args.journal.open("a", encoding="utf-8") as journal:
        for ordinal, item in enumerate(rows, 1):
            if item["candidate"] in completed:
                continue
            if args.only_candidate is not None and item['candidate'] != args.only_candidate:
                continue
            try:
                _completed_candidates(args.journal, rows, args.runner, context)
                if evidence_context(args.manifest, args.history_exclusions, args.journal, args.evidence_dir) != context:
                    raise ValueError('batch_binding_drift')
            except (OSError, ValueError, TypeError, KeyError) as exc:
                print(f'coverage preflight failed: {exc}', file=sys.stderr)
                return 3
            if invoked >= args.max_candidates:
                stop_reason = "max_candidates"
                break
            remaining = args.deadline_seconds - (time.monotonic() - started)
            if remaining <= 0:
                stop_reason = "deadline"
                break
            command = _command(args.runner, item)
            try:
                attempt = create_attempt(context, item, ordinal, command)
            except (OSError, ValueError, TypeError) as exc:
                print(f'attempt publication failed: {exc}', file=sys.stderr)
                return 3
            row: dict[str, Any] = {
                'ordinal': ordinal, 'attempt_sha256': digest(attempt / 'attempt.json'), 'eligible_sha256': None,
                **item, "argv": command, "started_at": _utc_now(), "terminal": True,
            }
            process: subprocess.Popen[str] | None = None
            pending_signal = None
            def interrupted(signum: int, frame: Any) -> None:
                nonlocal pending_signal
                pending_signal = signum
                if process is None:
                    return  # Ownership must be assigned before cancellation.
                # Do not use InterruptedError: selectors in communicate would
                # swallow it and keep the separately owned candidate alive.
                raise RuntimeError('batch_signal:' + str(signum))
            old_handlers = {sig: signal.signal(sig, interrupted) for sig in (signal.SIGTERM, signal.SIGINT)}
            try:
                process = subprocess.Popen(
                    command, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                    text=True, start_new_session=True, env={**os.environ, "WC_ATTEMPT": str(attempt)},
                )
                if pending_signal is not None:
                    raise RuntimeError('batch_signal:' + str(pending_signal))
                try:
                    stdout, stderr = process.communicate(
                        timeout=args.candidate_timeout_seconds,
                    )
                    error = None
                    if _group_exists(process.pid):
                        stdout, stderr, termination = _terminate_group(process, stdout, stderr)
                        error = 'runner_group_residue:' + termination
                except subprocess.TimeoutExpired as exc:
                    stdout, stderr, error = _terminate_group(process, exc.stdout, exc.stderr)
                receipt = _receipt(stdout)
                row.update({
                    "ended_at": _utc_now(), "exit_code": process.returncode,
                    "receipt": receipt, "stdout": stdout if receipt is None else None,
                    "stderr": stderr, "error": error,
                })
            except Exception as exc:
                # The wrapper may already be reaped while an owned child lives.
                # Do not let repeated TERM interrupt the actual containment stop.
                for sig in old_handlers:
                    signal.signal(sig, signal.SIG_IGN)
                if process is not None:
                    try:
                        stdout, stderr, termination = _terminate_group(process, "", "")
                    except Exception:
                        stdout, stderr, termination = "", "", "group_survival_unverified"
                else:
                    stdout, stderr, termination = "", "", "not_started_or_reaped"
                row.update({
                    "ended_at": _utc_now(),
                    "exit_code": process.returncode if process is not None else None,
                    "receipt": None, "stdout": stdout, "stderr": stderr,
                    "error": f"runner_error:{type(exc).__name__}:{exc}:{termination}",
                })
            finally:
                for sig, handler in old_handlers.items():
                    signal.signal(sig, handler)
            try:
                if ((attempt / 'evidence-failed').exists()
                        or (isinstance(row['receipt'], dict) and row['receipt'].get('decision') == 'evidence_failure')):
                    row['error'] = (row['error'] + ';' if row['error'] else '') + 'native_capture_or_publication_uncertain'
                row['eligible_sha256'] = validate_eligibility(attempt)
                native = {key: row[key] for key in ('exit_code', 'receipt', 'stdout', 'stderr', 'error')}
                scratch = list(attempt.glob('gates.*'))
                if len(scratch) != 1:
                    raise ValueError('native_gate_namespace_missing')
                native['native_inputs'] = native_inputs(scratch[0])
                failure = native_capture_failure(native['native_inputs'])
                if failure is not None:
                    row['error'] = (row['error'] + ';' if row['error'] else '') + 'native_capture_uncertain:' + failure
                    native['error'] = row['error']
                write_json(attempt / 'terminal-native.json', native)
                canonical_record(attempt / 'terminal-native.json')
                begin, end = _append_durable(journal, row)
                # The acknowledgement is a reference, never a second outcome ledger.
                write_json(attempt / 'ack.json', acknowledgement(attempt, args.journal, begin, end))
            except (OSError, ValueError, TypeError, KeyError) as exc:
                # Retain exact native outcome and independent publication cause. Fallback
                # absence/truncation cannot repair missing positive coverage.
                print(json.dumps({'kind': 'cleanup_terminal_publication_failure', 'row': row,
                                  'error': f'{type(exc).__name__}:{exc}'}, sort_keys=True))
                return 3
            invoked += 1
            halt = _halt_reason(row)
            if halt is not None:
                stop_reason = halt
                exit_code = 3
                break
            try:
                _completed_candidates(args.journal, rows, args.runner, context)
            except (OSError, ValueError, TypeError, KeyError) as exc:
                print(f'post-publication preflight failed: {exc}', file=sys.stderr)
                return 3

    print(json.dumps({
        "invoked": invoked,
        "remaining": sum(row["candidate"] not in completed for row in rows) - invoked,
        "stop_reason": stop_reason,
    }, sort_keys=True))
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
