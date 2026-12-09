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
