--------------------------- MODULE FounderContinue ---------------------------
EXTENDS Naturals, FiniteSets

\* One delayed request A, competing decisions and fresh requests B.
\* Episode 0 represents a missing receipt. 1 and 2 are distinct audit IDs.
VARIABLES episode, row, status, guard, snapshot, outcome, receipts, phase,
          published, claimed, fault, violation
vars == <<episode, row, status, guard, snapshot, outcome, receipts, phase,
          published, claimed, fault, violation>>
Episodes == 0..2
Blocks == {"stamp", "hold", "child", "generation", "damaged", "v1",
           "recovery", "owner"}
Init ==
    /\ episode \in {0, 1}
    /\ row = 0 /\ status = "escalated" /\ guard = "clear"
    /\ snapshot = <<episode, row>> /\ outcome = "waiting"
    /\ receipts = {} /\ phase = [e \in Episodes |-> "none"]
    /\ published = {} /\ claimed = {} /\ fault = "none" /\ violation = FALSE

\* One interfering write suffices to isolate each guard. A task edit can
\* leave status alone. A progress audit leaves the episode alone.
Interfere ==
    /\ status = "escalated" /\ guard = "clear"
    /\ guard' \in Blocks \cup {"progress", "edit"}
    /\ row' = IF guard' = "edit" THEN 1 ELSE row
    /\ UNCHANGED <<episode, status, snapshot, outcome, receipts, phase,
                   published, claimed, fault, violation>>

Eligible == status = "escalated" /\ guard \notin Blocks
Current == snapshot = <<episode, row>>
Write(who) ==
    /\ Eligible /\ (who = "B" \/ (outcome = "waiting" /\ Current))
    /\ status' = "pending"
    /\ receipts' = receipts \cup {<<episode, who>>}
    /\ phase' = [phase EXCEPT ![episode] = "committed"]
    /\ outcome' = IF who = "A" THEN "won" ELSE outcome
    /\ violation' = (violation \/ (who = "A" /\ snapshot # <<episode, row>>)
                     \/ guard \in Blocks \/ status # "escalated")
    /\ UNCHANGED <<episode, row, guard, snapshot, published, claimed, fault>>

Rollback ==
    /\ outcome = "waiting" /\ Eligible /\ Current /\ fault = "none"
    /\ fault' \in {"insert", "commit"} /\ outcome' = "failed"
    /\ UNCHANGED <<episode, row, status, guard, snapshot, receipts, phase,
                   published, claimed, violation>>

Reject ==
    /\ outcome = "waiting" /\ ~(Eligible /\ Current)
    /\ outcome' = "rejected"
    /\ UNCHANGED <<episode, row, status, guard, snapshot, receipts, phase,
                   published, claimed, fault, violation>>

Compete ==
    /\ status = "escalated" /\ status' \in {"cancelled", "superseded"}
    /\ UNCHANGED <<episode, row, guard, snapshot, outcome, receipts, phase,
                   published, claimed, fault, violation>>

Release(e) ==
    /\ phase[e] = "committed"
    /\ phase' = [phase EXCEPT ![e] = "released"]
    /\ UNCHANGED <<episode, row, status, guard, snapshot, outcome, receipts,
                   published, claimed, fault, violation>>

Publish(e) ==
    /\ phase[e] = "released"
    /\ phase' = [phase EXCEPT ![e] = "published"]
    /\ published' = published \cup {e}
    /\ violation' = (violation \/ e \in published \/ phase[e] # "released")
    /\ UNCHANGED <<episode, row, status, guard, snapshot, outcome, receipts, claimed, fault>>

\* Crash before publication followed by startup rediscovery.
Recover(e) ==
    /\ phase[e] \in {"committed", "released"}
    /\ phase' = [phase EXCEPT ![e] = "recovered"]
    /\ UNCHANGED <<episode, row, status, guard, snapshot, outcome, receipts,
                   published, claimed, fault, violation>>

Claim ==
    /\ status = "pending" /\ phase[episode] \in {"published", "recovered"}
    /\ claimed' = claimed \cup {episode}
    /\ status' = "in_progress"
    /\ UNCHANGED <<episode, row, guard, snapshot, outcome, receipts, phase,
                   published, fault, violation>>

Again ==
    /\ episode # 2
    /\ (status = "in_progress" \/ status = "escalated")
    /\ episode' = 2 /\ status' = "escalated"
    \* Model a real step or an audit-only replacement with the same row.
    /\ row' = IF status = "in_progress" THEN row + 1 ELSE row
    /\ UNCHANGED <<guard, snapshot, outcome, receipts, phase, published,
                   claimed, fault, violation>>

Next == Interfere \/ Write("A") \/ Write("B") \/ Rollback \/ Reject
        \/ Compete \/ Claim \/ Again
        \/ (\E e \in Episodes : Release(e) \/ Publish(e) \/ Recover(e))
        \/ (outcome # "waiting" /\ UNCHANGED vars)

SafeDecision == ~violation
Atomic == /\ (status \in {"pending","in_progress"}) = (phase[episode] # "none")
          /\ \A e \in Episodes :
               Cardinality({r \in receipts : r[1] = e}) = IF phase[e] = "none" THEN 0 ELSE 1
OnlyWinner == (outcome = "won") = (<<snapshot[1], "A">> \in receipts)
RollbackClean == fault = "none" \/ (outcome = "failed" /\ \A r \in receipts : r[2] # "A")
Publication == /\ published = {e \in Episodes : phase[e] = "published"}
               /\ claimed \subseteq published \cup {e \in Episodes : phase[e] = "recovered"}
=============================================================================
