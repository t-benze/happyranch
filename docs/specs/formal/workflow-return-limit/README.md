# Fresh controls after a refused return

This companion to [WorkflowContinuation](../workflow-continuation/README.md)
refines its Held recovery choice for one positively closed visit. In
`sequential_control.py`, `return_limit_target` identifies the destination
from the original callback. `apply_control_uncommitted` checks it before
accepting a fresh replacement. The model takes authenticated event and edge
facts as inputs. A direct revision hold identifies an exhausted return.
A nested limit decision can also reflect a visit limit. The destination's
used count and cap distinguish the two on a return edge.

CancelOnly checks that a custom return at its cap cannot queue a retry,
rebrief or reassignment. CancelAvailable checks that cancellation stays
possible. OtherRecovery checks that this rule leaves otherwise eligible
controls available for shipped runs and unrelated holds. Authority, CAS,
settlement and other recovery budgets are assumed valid. Receipt replay
stutters. The model makes no claim about SQLite validation or liveness.

## TLC receipt

Use the [pinned jar](../task-lifecycle/README.md#run-tlc) in task scratch.
From this directory run each configuration with a fresh metadir.

```sh
for config in negative-retry current; do
  /usr/bin/java -XX:+UseParallelGC -Xmx512m -cp "$TMPDIR/tla2tools.jar" tlc2.TLC -workers 1 -fp 0 -seed 1 -metadir "$TMPDIR/states-$config" -config "$config.cfg" WorkflowReturnLimit
  echo "$config exit=$?"
done
```

TLC 2.19 (5a47802), OpenJDK 21.0.13.1, one worker, fingerprint 0, seed 1.

| Config | Exit | Generated | Distinct | Depth | Observation |
| --- | ---: | ---: | ---: | ---: | --- |
| current.cfg | 0 | 498 | 252 | 2 | All three invariants hold, queue empty |
| negative-retry.cfg | 12 | 55 | 55 | 2 | CancelOnly violated when retry queued an org return held at cap zero |
