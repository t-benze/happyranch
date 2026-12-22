# Sub-threads · private history and input

THR-447 S1 R covers synchronous reads and serialization only. No daemon
entry point calls these modules. They create no membership, task, session,
invocation, audit record, durable discussion or right to inspect a parent.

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
supply synthetic admission. Real owner gates, supervised transport,
negotiation and hook evidence, final wire sizing, typed result consumption,
durable settlement and product exposure remain separate work.
