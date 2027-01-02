# Identity names v1 — current core, API, routing, CLI, prompt and UI contract

Status: published naming candidate in open PR1021 for TASK-10343 / THR-293;
independent review/behavioral QA and guarded merge remain pending.
Core/API/routing, CLI/prompt and provider-aware UI/type source are present.
The maker handoff owns actual frontend command/runtime/source/exit evidence;
source integration alone establishes no daemon/DB/browser acceptance.
Founder seq14 accepts additive naming/schema/lifecycle; seq22 fixes one daemon
per organization. Accepted corrected design TASK10352 SHA256
4ec3585a806e250a73e41f1a6255c213a1991ae161f032730b1b7cdf16d100e1;
independent TASK10357 PASS DESIGN ONLY; EM step5 accepts exact A radius.
This document describes source behavior only. EM step6 authorizes the bounded
API/A11 continuation; EM step7 accepts B1–B6 and authorizes routing. EM step8
covers CLI/prompt, step9 covers UI/types and step10 covers current-main integration
and supported frontend corrections/checks. No whole-feature acceptance follows.

## Org ownership and admission

Only OrgState, after existing generic migrations, complete owned workflow
validation, teams/settings and original attachment validation, installs names.
Naming-only preflight is read-only and never substitutes for baseline admission.
The exact identity_name_schema/owners/claims v1 DDL has no explicit indexes.
All-absent naming is the sole installable input. DDL, canonical defaults, founder
and singleton marker commit atomically with BEGIN IMMEDIATE and individual
statement execution. Complete reopen compares SQL, table_xinfo, FK and complete
index metadata to independently pinned literal references and validates bounded
rows and their cross-row ownership. Partial/newer/foreign/extra/corrupt naming
refuses without repair. Generic Database/runtime-audit never acquire names.

Naming installation uses N-SAC-1 structural admission (Founder THR293seq220/217).
Before locking, the selected OrgPaths DB and Database path must agree. Inside
the caller-owned BEGIN IMMEDIATE, the DB-only admission helper checks actual
main/expected absolute path, foreign_keys=1, no attached schema, bounded main/temp
inventory, required task identity/parent lookup shape and exactly six audit columns.
The audit grammar admits shipping declarations in any order with ordinary quoting;
it requires INTEGER PRIMARY KEY AUTOINCREMENT id, TEXT NOT NULL task_id/agent/
action/timestamp and nullable TEXT payload. Extra constraints/columns,
unique/expression indexes and unknown partial predicates refuse. Audit
triggers are forbidden except as members of the exact complete org
result-stage lookup. The installer validates all of its declarations,
indexes, trigger bodies, targets and version together. Extra triggers,
dependencies, missing guards and temp shadows refuse on both the source
and target checks, including the compare-only source read. Plain
BINARY column indexes and the shipping cleanup action predicate remain allowed.
Complete unchanged workflow/Pause/move/naming validators run in that transaction;
Pause/move absence is compatible. Naming objects remain closed to their pinned
v1 literal. External naming references (including literal mentions in SQL),
incoming foreign keys, reserved-prefix objects and temp dependency shadows refuse.
A bounded unrelated table/index/trigger/view or historical generic formatting/order
variation is preserved; naming does not certify its global compatibility.
Canonical capture stays outside connection locks. Admission repeats after naming
effects; final naming/namespace validation and existing BaseException rollback
remain. An absent install commits only literal naming schema, selected-org marker
and actual canonical/Founder defaults; complete reopen retains rowids, claims and
revisions, with only existing lifecycle reconciliation allowed. Installer structural
refusals use existing sanitized naming_database_unavailable; retained historical
diagnostic categories and PR1092 failure provenance remain unchanged. Non-install
refreshes and all readers never invoke this installer admission or install names.

Workflow release references support F–J × naming absent/v1 × Pause/team-move,
including the current generic cleanup indexes. THR320seq150/ROOT12848 adds only
workflow history `v2-chronological-20260530`: the independently source-constructed
195-object whole seed (56585 UTF8 bytes/SHA256
`9ac9a2034d63ecc502d4038b6d50f811692b8062c921c3d04115567f61ecaad7`,
TASK12862 complete constructors bda5d062→1be72fe7 plus authentic thread sweep).
Original S2 marker/sequence remain; live observations never feed construction.
Only this history's J uses complete I plus canonical coding DDL and requires
full J validation before unchanged Pause/team-move/naming construction. The
strict fresh-J guard and actual offline migration stay unchanged. Legacy
reference admission remains exactly fresh/v0/v2/v2-organic, with both preimages
literal and fifth-name rejection before the shared five-part cache lookup.
ANY unavailable reference refuses even alongside a match. Every non-null raw SQL
object ordered by name participates; no normalization, object filter or
candidate-derived baseline. Source delivery does not authorize operator writes;
conditional transitions and original-key custody are in the coding spec's
historical compatibility operator guidance.
Unknown whole-database objects keep the existing strict reference refusal in
workflow release validation and legacy authority evidence. Naming readiness is
separate and never grants workflow/coding/legacy authority.
Explicit workflow readiness and migration validation binds the naming singleton
to the same expected org as the workflow marker, including source/target checks
under the migration reservation. A valid SQL layout with a foreign naming marker
refuses; absent naming remains supported without installation.
Authority-v2 remains observed-only. Explicit workflow scripts preserve naming
rows, row identities, spelling and revisions; ready replays are read-only and
absent naming is never installed by migration. Logical preservation is separate
from SQLite physical page equality. Every naming-installed database requires a
compatible naming reader, even on F; flat runtime schema1 still refuses.

## Identity, editable names and transactions

Identity is (org,kind,canonical ID). Present active/pending/terminated IDs and
founder reserve the shared case-insensitive ASCII namespace. Workspaces/history
cannot create identities. In v1, editable names match
`[A-Za-z0-9][A-Za-z0-9_-]{0,63}` in full, without trimming, and preserve spelling.
In v2, existing agents use the [Unicode spelling rules](#naming-v2-and-existing-agent-rename).
Founder edits and agent creation retain the ASCII grammar. Existing canonical parser admission
remains unchanged. Owner-bound `_worker` defaults/claims/ID addresses are valid;
editable `_worker`, arbitrary underscore claims and foreign-owner exceptions
refuse. No longer-ID cold admission is inferred from a route regex.

Typed internal classification separates permanent ID, current name and former
ownership; former names do not forward. Pending/terminated names do not confer
eligibility. Absent permanent claims remain reserved, without a current recipient.
Internal rename uses the existing coroutine writer gate, team ownership, db_lock
and synchronized SQLite transaction. Positive exact revision CAS, collision
check, old/new permanent claims, label/revision and one identity_name_changed
founder-scope audit share the transaction. Identical spelling is a no-op; case-only
and own-former reclaim advance once; lost response requires readback and stale
retry refusal. Pure rename neither canonical-publishes nor rebinds sessions,
workspaces, authority, roles, permissions, queues or configuration.

## Lifecycle and readiness

Capture scans literal canonical directories twice without following links,
brackets byte/inode identity and deadline, parses shipping AgentDef, and requires
saved/in-memory teams and full naming closure to agree. Limits:4096 definitions,
1MiB each,32MiB file total,65536 owners and claims,32MiB projected data,2-second
scan deadline. Limits/incoherence yield naming-unavailable; no truncation/repair.

Existing async_writer_interval and consumer_writer use the same outer coroutine
gate. Naming does not acquire it twice or substitute an RLock. Profile-before-
publication and callback db_lock→binding_lease→synchronized DB order are retained.
Capture/scans/awaits stay outside short leases; pure rename takes no canonical
change. Cancellation drains the physical consumer write and original terminal
compensation before projection. Cold/dynamic load and startup compatibility
batch integrate through their existing callers and retain original attach guards.

THR-308 seq426 Decision 4 changes only cold `identity_names_load`: a successful
read/compare inside the normal `BEGIN IMMEDIATE` isolation, including complete
admission and COMMIT, may prove no writes are needed and omit native reservation
and active/settled audits. Would-write loads use the original reserved refresh.
Failed/unreadable/interrupted/uncertain proofs reserve and retain UNKNOWN and
next-boot refusal. Residual transactions after failed proof cleanup are closed by
the native writer owner; a short-lived writer-only connection commits the original
active reservation before the unpublished load aborts. No terminal settlement is
inferred, and the next boot holds that active history exactly as before.
Compatibility, selector and all other writer intervals remain.

New ID creation and rename require fresh available naming. Existing same-ID
reads/callbacks and lifecycle writes preserve original baseline guards, responses,
eligibility, selector/bootstrap and byte-owned compensation. After actual terminal
file/team outcome, projection advances lifecycle exactly once without resetting
chosen names. Default-only rejection releases the provisional claim but retains
revision metadata; chosen/former ownership survives absence and exact-ID reuse
restores spelling. Naming never runs operational cleanup or proves its success.
C17c versus C18a differ in actual cleanup rows/audit despite the same terminated
projection; C19e may be active/coherent while workspace rollback remains archived.

## Current-message routing and verification

Routing source now classifies current names and permanent IDs case-insensitively
to canonical agent IDs using explicit prose @tokens. ASCII quotes remain prose; explicit blockquote lines are literal; email/word interiors, escaped tokens and supported code are literal. Any
recognized former token rejects the entire current
message/recipient input with409 former_name and current_name, before thread-ID
allocation, exchange closure, callback settlement/consumption, message/audit/queue
mutation or application attachment finalization. Composer, speaker, task/session
and invocation fields remain ID-only; labels confer no authority. Current names
of pending/terminated owners do not designate wake targets. Agent unknown/self/nonparticipant-only intentions retain conditional fallback;
Founder unknown/nonparticipant intentions refuse422.
Unavailable naming preserves actual ID behavior; non-ID addresses refuse503
naming_unavailable. No read adapter reconciles or writes names.

### NEW-message lexical boundary (THR293 seq174)

Ordinary-text naming delivery uses the same literal regions and opening
boundaries, with complete bracket occurrences and bounded longer-name
comparisons. Classification retains raw spelling and order before canonical
deduplication. The ordinary-text writer uses that decision for its transaction;
it checks naming rows and live eligibility before publication. Receiver
generation comparison protects dispatch separately from actor and permission
checks. Stored history still uses the historical interpretation.

For compatible New thread text and shared files, settlement belongs to the
submitting org, dialog opening and draft revision. Record uncertainty before
unlocking. Unchanged subject, recipients and body in that org still block
another submission after an edit and reversal. A departed result cannot
change the replacement draft or its protection.

For compatible CLI Ready submissions, direct or committed success requires
the original send ID, a positive safe integer message sequence and the exact
reply thread or a native positive creation ID padded to at least three digits.
Loss or invalid success leads to original operation and send status checks.
Only a matching failed status with explicit null thread and sequence confirms
failure. Unresolved evidence retains the original recovery identifiers without
replay or release. See [FinalDelivery](formal/identity-naming/README.md).

Backend parse_mentions, CLI body preflight, Web bodyAddresses and complete-body
caret detection share a small offset scanner; raw body bytes are never rewritten.
Historical persisted messages/delivery and release-measurement regex interpretation
are frozen; this changes only new message input. Token charset remains
`[A-Za-z0-9][A-Za-z0-9_-]*(?:\.[A-Za-z0-9_-]+)*`, with exact-spelling first-occurrence
dedup and downstream case-insensitive classification; explicit `_worker` ID lookup
retains its separate exception. Unescaped @ requires start, shared whitespace or
one of `(` `[` `{` ASCII single/double quote. Odd backslash runs escape @/opening ticks;
even runs evaluate the boundary before the run. Shared whitespace is precisely
U+0009–000D,0020,0085,00A0,1680,2000–200A,2028,2029,202F,205F,3000;
FEFF and001C–001F are excluded. Physical lines use LF/CRLF/CR only.

Inline code pairs maximal equal-length backtick runs within an ordinary nonblank
region. SP/HT-only blank physical lines, quotes and fences end that region;
unmatched runs stay prose without becoming allowed start delimiters. Established
code closers are not escaped. An explicit0–3-space `>` physical line is entirely
literal, including nested/no-space prefixes, and cannot open/close outside code.
Top-level fences start with0–3 spaces then3+ ticks/tildes (tick info excludes ticks),
close with same character/at least same length/SP-HT suffix, and mask to EOF if
unclosed. An already-open top-level fence owns quote-prefixed lines. Unprefixed
lazy quote continuation is ordinary admission prose; four-space indented `>` is
outside explicit quote syntax, even when Markdown renders it as code. Plain pasted
prose has no provenance exemption. No general CommonMark interpretation is claimed.
Caret scans use complete raw bodies and every occurrence, with empty `@` hints only
when no immediately following non-ASCII character makes it literal. Repeated-token
insertion replaces the prefix through caret, retaining suffix and existing spaces.

Literal-only bodies cause no body naming lookup. Body aliases fail closed on
503 or per-token200 naming_unavailable independently of explicit recipients,
including empty lists. Actual canonical roster/identity owners retain known-ID
access; ID-shaped unknown text supplies no fallback evidence. Former observed
in any earlier chunk retains precedence. Generic server/network errors remain
infrastructure errors; en/zh-CN service errors describe unavailable name checking,
with retry/known-ID guidance. Drafts, attachments, focus and selection survive;
locale changes emit no send/retry. Preflight remains a read, final server admission
is authoritative, and independent uploaded objects are not rolled back.

Current-founder-only MESSAGE classification is ephemeral and separate from
empty agent mentions. It suppresses broadcast and frozen-cohort fallback for
that message, while full-recipient required watermarks still advance. Mixed
founder/eligible-agent mentions route the agents. Founder stays human inbox only,
never participant/executor. BOOTSTRAP/TASK_FOLLOWUP keep their isolated broadcast.
Already-due stale-exchange catch-up tokens remain returned and enqueued after
commit; they are not attributed to the new founder-only message. Restart reads
existing canonical mentions_json/ranges/tokens/exchange/deferral rows, without
reparsing historical names or discarding pending work. Frozen priority membership
comes from the opening message's persisted mentions; no member/receipt column
or table is added.

Filesystem namespace capture precedes the connection RLock; DB-only snapshot
revalidation precedes the transaction's first effect. Compose/send/reply and the
shared non-HTTP dream compose boundary revalidate actions. Multipart reads finish
before final admission and application allocation/store/write has no intervening
await. Framework-owned request parsing/spooling is not published attachment
storage. The existing one-daemon ordering applies; no nested coroutine gate,
extra namespace lock or filesystem-under-DB lookup is introduced.

THR293seq34/35 requires twelve readable E2E scenarios, not the historical233/297
case matrix. The finite naming selection includes routing bodies for5/6/7/9/12;
original manifests remain historical proposed work. Python units and their collection are
RETIRED under THR-291 seq40, never PASS and never a gate. General broken integration is
SKIPPED THR243seq42. Naming E2E uses a supported disposable GitHub runner or Mac
Linux guest with finite commands/resources and actual cleanup. Source-specific
maker receipts and remaining independent gates are recorded in the current spec
and maker handoff; source publication does not grant feature acceptance. This
combined candidate supplies CLI/prompt and UI/types, editors, labels, pickers and
locale parity. Supported frontend checks and any concrete corrections are
recorded in the maker handoff; mock-backed results cannot establish daemon/DB
E2E or browser screenshots. Final whole-candidate independent reviewer APPROVE,
focused behavioral QA PASS, applicable checks/hooks, normal publication and
guarded manager merge remain required.

## Bounded naming API contract

All four endpoints are under `/api/v1/orgs/{slug}`:

| Endpoint | Auth/action | Contract |
| --- | --- | --- |
| GET /identities | Existing bearer, read-only | Founder plus current active/pending/terminated canonical definitions; no absent/history-only enumeration. |
| POST /identities/resolve | Existing bearer, read-only | Strict closed body: addresses (1–128 raw names/IDs), context thread_recipient/task_owner/lookup, optional thread_id only for thread context. Ordered typed results, no reservation/authorization. |
| PUT /agents/{agent_id}/addressable-name | Existing operator/human bearer dependency | Canonical path agent ID only, pending/active/terminated real owners allowed; absent refuses. |
| PUT /founder/addressable-name | Same operator trust | Typed human owner founder, never task agent/team participant/executor. |

Rename body is exactly strict addressable_name and positive strict integer
expected_name_revision. Missing/null/malformed/coerced/extra values refuse422;
raw body/query task/session/agent/composer/speaker/thread/invocation or actor/
principal/org identity-key presence refuses403 BEFORE model decoding, even
null/partial/malformed. Descriptive headers are ignored for authority and cannot
override bound denial. No auth/helper/permission change; shared bearer possession
cannot cryptographically prove an unbound caller is human.

`GET /api/v1/orgs/{slug}/identities` and `happyranch identities list --json`
expose additive `naming_diagnostic`: null for ready rows, otherwise a finite
captured naming category. Unknown, malformed or missing captured codes fall back
to `naming_database_unavailable` when any row is unavailable, including a fresh
metadata-read failure with a stale null diagnostic. The response never exposes
raw exception text, paths or SQL. Older servers may omit the field: absence is
UNKNOWN, never readiness. Canonical roster, definition revisions and existing
read/auth errors retain their behavior; GET never reconciles or installs names.
This category is an observation, not proof of a serving source SHA or root cause.
Source publication does not establish restored naming or authorize live recovery.

If an actual install attempt fails, a later non-install refresh that only finds
absent naming retains that attempt's bounded category in memory. It describes
the last failed attempt, not a new installation. Without such provenance,
absence remains `naming_not_installed`; a stale diagnostic cannot supply it.
A new install attempt supersedes the retained cause, a successful refresh clears
it, and a different current failure takes precedence while it is observed.
Readiness, admission, installation decisions and the finite response vocabulary
are unchanged; no retry, durable diagnostic history or read-time writer is added.

IdentityView separates canonical_id, kind, lifecycle, addressable_name,
name_revision, canonical_definition_revision and naming_status. Agent list and
enrollment summaries add addressable_name/name_revision/naming_status; existing
name/ID/keys/revision stay canonical. Naming-only metadata failure yields nulls
and explicit unavailable without hiding baseline IDs. Read adapters validate a
fresh bounded snapshot, never reconcile/install/write. Agent canonical-definition
revision is the exact-content SHA256; founder has null definition revision.

Diagnostic lookup and task-owner lookup accept raw Unicode 15.0 names as well
as owner-bound ASCII IDs. Actual raw ASCII IDs take precedence before label
folding. An equivalent non-ASCII spelling can match a current label or permanent
claim. The legacy thread-recipient resolver keeps its ASCII syntax. The
generation-addressed receiver accepts valid Unicode names in that context.
CLI compose selects this receiver for a non-ASCII To token even when its
lowercase spelling is ASCII. Only the optional leading `@` is stripped for
lookup. The final request keeps the original To spelling.
Names are used as submitted, including internal U+0020 spaces. Resolved and ineligible
results retain kind/lifecycle; former_name returns current name as diagnostic with eligible=false,
never forwarding. Unknown lookup is explicit unknown_identity, independently of
ordinary unknown explicit-prose @text handling, which retains its fallback. Invalid syntax
has invalid_identity_address; unavailable naming has naming_unavailable. Task
owners require active actual team-roster agent definitions. Thread recipients
require active definitions/workspace and optional open existing thread membership;
founder is only a human inbox recipient. Pending/terminated remain lookup-only
agent subjects. Later action boundaries revalidate current eligibility/authority.

Delivery discovery advertises affirmative operation support on the captured
generation. Compatible file paths retain the preflight comparison of authored
inputs, current and former claim evidence, eligibility and destination through
native preparation and publication. Active task/session proof stays on the
local task operation. Status uses the original generation and native owner;
comparison expiry cannot authorize new work or erase original custody.

Rename reuses the A transaction/gate, exact CAS/no-op/case-only/former reclaim and
atomic existing-shaped audit. Name conflict/stale revision is409, absent owner404,
naming/storage refusal503 with category-only diagnostics. Lost/ambiguous response
requires readback through GET /identities before another CAS. No canonical change,
namespace generation, request receipt, initial enrollment label or lifecycle
prohibition is introduced.
THR-368 later adds an optional initial name on the founder create route only (`display_name`; server-generated ID, chosen name and permanent claim inserted with the initial owner in the same naming transaction); see `docs/agent-guides/contracts/threads-and-naming.md`. Manager `/agents/manage` enrollment is unchanged.
CLI/prompt and functional UI/TS source are described below; routing source is above.

A11 retains its twelve historical manifest-domain assertion bodies. Four readable
routing scenario bodies in the same integrated source contribute to current
scenarios5/6/7/9/12 via shipping routes and real DB boundaries. The full A11 domain set is
not a mandatory complete-domain execution selection. Original core14/233 and
integrated24/297 manifests remain historical proposed work, not collection
receipts or mandatory missing selectors. CLI/prompt assertions are inside5/8/9;
finite UI/E2E maker results have source-pinned receipts below. Detailed unselected
permutations remain unverified. Static AST/hash/diff evidence proves syntax only;
independent full review/QA and applicable checks/hooks/guarded merge remain required. No feature completion is claimed.


## Naming v2 and existing-agent rename

THR-404 seq144–146 authorizes existing-agent rename and the naming-only upgrade.
The agent PUT accepts 1–64 Unicode 15.0 scalars and stores the exact spelling.
The first scalar is a letter or number. Later scalars can also include attached
marks, ASCII hyphens, underscores and internal U+0020 spaces. Exclude default
ignorables. Fold with NFD, full default case folding and NFD again. Keep the
complete key within 256 scalars and 576 UTF-8 bytes. Canonical-equivalent
spellings share a claim. Ownership, revision, former-name and single-audit
rules apply. Founder PUT and ASCII creation remain on their original grammar.

Use the existing eligible cold installer and reserved transaction to rebuild
only the three naming tables with the approved TASK-23820 layout. Validate exact
v1 source and exact v2 target. Copy rowids, lifecycle, revision and claims.
Deferred v1 permits legacy reads and ASCII writes. Enhanced rename is unavailable
until an eligible cold load actually upgrades. Deferred v2 keeps validated
reads within the existing fences and allows edits when ordinary authority
returns. No-op v2 reopen reserves no writer and changes no epoch. Old
diagnostic readers refuse v2, even when its names fit ASCII.


## CLI human names and fresh prompt context

TASK10385 continues preserved TASK10379 under EM TASK10343 step8 and Founder
THR293seq14/22. The combined CLI/prompt implementation is published in PR1021.
`happyranch identities list [--json]` shows current Name · ID, lifecycle and
name_revision. `identities resolve <addresses...> [--context lookup|task_owner|thread_recipient]
[--thread-id <id>] [--json]` uses the actual read-only API. `identities rename <current-name-or-id>
--name <name> --expected-name-revision <positive-int> [--json]` renames an
agent or founder. Quote a name with spaces as one argument. Founder remains ASCII.
Alternatively `--from-file <JSON>` supplies exactly
addressable_name/expected_name_revision. Local syntax/payload checks precede
HTTP; extra binding keys are rejected, never stripped. Names are not human
credentials: operator rename retains the existing shared-bearer limitation.
Name revision differs from canonical definition revision. Ambiguous failures
cause one current-ID readback with an uncertain outcome and nonzero exit,
never a blind retry or inferred success. Another attempt needs reviewed state
and a fresh deliberate CAS.

Root `run --owner`, operator init/approve/reject/set-model/set-executor targets,
forward recipients and human task/audit/token/Todo/dream/work-hours filters
accept current ASCII names or permanent IDs, then send IDs. Thread compose,
invite and remove-participant accept current Unicode agent names as well.
Compose preserves the original To list for compatible delivery. Invite and
remove-participant send the resolved permanent agent ID.
Action owners retain eligibility/authorization. Former explicit targets report
the current name without forwarding; unknown/ineligible destinations refuse.
Founder recipients retain literal `@founder` on transport and are never agent
participants/owners. Existing historical canonical-ID queries and naming-
unavailable ID actions stay available under their original owner checks.
Human-readable task/thread/enrollment/Todo/dream/wake output uses current
Name · ID where metadata exists; JSON keys and IDs and historical body/audit
payload bytes remain unchanged. Current label enrichment is not a historical
name snapshot.

CLI-managed send/reply, multipart and shared compose paths check recognized
former body tokens before their associated upload requests; recipient resolution
also precedes compose uploads. Forward checks the final quoted+note body. The
server and client scanners admit explicit prose tokens and exclude email/word
interiors, escaped tokens and supported code; ordinary unknown @text stays intact
and bodies are never rewritten. A preflight is a read, not a
reservation across independent HTTP requests: a rename between preflight and
upload/send can still cause the authoritative action to refuse after a separate
upload exists. No rollback, atomic-upload protocol or lifecycle journal is added.
Independent artifact/attach-upload objects remain independent and ID-attributed.

Current task wrappers (including leaves/self-only), ID-selected manager rosters,
full and resumed thread prompts, full eviction/non-resumable retry fallback,
resumed no-callback nudge, and dream/wake/schedule production prompt callers
receive fresh org metadata. A resumed turn refreshes names even when no old
roster/history is resent. Each builder captures a bounded validated read for
all its labels; task role and outer wrapper are separate constructions. Founder
is separate human context. Metadata failure renders honest ID-only context,
without reconciliation, writes, cached snapshots or an added launch gate.
Callback actors/composer/speaker, task/session/invocation/provider-resume IDs,
delegate/then/fanout targets, role checks and config/frontmatter remain ID-bound.

Scenario8 now authors real CLI-entrypoint → loopback HTTP → stored-ID assertions
and actual shipping prompt builders after rename. Former-with-attachment checks
are inside5; prompt/session/file/queued-ID continuity is inside9. These are
within the existing twelve scenarios, with source-pinned maker results below;
there is no expansion of the historical233/297 inventory. Unit execution/collection remains RETIRED under THR-291 seq40;
broken general integration remains SKIPPED THR243seq42. The combined candidate
includes frontend editors/pickers/locales and TypeScript adapters; exact
source-specific supported frontend checks are recorded in the maker handoff.
Genuine OpenAPI schema comparisons, browser proof and finite disposable E2E
are attributed below; each corrected source renews required verification,
followed by final whole-diff independent review/QA and guarded merge. Frontend mocks and static syntax
do not establish daemon/DB acceptance; no deployment or whole-feature completion.

## Functional naming UI and API contract

The existing org surface has an independent human-founder name editor. Active
agent detail, pending enrollment and terminated identity surfaces expose agent
name editors, keeping immutable ID and definition settings separate. Editable
agent names use the Unicode naming grammar. Founder names use the original ASCII
grammar. The editor submits the exact spelling. PUT sends only `addressable_name` and positive
`expected_name_revision`. A stale conflict performs authoritative GET, retains
the draft and requires explicit resubmission. An ambiguous response reads back
and reports the observed name/revision or uncertainty, with no blind retry or
claim that failed transport rolled back a commit. Absent/unavailable metadata
cannot rename. A displayed human label provides no authentication proof.

Provider-aware naming hooks share one org-scoped identity list/query. Successful
rename/readback refreshes identity metadata, preserving canonical IDs, settings
and unrelated drafts. Current labels display Name · ID (ID alone when equal or
unavailable). Bounded Founder exception (THR293seq236): the Sidebar account row
and thread list/detail/message-author/participant-rail sites show the Founder's
ready current name alone with matching avatar initials, else the canonical
`founder` ID (unnamed, loading, unavailable, error or another org still loading);
agents and every other label keep Name · ID. Historical IDs, links, keys,
owner/filter/recipient values and
stored message text remain canonical/literal. Metadata follows existing focus/
reconnect behavior and bounded 30-second polling; availability is never a global
gate for established ID operations. Editor drafts are scoped by org/kind/ID and
survive locale changes and identity refetches.

Real thread compose/follow-up/invite and task read-filter pickers search
current names and permanent IDs. Selected values stay IDs across renames. Thread-detail
composer @mention hints offer only eligible participant agents, including their
current Name · ID labels and permanent-ID matching; human Founder is never
suggested, even after renaming. Manually typed current Founder names and
`@founder` remain literal and retain existing preflight/send behavior. Human
recipient controls elsewhere still offer the separate Founder option. Founder
is a separate human option routed as established `@founder`, never an agent
participant or task owner. There is no task-create owner GUI in the present web
source; the existing task agent filter is the relevant selector. Prospective
invite resolve omits `thread_id` because that optional scope means existing
participants; the actual invite endpoint retains final action eligibility.
Recognized former body/recipient tokens stop UI-managed associated attachment
uploads when caught by separate preflight. Body intentions follow the THR310 caller policy below,
with ASCII quotes eligible, explicit blockquote lines literal and email/code/escaped tokens excluded. This read
is not a
reservation: final server admission may reject after an intervening rename, and
already-completed uploads are not claimed rolled back. New en/zh-CN text uses
existing controls/tokens. The naming browser adapter captures 390×844/1440×900
light/dark states in en/zh-CN. Source-pinned captures and interaction receipts are
maker evidence; they do not establish pixel fidelity or independent acceptance.

The four existing naming adapters mirror IdentityView/ResolveResponse/RenameBody.
The repository contract snapshot is a summarized route/parameter/status artifact,
not full JSON Schema. Its four entries were originally authored from source;
the supported standalone generator and genuine served-schema comparison verify
that summary independently. Source-pinned schema/frontend/browser receipts live
in the maker handoff; final-candidate independent review and behavioral QA remain
separate requirements. The shipping-page MSW assertions in
`web/src/test/identity-names.test.tsx` add UI portions of scenarios2/3/4/5/8/10;
API assertions are `web/src/lib/api/identities.test.ts`; scenario9 also exercises
canonical skill-row attributes and stable row identity during label refresh.
These provider/component tests use frontend mocks. Source-specific commands,
red/keeper results and actual execution status belong in the maker handoff;
frontend results do not establish daemon/DB end-to-end behavior. Existing
twelve-scenario integration bodies/fixtures are preserved. Python units remain RETIRED under THR-291 seq40;
general integration remains SKIPPED THR243seq42. Published source and maker verification do not establish independent acceptance,
merge, deployment or whole-feature completion.

## Current finite naming verification source (TASK10429, THR293seq34)

`tests/helpers/identity_names/run.sh` is the literal sequential selection for
these same twelve business scenarios, including necessary supplements at different
shipping seams. It adds no node-count acceptance rule. Core OrgState/SQL and
mounted ASGI/CLI assertions remain lower-layer evidence; only `test_identity_names_e2e.py`
starts a real disposable daemon. The ordinary selection now retains the original
17 function selectors and adds the adopted fresh-human C1, four-parameter C2
(`effort-high`, `clear-effort`, `no-options`, `model-and-effort`) and isolated F1
owner-validation regression: 20 function selectors / 23 parameterized cases.
`tests/helpers/identity_names/ordinary-selection.json` names that exact composition;
these totals describe source selection, not acceptance. A10's naming-local fixture
uses numeric `TASK-10010` and hexadecimal runtime sessions `sess-a10c`, `sess-a10d`,
`sess-a10e` (Claude, Codex, OpenCode respectively), consistently bound through
the real task row, executor, held HTTP route, tracker and result assertions.
The registered provider parsers and actual source completion CLI remain unchanged.
The naming-only artifact upload includes required hidden files within its existing
bounded evidence directory; synthetic browser `.playwright/cli.config.json` files
remain part of the authenticated manifest. Original run38341006191/attempt1 and
artifact11786734062 retain their two failures and three missing files. These
fixture/export source corrections have no observed behavioral or complete delivered
archive result at the corrected head. Eleven exact daemon case
IDs must match fixture receipts. Every selected JUnit outcome, including F1, is
required; failed, skipped, missing, capped or duplicate evidence is incomplete.
C1 retains fresh public/persisted/canonical/schema observations. C2 retains seeded
and post-change full definition bytes including Markdown body, public readbacks,
other files/beta/name revision, actual CLI output and child receipts. Outgoing
omission/null transport remains UNOBSERVED unless actual evidence establishes it.
F1 proves only isolated negative owner validation, not complete H/I transactions.

Founder THR293seq143 accepts managerseq141's naming-only evidence exception.
All 17 additional deliberate-defect/restoration/applicable repetition proofs,
including O6, remain UNPROVEN and outside naming merge conditions. Four-answer
records and historical failures/receipts/budgets remain preserved; no test-authoring
PASS is inferred. The twelve current-candidate scenarios, ownership/changed-main
verification, independent whole-candidate APPROVE, separate behavioral QA PASS,
exact lint/static, normal hooks, guarded merge and post-main evidence remain.
The launcher/export source preparation itself has not executed this composition.

Its naming-only fixture uses unchanged
`scripts/daemon.sh`, private registration/home and ephemeral loopback ports,
independent release SQL and explicit source-bound native stub plans. Native
Claude thread replies and the genuine Codex completion callback use the
unchanged integration-parent CLI binding; no model or provider credential is used.
Naming-owned passive Node spawn observation records actual CLI/browser native
children and checks closure; literal native plans record their own/stub PID birth
identities. These observations change no spawn argument/result or product outcome.
The finite entry calls unchanged `integration_parent.py` only with clean committed
source and explicit nodes, retaining its actual nested Python/uv verification.

| Scenario | Selected source and observable outcome | Meaningful intended regression / keeper mutation |
| --- | --- | --- |
| 1 | core `test_scenario1_existing_org_upgrade_and_underscore`: one v0/F org with active `_worker`, pending `waiting`, terminated `retired`, retained task; whole reference validation, all retained rows/files unchanged, defaults/revisions stable after two reopens. | Omit pending/terminated scanning, reject owner-bound underscore default, or rewrite assigned_agent on upgrade; lifecycle/default/full-row assertions must fail. |
| 2 | e2e `test_scenario2_browser_agent_rename_and_stale_readback`: actual Agent route PUT200 and persisted name/revision/audit; concurrent real rename causes409, GET readback preserves draft and does not report success or retry; real second-tab locale event preserves node/focus/selection. | Turn stale409 into saved state, reset draft on readback/locale, or omit CAS; browser response/draft/PUT-count and SQL audit assertions must fail. |
| 3 | e2e `test_scenario3_browser_founder_name_and_durable_human_inbox`: actual Organization settings PUT; both founder address/name resolve as human; real compose persists founder attribution, with no participant/invocation. | Treat chosen founder name as an agent/wake target or replace permanent founder attribution; typed resolve and SQL assertions must fail. |
| 4 | core `test_scenario4_folded_collision_and_second_org`: current/former/ID/founder collisions refuse with exact alpha/beta state equality; beta independently uses Sam. | Drop fold/current/former ID ownership checks or make claims global; exact snapshot/refusal and second-org success assertions must fail. |
| 5 | integrated existing `test_scenario5_former_before_callback_and_multipart_effects`: mixed former/current stops before message/callback/upload effects; shipping CLI refuses before upload; ordinary unknown remains ordinary. | Move classification after effect/callback settlement or store allocation; existing exact no-effects/current-name assertions are keepers. |
| 6 | existing integrated `test_scenario6_current_names_and_unknown_fallback` plus e2e `test_scenario6_live_current_name_callback_and_unknown_fallback`: actual native callback settles canonical maker, ordinary unknown freezes both recipients and both native replies; parser/broadcast baseline retained. | Persist label instead of ID, forward unknown as name, or omit callback/recipient; actual SQL consumed/reply sequence and bound native-launch/callback witness assertions must fail. |
| 7 | existing integrated `test_scenario7_founder_only_preserves_open_and_stale_catchup`: human event/no new wake, preexisting open/stale obligations remain and catch up. | Convert founder-only to broadcast, suppress already-due catch-up, or rewrite exchange cohort; existing event/token/range/wake assertions are keepers. |
| 8 | existing integrated `test_scenario8_cli_targets_and_fresh_prompt_context` plus e2e `test_scenario8_live_cli_picker_and_persisted_ids`: real CLI targets current Lead, actual Codex callback completes manager task; real tasks query and thread picker POST retain maker ID across rename, locale and aborted upload; persisted participants/body and 32 real captures. | Submit mutable label, clear selection/draft on upload failure/locale, compose after failed upload, or fabricate callback; request/SQL/witness assertions must fail. |
| 9 | existing integrated `test_scenarios9_12_queued_ids_survive_rename_and_reopen` plus e2e `test_scenario9_live_history_authority_reopen`: actual task/result/session-usage/static authority audit and workspace/history IDs remain after rename and daemon restart; existing queued token/recipient/settlement survives independent OrgState reopen. | Rewrite authority/session/history bindings, rebuild queued token by alias, or replace workspace IDs; exact durable rows/file/token comparisons must fail. |
| 10 | integrated `test_scenario10_bound_and_unauthorized_rename`: explicit operator/task-full/thread-full arguments reuse real bearer denial, both orgs equality and actual bound-key403. | Admit bound key or wrong token, drift audit/claim/revision on refusal; existing equality/status assertions are keepers. Shared bearer still cannot prove a human principal. |
| 11 | core `test_scenario11_one_daemon_async_contention`: explicitly selects same-owner/different-label and two-owner folded rename CAS, then manager-enroll rename-first/create-first; both contenders queue on actual async writer interval; exactly one lawful winner, clean loser/no residual reservation. | Remove async writer interval or collision/CAS revalidation; queued-waiter/winner/loser/audit/no-file assertions must fail. Thread RLock alone is not proof. |
| 12 | core `test_scenario12_interrupted_lifecycle_and_reservations`: unchanged finite cuts C08/C12/C17b/C17c and four reservation tails. C17b preserves the BEFORE-team-save cut and actual kill/reap/pipe cleanup; cold `OrgState.load` must refuse with the exact shipping OrgConsistencyError class, independently grounded canonical-membership message and innermost pinned validator raise. Complete before/after-load logical schema/all rows/sqlite_sequence/sqlite_master and canonical modes/bytes stay equal; naming rows/claims/revisions remain original across cut/kill. Complete maker archive keys/modes/bytes match the sole active-to-terminated path mapping, no active residue, exact archived definition/teams.yaml and stale disk membership, armed schedule/no cancellation. All outcomes attempt bounded diagnostics (65536 bytes); Fixed selected failure summaries retain available component digests, owner/process/cut identities, comparison counts/bounded locations, archive/team/schedule/cancellation facts and first/secondary causes. Missing/unavailable fields, omitted excerpts and truncated required evidence are distinct. Validated sibling record path/SHA256 survives any canonical replacement/readback failure; reduced records never replace it. All files stay in C17b evidence/ for existing export discovery. An unwritable destination may prevent new evidence; prior evidence and first traceback remain, with no success. Exact handles close before terminal receipt binds diagnostic path/SHA256. Existing integrated9/12 pre-B queued and reservation ownership/revision assertions stay unchanged. | Unexpected attachment; wrong class/subclass/message/canonical cause or terminal source; missing/malformed/unwritable/truncated evidence; schema/row/file/name drift; extra/missing/archive/team/schedule/cancellation mismatch; closure failure: retain first failure/traceback and available diagnostic, no success. Revised positives UNEXECUTED; all17 deliberate-defect/restoration/repetition proofs including O6 UNPROVEN/outside naming merge conditions. |

Test-authoring four answers (`custom:6e62e269-d7ad-4f5f-8af7-29d1b5df9e2a`):
(1) the observable contract for each changed assertion is the table's real
response/row/file/DOM/child outcome; (2) its credible intended regression is the
same row's mutation, which must reach that assertion rather than fail during
setup/import; (3) nearest adequate coverage is the retained core schema/lifecycle,
A11 operator and integrated routing/CLI nodes plus shipping MSW naming UI tests;
the new distinct risks are finite selection, actual async serialization,
running-daemon callbacks/persistence and browser request/draft/selection behavior;
(4) no production test seam is introduced: only naming-owned fixtures, independent
literal release references, existing shipping routes/CLI and native stub ABI,
real concurrent requests, supported second-tab storage events and browser-only
upload transport abort. No mock success/readback/DB response is substituted.
Existing assertions remain keepers, except obsolete whole-manifest completion
accounting is removed from per-case receipt emission and C17b's unconditional
attachment assertion is replaced by the stronger explicit refusal obligations
in scenario12 above. Serialization/cap/write/readback recovery is failure-only: retain selected available facts and bind preserved validated evidence, distinguishing initial absence from final prior evidence. Other cuts/callers and four reservation tails are unchanged. Historical TASK10429 authoring checkpoint: red/green, mutation and keeper
execution were NOT RUN at that checkpoint. Static syntax is not causal proof.
Later source-specific results below and the PR's enumerated affected-test case
record distinguish actual causal assertion failures from fixture/setup failures;
unselected/suspended bodies are never claimed executed.

The historical manifest and all unselected bodies stay preserved. In particular,
whole fresh/v2-organic/F/E/G/operator migration Cartesian loops, all input grammar
permutations, founder enrollment races, all corruption/bounds, every crash cut
and detailed editor/route fault permutations are unselected; their existence
adds no execution gate. Scenario12 explicitly selects four cuts and four reuse
arguments rather than invoking the entire old loop. Three selected denial
arguments reuse adequate assertions without executing all historical denial
permutations. Paused unit modules are not collected.

`web/scripts/identity-names-e2e.mjs --base-url http://127.0.0.1:<owned-port>
--out <owned-directory> --scenario agent|founder|picker` uses the existing
`playwright-cli` and screenshot harness `capture`, with actual served SPA/API;
`modeAProdApi` is not DB evidence. The picker path captures real agent/settings/
threads/tasks routes at390x844 and1440x900, en/zh-CN, light/dark. Screenshots are
read/draft-only reuse of that interaction, not extra business scenarios. Tooling
provisioning is venue-only `npm install --global @playwright/cli@0.1.18`, then
`node /usr/local/lib/node_modules/@playwright/cli/node_modules/playwright/cli.js
install --with-deps chromium`; its package explicitly pins Playwright
1.63.0-alpha-2026-08-05. No repository dependency/lock change follows.

Both `uv run python scripts/generate_openapi_snapshot.py --check` and real HTTP
`test_served_openapi_matches_supported_snapshot` are selected obligations; the
snapshot remains hand-authored until actual execution confirms it. Hosted
Ubuntu operation/workflow source is installed as `scripts/identity_names_hosted.sh`
and the existing nightly workflow's explicit `naming_only` job. EM TASK10343
approves this bounded naming operation under THR293seq14/22/34. It requires
`all_only=false`, exact published `naming_source_sha` and a real immutable
linux/amd64 `naming_image`; the broad manual lane is suppressed only for naming,
while default/schedule behavior, active checks and unit suspension remain.
Normal hooked publication and actual disposable source/image readiness precede
execution; installation or publication alone is not behavioral acceptance.

Both local-driver tmpfs volumes remain mounted by one offline, capability-free
holder through init/prepare/work and complete evidence export. Each real stage
checks source/evidence sentinels, cgroup v2 and actual tmpfs byte/inode quotas.
The operation records admitted Docker>=26, its exact version's Moby local-driver
source, <=2GiB immutable base input, Python3.14/Node24 and locked dependencies/
venue-only browser pins. No local host image pull or workload launch follows.
One holder0.05CPU/64MiB/16processes and one serial payload1.95CPU/3840MiB/496
stay within2CPU/512processes. Reserving all persistent4GiB scratch plus192MiB
evidence in addition to payload/holder memory totals8192MiB=8GiB. New tmpfs
pages also charge the writing payload's cgroup and may fail its3840MiB limit;
filesystem capacity supplies no extra memory. Scratch has200000 inodes and
evidence10000. Work files have8MiB limits; complete stage/control output is
bounded and any cap or retained-tail marker refuses acceptance. Rotated Docker
logs are diagnostics only; screenshots and failed nodes cannot be silently dropped.
The runner starts its common27-minute deadline before checkout/tool acquisition,
reserves120seconds for export and all remaining-time stop/inspect/remove/absence
calls, and leaves three minutes of the30-minute job for upload/runner overhead.
The exact offline resource-bounded workload container contains nested CLI/daemon
sessions, independently of their process groups. Its stopped Docker ID/state and
original cgroup/volume observations supply the outer closure receipt for C2.
The naming-owned exporter binds each daemon fixture to its full actual node ID,
retains the existing browser/SQL/callback/schema evidence, and writes a complete
SHA256/byte inventory of copied files. The host authenticates that inventory and
exact selected JUnit identities/outcomes before destructive storage cleanup.
It retains named outcomes, partial receipts and the first workload failure.
After authenticated export and certain child closure, the holder is removed,
then exact volumes. On uncertain export/closure the holder, volumes and generated
scripts are retained with exact names; its original deadline still limits holder
lifetime, and tmpfs bytes are not promised beyond expiry. Copied diagnostic/partial
host evidence remains for the existing artifact upload. No automatic retry follows.
Workload failure remains the operation exit if cleanup/export also fails; those
failures are separately recorded and turn an otherwise-successful operation nonzero.
Export contains at most256MiB/14000 entries; incomplete proof is never PASS.
Historical hosted run37978558761 at predecessor d1da032d executed all16 selected nodes:
7 passed and9 failed; full naming acceptance and browser captures were pending
at that historical checkpoint.
Its standalone and served OpenAPI checks passed only at that source. Naming-owned
fixture corrections use the actual session reader, explicit trusted-loopback
Chromium launch configuration inside unchanged Docker restrictions, and real
callback links/audits for ordinary exchange catch-up rather than assuming exactly
two unknown-fallback invocations. These corrections need renewed published-source
execution; prior failed results remain failures.
Historical hosted run37980616999 at ac59789d executed the same16 selectors:12 passed,
4 failed, with complete export and successful owned cleanup. Both OpenAPI
checks and the live callback case passed there; browser2/3/8 lost their CLI
session and no authored screenshots were produced. The pinned CLI evaluates
run-code in a VM without Node's URL global, so naming event callbacks now use
exact loopback-origin string checks; browser-owned cache retains CLI stderr
inside exported evidence. Scenario10 now requires exactly one audit append
and only its sqlite_sequence increment, retaining all prior audit rows and
every unrelated row/sequence plus full refused/no-op snapshot equality.
These ordinary naming fixture repairs require renewed published-head proof;
neither static VM diagnosis nor predecessor passes establish acceptance.
Python units are RETIRED under THR-291 seq40; broken general integration is
SKIPPED THR243seq42, never PASS. Historical JOB4075 frontend-all exit0 applies to
its predecessor bytes only. Full same-head independent review, behavioral QA
(revisit10329 through recorded supersession), current checks/hooks and guarded
manager merge remain outstanding.

Historical hosted run37982722702 at ef4a4baf failed dependency preparation with actual
Docker `OOMKilled=true`, exit137, during Vite gzip-size computation under the
former2560MiB payload cap. No naming selector or screenshot ran there; complete
export and owned cleanup succeeded. The bounded runner redistributes scratch
from5GiB to4GiB and payload memory from2560MiB to3840MiB within the same8GiB
conservative total, retaining CPU/process/evidence/inode/deadline limits.
Existing boundary records now include actual volume bytes/inodes and cgroup
current/peak/events. Renewed preparation and naming proof were pending at that
historical checkpoint;
previous source-specific successes and failed receipts retain their attribution.

Historical hosted run37983990181 at a629410e executed the same16 selectors:13 passed,
3 failed, with complete export and successful owned cleanup. The real founder
editor, typed human resolve and native callback/served schema observations
succeeded there; no screenshots were produced. The naming browser adapter
now checks its retained input node after locale translation and uses both
recipient label translations across the existing two-way locale event.
The founder SQL assertion preserves empty eligible-agent mentions, alongside
permanent founder speaker/composer and no participant/invocation; human routing
classification remains ephemeral. A pasted current name exposed the recipient
input's deferred callback reading its previous controlled value. The popup now
reads the current DOM input value; the existing scenario8 task-picker UI test
pastes a name without keyup and retains its ID/rename/locale/query assertions.
Actual causal red output is preserved; renewed published-head daemon/browser
proof and all32 authored captures were still required at that checkpoint;
run37988224256 below supplies the later attributable maker evidence. These repairs add no business
scenario, additional product contract, schema or authority change.

Historical hosted run37985913002 at20e0ff63 passed all16 selected assertions and both
OpenAPI comparisons, but its fixture export contained zero files. Repository
failed-only pytest temporary-path retention erased successful native fixture
records and32 captures before export; GitHub success does not establish complete
maker proof. The naming-only invocation now overrides retention to all, without
changing the repository default. Holder export refuses success without retained
daemon/SQL/callback/served-schema/browser closure records and every authored
route/viewport/locale/theme PNG. It preserves exported counts and partial records
on failure. Same12 scenarios/16 selectors and all original quotas/deadlines remain;
renewed proof was required then; run37988224256 below supplies later maker proof
while retaining this incomplete predecessor.


## Published maker evidence and PR1021 review corrections

Published source503cbeb5c601b17bc92347fd8fd2604af0f51236 has actual naming-only
[run37988224256](https://github.com/t-benze/happyranch/actions/runs/37988224256):
16 explicit selectors for the same12 scenarios passed in233.54s. Supported
standalone OpenAPI check and genuine served-schema comparison passed. Actual
daemon/native callback/SQL/CLI/browser receipts,32 route/viewport/locale/theme
PNGs and successful owned cleanup are retained in `dev_agent/output/TASK-10434`. JOB4103 local_ci all exit0
used byte-identical candidate bytes, Node24.19.0; Web165files/2805tests. JOB4105
normal hooked nonforce push and JOB4106 collection exited0. Exact-head PR
run37987921862 Web/Linux/macOS checks succeeded; Python was SKIPPED.

The runner299-file export versus GitHub296-file retention omits exactly three
hidden temporary browser configs/678bytes; missing bytes are not claimed retained
or inspected. Required behavioral artifacts are present. Earlier failure and
16-pass/zero-export receipts remain historical failures or INCOMPLETE, never
substituted for this source's proof. Finite maker success is not exhaustive
coverage, independent QA, merge acceptance or deployment.

TASK10447 independent full review returned REQUEST_CHANGES for R1–R4. The current
correction invalidates a pending task-filter attempt on Clear and checks its
identity before success, error and finalization, preserving newer latch ownership
and unmount protection. Scenario8's real-page deferred MSW success/failure branches
assert empty fields, no reinstated canonical agent/status query and no obsolete
alert. Source503cbeb5 plus the same added regression has attributable RED;
corrected source has GREEN. Exact bytes/commands/exits are in
`dev_agent/output/TASK-10450/r1-{red,green}-source.sha256` and
`r1-{red,green}.log`, with final evidence in the same handoff. A prior test-draft
query comparison also included the existing escalated attention traversal and is
retained as a fixture-accounting failure, not the final causal proof.

R2 A10 preserves every unrelated sequence/table and retained audit row while
permitting only audit_log's one required increment and exact identity_name_changed
payload. Forged-label409, actual canonical native callback/session/result and
authority assertions remain. The selection is original16 plus only
`test_identity_names_core.py::test_a10_bound_callback_continuity`:17 selectors for
the same12 scenarios. A10's final-head hosted execution must reach its forged-label
and genuine callback assertions; its static correction alone is not behavioral
closure. Renewed maker runs must be attributed to their actual source in the
handoff and PR, never to503cbeb5. Python units remain RETIRED under THR-291 seq40; broad
broken integration remains SKIPPED THR24342. Independent full review, later EM
behavioral QA with revisit TASK10329, active exact-head checks and guarded merge
remain required.


### Current main integration and A10 fixture correction (TASK-10565)

The naming reference now includes main's independently installed Pause/Resume
layout as a separate cache dimension. Workflow release validation and legacy
authority comparison require the complete combined reference; neither extension's
objects are ignored. Naming installation instead uses N-SAC-1 structural admission
with unchanged complete Pause/workflow validators, as specified above. Downgrade planning retains
both compatible-reader refusals. No new schema, permission or authority rule is
introduced. Naming's legacy-org scenario now expects the Pause/Resume layout
that ordinary OrgState attachment installs.

A10 seeds the default configured code_reviewer as an active worker before
DaemonState construction, then checks actual authority readiness before launch.
The direct ASGI fixture also invokes the shipping daemon token initializer in
its asserted isolated tmp_home before publishing the port, just as the daemon
entrypoint does. It records only token readiness, never the token value; real
CLI authentication and callback-route authority remain unchanged.
It waits for either a genuine held callback or the actual executor return, and
retains bounded return code/error/session/report or exception diagnostics in
ownership.json on failure. Each error message is capped at 2048 characters; the
receipt is capped at 64 KiB and redacts the disposable daemon token. Cleanup
errors remain separate from the original failure. The 30-second case deadline,
20-second executor timeout, public CLI callback, forged-label refusal and three
registered native-provider cases remain unchanged. A successful receipt still
requires all assertions; a failed receipt is not completion or cleanup proof.

The unselected historical operator node uses existing naming-owned release_seed
data; its retired unit helper import is removed. It no longer claims that
helper's joined workflow graph. The seventeen-selector/twelve-scenario runner
is unchanged. No old 233-case execution is required or added.

Run38102419156 attempt1 at f3abbfed1 executed the integrated reviewer/readiness
and diagnostic repair: 16/17 passed, with A10 failing before callback arrival.
Its bounded executor result proves the real CLI exited1 because the disposable
daemon token was absent; authority readiness and cleanup succeeded.
Run38104179027 attempt1 at ae8b48422 reached the genuine callback/session/result,
rename preservation and forged-label denial assertions for all three providers.
Claude and Codex emitted complete case receipts. OpenCode then failed the launch
witness assertion because the helper incorrectly required Codex's `--json`
flag; its shipping invocation uses `run --format json`. The run remains 16/17,
with cleanup/export successful and no complete OpenCode case receipt.

The retained helper now records a bounded boolean for the actual adjacent
`--format json` argument pair and requires it with `run` for OpenCode. Claude's
`-p`, Codex's `--json`, executable/source digests and real CLI callback witnesses
remain required. This correction is unverified by the hosted naming boundary
until a new attributed run passes; no prior failure is relabeled. Historical
attempt3 remains 16/17 with its timeout. Unit source and gates are RETIRED, general
integration is SKIPPED, and PR1025 is not an established replacement gate.


### Main composition with H and lint-only CI (TASK-10565 step17)

The candidate now incorporates main `8f81c432a64bded9b93ceb6ab2c0aafdd376c02b`,
including its existing H layout, Pause UI, public workflow routes and daily E2E
cadence. The combined legacy release-reference selector retains the naming and
Pause dimensions while admitting main's H selector. Draft/submission ready
replays retain naming validation; cutover retains both naming and H compatible
reader refusals. This integration does not change either release's DDL or
authorize a live migration, authority change or deployment.

The earlier positive naming run `38105380007` and accepted synthetic causal
receipts belong to candidate `c9b1a49e5`; they are historical source-bound evidence,
not behavioral acceptance of this integrated tree. H plus naming composition,
whole-candidate independent APPROVE, separate behavioral QA PASS and the remaining
real-maker causal controls are still unverified. Existing tests and assertions
from both parents are retained, including naming and H route classifications.

Automated PR/merge checks follow main's reviewed lint/static-only configuration.
The daily Product E2E schedule is independent and must not be dispatched ad hoc.
Python units stay retired; general integration stays SKIPPED under THR243seq42.

### Main composition with I, roster and reasoning effort (TASK-10565 step20)

The next combined source incorporates main `31f489c725bc2ed14d14d061f5d22c8e08f730cf`.
The existing naming/Pause dimensions compose with main's I workflow layout.
Fresh construction selects the release's original draft DDL for G/H and its
revision draft DDL for I without recursively invoking the whole-database
reference validator. Existing migration validation retains naming rows and
checks; no new DDL or live migration is introduced by this composition.

Namespace capture validates executable agent managers and workers. A typed human
Founder manager has no agent definition and is excluded from that agent member
set; Founder retains its existing separate human naming owner. Team roster
source and lifecycle validation remain authoritative.

CLI model updates resolve the current address to its permanent ID and preserve
the reasoning-effort payload. Task assignment help retains the human-managed
team requirement. Browser providers expose both naming and workflow-review
APIs; agent view handling retains unavailable-list and terminated-view guards.
Both manual diagnostic workflow selections remain separate, with mutually
exclusive job conditions; this creates no run allowance or daily E2E trigger.

This composition is behaviorally UNVERIFIED. Earlier naming/browser/causal
receipts remain attributed to their original sources. Whole-candidate independent
review, separate behavioral QA, remaining real-owner proof dispositions and
exact-head lint/static checks remain required before guarded merge. THR299's
reconciliation source is inherited from main; its installed operation belongs
to TASK10725 and this integration does not validate either historical retry.
General integration remains SKIPPED and Python units remain RETIRED.

## Literal text and recipient intentions (THR310 seq3/13)

All Founder-authenticated writes, including an unbound agent-launched CLI, reject
unknown/nonparticipant body intentions with422 and eligible current-name/ID guidance.
Genuine Former anywhere in To/body retains409 before body422; unknown explicit To
retains404 and unresolved aliases retain503 under naming failure. Preserve native
structural/auth/binding/lifecycle/file errors. To alone selects participants (plus
a genuine agent composer). BODY suggestions are eligible selected prospective
agents in a new thread, current participants in an existing one; Founder is human,
never an agent participant or BODY suggestion. Manual `@founder` remains valid.

Validated agent writers retain compatibility; CLI stderr describes ignored tokens
and canonical narrowed targets or conditional fallback: recipients minus speaker
outside an exchange, frozen cohort intersect recipients minus speaker inside one,
possibly empty. Prior catch-up is independent; pending_replies proves neither
audience nor storage/launches. Direct agent API/internal authors receive no warning
channel (accepted limitation). Complete valid JSON-only bindings count for CLI
warning/upload attribution; partial/invalid bindings retain native refusal. No
response warning field/header/auth change or preflight reservation is introduced.
Founder-only suppresses new selection while preserving obligations/prior catch-up;
Founder+unknown differs, and self-only/quote-only use ordinary conditional fallback.

Only start, finite whitespace, or `(` `[` `{` ASCII single/double quote opens an
unescaped ASCII token. Explicit physical lines with0–3 ASCII spaces then `>` are
literal; unprefixed lazy continuation and four-space indentation are outside this
quote rule. Top-level unclosed fences mask to EOF; quoted ticks/fences cannot own
later notes. The precise finite whitespace/code grammar and examples are in the
identity-names core spec's THR310 section; this is not a full Markdown parser.
Nonblank authored bodies remain exact through storage, including controls,
indentation, CRLF/bare CR and trailing whitespace. The existing strip emptiness
predicate and attachment-only null outcomes remain; subjects/history are unchanged.

Forwarders quote every physical source line/header/blank/marker. Generated source
separators may become LF; notes remain verbatim, including CLI note-file newlines.
CLI's fully serialized quoted excerpt is at most4096 UTF8 bytes, metadata/prefixes/
newlines/marker included; separator and note excluded. Reserve the quoted marker
and retain the longest valid source prefix. Web retains its last-message selection
and size policy. Raw occurrence ranges keep duplicates; admission spellings dedup.
Picker insertion replaces the prefix through the caret and consumes a closing
bracket only when it immediately follows a bracketed prefix. Keep all other
suffix text, spaces and focus.
Thread-body rendering styles only proven exact raw intervals, noninteractively;
ambiguous transformations stay plain, code/Mermaid stay undecorated, task/KB defaults
and historical delivery stay unchanged. No render-time naming or recipient inference.
Shared data is protocol/thread-mention-corpus.json (51 lexical +13 write-path rows).
Public-unexposed mentions_json, authentic debt/outage and genuine task/dream/callback
proof require actual evidence and cannot be inferred from static/mock checks.
