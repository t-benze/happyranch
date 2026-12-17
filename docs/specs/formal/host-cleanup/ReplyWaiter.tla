-------------------------- MODULE ReplyWaiter --------------------------
EXTENDS Naturals, FiniteSets

CONSTANT SaveDeferral
VARIABLES phase, deferred, held, required, tickets, peek, lost, claims
vars == <<phase, deferred, held, required, tickets, peek, lost, claims>>

\* One unstarted queued reply behind a failed sibling. Pair recovery skips
\* it. All admission checks except the scoped cleanup hold are satisfied.
Init == /\ phase = "pairWait" /\ deferred = FALSE /\ held = TRUE /\ required = 1
        /\ tickets = {} /\ peek = 0 /\ lost = FALSE /\ claims = 0

\* Original fenced cancellation, joined dispatch and zero submissions.
Cancel == /\ phase = "pairWait"
          /\ phase' = IF SaveDeferral THEN "certified" ELSE "settled"
          /\ UNCHANGED <<deferred, held, required, tickets, peek, lost, claims>>

Finish == /\ phase = "certified" /\ phase' = "settled" /\ deferred' = TRUE
          /\ UNCHANGED <<held, required, tickets, peek, lost, claims>>

Boot == /\ phase = "settled" /\ phase' = "ready"
        /\ tickets' = IF deferred THEN {"startup"} ELSE {}
        /\ UNCHANGED <<deferred, held, required, peek, lost, claims>>

Clear == /\ phase = "ready" /\ held /\ held' = FALSE
         /\ UNCHANGED <<phase, deferred, required, tickets, peek, lost, claims>>

Coalesce == /\ phase = "ready" /\ required = 1 /\ required' = 2
            /\ UNCHANGED <<phase, deferred, held, tickets, peek, lost, claims>>

\* put_once keeps the original ticket across get and the FIFO wait.
Tick == /\ phase = "ready" /\ deferred /\ tickets = {}
        /\ tickets' = tickets \cup {"scheduler"}
        /\ UNCHANGED <<phase, deferred, held, required, peek, lost, claims>>

Release == /\ tickets # {} /\ peek = 0 /\ ~lost /\ lost' = TRUE /\ tickets' = {}
           /\ UNCHANGED <<phase, deferred, held, required, peek, claims>>

Reserve == /\ tickets # {} /\ peek = 0 /\ peek' = required
           /\ UNCHANGED <<phase, deferred, held, required, tickets, lost, claims>>

\* At final admission a stale range defers. A successful CAS consumes the slot.
Admit == /\ peek > 0 /\ ~held /\ phase = "ready" /\ tickets' = {}
         /\ IF peek = required
               THEN /\ phase' = "running" /\ claims' = claims + 1 /\ peek' = peek
               ELSE /\ phase' = phase /\ claims' = claims /\ peek' = 0
         /\ UNCHANGED <<deferred, held, required, lost>>

Next == Cancel \/ Finish \/ Boot \/ Clear \/ Coalesce \/ Tick \/ Release \/ Reserve \/ Admit
Spec == Init /\ [][Next]_vars
        /\ WF_vars(Cancel) /\ WF_vars(Finish) /\ WF_vars(Boot)
        /\ WF_vars(Tick) /\ WF_vars(Reserve) /\ WF_vars(Admit)

Safe == /\ Cardinality(tickets) <= 1 /\ claims <= 1
        /\ (claims > 0 => (~held /\ tickets = {} /\ peek = required))
Reachable == (phase = "ready" /\ ~held) ~> (claims = 1)
========================================================================
