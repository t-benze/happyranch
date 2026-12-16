----------------------------- MODULE CensusRead -----------------------------
EXTENDS Naturals, Sequences
\* One preparation owner/candidate, peer, runner recall/audit or observer
\* owner read. Each starts with fresh receipts and its own 300 ms tick.
\* "use" passes the final reply to existing validation. "refuse" denies
\* the candidate or leaves that observation incomplete. Uncertain includes
\* capture or publication failure even when stdout looks like a busy reply.
VARIABLES phase, receipts, ticks, reader
vars == <<phase, receipts, ticks, reader>>
\* Only preparation candidate recalls and peer task pages accept unavailable.
expanded == reader \in {"candidate", "peer"}
Transient == {"busy", "deadline"} \cup (IF expanded THEN {"unavailable"} ELSE {})
Responses == Transient \cup {"ok", "other", "uncertain", "unavailable"}

Init == /\ reader \in {"preparationOwner", "observerOwner", "candidate", "peer", "runner"}
        /\ phase = "read" /\ receipts = <<>> /\ ticks = 0

Capture ==
    /\ phase = "read"
    /\ \E r \in Responses:
        /\ receipts' = Append(receipts, r)
        /\ phase' = CASE r = "uncertain" -> "halt"
                      [] r = "ok" -> "use"
                      [] r \in Transient /\ Len(receipts) = 0 -> "delay"
                      [] OTHER -> "refuse"
    /\ UNCHANGED <<ticks, reader>>
Delay == /\ phase = "delay"
         /\ ticks' = ticks + 1 /\ phase' = "read"
         /\ UNCHANGED <<receipts, reader>>
Done == phase \in {"use", "refuse", "halt"}
Next == Capture \/ Delay \/ (Done /\ UNCHANGED vars)

Bounded == Len(receipts) <= 2 /\ ticks <= 1
RetryScope == Len(receipts) = 2 => receipts[1] \in Transient /\ ticks = 1
              /\ (reader = "preparationOwner" => receipts[1] \in {"busy", "deadline"})
Evidence == IF Len(receipts) = 0 THEN ~Done
            ELSE LET last == receipts[Len(receipts)] IN
                /\ (phase = "halt") = (last = "uncertain")
                /\ (phase = "use") = (last = "ok")
                /\ (last = "other" \/ (last = "unavailable" /\ ~expanded) \/ (last \in Transient /\ Len(receipts) = 2))
                    => phase = "refuse"
                /\ (last \in Transient /\ Len(receipts) = 1) => ~Done
=============================================================================
