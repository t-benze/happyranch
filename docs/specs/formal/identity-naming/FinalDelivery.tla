--------------------------- MODULE FinalDelivery ---------------------------
EXTENDS Naturals

\* One CLI action. Only Ready has an original send ID for reconciliation.
VARIABLES kind, phase, sends, expected, evidence
vars == <<kind, phase, sends, expected, evidence>>

\* Representative IDs and sequence classes. "absent" differs from JSON null.
Fields == [id : {"original", "other", "absent"},
           thread : {"THR-001", "THR-009", "invalid", "null", "absent"},
           seq : {"positiveSafe", "invalid", "null", "absent"}]
Success(r) ==
    /\ r.id = expected.id
    /\ IF expected.target = "create"
          THEN r.thread \in {"THR-001", "THR-009"}
          ELSE r.thread = expected.target
    /\ r.seq = "positiveSafe"
Failure(r) == r.id = expected.id /\ r.thread = "null" /\ r.seq = "null"

Init == /\ kind \in {"Ready", "Shared", "Direct"}
        /\ expected \in [id : {"original"}, target : {"create", "THR-009"}]
        /\ phase = "prepare"
        /\ sends = 0
        /\ evidence = [state |-> "none", receipt |-> "none"]

Prepare == /\ phase = "prepare"
           /\ phase' \in CASE kind = "Ready" -> {"final", "retainReady"}
                            [] kind = "Shared" -> {"final", "uploadRefused"}
                            [] OTHER -> {"final"}
           /\ UNCHANGED <<kind, sends, expected, evidence>>

Submit == /\ phase = "final"
          /\ sends' = sends + 1
          /\ UNCHANGED <<kind, expected>>
          /\ \/ /\ phase' \in {"busy", "ambiguous"}  \* includes loss
                /\ UNCHANGED evidence
             \/ /\ kind # "Ready"
                /\ phase' = "ack"
                /\ UNCHANGED evidence
             \/ /\ kind = "Ready"
                /\ \E r \in Fields :
                      /\ evidence' = [state |-> "direct", receipt |-> r]
                      /\ phase' = IF Success(r) THEN "ack" ELSE "ambiguous"

Check == /\ phase = "ambiguous"
         /\ kind = "Ready"
         /\ \E state \in {"committed", "failed", "nonterminal", "unavailable"}, r \in Fields :
               /\ evidence' = [state |-> state, receipt |-> r]
               /\ phase' = CASE state = "committed" /\ Success(r) -> "confirmed"
                             [] state = "failed" /\ Failure(r) -> "failed"
                             [] OTHER -> "unknown"
         /\ UNCHANGED <<kind, sends, expected>>

Spec == Init /\ [][Prepare \/ Submit \/ Check]_vars
OneFinal == sends <= 1
NoEarlySend == phase \in {"retainReady", "uploadRefused"} => sends = 0
NoFalseSettlement ==
    IF evidence.state = "none" THEN kind = "Ready" => phase \notin {"ack", "confirmed", "failed"}
    ELSE LET r == evidence.receipt
             state == evidence.state
         IN /\ (phase = "ack" <=> state = "direct" /\ Success(r))
            /\ (phase = "ambiguous" <=> state = "direct" /\ ~Success(r))
            /\ (phase = "confirmed" <=> state = "committed" /\ Success(r))
            /\ (phase = "failed" <=> state = "failed" /\ Failure(r))
            /\ (state # "direct" /\ phase \notin {"confirmed", "failed"} => phase = "unknown")
=============================================================================
