----------------------- MODULE SequentialSourceProof -----------------------
EXTENDS Naturals, TLC
CONSTANT ProofFirst
VARIABLES sourceLive, readFits,
          batchPhase, batchOwnerLive, batchSafe, batchProofs, batchReached,
          batchPublished, batchLiveAtPublish, contained, cleanupFailed, retrySucceeded
Batch == {1, 2}
AllRuns == {1, 2, 3}
vars == <<batchPhase, batchOwnerLive, batchSafe, batchProofs, batchReached,
          batchPublished, batchLiveAtPublish, contained, cleanupFailed, retrySucceeded>>

Init == /\ batchPhase = "ended" /\ batchOwnerLive = TRUE
        /\ batchSafe \in BOOLEAN
        /\ batchProofs = [r \in AllRuns |-> IF r = 3 THEN "positive" ELSE "absent"]
        /\ batchReached = {} /\ batchPublished = {} /\ batchLiveAtPublish = TRUE
        /\ contained = FALSE /\ cleanupFailed = FALSE /\ retrySucceeded = FALSE

\* The original result's indexed batch only. Run 3 is an earlier batch.
\* Unsafe/unobserved source ends retain the permanent negative form.
\* A terminal source deliberately records no source proof.
Ingress == /\ batchPhase = "ended" /\ batchOwnerLive
           /\ batchPhase' = "proof_done"
           /\ batchReached' = IF sourceLive THEN Batch ELSE {}
           /\ batchProofs' = [r \in AllRuns |->
                 IF r \in Batch /\ sourceLive /\ (ProofFirst \/ readFits)
                 THEN IF batchSafe THEN "positive" ELSE "negative"
                 ELSE batchProofs[r]]
           /\ UNCHANGED <<batchOwnerLive, batchSafe, batchPublished,
                          batchLiveAtPublish, contained, cleanupFailed, retrySucceeded>>

\* Certified typed refusal: rollback completed, no Stop was published.
\* Unexpected, database and post-commit failures are outside this action.
Refuse == /\ batchPhase = "proof_done" /\ ~readFits
          /\ contained' = TRUE /\ cleanupFailed' = FALSE
          /\ UNCHANGED <<batchPhase, batchOwnerLive, batchSafe, batchProofs,
                         batchReached, batchPublished, batchLiveAtPublish, retrySucceeded>>

Publish == /\ batchPhase = "proof_done" /\ sourceLive /\ readFits
           /\ \A r \in Batch : batchProofs[r] = "positive"
           /\ batchPhase' = "published" /\ batchPublished' = Batch
           /\ batchLiveAtPublish' = sourceLive
           /\ retrySucceeded' = contained
           /\ UNCHANGED <<batchOwnerLive, batchSafe, batchProofs, batchReached,
                          contained, cleanupFailed>>
Restart == /\ batchOwnerLive /\ batchOwnerLive' = FALSE
           /\ UNCHANGED <<batchPhase, batchSafe, batchProofs, batchReached,
                          batchPublished, batchLiveAtPublish, contained, cleanupFailed, retrySucceeded>>
Replay == UNCHANGED vars
Next == Ingress \/ Refuse \/ Publish \/ Restart \/ Replay

IngressRetained == \A r \in batchReached : batchProofs[r] # "absent"
BatchOnly == batchProofs[3] = "positive" /\ batchPublished \subseteq Batch
PublicationProof == \A r \in batchPublished : batchProofs[r] = "positive"
NoUnsafePositive == ~batchSafe => \A r \in Batch : batchProofs[r] # "positive"
NoTerminalPublication == batchLiveAtPublish
OwnCleanup == contained => ~cleanupFailed
ProofsPersist == [][\A r \in AllRuns : batchProofs[r] # "absent" =>
                                      batchProofs'[r] = batchProofs[r]]_vars
NoReconstruction == [][~batchOwnerLive => UNCHANGED batchProofs]_vars
NoRetryWitness == ~retrySucceeded
=============================================================================
