---------------------------- MODULE MemoryIndex ----------------------------
EXTENDS Naturals, TLC
CONSTANT Fault
VARIABLES grant, current, phase, permit, sends, stopped, retries, boot,
          disk, lead, wait, violation

vars == <<grant, current, phase, permit, sends, stopped, retries, boot,
          disk, lead, wait, violation>>

Init == /\ grant = 1 /\ current = TRUE /\ phase = "queued"
        /\ permit = 1 /\ sends = 0 /\ retries = 0 /\ boot = 0
        /\ stopped = FALSE /\ disk = 0 /\ lead = 0 /\ wait = 2
        /\ violation = "none"

Allowed == current /\ grant = permit /\ ~stopped
Usable == current /\ disk = grant /\ grant # 0
Send == /\ phase = "queued" /\ sends < 3
        /\ (Allowed \/ Fault = "dispatch")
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

Stop == /\ phase \in {"received", "queued"} /\ ~stopped
        /\ stopped' = TRUE
        /\ UNCHANGED <<grant, current, phase, permit, sends, retries, boot, disk, lead, wait, violation>>

Return == /\ phase = "received"
          /\ (Allowed \/ Fault = "publish")
          /\ disk' = permit /\ phase' = "complete"
          /\ violation' = IF Allowed THEN violation ELSE "publish"
          /\ UNCHANGED <<grant, current, permit, sends, stopped, retries, boot, lead, wait>>

Invalidate == /\ current /\ current' = FALSE
              /\ UNCHANGED <<grant, phase, permit, sends, stopped, retries, boot, disk, lead, wait, violation>>

Revoke == /\ grant = 1 /\ grant' = 0
          /\ UNCHANGED <<current, phase, permit, sends, stopped, retries, boot, disk, lead, wait, violation>>

Restore == /\ grant = 0 /\ grant' = IF Fault = "restore" THEN 1 ELSE 2
           /\ violation' = IF grant' = permit THEN "restore" ELSE violation
           /\ UNCHANGED <<current, phase, permit, sends, stopped, retries, boot, disk, lead, wait>>

Restart == /\ boot = 0 /\ boot' = 1
           /\ phase' = IF phase \in {"received", "queued"}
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

Next == Send \/ Return \/ Fail \/ Stop \/ Retry \/ Invalidate \/ Revoke \/ Restore
        \/ Restart \/ Choose \/ Use \/ Tick \/ Purge
Spec == Init /\ [][Next]_vars /\ WF_vars(Tick) /\ WF_vars(Purge)
CurrentOnly == violation = "none"
NoReplay == sends <= 1 + retries /\ retries <= 1 /\ (boot = 1 => phase # "queued" \/ retries > 0)
Clean == (disk # 0 /\ ~Usable) ~> (disk = 0)
Bounded == <>(wait = 0)
=============================================================================
