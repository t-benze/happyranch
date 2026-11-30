# Workflow foundation and document-review contracts

The supported [Draft → Review sequential bundle](reusable-workflows.md#r2-unit-c-supported-draft--review-bundle) uses generic callback@2 and addressed immutable outputs, separately from the retired old lane below. It does not restore activation, human signing/staging or review claim/launch.

The caller-first library cleanup also removes the old Coding dispatcher class.
Its native terminal observation encoder remains for current task and Pause
consumers, with the original payload and validation.


The caller-first K02 cleanup removes the old Coding start, progression and standalone
cancellation library entry points after their runtime mounts retired. Shared
native/history helpers stay while current or later retained readers consume them; this
removal grants no document or Coding execution authority.


THR-336 cleanup B detaches the old Coding setup/import/mapping/queued semantic
loader. Complete current reads instead retain generic dormant source byte/hash,
storage-class, marker and FK/link integrity, and refuse positive old operational
data. Dormant seed rows are neither rewritten nor deleted. Current sequential
source recognition and native completion-audit equality keep their existing
providers, same-snapshot proofs and original retained allowance. The complete
fallback, A-schema/C-selected charges, cumulative counters, deadlines and SQL
hook restoration remain unchanged; uncertain or positive references never become
an EMPTY certificate or receive fresh credit. This source change grants no live
migration, settings, admission or execution authority.

The old Coding source capture, settings publication/view and mapping-admission
library definitions retire after their final old callers. Current native
completion, typed storage and retained-absence helpers remain in their existing
providers with unchanged validation and allowance.

The old activation store and its unused OrgState construction are removed.
Dormant activation SQL and current sequential document outputs remain.

Old template publication and submission/handoff service classes are removed
with their retired transports; generic stored source integrity remains.

Old document revision storage and template compilation models retire with their
semantic consumers. Current sequential definitions keep their own compiler pins.

Old draft/review dispatch and receipt service classes retire after their
mounts. Their dormant rows do not regain execution or callback authority.

Old document review/revision semantic reconstruction and its service-only
principal models are removed. Current workflow authority retains its own model.

The shared old handoff/revision readers and readiness helpers retire after
their final library callers. The cutover reader retains its still-used
compatible-reader guidance and original refusal boundary.

## Retired document transports — THR-336 cleanup B

The legacy template publication, activation, selected review request, author
handoff and revision HTTP routes, CLI verbs and browser mirrors are removed.
They provide no operation replay or history transport. The historical schemas
below describe earlier releases only. Dormant SQL tables and stored bytes remain
unchanged; this source cleanup grants no migration or live-data authority.
Use the current sequential definitions, runs and addressed document outputs.

The old draft, F5 review, submission, revision and review-receipt services are
also detached from OrgState, callbacks, queue/recovery, native launch, Pause
rediscovery and periodic/startup discovery. Persisted unsupported owners remain
fenced; they do not become ordinary work. Shared human-team recovery and reviewer
lookups use the existing sequential dispatcher's org. Current sequential startup
settlement/publication, mixed member-cancel captures and native terminal/outer
observations retain their original owners, budgets and uncertainty.

The mounted load and cutover readers no longer reconstruct the retired
initial-draft, submission, author-handoff, revision or review dispatch graphs.
Positive rows in those operational families refuse as
`workflow_document_data_unsupported`; they are never treated as empty or drained.
Canonical dormant DDL, schema markers, cutover history, generic source byte/digest
and foreign-key checks, current ownership and the sequential readers remain.
The supported Draft → Review bundle uses the current sequential engine.

## Historical foundation and document-review contracts

> Moved verbatim from the repository-root `AGENTS.md` on 2026-10-30. Sections keep
> their original relative order. Where a later section says it supersedes or
> extends an earlier one, the later section controls; sections marked
> "Historical" are retained evidence, not current instructions.

**Document review — THR139465/480/493/506, ROOT TASK10693.**
Template pins supply output/role/outcome labels; there are no template-name
branches. Current r1/r2 and read-only History remain separate; an individual
recorded response does not establish joined approval.
Only current collection validity with approved_use establishes approved input.
Explicit Request changes or Sign off requires exact nonempty operator findings
and a matching @1/@2/@3 command.
Return to author is a separate confirmation following full server readiness;
POST independently rechecks the original r1 CAS and authority. Genuine successor
and new author task IDs/status come from the server, with no optimistic r2 bytes
or receipt. Fresh r2 responses are required; further revision is unsupported.
Frozen original owner-return replay uses current access, identity and authority
admission separately from new-effect readiness. A pending genuine successor's
held/noncurrent collection permits only explicit identical acknowledgement
recovery; it never permits a new command. Current graph/status comes from the
selected successor independently of retained r1. Pending author completion does
not mean r2 reviews closed; unsupported further revision appears only for a
current objected r2 graph.
Independent final-head review/scoped QA and the assigned public synthetic
two-template journey remain separate gates.
Real Founder Request changes AND Sign off and genuine agent judgment remain
UNOBSERVED/root-owned. Python units RETIRED; integration/callback SKIPPED24342;
broad/protected proof UNEXECUTED/FOUNDER-WAIVED139429/430. Required automated
CI/hooks remain Source Boundary Lint + Web Lint(Node24), static only.


**Document revision C1 — Founder THR139seq493/490, ROOT TASK10693.**
The same current Founder owner explicitly returns a fully collected, objected
r1 to the same author with a pinned CAS command. Pending peers survive objections.
POST `/api/v1/orgs/{slug}/workflows/instances/{instance_id}/revisions` takes
`workflow-document-revision-command@1`: operation_key, instance_id, activation_id,
expected_revision=1, predecessor_submission_id/digest, predecessor_round_id and
original authority pin. It returns201 or exact replay200 without another task.
GET `/workflows/revisions/{revision_operation_id}` selects exactly owner-human
bearer or the new-author current session; its closed receipt separates retained
identity/history from current eligibility and exposes no claim/host controls.
The new genuine task owns a new context/intent with admission_kind=revision,
attempt/generation2 and unchanged activation1, owner/binding/authorization/root.
POST `/workflows/revisions/{revision_operation_id}/submissions?session_id=CURRENT`
stages `workflow-author-revision-command@1` with literal2 and artifact_kind=document.
The historical CLI matched these transports; staging required
loopback session proof, without bearer fallback. Browser exposes owner/read only.
Staged G bytes keep permanent NULL legacy result; only the new task's own full
INTEGER callback and successful Boolean-quiescent terminal append the genuine
result link and fresh configured review requests/agent tasks. Review scope,
human/stage commands, receipts, acknowledgement and service join select explicit
@3/r2; old @1/@2 remain literal r1 and byte-compatible. Each current reviewer gets
only its own bounded r1 prior_review. The author gets all closed findings and
only originally addressed inputs. Fresh all-slot approvals yield one service
join; old receipts and tasks never approve r2. Historical r1 is needs_revision
with reason noncurrent_successor after return; current assignment replacement
retains all historical tasks/results/evidence/contributors and receipts.
Layout I changes only the draft admission enum and adds ONE
workflow_document_revision_operations table. F/E/G/H independent readers remain;
H literal r1/unique intent and every old schema/data byte are preserved. A2 fresh
POST `/orgs` creates J + Coding + sequential storage + ownership-2; startup
with an absent DB stays historical. Existing startup/reopen/enable only validates.
The explicit H→I workflow migration command is retired under THR-336 cleanup B.
Existing storage is never upgraded on startup/reopen/enable. Even empty I needs a
compatible reader; no old-reader downgrade claim. Native denies the exact new
author POST using independent raw/normalized one-pass candidates before credentials;
shared normalizer/transport/auth/host permissions remain unchanged.
C1 source is delivered; wider recovery/reassignment/owner transfer/r3/direct-submit,
B2 repository resolution and mounted end-user UI remain separate. Code activation
still refuses409 before allocation. All new behavior/assertion/red-green/mutation/
repetition/proof/executable-QA is UNEXECUTED/FOUNDER-WAIVED139429/430; integration
SKIPPED24342; Python units RETIRED. Retained source assertions have not executed.
Source checks establish no behavior or migration safety. Independent full review,
same-head scoped QA, lint/static gates, normal hooks and manager guarded merge
remain. Founder465 public two-template/revision smoke and actual Founder UI
Request changes AND Sign off remain root-owned UNOBSERVED. This current C1
section supersedes historical C1-pending/fresh-H checkpoint descriptions below.


**Current reviewer staging — Founder THR139seq493/475, ROOT TASK10693.**
Removed in P1b (historical transport): POST `/api/v1/orgs/{slug}/workflows/reviews/stages?session_id=CURRENT` and
the removed CLI formerly exposed the current
non-recovery agent reviewer writer. Selected immutable request scope chooses
`workflow-review-stage-command@1`, `@2` or revision2 `@3`; old families remain closed and byte-compatible.
The five-field @1/@2/@3 acknowledgement (format, stage_event_id, request_digest,
replayed, signed=false) is unsigned. Genuine INTEGER/full callback and successful
Boolean-quiescent terminal under current authority remain necessary for a receipt.
The actual launch supplement carries selected request/digest/revision/outcomes
and staging-before-final-callback instructions; forthcoming invocation identity
is not session admission proof. CLI uses loopback session transport without
bearer fallback or automatic retry. This POST is browser-excluded and denied
natively before credential lookup/injection/forwarding. The private stage-only
comparison independently checks raw and normalized paths: literal query split,
one percent-decode with UTF8 replacement (malformed triplets and plus literal),
one final slash removal, existing prefix strip, exact family. Shared transport,
normalizer, H/G/r1/history and receipt validators retain their contracts.
This supersedes the historical reviewer-stage deferrals below; direct-submit,
B2 repository access, wider recovery/UI and Founder465
public two-template/revision smoke plus real Request changes AND Sign off remain
separate/root-owned. New behavior/proof is UNEXECUTED/FOUNDER-WAIVED139429/430;
integration SKIPPED24342, Python units RETIRED; automation is lint/static only.


**Matched artifact admission B1 — THR139seq480/477, ROOT TASK10693.**
A closed `artifact-review` definition with strict schema_version 4 compiles to
`workflow-artifact-contract@4`; exact pins are workflow-compiler@4,
workflow-validator@4 and operator-input@4. The template selects exactly one
accepted kind in output `{primitive:"immutable-artifact-revision",description,
accepted_kinds:["document"]}` or `["code-change"]`. Role names/kinds/counts,
outcomes, approval, return rules and submission timing remain finite template
data, independently bound to actual current principals. No name/content sniffing
or new product-design branch selects policy. Submission delivery retains the
literal current-author-handoff@1 declaration; B1 implements original-author r1.

Matched activation-request/receipt/authorization/binding/initial-draft-context@4
uses draft-artifact, stage-immutable-artifact, submit-immutable-artifact and the
existing collect-review/approve-planning-input/return-to-author semantics.
These grant preparation/review-input only. Context stores artifact_contract;
request requires repository_access; for documents it is null. Authorization,
binding and context require repository_binding null. A code definition may be
stored, but valid code activation returns409 workflow_repository_reader_unavailable
before instance/task/intent allocation. No code submission, repository reading,
access grant/capsule, execution, merge or delivered-code claim is implemented.

The document r1 chain uses author-handoff-command/request/proof/receipt@2.
Command adds artifact_kind document; proof adds repository_resolution null;
public core adds artifact_kind document. The source supplement gives the actual
@2 command and stable original key, staged before the genuine final callback.
The new submission ID preimage uses workflow-author-handoff@2. The review scope
is workflow-review-request@2 with the explicit artifact identity (org namespace,
instance and output slot), submission ID, strict revision1, document kind, exact
bytes digest and content_digest subject. It adds repository_resolution null.
Human-review-command/proof/receipt, review-stage-command, agent-review-proof,
review-receipt, review-request-receipt and review-join use matched @2 families.
B1 added no stage endpoint; seq475 staging is described above. Selected-principal/grant checks
precede private decode and repeat after waits/in the writer. Both authentic
receipt lanes, INTEGER/full callback and successful Boolean-quiescent terminal,
contributor independence, retained objections and collect-all rules remain.
No object I/O occurs in the writer or historical/cold readers.

Existing @1/@2/@3 historical definitions/contexts and @1 document handoff,
scope/brief/proof/receipt/join interpretations remain byte-exact. Unknown/mixed
families refuse; no relabel, backfill or automatic repin occurs. F/E/G/H DDL,
digests, H17 columns/constraints/revision1/unique intent and marker meanings are
unchanged. Publication requires pre-existing H. Any durable @4 template,
context or authorization already requires a compatible reader before the first
H row; no old-reader downgrade or migration claim follows. Compatible-reader
rollback must retain the new history; deleting/converting it is not authorized.

Prospective frozen reservations (non-null use remains held B2): repository_access
is `{action:"read-repository-artifact",repository_id,recipients}` with ordered
roles author then all reviewers. Binding is `{format:"workflow-repository-binding@1",
action:"read-repository-artifact",org_slug,repository_id,repo_key,origin_digest,
store_owner,authority:{namespace,generation,snapshot_digest},
recipients:[{role,kind,principal,team}],reader:"local-git-objects@1"}`.
Resolution is `{binding,binding_digest,presentation_bytes_base64,presentation_digest}`;
presentation is `{format:"workflow-repository-presentation@1",repository_id,
object_format,head,base,entries:[{path,before,after}]}` with each side null or
`{mode,blob_oid,bytes_base64}`. B1 accepts/stores only null binding/resolution;
these declarations are grammar reservations, never access or object-resolution
proof. Incompatible future shapes need a fresh version.

Existing routes/CLI/TS/OpenAPI carry matched unions, without a new route,
audience, native permission or shared transport change. B2 repository access
and bounded immutable-object reader, C r2/fresh signoffs/direct submission/owner
validity/reassignment/recovery/mounted UI remain held or separate. Founder465
public two-template/revision journeys and actual Founder UI Request changes
and Sign off remain root-owned UNOBSERVED; Phase2 ordered coding/QA/CI/merge is
separate. Behavioral/assertion/red-green/mutation/repetition/proof is UNEXECUTED /
FOUNDER-WAIVED139429/430, never PASS; integration SKIPPED24342 and Python units
RETIRED. Automated checks are lint/static only; no ad hoc E2E/live operation.
Fresh full independent review/scoped QA binds the final actual pushed head.


**Retained artifact foundation A — THR139seq480/477, ROOT TASK10693.** Pure frozen
`artifacts.ArtifactRevision` separates org/instance/stable output slot from a
stored submission ID, strict positive revision, document/code-change subject and
authenticated provenance. Current document integrity and both receipt subject
checks use it; legacy scope/brief wrappers preserve exact historical bytes,
IDs, digest preimages and error/admission ordering. No store/schema/graph import,
I/O or recursive validation enters the pure adapter. Closed canonical code-change
descriptors pin repository/object-format/full head/optional base and navigation,
but mount no repository reader or template admission. Product-design and the
one-human proposal share the document adapter; code shares the representation.
B2 repository resolution and C r2/fresh sign-offs/reassignment/recovery/UI,
Founder465 public/revision/real UI acceptance and Phase2 ordered coding/CI/merge
adapters remain outstanding. Seq493 approves seq475 staging as described above; H revision1/unique intent and @1/@2/@3 history remain unchanged.
Behavior/proof UNEXECUTED/FOUNDER-WAIVED139429/430; integration SKIPPED24342;
Python units RETIRED. Full independent review/scoped QA renew at final head.
Exact grammar: [Features And Invariants](../../agent-guides/features-and-invariants.md).

**U3b(a/b/c/d) dependency-incomplete checkpoint (THR139 395/410/445/457/465).**
Internal F5 staging, genuine successful/quiescent agent receipts and authenticated
human receipts retain matched closed readers and terminal/reaper consumers.
Both receipt writers now collect ALL configured current template slots. Partial
responses preserve peers/findings. All responses with a declared objection close
the round while the instance remains reviewing and derive needs_revision/owner
revision action; no joined event or automatic r2. All approvals with current
approve-planning-input authority atomically close the round/instance and append
one immutable service:workflow_review_join event/replay, with full grant/pins and
actual receipt/result/assignment identities. Cold discovery reuses the existing
service; ordinary holds do not starve later work, corruption remains visible.
Historical joins grant no fresh approved use; current source/authority holds are
reported separately. No extra author signature or deferred direct-submit path
is introduced. Human public write now mounts the existing bearer writer; selected request GET
returns real pending/signed status with only recipient-safe findings/receipt fields.
Matching served models/OpenAPI/CLI/shared TS ship; stored scope/brief bytes remain.
Reviewer staging/native denial are described above; direct-submit stays deferred.
No shared transport/auth/session changes or new owner-read audience follow. Root-owned
two-template public smoke465 and later owner/revision/recovery/UI acceptance remain
dependencies. Retain OPEN/DRAFT/unaccepted/unmerged. Exact grammar:
[Features And Invariants](../../agent-guides/features-and-invariants.md).

**G submission storage (historical THR139 seq395).**
The F/E→G workflow migration command and primitive are retired under THR-336
cleanup B. Existing storage keeps its installed layout and requires a compatible
reader. Fresh creation uses the current final schema; it never upgrades a retained
file. Independent complete references and generic byte/hash/FK integrity remain.

Compatible cold reopen preserves the complete durable schema, every table's
data and row identities, and the file set, modes and non-database bytes.
Ordinary authority recovery can commit and release an ephemeral lease, changing
SQLite physical pages; closed owners leave no lease or database sidecar residue.
Validator-only and unsupported-reader refusal checks separately retain exact
entire file-byte and mode preservation on a closed database.

No existing-org workflow upgrade command remains in this release. Retained
submission/result identity and independent compatible-reader checks remain.
U3a(b) internal submission/review/link producers are staged in the stacked draft.
Internal genuine receipts/collection/service joins are the dependency-incomplete
U3b checkpoint above. Public parity, later U3-U6 controls and independent operator
acceptance, including real Founder UI actions, remain pending. This implementation work does not authorize live migration,
enablement, deployment or a Phase1-completion claim.

- **Workflow schema U1A foundation (THR-139).** U1A installs the
  unchanged inert version-1 foundation F plus the canonical coding extension
  from `OrgState.load`, after
  generic `Database` preflight/migrations and before teams, settings,
  membership validation, or orchestrator construction. Deliberate POST /orgs
  creation proves a fresh skeleton, then initializes complete H (F plus the
  reviewed E/G definitions/additions and exact THR139seq445 handoff table) in one
  transaction before attachment; subsequent normal load adds coding.
  Existing startup/reopen/enable never installs E. The draft migration command
  is retired; retain a compatible reader for existing storage. Generic
  `Database(...)` construction never installs it: machine-global
  `runtime-audit.db` and every adapter/executor audit caller remain untouched.
  One Database-owned synchronized `BEGIN IMMEDIATE` installs all workflow
  objects, version 1, the singleton `installed_legacy_only` generation 1 owned
  by `workflow_cutover_reconciler`, and its install event; interruption rolls
  back that installation unit; uncertain COMMIT retains unknown outcome.
  Coding storage is added in that same unit, without a document-layout upgrade. Every reopen validates the full canonical
  table/column/default/PK/CHECK/UNIQUE/FK/index/trigger layout and the complete validated
  marker/event history (initial-only references need no org context; progressed
  histories require the actual org slug), refusing missing, extra, malformed, conflicting, newer, or
  wrong-owner state without repair. The legacy authority hook's release
  reference uses a private temporary generic database, applies this same
  literal F/E/G/H/I/J reference plus its independently constructed coding
  companion after full layout/history/data validation, caches independently by
  document layout and coding extension, and hashes every non-null sqlite_master SQL object; it never filters
  workflow objects or installs them into a persistent generic/runtime-audit
  store. `WorkflowCutoverStore` now owns the existing seven-state one-way chain
  from installed_legacy_only through enable_requested, compatibility_verified,
  enabled, disable_requested, draining and drained. Founder-only requests use
  strict action/key/generation input; request/fence commits precede separate
  bounded reconciliation. Every authoritative reread validates the full layout
  and org-bound deterministic event chain; cold load advances only authentic
  committed requests only on ready E/G/H before teams/settings mutation. F keeps
  authentic history and actionable script guidance without recovery advancement.
  GET/preflight never advance.
  Whole SQLite FKs and contradictory pre-enable work block verification;
  incomplete/nonterminal F5 closures block drain with actual ownership and
  deferred U2D/U4/U5 actions, never cancellation or task/outbox mutation.
  Downgrade is eligible only for pristine F initial history and zero workflow data.
  Every E requires a compatible reader, including empty marker-only E; the marker
  is structural metadata, while draft intents/events are work and their complete
  retained history/result closure is validated. Drain never settles draft work.
  Integrity hashes are cooperative coherence, not hostile same-UID proof.
  S2 now connects initial activation, draft dispatch and callback ownership as
  described below; operator UI and full Phase1 acceptance remain deferred. U1B adds only
  inert, immutable `product-design` template authoring/versioning in
  the historical template publisher (removed by cleanup B): active managers published only in
  their uniquely registered team's org namespace through verified task/session
  provenance, while Founder uses the existing bearer. One synchronized
  `BEGIN IMMEDIATE` revalidates authority and appends canonical JSON bytes,
  SHA-256 digest, gap-free version, CAS pointer and replay receipt in the
  existing U1A tables. Publication never activates, creates tasks/instances,
  dispatches, emits outbox/notification effects or changes cutover/authority
  state. U2A/U2B and the cutover prerequisite are shipped. S2 source adds the
  Founder-only exact-version initial admission and bounded document lifecycle;
  independent review/QA/CI and U3-U6/operator acceptance remain separate.

- **Initial workflow activation and draft ownership (THR139 S2).**
  `WorkflowActivationStore` is attached by `OrgState` and consumed by Founder
  POST/get/list `/workflows/activations`. Initial admission atomically allocates
  the actual task through the unchanged MAX allocator and freezes its root,
  exact template/version, request, authorization, binding/context and intent/event.
  Historical actor/org/key/request replay authenticates retained closure before
  mutable new-admission gates, returns the original receipt200 without queue
  effects, and projects current eligibility separately. New admission returns201
  only after commit; disabled/fenced admission creates no successful empty receipt.
  Profile discovery precedes async serialization, sorted selected profile leases,
  org publication ownership and the synchronized SQLite writer. No host/queue
  effect occurs under durable ownership. Draft/F5/malformed closures are routed
  before legacy startup/run_step/completion/cancellation effects. Startup and
  periodic sweeps rediscover the same authenticated queued intent after lost
  notifications or author-capacity refusal. Periodic discovery checks current
  authority/capacity and deduplicates enqueue only after all leases release;
  claim and prelaunch still arbitrate, without an immediate retry loop. A real session
  is not launch evidence: possible launch is durably reserved, running needs a
  genuine bound handle, and completion needs the exact accepted INTEGER result
  plus finalized host quiescence. Missing acknowledgment/callback/quiescence stays
  workflow-owned uncertain; PID/TTL absence cannot settle it. Cancellation fences
  before containment. The author, including a manager, has only bounded document
  responsibility; no generic manager decision/delegation/fanout is consumed.
  The retired activation CLI used the existing Founder client; parser2,
  domain/transport1, valid receipt including pending0. This adds no DDL or
  migration or reassignment/reactivation API. S2 alone grants no U3 submission/approval;
  staged U3a(b) ownership is documented separately below.
  Source is not deployment or Phase1/operator acceptance.

## Creation-time ownership compatibility

THR320 seq432/433 and seq436/437 add the org-owned companion task mark and
scalar binding view described in [task orchestration](task-orchestration.md#creation-time-task-ownership-thr320-seq432433-seq436437).
They initialize once from complete validated authoritative bindings before
producer attachment; a missing record never means ordinary. Each author,
reviewer, revision, coding stage/successor and source/carrier writer persists its
actual mark in its existing graph transaction. Full semantic/authority/native
validation remains at actual workflow boundaries. Historical task snapshots,
old layouts/pins/journals, installed owner indexes and complete independent
schema comparisons remain intact. Marked storage requires compatible readers;
this source change authorizes no live migration, enablement or workflow start.

## Workflow authority publication (U2A)

`WorkflowAuthorityCoordinator` owns the org-scoped producer half of the
workflow authority contract. Every supported roster, team, repository,
executor/model, reviewer-set, or active-policy writer must durably fence the
org before its authority mutation and publish a coherent digest-addressed
generation afterward. A post-commit publication failure preserves the legacy
writer response but leaves the pointer fenced and machine-readable for cold
recovery; it must never restore a stale ready pointer.

The fence creates the publishing writer's invocation-owned `prepared` journal.
Another coordinator may supersede only that pre-file state; after file-phase
reservation, recovery owns completion. Snapshot reservation, canonical-file
replacement, and the pointer CAS all require the original journal and
`publisher_invocation`, so a stale coordinator cannot adopt a newer fence or
return old authority bytes to ready. Cold recovery re-captures against that
same pre-file journal without replacing it; an incoherent re-capture is
read-only and remains fenced, while concurrent supersession is refused by the
same binding checks. Selector initialization during whole-runtime state loading
(covering daemon startup and runtime register/switch before state publication),
before dynamic org attachment, founder creation
of a new-team manager, pending bootstrap-manager approval, and the legacy
policy GET/release compatibility handlers uses the same coordinated canonical
change. Repeated startup/dynamic checks and existing-team worker creation do
not advance the generation or selector history beyond their own authority
write. Every task/thread/dream/wake/schedule
launch resolver is read-only and refuses an uninitialized selector; it never
initializes authority while launching. An authenticated existing selector
remains a read and does not fence or advance the generation.

Multi-stage async writers take the process-local coordinator gate before
`teams_lock` and retain that gate through their terminal success or
compensation. Request cancellation or SSE disconnect drains started mutating
workers before releasing the gate; admitted request writes also finish their
terminal reconciliation before propagating cancellation, including repeated
cancellation. Startup migration retains the same process gate for its batch.
The shipped durable publication lease is acquired only for each synchronous
canonical mutation and released before filesystem scanning, awaited workspace
bootstrap, cloning, network access, host launch, callbacks, snapshot capture,
or other canonical-input scanning. SQLite stage transactions remain short.
Do not change the existing `org.db_lock -> binding_lease -> synchronized DB
callback` order. Direct same-UID file/DB mutation is outside this cooperative
guarantee.

U2A provides `verify_admission_ready()` for later workflow units but wires no
admission, activation, or dispatch consumer. U2B now ships the cooperative
same-host `ProfileCoordinator`: every supported machine-global profile/adapter
writer acquires the stable owner-only per-profile `flock` before any affected
org publication gate, pre-fences exactly the orgs with active or outstanding
consumers, commits through the existing durable-first writer, and republishes
only a complete coherent closure. The complete acyclic lock order is profile
lease -> org publication lease -> existing writer lock(s) -> the shared
`executor_profiles.yaml` store lock as an innermost leaf. Every save/remove
holds that stable mode-0600 `flock` only around its read/merge/`os.replace`
critical section; the store-lock holder never acquires another lease, writer
lock, or SQLite transaction. Publication paths never acquire a profile or
store lease, and no profile/publication lease or SQLite transaction spans
filesystem scanning, network, host launch, or callbacks. Active Founder creation,
Founder approval, manager revision-CAS executor update, dedicated executor
update, and explicit termination maintain distinct per-agent dependency rows
inside the canonical fence. Pending enrollment/rejection has no active profile
membership. Whole-definition repo/model writers also preserve this relation.
Lifecycle profile leases cover only synchronous canonical mutation and its
compensation, and release before publication capture or awaited bootstrap.
Missing dependency rows are never proof of an empty canonical requirement set.
A profile contender refuses an unfinished ordinary canonical batch before its
global operation claim; startup authority recovery owns interrupted batches. Removal leaves
an outstanding consumer unbound and the org fenced. Explicit valid same-profile
register/reconnect (ordinary or direct-connect claimed projection) and a consumer's
explicit move to another executor may adopt only a complete same-profile remove
in `forward_recovery_required`. The original operation ID, kind, captured members,
target generation, coordinator invocation and prepared publication bindings stay
unchanged; no fresh operation or terminal marker admits the writer. Incomplete or
inconsistent mirrors/bindings, other states/kinds, unrelated consumers and original
invocations spanning other profiles remain refused. Invalid rebinds retain the
prior durable operation/fence through existing validation. A terminal projection
loser acquires no durable operation/publication ownership. Partial consumer moves
commit under the retained binding while the entire captured closure stays fenced;
only coherence allows `_finalize` to publish the changed canonical roster and
terminalize the old remove. Reconnect that restores coherence finalizes immediately.
Incoherent publication logs org/profile/operation and dependency identity, state and
generation diagnostics without adapter payloads. Independent native startup holds
are not cleared or bypassed by adoption. Cold startup recovers only complete eligible
interrupted profile
operations through their existing synchronous owner; a post-commit republish
failure preserves the writer's established response while
leaving a machine-readable fenced recovery state. Direct same-UID file/DB edits
remain outside the cooperative guarantee. Dynamic org attachment scans its
canonical profile requirements and authority inputs before taking the corresponding
profile leases. Discovery is bracketed by the existing durable authority revision
and revalidated under the profile-then-org mutation lease; changed captures
retry boundedly or refuse. Synchronization consumes that captured roster without
rescanning, publishes only a validated canonical snapshot and current profile
digest, and joins the shared org map
before releasing them; a non-terminal operation is therefore retried boundedly
or refused and cannot be escaped. Closure coherence compares every org mirror's
profile digest with the current global profile digest before readiness reopens.
Direct-connect route/sweep retries take the same stable profile lease, re-read
the durable projection terminal state before creating a U1A operation/fence,
and only the winner records that existing durable claim and mutates/publishes.
A genuinely empty org with a classified v2 empty reviewer setting publishes a
coherent ordinary authority snapshot with `agents=[]` and `reviewer_agents=[]`.
Canonical teams may be empty or include the constructor's existing Founder-managed
Default team. Attachment and reopen use normal publication and closure
checks. There is no reviewer-error-based empty-skeleton exemption or requirement
to retain generation zero/fenced. Attachment still proves absence of active and
pending definitions and canonical/in-memory teams outside leases/transactions,
brackets discovery with the durable revision, and revalidates under
profile-then-org ownership. Outstanding active/unbound dependencies, unfinished
profile operations, canonical/native writers or UNKNOWN ownership, moved
revisions and unsafe initial publication still refuse. Any missing snapshot or
canonical error refuses; empty files never discharge surviving ownership.

Startup first classifies the complete retained inventory. Membership is the union
of active canonical consumers, active/unbound dependency rows and every captured
member of every profile in the same unfinished coordinator invocation. Strict
operation readers reject scalar, duplicate, unknown or missing members and
inconsistent mirrors/identities/states. Failed reads or unknown membership hold
the broader scope whose independence cannot be proved. An ordinary prepared
journal remains org-local and retains its original invocation; absent PID/lease
or a terminal task never settles it. Original native UNKNOWN/active ownership
generally also prevents startup adoption or republication on a later boot. The
[bounded profile-remove exception](../agent-executors-and-permissions.md) accepts
only an `unknown` record from `profile:remove_runtime_executor_profile` or
`profile:remove_adapter_entry`, with empty agents/teams and absent from the mounted
native owner's live writers. It requires the same local forward remove invocation's
prepared profile-coordinator journal and valid original binding; the coordinator
additionally validates the complete original same-profile group, every captured
mirror in `forward_recovery_required`, and every original publication binding.
Startup defers that component's synchronization to explicit rebind, retaining its
fence until the existing finalizer can publish the coherent closure. Native history
stays UNKNOWN. On a later boot after finalization, both startup callers also accept
no active journal plus exactly one installed (`cache_installed`) journal in the
namespace whose invocation equals exactly
`profile-coordinator:<coordinator_invocation>` for the single `published` remove.
Later ordinary installed journals preserve this evidence; missing or duplicate
matching journals fail closed.
There must be exactly one remove operation in the org: the native record has no
operation ID. Its creation timestamp must be strictly bracketed by the specific
writer's timezone-aware ACTIVE and UNKNOWN audit timestamps, in audit ID order.
Those two validated records must be the entire history of both remove publishers.
Another attempt, including settled or operation-less native history, duplicate or
missing records, tied/invalid timestamps or a non-bracketing interval fails closed.
No prepared fence remains, so this finalized case needs neither rebind adoption
nor deferred synchronization. Other unsettled or unavailable native ownership,
active ordinary or mismatched journals, mixed-profile invocations and partially forward
groups retain their startup holds.

Complete pointer, journal, dependency/store/registry, operation, lease and native
history/epoch images bracket discovery and are revalidated before mutation.
Discovery and effective-profile scans precede durable leases/SQL. Only eligible
components synchronize; rejected captures cannot supply a new baseline. Held
attachments retain their original handles and first diagnostics, leave runnable
lookup/producer snapshots, and close existing runner admission. Profile readers
still capture runnable plus held inventory, and conflicting writers refuse.
Direct readiness and final SQL validation reject held membership with
`authority_pointer_not_ready` before map/DB access, including an earlier genuine
ready capture, without clearing its cache or rewriting its journal. The hold is
latched for this attachment; no automatic unhold or new journal-recovery action
is supplied. Independent orgs complete ordinary synchronous startup before serving.
The unpublished whole-runtime owner synchronizes these dependencies before bound
selector initialization, then renews classification before returning. Dynamic
attachment likewise prepares dependencies before selectors and renews its full
capture at final insertion; neither preparation grants admission or consumes an
existing ordinary prepared journal.
HTTP health, attachment/broken status and workflow authority readiness remain
separate observations.

Adapter approval carries its initially selected intended profile (including no
target) through to the durable registry writer. Under the existing adapter
writer lock, that selection must still match before approval, an idempotent
return, or profile binding. A concurrent supported submission changing the
target refuses with the existing 409 `profile_consumer_changed` conflict before
adapter/profile mutation; ownership releases before a fresh request selects
again. A known target under live contention still returns 409
`profile_coordinator_busy`; ordinary no-target approval succeeds without a
profile. No new profile lease is acquired beneath the adapter writer lock.

U2B still wires no workflow
admission, activation, or dispatch consumer; those remain later units.

### Finite document-review templates and initial drafts (THR-139 seq410)

New `schema_version: 2` / `kind: document-review` definitions compile finite data:
one agent author, 1–3 independent reviewer slots, at most one existing Founder
human, immutable-document-revision output/description, all/current reviewer
membership, approved with optional changes_requested, and either null return or
return-to-author/new/all-prior-receipts. Submission timing is on-completion or
while-active-or-completed capability; it never requires an active author to submit.
Abstract role names are not principals or grants. Actual bindings still require
current same-org active canonical membership, independence and authority/profile
leases. No label, count or outcome supplies code or engineering authority.

The exact @2 compiler/validator/operator-input triple accompanies every immutable
draft/version. Activation request/receipt, authorization, binding and initial-draft
context use @2 families; the context retains both raw definition and compiled
contract. Author allocation and input visibility consume that pinned contract.
Legacy @1 raw bytes, pins, replay digests, task briefs and wire serialization stay
unchanged. Read by immutable definition/pins, never identity.version or current
pointer; full DATA/PIN validation checks all drafts and versions. A pre-generic
reader refuses an org with any @2 data. Such an org needs a compatible reader;
there is no old-reader downgrade promise or automatic history conversion.

F/E DDL and full layout/reference validation remain; existing-org workflow
migration writers are retired; generic Database/runtime-audit remain workflow-free. Existing
queue, host, callback and recovery owners still produce truthful initial drafts.
Completion is draft-only: submission, review requests/receipts/joins, revision and
mounted UI remain later units. Source implementation is not review/QA/CI acceptance,
operator observation, deployment or Phase1 completion.

**H handoff storage — historical U3a(a), THR139 seq445/465.**
The G→H workflow migration command and primitive are retired under THR-336
cleanup B. Existing F/E/G/H storage is never upgraded on startup/reopen/enable.
Fresh creation uses the current final schema. Compatible H readers, independent
references, retained IDs/history, NULL legacy result identity and genuine INTEGER
result links keep their meaning; generic Database/runtime-audit remain workflow-free.

Complete H validation authenticates historical profile readiness from the saved
full dependency/store/registry mirror. Every closed variant preserves raw
nonempty source profile names; namespace and consumer identities are nonblank
UTF8 strings of 1..256 bytes without NUL, generations are exact integers in
0..9223372036854775807, and digests are full lowercase SHA256 strings. Native
row grouping/order and unrelated or removed rows remain intact. The historical
org's active requirements must have matching active store and registry
generations, and their full names, digests and ordered consumer membership must
reconstruct the pinned canonical profile projection. Empty mirror with required
profiles, missing/mismatched required rows or unbound requirements refuse
`workflow_author_handoff_storage_corrupt` before graph creation; an empty
required projection remains valid. Readiness, the offline script and producers
share this reader. Admitted GET exposes only category500; invisible scope404 and
selected-grant403 retain earlier precedence. Today's mutable mirror is never
historical evidence; a genuine later authority change remains a current hold.

New H structured witnesses compare canonical JSON bytes against authentic
retained or derived projections, including the row, immutable source intent,
activation/template and byte pins, context, snapshot, saved pointer and profile
closure. Boolean true/false cannot substitute for integer 1/0 in any such
witness. Exact integers and legitimate embedded snapshot booleans retain their
types; historical event numeric semantics remain unchanged. A mismatch refuses
`workflow_author_handoff_storage_corrupt` before graph effects, with the same
selected scope/grant precedence.

New F5 review-dispatch events also preserve types across every before/after
projection, immutable transition, adjacent event and final retained row. Each
intermediate projection anchors immutable fields to native rows and validates
mutable field types; the initial projection derives the producer's queued
values. Complete callback records and reused results retain native task_results
types, acceptance is exact integer 1, and host quiescence is genuine Boolean
true. Boolean/integer substitutions refuse before owned effects, using
`workflow_review_storage_corrupt` internally and the existing admitted H
category500 mapping. Authentic flags and historical S2 numeric semantics remain.

U3a(b) adds matched immutable `@3` template/activation/context readers,
`submissions.validate_handoff_graph` and the internal handoff/review producers.
Historical `@1`/`@2` families and pins retain their interpretation. An original
CURRENT author with stage+submit authority reserves immutable bytes only. SAME
operation fulfillment requires its genuine INTEGER/full callback and committed
successful/quiescent terminal proof, plus current authority and independence.
The atomic graph retains NULL legacy result, appends the authentic result link,
and creates one unsigned request per configured slot. Actual agent tasks alone
populate the ordered 0..3 reviewer-task IDs; roles, kinds, outcomes and timing
come from immutable template data. Inputs remain filtered to each recipient.

The review owner reuses the existing scheduler/native host lifecycle and
Pause/Resume final admission, publication, prompt reader and cancellation fences.
Completed-source discovery precedes workers and periodic enqueue hints; possible
launch without affirmative proof remains uncertain. No callback is a signature.
U3a(c) mounts the closed handoff POST/GET and unsigned selected-request GET,
with CLI/TypeScript/OpenAPI/native parity and existing F5 callback, replay,
cancellation and portability owner selection. This complete U3a composition remains
unaccepted pending renewed independent same-head assessment and current static gates.

Current Founder-owner handoff GET may read a superseded source, including a
configuration with zero human reviewers, only with current instance ownership,
the SAME active authorization pointer and collect-review grant, full immutable
closure and coherent current authority. Source/request-agent selection remains
strict; staging, consumption and review dispatch retain current-source fences.
After valid admission, corruption refuses500; failed/cancelled sources retain
their actual reconciliation flags. Otherwise projection precedence is disabled
(held/new_runs_disabled), superseded (held/source_not_current), changed coherent
authority (held/authority_not_current), then uncertain/missing proof and eligible
graph/callback states. Core stays identical; every held graph is hidden and GET
creates no domain, queue or launch effects. Callback-before-clear original-current
GET remains allowed; cleared sessions refuse through existing session admission.

Direct-submit remains deferred; reviewer staging/native denial are described above. Genuine
receipts/joins, revisions/reassignment/recovery, mounted operator UI and operator
acceptance remain later units. Full independent review, honest same-head QA,
unconditional exact-head Source Boundary Lint and Web Lint (Node 24), and
manager guarded merge remain required under THR291 seq69. Actual CLI callback
sources and isolation fences remain retained; execution is not a merge check.
Manager-owned bounded two-template public smoke must precede Founder invitation.
No live migration/enable/assignment/deploy/restart follows.

- **Owner review return and selected readers (THR139 seq506).** I and separately admitted selected readers remain required. POST independently retains atomic replay/CAS/current checks. Native policy is unchanged; behavioral acceptance remains separate. See the four maintained guides and product-design-u0 specification.

## Unattached sequential storage reference (THR336 U2a)

TASK-14536 adds separate sequential tables and a standalone reader; it changes
no F/E/G/H/I/J DDL, historical bytes, compiler contracts, r1/r2 semantics or
startup/migration behavior. Whole-schema references compare the document layout,
Coding, owner indexes, ownership companion and new storage independently.
New-table start-key uniqueness and run-first deferred bootstrap do not alter
any document table. Schema observation consumes A; independent reference acquisition/comparison
consumes B; new-history and run-scoped ownership acquisition consume C. Zero-row
guards and retained legacy composition use L's SQL meter, with rows/bytes/steps
folding into C. All four accumulate without reset under the original five-second
deadline, as detailed in the reusable storage guide.
TASK-14576 composes all original complete document/Coding data readers in an
explicit connection-bound scope, after the new history validates. Every recursive
schema check compares a complete independent combined reference; original native
connection/budget guards remain. After #1744, plain installed schema readers
select the same complete sequential reader before entering that scope. Structural
helpers recognize only the exact canonical installed family independently of the
scope; retained row readers still require its authenticated sequential rows.
See the [post-install legacy-reader contract](../../specs/2026-11-14-automatic-workflow-setup.md#post-install-legacy-readers-1744).
No installation is authorized by source delivery.
See [the reusable storage boundary](reusable-workflows.md#u2a-storage-and-standalone-reader-boundary)
and [UNVERIFIED operator draft](reusable-workflows.md#retained-storage-and-preservation-after-cleanup-b).


## Sequential U6b2b document cancellation composition (TASK-15349)

Direct document-only cancellation keeps its original route and writer behavior.
The existing draft/review cancellation body is extracted as
`_cancel_uncommitted`. Mixed Founder cancellation reuses the already-selected
original intent and original document events in one outer transaction. Its native
overlay is supplied once by the Coding or mixed writer; standalone defaults
retain their original native write, event bytes/order and refusals. Full existing
document/history validation still precedes COMMIT. Terminal document histories
remain unchanged; live historical document roots without an original dispatch
cancellation owner refuse. No new document lifecycle/event/schema is defined.
Captured document invocations cannot gain positive aggregate settlement because
there is no existing positive family cancellation-outer qualifier; manager
Option B explicitly keeps them UNSETTLED. See the
[U6 composition contract](../../specs/2026-11-11-sequential-coding-u6.md#u6b2b-mounted-composition-task-15349).

The original document terminal writer (also inherited by review) preserves a
native row already stamped cancelled by the mixed stop. It emits its unchanged
original terminal event without replacing the frozen cancellation timestamps.
Standalone document cancellation/terminal bytes and ordering remain unchanged;
this prevents a late native drain from invalidating Coding's original overlay.


For a mixed sequential business stop, original document intent selection uses an
authenticated same-transaction legacy composition. The original terminal writer
re-enters that composition for a stamped cancelled task and validates the complete
changed target before COMMIT. It retains original events and an already committed native
cancellation overlay. Standalone intent/schema validation remains unchanged; captured
document owners remain UNSETTLED under Option B. See the U6 authenticated legacy
cancellation scope contract.

## Sequential default holds and recovery duties (U1)

For generic @2 visits, authenticated original host/outer closure is followed by a
default Hold for blocked/failed native callbacks after clean exit, missing callback,
invalid/oversized output or unhandled outcome. Host timeout/failure takes precedence.
Original result/findings/status and spent budgets survive. No callback means NULL
result IDs, no fabricated callback or output. Held and one addressed inbox event
share the existing transaction; replay creates neither again. A saved generic
fallback validates its original closed proof rather than requiring later label
classification to remain unchanged.

Only the finite original-owner P0/P1 positive no-launch path may replace host/outer
proof with its distinct intent/closed receipt. P2 without complete original scratch
proof and U0–U5 remain unsettled, with zero Held/inbox. Intent/unsettled receipts and
native owners fence fresh delivery; no observer cleans or re-executes them. See
[lifecycle boundaries](runtime-lifecycle.md#sequential-original-owner-failure-boundaries-u1-hardening).
Authority admission and native status are separate from business disposition.

Recovery after a closed execution with no accepted callback is read-only
reconciliation. The trusted bound instruction suspends authored mutation duties.
It follows immutable control lineage through retry/rebrief/reassignment and later
holds, carries the bounded initiator supplement into the actual node prompt, and
permits only existing-evidence/state observation and truthful reporting. A plain
retry cannot drop that restriction. Missing/uncertain effect evidence requires a
hold; it never authorizes repeating an effect. No automatic recovery is launched.
These are supported instruction duties, not new OS or tool isolation.

The trusted recovery lineage section beside that restriction lists each
predecessor visit, causal Held event and closure/cause kind, and applied control
ID/event/action, newest first. These identities come from the same authenticated
immutable rows and bounded read, including for a plain retry with no supplement.
Separate `held` events supply their cause/closure; reducer-held `transition`
events supply the authenticated decision reason with a null absent closure kind.
Authored reasons and supplements remain task data. Rendering changes neither
persisted task briefs/control digests nor historical event bytes. A live invocation
keeps its instruction frozen before preparation; restart does not adopt or
re-render an unsettled sequential native owner.

U2 mounts the same bounded closed-visit sweep before startup workers and on the
existing periodic reaper. It discovers terminal selected visits and receipt-backed
unbound Q visits, then reuses U1 settlement and cancellation owners. Each causal
Held event commits exactly one recorded-initiator inbox item; periodic publication
retries pending delivery through existing readiness and coalescing gates. A
separate log-only five-minute stall observer still runs when settlement/authority
or publication fails. Partial scans are explicit; missing live proof cannot
establish death. Unknown native custody remains unheld and unchanged. See
[U2 lifecycle](runtime-lifecycle.md#sequential-closed-visit-rediscovery-u2-hardening).
