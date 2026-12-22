-------------------------- MODULE TaskPreparation --------------------------
EXTENDS Naturals, TLC
\* One launch owner and an independent explicit fetch in the same workspace.
\* Kind is fixed for this visit, including across a retry.
VARIABLES kind, stage, effects, git, control, process, attempt, releases, sibling
vars == <<kind, stage, effects, git, control, process, attempt, releases, sibling>>
owner == <<kind, stage, effects, git, control, process, attempt, releases>>
Idle == [leases |-> 0, exits |-> 0, returned |-> FALSE, closed |-> FALSE]
Init ==
    /\ kind \in {"task", "runner", "rollback"}
    /\ stage = "materialize" /\ effects = {} /\ git = Idle
    /\ control = "go" /\ process = "absent"
    /\ attempt = 1 /\ releases = 0 /\ sibling = "ready"

Fetch ==
    /\ sibling \in {"ready", "busy"}
    /\ sibling' = IF sibling = "ready" THEN "busy" ELSE "done"
    /\ UNCHANGED owner

\* One hold and Resume, or cancellation. Already started work must drain.
Active == stage \notin {"done", "unknown"}
Allowed == control \in {"go", "resumed"}
Signal ==
    /\ Active
    /\ \/ /\ control = "go" /\ control' = "held"
       \/ /\ control # "cancel" /\ control' = "cancel"
    /\ UNCHANGED <<stage, effects, git, process, attempt, releases>>
Resume ==
    /\ Active /\ control = "held" /\ control' = "resumed"
    /\ UNCHANGED <<stage, effects, git, process, attempt, releases>>

\* Collapse materialization and integrity to one successful retained receipt.
Retain ==
    /\ stage = "materialize" /\ Allowed
    /\ effects' = {"store", "workspace"}
    /\ stage' = IF kind = "task" THEN "attachments" ELSE "worker"
    /\ git' = IF kind = "task" THEN git ELSE [git EXCEPT !.leases = 1]
    /\ UNCHANGED <<control, process, attempt, releases>>
Join ==
    /\ stage = "worker" /\ stage' = "outer"
    /\ git' = [git EXCEPT !.returned = TRUE]
    /\ UNCHANGED <<effects, control, process, attempt, releases>>
Close ==
    /\ stage = "outer" /\ stage' = "unlock"
    /\ git' = [git EXCEPT !.closed = TRUE]
    /\ UNCHANGED <<effects, control, process, attempt, releases>>
Unlock ==
    /\ stage = "unlock"
    /\ git' = [git EXCEPT !.exits = @ + 1]
    /\ stage' \in {IF kind = "rollback" THEN "attachments" ELSE "ready", "unknown"}
    /\ UNCHANGED <<effects, control, process, attempt, releases>>
TaskEffect ==
    /\ Allowed /\ stage \in {"attachments", "scratch"}
    /\ effects' = effects \cup {stage}
    /\ stage' = IF stage = "attachments" THEN "scratch" ELSE "ready"
    /\ UNCHANGED <<git, control, process, attempt, releases>>
Launch ==
    /\ stage = "ready" /\ Allowed
    /\ stage' = "running" /\ process' = "live"
    /\ UNCHANGED <<effects, git, control, attempt, releases>>
Refuse ==
    /\ stage \in {"materialize", "attachments", "scratch", "ready"}
    /\ (control = "cancel" \/ (stage = "ready" /\ Allowed))
    /\ stage' = "refused"
    /\ UNCHANGED <<effects, git, control, process, attempt, releases>>
Reap ==
    /\ stage = "running" /\ stage' = "drained" /\ process' = "reaped"
    /\ UNCHANGED <<effects, git, control, attempt, releases>>
\* A retry reuses the task's retained preparation after confirmed process exit.
Retry ==
    /\ kind # "runner" /\ stage = "drained" /\ Allowed /\ attempt = 1
    /\ stage' = "ready" /\ attempt' = 2 /\ process' = "absent"
    /\ UNCHANGED <<effects, git, control, releases>>
Release ==
    /\ stage \in {"refused", "drained"} /\ stage' = "done"
    /\ releases' = releases + 1
    /\ UNCHANGED <<effects, git, control, process, attempt>>
LoseProof ==
    /\ Active /\ stage' = "unknown"
    /\ UNCHANGED <<effects, git, control, process, attempt, releases>>

Advance ==
    /\ UNCHANGED <<kind, sibling>>
    /\ Resume \/ Retain \/ Join \/ Close \/ Unlock \/ TaskEffect \/ Launch
       \/ Refuse \/ Reap \/ Retry \/ Release
Next == Fetch \/ Advance \/ (UNCHANGED <<kind, sibling>> /\ (Signal \/ LoseProof))
Spec == Init /\ [][Next]_vars /\ WF_vars(Advance) /\ WF_vars(Fetch)

NoPhantom == kind = "task" => git = Idle
Ordered ==
    /\ (git.closed => git.returned)
    /\ (git.exits > 0 => git.closed)
    /\ git.exits <= git.leases /\ git.leases <= 1
Prepared ==
    /\ (("attachments" \in effects) => {"store", "workspace"} \subseteq effects)
    /\ (("scratch" \in effects) => "attachments" \in effects)
    /\ (process # "absent" =>
           /\ {"store", "workspace"} \subseteq effects
           /\ (kind # "runner" => "scratch" \in effects)
           /\ (kind # "task" => git.exits = 1))
SingleRelease ==
    /\ releases <= 1
    /\ (releases = 1 => stage = "done" /\ process # "live" /\ git.exits = git.leases)
    /\ (stage = "done" => releases = 1)
NoLateLaunch == [][(process # "live" /\ process' = "live") => Allowed]_vars
UnknownSticks == [](stage = "unknown" => [](stage = "unknown"))
Progress == <>(~Active /\ sibling = "done")

\* Reachability diagnostics, printed once when each selected state is checked.
Witness ==
    CASE stage = "running" /\ control = "resumed" /\ attempt = 2 /\ sibling = "busy"
         -> PrintT(<<kind, "retry during fetch after Resume">>)
      [] stage = "unknown" /\ control = "go" /\ sibling = "ready" /\ attempt = 1
         /\ process = "live" -> PrintT(<<kind, "lost live process proof">>)
      [] stage = "refused" /\ control = "cancel" /\ sibling = "done"
         /\ "scratch" \in effects /\ attempt = 1 -> PrintT(<<kind, "cancel after scratch">>)
      [] stage = "unlock" /\ control = "held" /\ sibling = "busy"
         -> PrintT(<<kind, "joined and closed under hold">>)
      [] OTHER -> TRUE
=============================================================================
