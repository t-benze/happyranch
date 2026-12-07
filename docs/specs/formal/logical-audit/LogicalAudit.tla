---------------------------- MODULE LogicalAudit ----------------------------
EXTENDS Naturals
CONSTANTS Unsafe, UnsafeReplay
VARIABLES cursor, saved, attempts, finding, phase
VARIABLES sequence, reduced, savedSequence, savedReduced
replayvars == <<sequence, reduced, savedSequence, savedReduced>>
vars == <<cursor, saved, attempts, finding, phase, sequence, reduced, savedSequence, savedReduced>>
Init == /\ cursor = 0 /\ saved = 0 /\ attempts = 0
        /\ finding = FALSE /\ phase = "check"
        /\ sequence = 0 /\ reduced = 0 /\ savedSequence = 0 /\ savedReduced = 0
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
ReplayPage == /\ sequence < 2 /\ sequence' = sequence + 1 /\ reduced' = reduced + 1
              /\ UNCHANGED <<cursor, saved, attempts, finding, phase, savedSequence, savedReduced>>
ReplaySave == /\ savedSequence' = sequence /\ savedReduced' = reduced
              /\ UNCHANGED <<cursor, saved, attempts, finding, phase, sequence, reduced>>
UnsafeReplaySave == /\ UnsafeReplay /\ reduced > savedReduced
                    /\ savedReduced' = reduced
                    /\ UNCHANGED <<cursor, saved, attempts, finding, phase, sequence, reduced, savedSequence>>
ReplayCrash == /\ sequence' = savedSequence /\ reduced' = savedReduced
               /\ UNCHANGED <<cursor, saved, attempts, finding, phase, savedSequence, savedReduced>>
Next == ((Fail \/ Record \/ Advance \/ Save \/ Healthy \/ Crash) /\ UNCHANGED replayvars)
        \/ ReplayPage \/ ReplaySave \/ UnsafeReplaySave \/ ReplayCrash
Spec == Init /\ [][Next]_vars
RecordedBeforeSkip == (cursor > 0 => finding) /\ (saved > 0 => finding)
ReducerAtCursor == sequence = reduced /\ savedSequence = savedReduced
=============================================================================
