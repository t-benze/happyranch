-------------------------- MODULE ProviderResume --------------------------
EXTENDS Naturals
CONSTANT Guard, Escape
VARIABLES generation, writer, selected, stale, pair, attempts, bad
VARIABLES due, lost, posted, index, snapshot, clean
core == <<generation, writer, selected, stale, pair, attempts, bad>>
reply == <<due, lost>>
memory == <<posted, index, snapshot>>
vars == <<core, reply, memory, clean>>

\* generation is a history variable, not stored by the implementation.
\* Two edits cover A -> B -> A. 3 denotes no owner or no saved pair.
Init == /\ clean = FALSE
        /\ due = FALSE /\ lost = FALSE
        /\ posted = 0 /\ index = 0 /\ snapshot = 2
        /\ generation = 0 /\ writer = "idle" /\ selected = 3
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
SameLease == /\ writer = "same" /\ writer' = "entered"
             /\ UNCHANGED <<generation, selected, pair, stale, attempts, bad>>
\* Both kinds of writer can enter, then fail before replacement.
Denied == /\ writer \in {"entered", "pending"}
          /\ writer' = "refusal"
          /\ UNCHANGED <<generation, selected, pair, stale, attempts, bad>>
PublishOriginal == /\ writer = "refusal" /\ writer' = "original"
                   /\ UNCHANGED <<generation, selected, pair, stale, attempts, bad>>
CleanExit == /\ writer = "original"
             /\ writer' = IF Escape = "refusal" THEN "uncertain" ELSE "idle"
             /\ UNCHANGED <<generation, selected, pair, stale, attempts, bad>>
ExitFailure == /\ writer \in {"entered","refusal","original","settling"}
               /\ writer' = "uncertain"
               /\ UNCHANGED <<generation, selected, pair, stale, attempts, bad>>
SameWrite == /\ writer = "entered" /\ writer' = "publishing"
             /\ UNCHANGED <<generation, selected, pair, stale, attempts, bad>>
Published == /\ writer = "publishing" /\ writer' = "settling"
             /\ UNCHANGED <<generation, selected, pair, stale, attempts, bad>>
FailedPublication == /\ writer = "publishing"
                     /\ writer' = IF Escape = "same" THEN "idle" ELSE "uncertain"
                     /\ bad' = (bad \/ writer' = "idle")
                     /\ UNCHANGED <<generation, selected, pair, stale, attempts>>
Settle == /\ writer = "settling" /\ writer' = "idle"
          /\ UNCHANGED <<generation, selected, pair, stale, attempts, bad>>
ColdHold == /\ writer = "uncertain" /\ writer' = "held"
            /\ UNCHANGED <<generation, selected, pair, stale, attempts, bad>>
Cancel == /\ writer = "pending" /\ writer' = "cancelled"
          /\ UNCHANGED <<generation, selected, pair, stale, attempts, bad>>
Draining == writer \in {"pending", "cancelled"}
Rollback == /\ (Draining \/ writer = "publishing") /\ writer' = "restoring"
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
Launch == /\ ~due /\ Allowed /\ attempts < 2 /\ attempts' = attempts + 1
          /\ bad' = (bad \/ selected # generation)
          /\ UNCHANGED <<generation, writer, selected, pair, stale>>
Complete == /\ due /\ Allowed /\ attempts > 0 /\ pair' \in {selected,3}
            /\ bad' = (bad \/ selected # generation)
            /\ UNCHANGED <<generation, writer, selected, attempts, stale>>
Release == /\ selected # 3 /\ selected' = 3 /\ stale' = FALSE
           /\ attempts' = 0 /\ UNCHANGED <<generation, writer, pair, bad>>
\* The live pair owner owes an outcome until it is applied or disqualified.
Returned == /\ selected # 3 /\ attempts > 0 /\ ~due
            /\ due' = TRUE /\ UNCHANGED <<core, lost, memory>>
Revoked == stale \/ writer \in {"uncertain","held"}
Retire == /\ Release
          /\ ~due \/ Revoked \/ (Escape = "completion" /\ writer = "publishing")
          /\ lost' = (lost \/ (due /\ ~Revoked)) /\ due' = FALSE
          /\ UNCHANGED memory
Abort == /\ due /\ due' = FALSE /\ UNCHANGED <<core, lost, memory>>

\* One independently committed memory entry. 2 denotes no captured index.
Post == /\ posted = 0 /\ (snapshot = 2 \/ Escape = "index")
        /\ posted' = 1 /\ index' = 1
        /\ UNCHANGED <<core, reply, snapshot>>
WriterStep == Bootstrap \/ Compensate \/ Restored \/ FailedRestore
              \/ SameLease \/ Denied \/ PublishOriginal \/ CleanExit \/ ExitFailure
              \/ SameWrite \/ Published \/ FailedPublication \/ Settle \/ ColdHold
              \/ Enter \/ Lease \/ Refused \/ Residue \/ SettleEntry \/ Hold \/ SameSelection
              \/ Cancel \/ Rollback \/ Failure \/ Reset \/ Finish
WithIndex == /\ WriterStep /\ UNCHANGED <<posted, reply>>
             /\ snapshot' = CASE writer' = "workspace" -> index
                              [] writer' \in {"idle","uncertain"} -> 2
                              [] OTHER -> snapshot
             /\ index' = IF snapshot # 2 /\ writer \in {"undo","restoring"}
                            /\ writer' = "settling" THEN snapshot ELSE index

Step == WithIndex \/ Post \/ Returned \/ Retire \/ Abort
        \/ ((Read \/ Launch) /\ UNCHANGED <<reply, memory>>)
        \/ (Complete /\ due' = FALSE /\ UNCHANGED <<lost, memory>>)
Next == /\ Step
        /\ clean' = (CleanExit \/ Settle)
Spec == Init /\ [][Next]_vars
CleanRelease == clean => writer = "idle"
CompletionKept == ~lost
WinnerKept == index = posted
\* With no new work, every in-flight writer can drain in at most 7 steps.
Rank == CASE writer \in {"idle","held"} -> 0
          [] writer = "uncertain" -> 1
          [] writer \in {"original","settling","committed","unresolved"} -> 2
          [] writer \in {"refusal","restoring","undo"} -> 3
          [] writer \in {"publishing","cancelled"} -> 4
          [] writer \in {"entered","pending"} -> 5
          [] writer \in {"same","leasing"} -> 6
          [] writer = "workspace" -> 7
Drainable == /\ (due /\ writer = "idle" /\ ~stale) => ENABLED Complete
             /\ (due /\ Revoked) => ENABLED Retire
             /\ writer \notin {"idle","held"} => ENABLED (WithIndex /\ Rank' < Rank)
Safe == ~bad /\ pair \in {generation,3}
Fenced == /\ writer # "idle" => ~(ENABLED Launch \/ ENABLED Complete \/ ENABLED Read \/ ENABLED Bootstrap)
          /\ writer \notin {"idle","workspace"} => ~(ENABLED Enter \/ ENABLED SameSelection)
=============================================================================
