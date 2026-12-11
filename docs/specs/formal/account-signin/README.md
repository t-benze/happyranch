# Linux account lifecycle

Required by THR-386 seq28 for P23's explicit Retry and rotation lifecycle.
The finite model covers an issued refresh, save success/failure, ambiguous
output, definite 503, cancellation, late exchange and sign-out. Sign-out seals
admission, drains an issued refresh, then bumps the shared epoch and deletes
tuple/key. The winning access token is selected after the drain. An old exchange
cannot republish after that boundary; refresh save/readback precedes release.

Mapping: `Account._refresh` owns IssueRefresh and result transitions;
`Account.sign_out` owns RequestSignout/FinishSignout; `_current`, `cancel` and
`_exchange` own exchange generation fencing. `stored=0` abstracts positively
confirmed deletion; failed OS deletion is reported as uncertain by production
and is outside this confirmed-deletion invariant. Models do not prove HTTP,
Ed25519, libsecret, GTK or process behavior; C01-C13 observe those boundaries.
Each new sign-in represents a new server family, so the model's generation1
resets its family-local issued history. No network/Host authority is modeled.

Run the repository's pinned TLC 2.19 recipe in the task-lifecycle README with
this directory, module `AccountSignin`, config `account-signin.cfg`, and fresh
task scratch. Author evidence (TLC 2.19 / pinned v1.7.4 jar, Java 21.0.13.1):
exit 0, 1,084 generated / 351 distinct states, depth 13. Removing all exchange
publication guards yields an invariant counterexample; byte-exact restoration
returns exit 0. This is not a required CI check or a behavioral PASS.
