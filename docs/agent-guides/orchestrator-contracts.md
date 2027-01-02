# Orchestrator Contracts

Start@2 B2+B3 uses genuine atomic first/later completion admission, original source
settlement, initiator-owned hold recovery and source-never-auto-completes semantics;
[the current contract](contracts/reusable-workflows.md#r2-unit-b-start2-admission-and-continuation) owns details.
Discovery/composition remain read-only; no UI or thread/wake/dream authority is added.

## Legacy document transports removed — THR-336 cleanup B

Legacy template, activation, selected-review-request, handoff and revision
HTTP routes, CLI verbs and browser mirrors are removed, including replay and
history transports. The earlier rollout sections are historical. Current
sequential workflows, ordinary callbacks and original native custody retain
their own contracts. Dormant SQL bytes remain unchanged; cleanup grants no live
migration, launch or settlement authority.


THR-308 seq403 removes the generic `audit_log` coding scan, its process-local
watermark and collector/publication plumbing, including its scan diagnostic.
Startup and runtime coding validation therefore no longer detect otherwise
unrecognised coding-shaped audit rows from rollback, partial migration, restore
or manual edits, nor refuse ordinary audit payloads for UTF8/decoding, depth,
size or integer-digit limits. This accepted loss does not alter direct audit-backed
authority/history readers or audit column/type metadata checks. The scan's
nonnegative shared-budget charges are removed; the limit constants and
release/imported/mappings/queued values stay unchanged. Supported histories may
move from exhaustion refusal to acceptance, never the reverse from these charges.
Tasks, task_results, workflow tables and structural/full FK checks retain
their validation. No marker, replacement scan or budget reconstruction is added.
`startup_timing` and `startup_workflow_validation` remain; after a Founder restart,
read `startup_partition outcome=serving` and require `launcher_to_serving < 10s`.
This source change alone provides no restart timing measurement.

## Built-in coding registration — ROOT13509 / THR320seq304

Definition availability is system registration, not human publication or admission.
Normal recovery alone appends four exact template rows with closed
`workflow-coding-builtin-registration@1` provenance, after actual safety/authority
recovery and outside early serving. Real native writer/publisher/DB/transaction
ownership, complete target validation and positive COMMIT apply.
ONE native census allowance 8192 rows/16MiB/2097152 visits spans all suffixes,
state/live loops and probes; release/source/target retain separate original
8192/16MiB/32768, with native cells capped 16384. Only registrar-owned pure refusals can defer optional registration. Registration
no longer checks a team-move hold. Native identity, complete history, scan bounds,
SQL failures and cleanup uncertainty retain their existing handling. Deferral requires explicit cursor close, original rollback and both
outer exits on the same usable connection/no notes. Post-reservation validation
marking occurs inside native_writer after cleanup; warning requires actual
settlement and exit.
SQL/full-history, entry/cleanup, COMMIT/publication uncertainty propagate;
unknown owners are retained, never adopted. No schema/reference/read initializer
or retry route exists. Independent saved release and queued/native closure accepts
authentic bootstrap activations/bindings for both system and retained human origin;
orphan rows refuse. Human imports keep their six original rows and receipts.
Fresh package capability gates new options/mapping/settings/start only; replay,
unchanged Disabled-retain and admitted stages/return/cancellation use saved pins.
Availability starts nothing and grants no authority. Full contract: [coding workflow contracts](contracts/coding-workflow.md),
“Current built-in coding definition”. Loaded identity and scratch remain unproved.


## Historical Explicit coding execution and admitted return — ROOT13015

Founder THR320 seq194/196/225 and manager TASK-13015 authorized the original
settings-pinned coding integration. Its fresh-start composition is superseded
by U9; this section now describes admitted-run replay/continuation only. Original
observations, failures, approvals and immutable encodings remain history.

Fresh old `workflow-coding-start@1`/`@2` starts now refuse with
`coding_fresh_start_retired`, including with healthy old Explicit settings.
Fresh Coding uses the reviewed sequential v2 definition/common engine, latest
Allowed NEW settings, compatible storage, mounted native runtime and current
authority/eligible roles. Fresh selection and engine prepare-admission both
check the latest Allowed generation; old Explicit settings cannot substitute.
Disabled remains the default; ordinary routing remains legacy. See
`docs/specs/2026-11-12-sequential-coding-u9.md` for the current cutover.

Authenticated admitted old @1/@2 replay/continuation retains its original pins
across later disable/default changes and still requires current selected-role/
repository authority, Pause and native proof. No admitted history is converted.

Source capability projects readiness `{enabled:true,reason:coding_engine_available}`;
this is neither per-org admission nor installed/loaded/operational acceptance.
The strict historical false/downstream-unavailable pair remains readable. Settings
copy in both locales distinguishes capability, admission and saving from a run.

The existing four distinct actual roles and their genuine task/SID/INTEGER results
progress through development, independent review, QA and final live manager.
The selected final manager alone performs the existing local guarded expected-head,
non-admin action and independent actual MERGED/commit/aware-time observation before
its own callback. No daemon PR I/O, job executor or callback substitution is added.
Fresh revisions and the bounded no-action manager successor use the same return.

After manager_completed records merged work AND every original stage has successful
host/quiescence and positive outer settlement, additive event@9/return@1 completes
the original source and structural carrier in that SAME transaction. Their final
summary/directory and note derive from the genuine manager result; source SID and
all original results remain, and the carrier gets no SID/result. The independent
reader derives every changed task field; rollback/full target validation uses the
original aggregate allowance. Literal old complete/held histories are not adopted
or rewritten. Returned metadata uses run@8, retaining old run@1–7 readers.

Only a committed authenticated return may notify the ordinary parent and publish
the existing terminal task history/thread tail. Runtime wiring rediscovers returned
sources omitted from nonterminal scans, using complete readers and the native
stored thread marker to avoid a second notification. A partial thread tail stays
with its original owner. Coding leaves/carriers never enter legacy allocation.
The existing root terminal-worktree tail remains separately attributable.
After return, ordinary callers own their later state and later allocations;
original complete captures and stable ancestry identity remain validated, while
all coding-owned current task rows still compare exactly. Returned graphs no
longer block drain; J and all retained new bytes still require a compatible reader.

A later ordinary ancestor cascade retains a genuinely returned coding graph as
immutable history, including through terminal ordinary dependency paths and
alongside fresh or already cancelled graphs. Full return replay, every original
successful/quiescent native and positive outer closure, terminal owned rows and
original capture ordering are required; a complete label alone never qualifies.
Only reachable live ordinary tasks receive their sole cancellation overlay;
only fresh coding graphs receive a fence. Returned source/carrier/stage/result/
event/PR/merge/owner bytes receive no write or control. Batches containing a
returned graph use closed cancellation command/event@2, or ordinary-cancellation@2
when no fresh graph exists; retained anchors select the original authenticated
return or cancellation event. Literal @1 retained anchors still require prior cancellation.
Independent readers reconstruct membership, every anchor and audit/causal order,
then compare full current SQL within the original transaction and ONE aggregate
budget before COMMIT. Missing return, held/unknown/unsettled/native-uncertain work,
hidden live descendants, drift or malformed membership/order refuse and roll back.
Point stops of coding-dependent ordinary ancestors still refuse before writes.

Native deferred recovery remains unavailable. Source/static delivery is not native
or remote workflow acceptance. No deployment, host maintenance/restart, migration,
import, role assignment, activation or historical settlement follows. Benze or the
designated host operator owns existing guided deployment/setup; the human Founder
owns original import/settings. First genuine scratch through four actual roles
and actual merge remains required before ordinary routing. Revision/control,
cross-team persistence, two-org/default/override/backup/rollback remain open until
demonstrated. Python units RETIRED; integration INCLUDING callback/lifespan/
SessionTracker SKIPPED24342; Swift UNEXECUTED/FOUNDER-EXEMPTED/NONBLOCKING32093.


<!-- K3a result-owned queued bootstrap: TASK12003 / ROOT10693 step87 -->
## Result-owned coding start and queued ownership (K3a)

The new closed manager decision is exactly `{action:workflow_start,workflow:COMMAND}`.
`COMMAND` is canonical `workflow-coding-start@1` with exactly
`format,operation_key,release,mapping,work,implementer_override`; release and mapping
are the existing exact pins. Work is exactly `brief,repository_id,object_format,base,paths`:
nonempty brief at most16384 UTF8 bytes, full lowercase SHA1/SHA256 base, and1..64
validated relative selectors. There is no developer head before genuine output.
the retired legacy Coding command validates
and prints only this decision for the initiating manager's own final callback.
It contacts no daemon and allocates nothing. No fresh HTTP allocation route exists.

The actual callback and result-action entries select this family before v2
spend/claim or ordinary decision effects. Fresh callback admission refuses before
persisting an unsupported start result, including on legacy I. Its production owner refuses
`coding_downstream_unavailable` before claim consumption or allocation. Readiness
is always false in K3a; there is no caller/config readiness Boolean. Behind that
boundary, the real single admission transaction validates the manager's own full
INTEGER callback, actual ordinary-purpose TaskInvocation/SID and complete RetryClaim,
current policy/Pause/ancestry, imported release, pinned role generation,
implementer-only override, four current independent eligible principals, existing
repository scopes, capacity and lower source limits. Existing v2 uncommitted
spend/claim/ack methods keep their native evidence and CAS semantics inside that
same graph transaction. A still-active historical v1 continuation envelope
refuses as unavailable; its self-committing spender is never bypassed or composed
inside bootstrap. No self-committing delegate or task helper is composed.

Bootstrap inserts pinned authorization/binding/context/activation/instance, a
structural nonexecutable carrier parented to the authentic source, one pending
development leaf parented to the carrier, a queued attempt and `run_started`.
Instance root is the carrier; Pause root remains the actual top source ancestor.
CAS starts at1/current_revision0/target_revision1. Source waits delegated;
its original parent/counters/SID remain. Immediate cyclic FKs use uncommitted null
run pointers only until the real attempt/event are inserted and both pointers set.
Full typed native/J/history/FK/schema closure precedes COMMIT. Failure rolls back
all rows, pointers and claim writes; the prior genuine callback remains intact.
Exact same-result/key/body replay returns original IDs without allocation/debit/
append; changed source/result/command conflicts. No carrier result/session,
assignment, submission, approval or receipt is manufactured.

Agent-read authorization/binding/context and initial scope have explicit new @2
encodings; old custody @1 bytes retain their own readers. Context pins original
source/result/claim, authority/profile capture and all complete native checkpoint
observations across waits. Pre-bootstrap native updated_at/last_heartbeat values
are retained independently; every other25 task fields must agree. Saved queued
rows compare all27 current native task fields exactly. K3a supplies no post-start
heartbeat/PID/result/terminal bridge, so unsupported mutation/drift refuses.
The existing native task row primitive is used only after complete prospective
native admission checks; PR-3a removes the move hold from ordinary task insertion.

The saved reader independently checks these original native start predicates:
The captured invocation has no uncertainty, including producer-settled uncertainty,
and its brief fingerprint equals SHA256 of the exact frozen source brief UTF8.
The frozen source has neither a completed_at nor a zombie_flagged_at marker.
Native journal shape and internally consistent pin digests alone do not prove
original validity. Running/count/identity checks use original frozen evidence;
later native journal phase or current authority is not substituted for that
admission. This correction adds no native lifecycle writer or execution proof.

Complete mixed historical and queued readers share the enclosing row/raw-byte/
step budget, including schema(data=False), cold/reopen, templates, activation and
context pins, recovery and cutover drain. No schema DDL/reference changes, startup
upgrade, old-byte rewrite, custody Q/U/P issuance, R2 or daemon Git/object probe.
Future event families and partial/orphan/foreign/dual-owner graphs refuse. Valid
`coding_source_waiting`, `coding_carrier`, `coding_attempt` ownership cannot launch
through queue, draft/F5, ordinary chain/fanout/recovery or parent wake. Pause
rediscovery preserves this wait. Native cancellation of a selected queued graph
is refused before mutation, including ancestor cascade and after the DB-lock wait;
control/terminal writers remain later root-owned work. The initial selected move
projection is historical; PR-3b removes the unused move-only closure reader.
Current coding ownership and strict saved history remain unchanged.

GET the retired legacy Coding HTTP transport
and the retired legacy Coding command
reuse current executable-manager loopback/session admission. Only the original
source-manager principal may select metadata, before private run decoding;
current mapping/effective-role authority is checked again. Closed
`workflow-coding-run@1` exposes exactly
`format,instance_id,release,mapping,effective_roles,cas_version,current_revision,target_revision,state,current_attempt,history,closeout,readiness`.
Queued history has its sole `run_started` metadata; no private native proof,
source callback, peer findings, repository content or execution grant is exposed.
Bearer fallback and browser/remote reachability remain absent. Raw and normalized
native GET candidates are denied independently using the existing one-decode
algorithm before credential lookup/forwarding. Served schema and classification
carry the same selected family; unrelated decisions keep legacy wire behavior.

This is disabled SOURCE delivery only. Independent full review, same-final-head
scoped SOURCE QA, normal commits/nonforce publication, local static all, literal
hosted Source Boundary Lint + Web Lint(Node24), and manager guarded merge remain.
Python units RETIRED; integration INCLUDING callback SKIPPED24342. SQL/parser/
behavior/security/race/mutation/red-green/repetition/native-build/E2E/protected/
executable-QA/test-authoring proof UNEXECUTED/FOUNDER-WAIVED139429/430, never PASS.
Remaining K3 dispatch/native/control/supplements and K4–K6, genuine-agent revision/
fresh review/QA/CI/merge, two actual org defaults/override and backup-copy acceptance
remain on sole ROOT10693. No live migration/assignment/deploy/restart/enable/cutover.
<!-- /K3a result-owned queued bootstrap: TASK12003 / ROOT10693 step87 -->


<!-- Active coding contract: Founder THR139 seq640 / ROOT10693 step79 -->
## Active coding contract — agent-read subjects (seq640)

Founder THR139 seq640 supersedes the earlier seq559/562 coding content-serving
prerequisites and the historical K2b setup/mapping/source checkpoints below.
Those checkpoints and accepted artifacts/hashes remain historical evidence;
they do not require rebuilding their producers. Document contracts, native
permissions, F–J definitions/references and retained history remain in force.

Coding records repository identity, object format, immutable comparison base/head
and optional PR navigation. An eligible assigned agent reads code through its
existing authorized repository tools. Progression requires that agent's genuine
task/session/result, outcome and findings bound to the exact subject, with current
authority and independence. A descriptor/digest grants no access, inspection,
execution or merge authority. Unavailable access, a different subject or an
unassigned/inauthentic result refuses progression. Changed head requires fresh
independent review and QA; prior results and contributor/assignment/retry history
remain historical. Branch/PR navigation never identifies approval.

Reduced K2b on SAME draft PR1083 retains the fixed634-byte release import,
Founder predicate, original publication/admission/replay/current-authority and
complete template/history/cold/recovery/drain consumers. Import support now lives in
`_coding_import_support.CodingImportSupport`, extracted without a setup/adoption/
source prerequisite or expanded agent import authority. Draft setup issue/withdraw,
store adoption/mapping, source mint/refinement and their exclusive route/CLI/model/
contract/native entries are removed. Merged K1 stays dormant with its exact main bytes;
no daemon object read or content-resolution preflight is a coding prerequisite.
Rejected R2 private records, org fence and privacy projections are not implemented.
Keep bounded historical positive readers and malformed/orphan/foreign-data refusal;
reader retention neither restores a producer nor grants current access.

K2c separately supplies org role defaults, eligible repository scopes, per-work
implementer override, independence and pinned generation, not local-store custody.
K3 is the first atomic coding instance/carrier/development-task writer and ships
its own complete readers/recovery. K4 adds review/QA/revision with fresh exact-head
acceptance; K5 adds successful exact-head lint/static CI and guarded expected-head
merge/closeout; K6 adds operator entry/cutover. ROOT10693 retains genuine-agent
revision/re-review/QA/CI/merge, two-org defaults/override and backup-copy operational
acceptance. Coding remains disabled and runtime/security acceptance is missing.

No live migration, grant, provider allocation, deployment, restart, assignment,
cutover, cleanup or human trial follows. Python units are RETIRED; integration
INCLUDING callback is SKIPPED24342. SQL/parser/product/security/mutation/red-green/
repetition/native-build/E2E/executable proof is UNEXECUTED/FOUNDER-WAIVED139429/430,
never PASS. Independent FULL code review, same-final-head scoped SOURCE QA,
normal hooks/nonforce publication, lint/static checks and manager guarded merge
remain required. No new reader-only publication or replacement authority framework.
<!-- /Active coding contract: Founder THR139 seq640 / ROOT10693 step79 -->

<!-- K2c agent-read role defaults: TASK11987 / ROOT10693 step83 -->
## Agent-read role defaults and pinned selection (seq640)

K2c adds current executable-manager CLI POST/GET
the retired legacy Coding HTTP transport and
nonallocating POST the retired legacy Coding HTTP transport.
These reuse existing native task-session/Pause/publication admission, with
no bearer fallback, browser or remote connector reachability. CLI forms are
the retired legacy Coding command,
`mapping-show --org ORG --session-id CURRENT --json`, and
`role-select --org ORG --session-id CURRENT --from-file ABS --json`.
Keep the original file/key on transport loss; no automatic retry.
The route streams the bounded body outside authority/team locks. The service
alone acquires authority, then teams, then DB/binding ownership for GET, publish
and selection. Native checkpoints use DB-before-binding order; DB is released
before waiting for teams. This agrees with authority-first configuration writers
and agent-update bootstrap/compensation. After each awaited acquisition the
serving org/session/team is rechecked; native invocation, executable manager and
current policy are rechecked at the coherent DB boundary before private decoding,
current use and writes. No non-reentrant authority reacquisition is needed.

Canonical bounded64KiB `workflow-coding-mapping-command@2` has exactly
`format,operation_key,expected_generation,mapping`. Mapping has exactly
`release,roles,eligible_replacements,repository_references,authority`.
Release remains the imported fixed coding v1/digest; four roles are implementer,
code_reviewer, qa_engineer and agent_manager, each `{principal,team}` with
permanent active agent IDs, four distinct principals, at most16 eligible
replacements per role and no replacement collision with another default role.
Agent manager is an actual executable registered agent manager, never Founder.
Every default and eligible replacement must belong to that initiating manager's
own authorized team, including the actual selected implementer override. A worker
in another team of the same org refuses even with an identical repository origin;
shared membership/repository access grants no cross-team action. Original saved
role records validate this radius against their authentic issuer, native manager
team and captured snapshot; current use validates it again under current policy.
Previously admitted out-of-radius role records now fail closed as invalid history,
without rewriting bytes or using today's roster to invent historical authority.
Valid same-team history and separate historical custody formats remain readable.
Each of1..8 repository references is exactly
`{repository_id,repo_key,origin_digest,object_format:sha1|sha256}`. Existing org/key/
configured-origin identity and repository permission must agree for every role
and eligible replacement. No local-store adoption, Git/object/content/provenance
probe, dedicated setup/source capability, R2 record or inspection Boolean exists.

Append-only `workflow-coding-agent-read-role-record@1` uses the unchanged TEN J
mapping columns, with explicit org, full original command/digest, genuine issuer,
native complete admission snapshot, mapping and original timestamp. It has no
custody/adoption fields and never reinterprets historical mapping-record@1.
One existing admission transaction writes mapping, five-column admission and
original native `coding_source_admission` capture; complete cold closure precedes
COMMIT. Full command replay in the same org/principal/key namespace precedes
fresh generation CAS and returns original IDs with current disposition, without
recapture or grant restoration. Changed bytes conflict. New POST201/replay200,
GET200; malformed422, missing404, revoked403, stale/conflict/unavailable409,
corrupt-history500. Closed `workflow-coding-mapping-receipt@2` has exactly
`format,id,generation,mapping_digest,mapping,replayed,current`; current is
`{state:active|revoked,reason:null|Token}`. GET refuses currently revoked use.
After every await and in the writer, native current session/owner/ancestry,
Pause, full published policy and role/repository eligibility are rechecked.

Canonical `workflow-coding-role-selection-command@1` is exactly
`{format,mapping:{id,generation,digest},implementer_override:null|{principal,team},subject}`.
Only implementer may override, from that immutable generation's eligible set;
all four actual selected principals stay independent and current. Defaults and
all pinned history remain unchanged by selection. Later default updates affect
future default GETs; an older exact pin is selectable while current authority
remains eligible. Unknown pin404, mismatched generation/digest409. Subject is
existing `workflow-code-change@1`: exact repository reference/object format/full
base+head are required; branch/PR navigation carries no approval identity.
The closed response `workflow-coding-role-selection@1` contains exactly
`format,mapping,roles,subject,overridden,coding_enabled:false`. It allocates no
task/result/instance/carrier/run/stage/effect or entitlement, and proves neither
object existence nor actual inspection. Current complete storage still refuses
ALL coding runs/attempts/events; K3 must compose genuine per-work contributor
history before its first allocation, never trust caller-provided history.

Saved/native/current/public/CLI/template/schema(data=False)/cold/reopen/recovery/
drain consumers validate complete mixed old/new mapping prefixes and all TEN
original typed columns, own full admission/publication/native capture and original
command/generation identity. Unknown/malformed/orphan/foreign/gapped/conflicting
families refuse without repair. Shared bounded prefetch/native row/raw-byte/step
budgets remain; no per-family reset, schema-object filter, startup upgrade, old-byte
rewrite or empty reset. Old binaries may refuse this new saved record family even
though J DDL is identical: use compatible code, with no downgrade-readability claim.
Historical setup/mapping/source/import readers remain; new role records cannot
serve as historical custody/source grants. F–J definitions/references, document/
human receipts, native security/lifecycle mechanisms and dormant K1 are preserved.

This is SOURCE delivery only. Independent FULL review, same-final-head scoped
SOURCE QA, normal hooks/nonforce publication, local static all, literal hosted
Source Boundary Lint + Web Lint(Node24) and manager guarded merge remain required.
Python units RETIRED; integration INCLUDING callback SKIPPED24342. All behavioral/
SQL/parser/security/mutation/red-green/repetition/native-build/E2E/protected/
executable/test-authoring proof UNEXECUTED/FOUNDER-WAIVED139429/430. Coding remains
disabled. ROOT10693 owns K3–K6, genuine-agent rejection/revision/fresh review/QA/
CI/merge, two actual org defaults/override and backup-copy operational acceptance.
No live migration/grant/assignment/deployment/restart/cutover/trial renewal follows.
<!-- /K2c agent-read role defaults: TASK11987 / ROOT10693 step83 -->




<!-- K2b source producer checkpoint: TASK11918 -->
**Historical nonallocating coding source producer — ROOT10693, Founder139562/559/329/595/606.**
Agent-only loopback POST `/workflows/coding/sources?session_id=CURRENT` and
GET `/workflows/coding/sources/{authorization_id}?session_id=CURRENT` use the
existing current manager transport, without bearer fallback or browser/remote
reachability. CLI the retired legacy Coding command and `source-show AUTHORIZATION --org ORG --session-id
CURRENT --json` preserve one original file/key, with no automatic retry.
Canonical bounded64KiB `workflow-coding-source-command@1` is exactly
`{format,operation_key,parent_id,mapping:{id,generation,digest},action,work}`;
work exactly `{repository_id,store_owner,object_format,base,paths,commands}`.
Only import-release-coding, publish-coding-mapping and adopt-local-store source
actions mint here, within the current reusable U and all narrower parent edges.
Server derives genuine current task/principal/team/SID/manager_decision,
ordinary invocation/Pause/complete ancestry, callback absence and original
limits. Native owners and executor enforcement are composed unchanged.
The exact selected mapping/adopted store, source_rule/base_rule, executable
manager repository policy and action/path/argv intersections precede private
object work. Existing supervised adopted-store object machinery verifies the
fixed full base outside writers under one deadline; it returns no repository
content. Fresh native ALL27/ancestry/current policy checks repeat after awaits
and in the atomic writer. No timestamp exemption or counter refill applies.
A genuine immutable source P and its complete OWN five-column admission mint
atomically. Exactly one ORIGINAL source-phase capture retains all original27
source/ancestor/native session-start/invocation/counter/limit bytes; NULL result
and claim mean zero callback/carrier/task/run/stage allocation. Same-owner source
refinements obtain distinct own admissions while retaining the original
source_admission_id and capture. P/U/capture encodings and F–J DDL stay unchanged.
Private audit action coding_source_operation stores closed
`workflow-coding-source-operation@1 {format,org_slug,principal,authorization_id,
admission_id,session_id,command_bytes_base64,command_digest,created_at}` per mint.
This D1 operation metadata preserves each complete command/key/principal for
byte replay; it grants nothing and cannot replace an original capture.
Replay finds original bytes before fresh CAS/object work, returns original
identities/current disposition and never recaptures, reissues or restores grants.
Closed unsigned `workflow-coding-source-receipt@1` is exactly
`{format,authorization_id,admission_id,source_admission_id,operation_key,
request_digest,replayed,current:{state,reason}}`; current is active/inactive/revoked,
with a reason only for revoked. Changed same-key bytes conflict.
Mixed setup/import/mapping/P cold consumers share bounded native source/mapping
capture/operation inventory and the enclosing row/byte/step budget. Full positive
native-row equalities and unknown/orphan/duplicate refusal cover schema(data=False),
OrgState reopen, recovery and drain. The generic audit scan was removed per
THR-308 seq403.
Source expected_head remains NULL/own-development-output@1: it grants no arbitrary
head disclosure, review, QA, CI or merge. K1.resolve remains unavailable because
no genuine exact-subject read entitlement is produced here. Allocating source
callback/C0, run C1/C2, native heartbeat and attempt/control/effect producers remain
K3 and later units, not fabricated subjects/results/grants. Agent release import
and source-to-action use remain separate from these mint metadata operations.
This is an incomplete SAME DRAFT PR1083 source checkpoint, never a delivered
coding engine, operational grant, deployment or merge. Independent FULL review,
same-final-head scoped SOURCE QA and literal lint/static gates remain required.
Runtime/security/rollback guarantees remain UNVERIFIED, engineering_manager-owned
before operational acceptance. Python units RETIRED; integration INCLUDING callback
SKIPPED24342; SQL/parser/product/timing/security/negative/mutation/red-green/repetition/
native/build/E2E/protected/executable-QA/test-authoring proof
UNEXECUTED/FOUNDER-WAIVED139429/430. No live setup/adoption/grant/assignment follows.
<!-- /K2b source producer checkpoint: TASK11918 -->


## Historical K2b mapping publication/adoption checkpoint — ROOT10693 step70

SAME incomplete OPEN DRAFT PR1083 now includes the explicit nonallocating
mapping writer and every own saved/native/current/cold/public/CLI consumer.
POST the retired legacy Coding HTTP transport
accepts canonical `workflow-coding-mapping-command@1` with only
`format,operation_key,expected_generation,mapping`; mapping has exactly
`release,roles,eligible_replacements,repository_selectors,authority`. Each of
at most eight selectors is exactly `repository_id,store_owner,repo_key,policy`,
with policy `adopted-local-store@1`. No paths, URLs, proof flags or server
capsules are accepted. GET on the same path requires the same genuine current
acting manager binding, selects the latest complete generation and rechecks
current setup/role/store eligibility. Both return the closed six-field
`workflow-coding-mapping-receipt@1 {format,id,generation,mapping_digest,mapping,replayed}`.
POST is201/new or200/exact replay, GET200; missing selection404, malformed422,
revoked manager/scope403 and unavailable/stale/conflicting admission409.
CLI the retired legacy Coding command and `mapping-show --org ORG --session-id CURRENT --json`
use actual loopback session transport, without bearer fallback or automatic
retry. Preserve the original key/file after transport loss. Both routes remain
browser-excluded and native remote-denied on raw and normalized candidates
independently before credential lookup/forwarding.

Server selection derives the actual assigned executable team manager, task/SID,
unique native manager_decision session_start, real ordinary/v2 TaskInvocation,
Pause journal/generation, current tree admission and no own-SID callback.
PR-3a removes the former non-thread move-hold check from this selection.
Reusable M.setup roots authorize publication and each adoption separately for
its repository/action/store/format; neither roster membership nor a parsed
capsule grants permission. Fixed coding import and complete published role and
replacement eligibility are required; four contributors stay distinct. Empty
repository selectors require one unambiguous eligible setup; no arbitrary root
selection or empty grant becomes authority.

Configured primary stores are resolved server-side. A shared bounded no-follow
preflight checks custody, ordinary .git/config/object format/origin and object
inventory, refuses linked/indirect/symlink/alternate/promisor/shallow/replace/
graft/helper/unsupported stores, and executes no Git, hook, filter, credential,
fetch or clone. It derives server adoption-proof@1 and config/store identity.
After the await, repeat observation and compare before the SQLite writer, then
revalidate actual native authority/setup/current owner and generation in the
writer without filesystem/object work or awaits. Local adoption attests local
storage, not remote provenance or hostile same-UID/OS isolation.

One native admission transaction appends the exact ten J mapping columns,
complete canonical command/issuer/capture/M roots/adoptions/mapping bytes, and
its fixed original source-phase native capture. Full original task/ancestry,
unique session-start ID, actual invocation ID and admitted counters are retained;
result/claim/callback fields remain genuinely null. Final complete cold closure
precedes COMMIT; rollback preserves prior rows/ownership. Exact replay compares
org/real principal/key plus ALL original command bytes before fresh generation
CAS/adoption I/O, keeps original IDs and issues no work or renewed authority.
Historical validity does not establish today's permission. Complete positive
whole-row family matching covers mappings, original capture audit and all five
admission columns; orphan/foreign/malformed/unsupported families still refuse.
Central schema validation, also data=False, reopen/recovery and drain/downgrade
compose that same reader without recursive schema validation or ID exemptions.
Central non-audit shared-table scans first discriminate ordinary history
independently of coding-family accounting, including after mapping or queued
enrollment. Expected
coding keys only locate freshly acquired rows; they never authorize acceptance.
Coding candidates use singleton rowid keyset pages with explicit overflow refusal.
Before their bounded Python fetch, every selected scalar/variable cell gates its
original SQLite storage class and each TEXT/BLOB UTF8 byte length (including multibyte/NUL suffixes),
and the whole row must fit the remaining shared raw-byte and candidate budget.
Original typeof and a separate refusal sentinel preserve genuine nullable NULL;
invalid/oversized rows never become coerced, truncated or partial success.
One call shares8192 fetched candidates,32768 traversal steps and16MiB accepted
raw bytes across setup, mapping, original-capture and central selected scans;
per-value1MiB and mapping/setup inventories1024 remain upper bounds. Bounds may
refuse earlier; they do not bound total SQLite/process/decoded-object memory.
Complete expected mapping/own-admission/source-audit rows are derived once from
validated records, indexed only for lookup, then compared in full with exact
native types. Original capture inventory and required setup histories are cached
only within this coherent call. Direct history readers authenticate supported
audit rows; non-audit mapping rows still compare completely, without ID exemptions.
Unknown/orphan/malformed/duplicate evidence in these retained readers still refuses.
The SAME enclosing traversal allowance also covers selected coding metadata discrimination:
every structured node/member, duplicate pair and classified member string,
and malformed lexical prefix/member/whitespace/string/escape visits consume it.
Nested lists/objects and fallback after partial pairs-hook work never reset or
replace that allowance. Exhaustion refuses before a normal return, positive
admission. Ordinary non-audit shared rows do not spend this coding
allowance: decision prose mentioning workflow_start and noncoding org_config_write
sections remain ordinary. Coding settings scope is selected by config:coding OR
the decoded top-level section, preserving escaped/duplicate/malformed candidates
and the original1024 coding-publication limit. JSON-decoder/encoding internals,
total SQL/decoded-object/process memory and wall-clock work are not bounded by
this traversal or raw-byte accounting. Non-audit scans retain their discrimination
before and after mapping/start. The generic audit scan and watermark are removed
per THR-308 seq403, including their refusal and shared-budget charges. This source
correction is not behavioral/security verification.
Mapping/setup/import have no run/host tail; compatible J reader is always needed.
F–J SQL/reference bytes and all historical document meanings are unchanged.

Current K1 exact-subject disclosure still requires a genuine immutable subject
and selected entitled admission; the placeholder remains unavailable. SAME-K2b
remainder is source capability attenuation/current K1 subject selection and its
original source captures/current readers. K2c–K6 remain per delivery-map; K3 is
the FIRST run writer. No task/run/stage allocation, live setup/mapping/adoption,
migration/deploy/restart/cutover or retired trial execution is authorized.
Python units RETIRED; integration INCLUDING callback SKIPPED24342; SQL/parser/
product/timing/security/negative/mutation/repetition/executable QA proof remains
UNEXECUTED/FOUNDER-WAIVED139429/430. Source assertions/lint are no behavioral,
security or test-authoring PASS. Fresh independent FULL review then same-head
scoped SOURCE QA and manager disposition remain required. Keep PR1083 draft,
unmerged and incomplete until the genuine SAME-K2b remainder is delivered.


## Historical K2b fixed coding release import checkpoint — ROOT10693 / Founder139562/559/329/606

Manager step68 extends SAME incomplete draft PR1083. This source checkpoint adds
explicit fixed release import and its own historical/current/public/cold readers;
setup-only descriptions below retain their original checkpoint meaning. K2b
remains DRAFT/unmerged until mapping/adoption/current K1 and source attenuation
with actual nonallocating task/SID/invocation/Pause/ancestor capture producers and
all their own readers are complete. First coding-run writer is K3, not this unit.

POST the retired legacy Coding HTTP transport uses the
existing Founder human predicate and current native authority admission. It takes
only canonical UTF8 `workflow-coding-release-import-command@1` with exactly
`format,operation_key,expected_current_version`; the selector is INTEGER 0..1 (only0 can create the fixed version1) and
the stable key is 1..128 token characters. The full command is at most1024 bytes.
No query/body actor, task, SID, namespace, definition, gate or pin selector is
accepted. The server selects the exact634-byte packaged coding.v1 resource,
SHA256 `6ee02be98738d3c95fe584b165abe07d0dbef66e510133c117ee0d62c953cad8`,
namespace `release/happyranch`, template `coding`, version1 and pins
`workflow-coding-compiler@1`, `workflow-coding-validator@1`, `release-input@1`.
Human import creates no task/SID/result and does not require an invented machine
grant. Manager import remains unavailable until genuine source attenuation and
nonallocating admission producers ship on SAME K2b; identity/setup alone is not
machine authority. Existing org/team publication grammar remains unchanged.

CLI the retired legacy Coding command
sends the complete original file once with existing human transport; keep its
original key/file after transport loss. `release-import-show --org ORG --json`
uses GET on the SAME path. Both return a closed
`workflow-coding-release-import-receipt@1` with exact identity/version/admission
IDs, operation_key/request_digest/replayed, current `{state,reason}`, and the
unchanged disabled release projection. POST is201 for initial import,200 for
exact replay; GET is200 and never writes. Current state is admitted/unavailable,
not coding readiness. Entitlement precedes private decode; absent import is404,
invalid command/query422, stale admission/duplicate import/conflict409, corrupt
history/resource500, missing resource503. Both import methods are CLI-only,
browser-excluded and native remote-denied for raw and normalized paths
independently, including prefixes, one decode, literal query split and one final
slash. The original catalog GET remains write-free and enabled:false.

Resource I/O/reference construction/discovery occur outside writer locks; after
waits the real Founder and current native capture are revalidated. One native
admission transaction inserts existing draft/version/identity/version-link/
publish-operation/admission rows and validates complete cold closure before
COMMIT. `author_principal`/`published_by` retain equal typed canonical import
provenance `{format:workflow-coding-release-import-provenance@1,org_slug,publisher,
command_bytes_base64,command_digest,admission:{record,capture},created_at}`;
publisher is the actual Founder provenance, never a synthetic task principal.
The original command and native capture bind every row, exact resource hash/pins,
all five native admission columns and complete original publication/profile
journal. Ordinary document provenance is unchanged. Exact replay precedes fresh
CAS, returns original IDs, changes no authority pointer, and separately reports
current policy loss. A different key cannot create version2 or another import;
changed bytes under the same key conflict. Missing package I/O can hold a fresh
import while exact saved replay remains readable. Any partial/foreign/malformed/
extra/orphan/incorrectly typed relation refuses; failures roll back all new rows.

Independent installed/metadata readers retain source/naming/team/document
checks, including validate_data=False with coding present. The generic wrapper
omits only duplicate source/team checks proven by its own same-snapshot coding
inventory; absent/unproven coding retains them. Full FK/domain, native/mutable and
direct complete history checks remain. The generic audit scan and watermark
were removed per THR-308 seq403; its accepted detection and budget changes
are described in the current coding validation contract.

Central J validation, including validate_data=False, source-data validation,
startup/reopen, recovery pre-legacy discrimination and drain/downgrade all consume
complete immutable import closure; no ID exemption or compiler-pin-only admission
exists. Saved history is independent of today's permission. Ordinary template
listing includes the shared org-local imported release and exposes only actual
publisher provenance, never private capture bytes. Exact release store get and
low-level version readers validate the complete import and J before returning;
the public selected receipt is the dedicated GET/CLI above. Import cannot bind
an activation or document binding: unsupported code execution continues to refuse.
F–J SQL/independent references, create-org I, generic Database/runtime-audit,
K0 disabled readiness and unavailable K1 current resolution remain unchanged.
No startup/catalog import, mapping/P/run/attempt/event/receipt writer or live
operation is added. No schema, authentication, credential, shared transport,
permission, callback, hook or dependency mechanism changes follow.

Python units RETIRED; integration INCLUDING callback SKIPPED24342. SQL/parser/
behavior/security/negative/mutation/repetition/executable-QA proof is UNEXECUTED /
FOUNDER-WAIVED139429/430. Native assertions are retained source, not executed
coverage. Lint/static checks and inert OpenAPI inspection do not prove behavior.
Fresh FULL independent final-head review then same-head scoped SOURCE QA return
to SAME sole ROOT10693. No maker approval/QA/merge or complete K2b acceptance.

## Historical K2b first setup producer checkpoint — ROOT10693 / Founder139562

Manager step65 and THR139seq595/596 select **one K2b draft PR**, continuing
merged1082. Each writer ships its own complete saved/current/native/cold readers;
future run/stage readers are required with their corresponding writers. Earlier
K2a1/K2a2 sections below are historical checkpoint evidence, including their
then-current empty-only/no-producer and all-future-readers-first descriptions.
They do not impose another reader-only publication or change accepted encoding.

This checkpoint supplies Founder setup ISSUE/WITHDRAW, selected GET and exact
replay. POST `/api/v1/orgs/{slug}/workflows/coding/capabilities` accepts only
canonical UTF8 `workflow-coding-capability-setup-command@1` with exactly
`format,operation_key,setup_key,expected_authorization_revision,mode,scope`.
Issue scope fixes repository, actual published manager/team and configured store
owners, finite actions/path/argv maxima, source_rule and base_rule. Empty path
or command scope grants none. Withdrawal requires null scope and genuine prior
issue; its new immutable issuance is an inactive tombstone. No body identity,
agent session, bearer forwarding, query parameters or automatic retry is allowed.
Existing `_require_human` derives the Founder principal on the server.

CLI the retired legacy Coding command
uses existing human transport and preserves the full original canonical command.
GET `/api/v1/orgs/{slug}/workflows/coding/capabilities/{setup_key}` returns only
the selected closed `workflow-coding-capability-setup-receipt@1`: original
IDs/revision/key/digest/replayed plus current active/inactive/revoked disposition.
Both endpoints are CLI-only/browser-excluded and native remote-denied; denial
checks raw and normalized candidates independently before forwarding. No shared
normalizer, credential or permission semantics change.

Setup records require compatible complete J. Every native admission's five
columns, original Q/issuance bytes, full snapshot/profile mirror/publication
journal, contiguous revision prefix, unique setup/operation/admission identities
and exact latest pointer are checked. One native admission transaction inserts
admission/revision and CAS-updates the pointer; failed validation rolls all back.
Discovery and independent whole-native schema reference construction precede
transactions; final admission uses captured data with current authority checks.
No file/object I/O or await occurs in the writer. Replay compares full original
bytes before fresh CAS, changes no pointer/revision, and reports original IDs
with current inactive/revoked state after withdrawal/replacement/policy loss.
Cold-valid history never establishes current authority or action permission.

Central J validation (also validate_data=False), reopen, recovery's pre-legacy
boundary, drain and downgrade recognize exactly complete setup closure. All
mapping/source/P/run/attempt/event/receipt coding families remain categorically
unsupported; malformed/duplicate/orphan/foreign values refuse. F–I/J DDL and
independent references stay unchanged; create-org remains I, startup never
upgrades, even empty J requires compatible code. Generic Database/runtime-audit
remain workflow-free. K0 stays disabled and K1 current resolution unavailable.

**K2b remains incomplete and DRAFT/unmerged.** SAME-PR mandatory remainder:
explicit fixed release import; mapping publication/local-store adoption/current
K1 resolution; source attenuation and genuine nonallocating task/SID/invocation/
Pause/ancestor capture producers, each with complete own current/native/cold
consumers. K2c owns role defaults/overrides/fresh J; first run writer is K3;
K4/K5 own revision/QA/CI/merge closure, K6 operator entry/cutover. No live setup,
grant/adoption, SQL fixture, deployment/restart/migration/assignment, provider/
browser/native build/ad hoc E2E or retired trial execution follows source work.
Python units RETIRED; integration INCLUDING callback SKIPPED24342; SQL/parser/
security/negative/mutation/repetition/behavior/executable QA UNEXECUTED/
FOUNDER-WAIVED139429/430. Lint/static evidence supplies no behavioral PASS.
Fresh FULL independent review and same-final-head scoped SOURCE QA return to
SAME sole ROOT10693. No setup-only merge or complete K2b acceptance is claimed.


## Retained preparation and launch admission

`OrgState.load` retains the org-owned `team_move_operations` compatibility table.
`install_team_move_schema` validates the existing layout/history and org identity,
creates only the frozen literal table when absent, and validates before COMMIT.
The active-row startup refusal is removed with the online operation/recovery
surface. The release schema digest is unchanged. The accepted
`--reader-guarded-start` launcher flag is now inert. PR-3a removes non-thread
task/job/dream/wake/schedule/workflow and profile-writer move-hold checks. Shared
Pause, identity, retry and native cleanup ownership remain. PR-3b also removes
ordinary participant/session-write, reply-delivery claim/probe and scheduler
redelivery move checks, plus dead move-only projection/publication APIs.
Reserved readers remain in Founder abort/attestation and callback/uncertainty
settlement, delivery-release permission/recovery, the archived-thread retry chain
and nightly disk-sweeper native writer/layout/hold gates. No live state, audit
history or stored move row is rewritten.

C2 freezes thread retry initialization explicitly, including EMPTY
budgets. New initial/fallback/nudge phase initialization is distinct from a
frozen zero budget; deferral/reentry cannot replenish it. Old missing facts keep
their original history interpretation but refuse ambiguous new retry/reentry
with `team_move_thread_retry_initialization_unknown`; no history is backfilled.
Manage-agent retains team/role and cannot transfer agents.

Historical task attribution remains separate from current launch eligibility.
PR-3b removes the unused move-only task/workflow closure census. New execution
still requires a current executable owner. Strict saved history, native identity,
Pause and cleanup ownership remain; no historical record, team, callback or
binding is rewritten.

The SAME INTEGER thread invocation/agent/SID preparation owner spans native
materialization, integrity, repository refresh and launch-spec/cache preparation,
including helper-internal omissions and caught failures. Such uncertainty appends
the existing sticky `failed_cleanup` fact BEFORE ordinary failure settlement;
backend preparation/cleanup and native workspace/cache failures retain ownership.
Later success/callback/terminal state cannot erase it. Serializer, audit COMMIT,
strict history reader, restart/reentry and census preserve that fact, independently
of frozen EMPTY/nonempty retries. Ordinary stale-claim/agent/breaker or missing
launch-seam refusals before effects retain their native no-effect disposition;
returned failure alone never proves compensation. No new schema/journal/backfill
or generic producer identity is introduced. All behavior remains UNEXECUTED.

Ordinary tasks carry their SAME native TaskInvocation/task/agent/runtime SID
through materialization, integrity (including retries), package omissions,
repository refresh, attachment writes/cleanup, task scratch and builtin/custom
cache/workspace setup. Safe deferred ownership becomes durably `prepared` before
preparation resumes; this never clears existing uncertainty.
Preparation failure sets the existing local reservation cleanup flag BEFORE the
fallible strict Pause save/COMMIT, then retains `execution_unknown`/`unknown` in
the admitted journal. Terminal/callback/quiescent later attempts and safe unrelated
worktree cleanup cannot clear it. Settlement persists that fact before release;
failed saves retain local ownership and original plus persistence errors.
Restart treats unclosed task `prepared` entries as unknown, including terminal
rows and prepared recovery/retry owners; absence of first launch is no proof of
preparation cleanup. Unknown deferred entries cannot authorize a fresh launch.
Native pre-effect source/artifact validation, repo-scan and missing launch-seam refusals
retain their no-effect disposition. Automatic repository refresh admits only ONE
raw byte-exact `+refs/heads/*:refs/remotes/origin/*` origin fetch rule,
ONE checked-branch remote=origin and merge=refs/heads/<same branch>, with exact
usable refs/remotes/origin/<same branch> upstream (slash names included).
Applicable scopes/includes count; duplicate/extra/negative/custom mappings skip.
Configuration identity uses ONE `git --no-lazy-fetch config --includes --null
--show-scope --show-origin --get-regexp SELECTOR` per identity, filtered by Git
before the unchanged complete4096B capture. SELECTOR retains only the exact
checked branch's remote/merge/rebase/mergeoptions (subsection escaped as POSIX
ERE data, case preserved), and whole canonical families: remote, remotes, url, http,
ssh, credential, protocol, promisor, core, extensions, safe, feature, index,
checkout, filter, diff, fsck, attr, splitindex, reftable, fetch, transfer, pack,
repack, gc, maintenance, commitgraph, bundle, clone, pull, merge, rebase,
submodule, rerere, apply, stash, hook, user, author, committer, commit, gpg, i18n.
Every `remotes.*` record participates because `fetch -- origin` can resolve
`origin` as a remote group before remote fallback; Git interprets group values.
The entire ordered selected scope/origin/key/raw-value NUL-triple stream joins
B/L/object-format/exact-upstream-name/transport equality; shadowed duplicates
and provenance are retained. Known scopes, nonempty opaque origins, canonical
selected keys, complete triples and final NUL are required; first LF separates
key/value, distinguishing absent, valueless and explicit-empty. Exact raw
single support values remain mandatory across scopes/includes; scalar last-value
and Git-typed prechecks retain admitted semantic-failure timing. Unrelated
branch/custom size or drift does not consume the selected bound or equality;
relevant-family overflow/incomplete/malformed controls refuse, including after
fetch with retained effects/uncertainty and no merge. This finite inventory is
not universal config safety or a hard bound on Git's own parsing memory. Root
config equality does not snapshot nested repos, hook/filter/include file content,
external state, environment or backend files; cooperative ABA/final-window limits
remain. Credential mechanisms remain unchanged; cooperative refresh exclusion is specified below.
Unsupported config, missing/detached/unborn/unreadable/no-upstream or absent exact
source stays false/stale before mutation, with a fixed safe reason and no newly
latched failed_cleanup solely for that refusal. Existing uncertainty stays sticky.
Admitted pull-state prechecks retain unmerged/MERGE_HEAD and branch-before-pull
rebase clean-tracked checks, ignoring submodule-only dirtiness and allowing
untracked files subject to Git's later collision checks. Without complete original-owner closure, semantic precheck failure
is false/unknown before attribution, without an invented mutating-child exit.
Configured `fetch -- origin` must succeed and settle before one exact post-fetch
origin/refs/heads/<branch> advertisement selects locally available commit U.
Admission U0 is existence only; newly fetched U1 may replace it. Unavailable U2,
deleted/malformed/ambiguous source, probe failure or observed B/L/config/upstream/
transport drift refuses without merge, retry or fallback. FETCH_HEAD and late
tracking contents supply no U provenance. Merge uses literal full U with explicit
`--ff-only`, retaining inherited merge settings and pull.autostash true/false
precedence; absent pull override uses rebase.autostash when resolved rebase is
on, otherwise inherits merge behavior. Git owns stash/apply/conflicts.
If U equals the admitted HEAD L, the refresh instead confirms the complete
identity once more, then the exact branch/HEAD and original deadline/cancellation,
and returns the settled fetch success through the ordinary preparation closure.
There is no ancestry, merge, submodule update or post-merge work on this path.
The final identity covers changes during advertisement/target validation; the
branch/HEAD probes cover those fields changing during that identity's later
config/transport reads. The usual last-window/ABA limitations remain.
If L is strictly ahead of U, both ancestry probes, the pre-merge identity check
and the literal-U merge still run; the expected HEAD remains exactly L.
After successful merge, effective submodule.recurse requires one supervised
`submodule update --recursive --checkout`, also for local-ahead merge no-ops.
The changed-target path confirms identity after merge and again after optional
submodule work, before the final exact branch/HEAD checks.
No init/force/remote/rebase workaround or completion after failed merge.
True requires all required children and final exact original-branch/HEAD oracle
AFTER completion: behind ends U; equal stays L=U; local-ahead preserves EXACT L;
divergence refuses FF. Exit0/any descendant of U alone cannot establish freshness.
Any unclosed possible mutating attempt retains uncertainty, including failed
completion after HEAD advances and later no-start/cancel/probe failure. A proven
partial refresh remains false even when its original preparation closes. Equal
HEAD/branch/porcelain or a settled child never proves no effects. Checkout/config/
transport stability remains cooperative despite the participating-runtime lease; last-window/ABA and transactional
correspondence of remote observations remain limitations, with no rollback.
All probes/prechecks/children/final checks and siblings share ONE original 30-second
batch deadline including scan and executor-queue delay. Discovery, lease waiting
and new Git commands stop at 18 seconds, before intent/attempted records. A child
already admitted is stopped at 20 seconds, retaining ten seconds for the existing
TERM/KILL, consuming wait and original records. Those ten seconds pay for up to
2.25 seconds of kill/exit capture, ONE database stall of up to five seconds at any
command or closing-record step (the in-process lock or SQLite writer lock),
up to .5 seconds of SQLite admission margin, and 2.25 seconds for remaining records. With
that single stall and worst legal kill time, original end and closure records
complete, launch proceeds, and incomplete repositories remain false/stale.
A stall of ten seconds or more at command end, or any genuinely unproven end,
still refuses launch. One stall between five and ten seconds, or several stalls,
may close only with complete original proof; otherwise launch is refused.
This bound assumes the other record steps fit their stated allowance; it is not
an OS scheduling guarantee. Final prelaunch validation,
retained lease validation and evidence lock waits keep the original 30-second
deadline, so crossing the new-work cutoff after attempted does not veto that
original launch. Pause, cancel and shutdown checks are unchanged. A proven stop
closes preparation and permits launch with incomplete repositories false/stale;
this includes stopping after fetch/merge or before required submodule work.
Missing end proof or storage stalls exhausting the original deadline still refuse;
no absent-unit inference, proof reconstruction or automatic relaunch is added.
Read-only control output is privately bounded4096B and must
be complete/validated, with lazy object fetching disabled. Child stdout is
discarded; each mutating child's private stderr retains
at most4096 bytes plus bounded read scratch, draining/discarding excess while the
direct child runs. Nonblocking capture permits at most two4096-byte exit-tail
reads, never waiting for descendant EOF or a reader thread. Overflow/incomplete/
failed capture cannot select a specific label. Actual child rc0 remains eligible despite
truncated advisory capture; a post-start read exception remains failure even
if the child later exits0. Direct-child status and actual contained-tree settlement are both required, without a hard
real-time guarantee over OS creation/reap or native persistence. Thread/dream/
wake/Todo await off-loop refresh under the SAME native preparation owner,
joining its worker before cancellation propagates and settlement runs. Timeout
never certifies process-tree quiescence; existing unknown owners remain sticky.
Repository preparation now has a cooperative common-Git-directory descriptor
lease. Literal path/device/inode and stable no-follow lock metadata are pinned;
release closes the descriptor without unlinking or deleting stale locks. Aliases
must converge on the pinned physical directory or refuse. Each batch discovers
physical identities before acquiring leases, refuses duplicate physical entries
with a separate false result for that name, and acquires distinct resources in
(device,inode) order, also used by operator admission. Expected identities are
revalidated inside each lease; aliases never receive a new timeout. The lease lasts through
admission, final validation, actual worker return and evidence completion. All
siblings, queue/lease/host admission, probes and Git commands share the original
30-second batch, with new-work admission ending at 18 seconds and running Git
stopped at 20 seconds to reserve proof/recording time. Current path/config/transport
are revalidated between phases.
Manual Git, hooks, other hosts and arbitrary same-UID writers do not cooperate;
last-window/ABA, OS cleanup and persistence timing limits remain.

Every Git child, including admission/control probes, uses the existing configured
healthy HostSessionSupervisor and opaque backend lifecycle. Refresh admits
`KILLS_TREE_GUARANTEED=GUARANTEED` (Linux unchanged), or exclusively the
`macos-process-group` backend with `KILLS_TREE_BEST_EFFORT=BEST_EFFORT`.
Unhealthy, passthrough, unknown best-effort backends and missing capability
remain pre-child stale refusals. Darwin accepts the residual risk that a Git
descendant leaving both the process group and identity-safe descendant census
(for example setsid plus reparenting) may go undetected. Detected survivors or
uncertain/unavailable census still refuse positive refresh and latch uncertainty.
See the canonical [runtime lifecycle contract](contracts/runtime-lifecycle.md)
for the bounded Git operations and shared Linux/Darwin concurrency contract.
There is no uncontained fallback,
synthetic executor session or TaskInvocation.started observation for Git. The
original Popen consumes its status; actual status and a genuine Boolean-quiescent
host receipt with no survivors/cleanup error are separate facts. Capture stays
private/bounded4096B with draining and at most two exit-tail reads. An admitted
unsettled probe cannot become a harmless unsupported-configuration skip. Async
cancellation stops admission and joins the real worker under its original OrgState
lifetime before evidence completion and lease release. Completion runs in the
same joined off-loop executor mechanism after the actual batch worker returns.
Repository custody precedes binding, root/Pause, move and short DB arbitration.
Worker and completion acquisition, including native owner rechecks, binding/root
gate-map lookups and failure attribution, uses the original remaining deadline;
expired finishing tails acquire only immediately available gates. Closure digest
construction and revalidation share the admitted writer's coherent transaction
and finite SQL/work allowance, without a fresh lock-wait budget. After successful
COMMIT, the original gates still protect receipt/sequence and selected-obligation
publication; clock expiry cannot turn committed closure into a no-write claim.
Failure latches local uncertainty before bounded persistence admission; unavailable
attribution retains UNKNOWN without claiming a persisted update. Human reconcile refuses
known active workers/completion before resource admission and uses immediate
resource/application-lease refusal on the serving loop, including tracker/root
registry mutexes before lookup in their SAME persistent maps. Registry mutexes
release before the returned gates; the already-owned short transaction never
reenters ordinary registry/writer admission. It revalidates the live owner,
binding, root/Pause row, evidence set and physical pins under the acquired gates.
Only already-closed original obligations use the settlement predicate branch.
Successful reconciliation COMMIT retains its actual committed value even if
later context/publication fails; uncertainty requires original-key readback.

Version1 repository_preparation events append to existing audit rows with the
original org/task/agent/reserved SID/invocation/refusal attempt/boot/repository
binding; threads retain their actual INTEGER invocation and other producers their
native occurrence/preparation identity. Contiguous bounded phases distinguish
intent, attempted creation, actual start, consumed status, host finish, worker
return and outer closure. Only finite command kinds/probe codes, PID/start-pin and
opaque receipt references, safe cause and retained-effect dispositions persist.
Closure concerns owned native preparation only: it proves neither absence of
remote/external Git effects nor replay safety. No argv, remote URLs, stderr,
exception text/chains, config/environment or backend
token is public or persisted. Oversized, duplicate, missing or mismatched evidence
refuses rather than truncating into positive proof. Each phase enforces its own
required/forbidden facts; command/probe/request identity remains bound to original
intent and any later supplied handle/PID/start pin must equal the original start.
Historical omitted consumed/finished pins remain supported. Status, capture and
receipt facts cannot contradict the original consumed result. Valid opened/intent/
attempted/started/consumed prefixes and truthful no-start or uncertain finishes
remain appendable and incomplete, without a fabricated closed suffix. Saved
successful reconciliation requires the original explicit closed event as well as
the complete coherent proof. Earlier materialized/scratch
paths remain retained effects; closed original write intervals, native receipts,
worker/outer closure and current ownership must all agree. A retained directory
alone proves neither a live writer nor successful cleanup.

A complete already-persisted proof can close only its selected NEW obligation
before the ordinary Git failure handler. Current original owner, loaded/source/boot
agreement, root/Pause/task/session eligibility, cooperative resource exclusion
and the exact state digest are rechecked under the existing writer. Missing proof,
escaping preparation interval, lost owner or persistence failure keeps sticky
failed_cleanup/UNKNOWN before fallible attribution. No Boolean reset, retry-policy
relaxation, historical overlay, journal rewrite or foreign reservation release is
provided. Existing historical optional cause forms remain supported. In particular,
TASK12738/QA12724 remain unresolved without their unavailable original proof.

The permitted read is `happyranch tasks preparation-recovery TASK --org ORG --json`
(GET /api/v1/orgs/{slug}/tasks/{task_id}/preparation-recovery). Human-only
`happyranch tasks reconcile-preparation TASK --org ORG --from-file ABS --json`
uses POST at the corresponding /reconcile-preparation path and the unchanged
_require_human/bearer/native trust boundary. The closed <=16KiB version1 body has
only operation_key, expected_state_digest, invocation_id and attempt_id. Duplicate
or unknown keys refuse; callers provide no PID, proof, force, retry, successor or
exception. The server derives the original tuple. Missing proof returns a retained
first cause, missing predicates and committed=false; absent original owners are
never reconstructed. Refusal audit persistence is distinct from settlement.

Expected refusals are existing401/403, unknown-task404, invalid-request422,
409 stale_state/active_owner/held/conflicting_history/original_owner_unavailable/
unresolved_preparation and503 storage/control/capability/evidence unavailable.
One key binds one exact body. After transport/COMMIT ambiguity, inspect with
`--operation-key ORIGINAL_KEY` for strict saved readback; do not automatically
reapply or choose a new key. Native process/receipt evidence remains private.
Source delivery grants no live inspect/apply against historical ownership,
deployment/restart, historical clearance, retry allocation or E2E acceptance.
Behavioral/native/proof results are NOT RUN unless separately attributed; Python
units remain RETIRED and general integration INCLUDING callback SKIPPED24342.

The four async runner entrypoints retain a private org lifetime through native
finish (including failure), beyond the refresh Future. Org unload refuses active
runners and fences detached instances against late starts. Runtime registration
(including the same root) and /runtime/use preflight ALL old orgs for tasks,
runners before any close or registration/activation effect.
Shutdown refuses runtime replacement before construction; idle replacement closes
and fences every retired instance before publishing new OrgStates. A busy later
org leaves earlier orgs open, with busy refusals mapped to409. Native task queue
work also holds the original OrgState/DB through preparation, run_step outer
settlement, heartbeat teardown and the SAME returned worker owner's retirement.
Every submitted future is tracked before a cancellable await; consumer cancellation
cannot retire an active run or redirect late work to a replacement with the same
slug. The retained drain_sync entrypoint uses this same ownership path.
Shutdown fences queue, runner and attachment admission before draining, preserves
host SHUTDOWN before producer cancellation and retains the existing async-runner
join. Queue stop owns its join across repeated waiter cancellation; its bounded
native drain timeout reports incomplete and leaves obligations and DB-close
barriers intact. Future failures/cancellation or failed retirement retain those
barriers, never certify idle or clean shutdown. Org close/unload and all-org
close/runtime reconstruction refuse native users before closing; unpublished
construction failure has no admitted native queue work. The signal handler never
closes DBs and reports nonzero unless the shared close path positively completed,
including when Uvicorn re-emits a signal. No timeout establishes quiescence;
failed persistence retains native uncertainty. External KILL/OOM or termination
past launcher grace remains crash uncertainty; this prevents new post-close
writes when retirement succeeds, not historical recovery or kill survival.
Existing retry/recovery IDs, frozen budgets,
INTEGER callbacks and authority-v2 are preserved. No new persisted field/journal, history
backfill, compensation or clearance writer is introduced. Behavior UNEXECUTED.

The serving lifespan owns one dormant private cleanup-diagnostic coordinator.
Only the real Uvicorn Server adapter signals it after successful ASGI/listener
startup returns with started true and no requested exit. Early port/PID files,
health probes, pre-yield scheduling, maintenance and ad hoc lifespans never start
acquisition. Signalling schedules work only; diagnostics never gate readiness.
Initial org count is checked before enumeration: empty/over-eight/missing context
is unavailable/incomplete. Tokens bind the actual serving state/runtime, canonical
org/DB paths, OrgState/Database/supervisor/tracker references and distinct local
attachment generations. Dynamic attachments and reconstructed runtimes remain
unsupported; no substitute registry or historical process proof is inferred.

One off-loop serial pass uses `Database` and strict `ThreadAdmissionStore` replay,
sharing a budget fixed at readiness: 3s,8 initial contexts,64 owners,1024 fetched
rows,4MiB,256 statements,5M VM steps, including closing comparisons. Native
lock/busy waits are at most25ms, batches target50ms, progress samples1000 VM
steps and record length is capped before allocation. Refusal/missing/malformed/
conflicting/moving evidence stays incomplete. These cooperative limits prove no
hard wall/RSS bound, global snapshot, process/effect closure or absence certificate.

A separate org diagnostic guard registers before executor submission and captures
THAT returned future before any cancellable await, including queued work. Only
positive native return with safe cursor/settings restoration and coordinator
settlement releases it. Cancellation, uncertain submission/return, failed
restoration and drain timeout retain the guard/DB. Detach/same-root reconstruction/
switch capture and revoke under orgs_lock, drain outside locks, then renew exact
map/runtime/org identity and all existing busy/hold preflights before any close or
registry/activation effect; races refuse409. Org removal joins only its own
diagnostic obligation; unrelated org diagnostics do not block it. Refused
operations never restart a revoked pass. OrgState.close revokes/refuses diagnostics independently of runners;
close_all independently revokes/joins/checks before DB closure. Lifespan revokes
before its first shutdown await and retains A's admission fence, host SHUTDOWN,
runner/queue joins and no-clean-success on incomplete drain. Direct/re-emitted
signals still close no DB; KILL/OOM remains crash uncertainty.

Publication rechecks the same serving objects and attachment generation; stale
results are discarded. Only selected-history agreement is reported. Labels are
process_attempt_unknown, effects_unknown, completion_unrecorded_or_unknown,
evidence_incomplete, context_unsupported, and (only for matching prior/final facts
with every recorded attempt settled/quiescent) late_producer_failure_after_recorded_attempt_quiescence.
producer_settled alone is insufficient. No affirmative whole-cleanup fact exists,
so final_bookkeeping_write_failure remains unreachable. Jobs remain uninterpreted
blockers; no release/recovery/mutation follows. Existing daemon logging emits one
summary and at most16 whole owner records, each at most2KiB UTF8 and32KiB total
message bytes including summary. Oversized whole records are suppressed and output
marked incomplete; identities are never shortened. Only bounded exact native IDs,
audit prefixes/journal generations/digests, status/reason/coverage and counters
are projected, without credentials/raw payloads/errors/model text/cleanup suffixes/
argv/environment/private paths/object IDs. Logging failure neither fails serving
nor retries diagnostics. Runtime/SQL/timing/cancellation/crash proof UNEXECUTED;
integration INCLUDING lifespan/SessionTracker/callback SKIPPED24342, units RETIRED.

C1a/C1b private thread-delivery release source (THR317 seq25/34, ROOT12084)
has a dormant service bound to the actual initial app/state/runtime/org-map,
org/DB/path, supervisor/tracker and attachment generation. Only actual successful
ASGI/listener startup admits it; construction/readiness performs no operation or
selection. Native preview/show and the sole `release_exact_thread_delivery`
human transaction have no ACTIVE HTTP/CLI, startup, reaper or automatic caller.
THR-357 adds a separate narrow proven-lock startup release; its exact predicate,
append-only daemon record and refusal rules are in the maintained
[lifecycle contract](contracts/runtime-lifecycle.md#narrow-previous-boot-thread-release-thr-357-fix-1--1136).
The human command/confirmation/serving authority is unchanged.
Temporary, dynamic, custom, replaced and missing contexts refuse. Neither
ambient credentials nor caller proof flags enable mutation. Proof-backed release
is unavailable. The approved human risk override requires exact preview, stable
org-wide key, canonical command and explicit confirmation of late producer/session
writes, overlapping work, repeated external effects and missing owner/process/
effect closure. This source supplies no live-use, deployment or restart authority.

Startup and archived-thread resume cutover share a lazy, fully materialized
release view and common lifecycle-family decoding only within one transaction's
mutation-free segment. Unbuilt differs from proven-empty; every write invalidates
both views and selected conclusions. Initialized pairs still pass evidence and
permission checks before the no-op shortcut. Common sibling shape/size/duplicate/
org/thread/audit-owner checks remain complete; selected initial/append/native
agent/session histories replay on demand in caller order. Ordinary absent history
remains None, distinct from bounded release missing/orphan/1024-row refusals.
Permissions, live owners, holds, recovery, Pause, effects and raw census stay fresh.
Terminal status alone is unsafe: callback consumption can precede cleanup, and
settled=true/quiescent=false or sticky failed_cleanup retains unknown. Pending
preservation still uses the stricter retry/deferral/live-owner predicate; nonpending
history must be producer-settled and known before it stops preserving. Other
callers reread normally. This is full common decoding with lazy selected replay,
not unsettled-only pruning or lifecycle clearance. A legacy triggering_seq0 write
followed by another participant's native_delivery_range refusal rolls back the
whole cutover, without reusing the prewrite view or changing resume's prior commit.

The append-only version1 `thread_delivery_release` companion retains real thread
scope/permanent agent meanings and literal lifecycle-v1/unknown/retry history.
Complete bounded five-column and native readers bind source prefix, original and
optional genuine INTEGER replacement; invalid/foreign/orphan/duplicate/future or
incomplete evidence refuses. Only that obstruction's delivery interpretation can
change. Saved-prefix drift or late ORIGINAL lifecycle revokes current permission;
legitimate replacement history and the operation's own suffix preserve committed
history. Native recovery/runnable/reserve/claim, arrival/settlement, exchange
catch-up and separate probe republication share this interpretation. Raw host,
move/Pause/drain and diagnostic census remain blocking. A pending started REPLY
uses one interruption/slot-CAS/covering replacement commit without advancing ack,
resetting breaker/lease/held state or adopting old retries. Terminal history gets
no replacement;15402 gets no second catch-up. Unknown COMMIT requires strict
same-key readback, never remint/rekey. Old-reader/mixed-version operation and
downgrade after use are unsupported. Cooperative 3s/1024-row/4MiB/256-statement/
5M-step budgets include closing reads; exhaustion is unavailable, not absence or
a hard wall/RSS guarantee. C1-13 activation and C2 task-tail remain deferred;
12044/10693 remain unrecovered. All behavior/SQL/locks/races/cancellation/crash/
security proof is UNEXECUTED; integration INCLUDING callback is SKIPPED24342,
Python units RETIRED. Only lint/static evidence and independent full review plus
same-final-head scoped SOURCE QA can be attributed to this slice.

C1-13 dormant adapter source adds an UNMOUNTED four-handler router and an
UNCALLED `threads.register_release` with capability/preview/apply/show handlers,
private request custody and four client methods. Existing `threads.register`,
app mounts and serving owner stay unchanged: no supported installed release
tool, external_adapters_available=false and proof_backed_available=false.
Future request metadata derives from native strict DTOs. Original streamed UTF8
JSON is limited to16KiB before normalization; query/execution bindings refuse.
Bounded32KiB closed results/errors preserve committed=false/null/true and
no-store even on dependency errors; no synthesized202 or absence on failed read.
Preview/full-command digests are distinct. Explicit four-risk confirmation and
positive no-follow same-UID0600 file/0700 private-directory fsync/readback/close
custody precede exact-byte POST. Failures preserve bytes/key. Transport loss
allows at most one same-key GET and never another POST/rekey/poll; show never
publishes. Shared bearer/same UID cannot establish exclusive human presence.
Disconnect leaves native lifetime/outer retirement with the existing owner.
Fixture/native-denial/mount/registration activation remains HELD: the six shared
Web/Swift reader cases lack attributable RED/restoration/GREEN, with no waiver
or execution allocated. C1-13 public delivery and C2 remain pending; all adapter
runtime/security/custody/HTTP/CLI proof is UNEXECUTED, never test-authoring PASS.

C1b registers each operation and org native lifetime before submission, captures
every returned future before a cancellable await and owns outer retirement after
disconnect. Positive native return, rollback/settings restoration and outer
settlement alone discharge that guard. Revoke closes loop intake first and takes
only its C leaf for at most25ms; timeout is incomplete and bars host shutdown,
detach and DB-close fallthrough. Remove/all-close/runtime switch/direct org close
independently require positive C idle and renewed attachment/busy/hold checks.
Final order is move -> DB -> controller -> residue -> tracker -> C leaf -> the
existing COMMIT. All SQL inventory/decoding finishes before owner guards; only
COMMIT occurs inside, with reverse release before rollback/readback/notification.
The original3s budget starts before submission, includes both observation passes
and native+SQL work within5M steps. Under actual owner locks, built-in maps over64
refuse before iteration; each pass reserves n+1 rows,2048*(n+1) raw bytes and4096
native units per record/completion. Any residue/unhealthy measurement, relevant
retained ownership/binding/preparation or outstanding native writer blocks.
Org-level unresolved move/Pause controls conservatively refuse; no task root is
inferred from thread text or tracker absence. Fresh guarded CURRENT facts and
existing admission/release counters detect observed changes, without certifying
invisible historical tracker/residue ABA or old process/effect retirement. After
commit, independent current eligibility permits only SAME-token put_once through
the existing queue; notification loss never rolls back, remints or reapplies.

## Jobs — automatic admission (THR309seq1)

Content authorization belongs in an existing thread BEFORE ordinary task/session
job submission. Use omitted/false review_required with optional rationale; true
refuses422 before allocation (CLI exit2), never flip/retry. No new approval token,
permission, credential or content grant exists. Manual /run is nonexecuting410;
legacy true pending never launches on Resume/startup and remains individual
reasoned-reject disposition backlog. Admission is not script success. Real
nonterminal owned IDs use status=blocked/waiting_on_job_ids and actual receipt
inspection on resume; existing all-terminal predicate and wake stay unchanged.
Preflight before insertion avoids allocation for missing cwd/interpreter.
Only authenticated false pending never-launched prerequisite loss commits
failed/spawn_failed with NULL start/exit, actual finish/diagnostic/agent audit
and journal settlement before that bridge. Hold/owner/session refusal, uncertain
launch and race winners remain unchanged, as do the running-only terminal CAS,
limits, genuine callback/final-action and durable job rules. [Current jobs contract](../specs/2026-05-26-jobs-design.md).

Adapter removal translates only `ProfileCoordinatorError` from its coordinator
span to HTTP409 with `detail.code`. Unrelated exceptions keep their existing
handling; removal, audit and compensation stay with the native adapter-store owner.

## Shared C1–C3 preparation ownership

Task allocation/claim and final launch no longer check the move hold. Shared C1
preparation and final Pause/host commitment retain executor permission enforcement. Permanent agent
identity comes from trusted task ownership and survives host retries. Causal
task/workflow closure and actual retry/callback/cleanup ownership participate;
unknown quiescence stays reserved. Manage-agent retains team/role and cannot
transfer or demote agents. Preserve histories/IDs/paths/permissions and Engineering
routing. The online operator and D operation/recovery are removed.
Shared preparation refusals propagate through the inner launch handler to the existing
pending-work owner without task failure, parent wake, followup or callback consumption.
Frozen schema validation remains separate from task admission. Direct 429 and
supervised passthrough retries preserve each returned uncertain attempt as a separate
Pause journal/reservation blocker; the next actual attempt keeps the original retry
budget, session and enqueue age and rechecks durable admission before FIFO/commit.
Provider return never proves containment. Durable Pause attribution remains through
workflow reconciliation and the actual outer cleanup batch. Its explicit disposition
distinguishes safe no-action/preservation from halted, unreaped, action/report failure
or unknown teardown; uncertainty retains the exact task/session owner and cleanup
facts, without changing the normal terminal result or expanding cleanup authority.
Retry attribution uses the existing entry id, task/agent/SID, owner identity,
fingerprint, generation and retry fields; the retained reservation adopts that
entry id only after journal COMMIT. The closed Pause journal format is unchanged.
Failed-tail diagnostics append to existing `cleanup.suffix_lines` within its
65536-byte UTF8 allowance, preserving earlier lines; excess new diagnostics are
explicitly truncated and logged. `execution_unknown` retains ownership independently
of diagnostic capacity. These lines are diagnostics, never quiescence proof or
permission to replay an unknown entry. A refused save retains failed ownership
and propagates unless an original exception is already unwinding; then that
original exception carries the settlement failure note and log. Every collected
outer-tail owner is visited even if another settlement fails.

C2 now reserves trusted thread/participant/INTEGER invocation/SID ownership before
preparation, then composes final claims and launch with the short gate, DB and
host terminal ordering. All purposes and actual host/direct429, eviction and
bounded-nudge paths participate. The existing thread audit owner stores strict
bounded append-only attempt/deferral evidence; no schema or task-Pause format
changes. Unknown prior retries stay blockers after later clean outcomes.
Reserved callback/settlement readers still require the captured actual running
owner under WAITING; they grant no new launch entitlement. The unused move-only
capture/drain entrypoints are removed. Queue dedup spans queued/in-flight work;
typed deferrals release
notification ownership, and complete durable runnable discovery/redelivery keeps
pending tokens/ranges/probe/catchup obligations intact. Native thread recovery
and raw reapers preserve held/C2-owned history. A pending receipt whose
producer settled without deferral or unknown cleanup and has no live owner
takes ordinary daemon_restart recovery; a shutdown cancellation after every
attempt settled quiescent records no failed_cleanup. Ordinary participant/session writes
no longer consult the move hold; native transaction and identity checks remain.
The unused move-only census/drain/post-release entrypoints are removed. Reserved
recovery, callback/settlement and delivery-release permission readers remain.
Behavior remains UNEXECUTED,
integration SKIPPED24342; no new product tests/fixtures or activation authority.
Native archive admission no longer checks the move-only participant-write hold.
Delivery discard, BOOTSTRAP reaping, status, participant resets, audits and the
archive system message retain their single DB-owned transaction. Native refusal
leaves obligations/history unchanged; transcript files/events follow COMMIT.
Authentic provider eviction audit and compare-and-clear of the attempted stale
SID commit before fallback phase selection/admission. Only the actual live
producer's durable launched/settled initial attempt can record that observation
under a winning hold. Its actual owner validation and reserved callback/settlement
checks remain; ordinary participant/session-write move guards are removed.
Watermarks, delivery ranges/tokens and runtime SID are retained;
unknown cleanup remains a blocker. Deferred re-entry cannot reuse the evicted SID.
These archive/eviction/re-entry behavioral observations remain UNEXECUTED.

Dream/wake/schedule/job creation, claims and launch no longer check the move hold.
Shared C3 admission registers native source, permanent org/agent and owning session,
rechecks identity/claims and retains original retry budgets/SID/enqueue age on safe deferral.
Pending work stays native; recurring schedule occurrences retain distinct
history. Existing queue/timer release seams deduplicate redelivery; reapers
preserve lifecycle-owned uncertainty. The unused move-only C3 causal census is removed. Native lifecycle and writer
history readers remain; terminal rows or missing trackers never prove cleanup. Native profile/workflow,
roster/name/settings/skill/policy/cleanup writers reserve affected IDs and
membership, keeping their original synchronization and journals without a move-hold
check. The nightly disk sweeper retains its separate native hold gate.
Strict bounded version1 producer/writer audits append in existing audit_log;
earlier uncertainty survives later clean outcomes. No extra table, permission
or auth change. The online move/reset/publication service is removed;
Shared C3 admission and native writer ownership remain.
All behavior/migration/recovery remains UNEXECUTED; integration SKIPPED24342,
Python units RETIRED, no new cases/fixtures or activation/live-operation authority.

C3 schedule preparation/spec/execution uses the SAME pinned runtime SID;
provider resume identity remains separate. Native caught materialization,
integrity/package/repository failures retain sticky failed_cleanup after source
terminalization; normal return is not cleanup proof. Agent custom-skill identity
admission precedes reservations. Authority/profile sync/async intervals expose
the same native disposition to explicit pre-effect validators, including stale
rename/prompt revisions and roster/profile fallback paths. Naming refresh must
complete its finite native transaction; caught reconciliation/publication/clone
failures retain uncertainty even on a normal return. An unfenced interval or an
HTTP status never certifies absence of effects. Exact validation exceptions may
settle only after native rollback and terminal reconciliation finish. Scratch
cleanup uses no-follow lstat: only ENOENT establishes literal absence; surviving
entries (including dangling symlinks), inspection errors and prior uncertainty
remain blockers, with actual cleanup causes retained in logs/exception notes.
Cancellation, partial files/packages, failed rollback or uncertain compensation
stay unknown. Existing unknown history is immutable; there is no clear writer.
Retry initialization explicitly freezes EMPTY as well as nonempty schedules;
missing legacy facts preserve history but cannot grant new retries or automatic
ambiguous reentry. These are source corrections only; behavior UNEXECUTED,
integration INCLUDING callback SKIPPED24342.

Behavior/recovery remains UNEXECUTED; source/static acceptance is separate.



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


**Retained artifact foundation A — THR139 seq480/477, ROOT TASK10693.**
`runtime/workflows/artifacts.py` supplies a pure frozen `ArtifactRevision`:
org namespace + workflow instance + stable output slot (`output` for the current
single-output document family), stored submission ID, positive strict-integer
revision, explicit document/code-change subject, and authenticated provenance
references/snapshots. Output descriptions and submission IDs are not stable
artifact identity. Source task/session, genuine optional INTEGER result link,
author/contributor records and pinned template/context/binding/authorization
references remain caller-owned evidence; an active author gets no invented
result and a human reviewer gets no invented task.

Document projections verify exact UTF8 bytes (1..1048576) and raw SHA256.
Submission integrity and both human/agent receipt subject checks consume this
projection. Existing `review_scope`/`review_brief` wrappers select the document
compatibility adapter: exact historical scope, purpose, brief (including its
historical later-receipts sentence), bytes, IDs, digest preimages and proof formats
stay unchanged. Selected recipient/grant checks still precede private decode;
after-wait/current-authority writer checks, contributor independence and genuine
callback/Boolean-quiescence proof stay in existing owners. The pure module has
no store/schema/graph import, I/O, registry or recursive validation.

Closed canonical `workflow-code-change@1` descriptors require kind code-change,
repository `{id}` (opaque binding Token), object_format sha1/sha256, full lowercase
40/64-character head, comparison null or `{base}` in that format, and navigation
`{branch,pr_url}` with nullable bounded UTF8 text (1..256/1..2048 bytes). All keys
are required; unknown/duplicate keys, symbolic/short OIDs and malformed types
refuse. Canonical descriptor bytes use the same 1MiB limit. Repository/algorithm/
head/base define the immutable object subject; descriptor SHA256 additionally
pins the navigation snapshot. No path/URL resolution, content sniffing, fetch,
checkout, execution or access grant follows from parsing. A syntactically valid
absent object can parse; no repository reader is mounted in A.

Product-design and the differently named one-human proposal use the same document
projection with template-defined roles/outcomes; code-change shares the identity
model as representation only. B1 adds the matched document admission described
above; B2 still owns actual authorized immutable repository resolution.
C still owns r2 producers/fresh requests/sign-offs, reassignment/recovery and
mounted UI/CLI. H revision1/unique-intent constraints and old @1/@2/@3 pins/history
remain intact. Seq493 approves the seq475 reviewer-stage source adapter and native denial
described above. Founder465 two-template public scratch/revision acceptance
and real Founder UI Request changes/Sign off remain UNOBSERVED. Ordered development/
review/QA, CI and guarded merge adapters/general coding/fork-join remain Phase2.
A is source-only delivery, not behavioral acceptance: behavior/proof campaigns
UNEXECUTED / FOUNDER-WAIVED139429/430; integration SKIPPED24342; Python units RETIRED.
Full independent review, scoped QA and exact-head lint renew before manager merge.


**U3b(d) human public write and selected signed read — same THR139 authority.**
Removed in P1b: POST `/api/v1/orgs/{slug}/workflows/reviews/human-receipts` formerly mounted the
now-removed `admit_human` guarded writer through the server-derived Founder-bearer
principal. The retained closed HumanReviewCommand selects one request; no query
proof, body actor, task/session/result or agent lane is accepted. HTTP200 returns
the original immutable receipt on an exact actor/key/full-payload retry;
changed payload conflicts409. Peers/findings and all-current collection remain
owned by the existing writer. Generic pinned kinds/outcomes/recipients and complete
contributor independence govern. The explicit `workflow-review-receipt@1` response
contains only receipt/request/submission identity and digests, generation,
outcome, original timestamp and that recipient's findings encoding/digest.
Private proof, admission/pins, unrelated inputs, peer findings and credentials
are excluded.

Existing request GET admits pending and genuine signed rows with the SAME
selected human or actual CURRENT reviewer-session predicates. Current grant
selection still precedes private H storage; binding leases, authority writer,
after-wait rechecks and full receipt/graph validation remain. Historical proof
never keeps an expired session or grants owner access. Response status is the
real request row: pending/signed=false/pending=true/receipt=null, or approved or
changes_requested/signed=true/pending=false/receipt=the safe projection. Stored
scope/brief bytes, including the historical unsigned-purpose literal, are unchanged.
Server served models/OpenAPI, CLI and shared TS agree. Reviewer staging/native denial are described above; direct-submit
remains deferred and client.ts is unchanged. No owner-resolution/revision/reassignment writer or new
owner-read audience. Behavioral/proof results are UNEXECUTED/FOUNDER-WAIVED429/430;
root-owned real two-template public smoke465 remains required before invitation.
The draft stays dependency-incomplete/unaccepted/unmerged pending manager assessment,
full cumulative independent review, honest same-head QA and guarded merge.

> Test-policy update (THR-291 seq40): former Python unit tests and unit-only
> fixtures referenced in historical implementation evidence below are retired.
> Product contracts are unchanged; replacement E2E is PENDING. See
> [coverage gaps](../operations/python-test-reset.md) and [current lanes](../operations/local-ci.md).

## Current name context in task prompts

TASK10385 binds a presentation-only current metadata reader from OrgState to
Orchestrator. The task role builder renders Name · ID for members selected by
existing `_list_candidate_agents` IDs; it never substitutes labels into delegation,
chains, fanout, reviewer rules or callback examples. The outer task wrapper
refreshes self/founder context on every construction, including leaf/self-only
and resumed work. Its outer agent, task/session/provider IDs remain canonical.

Task role and outer wrapper are separate bounded metadata reads. All labels in
each rendering share that read; no file/DB lookup per label or persisted snapshot
is added. Founder is separate human context, never a roster agent. Missing naming
metadata produces honest ID-only context with no writes, reconciliation or
launch gate. Prompt wording states current-name human addressing and ID-only
automation; remembered names do not override fresh resumed-turn context.

Full/resumed thread, full fallback and fresh full-context nudge plus dream/wake/schedule
production callers supply fresh context under the same rule. IDs retain authority,
role checks, durable queue membership and callback/failure ordering. Scenario8
renders shipping builders and scenario9 checks bindings. Source-pinned maker
E2E receipts do not establish real provider-resume launches or independent
acceptance. UI/type source is published; final independent whole-candidate
review/QA/checks and guarded merge remain required.
See the [current naming contract](../specs/2026-10-09-identity-names-core.md).

## Naming v1 core, API and routing source

Naming install alone uses N-SAC-1 transaction-time structural admission over the
selected org DB, actual task/audit dependencies, closed naming interactions and
unchanged complete workflow/Pause/move validators. Global workflow/legacy
references retain their strict contract; naming readiness grants no authority.
Reads and ordinary non-install refreshes never invoke admission or install names.

Org identity names use the same outer coroutine gate as supported roster and
consumer writes, with profile-before-publication ordering preserved. The thread
RLock is distinct and cannot serialize yielding coroutine writers. Naming helpers
capture twice outside short leases and project after real terminal compensation;
pure rename never calls canonical_change. IDs continue to own session bindings,
automated decisions, team membership and canonical definition filenames.

The bounded API delegates operator rename to that same CAS/gate/audit service;
it adds no canonical generation/publication, receipt or authority/profile
algorithm. Raw task/session/agent/composer/speaker/thread/invocation binding-key
presence (including null/partial/malformed) is denied before strict body decoding.
Read resolution preserves lifecycle and current team/thread context predicates
and returns typed founder-human/former diagnostics; it is never an authorization
or reservation. Subsequent action owners revalidate canonical eligibility. No
label becomes a session principal, automated target, team participant or executor.
Current and resumed prompt rosters are implemented by the presentation-only
reader described above.


Current routing source resolves names/IDs case-insensitively with the unchanged
@token grammar. Former inputs refuse409 with current_name before thread creation,
stale closure, callback settlement or application attachment finalization. A
lookup grants no reservation; action boundaries revalidate. Actors/proofs remain
ID-only. Current-founder-only messages suppress new broadcast/cohort wakes, retain
full-recipient obligations and enqueue prior catch-up separately. Founder remains
human inbox only. Restart uses durable IDs/ranges/tokens/exchange/deferral rows;
no historical body reclassification or schema addition occurs. Filesystem capture
precedes the RLock and multipart reads precede final no-await admission/write.
Unavailable naming keeps actual ID behavior; non-ID addresses refuse503.

THR293seq34/35 requires twelve readable E2E scenarios. Core/API/routing,
CLI/prompt and UI/type source are present in the combined candidate. The existing
routing bodies and CLI assertions remain reusable E2E material; shipping-page
MSW assertions cover frontend portions of scenarios2/3/4/5/8/10, without daemon/DB
proof. Exact execution results and remaining obligations live in the maker
handoff. Python units/collection/duration are RETIRED under THR-291 seq40 and
general integration is SKIPPED THR243seq42, never PASS. Focused naming E2E requires
a supported disposable GitHub runner or Mac Linux guest with finite commands,
resources, output, deadline and actual cleanup. Independent full review,
behavioral QA, applicable checks, normal publication and guarded merge remain.


[Current contract](../specs/2026-10-09-identity-names-core.md).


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
Direct-submit remains deferred; reviewer staging/native denial are described above. Genuine
receipts/joins are the dependency-incomplete U3b checkpoint; revisions/reassignment/
recovery, mounted operator UI and operator acceptance remain later units. Full independent review, honest same-head QA,
unconditional exact-head Source Boundary Lint and Web Lint (Node 24), and
manager guarded merge remain required under THR291 seq69. Actual CLI callback
sources and isolation fences remain retained; execution is not a merge check.
Manager-owned bounded two-template public smoke must precede Founder invitation.
No live migration/enable/assignment/deploy/restart follows.

**G submission storage (historical THR139 seq395).**
The F/E→G workflow migration command and primitive are retired under THR-336
cleanup B. Existing storage keeps its installed layout and requires a compatible
reader. Fresh creation uses the current final schema; it never upgrades a retained
file. Independent complete references and generic byte/hash/FK integrity remain.

No existing-org workflow upgrade command remains in this release. Retained
submission/result identity and independent compatible-reader checks remain.
U3a(b) internal submission/review/link producers are staged in the stacked draft.
Genuine receipts/joins/finalization, later U3-U6 units and
independent operator acceptance, including real Founder UI actions, remain pending. This implementation work does not authorize live migration,
enablement, deployment or a Phase1-completion claim.


## Founder-managed Default (THR296)


Task-completion prompt wording follows the task owner: a worker-owned root may
finish, self-delegate or escalate within its server-authorized contract. An
attempted non-root founder escalation fails the child and wakes its parent.
Manager-only operations retain their restrictions; the canonical start-task skill owns the
payload guidance. Delegated leaves still omit decisions and callback identity
and final-action ordering remain unchanged.

The offline roster utility was retired; moving agents between teams is no longer supported.

Attachment and executable authority are distinct. An exactly registered legacy pending
bootstrap manager can attach without a current manager grant; owner admission and
workflow capture still require [offline promotion](../operations/legacy-agent-promotion.md)
and ordinary startup publication of the active roster. Active/
pending duplicate identities or mismatched pending manager role/team refuse.

Founder-managed teams use a human principal without an executable manager.
Explicit active worker owners may run ordinary roots and self-decompose; they
have no peer/fanout, manager administration, policy or template authority.
Missing owners for a human team are refused before persistence. Malformed active
definitions after attachment produce the existing unknown_owner admission refusal
before task/attachment allocation. Delegated
outcomes use a valid persisted executable parent owner, with unknown_manager
for invalid ancestry. Null verdict uses the native implicit mapping; blank and
custom strings remain exact. This audit is an agent outcome, never human approval.
Selected human failed-leaf recovery is result-scoped and conservatively refuses
foreign/multiple/unreadable history. Separate evidence, chain, fanout, FAILED,
review and marker commits remain separate; history and review precede marker.
Retained loop retries wait 50ms outside locks without a retry cap. Busy/pending
is not settlement; parent handoff follows genuine owned cleanup. A native drain
exception or cancellation retains the exceptional operation, phase and captured
jobs. Same-process same-result reentry returns `recovery_required` without new
settlement, parent handoff or success-only bookkeeping; FAILED job rows do not
prove cleanup. Pending callers join the original owner. Shutdown preserves
accepted/consumed residue for existing next-start recovery. Healthy finished
same-result reentry checks current ownership/history again; cancellation or a
replacement binding cannot receive a cached done disposition.

## Conventions

- Type hints on all function signatures.
- `from __future__ import annotations` in every source file.
- Pydantic v2 for structured data.
- `StrEnum` for enumerations.
- Agent names are plain strings; agents are discovered dynamically from `<runtime>/orgs/<slug>/org/agents/*.md`.
- Tests should cover business logic such as escalation rules and audit-log shape.

`README.md` is for end users. `CLAUDE.md` is for repo-wide agent instructions. Implementation and behavior tests own runtime rules. These guides explain them; `docs/specs/` retains design history.

When starting a feature, read the relevant design doc first and follow existing patterns in `runtime/orchestrator/`.


## Independent nightly disk sweep (THR307)

THR307 seq337 step 3 ownership reads use a new read-only transaction at every
existing admission boundary. Task and active-job ancestry use the existing task
primary-key index; all job statuses (including unknown/NULL) are enumerated through
the existing status index before unfinished rows are fetched in original rowid
order. Finished orphan jobs still skip lineage. Workspace evidence, terminal
owner/root and native writer/hold checks keep their meanings. After discovery,
one read transaction inventories org tasks and job states for final KEEP answers
only; a failed observation stays kept even if it later heals. The same evaluator
preserves refusal priority. Successful inventory answers are discarded: every
existing delete, repair and retry admission opens an independent current read,
including after slow work. Transaction-local task/job rows are never reused as
delete authority. Discovery retains its once-per-clone topology inventory for
KEEP decisions only. In existing candidate order after ownership refusals, a
no-follow root-directory stat first keeps a root whose mtime or ctime is within
the existing hour. This observation is final even if the timestamp heals; an
old root supplies no clearance and still requires every recursive age/tree and
fresh delete check. Previously observed local/shared uncertainty keeps precedence.
The earlier recent keep can take precedence over guard/dirt not yet inspected;
it is a located keep under the unchanged coverage definition. Subsequent guard,
known mapping/lock/branch and dirty-status refusals are final for the night, even
after healing. Own directory identities and reciprocal pointer signatures are
revalidated no-follow before status; unsafe changed locations hold the clone. A clean
status or successful mapping check is discarded. Kept items perform no later
admission; deletion still repeats fresh candidate registration, ownership and
tree gates. There is no schema, index or classification change. Seq361 narrows
registration scope as below. There is no two-pass ordering without real-night data.

Founder THR307 seq361 approving seq359 item 1 adds the one-time operator
backlog entry `happyranch disk-sweep manual-backlog`. It sends one founder-bearer
POST to `/api/v1/runtime/disk-sweep/manual-backlog` and waits for the run inside
the daemon. There is no new credential or agent authority. The daemon uses the
same `native_writer(org.db, publisher='disk_sweep')` reservations,
`DeferredTeamMove` handling, `sweep()` and `run_worker`, per-candidate gates,
15-second Git limits, publication-before-effect and deadline SIGKILL/reap.
`MANUAL_BACKLOG_BUDGET_SECONDS=7200` covers admission, all orgs and effects;
`BUDGET_SECONDS=1800` and the existing machine-local 03:00 schedule are unchanged.

Before any reservation or worker effect, the manual run refuses if its local
interval `[now, now + 7200s + 120s margin]` intersects 03:00–03:30, including a
start before 03:00 whose budget would cross it. It uses the same machine-local
clock as `next_night` (Asia/Shanghai on the operator host). An in-process slot
also refuses concurrent scheduled/manual deletion; at most one manual run can
be in flight. These checks add no retry, catch-up, repair or eligibility rule.
The same `_scheduled_admission` validator reads the daemon-global `stop.json`:
only genuinely absent or exact Boolean false permits deletion; true, invalid,
unreadable or unsafe control refuses. The initial report must publish before
native reservations; missing/unsafe report parents refuse without deletion.
Only the existing dry-run preview can create missing report parents.

Reports use `<daemon_home>/disk-sweep/manual-backlog-<ns>.json`, carry
`trigger=manual_backlog`, `scheduled_date=null` and `budget_seconds=7200` at
initial publication, worker checkpoints and closure, and record refusal causes.
Existing empty-task/daemon `disk_sweep_summary` audits carry the same manual
trigger. These reports/audits never advance `last-scheduled.json`, satisfy a
prior-night check, suppress a night notice or make `night.complete` true. A
successful manual deletion can have `outcome=complete` while its scheduled-night
record remains incomplete. Scheduled night completeness semantics are unchanged.
The CLI submits once with a 7320-second transport timeout; lost transport is
unknown, never automatic retry authority. The daemon keeps supervision in its
request, including cancellation stop/reap. Inspect its report/audits after loss.
The standalone `--dry-run --runtime-root` preview remains unchanged, including
with true/invalid stop control. This entry grants no agent permission to run
live deletion, deploy or restart; the approved one-time live run belongs to the
operator after release.

Founder THR307 seq361 approving seq359 item 2 narrows the fresh worktree
registration proof. Discovery still performs its complete once-per-clone proof:
three literal no-follow admin censuses, full Git-list reconciliation, residue and
arrival classification, and every recorded path/ancestor identity. The own
admin entry identity already recorded there pins later checks. No discovery
census, metadata shape, classification or discovery-time unsafe-peer hold changes.

Each candidate admission gate, pre-remove check, permission-repair/retry check and
post-removal confirmation re-observes only that candidate's admin entry, metadata,
reciprocal `.git` pointer and folder. Literal own pointer ancestors, primary common
directory, admin container and own entry/folder identities stay bound to discovery.
Own metadata is checked no-follow for unsafe types, hardlinks, changed signatures,
valid gitdir/commondir/HEAD and exact reciprocal mapping. A single fresh
`git worktree list --porcelain -z` per check must contain exactly one own row with
unchanged HEAD/branch and no lock/prunable flag. A missing/duplicated own row or
lost/redirected own mapping still holds the clone. Ordinary attributed own metadata
changes retain the candidate; discovery's local/shared refusal latches remain.
Successful discovery answers never authorize a delete. Discovery defines the
fixed coverage window: damage to a candidate's own metadata after discovery
retains that candidate with a blocking reason naming its exact metadata path
and native cause, and keeps coverage incomplete naming that candidate. Paths
that add no retained discovery scope, including the C21 `git_failed` rows,
leave discovery complete. A late ordinary own-leaf read error latched in
`retained` can still add a discovery scope at the checkpoint and make discovery
partial, as in C21 `self_final_to_remove`. Post-removal confirmation does not
re-scan peers; a peer's later own check follows the same distinction.
Independently proven healthy peers can still progress; a refusal before any
effect adds no partial/unknown effect.

At each of these boundaries exactly one additional shallow shared observation
lstats the primary `.git` and `.git/worktrees` no-follow, pins their discovery
identities, real-directory types and device, and enumerates only the container's
entry names with no-follow lstat. Symlink/special/non-directory entries, changed
shared identities/types/devices, or a new non-TASK entry name hold the clone.
New TASK-named entries are retained as deferred arrivals at their observed admin
locations; their names grant no worktree location or deletion authority. There
are no peer content reads or recursion in this observation. Its duration is
charged to existing `durations_seconds.shared_registration` and its lstat work
to `entries_walked`, at org and clone scope. Existing census/topology counters
continue to count full discovery only.

The manager's TASK-16422 ruling on seq361 removes the post-discovery unrelated
peer-internal veto: a symlink or unreadable auxiliary object inside a peer's
previously registered admin directory no longer holds this candidate. That peer
remains subject to its own ownership, registration and recursive safety gates.
An unsafe peer already present at discovery still holds the clone. Unrelated
peer pointer-ancestor changes and omitted peer Git rows likewise do not replace
the candidate's own proof; fresh literal overlap and nested-worktree vetoes stay.

Git's listed literal paths are also compared for overlap with the candidate. This
cheap peer-level check is necessary to catch a new registration at a literal
ancestor or descendant; only the shallow shared observation enumerates peer names. A newly
listed ancestor holds the clone; descendants retain their containing tree,
including a listed path whose pointer is now absent. Discovery's complete linked
and residue paths still protect containing trees. Both recursive admission
snapshots keep the unconditional PR1231 rule4-prime `possible_nested_worktree`
check. Unrelated agent worktree additions no longer veto this candidate or become
new deletion authority. Arrivals observed during discovery retain its existing
classification; later TASK-named arrivals are deferred outside the fixed candidate
inventory. A new unrelated non-TASK admin name holds the clone. The shallow
observation does not enumerate unrelated conventional worktree folders: a newly
created unregistered peer folder is outside this observation and stays untouched.

After each local registration proof, the fresh recursive tree snapshot must still
equal the admitted tree before the existing current ownership/native-writer/hold
transaction and effect. Task and structural root must be ended, no active job may
remain, Git status must be clean, and HEAD commits must be reachable from a kept
branch/remote. Recursive age, no-follow/link/special-object and same-filesystem/
mount checks remain. There is still only non-force Git removal and the single
existing permission repair/retry; branches are never deleted. Expired/killed
removal is not retried and its published in-flight intent remains an unknown
partial effect, with no removal credit.

Post-removal proof requires the own folder and admin entry absent and the own Git
row gone. A named branch must resolve to its admitted commit; detached worktrees
have no named branch to resolve. Git may remove the empty admin container only
when discovery's remaining entry set was this candidate alone. The inventory is
reduced by only this candidate after all confirmations succeed; peers' saved
identities remain pinned for their own later checks. Failed confirmation remains
partial/unknown. These are sampled observations, not a racing-rename fence.
There is no repair/prune/housekeeping authority, new classification, timer/budget,
stop-file, report or audit-key change. Existing `censuses`/`topology_reads` count
full discovery proofs only; own/shared checks appear in existing Git/entry/duration counters.

Worker report publication batches up to 32 nonmutating checkpoint requests.
The initial report, first initialized org state, outer run boundaries, every org
exit/error/expiry and each removal intent still flush through the unchanged
exclusive-pending, no-follow,
descriptor-relative atomic writer. Intent is published before fresh destructive
admission; publication refusal prevents that deletion. A crash may leave older
keep progress, never a completed-night claim or a confirmed unpublished effect.
The parent still must prove stop/reap and publish closure before night.complete.

THR307 seq337 package step 2 uses the review revision 3 coverage definition.
The authoritative classification table is `_CLASSIFICATION` in `disk_sweeper.py`.
Candidate-own missing, cyclic or malformed task ancestry retains that candidate
only; unknown job status or active-job ancestry still holds the whole org.
A uniquely recorded missing worktree folder is retained locally only after the
full existing no-follow census/pointer/ancestor proof; its recorded location
protects containing candidates and it is never repaired. Unknown-location admin
residue ALWAYS prevents a complete night. Located inspected keeps and proven
listed TASK arrivals can satisfy coverage; unknown discovery/shared holds,
unreached/in-flight/partial effects, operational errors or an unpublished report
cannot. Positively classified ordinary non-clone folders are listed exclusions;
a configured clone with missing `.git` or unsafe/unavailable evidence stays unknown.
The empty-scope Git prune is removed; seq361 narrows registration proof as above.
JSON and matching org audits carry `coverage`, `night`, policy, inventory windows,
exclusions and deferred arrivals. Worker-only JSON is unproven until the parent
records stop/reap and a successful worker return code within the original budget;
the prior-night check also requires matching summary audits for loaded orgs.
Interrupted-removal intents and bounded prior
report provenance are reporting only, never authority to finish, repair or retry.
At startup and before each existing night, the daemon records the previous
expected missing/incomplete night once per loaded org in existing audit rows
(empty task id, `daemon`, action `disk_sweep_night_notice`) and the daemon log.
This is a record, not delivery to the founder; delivery awaits the founder's
choice. A daemon that stays down cannot record. A suspended stop-file night is
not complete, with explicit reason `scheduled_suspension`. There is no new timer,
catch-up, retry or marker reset. See the maintained nightly sweeper spec's
“Coverage and classification” section for fields, limits and assumptions.

THR307 seq337 package step 1 adds observation-only candidate `measurement`,
org/clone `measurements`, run/org `stop_cause` and bounded once-per-run retained
report history. A report-count or aggregate-byte boundary preserves validated
dates and exposes `measurement_history.status=bounded_window`, `reports` and
`bytes_read`; `kept_since` is the earliest recorded retained date in the window
actually read, including safe carried dates, not an exhaustive-history claim.
Invalid/unsafe or individually oversized reports still expose unavailable
history and discard partial dates. The existing loader-code `revision`,
report/audit keys and empty-task/daemon envelope keep their meanings; the audit
retains the same org projection. No extra candidate observation or
measurement-only publication is added. Kept size is `unknown` without an existing
complete snapshot; interrupted effects after the last checkpoint remain unknown.
See the maintained nightly
sweeper spec, “Measurement-only additions”, for exact counter/history bounds,
write-confirmation lag and measurement-failure behavior. This grants no cleanup
or configuration authority.

One daemon-wide operator control is `<daemon_home>/disk-sweep/stop.json`.
Its only supported content is a JSON object containing exactly `stop` with a
real Boolean: `{"stop":true}` suspends scheduled deletion for all orgs;
`{"stop":false}` or a genuinely absent literal file permits the default policy.
The control is read afresh once per regular scheduled attempt, after the normal
same-night reservation and before native writer reservation or worker launch,
inside the shared1800s budget. Invalid/unreadable/oversized/truncated/changed
content, wrong/extra/duplicate keys or types, invalid UTF8, symlinks (including
dangling links or aliased parents), hardlinks, directories and special files
visibly suspend. Only final-file ENOENT means absent; other I/O failures suspend.
Malformed control does not prevent daemon/org startup. Operators alone write or
remove this local file; there is no per-org override, setting/API or new schedule.
Suspension logs its cause and, when publication is safe, writes `outcome:
suspended` with daemon-scoped `scheduled_admission` (`path,state,reason` and an
error when invalid) in the existing summary/audit payload. All orgs remain
unreached, with no worker/PID, reaping, removal-byte or successful-sweep claim.
The existing audit empty-task/daemon envelope and org ordering remain. Marker
and report reads/writes traverse literal no-follow parents; publication uses a
new exclusive pending inode and descriptor-relative replacement. A missing or
aliased parent, aliased/hardlinked/special final metadata or existing pending
entry refuses without writing through that path. Scheduled work never creates
a missing control parent. Refusal is visible through the existing daemon log;
a summary or org audit may be unavailable and must not be claimed as persisted.
Only manual preview can create missing report parents, with no-follow traversal.
After the single stop observation, the actual initial date summary is published
before any native writer reservation. Allowed admission initially records
`incomplete`, empty org results and all orgs unreached, without a finished/PID or
mutation claim. Unsafe date-summary or pending metadata therefore refuses with
zero reservations or worker effects. Later checkpoint/publication failures after
genuine reservation retain native uncertainty; this initial observation is not
a fence against subsequent filesystem changes.
These are filesystem observations, not a racing-rename fence or hard real-time
certification. Publication failure never permits deletion. Manual `--dry-run` remains usable and nonmutating with
true, invalid or absent control; it may write its existing reports/audits.
Removing/fixing the file affects the NEXT existing scheduled attempt only:
no same-night catchup/retry or marker reset. This is a run-admission boundary;
writing stop does not cancel an already launched worker or promise a hard
real-time stop. Existing deletion/ownership/age/containment gates still apply.

Founder THR307seq134/136 makes scheduled deletion effective for EVERY normally
admitted org, including missing config, legacy off/dry_run/on and newly admitted
orgs. The obsolete `disk_sweep` key is ignored regardless of shape/value; there is
no per-org opt-out or replacement setting. Unrelated config validation remains.
Reports carry actual `mode` (scheduled on, explicit preview dry_run), config digest
and no `configured_mode`. Explicit manual preview inventories even legacy off.
This is independent of `workspace_cleanup` and its unchanged legacy settings.
Machine-local03:00 (not org timezone), next future occurrence only, sequential org order and one1800s monotonic
batch budget. No cursor/rotation or candidate count cap. Unknown eligibility and
unreached scope retain; the owned worker process group is stopped on deadline or
shutdown. `output/` and durable scratch manifest/lock siblings stay excluded.

The owner must be completed, failed, cancelled or superseded. Normally its
structural root must also have ended and have no unfinished lineage job.
Only [Phase1 task directories](../specs/2026-10-15-nightly-disk-sweeper.md#phase1-task-temporary-roots)
may qualify under an open root (THR-407 seq68 item 2). The owner's recorded
completion must be timezone-aware and at least six hours old. Unfinished
owner jobs still veto removal. So does any unfinished job in the org whose
script or working directory contains the literal task ID, ignoring ASCII case.
No left delimiter is required and only a following ASCII digit extends the ID.
Live briefs naming the scratch path also veto removal across the org, ignoring
ASCII case in `task-tmp/<TASK-ID>`.
Completed, failed and rejected jobs skip lineage lookup. Unknown job status
or unresolved active lineage retains.
Recursive mtime+ctime age of at least one hour and no-follow/same-filesystem containment
apply to both phases. Git additionally requires owned registration,
clean/nonignored-untracked status and HEAD reachability through retained local
branches/remotes; branches remain, ignored contents are disposable. Git removal
is nonforce, with at most one fully refreshed contained repair/retry. Dry run
never chmods/removes/prunes. At discovery, before trusting Git exit0, a complete
no-follow linked-admin census reconciles entries, metadata pointers and worktree backlinks
with Git output and literal task roots. Founder THR307seq235 approving234 permits
ordinary local index/HEAD/auxiliary read/change errors to retain exactly their
proven registration, with its metadata path/native cause, while independently
validated same-repository peers progress. At discovery, complete literal names,
fresh identities, canonical unique reciprocal mappings and containment must first
be proven BEFORE Git. Missing mapping/enumeration/entry, alias/hardlink/special
metadata, conflict, unknown descendant location or unexplained output discrepancies retain the shared
repository scope. All proven paths, including locally uncertain ignored/detached/
non-task descendants, protect containing trees. Local retention is latched for the
attempt, never clearance; lost attribution widens refusal. Fresh topology/pointers,
containment and own metadata govern every admission and final remove/repair/retry/
confirmation; ordinary sibling auxiliary churn does not poison own admission.
Local unknowns observed at discovery keep discovery partial with exact scoped causes,
known-only counts and null uncertain allocation/physical freed space. Earlier effects remain honest:
confirmed root/admin/registration absence permits credit despite a sibling-local
error; shared confirmation uncertainty preserves effects without unverified credit.
A genuinely absent admin
with primary-only inventory and no task roots remains valid. Partial discovery
and uncertain Git-prune scope prohibit prune.

Manual dry run: `python -m runtime.daemon.disk_sweeper --dry-run --runtime-root
/absolute/runtime` (one command). JSON is in `<daemon_home>/disk-sweep/`; existing
org audit action is `disk_sweep_summary`. Allocation is inode-deduped and successful
removal-attributed; retained/partial/unreached bytes and physical freed space stay
unknown, whole-disk percent is context only. Below20% is flagged in audit/JSON;
no new notification interface. Founder THR307 seq117 removes all OS-process
eligibility inspection from this nightly sweeper, including process namespace,
cwd/root/exe/fd/environment and the former four-name/zombie policy. Top-level
JSON and org/audit `process_scope` state that process usage is not checked;
`process_exemptions` remains an unused empty compatibility field. This claims
neither process absence nor executable authentication. Filesystem mount boundaries
still retain via `/proc/self/mountinfo` on Linux and validated native
getmntinfo/statfs evidence on Darwin; unavailable or malformed mount evidence
retains. See the [maintained disk-sweeper contract](../specs/2026-10-15-nightly-disk-sweeper.md)
for Darwin's no-leaf-open signature checks and accepted observation/race limits.
Other owners' legacy/root-terminal process gates are unchanged. Ended tasks/root
status does not prove OS-process quiescence.


See the [full current contract](../specs/2026-10-15-nightly-disk-sweeper.md)
for evidence semantics, limitations, finite disposable verification and staged
operational acceptance. Root TASK12353 owns reviewed delivery and normal rollout,
serving verification and seven actual scheduled on-night receipts. Founder
seq134/136 already authorizes all-org activation after delivery; no additional
activation decision is required. Source publication alone does not change loaded
code. Original TASK11742/JOB4898 recovery and root11948/PR1128 retain their separate
ownership/evidence. Seven legacy agent sessions remain until seven actual approved
on-night observations and a separately approved cutover; no manual cleanup fallback.

## Workspace Cleanup Configuration

`OrgConfig` parses `workspace_cleanup.enabled` as the existing scheduler switch:
it is boolean and defaults to `true`. The enabled scheduler evaluates the daily
local 03:30 occurrence in the org timezone (existing occurrences delimit half-open
windows compared as UTC instants; a nonexistent spring-forward wall time is skipped
and an ambiguous fall-back wall time takes the first `fold=0` instance). It suppresses
when any marker exists at/after the current boundary (including legacy weekly rows) or
any prior marker is unfinished, and it applies no rolling cooldown. Its separate
`workspace_cleanup.reclamation_actions_enabled` key is also strictly boolean,
defaults to `false`, and gates the bounded pre-agent reclamation hook. A true
value does not bypass the hook's registered-owner guard, fresh owner, provenance,
deadline, or consumer admissions. The hook acts only on a third-or-later cleanup
ordinal whose scheduler-created preclaim owner is assigned to a registered
in-memory `TeamsRegistry` agent and reconciles to the invocation's initial
successful `0 -> 1` claim (the first two runs stay report-only); disabling the
key affects later admissions only and cannot revoke an already admitted call.

Scratch evidence and coverage use Linux procfs or the shared Darwin native leaf
and kernel boot-session UUID. The scratch population remains all PIDs, unlike
the same-user worktree scanner. Denied or incomplete evidence retains with null
counts; public negative region coverage remains unestablished. Coverage keeps
its no-follow/device/manifest and two-pass coherence gates. Teardown and daily
scratch reports remain report-only. This routing does not enable the pre-agent
hook or change its ordinal, claim, owner, ledger or deadline checks.

Routine scheduled and exact-marker manual cleanup reports remain durable on the
existing agent page via ordinary completion/results (THR-259 seq418). The scheduler
admits a clean-root task without report-thread configuration, lookup, ID allocation
or composite creation. Task ID allocation, composition and ordinary insertion stay
synchronous under `org.db_lock` after awaited measurement; enqueue follows successful
insertion. Complete marker history, ordinals, cadence and deduplication are unchanged.
There is no routine thread posting/reuse obligation. Preserve all historical threads,
messages, associations, results and audits, explicit founder-requested coordination,
truthful anomalies/partial failures/unknown bytes/independent verification gaps and
the current-session final `happyranch report-completion` callback. Exact manual
first-line display eligibility (alone/LF/CRLF) neither creates trigger audits nor
changes daemon count or action authority. Runtime and canonical bundled-skill
rollout require separately authorized deployment after merge.

Cleanup activity uses three nonunique indexes installed with `IF NOT EXISTS`
after legacy columns exist: tasks(assigned_agent,created_at DESC,id DESC),
audit_log(task_id,agent) where action='workspace_cleanup_triggered', and
task_results(task_id,agent,id DESC). Existing definitions are not validated;
reader SQL, history and cleanup authority are unchanged. Breaker listing/mint
use sequential `await asyncio.to_thread` calls and the original DB RLock, also
used by close. Removal can log a sweep error; cancellation can leave a worker
running and a committed pending token for later attached-tick recovery. No
org lifetime lock, worker drain or new shutdown guarantee is added.

The daily trigger and manual dispatch share the ONE `workspace-cleanup` TASK
system contract (`requires_repo=false`; source
`runtime/skills/bundled/workspace-cleanup/SKILL.md`). Manual dispatch requires
the exact first line `HAPPYRANCH SYSTEM WORKSPACE CLEANUP RUN (manual-dispatch)`;
an unmarked manual request is inventory-only. The bundled read-only
`scripts/check_path_use.py` returns only `clear_observation`, `blocked`, or
`unknown`. Daily and manual cleanup require fresh
[owner-idle proof](contracts/jobs-and-cleanup.md#workspace-cleanup-owner-activity)
even for clear scans. THR-407 seq107 allows inconclusive scans only with that
proof. Positive use vetoes. A fixed login/session daemon qualifies only by exact
readable process name AND exact bounded cgroup role (THR-259 seq185) and is
deliberately uninspected. Any other unreadable same-user process is `unknown`.
Root is outside the scan. This is a
snapshot with disclosed later-opener/data-loss residual, not proof of OS-wide
absence.

The current-use scanner treats a parseable leader `Z` as evidence for that task
only. It independently enumerates the bounded group frontier before requiring
leader namespaces or references. Repeated PID/TID, Tgid, starttime and complete
UID identity with repeated `Z` may omit only that task's dead references; live
workers still require their own `cwd`, `root`, `exe`, `maps`, private fd table,
mount/user namespaces and path resolution through their own proc root. Missing
worker census after leader exit remains `unknown`; `Threads: 1`, a controller's
TIDs or a guessed singleton never substitute for a complete census. Canonical
positive ASCII TIDs, uniqueness, actual group membership and unique complete
Pid/Tgid/Uid/State status fields are required. Malformed identities, reuse or
credential changes refuse; ordinary live R/S transitions alone are not reuse.
Thread membership/count observations converge within the existing pass cap
and shared deadline, reserving final census and identity/view checks. Known
positive use remains `blocked` even with incomplete evidence. Public result,
coverage and row schemas, scan/Bounds compatibility and exits 0/3/2 are retained.

For receipts from this revised source, `scanned` counts distinct admitted
non-exempt group leaders; `exited` counts distinct confirmed terminal task
identities (Tgid,TID,starttime,all four UIDs), with initially absent unbracketed
PID census slots accounted separately; `vanished` counts deduplicated actual
absence/closed-reference observations, including separately observed reopened
reference incarnations. A present confirmed Z contributes one exited and zero
vanished; leader/task-leader aliases and rediscovery do not recount it. These
counters are different units and must not be summed as population proof.
Historical receipts retain their original source-bound event meanings and
bytes. This correction grants no cleanup, package refresh, deployment or
live-process unreadability waiver.

Preparation and outer-batch evidence use the packaged `prepare_cleanup.py` and
`observe_cleanup_batch.py` (THR-259 seq506). Compare explicit aware terminal
instants, preserving original strings, exact inclusive604800/86400-second floors
and both action-time rechecks; naive/missing/malformed/changed times refuse.
Freeze cap40 with historical overlap exclusions and no refill. Useful preparation,
honest complete empty/no-repo evidence and incomplete enumeration are distinct;
empty leaves retain native inventory/peer/history receipts and emit no request.
Render one supported task/session-bound request with omitted or relative cwd,
actual remaining budget and preserved TMPDIR; submission rejection/uncertainty
ends that attempt without an alternate or retry. The outer host observer requires
readable self context, host-init/unstacked proc and protected/mount metadata,
including workspace .codex/.aws without credential-content reads. Root PID1
namespace denial is diagnostic, without a new equality veto. An incomplete
baseline admits no batch; native batch failure and postcheck failure/drift both
remain nonzero/incomplete with their original causes. Only the default packaged
batch/candidate runner executes; scanner/action gates are unchanged. Local report
or persisted result is distinct from canonical lifecycle/output publication;
failed/unpublished evidence overrides local success. Known-excluded nonempty inventories finish no-action only with verified
same-bound preparation, original/copied inventory and manifest/history hashes,
owner/native receipts and independently consistent excluded rows; a state label
alone is insufficient. Result admission/pending remains separate from evidence
completeness: missing inventory/baseline/postcheck stays blocked/nonzero. Native
batch argv/cwd/exit/raw is persisted before postwrites; after/sequence write
failure retains source/binding and both causes as unknown/nonzero, using bounded
captured cleanup_sequence_fallback JSON if the sequence cannot be persisted.
JSON writers flush, fsync and close a one-attempt .NAME.pending sibling before
publishing the canonical name with an exclusive hard link; existing canonical or
pending evidence is never replaced. Pending siblings remain evidence, are never
consumed as canonical receipts, and need no unlink for failure safety. This does
not add a directory-fsync/crash-durability guarantee. On observer write failure, report
--sequence must select the exact captured cleanup_sequence_fallback JSON file;
report retains its native batch/source/binding/write causes, blocks even against
success-valued pending bytes, and separately retains admitted-result/pending facts.
A missing canonical sequence also produces blocked intent with an evidence error.
The local evidence ordering is attempt envelope → fresh native gates → canonical
eligibility → first mutation → native terminal outcome → verified fsynced journal
append → canonical reference-only acknowledgement → whole-coverage admission.
The batch journal is the sole ordered outcome ledger. Direct Bash use needs the
same bound manifest/history/journal/evidence sink; stdout alone grants no action.
Cache isolation-directory creation is mutation. Failed rename/rmdir causes and
separate original/cache/directory identity and measurements survive; only positive
restoration/absence/source/status/raw-index proof admits safe refusal. Residue or
uncertainty halts. Git read observations suppress optional index refresh.

Each attempt and acknowledgement uses the existing exclusive pending write,
flush/fsync/close and exclusive hard-link publisher. A canonical file with its
identical expected staging sibling is valid; pending alone, conflict or collision
is not. Acknowledgements reference binding, envelope/eligibility identities and
exact journal prefix/row range/hash/ordinal, without a second success ledger.
Batch resume and report preflight the entire bounded namespace and journal before
any skip/admission; orphan or unacknowledged terminal evidence blocks, including
when fallback is missing/truncated. Explicit native failure/interruption wins over
readable files. Same-batch acknowledged prefix progress and later enclosing native
batch/sequence/postcheck completeness are separate prerequisites. No automatic
recovery or directory-fsync/crash-atomic guarantee follows. Historical bytes remain
historical, with missing new-contract proof explicit; never rebind or retry them.

Captured native uncertainty (output cap, timeout, spawn/capture failure, signal or
failed publication) is distinct from a fully captured ordinary nonzero gate
denial. The writer and every eligibility/coverage/resume/report reader retain
the native cause and block action or next admission, even with healthy enclosing
files or missing fallback. Native action/capture children inherit the candidate
cancellation group. The batch stops and reconciles its owned group before
terminal observations; outer capture allows that cleanup before forced kill.
Residual or unproven survival is unknown and unsafe, never clean completion or
permission to retry. Possible mutation remains partial/unknown without reuse.


A genuine bound completion callback is the final session action. This repair grants no cleanup allocation.

The scan runs only as a task-bound host-visible HappyRanch job. The procedure
authenticates a closed-schema, non-truncated receipt binding the current
task/session to the actual job, agent, stored command, interpreter, resolved
cwd, timestamps, terminal result, complete output totals, and scanner coverage;
it has no direct fallback. Complete candidate-specific task and filtered-trigger
paging replaces the former org-wide capped-history veto. PR evidence is also
completely paginated and repeated; open, closed-unmerged, duplicate, changing,
conflicting, or malformed rows refuse.
Durable preservation may be the accepted ref, an owning origin task branch
whose head equals or descends from the candidate, an owning-task merged PR, or
an any-task merged PR whose head independently contains the candidate. An
existing owning branch is authoritative: non-containment or failed containment
evidence refuses without merged-PR fallback. The
any-task route requires complete stable double-read discovery, `MERGED` plus
non-empty `mergedAt`, base equal to the double-read default branch, and a
complete stable compare; discovery alone and other-task unmerged PRs never
count. An owning branch's open or closed-unmerged PR remains a refusal. Merged
integration may not preserve original commit topology. Whole-worktree removal still
requires cleanliness; only a literal root dependency cache may be removed from
an otherwise dirty worktree, after all cache gates, without changing tracked
source bytes or Git status.
The candidate's containing worktree must be registered at its owning primary's
exact `.claude/worktrees/<TASK>` path on `task/<TASK>`. A complete no-follow
`lstat` walk runs before and at action time, refusing nested mounts,
cross-device/foreign-owned entries, protected descendants, unreadable or capped
evidence, and identity drift. Accounting includes the root inode, and success
requires literal candidate absence plus unchanged protected-path identities.

The database-only reclamation selection helper is called only by `run_step`'s
pre-agent hook, never by the scheduler. Supplied claim counts other than initial `0 -> 1` refuse before its
per-read admission callback or SQL; a valid supplied pair still needs a fresh
durable-owner read. Its named per-read admission callback is supplied by the
hook's deadline/read accounting; it does not load this config, create a
claim, or call the consumer itself. Every helper SQL/decode observation fails closed as `None`;
this preserves the bounded hook admission accounting without implying SQL
preemption.

## Forward-only terminal task worktrees

The existing child hook remains a one-task, five-second attempt and honors maker
`worktree-deferred:` evidence. A newly committed structural root (`parent_task_id
IS NULL`, including workflow tasks) reaching `completed`, `failed`, `cancelled`
or `superseded` instead reconciles its parent ancestry tree once. At this root
pass an old child deferral is advisory; the result/history/risk bytes remain
unchanged. Revisit and supersession edges protect paths and never enroll other
families as candidates. Only registered assigned-agent canonical
`repos/happyranch/.claude/worktrees/<task-id>` worktrees are considered.

The original winning owner captures the transition under the existing DB lock.
Bounded raw task-audit lookup and start insertion share that lock; the committed
start INTEGER id plus root id/created_at identify the event. Mutable updated_at
or completed_at never create a new event. Original owners hand their captured
root to the shared batch without a redundant notice lookup or fresh cleanup
budget; separate read-only repeats still observe prior identity and perform
zero actions. An unavailable before/after projection or audit anchor names the
unexamined writer/root and bounded audit frontier, closing action authority for
the entire owner batch. A start without finish stays interrupted/unknown, with
no retry. Failed or uncertain admission starts no removal. A terminal commit
without a start remains missing, never rediscovered by historical startup scan.

Shipping tails include ordinary completion/failure/manager supersession,
prelaunch integrity refusal, newly committed startup/recovery/orphan consumption,
legacy/V2 reaper cancellation, task cancel/resolve/revisit, thread dispatch,
portability, and workflow draft/review terminal/cancel. Root work follows history
and teardown outside DB/publisher/workflow locks. The ordinary run-step owner
carries its capture past journal close; accepted recovery carries it to its
current-owner post-drain tail, including zero jobs. The enclosing run-step
worker also carries workflow events past the host callback's tracker clear and
the dispatcher's invocation close/live-claim release. Async workflow cancel
callers defer committed events while awaiting the synchronous owner off-loop;
their post-owner tail awaits the finite batch outside locks, retaining started
work through cancellation. Portability keeps its eligible legacy child hook
after the existing audit/current-owner checks, outside the DB lock and off-loop;
result consumption's disabled child hook remains disabled. Ordinary nonroot task
cancel also awaits its eligible child hook through the cancellation-safe helper:
a started finite cleanup settles before route cancellation propagates. The
periodic reaper keeps lifecycle and workflow queue notification on its owning event loop and
offloads only the child hooks and captured root batch. Nonterminal or lost-CAS
paths create no event. Schema normalization and already-terminal history remain
excluded.

Dirty, local-only, open/closed-unmerged PR, active session/control/PID/job,
unsettled host/recovery, held, successor-use-unresolved, foreign, protected or
unknown evidence retains. Terminality and a cleared tracker are not quiescence.
Frozen daemons invoke the fixed hidden `--cleanup-helper worktree-safety` and
`--cleanup-helper check-path-use` entries for preservation, scanner, snapshot and
post-action checks. Source installs keep the existing Python script argv. The
dispatch executes the same bundled scripts before daemon startup; unavailable
scanner evidence still retains and never grants removal (Darwin scanner is S4).
The same closed dispatcher supports `repository-git`/`repository-reader` in daemon
and CLI (see [runtime configuration](runtime-and-configuration.md#frozen-cleanup-helpers-thr-346-s3)).

The release-bundled `workspace-cleanup/scripts/worktree_safety.py` is the shared
Git preservation, recursive snapshot and protected-identity owner for the root
pass and manual runner. Fresh complete owning PR pages are repeated. A live
owning branch must contain exact HEAD; contradictory/failed evidence cannot
fall back to an old default ref or unrelated merged PR. Only proven branch
absence permits fresh default/squash-aware merged-PR containment routes.

Action admission repeats parent/tree/task/successor/job/native ownership,
registration/common-dir, clean exact HEAD, fresh GitHub preservation, recursive
no-follow snapshots and the unchanged packaged same-user scanner. Only exact
readable name+cgroup exceptions apply; other unknown population retains. No
force, branch deletion, cache-only action or task-tmp reclamation follows.
Success requires actual absence, registration removal, preserved branch and
protected identities. Failure after remove invocation is possibly partial
`action_anomaly`, never retained; later mutation halts. Missing finish remains
missing. Task terminal/results/history/reporting survive cleanup failure.

Each owner batch shares 10s work, including 0.5s cumulative DB observations and
at most 50ms lock admission; 1s cumulative report and 1s cumulative owned-group
TERM/KILL/reap. Caps are16 events,256 nodes,depth64,page64,16 candidate attempts,
5s per candidate clipped to remaining work,200000 recursive/pending entries,
1MiB subprocess output and256KiB aggregate receipts. The ordinary-I/O 12s target
is conditional: synchronous SQLite/fsync/kernel I/O cannot be interrupted by a
timer. Overruns are reported truthfully and stop later actions.

Membership/protection closure and receipt capacity precede every action.
Incomplete closure means zero removal, unknown total and an exact FIFO
parent/cursor/depth frontier with known lower bound. Complete membership with
action limits names every remaining candidate. Receipts distinguish no-op,
removed, retained, action anomaly and unexamined; candidate counts partition
without treating absence as reclamation. Complete requires empty frontier and
remainder, closed protection and successful finish publication. No detached
action, implicit continuation, new schedule or historical sweep is introduced.
Manual/daily age/ordinal/peer/history/host-job/cache gates retain their separate
authority. Root release adds no Web/CLI/configuration control. Future source
applies only after separate deployment; historical backlog needs separate
explicit authorization. Source lint is not owner-lifecycle behavioral evidence.

## Org Content APIs

`AgentDef` in `runtime/orchestrator/agent_def.py` represents an agent file: markdown with YAML frontmatter parsed/rendered by `parse_agent_text` and `render_agent_text`.

Fields: `name`, `team`, `role`, `executor`, `description`, `allow_rules`, `repos`, `enrolled_by`, `enrolled_at_task`, `enrolled_at`, `model`, optional `reasoning_effort` and `model_provider`, and `system_prompt`. There is no `session_timeout_seconds` field.

Built-ins accept case-preserving fullmatch `[A-Za-z][A-Za-z0-9_-]{0,31}` through shared `model_effort_args` validation; historical catalog values are metadata, not a membership gate. UI uses plain text: blank on explicit Save maps to null/default, without trimming or truncation. Explicit wire/direct empty strings refuse; CLI clear retains its existing meaning. Custom adapters still require approved declared-value membership (at most16 lowercase identifiers); legacy/model-only effort controls remain disabled with saved values visible. Token acceptance proves syntax/transport only, not native model/account support.

With explicit effort, OpenCode requires nonempty provider/model slash components (additional model path segments allowed), no whitespace/control/NUL, at most one # and a nonempty embedded variant byte-equal to effort; it composes one literal `-m provider/model#effort`. Unset preserves the original model transport. Pi recognizes only its existing finite thinking suffix set; arbitrary safe colon suffixes do not become native thinking syntax. Codex passes `--effort` once followed by the literal value on both `exec` and `exec resume`.

Bounded evidence does not verify dynamic manage_agent update/enrollment at runtime (source only), native models/accounts, full task/thread/dream/wake/schedule lifecycles, host/callback or custom contained-wrapper prelaunch. General integration including callback is SKIPPED THR243seq42; former Python units are RETIRED. No ad hoc Product E2E or protected mutation/repetition proof is authorized.

**THR-095 single-source-of-truth:** `executor`, `repos`, and `model` are read
exclusively from ``AgentDef`` (the ``.md`` frontmatter). The workspace
``agent.yaml`` is no longer read or written by any org-agent path. See
`docs/agent-guides/runtime-and-configuration.md#agent-configuration-single-source-of-truth-thr-095`.

Task selection and the three settings writers exclude each other per agent
from before physical publication through compensation and matching retirement.
Waiters share a five-second acquisition budget capped by any earlier recovery
deadline. The condition mutex protects only membership. The canonical read
runs outside the move and DB locks. Task preparation rechecks its original
reservation and uses the same definition for team and executor. An installed
unresolved writer still fences reads. Replies, wakes, dreams and schedules
capture under the teams lock in a joined worker. No selection lock spans
throttling or a child process.

The same agent snapshot supplies optional `model_provider` after model and effort
composition. Validate before any fallback. Keep executor identity, throttle keys
and audit fields. See [assignment compatibility](contracts/reusable-workflows.md#model-provider-in-assignment-history)
and [thread invalidation](contracts/threads-and-naming.md#provider-changes).

Selected effort follows model into existing task normal/followup/resume/recovery, thread fresh/resume/fallback, dream, wake and schedule executor calls/spec builders. `session_start` (including recovery) and `dream_started` JSON add `reasoning_effort` only when set. Thread invocations retain their existing model column and associate optional selection through `thread_reasoning_selection` audit JSON; wakes/schedules use `work_hour_reasoning_selection` / `schedule_reasoning_selection`. Task/thread/dream/wake/schedule selection uses one loaded canonical AgentDef for executor/model/effort. Wake/schedule selection audit `executor` records the effective lowercase registered provider, or the existing Claude fallback for an unregistered provider; `model` and `reasoning_effort` remain the configured overrides from that same definition. Fallback does not clear those overrides or guarantee native acceptance. The same effective provider reaches materialization and executor construction. An atomic save after the read applies to the next selection. These records describe selection, not provider-reported actual reasoning; token usage model reporting is unchanged. No SQL field or lifecycle state is added.

Workflow authority `_agent_projection` appends `reasoning_effort` only when set. Absent-field canonical bytes/digests match the current projection baseline without effort; clear returns to that shape. Set values participate in canonical snapshot digest/publication/admission at the same existing writer intervals. Retained journal snapshots are immutable and never rewritten. Current profile requirement and activation readers address named agent fields and accept the optional field; digest/retained readers authenticate whole bytes. Older readers may ignore a set effort and older whole-definition writers may drop it: absent equality is not all-old-reader compatibility. Use a compatible writer and clear/reconcile before an intentional rollback. Effort adds no snapshot format bump of its own: the inherited roster writer emits schema2, and current version-aware readers retain schema1 and schema2 roster meanings. Historical bytes and meaning are preserved; effort adds no migration/capsule framework. See the [current contract](../specs/2026-10-11-agent-reasoning-effort.md).

`runtime/orchestrator/prompt_loader.py` is the API for reading/writing agent files: `load_agent`, `list_agents`, legacy-only `load_pending_agent`/`list_pending`, `load_terminated_agent`, `list_terminated`, `is_terminated`, and `is_name_unavailable`. Routes and orchestrator code should read through this module against the per-org root.

Founder `PUT /agents/{agent_name}/system-prompt` is a strict prompt-only CAS. It validates through the existing parser/scanners before persistence, uses the same-read canonical SHA256 and short teams/canonical critical section, then refreshes only the existing workspace's selected registered adapter instruction pair. An absent workspace stays absent until explicit init. Reconciliation conditionally restores exact original canonical bytes only while its written revision is current; route-level pair replay also requires owned captured pair state. Detected winners/disappearance are preserved, inner pair compensation is not a global same-UID fence, and incomplete compensation is reported. Audit failure may leave committed bytes; best-effort authority publication may leave readiness fenced. The founder `agent_managed` audit retains scope/actor/source `founder` and `{action:'update',name,source:'founder'}`.

`TeamsRegistry` in `runtime/orchestrator/teams.py` is seeded from `teams.yaml` and auto-persists on `add_worker` and `remove_worker`. There is no `DEFAULT_LAYOUT`; an org without `teams.yaml` is empty.

The separate online founder `POST /teams/ensure-default` creates only an absent
empty human-founder Default. `needs_empty_default` rejects conflicting management
before fencing; `ensure_empty_default` saves a validated candidate before updating
the shared registry object. Its human manager retains the mapping-form tag, so
the shared value equals a disk reload and naming captures work without a restart.
Canonical/cache and membership prevalidation precedes
the durable lease. The async authority writer gate precedes teams_lock; only
canonical save/cache update and bounded audit use the short canonical fence.
Publication occurs through interval exit, then a read-only interval checks owned
readiness and compares the complete current snapshot. Compatible repeat preserves
workers and metadata without save/audit/publication. It reports incomplete authority
rather than repairing it; existing publication/cold recovery retains ownership.
Only absent display metadata is initialized; task routing and explicit pointers
remain unchanged. See the current THR296 spec's separate online contract.

## Agent Lifecycle: Creation and Termination

- **Creation.** Founder create and team-manager `manage-agent enroll` share the
  active publication/provisioning owners. Successful creation writes
  `org/agents/<name>.md`, updates teams and bootstraps the workspace/repos;
  agents are immediately assignable and thread-addable. Manager authorization
  remains an active own-team manager task session, workers only. Setup failure
  returns `agent_setup_incomplete` with `agent_created: true`, retaining the
  active identity and membership. Repair with `init-agent`; a repeated enroll
  refuses the reserved name rather than duplicating it. A rolled-back publication
  failure reports `agent_creation_failed` and whether the record exists.
- **Legacy pending records.** No creation path writes `_pending/`. Readers keep
  existing name reservations, identity compatibility and retained authority
  snapshot validation (including the historical `pending` value). Historical
  schema fingerprints and snapshot bytes are unchanged; no schema migration.
  Approve/reject routes, CLI commands and UI controls are removed. Enrollment
  listing retains its historical `approved` label for active records and the
  explicit terminated filter; it produces no pending rows. Follow the
  [offline promotion procedure](../operations/legacy-agent-promotion.md).
- **Whole-definition update.** A team-manager `manage-agent update` first reads
  the active `GET /agents` roster and uses the target row's `revision` with
  the exact canonical content from that same read as `expected_revision`. The
  route rejects missing, null, malformed revisions with 422 and stale bases
  with 409; after a conflict, the caller must reread and deliberately reapply
  its intended field change. A later roster revision must never bless an
  already-composed stale update.
- **Freshness and conditional recovery.** Model/repository deltas compose from a fresh definition inside the existing writer gate. Init owns each target lazily through clone/final capture/bootstrap/readiness. Executor preparation and active creation retain one process interval through their final bootstrap and compensation; competing supported saves queue, with stale bases rejected after an unrelated canonical delta. Request cancellation and SSE disconnect retain the gate until every started mutating worker finishes; admitted request writes finish terminal reconciliation before cancellation propagates, even when cancellation repeats. No teams, DB, profile or publication lease spans await/clone/bootstrap/scans. Repository changes and active creation capture the current prompt/provider after their clone work and
  return 404 if that canonical definition disappeared. Executor switching
  rereads after materialization: an executor or model winner returns
  `409 executor_switch_conflict`, while unrelated fresh fields are preserved.
  If update invalidation fails, its exact original bytes are restored only if
  its written revision is still current; a newer or missing definition stays
  in place and its stale workspace is not restored. Termination's early/late
  archive recovery likewise requires an absent active file and the matching
  owned archive. Creation and termination make their final
  availability/team/quiescence checks at their respective final boundaries.
- **Scope of these checks.** `teams_lock` and no-`await` segments provide only
  process-local event-loop protection. Synchronous unlocked segments remain
  unlocked; this does not provide global workspace-generation fencing or
  serialize external same-UID/multiprocess filesystem writers.
- **Workflow-authority participation.** Supported org-scoped authority writers
  enter the coordinator gate before `teams_lock`, durably fence around each
  synchronous canonical mutation, and publish the next generation only from
  their terminal success/compensation state. Multi-stage update/termination
  retains the process gate across awaited bootstrap; startup migration retains
  it across the batch. The durable lease and SQLite transactions never span
  scanning, clone/network/host-launch/callback work, awaited bootstrap, snapshot
  capture, or other canonical-input scanning. Publication failure leaves new workflow
  admission fail-closed and is recovered at cold `OrgState.load`; it does not
  roll back or falsify the existing route result after the legacy write
  committed. Direct same-UID edits remain outside the cooperative guarantee.
  Every publication is bound to the writer's invocation-owned `prepared`
  journal before the canonical mutation. An independent coordinator may abort
  and supersede only that pre-file state; file reservation and the final pointer
  CAS require the same journal plus `publisher_invocation`, so a stale publisher
  cannot adopt the newer fence. Cold recovery re-captures against the same
  pre-file journal; an incoherent retry performs no durable write and remains
  fenced, while a superseded retry is refused. Eligible-team selector
  initialization during whole-runtime `DaemonState` loading covers daemon
  startup and runtime register/switch before state publication; dynamic org
  attachment owns the same conditional boundary separately. Raw
  `OrgState.load` retains the coordinator's coherent recovery generation and
  is made launch-ready by its containing supported lifecycle. Founder creation of a new-team manager initializes the selector inside the same
  coordinated canonical change as the roster mutation; policy GET/release
  compatibility handlers also participate conditionally. A missing selector
  fences and publishes exactly once, while an authenticated existing selector
  is read-only and does not advance generation. Existing-team worker creation
  advances only its roster generation and adds no selector-history churn. Common task,
  thread, dream, wake, and schedule launch resolution is read-only and refuses
  an uninitialized selector rather than mutating authority during launch.
- **Cutover request/recovery ownership.** `WorkflowCutoverStore` holds the
  existing `Database._lock` plus a short `BEGIN IMMEDIATE` for each atomic
  state/event transition and refuses caller-owned transactions. HTTP holds
  existing `org.db_lock`; no profile lease, filesystem scan, host/network work
  or await occurs inside the SQLite reservation. Full canonical layout/version,
  chain cardinality/edges/keys/digests and marker pointer/time/reason are reread
  under ownership; event1 retains its shipped identity/digest. Progressed event
  SHA256 binds canonical UTF8 fields, fixed verifier/Founder request facts,
  actual org and previous digest. Timestamps must be UTC, not monotonic.
  The original foundation DDL/event1 remain unchanged. Complete F, E and G
  are independently constructed release layouts; the legacy authority oracle
  validates layout/history/data, selects that layout's whole generic+workflow
  reference, and hashes all non-null SQL without filtering. Current v2 remains
  observed-only. Existing-org load/enable do not install the draft extension.
  One cold-load call before teams/settings resumes only authentic requests on validated E/G;
  F retains history and the explicit migration remedy without advancing; pure
  reads never advance. Enable verifies whole FKs/domain predicates and absence of
  contradictory work before compatibility_verified and again before enabled.
  Disable commits its admission fence before separate drain commits. F5 closure
  inspection retains actual owners and terminal history; queued cancellation,
  callbacks and uncertain host reconciliation remain U2D/U4/U5 responsibilities.
  Future activation must consume this same SQLite marker under its separately
  accepted profile-to-org lock order; S1 ships only draft schema/validation, explicit operator migration and fresh
  creation. Activation/dispatch/callback writers remain S2 or later.
- **U2A/U2B boundary.** The readiness verifier is intentionally not consumed
  by task, chain, fan-out, activation, or dispatch paths yet. U2B now routes
  supported machine-global executor-profile and adapter writers through
  `ProfileCoordinator`: dependent orgs are pre-fenced, the existing durable
  writer commits, and only a complete profile-and-approved-adapter closure is
  republished. Adapter approval revalidates its selected intended profile
  (including no target) under the existing adapter writer lock before
  approval, idempotent return or binding. A supported submission that changes
  the target causes the existing 409 `profile_consumer_changed` conflict
  without adapter/profile mutation; stale ownership releases before fresh
  selection. Stable known-target contention remains 409
  `profile_coordinator_busy`, and no-target approval creates no profile.
  No new profile lease is acquired under the adapter writer lock.
  Every supported active consumer creation, promotion, executor
  update and termination maintains its distinct requirement inside the same
  canonical fence; retained legacy pending records have no active membership.
  Dependency publication checks the actual captured active roster, so missing
  rows cannot prove zero requirements. Canonical discovery is outside all
  profile/publication leases and transactions, bracketed by the durable
  authority revision, and revalidated before synchronization/publication.
  Lifecycle source/target leases release before publication capture and awaited
  workspace work, including compensation. Startup settles interrupted operations before returning
  `DaemonState`; direct-connect `planned` rows remain retryable by both the
  commit route and production sweep, with a terminal re-read under the shared
  profile lease before any U1A fence or adapter/profile mutation. Dynamic org
  attachment synchronizes beneath canonically ordered profile leases and joins
  the shared map before releasing them; closure also binds each local profile
  digest to the current global digest. No workflow admission consumer ships
  before its later unit.
  A genuinely fresh org with no agents and a classified empty reviewer setting
  publishes an ordinary coherent authority snapshot and attaches through normal
  profile synchronization. No implicit reviewer identity or reviewer-error-based
  empty-skeleton exemption is required. Default-team normalization and existing
  operation, dependency, native-writer, lease and revision checks still apply;
  empty files cannot discharge retained publication ownership. See the maintained
  [empty-org contract](contracts/document-workflows.md).

- **Termination.** `manage-agent terminate` archives an active **non-manager worker** on the caller's team. It is refused if the agent is a manager, belongs to another team, or has live work. Live work includes non-terminal tasks assigned to the agent, already-started thread invocations, firing schedules, running work-hours wakes, running dreams, or pending/running jobs attributable to the agent. If the agent is quiescent, the route:
  - archives the active `org/agents/<name>.md` to `org/agents/_terminated/<name>.md`;
  - archives the workspace `workspaces/<name>/` to `workspaces/_terminated/<name>/`;
  - removes the worker from its team;
  - cancels armed schedules, skips pending wakes/dreams, and declines not-yet-started thread invocations with reason `agent_terminated`.
- **Historic records are retained.** Tasks, task results, audit rows, token-usage rows, thread messages/participants, schedules, wakes, dreams, and archived files are never deleted or rewritten. The agent name cannot be re-enrolled while a terminated record exists, so historical identity remains unambiguous.
- **Fail-closed launch.** The orchestrator and thread runner refuse to launch an agent whose active `.md` file is missing or archived. There is no silent fallback to `claude` for an unknown/terminated agent.
- **Enumeration.** `GET /agents` and the default `GET /agents/enrollments` return active agents only. `GET /agents/enrollments?status=terminated` returns archived enrollment metadata.

Founder-only retirement (`POST /api/v1/orgs/{slug}/agents/{agent_name}/retire`,
`happyranch agents retire <name> --org ORG`) uses the existing founder bearer
and `_require_human`; missing/invalid bearer returns403 `human_only`, with no
agent-session alternative. Unknown/archived agents return404. The response
contains `ok`, `status: terminated`, `name`, `role`, `team`, and `team_retired`.
It shares the archive, quiescence, future-work cleanup and rollback path above.
Historic tasks/results, memory, thread history and team-keyed authority/policy
rows remain. The `agent_managed` audit uses scope/actor/source `founder` and
payload action `terminate`; no task identity is fabricated.

For a retained thread participant, cleanup resets the participant's session and
records `thread_session_invalidated` with reason `termination` in its transaction.
Manual task discussion confirmation requires this positive row count, a later
`agent_managed` termination for the same ID, scope and actor, and the archived
definition before marking that participant inactive. Pending results confirmed
before retirement are permanently withheld during cleanup. Later links can
deliver with this ID already inactive if the other readers remain unchanged.
An archive alone cannot establish a completed retirement.

In the web UI the Founder finds this as **Retire agent** at the bottom of an
active agent's detail pane (Agents ▸ Active). It confirms the consequences,
sends this one route, shows a refusal as the server returned it, and on success
opens the agent's retained knowledge detail under Terminated agents, for a
worker and a manager alike; both can be Distill sources. Because this audit
row's actor is `founder`, Distill after a Founder retirement has no usable
recorded former manager: the web confirmation makes the Founder choose an
existing active curator, sent as `processor_id`. When no refusal came back (lost
response, 5xx, 404) it re-reads the roster before saying anything about the
agent's state. The UI adds no eligibility rule.

Only Founder retirement may remove a manager and its now-empty agent-managed
team, in the same canonical writer interval. Nonempty teams (including pending
enrollments) refuse409 `team_not_empty` with members. Routing teams refuse409
`default_team_retire_forbidden` or `task_default_team_retire_forbidden`;
non-terminal team tasks, regardless of assignee, refuse409 `team_has_open_tasks`.
Managers must also be quiescent (`agent_not_quiescent`). Checks run before
archiving and again under the teams lock. Live-state predicates precede any
diagnostic limit, so retained completed history cannot conceal a blocker in
either retirement or manager-session termination. Human-managed teams have no agent
manager and cannot be retired through this endpoint. Successful removal checks
the canonical authority snapshot against the shared registry before cleanup,
outside durable publication/profile leases. Bounded identity and team inputs
are revalidated under the mutation lease; the writer interval and teams lock
span discovery and cleanup, with a separate leased segment for compensation.
Failed cleanup restores the complete registry and archived files. Other teams
and routing pointers are preserved. Manager-session `manage-agent terminate`
remains worker-only, including `manager_terminate_forbidden`, team scoping,
its existing audit and its `{ok: true, status: terminated}` response.


## Task Status Vocabularies

Constructor normalization preserves valid `escalated`/NULL rows without an
UPDATE. An escalated row with a non-NULL `block_kind` clears that field directly,
the same end state as the former escalated→blocked/escalated→escalated/NULL pair.
Legacy blocked/escalated still migrates to escalated/NULL; the other status
remaps and their existing transaction remain unchanged. No schema/marker changes.

Agents self-report `status="completed"|"blocked"` via `happyranch report-completion` (the report verb is unchanged — an agent still self-reports "blocked on jobs"). The orchestrator-owned `TaskStatus` on the `tasks` row is distinct, and under THR-037 Change B (Path B) is: `pending`, `in_progress`, `escalated`, `completed`, `failed`, `cancelled`, or `superseded`. (`blocked` is fully retired as of Phase 3 — see the Path-B spec.)

`block_kind` is the waiting-reason discriminant for an `in_progress` task — *what it is internally waiting on*: `delegated` (parked delegation bookkeeping) or `blocked_on_job` (waiting on background jobs). `block_kind IS NULL` has no parked reason; that marker alone does not prove a subprocess is running now. A parent waiting on its children/jobs stays `in_progress` (not `blocked`); the await-founder state is the top-level `escalated`.

Job-wait parking, out-of-scope delegate/fan-out feedback, and missing-reviewer-
expectation feedback require the original decision claim to remain current and
uncancelled. The Database lock and writer transaction cover that recheck and
the parking write. The UPDATE checks the claimed status and block_kind plus
cancelled_at IS NULL; anything other than one affected row loses the claim.
Feedback rolls back its entire transaction on that loss, including its result
and audit inserts. A lost claim leaves the current row untouched, emits no
parking audit or synthetic feedback result, and performs no enqueue or immediate
job-resume check. Feedback results and their feedback audit commit with PENDING;
the earlier audit of the submitted decision remains as history even if parking
loses. Successful job parking retains its audit and immediate resume check;
successful feedback retains its generation-aware self enqueue. Cancellation
after a successful parking commit remains authoritative; queue delivery is not
a task claim or a crash-atomic extension of that commit.

`superseded` is a terminal state, peer to `completed`/`failed`. An `escalated` / `in_progress(delegated)` task transitions here when a human-authorized continuation (founder `revisit`, or a founder/manager thread-dispatch) names it in lineage: the predecessor is closed (block_kind cleared, audit cites the continuation root task_id) instead of being re-run. The close never re-enqueues the superseded task; it still wakes a delegated parent via the normal parent-wake path, and the delegated close is gated on all children being terminal so no live sibling is abandoned or SIGTERM'd. It joins every terminal predicate (`TERMINAL_STATES`, `_TERMINAL_TASK_STATUSES`, `_TERMINAL_STATUS_TO_EVENT`) and is completion-class for the thread task-followup: a thread-originated task that is superseded emits its `_maybe_post_thread_followup` system message (`task_completed` kind) just like a normal completion. The thread-dispatch supersede is manager-authorized only — a worker self-dispatch naming `resolves` is rejected (`403 thread_supersede_not_authorized`); the predecessor is never auto-closed by an unauthorized dispatch. Query the backlog with `happyranch tasks --status escalated` or `happyranch tasks --status in_progress --block-kind delegated`.

Manager `supersede` decisions are root-only. The completion consumer identifies a
non-root from the claimed task's `parent_task_id` before calling the generic root
supersession writer; it never infers that cause from the writer's `None` result.
A still-current non-root claim atomically becomes `failed`, clears its own
chain/fan-out state, retains the durable note `manager supersede refused:
non-root task <id>`, and uses the existing failed terminal tail plus delegated
parent wake. Fan-out join context therefore lists the child as failed, and a
serial parent clears `active_chain` before its one wake. If cancellation or a
replacement session wins, neither failure nor wake occurs. Unrelated root
refusals remain silent, while an eligible root still creates and enqueues one
successor. A crash after the child commit but before enqueue is recovered by
startup Branch 2 from the terminal-child/delegated-parent state.

## Derived Work-Status Summary (TASK-5522)

`GET /tasks/{task_id}` carries a read-only `work_status` envelope key derived
server-side (`runtime/daemon/work_status.py`) from the task record plus its
existing audit rows — **no schema change, no synthetic audits, no background
monitor**. It exposes only: the current-session start (latest assigned-agent
`session_start` audit), the last heartbeat with an explicit freshness label,
and the timestamp + concise agent-written message of the latest current-
session `progress` receipt. Chain of thought, command stdout, workspace
paths, session ids, and arbitrary audit payloads are never exposed.

State machine (live-task shape = `in_progress` + `block_kind IS NULL`):

| state | meaning |
|---|---|
| `newly_started` | fresh heartbeat; no current-session receipt; session start < 5m old |
| `recent_progress` | fresh heartbeat; latest current-session receipt < 5m old |
| `stale_no_receipt` | fresh heartbeat; no receipt; session start ≥ 5m old |
| `stale_old_receipt` | fresh heartbeat; latest receipt ≥ 5m old |
| `heartbeat_stale` | live shape but heartbeat ≥ 60s old (existing zombie-reaper freshness semantics) |
| `heartbeat_unavailable` | live shape, no heartbeat observed |
| `unavailable` | cannot derive (withheld history, missing session_start, unassigned, malformed historic data) |
| `not_applicable` | terminal / pending / escalated / in_progress parked-on-block (`reason` discriminates) |

Check applicability first. For a live unblocked task with withheld history,
return `unavailable` with reason `history_truncated`. Leave the start and
latest progress null and report heartbeat freshness independently. The
empty audit array cannot establish whether a launch or update occurred.

Policies: `STALE_PROGRESS_AFTER_SECONDS = 300` (5-minute display/derivation
policy — it never reaps or acts); heartbeat freshness reuses the existing
60-second semantics (`2 × HEARTBEAT_INTERVAL_SECONDS`). The current-session
lower boundary is the latest assigned-agent `session_start`; a prior
session's `progress` receipts must never satisfy the new session. Labels say
what is observed — a fresh heartbeat is never presented as substantive
progress, and absent/malformed data is surfaced as unavailable, never
fabricated. Both `happyranch details` and the Tasks UI render this summary;
`runtime/skills/bundled/start-task/SKILL.md` §5 makes the corresponding worker
checkpoint policy concrete.

The same `session_start` row now also carries additive Usage v1 lifecycle
fields: runtime `session_id`, actual spawn `invocation_purpose`, `executor`,
and nullable `model`; `workspace` is unchanged. Spawn purpose follows the
decision-loop versus worker-execution mode, never agent role or root/leaf
shape. THR-247 callback-only completion recovery is `unattributed` and remains
durably distinguishable through `task_completion_recoveries.recovery_session_id`.
These payload fields are not projected by `work_status`.

### Post-deploy operational measurement (not a shipping gate)

The per-task states above make **individual** tasks observable; they do not,
by themselves, measure the population metric this change is meant to move.
That metric is the **share of COMPLETED tasks whose wall-clock duration is
strictly greater than 15 minutes**, measured by the read-only per-org SQL
procedure below — never from `progress` audit rows. `progress` receipts /
`work_status` are a diagnostic companion measure only (see "What this
contract does and does not make observable" below).

**Pre-deploy baseline (authoritative).** Immediately before this change
shipped, **277 of 600 completed tasks (46.2%)** exceeded a 15-minute
wall-clock duration. **46.2% — never 55%** — is the baseline this deployment
is measured against. The post-deploy operational/release target is **<20%**
of completed tasks exceeding 15 minutes, evaluated inside the explicitly
defined post-deploy observation window below. That target is an
**operational post-deploy goal only**: it is NOT a PR shipping, approval,
merge, or CI gate, and no CI or merge check enforces it.

**Observation procedure (read-only SQL, per org).** Each org is measured
independently against its own database — the org boundary is the per-org
SQLite file `<runtime>/orgs/<slug>/happyranch.db` (the daemon's
`OrgPaths.db_path`, `runtime/orchestrator/_paths.py`). Orgs are never
pooled: the evaluator must substitute each org's actual storage scope and
timestamps. The window is **half-open** `[window_start, window_end)` and
uses the task **completion time** (`tasks.completed_at`) for membership; the
numerator applies the same bounds and additionally requires a wall-clock
duration **strictly greater than 15 minutes (900 seconds)**. Wall-clock
duration is the difference between the persisted completion and creation
timestamps (`tasks.completed_at` − `tasks.created_at` — both columns are
non-null on every `completed` row and store ISO-8601 UTC text, so
`julianday(...)` arithmetic applies directly; this is the full lifecycle
wall clock from task creation to completion, an upper bound on active work
time). Run the query once per org DB file:

```sql
-- Per-org read-only observation: completed-task wall-clock > 15 min share.
-- Open the org's DB read-only:  sqlite3 "file:<runtime>/orgs/<slug>/happyranch.db?mode=ro"
-- Bind the evaluator's actual values (sqlite3 CLI: .parameter init, then
-- .parameter set :window_start '<utc-iso>'; .parameter set :window_end '<utc-iso>'):
--   :window_start  post-deploy observation window start, inclusive (UTC ISO)
--   :window_end    post-deploy observation window end,   exclusive (UTC ISO)
WITH windowed AS (
  SELECT (julianday(t.completed_at) - julianday(t.created_at)) * 86400 AS dur_seconds
  FROM tasks AS t
  WHERE t.status = 'completed'
    AND t.completed_at >= :window_start
    AND t.completed_at <  :window_end
)
SELECT
  COUNT(*)                                           AS denominator,
  SUM(CASE WHEN dur_seconds > 900 THEN 1 ELSE 0 END) AS numerator,
  CASE
    WHEN COUNT(*) = 0 THEN NULL  -- zero denominator => N/A, never 0%
    ELSE ROUND(
      100.0 * SUM(CASE WHEN dur_seconds > 900 THEN 1 ELSE 0 END) / COUNT(*),
      1
    )
  END                                                AS pct_over_15_min
FROM windowed;
```

Procedure notes:

- **Per-org, never pooled.** Re-run the query against each org's own DB file
  and report each org's `denominator` / `numerator` / `pct_over_15_min`
  separately. Do not aggregate orgs into one denominator.
- **Strict inequality.** The numerator counts `dur_seconds > 900`; a task
  whose duration equals exactly 15:00.000 does not count.
- **Half-open window.** Membership is `completed_at >= :window_start` AND
  `completed_at < :window_end`; a task completing exactly at `:window_end`
  belongs to the next window.
- **Zero denominator.** An org/window with no completed tasks yields
  `denominator = 0` and the percentage is **N/A** (the `CASE` yields NULL) —
  never 0%, which would falsely claim the target was met.
- **Read-only.** The query contains no writes; open the DB in read-only mode
  (`?mode=ro`) or run it against a snapshot/copy.

**Post-deploy observation window.** The operator defines a fixed half-open
window at deployment time — for example the 30 days following the deploy
timestamp — and evaluates the same query with `:window_start` = deploy
timestamp and `:window_end` = window end. The pre-deploy baseline 277/600
was measured with the same definition over the pre-deploy completed-task
population.

**What this contract does and does not make observable.** `action=progress`
remains optional and is the only persisted agent-written substantive receipt
in the current contract. When full history shows no current receipt for a
known start with a fresh heartbeat, the server-derived `work_status`
explicitly reports `newly_started` (session under 5 minutes) or
`stale_no_receipt` ("no substantive update recorded") for a live session —
heartbeat is liveness evidence only and is never substantive work. That
absence classification makes silence observable for operational follow-up
(a live-but-silent task is visibly distinguishable from one with recent
substantive progress). However, a progress-only audit query cannot prove the
implementation moved the >15-minute completion-duration metric: receipts are
optional and the population metric is defined over completed-task wall-clock
durations, not receipts. The primary metric is therefore measured from
completed-task wall-clock durations by the per-org query above;
`progress` / `work_status` may be used only as a diagnostic companion
measure.

## Manager Decision Contract

Each attachment storage_key can be claimed by one task only, including within
the same tree. Each direct, child or then-leg list allows at most five refs;
keys must be unique across the entire initial decision, including siblings and
nested legs. Carrier top-level refs belong to the carrier; its first leg reads
through ancestry without a second claim. Initial fanout preserves both child
and nested attachment fields; later chain advancement keeps its existing rules.

Recognized initial pre-child errors include too_many_attachments,
duplicate_attachment, task_attachment_not_found, attachment_already_claimed,
invalid_attachment_display_name and unsupported_attachment_type. Feedback gives
the code, escaped key when supplied, and remediation. Correct in a genuinely
new authorized session/result; never replay the consumed result. Each
decision-owning task has at most TWO committed attachment-error feedback
opportunities shared across sessions and initial delegate/fanout/parallel.
Committed A consumes a chance even if B/enqueue is lost. The third recognized
error uses the existing root ESCALATED or nonroot FAILED disposition. A valid
correction after two remains eligible under current authority and revision
limits. Other authoring, revise, slice and total-step rules stay unchanged.


The completion route authenticates the active task/session binding and validates
submitted job waits and structured evidence before persisting a report.
`run_step.py` consumes the admitted report without rechecking its historical
text against newer org-secret values, including during recovery. Undeclared
decision members remain scanned at admission regardless of their spelling; only
exact declared routing/proof paths are exempt. An agent's `blocked`
report is distinct from the task's stored state. `pr_ci_merge.py` owns guarded
merge verdict extraction: a non-null canonical structured verdict is primary;
unusable structured values cannot fall back to prose. Its tests cover null legacy
fallback and contradictory evidence. A submitted `local_ci` object is strictly
validated by `LocalCiEvidence`, but is not an independently verified CI receipt,
and the daemon does not infer that a task pushed a PR from its prose.

Team-manager completion payloads carry two fields:

- `summary`: human-readable prose stored on `task_results.output_summary` and rendered in details, audit logs, and `task_history.md`.
- `decision`: a JSON `NextStep` object stored on `task_results.decision_json` and parsed directly by `Orchestrator._parse_next_step`.

The child-task brief field in a `delegate` decision is `prompt`, not `brief`. Pydantic v2 silently ignores extras, so `"brief"` creates an empty-brief child task.

Wire fields are defined by `CompletionBody` in `runtime/daemon/routes/tasks.py`;
internal decisions by `NextStep` in `runtime/models.py`. The bundled `start-task`
skill explains usage. The two models serve different boundaries; do not copy one
as a second HTTP schema.

### Active team authority policy

`authority_policy_store.py` owns immutable releases, activation history, candidate
pins, and their transactional linkage. Every uniquely registered live team-manager
launch binds the exact rendered policy to the session; the hook consumes that
binding, never a newly selected current activation. Task, fresh/resumed thread,
wake, dream, and schedule entry points independently revalidate the live AgentDef
and exact single `teams.yaml` registration before selector access or binding. The
bound team, not current registry state or caller input, is carried through attempt,
candidate, evaluation, finalization, publication, and spend identities.
`authority.py` validates authenticated manager
self-evaluation for active-policy sessions and applies daemon-owned cancellation,
budget, lineage, protected-boundary, replay, and CAS checks. Semantic evidence is
advisory to those checks. The single-use continuation envelope grants only the
same-root lifecycle. Static-policy compatibility remains separate. Policy routes
provide the founder-authorized release/activation UI; code landing does not
activate a production policy. Authority hook/store/route/envelope tests cover the
negative cases. There is no universal post-session detector for arbitrary
external side effects or role-based pathname enforcement.

#### THR-229 current candidate contract

The open PR878 candidate joins the v2 path end to end. An authenticated v2
launch binding selects the strict completion carrier; the persisted dual
assessment drives one automatic claim/evaluate/consume/finalize sequence; exact
post-final settlement publishes one tagged generation; the real queue and
Dispatcher admit it once; and the next real completion result spends, claims,
applies, and acknowledges the single-use envelope. Startup and zombie recovery
may only rediscover/refuse or reconcile those same durable identities. There is
no second evaluator, magic reason, clause identifier, adverse-review veto, or
raw-DDL veto. `REQUEST_CHANGES`, partial-work observations, and every schema
shape are diagnostics; current owner/session, cancellation, active-work,
budgets, permission evidence, atomicity, replay, and closed audit evidence
remain authoritative. K/P retain the real claim-time schema observation (raw
DDL digest, inventory digest, and object count), but v2 never compares or
rechecks those values and schema structure cannot refuse continuation. The
legacy v1 full-DB comparison remains authoritative, selecting the independently
constructed S1 F/E release reference after complete validation.

The injected active-policy block shows the exact top-level
`manager_self_evaluation` object shape beside `decision` and the code-derived
assessment vocabularies. A manager-decision task receives a filled example bound
to that launch. Thread, wake, schedule, and dream contexts have no bound
manager-decision identity, so their policy block labels the example as shape and
types only and uses explicit placeholder tokens rather than copyable `unknown`
values. They do not submit the object; it is submitted only in a manager-decision
task's report-completion using that task's bound root/session identities. Both
assessments must still be set honestly, and the displayed continue-shaped values
are not a default.

The dedicated eligible-manager page is available uniformly to every valid
registered manager, edits the two values only as a pair, and uses the
authenticated team-scoped selector projection/history. The server owns the
neutral starter bodies and deterministically derives each team's starter ID and
title; there is no Engineering behavior branch. Legacy compatibility is data
driven by `POLICY_BY_TEAM`: an absent definition projects a null template and
refuses both legacy writers before store access. Existing Engineering persisted
identities remain unchanged. Landing or merging source
does not save or activate a production policy. A future activation requires
compatible binaries everywhere and drained old manager launch and completion
consumers; rollback is to compatible code, not an old consumer against new
persisted v2 state. Deployment, activation, and natural production continuation
are not claimed by this source contract.

The checkpoint narrative below is preserved as historical implementation
provenance. Every statement in a named checkpoint that a later stage, automatic
hook, recovery caller, or editor was dark, future, deferred, or unimplemented
describes that checkpoint only and is superseded by the current candidate
contract above.

#### Historical THR-229 checkpoint record

The staged THR-229 v2 value contract introduced two
editable release texts, `What to escalate` and `What not to escalate`, which
are a strict pair: `AuthorityPolicyV2Release` (in `runtime/models.py`) forbids
unknown fields, requires both texts together, bounds the title/text scalars and
the canonical UTF-8 byte size, rejects NUL/surrogate/blank strings and
non-lowercase-hex digests, and derives the exact approved immutable preimages
and digests (contract, release, create/activation request, activation,
selector, causal-result, candidate/envelope/attempt/notification). A pure
assessment helper treats an escalate match as dominant, permits continuation
only for clear non-escalate plus continue applicability, and otherwise fails
closed; uncertainty always outranks an escalate match. These value-layer
results are advisory data, not launch authentication or continuation authority.

Checkpoint B1 additionally lands the accepted control-plane storage as private
callable code. `runtime/infrastructure/database.py` owns the additive
`authority_policy_v2_releases`, `authority_policy_v2_activations`,
`authority_policy_active_selector`, `authority_policy_active_selector_history`
and `authority_policy_v2_control_audit` tables plus the transaction-owning
authenticated `ensure_authority_selector(team)`, paired create+activate and
existing-release activate/rollback methods under `BEGIN IMMEDIATE`; request
receipts and audits live in the accepted control-audit persistence.
`authority_policy_store.py` exposes them as a thin typed facade that never
begins or commits a transaction. The v2 byte decoder rejects UTF-16/UTF-32
input and JSON `NaN`/`Infinity`. No startup, route, launch, prompt, completion,
legacy activation writer, queue/reaper/consumer or UI surface reads or writes
the selector yet, and the remaining nine approved candidate/binding/envelope/
recovery tables belong to their actual later transactions. This isolated,
callable storage is deliberately not a shippable mixed-writer mode: the later
convergence unit must move every legacy and new selection writer onto one CAS
transaction before integration.

Checkpoint B2a makes the accepted cross-family controls authenticated. Every
shared read boundary — live selector, immutable selector history, by-id lookup,
`ensure_authority_selector` and the v2 create/activate replay receipts — now
authenticates the accepted control-audit preimage/receipt links in addition to
the release/activation/selector chain: a missing, mutated, duplicated,
mismatched or orphaned audit, or a type-valid receipt whose durable activation,
release or selector row is absent, refuses without reconstructing, allocating
or replacing anything, and orphan initializer audit residue refuses
initialization instead of writing a replacement. A non-initial `legacy_v1`
selector is bound by the regular APS preimage with its real predecessor; only
the initial empty epoch-0 / legacy epoch-1 selector uses the frozen initializer
preimage, and the exact three-arm CHECK is unchanged. Selector-aware legacy
`activate` (a newly activated v1 release) and `reactivate_rollback` (an
authenticated previously selected v1 activation) run under the same
`BEGIN IMMEDIATE` selector CAS as v2; the v2→v1 reactivation appends a NEW
selector/history/control audit and never appends, renumbers or reseals the
original legacy activation. Legacy family epochs and team selector epochs
remain separate counters. No startup, route, launch, prompt, completion,
queue/reaper/consumer or UI surface reads or writes the selector yet: the
shipping v1 writers in `runtime/daemon/routes/authority_policy.py` still bypass
it and B2b must converge them, so this remains an intermediate unmerged
storage/control seam rather than a shippable mixed-writer mode.

Checkpoint C3a historically landed a constraint-sensitive v2 schema-integrity
prerequisite. Founder THR-229 seq351 later removed that gate. The current v2
path has no source-built reference, historical-layout whitelist, integrity or
foreign-key check, inventory comparison, or post-claim schema recheck. Instead,
`capture_authority_policy_v2_schema_observation(db)` records the candidate's
ACTUAL raw `sqlite_master` DDL digest, complete non-internal object-inventory
digest, and object count in one coherent claim-time read. The observed values
are persisted unchanged on both K and P as diagnostics; they are never
placeholders, compared, or rechecked, and schema structure never produces a v2
`schema_drift` refusal. Genuine inability to observe the schema still fails the
claim with the existing bounded `claim_failed` outcome. The legacy v1
`_release_schema_digest`/`_live_schema_digest`/`_server_evidence`/
`_server_fact_clause`/`_during_attempt_drift_clause` behavior and all callers
retain full-DB fail-closed comparison. Each disposable v1 reference runs the
same thread file and message installers as org startup, including all four
tables and seven indexes. Missing, altered or extra SQL objects still cause
drift. The checked-in full historical schema fixture
`tests/fixtures/authority_v2_historical_schema.json` and reconstruction support
in `tests/authority_v2_historical_schema.py` remain real migration-path test
support; organic `ADD COLUMN` histories, including `agent_enrollments`, require
no special acceptance list.

THR-278 adds the nonunique, nonpartial `idx_audit_log_task_id` in the generic
fresh/upgrade initializer. The legacy v1 independently constructed complete
schema references include that index; missing or unapproved objects still
produce full-schema drift. V2 records the index in actual coherent raw and
inventory digests/count on K/P and remains observed-only. The audit reader
still uses exact `task_id = ?`, ascending audit ID and the original JSON
decoder, preserving literal task/config/thread/artifact scope identities.
Failed-claim/no-candidate attempts remain discoverable with authenticated
housekeeping obligations. A present malformed canonical attempt still fails
whole discovery closed, exact-target/startup returns remain unavailable, and
the accepted-recovery, PID-failure and ordinary Pending sweep branches stay
fenced; workflow-owned recovery retains its earlier independent ordering.
Offline scan timings do not establish live readiness or attribute the separately
unassigned post-discovery interval. Runtime installation/health verification
and compatible-code rollback are documented in the runtime guide.

Checkpoint C3b lands the durable v2 candidate/pin claim and the SEPARATE
claim-audit stages. The Database owns synchronization and the transaction
boundary and adds exactly three additive tables: `authority_policy_v2_candidates`
(K), `authority_policy_v2_pins` (P; its identity equals the candidate identity)
and `authority_policy_v2_candidate_audit` (a closed claim-stage event with a real
candidate FK and an immutable canonical payload; no free-form rationale/model
transcript/credential). The candidate identity is exactly the frozen R2 claim-key
preimage (`APV2C-` + the claim-key digest) and `claim_key` uniqueness prevents a
second candidate for the same causal tuple. This PR's own new
`authority_policy_v2_attempts` stage CHECK is completed to
`admitted|claimed|claim_audited`; no released column is altered, dropped or
reinterpreted and `audit_log` keeps its existing action scope.

`Database.claim_authority_policy_v2_candidate` refuses transaction nesting
with the closed code `transaction_owned` BEFORE it would `BEGIN`, `ROLLBACK`
or invalidate the live owner whenever the caller already owns a transaction —
the caller's transaction and its pending work are left untouched and the two
stage commits stay independent (no merged transaction, no silent savepoint and
no changed R4 durability) — and otherwise runs ONE synchronized
`BEGIN IMMEDIATE` and captures the claim-time schema observation once while the
transaction is held; there is no reference construction or schema recheck. It
re-reads and authenticates the actual immutable admitted result: exact
attempt/root/team/manager/session/result plus `origin_boot_id`/`owner_attempt_id`,
`unfinalized`/`admitted` state, the single authenticated `admitted` audit, the
actual task (`in_progress`, null `block_kind`, null `cancelled_at`, current
owner/session), the causal result row/task/agent/session AND its normalized body
(the persisted `_manager_self_evaluation` carrier must re-hash to the admitted
`assessment_digest`; the CRD is only the row-identity digest), the immutable
launch binding, the pinned release/activation/selector identity through its own
pinned epoch (a later legitimate activation never replaces or invalidates an
older pin, and corrupt/mixed pinned history refuses with no fallback to today's
policy) and the resolved provider/executor/model. Claim also freezes the ACTUAL
claim-time schema evidence (raw/inventory digest and object count) and bounded
read-only permission-surface evidence — read through the narrowly scoped
server-side reader bound on the Database as `reader(agent)`, never a
caller-supplied allow/deny boolean or precomputed digest — onto BOTH K and P;
an unbound/read-failed/malformed read fails closed and can never become a
sentinel digest, and these evidence columns are not claim-preimage inputs. The
applicable mechanical
eligibility predicates — revisit lineage, active chain/fanout, blocked job,
successor root and the revise-budget ceiling — are re-derived from the persisted
task row; no caller boolean substitutes for a server fact, and the legacy
adverse-review/partial-work/raw-DDL `_server_fact_clause` diagnostics are never
a v2 veto or a phrase/clause unlock. On success it inserts K+P and advances J to
`claimed`, preserving R and a0 and NOT appending the a1 claim event.

A separate second transaction (`audit_authority_policy_v2_candidate_claim`)
RE-AUTHENTICATES the complete evidence instead of trusting K/P — the causal
result row/body, immutable binding, authenticated pinned release/activation/
selector prefix, the full candidate/pin/attempt/release/binding joins
(provider/executor/model/version/digest/boot/owner), the prior required a0 and
the current task ownership/cancellation — and rechecks the ORIGINAL frozen
claim-time permission evidence under its owned transaction (no
recapture-and-rebaseline). The schema observation remains diagnostic and is not
compared or rechecked. It inserts exactly one candidate claim event plus the
required `claim_audited` result-stage evidence and advances J to `claim_audited`
atomically. A failed claim leaves J admitted/a0 with no K/P; a failed claim-audit
preserves the claimed K/P with no a1. An owned-stage failure, a genuine
cancellation/replacement, or a permission-drift refusal by the authentic
uninterrupted owner poisons the winning token so a later retry cannot become a
fresh authority; an unauthorized/stale/duplicate contender (wrong boot, wrong
owner, wrong tuple, second connection, duplicate call, transaction-nesting
refusal) is classified before liveness and never poisons the winner. Refusals return only a bounded
`AuthorityPolicyV2StageOutcome` with a closed refusal code: this checkpoint
performs NO refusal housekeeping and NO evaluation/consume/envelope/finalization,
does not mutate tasks into Pending/Escalated, and the later THR-229
refusal-housekeeping consumer owns any durable refusal/settlement. The
admission-audit authentication is scoped to exactly one authentic `admitted`
event inside its own stage, so later legitimate stage events never invalidate
the single immutable a0; exact CLI/HTTP transport retries after progression stay
read-only success and a changed client payload still refuses. `AuthorityPolicyStore`
exposes only thin forwarders (`claim_v2_candidate`, `audit_v2_candidate_claim`,
`bind_v2_permission_surface_reader`, the authenticated K/P/a1 readers) and never
commits or nests. The shipping
authority hook remains fail-closed (ESCALATE) until the complete
consumer/refusal/finalization path lands.

### Current authority terminal selection and job custody (THR-328)

The historical checkpoints below retain their original evidence. Current hook
selection authenticates immutable consumed J/R/K/P/V, causal escalation and BOTH
halves of a0–a3 before reading stored V; no applicability is recomputed. Only
`continue_applies` with no diagnostic reaches the existing E/N/D finalizer and
post-final settlement/publication/adoption/spend/ack owners. Reentry at
`consumed_audited` selects directly; incomplete interrupted prefixes remain
refusal-only. Finalized refused/owner_lost reentry authenticates the terminal
set through the real owner, rather than trusting J's label.

Authentic `escalate_applies`, `neither_apply`, `uncertain` and `invalid` with
matching missing/null/malformed assessment diagnostics use the single existing
J/task/exact-Q refusal transaction and the closed code `policy_no_continue`.
Binding mismatch/corrupt evidence stays machinery refusal. The writer rechecks
policy eligibility independently, retains first genuine failure obligations,
exact Q and cancelled/replaced winners, and commits all terminal effects or
retains the prior set. Opaque failure/uncertain COMMIT retains original custody;
rollback or subsequent best-effort obligation-recorder failure cannot replace
the original exception. Recorder failure retains secondary persistence/custody
uncertainty; neither an attempted recorder nor an uncertainty note certifies a
durable obligation, successful cleanup or COMMIT. Consumed-proof reads
preserve that first cause through failed rollback on the same connection; a
successful read returns V only after successful cleanup.
Nested terminal decoder/binding/obligation handlers retain their caught primary
through failed rollback; successful cleanup still returns the original bounded
identity refusal. Startup receives that original writer error and the actual
cleanup failures.
The six pre-final stage writers and the continuation, settlement, publication,
admission, spend, dispatch and result-present fingerprint transactions retain
their existing ordinary-error catches. Secondary rollback or refusal-recorder
failure rethrows the same primary on the captured original connection; clean
rollback retains each owner's existing rethrow or bounded-pending handling.
Opaque primary errors keep their existing propagation, without broadening
those primary catches. Failure of a diagnostic note cannot replace the primary.
The six pre-final stages, final continuation and terminal refusal owner require
an available initial ownership read before fresh mutation. An ordinary failure
of that read escapes as the same error; it cannot be cached as False while a
later authenticator succeeds and writes. The stage/final entries stop before
BEGIN; terminal refusal stops before writes in its original transaction and
retains the original error through failed cleanup. Missing registration or a
durable mismatch remains unauthenticated, never guessed ownership. Diagnostic
classification retains its bounded handling. Historical terminal replay and
old-boot/failed-owner/obligation housekeeping still require no new live token.
An ordinary failure at any of the six pre-final stages or the final continuation
marks the already authenticated owner for refusal-only housekeeping and revokes
its live token before rollback or obligation persistence. Authentication requires
live registration plus the matching durable owner/boot; caller transactions,
foreign contenders and intentional duplicate refusals cannot poison the winner.
Later restoration of autocommit on the same connection cannot restore that
continuation capability. These local markers supply no durable obligation,
successful rollback or COMMIT proof; opaque primaries keep their existing catches.
Hook error-handling and consumer refusal tails likewise preserve their active
primary if a secondary observation, audit, refusal or logger fails. This includes
the publication request, enqueue classifier and dispatch gate before the protected
admitted body. Successful logging retains their original skip/refused/best-effort
handling. Startup
retains the original error in its existing unsafe wrapper's causes when a
later check detects unsafe custody. Ordinary startup fallback remains ordinary
fallback after successful checks. Native inner/outer cleanup is still attempted,
but cannot replace an escaping consumer failure; cleanup without a primary
retains its existing failure behavior. Intentional handled control outcomes
remain distinct from an escaping primary, and no whole-runner isolation follows.
Startup can classify a fully consumed no-grant with authentic current context,
but old-boot continue never gains live capability. Startup matches the writer's
actual returned code.

Policy-terminal pending is `v2_refused/status=housekeeping_pending` with null
disposition; it cannot enter ordinary escalation, recovery reconciliation,
dispatch acknowledgement or postcommit tails. Bare machinery `v2_pending`
retains its existing fallback. Only the fresh committed terminal writer surfaces
the original parsed human reason/summary. Replay/zombie policy proof requires
the same immutable consumed prefix without live token/today's selector equality;
ordinary evidence requires no exact Q, while recovery evidence requires one
matching task/agent/session/result/result-session Q in `callback_consumed`.
Both deny an unrelated live claimed/callback_accepted Q and retain unrelated
settled history. The terminal replay and policy zombie proof share the read-only
receipt classification before any zombie marker/audit write. Old
machinery-refusal reading still tolerates its genuinely missing failed
continuation evidence. No replay repairs missing proof or repeats notification.
Root audit keys/task note remain closed; nonroot escalation retains FAILED to
parent through its existing pre-hook route, without invented child K/V.

Policy readers leave retained wait bytes unchanged. Ordinary resume clears
the current fields and records the IDs in the resume receipt. A later
ordinary claim can clear [proven old residue](../specs/2026-05-28-task-blocked-by-job-design.md)
without changing prior results or receipts. V1 checks wait history and
outstanding jobs at evaluation and in the final writer. With either retained
or NULL IDs every live v2 stage and final boundary reads exact
terminal owned jobs AND all task-owned jobs, exhaustive validated
`ProducerAdmissionStore.history_uncommitted()` including every older attempt,
strict bound Pause root/control/journal and actual native-owner contradictions.
Jobs join `('job', id, id)`, original agent/task/SID/preparation/occurrence and
immutable submission/preflight evidence; lifecycle audits scope task_id to the
job ID, submission/preflight audits to its task. A later resumed manager SID is
not the original job SID. No missing/foreign/malformed history, absent live
registration, process exit or native-layout absence grants clearance.

The real automatic preflight producer can qualify only after its original
successful settled no-launch finish, with no attempts/deferred/failed cleanup/
UNKNOWN or retained owner. The otherwise-authentic unheld split after terminal
preflight/Pause removal but BEFORE native finish denies specifically at custody.
Launched settled-but-nonquiescent and any unresolved older attempt deny too.
These reads settle nothing and grant no new budget, Pause or lineage exception.

Common completion AND accepted-recovery entries observe the original connection
under the existing DB RLock before their FIRST classifier/read/audit/effect.
Ambient ownership returns private string-compatible `lost_owner` with
`status=housekeeping_pending`, null disposition and caller_transaction_owned.
It denotes unconsumed custody, not an owner-loss event. Run-step/recovery tails
propagate it without success/fallback/requeue/worktree effects; the existing
reaper discriminator skips clearing. Lower public/direct-v2 hooks and terminal
writer guard their own entries independently. Closed/replaced/unusable connection
and opaque errors never become autocommit success or trigger a replacement
connection/diagnostic writer. This entry observation is not a lock across async
work or a whole-runner/sweep sentinel guarantee; original native finally owners
retain their own strict transaction/cleanup contract.

New readers preserve old history/meanings; old typed binaries reject the new
closed code. Rollback is compatible-code-only, with old consumers drained; SQL
shape and unchanged policy digest do not promise downgrade compatibility.
C1–C9 behavior NOT RUN; native/sentinel/causal/rollback PROOF NOT RUN, no new
harness/venue. Integration SKIPPED THR211seq270/271 + THR243seq42, Python units
RETIRED. Source/static delivery supplies no loaded/live acceptance.

Checkpoint C3c lands the four accepted pre-final evaluation and single
consumption stages: `evaluate_authority_policy_v2_candidate`,
`audit_authority_policy_v2_candidate_evaluation`,
`consume_authority_policy_v2_candidate` and
`audit_authority_policy_v2_candidate_consumption`. The Database owns each
synchronized `BEGIN IMMEDIATE`/commit/rollback and each method refuses caller
transaction nesting with the closed code `transaction_owned` BEFORE it would
begin, roll back or invalidate the live owner, so the four R4 durable boundaries
stay separate and the caller's pending work survives. The additive
`authority_policy_v2_evaluations` (V) table stores exactly one immutable
evaluation per candidate whose identity equals the candidate ID; it holds the
derived clause-free outcome, the admitted assessment digest and either the
bounded sanitized assessment evidence or the honest invalid-assessment
diagnostic code. The attempt stage CHECK/transitions are completed to
`admitted|claimed|claim_audited|evaluated|evaluation_audited|consumed|consumed_audited`,
the candidate audit gains the `evaluated`/`consumed` closed events, and the
candidate table gains a forward-only `created -> evaluated -> consumed`
lifecycle guarded by a precise trigger: every identity/frozen-evidence column
stays immutable and only the lifecycle stage may advance. The evaluation
transaction re-reads the persisted sanitized `_manager_self_evaluation` carrier,
validates its full bound identity and both assessments, derives the outcome ONCE
through the existing pure `derive_authority_policy_v2_assessment_outcome` (a
diagnostic carrier stays `invalid` and is never invented into a valid
assessment), inserts one V and advances K/J atomically; the separate evaluation
audit appends one candidate `evaluated` event plus the `evaluation_audited`
result-stage evidence and advances J without re-deriving the outcome;
consumption re-authenticates a0+a1+a2 and the stored V and CASes K/J to
`consumed` exactly once with no second model call; the consumed audit appends
one candidate `consumed` event plus `consumed_audited` evidence. Earlier
committed stage evidence survives every later failure and the shipping authority
hook remains fail-closed (ESCALATE) until the later THR-229
refusal/reaper/recovery/finalize/settle/publish/admit/spend consumer and the
editable-pair editor/browser path land and merge.

The C3c correction tightens the four pre-final boundaries without changing the
accepted table/identity contract. First, BOTH halves of every required prior
stage audit are authenticated at every public evaluation, evaluation-audit,
consume and consumed-audit boundary: exactly one closed
`authority_policy_v2_result_stage` `audit_log` event for each required stage
(`admitted`, `claim_audited`, and — from consumption onward — `evaluation_audited`)
with the exact closed payload key set, the immutable attempt identity, the
candidate ID for the later stages and the required `unfinalized` finalization
marker, alongside the sibling `authority_policy_v2_candidate_audit` event. The
audit created by the transaction currently running is never required, `a0`
admission replay stays scoped to `admitted`, and a missing, duplicated, mutated,
foreign-candidate, extra-key or malformed event is a bounded refusal that writes
no V/audit/advancement and never repairs by reinserting. Second, the persisted
manager decision is inspected separately from its dual assessment: the
`decision_json.action` must be the accepted root escalation action `escalate`, so
a missing/malformed/non-escalate decision (ordinary `delegate`/`supersede`/`done`
etc.) or a decision drifted between stages refuses the continuation path while
`_server_fact_clause` prose, clause/candidate preimages and legacy v1 behavior are
untouched. Third, the retained current mechanical eligibility — root-only, task
ownership/cancellation, active chain/fanout, blocked job, revisit/successor
lineage and the current server-owned `max_revise_rounds` ceiling against the
persisted `tasks.revision_count` — is re-derived from the authenticated persisted
state at every stage boundary (the scalar ceiling is threaded through the
existing `authority_policy_v2_claim_eligibility(orch)` seam, never an invented
allow boolean), not only once at claim; ordinary `REQUEST_CHANGES`/partial-work
diagnostics and valid historical DDL remain non-vetoes.

Checkpoint C3d1 lands the accepted terminal pre-final refusal and exact
recovery-receipt housekeeping. `AuthorityPolicyV2Attempt` may now finalize as
`refused`/`owner_lost` with a closed `refusal_code` while retaining its greatest
committed `stage`, exact immutable identities and canonical evidence; an
unreleased forward-only trigger makes a finalized attempt terminal (it can never
reopen or advance), and the candidate-audit closed event set gains `refused`.
`Database.finalize_authority_policy_v2_attempt_refusal` owns ONE synchronized
`BEGIN IMMEDIATE` transaction over exact J/R, the current task and the optional
exact recovery receipt Q, refusing caller transaction nesting with
`transaction_owned` BEFORE it would begin, roll back or invalidate the live
owner. It authenticates the immutable ATTRIBUTION (exact causal result
row/root/agent/session and the immutable launch binding, plus the attempt and any
candidate reference) FIRST, before any terminal success or receipt
classification, and never the failed CONTINUATION evidence whose absence caused
the refusal (a missing stage audit, a drifted assessment/decision or frozen
permission-surface drift is not required and is never reconstructed). For the
still-current causal owner (`in_progress`, null `block_kind`, not cancelled) it
writes the closed refusal result-stage event, a candidate `refused` event if K
exists, the normal `escalation` audit and the bounded `completion_report` refusal
audit, then CASes the task to `escalated` and J to `refused`; if Q is
`callback_accepted` and exactly matches
task/agent/recovery session/accepted result/session it is settled to
`callback_consumed` in the SAME transaction, and an explicit recovery assertion
with no actual matching Q fails closed (`receipt_missing`) instead of
manufacturing recovery-shaped evidence. Ordinary callbacks keep Q absent and
genuine ordinary absence stays ordinary by minting only ordinary completion
evidence.
A cancelled/terminal/replaced owner preserves the winning task row exactly and
records the old attempt `owner_lost`/`cancellation` disposition and audits,
settling only an exact obsolete matching Q. No successor/new root, envelope,
notification, dispatch generation or queue effect is created, and raw model prose
never enters a bounded refusal diagnostic. Live-owner safety binds the trusted
current daemon-process identity through `bind_authority_policy_v2_process_boot_id`
(never a caller allow boolean): only the authentic in-memory owner token, an
old-boot attempt, or a server-written durable failed-stage obligation may
finalize; a same-boot attempt with no token (a second Database instance) cannot
prove the winner is dead and returns bounded `housekeeping_pending`. Owned-stage
failure paths record that durable obligation before poisoning the token, and no
process-local liveness is reconstructed on reopen. A failed refusal transaction
is refusal-only: it rolls the WHOLE terminal transaction back, preserves the
original exception truthfully, and — only when the caller presented the exact
authentic live-owner token — poisons that token (prohibiting any later
claim/evaluate/consume/audit advancement and final mint) and records the same
bounded best-effort durable obligation; a process-local failure-ownership marker
keeps safely attributable housekeeping retry possible even when the durable
diagnostic could not be written, and it is never reconstructed from durable
UUIDs. Malformed/foreign/nested/duplicate contenders are classified before
poisoning and never poison or finalize a valid winner. Already-finalized attempts
return a read-only `already_refused` exact replay only when the complete
identity-scoped terminal evidence set authenticates as ONE closed set — the exact
causal result/root/manager/session and immutable launch binding authenticated
FIRST (never the failed continuation body/assessment), the refusal result-stage
event, exactly one bounded completion audit (a duplicate/conflicting code is not
filtered out of the uniqueness check), the normal escalation audit for the
still-current-owner `refused` outcome (never required for the `owner_lost`
outcome that preserves a different winning task), and the candidate `refused`
audit when K exists; deleted, duplicated, mutated, conflicting or malformed
terminal evidence is never repaired and mints no second audit. Receipt identity
comes from a real Q: an explicit `recovery_session_id` with no actual matching Q
fails closed with the bounded `receipt_missing` pending code and fabricates no
recovery-shaped completion evidence, a genuine ordinary absence stays ordinary,
and when the stored completion carries the exact recovery fields the replay
additionally requires the exact `callback_consumed` Q with the exact
task/agent/recovery-session/result/result-session tuple (a
deleted/transition-only/replaced Q is missing evidence, never "ordinary"). Callable
read-only discovery (`list_authority_policy_v2_unfinalized_attempts`,
`get_authority_policy_v2_housekeeping_target`) surfaces unfinalized attempts
including a failed claim with no K, and the durable J/R or recorded obligation
remains discoverable after a refusal transaction failure. The store exposes thin
forwards and never commits. The shipping authority hook remains fail-closed; the
later publication/admission/spend transitions and
the startup/reaper/run-step automatic discovery wiring remain separate units, so
the dual-text feature remains unaccepted.

THR-277 supersedes C3d1's root-only terminal wording for structural children.
The refusal transaction authenticates exactly one of two complete shapes: a
root retains the existing `escalation` audit and `escalated` task, while a
non-root writes `authority_v2_refusal_task_failed` and becomes terminal
`failed` before its ordinary or recovery-owned FAILED tail wakes the parent.
Startup classifies only `admitted` attempts from the exact causal result via
the shipping completion reconstruction/parser; blocked and parsed
non-escalate results receive zero writes and no fence. Missing/unreadable
evidence, parser-unavailable callers, later stages, and parsed escalation keep
the fail-closed refusal path. No schema or task-status value changes.

#### Founder escalation admission and settlement (THR-460)

Every fresh agent-authored `escalate` by a structural root task owner,
including a worker, requires completed status and a closed `decision.escalation`.
The CLI and HTTP endpoint accept the same five strict strings in every org.
The daemon trims each, rejects blanks and whitespace-normalized copies,
and LF-joins `trigger`, `blocked_work`, `authority_gap` into `decision.reason`.
`output_summary` (file `summary`) must begin with `decision_requested`, LF,
`recommendation`, then optionally two LFs and verbatim context. Supplied
nested reason or summary must match. This cannot establish truth, detect a
paraphrase or grant authority. Verify the causal result ID, outcome and time.
Use the [completion example](../../runtime/skills/bundled/start-task/SKILL.md).

The explicit decision must reconstruct. A JSON-only escalation, a broken
escalation over another JSON action and a blocked escalation all receive
400 `invalid_escalation` after independent checks. An explicit valid other
action still wins. An accepted report lacking actionable intent keeps its
diagnostic path. Non-root escalation fails the child and wakes its parent.
An old prompt without an accepted result submits fresh. Persisted results,
including historical JSON decisions and ordinary v2 audits, keep their
original replay and consumption contracts.

Each refused org/task/agent/session/step has one `escalation_refused` audit
with field paths only. It carries no policy decision, result or new power.
Only deliberate correction in the same live ordinary session can win. Do
not retry after uncertain transport. A committed escalation survives provider
error. Unanswered refusal on definitive close atomically commits the root
status, diagnosis and linked `authority_hook` with outcome `not_applicable`.
Cancellation and replacement retain priority. Genuine omission keeps THR-247.
A claimed recovery fences the origin before publication. Refused recovery
allows no correction and retains its original 120-second deadline. The
handoff retires that exact unaccepted claim as `superseded` on early
displacement, `expired` at expiry or `restart_settled` after interruption.
Confidence must be between 0 and 100 on the first submission and on a
correction. An unreadable historical root completion stays immutable. The
consumer surfaces an automatic diagnosis for the exact ordinary owner.
A truncated risks or waiting-job list does not erase a result fingerprint.
Pause and launch arbitration check the exact callback ID. The consumer
reconstructs the stored row and rechecks its bytes under the diagnosis
writer, using the pinned result for an accepted recovery. Keep the
original bytes and any accepted recovery receipt. Only detail can display
an unreadable list as null. The shared result reader stays strict. A
truncated list invalidates the entire scratch selection and leaves the
private snapshot without usable result evidence, even on repeated reads.
An existing v2 attempt keeps its policy disposition. No decoding failure
creates another result or supplies proof of success.

[Founder Continue](contracts/task-orchestration.md#founder-continue-thr-461)
checks the exact episode and eligibility under the same writer that commits
the pending task and its resolution receipt. Publication follows lock release.

Founder Continue permits ordinary readmission after settlement when no
active v1 continuation envelope, reserved v2 generation or accepted recovery
still owns the turn. A valid Continue clears the old producer's zombie flag
so a new session gets its own first observation and TTL. A v1 envelope
cannot charge a later manual turn for a missing decision. An admitted generation
cannot retire without the real reserved result and an authenticated spend
while in progress. An unanswered invalid request or an interrupted result
already escalated on that turn leaves the fence intact. Continue then returns
409 with a remedy before changing the task or recording a resolution.

#### Current-episode refusal reason projection

Ordinary structured escalation commits its status and causal audit with
result and session IDs in one writer. V2 refusals keep the original
`authority_v2_refusal`, refusal code and attempt ID. Read the exact
attempt and result for that root, manager and session, even if interruption
preceded step logging. Missing proof shows only automatic text. Historical
unattributed reads use the newest 256 exact-task escalation and step rows
bounded by consecutive escalation IDs. Never borrow a prior structured
request or a later unrelated result. Resolved tasks have no current group.

Read only the current episode's payloads within a 4 MiB allowance and
bound the result by stored bytes, including JSON escaping. If proof cannot
fit, show a task-specific diagnostic. A new composed cause must also fit
the mandatory 4 MiB task row. Count the retained text and allow 1 KiB for
other fields and record overhead. Otherwise use the same invalid-input
correction and unanswered-refusal handoff. Existing results stay immutable.

For display, authenticate a refusal once against at most 256 exact-root,
manager result-stage records of up to 16 KiB each. Check one additional row
for overflow. Exhaustion, duplicate admissions or ambiguous evidence suppress
authored fields. The authority writers and replay readers retain their full
proof requirements. A historical JSON-only cause also requires the matching
step number, action and reason in this episode. It supplies no structured ask.
The refusal-code explanation map is server-owned,
covers the complete closed housekeeping refusal vocabulary, and falls back to
the raw code for forward compatibility.

Checkpoint C3d2 lands the accepted R4 finalize and settle-receipt steps 1-2 on
the same unmerged draft PR, adding exactly the three remaining approved additive
tables. `authority_policy_v2_continue_envelopes` (E) is unique by candidate and
repeats/authenticates the complete pinned tuple; its identity is exactly
`APV2E-` + H({"candidate_id":C,"kind":"continue_envelope"}) and it is inserted
ACTIVE, with only a forward-only active -> consumed lifecycle (the later spend
unit owns that transition). `authority_policy_v2_recovery_notifications` (N) is
the continuation generation G, identity exactly `APV2N-` +
H({"envelope_id":EN,"kind":"continuation_notification"}), unique by envelope and
by exact causal tuple, carrying the closed
`needed|publishing|published|admitted|settled|invalidated` lifecycle,
publication attempt/boot/lease and a nullable reserved next session.
`authority_policy_v2_root_dispatch` (D) is keyed by root, names one generation
with `pending|admitted|retired`, preserves the expected causal owner/session and
admits only one non-retired generation. ONE
`Database.finalize_authority_policy_v2_continuation` synchronized
`BEGIN IMMEDIATE` transaction requires J unfinalized/`consumed_audited`, the
consumed K, the exact P/V joins, the persisted V `continue_applies` outcome
(never re-derived and never a second evaluator call), the original uninterrupted
process-local winning owner, an eligible current root/task and BOTH halves of
a0/a1/a2/a3 with full closed key/type/value/cardinality checks. It inserts the
active E, the final candidate/task/hook and closed `continued` result-stage
audits, the N `needed`, the D `pending(G)`, changes the task to
Pending/null `block_kind` preserving the causal owner/session, and CASes J to
`continued`. D is inserted when absent, or CASed from its EXACT retired previous
G only; a pending/admitted pointer, an existing live v1 envelope or an existing
v2 envelope for the candidate is never replaced. A required audit/insert/update
failure rolls the whole final transaction back, retaining the previously
committed consumed K/P/V/a0..a3 and the in-progress task; a genuine finalization
failure poisons only the authentic winning owner and selects C3d1 refusal-only
housekeeping (durable failed-stage obligation plus a process-local safe fallback
when that diagnostic cannot be written), and no remint, re-evaluation or reopen
follows because persisted UUIDs never restore liveness. Exact successful causal
replay authenticates the final evidence read-only (`already_continued`) or goes
to post-final housekeeping; it never allocates another E/N/D, spends E or resets
N, and a later legitimate selector activation never invalidates the pinned final
tuple. A SEPARATE `Database.settle_authority_policy_v2_continuation_receipt`
transaction/read authenticates the complete final J/K/P/V/E/N/D and final
audits/attribution before settlement. A genuine recovery requires the REAL exact
root/agent/recovery_session_id/accepted_result_id/accepted_result_session_id Q
and CASes `callback_accepted` -> `callback_consumed` together with the required
closed completion and `authority_policy_v2_recovery_settled` audits; an
already-`callback_consumed` exact Q independently authenticates the complete
existing settlement/final evidence read-only and returns `already_settled_exact`
(a transition-only false return is never treated as absence and missing evidence
is never synthesized); an explicit recovery assertion with no matching Q returns
the bounded `receipt_missing` pending code and mutates nothing; and a genuine
ordinary absence stays ordinary and requires the real ordinary completion
evidence at the accepted completion-consumer seam instead of a fabricated
recovery-shaped completion. Identity-scoped audit rows are enumerated before
closed-payload checks so a different code/discriminator cannot hide a duplicate.
A failed settlement retains Pending/E/N/D/J and `callback_accepted` and permits
ONLY exact settlement retry, never policy work or a mint. The store exposes thin
forwarders (`finalize_v2_continuation`, `settle_v2_continuation_receipt`,
`get_v2_continue_envelope`, `get_v2_recovery_notification`,
`get_v2_root_dispatch`) that never commit. Publication, generation admission,
envelope spend, the startup/reaper/run-step wiring and the production
authority-hook continuation remain separate units; the shipping hook still
fail-closes to ESCALATE and the dual-text feature remains unaccepted.

In the shipping automatic hook, a bounded non-success finalization return is
recorded best-effort as an `authority_hook` `capture_failure` carrying its
closed status and reason before the unchanged `final_commit_failed` refusal
housekeeping runs. A raised finalizer exception retains its existing distinct
raised-exception diagnostic and the same refusal code.

C3d2 correction (same unmerged draft PR). The exact post-final causal replay and
settlement now authenticate the COMPLETE durable evidence read-only through ONE
shared post-final authenticator — the exact J/R/K/P/V joins, the authentic
immutable binding plus pinned release/activation/selector history, the persisted
assessment/decision identity, the consumed candidate/evaluation, BOTH halves of
a0..a3 and the complete final E/N/D + final audit set — while deliberately NOT
requiring the pre-final live-owner token, an `in_progress` pre-final task, a
fresh mechanical-eligibility re-derivation or today's selector equality, so a
legitimate finalized replay/reopen authenticates without restoring a live
pre-final owner, re-evaluating or reminting. A deleted, mutated, duplicated or
foreign admitted/prior-stage audit, or a changed `task_results` session/decision,
returns bounded pending/refusal read-only with no Q/audit/allocation change even
on reopen; settlement additionally authenticates the actual Pending causal
owner/cancellation and the E/N/D stage. Settlement audit contents are bound
value/type-sensitively (`true` never equals integer `1`) to the exact
authenticated attempt/candidate/envelope/notification/generation/result/root/
agent/session and the actual persisted completion projection, and potentially
identity-related completion/settled rows are enumerated BEFORE discriminator
filtering so malformed/conflicting/duplicate rows cannot disappear into an
apparent absence (unrelated genuine historical sessions are never duplicates);
corruption refuses read-only and a consumed Q stays consumed. Initial
`callback_accepted` settlement validates the coherent pre-state — no
settlement-owned completion or settled evidence for the exact result — before
its atomic Q+completion+settled write, and targeted per-boundary failure
injection proves rollback retains the accepted Q and every prior final row for
one safe exact retry. Ordinary completion evidence is now scoped to the actual
causal result/session: the real `Orchestrator._log_step_result` producer adds the
v2-only `_result_row_id`/`_result_session_id` attribution at the completion seam
(the v1/legacy path and `AuditLogger` bytes are unchanged), so a legitimate
earlier manager completion no longer blocks a valid current result and an
identical old-session body can never stand in for the current event.

C3d2 evidence-classification correction (same unmerged draft PR). Every
potentially related completion/settled audit row is enumerated from FIELD
PRESENCE before any closed typed comparison. A present recovery marker,
result-session or settled causal identity (attempt/candidate/envelope/
notification/generation/result/session) that matches the exact current
result/session OR is malformed (`null`/bool/int/list/string) makes the row
related; a non-object body is opaque and never ordinary absence; only a row
whose every present identity is well-typed and provably a DIFFERENT value is
independently unrelated. A recovery-shaped completion row is one carrying the
`_recovery_session_id` key OR the settlement-only `result_id`/`session_id` keys
(never the ordinary `CompletionReport` producer payload), so removing the
marker key cannot turn a settlement completion into ordinary absence while the
legitimate ordinary producer audit and the recovery-owned evidence still
coexist. Exact settlement and replay refuse read-only on a
malformed/conflicting/duplicate related row with zero Q/audit/allocation
change. The ordinary settlement branch no longer vetoes on the mere existence
of ANY root/manager receipt: a receipt blocks ordinary completion only when a
recovery/origin/accepted-result session or accepted-result identity matches the
current result/session or is malformed, or its state is nonterminal/unknown; an
unrelated ESTABLISHED TERMINAL receipt
(`callback_consumed`/`superseded`/`expired`/`restart_settled`) whose every
identity is well-typed and disjoint neither supplies current authority nor
vetoes ordinary completion and remains byte-for-byte unchanged. Explicit
recovery without an exact Q still fails `receipt_missing`/`identity_mismatch`;
no Q, audit, synthetic settlement or historical row is rewritten.

Checkpoint C3d3a lands the accepted R4 publish step-3 storage seams on the same
unmerged draft PR: callable, Database-owned authenticated notification discovery,
publication claim, acknowledgement, bounded queue-failure bookkeeping and
generation invalidation. It adds NO table and changes no released column or
overloaded meaning; it completes only this PR's existing unreleased N/D state
and evidence columns. Discovery
(`Database.list_authority_policy_v2_publication_targets`) is a READ-ONLY listing
of every `needed`/`publishing`/`published` notification whose current root
dispatch is `pending(G)`, independent of whether a recovery transition just
happened; it deliberately includes live-lease and exact already-consumed-receipt
rows because actual reclaim eligibility belongs at claim. The claim
(`Database.claim_authority_policy_v2_notification_publication`) refuses caller
transaction nesting with `transaction_owned` before it would `BEGIN`/`ROLLBACK`/
invalidate the owner and otherwise runs ONE synchronized `BEGIN IMMEDIATE` that
re-authenticates the complete post-final evidence, the actual Pending/null
`block_kind`/not-cancelled causal owner/session and the pointer G; it CASes
`needed -> publishing` or reclaims `publishing`/`published` ONLY after the bound
daemon-process identity differs from the persisted publisher boot (verified
death/restart) or the 30-second server-clock lease expired — never a caller
allow boolean and never elapsed time alone to declare a still-live publisher
dead — then increments the bounded positive publication attempt (overflow
refuses), records the bound boot/lease, keeps the canonical row/columns
consistent and appends exactly one closed `publish_claimed` audit for the exact
G/P in the SAME transaction. A failure restores the previous state/counter/lease
and appends nothing, and a live duplicate or wrong tuple is a bounded refusal
that never poisons the winner. The acknowledgement
(`Database.acknowledge_authority_policy_v2_notification_publication`) requires
the exact G/boot/P and state `publishing`, authenticates the retained closed
claim audit and the Pending causal owner, CASes to `published` with exactly one
closed `published` audit atomically and returns an exact read-only retry; a stale
P/boot never acknowledges or resets a newer claim, and an
`admitted`/`settled` notification whose consumer outran acknowledgement is never
returned to `published` (only a `publish_returned` observation for the exact
prior P would be eligible, and until the real generation-admission producer
exists that evidence cannot be authenticated, so the path refuses fail-closed
with `admission_evidence_missing` and zero mutation). The failure bookkeeping
(`Database.record_authority_policy_v2_notification_publication_failure`) keeps
the monotonic attempt number, clears the publisher lease so the notification
stays safely reclaimable and appends one closed `publish_failed` audit; if
recording fails the prior publishing lease/state survives reclaimable. The
invalidation
(`Database.invalidate_authority_policy_v2_notification_generation`) authenticates
the complete post-final evidence while allowing the root pointer to have
legitimately advanced to a replacement generation, atomically marks the exact
old G `invalidated` and retires D ONLY while it still names that G with one
closed `invalidated` audit; it never mutates a cancelled/terminal/replacement
task, retires replacement generation B, resets N to `needed`, spends E or
creates any escalation/notification-routing side effect, and a failed audit rolls
its own invalidation changes back. None of these writers performs a queue call.
`AuthorityPolicyStore` exposes thin forwarders (`list_v2_publication_targets`,
`claim_v2_notification_publication`, `acknowledge_v2_notification_publication`,
`record_v2_notification_publication_failure`,
`invalidate_v2_notification_generation`) that never begin/commit/rollback. The
prerequisite ordinary-evidence correction is included:
`_v2_completion_row_is_ordinary_related` now evaluates EVERY present causal
reference before declaring a completion row independently unrelated, so a
well-typed-but-DIFFERENT result id can no longer veto a surviving exact or
malformed session reference; the Cartesian relatedness matrix lives in
`tests/test_authority_v2_finalization_settlement.py` and the publication seams
in `tests/test_authority_v2_publication_bookkeeping.py`. Production automatic
publication and generation admission remain the NEXT unit: the real publisher
plus the non-bypassable generation-admission/fallback fences, envelope spend,
the startup/reaper/run-step discovery wiring and the editable-pair
editor/browser path remain unimplemented and these storage methods alone confer
no launch authority.

The C3d3a correction (same unmerged draft PR) hardens those publication seams
before any production publisher exists. Every publication writer first requires
a read-only SETTLEMENT PROOF: the real ordinary completion evidence for the
exact causal result/session (only while no potentially related recovery receipt
blocks it) OR the exact real `callback_consumed` Q for this root/agent/recovery
session plus BOTH complete settlement audits. The exact-recovery branch requires
the ONE potentially-related receipt to BE that exact Q, so a second related,
malformed or nonterminal receipt is a conflict that a single exact Q can never
hide, while an unrelated established-terminal receipt stays non-blocking; no
transaction-owning settlement method is called and no Q is transitioned or
fabricated. Reclaim, initial failure recording and the exact failure replay
authenticate the exact retained `publish_claimed` event and every state-required
`published`/`publish_failed` event BEFORE allocating a new attempt or clearing
the lease, so missing, mutated, duplicated or conflicting retained evidence
refuses with no repair-by-reinsertion and a null lease alone is never proof of a
genuine audited failure; a stale caller cannot poison the winning publisher.
Potentially related publication events are enumerated and classified BEFORE any
attempt/generation/P discriminator filtering: a duplicate whose `attempt_id` is
null/missing/mistyped or whose candidate/result/envelope/notification/generation
reference is wrong or malformed is a related conflict rather than an unrelated
row, an opaque non-object body is never ordinary absence, and a row whose every
present causal reference is well-typed and provably different remains
legitimately distinct prior `P` history. The retained history itself is
closed: a generation's `publish_claimed` set must be exactly the contiguous,
duplicate-free `{1..P}` authentic claim events, so an appended row whose only
defect is a well-typed impossible zero/negative/future `P` (or `P` plus a null
generation) refuses instead of masquerading as prior history, while a genuine
earlier attempt stays valid after a real reclaim. Invalidation now requires an affirmative
durable cause read from current state under the same owned transaction — a
cancelled task, a well-typed replacement owner/session, or a root pointer
displaced onto a replacement generation B — so a null/malformed current identity
field alone refuses, a healthy exact owner/pointer stays publishable and
unchanged, and only the exact old G may be retired. The publication-stage
shipping proof is extended in `tests/test_authority_v2_shipping.py`: the fresh
and full historical-migrated real owned-RuntimeDir/two-agent subprocess
CLI -> HTTP -> persisted-result venues drive finalized/exact-settled ->
discovery/claim/acknowledgement, with missing settlement and missing retained
claim refusals; the methods stay dark and the provider launch remains the sole
external-launch double.

Checkpoint C3d3b (same unmerged draft PR) adds the real publication entry and the
atomic generation admission plus its mandatory fallback fences. The publisher
`runtime.orchestrator.authority.publish_authority_policy_v2_notifications`
independently discovers every publishable generation, claims through the
authenticated C3d3a public seam, and ONLY after a winning claim calls the real
`TaskQueue.put_nowait(slug, root, metadata={"authority_v2_generation": G,
"publication_attempt": P})` OUTSIDE any DB transaction, then authenticates and
acknowledges the exact claim; a queue exception uses the bounded audited failure
path, a failed claim performs NO queue call, and `P` is diagnostic while only `G`
is admission authority. `Database.try_claim_v2_continuation_generation` is the
non-bypassable fence: one synchronized `BEGIN IMMEDIATE` re-authenticates the
complete post-final evidence, the settled final generation, the exact tagged token
G, D `pending(G)`, N `publishing` OR `published` (a consumer can outrun
acknowledgement), no prior reservation and the causal Pending owner; it atomically
writes N `admitted` + `next_session_id`, D `admitted(G)`, the task to
`in_progress` with a normal monotonic step increment and the reserved
owner/session, and exactly one closed `generation_claimed` audit, rolling every
field back on any failure. The separate
`Database.settle_v2_continuation_generation_admission` CASes `admitted` ->
`settled` with one closed `notification_settled` audit and grants no launch
authority; only the uninterrupted winning owner that received the reservation
launches with that exact runtime session, settlement audit failure holds dispatch,
and a reopened/replayed path settles exact evidence or reads it back but never
dispatches or repeats admission. Ordinary `Database.try_claim_for_step` now fences
a pending v2 root-dispatch pointer (a root cannot win on status/block_kind alone),
and `run_step` admits a tagged queue item ONLY through the generation claim: a
malformed/present-null/empty/stale/mismatched token refuses without any ordinary
fallback. The consumer-outruns-acknowledgement path now validates the COMPLETE
admitted/settled stage pre-state — the bounded contiguous `{1..P}` claim and
observation history, the exact G/D/next-session reservation and
`generation_claimed` (the ABSENCE of `notification_settled` while `admitted`,
and exactly the authentic `notification_settled` once `settled`) and the genuine
ordinary-or-exact-recovery settlement proof — and classifies every
possibly-related `publish_returned` observation three ways before any
attempt/G/P/boot filtering: zero authentic-related observations permits exactly
ONE insert after every prerequisite authenticates, one byte/type/closed-shape
-correct observation is a read-only exact replay, and any malformed, duplicate,
conflicting, opaque, extra-key or foreign-with-an-exact-reference observation
refuses with the exact prior residue. A false read is never permission to
append, and N/D/task are never regressed. The real
publication/admission venue is proven in `tests/test_authority_v2_shipping.py`
over both fresh and full historical-migrated owned RuntimeDirs through the ACTUAL
publisher -> real `TaskQueue` -> `Dispatcher`/`run_step` -> reserved-session
`_run_agent` -> held external launch, and
`tests/test_authority_v2_generation_admission.py` covers the atomic claim,
settlement, duplicate/two-connection contention, generation negatives, the
ordinary fence and the acknowledgement race. The automatic v2 authority
continuation hook stays fail-closed, envelope spend and the full
consumer/reaper/startup-recovery integration remain later units, and the feature
remains unaccepted.

The C3d3b correction (same unmerged draft PR) makes generation admission and
admission settlement enforce their COMPLETE row/evidence pre-state instead of one
sentinel per symptom. Admission additionally requires the complete retained
publication evidence for the exact generation — the bounded contiguous `{1..P}`
claim history, the bound `P`/publisher boot and every state-required
`published`/`publish_failed`/`publish_returned` observation, each a duplicate-free
closed event classified before any discriminator filtering — and proves the
ABSENCE of any prior related `generation_claimed`/`notification_settled` event; a
deleted, duplicated, preexisting, foreign, malformed, opaque or extra-key row
refuses with the exact prior residue and is never repaired by reinsertion.
Settlement reuses that retained publication evidence plus the genuine
ordinary-or-exact-recovery settlement proof at every boundary, requires coherent
absence of settlement-stage evidence before the first `admitted -> settled`
transition, treats an already-recorded claim/settled event inconsistent with the
current N/D as a conflict, and replays `already_settled_exact` read-only. Every
public writer still refuses caller transaction nesting before BEGIN/rollback.
Focused fault injection now targets the exact N/D/task UPDATE,
`generation_claimed`/`notification_settled` audit and commit boundaries —
including invalidation's LATER root-dispatch UPDATE and reclaim failures that
retain the previous P/boot/lease/claim/failure history — and the fresh AND full
historical-migrated shipping venues add missing-retained-claim and
missing-settlement-proof negatives that launch nothing, preserve the durable
residue and take no ordinary fallback. The admitted/settled acknowledgement
branch is covered by the same complete-pre-state rule (the omitted correction
closed by TASK-8555): a deleted ordinary completion, a preexisting
`notification_settled` while `admitted`, a conflicting current-P
`publish_failed`, and any conflicting/duplicate/malformed/null/wrong-type/
extra-key/opaque related `publish_returned` observation now refuse with the
exact admitted/settled residue and never fabricate an observation, while a
publish_returned audit-insert or commit failure rolls back for one safe exact
retry; the fresh AND full historical-migrated shipping venues add a
barrier-established (never elapsed-sleep) admission-before-corruption
acknowledgement negative that proves the refusal, the unchanged admitted
reservation/N/D and no continuation launch.

Checkpoint C3d3c1 (same unmerged draft PR) lands exactly the accepted R4
next-result spend and its result-keyed READY decision receipt, and nothing more.
`Database.spend_authority_policy_v2_continue_envelope` (thin store forwarder
`spend_v2_continue_envelope`) is ONE synchronized `BEGIN IMMEDIATE` writer that
refuses caller transaction nesting before BEGIN/rollback and otherwise
re-authenticates the complete post-final causal evidence, the exact tagged
generation `G` still named by `D`, the reserved same-root manager session, the
complete retained publication evidence plus the genuine ordinary-or-exact-
`callback_consumed` settlement proof, and the immutable spending result `R2`
(a real `task_results` row for the exact root/agent/reserved session, distinct
from the causal result, whose EXACT normalized report identity — the same
type/field-presence-preserving material projection the shipping callback
admission persists — is derived from the retained row and bound into the durable
`spent` receipt as `report_digest`, with its own authenticated v2 launch binding)
together with the separated proof that ZERO potentially-related `spent` events
exist. It atomically CASes the envelope
`active -> consumed` with `spending_result_id=R2` and `decision_state='ready'`,
the root dispatch `admitted(G) -> retired(G)` and exactly one closed `spent`
(`ax`) audit, retaining the task, `R2`, `N`, `K/P/V`, the causal `J` and every
prior audit byte-for-byte, with NO consumer call, task-status effect, child
creation or queue call. The consumed envelope carrying `spending_result_id` IS
the result-keyed spending receipt (partial UNIQUE index), and `decision_state`
is the closed forward-only `ready|claimed|applied|refused` receipt state; only
the spend-to-`ready` writer ships here and the ordinary decision consumer
(`ready -> claimed -> applied/refused`, the ready->claimed CAS plus decision
audits, and the common run_step/startup/reaper/shipping wiring) remains the NEXT
serial unit. An exact same-R2 retry authenticates the consumed/retired/ready
receipt read-only as `already_spent_exact` (including after a reopen) with no
remint or dispatch, re-deriving `R2`'s normalized report digest from the
persisted row so ANY material report-field drift (a syntactically valid changed
decision body or any summary/status/confidence/verdict/output-path/risks/
wait-ID/local-CI change) refuses; a causal-R replay, a foreign/wrong-session/
malformed/nonexistent `R2`, a missing/null/mistyped generation or session, a
replaced or cancelled owner, a conflicting/malformed/opaque/duplicate/extra-key
`spent` event, a spent-shaped related row whose stage discriminator is
absent/null/mistyped/unknown (a non-`spent` row is skipped ONLY when it is a
recognized other result stage carrying that stage's exact closed key set), a
distinct later `R2` receipt and a stale-`A`-after-replacement-`B` pointer all
refuse with the whole transaction rolled back (envelope active, dispatch
admitted, `R2` retained, decision unapplied). Every distinct envelope
UPDATE, dispatch UPDATE, audit-INSERT and COMMIT failure is proven to roll the
transaction back before one safe exact retry, and two real connections with a
deterministic `BEGIN IMMEDIATE` rendezvous prove ONE spend and ONE receipt/audit.
A later legitimate selector activation never invalidates the pinned generation,
and a post-spend late acknowledgement carrying the ACTUAL retained publication
attempt/boot refuses as bounded `stale_claim` while a post-spend invalidation is
exactly `not_invalidatable`, both with the complete durable residue preserved and
no pointer/task regression. The
method is deliberately DARK (no automatic caller) and produces no launch
authority; `tests/test_authority_v2_envelope_spend.py` drives the healthy,
replay, refusal, boundary, contention and post-spend matrix at the real
Database/store seam, and `tests/test_authority_v2_shipping.py` extends the fresh
AND full historical-migrated owned-RuntimeDir/two-agent subprocess CLI -> HTTP
venue through the actual reserved next invocation and real `R2` callback
admission to an explicit public spend invocation — stage proof with a direct
storage handoff; the C3d3c2 checkpoint above adds the real common-consumer path
end to end over the same venue (existing spend -> claim -> real normal decision
effect -> applied, plus a zero-entry failed-spend case, a post-effect
acknowledgement failure whose effect survives a reopen refusal, and the migrated
venue) — including a deterministic spend-audit
failure that preserves the retained `R2` and then succeeds on the exact retry,
plus labelled fixture-corruption A/B negatives at the actual spend boundary (a
null-discriminator related audit row and a changed `R2` report body over the
genuine shipping admission), each followed by a restored healthy exact replay.

The file-backed completion CLI preserves a supplied `manager_self_evaluation`
member verbatim (including invalid/null values) so the daemon, rather than the
client, validates it; an omitted member remains omitted. The shipping CLI to
real loopback HTTP to durable result path is exercised by
`tests/daemon/test_completion_cli_loopback.py` against a real uvicorn server
(not a mock or in-process ASGI client). One current v1 limitation is recorded
there: `CompletionBody.manager_self_evaluation` is `object | None`, so a
present JSON `null` reaches the route but is indistinguishable from an omitted
member and skips validation. The full v2 CLI -> durable result -> hook ->
Pending/enqueue lifecycle, launch-bound v2 authentication, legacy/new writer
convergence onto the selector, recovery/reaper and API/UI work remain
outstanding serial units; this staged checkpoint neither activates a policy nor
claims that lifecycle.

Checkpoint C3d3c2 (same unmerged draft PR) lands the ordinary decision-dispatch
claim/acknowledgement/interruption-refusal family and its directly coupled
common-consumer gate, and nothing more. The consumed envelope carrying
`spending_result_id` is the result-keyed decision receipt; its closed
forward-only `decision_state` is the durable single-use token.
`Database.claim_authority_policy_v2_decision_dispatch` (thin store forwarder
`claim_v2_decision_dispatch`) is ONE synchronized `BEGIN IMMEDIATE` writer that
refuses caller transaction nesting before BEGIN/rollback and otherwise
authenticates the COMPLETE spent receipt (the exact post-final `J/K/P/V/E/N/D`
and final audit set, the retired exact generation, the settled notification, the
complete retained publication evidence plus the genuine ordinary-or-exact-
`callback_consumed` settlement proof, both `generation_claimed`/
`notification_settled` admission events, `R2`'s own authenticated launch binding,
the exact `spent` audit whose bound `report_digest` still re-derives from the
persisted `R2` row, and the still-current nonterminal reserved invocation), proves
the ABSENCE of any potentially-related prior decision event, and CASes
`ready -> claimed` with exactly one closed `decision_claimed` audit. ONLY that
winning return authorizes exactly ONE ordinary consumer entry; a
duplicate/restarted `claimed`, an `applied`/`refused` receipt, a conflicting/
opaque/malformed/missing identity or a replaced/cancelled owner returns bounded
`decision_pending` and never authorizes the consumer, and a failed claim/audit
rolls back to `ready` for one exact retry without spending or evaluating again.
`Database.acknowledge_authority_policy_v2_decision_dispatch` re-authenticates the
complete spent receipt plus the single closed historical `decision_claimed` event
and CASes `claimed -> applied` with exactly one closed `decision_applied` audit;
it deliberately does NOT require, restore or regress the old task/owner/blocked
projection (the consumer's independently committed task/child/effect rows and any
generation `B` are preserved byte-for-byte), an exact applied replay is read-only
`already_applied_exact` and never a second consumer call, and a failure leaves the
receipt `claimed`. `Database.refuse_authority_policy_v2_decision_dispatch` is the
audited `decision_dispatch_interrupted` refusal for an exception/restart after a
committed claim (before the effect, after an independently committed task/child
effect, or after a failed acknowledgement): it preserves the spent envelope, the
causal `J/K/P/V` evidence and every already-committed effect, escalates ONLY the
still-current nonterminal reserved invocation (a cancelled/terminal/replaced task
and any generation `B` are preserved exactly, with no task mutation), retires/
settles only the exact owned obligation and never mutates a replacement pointer,
and CASes `claimed -> refused` with exactly one closed
`decision_dispatch_interrupted` audit; a failed refusal transaction rolls back
only itself, retaining the discoverable `claimed` state and a bounded pending
outcome. `Database.get_authority_policy_v2_decision_receipt_for_result` is the read-only
receipt lookup (`None` only when no consumed envelope carries that exact
spending result; a corrupt canonical body returns `{"corrupt": true}`), and
`Database.authority_policy_v2_decision_result_report_binds` normalizes BOTH sides
through the established shipping representation
(`completion_report_from_result_row`: the persisted `confidence_score` column is
the model `confidence` field and the persisted raw `decision_json` is parsed into
`NextStep` with the reserved carrier stripped), so the complete materially-consumed
decision (not merely its action) plus every summary/status/confidence/verdict/
output-path/risks/wait-ID/local-CI field must match the retained `R2` row while the
persisted full material digest stays separately bound into `spent`.
The COMMON consumer is guarded: `run_step.py` splits the
existing `_consume_completion_report` into the single guarded entry (used by
ordinary completion, accepted recovery, the startup sweep and the zombie reaper)
and the unchanged `_consume_completion_report_body` (the EXISTING normal decision
body). Before ANY normal task mutation/orchestration audit/decision/delegate/
enqueue effect the guard classifies the completion against the REAL persisted v2
lineage through `Database.authority_policy_v2_completion_dispatch_context` (never
reader absence or a mock's `None`): `no_v2` only when the root has no v2 lineage
at all (a pre-final, attempt/candidate-only lineage is unchanged ordinary);
`causal` (the causal result of a finalized generation) is continuation bookkeeping
only and never spends, remints or re-enters the normal effect; the exact active
reserved next result `R2` is atomically SPENT through the EXISTING writer and then
claimed exactly once; an exact `ready` receipt first requires the supplied report
to bind to the retained `R2` body before claiming; a restarted `claimed` receipt
performs audited interruption refusal; `applied`/`refused` are read-only; a fully
terminal generation classifies a completion as `later` (ordinary-capable) ONLY
when it is a GENUINE later result — the persisted result's agent/session are the
root task's current durable owner (`assigned_agent`) and session
(`current_session_id`), both non-empty, and the row is genuinely later than every
retained terminal v2 evidence row (causal result and spending result) — and the
common gate then additionally requires the supplied report to match that exact
result's persisted material identity before any ordinary effect; a bare/empty/
wrong-agent session, a wrong owner, a merely larger/latest row id, terminal flags
or an absent exact receipt are never sufficient and stay a fail-closed `foreign`
skip, while every retained consumed envelope's exact terminal decision evidence
(the retained `decision_claimed` plus `decision_applied`/`decision_dispatch_interrupted`
events and the re-derived `spent` receipt) must still authenticate so an older
live/corrupt generation behind a terminal pointer keeps the lineage live; an
identity with no real persisted result row on a root that HAS v2 history
(including `None`/bool/string/unknown integer) is a fail-closed `foreign` skip,
never the ordinary/v1 absence path; and every other unmatched/malformed/foreign
identity is a fail-closed skip, never ordinary permission, with a classification
read failure also fail-closed. The winning caller retains the exact CAUSAL receipt identity from
`AuthorityPolicyV2CompletionDispatchContext` and acknowledges/refuses with THAT
identity (never the reserved spending result id and never post-effect
task/owner/pointer state); a bounded pending writer outcome leaves the receipt
recoverable and never permits a second consumer. Every first-write/replay
authenticates the COMPLETE closed decision-event set, so a mutated preceding
`decision_claimed` refuses exactly like a mutated final event, and a historical
acknowledgement/refusal still settles generation A after the consumer legitimately
advanced the root pointer to generation B (A's retirement is proven by the exact
`spent` audit, not by a still-current `D`). An exception raised by the normal body
after the claim triggers the refusal bookkeeping and is re-raised, and an
acknowledgement/audit failure leaves the receipt `claimed` and never re-runs the
consumer. The accepted-recovery special branches classify against the same
persisted lineage before ANY special effect (including a read failure, which is
routed fail-closed) so they cannot bypass it: a `later` result routes through the
same guarded common entry (never a special branch). The automatic v2 authority
continuation hook stays fail-closed/DARK: the broader startup/reaper/queue
producer discovery and the editable-pair editor/browser path remain
unimplemented. `runtime/orchestrator/authority_policy_store.py` exposes thin
`claim_v2_decision_dispatch`/`acknowledge_v2_decision_dispatch`/
`refuse_v2_decision_dispatch`/`get_v2_decision_receipt_for_result`/
`v2_decision_result_report_binds` forwarders that never begin/commit/roll back and
perform no consumer/queue/external-process call.
`tests/test_authority_v2_decision_dispatch.py` drives the healthy claim/ack/
replay, interruption refusal, cancellation preservation, caller-nesting,
boundary-injection, two-connection one-winner and corrupt/malformed-prior-event
matrix, the genuine-later-result positive (real session publication plus real
callback admission) and its invalid/drift/None-resolver negatives at the real
Database/store seam; `tests/test_authority_v2_shipping.py` proves the ACTUAL
reopen over the SAME persisted owned-RuntimeDir database — a distinct `Database`/
connection object with the protected process context rebound, quiesced by
deterministic tagged-run_step/task_done barriers (never elapsed sleep) — for the
post-effect failed-ack interruption refusal, the preserved task/child effect, the
no-repeat consumer/child/enqueue count and the exact read-only replay over both
fresh and full historical-migrated venues.

Standing startup B (THR308seq366/367) adds the distinct
`authority_policy_v2_attempt_inert_closed` action, format
`authority-policy-v2-attempt-inert-closed@1`. Its closed payload is `format`,
`attempt_id`, `root_task_id`, `manager_agent`, `manager_session_id`, `result_id`,
`stage=admitted`, `finalization_state=inert_closed`,
`closure=startup_terminal_inert`, `decision_family` (delegate/done/fanout/blocked/
supersede/workflow_start/other_non_escalate), `result_row_digest`,
`root_status_at_close` (completed/failed/cancelled/superseded) and `boot_id`.
Outer task/agent attribution, unique cardinality, exact row identity and complete
result digest are strict; this action is separate from all result-stage and
continued/refusal receipt evidence. `inert_closed` keeps admitted/NULL, cannot
reopen and confers no effect or policy verdict. The initializer's exact one-table
CHECK/guard rebuild and whole release references require compatible code even
before B writes; old binaries reject the new typed rows. See the maintained
[standing B contract](contracts/authority-policy.md#standing-startup-inert-closure-thr-308-seq366367-task-14648).

THR308seq384 T-0 now omits new ordinary callback attempts, admission audits
and live-owner tokens under the [narrow admission contract](contracts/authority-policy.md#ordinary-callback-omission-thr-308-seq384-d-t0-r2).
Replay uses the immutable server omission marker and original binding/digest/full
payload, plus raw attempt/audit absence, even after later continuation. Audit
attribution uses the stored result session; census calls and v1/legacy payloads
are unchanged. Generic audit streams have no `admitted` event for these results.
Startup's broader inert definition below and B candidate capture are unchanged:
a done-R2 on a live continuation root stays inert if interrupted before consumption.
Absent rows are not swept; old attempts remain historical evidence. Downgrading
may produce harmless `409 v2_attempt_missing` on exact transport retry, without
lost/duplicated work; no full backward compatibility is claimed.

The next serial checkpoint wires startup pre-final refusal discovery and the
zombie reaper's exact v2 completion effects without changing the existing v1 or
no-policy paths. `_sweep_on_startup` performs authenticated unfinalized-attempt
discovery before any per-task recovery branch. It re-reads every exact
housekeeping target and asks the existing refusal transaction to close an
old-boot or durably failed pre-final obligation using the closed code for the
greatest committed stage. The task root remains fenced from later startup
effects even when a same-boot live owner correctly refuses to yield or when the
refusal transaction fails. A malformed discovery fails task recovery closed;
final `continued` attempts are not pre-final work and stay with the existing
settlement/publication reconciliation. This seam never evaluates policy,
remints evidence, falls back to ordinary/v1 enqueue, or creates a successor.

The THR308seq133/127 startup composition is private and Database-owned, with
thin store forwarding and an explicit invocation lifetime. Discovery and exact
getters reuse factual audit-candidate catalogues only across accepted coherent
epochs on the exact Database/connection. Strict decoding of every truthy payload
precedes general ValueError-to-None or swallowed-obligation conversions.
General callers retain those contracts, including escaping TypeError/storage
cases. Optional frozen scalar anchors authenticate canonical/admission/result/session/binding/reference/
owner/boot identity and any candidate linkage; they grant exclusion only. An
earlier sibling never authenticates another attempt. Missing admission proof
alone neither relabels inert residue nor blocks the independent refusal writer.
The actual completion reconstruction and `_parse_next_step`, including legacy
fallback, still classify readable admitted blocked/non-escalate results as inert,
with zero classification writes or fence. Standing B below may close terminal-root candidates after this loop. Finalized rechecks never replay a stale pre-final target.

Standing B runs after the complete exact loop, inside the same open
`_V2StartupReads`, on every boot without a marker. Independently authenticated
inert admitted candidates on completed/failed/cancelled/superseded roots close
in <=256-row transactions with per-row SAVEPOINTs, full decoded-result digest/
shipping-parser rechecks, admission plus exact authenticated binding, positive
obligation absence, available live/failed-owner exclusions and the final failed/
fenced-root sets. CAS plus strict audit read-back precedes COMMIT. A clean
pre-COMMIT rollback and post-writer check skips that batch; every uncertain
custody outcome is sticky unsafe and suppresses the entire finally worktree
batch. Earlier confirmed batches survive; an unsafe batch remains unknown.
No task/Q/thread effect or consumer closure C follows. `inert_closed` typed reads
require separate closure authentication and never provide policy/refusal proof;
ordinary terminal callback False / HTTP409 task_not_active still precedes those
reads. Conditional workflow retry ownership/order, logger None fallback, zombie
False and conservative dispatch lineage remain unchanged. The bounded counters
are `inert_closed`, `inert_close_skipped:<category>` and `inert_close_batches`.

An anchored exact/read/refusal failure adds the root to both downstream fencing
and failed-root quarantine before bounded server-category logging. Every later
same-root exact/refusal/tail operation is skipped. A bounded pending disposition
also excludes later same-root work without a new audit/exception category. A
successful non-inert sibling need not quarantine later legitimate siblings;
earlier authentic commits/tails are never retroactively rolled back. Only fresh
committed `refused` owns the existing postcommit tails; replay/owner_lost/pending
do not surface again. R1 OMIT adds no startup capture_failure/diagnostic writer;
local sets/logs cannot establish durable fencing or replace existing residue.

Private startup observation records the real refusal writer's BEGIN, COMMIT and
every existing rollback outcome without changing ordinary-call authentication,
SQL/audit ordering or cleanup. Clean pre-COMMIT failure permits unrelated roots
only after successful owned rollback and same usable connection checks. Failed
early cleanup stays unsafe even after later cleanup succeeds. Raised unresolved
COMMIT, unknown/replaced/unusable connection or unexpected transaction is sticky
unsafe. The private read composition separately retains body and view-exit
failures, publishes no result on failed cleanup, and adds no cleanup attempt.
Caller-owned reads join without transaction control; the refusal still returns
transaction_owned. The full daemon sweep rejects caller-owned/unknown entry
before Pause/workflow effects. Unsafe signaling escapes authority catches, skips
the ENTIRE finally worktree batch and propagates through `_build_state` before
publication/app/listener/serving. Only in-memory context reset and bounded logging
are attempted; cleanup remains incomplete. Normal clean ordering/batching and
BaseException propagation remain. No generic coherent_read_view/run_step change
or live operation follows.

Last-use catalogue cleanup retains the actual escaping primary exception, even
when release also fails. Sticky unsafe custody takes precedence through reader
exit, so a secondary release/exit error cannot re-enable the finally worktree
batch. Secondary errors are retained best effort without diagnostic allocation
replacing the primary or its original causes. A release-only failure closes the
reader and escapes; partially updated bookkeeping is never reused. Successful
release, including failed-root skips, keeps the same last-use lifetime. This
compound fault remains runtime NOT RUN; source inspection is not fault proof.

Under the existing RLock, outside autocommit connection identity,
main.data_version, total_changes and main.schema_version bookends enclose each
owned coherent_read_view and a real main-table snapshot pin. Eligible metadata
requires main alone or main plus positively empty connection-local
TEMP with an empty filename. Workflow integrity validation can initialize empty
TEMP. Its actual integer temp.schema_version joins opening/closing and retained
epochs; absent TEMP is not probed into existence. Attachments, unknown shapes
and every nonempty TEMP bypass sharing; create/drop ending empty changes the
epoch. Default isolation, legacy autocommit and read_uncommitted=0 remain guarded.
Fixed metadata-denial and TEMP-epoch movement counts join only the existing final
startup_authority_counts aggregate. Only matching clean
closure releases hits/targets/absence/anchors or admits speculative entries.
Within discovery, repeated roots can reuse a pending scalar catalogue; every exact
getter opens its own current closure. Moved/missing/failed tokens, local DML
(including rollback), concurrent commits (including results-only), attachment/
isolation/schema drift or changed ownership invalidate the entire memo. Only
affirmative clean exit permits one uncached coherent fallback; no retry loop or
fallback after sticky unsafe cleanup/COMMIT. Caller-owned helpers clear/bypass
sharing and join their existing transaction without transaction control.

Canonical/admission/result/session/binding/owner checks and the actual shipping
completion/parser decisions stay fresh. No target, absence or authentication
verdict is cached. Before real refusal and subsequent tails/effects, on failure
and at invocation exit, all accepted/pending references are dropped. The writer
independently authenticates inside its own transaction.

The THR308seq280 / ROOT14157 representation replaces the historical
ROOT12914 complete-graph LRU, 8-root/4096-row/8MiB caps and 16-position affinity.
At each root's first chronological use in an unchanged reusable epoch, fetch ALL
ordered audit rows and ordinarily decode EVERY truthy payload before filtering,
including unrelated LAST siblings and heavyweight roots. A raw supported-key
index reduces that one scan to obligation/admitted-stage candidate cardinalities
zero/one/many (saturated at two) and the unique genuine INTEGER audit IDs. There
is no attempts-times-history reducer, future canonical validation or cached
exception. Unsupported raw descriptors follow the original full path at their
own ordinal. Both discovery A1,B1,A2 first-failure examples remain: malformed B
history precedes malformed A2 canonical, and malformed A1 canonical precedes B
history. No discovery partial output escapes.

Each original projection reads up to two unique selected records afresh by id
AND root, decodes and reapplies its predicate, then uses the existing closed
value checks. Explicit private cardinality adapters serve ONLY the two read-only
validators. Missing/malformed/mismatching point evidence escapes their benign
absence catches. General readers/writers keep full-history behavior; the refusal
writer independently authenticates. This removes repeated COMPLETE-history
fetch/decode, not every selected-record decode or arbitrary SQL/I/O-fault trace.
Exact effects still run A1 then B1 then A2 with fresh identity/results/parser;
B failure cannot authorize A2 effects or undo earlier genuine A1 commits.

Raw/decoded history and reduction scratch belong to one root-local frame and
are released before another root or the full results/parser phase. Across roots
retain only scalar selected-key/last-use descriptors, count/id catalogues and
existing target/anchor outputs, with actual maps/wrappers/counters. Catalogues
clear on whole-epoch invalidation, before effects/failure and exit; scalar plans
supply fresh rebuilds only, never authority. Last exact use, including failed-root
skips, releases that root's catalogue and descriptors. Input attempt TEXT,
scalar indexes/outputs, one root's raw+decoded+scratch peak, selected buffers,
full results/parser and SQLite/native allocations remain data dependent. No
old byte cap, deep sizing each attempt, hard RSS/time bound or speedup is claimed.

Fixed aggregate startup counters distinguish discovery/exact full-history SELECT
attempts/completions/rows and truthy decode attempts/successes from selected-row
work, materializations/reuse/rebuilds, clean fallback and invalidation reasons,
current/peak catalogue entries, classifications and actual result-list calls/rows.
Raw anchor-result fetches have separate counters; generic result-JSON decodes
are not measured. Timing/counter logging supplies no recovery authority. The
six accepted cases, actual counts/lifetimes/timing/speed and sensitivity remain
NOT RUN / PROOF NOT RUN under ROOT14157's explicit source-delivery acceptance;
ROOT12914/ROOT12801 evidence stays historical at its own head. Units RETIRED,
integration SKIPPED24342; independent final-head review/scoped QA remain required.
Timing owners and disjoint versus inclusive definitions are in
[the lifecycle contract](contracts/runtime-lifecycle.md#synchronous-startup-observations).

For a persisted result, the zombie reaper first invokes the real guarded
`_consume_completion_report`. A v2 session then clears `zombie_flagged_at` only
through `Database.consume_v2_fingerprint_and_clear_zombie`: one
`BEGIN IMMEDIATE` transaction re-authenticates the exact task, assigned agent,
current session generation, immutable result identity, original non-null marker
and the unique allowed v2 consumption receipt. Any result, owner, session,
marker, cancellation, replacement or receipt mismatch is a zero-write denial;
an audit/commit failure rolls back the clear. For a result-absent TTL expiry,
`Database.cancel_zombie_without_fingerprint` uses one transaction to predicate
the exact owner/session/marker, `in_progress`, null block/cancellation state and
continued absence of an exact task/agent/session result, then atomically writes
the cancellation and audit. Parent wake happens only after that CAS commits.
Both reaper paths select v2 from the immutable session-policy binding rather
than the mutable active selector, and mixed/malformed binding evidence cannot
fall back to legacy mutation. Focused coverage lives in
`tests/test_authority_v2_startup_reaper.py`; the dual-text editor/browser,
complete parity sweep, main convergence and final review/QA/CI remain later
units.

Issue #918 historically tightened that contract without changing the schema by
accepting exact shipped `agent_enrollments` layouts. Founder THR-229 seq351
later removed the v2 schema-integrity gate in full. There is now no special
layout acceptance, source reference, comparison, integrity check, or schema
recheck. The claim still records the real raw-schema digest, inventory digest,
and object count on K/P as observed-only diagnostics. This supersedes only the
schema-gate portion of issue #918; its terminal refusal recovery, durable
step-audit idempotency, and single post-commit surfacing behavior below remain
current.

Pre-final stage refusal now records the closed terminal-housekeeping category
before forgetting the live owner (`schema_drift` and `evidence_drift` map to
`identity_mismatch`; duplicate-stage categories map to
`interrupted_pre_final`). Historical terminal recovery receipts do not claim a
new ordinary result, but an unrelated live receipt remains a fence. A committed
`v2_refused` root uses the normal post-commit notification and thread-follow-up
tail without a second escalation write. Startup passes its orchestrator into
pre-final refusal discovery and runs that tail only for the database writer's
newly committed `refused` outcome, after commit; authenticated
`already_refused` replay, `owner_lost` and pending outcomes do not surface.
Thus a second startup adds no notification, thread follow-up or audit while the
pre-final root remains fenced from every later startup recovery branch. A
bare machinery `v2_pending` outcome instead proceeds through the ordinary
escalation CAS. Selected policy-terminal structured pending stays with its
atomic J/task/exact-Q owner, as described in the THR-328 correction above.

The persisted orchestration-step audit is the consumer idempotency key on every
entry, including startup and zombie recovery even if a caller omits the
`recovery_reentry` hint; the zombie caller supplies that hint explicitly as
well. Replaying a persisted result therefore cannot append another
`orchestration_step`, escalate/notify/follow up twice, remint v2 evidence,
create a child or enqueue work. See
`docs/specs/2026-09-29-authority-v2-schema-refusal-recovery.md`.

Checkpoint C3d4a (same unmerged draft PR) adds the common DB-aware TASK enqueue
boundary and converges the direct producers onto it.
`Database.classify_authority_policy_v2_root_dispatch_for_enqueue` is a narrow
synchronized read that distinguishes a provably ABSENT root-dispatch pointer
(unchanged ordinary enqueue) from a live `pending(G)` generation (route through
the authenticated publisher), an `admitted` generation (never relaunched by an
ordinary enqueue), a `retired` pointer (legitimate later work stays ordinary),
and every malformed/present-corrupt or unreadable state (fail closed) — the
existing `get_authority_policy_v2_root_dispatch` collapses absent and malformed
into one `None`, which is never ordinary enqueue permission.
`runtime.orchestrator.authority.enqueue_task_generation_aware(orch, queue, slug,
task_id, *, metadata=None, ordinary_enqueue=None)` resolves the TARGET root's OWN durable generation at
production time and either ordinary-enqueues (absent/retired, preserving trigger
metadata such as `job_terminal`/`triggering_job_id`), publishes through the
existing `publish_authority_policy_v2_notifications(..., root_task_id=...)` seam
(real claim -> raw `TaskQueue.put_nowait` outside any transaction -> exact ack),
or refuses with ZERO queue calls (admitted/malformed/unreadable, a pending root
whose claim did not win, or a pending root with no publishable notification).
Request metadata can never manufacture or replace G, and a parent's G is never
copied onto a child/successor; a publication may repeat but generation admission
may not (the DB claim fence stays the non-bypassable backstop).
Only a genuine durable `Database` drives the classification (a mock/duck-typed
orchestrator is not permission to consult or bypass durable state and keeps
the unchanged ordinary path), and each converged producer preserves its EXACT
original ordinary call shape through the optional `ordinary_enqueue` callable
(the direct producers' `put_nowait(slug, task_id)`, the blocked-job resume's
`enqueue(..., metadata=...)` and the runner/startup `enqueue`), so queue/drain/
dispatcher forwarding and `task_done` accounting are unchanged.
`runtime.daemon.runner.enqueue_task` is that boundary, and the direct producers
converge through it: the `run_step` successor/self-correction/delegate/feedback/
chain/parent-wake/job-unblock/fanout sites, the `authority` v1 ordinary
continuation producer, the `tasks` route successor/continue sites and the
`__main__` startup sweep ordinary/parked enqueues. The raw `TaskQueue.put_nowait`
remains the transport (including the authenticated publisher's own call and the
separate dream/schedule/wake queues, which are different domains), and the
run-step/DB claim remains the non-bypassable backstop. Accepted R4 also requires
the DEQUEUE side to request independent discovery/publication: when `run_step`'s
UNTAGGED ordinary `Database.try_claim_for_step` refuses because the target root
has a live `pending(G)` pointer, `run_step_impl` calls the EXISTING
`publish_authority_policy_v2_notifications(orch, queue, root_task_id=...)`
publisher and returns WITHOUT admitting or launching anything — it never adopts
G, never rewrites the stale/untagged metadata and never falls back to an
ordinary launch. Only that specific pending classification requests publication
(a genuine ordinary CAS loser, or absent/admitted/retired/malformed/unreadable
state, requests NOTHING and can never become a duplicate ordinary enqueue
through a blindly invoked common producer), and only a genuine durable
`Database` drives it. `tests/test_task_enqueue_boundary.py` covers the
classification and every boundary outcome against the real Database/publisher
seams, and adds Part C interleavings over a SECOND genuine `Database`
connection on the same file: cancellation and authenticated replacement-
generation-B pointer advance between producer classification and the
publication claim both refuse with ZERO queue calls, plus two loaded orgs with
the SAME textual task id resolved through the real runner entry/queues into
their OWN Database/generation/queue (one org's generation can never choose or
publish the other's target, and the idle-runner contract still refuses before
any queue call). `tests/test_authority_v2_generation_admission.py` adds the real
dequeue seam: a raw untagged pending item requests publication while a
separately consumed fresh TAGGED item admits and launches exactly once, and a
delayed tagged generation A consumed after replacement B is pending refuses at
the tagged admission fence. `tests/test_authority_v2_shipping.py` adds the
delegate+failed-acknowledgement branch over both fresh and full
historical-migrated venues with actual enqueue/body-entry counters that must not
increase across reopen/refusal/replay, and the REAL post-terminal LATER
lifecycle over both venues, continuing past the child/root-relaunch precondition
into the actual relaunched ROOT: a real manager R3 subprocess CLI -> HTTP ->
persisted root result -> the REAL common consumer's terminal-v2 `later`
classification (asserted from the real classifier BEFORE any effect) -> the
existing normal body (`done`) exactly once, with no manual owner/session/status
patch, unchanged generation-A evidence and no extra enqueue; the changed-supplied
-report report-binding refusal (zero normal-body/task/child/queue effect) is
asserted at the real gate, distinct from the route's own duplicate suppression,
and actual-ROOT unbound/wrong-agent/wrong-session/stale negatives are included.
The full startup/accepted-recovery attempt/receipt/refusal discovery, reaper
integration and automatic authority-hook orchestration remain the NEXT unit; the
hook stays fail-closed/DARK and the editable-pair editor/browser path remains
unimplemented.

Checkpoint C3d4b (same unmerged draft PR) wires the accepted POST-FINAL
receipt-settlement and pending-generation publication bookkeeping into the
ACTUAL recovery and startup seams.
`runtime.orchestrator.authority.reconcile_authority_policy_v2_post_final(orch,
*, root_task_id)` derives the immutable finalized envelope (E) and, through the
new read-only
`Database.get_authority_policy_v2_settlement_receipt_identity` (converged on the
exact immutable E/R/session identity by the C3d4b discovery correction below),
the exact real
recovery receipt Q, then settles through the EXISTING public
`settle_authority_policy_v2_continuation_receipt` writer (genuine recovery when
an exact Q exists, the ordinary branch requiring real completion evidence
otherwise, and read-only authentication for an already-`callback_consumed` Q)
and independently discovers/publishes every `needed`/`publishing`/`published`
`pending(G)` notification through the EXISTING authenticated publisher. It
evaluates, remints, spends and launches nothing and never runs the ordinary
decision body; a missing or conflicting settlement proof refuses with the prior
residue and produces no queue call. `_consume_accepted_completion_recovery`
routes a `causal` classification to that helper instead of the common
consumer's skip, and `runtime.daemon.__main__._build_state` binds the REAL
owning-process identity (`OrgState.authority_v2_origin_boot_id`, via
`OrgState.bind_authority_v2_owner`) and the existing server-owned
`_strict_permission_surface_digest` reader before recovery, then runs a
startup-wide publication pass with `limit=None` so every eligible root is
covered (no first-32 starvation). A same-boot unexpired lease is never stolen,
an already admitted generation is never republished/reclaimed, and the tagged
generation claim at dequeue remains the only admission. The pre-final automatic
authority hook, refusal/reaper orchestration and the editable-pair
editor/browser path remain LATER units; the hook stays fail-closed/DARK and the
dual-text feature remains unaccepted.

C3d4b correction (same unmerged draft PR). The post-final outcome is
AUTHENTICATED, never inferred from the absence of a refusal. The earlier helper
treated an already-`callback_consumed` receipt as reconciled whenever the
publisher produced no refusal (`settled = not refused`), so a deleted
notification (N), a deleted root-dispatch pointer (D) or a deleted
`generation_claimed` claim audit — each of which makes discovery legitimately
empty — was silently reported as a successful reconciliation. Reconciliation now
returns `reconciled` ONLY on a real writer outcome (`settled` /
`already_settled_exact` from the EXISTING
`settle_authority_policy_v2_continuation_receipt` /
`settle_v2_continuation_generation_admission` writers) or on an ACTUAL
authenticated publication of the EXACT generation (the publisher's own claim
re-authenticates the complete settlement evidence). An empty discovery, a
`discovery_failed`, a hidden malformed target, a refusal and a live lease are all
`settlement_refused` with zero queue calls and byte-unchanged durable residue; a
missing N, missing D or corrupt claimed/settled generation therefore refuses
instead of reconciling, and discovery remains discovery. An authentic generation
already ADMITTED by a real consumer (N `admitted`, D `admitted(G)`) is completed
through the EXISTING `Database.settle_v2_continuation_generation_admission`
writer using the immutable G and reserved session derived from durable rows, so a
reopened owner finishes the exact R4 step6 `notification_settled` bookkeeping
WITHOUT republishing or reclaiming the admitted generation, performing a second
admission, regressing task status/session/step or gaining launch authority; a
corrupt admitted/settled generation refuses unchanged. Actual success where the
exact settlement committed but the external queue failed is preserved (the
writer outcome is already `settled`/`already_settled_exact`), and is now
distinguished from settlement that was never authenticated.

`tests/test_authority_v2_post_final_reconciliation.py` drives the REAL
`_consume_accepted_completion_recovery` and `_sweep_on_startup` callers across
accepted/already-consumed/ordinary settlement, missing/conflicting-proof
refusal, lost-queue/new-boot republication, same-boot live-lease, and a real
queue-failure retry; `tests/test_task_enqueue_boundary.py` finishes the two-org
proof by draining both same-id orgs through the real
`Dispatcher.run_step` (tagged generation admission vs ordinary claim, duplicate
replay, named-org isolation), and `tests/test_authority_v2_shipping.py` adds the
same accepted-recovery seam over both fresh and full historical-migrated owned
RuntimeDir venues with a corrupt-settlement refusal.

C3d4b correction B (same unmerged draft PR). Publication is now PER-TARGET
resilient so one bad target can never starve the unrelated eligible roots
discovered later in the same startup pass. A raised claim, queue or
acknowledgement failure is caught at the publisher loop, converted into a
bounded receipt (`publication_claim_failed`, `publish_failed`,
`publication_acknowledgement_failed`) and the pass continues; previously a single
raised exception aborted `publish_authority_policy_v2_notifications` and every
later root went unpublished until the next boot (`_publish_v2_generations_on_startup`
only logged the top-level failure). The claim/ack transactions own their own
rollback, so a failed claim still performs ZERO queue calls, a queue failure keeps
the bounded audited failure record and the prior committed settlement, and an
acknowledgement failure leaves the raw tagged put done, the lease reclaimable and
the non-bypassable generation fence admitting exactly once. A bounded refusal is
still never permission: `reconcile_authority_policy_v2_post_final` requires a real
writer settlement or an actual authenticated publication of the exact generation,
so a per-target failure cannot become a false `reconciled` result or ordinary
decision/evaluation/spend/remint authority.

`tests/test_authority_v2_post_final_reconciliation.py` also injects receipt
settlement, publication claim, raw queue put, publication acknowledgement and
generation-admission settlement failures at their real couplings; covers
cancellation, affirmative owner/session loss and a malformed admitted reservation
identity as read-only refusals; proves a genuinely produced generation B
progresses on its own path while old A's committed generation is byte-unchanged;
proves a reopened, DISTINCT `Database` + real `OrgState` over the SAME persisted
file (with `bind_authority_v2_owner`'s server-owned permission-digest binding)
rediscovers a lost in-memory queue; and seeds 34 genuinely finalized roots so the
real startup publisher delivers every eligible root past the first 32 while an
early same-boot live lease is refused.

C3d4b discovery correction (same unmerged draft PR).
`Database.get_authority_policy_v2_settlement_receipt_identity` no longer treats
`len(receipts) > 1` as a blanket conflict before it classifies causal
relatedness. Given the caller's exact immutable envelope identity
(`manager_session_id` / `result_id`), it reuses the SAME potentially-related
classification as the ordinary settlement branch (`_v2_receipt_blocks_ordinary`):
exactly one potentially-related receipt that IS the exact current recovery
identity (`recovery_session_id`/`accepted_result_session_id` equal the current
manager session and `accepted_result_id` equals the current result) is returned;
zero potentially-related receipts means a genuine unrelated ESTABLISHED TERMINAL
historical receipt, which is neither authority nor a veto, so the ordinary branch
proceeds; and any other shape — a second potentially-related receipt, or one
related partial/malformed/nonterminal/unknown-state receipt that is not the exact
current recovery identity — is a bounded conflict. An unrelated established
terminal historical Q therefore no longer blocks a healthy current
`callback_accepted`/`callback_consumed` Q or genuine ordinary evidence, while a
related or conflicting Q can never disappear behind an unrelated sibling, a
session/result filter or the ordinary branch. The reader stays read-only (it
performs no transition and grants no authority) and the public settlement writer
still independently re-reads and authenticates the complete evidence; no new
evaluator/authenticator, table, column or dependency is introduced.
`runtime/orchestrator/authority_policy_store.get_v2_settlement_receipt_identity`
and `reconcile_authority_policy_v2_post_final` thread the exact identity through
unchanged. `tests/test_authority_v2_post_final_reconciliation.py` proves the
healthy current accepted and consumed Q plus both synthetic and genuinely
public-produced historical history (`_drive_realistic_terminal_history`), the
ordinary-completion-plus-history control, the genuine-current-Q-beside-ordinary
case and the related/partial/malformed/nonterminal conflict refusals, all at the
real recovery and startup callers.

C3d4b caller/reopen completion (same unmerged draft PR). The same test file now
drives the receipt-settlement, publication-claim, raw-put, publication-
acknowledgement and generation-admission-settlement failures through the ACTUAL
`_consume_accepted_completion_recovery`, `_publish_v2_generations_on_startup` and
`_sweep_on_startup` callers (the direct-publisher analogues remain labelled
publisher-unit tests), asserting each injection fired, counting RAW queue attempts
separately from ACCEPTED enqueues, and covering the new branch where a raw put
fails AND the failure-bookkeeping write raises (the prior `publishing` claim/lease
stays retained and the pass still publishes every later eligible root). It
extends the genuine reopen proof to admitted-but-unsettled settlement and settled
read-only replay over a NEW `Database` AND real `OrgState` on the same persisted
file (server-owned boot + permission binding), plus a corrupt-evidence refusal
with preserved residue; adds an actual old-A late receipt/admission bookkeeping
replay while authentic public-produced B is current (returned read-only
`identity_mismatch`, with B, the task/session/step and all retained A evidence
byte-identical) before B progresses on its own path; and runs the production
startup entry over a real `OrgState` with >32 eligible finalized roots, an early
authentic live lease, exact per-root generation isolation (per-root put counts,
not set size) and a real ordinary-root control. The `limit=None` plumbing test
stays a plumbing test. Genuine recovered subprocess CLI Part C and multi-org
`DaemonState` Part D remain the following serial work; the feature is not
complete and the dual-text feature remains unaccepted.

## Fan-out

Use `fanout` (alias `parallel`) to run 2–8 independent children in parallel.
Set `width_cap_ack` to the exact child count. Assign disjoint file sets and
delegate any shared-file work serially after the join.

- **Hard failure.** Dispatch fails the task for an invalid width, a missing
  or mismatched acknowledgement, or unavailable reviewer configuration.
  Each child and `then` leg needs an agent and an existing workspace.
  An empty `then` leg prompt also fails the task.
- **Feedback.** The owner gets another decision step if a child is out of
  scope, a required retry link is missing or invalid, or a model, effort or
  attribute selection is invalid. The same applies when a configured reviewer
  omits `expect_verdict` on the first or any later leg of a pipeline with
  `then`. No children spawn. Initial attachment errors follow the
  [bounded feedback rules](#manager-decision-contract).
- **Retries (THR-078).** If this parent has a failed child assigned to the
  target agent, even the first retry requires `revisit_of_task_id`. Link to
  that agent’s failed child under this parent. A verified predecessor root
  may supply the link only if no unresolved local failure is bypassed.

Plain worker children (`task_type=subtask`) are read-only result contributors.
Plain team-manager children (`task_type=task`) can make decisions and delegate.
A nonempty `then` or a non-null `expect_verdict` makes the child a passive
pipeline carrier. Its legs run the [inline chain](#inline-delegation-chains)
and the carrier contributes one outcome. Carriers retire with `then` (THR-437).

The orchestrator creates all children atomically and parks the parent in
`in_progress(delegated)` with `active_fanout` set to the `spawned` state.
Once all children have terminal outcomes, the parent wakes once for the join.
The orchestrator records `width`, `children_ids` and `context_markdown` in
the `fanout_join` audit row for the owner’s prompt and clears `active_fanout`.
The ordered prompt includes a failed child manager even when its current
session ended without a report. A passive pipeline contributes its own
failure context for an inner cancellation, a refused next leg or a
rolled-back insertion. Its inner legs stay out of the sibling list.
For a summary-only legacy manager, verify the native decision against
the applied step before accepting escalation or supersede denial. A
parser fallback cannot supply this proof. Preserve distinct manager
and passive feedback failures when both appear in the same join.
To verify a past join, reproduce the display from each child's latest
task-wide result. A prior delegation can supply the displayed confidence
after the next session fails without a POST. If the decision instead
produced a later system feedback row, display its zero. Verify the
[feedback and terminal evidence](contracts/task-orchestration.md#workflow-continuation-terminality-s6a)
separately, including cancellation before the retry. Match the entire earlier
batch, including any never-started siblings, before a repeated delegate
or a new one-member chain can return.

Check a retry against the allocations at lookup. A later child can take
an unused ID and return before another matching delegation. Check each
allocation against its own pre-insertion population. Recover the actual
children from ordered reports, advance links and cancellation controls.
A mismatch can end a planned chain early. Same-step retry feedback
leaves no child and wakes a pending turn. An external task can save a
delegation with a verdict before a failed exit. Only an absent decision
column permits a strict legacy summary. Check storage and absence of
application separately. Between rejections or rollback clears, match each
worker wait to its own report, including any verdict. Only the fresh
terminal disposition resolves the allocation. A silent exit and a
self-block without jobs both end the chain on failure. Neither uses a
preceding wait as the terminal report. Check each fanout against the
ordered direct slots, including passive carriers, and its own join.
The same terminal evidence must still hold when an earlier worker
becomes history. Preserve refusal identities without inventing a
session, distinguish preclaim refusal from consumed recovery and keep
earlier waits separate. The latest wait may still supply a fanout
display after a silent failure or cancellation. The same result can
supply the verdict in a failed carrier's causal text. Confirm each
review and the terminal control separately. Only the worker launches
inside a passive slot. Date its owner's failure from the actual batch,
failed leg, review and join when checking a later retry.

Use the same launch evidence for a current failure, prior worker,
stored proposal and dated retry target. Match an exact Codex reason
only against the executor in that view's charged start. Keep the
historical comparisons. Failure text alone establishes no owner.
A completed worker with only a reserved assessment or a legacy
delegation in its summary can still fail the chain's terminal check.
Preserve the original wake without granting paid delivery.

Check the exact parked owner on resume refusals. A winning terminal
failure can leave a final park without a resume. Authenticate a manager
doing worker work by its own policy binding and worker purpose.
The reserved assessment supplies no action for a successor. Keep the
[worker and wait checks](contracts/task-orchestration.md) in the same
bounded read and repeat them at the next admission.

Match each recovery to its own origin,
acceptance and settlement. A blocked recovery parks with one report.
Completion by a later ordinary session cannot settle the earlier episode.
A nested first leg dates with its carrier in both historical walks,
including outer insertions that postdate inner feedback. Keep the
direct retry populations specific to each parent. For initial attachment
feedback verify each
marked pair on that task across the join. Plain feedback spends no
opportunity. A rollback after a real advance retains its trigger.
A manager park has no applied decision. Its original result, job list,
resume outcomes and following start must agree. A delayed notification
from an earlier verified wait can trigger the current resume. The current wait supplies the exact outcomes. A historical
match confers no present retry right. Pause rechecks producer custody
immediately before the ordinary claim. The claim rechecks job ownership
and outcomes and supplies the resume receipt to the launch journal.

## Inline Delegation Chains

Per-target optional attributes, carrier/implicit-first values, trusted provenance
and current-definition refusal follow the [manager task attribute handoff contract](contracts/task-orchestration.md#manager-task-attribute-handoffs-thr-390-pr4).

Ordinary manager handoffs accept optional `model` and `reasoning_effort` on
`delegate`, each `then` leg, and each `fanout`/`parallel` child, including
pipeline-carrier nested legs. PR1's resolver validates the whole decision
against each target's current executor before creating children. An invalid
choice returns the existing authoring feedback result/step, naming the child/leg, reason and
valid model shapes/escape hatch or effort options; the owner becomes PENDING and is re-enqueued once.
Selected rows have source `manager`; unset handoffs use target defaults, never
the manager's task overrides. Linked retries carry omitted fields and source;
explicit values replace, explicit null clears independently, and any explicit
edit adopts manager provenance for the remaining tuple (both clear => NULL).
Then settings persist as optional additive JSON keys; omitted keys, legacy
state and unset audits stay unchanged. Auto-advance stores the saved setting;
the unchanged PR1 pre-launch check refuses invalidated choices with
`saved model no longer valid for this agent` before executor construction.
For a linked chain or fanout return, match the effective tuple to the
predecessor and reconstruct both sibling queries before allocation.
See [manager handoffs](contracts/task-orchestration.md#manager-model-and-effort-handoffs-thr-356)
and [THR-356](../specs/2026-11-13-task-model-reasoning-overrides.md).

A manager can declare a multi-leg workflow in one `delegate` decision using `NextStep.then` and optional per-leg `expect_verdict` gates. The orchestrator auto-advances to the next leg when a child terminates completed with a matching verdict. Since THR-211, auto-advance may also fire from a child whose completion report has durably landed while its task row still reads `in_progress` (the completion-status-lag window) — the recognition is session-safe and at-most-once, and the chain gate consumes the exact authenticated `(task_id, assigned_agent, current_session_id)` report so a newer unrelated row can never advance or clear the chain.

Landed `delegate`, `fanout` and `parallel` reports open more work and are not
dispatch-terminal. A manager in a `then` leg therefore does not advance the
enclosing chain on delegation; its real terminal transition rechecks the chain.
A later authenticated final `done` retains the completion-status-lag fast path.
The same shared rule holds fanout joins, delegated Pause eligibility and
child-wait reads behind a manager branch that is still working.

A parked chain owner is never admitted for its own session mid-chain, including
when the current leg's report has landed but its session has not finalized.
Rediscovery and final session admission share this exclusion. A dequeued owner
leaves a landed-but-live leg to finalization; a terminal newest child uses the
existing chain progression, carrier completion/failure, or manager final-leg /
mismatch wake path. Older-leg callbacks cannot wake an owner with an active
chain. Pipeline carriers never run their own sessions in any admission path:
after their children finish they complete or fail passively and feed the outer
fan-out barrier once. Plain fan-out workers still run their initial session.
Already-terminal owners with stranded chain metadata remain inert.

Next-leg admission atomically requires the parent to remain `in_progress`
with `block_kind=delegated`, no `cancelled_at`, and the exact chain JSON read
by the worker. Losing that race rolls back without a child, attachment claim,
audit or enqueue, and does not clear, wake, fail or complete the parent.
Chain clearing at this boundary uses the same parent-state comparison.
Attachment validation or child-insertion failure clears the current chain:
a manager parent wakes normally, while a pipeline carrier becomes `FAILED`
through its existing failure path and feeds that failure to the fan-out barrier.
Admission failure never counts as successful carrier completion; actual final-leg
completion retains the existing success path.

A NULL `active_chain` alone never authorizes carrier success: it can also mean
an abort, mismatch or failed admission. Only the newest child's matched final-leg
report, read through the existing exact authenticated report rules (with the
fingerprint-absence legacy fallback), selects completion. The chain-clear CAS
winner retains that selected outcome through carrier terminalization. A concurrent
callback or dequeue that sees the cleared chain leaves the carrier passive;
it cannot infer success or replace the winner's failure. Terminal tails run only
for the actual transition winner, which alone feeds the outer fan-out barrier.

A configured reviewer leg (the classified v2 org setting `reviewer_agents`) MUST declare `expect_verdict: "APPROVE"`; omission is a HARD REJECT — the whole delegation is denied before any child spawns, the owner receives a feedback task result and feedback orchestration step naming the required `expect_verdict: "APPROVE"`, and the root stays PENDING and is re-enqueued for a corrected decision (never a root failure). Missing agent / missing workspace delegates keep hard terminal failure. Same semantics apply to pipeline-carrier legs in fan-out decisions.

Reviewer resolution distinguishes `none`, `configured`, `missing` and `invalid`.
Only v2-marked `[]` is none; startup first pins unmarked legacy `[]` to
`["code_reviewer"]`. Stale/invalid policy refuses delegate/fanout allocation
and both saved-chain advancement seams, preserving parent wake/carrier fan-in.
None retains explicit expectation matching and task/team review rules. The
global dataclass and omitted YAML default is empty; it is never a reader
fallback or a substitute for the isolated legacy compatibility pin.
Historical chain payloads and the explicit APPROVE guard remain unchanged.

Implementation: `runtime/orchestrator/chain.py` and `runtime/orchestrator/run_step.py`. Spec: `docs/specs/2026-05-30-inline-delegation-chain-design.md`.

Example:

```json
{
  "action": "delegate",
  "agent": "dev_agent",
  "prompt": "Build the feature...",
  "then": [
    {"agent": "senior_dev", "prompt": "Code-review the PR.", "expect_verdict": "APPROVE"},
    {"agent": "qa_engineer", "prompt": "QA the PR.", "expect_verdict": "PASS"}
  ]
}
```

## PR CI Wait / Guarded Merge

Merge-scoped engineering tasks are complete only after the PR is merged. PR creation, review APPROVE, or QA PASS alone are not terminal completion.

An authorized CI poll job runs `python -m runtime.daemon.pr_ci_waiter`, pinned to the PR head SHA, and reports CI readiness only. It never merges. Use the existing `waiting_on_job_ids` lifecycle where authorized; inspect the actual terminal receipt. The final assigned manager must personally inspect settled independent review/QA results and exact-head checks, invoke `python -m runtime.daemon.pr_ci_merge` in its genuine live session, and observe the actual remote merge result before its own completion callback. A completed manager callback never triggers a daemon PR merge or recovery action.

The helper preserves this guard order: review APPROVE, QA PASS, fresh pinned head, CI PASS, open/non-draft PR, then mergeable CLEAN. Its configured ordinary merge method passes the same full pinned head through CLI and action to `gh pr merge --match-head-commit H`, without `--admin`. Success requires read-only remote confirmation of the exact repository/PR number and GitHub URL, pinned head, MERGED state, full lowercase SHA1 merge commit and parseable timezone-aware `mergedAt`; output preserves the actual remote commit and timestamp. Invalid or unavailable metadata after command success is `merge_failed` (exit14), with potential post-effect uncertainty, never an empty commit or locally generated time.

A nonzero or lost merge-command response remains `merge_failed`, retaining the actual cause/exit where available. A separately attributable later read-only confirmation may establish the exact effect, but never rewrites the failed command receipt or authorizes a second merge. Unconfirmed effects stay uncertain. No admin fallback or automatic replay exists; `--auto` is not evidence of safety. Existing JSON keys, audit semantics and legacy verdict extraction remain unchanged.

## Task/Subtask Terminology

The data model uses `task_type` `Literal['task','subtask']`:

- **Task** (`task_type='task'`): the task owner — holds the decision-making
  loop and produces `decision` blocks (`delegate`/`fanout`/`done`/`escalate`; the `parallel` alias is accepted for `fanout`).
- **Subtask** (`task_type='subtask'`): the delegated agent — executes a
  bounded unit of work and reports a plain completion (no `decision` field).

Prose in docstrings, comments, and prompt strings prefers "task owner" and
"subtask agent" over the legacy "team manager" / "worker" language. The
`task_type` enum values were already correct before TASK-573; the sweep only
updated prose, not schema or role-identity strings.

## Bounded Failure-Recovery (TASK-573)

### Current operating rule (Founder THR-291 seq557)

After failure, dispatch a fresh task by default with a complete brief and prior
findings, failures and spent allowances. A new manager task may commission fresh
independent QA of a saved design after a reviewer returned no verdict/output;
the design is the assessment subject, not partial reviewer work. Cross-root
ancestry repair is not required just to obtain that assessment.

Use a linked retry only to continue partial work or account for an attempt that
may still be running. Inspect relevant effects/ownership proportionately to avoid
conflicting execution; preserve partial edits/PRs/results and existing active
owners. Terminal status or missing PID alone proves no cleanup. Fresh independent
work has no universal reconciliation or full-census prerequisite.

Preserve failed history, genuine uncertainty, authorization, holds and consumed/
remaining attempt/resource budgets across fresh numbers. No failure concealment,
allowance replenishment, terminal revival or duplicate execution is authorized.
Existing review, QA, hooks and guarded merge remain required. This supersedes
contrary operating guidance, not the native mechanics below: installed
same-parent/same-agent checks still require valid links where applicable. Report
an actual refusal without inventing links, changing history or claiming a fresh
task bypass. No deploy/restart or live ancestry reconciliation is required by
this operating rule.

### Existing native mechanics

When a subtask fails, the parent task is re-enqueued for a bounded manager-wake
decision step — NOT cascade-failed. This replaces the pre-TASK-573 behavior where
any subtask FAILED unconditionally cascade-failed the parent without giving the
task owner a chance to re-ground.

Mechanical contract (THR-028/THR-078; not a rule to select linked retries):

1. **Bounded wake.** On child failure, re-enqueue the parent for a fresh
   decision step. The failed subtask's reason is available so the task owner can
   author an updated brief.

2. **Mechanical retry provenance (THR-078).** An intentional linked
   continuation uses a valid `revisit_of_task_id`
   link to a FAILED same-agent predecessor under the same parent, or under
   a root connected to the current root by verified recorded supersessions.
   Cross-root verification admits at most 20 root records (19 edges), joining
   actual dispatch, founder revisit, manual resolution or manager-supersession
   evidence. Brief text and arbitrary revisit links confer no authority. The
   original failed child and parent are never rewritten. The link records
   history; it neither compares briefs nor itself authorizes root escalation. A later
   COMPLETED or SUPERSEDED descendant retires earlier FAILED ancestors from
   causal selection (THR-183).

   THR299 adds only the closed authenticated failed-continuation receipt
   described below; original producer validation and final spawn fences remain.

3. **Manager ownership after failure.** An unresolved failed child keeps its
   durable lineage and wakes its owning parent for a manager decision. The
   runtime neither commits `runtime_retry_ceiling` escalation nor fails a
   nested decision owner upward. A manager-proposed escalation uses the
   existing THR-181 hook and its configured outcome; committed escalations
   remain human-resolved.

4. **Chain-leg failure.** A failed workflow chain leg clears the active chain
   and returns its decision owner to bounded wake. A passive fan-out pipeline
   carrier instead fails closed and preserves its causal leaf for the outer
   fan-out barrier and never runs its own session; a fanout-dispatched `task`
   manager remains its local owner and cannot run mid-chain.
   A cancelled or superseded newest leg also clears the current chain and uses
   carrier failure or manager wake after sibling evaluation. The clear winner
   owns this failure; a concurrent NULL-chain dequeue cannot complete the carrier.

5. **Happy path unchanged.** All subtasks COMPLETED → parent enqueued for
   next decision step. REVISE-verdict auto-advance in chains is unchanged.

6. **Reviewer/QA verdict discipline.** A review/QA leg completes with an
   APPROVE/REVISE/PASS/FAIL verdict and never self-blocks. A `status=blocked`
   with empty `waiting_on_job_ids` is a malformed report; the leg is treated
   as FAILED and wakes the parent for a decision step.

Traps:

- A linked historical failure is causal context, not a runtime escalation
  trigger: the owner decides unchanged re-execution, revised recovery, or a
  THR-181 escalation proposal.
- Retry links are mechanical provenance, never a semantic brief comparison.
  The installed same-parent/same-agent checks require a valid predecessor link
  for a FAILED child under this parent even if the proposed brief differs. Report
  that constraint without treating it as a universal linked-retry instruction;
  the daemon creates neither retry nor successor loops.
- Chain-advance in `_enqueue_parent_if_waiting` handles FAILED subtasks:
  failed chain legs clear the chain and fall through to bounded-wake.
- Self-block (`status=blocked` + empty `waiting_on_job_ids`) is a malformed
  report that fails the review/QA leg. Never self-block in a review/QA role.

Inline traps:

- Auto-advances do not consume orchestration steps. Declaring a chain costs one step; the final-leg wake costs one.
- A final-leg match still wakes the manager. Chains never auto-`done`.
- Cross-team validation runs on every leg at parse time. An off-team agent on any leg rejects the whole decision.
- Do not pre-embed upstream context in a leg prompt; `build_prior_leg_context` appends it automatically.

## Daemon-Restart Sweep (THR-064)

THR-350 lets only the unheld current ordinary unknown-session class reach
liveness despite Pause deferral. Missing/indeterminate PID is not death for
that class; the additional Linux boot proof requires a sole exact-current-SID
UTC session_start timestamp strictly before btime. Current results win before
inferred failure even with missing/inconclusive PID. Ordinary job-wake
provenance remains ordinary. Boot/PID reads precede root/DB writer ownership;
persisted exact-session start and competing winners are rechecked inside.
Startup retains FAILED/daemon_restart_failure; periodic
retains flag, fingerprint consumption or TTL CANCELLED/zombie_cancelled.
Writer revalidation precedes effects, and only matching entries are marked
producer_settled after terminal commit, retaining unknown cleanup history.
Job-owned entries, workflows, v2/recovery episodes, stale/other deferrals and
genuine Pause holds remain excluded. See [the complete contract](contracts/runtime-lifecycle.md#ordinary-pause-unknown-crash-recovery-thr-350).

On daemon restart, `_sweep_on_startup` recovers tasks that were killed mid-flight.
Before Branch 1, a claimed but unaccepted THR-247 completion recovery is
settled fail-closed in its dedicated ledger transaction when its durable
origin or recovery binding is still current. This spends the episode,
terminalizes the task, and invokes ordinary owned-job `task_ended` cleanup;
it never launches a second recovery or uses a persisted PID as containment.
An accepted callback, cancellation, or newer binding wins unchanged. Accepted consumed
receipts settle only their captured running jobs. The bounded parent/chain effect is
rechecked under that same owner predicate; any thread followup is deliberately after
the guarded handoff and can be superseded by a later replacement. A manager
DONE whose terminal owner CAS committed before its recovery marker is
reconciled only for the exact task/agent/runtime-session/result receipt; its
post-commit cleanup and delivery are not part of that terminal transaction, so
a competing completed owner receives no stale recovery effects. The live
120-second deadline ends at callback admission, not descendant work,
settlement, or cleanup. This is a partial purpose gate: it makes no deployment
claim and retains the accepted bearer/sessionless/shell residual powers. If an
accepted root-manager escalation is instead committed by the existing
authority hook as `CONTINUE_SAME_ROOT`, the completion receipt is reconciled
only from that committed causal result/candidate/envelope tuple and current
owner; restart never reruns the evaluator or guesses from `pending` alone.

Receipt-owned cleanup tails and startup Branch 2 can reach the same parent
wake concurrently. They (and the already-bounded blocked-job startup producer)
therefore use `TaskQueue.enqueue_if_absent`: the queue owns one thread-safe
per-task reservation claimed under its lock; generation-aware and DB-aware
publication then runs with that lock released. A concurrent bounded producer
loses to either the reservation or an actual pending item. The reservation is
cleared on publication success, refusal, exception, or cancellation, so a
refused publication cannot strand future wake ownership. Callers never inspect
`asyncio.Queue`'s private deque. Suppression is pending-only; removing the item
for execution atomically clears the pending count, so a later valid transition
can publish another wake. Unrelated entries retain FIFO order and ordinary
enqueue remains deliberately non-coalescing. Tests must join every cleanup
worker they create before another sweep, inspecting the queue, or restoring
shared `jobs_runner` state; durable job settlement alone is not cleanup-tail
completion.

Graceful shutdown uses the same blocked-job recovery ownership without adding
a resume mechanism: lifespan teardown stops `TaskQueue` first, so terminal job
hooks are refused while in-flight jobs are classified and persisted as
`failed/daemon_shutdown`. The parked task retains its session and Branch 3
publishes the restart wake when none is pending. The lifespan blocked-job scan
uses the ordinary enqueue and may add a duplicate hint; the task claim admits
only one. Resume prompt rendering reads nullable reason/exit detail from the job
row while preserving the audit payload's existing status-string map.

Branch 1 (in_progress + block_kind IS NULL — a live subprocess killed by the restart):

1. **Mark failed with restart context.** The existing note reports
   "session died on daemon restart -- executor pid not alive" or, outside
   the narrow unknown-session exception, "session liveness undeterminable
   on daemon restart -- executor pid null or probe inconclusive".
   The daemon_restart_failure audit and existing bounded parent tail expose
   that infrastructure failure; inspect and adopt already-pushed work before
   an explicit re-dispatch.

2. **Parked-ancestor recovery.** The sweep marks killed children FAILED. If a
   killed child has a parked non-terminal ancestor
   (`in_progress` + `block_kind` in `{DELEGATED, BLOCKED_ON_JOB}`),
   bounded-parent recovery wakes the ancestor directly — no duplicate root
   is created. This is the same bounded-wake path used for any child failure.

3. **No auto-revisit (THR-079 + TASK-3604).** Startup recovery does NOT spawn
   an auto-revisit successor — the THR-079 ruling superseded the earlier
   heartbeat/revisit approach, and TASK-3604 removed automatic successor
   creation entirely from the run_step path. Dead in_progress tasks are
   fail-closed; the founder receives a `daemon_restart_failure` audit row
   and decides whether to re-dispatch.

4. **Fan-out barrier preserved.** A restart-killed child among still-live
   siblings does NOT wake the parked root early — only marking the killed
   child FAILED without enqueuing the parent. The existing N-wide all-children-
   terminal barrier in `_enqueue_parent_if_waiting` resolves when all legs
   report. The restart note survives to that eventual wake.


### Retry spawn and refusal transactions

The exact-task append-only orchestration_step feedback audit adds
attachment_correction version1 with opportunity, accepted_result_id,
accepted_session_id, feedback_result_id and error_code. Strict history reads
validate genuine result/step associations; ambiguous history refuses without
repair. One synchronized BEGIN IMMEDIATE checks the ORIGINAL RetryClaim and
history/count, then commits A (feedback/PENDING) or the exhausted stop atomically.
B separately reserves the exact pending fingerprint through synchronous enqueue;
queue insertion is not a durable claim or crash-atomic exactly-once guarantee.
SQLite/OSError/transaction/postcommit failures retain their existing boundaries;
only six exact built-in ValueError shapes at initial validation/preparation
recover. Callback admission, receipt identity/history and once-only consumption
are preserved. Old schema readers do not enforce this new budget policy.
Stop tails use the captured winning owner and recheck before initiation. Existing
external cross-process/cross-await job, cleanup and notification limits remain;
source inspection supplies no behavioral or automatic-startup coverage.
Keep task-only evidence, including routine/automatic screenshots, logs, QA
evidence and review packets, in `output/<actual-task-id>/`, report `output_dir`
and use `happyranch recall`.
Do not reattach an already-claimed maker key to a reviewer.
For a distinct binary handoff upload a fresh authorized copy with
`happyranch attach-upload --org ORG --as-agent CURRENT_AGENT --file /absolute/source`
within the actual authorized environment (upload has no --session-id flag), then
use the returned `storage_key` in decision attachments.
Inherited access grants reading, not another claim. Never upload task-only
logs/screenshots/review packets to Shared Artifacts as an ownership workaround.
Persistent downloadable deliverables instead follow the metadata and bounded
retention rules in the [Shared Artifacts contract](contracts/shared-artifacts.md);
daily expiry/notices enforcement remains pending B/D rollout.


`try_delegate` and `try_delegate_many` take the original owned report claim.
Its optional result-row identity comes from the current report caller; the
authority hook's historical latest-row lookup does not supply retry ownership.
Under the Database RLock they begin an IMMEDIATE transaction before rereading
that claim and retry lineage. A changed session, step, owner, state or callback
binding yields `LostClaim` with no feedback or enqueue. With ownership intact,
invalid provenance yields `InvalidLineage`; `Committed` alone permits child
queues. Ordinary worker-of-record revision accounting commits in the same
transaction as the child, attachment links/audits, chain and parent transition.
Fanout adds no revision. Actual write errors roll back and propagate; existing
callback results and decision history survive all refusals and rollbacks.

A live ordinary return retains the claim seen at Guard B and the exact callback
row for each successful, nonblocked callback. A wire status such as `done`
is distinct from the decision. Both an explicit and a synthesized `done`
decision write `completed` on success. The early terminal read only rejects
obvious losers.
`complete_claimed_task` rechecks ownership, session, step and result under
the DB lock and an immediate writer. Its conditional update must win and
commit before the root capture can reach cleanup, including outer cleanup.
Only the winner runs verdict, history, job termination, parent and success
effects. Recovery and passive carriers retain their separate owners.

For a single delegate, ordinary queue admission checks the linked child
again after generation routing. A cancelled child receives no new put.
An already admitted notification may drain after cancellation. It cannot
claim a terminal task. The route owns a parked root's cancellation followup.
For cancellation of a live root, Guard B posts if it sees the cancellation.
After Guard B, a losing return posts only for its own unparked claim with a
matching cancelled row, latest callback for that session and cancellation
receipt. An earlier escalation can enqueue a followup on the same root.
Only an enqueue after the cancellation receipt suppresses the late notice
when the founder has continued that root. A changed session,
unrelated claim loss or replay supplies no such authority. See the
[ordinary return races](../specs/2026-05-26-cancel-race-design.md#ordinary-return-after-guard-b).

Retry refusal uses two separate transactions. A atomically records the existing
feedback result and orchestration audit and returns the parent to PENDING while
preserving its original session and counters. B takes a fresh writer reservation,
checks A's exact pending fingerprint and feedback row, and holds that reservation
through the actual synchronous nonblocking enqueue. B writes nothing and always
rolls back its reservation. Cancellation committed before B means zero insertion;
if B wins, cancellation may commit after insertion and the queued item cannot
claim a cancelled task. Queue failure preserves A's pending feedback and releases
the reservation. Queue insertion is not a task claim or an exactly-once crash
boundary; startup may enqueue PENDING again. Other feedback paths, general chain
advancement and restart policy are unchanged.

The shared host-session owner (task/thread/dream/wake/schedule) finishes,
reconciles/publishes and invokes the producer terminal hook before lease release.
Concurrent run/cancel callers share one accounting/publication attempt; a different
thread waits for settlement, including contained publisher Exception handling,
before terminal/release. Same-thread claimed callback reentry remains a no-op.
The condition never spans callbacks; every owner exit settles/notifies, without
retrying callbacks or copying owner errors to waiters.
THR307seq117 wires the process-group backend’s1s sampler and retains authenticated
identity history through fresh terminal observation. A current original or
previously authenticated live same-group witness is required before each group
signal. Unknown/partial/capped observation closes the measurement gate and never
becomes CLEAN from provider success; the original terminal reason survives
cleanup_error. Sampling settles before terminal publication/release and cannot
resurrect a retired token or alter final evidence. Finish waits its direct Popen
when the bind-time terminal gate skips body/on_started/sampling. This does not
prove native TaskInvocation journal settlement: the disposable verifier maps
that consumer in source only. Known escaped survivors remain visible; unobserved
between-sample escapes, independently owned Jobs, uncontained fallback, genuine
Mac/systemd behavior, crash cleanup and historical ownership remain root-owned
gaps. No callback or native ownership writer changes.

## Task memory render and impression (THR-091)

Task-start consultation (THR-091 seq633) is defined by
`runtime/skills/bundled/start-task/SKILL.md` step 2: before the first substantive
decision, select and read up to two memories pertinent to the actual task and
apply their relevant constraints. Zero is appropriate when none is relevant;
bodies already in context, including full-body directives, need no reread.
No ritual fetch/search or quota of two is required. Search is available for
relevant missing recall. Task history, explicit referenced-task recall and KB
obligations remain. The digest gives a short canonical `happyranch memory get`
cue; this wording changes neither ranking nor packing. Copy length can change
actual exposure at budget boundaries, so compare rendered pointer/full-body
metadata rather than assuming identical shown sets.

`_run_agent` retains the structured `MemoryStore.render_memory_digest` result
through prompt construction. `build_memory_digest` remains a string/None
wrapper. Selection/rendering occurs once; only appended item blocks contribute
exposure. Fit directives are full bodies, fallback directives are pointers;
body/title/header/nudge mentions and nonrendered candidates are not item IDs.
THR-366 change set A ranks each rendering group by search term score against
its task brief, then newest `updated_at`, then title/ID. The shared search
tokenizer/term weights apply after digest-only `_DIGEST_STOP_WORDS` filtering;
zero-match entries fill remaining space by recency. Salience and lineage boosts
no longer rank the digest. The existing directive-first full-body lane, pointer
fallback, character budget (default 1,500; configured 0 disables) and nudge
placement remain. Lines keep provenance and omit the salience label; stored
salience and `_index.md` rendering stay unchanged. Actual shown sets can differ
with ranking and copy length; exposure comes from this render, not rank alone.
Impression keys/types and `digest_ids` ordering semantics (full bodies then
pointers, each in actual render order) remain unchanged.

Only appended items with string IDs satisfying the existing `ID_RE.fullmatch` contribute identity metadata. Null, missing, nonstring or malformed IDs remain rendered byte-for-byte under the existing permissive parser, but contribute no identity or ID fragments from their representation, title or body. A malformed-only digest still launches normally and emits no impression; valid neighbors retain exact modes/counts. Strict writer validation still rejects malformed caller-supplied metadata before insertion.

After the existing trusted publication/SessionTracker binding and before
`session_start` and executor launch, bootstrap emits one existing impression
for actual items, with `memory_telemetry_version=1`, `pointer_ids`,
`full_body_ids` plus the old accurate digest fields. A header/nudge-only result
has no item exposure and emits no impression. Audit task scope/action and
lifecycle/error handling stay unchanged. No metadata is recomputed from memory
files after injection. The legacy extractor remains supported but bootstrap no
longer uses it. The unchanged resolver still prefers digest to search.

The ordinary `host_supervisor=None` launch retires its own SessionTracker
binding after `executor.run` finally returns or raises, including all internal
429 attempts. The existing `clear_if_active_session(task_id, agent, session_id)`
removes only that generation's active context, PID and control; newer same-task
generations and other tasks survive. The invocation remains usable for callbacks
and memory attribution until that final exit. A retired SID still permits memory
get/search but earns no task/session credit. Result identity, task classification,
scratch/report ordering, one-shot recovery and contained pre-release cleanup
remain unchanged. Ordinary source tests do not establish installed or contained
acceptance.

See the feature guide for the exact optional JSON validation/legacy contract.
Recovery/unattributed launches do not gain task eligibility from a version;
`session_start` is intended invocation rather than complete launch census.
The source-side G3 observer records independent intended invocations and frozen
expectations as described in the feature guide. G1 canary/epoch authority,
current-serving census acceptance, G4 consistent acquisition,
full reporting and installed acceptance remain OPEN; both reports stay
fail-closed. No collection starts here.

The `_run_agent` observation wrapper preserves its caller signature, bootstrap
body, original registration/impression/start/launch/cleanup order and returns or
raised exceptions. Intent reservation precedes preparation; SID and immutable
expectation observations remain at their actual assignment/render boundaries.
A finally observation retains unknown early phases and the exact invocation's
terminal outcome without clearing or rewriting any SessionTracker generation.
Counters/metadata use a short observer lock; persistence takes the observer
writer before Database, with no Database-held caller entering the observer.
Concurrent boundary metadata is drained synchronously by an observation boundary,
without a timer/service and without holding metadata locks across application
callbacks, rendering, executor/supervisor or task completion.
Sealing checkpoints counters/digests without querying history on the callback
path; its diagnostic is `census_not_reconciled`. Only a complete zero-write read
validation reconciles the seq480 current-boot/epoch activity and required
lifecycle/ancestry/retry/QA/job/control closure. Current old-retired-SID activity
retains the preboot interval; unrelated global SID sharing is outside admission.
Historical memory_read ownership comes from payload.task_id, preserving outer
AGENT scope. Each capture exhausts one bounded existing action read and selects
only required full-history owners; late preboot rows are rediscovered at closing
and commit. Exhaustion refuses, never a truncated absence proof.
Missing required evidence and related contradictions refuse. Closing and locked
publication reads recompute membership, including later controls/results/retries,
with coherent native snapshots and full semantic serving/evidence comparison.
The corrective memory spec defines finite encoded-work, transport, SQLite VM and
cooperative lock deadlines on public/native reads and their scan-measurement/RSS
limitations. The private guard precedes coherent/synchronized lock admission;
nested reads share its original budget and restore connection settings. Limits
never authorize a prefix, clear a sticky error or change producer behavior.

The seal-action audit GET reads the actual serving OrgState through its
`memory_collection_observation` accessor. Short nonblocking observer snapshots
and database-revision reads bracket bounded interpreter/source/registry/file
identity acquisition. DB admission waits at most0.5s CUMULATIVE across both
bookends/all attempts within the ORIGINAL deadline; nested reads share accounting.
No database-held callback enters the observer, no metadata lock spans file reads,
and GET never reseals or writes collection history. Concurrent-write movement
alone retries a wholly new complete pair under unchanged aggregate SQL/file/work
limits, retaining charged raw failed pairs in existing bounded logs. One complete
stable pair supplies acceptance; no halves are combined. Hard errors, sticky or
malformed state, observer replacement and original identity/source/boot/cohort/
profile/provider/path drift refuse immediately. A held metadata lock, exhausted
DB allowance/deadline, pending preparation/writer or unresolved movement withholds
`data_through`. Failure is local to
this read and cannot poison launch/callback/startup outcomes. A stable cutoff is
source evidence only.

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

G1 epoch references are projected only after complete
original acceptance and current-health validation, with stable evidence/source
bookends and zero reader writes. Both successful `_log_step_result` arms
reconcile their exact admitted row after existing completion logging; failure
withholds authority without changing the ordinary callback/decision outcome.
Database publication serializes observer then DB, rechecks records inside
BEGIN IMMEDIATE and appends only new audit rows. File/output acquisition stays
outside the DB reservation. New initial/reset checks probe age at final commit;
equivalent replay authenticates the original committed boundary and preserves
its ID/time. Invalidations remain append-only; reset requires fresh QA and exact
predecessor. The exact closed projection is in the corrective memory spec.

G1 owned-job admission preserves the original submitting invocation. A completed
independent QA result may retain that SID, or use exactly one ordinary same-task,
same-agent job-result continuation. The latter requires the existing submission
audit's original SID corroborated by unique original identity/start records, the
actual original blocked result and its complete job wait, matching completion
and blocked audits, and one orchestrator resume with the same wait and actual
terminal owned-job outcomes. The referenced probe job must still be completed
exit0 with its original command, ownership and complete stdout/stderr evidence.
The two contiguous ordinary child/worker identity/start tuples must match actual
parent/type/provider/model facts; the current completed QA result independently
passes the existing admitted-role check. The blocked callback follows submission;
both the resume event and new identity follow blocking and precede the resumed
start, which precedes the final result. Identity preparation may occur on either
side of the resume audit. Job completion can precede the blocked callback, but
must precede resume. Audit-ID and timestamp order must both agree with these
causal boundaries. Before timestamp selection, the reader establishes the audit
interval from the unique original identity through the unique resumed start and,
separately, the task-result interval from the unique original-SID blocked result
through the selected final result. Every intervening same-task row is checked;
misdated rows before the original identity or after the final result cannot
disappear. Missing or unparseable timestamps fail closed. Timestamp-overlapping
evidence outside the ID intervals still participates in ambiguity checks.
IDs from different tables are never compared as one clock. Legitimate earlier
history and later callbacks outside both intervals remain outside this chain.

Only ordinary `block_submit` and `job_terminal` resume triggers are supported.
Every waited job needs its actual matching owned terminal record; unavailable
records, missing original submission SID, mismatched waits, duplicate/conflicting
evidence, intervening invocations/starts/results, recovery-purpose launches and
retry/startup-recovery paths refuse. A supplied SID, same-agent/task label or
absence of contradictory rows cannot replace these positive joins. This read-side
correction changes no writers, storage, public envelope, job/session lifecycle,
independence, probe plan, current installed health, final-commit freshness,
original-epoch continuity or atomic publication rules. Source verification and
merge establish no installed C acceptance or collection start.


### S2 initial draft consumers

The document-review @2 compiler supplies the abstract author, role kinds,
reviewer membership, output, outcomes, return/revision and submission capability.
Activation binds current authorized actual principals separately and snapshots
both raw definition and compiled contract. Only declared author inputs appear in
the task brief; the immutable context retains all authorized pins/bytes. Claim,
prelaunch and discovery load that exact retained template through the activation
owner before checking current role membership. The task allocator, host keys,
receipt-bound callback/result, containment and recovery owners remain unchanged.
A successful author completes a draft; no submission, reviewer task, signature,
join or manager decision is produced. Historical @1 closure reconstructs its
original bytes without adding @2 defaults. New @2 closure matches only @2 requests,
exact template pins and its original retained authority publication.


Current S2 source supersedes the earlier U2A/U2B prerequisite statements that
activation has no readiness consumer. Admission and prelaunch use captured
canonical/profile bytes, then async serialization, selected sorted profile
leases, org publisher/publication ownership and the synchronized DB writer.
Discovery/file reads/awaits and external host/queue operations stay outside
durable ownership; changed selected targets refuse before fresh discovery.
`TasksMixin._insert_task_uncommitted` is consumed by this admission writer;
ordinary `insert_task` keeps its supplied-ID, all-field and self-commit behavior.
Admission retains synchronized writer ownership through rollback on commit
failure, before releasing the publication lease. Its complete canonical context
includes the actual allocated root, original actor/time, exact template and
authority pins, binding and intent identities. The 1MiB limit applies to those
final bytes. Historical receipts verify the full retained closure against its
original authority publication without reading current source files or
substituting current eligibility.

Historical document execution (retired by THR-336 cleanup B): the classifier read genuine draft/F5 bridges before ordinary task
claim, startup, completion decisions, retry, reaper or portability cancellation.
Unrelated tasks retain legacy ownership. The attached activation owner verifies
full canonical semantics before any draft enqueue/dispatch/reconciliation;
missing attachment or invalid/dual closure remains reconciliation_required.
Current author occupancy is captured from the real tracker outside durable
ownership and rechecked against current task bindings and the wake runner's
running work-hour rows in the writer. Work-hour occupancy does not require a
task tracker binding. Admission,
claim and prelaunch refuse a busy author, including another work-hour invocation;
receipt eligibility reports the same pending blocker separately from immutable
roles and original pins. The draft's own session does not occupy a second slot.
No fallback principal or new work-hours scheduling policy follows. Postcommit enqueue is advisory; startup and the live periodic reaper rediscover
that same authenticated intent. The periodic workflow owner revalidates queued,
no-launch work and current authority/capacity under the existing admission fences,
then uses the real queue deduplicator after profile/org/publication/SQLite release.
Capacity refusal waits for a later periodic tick. Receipt replay remains read-only
and does not notify. Final claim/prelaunch rechecks prevent a stale notification
from granting execution; uncertain, foreign, malformed and dual closure never
become replay permission.
If the author becomes busy after claim but before launch reservation, the exact
unlaunched claim requeues its same task/intent. The supervisor receives the
original refusal and clears that registered session; no failed draft, replacement
attempt or observed launch is fabricated.
Claim0 with affirmative no-launch can recover; possible launch is uncertain.
Orchestrator's existing session, prelaunch, genuine RunningHandle and finalized
SessionOutcome/Receipt seams supply evidence without changing host/tracker APIs.
Runtime session, effect key and backend handle remain distinct. Session
registration is insufficient to establish running. The actual handle's request
identity must match the durable host effect key. Final quiescence consumes the
same AdmissionRequest object sent to the supervisor, with its initial attempt;
a same-valued foreign request or retry-numbered outcome cannot settle the draft.
The receipt remains supplied by the existing finalized supervisor callback.
Neither supervisor return
nor successful callback transport alone completes a draft.

Database's existing INTEGER result writer joins callback and canonical draft
event atomically; both transport retry seams validate full stored payload/result
closure. Early callback can await host acknowledgment. Completed event retains
SQL result_id NULL and joins accepted result in its canonical bytes. Cancellation
fences before opaque containment outside locks; only affirmative no-launch or
exact finalized quiescence permits terminal settlement. Missing callback, launch
identity or quiescence stays owned and blocks drain. No ordinary manager decision,
parent propagation, retry/delegation or F5 submission/review producer is used.

Complete legacy release references also cover independently pinned v0 and
historical authority-v2 constructor inputs, including the organic additive
migration order. Each reference runs current generic migrations and the
requested F/E/G/H installer on its own disposable database; the comparison
includes every SQL object. A candidate never supplies a baseline, and any
required reference failure or unrelated object still refuses. This changes
no observed-only authority-v2 claim rule.


## Root task Pause and Resume (THR-292)

Stored `in_progress/delegated` is delegation bookkeeping, not outstanding-child
or running-process evidence. Task list, roots and detail serialize optional
`child_wait` in the same coherent database snapshot as their parent rows. The
closed `{state, observed_at}` observation distinguishes unresolved non-Pending
child work (`waiting_children`), only unresolved Pending work (`pending_children`),
nonterminal rows with an exact current completed report (`child_results_received`),
and all-terminal or authoritatively empty children (`continuation_pending`).
Incomplete, malformed, capped or deadline-exceeded reads are `unavailable`.
The reader reuses the existing exact child/agent/current-SID completed-report
predicate and terminal states. It invokes no eligibility, admission, result
consumer or wake. At most256 direct children (query257),1000 inspected children
and250ms additional observation work per response/page are allowed, with no
refill. These limits do not guarantee response performance or constrain execution.
No model/store/schema field is added and no stored status/block_kind/note changes.

This observational extension does not consume results or grant runnable/joined/
resumed status. Partial recall is never zero. Execution, chains and wakes retain
their existing owners; current observation does not prove process quiescence.

Pause gates future execution commitment of the actual root tree, not the lifecycle or accepted-result consumer. Pure preparation precedes the short final admission writer. The existing workflow authority validator is shared by public admission_writer and private draft composition; profile/publisher ownership and short lease transactions precede binding/root/DB/terminal ownership, with rollback before release and no ownership across waits. Final admitted cleanup ACTION runs unlocked under its real scheduler owner; known prompt suffix is retained and interrupted ACTION stays unknown. SAME-owner retry/recovery retains original identity and budgets and is durably rediscovered. Genuine manager supersession keeps its separate NULL-parent unheld successor; a held predecessor does not hold that root. Terminal cleanup refuses uncertain/held execution. Details: [current Pause contract](../specs/2026-10-10-root-task-pause-resume.md).

Pause reads all current non-recovery tracker bindings inside the serialized root/DB writer and keeps the short tracker mutex through COMMIT. Durable positively-running evidence, exact current task/agent/SID and server-admitted ordinary purpose must agree. New or moved bindings are considered there; ended or replaced SIDs are excluded. Advisory pre-request snapshots never decide capture. The tracker mutex is a leaf lock: no binding lease is acquired beneath root/DB, and no await, host/provider operation or backoff runs under these locks. Duplicate Pause preserves capture; Resume followed by a new Pause replaces previous-generation capture.

Retained Pause retries admitted through v2 preserve their original tagged generation and authenticate full already-settled proof at rediscovery, adoption and final commitment. Ordinary-purpose running entitlement includes normal v2-admitted managers; workflow document-only and completion-recovery sessions remain excluded. Unheld pending auto-jobs require the original server submission audit and immutable job digest after session settlement. Late genuine callbacks use existing result consumers while held without launching a provider. Interrupted result-processing tails retain unknown tree evidence after producer settlement.

At job end, Linux jobs launched with a healthy systemd user-scope backend
stop their own transient scope and require fresh generation-bound whole-cgroup
emptiness after leader reap before closing the job Pause entry. This covers
setsid/daemonize descendants and the original group/session. Any scope/unit read
error refuses closure. The duplicate org-fence fd closes only after that positive
proof; daemon-owned fence guardians remain outside job scopes.
macOS and Linux hosts without a healthy scope backend retain THR-359 OPTION A:
killpg ESRCH plus complete original-session emptiness, with the accepted
setsid/daemonize escape blind spot. Linux fallback is recorded in saved stderr
and a containment sidecar. All unconfirmable cases, failed tails, missing handles,
restart/legacy Pause entries and historical unknowns remain unknown; periodic/
startup do not re-probe those entries. Terminal status/PID absence never proves
closure. See the [job scope contract](contracts/jobs-and-cleanup.md#linux-job-scopes-thr-307-seq513). Only affirmative failure before runner entry closes a no-launch reservation.

For a clean built-in Codex omission, the server retains the requested Model provider from the original launch. The private Pause journal keeps its outer version. A new `recovery_return` adds all three fields `selection_version` (integer 2), `origin_executor` (codex) and `requested_model_provider` (validated ID or explicit null for Default). A legacy five-field record is readable but does not prove Default. Partial extensions and invalid values fail journal validation. Selection evidence never comes from a later settings read or an audit projection. A changed executor or provider prevents continuation and the current owner records a conditional refusal. A preclaim hold preserves the unspent opportunity. Existing callbacks and ownership take precedence.

For an ordinary Linux Codex rate-limit retry the supervisor grants a new attempt before the private launch scope accepts the copied request. It must match the current reservation, session and stored host ordinal. The previous attempt must have closed with a retry winner, or the owner must have adopted the exact deferred retry after backoff. The same cancellation token binds a fresh control on each grant. A cancellation already signalled is replayed at registration. Completion recovery remains one-shot.

The Pause writer prices retained entries and their pending count and escaped-byte growth before accepting a new preparation. An ordinary built-in Codex launch also needs space to retain the original unknown alongside its recovery. Before committing a step the writer reserves both copies of the cleanup facts, the retry metadata on the original, conversation and selection metadata on the recovery, and one future diagnostic. Only the replacement can append that diagnostic after the split. When reclamation is enabled, the reservation includes possible action output until the captured suffix gives an exact escaped cost. Pressure from another live producer defers the launch before the claim. A lost commit response requires checking the stored journal, task and recovery episode before changing the in-memory owner. Unknown ownership blocks release.

For a Linux scope, the first process waits for a separate target decision. Its PID records native launch only. The worker checks the original scope, waiting image and selection before each write of the argument frame, including after backpressure. The one-second handshake deadline also bounds authorization. A cancellation or timeout observed before permission stops the transfer. The worker requires complete argument readback and never repeats an uncertain permission write. Normal prompt delivery requires evidence of replacement on the same live process. The selection exclusion ends on proved handoff or verified closure. Process exit, the containment receipt and durable producer settlement are separate observations.

On a lost Linux launch return, check whether the host actually bound the
original handle. A bound interruption uses the original cancellation and
finish owner. An unbound waiting child receives EOF without permission.
Retirement requires the original child wait, closed streams, watcher exit,
the same boot and scope generation, a terminal unit, an empty hierarchy
and no surviving remembered processes. Only the matching registration
can be removed. A second abandon cannot retry an uncertain stop. Even
after local withdrawal, a host that entered the backend without a receipt
retains its original guardian and cleanup obligation.

Before upgrading, let verified pre-feature Default work settle naturally on its unchanged original owner. A hold can delay the upgrade. Never infer Default from a five-field recovery record. Downgrading is unsupported. Keep older software away from extended records even after the provider is cleared. See [Model provider compatibility](runtime-and-configuration.md#model-provider-compatibility).

Unclaimed completion recovery retains the actual original return and SIDs while held, with no running deadline. Its 120-second deadline is pinned atomically with the accepted real admission/claim, binding and launch journal. Preclaim/admission waiting spends nothing; claimed recovery retains its expiry across Resume, duplicates, retry and restart, including committed no-launch failure. Unresolved original host/tree evidence is separately retained under the original session/owner/generation before recovery conversion. It remains an unknown drain blocker after callbacks, terminal lifecycle, restart or quiescent recovery, without owning a new producer. Known-quiescent originals add no unknown blocker, and deferred unclaimed recovery alone is not execution.


The original PR1022 L4 run at `6472d886` retained an internal timeout exit 124,
not complete recovery proof. Its incremental traces identify a missing bound
completion audit for successful human-team leaf recovery, two failed-recovery
reads of a nonexistent supervisor method, and fixture startup fingerprint
refusals. Human-team completed recovery now atomically records the actual
INTEGER result and recovery session in its completion audit; historical
agent-team payloads retain their prior shape. Failed recovery reads shutdown
from the existing admission controller without changing host enforcement.
Test-side compiled-code fingerprints use marshal format 2, retaining full
code comparison while excluding object-sharing reference flags. All 224 C4
parameters and their original behavioral assertions remain. These corrections
are source readiness; final-head hosted execution and the existing held proof
inventory remain required, and no partial result is a feature-readiness claim.


The original PR1022 L4 archive at `18e01cfa` retains parent/command exit124,
45 failed calls, 24 passed calls, two setup errors and one interrupted setup-only
case; it is not complete 224-case proof. Its task teardown emitted the existing
informational `task_scratch_report`, which the human failed-recovery reader had
incorrectly treated as foreign causal history. That exact report action remains
informational. Failed recovery permits only the native task-scoped memory
observations: `memory_added`, `memory_digest_impression`, `memory_search`,
`memory_runtime_intent`, `memory_runtime_identity`, `memory_runtime_expectation`,
`memory_runtime_binding`, `memory_runtime_launched`, `memory_runtime_terminal`,
and `memory_collection_seal`. Agent-scoped memory read/update/promotion/lifecycle
rows are outside this task history; collection acceptance/invalidation controls
are not informational recovery exemptions. The exact native launch/refusal
observation `task_native_launch_boundary` is also informational; it does not
select or consume the recovery result. Session starts accept exactly the native
five required keys, optionally with a nonempty string `reasoning_effort`.
Job audits are separately authenticated, never informational: `job_submitted`
accepts the exact legacy shape or journal shape with `submit_session_id` and
`submission_digest`; `job_auto_started`, `job_run_started`, `job_run_completed`
and `job_run_failed` accept only their exact native shapes and an existing jobs
row owned by this task and worker. Any recorded submit session must be the
original or selected recovery session. Submission metadata must match the job;
the journal digest must equal the native submission producer's SHA256 over the
persisted submission fields, including script bytes and creation time. Every
accepted action requires a consistent persisted lifecycle with aware, ordered
creation/review/start/finish timestamps as applicable. Start audits require an
actual start and a running, completed or failed row, with matching recorded
runner, working directory, timeout and interpreter. Pending rows cannot carry
launch or terminal metadata; running rows cannot carry terminal metadata.
Submission and automatic-start actors are the worker. Legacy internal
`job_run_started` uses `founder` as both actor and recorded reviewer; terminal
actors match the recorded runner (worker or founder). Terminal audits require
the matching completed/failed status and finish timestamp, plus a start/reviewer
and output paths for launched runs. Completed rows require integer exit/duration
and no failure reason. A native prelaunch `spawn_failed` refusal is worker-authored:
no start, review, working directory or output paths, false review requirement,
NULL exit, zero duration and a finish at or after creation. Terminal exit,
duration and failure reason must match the job row. Foreign ownership,
malformed shapes and extra keys refuse. Unknown actions, including a
dictionary-payload `memory_unrecognized_transition`, refuse as
`ambiguous_history` before failure, review, marker, job or parent effects.
Selected result/session/owner, review ordering and replay fences are unchanged.
Fixture jobs are submitted
by the original ordinary child before clean omission, never by the purpose-bound
completion-recovery session. The restart-only no-job observer excludes the initial
marker-interruption launch. Native diagnostic events link fully flushed JSON
without replacing existing events, and actual job-submit refusals are retained
before assertions. All 224 C4 cases and their behavioral assertions remain.
These are source corrections only: no new behavioral execution, GREEN,
causal/restoration/repetition or held migration/restore/reboot proof is claimed.

U3a(c) completion routes select the existing draft or F5 review owner for exact
full callback replay, and recheck ownership under org.db_lock before the existing
binding lease and synchronized INTEGER result transaction. Generation/current
session, cancellation, Pause/Resume and uncertain containment fences remain.
Workflow trackers clear only through their existing terminal owner, preserving
callback-before-terminal reads. Cancellation and portability select that same
owner; a transport result or PID cannot prove quiescence. No callback is a
signature and no reviewer request is automatically approved.

The U3b(a) internal checkpoint extends the SAME F5 chain with an immutable,
state-preserving findings stage. `WorkflowReviewDispatcher.terminal` first lets
the inherited native owner commit the actual callback/host closure, then invokes
agent receipt admission after releasing internal locks and before tracker clear
and supervisor capacity release. Lifespan/reaper handoff discovery also invokes
completed-review receipt discovery for result-before-consumption recovery. Neither
consumer relaunches uncertain work or infers quiescence from PID/TTL absence.
The authority writer appends authentic INTEGER-backed result/assignment/receipt
identities atomically; matched graph readers reject partial/forged closure.
Stage/callback/verdict alone is unsigned. The U3b(b) internal human producer
accepts only the existing server-derived Founder WorkflowTemplatePrincipal and
rechecks it before selected-grant/private-H decoding, after lock waits, within
BEGIN IMMEDIATE, and before commit. Full pinned generic human kind/outcome,
subject/revision/raw digest, recipient/generation, activation/context/binding/
grant/current authority/source validity/cutover and contributor independence
bind the saved closed bearer proof. No human task/session/result, assignment,
agent evidence bridge/stage or host-quiescence witness is invented. Historical
proof validation is separate from current admission. Exact actor/key/full-command
replay returns the original immutable receipt; changed body/key reuse conflicts.
The selected response preserves other requests/findings. U3b(c) then collects
ALL current template slots in the same writer: objections close the round with
instance reviewing and derived needs_revision/owner action; all approvals under
current approve-planning-input authority atomically close round/instance and
append ONE service:workflow_review_join event plus exact replay. All receipt,
actual result/assignment, grant/binding/context/artifact/revision/raw digest,
recipient/generation and contributor witnesses revalidate after waits. No fixed
product/role/count branch, fourth signature, fake human evidence or r2 exists.
The historical join reader follows complete receipt validation without recursive
schema calls; full immutable service proof grants no current write/use. Internal
validity reports later source/authority holds separately, preserving joined
history. Closed objection rounds keep an owner revision drain blocker. Existing
reaper discovery consumes missed-last-response collection and proceeds past
ordinary held items while exposing corruption; no parallel scheduler. The H
completed-source fulfillment remains; deferred active direct-submit is unproven.
U3b(d) mounts human public write and selected signed reads with explicit safe
projection and matching served/CLI/shared-TS models. Reviewer staging/native denial are described above; direct-submit
remains deferred; root public smoke465 and
later owner/revision/recovery/UI acceptance remain dependencies; keep the draft unaccepted/unmerged. See the
exact internal grammar in [Features And Invariants](features-and-invariants.md).

### Historical F5 reviewer launch supplement (seq475/493; removed in P1b)

`WorkflowReviewDispatcher.reviewer_instruction` and its orchestrator injection
were removed with the review mutation transports. No fresh reviewer supplement
is rendered. Stored briefs/scopes and their history validators remain intact;
the P1a `_eligible` and `_dispatch_pause_owned` admission fences, selected GET,
and native session/callback/terminal/cancel ownership are retained.

## Exact failed-continuation reconciliation (THR299)

Literal v1: Founder seq4/11/13 and SAME root TASK10725 authorize exactly org happyranch,
team engineering, manager engineering_manager, FAILED TASK10343 → existing
TASK10554, current TASK10565, original thread THR293. Only TASK10725's genuine
ordinary manager session from THR299 may operate it. Its actual registry,
tracker context, active generation, unique manager_decision session_start,
and unique dispatch/invocation/trigger/system-message/audit joins corroborate
that literal scope. Thread origin THR299 must be composed by engineering_manager
from TASK10565; saved dispatch system sequences are 5 (operator), and
15/23/54/62 for 10319/10343/10554/10565 in THR293. IDs, bearer possession,
caller headers and brief prose alone are insufficient; no arbitrary pair or
replacement owner is authorized. Current configured manager must be the same
executable agent; recovery/worker/thread-purpose sessions refuse.

POST `/api/v1/orgs/{slug}/tasks/{task_id}/reconcile-failed-continuation` accepts
exactly version integer1, operation_key, existing_successor_id,
current_descendant_id, thread_id, operator_task_id, session_id and
expected_state_digest. IDs are exact nonempty UTF8 strings ≤256 bytes;
operation_key matches `[A-Za-z0-9._:-]{1,128}`, digest is 64 lowercase hex.
Duplicates, floats/NaN, coercions and extra fields refuse422 invalid_request.
The digest comes from the one GET preflight below. It is advisory and rechecked
inside BEGIN IMMEDIATE. The sole durable change is one current-time
`failed_continuation_reconciled` audit on TASK10343; task status, original
children/results/parents/timestamps, failure/retry accounting, old edges and
queue/provider/notification state are preserved. Original FAILED dev10450
under10343 (revisit10409) and QA10329 under10319 retain their owners. The receipt
is not a task allocation or enqueue grant.

Ordering is org.db_lock → ordinary owner binding lease → short root-resolution
DB read/release → sorted TASK10565/TASK10725 pause gates → DB RLock → owned
transaction. No await, provider or file operation occurs under synchronous
gates. Fresh write/preflight revalidate roots, current owner claim/no landed
result, authentic evidence, unique bounded topology, both unheld root controls
and generations. Current10565 must be uncancelled in_progress (legitimately
parked is allowed);10554 and10319 retain their authentic SUPERSEDED old edges.
No hold is released; unavailable controls refuse. Coherent reads own and
rollback one SQLite read view; inheriting another transaction refuses.

The semantic command includes route org/task and all command fields except
transport session_id; canonical JSON uses sorted keys, compact UTF8, no floats.
Both canonical bytes and SHA256 must match. The stored closed payload has
version, operation_key, canonical_command, command_sha256, state_digest,
operator_binding, operator_claim, dispatch_bindings, old_edge_bindings and
snapshot. Snapshot freezes exact scope/key, registry, sorted task projections,
original session reference, result absence, origin/dispatch references, holds,
old edges, local retry rows and operation ownership. It excludes heartbeat,
progress, updated_at and raw secrets. Row digests preserve full original bytes,
including optional original session metadata. Evidence queries fetch4097 and
refuse evidence_scan_limit above4096 rather than truncate. This differs from
the unchanged20-root/19-edge graph bound.

Under writer serialization, authenticated exact replay precedes fresh
hold/digest/lifecycle checks. Same key/different command refuses409
operation_conflict; another key for the pair refuses409 pair_owned. Exact SAME
owner replay returns the original audit/time/projection with replayed:true and
zero mutation, including a genuine ordinary SAME-task session renewal. A new
owner is forbidden. Replay still requires current owner active/session/purpose
and no landed final callback. Timeout is not a commit proof: query receipt
first; keep the same command/key, never automatically mint another operation.

The minimal public receipt contains audit_id,timestamp,task_id,agent,action,
version,operation_key,canonical_command,command_sha256,state_digest,
operator_binding,payload_sha256. operator_binding contains task_id,agent,
positive INTEGER session_start_audit_id, full original session_start_row_digest,
session_id_sha256 and manager_decision invocation_purpose. Readers validate the
closed snapshot/command and original retained reference/unique SID evidence,
dispatch joins and old producer bytes. No raw SID/token/workspace/provider
metadata is published. receipt_sha256 hashes that canonical projection. Hashes
are attribution, not cryptographic tamper protection. Historical validation
does not demand original owner liveness or compare its original SID with today's
tracker. Missing/conflicting original evidence refuses, with no read repair.
Before SID selection, every relevant owner session_start row must have a
positive INTEGER identity, exact task/action/manager, timezone-aware timestamp,
stored-text strict JSON object and nonempty UTF8 SID/purpose (each ≤256 bytes). Missing or
malformed required fields, wrong-agent history and duplicate selected SIDs
refuse409 original_session_evidence for fresh selection and historical reads.
Valid nonselected historical purposes and finite optional metadata remain
compatible; only the selected operating session requires manager_decision,
with the existing403 ordinary_purpose_required refusal. Historical readers
validate retained original bytes/digests without substituting current liveness.

ONE GET `/api/v1/orgs/{slug}/tasks/{task_id}/retry-verification` has mandatory
mode and closed selectors:

- retry: target_agent required, failed_child_id optional; no session header.
  Returns version/mode/org/parent_id/target_agent/failed_child_id/valid/path/reason/
  advisory:true. Existing parent absent404; missing child returns200 invalid
  retry_not_found. Invalid paths are empty. Terminal parent alone adds no blanket
  read denial. Same-parent, FAILED/same-agent, unresolved local-failure priority,
  old producers and bounded traversal retain their existing rules.
- preflight: exact predecessor plus version lexical1, operation_key,
  existing_successor_id,current_descendant_id,thread_id,operator_task_id and
  exactly one X-HappyRanch-Task-Session header. No digest input. Returns only an
  eligible:true target, original operator_binding, expected_state_digest and
  advisory:true with version/mode/org/predecessor_id/operation_key. Failed
  eligibility is a refusal without a digest or reservation.
- receipt: exact predecessor plus operation_key only; ordinary read bearer,
  no owner/SID/liveness requirement. Returns version/mode/org/historical:true,
  the identical immutable receipt and receipt_sha256. Missing404
  receipt_not_found; conflicts/malformed original evidence409. Historical
  authority and today's retry validity are independent.

Duplicate/unknown/missing query fields, wrong combinations, forbidden session
headers or GET bodies refuse422. All reads/refusals have zero durable task,
audit, result, counter or queue effects. New refusals are `{detail:{code}}`,
without caller secrets. Existing bearer401 is unchanged; scope/manager/purpose
403, unknown404, inactive/session/evidence/staleness/hold/conflict/topology409,
shape422 and control/busy/storage503 remain distinct. Unexpected server errors
do not commit partial producer work. Old readers cannot consume this producer;
rollback requires compatible code and never deletes or rewrites receipts.

The failed predecessor exception is confined to this fully validated producer.
Every retry consumer uses the same verifier. Final claim and retry checks still
run in try_delegate_one/many's writer; only Committed enqueues, LostClaim writes
nothing. Advisory GET is never a spawn permission. C01–C10/four-answer design
is TASK10737; Founder299seq11 accepts qualified evidence while naturally
allocated synthetic new-producer positive, dependent replay/race/crash and
causal/restoration/repetition/instantaneous queue proof remain UNPROVEN. Static
or isolated fixtures are not public acceptance. General integration SKIPPED24342;
Python units retired; no ad hoc Product E2E. Actual post-install receipt and
both original retry validations are owned by SAME TASK10725, before naming use.

### Closed THR291 version2 continuation (Founder seq518/525)

The same POST and GET additionally decode integer2 / lexical `--version 2` for
ONLY happyranch/engineering/engineering_manager, route predecessor TASK13112,
existing_successor_id TASK13203, current_descendant_id TASK13217, thread_id
THR291 and operator_task_id TASK13286 (wire IDs retain their hyphens). All body
fields, strict scalar/UTF8/16KiB rules and envelopes remain as above. Only command,
receipt and preflight versions become1|2; response/history/retry envelopes stay1.
The v2 descendant is historical FAILED13217, not the live source operator.
This adds only FAILED13112→existing13203. It preserves the genuine13203→13217
supersession and requires no outgoing13217 edge;13286 is independent, not its
successor. Neither terminal historical parent can spawn, and13286 still has no
verified ancestry to QA13184. This receipt does not authorize its old QA retry.

The four original reply invocations bind actual triggers separately from Founder
approvals (root: invocation / trigger speaker+kind / approval / dispatch / audit):
13112:16506/495 founder,message/495/496/412325;
13203:16595/505 engineering_manager,message/510/511/417037;
13217:16608/511 engineering_manager,system/518/519/417747;
13286:16657/519 engineering_manager,system/525/526/422353, all in THR291.
Each invocation joins uniquely to its immutable ID/thread/agent/task/purpose.
Original message bodies are pinned by SHA256; system triggers authenticate the
actual earlier task-dispatched payload, not a generic manager-message exemption.
Closed system payloads include the original brief preview; trigger ≤ approval <
dispatch ordering and actual audit timing are required. Each v2 dispatch binding
adds exactly `founder_approval:{seq,row_digest}` distinct from `triggering_seq`
and `trigger_message_digest`. Its system dispatch digest covers the full original
message row, matching the later invocation's trigger digest where shared.
Original brief digests and invocation/trigger/approval/dispatch references freeze
in every saved copy. Origin source_approval/recovery_trigger copy approvals518/525,
not triggers511/519. Pure inventory validates all reference types/signed64/hash
syntax and these correspondences before relevance; selected history additionally
reconstructs the complete bindings from original SQL rows. Founder537 authorizes
this source correction, never a replacement original operator anchor.
The original old-edge audit
417748 remains authenticated by its escalation producer. No caller-supplied
ancestry/closure or missing-invocation shortcut exists. No historical process,
preparation, job or outer-settlement closure is required or certified.

Fresh admission requires actual current executable engineering_manager, a live
uncancelled/unblocked ordinary SAME13286 tracker binding, manager_decision start
and NO result for that selected SID. Ended13203/13217 SIDs, spent13286 SIDs,
worker/thread/recovery sessions and a terminal13286 refuse. Existing escalation
and separately Founder-approved continue must produce a genuinely fresh ordinary
session while13286 remains nonterminal. If it ends first, a human-selected exact
new operator binding needs a separately assessed bounded amendment; no arbitrary
future owner is authorized.

V2 holds sorted unique13112/13203/13217/13286 gates after the selected owner lease,
then DB RLock and ONE owned BEGIN IMMEDIATE. Fresh preflight/writer require raw
held=false/even generations even on terminal roots. The fixed snapshot contains
those four roots plus QA13184, its FAILED13112 parent/revisit13135 identity,
original dispatch bindings, Founder518/525 references, the one old edge and
per-root bounded sorted child projections/result row hashes. Snapshot local_retry
uses parent13286 and both agent observations; historical validation retains
original identities/rows without requiring later unchanged owner lifecycle or
membership. Fresh writer recomputes all relevant state, results, children,
registry, topology, controls and digest. Heartbeat/progress/updated_at remain
excluded. No task/result/child/control/queue row changes occur.

Every bounded global receipt envelope/canonical command is decoded before
selection. Both closed saved shapes receive pure nonrecursive primitive and
producer-consistency validation: claim/frozen owner/session/binding and exact
registry; sorted context-appropriate roots/children/statuses, dispatch membership
and sole owner/origin copy; closed pins and the variable legitimate v1 frozen
path or sole v2 old edge; sorted unheld/even holds (absent implies generation0);
local parent/agent/failed/retry correspondence and duplicated retry lists; v2
child/projection/parent and result/enclosing-root identities, including repeated
QA and local observations from the same capture. SQL-backed positive references
and nonnegative counters are bounded by SQLite signed64; bool is excluded on
every duplicated copy before equality. Full lowercase SHA256 syntax, optional
nullable metadata and unassigned observed children retain their producer types.
Malformed disjoint evidence refuses before a digest, successful historical or
advisory result, or append; this pass reads no original DB references or current
liveness. Stored version picks the immutable historical producer; relevant
receipts receive complete original-reference/frozen validation without recursive
receipt/edge scans. Disjoint valid v1/v2 operations coexist in either order;
keys stay globally unique and competing endpoints/producers refuse. Unrelated
valid insertion does not change the selected snapshot digest. Receipt GET checks
its actual predecessor route and requires no live SID. Same-key semantic replay
requires current same-owner eligibility but precedes fresh digest/hold checks;
another command/digest conflicts, and another key for the pair is pair_owned.

A later genuine independent outgoing supersession of operator13286 preserves
the original GET audit ID/time, canonical command and command/payload/receipt
hashes, and intact-pair advisory traversal. Fresh admission still checks the
operator's independent unowned topology and live eligibility: terminal13286 and
its successor gain no writer/preflight or old QA13184 retry authority. Original
dispatch/session deletion or drift, competing13112-outgoing/13203-incoming
producers, outgoing13217 and invented13217→13286 ancestry still refuse.

The writer refuses inherited transactions outside its rollback scope. It builds
and hashes the complete successful response before COMMIT. Insert/validation
failures roll back owned work; uncertain COMMIT or rollback errors remain503,
retaining primary/secondary causes. CLI sends once; transport/server uncertainty
prints committed:null/readback_required:true, preserves the exact file/key and
requires SAME-key historical GET. A missing receipt while a request is in flight
is not permission to resend. Old version1 canonical bytes and historical meanings
remain unchanged; generic coherent_read_view and final retry/spawn fences remain.
The corrected closed v2 requires this compatible producer and every saved/retry
reader even though the command/version/key and database schema do not change.
The earlier conflated trigger/approval shape cannot represent these four original
invocations and is not adopted or rewritten as valid history. Any actual retained
incompatible valid receipt requires explicit conflict resolution before loading;
never edit history. Rollback after corrected v2 persistence requires compatible
readers; a v1-only or earlier conflated-v2 reader is unsafe.

This is SOURCE only under ROOT13286 and accepted design13292/QA13299. Live POST,
installation/restart and any desired old QA retry need separate human action.
C01–C10 positive/dependent replay/race/rollback proof is NOT RUN/PROOF NOT RUN:
no exact naturally allocated isolated closed-producer venue is available. Existing
integration including callback/lifespan/SessionTracker is SKIPPED24342/211270–271;
Python units RETIRED. Lint and mirror checks supply no runtime/Product/custody PASS.



### Owner review return and selected readers (THR139 seq506)

The collection has the existing closed RevisionCollection fields, including current
validity and approved-use status.
IDs navigate independently authenticated readers and grant no access or approval.

Return readiness reuses the full read-only predicate consumed inside POST's atomic
writer: supported @3/@4 document contract/actions and I, full current authority,
a genuine successful Boolean-quiescent r1 source, all peers closed with an objection
and no join, no successor, same author and available capacity. A needs_revision
label alone is insufficient. POST retains replay/CAS/current
revalidation and allocation ordering.

Python units remain retired, integration SKIPPED24342, broad behavior/proof
UNEXECUTED and FOUNDER-WAIVED139429/430; lint/static evidence is not behavioral
acceptance.


## Disabled coding release catalog — K0

The K0 release reader/strict projection has no database, store, authority,
allocation or dispatch import. Its only public producer is the authenticated
existing-org catalog GET; CLI is its sole new caller. There is no consumed stage
prompt, coding action/parser, task/callback owner, setup/mapping writer or
execution admission in this slice. Catalog readiness remains false independently
of current authority, mappings, CI or document workflow state. Later K1–K6 are
serial exact-radius source slices under Founder THR139seq562/563, SAME ROOT
TASK10693; no stage engine or effect authority follows from K0. The amended v1
merge contract requires the exact independently reviewed head and successful
required lint/static CI on that head, independent scoped QA, normal hooks and
guarded manager merge. Target-base conditional support is optional later;
artifact comparison-base identity remains immutable across review/QA.

See [the current ordered-coding K0 contract](../specs/2026-10-14-ordered-coding-workflow.md).
Independent final-head source review/scoped QA and lint/static checks remain
separate gates. Python units RETIRED; integration including callback SKIPPED24342;
behavioral/negative/mutation/repetition/protected proof UNEXECUTED /
FOUNDER-WAIVED139429/430. No package/native build or ad hoc daily E2E is authorized.

## Bounded repository artifact source — K1

`repository_artifacts.py` supplies closed canonical saved binding/adoption/presentation
readers; the private `repository_artifact_objects.py` supplies bounded no-follow
adopted-primary-store copies, sanitized typed Git reads, recomputed object hashes
and complete raw base/head tree manifests. Allocation failures are category-only
storage_unavailable with no launch or acquired directory. Every refusal retains
the parent's acquired private-directory identity for owner remediation; process
quiescence and omitted child metadata do not prove cleanup. Worker cleanup stays
alarm-bounded; the parent performs no recursive cleanup and accepts success only
after witnessing directory absence. Unknown launch/nested process/reap ownership
remains internal. Retained directory identity is not a claim of present storage.
Saved validation proves historical integrity only. OrgState mounts `WorkflowRepositoryArtifactService`; its current
resolve operation categorically refuses before decode or object I/O because K2b's
authenticated adoption/current authority producer is absent. No constructor flag,
caller Boolean, record/digest or injected callback authorizes content access.
K0 readiness remains false and code activation still refuses before allocation.
Current document formats/producers, routes/CLI/DTOs/schema/receipt/recovery and
native permissions are unchanged. Later coding writers must ship complete selected
read/stage/prelaunch/receipt/closeout consumers with before-I/O admission and
post-await authority revalidation. No live adoption/setup, execution or coding
readiness is delivered. Python units RETIRED; integration/callback SKIPPED24342;
behavior/security/protected proof UNEXECUTED/FOUNDER-WAIVED139429/430. Source-only
review/static checks cannot establish reader-security or behavioral acceptance.
See [the current K0/K1 contract](../specs/2026-10-14-ordered-coding-workflow.md).

## Empty-only coding schema — K2a1

Founder THR139seq562 approving559/329 and sole ROOT TASK10693 authorize this
bounded source slice. Layout J is exact I plus `workflow_coding_mappings`,
`workflow_coding_runs`, `workflow_coding_attempts`, `workflow_coding_events`:
3987 UTF8 SQL bytes/SHA256
`2c4b556671ef76582cdcbaed1e68d8575d9648ce29773f52c3d947ceaeeb0d70`,32 event
kinds,17 expected automatic constraint indexes (4/2/7/4), no explicit index or
marker. F–I DDL/history and document @1–@4/r1/r2/one-human formats remain literal.
The complete owned-layout reader and every metadata/cutover path admit J ONLY
with all four coding tables empty and valid retained I/document/native data.
Partial/extra/changed layout, any populated coding table, reserved coding
format/pin/import/source ownership or native coding audit without its readers
refuses; it never returns legacy. Arbitrary document content is not a family
discriminator; formats/kinds are checked in owned metadata. K2a2 must supply complete populated saved-data
readers before any coding producer, including setup/import/mappings.

Workflow whole-reference selection retains F–J and adds workflow-only fifth
history `v2-chronological-20260530` (THR320seq150, accepted ROOT12848 composite
TASK12862/addendum, independent DESIGN-ONLY PASS12866). Its fixed whole seed is
56585 UTF8 bytes/SHA256
`9ac9a2034d63ecc502d4038b6d50f811692b8062c921c3d04115567f61ecaad7`:
195 objects independently constructed through complete historical Database
constructors bda5d062→1be72fe7 and the authentic thread sweep. Original S2 marker
and `sqlite_sequence(session_token_usage,0)` remain intact; observed/live schema
is comparison only, never constructor input. Both old preimages remain literal.

Legacy authority still admits ONLY fresh/v0/v2/v2-organic, rejecting the fifth
name before shared cache lookup even after workflow cache fill. Workflow and
coding-import support use the same workflow helper; six indirect coding
consumers retain their central reader/snapshot/admission contracts. Cache identity
remains `(layout,history,naming,Pause,team_move)`; ANY unavailable reference refuses
even if another digest matches. All nonNULL raw sqlite_master SQL ordered by
name participates, without normalization or object filtering. Authority-v2 stays
observed-only; generic Database/runtime-audit remain workflow-free.

Only fifth-history J uses whole seed → current Database → unchanged complete-I
initializer → shipped canonical coding DDL in workflow_schema_transaction →
require full validator J → unchanged Pause/team-move/naming order → raw digest.
Exceptions/unexpected layout remain unavailable. Other fifth-history layouts
retain their F/E/G/H/I paths; old families keep their construction and digests.
The strict fresh-J initializer still requires empty native operational storage
and valid remote markers; it correctly refuses this retained sequence row.
That fresh-creation guard remains unchanged; independent references do not
invoke retired workflow migration primitives. A2 fresh POST
`/orgs` creates J + Coding + sequential storage + ownership-2; startup
with an absent DB stays historical. Existing startup/reopen/enable only validates.
I remains usable for document work and gives
actionable offline guidance. Empty J uses the existing I draft/submission/handoff/
revision and document drain readers. Any J, even empty, blocks pre-J downgrade;
retain compatible J code or a separately approved verified pre-J backup. No
stripping, automatic migration or old-reader downgrade claim follows.

Conditional operations remain on hold: separately accepted F/E→G→H→I→J
transitions each require target inspection; submission/coding check3 differ from
exact handoff/revision migration-required1, and refused1 stops. The first three
writers remove only --check; coding requires --confirm-cooperative-offline.
Exact import absence is HTTP404 coding_release_import_not_found/CLI1, never
empty success or clearance of uncertain original file/key/body/effects/new-key
retry. Founder save remains Admission Disabled; operational acceptance stays
NOT RUN/open. See the ordered-coding-workflow spec's historical compatibility
operator guidance for the host/offline/backup/owner prerequisites.

The cooperative offline I→J workflow migration command and primitive are retired
under THR-336 cleanup B. No existing-org document/coding upgrade path remains.
Fresh org creation uses final schema2 directly. Current path/identity observations,
complete readers, generic byte/hash/FK checks, dormant builtin seed bytes and
original-owner uncertainty remain unchanged. Retiring source grants no live
operation, owner clearance, data rewrite, downgrade or schema DROP.

The finite shared discriminator inventory covers typed scalar fields and
structured metadata using the same rules. Malformed lexical member scanning
recognizes complete, escaped, duplicate and incomplete reserved envelopes
without searching quoted document prose. Authority `source_pin` and coding
setup namespaces are checked independently of canonical/hash-valid bytes,
including orphan rows and current authority pointers. Typed scalar/native
`business_purpose=coding-replacement-selection@1` participates in the same
valid/malformed/duplicate/escaped/incomplete metadata rules. Ordinary
worker_execution/session purpose and free document prose remain noncoding.
Recovery.classify_task runs the empty/reserved boundary under its existing lock/error fence before
no-workflow and no-root/draft/F5 legacy returns; any coding-family schema
object, including unknown/case-changed names or wrong types, also requires the
complete central reader. Names and owning-table names are each checked for
tables/views/indexes/triggers; no old ownership alias is needed. Missing org identity
reconciles categorically before either legacy return. Unknown/malformed coding
returns reconciliation_required, with no coding ownership, task writer or dispatch.
Ordinary noncoding legacy remains. THR-336 cleanup B retires the document
draft/F5 execution paths; persisted unsupported owners remain fenced.

K0 stays disabled; K1 current resolution still refuses before private decode or
object I/O. No capability/setup/import/mapping/adoption/start/stage/native task/
event/audit producer, new route/DTO/native permission/dependency/hook, live SQL,
rollout/deploy/restart/assignment or trial renewal is delivered. Source inspection
and lint/static receipts cannot prove migration, readers, security, behavior or
upgrade safety: all remain UNEXECUTED. Python units RETIRED; general integration
INCLUDING callback SKIPPED24342; broad/negative/mutation/repetition/protected proof
UNEXECUTED/FOUNDER-WAIVED139429/430. Full independent review, same-final-head scoped
QA and Source Boundary Lint + Web Lint(Node24)/local all remain required, followed
by manager guarded merge. Root owns K2a2–K6 and operational/real-agent acceptance.


## Saved coding grammar source — K2a2a

Sole ROOT TASK10693, manager step48 and Founder THR139seq562/559/329
bound `runtime/workflows/coding_saved_records.py` to pure, unmounted saved-record
inspection. All eight entry points check complete canonical bytes, strict types,
bounds and contained equalities. Original command bytes/IDs/CAS/selectors remain
intact; contextual coding repository roles preserve K1 identity/owner invariants
without widening document/K1 readers. Parsing creates no adoption or authority.

Accepted TASK11459 B2/D1 appendix SHA256
`5a1baa4967ffefb07967d1aa5e5771b6048801bfcd71b37d690ab74aa3722c9b`
closes ready/pointer/profiles/full mirror, exact Founder provenance and complete
five-column native admission plus capture on issue AND withdrawal. Native v1/v2
snapshots retain their complete original projection and ordering; reconstruction
includes all consumers, generations and digests. Genuine empty profiles differ
from missing evidence; other-namespace/removed/unbound/unused mirror rows remain
validated. Historical pointer/journal/fence are retained, never read from today.

Grant selection is position-specific: setup/issuance terminates in full original
issue/withdraw Q; mapping uses closed M with 1–8 ordered distinct complete U
setups; capability selects its permitted U/P parent. Complete preimages/hash,
ID/parent/time/source ownership, source versus mint admission, level/action,
queued-null versus actual bound SID and component/argv radius attenuation are
checked without format fallback or truncation. Each ancestry ends at U→issue Q,
with at most64 capability nodes/16MiB decoded ancestry and original1MiB limits.
Mapping cannot union one repository's setup onto another. U subtree digest is
not the containing native issuance-wrapper digest. Fixed repository/base/head
and provider subject are separate from navigation. Saved ready/Founder strings,
a hash or a parsed grant never prove authentic native rows or current access.

Full relational/native↔J/event/history readers remain required BEFORE every
producer: identical genuine admissions and historical cache_installed journals,
setup issuance-subtree/native-wrapper/pointer/withdrawal, source result/start
claim and native task/session/parent chronology, mapped role eligibility and
independence, mapping generation/adoption authenticity, run/context/binding/
activation/request/receipt/contributor closure, journal replay/CAS and host/
cleanup/provider/effect ownership. Current-use owners revalidate every setup/
ancestor/grant, cancellation/Pause and actual executor permissions after
waits. Valid revoked history permits no new launch/disclosure/effect. No store,
roster, object, provider, DB or network I/O, resolver or trusted flag is supplied.

K2a1 still refuses ALL populated/reserved coding data including validate_data=False;
F–I/J schema/reference/cache/recovery/migration owners, create-org I and document
history are unchanged. K0 stays disabled and K1 current resolution unavailable.
No mount, native admission insertion, producer, transport/auth/permission change,
live setup/migration/assignment/deployment/restart or retired trial follows.
Python units RETIRED; integration INCLUDING callback SKIPPED24342; behavior/
security/negative/mutation/repetition/protected/executable proof UNEXECUTED/
FOUNDER-WAIVED139429/430. AST/raw-byte inspection and lint/static checks establish
no behavioral or test-authoring PASS. Fresh FULL independent review then
same-final-head scoped SOURCE QA and manager guarded merge remain required.


## Retained native setup issuance history — K2a2b1

Sole ROOT TASK10693 step50 / Founder THR139seq562/559/329 adds unmounted
`coding_authority_history.read_setup_issuance_history`. The caller must admit
the complete native schema and own a coherent read transaction/connection/lock
with raw native storage values. Fixed-table parameterized SELECTs only; no
BEGIN, commit, writer, repair, resolver or injected truth flag is supplied.
The org-wide setup namespace inventory checks complete canonical issuance
wrappers, exact native types, source pin `coding-capability-issuer@1`, namespace,
ID/revision/time, full original command, expected-revision CAS and unique
Founder operation keys/setup subtrees. The selected native authorization ID
resolves one contiguous same-namespace prefix with a genuine prior issue for
withdrawal. Setup IDs and authorization row IDs are distinct identities.

For every issue AND withdrawal in that prefix, the complete five-column native
admission matches the saved command digest/Founder principal/org publication
namespace/generation/ID. The named complete twelve-column historical journal
must match namespace/generation/expected generation, exact full snapshot
bytes/digest/profile fence and cache_installed state, without native NULL/type
coercion. The shipped pure readers reconstruct saved v1/v2 snapshot/profile/full
mirror evidence, including genuine empty profiles. Neither today's pointer,
cache, roster nor mirror is historical proof. Exact setup_bytes are the issue's
canonical subtree; its digest differs from the native issuance-wrapper digest.
Valid old issuance remains history after withdrawal and never restores activity.

All three SELECTs gate every projected value by exact native storage class
before Python fetch: TEXT plus byte length via CAST AS BLOB (including multibyte
characters and embedded-NUL suffixes), BLOB plus byte length, INTEGER scalar
only. Invalid/oversize values return a bounded NULL refusal sentinel while
original typeof evidence stays intact. Genuine nullable file_phase_owner NULL
is preserved; accepted values retain exact historical bytes/types without
coercion or truncation. Each projected text/BLOB value is at most1MiB.
Inventory admits at most1024 org setup rows; one additional bounded row can be
fetched only to refuse overflow. After each bounded fetch, the shared budget
enforces16MiB cumulative accepted raw native text/BLOB bytes across inventory
and required admission/journal reads. This is retained-byte accounting, not a
total process-memory ceiling: SQLite engine work, rejected fetched rows and
decoded/copied structures are outside that accounting. Overflow/missing/
mismatched/ambiguous/malformed/unsupported evidence refuses categorically.
Only the selected prefix's admissions/journals are established, not unrelated/
later histories. No live human, current grant, source task/SID/result or populated-J
admission follows. Full capability/task/result/session ancestry, mapping/J/run/
event/receipt/heartbeat and current-use closure remain NEXT serial units before
any producer; K2a2 is incomplete. No mount/OrgState/DDL/reference/cache/recovery/
migration/selector or public/CLI/TS/auth/permission/dependency/hook change.
K2a1 populated/reserved refusal INCLUDING validate_data=False, create-org I,
document history, disabled K0 and unavailable K1 current resolution stay intact.
Python units RETIRED; integration INCLUDING callback SKIPPED24342; behavior/
security/migration/negative/mutation/repetition/protected proof UNEXECUTED/
FOUNDER-WAIVED139429/430. Source/static evidence is not behavioral acceptance.
Fresh FULL independent review then same-final-head scoped SOURCE QA return to
sole ROOT10693; no operational action or trial renewal is authorized.


## Retained mapping history and setup links — K2a2b2

Sole ROOT TASK10693 step53 / Founder THR139seq562/559/329 adds unmounted
`coding_mapping_history.read_mapping_history`. Caller admission of the complete
native/J structural schema and one coherent raw-value read snapshot/connection/
lock precede this SELECT-only call. It neither starts nor ends a transaction.
The selected native mapping ID resolves its complete same-org/release generation
prefix, never the current default. All ten native columns and original typeof
labels are retained, with full saved mapping bytes/digest, original complete
command/digest/key, strict INTEGER generation and expected_generation CAS,
original time and operation principal independently compared. Attribution follows
`WorkflowTemplatePrincipal.operation_principal`: agent:<issuer.principal>,
separate from raw role IDs and human:founder issuance provenance. Missing/gapped/
forked/conflicting operations refuse; no newest-row or same-digest fallback.

For each required mapping, its actual complete five-column admission matches the
original command digest/agent operation principal/capture namespace/generation/
ID. Its historical twelve-column publication journal matches full snapshot bytes/
digest/profile fence/expected generation/cache_installed and original nullable
owner. Shipped `read_saved_mapping_record` checks complete canonical mapping/
command/adoption/M grammar, setup prior-source and adoption times, repository
radius and all binding/adoption/capture pin equalities. Each M.setup resolves by
setup ID AND full canonical bytes to one genuine issuance.setup subtree, then
its complete earlier issuance/admission/publication prefix. The private native
setup composition shares the existing history owner; wrapper hash is distinct
from setup hash. Founder issue/withdraw semantics and authentic later withdrawal
remain historical facts; this read never restores a grant. No current pointer,
roster, cache, filesystem/store scan, adoption or remote-origin attestation.

Every projected value in all four fixed-table parameterized SELECTs gates exact
SQLite storage class BEFORE fetch: TEXT byte length via CAST AS BLOB, BLOB byte
length, native INTEGER scalar; genuine owner NULL remains NULL. Invalid/oversize
values become bounded NULL refusal sentinels with original typeof evidence, not
coercion/truncation. Per text/BLOB value at most1MiB; each mapping/setup inventory
at most1024 rows plus one bounded overflow fetch solely for refusal. Across the
whole composed call one shared budget limits8192 accepted native rows,32768
traversal steps and16MiB cumulative accepted raw text/BLOB bytes after bounded
fetch. Call-local indexed inventory/verified history can avoid repeated reads;
no per-root/recursion budget reset. SQL engine work, rejected-row and decoded/
copied structures are outside this accounting; no total memory ceiling claim.
Existing `read_setup_issuance_history` signature/result and retained semantics
remain unchanged; its established smaller inventories fit these added call caps.

Return values establish complete inventory grammar/attribution/operation
uniqueness and selected mapping-prefix admissions/publications plus the required
setup issuance prefixes only. They do not authenticate actual issuer task/SID/
policy/source_rule/current grant/capability/J graph or live store observations.
Full capability/native task/result/session/ancestry/J/run/event/request/receipt/
contributor/heartbeat/current-use/recovery/cutover readers still precede EVERY
producer; K2a2 remains incomplete. No mount/__init__/OrgState/schema/reference/
cache/recovery/migration/selector/producer/public/CLI/TS/native/auth/permission/
dependency/hook change. Populated/reserved coding refusal INCLUDING
validate_data=False, create-org I, document history, disabled K0 and unavailable
K1 current resolution remain intact. Root retains K2a2–K6 and genuine-agent/
two-org/override/backup-copy operational delivery. Accepted C01/C03/C09/C14/C15/
C16 and appendix variants remain source-scoped; no new case study/execution.
Python units RETIRED; integration INCLUDING callback SKIPPED24342; parser/SQL/
product/security/negative/mutation/repetition/protected proof UNEXECUTED/
FOUNDER-WAIVED139429/430. Static lint/source assessment is not behavioral proof.
Fresh FULL independent review then same-final-head scoped SOURCE QA return to
sole ROOT10693; no maker verdict/merge/operational action or trial renewal.


## Retained native capability ancestry — K2a2b3

Sole ROOT TASK10693 step56 / Founder THR139seq562/559/329 accepts capability
encoding contract SHA25638d80c7a4cc7a3283fdea37dd6f21fb366df9c2eba5fc47415ebe2061051fc7f
following independent DESIGN PASS11478.
The former standalone capability entry (retired by THR-336 cleanup B) added the retained capability
closure after the earlier K2a2b1/b2 checkpoints. Their historical descriptions
of then-missing capability readers remain history; full K2a2 is still incomplete.

A selected actual authorization ID resolves all seven native columns: ID=P.id,
namespace=org/{org}/coding-capability/{P.id}, INTEGER revision1, complete canonical
P BLOB, full-P SHA256 TEXT, literal workflow-coding-capability@1 source pin and
exact P.created_at TEXT. ID/namespace/digest aliases conflict rather than act as
fallbacks. Each P's OWN complete five-column native admission matches its capture
ID/org publication namespace/INTEGER generation, H(complete P) request_digest
and historical agent:<P.issuer.principal> operation attribution. Neither parent
capture nor original source_admission_id substitutes for a child's admission.
H(P) is finite; capture.grant_digest still hashes the complete upstream P or U.
Historical attribution does not authenticate a currently acting source/service.

The existing pure saved reader validates the selected complete canonical P/U/Q
ancestry once, including immutable source ownership/admission, level/action,
component/argv radius attenuation, refinements, queued-null versus bound SID
and effect subject equalities. Every embedded P must then resolve to its OWN
native row with byte-identical complete P, exact envelope, own admission and
historical publication capture. Terminal U resolves by setup ID AND complete
canonical subtree bytes to the actual containing issue plus complete preceding
issuance/admission/publication history. U ID is not an authorization row alias;
H(U) is not H(issuance wrapper). Terminal original ISSUE Q stays intact. Missing,
duplicate/conflicting/cyclic/cross-org/wrong-type/mismatched evidence refuses
with one category, no private bytes or SQL diagnostics and no partial history.

Caller must admit the complete native/J structural schema and own one coherent
raw-value read transaction/connection/lock. Fixed parameterized SELECTs only,
no transaction control. All new/reused projected values gate exact SQLite storage
class and byte length BEFORE fetch; TEXT uses BLOB byte length including NUL
suffixes/multibyte characters. Original typeof/refusal sentinels and genuine
nullable journal-owner NULL survive; no coercion or truncation. Each variable
value is at most1MiB. One shared whole-call budget permits8192 accepted native
rows,32768 traversal steps,16MiB accepted raw TEXT/BLOB bytes, setup inventory1024
and selected capability ancestry64. One bounded overflow fetch only refuses.
Call-local setup caching retains complete histories; no recursive budget reset.
Enclosing/decoded saved bounds remain and can refuse before64 nodes. These raw
byte limits do not bound total SQLite/process/decoded-copy memory.

`CodingCapabilityHistory` retains source-to-selected native capability facts,
all seven columns/original typeof/matched own admissions, and actual setup issue
history. Later withdrawal preserves history without restoring any grant. No
current pointer/cache/roster/store/object/network is read. Necessary timestamp
equalities/order do not prove actual mint order, source execution, native
allocation/task/SID/result/assignment/ancestry/policy, acting-service ownership
or full J graph. Complete native source/action-claim/task/session/result/policy,
run/context/binding/activation/event/replay/request/receipt/contributor/heartbeat,
current-use/recovery/cutover readers still precede EVERY producer. No source-rule
verifier, current permission, genuine launch or provider effect follows.

Existing setup/mapping APIs and source owners are unchanged; their bounded
private composition suffices without a new helper or owner edit. No mount/
__init__/OrgState/producer/schema/reference/cache/recovery/migration/public/CLI/
TS/native/auth/permission/dependency/hook change. Populated/reserved refusal
INCLUDING validate_data=False, create-org I, document history, disabled K0 and
unavailable K1 current resolution remain intact. Original contract9f0cab1c,
appendix5a1baa49/cases17d50aa2 stay byte-preserved; only the four accepted native
envelope/own-mint/full-ancestry/history-and-bounds variants are appended to task
case evidence. Python units RETIRED; integration INCLUDING callback SKIPPED24342;
all SQL/parser/product/security/negative/mutation/repetition/protected executable
proof UNEXECUTED/FOUNDER-WAIVED139429/430. Static/source assessment establishes
no behavioral or test-authoring PASS. Fresh FULL independent reviewer then
same-final-head scoped SOURCE QA return to SAME root, with actual lint/static
checks, normal publication/hooks and manager guarded merge. Root retains full
K2a2–K6 and real-agent/two-org/override/backup-copy operational acceptance; human
trial remains retired and no live operation is authorized.


### Retained native source identities — K2a2b4

ROOT10693 step60 / Founder139562/559/329 accepts TASK11484 appendix
4ee1d1819d3b58ff1350b192d6438fa8ed8bf99ba7cc06abfb0fe315fb4312e1/cases
f55f71a1db09cf708dbad083cd8c955cd5241cf5f244586eaa3b19d7909c24ae after DESIGN11485.
Unmounted `coding_source_history.read_source_native_records` composes genuine
source-level P and complete native P/U/own-admission/publication history, sharing
one call budget/setup cache with the existing unchanged public readers. It returns
exactly immutable capability_history, source_task_record, ancestor_task_records,
session_start_audit_record and same_session_result_records.

Complete27 task/18 result/6 audit columns retain native storage classes/NULLs,
empty free text, all UTF8/JSON bytes, original timestamp spelling and finite REAL
cost. Source/parent-to-NULL rows are TODAY'S coherent records; ancestry includes
source within20 and follows no revisit alias. Missing/cyclic/foreign-team ancestry
refuses. The original source task/principal/SID selects exactly one native
manager_decision session_start under its closed owner grammar and the entire
bounded same-SID result inventory. Selected allocating INTEGER/full result must
match the source tuple and full closed workflow_start command/INITIAL work radius, never
latest result/action label alone. Nonallocating NULL selection proves neither
original callback absence nor absence of a later callback. Current assignment/SID,
tracker reconstruction, source admission/claim/current policy are separate facts.

Caller independently admits complete native/J structure and holds one raw-value
connection/transaction/lock; fixed parameterized SELECTs only, no await/transaction
control/DTO/default/converter. Original typeof/native byte gates precede fetch,
including multibyte/NUL suffixes; each new native row's combined variable bytes
must fit remaining budget. Singleton keyset pages renew that gate; bounded task
uniqueness probe prevents LIMIT1 conflict masking. Every fetched/rejected/overflow
candidate shares8192 rows/32768 steps/16MiB raw bytes,1MiB per value,P64/setup1024/
source20. Nullable/empty/finite-REAL accounting does not weaken existing mandatory
setup/admission validation. This is not a total process/SQLite/copy memory bound.
Category-only coding_source_history_invalid returns no partial records/private SQL.

Fixed callback C0/source C1 captures and independent historical consumer remain
unimplemented here: independently admitted C0/C1 compare exactly25 named fields
and preserve both timestamp observations only at the first boundary; ALL27 C1=C2
must agree after preflight, so intervening heartbeat refuses with zero partial
coding allocation/debit/publication. Full27 replay and version-aware heartbeat
handoff remain mandatory after bootstrap. Complete captures/J/native/authority/
invocation/Pause/move/host/recovery/cutover consumers must precede EVERY producer.
No capture/native writer/public mount or live authority follows. F–J/refusal,
create-org I/document history, disabled K0 and unavailable K1 remain unchanged.
FIRST FULL independent reviewer, same-final-head scoped SOURCE QA, static local
all/hosted lint, normal hooks/nonforce push and manager guarded merge remain.
Python units RETIRED; integration INCLUDING callback SKIPPED24342; all SQL/parser/
product/native/security/negative/mutation/repetition/executable proof UNEXECUTED/
FOUNDER-WAIVED139429/430. Root retains K2a2–K6 and operational acceptance.

Native result `learnings` is nullable free TEXT, inserted unchanged by its owner:
NULL, empty, prose and UTF8 bytes remain exact in EVERY same-SID result. Only
owner-serialized JSON columns undergo JSON validation; all native storage/UTF8/
prefetch per-value and shared-byte gates remain. The selected allocating callback's
full original work repository/object-format/base/paths matches the INITIAL source
P exactly, taken from the first node of the already validated complete native
source-to-selected lineage. Same-issuer source refinements may narrow paths and
retain that original callback; the selected P and all parent attenuation checks
remain intact. A callback matching only a narrower child, conflicting identity,
missing native ancestor or widening refuses; no caller-picked ancestor, broad
subset substitute, extra query, historical rewrite or current grant follows.

### Original source-capture history — K2a2b5

ROOT10693 step63 / Founder139562/559/329 selects accepted TASK11484 appendix
4ee1d1819d3b58ff1350b192d6438fa8ed8bf99ba7cc06abfb0fe315fb4312e1 and cases
f55f71a1db09cf708dbad083cd8c955cd5241cf5f244586eaa3b19d7909c24ae after DESIGN11485.
Unmounted `coding_source_admission_history.read_source_admission_history` consumes
the fixed `coding_source_admission` / `workflow-coding-source-admission@1` audits.
It returns immutable original source/callback captures, explicit INITIAL native P
and native identity links, and allocating full-decision fingerprint. Selection by
authorization_id keeps the complete selected attenuation but never substitutes a
refinement's own mint admission or a mapping capture for the original source P.
The existing five-field native identity API and its free-text learnings/INITIAL
work-radius behavior remain intact through private shared-budget composition.

Closed phase/owner/claim/budget and lossless typed27-task/18-result rows retain
NULL/empty UTF8 bytes, strict signed INTEGER and finite binary64 bits, complete
ordered original parent-to-NULL ancestry, original command and raw native audit
JSON bytes (which need not be canonical). Native immutable task identity/parent,
full result/decision and genuine unique manager_decision session-start links are
checked separately from today's mutable assignment/SID/counters. Allocating C0
and C1 compare exactly25 named load-bearing fields in every source/ancestor row;
both original updated_at/last_heartbeat observations remain independently valid
and retained. Nonallocating captured NULL means absence at that admitted boundary,
never absence of later callbacks or allocating permission. Source claim/invocation
ID/frozen limits are retained facts; actual invocation/Pause and policy proof is
still separate. Zero max_revise_rounds keeps its native meaning.

One coherent caller-owned raw SQLite transaction/lock; SELECT only. Complete
bounded fixed-action audit inventory exposes duplicate/conflicting/foreign owners
without JSON-selection predicates or latest-row fallback. Native typeof and each
row's remaining row/byte ceilings gate payloads BEFORE fetch. Shared8192 fetched
candidates/32768 traversal steps/16MiB byte budget includes conservative decoded
byte copies, with1MiB per value/whole raw audit, source20/P64/setup1024. These are
not total SQLite/process/JSON-object memory limits. Missing required captures
raise coding_source_capture_unavailable; invalid evidence raises category-only
coding_source_history_invalid, without private details or partial return.

This delivers the historical capture consumer only. Callback/source capture
WRITERS, direct mapping-history capture selection, C1=C2 ALL27 writer equality,
full J run_started/source-baseline/replay/native meaningful-writer and heartbeat
bridges, actual invocation/Pause/move/host/terminal/outer cleanup, historical and
current policy/source_rule/base/permission and recovery/cutover readers remain
mandatory BEFORE EVERY producer. No J validator, complete source authorization,
valid-run Boolean, native/public/CLI/TS mount or producer permission is supplied.
F–J/populated/reserved refusal including validate_data=False, create-org I,
document histories, disabled K0/unavailable K1 and protected owners stay unchanged.
FIRST independent FULL review, then same-final-head scoped SOURCE QA, then SAME
ROOT10693; static local all/Source Boundary Lint/Web Lint(Node24), normal hooks,
nonforce push and manager guarded merge remain. Python units RETIRED; integration
INCLUDING callback SKIPPED24342; SQL/parser/product/security/protected/executable
proof UNEXECUTED/FOUNDER-WAIVED139429/430. Root retains K2a2–K6, real-agent/two-org/
override/backup-copy operational acceptance. No live action or trial renewal.


Current-main C3 composition preserves automatic job admission: omitted/false
review_required executes through native owner checks; true refuses before allocation,
legacy true pending is inert, and /run remains a tombstone. Authenticated later
prerequisite loss rechecks native causal task ownership in the Pause transaction
before its failed-before-launch CAS, audit/journal COMMIT and genuine wake. Only
that exact completed no-launch refusal may settle; partial scratch/environment,
output or process effects and earlier uncertainty remain in producer history.
Naming keeps INSTALL-only N-SAC-1 structural admission and actual install-diagnostic
provenance alongside SAME native disposition, rollback and reconciliation rules;
no removed whole-release naming fingerprint is restored.

The scheduled daemon disk worker reserves a global native writer per admitted
org before spawn, through supervision/reap/report. Held/unowned orgs defer with
bounded codes in the existing summary/audit; other admitted orgs continue. On-mode
child admission re-reads the actual parent's active global writer ID
through strict append-only history and validate the optional move layout/hold.
An installed layout with missing/unknown ownership refuses before mutation; absent
layout preserves native behavior. Missing/incomplete effect closure, interruption
and partial mutation retain unknown writer evidence; a clean later provider result
cannot erase it. The common1800-second window includes reservation admission.
THR307seq134 scheduled deletion covers every admitted org; metadata/jobs/age/
containment safeguards and explicit manual dry-run remain. This C3 source
checkpoint grants no live cleanup authority. These source changes have no
behavioral/migration/recovery proof; integration INCLUDING callback SKIPPED24342,
Python units RETIRED. Retained C3 admission/native-writer hooks grant no
live move or cleanup authority.

### Bounded ordinary native launch refusals (THR-315)

Actual non-hold refusals before durable preparation allow at most THREE consecutive
attempts for the same logical task continuation. Existing audit rows
`task_native_launch_boundary` retain the original fingerprint/owner/agent/generation
key, actual reserved SID, invocation and attempt identities, cumulative count and
first safe cause. For a pending ordinary worker or a manager returning on
a child delivery, workflow event or completed native join, the writer checks up to three
matching payloads before preparation, at debit and at conditional failure.
Each read seeks the task in `idx_audit_log_task_id` and works backwards
by audit ID. It can examine other actions on that task until it finds
three launch boundaries or reaches the end of the task range. Capacity
readback uses the same range and stops at the first match.
An original join waiting for producer close and move release spends no
attempt. For rediscovery require a successful worker join, matching
capacity debit, readback and positive retirement. Neither native failure
nor a manager or carrier outcome qualifies for that retry.
Pause fences each writer without resetting the count. A third debit that
outlives a lost failure stays spent on Resume. Only a fresh current owner
can fail the task, without new pricing, preparation, launch or debit.
A rival that already priced cannot borrow the winning receipt. Contradictory
evidence authorizes neither launch nor failure. The separate parent reader
checks the entire bounded child history, including the prefix before any
saturated counts. Reconstruction and redelivery preserve this limit. A genuine
positive-PID native launch callback records a zero-count boundary before fallible
phase persistence. A reserved SID and memory telemetry never prove launch.

Human-team failed-recovery history treats this exact launch/refusal audit action
as informational. It neither selects a result nor grants recovery authority;
selected result/session/worker/team and replay fences still apply, and unrelated
or unknown causal actions still refuse before terminal or parent effects.

An actual refusal after durable preparation fails earlier: the existing outer
settlement makes an unclosed preparation unknown, and unknown owners cannot safely
be adopted for another launch. FAILED with `launch_refused` uses normal failure,
parent enqueue and thread followup; it never clears `failed_cleanup`, unknown
journal/process evidence, retry lineage or worktree guards. Existing smaller host,
provider and recovery ceilings remain. Intentional Pause/shared-preparation deferral,
child/job/capacity/backoff waits, shutdown and stale/current-owner loss consume no
allowance. Current-owner and authentic callback fences precede evidence and are
rechecked inside failure transition; later continuations have separate keys.
Terminal deferred owners are not republished, even when unknown evidence remains.

Each new retry or recovery launch boundary resets only local launch attribution
before fallible initialization; a previous positive PID cannot mask a new refusal.
Original launch/unknown evidence remains intact. Deferred owners are authenticated
read-only before adoption writes, then revalidated under the native writer. Refusals
retain the durable original SID/agent/generation/continuation; no fallback SID counts
for that owner. An unclaimed recovery uses its exact original-SID journal proof and
existing claim exclusions, never ordinary pending/carrier eligibility. Callback,
current-owner, cancellation and intentional hold winners still exclude accounting.

The first preparation cause is kept separately from the final Pause/cleanup error:
bounded stage, exception class/stable Pause code and source locations. A
failed task refresh can additionally retain a safe repo identifier, optional
explicit operation=refresh_ff_only and closed refresh_phase=precheck|fetch|
between_stages|merge|submodule_update. Absent selector retains legacy pull_ff_only
shape/meaning; old dictionaries are unchanged. repository_pull is aggregate.
Only the actual failing child's returned exit is recorded; nonchild precheck/
between-stage failures invent no exit or successful-child diagnostic reuse.
Phase identifies operation, not root/network cause. The cause may also retain a
safe exception class and the existing optional closed advisory
`diagnostic_category`/`diagnostic_rule` with exact Boolean `capture_complete`,
`capture_truncated` and `timed_out` facts. Categories are lock/network/auth/other/
unknown; non-fast-forward remains other. Only complete, untruncated, strictly
decoded whole-stream grammar can select a specific wording label; ambiguity,
unsafe structure, timeout or unavailable/failed capture is unknown. Labels never
prove provenance or historical cause; missing/old exit128 stays unknown. Existing
first causes and historical dictionaries are reused unchanged, and no non-task
cause fields are added. Skipped unsupported/unavailable admission stays a stale-source
warning and creates no refresh-failure cause. No exception messages, output, argv, URLs,
environment or locals enter this evidence. Refresh failures latch sticky cleanup
before attribution, attempt the first cause even after an evidence-save failure,
and propagate only fixed safe errors without captured exception chains. An
audit/storage save failure remains an explicit
persistence limitation, not a durable count or terminal-success claim. No new timer,
service, automatic successor or permission follows. Source/scoped verification is
separate from deployment, running-code identity and operational acceptance.

<!-- TASK11932 current-ancestor correction and owner support boundary -->
**Historical TASK11932 checkpoint.** Seq640 removes this producer/worker path;
its unresolved finding and rejected R2 proposal stay history, not a prerequisite
or a runtime cleanup/security PASS. The active contract above controls.

Every selected source ancestor now revalidates its OWN saved operation and
original mapping against current admission before object work and again in the
writer. One bounded iterative traversal shares the native owner and mapping
selection; historical containment never substitutes for current admission.
P1 minted under M1 cannot authorize P2 under newer M2 while P1 is revoked; deeper
stale ancestors also refuse. Original GET/replay keeps original identities and
returns revoked metadata without recapture; an eligible initial source under U
is independent of that revoked lineage.
TASK11927's preflight ownership finding remains OPEN: the current request does
not durably retain worker/process/private-storage obligations through refusal,
cancellation or org close. A concrete private ownership support delta is returned
to ROOT10693 before dependent persistence/lifecycle edits. No cleanup, restart,
security or cancellation guarantee follows from this source correction or lint.
SAME PR1083 remains incomplete OPEN DRAFT and unmerged; independent FULL review
and same-final-head scoped SOURCE QA are still required. Python units RETIRED;
integration INCLUDING callback SKIPPED24342; behavioral/security/cleanup proof
UNEXECUTED/FOUNDER-WAIVED139429/430, never PASS. No live operation follows.
<!-- /TASK11932 current-ancestor correction and owner support boundary -->

<!-- K3b native development: TASK12023 / ROOT10693 step91 -->
## Disabled first-development native ownership (K3b)

Historical K3b (retired by cleanup B): the CodingDispatcher was mounted beside
the old coding start owner. The following records that retired delivery. Actual
owned routing, queue admission and TaskInvocation use the explicit `coding`
owner; source-wait and carrier remain structural. Both global start/callback
readiness and actual coding queue/dispatch admission remain unconditionally
unavailable before SID/host effects. No caller/config readiness Boolean exists.
This source slice does not enable the coding engine or allocate a next stage.

The first-development journal pairs full native rows with session_bound,
launch_reserved, actual handle/PID launch_observed/host_reconciled, own INTEGER
callback_recorded, terminal_recorded and late cleanup_settled observations.
Callback alone cannot complete or advance. Real terminal success still waits
for tracker/reconciliation/task-tail/root-worktree-batch/settle_live closure.
Original captures remain unchanged; unknown teardown retains the same owner.
The fixed native coding_task_heartbeat audit overlays exactly last_heartbeat and
updated_at under the actual queue worker lifetime. Unattributed full-row drift
and unsupported stage/control/cancel/retry/successor mutations refuse.
Complete mixed saved/native/J/schema(data=False)/cold/reopen/recovery/drain
consumers use the same closed first-development reader and full27 task equality.
New native `coding` journal values require compatible code, including on empty J.
F–J DDL/reference bytes and ordinary native owner/permission/host meanings stay.

The consumed development supplement pins original brief/repository/object format/
fixed base/paths and actual run/attempt/task/role/generation. The agent uses its
existing authorized tools; references grant no access or inspection assertion.
Head remains absent until genuine output. The final callback belongs to that
actual task/SID; no unavailable staging/advancement command is advertised.

Independent FULL code review then same-final-head scoped SOURCE QA remain
required. Local all and hosted Source Boundary Lint/Web Lint(Node24) are static
only. Python units RETIRED; integration INCLUDING callback SKIPPED24342. All
behavior/SQL/parser/security/race/rollback/negative/mutation/red-green/repetition/
native-build/E2E/protected/executable/test-authoring proof is UNEXECUTED /
FOUNDER-WAIVED139429/430. K3 control/recovery and K4–K6 plus actual agent/two-org/
override/backup-copy acceptance stay ROOT10693-owned. No live operation follows.
<!-- /K3b native development: TASK12023 / ROOT10693 step91 -->

<!-- K3b four-finding correction: TASK12029 / ROOT10693 step92 -->
The K3b correction separates fresh launch from the original admitted owner's
callback. Once enabled by the still-missing whole-engine prerequisites, a genuine
running owner may submit its first full INTEGER callback after root Pause;
cancellation, foreign identity, stale ownership or revoked current authority
still refuse. Launch hold/capacity/session-list checks are not callback admission.
Exact historical callback replay is read-only, including while readiness is false.
Fresh callbacks and all coding launch entrypoints remain unconditionally disabled.

Bootstrap run_started stays literal event@1 and retains its original authority A.
Native lifecycle event@2/internal-command@2 adds a closed native-admission@1
observation at session_bound and callback_recorded: the actual full authority B
capture/publication, original native invocation/Pause, bounded causal task/move
closure, effective bindings, original limits and launch-only capacity facts.
Independent saved/native/current/cold/schema(data=False)/recovery/drain readers
reconstruct source-time predicates; today's roster or the unchanged bootstrap
capture cannot substitute for original dispatch or callback admission. Unsupported
old native events/heartbeats lacking these proofs refuse without rewriting bytes.

Before the first coding heartbeat, the actual queue worker prepares its real
TaskInvocation. Heartbeat@2 carries that native entry's invocation/claim and native
Pause admission generation; current task SID may still be null. The same identity
survives real SID binding and worker retirement. No synthetic claim is replaced;
ordinary duplicate delivery retains native ownership and teardown semantics.

Native cleanup consumes the actual committed close disposition and final move
release observation. Every development cleanup independently joins original
invocation/claim/task/agent/SID/owner/fingerprint and sticky uncertainty. Null,
foreign, unknown, missing close, failed save/release or retained unknown journals
cannot certify safe settlement. Positive removal requires owned close evidence;
missing-owner gaps retain the original owner and uncertainty. Ordinary close,
deferred ownership and exception ordering remain native; no host protocol or
persistence mechanism is added. F–J/Pause DDL and references remain unchanged.

These are disabled source corrections. Runtime case results remain MISSING;
Python units RETIRED, integration INCLUDING callback SKIPPED24342. Behavioral,
security/race/rollback/negative/mutation/red-green/repetition/native-build/E2E/
protected/executable-QA/test-authoring proof UNEXECUTED/FOUNDER-WAIVED139429/430.
Fresh FULL independent review then same-final-head scoped SOURCE QA return to
ROOT10693; K3 controls/recovery/K4–K6 and operational acceptance remain root-owned.
<!-- /K3b four-finding correction: TASK12029 / ROOT10693 step92 -->


<!-- K3b native service attribution: TASK12034 / ROOT10693 step93 -->
Native lifecycle event@2 service attribution is independently fixed to
`service:coding-dispatcher:` plus the authenticated org. The saved reader requires
both the event column and operation principal to equal that value and derives
the deterministic event identity from it. Recomputed keys/digests/pointers cannot
admit a foreign service, agent principal or another org's dispatcher. Genuine
worker/source evidence.origin and original native claim/admission/callback/cleanup
proofs remain separate and independently checked. Valid dispatcher history keeps
its original meaning; unsupported attribution refuses without rewriting history.
The common saved/native/J/schema(data=False)/cold/reopen/recovery/drain readers
apply this same check. All coding readiness remains false before SID/host effects.
Runtime observations MISSING; Python units RETIRED; integration INCLUDING callback
SKIPPED24342. Behavioral/security/negative/mutation/red-green/repetition/native-build/
E2E/protected/executable-QA/test-authoring proof UNEXECUTED/FOUNDER-WAIVED139429/430.
Fresh FULL independent review then same-final-head scoped SOURCE QA return to
ROOT10693; K3 controls/recovery/K4–K6 and operational acceptance remain root-owned.
<!-- /K3b native service attribution: TASK12034 / ROOT10693 step93 -->


<!-- TASK12488 / ROOT12299 first ordered edge -->
## Disabled development to independent code review source

ROOT12299 step28 / Founder THR320seq4/18/27 releases only the first
revision1 development -> code_review edge and the selected reviewer's native
lifetime. The former readiness gates remained unconditionally disabled at that checkpoint. No
settings/cross-team binding@3, QA/final-manager allocation, merge effect,
activation or runtime acceptance is supplied. Earlier one-development checkpoint
statements describe their original source; this additive contract controls the
new explicitly versioned records without rewriting old records or receipts.

The closed workflow-coding-stage-output@1 has exactly format, instance_id,
attempt_id, revision, stage, subject, findings and outcome. subject is the real
workflow-code-change@1 descriptor with kind=code-change, repository:{id},
object_format, full lowercase head, comparison:{base}, navigation:{branch,pr_url}.
Repository/object format/base are fixed by admission; initial start has no head.
Findings are nonblank and at most16384 UTF8 bytes. The callback summary remains
a canonical UTF8 JSON STRING (sorted keys, compact separators, no duplicate or
unknown keys), never a new parameter/object. Development uses outcome=produced,
completed status and null verdict; code_review uses genuine APPROVE,
REQUEST_CHANGES or BLOCK with an exactly equal verdict. Failed/blocked/unusable
outputs retain original native evidence and cause, without an invented receipt.

Callback persistence does not advance. The complete reader reselects the actual
INTEGER result/task/SID/principal/attempt and positive successful real host and
tracker/task-tail/worktree/settle_live/close/move-release settlement. Unknown or
retained original owners hold. A separate current-authority/Pause/capacity
transaction accepts the exact subject, records its actual contributor and queues
one distinct pinned reviewer, using native uncommitted task insertion. The
business writer performs no await, file/remote I/O, enqueue or commit. Full target
closure precedes commit; committed notification and cold rediscovery follow.
Same original-result/CAS replay reuses the allocation. No active_chain alias or
self-committing generic delegation helper is used.

New edge event@3/edge-command@1/edge-admission@1 and review-scope@1 are explicit
same-team families, separate from reserved cross-team binding@3/native-admission@2.
Original bootstrap event@1, development native event@2/internal-command@2/
native-admission@1 and scope@2 stay literal. Selected reviewer native records use
native-review-event@1/native-review-command@1/review-admission@1. Readers derive
both complete attempts, callbacks, subject/contributor/order, all typed native
rows, heartbeats, current CAS and terminal/outer owners on the unchanged full-call
budget. Partial/foreign/orphan/mixed graphs and hidden descendants refuse.
Schema(data=False), cold/reopen, ownership/recovery and drain compose these same
readers. No DDL/reference/type change or trusted after-image/cache is introduced.

The role-selected workflow-coding-review@1 supplement pins actual reviewer
identity, release/mapping/revision, fixed repository/base/head/PR and original
developer INTEGER result. Existing repository tools supply independent inspection;
metadata grants no rights. Authentic review output is retained with native
terminal/cleanup evidence; the run remains held for the unimplemented later edge.
Historical workflow-coding-run@1 remains literal. Progressed metadata uses closed
workflow-coding-run@2 with the same field inventory, current_revision1,
code_review/held state and ordered event metadata, without private findings.

This is source implementation only. F1/F2/F3/F4/F5/F8 behavior, native settlement,
negative/red-green/mutation/restoration/repetition/executable QA are UNEXECUTED;
no test/native experiment/lane was allocated and no old-root waiver applies.
Python units RETIRED; general integration INCLUDING callback/lifespan/SessionTracker
SKIPPED24342. Required exact-head all/hooks/hosted checks are lint/static only.
ROOT12299 retains genuine disposable OrgState/native/start/readiness/proof and
same-final-head independent execution before merge. FAILED12298 uncertainty,
separate runtimeROOT12293, adverse receipts and draftPR1134 remain unchanged.
<!-- /TASK12488 / ROOT12299 first ordered edge -->


<!-- TASK12502 / ROOT12299 approved review to QA -->
## Disabled approved review to independent QA source

ROOT12299 step29 / Founder THR320seq4/18/27 extends the disabled revision1
engine through ONE independent qa attempt. This section extends the preceding
first-edge checkpoint. The former readiness gates remained unconditionally disabled;
final-manager allocation, finalization, settings/cross-team binding@3 and all
merge/enablement effects remain unimplemented.

workflow-coding-stage-output@1 additionally admits stage=qa with exactly
PASS|REVISE|BLOCK and verdict equal to outcome. The existing exact key inventory,
canonical duplicate-free JSON STRING summary, strict native types/revision1,
nonblank findings<=16384 UTF8 bytes, real own task/SID/INTEGER result and exact
repository/object-format/B/H/branch/PR remain required. Development and reviewer
syntax retain their literal meanings. Findings are independently authored.

Only the authentic completed reviewer APPROVE plus successful/quiescent real
host and positive original tracker/task-tail/worktree/settle_live/native close/
move-release settlement can advance. Callback persistence alone, unusable or
nonapproval output, unknown/failed/blocked ownership and historical held reviews
cannot allocate QA. A separate current-authority transaction reselects the whole
graph, original developer contribution and independent reviewer result, mapping/
release/effective four distinct roles, qa_engineer principal/team and existing
repository scopes, Pause/capacity and pinned attempt/revision/event limits.

New workflow-coding-event@4 / edge-command@2 / edge@2 / edge-admission@2 encode
review_staged (code_review+APPROVE), stage_queued and advance in order, with ONE
native uncommitted QA task/attempt/scope in the same business transaction. These
use the existing exact DDL/event kinds. Full independent target validation
precedes caller COMMIT; notification follows it. Exact original-result/CAS replay
returns the original allocation. No generic self-committing delegate, I/O, await
or notification occurs in the synchronous business writer.

workflow-coding-qa-scope@1 pins actual QA task/principal/team/revision/work and
both original developer and reviewer attempt/task/SID/INTEGER result/outcome/
exact subject, release and mapping. The role-selected workflow-coding-qa@1
supplement carries that scope and explicit PASS|REVISE|BLOCK instruction, never
a development/reviewer instruction or legacy task alias. Native QA uses separate
native-qa-event@1/native-qa-command@1/qa-admission@1 families, retaining actual
claim/host/heartbeat/callback/terminal/outer proof and honest causes. A usable
settled QA assessment emits event@4 review_staged for stage=qa and unconditionally
holds, including PASS, pending the separate final-manager increment.

Literal bootstrap/development/reviewer/event@3 and historical review_staged-held
families stay unchanged. New readers independently derive all THREE attempts,
scopes, callbacks/subject/contributor/order/CAS and complete typed native rows.
Only a provisionally discovered event@4 QA child is excluded from earlier
admission snapshots; full ordered reconstruction must prove that exact allocation
and refuse partial prefixes, extra/foreign/orphan/dual owners and mixed formats.
All traversal uses the enclosing cumulative inventory allowance; no trusted DTO,
global cache or pre-write after-image replaces fresh post-write validation.
Current/cold/schema(data=False)/ownership/recovery/drain compose these readers.
Closed workflow-coding-run@3 projects qa/held, revision1 and the existing public
field inventory/event metadata; run@1 and run@2 stay literal, with no findings
exposure. Recovery may notify committed queued QA or reconcile a settled eligible
reviewer; it never relaunches a settled SID or repairs uncertain ownership.

This is SOURCE only. F1/F2/F3/F4/F5/F8 behavior/native/SQL/negative/red-green/
mutation/restoration/repetition/executable-QA remain UNEXECUTED; no tests,
assertions, fixture/support or runtime experiment were allocated. Python units
RETIRED; integration INCLUDING callback/lifespan/SessionTracker SKIPPED24342.
No old-root waiver applies. Lint/static/hooks and the existing OpenAPI summary
generator are the only automated verification here; summary parity does not
prove full response components or native behavior. ROOT12299 retains genuine
native constructor/readiness/remaining-engine/operator/isolation/proof inputs and
failed-child-linked independent same-final-head execution before any merge.
No descriptor grants access/permission. Unknown12298/runtime12293/draft1134 and
all adverse lineage remain preserved.
<!-- /TASK12502 / ROOT12299 approved review to QA -->


<!-- TASK12509 / ROOT12299 live final-manager source -->
## Disabled live final-manager source

ROOT12299 step32 F03/F04/F05 correction / Founder THR320seq4/18/27 extends the same-PR disabled
engine through a fourth actual coding-owned attempt. The former readiness gates
remained unconditionally disabled. This source adds no execution, repository
access, credential, settings/@3, control/reassignment, merge or activation grant.
The preceding first-edge/QA sections describe their source checkpoints; literal
historical event@3 held reviews and event@4 held QA (including PASS) remain held.
The repaired event@6/edge-command@4 family with unchanged edge-admission@3 accepts an original
successful/quiescent/positively outer-settled QA PASS while the run is still qa.
It reselects all THREE original INTEGER callbacks, exact task/SID/principal/
attempt/outcome/subject and genuine host/claim/positive tracker/task-tail/worktree/
close/final move-release closure. Current mapping/release/four distinct executable
principals, repository scopes, Pause/capacity and original budgets precede
ONE uncommitted manager leaf, ordered review_staged -> stage_queued -> advance,
run CAS and independent complete target validation; notification follows COMMIT.
Original-result replay returns that leaf. The SQL stage remains manager_closeout;
its explicit role/supplement/output/public translation is agent_manager.

workflow-coding-final-scope@2 additionally pins the ONE selected authenticated
repository_reference (repo_key, raw configured-origin SHA256, opaque repository_id,
object_format), selected from the command's pinned mapping/work. Native-manager-event@2/
native-manager-command@2 and unchanged manager-admission@1 bind its real
coding queue/claim/launch/heartbeat/callback/host/terminal/outer lifetime, ordinary
worker_execution purpose and consumed workflow-coding-final-manager@2 supplement.
At session_bound, coding-domain metadata captures workflow-coding-final-workspace@1:
org_slug, literal absolute org_root and workspace_root, principal, task_id,
attempt_id, original invocation_id and session_id. workspace_root is exactly the
actual native OrgPaths.workspaces_dir / assigned principal; cwd/environment and
caller paths supply no root. Every later native observation retains that SAME
original capture. Selected live reads compare it with the actual current owner
and OrgPaths again; independent historical readers reconstruct the full path
and original native task/SID/claim/invocation relationship.
The closed native-manager-command/event@3 family records only held uncertainty
for repaired scope@2. coding_native_preparation_unsettled retains the original
prepared queue identity, producer/task/SID/fingerprint/root and any actual native
observation while workspace/committed claim/host remain absent. The coding queue
capture survives removal of its live slot on the SAME invocation; missing capture
cannot manufacture provenance. coding_native_close_unavailable after binding
retains the SAME original workspace/claim/invocation and explicitly absent current
native close. Independent complete readers join those original identities and
preserve the held cause; neither absence supplies session_bound, launch, cleanup,
selected output or successful settlement. Source-tail observations retain their
separate original identity. Native-manager@1/@2 keep their literal readers and
successful @2 still requires complete original capture and all positive gates.
The source wait/carrier never impersonates this task or reuses an upstream SID.
The narrowly selected GET the retired legacy Coding HTTP transport
requires exactly session_id=CURRENT, the current original nonrecovery manager's
OWN running leaf/run/attempt/principal/native owner, current Pause/authority/
roles/scopes before private decoding and again on return. It returns workflow-coding-final-selection@2 with the selected repository reference,
original workspace capture, pins and three original selected summaries/verdicts.
The opaque repository ID is independently reconstructed by the EXISTING canonical
org/key/origin-digest rule. Current mapping scopes remain a separate gate.
It accepts no bearer; browser/remote access receives no new grant.
The route is exactly excluded from the browser classification. SurfaceAllowList's
default metadata and exact raw/normalized stageDenialCandidate GET matcher deny
its nonempty instance segment and literal final-manager suffix before the
unchanged HomeConnector credential gate. Existing run-metadata GET, adjacent
routes, other methods and custom-policy semantics remain unchanged. This is the
existing decoder's finite semantics, not a broader normalization guarantee.
Source-manager run-show and role publication predicates, SessionTracker and retained jobs document/legacy
predicates remain unchanged. All file/network work is outside ownership locks.

The LOCAL the retired legacy Coding command consumes closed canonical workflow-coding-finalize-command@1:
format, operation_key, repository_path (an existing absolute authorized worktree),
instance_id, attempt_id, task_id, session_id, principal, revision=1, subject and
upstream_results. Replace the supplement's repository_path instruction with that
actual path; it grants no access. The command checks literal no-follow workspace/
checkout parents, the selected repo_key checkout and its authorized task worktrees,
Git top-level/common-dir, SHA1 and fixed B/H/branch. It requires exactly ONE raw
configured origin with its exact UTF8 digest matching the selected reference;
missing/multiple/mismatched or rewritten effective origins refuse. No new origin
normalization/adoption policy exists. The actionable GitHub target comes from
that bound origin; descriptor navigation must agree and conveys no entitlement.
It
selects original INTEGER results through the own-manager read, reparses them on
the identical subject and uses no task-prose/legacy recall or caller CI verdict.
The shared waiter is observed ONCE with settle_seconds=0 and timeout_seconds=0;
there is no polling/sleep/job wait. Local stricter selection requires one unique
actual completed SUCCESS for each literal Source Boundary Lint and Web Lint
(Node 24) at H, with actual check/run IDs, run identity and aware observation
and completion times. Missing, stale, ambiguous, pending, inaccessible, failed,
skipped or neutral data holds. Shared waiter/guard/extractor/adapter bytes stay.

Before checks/action, ONE exclusive reservation is made at the original captured
workspace_root/output/<task_id>/coding-finalize-<attempt-digest>/. Workspace,
repository and task-worktree cwd, different keys and authorized repository_path
variants all converge on this SAME directory. Cwd/key/path never selects a root.
Literal parent/alias/containment checks refuse alternate paths. Existing/partial
reservation, including failed recording or a concurrent second entrant, refuses
without another action; preserve first evidence for owner inspection.
intent.json binds the full workspace capture, selected reference, exact raw origin,
command/subject/upstream/selection/check evidence and digests. Full output-path
validation is required; a matching suffix is insufficient. These observations
are not a racing-rename fence, OS security or remote exactly-once guarantee.
The selected live identity/root boundary, local origin/checkout and reservation
inode are revalidated immediately before the action, after guard PR/mergeability
reads. Changed authority, root or reference refuses; current reads are not leases. The reviewed guard calls _gh_perform_merge exactly
once with expected_head_sha=H, ordinary --merge and no admin fallback. Its actual
return/failure diagnostic, native exit where exposed, command argv, timing and
uncertainty are retained. The read-only adapter exposes successful exit0 through
its checked return and original failure diagnostic, not raw successful stdout/
stderr. No stronger transport or exactly-once proof is claimed. Same-session
adapter confirmation requires exact repo/PR/H/MERGED/full lowercase SHA1 commit
and actual aware mergedAt; no local synthetic merge time or empty success.
A failed/lost action remains uncertain even if a separate later read confirms
possible effect; both receipts survive and no second merge occurs. Recording
failure refuses success. No daemon/run-settlement/recovery GitHub I/O exists.

The final callback summary is canonical workflow-coding-final-output@2 JSON
STRING with exactly format, instance_id, attempt_id, revision, stage=agent_manager,
subject, upstream_results, outcome=merged|held|uncertain, findings and evidence.
Its closed bounded evidence binds intent command/digests/path, exact check/run
records and original check/status/run snapshot paths/digests (including holds),
immediate revalidation time, guard verdict, command argv/times/exit/
success/original diagnostic and separate remote observation attribution.
Findings are own/nonblank/at most16384UTF8 bytes. Verdict is null; decisions/job
waits remain forbidden. Merged requires successful command, both exact successful
checks and same-session valid remote confirmation before that own actual callback.
Evidence is an attributable agent receipt, not proof of independent inspection or
an atomic remote authority lease. Missing/malformed/foreign/copied evidence holds.
Only successful host terminal/quiescence and positive native outer closure AFTER
callback permit manager_completed/event@6 to record performed work and run.complete.
Held/uncertain cannot complete. Callback alone, remote effect alone, old ready or
failed/unknown cleanup never completes or triggers a remote action/retry.

Independent readers derive all FOUR original attempts/scopes/callbacks/claims/
hosts/heartbeats/ordered events/CAS/contributions/upstream/final pins and rows.
Provisional later QA/manager discovery is charged to the enclosing cumulative
budget and must close through complete replay; partial/foreign/orphan/dual/mixed/
unknown graphs refuse. New scope@2, selected@2, supplement@2, native-manager
command/event@2, uncertainty-only native-manager command/event@3, edge@4/event@6
and final-output@2 carry the repaired meanings.
Literal old scope/selected/supplement/native-manager/final-output@1 and edge@3/
event@5 preserve original readers/bytes. An old output cannot be promoted into
repaired identity proof; copied foreign reference/root receipts and mixed
families refuse. No backfill or compatibility promise follows. Current/cold/reopen/
schema(data=False)/ownership/recovery/drain compose the same closed reader;
recovery only rediscovers/records owned work or notifies committed queues.
workflow-coding-run@4 projects agent_manager/held/complete and a bounded final
result/task/subject/outcome closeout without findings. Old run@1/@2/@3 stay literal.

SOURCE/STATIC ONLY: F1/F2/F3/F4/F5/F7/F8 native/behavior/SQL/negative/red-green/
mutation/restoration/repetition/executable QA and actual command/native/remote
acceptance remain UNEXECUTED. The one route-classification fixture has four-answer
case evidence; attributable RED/GREEN and native gate proof remain missing.
No new assertion implementation/support/experiment/lane is allocated. Python
units RETIRED, integration INCLUDING callback/lifespan/
SessionTracker SKIPPED24342, no old-root waiver. Normal hooks/nonforce same-PR
publication, clean exact-head lint/static all and full independent review remain.
ROOT12299 owns genuine executable same-final-head QA before merge, actual tool
entitlement and native constructor/isolation/scopes/scratch/installed-serving/
operator/rollback acceptance. No automatic held-manager reallocation exists.
<!-- /TASK12509 / ROOT12299 live final-manager source -->

### Coding settings publication ownership

Historical library context only: cleanup B retires its HTTP transport.

R2's human settings owner establishes the existing native org_settings reservation
outside authority→teams→DB async locks, recaptures after awaits, then uses the sole
authority admission transaction. Independent complete old/new closure and final
authority rechecks surround its append; no await or external I/O occurs in the
business writer. COMMIT and reservation/lease settlement are separate facts.
After response/settlement uncertainty, original-key readback authenticates
publication without clearing native ownership. Historical native families and
current execution denials stay intact. See the
[complete R2 contract](../specs/2026-10-14-ordered-coding-workflow.md#canonical-founder-settings-backend-r2-source).

The same-Founder-auth options GET composes the existing settings locks and
CodingImportSupport's SELECT-only interval. It uses the actual yielded capture,
complete central inventory and ONE cumulative budget; references/file/profile
discovery precedes DB ownership, current admission/principal/org are revalidated.
Only imported release/current pin/configured repository identities are projected.
Unavailable current authority returns null pin/empty choices; malformed history,
budget or uncertain reads refuse categorically. No lease, reservation, audit,
write, Git probe or schema recursion is added. Metadata is a point-in-time
observation; unchanged publication rechecks remain authoritative.


## Historical disabled settings-pinned coding start and native attribution

This old-family checkpoint is retained for admitted-run replay only. U9
supersedes fresh-start composition: old @1/@2 refuse with coding_fresh_start_retired;
fresh Coding uses reviewed v2/latest Allowed NEW settings. Original native
attribution and history contracts below remain intact.

The historical K3a start@1 contract above remains readable. Start@2 adds exactly
settings:{generation,snapshot_digest}; callback models and run-start parsing
select these two closed literals. Authorization/binding/context@3, development
scope@3 and native-admission@2 carry corresponding settings/mapping pins. Mixed
families refuse. Later stage scopes/admissions join the original command and
context; each leaf uses its selected principal's actual team, while source/carrier
remain in the initiating final manager's team. Current-use checks of new runs
select the original effective roles, excluding unused replacements.

Queued/current/native/progression/cold/recovery/drain readers share complete
settings-history reconstruction. One cumulative allowance covers each local
validation boundary and independently reconstructed post-write state. PR-3b
removes the unused team-move task/workflow closure projection; strict coding
relations and stored-history validation remain unchanged.
Fresh callback/result/queue/TaskInvocation/dispatch admission stays unconditionally
disabled. Neither a settings pin nor source inspection grants an effect.


## Disabled coding rejection and fresh revision gates — ROOT12568 C05/C07/C08

Founder320seq4/18/27 and ROOT12568 step23 extend the earlier r1 checkpoints:
authentic positively settled REQUEST_CHANGES/REVISE returns to ONE fresh r2/r3
developer on the SAME admitted work/base. New head requires fresh independent
review and only its APPROVE starts fresh QA. All original findings/contributors,
result-absent authors, overrides/across-team bindings and lower limits remain;
BLOCK/failed/unusable/unknown holds. No allocation beyond original revision3 cap.
current_revision tracks fulfilled content; target_revision selects actual new work.
Sequence/generation/CAS/host retry remain separate. Callback alone never advances.

Explicit new event@7/edge@5/edge-command@5/admission@4, revision-scope@1,
revision-native event/command@1 (uncertainty-only@2) and admission@1,
stage-output@2/development-review-QA supplements@2, final-scope/selection/manager/
output@3, LOCAL finalize-command@2 and public run@5 preserve literal old families
and held history. Whole saved/native/current/cold/schema(data=False)/recovery/
drain closure independently derives original callbacks/scopes/tasks/contributors/
current exact subject on ONE aggregate budget, with no trusted after-image or
per-revision reset. Complete validation precedes caller COMMIT, notification after.
Final manager still performs only its own authorized LOCAL expected-head/non-admin
action and independent remote observation before its genuine FINAL callback;
no daemon-owned effect/recovery is added. CLI/served unions carry the new closed
families; browser/native exclusions and document H/I remain unchanged.

Readiness stays false. Source is distinct from installed/loaded/enabled acceptance.
No DDL/auth/permission/grant/live operation/cleanup. Behavioral/SQL/native/proof
NOT RUN; units RETIRED; integration INCLUDING callback/lifespan/SessionTracker
SKIPPED24342; Swift missing proof UNEXECUTED/FOUNDER-EXEMPTED/NONBLOCKING320seq93.
Fresh FULL independent review and separately root-routed scoped QA remain.
Control/reassignment/operational and real scratch/Founder/across-team/override/
two-org/backup/rollback/live-manager acceptance stay root-owned. Exact encodings
and active/historical boundaries: ordered-coding-workflow spec, same section.


## Disabled settled no-action manager successor — ROOT12568

A NEW genuine manager attempt may follow only a newly recorded complete bound
held callback whose validated effect evidence affirmatively records a pre-action
guard refusal, no command/remote effect and no action revalidation, AND original
successful host, positive source/outer settlement and no unknown native owner.
Partial intent, callback-only, unknown/preparation/close/no-handle evidence,
uncertain action, merged/complete/cancelled work and literal historical held
families cannot enter. Unsupported held subtypes retain their original owner.

The same bound currently eligible manager receives one new task/queued attempt,
same content revision/subject/reference/three original current upstream results,
predecessor identity and all retained contributors. Stage sequence becomes2;
role generation/CAS/events increase independently. Same-principal retry remains1
and original lower cumulative limits remain; no principal reselection, revision,
host retry, source revival, settings remap or budget reset occurs. Current
settings/authority/ancestry/Pause/independence/capacity are revalidated in
one caller-owned writer. Exact accepted original-result replay returns the SAME
successor before fresh capacity checks. Full independent target reconstruction
precedes COMMIT; notification follows, and cold recovery rediscovers that queue.
Superseded callbacks cannot settle the current attempt.

Additive event@8/edge@6/edge-command@6/admission@5 and final-scope@4 encode the
new hold/transition and predecessor. Successor-native event/command@1,
uncertainty-only@2 and admission@1 preserve native ownership; final-manager@4
is the actual consumed supplement. Public run@6 retains field inventory and
allows content revision1..3 for a successor; CLI/served schema share its reader.
Selection/output remain literal @2/r1 and @3/r2..3; LOCAL finalize-command
remains @1/r1 and @2/r2..3.
Complete saved/native/current/schema(data=False)/cold/reopen/recovery/drain
readers reject mixed/orphan/fork/incomplete history on ONE cumulative allowance,
including target rereads. Old held/native/r1..r3 bytes and meanings remain.

The new actor independently rechecks its repository/base/head/results/checks and
current entitlements in its OWN live SID. Only that actor may perform its fresh
expected-head non-admin action and independently observe remote MERGED/full
actual commit/aware time BEFORE its own callback. Never reuse a predecessor
intent, reservation, action or receipt. The daemon performs no PR I/O or effect
recovery. The former readiness gates stayed false; no allocation is executed here.
Source/static delivery is separate from installed/loaded/enabled acceptance.
Native/SQL/workflow/CAS/replay/rollback proof is NOT RUN / PROOF NOT RUN without
an entitled genuine venue. Python units RETIRED; integration INCLUDING callback/
lifespan/SessionTracker SKIPPED24342; missing Swift proof UNEXECUTED /
FOUNDER-EXEMPTED / NONBLOCKING320seq93. Fresh FULL independent reviewer is next;
root separately routes QA. Deferred-native reconciliation,
reassignment and operational/scratch/Founder/two-org/rollback/live acceptance
remain separately bounded root work. No DDL/release/auth/permission/live effect.


## Coding-owned cancellation — ROOT12568 C11/F5/F8

The existing authorized task-cancel route now composes a coding cancellation
writer even while coding admission is disabled. Under the real DB lock it
rediscovers the target/cascade and complete affected coding graphs, retains
terminal tasks, and atomically writes native cancellation rows, original
`task_cancelled` audits, run/attempt fences and closed cancellation events.
A direct coding leaf stops its complete graph; an ordinary ancestor may stop
multiple graphs. A later ordinary ancestor stop also commits when every coding
graph was already cancelled, with or without ordinary siblings. Previously
cancelled graphs stay in the complete closure: their terminal tasks, results,
events, causes and native owners remain intact, with no second fence or control.
For G1 cancelled, then ordinary P cancelled, then higher live Q, retained
coding discovery crosses terminal ordinary dependency intermediates independently
of the live mutation walk. Only authenticated coding dependency paths are
followed below a terminal ordinary row; newly captured rows there must be
terminal and newly discovered graphs must have an earlier genuine cancellation.
Hidden live work refuses rather than expanding legacy mutation semantics;
unrelated ordinary subtrees remain untouched. P and G1 retain their exact rows,
while Q and its normally reachable live ordinary siblings receive their sole
overlay. Multiple retained graphs and a normally reachable fresh G2 compose in
the same operation; only G2 receives a fresh fence.
When no fresh coding graph exists, the distinct task-scoped audit action
`coding_ordinary_cancellation` carries `workflow-coding-ordinary-cancellation@1`:
the original command, exact ordinary task audits, operation digest and earlier
genuine cancellation-event anchors. It changes no existing event family or
`task_cancelled` audit shape/scope. Independent readers close original rows,
causal membership, retained graphs and strict audit ordering, then derive only
the ordinary-row overlay and freshly compare every target before COMMIT.
Retained coding task originals compare at that later operation's independently
reconstructed boundary, including admissible native observations already present
there. The authenticated event chain and heartbeat audit ordering must agree
with the cancellation capture interval; ambiguous or inconsistent order refuses.
Every later native suffix still replays in full to exact current task/SQL equality,
including executor_pid. Reader-derived boundary copies and traversal consume the
same original allowance; no captured-row trust, field exemption, duplicate stop,
native/effect clearance or history rewrite follows.
Reverse coding/causal dependencies are discovered separately from requested
mutation cascade through the complete authenticated start and edge captures.
A point stop of a coding-dependent ordinary ancestor refuses before any task,
audit, ownership, control or tail mutation, including cancelled graphs and deep
ancestry. Ordinary-only point cancellation retains its existing behavior.
Partial/foreign/orphan/mixed or oversized closure refuses;
complete independent target validation shares the original cumulative allowance
and precedes COMMIT. Existing opaque native/prepared controls and worktree/tail
ordering follow outside the writer. Coding controls never fall back to a PID.
Duplicate cancellation allocates no result, task or new control invocation.

`workflow-coding-cancellation-command@1` records the original target/cascade,
actor/rationale/time, complete affected task originals, coding owner IDs and
actual native owner snapshots. `workflow-coding-cancellation-event@1` stores
that closure once with the original audits and previous-event/CAS anchor;
readers derive every resulting task/run/attempt row independently. Closed
`workflow-coding-cancelled-native-event@1` / command@1 admit only original
handle/PID/terminal/outer observations. A cancellation is a business stop,
never native quiescence, remote-effect absence, preparation cleanup or success.
Affirmative owned queued prelaunch history is distinct from an absent handle.
Missing/failed controls, unclosed preparation, reserved-no-handle, stale journals,
unknown effect or missing terminal/outer proof retain the original owner.
They also set the existing conservative root-tail teardown-incomplete disposition,
including genuine prepared/unknown entries with no control/PID. Successful
control return or absent PID is not settlement; coding batches retain ordinary
outer tracker ownership too. Positively settled original owners keep their
existing disposition. Ordinary-only cancellation retains its behavior; the old
document draft/F5 cancellation owner is retired by THR-336 cleanup B.
Fresh callback/launch/stage/successor/merge admission is fenced. A precommitted
original INTEGER/task/SID callback may drain or replay exactly, read-only,
without advancing. Tasks/runs remain cancelled when later native facts settle;
no finalizer reservation, historical result/subject/contributor/effect evidence,
generation, lower limit, age or uncertainty is reset. No daemon PR I/O occurs.

Saved/current/native/schema(data=False)/cold/reopen/recovery/drain consumers
share the independent closed reader, including complete cross-graph audit/task
closure. Start ancestry and every development/review/QA/final/revision/successor
edge retain original admission predicates and captured bytes. A changed external
row creates an unresolved equality obligation, resolved only after ALL independent
batches close: freshly read current SQL must equal the sole authenticated
cancellation overlay of that exact original row. No partial census, trusted
after-image, mutable-field exemption or reusable validation cache is accepted;
all copying/traversal/reads and post-write reconstruction share the ONE original
aggregate allowance before COMMIT. Public `workflow-coding-run@7` keeps the existing field inventory,
explicit cancelled state and cancelled-or-uncertain current attempt; the CLI
and served route consume the same union. Literal old held/r1-r3/native/document/
then histories retain their own meanings. Deferred native recovery still refuses
`coding_native_recovery_unavailable`; reassignment remains separately bounded.
The current supplements require stopping fresh work on cancellation and retaining
the original callback/effect/native owner, without granting a new control tool.

SOURCE delivery only: readiness remains false, installed source is untouched,
loaded identity UNVERIFIED and enabled acceptance absent. Native/SQL/workflow/
race/causal proof NOT RUN / PROOF NOT RUN without a genuine authorized venue
(THR320seq99). Python units RETIRED; general integration INCLUDING callback/
lifespan/SessionTracker SKIPPED24342; all missing Swift proof UNEXECUTED /
FOUNDER-EXEMPTED / NONBLOCKING320seq93. Static checks prove no workflow behavior.
Founder THR320seq136 authorizes source recovery under sole ROOT12727 without
reviving failed ROOT12568 or predecessors. Genuine four-stage execution,
schema-import/operator/scratch availability are no longer source-merge
prerequisites. Real workflow/Founder persistence/across-team/two-org/backup/
reopen/rollback acceptance remains NOT RUN/open and required before ordinary
work or activation. Historical checkpoint evidence and failures stay attributed
to their original owners/heads. Fresh FULL independent final-head review and
separately root-routed scoped QA remain required; the actual entitled final
manager alone owns expected-head/non-admin guarded merge and independent remote
confirmation in its own live session before callback. No schema/auth/permission/
grant/restart/deploy/live experiment, self-merge or cleanup is authorized here.


Founder thread abort (THR329 seq3/16) has two ordering points: successful atomic
abort COMMIT fixes the exact pending transition/count/discard set; signal-only
handoff fences its captured native generations before the same DB RLock releases.
No route acquires move gate beneath DB; lock order stays move gate → DB RLock →
host terminal leaf, after repository custody. Opaque callbacks/actual joins run
off-loop outside those locks, with independent stop capacity. All started workers
retain original lifetime ownership through repeated wrapper cancellation. Host
first-wins reason remains separate from durable founder_aborted. Compare-removal
requires matching genuinely settled controls; native uncertainty keeps a successor
veto. Confirmed pre-COMMIT rollback and uncertain COMMIT are distinct; post-COMMIT
signal/dispatch/audit failure preserves committed identities/count/discard and
original plus secondary errors, never clean/rollback/replay. Unsupported direct/
passthrough stop records its actual limitation and waits for original exit/timeout.
Preparation, all three provider awaits and final owner.finish establish original
callable custody before submission. Only the original call acknowledges its entry,
result/error and return independently of the async Future. Queue-before-throw or
bridge cancellation keeps the original runner/native pin and pair guard; no
ordinary finally may certify finish/pop or launch a successor ahead of actual
return and native/backend settlement. The first observed cause and original
traceback survive later cancellation/dispatch/worker/settlement errors, bound to
the same INTEGER/permanent agent/thread/native SID/preparation generation. No
missing Future authorizes a duplicate call or an uncertainty-clearing retry.
Thread repository refresh submits the existing synchronous refresh function as
one such original callable: materialization retention, batch and the entire
original finally/completion tail precede its return acknowledgement. The original
30-second deadline starts before submission and the same preparation-stop event
crosses that boundary. A completion error cannot replace the first batch error
or traceback; its actual secondary exception is retained with the primary.
C1–C10 behavior/proof NOT RUN; integration INCLUDING callback SKIPPED24342.

Unsupported-stop audit failure is retained without interrupting the original
executor wait; the once-only dispatch and final native settlement report it.
The stop limitation is captured for the original running generation before
dispatch, and an ended attempt is not relabeled running during retry backoff.

## Internal workflow initiator continuation (S6a)

The ordinary manager owner may receive a bounded stored event page while its
workflow runs and ordinary work continue. Event readiness is separate from
ordinary join readiness and from dispatch terminality to its own parent.
Unfinished chains/fanouts are retained at entry. The shared terminal reader
excludes workflow start/control/wait callbacks, including after their last run
returns; a later genuine ordinary done closes the task after an admission-fence
dependency recheck. Internal control effects and inbox consumption bind the
genuine INTEGER callback result and share its native transaction. Public @2
start/control/wait capabilities remain unadvertised. See
[reusable workflows](contracts/reusable-workflows.md#s6a-internal-decision-continuations).

## Manual task discussion signals (THR-441)

After the owner, stored terminal and structural root checks,
`_maybe_post_thread_followup` signals the org loop independently of native
dispatch handling. The original thread of a root retry retains precedence.
The existing thread breaker tick also scans 16 pending links per org in
root-ID order, wrapping to recover missed tails and crashes. Both paths run
[delivery](contracts/task-orchestration.md#manual-discussion-resolution-and-delivery-thr-441)
off the event loop. Neither path starts work or changes task state.

## Thread spawn failure before launch (THR-407 seq88)

A consumed failed spawn with only `launch_uncertain` can retire its unbound
host record after exact inactive owner and lifecycle checks, three consecutive
fresh absence checks at least one second apart in this boot, and durable
`thread_spawn_failure_quiescent` readback. Prior owners also require proven
daemon exclusion and the pre-admission audit cutoff. This rule cannot settle
a Founder-abort veto.

## Automatic exact-unit recovery after Founder abort

The daemon automatically retries an INCOMPLETE teardown with zero survivors.
Fresh exact-unit/cgroup terminal-empty or positive-absence proof and the original
callable/finalizer, dispatch and preparation closure are required. Genuine
survivors, unreadable/replacement state and unproved legacy ownership keep the
daemon-wide block. A prior-daemon lock alone never supplies native proof.

`thread_original_producer_closed` binds the exact final lifecycle row and original
worker/effect/attempt/record inventory. One append-only
`thread_abort_predecessor_quiescent` companion per uncertain settled attempt then
settles the aborted-predecessor veto at that exact row. Lifecycle-v1/settled bytes,
sticky failures, tokens/ranges/retry budgets and delivery permission remain intact.
After durable readback, exact control/record retirement and scoped cause re-probe,
the existing 5s publisher can republish the successor without user action or a
restart. Later lifecycle rows invalidate prior clearance. Manual Founder
attestation keeps its already-quiescent fallback predicate. See the
[host recovery protocol](../specs/2026-08-24-host-resource-concurrency.md) for bounds and crash semantics.

### Queued thread drain (#1944 slice 4)

Original no-launch drain now preserves the same pending TASK_FOLLOWUP as a real
deferral, including through shutdown's closed native admission. The original
owner joins submitted workers/dispatch, writes a bounded exact-row
`thread_no_launch_closed` companion, then settles its lifecycle using the retained
runner's DB-only finish. Startup captures before recovery, requires proven prior
daemon exclusion and revalidates positive closure, permission and holds before
one deferral append. Open repository preparations, failed prepare/abandon,
missing/stale certificates, current owners and terminal followups retain their
blocks. No token/range/source/retry or founder-aborted terminality is reset.
See the [host closure contract](../specs/2026-08-24-host-resource-concurrency.md) for the complete ordering and limits.

### Current engine-2 visit jobs

Eligible live engine-2/@2 visits, including admitted historical runs, support authorized jobs
and a separate native blocked wait. Final node results still omit job waits,
decisions and manager assessment. The native continuation preserves the same
task/visit/run/principal and frozen inputs while rotating its SID; no business
allowance is reset. See [current visit job ownership](contracts/reusable-workflows.md#current-engine-2-visit-job-ownership)
for admission, proof, queue, cancellation and restart rules. Retained @1 visits
remain refused. A wait grants no ordinary decision or Final merge authority.
