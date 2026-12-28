--------------------------- MODULE Escalation ---------------------------
EXTENDS Naturals

\* One root, one step, one possible recovery. Receipts outlive Continue.
VARIABLES owner, refusal, accepted, claim, status, audits, hooks, effect, boundary
vars == <<owner, refusal, accepted, claim, status, audits, hooks, effect, boundary>>

Init == /\ owner = "O" /\ refusal = "none" /\ accepted = "none"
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
                            ELSE {"return", "restart"}
         /\ UNCHANGED <<owner, refusal, accepted, claim, status, audits, hooks, effect>>
Retired == CASE boundary = "timeout" -> "expired"
             [] boundary = "restart" -> "restart_settled"
             [] OTHER -> "superseded"
Handoff == /\ Open /\ refusal = owner /\ boundary # "running"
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
Continue == /\ status = "escalated" /\ status' = "pending"
            /\ UNCHANGED <<owner, refusal, accepted, claim, audits, hooks, effect, boundary>>
Admit == /\ status = "pending" /\ claim # "claimed"
         /\ status' = "readmitted" /\ owner' = "fresh"
         /\ UNCHANGED <<refusal, accepted, claim, audits, hooks, effect, boundary>>

Next == Refuse \/ Accept \/ Claim \/ Publish \/ Displace \/ Omit \/ Close \/ Handoff \/ Consume \/ Continue \/ Admit
Spec == Init /\ [][Next]_vars /\ WF_vars(Close) /\ WF_vars(Handoff) /\ WF_vars(Consume) /\ WF_vars(Admit)

OneWinner == /\ audits <= 1 /\ hooks <= audits
             /\ (accepted = "O" => claim = "none")
             /\ (accepted = "R" => claim \in {"accepted", "consumed"} /\ refusal = "none")
Atomic == /\ ((status \in {"escalated", "pending", "readmitted"}) <=> (audits = 1))
          /\ ((effect = "automatic") <=> (hooks = 1))
          /\ (hooks = 1 => accepted = "none" /\ refusal # "none" /\ claim # "claimed")
Retirement == (refusal = "R" /\ effect = "automatic") => claim = Retired
NoGrant == status = "authorized" => accepted # "none" /\ effect = "authored"
Disposition == (refusal # "none" \/ accepted # "none") ~> (status # "live")
Readmission == (status = "pending") ~> (status = "readmitted")
=============================================================================
