----------------------------- MODULE SendBind -----------------------------
EXTENDS Naturals, FiniteSets, TLC
CONSTANT UnsafePublication
Files == {1, 2}
VARIABLES state, admitted, digest, memory, locations, intents, bound,
          messages, receipt, control, conflicts, live
vars == <<state, admitted, digest, memory, locations, intents, bound,
          messages, receipt, control, conflicts, live>>
Init == /\ state = "not_started" /\ admitted = FALSE /\ digest = 0
        /\ memory = 0 /\ locations = [f \in Files |-> "ready"]
        /\ intents = {} /\ bound = {} /\ messages = 0 /\ receipt = FALSE
        /\ control = 0 /\ conflicts = {} /\ live = FALSE
Begin == /\ state = "not_started" /\ state' = "checking"
         /\ memory' \in {1, 2} /\ control' = 1 /\ live' = TRUE
         /\ UNCHANGED <<admitted,digest,locations,intents,bound,messages,receipt,conflicts>>
Refuse == /\ state = "checking" /\ state' = "failed" /\ live' = FALSE /\ memory' = 0
          /\ UNCHANGED <<admitted,digest,locations,intents,bound,messages,receipt,control,conflicts>>
Admit == /\ state = "checking" /\ live /\ admitted' = TRUE /\ digest' = memory
         /\ state' = "committing" /\ intents' = Files
         /\ UNCHANGED <<memory,locations,bound,messages,receipt,control,conflicts,live>>
Move(f) == /\ state = "committing" /\ live /\ f \in intents /\ locations[f] = "ready"
           /\ locations' = [locations EXCEPT ![f] = "moved"]
           /\ UNCHANGED <<state,admitted,digest,memory,intents,bound,messages,receipt,control,conflicts,live>>
Publish == /\ state = "committing" /\ live /\ \A f \in Files: locations[f] = "moved"
           /\ bound' = Files /\ messages' = 1 /\ receipt' = TRUE
           /\ state' = "committed" /\ live' = FALSE /\ memory' = 0
           /\ UNCHANGED <<admitted,digest,locations,intents,control,conflicts>>
Crash == /\ state \in {"checking","committing","committed"} /\ live
         /\ live' = FALSE /\ memory' = 0
         /\ UNCHANGED <<state,admitted,digest,locations,intents,bound,messages,receipt,control,conflicts>>
Recover == /\ ~live /\ state \in {"checking","committing"}
           /\ ~receipt /\ messages = 0 /\ state' = "failed"
           /\ locations' = [f \in Files |-> "ready"] /\ intents' = {}
           /\ UNCHANGED <<admitted,digest,memory,bound,messages,receipt,control,conflicts,live>>
Hold == /\ ~live /\ state = "committing" /\ state' = "held"
        /\ UNCHANGED <<admitted,digest,memory,locations,intents,bound,messages,receipt,control,conflicts,live>>
Replay(payload, destination) ==
    /\ state # "not_started"
    /\ IF destination # control \/ (live /\ memory # payload) \/ (admitted /\ digest # payload)
          THEN conflicts' = conflicts \cup {<<payload,destination>>}
          ELSE UNCHANGED conflicts
    /\ UNCHANGED <<state,admitted,digest,memory,locations,intents,bound,messages,receipt,control,live>>
Unsafe == /\ UnsafePublication /\ state = "committing"
          /\ bound' = {1} /\ messages' = 1
          /\ UNCHANGED <<state,admitted,digest,memory,locations,intents,receipt,control,conflicts,live>>
Next == Begin \/ Refuse \/ Admit \/ Publish \/ Crash \/ Recover \/ Hold \/ Unsafe
        \/ (\E f \in Files: Move(f)) \/ (\E p \in {1,2}, d \in {1,2}: Replay(p,d))
Spec == Init /\ [][Next]_vars
NoRejectedDigest == ~admitted => digest = 0
AtomicPublication == messages = 1 <=> (receipt /\ bound = Files /\ state = "committed")
NoUnaccountedFile == \A f \in Files: locations[f] = "moved" => f \in intents
NoFailedMove == state = "failed" => (messages = 0 /\ \A f \in Files: locations[f] = "ready")
NoDuplicateMessage == messages \in {0,1}
CommittedNeverCompensated == receipt => (\A f \in Files: locations[f] = "moved")
=============================================================================
