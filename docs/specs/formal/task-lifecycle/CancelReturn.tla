--------------------------- MODULE CancelReturn ---------------------------
EXTENDS Naturals
CONSTANT Fault
VARIABLES kind, same, task, child, stamped, phase, cancel, queue, late,
          posts, completed, wakes
vars == <<kind, same, task, child, stamped, phase, cancel, queue, late,
          posts, completed, wakes>>

Root == kind # "leaf"
Post == IF Root THEN 1 ELSE 0
Wake == IF Root THEN 0 ELSE 1

Init ==
    /\ kind \in {"done", "leaf", "delegate"}
    /\ same = TRUE /\ task = "active" /\ child = "absent" /\ stamped = FALSE
    /\ phase = "intake" /\ cancel = "ready" /\ queue = "none" /\ late = FALSE
    /\ posts = 0 /\ completed = 0 /\ wakes = 0

GuardB ==
    /\ phase = "intake"
    /\ phase' = IF stamped THEN "end" ELSE "read"
    /\ posts' = posts + (IF stamped THEN Post ELSE 0)
    /\ UNCHANGED <<kind, same, task, child, stamped, cancel, queue, late, completed, wakes>>

\* Change of session, agent, step or result after Guard B invalidates the old return.
Replace ==
    /\ phase = "read" /\ task = "active" /\ same
    /\ same' = FALSE
    /\ UNCHANGED <<kind, task, child, stamped, phase, cancel, queue, late, posts, completed, wakes>>

\* Commit of the native writer. A failed transaction has no effect.
Write ==
    LET wins == same /\ (task = "active" \/ (Fault = "overwrite" /\ kind # "delegate"))
        parks == wins /\ kind = "delegate"
    IN /\ phase = "read"
       /\ task' = IF parks THEN "parked" ELSE IF wins THEN "done" ELSE task
       /\ child' = IF parks THEN "pending" ELSE child
       /\ phase' = IF parks THEN "publish" ELSE IF wins THEN "success" ELSE "lost"
       /\ UNCHANGED <<kind, same, stamped, cancel, queue, late, posts, completed, wakes>>

\* Assumes the separate cascade writer selects membership and commits atomically.
Cancel ==
    /\ cancel = "ready"
    /\ cancel' = CASE task = "done" -> "409"
                     [] task = "parked" -> "parked"
                     [] OTHER -> "live"
    /\ stamped' = (task # "done")
    /\ task' = IF stamped' THEN "cancelled" ELSE task
    /\ child' = IF child = "pending" THEN "cancelled" ELSE child
    /\ UNCHANGED <<kind, same, phase, queue, late, posts, completed, wakes>>

CancelTail ==
    /\ cancel \in {"live", "parked"}
    /\ posts' = posts + (IF cancel = "parked" THEN Post ELSE 0)
    /\ wakes' = wakes + Wake
    /\ cancel' = "end"
    /\ UNCHANGED <<kind, same, task, child, stamped, phase, queue, late, completed>>

ReturnTail ==
    LET success == phase = "success"
        notify == stamped /\ same /\ Fault # "drop"
    IN /\ phase \in {"lost", "success"}
       /\ posts' = posts + (IF success \/ notify \/ Fault = "generic" THEN Post ELSE 0)
       /\ completed' = IF success THEN 1 ELSE 0
       /\ wakes' = wakes + (IF success THEN Wake ELSE 0)
       /\ phase' = "end"
       /\ UNCHANGED <<kind, same, task, child, stamped, cancel, queue, late>>

Publish ==
    LET admitted == child = "pending" \/ Fault = "late"
    IN /\ phase = "publish"
       /\ queue' = IF admitted THEN "admitted" ELSE "none"
       /\ late' = (admitted /\ child # "pending")
       /\ phase' = "end"
       /\ UNCHANGED <<kind, same, task, child, stamped, cancel, posts, completed, wakes>>

Drain ==
    /\ queue = "admitted" /\ queue' = "drained"
    /\ UNCHANGED <<kind, same, task, child, stamped, phase, cancel, late, posts, completed, wakes>>

Next == GuardB \/ Replace \/ Write \/ Cancel \/ CancelTail \/ ReturnTail \/ Publish \/ Drain
Spec == Init /\ [][Next]_vars
Terminal == /\ (stamped <=> task = "cancelled")
            /\ (stamped => child # "pending")
            /\ (completed = 1 => task = "done")
Admission == ~late
Delivery == /\ posts <= Post /\ wakes <= Wake
            /\ (phase = "end" /\ cancel \in {"end", "409"} =>
                /\ posts = (IF same THEN Post ELSE 0)
                /\ wakes = Wake
                /\ completed = (IF stamped THEN 0 ELSE 1))
=============================================================================
