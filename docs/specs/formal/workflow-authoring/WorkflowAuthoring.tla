-------------------------- MODULE WorkflowAuthoring --------------------------
EXTENDS Naturals, Sequences, FiniteSets
CONSTANT Leak
VARIABLES settings, layout, writer, stage, history, receipts, ack, observed
vars == <<settings, layout, writer, stage, history, receipts, ack, observed>>
Clients == {"create", "editA", "editB", "retire1", "retire2"}
Edits == {"editA", "editB"}
Retire == {"retire1", "retire2"}
Base(k) == IF k = "create" THEN 0 ELSE IF k = "retire2" THEN 2 ELSE 1
Keys == {history[i] : i \in 1..Len(history)}
Ready(k) == /\ layout = 3 /\ Keys \cap Retire = {}
            /\ k \notin receipts /\ Base(k) = Len(history)
Init == /\ settings = <<>> /\ layout = 0 /\ writer = "none" /\ stage = 0
        /\ history = <<>> /\ receipts = {} /\ ack = {} /\ observed = {}
\* Two operators can observe the same old layout. Exclusive acquisition
\* rechecks the observed layout. A stale apply becomes a read-only inspection.
Check == \E i \in 1..2:
          /\ observed' = observed \cup {i}
          /\ UNCHANGED <<settings, layout, writer, stage, history, receipts, ack>>
Begin == /\ writer = "none"
         /\ IF layout = 0 THEN /\ observed # {} /\ writer' = "ddl"
               ELSE \E k \in Clients : Ready(k) /\ writer' = k
         /\ UNCHANGED <<settings, layout, stage, history, receipts, ack, observed>>
Width == IF writer = "ddl" THEN 3 ELSE IF writer \in Retire THEN 2 ELSE 5
Insert == /\ writer # "none" /\ stage < Width /\ stage' = stage + 1
          /\ UNCHANGED <<settings, writer, layout, history, receipts, ack, observed>>
Crash == /\ writer # "none" /\ stage' = 0 /\ writer' = "none"
         /\ layout' = IF Leak /\ writer = "ddl" THEN stage ELSE layout
         /\ history' = IF Leak /\ writer \in Clients /\ stage > 0
                          THEN Append(history,writer) ELSE history
         /\ UNCHANGED <<settings, receipts, ack, observed>>
Default == <<1, FALSE, 64, {}>>
Limited == <<1, TRUE, 23, {"A","B"}>>
\* A settings-only command pinned to version 1, generation 1. The
\* transaction either serializes before edit/retire or becomes stale.
Allow == /\ writer = "none" /\ history = <<"create">> /\ settings = <<Default>>
         /\ settings' = Append(settings, Limited)
         /\ UNCHANGED <<layout, writer, stage, history, receipts, ack, observed>>
Carry == LET prev == settings[Len(settings)]
         IN <<2, prev[2], prev[3], prev[4] \cap {"C","A","D"}>>
Commit == /\ writer # "none" /\ stage = Width /\ stage' = 0 /\ writer' = "none"
          /\ layout' = 3
          /\ history' = IF writer = "ddl" THEN history ELSE Append(history, writer)
          /\ receipts' = IF writer = "ddl" THEN receipts ELSE receipts \cup {writer}
          /\ settings' = CASE writer = "create" -> <<Default>>
                              [] writer \in Edits -> Append(settings, Carry)
                              [] OTHER -> settings
          /\ UNCHANGED <<ack, observed>>
\* Lost acknowledgment is a committed state with no ack. Same-key retry
\* resolves its original row even when another version has since committed.
Recover == \E k \in receipts:
            /\ ack' = ack \cup {<<k, Base(k)+1>>}
            /\ UNCHANGED <<settings, layout, writer, stage, history, receipts, observed>>
Next == Allow \/ Check \/ Begin \/ Insert \/ Crash \/ Commit \/ Recover
Atomic == /\ layout \in {0,3} /\ (layout = 0 => history = <<>>)
          /\ Keys = receipts /\ Cardinality(receipts) = Len(history)
          /\ IF "create" \notin Keys THEN settings = <<>>
                ELSE IF Keys \cap Edits = {}
                     THEN settings \in {<<Default>>, <<Default, Limited>>}
                     ELSE settings \in {<<Default, <<2,FALSE,64,{}>>>>,
                                        <<Default, Limited, <<2,TRUE,23,{"A"}>>>>}
          /\ Cardinality(Keys \cap Edits) <= 1
          /\ \A i \in 1..Len(history):
                 /\ Base(history[i]) = i-1
                 /\ (history[i] \in Retire => i = Len(history))
          /\ \A pair \in ack : pair[2] \in 1..Len(history) /\ history[pair[2]] = pair[1]
=============================================================================
