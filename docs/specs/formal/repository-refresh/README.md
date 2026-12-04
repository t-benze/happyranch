# Repository refresh reserve

TASK-20525 / TASK-20530 / TASK-20536 / Founder THR-336 msg571. The coding practice rules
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
record step (the in-process lock or SQLite writer lock), up to .5 seconds of
SQLite admission margin, and 2.25 seconds for remaining records/launch. Together, that stall
and worst legal kill time still record the original end, close preparation and
permit launch with incomplete repositories false/stale. A ten-second-or-longer
stall at command end, and any genuinely unproven end, still refuse launch. One
stall between five and ten seconds, or several stalls, may either close with
complete original proof or refuse honestly.

SQLite admission waits before the shared read scope, with a 5.5-second cap
clipped to the original hard deadline. Its previous busy timeout is restored on
success or failure. After admission, the writer checks active/finishing status
again inside the transaction; Pause is also re-read there. The existing 100ms,
three-second SQL, row and byte read limits are unchanged.

The model uses .05-second units, .4 seconds per record and .25 seconds for launch
(2.25 seconds total after native cleanup), and 2.25 seconds of native cleanup.
ONE 0/5/6/10/11-second stall occurs at each stage. Both configs pin `StallBound =
100` units (five seconds). A permitted stall includes an additional .5-second
SQLite admission margin, so the full 5.5-second cap plus worst cleanup and the
remaining records fit ten seconds. Starts include the last .05 seconds before
the cutoff and the exact cutoff. `ShortStallCloses` proves the five-second case
with worst legal cleanup; `LongEndStallRefuses` keeps ten/eleven-second end stalls
refused, and `OnlyProvenLaunch` applies to every stall. Multiple stalls are not
a liveness claim. These are explicit finite allowances, not measurements or an
OS scheduling guarantee; other record steps must fit their stated allowance.
Python tests cover actual original-owner writes with either a held private
in-process database lock or an independent SQLite connection holding BEGIN
IMMEDIATE, including one real five-second hold with worst kill time charged.
They also cover late consumption, timeout restoration, cancellation and expiry
during SQLite admission, read-scope entry rollback and a writer hold outlasting
the cap. Unproven cleanup and an exhausted original deadline keep launch refused.

Run the pinned TLC 2.19 / Java 21 recipe from
[task lifecycle](../task-lifecycle/README.md#run-tlc), substituting module
`RepositoryRefresh`, `current.cfg` and `no-reserve.cfg`, with separate scratch
state directories. The no-reserve configuration must violate `ShortStallCloses`:
a running child uses the hard deadline, leaving no room for its end records.
Model-check results are review evidence, not a CI gate or deployment proof.

TLC 2.19 / Java 21.0.13.1, 2026-12-04 Asia/Shanghai:

| Configuration | Exit | Generated / distinct | Result |
| --- | --- | --- | --- |
| `current.cfg` | 0 | 2,430 / 2,130 | Five-second stall of either lock kind plus admission margin, original budget and proof invariants hold |
| `no-reserve.cfg` | 12 expected | 1,803 / 1,202 | `ShortStallCloses` fails when running uses the hard deadline |

Author logs: `dev_agent/output/TASK-20536/tlc-*.log`. Both configs run again at
the final clean committed head in the required verification job. The pinned jar's
SHA-256 is `936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88`.
