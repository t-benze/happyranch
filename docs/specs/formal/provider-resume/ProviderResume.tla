-------------------------- MODULE ProviderResume --------------------------
EXTENDS Naturals
CONSTANT Guard, Escape
VARIABLES generation, writer, selected, stale, pair, attempts, bad
vars == <<generation, writer, selected, stale, pair, attempts, bad>>

\* generation is a history variable, not stored by the implementation.
\* Two edits cover A -> B -> A. 3 denotes no owner or no saved pair.
Init == /\ generation = 0 /\ writer = "idle" /\ selected = 3
        /\ stale = FALSE /\ pair \in {0,3} /\ attempts = 0 /\ bad = FALSE

Read == /\ selected = 3 /\ writer = "idle"
        /\ selected' = generation
        /\ UNCHANGED <<generation, writer, pair, stale, attempts, bad>>
\* From the first possible workspace effect, including on a same-executor save.
Bootstrap == /\ writer = "idle" /\ writer' = "workspace"
             /\ UNCHANGED <<generation, selected, pair, stale, attempts, bad>>
Compensate == /\ writer = "workspace" /\ writer' = "undo"
              /\ UNCHANGED <<generation, selected, pair, stale, attempts, bad>>
Restored == /\ writer = "undo" /\ writer' = "settling"
            /\ UNCHANGED <<generation, selected, pair, stale, attempts, bad>>
FailedRestore == /\ writer = "undo"
                 /\ writer' = IF Escape = "bootstrap" THEN "idle" ELSE "uncertain"
                 /\ bad' = (bad \/ writer' = "idle")
                 /\ UNCHANGED <<generation, selected, pair, stale, attempts>>
Enter == /\ generation < 2 /\ writer \in {"idle","workspace"} /\ writer' = "leasing"
         /\ UNCHANGED <<generation, selected, pair, stale, attempts, bad>>
Lease == /\ writer = "leasing" /\ writer' = "pending"
         /\ UNCHANGED <<generation, selected, pair, stale, attempts, bad>>
\* Failed entry plus no-effect proof and normal settlement permits retry.
Refused == /\ writer \in {"leasing","same"} /\ writer' = "settling"
           /\ UNCHANGED <<generation, selected, pair, stale, attempts, bad>>
\* Durable lease or prepared journal despite no returned fence receipt.
Residue == /\ writer \in {"leasing","same"} /\ writer' = "unresolved"
           /\ UNCHANGED <<generation, selected, pair, stale, attempts, bad>>
\* Neither restored files nor an idle connection can settle this refusal.
SettleEntry == /\ writer = "unresolved"
               /\ writer' = IF Guard THEN "uncertain" ELSE "idle"
               /\ UNCHANGED <<generation, selected, pair, stale, attempts>>
               /\ bad' = (bad \/ writer' = "idle")
\* Includes failed publication after reset.
Hold == /\ writer = "committed" /\ writer' = "uncertain"
        /\ UNCHANGED <<generation, selected, pair, stale, attempts, bad>>
\* An identical or sparse write can still replace bytes and audit success.
SameSelection == /\ writer \in {"idle","workspace"} \/ (~Guard /\ writer = "uncertain")
                 /\ writer' = "same"
                 /\ UNCHANGED <<generation, selected, pair, stale, attempts, bad>>
SameWrite == /\ writer = "same" /\ writer' = "publishing"
             /\ UNCHANGED <<generation, selected, pair, stale, attempts, bad>>
Published == /\ writer = "publishing" /\ writer' = "settling"
             /\ UNCHANGED <<generation, selected, pair, stale, attempts, bad>>
FailedPublication == /\ writer = "publishing"
                     /\ writer' = IF Escape = "same" THEN "idle" ELSE "uncertain"
                     /\ bad' = (bad \/ writer' = "idle")
                     /\ UNCHANGED <<generation, selected, pair, stale, attempts>>
Settle == /\ writer = "settling" /\ writer' \in {"idle","uncertain"}
          /\ UNCHANGED <<generation, selected, pair, stale, attempts, bad>>
ColdHold == /\ writer = "uncertain" /\ writer' = "held"
            /\ UNCHANGED <<generation, selected, pair, stale, attempts, bad>>
Cancel == /\ writer = "pending" /\ writer' = "cancelled"
          /\ UNCHANGED <<generation, selected, pair, stale, attempts, bad>>
Draining == writer \in {"pending", "cancelled"}
Rollback == /\ Draining /\ writer' = "restoring"
            /\ UNCHANGED <<generation, selected, pair, stale, attempts, bad>>
Failure == /\ writer = "restoring" /\ writer' \in {"settling","uncertain"}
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
Next == Bootstrap \/ Compensate \/ Restored \/ FailedRestore
        \/ SameWrite \/ Published \/ FailedPublication \/ Settle \/ ColdHold
        \/ Read \/ Enter \/ Lease \/ Refused \/ Residue \/ SettleEntry \/ Hold \/ SameSelection
        \/ Cancel \/ Rollback \/ Failure \/ Reset \/ Finish \/ Launch \/ Complete \/ Release
Spec == Init /\ [][Next]_vars
Safe == ~bad /\ pair \in {generation,3}
Fenced == /\ writer # "idle" => ~(ENABLED Launch \/ ENABLED Complete \/ ENABLED Read \/ ENABLED Bootstrap)
          /\ writer \notin {"idle","workspace"} => ~(ENABLED Enter \/ ENABLED SameSelection)
=============================================================================
