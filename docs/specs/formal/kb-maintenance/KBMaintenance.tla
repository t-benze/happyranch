-------------------------- MODULE KBMaintenance --------------------------
EXTENDS Naturals
CONSTANT N
VARIABLES files, rows, summary, stage, installs, reversed, reversalMatch
vars == <<files, rows, summary, stage, installs, reversed, reversalMatch>>
Init == /\ reversalMatch \in BOOLEAN
        /\ reversed = 0
        /\ files = 0 /\ rows = 0 /\ summary = 0 /\ stage = "validate"
        /\ installs = [i \in 1..N |-> 0]
\* reversalMatch includes each restore audit and the index produced by
\* adding any one retired entry back to the final active set.
Refuse == /\ stage = "validate" /\ reversalMatch
          /\ stage' = "refused"
          /\ UNCHANGED <<files, rows, summary, installs, reversed>>
Validate == /\ stage = "validate" /\ summary = 0 /\ ~reversalMatch
            /\ stage' = IF files > rows THEN "commit" ELSE "install"
            /\ UNCHANGED <<files, rows, summary, installs, reversed>>
Install == /\ stage = "install" /\ files < N
           /\ files' = files + 1 /\ stage' = "commit"
           /\ installs' = [installs EXCEPT ![files+1] = @ + 1]
           /\ UNCHANGED <<rows, summary, reversed>>
Commit == /\ stage = "commit" /\ rows' = rows + 1 /\ stage' = "install"
          /\ UNCHANGED <<files, summary, installs, reversed>>
Finish == /\ stage = "install" /\ files = N
          /\ summary' = summary + 1 /\ stage' = "done"
          /\ UNCHANGED <<files, rows, installs, reversed>>
Interrupt == /\ stage \in {"commit", "install", "done"} /\ stage' = "validate"
             /\ UNCHANGED <<files, rows, summary, installs, reversed>>
\* Verified archive-only restore after drift. Count historical moves in
\* files, even when undone. Both audit rows commit together.
Restore == /\ stage = "validate" /\ files = rows + 1
           /\ rows' = rows + 1 /\ reversed' = reversed + 1
           /\ stage' = "unlink" /\ UNCHANGED <<files, summary, installs>>
RestoreCompleted == /\ stage = "done" /\ summary = 1
                    /\ reversed' = reversed + 1 /\ stage' = "unlink"
                    /\ UNCHANGED <<files, rows, summary, installs>>
Project == /\ stage \in {"unlink", "index"}
           /\ stage' = IF stage = "unlink" THEN "index" ELSE "restored"
           /\ UNCHANGED <<files, rows, summary, installs, reversed>>
Retry == /\ stage \in {"unlink", "index", "restored"}
         /\ stage' = "unlink"  \* recheck for a remaining link before reindex
         /\ UNCHANGED <<files, rows, summary, installs, reversed>>
Next == /\ UNCHANGED reversalMatch
        /\ (Refuse \/ Validate \/ Install \/ Commit \/ Finish \/ Interrupt \/ Restore \/ RestoreCompleted \/ Project \/ Retry)
Spec == Init /\ [][Next]_vars
Safe == /\ (reversalMatch => files = 0 /\ rows = 0 /\ summary = 0 /\ reversed = 0)
        /\ reversed <= 1
        /\ (reversed = 1 => stage \in {"unlink", "index", "restored"} /\ rows = files)
        /\ rows <= files /\ files <= rows + 1 /\ files <= N
        /\ \A i \in 1..N : installs[i] <= 1
        /\ summary <= 1 /\ (summary = 1 => rows = N)
=============================================================================
