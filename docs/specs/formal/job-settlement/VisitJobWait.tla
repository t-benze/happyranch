--------------------------- MODULE VisitJobWait ---------------------------
EXTENDS Naturals, FiniteSets
CONSTANTS UnsafeNodeResult, NoRediscovery, DoubleConsume
VARIABLES phase, control, jobs, generation, publication, proof, closure, node, consumed
vars == <<phase, control, jobs, generation, publication, proof, closure, node, consumed>>

Init == /\ phase = "executing" /\ control = "open" /\ jobs = {}
        /\ generation = 1 /\ publication = "absent" /\ proof = "absent"
        /\ closure = "absent" /\ node = "none" /\ consumed = {}

JobTerminal(j) == /\ j \in {1,2} \ jobs /\ jobs' = jobs \cup {j}
                 /\ UNCHANGED <<phase,control,generation,publication,proof,closure,node,consumed>>
ReportWait == /\ phase \in {"executing","launched"} /\ control = "open"
              /\ (phase = "executing" \/ generation = 1)
              /\ phase' = "reported" /\ proof' = "authentic" /\ closure' = "absent"
              /\ generation' = IF phase = "launched" THEN 2 ELSE generation
              /\ UNCHANGED <<control,jobs,publication,node,consumed>>
CloseWait == /\ phase = "reported" /\ proof = "authentic"
             /\ phase' = "closed" /\ closure' = "closed"
             /\ UNCHANGED <<control,jobs,generation,publication,proof,node,consumed>>
NativeFailure == /\ phase = "reported" /\ proof = "authentic"
                 /\ phase' = "native_failed"
                 /\ UNCHANGED <<control,jobs,generation,publication,proof,closure,node,consumed>>
FailureOuterClose == /\ phase = "native_failed" /\ phase' = "failed_closed" /\ closure' = "closed"
                     /\ UNCHANGED <<control,jobs,generation,publication,proof,node,consumed>>
Ready == phase = "closed" /\ control = "open" /\ jobs = {1,2}
          /\ proof = "authentic" /\ closure = "closed" /\ generation \notin consumed
Rediscover == /\ ~NoRediscovery /\ Ready /\ publication = "absent"
              /\ publication' = "pending"
              /\ UNCHANGED <<phase,control,jobs,generation,proof,closure,node,consumed>>
LoseHint == /\ phase = "closed" /\ publication = "pending" /\ publication' = "absent"
            /\ UNCHANGED <<phase,control,jobs,generation,proof,closure,node,consumed>>
Prepare == /\ Ready /\ publication = "pending" /\ phase' = "prepared" /\ publication' = "reserved"
           /\ UNCHANGED <<control,jobs,generation,proof,closure,node,consumed>>
Consume == /\ phase = "prepared" /\ control = "open" /\ jobs = {1,2}
           /\ proof = "authentic" /\ closure = "closed" /\ generation \notin consumed
           /\ phase' = "bound" /\ consumed' = consumed \cup {generation}
           /\ publication' = "absent"
           /\ UNCHANGED <<control,jobs,generation,proof,closure,node>>
Launch == /\ phase = "bound" /\ control = "open" /\ phase' = "launched"
          /\ closure' = "absent"
          /\ UNCHANGED <<control,jobs,generation,publication,proof,node,consumed>>
RendererRefused == /\ Ready /\ publication = "pending" /\ phase' = "renderer_failed"
                   /\ UNCHANGED <<control,jobs,generation,publication,proof,closure,node,consumed>>
PreparationFailed == /\ phase = "prepared" /\ control = "open" /\ phase' = "prelaunch_failed"
                     /\ UNCHANGED <<control,jobs,generation,publication,proof,closure,node,consumed>>
ReportNode == /\ phase \in {"executing","launched"} /\ control = "open"
              /\ phase' = "node_reported" /\ node' = "reported" /\ closure' = "absent"
              /\ UNCHANGED <<control,jobs,generation,publication,proof,consumed>>
CloseNode == /\ phase = "node_reported" /\ phase' = "node_closed" /\ closure' = "closed"
             /\ UNCHANGED <<control,jobs,generation,publication,proof,node,consumed>>
Advance == /\ phase = "node_closed" /\ node = "reported" /\ control = "open"
           /\ phase' = "final" /\ node' = "advanced"
           /\ UNCHANGED <<control,jobs,generation,publication,proof,closure,consumed>>
Pause == /\ control = "open" /\ phase \notin {"final","cancelled"} /\ control' = "paused"
         /\ UNCHANGED <<phase,jobs,generation,publication,proof,closure,node,consumed>>
Resume == /\ control = "paused" /\ control' = "open"
          /\ UNCHANGED <<phase,jobs,generation,publication,proof,closure,node,consumed>>
Hold == /\ phase \in {"renderer_failed","prelaunch_failed","node_closed","failed_closed"} /\ control = "open"
        /\ control' = "held" /\ phase' = "held"
        /\ UNCHANGED <<jobs,generation,publication,proof,closure,node,consumed>>
Cancel == /\ control \in {"open","paused"} /\ phase \notin {"final","cancelled","unknown"}
          /\ control' = "cancelling"
          /\ UNCHANGED <<phase,jobs,generation,publication,proof,closure,node,consumed>>
CancelNativeClose == /\ control = "cancelling" /\ phase \in {"executing","bound","launched","node_reported"}
                     /\ phase' = "node_closed" /\ closure' = "closed"
                     /\ UNCHANGED <<control,jobs,generation,publication,proof,node,consumed>>
CancelClose == /\ control = "cancelling" /\ closure = "closed" /\ jobs = {1,2}
               /\ phase \in {"closed","prepared","renderer_failed","prelaunch_failed","node_closed","failed_closed"}
               /\ phase' = "cancelled"
               /\ UNCHANGED <<control,jobs,generation,publication,proof,closure,node,consumed>>
HeldFounderCancel == /\ control = "held" /\ phase = "held" /\ phase' = "cancelled"
                     /\ UNCHANGED <<control,jobs,generation,publication,proof,closure,node,consumed>>
HeldInitiatorCancel == HeldFounderCancel
Unknown == /\ phase \in {"reported","prepared","bound","launched","native_failed"}
           /\ phase' = "unknown" /\ closure' = "unknown" /\ proof' = "corrupt"
           /\ UNCHANGED <<control,jobs,generation,publication,node,consumed>>
Restart == /\ phase = "closed" /\ publication' = "absent"
           /\ UNCHANGED <<phase,control,jobs,generation,proof,closure,node,consumed>>
EarlyNode == /\ UnsafeNodeResult /\ Ready /\ node' = "advanced"
             /\ UNCHANGED <<phase,control,jobs,generation,publication,proof,closure,consumed>>
Duplicate == /\ DoubleConsume /\ phase = "bound" /\ phase' = "split"
             /\ UNCHANGED <<control,jobs,generation,publication,proof,closure,node,consumed>>
Next == (\E j \in {1,2}: JobTerminal(j)) \/ ReportWait \/ CloseWait \/ Rediscover \/ LoseHint
        \/ Prepare \/ Consume \/ Launch \/ ReportNode \/ CloseNode \/ Advance \/ Pause \/ Resume
        \/ RendererRefused \/ PreparationFailed \/ Hold \/ Cancel \/ CancelNativeClose \/ CancelClose
        \/ HeldFounderCancel \/ HeldInitiatorCancel \/ NativeFailure \/ FailureOuterClose \/ Unknown
        \/ Restart \/ EarlyNode \/ Duplicate
Spec == Init /\ [][Next]_vars /\ WF_vars(Rediscover) /\ SF_vars(Prepare) /\ WF_vars(Consume)
        /\ WF_vars(Hold) /\ WF_vars(CancelClose)
TypeOK == /\ phase \in {"executing","reported","closed","prepared","bound","launched","node_reported",
                       "node_closed","final","held","cancelled","unknown","split","foreign","duplicate",
                       "renderer_failed","prelaunch_failed","native_failed","failed_closed"}
          /\ control \in {"open","paused","held","cancelling"} /\ jobs \subseteq {1,2}
          /\ generation \in {1,2} /\ publication \in {"absent","pending","reserved"}
          /\ proof \in {"absent","authentic","corrupt"} /\ closure \in {"absent","closed","unknown"}
          /\ node \in {"none","reported","advanced"} /\ consumed \subseteq {1,2}
WaitIsNotNodeResult == phase \in {"reported","closed","prepared"} => node = "none"
NoAdvanceFromJobOrWait == node = "advanced" => phase = "final"
SameVisitPrincipal == phase # "foreign"
SIDPairConsistent == phase # "split"
AtMostOneConsumePerWait == phase \notin {"duplicate","split"}
ProofAtAdmissionCommit == phase = "bound" => proof = "authentic" /\ closure = "closed" /\ generation \in consumed
PositiveClosureBeforeResumeOrCancelFinish ==
    (phase = "bound" \/ (phase = "cancelled" /\ control # "held")) => closure = "closed" /\ jobs = {1,2}
StickyUnknown == closure = "unknown" => phase = "unknown"
NoLaunchPreservesWait == phase \in {"renderer_failed","prelaunch_failed"} =>
    proof = "authentic" /\ closure = "closed" /\ generation \notin consumed
FailedWaitIsNotResumable == phase \in {"native_failed","failed_closed"} =>
    proof = "authentic" /\ node = "none" /\ generation \notin consumed
    /\ closure = IF phase = "native_failed" THEN "absent" ELSE "closed"
ClosedFailureDisposed ==
    /\ (phase = "failed_closed" /\ control = "open") ~> (phase = "held" \/ control # "open")
    /\ (phase = "failed_closed" /\ control = "cancelling" /\ jobs = {1,2}) ~> (phase = "cancelled")
EventuallyAdmitted == Ready ~> (phase \in {"bound","launched","node_reported","node_closed","final","held","cancelled","unknown","renderer_failed","prelaunch_failed"} \/ control # "open")
=============================================================================
