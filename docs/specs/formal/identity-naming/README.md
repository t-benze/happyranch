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
and send ID. Terminal states can stutter. The expected creation or reply
destination and send ID stay fixed. Direct and status responses independently
vary the send ID, destination and sequence, distinguishing absent fields from
explicit nulls. Invalid direct success enters Check. Conflicting status leaves
the action unknown. Accepting a committed label alone lets Check confirm a
reply with neither thread nor sequence. TLC 2.19 found that counterexample
at depth 4. With attribution restored, OneFinal, NoEarlySend and
NoFalseSettlement held across 632 distinct states. HTTP classification,
generation pinning, concrete ID and numeric parsing, recovery output and
actual storage effects need separate checks.

## Follow-up draft after an ambiguous final reply

Run the pinned recipe with module ReplyDraft and config reply.cfg. Two threads
can each replace a draft once, including retyping identical text. A click or
Enter can occur while a request is outstanding. The page claims the thread
and revision together. Navigation changes the view. Dispatch and receiver
arrival are separate, and either revision can finish first. A definite refusal
allows a fresh attempt. Unknown settlement marks the matching draft and its
saved copy as it releases the claim. Debounce saves the current draft.

NoRepeat observes arrivals before settlement and after uncertainty. Owned
checks pending claims against outstanding requests. Retained checks immediate
handover to saved uncertainty. MatchingClear compares the current revision
against a separate record of edits and successful submissions. Removing a
departing view's arrived claims in Navigate permits two arrivals for one
revision after a round trip. With claims preserved, TLC 2.19 explored 5,832
distinct states at depth 16. Reload requires settled requests and successful
saves. The model omits crashes, concurrent tabs, storage failure, file custody
and HTTP classification.
