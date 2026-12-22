--------------------------- MODULE PreparedChild ---------------------------
(*
  A task's Git child has an outstanding cleanup record. The native sample on
  disk is quiet, which cannot authorize retirement after reconstruction.
  Conditions may deteriorate between publication and final readback.
*)
VARIABLES phase, receipt, evidence, check, generation, otherHold, queue, fence, visit
vars == <<phase, receipt, evidence, check, generation, otherHold, queue, fence, visit>>

Receipts == {"prior", "ownSweep", "missing", "duplicate", "late"}
Matches == {"exact", "sameStepFailedJobWait"}
Evidence == Matches \cup {"launchConflict", "wrongChild", "journalPresent",
             "historyOverflow", "noExclusion", "changedTask"}

Init == /\ phase = "starting"
        /\ fence \in {"none", "unsettledExact", "unsettledConflict"}
        /\ visit = "queued"
        /\ receipt \in Receipts
        /\ evidence \in Evidence
        /\ check = "persisted"
        /\ generation = "original"
        /\ otherHold \in BOOLEAN
        /\ queue = "waiting"

ReceiptOK == receipt \in {"prior", "ownSweep"} /\ evidence \in Matches
Proven == ReceiptOK /\ check = "fresh"

Boot == /\ phase = "starting"
        /\ phase' = IF fence = "unsettledConflict" THEN "orgHeld" ELSE "pending"
        /\ visit' = IF fence = "none" THEN "queued" ELSE "fenced"
        /\ UNCHANGED <<receipt, evidence, check, generation, otherHold, queue, fence>>
Dispatch == /\ phase = "retired" /\ generation = "original" /\ ~otherHold
            /\ visit = "queued" /\ visit' = "started"
            /\ UNCHANGED <<phase, receipt, evidence, check, generation, otherHold, queue, fence>>
Observe == /\ phase = "pending" /\ check = "persisted"
           /\ check' \in {"unavailable", "fresh"}
           /\ UNCHANGED <<phase, receipt, evidence, generation, otherHold, queue, fence, visit>>
Publish == /\ phase = "pending" /\ Proven
           /\ phase' = "retiring"
           /\ UNCHANGED <<check, receipt, evidence, generation, otherHold, queue, fence, visit>>
Change == /\ phase = "retiring" /\ Proven /\ generation = "original"
          /\ \/ /\ evidence' \in Evidence \ Matches
                /\ UNCHANGED generation
             \/ /\ generation' = "newer"
                /\ UNCHANGED evidence
          /\ UNCHANGED <<phase, check, receipt, otherHold, queue, fence, visit>>
Retire == /\ phase = "retiring" /\ Proven
          /\ phase' = "retired"
          /\ UNCHANGED <<check, receipt, evidence, generation, otherHold, queue, fence, visit>>
Admit == /\ phase = "retired" /\ generation = "original" /\ ~otherHold
         /\ queue = "waiting" /\ queue' = "admitted"
         /\ UNCHANGED <<phase, receipt, evidence, check, generation, otherHold, fence, visit>>

Next == Boot \/ Dispatch \/ Observe \/ Publish \/ Change \/ Retire \/ Admit
Spec == Init /\ [][Next]_vars /\ WF_vars(Boot) /\ WF_vars(Observe) /\ WF_vars(Publish)
             /\ WF_vars(Retire) /\ WF_vars(Admit)
SafeRetirement == phase = "retired" => Proven
FencePreserved == /\ (fence # "none" => visit # "started")
                  /\ (fence = "unsettledConflict" => phase \in {"starting", "orgHeld"})
OnlyOwnCause == queue = "admitted" =>
                (phase = "retired" /\ generation = "original" /\ ~otherHold)
StableProgress == (<>[](Proven /\ generation = "original" /\ ~otherHold))
                   => <>(queue = "admitted")
=============================================================================
