-------------------------- MODULE RecoveryProof --------------------------
EXTENDS Naturals, FiniteSets, TLC
CONSTANT Fault
VARIABLE s

\* Free capacity after fixed siblings, measured in slots and escaped units.
\* One unit for a single, two more for an escaped split.
Owners == {"a","b"}
Price == [lane |-> "price", raw |-> {}, split |-> {}, refused |-> {}, sibling |-> 0]
Prepare(i) ==
    /\ i \notin s.raw
    /\ Cardinality(s.raw)+Cardinality(s.split)+s.sibling < s.slots
    /\ Cardinality(s.raw)+2*Cardinality(s.split)+s.sibling < s.bytes
    /\ s' = [s EXCEPT !.raw = @ \cup {i}]
Upgrade(i) ==
    /\ i \in s.raw \ (s.split \cup s.refused)
    /\ LET slots == Cardinality(s.raw)+s.sibling+1
           bytes == Cardinality(s.raw)+s.sibling+2
           extra == IF Fault = "double" THEN 0 ELSE Cardinality(s.split)
       IN IF slots+extra <= s.slots /\ (bytes+2*extra <= s.bytes \/ Fault = "escape")
          THEN s' = [s EXCEPT !.split = @ \cup {i}]
          ELSE s' = [s EXCEPT !.refused = @ \cup {i}]
Sibling ==
    /\ s.sibling = 0
    /\ LET extra == IF Fault = "steal" THEN 0 ELSE Cardinality(s.split)
       IN /\ Cardinality(s.raw)+extra < s.slots
          /\ Cardinality(s.raw)+2*extra < s.bytes
    /\ s' = [s EXCEPT !.sibling = 1]
Priced ==
    /\ Cardinality(s.raw)+Cardinality(s.split)+s.sibling <= s.slots
    /\ Cardinality(s.raw)+2*Cardinality(s.split)+s.sibling <= s.bytes

Return == [lane |-> "return", disk |-> "O", memory |-> "O", cut |-> "write",
           claim |-> FALSE, held |-> FALSE, accepted |-> "none", task |-> "live",
           tail |-> FALSE, opens |-> 0]
Convert ==
    \/ /\ s.cut = "write"
       /\ \E image \in {"O","R"} : s' = [s EXCEPT !.disk = image, !.cut = "unknown"]
    \/ /\ s.cut = "unknown"
       /\ s' = [s EXCEPT !.memory = IF Fault = "swap" THEN @ ELSE s.disk, !.cut = "resolved"]
    \/ /\ s.cut = "resolved" /\ s.disk = "R" /\ s.task = "live"
       /\ \/ /\ s.opens < 2
             /\ s' = [s EXCEPT !.opens = @+1, !.memory = s.disk]
          \/ /\ ~s.claim /\ s.accepted = "none"
             /\ \/ s' = [s EXCEPT !.held = ~@]
                \/ /\ ~s.held \/ Fault = "held"
                   /\ s' = [s EXCEPT !.claim = TRUE]
          \/ /\ s.accepted = "none"
             /\ s' = [s EXCEPT !.accepted = IF s.claim THEN "R" ELSE "O"]
          \/ /\ ~s.held
             /\ s' = [s EXCEPT !.task = IF s.accepted = "none" THEN "failed" ELSE "completed"]
    \/ /\ s.task # "live" /\ ~s.tail
       /\ s.task = "failed" \/ Fault = "loser"
       /\ s' = [s EXCEPT !.tail = TRUE]
Returned ==
    /\ s.cut = "resolved" => s.disk = s.memory
    /\ s.claim => ~s.held /\ s.accepted # "O"
    /\ s.tail => s.task = "failed" /\ s.accepted = "none"

Scope == [lane |-> "scope", at |-> "arm", eligible |-> TRUE, permit |-> FALSE,
          live |-> FALSE, release |-> FALSE, loan |-> FALSE, receipt |-> FALSE,
          waited |-> FALSE, watcher |-> FALSE, ended |-> FALSE]
Launch ==
    \/ /\ s.at \in {"arm","wrapper","bind","start","stage"} /\ s.eligible
       /\ s' = [s EXCEPT !.eligible = FALSE]
    \/ /\ s.at = "arm" /\ s' = [s EXCEPT !.at = "wrapper"]
    \/ /\ s.at = "wrapper" /\ s' = [s EXCEPT !.at = "bind"]
    \/ /\ s.at = "bind" /\ s' = [s EXCEPT !.at = "start", !.release = Fault = "bind"]
    \/ /\ s.at = "start" /\ s' = [s EXCEPT !.at = "stage"]
    \/ /\ s.at = "stage"
       /\ IF s.eligible \/ Fault = "stale"
          THEN s' = [s EXCEPT !.at = "sent", !.permit = TRUE]
          ELSE s' = [s EXCEPT !.at = "stop"]
    \/ /\ s.at = "sent" /\ s' = [s EXCEPT !.at = "eof", !.release = Fault = "hup"]
    \/ /\ s.at = "eof"
       /\ \/ s' = [s EXCEPT !.at = "stop"]
          \/ s' = [s EXCEPT !.at = "active", !.live = TRUE, !.release = TRUE, !.loan = TRUE]
    \/ /\ s.at = "active" /\ s' = [s EXCEPT !.at = "stop", !.loan = FALSE]
    \/ /\ s.at = "stop"
       /\ s' = [s EXCEPT !.at = "wait", !.receipt = TRUE, !.ended = Fault = "receipt"]
    \/ /\ s.at = "wait" /\ s' = [s EXCEPT !.at = "join", !.waited = TRUE]
    \/ /\ s.at = "join" /\ s' = [s EXCEPT !.at = "closed", !.watcher = TRUE,
                                  !.ended = TRUE, !.release = TRUE]
Handoff ==
    /\ s.permit => s.eligible
    /\ s.release => s.live \/ s.ended
    /\ s.loan => s.live /\ s.permit
    /\ s.ended => s.receipt /\ s.waited /\ s.watcher /\ ~s.loan

Stop == [lane |-> "stop", saved |-> "none", bound |-> FALSE, frozen |-> FALSE,
         finish |-> FALSE, claim |-> FALSE, pending |-> FALSE, disk |-> FALSE,
         attempts |-> 0, closed |-> FALSE, returned |-> FALSE]
Invoke ==
    \/ /\ s.saved = "none" /\ s' = [s EXCEPT !.saved = "wake"]
    \/ /\ s.saved = "wake" /\ s' = [s EXCEPT !.saved = "invoke"]
    \/ /\ ~s.bound /\ s' = [s EXCEPT !.bound = TRUE]
    \/ /\ s.bound /\ ~s.finish /\ s' = [s EXCEPT !.finish = TRUE]
    \/ /\ s.saved = "invoke"
       /\ LET enter == ~s.closed \/ Fault = "late"
          IN s' = [s EXCEPT !.saved = "done", !.frozen = TRUE,
                   !.finish = @ \/ (enter /\ s.bound),
                   !.claim = @ \/ (enter /\ s.bound),
                   !.attempts = IF enter /\ s.bound THEN @+1 ELSE @]
    \/ /\ s.bound /\ ~s.closed
       /\ LET skip == (Fault = "finish" /\ s.finish) \/ (Fault = "prebind" /\ s.frozen)
          IN s' = [s EXCEPT !.closed = TRUE, !.finish = TRUE,
                  !.claim = @ \/ ~skip, !.attempts = IF s.claim \/ skip THEN @ ELSE @+1]
    \/ /\ s.claim /\ ~s.pending /\ ~s.disk
       /\ s' = [s EXCEPT !.pending = TRUE]
    \/ /\ s.pending /\ ~s.returned
       /\ \E wrote \in BOOLEAN :
             s' = [s EXCEPT !.disk = wrote, !.returned = TRUE,
                    !.attempts = IF Fault = "resend" THEN @+1 ELSE @]
Reconciled ==
    /\ s.closed => s.claim
    /\ s.attempts <= 1
    /\ s.returned => s.pending /\ s.claim

Delivery == [lane |-> "delivery", state |-> "ready", pinned |-> FALSE,
             count |-> 0, failed |-> FALSE, outcome |-> "none"]
Deliver ==
    \/ /\ s.state = "ready" /\ s.count < 3
       /\ s' = [s EXCEPT !.state = "entered", !.pinned = TRUE]
    \/ /\ s.state = "entered"
       /\ \E committed \in BOOLEAN :
            s' = [s EXCEPT !.count = IF committed THEN @+1 ELSE @,
                  !.state = "returned", !.outcome = IF committed THEN "debit" ELSE "unknown"]
    \/ /\ s.state = "returned"
       /\ IF s.outcome = "unknown"
          THEN s' = [s EXCEPT !.state = "fenced", !.pinned = Fault # "swallow"]
          ELSE s' = [s EXCEPT !.state = IF s.count = 3 THEN "terminal" ELSE "ready",
                     !.pinned = Fault = "throw", !.failed = s.count = 3]
Retired ==
    /\ s.state \in {"ready","terminal"} => ~s.pinned
    /\ s.state = "fenced" => s.pinned
    /\ s.failed => s.count = 3

Transfer == [lane |-> "transfer", build |-> "old", pending |-> TRUE,
             exclusive |-> FALSE, strict |-> FALSE, readable |-> TRUE, shifts |-> 0]
Install ==
    \/ /\ s.pending
       /\ s' = [s EXCEPT !.pending = FALSE]
    \/ /\ ~s.exclusive /\ ~s.strict
       /\ s' = [s EXCEPT !.exclusive = TRUE]
    \/ /\ ~s.strict /\ (~s.exclusive \/ Fault = "shared")
       /\ s' = [s EXCEPT !.strict = TRUE]
    \/ /\ s.exclusive /\ (~s.pending \/ Fault = "drain") /\ s.shifts < 4
       /\ s' = [s EXCEPT !.build = IF @ = "K" THEN "F" ELSE "K",
                 !.shifts = @+1, !.readable = s.build # "F" \/ Fault # "reader"]
Compatible ==
    /\ s.build # "old" => ~s.pending /\ s.exclusive /\ ~s.strict
    /\ s.readable

Job == [lane |-> "job", phase |-> "submitted", live |-> FALSE,
        owner |-> 1, signaled |-> 0, task |-> "live", status |-> "running",
        tail |-> FALSE, wakes |-> 0]
Settle ==
    \/ /\ s.phase = "submitted"
       /\ s' = [s EXCEPT !.phase = "registered", !.live = TRUE]
    \/ /\ s.phase = "registered" /\ s.task = "live"
       /\ s' = [s EXCEPT !.task = "failed", !.status = IF Fault = "eager" THEN "backstop" ELSE @]
    \/ /\ s.task = "failed" /\ s.live /\ s.signaled = 0
       /\ s.owner = 1 \/ Fault = "signal"
       /\ s' = [s EXCEPT !.signaled = s.owner]
    \/ /\ s.live /\ s.owner = 1
       /\ s' = [s EXCEPT !.owner = 2]
    \/ /\ s.phase = "registered"
       /\ s' = [s EXCEPT !.phase = "reaped"]
    \/ /\ s.phase = "reaped"
       /\ s' = [s EXCEPT !.phase = "pumped"]
    \/ /\ s.phase = "pumped"
       /\ s' = [s EXCEPT !.phase = "removed", !.live = FALSE]
    \/ /\ s.task = "failed" /\ s.status = "running" /\ s.phase # "registered"
       /\ s' = [s EXCEPT !.status = "backstop"]
    \/ /\ s.phase = "removed"
       /\ s' = [s EXCEPT !.phase = "returned", !.tail = s.status = "running" \/ Fault = "tail",
                 !.status = IF @ = "running" THEN "runner" ELSE @]
    \/ /\ s.tail /\ (s.wakes = 0 \/ (s.wakes = 1 /\ Fault = "wake"))
       /\ s' = [s EXCEPT !.wakes = @+1]
JobSafe ==
    /\ s.signaled # 2
    /\ s.phase = "registered" => s.status = "running"
    /\ s.tail => s.status = "runner"
    /\ s.wakes <= 1

\* One prepared Linux attempt. Lose either the backend or bind return.
Withdraw == [lane |-> "withdraw", phase |-> "installed", bound |-> FALSE,
             same |-> TRUE, joins |-> {}, terminal |-> FALSE, stops |-> 0,
             receipt |-> FALSE, keeper |-> TRUE, released |-> FALSE]
Owed == {"child","watcher","streams","borrower"}
Retire ==
    \/ /\ s.phase = "installed"
       /\ \E b \in BOOLEAN : s' = [s EXCEPT !.phase = "lost", !.bound = b]
    \/ /\ s.phase \in {"lost","drain"} /\ s.same
       /\ s' = [s EXCEPT !.same = FALSE]
    \/ /\ s.phase = "lost" /\ ~s.terminal
       /\ s' = [s EXCEPT !.terminal = TRUE]
    \/ /\ s.phase = "lost"
       /\ s' = [s EXCEPT !.phase = "drain",
                  !.stops = IF ~s.terminal /\ (s.same \/ Fault = "name") THEN 1 ELSE 0,
                  !.receipt = s.bound /\ s.same, !.terminal = @ \/ s.same]
    \/ /\ s.phase = "drain"
       /\ \E j \in Owed \ s.joins : s' = [s EXCEPT !.joins = @ \cup {j}]
    \/ /\ s.phase = "drain" /\ s.joins = Owed
       /\ LET proven == s.same /\ s.terminal /\ (~s.bound \/ s.receipt)
          IN s' = [s EXCEPT !.phase = "returned",
                    !.released = (proven /\ (s.receipt \/ Fault # "leak")) \/ Fault = "reboot",
                    !.keeper = ~(s.receipt \/ Fault = "keeper")]
    \/ /\ s.phase = "returned"
       /\ s' = [s EXCEPT !.phase = "again", !.stops = IF Fault = "repeat" THEN @+1 ELSE @]
Withdrawn ==
    /\ s.stops <= 1
    /\ s.receipt => s.bound
    /\ ~s.keeper => s.receipt
    /\ s.released => s.same /\ s.terminal /\ s.joins = Owed
    /\ s.phase \in {"returned","again"} /\ s.same /\ s.terminal => s.released
    /\ ~s.same /\ ~s.terminal => s.stops = 0


\* A saved delivery can wait in wake while the worker closes admission.
\* lease denotes the replacement publisher, not the thread draining calls.
Pair == [lane |-> "pair", call |-> "initial", owner |-> 1, selected |-> 0,
         lease |-> FALSE, bound |-> FALSE, finish |-> FALSE, closed |-> FALSE,
         invoked |-> FALSE, causes |-> 0, file |-> 3, writes |-> 0,
         tail |-> "open", recovered |-> FALSE, wrong |-> FALSE]
Active == s.call \in {"inside","read"}
Calls ==
    \/ /\ s.call = "initial"
       /\ s' = [s EXCEPT !.call = "captured", !.selected = s.owner]
    \/ /\ s.call = "captured"
       /\ s' = [s EXCEPT !.call = "wake"]
    \/ /\ s.call = "wake"
       /\ s' = [s EXCEPT !.call = IF s.closed THEN "observer" ELSE "inside"]
    \/ /\ s.call = "inside"
       /\ s' = [s EXCEPT !.call = "read", !.invoked = s.bound]
    \/ /\ s.call = "read"
       /\ s' = [s EXCEPT !.call = "done", !.finish = @ \/ s.invoked,
                 !.causes = IF s.invoked THEN @+1 ELSE @]
    \/ /\ s.call = "observer" /\ s.tail = "returned"
       /\ s' = [s EXCEPT !.call = "late",
                 !.causes = IF Fault = "forget" THEN @+1 ELSE @,
                 !.wrong = Fault = "retarget" /\ s.owner # s.selected]
    \/ /\ s.call \in {"captured","wake","observer"} /\ s.owner = 1 /\ ~s.lease
       /\ s' = [s EXCEPT !.lease = TRUE]
    \/ /\ s.lease /\ s.tail = "returned"
       /\ s' = [s EXCEPT !.lease = FALSE, !.owner = 2]
Reconcile ==
    \/ /\ ~s.bound /\ s' = [s EXCEPT !.bound = TRUE]
    \/ /\ s.bound /\ ~s.finish /\ s' = [s EXCEPT !.finish = TRUE]
    \/ /\ s.bound /\ ~s.closed
       /\ s' = [s EXCEPT !.closed = TRUE]
    \/ /\ s.closed /\ ~Active /\ s.tail = "open"
       /\ ~(s.lease /\ Fault = "cycle")
       /\ s' = [s EXCEPT !.tail = "claimed", !.finish = TRUE,
                 !.causes = IF s.causes = 0 \/ Fault = "duplicate" THEN @+1 ELSE @]
    \/ /\ s.tail = "claimed" /\ s.file = 3
       /\ s' = [s EXCEPT !.tail = "pending", !.writes = @+1]
    \/ /\ s.tail = "pending"
       /\ \E image \in {3,4} : s' = [s EXCEPT !.tail = "lost", !.file = image]
    \/ /\ s.tail = "lost"
       /\ s' = [s EXCEPT !.tail = "returned", !.writes = IF Fault = "retry4" THEN @+1 ELSE @]
    \/ /\ s.tail = "returned" /\ ~s.recovered
       /\ s' = [s EXCEPT !.recovered = TRUE]
Paired ==
    /\ s.causes <= 1 /\ s.writes <= 1 /\ ~s.wrong
    /\ s.tail # "open" => (s.closed /\ ~Active /\ s.causes = 1)
    /\ (s.closed /\ ~Active /\ s.tail = "open") => ENABLED Reconcile

\* A completed transfer retires strict openers through subsequent releases.
Roll == [lane |-> "roll", image |-> "M", legacy |-> TRUE, sh |-> FALSE,
         ex |-> FALSE, retired |-> FALSE, index |-> 0, opened |-> 0]
RollStep ==
    \/ /\ s.legacy /\ ~s.ex /\ s' = [s EXCEPT !.legacy = FALSE]
    \/ /\ ~s.ex /\ ~s.sh /\ (~s.retired \/ Fault = "fallback")
       /\ s' = [s EXCEPT !.sh = TRUE]
    \/ /\ s.sh /\ s' = [s EXCEPT !.sh = FALSE]
    \/ /\ s.index < 5 /\ s.opened = s.index /\ ~s.ex /\ ~s.sh /\ ~s.legacy
       /\ s' = [s EXCEPT !.ex = TRUE, !.retired = TRUE]
    \/ /\ s.ex /\ s.opened = s.index
       /\ s' = [s EXCEPT !.image = <<"K","F","K","F","restore">>[s.index+1],
                 !.index = @+1]
    \/ /\ s.ex /\ s.opened < s.index /\ s' = [s EXCEPT !.ex = FALSE]
    \/ /\ ~s.ex /\ s.opened < s.index
       /\ s' = [s EXCEPT !.opened = s.index,
                 !.retired = IF Fault = "restore" /\ s.index = 5 THEN FALSE ELSE @]
RollSafe ==
    /\ s.index > 0 => (s.retired /\ ~s.legacy /\ ~s.sh)
    /\ ~s.ex /\ s.opened < s.index => ENABLED RollStep

\* A blocked editor and the owner of one armed launch. A task winner
\* can arrive before launch proof or during communication.
Entry == [lane |-> "entry", pc |-> "pending", winner |-> "open", saved |-> "open",
          permit |-> FALSE, eligible |-> TRUE, proved |-> FALSE, comms |-> 0,
          finishes |-> 0, terminal |-> FALSE, joined |-> FALSE, released |-> FALSE,
          keeper |-> TRUE, bound |-> FALSE, original |-> TRUE, edited |-> FALSE]
Advance ==
    \/ /\ s.pc = "pending" /\ s' = [s EXCEPT !.pc = "registered"]
    \/ /\ s.pc = "registered" /\ s' = [s EXCEPT !.pc = "throttle"]
    \/ /\ s.pc = "throttle"
       /\ \E ok \in BOOLEAN : s' = [s EXCEPT !.pc = "armed", !.eligible = ok]
    \/ /\ s.pc = "armed"
       /\ s' = [s EXCEPT !.pc = IF s.eligible \/ Fault = "expired" THEN "wrapper" ELSE "denied"]
    \/ /\ s.pc = "wrapper" /\ s' = [s EXCEPT !.pc = "child"]
    \/ /\ s.pc = "child"
       /\ s' = [s EXCEPT !.pc = "disk", !.bound = TRUE]
    \/ /\ s.pc = "disk"
       /\ s' = [s EXCEPT !.pc = "generation", !.original = Fault # "oldgen"]
    \/ /\ s.pc = "generation"
       /\ s' = [s EXCEPT !.pc = "started", !.released = Fault = "reset"]
    \/ /\ s.pc = "started" /\ s' = [s EXCEPT !.pc = "stage"]
    \/ /\ s.pc = "stage"
       /\ s' = [s EXCEPT !.pc = "decision", !.permit = s.winner = "open"]
    \/ /\ s.pc = "decision"
       /\ \E exact \in BOOLEAN :
              s' = [s EXCEPT !.pc = IF s.permit /\ exact THEN "active" ELSE "unwind",
                     !.proved = s.permit /\ exact,
                     !.released = s.permit /\ (exact \/ Fault = "script")]
    \/ /\ s.pc = "active"
       /\ s' = [s EXCEPT !.pc = "unwind", !.comms = IF Fault = "loan" THEN 2 ELSE 1]
    \/ /\ s.pc = "unwind"
       /\ s' = [s EXCEPT !.pc = "wait", !.finishes = IF Fault = "twice" THEN 2 ELSE 1]
    \/ /\ s.pc = "wait"
       /\ \E known \in BOOLEAN : s' = [s EXCEPT !.pc = "watcher", !.terminal = known]
    \/ /\ s.pc = "watcher" /\ s' = [s EXCEPT !.pc = "producer", !.joined = TRUE]
    \/ /\ s.pc = "producer"
       /\ s' = [s EXCEPT !.pc = "closed", !.keeper = (~s.terminal /\ Fault # "unknown")
                           \/ (~s.original /\ Fault # "oldgen") \/ Fault = "strand",
                 !.released = @ \/ (s.original /\ s.terminal),
                 !.winner = IF Fault = "overwrite" THEN "failed" ELSE @]
    \/ /\ s.winner = "open" /\ s.pc # "closed"
       /\ s' = [s EXCEPT !.winner = "accepted", !.saved = "accepted"]
Edit == /\ s.released /\ ~s.edited /\ Fault # "starve"
        /\ s' = [s EXCEPT !.edited = TRUE]
EntrySafe ==
    /\ s.bound => s.eligible
    /\ s.released => (s.proved \/ (s.terminal /\ s.joined /\ s.original))
    /\ ~s.keeper => (s.terminal /\ s.joined /\ s.original)
    /\ (s.pc = "closed" /\ s.terminal /\ s.original) => ~s.keeper
    /\ s.comms <= 1 /\ s.finishes <= 1
    /\ s.saved = "accepted" => s.winner = s.saved
    /\ (s.released /\ ~s.edited) => ENABLED Edit

Start ==
    \/ s' = Entry
    \/ s' = Pair \/ s' = Roll
    \/ s' = Withdraw
    \/ \E n \in 2..4, b \in 4..7 : s' = Price @@ [slots |-> n, bytes |-> b]
    \/ s' = Delivery \/ s' = Transfer \/ s' = Job
    \/ s' = Return \/ s' = Scope \/ s' = Stop
Move ==
        CASE s.lane = "price" -> Sibling \/ (\E i \in Owners : Prepare(i) \/ Upgrade(i))
          [] s.lane = "entry" -> Advance \/ Edit
          [] s.lane = "pair" -> Calls \/ Reconcile
          [] s.lane = "roll" -> RollStep
          [] s.lane = "return" -> Convert
          [] s.lane = "withdraw" -> Retire
          [] s.lane = "scope" -> Launch
          [] s.lane = "stop" -> Invoke
          [] s.lane = "job" -> Settle
          [] s.lane = "transfer" -> Install
          [] s.lane = "delivery" -> Deliver
Safe ==
        CASE s.lane = "price" -> Priced
          [] s.lane = "entry" -> EntrySafe
          [] s.lane = "pair" -> Paired
          [] s.lane = "roll" -> RollSafe
          [] s.lane = "return" -> Returned
          [] s.lane = "withdraw" -> Withdrawn
          [] s.lane = "scope" -> Handoff
          [] s.lane = "stop" -> Reconciled
          [] s.lane = "job" -> JobSafe
          [] s.lane = "transfer" -> Compatible
          [] s.lane = "delivery" -> Retired
=============================================================================
