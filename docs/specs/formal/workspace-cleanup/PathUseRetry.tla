--------------------------- MODULE PathUseRetry ----------------------------
EXTENDS Naturals, Sequences
\* Each observation is a fresh full scan. Elapsed ticks share one budget.
\* Churn may coincide with a hit, a binding gap, or expiry.
VARIABLES history, elapsed, verdict
vars == <<history, elapsed, verdict>>
Budget == 3
Limit == 3
Observation == [hit : BOOLEAN, gap : BOOLEAN, churn : BOOLEAN]
Init == /\ history = <<>> /\ elapsed = 0 /\ verdict = "scan"

Observe ==
    /\ verdict = "scan"
    /\ \E r \in Observation, cost \in 0..Budget:
        /\ history' = Append(history, r)
        /\ elapsed' = elapsed + cost
        /\ verdict' = CASE r.hit -> "blocked"
                        [] r.gap \/ elapsed' >= Budget -> "unknown"
                        [] ~r.churn -> "clear"
                        [] Len(history') = Limit -> "unknown"
                        [] OTHER -> "scan"

Next == Observe \/ (verdict # "scan" /\ UNCHANGED vars)
Bounded == Len(history) <= Limit /\ (verdict = "scan" =>
           Len(history) < Limit /\ elapsed < Budget)
Pure(r) == r.churn /\ ~r.hit /\ ~r.gap
Fresh == \A i \in 1..(Len(history)-1): Pure(history[i])
Binding == (verdict = "blocked") = (\E i \in 1..Len(history): history[i].hit)
Clear == IF Len(history) = 0 THEN verdict = "scan"
         ELSE LET last == history[Len(history)] IN
            /\ (verdict = "clear") =
               (~last.hit /\ ~last.gap /\ ~last.churn /\ elapsed < Budget)
            /\ (verdict = "scan") =
               (Pure(last) /\ Len(history) < Limit /\ elapsed < Budget)
=============================================================================
