-------------------------- MODULE FairPublication ---------------------------
EXTENDS Naturals, FiniteSets
CONSTANTS FairAdvance, ExactRecheck
VARIABLES cursor, phase, selected, observedPending, pending, offered,
          badEnqueue, crashed
vars == <<cursor, phase, selected, observedPending, pending, offered,
          badEnqueue, crashed>>
\* Two non-candidates precede candidate 3; page width 2 abstracts runtime 32.
Page(c) == {i \in 1..3 : i > c /\ i <= c + 2}
NextCursor(c) == IF c + 2 < 3 THEN c + 2 ELSE 0
Init == /\ cursor = 0 /\ phase = "idle" /\ selected = {}
        /\ observedPending = FALSE /\ pending = TRUE /\ offered = FALSE
        /\ badEnqueue = FALSE /\ crashed = FALSE
Scan == /\ phase = "idle" /\ selected' = Page(cursor)
        /\ observedPending' = pending
        /\ cursor' = IF FairAdvance \/ (3 \in Page(cursor) /\ pending)
                      THEN NextCursor(cursor) ELSE cursor
        /\ phase' = "observed"
        /\ UNCHANGED <<pending, offered, badEnqueue, crashed>>
Publish == LET enqueue == 3 \in selected /\
                 (IF ExactRecheck THEN pending ELSE observedPending)
           IN /\ phase = "observed"
              /\ offered' = (offered \/ enqueue)
              /\ badEnqueue' = (badEnqueue \/ (enqueue /\ ~pending))
              /\ phase' = "idle"
              /\ UNCHANGED <<cursor, selected, observedPending, pending, crashed>>
TaskChange == /\ pending /\ pending' = FALSE
              /\ UNCHANGED <<cursor, phase, selected, observedPending, offered,
                              badEnqueue, crashed>>
\* One restart loses the in-memory cursor. Infinite restarts grant no liveness.
Crash == /\ ~crashed /\ crashed' = TRUE /\ cursor' = 0 /\ phase' = "idle"
         /\ selected' = {} /\ observedPending' = FALSE
         /\ UNCHANGED <<pending, offered, badEnqueue>>
Next == Scan \/ Publish \/ TaskChange \/ Crash
Spec == Init /\ [][Next]_vars /\ WF_vars(Scan) /\ WF_vars(Publish)
TypeOK == /\ cursor \in {0, 2} /\ phase \in {"idle", "observed"}
          /\ selected \subseteq 1..3
          /\ observedPending \in BOOLEAN /\ pending \in BOOLEAN
          /\ offered \in BOOLEAN /\ badEnqueue \in BOOLEAN /\ crashed \in BOOLEAN
Safe == ~badEnqueue
CandidateEventuallyOffered == (<>[]pending) => <>offered
=============================================================================
