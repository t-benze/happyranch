-------------------------- MODULE KBMaintenance --------------------------
\* Legacy import only. Cleanup preview stutters. Applying cleanup and
\* restoring entries are deferred to a follow-up PR (A2).
EXTENDS Naturals
CONSTANT N
VARIABLES files, rows, summary, stage, installs
vars == <<files, rows, summary, stage, installs>>
Init == /\ files = 0 /\ rows = 0 /\ summary = 0 /\ stage = "validate"
        /\ installs = [i \in 1..N |-> 0]
Validate == /\ stage = "validate" /\ summary = 0
            /\ stage' = IF files > rows THEN "commit" ELSE "install"
            /\ UNCHANGED <<files, rows, summary, installs>>
Install == /\ stage = "install" /\ files < N
           /\ files' = files + 1 /\ stage' = "commit"
           /\ installs' = [installs EXCEPT ![files+1] = @ + 1]
           /\ UNCHANGED <<rows, summary>>
Commit == /\ stage = "commit" /\ rows' = rows + 1 /\ stage' = "install"
          /\ UNCHANGED <<files, summary, installs>>
Finish == /\ stage = "install" /\ files = N
          /\ summary' = summary + 1 /\ stage' = "done"
          /\ UNCHANGED <<files, rows, installs>>
Interrupt == /\ stage \in {"commit", "install", "done"} /\ stage' = "validate"
             /\ UNCHANGED <<files, rows, summary, installs>>
Next == Validate \/ Install \/ Commit \/ Finish \/ Interrupt
Spec == Init /\ [][Next]_vars
Safe == /\ rows <= files /\ files <= rows + 1 /\ files <= N
        /\ \A i \in 1..N : installs[i] <= 1
        /\ summary <= 1 /\ (summary = 1 => rows = N)
=============================================================================
