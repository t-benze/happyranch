--------------------------- MODULE NativeSignIn ---------------------------
EXTENDS Naturals, FiniteSets
VARIABLES phase, generation, attempt, saved, pending, inFlight, sent, usable, stale
vars == <<phase, generation, attempt, saved, pending, inFlight, sent, usable, stale>>

Init == /\ phase = "out" /\ generation = 0 /\ attempt = 0
        /\ saved = 0 /\ pending = FALSE /\ inFlight = FALSE
        /\ sent = {} /\ usable = 0 /\ stale = FALSE

Begin == /\ phase = "out" /\ generation < 2
         /\ phase' = "waiting" /\ generation' = generation + 1
         /\ attempt' = generation + 1
         /\ sent' = {}
         /\ UNCHANGED <<saved, pending, inFlight, usable, stale>>
Callback == /\ phase = "waiting" /\ attempt = generation
            /\ phase' = "saving" /\ saved' = 1
            /\ UNCHANGED <<generation, attempt, pending, inFlight, sent, usable, stale>>
Publish == /\ phase = "saving" /\ attempt = generation
           /\ phase' = "signed" /\ usable' = saved
           /\ stale' = stale \/ attempt # generation
           /\ UNCHANGED <<generation, attempt, saved, pending, inFlight, sent>>
Cancel == /\ phase \in {"waiting", "saving"} /\ generation < 3
          /\ generation' = generation + 1 /\ phase' = "out" /\ saved' = 0
          /\ usable' = 0
          /\ UNCHANGED <<attempt, pending, inFlight, sent, stale>>
MarkPending == /\ phase = "signed" /\ saved < 3
               /\ pending' = TRUE /\ usable' = 0 /\ phase' = "pending"
               /\ UNCHANGED <<generation, attempt, saved, inFlight, sent, stale>>
SendRefresh == /\ phase = "pending" /\ pending /\ saved \notin sent
               /\ inFlight' = TRUE /\ sent' = sent \cup {saved} /\ phase' = "refreshing"
               /\ UNCHANGED <<generation, attempt, saved, pending, usable, stale>>
PersistRotation == /\ phase = "refreshing" /\ inFlight /\ pending
                   /\ saved' = saved + 1 /\ pending' = FALSE /\ inFlight' = FALSE
                   /\ phase' = "signed" /\ usable' = saved + 1
                   /\ UNCHANGED <<generation, attempt, sent, stale>>
LostReply == /\ phase = "refreshing"
             /\ phase' = "out" /\ saved' = 0 /\ usable' = 0 /\ pending' = FALSE /\ inFlight' = FALSE
             /\ UNCHANGED <<generation, attempt, sent, stale>>
RestartPending == /\ pending
                  /\ phase' = "out" /\ saved' = 0 /\ usable' = 0 /\ pending' = FALSE /\ inFlight' = FALSE
                  /\ UNCHANGED <<generation, attempt, sent, stale>>
Logout == /\ phase = "signed"
          /\ phase' = "out" /\ saved' = 0 /\ usable' = 0
          /\ UNCHANGED <<generation, attempt, pending, inFlight, sent, stale>>
Next == Begin \/ Callback \/ Publish \/ Cancel \/ MarkPending \/ SendRefresh
        \/ PersistRotation \/ LostReply \/ RestartPending \/ Logout
Spec == Init /\ [][Next]_vars
NoStalePublication == ~stale
NoUseBeforePersistence == usable = 0 \/ (usable = saved /\ ~pending /\ ~inFlight)
RefreshHasPendingMarker == inFlight => pending
NoIssuedOldUse == usable = 0 \/ usable \notin sent
=============================================================================
