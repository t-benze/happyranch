------------------------ MODULE AttachmentMedia ------------------------
EXTENDS Naturals, FiniteSets
CONSTANT Owners
VARIABLES live, retired, reading, pending, generation, readGeneration, revision, readRevision, stale
vars == <<live, retired, reading, pending, generation, readGeneration, revision, readRevision, stale>>
Init == /\ live = {} /\ retired = {} /\ reading = {} /\ pending = {}
        /\ generation = 0 /\ readGeneration = [o \in Owners |-> 0]
        /\ revision = [o \in Owners |-> 0] /\ readRevision = [o \in Owners |-> 0] /\ stale = FALSE
Register(o) == /\ o \notin live /\ live' = live \cup {o}
               /\ UNCHANGED <<retired, reading, pending, generation, readGeneration, revision, readRevision, stale>>
Request(o) == /\ o \in live \ retired /\ revision[o] < 2
              /\ revision' = [revision EXCEPT ![o] = @ + 1] /\ pending' = pending \cup {o}
              /\ UNCHANGED <<live, retired, reading, generation, readGeneration, readRevision, stale>>
Start(o) == /\ o \in pending /\ o \notin reading /\ o \notin retired
            /\ reading' = reading \cup {o} /\ pending' = pending \ {o}
            /\ readGeneration' = [readGeneration EXCEPT ![o] = generation]
            /\ readRevision' = [readRevision EXCEPT ![o] = revision[o]]
            /\ UNCHANGED <<live, retired, generation, revision, stale>>
Deliver(o) == /\ o \in reading /\ o \notin retired /\ readGeneration[o] = generation /\ readRevision[o] = revision[o]
              /\ reading' = reading \ {o}
              /\ stale' = stale \/ readGeneration[o] # generation \/ readRevision[o] # revision[o]
              /\ UNCHANGED <<live, retired, pending, generation, readGeneration, revision, readRevision>>
Retire(o) == /\ o \in live /\ retired' = retired \cup {o} /\ pending' = pending \ {o}
             /\ UNCHANGED <<live, reading, generation, readGeneration, revision, readRevision, stale>>
Drain(o) == /\ o \in retired /\ reading' = reading \ {o}
            /\ live' = live \ {o} /\ retired' = retired \ {o}
            /\ UNCHANGED <<pending, generation, readGeneration, revision, readRevision, stale>>
DrainRead(o) == /\ o \in reading /\ readRevision[o] # revision[o]
                /\ reading' = reading \ {o}
                /\ UNCHANGED <<live, retired, pending, generation, readGeneration, revision, readRevision, stale>>
Navigate == /\ generation < 2 /\ generation' = generation + 1
            /\ retired' = live /\ pending' = {}
            /\ UNCHANGED <<live, reading, readGeneration, revision, readRevision, stale>>
Next == (\E o \in Owners : Register(o) \/ Request(o) \/ Start(o) \/ Deliver(o) \/ Retire(o) \/ Drain(o) \/ DrainRead(o)) \/ Navigate
Spec == Init /\ [][Next]_vars
Bounded == /\ Cardinality(live) <= Cardinality(Owners)
           /\ reading \subseteq live /\ pending \subseteq live
NoRetiredQueue == pending \cap retired = {}
NoStaleDelivery == ~stale
=============================================================================
