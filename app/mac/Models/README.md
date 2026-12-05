# Attachment Save lifecycle model

The TASK-20607 file boundary permits app/mac and excludes docs/specs/formal;
this model therefore lives here instead of the general coding-practice location.
It models direct native cancellation wakeup, folder release, no new GET after
close, a publishing winner completing reconciliation, and bounded retry admission.
Two reads stand for a multi-slice Save. Weak fairness assumes native work that
is enabled eventually executes. It does not assume any main run-loop callback.

It does not model OS calls, checksums, filesystem identity, memory or real time;
those require the native tests and qualification. TLC is NOT RUN in the Linux
P3-A authoring session. Review must assess the model and actual Swift together;
this text is not model-check evidence or Mac acceptance.
