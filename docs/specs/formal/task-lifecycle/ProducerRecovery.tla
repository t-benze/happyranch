-------------------------- MODULE ProducerRecovery --------------------------
EXTENDS Naturals, FiniteSets
Sources == {1, 2, 3}
Preserved == {1, 3}
VARIABLES phase, worker, valid, scans, remaining, failed, cancelled, retired, ready
vars == <<phase, worker, valid, scans, remaining, failed, cancelled, retired, ready>>
Init == /\ phase = "new" /\ worker = FALSE /\ valid \in BOOLEAN
        /\ scans = 0 /\ remaining = Sources /\ failed = {}
        /\ cancelled = FALSE /\ retired = FALSE /\ ready = FALSE
Start == /\ phase = "new" /\ phase' = "validating" /\ worker' = TRUE
         /\ UNCHANGED <<valid, scans, remaining, failed, cancelled, retired, ready>>
Validate == /\ phase = "validating" /\ scans' = scans + 1
            /\ phase' = IF valid THEN "recovering" ELSE "refused"
            /\ worker' = valid
            /\ UNCHANGED <<valid, remaining, failed, cancelled, retired, ready>>
Recover == /\ phase = "recovering" /\ remaining # {}
           /\ \E s \in remaining:
                 /\ remaining' = remaining \ {s}
                 /\ failed' = IF s \in Preserved THEN failed ELSE failed \cup {s}
           /\ UNCHANGED <<phase, worker, valid, scans, cancelled, retired, ready>>
Finish == /\ phase = "recovering" /\ remaining = {}
          /\ phase' = "done" /\ worker' = FALSE
          /\ UNCHANGED <<valid, scans, remaining, failed, cancelled, retired, ready>>
Cancel == /\ worker /\ ~cancelled /\ cancelled' = TRUE
          /\ UNCHANGED <<phase, worker, valid, scans, remaining, failed, retired, ready>>
Join == /\ phase \in {"done", "refused"} /\ ~worker /\ ~retired
        /\ retired' = TRUE /\ ready' = (valid /\ ~cancelled)
        /\ UNCHANGED <<phase, worker, valid, scans, remaining, failed, cancelled>>
Next == Start \/ Validate \/ Recover \/ Finish \/ Cancel \/ Join
Spec == Init /\ [][Next]_vars
OneScan == scans <= 1
OwnedRowsPreserved == failed \cap Preserved = {}
ExactRecovery == phase = "done" => failed = Sources \ Preserved
InvalidUnchanged == ~valid => failed = {}
JoinedRetirement == retired => ~worker
ReadinessOrdered == ready => (retired /\ valid /\ ~cancelled /\ remaining = {})
=============================================================================
