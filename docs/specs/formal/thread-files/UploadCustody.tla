------------------------- MODULE UploadCustody -------------------------
EXTENDS Naturals, FiniteSets

CONSTANT Chunks, UnsafeWrite, UnsafeDelete, UnsafeRelease, UnsafeUnpin
VARIABLES phase, checked, verified, stored, file, intent, receipt,
          worker, pending, synced, pinned, referenced, uncertain,
          reserved, releases, attachments, authorized, fenced, crashes,
          deletedUnsafe, releasedUnsafe, cleanupIntent, returnStep

vars == <<phase, checked, verified, stored, file, intent, receipt,
          worker, pending, synced, pinned, referenced, uncertain,
          reserved, releases, attachments, authorized, fenced, crashes,
          deletedUnsafe, releasedUnsafe, cleanupIntent, returnStep>>
Terminal == {"failed", "cancelling", "cancelled", "expired"}

Init == /\ phase = "new"
        /\ checked = 0 /\ verified = {} /\ stored = {}
        /\ file = "absent" /\ intent = FALSE /\ receipt = FALSE
        /\ worker = FALSE /\ pending = 0 /\ synced = FALSE
        /\ pinned = FALSE /\ referenced = FALSE /\ uncertain = FALSE
        /\ reserved = FALSE /\ releases = 0 /\ attachments = 0
        /\ authorized = TRUE /\ fenced = TRUE /\ crashes = 0
        /\ deletedUnsafe = FALSE /\ releasedUnsafe = FALSE /\ cleanupIntent = FALSE
        /\ returnStep = "ready"

Begin == /\ fenced /\ authorized /\ phase = "new"
         /\ phase' = "checking" /\ reserved' = TRUE
         /\ UNCHANGED <<checked, verified, stored, file, intent, receipt,
                        worker, pending, synced, pinned, referenced, uncertain,
                        releases, attachments, authorized, fenced, crashes,
                        deletedUnsafe, releasedUnsafe, cleanupIntent, returnStep>>

Check == /\ fenced /\ authorized /\ phase = "checking" /\ checked < Chunks
         /\ checked' = checked + 1
         /\ UNCHANGED <<phase, verified, stored, file, intent, receipt,
                        worker, pending, synced, pinned, referenced, uncertain,
                        reserved, releases, attachments, authorized, fenced, crashes,
                        deletedUnsafe, releasedUnsafe, cleanupIntent, returnStep>>

CleanCommit == /\ fenced /\ authorized /\ phase = "checking" /\ checked = Chunks
               /\ phase' = "storing" /\ intent' = TRUE
               /\ UNCHANGED <<checked, verified, stored, file, receipt, worker,
                              pending, synced, pinned, referenced, uncertain,
                              reserved, releases, attachments, authorized, fenced,
                              crashes, deletedUnsafe, releasedUnsafe, cleanupIntent, returnStep>>

Create == /\ fenced /\ authorized /\ phase = "storing" /\ intent /\ file = "absent"
          /\ file' = "unreceipted"
          /\ UNCHANGED <<phase, checked, verified, stored, intent, receipt, worker,
                         pending, synced, pinned, referenced, uncertain, reserved,
                         releases, attachments, authorized, fenced, crashes,
                         deletedUnsafe, releasedUnsafe, cleanupIntent, returnStep>>

Receipt == /\ fenced /\ phase = "storing" /\ file = "unreceipted"
           /\ file' = "owned" /\ receipt' = TRUE
           /\ UNCHANGED <<phase, checked, verified, stored, intent, worker, pending,
                          synced, pinned, referenced, uncertain, reserved, releases,
                          attachments, authorized, fenced, crashes, deletedUnsafe, releasedUnsafe, cleanupIntent, returnStep>>

Verify == /\ fenced /\ authorized /\ phase = "storing" /\ file = "owned"
          /\ ~worker /\ Cardinality(stored) < Chunks
          /\ pending' = Cardinality(stored) + 1
          /\ verified' = verified \cup {Cardinality(stored) + 1} /\ worker' = TRUE
          /\ UNCHANGED <<phase, checked, stored, file, intent, receipt, synced,
                         pinned, referenced, uncertain, reserved, releases, attachments,
                         authorized, fenced, crashes, deletedUnsafe, releasedUnsafe, cleanupIntent, returnStep>>

Write == /\ fenced /\ worker /\ file = "owned"
         /\ phase \in {"storing", "cancelling", "expired"}
         /\ (pending \in verified \/ UnsafeWrite)
         /\ stored' = stored \cup {IF UnsafeWrite THEN Chunks + 1 ELSE pending}
         /\ worker' = FALSE
         /\ UNCHANGED <<phase, checked, verified, file, intent, receipt, pending,
                        synced, pinned, referenced, uncertain, reserved, releases,
                        attachments, authorized, fenced, crashes, deletedUnsafe, releasedUnsafe, cleanupIntent, returnStep>>

Finalize == /\ fenced /\ authorized /\ phase = "storing" /\ ~worker
            /\ Cardinality(stored) = Chunks /\ file = "owned" /\ ~uncertain
            /\ phase' = "finalizing" /\ worker' = TRUE
            /\ UNCHANGED <<checked, verified, stored, file, intent, receipt,
                           pending, synced, pinned, referenced, uncertain, reserved,
                           releases, attachments, authorized, fenced, crashes,
                           deletedUnsafe, releasedUnsafe, cleanupIntent, returnStep>>

Fsync == /\ fenced /\ worker /\ phase = "finalizing" /\ ~synced
         /\ synced' = TRUE
         /\ UNCHANGED <<phase, checked, verified, stored, file, intent, receipt,
                        worker, pending, pinned, referenced, uncertain, reserved,
                        releases, attachments, authorized, fenced, crashes,
                        deletedUnsafe, releasedUnsafe, cleanupIntent, returnStep>>

Rename == /\ fenced /\ worker /\ phase = "finalizing" /\ synced /\ file = "owned"
          /\ file' = "renamed"
          /\ UNCHANGED <<phase, checked, verified, stored, intent, receipt,
                         worker, pending, synced, pinned, referenced, uncertain,
                         reserved, releases, attachments, authorized, fenced, crashes,
                         deletedUnsafe, releasedUnsafe, cleanupIntent, returnStep>>

Ready == /\ fenced /\ authorized /\ phase = "finalizing"
         /\ file = "renamed" /\ synced /\ ~uncertain
         /\ phase' = "ready" /\ worker' = FALSE /\ attachments' = attachments + 1
         /\ UNCHANGED <<checked, verified, stored, file, intent, receipt, pending,
                        synced, pinned, referenced, uncertain, reserved, releases,
                        authorized, fenced, crashes, deletedUnsafe, releasedUnsafe, cleanupIntent, returnStep>>

Pin == /\ fenced /\ authorized /\ phase = "ready" /\ ~pinned /\ returnStep = "ready"
       /\ pinned' = TRUE
       /\ UNCHANGED <<phase, checked, verified, stored, file, intent, receipt,
                      worker, pending, synced, referenced, uncertain, reserved,
                      releases, attachments, authorized, fenced, crashes,
                      deletedUnsafe, releasedUnsafe, cleanupIntent, returnStep>>

(* P5 owns the move and compensation. ProveReturn abstracts no-follow stat,
   same inode/length/mtime/uid/mode/single-link and whole SHA when ctime changed.
   It runs outside writer custody; Unpin rechecks its frozen receipt in the CAS.
   Neither an ended session nor a previous process prevents compensation. *)
MoveForSend == /\ fenced /\ phase = "ready" /\ pinned /\ ~uncertain
               /\ returnStep = "ready" /\ returnStep' = "moved"
               /\ UNCHANGED <<phase, checked, verified, stored, file, intent, receipt,
                              worker, pending, synced, pinned, referenced, uncertain,
                              reserved, releases, attachments, authorized, fenced, crashes,
                              deletedUnsafe, releasedUnsafe, cleanupIntent>>

ReturnForUnpin == /\ fenced /\ phase = "ready" /\ pinned /\ ~uncertain
                 /\ returnStep = "moved" /\ returnStep' = "returned"
                 /\ UNCHANGED <<phase, checked, verified, stored, file, intent, receipt,
                                worker, pending, synced, pinned, referenced, uncertain,
                                reserved, releases, attachments, authorized, fenced, crashes,
                                deletedUnsafe, releasedUnsafe, cleanupIntent>>

ProveReturn == /\ fenced /\ phase = "ready" /\ pinned /\ ~uncertain /\ receipt
               /\ returnStep = "returned" /\ returnStep' = "proven"
               /\ UNCHANGED <<phase, checked, verified, stored, file, intent, receipt,
                              worker, pending, synced, pinned, referenced, uncertain,
                              reserved, releases, attachments, authorized, fenced, crashes,
                              deletedUnsafe, releasedUnsafe, cleanupIntent>>

Unpin == /\ fenced /\ phase = "ready" /\ pinned /\ ~uncertain /\ ~referenced
         /\ (returnStep \in {"ready", "proven"} \/ UnsafeUnpin)
         /\ pinned' = FALSE
         /\ returnStep' = IF returnStep = "proven" THEN "ready" ELSE returnStep
         /\ UNCHANGED <<phase, checked, verified, stored, file, intent, receipt,
                        worker, pending, synced, referenced, uncertain, reserved,
                        releases, attachments, authorized, fenced, crashes,
                        deletedUnsafe, releasedUnsafe, cleanupIntent>>

Bind == /\ fenced /\ authorized /\ phase = "ready" /\ pinned /\ ~uncertain
        /\ returnStep = "moved"
        /\ phase' = "bound" /\ referenced' = TRUE /\ pinned' = FALSE
        /\ UNCHANGED <<checked, verified, stored, file, intent, receipt, worker,
                       pending, synced, uncertain, reserved, releases, attachments,
                       authorized, fenced, crashes, deletedUnsafe, releasedUnsafe, cleanupIntent, returnStep>>

Cancel == /\ fenced /\ authorized /\ ~pinned
          /\ phase \in {"checking", "storing", "finalizing", "ready"}
          /\ cleanupIntent' = TRUE
          /\ phase' = "cancelling"
          /\ UNCHANGED <<checked, verified, stored, file, intent, receipt, worker,
                         pending, synced, pinned, referenced, uncertain, reserved,
                         releases, attachments, authorized, fenced, crashes,
                         deletedUnsafe, releasedUnsafe, returnStep>>

Expire == /\ fenced /\ ~pinned
          /\ phase \in {"checking", "storing", "finalizing", "ready"}
          /\ cleanupIntent' = TRUE
          /\ phase' = "expired"
          /\ UNCHANGED <<checked, verified, stored, file, intent, receipt, worker,
                         pending, synced, pinned, referenced, uncertain, reserved,
                         releases, attachments, authorized, fenced, crashes,
                         deletedUnsafe, releasedUnsafe, returnStep>>

Drain == /\ fenced /\ worker /\ phase \in (Terminal \cup {"held"})
         /\ worker' = FALSE
         /\ UNCHANGED <<phase, checked, verified, stored, file, intent, receipt,
                        pending, synced, pinned, referenced, uncertain, reserved,
                        releases, attachments, authorized, fenced, crashes,
                        deletedUnsafe, releasedUnsafe, cleanupIntent, returnStep>>

LoseIdentity == /\ fenced /\ file \in {"owned", "renamed"} /\ ~uncertain
                /\ uncertain' = TRUE /\ phase' = "held"
                /\ UNCHANGED <<checked, verified, stored, file, intent, receipt,
                               worker, pending, synced, pinned, referenced, reserved,
                               releases, attachments, authorized, fenced, crashes,
                               deletedUnsafe, releasedUnsafe, cleanupIntent, returnStep>>

Delete == /\ fenced /\ ~worker /\ ~pinned
          /\ (UnsafeDelete \/ (phase \in Terminal /\ ~referenced /\ ~uncertain /\ receipt))
          /\ file \in {"owned", "renamed", "unreceipted"}
          /\ file' = "absent"
          /\ deletedUnsafe' = (deletedUnsafe \/ referenced \/ uncertain \/ ~receipt)
          /\ UNCHANGED <<phase, checked, verified, stored, intent, receipt,
                         worker, pending, synced, pinned, referenced, uncertain,
                         reserved, releases, attachments, authorized, fenced, crashes,
                         releasedUnsafe, cleanupIntent, returnStep>>

Release == /\ fenced /\ ~worker /\ ~pinned /\ ~referenced /\ reserved
           /\ phase \in Terminal
           /\ (file = "absent" \/ UnsafeRelease)
           /\ releases' = releases + 1 /\ reserved' = FALSE
           /\ releasedUnsafe' = (releasedUnsafe \/ file # "absent")
           /\ phase' = IF phase = "cancelling" THEN "cancelled" ELSE phase
           /\ UNCHANGED <<checked, verified, stored, file, intent, receipt,
                          worker, pending, synced, pinned, referenced, uncertain,
                          attachments, authorized, fenced, crashes, deletedUnsafe, cleanupIntent, returnStep>>

Revoke == /\ authorized /\ authorized' = FALSE
          /\ UNCHANGED <<phase, checked, verified, stored, file, intent, receipt,
                         worker, pending, synced, pinned, referenced, uncertain,
                         reserved, releases, attachments, fenced, crashes,
                         deletedUnsafe, releasedUnsafe, cleanupIntent, returnStep>>

Crash == /\ fenced /\ crashes = 0 /\ phase # "new"
         /\ fenced' = FALSE /\ crashes' = 1
         /\ UNCHANGED <<phase, checked, verified, stored, file, intent, receipt,
                        worker, pending, synced, pinned, referenced, uncertain,
                        reserved, releases, attachments, authorized,
                        deletedUnsafe, releasedUnsafe, cleanupIntent, returnStep>>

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
                          releases, authorized, crashes, deletedUnsafe, releasedUnsafe, returnStep>>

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
                                   deletedUnsafe, releasedUnsafe, cleanupIntent, returnStep>>

ReconcileHeld == /\ fenced /\ phase = "held" /\ ~worker
                 /\ ~pinned /\ ~referenced
                 /\ ((receipt /\ file \in {"owned", "renamed"})
                     \/ (cleanupIntent /\ file = "absent"))
                 /\ phase' = "cancelling" /\ uncertain' = FALSE
                 /\ UNCHANGED <<checked, verified, stored, file, intent, receipt,
                                worker, pending, synced, pinned, referenced, reserved,
                                releases, attachments, authorized, fenced, crashes,
                                deletedUnsafe, releasedUnsafe, cleanupIntent, returnStep>>

Next == Begin \/ Check \/ CleanCommit \/ Create \/ Receipt \/ Verify \/ Write
        \/ Finalize \/ Fsync \/ Rename \/ Ready \/ Pin \/ Bind \/ Cancel \/ Expire
        \/ Drain \/ LoseIdentity \/ Delete \/ Release \/ Revoke \/ Crash \/ Recover
        \/ CleanupUncertain \/ ReconcileHeld
        \/ MoveForSend \/ ReturnForUnpin \/ ProveReturn \/ Unpin

Spec == Init /\ [][Next]_vars
NoUncheckedByteStored == stored \subseteq verified
NoBoundOrUncertainFileDeleted == ~deletedUnsafe
ReservationReleasedOnceAfterAbsence == releases <= 1 /\ ~releasedUnsafe
AtMostOneAttachment == attachments <= 1
BoundKeepsFile == referenced => file # "absent"
NoFileBeforeCleanCheck == file # "absent" => checked = Chunks
UnpinnedAtReady == phase = "ready" /\ ~pinned => returnStep = "ready"
BoundAtDestination == phase = "bound" => returnStep = "moved"
=============================================================================
