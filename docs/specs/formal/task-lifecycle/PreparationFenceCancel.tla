------------------- MODULE PreparationFenceCancel -------------------
\* One active, unbound visit with a recorded unresolved preparation.
VARIABLES phase, task, stamp, origin, journal, fault, replay, dispatch, settle
stored == <<task, stamp, origin, journal>>
outcomes == <<replay, dispatch, settle>>
vars == <<phase, stored, fault, outcomes>>
Unread == replay = "unread" /\ dispatch = "untried" /\ settle = "untried"
ResetReads == replay' = "unread" /\ dispatch' = "untried" /\ settle' = "untried"
Pending == task = "pending" /\ stamp = "absent"
Stamped == task = "cancelled" /\ stamp = "utc"

Init == /\ phase = "queued" /\ Pending /\ journal = "matching-unknown"
        /\ origin = "none" /\ fault = "none" /\ Unread

Fence == /\ phase = "queued" /\ Pending /\ journal = "matching-unknown"
         /\ phase' = "writing" /\ origin' = "founder" /\ ResetReads
         /\ UNCHANGED <<task, stamp, journal, fault>>
Commit == /\ phase = "writing" /\ Pending /\ origin = "founder"
          /\ phase' = "cancelling" /\ task' = "cancelled" /\ stamp' = "utc"
          /\ UNCHANGED <<origin, journal, fault, outcomes>>
Rollback == /\ phase = "writing" /\ phase' = "queued" /\ origin' = "none"
            /\ UNCHANGED <<task, stamp, journal, fault, outcomes>>

\* Separate storage inputs after a valid commit, never writer transitions.
Damage == /\ phase = "cancelling" /\ fault = "none"
          /\ fault' \in {"D1", "D2", "missing-stamp", "wrong-origin", "missing", "foreign"}
          /\ task' = IF fault' = "D1" THEN "pending" ELSE task
          /\ stamp' = CASE fault' \in {"D1", "missing-stamp"} -> "absent"
                         [] fault' = "D2" -> "invalid"
                         [] OTHER -> stamp
          /\ origin' = IF fault' = "wrong-origin" THEN "source-terminal" ELSE origin
          /\ journal' = IF fault' \in {"missing", "foreign"} THEN fault' ELSE journal
          /\ ResetReads /\ UNCHANGED phase

Readable == journal = "matching-unknown" /\
    (\/ phase = "queued" /\ Pending
     \/ phase = "cancelling" /\ origin = "founder" /\ Stamped)
Restart == /\ phase # "writing" /\ replay = "unread"
           /\ replay' = IF Readable THEN "loaded" ELSE "refused"
           /\ UNCHANGED <<phase, stored, fault, dispatch, settle>>
TryDispatch == /\ replay = "loaded" /\ dispatch = "untried"
               /\ dispatch' = IF phase = "queued" /\ journal = "pristine" THEN "launched" ELSE "denied"
               /\ UNCHANGED <<phase, stored, fault, replay, settle>>
TrySettle == /\ replay = "loaded" /\ settle = "untried"
             /\ settle' = IF journal = "proven-closed" THEN "closed" ELSE "denied"
             /\ UNCHANGED <<phase, stored, fault, replay, dispatch>>
Done == /\ (replay = "refused" \/ (dispatch = "denied" /\ settle = "denied"))
        /\ UNCHANGED vars

Next == Fence \/ Commit \/ Rollback \/ Damage \/ Restart \/ TryDispatch \/ TrySettle \/ Done
Spec == Init /\ [][Next]_vars

WriterAtomic == fault = "none" =>
    (/\ journal = "matching-unknown"
     /\ (IF phase = "cancelling" THEN Stamped ELSE Pending)
     /\ origin = (IF phase = "queued" THEN "none" ELSE "founder"))
HealthyLoads == fault = "none" /\ replay # "unread" => replay = "loaded"
DamageRefused == fault # "none" /\ replay # "unread" => replay = "refused"
NoNewExecutionOrClosure == dispatch # "launched" /\ settle # "closed"
=====================================================================
