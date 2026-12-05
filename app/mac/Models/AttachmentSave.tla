----------------------- MODULE AttachmentSave -----------------------
EXTENDS Naturals
VARIABLES phase, cancelled, decision, folder, gets, closed, closeGets, retries
vars == <<phase, cancelled, decision, folder, gets, closed, closeGets, retries>>
Init == /\ phase = "panel" /\ cancelled = FALSE /\ decision = FALSE
        /\ folder = FALSE /\ gets = 0 /\ closed = FALSE /\ closeGets = 0 /\ retries = 1
Choose == /\ phase = "panel" /\ ~cancelled /\ ~closed /\ phase' = "snapshot"
          /\ UNCHANGED <<cancelled, decision, folder, gets, closed, closeGets, retries>>
Snapshot == /\ phase = "snapshot" /\ ~cancelled /\ ~closed
            /\ phase' = "question" /\ folder' = TRUE
            /\ UNCHANGED <<cancelled, decision, gets, closed, closeGets, retries>>
Consent == /\ phase = "question" /\ ~cancelled /\ ~closed
           /\ phase' = "bootstrap" /\ decision' = TRUE
           /\ UNCHANGED <<cancelled, folder, gets, closed, closeGets, retries>>
BootstrapComplete == /\ phase = "bootstrap" /\ ~cancelled /\ ~closed
                     /\ phase' = "transfer"
                     /\ UNCHANGED <<cancelled, decision, folder, gets, closed, closeGets, retries>>
Fetch == /\ phase = "transfer" /\ ~cancelled /\ ~closed /\ gets < 2
         /\ gets' = gets + 1
         /\ UNCHANGED <<phase, cancelled, decision, folder, closed, closeGets, retries>>
Busy == /\ phase = "transfer" /\ ~cancelled /\ ~closed /\ retries < 4
        /\ phase' = "retryWait" /\ retries' = retries + 1
        /\ UNCHANGED <<cancelled, decision, folder, gets, closed, closeGets>>
Retry == /\ phase = "retryWait" /\ ~cancelled /\ ~closed
         /\ phase' = "transfer"
         /\ UNCHANGED <<cancelled, decision, folder, gets, closed, closeGets, retries>>
Cancel == /\ phase \notin {"publishing", "finished"} /\ ~cancelled
          /\ cancelled' = TRUE /\ decision' = TRUE
          /\ UNCHANGED <<phase, folder, gets, closed, closeGets, retries>>
Close == /\ ~closed /\ closed' = TRUE /\ closeGets' = gets
         /\ IF phase \in {"publishing", "finished"}
               THEN UNCHANGED <<cancelled, decision>>
               ELSE /\ cancelled' = TRUE /\ decision' = TRUE
         /\ UNCHANGED <<phase, folder, gets, retries>>
Publish == /\ phase = "transfer" /\ gets = 2 /\ ~cancelled /\ ~closed
           /\ phase' = "publishing"
           /\ UNCHANGED <<cancelled, decision, folder, gets, closed, closeGets, retries>>
CompletePublish == /\ phase = "publishing" /\ phase' = "finished" /\ folder' = FALSE
                   /\ UNCHANGED <<cancelled, decision, gets, closed, closeGets, retries>>
EndCancelled == /\ cancelled /\ decision /\ phase \notin {"publishing", "finished"}
                /\ phase' = "finished" /\ folder' = FALSE
                /\ UNCHANGED <<cancelled, decision, gets, closed, closeGets, retries>>
Next == Choose \/ Snapshot \/ Consent \/ BootstrapComplete \/ Fetch \/ Busy \/ Retry \/ Cancel \/ Close \/ Publish \/ CompletePublish \/ EndCancelled
Spec == Init /\ [][Next]_vars /\ WF_vars(EndCancelled) /\ WF_vars(CompletePublish)
NoGETAfterClose == closed => gets = closeGets
NoUIWaitAfterClose == (closed /\ phase \notin {"publishing", "finished"}) => decision
FolderClosedAtEnd == phase = "finished" => ~folder
RetryBound == retries <= 4
ShutdownEnds == closed ~> (phase = "finished")
=====================================================================
