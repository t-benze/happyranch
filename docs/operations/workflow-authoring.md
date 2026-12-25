# Offline workflow authoring storage

Source procedure only. Use prepared disposable copies for development.
Operating on a real org requires separate authorization for that org,
a maintenance window, backup, stop, migration and restart. No startup
upgrade or automatic rollback exists.

## Eligible layouts

Every reader must support the [authoring companion](../agent-guides/contracts/reusable-workflows.md#org-workflow-storage).
The target must have exact sequential schema 2 and ownership 2, either
classic with Coding or pending. Classic stays classic. This procedure adds
none of the pending layout's objects and provides no upgrade to pending.
Fresh orgs already include authoring on the pending layout. Absent, partial
or altered workflow storage is ineligible.

Use the installer and readers from the release with manager creation
before applying to any org. The three authoring tables now accept
`founder` or `agent:<id>` as principal. CHECK constraints restrict agents
to Save, version 1, and reserve all retirements for the Founder. The
exact-shape reader refuses the previous Founder-only DDL, even when
empty. Stop and escalate if that layout exists. This procedure neither
converts it nor migrates existing authoring rows.

The reader also recognizes a revisioned versions table for private
compatibility tests. This installer refuses that layout with
`workflow_author_target_unsupported` on inspection and apply. A readable
history does not establish installation or upgrade authority. Stop there.
Fresh databases and absent-companion installation keep the version-one
agent restriction. No production conversion is provided.

## Per-org procedure

Run each step from the matching source checkout. Use the same locked Python
3.14 environment and daemon home throughout. Set `RUNTIME` to the registered
active runtime root, `ORG` to one authorized slug and `BACKUP_DIR` to a new
private directory outside the runtime. Use absolute paths without symlinks.
Repeat with a separate backup for each authorized org. Stop on any unexpected
result and follow the recovery instructions below.

### 1. Stop the daemon and all writers

```sh
scripts/daemon.sh stop --force
scripts/daemon.sh status
```

Require a successful stop and `not running` from status (exit 1). Confirm
the daemon PID and port files are absent. Preserve locks and exclude starts,
workers and other operators until verification finishes. A free lock alone
cannot exclude future starts. Resolve recovery data through an authorized
SQLite checkpoint procedure before copying. Never discard sidecars.

### 2. Back up the stopped, checkpointed database

```sh
DB="$RUNTIME/orgs/$ORG/happyranch.db"
BACKUP="$BACKUP_DIR/happyranch.db"
umask 077
mkdir -m 700 "$BACKUP_DIR" &&
  cp "$DB" "$BACKUP" &&
  cmp "$DB" "$BACKUP" &&
  shasum -a 256 "$DB" "$BACKUP"
```

Require a separate regular, single-link byte copy and matching digests.
Record both hashes and verify restoration on a separate copy. Keep the
original backup protected. Never copy a changing SQLite main file.

### 3. Inspect, apply once and verify while stopped

```sh
uv run --frozen --python 3.14 python scripts/migrate_workflow_authoring.py --runtime-root "$RUNTIME" --org "$ORG"
```

Require exit 0 and check the reported org. If the action is `verified`
with `changed=false`, storage is already installed. Skip apply. If the
action is `migration_required`, run the following command and require
`migrated` with `changed=true` and exit 0.

```sh
uv run --frozen --python 3.14 python scripts/migrate_workflow_authoring.py --runtime-root "$RUNTIME" --org "$ORG" --apply --confirm-cooperative-offline --backup "$BACKUP"
```

Inspect again. Require exit 0, the same org, `verified` and `changed=false`.
Reapplying to a verified org also returns this result without writing.

```sh
uv run --frozen --python 3.14 python scripts/migrate_workflow_authoring.py --runtime-root "$RUNTIME" --org "$ORG"
```

### 4. Restart after verification

Restart the daemon only after every org in the authorized window is verified.

```sh
scripts/daemon.sh start
scripts/daemon.sh status
```

Confirm the daemon is running and the org's Workflows tab loads with the
expected catalog. Escalate any startup or catalog discrepancy.

## Checks and recovery

The default immutable inspection creates no DB sidecars or org fence.
It checks path, lifecycle, checkpoint, org identity, layout, marker,
pending keys when present, integrity, foreign keys and complete compatible
history. Check and apply refuse before writing if any definition occupies
rowid -1 or if all rowids in a nonempty definitions table are negative.
In the latter case, successive
implicit inserts would eventually reach the reserved -1. An empty table or
a nonnegative maximum avoids the reserved -1 during implicit allocation if
-1 is free. This check gives no general allocation guarantee.

Apply checks the backup, acquires exclusive org access and rechecks under
BEGIN IMMEDIATE. It adds only the empty `workflow_seq_author_operations`,
`workflow_seq_author_versions` and `workflow_seq_retirements` tables,
the `workflow_seq_author_head` index and the authoring guard triggers.
The digest of existing sequential and ownership rows includes counts,
original rowids and any pending keys. It must match before commit and
after reopen. No existing row, audit record or other schema object changes.

On any failure keep the org stopped and preserve the DB, sidecars, lock
observations and backup. A precommit error rolls the transaction back.
After an interrupted commit, lost acknowledgment or failed reopen, use a
fresh read-only inspection before considering any further action. A verified
target needs no resend. An eligible unmigrated source still needs a separately
authorized decision to apply. Escalate any partial, damaged, inaccessible
or uncertain state. Never drop guards, downgrade code, delete lock files,
rewrite rows or restore automatically. Total removal of all companion
evidence can look like pre-authoring storage. Never serve a suspected copy.
