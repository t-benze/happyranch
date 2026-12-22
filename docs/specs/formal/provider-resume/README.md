# Thread session invalidation on a provider change

The model covers one daemon, one agent, one live preparation, a participant
pair and one independent memory POST. The pair starts absent or belongs to A.
The history variable `generation` counts two incompatible edits, A → B → A.
No generation is stored in production. Value 3 denotes an absent pair or
owner. The runner can launch twice, including a retry.

## Publication and refusal

`Read` marks selection before the runner reads the definition. `Bootstrap`
captures the workspace and excludes new selections. The writer can also go
directly to `Enter` or `SameSelection`. Failed bootstrap or a final reread or
render failure goes through `Compensate`. Failed restoration holds the agent.

Before canonical entry, `Refused` requires proof of no effects. `Residue`
models a lease or journal whose receipt was lost. After `Lease` or `SameLease`,
`Denied` represents proven staging failure, successful profile rollback and
lease release. The writer still owes publication of the original state.
`PublishOriginal` precedes `CleanExit`. `CleanRelease` checks that a successful
exit leaves the agent usable. `ExitFailure` covers genuine uncertainty during
cleanup, publication or native settlement. A cold attachment holds on durable
uncertainty.

`SameWrite` leaves the generation unchanged. It can publish, roll back after
reconciliation or fail publication. For an incompatible change, `Reset`
commits invalidation while exclusion continues. `Finish` marks older owners
stale on release. `Hold` covers publication failure after commit. Cancellation
during physical work drains through the same transitions. Lost commit
receipts are represented by unresolved ownership.

## Outstanding work

* `Returned` creates a completion obligation. `Complete` models a save, clear
  or eviction under the locked ownership check. `Retire` cannot drop a due
  outcome during a transient write. Staleness, terminal uncertainty or an
  independent disqualifier such as abort permits retirement without mutation.
  `CompletionKept` checks the outcome at retirement. `Safe` and `Fenced`
  check stale or excluded reads, launches and writes.
* `Post` advances both the durable entry and its index. Value 2 denotes no
  captured snapshot. `WithIndex` restores the captured index on successful
  compensation. The model conservatively holds exclusion until writer exit.
  In production the async DB lock can be released after the last possible
  workspace compensation, before publication. `WinnerKept` compares the
  visible index with the latest committed entry.
* `Drainable` checks an enabled decreasing step at every nonterminal writer
  stage. Without new work, a drain path takes at most seven writer steps,
  then at most one completion and one retirement. This is an existence check.
  It assumes scheduled workers return. Stuttering and unbounded arrivals
  preclude a general liveness claim.

The model abstracts file identity, SQL statements, invocation statuses,
watermarks, process lifetime and the separate unchanged manager audit.
Physical failure and prompt ordering require the corresponding runtime probes.

## Reproduction

Use the [pinned TLC 2.19 jar](../task-lifecycle/README.md#run-tlc) in private
scratch. Run each configuration from this directory with a fresh state path.
Expect a counterexample for every unsafe control.

```sh
for name in current unsafe unsafe-bootstrap unsafe-same unsafe-refusal unsafe-completion unsafe-index
do
  rc=0
  /usr/bin/java -XX:+UseParallelGC -Xmx512m -cp "$TMPDIR/tla2tools.jar" tlc2.TLC -workers 1 -coverage 1 -fp 0 -seed 1 -metadir "$TMPDIR/states-$name" -config "$name.cfg" ProviderResume || rc=$?
  echo "$name $rc"
done
```

| Configuration | Exit | Generated | Distinct | Depth | Observation |
| --- | --- | --- | --- | --- | --- |
| current | 0 | 11162 | 2700 | 21 | All invariants hold |
| unsafe | 12 | 58 | 44 | 4 | Fenced detects retry after failed undo |
| unsafe-bootstrap | 12 | 56 | 44 | 4 | Safe detects release after failed undo |
| unsafe-same | 12 | 206 | 125 | 5 | Safe detects release after failed unchanged publication |
| unsafe-refusal | 12 | 435 | 221 | 6 | CleanRelease detects a hold after proven refusal and publication |
| unsafe-completion | 12 | 1742 | 622 | 8 | CompletionKept detects retirement during unchanged publication |
| unsafe-index | 12 | 213 | 123 | 5 | WinnerKept detects a POST between capture and restoration |

The safe run reached staging denial, publication of the original state,
completion arrival, memory POST and restoration. The controls use the same
transition system and each enables one escape.
