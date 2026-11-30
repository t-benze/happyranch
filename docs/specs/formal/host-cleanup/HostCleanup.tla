--------------------------- MODULE HostCleanup ---------------------------
EXTENDS Naturals, Sequences, FiniteSets, TLC

CONSTANTS GlobalClear, EmptyActive, StaleRow, FiniteRetry
\* Definition override in drain-no-deferral.cfg keeps older negative configs valid.
DrainNoDeferral == FALSE
BrokenDrain == TRUE
CorrectDrain == FALSE
TaskWithoutClosure == FALSE
BrokenTaskClosure == TRUE
Records == {1, 2, 3}
ThreadRecords == {1, 2}
Cap == 5
\* Quotient the four intermediate delays: only first and saturated index matter.
RetryIndices == {0, Cap}
Delays == <<1, 2, 5, 10, 30, 60>>
Phases == {"due", "observed", "published", "retiring", "gone"}
Owner(r) == [org |-> 1, thread |-> IF r \in ThreadRecords THEN 1 ELSE 0,
             task |-> IF r = 3 THEN 1 ELSE 0,
             agent |-> IF r = 3 THEN 2 ELSE 1, invocation |-> IF r \in ThreadRecords THEN 1 ELSE 0, sid |-> IF r = 3 THEN 2 ELSE 1,
             preparation |-> IF r = 3 THEN 2 ELSE 1, attempt |-> r, record |-> r, target |-> r]
Row(n) == [id |-> n, attempts |-> ThreadRecords, failedCleanup |-> {1}]
NoObservation == [row |-> 0, owner |-> Owner(1), terminal |-> FALSE,
                  empty |-> FALSE, readable |-> FALSE]

VARIABLES phase, retry, observation, causes, history, lifecycle, finalRow,
          returned, inventory, environment, writes, restarted, excluded,
          raced, queue, lease, admitted, controlRetired, drainState, drainDeferred, taskState, taskClosure
vars == <<phase, retry, observation, causes, history, lifecycle, finalRow,
          returned, inventory, environment, writes, restarted, excluded,
          raced, queue, lease, admitted, controlRetired, drainState, drainDeferred, taskState, taskClosure>>

Init ==
    /\ phase = [r \in Records |-> "due"]
    /\ retry = [r \in Records |-> 0]
    /\ observation = [r \in Records |-> NoObservation]
    /\ causes = [r \in Records |-> 1]
    /\ history = <<>>
    /\ lifecycle = <<Row(1)>> /\ finalRow = 1
    /\ returned = [r \in Records |-> 0]
    /\ inventory = 0 /\ environment = 0 /\ writes = FALSE
    /\ restarted = FALSE /\ excluded = FALSE /\ raced = FALSE
    /\ drainState = 0 /\ drainDeferred = FALSE
    /\ taskState \in {"stranded", "later_live"} /\ taskClosure = FALSE
    /\ queue = <<1, 2>> /\ lease = 0 /\ admitted = <<>> /\ controlRetired = FALSE

\* A starts empty-active. B starts populated, then unreadable, then clean.
\* Environment may stutter forever at either unsafe stage.
NativeTerminal(r) == IF r = 1 THEN environment >= 1 ELSE environment = 2
NativeEmpty(r) == r = 1 \/ environment >= 1
NativeReadable(r) == r = 1 \/ environment # 1
Good(r) ==
    /\ observation[r].owner = Owner(r)
    /\ observation[r].readable /\ observation[r].empty
    /\ (observation[r].terminal \/ EmptyActive)
SelectedRow(r) == IF r \in ThreadRecords THEN finalRow ELSE 1
ExactRow(r) == observation[r].row = SelectedRow(r)
ProducerClosed(r) == IF r = 3
    THEN TaskWithoutClosure \/ (taskClosure /\ taskState = "terminal" /\ excluded)
    ELSE returned[r] = 2 /\ (~restarted \/ excluded)
FactFor(f, r, row) == f.owner = Owner(r) /\ f.row = row
Covered(r) == \E i \in 1..Len(history):
    history[i].owner = Owner(r) /\ (StaleRow \/ history[i].row = SelectedRow(r))
FreshCovered(r) == \E i \in 1..Len(history): FactFor(history[i], r, SelectedRow(r))
AllGone == \A r \in Records: phase[r] = "gone"
AllClear == \A r \in Records: causes[r] = 0

Discover ==
    /\ inventory < 3 /\ inventory' = inventory + 1
    /\ UNCHANGED <<taskState, taskClosure, drainState, drainDeferred, phase, retry, observation, causes, history, lifecycle,
        finalRow, returned, environment, writes, restarted, excluded, raced,
        queue, lease, admitted, controlRetired>>

Observe(r, identity) ==
    /\ r <= inventory /\ phase[r] = "due"
    /\ (~FiniteRetry \/ retry[r] < Cap)
    /\ phase' = [phase EXCEPT ![r] = "observed"]
    /\ observation' = [observation EXCEPT ![r] =
          [row |-> SelectedRow(r), owner |-> Owner(identity),
           terminal |-> NativeTerminal(r), empty |-> NativeEmpty(r),
           readable |-> NativeReadable(r)]]
    /\ UNCHANGED <<taskState, taskClosure, drainState, drainDeferred, retry, causes, history, lifecycle, finalRow, returned,
        inventory, environment, writes, restarted, excluded, raced,
        queue, lease, admitted, controlRetired>>

Retry(r) ==
    /\ \/ phase[r] = "observed" /\
           (~Good(r) \/ ~ProducerClosed(r) \/ ~writes \/ ~ExactRow(r))
       \/ phase[r] \in {"published", "retiring"} /\ ~Covered(r)
    /\ phase' = [phase EXCEPT ![r] = "due"]
    /\ observation' = [observation EXCEPT ![r] = NoObservation]
    /\ retry' = [retry EXCEPT ![r] = Cap]
    /\ UNCHANGED <<taskState, taskClosure, drainState, drainDeferred, causes, history, lifecycle, finalRow, returned,
        inventory, environment, writes, restarted, excluded, raced,
        queue, lease, admitted, controlRetired>>

Publish(r) ==
    /\ phase[r] = "observed" /\ Good(r) /\ ProducerClosed(r) /\ writes
    /\ (StaleRow \/ ExactRow(r))
    /\ history' = IF \E i \in 1..Len(history):
             FactFor(history[i], r, observation[r].row)
          THEN history ELSE Append(history, observation[r])
    /\ phase' = [phase EXCEPT ![r] = "published"]
    /\ observation' = [observation EXCEPT ![r] = NoObservation]
    /\ UNCHANGED <<taskState, taskClosure, drainState, drainDeferred, retry, causes, lifecycle, finalRow, returned,
        inventory, environment, writes, restarted, excluded, raced,
        queue, lease, admitted, controlRetired>>

Retire(r) ==
    /\ phase[r] = "published" /\ Covered(r) /\ ProducerClosed(r) /\ writes
    /\ phase' = [phase EXCEPT ![r] = "retiring"]
    /\ UNCHANGED <<taskState, taskClosure, drainState, drainDeferred, retry, observation, causes, history, lifecycle, finalRow,
        returned, inventory, environment, writes, restarted, excluded, raced,
        queue, lease, admitted, controlRetired>>

Unlink(r) ==
    /\ phase[r] = "retiring" /\ Covered(r) /\ ProducerClosed(r) /\ writes
    /\ phase' = [phase EXCEPT ![r] = "gone"]
    \* The record captured generation 1. A newer generation stays fenced.
    /\ causes' = IF GlobalClear THEN [s \in Records |-> 0]
          ELSE [causes EXCEPT ![r] = IF @ = 1 THEN 0 ELSE @]
    /\ UNCHANGED <<taskState, taskClosure, drainState, drainDeferred, retry, observation, history, lifecycle, finalRow, returned,
        inventory, environment, writes, restarted, excluded, raced,
        queue, lease, admitted, controlRetired>>

AdvanceFinalRow ==
    \* Race before unlink; unexplained post-retirement rows are outside this bound.
    /\ finalRow = 1 /\ \A r \in ThreadRecords: phase[r] # "gone"
    /\ finalRow' = 2 /\ lifecycle' = Append(lifecycle, Row(2))
    /\ controlRetired' = FALSE
    /\ UNCHANGED <<taskState, taskClosure, drainState, drainDeferred, phase, retry, observation, causes, history, returned,
        inventory, environment, writes, restarted, excluded, raced,
        queue, lease, admitted>>

NewCauseGeneration ==
    /\ ~raced /\ causes[1] = 1
    /\ raced' = TRUE /\ causes' = [causes EXCEPT ![1] = 2]
    /\ UNCHANGED <<taskState, taskClosure, drainState, drainDeferred, phase, retry, observation, history, lifecycle, finalRow,
        returned, inventory, environment, writes, restarted, excluded,
        queue, lease, admitted, controlRetired>>

Restart ==
    /\ ~restarted /\ restarted' = TRUE /\ excluded' = FALSE /\ inventory' = 0
    /\ controlRetired' = controlRetired
    /\ phase' = [r \in Records |-> IF phase[r] = "gone" THEN "gone" ELSE "due"]
    /\ observation' = [r \in Records |-> NoObservation]
    /\ causes' = [r \in Records |-> IF phase[r] # "gone" /\ causes[r] = 0
                   THEN 1 ELSE causes[r]]
    /\ UNCHANGED <<taskState, taskClosure, drainState, drainDeferred, retry, history, lifecycle, finalRow, returned, environment,
        writes, raced, queue, lease, admitted>>

ExcludePriorDaemon ==
    /\ restarted /\ ~excluded /\ excluded' = TRUE
    /\ UNCHANGED <<taskState, taskClosure, drainState, drainDeferred, phase, retry, observation, causes, history, lifecycle,
        finalRow, returned, inventory, environment, writes, restarted, raced,
        queue, lease, admitted, controlRetired>>

OriginalReturn(r) ==
    \* 1 = original worker tail returned; 2 = stop dispatch/effects also closed.
    /\ r \in ThreadRecords /\ returned[r] < 2 /\ returned' = [returned EXCEPT ![r] = @ + 1]
    /\ UNCHANGED <<taskState, taskClosure, drainState, drainDeferred, phase, retry, observation, causes, history, lifecycle,
        finalRow, inventory, environment, writes, restarted, excluded, raced,
        queue, lease, admitted, controlRetired>>

EnvironmentStep ==
    /\ environment < 2 /\ environment' = environment + 1
    /\ UNCHANGED <<taskState, taskClosure, drainState, drainDeferred, phase, retry, observation, causes, history, lifecycle,
        finalRow, returned, inventory, writes, restarted, excluded, raced,
        queue, lease, admitted, controlRetired>>

WritesReady ==
    /\ ~writes /\ writes' = TRUE
    /\ UNCHANGED <<taskState, taskClosure, drainState, drainDeferred, phase, retry, observation, causes, history, lifecycle,
        finalRow, returned, inventory, environment, restarted, excluded, raced,
        queue, lease, admitted, controlRetired>>

RetireControl ==
    /\ ~controlRetired /\ (\A r \in ThreadRecords: Covered(r) /\ ProducerClosed(r))
    /\ controlRetired' = TRUE
    /\ UNCHANGED <<taskState, taskClosure, drainState, drainDeferred, phase, retry, observation, causes, history, lifecycle,
        finalRow, returned, inventory, environment, writes, restarted, excluded,
        raced, queue, lease, admitted>>

Admit ==
    /\ inventory = 3 /\ AllClear /\ AllGone /\ controlRetired /\ lease = 0 /\ Len(queue) > 0
    /\ lease' = Head(queue) /\ admitted' = Append(admitted, Head(queue))
    /\ queue' = Tail(queue)
    /\ UNCHANGED <<taskState, taskClosure, drainState, drainDeferred, phase, retry, observation, causes, history, lifecycle,
        finalRow, returned, inventory, environment, writes, restarted, excluded, raced, controlRetired>>

Release ==
    /\ lease # 0 /\ lease' = 0
    /\ UNCHANGED <<taskState, taskClosure, drainState, drainDeferred, phase, retry, observation, causes, history, lifecycle,
        finalRow, returned, inventory, environment, writes, restarted, excluded,
        raced, queue, admitted, controlRetired>>

\* A distinct pending TASK_FOLLOWUP has no native attempt. State 1 represents
\* original callable/dispatch join plus positive repository-preparation closure
\* and its durable exact-row certificate, before the ordinary deferral append.
DrainClose ==
    /\ drainState = 0 /\ (\A r \in ThreadRecords: returned[r] = 2)
    /\ drainState' = 1
    /\ UNCHANGED <<taskState, taskClosure, phase, retry, observation, causes, history, lifecycle, finalRow,
        returned, inventory, environment, writes, restarted, excluded, raced,
        queue, lease, admitted, controlRetired, drainDeferred>>
DrainDefer ==
    /\ drainState = 1 /\ writes /\ (~restarted \/ excluded)
    /\ drainState' = 2 /\ drainDeferred' = ~DrainNoDeferral
    /\ UNCHANGED <<taskState, taskClosure, phase, retry, observation, causes, history, lifecycle, finalRow,
        returned, inventory, environment, writes, restarted, excluded, raced,
        queue, lease, admitted, controlRetired>>
DrainReserve ==
    /\ drainState = 2 /\ (drainDeferred \/ DrainNoDeferral)
    /\ drainState' = 3
    /\ UNCHANGED <<taskState, taskClosure, phase, retry, observation, causes, history, lifecycle, finalRow,
        returned, inventory, environment, writes, restarted, excluded, raced,
        queue, lease, admitted, controlRetired, drainDeferred>>

\* A separate task owner uses only a pre-admission captured launch boundary.
\* later_live represents a row/attempt mismatch at startup; no absence of the
\* old native target can close that current different producer.
TaskClose ==
    /\ ~taskClosure /\ taskState = "stranded" /\ excluded /\ writes
    /\ phase[3] = "observed" /\ Good(3) /\ ExactRow(3)
    /\ taskClosure' = TRUE
    /\ UNCHANGED <<taskState, phase, retry, observation, causes, history, lifecycle,
        finalRow, returned, inventory, environment, writes, restarted, excluded,
        raced, queue, lease, admitted, controlRetired, drainState, drainDeferred>>
TaskFail ==
    /\ taskClosure /\ taskState = "stranded" /\ taskState' = "terminal"
    /\ UNCHANGED <<taskClosure, phase, retry, observation, causes, history, lifecycle,
        finalRow, returned, inventory, environment, writes, restarted, excluded,
        raced, queue, lease, admitted, controlRetired, drainState, drainDeferred>>

TaskLaterAttempt ==
    /\ taskState = "stranded" /\ taskState' = "later_live"
    /\ UNCHANGED <<taskClosure, phase, retry, observation, causes, history, lifecycle,
        finalRow, returned, inventory, environment, writes, restarted, excluded,
        raced, queue, lease, admitted, controlRetired, drainState, drainDeferred>>

Next == TaskLaterAttempt \/ TaskClose \/ TaskFail \/ DrainClose \/ DrainDefer \/ DrainReserve \/ Discover \/ AdvanceFinalRow \/ NewCauseGeneration \/ Restart
    \/ ExcludePriorDaemon \/ EnvironmentStep \/ WritesReady \/ RetireControl \/ Admit \/ Release
    \/ \E r \in Records: OriginalReturn(r) \/ Observe(r, 1) \/ Observe(r, 2) \/ Observe(r, 3)
           \/ Retry(r) \/ Publish(r) \/ Retire(r) \/ Unlink(r)

Spec == Init /\ [][Next]_vars
    /\ SF_vars(TaskClose) /\ WF_vars(TaskFail)
    /\ WF_vars(DrainClose) /\ WF_vars(DrainDefer) /\ WF_vars(DrainReserve)
    /\ WF_vars(Discover) /\ WF_vars(ExcludePriorDaemon)
    /\ WF_vars(Admit) /\ WF_vars(Release) /\ WF_vars(RetireControl)
    /\ \A r \in Records:
        /\ SF_vars(Observe(r, r))
        /\ WF_vars(Retry(r)) /\ WF_vars(Publish(r))
        /\ WF_vars(Retire(r)) /\ WF_vars(Unlink(r))

TypeOK ==
    /\ taskState \in {"stranded", "later_live", "terminal"} /\ taskClosure \in BOOLEAN
    /\ drainState \in 0..3 /\ drainDeferred \in BOOLEAN
    /\ phase \in [Records -> Phases] /\ retry \in [Records -> RetryIndices]
    /\ observation \in [Records -> [row : 0..2, owner : {Owner(1), Owner(2), Owner(3)},
        terminal : BOOLEAN, empty : BOOLEAN, readable : BOOLEAN]]
    /\ causes \in [Records -> 0..2] /\ returned \in [Records -> 0..2]
    /\ inventory \in 0..3 /\ environment \in 0..2 /\ finalRow \in 1..2
    /\ writes \in BOOLEAN /\ restarted \in BOOLEAN /\ excluded \in BOOLEAN
    /\ raced \in BOOLEAN /\ controlRetired \in BOOLEAN /\ lease \in 0..2
    /\ history \in Seq([row : 1..2, owner : {Owner(1), Owner(2), Owner(3)},
                         terminal : BOOLEAN, empty : BOOLEAN, readable : BOOLEAN])
    /\ Len(history) <= 5
    /\ lifecycle = IF finalRow = 1 THEN <<Row(1)>> ELSE <<Row(1), Row(2)>>
    /\ admitted \in {<<>>, <<1>>, <<1, 2>>}
    /\ queue = SubSeq(<<1, 2>>, Len(admitted) + 1, 2)

RequiredCauses == \A r \in Records: phase[r] # "gone" => causes[r] # 0
NewGenerationPreserved == raced => causes[1] = 2
NativeProofSound == \A i \in 1..Len(history):
    history[i].terminal /\ history[i].empty /\ history[i].readable
Identity == \A i \in 1..Len(history):
    history[i].owner = Owner(history[i].owner.record)
ExactFinalRowRetirement == \A r \in Records: phase[r] = "gone" => FreshCovered(r)
ControlCoverage == controlRetired => (\A r \in ThreadRecords: FreshCovered(r) /\ returned[r] = 2)
NoConcurrentLiveTask == Len(admitted) > 0 => taskClosure /\ taskState = "terminal"
NoAdmissionWithoutProof == Len(admitted) > 0 =>
    controlRetired /\ AllGone /\ AllClear /\ (\A r \in Records: FreshCovered(r) /\ (IF r \in ThreadRecords THEN returned[r] = 2 ELSE taskClosure /\ taskState = "terminal"))
DrainDeferral == drainState = 3 => drainDeferred
FIFO == admitted = SubSeq(<<1, 2>>, 1, Len(admitted))
Prefix(a, b) == Len(a) <= Len(b) /\ a = SubSeq(b, 1, Len(a))
AppendOnly == [][Prefix(history, history') /\ Prefix(lifecycle, lifecycle')]_vars

\* No fairness forces nature, original owners or storage to become ready.
\* A survivor/unreadable census, unreturned owner or independent new cause
\* can therefore keep admission blocked forever without violating Recovery.
Ready == taskState # "later_live" /\ excluded /\ environment = 2 /\ writes /\ ~raced /\
         (\A r \in ThreadRecords: returned[r] = 2)
Recovery == (<>[]Ready) => <>(AllGone /\ admitted = <<1, 2>> /\ drainState = 3)
=============================================================================
