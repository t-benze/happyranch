--------------------------- MODULE LiveCapacity ---------------------------
EXTENDS Naturals, FiniteSets
CONSTANTS SplitPublish, SkipGrantCheck, DropOnRefusal, StallOnHeld, DropRetryIdentity, DropRetryWake

\* Five running tasks and five other leases remain. Three more tasks can
\* dequeue, wait, run and spend one retry. Either whole pair fits only six.
Old == <<6, 13>>
New == <<8, 11>>
Ids == {"a", "b", "c"}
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
    /\ held = {}

\* A parked pump still owns its warmed runner.
Wake == worker' = IF worker = "parked" THEN "ready" ELSE worker

\* Two different holds may arrive after their respective dequeues.
ChangeHold ==
    /\ ~stopped
    /\ \E i \in {"b", "c"} : held' = IF i \in held THEN held \ {i} ELSE held \cup {i}
    /\ Wake /\ UNCHANGED <<pair, target, stage, phase, spent, stopped>>

Publish ==
    /\ stage = "saving" /\ ~stopped
    /\ pair' = IF SplitPublish THEN <<8, 13>> ELSE target
    /\ stage' = IF SplitPublish THEN "mixed" ELSE "saved"
    /\ Wake /\ UNCHANGED <<target, phase, spent, stopped, held>>

Complete ==
    /\ stage = "mixed" /\ pair' = target /\ stage' = "saved"
    /\ Wake /\ UNCHANGED <<target, phase, spent, stopped, held>>

Move(i, dest) ==
    /\ phase' = [phase EXCEPT ![i] = dest]
    /\ IF dest = "done" THEN Wake ELSE UNCHANGED worker
    /\ UNCHANGED <<pair, target, stage, stopped, held>>

\* Scale six speculative positions to one, with one possible replacement.
\* B before C before A. A may be rediscovered. A third handoff cannot
\* recursively create a fourth owner in this bounded population.
HostRoom == Cardinality(Running) + 10 < pair[2]
Covered(i) == i \in held
Earlier(i) == CASE i = "b" -> {} [] i = "c" -> {"b"} [] OTHER -> {"b", "c"}
First(i) == \A j \in Earlier(i) : phase[j] # "queued" \/ Covered(j)
WaitingHeld == {i \in held : phase[i] = "wait"}
Ahead == Busy \ Running
Speculate == Cardinality(Ahead) < 1 + (IF WaitingHeld # {} /\ HostRoom THEN 1 ELSE 0)
\* A rediscovered due owner (queued and spent) needs its original identity
\* for the confirmed turn. Ordinary speculation can still prepare it.
Recognized(i) == i \notin spent \/ ~DropRetryIdentity
Handoff(i) == ~StallOnHeld /\ HostRoom /\ Ahead = WaitingHeld /\ Recognized(i)
Room(i) ==
    /\ ~stopped /\ worker # "parked" /\ phase[i] \in {"queued", "due"} /\ ~Covered(i) /\ First(i)
    /\ Cardinality(Busy) + 5 < pair[1]
    /\ Speculate \/ Handoff(i)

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

\* Interruption during backoff. Only the last delivery can rejoin the
\* tail, either due or early. Both retain the same owner and spent budget.
Rediscover ==
    /\ ~stopped /\ phase["a"] = "sleep"
    /\ (Move("a", "queued") \/ Move("a", "early")) /\ UNCHANGED spent

\* Successful warmup and an inconclusive read in the confirmed-only turn.
ReadEarly ==
    /\ ~stopped /\ phase["a"] = "early" /\ worker # "parked"
    /\ WaitingHeld = {"b", "c"} /\ HostRoom /\ Cardinality(Busy) + 5 < pair[1]
    /\ worker' = "parked"
    /\ UNCHANGED <<pair, target, stage, phase, spent, stopped, held>>

\* Time alone does not wake the pump. "due" is still pending, awaiting
\* rediscovery. With an awake pump the next selection can already see it.
Deadline ==
    /\ ~stopped /\ phase["a"] = "early"
    /\ Move("a", IF worker = "parked" THEN "due" ELSE "queued")
    /\ UNCHANGED spent

NotifyPending ==
    /\ ~stopped /\ phase["a"] = "due"
    /\ phase' = [phase EXCEPT !["a"] = "queued"]
    /\ IF DropRetryWake THEN UNCHANGED worker ELSE Wake
    /\ UNCHANGED <<pair, target, stage, spent, stopped, held>>

Retire(i) ==
    /\ phase[i] \notin {"done", "unknown"}
    /\ Move(i, "done") /\ UNCHANGED spent

Stop ==
    /\ ~stopped /\ stopped' = TRUE
    /\ UNCHANGED <<pair, target, stage, phase, spent, worker, held>>

Next == Rediscover \/ ReadEarly \/ Deadline \/ NotifyPending \/
    ChangeHold \/ Publish \/ Complete \/ Stop \/
    (\E i \in Ids : Start(i) \/ Dequeue(i) \/ Uncertain(i) \/ Grant(i) \/ Failed429(i) \/ Reenter(i) \/ Retire(i))
Spec == Init /\ [][Next]_vars
NoSeventhGrant == Cardinality(Running) <= 1
ReleaseBeforeBackoff ==
    \A i \in Ids : phase[i] = "sleep" => (i \in spent /\ i \notin Running /\ i \in Busy)
KeepPending == [][(worker # "refused" /\ worker' = "refused") => phase' = phase]_vars
KeepUnknown == [][\A i \in Ids : phase[i] = "unknown" => phase'[i] = "unknown"]_vars
BoundStarts == [][Cardinality(Busy') > Cardinality(Busy) =>
    (worker = "ready" /\ Cardinality(Busy) + 5 < pair[1] /\
     (Cardinality(Ahead) = 0 \/
      (HostRoom /\ WaitingHeld # {} /\ Cardinality(Ahead) = 1) \/
      (HostRoom /\ WaitingHeld = {"b", "c"} /\ Ahead = WaitingHeld /\ phase'["a"] = "wait")))]_vars
NoHeldStart == [][held \cap ((Busy' \ Busy) \cup (Running' \ Running)) = {}]_vars
\* An enabled step, not a claim of fair scheduling or native success.
NoScopedStall ==
    (~stopped /\ held # {} /\ phase["a"] = "queued" /\ First("a")
     /\ (Ahead = WaitingHeld \/ (Cardinality(Ahead) = 1 /\ WaitingHeld # {}))
     /\ HostRoom /\ Cardinality(Busy) + 5 < pair[1])
    => ENABLED (Start("a") \/ Dequeue("a"))
NoResurrection == [][\A i \in Ids : phase[i] = "done" => phase'[i] = "done"]_vars
NoLateGrant == [][stopped => Running' \subseteq Running]_vars
=============================================================================
