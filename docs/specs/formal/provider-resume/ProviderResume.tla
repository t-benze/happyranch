-------------------------- MODULE ProviderResume --------------------------
EXTENDS Naturals
CONSTANT Guard
VARIABLES generation, writer, selected, stale, pair, attempts, bad
vars == <<generation, writer, selected, stale, pair, attempts, bad>>

\* generation is a history variable, not stored by the implementation.
\* Two edits cover A -> B -> A. 3 denotes no owner or no saved pair.
Init == /\ generation = 0 /\ writer = "idle" /\ selected = 3
        /\ stale = FALSE /\ pair \in {0,3} /\ attempts = 0 /\ bad = FALSE

Read == /\ selected = 3 /\ writer = "idle"
        /\ selected' = generation
        /\ UNCHANGED <<generation, writer, pair, stale, attempts, bad>>
Enter == /\ generation < 2 /\ writer = "idle" /\ writer' = "pending"
         /\ UNCHANGED <<generation, selected, pair, stale, attempts, bad>>
Cancel == /\ writer = "pending" /\ writer' = "cancelled"
          /\ UNCHANGED <<generation, selected, pair, stale, attempts, bad>>
Draining == writer \in {"pending", "cancelled"}
Rollback == /\ Draining /\ writer' = "restoring"
            /\ UNCHANGED <<generation, selected, pair, stale, attempts, bad>>
Failure == /\ writer = "restoring" /\ writer' \in {"idle","uncertain"}
           /\ UNCHANGED <<generation, selected, pair, stale, attempts, bad>>
Reset == /\ Draining /\ writer' = "committed"
         /\ generation' = generation + 1 /\ pair' = 3
         /\ UNCHANGED <<selected, stale, attempts, bad>>
Finish == /\ writer = "committed" /\ writer' = "idle"
          /\ stale' = (selected # 3)
          /\ UNCHANGED <<generation, selected, pair, attempts, bad>>
Allowed == selected # 3 /\ writer = "idle" /\ (~Guard \/ ~stale)
Launch == /\ Allowed /\ attempts < 2 /\ attempts' = attempts + 1
          /\ bad' = (bad \/ selected # generation)
          /\ UNCHANGED <<generation, writer, selected, pair, stale>>
Complete == /\ Allowed /\ attempts > 0 /\ pair' \in {selected,3}
            /\ bad' = (bad \/ selected # generation)
            /\ UNCHANGED <<generation, writer, selected, attempts, stale>>
Release == /\ selected # 3 /\ selected' = 3 /\ stale' = FALSE
           /\ attempts' = 0 /\ UNCHANGED <<generation, writer, pair, bad>>
Next == Read \/ Enter \/ Cancel \/ Rollback \/ Failure \/ Reset \/ Finish \/ Launch \/ Complete \/ Release
Spec == Init /\ [][Next]_vars
Safe == ~bad /\ pair \in {generation,3}
Fenced == writer # "idle" => ~(ENABLED Launch \/ ENABLED Complete \/ ENABLED Read)
=============================================================================
