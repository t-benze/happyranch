---------------------------- MODULE LogicalAudit ----------------------------
EXTENDS Naturals
CONSTANT Unsafe
VARIABLES cursor, saved, attempts, finding, phase
vars == <<cursor, saved, attempts, finding, phase>>
Init == /\ cursor = 0 /\ saved = 0 /\ attempts = 0
        /\ finding = FALSE /\ phase = "check"
Fail == /\ phase = "check" /\ attempts < 2
        /\ attempts' = attempts + 1
        /\ phase' = IF attempts' = 2 THEN "record" ELSE "check"
        /\ UNCHANGED <<cursor, saved, finding>>
Record == /\ phase = "record" /\ finding' = TRUE /\ phase' = "advance"
          /\ UNCHANGED <<cursor, saved, attempts>>
Advance == /\ (phase = "advance" \/ (Unsafe /\ phase = "record"))
           /\ cursor' = 1 /\ phase' = "save"
           /\ UNCHANGED <<saved, attempts, finding>>
Save == /\ phase = "save" /\ saved' = cursor /\ phase' = "healthy"
        /\ UNCHANGED <<cursor, attempts, finding>>
Healthy == /\ phase = "healthy" /\ cursor' = 2 /\ phase' = "done"
           /\ UNCHANGED <<saved, attempts, finding>>
Crash == /\ cursor' = saved /\ attempts' = 0
         /\ phase' = IF saved = 0 THEN "check" ELSE "healthy"
         /\ UNCHANGED <<saved, finding>>
Next == Fail \/ Record \/ Advance \/ Save \/ Healthy \/ Crash
Spec == Init /\ [][Next]_vars
RecordedBeforeSkip == (cursor > 0 => finding) /\ (saved > 0 => finding)
=============================================================================
