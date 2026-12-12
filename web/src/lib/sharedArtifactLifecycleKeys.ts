/**
 * Query-key root of every Shared Artifacts lifecycle read for an org
 * (per-name and whole-list). Shared so a cleanup-setting save in Settings can
 * refresh the thread attachment lifecycle copy (THR-417).
 */
export const sharedArtifactLifecycleRoot = (slug: string) => ['sharedArtifactLifecycle', slug] as const;
