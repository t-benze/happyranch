import { taskResponse } from './task-run-read-fixture.mjs';
/** THR-436 PR 3 (W13): retained Draft → Review history after the preset left Setup and
 * authoring. Run detail and task rows use the baseline-produced `pinned_assignment_history`
 * export (authenticated stored runs, not catalog data), re-addressed to one synthetic
 * initiating task. Authoring reads are refused and must not be requested at all.
 * Controlled HTTP stimuli only; native classification is checked by the S7a keepers. */
const clone = structuredClone;
const quote = JSON.stringify;
const DRAFT = 'release/happyranch/draft-review';
const CODING = 'release/happyranch/coding';

export function createRunHistoryFixture(seed, org) {
  const source = 'TASK-601';
  const tasks = new Map();
  const task = (id, parent, agent, status = 'completed', brief = 'Synthetic task') => ({ task_id: id, parent_task_id: parent, assigned_agent: agent,
    status, brief, team: 'engineering', block_kind: null, created_at: '2026-12-11T08:00:00+00:00', updated_at: '2026-12-11T08:01:00+00:00', closed_at: null,
    cancelled_at: null, revisit_of_task_id: null, session_timeout_seconds: null });
  let details = [];
  // Re-address one exported detail to this task tree; visit task IDs stay the exported ones
  // (suffixed when the same export is reused) and every visit keeps its recorded fields.
  const adopt = (exported, number, suffix = '') => {
    const d = clone(exported);
    const carrier = `TASK-CARRIER-${number}`;
    d.org_slug = org;
    d.run.id += suffix; d.run.run_number = number; d.run.display_id = `RUN-${number}`; d.run.initiator_task_id = source;
    const rename = id => id + suffix;
    for (const v of d.visits) v.native.task_id = rename(v.native.task_id);
    d.run.tasks = [{ task_id: source, relationship: 'source', visit_id: null }, { task_id: carrier, relationship: 'carrier', visit_id: null },
      ...d.visits.map(v => ({ task_id: v.native.task_id, relationship: 'visit', visit_id: v.id }))];
    tasks.set(carrier, task(carrier, source, null, 'pending', 'Internal workflow placeholder'));
    for (const v of d.visits) tasks.set(v.native.task_id, task(v.native.task_id, carrier, v.native.principal, v.state === 'completed' ? 'completed' : 'cancelled', `${v.node_id} retained visit`));
    return d;
  };
  const fixture = {
    active: false, source, get details() { return details; },
    authoringRequests: 0,
    set() {
      fixture.active = true; fixture.authoringRequests = 0; tasks.clear();
      tasks.set(source, task(source, null, 's3_manager', 'in_progress', 'Retained Draft history'));
      const history = seed.history ?? [];
      const draftDone = history.find(d => d.run.definition.identity === DRAFT && d.run.terminal_outcome === 'completed');
      const codingDone = history.find(d => d.run.definition.identity === CODING && d.run.terminal_outcome === 'completed');
      const draftCancelled = history.find(d => d.run.definition.identity === DRAFT && d.run.terminal_outcome === 'cancelled');
      details = [adopt(draftDone, 1), adopt(codingDone, 2), adopt(draftCancelled, 3, '-cancelled')];
      // Held: the completed Draft run stopped at Review before its outcome (state change only).
      const held = adopt(draftDone, 7, '-held');
      const review = held.visits.at(-1);
      Object.assign(review, { state: 'held', outcome: null, destination: null, accepted_result_id: null });
      tasks.get(review.native.task_id).status = 'completed';
      held.run.state = 'held'; held.run.terminal_outcome = null; held.run.progress = null;
      held.run.hold = { event_id: 'held-synthetic', node_id: review.node_id, visit_id: review.id, cause: 'task_timed_out_without_result' };
      held.outputs = held.outputs.filter(o => o.visit_id !== review.id);
      details.splice(1, 0, held);
      // A same-name ORG workflow keeps its own pinned names and titles (never the preset's labels).
      const custom = adopt(draftDone, 9, '-org');
      custom.run.definition = { ...custom.run.definition, identity: `org/${org}/${'c'.repeat(32)}`, definition_digest: 'd'.repeat(64) };
      custom.workflow_name = 'Draft → Review';
      custom.nodes = custom.nodes.map(n => ({ ...n, title: n.node_id === 'draft' ? 'Write the brief' : 'Check the brief' }));
      details.push(custom);
    },
    handle(req, res, leaf) {
      const json = (status, body) => { res.writeHead(status, { 'content-type': 'application/json', 'cache-control': 'no-store' }); res.end(JSON.stringify(body)); };
      if (leaf.startsWith('workflows/sequential/authoring/')) { fixture.authoringRequests += 1; json(503, { detail: { code: 'synthetic_authoring_unavailable' } }); return true; }
      if (leaf === 'workflows/sequential/views/v2/runs') { json(200, { format: 'workflow-sequential-runs-view@2', org_slug: org, storage: 'readable', runs: details.map(d => d.run), next_cursor: null }); return true; }
      const run = details.find(d => leaf === `workflows/sequential/views/v2/runs/${d.run.id}`);
      if (run) { json(200, run); return true; }
      const match = leaf.match(/^tasks\/([^/]+)(.*)$/);
      if (!match) return false;
      const id = decodeURIComponent(match[1]), suffix = match[2];
      const record = tasks.get(id); if (!record) return false;
      if (suffix.startsWith('/sequential-workflows/')) {
        const response = taskResponse(details, org, id, suffix);
        if (!response) return false;
        json(200, response); return true;
      }
      if (suffix === '/sequential-workflows') {
        json(200, { format: 'workflow-sequential-task-runs@2', org_slug: org, task_id: id, storage: 'readable',
          runs: details.filter(d => d.run.tasks.some(t => t.task_id === id)).map(d => d.run), next_cursor: null }); return true;
      }
      const tree = taskId => { const r = tasks.get(taskId); return { task_id: taskId, status: r.status, brief: r.brief, assigned_agent: r.assigned_agent, output_summary: null,
        children: [...tasks.values()].filter(t => t.parent_task_id === taskId).map(t => tree(t.task_id)) }; };
      if (suffix === '/recall') { json(200, tree(id)); return true; }
      if (suffix === '') {
        const all = []; const pending = [tree(id)];
        while (pending.length) { const n = pending.pop(); all.push(n.task_id); pending.push(...n.children); }
        const isStep = record.parent_task_id?.startsWith('TASK-CARRIER-') ?? false;
        json(200, { task: record, workflow_presentation: { task_ids: all, carrier_task_ids: [...all.filter(t => t.startsWith('TASK-CARRIER-')), ...(isStep ? [record.parent_task_id] : [])],
          step_task_ids: all.filter(t => tasks.get(t)?.parent_task_id?.startsWith('TASK-CARRIER-')), parent_task_id: isStep ? source : record.parent_task_id, is_step: isStep, is_carrier: id.startsWith('TASK-CARRIER-') },
        results: [], audit_log: [], revisit_chain: [], direct_revisits: [], predecessor_prior_status: null, active_chain: null, superseded_by_task_id: null, work_status: null, escalation_reason: null });
        return true;
      }
      return false;
    },
  };
  return fixture;
}

/** W13-<locale>-<width>: task rows, step breadcrumb, held state and run detail for retained Draft runs. */
export async function runRunHistoryCases(h, { org, fixture: f, selected }) {
  const { openPage, closePage, evaluate, waitTrue, clickSrc, capture, check, beginCase, endCase, base, tr, seedLocale, ledger, crossTabSwitch } = h;
  const g = f.history;
  const cases = selected === 'W13' ? [['en', 1440], ['en', 390], ['zh-CN', 1440], ['zh-CN', 390]]
    : [[selected.includes('zh-CN') ? 'zh-CN' : 'en', Number(selected.match(/-(\d{3,4})$/)?.[1] ?? 1440)]];
  const main = `document.querySelector('main')`;
  const contains = text => `${main}.textContent.includes(${quote(text)})`;
  const overflow = `document.documentElement.scrollWidth <= innerWidth+1`;
  const writes = from => ledger.slice(from).filter(r => r.method !== 'GET');
  for (const [locale, width] of cases) {
    const viewport = `${width}x${width === 390 ? 844 : 900}`;
    const open = route => openPage(`${base}/orgs/${org}/${route}`, { width, height: width === 390 ? 844 : 900,
      init: `${seedLocale(locale)}\nlocalStorage.setItem('happyranch.theme','light');` });
    const shot = (page, name) => capture(page, `history-${name}-${locale}-${width}`, { locale, viewport, scope: 'pinned_assignment_history export re-addressed / shipping ordinary bundle' });
    const draftName = tr(locale, 'taskRuns.draftName');
    beginCase(`W13-${locale}-${width}-rows`, 'retained Draft runs keep their localized name and roles on task rows; a same-name org workflow keeps its own labels');
    g.set();
    const from = ledger.length;
    let page = await open(`tasks/${g.source}`);
    check('all five runs listed', await waitTrue(page, ['RUN-1', 'RUN-7', 'RUN-2', 'RUN-3', 'RUN-9'].map(contains).join(' && '), 'runs mounted'), true);
    const group = run => `[...document.querySelectorAll('main section[aria-labelledby]')].find(s=>s.querySelector('h3 button')?.textContent.includes(${quote(run)}))`;
    for (const run of ['RUN-1', 'RUN-7', 'RUN-3']) check(`${run} shows the localized retained Draft name`, await evaluate(page, `${group(run)}.textContent.includes(${quote(draftName)})`), true);
    check('Coding row keeps its name', await evaluate(page, `${group('RUN-2')}.textContent.includes(${quote(tr(locale, 'taskRuns.codingName', { version: 3 }))})`), true);
    check('held Draft run shows held state and its recovery explanation', await evaluate(page, `${group('RUN-7')}.textContent.includes(${quote(tr(locale, 'taskRuns.held'))}) && ${contains(tr(locale, 'taskRuns.heldOne'))}`), true);
    const toggle = run => `${group(run)}.querySelector('h3 button')`;
    for (const run of ['RUN-7', 'RUN-9']) {
      if (await evaluate(page, `${toggle(run)}.getAttribute('aria-expanded') === 'false'`)) await clickSrc(page, toggle(run));
      await waitTrue(page, `${toggle(run)}.getAttribute('aria-expanded') === 'true'`, `${run} expanded`);
    }
    check('held Draft steps use localized retained roles', await waitTrue(page,
      `${group('RUN-7')}.textContent.includes(${quote(tr(locale, 'taskRuns.roleDraft'))}) && ${group('RUN-7')}.textContent.includes(${quote(tr(locale, 'taskRuns.roleReview'))})`, 'roles'), true);
    check('same-name org workflow keeps its pinned titles', await waitTrue(page,
      `${group('RUN-9')}.textContent.includes('Write the brief') && ${group('RUN-9')}.textContent.includes('Check the brief')`, 'org titles'), true);
    if (locale === 'zh-CN') check('org workflow name stays authored text, never the preset translation', await evaluate(page, `${group('RUN-9')}.textContent.includes('Draft → Review') && !${group('RUN-9')}.textContent.includes(${quote(draftName)})`), true);
    check('no carrier shown', await evaluate(page, `!${main}.textContent.includes('TASK-CARRIER-')`), true);
    check('no horizontal overflow', await evaluate(page, overflow), true);
    await evaluate(page, `${group('RUN-7')}.scrollIntoView({block:'start'})`);
    await shot(page, 'task-rows-held');
    const localeFrom = ledger.length;
    const { localeEnd } = await crossTabSwitch(page, locale === 'en' ? 'zh-CN' : 'en', { background: true });
    check('locale switch sends no API request', ledger.slice(localeFrom, localeEnd).filter(r => r.path.startsWith('/api/')), []);
    await crossTabSwitch(page, locale, { background: true });
    await closePage(page);
    check('zero authoring requests (authoring is unavailable and unnecessary)', g.authoringRequests, 0);
    check('zero writes', writes(from), []);
    endCase();

    beginCase(`W13-${locale}-${width}-step`, 'a retained Draft step page shows the breadcrumb and run name from run data');
    const step = g.details.find(d => d.run.display_id === 'RUN-1').visits.at(-1).native.task_id;
    const stepFrom = ledger.length;
    page = await open(`tasks/${encodeURIComponent(step)}`);
    const crumb = `document.querySelector(${quote(`nav[aria-label="${tr(locale, 'taskRuns.breadcrumb')}"]`)})`;
    check('breadcrumb source › RUN-1 › Review', await waitTrue(page, `Boolean(${crumb}) && ${crumb}.textContent.includes('TASK-601') && ${crumb}.textContent.includes('RUN-1') && ${crumb}.textContent.includes(${quote(tr(locale, 'taskRuns.roleReview'))})`, 'breadcrumb'), true);
    check('part-of names the retained workflow', await evaluate(page, contains(draftName)), true);
    check('no horizontal overflow', await evaluate(page, overflow), true);
    await shot(page, 'step-breadcrumb');
    await closePage(page);
    check('zero authoring requests', g.authoringRequests, 0);
    check('zero writes', writes(stepFrom), []);
    endCase();

    beginCase(`W13-${locale}-${width}-detail`, 'retained Draft run detail renders from its stored definition');
    const detailFrom = ledger.length;
    const run = g.details.find(d => d.run.display_id === 'RUN-1');
    page = await open(`workflows/runs/${encodeURIComponent(run.run.id)}`);
    check('assignments rendered', await waitTrue(page, `Boolean(document.getElementById('seqwf-v2-assignments'))`, 'detail'), true);
    check('recorded principals shown', await evaluate(page, `${quote(run.assignments.map(a => a.principal))}.every(p => ${main}.textContent.includes(p))`), true);
    check('retained pin shown verbatim', await evaluate(page, contains(DRAFT)), true);
    check('no horizontal overflow', await evaluate(page, overflow), true);
    await shot(page, 'run-detail');
    await closePage(page);
    check('zero authoring requests', g.authoringRequests, 0);
    check('zero writes', writes(detailFrom), []);
    endCase();
  }
}
