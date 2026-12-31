# Sub-threads · private history, input, stdio, Start and logical turns

THR-447 S1 covers private reads and supervised duplex exchanges for a
serial discussion. No daemon entry point calls these modules.
Each directed turn owns a fresh process and runtime session ID. It creates
no membership, task, parent session, thread invocation, durable discussion
or right to inspect a parent.

## Owner obligations

The trusted owner holds the org lifetime and serializes each operation
through release with all relevant rights and content changes. It supplies
fresh immutable Rights for the Founder, parent, participating lead, active
internal candidates with usable workspaces and the subset with identical
sharing rights. Advance the generation on revocation even after restoration.
Setup precedes invitee selection. Every selected invitee must be distinct
from the lead and have full rights to this exact projection. A narrower
audience needs a fresh review. Use permanent IDs throughout.

Admission binds the reviewed digest, discussion and unique attempt to
the exact question, selected audience, phase, speaker, remaining allowance
and ordered committed replies. Only the owner can establish completeness,
ordering, live approval and outstanding turn identity. For a follow-up the
owner supplies the winning nominating reply ID and remaining allowance
after debit. The target must differ from that reply's author. The first
nomination can precede later openings, including the target's opening.
Only the first follow-up can nominate the second. The nomination ID stays
private and does not enter the rendered input. Never deserialize
either evidence object from tool arguments. Keep the objects private and
serialize access. A cursor is meaningful only to its issuing live pager.
An owner must discard stale attempts, including after removal and re-addition.

## Source and refusal

SubthreadHistory checks committed state in one coherent SQLite view and
reconstructs the same prefix before release. Later appends cannot move
the reviewed cutoff. A new setup sees the new tail. The digest covers
scope, membership stamps, cutoff and ordered sequence, permanent speaker
and exact text. The reader never hydrates attachments or interprets mentions.
It checks current secret content outside SQLite, including the complete
source before slicing and the rendered data before release.

Only open, unlinked Founder-native parents without forwards or guest
seats qualify here. Require matching start and send evidence. Follow Founder
renames from the starting subject in audit ID order within the same audit
budgets. Each old subject must match the preceding value and the final
subject must match the parent. A valid rename preserves the reviewed
cutoff and digest. Subjects never enter the child input. An internal
message also needs a matching consumed REPLY on that exact sequence.
Whenever capture or revalidation relies on consumption, require a complete
consumed_at value stored as TEXT, at most 128 UTF-8 bytes, accepted by
datetime.fromisoformat as in the invocation reader. Missing, malformed or
oversized evidence makes the history unavailable. The timestamp proves
consumption only together with the existing link, speaker and status checks.
A separate task dispatch on the same invocation does not change reply
origin. Ignore retired addressing metadata throughout capture and replay.

The original Founder-only start recorded exactly the subject, initial
recipients and a null forwarded_from_id. Require the Founder audit actor,
retained Founder thread defaults and an audited native Founder text opener
at sequence 1. Later starts require both composed_by and composed_from_task_id.
Only Founder with null task origin qualifies. The additional talk or dream
origin field, when present, must also be null. Refuse partial or mixed shapes.

Match each send audit through the cutoff to its row by sequence, speaker
and kind before filtering. Historical internal declines paired with their
send audits contribute neither text nor reason. They cannot prove message
authorship. A silent decline needs no transcript row or send audit.

Skip task sends, bootstrap and task follow-up responses, cards, guest
content, declines, non-message rows and empty bodies. Mixed messages
contribute only their stored nonblank text. Unprovable ordinary authorship,
conflicts and missing required evidence refuse the read. Agent compose can
discard guard_source and its opening row can lack a task ID. Historical
reply rows can lack reply_message_seq. Supporting such ambiguous cases
requires separately reviewed positive writer evidence. No inferred backfill.

## Bounds and handoff

The reader accepts up to 128 participants and 128 candidates, 4096 source
positions, 16384 parent audit rows, 64 KiB per relevant audit payload and
4 MiB of relevant audit JSON. Allow 96 KiB per scanned non-task message and
1 MiB total text before filtering blanks. The lock acquisition and SQL
scan share a one-second deadline. Content checking has a three-second
release deadline shared by store lookup, mutex acquisition and file locking.
Deadlines reject late results and cannot interrupt a blocked OS operation.
Run off the event loop under the owner's gate.

Each preview or attempt has 300 seconds, 128 page requests including
refusals, and 8 MiB cumulative encoded responses. Pages contain up to
200 fragments and 65536 JSON bytes. Continue at UTF-8 scalar boundaries
with original sequence, speaker and byte offset. Consume the opaque
continuation once. Only an explicit end completes the read. Discard
incomplete reads on exhaustion and never fetch the live tail as fallback.

SubthreadAttempt renders once. Mandatory JSON includes the full committed
prefix. Fit the newest contiguous whole parent rows and an omitted count
within 524288 UTF-8 bytes after escaping. Mandatory overflow raises
prompt_too_large. Pages remain available for older rows. A retry requires
fresh assembly. No ambient context or prior session enters the envelope.

[Standalone checks](../operations/local-ci.md#private-sub-threads-history-and-input)
supply synthetic admission and a deterministic in-process peer.

## Private stdio handoff

`Prepared(history, owner)` is the prelaunch check. It reserves an attempt,
renders once through SubthreadAttempt and checks the escaped frame bound.
Mandatory overflow still raises `prompt_too_large`. The caller keeps the
prepared object private. Bind exactly one fresh process to that reservation
before handing its unused binary pipes to `exchange(process)`.

### Private supervised directed turn

`runtime.daemon.subthread_attempt` accepts a trusted, serial window in the
[sealed Linux exercise](../operations/subthread-parent.md) only. Seed it with
parent identities. Supply the approved prefix, current policy and generation
under the same gate as revocation. The pinned read-only receiver and known
empty configuration provide independent evidence. No installed executor,
assigned repository or concurrent writer is supported.

Validate each assigned invitee opening, nominated follow-up or lead summary
against the reviewed history before preparing workspace caches. Recheck the
assignment with the launch evidence. The permanent speaker selects the
workspace and owns the runtime session and cleanup even when profiles match.
The fixture passes the two parsed answers with distinct IDs to the summary.
It interleaves a later review between turns without sharing reply prefixes.

The original caller pins the org and joins the worker. It refreshes canonical
instructions, materializes and checks both skill roots, checks the empty
repository set and enters host and provider admission once. Empty producer
attribution gets the light limits and the existing other receipt bucket.
A separate cleanup owner binds the real org database, agent, preparation,
runtime session and attempt before launch. No task, reply, retry or new
producer is registered. Use only the original bound handle. Require clean
exit, terminal success, released admission and verified cleanup retirement
before returning a private candidate. A submitted but rejected result retains
usage uncertainty. Match the original grant, cleanup target and process
checks to the terminal receipt. Join the same process even if cancellation
at bind skipped the exchange. Missing pipes prevent exchange. A grant lost
after successful process exit still invalidates the candidate. Preserve
reported usage. Unknown closure holds the window. Never infer restart
or prior-boot recovery from a current clean return.

The trusted owner implements the following contract off the event loop.

* Serialize admission, rights, source changes, content rules, cancellation,
  process custody and evidence changes with the same timed lock. Supply
  bounded local observations and immutable evidence. `current(None)` covers
  preflight. Thereafter return evidence only for the very same process,
  streams, attempt and live grant. Return None on loss, cancellation, expiry,
  unsupported or unverified state. Advance generation even across restoration.
  Reserve attempt, thread and turn identities atomically across prior attempts
  and parent sessions. Reject reuse and keep the reservations after failure.
* Bind the actual build, configuration, dependencies, inputs, effective
  defaults and hook generation through exit. Require independent proof
  of isolation, clean inputs, all mandatory checks enabled and passing,
  no injection, ambient read, export, rewriting, extra execution or added
  context. Only a known empty listed inventory qualifies here. Built-ins
  can be hidden. The inventory alone never supplies evidence. No checks
  are switched off. The owner supplies exact serialized effective policies,
  including network settings and profile provenance. This slice handles
  assigned effort with read-only or workspace-write evidence.
* Refresh the grant at every wait and recheck the reviewed projection and
  content before each read, each nonblocking release including partial
  writes, and final acceptance. Hold the gate through the release syscall,
  never through a pipe wait. A revoked prefix cannot be recalled. Discard
  the rest. Revalidate again before any later use of a returned candidate.

The experimental JSON lines contract follows [rust-v0.179.0](https://github.com/openai/codex/tree/def35dcf1e9d26e96d542cbe87d9db15d088cb6b/codex-rs/app-server-protocol).
Initialize, acknowledge experimental startup on a fresh isolated root and
confirm hooks/list on its loaded ID before sending any scoped content.
Startup effort may be null. Always send assigned turn effort. Send the
rendered JSON as the only text. The single history_page function accepts
only a cursor. Null or omitted starts at the beginning. Require explicit
end once reading begins. Require a single open `dynamicToolCall` from
`item/started` with the same ID, function and exact arguments as the
RPC. Omitted and null namespaces both denote the standalone function.
Reject a bare RPC or overlapping announcements before reading a page.

Notifications may carry an `emittedAtMs` signed 64-bit integer. Use pipe
order for correlation. The fresh thread may report active only after the
full turn request has left the host, including before its acknowledgment.
Once submitted, idle is premature until the released final. Idle may then
arrive on either side of turn completion. Activity cannot restart.

An input echo is optional. Each reported `userMessage` start or completion
must identify the same item on this turn and contain only the submitted
text, byte for byte in UTF-8. Compare with the original rendered bytes.
Allow omitted or empty `text_elements` and absent or null `clientId`.
A completion alone undergoes the same checks.

The first observation of an item ID binds its kind for the turn. Agent
text deltas and reasoning text, summary text or summary part events bind
the kind even without a start. A history call uses its announced item ID
through completion. The JSON-RPC request ID is separate. Finished item IDs
stay closed.

For each `agentMessage`, reject moderation, asynchronous delivery, questions
or memory citations at either stage. A clean completion cannot repair a
contradictory start. Match item kind and ID and preserve any explicit phase.
A start may have empty text and no phase. Streamed text never substitutes
for the completed final. The first explicit `final_answer` phase reserves
that item ID. Refuse a different explicit final immediately at start or
completion, even while the first is still streaming.

Process queued notifications before reading a page and before each write
fragment. Refuse contradictory items or status and discard any unsent
bytes. Do the same if `serverRequest/resolved` names the pending RPC or
`item/completed` closes its dynamic call before the response line is fully
written.
The last readiness check observes queued input. The two pipes provide
no atomic ordering for a concurrent peer write after that check.

One released final_answer followed by matching successful completion can
yield an unpublished candidate. A repeated summary item must agree. Reject
pending items, moderation, async delivery, conflicting or late finals.
An answer uses null target and reason to finish, or one different selected
member (including the lead) and a reason while allowance remains. Three
null fields decline. A lead summary cites unique committed IDs. Resolved
requires support and no issues. Disagreement requires at least two IDs
and outstanding issues. Unresolved requires issues and cites no IDs when
there are zero replies. Answers and takeaways allow 32768 UTF-8 bytes,
reasons and each of up to 32 issues allow 2048, final JSON allows 131072.
Count the latest cumulative total once, never sum repeated snapshots or
add the last increment again. Missing usage stays unknown. A submitted
turn without an accepted result carries uncertainty.

### Transport bounds

The 524288-byte inner JSON already escapes controls. Quoting it again
can at most double each byte. The fixed schema, one bounded effort and
128-byte thread ID fit in another 4096 bytes including LF, checked before
launch. Pages similarly need at most twice 65536 plus framing. The shared
24 MiB budget covers stdin, stdout and stderr, leaving room after twice
the 8 MiB page cap, 128 small response wrappers and one maximum prompt.
Exhaustion refuses regardless of direction. A single line including LF
allows 1052672 bytes, with at most one additional 65536-byte read buffer.
Parse up to 4096 incoming frames with 24 levels of nesting. Keep one
outbound frame, bounded ID sets and one final. Discard stderr up to 256 KiB.

The synchronous pump checks readiness in 50 ms intervals, with a ten-second
idle budget, a one-second owner lock budget and the earlier of the owner's
monotonic deadline and 300 seconds. Existing bounded history checks still
apply. Before each page read and each write fragment, finish history,
owner, evidence and admission checks under the gate. Poll for queued input
without waiting. After a clear poll, compare clocks immediately before
page entry and each nonblocking write through LF. Check the original
monotonic idle and exchange ends and, for bound work, the original wall
deadline and monotonic grant expiry. Do not run another admission callback
between that poll and use. Keep the check after the page read.

Apply those same ends before each pipe read after validation, through
drain and after final validation before issuing a receipt. Only a complete
line or a positive write can renew idle. Use the same still-live sample
to test the old end and set its successor, even on a second line already
in memory. Readiness, stderr and partial input earn no extension.
Classify queued events before release and wait outside the gate.
Close stdin on completion and drain both streams to EOF before
accepting. Close all owned streams on exit. No background reader survives.
Supervisor terminal status, kill and reap remain the caller's responsibility.
No result establishes process success or authorizes publication.

The focused peer observes real anonymous pipes and typed consumption.
Its owner, process, hook evidence, grants, server behavior, parent provider
and committed prefixes are synthetic. The separate Linux check exercises
native preparation and supervised custody with a simulated external server.
Model-side isolation, installed hook qualification, durability, settlement
and product exposure remain unproved.

## Private Start and reconciliation

The disconnected IntentStore is for a disposable database with a known
original schema and explicit fresh or reopened provenance. Only initialize
may create its tables. No load, route or ordinary thread action calls it.
The synthetic owner must retain org lifetime, stable scratch identity,
policy, content and membership through release. It must advance generation
even for temporary revocations. These conditions are assumptions about
the caller. They provide no production admission or downgrade protection.
The caller supplies a trusted pre-extension catalog and schema cookie
captured on a known disposable image. Mark it reopened after installation.
A missing family on reopen is a refusal. A changed cookie prevents reuse
of the virgin evidence after dropping the family. Neither the cookie nor
the scratch path alone establishes provenance.

Each deliberate submission gets one opaque key. It combines a random
256-bit nonce with a SHA-256 checksum over that nonce and the intended
target, org, Founder and parent. The entire string identifies the intent.
Only its SHA-256 digest indexes storage across all parents. A different
checksum changes the key. This public binding confers no access or proof
of identity. The owner checks current authority and verifies the binding
before any decision read, including passive lookup. A foreign key always
gets the same refusal, even if unused. A genuine local miss remains unknown.
Keep the original Review, question and ordered invitees for an unchanged retry after proven rollback.
Check content outside SQL. Under the database lock a short-lived connection
uses BEGIN IMMEDIATE to validate the storage family and recompute the exact
reviewed prefix. Compare the projection, membership and authority with
the server-owned review, including the exact invocation IDs and consumption
stamps for included replies. At review and on every use, including a miss,
require each participant stamp to be complete UTF-8 TEXT of 1–128 bytes
accepted by datetime.fromisoformat. Compare original bytes without date
normalization or a freshness cutoff. The S1 digest still covers the same fields.
Check current content before returning an existing decision or conflict.
The winner stores its receipt, identity, question, snapshot,
ordered roles, first owed opening, frozen budget, reserved summary and
redacted event in one commit. No turn starts and no parent row changes.

On virgin installation, seed one anchor per lowercase hexadecimal digit.
Reject the earlier disposable layout. Never rebuild links from receipts.
Each receipt has a separate link at its digest. The anchor and each link
name the immediate successor within that digit, or the empty string at
the end. Seal each with SHA-256 of compact UTF-8 JSON
`["st-edge-v1",digit,source,successor]`. Use the digit as the anchor
source. These consistency witnesses convey no authority.

Check all 16 anchors at open and use. Seek strict predecessor, exact
presence and strict successor independently in the receipt and link
primary keys, in binary order between the digit and its next ASCII
character. Require agreement. A miss requires a direct edge from
predecessor to successor. A hit requires both edges through the key.
Validate the queried family even on a miss. Splice a new link and replace
exactly one predecessor matching its previous successor and seal in the
same immediate transaction as the decision. Each seek returns at most
one row. Index work grows logarithmically and storage grows linearly.
There is no per-digit decision quota. Losing a contiguous interval leaves
its incoming edge and blocks insertion in that gap. This local check
cannot repair lost bytes, detect coordinated replacement of independent
evidence, or protect against whole-image rollback or old writers.

With an existing owner, losing a receipt and its link leaves the incoming
edge pointing at the missing key. Insertion on either side and reads of the
affected endpoints fail before family validation. Other intact gaps remain
usable. An isolated missing event or budget blocks the affected family.
A bad outgoing seal blocks only operations consuming that edge.

Orphaned children or events also fail the shared database constructor's
file-wide foreign-key check. No private operation runs after that failure.
On a separate file with intact foreign keys, local damage can survive
successful reopening and explicit initialization. Neither step repairs
the missing facts or resolves a pending submission.

A fresh review reads through latest. Requestless absence and closure need
the opener through position one. A submitted Start always proves its own
cutoff, even on a hit. A stored winner independently requires its complete
prefix and content clearance before disclosure or conflict. Later text or
positions exceeding a new review's bounds do not invalidate a shorter
prefix. All paths still check current membership, origin and the parent
audit stream, including later candidates. More than 16,384 candidates,
65,536 bytes in one relevant payload or 4 MiB in aggregate withholds even
an opener-only answer. No fence is created by refusal. Recover with fresh
authority and the same key if proof returns. Permanent audit exhaustion
can leave a key unresolved despite restored access and transport.
Resolving that limitation remains a prerequisite for exposure.

The isolated writer uses a one-second database budget including acquisition
and a busy timeout of at most 250 ms. The private connection is discarded
after each operation. The caller supplies the discussion deadline and
attempt budget (1–128). These are fixture limits. The question is bounded
to 96 KiB of UTF-8. Existing input and prompt limits still apply separately.
A failed commit followed by proven rollback leaves no decision. Uncertain
commit, failed cleanup or failed release after writing requires reconciliation.

A passive miss remains unknown. Explicit reconciliation returns the current
authorized decision or closes an absent key permanently without a draft.
A late submission cannot revive a closed key. After losing a form, obtain
a fresh review before deliberately starting again. A lost acknowledgment
requires reconciliation. Never automatically resend. Current permission
to inspect a decision cannot renew an old submission. Missing or damaged
evidence blocks use. Detection of complete history loss requires independent
provenance outside the affected store. See the [finite model](formal/subthread-intent/README.md).

### First committed membership change

A separate private `MembershipLayout` supports an isolated, current
synthetic store with a single truthful owner. Start with the original
rosters at generation zero before enabling any changes. Initialize once
on a known virgin extension. Check the complete catalog, trigger targets
and schema cookie. The original disconnected layout remains separate.
Refuse a mismatch in either direction. No ordinary installation, migration,
route or public reader uses this layout.

A Start commits its existing `st_child` row and the unique
`st_dependency(parent,generation,intent)` index entry in the same unit
as its receipt, event, role order, prefix, budget, initial progress and
occupancy splice. The digest covers the entire scoped key. A rolled-back
Start leaves no dependency. Losing a committed Start's return leaves the
dependency intact. Ordinary appends do not advance the generation.

Under uninterrupted exclusion, route each authorized synthetic change
through `MembershipOwner`. Keep the original gate before the database
lock. The two AFTER triggers append a pending `st_loss` row inside the
actual participant INSERT or DELETE. Record the parent, prior and next
generation, operation, permanent agent, original membership stamp,
author, session and watermark. The inclusive ceiling is the prior
generation. The cursor starts before all registrations. Find the prior
generation from the last indexed change on that parent. No child walk,
notice, audit, release or service of the obligation occurs in the trigger.

The live owner excludes every release until the native outcome is known.
A confirmed success advances the affected parent only. For a reservation
at generation g, the first intersecting change has prior g. Keep that veto
through removal and exact restoration. Check it on the original binding
before assigning transport and on the identical checked packet before
comparison, clear or byte return. If consumption wins first, the writer
must still revalidate. An already committed answer stands. Preserve
claims, prior usage, costs and all pending work in either order.

The standalone add catches an integrity error from INSERT or COMMIT.
The nested helper catches it only on INSERT. False alone identifies
neither duplicate nor reversal. A nested refusal must escape the outer
transaction so an earlier success cannot commit. A standalone failure
requires the actual owner to prove an active unit before rollback.
A deletion miss still commits. Never use it for cleanup. Require a clean
end and the exact independent preimage before an unrelated commit.
An uncertain outcome holds all affected work and the handle. Invalidation
ends application SQL, synchronization, reversal, disposition and handover
under that grant. Existing time limits include acquisition and disposal.

These are direct writer boundaries. On the separate routed path the
participant change precedes SYSTEM, parent audit and publication. Removal
also precedes pair discard and special declines. Text compose and new
discussion escalate nested False. Cleanup report creation can ignore
it and commit earlier statements. Some standalone creation callers
also ignore False. None is an admitted owner for this private store.

Each fresh opening uses an independently admitted storage owner and
a scoped commitment to the expected changes and covered registrations,
including original and current seals. In place of reopened initialization,
seek pending rows strictly by parent and prior generation. For each,
seek the indexed dependencies strictly by generation and intent through
its ceiling. Seek the earliest intersecting change, check neighbors,
registration, prefix and progress, and compare the complete result with
the commitment before admitting the owner. Each ordered page contains at
most two rows. Each parent has at most 64 changes. A discovery admits
at most 64 changes in total and 128 change/dependency pairs. A longer
walk, bad evidence or missing proof withholds the entire opening.
Never accept a partial result, guess a generation or repair from found
bytes. Only the pending prefix is examined. A successful opening cannot
establish clearance of unrelated history or authorize any delivery.

New decision access still requires fresh authority, original membership
stamps, complete prefix proof and content clearance. A winner can return
only its status and original ID. Changing a required stamp denies even
that. Turns still require exact generation and deadline. After restoration,
a fresh review can include later messages and start beyond both ceilings.
The earlier reservations stay fenced. See the
[finite schedules](formal/subthread-intent/README.md#first-membership-change).

## Private logical turns

An actual reviewed Start also writes the first current obligation in
`st_progress`. Only the exact expanded disposable catalog qualifies.
An older layout needs a different fresh fixture. Never install from a
read, infer a missing obligation or migrate an old discussion. The original
receipt, child, event seal, role order, question, text, deadline, attempt
limit, first opening and reserved budget stay immutable through Stop,
completion, lost returns and replay.

`runtime.infrastructure.subthread_turns.Turns` accepts only a synthetic
owner on this isolated store. It checks scope, intent binding, child and
both neighbors and revalidates the full original Start. Current generation
and deadline must match the original for logical operations. Fresh receipt
lookup after restoration cannot revive an old reservation. Retain the
stable file, truthful gate and immutable review assumptions above. The
owner supplies bounded synchronous in-memory observations under that gate.
It must exclude changes to content, policy, custody, identity and authority
through return. Neither a current row nor a claimed identifier proves this.

1. Read the current version. Reserve that exact obligation once. Record
   preparation, session and attempt correlations, version, slot and speaker.
   These are logical fixture identities. To reserve a successor the owner
   must independently attest closure of the exact previous reservation.
   A callback leaves that correlation in custody. No code here grants
   execution, clears a real owner, schedules retries or records physical
   launches or usage.
2. Reconstruct the ordinary private reader at the stored cutoff and render
   the full question and accepted prefix with SubthreadAttempt. No new tail,
   parent pair state or previous child session is used. Return this private
   observation only after commit. Mandatory overflow leaves the reservation
   with no input. Only an explicit matching prompt_too_large failure can
   consume it as a failed slot. Never truncate the prefix.
3. A result names the complete pending reservation. Decode the bounded
   UTF-8 final with the private protocol and check the candidate against
   the outstanding Admission. Invalid or late submissions leave the debt
   unchanged. An explicit final failure by the matching owner spends that
   opportunity. An inline target at zero invalidates the whole candidate.
   A separate late proposal cannot displace a previously accepted answer.
4. Open in frozen invitee order. Keep the earliest valid nomination through
   later openings, even an opening from its target. Debit each directed
   reservation before use. Only the first directed answer can nominate
   the second. Decline or failure adds no answer. Neither revives losing
   nominations. A separate lead summary cites committed IDs. Preserve
   disagreement and outstanding issues. Zero answers requires unresolved.
   Failed summary retains the exact answers and a closed failure reason.
5. Stop at the current version freezes the prefix and preserves custody.
   Finished, unresolved and stopped absorb later writes. Use authorized
   readback for duplicates or lost returns. Start replay still returns
   the same identity. No archive hook, resume or ordinary writer participates.

Each change appends a redacted versioned step and any private accepted final,
then compares and replaces the current row in the same immediate writer.
The progress seal covers the original seal, current fields, ordered steps
and versioned hashes of exact final bytes. Check this even for receipt
replay. Missing current state, holes or loss of a suffix refuse access.
The witness cannot detect coordinated replacement or whole-file rollback.
With N invitees there are at most N+3 reservations, as many accepted
finals (131072 bytes each), and 2(N+3)+1 steps including Stop. The one-use
SQL bounds above apply per transaction. The first view supports prompt,
parser and content checks outside SQL. Recheck the exact family and current
authority in the effect transaction and through release. An uncertain
commit, disposal or release requires readback. Expiry withholds new work
and results. It never establishes failure, cleanup or a new attempt.

### Received final handoff

The disconnected owner prepares one private exchange from its original
committed reservation. Its binding retains the store, keyed assignment,
Start seal, complete pending claim, original work and control deadlines,
and replayed admission. Use the reader at that assignment's stored cutoff.
Check the exact rendered prompt, current transport evidence and the three
owned pipe identities before release. The same non-reentrant owner gate
serializes currentness with each wait return, buffered event, page read
and write fragment. Bytes already buffered at the receiver count as
disclosure.

Before inserting the reservation step, the keyed owner retains the exact
prospective claim and its dormant revocation cell under the gate. This
preserves identity through lost commit acknowledgment, failed disposal or
late validation. A fresh authorized read can prove a matching committed
claim. It cannot create a sender. Only the uninterrupted reserve call can
publish once, after commit, disposal and final validation, as its last
gated action. Overflow remains dormant. A withheld successful return or
uncertain release after publication can leave a live sender.

A prepared exchange elects one transferee of the original
process and three streams before its first admission wait. Only the
transferee closes those objects on refusal or completion. A duplicate
leaves the original exchange and streams alone. Local retirement leaves
independent disposition with the original owner.

Keyed Stop, failure and supplied result require the original owner, store
and exact pending claim. An alternate writer with the same key cannot
consume it. Selected Stop needs the canonical cell held independently for
the assignment. Validate the complete action and both sealed views before
cutting the sender under the common gate, immediately before possible
effect. Earlier denials leave the sender alone. Preparation, buffered
input, every release fragment and receipt consumption share this permanent
veto. Independent live control can Stop a matching dormant reservation,
before transfer, after work expiry or after drain.

The shared cell records publication once, without a link back to work.
Only the writer that won the veto, including selected Stop, may clear
its decision flag on a never-published claim. Require proven rollback,
clean disposal and revalidation under the original bounds. A rejected
competitor cannot clear the holder. The sender stays disabled. A separate
decision needs fresh proof and both matching sealed views of the same
pending claim. Retained custody after resolution is not pending work.
A close failure after reversal reports lost certainty even on a view
without a rollback callback. Keep custody and the veto on uncertainty.
Neither path rearms or retries work.

After a matching valid final, turn completion and stdout and stderr
drain, retain the received inner UTF-8 buffer in one private receipt.
The destination consumes only its own outstanding receipt. Independent
peer observations and the parsed candidate carry no writer authority.
Release the transport gate before entering the keyed writer. Check the
original live grant through both existing checked SQL windows, including
after each successful BEGIN and before protected layout. Recheck before
lookup, sealed load and effect. Compare the detached layout anchors,
neighbor bounds, sealed family, pending claim and rendered admission.
A competitor can win between consumption and writer entry. Revalidate the
original eligibility at entry without restoring the consumed receipt.
The checked winner cuts the sender before its own effect and commits those
exact bytes with a writer-assigned reply ID. Only that call, still under
writer exclusion, continues to validate the original transport, streams
and admission through return. It cannot release any further bytes.

Keep the original grant through valid rollback, commit, handle disposal
and return. Recheck the first SQL window's original end after disposal,
before replay or the second acquisition. Keep the second original end
through construction and the last owner callback. After all checks, sample
the applicable wall work deadline and finally require monotonic time
strictly before every applicable SQL, control, content and exchange end.
A late read refuses. A late writer with a possible effect reports
uncertainty. Invalid custody ends application SQL, sync, reversal,
disposition and handover. Safe handle disposal may still retire a handle.
An uncertain result keeps its earlier debit, custody and original
correlations. A new reservation still needs independently observed
matching retirement. The lead reads the committed prefix and cites its
writer-assigned ID. After a lost outer return, use fresh authorized keyed
readback for the durable answer and summary.

### Selected read and exact-version Stop

A disconnected private owner may admit a read, inspection or deliberate Stop by
child identity. Independently bind the current store, org, permanent Founder,
parent, child, operation, original assignment reference and Start seal. A
child ID only addresses the index. Bind Stop to its own authorization and
the exact integer version. Match the original generation and work deadline
while checking the separate live control expiry. The selected context carries
no raw Start key, work grant, keyed binding, prompt, transport or receipt,
including through callbacks. The owner retains the current cell independently
of the request. Match its identity, physical org, database lifetime, gate,
assignment, scope, cutoff, original seal, generation, deadlines and complete
replayed reservation before pending Stop. An equal copy cannot revoke work.
A read or nonpending Stop requires no sender. Inspection requires a distinct
operation binding with no version or pending owner. The requester supplies
only scope, operation and child. The owner supplies the assignment and seal
independently of the request and index. Inspection uses the same existing
Founder rights. It cannot act as a keyed lookup or reconciliation.

Under the existing owner gate, recheck authorization before both SQL windows,
after acquisition and connection/BEGIN waits before protected layout, and
before each bounded exact child index lookup and family load. Require the
indexed assignment to equal the independently bound assignment. Compare both
verified views, including the two detached neighbors, validated edges,
structural anchors, and sealed original and current family. Replay and
perform real bounded content checks outside SQL. The second window can
append only the selected Stop and update its progress seal by the current
version and old seal. Read and Stop return only the confirmed loaded child,
phase and version. Read and inspection make no durable change.

After both disposals, construct the immutable inspection inside the gate.
Take child, exact question, permanent lead and ordered invitees from the
confirmed family. Take phase, integer version and committed replies in order
from the matching replay. Each reply carries its writer ID, permanent author
and exact text. Count these replies, including directed answers, even if
only some are cited. Exclude reservations, declines and the summary itself.
Only a committed summary supplies disposition, takeaway, ordered supporting
IDs and ordered unresolved issues. Disagreement is finished. A failed
summary gives the recorded reason and no summary. A stopped prefix keeps
its replies without adding a takeaway or clearing debt. Work expiry alone
changes none of these facts.

Never return the Start key, assignment, seal, proof, parent rows, prompts,
nominations, session or claim data, binding, sender, custody or raw finals.
There is no work, acknowledgment, settlement or delivery effect. Reopening
requires fresh authorization at the original generation and work deadline.

Keep authority current through effect, commit, disposal and release.
Check the first original SQL end after disposal and validation, before
replay. Check the second end, content and control expiry after the last
authorization, operation and version validation under the gate, including
after inspection construction. Late reads and inspections withhold the
result. A possibly committed Stop reports uncertainty. An
invalidated grant permits no application SQL, sync, reversal, disposition or
handover. Safe handle retirement still applies. An uncertain write, disposal
or release leaves outside pending state for fresh authorized inspection.
Only a real return with independently confirmed committed visibility may
be disposed of by the outside owner while authority and custody still hold.
If transport then loses that return, use fresh selected reads with fresh
authorized contexts. An earlier grant cannot revive and uncertainty never
authorizes resend. This disconnected entry grants no work or execution and
has no authenticated serving producer.

See the [finite schedules](formal/subthread-intent/README.md#logical-turns).
No installed compatibility, startup, settlement or product access follows.
