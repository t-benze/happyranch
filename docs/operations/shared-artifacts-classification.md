# Activate the legacy Shared Artifacts policy

THR-417 replaces the offline importer and reviewed classification runbook.
The [contract](../agent-guides/contracts/shared-artifacts.md#legacy-policy-activation-thr-417-amendment)
owns the exact evidence predicate and refusal codes. This is source documentation,
not permission to activate, deploy, restart or switch a live organization to enforce.

The Founder uses the existing online bearer authority. Agent/session claims are
refused. The shared bearer and same OS identity do not prove exclusive human
presence; do not use ambient credentials to self-authorize as Founder.

```sh
happyranch artifacts activate-legacy-policy --org ORG --dry-run
happyranch artifacts activate-legacy-policy --org ORG
```

Dry-run reports the prospective activation time, +180-day deadline, legacy row
count/bytes and every evidence failure. It commits nothing. Apply recomputes the
predicate under the same writer fence as conversion; an earlier dry-run result
is not an applying token. Failed conditions refuse the whole act. Successful
activation records immutable evidence and audit, sets source verification and
preview acceptance citing the activation ID, and gives every unclassified row
one fixed activation +180-day deadline without inventing ownership. Repeat
invocation returns the same activation record and does not renew anything.

The first complete preview must be at least seven elapsed days old. At least
seven qualifying complete preview receipts from seven distinct daily windows
must exist since rollout start; no receipt since then may have incomplete
reference scope. Other incomplete passes are reported and allowed. The latest
finished receipt must be complete within the last 48 hours. Exact Q3 reader
exclusion holds remain protected and are counted as complete evidence. This
Founder acceptance, citing persisted evidence, is the independent verification
required by the THR-417 amendment; it never replaces per-file fresh-negative proof.

Activation leaves `shared_artifacts.cleanup_mode` unchanged. Enforce remains a
separate Founder-reserved operation under the supported config workflow. Never
edit host config from an agent session. Returning to preview/off stops new
destructive decisions; issued intents retain their existing journal custody.

All legacy bytes count toward the 5,000,000,000-byte quota from discovery.
Activation frees no bytes. New uploads keep their 90-day default. Legacy files
first discovered later receive discovery +180 days, persisted once. List/get
show expiry, recovery explanation and explicit renew/download commands; viewing
or downloading never renews. Early renew cannot shorten the grace deadline and
may require the existing reference grant with continuing use and a reason.

At expiry, live or indeterminate references hold. Otherwise recovery lasts seven
full days from the actual unavailable transition. Deletion then still requires
fresh absent references and exact byte identity under the existing final fence.
Running/queued task dependencies, open-thread links and active custom-skill
sources retain their protections. Historical review tables/triggers and the
inventory-review column remain for compatibility, with no importer consumer.
