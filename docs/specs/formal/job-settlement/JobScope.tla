---------------------------- MODULE JobScope ----------------------------
EXTENDS Naturals, FiniteSets
CONSTANT UnsafeGroupProof
VARIABLES mode, members, launched, reaped, readable, daemon, fence, proof
vars == <<mode, members, launched, reaped, readable, daemon, fence, proof>>
Init == /\ mode \in {"scope", "fallback"}
        /\ members = {} /\ launched = FALSE /\ reaped = FALSE
        /\ readable = TRUE /\ daemon = TRUE /\ fence = TRUE /\ proof = FALSE
Launch == /\ ~launched /\ daemon
          /\ launched' = TRUE /\ members' = {"root"}
          /\ UNCHANGED <<mode, reaped, readable, daemon, fence, proof>>
Escape == /\ "root" \in members /\ "escape" \notin members
          /\ members' = members \cup {"escape"}
          /\ UNCHANGED <<mode, launched, reaped, readable, daemon, fence, proof>>
RootExit == /\ "root" \in members /\ members' = members \ {"root"}
            /\ UNCHANGED <<mode, launched, reaped, readable, daemon, fence, proof>>
Reap == /\ launched /\ "root" \notin members /\ ~reaped /\ reaped' = TRUE
        /\ UNCHANGED <<mode, members, launched, readable, daemon, fence, proof>>
\* Guardian deadline or daemon terminal teardown; scope never contains daemon.
ScopeKill == /\ mode = "scope" /\ launched /\ members # {}
             /\ members' = {}
             /\ UNCHANGED <<mode, launched, reaped, readable, daemon, fence, proof>>
ReadError == /\ readable /\ readable' = FALSE
             /\ UNCHANGED <<mode, members, launched, reaped, daemon, fence, proof>>
Crash == /\ daemon /\ daemon' = FALSE
         /\ UNCHANGED <<mode, members, launched, reaped, readable, fence, proof>>
\* Native observation and closing the duplicate fd are one original-owner step.
Close == /\ daemon /\ launched /\ reaped /\ readable /\ fence
         /\ (IF mode = "scope" /\ ~UnsafeGroupProof THEN members = {}
             ELSE "root" \notin members)
         /\ fence' = FALSE /\ proof' = TRUE
         /\ UNCHANGED <<mode, members, launched, reaped, readable, daemon>>
Next == Launch \/ Escape \/ RootExit \/ Reap \/ ScopeKill \/ ReadError \/ Crash \/ Close
Spec == Init /\ [][Next]_vars
TypeOK == /\ mode \in {"scope", "fallback"} /\ members \subseteq {"root", "escape"}
          /\ \A b \in {launched, reaped, readable, daemon, fence, proof}: b \in BOOLEAN
PositiveClosure == ~fence => proof /\ reaped /\ launched
ScopeCoversEscape == mode = "scope" /\ ~fence => members = {}
ErrorRetainsFence == ~readable /\ ~proof => fence
=============================================================================
