------------------------ MODULE DreamCompletion ------------------------
\* A and B distinguish private batches. One dream submits two fixed KB
\* bodies. Identical retries reuse surviving files. Refusal stutters.
CONSTANT ClearEmpty
VARIABLES phase, request, staged, files, provenance, audits
vars == <<phase, request, staged, files, provenance, audits>>
Batch == {"oak", "pine"}

Init == /\ phase = "running"
        /\ request = "empty"
        /\ staged = "empty"
        /\ files = {} /\ provenance = {} /\ audits = {}

Stage(batch) ==
    /\ phase = "running"
    /\ phase' = "writing"
    /\ request' = batch
    /\ staged' = IF ClearEmpty \/ batch # "empty" THEN batch ELSE staged
    /\ UNCHANGED <<files, provenance, audits>>

Install(entry) ==
    /\ phase = "writing"
    /\ entry \in Batch \ files
    /\ files' = files \cup {entry}
    /\ UNCHANGED <<phase, request, staged, provenance, audits>>

Interrupt ==
    /\ phase = "writing"
    \* Earlier grants survive. An eligible restart fails, a preserved
    \* owner or rolled-back transaction leaves the dream running.
    /\ phase' \in {"running", "failed"}
    /\ UNCHANGED <<request, staged, files, provenance, audits>>

Finish ==
    /\ phase = "writing" /\ files = Batch
    /\ phase' = "completed"
    /\ provenance' = Batch /\ audits' = Batch
    /\ UNCHANGED <<files, request, staged>>

\* Executor failure, timeout or exit without callback competes with Stage.
\* An admitted callback holds the org gate through Finish or Interrupt.
SettleExecutor ==
    /\ phase = "running"
    /\ phase' \in {"failed", "timeout"}
    /\ UNCHANGED <<request, staged, files, provenance, audits>>

Next == (\E batch \in {"empty", "A", "B"} : Stage(batch))
        \/ (\E entry \in Batch : Install(entry)) \/ Interrupt \/ Finish \/ SettleExecutor
Spec == Init /\ [][Next]_vars
SuccessfulBatchOnly == phase = "completed" => staged = request
AtomicPublication == /\ provenance = audits /\ provenance \subseteq files
                     /\ provenance = (IF phase = "completed" THEN Batch ELSE {})
========================================================================
