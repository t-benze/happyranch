# Linux account lifecycle

Required by THR-386 seq28 for P23's explicit Retry and rotation lifecycle.
The finite model covers an issued refresh, save success/failure, ambiguous
output, definite 503, cancellation, late exchange, close/reopen and sign-out.
Sign-out seals
admission, drains an issued refresh, then bumps the shared epoch and deletes
tuple/key. The winning access token is selected after the drain. An old exchange
cannot republish after that boundary; refresh save/readback precedes release.
IssueRefresh first confirms key-only custody before presenting the one-use token.
An unconfirmed custody write issues no refresh; a definite nonconsumption 503
may save the predecessor again. Close seals admission/publication immediately, drains issued rotation
custody, then advances the epoch and joins workers before shutdown completes.
Reopen loads only the saved successor or the retained key without a session;
`NoStoredReplay` checks that completed rotation/close never retains spent custody.

Expired-access sign-out also confirms key-only custody before its single
rotation (`IssueSignoutRefresh`), then uses the successor only for logout.
`SignoutSuccessor`/`SignoutAmbiguous`/`Signout503` settle that rotation without
persisting the predecessor again. `UncertainSignout` models a subsequent
provider outage preventing final key deletion: the key remains, while stored
session custody is already absent. Unconfirmed prerequisite custody is a
non-issuing stutter. `NoStoredReplay` now checks every transition, including
sign-out's issued and completed rotation states.

Mapping: `Account._refresh` owns IssueRefresh and result transitions;
`Account.sign_out` owns RequestSignout, IssueSignoutRefresh, sign-out result
transitions, UncertainSignout and FinishSignout; `_current`, `cancel` and
`_exchange` own exchange generation fencing. `request_close`/`close` own
RequestClose/FinishClose, and
`restore` owns Reopen. The GTK main loop reads an immutable projection and sends
nonblocking control intent; the final worker join runs after that loop exits.
The model abstracts those scheduling mechanics. `stored=0` abstracts positively
confirmed absence of the session, including confirmed key-only custody.
`signedOut` denotes confirmed tuple/key deletion for `NoResurrection`;
UncertainSignout keeps the key and does not claim that confirmation. Other
failed OS deletions remain outside this confirmed-deletion invariant. Models do
not prove HTTP, Ed25519, libsecret, GTK or process behavior; C01-C13 observe those boundaries.
Each new sign-in represents a new server family, so the model's generation1
resets its family-local issued history. No network/Host authority is modeled.

Run the repository's pinned TLC 2.19 recipe in the task-lifecycle README with
this directory, module `AccountSignin`, config `account-signin.cfg`, and fresh
task scratch. Author evidence (TLC 2.19 / pinned v1.7.4 jar, Java 21.0.13.1):
historical pre-close model exit 0, 1,084 generated / 351 distinct states, depth 13.
Removing all exchange
publication guards yields an invariant counterexample; byte-exact restoration
returns exit 0. This is not a required CI check or a behavioral PASS.

Close/reopen extension, 2026-12-11: the same pinned TLC/Java command exits 0,
2,061 generated / 700 distinct states, depth 16, queue empty, including
`NoStoredReplay` and `ClosedAdmission`. This remains finite design evidence;
C06/C08/C10/C12 observe the implemented custody and GTK boundaries.

Expired-access sign-out extension, 2026-12-12: pinned TLC2.19/Java21.0.13.1
exits 0, 2,693 generated / 918 distinct states, depth 16, queue empty. This adds
sign-out-owned rotation and later uncertain deletion/reopen to the finite
design evidence; the extended C11 keeper observes the implemented boundary.
