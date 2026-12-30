--------------------------- MODULE CodingStartup ---------------------------
EXTENDS Naturals
VARIABLES phase, certified, attempted, elapsed, event, invalid, firstRead
vars == <<phase, certified, attempted, elapsed, event, invalid, firstRead>>
\* Native interrupts attributed to the active SQL meter after rollback.
Deadlines == {"predicateDeadline", "candidateDeadline", "inventoryDeadline"}
Refusals == {"invalid", "sqlLimit", "unattributed", "ineligible"}
Init == /\ phase = "loading" /\ certified = FALSE /\ attempted = FALSE
        /\ firstRead \in {"valid"} \cup Deadlines \cup Refusals
        /\ elapsed = 0 /\ event = "none" /\ invalid = FALSE
InitialRead == /\ phase = "loading"
               /\ certified' = (firstRead = "valid")
               /\ phase' = CASE firstRead = "valid" -> "ready"
                              [] firstRead \in Deadlines -> "recheck"
                              [] OTHER -> "held"
               /\ UNCHANGED <<attempted, elapsed, event, invalid>>
\* Fresh structural comparison and attachment resolution must both succeed.
Recheck == /\ phase = "recheck"
           /\ phase' \in {"degraded", "held"}
           /\ event' = IF phase' = "degraded" THEN "pending" ELSE "recheckFailed"
           /\ UNCHANGED <<certified, attempted, elapsed, invalid>>
Tick == /\ phase = "degraded" /\ ~attempted /\ elapsed < 60
        /\ elapsed' = elapsed + 1
        /\ UNCHANGED <<phase, certified, attempted, event, invalid>>
Validated == /\ phase = "degraded" /\ ~attempted /\ elapsed < 60
             /\ phase' = "ready" /\ certified' = TRUE /\ attempted' = TRUE
             /\ event' = "validated" /\ UNCHANGED <<elapsed, invalid>>
Invalid == /\ phase = "degraded" /\ ~attempted /\ elapsed < 60
           /\ phase' = "held" /\ invalid' = TRUE /\ attempted' = TRUE /\ event' = "invalid"
           /\ UNCHANGED <<certified, elapsed>>
Exhausted == /\ phase = "degraded" /\ ~attempted /\ attempted' = TRUE
             /\ event' = "exhausted" /\ UNCHANGED <<phase, certified, elapsed, invalid>>
Next == /\ UNCHANGED firstRead
        /\ (InitialRead \/ Recheck \/ Tick \/ Validated \/ Invalid \/ Exhausted)
Spec == Init /\ [][Next]_vars
ReadyCertified == phase = "ready" => certified
InvalidHeld == invalid => phase = "held"
NoSilentExhaustion ==
    /\ (event = "exhausted") => (phase = "degraded" /\ ~certified)
    /\ phase \in {"recheck", "degraded"} => (firstRead \in Deadlines /\ ~certified)
    /\ (firstRead \in Deadlines /\ phase = "held") => event \in {"recheckFailed", "invalid"}
    /\ firstRead \in Refusals => phase \in {"loading", "held"}
BoundedBackground == elapsed <= 60
NoRetry == attempted => event \in {"validated", "invalid", "exhausted"}
=============================================================================
