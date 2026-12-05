------------------------- MODULE ThreadFileClient -------------------------
EXTENDS Naturals
CONSTANT UnsafeResend
VARIABLES phase, requests, committed, receipt, verified, saved
vars == <<phase, requests, committed, receipt, verified, saved>>

Init == /\ phase = "ready" /\ requests = 0 /\ committed = FALSE
        /\ receipt = "none" /\ verified = FALSE /\ saved = FALSE

Send == /\ phase = "ready" /\ requests = 0
        /\ phase' = "sending" /\ requests' = 1
        /\ UNCHANGED <<committed, receipt, verified, saved>>

\* The original request can commit even after the client lost its response.
Commit == /\ requests = 1 /\ ~committed /\ phase \in {"sending", "unknown"}
          /\ committed' = TRUE
          /\ UNCHANGED <<phase, requests, receipt, verified, saved>>
Lose == /\ phase = "sending" /\ phase' = "unknown"
        /\ UNCHANGED <<requests, committed, receipt, verified, saved>>
Reply == /\ phase = "sending" /\ committed
         /\ phase' = "sent" /\ receipt' = "committed"
         /\ UNCHANGED <<requests, committed, verified, saved>>
Status == /\ phase = "unknown"
          /\ phase' = IF committed THEN "sent" ELSE "unknown"
          /\ receipt' = IF committed THEN "committed" ELSE "inflight"
          /\ UNCHANGED <<requests, committed, verified, saved>>
\* Regression: an unknown result is treated as permission for a new send ID.
Resend == /\ UnsafeResend /\ phase = "unknown" /\ requests = 1
          /\ requests' = 2
          /\ UNCHANGED <<phase, committed, receipt, verified, saved>>
VerifyDownload == /\ phase = "sent" /\ ~verified
                  /\ verified' = TRUE
                  /\ UNCHANGED <<phase, requests, committed, receipt, saved>>
Save == /\ verified /\ ~saved /\ saved' = TRUE
        /\ UNCHANGED <<phase, requests, committed, receipt, verified>>

Next == Send \/ Commit \/ Lose \/ Reply \/ Status \/ Resend \/ VerifyDownload \/ Save
Spec == Init /\ [][Next]_vars
OneSend == requests <= 1
HonestSent == phase = "sent" => committed /\ receipt = "committed"
VerifiedSave == saved => verified
=============================================================================
