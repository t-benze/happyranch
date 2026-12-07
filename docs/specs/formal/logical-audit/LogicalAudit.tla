---------------------------- MODULE LogicalAudit ----------------------------
EXTENDS Naturals, FiniteSets
CONSTANTS Unsafe, UnsafeReplay, UnsafePartition, UnsafeRetry
VARIABLES cursor, saved, attempts, finding, phase
VARIABLES sequence, reduced, savedSequence, savedReduced
VARIABLES obligations, checked, partitionRecorded, splitDone
VARIABLES savedObligations, savedChecked, savedSplitDone
partitionvars == <<obligations, checked, partitionRecorded, splitDone,
                   savedObligations, savedChecked, savedSplitDone>>
replayvars == <<sequence, reduced, savedSequence, savedReduced>>
oldvars == <<cursor, saved, attempts, finding, phase, sequence, reduced, savedSequence, savedReduced>>
vars == <<oldvars, partitionvars>>
Init == /\ cursor = 0 /\ saved = 0 /\ attempts = 0
        /\ finding = FALSE /\ phase = "check"
        /\ sequence = 0 /\ reduced = 0 /\ savedSequence = 0 /\ savedReduced = 0
        /\ obligations = {{1,2}} /\ checked = {} /\ partitionRecorded = FALSE /\ splitDone = FALSE
        /\ savedObligations = {{1,2}} /\ savedChecked = {} /\ savedSplitDone = FALSE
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
PartitionRecord == /\ obligations = {{1,2}} /\ partitionRecorded' = TRUE
                   /\ UNCHANGED <<obligations, checked, splitDone, savedObligations, savedChecked, savedSplitDone>>
PartitionStep == /\ obligations = {{1,2}} /\ (partitionRecorded \/ UnsafePartition)
                 /\ obligations' = {{1},{2}} /\ splitDone' = TRUE
                 /\ UNCHANGED <<checked, partitionRecorded, savedObligations, savedChecked, savedSplitDone>>
PartitionHealthy == /\ {2} \in obligations /\ obligations' = obligations \ {{2}}
                    /\ checked' = checked \cup {2}
                    /\ UNCHANGED <<partitionRecorded, splitDone, savedObligations, savedChecked, savedSplitDone>>
PartitionSave == /\ savedObligations' = obligations /\ savedChecked' = checked /\ savedSplitDone' = splitDone
                 /\ UNCHANGED <<obligations, checked, partitionRecorded, splitDone>>
PartitionCrash == /\ obligations' = savedObligations /\ checked' = savedChecked /\ splitDone' = savedSplitDone
                  /\ UNCHANGED <<partitionRecorded, savedObligations, savedChecked, savedSplitDone>>
LostRetry == /\ UnsafeRetry /\ {1} \in obligations /\ obligations' = obligations \ {{1}}
             /\ UNCHANGED <<checked, partitionRecorded, splitDone, savedObligations, savedChecked, savedSplitDone>>
Next == ((((Fail \/ Record \/ Advance \/ Save \/ Healthy \/ Crash) /\ UNCHANGED replayvars)
          \/ ReplayPage \/ ReplaySave \/ UnsafeReplaySave \/ ReplayCrash) /\ UNCHANGED partitionvars)
        \/ ((PartitionRecord \/ PartitionStep \/ PartitionHealthy \/ PartitionSave \/ PartitionCrash \/ LostRetry)
            /\ UNCHANGED oldvars)
Spec == Init /\ [][Next]_vars
RecordedBeforeSkip == (cursor > 0 => finding) /\ (saved > 0 => finding)
ReducerAtCursor == sequence = reduced /\ savedSequence = savedReduced
PartitionAfterRecord == (splitDone => partitionRecorded) /\ (savedSplitDone => partitionRecorded)
RetryCustody == (UNION obligations) \cup checked = {1,2}
               /\ (UNION savedObligations) \cup savedChecked = {1,2}
=============================================================================
