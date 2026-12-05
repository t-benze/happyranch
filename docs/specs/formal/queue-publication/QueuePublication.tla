------------------------- MODULE QueuePublication -------------------------
EXTENDS Naturals, TLC
CONSTANT UnsafeLatePut
VARIABLES worker, receipt, inserted, dbHeld, callback, loopBlocked
vars == <<worker, receipt, inserted, dbHeld, callback, loopBlocked>>
Init == /\ worker = "holding" /\ receipt = "pending" /\ inserted = 0
        /\ dbHeld = TRUE /\ callback = "queued" /\ loopBlocked \in BOOLEAN
Put == /\ callback = "queued" /\ ~loopBlocked
       /\ (receipt = "pending" \/ UnsafeLatePut)
       /\ inserted' = inserted + 1 /\ callback' = "retired"
       /\ receipt' = IF receipt = "pending" THEN "inserted" ELSE receipt
       /\ UNCHANGED <<worker, dbHeld, loopBlocked>>
Timeout == /\ receipt = "pending" /\ receipt' = "refused"
           /\ UNCHANGED <<worker, inserted, dbHeld, callback, loopBlocked>>
Return == /\ worker = "holding" /\ receipt # "pending"
          /\ worker' = "returned" /\ dbHeld' = FALSE /\ loopBlocked' = FALSE
          /\ UNCHANGED <<receipt, inserted, callback>>
RetireRefusal == /\ callback = "queued" /\ receipt = "refused"
                 /\ callback' = "retired"
                 /\ UNCHANGED <<worker, receipt, inserted, dbHeld, loopBlocked>>
Next == Put \/ Timeout \/ Return \/ RetireRefusal
Spec == Init /\ [][Next]_vars /\ WF_vars(Timeout) /\ WF_vars(Return)
NoLatePut == receipt = "refused" => inserted = 0
AtMostOne == inserted <= 1
RealReceipt == receipt = "inserted" => inserted = 1
ReceiptBeforeRelease == ~dbHeld => receipt # "pending"
WorkerReturns == <>(worker = "returned")
=============================================================================
