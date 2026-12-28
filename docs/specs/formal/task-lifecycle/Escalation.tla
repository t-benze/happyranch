--------------------------- MODULE Escalation ---------------------------
EXTENDS Naturals

\* One root, one step, one possible recovery. Receipts outlive Continue.
VARIABLES owner, refusal, accepted, claim, status, audits, hooks, effect, boundary
VARIABLES fence, journal, wake
vars == <<owner, refusal, accepted, claim, status, audits, hooks, effect, boundary, fence, journal, wake>>

Init == /\ fence \in {"none", "v1", "v2"} /\ journal = "owned" /\ wake = "none"
        /\ owner = "O" /\ refusal = "none" /\ accepted = "none"
        /\ claim = "none" /\ status = "live"
        /\ audits = 0 /\ hooks = 0 /\ effect = "none" /\ boundary = "running"

Open == status = "live" /\ accepted = "none"
MayPost == Open /\ boundary = "running" /\ ((owner = "O" /\ claim = "none") \/
                    (owner = "R" /\ claim = "claimed" /\ refusal = "none"))
Refuse == /\ MayPost /\ refusal = "none" /\ refusal' = owner
          /\ UNCHANGED <<owner, accepted, claim, status, audits, hooks, effect, boundary>>
Accept == /\ MayPost /\ accepted' = owner
          /\ claim' = IF owner = "R" THEN "accepted" ELSE claim
          /\ UNCHANGED <<owner, refusal, status, audits, hooks, effect, boundary>>

\* The ledger may fence O before the tracker publishes R.
Claim == /\ Open /\ owner = "O" /\ refusal = "none" /\ claim = "none"
         /\ claim' = "claimed"
         /\ UNCHANGED <<owner, refusal, accepted, status, audits, hooks, effect, boundary>>
Publish == /\ Open /\ owner = "O" /\ claim = "claimed" /\ owner' = "R"
           /\ UNCHANGED <<refusal, accepted, claim, status, audits, hooks, effect, boundary>>

\* Retry, invalid action switches, failed transactions and duplicate delivery
\* are stuttering steps. Prior replacement or cancellation ends this owner.
Displace == /\ status = "live" /\ status' \in {"cancelled", "replaced"}
            /\ UNCHANGED <<owner, refusal, accepted, claim, audits, hooks, effect, boundary>>
Omit == /\ Open /\ refusal = "none" /\ status' = "failed"
        /\ UNCHANGED <<owner, refusal, accepted, claim, audits, hooks, effect, boundary>>

\* R may return early, reach the original expiry, or be interrupted by boot.
Close == /\ Open /\ refusal = owner /\ boundary = "running"
         /\ boundary' \in IF owner = "R" THEN {"return", "timeout", "restart"}
                            ELSE {"return", "restart", "held", "alive"}
         /\ UNCHANGED <<owner, refusal, accepted, claim, status, audits, hooks, effect>>
\* Startup passed a held or live first launch. The same boot must discover
\* release, positive death, first flag, then expiry with renewed proof.
Discover == /\ Open /\ refusal = "O" /\ boundary \in {"held", "alive", "dead", "flagged"}
            /\ boundary' = CASE boundary = "held" -> "alive"
                              [] boundary = "alive" -> "dead"
                              [] boundary = "dead" -> "flagged"
                              [] OTHER -> "expiredFlag"
            /\ UNCHANGED <<owner, refusal, accepted, claim, status, audits, hooks, effect>>
Retired == CASE boundary = "timeout" -> "expired"
             [] boundary = "restart" -> "restart_settled"
             [] OTHER -> "superseded"
Handoff == /\ Open /\ refusal = owner /\ boundary \in {"return", "restart", "timeout", "expiredFlag"}
           /\ IF owner = "R" THEN claim' = Retired
                               ELSE claim' = claim
           /\ status' = "escalated" /\ effect' = "automatic"
           /\ audits' = audits + 1 /\ hooks' = hooks + 1
           /\ UNCHANGED <<owner, refusal, accepted, boundary>>
Consume == /\ status = "live" /\ accepted = owner
           /\ status' \in {"escalated", "authorized"}
           /\ effect' = "authored"
           /\ audits' = IF status' = "escalated" THEN audits + 1 ELSE audits
           /\ claim' = IF owner = "R" THEN "consumed" ELSE claim
           /\ UNCHANGED <<owner, refusal, accepted, hooks, boundary>>
\* Reconstruction can fail after admission. Its receipt is still the winner.
Diagnose == /\ status = "live" /\ accepted = owner
            /\ status' = "escalated" /\ effect' = "unreadable"
            /\ audits' = audits + 1 /\ hooks' = hooks + 1
            /\ UNCHANGED <<owner, refusal, accepted, claim, boundary>>
MayContinue == fence = "none" /\ claim # "accepted"
Continue == /\ MayContinue
            /\ status = "escalated" /\ status' = "pending"
            /\ UNCHANGED <<owner, refusal, accepted, claim, audits, hooks, effect, boundary>>
Admit == /\ MayContinue /\ journal = "settled"
         /\ status = "pending" /\ claim # "claimed"
         /\ status' = "readmitted" /\ owner' = "fresh"
         /\ UNCHANGED <<refusal, accepted, claim, audits, hooks, effect, boundary>>

\* A retained admitted pointer is never silently retired. For an unspent
\* reserved turn, refusal parks the task with an actionable Continue conflict.
\* Boot can recover the exact journal cut without asserting physical cleanup.
Finish == /\ (Handoff \/ Consume \/ Diagnose)
          /\ UNCHANGED fence
          /\ journal' \in {"cut", "settled"}
          /\ wake' \in IF status' = "escalated" THEN {"none", "boot"} ELSE {"none"}
Observe == /\ journal = "cut" /\ journal' = "settled"
           /\ UNCHANGED <<owner, refusal, accepted, claim, status, audits, hooks, effect, boundary, fence, wake>>
Bind == /\ wake = "boot" /\ wake' = "queued"
        /\ UNCHANGED <<owner, refusal, accepted, claim, status, audits, hooks, effect, boundary, fence, journal>>

CloseTurn == (Close \/ Discover) /\ UNCHANGED <<fence, journal, wake>>
Next == \/ /\ (Refuse \/ Accept \/ Claim \/ Publish \/ Displace \/ Omit \/ Close \/ Discover \/ Continue \/ Admit)
           /\ UNCHANGED <<fence, journal, wake>>
        \/ Finish \/ Observe \/ Bind
Spec == Init /\ [][Next]_vars /\ WF_vars(CloseTurn) /\ WF_vars(Finish)
        /\ WF_vars(Observe) /\ WF_vars(Bind) /\ WF_vars(Admit /\ UNCHANGED <<fence, journal, wake>>)

SafeAdmission == /\ (status \in {"pending", "readmitted"} => MayContinue)
                 /\ (status = "readmitted" => journal = "settled")
BootDelivery == (wake = "boot") ~> (wake = "queued")
Settled == (journal = "cut") ~> (journal = "settled")
OneWinner == /\ audits <= 1 /\ hooks <= audits
             /\ (accepted = "O" => claim = "none")
             /\ (accepted = "R" => claim \in {"accepted", "consumed"} /\ refusal = "none")
Atomic == /\ ((status \in {"escalated", "pending", "readmitted"}) <=> (audits = 1))
          /\ ((effect \in {"automatic", "unreadable"}) <=> (hooks = 1))
          /\ (effect = "automatic" => accepted = "none" /\ refusal # "none" /\ claim # "claimed")
Closure == /\ (effect = "automatic" => boundary \in {"return", "restart", "timeout", "expiredFlag"})
           /\ (effect = "unreadable" => accepted # "none" /\ (accepted = "R" => claim = "accepted"))
Retirement == (refusal = "R" /\ effect = "automatic") => claim = Retired
NoGrant == status = "authorized" => accepted # "none" /\ effect = "authored"
Disposition == (refusal # "none" \/ accepted # "none") ~> (status # "live")
Readmission == (status = "pending") ~> (status = "readmitted")
=============================================================================
