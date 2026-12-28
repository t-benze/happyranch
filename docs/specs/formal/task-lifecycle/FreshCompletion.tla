------------------------- MODULE FreshCompletion -------------------------
CONSTANT Fault
VARIABLES status, phase
vars == <<status, phase>>
IDs == {"old", "new"}
Terminal == {"cancelled", "completed", "failed", "superseded"}

Init == /\ status = [i \in IDs |-> IF i = "old" THEN "active" ELSE "absent"]
        /\ phase = [i \in IDs |-> "fresh"]

Start(i) ==
    /\ phase[i] = "fresh" /\ status[i] # "absent"
    /\ phase' = [phase EXCEPT ![i] = IF status[i] = "active" THEN "seen" ELSE "refused"]
    /\ UNCHANGED status

Admit(i) ==
    /\ phase[i] = "seen"
    /\ phase' = [phase EXCEPT ![i] = IF status[i] = "active" \/ Fault = "stale"
                                     THEN "admitted" ELSE "refused"]
    /\ UNCHANGED status

Consume(i) ==
    /\ phase[i] = "admitted"
    /\ IF status[i] = "active" \/ Fault = "blind"
       THEN /\ status' = [status EXCEPT ![i] = "completed"]
            /\ phase' = [phase EXCEPT ![i] = "done"]
       ELSE /\ UNCHANGED status
            /\ phase' = [phase EXCEPT ![i] = "ignored"]

\* An external terminal write can win without erasing an in-flight callback.
Close(i) ==
    /\ status[i] = "active"
    /\ \E outcome \in Terminal : status' = [status EXCEPT ![i] = outcome]
    /\ UNCHANGED phase

Revisit ==
    /\ status["old"] \in {"completed", "failed", "cancelled"}
    /\ status["new"] = "absent"
    /\ status' = [status EXCEPT !["new"] = "active"]
    /\ UNCHANGED phase

Next == Revisit \/ (\E i \in IDs : Start(i) \/ Admit(i) \/ Consume(i) \/ Close(i))
Spec == Init /\ [][Next]_vars

\* Observe state changes independently of the actions and fault switches.
NoLateAdmission == [][\A i \in IDs :
    (phase[i] # "admitted" /\ phase'[i] = "admitted") => status[i] \notin Terminal]_vars
PreserveTerminal == [][\A i \in IDs :
    status[i] \in Terminal => status'[i] = status[i]]_vars

\* Negated reachability probe, enabled only for the witness run.
NoWitness == ~(status["old"] = "cancelled" /\ phase["old"] = "ignored"
               /\ status["new"] = "completed" /\ phase["new"] = "done")
==========================================================================
