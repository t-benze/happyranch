-------------------------- MODULE SourceOwnership ---------------------------
EXTENDS Naturals
CONSTANTS Recheck, PinDirectory, StableParent
\* T1 after SourceHome.Health. Two individually authorized launch identities.
\* 0 denotes absence. A pending file or unequal witness blocks both modes.
VARIABLES lock, intent, witness, pending, release, snapshot, lost, bad,
          directory, observed, old, tried, resumed, origin, settlement
vars == <<lock,intent,witness,pending,release,snapshot,lost,bad,
          directory,observed,old,tried,resumed,origin,settlement>>
None == 5
Init == /\ lock = 0 /\ intent = 0 /\ witness = 0 /\ pending = FALSE
        /\ release = FALSE /\ snapshot = 0 /\ lost = FALSE /\ bad = FALSE
        /\ directory \in {0,1} /\ origin = IF directory = 0 THEN "absent" ELSE "existing"
        /\ settlement = [stage |-> 0, child |-> 0, cut |-> 0, expired |-> 0,
                          path |-> 0, epoch |-> None, callerLoss |-> 0, replies |-> 0]
        /\ observed = None /\ tried = FALSE /\ resumed = FALSE
        /\ old = [writer |-> 0, path |-> 0, epoch |-> None, anchor |-> None]
\* 1 and 3 are intent for launches 1 and 2. 2 and 4 are abandoned.
Consistent == ~pending /\ intent = witness
Vacant == Consistent /\ intent \in {0,2,4} /\ ~release
Available == lock = 0 /\ (~StableParent \/ old.writer = 0 \/ resumed)
Capture == /\ Vacant /\ snapshot = 0
           /\ snapshot' = intent + 1
           /\ UNCHANGED <<lock,intent,witness,pending,release,lost,bad,observed>>
EnterRelease == /\ origin # "refused" /\ settlement.stage \in {0,7} /\ Available /\ snapshot > 0
                /\ (~Recheck \/ (Vacant /\ snapshot = intent + 1))
                /\ lock' = 3
                /\ UNCHANGED <<intent,witness,pending,release,snapshot,lost,bad,observed>>
EnterSource(n) == /\ directory # 0 /\ Available /\ Consistent /\ ~release
                  /\ intent \in {2*n-2, 2*n-1}
                  /\ lock' = n
                  /\ UNCHANGED <<intent,witness,pending,release,snapshot,lost,bad,observed>>
\* The record was read from the locked description. Its witness and the
\* final literal path check are still outstanding. 5 can never be an epoch.
Observe == /\ directory # 0 /\ lock # 0 /\ observed = None /\ Consistent
           /\ observed' = intent
           /\ UNCHANGED <<lock,intent,witness,pending,release,snapshot,lost,bad>>
\* The parent stays exclusive. A foreign stage can appear before the
\* open, or after the locked stage has been synced. A destination race
\* is separate. None of these failures grants permission to clean up.
Staging == origin \in {"made","substituted","synced","swapped","adopted"}
Stage ==
    /\ directory = 0 /\ lock = 3
    /\ \/ /\ origin = "absent" /\ origin' = "made"
       \/ /\ origin = "made" /\ origin' \in {"substituted","synced"}
       \/ /\ origin = "substituted" /\ origin' = IF PinDirectory THEN "refused" ELSE "adopted"
       \/ /\ origin = "synced" /\ origin' = "swapped"
    /\ lock' = IF origin' = "refused" THEN 0 ELSE 3
    /\ UNCHANGED <<directory,intent,witness,pending,release,lost,bad,snapshot,
                   observed,old,tried,resumed,settlement>>
First ==
    /\ directory = 0 /\ lock = 3 /\ origin \in {"synced","swapped","adopted"}
    /\ origin' \in IF origin = "synced" THEN {"created","raced"}
                  ELSE IF PinDirectory THEN {"refused"}
                  ELSE IF origin = "adopted" THEN {"foreignOpen"} ELSE {"foreignSync"}
    /\ directory' = CASE origin' = "created" -> 1 [] origin' = "refused" -> 0 [] OTHER -> 2
    /\ lock' = IF origin' = "refused" \/ (origin' = "raced" /\ PinDirectory) THEN 0 ELSE 3
    /\ snapshot' = IF lock' = 3 THEN snapshot ELSE 0
    /\ bad' = (bad \/ (directory' = 2 /\ lock' = 3))
    /\ UNCHANGED <<intent,witness,pending,release,lost,observed,old,tried,resumed,settlement>>
Valid(path,seen,anchor) == seen # None /\ seen = anchor /\ (~PinDirectory \/ path = directory)
\* The helper releases admission (7). EnterRelease takes a new flock.
\* Check that lock before the holder's first write (8), then the producer
\* checks again at publication. Never replace the admitted tuple.
Admit == /\ lock = 3 /\ settlement.stage = 0 /\ Valid(directory,observed,witness)
         /\ settlement' = [settlement EXCEPT !.stage = 7, !.path = directory, !.epoch = observed]
         /\ lock' = 0 /\ observed' = None
         /\ UNCHANGED <<intent,witness,pending,release,lost,bad,snapshot>>
SettledOwner == settlement.path = directory /\ settlement.epoch = intent /\ Consistent
ChildUse ==
    /\ lock = 3 /\ settlement.stage = 7 /\ Valid(directory,observed,witness)
    /\ LET use == ~PinDirectory \/ SettledOwner IN
       /\ settlement' = [settlement EXCEPT !.stage = IF use THEN 8 ELSE 6,
                                             !.child = IF use THEN directory ELSE 0]
       /\ lock' = IF use THEN 3 ELSE 0
       /\ observed' = IF use THEN observed ELSE None
       /\ bad' = (bad \/ (use /\ ~SettledOwner))
    /\ UNCHANGED <<intent,witness,pending,release,lost,snapshot>>
PublishRelease == /\ lock = 3 /\ settlement.stage = 8 /\ Valid(directory,observed,witness)
                  /\ settlement' = [settlement EXCEPT !.stage = 9]
                  /\ release' = TRUE /\ lock' = 0 /\ snapshot' = 0 /\ observed' = None
                  /\ bad' = (bad \/ ~SettledOwner \/ ~Vacant \/ snapshot # intent + 1)
                  /\ UNCHANGED <<intent,witness,pending,lost>>
Prepare == /\ lock \in {1,2} /\ Valid(directory,observed,witness) /\ Consistent
           /\ pending' = TRUE /\ observed' = None
           /\ UNCHANGED <<lock,intent,witness,release,snapshot,lost,bad>>
Rename == /\ lock \in {1,2} /\ pending
          /\ bad' = (bad \/ release \/ intent \notin {2*lock-2,2*lock-1})
          /\ intent' = intent + 1 /\ pending' = FALSE
          /\ UNCHANGED <<lock,witness,release,snapshot,lost,observed>>
Commit == /\ lock \in {1,2} /\ intent # witness
          /\ witness' = intent /\ lock' = 0
          /\ UNCHANGED <<intent,pending,release,snapshot,lost,bad,observed>>
Crash == /\ lock # 0 /\ ~Staging /\ settlement.stage # 8 /\ lock' = 0 /\ lost' = TRUE /\ observed' = None
         /\ UNCHANGED <<intent,witness,pending,release,snapshot,bad>>
Stable == Admit \/ ChildUse \/ PublishRelease \/ ((Capture \/ EnterRelease \/ EnterSource(1) \/ EnterSource(2)
        \/ Observe \/ Prepare \/ Rename \/ Commit \/ Crash) /\ UNCHANGED settlement)
\* One replacement preserves the pair, including an abandoned generation.
\* The original description and its independent witness still refer to 1.
Displace == /\ directory = 1 /\ lock # 0 /\ observed # None /\ Consistent
            /\ old' = [writer |-> lock, path |-> directory, epoch |-> observed, anchor |-> witness]
            /\ directory' = 2 /\ lock' = 0 /\ observed' = None /\ snapshot' = 0
            /\ UNCHANGED <<intent,witness,pending,release,lost,bad,tried,resumed>>
Contend == /\ old.writer # 0 /\ ~resumed /\ ~tried /\ Vacant /\ lock = 0
           /\ tried' = TRUE
           /\ UNCHANGED <<lock,intent,witness,pending,release,snapshot,lost,bad,
                          directory,observed,old,resumed>>
\* Final use reads the detached witness (unchanged). Without a literal
\* comparison even a matching retired epoch can open a secret or create
\* a pending file. The parent alone cannot prevent this obsolete use.
Resume == /\ old.writer # 0 /\ ~resumed /\ resumed' = TRUE
          /\ UNCHANGED <<lock,snapshot,lost,pending,directory,observed,old,tried>>
          /\ IF Valid(old.path,old.epoch,old.anchor)
             THEN /\ bad' = (bad \/ old.path # directory \/ intent # old.epoch)
                  /\ release' = (release \/ old.writer = 3)
                  /\ intent' = IF old.writer = 3 THEN intent ELSE old.epoch + 1
                  /\ witness' = IF old.writer = 3 THEN witness ELSE intent'
             ELSE UNCHANGED <<release,intent,witness,bad>>
\* A release operation is admitted. Return from lineage (9), acquire
\* the issuer lock and read (10), create and sync pending (11), publish.
\* Observe the audit tail (1), append (2), sync (3), validate (4),
\* construct (12), recheck UID (13), commit the invite attempt (5).
\* 6 is refusal or uncertainty before an invite attempt, 14 failed transport.
Outstanding == settlement.stage \in (1..4 \cup 9..13)
\* The matching signal can run during the final owner read or after
\* committing the attempt. A blocked callback misses the first ordering.
CheckCaller == TRUE
BlockCallback == FALSE
CallerLoss ==
    /\ settlement.stage \in {13,5} /\ settlement.callerLoss = 0
    /\ settlement' = [settlement EXCEPT !.callerLoss = settlement.stage]
    /\ UNCHANGED <<lock,intent,witness,pending,release,snapshot,lost,bad,directory,
                   observed,old,tried,resumed,origin>>
TransportFailure ==
    /\ settlement.stage = 5
    /\ settlement' = [settlement EXCEPT !.stage = 14]
    /\ UNCHANGED <<lock,intent,witness,pending,release,snapshot,lost,bad,directory,
                   observed,old,tried,resumed,origin>>
\* A single original deadline. No transition refreshes the budget.
CheckDeadline == TRUE
IgnoreDeadline == FALSE
Expire == /\ Outstanding /\ settlement.expired = 0
          /\ settlement' = [settlement EXCEPT !.expired = settlement.stage]
          /\ UNCHANGED <<lock,intent,witness,pending,release,snapshot,lost,bad,directory,
                         observed,old,tried,resumed,origin>>
ReplaceDuringSettlement ==
    /\ (Outstanding \/ (settlement.stage = 7 /\ lock = 0 /\ Consistent)) /\ directory = 1 /\ directory' = 2
    /\ settlement' = [settlement EXCEPT !.cut = settlement.stage]
    /\ UNCHANGED <<lock,intent,witness,pending,release,snapshot,lost,bad,observed,old,
                   tried,resumed,origin>>
Advance ==
    /\ Outstanding
    /\ LET inTime == settlement.expired = 0
           use == (~PinDirectory \/ SettledOwner) /\ (~CheckDeadline \/ inTime)
                  /\ (~CheckCaller \/ settlement.callerLoss = 0)
           next == CASE settlement.stage = 11 -> 1
                     [] settlement.stage = 4 -> 12
                     [] settlement.stage = 13 -> 5
                     [] OTHER -> settlement.stage + 1
       IN /\ settlement' = [settlement EXCEPT !.stage = IF use THEN next ELSE 6,
                    \* At the final decision commit one invite or one closed error.
                    !.replies = IF settlement.stage = 13 THEN @ + 1 ELSE @]
          /\ bad' = (bad \/ (use /\ (~SettledOwner \/ ~inTime)))
    /\ UNCHANGED <<lock,intent,witness,pending,release,snapshot,lost,directory,observed,old,
                   tried,resumed,origin>>
Next == CallerLoss \/ TransportFailure \/ Stage \/ First \/ Advance \/ ReplaceDuringSettlement \/ Expire
        \/ (Stable /\ UNCHANGED <<directory,old,tried,resumed,origin>>)
        \/ ((Displace \/ Contend \/ Resume) /\ UNCHANGED <<origin,settlement>>)
Spec == Init /\ [][Next]_vars /\ WF_vars(Next)
Exclusive == release => (Consistent /\ intent \in {0,2,4})
NoForeignOrStale == ~bad /\ intent <= 4
Blocked == (lock = 0 /\ ~Consistent) => ~ENABLED Stable
ParentExclusion == (old.writer # 0 /\ ~resumed) => lock = 0
NoDualAuthority == ~(release /\ intent \in {1,3} /\ witness = intent)
NoRetiredOverlap == ~(release /\ intent = 3 /\ witness = 3)
NoRetiredUse == ~(bad /\ old.writer = 3 /\ old.epoch = 2 /\ resumed)
NoStaleSourceResume == ~(tried /\ resumed /\ old.writer = 2 /\ old.epoch = 2 /\ release)
NoStaleReleaseResume == ~(tried /\ resumed /\ old.writer = 3 /\ old.epoch = 2 /\ intent = 3 /\ witness = 3)
NoFirstSuccess == ~(origin = "created" /\ ~lost /\ directory = 1 /\ settlement.stage = 5)
NoAdoption == ~(origin = "raced" /\ bad)
NoForeignOpen == origin # "foreignOpen"
NoForeignSync == origin # "foreignSync"
NoChildAdoption == ~(settlement.stage = 8 /\ settlement.epoch = 2 /\ settlement.child # settlement.path)
NoChildRefusal == ~(settlement.stage = 6 /\ settlement.epoch = 2 /\ ~release /\ directory = 2)
NoCallerSend == settlement.callerLoss = 13 => settlement.stage \notin {5,14}
SingleReply == /\ settlement.replies <= 1
               /\ (settlement.stage \in {5,14} \/ (settlement.stage = 6 /\ settlement.callerLoss = 13))
                  => settlement.replies = 1
NoCallerRefusal == ~(settlement.stage = 6 /\ settlement.callerLoss = 13 /\ SettledOwner
                     /\ settlement.expired = 0 /\ settlement.replies = 1)
NoFailedAttempt == ~(settlement.stage = 14 /\ settlement.callerLoss = 5 /\ settlement.replies = 1)
NoLateReply == settlement.stage = 5 => SettledOwner
NoFinalDelivery == ~(settlement.stage = 5 /\ settlement.cut = 4)
NoStaleLock == ~(settlement.cut = 9 /\ settlement.stage = 10)
NoStaleJournal == ~(settlement.cut = 11 /\ settlement.stage = 1)
NoStaleSend == ~(settlement.cut = 12 /\ settlement.stage = 5)
NoExpiredSend == ~(settlement.expired = 12 /\ settlement.stage = 5)
NoDeadlineRefusal == ~(settlement.expired = 12 /\ settlement.cut = 0 /\ settlement.stage = 6)
NoJournalRefusal == ~(settlement.cut = 11 /\ settlement.expired = 0 /\ settlement.stage = 6)
NoLossRefusal == ~(settlement.stage = 6 /\ settlement.epoch = 2 /\ settlement.cut = 1)
NoRecovery == ~(lost /\ intent = 4 /\ release)
NoResidue == ~(lost /\ lock = 0 /\ intent # witness)
=============================================================================
