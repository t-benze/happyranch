------------------------ MODULE SequentialAllowance ------------------------
EXTENDS Naturals, TLC
CONSTANTS Capacity, HoldCost, CancelCost, ProofCost, AdvanceCost,
          LatePristine, OmitRoom
VARIABLES state, used, prepared, owner, proof, pristine, holds, kept,
          callback, wake, delivered, consumed, worker
vars == <<state, used, prepared, owner, proof, pristine, holds, kept,
          callback, wake, delivered, consumed, worker>>

(* One nondeterministically scheduled visit chain. Costs abstract ONE finite
   ledger; actual independent byte/work/row/SQL/native charges are tested in
   Python. The shared journal, clock and other refusal causes may stutter.
   Init also admits a pre-policy queued prefix, which needs a pristine hold.
   ProofCost maps to pending_proof_room: callback carrier plus still-future
   terminal/outer acquisition and reconstruction, before hold/cancel. Terminal
   charges that abstract delta without a guard; Outer preserves original proof
   custody. SpecAdmitted isolates callback-after-admitted-growth diagnostics. *)
Init == /\ state = "absent" /\ used = 0 /\ prepared = FALSE
        /\ owner = "none" /\ proof = "none" /\ pristine = FALSE
        /\ holds = 0 /\ kept = 0 /\ callback = FALSE /\ wake = FALSE
        /\ delivered = 0 /\ consumed = FALSE /\ worker = 0
GrowthFits(extra) == IF OmitRoom THEN used + extra <= Capacity
                     ELSE used + extra + HoldCost + CancelCost + ProofCost <= Capacity
AcceptFits == GrowthFits(AdvanceCost)
Start == /\ state = "absent" /\ 1 + HoldCost + CancelCost + ProofCost <= Capacity
         /\ state' = "queued" /\ used' = 1 /\ UNCHANGED <<prepared, owner, proof, pristine,
              holds, kept, callback, wake, delivered, consumed, worker>>
OldQueued == /\ state = "absent" /\ state' = "queued"
             /\ used' = Capacity - HoldCost - CancelCost
             /\ UNCHANGED <<prepared, owner, proof, pristine, holds, kept, callback,
                  wake, delivered, consumed, worker>>
Prepare == /\ state = "queued" /\ GrowthFits(0)
           /\ state' = "prepared" /\ prepared' = TRUE /\ owner' = "original"
           /\ UNCHANGED <<used, proof, pristine, holds, kept, callback, wake, delivered, consumed, worker>>
Launch == /\ state = "prepared" /\ state' = "executing"
          /\ UNCHANGED <<used, prepared, owner, proof, pristine, holds, kept,
               callback, wake, delivered, consumed, worker>>
PristineHold(w) ==
    /\ ((state = "queued" /\ ~prepared /\ owner = "none" /\ ~GrowthFits(0))
         \/ (LatePristine /\ state = "prepared"))
    /\ used + HoldCost + CancelCost <= Capacity
    /\ state' = "held" /\ used' = used + HoldCost /\ pristine' = TRUE
    /\ holds' = holds + 1 /\ wake' = TRUE /\ worker' = w
    /\ UNCHANGED <<prepared, owner, proof, kept, callback, delivered, consumed>>
Terminal == /\ state \in {"executing", "cancelling"} /\ prepared
            /\ owner = "original" /\ proof = "none"
            /\ proof' = "terminal" /\ kept' = kept + 1
            /\ used' = used + ProofCost /\ callback' = TRUE
            /\ UNCHANGED <<state, prepared, owner, pristine, holds, wake, delivered, consumed, worker>>
Outer == /\ proof = "terminal" /\ owner = "original"
         /\ proof' = "both" /\ kept' = kept + 1 /\ owner' = "none"
         /\ UNCHANGED <<state, used, prepared, pristine, holds, callback, wake, delivered, consumed, worker>>
LoseOwner == /\ owner = "original" /\ owner' = "unknown"
             /\ UNCHANGED <<state, used, prepared, proof, pristine, holds, kept,
                  callback, wake, delivered, consumed, worker>>
Accept == /\ state = "executing" /\ proof = "both"
          /\ IF AcceptFits
              THEN /\ state' = "queued" /\ used' = used + AdvanceCost
                   /\ prepared' = FALSE /\ proof' = "none" /\ pristine' = FALSE
                   /\ holds' = 0 /\ wake' = FALSE /\ callback' = FALSE
              ELSE /\ state' = "held" /\ used' = used + HoldCost
                   /\ prepared' = prepared /\ proof' = proof /\ pristine' = FALSE
                   /\ holds' = holds + 1 /\ wake' = TRUE /\ callback' = callback
          /\ UNCHANGED <<owner, kept, delivered, consumed, worker>>
CancelImmediate == /\ state \in {"queued", "held"} /\ owner = "none"
                   /\ state' = "finished" /\ used' = used + CancelCost /\ wake' = TRUE
                   /\ UNCHANGED <<prepared, owner, proof, pristine, holds, kept,
                        callback, delivered, consumed, worker>>
Fence == /\ state \in {"prepared", "executing"}
         /\ state' = "cancelling" /\ used' = used + 1
         /\ UNCHANGED <<prepared, owner, proof, pristine, holds, kept, callback,
              wake, delivered, consumed, worker>>
Finish == /\ state = "cancelling" /\ proof = "both"
          /\ state' = "finished" /\ used' = used + CancelCost - 1 /\ wake' = TRUE
          /\ UNCHANGED <<prepared, owner, proof, pristine, holds, kept, callback,
               delivered, consumed, worker>>
Receive == /\ wake /\ delivered < 2 /\ delivered' = delivered + 1
           /\ UNCHANGED <<state, used, prepared, owner, proof, pristine, holds,
                kept, callback, wake, consumed, worker>>
Consume == /\ delivered > 0 /\ ~consumed /\ consumed' = TRUE
           /\ UNCHANGED <<state, used, prepared, owner, proof, pristine, holds,
                kept, callback, wake, delivered, worker>>
NextAdmitted == Start \/ Prepare \/ Launch \/ (\E w \in {1,2}: PristineHold(w))
        \/ Terminal \/ Outer \/ LoseOwner \/ Accept \/ CancelImmediate \/ Fence
        \/ Finish \/ Receive \/ Consume
Next == NextAdmitted \/ OldQueued
Spec == Init /\ [][Next]_vars
SpecAdmitted == Init /\ [][NextAdmitted]_vars
TypeOK == /\ state \in {"absent", "queued", "prepared", "executing", "held", "cancelling", "finished"}
          /\ used \in Nat /\ owner \in {"none", "original", "unknown"}
          /\ proof \in {"none", "terminal", "both"}
          /\ holds \in Nat /\ kept \in Nat /\ delivered \in 0..2
PristineIsNativeAbsence == pristine => (~prepared /\ owner = "none" /\ proof = "none" /\ ~callback)
RunningHasHoldCancelRoom == state = "executing" /\ proof = "both" => used + HoldCost + CancelCost <= Capacity
HeldHasCancelRoom == state = "held" => used + CancelCost <= Capacity
OwnChargesFit == used <= Capacity
HoldOnce == holds <= 1
OriginalOwnerRetained == prepared /\ proof # "both" => owner \in {"original", "unknown"}
ProofsRetained == [][kept' >= kept]_vars
=============================================================================
