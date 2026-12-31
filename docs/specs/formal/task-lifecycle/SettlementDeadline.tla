------------------------- MODULE SettlementDeadline -------------------------
EXTENDS SequentialSettlement, Sequences
CONSTANT Fault

\* Enter just after the committed cancellation of the original P1 owner.
\* 0, 1, 2 represent D-1, D, D+1. There is no fairness on Stop or proof.
VARIABLES tick, hint, stopped, observed, outcome, notices, released, sibling
extra == <<tick, hint, stopped, observed, outcome, notices, released, sibling>>
all == <<vars, extra>>
Start ==
    /\ Init /\ boundary = "P1" /\ authority /\ ready
    /\ tick = 0 /\ hint = TRUE /\ stopped = "pending" /\ observed = "none"
    /\ outcome = "pending" /\ notices = <<>> /\ released = FALSE /\ sibling = "pending"

Clock ==
    /\ tick < 2 /\ tick' = tick + 1
    /\ UNCHANGED <<vars, hint, stopped, observed, outcome, notices, released, sibling>>
Reopen ==
    /\ Restart /\ hint' = FALSE
    /\ UNCHANGED <<tick, stopped, observed, outcome, notices, released, sibling>>
SiblingFinish ==
    /\ sibling = "pending" /\ sibling' = "done"
    /\ UNCHANGED <<vars, tick, hint, stopped, observed, outcome, notices, released>>

\* Execution failure at entry is not teardown failure. A conclusive Stop
\* error can precede eventual successful cleanup of that same original.
StopError ==
    /\ stopped = "pending" /\ stopped' = "failed"
    /\ UNCHANGED <<vars, tick, hint, observed, outcome, notices, released, sibling>>
OriginalCleanup ==
    /\ OuterClean /\ stopped' = IF stopped = "failed" THEN "failed" ELSE "clean"
    /\ UNCHANGED <<tick, hint, observed, outcome, notices, released, sibling>>
Retire ==
    /\ Intent \/ RemoveNative \/ Receipt \/ Interrupted
    /\ UNCHANGED extra

\* Receipt has already committed. Observation can be delayed independently
\* of that commit and of publication. Reopen never resamples a saved witness.
ReadProof ==
    /\ closed /\ observed = "none" /\ outcome = "pending"
    /\ observed' = CASE tick = 0 -> "before" [] tick = 1 -> "equal" [] OTHER -> "late"
    /\ UNCHANGED <<vars, tick, hint, stopped, outcome, notices, released, sibling>>
Timely == observed = "before" \/ (Fault = "inclusive" /\ observed = "equal")
          \/ (Fault = "late" /\ observed = "late")
Due == tick >= 1 /\ (hint \/ Fault # "hintOnly")
Winner == IF stopped = "failed" THEN "Failed"
          ELSE IF Timely THEN "Cancelled" ELSE "Failed"
Decide ==
    /\ outcome = "pending" /\ (Due \/ stopped = "failed" \/ Timely)
    /\ outcome' = Winner
    /\ notices' = Append(notices, <<"source", "run", "step", Winner>>)
    /\ UNCHANGED <<vars, tick, hint, stopped, observed, released, sibling>>
Release ==
    /\ ~released /\ (closed \/ (Fault = "missing" /\ ~native))
    /\ released' = TRUE
    /\ UNCHANGED <<vars, tick, hint, stopped, observed, outcome, notices, sibling>>
Step == Clock \/ Reopen \/ SiblingFinish \/ StopError \/ OriginalCleanup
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
Custody == released => closed /\ ~unknown /\ ~native /\ outer = "safe"
Sticky == [][outcome = "pending" \/ UNCHANGED <<outcome, notices>>]_all
Decision == <> (outcome # "pending")
Independent == <> (sibling = "done")
PositiveRelease == closed ~> released
NoLateDrain == [][~(outcome = "Failed" /\ stopped = "clean" /\ ~released /\ released')]_all
NoDelayedPublication == ~(observed = "before" /\ tick = 2 /\ ~hint /\ outcome = "pending")
=============================================================================
