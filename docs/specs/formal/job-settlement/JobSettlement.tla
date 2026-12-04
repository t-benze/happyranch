-------------------------- MODULE JobSettlement --------------------------
EXTENDS Integers, TLC
CONSTANT Rediscovery
VARIABLES row, audits, winner, registered, valid, revision, proof, committed,
          source, occupied, held, owner, secondDone, hint, queued, sessions,
          lost, unknownEvidence, commitIdentity, pauseUsed, registrationUsed
vars == <<row, audits, winner, registered, valid, revision, proof, committed,
          source, occupied, held, owner, secondDone, hint, queued, sessions,
          lost, unknownEvidence, commitIdentity, pauseUsed, registrationUsed>>
Init == /\ row = "running" /\ audits = 0 /\ winner = "none"
        /\ registered \in BOOLEAN /\ valid \in BOOLEAN /\ revision = 0
        /\ proof = -1 /\ committed = -1
        /\ source \in {"sameBoot", "priorBoot"} /\ occupied \in BOOLEAN
        /\ held \in BOOLEAN /\ owner \in {"live", "terminal", "cancelled"}
        /\ secondDone \in BOOLEAN /\ hint = FALSE /\ queued = FALSE
        /\ sessions = 0 /\ lost = FALSE /\ unknownEvidence = TRUE /\ commitIdentity = <<>> /\ pauseUsed = FALSE /\ registrationUsed = FALSE
ProofReady == valid /\ ~registered
SafeProof == ProofReady /\ (source = "priorBoot" \/ ~occupied)
Observe == /\ row = "running" /\ ProofReady /\ proof # revision
           /\ proof' = revision
           /\ UNCHANGED <<row, audits, winner, registered, valid, revision, committed,
                          source, occupied, held, owner, secondDone, hint, queued,
                          sessions, lost, unknownEvidence, commitIdentity, pauseUsed, registrationUsed>>
ChangeEvidence == /\ revision = 0 /\ proof = 0 /\ revision' = 1
                  /\ valid' = FALSE /\ occupied' = TRUE
                  /\ UNCHANGED <<row, audits, winner, registered, proof, committed,
                                 source, held, owner, secondDone, hint, queued,
                                 sessions, lost, unknownEvidence, commitIdentity, pauseUsed, registrationUsed>>
Repair == /\ (~valid \/ occupied \/ registered)
          /\ valid' = TRUE /\ occupied' = FALSE /\ registered' = FALSE
          /\ UNCHANGED <<row, audits, winner, revision, proof, committed,
                         source, held, owner, secondDone, hint, queued,
                         sessions, lost, unknownEvidence, commitIdentity, pauseUsed, registrationUsed>>
\* The common writer validates actor, attachment, history, two matching proofs.
\* Unknown history, rollback and busy admission stutter; they grant no proof.
Settle(caller) == /\ row = "running" /\ ProofReady /\ proof = revision
                  /\ (caller = "stop" \/ SafeProof)
                  /\ row' = "failedUnknown" /\ audits' = audits + 1
                  /\ winner' = caller /\ committed' = proof /\ hint' = TRUE
                  /\ commitIdentity' = <<valid, registered, revision, source, occupied>>
                  /\ UNCHANGED <<registered, valid, revision, proof, source,
                                 occupied, held, owner, secondDone, queued,
                                 sessions, lost, unknownEvidence, pauseUsed, registrationUsed>>
Sweep == Settle("sweep")
Stop == Settle("stop")
Finalize == /\ row = "running" /\ registered
            /\ row' = "completedRealExit7" /\ audits' = audits + 1
            /\ winner' = "finalizer" /\ hint' = TRUE
            /\ UNCHANGED <<registered, valid, revision, proof, committed, source,
                           occupied, held, owner, secondDone, queued,
                           sessions, lost, unknownEvidence, commitIdentity, pauseUsed, registrationUsed>>
LoseNotification == /\ hint /\ ~lost /\ hint' = FALSE /\ lost' = TRUE
                    /\ UNCHANGED <<row, audits, winner, registered, valid, revision,
                                   proof, committed, source, occupied, held, owner,
                                   secondDone, queued, sessions, unknownEvidence, commitIdentity, pauseUsed, registrationUsed>>
Deliver == /\ hint /\ hint' = FALSE /\ queued' = TRUE
           /\ UNCHANGED <<row, audits, winner, registered, valid, revision, proof,
                          committed, source, occupied, held, owner, secondDone,
                          sessions, lost, unknownEvidence, commitIdentity, pauseUsed, registrationUsed>>
Rediscover == /\ Rediscovery /\ row # "running" /\ owner = "live"
              /\ ~queued /\ sessions = 0 /\ queued' = TRUE
              /\ UNCHANGED <<row, audits, winner, registered, valid, revision,
                             proof, committed, source, occupied, held, owner,
                             secondDone, hint, sessions, lost, unknownEvidence, commitIdentity, pauseUsed, registrationUsed>>
Resume == /\ held /\ held' = FALSE
          /\ UNCHANGED <<row, audits, winner, registered, valid, revision, proof,
                         committed, source, occupied, owner, secondDone, hint,
                         queued, sessions, lost, unknownEvidence, commitIdentity, pauseUsed, registrationUsed>>
SecondJob == /\ ~secondDone /\ secondDone' = TRUE
             /\ UNCHANGED <<row, audits, winner, registered, valid, revision, proof,
                            committed, source, occupied, held, owner, hint,
                            queued, sessions, lost, unknownEvidence, commitIdentity, pauseUsed, registrationUsed>>
Admit == /\ queued /\ row # "running" /\ owner = "live"
         /\ ~held /\ secondDone /\ sessions = 0 /\ sessions' = 1
         /\ owner' = "terminal" /\ queued' = FALSE
         /\ UNCHANGED <<row, audits, winner, registered, valid, revision, proof,
                        committed, source, occupied, held, secondDone, hint,
                        lost, unknownEvidence, commitIdentity, pauseUsed, registrationUsed>>
Pause == /\ ~held /\ ~pauseUsed /\ sessions = 0
         /\ held' = TRUE /\ pauseUsed' = TRUE
         /\ UNCHANGED <<row, audits, winner, registered, valid, revision, proof,
                        committed, source, occupied, owner, secondDone, hint,
                        queued, sessions, lost, unknownEvidence, commitIdentity, registrationUsed>>
Register == /\ row = "running" /\ proof >= 0 /\ ~registered /\ ~registrationUsed
            /\ registered' = TRUE /\ registrationUsed' = TRUE
            /\ UNCHANGED <<row, audits, winner, valid, revision, proof, committed,
                           source, occupied, held, owner, secondDone, hint, queued,
                           sessions, lost, unknownEvidence, commitIdentity, pauseUsed>>
Cancel == /\ owner = "live" /\ sessions = 0 /\ owner' = "cancelled"
          /\ UNCHANGED <<row, audits, winner, registered, valid, revision, proof,
                         committed, source, occupied, held, secondDone, hint, queued,
                         sessions, lost, unknownEvidence, commitIdentity, pauseUsed, registrationUsed>>
Next == Observe \/ ChangeEvidence \/ Repair \/ Sweep \/ Stop \/ Finalize
        \/ LoseNotification \/ Deliver \/ Rediscover \/ Resume \/ SecondJob \/ Admit \/ Pause \/ Register \/ Cancel
Spec == Init /\ [][Next]_vars /\ WF_vars(Repair) /\ WF_vars(Observe)
        /\ WF_vars(Sweep) /\ WF_vars(Deliver) /\ WF_vars(Rediscover)
        /\ WF_vars(Resume) /\ WF_vars(SecondJob) /\ WF_vars(Admit)
SingleWinner == /\ audits \in 0..1 /\ (row = "running" <=> audits = 0)
RealResultPreserved == winner = "finalizer" => row = "completedRealExit7"
ProofAtCommit == winner \in {"sweep", "stop"} =>
    /\ committed = commitIdentity[3] /\ commitIdentity[1] /\ ~commitIdentity[2]
NoOccupiedAutomatic == winner = "sweep" => (commitIdentity[4] = "priorBoot" \/ ~commitIdentity[5])
ExactlyOnce == sessions \in 0..1
NoForbiddenAdmission == sessions = 1 => ~held /\ secondDone /\ row # "running"
EvidencePreserved == unknownEvidence
EventuallyClosed == <>(row # "running")
EventuallyAdmitted == (owner = "live" /\ row # "running") ~> (sessions = 1 \/ owner = "cancelled")
=============================================================================
