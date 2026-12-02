------------------------- MODULE HomeAddressRefresh -------------------------
EXTENDS Naturals, Integers, FiniteSets
CONSTANTS EarlyOpen, EarlyRelease
VARIABLE s
vars == <<s>>
Units == 1..6
TerminalRecords == {"committed", "rolled_back"}

Init == s = [phase |-> "ready", journal |-> "none", members |-> 0,
    leaf |-> 0, rules |-> 0, pending |-> 0, jobs |-> {}, loaded |-> 0,
    target |-> 0, closed |-> FALSE, terminal |-> TRUE, verified |-> 0,
    cancelled |-> FALSE, inviteUsable |-> TRUE, approved |-> TRUE,
    authority |-> 0, rate |-> 0, foreign |-> 0,
    producer |-> FALSE, reaped |-> TRUE, custody |-> TRUE, slot |-> TRUE,
    auth |-> TRUE, expired |-> FALSE, undo |-> FALSE,
    faults |-> 2, renew |-> FALSE,
    reply |-> FALSE, lateWrite |-> FALSE]

Settled == s.reaped /\ ~s.producer /\ s.jobs = {}
MayEffect == s.custody /\ s.slot /\ s.auth /\ ~s.expired
Complete(g) == /\ s.members = IF g = 0 THEN 0 ELSE 11
               /\ s.rules = IF g = 0 THEN 0 ELSE 4
               /\ s.leaf = IF g = 0 \/ ~s.renew THEN 0 ELSE 2
               /\ s.loaded = g /\ s.pending = 0 /\ Settled

Capture == /\ s.phase = "ready" /\ MayEffect
           /\ \E due \in BOOLEAN:
                s' = [s EXCEPT !.phase = "captured", !.journal = "intent",
                    !.undo = TRUE, !.renew = due]
Close == /\ s.phase = "captured" /\ MayEffect
         /\ s' = [s EXCEPT !.phase = "closed", !.closed = TRUE,
             !.terminal = FALSE, !.verified = -1]
Cancel == /\ s.phase = "closed" /\ MayEffect
          /\ s' = [s EXCEPT !.phase = "cancelled", !.cancelled = TRUE,
              !.inviteUsable = FALSE]
Stop == /\ s.phase = "cancelled" /\ MayEffect /\ Settled
        /\ s' = [s EXCEPT !.phase = "stopping", !.jobs = Units, !.target = -1]
SettleUnit(u) == /\ u \in s.jobs
                 /\ s' = [s EXCEPT !.jobs = @ \ {u},
                     !.loaded = IF s.jobs = {u} THEN s.target ELSE s.loaded]
StartNative == /\ s.phase = "stopping" /\ MayEffect /\ Settled
               /\ s' = [s EXCEPT !.phase = IF s.renew THEN "native" ELSE "rules",
                   !.producer = s.renew, !.reaped = ~s.renew]
\* A physical descendant can write after its direct parent dies. It does not
\* inspect the helper's lock or timeout; only positive reaping rules it out.
NativeWrite == /\ s.producer /\ s.leaf < 2
               /\ s' = [s EXCEPT !.leaf = @ + 1,
                   !.lateWrite = @ \/ ~s.custody \/ ~s.slot]
Reap == /\ s.producer /\ (s.leaf = 2 \/ s.phase = "recover")
        /\ s' = [s EXCEPT !.producer = FALSE, !.reaped = TRUE]
NativeDone == /\ s.phase = "native" /\ MayEffect /\ Settled /\ s.leaf = 2
              /\ s' = [s EXCEPT !.phase = "rules"]
RuleEffect == /\ s.phase = "rules" /\ MayEffect /\ Settled /\ s.rules < 4
              /\ s' = [s EXCEPT !.rules = @ + 1]
RulesDone == /\ s.phase = "rules" /\ s.rules = 4 /\ MayEffect /\ Settled
             /\ s' = [s EXCEPT !.phase = "members"]
CreatePending == /\ s.phase \in {"members", "restore"} /\ MayEffect /\ Settled
                 /\ s.pending = 0
                 /\ IF s.phase = "members" THEN s.members < 11
                    ELSE s.members > 0 /\ s.leaf = 0
                 /\ s' = [s EXCEPT !.pending = 1]
WritePending == /\ s.phase \in {"members", "restore"} /\ MayEffect /\ Settled
                /\ s.pending = 1 /\ s' = [s EXCEPT !.pending = 2]
RenameMember == /\ s.phase \in {"members", "restore"} /\ MayEffect /\ Settled
                /\ s.pending = 2
                /\ s' = [s EXCEPT !.pending = 3,
                    !.members = IF s.phase = "members" THEN @ + 1 ELSE @ - 1]
SyncMember == /\ s.phase \in {"members", "restore"} /\ MayEffect /\ Settled
              /\ s.pending = 3 /\ s' = [s EXCEPT !.pending = 0]
StartNew == /\ s.phase = "members" /\ s.members = 11 /\ s.pending = 0
            /\ MayEffect /\ Settled
            /\ s' = [s EXCEPT !.phase = "starting", !.jobs = Units, !.target = 1]
VerifyNew == /\ s.phase = "starting" /\ MayEffect /\ Complete(1)
             /\ s' = [s EXCEPT !.phase = "commit", !.verified = 1]
Commit == /\ s.phase = "commit" /\ MayEffect /\ Complete(1) /\ s.verified = 1
          /\ s' = [s EXCEPT !.phase = "open", !.journal = "committed",
              !.terminal = TRUE, !.undo = FALSE]

\* Fault includes cancellation/deadline, backend death, lost effect/write reply,
\* and a second failure in compensation. It never settles a producer or job.
Fault == /\ s.faults > 0 /\ s.phase \notin {"ready", "done", "retry", "recover"}
         /\ s' = [s EXCEPT !.phase = "recover", !.closed = TRUE, !.auth = FALSE,
             !.expired = TRUE, !.verified = -1, !.faults = @ - 1,
             !.journal = IF s.journal \in TerminalRecords THEN @ ELSE "rollback",
             !.terminal = s.journal \in TerminalRecords]
FreshAuthorization == /\ s.phase = "recover" /\ ~s.auth
                      /\ s' = [s EXCEPT !.auth = TRUE, !.expired = FALSE]
CancelRecovery == /\ s.phase = "recover" /\ MayEffect /\ Settled /\ ~s.cancelled
                  /\ s' = [s EXCEPT !.cancelled = TRUE, !.inviteUsable = FALSE]
Recover == /\ s.phase = "recover" /\ MayEffect /\ Settled /\ s.cancelled
           /\ s' = [s EXCEPT
               !.phase = IF s.journal \in TerminalRecords THEN "reconcile" ELSE "restore",
               !.target = IF s.journal = "committed" THEN 1 ELSE 0,
               !.pending = 0]
RestoreLeaf == /\ s.phase = "restore" /\ MayEffect /\ Settled /\ s.leaf > 0
               /\ s' = [s EXCEPT !.leaf = @ - 1]
RestoreRules == /\ s.phase = "restore" /\ MayEffect /\ Settled
                /\ s.leaf = 0 /\ s.members = 0 /\ s.pending = 0 /\ s.rules > 0
                /\ s' = [s EXCEPT !.rules = @ - 1]
StartOld == /\ s.phase = "restore" /\ MayEffect /\ Settled
            /\ s.leaf = 0 /\ s.members = 0 /\ s.pending = 0 /\ s.rules = 0
            /\ s' = [s EXCEPT !.phase = "old-start", !.jobs = Units, !.target = 0]
VerifyOld == /\ s.phase = "old-start" /\ MayEffect /\ Complete(0)
             /\ s' = [s EXCEPT !.phase = "old-commit", !.verified = 0]
RollbackCommit == /\ s.phase = "old-commit" /\ MayEffect /\ Complete(0) /\ s.verified = 0
                  /\ s' = [s EXCEPT !.phase = "open", !.journal = "rolled_back",
                      !.terminal = TRUE, !.undo = FALSE]
Reconcile == /\ s.phase = "reconcile" /\ MayEffect /\ Complete(s.target)
             /\ s' = [s EXCEPT !.phase = "open", !.verified = s.target]
Open == /\ s.phase = "open" /\ MayEffect /\ s.terminal
        /\ s.journal \in TerminalRecords /\ Complete(s.verified)
        /\ s' = [s EXCEPT !.phase = "done", !.closed = FALSE]
Release == /\ s.phase = "done" /\ s.slot /\ s.terminal /\ Settled /\ s.pending = 0
           /\ s' = [s EXCEPT !.slot = FALSE, !.custody = FALSE]
Reply == /\ s.phase = "done" /\ ~s.slot /\ s.journal = "committed" /\ ~s.reply
         /\ s' = [s EXCEPT !.reply = TRUE]
LostReply == /\ s.phase = "done" /\ ~s.slot /\ ~s.reply /\ s.faults > 0
             /\ s' = [s EXCEPT !.phase = "retry", !.auth = FALSE,
                 !.expired = TRUE, !.faults = @ - 1]
Retry == /\ s.phase = "retry" /\ Settled
         /\ s' = [s EXCEPT !.phase = "reconcile", !.auth = TRUE, !.expired = FALSE,
             !.slot = TRUE, !.custody = TRUE,
             !.target = IF s.journal = "committed" THEN 1 ELSE 0]

UnsafeOpen == /\ EarlyOpen /\ s.phase = "members" /\ s.members = 1
              /\ s' = [s EXCEPT !.closed = FALSE]
UnsafeRelease == /\ EarlyRelease /\ s.producer
                 /\ s' = [s EXCEPT !.slot = FALSE, !.custody = FALSE]
Progress == Capture \/ Close \/ Cancel \/ Stop \/ StartNative \/ NativeDone
    \/ RuleEffect \/ RulesDone \/ CreatePending \/ WritePending \/ RenameMember
    \/ SyncMember \/ StartNew \/ VerifyNew \/ Commit \/ FreshAuthorization
    \/ CancelRecovery \/ Recover \/ RestoreLeaf \/ RestoreRules \/ StartOld
    \/ VerifyOld \/ RollbackCommit \/ Reconcile \/ Open \/ Release \/ Reply \/ Retry
Next == Progress \/ NativeWrite \/ Reap \/ Fault \/ LostReply
    \/ UnsafeOpen \/ UnsafeRelease \/ \E u \in Units: SettleUnit(u)
Spec == Init /\ [][Next]_vars
    /\ WF_vars(Progress) /\ WF_vars(NativeWrite) /\ WF_vars(Reap)
    /\ \A u \in Units: WF_vars(SettleUnit(u))

TypeOK == /\ s.members \in 0..11 /\ s.leaf \in 0..2 /\ s.rules \in 0..4
          /\ s.pending \in 0..3 /\ s.jobs \subseteq Units /\ s.faults \in 0..2
          /\ s.loaded \in {-1, 0, 1} /\ s.target \in {-1, 0, 1}
AdmissionImpliesCompleteVerifiedTerminal == ~s.closed => s.terminal /\ Complete(s.verified)
NoSuccessBeforeCommitAndFreshObservation == s.reply => s.journal = "committed" /\ Complete(1) /\ s.verified = 1
CancelledNeverUsable == s.cancelled => ~s.inviteUsable
StableAuthorityAndRate == s.authority = 0 /\ s.rate = 0 /\ s.approved
OneOwnedMutation == (s.producer \/ s.jobs # {} \/ s.pending # 0) => s.slot /\ s.custody
NoForeignOverwrite == s.foreign = 0
NoEffectAfterCustodyRelease == ~s.lateWrite /\ (s.producer => s.slot /\ s.custody)
CommitDeterminesRecoveryTarget == /\ (s.journal = "committed" => s.members = 11 /\ s.rules = 4)
                                  /\ (s.journal = "rolled_back" => s.members = 0 /\ s.rules = 0 /\ s.leaf = 0)
UndoEvidenceUntilVerifiedTerminal == (~s.terminal /\ s.journal # "none") => s.undo
RecoveryPending == s.phase \in {"recover", "retry", "restore", "old-start", "old-commit", "reconcile"}
VerifiedTerminal == s.phase = "done" /\ ~s.closed /\ s.terminal /\ Complete(s.verified) /\ ~s.slot
Recovers == RecoveryPending ~> VerifiedTerminal
Finishes == <> VerifiedTerminal
=============================================================================
