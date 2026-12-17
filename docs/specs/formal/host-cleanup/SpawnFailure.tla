------------------------- MODULE SpawnFailure -------------------------
EXTENDS Naturals, Sequences

\* One reserved record. eligible abstracts the exact terminal invocation,
\* unbound last attempt, closed preparations and sole launch_uncertain cause.
VARIABLES eligible, custody, samples, history, audited, retired
vars == <<eligible, custody, samples, history, audited, retired>>
Init == /\ eligible \in BOOLEAN
        /\ custody \in {"live", "returned", "missing"}
        /\ samples = 0 /\ history = <<>> /\ audited = FALSE /\ retired = FALSE

Sample(good) ==
    /\ ~retired
    /\ samples' = IF good THEN IF samples < 3 THEN samples + 1 ELSE 3 ELSE 0
    /\ history' = Append(IF Len(history) = 3 THEN Tail(history) ELSE history, good)
    /\ UNCHANGED <<eligible, custody, audited, retired>>

Restart ==
    /\ ~retired /\ custody' \in {"excluded", "missing"}
    /\ samples' = 0 /\ history' = <<>>
    /\ UNCHANGED <<eligible, audited, retired>>

Return ==
    /\ ~retired /\ custody = "live" /\ custody' = "returned"
    /\ UNCHANGED <<eligible, samples, history, audited, retired>>

Publish ==
    /\ ~retired /\ eligible /\ custody \in {"returned", "excluded"} /\ samples = 3
    /\ audited' = TRUE /\ retired' = audited
    /\ UNCHANGED <<eligible, custody, samples, history>>

Next == Sample(TRUE) \/ Sample(FALSE) \/ Restart \/ Return \/ Publish
Spec == Init /\ [][Next]_vars
Safe == retired => (eligible /\ audited /\ custody \notin {"live", "missing"}
                    /\ history = <<TRUE, TRUE, TRUE>>)
=======================================================================
