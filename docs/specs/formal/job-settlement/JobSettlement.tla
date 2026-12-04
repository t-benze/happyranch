-------------------------- MODULE JobSettlement --------------------------
EXTENDS Integers, TLC
CONSTANT Rediscovery
VARIABLES row, audits, winner, registered, valid, revision, proof, committed,
          source, occupied, held, owner, secondDone, hint, queued, sessions,
          lost, unknownEvidence
vars == <<row, audits, winner, registered, valid, revision, proof, committed,
          source, occupied, held, owner, secondDone, hint, queued, sessions,
          lost, unknownEvidence>>
Init == /\ row = "running" /\ audits = 0 /\ winner = "none"
        /\ registered \in BOOLEAN /\ valid \in BOOLEAN /\ revision = 0
        /\ proof = -1 /\ committed = -1
        /\ source \in {"sameBoot", "priorBoot"} /\ occupied \in BOOLEAN
        /\ held \in BOOLEAN /\ owner \in {"live", "terminal", "cancelled"}
        /\ secondDone \in BOOLEAN /\ hint = FALSE /\ queued = FALSE
        /\ sessions = 0 /\ lost = FALSE /\ unknownEvidence = TRUE
SafeProof == valid /\ ~registered /\ (source = "priorBoot" \/ ~occupied)
Observe == /\ row = "running" /\ SafeProof /\ proof # revision
           /\ proof' = revision
           /\ UNCHANGED <<row, audits, winner, registered, valid, revision, committed,
                          source, occupied, held, owner, secondDone, hint, queued,
                          sessions, lost, unknownEvidence>>
ChangeEvidence == /\ revision = 0 /\ proof = 0 /\ revision' = 1
                  /\ valid' = FALSE /\ occupied' = TRUE
                  /\ UNCHANGED <<row, audits, winner, registered, proof, committed,
                                 source, held, owner, secondDone, hint, queued,
                                 sessions, lost, unknownEvidence>>
Repair == /\ (~valid \/ occupied \/ registered)
          /\ valid' = TRUE /\ occupied' = FALSE /\ registered' = FALSE
          /\ UNCHANGED <<row, audits, winner, revision, proof, committed,
                         source, held, owner, secondDone, hint, queued,
                         sessions, lost, unknownEvidence>>
\* The common writer validates actor, attachment, history, two matching proofs.
\* Unknown history, rollback and busy admission stutter; they grant no proof.
Settle(caller) == /\ row = "running" /\ SafeProof /\ proof = revision
                  /\ row' = "failedUnknown" /\ audits' = audits + 1
                  /\ winner' = caller /\ committed' = revision /\ hint' = TRUE
                  /\ UNCHANGED <<registered, valid, revision, proof, source,
                                 occupied, held, owner, secondDone, queued,
                                 sessions, lost, unknownEvidence>>
Sweep == Settle("sweep")
Stop == Settle("stop")
Finalize == /\ row = "running" /\ registered
            /\ row' = "completedRealExit7" /\ audits' = audits + 1
            /\ winner' = "finalizer" /\ hint' = TRUE
            /\ UNCHANGED <<registered, valid, revision, proof, committed, source,
                           occupied, held, owner, secondDone, queued,
                           sessions, lost, unknownEvidence>>
LoseNotification == /\ hint /\ ~lost /\ hint' = FALSE /\ lost' = TRUE
                    /\ UNCHANGED <<row, audits, winner, registered, valid, revision,
                                   proof, committed, source, occupied, held, owner,
                                   secondDone, queued, sessions, unknownEvidence>>
Deliver == /\ hint /\ hint' = FALSE /\ queued' = TRUE
           /\ UNCHANGED <<row, audits, winner, registered, valid, revision, proof,
                          committed, source, occupied, held, owner, secondDone,
                          sessions, lost, unknownEvidence>>
Rediscover == /\ Rediscovery /\ row # "running" /\ owner = "live"
              /\ ~queued /\ sessions = 0 /\ queued' = TRUE
              /\ UNCHANGED <<row, audits, winner, registered, valid, revision,
                             proof, committed, source, occupied, held, owner,
                             secondDone, hint, sessions, lost, unknownEvidence>>
Resume == /\ held /\ held' = FALSE
          /\ UNCHANGED <<row, audits, winner, registered, valid, revision, proof,
                         committed, source, occupied, owner, secondDone, hint,
                         queued, sessions, lost, unknownEvidence>>
SecondJob == /\ ~secondDone /\ secondDone' = TRUE
             /\ UNCHANGED <<row, audits, winner, registered, valid, revision, proof,
                            committed, source, occupied, held, owner, hint,
                            queued, sessions, lost, unknownEvidence>>
Admit == /\ queued /\ row # "running" /\ owner = "live"
         /\ ~held /\ secondDone /\ sessions = 0 /\ sessions' = 1
         /\ owner' = "terminal" /\ queued' = FALSE
         /\ UNCHANGED <<row, audits, winner, registered, valid, revision, proof,
                        committed, source, occupied, held, secondDone, hint,
                        lost, unknownEvidence>>
Next == Observe \/ ChangeEvidence \/ Repair \/ Sweep \/ Stop \/ Finalize
        \/ LoseNotification \/ Deliver \/ Rediscover \/ Resume \/ SecondJob \/ Admit
Spec == Init /\ [][Next]_vars /\ WF_vars(Repair) /\ WF_vars(Observe)
        /\ WF_vars(Sweep) /\ WF_vars(Deliver) /\ WF_vars(Rediscover)
        /\ WF_vars(Resume) /\ WF_vars(SecondJob) /\ WF_vars(Admit)
SingleWinner == /\ audits \in 0..1 /\ (row = "running" <=> audits = 0)
RealResultPreserved == winner = "finalizer" => row = "completedRealExit7"
ProofAtCommit == winner \in {"sweep", "stop"} => committed >= 0
ExactlyOnce == sessions \in 0..1
NoForbiddenAdmission == sessions = 1 => ~held /\ secondDone /\ row # "running"
EvidencePreserved == unknownEvidence
EventuallyClosed == <>(row # "running")
EventuallyAdmitted == (owner = "live" /\ row # "running") ~> (sessions = 1)
=============================================================================
