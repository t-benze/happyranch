-------------------------- MODULE SequentialProof --------------------------
EXTENDS Naturals, TLC
CONSTANT ProofFirst, VisitWaitReadsFirst
VARIABLES batchPhase, batchOwnerLive, batchSafe, batchProofs, batchReached,
          batchPublished, batchLiveAtPublish, contained, cleanupFailed, retrySucceeded
VARIABLES phase, launched, live, safeReceipt, readFits, sourceLive, fenced,
          terminal, outer, terminalReached, outerReached, accepted, finished,
          acceptedWithLiveSource, launchedWithLiveSource, original
vars == <<phase, launched, live, safeReceipt, readFits, sourceLive, fenced,
          terminal, outer, terminalReached, outerReached, accepted, finished,
          acceptedWithLiveSource, launchedWithLiveSource, original>>
BatchModel == INSTANCE SequentialSourceProof

VisitInit == /\ phase \in {"executing", "pristine", "held"}
        /\ launched = (phase = "executing") /\ live = launched
        /\ safeReceipt \in BOOLEAN /\ readFits \in BOOLEAN
        /\ sourceLive = TRUE /\ fenced = FALSE
        /\ terminal = "absent" /\ outer = "absent"
        /\ terminalReached = FALSE /\ outerReached = FALSE
        /\ accepted = FALSE /\ finished = FALSE
        /\ acceptedWithLiveSource = TRUE /\ launchedWithLiveSource = TRUE
        /\ original \in BOOLEAN

Launch == /\ phase = "pristine" /\ sourceLive /\ ~fenced
          /\ phase' = "executing" /\ launched' = TRUE /\ live' = TRUE
          /\ launchedWithLiveSource' = sourceLive
          /\ UNCHANGED <<safeReceipt, readFits, sourceLive, fenced, terminal, outer,
                         terminalReached, outerReached, accepted, finished,
                         acceptedWithLiveSource, original>>
Observe == /\ phase = "executing" /\ live
           /\ phase' = "ended"
           /\ UNCHANGED <<launched, live, safeReceipt, readFits, sourceLive, fenced,
                          terminal, outer, terminalReached, outerReached, accepted,
                          finished, acceptedWithLiveSource, launchedWithLiveSource, original>>

\* Reaching ingress means the original positive receipt passed its memory
\* gate. DB errors/crash before that boundary are outside this property.
\* Old ordering can abandon this one-time observation at a refused preflight.
TerminalIngress == /\ phase = "ended" /\ live
                   /\ phase' = "terminal_done"
                   /\ terminalReached' = (safeReceipt /\ original)
                   /\ terminal' = IF safeReceipt /\ original /\ (ProofFirst \/ (sourceLive /\ readFits))
                                   /\ (~VisitWaitReadsFirst \/ readFits)
                                   THEN "original" ELSE "absent"
                   /\ UNCHANGED <<launched, live, safeReceipt, readFits, sourceLive,
                                  fenced, outer, outerReached, accepted, finished,
                                  acceptedWithLiveSource, launchedWithLiveSource, original>>
NativeCloseRelease == /\ phase = "terminal_done" /\ live /\ safeReceipt
                      /\ phase' = "outer_ready"
                      /\ UNCHANGED <<launched, live, safeReceipt, readFits, sourceLive,
                                     fenced, terminal, outer, terminalReached,
                                     outerReached, accepted, finished, acceptedWithLiveSource,
                                     launchedWithLiveSource, original>>
OuterIngress == /\ phase = "outer_ready" /\ live /\ terminal = "original"
                /\ phase' = "outer_done" /\ outerReached' = TRUE
                /\ outer' = IF ProofFirst \/ (sourceLive /\ readFits) THEN "original" ELSE "absent"
                /\ UNCHANGED <<launched, live, safeReceipt, readFits, sourceLive, fenced,
                               terminal, terminalReached, accepted, finished,
                               acceptedWithLiveSource, launchedWithLiveSource, original>>

SourceFailure == /\ sourceLive /\ sourceLive' = FALSE
                 /\ UNCHANGED <<phase, launched, live, safeReceipt, readFits, fenced,
                                terminal, outer, terminalReached, outerReached,
                                accepted, finished, acceptedWithLiveSource,
                                launchedWithLiveSource, original>>
Fence == /\ phase \in {"outer_done", "pristine", "held"} /\ ~sourceLive /\ ~fenced /\ readFits
         /\ fenced' = TRUE
         /\ UNCHANGED <<phase, launched, live, safeReceipt, readFits, sourceLive,
                        terminal, outer, terminalReached, outerReached, accepted,
                        finished, acceptedWithLiveSource, launchedWithLiveSource, original>>
Accept == /\ phase = "outer_done" /\ sourceLive /\ ~fenced /\ readFits
          /\ terminal = "original" /\ outer = "original"
          /\ phase' = "accepted" /\ accepted' = TRUE
          /\ acceptedWithLiveSource' = sourceLive
          /\ UNCHANGED <<launched, live, safeReceipt, readFits, sourceLive, fenced,
                         terminal, outer, terminalReached, outerReached, finished,
                         launchedWithLiveSource, original>>
Finish == /\ phase \in {"outer_done", "pristine", "held"} /\ fenced /\ readFits
          /\ (~launched \/ (terminal = "original" /\ outer = "original"))
          /\ phase' = "finished" /\ finished' = TRUE
          /\ UNCHANGED <<launched, live, safeReceipt, readFits, sourceLive, fenced,
                         terminal, outer, terminalReached, outerReached, accepted,
                         acceptedWithLiveSource, launchedWithLiveSource, original>>

\* Refusals can occur any number of times; no eventual-success claim. These
\* actions model rollback/no effect, not containment of Python exceptions.
RefuseFence == /\ ~sourceLive /\ ~fenced /\ UNCHANGED vars
RefuseAccept == /\ phase = "outer_done" /\ sourceLive /\ UNCHANGED vars
RefuseFinish == /\ fenced /\ ~finished /\ UNCHANGED vars
Restart == /\ live /\ live' = FALSE
           /\ UNCHANGED <<phase, launched, safeReceipt, readFits, sourceLive, fenced,
                          terminal, outer, terminalReached, outerReached, accepted,
                          finished, acceptedWithLiveSource, launchedWithLiveSource, original>>
\* Availability can improve through the shared obligation's original close,
\* or worsen through a new obligation. No fairness/eventual-fit assumption.
ObligationCloses == /\ ~readFits /\ readFits' = TRUE
                /\ UNCHANGED <<phase, launched, live, safeReceipt, sourceLive, fenced,
                               terminal, outer, terminalReached, outerReached, accepted,
                               finished, acceptedWithLiveSource, launchedWithLiveSource, original>>
ObligationAdded == /\ readFits /\ readFits' = FALSE
                /\ UNCHANGED <<phase, launched, live, safeReceipt, sourceLive, fenced,
                               terminal, outer, terminalReached, outerReached, accepted,
                               finished, acceptedWithLiveSource, launchedWithLiveSource, original>>
Replay == UNCHANGED vars
VisitNext == Launch \/ Observe \/ TerminalIngress \/ NativeCloseRelease \/ OuterIngress
        \/ SourceFailure \/ Fence \/ Accept \/ Finish \/ RefuseFence \/ RefuseAccept
        \/ RefuseFinish \/ Restart \/ ObligationCloses \/ ObligationAdded \/ Replay
batchVars == <<batchPhase, batchOwnerLive, batchSafe, batchProofs, batchReached,
               batchPublished, batchLiveAtPublish, contained, cleanupFailed, retrySucceeded>>
allVars == <<vars, batchVars>>
Init == VisitInit /\ BatchModel!Init
Next == (VisitNext /\ UNCHANGED batchVars)
        \/ (BatchModel!Next /\ UNCHANGED vars)
Spec == Init /\ [][Next]_allVars
IngressRetained == (terminalReached => terminal = "original") /\ (outerReached => outer = "original")
BothProofs == (accepted \/ (finished /\ launched)) => terminal = "original" /\ outer = "original"
NoTerminalAdvance == acceptedWithLiveSource /\ launchedWithLiveSource
OriginalOnly == ~original => terminal = "absent" /\ outer = "absent"
ProofsPersist == [][(terminal = "original" => terminal' = "original") /\ (outer = "original" => outer' = "original")]_vars
NoReconstruction == [][~live => UNCHANGED <<terminal, outer>>]_vars
NoUnsafeProof == ~safeReceipt => terminal = "absent" /\ outer = "absent"
SourceIngressRetained == BatchModel!IngressRetained
SourceBatchOnly == BatchModel!BatchOnly
SourcePublicationProof == BatchModel!PublicationProof
NoUnsafeSourcePositive == BatchModel!NoUnsafePositive
NoTerminalSourcePublication == BatchModel!NoTerminalPublication
ContainedOwnCleanup == BatchModel!OwnCleanup
SourceProofsPersist == BatchModel!ProofsPersist
NoSourceReconstruction == BatchModel!NoReconstruction
NoRetryWitness == BatchModel!NoRetryWitness
=============================================================================
