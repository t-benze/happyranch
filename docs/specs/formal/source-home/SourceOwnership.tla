-------------------------- MODULE SourceOwnership ---------------------------
EXTENDS Naturals
CONSTANTS Recheck, PinDirectory
\* T1 after SourceHome.Health. Two individually authorized launch identities.
\* 0 denotes absence. A pending file or unequal witness blocks both modes.
VARIABLES lock, intent, witness, pending, release, snapshot, lost, bad, displaced
vars == <<lock, intent, witness, pending, release, snapshot, lost, bad, displaced>>
Init == /\ lock = 0 /\ intent = 0 /\ witness = 0 /\ pending = FALSE
        /\ release = FALSE /\ snapshot = 0 /\ lost = FALSE /\ bad = FALSE /\ displaced = 0
\* 1 and 3 are intent for launches 1 and 2. 2 and 4 are abandoned.
Consistent == ~pending /\ intent = witness
Vacant == Consistent /\ intent \in {0,2,4} /\ ~release
Capture == /\ Vacant /\ snapshot = 0
           /\ snapshot' = intent + 1
           /\ UNCHANGED <<lock,intent,witness,pending,release,lost,bad>>
EnterRelease == /\ lock = 0 /\ snapshot > 0
                /\ (~Recheck \/ (Vacant /\ snapshot = intent + 1))
                /\ lock' = 3
                /\ UNCHANGED <<intent,witness,pending,release,snapshot,lost,bad>>
PublishRelease == /\ lock = 3
                  /\ release' = TRUE /\ lock' = 0 /\ snapshot' = 0
                  /\ bad' = (bad \/ ~Vacant \/ snapshot # intent + 1)
                  /\ UNCHANGED <<intent,witness,pending,lost>>
EnterSource(n) == /\ lock = 0 /\ Consistent /\ ~release
                  /\ intent \in {2*n-2, 2*n-1}
                  /\ lock' = n
                  /\ UNCHANGED <<intent,witness,pending,release,snapshot,lost,bad>>
Prepare == /\ lock \in {1,2} /\ Consistent /\ pending' = TRUE
           /\ UNCHANGED <<lock,intent,witness,release,snapshot,lost,bad>>
Rename == /\ lock \in {1,2} /\ pending
          /\ bad' = (bad \/ release \/ intent \notin {2*lock-2,2*lock-1})
          /\ intent' = intent + 1 /\ pending' = FALSE
          /\ UNCHANGED <<lock,witness,release,snapshot,lost>>
Commit == /\ lock \in {1,2} /\ intent # witness
          /\ witness' = intent /\ lock' = 0
          /\ UNCHANGED <<intent,pending,release,snapshot,lost,bad>>
Crash == /\ lock # 0 /\ lock' = 0 /\ lost' = TRUE
         /\ UNCHANGED <<intent,witness,pending,release,snapshot,bad>>
Stable == Capture \/ EnterRelease \/ PublishRelease \/ EnterSource(1) \/ EnterSource(2)
        \/ Prepare \/ Rename \/ Commit \/ Crash
\* One administrative replacement before first durable authority. The old
\* descriptor is still locked. The new inode starts empty, independently
\* lockable. No rollback of an already committed pair is assumed.
Displace == /\ lock # 0 /\ displaced = 0 /\ witness = 0 /\ ~release
            /\ displaced' = lock /\ lock' = 0
            /\ intent' = 0 /\ pending' = FALSE /\ snapshot' = 0
            /\ UNCHANGED <<witness,release,lost,bad>>
\* Resume after blocking verification or before a publication. An unchecked
\* writer can deposit authority on the replacement even after its rival wins.
Resume == /\ displaced \in {1,2,3}
          /\ displaced' = IF displaced = 3 THEN 5 ELSE 4
          /\ UNCHANGED <<lock,snapshot,lost,pending>>
          /\ IF PinDirectory THEN UNCHANGED <<release,intent,witness,bad>>
             ELSE /\ bad' = TRUE
                  /\ release' = (release \/ displaced = 3)
                  /\ intent' = IF displaced = 3 THEN intent ELSE 2*displaced - 1
                  /\ witness' = IF displaced = 3 THEN witness ELSE intent'
Next == (Stable /\ UNCHANGED displaced) \/ Displace \/ Resume
Spec == Init /\ [][Next]_vars /\ WF_vars(Next)
Exclusive == release => (Consistent /\ intent \in {0,2,4})
NoForeignOrStale == ~bad /\ intent <= 4
Blocked == (lock = 0 /\ ~Consistent) => ~ENABLED Stable
NoDualAuthority == ~(release /\ intent = 1 /\ witness = 1)
NoStaleSourceResume == ~(displaced = 4 /\ release)
NoStaleReleaseResume == ~(displaced = 5 /\ intent = 1 /\ witness = 1)
NoRecovery == ~(lost /\ intent = 4 /\ release)
NoResidue == ~(lost /\ lock = 0 /\ intent # witness)
=============================================================================
