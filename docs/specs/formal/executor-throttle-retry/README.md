# Executor result classification and bounded throttle retry

PR #1938 recognizes OpenCode v2 typed throttles at the executor result boundary.
This finite model connects that classification to the existing retry decision;
it changes no runtime policy. TLC results are review evidence under the
[coding practice rules](../../../agent-guides/contracts/coding-practice-rules.md),
outside required CI (THR-291).

## Source correspondence

| Model | Shipping source |
| --- | --- |
| `raw`, `Classified`, `Classify` | `runtime/orchestrator/executors.py:_is_opencode_rate_limit`: last usable v2 stdout error; quota/auth/no-route veto status/message; typed rate-limit, status 429 or legacy signature; no usable error falls back to stream signatures |
| `Succeeded`, `RetryWorthy`, `Decide` | `runtime/orchestrator/throttle.py:ProviderThrottle.run`: rate-limited AND unsuccessful; absent success defaults to true; ordinary return on success, non-throttle or exhausted budget |
| `schedule`, `initialOrdinal`, `attempt`, `Backoff` | `ProviderThrottle.run`: attempts = 1 + schedule length; retained provider ordinal/schedule; sleep the indexed delay and repeat spacing without a provider slot, preserving the budget |
| Same retry decision for a contained launch | `runtime/orchestrator/host_supervisor.py:_AttemptContext.set_launch_result`, `HostSessionSupervisor.run`: only a failed rate limit winning the terminal freeze is retry-worthy; finish/release, sleep, fresh admission while attempt < retry limit |
| One retry owner | `executors.py:_run_command` supplies `backoff_seconds=()` for contained launches; `runtime/daemon/state.py` supplies the supervisor limit from the schedule length. The model represents one logical retry loop, without multiplying inner and outer budgets. |
| `<<5, 15, 45>>`, `<<>>` | `runtime/config.py:Settings.executor_rate_limit_backoff_seconds`: current default and retries-disabled schedule. Every retained starting ordinal from zero through exhaustion is explored. |

`Results` ranges over successful, failed and absent-success results, all typed
exclusions, typed throttle, other errors and no usable event, with or without
429 and signature text. Exclusions therefore also cover misleading 429/text.
`raw` abstracts the selected final error and the existing signature predicate;
it does not implement JSON parsing, subprocess execution or provider transport.
The host has Boolean success; absent-success cases model only the conservative
duck-typed direct throttle boundary.

## Checked properties

- `SuccessNeverReplayed`: after success, including a throttle-marked or
  absent-success result, no retry is scheduled and no further launch occurs.
- `ExcludedNeverRetried`: quota/auth/no-route end without scheduling or launching
  a retry, including misleading status/message combinations.
- `BoundedRetries`: spent ordinal never resets and total launches stay within
  the remaining schedule plus the initial launch. `BackoffMatchesSchedule`
  checks the exact consumed default delay sequence, including resumed suffixes.
- `ExhaustedThrottleFails`: the exhausted throttle decision cannot enter backoff
  and returns an ordinary failure. The rate-limited signal may remain on that
  failed result; this does not claim the host rewrites its terminal reason.
- `Terminates`: fair result delivery, classification, decision and backoff reach
  a terminal result even if every attempt is throttled.

The model assumes completed launches and available re-admission, successful
ordinal retention, and no cancellation/timeout/competing terminal winner. Those
host controls can further prevent retries; their races, native cleanup,
durability and wall-clock timing are outside this model. Arbitrary configured
schedules, unbounded retries, thread session eviction, and Python refinement
are not proved. `Backoff` is atomic; its recorded seconds are not a clock proof.
Terminal stuttering is allowed and deadlock checks are disabled; fairness is
conditional on the named actions, never an unconditional provider guarantee.

## Run TLC

Use the pinned official TLC 2.19 / v1.7.4 jar and `/usr/bin/java` from the
[existing recipe](../task-lifecycle/README.md#run-tlc). Jar SHA-256:
`936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88`.
Keep the jar and distinct state directories in task scratch outside the repo.
From this directory, with `TASK_TMP` set to an absolute task scratch path:

```sh
/usr/bin/java -XX:+UseParallelGC -Xmx512m -cp "$TASK_TMP/tla2tools.jar" tlc2.TLC -workers 1 -fp 0 -seed 1 -metadir "$TASK_TMP/states-current" -config current.cfg ExecutorThrottleRetry
/usr/bin/java -XX:+UseParallelGC -Xmx512m -cp "$TASK_TMP/tla2tools.jar" tlc2.TLC -workers 1 -fp 0 -seed 1 -metadir "$TASK_TMP/states-unsafe-success" -config unsafe-success.cfg ExecutorThrottleRetry
```

`current.cfg` must exit 0. `unsafe-success.cfg` deliberately removes the
success conjunction only in the model and must exit 12 at
`SuccessNeverReplayed`: a successful throttle-marked result enters backoff.
Commands, actual state counts and counterexample belong in
`dev_agent/output/TASK-19828/handoff.md` and its linked TLC logs.
No production mutation, test-only runtime seam, dependency or CI gate is added.


THR-465 rerun with TLC 2.19 checked 2,435 distinct states at depth 16
(exit 0). The unsafe-success variant violated SuccessNeverReplayed at
depth 4 (expected exit 12). [LiveCapacity](../task-lifecycle/README.md#live-capacity-thr-465)
separately models worker retention and host release during backoff.
