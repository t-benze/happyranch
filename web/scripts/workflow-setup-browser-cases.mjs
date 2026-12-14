import { createTaskRunGroupingFixture, runTaskRunGroupingCases } from './task-run-grouping-browser-cases.mjs';
import { runWorkflowViewCases } from './workflow-views-browser-cases.mjs';
import { createSubtasksFixture, runSubtasksCases } from './task-run-subtasks-browser-cases.mjs';
/** Unit (a) cases in the existing ordinary-build CDP/screenshot venue.
 * Synthetic HTTP responses are stimuli for the shipping parser/client/provider.
 * This fixture does not implement a send fence, CAS, authentication or SQLite.
 * Actual persistence/authority is exercised by test-workflow-schema-load.sh.
 */
const copy = structuredClone;
const quote = JSON.stringify;
const pause = ms => new Promise(resolve => setTimeout(resolve, ms));
const OTHER = 'workflow-other';
export const CODING = 'release/happyranch/coding';
export const DRAFT = 'release/happyranch/draft-review';

export function createWorkflowSetupFixture(seed, baseAgent, org) {
  // Independent baseline databases reuse IDs; namespace only the browser copy.
  seed = copy(seed);
  seed.history?.forEach((detail, index) => { detail.run.id += `-history-${index + 1}`; });
  // Settings are keyed by org AND workflow identity. `active` is the workflow a
  // case drives; view/setCurrent/current default to it.
  let current, definitionMode, readMode, mutationMode, lookupMode, active = CODING;
  let held = [], heldLookups = [], heldReads = [], originals = new Map();
  const json = (res, status, body) => {
    res.writeHead(status, { 'content-type': 'application/json', 'cache-control': 'no-store' });
    res.end(JSON.stringify(body));
  };
  const fail = (res, status, code) => json(res, status, { detail: { code } });
  const latestPin = identity => copy(seed.definitions.definitions.filter(d => d.pin.identity === identity)
    .sort((a, b) => b.pin.version - a.pin.version)[0].pin);
  // Draft → Review baseline: the exported generic Coding view re-pinned to the
  // exported Draft v1 pin with that definition's limits (controlled stimulus).
  const draftLimits = () => {
    const def = JSON.parse(seed.definitions.definitions.find(d => d.pin.identity === DRAFT).definition_json);
    return { ...def.limits, node_revisions: Object.fromEntries(def.nodes.map(n => [n.id, n.limits.revisions])) };
  };
  const baseline = (identity = active) => {
    const value = copy(seed.saved.original);
    if (identity === DRAFT) { value.snapshot.definition = latestPin(DRAFT); value.snapshot.limits = draftLimits(); }
    return value;
  };
  const view = (generation, admission = 'Disabled', identity = active) => {
    const value = baseline(identity); value.generation = generation; value.snapshot.admission = admission;
    value.id = `browser-settings-${generation}`;
    return value;
  };
  const legacy = () => ({ format: 'workflow-sequential-settings-view@1', id: 'browser-legacy', generation: 1,
    snapshot_digest: 'b'.repeat(64), snapshot: { format: 'workflow-sequential-settings-storage@1',
      definition: copy(seed.legacy_command.definition), bindings: copy(seed.legacy_command.bindings),
      limits: copy(seed.legacy_command.limits), admission: 'Disabled' } });
  const grouping = createTaskRunGroupingFixture(seed, org);
  const subtasks = createSubtasksFixture(seed, org);
  const fixture = {
    seed, grouping, subtasks,
    reset({ state = 'Disabled', definitions = 'mixed', read = 'ok', workflow = CODING, other = 'Disabled' } = {}) {
      held = []; heldLookups = []; heldReads = []; originals = new Map(); active = workflow;
      const otherId = workflow === CODING ? DRAFT : CODING;
      // `other` seeds the same org's other workflow; OTHER org starts Disabled for both.
      current = { [org]: { [workflow]: state === 'none' ? null : state === 'legacy' ? legacy() : view(1, state, workflow),
        [otherId]: other === 'none' ? null : view(1, other, otherId) }, [OTHER]: { [CODING]: view(1, 'Disabled', CODING), [DRAFT]: view(1, 'Disabled', DRAFT) } };
      definitionMode = definitions; readMode = read; mutationMode = 'ok'; lookupMode = 'ok';
    },
    setMutation(mode) { mutationMode = mode; },
    setLookup(mode) { lookupMode = mode; },
    setRead(mode) { readMode = mode; },
    setCurrent(value, slug = org, identity = active) { current[slug][identity] = copy(value); },
    current: (slug = org, identity = active) => copy(current[slug][identity]),
    view,
    pin: (identity = active) => latestPin(identity),
    release() { const values = held.splice(0); values.forEach(f => f()); },
    releaseOne() { held.shift()?.(); },
    releaseLookup() { const values = heldLookups.splice(0); values.forEach(f => f()); },
    releaseReads() { const values = heldReads.splice(0); values.forEach(f => f()); },
    heldCount: () => held.length,
    heldReadCount: () => heldReads.length,
    handle(req, res, path, row) {
      if (path === '/api/v1/orgs') { json(res, 200, { orgs: [org, OTHER].map(slug => ({ slug, root: `/private/${slug}` })), broken: [] }); return true; }
      if (/\/runtime\/workflow-setup\/orgs\//.test(path)) {
        json(res, 200, { format: 'workflow-setup-status@1', org_slug: org, state: 'installed_verified', reason: 'registered',
          attempt_time: null, backup_path: null, writer_blockers: null, integrity_report: null }); return true;
      }
      const match = path.match(/^\/api\/v1\/orgs\/([^/]+)\/(.*)$/);
      if (!match || ![org, OTHER].includes(match[1])) return false;
      const [, slug, leaf] = match;
      if (subtasks.active && subtasks.handle(req, res, leaf)) return true;
      if (grouping.active && grouping.handle(req, res, leaf)) return true;
      if (leaf === 'jobs' || leaf === 'jobs/') { json(res, 200, {jobs:[], next_cursor:null}); return true; }
      if (leaf === 'agents') { json(res, 200, { agents: seed.agents.map(agent => ({ ...baseAgent, ...agent })) }); return true; }
      if (seed.refusal_task && leaf === 'tasks/TASK-terminal') {
        json(res, 200, { ...seed.refusal_task, workflow_presentation: { task_ids: ['TASK-terminal'], carrier_task_ids: [], step_task_ids: [], parent_task_id: null, is_step: false, is_carrier: false } }); return true;
      }
      if (seed.refusal_task && leaf === 'tasks/TASK-terminal/cancel' && req.method === 'POST') {
        json(res, 409, { detail: { code: 'sequential_cancellation_reconciliation_required',
          cause: 'root_journal_exhausted', journal_bytes: 579 } }); return true;
      }
      if (seed.paging) {
        const taskId = seed.paging.task.id;
        if (leaf === `tasks/${taskId}`) {
          json(res, 200, { workflow_presentation: { task_ids: [taskId], carrier_task_ids: [], step_task_ids: [], parent_task_id: null, is_step: false, is_carrier: false }, task: { ...seed.paging.task, task_id: taskId }, results: [], audit_log: [],
            revisit_chain: [], direct_revisits: [], predecessor_prior_status: null, active_chain: null,
            superseded_by_task_id: null, work_status: null, escalation_reason: null }); return true;
        }
        const taskList = leaf === `tasks/${taskId}/sequential-workflows`;
        if (leaf === 'workflows/sequential/views/v2/runs' || taskList) {
          const cursor = new URL(req.url, 'http://private').searchParams.get('cursor');
          const value = copy(cursor ? seed.paging.last : seed.paging.first);
          value.org_slug = slug;
          if (taskList) { value.format = 'workflow-sequential-task-runs@2'; value.task_id = taskId; }
          const finish = () => json(res, 200, value);
          if (readMode === 'hold' || readMode === 'hold-last' && cursor) heldReads.push(finish);
          else if (readMode === 'denied' || readMode === 'denied-last' && cursor) fail(res, 403, 'synthetic_denied');
          else finish();
          return true;
        }
      }
      const pagingRun = [...(seed.paging?.first.runs ?? []), ...(seed.paging?.last.runs ?? [])].find(run => leaf === `workflows/sequential/views/v2/runs/${run.id}`);
      if (pagingRun) {
        const definition = seed.definitions.definitions.find(d => d.id === pagingRun.definition_id)
          ?? seed.definitions.definitions.find(d => d.pin.identity === pagingRun.definition.identity && d.pin.version === pagingRun.definition.version)
          ?? seed.definitions.definitions.find(d => d.pin.compiler === 'workflow-sequential-compiler@2');
        json(res, 200, {format:'workflow-sequential-run-view@2',org_slug:slug,run:pagingRun,
          definition_json:JSON.stringify({...JSON.parse(definition.definition_json),identity:pagingRun.definition.identity,version:pagingRun.definition.version}),request:'Synthetic cursor run detail',inputs:[],assignments:[],controls:[],native_cancellations:[],visits:[],outputs:[]}); return true;
      }
      if (!leaf.startsWith('workflows/sequential/')) return false;
      if (leaf.endsWith('/definitions')) {
        if (definitionMode === 'loading') return 'hang';
        if (definitionMode === 'denied') { fail(res, 403, 'synthetic_denied'); return true; }
        if (definitionMode === 'error') { fail(res, 503, 'synthetic_read_error'); return true; }
        const data = copy(seed.definitions ?? { format: 'workflow-sequential-definitions-view@2', storage: 'storage readable', definitions: [] });
        if (definitionMode === 'reverse') data.definitions.reverse();
        if (definitionMode === 'legacy') data.definitions = data.definitions.filter(d => d.pin.version === 2);
        if (definitionMode === 'empty') data.definitions = [];
        if (definitionMode === 'no-draft') data.definitions = data.definitions.filter(d => d.pin.identity !== DRAFT);
        // Corrupt the latest definition of the workflow under test (Coding: v3, as before).
        if (definitionMode === 'malformed') data.definitions.find(d => d.pin.identity === active && d.pin.version === latestPin(active).version).definition_json = '{"format":"unsupported"}';
        json(res, 200, data); return true;
      }
      if (leaf.endsWith('/views/v2/settings')) {
        const identity = new URL(req.url, 'http://private').searchParams.get('definition_identity');
        row.identity = identity;
        const value = copy(current[slug][identity] ?? null);
        row.readGeneration = value?.generation ?? null;
        row.responseReleased = false;
        const finish = () => {
          row.responseReleased = true;
          return value ? json(res, 200, value) : fail(res, 404, 'sequential_settings_not_found');
        };
        if (readMode === 'hold') heldReads.push(finish);
        else if (readMode === 'denied') fail(res, 403, 'synthetic_denied');
        else if (readMode === 'error') fail(res, 503, 'synthetic_read_error');
        else finish();
        return true;
      }
      if (leaf.endsWith('/operations')) {
        const key = new URL(req.url, 'http://private').searchParams.get('operation_key');
        const original = copy(originals.get(key));
        const mode = lookupMode;
        const finish = () => {
          if (mode === 'absent' || !original) return fail(res, 404, 'sequential_settings_operation_not_found');
          if (mode === 'error') return fail(res, 503, 'synthetic_lookup_error');
          if (mode === 'foreign') original.org_slug = OTHER;
          if (mode === 'key') original.operation_key = 'wrong-key';
          if (mode === 'kind') original.format = original.format.includes('admission') ? 'workflow-sequential-settings-receipt@2' : 'workflow-sequential-admission-receipt@1';
          if (mode === 'pin') original.command.definition.definition_digest = '0'.repeat(64);
          if (mode === 'body') original.command.expected_generation += 1;
          if (mode === 'metadata') original.receipt.generation += 1;
          if (mode === 'limits') original.original.snapshot.limits = { content_returns: 1, max_content_epochs: 2, max_visits: 1, max_events: 4 };
          json(res, 200, original);
        };
        if (mode === 'hold') heldLookups.push(finish); else finish();
        return true;
      }
      if (req.method === 'PUT') {
        let raw = '';
        req.on('data', chunk => { raw += chunk; });
        req.on('end', () => {
          const command = JSON.parse(raw); row.body = command; row.raw = raw;
          const mode = mutationMode;
          const finish = () => {
            if (mode === 'stale' || mode === 'key') return fail(res, 409, mode === 'stale' ? 'sequential_settings_generation_stale' : 'sequential_settings_operation_conflict');
            if (mode === 'refused') return fail(res, 422, 'sequential_definition_conflict');
            // Controlled response data only. No validity/CAS/fence decision is
            // made here; commands are asserted independently in the case below.
            const admission = command.format === 'workflow-sequential-admission@1';
            const generic = command.definition.compiler.endsWith('@2');
            const identity = command.definition.identity;
            const original = copy(current[slug][identity] || (identity === DRAFT ? { ...view(0, 'Disabled', DRAFT), id: 'browser-draft-first' } : seed.first_admission.original));
            original.format = `workflow-sequential-settings-view@${generic ? 2 : 1}`;
            original.generation = command.expected_generation + 1;
            original.id = `browser-settings-${original.generation}`;
            original.snapshot.format = `workflow-sequential-settings-storage@${generic ? 2 : 1}`;
            original.snapshot.definition = copy(command.definition);
            if (admission) original.snapshot.admission = command.admission;
            else original.snapshot.limits = copy(command.limits);
            const receipt = { format: admission ? 'workflow-sequential-admission-receipt@1' : `workflow-sequential-settings-receipt@${generic ? 2 : 1}`,
              org_slug: slug, operation_key: command.operation_key, command: copy(command),
              receipt: { format: 'workflow-sequential-settings-receipt-storage@1', operation_id: `browser-operation-${original.generation}`,
                settings_id: original.id, generation: original.generation, snapshot_digest: original.snapshot_digest }, original };
            originals.set(command.operation_key, copy(receipt)); current[slug][identity] = copy(original);
            if (mode === 'lost') { res.destroy(); return; }
            json(res, 200, mode === 'malformed' ? { ...receipt, receipt: { ...receipt.receipt, generation: -1 } } : receipt);
          };
          if (mode === 'hold-stale') held.push(() => fail(res, 409, 'sequential_settings_generation_stale'));
          else if (mode === 'hold') held.push(finish); else finish();
        });
        return true;
      }
      const run = seed.history?.find(detail => leaf.endsWith('/runs/' + detail.run.id))
        ?? (seed.refusal_run && leaf.endsWith('/runs/' + seed.refusal_run.run.id) ? seed.refusal_run : null);
      // The private exporter uses its own org slug; address this controlled
      // response to the browser org.
      if (run) {
        row.history = { id: run.run.id, outcome: run.run.terminal_outcome, assignments: copy(run.assignments) };
        json(res, 200, { ...run, org_slug: slug }); return true;
      }
      if (leaf.endsWith('/runs')) { json(res, 200, { format: 'workflow-sequential-runs-view@2', org_slug: slug, storage: 'readable', runs: [] }); return true; }
      return false;
    },
  };
  fixture.reset();
  return fixture;
}

const SELECT = role => `document.getElementById(${quote(`seqwf-role-${role}`)})`;
const BUTTON = label => `[...document.querySelectorAll('button')].find(b => b.textContent.trim() === ${quote(label)})`;
const section = id => `document.querySelector('[aria-labelledby="seqwf-setup-${id}"]')`;

export async function runWorkflowSetupCases(h, { org, fixture: f, selected = 'all' }) {
  const { openPage, closePage, evaluate, waitTrue, clickSrc, capture, check, endCase, cdp, ledger, base, tr, seedLocale, crossTabSwitch } = h;
  // PR 4: the A00.2/W01–W05 admission cases run once per workflow. Coding keeps its
  // original case IDs, screenshot names and bare URL; Draft → Review prefixes `DR-`
  // and opens `?workflow=draft-review`.
  const WFS = [{ identity: CODING, prefix: '', query: '' }, { identity: DRAFT, prefix: 'DR-', query: '?workflow=draft-review' }];
  let wf = WFS[0];
  const beginCase = (id, description) => h.beginCase(wf.prefix + id, description);
  const want = id => selected === 'all' || selected.split(',').includes(wf.prefix + id);
  const puts = from => ledger.slice(from).filter(r => r.method === 'PUT' && r.path.includes('/workflows/sequential/settings'));
  const featureReads = from => ledger.slice(from).filter(r => r.path.includes('/workflows/sequential/'));
  const label = (key, locale = 'en') => tr(locale, `seqwf.setup.${key}`);
  const button = (key, locale = 'en') => BUTTON(label(key, locale));
  const screenshotPaths = new Set();
  const locked = (key, locale = 'en') => `!${button(key, locale)} || ${button(key, locale)}.getAttribute('aria-disabled') === 'true'`;
  const text = value => `document.body.textContent.includes(${quote(value)})`;
  async function open(options = {}, { locale = 'en', theme = 'light', width = 1440, workflow = wf } = {}) {
    f.reset({ ...options, workflow: workflow.identity });
    const page = await openPage(`${base}/orgs/${org}/settings/organization${workflow.query}`, { width, height: width === 390 ? 844 : 900,
      init: `${seedLocale(locale)}\nlocalStorage.setItem('happyranch.theme', ${quote(theme)});` });
    const hasForm = !['loading','empty','malformed','error','denied'].includes(options.definitions)
      && !(options.definitions === 'no-draft' && workflow.identity === DRAFT);
    await waitTrue(page, hasForm ? `Boolean(${section('admission')})` : `Boolean(document.querySelector('main'))`, 'setup mounted');
    if (hasForm) await waitTrue(page, `!(${text(tr(locale,'seqwf.loading'))})`, 'settings settled');
    // PR 4: every form case first proves which workflow's definition is on screen.
    if (hasForm && !['legacy'].includes(options.state)) check('workflow under test is shown', await evaluate(page, `${section('current')}.textContent.includes(${quote(workflow.identity)})`), true);
    return page;
  }
  async function fire(page, key, locale = 'en') {
    await clickSrc(page, button(key, locale));
  }
  async function mutation(page, key, locale = 'en') {
    const from = ledger.length; await fire(page, key, locale);
    const deadline = Date.now() + 5000;
    while (!puts(from).length && Date.now() < deadline) await pause(20);
    await pause(150); return puts(from);
  }
  // THR-424 v4: Setup lives in Settings → Organization. Navigating away uses
  // Settings → Preferences, which unmounts Setup without issuing workflow reads
  // (the old Runs sub-tab no longer exists).
  async function navigate(page, slug, view = 'setup') {
    const path = view === 'setup' ? `/orgs/${slug}/settings/organization` : `/orgs/${slug}/settings/preferences`;
    const query = view === 'setup' ? wf.query : '';
    await evaluate(page, `(() => { history.pushState({}, '', ${quote(`${path}${query}`)}); window.dispatchEvent(new PopStateEvent('popstate')); })()`);
    await waitTrue(page, `location.pathname === ${quote(path)}`, 'route change');
    await pause(250);
  }
  async function shot(page, name, meta = {}) {
    name = (wf.prefix ? 'draft-review-' : '') + name;
    const path = `${name}.png`;
    check('screenshot path is unique', screenshotPaths.has(path), false);
    screenshotPaths.add(path);
    await capture(page, name, { scope: 'ordinary-dist/shipping-provider/synthetic-api', ...meta });
  }

  const workflowButton = (key, locale = 'en') => BUTTON(label(key, locale));
  const settingsReads = (from, identity) => ledger.slice(from).filter(r => r.path.endsWith('/views/v2/settings') && r.identity === identity);
  async function chooseWorkflow(page, key, locale = 'en') {
    await clickSrc(page, workflowButton(key, locale));
    const draft = key === 'workflowDraftReview';
    await waitTrue(page, `new URLSearchParams(location.search).get('workflow') === ${quote(draft ? 'draft-review' : null)}`, 'workflow choice in URL');
    await waitTrue(page, `Boolean(${section('admission')}) && !(${text(tr(locale,'seqwf.loading'))})`, 'chosen workflow settled');
    await pause(150);
  }
  /** PR 4 new cases: two workflows on one page, one per-org send lock. */
  async function runWorkflowChoiceCases() {
    const draftWf = WFS[1], codingWf = WFS[0];
    if (want('D01')) for (const locale of ['en','zh-CN']) {
      beginCase(`D01-${locale}`, 'Draft first visit shows the Draft definition limits, then first Allow pins Draft v1');
      const from = ledger.length;
      const page = await open({ state: 'none', other: 'Allowed' }, { locale, workflow: draftWf });
      check('Draft not set up', await evaluate(page, text(tr(locale,'seqwf.setup.notConfigured'))), true);
      check('definition limits heading', await evaluate(page, text(tr(locale,'seqwf.setup.definitionLimits'))), true);
      check('definition limits incl. per-step revisions', await evaluate(page, text(tr(locale,'seqwf.setup.genericLimits',{visits:16,events:4096,recoveries:2,revisions:'draft: 2, review: 2'}))), true);
      check('Coding Allowed state does not leak into Draft', await evaluate(page, `!(${section('current')}.textContent.includes(${quote(tr(locale,'seqwf.setup.admissionAllowed'))}))`), true);
      check('only Draft settings read', [settingsReads(from, DRAFT).length > 0, settingsReads(from, CODING).length], [true, 0]);
      const rows = await mutation(page, 'allow', locale);
      check('Draft first Allow body', [rows.length, rows[0]?.body.definition, rows[0]?.body.expected_generation, rows[0]?.body.admission], [1, f.pin(DRAFT), 0, 'Allowed']);
      check('Coding settings untouched', f.current(org, CODING).generation, 1);
      await closePage(page); endCase();
    }
    if (want('D02')) {
      beginCase('D02', 'Coding unknown result locks Draft with a notice; confirmed only on Coding');
      const page = await open({ state: 'Disabled' }, { workflow: codingWf }); f.setMutation('lost');
      const original = (await mutation(page, 'allow'))[0];
      await waitTrue(page, `Boolean(document.getElementById('seqwf-setup-uncertain'))`, 'Coding uncertain');
      await chooseWorkflow(page, 'workflowDraftReview');
      check('Draft shows other-workflow lock', await waitTrue(page, text(tr('en','seqwf.setup.otherLocked',{action:label('allow'),workflow:label('workflowCoding')})), 'other lock'), true);
      check('Coding panel and key stay off Draft', await evaluate(page, `!document.getElementById('seqwf-setup-uncertain') && !(${text(original.body.operation_key)})`), true);
      check('Draft controls locked', await evaluate(page, `(${locked('allow')}) && (${locked('disable')})`), true);
      let from = ledger.length;
      await evaluate(page, `${button('allow')}.click(); ${button('disable')}.click()`); await pause(150);
      check('Draft sends nothing while Coding unresolved', puts(from).length, 0);
      await shot(page, 'draft-review-locked-by-coding-check-en-1440', { locale: 'en', viewport: '1440x900', state: 'locked by Coding' });
      await clickSrc(page, BUTTON(tr('en','seqwf.setup.otherOpen',{workflow:label('workflowCoding')})));
      await waitTrue(page, `!new URLSearchParams(location.search).has('workflow')`, 'Open Coding');
      check('Coding still holds its original', await waitTrue(page, text(original.body.operation_key), 'Coding original'), true);
      f.setLookup('ok'); await fire(page, 'check');
      check('Coding confirmed on Coding', await waitTrue(page, text(tr('en','seqwf.setup.admissionConfirmed',{generation:2})), 'Coding receipt'), true);
      from = ledger.length;
      await chooseWorkflow(page, 'workflowDraftReview');
      check('Draft unlocked with no Coding receipt', await evaluate(page, `!(${text(tr('en','seqwf.setup.admissionConfirmed',{generation:2}))}) && !(${text(original.body.operation_key)}) && !(${locked('allow')})`), true);
      check('switching sent no write', puts(from).length, 0);
      await closePage(page); endCase();
    }
    if (want('D03')) {
      beginCase('D03', 'Coding conflict is seen from Draft only as a lock; adopting on Coding unlocks Draft');
      const page = await open({ state: 'Disabled' }, { workflow: codingWf }); f.setMutation('stale');
      f.setCurrent(f.view(4, 'Allowed', CODING), org, CODING);
      await mutation(page, 'allow');
      await waitTrue(page, text(label('conflict')), 'Coding conflict');
      await chooseWorkflow(page, 'workflowDraftReview');
      check('Draft shows other-workflow lock', await waitTrue(page, text(tr('en','seqwf.setup.otherLocked',{action:label('allow'),workflow:label('workflowCoding')})), 'other lock'), true);
      check('no conflict panel on Draft', await evaluate(page, `!(${text(label('conflict'))})`), true);
      check('Draft controls locked', await evaluate(page, `(${locked('allow')}) && (${locked('disable')})`), true);
      await clickSrc(page, BUTTON(tr('en','seqwf.setup.otherOpen',{workflow:label('workflowCoding')})));
      await waitTrue(page, text(label('conflict')), 'back on Coding conflict');
      await waitTrue(page, `!(${locked('adopt')})`, 'Continue enabled after newer read');
      f.setMutation('ok'); await fire(page, 'adopt');
      await waitTrue(page, `!(${text(label('conflict'))})`, 'conflict adopted');
      await chooseWorkflow(page, 'workflowDraftReview');
      check('Draft unlocked after adoption', await evaluate(page, `!(${text(tr('en','seqwf.setup.otherLocked',{action:label('allow'),workflow:label('workflowCoding')}))}) && !(${locked('allow')})`), true);
      await closePage(page); endCase();
    }
    if (want('D04')) {
      beginCase('D04', 'switching workflow or language sends no write and keeps the choice');
      const page = await open({ state: 'Allowed', other: 'Disabled' }, { workflow: codingWf });
      const from = ledger.length;
      await chooseWorkflow(page, 'workflowDraftReview');
      check('Draft state shown', await evaluate(page, `${section('current')}.textContent.includes(${quote(tr('en','seqwf.setup.admissionDisabled'))})`), true);
      await crossTabSwitch(page, 'zh-CN', { background: true });
      check('choice kept across locale', await evaluate(page, `new URLSearchParams(location.search).get('workflow')`), 'draft-review');
      await chooseWorkflow(page, 'workflowCoding', 'zh-CN');
      check('Coding state shown in zh-CN', await evaluate(page, `${section('current')}.textContent.includes(${quote(tr('zh-CN','seqwf.setup.admissionAllowed'))})`), true);
      await crossTabSwitch(page, 'en', { background: true });
      check('no write from switching', puts(from).length, 0);
      await closePage(page); endCase();
    }
    if (want('D05')) {
      beginCase('D05', 'Draft missing from the list shows not installed; Coding unaffected');
      const page = await open({ definitions: 'no-draft' }, { workflow: draftWf });
      check('not installed text', await waitTrue(page, text(tr('en','seqwf.setup.notInstalled',{workflow:label('workflowDraftReview')})), 'not installed'), true);
      check('no admission controls', await evaluate(page, `!${section('admission')} && !${button('allow')}`), true);
      await shot(page, 'draft-review-not-installed-check-en-1440', { locale: 'en', viewport: '1440x900', state: 'not installed' });
      await chooseWorkflow(page, 'workflowCoding');
      check('Coding still offers admission', await evaluate(page, `Boolean(${button('allow')})`), true);
      await closePage(page); endCase();
    }
    if (want('D07')) for (const [locale, width] of [['en',1440],['en',390],['zh-CN',1440]]) {
      const viewport = `${width}x${width === 390 ? 844 : 900}`;
      beginCase(`D07-refused-${locale}-${width}`, 'Draft definite refusal is shown on Draft and releases the controls');
      let page = await open({ state: 'Disabled' }, { locale, width, workflow: draftWf }); f.setMutation('refused');
      await mutation(page, 'allow', locale);
      check('refusal shown', await waitTrue(page, text(tr(locale,'seqwf.setup.refused',{status:422})), 'refused'), true);
      check('controls released', await evaluate(page, `!(${locked('allow', locale)})`), true);
      await evaluate(page, `document.querySelector('[role="alert"]')?.scrollIntoView({block:'center'})`);
      await shot(page, `draft-review-refused-${locale}-${width}`, { locale, viewport, state: 'refused' });
      await closePage(page); endCase();
      beginCase(`D07-locked-${locale}-${width}`, 'Draft locked by an unresolved Coding operation');
      page = await open({ state: 'Disabled' }, { locale, width, workflow: codingWf }); f.setMutation('lost');
      await mutation(page, 'allow', locale);
      await waitTrue(page, `Boolean(document.getElementById('seqwf-setup-uncertain'))`, 'Coding uncertain');
      await chooseWorkflow(page, 'workflowDraftReview', locale);
      check('lock notice', await waitTrue(page, text(tr(locale,'seqwf.setup.otherLocked',{action:label('allow',locale),workflow:label('workflowCoding',locale)})), 'lock'), true);
      check('no horizontal overflow', await evaluate(page,'document.documentElement.scrollWidth <= innerWidth + 1'), true);
      await shot(page, `draft-review-locked-by-coding-${locale}-${width}`, { locale, viewport, state: 'locked by Coding' });
      // Closing the tab leaves durable ownership behind. Resolve the lost
      // response before the next fixture replaces the original receipt.
      await chooseWorkflow(page, 'workflowCoding', locale);
      await fire(page, 'check', locale);
      check('original confirmed before fixture reset', await waitTrue(page,
        text(tr(locale,'seqwf.setup.admissionConfirmed',{generation:2})), 'Coding receipt'), true);
      await closePage(page); endCase();
      beginCase(`D07-not-installed-${locale}-${width}`, 'Draft not installed');
      page = await open({ definitions: 'no-draft' }, { locale, width, workflow: draftWf });
      check('not installed', await waitTrue(page, text(tr(locale,'seqwf.setup.notInstalled',{workflow:label('workflowDraftReview',locale)})), 'not installed'), true);
      check('no horizontal overflow', await evaluate(page,'document.documentElement.scrollWidth <= innerWidth + 1'), true);
      await shot(page, `draft-review-not-installed-${locale}-${width}`, { locale, viewport, state: 'not installed' });
      await closePage(page); endCase();
    }
    if (want('D08')) {
      beginCase('D08', 'an observer releases a pending Coding claim only after its owner receives a definite refusal');
      const sender = await open(), observer = await open();
      const journal = quote('workflow-drafts:1:founder:' + org);
      f.setMutation('hold-stale');
      const from = ledger.length;
      const [put] = await mutation(sender, 'allow');
      check('one pending PUT', f.heldCount(), 1);
      check('other tab imports original', await waitTrue(observer, text(put.body.operation_key), 'original key'), true);
      await chooseWorkflow(observer, 'workflowDraftReview');
      check('other preset also blocked', await evaluate(observer, locked('allow')), true);
      const claim = await evaluate(sender, `localStorage.getItem(${journal})`);
      await evaluate(sender, `localStorage.removeItem(${journal})`);
      await chooseWorkflow(observer, 'workflowCoding');
      check('missing journal cannot resolve the original', await evaluate(observer, text(put.body.operation_key)), true);
      await evaluate(sender, `localStorage.setItem(${journal}, 'broken')`);
      await chooseWorkflow(observer, 'workflowDraftReview');
      check('corruption keeps both presets blocked', await evaluate(observer, locked('allow')), true);
      await evaluate(sender, `localStorage.setItem(${journal}, ${quote(claim)})`);
      f.release();
      check('sender keeps local conflict', await waitTrue(sender, text(label('conflict')), 'local conflict'), true);
      check('observer can Allow Draft after refusal', await waitTrue(observer, `!(${locked('allow')})`, 'Draft unlocked', 3000), true);
      await chooseWorkflow(observer, 'workflowCoding');
      check('observer can Allow Coding', await evaluate(observer, `!(${locked('allow')})`), true);
      check('no automatic replay', puts(from).length, 1);
      f.setMutation('ok');
      check('deliberate observer Allow dispatches once', (await mutation(observer, 'allow')).length, 1);
      check('sender still requires adoption', await evaluate(sender, text(label('conflict'))), true);
      await closePage(observer); await closePage(sender); endCase();

      beginCase('D08-remount', 'an observer away on Runs can use both presets after two settlements');
      const owner = await open(), away = await open();
      const start = ledger.length;
      f.setMutation('hold-stale');
      const [allow] = await mutation(owner, 'allow');
      check('observer imports generation 1 Allow', await waitTrue(away,
        `${text(allow.body.operation_key)} && (${locked('allow')})`, 'imported Allow'), true);
      await navigate(away, org, 'runs');
      check('observer unmounted Setup', await waitTrue(away, `!${section('admission')}`, 'left Setup'), true);
      f.setCurrent(f.view(2, 'Allowed'));
      f.release();
      check('sender can adopt generation 2 after refusal', await waitTrue(owner,
        `${text(allow.body.operation_key)} && !(${locked('adopt')})`, 'adopt generation 2'), true);
      await fire(owner, 'adopt');
      check('sender can Disable after adoption', await waitTrue(owner, `!(${locked('disable')})`, 'Disable enabled'), true);
      f.setMutation('ok');
      await mutation(owner, 'disable');
      check('sender confirms generation 3', await waitTrue(owner,
        text(tr('en','seqwf.setup.admissionConfirmed',{generation:3})), 'generation 3 receipt'), true);
      await navigate(away, org);
      check('observer reads generation 3', await waitTrue(away,
        text(tr('en','seqwf.setup.generation',{generation:3, digest:f.current().snapshot_digest.slice(0,12) + '…'})), 'current generation'), true);
      check('Coding usable on remount', await waitTrue(away,
        `!${text(allow.body.operation_key)} && !(${locked('allow')})`, 'Coding unlocked', 3000), true);
      await shot(away, 'remounted-coding');
      await chooseWorkflow(away, 'workflowDraftReview');
      check('Draft usable after both settlements', await evaluate(away, `!(${locked('allow')})`), true);
      await shot(away, 'remounted-draft');
      check('only the two deliberate Coding PUTs', puts(start).map(({ body }) =>
        [body.definition.identity, body.admission, body.expected_generation]), [[CODING, 'Allowed', 1], [CODING, 'Disabled', 2]]);
      await closePage(away); await closePage(owner); endCase();
    }
    if (want('D10')) {
      beginCase('D10', 'a delayed original receipt cannot hide a newer conflict or its adoption action');
      const sender = await open(), observer = await open();
      const from = ledger.length;
      f.setMutation('malformed');
      const [allow] = await mutation(sender, 'allow');
      check('observer imports uncertain Allow', await waitTrue(observer, text(allow.body.operation_key), 'imported Allow'), true);
      // Chrome can serialize identical outstanding GETs. Delay only delivery
      // to the observer after fetching the real fixture response.
      await evaluate(observer, `(() => {
        const fetch = window.fetch.bind(window);
        window.fetch = async (...args) => {
          const response = await fetch(...args);
          const url = new URL(response.url);
          if (url.pathname.endsWith('/settings/admission/operations')
              && url.searchParams.get('operation_key') === ${quote(allow.body.operation_key)}) {
            const value = await response.clone().json();
            window.heldGeneration = value.original.generation;
            await new Promise(resolve => { window.releaseOriginal = resolve; });
          }
          return response;
        };
      })()`);
      await fire(observer, 'check');
      check('observer original withheld', await waitTrue(observer, 'window.heldGeneration === 2', 'generation 2 held'), true);
      await fire(sender, 'check');
      check('owner confirms generation 2', await waitTrue(sender,
        text(tr('en','seqwf.setup.admissionConfirmed',{generation:2})), 'owner receipt'), true);
      check('imported fence released', await waitTrue(observer, `!${text(allow.body.operation_key)}`, 'imported fence released'), true);
      // Remount to read the committed generation while the observer GET is still pending.
      await chooseWorkflow(observer, 'workflowDraftReview');
      await chooseWorkflow(observer, 'workflowCoding');
      await waitTrue(observer, `!(${locked('disable')})`, 'Disable enabled');
      f.setMutation('hold-stale');
      const [disable] = await mutation(observer, 'disable');
      check('observer Disable uses generation 2', [disable.body.admission, disable.body.expected_generation], ['Disabled', 2]);
      f.setCurrent(f.view(3, 'Allowed'));
      f.release();
      const conflict = text(tr('en','seqwf.setup.admissionConflictBody',{generation:3, action:label('disable')}));
      const recovery = `${conflict} && ${text(disable.body.operation_key)} && !(${locked('adopt')})`;
      check('newer conflict can be adopted', await waitTrue(observer, recovery, 'adopt generation 3'), true);
      await shot(observer, 'before-old-get');
      await evaluate(observer, 'window.releaseOriginal()');
      await pause(250);
      await shot(observer, 'after-old-get');
      const preserved = await evaluate(observer, recovery);
      check('delayed receipt preserves generation 3 conflict, key and adoption', preserved, true);
      check('no implicit retry', puts(from).length, 2);
      if (preserved) {
        await fire(observer, 'adopt');
        check('explicit adoption unlocks Coding', await waitTrue(observer, `!(${locked('disable')})`, 'Coding unlocked'), true);
        await chooseWorkflow(observer, 'workflowDraftReview');
        check('explicit adoption unlocks Draft without sending', [await evaluate(observer, locked('allow')), puts(from).length], [false, 2]);
      }
      await closePage(observer); await closePage(sender); endCase();
    }
    if (want('D09')) {
      const journal = quote('workflow-drafts:1:founder:' + org);
      for (const [fault, locale, action] of [['locks','en','allow'], ['quota','zh-CN','disable'], ['corrupt','en','allow']]) {
        beginCase('D09-' + fault, 'local claim failure shows a localized no-send alert without a PUT');
        const page = await open({ state: action === 'allow' ? 'Disabled' : 'Allowed' }, { locale });
        const before = await evaluate(page, `localStorage.getItem(${journal})`);
        await evaluate(page, {
          locks: "Object.defineProperty(navigator, 'locks', {value: undefined}); true",
          quota: `const write = Storage.prototype.setItem;
            Storage.prototype.setItem = function(k,v) {
              if (k === ${journal}) throw new DOMException('quota','QuotaExceededError');
              return write.call(this,k,v);
            }; true`,
          corrupt: `localStorage.setItem(${journal}, 'broken')`,
        }[fault]);
        const from = ledger.length;
        check('action available before click', await evaluate(page, `!(${locked(action, locale)})`), true);
        await fire(page, action, locale);
        const message = locale === 'en' ? 'Nothing was sent' : '未发送请求';
        check('visible no-send alert', await waitTrue(page,
          `[...document.querySelectorAll('[role=alert]')].some(el => el.getClientRects().length && el.innerText.includes(${quote(message)}))`,
          'storage feedback', 2500), true);
        check('zero PUTs', puts(from).length, 0);
        check('journal untouched', await evaluate(page, `localStorage.getItem(${journal})`), fault === 'corrupt' ? 'broken' : before);
        await evaluate(page, `document.querySelector('[role="alert"]')?.scrollIntoView({block:'center'})`);
        await shot(page, 'setup-storage-' + fault + '-' + locale, { locale, state: fault });
        if (fault === 'corrupt') await evaluate(page, before === null ? `localStorage.removeItem(${journal})` : `localStorage.setItem(${journal}, ${quote(before)})`);
        await closePage(page); endCase();
      }
      beginCase('D09-restored', 'verified storage permits a new deliberate action');
      const page = await open();
      check('Allow dispatches once with working storage', (await mutation(page, 'allow')).length, 1);
      await closePage(page); endCase();
    }
    if (want('D06')) {
      beginCase('D06', 'a Draft result that lands while Coding is shown is filed under Draft');
      const page = await open({ state: 'Disabled' }, { workflow: draftWf }); f.setMutation('hold');
      const original = (await mutation(page, 'allow'))[0];
      await chooseWorkflow(page, 'workflowCoding');
      check('Coding shows Draft lock', await evaluate(page, text(tr('en','seqwf.setup.otherLocked',{action:label('allow'),workflow:label('workflowDraftReview')}))), true);
      f.release(); await pause(300);
      check('Draft receipt not shown on Coding', await evaluate(page, `!(${text(original.body.operation_key)}) && !(${text(tr('en','seqwf.setup.admissionConfirmed',{generation:2}))})`), true);
      await chooseWorkflow(page, 'workflowDraftReview');
      check('Draft receipt filed under Draft', await waitTrue(page, text(original.body.operation_key), 'Draft receipt'), true);
      await closePage(page); endCase();
    }
  }

  if (selected.startsWith('W08')) await runWorkflowViewCases(h, { org, fixture: f, selected });
  // THR-424 P8: workflow runs inside the task's Subtasks list.
  if (selected.startsWith('W12')) { await runSubtasksCases(h, { org, fixture: f.subtasks, selected }); return; }
  if (selected.startsWith('W09') || selected.startsWith('W10') || selected.startsWith('W11')) { await runTaskRunGroupingCases(h, { org, fixture: f, selected }); return; }
  for (wf of WFS) {
  if (want('A00.2')) {
    for (const definitions of ['mixed','reverse']) {
      beginCase(`A00.2-${definitions}`, 'latest Coding pin is selected without role editing or ABI fallback');
      const page = await open({ state: 'none', definitions });
      const rows = await mutation(page, 'allow');
      check('latest released pin', rows[0]?.body.definition, wf.identity === CODING ? f.seed.saved.command.definition : f.pin(DRAFT));
      check('admission route only', rows[0]?.path.endsWith('/settings/admission'), true);
      await closePage(page); endCase();
    }
    for (const definitions of ['malformed','empty']) {
      beginCase(`A00.2-${definitions}`, 'bad/absent definitions have no working mutation');
      const page = await open({ definitions });
      check('visible unavailable text', await waitTrue(page, text(tr('en', definitions === 'empty' ? 'seqwf.definitionsEmpty' : 'seqwf.defUnparsed')), 'visible definition state'), true);
      check('no role editor or Save', await evaluate(page, `!${SELECT('developer')} && !${button('save')}`), true);
      await closePage(page); endCase();
    }
  }
  if (want('W01')) {
    for (const locale of ['en','zh-CN']) for (const width of [1440,390]) {
    beginCase(`W01-${locale}-${width}`, 'first Allow without Save, followed by Disable at confirmed CAS');
    const from = ledger.length, page = await open({ state:'none' }, {locale,width});
    // THR-424 v4: Setup is hosted in Settings → Organization, whose own fields read the roster
    // when it mounts. Measure only what follows that mount, so any roster read Setup's
    // Allow/Disable adds is counted on its own.
    await pause(250);
    const mounted = ledger.length;
    check('no role picker, Save or Discard', await evaluate(page, `!document.querySelector('select') && !${button('save',locale)} && !${button('discard',locale)}`), true);
    const allow = await mutation(page, 'allow', locale);
    check('one first admission', allow.length, 1);
    check('closed action-only keys', Object.keys(allow[0]?.body || {}).sort(), ['admission','definition','expected_generation','format','operation_key']);
    check('no Save prerequisite', [allow[0]?.body.expected_generation,allow[0]?.body.admission], [0,'Allowed']);
    check('confirmed first generation rendered', await waitTrue(page,text(tr(locale,'seqwf.setup.admissionConfirmed',{generation:1})),'first receipt'),true);
    await evaluate(page, `document.getElementById('seqwf-setup-receipt')?.scrollIntoView({block:'center'})`);
    await shot(page,`setup-first-allow-${locale}-${width}`,{locale,viewport:`${width}x${width===390?844:900}`,state:'first Allow confirmed'});
    const disable = await mutation(page, 'disable', locale);
    check('Disable uses confirmed generation',[disable.length,disable[0]?.body.expected_generation,disable[0]?.body.admission],[1,1,'Disabled']);
    check('Setup Allow/Disable add no agent roster read', ledger.slice(mounted).filter(r=>r.path.endsWith('/agents')), []);
    await closePage(page); endCase();
    }
    // Draft → Review has one released version, so an older saved version cannot exist (N/A).
    if (wf.identity === CODING) {
    beginCase('W01-legacy','different saved definition requires cap review');
    const legacy = await open({state:'legacy'}), before = ledger.length;
    await fire(legacy,'allow');
    check('different pin stays blocked', [await evaluate(legacy,locked('allow')),puts(before).length], [true,0]);
    check('old release distinguished',await evaluate(legacy,text(tr('en','seqwf.setup.versionMismatch',{version:2}))),true);
    await closePage(legacy); endCase();
    }
  }
  if (want('W02')) {
    for (const first of ['allow','disable']) {
      beginCase(`W02-${first}`, 'same-turn shared fence survives unmount and isolates org completion');
      const page = await open({ state: first === 'disable' ? 'Allowed' : 'Disabled' }); f.setMutation('hold');
      const from = ledger.length;
      await evaluate(page, `(() => { const first=${button(first)}, allow=${button('allow')}, disable=${button('disable')}; first.click(); first.click(); allow.click(); disable.click(); first.dispatchEvent(new KeyboardEvent('keydown', { key:'Enter', bubbles:true })); first.dispatchEvent(new KeyboardEvent('keyup', { key:'Enter', bubbles:true })); })()`);
      await waitTrue(page, text(label('sending')), 'sending fence');
      check('pending badge names the original action', await evaluate(page, text(tr('en','seqwf.setup.admissionLocked',{action:label(first)}))), true);
      check('pending admission never uses the Save lock', await evaluate(page, `!(${text(label('locked'))})`), true);
      check('same-turn actions send once', puts(from).length, 1);
      const original = copy(puts(from)[0]);
      for (const key of ['allow','disable']) check(`${key} locked`, await evaluate(page, locked(key)), true);
      await evaluate(page, `${button('allow')}.focus()`);
      for (const type of ['keyDown','keyUp']) await cdp.send('Input.dispatchKeyEvent', { type, key:'Enter', code:'Enter', windowsVirtualKeyCode:13, nativeVirtualKeyCode:13, ...(type==='keyDown'?{text:'\r'}:{}) },page.sessionId);
      check('trusted keyboard activation also stays fenced',puts(from).length,1);
      await navigate(page, org, 'runs'); await navigate(page, org);
      check('pending original survives pane unmount', await waitTrue(page, text(original.body.operation_key), 'original key'), true);
      await navigate(page, OTHER);
      await fire(page, 'allow'); await pause(150);
      check('other org has its own pending action', puts(from).filter(r => r.path.includes(`/${OTHER}/`)).length, 1);
      // Release A only while B remains pending; the fixture captures requests in order.
      f.releaseOne(); await pause(250);
      check('A key never appears in B', await evaluate(page, `!(${text(original.body.operation_key)})`), true);
      check('A completion cannot release B fence',await evaluate(page,locked('allow')),true);
      f.release(); await pause(100);
      await navigate(page, org);
      check('A completion returns to its own org', await waitTrue(page, text(tr('en','seqwf.setup.admissionConfirmed',{generation:2})), 'own receipt'), true);
      check('one mutation in originating org', puts(from).filter(r => r.path.includes(`/${org}/`)).length, 1);
      check('original kind/body/key unchanged', puts(from)[0].body, original.body);
      await closePage(page); endCase();
    }
  }
  if (want('W03')) {
    for (const first of ['allow','disable']) for (const refusal of ['stale','key']) {
      beginCase(`W03-${first}-${refusal}`, 'cross-action conflict requires explicit adoption and retains generation floor');
      const page = await open({state:first==='disable'?'Allowed':'Disabled'}); f.setMutation(refusal);
      const newer = f.view(4, first==='allow'?'Allowed':'Disabled'); f.setCurrent(newer);
      const rows = await mutation(page, first);
      check('original refused basis is one', rows[0]?.body.expected_generation, 1);
      check('conflict visible', await waitTrue(page, text(label('conflict')), 'conflict'), true);
      check('conflict recovery names the original operation',await waitTrue(page,text(tr('en','seqwf.setup.admissionConflictBody',{generation:4,action:label(first)})),'operation-specific conflict'),true);
      if (first === 'allow') check('admission adoption asks to retry Allow',await evaluate(page,text(tr('en','seqwf.setup.admissionAdoptHelp',{action:label(first)}))),true);
      const from = ledger.length;
      await evaluate(page, `${button('allow')}.click(); ${button('disable')}.click()`);
      check('other action cannot escape conflict', puts(from).length, 0);
      check('original conflict action retained',await evaluate(page,text(rows[0].body.operation_key)),true);
      f.setMutation('ok'); await fire(page, 'adopt');
      const next = await mutation(page, first === 'allow' ? 'disable' : 'allow');
      check('explicit adoption uses independently read CAS', next[0]?.body.expected_generation, 4);
      // An own receipt (g5) must outrank a later current read returning old g2.
      f.setCurrent(f.view(2));
      await navigate(page, org, 'runs'); await navigate(page, org);
      await waitTrue(page, `Boolean(${section('admission')})`, 'returned setup');
      const floor = await mutation(page, first === 'allow' ? 'allow' : 'disable');
      check('late older current never lowers own commit floor', floor[0]?.body.expected_generation, 5);
      await closePage(page); endCase();
    }
  }
  if (want('W03') || want('W03-inflight')) {
    for (const action of ['disable','allow']) {
      beginCase(`W03-inflight-${action}`, 'older current GET stays held across own receipt and cannot lower committed admission CAS');
      const page = await open({state:action==='disable'?'Allowed':'Disabled'});
      f.setCurrent(f.view(2,action==='disable'?'Allowed':'Disabled')); await crossTabSwitch(page,'en');
      check('cached current starts at g2',await waitTrue(page,`${section('current')}.textContent.includes('Generation 2 ·')`,'cached g2'),true);

      const older = f.view(1); f.setCurrent(older);
      f.setRead('hold');
      const from = ledger.length;
      await crossTabSwitch(page,'en'); // Existing foreground refresh starts the older current GET.
      const oldRead = ledger.slice(from).find(r => r.path.endsWith('/views/v2/settings'));
      check('older g1 current GET is already held before mutation',[f.heldReadCount(),oldRead?.readGeneration,oldRead?.responseReleased],[1,1,false]);
      f.setMutation('hold');
      const rows = await mutation(page,action);
      check('own mutation starts from cached g2',rows[0]?.body.expected_generation,2);
      f.releaseOne();
      // Invalidation may cancel/reissue the original GET. Keep that refetch stale
      // too: an up-to-date response must not mask a missing committed floor.
      f.setCurrent(older);
      check('own g3 receipt arrives before releasing older GET',await waitTrue(page,text(tr('en','seqwf.setup.admissionConfirmed',{generation:3})),'own committed receipt'),true);
      check('original older GET still unreleased after receipt',oldRead?.responseReleased,false);
      const deadline = Date.now() + 5000;
      while (f.heldReadCount() < 2 && Date.now() < deadline) await pause(20);
      check('original and invalidation refetch remain stale and held',ledger.slice(from).filter(r => r.path.endsWith('/views/v2/settings')).map(r => [r.readGeneration,r.responseReleased]),[[1,false],[1,false]]);
      f.setRead('ok'); f.releaseReads();
      check('original older response is now released',oldRead?.responseReleased,true);
      check('shipping UI observes stale current separately from own receipt',await waitTrue(page,text(label('currentOlder')),'older current after own receipt'),true);
      await pause(150);
      check('original action/key remains visible',await evaluate(page,text(rows[0].body.operation_key)),true);
      f.setMutation('ok');
      const next = await mutation(page,action==='allow'?'disable':'allow');
      check('next admission never regresses below committed g3',next[0]?.body.expected_generation,3);
      await closePage(page); endCase();
    }
  }
  if (want('W04')) {
    for (const action of ['allow','disable']) for (const failure of ['lost','malformed']) {
      beginCase(`W04-${action}-${failure}`, 'uncertain custody resolves only the exact original operation');
      const page = await open({ state: action === 'disable' ? 'Allowed' : 'Disabled' }); f.setMutation(failure);
      const original = (await mutation(page, action))[0];
      check('unknown outcome visible', await waitTrue(page, `Boolean(document.getElementById('seqwf-setup-uncertain'))`, 'uncertain'), true);
      check('uncertain badge names the original action',await evaluate(page,text(tr('en','seqwf.setup.admissionLocked',{action:label(action)}))),true);
      check('uncertain admission never uses the Save lock',await evaluate(page,`!(${text(label('locked'))})`),true);
      await navigate(page, OTHER);
      check('uncertain original never enters another org',await evaluate(page,`!(${text(original.body.operation_key)})`),true);
      await navigate(page,org);
      check('uncertain original survives org round trip',await waitTrue(page,text(original.body.operation_key),'original org custody'),true);
      const from = ledger.length;
      await evaluate(page, `${button('allow')}.click(); ${button('disable')}.click()`);
      check('uncertain actions cannot mutate', puts(from).length, 0);
      for (const mode of ['absent','error','foreign','key','kind','pin','body','metadata','limits']) {
        f.setLookup(mode); await fire(page, 'check');
        await waitTrue(page, `Boolean(${button('check')})`, 'lookup finished'); await pause(150);
        check(`${mode} lookup retains original custody`, await evaluate(page, `Boolean(document.getElementById('seqwf-setup-uncertain')) && ${text(original.body.operation_key)}`), true);
      }
      // Newer current is a distinct input, never a replacement original.
      f.setCurrent(f.view(9,'Disabled'));
      await navigate(page, org, 'runs'); await navigate(page, org);
      check('uncertain body/key survives remount', await waitTrue(page, text(original.body.operation_key), 'restored original'), true);
      f.setLookup('ok'); await fire(page, 'check');
      check('exact original releases custody', await waitTrue(page, `!document.getElementById('seqwf-setup-uncertain')`, 'confirmed original'), true);
      check('only original-kind GETs while uncertain', ledger.slice(from).filter(r => r.method === 'GET' && r.path.endsWith('/operations')).every(r => r.path.endsWith('/settings/admission/operations')), true);
      check('no automatic mutation/retry', puts(from).length, 0);
      check('original result is separate from newer current', await evaluate(page, text(tr('en','seqwf.setup.currentNewer'))), true);
      await closePage(page); endCase();
    }
    beginCase('W04-late-refusal', 'late original success after access refusal stays refused');
    const page = await open(); f.setMutation('lost'); await mutation(page,'allow');
    await waitTrue(page, `Boolean(document.getElementById('seqwf-setup-uncertain'))`, 'uncertain');
    f.setLookup('hold'); await fire(page,'check');
    f.setRead('denied'); await navigate(page,org,'runs'); await navigate(page,org);
    check('sibling read refusal hides protected form', await waitTrue(page, text(tr('en','seqwf.denied')), 'access refused'), true);
    f.releaseLookup(); await pause(250);
    check('late original cannot expose protected defaults', await evaluate(page, `!${section('admission')}`), true);
    f.setRead('ok'); await navigate(page,org,'runs'); await navigate(page,org);
    check('fresh access still has original custody', await waitTrue(page, `Boolean(document.getElementById('seqwf-setup-uncertain'))`, 'custody after access return'), true);
    await closePage(page); endCase();
  }
  if (want('W05')) {
    for (const locale of ['en','zh-CN']) for (const theme of ['light','dark']) for (const width of [1440,390]) {
      for (const state of ['Disabled','Allowed','none','loading','empty','error','denied','pending','conflict','uncertain','lookup-absent','lookup-error','lookup-confirmed']) {
        beginCase(`W05-${locale}-${theme}-${width}-${state}`, 'localized setup state, control bounds and screenshot');
        const options = ['loading','empty','error','denied'].includes(state) ? { definitions: state } : { state: state === 'none' ? 'none' : state === 'Allowed' ? 'Allowed' : 'Disabled' };
        const page = await open(options, { locale, theme, width });
        if (['pending','conflict','uncertain'].includes(state) || state.startsWith('lookup-')) {
          f.setMutation({pending:'hold',conflict:'stale',uncertain:'lost'}[state] || 'lost');
          if (state === 'conflict') f.setCurrent(f.view(4,'Allowed'));
          await fire(page,'allow',locale);
          await waitTrue(page, text(tr(locale,state === 'pending' ? 'seqwf.setup.sending' : state === 'conflict' ? 'seqwf.setup.conflict' : 'seqwf.setup.uncertain')), 'requested action state');
          if (state.startsWith('lookup-')) {
            f.setLookup(state==='lookup-absent'?'absent':state==='lookup-error'?'error':'ok');
            await fire(page,'check',locale);
          }
        }
        const expected = { loading:'seqwf.loading',empty:'seqwf.definitionsEmpty',error:'seqwf.error',denied:'seqwf.denied',none:'seqwf.setup.notConfigured',Disabled:'seqwf.setup.admissionDisabled',Allowed:'seqwf.setup.admissionAllowed',pending:'seqwf.setup.sending',conflict:'seqwf.setup.conflict',uncertain:'seqwf.setup.uncertain','lookup-absent':'seqwf.setup.lookupAbsent','lookup-error':'seqwf.setup.lookupError','lookup-confirmed':'seqwf.setup.admissionConfirmed' }[state];
        check('owned state text translated', await waitTrue(page,text(tr(locale,expected,{generation:2})), 'localized state'), true);
        if (['pending','uncertain','lookup-absent','lookup-error'].includes(state)) {
          check('localized admission lock names Allow',await evaluate(page,text(tr(locale,'seqwf.setup.admissionLocked',{action:label('allow',locale)}))),true);
          check('localized admission lock never claims Save',await evaluate(page,`!(${text(label('locked',locale))})`),true);
        }
        if (state === 'conflict') {
          check('localized conflict asks to re-read and retry Allow',await evaluate(page,text(tr(locale,'seqwf.setup.admissionConflictBody',{generation:4,action:label('allow',locale)}))),true);
          check('localized adoption retries Allow using current generation',await evaluate(page,text(tr(locale,'seqwf.setup.admissionAdoptHelp',{action:label('allow',locale)}))),true);
          check('localized admission conflict never asks to save again',await evaluate(page,`!document.body.textContent.includes(${quote(locale === 'en' ? 'before saving again' : '再次保存前')})`),true);
        }
        check('locale and theme', await evaluate(page,'[document.documentElement.lang,document.documentElement.dataset.theme]'), [locale,theme]);
        check('no document horizontal overflow', await evaluate(page,'document.documentElement.scrollWidth <= innerWidth + 1'),true);
        const target = state.startsWith('lookup-') ? state==='lookup-confirmed'?'#seqwf-setup-receipt':'#seqwf-setup-uncertain' : ['pending','conflict','uncertain'].includes(state) ? state === 'pending' ? `[role="status"]` : state === 'uncertain' ? '#seqwf-setup-uncertain' : '[role="alert"]' : ['Disabled','Allowed','none'].includes(state) ? '#seqwf-setup-admission' : 'main';
        await evaluate(page, `document.querySelector(${quote(target)})?.scrollIntoView({block:'center'})`);
        if (['Disabled','Allowed','none'].includes(state)) {
          await evaluate(page,`${section('current')}.scrollIntoView({block:'start'})`);
          await shot(page,`setup-current-${locale}-${theme}-${width}-${state}`,{locale,theme,viewport:`${width}x${width===390?844:900}`,state});
          for (const key of ['allow','disable']) {
            const geometry = await evaluate(page, `(() => { const el=${button(key,locale)}; el.scrollIntoView({block:'center'}); const r=el.getBoundingClientRect(); el.focus(); const hit=document.elementFromPoint(r.left+r.width/2,r.top+r.height/2); return { bounds:r.left>=0&&r.right<=innerWidth+1&&r.top>=0&&r.bottom<=innerHeight+1, focus:el.disabled||document.activeElement===el, hit:hit===el||el.contains(hit) }; })()`);
            check(`${key} reachable and focusable`,geometry,{bounds:true,focus:true,hit:true});
            if (await evaluate(page, locked(key, locale))) {
              const from = ledger.length;
              await fire(page, key, locale);
              for (const type of ['keyDown','keyUp']) await cdp.send('Input.dispatchKeyEvent', { type, key:'Enter', code:'Enter', windowsVirtualKeyCode:13, nativeVirtualKeyCode:13, ...(type==='keyDown'?{text:'\r'}:{}) },page.sessionId);
              await evaluate(page, `${button(key,locale)}.click()`);
              await pause(150);
              check(`${key} blocked pointer/keyboard/programmatic activation sends nothing`, puts(from).length, 0);
            }
          }
        }
        await shot(page,`setup-${locale}-${theme}-${width}-${state}`,{locale,theme,viewport:`${width}x${width===390?844:900}`,state});
        f.release(); await closePage(page); endCase();
      }
    }
  }
  if (want('W05') || want('W05-switch')) {
    for (const theme of ['light','dark']) for (const width of [1440,390]) {
    beginCase(`W05-switch-${theme}-${width}`, 'locale preserves action focus and uncertain original without feature HTTP');
    const page = await open({}, {theme,width}); f.setMutation('lost');
    const original=(await mutation(page,'allow'))[0];
    await waitTrue(page,`Boolean(document.getElementById('seqwf-setup-uncertain'))`,'uncertain');
    await evaluate(page,`(() => { window.__workflowControl=${button('check')}; ${button('check')}.focus(); window.__workflowFocus=document.activeElement; window.__workflowVisibility=[]; document.addEventListener('visibilitychange',()=>window.__workflowVisibility.push(document.visibilityState)); return true; })()`);
    // Control: unchanged locale with foreground tab activation causes the existing
    // window-focus refresh. Keep it separate from the real background storage event.
    const controlFrom=ledger.length;
    await crossTabSwitch(page,'en');
    check('same-locale foreground control refreshes only current projections',featureReads(controlFrom).map(r=>[r.method,r.path]).sort(),[
      ['GET',`/api/v1/orgs/${org}/workflows/sequential/views/v2/definitions`],
      ['GET',`/api/v1/orgs/${org}/workflows/sequential/views/v2/settings`],
    ]);
    await evaluate(page,`(() => { window.__workflowVisibility=[]; return true; })()`);
    for (const locale of ['zh-CN','en']) {
      const from=ledger.length; await crossTabSwitch(page,locale,{background:true});
      check(`${locale} isolates locale from window-focus refresh`,await evaluate(page,`[document.visibilityState,window.__workflowVisibility]`),['visible',[]]);
      check(`${locale} creates zero feature reads/mutations`,featureReads(from).length,0);
      check(`${locale} retains control/draft/focus`,await evaluate(page,`${button('check',locale)}===window.__workflowControl && document.activeElement===window.__workflowFocus`),true);
      check(`${locale} retains original operation`,await evaluate(page,text(original.body.operation_key)),true);
    }
    await closePage(page); endCase();
    }
  }
  }
  wf = WFS[0];
  await runWorkflowChoiceCases();
  if (want('W06')) {
    beginCase('W06-history-fixture', 'baseline-produced finished run exports are available');
    check('baseline history exports present',f.seed.history?.length,4);
    check('history run routes are unique',new Set(f.seed.history.map(detail => detail.run.id)).size,4);
    check('both cancelled exports present',f.seed.history.filter(detail => detail.run.terminal_outcome === 'cancelled').length,2);
    endCase();
    for (const locale of ['en','zh-CN']) for (const width of [1440,390]) for (const detail of f.seed.history) {
      beginCase(`W06-${locale}-${width}-${detail.run.id}`, 'historical assignments render independently of current role-free settings');
      f.reset();
      const from = ledger.length;
      const page = await openPage(`${base}/orgs/${org}/workflows/runs/${detail.run.id}`, {width,height:width===390?844:900,init:seedLocale(locale)});
      check('assignments fetched',await waitTrue(page,`Boolean(document.getElementById('seqwf-v2-assignments'))`,'assignments fetched'),true);
      check('selected history record served',ledger.slice(from).filter(row => row.path.endsWith(`/views/v2/runs/${detail.run.id}`)).map(row => row.history),
        [{ id: detail.run.id, outcome: detail.run.terminal_outcome, assignments: detail.assignments }]);
      for (const assignment of detail.assignments) {
        const expected = assignment.role==='author' || assignment.role==='developer' ? 's3_author' : assignment.role==='reviewer' ? 's3_review' : assignment.role==='qa' ? 's3_alt' : 's3_manager';
        check('baseline principal and org origin',[assignment.principal,assignment.principal_source],[expected,'org']);
        check('actual node/role/principal displayed',await evaluate(page,`(() => { const el=document.getElementById('seqwf-v2-assignments')?.parentElement; return Boolean(el) && ${quote([assignment.node_id,assignment.role,expected])}.every(v=>el.textContent.includes(v)); })()`),true);
      }
      check('historical org source label',await evaluate(page,text(tr(locale,'seqwf.v2.source.org'))),true);
      check('no horizontal overflow',await evaluate(page,'document.documentElement.scrollWidth <= innerWidth+1'),true);
      await evaluate(page,`document.getElementById('seqwf-v2-assignments')?.scrollIntoView({block:'start'})`);
      await shot(page,`run-assignments-${locale}-${width}-${detail.run.id}`,{locale,viewport:`${width}x${width===390?844:900}`,outcome:detail.run.terminal_outcome});
      await closePage(page); endCase();
    }
  }
  if (want('W07')) {
    for (const locale of ['en', 'zh-CN']) for (const width of [1440, 390]) {
      beginCase('W07-' + locale + '-' + width, 'temporary run refusal and cancel cause in existing views');
      f.reset();
      const page = await openPage(base + '/orgs/' + org + '/workflows/runs/' + f.seed.refusal_run.run.id,
        { width, height: width === 390 ? 844 : 900, init: seedLocale(locale) });
      check('latest diagnostic shown', await waitTrue(page, text(tr(locale, 'seqwf.refusal.latest')), 'run diagnostic'), true);
      check('closed cause shown', await evaluate(page, text(tr(locale, 'seqwf.refusal.historyInvalid'))), true);
      check('run has no horizontal overflow', await evaluate(page, 'document.documentElement.scrollWidth <= innerWidth+1'), true);
      await shot(page, 'run-refusal-' + locale + '-' + width, { locale, width });
      await closePage(page);
      const task = await openPage(base + '/orgs/' + org + '/tasks/TASK-terminal',
        { width, height: width === 390 ? 844 : 900, init: seedLocale(locale) });
      const cancelAction = BUTTON(tr(locale, 'tasks.detail.cancel'));
      check('cancel action enabled', await waitTrue(task, 'Boolean(' + cancelAction + ') && !(' + cancelAction + ').disabled', 'cancel action'), true);
      await evaluate(task, cancelAction + '.focus()');
      check('original cancel action focused', await evaluate(task, 'document.activeElement === (' + cancelAction + ')'), true);
      for (const type of ['keyDown', 'keyUp']) await cdp.send('Input.dispatchKeyEvent', {
        type, key: 'Enter', code: 'Enter', windowsVirtualKeyCode: 13, nativeVirtualKeyCode: 13,
        ...(type === 'keyDown' ? { text: '\r' } : {}),
      }, task.sessionId);
      check('cancel dialog opened', await waitTrue(task, "Boolean(document.querySelector('[role=dialog] textarea'))", 'cancel dialog'), true);
      check('cancel dialog animation finished', await waitTrue(task,
        "Array.from(document.querySelector('[role=dialog]').getAnimations({subtree:true})).every(a => a.playState === 'finished')", 'cancel dialog animation'), true);
      await evaluate(task, "document.querySelector('[role=dialog] textarea').focus()");
      check('rationale field focused', await evaluate(task, "document.activeElement === document.querySelector('[role=dialog] textarea')"), true);
      await cdp.send('Input.insertText', { text: 'Synthetic preserved rationale' }, task.sessionId);
      check('rationale entered', await waitTrue(task,
        "document.querySelector('[role=dialog] textarea').value === 'Synthetic preserved rationale'", 'typed rationale'), true);
      const confirm = "Array.from(document.querySelectorAll('[role=dialog] button')).find(b => b.textContent.trim() === " + quote(tr(locale, 'tasks.dialog.cancel.confirm')) + ")";
      await evaluate(task, confirm + '.focus()');
      check('cancel confirmation focused', await evaluate(task, 'document.activeElement === (' + confirm + ')'), true);
      const from = ledger.length;
      for (const type of ['keyDown', 'keyUp']) await cdp.send('Input.dispatchKeyEvent', {
        type, key: 'Enter', code: 'Enter', windowsVirtualKeyCode: 13, nativeVirtualKeyCode: 13,
        ...(type === 'keyDown' ? { text: '\r' } : {}),
      }, task.sessionId);
      await waitTrue(task, text(tr(locale, 'seqwf.refusal.rootJournal')), 'cancel cause');
      check('one original cancel request', ledger.slice(from).filter(r => r.method === 'POST' && r.path.endsWith('/cancel')).length, 1);
      check('cancel byte count shown', await evaluate(task, text('579')), true);
      check('rationale preserved', await evaluate(task, "document.querySelector('[role=dialog] textarea').value"), 'Synthetic preserved rationale');
      check('task has no horizontal overflow', await evaluate(task, 'document.documentElement.scrollWidth <= innerWidth+1'), true);
      await shot(task, 'cancel-refusal-' + locale + '-' + width, { locale, width });
      await evaluate(task, "(() => { window.__refusalDraft = document.querySelector('[role=dialog] textarea'); window.__refusalDialog = document.querySelector('[role=dialog]'); window.__refusalDraft.focus(); window.__refusalDraft.setSelectionRange(2,9); })()");
      for (const next of [locale === 'en' ? 'zh-CN' : 'en', locale]) {
        const switchFrom = ledger.length;
        await crossTabSwitch(task, next, { background: true });
        await waitTrue(task, text(tr(next, 'seqwf.refusal.rootJournal')), 'translated cancel cause');
        check('locale creates no API request', ledger.slice(switchFrom).length, 0);
        check('locale preserves dialog, draft, focus and selection', await evaluate(task,
          "document.querySelector('[role=dialog]') === window.__refusalDialog && document.querySelector('[role=dialog] textarea') === window.__refusalDraft && document.activeElement === window.__refusalDraft && window.__refusalDraft.value === 'Synthetic preserved rationale' && window.__refusalDraft.selectionStart === 2 && window.__refusalDraft.selectionEnd === 9"), true);
      }

      await closePage(task); endCase();
    }
  }
  beginCase('P01-browser-boundary','setup never sends a Start or domain registration mutation');
  check('no workflow Start/Draft registration request',ledger.filter(r => r.method !== 'GET' && /\/workflows\//.test(r.path) && !/\/settings(?:\/v2|\/admission)?$/.test(r.path)),[]);
  if (selected === 'W07') check('real cancel POST exercised', ledger.some(r => r.method === 'POST' && r.path.endsWith('/cancel')), true);
  else if (selected === 'W06') check('real run detail GET exercised',ledger.some(r=>r.method==='GET'&&r.path.includes('/views/v2/runs/')),true);
  else if (selected.startsWith('W08')) check('real task paged reads and no workflow mutations',ledger.some(r=>r.path.endsWith('/sequential-workflows')&&r.search.includes('cursor='))&&!ledger.some(r=>r.method!=='GET'&&r.path.includes('/workflows/')),true);
  else check('real setup GET and mutation paths exercised',ledger.some(r=>r.path.endsWith('/views/v2/definitions'))&&ledger.some(r=>r.method==='PUT'),true);
  endCase();
}
