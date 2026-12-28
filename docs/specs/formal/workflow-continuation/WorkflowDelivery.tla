-------------------------- MODULE WorkflowDelivery ---------------------------
EXTENDS Naturals, FiniteSets
CONSTANT Fault
Notices == 1..3
Sessions == 1..2
VARIABLES inbox, pending, sid, page, open, receipts, spends, damaged, audited
vars == <<inbox, pending, sid, page, open, receipts, spends, damaged, audited>>
Empty == [present |-> FALSE, owner |-> 0, delivered |-> {}, keys |-> {}]
AllSpent == UNION {spends[s] : s \in Sessions}
FirstPage(S) == {key \in S : Cardinality({j \in S : j < key}) < 2}

Init == /\ inbox = {} /\ pending = {}
        /\ sid = 0 /\ page = {} /\ open = FALSE
        /\ receipts = [s \in Sessions |-> Empty]
        /\ spends = [s \in Sessions |-> {}]
        /\ damaged = FALSE /\ audited = "unchecked"

Arrive(key) == /\ key \in Notices \ inbox
               /\ inbox' = inbox \cup {key} /\ pending' = pending \cup {key}
               /\ audited' = "unchecked"
               /\ UNCHANGED <<sid, page, open, receipts, spends, damaged>>
Take == /\ ~open /\ sid < 2
        /\ sid' = sid + 1 /\ page' = FirstPage(pending) /\ open' = TRUE
        /\ audited' = "unchecked"
        /\ UNCHANGED <<inbox, pending, receipts, spends, damaged>>
Ack(owner, selected) ==
    /\ open /\ selected \subseteq page
    /\ (owner = sid \/ Fault = "crossed")
    /\ pending' = pending \ (IF Fault = "drop" THEN page ELSE selected)
    /\ receipts' = [receipts EXCEPT ![sid] =
                     [present |-> TRUE, owner |-> owner, delivered |-> page, keys |-> selected]]
    /\ spends' = [spends EXCEPT ![sid] = selected]
    /\ open' = FALSE /\ audited' = "unchecked"
    /\ UNCHANGED <<inbox, sid, page, damaged>>
Omitted == Ack(sid, page)
Explicit == \E selected \in SUBSET page : Ack(sid, selected)
Crossed == /\ Fault = "crossed"
           /\ \E prev \in Sessions : prev < sid /\ Ack(prev, page)
Replay(prev) ==
    /\ prev \in Sessions /\ receipts[prev].present
    /\ IF Fault = "stale" /\ open /\ prev < sid
       THEN /\ pending' = pending \ page
            /\ UNCHANGED <<inbox, sid, page, open, receipts, spends, damaged, audited>>
       ELSE UNCHANGED vars
Damage == /\ AllSpent # {} /\ ~damaged /\ damaged' = TRUE
          /\ audited' = "unchecked"
          /\ UNCHANGED <<inbox, pending, sid, page, open, receipts, spends>>
Audit(replaySucceeded, witnessComplete) ==
    /\ audited' = IF replaySucceeded /\ witnessComplete
                  THEN IF damaged THEN "integrity" ELSE "clean"
                  ELSE "incomplete"
    /\ UNCHANGED <<inbox, pending, sid, page, open, receipts, spends, damaged>>
Ordinary == UNCHANGED vars
Next == (\E key \in Notices : Arrive(key)) \/ Take \/ Omitted \/ Explicit \/ Crossed
        \/ (\E prev \in Sessions : Replay(prev)) \/ Damage \/ Ordinary
        \/ (\E replaySucceeded, witnessComplete \in BOOLEAN : Audit(replaySucceeded, witnessComplete))
Spec == Init /\ [][Next]_vars
FairSpec == Spec /\ WF_vars(Take)
PendingOffered == (~open /\ sid < 2 /\ pending # {}) ~> open

BoundReceipt ==
    \A s \in Sessions :
        IF receipts[s].present
        THEN /\ receipts[s].owner = s
             /\ spends[s] = receipts[s].keys
             /\ receipts[s].keys \subseteq receipts[s].delivered
        ELSE spends[s] = {}
Residual == /\ pending = inbox \ AllSpent
            /\ spends[1] \cap spends[2] = {}
AuditHonest == audited = "clean" => ~damaged
=============================================================================
