# Cold naming upgrade

NamingUpgrade models the eligible cold compare, reservation, commit, reserved
failure, deferred boot and later reopen. The durable selector has one old or
new version, and a deferred boot may serve an existing v1 or v2 store. An
enhanced save advances the same owner's revision, audit and claim count only
on v2. An unchanged v2 compare publishes without a naming reservation.

The finite model abstracts successful distinct enhanced edits. It excludes
legacy writes, content, CAS races, SQL integrity, rowid preservation, error
classification, uncertain commit, native writer and process timing. These need
separate observations through the real installer and rename transaction. A held
state can stutter.

Run the [pinned TLC recipe](../task-lifecycle/README.md#run-tlc) with module
NamingUpgrade, config current.cfg and a fresh task-scratch metadir.

## Compatible CLI final submission

Run the same pinned recipe with module FinalDelivery and config final.cfg.
One action starts after initial comparison. Direct covers text, multipart
and existing references. Shared can refuse during upload. Ready starts at
Finalize and can retain custody on a failed second preflight. A busy final
response ends the attempt. An ambiguous final comparison or lost reply
allows only Ready status reconciliation against the original generation
and send ID. Terminal states can stutter. The model checks final request
count and settlement evidence. HTTP classification, generation pinning,
receipt contents and actual storage effects need direct checks.

## Follow-up draft after an ambiguous final reply

Run the pinned recipe with module ReplyDraft and config reply.cfg. Two threads
can each submit, replace a draft once and receive a late response. A pending
save writes the current revision. The lost set is an observer for the
invariants only. Reload reads successfully saved drafts. The model checks
retention and refusal of repeat submission after an observed ambiguous result.
It abstracts one outstanding final per thread, with no crash during dispatch,
storage failure, concurrent tabs, file custody, or HTTP behavior.
