# Registration under interruption · THR-362 slice 1

This is finite design evidence for M1–3 of TASK-22836 r2. The guest seat
model starts at invitation. It has no permanent key, setup revision, disk
state, or outstanding confirmation. There is no production seam or CI gate.

## Reading the traces

Each initial state selects one ordered schedule by name and arguments. Read
the constructors in Registration.tla left to right. Each Run expands to
send, arrive, writer, reply and observation or loss. Each index in slots
is used once, including retries. The writer computes its answer from db
and clock independently of the expected tag supplied by the schedule.
History checks every prefix, including immutable ID/name snapshots,
allocation, audit sequences, prompt and login counts, file phase at send,
and observed success. Abort has no effect. Timeout retains the original
slot, even across another send or close. Reply delivery uses the snapshot
at commit. A read cannot settle a held writer.

The schedule is the trace input. TLC checks Finished from **each** such
initial state. No step can jump over an event or change schedules. Witness
checks the final slot phases and prints the reached tuple with schedule
arguments, event count, final K history, file phase, last scoped observation
and success. Check each tuple below in the output. Quiescent Rest is enabled
only at tick 8 with no due row. The terminal history includes drainage after
the last scheduled observation. The rows below give the observations before
that drain. Each brace denotes all values independently.

| Config and reached tuples | Ordered observations and production boundary |
| --- | --- |
| founder · pair({K,Blue,Upper,Jblue},{1,2}) | Both held, named winner commits and loses its prompt. Other writer replays K, loses the folded name race or gets the second free name. Winner replay returns facts. Blue changes the name on K. Upper is J with RED. Jblue is J with Blue. |
| founder · ambiguity, first-refusal, no-arrival, late-close | Held K times out, read misses, J starts, K retry is taken, read misses again, J cancels, original K starts. Separate taken-only, never-arrived retry and close then late start and lapse. |
| founder · history, reuse | K ends via cancel or elapsed time. J reuses Red before any sweep, K still replays. In history L takes the third ID. These three families check start_external_agent and _external_key. |
| founder · race({P,X},{P,X},{2,3},{2,3}), absent({P,X}), loss({P,X}) | Original 2 times out across reread, then 3 arrives. Third parameter wins, fourth loses its reply. Replace rotates once, cancel ends once, repeated cancel is idempotent. Also original abort or lost commit then ID and key observations. |
| founder · stale({P,X},{2,5},{P2,X2,redeem2}), delayed | Intervening rotation before reread, slots 2 and 5 both conflict in either order. New choice or current code works. Separately deliver revision 2 after 3 commits. Covers _change_external_setup. |
| helper · claim({P,X,other},{2,3}), deadline({P,X,redeem,me,direct},{2,3,4}) | Redeem vs replace, cancel or second claimant, either first writer. A held request crosses to just before, exactly at or after expiry. Only the first tick admits the operation. Direct is a server confirm independent of an honest folder. |
| helper · sweeps, registered | Old sweep at tick 3 preserves tick 1 refresh. Old code fails. Two sweeps at tick 4 end once. Registered survives sweep, direct confirm replay, old code and stale cancel. Checks sweep_external_agents, redeem_external_code and external_contact. |
| helper · cut({5,6,7,13,14,15,20,21,22,23,24,25}) | Stop before ignore, before origin or before redeem, then independent use succeeds. Partial and fully saved temporary reply before rename lapse. Installed login, first me, identity, partial and complete first and second blocks all support explicit repair and confirmation. |
| helper · delayed-claim({1,3}), no-claim, claim-loss, truncated, first-me, expired-auth | Read pending during held redemption. Early release claims, equality refuses. Abort permits later claim. Lost and truncated deliveries lapse. Lost first me allows repair, expired login refuses. |
| helper · before, after, both({4,6},{lost,see}) | F aborts then Q sees claimed and T succeeds, or committed F is lost and Q sees registered. Held F crosses Q. Either F or T commits first. T is observed or lost with explicit resume. |
| helper · silent-Q({claimed,registered}), silent-T({claimed,registered}), expire({4,5,6},{lost,see}) | Silent Q stops without T, silent T stops without another automatic send. Resume observes the independent outcome. Expiry before F, Q or T yields refusal or loss then expired resume. Checks the helper's contact sequence and note publication. |
| progress · abandon, rotated, claimed, repair | Pending, refreshed and saved-login abandonment all lapse. Repair starts with saved login and a cut, explicitly resumes with successful me, writes and confirm before expiry. |

The finite alphabet has three keys, three IDs, two folded names, revisions
1–3, up to eleven slots and TTL 3. Time advances on selected edges through
the held and interrupted operations and independently to 8 after the last
request. Weak fairness separately covers Advance, Time and Sweep. The finite
set of due rows decreases on every successful sweep. Abandoned is per key.
Repaired assumes the timely successful resume schedule, including storage
availability. No liveness claim applies to unlimited arrivals or permanent
failure. These runs exhaust the listed schedules, including both orders
where specified, without exploring arbitrary schedules. They abstract
locking, byte durability, credential validation, real time and individual
audit fields. No grant or thread operation is in the transition alphabet.

## TLC evidence

Use the [local command](../../../operations/local-ci.md#registration-model)
for each stem. Author runs used OpenJDK 21.0.13.1, TLC 2.19 rev 5a47802,
verified official v1.7.4 SHA-256
`936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88`.
One worker, seed 1, fp 0, 512 MiB, distinct metadirs, no depth limit.
RUN=negative1 selected one model fault per config. All eleven module and
config files matched the pre-run sha256sum manifest before and after the
RUN=safe1 checks with Fault none. No production files were mutated.

| CASE | Generated / distinct | Depth | TLC seconds | Exit and observed result |
| --- | ---: | ---: | ---: | --- |
| key | 31 / 19 | 19 | <1 | 12 history returns taken on permanent replay |
| revision | 38 / 23 | 23 | <1 | 12 old X ends refreshed K |
| expiry | 16 / 12 | 12 | <1 | 12 login issued at tick 3 |
| consume | 21 / 14 | 14 | <1 | 12 second claim and second login |
| confirm | 55 / 44 | 44 | <1 | 12 replay adds second registration audit |
| files | 41 / 27 | 26 | <1 | 12 F sent at phase 9 before second publication |
| starve | 169 / 116 | 42 (progress report) | <1 | 13 claimed at tick 8, Sweep toggles turn forever back to state 24 without ending |
| founder | 2743 / 1790 | 51 | 1 | 0 all 47 named tuples reached |
| helper | 2973 / 2229 | 64 | 1 | 0 all 58 named tuples reached |
| progress | 155 / 116 | 42 | <1 | 0 all four named tuples reached |

Initial authoring errors included a parse failure (150), a reversed expected
writer for mixed choices and checking a prior send against a later repair's
file phase (12). Only the isolated negatives above count as detection proof.
