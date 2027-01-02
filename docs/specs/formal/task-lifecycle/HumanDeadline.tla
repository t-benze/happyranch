--------------------------- MODULE HumanDeadline ---------------------------
EXTENDS NeverLaunchedCancelClose
CONSTANT Fault

\* The baseline has a stale lease and unknown journal entries. Each key
\* has its own authenticated caller generation. Only an uncommitted writer
\* can see the new lease or tentative command, event, audit and receipt.
VARIABLES tx, lease, due, released, delivery
extra == <<tx, lease, due, released, delivery>>
all == <<vars, extra>>
Owner(k) == IF k = "first" THEN 1 ELSE 2
Idle == [phase |-> "idle", checked |-> "", staged |-> "", owner |-> 0,
         lateGate |-> FALSE, lateCommit |-> FALSE, aborted |-> FALSE]
Start ==
    /\ Init /\ ~evidence /\ tx = Idle /\ lease = "stale"
    /\ due = FALSE /\ released = FALSE /\ delivery = "none"
Fence == Cancel /\ UNCHANGED extra
Clock ==
    /\ run = "cancelling" /\ ~due /\ due' = TRUE
    /\ UNCHANGED <<vars, tx, lease, released, delivery>>

Begin(k) ==
    /\ run = "cancelling" /\ tx = Idle /\ ~due
    /\ tx' = [Idle EXCEPT !.phase = "leased", !.checked = k, !.owner = Owner(k)]
    /\ UNCHANGED <<vars, lease, due, released, delivery>>
Stage(k, g) ==
    /\ tx.phase = "leased"
    /\ tx' = [tx EXCEPT !.phase = "staged", !.staged = k, !.owner = g]
    /\ UNCHANGED <<vars, lease, due, released, delivery>>
Gate ==
    /\ tx.phase = "staged"
    /\ (tx.checked = tx.staged \/ Fault = "anonymous")
    /\ (tx.owner = Owner(tx.checked) \/ Fault = "stolen")
    /\ (~due \/ Fault = "early")
    /\ tx' = [tx EXCEPT !.phase = "commit", !.lateGate = due]
    /\ UNCHANGED <<vars, lease, due, released, delivery>>

\* Only the underlying commit can still fail or cross the boundary.
Rollback ==
    /\ tx.phase \in {"leased", "staged", "commit"}
    /\ tx' = IF Fault = "redeem" /\ tx.phase = "commit"
             THEN [tx EXCEPT !.aborted = TRUE] ELSE Idle
    /\ lease' = IF Fault = "leak" THEN "vacant" ELSE lease
    /\ UNCHANGED <<vars, due, released, delivery>>
Visible ==
    /\ tx.phase = "commit" /\ HumanClose(tx.staged)
    /\ tx' = [tx EXCEPT !.phase = "visible", !.lateCommit = due]
    /\ lease' = "vacant" /\ delivery' = "pending"
    /\ UNCHANGED <<due, released>>
Response ==
    /\ tx.phase \in {"visible", "returned"}
    /\ \E s \in (IF tx.phase = "visible" THEN {"returned", "lost"} ELSE {"sent", "lost"}):
          tx' = [tx EXCEPT !.phase = s]
    /\ UNCHANGED <<vars, lease, due, released, delivery>>
Readback ==
    /\ tx.phase \in {"lost", "sent"} /\ (\E k \in Keys: Replay(k))
    /\ UNCHANGED extra
Expire ==
    /\ run = "cancelling" /\ due /\ tx = Idle
    /\ run' = "finished" /\ cas' = cas + 1 /\ events' = events + 1
    /\ delivery' = "pending"
    /\ UNCHANGED <<task, admitted, evidence, journal, receipts, audits, humanClosed,
                   replayed, tx, lease, due, released>>
Serve ==
    /\ delivery \in {"pending", "prompt"}
    /\ delivery' = IF delivery = "pending" THEN "prompt" ELSE "consumed"
    /\ UNCHANGED <<vars, tx, lease, due, released>>
ManualRelease ==
    /\ Fault = "release" /\ humanClosed /\ released' = TRUE
    /\ UNCHANGED <<vars, tx, lease, due, delivery>>
Step ==
    \/ (run = "finished" /\ UNCHANGED all)
    \/ Fence \/ Clock \/ Rollback \/ Gate \/ Visible \/ Response \/ Readback
    \/ Expire \/ Serve \/ ManualRelease
    \/ \E k \in Keys: Begin(k) \/ (\E g \in {1,2}: Stage(k,g))

\* An available writer eventually resolves its transaction. Once due,
\* no new human writer can enter. Delivery assumes an eligible source.
DeadlineSpec ==
    /\ Start /\ [][Step]_all
    /\ WF_all(Fence) /\ WF_all(Clock) /\ WF_all(Rollback \/ Visible)
    /\ WF_all(Expire) /\ WF_all(Serve)
ExactCommand == humanClosed => receipts = {<<tx.checked, 1, 2>>} /\ replayed \subseteq {tx.checked}
OwnerBound == humanClosed => tx.owner = Owner(tx.checked)
FinalGate == humanClosed => ~tx.lateGate
NoRedemption == humanClosed => ~tx.aborted
LeaseAtomic == lease = IF humanClosed THEN "vacant" ELSE "stale"
Custody == ~released
OneNotice == (delivery # "none") <=> (events = 1)
Decision == <> (run = "finished")
Delivered == (events = 1) ~> (delivery = "consumed")
NoCrossingReplay == ~(humanClosed /\ tx.lateCommit /\ tx.phase = "lost" /\ replayed # {})
=============================================================================
