-------------------------- MODULE AttachmentMedia --------------------------
EXTENDS Naturals, FiniteSets, TLC
VARIABLES owner, intent, latest, pending, cancelled, awake, stopping
vars == <<owner, intent, latest, pending, cancelled, awake, stopping>>

Init == /\ owner = "free" /\ intent = "paused" /\ latest = 0
        /\ pending = {} /\ cancelled = FALSE /\ awake = FALSE /\ stopping = FALSE
Register == /\ owner = "free" /\ owner' = "active" /\ intent' = "paused"
            /\ latest' = 0 /\ pending' = {} /\ cancelled' = FALSE
            /\ awake' = FALSE /\ stopping' = FALSE
Play == /\ owner = "active" /\ intent' = "playing"
        /\ UNCHANGED <<owner, latest, pending, cancelled, awake, stopping>>
Pause == /\ owner = "active" /\ intent' = "paused"
         /\ UNCHANGED <<owner, latest, pending, cancelled, awake, stopping>>
Seek(n) == /\ owner = "active" /\ n > latest
           /\ latest' = n /\ pending' = pending \cup {n}
           /\ UNCHANGED <<owner, intent, cancelled, awake, stopping>>
Complete(n) == /\ n \in pending /\ pending' = pending \ {n}
               \* Both old and newest completions preserve explicit intent.
               /\ UNCHANGED <<owner, intent, latest, cancelled, awake, stopping>>
Cancel == /\ owner = "active" /\ owner' = "retiring" /\ cancelled' = TRUE
          /\ UNCHANGED <<intent, latest, pending, awake, stopping>>
Wake == /\ owner = "retiring" /\ cancelled /\ awake' = TRUE
        /\ UNCHANGED <<owner, intent, latest, pending, cancelled, stopping>>
Null == /\ owner = "retiring" /\ cancelled /\ awake /\ stopping' = TRUE
        /\ UNCHANGED <<owner, intent, latest, pending, cancelled, awake>>
Release == /\ owner = "retiring" /\ stopping /\ owner' = "free"
           /\ pending' = {}
           /\ UNCHANGED <<intent, latest, cancelled, awake, stopping>>
Next == Register \/ Play \/ Pause \/ Cancel \/ Wake \/ Null \/ Release
        \/ (\E n \in 1..3 : Seek(n) \/ Complete(n))
Spec == Init /\ [][Next]_vars
TypeOK == /\ owner \in {"free", "active", "retiring"}
          /\ intent \in {"paused", "playing"} /\ latest \in 0..3
          /\ pending \subseteq 1..3
CancelBeforeWake == awake => cancelled
CancelBeforeNull == stopping => (cancelled /\ awake)
PausedCompletion == [][(intent = "paused" /\ (\E n \in 1..3 : Complete(n)))
                       => intent' = "paused"]_vars
=============================================================================
