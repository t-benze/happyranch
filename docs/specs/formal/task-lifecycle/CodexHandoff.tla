--------------------------- MODULE CodexHandoff ---------------------------
\* One Linux scope with one initial waiting process. The two observations
\* bracket transfer. Only a successful transfer can expose the prompt.
CONSTANT CompareMembersAfterExec
VARIABLES phase, earlyHelper, authorized, helper, root, unit, expired
vars == <<phase, earlyHelper, authorized, helper, root, unit, expired>>

Init == /\ phase = "waiting"
        /\ earlyHelper \in BOOLEAN
        /\ authorized \in BOOLEAN
        /\ helper = FALSE
        /\ root = "original"
        /\ unit = "original"
        /\ expired = FALSE

Transfer == /\ phase = "waiting"
            /\ phase' = IF earlyHelper \/ ~authorized THEN "refused" ELSE "exec"
            /\ UNCHANGED <<earlyHelper, authorized, helper, root, unit, expired>>

Observe == /\ phase = "exec"
           /\ phase' = "observed"
           /\ helper' \in BOOLEAN
           /\ root' \in {"original", "replaced", "exited", "moved", "unknown"}
           /\ unit' \in {"original", "replaced", "unknown"}
           /\ expired' \in BOOLEAN
           /\ UNCHANGED <<earlyHelper, authorized>>

Decide == /\ phase = "observed"
          /\ phase' = IF root = "original" /\ unit = "original" /\ ~expired
                         /\ (~CompareMembersAfterExec \/ ~helper)
                      THEN "ready" ELSE "refused"
          /\ UNCHANGED <<earlyHelper, authorized, helper, root, unit, expired>>

Next == Transfer \/ Observe \/ Decide
Spec == Init /\ [][Next]_vars
AuthorizedOnly == phase \in {"exec", "observed", "ready"} => authorized /\ ~earlyHelper
BoundRoot == phase = "ready" => root = "original" /\ unit = "original" /\ ~expired
HelpersAllowed == phase = "refused" /\ helper =>
                  root # "original" \/ unit # "original" \/ expired
=============================================================================
