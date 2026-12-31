------------------------ MODULE WorkflowContinuation ------------------------
EXTENDS Naturals, FiniteSets, TLC
CONSTANTS Runs, Capacity, OwnRead, Reserve, SummedReservation, ReturnCompletesSource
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
        /\ allowed = TRUE /\ ordinary = TRUE /\ sourceDone = FALSE /\ genuineDone = FALSE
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
OrdinaryDone == /\ ordinary /\ ordinary' = FALSE
                /\ UNCHANGED <<phase,batch,results,receipts,released,closed,recovered,carrierDone,
                                inbox,consumed,allowed,sourceDone,genuineDone>>
Done == /\ ~sourceDone /\ ~ordinary /\ Active = {} /\ results # {}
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
          /\ allowed \in BOOLEAN /\ ordinary \in BOOLEAN /\ sourceDone \in BOOLEAN /\ genuineDone \in BOOLEAN
AtomicBatch == results = receipts /\ \A r \in Runs : (phase[r] = "absent") = (batch[r] = 0)
               /\ \A b \in results : Members(b) # {}
OwnReservationSafe == \A r \in Active : OwnRead + Reserve <= Capacity
NoCountRefusal == (~sourceDone /\ allowed /\ results # {1,2}
                   /\ (\E r \in Runs : phase[r] = "absent")) =>
                  ENABLED (\E S \in SUBSET Runs, b \in 1..2 : Admit(S,b))
CarrierDrained == carrierDone = {r \in Runs : phase[r] = "finished"}
OriginalSourceRelease == \A r \in Runs : phase[r] \in {"running","held","cancelling"} => batch[r] \in released
SourceFinalOnly == sourceDone => genuineDone /\ ~ordinary /\ Active = {}
VARIABLE turn
allVars == <<vars, turn>>
Spec == Init /\ turn = "inactive" /\ [][Next /\ UNCHANGED turn]_allVars

(* Retained-page slice after the last Start batch settles. H abstracts all
   32 lower keys. F is cancelling with Stop stuck throughout. No action
   recovers H, releases F's workspace or changes source authority. *)
PageInit ==
    /\ phase = [r \in Runs |-> IF r = "H" THEN "held" ELSE "cancelling"]
    /\ batch = [r \in Runs |-> 1]
    /\ results = {1} /\ receipts = {1} /\ released = {1}
    /\ closed = {"H"} /\ recovered = {} /\ carrierDone = {}
    /\ inbox = {"H"} /\ consumed = {}
    /\ allowed = TRUE /\ ordinary = FALSE /\ sourceDone = FALSE /\ genuineDone = FALSE
    /\ turn = [stage |-> "parked", sid |-> 0, page |-> {}, prompt |-> {},
               wait |-> 0, report |-> 0, edge |-> 0, count |-> 0, order |-> "pending"]

(* Only the first admission can race the timer in this scenario. *)
Expire ==
    /\ phase["F"] = "cancelling"
    /\ phase' = [phase EXCEPT !["F"] = "finished"]
    /\ carrierDone' = carrierDone \cup {"F"} /\ inbox' = inbox \cup {"F"}
    /\ turn' = [turn EXCEPT !.order = IF turn.sid = 0 THEN "early" ELSE "late"]
    /\ UNCHANGED consumed

Stage(fromStage, toStage) ==
    /\ turn.stage = fromStage
    /\ turn' = [turn EXCEPT !.stage = toStage]
    /\ UNCHANGED <<phase, carrierDone, inbox, consumed>>

Rediscover == /\ inbox \ consumed # {} /\ Stage("parked", "queued")
(* Preparation retains the old SID and immutable page but cannot present it.
   Requiring a live audience here strands the Pending manager before claim. *)
ReadBeforeClaim == FALSE
RequireCurrent == TRUE
Preliminary ==
    /\ turn.stage = "queued"
    /\ IF ReadBeforeClaim THEN UNCHANGED turn
       ELSE turn' = [turn EXCEPT !.stage = "prepared", !.prompt = {}]
    /\ UNCHANGED <<phase, carrierDone, inbox, consumed>>
PreclaimEmpty == turn.stage = "prepared" => turn.prompt = {}
PrefixOnly == FALSE
BrokenSelection == TRUE
BindPage ==
    /\ turn.stage = "prepared"
    /\ LET seek == turn.wait = turn.sid /\ turn.sid # 0 /\ turn.page = {"H"}
           higher == (inbox \ consumed) \ {"H"}
           chosen == IF ~PrefixOnly /\ seek /\ higher # {} THEN higher ELSE {"H"}
       IN turn' = [turn EXCEPT !.stage = "bound", !.sid = IF @ = 1 THEN 2 ELSE 1,
                    !.page = chosen, !.prompt = {}, !.wait = 0]
    /\ UNCHANGED <<phase, carrierDone, inbox, consumed>>

(* An interruption can delay the prompt, never replace the stored page. *)
Interrupt == Stage("bound", "interrupted")
Prompt ==
    /\ turn.stage \in {"bound", "interrupted"} /\ "F" \in inbox
    /\ turn' = [turn EXCEPT !.stage = "prompt", !.prompt = turn.page]
    /\ UNCHANGED <<phase, carrierDone, inbox, consumed>>
Report ==
    /\ turn.stage = "prompt" /\ turn.prompt = {"F"}
    /\ turn' = [turn EXCEPT !.stage = "reported", !.report = turn.sid]
    /\ UNCHANGED <<phase, carrierDone, inbox, consumed>>
CommitWait ==
    /\ turn.stage \in {"prompt", "reported"}
    /\ IF turn.prompt = {"F"}
       THEN /\ turn.stage = "reported" /\ turn.report = turn.sid
            /\ consumed' = consumed \cup {"F"}
            /\ turn' = [turn EXCEPT !.stage = "wait", !.wait = turn.sid,
                         !.edge = turn.sid, !.count = @ + 1]
       ELSE /\ consumed' = consumed
            /\ turn' = [turn EXCEPT !.stage = "wait", !.wait = turn.sid]
    /\ UNCHANGED <<phase, carrierDone, inbox>>

(* Original retirement followed by loss of every volatile publication. *)
Retire == Stage("wait", "offline")
Reopen == Stage("offline", "parked")
Service == Rediscover \/ Preliminary \/ BindPage \/ Prompt \/ Report \/ CommitWait \/ Retire \/ Reopen
PageFrame == UNCHANGED <<batch, results, receipts, released, closed, recovered,
                         allowed, ordinary, sourceDone, genuineDone>>
PageNext == (Expire \/ Interrupt \/ Service) /\ PageFrame
Delivery ==
    /\ PageInit /\ [][PageNext]_allVars
    /\ WF_allVars(Expire /\ PageFrame)
    /\ WF_allVars(Service /\ PageFrame)

PageSafety ==
    /\ PreclaimEmpty
    /\ phase["H"] = "held" /\ closed = {"H"} /\ ~sourceDone /\ recovered = {}
    /\ ("F" \in inbox) = ("F" \in carrierDone)
    /\ "H" \in inbox \ consumed
    /\ turn.page \in {{}, {"H"}, {"F"}} /\ turn.page \subseteq inbox
    /\ turn.prompt \in {{}, turn.page}
    /\ turn.stage \in {"prompt", "reported", "wait", "offline"} => turn.prompt = turn.page
    /\ turn.count \in 0..1 /\ (turn.count = 1) = ("F" \in consumed)
    /\ "F" \in consumed => turn.edge = turn.report /\ turn.edge # 0
    /\ turn.stage \in {"bound", "interrupted"} => turn.page \cap consumed = {}
ImmutablePage == [][turn.sid' # turn.sid \/ turn.page' = turn.page]_allVars
NextAdmission == [][(turn.sid' # turn.sid /\ turn.page = {"H"} /\ "F" \in inbox \ consumed)
                     => turn.wait = turn.sid /\ turn.page' = {"F"}]_allVars
Delivered == <> (turn.stage = "prompt" /\ turn.prompt = {"F"})
Wrapped == turn.stage = "prompt" /\ turn.prompt = {"H"} /\ consumed = {"F"}
Handled == <> Wrapped
NoEarlyWrap == ~(Wrapped /\ turn.order = "early")
NoLateWrap == ~(Wrapped /\ turn.order = "late")

(* Independent, drainable source. The first live SID already has its empty
   page. Only F remains. A refused decision changes client control flow,
   leaving all durable data and the admitted page alone. *)
SoleInit ==
    /\ phase = [r \in Runs |-> "cancelling"]
    /\ batch = [r \in Runs |-> 1]
    /\ results = {1} /\ receipts = {1} /\ released = {1}
    /\ closed = {} /\ recovered = {} /\ carrierDone = {}
    /\ inbox = {} /\ consumed = {}
    /\ allowed = TRUE /\ ordinary = FALSE /\ sourceDone = FALSE /\ genuineDone = FALSE
    /\ turn = [stage |-> "prompt", sid |-> 1, page |-> {}, prompt |-> {},
               wait |-> 0, report |-> 0, edge |-> 0, count |-> 0, order |-> "pending",
               pause |-> "open"]

PauseChange ==
    /\ turn.pause # "resumed" /\ ~sourceDone
    /\ turn' = [turn EXCEPT !.pause = IF @ = "open" THEN "paused" ELSE "resumed"]
    /\ UNCHANGED <<phase, carrierDone, inbox, consumed>>
TrustSnapshot == FALSE
IgnorePending == TRUE
ReadyForDone == Active = {} /\ (TrustSnapshot \/ consumed = inbox)
RefuseDone == turn.prompt = {} /\ ~ReadyForDone /\ Stage("prompt", "refused")
CorrectWait ==
    /\ turn.stage = "refused" /\ turn.page = {}
    /\ Active = {"F"} \/ "F" \in inbox \ consumed
    /\ turn' = [turn EXCEPT !.stage = "wait", !.wait = turn.sid]
    /\ UNCHANGED <<phase, carrierDone, inbox, consumed>>
SoleAdmission ==
    /\ turn.pause # "paused"
    /\ \/ /\ inbox # consumed \/ (consumed = {"F"} /\ turn.wait = turn.sid)
          /\ Stage("parked", "queued")
       \/ Preliminary
       \/ /\ turn.stage = "prepared"
          /\ turn' = [turn EXCEPT !.stage = "bound", !.sid = @ + 1,
                       !.page = inbox \ consumed, !.prompt = {}, !.wait = 0]
          /\ UNCHANGED <<phase, carrierDone, inbox, consumed>>
SoleService ==
    /\ RefuseDone \/ CorrectWait \/ Retire \/ Reopen \/ SoleAdmission \/ Prompt
       \/ Report \/ (turn.stage = "reported" /\ CommitWait)
    /\ PageFrame
AcceptDone ==
    /\ turn.stage = "prompt" /\ turn.prompt = {} /\ ReadyForDone
    /\ sourceDone' = TRUE /\ genuineDone' = TRUE
    /\ turn' = [turn EXCEPT !.stage = "done"]
    /\ UNCHANGED <<phase, batch, results, receipts, released, closed, recovered,
                   carrierDone, inbox, consumed, allowed, ordinary>>
SoleNext == ((Expire \/ PauseChange \/ Interrupt) /\ PageFrame) \/ SoleService \/ AcceptDone
            \/ (sourceDone /\ Replay /\ UNCHANGED turn)
Sole ==
    /\ SoleInit /\ [][SoleNext]_allVars
    /\ WF_allVars(Expire /\ PageFrame)
    /\ WF_allVars(PauseChange /\ PageFrame)
    /\ WF_allVars(SoleService \/ AcceptDone)
SoleSafety ==
    /\ PreclaimEmpty
    /\ closed = {} /\ recovered = {}
    /\ (phase["F"] = "finished") = ("F" \in inbox)
    /\ turn.sid \in 1..3 /\ turn.count = Cardinality(consumed)
    /\ "F" \in consumed => turn.edge = 2 /\ turn.report = 2
    /\ sourceDone => turn.sid = 3 /\ turn.page = {} /\ turn.count = 1
PauseFencesAdmission == [][turn.pause # "paused" \/ turn.sid' = turn.sid]_allVars
FinalDecision == <> sourceDone

(* One adopted source after release. AB resumed on SID 1, or C was
   already running when SID 1 adopted. Only C can require a third SID. *)
RepeatHeader == FALSE
StrandWait == FALSE
FaultOn == TRUE
JobInit ==
    /\ phase = [r \in Runs |-> "cancelling"]
    /\ batch = [r \in Runs |-> 1]
    /\ results = {1} /\ receipts = {1} /\ released = {1}
    /\ closed = {} /\ recovered = {} /\ carrierDone = {}
    /\ inbox = {} /\ consumed = {}
    /\ allowed = TRUE /\ ordinary = FALSE /\ sourceDone = FALSE /\ genuineDone = FALSE
    /\ \E old \in BOOLEAN :
        turn = [stage |-> "parked", sid |-> 1, page |-> {}, prompt |-> {},
                wait |-> 0, report |-> 0, edge |-> 0, count |-> 0, order |-> "pending",
                pause |-> "open", job |-> IF old THEN "spent" ELSE "running",
                receipt |-> IF old THEN 1 ELSE 0, header |-> FALSE, lost |-> FALSE]
JobFinish ==
    /\ turn.job = "running" /\ turn.stage \in {"prompt","jobs"}
    /\ turn' = [turn EXCEPT !.job = "terminal"]
    /\ UNCHANGED <<phase, carrierDone, inbox, consumed>>
JobAdmission ==
    /\ turn.pause # "paused"
    /\ \/ Rediscover
       \/ (~StrandWait /\ turn.job = "terminal" /\ Stage("jobs","queued"))
       \/ Preliminary
       \/ /\ turn.stage = "prepared"
          /\ turn' = [turn EXCEPT !.stage = "bound", !.sid = @ + 1,
                       !.page = inbox \ consumed,
                       !.receipt = IF turn.sid = 2 THEN 3 ELSE @,
                       !.header = turn.sid = 2 \/ (RepeatHeader /\ turn.receipt = 1)]
          /\ UNCHANGED <<phase, carrierDone, inbox, consumed>>
JobLoss ==
    /\ turn.sid = 2 /\ ~turn.lost /\ turn.stage \in {"queued", "prepared"}
    /\ turn' = [turn EXCEPT !.stage = "jobs", !.lost = TRUE]
    /\ UNCHANGED <<phase, carrierDone, inbox, consumed>>
JobService ==
    /\ \/ JobAdmission \/ Prompt
       \/ (turn.sid = 2 /\ turn.job # "spent" /\ Stage("prompt","jobs"))
       \/ ((turn.job = "spent" \/ turn.sid = 3) /\ Report)
       \/ (turn.stage = "reported" /\ CommitWait)
    /\ PageFrame
JobNext == ((Expire \/ PauseChange \/ JobFinish \/ JobLoss) /\ PageFrame)
           \/ JobService \/ UNCHANGED allVars
JobSpec ==
    /\ JobInit /\ [][JobNext]_allVars
    /\ WF_allVars(Expire /\ PageFrame) /\ WF_allVars(PauseChange /\ PageFrame)
    /\ WF_allVars(JobFinish /\ PageFrame) /\ WF_allVars(JobService)
JobSafety ==
    /\ turn.sid \in 1..3 /\ turn.count = Cardinality(consumed)
    /\ turn.sid > 1 => turn.page = {"F"} /\ (turn.header = (turn.receipt = turn.sid))
    /\ turn.sid = 2 => turn.receipt = (IF turn.job = "spent" THEN 1 ELSE 0)
    /\ turn.sid = 3 => turn.job = "terminal" /\ turn.receipt = 3
    /\ turn.stage = "jobs" => turn.wait = 0 /\ consumed = {}
    /\ "F" \in consumed => turn.edge = turn.sid /\ turn.report = turn.sid
                          /\ turn.sid = (IF turn.job = "spent" THEN 2 ELSE 3)
JobHandled == <> ("F" \in consumed)

=============================================================================
