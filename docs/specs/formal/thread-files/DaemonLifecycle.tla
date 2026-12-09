--------------------------- MODULE DaemonLifecycle ---------------------------
EXTENDS Naturals, FiniteSets
CONSTANTS CloseBeforeDrain, LeakSlots, InventProof
VARIABLES phase, dbOpen, workers, slots, proof, recovered, refused
vars == <<phase, dbOpen, workers, slots, proof, recovered, refused>>
Kinds == {"body", "hash", "recovery", "inventory", "tick"}
Init == /\ phase = "open" /\ dbOpen = TRUE /\ workers = {}
        /\ slots = 2 /\ proof \in BOOLEAN /\ recovered = FALSE /\ refused = FALSE
Admit == /\ phase = "open" /\ dbOpen
         /\ \E k \in Kinds \ workers : workers' = workers \cup {k}
         /\ UNCHANGED <<phase, dbOpen, slots, proof, recovered, refused>>
Finish == /\ workers # {}
          /\ \E k \in workers : workers' = workers \ {k}
          /\ UNCHANGED <<phase, dbOpen, slots, proof, recovered, refused>>
Recover == /\ "recovery" \in workers /\ (proof \/ InventProof)
           /\ recovered' = TRUE
           /\ UNCHANGED <<phase, dbOpen, workers, slots, proof, refused>>
RefuseRemoval == /\ phase = "open" /\ workers # {} /\ ~refused
                 /\ refused' = TRUE
                 /\ UNCHANGED <<phase, dbOpen, workers, slots, proof, recovered>>
Stop == /\ phase = "open" /\ phase' = "stopping"
        /\ UNCHANGED <<dbOpen, workers, slots, proof, recovered, refused>>
Close == /\ phase = "stopping" /\ (workers = {} \/ CloseBeforeDrain)
         /\ phase' = "closed" /\ dbOpen' = FALSE
         /\ slots' = IF LeakSlots THEN slots ELSE 0
         /\ UNCHANGED <<workers, proof, recovered, refused>>
Next == Admit \/ Finish \/ Recover \/ RefuseRemoval \/ Stop \/ Close
Spec == Init /\ [][Next]_vars
NativeUsersKeepDatabase == workers # {} => dbOpen
ClosedReturnsSlots == phase = "closed" => slots = 0
RecoveryUsesRealProof == recovered => proof
=============================================================================
