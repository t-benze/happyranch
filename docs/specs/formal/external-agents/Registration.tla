---------------------------- MODULE Registration ----------------------------
EXTENDS Naturals, Sequences, FiniteSets, TLC
CONSTANTS Suite, Fault

\* A script constrains scheduling and supplied inputs, never the server result.
\* Each position has an independent expected outcome, checked at the writer.
Keys == {"K","J","L"}
Empty == [id |-> 0, name |-> "", rev |-> 0, due |-> 0, state |-> "missing", log |-> <<>>]
New(i,n,t) == [id |-> i, name |-> n, rev |-> 1, due |-> t+3,
               state |-> "pending", log |-> <<"start">>]
Change(r,s) == [r EXCEPT !.state = s, !.log = Append(@,s)]
Due(r,t) == r.state \in {"pending","claimed"} /\ t >= r.due
Live(r) == r.state \in {"pending","claimed","registered"}
Fold(n) == IF n = "RED" THEN "Red" ELSE n
Create == {"K","Blue","J","Jblue","Upper","L"}
Key(a) == CASE a \in {"J","Jblue","Upper","cancelJ","readJ"} -> "J"
            [] a \in {"L","readL"} -> "L" [] OTHER -> "K"
Name(a) == CASE a \in {"Blue","Jblue","L"} -> "Blue"
             [] a = "Upper" -> "RED" [] OTHER -> "Red"
Revision(a) == IF a \in {"P2","X2","redeem2"} THEN 2 ELSE 1
Confirm == {"F","T","direct"}
Reads == {"read","readJ","readL","id"}
Claim == {"redeem","redeem2","other"}
Modify == {"P","P2","X","X2","cancelJ"}
Result(r,v) == [row |-> r, answer |-> v]
Apply(a,r,t) ==
    CASE a \in Reads \cup {"sweep"} -> Result(r,r.state)
      [] a \in Modify ->
          IF a \in {"X","X2","cancelJ"} /\ r.state = "cancelled"
          THEN Result(r,"cancelled")
          ELSE IF r.state # "pending" \/ (r.rev # Revision(a) /\ Fault # "revision")
          THEN Result(r,"changed")
          ELSE IF a \in {"P","P2"}
          THEN Result([r EXCEPT !.rev = @+1, !.due = t+3,
                                 !.log = Append(@,"replace")],"prompt")
          ELSE Result(Change(r,"cancelled"),"cancelled")
      [] a \in Claim ->
          IF (r.state = "pending" \/ (Fault = "consume" /\ r.state = "claimed"))
             /\ r.rev = Revision(a)
          THEN Result(Change(r,"claimed"),"login") ELSE Result(r,"refused")
      [] OTHER ->
          IF r.state \notin {"claimed","registered"} THEN Result(r,"refused")
          ELSE IF a \in Confirm /\ (r.state = "claimed" \/ Fault = "confirm")
          THEN Result(Change(r,"registered"),"registered")
          ELSE Result(r,r.state)

VARIABLES line, pc, db, clock, slots, files, seen, success, turn
vars == <<line,pc,db,clock,slots,files,seen,success,turn>>
Decide(a) ==
    LET k == Key(a)
        old == db[k]
        isNew == a \in Create /\ (old.id = 0 \/ Fault = "key")
        touches(i) == IF isNew THEN Fold(db[i].name) = Fold(Name(a))
                      ELSE i = k /\ ~(Fault = "expiry" /\ a \in Claim)
        d == [i \in Keys |-> IF touches(i) /\ Due(db[i],clock)
                              THEN Change(db[i],"lapsed") ELSE db[i]]
        busy == \E i \in Keys : Live(d[i]) /\ Fold(d[i].name) = Fold(Name(a))
        count == Cardinality({i \in Keys : db[i].id > 0})
        effect == IF isNew THEN IF busy THEN Result(d[k],"taken")
                                 ELSE Result(New(count+1,Name(a),clock),"prompt")
                  ELSE IF a \in Create THEN Result(d[k],"replay")
                  ELSE Apply(a,d[k],clock)
    IN [next |-> [d EXCEPT ![k] = effect.row], answer |-> effect.answer,
        facts |-> effect.row]

\* One-use request slots. A timeout does not retire a delayed writer.
E(tag,i,v) == [tag |-> tag, i |-> i, v |-> v]
Do(tag) == <<E(tag,0,"")>>
Send(i,a) == <<E("send",i,a)>>
Arrive(i) == <<E("arrive",i,"")>>
Hold(i,a) == Send(i,a) \o Arrive(i)
Write(i,v) == <<E("writer",i,v),E("reply",i,"")>>
Finish(i,how) == <<E(how,i,"")>>
Reply(i,v,how) == Write(i,v) \o Finish(i,how)
Run(i,a,v,how) == Hold(i,a) \o Reply(i,v,how)
OK(i,a,v) == Run(i,a,v,"see")
Lost(i,a,v) == Run(i,a,v,"lost")
Drop(i,a) == Hold(i,a) \o Finish(i,"abort") \o Finish(i,"timeout")
Tick == Do("tick")
At(n) == [i \in 1..n |-> E("tick",0,"")]
Start == OK(1,"K","prompt")
Prep == Start \o Do("ignore") \o Do("origin")
Auth == Prep \o OK(2,"redeem","login") \o Do("partial") \o Do("saved") \o Do("install")
Notes == Do("identity") \o Do("firstTemp") \o Do("first") \o Do("secondTemp") \o Do("both")
Ready == Auth \o OK(3,"me","claimed") \o Notes
Done == Do("success")
Resume(s) == Do("resume") \o OK(10,"me",s) \o
    (IF s = "refused" THEN <<>> ELSE Notes \o
       (IF s = "claimed" THEN OK(11,"F","registered") ELSE <<>>) \o Done)
Line(n,steps) == [name |-> n, steps |-> steps]
Orders == {TRUE,FALSE}
Pair(a,b,first,second) ==
    Hold(1,a) \o Hold(2,b) \o Reply(first,"prompt","lost") \o
    Reply(3-first,second,"see") \o OK(3,IF first=1 THEN a ELSE b,"replay")
Creates ==
    {Line(<<"pair",b,f>>, Pair("K",b,f,CASE b="Upper" -> "taken"
                                          [] b="Jblue" -> "prompt" [] OTHER -> "replay"))
       : b \in {"K","Blue","Upper","Jblue"}, f \in 1..2}
    \cup {
    Line(<<"ambiguity">>, Send(1,"K") \o Finish(1,"timeout") \o OK(2,"read","missing")
      \o OK(3,"J","prompt") \o OK(4,"K","taken") \o OK(5,"read","missing")
      \o OK(6,"cancelJ","cancelled") \o Arrive(1) \o Reply(1,"prompt","lost")
      \o OK(7,"read","pending") \o OK(8,"readJ","cancelled")),
    Line(<<"first-refusal">>, OK(1,"J","prompt") \o OK(2,"K","taken") \o OK(3,"read","missing")),
    Line(<<"no-arrival">>, Send(1,"K") \o Finish(1,"timeout") \o Finish(1,"abort")
      \o OK(2,"read","missing") \o OK(3,"K","prompt")),
    Line(<<"late-close">>, Hold(1,"K") \o Finish(1,"timeout") \o OK(2,"read","missing")
      \o Do("close") \o Reply(1,"prompt","lost") \o At(3) \o OK(3,"sweep","lapsed")),
    Line(<<"history">>, Start \o OK(2,"X","cancelled") \o OK(3,"J","prompt")
      \o OK(4,"K","replay") \o OK(5,"L","prompt") \o OK(6,"readL","pending")),
    Line(<<"reuse">>, Start \o At(3) \o OK(2,"J","prompt") \o OK(3,"K","replay")
      \o OK(4,"read","lapsed"))}
Win(a) == IF a="P" THEN "prompt" ELSE "cancelled"
Race(a,b,f,lost) ==
    LET x == IF f=2 THEN a ELSE b
        y == IF f=2 THEN b ELSE a
    IN Start \o Hold(2,a) \o Finish(2,"timeout") \o OK(4,"read","pending")
       \o Hold(3,b) \o Reply(f,Win(x),IF lost=f THEN "lost" ELSE "see")
       \o Reply(5-f,IF x="X" /\ y="X" THEN "cancelled" ELSE "changed",
                IF lost=f THEN "see" ELSE "lost")
       \o OK(5,"id",IF x="X" THEN "cancelled" ELSE "pending")
Choices ==
    {Line(<<"race",a,b,f,l>>,Race(a,b,f,l)) :
        a \in {"P","X"}, b \in {"P","X"}, f \in 2..3, l \in 2..3}
    \cup {Line(<<"stale",a,f,fresh>>,Start \o Hold(2,a) \o Finish(2,"timeout")
        \o Tick \o OK(3,"P","prompt") \o OK(4,"read","pending") \o Hold(5,a)
        \o Reply(f,"changed","see") \o Reply(7-f,"changed","lost")
        \o OK(6,fresh,CASE fresh="redeem2" -> "login" [] fresh="P2" -> "prompt"
                         [] OTHER -> "cancelled"))
       : a \in {"P","X"}, f \in {2,5}, fresh \in {"redeem2","P2","X2"}}
    \cup {Line(<<"absent",a>>,Start \o Drop(2,a) \o OK(3,"read","pending")
          \o OK(4,a,Win(a))) : a \in {"P","X"}}
    \cup {Line(<<"loss",a>>,Start \o Lost(2,a,Win(a))
          \o OK(3,"id",IF a="P" THEN "pending" ELSE "cancelled")
          \o OK(4,"read",IF a="P" THEN "pending" ELSE "cancelled")
          \o OK(5,a,IF a="P" THEN "changed" ELSE "cancelled")) : a \in {"P","X"}}
    \cup {Line(<<"delayed">>,Start \o Tick \o Hold(2,"P") \o Write(2,"prompt")
          \o Tick \o OK(3,"P2","prompt") \o Finish(2,"see") \o OK(4,"id","pending"))}
Compete(a,f) ==
    Start \o Hold(2,"redeem") \o Hold(3,a) \o
    Reply(f,IF f=2 \/ a="other" THEN "login" ELSE Win(a),"see")
    \o Reply(5-f,IF f=3 \/ a="other" THEN "refused" ELSE "changed","see")
Boundary(a,t) ==
    LET saved == a \in {"direct","me"}
    IN Start \o (IF saved THEN OK(2,"redeem","login") ELSE <<>>) \o Hold(3,a)
       \o At(t) \o Reply(3,CASE t>=3 -> IF a \in Modify THEN "changed" ELSE "refused"
                        [] a="me" -> "claimed" [] a="direct" -> "registered"
                        [] a="redeem" -> "login" [] OTHER -> Win(a),"see")
       \o At(4-t) \o OK(4,"sweep",CASE t>=3 -> "lapsed" [] a="P" -> "pending"
             [] a="X" -> "cancelled" [] a="direct" -> "registered" [] OTHER -> "lapsed")
Timing ==
    {Line(<<"claim",a,f>>,Compete(a,f)) : a \in {"other","X","P"}, f \in 2..3}
    \cup {Line(<<"deadline",a,t>>,Boundary(a,t)) :
            a \in {"P","X","redeem","direct","me"}, t \in 2..4}
    \cup {Line(<<"sweeps">>,Start \o Hold(2,"sweep") \o Tick \o OK(3,"P","prompt")
         \o At(2) \o Reply(2,"pending","see") \o OK(4,"redeem","refused")
         \o Hold(5,"sweep") \o Hold(6,"sweep") \o Tick
         \o Reply(5,"lapsed","see") \o Reply(6,"lapsed","see")),
         Line(<<"registered">>,Ready \o OK(4,"F","registered") \o Done \o At(4)
         \o OK(5,"sweep","registered") \o OK(6,"direct","registered")
         \o OK(7,"other","refused") \o OK(8,"X","changed"))}
Disk ==
    {Line(<<"cut",n>>,SubSeq(Ready,1,n) \o Do("cut") \o
       CASE n <= Len(Prep) -> OK(8,"other","login")
         [] n < Len(Auth) -> At(3) \o OK(8,"sweep","lapsed")
         [] OTHER -> Resume("claimed")) :
       n \in {Len(Start),Len(Start)+1,Len(Prep),Len(Auth)-2,Len(Auth)-1,Len(Auth)}
          \cup (Len(Ready)-5..Len(Ready))}
    \cup {Line(<<"delayed-claim",t>>,Prep \o Hold(2,"redeem") \o Finish(2,"timeout")
        \o OK(3,"read","pending") \o At(t) \o Reply(2,IF t=3 THEN "refused" ELSE "login","lost")
        \o At(3-t) \o OK(4,"read","lapsed")) : t \in {1,3}}
    \cup {Line(<<"no-claim">>,Prep \o Drop(2,"redeem") \o OK(3,"other","login")),
          Line(<<"claim-loss">>,Prep \o Lost(2,"redeem","login") \o At(3) \o OK(3,"sweep","lapsed")),
          Line(<<"truncated">>,Prep \o Hold(2,"redeem") \o Write(2,"login")
                 \o Do("partial") \o Finish(2,"lost") \o At(3) \o OK(3,"sweep","lapsed")),
          Line(<<"first-me">>,Auth \o Lost(3,"me","claimed") \o Resume("claimed")),
          Line(<<"expired-auth">>,Auth \o At(3) \o Resume("refused"))}
Fsilent == Drop(4,"F")
Query == OK(5,"Q","claimed")
Plans ==
    {Line(<<"both",f,how>>,Ready \o Hold(4,"F") \o Finish(4,"timeout") \o Query
       \o Hold(6,"T") \o Reply(f,"registered",IF f=4 THEN "lost" ELSE how)
       \o Reply(10-f,"registered",IF f=4 THEN how ELSE "lost")
       \o (IF how="see" THEN Done ELSE Resume("registered"))) :
          f \in {4,6}, how \in {"lost","see"}}
    \cup {Line(<<"silent-Q",s>>,Ready \o (IF s="claimed" THEN Fsilent ELSE Lost(4,"F",s))
            \o Lost(5,"Q",s) \o Resume(s)) : s \in {"claimed","registered"}}
    \cup {Line(<<"silent-T",s>>,Ready \o Fsilent \o Query
           \o (IF s="claimed" THEN Drop(6,"T") ELSE Lost(6,"T",s))
           \o Resume(s)) : s \in {"claimed","registered"}}
    \cup {Line(<<"expire",i,how>>,Ready \o
          (CASE i=4 -> <<>> [] i=5 -> Fsilent [] OTHER -> Fsilent \o Query)
          \o At(3) \o Run(i,CASE i=4 -> "F" [] i=5 -> "Q" [] OTHER -> "T","refused",how)
          \o (IF i=4 /\ how="lost" THEN OK(5,"Q","refused") ELSE <<>>)
          \o Resume("refused")) : i \in 4..6, how \in {"lost","see"}}
    \cup {Line(<<"after">>,Ready \o Lost(4,"F","registered") \o OK(5,"Q","registered") \o Done),
          Line(<<"before">>,Ready \o Fsilent \o Query \o OK(6,"T","registered") \o Done)}

\* Independent clock and fair scanner after the last finite request.
Progress == {Line(<<"abandon">>,Start), Line(<<"rotated">>,Start \o Tick \o OK(2,"P","prompt")),
             Line(<<"claimed">>,Auth), Line(<<"repair">>,Auth \o Do("cut") \o Resume("claimed"))}
Cases == CASE Fault="key" -> {x \in Creates : x.name = <<"history">>}
           [] Fault="revision" -> {x \in Choices : x.name = <<"stale","X",2,"redeem2">>}
           [] Fault="expiry" -> {x \in Timing : x.name = <<"deadline","redeem",3>>}
           [] Fault="consume" -> {x \in Timing : x.name = <<"claim","other",2>>}
           [] Fault="confirm" -> {x \in Timing : x.name = <<"registered">>}
           [] Fault="files" -> {x \in Plans : x.name = <<"after">>}
           [] Suite="founder" -> Creates \cup Choices
           [] Suite="helper" -> Disk \cup Timing \cup Plans
           [] Suite="progress" -> Progress
           [] OTHER -> Creates \cup Choices \cup Timing \cup Plans \cup Disk
Blank == [a |-> "", phase |-> "free", answer |-> "", facts |-> Empty,
          atSend |-> 0, observed |-> "", timed |-> FALSE, expect |-> ""]
Init ==
    /\ line \in Cases
    /\ pc = 1 /\ clock = 0 /\ turn = FALSE
    /\ db = [i \in Keys |-> Empty]
    /\ slots = [i \in 1..11 |-> Blank]
    /\ files = 0 /\ seen = "" /\ success = FALSE
AtEnd == pc > Len(line.steps)
Stages == <<"ignore","origin","partial","saved","install","identity","firstTemp","first","secondTemp","both">>
Network(e) ==
    LET i == e.i
        s == slots[i]
        set(p) == [s EXCEPT !.phase = p]
        update(q) == slots' = [slots EXCEPT ![i] = q]
        changes == e.tag="writer"
        received == e.tag="see"
    IN /\ UNCHANGED <<clock,files,success>>
       /\ IF received /\ s.a \in Confirm \cup {"me","Q"}
          THEN seen' = s.answer ELSE UNCHANGED seen
       /\ IF changes THEN db' = Decide(s.a).next ELSE UNCHANGED db
       /\ CASE e.tag="send" ->
                  /\ s.phase="free"
                  /\ e.v # "redeem" \/ (files=0 \/ files=2)
                  /\ e.v # "me" \/ files=0 \/ files>=5
                  /\ e.v # "F" \/ (files=10 /\ seen="claimed") \/ Fault="files"
                  /\ e.v # "T" \/ (files=10 /\ slots[5].observed="claimed")
                  /\ e.v # "Q" \/ (slots[4].timed \/ slots[4].phase="lost")
                  /\ update([s EXCEPT !.a=e.v, !.atSend=files, !.phase="sent"])
            [] e.tag="arrive" -> s.phase="sent" /\ update(set("held"))
            [] e.tag="abort" -> s.phase \in {"sent","held"} /\ update(set("aborted"))
            [] e.tag="timeout" -> s.phase \in {"sent","held","aborted"} /\ update([s EXCEPT !.timed=TRUE])
            [] changes ->
                  /\ s.phase="held"
                  /\ update([s EXCEPT !.phase="committed", !.answer=Decide(s.a).answer,
                               !.facts=Decide(s.a).facts, !.expect=e.v])
            [] e.tag="reply" -> s.phase="committed" /\ update(set("reply"))
            [] e.tag="lost" -> s.phase="reply" /\ update(set("lost"))
            [] received -> s.phase="reply" /\ update([s EXCEPT !.phase="seen", !.observed=s.answer])

Local(e) ==
    /\ UNCHANGED <<db,slots>>
    /\ clock' = IF e.tag="tick" THEN clock+1 ELSE clock
    /\ seen' = IF e.tag \in {"resume","cut","close"} THEN "" ELSE seen
    /\ success' = IF e.tag="success" THEN TRUE ELSE success
    /\ IF e.tag \in {"tick","success","close","cut","resume"}
       THEN UNCHANGED files
       ELSE \E p \in 1..Len(Stages) :
             /\ Stages[p]=e.tag
             /\ p=files+1 \/ (p=6 /\ files>=5)
             /\ p # 5 \/ (slots[2].observed="login" /\ files=4)
             /\ p # 6 \/ seen \in {"claimed","registered"}
             /\ files'=p

Advance ==
    /\ ~AtEnd
    /\ pc'=pc+1 /\ UNCHANGED <<line,turn>>
    /\ LET e == line.steps[pc] IN IF e.i=0 THEN Local(e) ELSE Network(e)
Early ==
    /\ Fault="files" /\ files=9 /\ slots[4].phase="free"
    /\ Network(E("send",4,"F")) /\ UNCHANGED <<line,pc,turn>>
Time ==
    /\ AtEnd /\ clock < 8 /\ clock'=clock+1
    /\ UNCHANGED <<pc,line,db,slots,files,seen,success,turn>>
Sweep ==
    /\ AtEnd /\ \E k \in Keys : Due(db[k],clock)
    /\ \E k \in Keys :
          /\ Due(db[k],clock)
          /\ db'=IF Fault="starve" THEN db ELSE [db EXCEPT ![k]=Change(@,"lapsed")]
    /\ turn'=~turn
    /\ UNCHANGED <<pc,line,slots,files,seen,success,clock>>
Rest == AtEnd /\ clock=8 /\ (\A k \in Keys : ~Due(db[k],clock)) /\ UNCHANGED vars
Next == Advance \/ Early \/ Time \/ Sweep \/ Rest
Spec == Init /\ [][Next]_vars /\ WF_vars(Advance) /\ WF_vars(Time) /\ WF_vars(Sweep)

Legal(r) ==
    LET base == <<"start">> \o [i \in 1..(r.rev-1) |-> "replace"]
        claim == Append(base,"claimed")
    IN IF r.id=0 THEN r=Empty
       ELSE /\ r.rev \in 1..3
            /\ CASE r.state="pending" -> r.log=base
                 [] r.state="cancelled" -> r.log=Append(base,"cancelled")
                 [] r.state="claimed" -> r.log=claim
                 [] r.state="registered" -> r.log=Append(claim,"registered")
                 [] r.state="lapsed" -> r.log \in {Append(base,"lapsed"),Append(claim,"lapsed")}
History ==
    /\ \A i \in Keys : Legal(db[i])
    /\ {db[k].id : k \in {j \in Keys : db[j].id>0}} = 1..Cardinality({j \in Keys : db[j].id>0})
    /\ \A i,j \in Keys : (i # j /\ Live(db[i]) /\ Live(db[j])) => Fold(db[i].name) # Fold(db[j].name)
    /\ \A i \in DOMAIN slots :
          LET s == slots[i] IN
          /\ s.answer=s.expect
          /\ s.observed="" \/ s.observed=s.answer
          /\ s.facts.id=0 \/ (s.facts.id=db[Key(s.a)].id /\ s.facts.name=db[Key(s.a)].name)
          /\ s.answer # "prompt" \/ s.a \in Create \cup {"P","P2"}
          /\ s.a \notin {"F","T"} \/ s.atSend=10
    /\ \A k \in Keys :
          LET r == db[k]
              issued == {i \in DOMAIN slots : Key(slots[i].a)=k /\ slots[i].answer="login"}
              prompts == {i \in DOMAIN slots : Key(slots[i].a)=k /\ slots[i].answer="prompt"}
          IN /\ Cardinality(issued)<=1
             /\ Cardinality(prompts)=r.rev
             /\ \A i \in prompts : slots[i].facts.rev <= r.rev
    /\ ~success \/ (files=10 /\ db["K"].state="registered" /\ seen="registered")
    /\ files<5 \/ slots[2].observed="login"

Witness ==
    IF AtEnd /\ clock=8 /\ (\A k \in Keys : ~Due(db[k],clock))
    THEN /\ \A i \in DOMAIN slots : slots[i].phase \in {"free","seen","lost","aborted"}
         /\ PrintT(<<"reached",line.name,pc-1,db["K"].log,files,seen,success>>)
    ELSE TRUE
Finished == <>AtEnd
Abandoned == \A k \in Keys :
    (AtEnd /\ db[k].state \in {"pending","claimed"}) ~> (db[k].state="lapsed")
Repaired == (line.name = <<"repair">> /\ files=5) ~> success
=============================================================================
