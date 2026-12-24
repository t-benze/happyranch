------------------------- MODULE DreamScheduling -------------------------
EXTENDS Naturals, FiniteSets

\* Two competing ticks, two owners in rank order, two local dates.
\* A tick may observe only a subset (late enrollment or deferred owner).
\* BEGIN IMMEDIATE serializes selection against durable rows, including
\* after a crash between commit and delivery. Signal qualification is input.
Agents == {1, 2}
VARIABLES day, waiting, writer, rows, audit, jobs, success, boundary, expected
vars == <<day, waiting, writer, rows, audit, jobs, success, boundary, expected>>
Keys == {r.key : r \in rows}
Admitted == {r.key : r \in {x \in audit : x.admit}}
Pending == {r.key : r \in {x \in rows : x.status = "pending"}}

Init == /\ expected = {}
        /\ day = 1 /\ waiting = {1, 2} /\ writer = 0
        /\ rows = {} /\ audit = {} /\ jobs = {} /\ success = {}
        /\ boundary = [a \in Agents |-> 0]

Begin(t) == /\ t \in waiting /\ writer = 0
            /\ writer' = t /\ waiting' = waiting \ {t}
            /\ UNCHANGED <<day, rows, audit, jobs, success, boundary, expected>>

Commit(cohort, eligible) ==
    LET due == {a \in cohort : <<day,a>> \notin Keys}
        wins(a) == a \in eligible
        requested == {<<day,a>> : a \in cohort \cap eligible} \ Keys
    IN /\ writer # 0 /\ writer' = 0
       /\ expected' = expected \cup requested
       /\ rows' = rows \cup {[key |-> <<day,a>>, start |-> boundary[a],
                              status |-> IF wins(a) THEN "pending" ELSE "skipped"] : a \in due}
       /\ audit' = audit \cup {[key |-> <<day,a>>, admit |-> wins(a)] : a \in due}
       /\ UNCHANGED <<day, waiting, jobs, success, boundary>>

Rollback == /\ writer # 0 /\ waiting' = waiting \cup {writer} /\ writer' = 0
            /\ UNCHANGED <<day, rows, audit, jobs, success, boundary, expected>>
Restart == /\ writer' = 0 /\ waiting' = {1, 2} /\ jobs' = {}
           /\ UNCHANGED <<day, rows, audit, success, boundary, expected>>
Deliver == /\ jobs' = Pending
           /\ UNCHANGED <<day, waiting, writer, rows, audit, success, boundary, expected>>
Finish(k, outcome) ==
    /\ writer = 0 /\ k \in jobs
    /\ rows' = {IF r.key = k THEN [r EXCEPT !.status = outcome] ELSE r : r \in rows}
    /\ jobs' = jobs \ {k}
    /\ success' = IF outcome = "completed" THEN success \cup {k} ELSE success
    /\ boundary' = IF outcome = "completed" THEN [boundary EXCEPT ![k[2]] = day] ELSE boundary
    /\ UNCHANGED <<day, waiting, writer, audit, expected>>
Advance == /\ writer = 0 /\ day = 1 /\ day' = 2 /\ waiting' = {1, 2}
           /\ UNCHANGED <<writer, rows, audit, jobs, success, boundary, expected>>

Next == (\E t \in waiting : Begin(t))
        \/ (\E c, e \in SUBSET Agents : Commit(c, e))
        \/ Rollback \/ Restart \/ Deliver \/ Advance
        \/ (\E k \in jobs, o \in {"completed","failed","skipped"} : Finish(k, o))
Spec == Init /\ [][Next]_vars
UniquePaired == /\ Cardinality(rows) = Cardinality(Keys)
                /\ Cardinality(audit) = Cardinality(Keys)
                /\ Keys = {r.key : r \in audit}
                /\ jobs \subseteq Pending /\ Pending \subseteq Admitted
AllEligible == Admitted = expected
\* A correct audit alone cannot excuse a dropped pending row at commit.
CreatedTogether == [][(expected' \ expected) = (Pending' \ Pending)]_vars
OnlySuccess == \A a \in Agents : (boundary[a] > 0) <=> (\E k \in success : k[2] = a)
=============================================================================
