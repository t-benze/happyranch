------------------------ MODULE TerminalObservation ------------------------
EXTENDS Naturals
CONSTANTS Buggy, RequireEncodedProof
VARIABLES safe, encoded, success, retryable, phase, observation, capture, settled,
          removed, positive, retried
vars == <<safe, encoded, success, retryable, phase, observation, capture, settled,
          removed, positive, retried>>

Init == /\ safe \in BOOLEAN /\ encoded \in BOOLEAN
        /\ success \in BOOLEAN /\ retryable \in BOOLEAN
        /\ phase = "finished" /\ observation = "previous-attempt"
        /\ capture = "previous-attempt"
        /\ settled = FALSE /\ removed = FALSE
        /\ positive = FALSE /\ retried = FALSE

\* Host terminal clears any previous attempt before fallible encoding. Its
\* small receipt capture precedes encoding. Buggy retains the early-throw bug.
HostTerminal == /\ phase = "finished"
                /\ observation' = IF encoded THEN "current" ELSE "none"
                /\ capture' = IF safe THEN "current" ELSE "none"
                /\ settled' = IF Buggy /\ ~encoded THEN FALSE ELSE safe
                /\ phase' = "terminal"
                /\ UNCHANGED <<safe, encoded, success, retryable, removed, positive, retried>>

\* Abstract original close/release and source/visit proof. All other existing
\* outer safety gates are assumed satisfied, isolating the encoding boundary.
Close == /\ phase = "terminal"
         /\ removed' = settled
         /\ positive' = (settled /\ capture = "current" /\ success /\ ~retryable
                          /\ (IF RequireEncodedProof THEN encoded ELSE TRUE))
         /\ retried' = (settled /\ retryable)
         /\ phase' = "closed"
         /\ UNCHANGED <<safe, encoded, success, retryable, observation, capture, settled>>

Next == HostTerminal \/ Close
Spec == Init /\ [][Next]_vars
NoFalseProof == positive => (safe /\ success /\ removed /\ capture = "current")
NoStaleObservation == phase # "finished" /\ ~encoded => observation = "none"
NoStaleCapture == phase # "finished" /\ ~safe => capture = "none"
ProofIndependent == phase = "closed" /\ safe /\ success /\ ~retryable => positive
SettlementIndependent == phase \in {"terminal", "closed"} => settled = safe
UnsafeRetained == ~safe => ~removed /\ ~positive
RetryIndependent == phase = "closed" /\ safe /\ retryable => retried
=============================================================================
