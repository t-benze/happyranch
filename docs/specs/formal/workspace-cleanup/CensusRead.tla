----------------------------- MODULE CensusRead -----------------------------
EXTENDS Naturals, Sequences
\* One candidate read or one acting-task recall in the before or after
\* observation. Each starts with fresh receipts and its own 300 ms tick.
\* "use" passes the final reply to existing validation. "refuse" denies
\* the candidate or leaves that observation incomplete. Uncertain includes
\* capture or publication failure even when stdout looks like a busy reply.
VARIABLES phase, receipts, ticks
vars == <<phase, receipts, ticks>>
Transient == {"busy", "deadline"}
Responses == Transient \cup {"ok", "other", "uncertain"}

Init == /\ phase = "read" /\ receipts = <<>> /\ ticks = 0

Capture ==
    /\ phase = "read"
    /\ \E r \in Responses:
        /\ receipts' = Append(receipts, r)
        /\ phase' = CASE r = "uncertain" -> "halt"
                      [] r = "ok" -> "use"
                      [] r \in Transient /\ Len(receipts) = 0 -> "delay"
                      [] OTHER -> "refuse"
    /\ UNCHANGED ticks
Delay == /\ phase = "delay"
         /\ ticks' = ticks + 1 /\ phase' = "read"
         /\ UNCHANGED receipts
Done == phase \in {"use", "refuse", "halt"}
Next == Capture \/ Delay \/ (Done /\ UNCHANGED vars)

Bounded == Len(receipts) <= 2 /\ ticks <= 1
RetryScope == Len(receipts) = 2 => receipts[1] \in Transient /\ ticks = 1
Evidence == IF Len(receipts) = 0 THEN ~Done
            ELSE LET last == receipts[Len(receipts)] IN
                /\ (phase = "halt") = (last = "uncertain")
                /\ (phase = "use") = (last = "ok")
                /\ (last = "other" \/ (last \in Transient /\ Len(receipts) = 2))
                    => phase = "refuse"
                /\ (last \in Transient /\ Len(receipts) = 1) => ~Done
=============================================================================
