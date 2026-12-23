------------------- MODULE PreparationFenceCancel -------------------
EXTENDS Naturals

\* One unbound queued visit with an unsettled preparation. The event and
\* task stamps share a writer. Only the writer can see its intermediate state.
VARIABLES phase, journal, intent, task, launched, closed, replay
vars == <<phase, journal, intent, task, launched, closed, replay>>

Init == /\ phase = "queued" /\ task = "pending"
        /\ journal \in {"matching-unknown", "missing", "foreign"}
        /\ intent \in {"founder", "other"}
        /\ launched = FALSE /\ closed = FALSE /\ replay = "unread"

Matches == journal = "matching-unknown"
Readable == Matches /\
    (\/ phase = "queued" /\ task = "pending"
     \/ phase \in {"writing", "cancelling"} /\ intent = "founder"
        /\ task \in {"pending", "cancelled"})
Fence == /\ phase = "queued" /\ Readable /\ intent = "founder"
         /\ phase' = "writing"
         /\ UNCHANGED <<task, journal, intent, launched, closed, replay>>
Commit == /\ phase = "writing" /\ Readable
          /\ phase' = "cancelling" /\ task' = "cancelled" /\ replay' = "unread"
          /\ UNCHANGED <<journal, intent, launched, closed>>
Rollback == /\ phase = "writing" /\ phase' = "queued"
            /\ UNCHANGED <<task, journal, intent, launched, closed, replay>>
Restart == /\ phase # "writing"
           /\ replay' = IF Readable THEN "loaded" ELSE "refused"
           /\ UNCHANGED <<phase, task, journal, intent, launched, closed>>
\* Neither reload nor a cancellation stamp supplies positive native proof.
Settle == /\ replay = "loaded" /\ journal = "proven-closed"
          /\ closed' = TRUE
          /\ UNCHANGED <<phase, journal, intent, task, launched, replay>>
Dispatch == /\ replay = "loaded" /\ phase = "queued" /\ journal = "pristine"
            /\ launched' = TRUE
            /\ UNCHANGED <<phase, journal, intent, task, closed, replay>>
Next == Fence \/ Commit \/ Rollback \/ Restart \/ Settle \/ Dispatch
Spec == Init /\ [][Next]_vars

CancellationSafe == (task = "cancelled") <=> (phase = "cancelling")
OriginalRetained == phase # "queued" => (Matches /\ intent = "founder" /\ Readable)
ReplaySafe == replay = "loaded" => Readable
NoNewExecutionOrClosure == ~launched /\ ~closed
=====================================================================
