# Offline workflow authoring storage

Source procedure only. Use prepared disposable copies for development.
Operating on a real org requires separate authorization for that org,
a maintenance window, backup, stop, migration and restart. No startup
upgrade or automatic rollback exists.

## Preconditions

1. Use code supporting the [authoring companion](../agent-guides/contracts/reusable-workflows.md#org-workflow-storage)
   on every reader. The target must already have exact schema2, ownership2
   and pending storage. An absent or classic org is ineligible. Existing
   classic orgs stay on the classic layout and currently have no supported
   upgrade path to pending. Fresh initialization creates the pending layout
   with authoring storage already installed.
2. Establish the registered active runtime and daemon home. Stop all writers
   and maintain exclusion of starts, workers and other operators for the
   entire procedure. Preserve lifecycle files and locks. Resolve recovery
   data with an authorized SQLite checkpoint procedure before inspection.
   A free lock alone cannot exclude future starts.
3. Retain a protected, verified restorable backup and its digest. The apply
   argument must name a separate, regular, single-link byte copy of the
   stopped, checkpointed main file. Verify restoration on a separate copy.
   Never copy a changing SQLite main file as a backup. Use absolute canonical
   paths without symlinks. Keep backups outside the active runtime.

## Inspect and apply

Set RUNTIME, ORG and BACKUP for the authorized copy. Use the same locked
Python 3.14 environment and daemon home throughout.

```sh
uv run --frozen --python 3.14 python scripts/migrate_workflow_authoring.py --runtime-root "$RUNTIME" --org "$ORG"
uv run --frozen --python 3.14 python scripts/migrate_workflow_authoring.py --runtime-root "$RUNTIME" --org "$ORG" --apply --confirm-cooperative-offline --backup "$BACKUP"
uv run --frozen --python 3.14 python scripts/migrate_workflow_authoring.py --runtime-root "$RUNTIME" --org "$ORG"
```

The default immutable inspection creates no DB sidecars or org fence.
It checks path, lifecycle, checkpoint, org identity, layout, marker,
pending keys, integrity, FKs and complete compatible history. Check and apply
refuse before writing if any definition occupies rowid -1 or if all rowids
in a nonempty definitions table are negative. In the latter case, successive
implicit inserts would eventually reach the reserved -1. An empty table or
a nonnegative maximum avoids the reserved -1 during implicit allocation if
-1 is free. This check gives no general allocation guarantee.
The first result is `migration_required` or `verified`. Verified reapply
performs no installation or write.

Apply checks the backup, acquires exclusive org access and rechecks under
BEGIN IMMEDIATE. It installs only the empty companion, its indexes and
guards. A typed row digest including counts, original rowids and pending
keys must agree before commit and after reopen. Expect `migrated` then
`verified`. No preset, settings, run, task or role is allocated.

On any failure keep the org stopped and preserve the DB, sidecars, lock
observations and backup. A precommit error rolls the transaction back.
After an interrupted commit, lost acknowledgment or failed reopen, use a
fresh read-only inspection before considering any further action. A verified
target needs no resend. An exact pending source still needs a separately
authorized decision to apply. Escalate any partial, damaged, inaccessible
or uncertain state. Never drop guards, downgrade code, delete lock files,
rewrite rows or restore automatically. Total removal of all companion
evidence can look like old pending storage. Never serve a suspected copy.
