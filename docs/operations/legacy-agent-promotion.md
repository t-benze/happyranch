# Promote legacy pending agents offline

New founder creation and manager enrollment create active agents immediately.
This operator procedure handles only pre-existing `org/agents/_pending/*.md`.
There is no startup promotion, approval API, or approval UI.

Stop every daemon and writer using the selected daemon home and runtime through
the normal stop procedure. Maintain exclusive operator custody for the entire
command; do not restart concurrently or run an older binary. Select the actual
canonical absolute daemon home and runtime container, and use the repository's
installed Python environment:

```bash
uv run --frozen python scripts/promote_legacy_agents.py --daemon-home /absolute/daemon-home --runtime-root /absolute/runtime --org ORG
uv run --frozen python scripts/promote_legacy_agents.py --daemon-home /absolute/daemon-home --runtime-root /absolute/runtime --org ORG --apply --confirm-cooperative-offline
```

The first command defaults to dry-run: validation/report only, without roster,
workspace or team changes. Both modes retain the daemon-home flock and the
existing exclusive org-access fence; lock files can be created, but are never
unlinked or used as a daemon boot/PID marker. Held or ambiguous custody, serving
PID/port markers, unsafe paths and invalid runtime/org identity refuse execution.
A confirmation flag never overrides those checks. No database/schema is upgraded.

Each pending definition must parse, use an available name and registered team
and executor, and agree with existing team membership. A pending manager must
already be that team's registered manager. The apply command stages the exact
pending bytes at the canonical active path, adds missing worker membership, and
uses the same unchanged active provisioning owner as founder creation: declared
repository clones, workspace/settings/allow-rules and agent directories. It
removes the pending source only after every setup step succeeds.

On setup failure, the script removes its staged active file, leaves the pending
source intact and restores the original teams file. It prints a per-agent
recovery action, continues other agents and exits nonzero if any failed. Partial
workspace/repository files are retained for inspection; repair their cause under
offline custody, then explicitly rerun apply. Never delete a pending source to
conceal a failed setup. A crash can leave both staged and pending files: the next
run refuses the conflict; inspect both and the partial workspace before removing
only the uncommitted stage under operator custody. Rollback I/O failure also
requires manual custody/repair; it is never reported as success.

After successful promotion, rerunning is a no-op for that agent and creates no
duplicate team membership. Historical authority snapshot bytes and schema
fingerprints retain read compatibility with `pending`; they are not rewritten.
Normal startup owns its existing canonical authority refresh after offline work.
Source delivery does not authorize running this procedure on the live runtime.
Regression exercises use synthetic temporary runtimes only; see
[local verification](local-ci.md#active-agent-enrollment-thr-423).
