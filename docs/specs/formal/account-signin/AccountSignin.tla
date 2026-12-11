---------------------------- MODULE AccountSignin ----------------------------
EXTENDS Integers, FiniteSets
VARIABLES epoch, key, stored, token, spent, refresh, exchange, leaving, signedOut, usable
vars == <<epoch, key, stored, token, spent, refresh, exchange, leaving, signedOut, usable>>

Init == /\ epoch = 0 /\ key = TRUE /\ stored = 1 /\ token = 1
        /\ spent = {} /\ refresh = "idle" /\ exchange = -1
        /\ leaving = FALSE /\ signedOut = FALSE /\ usable = TRUE

IssueRefresh == /\ ~leaving /\ ~signedOut /\ refresh = "idle"
                /\ token > 0 /\ token < 3 /\ token \notin spent
                /\ refresh' = "issued"
                /\ UNCHANGED <<epoch, key, stored, token, spent, exchange, leaving, signedOut, usable>>

SaveSuccessor == /\ refresh = "issued"
                 /\ refresh' = "idle" /\ spent' = spent \cup {token}
                 /\ token' = token + 1 /\ stored' = token + 1
                 /\ UNCHANGED <<epoch, key, exchange, leaving, signedOut, usable>>

SaveFailed == /\ refresh = "issued"
              /\ refresh' = "idle" /\ spent' = spent \cup {token}
              /\ token' = token + 1 /\ stored' = 0
              /\ UNCHANGED <<epoch, key, exchange, leaving, signedOut, usable>>

Ambiguous == /\ refresh = "issued" /\ refresh' = "idle"
             /\ spent' = spent \cup {token} /\ token' = 0 /\ stored' = 0
             /\ usable' = FALSE
             /\ UNCHANGED <<epoch, key, exchange, leaving, signedOut>>

Definite503 == /\ refresh = "issued" /\ refresh' = "idle" /\ usable' = FALSE
               /\ UNCHANGED <<epoch, key, stored, token, spent, exchange, leaving, signedOut>>

BeginExchange == /\ exchange = -1 /\ ~leaving /\ ~signedOut
                 /\ exchange' = epoch
                 /\ UNCHANGED <<epoch, key, stored, token, spent, refresh, leaving, signedOut, usable>>

FinishExchange == /\ exchange >= 0 /\ refresh = "idle"
                  /\ exchange' = -1
                  /\ IF exchange = epoch /\ key /\ ~leaving /\ ~signedOut
                        THEN /\ token' = 1 /\ stored' = 1 /\ usable' = TRUE /\ spent' = {}
                        ELSE UNCHANGED <<token, stored, usable, spent>>
                  /\ UNCHANGED <<epoch, key, refresh, leaving, signedOut>>

Cancel == /\ epoch < 2 /\ exchange >= 0 /\ epoch' = epoch + 1
          /\ UNCHANGED <<key, stored, token, spent, refresh, exchange, leaving, signedOut, usable>>

RequestSignout == /\ ~leaving /\ ~signedOut /\ leaving' = TRUE
                  /\ UNCHANGED <<epoch, key, stored, token, spent, refresh, exchange, signedOut, usable>>

FinishSignout == /\ leaving /\ refresh = "idle" /\ epoch < 3
                 /\ epoch' = epoch + 1 /\ key' = FALSE /\ stored' = 0 /\ token' = 0
                 /\ signedOut' = TRUE /\ leaving' = FALSE /\ usable' = FALSE
                 /\ UNCHANGED <<spent, refresh, exchange>>

Next == IssueRefresh \/ SaveSuccessor \/ SaveFailed \/ Ambiguous \/ Definite503
        \/ BeginExchange \/ FinishExchange \/ Cancel \/ RequestSignout \/ FinishSignout
Spec == Init /\ [][Next]_vars
NoResurrection == signedOut => ~key /\ stored = 0 /\ token = 0 /\ ~usable
NoRefreshReplay == token = 0 \/ token \notin spent
NoOfflineCustody == token = 0 => ~usable
=============================================================================
