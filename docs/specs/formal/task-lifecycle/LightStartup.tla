--------------------------- MODULE LightStartup ---------------------------
EXTENDS Naturals, FiniteSets
CONSTANTS UnsafeInventory, UnsafeCompatibility
VARIABLES mode, damaged, phase, certificate, inventory, attached, checked, acted, refused, reported
vars == <<mode, damaged, phase, certificate, inventory, attached, checked, acted, refused, reported>>
Compatibility == {"old", "engine1", "retained", "unsupported"}
Init == /\ mode \in Compatibility \cup {"eligible"}
        /\ damaged \in BOOLEAN
        /\ phase = "new" /\ certificate = "none" /\ inventory = FALSE
        /\ attached = FALSE /\ checked = FALSE /\ acted = FALSE
        /\ refused = FALSE /\ reported = FALSE
Recognize == /\ phase = "new" /\ phase' = "recognized"
             /\ UNCHANGED <<mode, damaged, certificate, inventory, attached, checked, acted, refused, reported>>
Question == /\ phase = "recognized" /\ phase' = "questioned"
            /\ UNCHANGED <<mode, damaged, certificate, inventory, attached, checked, acted, refused, reported>>
Certify == /\ phase = "questioned" /\ phase' = "certified"
           /\ certificate' = IF mode = "eligible" \/ UnsafeCompatibility THEN "schema" ELSE "complete"
           /\ inventory' = ((certificate' = "complete") \/ UnsafeInventory)
           /\ UNCHANGED <<mode, damaged, attached, checked, acted, refused, reported>>
Attach == /\ phase = "certified" /\ ~attached
          /\ (certificate = "schema" \/ ~damaged)
          /\ attached' = TRUE
          /\ UNCHANGED <<mode, damaged, phase, certificate, inventory, checked, acted, refused, reported>>
Act == /\ attached /\ ~checked /\ checked' = TRUE
       /\ acted' = ~damaged /\ refused' = damaged
       /\ UNCHANGED <<mode, damaged, phase, certificate, inventory, attached, reported>>
Audit == /\ attached /\ ~reported /\ damaged /\ reported' = TRUE
         /\ UNCHANGED <<mode, damaged, phase, certificate, inventory, attached, checked, acted, refused>>
Next == Recognize \/ Question \/ Certify \/ Attach \/ Act \/ Audit
Spec == Init /\ [][Next]_vars
SchemaIsNotInventory == certificate = "schema" => ~inventory
CompatibilityStaysComplete == mode \in Compatibility => certificate # "schema"
ActChecksOwner == acted => checked /\ ~damaged
RefusedOnlyAtAct == refused => attached /\ checked /\ damaged
=============================================================================
