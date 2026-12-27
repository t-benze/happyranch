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
        /\ settlement = [stage |-> 0, path |-> 0, epoch |-> None]
        /\ observed = None /\ tried = FALSE /\ resumed = FALSE
        /\ old = [writer |-> 0, path |-> 0, epoch |-> None, anchor |-> None]
\* 1 and 3 are intent for launches 1 and 2. 2 and 4 are abandoned.
Consistent == ~pending /\ intent = witness
Vacant == Consistent /\ intent \in {0,2,4} /\ ~release
Available == lock = 0 /\ (~StableParent \/ old.writer = 0 \/ resumed)
Capture == /\ Vacant /\ snapshot = 0
           /\ snapshot' = intent + 1
           /\ UNCHANGED <<lock,intent,witness,pending,release,lost,bad,observed>>
EnterRelease == /\ Available /\ snapshot > 0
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
\* With var/lib still exclusive, publish the staged, locked inode 1.
\* If an independent directory 2 appeared, do not adopt it or proceed.
First == /\ directory = 0 /\ lock = 3
         /\ directory' \in {1,2}
         /\ origin' = IF directory' = 1 THEN "created" ELSE "raced"
         /\ lock' = IF directory' = 1 \/ ~PinDirectory THEN 3 ELSE 0
         /\ snapshot' = IF lock' = 3 THEN snapshot ELSE 0
         /\ bad' = (bad \/ (directory' = 2 /\ lock' = 3))
         /\ UNCHANGED <<intent,witness,pending,release,lost,observed,old,tried,resumed,settlement>>
Valid(path,seen,anchor) == seen # None /\ seen = anchor /\ (~PinDirectory \/ path = directory)
PublishRelease == /\ lock = 3 /\ Valid(directory,observed,witness)
                  /\ settlement' = [stage |-> 1, path |-> directory, epoch |-> observed]
                  /\ release' = TRUE /\ lock' = 0 /\ snapshot' = 0 /\ observed' = None
                  /\ bad' = (bad \/ ~Vacant \/ snapshot # intent + 1)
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
Crash == /\ lock # 0 /\ lock' = 0 /\ lost' = TRUE /\ observed' = None
         /\ UNCHANGED <<intent,witness,pending,release,snapshot,bad>>
Stable == PublishRelease \/ ((Capture \/ EnterRelease \/ EnterSource(1) \/ EnterSource(2)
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
\* Observe the log tail (1), append (2), return from sync (3), validate
\* the reply (4), deliver (5). Loss at any cut settles uncertain (6).
Outstanding == settlement.stage \in 1..4
SettledOwner == settlement.path = directory /\ settlement.epoch = intent /\ Consistent
ReplaceDuringSettlement ==
    /\ Outstanding /\ directory = 1 /\ directory' = 2
    /\ UNCHANGED <<lock,intent,witness,pending,release,snapshot,lost,bad,observed,old,
                   tried,resumed,origin,settlement>>
Advance ==
    /\ Outstanding
    /\ LET use == ~PinDirectory \/ SettledOwner IN
       /\ settlement' = [settlement EXCEPT !.stage = IF use THEN @ + 1 ELSE 6]
       /\ bad' = (bad \/ (use /\ ~SettledOwner))
    /\ UNCHANGED <<lock,intent,witness,pending,release,snapshot,lost,directory,observed,old,
                   tried,resumed,origin>>
Next == First \/ Advance \/ ReplaceDuringSettlement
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
NoLateReply == settlement.stage = 5 => SettledOwner
NoLossRefusal == ~(settlement.stage = 6 /\ settlement.epoch = 2)
NoRecovery == ~(lost /\ intent = 4 /\ release)
NoResidue == ~(lost /\ lock = 0 /\ intent # witness)
=============================================================================
