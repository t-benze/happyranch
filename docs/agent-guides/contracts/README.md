# Feature contracts

These files hold the detailed, Founder-approved feature contracts that used to
live inline in the repository-root `AGENTS.md`. They were moved verbatim on
2026-10-30 so that `AGENTS.md` stays short enough to load every session.

Read the file that matches the feature you are changing, together with the
matching guide in `docs/agent-guides/`. Implementation, behavior tests and the
OpenAPI snapshot still own runtime rules.

| File | Covers |
| --- | --- |
| [reusable-workflows.md](reusable-workflows.md) | Sequential @1 and generic @2 contracts: immutable definitions, bounded graph validation, reduction, dispatch and Start@2 admission/continuation |
| [coding-workflow.md](coding-workflow.md) | Current generic Coding role reports and retained native/readers; historical ordered Coding/K0–K3 contracts are retired source attribution |
| [coding-practice-rules.md](coding-practice-rules.md) | Repeat findings into lint rules, design-time formal models and monthly engineering check-in (THR-386 seq28) |
| [document-workflows.md](document-workflows.md) | Current sequential document outputs, shared authority publication and dormant storage integrity; historical document services/transports are retired |
| [authority-policy.md](authority-policy.md) | THR-181 escalation policy/hook, THR-229 v2 dual-text policy checkpoints, THR-277/279 refusal routing and display, THR-299/291 continuation receipts |
| [task-orchestration.md](task-orchestration.md) | Creation-time task ownership, attachment claims and correction budget, verified retry transactions, delegated retry failures, root Pause/Resume, human-team failed recovery, root retry thread association |
| [runtime-lifecycle.md](runtime-lifecycle.md) | Native launch refusals, task/thread preparation ownership, repository refresh and Git leases, preparation recovery, async runner/org lifetimes, cleanup diagnostics, startup refusal safety, audit indexes, parent-wake admission, graceful shutdown |
| [teams-and-org-admin.md](teams-and-org-admin.md) | Retained launch-admission hooks, founder-managed teams, empty Default team, org portability preflight |
| [threads-and-naming.md](threads-and-naming.md) | Thread delivery release, reply routing/exchange, rename/pin/paging, provider session resume, reply breaker, task-followup replacement, naming core/API/CLI/UI, literal text and recipient intentions |
| [thread-file-uploads.md](thread-file-uploads.md) | P4 foundation checkpoint: strict configuration, RAM-only whole-file admission and additive upload storage; remaining custody/capacity/API gaps |
| [shared-artifacts.md](shared-artifacts.md) | Bounded retention, quota/admission, provisional attribution, references, notices, daily gates, fenced recovery/deletion and [reviewed legacy import](../../operations/shared-artifacts-classification.md) |
| [jobs-and-cleanup.md](jobs-and-cleanup.md) | Automatic job admission/Stop, nightly disk sweeper, task-scratch evidence, workspace cleanup scheduler and safety, current-use scanner, root-terminal worktree reconciliation |
| [executors-and-platform.md](executors-and-platform.md) | Reasoning effort, canonical skill store and workspace links, task capacity, host-resource concurrency, bounded Codex completion recovery |
| [remote-access-and-remote-jobs.md](remote-access-and-remote-jobs.md) | Remote jobs S1/S2, managed remote access contract, Supported-DIY connector |
| [memory-census.md](memory-census.md) | THR-091 memory census, reporting, acceptance and capture rules |
| [observability.md](observability.md) | Usage v1 attribution/read model, metrics persistence, failure diagnostics |
| [ci-and-testing.md](ci-and-testing.md) | Lint-only merge CI, daily Product E2E, integration test venue, source boundary lint, retained PR1022 test notes |

## Design reference policy

For end-user setup and product surface, use the repository-root `README.md`.
When a retained design names a retired `protocol/` document or skill as its
current source, use the
matching bundled skill and agent guide instead. Historical `protocol/` paths
identify documents retired after `01d5ede5`; use Git history for their contents.
The [specs index](../../specs/README.md) identifies current designs.
When a spec conflicts with current sources, treat it as historical unless the
index marks it `current`.

### Spec status labels

- `current`: Current design reference for behavior not fully captured elsewhere.
- `implemented`: Implemented; check current behavior in agent guides, tests and code.
- `superseded`: Replaced by a later design or implementation shape.
- `historical`: Background rather than a current contract.
- `abandoned`: Not implemented or intentionally dropped.

New specs should include a short status block near the top:

```md
> Status: implemented
> Current Source: docs/agent-guides/features-and-invariants.md
> Superseded By: docs/specs/YYYY-MM-DD-newer-design.md
> Notes: Uses old CLI naming; current command is `happyranch`.
```
