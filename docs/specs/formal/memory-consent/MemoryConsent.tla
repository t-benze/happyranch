--------------------------- MODULE MemoryConsent ----------------------------
EXTENDS Naturals, FiniteSets
CONSTANTS MaxTests, MaxRev, CheckLate, Renew
Agents == {"A", "B"}
Targets == {"one", "two"}
VARIABLES boot, rev, active, grants, pending, latest, proof, used, notes, safe
vars == <<boot, rev, active, grants, pending, latest, proof, used, notes, safe>>
NoGrant == <<0, 0>>
Members == {a \in Agents : grants[a] # NoGrant}
Init == /\ boot = 0 /\ rev = 0 /\ active = "off"
        /\ grants = [a \in Agents |-> NoGrant]
        /\ pending = {} /\ latest = 0 /\ proof = {} /\ used = {}
        /\ notes = 0 /\ safe = TRUE

\* A binding denotes one successful sample of an exact credential/destination
\* tuple, with the same scope and observed width. IDs are never reused.
Start(t) ==
    /\ latest < MaxTests
    /\ latest' = latest + 1
    /\ pending' = pending \cup {[id |-> latest + 1, epoch |-> boot, version |-> rev, target |-> t]}
    /\ proof' = {}
    /\ UNCHANGED <<boot, rev, active, grants, used, notes, safe>>
Current(b) == b.id = latest /\ b.epoch = boot /\ b.version = rev
Return(b, ok) ==
    /\ pending' = pending \ {b}
    /\ proof' = IF ok /\ (~CheckLate \/ Current(b)) THEN {b} ELSE proof
    /\ UNCHANGED <<boot, rev, active, grants, latest, used, notes, safe>>
Restart ==
    /\ boot = 0 /\ boot' = 1 /\ proof' = {}
    /\ UNCHANGED <<rev, active, grants, pending, latest, used, notes, safe>>
Write ==
    /\ notes < 2 /\ notes' = notes + 1
    /\ UNCHANGED <<boot, rev, active, grants, pending, latest, proof, used, safe>>

\* Single replace is the linearization point. Failure/cancel before it stutters.
Publish(t, chosen) ==
    /\ rev < MaxRev
    /\ rev' = rev + 1 /\ active' = t /\ proof' = {}
    /\ grants' = [a \in Agents |->
            IF a \notin chosen THEN NoGrant
            ELSE IF a \in Members /\ (active = t \/ ~Renew) THEN grants[a]
            ELSE <<rev + 1, notes>>]
    /\ safe' = (safe /\ (\A a \in chosen :
         IF a \in Members /\ active = t THEN grants'[a] = grants[a]
         ELSE grants'[a] = <<rev + 1, notes>>))
    /\ UNCHANGED <<boot, pending, latest, notes>>
Confirm(b, chosen) ==
    /\ chosen # {}
    /\ Publish(b.target, chosen)
    /\ used' = used \cup {b.id}
Edit(chosen) ==
    /\ (active # "off" \/ chosen = {})
    /\ (chosen = {} \/ (Members \subseteq chosen /\ Members # chosen)
        \/ (\E a \in Members : chosen = Members \ {a}))
    /\ Publish(IF chosen = {} THEN "off" ELSE active, chosen)
    /\ UNCHANGED used

Next == \/ (\E t \in Targets : Start(t))
        \/ (\E b \in pending, ok \in BOOLEAN : Return(b, ok))
        \/ (\E chosen \in SUBSET Agents :
                Edit(chosen) \/ (\E b \in proof : Confirm(b, chosen)))
        \/ Restart \/ Write
Spec == Init /\ [][Next]_vars
CurrentOnly == \A b \in proof : Current(b) /\ b.id \notin used
FreshGrant == safe /\ ((Members = {}) = (active = "off"))
=============================================================================
