------------------------ MODULE SourceWithdrawal ------------------------
EXTENDS Naturals
CONSTANT Recheck
VARIABLES phase, owner, blocked, files, done, intent, crash, resumed, stale
vars == <<phase, owner, blocked, files, done, intent, crash, resumed, stale>>

\* At the last monitored stage publication, the suspended writer holds
\* both locks. 1 and 2 share a port. 3 represents the packaged claimant.
Init == /\ phase = "writer" /\ owner = 1 /\ files = 4 /\ done = 0
        /\ blocked = FALSE /\ intent = FALSE /\ crash = FALSE /\ resumed = FALSE /\ stale = FALSE

Publish == /\ phase = "writer"
           /\ phase' = "staged"
           /\ UNCHANGED <<owner, blocked, files, done, intent, crash, resumed, stale>>

Fence == /\ phase \in {"writer", "staged"}
         /\ phase' = IF phase = "writer" THEN "waiting" ELSE "locked"
         /\ UNCHANGED <<owner, blocked, files, done, intent, crash, resumed, stale>>

\* A late writer cannot publish. A partial stage has no proved identities.
Drain == /\ phase = "waiting"
         /\ phase' = "residue"
         /\ blocked' = TRUE
         /\ UNCHANGED <<owner, files, done, intent, crash, resumed, stale>>

\* Loss of history, custody, inhibition or quiescence is sticky.
Loss == /\ phase \in {"locked", "checked", "absent", "clean"}
        /\ ~blocked /\ blocked' = TRUE
        /\ UNCHANGED <<phase, owner, files, done, intent, crash, resumed, stale>>

Stop == /\ blocked /\ phase # "residue"
        /\ phase' = "residue"
        /\ UNCHANGED <<owner, blocked, files, done, intent, crash, resumed, stale>>

Prepare == /\ phase = "locked" /\ ~blocked /\ files > 0
           /\ phase' = "checked" /\ intent' = TRUE
           /\ UNCHANGED <<owner, blocked, files, done, crash, resumed, stale>>

Unlink == /\ phase = "checked" /\ intent
          /\ (IF Recheck THEN ~blocked ELSE TRUE)
          /\ stale' = (blocked \/ owner # 1)
          /\ files' = files - 1 /\ phase' = "absent"
          /\ UNCHANGED <<owner, blocked, done, intent, crash, resumed>>

\* A result needs observed success, directory sync and fresh absence.
Record == /\ phase = "absent" /\ ~blocked
          /\ done' = done + 1 /\ phase' = "locked" /\ intent' = FALSE
          /\ UNCHANGED <<owner, blocked, files, crash, resumed, stale>>

\* One crash. A torn CAS or an absence without durable result cannot resume.
Cut == /\ phase \in {"locked", "checked", "absent", "clean"} /\ ~blocked /\ ~crash
       /\ crash' = TRUE
       /\ blocked' \in (IF phase = "absent" THEN {TRUE} ELSE BOOLEAN)
       /\ phase' = IF blocked' THEN "residue" ELSE "restart"
       /\ UNCHANGED <<owner, files, done, intent, resumed, stale>>

Recover == /\ phase = "restart" /\ ~blocked
           /\ phase' = "locked" /\ resumed' = (done > 0)
           /\ UNCHANGED <<owner, blocked, files, done, intent, crash, stale>>

Verify == /\ phase = "locked" /\ files = 0 /\ done = 4 /\ ~blocked
          /\ phase' = "clean"
          /\ UNCHANGED <<owner, blocked, files, done, intent, crash, resumed, stale>>

Release == /\ phase = "clean" /\ ~blocked /\ phase' = "retired" /\ owner' = 0
           /\ UNCHANGED <<blocked, files, done, intent, crash, resumed, stale>>

Repeat == /\ phase = "retired" /\ phase' = "repeat"
          /\ UNCHANGED <<owner, blocked, files, done, intent, crash, resumed, stale>>

Take == /\ phase \in {"retired", "repeat"} /\ owner' \in {2, 3} /\ phase' = "new"
        /\ UNCHANGED <<blocked, files, done, intent, crash, resumed, stale>>

Progress == Drain \/ Stop \/ Prepare \/ Unlink \/ Record \/ Recover \/ Verify \/ Release
Next == Publish \/ Fence \/ Loss \/ Cut \/ Progress \/ Repeat \/ Take
Spec == Init /\ [][Next]_vars /\ WF_vars(Progress)
Exclusive == owner # 1 => (done = 4 /\ files = 0 /\ ~intent /\ ~blocked)
Count == done + files + (IF phase = "absent" THEN 1 ELSE 0) = 4 \/ phase = "residue"
NoStale == ~stale
Settles == (phase \in {"waiting", "locked", "checked", "absent", "restart", "clean"})
           ~> (phase \in {"residue", "retired", "repeat", "new"})
NoSuccess == ~(phase = "repeat" /\ ~crash)
NoRecovery == ~(phase = "repeat" /\ resumed)
NoResidue == ~(phase = "residue" /\ files = 3 /\ done = 0 /\ crash)
=============================================================================
