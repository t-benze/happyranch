------------------------ MODULE TerminalSourceLayout ------------------------
EXTENDS Naturals, TLC
CONSTANTS TargetF, TypedExhaustion
VARIABLES layout, membership, taskSame, foreignChild, proofAvailable,
          run, carrier, events, sourceUnknown, proof, cause
vars == <<layout, membership, taskSame, foreignChild, proofAvailable,
          run, carrier, events, sourceUnknown, proof, cause>>
Init == /\ layout \in {"F+Coding", "J", "other"}
        /\ membership \in BOOLEAN /\ taskSame \in BOOLEAN
        /\ foreignChild \in BOOLEAN /\ proofAvailable \in BOOLEAN
        /\ run = "Held" /\ carrier = "pending" /\ events = 0
        /\ sourceUnknown = TRUE /\ proof = proofAvailable /\ cause = "none"
Targeted == layout = "J" \/ (TargetF /\ layout = "F+Coding")
Valid == membership /\ taskSame /\ ~foreignChild /\ proofAvailable

auditFits == FALSE \* unrelated historical starts exhaust the original allowance
Tick == /\ run = "Held"
        /\ IF Targeted /\ Valid
              THEN /\ run' = "finished-cancelled" /\ carrier' = "cancelled"
                   /\ events' = 1 /\ cause' = "none"
              ELSE /\ UNCHANGED <<run, carrier, events>>
                   /\ cause' = IF ~Targeted /\ ~auditFits
                                  THEN IF TypedExhaustion THEN "call_budget_exhausted" ELSE "unclassified"
                                  ELSE "refused"
        /\ UNCHANGED <<layout, membership, taskSame, foreignChild,
                       proofAvailable, sourceUnknown, proof>>
Replay == /\ run = "finished-cancelled" /\ UNCHANGED vars
Spec == Init /\ [][Tick \/ Replay]_vars /\ WF_vars(Tick)

AtomicClosure == (run = "finished-cancelled") <=> (carrier = "cancelled" /\ events = 1)
FailClosed == run = "finished-cancelled" => Valid /\ Targeted
UnknownRetained == sourceUnknown
NoRebuiltProof == proof = proofAvailable
OneEvent == events \in {0, 1}
TypedRefusal == cause # "unclassified"
ClosesSupported == (layout \in {"F+Coding", "J"} /\ Valid) ~> (run = "finished-cancelled")
=============================================================================
