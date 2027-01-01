--------------------------- MODULE LiveCapacity ---------------------------
EXTENDS Naturals, FiniteSets
CONSTANTS SplitPublish, SkipGrantCheck, DropOnRefusal, StallOnHeld

\* Five running tasks and five other leases remain. Two more tasks can
\* dequeue, wait, run and spend one retry. Either whole pair fits only six.
Old == <<6, 13>>
New == <<8, 11>>
Ids == {"a", "b"}
VARIABLES pair, target, stage, phase, spent, stopped, worker, held
vars == <<pair, target, stage, phase, spent, stopped, worker, held>>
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
    /\ held = FALSE

\* Beta precedes alpha. A beta hold can arrive before or after dequeue.
ChangeHold ==
    /\ ~stopped /\ held' = ~held
    /\ UNCHANGED <<pair, target, stage, phase, spent, stopped, worker>>

Publish ==
    /\ stage = "saving" /\ ~stopped
    /\ pair' = IF SplitPublish THEN <<8, 13>> ELSE target
    /\ stage' = IF SplitPublish THEN "mixed" ELSE "saved"
    /\ UNCHANGED <<target, phase, spent, stopped, worker, held>>

Complete ==
    /\ stage = "mixed" /\ pair' = target /\ stage' = "saved"
    /\ UNCHANGED <<target, phase, spent, stopped, worker, held>>

Move(i, dest) ==
    /\ phase' = [phase EXCEPT ![i] = dest]
    /\ UNCHANGED <<pair, target, stage, stopped, worker, held>>

\* Scale the six-worker lookahead down to one for two competing IDs.
HostRoom == Cardinality(Running) + 10 < pair[2]
Covered(i) == held /\ i = "b"
WaitingHeld == held /\ phase["b"] = "wait"
Credit == IF WaitingHeld /\ HostRoom /\ ~StallOnHeld THEN 1 ELSE 0
Room(i) ==
    /\ ~stopped /\ phase[i] = "queued" /\ ~Covered(i)
    /\ i = "b" \/ held \/ phase["b"] # "queued"
    /\ Cardinality(Busy) + 5 < pair[1]
    /\ Cardinality(Busy) < Cardinality(Running) + 1 + Credit

Start(i) ==
    /\ Room(i) /\ worker # "ready"
    /\ worker' \in {"ready", "refused"}
    /\ phase' = IF DropOnRefusal /\ worker' = "refused"
                THEN [phase EXCEPT ![i] = "done"] ELSE phase
    /\ UNCHANGED <<pair, target, stage, spent, stopped, held>>

Dequeue(i) ==
    /\ Room(i) /\ worker = "ready"
    /\ worker' = "idle"
    /\ phase' = [phase EXCEPT ![i] = "wait"]
    /\ UNCHANGED <<pair, target, stage, spent, stopped, held>>

Uncertain(i) ==
    /\ phase[i] = "wait" /\ i \notin spent
    /\ Move(i, "unknown") /\ UNCHANGED spent

Grant(i) ==
    /\ ~stopped /\ phase[i] = "wait"
    /\ HostRoom /\ ~Covered(i)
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
    /\ UNCHANGED <<pair, target, stage, phase, spent, worker, held>>

Next == ChangeHold \/ Publish \/ Complete \/ Stop \/
    (\E i \in Ids : Start(i) \/ Dequeue(i) \/ Uncertain(i) \/ Grant(i) \/ Failed429(i) \/ Reenter(i) \/ Retire(i))
Spec == Init /\ [][Next]_vars
NoSeventhGrant == Cardinality(Running) <= 1
ReleaseBeforeBackoff ==
    \A i \in Ids : phase[i] = "sleep" => (i \in spent /\ i \notin Running /\ i \in Busy)
KeepPending == [][(worker # "refused" /\ worker' = "refused") => phase' = phase]_vars
KeepUnknown == [][\A i \in Ids : phase[i] = "unknown" => phase'[i] = "unknown"]_vars
BoundStarts == [][Cardinality(Busy') > Cardinality(Busy) =>
    (worker = "ready" /\ Cardinality(Busy) + 5 < pair[1] /\
     (Cardinality(Busy) < Cardinality(Running) + 1 \/
      (WaitingHeld /\ HostRoom /\ Cardinality(Busy) = Cardinality(Running) + 1)))]_vars
NoHeldStart == [][held => "b" \notin ((Busy' \ Busy) \cup (Running' \ Running))]_vars
\* An enabled step, not a claim of fair scheduling or native success.
NoScopedStall ==
    (~stopped /\ held /\ phase["b"] \in {"queued", "wait"} /\ phase["a"] = "queued"
     /\ HostRoom /\ Cardinality(Busy) + 5 < pair[1])
    => ENABLED (Start("a") \/ Dequeue("a"))
NoResurrection == [][\A i \in Ids : phase[i] = "done" => phase'[i] = "done"]_vars
NoLateGrant == [][stopped => Running' \subseteq Running]_vars
=============================================================================
