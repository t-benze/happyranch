-------------------------- MODULE RetainedJobStop --------------------------
EXTENDS Integers, Sequences, TLC
CONSTANT Recheck
VARIABLES boot, phase, live, registered, source, revision, witness,
          row, proof, audits, winner, committedProof, commitIdentity
vars == <<boot, phase, live, registered, source, revision, witness,
          row, proof, audits, winner, committedProof, commitIdentity>>

\* S is already allocated in boot 0. Native W is allocated later, possibly
\* before launch. No continuation can launch this running row after reboot.
Init == /\ boot = 0 /\ phase = "beforeLaunch" /\ live = FALSE
        /\ registered = TRUE /\ source \in {"absent", "recorded", "unsafe"}
        /\ revision = 0 /\ witness = -1 /\ row = "running"
        /\ proof = <<>> /\ audits = 0 /\ winner = "none"
        /\ committedProof = <<>> /\ commitIdentity = <<>>

Identity == IF source = "recorded" THEN <<source, revision, boot, registered>>
            ELSE <<source, revision, witness, boot, registered>>
Accepts == \/ /\ source = "absent" /\ witness >= 0 /\ witness < boot
           \/ /\ source = "recorded" /\ phase = "dead"

Launch == /\ phase = "beforeLaunch" /\ boot = 0
          /\ phase' = "launched" /\ live' = TRUE
          /\ UNCHANGED <<boot, registered, source, revision, witness, row,
                         proof, audits, winner, committedProof, commitIdentity>>
Witness == /\ witness = -1 /\ witness' = boot
           /\ UNCHANGED <<boot, phase, live, registered, source, revision, row,
                          proof, audits, winner, committedProof, commitIdentity>>
LoseOwner == /\ phase = "launched" /\ registered
             /\ registered' = FALSE
             /\ UNCHANGED <<boot, phase, live, source, revision, witness, row,
                            proof, audits, winner, committedProof, commitIdentity>>
Reboot == /\ boot < 2 /\ boot' = boot + 1
          /\ phase' = "dead" /\ live' = FALSE /\ registered' = FALSE
          /\ UNCHANGED <<source, revision, witness, row, proof, audits, winner,
                         committedProof, commitIdentity>>
Reap == /\ phase = "launched" /\ phase' = "dead" /\ live' = FALSE
        /\ UNCHANGED <<boot, registered, source, revision, witness, row, proof,
                       audits, winner, committedProof, commitIdentity>>
Observe == /\ row = "running" /\ ~registered /\ Accepts /\ proof = <<>>
           /\ proof' = Identity
           /\ UNCHANGED <<boot, phase, live, registered, source, revision,
                          witness, row, audits, winner, committedProof, commitIdentity>>
ChangeSource == /\ proof # <<>> /\ revision = 0
                /\ source' \in {"recorded", "unsafe"} /\ revision' = 1
                /\ UNCHANGED <<boot, phase, live, registered, witness, row,
                               proof, audits, winner, committedProof, commitIdentity>>
Register == /\ proof # <<>> /\ ~registered /\ registered' = TRUE
            /\ UNCHANGED <<boot, phase, live, source, revision, witness, row,
                           proof, audits, winner, committedProof, commitIdentity>>
\* Refused proofs/audit-insert rollback stutter. CAS+audit is one transaction.
Stop == /\ row = "running" /\ proof # <<>>
        /\ (~Recheck \/ (~registered /\ Accepts /\ Identity = proof))
        /\ row' = "failed" /\ audits' = audits + 1 /\ winner' = "stop"
        /\ committedProof' = proof /\ commitIdentity' = Identity
        /\ UNCHANGED <<boot, phase, live, registered, source, revision, witness, proof>>
Finalize == /\ row = "running" /\ phase = "dead"
            /\ row' = "completed" /\ audits' = audits + 1 /\ winner' = "finalizer"
            /\ UNCHANGED <<boot, phase, live, registered, source, revision,
                           witness, proof, committedProof, commitIdentity>>
Next == Launch \/ Witness \/ LoseOwner \/ Reboot \/ Reap \/ Observe
        \/ ChangeSource \/ Register \/ Stop \/ Finalize
Spec == Init /\ [][Next]_vars
NoLiveSettlement == winner = "stop" => ~live
SingleAtomicAudit == /\ audits \in 0..1 /\ ((row = "running") <=> (audits = 0))
WinnerPreserved == (winner = "finalizer") => row = "completed"
SameProofAtCommit == winner = "stop" => committedProof = commitIdentity
OwnerAbsentAtCommit == winner = "stop" => commitIdentity[Len(commitIdentity)] = FALSE
=============================================================================
