-------------------------- MODULE DirectConnect --------------------------
EXTENDS Naturals
\* Two ledgers, three possible serving generations. Each ledger has one
\* pending projection and one independently eligible immutable retry.
CONSTANT DropOnCancel
VARIABLES gen, root, phase, work, owner, waiter, pending, badWrite
vars == <<gen, root, phase, work, owner, waiter, pending, badWrite>>
Roots == {"A", "B"}
Jobs == Roots \X {"project", "retry"}
Init == /\ gen = 1 /\ root = "A" /\ phase = "open"
        /\ work = "idle" /\ owner = 0 /\ waiter = FALSE
        /\ pending = Jobs /\ badWrite = FALSE
Acquire(j) ==
    /\ phase = "open" /\ work = "idle" /\ j \in pending /\ j[1] = root
    /\ work' = j /\ owner' = gen /\ waiter' = TRUE
    /\ UNCHANGED <<gen, root, phase, pending, badWrite>>
Cancel ==
    /\ waiter /\ waiter' = FALSE
    /\ UNCHANGED <<gen, root, phase, work, owner, pending, badWrite>>
Return(commit) ==
    /\ work # "idle"
    /\ badWrite' = (badWrite \/ (commit /\ (owner # gen \/ work[1] # root)))
    /\ pending' = IF commit THEN pending \ {work} ELSE pending
    /\ work' = "idle" /\ owner' = 0 /\ waiter' = FALSE
    /\ UNCHANGED <<gen, root, phase>>
Quiescent == work = "idle" \/ (DropOnCancel /\ ~waiter)
Barrier ==
    /\ phase = "open" /\ gen < 3 /\ Quiescent
    /\ phase' = "swap"
    /\ UNCHANGED <<gen, root, work, owner, waiter, pending, badWrite>>
Adopt(r) ==
    /\ phase = "swap" /\ root' = r /\ gen' = gen + 1 /\ phase' = "open"
    /\ UNCHANGED <<work, owner, waiter, pending, badWrite>>
Phase(from, to) ==
    /\ phase = from /\ phase' = to
    /\ UNCHANGED <<gen, root, work, owner, waiter, pending, badWrite>>
Next == (\E j \in Jobs : Acquire(j)) \/ Cancel \/ (\E c \in BOOLEAN : Return(c))
        \/ Barrier \/ (\E r \in Roots : Adopt(r))
        \/ Phase("swap", "open") \/ Phase("swap", "failed")
        \/ Phase("open", "drain") \/ (Quiescent /\ Phase("drain", "closed"))
Spec == Init /\ [][Next]_vars
OwnsWork == work # "idle" => /\ owner = gen /\ work[1] = root
                              /\ work \in pending /\ phase \in {"open", "drain"}
OnlySelectedWrites == ~badWrite
=============================================================================
