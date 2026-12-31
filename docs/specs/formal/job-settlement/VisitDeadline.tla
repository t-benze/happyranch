--------------------------- MODULE VisitDeadline ---------------------------
EXTENDS VisitJobWait
CONSTANT BorrowClose

\* Cut the clock down to before/due. SettlementDeadline checks the exact
\* observation boundary. Here the race is against a real second wait.
VARIABLES frozen, retired, due, decision, released, host
extra == <<frozen, retired, due, decision, released, host>>
all == <<vars, extra>>
Start == Init /\ frozen = <<>> /\ retired = FALSE /\ due = FALSE
         /\ decision = "none" /\ released = FALSE /\ host = "none"
(* A lost bind and finish still leave an expectation in the closed wait.
   The closure may precede the fence or be the original retirement after it. *)
WaitDependency ==
    IF phase = "reported" /\ phase' = "closed"
    THEN host' \in {"none", "expected"}
    ELSE IF phase' = "launched" THEN host' = "none" ELSE UNCHANGED host
HostReturn ==
    /\ host = "expected" /\ host' = "recovered"
    /\ UNCHANGED <<vars, frozen, retired, due, decision, released>>
\* CLOSED still names the attempt after loss of the expectation audit.
LoseExpectation ==
    /\ host = "expected" /\ host' = "stripped"
    /\ UNCHANGED <<vars, frozen, retired, due, decision, released>>
TrustAbsence == FALSE
IgnoreHost == FALSE
MissingExpectation == TRUE
Admission == <<generation, consumed, node>>
BeforeFence ==
    /\ control # "cancelling" /\ Next /\ WaitDependency
    /\ IF control' = "cancelling"
       THEN /\ frozen' = Admission
            /\ retired' = (closure = "closed" /\ phase \notin {"prepared", "bound"})
       ELSE UNCHANGED <<frozen, retired>>
    /\ UNCHANGED <<due, decision, released>>

\* Keep the actual admission predicates enabled for checking. A stale
\* publication, a late job or a restart cannot grant another SID.
Contender ==
    /\ Rediscover \/ Prepare \/ Consume \/ Launch \/ Advance \/ ReportWait
       \/ ReportNode \/ Resume \/ Hold \/ Restart \/ LoseHint
       \/ (\E j \in {1,2}: JobTerminal(j))
    /\ UNCHANGED extra

\* Bound still carries the closed receipt of the previous SID. Only the
\* current owner's positive close or reservation retirement suffices.
Retirement ==
    /\ ~retired
    /\ \/ CancelNativeClose \/ CloseWait \/ FailureOuterClose
       \/ (phase = "prepared" /\ UNCHANGED vars)
    /\ retired' = TRUE /\ WaitDependency
    /\ UNCHANGED <<frozen, due, decision, released>>
HostReady == host \in {"none", "recovered"}
OriginalReady == retired /\ closure = "closed" /\ jobs = {1,2} /\ HostReady
Drained == OriginalReady \/ ((IgnoreHost \/ (TrustAbsence /\ host = "stripped"))
                              /\ retired /\ closure = "closed" /\ jobs = {1,2})
Clear ==
    /\ ~released /\ (Drained \/ (BorrowClose /\ HostReady /\ closure = "closed" /\ jobs = {1,2}))
    /\ released' = TRUE
    /\ UNCHANGED <<vars, frozen, retired, due, decision, host>>
Clock ==
    /\ ~due /\ due' = TRUE
    /\ UNCHANGED <<vars, frozen, retired, decision, released, host>>
Writer ==
    /\ decision = "none"
    /\ IF due
       THEN /\ decision' = "Failed" /\ UNCHANGED vars
       ELSE /\ Drained /\ CancelClose /\ decision' = "Cancelled"
    /\ UNCHANGED <<frozen, retired, due, released, host>>
AfterFence ==
    /\ control = "cancelling"
    /\ Contender \/ Retirement \/ Clear \/ Clock \/ Writer
Step == BeforeFence \/ HostReturn \/ LoseExpectation \/ AfterFence \/ UNCHANGED all
DeadlineSpec == Start /\ [][Step]_all /\ WF_all(Clock /\ control = "cancelling")
                /\ WF_all(Writer /\ control = "cancelling") /\ WF_all(Clear)
FrozenAdmission ==
    frozen # <<>> => control = "cancelling" /\ Admission = frozen
                     /\ phase \notin {"final", "held"}
OriginalOnly == (released \/ decision = "Cancelled") => OriginalReady
NoNewLaunch ==
    [][control # "cancelling" \/ phase' \notin {"prepared", "bound", "launched"}
       \/ phase' = phase]_all
NoRevival == [][decision = "none" \/ UNCHANGED decision]_all
EventuallyDecided == (control = "cancelling") ~> (decision # "none")
EventualClear == (control = "cancelling" /\ Drained) ~> released
NoRotatedDrain ==
    [][~(generation = 2 /\ consumed = {1,2} /\ decision = "Failed" /\ ~released /\ released')]_all
=============================================================================
