------------------------ MODULE ThreadFileAdmission ------------------------
EXTENDS Naturals
CONSTANT PrematureOpen
VARIABLES ready, recovered, writers, fresh, certified, lastAdmissionSafe
vars == <<ready, recovered, writers, fresh, certified, lastAdmissionSafe>>
Init == /\ ready = FALSE /\ recovered = FALSE /\ writers = 0
        /\ fresh = FALSE /\ certified = FALSE /\ lastAdmissionSafe = TRUE
Attach == /\ writers = 0 /\ ready' = FALSE /\ recovered' = FALSE /\ writers' = 0
          /\ fresh' = FALSE /\ certified' = FALSE /\ lastAdmissionSafe' = TRUE
ProvenRecovery == /\ ~recovered /\ recovered' = TRUE /\ ready' = FALSE
                  /\ fresh' = FALSE /\ certified' = FALSE
                  /\ UNCHANGED <<writers, lastAdmissionSafe>>
UnprovenRecovery == /\ recovered' = FALSE /\ ready' = FALSE
                    /\ fresh' = FALSE /\ certified' = FALSE
                    /\ UNCHANGED <<writers, lastAdmissionSafe>>
EnterWriter == /\ writers < 2 /\ writers' = writers + 1 /\ fresh' = FALSE
               /\ UNCHANGED <<ready, recovered, certified, lastAdmissionSafe>>
DrainWriter == /\ writers > 0 /\ writers' = writers - 1
               /\ UNCHANGED <<ready, recovered, fresh, certified, lastAdmissionSafe>>
Invalidate == /\ ready' = FALSE /\ certified' = FALSE /\ fresh' = FALSE
              /\ UNCHANGED <<recovered, writers, lastAdmissionSafe>>
StartInventory == /\ fresh' = (recovered /\ writers = 0)
                  /\ UNCHANGED <<ready, recovered, writers, certified, lastAdmissionSafe>>
FinishInventory == /\ ((fresh /\ recovered /\ writers = 0) \/ PrematureOpen)
                   /\ ready' = TRUE /\ certified' = (fresh /\ recovered /\ writers = 0)
                   /\ UNCHANGED <<recovered, writers, fresh, lastAdmissionSafe>>
BeginLarge == /\ ready /\ lastAdmissionSafe' = (recovered /\ certified)
              /\ UNCHANGED <<ready, recovered, writers, fresh, certified>>
Next == Attach \/ ProvenRecovery \/ UnprovenRecovery \/ EnterWriter \/ DrainWriter \/ Invalidate
        \/ StartInventory \/ FinishInventory \/ BeginLarge
TypeOK == /\ ready \in BOOLEAN /\ recovered \in BOOLEAN /\ writers \in 0..2
          /\ fresh \in BOOLEAN /\ certified \in BOOLEAN /\ lastAdmissionSafe \in BOOLEAN
ReadyNeedsCertificate == ready => (recovered /\ certified)
NoEarlyAdmission == lastAdmissionSafe
Spec == Init /\ [][Next]_vars
=============================================================================
