----------------------- MODULE OrdinaryInterruptions -----------------------
EXTENDS Naturals, FiniteSets

\* Two consumers saw the same input. Revisit requests use two aliases of P.
\* The writer can lose a staged prefix, including the entire proposed change.
Park == {"park", "parkWithReport"}
Recovery == Park \cup {"diagnostic"}
Claim == Recovery \cup {"resume", "spent"}
Kinds == Claim \cup {"cancel", "point", "revisit", "post"}
Actors == {"a", "b"}
VARIABLES kind, change, owner, tried, draft, rows, receipts, published, lost,
          winner, failed, recovered
vars == <<kind, change, owner, tried, draft, rows, receipts, published, lost,
          winner, failed, recovered>>

\* Only the old writer could leave one verified report before the park.
Prefix == IF kind = "parkWithReport" THEN {"completion"} ELSE {}

Init ==
    /\ kind \in Kinds /\ change = "same"
    /\ owner = "-" /\ tried = {} /\ draft = {}
    /\ rows = Prefix /\ receipts = Prefix /\ published = {} /\ lost = {}
    /\ winner = "-" /\ failed = {} /\ recovered = {}

\* External facts are frozen at writer entry. C replaces the old A+B wait.
Changes ==
    CASE kind \in Claim -> {"sid", "step", "cancel", "owner", "C", "held",
                            "generation", "unready", "uncertain"}
      [] kind = "revisit" -> {"cancel", "continue", "held", "child", "path",
                              "transitive", "familyResolved", "owner", "unclassifiedTerminal"}
      \* A linked post starts after escalation and an outside snapshot.
      [] kind = "post" -> {"continue", "newEpisode", "owner", "dispatch", "archive"}
      [] OTHER -> {"branchTerminal", "targetTerminal", "mixed"}

Interfere ==
    /\ owner = "-" /\ winner = "-" /\ change = "same"
    /\ change' \in Changes
    /\ UNCHANGED <<kind, owner, tried, draft, rows, receipts, published, lost,
                   winner, failed, recovered>>

Eligible ==
    CASE kind \in Claim -> change \in {"same", "uncertain"}
      [] kind = "revisit" -> change \in {"same", "cancel", "familyResolved"}
      [] kind = "post" -> change = "same"
      [] OTHER -> change \in {"same", "branchTerminal"}

\* Terminal intermediates cut the walk. A cancelled predecessor stays terminal.
Batch(a) ==
    CASE kind = "cancel" -> IF change = "branchTerminal" THEN {"target"}
                            ELSE {"target", "branch", "leaf"}
      [] kind = "point" -> {"target"}
      [] kind = "revisit" -> {a, "ownership", "forward", "back"} \cup
             (CASE change = "cancel" -> {"failed-cancelled"}
                [] change = "familyResolved" -> {"P"}
                [] OTHER -> {"P", "relative"})
      [] kind = "post" -> {"message", "cap", "invocation", "enqueueAudit"}
      [] kind \in Park -> {"parkAB", "completion", "consumed"}
      [] kind = "resume" -> {"clearKind", "clearAB", "step", "binding", "outcomes"}
      [] kind = "spent" -> IF change = "uncertain" THEN {"step"} ELSE {"step", "clearAB"}
      [] OTHER -> {"escalatedB", "reasonB", "completion", "consumed"}

\* A failed dispatch read ends this attempt. The other reader can retry.
ReadFailure(a) ==
    /\ kind \in Park /\ owner = "-" /\ winner = "-" /\ a \notin tried
    /\ tried' = tried \cup {a} /\ failed' = failed \cup {a}
    /\ UNCHANGED <<kind, change, owner, draft, rows, receipts, published, lost, winner, recovered>>

Begin(a) ==
    /\ owner = "-" /\ a \notin tried
    /\ tried' = tried \cup {a}
    /\ owner' = IF Eligible /\ winner = "-" THEN a ELSE "-"
    /\ UNCHANGED <<kind, change, draft, rows, receipts, published, lost,
                   winner, failed, recovered>>

Writes(a) == {"row", "receipt"} \X (Batch(a) \ Prefix)
Stage ==
    /\ owner # "-" /\ draft # Writes(owner)
    /\ \E part \in Writes(owner) \ draft :
        /\ part[1] = "row" \/ <<"row", part[2]>> \in draft
        /\ draft' = draft \cup {part}
    /\ UNCHANGED <<kind, change, owner, tried, rows, receipts, published, lost,
                   winner, failed, recovered>>

Abort ==
    /\ owner # "-"
    /\ failed' = failed \cup {owner} /\ draft' = {} /\ owner' = "-"
    /\ UNCHANGED <<kind, change, tried, rows, receipts, published, lost, winner, recovered>>

Commit ==
    /\ owner # "-" /\ draft = Writes(owner)
    /\ rows' = rows \cup {p[2] : p \in {q \in draft : q[1] = "row"}}
    /\ receipts' = receipts \cup {p[2] : p \in {q \in draft : q[1] = "receipt"}}
    /\ winner' = owner /\ owner' = "-" /\ draft' = {}
    /\ UNCHANGED <<kind, change, tried, published, lost, failed, recovered>>

Deliver ==
    /\ winner # "-" /\ published = {} /\ lost = {}
    /\ \/ published' = {winner} /\ lost' = {}
       \/ lost' = {winner} /\ published' = {}
    /\ UNCHANGED <<kind, change, owner, tried, draft, rows, receipts, winner, failed, recovered>>

Rediscover ==
    /\ lost # {} /\ kind = "revisit" /\ recovered = {}
    /\ recovered' = rows \cap Actors
    /\ UNCHANGED <<kind, change, owner, tried, draft, rows, receipts, published, lost, winner, failed>>

Next == Interfere \/ (\E a \in Actors : ReadFailure(a) \/ Begin(a)) \/ Stage \/ Abort \/ Commit
        \/ Deliver \/ Rediscover \/ UNCHANGED vars

Atomic == rows = receipts /\ (rows = Prefix <=> winner = "-")
          /\ (winner # "-" => rows = Batch(winner))
Rollback == winner \notin failed /\ (owner # "-" => rows = Prefix /\ published = {})
CurrentClaim == kind \in Claim /\ rows # Prefix => change \in {"same", "uncertain"}
Clear == "clearAB" \in rows => kind = "resume" \/ (kind = "spent" /\ change = "same")
Cut == kind \in {"cancel", "point"} =>
       /\ "behind" \notin rows
       /\ (kind = "point" \/ change = "branchTerminal" => "leaf" \notin rows)
       /\ (change \in {"targetTerminal", "mixed"} => rows = {})
SingleLive == Cardinality(rows \cap Actors) + (IF change = "transitive" THEN 1 ELSE 0) <= 1
Links == kind = "revisit" /\ rows # {} =>
         /\ change \notin {"owner", "unclassifiedTerminal"}
         /\ {"ownership", "forward", "back"} \subseteq rows
         /\ ("P" \in rows <=> change # "cancel")
         /\ ("relative" \in rows <=> change = "same")
RecoveryReceipt == kind \in Recovery =>
    /\ ("completion" \in receipts <=> "completion" \in Prefix \/ "consumed" \in rows)
    /\ \A part \in draft : part[2] \notin Prefix
    /\ ("consumed" \in rows <=> "parkAB" \in rows \/ "escalatedB" \in rows)
CurrentPost == kind = "post" /\ rows # {} =>
    /\ change = "same"
    /\ {"message", "invocation", "cap"} \subseteq rows
    /\ "enqueueAudit" \in receipts
AfterCommit == (published \cup lost \cup recovered) \subseteq ({winner} \cap Actors)
               /\ published \cap lost = {} /\ recovered \subseteq rows
=============================================================================
