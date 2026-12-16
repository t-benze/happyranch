------------------------ MODULE DreamCompletion ------------------------
\* One running dream under the writer lock. A and B distinguish batches.
\* Empty covers both omission and []. Preflight refusal stutters. No
\* cross-store rollback, crash recovery or owner decisions are modeled.
CONSTANT ClearEmpty
VARIABLES phase, request, staged
vars == <<phase, request, staged>>

Init == /\ phase = "running"
        /\ request = "empty"
        /\ staged = "empty"

Stage(batch) ==
    /\ phase = "running"
    /\ phase' = "writing"
    /\ request' = batch
    /\ staged' = IF ClearEmpty \/ batch # "empty" THEN batch ELSE staged

Finish ==
    /\ phase = "writing"
    \* Transcript failure leaves the stage invisible and permits resubmission.
    /\ phase' \in {"running", "completed"}
    /\ UNCHANGED <<request, staged>>

Next == (\E batch \in {"empty", "A", "B"} : Stage(batch)) \/ Finish
Spec == Init /\ [][Next]_vars
SuccessfulBatchOnly == phase = "completed" => staged = request
========================================================================
