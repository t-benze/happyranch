----------------------------- MODULE Intent ---------------------------------
EXTENDS Naturals
CONSTANTS Shared, CheckGeneration
Actors == {1, 2}
Keys == {1, 2}
Key(a) == IF Shared THEN 1 ELSE a

VARIABLES missing, decision, starts, closes, owed, summary, packet, epoch, boot,
          stale, leak, parent, observed
vars == <<missing, decision, starts, closes, owed, summary, packet, epoch, boot,
          stale, leak, parent, observed>>
durable == <<missing, decision, starts, closes, owed, summary>>
live == epoch # 1
eligible == live /\ (~CheckGeneration \/ epoch = 0)
(* decision records the logical commit. Only its occupancy bit is
   independently witnessed. The reader has no access to destroyed data. *)
Stored(k) == IF k \in missing THEN "absent" ELSE decision[k]
Occupied(k) == decision[k] # "absent"
Resolve(k, scope) ==
  IF scope # "A" THEN "unavailable"
  ELSE IF Occupied(k) # (Stored(k) # "absent") THEN "unavailable"
  ELSE Stored(k)

Init ==
  /\ missing = {}
  /\ decision = [k \in Keys |-> "absent"]
  /\ starts = [k \in Keys |-> 0]
  /\ closes = starts /\ owed = starts /\ summary = starts
  /\ packet = [a \in Actors |-> "waiting"]
  /\ observed = "none"
  /\ epoch = 0 /\ boot = 0 /\ stale = FALSE /\ leak = FALSE /\ parent = 0

\* Identical submissions reviewed at epoch zero. Commit can survive a lost return.
Start(a) ==
  LET k == Key(a) IN
  /\ packet[a] = "waiting" /\ eligible
  /\ Resolve(k, "A") # "unavailable"
  /\ IF Resolve(k, "A") = "absent"
     THEN /\ decision' = [decision EXCEPT ![k] = "started"]
          /\ starts' = [starts EXCEPT ![k] = @ + 1]
          /\ owed' = [owed EXCEPT ![k] = @ + 1]
          /\ summary' = [summary EXCEPT ![k] = @ + 1]
          /\ closes' = closes /\ missing' = missing
     ELSE UNCHANGED durable
  /\ stale' = (stale \/ (epoch # 0))
  /\ observed' = "accepted"
  /\ packet' = [packet EXCEPT ![a] = "return"]
  /\ UNCHANGED <<epoch, boot, leak, parent>>

\* Explicit reconciliation has fresh independent authority. It can precede
\* either delayed packet, including the caller's own original submission.
Close(k, deliver) ==
  /\ live
  /\ Resolve(k, "A") # "unavailable"
  /\ IF Resolve(k, "A") = "absent"
     THEN /\ decision' = [decision EXCEPT ![k] = "closed"]
          /\ closes' = [closes EXCEPT ![k] = @ + 1]
     ELSE UNCHANGED <<decision, closes>>
  /\ UNCHANGED missing
  /\ observed' = (IF deliver THEN "settled" ELSE "lost")
  /\ leak' = (leak \/ (deliver /\ ~live))
  /\ UNCHANGED <<starts, owed, summary, packet, epoch, boot, stale, parent>>

\* Neither a passive miss nor a proven abort fences a delayed packet.
Passive(k, scope) ==
  LET answer == Resolve(k, scope) IN
  /\ live
  /\ observed' = CASE answer = "absent" -> "unknown"
                   [] answer = "unavailable" -> "refused"
                   [] OTHER -> "settled"
  /\ leak' = (leak \/ (scope # "A" /\ observed' # "refused"))
  /\ UNCHANGED <<durable, packet, epoch, boot, stale, parent>>

LoseRows(k) ==
  /\ Stored(k) # "absent"
  /\ missing' = missing \cup {k}
  /\ UNCHANGED <<decision, starts, closes, owed, summary, packet, epoch,
                 boot, stale, leak, parent, observed>>

Rollback(a) ==
  /\ packet[a] = "waiting"
  /\ observed' = "aborted"
  /\ UNCHANGED <<durable, packet, epoch, boot, stale, leak, parent>>
Finish(a, deliver) ==
  /\ packet[a] # "gone"
  /\ (deliver => (packet[a] = "return" /\ eligible /\ Key(a) \notin missing))
  /\ packet' = [packet EXCEPT ![a] = "gone"]
  /\ leak' = (leak \/ (deliver /\ (epoch # 0 \/ decision[Key(a)] = "absent")))
  /\ observed' = (IF deliver THEN "received" ELSE "lost")
  /\ UNCHANGED <<durable, epoch, boot, stale, parent>>
Change ==
  /\ epoch < 2 /\ epoch' = epoch + 1
  /\ UNCHANGED <<durable, packet, boot, stale, leak, parent, observed>>
Reopen ==
  /\ boot < 2 /\ boot' = boot + 1
  /\ UNCHANGED <<durable, packet, epoch, stale, leak, parent, observed>>
Next ==
  \/ \E a \in Actors : Start(a) \/ Rollback(a) \/ Finish(a, TRUE) \/ Finish(a, FALSE)
  \/ \E k \in Keys : Close(k, TRUE) \/ Close(k, FALSE) \/ LoseRows(k)
  \/ \E k \in Keys, p \in {"A", "B"} : Passive(k, p)
  \/ Change \/ Reopen

Resolution == \A k \in Keys :
  /\ Resolve(k, "B") = "unavailable"
  /\ (k \in missing => Resolve(k, "A") = "unavailable")
  /\ (decision[k] = "absent" => Resolve(k, "A") = "absent")
OneDecision == \A k \in Keys :
  /\ starts[k] + closes[k] <= 1
  /\ ((decision[k] = "closed") <=> (closes[k] = 1))
  /\ ((decision[k] = "started") <=> (starts[k] = 1))
ClosedForever == \A k \in Keys : closes[k] > 0 => decision[k] = "closed"
InitialWork == \A k \in Keys : owed[k] = starts[k] /\ summary[k] = starts[k]
CurrentApproval == ~stale
AuthorizedRelease == ~leak
NoParentEffect == parent = 0
=============================================================================
