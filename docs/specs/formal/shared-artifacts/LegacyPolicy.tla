------------------------ MODULE LegacyPolicy ------------------------
EXTENDS Naturals, Integers, TLC
VARIABLES now, activation, expiry, recovery, state, reference, enabled,
          accepted, previousExpiry, lastAction
vars == <<now,activation,expiry,recovery,state,reference,enabled,accepted,previousExpiry,lastAction>>
Times == {0,7,8,180,187,188,194,195,196}
Init == /\ now = 0 /\ activation = -1 /\ expiry = -1 /\ recovery = -1
        /\ state = "legacy" /\ reference = "absent" /\ enabled = TRUE
        /\ accepted = FALSE /\ previousExpiry = -1 /\ lastAction = "init"
Tick(t) == /\ t \in Times /\ t > now /\ now' = t
           /\ UNCHANGED <<activation,expiry,recovery,state,reference,enabled,accepted,previousExpiry,lastAction>>
FirstOn == /\ enabled /\ activation = -1
           /\ activation' = now /\ expiry' = now+180 /\ state' = "active"
           /\ previousExpiry' = expiry /\ lastAction' = "firstOn"
           /\ UNCHANGED <<now,recovery,reference,enabled,accepted>>
Accept(evidence) == /\ enabled /\ activation >= 0 /\ ~accepted
                   /\ now >= activation+7 /\ evidence /\ accepted' = TRUE
                   /\ lastAction' = "accept" /\ previousExpiry' = expiry
                   /\ UNCHANGED <<now,activation,expiry,recovery,state,reference,enabled>>
Observe(action) == /\ action \in {"view","download","restart","evaluateAgain"}
                   /\ previousExpiry' = expiry /\ lastAction' = action
                   /\ UNCHANGED <<now,activation,expiry,recovery,state,reference,enabled,accepted>>
Reference(r) == /\ r \in {"absent","live","indeterminate"} /\ reference' = r
                /\ UNCHANGED <<now,activation,expiry,recovery,state,enabled,accepted,previousExpiry,lastAction>>
Toggle(e) == /\ e \in BOOLEAN /\ enabled' = e
             /\ expiry' = IF e /\ ~enabled /\ state = "active" /\ now >= expiry THEN now+7 ELSE expiry
             /\ recovery' = IF e /\ ~enabled /\ state = "recoverable" /\ recovery < now+7 THEN now+7 ELSE recovery
             /\ previousExpiry' = expiry /\ lastAction' = "toggle"
             /\ UNCHANGED <<now,activation,state,reference,accepted>>
Expire == /\ state = "active" /\ enabled /\ accepted
          /\ now >= expiry /\ reference = "absent"
          /\ state' = "recoverable" /\ recovery' = now+7
          /\ previousExpiry' = expiry /\ lastAction' = "expire"
          /\ UNCHANGED <<now,activation,expiry,reference,enabled,accepted>>
Delete == /\ state = "recoverable" /\ enabled /\ accepted /\ now >= recovery
          /\ reference = "absent" /\ state' = "deleted"
          /\ previousExpiry' = expiry /\ lastAction' = "delete"
          /\ UNCHANGED <<now,activation,expiry,recovery,reference,enabled,accepted>>
Next == (\E t \in Times: Tick(t)) \/ FirstOn \/ (\E e \in BOOLEAN: Accept(e))
        \/ (\E a \in {"view","download","restart","evaluateAgain"}: Observe(a))
        \/ (\E r \in {"absent","live","indeterminate"}: Reference(r))
        \/ (\E e \in BOOLEAN: Toggle(e)) \/ Expire \/ Delete
FixedGrace == activation >= 0 => expiry >= activation+180
NoImplicitRenewal == lastAction \in {"view","download","restart","evaluateAgain"} => expiry = previousExpiry
FullRecovery == state = "deleted" => now >= recovery /\ recovery >= expiry+7
UnactivatedHeld == activation = -1 => state = "legacy" /\ expiry = -1
SafetyWait == state \in {"recoverable","deleted"} => accepted /\ now >= activation+7
OffHeld == lastAction \in {"expire","delete"} => enabled
Spec == Init /\ [][Next]_vars
=============================================================================
