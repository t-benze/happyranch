# D33 per-addressed reservation renewal

TLC v1.7.4, pinned jar SHA256
`936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88`.
Java command follows the task-lifecycle README: one worker, fp0, seed1,
512MiB heap, distinct private scratch metadirs.

- `current.cfg`: exit0; 13,926,773 generated / 1,818,156 distinct states,
  depth37, complete queue, 51 seconds. AtomicBatch, OwnReservationSafe,
  NoCountRefusal, CarrierDrained, OriginalSourceRelease and SourceFinalOnly hold.
- `negative-sum.cfg`: intended exit12; NoCountRefusal violated after one
  two-member batch prevents another otherwise legal admission. Six states
  generated, three distinct, depth2.

- `negative-return.cfg`: intended exit12; the retained premature-source-done
  mutation still violates SourceFinalOnly.

The four-run domain is a finite exploration bound, not a product run limit.
The per-run allowance model remains unchanged: it already has one OWN ledger.
These model results do not certify Python byte arithmetic, native journal fit,
providers or deployment behavior.

## Cancellation delivery

Pinned TLC 2.19 revision 5a47802 and OpenJDK 21.0.13.1, 2026-12-31.
Same command parameters as above. Configurations use separate scratch
metadirs. Expected counterexamples and reachability witnesses stop early.

| Configuration | Exit | Generated / distinct | Observation |
| --- | --- | --- | --- |
| delivery | 0 | 87 / 74 | Depth 33, queue empty. Immutable page, next admission, eventual prompt, single consumption and wrap |
| negative-prefix | 13 | 49 / 40 | Temporal violation, states 5–18 cycle through both SIDs with F pending |
| negative-preclaim | 13 | 7 / 4 | Requiring a live delivery before admission leaves the manager queued with F pending |
| trace-early | 12 | 53 / 46 | NoEarlyWrap violated, depth 21 |
| trace-late | 12 | 55 / 48 | NoLateWrap violated, depth 21 |
| sole | 0 | 136 / 75 | Depth 21, queue empty. One F edge on SID 2, genuine done on SID 3 |
| negative-stale | 12 | 6 / 6 | SoleSafety violated, depth 3. Empty SID 1 accepts done after F arrives with no report or edge |
| negative-return | 12 | 1791 / 563 | SourceFinalOnly violated, depth 6 |
| negative-sum | 12 | 6 / 3 | NoCountRefusal violated, depth 2 |

In both wrap traces SID 1 prompts H, retains the page and goes offline.
SID 2 receives F alone, reports and commits the edge. The next prompt
contains H alone. In the late order the F commit leaves SID 1's already
bound H page intact. In the failing prefix loop both prompts contain H,
both waits consume nothing, and each restart still leads to admission.

Full TLC traces are in `dev_agent/output/TASK-24939/tlc2-<configuration>.log`.
These bounded checks do not establish production scheduling or storage fit.

## Continuation page and delivery checks

TASK-23999, JOB-13091 used TLC 2.19 and OpenJDK 21.0.13.1 with the documented
pinned jar, one worker, fingerprint 0, seed 1 and separate scratch metadirs.
The job exited 0 after checking each invocation's expected exit and invariant.

| Configuration | Exit | Generated | Distinct | Depth | Result |
| --- | ---: | ---: | ---: | ---: | --- |
| `delivery-current.cfg` | 0 | 19,678 | 2,316 | 10 | Invariants and pending-page offer property hold |
| `delivery-crossed.cfg` | 12 | 673 | 163 | 5 | Violates BoundReceipt |
| `delivery-drop.cfg` | 12 | 80 | 36 | 4 | Violates Residual |
| `delivery-stale.cfg` | 12 | 876 | 237 | 6 | Violates Residual |
| `current.cfg` | 0 | 17,617,690 | 1,828,726 | 37 | Invariants hold |
| `negative-return.cfg` | 12 | 1,791 | 563 | 6 | Violates SourceFinalOnly |
| `negative-sum.cfg` | 12 | 6 | 3 | 2 | Violates NoCountRefusal |

### Initiator waiting on a job · 2026-12-31

Pinned TLC 2.19, OpenJDK 21.0.13.1, one worker, seed 1, fingerprint 0.
See `dev_agent/output/TASK-25077/model1.txt` for hashes and receipts.

| Configuration | Exit | Generated / distinct | Observation |
| --- | --- | --- | --- |
| job-wait | 0 | 244 / 96 | Safety and eventual handling, depth 18 |
| negative-job-header | 12 | 47 / 24 | JobSafety fails when SID 2 shows SID 1's receipt |
| negative-job-wake | 13 | 129 / 51 | JobHandled fails with terminal C, SID 2 parked and F pending |
| sole | 0 | 136 / 75 | Depth 21 |
| delivery | 0 | 87 / 74 | Depth 33 |
