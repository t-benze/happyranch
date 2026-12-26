---------------------------- MODULE NamingUpgrade ----------------------------
EXTENDS Naturals

VARIABLES version, phase, eligible, reserved, revision, audits, claims

vars == <<version, phase, eligible, reserved, revision, audits, claims>>

Init ==
    /\ version \in {0, 1, 2}
    /\ phase = "cold"
    /\ eligible \in BOOLEAN
    /\ reserved = FALSE
    /\ revision = 0
    /\ audits = 0
    /\ claims = 0

ColdCompare ==
    /\ phase = "cold"
    /\ IF eligible /\ version < 2
       THEN /\ phase' = "reserved"
            /\ reserved' = TRUE
       ELSE /\ phase' = "serving"
            /\ reserved' = FALSE
    /\ UNCHANGED <<version, eligible, revision, audits, claims>>

Commit ==
    /\ phase = "reserved"
    /\ version' = 2
    /\ phase' = "serving"
    /\ reserved' = FALSE
    /\ UNCHANGED <<eligible, revision, audits, claims>>

Abort ==
    /\ phase = "reserved"
    /\ phase' = "held"
    /\ UNCHANGED <<version, eligible, reserved, revision, audits, claims>>

Reopen ==
    /\ phase = "serving"
    /\ phase' = "cold"
    /\ eligible' \in BOOLEAN
    /\ UNCHANGED <<version, reserved, revision, audits, claims>>

Save ==
    /\ phase = "serving"
    /\ version = 2
    /\ revision < 2
    /\ revision' = revision + 1
    /\ audits' = audits + 1
    /\ claims' = claims + 1
    /\ UNCHANGED <<version, phase, eligible, reserved>>

Next == ColdCompare \/ Commit \/ Abort \/ Reopen \/ Save
Spec == Init /\ [][Next]_vars

ReservedOnlyWhenEligible ==
    reserved => eligible /\ version < 2 /\ phase \in {"reserved", "held"}

WritesOnlyOnV2 ==
    revision > 0 => version = 2

OneAuditAndClaimPerDistinctEdit ==
    revision = audits /\ revision = claims
==============================================================================
