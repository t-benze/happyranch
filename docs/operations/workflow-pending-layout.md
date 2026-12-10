DO NOT RUN: broken on all real org DBs (dropped retired tables); pending deletion decision

# Workflow pending layout — offline operator procedure

Source delivery only. The Founder separately authorizes backup, stop, migration
and restart for a named org and maintenance window. Agents implementing this
script use private synthetic copies only. Startup never calls the script.

The marker stays `2`. The classic and pending layouts are distinguished by their
complete exact shapes. This migration adds the key-only WITHOUT ROWID pending
table, two triggers and seventeen indexes; no existing table definition or row is
changed. The eighth index, `workflow_seq_live_children`, is a partial native
`tasks(parent_task_id,created_at)` index excluding completed, failed, cancelled
and superseded tasks. It belongs only to this complete pending shape and this
offline migration; generic Database/startup never adds it to an existing org.
Live workflow carriers can be stepped over, finished native tasks cannot.
The ninth index, `workflow_seq_source_session_results` on native
`task_results(task_id,agent,session_id)`, preserves the exact current-session
result predicate without scanning prior source sessions. It follows the same
fresh-only/offline-only installation and rollback rules.
The tenth index, `workflow_seq_runs_last_event` on `workflow_seq_runs(last_event_id)`,
keeps SQLite from scanning finished runs when an event INSERT resolves the run's
deferred foreign key. The eleventh index, `workflow_seq_visits_predecessor` on
`workflow_seq_visits(predecessor_event_id)`, also bounds the event lookup from
visits when the admission writer defers foreign keys. Both foreign keys and
their validation remain unchanged.
The twelfth index, `workflow_seq_headroom_runs` on `workflow_seq_runs(engine_version)`
for Running and Held rows, supports the cancellation headroom reader's rowid
keyset order. It excludes finished history without changing the org-wide
reservation or any row validation.
Five task-leading indexes cover `workflow_seq_controls(actor_task_id)`,
`workflow_seq_outbox(task_id)`, `workflow_seq_evidence(task_id)`,
`workflow_seq_outputs(task_id)` and
`workflow_seq_consumption_receipts(initiator_task_id)`. They keep native task
INSERTs from scanning finished workflow history while admission defers foreign
keys. The original foreign keys and all validation still run.
There is no intermediate pending shape to recognize. Migration preserves every
existing row, engine-1/retained behavior, settings, roles, run cap and budget.
After explicit migration, an engine-2-only org with no retained operational rows
uses the run-owned replay, bounded notification custody and per-run history
allowance described in the [workflow contract](../agent-guides/contracts/reusable-workflows.md#pr2-per-run-history-allowance).
Compatibility rows keep the original reading. The org-wide cancellation
reservation and shared native-journal limits still apply. This storage procedure
never runs automatically when an existing org starts or loads.

1. Prepare a verified backup using the SQLite backup/checkpoint steps in the
   [operator checklist](sequential-coding-cutover.md#happyranch-operator-checklist-separate-operating-authority-required)
   for the explicit org. Retain the binary version, backup digest and original
   database/sidecars; do not copy a changing main DB without its recovery data.
2. Stop the daemon using the maintained stop procedure for its configured home
   and confirm stopped status and lock release. Exclude every other daemon,
   automatic start and writer for the entire window. This is cooperative
   exclusion, not same-user isolation. Do not remove lock or lifecycle files
   to make a check pass. Resolve any nonempty WAL/rollback journal through the
   normal SQLite backup/checkpoint procedure before retrying.
3. From the candidate checkout with locked Python 3.14 dependencies, check the
   explicit absolute runtime and org (replace the example values):

   ```bash
   uv run --frozen --python 3.14 python scripts/migrate_workflow_pending_layout.py --runtime-root /absolute/runtime --org example
   ```

   Set `HAPPYRANCH_DAEMON_HOME` to the actual configured daemon home when it is
   nondefault. Its existing `runtimes.yaml` must register that runtime. A held
   or unsafe daemon lock, any remaining serving PID/port, path alias/symlink,
   nonempty recovery sidecar, unknown/partial layout or foreign-key defect
   refuses. Default check opens immutable read-only and creates no DB sidecars,
   checkpoints, lock files or schema objects. `migration_required` is a
   successful check of the classic layout; it has not migrated anything.
4. During the same stopped window, apply explicitly:

   ```bash
   uv run --frozen --python 3.14 python scripts/migrate_workflow_pending_layout.py --runtime-root /absolute/runtime --org example --apply --confirm-cooperative-offline
   ```

   Apply takes the maintained cooperative exclusive org fence and one SQLite
   transaction: exact classic recognition, literal object creation, backfill
   from inbox minus consumption, both composite-key differences empty (therefore
   exact per source), foreign-key check, exact pending recognition, commit.
   Any exception or interruption before commit rolls back the entire suffix
   and its rows. Equal counts alone never satisfy verification. Retained or
   engine-1 rows stay intact; migration is storage recognition, not permission
   to accept unsupported historical business data.
5. Run the check again. Expect `layout: pending`, `action: verified`,
   `changed: false`. Applying again also verifies and writes nothing. Retain
   the command, result, binary SHA and backup identity. A failed command is
   not a migration receipt: inspect the exact layout with the check before
   deliberately retrying. Never drop a partial object or edit keys as recovery.
6. Start only the accepted binary that recognizes the pending layout, using
   the normal operator start procedure; verify ordinary org load/status. This
   document grants no permission to start or stop the live host.

Backout requires a reader that recognizes the pending shape. The pre-PR2 main
reader at `cd835cad5cf1e1ac5473800b7104f9142df4b21d` refuses a migrated synthetic
copy with `workflow_seq_complete_layout_mismatch`; it does not ignore the new
objects. A marker of `2` does not make that binary compatible. Do not remove
triggers/table/indexes or restore an old backup over newer admitted history.
Restoring a pre-migration backup is a separate operator decision requiring the
entire stopped-state procedure and proof that later work will not be lost.
