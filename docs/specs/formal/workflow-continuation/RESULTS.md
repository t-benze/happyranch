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
