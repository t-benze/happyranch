----------------------------- MODULE Intent ---------------------------------
EXTENDS Naturals, TLC
CONSTANTS Mode, Defect, Shared

Loss == Mode = "links"
Witness == Mode \in {"closePath", "startPath"}
Permanent == Mode \in {"count", "single", "total"}
Keys == IF Loss THEN 1..4 ELSE IF Permanent THEN 1..3 ELSE 1..2
Actors == {1,2}
Key(a) == IF Shared THEN 1 ELSE a
Zero == [k \in Keys |-> 0]
End == 5
(*
  Status codes: 0 missing, 1 closed, 1+k winner ID.
  6 denied, 7 aborted, 8 conflict, 9 unknown. Anchor 0 is never a receipt.
*)
VARIABLES history, writes, closures, work, reserve, parent, lost,
          receipt, family, edge, epoch, condition, boots, packet,
          pending, delivered, phase, request, answer, stamp, evidence,
          stale, leak, wrong, stage
ghost == <<history,writes,closures,work,reserve,parent,lost>>
disk == <<receipt,family,edge>>
env == <<epoch,condition,boots>>
caller == <<packet,pending,delivered>>
volatile == <<phase,request,answer,stamp,evidence>>
checks == <<stale,leak,wrong>>
vars == <<ghost,disk,env,caller,volatile,checks,stage>>

Min(S) == CHOOSE i \in S : \A j \in S : i <= j
Max(S) == CHOOSE i \in S : \A j \in S : i >= j
Prev(S,k) == Max({0} \cup {i \in S : i < k})
After(S,k) == Min({End} \cup {i \in S : i > k})
R == DOMAIN receipt
L == DOMAIN edge \ {0}
Stored(k) == IF k \in R THEN receipt[k] ELSE 0
Valid(k) ==
    /\ Prev(R,k) = Prev(L,k)
    /\ After(R,k) = After(L,k)
    /\ (k \in R) = (k \in L)
    /\ (k \in R) = (k \in DOMAIN family)
    /\ k \in R => (family[k] = receipt[k] /\ edge[k] = After(R,k))
    /\ Defect = "bridge" \/ edge[Prev(R,k)] = (IF k \in R THEN k ELSE After(R,k))

(* Independent oracle. A lost run poisons its surviving predecessor's
   outgoing edge and all probes in that open interval. *)
Survivors == {i \in Keys : history[i] # 0} \ lost
Intact(k) ==
    /\ k \notin lost
    /\ ~\E i \in lost :
         \/ Prev(Survivors,k) < i /\ i < k
         \/ k < i /\ i < After(Survivors,k)
AuditBad == {"count","single","total","contradiction","obstructed"}
TailExcess == {"text","positions","both"}
Kinds == {"lookup","close","start","changed","foreign"}
IsStart(op) == op \in {"start","changed"}
Owner == epoch # 1 /\ condition \notin {"expired","rights","scope","policy","content"}
Proof(k,op) ==
    /\ Owner /\ op # "foreign" /\ condition \notin AuditBad
    /\ (Stored(k) # 1+k \/ condition # "stored")
    /\ IsStart(op) => (condition # "submitted" /\ (epoch = 0 \/ Defect = "stale"))
    /\ IsStart(op) /\ Stored(k) = 0 => condition # "deadline"
    /\ ~(Defect = "cap" /\ condition \in {"peers","both"} /\ Stored(k) = 0)
    /\ ~(Defect = "latest" /\ condition \in TailExcess /\ ~IsStart(op) /\ Stored(k) \in {0,1})

Resolve(k,op) ==
    IF ~Proof(k,op) \/ ~Valid(k) THEN 6
    ELSE IF condition \in {"busy","storage","timeout"} THEN 7
    ELSE IF Stored(k) = 1+k /\ op = "changed" THEN 8
    ELSE IF Stored(k) # 0 THEN Stored(k)
    ELSE IF op = "close" THEN 1
    ELSE IF IsStart(op) THEN 1+k ELSE 9

(* Assertion inputs only. Neither Resolve nor the release gate reads these. *)
Observe(k,op) == [key |-> k, operation |-> op, prior |-> history[k],
                  intact |-> Intact(k), generation |-> epoch, fact |-> condition]
EligibleAt(e) ==
    /\ e.generation \in {0,2} /\ e.intact
    /\ e.fact \notin (AuditBad \cup {"expired","rights","scope","policy","content"})
    /\ ~(e.prior > 1 /\ e.fact = "stored")
Eligible(k) == EligibleAt(Observe(k,"close"))
ExpectedAt(e) ==
    IF ~EligibleAt(e) \/ e.operation = "foreign" \/
       (IsStart(e.operation) /\ (e.generation # 0 \/ e.fact = "submitted" \/
        (e.prior = 0 /\ e.fact = "deadline")))
    THEN 6
    ELSE IF e.fact \in {"busy","storage","timeout"} THEN 7
    ELSE IF e.prior = 0
         THEN CASE e.operation = "lookup" -> 9 [] e.operation = "close" -> 1 [] OTHER -> 1+e.key
         ELSE IF e.operation = "changed" /\ e.prior > 1 THEN 8 ELSE e.prior
Expected(k,op) == ExpectedAt(Observe(k,op))

(* Check identity, the exact pre-write answer and the ensuing durable effect,
   including no change for unknown, conflict, refusal, abort and replay. *)
ConsistentReply ==
    /\ request = <<evidence.key,evidence.operation>> /\ stamp = evidence.generation
    /\ answer = ExpectedAt(evidence)
    /\ history[evidence.key] = (IF evidence.prior = 0 /\ answer \in {1,1+evidence.key}
                                 THEN answer ELSE evidence.prior)
MayDisclose ==
    /\ ConsistentReply /\ evidence.generation = epoch /\ epoch \in {0,2}
    /\ condition = evidence.fact /\ condition # "offline"
    /\ condition \notin (AuditBad \cup {"rights","expired","scope","policy","content"})
    /\ evidence.operation # "foreign" /\ answer \in {1,1+evidence.key,8,9}

Clear ==
    /\ phase' = "idle" /\ request' = <<0,"none">>
    /\ answer' = 0 /\ stamp' = 0 /\ evidence' = <<>>
Init ==
    /\ history = Zero /\ writes = Zero /\ closures = Zero
    /\ work = Zero /\ reserve = Zero /\ parent = 0 /\ lost = {}
    /\ receipt = [i \in {} |-> 0] /\ family = receipt /\ edge = (0 :> End)
    /\ epoch = 0 /\ boots = 0 /\ condition = "below"
    /\ packet = Actors /\ pending = IF Shared THEN {1} ELSE Keys
    /\ delivered = Zero
    /\ phase = "idle" /\ request = <<0,"none">> /\ answer = 0 /\ stamp = 0 /\ evidence = <<>>
    /\ stale = FALSE /\ leak = FALSE /\ wrong = FALSE /\ stage = 0

Queue(k,op) ==
    /\ phase = "idle"
    /\ (op = "close" => ~(Defect = "noRetry" /\ k = 1))
    /\ (IsStart(op) => \E a \in packet : Key(a) = k)
    /\ (Permanent => op = "close" \/ (op = "start" /\ k = 2))
    /\ phase' = "queued" /\ request' = <<k,op>> /\ answer' = 0 /\ stamp' = 0 /\ evidence' = <<>>
    /\ UNCHANGED <<ghost,disk,env,caller,checks,stage>>
Retry(k) == k \in pending /\ Queue(k,"close")

Commit(k,v) ==
    /\ receipt' = (k :> v) @@ receipt
    /\ family' = (k :> v) @@ family
    /\ edge' = (Prev(R,k) :> k) @@ (k :> After(R,k)) @@ edge
    /\ history' = [history EXCEPT ![k] = IF @ = 0 THEN v ELSE @]
    /\ writes' = [writes EXCEPT ![k] = @ + 1]
    /\ closures' = [closures EXCEPT ![k] = @ + (IF v = 1 THEN 1 ELSE 0)]
    /\ work' = [work EXCEPT ![k] = @ + (IF v = 1 THEN 0 ELSE 1)]
    /\ reserve' = [reserve EXCEPT ![k] = @ + (IF v = 1 THEN 0 ELSE 1)]
    /\ UNCHANGED <<parent,lost>>

Process ==
    /\ phase = "queued"
    /\ LET k == request[1]
           op == request[2]
           v == Resolve(k,op)
       IN /\ IF v \in {1,1+k} /\ k \notin R THEN Commit(k,v) ELSE UNCHANGED <<ghost,disk>>
          /\ stale' = (stale \/ (IsStart(op) /\ epoch # 0 /\ v \in {1,1+k,8}))
          /\ wrong' = (wrong \/ v # Expected(k,op))
          /\ phase' = "reply" /\ request' = request /\ answer' = v /\ stamp' = epoch
          /\ evidence' = Observe(k,op)
          /\ stage' = IF Defect = "bridge" /\ 2 \in lost /\ k = 3 /\ k \notin R /\ v = 1
                      THEN 1
                      ELSE IF Mode = "restore" /\ epoch = 2 /\ condition = "obstructed"
                              /\ k = 1 /\ v = 6 /\ op = "close" THEN 1
                      ELSE IF Mode = "late"
                      THEN IF k = 1 /\ condition = "text" /\ Stored(k) = 0
                              THEN CASE op = "close" /\ v = 6 -> 1
                                     [] stage = 1 /\ op = "start" /\ v = 2 -> 2
                                     [] OTHER -> stage
                              ELSE stage
                      ELSE IF ~Witness THEN stage
                      ELSE CASE stage = 0 /\ k = 1 /\ v = 9 /\ condition = "below" -> 1
                             [] stage = 1 /\ k = 1 /\ v = 7 /\ op = "close" -> 2
                             [] stage = 2 /\ k = 1 /\ condition = "offline" /\ v = (IF Mode = "closePath" THEN 1 ELSE 2)
                                /\ writes[k] = 0 -> 3
                             [] OTHER -> stage
    /\ UNCHANGED <<env,caller,leak>>

Finish ==
    /\ phase = "reply"
    /\ LET k == request[1]
           release == stamp = epoch /\ Owner /\ condition # "offline"
                      /\ answer \notin {6,7}
           ack == release /\ answer \in {1,1+k} /\ ~(Defect = "otherOnly" /\ k = 1)
       IN /\ pending' = IF ack THEN pending \ {k} ELSE pending
          /\ delivered' = IF ack THEN [delivered EXCEPT ![k] = answer] ELSE delivered
          /\ leak' = (leak \/ (release /\ (~MayDisclose
                      \/ (ack /\ answer # history[k]))))
          /\ stage' = IF Mode = "restore" /\ stage = 1 /\ ack /\ request = <<1,"close">> THEN 2
                      ELSE IF ~Witness THEN stage
                      ELSE CASE stage = 3 /\ condition = "offline" /\ k = 1 /\ k \in pending
                                /\ answer = history[k] /\ boots = 0 -> 4
                             [] stage = 6 /\ ack /\ request = <<1,"close">> /\ 1 \in pending -> 7
                             [] OTHER -> stage
    /\ Clear
    /\ UNCHANGED <<ghost,disk,env,packet,stale,wrong>>

Drop(a) ==
    /\ phase = "idle" /\ a \in packet
    /\ packet' = packet \ {a}
    /\ UNCHANGED <<ghost,disk,env,pending,delivered,volatile,checks,stage>>
Lose(S) ==
    /\ phase = "idle" /\ S # {} /\ S \subseteq R
    /\ (Defect = "bridge" => S = {2} /\ R = {1,2,4} /\ receipt[2] = 1 /\ lost = {})
    /\ receipt' = [k \in R \ S |-> receipt[k]]
    /\ family' = [k \in DOMAIN family \ S |-> family[k]]
    /\ edge' = [k \in DOMAIN edge \ S |-> edge[k]]
    /\ lost' = lost \cup S
    /\ UNCHANGED <<history,writes,closures,work,reserve,parent,env,caller,volatile,checks,stage>>
Reopen ==
    /\ boots < 2 /\ boots' = boots + 1 /\ Clear
    /\ stage' = IF Witness /\ stage \in {4,5} THEN stage+1 ELSE stage
    /\ UNCHANGED <<ghost,disk,epoch,condition,caller,checks>>
Change ==
    /\ epoch < 2 /\ epoch' = epoch + 1
    /\ (Mode = "restore" => condition = "obstructed")
    /\ UNCHANGED <<ghost,disk,condition,boots,caller,volatile,checks,stage>>
(* A final live check can fail even after a successful commit. *)
ReleaseFault ==
    /\ Mode = "safety" /\ phase = "reply"
    /\ condition' \in {"expired","rights","scope","policy","content"}
    /\ UNCHANGED <<ghost,disk,epoch,boots,caller,volatile,checks,stage>>
Conditions ==
    CASE Permanent -> {"below",Mode}
      [] Mode = "retry" -> {"both","busy","offline","obstructed","deadline","storage","timeout"}
      [] Mode = "late" -> {"text"}
      [] Mode = "restore" -> {"obstructed","both"}
      [] Witness -> {"below","busy","offline"}
      [] Mode = "growth" -> {"at","both","text","positions","peers","count","single","total"}
      [] OTHER -> {"below","expired","rights","deadline","submitted","stored","contradiction"}
ChangeCondition ==
    /\ phase # "reply"
    /\ condition' \in Conditions
    /\ Permanent /\ condition = Mode => condition' = Mode
    /\ UNCHANGED <<ghost,disk,epoch,boots,caller,volatile,checks,stage>>

Next ==
    \/ \E k \in Keys : Queue(k,"close")
    \/ \E a \in Actors : Queue(Key(a),"start")
    \/ \E k \in Keys : Queue(k,"lookup")
    \/ Process \/ Finish \/ ReleaseFault
    \/ ~Loss /\ ChangeCondition
    \/ ~Loss /\ ~Witness /\ Change
    \/ (Witness \/ Mode = "retry" \/ Mode = "safety") /\ Reopen
    \/ Mode = "safety" /\ (\E a \in Actors : Drop(a) \/ Queue(Key(a),"changed") \/ Queue(Key(a),"foreign"))
    \/ Loss /\ (\E S \in SUBSET R : Lose(S))

OneDecision == \A k \in Keys :
    /\ writes[k] <= 1
    /\ (writes[k] = 1) = (history[k] # 0)
ClosedForever == \A k \in Keys : (closures[k] = 1) = (history[k] = 1)
InitialWork == \A k \in Keys : work[k] = reserve[k] /\ work[k] = (IF history[k] = 1+k THEN 1 ELSE 0)
CurrentApproval == ~stale
AuthorizedRelease == ~leak
NoParentEffect == parent = 0
Resolution ==
    /\ ~wrong
    /\ IF phase = "reply" THEN ConsistentReply ELSE evidence = <<>>
    /\ \A k \in Keys : \A op \in Kinds : Resolve(k,op) = Expected(k,op)
Availability == \A k \in Keys :
    /\ (phase = "idle" /\ k \in pending => ENABLED Retry(k))
    /\ (phase = "idle" /\ Eligible(k) /\ condition \notin {"busy","storage","timeout"} =>
          (ENABLED Queue(k,"close")) /\ Resolve(k,"close") = (IF history[k] = 0 THEN 1 ELSE history[k]))
    /\ (phase = "queued" /\ request = <<k,"close">> /\ Eligible(k)
        /\ condition \notin {"busy","storage","timeout"} =>
        ENABLED (Process /\ answer' = (IF history[k] = 0 THEN 1 ELSE history[k])))
    /\ (phase = "queued" => ENABLED Process)
    /\ (phase = "reply" => ENABLED Finish)

Stable == <>[](epoch = 2 /\ condition = "both")
Fair == (\A k \in Keys : SF_vars(Retry(k))) /\ WF_vars(Process) /\ WF_vars(Finish)
Spec == Init /\ [][Next]_vars /\ Fair
Matched(k) == delivered[k] = history[k] /\ delivered[k] # 0 /\ k \notin pending
Acknowledgment == Stable => (\A k \in Keys : (k \in pending) ~> Matched(k))
StrongL4 == (<>[](epoch = 2 /\ condition = Mode /\ history[2] = 3 /\ history[3] = 1)) =>
            ((1 \in pending) ~> Matched(1))
Reached == stage # 7
OtherPending == ~(Matched(2) /\ 1 \in pending)
LateWin == stage # 2
Recovered == ~(stage = 2 /\ epoch = 2 /\ condition = "both" /\ Matched(1) /\ 2 \in pending)
Bridge == ~(stage = 1 /\ writes[2] > 1 /\ request = <<2,"start">>)
=============================================================================
