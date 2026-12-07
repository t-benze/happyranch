-------------------------- MODULE BoundedLookup --------------------------
EXTENDS HostCleanup

\* Factor the bounded task lookup from Model F's native/store interleavings.
\* 2 candidates/matches means at least two; 129 rows is bound exhaustion.
VARIABLE lookup
lookupVars == <<vars, lookup>>
LookupInit == Init /\
    lookup \in [candidates : 0..2, rows : {1, 128, 129}, matches : 0..2,
               beforeCutoff : BOOLEAN, latest : BOOLEAN, quiescent : BOOLEAN,
               captured : BOOLEAN, result : {"unseen"}, delay : {60}, closed : {FALSE}]

Capture ==
    /\ ~lookup.captured
    /\ lookup' = [lookup EXCEPT !.captured = TRUE]
    /\ UNCHANGED vars

Evaluate ==
    LET result == LookupResult(lookup.captured, lookup.candidates, lookup.rows,
                               lookup.matches, lookup.beforeCutoff, lookup.latest)
        delay == EvidenceRetry(lookup.quiescent, result)
    IN /\ lookup.result # result \/ lookup.delay # delay
       /\ lookup' = [lookup EXCEPT !.result = result, !.delay = delay]
       /\ UNCHANGED vars

PublishLookup ==
    /\ lookup.quiescent /\ lookup.result = "proven" /\ ~lookup.closed
    /\ lookup' = [lookup EXCEPT !.closed = TRUE]
    /\ UNCHANGED vars

LookupNext == Capture \/ Evaluate \/ PublishLookup
LookupSpec == LookupInit /\ [][LookupNext]_lookupVars
    /\ WF_lookupVars(Capture) /\ WF_lookupVars(Evaluate) /\ WF_lookupVars(PublishLookup)

LookupSafety == lookup.closed =>
    lookup.quiescent /\ lookup.captured /\ lookup.candidates = 1 /\
    lookup.rows <= 128 /\ lookup.matches = 1 /\ lookup.beforeCutoff /\ lookup.latest
PendingRetryShort == lookup.quiescent /\ lookup.result = "pending" => lookup.delay = 1
HostWaitUnchanged == ~lookup.quiescent => lookup.delay = 60
LookupRecovery ==
    (lookup.quiescent /\ lookup.candidates = 1 /\ lookup.rows <= 128 /\
     lookup.matches = 1 /\ lookup.beforeCutoff /\ lookup.latest) => <>lookup.closed
=============================================================================
