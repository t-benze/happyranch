---------------------------- MODULE Discovery ----------------------------
EXTENDS HostCleanup

CONSTANT Defect
VARIABLE d
scanVars == <<vars, d>>
Attempts == {1, 2}
Faults == {"owner", "mode", "identity", "signature", "epoch", "invalid"}
Token(n) == [active |-> n, last |-> n]
Absent(t) == [t EXCEPT !.active = 0]

\* One task, two exact sibling rows on separate pages. The independent
\* hold, capacity, closure and fresh native proofs may never be ready.
ScanInit ==
    /\ Init /\ taskState = "stranded"
    /\ d = [step |-> "begin", token |-> Token(1), captured |-> Token(1),
            compared |-> Token(1), seen |-> {}, installed |-> {}, checked |-> {}, fault |-> "none",
            stable |-> FALSE, hold |-> TRUE, capacity |-> FALSE,
            closure |-> FALSE, complete |-> FALSE, warning |-> FALSE,
            published |-> FALSE, gone |-> {}, grants |-> <<>>]

BeginScan ==
    /\ d.step = "begin" /\ d.gone # Attempts
    /\ d' = [d EXCEPT !.step = "page", !.captured = d.token,
             !.seen = {}, !.complete = FALSE, !.fault = "none"]

ReadPage ==
    /\ d.step = "page"
    /\ LET r == IF d.seen = {} THEN 1 ELSE 2
       IN d' = [d EXCEPT !.seen = @ \cup {r}, !.installed = (@ \cup {r}) \ d.gone,
                !.step = IF r = 2 THEN "validate" ELSE "page"]

\* Page yield can resume, or discovery can fail before exhausting.
\* The second page is provisional until the context exits normally.
Validate ==
    /\ d.step \in {"page", "validate"} /\ d.seen # {}
    /\ IF d.step = "page"
       THEN /\ ~d.stable
            /\ d' = [d EXCEPT !.step = "compare", !.fault = "partial"]
       ELSE \E f \in (IF d.stable THEN {"none"} ELSE Faults \cup {"none"}):
            d' = [d EXCEPT !.step = "compare", !.fault = f]

\* One interfering raise per trace, either still present or raised and
\* cleared while the scanner saw absence. No new proof follows from a race.
Interfere ==
    /\ d.step = "compare" /\ d.fault = "none" /\ ~d.stable
    /\ d.token.last = 1
    /\ \E t \in (IF d.token.active = 0 THEN {Token(2), Absent(Token(2))}
                 ELSE {Token(2)}):
         d' = [d EXCEPT !.token = t, !.warning = TRUE]

\* Generation 3 represents all subsequent failed passes. Further failed
\* passes cannot compare-clear, and no race reuses this saturated value.
Compare ==
    /\ d.step = "compare"
    /\ LET valid == d.fault = "none" \/ Defect = d.fault
           matched == DiscoveryMatches(d.captured, d.token)
                       \/ Defect = "stale"
                       \/ (Defect = "aba" /\ d.token.active = 0)
           accept == valid /\ matched /\
                     (d.captured.active # 0 \/ Defect # "need-token")
       IN d' = [d EXCEPT !.step = "work", !.complete = accept, !.compared = d.token,
                !.token = IF ~valid THEN Token(3)
                          ELSE IF accept THEN Absent(@) ELSE @,
                !.warning = IF ~valid THEN TRUE ELSE IF accept THEN FALSE ELSE @]

\* Ready evidence represents a fresh proof for that exact immutable
\* sibling. No proof is inferred for records still in the unseen suffix.
Check(r) ==
    /\ r \in d.installed \ d.checked
    /\ d' = [d EXCEPT !.checked = @ \cup {r}]

PublishTask ==
    /\ ~d.published /\ d.closure
    /\ \/ d.step = "work" /\ (d.complete \/ (Defect = "stale-publish"
              /\ d.token.last # d.captured.last /\ d.fault = "none"))
       \/ Defect = "suffix" /\ d.step = "page" /\ d.seen = {1}
    /\ d.installed \subseteq d.checked
    /\ d' = [d EXCEPT !.published = TRUE, !.step = "published"]

RetireAttempt(r) ==
    /\ d.step \in {"work", "published"} /\ d.published /\ d.complete
    /\ r \in d.installed \cap d.checked /\ r \notin d.gone
    /\ d' = [d EXCEPT !.gone = @ \cup {r}, !.installed = @ \ {r}]

NextTurn ==
    /\ d.step \in {"work", "published"} /\ d.gone # Attempts
    /\ d' = [d EXCEPT !.step = "begin"]

Grant ==
    /\ d.token.active = 0 /\ d.installed = {} /\ ~d.hold /\ d.capacity
    /\ Len(d.grants) < 2
    /\ d' = [d EXCEPT !.grants = Append(@, Len(d.grants) + 1)]

EnvironmentChange ==
    \/ d' = [d EXCEPT !.stable = TRUE]
    \/ d' = [d EXCEPT !.closure = TRUE]
    \/ d' = [d EXCEPT !.hold = FALSE]
    \/ d' = [d EXCEPT !.capacity = TRUE]

ScanNext ==
    /\ UNCHANGED vars
    /\ \/ BeginScan \/ ReadPage \/ Validate \/ Interfere \/ Compare
       \/ PublishTask \/ NextTurn \/ Grant \/ EnvironmentChange
       \/ \E r \in Attempts: Check(r) \/ RetireAttempt(r)

ScanSpec == ScanInit /\ [][ScanNext]_scanVars
    /\ WF_d(BeginScan) /\ WF_d(ReadPage) /\ WF_d(Validate) /\ WF_d(Compare)
    /\ WF_d(NextTurn) /\ SF_d(PublishTask) /\ WF_d(Grant)
    /\ \A r \in Attempts: SF_d(RetireAttempt(r))

StableVerifiedClear == d.step = "work" /\ d.fault # "none" =>
    ~d.complete /\ d.token.active # 0 /\ d.warning
NewerDiscoveryPreserved ==
    d.step = "work" /\ d.fault = "none" /\ d.compared # d.captured =>
        ~d.complete /\ d.warning /\ d.token = d.compared
TaskPublicationCovered ==
    d.step = "published" =>
        d.checked = Attempts /\ d.closure /\ d.fault = "none" /\
        d.seen = Attempts /\ d.token.active = 0 /\ d.token.last = d.captured.last
ExactRetirement ==
    d.gone # {} => d.published /\ d.gone \subseteq d.checked /\
                   d.installed = Attempts \ d.gone
NoDiscoveryGap ==
    /\ (d.token.active = 0 => d.installed \cup d.gone = Attempts)
    /\ (d.grants # <<>> => d.gone = Attempts /\ ~d.hold /\ d.capacity)
    /\ d.grants \in {<<>>, <<1>>, <<1, 2>>}
Eligible == d.stable /\ d.checked = Attempts /\ d.closure /\ d.capacity /\ ~d.hold
EventualEligibleAdmission == (<>[]Eligible) => <>(d.grants = <<1, 2>>)
=============================================================================
