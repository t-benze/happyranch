# Repository refresh reserve

TASK-20525 / TASK-20530 / Founder THR-336 msg571. The coding practice rules
require a lifecycle model in the same PR. This finite model changes only
preparation timing; it supplies no retry, lost-proof recovery or absent-unit
authority.

`StartCut` is 18 seconds and maps to batch discovery/lease acquisition and the
check before `_repo_refresh_child` writes intent. `RunCut` is 20 seconds and maps
to its FIFO timeout and polling. The command is stopped before its consuming
wait, which uses the original 30-second `Hard` deadline. Final launch validation
and record admission also keep `Hard`. `endRecorded` requires original native
quiescence and a finished record; launch follows the consumed/finished and all
closing records. Skip creates no obligation.

The ten seconds after stop pay for up to 2.25 seconds of native TERM/KILL and
exit capture, ONE database stall of up to five seconds at any command or closing
record step, and 2.75 seconds for remaining records/launch. Together, that stall
and worst legal kill time still record the original end, close preparation and
permit launch with incomplete repositories false/stale. A ten-second-or-longer
stall at command end, and any genuinely unproven end, still refuse launch. One
stall between five and ten seconds, or several stalls, may either close with
complete original proof or refuse honestly.

The model uses quarter-second units, .5 seconds per record and .25 seconds for
launch (2.75 seconds total after native cleanup), 2.25 seconds of native cleanup,
and ONE 0/5/6/10/11-second stall at each stage. Both configs pin `StallBound = 20`
quarter-seconds (five seconds). Starts include the last quarter-second before
the cutoff and the exact cutoff. `ShortStallCloses` proves the five-second case
with worst legal cleanup; `LongEndStallRefuses` keeps ten/eleven-second end stalls
refused, and `OnlyProvenLaunch` applies to every stall. Multiple stalls are not
a liveness claim. These are explicit finite allowances, not measurements or an
OS scheduling guarantee; the other record steps must fit their stated allowance.
Python tests cover actual original-owner writes and held private database locks,
plus a test-side late consuming wait on the original owned child. Unproven
cleanup and an exhausted original deadline keep launch refused.

Run the pinned TLC 2.19 / Java 21 recipe from
[task lifecycle](../task-lifecycle/README.md#run-tlc), substituting module
`RepositoryRefresh`, `current.cfg` and `no-reserve.cfg`, with separate scratch
state directories. The no-reserve configuration must violate `ShortStallCloses`:
a running child uses the hard deadline, leaving no room for its end records.
Model-check results are review evidence, not a CI gate or deployment proof.

TLC 2.19 / Java 21.0.13.1, 2026-12-04 Asia/Shanghai:

| Configuration | Exit | Generated / distinct | Result |
| --- | --- | --- | --- |
| `current.cfg` | 0 | 2,410 / 2,110 | Original budget, admission, proof, five-second stall closure, long end-stall refusal and termination hold |
| `no-reserve.cfg` | 12 expected | 1,799 / 1,202 | `ShortStallCloses` fails when running uses the hard deadline |

Author logs: `dev_agent/output/TASK-20530/tlc-*.log`. Both configs rerun at the
final clean committed head in the required verification job. The pinned jar's
SHA-256 is `936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88`.
