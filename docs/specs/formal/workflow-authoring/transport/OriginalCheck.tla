--------------------------- MODULE OriginalCheck ---------------------------
EXTENDS Naturals, Sequences
CONSTANT Fault
VARIABLES pin, current, phase, sends, first
vars == <<pin, current, phase, sends, first>>

\* A single Check. Zero means the bridge has not seeded a generation.
Init == /\ pin \in {0, 1} /\ current = pin
        /\ phase = "prepare" /\ sends = <<>> /\ first = 0

\* Can interleave with journal access, bootstrap, re-auth, or app.status.
Switch == /\ phase # "done" /\ current < 3
          /\ current' = current + 1
          /\ UNCHANGED <<pin, phase, sends, first>>

\* Validate the generation and start the fetch in the same turn.
Dispatch ==
  /\ phase \in {"prepare", "refresh", "retry"}
  /\ IF pin # 0 /\ (current = pin \/ Fault = "repin")
        THEN /\ sends' = Append(sends, current) /\ phase' = "reply"
        ELSE /\ UNCHANGED sends /\ phase' = "done"
  /\ UNCHANGED <<pin, current, first>>

RetryOrStop == IF Fault = "refetch" THEN "retry" ELSE "done"
Reply ==
  /\ phase = "reply"
  /\ \E code \in {200, 401, 404, 409, 429, 503} :
       /\ first' = IF first = 0 THEN code ELSE first
       /\ phase' = IF current # pin THEN "done"
                   ELSE CASE code = 401 /\ first = 0 -> "refresh"
                          [] code = 409 -> "status"
                          [] code \in {429, 503} -> RetryOrStop
                          [] OTHER -> "done"
  /\ UNCHANGED <<pin, current, sends>>

Status == /\ phase = "status"
          /\ phase' = IF current = pin THEN RetryOrStop ELSE "done"
          /\ UNCHANGED <<pin, current, sends, first>>

Next == Switch \/ Dispatch \/ Reply \/ Status \/ (phase = "done" /\ UNCHANGED vars)

OriginalOnly == /\ \A i \in 1..Len(sends) : pin # 0 /\ sends[i] = pin
                /\ Len(sends) <= 2
                /\ Len(sends) = 2 => first = 401
=============================================================================
