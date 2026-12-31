------------------------- MODULE Membership -------------------------
EXTENDS Naturals, Sequences, FiniteSets
CONSTANT Fault
VARIABLE s

\* P starts with a queued Q and an already checked F at generation 0.
\* U belongs to another parent. history is the independent commit oracle.
Init ==
    \E stampChange \in BOOLEAN :
        s = [history |-> <<>>, stampChange |-> stampChange, roster |-> "original",
             pending |-> <<>>, live |-> <<>>, owner |-> "ready", aborted |-> FALSE,
             registrations |-> {"Q","F"}, q |-> "queued", f |-> "checked",
             assignedAt |-> 0, consumedAt |-> 0, acceptedAt |-> 0,
             qCause |-> 0, fCause |-> 0, u |-> "reserved", boots |-> 0,
             view |-> {}, decision |-> "unread", fresh |-> "absent"]

Ready == s.owner = "ready"
Epoch == Len(s.history)
Event == IF s.stampChange
         THEN IF Epoch = 0 THEN "deleteLead" ELSE "addNewStamp"
         ELSE IF Epoch = 0 THEN "addKeeper" ELSE "deleteKeeper"
Roster == IF Epoch = 0 THEN "changed"
          ELSE IF s.stampChange THEN "newStamp" ELSE "original"

\* No release can interleave with a provisional statement or unknown end.
Begin == /\ Ready /\ Epoch < 2 /\ ~s.aborted
         /\ s' = [s EXCEPT !.owner = "provisional"]
Abort == /\ s.owner = "provisional"
         /\ s' = [s EXCEPT !.owner = "ready", !.aborted = TRUE,
                  !.pending = IF Fault = "leak" THEN Append(@, Event) ELSE @]
Hold == /\ s.owner = "provisional" /\ s' = [s EXCEPT !.owner = "unknown"]
Commit ==
    /\ s.owner \in {"ready","provisional"} /\ Epoch < 2
    /\ s' = [s EXCEPT !.history = Append(@, Event), !.roster = Roster,
             !.owner = "ready", !.live = Append(@, Event),
             !.pending = IF Fault = "drop" THEN @ ELSE Append(@, Event)]

\* M starts after change 1 but before change 2, without a delivery.
Register == /\ Ready /\ Epoch = 1 /\ ~s.stampChange /\ "M" \notin s.registrations
            /\ s' = [s EXCEPT !.registrations = @ \cup {"M"}]

\* One-based event positions. Zero means no applicable event.
Cause(log, generation) ==
    IF Len(log) <= generation THEN 0
    ELSE IF Fault = "latest" THEN Len(log)
    ELSE IF Fault = "oldest" THEN 1
    ELSE generation + 1
Fence == IF Fault = "restore" /\ s.roster = "original" THEN 0 ELSE Cause(s.live, 0)

Prepare ==
    /\ Ready /\ s.q = "queued"
    /\ s' = [s EXCEPT !.q = IF Fence = 0 THEN "prepared" ELSE "refused",
             !.assignedAt = IF Fence = 0 THEN Epoch + 1 ELSE 0, !.qCause = Fence]
Consume ==
    /\ Ready /\ s.f = "checked"
    /\ s' = [s EXCEPT !.f = IF Fence = 0 THEN "consumed" ELSE "refused",
             !.consumedAt = IF Fence = 0 \/ Fault = "clear" THEN Epoch + 1 ELSE 0,
             !.fCause = Fence]
Write ==
    /\ Ready /\ s.f = "consumed"
    /\ LET accept == Fence = 0 \/ Fault = "late"
       IN s' = [s EXCEPT !.f = IF accept THEN "accepted" ELSE "blocked",
                !.acceptedAt = IF accept THEN Epoch + 1 ELSE 0, !.fCause = Fence]

Healthy ==
    /\ Ready /\ Epoch = 2 /\ s.u = "reserved"
    /\ s' = [s EXCEPT !.u = IF Fault = "denyAll" THEN "refused" ELSE "v3"]

\* A new opening observes the durable prefix or loses evidence. Only the
\* external commitment can justify using the result. No client key is input.
Closed == /\ s.q # "queued" /\ s.f \in {"refused","blocked","accepted"}
          /\ s.u = "v3" /\ Epoch = 2
Gen(k) == IF k = "M" THEN 1 ELSE 0
Walk(rows) ==
    UNION {{<<r, k, Cause(rows, Gen(k))>> :
               k \in {child \in s.registrations : Gen(child) < r}} : r \in 1..Len(rows)}
Reopen ==
    /\ Ready /\ Closed /\ s.boots < 2
    /\ \E seen \in {s.pending, Tail(s.pending)} :
        LET admitted == seen = s.history \/ Fault = "adopt"
        IN s' = [s EXCEPT !.owner = IF admitted THEN "ready" ELSE "unknown",
                 !.boots = IF admitted THEN @ + 1 ELSE @,
                 !.live = IF admitted THEN seen ELSE @,
                 !.view = IF admitted THEN Walk(seen) ELSE @]
Decision ==
    /\ Ready /\ s.boots = 2 /\ s.decision = "unread"
    /\ s' = [s EXCEPT !.decision = IF s.roster = "original" \/ Fault = "stamp"
                                  THEN "idOnly" ELSE "withheld"]
Fresh ==
    /\ Ready /\ s.decision # "unread" /\ s.fresh = "absent"
    /\ s' = [s EXCEPT !.fresh = "v2"]
Inspect ==
    /\ Ready /\ s.fresh = "v2"
    /\ s' = [s EXCEPT !.fresh = "inspectedV3"]

Next == Begin \/ Abort \/ Hold \/ Commit \/ Register \/ Prepare \/ Consume
        \/ Write \/ Healthy \/ Reopen \/ Decision \/ Fresh \/ Inspect \/ UNCHANGED s
Spec == Init /\ [][Next]_s

\* Independent oracle from actual order, not Cause or the returned view.
Expected ==
    {<<1,"Q",1>>, <<1,"F",1>>, <<2,"Q",1>>, <<2,"F",1>>}
    \cup (IF "M" \in s.registrations THEN {<<2,"M",2>>} ELSE {})
Safety ==
    /\ s.pending = s.history /\ s.live = s.history
    /\ s.assignedAt <= 1 /\ s.consumedAt <= 1 /\ s.acceptedAt <= 1
    /\ (s.q = "refused" => s.assignedAt = 0 /\ s.qCause = 1)
    /\ (s.f = "refused" => s.consumedAt = 0 /\ s.fCause = 1)
    /\ (s.f = "blocked" => s.consumedAt = 1 /\ s.acceptedAt = 0 /\ s.fCause = 1)
    /\ (s.f = "accepted" => s.consumedAt = 1 /\ s.acceptedAt = 1)
    /\ (s.boots > 0 => s.view = Expected)
    /\ (s.decision = "idOnly" => ~s.stampChange)
    /\ s.u # "refused"
Progress == /\ s.boots = 2 /\ s.fresh = "inspectedV3" /\ s.u = "v3"
            /\ s.decision = "idOnly" /\ "M" \in s.registrations
NoRestoredPath == ~(Progress /\ s.aborted /\ s.q = "refused" /\ s.f = "refused")
NoGap == ~(Progress /\ s.q = "prepared" /\ s.f = "blocked")
NoAccepted == ~(Progress /\ s.f = "accepted" /\ s.q = "refused")
NoChangedStamp == ~(s.decision = "withheld" /\ s.fresh = "inspectedV3")
=============================================================================
