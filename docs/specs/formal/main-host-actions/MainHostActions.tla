------------------------- MODULE MainHostActions -------------------------
EXTENDS Naturals, TLC
CONSTANT AllowStaleRead, AllowContextless
VARIABLES attempt, pending, partial, cleanupUnknown, epoch, sourceEpoch,
          observation, fresh, offered, intents, sends, remaining, retired
vars == <<attempt, pending, partial, cleanupUnknown, epoch, sourceEpoch,
          observation, fresh, offered, intents, sends, remaining, retired>>
States == {"issued", "expired", "cancelled", "recovered", "none", "unknown"}
Init == /\ attempt = 0 /\ pending = FALSE /\ partial = FALSE
        /\ cleanupUnknown = FALSE /\ epoch = 0 /\ sourceEpoch = 0
        /\ observation = "issued" /\ fresh = TRUE /\ offered = FALSE
        /\ intents = 0 /\ sends = 0 /\ remaining = 0 /\ retired = FALSE
Click == /\ ~pending /\ ~retired /\ attempt < 3
         /\ (attempt = 0 \/ offered)
         /\ attempt' = attempt + 1 /\ pending' = TRUE
         /\ epoch' = epoch + 1 /\ fresh' = FALSE /\ offered' = FALSE
         /\ intents' = intents + 1 /\ sends' = sends + 1 /\ remaining' = 2
         /\ UNCHANGED <<partial, cleanupUnknown, sourceEpoch, observation, retired>>
Terminal == /\ pending /\ remaining > 0
            /\ \E outcome \in {"partial", "completed", "denied", "lost"}:
                /\ partial' = (partial \/ outcome = "partial")
                /\ cleanupUnknown' = (cleanupUnknown \/ outcome = "partial")
            /\ pending' = FALSE /\ epoch' = epoch + 1
            /\ fresh' = FALSE /\ offered' = FALSE
            /\ UNCHANGED <<attempt, sourceEpoch, observation, intents, sends, remaining, retired>>
Tick == /\ pending /\ remaining > 0 /\ remaining' = remaining - 1
        /\ UNCHANGED <<attempt, pending, partial, cleanupUnknown, epoch, sourceEpoch,
                       observation, fresh, offered, intents, sends, retired>>
Deadline == /\ pending /\ remaining = 0
            /\ pending' = FALSE /\ epoch' = epoch + 1
            /\ fresh' = FALSE /\ offered' = FALSE
            /\ UNCHANGED <<attempt, partial, cleanupUnknown, sourceEpoch,
                           observation, intents, sends, remaining, retired>>
Read == /\ ~pending /\ ~retired
        /\ \E origin \in 0..epoch, state \in States:
            /\ sourceEpoch' = origin
            /\ observation' = state
            /\ fresh' = (origin = epoch \/ AllowStaleRead)
            /\ partial' = partial /\ ~(fresh' /\ state \in {"recovered", "none", "issued"})
            /\ offered' = fresh' /\ (state = "expired" \/
                 (state = "cancelled" /\ (partial' \/ AllowContextless)))
        /\ UNCHANGED <<attempt, pending, cleanupUnknown, epoch, intents, sends, remaining, retired>>
CheckAgain == /\ fresh' = FALSE /\ offered' = FALSE
              /\ UNCHANGED <<attempt, pending, partial, cleanupUnknown, epoch,
                             sourceEpoch, observation, intents, sends, remaining, retired>>
Retire == /\ ~retired /\ retired' = TRUE /\ pending' = FALSE
          /\ partial' = FALSE /\ offered' = FALSE /\ fresh' = FALSE
          /\ UNCHANGED <<attempt, cleanupUnknown, epoch, sourceEpoch,
                         observation, intents, sends, remaining>>
Next == Click \/ Terminal \/ Tick \/ Deadline \/ Read \/ CheckAgain \/ Retire
TypeOK == /\ attempt \in 0..3 /\ pending \in BOOLEAN /\ partial \in BOOLEAN
          /\ cleanupUnknown \in BOOLEAN /\ retired \in BOOLEAN /\ epoch \in 0..6 /\ sourceEpoch \in 0..6
          /\ observation \in States /\ fresh \in BOOLEAN /\ offered \in BOOLEAN
          /\ intents \in 0..3 /\ sends \in 0..3 /\ remaining \in 0..2
OneSendPerIntent == sends = intents /\ sends = attempt
NoPendingOffer == pending => ~offered
NewReadRequired == offered => fresh /\ sourceEpoch = epoch
PartialProofRequired == offered /\ observation = "cancelled" => partial /\ cleanupUnknown
RetiredContextEmpty == retired => ~pending /\ ~partial /\ ~offered
Spec == Init /\ [][Next]_vars
=============================================================================
