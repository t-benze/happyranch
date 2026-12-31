-------------------------- MODULE WorkflowAuthoring --------------------------
EXTENDS Naturals, Sequences, FiniteSets
CONSTANT Leak
VARIABLES settings, layout, writer, stage, history, receipts, pairs, ack, observed
vars == <<settings, layout, writer, stage, history, receipts, pairs, ack, observed>>
Creates == {"create", "new"}
Clients == Creates \cup {"editA", "editB", "legacy", "retire1", "retire2"}
Revision(k) == IF k \in {"new","editA"} THEN 2 ELSE 1
Actor(k) == CASE k \in Creates -> "creator"
                 [] k = "editA" -> "editor"
                 [] OTHER -> "founder"
Provenance(k) == IF Actor(k) = "founder" THEN <<>> ELSE <<Actor(k), k, "original">>
Pair(k) == <<k, IF Revision(k) = 1 THEN "founder" ELSE Actor(k)>>
Receipt(k) == <<k, Revision(k), Actor(k), Provenance(k)>>
Edits == {"editA", "editB"}
Retire == {"retire1", "retire2"}
Base(k) == IF k \in Creates THEN 0 ELSE IF k \in {"legacy","retire2"} THEN 2 ELSE 1
Keys == {history[i] : i \in 1..Len(history)}
Ready(k) == /\ layout = 3 /\ Keys \cap Retire = {}
            /\ Receipt(k) \notin receipts /\ Base(k) = Len(history)
Init == /\ settings = <<>> /\ layout = 0 /\ writer = "none" /\ stage = 0
        /\ history = <<>> /\ receipts = {} /\ pairs = {} /\ ack = {} /\ observed = {}
\* Two operators can observe the same old layout. Exclusive acquisition
\* rechecks the observed layout. A stale apply becomes a read-only inspection.
Check == \E i \in 1..2:
          /\ observed' = observed \cup {i}
          /\ UNCHANGED <<settings, layout, writer, stage, history, receipts, pairs, ack>>
Begin == /\ writer = "none"
         /\ IF layout = 0 THEN /\ observed # {} /\ writer' = "ddl"
               ELSE \E k \in Clients : Ready(k) /\ writer' = k
         /\ UNCHANGED <<settings, layout, stage, history, receipts, pairs, ack, observed>>
Width == IF writer = "ddl" THEN 3 ELSE IF writer \in Retire THEN 2 ELSE 5
Insert == /\ writer # "none" /\ stage < Width /\ stage' = stage + 1
          /\ UNCHANGED <<settings, writer, layout, history, receipts, pairs, ack, observed>>
Crash == /\ writer # "none" /\ stage' = 0 /\ writer' = "none"
         /\ layout' = IF Leak /\ writer = "ddl" THEN stage ELSE layout
         /\ history' = IF Leak /\ writer \in Clients /\ stage > 0
                          THEN Append(history,writer) ELSE history
         /\ UNCHANGED <<settings, receipts, pairs, ack, observed>>
Default == <<1, FALSE, 64, {}>>
Allowed == <<1, TRUE, 64, {}>>
Limited == <<1, TRUE, 23, {"A","B"}>>
Disabled == <<1, FALSE, 23, {"A","B"}>>
Before(first) == {<<first>>, <<first, Allowed>>, <<first, Allowed, Limited>>,
                  <<first, Allowed, Limited, Disabled>>}
\* Each command expects the original pin and generation. A stale request
\* with just one current predicate cannot append anything.
Setup == /\ writer = "none" /\ Keys \cap Retire = {} /\ Len(settings) > 0
         /\ \E generation \in 1..3, pin \in 1..2:
              /\ generation = Len(settings) /\ pin = Len(history)
              /\ (generation = 1 \/ settings[generation][1] = 1)
              /\ pin = 1
              /\ settings' = Append(settings, <<Allowed, Limited, Disabled>>[generation])
         /\ UNCHANGED <<layout, writer, stage, history, receipts, pairs, ack, observed>>
Carry == LET prev == settings[Len(settings)]
         IN <<Base(writer)+1, prev[2], prev[3], prev[4] \cap {"C","A","D"}>>
Commit == /\ writer # "none" /\ stage = Width /\ stage' = 0 /\ writer' = "none"
          /\ layout' = 3
          /\ history' = IF writer = "ddl" THEN history ELSE Append(history, writer)
          /\ receipts' = IF writer = "ddl" THEN receipts ELSE receipts \cup {Receipt(writer)}
          /\ pairs' = IF writer \in Clients \ Retire THEN pairs \cup {Pair(writer)} ELSE pairs
          /\ settings' = CASE writer = "create" -> <<Default>>
                              [] writer = "new" -> <<Allowed>>
                              [] writer \in Edits \cup {"legacy"} -> Append(settings, Carry)
                              [] OTHER -> settings
          /\ UNCHANGED <<ack, observed>>
\* Lost acknowledgment is a committed state with no ack. Same-key retry
\* resolves its original row even when another version has since committed.
Recover == \E k \in Keys:
            /\ Receipt(k) \in receipts /\ (k \in Retire \/ Pair(k) \in pairs)
            /\ ack' = ack \cup {<<Receipt(k), Base(k)+1>>}
            /\ UNCHANGED <<settings, layout, writer, stage, history, receipts, pairs, observed>>
Next == Setup \/ Check \/ Begin \/ Insert \/ Crash \/ Commit \/ Recover
Atomic == /\ layout \in {0,3} /\ (layout = 0 => history = <<>>)
          /\ receipts = {Receipt(k) : k \in Keys}
          /\ pairs = {Pair(k) : k \in Keys \ Retire}
          /\ \A r \in receipts:
                 /\ r[2] = IF r[1] \in {"new","editA"} THEN 2 ELSE 1
                 /\ r[4] = IF r[3] = "founder" THEN <<>> ELSE <<r[3], r[1], "original">>
                 /\ r[1] \notin Retire => <<r[1], IF r[2] = 2 THEN r[3] ELSE "founder">> \in pairs
          /\ Cardinality(receipts) = Len(history)
          /\ IF Keys \cap Creates = {} THEN settings = <<>>
                ELSE LET first == IF history[1] = "new" THEN Allowed ELSE Default
                     IN IF Keys \cap Edits = {} THEN settings \in Before(first)
                        ELSE \E prior \in Before(first):
                          LET prev == prior[Len(prior)]
                              caps == IF prev[3] = 23 THEN {"A"} ELSE {}
                              second == Append(prior, <<2, prev[2], prev[3], caps>>)
                          IN settings = IF "legacy" \in Keys
                                        THEN Append(second, <<3, prev[2], prev[3], caps>>)
                                        ELSE second
          /\ Cardinality(Keys \cap Edits) <= 1
          /\ \A i \in 1..Len(history):
                 /\ Base(history[i]) = i-1
                 /\ (history[i] \in Retire => i = Len(history))
          /\ \A pair \in ack : pair[2] \in 1..Len(history) /\ Receipt(history[pair[2]]) = pair[1]
=============================================================================
