--------------------------- MODULE LiveCapacity ---------------------------
EXTENDS Naturals, FiniteSets
CONSTANTS SplitPublish, SkipGrantCheck, DropOnRefusal

\* Five running tasks and five other leases remain. Two more tasks can
\* dequeue, wait, run and spend one retry. Either whole pair fits only six.
Old == <<6, 13>>
New == <<8, 11>>
Ids == {"a", "b"}
VARIABLES pair, target, stage, phase, spent, stopped, worker
vars == <<pair, target, stage, phase, spent, stopped, worker>>
Busy == {i \in Ids : phase[i] \in {"wait", "run", "sleep", "unknown"}}
Running == {i \in Ids : phase[i] = "run"}

Init ==
    /\ pair \in {Old, New}
    /\ target = IF pair = Old THEN New ELSE Old
    /\ stage = "saving"
    /\ phase = [i \in Ids |-> "queued"]
    /\ spent = {}
    /\ stopped = FALSE
    /\ worker = "idle"

Publish ==
    /\ stage = "saving" /\ ~stopped
    /\ pair' = IF SplitPublish THEN <<8, 13>> ELSE target
    /\ stage' = IF SplitPublish THEN "mixed" ELSE "saved"
    /\ UNCHANGED <<target, phase, spent, stopped, worker>>

Complete ==
    /\ stage = "mixed" /\ pair' = target /\ stage' = "saved"
    /\ UNCHANGED <<target, phase, spent, stopped, worker>>

Move(i, dest) ==
    /\ phase' = [phase EXCEPT ![i] = dest]
    /\ UNCHANGED <<pair, target, stage, stopped, worker>>

\* Scale the six-worker lookahead down to one for two competing IDs.
Room(i) ==
    /\ ~stopped /\ phase[i] = "queued"
    /\ Cardinality(Busy) + 5 < pair[1]
    /\ Cardinality(Busy) < Cardinality(Running) + 1

Start(i) ==
    /\ Room(i) /\ worker # "ready"
    /\ worker' \in {"ready", "refused"}
    /\ phase' = IF DropOnRefusal /\ worker' = "refused"
                THEN [phase EXCEPT ![i] = "done"] ELSE phase
    /\ UNCHANGED <<pair, target, stage, spent, stopped>>

Dequeue(i) ==
    /\ Room(i) /\ worker = "ready"
    /\ worker' = "idle"
    /\ phase' = [phase EXCEPT ![i] = "wait"]
    /\ UNCHANGED <<pair, target, stage, spent, stopped>>

Uncertain(i) ==
    /\ phase[i] = "wait" /\ i \notin spent
    /\ Move(i, "unknown") /\ UNCHANGED spent

Grant(i) ==
    /\ ~stopped /\ phase[i] = "wait"
    /\ Cardinality(Running) + 10 < pair[2]
    /\ SkipGrantCheck \/ Cardinality(Running) + 5 < pair[1]
    /\ Move(i, "run") /\ UNCHANGED spent

Failed429(i) ==
    /\ ~stopped /\ phase[i] = "run" /\ i \notin spent
    /\ Move(i, "sleep") /\ spent' = spent \cup {i}

Reenter(i) ==
    /\ ~stopped /\ phase[i] = "sleep"
    /\ Move(i, "wait") /\ UNCHANGED spent

Retire(i) ==
    /\ phase[i] \notin {"done", "unknown"}
    /\ Move(i, "done") /\ UNCHANGED spent

Stop ==
    /\ ~stopped /\ stopped' = TRUE
    /\ UNCHANGED <<pair, target, stage, phase, spent, worker>>

Next == Publish \/ Complete \/ Stop \/
    (\E i \in Ids : Start(i) \/ Dequeue(i) \/ Uncertain(i) \/ Grant(i) \/ Failed429(i) \/ Reenter(i) \/ Retire(i))
Spec == Init /\ [][Next]_vars
NoSeventhGrant == Cardinality(Running) <= 1
ReleaseBeforeBackoff ==
    \A i \in Ids : phase[i] = "sleep" => (i \in spent /\ i \notin Running /\ i \in Busy)
KeepPending == [][(worker # "refused" /\ worker' = "refused") => phase' = phase]_vars
KeepUnknown == [][\A i \in Ids : phase[i] = "unknown" => phase'[i] = "unknown"]_vars
BoundStarts == [][Cardinality(Busy') > Cardinality(Busy) =>
    (worker = "ready" /\ Cardinality(Busy) < Cardinality(Running) + 1)]_vars
NoResurrection == [][\A i \in Ids : phase[i] = "done" => phase'[i] = "done"]_vars
NoLateGrant == [][stopped => Running' \subseteq Running]_vars
=============================================================================
