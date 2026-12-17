-------------------------- MODULE TaskDiscussion --------------------------
EXTENDS Naturals

\* One immutable link. Terminal folds all four final root statuses.
VARIABLES terminal, open, sameReaders, state, staged, lostAck, posts, withheld
vars == <<terminal, open, sameReaders, state, staged, lostAck, posts, withheld>>

Init == /\ terminal = FALSE /\ open = TRUE /\ sameReaders = TRUE /\ state = "pending"
        /\ staged = FALSE /\ lostAck = FALSE /\ posts = 0 /\ withheld = FALSE

Finish == /\ ~terminal /\ terminal' = TRUE
          /\ UNCHANGED <<open, sameReaders, state, staged, lostAck, posts, withheld>>

\* Archive and membership writes serialize against the result writer.
Change == /\ ~staged
          /\ \/ /\ open' = ~open /\ UNCHANGED sameReaders
             \/ /\ sameReaders' = ~sameReaders /\ UNCHANGED open
          /\ state' = IF state = "pending" THEN "withheld" ELSE state
          /\ withheld' = (withheld \/ state' = "withheld")
          /\ UNCHANGED <<terminal, staged, lostAck, posts>>

\* Both terminal callback and sweep claim the same writer. A staged
\* append is private until its pending CAS and audit commit together.
Append == /\ ~staged /\ terminal /\ open /\ sameReaders
          /\ state = "pending"
          /\ staged' = TRUE
          /\ UNCHANGED <<terminal, open, sameReaders, state, lostAck, posts, withheld>>

Crash == /\ staged /\ staged' = FALSE
         /\ UNCHANGED <<terminal, open, sameReaders, state, lostAck, posts, withheld>>

Commit == /\ staged /\ staged' = FALSE
          /\ posts' = posts + 1 /\ state' = "posted"
          /\ lostAck' \in BOOLEAN
          /\ UNCHANGED <<terminal, open, sameReaders, withheld>>

Retry == /\ lostAck /\ state = "posted" /\ posts = 1 /\ lostAck' = FALSE
         /\ UNCHANGED <<terminal, open, sameReaders, state, staged, posts, withheld>>

Next == Finish \/ Change \/ Append \/ Crash \/ Commit \/ Retry
Spec == Init /\ [][Next]_vars
AtMostOne == posts <= 1
NeverAfterWithhold == withheld => (state = "withheld" /\ posts = 0)
Receipt == (posts = 1) <=> (terminal /\ state = "posted")
=============================================================================
