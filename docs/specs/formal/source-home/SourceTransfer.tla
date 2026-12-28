---------------------------- MODULE SourceTransfer ----------------------------
EXTENDS Naturals
CONSTANTS Recheck, CheckPrompt
VARIABLES phase, launch, daemon, serving, drained, caller, slot, auth, watch, ack, dial, late, bad
instance == <<daemon, serving, drained>>
vars == <<phase, launch, instance, caller, slot, auth, watch, ack, dial, late, bad>>
Before == phase \in {"verified", "queued", "prompt", "cancelling", "granted", "overlap", "pinned"}
After == phase \in {"committed", "held"}
Checking == phase = "overlap" \/ After
Serving == daemon = launch /\ serving
Continuous == Serving /\ watch
Current == Continuous /\ caller /\ slot /\ auth = launch /\ ack = launch

Init == /\ late = 0 /\ phase = "idle" /\ launch = 0 /\ daemon = 0 /\ auth = 0 /\ ack = 0
        /\ serving = FALSE /\ drained = "none"
        /\ caller = FALSE /\ slot = FALSE /\ watch = FALSE /\ dial = 0 /\ bad = FALSE

\* SourceHome.Health with a free, locked inventory and a new attempt.
Start == /\ phase = "idle" /\ launch < 2
         /\ launch' = launch + 1 /\ daemon' = launch' /\ serving' = TRUE /\ phase' = "verified"
         /\ caller' = TRUE /\ slot' = TRUE /\ UNCHANGED <<drained, auth, watch, ack, dial, late, bad>>
Queue == /\ phase = "verified" /\ caller /\ Serving
         /\ phase' = "queued"
         /\ UNCHANGED <<launch, instance, caller, slot, auth, watch, ack, dial, late, bad>>
Prompt == /\ phase = "queued" /\ caller /\ slot /\ (~CheckPrompt \/ Serving)
          /\ phase' = "prompt" /\ bad' = (bad \/ ~Serving)
          /\ UNCHANGED <<launch, instance, caller, slot, auth, watch, ack, dial, late>>
Cancel == /\ phase = "prompt" /\ (~caller \/ ~Serving)
          /\ phase' = "cancelling"
          /\ UNCHANGED <<launch, instance, caller, slot, auth, watch, ack, dial, late, bad>>
\* Terminal reply, or acknowledged cancellation with a possible late reply.
Settle == /\ phase = "cancelling" /\ phase' = "retiring" /\ slot' = FALSE
          /\ late' \in {late, launch} /\ caller' = FALSE
          /\ UNCHANGED <<launch, instance, auth, watch, ack, dial, bad>>
LateGrant == /\ late # 0 /\ late' = 0
             /\ UNCHANGED <<phase, launch, instance, caller, slot, auth, watch, ack, dial, bad>>
Grant == /\ phase = "prompt" /\ caller /\ Serving
         /\ phase' = "granted" /\ auth' = launch
         /\ UNCHANGED <<launch, instance, caller, slot, watch, ack, dial, late, bad>>
\* The authenticated watcher has matched identity and retained the exit pin.
\* Overlap is the first challenge, before ACK. Pinned awaits commit or EOF.
Offer == /\ phase = "granted" /\ auth = launch /\ caller /\ Serving
         /\ phase' = "overlap" /\ watch' = TRUE
         /\ UNCHANGED <<launch, instance, caller, slot, auth, ack, dial, late, bad>>
Pin == /\ phase = "overlap" /\ Continuous /\ caller
       /\ ack' = launch /\ phase' = "pinned"
       /\ UNCHANGED <<launch, instance, caller, slot, auth, watch, dial, late, bad>>
Commit == /\ phase = "pinned" /\ (~Recheck \/ Current)
          /\ bad' = (bad \/ ~Current) /\ phase' = "committed"
          /\ UNCHANGED <<launch, instance, caller, slot, auth, watch, ack, dial, late>>
Receipt == /\ phase = "committed" /\ Continuous
           /\ phase' = "held" /\ slot' = FALSE
           /\ UNCHANGED <<launch, instance, caller, auth, watch, ack, dial, late, bad>>
\* Before commit this includes loss of consent, helper, sender or lease.
Exit == /\ caller /\ caller' = FALSE
        /\ UNCHANGED <<phase, launch, instance, slot, auth, watch, ack, dial, late, bad>>
\* The listener is gone but the original pidfd is still live.
Withdraw == /\ Serving /\ serving' = FALSE
            /\ UNCHANGED <<phase, launch, daemon, drained, caller, slot, auth, watch, ack, dial, late, bad>>
\* Direct crash or subsequent exit, with possible immediate port reuse.
ProcessExit == /\ launch # 0 /\ daemon = launch
               /\ daemon' \in {0, 3-launch} /\ serving' = FALSE
               /\ UNCHANGED <<phase, launch, drained, caller, slot, auth, watch, ack, dial, late, bad>>
Die == /\ watch /\ watch' = FALSE
       /\ UNCHANGED <<phase, launch, instance, caller, slot, auth, ack, dial, late, bad>>
\* Unproved or malformed transfer, expired exchange or consumer failure.
Fault == /\ phase \in {"granted", "overlap", "pinned", "committed", "held"}
         /\ phase' = "failed" /\ slot' = FALSE /\ caller' = FALSE /\ watch' = FALSE
         /\ auth' = 0 /\ ack' = 0 /\ dial' = 0
         /\ UNCHANGED <<launch, instance, late, bad>>
Resolve == /\ phase = "held" /\ Continuous /\ dial = 0 /\ dial' = launch
           /\ UNCHANGED <<phase, launch, instance, caller, slot, auth, watch, ack, late, bad>>
Confirm == /\ dial = launch /\ phase = "held" /\ Continuous /\ dial' = 0
           /\ bad' = (bad \/ dial # daemon)
           /\ UNCHANGED <<phase, launch, instance, caller, slot, auth, watch, ack, late>>

Lost == (Before /\ ~caller) \/ ((Before \/ After) /\ ~Serving)
        \/ ((phase \in {"overlap","pinned"} \/ After) /\ ~watch)
Fence == /\ Lost /\ phase \notin {"prompt", "cancelling"}
         /\ phase' = IF (phase \in {"overlap","pinned"} \/ After) /\ ~watch
                     THEN "failed"
                     ELSE IF Checking /\ ~Serving THEN "fenced" ELSE "retiring"
         /\ caller' = FALSE /\ slot' = FALSE /\ watch' = FALSE
         /\ auth' = 0 /\ ack' = 0 /\ dial' = 0
         /\ drained' = IF launch = 1 /\ Checking /\ watch /\ ~serving /\ daemon = launch
                          /\ (phase # "held" \/ ~caller)
                       THEN phase ELSE drained
         /\ UNCHANGED <<launch, daemon, serving, late, bad>>
\* While fenced the watcher retains only exit evidence. Model the bounded
\* outcome, with no assumption that a withdrawn daemon eventually exits.
ExitResult == /\ phase = "fenced"
              /\ phase' = IF daemon = launch THEN "failed" ELSE "retiring"
              /\ UNCHANGED <<launch, instance, caller, slot, auth, watch, ack, dial, late, bad>>
\* Only a clean retirement and independent inactive/no-job inventory enable retry.
Quiesce == /\ phase = "retiring" /\ daemon # launch /\ phase' = "idle" /\ daemon' = 0
           /\ UNCHANGED <<launch, serving, drained, caller, slot, auth, watch, ack, dial, late, bad>>

Next == Start \/ Queue \/ Cancel \/ Settle \/ LateGrant \/ Quiesce
        \/ Prompt \/ Grant \/ Offer \/ Pin \/ Commit \/ Receipt \/ Exit
        \/ Withdraw \/ ProcessExit \/ ExitResult \/ Die \/ Fault \/ Resolve \/ Confirm \/ Fence
Spec == Init /\ [][Next]_vars /\ WF_vars(Fence) /\ WF_vars(Cancel) /\ WF_vars(Settle) /\ WF_vars(ExitResult)
Authorized == ~bad /\ (After => (auth = launch /\ ack = launch))
Overlap == (Before => slot) /\ (phase = "held" => ~slot)
Fenced == (phase \in {"fenced", "failed"} => (~watch /\ ~slot /\ dial = 0))
          /\ (phase = "fenced" => (~Serving /\ ~caller /\ ack = 0 /\ auth = 0))
          /\ (drained # "none" /\ launch = 1 /\ daemon = launch => phase \in {"fenced", "failed"})
          /\ (phase = "idle" => daemon = 0)
FreshReceipt == launch = 2 /\ phase = "held" /\ Continuous /\ auth = 2 /\ ack = 2
NoDrainedRetry == ~(drained = "held" /\ FreshReceipt)
NoOverlapRetry == ~(drained = "overlap" /\ FreshReceipt)
NoCommittedRetry == ~(drained = "committed" /\ FreshReceipt)
NoTimeout == ~(drained = "committed" /\ launch = 1 /\ daemon = launch /\ phase = "failed")
Closed == Lost ~> (phase \in {"retiring", "failed"} /\ dial = 0 /\ ~slot /\ ~watch)
NoSurvivor == ~(phase = "held" /\ ~caller /\ Continuous /\ dial = launch)
==============================================================================
