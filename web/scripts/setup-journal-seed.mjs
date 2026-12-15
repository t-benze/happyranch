// Test-side seeds of the browser workflow journal (lib/workflowDrafts.ts), shared by the
// browser cases (workflow-setup-browser-cases.mjs) and the Node journal tests
// (workflow-drafts.test.mjs), which check this construction against the shipping writer.
import { createHash } from 'node:crypto';

export const journalKey = slug => 'workflow-drafts:1:founder:' + slug;
export const sha = value => createHash('sha256').update(JSON.stringify(value)).digest('hex');
export const canonical = value => Array.isArray(value) ? value.map(canonical) : value && typeof value === 'object'
  ? Object.fromEntries(Object.keys(value).sort().map(k => [k, canonical(value[k])])) : value;
export const hex32 = n => createHash('sha256').update(String(n)).digest('hex').slice(0, 32);

/** A pending Setup claim exactly as the journal writer stores it before the one send. */
export const setupClaim = (command, owner = hex32(command.operation_key)) => {
  const body = canonical(command);
  return { action: 'setup', command: body, key: command.operation_key, digest: sha(body), owner };
};

/**
 * The stored `{journal, digest}` record: pending Setup claims under their own identities and
 * settlement proofs newest first (at most 32: `settledSetup` then `earlierSetupSettlements`).
 */
export const journalRecord = (slug, { claims = [], settled = [] } = {}) => {
  const journal = { format: 1, org: slug, principal: 'founder', aliases: {},
    entries: Object.fromEntries(claims.map(claim => [claim.command.definition.identity, { pending: claim }])) };
  if (settled.length) Object.assign(journal, { settledSetup: settled[0], earlierSetupSettlements: settled.slice(1) });
  return JSON.stringify({ journal, digest: sha(canonical(journal)) });
};

/** The record an older web stored before sending `command`: one pending Setup claim. */
export const oldClaimJournal = (slug, command, owner) => {
  const claim = setupClaim(command, owner);
  return { record: journalRecord(slug, { claims: [claim] }), claim };
};

/** `count` settlement proofs of unrelated earlier Setup commands (enough to evict an older proof). */
export const settlementProofs = (count, prefix = 'evict') => Array.from({ length: count }, (_, n) => {
  const { owner, key, digest } = setupClaim({ operation_key: `${prefix}-${n}`, definition: { identity: 'release/happyranch/coding' } });
  return { owner, key, digest };
});
