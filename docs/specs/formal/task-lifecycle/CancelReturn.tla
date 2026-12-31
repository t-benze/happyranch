--------------------------- MODULE CancelReturn ---------------------------
EXTENDS Naturals
CONSTANT Fault
VARIABLES wire, prior, kind, same, task, child, stamped, phase, cancel, queue, late,
          posts, completed, wakes
vars == <<wire, prior, kind, same, task, child, stamped, phase, cancel, queue, late,
          posts, completed, wakes>>

Root == kind # "leaf"
Post == IF Root THEN 1 ELSE 0
Wake == IF Root THEN 0 ELSE 1

\* Wire status is independent of the decision. Delegate has a fallback
\* snapshot, but it cannot prove live notification ownership.
Bound == wire = "completed" \/ Fault # "literal"
CanNotify == stamped /\ same /\ Bound /\ Fault # "drop"
             /\ (IF Fault = "prior" THEN posts = 0 ELSE posts = prior)

Init ==
    /\ wire \in {"completed", "done"}
    /\ prior \in {0, 1}
    /\ kind \in {"done", "leaf", "delegate"}
    /\ (prior = 1 => kind = "done" /\ wire = "completed")
    /\ task = IF prior = 1 THEN "escalated" ELSE "active"
    /\ same = TRUE /\ child = "absent" /\ stamped = FALSE
    /\ phase = IF prior = 1 THEN "escalated" ELSE "intake"
    /\ cancel = "ready" /\ queue = "none" /\ late = FALSE
    /\ posts = prior /\ completed = 0 /\ wakes = 0

\* One pending escalation notice. Continue, dequeue and accept the next
\* result on the same ID. Only a newer notice can cover its cancellation.
Continue ==
    /\ phase = "escalated"
    /\ phase' = "intake" /\ task' = "active"
    /\ UNCHANGED <<wire, prior, kind, same, child, stamped, cancel, queue, late, posts, completed, wakes>>

GuardB ==
    /\ phase = "intake"
    /\ phase' = IF stamped THEN "end" ELSE "read"
    /\ posts' = posts + (IF stamped THEN Post ELSE 0)
    /\ UNCHANGED <<wire, prior, kind, same, task, child, stamped, cancel, queue, late, completed, wakes>>

\* Change of session, agent, step or result after Guard B invalidates the old return.
Replace ==
    /\ phase = "read" /\ task = "active" /\ same
    /\ same' = FALSE
    /\ UNCHANGED <<wire, prior, kind, task, child, stamped, phase, cancel, queue, late, posts, completed, wakes>>

\* Commit of the native writer. A failed transaction has no effect.
Write ==
    LET wins == (same /\ task = "active") \/
                (kind # "delegate" /\ (~Bound \/ (Fault = "overwrite" /\ same)))
        parks == wins /\ kind = "delegate"
    IN /\ phase = "read"
       /\ task' = IF parks THEN "parked" ELSE IF wins THEN "done" ELSE task
       /\ child' = IF parks THEN "pending" ELSE child
       /\ phase' = IF parks THEN "publish" ELSE IF wins THEN "success" ELSE "lost"
       /\ UNCHANGED <<wire, prior, kind, same, stamped, cancel, queue, late, posts, completed, wakes>>

\* Assumes the separate cascade writer selects membership and commits atomically.
Cancel ==
    /\ cancel = "ready" /\ phase # "escalated"
    /\ cancel' = CASE task = "done" -> "409"
                     [] task = "parked" -> "parked"
                     [] OTHER -> "live"
    /\ stamped' = (task # "done")
    /\ task' = IF stamped' THEN "cancelled" ELSE task
    /\ child' = IF child = "pending" THEN "cancelled" ELSE child
    /\ UNCHANGED <<wire, prior, kind, same, phase, queue, late, posts, completed, wakes>>

CancelTail ==
    /\ cancel \in {"live", "parked"}
    /\ posts' = posts + (IF cancel = "parked" THEN Post ELSE 0)
    /\ wakes' = wakes + Wake
    /\ cancel' = "end"
    /\ UNCHANGED <<wire, prior, kind, same, task, child, stamped, phase, queue, late, completed>>

ReturnTail ==
    LET success == phase = "success"
        notify == CanNotify \/ Fault = "generic"
    IN /\ phase \in {"lost", "success"}
       /\ posts' = posts + (IF success \/ notify THEN Post ELSE 0)
       /\ completed' = IF success THEN 1 ELSE 0
       /\ wakes' = wakes + (IF success THEN Wake ELSE 0)
       /\ phase' = IF ~success /\ notify /\ Root THEN "repeat" ELSE "end"
       /\ UNCHANGED <<wire, prior, kind, same, task, child, stamped, cancel, queue, late>>

RepeatLate ==
    /\ phase = "repeat"
    /\ phase' = "end"
    /\ posts' = posts + (IF CanNotify \/ Fault = "duplicate" THEN Post ELSE 0)
    /\ UNCHANGED <<wire, prior, kind, same, task, child, stamped, cancel, queue, late, completed, wakes>>

Publish ==
    LET admitted == child = "pending" \/ Fault = "late"
    IN /\ phase = "publish"
       /\ queue' = IF admitted THEN "admitted" ELSE "none"
       /\ late' = (admitted /\ child # "pending")
       /\ phase' = "end"
       /\ UNCHANGED <<wire, prior, kind, same, task, child, stamped, cancel, posts, completed, wakes>>

Drain ==
    /\ queue = "admitted" /\ queue' = "drained"
    /\ UNCHANGED <<wire, prior, kind, same, task, child, stamped, phase, cancel, late, posts, completed, wakes>>

Next == Continue \/ RepeatLate \/ GuardB \/ Replace \/ Write \/ Cancel \/ CancelTail \/ ReturnTail \/ Publish \/ Drain
Spec == Init /\ [][Next]_vars
Terminal == /\ (stamped <=> task = "cancelled")
            /\ (stamped => child # "pending")
            /\ (completed = 1 => task = "done" /\ same)
Admission == ~late
Delivery == /\ posts <= prior + Post /\ wakes <= Wake
            /\ (phase = "end" /\ cancel \in {"end", "409"} =>
                /\ posts = prior + (IF same THEN Post ELSE 0)
                /\ wakes = Wake
                /\ completed = (IF stamped THEN 0 ELSE 1))
=============================================================================
