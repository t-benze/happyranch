------------------------- MODULE SpawnFailure -------------------------
EXTENDS Naturals, Sequences

\* One reserved record. eligible abstracts the exact terminal invocation,
\* unbound last attempt, closed preparations and sole launch_uncertain cause.
VARIABLES eligible, custody, samples, history, audited, retired,
          prior, finalLaunched, controlLaunched
attempts == <<prior, finalLaunched, controlLaunched>>
vars == <<eligible, custody, samples, history, audited, retired, attempts>>
Init == /\ eligible \in BOOLEAN
        /\ prior \in {"none", "clean", "uncertain"}
        /\ controlLaunched = (prior # "none")
        /\ finalLaunched = FALSE /\ custody = "committing"
        /\ samples = 0 /\ history = <<>> /\ audited = FALSE /\ retired = FALSE

\* Collapse commitment and any on_started notification into one step.
CommitFinal ==
    /\ custody = "committing" /\ custody' = "live"
    /\ finalLaunched' \in BOOLEAN
    /\ controlLaunched' = (finalLaunched' \/ (controlLaunched /\ prior # "clean"))
    /\ UNCHANGED <<prior, eligible, samples, history, audited, retired>>

Sample(good) ==
    /\ ~retired /\ custody # "committing"
    /\ samples' = IF good THEN IF samples < 3 THEN samples + 1 ELSE 3 ELSE 0
    /\ history' = Append(IF Len(history) = 3 THEN Tail(history) ELSE history, good)
    /\ UNCHANGED <<eligible, custody, audited, retired, attempts>>

Restart ==
    /\ ~retired /\ custody # "committing" /\ custody' \in {"excluded", "missing"}
    /\ samples' = 0 /\ history' = <<>>
    /\ UNCHANGED <<eligible, audited, retired, attempts>>

Return ==
    /\ ~retired /\ custody = "live" /\ custody' = "returned"
    /\ UNCHANGED <<eligible, samples, history, audited, retired, attempts>>

Publish ==
    /\ ~retired /\ eligible /\ custody \in {"returned", "excluded"} /\ samples = 3
    /\ prior # "uncertain" /\ ~finalLaunched
    /\ (custody = "returned" => ~controlLaunched)
    /\ audited' = TRUE /\ retired' = audited
    /\ UNCHANGED <<eligible, custody, samples, history, attempts>>

Next == CommitFinal \/ Sample(TRUE) \/ Sample(FALSE) \/ Restart \/ Return \/ Publish
Spec == Init /\ [][Next]_vars
Safe == retired => (eligible /\ audited /\ custody \in {"returned", "excluded"}
                    /\ prior # "uncertain" /\ ~finalLaunched
                    /\ history = <<TRUE, TRUE, TRUE>>)
RetryReady == (eligible /\ ~retired /\ prior = "clean" /\ ~finalLaunched
               /\ custody = "returned" /\ history = <<TRUE, TRUE, TRUE>>)
              => ENABLED Publish
=======================================================================
