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
