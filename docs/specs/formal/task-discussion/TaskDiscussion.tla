-------------------------- MODULE TaskDiscussion --------------------------
EXTENDS Naturals

\* One immutable link. Terminal folds all four final root statuses.
VARIABLES terminal, open, sameReaders, state, staged, lostAck, posts, withheld, agent
VARIABLE request
vars == <<request, terminal, open, sameReaders, state, staged, lostAck, posts, withheld, agent>>

Init == /\ terminal \in BOOLEAN /\ open = TRUE /\ sameReaders = TRUE /\ state = "unlinked"
        /\ agent \in {"active", "retired"}
        /\ request = [reader |-> agent, preview |-> terminal, expired |-> FALSE, absent |-> FALSE,
                       winner |-> 0, ack |-> 0, sends |-> 0]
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

\* One participant can retire. Another always stays active. Retirement owns teams_lock while archiving.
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
          /\ agent = request.reader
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

\* Two tabs share a preview, but have distinct request keys. A failed
\* transaction stutters. The link, question and initial decision commit
\* indivisibly, even when no response arrives. A later preview is a new run.
Confirm(k) ==
    /\ state = "unlinked" /\ ~request.expired /\ request.preview = terminal
    /\ agent = request.reader /\ open /\ sameReaders
    /\ state' = IF terminal THEN "inline" ELSE "pending"
    /\ \E response \in {0, k} :
          request' = [request EXCEPT !.winner = k, !.ack = response, !.sends = @ + 1]
    /\ UNCHANGED <<terminal, open, sameReaders, staged, lostAck, posts, withheld, agent>>

\* Command 3 reuses key 1 with a changed digest. Only the original
\* command or a receipt read by its key can recover an acknowledgement.
Recover(cmd) ==
    /\ request.winner # 0 /\ request.ack = 0
    /\ (IF cmd = 3 THEN 1 ELSE cmd) = request.winner
    /\ cmd = request.winner
    /\ request' = [request EXCEPT !.ack = cmd]
    /\ UNCHANGED <<terminal, open, sameReaders, state, staged, lostAck, posts, withheld, agent>>

ExpireOrCheck ==
    /\ \/ /\ ~request.expired /\ request' = [request EXCEPT !.expired = TRUE]
       \/ /\ request.expired /\ request.winner = 0 /\ ~request.absent
          /\ request' = [request EXCEPT !.absent = TRUE]
    /\ UNCHANGED <<terminal, open, sameReaders, state, staged, lostAck, posts, withheld, agent>>

Next == \/ /\ Finish \/ Change \/ Retirement \/ Append \/ Crash \/ Commit \/ Retry
           /\ UNCHANGED request
        \/ \E k \in 1..2 : Confirm(k)
        \/ \E cmd \in 1..3 : Recover(cmd)
        \/ ExpireOrCheck
Spec == Init /\ [][Next]_vars
OneQuestion == /\ request.sends <= 1
               /\ (request.sends = 1) <=> (request.winner # 0)
               /\ (request.winner = 0) <=> (state = "unlinked")
               /\ request.ack \in {0, request.winner}
NoLateSend == request.absent => (request.expired /\ request.winner = 0)
PreviewedOutcome == request.winner # 0 => ((state = "inline") <=> request.preview)
Serialized == staged => agent = request.reader
CleanupDecided == (agent = "retired" /\ request.reader = "active") => state # "pending"
AtMostOne == posts <= 1
NeverAfterWithhold == withheld => (state = "withheld" /\ posts = 0)
Receipt == (posts = 1) <=> (terminal /\ state = "posted")
=============================================================================
