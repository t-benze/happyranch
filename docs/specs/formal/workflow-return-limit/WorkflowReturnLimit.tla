------------------------ MODULE WorkflowReturnLimit ------------------------
EXTENDS Naturals

CONSTANT AllowExhaustedRetry
VARIABLES origin, event, edge, used, cap, phase, receipt
pins == <<origin, event, edge, used, cap>>
vars == <<pins, phase, receipt>>
Replacements == {"retry", "rebrief", "reassign"}

(* One positively closed visit. All unrelated control prerequisites hold.
   A nested limit may instead concern visits, including on a forward edge. *)
Init == /\ origin \in {"org", "release"}
        /\ event \in {"revision_limit_exhausted", "limit_exhausted", "other"}
        /\ edge \in {"return", "forward"}
        /\ cap \in 0..2 /\ used \in 0..cap
        /\ event = "revision_limit_exhausted" => (edge = "return" /\ used = cap)
        /\ phase = "held" /\ receipt = "none"

ReturnLimit == /\ origin = "org" /\ edge = "return" /\ used >= cap
               /\ event \in {"revision_limit_exhausted", "limit_exhausted"}

Control(action) ==
    /\ phase = "held"
    /\ action = "cancel" \/ ~ReturnLimit \/ AllowExhaustedRetry
    /\ phase' = IF action = "cancel" THEN "cancelled" ELSE "queued"
    /\ receipt' = action
    /\ UNCHANGED pins

Replay == /\ receipt # "none" /\ UNCHANGED vars
Next == (\E a \in Replacements \cup {"cancel"} : Control(a)) \/ Replay

(* Independent expectations for the two authenticated event shapes. *)
CancelOnly == (origin = "org" /\ (event = "revision_limit_exhausted" \/
                  (event = "limit_exhausted" /\ edge = "return" /\ used = cap)))
              => receipt \in {"none", "cancel"}
CancelAvailable == phase = "held" => ENABLED Control("cancel")
OtherRecovery == (phase = "held" /\ (origin = "release" \/ event = "other" \/
                                      edge = "forward" \/ used < cap))
                 => \A a \in Replacements : ENABLED Control(a)
=============================================================================
