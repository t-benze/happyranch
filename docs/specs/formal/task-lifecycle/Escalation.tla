--------------------------- MODULE Escalation ---------------------------
EXTENDS Naturals

\* One root, one step, one possible recovery. Receipts outlive Continue.
VARIABLES owner, refusal, accepted, claim, status, audits, hooks, effect, boundary
VARIABLES fence, journal, wake, readable
vars == <<owner, refusal, accepted, claim, status, audits, hooks, effect, boundary, fence, journal, wake, readable>>

Init == /\ readable \in BOOLEAN
        /\ fence \in {"none", "v1", "v2"} /\ journal = "owned" /\ wake = "none"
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
\* Acceptance fences another callback. Only a reconstructible receipt supplies evidence.
TypedResult == accepted # "none" /\ readable
Consume == /\ status = "live" /\ accepted = owner /\ TypedResult
           /\ status' \in {"escalated", "authorized"}
           /\ effect' = "authored"
           /\ audits' = IF status' = "escalated" THEN audits + 1 ELSE audits
           /\ claim' = IF owner = "R" THEN "consumed" ELSE claim
           /\ UNCHANGED <<owner, refusal, accepted, hooks, boundary>>
\* Reconstruction can fail after admission. Its receipt is still the winner.
Diagnose == /\ status = "live" /\ accepted = owner /\ ~TypedResult
            /\ status' = "escalated" /\ effect' = "unreadable"
            /\ audits' = audits + 1 /\ hooks' = hooks + 1
            /\ UNCHANGED <<owner, refusal, accepted, claim, boundary>>
MayContinue == fence = "none" /\ claim # "accepted"
Continue == /\ MayContinue
            /\ status = "escalated" /\ status' = "pending"
            /\ UNCHANGED <<owner, refusal, accepted, claim, audits, hooks, effect, boundary>>
Cancel == /\ status = "escalated" /\ status' = "cancelledAfterEscalation"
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
Step == \/ /\ (Refuse \/ Accept \/ Claim \/ Publish \/ Displace \/ Omit \/ Close \/ Discover \/ Continue \/ Cancel \/ Admit)
           /\ UNCHANGED <<fence, journal, wake>>
        \/ Finish \/ Observe \/ Bind
Next == Step /\ UNCHANGED readable
Spec == Init /\ [][Next]_vars /\ WF_vars(CloseTurn /\ UNCHANGED readable) /\ WF_vars(Finish /\ UNCHANGED readable)
        /\ WF_vars(Observe /\ UNCHANGED readable) /\ WF_vars(Bind /\ UNCHANGED readable)
        /\ WF_vars(Admit /\ UNCHANGED <<fence, journal, wake, readable>>)

SafeAdmission == /\ (status \in {"pending", "readmitted"} => MayContinue)
                 /\ (status = "readmitted" => journal = "settled")
BootDelivery == (wake = "boot") ~> (wake = "queued")
Settled == (journal = "cut") ~> (journal = "settled")
OneWinner == /\ audits <= 1 /\ hooks <= audits
             /\ (accepted = "O" => claim = "none")
             /\ (accepted = "R" => claim \in {"accepted", "consumed"} /\ refusal = "none")
Atomic == /\ ((status \in {"escalated", "pending", "readmitted", "cancelledAfterEscalation"}) <=> (audits = 1))
          /\ ((effect \in {"automatic", "unreadable"}) <=> (hooks = 1))
          /\ (effect = "automatic" => accepted = "none" /\ refusal # "none" /\ claim # "claimed")
Closure == /\ (effect = "automatic" => boundary \in {"return", "restart", "timeout", "expiredFlag"})
           /\ (effect = "unreadable" => accepted # "none" /\ (accepted = "R" => claim = "accepted"))
Retirement == (refusal = "R" /\ effect = "automatic") => claim = Retired
NoGrant == status = "authorized" => accepted # "none" /\ effect = "authored"
\* History size is independent of the current episode. Check both budget outcomes.
Detail(fits) == [group |-> IF status = "escalated" THEN effect ELSE "none",
                 history |-> IF fits THEN "full" ELSE "incomplete"]
Evidence == /\ (~readable => ~TypedResult /\ effect # "authored")
            /\ (effect = "unreadable" => ~readable)
Resolution == audits = 1 => \A fits \in BOOLEAN :
              /\ (Detail(fits).history = "full" <=> fits)
              /\ (Detail(fits).group = "none" <=> status # "escalated")
Disposition == (refusal # "none" \/ accepted # "none") ~> (status # "live")
Readmission == (status = "pending") ~> (status = "readmitted")
=============================================================================
