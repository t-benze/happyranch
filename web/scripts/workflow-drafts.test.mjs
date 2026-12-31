// node --experimental-transform-types --test web/scripts/workflow-drafts.test.mjs
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { registerHooks } from 'node:module';
import { existsSync } from 'node:fs';
import { journalKey, oldClaimJournal, setupClaim, journalRecord } from './setup-journal-seed.mjs';

// The journal imports the real transport's ThrottledError. Resolve its
// extensionless TS dependencies before loading the journal under Node.
registerHooks({ resolve(specifier, context, next) {
  if (specifier.startsWith('.') && context.parentURL?.endsWith('.ts')) {
    const file = new URL(specifier + '.ts', context.parentURL);
    if (existsSync(file)) return next(file.href, context);
  }
  return next(specifier, context);
} });
const { WorkflowDrafts } = await import('../src/lib/workflowDrafts.ts');

const org = 'scratch', identity = 'org/scratch/' + '1'.repeat(32);
const hash = value => createHash('sha256').update(JSON.stringify(value)).digest('hex');
const doc = name => ({ format: 'org-workflow@1', name, nodes: [{ key: '0000000000000001',
  name: 'Review', responsibilities: 'Check', paths: [{ label: 'Accept', to: { kind: 'auto' } }] }] });
const mark = '0000000000000001';
function fixture() {
  const data = new Map();
  let tail = Promise.resolve();
  Object.defineProperty(navigator, 'locks', { configurable: true, value: { request: (_name, f) => {
    const next = tail.then(f);
    tail = next.catch(() => {});
    return next;
  } } });
  Object.defineProperty(globalThis, 'localStorage', { configurable: true, value: {
    getItem: k => data.get(k) ?? null, setItem: (k, v) => data.set(k, v),
  } });
  return new WorkflowDrafts(org);
}
function receipt(body) {
  const key = body.operation_key, digest = 'a'.repeat(64);
  return { format: 'org-workflow-receipt@1', org_slug: org, principal: 'founder', action: 'save',
    operation_key: key, submitted_revision: body.submitted_revision, request_digest: hash(body),
    base_version: body.base_version, version: body.base_version + 1, target: body.identity, identity,
    generation: body.base_version + 1, source_digest: hash(body.document), definition_digest: digest,
    definition_id: 'seq-definition-' + hash([digest]),
    settings_id: 'seq-settings-' + hash([org, 'founder', 'author-save/' + hash([org, key])]) };
}
const setup = { operation_key: 'allow', definition: { identity }, expected_generation: 1 };
for (const create of [true, false]) for (const newer of [true, false]) for (const getFirst of [true, false]) {
  test('S4a ' + JSON.stringify({ create, newer, getFirst }), async t => {
    const j = fixture(), tab = new WorkflowDrafts(org);
    let { key, draft } = await j.open(doc('R'), mark, ...(create ? [] : [identity, 3]));
    if (!create) draft = await j.edit(key, draft.revision, doc('R'), mark);
    const sent = Promise.withResolvers(), put = Promise.withResolvers(), get = Promise.withResolvers();
    let sends = 0, lookups = 0;
    const send = body => { sends++; sent.resolve(body); return put.promise; };
    const saving = j.save(key, draft.revision, send);
    const body = await sent.promise;
    const original = (await j.read()).entries[key].pending;
    await assert.rejects(tab.save(key, draft.revision, send), /locked/);
    await assert.rejects(tab.setup(setup, () => { sends++; }), /locked/);
    assert.equal(sends, 1);
    const checking = tab.recover(key, op => { lookups++; assert.equal(op, body.operation_key); return get.promise; });
    if (newer) {
      const next = await tab.edit(key, draft.revision, doc('R+1'), mark);
      assert.notEqual(next.revision, draft.revision);
      await assert.rejects(j.edit(key, draft.revision, doc('stale'), mark), /stale/);
    }
    const r = receipt(body);
    (getFirst ? get : put).resolve(r);
    assert.deepEqual(await (getFirst ? checking : saving), { receipt: r, dirty: newer });
    const stored = await new WorkflowDrafts(org).read();
    if (create) assert.equal(stored.aliases[key], identity);
    assert.equal(stored.entries[identity].pending, undefined);
    const saved = stored.entries[identity].draft;
    assert.equal(saved.base, create ? 1 : 4);
    assert.deepEqual(saved.document, newer ? doc('R+1') : undefined);
    const binding = j.bind(identity);
    t.after(() => binding.detach());
    const next = await j.edit(identity, saved.revision, doc('another'), mark);
    assert.notEqual(next.revision, saved.revision);
    await assert.rejects(j.save(identity, next.revision, async () => { throw new Error('lost'); }), /lost/);
    const successor = (await j.read()).entries[identity].pending;
    assert.notEqual(successor.key, r.operation_key);
    assert.notEqual(successor.owner, original.owner);
    assert.equal(successor.revision, next.revision);
    assert.deepEqual(binding.claim, successor);
    const before = localStorage.getItem(journalKey(org));
    assert.ok(before);

    // The late channel proves the original save, without settling the newer one.
    const store = localStorage.setItem;
    let lateWrites = 0;
    localStorage.setItem = (k, v) => { lateWrites++; store(k, v); };
    (getFirst ? put : get).resolve(r);
    assert.deepEqual(await (getFirst ? saving : checking), { receipt: r, dirty: true });
    assert.deepEqual(binding.claim, successor); // before any custody call could re-adopt it
    assert.equal(lateWrites, 0);
    assert.equal(localStorage.getItem(journalKey(org)), before);
    const current = (await tab.read()).entries[identity];
    assert.deepEqual(current.pending, successor);
    assert.equal(current.draft.base, r.version);
    assert.equal(current.draft.revision, next.revision);
    assert.deepEqual(current.draft.document, doc('another'));
    await assert.rejects(tab.save(identity, next.revision, assert.fail), /workflow_draft_locked/);
    assert.equal(sends, 1);
    assert.equal(lookups, 1);
  });
}

test('S4b wrong evidence or absent GET keeps original owner, definite PUT refusal allows correction', async () => {
  const j = fixture();
  const { key, draft } = await j.open(doc('R'), mark);
  let body;
  await assert.rejects(j.save(key, draft.revision, async command => { body = command; throw { status: 503 }; }));
  const original = receipt(body);
  for (const field of ['org_slug', 'principal', 'action', 'operation_key', 'submitted_revision', 'request_digest',
    'target', 'base_version', 'version', 'identity', 'source_digest', 'definition_digest', 'settings_id', 'generation']) {
    await assert.rejects(j.recover(key, async () => ({ ...original, [field]: 'different' })), /mismatch/);
  }
  for (const status of [404, 404, 403, 409, 503]) {
    await assert.rejects(j.recover(key, async () => { throw { status, code: 'invalid_document' }; }));
    await assert.rejects(new WorkflowDrafts(org).save(key, draft.revision, assert.fail), /locked/);
  }
  const reverted = await j.edit(key, draft.revision, doc('R'), mark);
  assert.equal((await j.recover(key, async () => original)).dirty, true);
  let rejected;
  await assert.rejects(j.save(identity, reverted.revision, async command => {
    rejected = command.operation_key;
    throw { status: 422, code: 'invalid_document' };
  }));
  const corrected = await j.edit(identity, reverted.revision, doc('corrected'), mark);
  const result = await j.save(identity, corrected.revision, async command => receipt(command));
  assert.notEqual(result.receipt.operation_key, rejected);
  assert.equal(result.dirty, false);
});

test('S5b unresolved Setup fences Save across reload. Storage failure before send sends nothing', async () => {
  const j = fixture(), tab = new WorkflowDrafts(org);
  const { key, draft } = await j.open(doc('R'), mark, identity, 1);
  const edited = await j.edit(key, draft.revision, doc('new'), mark);
  await assert.rejects(j.setup(setup, async () => { throw new Error('lost'); }));
  await assert.rejects(tab.save(key, edited.revision, assert.fail), /locked/);
  await tab.setup(setup, async () => ({ org_slug: org, operation_key: setup.operation_key, command: setup }), true);
  let sends = 0;
  localStorage.setItem = () => { throw new Error('quota'); };
  await assert.rejects(j.save(key, edited.revision, () => { sends++; }), /quota/);
  localStorage.getItem = () => 'broken';
  await assert.rejects(j.save(key, edited.revision, () => { sends++; }), /local_changes_lost/);
  assert.equal(sends, 0);
});

test('Setup publishes only the matching settlement and a late original cannot release a newer claim', async () => {
  const sender = fixture(), observer = new WorkflowDrafts(org);
  const sent = Promise.withResolvers(), put = Promise.withResolvers();
  const pending = sender.setup(setup, () => { sent.resolve(); return put.promise; });
  await sent.promise;
  const { owner, key, digest } = (await observer.read()).entries[identity].pending;
  const lookup = Promise.withResolvers(), reading = Promise.withResolvers();
  const original = observer.setup(setup, () => { reading.resolve(); return lookup.promise; }, true);
  await reading.promise;
  const saved = { org_slug: org, operation_key: key, command: setup };
  lookup.resolve(saved);
  await original;
  assert.deepEqual((await observer.read()).settledSetup, { owner, key, digest });
  const next = { ...setup, operation_key: 'new' };
  await assert.rejects(sender.setup(next, async () => { throw new Error('lost'); }), /lost/);
  const current = (await observer.read()).entries[identity].pending;
  assert.equal(current.key, 'new');
  put.resolve(saved);
  await pending;
  const journal = await observer.read();
  assert.deepEqual(journal.entries[identity].pending, current);
  assert.deepEqual(journal.settledSetup, { owner, key, digest });
  await assert.rejects(observer.setup(setup, assert.fail), /locked/);
});

const retireTarget = { identity, version: 1, definition_digest: 'a'.repeat(64), definition_id: 'seq-definition-' + hash(['a'.repeat(64)]) };

test('Delete distinguishes a pending Coding admission at opening and confirmation', async () => {
  const journal = fixture(), coding = 'release/happyranch/coding';
  const covered = await journal.retireCoverage(coding);
  const command = { ...setup, format: 'workflow-sequential-admission@1', definition: { identity: coding }, admission: 'Disabled' };
  await assert.rejects(journal.setup(command, async () => { throw new Error('lost'); }), /lost/);
  await assert.rejects(journal.retireCoverage(coding), /workflow_setup_pending/);
  await assert.rejects(journal.retire({ ...retireTarget, identity: coding }, covered, assert.fail, assert.fail), /workflow_setup_pending/);
  assert.deepEqual((await journal.read()).entries[coding].pending.command, command);
});

for (const mode of ['released', 'quota', 'replacement']) {
  test('Delete refusal preserves the draft and requires a verified matching release: ' + mode, async () => {
    const journal = fixture(), peer = new WorkflowDrafts(org);
    const { draft } = await journal.open(doc('R'), mark, identity, 1);
    const edited = await journal.edit(identity, draft.revision, doc('unsaved'), mark);
    const covered = await journal.retireCoverage(identity);
    const error = new Error('pre-forward refusal');
    const sent = Promise.withResolvers(), reply = Promise.withResolvers();
    const result = journal.retire(retireTarget, covered, body => { sent.resolve(body); return reply.promise; },
      reason => reason === error ? 'busy' : undefined);
    const body = await sent.promise;
    const original = (await peer.read()).entries[identity].pending;
    assert.equal(original.key, body.operation_key);
    if (mode === 'quota') localStorage.setItem = () => { throw new Error('quota'); };
    if (mode === 'replacement') {
      // A different owner now holds the entry when the old reply arrives.
      const record = await peer.read();
      record.entries[identity].pending.owner = 'b'.repeat(32);
      const sorted = value => Array.isArray(value) ? value.map(sorted) : value && typeof value === 'object'
        ? Object.fromEntries(Object.keys(value).sort().map(k => [k, sorted(value[k])])) : value;
      localStorage.setItem('workflow-drafts:1:founder:' + org, JSON.stringify({ journal: record, digest: hash(sorted(record)) }));
    }
    const before = (await peer.read()).entries[identity].pending;
    reply.reject(error);
    const outcome = await result;
    const entry = (await peer.read()).entries[identity];
    assert.deepEqual(entry.draft, edited);
    assert.deepEqual(entry.pending, mode === 'released' ? undefined : before);
    assert.equal(outcome.refusal, mode === 'released' ? 'busy' : undefined);
  });
}

// THR-436 PR 3: Draft → Review left Setup. An older claim for it is still a Setup claim of this org.
const draftCommand = { format: 'workflow-sequential-admission@1', operation_key: 'sequential-admission:draft',
  expected_generation: 1, definition: { identity: 'release/happyranch/draft-review', version: 1 }, admission: 'Allowed' };
const codingCommand = { ...draftCommand, operation_key: 'sequential-admission:coding', definition: { identity: 'release/happyranch/coding', version: 3 } };
const canonicalOf = value => Array.isArray(value) ? value.map(canonicalOf) : value && typeof value === 'object'
  ? Object.fromEntries(Object.keys(value).sort().map(k => [k, canonicalOf(value[k])])) : value;

test('A claim for a withdrawn preset keeps the org Setup lock; only its exact original receipt releases it', async () => {
  const j = fixture(), tab = new WorkflowDrafts(org);
  await assert.rejects(j.setup(draftCommand, async () => { throw new Error('lost'); }), /lost/);
  const claim = (await tab.read()).entries[draftCommand.definition.identity].pending;
  let sends = 0;
  await assert.rejects(tab.setup(codingCommand, () => { sends++; }), /locked/);
  assert.equal(sends, 0);
  // A lookup miss, a foreign org or a different command never releases the claim.
  await assert.rejects(tab.setup(draftCommand, async () => { throw Object.assign(new Error('absent'), { code: 'sequential_settings_operation_not_found' }); }, true), /absent/);
  await assert.rejects(tab.setup(draftCommand, async () => ({ org_slug: 'other', operation_key: draftCommand.operation_key, command: draftCommand }), true), /mismatch/);
  await assert.rejects(tab.setup(draftCommand, async () => ({ org_slug: org, operation_key: draftCommand.operation_key, command: { ...draftCommand, admission: 'Disabled' } }), true), /mismatch/);
  // A definitive refusal code is not a lookup outcome either.
  await assert.rejects(tab.setup(draftCommand, async () => { throw Object.assign(new Error('refused'), { code: 'sequential_definition_conflict' }); }, true), /refused/);
  assert.deepEqual((await tab.read()).entries[draftCommand.definition.identity].pending, claim);
  await tab.setup(draftCommand, async () => ({ org_slug: org, operation_key: draftCommand.operation_key, command: draftCommand }), true);
  const journal = await tab.read();
  assert.equal(journal.entries[draftCommand.definition.identity], undefined);
  assert.deepEqual(journal.settledSetup, { owner: claim.owner, key: claim.key, digest: claim.digest });
  await tab.setup(codingCommand, async () => ({ org_slug: org, operation_key: codingCommand.operation_key, command: codingCommand }));
  assert.equal((await tab.read()).entries[codingCommand.definition.identity], undefined);
});

test('The browser cases seed the withdrawn-preset claim in the exact format the journal writer produces', async () => {
  const j = fixture();
  await assert.rejects(j.setup(draftCommand, async () => { throw new Error('lost'); }), /lost/);
  const written = JSON.parse(localStorage.getItem(journalKey(org)));
  const { owner } = written.journal.entries[draftCommand.definition.identity].pending;
  // The browser cases consume this same helper (setup-journal-seed.mjs), so drift there fails here.
  assert.deepEqual(canonicalOf(written), canonicalOf(JSON.parse(oldClaimJournal(org, draftCommand, owner).record)));
});

const receiptOf = command => ({ org_slug: org, operation_key: command.operation_key, command });
const lost = async () => { throw new Error('lost'); };

test('A lookup releases only the owner it froze: a replacement owner with the same key and digest is neither adopted nor released', async () => {
  const j = fixture(), observer = new WorkflowDrafts(org);
  await assert.rejects(j.setup(draftCommand, lost), /lost/);
  const frozen = (await observer.read()).entries[draftCommand.definition.identity].pending;
  const replacement = setupClaim(draftCommand, 'e'.repeat(32));
  assert.equal(replacement.digest, frozen.digest);
  localStorage.setItem(journalKey(org), journalRecord(org, { claims: [replacement] }));
  let bound;
  assert.deepEqual(await observer.setup(draftCommand, async claim => { bound = claim; return receiptOf(draftCommand); }, true, frozen), receiptOf(draftCommand));
  const kept = await observer.read();
  assert.deepEqual(kept.entries[draftCommand.definition.identity]?.pending, replacement, 'the replacement claim stays pending');
  assert.equal(kept.settledSetup, undefined);
  assert.equal(bound?.owner, '', 'the lookup binds no durable owner');
  // The replacement's own frozen owner settles it, and the proof names that owner.
  await observer.setup(draftCommand, async () => receiptOf(draftCommand), true, replacement);
  const settled = await observer.read();
  assert.equal(settled.entries[draftCommand.definition.identity], undefined);
  assert.deepEqual(settled.settledSetup, { owner: replacement.owner, key: replacement.key, digest: replacement.digest });
});

test('After 32 later settlements evict its proof, a frozen original lookup returns its receipt without touching a newer pending claim', async () => {
  const j = fixture(), observer = new WorkflowDrafts(org), peer = new WorkflowDrafts(org);
  await assert.rejects(j.setup(draftCommand, lost), /lost/);
  const frozen = (await observer.read()).entries[draftCommand.definition.identity].pending;
  await peer.setup(draftCommand, async () => receiptOf(draftCommand), true, frozen);
  for (let n = 0; n < 32; n++) {
    const next = { ...codingCommand, operation_key: `sequential-admission:settled-${n}` };
    await peer.setup(next, async () => receiptOf(next));
  }
  const b = { ...codingCommand, operation_key: 'sequential-admission:pending-b' };
  await assert.rejects(peer.setup(b, lost), /lost/);
  const journal = await observer.read();
  const proofs = [journal.settledSetup, ...journal.earlierSetupSettlements];
  assert.equal(proofs.length, 32);
  assert.ok(!proofs.some(proof => proof.key === frozen.key));
  const pendingB = journal.entries[codingCommand.definition.identity].pending;
  assert.equal(pendingB.key, b.operation_key);
  assert.deepEqual(await observer.setup(draftCommand, async () => receiptOf(draftCommand), true, frozen), receiptOf(draftCommand));
  // B stays pending and keeps the org lock: only B's own original may release it.
  assert.deepEqual((await observer.read()).entries[codingCommand.definition.identity].pending, pendingB);
  await assert.rejects(observer.setup({ ...codingCommand, operation_key: 'sequential-admission:new' }, assert.fail), /locked/);
  await observer.setup(b, async () => receiptOf(b), true, pendingB);
  assert.equal((await observer.read()).entries[codingCommand.definition.identity], undefined);
});

// Keep the PUT open across an editor change. Inspect the binding before
// calling custody again, since it could silently re-adopt a lost claim.
async function detachedSave(t) {
  const j = fixture(), tab = new WorkflowDrafts(org);
  const { key, draft } = await j.open(doc('R'), mark);
  const sender = j.bind(key);
  t.after(() => sender.detach());
  const sent = Promise.withResolvers(), put = Promise.withResolvers();
  const requests = [];
  const saving = j.save(key, draft.revision, body => {
    requests.push('PUT');
    sent.resolve(body);
    return put.promise;
  });
  const body = await sent.promise;
  const original = JSON.parse(draftBytes()).journal.entries[key].pending;
  assert.deepEqual(sender.claim, original);
  assert.equal(original.key, body.operation_key);
  assert.equal(original.revision, draft.revision);
  assert.equal(original.digest, hash(body));
  sender.detach();
  const editor = tab.bind(key);
  t.after(() => editor.detach());
  editor.attach();
  assert.equal(editor.claim, undefined);
  assert.deepEqual(await tab.custody(key), { pending: true, pendingKey: original.key, bound: original.key });
  assert.deepEqual(editor.claim, original);
  const latest = await tab.edit(key, draft.revision, doc('later'), mark);
  assert.notEqual(latest.revision, draft.revision);
  assert.deepEqual(latest.document, doc('later'));
  return { tab, key, latest, editor, original, saving, put, requests, r: receipt(body) };
}

const draftBytes = (slug = org) => localStorage.getItem(journalKey(slug));
async function persistedDrafts(slug = org) {
  const { journal, digest } = JSON.parse(draftBytes(slug));
  assert.equal(digest, hash(canonicalOf(journal)));
  assert.deepEqual(await new WorkflowDrafts(slug).read(), journal);
  return journal;
}

const saveRefusal = { status: 422, code: 'invalid_request' };
for (const getFirst of [true, false]) {
  test('S4b refusal and lookup miss ' + JSON.stringify({ getFirst }), async t => {
    const { tab, key, latest, editor, original, saving, put, requests } = await detachedSave(t);
    const get = Promise.withResolvers(), started = Promise.withResolvers();
    const checking = tab.recover(key, op => { requests.push(op); started.resolve(); return get.promise; });
    await started.promise;
    const before = draftBytes();
    const writes = [], store = localStorage.setItem;
    localStorage.setItem = (k, v) => { writes.push([k, editor.claim]); store(k, v); };
    const miss = async () => {
      get.reject({ status: 404 });
      await assert.rejects(checking, { status: 404 });
    };
    if (getFirst) {
      await miss();
      assert.deepEqual(editor.claim, original);
      assert.equal(draftBytes(), before);
      assert.deepEqual(writes, []);
    }
    put.reject(saveRefusal);
    await assert.rejects(saving, saveRefusal);
    assert.equal(editor.claim, undefined);
    const after = draftBytes();
    if (!getFirst) await miss();
    assert.equal(editor.claim, undefined);
    assert.equal(draftBytes(), after);
    const stored = await persistedDrafts();
    assert.deepEqual(stored.entries, { [key]: { draft: latest } });
    assert.deepEqual(stored.aliases, {});
    assert.deepEqual(writes, [[journalKey(org), original]]);
    assert.deepEqual(requests, ['PUT', original.key]);
  });
}

for (const success of [true, false]) for (const mode of ['owner', 'source', 'org', 'quota', 'readback']) {
  test('S4b detached Save ' + JSON.stringify({ success, mode }), async t => {
    const { tab, key, latest, editor, original, saving, put, requests, r } = await detachedSave(t);
    const slug = mode === 'org' ? 'other' : org;
    let replacement;
    if (mode === 'owner' || mode === 'source' || mode === 'org') {
      // A create body has no org field. Even the entire claim can coincide
      // across orgs. In the same org, vary one field under the same key/digest.
      const journal = await tab.read();
      journal.org = slug;
      if (slug === org) {
        editor.detach();
        journal.entries[key].pending[mode] = 'e'.repeat(original[mode].length);
        assert.notEqual(journal.entries[key].pending[mode], original[mode]);
      }
      localStorage.setItem(journalKey(slug), JSON.stringify({ journal, digest: hash(canonicalOf(journal)) }));
      const peer = new WorkflowDrafts(slug);
      replacement = peer.bind(key);
      t.after(() => replacement.detach());
      await peer.custody(key);
      assert.deepEqual(replacement.claim, journal.entries[key].pending);
    }
    const before = draftBytes(slug);
    const held = JSON.parse(before).journal.entries[key].pending;
    const writes = [], store = localStorage.setItem;
    localStorage.setItem = (k, v) => {
      writes.push(k);
      if (mode === 'quota' || mode === 'owner') throw new Error('quota');
      store(k, v);
    };
    if (mode === 'readback') {
      const read = localStorage.getItem;
      let stale = true;
      localStorage.getItem = k => {
        if (writes.length && stale) { stale = false; return before; }
        return read(k);
      };
    }
    if (success) put.resolve(structuredClone(r));
    else put.reject(saveRefusal);
    if (replacement) {
      if (success) assert.deepEqual(await saving, { receipt: r, dirty: true });
      else await assert.rejects(saving, saveRefusal);
      assert.deepEqual(replacement.claim, held);
      if (mode === 'org') assert.equal(editor.claim, undefined);
    } else {
      await assert.rejects(saving, mode === 'quota' ? /quota/ : /workflow_storage_unverified/);
      assert.deepEqual(editor.claim, original);
    }
    assert.deepEqual(writes, replacement && slug === org ? [] : [journalKey(org)]);
    if (mode === 'readback') assert.notEqual(draftBytes(), before);
    else assert.equal(draftBytes(slug), before);
    const stored = await persistedDrafts(slug);
    if (mode === 'readback' || mode === 'org') {
      // A failed readback can leave the write in place. Never roll it back.
      const actual = mode === 'org' ? await persistedDrafts() : stored;
      assert.deepEqual(actual.aliases, success ? { [key]: identity } : {});
      assert.deepEqual(actual.entries, { [success ? identity : key]: { draft: { ...latest, base: success ? 1 : 0 } } });
    }
    if (mode !== 'readback') {
      assert.deepEqual(stored.entries[key], { draft: latest, pending: held });
      await assert.rejects(new WorkflowDrafts(slug).save(key, latest.revision, assert.fail), /locked/);
    }
    assert.deepEqual(requests, ['PUT']);
  });
}
