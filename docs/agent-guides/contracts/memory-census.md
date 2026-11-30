# Memory census and reporting contracts

> Moved verbatim from the repository-root `AGENTS.md` on 2026-10-30. Sections keep
> their original relative order. Where a later section says it supersedes or
> extends an earlier one, the later section controls; sections marked
> "Historical" are retained evidence, not current instructions.

Automatic memory compaction defaults to `enabled: true` and
`auto_trigger_entry_count: 150`, including when `memory_compaction` is absent.
The other policy defaults remain 10/45/7/25 (salience floor/stale days/superseded
grace days/eviction cap). Explicit `enabled: false` disables apply and auto;
explicit threshold zero disables auto alone. Ordinary adds and dream reflections
can trigger a worker-thread sweep; inherited Instill writes and updates cannot.
After persistence, every automatic eviction uses the existing
`memory_lifecycle_changed` audit under `AGENT-{agent}` with
`id/from_lifecycle/to_lifecycle/reason/source`, original valid/superseded state
and `source: compaction`. Sweep/audit failures warn without aborting an add or
suppressing `memory_added`. These lifecycle rows do not establish observation
census or collection health. See the [memory retirement spec](../../specs/2026-05-13-per-agent-learnings-structural-upgrade-design.md#memory-compaction-and-retirement-thr-366-pr-b).

- **Observation-only memory census (THR-091).** Real `OrgState` attaches a
  boot-local observer before workers. Actual `_run_agent` entry reserves intent
  independently of starts/impressions/reads; the same structured render freezes
  disabled/empty/nonempty expectations. Existing task-scoped audit rows record
  identity/binding/started-callback occurrences/own terminal plus seals. Loss,
  corruption, zero/pending/unknown population and failed initialization remain
  unavailable; application returns/exceptions and session ownership stay intact.
  Seals checkpoint counters without history reads and explicitly remain
  `census_not_reconciled`. Exhaustive read validation is bounded and compares
  closing semantic observer/database facts; movement or work exhaustion refuses.
  Internal census validity is never collection health or epoch authority.
  Seal-action `/audit` adds the closed optional serving-observation/loaded-identity
  view described in the corrective memory spec; it performs zero durable writes.
  G1 validates exact admitted manager/independent-QA results, prior finite
  delegation/command, real owned jobs/outputs and ROOT/CHILD operation evidence.
  Final acceptance appends an epoch; equivalent replay preserves its original
  boundary. Probe age <=48h applies at initial/reset final commit. Reports
  authenticate original admission and current full health without age-expiring
  that epoch. Installed acceptance and operational venues remain separate gates.
  See the memory section in the feature guide.

**Memory reporting core (THR-091).** Backend and CLI use one pure observation-only
reducer and consume only persisted version1 exposure metadata. Before empty or
short returns, backend reads a coherent bounded multi-table evidence snapshot;
CLI consumes one authenticated parameter-free
`GET /api/v1/orgs/{slug}/audit/memory-collection` with closed
`tables`/`view`/`outputs`/`cutoff` envelope. The server owns the original budget,
full current internal snapshots and complete native selected pair, including
all attempts and synchronous charged raw failed-pair acknowledgement. No client
fallback to multipage acquisition exists. Both original identity/file allowances
and all original caps remain; caller cutoffs affect reporting only. CLI role
bracketing, reduction and buffered JSON/text rendering retain one original
client deadline through successful return. Cooperative checks are not hard
OS-I/O/stdout timing. Existing auth and remote/native policy remain authoritative.
Accepted epochs additionally require complete original results/jobs/outputs and
stable serving bookends. Acquisition
failures refuse as `acquisition_unavailable`, with no partial CLI stdout. Tagged
G1 authority is revalidated through the shared reducer and serving audit view;
unversioned or damaged evidence remains `insufficient_instrumentation`.
`session_start` denotes intended invocations. Valid reports exclude synthetic,
recovery and pre-start tuples; raw sample counts alone cannot enable collection.
`by_session_kind` and `session_lifecycle` expose disjoint first-launch, job-resume,
retry and retry-resume diagnostics. Natural and excluded intervals both own
SID-less ends; excluded sessions never enter natural metrics. Any credited read or
search after retirement closes eligibility; valid earlier history remains.
Missing/ambiguous evidence yields unknown/null hard-zero fields, and absent kinds
report no observed population. Memory get/search credit trusts the supplied live
SID matching live org/agent context; deliberately supplying another same-agent
task's live SID credits that selected session. This is a known observational
trust limit, not authentication or hostile-caller proof; D establishes no actual
caller identity. Founder THR-091 seq401 declined `caller_task_id` and accepted A
on completed JOB-4624's other resume/retry/overlap/ended/absent/lifecycle/cleanup
results without rerun, making explicit foreign-live-SID rejection non-gating.
Original JOB-4624 exit1/raw FAIL and TASK-11402 QA REVISE remain historical and
unchanged. Ended/absent selectors remain uncredited and POST-retirement credit
remains hard-zero; earlier legitimate active reads remain valid. Restart, merge
and this documentation accept neither B, C nor an epoch; original admission,
current full health, immutable epoch and frozen observation rules remain.
An operational accepted epoch and its independent within48h health duty are
separate from source tests, review, CI and deployment. See the memory sections in
`features-and-invariants.md`, `web-and-cli.md` and the current corrective spec.

## Memory census and report readers (THR-091 seq428/480)

A closed failed-before-exposure invocation stays in every attempted/persisted
count, ordinal, digest and seal, with no shown/natural-session denominator.
Only one ordered authenticated intent/identity/raised-terminal tuple with actual
failed lifecycle, correct parent/type/population, Boolean false expectation and
binding, INTEGER0 launch callbacks, explicit null success/returncode and complete
absence of exposure/callback/credited get/search qualifies for this class.
Founder THR091seq532 separately permits a POST-expectation class: exactly one
ordered truthful intent/identity/expectation/raised-terminal, same tuple and
complete failed lifecycle/ancestry, true expectation/false binding/INTEGER0/null/
null, full renderer facts and positive CURRENT-attempt native no-AGENT-launch
proof. Only the exact source-resolved initial host ordinal-zero retry
cleanup_failed raise BEFORE FIFO/backend/commit/provider is supported; native
invocation/attempt/logical-owner/SID/order and ALL four source sites must agree.
Current identity-bound sites and the separate shipped5a19e562 path
(orchestrator1506/1817, host1402, Pause510) retain their own meanings; current
Pause510 is a different coding guard. Mixed/unknown source paths refuse.
Inherited first_cause,
repository_pull, refused kind, no callback/rows/steps alone never prove no launch.
Later retries, partial launch, callback failure, malformed/duplicate/contradictory
or unknown AGENT paths refuse. Preparation Git is distinct from AGENT execution.
Preparation/outer cleanup/close/release custody is NOT an admission condition;
its uncertainty remains separately UNKNOWN, never clean/settled/quiescent/closed.
TASK11977 is evaluated from actual facts, with no task-ID exception; JOB4909
remains failed acquisition before validators. Both classes preserve every census
count/digest/seal/error, stable complete acquisition and in-flight rules. Shared
native/HTTP reduction gives only exact classified invocations zero denominator/
credit. Health digest/loaded helper/native-function identity changes require
fresh qualified acceptance; original receipts/epoch bytes remain unchanged.
No producer/API/custody/writer/history/permission or operational grant follows.
The seq480 scope is boot/epoch activity plus referenced lifecycle, ancestry,
retry, QA/job and epoch/invalidation dependencies, including current activity on
old retired SIDs. Unrelated global same-SID searches are outside admission under
PR1084's supplied-liveSID trust limit; same-owner contradictions still refuse.
Historical `memory_read` ownership uses payload.task_id, preserving its outer
AGENT scope. Each capture exhausts the existing action read once under the same
work/transport budgets and selects only required full-history owners; closing
and atomic rereads rediscover late payload-owned rows. Scan exhaustion refuses.
Observer, native/HTTP, both report front doors, preparation and locked reread use
one selector and recompute membership at closing/commit, including new relevant
controls/results/retries. No-epoch diagnostics remain CLOSED. Finite work,
transport, guarded public-server/native SQLite VM and cooperative lock refusal
plus scan-measurement/RSS limitations are documented in the corrective memory spec; limits never validate
a prefix or repair producer errors. Full bounded selected audit/task/result
evidence, independent counts/digests/seals and stable semantic bookends are required; missing/unknown/duplicate/contradictory,
pending/moving/error or all-failure evidence refuses. Normal exposed/in-flight
checks, temporal post-retirement zero, source/boot/cohort, original epoch/reset
contract and thresholds remain. Classification grants no B/C/health acceptance.

Capture task comparisons use one ordered pair relation (THR-091 seq557/559/560).
The unary projection excludes only valid rendering timestamps at
pause.observed_at, pause.blockers[*].observed_at and child_wait.observed_at.
An otherwise equal pair may additionally advance BOTH last_heartbeat and its
accompanying updated_at: all four stamps must be present aware strings and
both later instants must be strictly forward. Updated-at-only, heartbeat-only,
equal/reverse or missing/malformed/naive changed stamps refuse. Exact unchanged
projected pairs remain equal; malformed/unknown values never disappear or
justify a changed pair. All other fields, membership and JSON scalar types stay
significant. Raw tasks remain intact. Native/HTTP reports, repeated dependency
captures, acceptance preparation and current-epoch captures share this relation;
locked publication rereads and control invariants retain exact record equality.
Serving movement still requires one fresh complete stable pair under the shared
budgets below; an earlier failed pair never supplies an accepted half.
Invocation-exception diagnostics add only correlated class/bounded frame-location
metadata; no exception messages/source lines/locals are added. Existing failure,
terminal, wake/thread and control effects remain. Original launch cause is unknown.
See the corrective memory spec and the maintained agent guides.

Founder THR091seq557/559/560 permits at most0.5s CUMULATIVE DB-lock
admission wait across BOTH revision bookends and ALL whole-pair attempts,
clipped by the ORIGINAL enclosing acquisition deadline. Nested reads share
admission and SQL work, and release DB ownership before metadata/file/network
work. Only concurrent-write movement retries a wholly NEW opening snapshot/
revision -> identity -> identity -> revision/closing snapshot pair. The original
source/identity/boot/context fence survives retries; hard errors, malformed or
sticky state, observer replacement and cohort/profile/provider/path drift refuse
without another attempt. Failed raw pairs use existing bounded logging, charged
against the same work/byte budget. One stable complete pair is accepted with no
stitching. Deadline, SQL VM/rows/bytes, closure/request/transport and per-identity
file allowances never replenish per attempt. Source/lint evidence is not loaded
qualification, health, B/C acceptance or epoch start. Cooperative work checks
provide no hard OS-I/O/RSS guarantee.

THR-336 cleanup B binds workflow loaded-code identity to the serving final
schema readers and sequential history/layout readers, plus the actual mounted
`SequentialDispatcher` entry, queue-admission, callback and outer-settlement
methods. The retired Coding release-import store and operational validators
are no longer required. Observation still checks actual module/function/code
identity, bound self/org, the OrgState validator alias and closing bindings;
it never imports, reloads or constructs replacements to make evidence available.
An existing unavailable alias or module remains unavailable. All source/file,
byte/work/deadline limits and independent identity bookends are retained.

The existing hard-failure warning may include one `loaded_source_comparison`
for the first genuine loaded/source hash inequality: opening/closing pass,
actual selection ordinal (including builtin adapters and backend methods), module,
function and both code qualnames, already-read source-file SHA256, the exact two
compared hashes, and differing top-level projection field names only. The same
projections supply hashing and field comparison; selection order and fingerprint
format remain unchanged. Names are ASCII identifiers/qualnames of at most256 characters
or null when unavailable/unsupported; digests are64 lowercase hex characters
or null, ordinal is1..256, and the field list has at most13 fixed allowed names.
The complete canonical JSON addition, including its wrapper and encoding, is
at most2048 bytes and consumes the original aggregate work/row/byte/deadline
budget without replenishment. Missing capacity or secondary construction,
publication or logging failure leaves diagnostic evidence unavailable and the
known `identity_loaded_source_mismatch` primary intact, with null identity/cutoff.
Optional current-epoch enrichment returns that failed serving view unchanged
before nested budget admission or evidence reads, including when secondary
diagnostic/warning work exhausted the original deadline. The seal-observation
caller retains its error and boot/time correlation, with null identity, cutoff
and epoch references; this adds no allowance or successful result. Successful
and unrelated-error views keep the existing enrichment and deadline checks.
No source/constants/locals/exception contents, new response keys or sinks are
added. A warning return does not prove delivery; this optional diagnostic does
not change the separate acknowledged raw-pair requirement for movement retry.

Completed file, cohort, comparison and validation work is checked against the
same original deadline before successful serving/report/preparation/current-epoch
returns, including no-control and HTTP cutoff paths. Both full internal snapshots
must validate every required counter/digest/reference/seal field before movement
can retry; the abbreviated public boot projection has a separate validation mode.
Retry requires a full write and flush of the raw pair through an existing standard
synchronous stream/file log sink, with filters and formatting applied. Disabled,
filtered, unavailable, short or failed delivery without another acknowledged sink
refuses; a normal warning return is insufficient. Serialization and formatted
bytes consume the original aggregate budget. This establishes synchronous delivery,
not crash/fsync durability or hard OS-I/O timing. Deadline checks precede successful
read results and never reclassify an already successful publication COMMIT.
