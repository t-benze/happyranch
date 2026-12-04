------------------------ MODULE RepositoryRefresh ------------------------
EXTENDS Naturals, Integers
CONSTANT UseReserve
VARIABLES clock, stage, stallAt, stall, quiescent, obligation, intentAt,
          endRecorded, launch
vars == <<clock, stage, stallAt, stall, quiescent, obligation, intentAt,
          endRecorded, launch>>

\* Half-second units: 30s total, 20s new-work cutoff, 22s running cutoff.
Hard == 60
StartCut == IF UseReserve THEN 40 ELSE Hard
RunCut == IF UseReserve THEN 44 ELSE Hard
Max(a, b) == IF a > b THEN a ELSE b
\* intent, attempted, final validator/start, native stop/reap, finished,
\* worker_returned, outer_closed, closed. Records cost .5s in this abstraction;
\* native TERM/KILL costs 2s. One lock stall is 0, 2 or 11 seconds.
Init ==
    /\ clock \in {0, 39, 40}
    /\ stage = 0 /\ stallAt \in 0..7 /\ stall \in {0, 4, 22}
    /\ quiescent \in BOOLEAN /\ obligation = FALSE /\ intentAt = -1
    /\ endRecorded = FALSE /\ launch = FALSE

Skip ==
    /\ stage = 0 /\ clock >= StartCut
    /\ stage' = 8 /\ launch' = TRUE
    /\ UNCHANGED <<clock, stallAt, stall, quiescent, obligation, intentAt, endRecorded>>

Step ==
    /\ stage < 8 /\ (stage # 0 \/ clock < StartCut)
    /\ LET cost == (IF stage = 3 THEN Max(0, RunCut - clock) + 4 ELSE 1)
                   + (IF stage = stallAt THEN stall ELSE 0)
           fits == clock + cost <= Hard /\ (stage # 2 \/ clock < Hard)
                   /\ (stage # 7 \/ endRecorded)
       IN /\ clock' = IF clock + cost > Hard THEN Hard ELSE clock + cost
          /\ stage' = IF fits THEN stage + 1 ELSE 8
          /\ launch' = (fits /\ stage = 7)
          /\ obligation' = (obligation \/ stage = 0)
          /\ intentAt' = IF stage = 0 THEN clock ELSE intentAt
          /\ endRecorded' = (endRecorded \/ (fits /\ stage = 4 /\ quiescent))
    /\ UNCHANGED <<stallAt, stall, quiescent>>

Next == Skip \/ Step
Spec == Init /\ [][Next]_vars /\ WF_vars(Next)
OriginalBudget == clock <= Hard
NoFreshAfterCutoff == intentAt = -1 \/ intentAt < StartCut
OnlyProvenLaunch == launch => (~obligation \/ (endRecorded /\ quiescent))
ShortStallCloses == (stage = 8 /\ stall <= 4 /\ quiescent) => launch
Terminates == <> (stage = 8)
=============================================================================
