------------------------------ MODULE SourceHome ------------------------------
EXTENDS Naturals
CONSTANT Fresh
VARIABLES stage, launch, listener, challenge, ready, dial, proof, sent, lost
vars == <<stage, launch, listener, challenge, ready, dial, proof, sent, lost>>

Init == /\ stage = "idle"
        /\ launch = 0 /\ listener = 0 /\ challenge = 0 /\ ready = 0
        /\ dial = 0 /\ proof = 0 /\ sent = 0 /\ lost = FALSE

Arm == /\ stage = "idle" /\ launch < 2
       /\ launch' = launch + 1 /\ challenge' = launch' /\ stage' = "armed"
       /\ UNCHANGED <<listener,ready,dial,proof,sent,lost>>

Boot == /\ stage = "armed" /\ challenge = launch
        /\ listener' = launch /\ stage' = "serving"
        /\ UNCHANGED <<launch,challenge,ready,dial,proof,sent,lost>>

Consume == /\ stage = "serving" /\ listener = launch /\ challenge = launch
           /\ challenge' = 0 /\ stage' = "health"
           /\ UNCHANGED <<launch,listener,ready,dial,proof,sent,lost>>

Current == stage \in {"health","eligible"} /\ listener = launch
Resolve == /\ Current /\ dial = 0
           /\ dial' = launch /\ proof' = 0
           /\ UNCHANGED <<stage,launch,listener,challenge,ready,sent,lost>>

Confirm == /\ Current /\ dial = listener /\ proof = 0
           /\ proof' = listener
           /\ UNCHANGED <<stage,launch,listener,challenge,ready,dial,sent,lost>>

\* A delayed writer must never substitute a reopened connection after loss.
Write == /\ proof # 0 /\ listener # 0
         /\ (~Fresh \/ (Current /\ dial = listener /\ proof = dial))
         /\ sent' = IF listener = proof /\ Current THEN launch ELSE 3
         /\ dial' = 0 /\ proof' = 0
         /\ UNCHANGED <<stage,launch,listener,challenge,ready,lost>>

Health == /\ stage = "health" /\ Current /\ sent = launch
          /\ stage' = "eligible" /\ ready' = launch
          /\ UNCHANGED <<launch,listener,challenge,dial,proof,sent,lost>>

Loss == /\ stage \in {"armed","serving","health","eligible"}
        /\ stage' = "fenced" /\ lost' = TRUE
        /\ challenge' = 0 /\ ready' = 0
        /\ listener' \in {0, 3 - launch}
        /\ UNCHANGED <<launch,dial,proof,sent>>

Close == /\ stage = "fenced" /\ stage' = "idle"
         /\ dial' = 0 /\ proof' = 0 /\ sent' = 0 /\ listener' = 0
         /\ UNCHANGED <<launch,challenge,ready,lost>>

Next == Arm \/ Boot \/ Consume \/ Resolve \/ Confirm \/ Write \/ Health \/ Loss \/ Close
Spec == Init /\ [][Next]_vars /\ WF_vars(Close)
NoStaleWrite == sent \in {0,launch}
NoLatePrompt == ready = 0 \/ (ready = launch /\ Current /\ challenge = 0 /\ sent = launch)
NoReplay == (challenge # 0) <=> (stage \in {"armed","serving"})
Closed == (stage = "fenced") ~> (stage = "idle" /\ dial = 0 /\ proof = 0)
NoRetrySuccess == ~(lost /\ launch = 2 /\ ready = 2)
=============================================================================
