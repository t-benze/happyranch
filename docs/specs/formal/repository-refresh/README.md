# Repository refresh reserve

TASK-20525 / Founder THR-336 msg571. The coding practice rules require a
lifecycle model in the same PR. This finite model changes only preparation
timing; it supplies no retry, lost-proof recovery or absent-unit authority.

`StartCut` maps to batch discovery/lease acquisition and the check before
`_repo_refresh_child` writes intent. `RunCut` maps to its FIFO timeout, polling
and consuming wait. Final launch validation and record admission keep `Hard`.
`endRecorded` requires original native quiescence and a finished record;
launch cannot follow an incomplete obligation. Skip creates no obligation.

The model uses half-second units, a .5s allowance per record/launch step, 2s
native cleanup, and one 0s/2s/11s lock stall at each stage. Starts include the
last half-second before the cutoff and the exact cutoff. These are explicit
finite assumptions, not measurements or guarantees about OS/DB latency. The
Python tests cover actual original-owner writes and held private database locks.
Unproven cleanup and an exhausted original deadline keep launch refused.

Run the pinned TLC 2.19 / Java 21 recipe from
[task lifecycle](../task-lifecycle/README.md#run-tlc), substituting module
`RepositoryRefresh`, `current.cfg` and `no-reserve.cfg`, with separate scratch
state directories. The no-reserve configuration must violate `ShortStallCloses`:
a running child uses the hard deadline, leaving no room for its end records.
Model-check results are review evidence, not a CI gate or deployment proof.

TLC 2.19 / Java 21.0.13.1, 2026-12-04 19:21 Asia/Shanghai:

| Configuration | Exit | Generated / distinct | Result |
| --- | --- | --- | --- |
| `current.cfg` | 0 | 1,028 / 884 | Budget, admission, original proof, bounded short-stall closure and termination hold |
| `no-reserve.cfg` | 12 expected | 843 / 566 | `ShortStallCloses` fails when running uses the hard deadline |

Author logs: `dev_agent/output/TASK-20525/tlc-*-final.log`. The pinned jar's
SHA-256 is `936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88`.
