----------------------- MODULE RetiredDelegation -----------------------
EXTENDS Naturals

\* One manager and either a direct child or a passive carrier with a sibling.
\* The sibling can drain before or after the legacy child. Duplicate terminal
\* observations and recovery may interleave with clearing and queue delivery.
VARIABLES mode, childDone, siblingDone, chain, carrierFailed, queued, cancelled
vars == <<mode, childDone, siblingDone, chain, carrierFailed, queued, cancelled>>
Init ==
    /\ mode \in {"direct", "carrier", "historical", "refused"}
    /\ childDone = (mode = "historical")
    /\ siblingDone = (mode # "carrier")
    /\ chain = (mode # "refused")
    /\ carrierFailed = FALSE /\ queued = FALSE /\ cancelled = FALSE

Live == mode \in {"direct", "carrier"} /\ ~cancelled
FinishChild == Live /\ ~childDone /\ childDone' = TRUE
               /\ UNCHANGED <<mode, siblingDone, chain, carrierFailed, queued, cancelled>>
FinishSibling == Live /\ ~siblingDone /\ siblingDone' = TRUE
                 /\ UNCHANGED <<mode, childDone, chain, carrierFailed, queued, cancelled>>
Clear == Live /\ childDone /\ chain /\ chain' = FALSE
         /\ UNCHANGED <<mode, childDone, siblingDone, carrierFailed, queued, cancelled>>
SettleCarrier == Live /\ mode = "carrier" /\ ~chain /\ ~carrierFailed /\ carrierFailed' = TRUE
                 /\ UNCHANGED <<mode, childDone, siblingDone, chain, queued, cancelled>>
Publish == ~queued /\ (mode = "refused" \/
             (Live /\ ~chain /\ siblingDone /\ (mode # "carrier" \/ carrierFailed)))
           /\ queued' = TRUE
           /\ UNCHANGED <<mode, childDone, siblingDone, chain, carrierFailed, cancelled>>
Cancel == Live /\ ~queued /\ cancelled' = TRUE
          /\ UNCHANGED <<mode, childDone, siblingDone, chain, carrierFailed, queued>>
Next == FinishChild \/ FinishSibling \/ Clear \/ SettleCarrier \/ Publish \/ Cancel
Spec == Init /\ [][Next]_vars /\ WF_vars(Clear) /\ WF_vars(SettleCarrier) /\ WF_vars(Publish)
SafeWake == queued => (~cancelled /\ ~chain /\ (mode = "refused" \/
            (childDone /\ siblingDone /\ (mode # "carrier" \/ carrierFailed))))
History == mode = "historical" => (chain /\ ~queued)
Released == (mode = "refused" \/ (Live /\ childDone /\ siblingDone)) ~> (queued \/ cancelled)
=============================================================================
