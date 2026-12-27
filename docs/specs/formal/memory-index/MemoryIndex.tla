---------------------------- MODULE MemoryIndex ----------------------------
EXTENDS Naturals, TLC
CONSTANT Fault
VARIABLES grant, current, phase, permit, sends, stopped, retries, boot,
          disk, lead, wait, violation, retained

vars == <<grant, current, phase, permit, sends, stopped, retries, boot,
          disk, lead, wait, violation, retained>>

Init == /\ grant = 1 /\ current = TRUE /\ phase = "reviewed"
        /\ permit = 1 /\ sends = 0 /\ retries = 0 /\ boot = 0
        /\ stopped = FALSE /\ retained \in {0, 1} /\ disk = retained /\ lead = 0 /\ wait = 2
        /\ violation = "none"

Allowed == current /\ grant = permit /\ ~stopped
Usable == current /\ disk = grant /\ grant # 0
Advance(a, b) ==
    /\ phase = a /\ Allowed /\ phase' = b
    /\ UNCHANGED <<grant, current, permit, sends, stopped, retries, boot, disk, lead, wait, violation>>

\* One known creation or reviewed version. A second audited PUT can
\* arrive before admission of the first. No other edit can extend it.
Edit == /\ retained = 0 /\ phase \in {"reviewed", "edited"} /\ Allowed
        /\ phase' = IF phase = "reviewed" THEN "edited" ELSE "linked"
        /\ UNCHANGED <<grant, current, permit, sends, stopped, retries, boot, disk, lead, wait, violation>>

Enqueue == /\ phase \in {"reviewed", "edited", "linked"} /\ Allowed
           /\ phase' = IF phase = "linked" /\ Fault = "chain" THEN "lost" ELSE "queued"
           /\ disk' = IF Fault = "replace" THEN 0 ELSE disk
           /\ UNCHANGED <<grant, current, permit, sends, stopped, retries, boot, lead, wait, violation>>

OpenKey == Advance("queued", "opening")
Prepare == Advance("opening", "prepared")
Validate == Advance("received", "staged")
Pending == phase \in {"queued", "opening", "prepared", "received", "staged"}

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

Stop == /\ Pending /\ ~stopped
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
          /\ grant' = IF Fault = "key" /\ phase = "opening" THEN 1 ELSE 0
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

Next == /\ UNCHANGED retained
        /\ (Edit \/ Enqueue \/ OpenKey \/ Prepare \/ Validate
             \/ Send \/ Return \/ Fail \/ Stop \/ Retry \/ Invalidate \/ Revoke \/ Restore
             \/ Restart \/ Choose \/ Use \/ Tick \/ Purge)
Clock == Tick /\ UNCHANGED retained
Cleanup == Purge /\ UNCHANGED retained
Spec == Init /\ [][Next]_vars /\ WF_vars(Clock) /\ WF_vars(Cleanup)
CurrentOnly == /\ violation = "none" /\ phase # "lost"
               /\ (retained = 1 /\ grant = permit /\ current => Usable)
NoReplay == sends <= 1 + retries /\ retries <= 1 /\ (boot = 1 => phase # "queued" \/ retries > 0)
Clean == (disk # 0 /\ ~Usable) ~> (disk = 0)
Bounded == <>(wait = 0)
=============================================================================
