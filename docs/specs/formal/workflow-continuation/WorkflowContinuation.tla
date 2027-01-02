------------------------ MODULE WorkflowContinuation ------------------------
EXTENDS Naturals, FiniteSets, Sequences, TLC
CONSTANTS Runs, Capacity, OwnRead, Reserve, SummedReservation, ReturnCompletesSource
VARIABLE handoff
VARIABLES phase, batch, results, receipts, released, closed, recovered,
          carrierDone, inbox, consumed, allowed, ordinary, sourceDone, genuineDone
vars == <<phase, batch, results, receipts, released, closed, recovered,
          carrierDone, inbox, consumed, allowed, ordinary, sourceDone, genuineDone>>
Symmetry == Permutations(Runs)
Active == {r \in Runs : phase[r] \notin {"absent", "finished"}}
(* D33 cap removal: prospective members each have their own finite ledger.
   SummedReservation is the attributable old-cap counterexample, never safe mode. *)
AdmissionFits(S) == IF SummedReservation
                   THEN OwnRead + Cardinality(Active \cup S) * Reserve <= Capacity
                   ELSE \A r \in S : OwnRead + Reserve <= Capacity
Members(b) == {r \in Runs : batch[r] = b}
Init == /\ phase = [r \in Runs |-> "absent"]
        /\ batch = [r \in Runs |-> 0]
        /\ results = {} /\ receipts = {} /\ released = {} /\ closed = {}
        /\ recovered = {} /\ carrierDone = {} /\ inbox = {} /\ consumed = {}
        /\ allowed = TRUE /\ ordinary = 2 /\ sourceDone = FALSE /\ genuineDone = FALSE
Admit(S,b) == /\ ~sourceDone /\ allowed /\ b \in (1..2) \ results
              /\ S \subseteq {r \in Runs : phase[r] = "absent"}
              /\ Cardinality(S) \in 1..8 /\ AdmissionFits(S)
              /\ phase' = [r \in Runs |-> IF r \in S THEN "queued" ELSE phase[r]]
              /\ batch' = [r \in Runs |-> IF r \in S THEN b ELSE batch[r]]
              /\ results' = results \cup {b} /\ receipts' = receipts \cup {b}
              /\ UNCHANGED <<released,closed,recovered,carrierDone,inbox,consumed,
                              allowed,ordinary,sourceDone,genuineDone>>
Settle(b) == /\ b \in results \ released /\ released' = released \cup {b}
             /\ UNCHANGED <<phase,batch,results,receipts,closed,recovered,carrierDone,
                             inbox,consumed,allowed,ordinary,sourceDone,genuineDone>>
Launch(r) == /\ phase[r] = "queued" /\ batch[r] \in released
             /\ phase' = [phase EXCEPT ![r] = "running"]
             /\ UNCHANGED <<batch,results,receipts,released,closed,recovered,carrierDone,
                             inbox,consumed,allowed,ordinary,sourceDone,genuineDone>>
Close(r) == /\ phase[r] \in {"running","cancelling"} /\ r \notin closed
            /\ closed' = closed \cup {r}
            /\ UNCHANGED <<phase,batch,results,receipts,released,recovered,carrierDone,
                            inbox,consumed,allowed,ordinary,sourceDone,genuineDone>>
Hold(r) == /\ phase[r] = "running" /\ r \in closed
           /\ phase' = [phase EXCEPT ![r] = "held"] /\ inbox' = inbox \cup {r}
           /\ UNCHANGED <<batch,results,receipts,released,closed,recovered,carrierDone,
                           consumed,allowed,ordinary,sourceDone,genuineDone>>
Recover(r) == /\ phase[r] = "held" /\ r \in closed /\ r \notin recovered
              /\ phase' = [phase EXCEPT ![r] = "queued"]
              /\ recovered' = recovered \cup {r} /\ closed' = closed \ {r}
              /\ UNCHANGED <<batch,results,receipts,released,carrierDone,inbox,consumed,
                              allowed,ordinary,sourceDone,genuineDone>>
Cancel(r) == /\ phase[r] \in {"queued","held","running"}
             /\ LET immediate == phase[r] \in {"queued","held"} IN
                /\ phase' = [phase EXCEPT ![r] = IF immediate THEN "finished" ELSE "cancelling"]
                /\ carrierDone' = IF immediate THEN carrierDone \cup {r} ELSE carrierDone
                /\ inbox' = IF immediate THEN inbox \cup {r} ELSE inbox
             /\ UNCHANGED <<batch,results,receipts,released,closed,recovered,consumed,
                             allowed,ordinary,sourceDone,genuineDone>>
Return(r) == /\ phase[r] \in {"running","cancelling"} /\ r \in closed
             /\ phase' = [phase EXCEPT ![r] = "finished"]
             /\ carrierDone' = carrierDone \cup {r} /\ inbox' = inbox \cup {r}
             /\ sourceDone' = IF ReturnCompletesSource THEN TRUE ELSE sourceDone
             /\ UNCHANGED <<batch,results,receipts,released,closed,recovered,consumed,
                             allowed,ordinary,genuineDone>>
Drain == /\ ~sourceDone
         /\ \E selected \in SUBSET (inbox \ consumed) :
               /\ selected # {}
               /\ consumed' = consumed \cup selected
         /\ UNCHANGED <<phase,batch,results,receipts,released,closed,recovered,carrierDone,
                         inbox,allowed,ordinary,sourceDone,genuineDone>>
\* Each ordinary writer discharges the current obligation. OrdinaryReturn
\* models loss, rediscovery, stale deliveries and atomic admission.
OrdinaryDone == /\ ordinary > 0 /\ ordinary' = ordinary - 1
                /\ UNCHANGED <<phase,batch,results,receipts,released,closed,recovered,carrierDone,
                                inbox,consumed,allowed,sourceDone,genuineDone>>
Done == /\ ~sourceDone /\ ordinary = 0 /\ Active = {} /\ results # {}
        /\ sourceDone' = TRUE /\ genuineDone' = TRUE
        /\ UNCHANGED <<phase,batch,results,receipts,released,closed,recovered,carrierDone,
                        inbox,consumed,allowed,ordinary>>
Disable == /\ allowed /\ allowed' = FALSE
           /\ UNCHANGED <<phase,batch,results,receipts,released,closed,recovered,carrierDone,
                           inbox,consumed,ordinary,sourceDone,genuineDone>>
Replay == UNCHANGED vars
Next == (\E S \in SUBSET Runs, b \in 1..2 : Admit(S,b)) \/ (\E b \in 1..2 : Settle(b))
        \/ (\E r \in Runs : Launch(r) \/ Close(r) \/ Hold(r) \/ Recover(r) \/ Cancel(r) \/ Return(r))
        \/ Drain \/ OrdinaryDone \/ Done \/ Disable \/ Replay
TypeOK == /\ phase \in [Runs -> {"absent","queued","running","held","cancelling","finished"}]
          /\ batch \in [Runs -> 0..2] /\ results \subseteq 1..2 /\ receipts \subseteq 1..2
          /\ released \subseteq results /\ closed \subseteq Runs /\ recovered \subseteq Runs
          /\ carrierDone \subseteq Runs /\ inbox \subseteq Runs /\ consumed \subseteq inbox
          /\ allowed \in BOOLEAN /\ ordinary \in 0..2 /\ sourceDone \in BOOLEAN /\ genuineDone \in BOOLEAN
AtomicBatch == results = receipts /\ \A r \in Runs : (phase[r] = "absent") = (batch[r] = 0)
               /\ \A b \in results : Members(b) # {}
OwnReservationSafe == \A r \in Active : OwnRead + Reserve <= Capacity
NoCountRefusal == (~sourceDone /\ allowed /\ results # {1,2}
                   /\ (\E r \in Runs : phase[r] = "absent")) =>
                  ENABLED (\E S \in SUBSET Runs, b \in 1..2 : Admit(S,b))
CarrierDrained == carrierDone = {r \in Runs : phase[r] = "finished"}
OriginalSourceRelease == \A r \in Runs : phase[r] \in {"running","held","cancelling"} => batch[r] \in released
SourceFinalOnly == sourceDone => genuineDone /\ ordinary = 0 /\ Active = {}
Spec == Init /\ handoff = "idle" /\ [][Next /\ UNCHANGED handoff]_<<vars,handoff>>

\* One consumed receipt. Paid cases start after a complete join,
\* one pre-reservation debit and positive proof of retirement on boot.
PaidKinds == {"paidThen","paidFanout","paidSole"}
FeedbackKinds == {"directFeedback","carrierFeedback"}
StoppedChains == {"cancelled","retiredStop","soleStop","innerCancelled","admissionFailed"} \cup FeedbackKinds
Fanouts == {"fanout","manager","carrier","managerDenied","legacyDenied","managerNoReport",
            "innerCancelled","admissionFailed","carrierFeedback"}
OriginalKinds == {"then","final","soleMatch","soleMismatch","mismatch","rollback","failed"} \cup Fanouts \cup StoppedChains
\* The first claim already cleared this batch. Results are in task order.
\* A new failed turn has no scoped POST. Cancellation before the retry
\* keeps the last posted turn. Neither can claim the system row as a POST.
Mixed == [allocated |-> <<"cancel","worker","exhausted">>,
          spawned |-> <<"cancel","worker","exhausted">>,
          joined |-> <<"cancel","worker","exhausted">>, retired |-> TRUE,
          results |-> <<0>>, displayed |-> 0, ended |-> TRUE,
          scoped |-> <<0>>, cancelled |-> FALSE, ordered |-> TRUE, marks |-> <<>>,
          invalid |-> <<>>, reported |-> "", cuts |-> {""},
          parks |-> <<>>, resumes |-> <<>>, residue |-> "",
          triggers |-> <<>>, clears |-> <<>>, assigned |-> <<>>, finished |-> <<>>,
          later |-> <<>>, intervals |-> <<>>, excluded |-> <<>>, missing |-> FALSE,
          stored |-> <<>>, proposal |-> "", consumed |-> FALSE,
          column |-> "structured", summary |-> "", strict |-> TRUE,
          tail |-> FALSE, links |-> <<>>, control |-> "", feedback |-> <<>>,
          workerParks |-> <<>>, workerResumes |-> <<>>,
          oneLeg |-> <<>>, waitResult |-> "", waitReport |-> "",
          notices |-> <<>>, failure |-> <<>>, refusal |-> <<>>, waitAt |-> 0,
          spawn |-> <<>>, receipt |-> <<>>, passive |-> <<>>,
          native |-> <<>>, accepted |-> <<>>, corrections |-> <<>>,
          peer |-> <<>>, nested |-> <<>>, resume |-> <<>>, closed |-> <<>>,
          disposition |-> <<>>, retrySlot |-> <<>>, losses |-> <<>>, worker |-> <<>>, diagnostic |-> <<>>,
          admission |-> "matched", physical |-> FALSE]
FailedManager == [Mixed EXCEPT !.allocated = <<"pipeline","manager">>,
                  !.spawned = <<"pipeline","manager">>, !.joined = <<"pipeline","manager">>,
                  !.results = <<63>>, !.displayed = 63, !.scoped = <<>>]
AbsentReport == [FailedManager EXCEPT !.results = <<>>, !.displayed = 80]
RetryFailed == [FailedManager EXCEPT !.results = <<63,0>>, !.displayed = 0, !.marks = <<"plain">>]
PendingCancel == [RetryFailed EXCEPT !.cancelled = TRUE, !.scoped = <<63>>]
TwoMarked == [PendingCancel EXCEPT !.results = <<63,0,63,0,63,0>>, !.marks = <<"1","plain","2">>]
\* The first invalid leg at lookup determines the error, even if the
\* target fails later. Each possible alias cut explains one complete map.
LiveTarget == [RetryFailed EXCEPT !.invalid = <<"firstLive","secondLive">>,
               !.reported = "firstLive", !.cuts = {"firstLive","secondLive"}]
EarlierFailure == [RetryFailed EXCEPT !.invalid = <<"alreadyFailed">>,
                   !.reported = "alreadyFailed", !.cuts = {"alreadyFailed"}]
Rename == [RetryFailed EXCEPT !.cuts = {"prior","current"}, !.reported = "prior"]
\* Wait entries include the owned outcome. They contribute no feedback mark.
Waits == [RetryFailed EXCEPT !.parks = <<"A-ok","B-ok">>, !.resumes = <<"A-ok","B-ok">>]
LegacyWaits == [Waits EXCEPT !.residue = "B-ok"]
TwoClears == [RetryFailed EXCEPT !.results = <<63,0,63,0>>, !.marks = <<"plain","plain">>,
              !.triggers = <<"T1","T2">>, !.clears = <<"T1","T2">>]
ALaterChild == [RetryFailed EXCEPT !.later = <<<<"W">>>>, !.intervals = <<<<"W">>>>,
                !.excluded = <<{"W"}>>, !.missing = TRUE,
                !.reported = "missing", !.cuts = {"missing","present"}]
Repeated == [ALaterChild EXCEPT !.later = <<<<"W">>,<<"V">>>>, !.intervals = <<<<"W">>,<<"V">>>>,
             !.excluded = <<{"W","V"},{"V"}>>]
\* A completed one-leg chain wakes its original owner on either outcome.
\* Only the terminal result participates, even when the worker waited.
Matched(worker) == [worker |-> worker, expected |-> "APPROVE", terminal |-> "APPROVE",
                    logged |-> "APPROVE", outcome |-> "complete"]
ClearedWorker == [Repeated EXCEPT !.oneLeg = <<Matched("W")>>]
MissedWorker == [ClearedWorker EXCEPT !.oneLeg[1].terminal = "REQUEST_CHANGES",
                 !.oneLeg[1].logged = "REQUEST_CHANGES", !.oneLeg[1].outcome = "mismatch"]
SavedExit == [LiveTarget EXCEPT !.stored = <<<<"X","done">>>>, !.proposal = "done"]
SavedDelegate == [SavedExit EXCEPT !.stored = <<<<"X","delegate">>>>, !.proposal = "delegate"]
SavedPass == [SavedDelegate EXCEPT !.stored[1] = <<"X","delegate","PASS">>]
Delayed == [Waits EXCEPT !.notices = <<"immediate","A-ok">>]
Middle == [TwoClears EXCEPT !.results = <<63,0,63,63,0>>,
           !.assigned = <<"T1","Y","T3">>, !.finished = <<"T1","Y","T3">>,
           !.triggers = <<"T1","T3">>, !.clears = <<"T1","T3">>]
WorkerWait == [Middle EXCEPT !.workerParks = <<<<"Y","ok">>>>, !.workerResumes = <<<<"Y","ok">>>>]
LabeledWait == [WorkerWait EXCEPT !.waitResult = "BLOCK", !.waitReport = "BLOCK"]
MiddleChain == [WorkerWait EXCEPT !.oneLeg = <<Matched("Y")>>]
LabeledChain == [LabeledWait EXCEPT !.oneLeg = <<Matched("Y")>>]
\* Each slot is one decision, not one launch. The index counts actual
\* children. Ordered evidence assigns the same children to the same turns.
PlannedMiss == [MissedWorker EXCEPT !.tail = TRUE]
Advance == [ClearedWorker EXCEPT !.tail = TRUE, !.links = <<<<"W","U",1>>>>,
            !.later[1] = <<"W","U">>, !.intervals[1] = <<"W","U">>,
            !.excluded[1] = {"W","U","V"}]
Stopped == [Repeated EXCEPT !.control = "cancelled"]
Rejected(p) == [p EXCEPT !.later = <<p.later[1],<<>>,<<"V">>>>,
                !.intervals = <<p.intervals[1],<<>>,<<"V">>>>,
                !.excluded = <<p.excluded[1],{"V"},{"V"}>>, !.feedback = <<2,0>>]
MiddleMiss == [LabeledChain EXCEPT !.tail = TRUE, !.oneLeg[1].terminal = "REQUEST_CHANGES",
               !.oneLeg[1].logged = "REQUEST_CHANGES", !.oneLeg[1].outcome = "mismatch"]
Opposite == [MiddleMiss EXCEPT !.waitReport = "APPROVE", !.waitResult = "APPROVE"]
LegacyPass == [SavedPass EXCEPT !.column = "NULL", !.summary = "delegate"]
Precedence == [SavedPass EXCEPT !.summary = "done"]
\* The worker's last invocation owns its disposition. Earlier waits
\* are independent, including a verdict before a silent failure.
Silent == [Repeated EXCEPT !.failure = <<"W","exit",0>>]
Blocked == [Silent EXCEPT !.failure = <<"W","blocked",1>>]
InnerExit == [RetryFailed EXCEPT !.results = <<63,0,63,63,0>>, !.marks = <<"plain","plain">>,
              !.assigned = <<"Y">>, !.finished = <<"Y">>, !.failure = <<"Y","exit",0>>]
WaitExit == [InnerExit EXCEPT !.workerParks = <<<<"Y","ok">>>>, !.workerResumes = <<<<"Y","ok">>>>,
             !.waitResult = "APPROVE", !.waitReport = "APPROVE"]
RolledBack == [ClearedWorker EXCEPT !.tail = TRUE, !.triggers = <<"W">>, !.clears = <<"W">>,
               !.feedback = <<1,0>>, !.refusal = <<"then0","then0">>]
InitialError == [Rejected(ClearedWorker) EXCEPT !.refusal = <<"name","name">>]
FirstInvalid == [InitialError EXCEPT !.refusal = <<"child1","child1">>]
SecondJoin == [ClearedWorker EXCEPT !.later = <<<<"W">>,<<"A","B">>,<<"V">>>>,
               !.intervals = <<<<"W">>,<<"A","B">>,<<"V">>>>,
               !.excluded = <<{"W","A","B","V"},{"A","B","V"},{"V"}>>,
               !.spawn = <<"S",5,<<"A","B">>>>, !.receipt = <<"S",5,<<"A","B">>>>]
InnerJoin == [RetryFailed EXCEPT !.results = <<63,0,63,63,0>>, !.marks = <<"plain","plain">>,
              !.assigned = <<"C","B">>, !.finished = <<"C","B">>, !.passive = <<"C","leg">>,
              !.spawn = <<"M",2,<<"C","B">>>>, !.receipt = <<"M",2,<<"C","B">>>>]
\* Conditional on a native resume. This is no assertion about publication.
ManagerWait == [Rejected(ClearedWorker) EXCEPT !.feedback = <<>>, !.waitAt = 2,
                !.parks = <<"S5-ok">>, !.resumes = <<"S5-ok">>]
\* W4's two launches on recovery share one turn and one accepted row.
\* Fields: outcome, refusals, launches, accepted rows, report owners, settled.
NoLaunch == [Repeated EXCEPT !.native = <<"refused",3,0,0,<<>>,TRUE>>]
Consumed == [Repeated EXCEPT !.native = <<"consumed",0,2,1,<<"R","R">>,TRUE>>]
Preclaim == [Repeated EXCEPT !.native = <<"preclaim",0,1,0,<<>>,FALSE>>]
\* Only marked rejections enter the source's opportunity sequence.
\* The plain S5 rejection in Prefix spends no opportunity.
Correction == [Rejected(ClearedWorker) EXCEPT !.accepted = <<<<"S5","F5">>>>,
               !.corrections = <<<<1,"S5","F5",0>>>>]
Prefix == [ALaterChild EXCEPT !.accepted = <<<<"S3","F3">>,<<"S6","F6">>>>,
           !.corrections = <<<<1,"S3","F3",0>>,<<2,"S6","F6",0>>>>]
\* The display belongs to the last result. The silent launch has no POST.
PeerExit == [AbsentReport EXCEPT !.results = <<0>>, !.displayed = 0,
             !.peer = <<"A","B","A","ok">>, !.parks = <<"A-ok">>, !.resumes = <<"A-ok">>]
LaterPeer == [SecondJoin EXCEPT !.peer = PeerExit.peer, !.parks = PeerExit.parks,
              !.resumes = PeerExit.resumes, !.waitResult = "APPROVE", !.waitReport = "APPROVE"]
\* The lookup predates the batch. Keep parent, inserted slot, leg and observed reason.
Nested == [SecondJoin EXCEPT !.passive = <<"A","leg">>, !.nested = <<"S","A","leg","missing">>]
InnerNested == [InnerJoin EXCEPT !.nested = <<"M","C","leg","missing">>]
\* Parked SID, resume fingerprint, accepted result SID, settlement, reports, last result.
ResumedRefusal == [Silent EXCEPT !.resume = <<"A","A","A","ordinary",<<"A">>,"">>]
RecoveredPark == [Repeated EXCEPT !.resume = <<"Q","Q","Q","park",<<"Q","B">>,"B">>]
\* Both failed advances leave the same exhausted prefix with a later owner.
ClosedPrefix == [ClearedWorker EXCEPT !.tail = TRUE, !.closed = <<"W","APPROVE","V">>]
\* A supplied the display, B ended silently. The control and the
\* passive owner's own review are independent of A's reported verdict.
LegExit == [PeerExit EXCEPT !.waitResult = "APPROVE", !.waitReport = "APPROVE",
            !.disposition = <<"B","exit","APPROVE","rejected">>]
PeerStop == [LegExit EXCEPT !.disposition = <<"B","cancel","founder","">>]
FailedSlot == [SecondJoin EXCEPT !.passive = <<"A","leg">>,
               !.retrySlot = <<"A","leg","rejected","joined","agentMismatch",0>>]
\* The same parked owner is debited until either a resume or a winning failure.
TwoLosses == [Mixed EXCEPT !.parks = <<"A-ok">>, !.resumes = <<"A-ok">>,
              !.losses = <<"A","A">>]
ThreeLosses == [TwoLosses EXCEPT !.losses = <<"A","A","A">>, !.resumes = <<>>,
                !.residue = "A-ok", !.disposition = <<"A","failed","won","reread">>]
\* Policy evidence follows the actor. The purpose remains worker execution.
SelfStatic == [ClosedPrefix EXCEPT !.worker = <<"worker","static","W","rollback">>]
SelfLegacy == [SelfStatic EXCEPT !.worker[2] = "v1"]
SelfAdmitted == [SelfStatic EXCEPT !.worker = <<"worker","v2","W","wake">>]
\* A is the displayed wait, B is the silent launch. The start owns
\* the executor. The end dates B but cannot corroborate a status code.
CurrentExit == [LegExit EXCEPT !.diagnostic = <<"B","codex","status","status">>]
OldExit == [CurrentExit EXCEPT !.diagnostic[3] = "legacy", !.diagnostic[4] = "legacy"]
OtherExit == [OldExit EXCEPT !.diagnostic[2] = "other"]
\* One consumed recovery parks Q. The subsequent terminal writer
\* spends three distinct refusals against Q without another launch.
SpentPark == [ThreeLosses EXCEPT !.parks = <<"Q-ok">>, !.residue = "Q-ok",
              !.losses = <<"Q","Q","Q">>, !.disposition[1] = "Q",
              !.resume = <<"Q","Q","Q","park",<<"Q">>,"">>]
BatchIDs(p,i) == {p.later[i][n] : n \in DOMAIN p.later[i]}
Prior(k,a) ==
    IF a = "provedPrior" /\ k \in {"soleStop","directFeedback","final"}
    THEN {Mixed, [Mixed EXCEPT !.retired = FALSE], [Mixed EXCEPT !.displayed = 80],
          [Mixed EXCEPT !.spawned = <<"worker","cancel","exhausted">>],
          [Mixed EXCEPT !.joined = <<"cancel","worker">>],
          FailedManager, [FailedManager EXCEPT !.ended = FALSE],
          [FailedManager EXCEPT !.displayed = 80], AbsentReport,
          RetryFailed, [RetryFailed EXCEPT !.displayed = 63],
          [RetryFailed EXCEPT !.ordered = FALSE], [RetryFailed EXCEPT !.ended = FALSE],
          PendingCancel, [PendingCancel EXCEPT !.scoped = <<0>>],
          [PendingCancel EXCEPT !.retired = FALSE], [PendingCancel EXCEPT !.ordered = FALSE],
          TwoMarked, [TwoMarked EXCEPT !.marks[1] = "plain"], [TwoMarked EXCEPT !.marks[3] = "3"],
          LiveTarget, [LiveTarget EXCEPT !.reported = "secondLive"],
          [LiveTarget EXCEPT !.reported = "alreadyFailed"],
          EarlierFailure, [EarlierFailure EXCEPT !.reported = "firstLive"],
          Rename, [Rename EXCEPT !.reported = "prior+current"],
          Waits, LegacyWaits, [Waits EXCEPT !.resumes[1] = "A-failed"],
          [LegacyWaits EXCEPT !.residue = "A-ok"],
          TwoClears, [TwoClears EXCEPT !.clears = <<"T2","T1">>],
          [TwoClears EXCEPT !.triggers = <<"T1","extra","T2">>],
          ALaterChild, [ALaterChild EXCEPT !.reported = "present"],
          [ALaterChild EXCEPT !.later = <<<<"W","rival">>>>],
          Repeated, [Repeated EXCEPT !.intervals[1][1] = "badReport"],
          [Repeated EXCEPT !.excluded[2] = {"W","V"}],
          [Repeated EXCEPT !.intervals[2][1] = "W"],
          ClearedWorker, MissedWorker, [ClearedWorker EXCEPT !.oneLeg[1].logged = "REQUEST_CHANGES"],
          [MissedWorker EXCEPT !.oneLeg[1].outcome = "complete"],
          PlannedMiss, Advance, Stopped, Rejected(ClearedWorker), Rejected(Advance),
          [PlannedMiss EXCEPT !.links = <<<<"W","U",1>>>>],
          [Advance EXCEPT !.links[1][3] = 2], [Advance EXCEPT !.links = <<>>],
          [Stopped EXCEPT !.control = "wrong"],
          [Rejected(Advance) EXCEPT !.intervals = <<<<"W">>,<<"U">>,<<"V">>>>],
          [Rejected(Advance) EXCEPT !.feedback[2] = 1],
          [Rejected(Advance) EXCEPT !.excluded[2] = {"U","V"}],
          PeerExit, [PeerExit EXCEPT !.peer[3] = "B"], [PeerExit EXCEPT !.resumes = <<"A-failed">>],
          LaterPeer, [LaterPeer EXCEPT !.waitReport = ""],
          Nested, [Nested EXCEPT !.nested[4] = "present"], [Nested EXCEPT !.passive[1] = "B"],
          [Nested EXCEPT !.excluded[2] = {"A","B","V","leg"}],
          InnerNested, [InnerNested EXCEPT !.nested[4] = "present"],
          ResumedRefusal, [ResumedRefusal EXCEPT !.resume[2] = "pending"],
          RecoveredPark, [RecoveredPark EXCEPT !.resume[3] = "B"],
          [RecoveredPark EXCEPT !.resume[5] = <<"Q","Q","B">>],
          ClosedPrefix, [ClosedPrefix EXCEPT !.closed[2] = "REQUEST_CHANGES"],
          LegExit, [LegExit EXCEPT !.disposition[3] = ""], [LegExit EXCEPT !.disposition[4] = ""],
          PeerStop, [PeerStop EXCEPT !.disposition[1] = "A"], [PeerStop EXCEPT !.peer[3] = "B"],
          FailedSlot, [FailedSlot EXCEPT !.retrySlot[2] = "B"], [FailedSlot EXCEPT !.retrySlot[4] = "pending"],
          [FailedSlot EXCEPT !.retrySlot[5] = "notFailed"],
          CurrentExit, OldExit, OtherExit, [CurrentExit EXCEPT !.diagnostic[1] = "A"],
          [CurrentExit EXCEPT !.diagnostic[2] = "other"], [CurrentExit EXCEPT !.diagnostic[4] = "legacy"],
          SpentPark, [SpentPark EXCEPT !.losses[2] = "A"], [SpentPark EXCEPT !.resumes = <<"Q-ok">>],
          [SpentPark EXCEPT !.resume[5] = <<"Q","Q">>],
          TwoLosses, ThreeLosses, [TwoLosses EXCEPT !.resumes = <<>>],
          [ThreeLosses EXCEPT !.losses[2] = "pending"], [ThreeLosses EXCEPT !.retired = FALSE],
          [ThreeLosses EXCEPT !.disposition[3] = "contended"],
          SelfStatic, SelfLegacy, SelfAdmitted, [SelfStatic EXCEPT !.worker[1] = "manager"],
          [SelfLegacy EXCEPT !.worker[3] = "other"], [SelfAdmitted EXCEPT !.worker[4] = "rollback"],
          [ClosedPrefix EXCEPT !.closed[3] = "W"], [ClosedPrefix EXCEPT !.links = <<<<"W","U",1>>>>],
          NoLaunch, [NoLaunch EXCEPT !.native[2] = 2], [NoLaunch EXCEPT !.retired = FALSE],
          Consumed, [Consumed EXCEPT !.native[5][1] = "other"], [Consumed EXCEPT !.native[6] = FALSE],
          Preclaim, [Preclaim EXCEPT !.native[2] = 1], [Preclaim EXCEPT !.native[4] = 1],
          Correction, [Correction EXCEPT !.corrections[1][3] = "F6"],
          [Correction EXCEPT !.corrections[1][4] = 1],
          Prefix, [Prefix EXCEPT !.corrections[1][2] = "S4"], [Prefix EXCEPT !.corrections[2][1] = 1],
          Silent, Blocked, InnerExit, WaitExit, [Silent EXCEPT !.failure[2] = "blocked"],
          [Blocked EXCEPT !.failure[3] = 0], [WaitExit EXCEPT !.failure[3] = 1],
          [InnerExit EXCEPT !.admission = "other"], RolledBack, InitialError, FirstInvalid,
          [RolledBack EXCEPT !.triggers = <<>>], [RolledBack EXCEPT !.refusal[2] = "then1"],
          [InitialError EXCEPT !.refusal[2] = "other"], [FirstInvalid EXCEPT !.refusal[2] = "child2"],
          SecondJoin, InnerJoin, [SecondJoin EXCEPT !.receipt[3] = <<"B","A">>],
          [SecondJoin EXCEPT !.physical = TRUE], [InnerJoin EXCEPT !.receipt[1] = "S"],
          [InnerJoin EXCEPT !.receipt[3] = <<"B","C">>], [InnerJoin EXCEPT !.passive = <<>>],
          ManagerWait, [ManagerWait EXCEPT !.resumes = <<"S5-failed">>],
          [ManagerWait EXCEPT !.feedback = <<2,0>>],
          MiddleMiss, Opposite, [Opposite EXCEPT !.oneLeg[1].logged = "APPROVE"],
          LegacyPass, Precedence, [LegacyPass EXCEPT !.strict = FALSE],
          [LegacyPass EXCEPT !.column = "damaged"], [LegacyPass EXCEPT !.stored[1][1] = "foreign"],
          SavedExit, [SavedExit EXCEPT !.stored[1][1] = "other"],
          [SavedExit EXCEPT !.consumed = TRUE],
          SavedDelegate, [SavedDelegate EXCEPT !.stored[1][1] = "other"],
          [SavedDelegate EXCEPT !.consumed = TRUE],
          SavedPass, [SavedPass EXCEPT !.stored[1][1] = "other"], [SavedPass EXCEPT !.consumed = TRUE],
          Delayed, [Delayed EXCEPT !.notices[2] = "unlisted"],
          [Delayed EXCEPT !.notices[1] = "B-ok"],
          Middle, [Middle EXCEPT !.assigned[2] = "other"],
          [Middle EXCEPT !.finished = <<"T1","T3">>],
          LabeledWait, MiddleChain, LabeledChain,
          [LabeledWait EXCEPT !.waitReport = "PASS"], [LabeledChain EXCEPT !.waitReport = "PASS"],
          [LabeledChain EXCEPT !.oneLeg[1].outcome = "mismatch"],
          WorkerWait, [WorkerWait EXCEPT !.workerResumes[1][2] = "failed"],
          [WorkerWait EXCEPT !.workerResumes = <<>>],
          [WorkerWait EXCEPT !.workerParks[1][1] = "T1", !.workerResumes[1][1] = "T1"]}
    ELSE {Mixed}
PriorOK(p) == /\ p.allocated = p.spawned /\ p.spawned = p.joined /\ p.retired /\ p.ended
              /\ p.displayed = (IF p.results = <<>> THEN 80 ELSE p.results[Len(p.results)])
              /\ p.reported \in p.cuts
              /\ (p.invalid # <<>> => p.reported = Head(p.invalid))
              /\ IF Len(p.losses) = 3
                 THEN LET sid == IF p.resume = <<>> THEN "A" ELSE p.resume[1] IN
                      /\ p.losses = <<sid,sid,sid>> /\ p.parks = <<p.residue>>
                      /\ p.residue = (IF sid = "A" THEN "A-ok" ELSE "Q-ok")
                      /\ p.resumes = <<>> /\ p.disposition = <<sid,"failed","won","reread">>
                 ELSE /\ p.parks = p.resumes
                      /\ (p.losses # <<>> => p.losses = <<"A","A">> /\ p.parks = <<"A-ok">>)
              /\ (p.diagnostic # <<>> =>
                  LET d == p.diagnostic IN
                  /\ d[1] = p.peer[2] /\ d[3] = d[4]
                  /\ d[3] = "legacy" \/ (d[2] = "codex" /\ d[3] = "status"))
              /\ (p.peer # <<>> /\ p.disposition # <<>> =>
                    /\ p.disposition[1] = p.peer[2]
                    /\ IF p.disposition[2] = "exit"
                       THEN p.disposition[3] = p.waitReport /\ p.disposition[4] = "rejected"
                       ELSE p.disposition = <<p.peer[2],"cancel","founder","">>)
              /\ (p.retrySlot # <<>> =>
                    /\ p.passive[1] = p.receipt[3][1]
                    /\ p.retrySlot = <<p.passive[1],p.passive[2],"rejected","joined","agentMismatch",0>>)
              /\ (p.worker # <<>> =>
                    /\ p.worker[1] = "worker" /\ p.worker[3] = p.closed[1]
                    /\ IF p.worker[2] = "v2" THEN p.worker[4] = "wake"
                       ELSE p.worker[2] \in {"static","v1"} /\ p.worker[4] = "rollback")
              /\ (p.residue # "" => p.residue = p.parks[Len(p.parks)])
              /\ p.later = p.intervals /\ DOMAIN p.later = DOMAIN p.excluded
              /\ \A i \in DOMAIN p.later :
                    /\ p.excluded[i] = UNION {BatchIDs(p,j) : j \in i..Len(p.later)}
                    /\ Cardinality(BatchIDs(p,i)) = Len(p.later[i])
                    /\ \A j \in 1..(i-1) : BatchIDs(p,j) \cap BatchIDs(p,i) = {}
                    /\ (p.later[i] = <<>> <=> (p.waitAt = i \/ (p.feedback = <<i,0>> /\ p.triggers = <<>>)))
              /\ (p.waitAt # 0 => p.feedback = <<>> /\ p.parks # <<>> /\ p.waitAt \in DOMAIN p.later)
              /\ (p.peer # <<>> =>
                    /\ p.peer[1] = p.peer[3] /\ p.peer[1] # p.peer[2]
                    /\ p.peer[4] = "ok" /\ p.parks = <<"A-ok">> /\ p.displayed = 0 /\ p.scoped = <<>>)
              /\ (p.nested # <<>> =>
                    /\ p.nested[1] = p.spawn[1] /\ p.nested[2] = p.spawn[3][1]
                    /\ p.passive = <<p.nested[2],p.nested[3]>> /\ p.nested[4] = "missing")
              /\ (p.resume # <<>> =>
                    LET r == p.resume IN
                    /\ r[1] = r[2] /\ r[1] = r[3]
                    /\ IF r[4] = "park"
                       THEN IF Len(p.losses) = 3
                            THEN r[5] = <<r[1]>> /\ r[6] = "" /\ r[1] = "Q"
                            ELSE r[5] = <<r[1],r[6]>> /\ r[6] = "B" /\ r[1] # r[6]
                       ELSE r[5] = <<r[1]>> /\ r[6] = "" /\ p.failure = <<"W","exit",0>>)
              /\ (p.native # <<>> =>
                    LET n == p.native IN
                    /\ p.intervals[1] = <<"W">>
                    /\ CASE n[1] = "refused" -> n[2] = 3 /\ n[3] = 0 /\ n[4] = 0 /\ n[5] = <<>> /\ n[6]
                         [] n[1] = "consumed" -> n[2] = 0 /\ n[3] = 2 /\ n[4] = 1 /\ n[5] = <<"R","R">> /\ n[6]
                         [] n[1] = "preclaim" -> n[2] = 0 /\ n[3] = 1 /\ n[4] = 0 /\ n[5] = <<>> /\ ~n[6])
              /\ DOMAIN p.corrections = DOMAIN p.accepted /\ Len(p.corrections) <= 2
              /\ \A i \in DOMAIN p.corrections :
                    p.corrections[i] = <<i,p.accepted[i][1],p.accepted[i][2],0>>
              /\ p.admission = "matched" /\ ~p.physical
              /\ p.spawn = p.receipt
              /\ (p.spawn # <<>> =>
                   IF p.spawn[1] = "S" THEN p.spawn = <<"S",5,p.intervals[2]>>
                   ELSE p.spawn = <<"M",2,p.assigned>> /\ p.passive = <<p.assigned[1],"leg">>)
              /\ (p.failure # <<>> =>
                   /\ p.failure[1] = (IF p.later = <<>> THEN p.finished[1] ELSE p.intervals[1][1])
                   /\ p.failure[3] = (IF p.failure[2] = "exit" THEN 0 ELSE 1)
                   /\ p.links = <<>>)
              /\ (p.refusal # <<>> => p.refusal[1] = p.refusal[2])
              /\ (p.feedback = <<1,0>> => p.triggers = p.intervals[1] /\ p.refusal[1] = "then0")
              /\ p.control \in {"","cancelled"}
              /\ (p.control = "cancelled" => p.oneLeg = <<>> /\ p.intervals[1] = <<"W">>)
              /\ IF p.tail /\ p.oneLeg[1].outcome = "complete" /\ p.feedback # <<1,0>>
                 THEN IF p.closed = <<>>
                      THEN /\ p.links = <<<<"W","U",1>>>> /\ p.intervals[1] = <<"W","U">>
                      ELSE /\ p.links = <<>> /\ p.intervals = <<<<"W">>,<<"V">>>>
                           /\ p.closed = <<"W",p.oneLeg[1].terminal,"V">>
                           /\ p.feedback = <<>> /\ p.refusal = <<>>
                 ELSE p.links = <<>> /\ p.closed = <<>>
              /\ (p.missing => "W" \in p.excluded[1] /\ p.reported = "missing")
              /\ \A i \in DOMAIN p.oneLeg :
                    LET leg == p.oneLeg[i] IN
                    /\ leg.worker = (IF p.later # <<>> THEN p.intervals[1][1] ELSE p.finished[2])
                    /\ leg.terminal = leg.logged
                    /\ leg.outcome = (IF leg.terminal = leg.expected THEN "complete" ELSE "mismatch")
              /\ p.waitResult = p.waitReport
              /\ IF p.proposal = "" THEN p.stored = <<>>
                 ELSE /\ Len(p.stored) = 1 /\ Len(p.stored[1]) \in {2,3}
                      /\ p.stored[1][1] = "X" /\ p.stored[1][2] = p.proposal
                      /\ (Len(p.stored[1]) = 3 => p.stored[1][3] \in STRING)
              /\ IF p.column = "NULL" THEN p.strict /\ p.summary = p.proposal
                 ELSE p.column = "structured"
              /\ ~p.consumed
              /\ \A i \in DOMAIN p.notices :
                    p.notices[i] = "immediate" \/ \E j \in 1..i : p.notices[i] = p.parks[j]
              /\ p.triggers = p.clears
              /\ p.assigned = p.finished
              /\ p.workerParks = p.workerResumes
              /\ \A i \in DOMAIN p.workerParks :
                    p.workerParks[i][1] = p.assigned[IF Len(p.assigned) = 1 THEN 1 ELSE 2]
              /\ (p.assigned # <<>> =>
                    /\ (Len(p.assigned) = 3 => p.triggers = <<p.assigned[1],p.assigned[3]>>)
                    /\ p.results = <<63,0,63,63,0>>)
              /\ Len(p.results) > 1 =>
                    /\ p.ordered
                    /\ p.scoped = (IF p.cancelled THEN <<63>> ELSE <<>>)
                    /\ p.marks = CASE Len(p.results) = 2 -> <<"plain">>
                                    [] Len(p.results) \in {4,5} -> <<"plain","plain">>
                                    [] OTHER -> <<"1","plain","2">>
Bound == handoff.binding \in {"valid","provedPrior"} /\ PriorOK(handoff.prior)
CompleteWitness == handoff.binding \in {"valid","provedPrior"}
                   /\ handoff.prior \in {Mixed, FailedManager, AbsentReport, RetryFailed, PendingCancel, TwoMarked,
                                         LiveTarget, EarlierFailure, Rename, Waits, LegacyWaits, TwoClears,
                                         ALaterChild, Repeated, ClearedWorker, MissedWorker, SavedExit, SavedDelegate,
                                         SavedPass, Delayed, Middle, WorkerWait, LabeledWait, MiddleChain, LabeledChain,
                                         PlannedMiss, Advance, Stopped, Rejected(ClearedWorker), Rejected(Advance),
                                         PeerExit, LaterPeer, Nested, InnerNested, ResumedRefusal,
                                         RecoveredPark, ClosedPrefix,
                                         CurrentExit, OldExit, OtherExit, SpentPark,
                                         LegExit, PeerStop, FailedSlot, TwoLosses, ThreeLosses,
                                         SelfStatic, SelfLegacy, SelfAdmitted,
                                         NoLaunch, Consumed, Preclaim, Correction, Prefix,
                                         Silent, Blocked, InnerExit, WaitExit, RolledBack, InitialError, FirstInvalid,
                                         SecondJoin, InnerJoin, ManagerWait, MiddleMiss, Opposite, LegacyPass, Precedence}
JoinInit ==
    \E k \in OriginalKinds \cup PaidKinds,
       a \in {"valid","provedPrior","outsideAllocation","wrongSelection","ambiguousMember",
              "missingEnd","fallback","retainedChild","impossibleMap"} :
    handoff \in {
    [kind |-> k, phase |-> "select", busy |-> b, current |-> TRUE, prior |-> p,
     binding |-> a, original |-> FALSE, advanced |-> 0, claims |-> 0, stale |-> FALSE,
     sibling |-> s, producer |-> IF k \in PaidKinds THEN "retired"
                   ELSE IF Len(p.losses) = 3 THEN "publishing" ELSE "live",
     validation |-> "pending", wired |-> FALSE, drained |-> FALSE,
     ticks |-> {}, paid |-> k \in PaidKinds, cleared |-> FALSE, feedback |-> "none",
     pending |-> FALSE, taken |-> FALSE, puts |-> 0, selected |-> 0,
     ordering |-> "noEdit", observed |-> "none", errors |-> "none"] :
    p \in Prior(k,a), b \in BOOLEAN, s \in BOOLEAN}
BootRetry == /\ handoff.busy /\ handoff.phase = "select"
             /\ handoff' = [handoff EXCEPT !.busy = FALSE]
JoinDrain == /\ ~handoff.busy /\ ~handoff.drained
         /\ handoff' = [handoff EXCEPT !.drained = TRUE]
Validate == /\ handoff.validation = "pending"
            /\ \E result \in {"success","invalid","exhausted"} :
                   handoff' = [handoff EXCEPT !.validation = result]
Wire == /\ ~handoff.wired
        /\ handoff' = [handoff EXCEPT !.wired = TRUE]
JoinReady == handoff.validation = "success" /\ handoff.wired /\ Bound
Select == /\ ~handoff.busy /\ handoff.phase = "select" /\ handoff.current
          /\ handoff.drained /\ JoinReady
          /\ handoff' = [handoff EXCEPT !.phase = "effect", !.selected = @+1]
\* A heartbeat after selection or commit changes timestamps only.
Tick == /\ handoff.phase \in {"effect","trigger","clear","legPut","wake"}
        /\ handoff.phase \notin handoff.ticks
        /\ handoff' = [handoff EXCEPT !.ticks = @ \cup {handoff.phase}]
Displace == /\ handoff.current /\ handoff.phase # "done"
            /\ handoff' = [handoff EXCEPT !.current = FALSE]
Effect(fence) ==
    /\ handoff.phase = "effect" /\ (handoff.current \/ ~fence)
    /\ handoff' = [handoff EXCEPT
         !.stale = ~handoff.current,
         !.advanced = IF handoff.kind = "then" THEN @+1 ELSE @,
         !.phase = CASE handoff.kind = "then" -> "legPut"
                     [] handoff.kind \in StoppedChains -> "trigger"
                     [] handoff.kind \in (Fanouts \ StoppedChains) -> "siblings"
                     [] handoff.kind \in PaidKinds -> "wake"
                     [] OTHER -> "clear"]
\* Tightening B and failing validation can straddle one another.
\* The reader sees the same trigger, edit, clear order in either case.
Tighten == /\ handoff.phase = "trigger" /\ handoff.kind \in FeedbackKinds
           /\ handoff.ordering = "noEdit"
           /\ handoff' = [handoff EXCEPT !.ordering =
                  IF handoff.observed = "none" THEN "editFirst" ELSE "rollbackFirst"]
Rollback == /\ handoff.phase = "trigger" /\ handoff.kind \in FeedbackKinds
            /\ handoff.observed = "none"
            /\ handoff' = [handoff EXCEPT !.observed =
                   IF handoff.ordering = "noEdit" THEN "A" ELSE "A+B"]
\* A cancelled member or failed admission has no successor. The winning
\* clear also writes any late feedback, before the outer barrier can open.
ClearTerminal(fence) ==
    /\ handoff.phase = "trigger" /\ (handoff.current \/ ~fence)
    /\ (handoff.kind \in FeedbackKinds =>
          handoff.ordering # "noEdit" /\ handoff.observed # "none")
    /\ handoff' = [handoff EXCEPT !.cleared = TRUE, !.stale = ~handoff.current,
         !.errors = handoff.observed,
         !.feedback = CASE handoff.kind = "directFeedback" -> "sameStepAndResult"
                        [] handoff.kind = "carrierFeedback" -> "stepZero"
                        [] OTHER -> "none",
         !.phase = IF handoff.kind \in Fanouts THEN "siblings" ELSE "clear"]
PutLeg(fence) == /\ handoff.phase = "legPut" /\ (handoff.current \/ ~fence)
                 /\ handoff' = [handoff EXCEPT !.phase = "nextLeg", !.stale = ~handoff.current]
LandLeg == /\ handoff.phase = "nextLeg"
           /\ handoff' = [handoff EXCEPT !.phase = "clear"]
LandSibling == /\ handoff.kind \in Fanouts /\ ~handoff.sibling
               /\ handoff' = [handoff EXCEPT !.sibling = TRUE]
ReadyToWake(fence) ==
    /\ handoff.phase = "clear" \/ (handoff.phase = "siblings" /\ handoff.sibling)
    /\ handoff.current \/ ~fence
    /\ handoff' = [handoff EXCEPT !.phase = "wake", !.original = TRUE,
                                  !.stale = ~handoff.current]
\* The original consumer keeps its take through the last producer's
\* close, release and native return, in either order with subscription.
Retirement ==
    /\ handoff.original /\ handoff.producer \in {"live","closed","released","publishing","returned"}
    /\ LET next == CASE handoff.producer = "live" -> "closed"
                     [] handoff.producer = "closed" -> "released"
                     \* No invocation exists on this path. Only the exact
                     \* publishing lifetime can return and then retire.
                     [] handoff.producer = "publishing" -> "returned"
                     [] OTHER -> "retired"
       IN \E result \in {next,"unsafe"} :
              handoff' = [handoff EXCEPT !.producer = result]
\* Either publisher may arrive first. A reservation is never pending.
JoinPut(paid, fence) ==
    /\ JoinReady /\ (handoff.current \/ ~fence) /\ handoff.phase # "done"
    /\ IF paid THEN handoff.paid
       ELSE handoff.phase = "wake" /\ (handoff.original \/ handoff.kind \in PaidKinds)
    /\ handoff' = [handoff EXCEPT !.stale = ~handoff.current,
                    !.puts = IF handoff.pending THEN @ ELSE @+1, !.pending = TRUE,
                    !.paid = IF paid THEN FALSE ELSE @,
                    !.phase = IF paid THEN @ ELSE "published"]
JoinTake == /\ handoff.pending /\ ~handoff.taken
            /\ handoff' = [handoff EXCEPT !.pending = FALSE, !.taken = handoff.phase # "done"]
JoinClaim(fence) == /\ handoff.taken /\ (handoff.current \/ ~fence)
                    /\ handoff.producer = "retired"
                    /\ handoff' = [handoff EXCEPT !.phase = "done", !.claims = @+1,
                                    !.taken = FALSE, !.stale = ~handoff.current]
Serve(fence) == BootRetry \/ Validate \/ Wire \/ JoinDrain \/ Select \/ Effect(fence)
                \/ PutLeg(fence) \/ LandLeg \/ LandSibling \/ Tighten \/ Rollback
                \/ ClearTerminal(fence) \/ ReadyToWake(fence)
                \/ Retirement \/ JoinPut(TRUE,fence) \/ JoinPut(FALSE,fence) \/ JoinTake
                \/ (handoff.phase # "done" /\ JoinClaim(fence))
JoinSpec ==
    /\ Init /\ JoinInit
    /\ [][(Serve(TRUE) \/ Tick \/ Displace) /\ UNCHANGED vars]_<<vars,handoff>>
    /\ WF_handoff(Serve(TRUE))
UncheckedJoin ==
    /\ Init /\ JoinInit
    /\ [][(Serve(FALSE) \/ Tick \/ Displace) /\ UNCHANGED vars]_<<vars,handoff>>
    /\ WF_handoff(Serve(FALSE))
JoinOwner ==
    /\ ~handoff.stale /\ handoff.advanced \in 0..1 /\ handoff.claims \in 0..1
    /\ (handoff.advanced = 1 => handoff.kind = "then")
    /\ (handoff.selected = 1 => CompleteWitness)
    /\ IF handoff.cleared /\ handoff.kind \in FeedbackKinds
       THEN handoff.errors = (IF handoff.ordering = "rollbackFirst" THEN "A" ELSE "A+B")
       ELSE handoff.errors = "none"
    /\ (handoff.cleared => handoff.kind \in StoppedChains /\ handoff.advanced = 0)
    /\ ((handoff.feedback = "sameStepAndResult") = (handoff.cleared /\ handoff.kind = "directFeedback"))
    /\ ((handoff.feedback = "stepZero") = (handoff.cleared /\ handoff.kind = "carrierFeedback"))
    /\ (handoff.phase \in {"wake","published","done"} =>
        /\ (handoff.kind = "then" => handoff.advanced = 1)
        /\ (handoff.kind \in StoppedChains => handoff.cleared)
        /\ (handoff.kind \in Fanouts => handoff.sibling))
    /\ (handoff.claims = 1 => handoff.producer = "retired")
    /\ (handoff.original => handoff.kind \in OriginalKinds /\ JoinReady)
JoinPublication ==
    /\ handoff.selected \in 0..1
    /\ (handoff.selected = 1 => JoinReady /\ handoff.drained)
    /\ (handoff.puts > 0 => JoinReady /\ (handoff.original \/ handoff.kind \in PaidKinds))
    /\ (handoff.paid => handoff.kind \in PaidKinds /\ handoff.producer = "retired")
    /\ (handoff.claims = 1 => handoff.puts > 0)
    /\ IF handoff.kind \in PaidKinds THEN handoff.puts \in 0..2
       ELSE handoff.puts \in 0..handoff.selected
JoinProgress == <>(~handoff.current \/ handoff.validation \in {"invalid","exhausted"}
                    \/ ~CompleteWitness \/ handoff.producer = "unsafe"
                    \/ handoff.claims = 1)
KeepTake == (handoff.original /\ handoff.phase = "published" /\ ~handoff.pending)
            => handoff.taken
=============================================================================
