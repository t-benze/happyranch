------------------------- MODULE SettlementDeadline -------------------------
EXTENDS SequentialSettlement, Sequences
CONSTANT Fault

\* Enter just after the committed cancellation of an original P1 or unresolved P2 owner.
\* 0, 1, 2 represent D-1, D, D+1. There is no fairness on Stop or proof.
VARIABLE repository
VARIABLES tick, hint, stopped, observed, outcome, notices, released, sibling, returned
extra == <<tick, hint, stopped, observed, outcome, notices, released, sibling, returned, repository>>
all == <<vars, extra>>
Start ==
    /\ Init /\ boundary \in {"P1", "P2missing"} /\ authority /\ ready
    /\ tick = 0 /\ hint = TRUE /\ stopped = "pending" /\ observed = "none"
    /\ outcome = "pending" /\ notices = <<>> /\ released = FALSE /\ sibling = "pending"
    /\ returned \in IF boundary = "P1" THEN {0, 5} ELSE {0}
    /\ repository \in IF boundary = "P1" /\ returned = 0
                     THEN {"none", "closed", "damaged"} ELSE {"none"}

(* Zero starts a controlled attempt. Five also covers the early path with
   no acquired host resources. A missing original observation can stall. *)
RetirementOrder == <<"abandon", "guardian", "lease", "scratch", "worker">>
ReturnPiece ==
    /\ boundary = "P1" /\ returned < Len(RetirementOrder)
    /\ IF RetirementOrder[returned + 1] = "worker" THEN closed ELSE phase = "execution_failed"
    /\ returned' = returned + 1
    /\ UNCHANGED <<vars, tick, hint, stopped, observed, outcome, notices, released, sibling, repository>>
Joined == closed /\ returned = Len(RetirementOrder)
Complete == Joined /\ repository # "damaged"
Clock ==
    /\ tick < 2 /\ tick' = tick + 1
    /\ UNCHANGED <<vars, hint, stopped, observed, outcome, notices, released, sibling, returned, repository>>
Reopen ==
    /\ Restart /\ hint' = FALSE
    /\ UNCHANGED <<tick, stopped, observed, outcome, notices, released, sibling, returned, repository>>
SiblingFinish ==
    /\ sibling = "pending" /\ sibling' = "done"
    /\ UNCHANGED <<vars, tick, hint, stopped, observed, outcome, notices, released, returned, repository>>

\* Execution failure at entry is not teardown failure. A conclusive Stop
\* error can precede eventual successful cleanup of that same original.
StopError ==
    /\ stopped = "pending" /\ stopped' = "failed"
    /\ UNCHANGED <<vars, tick, hint, observed, outcome, notices, released, sibling, returned, repository>>
OriginalCleanup ==
    /\ returned >= 4 /\ OuterClean /\ stopped' = IF stopped = "failed" THEN "failed" ELSE "clean"
    /\ UNCHANGED <<tick, hint, observed, outcome, notices, released, sibling, returned, repository>>
Retire ==
    /\ Intent \/ RemoveNative \/ Receipt \/ Interrupted
    /\ UNCHANGED extra

\* Receipt has already committed. Observation can be delayed independently
\* of that commit and of publication. Reopen never resamples a saved witness.
ReadProof ==
    /\ Complete /\ observed = "none" /\ outcome = "pending"
    /\ observed' = CASE tick = 0 -> "before" [] tick = 1 -> "equal" [] OTHER -> "late"
    /\ UNCHANGED <<vars, tick, hint, stopped, outcome, notices, released, sibling, returned, repository>>
Timely == observed = "before" \/ (Fault = "inclusive" /\ observed = "equal")
          \/ (Fault = "late" /\ observed = "late")
Due == tick >= 1 /\ (hint \/ Fault # "hintOnly")
Winner == IF stopped = "failed" THEN "Failed"
          ELSE IF Timely THEN "Cancelled" ELSE "Failed"
Decide ==
    /\ outcome = "pending" /\ (Due \/ stopped = "failed" \/ Timely)
    /\ outcome' = Winner
    /\ notices' = Append(notices, <<"source", "run", "step", Winner>>)
    /\ UNCHANGED <<vars, tick, hint, stopped, observed, released, sibling, returned, repository>>
Release ==
    /\ ~released /\ (Complete \/ (Fault = "missing" /\ ~native) \/ (Fault = "skipJoin" /\ closed)
                      \/ (Fault = "ignoreInventory" /\ Joined))
    /\ ~(Fault = "rejectClosed" /\ repository = "closed")
    /\ released' = TRUE
    /\ UNCHANGED <<vars, tick, hint, stopped, observed, outcome, notices, sibling, returned, repository>>
Step == ReturnPiece \/ Clock \/ Reopen \/ SiblingFinish \/ StopError \/ OriginalCleanup
        \/ Retire \/ ReadProof \/ Decide \/ Release
DeadlineSpec ==
    /\ Start /\ [][Step]_all
    /\ WF_all(Clock) /\ WF_all(Decide) /\ WF_all(SiblingFinish) /\ WF_all(Release)

AtomicOutcome ==
    /\ notices = IF outcome = "pending" THEN <<>> ELSE <<<<"source", "run", "step", outcome>>>>
    /\ heldEvents = 0 /\ inbox = 0 /\ OriginalTruth
StrictDeadline ==
    /\ (outcome = "Cancelled" => observed = "before" /\ stopped = "clean")
    /\ (outcome = "Failed" => stopped = "failed" \/ (tick >= 1 /\ observed # "before"))
Custody ==
    /\ (released => Complete /\ ~unknown /\ ~native /\ outer = "safe")
    /\ (boundary = "P2missing" => native /\ unknown /\ ~released /\ outcome # "Cancelled")
Sticky == [][outcome = "pending" \/ UNCHANGED <<outcome, notices>>]_all
Decision == <> (outcome # "pending")
Independent == <> (sibling = "done")
PositiveRelease == Complete ~> released
NoLateDrain == [][~(outcome = "Failed" /\ stopped = "clean" /\ ~released /\ released')]_all
NoDelayedPublication == ~(observed = "before" /\ tick = 2 /\ ~hint /\ outcome = "pending")
=============================================================================
