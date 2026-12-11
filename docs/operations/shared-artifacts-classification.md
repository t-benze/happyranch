# Shared Artifacts automatic cleanup

## Automatic cleanup (THR-417 seq13–17 amendment)

`shared_artifacts.automatic_cleanup` is the sole org control: a strict boolean,
default **true** when absent for new and existing orgs. The retired
`shared_artifacts.cleanup_mode` key is accepted and ignored. Settings writes and
hand edits take effect on the next evaluation without restart. The old manual
activation CLI/route is removed. The existing org-bearer boundary is unchanged.

First effective ON atomically records immutable activation actor/time/count/bytes
and converts unclassified legacy generations to active, unowned `legacy_grace`:
one fixed expiry at first ON +180 elapsed days. Old mtimes do not shorten it.
View/download/restart and toggles before expiry never reset it. Discovery after
activation gets discovery +180 days. New uploads retain90 days. First default
ON audits actor `system`, source `default_on`; explicit settings ON uses the
settings actor. A first explicit OFF defers activation entirely.

ON initially runs preview. Automatic one-time safety acceptance requires seven
elapsed days from first ON, at least seven complete preview receipts at/after
first ON on seven distinct daily windows/days, latest finished receipt complete
within48h, and no receipt in that interval with incomplete reference scope.
Other incomplete receipts are counted/reported. Invalid evidence or inspection
budget exhaustion refuses acceptance. Exact Q3 reader-exclusion holds count as
complete but remain protected. The system latches source verification and preview
acceptance once, with the cited evidence in an audit row. Later toggles never
restart this wait. All three enforce entry points retain `rollout_refusal` and
fresh per-file negative reference proof; no operator acceptance remains.

OFF means effective `off`: no automatic expiry, recovery transition or unlink.
Quota, download, explicit renewal and restore continue. Recoverable files whose
old deadline passed can still be explicitly restored while OFF if their exact
bytes survive. Notices say automatic cleanup is off instead of promising deletion
on a date. Persisted grant dates stay visible as metadata. Each destructive action
rechecks the effective toggle under the writer fence, including immediately before
unlink. Existing uncertain delete intents retain custody.

OFF→ON rebases overdue active/provisional expiries to re-enable +7 days and
recoverable purge eligibility earlier than re-enable +7 days to that time. Active
files then receive their normal full seven-day recovery from actual expiry.
The transition and rebase are one database transaction, audited with counts.
Matching-byte issued delete intents invalidated by rebase are aborted; uncertain
intents remain held. The original immutable activation time is retained; this
explicit resume rule can extend an overdue generation's stored deadline.

API/CLI changes audit `config:shared_artifacts`, actor, old/new Boolean values,
source `settings` and rebase counts. The next evaluator detects hand edits and
audits source `config_file`, actor `system`. API/CLI writes persist in the org database alongside the lifecycle transition
and audit, atomically. They do not rewrite YAML. An observed file-value marker
allows a later hand edit (including adding/removing the key) to replace the
saved preference on the next evaluation; unrelated file edits do not reset it.
An unchanged file never overwrites an API/CLI preference on restart.
New additive cleanup-state storage leaves every existing exact-checked table
layout intact; previous installers only inspect their known table dictionary.

`GET /settings` and `PUT /settings/org` expose `org.shared_artifacts`:

```json
{
  "automatic_cleanup": true,
  "effective_status": "on_waiting_for_safety_checks",
  "visibility": {"available": true, "reason": null},
  "safety_checks": {
    "complete_preview_windows": 0,
    "required_preview_windows": 7,
    "refusal_reason": "preview_seven_days_required"
  },
  "first_effective_on_at": "2026-12-11T09:00:00+00:00",
  "legacy_file_count": 7523,
  "legacy_bytes": 123456,
  "legacy_deadline": "2027-06-09T09:00:00+00:00",
  "legacy_deadline_projected": false,
  "earliest_possible_permanent_deletion_at": "2027-06-16T09:00:00+00:00"
}
```

Effective status is exactly `off`, `on_waiting_for_safety_checks` or `active`.
Dates are UTC ISO instants. Before first ON the time is null and legacy deadline
is projected as now +180 days. Legacy count/bytes cover unclassified and remaining
legacy-grace generations. Earliest permanent deletion is a lower bound across
current generations and safety/recovery waits, not a deletion promise: references,
notices, additional incomplete windows and scheduler timing can delay it. It is
null while OFF or when no current generation can be deleted. The original legacy
policy deadline remains first ON +180 days even when resume extends a generation.

If artifact inventory is unavailable, Settings and OFF remain usable. The artifact
block reports `visibility.available=false` with a reason and null counts/deletion
time; ON waits for safety checks. See the [contract](../agent-guides/contracts/shared-artifacts.md#automatic-cleanup-thr-417-seq1317-amendment)
for uncertainty, deferred first activation and provisional resume-grace details.

Write `{"shared_artifacts":{"automatic_cleanup":false}}` to `PUT /settings/org`.
The org CLI has no prior generic settings wrapper; `happyranch orgs config ORG`
reads this API and `--automatic-cleanup on|off` writes the same Boolean. It adds no
second operator control. Web Settings → Organization → Storage is a later leg.
Source delivery never authorizes live config changes, activation, deploy or restart.
