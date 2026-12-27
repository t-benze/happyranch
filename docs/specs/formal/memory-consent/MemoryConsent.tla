--------------------------- MODULE MemoryConsent ----------------------------
EXTENDS Naturals, FiniteSets
CONSTANTS MaxTests, MaxRev, CheckLate, Renew, CheckSend, CheckSave, CheckNotes
Agents == {"A", "B"}
Targets == {"one", "two"}
VARIABLES boot, rev, active, grants, pending, sent, latest, proof, used, notes,
          staged, safe, authorized, uncancelled
vars == <<boot, rev, active, grants, pending, sent, latest, proof, used, notes,
          staged, safe, authorized, uncancelled>>
NoGrant == <<0, 0>>
NoStage == [busy |-> FALSE, cut |-> 0, cancelled |-> FALSE]
Members == {a \in Agents : grants[a] # NoGrant}
Init == /\ boot = 0 /\ rev = 0 /\ active = "off"
        /\ grants = [a \in Agents |-> NoGrant]
        /\ pending = {} /\ sent = {} /\ latest = 0 /\ proof = {} /\ used = {}
        /\ notes = 0 /\ staged = NoStage
        /\ safe = TRUE /\ authorized = TRUE /\ uncancelled = TRUE

\* A binding denotes an exact destination, credential and observed width.
\* Staging owns the review lock. Network preparation can continue but cannot
\* start an authenticated write or install proof until the writer drains.
Idle == staged = NoStage
Start(t) ==
    /\ Idle /\ latest < MaxTests
    /\ latest' = latest + 1
    /\ pending' = pending \cup {[id |-> latest + 1, epoch |-> boot, version |-> rev, target |-> t]}
    /\ proof' = {}
    /\ UNCHANGED <<boot, rev, active, grants, sent, used, notes, staged, safe, authorized, uncancelled>>
Current(b) == b.id = latest /\ b.epoch = boot /\ b.version = rev
Send(b) ==
    /\ Idle /\ (~CheckSend \/ Current(b))
    /\ pending' = pending \ {b} /\ sent' = sent \cup {b}
    /\ authorized' = (authorized /\ Current(b))
    /\ UNCHANGED <<boot, rev, active, grants, latest, proof, used, notes, staged, safe, uncancelled>>
Return(b, ok) ==
    /\ Idle
    /\ sent' = sent \ {b}
    /\ proof' = IF ok /\ (~CheckLate \/ Current(b)) THEN {b} ELSE proof
    /\ UNCHANGED <<boot, rev, active, grants, pending, latest, used, notes, staged, safe, authorized, uncancelled>>
Restart ==
    /\ boot = 0 /\ boot' = 1 /\ proof' = {} /\ staged' = NoStage
    /\ UNCHANGED <<rev, active, grants, pending, sent, latest, used, notes, safe, authorized, uncancelled>>
Write ==
    /\ notes < 2 /\ notes' = notes + 1
    /\ UNCHANGED <<boot, rev, active, grants, pending, sent, latest, proof, used, staged, safe, authorized, uncancelled>>

\* One staged snapshot. Note writers may advance during sync. Cancellation
\* before the final decision (including timeout) must prevent replace.
Stage ==
    /\ Idle /\ rev < MaxRev /\ staged' = [busy |-> TRUE, cut |-> notes, cancelled |-> FALSE]
    /\ UNCHANGED <<boot, rev, active, grants, pending, sent, latest, proof, used, notes, safe, authorized, uncancelled>>
Finish ==
    /\ ~Idle
    /\ (staged' = NoStage \/ staged' = [staged EXCEPT !.cancelled = TRUE])
    /\ UNCHANGED <<boot, rev, active, grants, pending, sent, latest, proof, used, notes, safe, authorized, uncancelled>>
Publish(t, chosen) ==
    /\ ~Idle /\ (~CheckSave \/ ~staged.cancelled)
    /\ (~CheckNotes \/ staged.cut = notes)
    /\ uncancelled' = (uncancelled /\ ~staged.cancelled)
    /\ rev' = rev + 1 /\ active' = t /\ proof' = {} /\ staged' = NoStage
    /\ grants' = [a \in Agents |->
            IF a \notin chosen THEN NoGrant
            ELSE IF a \in Members /\ (active = t \/ ~Renew) THEN grants[a]
            ELSE <<rev + 1, staged.cut>>]
    /\ safe' = (safe /\ (\A a \in chosen :
         IF a \in Members /\ active = t THEN grants'[a] = grants[a]
         ELSE grants'[a] = <<rev + 1, notes>>))
    /\ UNCHANGED <<boot, pending, sent, latest, notes, authorized>>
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
        \/ (\E b \in pending : Send(b))
        \/ (\E b \in sent, ok \in BOOLEAN : Return(b, ok))
        \/ (\E chosen \in SUBSET Agents :
                Edit(chosen) \/ (\E b \in proof : Confirm(b, chosen)))
        \/ Restart \/ Write \/ Stage \/ Finish
Spec == Init /\ [][Next]_vars
CurrentOnly == \A b \in proof : Current(b) /\ b.id \notin used
FreshGrant == safe /\ ((Members = {}) = (active = "off"))
CurrentSend == authorized
NoCancelledSave == uncancelled
=============================================================================
