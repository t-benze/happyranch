------------------------ MODULE RepositoryRefresh ------------------------
EXTENDS Naturals, Integers
CONSTANTS UseReserve, StallBound
VARIABLES clock, stage, stallAt, stall, quiescent, obligation, intentAt,
          endRecorded, launch
vars == <<clock, stage, stallAt, stall, quiescent, obligation, intentAt,
          endRecorded, launch>>

\* Quarter-second units: 30s total, 18s new-work cutoff, 20s running cutoff.
Hard == 120
StartCut == IF UseReserve THEN 72 ELSE Hard
RunCut == IF UseReserve THEN 80 ELSE Hard
Max(a, b) == IF a > b THEN a ELSE b
\* intent, attempted, final validator/start, native stop/reap, consumed,
\* finished, worker_returned, outer_closed, closed, launch. Records cost .5s,
\* launch .25s, and native TERM/KILL plus exit capture 2.25s. One stall is
\* 0, the guaranteed 5s bound, 6s, 10s or 11s; longer stalls may refuse.
Init ==
    /\ clock \in {0, 71, 72}
    /\ stage = 0 /\ stallAt \in 0..9 /\ stall \in {0, StallBound, 24, 40, 44}
    /\ quiescent \in BOOLEAN /\ obligation = FALSE /\ intentAt = -1
    /\ endRecorded = FALSE /\ launch = FALSE

Skip ==
    /\ stage = 0 /\ clock >= StartCut
    /\ stage' = 10 /\ launch' = TRUE
    /\ UNCHANGED <<clock, stallAt, stall, quiescent, obligation, intentAt, endRecorded>>

Step ==
    /\ stage < 10 /\ (stage # 0 \/ clock < StartCut)
    /\ LET cost == (IF stage = 3 THEN Max(0, RunCut - clock) + 9 ELSE IF stage = 9 THEN 1 ELSE 2)
                   + (IF stage = stallAt THEN stall ELSE 0)
           fits == clock + cost <= Hard /\ (stage # 2 \/ clock < Hard)
                   /\ (stage # 9 \/ endRecorded)
       IN /\ clock' = IF clock + cost > Hard THEN Hard ELSE clock + cost
          /\ stage' = IF fits THEN stage + 1 ELSE 10
          /\ launch' = (fits /\ stage = 9)
          /\ obligation' = (obligation \/ stage = 0)
          /\ intentAt' = IF stage = 0 THEN clock ELSE intentAt
          /\ endRecorded' = (endRecorded \/ (fits /\ stage = 5 /\ quiescent))
    /\ UNCHANGED <<stallAt, stall, quiescent>>

Next == Skip \/ Step
Spec == Init /\ [][Next]_vars /\ WF_vars(Next)
OriginalBudget == clock <= Hard
NoFreshAfterCutoff == intentAt = -1 \/ intentAt < StartCut
OnlyProvenLaunch == launch => (~obligation \/ (endRecorded /\ quiescent))
ShortStallCloses == (stage = 10 /\ stall <= StallBound /\ quiescent) => launch
LongEndStallRefuses == (stage = 10 /\ stallAt = 5 /\ stall >= 40 /\ obligation) => ~launch
Terminates == <> (stage = 10)
=============================================================================
