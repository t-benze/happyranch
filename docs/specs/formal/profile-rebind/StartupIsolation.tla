------------------------- MODULE StartupIsolation --------------------------
EXTENDS ProfileRebind
(* Initial absent attachments are a process-lifetime wildcard consumer veto.
   Root identity and actual flock/DB publication remain Python obligations. *)
CONSTANT BrokenSwap
VARIABLES missing, initialMissing, source, synced, serving, groupHeld,
          unclassified, recovered, mutated, closed, replacement
isolationVars == <<missing, initialMissing, source, synced, serving, groupHeld,
                   unclassified, recovered, mutated, closed, replacement>>
IsolationInit == /\ missing \in SUBSET Orgs
                 /\ initialMissing = missing
                 /\ source = "refused"
                 /\ synced = {} /\ serving = {}
                 /\ groupHeld \in SUBSET (Orgs \ missing)
                 /\ unclassified \in BOOLEAN
                 /\ recovered = FALSE /\ mutated = FALSE
                 /\ closed = FALSE /\ replacement = "none"
LocalSync(o) == /\ ~closed /\ ~unclassified /\ o \in Orgs \ (missing \cup groupHeld)
                /\ synced' = synced \cup {o}
                /\ UNCHANGED <<missing, initialMissing, source, serving, groupHeld,
                                unclassified, recovered, mutated, closed, replacement>>
Serve(o) == /\ ~closed /\ o \in synced
            /\ serving' = serving \cup {o}
            /\ UNCHANGED <<missing, initialMissing, source, synced, groupHeld,
                            unclassified, recovered, mutated, closed, replacement>>
ProfileWrite == /\ ~closed /\ missing = {} /\ mutated' = TRUE
                /\ UNCHANGED <<missing, initialMissing, source, synced, serving,
                                groupHeld, unclassified, recovered, closed, replacement>>
RecoverGroup == /\ ~closed /\ missing = {} /\ ~unclassified
                /\ recovered' = TRUE
                /\ UNCHANGED <<missing, initialMissing, source, synced, serving,
                                groupHeld, unclassified, mutated, closed, replacement>>
RepairOrRemove == /\ source = "refused" /\ source' \in {"repaired", "removed"}
                  /\ UNCHANGED <<missing, initialMissing, synced, serving, groupHeld,
                                  unclassified, recovered, mutated, closed, replacement>>
RuntimeReplace(target) == /\ ~closed /\ replacement = "none"
                          /\ missing = {} \/ BrokenSwap
                          /\ replacement' = target
                          /\ missing' = {} /\ synced' = {} /\ serving' = {}
                          /\ UNCHANGED <<initialMissing, source, groupHeld,
                                          unclassified, recovered, mutated, closed>>
Shutdown == /\ ~closed /\ closed' = TRUE /\ serving' = {}
            /\ UNCHANGED <<missing, initialMissing, source, synced, groupHeld,
                            unclassified, recovered, mutated, replacement>>
(* A separately constructed process reconstructs, rather than clears, custody. *)
Reload == /\ closed
          /\ missing' = IF source = "refused" THEN initialMissing ELSE {}
          /\ initialMissing' = missing'
          /\ closed' = FALSE /\ replacement' = "none"
          /\ synced' = {} /\ serving' = {} /\ mutated' = FALSE /\ recovered' = FALSE
          /\ UNCHANGED <<source, groupHeld, unclassified>>
IsolationNext == ProfileWrite \/ RecoverGroup \/ RepairOrRemove \/ Shutdown \/ Reload
                 \/ (\E o \in Orgs : LocalSync(o) \/ Serve(o))
                 \/ (\E target \in {"same-root", "different-root"} : RuntimeReplace(target))
CombinedInit == Init /\ IsolationInit
CombinedNext == ((IF missing = {} THEN Next ELSE StartupQuiescentNext) /\ UNCHANGED isolationVars) \/ (IsolationNext /\ UNCHANGED vars)
CombinedSpec == CombinedInit /\ [][CombinedNext]_<<vars, isolationVars>>
IsolationTypeOK == /\ missing \subseteq Orgs /\ initialMissing \subseteq Orgs
                   /\ synced \subseteq Orgs /\ serving \subseteq Orgs /\ groupHeld \subseteq Orgs
                   /\ source \in {"refused", "repaired", "removed"}
                   /\ replacement \in {"none", "same-root", "different-root"}
                   /\ unclassified \in BOOLEAN /\ recovered \in BOOLEAN
                   /\ mutated \in BOOLEAN /\ closed \in BOOLEAN
MissingVeto == initialMissing # {} => missing = initialMissing /\ ~held /\ ~mutated /\ ~recovered /\ replacement = "none"
LocalIsolation == /\ serving \subseteq Orgs \ (missing \cup groupHeld)
                  /\ (unclassified => serving = {})
ShutdownAvailable == ~closed => ENABLED Shutdown
=============================================================================
