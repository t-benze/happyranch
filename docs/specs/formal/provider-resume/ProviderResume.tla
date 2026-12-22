-------------------------- MODULE ProviderResume --------------------------
EXTENDS Naturals
CONSTANT Guard, Escape
VARIABLES generation, writer, selected, stale, pair, attempts, bad
VARIABLES due, lost, posted, index, snapshot, clean
core == <<generation, writer, selected, stale, pair, attempts, bad>>
reply == <<due, lost>>
memory == <<posted, index, snapshot>>
VARIABLES phase, reader, batch
vars == <<core, reply, memory, clean, phase, reader, batch>>

\* generation is a history variable, not stored by the implementation.
\* Two edits cover A -> B -> A. 3 denotes no owner or no saved pair.
Init == /\ reader = "none" /\ batch = "none"
        /\ phase = "free"
        /\ clean = FALSE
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
Launch == /\ phase = "free" /\ ~due /\ Allowed /\ attempts < 2 /\ attempts' = attempts + 1
          /\ bad' = (bad \/ selected # generation)
          /\ UNCHANGED <<generation, writer, selected, pair, stale>>
Complete == /\ phase = "worker" /\ due /\ Allowed /\ attempts > 0 /\ pair' \in {selected,3}
            /\ bad' = (bad \/ selected # generation)
            /\ UNCHANGED <<generation, writer, selected, attempts, stale>>
Release == /\ selected # 3 /\ selected' = 3 /\ stale' = FALSE
           /\ attempts' = 0 /\ UNCHANGED <<generation, writer, pair, bad>>
\* The live pair owner owes an outcome until it is applied or disqualified.
Returned == /\ selected # 3 /\ attempts > 0 /\ ~due /\ phase = "free"
            /\ due' = TRUE /\ phase' = "worker" /\ UNCHANGED <<core, lost, memory>>
Revoked == stale \/ writer \in {"uncertain","held"}
Transient == ~Revoked /\ writer # "idle"
\* A returned lookup waits outside the pool. Writer exit wakes this exact waiter.
Wait == /\ phase = "worker" /\ Transient /\ phase' = "waiting"
        /\ UNCHANGED <<core, reply, memory>>
Retry == /\ phase = "awake" /\ phase' = "worker"
         /\ UNCHANGED <<core, reply, memory>>
Replacement == /\ phase = "awake" /\ Transient
               /\ Escape = "split" /\ lost' = TRUE
               /\ UNCHANGED <<core, due, memory, phase>>
BlockLoop == /\ phase = "worker" /\ Transient /\ Escape = "block"
             /\ phase' = "blocked" /\ UNCHANGED <<core, reply, memory>>
Refuse == /\ phase = "worker" /\ Revoked /\ phase' = "returning"
          /\ due' = FALSE /\ UNCHANGED <<core, lost, memory>>
Join == /\ phase \in {"returning","cancelled"} /\ phase' = "free"
        /\ UNCHANGED <<core, reply, memory>>
Retire == /\ Release
          /\ phase = "free" \/ (Escape = "completion" /\ due /\ writer = "publishing")
          /\ lost' = (lost \/ (due /\ ~Revoked)) /\ due' = FALSE /\ phase' = "free"
          /\ UNCHANGED memory
Abort == /\ due \/ phase = "returning"
         /\ due' = FALSE
         /\ phase' = IF phase \in {"worker","returning"} THEN "cancelled" ELSE "free"
         /\ UNCHANGED <<core, lost, memory>>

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

\* A contended call needs an unrelated loop turn before storage is released.
\* Reader and writer can arrive in either order. Read linearizes at marking.
StartRead == /\ selected = 3 /\ reader = "none" /\ reader' = "select"
             /\ UNCHANGED <<core, reply, memory, phase>>
ReadTick == /\ reader = "select" /\ Escape # "select" /\ reader' = "mark"
            /\ UNCHANGED <<core, reply, memory, phase>>
Mark == /\ reader = "mark" /\ Read /\ reader' = "returned"
        /\ UNCHANGED <<reply, memory, phase>>
CancelRead == /\ reader \in {"select","mark"} /\ reader' = "cancelled"
              /\ UNCHANGED <<core, reply, memory, phase>>
JoinRead == /\ reader \in {"returned","cancelled"} /\ reader' = "none"
            /\ UNCHANGED <<core, reply, memory, phase>>

\* A single original writer owns all physical steps. The transaction
\* and retirement each include their own acquisition and atomic effect.
Site == CASE writer = "idle" -> "acquire"
          [] writer \in {"pending","cancelled","entered"} -> "sql"
          [] writer \in {"committed","original","settling"} -> "retire"
          [] OTHER -> "none"
Submit == /\ batch = "none" /\ Site # "none" /\ batch' = Site
          /\ UNCHANGED <<core, reply, memory, phase>>
Tick == /\ batch \in {"acquire","sql","retire"} /\ Escape # batch
        /\ batch' = "ready" /\ UNCHANGED <<core, reply, memory, phase>>
Advance == /\ IF Site = "none" THEN batch = "none" ELSE batch = "ready"
           /\ WithIndex /\ UNCHANGED phase
           /\ batch' = IF writer' \in {"idle","uncertain"} THEN "returned" ELSE "none"
JoinWriter == /\ batch = "returned" /\ batch' = "joined"
              /\ UNCHANGED <<core, reply, memory, phase>>
Signal == /\ batch = "joined" /\ batch' = "none"
          /\ phase' = IF phase = "waiting" THEN "awake" ELSE phase
          /\ UNCHANGED <<core, reply, memory>>
EarlyWake == /\ Escape = "wake" /\ batch = "retire" /\ phase = "waiting"
             /\ batch' = "early" /\ phase' = "awake"
             /\ UNCHANGED <<core, reply, memory>>
WriterAction == Submit \/ Tick \/ Advance \/ JoinWriter \/ Signal \/ EarlyWake
ReadAction == StartRead \/ ReadTick \/ Mark \/ CancelRead \/ JoinRead
ReplyAction == Returned \/ Retire \/ Abort \/ Wait \/ Retry \/ Replacement
               \/ BlockLoop \/ Refuse \/ Join
               \/ (Launch /\ UNCHANGED <<reply, memory, phase>>)
               \/ (Complete /\ due' = FALSE /\ phase' = "returning" /\ UNCHANGED <<lost, memory>>)
Step == \/ (WriterAction /\ UNCHANGED reader)
        \/ (ReadAction /\ UNCHANGED batch)
        \/ (Post /\ UNCHANGED <<phase, reader, batch>>)
        \/ (reader = "none" /\ ReplyAction /\ UNCHANGED <<reader, batch>>)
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
LoopFree == /\ phase # "blocked"
            /\ reader = "select" => ENABLED ReadTick
            /\ batch \in {"acquire","sql","retire"} => ENABLED Tick
Joined == batch # "early"
Custody == /\ phase # "free" => selected # 3
           /\ due = (phase \in {"worker","waiting","awake"})
           /\ reader # "none" => phase = "free"
Drainable == /\ batch = "none" /\ Site # "none" => ENABLED Submit
             /\ batch = "ready" /\ writer = "idle" => ENABLED Advance
             /\ batch \in {"none","ready"} /\ writer \notin {"idle","held"}
                /\ (Site = "none" \/ batch = "ready") => ENABLED (Advance /\ Rank' < Rank)
             /\ batch = "returned" => ENABLED JoinWriter
             /\ batch = "joined" => ENABLED Signal
             /\ reader = "mark" => ENABLED (Mark \/ CancelRead)
             /\ reader \in {"returned","cancelled"} => ENABLED JoinRead
             /\ phase = "waiting" => writer \notin {"idle","held","uncertain"}
                                      \/ batch \in {"returned","joined"}
             /\ phase = "awake" => ENABLED Retry
             /\ phase = "worker" => ENABLED (Complete \/ Refuse \/ Wait)
             /\ phase \in {"returning","cancelled"} => ENABLED Join
             /\ (selected # 3 /\ phase = "free") => ENABLED Retire
Safe == ~bad /\ pair \in {generation,3}
Fenced == /\ writer # "idle" => ~(ENABLED Launch \/ ENABLED Complete \/ ENABLED Read \/ ENABLED Bootstrap)
          /\ writer \notin {"idle","workspace"} => ~(ENABLED Enter \/ ENABLED SameSelection)
=============================================================================
