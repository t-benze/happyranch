------------------------- MODULE UploadCustody -------------------------
EXTENDS Naturals, FiniteSets

CONSTANT Chunks, UnsafeWrite, UnsafeDelete, UnsafeRelease
VARIABLES phase, checked, verified, stored, file, intent, receipt,
          worker, pending, synced, pinned, referenced, uncertain,
          reserved, releases, attachments, authorized, fenced, crashes,
          deletedUnsafe, releasedUnsafe

vars == <<phase, checked, verified, stored, file, intent, receipt,
          worker, pending, synced, pinned, referenced, uncertain,
          reserved, releases, attachments, authorized, fenced, crashes,
          deletedUnsafe, releasedUnsafe>>
Terminal == {"failed", "cancelling", "cancelled", "expired"}

Init == /\ phase = "new"
        /\ checked = 0 /\ verified = {} /\ stored = {}
        /\ file = "absent" /\ intent = FALSE /\ receipt = FALSE
        /\ worker = FALSE /\ pending = 0 /\ synced = FALSE
        /\ pinned = FALSE /\ referenced = FALSE /\ uncertain = FALSE
        /\ reserved = FALSE /\ releases = 0 /\ attachments = 0
        /\ authorized = TRUE /\ fenced = TRUE /\ crashes = 0
        /\ deletedUnsafe = FALSE /\ releasedUnsafe = FALSE

Begin == /\ fenced /\ authorized /\ phase = "new"
         /\ phase' = "checking" /\ reserved' = TRUE
         /\ UNCHANGED <<checked, verified, stored, file, intent, receipt,
                        worker, pending, synced, pinned, referenced, uncertain,
                        releases, attachments, authorized, fenced, crashes,
                        deletedUnsafe, releasedUnsafe>>

Check == /\ fenced /\ authorized /\ phase = "checking" /\ checked < Chunks
         /\ checked' = checked + 1
         /\ UNCHANGED <<phase, verified, stored, file, intent, receipt,
                        worker, pending, synced, pinned, referenced, uncertain,
                        reserved, releases, attachments, authorized, fenced, crashes,
                        deletedUnsafe, releasedUnsafe>>

CleanCommit == /\ fenced /\ authorized /\ phase = "checking" /\ checked = Chunks
               /\ phase' = "storing" /\ intent' = TRUE
               /\ UNCHANGED <<checked, verified, stored, file, receipt, worker,
                              pending, synced, pinned, referenced, uncertain,
                              reserved, releases, attachments, authorized, fenced,
                              crashes, deletedUnsafe, releasedUnsafe>>

Create == /\ fenced /\ authorized /\ phase = "storing" /\ intent /\ file = "absent"
          /\ file' = "unreceipted"
          /\ UNCHANGED <<phase, checked, verified, stored, intent, receipt, worker,
                         pending, synced, pinned, referenced, uncertain, reserved,
                         releases, attachments, authorized, fenced, crashes,
                         deletedUnsafe, releasedUnsafe>>

Receipt == /\ fenced /\ phase = "storing" /\ file = "unreceipted"
           /\ file' = "owned" /\ receipt' = TRUE
           /\ UNCHANGED <<phase, checked, verified, stored, intent, worker, pending,
                          synced, pinned, referenced, uncertain, reserved, releases,
                          attachments, authorized, fenced, crashes, deletedUnsafe, releasedUnsafe>>

Verify == /\ fenced /\ authorized /\ phase = "storing" /\ file = "owned"
          /\ ~worker /\ Cardinality(stored) < Chunks
          /\ pending' = Cardinality(stored) + 1
          /\ verified' = verified \cup {Cardinality(stored) + 1} /\ worker' = TRUE
          /\ UNCHANGED <<phase, checked, stored, file, intent, receipt, synced,
                         pinned, referenced, uncertain, reserved, releases, attachments,
                         authorized, fenced, crashes, deletedUnsafe, releasedUnsafe>>

Write == /\ fenced /\ worker /\ file = "owned"
         /\ phase \in {"storing", "cancelling", "expired"}
         /\ (pending \in verified \/ UnsafeWrite)
         /\ stored' = stored \cup {IF UnsafeWrite THEN Chunks + 1 ELSE pending}
         /\ worker' = FALSE
         /\ UNCHANGED <<phase, checked, verified, file, intent, receipt, pending,
                        synced, pinned, referenced, uncertain, reserved, releases,
                        attachments, authorized, fenced, crashes, deletedUnsafe, releasedUnsafe>>

Finalize == /\ fenced /\ authorized /\ phase = "storing" /\ ~worker
            /\ Cardinality(stored) = Chunks /\ file = "owned" /\ ~uncertain
            /\ phase' = "finalizing" /\ worker' = TRUE
            /\ UNCHANGED <<checked, verified, stored, file, intent, receipt,
                           pending, synced, pinned, referenced, uncertain, reserved,
                           releases, attachments, authorized, fenced, crashes,
                           deletedUnsafe, releasedUnsafe>>

Fsync == /\ fenced /\ worker /\ phase = "finalizing" /\ ~synced
         /\ synced' = TRUE
         /\ UNCHANGED <<phase, checked, verified, stored, file, intent, receipt,
                        worker, pending, pinned, referenced, uncertain, reserved,
                        releases, attachments, authorized, fenced, crashes,
                        deletedUnsafe, releasedUnsafe>>

Rename == /\ fenced /\ worker /\ phase = "finalizing" /\ synced /\ file = "owned"
          /\ file' = "renamed"
          /\ UNCHANGED <<phase, checked, verified, stored, intent, receipt,
                         worker, pending, synced, pinned, referenced, uncertain,
                         reserved, releases, attachments, authorized, fenced, crashes,
                         deletedUnsafe, releasedUnsafe>>

Ready == /\ fenced /\ authorized /\ phase = "finalizing"
         /\ file = "renamed" /\ synced /\ ~uncertain
         /\ phase' = "ready" /\ worker' = FALSE /\ attachments' = attachments + 1
         /\ UNCHANGED <<checked, verified, stored, file, intent, receipt, pending,
                        synced, pinned, referenced, uncertain, reserved, releases,
                        authorized, fenced, crashes, deletedUnsafe, releasedUnsafe>>

Pin == /\ fenced /\ authorized /\ phase = "ready" /\ ~pinned
       /\ pinned' = TRUE
       /\ UNCHANGED <<phase, checked, verified, stored, file, intent, receipt,
                      worker, pending, synced, referenced, uncertain, reserved,
                      releases, attachments, authorized, fenced, crashes,
                      deletedUnsafe, releasedUnsafe>>

Bind == /\ fenced /\ authorized /\ phase = "ready" /\ pinned /\ ~uncertain
        /\ phase' = "bound" /\ referenced' = TRUE /\ pinned' = FALSE
        /\ UNCHANGED <<checked, verified, stored, file, intent, receipt, worker,
                       pending, synced, uncertain, reserved, releases, attachments,
                       authorized, fenced, crashes, deletedUnsafe, releasedUnsafe>>

Cancel == /\ fenced /\ authorized /\ ~pinned
          /\ phase \in {"checking", "storing", "finalizing", "ready"}
          /\ phase' = "cancelling"
          /\ UNCHANGED <<checked, verified, stored, file, intent, receipt, worker,
                         pending, synced, pinned, referenced, uncertain, reserved,
                         releases, attachments, authorized, fenced, crashes,
                         deletedUnsafe, releasedUnsafe>>

Expire == /\ fenced /\ ~pinned
          /\ phase \in {"checking", "storing", "finalizing", "ready"}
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
                        deletedUnsafe, releasedUnsafe>>

LoseIdentity == /\ fenced /\ file \in {"owned", "renamed"} /\ ~uncertain
                /\ uncertain' = TRUE /\ phase' = "held"
                /\ UNCHANGED <<checked, verified, stored, file, intent, receipt,
                               worker, pending, synced, pinned, referenced, reserved,
                               releases, attachments, authorized, fenced, crashes,
                               deletedUnsafe, releasedUnsafe>>

Delete == /\ fenced /\ ~worker /\ ~pinned
          /\ (UnsafeDelete \/ (phase \in Terminal /\ ~referenced /\ ~uncertain /\ receipt))
          /\ file \in {"owned", "renamed", "unreceipted"}
          /\ file' = "absent"
          /\ deletedUnsafe' = (deletedUnsafe \/ referenced \/ uncertain \/ ~receipt)
          /\ UNCHANGED <<phase, checked, verified, stored, intent, receipt,
                         worker, pending, synced, pinned, referenced, uncertain,
                         reserved, releases, attachments, authorized, fenced, crashes,
                         releasedUnsafe>>

Release == /\ fenced /\ ~worker /\ ~pinned /\ ~referenced /\ reserved
           /\ phase \in Terminal
           /\ (file = "absent" \/ UnsafeRelease)
           /\ releases' = releases + 1 /\ reserved' = FALSE
           /\ releasedUnsafe' = (releasedUnsafe \/ file # "absent")
           /\ phase' = IF phase = "cancelling" THEN "cancelled" ELSE phase
           /\ UNCHANGED <<checked, verified, stored, file, intent, receipt,
                          worker, pending, synced, pinned, referenced, uncertain,
                          attachments, authorized, fenced, crashes, deletedUnsafe>>

Revoke == /\ authorized /\ authorized' = FALSE
          /\ UNCHANGED <<phase, checked, verified, stored, file, intent, receipt,
                         worker, pending, synced, pinned, referenced, uncertain,
                         reserved, releases, attachments, fenced, crashes,
                         deletedUnsafe, releasedUnsafe>>

Crash == /\ fenced /\ crashes = 0 /\ phase # "new"
         /\ fenced' = FALSE /\ crashes' = 1
         /\ UNCHANGED <<phase, checked, verified, stored, file, intent, receipt,
                        worker, pending, synced, pinned, referenced, uncertain,
                        reserved, releases, attachments, authorized,
                        deletedUnsafe, releasedUnsafe>>

Recover == /\ ~fenced
           /\ fenced' = TRUE /\ worker' = FALSE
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
   This observation is not inferred from age, PID, a name or restored storage.
   The finite model abstracts manifest/tail hashing and the concrete evidence. *)
ReconcileHeld == /\ fenced /\ phase = "held" /\ ~worker
                 /\ ~pinned /\ ~referenced /\ receipt /\ file \in {"owned", "renamed"}
                 /\ phase' = "cancelling" /\ uncertain' = FALSE
                 /\ UNCHANGED <<checked, verified, stored, file, intent, receipt,
                                worker, pending, synced, pinned, referenced, reserved,
                                releases, attachments, authorized, fenced, crashes,
                                deletedUnsafe, releasedUnsafe>>

Next == Begin \/ Check \/ CleanCommit \/ Create \/ Receipt \/ Verify \/ Write
        \/ Finalize \/ Fsync \/ Rename \/ Ready \/ Pin \/ Bind \/ Cancel \/ Expire
        \/ Drain \/ LoseIdentity \/ Delete \/ Release \/ Revoke \/ Crash \/ Recover \/ ReconcileHeld

Spec == Init /\ [][Next]_vars
NoUncheckedByteStored == stored \subseteq verified
NoBoundOrUncertainFileDeleted == ~deletedUnsafe
ReservationReleasedOnceAfterAbsence == releases <= 1 /\ ~releasedUnsafe
AtMostOneAttachment == attachments <= 1
BoundKeepsFile == referenced => file # "absent"
NoFileBeforeCleanCheck == file # "absent" => checked = Chunks
=============================================================================
