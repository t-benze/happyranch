-------------------------- MODULE TaskDiscussion --------------------------
EXTENDS Naturals

\* One immutable link. Terminal folds all four final root statuses.
VARIABLES terminal, open, sameReaders, state, staged, lostAck, posts, withheld, agent
vars == <<terminal, open, sameReaders, state, staged, lostAck, posts, withheld, agent>>

Init == /\ terminal = FALSE /\ open = TRUE /\ sameReaders = TRUE /\ state = "pending"
        /\ agent = "active"
        /\ staged = FALSE /\ lostAck = FALSE /\ posts = 0 /\ withheld = FALSE

Finish == /\ ~terminal /\ terminal' = TRUE
          /\ UNCHANGED <<open, sameReaders, state, staged, lostAck, posts, withheld, agent>>

WithholdPending == /\ state' = IF state = "pending" THEN "withheld" ELSE state
                   /\ withheld' = (withheld \/ state' = "withheld")

\* Archive and membership writes serialize against the result writer.
Change == /\ ~staged
          /\ \/ /\ open' = ~open /\ UNCHANGED sameReaders
             \/ /\ sameReaders' = ~sameReaders /\ UNCHANGED open
          /\ WithholdPending
          /\ UNCHANGED <<terminal, staged, lostAck, posts, agent>>

\* One participant suffices. Retirement owns teams_lock while archiving.
\* A crash releases the lock but leaves a missing active definition.
Retirement == /\ ~staged
              /\ \/ /\ agent = "active" /\ agent' = "archiving"
                    /\ UNCHANGED <<state, withheld>>
                 \/ /\ agent = "archiving" /\ agent' = "missing"
                    /\ UNCHANGED <<state, withheld>>
                 \/ /\ agent \in {"archiving", "missing"}
                    /\ \/ /\ agent' = "active" \* compensation or restoration
                          /\ UNCHANGED <<state, withheld>>
                       \/ /\ agent' = "retired" /\ WithholdPending
              /\ UNCHANGED <<terminal, open, sameReaders, staged, lostAck, posts>>

\* Both terminal callback and sweep claim the same writer. A staged
\* append is private until its pending CAS and audit commit together.
Append == /\ ~staged /\ terminal /\ open /\ sameReaders
          /\ agent = "active"
          /\ state = "pending"
          /\ staged' = TRUE
          /\ UNCHANGED <<terminal, open, sameReaders, state, lostAck, posts, withheld, agent>>

Crash == /\ staged /\ staged' = FALSE
         /\ UNCHANGED <<terminal, open, sameReaders, state, lostAck, posts, withheld, agent>>

Commit == /\ staged /\ staged' = FALSE
          /\ posts' = posts + 1 /\ state' = "posted"
          /\ lostAck' \in BOOLEAN
          /\ UNCHANGED <<terminal, open, sameReaders, withheld, agent>>

Retry == /\ lostAck /\ state = "posted" /\ posts = 1 /\ lostAck' = FALSE
         /\ UNCHANGED <<terminal, open, sameReaders, state, staged, posts, withheld, agent>>

Next == Finish \/ Change \/ Retirement \/ Append \/ Crash \/ Commit \/ Retry
Spec == Init /\ [][Next]_vars
Serialized == staged => agent = "active"
CleanupDecided == agent = "retired" => state # "pending"
AtMostOne == posts <= 1
NeverAfterWithhold == withheld => (state = "withheld" /\ posts = 0)
Receipt == (posts = 1) <=> (terminal /\ state = "posted")
=============================================================================
