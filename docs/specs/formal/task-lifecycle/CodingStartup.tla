--------------------------- MODULE CodingStartup ---------------------------
EXTENDS Naturals
VARIABLES phase, certified, attempted, elapsed, event, invalid
vars == <<phase, certified, attempted, elapsed, event, invalid>>
Init == /\ phase = "loading" /\ certified = FALSE /\ attempted = FALSE
        /\ elapsed = 0 /\ event = "none" /\ invalid = FALSE
InitialValid == /\ phase = "loading" /\ phase' = "ready" /\ certified' = TRUE
                /\ UNCHANGED <<attempted, elapsed, event, invalid>>
DeadlineInterrupt == /\ phase = "loading" /\ phase' = "degraded"
                     /\ event' = "pending"
                     /\ UNCHANGED <<certified, attempted, elapsed, invalid>>
OtherRefusal == /\ phase = "loading" /\ phase' = "held"
                /\ UNCHANGED <<certified, attempted, elapsed, event, invalid>>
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
Next == InitialValid \/ DeadlineInterrupt \/ OtherRefusal \/ Tick \/ Validated \/ Invalid \/ Exhausted
Spec == Init /\ [][Next]_vars
ReadyCertified == phase = "ready" => certified
InvalidHeld == invalid => phase = "held"
NoSilentExhaustion == (event = "exhausted") => (phase = "degraded" /\ ~certified)
BoundedBackground == elapsed <= 60
NoRetry == attempted => event \in {"validated", "invalid", "exhausted"}
=============================================================================
