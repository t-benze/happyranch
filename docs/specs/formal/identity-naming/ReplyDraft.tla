----------------------------- MODULE ReplyDraft -----------------------------
EXTENDS Naturals
Threads == {1, 2}
\* Each thread starts with revision 1 awaiting a debounced write.
\* Revision 2 replaces it (possibly with identical text). 0 means cleared.
VARIABLES view, draft, saved, flight, lost, repeated
vars == <<view, draft, saved, flight, lost, repeated>>
Entry(r, flag) == [rev |-> r, blocked |-> flag]
Empty == Entry(0, FALSE)
Init == /\ view \in Threads
        /\ draft = [i \in Threads |-> Entry(1, FALSE)]
        /\ saved = [i \in Threads |-> Empty]
        /\ flight = [i \in Threads |-> 0]
        /\ lost = {}
        /\ repeated = FALSE

Navigate == /\ view' \in Threads
            /\ UNCHANGED <<draft, saved, flight, lost, repeated>>

Save(i) == /\ saved' = [saved EXCEPT ![i] = draft[i]]
           /\ UNCHANGED <<view, draft, flight, lost, repeated>>

\* Reload after debounce (or immediate marking), including a different view.
Reload == /\ \A i \in Threads : saved[i].rev = draft[i].rev
          /\ view' \in Threads
          /\ draft' = saved
          /\ UNCHANGED <<saved, flight, lost, repeated>>

Edit == /\ draft[view].rev = 1
        /\ draft' = [draft EXCEPT ![view] = Entry(2, FALSE)]
        /\ UNCHANGED <<view, saved, flight, lost, repeated>>

Submit == /\ draft[view].rev # 0 /\ ~draft[view].blocked
          /\ flight[view] = 0
          /\ flight' = [flight EXCEPT ![view] = draft[view].rev]
          /\ repeated' = repeated \/ (<<view, draft[view].rev>> \in lost)
          /\ UNCHANGED <<view, draft, saved, lost>>

Finish(i, ambiguous) ==
    LET r == flight[i]
        result == IF ambiguous THEN Entry(r, TRUE) ELSE Empty
    IN /\ r # 0
       /\ flight' = [flight EXCEPT ![i] = 0]
       /\ lost' = IF ambiguous THEN lost \cup {<<i, r>>} ELSE lost
       /\ IF draft[i].rev = r
          THEN /\ draft' = [draft EXCEPT ![i] = result]
               /\ saved' = [saved EXCEPT ![i] = result]
          ELSE UNCHANGED <<draft, saved>>
       /\ UNCHANGED <<view, repeated>>

Next == Navigate \/ Reload \/ Edit \/ Submit
        \/ (\E i \in Threads : Save(i) \/ Finish(i, TRUE) \/ Finish(i, FALSE))
Spec == Init /\ [][Next]_vars
NoRepeat == ~repeated
Retained == \A i \in Threads :
    <<i, draft[i].rev>> \in lost => (draft[i].blocked /\ saved[i] = draft[i])
=============================================================================
