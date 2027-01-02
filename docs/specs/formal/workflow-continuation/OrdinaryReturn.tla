------------------------- MODULE OrdinaryReturn ---------------------------
EXTENDS Naturals
CONSTANTS Boot, Repair, FinalFence

\* Two successive delegates may look alike. The number stands for the whole
\* dispatch proof. A change of epoch invalidates even the same dispatch.
VARIABLES due, epoch, sent, retired, slot, taken, prepared, claims, stale,
          lost, wired, valid, page, gate, account, storage
vars == <<due, epoch, sent, retired, slot, taken, prepared, claims, stale,
          lost, wired, valid, page, gate>>
Empty == <<0,0>>
Current == <<due,epoch>>
Ids == {1,2}
Messages == {Empty} \cup (Ids \X {0,1})
Controls == {"held","mail","control","busy","changed","ancestor","accepted","partial",
             "admissionMismatch","ambiguousOrigin","unresolvedTwin","unknown","badPrefix"}
\* The epoch includes the live outer fanout path and the actual root's
\* Pause generation. A consumed recovery or a definitive no-launch failure
\* can be current. A partial refusal or merely accepted recovery cannot.
Clear == gate \in {"open","restored"}
Ready == due \in Ids /\ Clear /\ wired /\ valid

\* Start the cold case with the sole original delivery already taken.
\* Losing this take models both a drop and a preclaim read failure.
NewAccount(shape) == [count |-> 0, first |-> 0, attempt |-> 1, phase |-> "take",
               sticky |-> FALSE, current |-> TRUE, wrong |-> FALSE,
               held |-> FALSE, resumed |-> FALSE, priced |-> 0,
               shape |-> shape, purpose |-> shape, evidence |-> "complete",
               rival |-> "none", custody |-> "active", generation |-> 0,
               lost |-> FALSE, effect |-> "none", sampled |-> FALSE, unrelated |-> FALSE,
               debt |-> 0, pending |-> 0, acknowledged |-> 0, claims |-> 0]
Initial(shape) ==
        /\ account = NewAccount(shape)
        /\ storage \in {[raw |-> v, key |-> "gone", ready |-> FALSE,
                         route |-> "idle", user |-> "clear",
                         prepared |-> FALSE, claimed |-> FALSE, wrong |-> FALSE] :
                         v \in {"gone","miss","hit"}}
        /\ due = 1 /\ epoch = 0 /\ sent = Boot /\ retired = Boot
        /\ slot = Empty /\ taken = IF Boot THEN Current ELSE Empty
        /\ prepared = [i \in Ids |-> Empty] /\ claims = [i \in Ids |-> 0] /\ stale = FALSE
        /\ lost = FALSE /\ wired = ~Boot /\ valid = ~Boot /\ page = 0 /\ gate = "open"

Init == Initial("ordinary")

Original == /\ Ready /\ ~sent /\ sent' = TRUE
            /\ slot' = IF slot = Empty THEN Current ELSE slot
            /\ UNCHANGED <<due,epoch,retired,taken,prepared,claims,stale,
                           lost,wired,valid,page,gate>>
Settle == /\ due \in Ids /\ ~retired /\ retired' = TRUE
          /\ UNCHANGED <<due,epoch,sent,slot,taken,prepared,claims,stale,
                         lost,wired,valid,page,gate>>
Wire == /\ Boot /\ lost /\ ~wired /\ wired' = TRUE
        /\ UNCHANGED <<due,epoch,sent,retired,slot,taken,prepared,claims,
                       stale,lost,valid,page,gate>>
Validate == /\ Boot /\ lost /\ ~valid /\ valid' = TRUE
            /\ UNCHANGED <<due,epoch,sent,retired,slot,taken,prepared,claims,
                           stale,lost,wired,page,gate>>

\* One earlier page and one target page. A single boot stops at the high
\* key. Periodic discovery wraps independently of queue service.
Scan == /\ wired /\ valid /\ page < 2
        /\ page' = IF page = 0 THEN 1 ELSE IF Boot THEN 2 ELSE 0
        /\ slot' = IF page = 1 /\ Repair /\ Ready /\ retired /\ slot = Empty
                   THEN Current ELSE slot
        /\ UNCHANGED <<due,epoch,sent,retired,taken,prepared,claims,stale,
                       lost,wired,valid,gate>>
Take == /\ slot # Empty /\ taken = Empty
        /\ taken' = slot /\ slot' = Empty
        /\ UNCHANGED <<due,epoch,sent,retired,prepared,claims,stale,
                       lost,wired,valid,page,gate>>
Lose == /\ taken # Empty /\ ~lost /\ lost' = TRUE /\ taken' = Empty
        /\ UNCHANGED <<due,epoch,sent,retired,slot,prepared,claims,stale,
                       wired,valid,page,gate>>
Prepare(i) == /\ taken # Empty /\ prepared[i] = Empty /\ wired /\ valid
           /\ prepared' = [prepared EXCEPT ![i] = IF Ready /\ taken = Current THEN taken ELSE Empty]
           /\ taken' = Empty
           /\ UNCHANGED <<due,epoch,sent,retired,slot,claims,stale,
                          lost,wired,valid,page,gate>>
\* Commit abstracts the conditional claim, SID, binding, start, snapshot
\* and launch journal. Refusal leaves every one of them unchanged.
Finish(i) == /\ prepared[i] # Empty /\ prepared' = [prepared EXCEPT ![i] = Empty]
          /\ LET exact == Ready /\ prepared[i] = Current
                 commit == due \in Ids /\ Clear /\ (exact \/ ~FinalFence)
             IN /\ stale' = (stale \/ (commit /\ ~exact))
                /\ claims' = IF commit THEN [claims EXCEPT ![prepared[i][1]] = @+1] ELSE claims
                /\ due' = IF commit THEN due+1 ELSE due
                /\ sent' = IF commit THEN FALSE ELSE sent
                /\ retired' = IF commit THEN FALSE ELSE retired
          /\ UNCHANGED <<epoch,slot,taken,lost,wired,valid,page,gate>>
\* A transient veto can arrive between any two periodic actions. Boot
\* progress concerns an already healthy sweep after successful validation.
Veto == /\ ~Boot /\ gate = "open"
        /\ gate' \in Controls
        /\ epoch' = IF gate' \in {"held","changed","ancestor"} THEN 1 ELSE epoch
        /\ UNCHANGED <<due,sent,retired,slot,taken,prepared,claims,stale,
                       lost,wired,valid,page>>
Restore == /\ ~Clear /\ gate' = "restored"
           /\ UNCHANGED <<due,epoch,sent,retired,slot,taken,prepared,claims,
                          stale,lost,wired,valid,page>>
StartWork == \E i \in Ids : Prepare(i)
Next == Original \/ Settle \/ Wire \/ Validate \/ Scan \/ Take \/ Lose
        \/ StartWork \/ (\E i \in Ids : Finish(i)) \/ Veto \/ Restore
Spec == Init /\ [][Next /\ UNCHANGED <<account, storage>>]_<<vars, account, storage>>
        /\ WF_vars(Original) /\ WF_vars(Settle) /\ WF_vars(Scan)
        /\ WF_vars(Wire) /\ WF_vars(Validate) /\ WF_vars(Restore)
        /\ WF_vars(Take) /\ WF_vars(StartWork) /\ (\A i \in Ids : WF_vars(Finish(i)))
        /\ WF_vars(Lose /\ ~wired)
TypeOK == /\ due \in 1..3 /\ epoch \in 0..1 /\ page \in 0..2
          /\ {slot,taken} \subseteq Messages /\ prepared \in [Ids -> Messages]
          /\ {sent,retired,stale,lost,wired,valid} \subseteq BOOLEAN
          /\ gate \in {"open","restored"} \cup Controls
NoStaleClaim == ~stale
ExactlyOnce == \A i \in Ids : claims[i] = (IF i < due THEN 1 ELSE 0)
Progress == <>(due = 3)

\* One accounting key for the entire interval. Same key does not
\* establish membership, absence of mail, custody or authority to retry.
Owns == account.current /\ account.purpose = account.shape /\ account.evidence = "complete"
Available == Owns /\ ~account.held
\* Split the original observation from each effect. A disjoint entry
\* preserves the take. A competing registration or stop can win even
\* after a clean sample, including between debit and conditional failure.
Inspect == /\ account.shape = "retiredChild" /\ Available /\ ~account.sampled
           /\ account.phase \in {"take","prepared","debit","fail"}
           /\ account' = [account EXCEPT !.sampled = TRUE]
Intervene == /\ account.sampled /\ Available /\ ~account.unrelated
             /\ \/ account' = [account EXCEPT !.unrelated = TRUE]
                \/ \E u \in {"conflict","halfRegistered","stop","unknown"} :
                       account' = [account EXCEPT !.evidence = u]
Observed == account.shape # "retiredChild" \/ account.sampled
\* A charge on a cancelled child never seeds its parent's allowance.
SingleDelivery == {"originalOnly","managerFailure","legacyDenial","cancelledLeg","carrierAdmission",
                   "directFeedback","carrierFeedback","soleMismatch","retiredChild","reservedOnly","legacyAction"}
Successful == {"then","fanout","soleMatch"}
Repeatable == account.shape \in Successful
Serviceable == Repeatable /\ Available /\ account.custody = "released" /\ ~account.sticky
               /\ account.count > 0
Change == /\ Available /\ account.phase \notin {"failed","done"}
          /\ \/ account' = [account EXCEPT !.current = FALSE]
             \/ \E p \in {"mail","control","then","fanout"} \ {account.shape} :
                    account' = [account EXCEPT !.purpose = p]
             \/ account' = [account EXCEPT !.evidence = "partial"]
             \/ /\ account.shape = "retiredChild"
                /\ account' = [account EXCEPT !.evidence = "retainedChild"]
             \/ /\ account.shape \in {"soleMismatch","soleMatch","cancelledLeg"}
                /\ account' = [account EXCEPT !.evidence = "replacedMember"]
             \/ /\ account.shape \in {"directFeedback","carrierFeedback","carrierAdmission"}
                /\ account' = [account EXCEPT !.evidence = "incompleteRange"]
Fault == /\ account.phase = "take" /\ Observed /\ Available
         /\ \E preparedFault \in BOOLEAN :
              account' = [account EXCEPT !.phase = "debit", !.sticky = preparedFault,
                              !.priced = @+1, !.sampled = FALSE]
\* Capacity can return before any new fault. A claim still requires the
\* original purpose. A spent take never reaches this action.
Admit == /\ account.phase = "take" /\ Observed /\ Available /\ account.count < 3
         /\ account' = [account EXCEPT !.phase = "prepared", !.priced = @+1, !.sampled = FALSE]
Claim == /\ account.phase = "prepared" /\ Observed /\ Available
         /\ account' = [account EXCEPT !.phase = "done", !.claims = @+1, !.sampled = FALSE]
Debit == /\ account.phase = "debit" /\ Observed /\ Available
         /\ account' = [account EXCEPT !.count = @+1, !.sampled = FALSE,
                         !.first = IF @ = 0 THEN account.attempt ELSE @,
                         !.custody = IF account.sticky THEN "unknown" ELSE "live",
                         !.phase = IF account.sticky \/ account.count = 2 THEN "fail" ELSE "paid"]
Duplicate == /\ account.phase \in {"paid","fail"} /\ Available
             /\ account' = account
\* Same committed debit. Only a successful return releases this take.
\* A lost readback stalls this lifetime. UNKNOWN is never retired here.
Retire == /\ account.phase = "paid" /\ account.custody = "live"
          /\ \E result \in {"released","retained"} :
                account' = [account EXCEPT !.custody = result]
\* B priced at two. A commits three first. B cannot borrow A's receipt.
PriceRival == /\ Available /\ account.count = 2 /\ account.phase = "take"
              /\ account.rival = "none"
              /\ account' = [account EXCEPT !.rival = "priced"]
LoseDebit == /\ account.rival = "priced" /\ account.count = 3
             /\ account' = [account EXCEPT !.rival = "lost"]
\* A hold can defeat a paid failure or invalidate an earlier pending
\* generation. Re-hold once after publication, before acknowledgment.
Pause == /\ Available /\ account.phase \in {"paid","publishing","pending","fail"}
         /\ account.generation = 0 \/ (account.phase = "pending" /\ account.generation = 2)
         /\ account' = [account EXCEPT !.held = TRUE, !.phase = "paid", !.generation = @+1,
                                        !.pending = 0, !.debt = 0, !.effect = "none", !.sampled = FALSE]
Resume == /\ account.held
          /\ account' = [account EXCEPT !.held = FALSE, !.resumed = TRUE,
                          !.generation = @+1, !.debt = account.generation+1]
\* Selection can see a pending generic item left by an independent sweep.
\* A reservation or a withdrawn attempt cannot supply an effect receipt.
\* Scope pins can change after selection and before release credit.
\* A disjoint read preserves the tuple. A same-key read withholds
\* clearance in this view even if the pending observation matched.
ScopeRead == /\ account.shape = "soleMatch" /\ Available /\ ~account.unrelated
             /\ account.phase \in {"publishing","pending"}
             /\ \/ account' = [account EXCEPT !.unrelated = TRUE]
                \/ account' = [account EXCEPT !.evidence = "sameKey"]
BeginPublish == /\ account.phase = "paid" /\ Serviceable
                /\ \E existing \in {account.pending, account.generation+1} :
                       account' = [account EXCEPT !.phase = "publishing", !.pending = existing]
Withdraw == /\ account.phase = "publishing" /\ ~account.lost
            /\ account' = [account EXCEPT !.phase = "paid", !.lost = TRUE]
Publish == /\ account.phase = "publishing" /\ Serviceable
           /\ account' = [account EXCEPT !.phase = "pending", !.pending = account.generation+1,
                           !.effect = IF account.pending = 0 THEN "put" ELSE "match"]
Ack == /\ account.phase = "pending" /\ Serviceable
       /\ account.debt > 0 /\ account.debt = account.generation
       /\ account.pending = account.generation+1 /\ account.effect \in {"put","match"}
       /\ account' = [account EXCEPT !.acknowledged = account.generation, !.debt = 0]
Retake(fenced) ==
    /\ account.phase = "pending" /\ Serviceable /\ account.debt = 0
    /\ account.pending = account.generation+1
    /\ LET spent == account.count = 3 /\ fenced
       IN account' = [account EXCEPT !.phase = IF spent THEN "fail" ELSE "take",
                         !.pending = 0, !.custody = "active", !.effect = "none",
                         !.attempt = IF spent THEN @ ELSE @+1]
Fail == /\ account.phase = "fail" /\ Observed /\ ~account.held /\ (Owns \/ ~FinalFence)
        /\ account' = [account EXCEPT !.phase = "failed", !.sampled = FALSE, !.wrong = ~Owns]
RefusalNext(fenced) == Fault \/ Change \/ Admit \/ Claim \/ Debit \/ Duplicate \/ Retire
                       \/ Inspect \/ Intervene
                       \/ PriceRival \/ LoseDebit \/ Pause \/ Resume \/ BeginPublish \/ Withdraw \/ ScopeRead \/ Publish \/ Ack
                       \/ Retake(fenced) \/ Fail
AccountInit == \E shape \in Successful \cup SingleDelivery : Initial(shape)
AccountFair == /\ WF_account(Fault) /\ WF_account(Debit) /\ WF_account(Claim) /\ WF_account(Fail)
               /\ WF_account(Inspect)
               /\ WF_account(Resume) /\ WF_account(Retire) /\ WF_account(LoseDebit)
               /\ WF_account(BeginPublish) /\ WF_account(Publish) /\ WF_account(Ack)
RefusalSpec ==
    /\ AccountInit
    /\ [][RefusalNext(TRUE) /\ UNCHANGED <<vars, storage>>]_<<vars, account, storage>>
    /\ AccountFair /\ WF_account(Retake(TRUE))
RepriceSpec ==
    /\ AccountInit
    /\ [][RefusalNext(FALSE) /\ UNCHANGED <<vars, storage>>]_<<vars, account, storage>>
    /\ AccountFair /\ WF_account(Retake(FALSE))
OnlyOwner == /\ ~account.wrong
             /\ (account.phase \in {"done","failed"} => Owns)
             /\ (account.sampled => account.phase \in {"take","prepared","debit","fail"})
BoundedDebit ==
    /\ account.count \in 0..3 /\ account.priced \in 0..3
    /\ account.first = (IF account.count = 0 THEN 0 ELSE 1)
    /\ account.count = (IF account.phase \in {"take","debit","prepared","done"}
                         THEN account.attempt-1 ELSE account.attempt)
    /\ account.priced = account.count + (IF account.phase \in {"debit","prepared","done"} THEN 1 ELSE 0)
    /\ (account.phase \in {"fail","failed"} => account.count = 3 \/ account.sticky)
    /\ (account.sticky => account.phase \notin {"take","pending","done"})
PaidDelivery ==
    /\ account.claims = (IF account.phase = "done" THEN 1 ELSE 0)
    /\ (account.pending > 0 => account.count > 0 /\ account.custody = "released"
                                 /\ account.pending = account.generation+1 /\ ~account.held)
    /\ (account.debt > 0 => account.debt = account.generation /\ ~account.held)
    /\ (account.acknowledged > 0 => account.acknowledged =< account.generation)
    /\ (account.resumed /\ ~account.held /\ account.debt = 0 =>
          account.acknowledged = account.generation)
    /\ (account.custody = "retained" => account.phase = "paid")
    /\ (account.custody = "unknown" => account.sticky)
PublicationReceipt ==
    /\ ((account.phase = "pending") = (account.effect \in {"put","match"}))
    /\ (account.effect # "none" => account.pending = account.generation+1)
    /\ (~Repeatable => account.attempt = 1 /\ account.pending = 0 /\ account.acknowledged = 0)
    /\ (account.shape \in SingleDelivery =>
          account.count =< 1 /\ account.priced =< 1 /\ account.effect = "none"
          /\ account.phase \notin {"publishing","pending"})
Unavailable == ~Owns \/ account.custody = "retained"
               \/ (~Repeatable /\ account.phase = "paid")
               \/ (account.custody = "unknown" /\ account.phase = "paid")
Stops == <>(Unavailable \/ account.phase \in {"failed","done"})
SpentProgress == (account.held /\ account.count = 3) ~>
                 (account.resumed /\ (Unavailable \/ account.phase = "failed"))
ServiceProgress == (Serviceable /\ account.phase = "paid") ~>
                   (Unavailable \/ account.phase \in {"failed","done"})

\* One changing audit ID among arbitrarily many unrelated covered misses.
\* A key represents the disjunction of every conflict, including invalid
\* evidence. "gone" includes replacement by a different action. Each move
\* is one commit. A rollback or an ignored write that aborts stutters.
Physical == {"gone","miss","hit"}
Clean == IF storage.raw = "gone" THEN storage.key = "gone"
         ELSE storage.key = storage.raw \/ storage.key = "dirty"
Absent == IF storage.key = "dirty" THEN storage.raw = "miss"
          ELSE storage.key \in {"gone","miss"}
Install == /\ ~storage.ready
           /\ storage' = [storage EXCEPT !.ready = TRUE, !.key = storage.raw]
Write == /\ storage.ready
         /\ \E v \in Physical :
             \/ storage' = [storage EXCEPT !.raw = v, !.key = v]
             \/ storage' = [storage EXCEPT !.raw = v,
                            !.key = IF v = "gone" THEN v ELSE "dirty"]
Promote == /\ storage.ready /\ storage.key = "dirty"
           /\ \E proposed \in {"miss","hit"} :
                /\ proposed = storage.raw \/ ~Repair
                /\ storage' = [storage EXCEPT !.key = proposed]
NativeClear == storage.user # "conflict"
Register == /\ storage.ready /\ storage.user = "clear"
            /\ \E u \in {"conflict","unrelated"} : storage' = [storage EXCEPT !.user = u]
Release == /\ storage.user = "conflict"
           /\ storage' = [storage EXCEPT !.user = "retired"]
SelectReturn == /\ storage.ready /\ ~storage.prepared /\ ~storage.claimed /\ Absent
                /\ storage.route = "idle" /\ NativeClear
                /\ storage' = [storage EXCEPT !.route = "selected"]
\* Only the loop registration check belongs to the actual put. The
\* roster and physical proof are checked afresh inside both writers.
PutReturn == /\ storage.route = "selected"
             /\ storage' = [storage EXCEPT !.route = IF NativeClear THEN "queued" ELSE "idle"]
StageReturn == /\ storage.route = "queued"
               /\ LET stage == NativeClear /\ Absent
                  IN storage' = [storage EXCEPT !.route = "idle", !.prepared = stage,
                                  !.wrong = stage /\ (storage.user = "conflict" \/ storage.raw = "hit")]
FreshClaim == /\ storage.prepared
              /\ LET win == (NativeClear /\ Absent) \/ ~FinalFence
                 IN storage' = [storage EXCEPT !.prepared = FALSE, !.claimed = win,
                                !.wrong = win /\ (storage.raw = "hit" \/ storage.user = "conflict")]
LookupNext == Install \/ Write \/ Promote \/ Register \/ Release
              \/ SelectReturn \/ PutReturn \/ StageReturn \/ FreshClaim
LookupSpec == /\ Init
              /\ [][LookupNext /\ UNCHANGED <<vars, account>>]_<<vars, account, storage>>
              /\ WF_storage(Install) /\ WF_storage(SelectReturn) /\ WF_storage(FreshClaim)
              /\ WF_storage(PutReturn) /\ WF_storage(StageReturn) /\ WF_storage(Release)
Coverage == storage.ready => (Clean /\ (Absent = (storage.raw # "hit")))
NoFalseClaim == ~storage.wrong
LookupProgress == (<>[](storage.raw # "hit")) => <>storage.claimed
=============================================================================
