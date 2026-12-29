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
             "admissionMismatch","ambiguousOrigin","unknown","badPrefix"}
\* The epoch includes the live outer fanout path and the actual root's
\* Pause generation. A consumed recovery or a definitive no-launch failure
\* can be current. A partial refusal or merely accepted recovery cannot.
Clear == gate \in {"open","restored"}
Ready == due \in Ids /\ Clear /\ wired /\ valid

\* Start the cold case with the sole original delivery already taken.
\* Losing this take models both a drop and a preclaim read failure.
NewAccount == [count |-> 0, first |-> 0, attempt |-> 1, phase |-> "take",
               sticky |-> FALSE, current |-> TRUE, wrong |-> FALSE,
               held |-> FALSE, resumed |-> FALSE, priced |-> 0,
               purpose |-> "original", evidence |-> "complete", rival |-> "none"]
Init == /\ account = NewAccount
        /\ storage \in {[raw |-> v, key |-> "gone", ready |-> FALSE,
                         prepared |-> FALSE, claimed |-> FALSE, wrong |-> FALSE] :
                         v \in {"gone","miss","hit"}}
        /\ due = 1 /\ epoch = 0 /\ sent = Boot /\ retired = Boot
        /\ slot = Empty /\ taken = IF Boot THEN Current ELSE Empty
        /\ prepared = [i \in Ids |-> Empty] /\ claims = [i \in Ids |-> 0] /\ stale = FALSE
        /\ lost = FALSE /\ wired = ~Boot /\ valid = ~Boot /\ page = 0 /\ gate = "open"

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

\* One logical fingerprint. Changing the receipt, join or mail can lose
\* the take even when the actor, task and fingerprint are unchanged.
Owns == account.current /\ account.purpose = "original" /\ account.evidence = "complete"
Available == Owns /\ ~account.held
Fault == /\ account.phase = "take" /\ Available
         /\ \E preparedFault \in BOOLEAN :
              account' = [account EXCEPT !.phase = "debit", !.sticky = preparedFault,
                              !.priced = @+1]
Change == /\ Available /\ account.phase \in {"debit","fail"}
          /\ \/ account' = [account EXCEPT !.current = FALSE]
             \/ \E p \in {"mail","control","join"} :
                    account' = [account EXCEPT !.purpose = p]
             \/ account' = [account EXCEPT !.evidence = "partial"]
Debit == /\ account.phase = "debit" /\ Available
         /\ account' = [account EXCEPT !.count = @+1,
                         !.first = IF @ = 0 THEN account.attempt ELSE @,
                         !.phase = IF account.sticky \/ account.count = 2 THEN "fail" ELSE "retry"]
Duplicate == /\ account.phase \in {"retry","fail"} /\ Available
             /\ account' = account
Retry == /\ account.phase = "retry" /\ Available /\ ~account.sticky
         /\ account' = [account EXCEPT !.phase = "take", !.attempt = @+1]
\* B priced at two. A commits three first. B cannot borrow A's receipt.
PriceRival == /\ Available /\ account.count = 2 /\ account.phase = "take"
              /\ account.rival = "none"
              /\ account' = [account EXCEPT !.rival = "priced"]
LoseDebit == /\ account.rival = "priced" /\ account.count = 3
             /\ account' = [account EXCEPT !.rival = "lost"]
Pause == /\ Available /\ account.phase = "fail" /\ account.count = 3
         /\ ~account.sticky /\ ~account.resumed
         /\ account' = [account EXCEPT !.held = TRUE]
\* Resume republishes a fresh take for the same spent owner. The negative
\* control routes it back to pricing despite the durable third debit.
Resume(fenced) == /\ account.held
                  /\ account' = [account EXCEPT !.held = FALSE, !.resumed = TRUE,
                                  !.phase = IF fenced THEN "fail" ELSE "take",
                                  !.attempt = IF fenced THEN @ ELSE @+1]
Fail == /\ account.phase = "fail" /\ ~account.held /\ (Owns \/ ~FinalFence)
        /\ account' = [account EXCEPT !.phase = "failed", !.wrong = ~Owns]
RefusalNext(fenced) == Fault \/ Change \/ Debit \/ Duplicate \/ Retry \/ Fail
                       \/ PriceRival \/ LoseDebit \/ Pause \/ Resume(fenced)
RefusalSpec ==
    /\ Init
    /\ [][RefusalNext(TRUE) /\ UNCHANGED <<vars, storage>>]_<<vars, account, storage>>
    /\ WF_account(Fault) /\ WF_account(Debit) /\ WF_account(Retry) /\ WF_account(Fail)
    /\ WF_account(Resume(TRUE)) /\ WF_account(LoseDebit)
RepriceSpec ==
    /\ Init
    /\ [][RefusalNext(FALSE) /\ UNCHANGED <<vars, storage>>]_<<vars, account, storage>>
    /\ WF_account(Fault) /\ WF_account(Debit) /\ WF_account(Retry) /\ WF_account(Fail)
    /\ WF_account(Resume(FALSE)) /\ WF_account(LoseDebit)
OnlyOwner == ~account.wrong
BoundedDebit ==
    /\ account.count \in 0..3 /\ account.priced \in 0..3
    /\ account.first = (IF account.count = 0 THEN 0 ELSE 1)
    /\ account.count = (IF account.phase \in {"take","debit"} THEN account.attempt-1 ELSE account.attempt)
    /\ (account.phase \in {"fail","failed"} => account.count = 3 \/ account.sticky)
    /\ (account.sticky => account.phase \notin {"take","retry"})
Stops == <>(~Owns \/ account.phase = "failed")
SpentProgress == account.held ~> (account.resumed /\ (~Owns \/ account.phase = "failed"))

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
SelectReturn == /\ storage.ready /\ ~storage.prepared /\ ~storage.claimed /\ Absent
                /\ storage' = [storage EXCEPT !.prepared = TRUE]
FreshClaim == /\ storage.prepared
              /\ LET win == Absent \/ ~FinalFence
                 IN storage' = [storage EXCEPT !.prepared = FALSE, !.claimed = win,
                                !.wrong = win /\ storage.raw = "hit"]
LookupNext == Install \/ Write \/ Promote \/ SelectReturn \/ FreshClaim
LookupSpec == /\ Init
              /\ [][LookupNext /\ UNCHANGED <<vars, account>>]_<<vars, account, storage>>
              /\ WF_storage(Install) /\ WF_storage(SelectReturn) /\ WF_storage(FreshClaim)
Coverage == storage.ready => (Clean /\ (Absent = (storage.raw # "hit")))
NoFalseClaim == ~storage.wrong
LookupProgress == (<>[](storage.raw # "hit")) => <>storage.claimed
=============================================================================
