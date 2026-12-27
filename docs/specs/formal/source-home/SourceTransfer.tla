---------------------------- MODULE SourceTransfer ----------------------------
EXTENDS Naturals
CONSTANT Recheck
VARIABLES phase, launch, daemon, caller, slot, auth, watch, ack, dial, bad
vars == <<phase, launch, daemon, caller, slot, auth, watch, ack, dial, bad>>
Before == phase \in {"verified", "prompt", "granted", "overlap", "pinned"}
After == phase \in {"committed", "held"}
Continuous == daemon = launch /\ watch
Current == Continuous /\ caller /\ slot /\ auth = launch /\ ack = launch

Init == /\ phase = "idle" /\ launch = 0 /\ daemon = 0 /\ auth = 0 /\ ack = 0
        /\ caller = FALSE /\ slot = FALSE /\ watch = FALSE /\ dial = 0 /\ bad = FALSE

\* SourceHome.Health with a free, locked inventory and a new attempt.
Start == /\ phase = "idle" /\ launch < 2
         /\ launch' = launch + 1 /\ daemon' = launch' /\ phase' = "verified"
         /\ caller' = TRUE /\ slot' = TRUE /\ UNCHANGED <<auth, watch, ack, dial, bad>>
Prompt == /\ phase = "verified" /\ caller /\ slot /\ daemon = launch
          /\ phase' = "prompt"
          /\ UNCHANGED <<launch, daemon, caller, slot, auth, watch, ack, dial, bad>>
Grant == /\ phase = "prompt" /\ caller /\ daemon = launch
         /\ phase' = "granted" /\ auth' = launch
         /\ UNCHANGED <<launch, daemon, caller, slot, watch, ack, dial, bad>>
Offer == /\ phase = "granted" /\ auth = launch /\ caller /\ daemon = launch
         /\ phase' = "overlap" /\ watch' = TRUE
         /\ UNCHANGED <<launch, daemon, caller, slot, auth, ack, dial, bad>>
Pin == /\ phase = "overlap" /\ Continuous /\ caller
       /\ ack' = launch /\ phase' = "pinned"
       /\ UNCHANGED <<launch, daemon, caller, slot, auth, watch, dial, bad>>
Commit == /\ phase = "pinned" /\ (~Recheck \/ Current)
          /\ bad' = (bad \/ ~Current) /\ phase' = "committed"
          /\ UNCHANGED <<launch, daemon, caller, slot, auth, watch, ack, dial>>
Receipt == /\ phase = "committed" /\ Continuous
           /\ phase' = "held" /\ slot' = FALSE
           /\ UNCHANGED <<launch, daemon, caller, auth, watch, ack, dial, bad>>
\* Before commit this includes loss of consent, helper, sender or lease.
Exit == /\ caller /\ caller' = FALSE
        /\ UNCHANGED <<phase, launch, daemon, slot, auth, watch, ack, dial, bad>>
Loss == /\ (Before \/ After) /\ daemon = launch
        /\ daemon' \in {0, 3-launch}
        /\ UNCHANGED <<phase, launch, caller, slot, auth, watch, ack, dial, bad>>
Die == /\ watch /\ watch' = FALSE
       /\ UNCHANGED <<phase, launch, daemon, caller, slot, auth, ack, dial, bad>>
Resolve == /\ phase = "held" /\ Continuous /\ dial = 0 /\ dial' = launch
           /\ UNCHANGED <<phase, launch, daemon, caller, slot, auth, watch, ack, bad>>
Confirm == /\ dial = launch /\ phase = "held" /\ Continuous /\ dial' = 0
           /\ bad' = (bad \/ dial # daemon)
           /\ UNCHANGED <<phase, launch, daemon, caller, slot, auth, watch, ack>>

Lost == (Before /\ ~caller) \/ ((Before \/ After) /\ daemon # launch)
        \/ ((phase \in {"overlap","pinned"} \/ After) /\ ~watch)
Fence == /\ Lost /\ phase' = "idle" /\ caller' = FALSE /\ slot' = FALSE /\ watch' = FALSE
         /\ auth' = 0 /\ ack' = 0 /\ dial' = 0
         /\ UNCHANGED <<launch, daemon, bad>>

Next == Start \/ Prompt \/ Grant \/ Offer \/ Pin \/ Commit \/ Receipt \/ Exit
        \/ Loss \/ Die \/ Resolve \/ Confirm \/ Fence
Spec == Init /\ [][Next]_vars /\ WF_vars(Fence)
Authorized == ~bad /\ (After => (auth = launch /\ ack = launch))
Overlap == (Before => slot) /\ (phase = "held" => ~slot)
Closed == Lost ~> (phase = "idle" /\ dial = 0)
NoSurvivor == ~(phase = "held" /\ ~caller /\ Continuous /\ dial = launch)
==============================================================================
