------------------------- MODULE StartupPublication -------------------------
EXTENDS Naturals, FiniteSets
CONSTANT Interval
VARIABLES settled, wired, serving, age, completed, inbox, hints, firstSweep,
          publishing, sampling, stopped, closed
vars == <<settled, wired, serving, age, completed, inbox, hints, firstSweep,
          publishing, sampling, stopped, closed>>

Init == /\ settled = FALSE /\ wired = FALSE /\ serving = FALSE
        /\ age = 0 /\ completed = {1} /\ inbox = {} /\ hints = {}
        /\ firstSweep = FALSE /\ publishing = FALSE /\ sampling = FALSE
        /\ stopped = FALSE /\ closed = FALSE
Settle == /\ ~settled /\ ~stopped /\ settled' = TRUE /\ inbox' = completed
          /\ UNCHANGED <<wired, serving, age, completed, hints, firstSweep,
                         publishing, sampling, stopped, closed>>
Wire == /\ settled /\ ~wired /\ ~publishing /\ ~stopped /\ publishing' = TRUE
        /\ UNCHANGED <<settled, wired, serving, age, completed, inbox, hints,
                       firstSweep, sampling, stopped, closed>>
Published == /\ publishing /\ publishing' = FALSE /\ wired' = TRUE /\ hints' = inbox
             /\ UNCHANGED <<settled, serving, age, completed, inbox, firstSweep,
                            sampling, stopped, closed>>
Serve == /\ wired /\ ~serving /\ ~stopped /\ serving' = TRUE
         /\ UNCHANGED <<settled, wired, age, completed, inbox, hints, firstSweep,
                        publishing, sampling, stopped, closed>>
Sample == /\ serving /\ ~sampling /\ ~stopped /\ sampling' = TRUE
          /\ UNCHANGED <<settled, wired, serving, age, completed, inbox, hints,
                         firstSweep, publishing, stopped, closed>>
Sampled == /\ sampling /\ sampling' = FALSE
           /\ UNCHANGED <<settled, wired, serving, age, completed, inbox, hints,
                          firstSweep, publishing, stopped, closed>>
Stop == /\ ~stopped /\ stopped' = TRUE
        /\ UNCHANGED <<settled, wired, serving, age, completed, inbox, hints,
                       firstSweep, publishing, sampling, closed>>
Close == /\ stopped /\ ~publishing /\ ~sampling /\ closed' = TRUE
         /\ UNCHANGED <<settled, wired, serving, age, completed, inbox, hints,
                        firstSweep, publishing, sampling, stopped>>
Complete == /\ wired /\ ~stopped /\ 2 \notin completed
            /\ completed' = completed \cup {2}
            /\ UNCHANGED <<settled, wired, serving, age, inbox, hints, firstSweep,
                           publishing, sampling, stopped, closed>>
Tick == /\ wired /\ ~stopped /\ age < Interval /\ age' = age + 1
        /\ UNCHANGED <<settled, wired, serving, completed, inbox, hints, firstSweep,
                       publishing, sampling, stopped, closed>>
Sweep == /\ wired /\ ~stopped /\ age = Interval /\ firstSweep' = TRUE
         /\ inbox' = completed /\ hints' = completed
         /\ UNCHANGED <<settled, wired, serving, age, completed, publishing,
                        sampling, stopped, closed>>
Next == Settle \/ Wire \/ Published \/ Serve \/ Sample \/ Sampled \/ Stop \/ Close
        \/ Complete \/ Tick \/ Sweep
Spec == Init /\ [][Next]_vars /\ WF_vars(Settle) /\ WF_vars(Wire)
        /\ WF_vars(Published) /\ WF_vars(Serve) /\ WF_vars(Tick) /\ WF_vars(Sweep)
StartupSafety == serving => (settled /\ wired /\ ~publishing)
DelayedSweep == firstSweep => age = Interval
AuthenticHints == hints \subseteq inbox /\ inbox \subseteq completed
NativeRetirement == closed => (~publishing /\ ~sampling)
Discoverable == 2 \in completed ~> (2 \in hints \/ stopped)
=============================================================================
