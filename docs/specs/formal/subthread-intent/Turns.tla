------------------------------ MODULE Turns ---------------------------------
EXTENDS Naturals, Sequences, FiniteSets, TLC
CONSTANTS CheckEpoch, Stable
Actors == {1,2}
Start == [id |-> 7, first |-> "A", budget |-> 2, summary |-> "L"]
VARIABLES original, parent, slot, speaker, pending, budget, winner, prefix,
          terminal, version, custody, history, claims, frozen, epoch, boots,
          packet, delivered, stale, aborted, dropped, selection
disk == <<original,parent,slot,speaker,pending,budget,winner,prefix,
          terminal,version,custody>>
audit == <<history,claims,frozen>>
env == <<epoch,boots>>
wire == <<packet,delivered,stale,aborted,dropped>>
vars == <<disk,audit,env,wire,selection>>

KeyedInit == /\ original = Start /\ parent = 0
        /\ slot = 1 /\ speaker = "A" /\ pending = 0 /\ budget = 2
        /\ winner = "" /\ prefix = <<>> /\ terminal = "" /\ version = 1
        /\ custody = 0 /\ history = <<>> /\ claims = <<>> /\ frozen = 0
        /\ epoch = 0 /\ boots = 0 /\ packet = 0 /\ delivered = 0
        /\ stale = FALSE /\ aborted = FALSE /\ dropped = FALSE

Init == KeyedInit /\ selection = 0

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
Next == /\ (Advance \/ Stop \/ Release \/ Lose \/ Reopen \/ Change \/ Rollback \/ Readback
             \/ UNCHANGED <<disk,audit,env,wire>>)
        /\ UNCHANGED selection
Spec == /\ Init /\ [][Next]_vars
        /\ SF_vars(Advance /\ UNCHANGED selection)
        /\ WF_vars(Readback /\ UNCHANGED selection)
        /\ SF_vars(Release /\ UNCHANGED selection)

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

\* Separate disconnected selection search. Decisions have the same initial
\* phase and version. Assignment and child identity are distinct domains.
Assignments == [A |-> [intent |-> 7, child |-> "A", generation |-> 0, deadline |-> 1],
                B |-> [intent |-> 8, child |-> "B", generation |-> 0, deadline |-> 1]]
SelectionGuard == TRUE
SelectionEndGuard == TRUE
SelectionFirstGuard == TRUE
CurrentGuard == TRUE
Disabled == FALSE
NoPacket == [id |-> "", version |-> 0, phase |-> ""]
SelectedInit == /\ KeyedInit
                /\ selection =
                    [stage |-> "idle", action |-> "", bound |-> Assignments.A,
                     requested |-> "", indexed |-> 0, loaded |-> 0, first |-> 0,
                     version |-> [A |-> 1, B |-> 1], steps |-> [A |-> 0, B |-> 0],
                     epoch |-> 0, control |-> TRUE, work |-> 0, window |-> 1,
                     expected |-> 0, response |-> NoPacket, wrong |-> FALSE, stale |-> FALSE,
                     refused |-> FALSE, opened |-> FALSE, pending |-> FALSE,
                     outcome |-> "", disposed |-> FALSE, late |-> FALSE,
                     disposition |-> FALSE, lost |-> FALSE, reopens |-> 0, reads |-> 0]

s == selection
Live == s.control /\ s.epoch = s.bound.generation
CurrentSelection == Live \/ (~CurrentGuard /\ s.epoch = 2)
CorrectSelection == s.bound.child = s.requested
Phase(v) == IF v = 1 THEN "opening" ELSE "stopped"
Packet(id, v) == [id |-> id, version |-> v, phase |-> Phase(v)]
Move(stage) == [s EXCEPT !.stage = stage, !.stale = @ \/ ~Live]

\* The bound assignment comes from the owner, independently of the request.
Choose(action, request, expected) ==
    /\ s.stage = "idle" /\ Live
    /\ IF action = "stop"
          THEN s.opened /\ ~s.pending /\ s.outcome = "" /\ request = "A"
          ELSE IF s.lost THEN s.reopens = s.reads + 1 /\ request = "A"
               ELSE ~s.opened /\ (request = "A" \/ ~s.refused)
    /\ selection' = [s EXCEPT !.stage = "entry", !.action = action, !.requested = request,
             !.expected = expected, !.window = 1, !.first = 0, !.indexed = 0,
             !.loaded = 0, !.response = NoPacket, !.disposed = FALSE,
             !.pending = @ \/ action = "stop"]

Enter ==
    /\ s.stage = "entry" /\ Live
    /\ IF SelectionGuard /\ ~CorrectSelection
          THEN selection' = [s EXCEPT !.stage = "idle", !.refused = TRUE]
          ELSE selection' = Move("waiting")

\* A separate step after connection/BEGIN allows loss during either wait.
Layout == /\ s.stage = "waiting" /\ CurrentSelection
          /\ selection' = Move("layout")
Lookup ==
    /\ s.stage = "layout" /\ CurrentSelection
    /\ LET found == Assignments[s.requested].intent
       IN /\ (SelectionGuard => found = s.bound.intent)
          /\ selection' = [Move("indexed") EXCEPT !.indexed = found]
Load ==
    /\ s.stage = "indexed" /\ CurrentSelection
    /\ LET identity == CHOOSE child \in {"A", "B"} : Assignments[child].intent = s.indexed
           loaded == [identity |-> identity, intent |-> s.indexed, version |-> s.version[identity],
                      bounds |-> <<0, 9>>, anchors |-> <<7, 8>>, seal |-> s.indexed]
       IN /\ (SelectionGuard => loaded.identity = s.bound.child /\ loaded.seal = s.bound.intent)
          /\ IF s.window = 1
                THEN selection' = [Move("commit") EXCEPT !.loaded = loaded,
                             !.wrong = @ \/ loaded.identity # s.bound.child]
                ELSE /\ loaded = s.first
                     /\ selection' = [Move("effect") EXCEPT !.loaded = loaded]
Effect ==
    /\ s.stage = "effect" /\ CurrentSelection
    /\ s.action # "stop" \/ (s.expected = s.first.version /\ s.first.version = 1)
    /\ selection' = Move("commit")
CommitSelection ==
    /\ s.stage = "commit" /\ CurrentSelection
    /\ LET changing == s.action = "stop" /\ s.window = 2
           id == s.loaded.identity
       IN selection' = [Move("dispose") EXCEPT
                 !.version[id] = IF changing THEN @ + 1 ELSE @,
                 !.steps[id] = IF changing THEN @ + 1 ELSE @,
                 !.outcome = IF changing THEN "committed" ELSE @]
DisposeSelection ==
    /\ s.stage = "dispose" /\ CurrentSelection
    /\ selection' = [Move("validate") EXCEPT !.disposed = (s.window = 2)]
ExpireSelection ==
    /\ s.stage = "validate" /\ ~s.late
    /\ selection' = [s EXCEPT !.late = TRUE]
ValidateSelection ==
    /\ s.stage = "validate" /\ CurrentSelection
    /\ IF s.late /\ (IF s.window = 1 THEN SelectionFirstGuard ELSE SelectionEndGuard)
          THEN selection' = [Move("refused") EXCEPT
                     !.outcome = IF s.window = 2 /\ s.action = "stop" THEN "unknown" ELSE @]
          ELSE IF s.window = 1
               THEN selection' = [Move("between") EXCEPT !.first = s.loaded]
               ELSE selection' = Move("release")
Between ==
    /\ s.stage = "between" /\ CurrentSelection
    /\ s.action # "stop" \/ s.expected = s.first.version
    /\ selection' = [Move("entry") EXCEPT !.window = 2, !.indexed = 0, !.loaded = 0]
ReturnSelection ==
    /\ s.stage = "release" /\ CurrentSelection /\ s.disposed
    /\ LET id == s.loaded.identity
           answer == Packet(id, s.version[id])
       IN selection' = [Move(IF s.action = "stop" THEN "returned" ELSE "idle") EXCEPT
                 !.response = answer,
                 !.opened = @ \/ (s.action = "read" /\ ~s.lost),
                 !.reads = IF s.lost THEN @ + 1 ELSE @]
Disposition ==
    /\ s.stage = "returned" /\ CurrentSelection
    /\ selection' = [Move("disposition") EXCEPT !.disposition = TRUE, !.pending = FALSE]
Withhold ==
    /\ s.stage = "disposition" /\ CurrentSelection
    /\ selection' = [Move("idle") EXCEPT !.response = NoPacket, !.lost = TRUE]
SelectionReopen ==
    /\ s.stage = "idle" /\ s.lost /\ s.reopens = s.reads /\ s.reopens < 2
    /\ CurrentSelection
    /\ selection' = [s EXCEPT !.reopens = @ + 1, !.response = NoPacket]

\* Work time and live control expire independently. Neither permits old
\* authority to revive after first loss, even if the live gate is regranted.
WorkExpires == /\ s.work < s.bound.deadline /\ selection' = [s EXCEPT !.work = @ + 1]
ControlExpires == /\ s.control /\ selection' = [s EXCEPT !.control = FALSE]
Revoke == /\ s.epoch = 0 /\ selection' = [s EXCEPT !.epoch = 1, !.control = FALSE]
Regrant == /\ s.epoch = 1 /\ selection' = [s EXCEPT !.epoch = 2, !.control = TRUE]
AbortSelection ==
    /\ s.action = "stop" /\ s.pending /\ s.outcome = "" /\ Live
    /\ s.stage = "commit" /\ s.window = 2
    /\ selection' = [s EXCEPT !.stage = "held", !.pending = FALSE, !.outcome = "aborted"]
UnknownSelection ==
    /\ s.action = "stop" /\ s.pending
    /\ s.stage \in {"commit", "dispose", "validate", "release", "returned"} /\ s.window = 2
    /\ selection' = [s EXCEPT !.stage = "held", !.response = NoPacket, !.outcome = "unknown"]
SelectionNext ==
    /\ (Choose("read", "B", 0) \/ Choose("read", "A", 0) \/ Choose("stop", "A", 1)
        \/ Enter \/ Layout \/ Lookup \/ Load \/ Effect \/ CommitSelection \/ DisposeSelection
        \/ ExpireSelection \/ ValidateSelection \/ Between \/ ReturnSelection \/ Disposition \/ Withhold \/ SelectionReopen
        \/ WorkExpires \/ ControlExpires \/ Revoke \/ Regrant \/ AbortSelection \/ UnknownSelection
        \/ UNCHANGED selection)
    /\ UNCHANGED <<disk,audit,env,wire>>
SelectionSafety ==
    /\ ~s.wrong
    /\ (s.late => s.stage \in {"validate", "refused", "held"})
    /\ s.version.B = 1 /\ s.steps.B = 0
    /\ s.version.A = 1 + s.steps.A /\ s.steps.A <= 1
    /\ (s.response # NoPacket => s.disposed /\ s.response = Packet("A", s.version.A))
    /\ (s.disposition => s.steps.A = 1 /\ ~s.pending)
    /\ (s.lost => s.disposition)
    /\ (s.outcome = "aborted" => ~s.pending /\ s.steps.A = 0)
    /\ (s.outcome = "unknown" => s.pending /\ s.response = NoPacket /\ ~s.disposition)
    /\ s.reads <= s.reopens
SelectionCurrent == ~s.stale
SelectionLateWitness ==
    ~(s.stage = "refused" /\ s.late /\ s.pending /\ s.steps.A = 1 /\ s.outcome = "unknown")
SelectionReadWitness ==
    ~(s.stage = "refused" /\ s.late /\ s.window = 2 /\ s.action = "read" /\ s.response = NoPacket)
SelectionWitness ==
    ~(s.refused /\ s.opened /\ s.lost /\ s.reads = 2 /\ s.work = s.bound.deadline)

\* Separate bounded inspection search. A grows one real opening and
\* one lead reservation. B is the other completed family at that cutoff.
BodyGuard == TRUE
ActionGuard == TRUE
ViewGuard == TRUE
AnswerGuard == TRUE
NoSummaryGuard == TRUE
DebtGuard == TRUE
OpeningA == [v |-> 1, phase |-> "opening", answers |-> <<>>, summary |-> <<>>,
             pending |-> 0, held |-> 0, veto |-> 0, debit |-> 0, nomination |-> ""]
FinishedB == [v |-> 5, phase |-> "finished", answers |-> << <<22,"keeper","beta">> >>,
              summary |-> <<"resolved","second",<<22>>,<<>>>>, pending |-> 0,
              held |-> 4, veto |-> 4, debit |-> 2, nomination |-> ""]
Questions == [A |-> "Which?", B |-> "Why?"]
Invitees == [A |-> <<"other">>, B |-> <<"keeper">>]
InspectionInit ==
    /\ KeyedInit
    /\ selection = [stage |-> "build", a |-> OpeningA, b |-> FinishedB,
                    target |-> "A", request |-> "", permit |-> "", operation |-> "",
                    indexed |-> 0, window |-> 1, first |-> 0, loaded |-> 0,
                    prior |-> <<>>, clock |-> "on", work |-> TRUE, invalid |-> FALSE,
                    exposed |-> FALSE, response |-> <<>>, route |-> <<>>, fresh |-> FALSE]

\* Only these owner transitions change a prefix. A veto survives Stop.
ReservePrefix ==
    /\ s.stage = "build" /\ s.a.v \in {1,3}
    /\ selection' = [s EXCEPT !.a.v = @ + 1, !.a.pending = s.a.v+1,
                       !.a.held = s.a.v+1, !.a.debit = @ + 1]
FinishSlot ==
    /\ s.stage = "build" /\ s.a.pending # 0
    /\ LET closing == s.a.pending = 4
       IN selection' = [s EXCEPT !.a.v = @ + 1, !.a.pending = 0, !.a.veto = s.a.held,
                !.a.phase = IF closing THEN "finished" ELSE "summary",
                !.a.answers = IF closing THEN @ ELSE Append(@, <<11,"other","alpha">>),
                !.a.summary = IF closing THEN <<"resolved","first",<<11>>,<<>>>> ELSE @]
FreezePrefix ==
    /\ s.stage = "build" /\ s.a.phase \in {"opening","summary"}
    /\ selection' = [s EXCEPT !.stage = "choose", !.a.v = @ + 1, !.a.phase = "stopped",
             !.a.pending = 0, !.a.nomination = "", !.a.veto = s.a.held,
             !.a.debit = IF ~DebtGuard /\ s.a.v = 4 THEN 1 ELSE @]

InspectionDisk == <<s.a,s.b,parent,original>>
InspectionLive == s.clock = "on"
BeginInspection ==
    /\ s.stage \in {"build","choose"}
    /\ \E args \in {<<"inspect","inspect",s.target>>, <<"read","inspect",s.target>>,
                     <<"inspect","read",s.target>>, <<"stop","inspect",s.target>>,
                     <<"inspect","stop",s.target>>, <<"inspect","inspect","B">>} :
        selection' = [s EXCEPT !.stage = "entry", !.prior = InspectionDisk,
                !.permit = args[1], !.operation = args[2], !.request = args[3]]
InspectEntry ==
    /\ s.stage = "entry" /\ InspectionLive
    /\ s.request = s.target /\ (ActionGuard => s.permit = s.operation)
    /\ selection' = [s EXCEPT !.stage = "wait"]
InspectLayout ==
    /\ s.stage = "wait" /\ InspectionLive
    /\ selection' = [s EXCEPT !.stage = "layout"]
InspectIndex ==
    /\ s.stage = "layout" /\ InspectionLive
    /\ Assignments[s.request].intent = Assignments[s.target].intent
    /\ selection' = [s EXCEPT !.stage = "load", !.indexed = Assignments[s.request].intent]
InspectLoad ==
    /\ s.stage = "load" /\ InspectionLive
    /\ LET id == CHOOSE k \in {"A","B"} : Assignments[k].intent = s.indexed
           family == IF id = "A" THEN s.a ELSE s.b
       IN \E right \in (IF s.window = 1 THEN {9} ELSE {9,10}) :
          LET view == [binding |-> Assignments[id], question |-> Questions[id],
                       lead |-> "worker", roles |-> Invitees[id], ledger |-> family,
                       anchors |-> <<7,8>>, edges |-> <<0,right>>]
          IN /\ view.binding = Assignments[s.target]
             /\ IF ViewGuard /\ s.window = 2 /\ view # s.first
                   THEN selection' = [s EXCEPT !.stage = "held", !.loaded = view]
                   ELSE selection' = [s EXCEPT !.stage = "commit", !.loaded = view]
InspectCommit ==
    /\ s.stage = "commit" /\ InspectionLive
    /\ selection' = [s EXCEPT !.stage = "dispose"]
InspectDispose ==
    /\ s.stage = "dispose" /\ InspectionLive
    /\ selection' = [s EXCEPT !.stage = "validate"]
InspectValidate ==
    /\ s.stage = "validate"
    /\ InspectionLive \/ (s.window = 1 /\ s.clock = "sql" /\ ~SelectionFirstGuard)
    /\ IF s.window = 1
          THEN selection' = [s EXCEPT !.stage = "replay", !.first = s.loaded,
                                       !.invalid = ~InspectionLive]
          ELSE selection' = [s EXCEPT !.stage = "copy"]
InspectReplay ==
    /\ s.stage = "replay" /\ InspectionLive
    /\ selection' = [s EXCEPT !.stage = "entry", !.window = 2, !.indexed = 0, !.loaded = 0]
InspectCopy ==
    /\ s.stage = "copy" /\ InspectionLive
    /\ LET confirmed == s.loaded
           replay == s.first.ledger
           stopped == replay.phase = "stopped"
           body == IF ~BodyGuard /\ replay.phase = "finished" /\ s.target = "A" THEN s.b ELSE replay
           rows == IF stopped /\ ~AnswerGuard THEN <<>> ELSE body.answers
           facts == IF stopped /\ ~NoSummaryGuard THEN s.b.summary ELSE body.summary
       IN selection' = [s EXCEPT !.stage = "release",
               !.response = <<confirmed.binding.child,replay.phase,replay.v,confirmed.question,
                              confirmed.lead,confirmed.roles,rows,Len(rows),facts>>]
InspectRelease ==
    /\ s.stage = "release"
    /\ InspectionLive \/ (~SelectionEndGuard /\ s.clock = "sql")
    /\ selection' = [s EXCEPT !.stage = "returned", !.exposed = TRUE, !.invalid = ~InspectionLive,
                              !.route = Append(@,s.response[1])]
InspectAgain ==
    /\ s.stage = "returned" /\ InspectionLive /\ s.a.phase = "finished" /\ Len(s.route) < 3
    /\ selection' = [s EXCEPT !.stage = "choose", !.exposed = FALSE, !.response = <<>>,
                !.target = IF Len(s.route) = 1 THEN "B" ELSE "A", !.fresh = Len(s.route) = 2,
                !.window = 1, !.first = 0, !.loaded = 0, !.indexed = 0]
InspectInterrupt ==
    \/ /\ s.stage \in {"wait","validate","copy","release","returned"} /\ InspectionLive
       /\ \E event \in (IF s.stage = "returned" THEN {"loss"}
                         ELSE IF s.window = 1 THEN {"loss","control","sql"}
                         ELSE {"loss","control","content","sql","unknown"}) :
             selection' = [s EXCEPT !.clock = event]
    \/ /\ s.clock = "loss" /\ selection' = [s EXCEPT !.clock = "regrant"]
    \/ /\ s.stage = "entry" /\ s.work /\ selection' = [s EXCEPT !.work = FALSE]
InspectRefuse ==
    /\ s.stage \notin {"returned","held"}
    /\ ~InspectionLive \/ (s.stage = "entry" /\ (s.permit # s.operation \/ s.request # s.target))
    /\ selection' = [s EXCEPT !.stage = "held", !.response = <<>>]
InspectionNext ==
    /\ (ReservePrefix \/ FinishSlot \/ FreezePrefix \/ BeginInspection \/ InspectEntry
        \/ InspectLayout \/ InspectIndex \/ InspectLoad \/ InspectCommit \/ InspectDispose
        \/ InspectValidate \/ InspectReplay \/ InspectCopy \/ InspectRelease \/ InspectAgain
        \/ InspectInterrupt \/ InspectRefuse \/ UNCHANGED selection)
    /\ UNCHANGED <<disk,audit,env,wire>>

\* Oracle uses the cut and independent expected tuples, not the projected view.
FrozenA == s.a.phase = "stopped"
CutA == IF FrozenA THEN s.a.v - 1 ELSE s.a.v
ExpectedA ==
    LET present == CutA >= 3
        phase == IF FrozenA THEN "stopped" ELSE IF CutA < 3 THEN "opening"
                 ELSE IF CutA < 5 THEN "summary" ELSE "finished"
    IN <<"A",phase,s.a.v,"Which?","worker",<<"other">>,
         IF present THEN << <<11,"other","alpha">> >> ELSE <<>>, IF present THEN 1 ELSE 0,
         IF CutA = 5 THEN <<"resolved","first",<<11>>,<<>>>> ELSE <<>>>>
ExpectedB == <<"B","finished",5,"Why?","worker",<<"keeper">>,<< <<22,"keeper","beta">> >>,
               1,<<"resolved","second",<<22>>,<<>>>>>>
InspectionSafety ==
    /\ ~s.invalid /\ s.b = FinishedB /\ parent = 0
    /\ (s.stage \notin {"build","choose"} => s.prior = InspectionDisk)
    /\ (s.stage \notin {"build","choose","entry","held"} =>
            s.operation = "inspect" /\ s.permit = "inspect" /\ s.request = s.target)
    /\ (s.window = 2 /\ s.stage \in {"commit","dispose","validate","copy","release","returned"} =>
            s.first = s.loaded)
    /\ (s.exposed => s.stage = "returned" /\ s.response = (IF s.target = "A" THEN ExpectedA ELSE ExpectedB))
    /\ (s.stage = "held" => ~s.exposed /\ s.response = <<>>)
    /\ (FrozenA => s.a.pending = 0 /\ s.a.nomination = "" /\ s.a.summary = <<>>
           /\ s.a.debit = (IF CutA = 4 THEN 2 ELSE IF CutA > 1 THEN 1 ELSE 0)
           /\ s.a.held = (IF CutA = 4 THEN 4 ELSE IF CutA > 1 THEN 2 ELSE 0)
           /\ s.a.veto = s.a.held)
PairWitness == ~(s.exposed /\ s.fresh /\ s.route = <<"A","B","A">> /\ s.a.phase = "finished")
FrozenWitness(v) == ~(s.exposed /\ FrozenA /\ s.a.v = v)
EmptyWitness == FrozenWitness(2)
ReservedWitness == FrozenWitness(3)
AnsweredWitness == FrozenWitness(4)
SummaryDebtWitness == FrozenWitness(5)
WithheldWitness == ~(s.stage = "held" /\ s.window = 2 /\ s.clock = "regrant" /\ ~s.work)

\* One possible A opening and summary, with an independently live B opening.
\* Each packet is identified by its own assignment and reservation version.
Origins == {"A", "B"}
NoReceipt == << "", 0 >>
OriginGuard == TRUE
WorkGuard == TRUE
SecondWindowGuard == TRUE
StopReleaseGuard == TRUE
FirstDisposalGuard == TRUE
SecondDisposalGuard == TRUE
RetentionGuard == TRUE
PublishGuard == TRUE
CellGuard == TRUE
ConsumeGuard == TRUE
WriterGuard == TRUE
ValidationGuard == TRUE
FirstValidationGuard == TRUE
DecisionReleaseGuard == TRUE
DisposalGuard == TRUE
CleanCloseGuard == TRUE
ReadGenerationGuard == TRUE
IdleGuard == TRUE
IdleSuffixGuard == TRUE
InputGuard == TRUE
WorkPageGuard == TRUE
WorkSuffixGuard == TRUE
GrantPageGuard == TRUE
GrantSuffixGuard == TRUE
RenewPageGuard == TRUE
RenewSuffixGuard == TRUE
HandoffInit ==
    /\ KeyedInit
    /\ selection =
        [versions |-> [a \in Origins |-> 1], custody |-> [a \in Origins |-> 0],
         evidence |-> [a \in Origins |-> NoReceipt], armed |-> [a \in Origins |-> 0],
         cut |-> [a \in Origins |-> 0], reserving |-> "", dormant |-> FALSE,
         matched |-> FALSE, expiredStop |-> FALSE, siblingPending |-> FALSE, competing |-> FALSE, gapRefused |-> FALSE, vetoed |-> FALSE,
         lateCheck |-> FALSE, badOwner |-> FALSE, rolledDecision |-> "",
         held |-> [a \in Origins |-> NoReceipt], sent |-> [a \in Origins |-> 0],
         transferred |-> [a \in Origins |-> 0], complete |-> [a \in Origins |-> 0],
         retired |-> [a \in Origins |-> 0], finals |-> [a \in Origins |-> <<>>],
         status |-> [a \in Origins |-> "open"], prefix |-> <<>>, support |-> <<>>,
         stage |-> "idle", recipient |-> "", receipt |-> NoReceipt, anchor |-> 0,
         crossed |-> FALSE, denied |-> FALSE, foreignDisposed |-> FALSE, returned |-> FALSE,
         staleWork |-> FALSE, work |-> TRUE, control |-> TRUE, generation |-> 0,
         uncertainty |-> FALSE, rollback |-> FALSE, lost |-> FALSE, reads |-> 0,
         stoppedBy |-> "", lateStopped |-> FALSE, releaseAfterStop |-> FALSE,
         firstLate |-> FALSE, secondLate |-> FALSE, lateAcceptance |-> FALSE,
         wirePhase |-> "free", wireCheck |-> <<"ready", FALSE>>, admission |-> "unused", stopAt |-> "unused"]

h == selection
HandoffLive == h.work /\ h.control /\ h.generation = 0
HandoffPending(a) ==
    /\ h.versions[a] = h.custody[a]
    /\ h.versions[a] \in {2, 4}
    /\ h.status[a] = "open"

\* The evidence tuple identifies the original opaque owner and the slot.
\* Neither it nor control can produce a sender.
Bound(a) == h.evidence[a] = <<a, h.custody[a]>>
Sender(a) == HandoffPending(a) /\ Bound(a) /\ h.armed[a] = h.custody[a] /\ h.cut[a] # h.custody[a]
Attach(a) ==
    /\ HandoffLive /\ h.stage = "idle" /\ h.status[a] = "open"
    /\ (h.versions[a] = 1 \/ (a = "A" /\ h.versions[a] = 3 /\ h.retired[a] = 2))
    /\ selection' = [h EXCEPT !.stage = "reserve", !.reserving = a,
         !.evidence[a] = IF RetentionGuard THEN <<a, h.versions[a]+1>> ELSE @]
HandoffReserve ==
    LET a == h.reserving IN
    /\ h.stage = "reserve" /\ HandoffLive
    /\ \/ selection' = [h EXCEPT !.stage = "no-effect"]
       \/ selection' = [h EXCEPT !.stage = "publication", !.versions[a] = @ + 1,
              !.custody[a] = h.versions[a] + 1,
              !.armed[a] = IF PublishGuard THEN @ ELSE h.versions[a]+1]
PublishReservation ==
    /\ h.stage = "publication" /\ HandoffLive /\ Bound(h.reserving)
    /\ selection' = [h EXCEPT !.stage = "idle", !.armed[h.reserving] = h.custody[h.reserving],
                              !.reserving = ""]
LostReservation ==
    /\ h.stage = "publication" /\ h.reserving = "A" /\ h.versions.A = 2
    /\ selection' = [h EXCEPT !.stage = "lost-reserve", !.dormant = TRUE]
MatchReservation ==
    /\ h.stage = "lost-reserve" /\ h.control /\ h.generation = 0
    /\ HandoffPending("A") /\ Bound("A")
    /\ selection' = [h EXCEPT !.stage = "idle", !.reserving = "", !.matched = TRUE]
Transfer(a) ==
    /\ Sender(a) /\ h.transferred[a] # h.custody[a]
    /\ (a # "A" \/ h.admission # "retired")
    /\ selection' = [h EXCEPT !.transferred[a] = h.custody[a],
                                  !.admission = IF a = "A" THEN "captured" ELSE @]
FirstAdmissionRefusal ==
    /\ h.admission = "captured" /\ h.sent.A = 0
    /\ selection' = [h EXCEPT !.admission = "retired"]
DuplicateRefusal ==
    /\ h.admission = "captured" /\ h.sent.A = h.custody.A /\ HandoffPending("A")
    /\ selection' = [h EXCEPT !.admission = "duplicate-refused"]
\* Explore A's opening under one gate. After live validation, a buffered
\* notification may need renewal before the final input and clock sample.
WireEligible(a) ==
    /\ HandoffLive /\ h.transferred[a] = h.custody[a] /\ h.custody[a] # 0
    /\ (a # "A" \/ (h.admission # "retired" /\ h.wireCheck[1] = "ready"))
    /\ (Sender(a) \/ (a = "A" /\ h.stoppedBy # "" /\ ~StopReleaseGuard))
    /\ h.complete[a] # h.custody[a]
WireOpening(a) ==
    a = "A" /\ h.stage = "idle" /\ h.admission = "captured" /\ h.custody.A = 2
WireValidate ==
    /\ WireOpening("A") /\ WireEligible("A")
    /\ \E phase \in {"checked", "buffered"} : selection' = [h EXCEPT !.wirePhase = phase]
WireRenew ==
    LET partial == h.sent.A = 2
        guard == IF partial THEN RenewSuffixGuard ELSE RenewPageGuard
    IN \E oldIdleLive \in BOOLEAN :
        selection' = [h EXCEPT
            !.wirePhase = IF oldIdleLive \/ ~guard THEN "renewed" ELSE "free",
            !.wireCheck = IF oldIdleLive THEN @ ELSE <<"buffer-expired", partial>>]
WireCheck(a) ==
    IF WireOpening(a) THEN {"ready", "idle-expired", "queued", "work-expired", "grant-expired"}
    ELSE {"ready"}
WireRelease(a) ==
    /\ WireEligible(a)
    /\ (WireOpening(a) => h.wirePhase \in {"checked", "renewed"})
    /\ \E last \in WireCheck(a) :
        LET partial == h.sent[a] = h.custody[a]
            checkIdle == IF partial THEN IdleSuffixGuard ELSE IdleGuard
            checkWork == IF partial THEN WorkSuffixGuard ELSE WorkPageGuard
            checkGrant == IF partial THEN GrantSuffixGuard ELSE GrantPageGuard
            refuse == (checkIdle /\ last = "idle-expired") \/ (InputGuard /\ last = "queued")
                      \/ (checkWork /\ last = "work-expired") \/ (checkGrant /\ last = "grant-expired")
        IN selection' = [h EXCEPT
            !.wirePhase = IF a # "A" THEN @ ELSE IF partial /\ ~refuse /\ @ = "renewed"
                          THEN "sent" ELSE "free",
            !.work = @ /\ last # "work-expired",
            !.wireCheck = IF last = "ready" THEN @ ELSE <<last, partial>>,
            !.complete[a] = IF partial /\ ~refuse THEN h.custody[a] ELSE @,
            !.sent[a] = IF refuse THEN @ ELSE h.custody[a],
            !.releaseAfterStop = @ \/ (~refuse /\ a = "A" /\ h.stoppedBy # "")]
ReceiveReceipt(a) ==
    /\ HandoffLive /\ Sender(a) /\ h.complete[a] = h.custody[a]
    /\ h.held[a] = NoReceipt /\ h.receipt # <<a, h.custody[a]>>
    /\ (~h.denied \/ a = "A")
    /\ selection' = [h EXCEPT !.held[a] = <<a, h.custody[a]>>]
ConsumeReceipt(a, origin) ==
    /\ HandoffLive /\ h.stage = "idle"
    /\ (Sender(a) \/ (~ConsumeGuard /\ a = "A" /\ h.stoppedBy # ""))
    /\ h.held[origin] # NoReceipt /\ (origin = a \/ a = "A")
    /\ IF OriginGuard /\ h.held[origin] # <<a, h.custody[a]>>
          THEN /\ ~h.denied
               /\ selection' = [h EXCEPT !.denied = TRUE]
          ELSE selection' = [h EXCEPT !.stage = "gap", !.receipt = h.held[origin], !.staleWork = ~Sender(a),
                             !.recipient = a, !.held[origin] = NoReceipt, !.returned = FALSE,
                             !.wirePhase = IF origin = "A" THEN "free" ELSE @]
OutsideForeignDisposal ==
    /\ h.denied /\ h.held.B # NoReceipt
    /\ selection' = [h EXCEPT !.held.B = NoReceipt, !.foreignDisposed = TRUE]

EnterWriter ==
    /\ h.stage = "gap" /\ HandoffLive
    /\ IF WriterGuard /\ ~Sender(h.recipient)
          THEN selection' = [h EXCEPT !.stage = "held", !.gapRefused = TRUE]
          ELSE selection' = [h EXCEPT !.stage = "first_wait", !.staleWork = @ \/ ~Sender(h.recipient)]
HandoffLayout ==
    /\ h.stage \in {"first_wait", "second_wait"}
    /\ HandoffLive \/ IF h.stage = "first_wait" THEN ~WorkGuard ELSE ~SecondWindowGuard
    /\ selection' = [h EXCEPT !.stage = IF h.stage = "first_wait" THEN "load" ELSE "compare",
                             !.staleWork = @ \/ ~HandoffLive]
HandoffLoad ==
    /\ h.stage = "load" /\ HandoffLive /\ HandoffPending(h.recipient)
    /\ selection' = [h EXCEPT !.stage = "first_dispose", !.anchor = h.versions[h.recipient]]
FirstDisposal ==
    /\ h.stage = "first_dispose" /\ HandoffLive
    /\ \/ selection' = [h EXCEPT !.stage = "validate-first"]
       \/ selection' = [h EXCEPT !.firstLate = TRUE,
                         !.stage = IF FirstDisposalGuard THEN "read-refused" ELSE "second_wait"]
ExpireValidation ==
    /\ h.stage \in {"validate-first","validate-return"} /\ ~h.lateCheck
    /\ selection' = [h EXCEPT !.lateCheck = TRUE]
ValidateFirst ==
    /\ h.stage = "validate-first" /\ HandoffLive
    /\ selection' = [h EXCEPT !.stage = IF h.lateCheck /\ FirstValidationGuard
                                         THEN "read-refused" ELSE "second_wait"]
HandoffCompare ==
    /\ h.stage = "compare" /\ HandoffLive /\ Sender(h.recipient)
    /\ h.anchor = h.versions[h.recipient]
    /\ selection' = [h EXCEPT !.stage = "tentative", !.cut[h.recipient] = h.custody[h.recipient]]
HandoffCommit ==
    LET a == h.recipient IN
        /\ h.stage = "tentative" /\ HandoffLive
        /\ selection' = [h EXCEPT !.stage = "dispose", !.versions[a] = @ + 1,
            !.finals[a] = Append(@, h.receipt), !.crossed = @ \/ h.receipt # <<a, h.custody[a]>>,
            !.prefix = IF a = "A" /\ h.custody[a] = 2 THEN <<3>> ELSE @,
            !.support = IF a = "A" /\ h.custody[a] = 4 THEN h.prefix ELSE @,
            !.status[a] = IF h.custody[a] = 4 THEN "finished" ELSE @]
HandoffDispose ==
    /\ h.stage = "dispose" /\ HandoffLive
    /\ \/ selection' = [h EXCEPT !.stage = "validate-return"]
       \/ selection' = [h EXCEPT !.secondLate = TRUE,
                         !.stage = IF SecondDisposalGuard THEN "held" ELSE "return",
                         !.uncertainty = SecondDisposalGuard]
ValidateReturn ==
    /\ h.stage = "validate-return" /\ HandoffLive
    /\ IF h.lateCheck /\ ValidationGuard
          THEN selection' = [h EXCEPT !.stage = "held", !.uncertainty = TRUE]
          ELSE selection' = [h EXCEPT !.stage = "return"]
HandoffReturn ==
    /\ h.stage = "return" /\ HandoffLive
    /\ selection' = [h EXCEPT !.stage = "idle", !.returned = TRUE, !.lateAcceptance = h.secondLate \/ h.lateCheck]
OutsideRetirement(a) ==
    /\ HandoffLive /\ h.stage = "idle" /\ h.recipient = a /\ h.returned
    /\ h.versions[a] = h.custody[a] + 1 /\ h.retired[a] # h.custody[a]
    /\ selection' = [h EXCEPT !.retired[a] = h.custody[a]]
LossOfReturn ==
    /\ HandoffLive /\ h.stage = "idle" /\ h.status.A = "finished" /\ h.returned /\ h.retired.A = 4
    /\ selection' = [h EXCEPT !.returned = FALSE, !.lost = TRUE]
UsefulRead ==
    /\ h.lost /\ h.control /\ h.reads < 2 /\ h.versions.A = 5
    /\ (ReadGenerationGuard => h.generation = 0)
    /\ selection' = [h EXCEPT !.reads = @ + 1, !.staleWork = @ \/ h.generation # 0]

Writers == {"selected","keyed","invalid","supplied"}
Logical(w) == w \in {"invalid","supplied"}
BeginHandoffStop(writer, owner) ==
    /\ h.control /\ h.generation = 0 /\ h.stage \in {"idle","gap"}
    /\ HandoffPending("A") /\ h.versions.A = 2 /\ h.stoppedBy = ""
    /\ (h.stage = "gap" => h.recipient = "A")
    /\ Bound("A") /\ (~h.dormant \/ h.matched)
    /\ (Logical(writer) => h.work)
    /\ (writer # "selected" => owner = "original")
    /\ (CellGuard => owner = "original")
    /\ selection' = [h EXCEPT !.stage = "stopping", !.stoppedBy = writer,
                !.cut.A = IF owner = "original" THEN 2 ELSE @, !.badOwner = (owner # "original"),
                !.competing = (h.stage = "gap"), !.returned = FALSE,
                !.expiredStop = ~h.work, !.siblingPending = HandoffPending("B"),
                !.stopAt = IF h.sent.A = 2 /\ h.complete.A # 2 THEN "partial" ELSE h.admission]
EndHandoffStop ==
    /\ h.stage = "stopping" /\ h.control /\ h.generation = 0
    /\ \/ /\ (~Logical(h.stoppedBy) \/ h.work)
          /\ selection' = [h EXCEPT !.stage = IF h.competing THEN "gap" ELSE "idle",
               !.status.A = IF Logical(h.stoppedBy) THEN "summary" ELSE "stopped", !.versions.A = 3,
               !.finals.A = IF h.stoppedBy = "supplied" THEN << <<"supplied",2>> >> ELSE @]
       \/ selection' = [h EXCEPT !.stage = "stop-unknown", !.returned = FALSE]
       \/ /\ h.dormant /\ h.rolledDecision = "" /\ (~Logical(h.stoppedBy) \/ h.work)
          /\ selection' = [h EXCEPT !.stage = "reversed-decision"]

\* The first view has no decision callback. A reversal succeeds while
\* the original authority is live. Disposal is still outstanding.
ReverseFirst ==
    /\ h.stage = "first_dispose" /\ HandoffLive /\ h.recipient = "A" /\ h.anchor = 2
    /\ selection' = [h EXCEPT !.stage = "reversed-view"]
DisposeReversal ==
    /\ h.stage \in {"reversed-decision", "reversed-view"}
    /\ \E clean \in BOOLEAN :
        LET callback == h.stage = "reversed-decision"
            valid == h.control /\ h.generation = 0 /\ (~Logical(h.stoppedBy) \/ h.work)
            release == callback /\ valid /\ (clean \/ ~CleanCloseGuard)
        IN selection' = [h EXCEPT
             !.uncertainty = ~clean /\ (DisposalGuard \/ callback),
             !.stage = IF ~clean THEN "close-failed" ELSE IF release THEN "lost-reserve" ELSE "refused",
             !.matched = IF release THEN FALSE ELSE @,
             !.rolledDecision = IF release THEN h.stoppedBy ELSE @,
             !.stoppedBy = IF release /\ (DecisionReleaseGuard \/ @ # "selected") THEN "" ELSE @]
StoppedDelivery ==
    /\ h.stage = "idle" /\ h.stoppedBy # "" /\ h.held.A # NoReceipt /\ ~h.lateStopped
    /\ selection' = [h EXCEPT !.lateStopped = TRUE, !.vetoed = ~Sender("A")]
HandoffRollback ==
    /\ HandoffLive /\ h.stage = "tentative" /\ ~h.rollback
    /\ selection' = [h EXCEPT !.stage = "held", !.rollback = TRUE]
HandoffUnknown ==
    /\ h.stage \in {"tentative", "dispose", "validate-return", "return"} /\ ~HandoffLive
    /\ selection' = [h EXCEPT !.stage = "held", !.uncertainty = TRUE, !.returned = FALSE]
WorkExpiry ==
    /\ h.work /\ selection' = [h EXCEPT !.work = FALSE]
ControlExpiry ==
    /\ h.control /\ selection' = [h EXCEPT !.control = FALSE]
HandoffRevoke ==
    /\ h.generation = 0 /\ selection' = [h EXCEPT !.generation = 1, !.control = FALSE]
HandoffRegrant ==
    /\ h.generation = 1 /\ selection' = [h EXCEPT !.generation = 2, !.control = TRUE]

HandoffOutside ==
    ((\E a \in Origins : Attach(a) \/ Transfer(a) \/ WireRelease(a) \/ ReceiveReceipt(a)
                         \/ OutsideRetirement(a) \/ (\E o \in Origins : ConsumeReceipt(a,o)))
        \/ WireValidate \/ HandoffReserve \/ PublishReservation \/ LostReservation \/ MatchReservation
        \/ EnterWriter \/ ExpireValidation \/ ValidateFirst \/ ValidateReturn
        \/ FirstAdmissionRefusal \/ DuplicateRefusal \/ OutsideForeignDisposal
        \/ HandoffLayout \/ HandoffLoad \/ FirstDisposal \/ HandoffCompare \/ HandoffCommit
        \/ HandoffDispose \/ HandoffReturn \/ LossOfReturn \/ UsefulRead
        \/ (\E writer \in Writers, owner \in {"original","copy"} : BeginHandoffStop(writer,owner))
        \/ EndHandoffStop \/ ReverseFirst \/ DisposeReversal \/ StoppedDelivery \/ HandoffRollback \/ HandoffUnknown
        \/ WorkExpiry \/ ControlExpiry \/ HandoffRevoke \/ HandoffRegrant
        \/ UNCHANGED selection)

HandoffNext ==
    /\ CASE h.wirePhase = "buffered" -> WireRenew
         [] h.wirePhase \in {"checked","renewed"} -> WireRelease("A")
         [] OTHER -> HandoffOutside
    /\ UNCHANGED <<disk,audit,env,wire>>

HandoffSafety ==
    /\ ~h.crossed /\ ~h.staleWork /\ parent = 0 /\ budget = 2
    /\ ~h.releaseAfterStop /\ ~h.lateAcceptance /\ ~h.badOwner
    /\ (\A a \in Origins : HandoffPending(a) => Bound(a))
    /\ (h.stage = "publication" => h.armed[h.reserving] # h.custody[h.reserving])
    /\ (h.dormant => h.armed.A = 0 /\ h.sent.A = 0 /\ h.held.A = NoReceipt /\ h.custody.A = 2)
    /\ (h.lateStopped => h.vetoed /\ h.held.A = <<"A",2>>)
    /\ (h.gapRefused => h.held[h.recipient] = NoReceipt /\ h.versions.A = 3)
    /\ (h.lateCheck => h.stage \in {"validate-first","validate-return","read-refused","held","return"})
    /\ (h.stoppedBy # "" => h.cut.A = 2 /\ h.custody.A = 2)
    /\ (h.status.A = "summary" => h.versions.A = 3 /\ Logical(h.stoppedBy)
         /\ h.finals.A = IF h.stoppedBy = "supplied" THEN << <<"supplied",2>> >> ELSE <<>>)
    /\ (h.stage \in {"tentative","dispose","validate-return","return"} =>
            h.cut[h.recipient] = h.custody[h.recipient])
    /\ (h.firstLate => h.stage = "read-refused")
    /\ (h.admission = "retired" => h.sent.A = 0 /\ h.held.A = NoReceipt)
    /\ (h.stage = "stop-unknown" => h.custody.A = 2 /\ ~h.returned)
    /\ h.finals.A \in {<<>>, << <<"supplied",2>> >>, << <<"A",2>> >>, << <<"A",2>>, <<"A",4>> >>}
    /\ h.finals.B \in {<<>>, << <<"B",2>> >>}
    /\ (h.status.A = "stopped" => h.custody.A = 2 /\ h.versions.A = 3 /\ h.finals.A = <<>>)
    /\ (h.status.A = "finished" => h.versions.A = 5 /\ h.retired.A >= 2 /\ h.support = <<3>>)
    /\ (h.wireCheck[1] # "ready" => h.wirePhase = "free" /\ h.complete.A = 0 /\ h.held.A = NoReceipt
         /\ h.sent.A = IF h.wireCheck[2] THEN 2 ELSE 0)
    /\ (h.rolledDecision # "" => h.dormant /\ h.cut.A = 2)
    /\ (h.stage = "lost-reserve" => h.stoppedBy = "")
    /\ (h.stage = "close-failed" => h.uncertainty /\ ~h.returned /\ HandoffPending("A")
         /\ h.custody.A = 2 /\ (h.dormant => h.stoppedBy # "" /\ h.cut.A = 2))
    /\ (h.uncertainty /\ h.stage # "close-failed" => h.stage = "held" /\ ~h.returned /\ h.custody[h.recipient] # 0)
    /\ (h.lost => h.retired.A = 4)
DormantWitness ==
    ~(h.dormant /\ h.matched /\ h.stoppedBy = "keyed" /\ h.status.A = "stopped")
DecisionWitness ==
    ~(Logical(h.rolledDecision) /\ h.matched /\ h.stoppedBy = "supplied" /\ h.status.A = "summary")
SelectedRollbackWitness ==
    ~(h.rolledDecision = "selected" /\ h.matched /\ h.stoppedBy = "keyed" /\ h.status.A = "stopped"
      /\ h.versions.A = 3 /\ h.custody.A = 2 /\ h.cut.A = 2 /\ h.armed.A = 0 /\ HandoffLive)
ViewCloseWitness ==
    ~(h.stage = "close-failed" /\ h.uncertainty /\ h.stoppedBy = "" /\ h.anchor = 2 /\ HandoffLive)
DecisionCloseWitness ==
    ~(h.stage = "close-failed" /\ h.uncertainty /\ h.stoppedBy = "selected" /\ h.dormant /\ HandoffLive)
WorkPageWitness == ~(h.wireCheck = <<"work-expired", FALSE>> /\ ~h.work /\ h.control)
WorkSuffixWitness == ~(h.wireCheck = <<"work-expired", TRUE>> /\ ~h.work /\ h.control)
GrantPageWitness == ~(h.wireCheck = <<"grant-expired", FALSE>> /\ HandoffLive)
GrantSuffixWitness == ~(h.wireCheck = <<"grant-expired", TRUE>> /\ HandoffLive)
RenewPageWitness == ~(h.wireCheck = <<"buffer-expired", FALSE>> /\ HandoffLive)
RenewSuffixWitness == ~(h.wireCheck = <<"buffer-expired", TRUE>> /\ HandoffLive)
RenewReceiptWitness == ~(h.wirePhase = "sent" /\ HandoffLive /\ h.held.A = <<"A",2>>)
IdlePageWitness == ~(h.wireCheck = <<"idle-expired", FALSE>> /\ HandoffLive)
IdleSuffixWitness == ~(h.wireCheck = <<"idle-expired", TRUE>> /\ HandoffLive)
QueuedWitness == ~(h.wireCheck = <<"queued", TRUE>> /\ HandoffLive)
InvalidWitness ==
    ~(h.stoppedBy = "invalid" /\ h.lateStopped /\ h.vetoed /\ h.status.A = "summary")
SuppliedWitness ==
    ~(h.stoppedBy = "supplied" /\ h.stopAt = "partial" /\ h.status.A = "summary" /\ h.siblingPending /\ h.versions.B = 3)
GapWitness ==
    ~(h.competing /\ h.stoppedBy = "supplied" /\ h.gapRefused /\ h.receipt = <<"A",2>>)
ExpiredControlWitness ==
    ~(h.expiredStop /\ h.stoppedBy = "selected" /\ h.status.A = "stopped" /\ h.control /\ h.generation = 0)
LateValidationWitness ==
    ~(h.lateCheck /\ h.uncertainty /\ h.versions.A = 3 /\ ~h.returned)
HandoffWitness ==
    ~(h.denied /\ h.foreignDisposed /\ h.status.A = "finished" /\ h.lost /\ h.reads = 2)
StopReceiptWitness ==
    ~(h.stoppedBy = "selected" /\ h.lateStopped /\ h.status.A = "stopped" /\ HandoffPending("B"))
PartialStopWitness(writer) ==
    ~(h.stoppedBy = writer /\ h.stopAt = "partial" /\ h.status.A = "stopped" /\ h.siblingPending /\ h.versions.B = 3)
SelectedPartialWitness == PartialStopWitness("selected")
KeyedPartialWitness == PartialStopWitness("keyed")
SavedReadingWitness ==
    ~(h.stoppedBy = "selected" /\ h.stopAt = "unused" /\ h.status.A = "stopped" /\ h.transferred.A = 0)
AdmissionWitness == ~(h.admission = "retired" /\ h.transferred.A = 2 /\ h.sent.A = 0)
DuplicateWitness == ~(h.admission = "duplicate-refused" /\ h.versions.A = 3 /\ h.returned)
StopUnknownWitness == ~(h.stage = "stop-unknown" /\ h.stopAt = "partial" /\ h.custody.A = 2)
FirstDisposalWitness == ~(h.firstLate /\ h.stage = "read-refused" /\ HandoffPending(h.recipient))
SecondDisposalWitness == ~(h.secondLate /\ h.uncertainty /\ h.custody[h.recipient] # 0)
RollbackReceiptWitness ==
    ~(h.rollback /\ h.recipient = "A" /\ h.versions.A = 2 /\ h.finals.A = <<>> /\ h.custody.A = 2)
UncertainReceiptWitness ==
    ~(h.uncertainty /\ h.recipient = "A" /\ h.versions.A = 3 /\ h.finals.A = << <<"A",2>> >>
      /\ h.custody.A = 2 /\ ~h.returned)
RegrantReceiptWitness ==
    ~(h.generation = 2 /\ h.stage = "first_wait" /\ h.receipt = <<"A",2>> /\ ~h.staleWork)
=============================================================================
