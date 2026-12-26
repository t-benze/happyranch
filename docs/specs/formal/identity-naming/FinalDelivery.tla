--------------------------- MODULE FinalDelivery ---------------------------
EXTENDS Naturals

\* One CLI action. Only Ready has an original send ID for reconciliation.
VARIABLES kind, phase, sends, evidence
vars == <<kind, phase, sends, evidence>>

Init == /\ kind \in {"Ready", "Shared", "Direct"}
        /\ phase = "prepare"
        /\ sends = 0
        /\ evidence = "none"

Prepare == /\ phase = "prepare"
           /\ phase' \in CASE kind = "Ready" -> {"final", "retainReady"}
                            [] kind = "Shared" -> {"final", "uploadRefused"}
                            [] OTHER -> {"final"}
           /\ UNCHANGED <<kind, sends, evidence>>

Submit == /\ phase = "final"
          /\ sends' = sends + 1
          /\ phase' \in {"ack", "busy", "ambiguous"}
          /\ UNCHANGED <<kind, evidence>>

Check == /\ phase = "ambiguous"
         /\ kind = "Ready"
         /\ evidence' \in {"matchingCommit", "matchingFailure", "wrongID",
                            "nonterminal", "unavailable"}
         /\ phase' = CASE evidence' = "matchingCommit" -> "confirmed"
                       [] evidence' = "matchingFailure" -> "failed"
                       [] OTHER -> "unknown"
         /\ UNCHANGED <<kind, sends>>

Spec == Init /\ [][Prepare \/ Submit \/ Check]_vars
OneFinal == sends <= 1
NoEarlySend == phase \in {"retainReady", "uploadRefused"} => sends = 0
NoFalseSettlement ==
    /\ (phase = "confirmed" => evidence = "matchingCommit")
    /\ (phase = "failed" => evidence = "matchingFailure")
    /\ (evidence \in {"wrongID", "nonterminal", "unavailable"} => phase = "unknown")
=============================================================================
