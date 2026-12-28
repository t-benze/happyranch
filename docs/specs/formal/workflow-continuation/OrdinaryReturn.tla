------------------------- MODULE OrdinaryReturn ---------------------------
EXTENDS Naturals
CONSTANTS Boot, Repair, FinalFence

\* Two successive delegates may look alike. The number stands for the whole
\* dispatch proof. A change of epoch invalidates even the same dispatch.
VARIABLES due, epoch, sent, retired, slot, taken, prepared, claims, stale,
          lost, wired, valid, page, gate
vars == <<due, epoch, sent, retired, slot, taken, prepared, claims, stale,
          lost, wired, valid, page, gate>>
Empty == <<0,0>>
Current == <<due,epoch>>
Ids == {1,2}
Messages == {Empty} \cup (Ids \X {0,1})
Clear == gate \in {"open","restored"}
Ready == due \in Ids /\ Clear /\ wired /\ valid

\* Start the cold case with the sole original delivery already taken.
\* Losing this take models both a drop and a preclaim read failure.
Init == /\ due = 1 /\ epoch = 0 /\ sent = Boot /\ retired = Boot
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
        /\ gate' \in {"held","mail","busy","changed"}
        /\ epoch' = IF gate' \in {"held","changed"} THEN 1 ELSE epoch
        /\ UNCHANGED <<due,sent,retired,slot,taken,prepared,claims,stale,
                       lost,wired,valid,page>>
Restore == /\ ~Clear /\ gate' = "restored"
           /\ UNCHANGED <<due,epoch,sent,retired,slot,taken,prepared,claims,
                          stale,lost,wired,valid,page>>
StartWork == \E i \in Ids : Prepare(i)
Next == Original \/ Settle \/ Wire \/ Validate \/ Scan \/ Take \/ Lose
        \/ StartWork \/ (\E i \in Ids : Finish(i)) \/ Veto \/ Restore
Spec == Init /\ [][Next]_vars
        /\ WF_vars(Original) /\ WF_vars(Settle) /\ WF_vars(Scan)
        /\ WF_vars(Wire) /\ WF_vars(Validate) /\ WF_vars(Restore)
        /\ WF_vars(Take) /\ WF_vars(StartWork) /\ (\A i \in Ids : WF_vars(Finish(i)))
        /\ WF_vars(Lose /\ ~wired)
TypeOK == /\ due \in 1..3 /\ epoch \in 0..1 /\ page \in 0..2
          /\ {slot,taken} \subseteq Messages /\ prepared \in [Ids -> Messages]
          /\ {sent,retired,stale,lost,wired,valid} \subseteq BOOLEAN
          /\ gate \in {"open","restored","held","mail","busy","changed"}
NoStaleClaim == ~stale
ExactlyOnce == \A i \in Ids : claims[i] = (IF i < due THEN 1 ELSE 0)
Progress == <>(due = 3)
=============================================================================
