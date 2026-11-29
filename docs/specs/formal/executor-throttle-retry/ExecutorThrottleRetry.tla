----------------------- MODULE ExecutorThrottleRetry -----------------------
EXTENDS Naturals, Sequences, TLC

CONSTANT UnsafeSuccessRetry
VARIABLES schedule, initialOrdinal, attempt, launches, delays, pc, raw,
          rateLimited, successLaunch, excludedLaunch, outcome
vars == <<schedule, initialOrdinal, attempt, launches, delays, pc, raw,
          rateLimited, successLaunch, excludedLaunch, outcome>>

Excluded == {"provider.quota", "provider.auth", "provider.no-route"}
Kinds == Excluded \cup {"no-event", "provider.rate-limit", "provider.other"}
Results == [kind : Kinds, status : {0, 429}, signature : BOOLEAN,
            success : {"true", "false", "absent"}]
Succeeded(r) == r.success # "false"

\* raw is the last usable v2 error, or the legacy stream when none exists.
Classified(r) ==
    IF r.kind = "no-event" THEN r.signature
    ELSE IF r.kind \in Excluded THEN FALSE
    ELSE r.kind = "provider.rate-limit" \/ r.status = 429 \/ r.signature

Init ==
    /\ schedule \in {<<>>, <<5, 15, 45>>}
    /\ initialOrdinal \in 0..Len(schedule)
    /\ attempt = initialOrdinal
    /\ launches = 0
    /\ delays = <<>>
    /\ pc = "launch"
    /\ raw = [kind |-> "no-event", status |-> 0,
               signature |-> FALSE, success |-> "false"]
    /\ rateLimited = FALSE
    /\ successLaunch = 0
    /\ excludedLaunch = 0
    /\ outcome = "none"

Launch ==
    /\ pc = "launch"
    /\ \E r \in Results:
        /\ raw' = r
        /\ successLaunch' = IF Succeeded(r) THEN launches + 1 ELSE successLaunch
        /\ excludedLaunch' = IF r.kind \in Excluded
                              THEN launches + 1 ELSE excludedLaunch
    /\ launches' = launches + 1
    /\ pc' = "classify"
    /\ UNCHANGED <<schedule, initialOrdinal, attempt, delays, rateLimited, outcome>>

Classify ==
    /\ pc = "classify"
    /\ rateLimited' = Classified(raw)
    /\ pc' = "decide"
    /\ UNCHANGED <<schedule, initialOrdinal, attempt, launches, delays, raw,
                   successLaunch, excludedLaunch, outcome>>

RetryWorthy == rateLimited /\ (UnsafeSuccessRetry \/ ~Succeeded(raw))
Decide ==
    /\ pc = "decide"
    /\ IF RetryWorthy /\ attempt < Len(schedule)
       THEN /\ pc' = "backoff"
            /\ outcome' = "none"
       ELSE /\ pc' = "done"
            /\ outcome' = IF Succeeded(raw) THEN "success" ELSE "failure"
    /\ UNCHANGED <<schedule, initialOrdinal, attempt, launches, delays, raw,
                   rateLimited, successLaunch, excludedLaunch>>

\* Release/finish, sleep schedule[attempt], reacquire a fresh attempt.
\* No new budget is minted on reentry; initialOrdinal is already spent.
Backoff ==
    /\ pc = "backoff"
    /\ delays' = Append(delays, schedule[attempt + 1])
    /\ attempt' = attempt + 1
    /\ pc' = "launch"
    /\ UNCHANGED <<schedule, initialOrdinal, launches, raw, rateLimited,
                   successLaunch, excludedLaunch, outcome>>

Next == Launch \/ Classify \/ Decide \/ Backoff
Spec == Init /\ [][Next]_vars /\ WF_vars(Launch) /\ WF_vars(Classify)
             /\ WF_vars(Decide) /\ WF_vars(Backoff)

TypeOK ==
    /\ schedule \in {<<>>, <<5, 15, 45>>}
    /\ initialOrdinal \in 0..Len(schedule)
    /\ attempt \in Nat /\ launches \in Nat
    /\ delays \in Seq({5, 15, 45})
    /\ pc \in {"launch", "classify", "decide", "backoff", "done"}
    /\ raw \in Results /\ rateLimited \in BOOLEAN
    /\ successLaunch \in 0..launches /\ excludedLaunch \in 0..launches
    /\ outcome \in {"none", "success", "failure"}

SuccessNeverReplayed == successLaunch = 0 \/
    (launches = successLaunch /\ pc \notin {"launch", "backoff"})
ExcludedNeverRetried == excludedLaunch = 0 \/
    (launches = excludedLaunch /\ pc \notin {"launch", "backoff"})
BoundedRetries ==
    /\ attempt \in initialOrdinal..Len(schedule)
    /\ launches <= 1 + Len(schedule) - initialOrdinal
    /\ attempt = initialOrdinal + Len(delays)
BackoffMatchesSchedule == delays = SubSeq(schedule, initialOrdinal + 1, attempt)
ExhaustedThrottleFails ==
    (pc \in {"backoff", "done"} /\ rateLimited /\ ~Succeeded(raw)
     /\ attempt = Len(schedule)) => (pc = "done" /\ outcome = "failure")
Terminates == <> (pc = "done")
=============================================================================
