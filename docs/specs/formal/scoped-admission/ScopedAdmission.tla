------------------------- MODULE ScopedAdmission -------------------------
EXTENDS Naturals, Sequences, FiniteSets, TLC

CONSTANTS UnsafeNarrow, UnsafeClear, UnsafeHeadOnly, MaxGeneration
Requests == {"ax1", "ay1", "bx1", "ax2"}
Causes == {"A", "B"}
Org(r) == IF r = "bx1" THEN "B" ELSE "A"
Agent(r) == IF r = "ay1" THEN "y" ELSE "x"
Owner(c) == IF c = "A" THEN "ax1" ELSE "bx1"
\* Scope levels form each owner's session < agent < org < host chain.
Covers(c, level, r) ==
    level = 3 \/ (Org(Owner(c)) = Org(r) /\
      (level = 2 \/ (Agent(Owner(c)) = Agent(r) /\
        (level = 1 \/ Owner(c) = r))))
Cap == 2

VARIABLES queue, active, served, cancelled, stopped,
          live, gen, scope, alive, proof, clearToken,
          badGrant, badHostGrant, badNarrow, badClear, badOrder
vars == <<queue, active, served, cancelled, stopped,
          live, gen, scope, alive, proof, clearToken,
          badGrant, badHostGrant, badNarrow, badClear, badOrder>>
Q == {queue[i] : i \in 1..Len(queue)}
Blocked(r) == \E c \in Causes : live[c] /\ Covers(c, scope[c], r)
Eligible == {r \in Q : ~Blocked(r)}
Remove(r) == SelectSeq(queue, LAMBDA x : x # r)
First(r) == \E i \in 1..Len(queue) : queue[i] = r /\
              \A j \in 1..(i-1) : Blocked(queue[j])

Init == /\ queue = <<"ax1", "ay1", "bx1", "ax2">>
        /\ active = {} /\ served = {} /\ cancelled = {} /\ stopped = FALSE
        /\ live = [c \in Causes |-> FALSE]
        /\ gen = [c \in Causes |-> 0]
        /\ scope = [c \in Causes |-> 3]
        /\ alive = [c \in Causes |-> FALSE]
        /\ proof = [c \in Causes |-> 0]
        /\ clearToken = [c \in Causes |-> 0]
        /\ badGrant = FALSE /\ badHostGrant = FALSE /\ badNarrow = FALSE
        /\ badClear = FALSE /\ badOrder = FALSE

\* First raise may have complete attribution. Replacement uncertainty starts
\* host-wide. Old proof and an in-flight clear token deliberately survive it.
Raise(c, level) ==
    /\ gen[c] < MaxGeneration
    /\ (level = 3 \/ (gen[c] = 0 /\ level = 1))
    /\ live' = [live EXCEPT ![c] = TRUE]
    /\ gen' = [gen EXCEPT ![c] = @ + 1]
    /\ scope' = [scope EXCEPT ![c] = level]
    /\ alive' = [alive EXCEPT ![c] = TRUE]
    /\ UNCHANGED <<queue, active, served, cancelled, stopped, proof, clearToken,
                   badGrant, badHostGrant, badNarrow, badClear, badOrder>>
Gone(c) ==
    /\ live[c] /\ alive[c]
    /\ alive' = [alive EXCEPT ![c] = FALSE]
    /\ UNCHANGED <<queue, active, served, cancelled, stopped, live, gen, scope,
                   proof, clearToken, badGrant, badHostGrant, badNarrow, badClear, badOrder>>
ObserveGone(c) ==
    /\ live[c] /\ ~alive[c]
    /\ proof' = [proof EXCEPT ![c] = gen[c]]
    /\ clearToken' = [clearToken EXCEPT ![c] = gen[c]]
    /\ UNCHANGED <<queue, active, served, cancelled, stopped, live, gen, scope,
                   alive, badGrant, badHostGrant, badNarrow, badClear, badOrder>>
Fresh(c) == ~alive[c] /\ proof[c] = gen[c] /\ gen[c] > 0
Narrow(c, level) ==
    /\ live[c] /\ level < scope[c]
    /\ (UnsafeNarrow \/ Fresh(c))
    /\ scope' = [scope EXCEPT ![c] = level]
    /\ badNarrow' = (badNarrow \/ ~Fresh(c))
    /\ UNCHANGED <<queue, active, served, cancelled, stopped, live, gen, alive,
                   proof, clearToken, badGrant, badHostGrant, badClear, badOrder>>
Widen(c, level) ==
    /\ live[c] /\ level > scope[c]
    /\ scope' = [scope EXCEPT ![c] = level]
    /\ UNCHANGED <<queue, active, served, cancelled, stopped, live, gen, alive,
                   proof, clearToken, badGrant, badHostGrant, badNarrow, badClear, badOrder>>
CompareClear(c) ==
    /\ live[c] /\ clearToken[c] > 0
    /\ (UnsafeClear \/ (clearToken[c] = gen[c] /\ Fresh(c)))
    /\ live' = [live EXCEPT ![c] = FALSE]
    /\ badClear' = (badClear \/ clearToken[c] # gen[c])
    /\ UNCHANGED <<queue, active, served, cancelled, stopped, gen, scope, alive,
                   proof, clearToken, badGrant, badHostGrant, badNarrow, badOrder>>

Grant == \E r \in Q :
    /\ ~stopped /\ Cardinality(active) < Cap /\ r \in Eligible /\ First(r)
    /\ (~UnsafeHeadOnly \/ r = Head(queue))
    /\ queue' = Remove(r) /\ active' = active \cup {r} /\ served' = served \cup {r}
    /\ badGrant' = (badGrant \/ Blocked(r))
    /\ badHostGrant' = (badHostGrant \/ (\E c \in Causes : live[c] /\ scope[c] = 3))
    /\ badOrder' = (badOrder \/ ~First(r))
    /\ UNCHANGED <<cancelled, stopped, live, gen, scope, alive, proof, clearToken,
                   badNarrow, badClear>>
Release(r) ==
    /\ r \in active /\ active' = active \ {r}
    /\ UNCHANGED <<queue, served, cancelled, stopped, live, gen, scope, alive,
                   proof, clearToken, badGrant, badHostGrant, badNarrow, badClear, badOrder>>
Cancel(r) ==
    /\ r \in Q /\ queue' = Remove(r) /\ cancelled' = cancelled \cup {r}
    /\ UNCHANGED <<active, served, stopped, live, gen, scope, alive, proof, clearToken,
                   badGrant, badHostGrant, badNarrow, badClear, badOrder>>
Shutdown ==
    /\ ~stopped /\ stopped' = TRUE /\ queue' = <<>> /\ cancelled' = cancelled \cup Q
    /\ UNCHANGED <<active, served, live, gen, scope, alive, proof, clearToken,
                   badGrant, badHostGrant, badNarrow, badClear, badOrder>>
Next == Grant \/ Shutdown \/
    (\E r \in Requests : Release(r) \/ Cancel(r)) \/
    (\E c \in Causes : Gone(c) \/ ObserveGone(c) \/ CompareClear(c) \/
       (\E level \in 0..3 : Raise(c, level) \/ Narrow(c, level) \/ Widen(c, level)))
Spec == Init /\ [][Next]_vars /\ WF_vars(Grant) /\
        (\A r \in Requests : WF_vars(Release(r)))

TypeOK == /\ queue \in Seq(Requests) /\ Len(queue) = Cardinality(Q)
          /\ active \subseteq served /\ served \subseteq Requests
          /\ cancelled \subseteq Requests /\ stopped \in BOOLEAN
          /\ live \in [Causes -> BOOLEAN] /\ alive \in [Causes -> BOOLEAN]
          /\ gen \in [Causes -> 0..MaxGeneration]
          /\ proof \in [Causes -> 0..MaxGeneration]
          /\ clearToken \in [Causes -> 0..MaxGeneration]
          /\ scope \in [Causes -> 0..3]
          /\ Q \intersect (served \cup cancelled) = {}
          /\ served \intersect cancelled = {}
WithinCap == Cardinality(active) <= Cap
NoCoveredGrant == ~badGrant
HostBlocksAll == ~badHostGrant /\
    ((\E c \in Causes : live[c] /\ scope[c] = 3) => Eligible = {})
ProofBeforeNarrow == ~badNarrow
GenerationSafe == ~badClear
EligibleFIFO == ~badOrder
\* No business completion promise for a cause that remains live/unknown.
NoStarvation == \A r \in Requests :
    ((<>[](~Blocked(r) /\ ~stopped)) /\ [](r \notin cancelled)) => <>(r \in served)
=============================================================================
