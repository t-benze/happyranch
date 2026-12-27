---------------------------- MODULE AccountSignin ----------------------------
EXTENDS Integers, FiniteSets
VARIABLES epoch, key, stored, token, spent, refresh, exchange, leaving, signedOut, usable, closing, closed
vars == <<epoch, key, stored, token, spent, refresh, exchange, leaving, signedOut, usable, closing, closed>>

Init == /\ epoch = 0 /\ key = TRUE /\ stored = 1 /\ token = 1
        /\ spent = {} /\ refresh = "idle" /\ exchange = -1
        /\ leaving = FALSE /\ signedOut = FALSE /\ usable = TRUE
        /\ closing = FALSE /\ closed = FALSE

IssueRefresh == /\ ~closing /\ ~closed /\ ~leaving /\ ~signedOut /\ refresh = "idle"
                /\ token > 0 /\ token < 3 /\ token \notin spent
                /\ refresh' = "issued" /\ stored' = 0
                /\ UNCHANGED <<epoch, key, token, spent, exchange, leaving, signedOut, usable, closing, closed>>

SaveSuccessor == /\ refresh = "issued"
                 /\ refresh' = "idle" /\ spent' = spent \cup {token}
                 /\ token' = token + 1 /\ stored' = token + 1
                 /\ UNCHANGED <<epoch, key, exchange, leaving, signedOut, usable, closing, closed>>

SaveFailed == /\ refresh = "issued"
              /\ refresh' = "idle" /\ spent' = spent \cup {token}
              /\ token' = token + 1 /\ stored' = 0
              /\ UNCHANGED <<epoch, key, exchange, leaving, signedOut, usable, closing, closed>>

Ambiguous == /\ refresh = "issued" /\ refresh' = "idle"
             /\ spent' = spent \cup {token} /\ token' = 0 /\ stored' = 0
             /\ usable' = FALSE
             /\ UNCHANGED <<epoch, key, exchange, leaving, signedOut, closing, closed>>

Definite503 == /\ refresh = "issued" /\ refresh' = "idle" /\ usable' = FALSE /\ stored' = token
               /\ UNCHANGED <<epoch, key, token, spent, exchange, leaving, signedOut, closing, closed>>

BeginExchange == /\ ~closing /\ ~closed /\ exchange = -1 /\ ~leaving /\ ~signedOut
                 /\ exchange' = epoch
                 /\ UNCHANGED <<epoch, key, stored, token, spent, refresh, leaving, signedOut, usable, closing, closed>>

FinishExchange == /\ exchange >= 0 /\ refresh = "idle"
                  /\ exchange' = -1
                  /\ IF exchange = epoch /\ key /\ ~leaving /\ ~signedOut /\ ~closing /\ ~closed
                        THEN /\ token' = 1 /\ stored' = 1 /\ usable' = TRUE /\ spent' = {}
                        ELSE UNCHANGED <<token, stored, usable, spent>>
                  /\ UNCHANGED <<epoch, key, refresh, leaving, signedOut, closing, closed>>

Cancel == /\ epoch < 2 /\ exchange >= 0 /\ epoch' = epoch + 1
          /\ UNCHANGED <<key, stored, token, spent, refresh, exchange, leaving, signedOut, usable, closing, closed>>

RequestSignout == /\ ~closing /\ ~closed /\ ~leaving /\ ~signedOut /\ leaving' = TRUE
                  /\ UNCHANGED <<epoch, key, stored, token, spent, refresh, exchange, signedOut, usable, closing, closed>>

IssueSignoutRefresh == /\ leaving /\ refresh = "idle" /\ token > 0 /\ token < 3 /\ token \notin spent
                       /\ refresh' = "logout-issued" /\ stored' = 0 /\ usable' = FALSE
                       /\ UNCHANGED <<epoch, key, token, spent, exchange, leaving, signedOut, closing, closed>>

SignoutSuccessor == /\ refresh = "logout-issued"
                    /\ refresh' = "logout-done" /\ spent' = spent \cup {token} /\ token' = token + 1
                    /\ UNCHANGED <<epoch, key, stored, exchange, leaving, signedOut, usable, closing, closed>>

SignoutAmbiguous == /\ refresh = "logout-issued"
                    /\ refresh' = "logout-done" /\ spent' = spent \cup {token} /\ token' = 0
                    /\ UNCHANGED <<epoch, key, stored, exchange, leaving, signedOut, usable, closing, closed>>

Signout503 == /\ refresh = "logout-issued" /\ refresh' = "logout-done"
              /\ UNCHANGED <<epoch, key, stored, token, spent, exchange, leaving, signedOut, usable, closing, closed>>

UncertainSignout == /\ leaving /\ refresh = "logout-done" /\ epoch < 3
                    /\ epoch' = epoch + 1 /\ token' = 0 /\ leaving' = FALSE /\ usable' = FALSE
                    /\ refresh' = "idle"
                    /\ UNCHANGED <<key, stored, spent, exchange, signedOut, closing, closed>>

FinishSignout == /\ leaving /\ refresh \in {"idle", "logout-done"} /\ epoch < 3
                 /\ epoch' = epoch + 1 /\ key' = FALSE /\ stored' = 0 /\ token' = 0
                 /\ signedOut' = TRUE /\ leaving' = FALSE /\ usable' = FALSE
                 /\ refresh' = "idle"
                 /\ UNCHANGED <<spent, exchange, closing, closed>>

RequestClose == /\ ~closing /\ ~closed /\ epoch < 3
                /\ closing' = TRUE /\ usable' = FALSE
                /\ UNCHANGED <<epoch, key, stored, token, spent, refresh, exchange, leaving, signedOut, closed>>

FinishClose == /\ closing /\ refresh = "idle" /\ ~leaving /\ epoch < 3
               /\ epoch' = epoch + 1 /\ closing' = FALSE /\ closed' = TRUE
               /\ usable' = FALSE
               /\ UNCHANGED <<key, stored, token, spent, refresh, exchange, leaving, signedOut>>

Reopen == /\ closed /\ closed' = FALSE /\ token' = stored /\ usable' = FALSE
          /\ UNCHANGED <<epoch, key, stored, spent, refresh, exchange, leaving, signedOut, closing>>

Next == IssueRefresh \/ SaveSuccessor \/ SaveFailed \/ Ambiguous \/ Definite503
        \/ BeginExchange \/ FinishExchange \/ Cancel \/ RequestSignout \/ FinishSignout
        \/ IssueSignoutRefresh \/ SignoutSuccessor \/ SignoutAmbiguous \/ Signout503 \/ UncertainSignout
        \/ RequestClose \/ FinishClose \/ Reopen
Spec == Init /\ [][Next]_vars
NoResurrection == signedOut => ~key /\ stored = 0 /\ token = 0 /\ ~usable
NoRefreshReplay == token = 0 \/ token \notin spent
NoOfflineCustody == token = 0 => ~usable
NoStoredReplay == stored = 0 \/ stored \notin spent
ClosedAdmission == (closing \/ closed) => ~usable
=============================================================================
