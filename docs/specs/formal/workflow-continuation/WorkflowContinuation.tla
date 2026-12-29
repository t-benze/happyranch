------------------------ MODULE WorkflowContinuation ------------------------
EXTENDS Naturals, FiniteSets, TLC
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

\* Independent refinement of one ordinary obligation with a consumed
\* recovery. A roster miss leaves selection to the same receipt on boot.
JoinInit == handoff \in {
    [kind |-> k, phase |-> "select", busy |-> b, current |-> TRUE,
     sibling |-> s, advanced |-> 0, claims |-> 0, stale |-> FALSE] :
    k \in {"then","mismatch","rollback","fanout"}, b \in BOOLEAN, s \in BOOLEAN}
BootRetry == /\ handoff.busy /\ handoff.phase = "select"
             /\ handoff' = [handoff EXCEPT !.busy = FALSE]
Select == /\ ~handoff.busy /\ handoff.phase = "select" /\ handoff.current
          /\ handoff' = [handoff EXCEPT !.phase = "effect"]
\* Independent winner between selection and CAS, or rollback and clear.
Displace == /\ handoff.current /\ handoff.phase \in {"effect","clear","wake"}
            /\ handoff' = [handoff EXCEPT !.current = FALSE]
Effect(fence) ==
    /\ handoff.phase = "effect" /\ (handoff.current \/ ~fence)
    /\ handoff' = [handoff EXCEPT
         !.stale = ~handoff.current,
         !.advanced = IF handoff.kind = "then" THEN @+1 ELSE @,
         !.phase = CASE handoff.kind = "then" -> "nextLeg"
                     [] handoff.kind = "fanout" -> "siblings"
                     [] OTHER -> "clear"]
LandLeg == /\ handoff.phase = "nextLeg"
           /\ handoff' = [handoff EXCEPT !.phase = "clear"]
LandSibling == /\ handoff.kind = "fanout" /\ ~handoff.sibling
               /\ handoff' = [handoff EXCEPT !.sibling = TRUE]
ReadyToWake(fence) ==
    /\ handoff.phase = "clear" \/ (handoff.phase = "siblings" /\ handoff.sibling)
    /\ handoff.current \/ ~fence
    /\ handoff' = [handoff EXCEPT !.phase = "wake", !.stale = ~handoff.current]
JoinClaim(fence) == /\ handoff.phase = "wake" /\ (handoff.current \/ ~fence)
                    /\ handoff' = [handoff EXCEPT !.phase = "done", !.claims = @+1,
                                    !.stale = ~handoff.current]
Serve(fence) == BootRetry \/ Select \/ Effect(fence) \/ LandLeg \/ LandSibling
                \/ ReadyToWake(fence) \/ JoinClaim(fence)
JoinSpec ==
    /\ Init /\ JoinInit
    /\ [][(Serve(TRUE) \/ Displace) /\ UNCHANGED vars]_<<vars,handoff>>
    /\ WF_handoff(Serve(TRUE))
UncheckedJoin ==
    /\ Init /\ JoinInit
    /\ [][(Serve(FALSE) \/ Displace) /\ UNCHANGED vars]_<<vars,handoff>>
    /\ WF_handoff(Serve(FALSE))
JoinOwner ==
    /\ ~handoff.stale /\ handoff.advanced \in 0..1 /\ handoff.claims \in 0..1
    /\ (handoff.advanced = 1 => handoff.kind = "then")
    /\ (handoff.phase \in {"wake","done"} =>
        /\ (handoff.kind = "then" => handoff.advanced = 1)
        /\ (handoff.kind = "fanout" => handoff.sibling))
JoinProgress == <>(~handoff.current \/ handoff.claims = 1)
=============================================================================
