------------------------- MODULE UploadCustody -------------------------
EXTENDS Naturals, FiniteSets

CONSTANT Chunks, UnsafeWrite, UnsafeDelete, UnsafeRelease
VARIABLES phase, checked, verified, stored, file, intent, receipt,
          worker, pending, synced, pinned, referenced, uncertain,
          reserved, releases, attachments, authorized, fenced, crashes,
          deletedUnsafe, releasedUnsafe, cleanupIntent

vars == <<phase, checked, verified, stored, file, intent, receipt,
          worker, pending, synced, pinned, referenced, uncertain,
          reserved, releases, attachments, authorized, fenced, crashes,
          deletedUnsafe, releasedUnsafe, cleanupIntent>>
Terminal == {"failed", "cancelling", "cancelled", "expired"}

Init == /\ phase = "new"
        /\ checked = 0 /\ verified = {} /\ stored = {}
        /\ file = "absent" /\ intent = FALSE /\ receipt = FALSE
        /\ worker = FALSE /\ pending = 0 /\ synced = FALSE
        /\ pinned = FALSE /\ referenced = FALSE /\ uncertain = FALSE
        /\ reserved = FALSE /\ releases = 0 /\ attachments = 0
        /\ authorized = TRUE /\ fenced = TRUE /\ crashes = 0
        /\ deletedUnsafe = FALSE /\ releasedUnsafe = FALSE /\ cleanupIntent = FALSE

Begin == /\ fenced /\ authorized /\ phase = "new"
         /\ phase' = "checking" /\ reserved' = TRUE
         /\ UNCHANGED <<checked, verified, stored, file, intent, receipt,
                        worker, pending, synced, pinned, referenced, uncertain,
                        releases, attachments, authorized, fenced, crashes,
                        deletedUnsafe, releasedUnsafe, cleanupIntent>>

Check == /\ fenced /\ authorized /\ phase = "checking" /\ checked < Chunks
         /\ checked' = checked + 1
         /\ UNCHANGED <<phase, verified, stored, file, intent, receipt,
                        worker, pending, synced, pinned, referenced, uncertain,
                        reserved, releases, attachments, authorized, fenced, crashes,
                        deletedUnsafe, releasedUnsafe, cleanupIntent>>

CleanCommit == /\ fenced /\ authorized /\ phase = "checking" /\ checked = Chunks
               /\ phase' = "storing" /\ intent' = TRUE
               /\ UNCHANGED <<checked, verified, stored, file, receipt, worker,
                              pending, synced, pinned, referenced, uncertain,
                              reserved, releases, attachments, authorized, fenced,
                              crashes, deletedUnsafe, releasedUnsafe, cleanupIntent>>

Create == /\ fenced /\ authorized /\ phase = "storing" /\ intent /\ file = "absent"
          /\ file' = "unreceipted"
          /\ UNCHANGED <<phase, checked, verified, stored, intent, receipt, worker,
                         pending, synced, pinned, referenced, uncertain, reserved,
                         releases, attachments, authorized, fenced, crashes,
                         deletedUnsafe, releasedUnsafe, cleanupIntent>>

Receipt == /\ fenced /\ phase = "storing" /\ file = "unreceipted"
           /\ file' = "owned" /\ receipt' = TRUE
           /\ UNCHANGED <<phase, checked, verified, stored, intent, worker, pending,
                          synced, pinned, referenced, uncertain, reserved, releases,
                          attachments, authorized, fenced, crashes, deletedUnsafe, releasedUnsafe, cleanupIntent>>

Verify == /\ fenced /\ authorized /\ phase = "storing" /\ file = "owned"
          /\ ~worker /\ Cardinality(stored) < Chunks
          /\ pending' = Cardinality(stored) + 1
          /\ verified' = verified \cup {Cardinality(stored) + 1} /\ worker' = TRUE
          /\ UNCHANGED <<phase, checked, stored, file, intent, receipt, synced,
                         pinned, referenced, uncertain, reserved, releases, attachments,
                         authorized, fenced, crashes, deletedUnsafe, releasedUnsafe, cleanupIntent>>

Write == /\ fenced /\ worker /\ file = "owned"
         /\ phase \in {"storing", "cancelling", "expired"}
         /\ (pending \in verified \/ UnsafeWrite)
         /\ stored' = stored \cup {IF UnsafeWrite THEN Chunks + 1 ELSE pending}
         /\ worker' = FALSE
         /\ UNCHANGED <<phase, checked, verified, file, intent, receipt, pending,
                        synced, pinned, referenced, uncertain, reserved, releases,
                        attachments, authorized, fenced, crashes, deletedUnsafe, releasedUnsafe, cleanupIntent>>

Finalize == /\ fenced /\ authorized /\ phase = "storing" /\ ~worker
            /\ Cardinality(stored) = Chunks /\ file = "owned" /\ ~uncertain
            /\ phase' = "finalizing" /\ worker' = TRUE
            /\ UNCHANGED <<checked, verified, stored, file, intent, receipt,
                           pending, synced, pinned, referenced, uncertain, reserved,
                           releases, attachments, authorized, fenced, crashes,
                           deletedUnsafe, releasedUnsafe, cleanupIntent>>

Fsync == /\ fenced /\ worker /\ phase = "finalizing" /\ ~synced
         /\ synced' = TRUE
         /\ UNCHANGED <<phase, checked, verified, stored, file, intent, receipt,
                        worker, pending, pinned, referenced, uncertain, reserved,
                        releases, attachments, authorized, fenced, crashes,
                        deletedUnsafe, releasedUnsafe, cleanupIntent>>

Rename == /\ fenced /\ worker /\ phase = "finalizing" /\ synced /\ file = "owned"
          /\ file' = "renamed"
          /\ UNCHANGED <<phase, checked, verified, stored, intent, receipt,
                         worker, pending, synced, pinned, referenced, uncertain,
                         reserved, releases, attachments, authorized, fenced, crashes,
                         deletedUnsafe, releasedUnsafe, cleanupIntent>>

Ready == /\ fenced /\ authorized /\ phase = "finalizing"
         /\ file = "renamed" /\ synced /\ ~uncertain
         /\ phase' = "ready" /\ worker' = FALSE /\ attachments' = attachments + 1
         /\ UNCHANGED <<checked, verified, stored, file, intent, receipt, pending,
                        synced, pinned, referenced, uncertain, reserved, releases,
                        authorized, fenced, crashes, deletedUnsafe, releasedUnsafe, cleanupIntent>>

Pin == /\ fenced /\ authorized /\ phase = "ready" /\ ~pinned
       /\ pinned' = TRUE
       /\ UNCHANGED <<phase, checked, verified, stored, file, intent, receipt,
                      worker, pending, synced, referenced, uncertain, reserved,
                      releases, attachments, authorized, fenced, crashes,
                      deletedUnsafe, releasedUnsafe, cleanupIntent>>

Bind == /\ fenced /\ authorized /\ phase = "ready" /\ pinned /\ ~uncertain
        /\ phase' = "bound" /\ referenced' = TRUE /\ pinned' = FALSE
        /\ UNCHANGED <<checked, verified, stored, file, intent, receipt, worker,
                       pending, synced, uncertain, reserved, releases, attachments,
                       authorized, fenced, crashes, deletedUnsafe, releasedUnsafe, cleanupIntent>>

Cancel == /\ fenced /\ authorized /\ ~pinned
          /\ phase \in {"checking", "storing", "finalizing", "ready"}
          /\ cleanupIntent' = TRUE
          /\ phase' = "cancelling"
          /\ UNCHANGED <<checked, verified, stored, file, intent, receipt, worker,
                         pending, synced, pinned, referenced, uncertain, reserved,
                         releases, attachments, authorized, fenced, crashes,
                         deletedUnsafe, releasedUnsafe>>

Expire == /\ fenced /\ ~pinned
          /\ phase \in {"checking", "storing", "finalizing", "ready"}
          /\ cleanupIntent' = TRUE
          /\ phase' = "expired"
          /\ UNCHANGED <<checked, verified, stored, file, intent, receipt, worker,
                         pending, synced, pinned, referenced, uncertain, reserved,
                         releases, attachments, authorized, fenced, crashes,
                         deletedUnsafe, releasedUnsafe>>

Drain == /\ fenced /\ worker /\ phase \in (Terminal \cup {"held"})
         /\ worker' = FALSE
         /\ UNCHANGED <<phase, checked, verified, stored, file, intent, receipt,
                        pending, synced, pinned, referenced, uncertain, reserved,
                        releases, attachments, authorized, fenced, crashes,
                        deletedUnsafe, releasedUnsafe, cleanupIntent>>

LoseIdentity == /\ fenced /\ file \in {"owned", "renamed"} /\ ~uncertain
                /\ uncertain' = TRUE /\ phase' = "held"
                /\ UNCHANGED <<checked, verified, stored, file, intent, receipt,
                               worker, pending, synced, pinned, referenced, reserved,
                               releases, attachments, authorized, fenced, crashes,
                               deletedUnsafe, releasedUnsafe, cleanupIntent>>

Delete == /\ fenced /\ ~worker /\ ~pinned
          /\ (UnsafeDelete \/ (phase \in Terminal /\ ~referenced /\ ~uncertain /\ receipt))
          /\ file \in {"owned", "renamed", "unreceipted"}
          /\ file' = "absent"
          /\ deletedUnsafe' = (deletedUnsafe \/ referenced \/ uncertain \/ ~receipt)
          /\ UNCHANGED <<phase, checked, verified, stored, intent, receipt,
                         worker, pending, synced, pinned, referenced, uncertain,
                         reserved, releases, attachments, authorized, fenced, crashes,
                         releasedUnsafe, cleanupIntent>>

Release == /\ fenced /\ ~worker /\ ~pinned /\ ~referenced /\ reserved
           /\ phase \in Terminal
           /\ (file = "absent" \/ UnsafeRelease)
           /\ releases' = releases + 1 /\ reserved' = FALSE
           /\ releasedUnsafe' = (releasedUnsafe \/ file # "absent")
           /\ phase' = IF phase = "cancelling" THEN "cancelled" ELSE phase
           /\ UNCHANGED <<checked, verified, stored, file, intent, receipt,
                          worker, pending, synced, pinned, referenced, uncertain,
                          attachments, authorized, fenced, crashes, deletedUnsafe, cleanupIntent>>

Revoke == /\ authorized /\ authorized' = FALSE
          /\ UNCHANGED <<phase, checked, verified, stored, file, intent, receipt,
                         worker, pending, synced, pinned, referenced, uncertain,
                         reserved, releases, attachments, fenced, crashes,
                         deletedUnsafe, releasedUnsafe, cleanupIntent>>

Crash == /\ fenced /\ crashes = 0 /\ phase # "new"
         /\ fenced' = FALSE /\ crashes' = 1
         /\ UNCHANGED <<phase, checked, verified, stored, file, intent, receipt,
                        worker, pending, synced, pinned, referenced, uncertain,
                        reserved, releases, attachments, authorized,
                        deletedUnsafe, releasedUnsafe, cleanupIntent>>

Recover == /\ ~fenced
           /\ fenced' = TRUE /\ worker' = FALSE
           /\ cleanupIntent' = (cleanupIntent \/ (phase \in {"checking", "storing", "finalizing"}
                                    /\ ~pinned /\ ~referenced /\ file # "unreceipted"
                                    /\ ~(phase = "finalizing" /\ file = "renamed" /\ synced /\ receipt /\ ~uncertain)))
           /\ LET recoverReady == ~pinned /\ ~referenced
                                   /\ phase = "finalizing" /\ file = "renamed"
                                   /\ synced /\ receipt /\ ~uncertain
              IN /\ phase' = CASE pinned -> phase
                               [] referenced -> "bound"
                               [] uncertain \/ file = "unreceipted" -> "held"
                               [] recoverReady -> "ready"
                               [] phase \in {"checking", "storing", "finalizing"} -> "failed"
                               [] OTHER -> phase
                 /\ attachments' = IF recoverReady THEN attachments + 1 ELSE attachments
           /\ UNCHANGED <<checked, verified, stored, file, intent, receipt,
                          pending, synced, pinned, referenced, uncertain, reserved,
                          releases, authorized, crashes, deletedUnsafe, releasedUnsafe>>

(* A subsequent positive full predicate can resolve a held staging inode.
   A durable cleanup intent also permits held absence settlement after a
   failed sync/close; an unmarked missing inode remains held.
   This observation is not inferred from age, PID, a name or restored storage.
   The finite model abstracts manifest/tail hashing and the concrete evidence. *)
CleanupUncertain == /\ fenced /\ phase \in Terminal /\ cleanupIntent
                    /\ file = "absent" /\ reserved /\ ~worker
                    /\ phase' = "held" /\ uncertain' = TRUE
                    /\ UNCHANGED <<checked, verified, stored, file, intent, receipt,
                                   worker, pending, synced, pinned, referenced, reserved,
                                   releases, attachments, authorized, fenced, crashes,
                                   deletedUnsafe, releasedUnsafe, cleanupIntent>>

ReconcileHeld == /\ fenced /\ phase = "held" /\ ~worker
                 /\ ~pinned /\ ~referenced
                 /\ ((receipt /\ file \in {"owned", "renamed"})
                     \/ (cleanupIntent /\ file = "absent"))
                 /\ phase' = "cancelling" /\ uncertain' = FALSE
                 /\ UNCHANGED <<checked, verified, stored, file, intent, receipt,
                                worker, pending, synced, pinned, referenced, reserved,
                                releases, attachments, authorized, fenced, crashes,
                                deletedUnsafe, releasedUnsafe, cleanupIntent>>

Next == Begin \/ Check \/ CleanCommit \/ Create \/ Receipt \/ Verify \/ Write
        \/ Finalize \/ Fsync \/ Rename \/ Ready \/ Pin \/ Bind \/ Cancel \/ Expire
        \/ Drain \/ LoseIdentity \/ Delete \/ Release \/ Revoke \/ Crash \/ Recover
        \/ CleanupUncertain \/ ReconcileHeld

Spec == Init /\ [][Next]_vars
NoUncheckedByteStored == stored \subseteq verified
NoBoundOrUncertainFileDeleted == ~deletedUnsafe
ReservationReleasedOnceAfterAbsence == releases <= 1 /\ ~releasedUnsafe
AtMostOneAttachment == attachments <= 1
BoundKeepsFile == referenced => file # "absent"
NoFileBeforeCleanCheck == file # "absent" => checked = Chunks
=============================================================================
