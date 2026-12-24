----------------------------- MODULE Intent ---------------------------------
EXTENDS Naturals
CONSTANTS Shared, CheckGeneration
Actors == {1, 2}
Keys == {1, 2}
Key(a) == IF Shared THEN 1 ELSE a

VARIABLES decision, starts, closes, owed, summary, packet, epoch, boot,
          stale, leak, parent, observed
vars == <<decision, starts, closes, owed, summary, packet, epoch, boot,
          stale, leak, parent, observed>>
durable == <<decision, starts, closes, owed, summary>>
live == epoch # 1
eligible == live /\ (~CheckGeneration \/ epoch = 0)
Init ==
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
  /\ IF decision[k] = "absent"
     THEN /\ decision' = [decision EXCEPT ![k] = "started"]
          /\ starts' = [starts EXCEPT ![k] = @ + 1]
          /\ owed' = [owed EXCEPT ![k] = @ + 1]
          /\ summary' = [summary EXCEPT ![k] = @ + 1]
          /\ closes' = closes
     ELSE UNCHANGED durable
  /\ stale' = (stale \/ (epoch # 0))
  /\ observed' = "accepted"
  /\ packet' = [packet EXCEPT ![a] = "return"]
  /\ UNCHANGED <<epoch, boot, leak, parent>>

\* Explicit reconciliation has fresh independent authority. It can precede
\* either delayed packet, including the caller's own original submission.
Close(k, deliver) ==
  /\ live
  /\ IF decision[k] = "absent"
     THEN /\ decision' = [decision EXCEPT ![k] = "closed"]
          /\ closes' = [closes EXCEPT ![k] = @ + 1]
     ELSE UNCHANGED <<decision, closes>>
  /\ observed' = (IF deliver THEN "settled" ELSE "lost")
  /\ leak' = (leak \/ (deliver /\ ~live))
  /\ UNCHANGED <<starts, owed, summary, packet, epoch, boot, stale, parent>>

\* Neither a passive miss nor a proven abort fences a delayed packet.
Passive(k) ==
  /\ live
  /\ observed' = (IF decision[k] = "absent" THEN "unknown" ELSE "settled")
  /\ UNCHANGED <<durable, packet, epoch, boot, stale, leak, parent>>
Rollback(a) ==
  /\ packet[a] = "waiting"
  /\ observed' = "aborted"
  /\ UNCHANGED <<durable, packet, epoch, boot, stale, leak, parent>>
Finish(a, deliver) ==
  /\ packet[a] # "gone"
  /\ (deliver => (packet[a] = "return" /\ eligible))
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
  \/ \E k \in Keys : Close(k, TRUE) \/ Close(k, FALSE) \/ Passive(k)
  \/ Change \/ Reopen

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
