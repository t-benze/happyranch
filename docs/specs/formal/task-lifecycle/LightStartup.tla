--------------------------- MODULE LightStartup ---------------------------
EXTENDS Naturals, FiniteSets
CONSTANTS UnsafeInventory, UnsafeCompatibility
VARIABLES mode, damaged, phase, certificate, inventory, attached, checked, acted, refused, reported, auditQueued, auditAttempts
vars == <<mode, damaged, phase, certificate, inventory, attached, checked, acted, refused, reported, auditQueued, auditAttempts>>
Compatibility == {"old", "engine1", "retained", "unsupported"}
Init == /\ mode \in Compatibility \cup {"eligible"}
        /\ damaged \in BOOLEAN
        /\ phase = "new" /\ certificate = "none" /\ inventory = FALSE
        /\ attached = FALSE /\ checked = FALSE /\ acted = FALSE
        /\ refused = FALSE /\ reported = FALSE /\ auditQueued = FALSE /\ auditAttempts = 0
Recognize == /\ phase = "new" /\ phase' = "recognized"
             /\ UNCHANGED <<mode, damaged, certificate, inventory, attached, checked, acted, refused, reported, auditQueued, auditAttempts>>
Question == /\ phase = "recognized" /\ phase' = "questioned"
            /\ UNCHANGED <<mode, damaged, certificate, inventory, attached, checked, acted, refused, reported, auditQueued, auditAttempts>>
Certify == /\ phase = "questioned" /\ phase' = "certified"
           /\ certificate' = IF mode = "eligible" \/ UnsafeCompatibility THEN "schema" ELSE "complete"
           /\ inventory' = ((certificate' = "complete") \/ UnsafeInventory)
           /\ UNCHANGED <<mode, damaged, attached, checked, acted, refused, reported, auditQueued, auditAttempts>>
Attach == /\ phase = "certified" /\ ~attached
          /\ (certificate = "schema" \/ ~damaged)
          /\ attached' = TRUE /\ auditQueued' = (certificate = "schema")
          /\ UNCHANGED <<mode, damaged, phase, certificate, inventory, checked, acted, refused, reported, auditAttempts>>
Act == /\ attached /\ ~checked /\ checked' = TRUE
       /\ acted' = ~damaged /\ refused' = damaged
       /\ UNCHANGED <<mode, damaged, phase, certificate, inventory, attached, reported, auditQueued, auditAttempts>>
AuditCycle == /\ auditQueued /\ auditAttempts = 0
              /\ auditAttempts' = 1 /\ reported' = damaged
              /\ UNCHANGED <<mode, damaged, phase, certificate, inventory, attached, checked, acted, refused, auditQueued>>
Next == Recognize \/ Question \/ Certify \/ Attach \/ Act \/ AuditCycle
Spec == Init /\ [][Next]_vars /\ WF_vars(AuditCycle)
SchemaIsNotInventory == certificate = "schema" => ~inventory
CompatibilityStaysComplete == mode \in Compatibility => certificate # "schema"
ActChecksOwner == acted => checked /\ ~damaged
RefusedOnlyAtAct == refused => attached /\ checked /\ damaged
BoundedAttachAudit == auditAttempts <= 1 /\ (auditAttempts = 1 => attached /\ certificate = "schema")
PostAttachAudit == attached /\ certificate = "schema" ~> auditAttempts = 1
=============================================================================
