--------------------------- MODULE RepoFailure ---------------------------
EXTENDS Naturals
CONSTANT BareCommit
VARIABLES phase, kind, history, evidence, live, nextWriter, gate, ready

vars == <<phase, kind, history, evidence, live, nextWriter, gate, ready>>
Eligible == kind \in {"veto", "private"} /\ ready
Resolved == history = "settled" /\ nextWriter = "settled"
Init == /\ phase = "entered" /\ kind = "none"
        /\ history = "active" /\ evidence = FALSE /\ live = TRUE
        /\ nextWriter = "active" /\ gate = TRUE /\ ready = FALSE

\* One request owns the gate. A second writer has already reserved its ID.
Refuse == /\ phase = "entered"
          /\ kind' \in {"veto", "private", "claimAttempt", "otherFailure"}
          /\ phase' = "draining"
          /\ UNCHANGED <<history, evidence, live, nextWriter, gate, ready>>

\* Only the original exception, all work ended and stable, no cancellation,
\* naming and the same compensation journal and cache can yield ready.
Drain == /\ phase = "draining"
         /\ ready' \in BOOLEAN
         /\ phase' = "reconciled"
         /\ UNCHANGED <<kind, history, evidence, live, nextWriter, gate>>

Release == /\ phase = "reconciled"
           /\ gate' = FALSE /\ phase' = "terminal"
           /\ UNCHANGED <<kind, history, evidence, live, nextWriter, ready>>

LaterRepair == /\ phase \notin {"offline", "runnable"}
               /\ ~gate /\ nextWriter = "active"
               /\ nextWriter' = "settled"
               /\ UNCHANGED <<phase, kind, history, evidence, live, gate, ready>>

Commit == /\ phase = "terminal"
          /\ phase' = "committed"
          /\ history' = IF Eligible THEN "settled" ELSE "unknown"
          /\ evidence' = (Eligible /\ ~BareCommit)
          /\ UNCHANGED <<kind, live, nextWriter, gate, ready>>

\* Aborted insert/commit leaves only active. Lost acknowledgement preserves
\* the committed pair with its live reservation until process exit.
Abort == /\ phase \in {"terminal", "committed"}
         /\ phase' = "lost"
         /\ UNCHANGED <<kind, history, evidence, live, nextWriter, gate, ready>>
Ack == /\ phase = "committed"
       /\ phase' = "done" /\ live' = FALSE
       /\ UNCHANGED <<kind, history, evidence, nextWriter, gate, ready>>

\* Cold readers see durable v1 history alone. Other holds are out of scope.
Restart == /\ phase \notin {"offline", "runnable"}
           /\ phase' = IF Resolved THEN "runnable" ELSE "offline"
           /\ gate' = FALSE /\ live' = FALSE
           /\ UNCHANGED <<kind, history, evidence, nextWriter, ready>>

Next == Refuse \/ Drain \/ Release \/ LaterRepair \/ Commit \/ Abort \/ Ack \/ Restart
Spec == Init /\ [][Next]_vars
Atomic == (history = "settled") <=> evidence
Original == evidence => Eligible
Owns == gate => (history = "active" /\ nextWriter = "active" /\ live)
Retained == phase = "lost" => live
Cold == phase = "runnable" => (evidence /\ Eligible /\ nextWriter = "settled")
=========================================================================
