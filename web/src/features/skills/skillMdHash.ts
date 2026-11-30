/**
 * SHA-256 hex of the canonical artifact — the daemon's custom-skill version
 * `content_hash` (THR-387 S6-W2a Check result). Null when Web Crypto is
 * unavailable: the caller must then keep a result unknown.
 */
export async function skillMdHash(skillMd: string, references: { path: string; content: string }[] = []): Promise<string | null> {
  try {
    const content = references.length === 0 ? skillMd : JSON.stringify({
      format: 'happyranch-custom-skill/1',
      references: Object.fromEntries([...references].sort((a, b) => a.path < b.path ? -1 : a.path > b.path ? 1 : 0).map(({ path, content }) => [path, content])),
      skill_md: skillMd,
    });
    const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(content));
    return [...new Uint8Array(digest)].map((byte) => byte.toString(16).padStart(2, '0')).join('');
  } catch {
    return null;
  }
}
