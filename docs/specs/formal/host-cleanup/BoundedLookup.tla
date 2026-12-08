-------------------------- MODULE BoundedLookup --------------------------
EXTENDS HostCleanup

\* Factor the bounded task lookup from Model F's native/store interleavings.
\* 2 candidates/matches means at least two. Rows cross multiple page boundaries.
VARIABLE lookup
lookupVars == <<vars, lookup>>
LookupInit == Init /\
    lookup \in [candidates : 0..2, rows : {1, 128, 129, 257}, scanned : {0}, matches : 0..2,
               beforeCutoff : BOOLEAN, latest : BOOLEAN, quiescent : BOOLEAN,
               captured : BOOLEAN, result : {"unseen"}, delay : {60}, closed : {FALSE}]

Capture ==
    /\ ~lookup.captured
    /\ lookup' = [lookup EXCEPT !.captured = TRUE]
    /\ UNCHANGED vars

Page ==
    /\ lookup.captured /\ lookup.candidates = 1 /\ lookup.scanned < lookup.rows
    /\ lookup' = [lookup EXCEPT !.scanned = IF @ + 128 < lookup.rows THEN @ + 128 ELSE lookup.rows]
    /\ UNCHANGED vars

Evaluate ==
    LET result == LookupResult(lookup.captured, lookup.candidates, lookup.rows,
                               lookup.scanned = lookup.rows, lookup.matches,
                               lookup.beforeCutoff, lookup.latest)
        delay == EvidenceRetry(lookup.quiescent, result)
    IN /\ lookup.result # result \/ lookup.delay # delay
       /\ lookup' = [lookup EXCEPT !.result = result, !.delay = delay]
       /\ UNCHANGED vars

PublishLookup ==
    /\ lookup.quiescent /\ lookup.result = "proven" /\ ~lookup.closed
    /\ lookup' = [lookup EXCEPT !.closed = TRUE]
    /\ UNCHANGED vars

LookupNext == Capture \/ Page \/ Evaluate \/ PublishLookup
LookupSpec == LookupInit /\ [][LookupNext]_lookupVars
    /\ WF_lookupVars(Capture) /\ WF_lookupVars(Page)
    /\ WF_lookupVars(Evaluate) /\ WF_lookupVars(PublishLookup)

LookupSafety == lookup.closed =>
    lookup.quiescent /\ lookup.captured /\ lookup.candidates = 1 /\
    lookup.scanned = lookup.rows /\ lookup.matches = 1 /\ lookup.beforeCutoff /\ lookup.latest
PendingRetryShort == lookup.quiescent /\ lookup.result = "pending" => lookup.delay = 1
HostWaitUnchanged == ~lookup.quiescent => lookup.delay = 60
LookupRecovery ==
    (lookup.quiescent /\ lookup.candidates = 1 /\
     lookup.matches = 1 /\ lookup.beforeCutoff /\ lookup.latest) => <>lookup.closed
=============================================================================
