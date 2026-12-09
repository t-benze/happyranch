---------------------- MODULE AttachmentBridge ----------------------
EXTENDS Naturals, FiniteSets, Sequences
VARIABLES active, phase, ids, documents, used, admitted, document
vars == <<active, phase, ids, documents, used, admitted, document>>
Ops == 1..3
Live == {op \in Ops: phase[op] \in {"panel", "publishing"}}
Init == /\ active = 0 /\ phase = [op \in Ops |-> "unused"]
        /\ ids = [op \in Ops |-> 0] /\ documents = [op \in Ops |-> 0]
        /\ used = {} /\ admitted = <<>> /\ document = 1
Start(op, id) ==
    /\ active = 0 /\ phase[op] = "unused" /\ id \notin used
    /\ active' = op /\ phase' = [phase EXCEPT ![op] = "panel"]
    /\ ids' = [ids EXCEPT ![op] = id]
    /\ documents' = [documents EXCEPT ![op] = document]
    /\ used' = used \cup {id} /\ admitted' = Append(admitted, <<document, id>>)
    /\ UNCHANGED document
Publish == /\ active # 0 /\ phase[active] = "panel"
           /\ phase' = [phase EXCEPT ![active] = "publishing"]
           /\ UNCHANGED <<active, ids, documents, used, admitted, document>>
CancelOrTargetRetire ==
    /\ active # 0 /\ phase[active] = "panel"
    /\ phase' = [phase EXCEPT ![active] = "cancelled"] /\ active' = 0
    /\ UNCHANGED <<ids, documents, used, admitted, document>>
DocumentRetire ==
    /\ document = 1 /\ document' = 2 /\ used' = {}
    /\ IF active # 0 /\ phase[active] = "panel"
          THEN /\ phase' = [phase EXCEPT ![active] = "cancelled"] /\ active' = 0
          ELSE UNCHANGED <<active, phase>>
    /\ UNCHANGED <<ids, documents, admitted>>
Complete(op) ==
    /\ phase[op] \in {"cancelled", "publishing"}
    /\ phase' = [phase EXCEPT ![op] = "finished"]
    \* Late completion may clear/dismiss only its own native operation.
    /\ active' = IF active = op THEN 0 ELSE active
    /\ UNCHANGED <<ids, documents, used, admitted, document>>
Next == (\E op \in Ops, id \in 1..2: Start(op, id)) \/ Publish
        \/ CancelOrTargetRetire \/ DocumentRetire \/ (\E op \in Ops: Complete(op))
Spec == Init /\ [][Next]_vars
SingleLive == Cardinality(Live) <= 1
ActiveFindsLive == Live = (IF active = 0 THEN {} ELSE {active})
DocumentIDsUnique == Cardinality({admitted[i]: i \in 1..Len(admitted)}) = Len(admitted)
PublishingRetained == \A op \in Ops: phase[op] = "publishing" => active = op
=====================================================================
