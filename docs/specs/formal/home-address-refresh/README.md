# Home address refresh

THR-387 / TASK-20339: one ready-to-ready Linux host operation, with one
interruption and a second compensation failure. `faults=2` bounds failures;
clearing a fault never clears a native producer, unit job, undo or cancelled
invite. Committed reply loss after a released slot admits fresh-authorized
reconciliation of the same terminal generation. Durable rollback with strict
OPEN admission completes recovery; a subsequent freshly authorized call starts
a new Capture through ordinary admission checks, outside this one-operation
model. There is no second forward generation in this model. No runtime
dependency or CI check is added.

| Model actions | Source owner and boundary |
|---|---|
| Capture, Close, Cancel | `HomeAddressRefresh._begin`, `_fence`, `_ack`, `_cancel`; D0-D2 journal, private closure and irreversible B10 cancellation |
| Stop, SettleUnit | `_quiesce`, `_unit_properties`, `_unit_settled`; D3 exact six-unit Job/process/quiescence observation, independently of client exit |
| StartNative, NativeWrite, Reap, NativeDone | `_renew`, `run_native`, the UFW `_SUPERVISOR`, `Custody.reap_group` and outer `hold_refresh`; D4/R7-W producer lifetime independent of backend death |
| RuleEffect | `_firewall`; D6 four effects: add the new TCP/UDP tuples, remove the old TCP/UDP tuples, retaining foreign rules |
| CreatePending, WritePending, RenameMember, SyncMember | `_publish_member`; D5/U exclusive temp, write/file fsync, rename, parent fsync. Eleven ordered member positions represent `MEMBERS`, including staging/served leaf and digest/activation records |
| StartNew, VerifyNew, Commit | `_restart`, `_verify`, `_phase`; D7-D9 loaded generation, fresh complete-set observation and protected terminal decision |
| Fault, FreshAuthorization, CancelRecovery, Recover | `run` recovery branch, `_rollback`, fresh public authorization and the retained original operation; cancellation/deadline/crash/reply uncertainty never authorizes forward replay |
| RestoreLeaf, reverse member writes, RestoreRules, StartOld, VerifyOld, RollbackCommit | `_discard_renewal_pending`, `_publish_member(new=False)`, `_firewall(undo=True)`, `_restart`, `_verify(old=True)`, durable `rolled_back`; U including failure of compensation itself |
| Reconcile, Open, Release, Reply, LostReply, Retry | terminal branches of `run`, `_fence(opening=True)`, `hold_refresh`, `_write_holder`, `original_settled`, `_holder_settled`, `_boot_id`, `_refresh_effect`, `_run_address_refresh`, `_observe_refresh_settlement`; D9-D10 commit determines retry target, durable original-holder proof precedes slot release |

Run the existing pinned [TLC recipe](../task-lifecycle/README.md#run-tlc), module
`HomeAddressRefresh`, in this directory with distinct task-scratch metadirs.
`current.cfg` must exit 0 with all ten invariants and both temporal properties.
`early-open.cfg` must exit 12 at `AdmissionImpliesCompleteVerifiedTerminal`;
`early-release.cfg` must exit 12 at `NoEffectAfterCustodyRelease`. These constants
exist only in the formal model. Actual commands, jar/runtime hashes, state counts
and counterexamples belong in the task evidence, not an inferred PASS here.

Liveness assumes usable original custody/files/CA/routes, eventual positive
reaping and exact job settlement, successful durable IO and fresh authorization,
and a caller who retries with enough of its ordinary recovery budget. Two faults
are a finite abstraction of faults eventually ceasing. Weak fairness applies to
progress, native writes/reaping and each unit's settlement; stage ordering makes
the continuously enabled progress choices finite. No strong fairness is assumed.
Without these conditions, closed refusal is safe but eventual reachability is
not promised. Initial authorization and all live rechecks are abstract admission
conditions, not proof of polkit or caller identity.

The previous ready generation remains verified/admissible between capture and
closure, before any mutation. Closure invalidates verification until a fresh
complete terminal decision. `leaf` abstracts the native key-first pair separately
from helper member copies. Each rule effect abstracts its own completed native
worker; its detailed durable intent/ack cuts belong to concrete owner tests.
The six Job values represent the fixed owned unit set, not arbitrary host jobs.
`SettleUnit` abstracts positive job/process quiescence. A concrete completed
failed unit with no remaining work may enter Stop; inactive/dead proof is still
required before restore. Failed baseline admission remains refused.
The separate refresh journal's `_write_record` is abstracted as an atomic durable
decision at Capture/Commit/RollbackCommit; faults before/after choose the retained
decision. Its own pending-byte and rename/fsync cuts require concrete tests.
The fence's marker, directory and admission-record publication are likewise
abstracted. `test_refresh_fence_cut_recovers_terminal_generation` cuts their
concrete writes; `test_refresh_fence_pending_second_failure_stays_closed` cuts
pending-name retirement again during recovery. The sole pending expectation
must survive until its durable replacement, including across a service-reader
restart; empty owned temps do not authorize admission. The B13 terminal boundary
is durable `rolled_back` plus strict OPEN admission without pending publication.
The next freshly authorized invocation starts a new operation with a new ID,
capture and undo; it does not replay the old operation. Nonterminal or terminal
rollback with admission not cleanly open only finishes recorded recovery.
Committed same-address reconciliation still never repeats effects. All require
positive original-holder settlement. The concrete fence table covers the three
open rename/fsync cuts and a failed fresh attempt rolling back again; these
successive operations are outside this model's single Capture.
Ordinary Disable/Enable and retained terminal-record recognition are also
outside that Capture. The mounted success row exercises their composition:
the new ready activation owns its issuer and fresh address selection; historical
terminal members grant no capture or issuer binding to it.
`authority`, `rate`, approved-device access and foreign rules are frozen inputs;
their preservation is a specification constraint, not proof of real trust/HTTP,
rate-window or UFW implementation. Concrete tests must verify those boundaries.

The model assumes original-owner settlement evidence is available to recovery.
It does not manufacture that evidence from a free flock, missing PID or killed
holder. Missing or corrupt required proof keeps the concrete helper sealed.
The concrete holder
binds running publication to the strictly parsed kernel boot ID. A different
positively read boot proves original process-tree death, even if the journal
advanced since running publication. Same-boot holder death, or missing,
unreadable or malformed boot evidence, stays closed; reboot is the supported
way out with a valid binding. `_holder_settled` shares this decision between
replacement, ordinary lifecycle refusal and read-only slot observation. It
settles no systemd job: `_quiesce` still proves exact-unit settlement before
restore/start. The synthetic-root boot rows cover nonterminal, committed and
rolled_back journals through real holder publication and fresh public recovery.
The model's positive original-settlement precondition and its killed-holder
assumption are unchanged; it has no holder-death or boot-ID transition. Reboot
proof is another concrete way to establish that precondition, not permission
to bypass Settled. No TLA/config change is made.
The holder
now durably writes running before fork and settled after positive descendant
reaping and exact unit settlement, binding that proof to the retained journal.
A replacement checks this evidence before fork; lost output can retain valid
proof, while active/unsafe/missing-required/stale proof refuses replacement.
The public slot's bounded read-only observer can consume this positive proof
after lost output, including after expiry/disconnect, and retire only the
finished worker's slot. It preserves uncertainty and requires a replacement
namespace with fresh authorization for recovery effects. The model abstracts
custody-record IO and this read-only observation; pending/rename/fsync cuts,
public adoption and fresh-authorized generation recovery require concrete
proofs. The mounted `test_refresh_public_generation_recovery` table composes
actual generation publication/rollback with the original holder, private
transport and new public authorization after producer exit, partial publication
or rollback, cancellation, disconnect, deadline and terminal/audit/reply loss.
Its lost-B10-reply row maps
CancelRecovery to `_cancel` selecting the existing B11 recovery owner only for
the retained cancellation intent. Synthetic native loaded state persists across
its test-side forks; this is not installed systemd or network acceptance.
Filesystem inode/mode/
digest validation, journal byte cuts, native containment, TLS, clock duration,
fresh address selection and installed/network/Mac availability are not proved by
this finite abstraction. TLC evidence never substitutes for the required real
harmless-process interruption tests or independent exact-head review/QA.

The closed exit table is a concrete multi-operation obligation outside the
single Capture. `test_refresh_journal_cut_recovers_final_decision` now includes
first/next journal and custody temps, direct Disable/Enable and IssueInvite,
no invite history and terminal closed/pending/missing admission.
`_refresh_pending` validates both fixed temps before retirement under custody;
lifecycle capture checks the existing strict fence before any native effect.
The no-intent settled holder with legacy fence absence needs no terminal journal.
Issuer inventory recognizes only the validated empty lone lock as no history.
`test_refresh_public_generation_recovery` also covers a never-issued invite
history and different-boot running custody; unknown or foreign files still refuse.
