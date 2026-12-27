---------------------------- MODULE SourceTransfer ----------------------------
EXTENDS Naturals
CONSTANTS Recheck, CheckPrompt
VARIABLES phase, launch, daemon, caller, slot, auth, watch, ack, dial, late, bad
vars == <<phase, launch, daemon, caller, slot, auth, watch, ack, dial, late, bad>>
Before == phase \in {"verified", "queued", "prompt", "cancelling", "granted", "overlap", "pinned"}
After == phase \in {"committed", "held"}
Continuous == daemon = launch /\ watch
Current == Continuous /\ caller /\ slot /\ auth = launch /\ ack = launch

Init == /\ late = 0 /\ phase = "idle" /\ launch = 0 /\ daemon = 0 /\ auth = 0 /\ ack = 0
        /\ caller = FALSE /\ slot = FALSE /\ watch = FALSE /\ dial = 0 /\ bad = FALSE

\* SourceHome.Health with a free, locked inventory and a new attempt.
Start == /\ phase = "idle" /\ launch < 2
         /\ launch' = launch + 1 /\ daemon' = launch' /\ phase' = "verified"
         /\ caller' = TRUE /\ slot' = TRUE /\ UNCHANGED <<auth, watch, ack, dial, late, bad>>
Queue == /\ phase = "verified" /\ caller /\ daemon = launch
         /\ phase' = "queued"
         /\ UNCHANGED <<launch, daemon, caller, slot, auth, watch, ack, dial, late, bad>>
Prompt == /\ phase = "queued" /\ caller /\ slot /\ (~CheckPrompt \/ daemon = launch)
          /\ phase' = "prompt" /\ bad' = (bad \/ daemon # launch)
          /\ UNCHANGED <<launch, daemon, caller, slot, auth, watch, ack, dial, late>>
Cancel == /\ phase = "prompt" /\ (~caller \/ daemon # launch)
          /\ phase' = "cancelling"
          /\ UNCHANGED <<launch, daemon, caller, slot, auth, watch, ack, dial, late, bad>>
\* Terminal reply, or acknowledged cancellation with a possible late reply.
Settle == /\ phase = "cancelling" /\ phase' = "retiring" /\ slot' = FALSE
          /\ late' \in {late, launch} /\ caller' = FALSE
          /\ UNCHANGED <<launch, daemon, auth, watch, ack, dial, bad>>
LateGrant == /\ late # 0 /\ late' = 0
             /\ UNCHANGED <<phase, launch, daemon, caller, slot, auth, watch, ack, dial, bad>>
Grant == /\ phase = "prompt" /\ caller /\ daemon = launch
         /\ phase' = "granted" /\ auth' = launch
         /\ UNCHANGED <<launch, daemon, caller, slot, watch, ack, dial, late, bad>>
Offer == /\ phase = "granted" /\ auth = launch /\ caller /\ daemon = launch
         /\ phase' = "overlap" /\ watch' = TRUE
         /\ UNCHANGED <<launch, daemon, caller, slot, auth, ack, dial, late, bad>>
Pin == /\ phase = "overlap" /\ Continuous /\ caller
       /\ ack' = launch /\ phase' = "pinned"
       /\ UNCHANGED <<launch, daemon, caller, slot, auth, watch, dial, late, bad>>
Commit == /\ phase = "pinned" /\ (~Recheck \/ Current)
          /\ bad' = (bad \/ ~Current) /\ phase' = "committed"
          /\ UNCHANGED <<launch, daemon, caller, slot, auth, watch, ack, dial, late>>
Receipt == /\ phase = "committed" /\ Continuous
           /\ phase' = "held" /\ slot' = FALSE
           /\ UNCHANGED <<launch, daemon, caller, auth, watch, ack, dial, late, bad>>
\* Before commit this includes loss of consent, helper, sender or lease.
Exit == /\ caller /\ caller' = FALSE
        /\ UNCHANGED <<phase, launch, daemon, slot, auth, watch, ack, dial, late, bad>>
Loss == /\ (Before \/ After) /\ daemon = launch
        /\ daemon' \in {0, 3-launch}
        /\ UNCHANGED <<phase, launch, caller, slot, auth, watch, ack, dial, late, bad>>
Die == /\ watch /\ watch' = FALSE
       /\ UNCHANGED <<phase, launch, daemon, caller, slot, auth, ack, dial, late, bad>>
Resolve == /\ phase = "held" /\ Continuous /\ dial = 0 /\ dial' = launch
           /\ UNCHANGED <<phase, launch, daemon, caller, slot, auth, watch, ack, late, bad>>
Confirm == /\ dial = launch /\ phase = "held" /\ Continuous /\ dial' = 0
           /\ bad' = (bad \/ dial # daemon)
           /\ UNCHANGED <<phase, launch, daemon, caller, slot, auth, watch, ack, late>>

Lost == (Before /\ ~caller) \/ ((Before \/ After) /\ daemon # launch)
        \/ ((phase \in {"overlap","pinned"} \/ After) /\ ~watch)
Fence == /\ Lost /\ phase \notin {"prompt", "cancelling"}
         /\ phase' = IF (phase \in {"overlap","pinned"} \/ After) /\ ~watch
                     THEN "failed" ELSE "retiring"
         /\ caller' = FALSE /\ slot' = FALSE /\ watch' = FALSE
         /\ auth' = 0 /\ ack' = 0 /\ dial' = 0
         /\ UNCHANGED <<launch, daemon, late, bad>>
\* Only a clean retirement and independent inactive/no-job inventory enable retry.
Quiesce == /\ phase = "retiring" /\ phase' = "idle" /\ daemon' = 0
           /\ UNCHANGED <<launch, caller, slot, auth, watch, ack, dial, late, bad>>

Next == Start \/ Queue \/ Cancel \/ Settle \/ LateGrant \/ Quiesce
        \/ Prompt \/ Grant \/ Offer \/ Pin \/ Commit \/ Receipt \/ Exit
        \/ Loss \/ Die \/ Resolve \/ Confirm \/ Fence
Spec == Init /\ [][Next]_vars /\ WF_vars(Fence) /\ WF_vars(Cancel) /\ WF_vars(Settle)
Authorized == ~bad /\ (After => (auth = launch /\ ack = launch))
Overlap == (Before => slot) /\ (phase = "held" => ~slot)
Closed == Lost ~> (phase \in {"retiring", "failed"} /\ dial = 0 /\ ~slot /\ ~watch)
NoSurvivor == ~(phase = "held" /\ ~caller /\ Continuous /\ dial = launch)
==============================================================================
