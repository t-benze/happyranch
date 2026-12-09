# Private thread CLI evidence

Supported focused commands (outside retired suites):

```sh
uv run --frozen python cli/tests/thread_files_cases.py
uv run --frozen python cli/tests/thread_files_cases.py --http
```

Use a durable job for `--http`; it owns the disposable real daemon, isolated
runtime, TCP port and fixture capacity. It runs real CLI child processes, writes
and counts a 1,000,000,000-byte source, records per-child peak RSS with GNU time,
downloads and hashes, asserts message counts, and exercises post-COMMIT 500
reconciliation, corrupt download, +1 limits and disabled/unconfigured storage.
`--http --bytes 2097155` is a smaller fixture diagnostic, not 1 GB qualification.
The fixture closes its listener/lifespan and removes the large files in finally.
The output receipt must be read; job admission is not success.

The ordinary cases use HTTPX's supported MockTransport only at the remote
boundary. They assert the actual CLI request sequence/headers/chunk bytes,
source-change refusal, stdout/exit decisions, retry bounds, and filesystem
atomicity/cleanup; they do not claim to verify daemon protocol correctness.
The retained P4/P5 HTTP cases cover the server; the `--http` selection adds real
CLI process behavior missing from those keepers. No production test-only seam
or new dependency is introduced. Case-specific authoring answers and the
attributable mutation/pass evidence belong in the PR and task handoff.

`ThreadFileClient.tla` models one Ready draft, one immutable send identity,
response loss before/after COMMIT, delayed original COMMIT, status, and the
verified-save gate. It abstracts proof validity, byte/hash calculation, upload
custody, cancellation, storage faults, retries and time; those remain real-code
cases and P4/P5's models. This is a safety model, not a refinement or liveness
proof. `OneSend` prevents a new request under an uncertain result, `HonestSent`
requires a confirmed commit, and `VerifiedSave` requires validation before save.
The unsafe configuration deliberately permits an unknown-result resend and
must fail `OneSend` (TLC exit 12).

With the existing TLC jar in a task-owned temporary directory, run from the
worktree (use separate task-temp metadata directories; no generated files in Git):

```sh
java -cp "$TMPDIR/tla2tools.jar" tlc2.TLC -workers 1 -metadir "$TMPDIR/tlc-cli-safe" -config cli/tests/ThreadFileClient.cfg cli/tests/ThreadFileClient.tla
java -cp "$TMPDIR/tla2tools.jar" tlc2.TLC -workers 1 -metadir "$TMPDIR/tlc-cli-unsafe" -config cli/tests/ThreadFileClient-unsafe.cfg cli/tests/ThreadFileClient.tla
```
