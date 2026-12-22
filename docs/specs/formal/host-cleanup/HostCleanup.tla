--------------------------- MODULE HostCleanup ---------------------------
EXTENDS Naturals, Sequences, FiniteSets, TLC

CONSTANTS GlobalClear, EmptyActive, StaleRow, FiniteRetry
\* Definition override in drain-no-deferral.cfg keeps older negative configs valid.
DrainNoDeferral == FALSE
BrokenDrain == TRUE
CorrectDrain == FALSE
TaskWithoutClosure == FALSE
BrokenTaskClosure == TRUE
\* #2034: bounded pages progress through all frozen task history.
\* Overrides are confined to the companion factored lookup scenario.
LookupIgnoreAmbiguity == FALSE
LookupLongPending == FALSE
LookupLifetimeCeiling == FALSE
BrokenLookup == TRUE
BoundedLaunchProof(candidates, rows, complete, matches, beforeCutoff, latest) ==
    /\ (LookupIgnoreAmbiguity \/ (candidates = 1 /\ matches = 1))
    /\ complete /\ (~LookupLifetimeCeiling \/ rows <= 128) /\ beforeCutoff /\ latest
LookupResult(cutoffCaptured, candidates, rows, complete, matches, beforeCutoff, latest) ==
    IF ~cutoffCaptured \/ (candidates = 1 /\ ~complete) THEN "pending"
    ELSE IF BoundedLaunchProof(candidates, rows, complete, matches, beforeCutoff, latest)
         THEN "proven" ELSE "refused"
EvidenceRetry(quiescent, result) ==
    IF quiescent /\ result = "pending" /\ ~LookupLongPending THEN 1 ELSE 60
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
          raced, queue, lease, admitted, controlRetired, drainState, drainDeferred, taskState, taskClosure,
          binding
recoveryVars == <<phase, retry, observation, causes, history, lifecycle, finalRow,
          returned, inventory, environment, writes, restarted, excluded,
          raced, queue, lease, admitted, controlRetired, drainState, drainDeferred, taskState, taskClosure>>
vars == <<recoveryVars, binding>>

\* #2047 is a factored boundary scenario: two independent record causes, each
\* with one failed bind and at most one newer generation. Existing configs
\* freeze this state; BindingSpec freezes the recovery context instead.
BindRetireWithoutClear == FALSE
BindClearWithoutCompare == FALSE
BrokenBindRetirement == TRUE
BrokenBindCompare == TRUE
BindingRecords == {1, 2}
BindingInitial ==
    [phase |-> [r \in BindingRecords |-> "armed"],
     captured |-> [r \in BindingRecords |-> 0],
     causes |-> [r \in BindingRecords |-> 0],
     pending |-> {}, bumped |-> {}, clean |-> {}, admitted |-> FALSE]

Init ==
    /\ binding = BindingInitial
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

\* #1981. Discovery.tla expands this boundary for two same-session
\* attempts. 0 means absent. The last raise detects an intervening
\* generation even if another actor already cleared it.
DiscoveryMatches(captured, current) ==
    IF captured.active = 0 THEN current = captured
    ELSE current.active = captured.active

\* The native scenario abstracts a verified pass as three deliveries.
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

RecoveryNext == TaskLaterAttempt \/ TaskClose \/ TaskFail \/ DrainClose \/ DrainDefer \/ DrainReserve \/ Discover \/ AdvanceFinalRow \/ NewCauseGeneration \/ Restart
    \/ ExcludePriorDaemon \/ EnvironmentStep \/ WritesReady \/ RetireControl \/ Admit \/ Release
    \/ \E r \in Records: OriginalReturn(r) \/ Observe(r, 1) \/ Observe(r, 2) \/ Observe(r, 3)
           \/ Retry(r) \/ Publish(r) \/ Retire(r) \/ Unlink(r)

Next == RecoveryNext /\ UNCHANGED binding

\* Recovery subactions constrain only recoveryVars. Their ENABLED fairness
\* checks must use that tuple; Next separately freezes the binding scenario.
Spec == Init /\ [][Next]_vars
    /\ SF_recoveryVars(TaskClose) /\ WF_recoveryVars(TaskFail)
    /\ WF_recoveryVars(DrainClose) /\ WF_recoveryVars(DrainDefer) /\ WF_recoveryVars(DrainReserve)
    /\ WF_recoveryVars(Discover) /\ WF_recoveryVars(ExcludePriorDaemon)
    /\ WF_recoveryVars(Admit) /\ WF_recoveryVars(Release) /\ WF_recoveryVars(RetireControl)
    /\ \A r \in Records:
        /\ SF_recoveryVars(Observe(r, r))
        /\ WF_recoveryVars(Retry(r)) /\ WF_recoveryVars(Publish(r))
        /\ WF_recoveryVars(Retire(r)) /\ WF_recoveryVars(Unlink(r))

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

\* Failed bind latches the accountant's returned generation, not the durable
\* record generation. g=1 or 2 prevents treating the saved token as a constant.
BindingBind(r, g) ==
    /\ binding.phase[r] = "armed"
    /\ binding' = [binding EXCEPT !.phase[r] = "failed",
         !.captured[r] = g, !.causes[r] = g, !.pending = @ \cup {r}]
    /\ UNCHANGED recoveryVars

BindingBump(r) ==
    /\ binding.captured[r] > 0 /\ binding.causes[r] > 0
    /\ r \notin binding.bumped
    /\ binding' = [binding EXCEPT !.causes[r] = binding.captured[r] + 1,
                                 !.bumped = @ \cup {r}]
    /\ UNCHANGED recoveryVars

\* clean abstracts finished()'s quiescence AND complete remembered identities.
\* An unclean finish latches a recovery-owned newer cause before returned().
BindingFinish(r, clean) ==
    /\ binding.phase[r] = "failed"
    /\ binding' = [binding EXCEPT
         !.phase[r] = IF clean THEN "retiring" ELSE "unresolved",
         !.clean = IF clean THEN @ \cup {r} ELSE @,
         !.causes[r] = IF clean THEN @ ELSE binding.captured[r] + 1,
         !.bumped = IF clean THEN @ ELSE @ \cup {r}]
    /\ UNCHANGED recoveryVars

\* returned() pops the token even if retire raises. Only successful durable
\* retirement can compare-clear that token; failure leaves the record/cause.
BindingReturned(r, retireOK) ==
    /\ binding.phase[r] = "retiring" /\ r \in binding.pending
    /\ binding' = [binding EXCEPT
         !.phase[r] = IF retireOK THEN "gone" ELSE "retire_failed",
         !.pending = @ \ {r},
         !.causes[r] = IF retireOK /\ ~BindRetireWithoutClear /\
                            (BindClearWithoutCompare \/ @ = binding.captured[r])
                      THEN 0 ELSE @]
    /\ UNCHANGED recoveryVars

BindingRecoveryHandoff(r) ==
    /\ binding.phase[r] = "unresolved" /\ r \in binding.pending
    /\ binding' = [binding EXCEPT !.phase[r] = "recovery", !.pending = @ \ {r}]
    /\ UNCHANGED recoveryVars

BindingAllGone == \A r \in BindingRecords: binding.phase[r] = "gone"
BindingAllClear == \A r \in BindingRecords: binding.causes[r] = 0
BindingAdmit ==
    /\ BindingAllGone /\ BindingAllClear /\ ~binding.admitted
    /\ binding' = [binding EXCEPT !.admitted = TRUE]
    /\ UNCHANGED recoveryVars

BindingNext == BindingAdmit \/ \E r \in BindingRecords:
    BindingBump(r) \/ BindingRecoveryHandoff(r)
    \/ (\E g \in 1..2: BindingBind(r, g))
    \/ (\E clean \in BOOLEAN: BindingFinish(r, clean))
    \/ (\E retireOK \in BOOLEAN: BindingReturned(r, retireOK))

BindingSpec == Init /\ [][BindingNext]_vars /\ WF_vars(BindingAdmit)
    /\ \A r \in BindingRecords:
         /\ WF_vars(\E g \in 1..2: BindingBind(r, g))
         /\ WF_vars(\E clean \in BOOLEAN: BindingFinish(r, clean))
         /\ WF_vars(\E retireOK \in BOOLEAN: BindingReturned(r, retireOK))
         /\ WF_vars(BindingRecoveryHandoff(r))

BindingTypeOK ==
    /\ binding \in [phase : [BindingRecords ->
           {"armed", "failed", "retiring", "unresolved", "recovery", "retire_failed", "gone"}],
         captured : [BindingRecords -> 0..2], causes : [BindingRecords -> 0..3],
         pending : SUBSET BindingRecords, bumped : SUBSET BindingRecords,
         clean : SUBSET BindingRecords, admitted : BOOLEAN]
    /\ \A r \in BindingRecords:
         /\ (binding.phase[r] = "armed") = (binding.captured[r] = 0)
         /\ (r \in binding.pending) =
               (binding.phase[r] \in {"failed", "retiring", "unresolved"})

BindingOutstandingCauses == \A r \in BindingRecords:
    binding.phase[r] \notin {"armed", "gone"} =>
        binding.causes[r] >= binding.captured[r] /\ binding.causes[r] > 0
BindingNewGenerationPreserved == \A r \in binding.bumped:
    binding.causes[r] = binding.captured[r] + 1
BindingRetirementSound == \A r \in BindingRecords:
    binding.phase[r] \in {"gone", "retire_failed"} => r \in binding.clean
BindingUncleanRecoveryOwned == \A r \in BindingRecords:
    binding.phase[r] \in {"unresolved", "recovery"} =>
        r \in binding.bumped /\ r \notin binding.clean
BindingAdmissionSafe == binding.admitted => BindingAllGone /\ BindingAllClear
BindingRetireFailurePreserves == [][
    (\E r \in BindingRecords:
        binding.phase[r] = "retiring" /\ binding'.phase[r] = "retire_failed")
    => binding'.causes = binding.causes]_vars

\* No promise for failed retirement, unclean finish or a newer cause. Once
\* every record really retired and no newer cause exists, admission must open.
BindingAdmissionRecovery ==
    (<>[](BindingAllGone /\ binding.bumped = {})) => <>binding.admitted
=============================================================================
