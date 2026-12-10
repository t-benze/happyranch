------------------------ MODULE LegacyPolicy ------------------------
EXTENDS Naturals, Integers, TLC
VARIABLES now, activation, expiry, recovery, state, reference, mode,
          previousExpiry, lastAction
vars == <<now,activation,expiry,recovery,state,reference,mode,previousExpiry,lastAction>>
Times == {0,7,8,180,187,188,194,195,196}
Init == /\ now = 0 /\ activation = -1 /\ expiry = -1 /\ recovery = -1
        /\ state = "legacy" /\ reference = "absent" /\ mode = "preview"
        /\ previousExpiry = -1 /\ lastAction = "init"
Tick(t) == /\ t \in Times /\ t > now /\ now' = t
           /\ UNCHANGED <<activation,expiry,recovery,state,reference,mode,previousExpiry,lastAction>>
Activate(evidence) == /\ activation = -1 /\ now >= 7 /\ evidence
                      /\ activation' = now /\ expiry' = now+180 /\ state' = "active"
                      /\ previousExpiry' = expiry /\ lastAction' = "activate"
                      /\ UNCHANGED <<now,recovery,reference,mode>>
Observe(action) == /\ action \in {"view","download","restart","activateAgain","dryRun"}
                   /\ previousExpiry' = expiry /\ lastAction' = action
                   /\ UNCHANGED <<now,activation,expiry,recovery,state,reference,mode>>
Reference(r) == /\ r \in {"absent","live","indeterminate"} /\ reference' = r
                /\ UNCHANGED <<now,activation,expiry,recovery,state,mode,previousExpiry,lastAction>>
Mode(m) == /\ m \in {"preview","enforce","off"} /\ mode' = m
           /\ UNCHANGED <<now,activation,expiry,recovery,state,reference,previousExpiry,lastAction>>
Expire == /\ state = "active" /\ mode = "enforce" /\ activation >= 7
          /\ now >= expiry /\ reference = "absent"
          /\ state' = "recoverable" /\ recovery' = now+7
          /\ previousExpiry' = expiry /\ lastAction' = "expire"
          /\ UNCHANGED <<now,activation,expiry,reference,mode>>
Delete == /\ state = "recoverable" /\ mode = "enforce" /\ now >= recovery
          /\ reference = "absent" /\ state' = "deleted"
          /\ previousExpiry' = expiry /\ lastAction' = "delete"
          /\ UNCHANGED <<now,activation,expiry,recovery,reference,mode>>
Next == (\E t \in Times: Tick(t)) \/ (\E e \in BOOLEAN: Activate(e))
        \/ (\E a \in {"view","download","restart","activateAgain","dryRun"}: Observe(a))
        \/ (\E r \in {"absent","live","indeterminate"}: Reference(r))
        \/ (\E m \in {"preview","enforce","off"}: Mode(m)) \/ Expire \/ Delete
FixedGrace == activation >= 0 => expiry = activation+180
NoImplicitRenewal == lastAction \in {"view","download","restart","activateAgain","dryRun"} => expiry = previousExpiry
FullRecovery == state = "deleted" => now >= recovery /\ recovery >= expiry+7
UnactivatedHeld == activation = -1 => state = "legacy" /\ expiry = -1
Spec == Init /\ [][Next]_vars
=============================================================================
