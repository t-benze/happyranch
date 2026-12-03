# Main host action attempts

TASK-19975 models three bounded explicit attempts, one native send per intent,
terminal/deadline settlement, mutation/terminal epochs, retained partial cleanup
history and newer-read eligibility. This invitation model’s first intent abstracts Cancel or Recover;
subsequent intents abstract separate Recover clicks. Terminal completion never
proves key cleanup. Check again and document retirement issue no mutation.

Source mapping: Click is connection.callConnection and HostBridge.host_request;
Terminal/Deadline are the existing EnableTerminalObserver and Main callback;
Read/CheckAgain are useHostSnapshot and observeMainHost; Retire is the document
owner's partial-continuation retirement. Wrong-owner/serial traffic stutters in
this abstraction; native tests own the actual envelope/correlation checks.
Retire ends that document's pending attempt and permanently fences later reads,
clicks and terminal delivery; RetiredContextEmpty checks that old context.
ReplaceFailed is not enumerated by this invitation model; TASK-20157 keeps its existing lifecycle admission and budgets unchanged. Its read-only eligibility and native Cancel-first confirmation are exercised at the helper/GTK/Node boundaries. This model does not claim to verify replacement recognition or confirmation.

Renewal uses the same attempt/cutoff machinery but its named setup predicate is
covered by native/Node/component tests rather than this invitation model.

Use the pinned Java/TLC recipe in ../task-lifecycle/README.md from this directory,
with module MainHostActions and a distinct task-scratch metadir per config.
safe.cfg must exit 0 with all invariants. stale-read.cfg must expose
NewReadRequired; contextless.cfg must expose PartialProofRequired (exit 12).
TLC results belong in the task/PR evidence. This finite abstraction does not
prove Python/React refinement, real clock bounds, authorization freshness,
key invalidation, grants, network cleanup or live renewal/access.
Ticks collapse the cutoff and transport margin into one bounded attempt; native
tests own the exact invitation 120/122-second limits. Refresh is separate: its native owner retains the 480/482-second budget and address predicates. See the existing home-address-refresh model; this invitation model does not verify the Refresh UI. It adds no runtime dependency or CI gate.
