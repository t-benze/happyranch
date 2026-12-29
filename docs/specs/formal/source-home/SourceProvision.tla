------------------------- MODULE SourceProvision -------------------------
EXTENDS Naturals
CONSTANT Recheck
\* 1 and 2 share a listener port but have distinct live operations and IDs.
\* Owner 0 is free after abandonment, 3 is packaged. The two locks are one.
VARIABLES owner, live, captured, lock, record, witness, pending, files,
          intact, late, crashed, observed
vars == <<owner,live,captured,lock,record,witness,pending,files,
          intact,late,crashed,observed>>
Init ==
    /\ owner = 1 /\ live = 1 /\ captured = 0 /\ lock = 0
    /\ record = 0 /\ witness = 0 /\ pending = FALSE /\ files = 0
    /\ intact = TRUE /\ late = FALSE /\ crashed = FALSE /\ observed = 0
\* 0 = old intent, 1 = irrevocable inventory, 2 = completion with identities.
Clean == record = 0 /\ witness = 0 /\ ~pending /\ files = 0 /\ intact
Current == captured = owner /\ owner = live /\ live \in {1,2} /\ intact
Capture ==
    /\ captured = 0 /\ lock = 0 /\ owner = live /\ live \in {1,2}
    /\ captured' = owner
    /\ UNCHANGED <<owner,live,lock,record,witness,pending,files,intact,late,crashed,observed>>
Abandon ==
    /\ lock = 0 /\ Clean /\ live = owner /\ owner = 1
    /\ owner' = 0 /\ live' = 2
    /\ UNCHANGED <<captured,lock,record,witness,pending,files,intact,late,crashed,observed>>
Take ==
    /\ lock = 0 /\ owner = 0 /\ Clean /\ owner' \in {2,3}
    /\ UNCHANGED <<live,captured,lock,record,witness,pending,files,intact,late,crashed,observed>>
Begin ==
    /\ Current /\ Clean /\ lock = 0 /\ lock' = captured
    /\ UNCHANGED <<owner,live,captured,record,witness,pending,files,intact,late,crashed,observed>>
Prepare ==
    /\ lock # 0 /\ Current /\ ~pending /\ witness < 2
    /\ pending' = TRUE
    /\ UNCHANGED <<owner,live,captured,lock,record,witness,files,intact,late,crashed,observed>>
Publish ==
    /\ lock # 0 /\ pending
    /\ (Current \/ (~Recheck /\ record = 1 /\ witness = 1 /\ files < 4))
    /\ pending' = FALSE /\ late' = (late \/ ~Current)
    /\ IF record # witness THEN
          /\ witness' = record /\ UNCHANGED <<record, files>>
       ELSE IF record = 0 \/ files = 4 THEN
          /\ record' = record + 1 /\ UNCHANGED <<witness, files>>
       ELSE
          /\ files' = files + 1 /\ UNCHANGED <<record, witness>>
    /\ UNCHANGED <<owner,live,captured,lock,intact,crashed,observed>>
Loss ==
    /\ live # 0 /\ live' = 0
    /\ UNCHANGED <<owner,captured,lock,record,witness,pending,files,intact,late,crashed,observed>>
Drift ==
    /\ intact /\ intact' = FALSE
    /\ UNCHANGED <<owner,live,captured,lock,record,witness,pending,files,late,crashed,observed>>
Stop ==
    /\ lock # 0 /\ lock' = 0 /\ captured' = 0 /\ crashed' = (record > 0 \/ pending)
    /\ UNCHANGED <<owner,live,record,witness,pending,files,intact,late,observed>>
Refuse == ~Current /\ Stop
\* A new reader must capture again. It only observes a complete pair.
Readback ==
    /\ Current /\ record = 2 /\ witness = 2 /\ ~pending /\ files = 4
    /\ observed = 0 /\ observed' = captured /\ lock' = 0
    /\ UNCHANGED <<owner,live,captured,record,witness,pending,files,intact,late,crashed>>
Next == Capture \/ Abandon \/ Take \/ Begin \/ Prepare \/ Publish
        \/ Loss \/ Drift \/ Stop \/ Readback
Spec == Init /\ [][Next]_vars /\ WF_vars(Refuse)
Exclusive == (owner \in {0,3} => record = 0 /\ witness = 0 /\ ~pending /\ files = 0)
             /\ (lock # 0 => lock = owner)
Bound == (files > 0 => record >= 1 /\ witness >= 1)
         /\ (record = 2 => files = 4)
NoLate == ~late
Exact == observed # 0 => observed = owner /\ record = 2 /\ witness = 2 /\ files = 4
Fenced == (lock = 0 /\ (pending \/ record # witness \/ record = 1))
          => owner \in {1,2} /\ ~Clean /\ observed = 0
Settles == (lock # 0 /\ ~Current) ~> (lock = 0)
NoSuccess == observed # 2
NoRecovery == ~(crashed /\ observed = 1)
NoResidue == ~(crashed /\ lock = 0 /\ pending /\ files > 0 /\ live = 0)
NoTakeover == owner # 3
============================================================================
