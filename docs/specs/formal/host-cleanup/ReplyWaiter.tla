-------------------------- MODULE ReplyWaiter --------------------------
EXTENDS Naturals, FiniteSets

CONSTANTS SaveDeferral, VetoBlocksProof
VARIABLES phase, deferred, veto, held, required, tickets, peek, lost, claims
vars == <<phase, deferred, veto, held, required, tickets, peek, lost, claims>>

\* One queued reply on an open thread with current membership. Ordinary
\* pair recovery skips it. An aborted predecessor may still need proof.
Init == /\ phase = "pairWait" /\ deferred = FALSE /\ held = TRUE /\ required = 1
        /\ veto \in BOOLEAN /\ tickets = {} /\ peek = 0 /\ lost = FALSE /\ claims = 0

\* Original fenced cancellation, joined dispatch and zero submissions.
Cancel == /\ phase = "pairWait"
          /\ phase' = IF ~SaveDeferral THEN "settled"
                      ELSE IF veto /\ VetoBlocksProof THEN "unsettled"
                      ELSE "certified"
          /\ UNCHANGED <<deferred, veto, held, required, tickets, peek, lost, claims>>

Finish == /\ phase = "certified" /\ phase' = "settled" /\ deferred' = TRUE
          /\ UNCHANGED <<veto, held, required, tickets, peek, lost, claims>>

Boot == /\ phase \in {"settled", "unsettled"} /\ phase' = "ready"
        /\ tickets' = IF deferred THEN {"startup"} ELSE {}
        /\ UNCHANGED <<deferred, veto, held, required, peek, lost, claims>>

Clear == /\ phase = "ready" /\ held /\ held' = FALSE
         /\ UNCHANGED <<phase, deferred, veto, required, tickets, peek, lost, claims>>

Quiescent == /\ phase = "ready" /\ veto /\ veto' = FALSE
             /\ UNCHANGED <<phase, deferred, held, required, tickets, peek, lost, claims>>

Coalesce == /\ phase = "ready" /\ required = 1 /\ required' = 2
            /\ UNCHANGED <<phase, deferred, veto, held, tickets, peek, lost, claims>>

\* put_once keeps the original ticket across get and the FIFO wait.
Tick == /\ phase = "ready" /\ deferred /\ tickets = {}
        /\ tickets' = tickets \cup {"scheduler"}
        /\ UNCHANGED <<phase, deferred, veto, held, required, peek, lost, claims>>

Release == /\ tickets # {} /\ peek = 0 /\ ~lost /\ lost' = TRUE /\ tickets' = {}
           /\ UNCHANGED <<phase, deferred, veto, held, required, peek, claims>>

\* An unsettled predecessor refuses a deferred reservation. The worker
\* releases queue membership so a subsequent tick can retry.
Refuse == /\ tickets # {} /\ veto /\ tickets' = {}
          /\ UNCHANGED <<phase, deferred, veto, held, required, peek, lost, claims>>

Reserve == /\ ~veto /\ tickets # {} /\ peek = 0 /\ peek' = required
           /\ UNCHANGED <<phase, deferred, veto, held, required, tickets, lost, claims>>

\* At final admission a stale range defers. A successful CAS consumes the slot.
Admit == /\ peek > 0 /\ ~veto /\ ~held /\ phase = "ready" /\ tickets' = {}
         /\ IF peek = required
               THEN /\ phase' = "running" /\ claims' = claims + 1 /\ peek' = peek
               ELSE /\ phase' = phase /\ claims' = claims /\ peek' = 0
         /\ UNCHANGED <<deferred, veto, held, required, lost>>

Next == Cancel \/ Finish \/ Boot \/ Clear \/ Quiescent \/ Coalesce \/ Tick \/ Release \/ Refuse \/ Reserve \/ Admit
Spec == Init /\ [][Next]_vars
        /\ WF_vars(Cancel) /\ WF_vars(Finish) /\ WF_vars(Boot)
        /\ WF_vars(Tick) /\ WF_vars(Reserve) /\ WF_vars(Admit)

Safe == /\ Cardinality(tickets) <= 1 /\ claims <= 1
        /\ (claims > 0 => (~veto /\ ~held /\ tickets = {} /\ peek = required))
Reachable == (phase = "ready" /\ ~veto /\ ~held) ~> (claims = 1)
========================================================================
