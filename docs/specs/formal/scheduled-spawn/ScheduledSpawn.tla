--------------------------- MODULE ScheduledSpawn ---------------------------
EXTENDS Naturals, Sequences, FiniteSets

\* One source, up to two occurrences. A was admitted at the first snapshot.
\* B is always a fresh request. An identity change includes team/owner edits.
CONSTANT Fault
VARIABLES kind, epoch, changed, phase, work, history, roots, links, audit,
          stages, visible, queued, claimed, lost
vars == <<kind, epoch, changed, phase, work, history, roots, links, audit,
          stages, visible, queued, claimed, lost>>

Ids(e, n) == [i \in 1..n |-> <<e, i>>]
Items(seq) == {seq[i] : i \in DOMAIN seq}
Result(who, n, outcome) ==
    [slot |-> epoch, revision |-> changed, winner |-> who,
     ids |-> Ids(epoch, n), status |-> outcome]
HasFile(r) == r.status \in {"fired", "expired", "noNext", "armed", "completed"}
Receipts(r) ==
    IF r.winner = "tail" THEN <<r.status>>
    ELSE (IF kind = "schedule" /\ r.status # "armed" THEN <<r.status>> ELSE <<>>)
      \o (IF Len(r.ids) > 0 THEN <<<<"spawned", r.ids>>>> ELSE <<>>)
      \o <<IF kind = "schedule" THEN "completed" ELSE r.status>>
Pending == Items(roots) \ claimed
Latest == {r \in Items(history) : HasFile(r) /\
    ~\E later \in Items(history) : HasFile(later) /\ later.slot > r.slot}

Init ==
    /\ kind \in {"schedule", "wake"} /\ epoch = 1 /\ changed = "initial"
    /\ phase = "open" /\ work = {} /\ history = <<>>
    /\ roots = <<>> /\ links = <<>> /\ audit = <<>>
    /\ stages = {} /\ visible = {} /\ queued = {} /\ claimed = {} /\ lost = FALSE

Change ==
    /\ phase = "open" /\ changed = "initial"
    /\ changed' \in IF kind = "schedule" THEN {"renewed", "replaced"} ELSE {"replaced"}
    /\ UNCHANGED <<kind, epoch, phase, work, history, roots, links, audit,
                   stages, visible, queued, claimed, lost>>

\* The writer excludes other selection and settlement until Commit or Abort.
\* A routine fault has already rolled back the failing routine's savepoint.
Prepare(r) ==
    /\ phase = "open"
    /\ r.winner # "A" \/ (epoch = 1 /\ changed = "initial") \/ Fault = "stale"
    /\ phase' = "writing" /\ work' = {r}
    /\ stages' = IF HasFile(r) /\ Fault # "stage" THEN stages \cup {r} ELSE stages
    /\ roots' = IF Fault = "early" THEN roots \o r.ids ELSE roots
    /\ UNCHANGED <<kind, epoch, changed, history, links, audit, visible, queued, claimed, lost>>

\* A renewal invalidates stale callback inputs but retains the original
\* producer. After replacement or advancement only a fresh tail can settle.
OriginalTail ==
    /\ epoch = 1 /\ changed # "replaced"
    /\ changed # "renewed" \/ Fault # "renewal"
    /\ \E reason \in {"timeout", "noCallback", "failure"} : Prepare(Result("tail", 0, reason))

Select ==
    \/ OriginalTail
    \/ /\ epoch # 1 \/ changed = "replaced"
       /\ \E reason \in {"timeout", "noCallback", "failure"} : Prepare(Result("tail", 0, reason))
    \/ \E who \in {"A", "B"} :
        IF kind = "schedule" THEN
            \E s \in {"armed", "fired", "expired", "noNext"} : Prepare(Result(who, 1, s))
        ELSE \E n \in 0..3 : Prepare(Result(who, n, IF n = 3 THEN "completed" ELSE "partial"))

Commit ==
    /\ phase = "writing"
    /\ \E r \in work :
        /\ roots' = roots \o r.ids /\ links' = links \o r.ids
        /\ history' = Append(history, r) /\ audit' = Append(audit, Receipts(r))
    /\ phase' = "done" /\ work' = {}
    /\ UNCHANGED <<kind, epoch, changed, stages, visible, queued, claimed, lost>>

Abort ==
    /\ phase = "writing" /\ phase' = "open" /\ work' = {}
    /\ stages' = stages \ work
    /\ UNCHANGED <<kind, epoch, changed, history, roots, links, audit,
                   visible, queued, claimed, lost>>

\* Later genuine schedule claim, including after failure at equal success count.
Advance ==
    /\ kind = "schedule" /\ epoch = 1 /\ phase = "done"
    /\ history[1].status \in {"armed", "noCallback", "timeout", "failure"}
    /\ epoch' = 2 /\ phase' = "open"
    /\ UNCHANGED <<kind, changed, work, history, roots, links, audit,
                   stages, visible, queued, claimed, lost>>

\* A failed replace leaves its masked input. Replaying a consumed request
\* or an old tail is a stutter. A successful repair consumes only its stage.
Publish ==
    /\ phase \in {"done", "recovered"}
    /\ \E r \in stages :
        /\ visible' = IF (r \in Latest /\ Fault # "discard") \/ Fault = "unbound" THEN {r} ELSE visible
        /\ stages' = stages \ {r}
    /\ UNCHANGED <<kind, epoch, changed, phase, work, history, roots, links, audit,
                   queued, claimed, lost>>

Dispatch ==
    /\ phase = "done"
    /\ \E t \in Pending \ queued : queued' = queued \cup {t}
    /\ UNCHANGED <<kind, epoch, changed, phase, work, history, roots, links, audit,
                   stages, visible, claimed, lost>>

Crash ==
    /\ ~lost /\ lost' = TRUE /\ phase' = "cold" /\ work' = {} /\ queued' = {}
    /\ UNCHANGED <<kind, epoch, changed, history, roots, links, audit, stages, visible, claimed>>

Sweep ==
    /\ phase = "cold" /\ phase' = "recovered" /\ queued' = Pending
    /\ UNCHANGED <<kind, epoch, changed, work, history, roots, links, audit,
                   stages, visible, claimed, lost>>

Claim ==
    /\ \E t \in queued : claimed' = claimed \cup {t} /\ queued' = queued \ {t}
    /\ UNCHANGED <<kind, epoch, changed, phase, work, history, roots, links,
                   audit, stages, visible, lost>>

Downgrade ==
    /\ Fault = "tail" /\ phase = "done"
    /\ audit' = Append(audit, <<"timeout">>)
    /\ UNCHANGED <<kind, epoch, changed, phase, work, history, roots, links,
                   stages, visible, queued, claimed, lost>>

Next == Change \/ Select \/ Commit \/ Abort \/ Advance \/ Publish \/ Dispatch
        \/ Crash \/ Sweep \/ Claim \/ Downgrade \/ UNCHANGED vars

\* A returned producer cannot silently skip its still-eligible renewal.
TailEnabled ==
    (phase = "open" /\ epoch = 1 /\ changed = "renewed") => ENABLED OriginalTail
Exact ==
    /\ roots = links /\ Len(history) = Len(audit)
    /\ roots = (IF Len(history) >= 1 THEN history[1].ids ELSE <<>>)
                \o (IF Len(history) = 2 THEN history[2].ids ELSE <<>>)
    /\ \A i \in DOMAIN history :
        /\ history[i].slot = i /\ audit[i] = Receipts(history[i])
        /\ history[i].winner = "A" => (i = 1 /\ history[i].revision = "initial")
SafeFile ==
    /\ visible \subseteq Items(history)
    /\ \A r \in visible : HasFile(r)
    /\ Latest \subseteq (visible \cup stages)
Delivery ==
    /\ queued \subseteq Pending /\ claimed \subseteq Items(roots)
    /\ phase = "recovered" => queued = Pending
=============================================================================
