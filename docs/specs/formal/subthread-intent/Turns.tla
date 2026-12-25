------------------------------ MODULE Turns ---------------------------------
EXTENDS Naturals, Sequences, FiniteSets, TLC
CONSTANTS CheckEpoch, Stable
Actors == {1,2}
Start == [id |-> 7, first |-> "A", budget |-> 2, summary |-> "L"]
VARIABLES original, parent, slot, speaker, pending, budget, winner, prefix,
          terminal, version, custody, history, claims, frozen, epoch, boots,
          packet, delivered, stale, aborted, dropped
disk == <<original,parent,slot,speaker,pending,budget,winner,prefix,
          terminal,version,custody>>
audit == <<history,claims,frozen>>
env == <<epoch,boots>>
wire == <<packet,delivered,stale,aborted,dropped>>
vars == <<disk,audit,env,wire>>

Init == /\ original = Start /\ parent = 0
        /\ slot = 1 /\ speaker = "A" /\ pending = 0 /\ budget = 2
        /\ winner = "" /\ prefix = <<>> /\ terminal = "" /\ version = 1
        /\ custody = 0 /\ history = <<>> /\ claims = <<>> /\ frozen = 0
        /\ epoch = 0 /\ boots = 0 /\ packet = 0 /\ delivered = 0
        /\ stale = FALSE /\ aborted = FALSE /\ dropped = FALSE

Allowed == epoch # 1 /\ (CheckEpoch => epoch = 0)
Open == terminal = "" /\ packet = 0 /\ Allowed
Summary == speaker = "L" /\ winner = ""
Publish == /\ version' = version + 1 /\ packet' = version'
           /\ stale' = (stale \/ epoch # 0)
           /\ UNCHANGED <<original,parent,env,delivered,aborted,dropped>>

Reserve(a) ==
    /\ Open /\ pending = 0
    \* Synthetic closure for exactly the previous reservation is available.
    /\ pending' = a /\ custody' = a
    /\ budget' = IF slot > 2 /\ ~Summary THEN budget - 1 ELSE budget
    /\ claims' = Append(claims, speaker)
    /\ Publish
    /\ UNCHANGED <<slot,speaker,winner,prefix,terminal,history,frozen>>

Nomination == CASE slot = 1 -> "L"
                [] slot = 2 -> "A"
                [] slot = 3 /\ speaker = "L" -> "B"
                [] OTHER -> ""
Result(a,ok) ==
    LET route == IF Summary THEN "" ELSE IF slot = 2 /\ winner # "" THEN winner
                 ELSE IF ok THEN Nomination ELSE ""
    IN /\ Open /\ pending = a
       /\ history' = Append(history, <<speaker,ok>>)
       /\ prefix' = IF ok /\ ~Summary THEN Append(prefix,slot) ELSE prefix
       /\ pending' = 0 /\ winner' = route
       /\ slot' = IF Summary THEN slot ELSE slot + 1
       /\ speaker' = IF slot = 1 THEN "B" ELSE IF route # "" THEN route ELSE "L"
       /\ terminal' = IF Summary THEN
                          IF ok /\ Len(prefix)>0 THEN "finished" ELSE "unresolved"
                       ELSE ""
       /\ frozen' = IF Summary THEN version + 1 ELSE frozen
       /\ Publish /\ UNCHANGED <<claims,budget,custody>>

Stop == /\ Open /\ terminal' = "stopped" /\ pending' = 0
        /\ frozen' = version + 1 /\ Publish
        /\ UNCHANGED <<history,claims,slot,speaker,winner,prefix,budget,custody>>
Release == /\ packet # 0 /\ Allowed /\ packet' = 0 /\ delivered' = packet
           /\ stale' = (stale \/ epoch # 0)
           /\ UNCHANGED <<disk,audit,env,aborted,dropped>>
Lose == /\ packet # 0 /\ packet' = 0 /\ dropped' = TRUE
        /\ UNCHANGED <<disk,audit,env,delivered,stale,aborted>>
Reopen == /\ boots < 2 /\ boots' = boots + 1 /\ packet' = 0
          /\ UNCHANGED <<disk,audit,epoch,delivered,stale,aborted,dropped>>
Change == /\ ~Stable /\ epoch < 2 /\ epoch' = epoch + 1
          /\ UNCHANGED <<disk,audit,wire,boots>>
Rollback == /\ Open /\ ~aborted /\ aborted' = TRUE
            /\ UNCHANGED <<disk,audit,env,packet,delivered,stale,dropped>>
Readback == /\ Allowed /\ packet = 0 /\ delivered # version
            /\ packet' = version
            /\ UNCHANGED <<disk,audit,env,delivered,stale,aborted,dropped>>
Advance == \E a \in Actors : Reserve(a) \/ (\E ok \in BOOLEAN : Result(a,ok))
Next == Advance \/ Stop \/ Release \/ Lose \/ Reopen \/ Change \/ Rollback
        \/ Readback \/ UNCHANGED vars
Spec == Init /\ [][Next]_vars /\ SF_vars(Advance) /\ WF_vars(Readback) /\ SF_vars(Release)

\* Oracle enumerates permitted paths from committed outcomes alone.
Success(i) == IF Len(history) >= i THEN history[i][2] ELSE FALSE
Path == IF Success(1) THEN
          IF Success(3) THEN <<"A","B","L","B","L">> ELSE <<"A","B","L","L">>
        ELSE IF Success(2) THEN <<"A","B","A","L">> ELSE <<"A","B","L">>
Done == Len(history)
Taken == Len(claims)
Safety ==
    /\ original = Start /\ parent = 0 /\ delivered <= version
    /\ frozen = 0 \/ frozen = version
    /\ Taken <= Len(Path) /\ Taken \in Done..(Done+1)
    /\ claims = SubSeq(Path,1,Taken)
    /\ \A i \in 1..Done : history[i][1] = Path[i]
    /\ budget + Cardinality({i \in 1..Taken : i>2 /\ i<Len(Path)}) = 2
    /\ prefix = SelectSeq([i \in 1..Done |-> i], LAMBDA i : Success(i) /\ i<Len(Path))
    /\ version = 1 + Taken + Done + (IF terminal = "stopped" THEN 1 ELSE 0)
    /\ (terminal = "" => (Done < Len(Path) /\ speaker = Path[Done+1]
                          /\ (pending # 0) = (Taken > Done)))
    /\ (pending # 0 => pending = custody)
    /\ (terminal # "" => frozen = version /\ pending = 0)
    /\ (terminal \in {"finished","unresolved"} => Done = Len(Path)
         /\ (terminal = "finished") = (Success(Done) /\ Len(prefix)>0))
Current == ~stale
Available == (Open => ENABLED Advance)
Progress == <>(terminal # "" /\ delivered = version)
Witness == ~(boots = 2 /\ dropped /\ aborted /\ Len(prefix)=4 /\ terminal="finished"
             /\ delivered=version)
=============================================================================
