--------------------------- MODULE LiveCapacity ---------------------------
EXTENDS Naturals, FiniteSets
CONSTANTS SplitPublish, SkipGrantCheck, DropOnRefusal, StallOnHeld, DropRetryIdentity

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

\* Two different holds may arrive after their respective dequeues.
ChangeHold ==
    /\ ~stopped
    /\ \E i \in {"b", "c"} : held' = IF i \in held THEN held \ {i} ELSE held \cup {i}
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
    /\ ~stopped /\ phase[i] = "queued" /\ ~Covered(i) /\ First(i)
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

\* Interruption during backoff, followed by discovery when due. Keep the
\* same owner and spent budget. Only the last delivery can rejoin the tail.
Rediscover ==
    /\ ~stopped /\ phase["a"] = "sleep"
    /\ Move("a", "queued") /\ UNCHANGED spent

Retire(i) ==
    /\ phase[i] \notin {"done", "unknown"}
    /\ Move(i, "done") /\ UNCHANGED spent

Stop ==
    /\ ~stopped /\ stopped' = TRUE
    /\ UNCHANGED <<pair, target, stage, phase, spent, worker, held>>

Next == Rediscover \/ ChangeHold \/ Publish \/ Complete \/ Stop \/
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
