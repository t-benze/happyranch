---------------------------- MODULE MemoryIndex ----------------------------
EXTENDS Integers, TLC
CONSTANT Fault
VARIABLES grant, current, phase, permit, sends, stopped, retries, boot,
          disk, lead, wait, violation, retained, anchor, reader, priorSends

core == <<grant, current, phase, permit, sends, stopped, retries, boot,
          disk, lead, wait, violation, retained>>
vars == <<core, anchor, reader, priorSends>>

Init == /\ priorSends = -1
        /\ grant = 1 /\ current = TRUE /\ phase = "reviewed"
        /\ permit = 1 /\ sends = 0 /\ retries = 0 /\ boot = 0
        /\ stopped = FALSE /\ retained \in {0, 1} /\ disk = retained /\ lead = 0 /\ wait = 2
        /\ violation = "none" /\ anchor = "none" /\ reader = "idle"

Allowed == current /\ grant = permit /\ ~stopped
Usable == current /\ disk = grant /\ grant # 0
Advance(a, b) ==
    /\ phase = a /\ Allowed /\ phase' = b
    /\ UNCHANGED <<grant, current, permit, sends, stopped, retries, boot, disk, lead, wait, violation>>

\* A tracked predecessor or an overlapping authorized creation. The first
\* audit invalidates old credit. A second PUT requires the exact prior stamp.
Pending == phase \in {"queued", "opening", "prepared", "received", "staged"}
Editing == phase \in {"edited", "linked"}
Edit == /\ Allowed /\ retries = 0
        /\ (phase = "edited" \/ (priorSends = -1 /\ (phase = "reviewed" \/ Pending)))
        /\ phase' = IF phase = "edited" THEN "linked" ELSE "edited"
        /\ priorSends' = sends
        /\ anchor' = IF phase = "edited" THEN anchor
                      ELSE IF Pending THEN "active"
                      ELSE IF retained = 1 THEN "ledger" ELSE "creation"
        /\ retained' = 0 /\ disk' = 0 /\ lead' = 0
        /\ UNCHANGED <<grant, current, permit, sends, stopped, retries, boot, wait, violation, reader>>

Poll == /\ Editing /\ Allowed /\ reader # "waiting"
        /\ anchor' = CASE anchor = "ledger" -> IF Fault = "poll" THEN "none" ELSE "receipt"
                        [] anchor = "active" -> "polled"
                        [] anchor = "retired" -> IF Fault = "retirePoll" /\ priorSends = 1
                                                 THEN "none" ELSE "receipt"
                        [] OTHER -> anchor
        /\ UNCHANGED <<core, reader>>

\* Normal retirement of this exact queued or sent predecessor. Its send
\* count and the presence of the old row are independent of old credit.
RetireOld == /\ Editing /\ Allowed /\ anchor \in {"active", "polled"}
             /\ anchor' = IF anchor = "polled" THEN "receipt"
                           ELSE IF Fault = "retire" /\ priorSends = 1 THEN "none" ELSE "retired"
             /\ UNCHANGED <<core, reader>>

\* The PUT is audited but still waiting. A known timeout can precede
\* settlement. A reconciled row can outlive the ledger it came from.
LoseProof == /\ Editing /\ Allowed /\ priorSends = 1
             /\ (\/ /\ anchor \in {"active", "polled"} /\ anchor' = "timeout"
                 \/ /\ anchor = "receipt" /\ anchor' = "missing")
             /\ UNCHANGED <<core, reader>>
Ineligible == anchor \in {"timeout", "missing"}

CancelAdmission == /\ Editing /\ phase' = "unfinished" /\ anchor' = "none"
                   /\ UNCHANGED <<grant, current, permit, sends, stopped, retries, boot,
                                  disk, lead, wait, violation, retained, reader>>

\* One representative native reader. Cancellation releases the async
\* caller but the slot stays charged until actual native retirement.
BeginRead == /\ reader = "idle" /\ grant = 1 /\ reader' = "waiting"
CancelRead == /\ reader = "waiting" /\ reader' = "cancelled"
Retire == /\ reader # "idle" /\ reader' = "idle"
ReadStep == /\ (BeginRead \/ CancelRead \/ Retire) /\ UNCHANGED <<core, anchor>>

Enqueue == /\ phase \in {"reviewed", "edited", "linked"} /\ Allowed
           /\ phase' = CASE Ineligible /\ Fault # anchor -> "unfinished"
                          [] (phase = "linked" /\ Fault = "chain") \/ (Editing /\ anchor = "none") -> "lost"
                          [] OTHER -> "queued"
           /\ disk' = IF Fault = "replace" THEN 0 ELSE disk
           /\ UNCHANGED <<grant, current, permit, sends, stopped, retries, boot, lead, wait, violation>>

OpenKey == Advance("queued", "opening")
Prepare == Advance("opening", "prepared")
Validate == Advance("received", "staged")

Send == /\ phase = "prepared" /\ sends < 3
        /\ (Allowed \/ Fault = "dispatch" \/ (Fault = "screen" /\ ~current))
        /\ sends' = sends + 1 /\ phase' = "received"
        /\ violation' = IF Allowed THEN violation ELSE "dispatch"
        /\ UNCHANGED <<grant, current, permit, stopped, retries, boot, disk, lead, wait>>

Fail == /\ phase = "received" /\ Allowed
        /\ phase' = "failed"
        /\ UNCHANGED <<grant, current, permit, sends, stopped, retries, boot, disk, lead, wait, violation>>

Retry == /\ phase = "failed" /\ current /\ grant = permit
         /\ (retries = 0 \/ Fault = "retry") /\ retries < 2
         /\ retries' = retries + 1 /\ phase' = "queued" /\ stopped' = FALSE
         /\ UNCHANGED <<grant, current, permit, sends, boot, disk, lead, wait, violation>>

Stop == /\ (Pending \/ Editing) /\ ~stopped
        /\ stopped' = TRUE
        /\ UNCHANGED <<grant, current, phase, permit, sends, retries, boot, disk, lead, wait, violation>>

Return == /\ phase = "staged"
          /\ (Allowed \/ Fault = "publish" \/ (Fault = "credit" /\ ~current))
          /\ disk' = permit /\ phase' = "complete"
          /\ violation' = IF Allowed THEN violation ELSE "publish"
          /\ UNCHANGED <<grant, current, permit, sends, stopped, retries, boot, lead, wait>>

Invalidate == /\ current /\ current' = FALSE
              /\ UNCHANGED <<grant, phase, permit, sends, stopped, retries, boot, disk, lead, wait, violation>>

Revoke == /\ grant = 1
          /\ grant' = IF (Fault = "key" /\ phase = "opening")
                       \/ (Fault = "mutex" /\ reader = "waiting") THEN 1 ELSE 0
          /\ violation' = IF grant' # 0 THEN "blocked" ELSE violation
          /\ UNCHANGED <<current, phase, permit, sends, stopped, retries, boot, disk, lead, wait>>

Restore == /\ grant = 0 /\ grant' = IF Fault = "restore" THEN 1 ELSE 2
           /\ violation' = IF grant' = permit THEN "restore" ELSE violation
           /\ UNCHANGED <<current, phase, permit, sends, stopped, retries, boot, disk, lead, wait>>

Restart == /\ boot = 0 /\ boot' = 1
           /\ phase' = IF Pending \/ phase \in {"reviewed", "edited", "linked"}
                        THEN IF Fault = "replay" THEN "queued" ELSE "unfinished"
                        ELSE phase
           /\ lead' = 0
           /\ UNCHANGED <<grant, current, permit, sends, stopped, retries, disk, wait, violation>>

Purge == /\ disk # 0 /\ ~Usable /\ Fault # "purge"
         /\ disk' = 0
         /\ UNCHANGED <<grant, current, phase, permit, sends, stopped, retries, boot, lead, wait, violation>>

Choose == /\ wait > 0 /\ Usable /\ lead = 0
          /\ lead' = disk
          /\ UNCHANGED <<grant, current, phase, permit, sends, stopped, retries, boot, disk, wait, violation>>

Use == /\ lead # 0 /\ wait > 0 /\ (Usable \/ Fault = "use")
       /\ wait' = 0 /\ violation' = IF Usable /\ lead = grant THEN violation ELSE "use"
       /\ UNCHANGED <<grant, current, phase, permit, sends, stopped, retries, boot, disk, lead>>

Tick == /\ wait > 0 /\ Fault # "deadline" /\ wait' = wait - 1
        /\ UNCHANGED <<grant, current, phase, permit, sends, stopped, retries, boot, disk, lead, violation>>

Normal == /\ UNCHANGED <<retained, reader>>
          /\ (\/ /\ reader # "waiting"
                 /\ (Enqueue \/ OpenKey \/ Prepare \/ Send \/ Validate \/ Return \/ Fail \/ Retry)
              \/ Stop \/ Invalidate \/ Revoke \/ Restore \/ Restart \/ Choose \/ Use \/ Tick \/ Purge)
          /\ anchor' = IF (Editing' \/ Ineligible) /\ Allowed' THEN anchor ELSE "none"
Next == Edit \/ (UNCHANGED priorSends /\
                 (Normal \/ RetireOld \/ Poll \/ LoseProof \/ CancelAdmission \/ ReadStep))
Clock == Tick /\ UNCHANGED <<retained, reader, anchor, priorSends>>
Cleanup == Purge /\ UNCHANGED <<retained, reader, anchor, priorSends>>
Spec == Init /\ [][Next]_vars /\ WF_vars(Clock) /\ WF_vars(Cleanup)
CurrentOnly == /\ violation = "none" /\ phase # "lost"
               /\ (retained = 1 /\ grant = permit /\ current => Usable)
NoReplay == /\ priorSends \in -1..1
            /\ (Ineligible => sends = priorSends)
            /\ sends <= (IF priorSends = -1 THEN 0 ELSE priorSends) + 1 + retries
            /\ retries <= 1 /\ (boot = 1 => phase # "queued" \/ retries > 0)
Clean == (disk # 0 /\ ~Usable) ~> (disk = 0)
Bounded == <>(wait = 0)
=============================================================================
