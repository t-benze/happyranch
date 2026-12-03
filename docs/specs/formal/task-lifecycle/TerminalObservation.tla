------------------------ MODULE TerminalObservation ------------------------
EXTENDS Naturals
CONSTANT Buggy
VARIABLES safe, encoded, success, retryable, phase, observation, settled,
          removed, positive, retried
vars == <<safe, encoded, success, retryable, phase, observation, settled,
          removed, positive, retried>>

Init == /\ safe \in BOOLEAN /\ encoded \in BOOLEAN
        /\ success \in BOOLEAN /\ retryable \in BOOLEAN
        /\ phase = "finished" /\ observation = "previous-attempt"
        /\ settled = FALSE /\ removed = FALSE
        /\ positive = FALSE /\ retried = FALSE

\* Host terminal clears any previous attempt before fallible encoding. Its
\* actual receipt settles independently; Buggy captures main's early throw.
HostTerminal == /\ phase = "finished"
                /\ observation' = IF encoded THEN "current" ELSE "none"
                /\ settled' = IF Buggy /\ ~encoded THEN FALSE ELSE safe
                /\ phase' = "terminal"
                /\ UNCHANGED <<safe, encoded, success, retryable, removed, positive, retried>>

\* Abstract original close/release and source/visit proof. All other existing
\* outer safety gates are assumed satisfied, isolating the encoding boundary.
Close == /\ phase = "terminal"
         /\ removed' = settled
         /\ positive' = (settled /\ encoded /\ success /\ ~retryable)
         /\ retried' = (settled /\ retryable)
         /\ phase' = "closed"
         /\ UNCHANGED <<safe, encoded, success, retryable, observation, settled>>

Next == HostTerminal \/ Close
Spec == Init /\ [][Next]_vars
NoFalseProof == positive => (safe /\ encoded /\ success /\ removed /\ observation = "current")
NoStaleObservation == phase # "finished" /\ ~encoded => observation = "none"
SettlementIndependent == phase \in {"terminal", "closed"} => settled = safe
UnsafeRetained == ~safe => ~removed /\ ~positive
RetryIndependent == phase = "closed" /\ safe /\ retryable => retried
=============================================================================
