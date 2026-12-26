----------------------------- MODULE ReplyDraft -----------------------------
EXTENDS Naturals
Threads == {1, 2}
\* Each thread starts with revision 1 awaiting a debounced write.
\* Revision 2 replaces it (possibly with identical text). 0 means cleared.
VARIABLES view, draft, saved, pending, sent, arrived, lost, repeated, expected
vars == <<view, draft, saved, pending, sent, arrived, lost, repeated, expected>>
Entry(r, flag) == [rev |-> r, blocked |-> flag]
Empty == Entry(0, FALSE)
Init == /\ view \in Threads
        /\ draft = [i \in Threads |-> Entry(1, FALSE)]
        /\ saved = [i \in Threads |-> Empty]
        /\ pending = {} /\ sent = {} /\ arrived = {}
        /\ lost = {} /\ repeated = FALSE
        /\ expected = [i \in Threads |-> 1]

Navigate == /\ view' \in Threads \ {view}
            /\ pending' = pending
            /\ UNCHANGED <<draft, saved, sent, arrived, lost, repeated, expected>>

Save(i) == /\ saved' = [saved EXCEPT ![i] = draft[i]]
           /\ UNCHANGED <<view, draft, pending, sent, arrived, lost, repeated, expected>>

Reload == /\ sent = {} /\ arrived = {}
          /\ \A i \in Threads : saved[i].rev = draft[i].rev
          /\ view' \in Threads
          /\ draft' = saved
          /\ pending' = {}
          /\ UNCHANGED <<saved, sent, arrived, lost, repeated, expected>>

Edit == /\ draft[view].rev = 1
        /\ draft' = [draft EXCEPT ![view] = Entry(2, FALSE)]
        /\ expected' = [expected EXCEPT ![view] = 2]
        /\ UNCHANGED <<view, saved, pending, sent, arrived, lost, repeated>>

\* Even a blocked click or Enter is enabled. Only the client claim and
\* current marker gate dispatch. Neither reads the receiver's state.
Attempt ==
    LET p == <<view, draft[view].rev>>
    IN /\ draft[view].rev # 0
       /\ IF draft[view].blocked \/ p \in pending
          THEN UNCHANGED <<pending, sent>>
          ELSE /\ pending' = pending \cup {p}
               /\ sent' = sent \cup {p}
       /\ UNCHANGED <<view, draft, saved, arrived, lost, repeated, expected>>

Arrive(p) == /\ sent' = sent \ {p}
             /\ repeated' = (repeated \/ p \in (arrived \cup lost))
             /\ arrived' = arrived \cup {p}
             /\ UNCHANGED <<view, draft, saved, pending, lost, expected>>

Finish(p, outcome) ==
    LET i == p[1]
        r == p[2]
        result == IF outcome = "unknown" THEN Entry(r, TRUE) ELSE Empty
    IN /\ arrived' = arrived \ {p}
       /\ pending' = pending \ {p}
       /\ lost' = IF outcome = "unknown" THEN lost \cup {p} ELSE lost
       /\ IF draft[i].rev = r /\ outcome # "refused"
          THEN /\ draft' = [draft EXCEPT ![i] = result]
               /\ saved' = [saved EXCEPT ![i] = result]
          ELSE UNCHANGED <<draft, saved>>
       /\ expected' = IF outcome = "success" /\ expected[i] = r
                       THEN [expected EXCEPT ![i] = 0] ELSE expected
       /\ UNCHANGED <<view, sent, repeated>>

Next == Navigate \/ Reload \/ Edit \/ Attempt
        \/ (\E i \in Threads : Save(i))
        \/ (\E p \in sent : Arrive(p))
        \/ (\E p \in arrived, o \in {"unknown", "success", "refused"} : Finish(p, o))
Spec == Init /\ [][Next]_vars
NoRepeat == ~repeated
MatchingClear == \A i \in Threads : draft[i].rev = expected[i]
Owned == pending = (sent \cup arrived)
Retained == \A i \in Threads :
    <<i, draft[i].rev>> \in lost => (draft[i].blocked /\ saved[i] = draft[i])
=============================================================================
