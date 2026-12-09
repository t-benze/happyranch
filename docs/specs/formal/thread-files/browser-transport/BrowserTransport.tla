-------------------------- MODULE BrowserTransport --------------------------
\* THR-413 P7: one Download key "d" and one media key "m" of one page, one
\* stream worker that the browser may stop, and one hand-over to a new version.
EXTENDS Naturals, Sequences

CONSTANTS
  Slices,          \* checked slices in the file
  EarlyOwnership   \* TRUE: shipped. FALSE: ownership published after an await (finding 2).

Keys == {"d", "m"}

VARIABLES
  phase,     \* page: where the preparation of a key stands
  owned,     \* page: key is in `owned`
  over,      \* page: cancelled, retired, left, target changed, or failed
  sent,      \* page: a register message went to the worker
  queue,     \* page -> worker messages, in order
  ack,       \* worker's register reply, if it is on its way
  address,   \* the page gave the address to the frame or the player
  reg,       \* worker: key is registered
  opened,    \* worker: a response is open
  got,       \* verified slices passed to the browser by that response
  ask,       \* bearer exchange: none, asked, token, refused
  restore,   \* media re-registration exchange: none, asked, yes, no
  yielding,  \* worker refuses registrations during a hand-over
  version,
  consumed,  \* history: times a key was consumed (media: never)
  delivered, \* history: the Download was reported delivered
  lateAnswer, lateRead, lateHandOver, busyUpdate   \* history: violations

vars == <<phase, owned, over, sent, queue, ack, address, reg, opened, got, ask,
          restore, yielding, version, consumed, delivered, lateAnswer, lateRead,
          lateHandOver, busyUpdate>>
page == <<phase, owned, over, sent, address>>
work == <<reg, opened, got, ask, restore, yielding, version>>
hist == <<consumed, delivered, lateAnswer, lateRead, lateHandOver, busyUpdate>>

All(v) == [k \in Keys |-> v]
Init ==
  /\ phase = All("idle") /\ owned = All(FALSE) /\ over = All(FALSE)
  /\ sent = All(FALSE) /\ queue = <<>> /\ ack = All("none") /\ address = All(FALSE)
  /\ reg = All(FALSE) /\ opened = All(FALSE) /\ got = All(0) /\ ask = All("none")
  /\ restore = All("none") /\ yielding = FALSE /\ version = 1
  /\ consumed = All(0) /\ delivered = FALSE
  /\ lateAnswer = FALSE /\ lateRead = FALSE /\ lateHandOver = FALSE /\ busyUpdate = FALSE

Msg(kind, k) == [kind |-> kind, key |-> k, version |-> version]

\* ------------------------------------------------------------------- page
Start(k) ==
  /\ phase[k] = "idle"
  /\ phase' = [phase EXCEPT ![k] = "pin"]
  /\ owned' = [owned EXCEPT ![k] = EarlyOwnership]
  /\ UNCHANGED <<over, sent, queue, ack, address, work, hist>>

Next_(k) ==
  CASE phase[k] = "pin" -> "connect"
    [] phase[k] = "connect" -> IF k = "d" THEN "identify" ELSE "register"
    [] phase[k] = "identify" -> "reconnect"
    [] phase[k] = "reconnect" -> "register"

\* One await ends. The shipped code goes on only while the key is still owned.
Continue(k) ==
  /\ phase[k] \in {"pin", "connect", "identify", "reconnect"}
  /\ EarlyOwnership => owned[k]
  /\ phase' = [phase EXCEPT ![k] = Next_(k)]
  /\ owned' = [owned EXCEPT ![k] = @ \/ (k = "d" /\ phase[k] = "pin")]
  /\ UNCHANGED <<over, sent, queue, ack, address, work, hist>>

Register(k) ==
  /\ phase[k] = "register"
  /\ EarlyOwnership => owned[k]
  /\ phase' = [phase EXCEPT ![k] = "wait"]
  /\ sent' = [sent EXCEPT ![k] = TRUE]
  /\ queue' = Append(queue, Msg("register", k))
  /\ UNCHANGED <<owned, over, ack, address, work, hist>>

\* cancel(), retire(), retireAll(), pagehide or a target change, at any time.
\* Without an owned entry there is nothing to retire and the event is lost.
Retire(k) ==
  /\ phase[k] # "idle" /\ ~over[k]
  /\ over' = [over EXCEPT ![k] = TRUE]
  /\ IF owned[k]
     THEN /\ owned' = [owned EXCEPT ![k] = FALSE]
          /\ phase' = [phase EXCEPT ![k] = "ended"]
          /\ queue' = IF sent[k] THEN Append(queue, Msg("retire", k)) ELSE queue
     ELSE UNCHANGED <<owned, phase, queue>>
  /\ UNCHANGED <<sent, ack, address, work, hist>>

\* The register reply arrives: hand the address over, or end.
Registered(k) ==
  /\ phase[k] = "wait" /\ ack[k] # "none"
  /\ ack' = [ack EXCEPT ![k] = "none"]
  /\ IF ack[k] = "ok"
     THEN /\ phase' = [phase EXCEPT ![k] = "handed"]
          /\ owned' = [owned EXCEPT ![k] = TRUE]
          /\ address' = [address EXCEPT ![k] = TRUE]
          /\ lateHandOver' = (lateHandOver \/ over[k])
          /\ UNCHANGED <<over, queue>>
     ELSE /\ phase' = [phase EXCEPT ![k] = "ended"]
          /\ owned' = [owned EXCEPT ![k] = FALSE]
          /\ over' = [over EXCEPT ![k] = TRUE]
          /\ queue' = Append(queue, Msg("retire", k))
          /\ UNCHANGED <<address, lateHandOver>>
  /\ UNCHANGED <<sent, work, consumed, delivered, lateAnswer, lateRead, busyUpdate>>

\* The reply is late or lost; the registration may still exist.
ReplyTimeout(k) ==
  /\ phase[k] = "wait"
  /\ phase' = [phase EXCEPT ![k] = "ended"]
  /\ owned' = [owned EXCEPT ![k] = FALSE]
  /\ over' = [over EXCEPT ![k] = TRUE]
  /\ queue' = Append(queue, Msg("retire", k))
  /\ UNCHANGED <<sent, ack, address, work, hist>>

AnswerBearer(k) ==
  /\ ask[k] = "asked"
  /\ ask' = [ask EXCEPT ![k] = IF owned[k] THEN "token" ELSE "refused"]
  /\ lateAnswer' = (lateAnswer \/ (owned[k] /\ over[k]))
  /\ UNCHANGED <<page, queue, ack, reg, opened, got, restore, yielding, version,
                 consumed, delivered, lateRead, lateHandOver, busyUpdate>>

AnswerRestore ==
  /\ restore["m"] = "asked"
  /\ restore' = [restore EXCEPT !["m"] = IF owned["m"] THEN "yes" ELSE "no"]
  /\ UNCHANGED <<page, queue, ack, reg, opened, got, ask, yielding, version, hist>>

\* ----------------------------------------------------------------- worker
\* A message to a replaced version may be acknowledged but registers nothing here.
Receive ==
  /\ queue # <<>>
  /\ LET m == Head(queue)
         k == m.key
     IN /\ queue' = Tail(queue)
        /\ IF m.kind = "register"
           THEN /\ reg' = [reg EXCEPT ![k] = @ \/ (m.version = version /\ ~yielding)]
                /\ ack' = [ack EXCEPT ![k] = IF yielding THEN "refused" ELSE "ok"]
                /\ UNCHANGED <<opened, ask>>
           ELSE /\ reg' = [reg EXCEPT ![k] = FALSE]
                /\ opened' = [opened EXCEPT ![k] = FALSE]
                /\ ask' = [ask EXCEPT ![k] = "none"]
                /\ UNCHANGED ack
  /\ UNCHANGED <<page, got, restore, yielding, version, hist>>

\* Any request for the address, also a replay. The first one consumes "d".
Serve(k) ==
  /\ address[k] /\ reg[k] /\ ~opened[k]
  /\ opened' = [opened EXCEPT ![k] = TRUE]
  /\ got' = [got EXCEPT ![k] = 0]
  /\ ask' = [ask EXCEPT ![k] = "none"]
  /\ reg' = [reg EXCEPT ![k] = k = "m"]
  /\ consumed' = [consumed EXCEPT ![k] = IF k = "d" THEN @ + 1 ELSE 0]
  /\ UNCHANGED <<page, queue, ack, restore, yielding, version, delivered,
                 lateAnswer, lateRead, lateHandOver, busyUpdate>>

AskRestore ==
  /\ address["m"] /\ ~reg["m"] /\ restore["m"] = "none"
  /\ restore' = [restore EXCEPT !["m"] = "asked"]
  /\ UNCHANGED <<page, queue, ack, reg, opened, got, ask, yielding, version, hist>>

\* The restored registration serves the request that asked for it.
Restore ==
  /\ restore["m"] \in {"yes", "no"}
  /\ restore' = [restore EXCEPT !["m"] = "none"]
  /\ IF restore["m"] = "yes" /\ ~yielding /\ ~reg["m"]
     THEN /\ reg' = [reg EXCEPT !["m"] = TRUE]
          /\ opened' = [opened EXCEPT !["m"] = TRUE]
          /\ got' = [got EXCEPT !["m"] = 0]
          /\ ask' = [ask EXCEPT !["m"] = "none"]
     ELSE UNCHANGED <<reg, opened, got, ask>>
  /\ UNCHANGED <<page, queue, ack, yielding, version, hist>>

AskBearer(k) ==
  /\ opened[k] /\ got[k] < Slices /\ ask[k] = "none"
  /\ ask' = [ask EXCEPT ![k] = "asked"]
  /\ UNCHANGED <<page, queue, ack, reg, opened, got, restore, yielding, version, hist>>

\* A token answered before the end may still be used until the retire message
\* is processed; never after that.
RetireInFlight(k) == \E i \in 1..Len(queue) : queue[i].key = k /\ queue[i].kind = "retire"
Read(k, good) ==
  /\ opened[k] /\ ask[k] = "token"
  /\ ask' = [ask EXCEPT ![k] = "none"]
  /\ lateRead' = (lateRead \/ (over[k] /\ ~RetireInFlight(k)))
  /\ IF good
     THEN got' = [got EXCEPT ![k] = @ + 1] /\ UNCHANGED opened
     ELSE opened' = [opened EXCEPT ![k] = FALSE] /\ UNCHANGED got
  /\ UNCHANGED <<page, queue, ack, reg, restore, yielding, version, consumed, delivered,
                 lateAnswer, lateHandOver, busyUpdate>>

\* "retired" from the page also drops a registration restored too late.
Refused(k) ==
  /\ opened[k] /\ ask[k] = "refused"
  /\ opened' = [opened EXCEPT ![k] = FALSE]
  /\ reg' = [reg EXCEPT ![k] = FALSE]
  /\ ask' = [ask EXCEPT ![k] = "none"]
  /\ UNCHANGED <<page, queue, ack, got, restore, yielding, version, hist>>

Finish(k) ==
  /\ opened[k] /\ got[k] = Slices
  /\ opened' = [opened EXCEPT ![k] = FALSE]
  /\ delivered' = (delivered \/ k = "d")
  /\ UNCHANGED <<page, queue, ack, reg, got, ask, restore, yielding, version, consumed,
                 lateAnswer, lateRead, lateHandOver, busyUpdate>>

\* 30 s unused.
Expire ==
  /\ reg["d"]
  /\ reg' = [reg EXCEPT !["d"] = FALSE]
  /\ UNCHANGED <<page, queue, ack, opened, got, ask, restore, yielding, version, hist>>

\* The browser stops the worker: its memory is gone, the version stays.
Stop ==
  /\ reg' = All(FALSE) /\ opened' = All(FALSE) /\ ask' = All("none")
  /\ restore' = All("none") /\ yielding' = FALSE
  /\ UNCHANGED <<page, queue, ack, got, version, hist>>

\* ------------------------------------------------------------- hand-over
Idle == \A k \in Keys : ~reg[k] /\ ~opened[k]
Yield ==
  /\ version = 1 /\ ~yielding /\ Idle
  /\ yielding' = TRUE
  /\ UNCHANGED <<page, queue, ack, reg, opened, got, ask, restore, version, hist>>
Activate ==
  /\ yielding
  /\ busyUpdate' = (busyUpdate \/ ~Idle)
  /\ version' = 2 /\ yielding' = FALSE
  /\ reg' = All(FALSE) /\ opened' = All(FALSE) /\ ask' = All("none") /\ restore' = All("none")
  /\ UNCHANGED <<page, queue, ack, got, consumed, delivered, lateAnswer, lateRead, lateHandOver>>
\* The page gave up; its activate message was never sent.
HoldEnds ==
  /\ yielding /\ yielding' = FALSE
  /\ UNCHANGED <<page, queue, ack, reg, opened, got, ask, restore, version, hist>>

Next ==
  \/ \E k \in Keys :
       \/ Start(k) \/ Continue(k) \/ Register(k) \/ Retire(k) \/ Registered(k)
       \/ ReplyTimeout(k) \/ AnswerBearer(k) \/ Serve(k) \/ AskBearer(k)
       \/ Read(k, TRUE) \/ Read(k, FALSE) \/ Refused(k) \/ Finish(k)
  \/ AnswerRestore \/ Receive \/ AskRestore \/ Restore \/ Expire \/ Stop
  \/ Yield \/ Activate \/ HoldEnds

Spec == Init /\ [][Next]_vars

\* ------------------------------------------------------------- properties
ConsumedOnce == \A k \in Keys : consumed[k] <= 1
NoAnswerAfterRetire == ~lateAnswer
NoReadAfterRetire == ~lateRead
NoHandOverAfterRetire == ~lateHandOver
DeliveredOnlyWhole == delivered => got["d"] = Slices /\ consumed["d"] = 1
UpdateOnlyWhenIdle == ~busyUpdate
\* Once its messages and exchanges are done, nothing of an ended key is left.
NothingLeftBehind == \A k \in Keys :
  (over[k] /\ (EarlyOwnership => phase[k] = "ended") /\ ~opened[k] /\ restore[k] = "none"
    /\ \A i \in 1..Len(queue) : queue[i].key # k) => ~reg[k] /\ ~owned[k]
=============================================================================
