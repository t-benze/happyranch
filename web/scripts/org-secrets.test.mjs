// Focused Node 24 checks for the Settings → Secrets model (org secrets v1,
// Slice C); no Vitest or Product E2E selection. Run from the repository root:
//   node --experimental-transform-types --test web/scripts/org-secrets.test.mjs
// Imports the production module; nothing here reimplements its rules.
import { test } from 'node:test';
import assert from 'node:assert/strict';

const model = await import('../src/features/settings/secrets/secretsModel.ts');
const { secretsAccess, classifyMutationError, matchesDirectReply, matchesReceipt, ownerDraft, formDirty, requiredErrors, sameContext, contextComputer } = model;
const dialog = await import('../src/features/desktop-dialogs/dialogModel.ts');

const OP = '0f8b3c1e-2a4d-4b6f-8c9d-1e2f3a4b5c6d';
const attempt = (action, extra = {}) => ({ org: 'demo', target: 'browser', action, name: 'EXAMPLE_API_TOKEN', operationId: OP, ...extra });
const base = { remoteHost: null, targetGeneration: 'browser', keyState: 'available', readFailed: false, concealSupported: true, ownerBusy: false };

test('C10M: every daemon code maps to a confirmed refusal or UNKNOWN', () => {
  const failed = {
    invalid_request: [422, 'generic'], invalid_operation_id: [422, 'generic'], invalid_name: [422, 'invalidName'],
    reserved_name: [422, 'reserved'], invalid_value: [422, 'invalidValue'], empty_value: [422, 'emptyValue'],
    value_too_large: [413, 'tooLarge'], environment_budget_exceeded: [413, 'limit'], secret_exists: [409, 'exists'],
    secret_not_found: [404, 'notFound'], key_locked: [423, 'locked'], unauthorized: [401, 'generic'],
    not_found: [404, 'generic'], org_unavailable: [409, 'generic'],
  };
  for (const [code, [status, failure]] of Object.entries(failed)) {
    const got = classifyMutationError({ status, code });
    assert.equal(got.kind, 'failed', code);
    assert.equal(got.failure, failure, code);
  }
  // Q7/F4/F7: may have committed → unknown, never "not saved".
  for (const error of [
    { status: 503, code: 'store_unavailable' },
    { status: 409, code: 'operation_reused' },
    { status: 500, code: null },
    { status: 499, code: 'cancelled' },
    { status: 502, code: 'bad_gateway' },
    { status: 422, code: 'secret_exists' }, // known code at the wrong status
    new TypeError('Failed to fetch'),
    null,
    'boom',
  ]) {
    assert.equal(classifyMutationError(error).kind, 'unknown', JSON.stringify(error));
  }
});

test('O-MATCH (a): only the attempt’s own direct reply proves success', () => {
  const ok = { name: 'EXAMPLE_API_TOKEN', updated_at: '2026-11-29T00:00:00+00:00', revision: 3, operation_id: OP };
  assert.equal(matchesDirectReply(attempt('create'), ok), true);
  assert.equal(matchesDirectReply(attempt('replace'), ok), true);
  assert.equal(matchesDirectReply(attempt('create'), { ...ok, operation_id: OP.replace('0f', '1f') }), false);
  assert.equal(matchesDirectReply(attempt('create'), { ...ok, name: 'OTHER' }), false);
  assert.equal(matchesDirectReply(attempt('create'), { ...ok, extra: 1 }), false);
  assert.equal(matchesDirectReply(attempt('create'), { ...ok, revision: '3' }), false);
  assert.equal(matchesDirectReply(attempt('create'), null), false);
  const del = { name: 'EXAMPLE_API_TOKEN', deleted: true, revision: 4, operation_id: OP };
  assert.equal(matchesDirectReply(attempt('delete'), del), true);
  assert.equal(matchesDirectReply(attempt('delete'), { ...del, deleted: false }), false);
  assert.equal(matchesDirectReply(attempt('delete'), ok), false);
});

test('O-MATCH (b) / C42: receipts must match id, action, name and shape', () => {
  const r = { operation_id: OP, outcome: 'committed', name: 'EXAMPLE_API_TOKEN', updated_at: '2026-11-29T00:00:00+00:00', revision: 5, action: 'create' };
  assert.equal(matchesReceipt(attempt('create'), r), true);
  assert.equal(matchesReceipt(attempt('replace'), r), false, 'action mismatch');
  assert.equal(matchesReceipt(attempt('create'), { ...r, name: 'OTHER' }), false, 'name mismatch');
  assert.equal(matchesReceipt(attempt('create'), { ...r, operation_id: OP.replace('0f', '2f') }), false, 'id mismatch');
  assert.equal(matchesReceipt(attempt('create'), { ...r, junk: true }), false, 'malformed');
  assert.equal(matchesReceipt(attempt('create'), { operation_id: OP, outcome: 'unknown' }), false, 'unknown');
  const d = { operation_id: OP, outcome: 'committed', name: 'EXAMPLE_API_TOKEN', deleted: true, revision: 6, action: 'delete' };
  assert.equal(matchesReceipt(attempt('delete'), d), true);
});

test('C44/C22e: a reply for another org or target never counts', () => {
  assert.equal(sameContext(attempt('create'), 'demo', 'browser'), true);
  assert.equal(sameContext(attempt('create'), 'demo2', 'browser'), false);
  assert.equal(sameContext(attempt('create'), 'demo', 'gen-2'), false);
  assert.equal(sameContext(attempt('create'), 'demo', null), false);
});

test('C24/C20: the owner draft never carries the value; every edit is a new revision', () => {
  const value = 'hrsyn-A-0123abcd';
  const draft = JSON.stringify(ownerDraft({ mode: 'new', name: 'EXAMPLE_API_TOKEN', value, valueEdits: 2 }));
  assert.equal(draft.includes(value), false);
  assert.notEqual(
    JSON.stringify(ownerDraft({ mode: 'new', name: 'A', valueEdits: 1 })),
    JSON.stringify(ownerDraft({ mode: 'new', name: 'A', valueEdits: 2 })),
    'value edit → new revision',
  );
  assert.notEqual(
    JSON.stringify(ownerDraft({ mode: 'new', name: 'A', valueEdits: 1 })),
    JSON.stringify(ownerDraft({ mode: 'new', name: 'AB', valueEdits: 1 })),
    'name edit → new revision',
  );
  assert.equal(ownerDraft(null), null);
  assert.equal(formDirty({ mode: 'new', name: '', value: '' }), false);
  assert.equal(formDirty({ mode: 'new', name: 'A', value: '' }), true);
  assert.equal(formDirty({ mode: 'replace', name: 'A', value: '' }), false);
  assert.equal(formDirty({ mode: 'replace', name: 'A', value: ' ' }), true);
  // C07: required only; whitespace is a value (never trimmed).
  assert.deepEqual(requiredErrors({ mode: 'new', name: '', value: '' }), { name: true, value: true });
  assert.deepEqual(requiredErrors({ mode: 'replace', name: 'A', value: '  ' }), { name: false, value: false });
});

test('S1: access decision for remote, pending target, locked, conceal and busy owner', () => {
  const remote = secretsAccess({ ...base, remoteHost: 'Example Host' });
  assert.deepEqual(remote, { mode: 'remote', read: false, canCreate: false, canReplace: false, canDelete: false, writeBlockedBy: null });
  const pending = secretsAccess({ ...base, targetGeneration: null });
  assert.equal(pending.mode, 'pending');
  assert.equal(pending.read, false);
  assert.equal(pending.canCreate || pending.canDelete, false);
  const local = secretsAccess(base);
  assert.deepEqual([local.read, local.canCreate, local.canReplace, local.canDelete], [true, true, true, true]);
  const locked = secretsAccess({ ...base, keyState: 'locked' });
  assert.deepEqual([locked.canCreate, locked.canReplace, locked.canDelete, locked.writeBlockedBy], [false, false, true, 'locked']);
  const conceal = secretsAccess({ ...base, concealSupported: false });
  assert.deepEqual([conceal.canCreate, conceal.canReplace, conceal.canDelete, conceal.writeBlockedBy], [false, false, true, 'conceal']);
  const busy = secretsAccess({ ...base, ownerBusy: true });
  assert.deepEqual([busy.canCreate, busy.canReplace, busy.canDelete], [false, false, false]);
  const stale = secretsAccess({ ...base, readFailed: true });
  assert.deepEqual([stale.canCreate, stale.canReplace, stale.canDelete], [false, false, false]);
  const unread = secretsAccess({ ...base, keyState: null });
  assert.deepEqual([unread.canCreate, unread.canDelete], [false, false]);
});

test('F1: the context names the selected remote Host, else the local label', () => {
  assert.equal(typeof contextComputer, 'function', 'contextComputer export');
  assert.equal(contextComputer('Example Remote Host', 'This computer'), 'Example Remote Host');
  assert.equal(contextComputer(null, '此电脑'), '此电脑');
});

test('AS1: Secrets is a dialog page after Organization and a routed Settings page', () => {
  const sections = [...dialog.DESKTOP_SETTINGS_SECTIONS];
  assert.equal(sections.indexOf('secrets'), sections.indexOf('organization') + 1);
  assert.equal(dialog.OPTIONAL_SETTINGS_SECTIONS.includes('secrets'), false);
  assert.deepEqual(dialog.settingsRequestFromPath('/orgs/demo/settings/secrets'), { dialog: 'settings', section: 'secrets' });
});
