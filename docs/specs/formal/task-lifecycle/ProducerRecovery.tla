-------------------------- MODULE ProducerRecovery --------------------------
EXTENDS Naturals, FiniteSets
\* 1 and 3 have uncertain ownership, 2 is ordinary, 4 is an open dream.
Sources == {1, 2, 3, 4}
VARIABLES phase, worker, valid, scans, remaining, failed, cancelled, retired, ready,
          blockers, settled
vars == <<phase, worker, valid, scans, remaining, failed, cancelled, retired, ready,
          blockers, settled>>
Preserved == IF blockers = {} THEN {1, 3} ELSE {1, 3, 4}
Init == /\ phase = "new" /\ worker = FALSE /\ valid \in BOOLEAN
        /\ blockers \in SUBSET {"unprovenBoot", "live", "mismatch", "possibleLaunch",
                                "unknown", "deferred", "openPreparation"}
        /\ settled = FALSE
        /\ scans = 0 /\ remaining = Sources /\ failed = {}
        /\ cancelled = FALSE /\ retired = FALSE /\ ready = FALSE
Start == /\ phase = "new" /\ phase' = "validating" /\ worker' = TRUE
         /\ UNCHANGED <<valid, scans, remaining, failed, cancelled, retired, ready, blockers, settled>>
Validate == /\ phase = "validating" /\ scans' = scans + 1
            /\ phase' = IF valid THEN "recovering" ELSE "refused"
            /\ worker' = valid
            /\ UNCHANGED <<valid, remaining, failed, cancelled, retired, ready, blockers, settled>>
Recover == /\ phase = "recovering" /\ remaining # {}
           /\ \E s \in remaining:
                 /\ remaining' = remaining \ {s}
                 /\ failed' = IF s \in Preserved THEN failed ELSE failed \cup {s}
                 /\ settled' = (settled \/ (s = 4 /\ blockers = {}))
           /\ UNCHANGED <<phase, worker, valid, scans, cancelled, retired, ready, blockers>>
Finish == /\ phase = "recovering" /\ remaining = {}
          /\ phase' = "done" /\ worker' = FALSE
          /\ UNCHANGED <<valid, scans, remaining, failed, cancelled, retired, ready, blockers, settled>>
Cancel == /\ worker /\ ~cancelled /\ cancelled' = TRUE
          /\ UNCHANGED <<phase, worker, valid, scans, remaining, failed, retired, ready, blockers, settled>>
Join == /\ phase \in {"done", "refused"} /\ ~worker /\ ~retired
        /\ retired' = TRUE /\ ready' = (valid /\ ~cancelled)
        /\ UNCHANGED <<phase, worker, valid, scans, remaining, failed, cancelled, blockers, settled>>
Next == Start \/ Validate \/ Recover \/ Finish \/ Cancel \/ Join
Spec == Init /\ [][Next]_vars
OneScan == scans <= 1
AtomicDreamSettlement == /\ settled <=> (4 \in failed)
                         /\ settled => (valid /\ blockers = {})
OwnedRowsPreserved == failed \cap Preserved = {}
ExactRecovery == phase = "done" => failed = Sources \ Preserved
InvalidUnchanged == ~valid => failed = {}
JoinedRetirement == retired => ~worker
ReadinessOrdered == ready => (retired /\ valid /\ ~cancelled /\ remaining = {})
=============================================================================
