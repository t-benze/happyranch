// Mirror runtime.orchestrator.task_failure. Never render a prefix of a stored
// diagnostic before checking the entire value (including control characters).
export function codexFailureDetail(value: unknown): string | null {
  if (typeof value !== 'string') return null;
  if (value === 'cyber_policy — Provider policy restriction'
    || value === 'Codex exit status unavailable'
    || /^Codex exited with status -?[0-9]{1,3}$/.test(value)) return value;
  return null;
}

export function taskFailureNote(value: unknown, fallback: string): string {
  if (typeof value !== 'string' || !value.trim()) return fallback;
  // Legacy session previews have no reliable provider attribution. Preserve
  // unrelated failure notes, including ordinary authored task results.
  if (/^\s*(agent session failed|cyber_policy|Codex exit)/i.test(value)) {
    return codexFailureDetail(value) ?? fallback;
  }
  return value;
}
