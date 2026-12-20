------------------------- MODULE FounderAdmission -------------------------
EXTENDS Naturals
CONSTANT PublishEarly
VARIABLES batch, owner, phase, checked, effects, receipt, launched, reply
vars == <<batch, owner, phase, checked, effects, receipt, launched, reply>>

Members == {1, 2}
Empty == [i \in Members |-> "none"]
(* One native result owns both members and the original receipt. The source
   already has a sibling when the owner is original. First adoption has none. *)
Init == /\ batch \in [Members -> {"agent", "founder"}]
        /\ owner \in {"none", "original"}
        /\ phase = "check" /\ checked = 0
        /\ effects = Empty /\ receipt = "none" /\ launched = {}
        /\ reply = "none"

Check == /\ phase = "check" /\ checked < 2
         /\ IF batch[checked+1] = "founder"
               THEN /\ phase' = "refused" /\ reply' = "not_ready"
                    /\ UNCHANGED checked
                    /\ effects' = IF PublishEarly /\ checked = 1
                                    THEN [effects EXCEPT ![1] = "original"]
                                    ELSE effects
               ELSE /\ checked' = checked + 1
                    /\ UNCHANGED <<phase, reply, effects>>
         /\ UNCHANGED <<batch, owner, receipt, launched>>

Abort == /\ phase = "check" /\ phase' = "refused" /\ reply' = "drift"
         /\ effects' = Empty
         /\ UNCHANGED <<batch, checked, receipt, owner, launched>>

Commit == /\ phase = "check" /\ checked = 2
          /\ phase' = "committed" /\ owner' = "original"
          /\ effects' = [i \in Members |-> "original"]
          /\ receipt' = "original" /\ reply' = "original"
          /\ UNCHANGED <<batch, checked, launched>>

Settle == /\ phase = "committed" /\ phase' = "settled"
          /\ UNCHANGED <<batch, owner, checked, effects, receipt, launched, reply>>

Advance == /\ phase = "settled" /\ phase' = "advanced" /\ launched' = Members
           /\ UNCHANGED <<batch, owner, checked, effects, receipt, reply>>

Replay == /\ receipt # "none"
          /\ \E request \in {"exact", "altered", "internal"} :
               reply' = CASE request = "altered" -> "payload_conflict"
                          [] request = "internal" /\ phase = "advanced" -> "incomplete"
                          [] OTHER -> receipt
          /\ UNCHANGED <<batch, owner, phase, checked, effects, receipt, launched>>

Next == Check \/ Abort \/ Commit \/ Settle \/ Advance \/ Replay
Spec == Init /\ [][Next]_vars
Atomic == IF receipt = "none" THEN effects = Empty /\ launched = {}
          ELSE /\ owner = receipt /\ receipt = "original"
               /\ \A i \in Members : effects[i] = owner /\ batch[i] = "agent"
Refusal == phase = "refused" => receipt = "none" /\ effects = Empty
OuterProof == launched # {} => phase = "advanced" /\ receipt = "original"
Ownership == [][owner = "original" => owner' = owner]_vars
ReplayStable == [][receipt # "none" => UNCHANGED <<owner, effects, receipt>>]_vars
===========================================================================
