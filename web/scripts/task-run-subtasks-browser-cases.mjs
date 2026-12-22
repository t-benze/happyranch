import { taskResponse } from './task-run-read-fixture.mjs';
/** THR-424 P8 (workflow runs in the task's Subtasks list) in the existing ordinary-build CDP venue.
 * Synthetic HTTP responses shaped like the merged run-view@2 / recall reads; controlled stimuli only.
 * Scenario follows the design request frames: TASK-21679 with an ordinary subtask, a Track and two runs. */
const clone = structuredClone;
const quote = JSON.stringify;
const pause = ms => new Promise(resolve => setTimeout(resolve, ms));

export function createSubtasksFixture(seed, org) {
  const coding = seed.definitions.definitions.find(d => d.pin.identity === 'release/happyranch/coding' && d.pin.version === 3);
  const definition = JSON.parse(coding.definition_json);
  const nodes = ['develop', 'review', 'qa', 'finalize'];
  const roles = ['developer', 'reviewer', 'qa', 'final_manager'];
  const agents = ['frontend_engineer', 'code_reviewer', 'qa_engineer', 'engineering_manager'];
  const declared = { ...definition, nodes: nodes.map((id, i) => ({ ...definition.nodes[0], id, role: roles[i] })) };
  let tasks = new Map(), details = [], mode = 'ok', variant = {}, heldReplies = [], detailMode = 'ok', parentDelay = 0, recallDelay = 0;
  const task = (id, parent, agent, status, brief, extra = {}) => ({ task_id: id, parent_task_id: parent, assigned_agent: agent, status, brief, team: 'engineering',
    block_kind: null, created_at: '2026-12-13T02:00:00+00:00', updated_at: '2026-12-14T01:20:00+00:00', closed_at: null, cancelled_at: null,
    revisit_of_task_id: null, session_timeout_seconds: null, ...extra });
  /** One generic run. `steps`: [nodeIndex, outcome|null, findings[], destination|null, visitState?]. */
  function run(number, source, request, steps, { state = 'running', outcome = null, progress = state === 'running' ? 'executing' : null, hold = null, controls = [], native = [] } = {}) {
    const carrier = `TASK-C${number}`, runId = `p8-run-${number}`;
    tasks.set(carrier, task(carrier, source, null, 'pending', 'Internal workflow placeholder'));
    const returns = {};
    const visits = steps.map(([index, result, findings, destination, visitState], ordinal) => {
      const id = `p8-visit-${number}-${ordinal + 1}`, taskId = `TASK-${number}${String(ordinal + 1).padStart(2, '0')}`;
      const active = state === 'running' && ordinal === steps.length - 1;
      const status = visitState ?? (active ? 'in_progress' : 'completed');
      tasks.set(taskId, task(taskId, carrier, agents[index], status, `${roles[index]} visit`));
      const revision = returns[nodes[index]] ?? 0;
      if (destination?.kind === 'node' && destination.is_return && result) returns[destination.node_id] = (returns[destination.node_id] ?? 0) + 1;
      return { id, node_id: nodes[index], ordinal: ordinal + 1, state: active ? 'running' : hold && ordinal === steps.length - 1 ? 'held' : 'completed', selected: active,
        assignment_id: `p8-assignment-${number}-${index}`, assignment_generation: 1, accepted_result_id: null, outcome: result, findings,
        content_provenance: 'agent_reported', destination, revision,
        native: { kind: 'engine_authenticated', task_id: taskId, principal: agents[index], session_id: null, result_id: null, terminal_digest: null, outer_digest: null } };
    });
    const last = visits.at(-1);
    const summary = { abi: '@2', history_label: 'current_v2', id: runId, run_number: number, display_id: `RUN-${number}`, definition_id: coding.id,
      definition: clone(coding.pin), settings_id: 'p8-settings', settings: { generation: 1, snapshot_digest: 'a'.repeat(64) },
      initiator_task_id: source, initiator_agent_id: 'engineering_manager', state, terminal_outcome: outcome, progress,
      active_visit_id: state === 'running' ? last.id : null,
      hold: hold ? { event_id: `p8-held-${number}`, node_id: last.node_id, visit_id: last.id, cause: hold } : null,
      visits: visits.length, result_events: visits.length, stored_events: visits.length, recoveries: 1,
      tasks: [{ task_id: source, relationship: 'source', visit_id: null }, { task_id: carrier, relationship: 'carrier', visit_id: null },
        ...visits.map(v => ({ task_id: v.native.task_id, relationship: 'visit', visit_id: v.id }))] };
    details.push({ format: 'workflow-sequential-run-view@2', org_slug: org, run: summary, definition_json: JSON.stringify(declared), request, inputs: [],
      return_counters: [{ node_id: 'develop', used: returns.develop ?? 0, limit: 2 }],
      assignments: nodes.map((node_id, i) => ({ id: `p8-assignment-${number}-${i}`, node_id, role: roles[i], generation: 1, principal: agents[i], principal_source: 'run',
        predecessor_id: null, snapshot_digest: 'b'.repeat(64), requested: { model: null, reasoning_effort: null },
        origins: { model: 'agent_default', reasoning_effort: 'agent_default' }, selection: { model_override: null, reasoning_effort_override: null } })),
      controls, native_cancellations: native, visits, outputs: [] });
  }
  const to = node_id => ({ kind: 'node', node_id, is_return: nodes.indexOf(node_id) <= 0 });
  const back = { kind: 'node', node_id: 'develop', is_return: true };
  const cancelControl = number => [{ id: `p8-control-${number}`, event_id: `p8-cancel-${number}`, event_sequence: 99, operation_key: 'p8-cancel', action: 'cancel',
    actor_task_id: 'TASK-21679', actor_principal: 'engineering_manager', actor_session_id: 'p8-session', actor_result_id: 1, expected_cas: 1,
    expected_held_event_id: `p8-held-${number}`, new_visit_id: null, request_digest: 'd'.repeat(64), receipt_digest: 'e'.repeat(64) }];
  const nativeCancel = (number, origin) => [{ event_id: `p8-native-${number}`, event_sequence: 98, kind: 'cancelled', origin, source_task_id: 'TASK-21679',
    source_status: origin === 'source_terminal' ? 'completed' : 'cancelled', visit_id: `p8-visit-${number}-6`, held_event_id: `p8-held-${number}` }];
  /** Pinned custom labels (run-view@2 `workflow_name`, `nodes`, `cancel_only_destination`) on one run detail. */
  function customize(detail, { target, used }) {
    detail.run.definition = { ...detail.run.definition, identity: 'org/test-org/w_0123456789abcdef', version: 1 };
    detail.workflow_name = 'Quarterly report';
    detail.cancel_only_destination = target;
    detail.nodes = [
      { node_id: 'develop', title: 'Write report', choices: [{ token: 'produced', label: 'Draft ready', destination: 'review', name: 'Check facts' }] },
      { node_id: 'review', title: 'Check facts', choices: [{ token: 'REQUEST_CHANGES', label: 'Correct totals', destination: 'develop', name: 'Write report' }] },
    ];
    detail.return_counters = [{ node_id: 'develop', used, limit: 2 }];
  }
  const fixture = {
    active: false,
    /** `v`: { run88: 'fixed'|'cancelling', run89: 'cancelled'|'founder'|'source', runs: 'zero', paused, custom: 'return'|'cap' } */
    set(v = {}, read = 'ok') {
      fixture.active = true; mode = read; variant = v; heldReplies = []; tasks = new Map(); details = []; detailMode = 'ok';
      const source = 'TASK-21679';
      tasks.set(source, task(source, null, 'engineering_manager', 'in_progress', 'Workflows v4 · desktop design'));
      tasks.set('TASK-9000', task('TASK-9000', source, 'technical_writer', 'completed', 'Check editor copy'));
      // Extra ordinary subtasks recorded before the Track and the runs (a long list above the run rows).
      for (let i = 0; i < (v.siblings ?? 0); i++) tasks.set(`TASK-${9010 + i}`, task(`TASK-${9010 + i}`, source, 'technical_writer', 'completed', `Copy check ${i + 1}`));
      // Historical Track (THR-358 fan-out carrier) as recorded: Step 2 REQUEST_CHANGES failed the carrier; QA never created.
      tasks.set('TASK-21745', task('TASK-21745', source, 'frontend_engineer', 'failed', 'P5 ROUND 2 CONTINUATION (THR-424 v4 Workflow UX, root TASK-21679)',
        { track: { planned_agents: ['frontend_engineer', 'code_reviewer', 'qa_engineer'], step_index: 1, plan_source: 'active_chain' } }));
      tasks.set('TASK-21747', task('TASK-21747', 'TASK-21745', 'frontend_engineer', 'completed', 'P5 round 2 fixes', { output_summary: 'P5 round 2 is published. PR #2149, branch p5-round-2.' }));
      tasks.set('TASK-21748', task('TASK-21748', 'TASK-21745', 'code_reviewer', 'completed', 'Review P5 round 2', { verdict: 'REQUEST_CHANGES', output_summary: 'Verdict: REQUEST_CHANGES. Repository and exact review head checked.' }));
      if (v.track === 'completed') {
        // The same Track recorded as a completed two-leg launch_history chain (first leg keeps the carrier's brief and agent).
        Object.assign(tasks.get('TASK-21745'), { status: 'completed', track: { planned_agents: ['frontend_engineer', 'code_reviewer'], step_index: null, plan_source: 'launch_history' } });
        tasks.get('TASK-21747').brief = tasks.get('TASK-21745').brief;
        Object.assign(tasks.get('TASK-21748'), { verdict: 'APPROVE', output_summary: 'Verdict: APPROVE. Review complete.' });
      }
      if (v.runs !== 'zero') {
        const f2 = 'Checking an earlier save marked a newer draft as saved.';
        const steps88 = [[0, 'produced', ['Revision 1 of the editor save fix.'], to('review')], [1, 'REQUEST_CHANGES', [f2], back], [0, null, ['Fix in progress.'], null]];
        if (v.run88 === 'fixed') {
          steps88[2] = [0, 'produced', ['Revision 2 keeps the newer draft.'], to('review')];
          steps88.push([1, 'APPROVE', ['Revision 2 approved.'], to('qa')], [2, 'PASS', ['Save and reload checks pass.'], to('finalize')], [3, 'produced', ['Merge confirmed.'], { kind: 'terminal' }]);
          run(88, source, 'PR #2149 · editor save fix', steps88, { state: 'finished', outcome: 'completed' });
        } else run(88, source, 'PR #2149 · editor save fix', steps88, v.run88 === 'cancelling' ? { progress: 'cancelling' } : {});
        const steps89 = [[0, 'produced', ['Revision 1: restore unsaved drafts after a reload.'], to('review')], [1, 'REQUEST_CHANGES', ['A restored draft overwrites a newer server copy.'], back],
          [0, 'produced', ['Revision 2: compare versions before restoring.'], to('review')], [1, 'REQUEST_CHANGES', ['The conflict message is not announced to screen readers.'], back],
          [0, 'produced', ['Revision 3: conflicts announced in a live region.'], to('review')], [1, null, ['The Restore button stays enabled while restoring.'], back]];
        if (v.run89 === 'cancelled') run(89, source, 'Editor recovery', steps89, { state: 'finished', outcome: 'cancelled', controls: cancelControl(89) });
        else if (v.run89 === 'founder' || v.run89 === 'source') run(89, source, 'Editor recovery', steps89, { state: 'finished', outcome: 'cancelled', native: nativeCancel(89, v.run89 === 'founder' ? 'founder_cancel' : 'source_terminal') });
        else if (v.custom === 'return') {
          // Custom (org/) run, refused third return: the callback's outcome is recorded, the transition is
          // limit_exhausted and the run view serves the target (cancel_only_destination) and the pinned labels.
          steps89[5] = [1, 'REQUEST_CHANGES', steps89[5][2], back];
          run(89, source, 'Verify Q3 totals', steps89, { state: 'held', hold: 'limit_exhausted' });
          customize(details.at(-1), { target: 'develop', used: 2 });
        } else if (v.custom === 'cancelled') {
          // The same custom run after the initiating manager cancelled the hold: the run no longer serves the
          // hold or cancel_only_destination; the refused visit keeps its recorded held state, outcome and return.
          steps89[5] = [1, 'REQUEST_CHANGES', steps89[5][2], back];
          run(89, source, 'Verify Q3 totals', steps89, { state: 'finished', outcome: 'cancelled', controls: cancelControl(89) });
          details.at(-1).visits.at(-1).state = 'held';
          customize(details.at(-1), { target: null, used: v.used ?? 2 });
        } else if (v.custom === 'cap') {
          // Custom run held at another cap (visit limit): limit_exhausted with no served return target, 0 of 2 returns.
          run(89, source, 'Verify Q3 totals', steps89.slice(0, 2), { state: 'held', hold: 'limit_exhausted' });
          customize(details.at(-1), { target: null, used: 0 });
        } else run(89, source, 'Editor recovery', steps89, { state: 'held', hold: 'revision_limit_exhausted' });
      }
      if (v.paused) tasks.get(source).pause = { org_slug: org, root_task_id: source, lifecycle_status: 'in_progress', held: true, effective_hold: true, generation: 1, control_state: 'paused',
        paused_at: '2026-12-14T01:00:00+00:00', resumed_at: null, blockers: [], evidence_complete: true, observed_at: '2026-12-14T01:01:00+00:00' };
      // Single run, no other children (RUN-91 at QA).
      tasks.set('TASK-21690', task('TASK-21690', null, 'engineering_manager', 'in_progress', 'Settings copy pass'));
      run(91, 'TASK-21690', 'Settings copy pass', [[0, 'produced', ['Copy updated.'], to('review')], [1, 'APPROVE', ['Copy reads well.'], to('qa')], [2, null, [], null]]);
      // Real declared hold: "Can't proceed" (BLOCK) holds a Coding v3 run (its pinned BLOCK edge is a hold).
      tasks.set('TASK-21695', task('TASK-21695', null, 'engineering_manager', 'in_progress', 'Archive export'));
      run(90, 'TASK-21695', 'Archive export', [[0, 'produced', ['Export written.'], to('review')], [1, 'BLOCK', ['The archive format is not approved for export.'], { kind: 'hold' }]], { state: 'held', hold: 'declared_edge' });
      if (v.custom === 'block') {
        // Custom run with a declared BLOCK: the engine injects the fixed English "Can't proceed" choice beside the authored ones.
        customize(details.at(-1), { target: null, used: 0 });
        details.at(-1).nodes[1].choices.push({ token: 'BLOCK', label: "Can't proceed", destination: 'hold', name: null });
      }
      // SYNTHETIC terminal failure, kept distinct from the real holds above: only the recorded run status
      // (terminal_outcome failed, as an older Coding run records it) makes a run red Failed. Not a Coding v3 path.
      tasks.set('TASK-21697', task('TASK-21697', null, 'engineering_manager', 'in_progress', 'Release notes'));
      run(93, 'TASK-21697', 'Release notes', [[0, 'produced', ['Notes drafted.'], to('review')], [1, null, ['Synthetic recorded failure: the run ended as failed.'], { kind: 'fail' }, 'failed']], { state: 'finished', outcome: 'failed' });
      // Crash: the run is held with the P1 hold cause, not failed.
      tasks.set('TASK-21696', task('TASK-21696', null, 'engineering_manager', 'in_progress', 'Search index rebuild'));
      run(92, 'TASK-21696', 'Search index rebuild', [[0, null, [], null, 'failed']], { state: 'held', hold: 'task_failed_without_result' });
    },
    setRead(value) { mode = value; },
    /** Delays the initiating task's own GET (classification) by `ms`, e.g. for a cold Back. */
    setParentDelay(ms) { parentDelay = ms; },
    /** Delays only the initiating task's /recall read (its ordinary rows and Tracks) by `ms`. */
    setRecallDelay(ms) { recallDelay = ms; },
    /** Drive task history independently of the summary response. */
    setDetailRead(value) { detailMode = value; },
    release() { mode = 'ok'; heldReplies.splice(0).forEach(f => f()); },
    /** The initiating task's classification ('task') and '/recall' reads in the order they were answered. */
    served: [],
    handle(req, res, leaf, slug) {
      if (parentDelay && leaf === 'tasks/TASK-21679') {
        const ms = parentDelay;
        setTimeout(() => { const keep = parentDelay; parentDelay = 0; try { fixture.handle(req, res, leaf, slug); } finally { parentDelay = keep; } }, ms);
        return true;
      }
      if (recallDelay && leaf === 'tasks/TASK-21679/recall') {
        const ms = recallDelay;
        setTimeout(() => { const keep = recallDelay; recallDelay = 0; try { fixture.handle(req, res, leaf, slug); } finally { recallDelay = keep; } }, ms);
        return true;
      }
      const json = (status, body) => { res.writeHead(status, { 'content-type': 'application/json', 'cache-control': 'no-store' }); res.end(JSON.stringify(body)); };
      const runList = id => details.filter(d => d.run.tasks.some(t => t.task_id === id)).map(d => d.run);
      if (leaf === 'workflows/sequential/views/v2/runs') { json(200, { format: 'workflow-sequential-runs-view@2', org_slug: org, storage: 'readable', runs: details.map(d => d.run), next_cursor: null }); return true; }
      const detail = details.find(d => leaf === `workflows/sequential/views/v2/runs/${d.run.id}`);
      if (detail && detail.run.id === 'p8-run-88' && detailMode === 'network') { req.socket.destroy(); return true; }
      if (detail) { json(200, detail); return true; }
      const match = leaf.match(/^tasks\/([^/]+)(.*)$/);
      if (!match) return false;
      const id = decodeURIComponent(match[1]), suffix = match[2], record = tasks.get(id);
      if (!record) return false;
      if ((suffix === '/sequential-workflows/summaries' && mode === 'denied') ||
          (suffix.startsWith('/sequential-workflows/runs/') && detailMode === 'denied')) {
        json(403, { detail: { format: 'workflow-sequential-unavailable@2', org_slug: slug, state: 'unavailable', code: 'authority_denied' } });
        return true;
      }
      if (suffix.startsWith('/sequential-workflows/runs/')) {
        const body = clone(taskResponse(details, slug, id, suffix));
        if (!body) return false;
        if (detailMode === 'crossed') body.binding.revision = 'f'.repeat(64);
        if (detailMode === 'wrong-hold') body.history.run.hold.visit_id = body.history.visits[0].id;
        if (detailMode === 'wrong-selection') body.history.visits[0].selected = true;
        if (body.binding.run_number === 88 && detailMode === 'network') req.socket.destroy();
        else if (detailMode === 'loading') heldReplies.push(() => json(200, body));
        else json(200, body);
        return true;
      }
      if (suffix === '/sequential-workflows' || suffix === '/sequential-workflows/summaries') {
        const body = suffix.endsWith('/summaries') ? taskResponse(details, slug, id, suffix) : { format: 'workflow-sequential-task-runs@2', org_slug: org, task_id: id, storage: 'readable', runs: runList(id), next_cursor: null };
        // Only the initiating task's list is driven by the read mode; node/visit lookups stay readable.
        const initiator = !record.parent_task_id;
        if (initiator && body.entries && id === 'TASK-21679') {
          const first = body.entries[0]?.presentation;
          const held = body.entries[1]?.presentation;
          if (mode === 'finished-progress') first.progress = 'executing';
          if (mode === 'bad-chip') first.path[0].state = 'unrecognized';
          if (mode === 'missing-stop') held.stopped = null;
        }
        if (initiator && mode === 'loading') { heldReplies.push(() => json(200, body)); return true; }
        if (initiator && mode === 'unavailable') { json(409, { detail: { format: 'workflow-sequential-unavailable@2', org_slug: org, state: 'unavailable', code: 'history_unverified' } }); return true; }
        if (initiator && mode === 'network') { req.socket.destroy(); return true; }
        json(200, body); return true;
      }
      const tree = taskId => { const r = tasks.get(taskId); return { task_id: taskId, status: r.status, brief: r.brief, assigned_agent: r.assigned_agent,
        output_summary: r.output_summary ?? null, track: r.track ?? null, verdict: r.verdict ?? null, revisit_of_task_id: null, block_kind: null, blocked_on_job_ids: null,
        children: [...tasks.values()].filter(t => t.parent_task_id === taskId).map(t => tree(t.task_id)) }; };
      if (suffix === '/recall') { if (id === 'TASK-21679') fixture.served.push('recall'); json(200, tree(id)); return true; }
      if (suffix === '') {
        const all = []; const pending = [tree(id)];
        while (pending.length) { const n = pending.pop(); all.push(n.task_id); pending.push(...n.children); }
        const carrier = t => /^TASK-C\d+$/.test(t);
        const isStep = carrier(record.parent_task_id ?? '');
        const { track: _track, verdict: _verdict, output_summary: _summary, ...plain } = record;
        if (id === 'TASK-21679') fixture.served.push('task');
        json(200, { task: plain, pause: record.pause, workflow_presentation: { task_ids: all, carrier_task_ids: [...all.filter(carrier), ...(isStep ? [record.parent_task_id] : [])],
          step_task_ids: all.filter(t => carrier(tasks.get(t).parent_task_id ?? '')), parent_task_id: isStep ? tasks.get(record.parent_task_id).parent_task_id : record.parent_task_id,
          is_step: isStep, is_carrier: carrier(id) }, results: [], audit_log: [], revisit_chain: [], direct_revisits: [], predecessor_prior_status: null,
          active_chain: null, superseded_by_task_id: null, work_status: null, escalation_reason: null });
        return true;
      }
      return false;
    },
  };
  return fixture;
}

export async function runSubtasksCases(h, { org, fixture: f, selected }) {
  const { openPage, closePage, evaluate, waitTrue, clickSrc, capture, check, beginCase, endCase, base, tr, seedLocale, ledger } = h;
  const locale = selected.includes('zh-CN') ? 'zh-CN' : 'en';
  const width = Number(selected.match(/-(\d{3,4})(?=-|$)/)?.[1] ?? 1440) || 1440;
  const L = (key, params) => tr(locale, key, params);
  const open = async (route, height = 900) => openPage(`${base}/orgs/${org}/${route}`, { width, height,
    init: `${seedLocale(locale)}\nlocalStorage.setItem('happyranch.theme','light');sessionStorage.clear();` });
  const shot = async (page, name) => capture(page, `p8-${name}-${locale}-${width}`, { locale, width, theme: 'light', scope: 'synthetic HTTP / shipping ordinary bundle' });
  const main = `document.querySelector('main')`;
  const contains = text => `${main}.textContent.includes(${quote(text)})`;
  const list = `document.querySelector('[data-subtasks]')`;
  const overflow = `document.documentElement.scrollWidth <= innerWidth+1 && [...document.querySelectorAll('[data-subtasks] section')].every(s=>s.scrollWidth<=s.clientWidth+1)`;
  const noCarrier = `!${main}.textContent.includes('TASK-C8') && ![...document.querySelectorAll('main a')].some(a=>/TASK-C\\d/.test(a.href))`;
  const toggle = run => `document.getElementById('run-toggle-${run}')`;
  const expanded = run => `${toggle(run)}?.getAttribute('aria-expanded')`;
  const runBox = run => `${toggle(run)}.closest('[data-run-state]')`;
  // Top-level items in order: a run row reads its run ID, a Track its carrier ID, other rows their task ID.
  const card = `[...${list}.querySelector('section').children].at(-1)`;
  const topItems = `[...${card}.children].map(c=>c.matches('[data-runs-note]')?'note':c.matches('[data-run-state]')?(c.querySelector('h3 button')?.id.replace('run-toggle-','')??'run'):c.querySelector('[aria-controls^="track-steps-"]')?c.querySelector('[aria-controls^="track-steps-"]').getAttribute('aria-controls').replace('track-steps-',''):(c.textContent.match(/TASK-\\d+/)||['note'])[0])`;
  const countText = `${list}.querySelector('h3 + span')?.textContent`;
  const scrollTop = `(()=>{const sc=document.querySelector('main .overflow-y-auto'),h=${list}.querySelector('h3');sc.scrollTop+=h.getBoundingClientRect().top-sc.getBoundingClientRect().top-12;return true;})()`;
  const step = async (id, what, body) => { beginCase(`${selected}-${id}`, what); await body(); endCase(); };

  if (selected.endsWith('-access')) {
    await step('access', 'Late replies cannot restore revoked or superseded workflow rows', async () => {
      f.set();
      const page = await open('tasks/TASK-21679', width === 390 ? 844 : 900);
      const state = (id, value) => `${toggle(id)}?.closest('[data-run-state]')?.dataset.runState === '${value}'`;
      const held = state('RUN-89', 'held');
      const cancelled = state('RUN-89', 'cancelled');
      const unavailable = `${list}?.textContent.includes(${quote(L('taskRuns.unavailableTask'))}) && !${toggle('RUN-88')} && !${toggle('RUN-89')}
        && !${contains('Editor recovery')} && !document.querySelector('a[href*="/workflows/runs/"]')`;
      const focus = () => evaluate(page, "window.dispatchEvent(new Event('visibilitychange'))");
      const navigate = path => evaluate(page, `history.pushState({}, '', ${quote(path)}); window.dispatchEvent(new PopStateEvent('popstate'))`);
      // Hold complete HTTP bytes across abort. A closed socket alone cannot
      // exercise delivery of an already received, superseded response.
      check('held before refresh', await waitTrue(page, held, 'held before refresh'), true);
      await evaluate(page, `(() => {
        const fetch = window.fetch.bind(window);
        window.fetch = async (...args) => {
          const response = await fetch(...args);
          if (!window.delayRead || !response.url.endsWith(window.delayRead)) return response;
          window.delayRead = null;
          const bytes = await response.arrayBuffer();
          window.oldSignal = args[1].signal;
          await new Promise(resolve => { window.releaseRead = resolve; });
          window.delivered = response.status;
          return new Response(bytes, { status: response.status, headers: response.headers });
        };
      })()`);
      const hold = suffix => evaluate(page, `window.releaseRead = null; window.delivered = 0; window.delayRead = ${quote(suffix)}`);
      const pending = async () => check('HTTP reply held', await waitTrue(page, '!!window.releaseRead', 'HTTP reply held'), true);
      const release = async status => {
        check('previous request aborted', await evaluate(page, 'window.oldSignal.aborted'), true);
        await evaluate(page, 'window.releaseRead()');
        await pause(250);
        check('obsolete reply delivered', await evaluate(page, 'window.delivered'), status);
      };
      f.set({ run89: 'cancelled' });
      await focus();
      check('same count replaces held with cancelled', await waitTrue(page, cancelled, 'cancel replaces hold'), true);
      check('cancelled disclosure label replaces held', await evaluate(page,
        `${toggle('RUN-89')}.textContent.includes(${quote(L('taskRuns.cancelled'))}) && !${toggle('RUN-89')}.textContent.includes(${quote(L('taskRuns.held'))})`), true);
      await hold('/runs/p8-run-88');
      await clickSrc(page, toggle('RUN-88'));
      await pending();
      f.setDetailRead('denied');
      await clickSrc(page, toggle('RUN-89'));
      check('403 removes both rows and links', await waitTrue(page, unavailable, 'access loss'), true);
      await release(200);
      check('late sibling does not restore content', await evaluate(page, unavailable), true);
      await evaluate(page, scrollTop); await shot(page, 'access-refused');
      f.set();
      await hold('/summaries');
      await clickSrc(page, `[...${list}.querySelectorAll('button')].find(b=>b.textContent===${quote(L('taskRuns.retry'))})`);
      await pending();
      check('Retry still unavailable while pending', await evaluate(page, unavailable), true);
      await navigate(`/orgs/${org}/tasks/TASK-21695`);
      const next = `${state('RUN-90', 'held')} && !${toggle('RUN-89')}`;
      check('new task verified', await waitTrue(page, next, 'other task'), true);
      await release(200);
      check('old task success ignored', await evaluate(page, next), true);
      await navigate(`/orgs/${org}/tasks/TASK-21679`);
      check('original rows restored by fresh request', await waitTrue(page, held, 'original rows restored'), true);
      f.setRead('denied');
      await hold('/summaries');
      await focus();
      await pending();
      f.set({ run89: 'cancelled' });
      await navigate('/orgs/workflow-other/tasks/TASK-21679');
      check('other org with same IDs verified', await waitTrue(page, cancelled, 'other org'), true);
      await release(403);
      check('late denial leaves new org intact', await evaluate(page, cancelled), true);
      await closePage(page);
    });
    return;
  }

  if (selected.endsWith('-invalid')) {
    for (const fault of ['finished-progress', 'bad-chip', 'missing-stop']) {
      await step(fault, 'Contradictory summary must not expose either row', async () => {
        f.set({ run88: 'fixed' }, fault);
        const page = await open('tasks/TASK-21679');
        const refused = `${list}?.textContent.includes(${quote(L('taskRuns.unavailableTask'))})`;
        await waitTrue(page, `Boolean(${refused} || ${toggle('RUN-88')})`, 'summary settled');
        check(fault + ' refuses the whole list', await evaluate(page,
          `${refused} && !${toggle('RUN-88')} && !${toggle('RUN-89')} && !document.querySelector('a[href*="/workflows/runs/"]')`), true);
        await closePage(page);
      });
    }
    for (const fault of ['wrong-hold', 'wrong-selection']) {
      await step(fault, 'Contradictory nested identity with unchanged envelope', async () => {
        f.set();
        f.setDetailRead(fault);
        const page = await open('tasks/TASK-21679');
        await waitTrue(page, `Boolean(${toggle('RUN-89')})`, 'valid list');
        await clickSrc(page, toggle('RUN-89'));
        const refused = `document.querySelector('[data-run-state="unavailable"]')`;
        await waitTrue(page, `Boolean(${refused} || document.querySelector('a[href$="/tasks/TASK-8904"]'))`, 'history settled');
        check(fault + ' removes only the affected row', await evaluate(page,
          `!!${refused} && !${toggle('RUN-89')} && !!${toggle('RUN-88')} && !document.querySelector('a[href$="/runs/p8-run-89"]')`), true);
        await closePage(page);
      });
    }
    return;
  }

  await step('demand', 'Only the second row requests history, once, across real closed focus cycles', async () => {
    f.set();
    f.setDetailRead('loading');
    let from = ledger.length;
    const page = await open('tasks/TASK-21679');
    const root = '/api/v1/orgs/' + org;
    const summary = '/tasks/TASK-21679/sequential-workflows/summaries';
    const second = '/tasks/TASK-21679/sequential-workflows/runs/p8-run-89';
    const closed = `${expanded('RUN-88')}==='false' && ${expanded('RUN-89')}==='false'`;
    const traffic = async (label, expected) => {
      await pause(350);
      const requests = ledger.slice(from);
      check(label + ' workflow reads', requests.filter(r => r.path.includes('sequential')).map(r => r.path.slice(root.length) + r.search), expected);
      check(label + ' no writes or other task lookups', requests.filter(r => r.method !== 'GET' ||
        /\/tasks\/[^/]+$/.test(r.path) && r.path !== root + '/tasks/TASK-21679'), []);
      check(label + ' at most native task and chain lookups', requests.filter(r => r.path === root + '/tasks/TASK-21679').length <= (expected.includes(summary) ? 2 : 0), true);
      from = ledger.length;
    };
    const focus = async label => {
      const other = await openPage('about:blank');
      check(label + ' background', await waitTrue(page, 'document.hidden', 'hidden'), true);
      await h.cdp.send('Page.bringToFront', {}, page.sessionId);
      check(label + ' foreground', await waitTrue(page, '!document.hidden', 'visible'), true);
      await closePage(other);
      await traffic(label, [summary]);
      check(label + ' still closed', await evaluate(page, closed), true);
    };
    check('both rows usable before history', await waitTrue(page, closed, 'closed rows'), true);
    for (const run of ['RUN-88', 'RUN-89']) {
      const coords = await evaluate(page, `(b => { b.focus(); const r=b.getBoundingClientRect(); return {x:r.x+5,y:r.y+5}; })(${toggle(run)})`);
      await h.cdp.send('Input.dispatchMouseEvent', { type: 'mouseMoved', ...coords }, page.sessionId);
    }
    await traffic('entry', [summary]);
    await focus('first focus');
    await focus('second focus');
    await clickSrc(page, toggle('RUN-89'));
    await traffic('open second', [second]);
    check('one pending open', await evaluate(page, `${expanded('RUN-88')}==='false' && ${expanded('RUN-89')}==='true' && !!${runBox('RUN-89')}.querySelector('[data-subtasks-loading]')`), true);
    f.setDetailRead('ok');
    f.release();
    const links = `[...${runBox('RUN-89')}.querySelectorAll('a')].map(a=>a.pathname).filter(p=>p.includes('/tasks/'))`;
    check('six task links', await waitTrue(page, `${links}.length===6`, 'six links'), true);
    check('exact visit destinations', await evaluate(page, links), Array.from({ length: 6 }, (_, i) => '/orgs/' + org + '/tasks/TASK-890' + (i + 1)));
    // Only the no-outcome visit needs a separate native status while expanded.
    const status = L('taskRuns.nativeStatus', { status: L('taskRuns.completed') });
    check('held visit native status', await waitTrue(page, `${runBox('RUN-89')}.textContent.includes(${quote(status)})`, 'native status'), true);
    check('only the held visit read after history release', ledger.slice(from).map(r => [r.method, r.path, r.search]),
      [['GET', root + '/tasks/TASK-8906', '']]);
    from = ledger.length;
    await clickSrc(page, toggle('RUN-89'));
    check('history removed', await waitTrue(page, `${closed} && !${links}.length`, 'closed again'), true);
    await traffic('closed', []);
    await focus('focus after close');
    await closePage(page);
  });
  if (selected.endsWith('-demand')) return;

  await step('crossed', 'A crossed revision stays unavailable until Retry rebinds and verifies its open history', async () => {
    f.set();
    f.setDetailRead('crossed');
    const page = await open('tasks/TASK-21679');
    await waitTrue(page, `Boolean(${toggle('RUN-89')})`, 'second summary');
    await evaluate(page, `${toggle('RUN-89')}.focus(); true`);
    for (const type of ['keyDown', 'keyUp']) await h.cdp.send('Input.dispatchKeyEvent',
      { type, key: 'Enter', code: 'Enter', windowsVirtualKeyCode: 13, nativeVirtualKeyCode: 13, ...(type === 'keyDown' ? { text: '\r' } : {}) }, page.sessionId);
    const failed = `document.querySelector('[data-run-state="unavailable"]')`;
    const hidden = `!!${failed} && !${toggle('RUN-89')} && !document.querySelector('a[href$="/runs/p8-run-89"]') && !!${toggle('RUN-88')}`;
    check('crossed revision removes affected summary and link', await waitTrue(page, hidden, 'crossed refusal'), true);
    const retry = `[...${failed}.querySelectorAll('button')].find(b=>b.textContent===${quote(L('taskRuns.retry'))})`;
    const from = ledger.length;
    f.setRead('loading');
    f.setDetailRead('loading');
    await clickSrc(page, retry);
    await pause(250);
    const reads = () => ledger.slice(from).filter(r => r.path.includes('sequential')).map(r => r.path.split('sequential-workflows/').at(-1));
    check('rebind list first', reads(), ['summaries']);
    check('no success while summary pending', await evaluate(page, hidden), true);
    f.release();
    await pause(350);
    check('only the failed open history after rebind', reads(), ['summaries', 'runs/p8-run-89']);
    check('no success while history pending', await evaluate(page, hidden), true);
    f.setDetailRead('ok');
    f.release();
    check('bound history recovered', await waitTrue(page, `!${failed} && ${expanded('RUN-89')}==='true' && !!document.querySelector('a[href$="/tasks/TASK-8904"]')`, 'verified recovery'), true);
    await closePage(page);
  });
  if (selected.endsWith('-crossed')) return;

  await step('mixed-deeplink', 'Four-item list in recorded order, deep-linked RUN-88 open with focus, counts, Back restores rows/scroll/focus', async () => {
    f.set(); const page = await open('tasks/TASK-21679?run=RUN-88');
    await waitTrue(page, `${expanded('RUN-88')}==='true'`, 'deep-linked RUN-88 open');
    await waitTrue(page, `Boolean(${toggle('RUN-89')})`, 'RUN-89 row');
    await pause(300);
    check('four top-level items, recorded order, no separate run section', await evaluate(page, topItems), ['TASK-9000', 'TASK-21745', 'RUN-88', 'RUN-89']);
    check('no separate Workflow runs section', await evaluate(page, `!document.querySelector('#task-workflow-runs-heading') && document.querySelectorAll('[data-subtasks] h3').length>=1`), true);
    check('counts', await evaluate(page, countText), [L('tasks.detail.subtasks.countTasks', { count: 1 }), L('tasks.detail.tracks.countTracks', { count: 1 }), L('tasks.detail.subtasks.countRuns', { count: 2 })].join(' · '));
    check('focus on deep-linked toggle', await evaluate(page, `document.activeElement===${toggle('RUN-88')}`), true);
    check('several runs: the other run starts collapsed', await evaluate(page, expanded('RUN-89')), 'false');
    check('running line names visit 3 and the returned finding', await evaluate(page, `${runBox('RUN-88')}.textContent.includes(${quote(L('taskRuns.nowVisit', { node: L('taskRuns.roleDeveloper'), count: 3 }))})`), true);
    check('finding of visit 2 is in RUN-88 history', await evaluate(page, `${runBox('RUN-88')}.textContent.includes('Checking an earlier save marked a newer draft as saved.')`), true);
    check('held box names the limit and the cancel-only owner', await evaluate(page, `${runBox('RUN-89')}.textContent.includes(${quote(L('seqwf.v2.cause.revisionLimitExhausted'))}) && ${runBox('RUN-89')}.querySelector('.bg-attention-soft')!==null`), true);
    check('node tasks only inside runs; no carrier', await evaluate(page, `${noCarrier} && ![...${card}.children].filter(c=>!c.matches('[data-run-state]')).some(d=>/TASK-8[89]\\d\\d/.test(d.textContent))`), true);
    check('long path collapses earlier visits', await evaluate(page, `${runBox('RUN-89')}.textContent.includes(${quote(L('taskRuns.earlierVisits', { count: 4 }))})`), true);
    check('no horizontal overflow', await evaluate(page, overflow), true);
    await evaluate(page, scrollTop); await pause(150); await shot(page, 'mixed-run88-open');
    // Collapsed scan (acceptance): collapse RUN-88, both rows still say what is happening and who can act.
    await clickSrc(page, toggle('RUN-88'));
    await waitTrue(page, `${expanded('RUN-88')}==='false'`, 'collapsed');
    check('collapsed RUN-88 keeps the Now line', await evaluate(page, `${runBox('RUN-88')}.textContent.includes(${quote(L('taskRuns.now'))})`), true);
    await evaluate(page, scrollTop); await pause(150); await shot(page, 'mixed-collapsed');
    // Expand all runs: runs only, label switches, Track untouched.
    const trackOpen = `document.querySelector('[aria-controls="track-steps-TASK-21745"]').getAttribute('aria-expanded')`;
    const before = await evaluate(page, trackOpen);
    const expandAll = `[...${list}.querySelectorAll('button')].find(b=>b.textContent===${quote(L('taskRuns.expandAllRuns'))})`;
    await clickSrc(page, expandAll);
    await waitTrue(page, `${expanded('RUN-88')}==='true' && ${expanded('RUN-89')}==='true'`, 'all runs open');
    check('label switches to Collapse all runs', await evaluate(page, `[...${list}.querySelectorAll('button')].some(b=>b.textContent===${quote(L('taskRuns.collapseAllRuns'))})`), true);
    check('Track unchanged by Expand all runs', await evaluate(page, trackOpen), before);
    // Back: collapse the Track (finding 6: its disclosure must survive Back), open a visit task from RUN-89, go back.
    await clickSrc(page, `document.querySelector('[aria-controls="track-steps-TASK-21745"]')`);
    await waitTrue(page, `${trackOpen}==='false'`, 'Track collapsed');
    const visitLink = `[...${runBox('RUN-89')}.querySelectorAll('a')].find(a=>a.textContent.includes('TASK-8904'))`;
    await waitTrue(page, `Boolean(${visitLink})`, 'expanded visit link');
    await evaluate(page, `${visitLink}.scrollIntoView({block:'center'})`);
    const scrolled = await evaluate(page, `document.querySelector('main .overflow-y-auto').scrollTop`);
    const linkY = await evaluate(page, `${visitLink}.getBoundingClientRect().top`);
    await clickSrc(page, `[...${runBox('RUN-89')}.querySelectorAll('a')].find(a=>a.textContent.includes('TASK-8904'))`);
    await waitTrue(page, `location.pathname.endsWith('/tasks/TASK-8904')`, 'node task opened');
    check('opening a node task changes no toggle (stored state)', await evaluate(page, `JSON.parse(sessionStorage.getItem('happyranch.taskRuns.open.${org}:TASK-21679'))`), { 'p8-run-88': true, 'p8-run-89': true });
    await evaluate(page, `history.back(); true`);
    await waitTrue(page, `${expanded('RUN-89')}==='true' && document.activeElement?.textContent?.includes('TASK-8904')`, 'Back restores focus');
    const restored = await evaluate(page, `document.querySelector('main .overflow-y-auto').scrollTop`);
    check('Back restores open rows', await evaluate(page, `${expanded('RUN-88')}==='true' && ${expanded('RUN-89')}==='true'`), true);
    check('Back restores scroll (±40px)', Math.abs(restored - scrolled) <= 40, true);
    check('Back restores focus to the opened link', await evaluate(page, `document.activeElement.tagName==='A' && document.activeElement.textContent.includes('TASK-8904')`), true);
    check('Back keeps the collapsed Track (finding 6)', await evaluate(page, trackOpen), 'false');
    check('Back keeps the link where it was (±40px, finding 6)', Math.abs(await evaluate(page, `${visitLink}.getBoundingClientRect().top`) - linkY) <= 40, true);
    await closePage(page);
  });

  await step('held-limit', 'Held at the return limit: cancel-only copy, requested-not-started visit, no Retry', async () => {
    f.set(); const page = await open('tasks/TASK-21679?run=RUN-89');
    await waitTrue(page, `${expanded('RUN-89')}==='true'`, 'RUN-89 open');
    await pause(300);
    check('limit note (cancel only)', await evaluate(page, `${runBox('RUN-89')}.textContent.includes(${quote(L('taskRuns.returnsUsed', { node: L('taskRuns.roleDeveloper'), used: 2, limit: 2 }))})`), true);
    check('requested, not started', await evaluate(page, `${runBox('RUN-89')}.textContent.includes(${quote(L('taskRuns.returnRequested', { node: L('taskRuns.roleDeveloper') }))})`), true);
    check('no Retry inside the held row', await evaluate(page, `![...${runBox('RUN-89')}.querySelectorAll('button')].some(b=>b.textContent===${quote(L('taskRuns.retry'))})`), true);
    check('no fixture copy like seventh visit', await evaluate(page, `!${main}.textContent.toLowerCase().includes('seventh')`), true);
    check('no overflow', await evaluate(page, overflow), true);
    await shot(page, 'held-limit');
    await closePage(page);
  });

  for (const [key, label, expect] of [['cancelled', 'control cancel', () => L('taskRuns.cancelledBy', { agent: 'engineering_manager' })],
    ['founder', 'founder cancel', () => L('taskRuns.cancelledByFounder')], ['source', 'initiating task ended', () => L('taskRuns.cancelledBySource')]]) {
    await step(`cancelled-${key}`, `Cancelled (${label}): grey box with origin, visits and findings kept`, async () => {
      f.set({ run89: key }); const page = await open('tasks/TASK-21679?run=RUN-89');
      await waitTrue(page, `${expanded('RUN-89')}==='true'`, 'RUN-89 open');
      await pause(300);
      check('cancelled state', await evaluate(page, `${runBox('RUN-89')}.dataset.runState`), 'cancelled');
      check('origin copy', await evaluate(page, `${runBox('RUN-89')}.textContent.replace(/\\s+/g,' ').includes(${quote(expect().replace(/\s+/g, ' '))})`), true);
      check('six visits kept', await evaluate(page, `${runBox('RUN-89')}.querySelectorAll(${quote(`ol[aria-label="${L('taskRuns.visitsCaption', { run: 'RUN-89' })}"] > li`)}).length`), 6);
      check('not red', await evaluate(page, `!${runBox('RUN-89')}.querySelector('.bg-tier-red-tint')`), true);
      if (key === 'cancelled') await shot(page, 'cancelled');
      else await shot(page, `cancelled-${key}`);
      await closePage(page);
    });
  }

  await step('cant-proceed-held', "Can't proceed holds the run: Held badge from the recorded status, visit shows Can't proceed and its reason", async () => {
    f.set(); const page = await open('tasks/TASK-21695');
    await waitTrue(page, `${expanded('RUN-90')}==='true'`, 'single run opens by default');
    await pause(300);
    check('held state, amber, never red', await evaluate(page, `${runBox('RUN-90')}.dataset.runState==='held' && !${runBox('RUN-90')}.querySelector('.bg-tier-red-tint')`), true);
    check('no Failed pill', await evaluate(page, `![...${runBox('RUN-90')}.querySelectorAll('span')].some(e=>e.textContent===${quote(L('taskRuns.failed'))})`), true);
    check("Can't proceed named in the cause box", await evaluate(page, `${runBox('RUN-90')}.textContent.includes(${quote(L('taskRuns.causeBlocked', { node: L('taskRuns.roleReview') }))})`), true);
    check('recorded reason shown', await evaluate(page, `${runBox('RUN-90')}.textContent.includes(${quote(L('taskRuns.reason', { reason: 'The archive format is not approved for export.' }))})`), true);
    check("visit shows Can't proceed", await evaluate(page, `${runBox('RUN-90')}.textContent.includes(${quote(L('taskRuns.cantProceed'))})`), true);
    check('hold keeps its recovery actions, no cancel-only copy', await evaluate(page, `${runBox('RUN-90')}.textContent.includes(${quote(L('taskRuns.recovery').slice(0, 30))}) && !${runBox('RUN-90')}.textContent.includes(${quote(L('taskRuns.limitNote', { agent: 'engineering_manager' }).slice(0, 20))})`), true);
    check('Subtasks kept for a run-only task', await evaluate(page, `${list}.textContent.includes(${quote(L('tasks.detail.subtasks.heading'))})`), true);
    await shot(page, 'cant-proceed-held');
    await closePage(page);
    // Custom (org/) run: the reserved BLOCK choice is localized, never the engine's fixed English label (round 3, finding 3).
    f.set({ custom: 'block' }); const custom = await open('tasks/TASK-21695');
    await waitTrue(custom, `${expanded('RUN-90')}==='true'`, 'custom run open');
    await pause(300);
    const visit = `${runBox('RUN-90')}.querySelector(${quote(`ol[aria-label="${L('taskRuns.visitsCaption', { run: 'RUN-90' })}"]`)}).lastElementChild`;
    check('custom BLOCK visit shows the localized Can\'t proceed', await evaluate(custom, `${visit}.textContent.includes(${quote(L('taskRuns.cantProceed'))})`), true);
    check('no engine English label in the visit or path', await evaluate(custom, `${quote(L('taskRuns.cantProceed'))}==="Can't proceed" || !${runBox('RUN-90')}.textContent.includes("Can't proceed")`), true);
    check('custom BLOCK keeps its finding', await evaluate(custom, `${visit}.textContent.includes('The archive format is not approved for export.')`), true);
    await evaluate(custom, `${visit}.scrollIntoView({block:'center'}); true`); await pause(150); await shot(custom, 'custom-block');
    await closePage(custom);
  });

  await step('terminal-failed-synthetic', 'SYNTHETIC recorded terminal failure (older Coding run status): red Failed only from the run status', async () => {
    f.set(); const page = await open('tasks/TASK-21697');
    await waitTrue(page, `${expanded('RUN-93')}==='true'`, 'single run open');
    await pause(300);
    check('failed state, red box', await evaluate(page, `${runBox('RUN-93')}.dataset.runState==='failed' && !!${runBox('RUN-93')}.querySelector('.bg-tier-red-tint')`), true);
    check('recorded failure cause shown', await evaluate(page, `${runBox('RUN-93')}.textContent.includes('Synthetic recorded failure: the run ended as failed.')`), true);
    check("no Can't proceed copy on a failure", await evaluate(page, `!${runBox('RUN-93')}.textContent.includes(${quote(L('taskRuns.causeBlocked', { node: L('taskRuns.roleReview') }))})`), true);
    await shot(page, 'terminal-failed-synthetic');
    await closePage(page);
  });

  await step('crash-held', 'A crash holds the run (amber, P1 hold cause), never red failed', async () => {
    f.set(); const page = await open('tasks/TASK-21696');
    await waitTrue(page, `${expanded('RUN-92')}==='true'`, 'single run open');
    await pause(300);
    check('held, not failed', await evaluate(page, `${runBox('RUN-92')}.dataset.runState`), 'held');
    check('P1 hold-cause copy', await evaluate(page, `${runBox('RUN-92')}.textContent.includes(${quote(L('seqwf.v2.cause.taskFailedWithoutResult'))})`), true);
    check('no cancel-only limit copy', await evaluate(page, `!${runBox('RUN-92')}.textContent.includes(${quote(L('taskRuns.limitNote', { agent: 'engineering_manager' }).slice(0, 20))})`), true);
    check('no red failure box', await evaluate(page, `!${runBox('RUN-92')}.querySelector('.bg-tier-red-tint')`), true);
    await shot(page, 'crash-held');
    await closePage(page);
  });

  await step('zero', 'Zero confirmed runs: ordinary rows and the Track unchanged, no run row or Expand all runs', async () => {
    f.set({ runs: 'zero' }); const page = await open('tasks/TASK-21679');
    await waitTrue(page, `${main}.textContent.includes('TASK-21745') && ${main}.textContent.includes('TASK-9000')`, 'rows');
    await pause(500);
    check('no run row', await evaluate(page, `!document.querySelector('[data-run-state]')`), true);
    check('no Expand all runs', await evaluate(page, `!${contains(L('taskRuns.expandAllRuns'))}`), true);
    check('no runs count', await evaluate(page, `!${main}.textContent.includes(${quote(L('tasks.detail.subtasks.countRuns', { count: 0 }))})`), true);
    await shot(page, 'zero-runs');
    await closePage(page);
  });

  await step('loading', 'Loading: count reads runs loading; an inline placeholder takes the runs place; no zero', async () => {
    f.set({}, 'loading'); const page = await open('tasks/TASK-21679');
    await waitTrue(page, `(${countText}||'').includes(${quote(L('tasks.detail.subtasks.runsLoading'))})`, 'runs loading');
    check('inline loading row after the Track', await evaluate(page, `${list}.textContent.includes(${quote(L('taskRuns.loading'))}) && ${main}.textContent.includes('TASK-9000')`), true);
    await evaluate(page, scrollTop); await pause(150); await shot(page, 'loading');
    f.release();
    await waitTrue(page, `Boolean(${toggle('RUN-89')})`, 'runs arrive');
    await closePage(page);
  });

  await step('unavailable-retry', 'Unavailable then Retry: ordinary work stays; Retry rebuilds by run ID without duplicates', async () => {
    f.set({}, 'unavailable'); const page = await open('tasks/TASK-21679');
    await waitTrue(page, `(${countText}||'').includes(${quote(L('tasks.detail.subtasks.runsUnavailable'))})`, 'runs unavailable');
    check('ordinary row and Track visible', await evaluate(page, `${main}.textContent.includes('TASK-9000') && ${main}.textContent.includes('TASK-21745')`), true);
    check('inline unavailable message with Retry', await evaluate(page, `${list}.textContent.includes(${quote(L('taskRuns.unavailableTask'))})`), true);
    check('count: 1 task · 1 Track · runs unavailable (finding 1)', await evaluate(page, countText), [L('tasks.detail.subtasks.countTasks', { count: 1 }), L('tasks.detail.tracks.countTracks', { count: 1 }), L('tasks.detail.subtasks.runsUnavailable')].join(' · '));
    check('no loose node-task rows: top level is task, Track, note (finding 1)', await evaluate(page, topItems), ['TASK-9000', 'TASK-21745', 'note']);
    check('plain node-task links grouped under the Unavailable row', await evaluate(page, `new Set([...${list}.querySelectorAll('[data-runs-note] a')].map(a=>(a.textContent.match(/TASK-8[89]\\d\\d/)||[''])[0]).filter(Boolean)).size`), 9);
    await evaluate(page, scrollTop); await pause(150); await shot(page, 'unavailable');
    f.setRead('ok');
    await clickSrc(page, `[...${list}.querySelectorAll('button')].find(b=>b.textContent===${quote(L('taskRuns.retry'))})`);
    await waitTrue(page, `Boolean(${toggle('RUN-88')}) && Boolean(${toggle('RUN-89')})`, 'rebuilt');
    check('no duplicate run rows', await evaluate(page, `document.querySelectorAll('[id^="run-toggle-"]').length`), 2);
    await evaluate(page, scrollTop); await pause(150); await shot(page, 'unavailable-after-retry');
    await closePage(page);
  });

  await step('stale', 'Stale: retained runs labelled stale with the last load time; count reads (stale)', async () => {
    f.set(); const page = await open('tasks/TASK-21679');
    await waitTrue(page, `Boolean(${toggle('RUN-89')})`, 'loaded');
    f.setRead('network');
    await evaluate(page, `window.dispatchEvent(new Event('visibilitychange')); true`);
    await waitTrue(page, `(${countText}||'').includes(${quote(L('tasks.detail.subtasks.countRunsStale', { count: 2 }))})`, 'stale count');
    check('stale chips on both runs', await evaluate(page, `[...document.querySelectorAll('[data-run-state]')].filter(r=>r.textContent.includes(${quote(L('taskRuns.staleAt', { time: '' }).trim())})).length`), 2);
    check('inline stale message', await evaluate(page, `${list}.textContent.includes(${quote(L('taskRuns.unavailableStale'))})`), true);
    // Finding 4: every run title keeps a visible width and the stale chip overlaps neither the title nor the WORKFLOW label.
    check('titles visible, stale chip overlaps nothing (finding 4)', await evaluate(page, `[...document.querySelectorAll('[data-run-state] h3 button')].every(b=>{
      const row=b.closest('[data-run-state]'),chip=row.querySelector('.border-dashed').getBoundingClientRect(),title=b.querySelector('.text-nav'),label=b.querySelector('.rounded-full').getBoundingClientRect(),tr=title.getBoundingClientRect();
      const hit=r=>!(chip.right<=r.left||chip.left>=r.right||chip.bottom<=r.top||chip.top>=r.bottom);
      return title.clientWidth>=40 && !hit(label) && !hit(tr);})`), true);
    await evaluate(page, scrollTop); await pause(150); await shot(page, 'stale');
    await closePage(page);
  });

  await step('detail-stale', "Only RUN-88's history refresh fails: that row is stale with its own last load time; Retry is scoped to it", async () => {
    f.set(); const page = await open('tasks/TASK-21679?run=RUN-88');
    await waitTrue(page, `${expanded('RUN-88')}==='true'`, 'loaded');
    await waitTrue(page, contains('Revision 1 of the editor save fix.'), 'verified history before refresh');
    f.setDetailRead('network');
    await evaluate(page, `window.dispatchEvent(new Event('visibilitychange')); true`);
    await waitTrue(page, `${runBox('RUN-88')}.textContent.includes(${quote(L('taskRuns.unavailableRunStale'))})`, 'run stale message');
    check('stale chip with a time on RUN-88 (finding 5)', await evaluate(page, `/\\d\\d:\\d\\d/.test(${runBox('RUN-88')}.querySelector('.border-dashed')?.textContent ?? '')`), true);
    check('RUN-89 not marked stale', await evaluate(page, `!${runBox('RUN-89')}.querySelector('.border-dashed')`), true);
    check('list count not stale', await evaluate(page, countText), [L('tasks.detail.subtasks.countTasks', { count: 1 }), L('tasks.detail.tracks.countTracks', { count: 1 }), L('tasks.detail.subtasks.countRuns', { count: 2 })].join(' · '));
    check('Retry inside RUN-88 only', await evaluate(page, `[...${runBox('RUN-88')}.querySelectorAll('button')].some(b=>b.textContent===${quote(L('taskRuns.retry'))}) && ![...${runBox('RUN-89')}.querySelectorAll('button')].some(b=>b.textContent===${quote(L('taskRuns.retry'))})`), true);
    await evaluate(page, `${toggle('RUN-88')}.scrollIntoView({block:'start'}); true`); await pause(150); await shot(page, 'detail-stale');
    f.setDetailRead('ok');
    await clickSrc(page, `[...${runBox('RUN-88')}.querySelectorAll('button')].find(b=>b.textContent===${quote(L('taskRuns.retry'))})`);
    await waitTrue(page, `!${runBox('RUN-88')}.querySelector('.border-dashed')`, 'Retry clears stale');
    await closePage(page);
  });

  await step('custom-return-limit', 'Custom run: pinned names/choices; refused third return (limit_exhausted, served target) reads requested, not started', async () => {
    f.set({ custom: 'return' }); const page = await open('tasks/TASK-21679?run=RUN-89');
    await waitTrue(page, `${expanded('RUN-89')}==='true'`, 'RUN-89 open');
    await pause(300);
    const box = runBox('RUN-89');
    check('pinned workflow name in the title (finding 3)', await evaluate(page, `${toggle('RUN-89')}.textContent.includes('Quarterly report · Verify Q3 totals')`), true);
    check('pinned node titles and choice label (finding 3)', await evaluate(page, `['Write report','Check facts','Correct totals'].every(s=>${box}.textContent.includes(s)) && !${box}.textContent.includes(${quote(L('taskRuns.roleDeveloper'))})`), true);
    check('refused return names the served target (finding 2)', await evaluate(page, `${box}.textContent.includes(${quote(L('taskRuns.returnRequested', { node: 'Write report' }))})`), true);
    check('return-limit counter uses the pinned name', await evaluate(page, `${box}.textContent.includes(${quote(L('taskRuns.returnsUsed', { node: 'Write report', used: 2, limit: 2 }))})`), true);
    check('cancel-only note', await evaluate(page, `${box}.textContent.includes(${quote(L('taskRuns.limitNote', { agent: 'engineering_manager' }).slice(0, 20))})`), true);
    check('held visit finding kept', await evaluate(page, `${box}.textContent.includes('The Restore button stays enabled while restoring.')`), true);
    check('no overflow', await evaluate(page, overflow), true);
    await evaluate(page, `${toggle('RUN-89')}.scrollIntoView({block:'start'}); true`); await pause(150); await shot(page, 'custom-return-limit');
    await closePage(page);
  });

  await step('custom-cancelled', 'Custom run cancelled at the return limit: the refused visit stays requested, not started (no return arrow, path not Returned)', async () => {
    for (const used of [2, 1]) {
      f.set({ custom: 'cancelled', used }); const page = await open('tasks/TASK-21679?run=RUN-89');
      await waitTrue(page, `${expanded('RUN-89')}==='true'`, 'RUN-89 open');
      await pause(300);
      const box = runBox('RUN-89');
      const visit = `${box}.querySelector(${quote(`ol[aria-label="${L('taskRuns.visitsCaption', { run: 'RUN-89' })}"]`)}).lastElementChild`;
      const chip = `${box}.querySelector(${quote(`ol[aria-label="${L('taskRuns.pathAria', { run: 'RUN-89' })}"]`)}).lastElementChild`;
      check(`cancelled state (used ${used})`, await evaluate(page, `${box}.dataset.runState`), 'cancelled');
      check(`visit 6 requested, not started after cancellation (used ${used})`, await evaluate(page, `${visit}.textContent.includes(${quote(L('taskRuns.returnRequested', { node: 'Write report' }))})`), true);
      check(`visit 6 keeps its choice and finding (used ${used})`, await evaluate(page, `${visit}.textContent.includes('Correct totals') && ${visit}.textContent.includes('The Restore button stays enabled while restoring.')`), true);
      check(`visit 6 has no return arrow (used ${used})`, await evaluate(page, `![...${visit}.querySelectorAll('.sr-only')].some(e=>e.textContent.trim()===${quote(L('taskRuns.returnsTo'))})`), true);
      check(`path does not announce Returned for visit 6 (used ${used})`, await evaluate(page, `!${chip}.textContent.includes(${quote(L('taskRuns.pathReturned'))}) && ${chip}.textContent.includes(${quote(L('taskRuns.pathReturnRequested'))})`), true);
      // The spent-allowance sentence only when the served counter is at its limit, never from a cap alone.
      check(`limit sentence only when the counter is spent (used ${used})`, await evaluate(page, used >= 2 ? `${visit}.textContent.includes(${quote(L('taskRuns.returnNotStartedDetail'))})`
        : `${visit}.textContent.includes(${quote(L('taskRuns.returnNotStartedNoVisit'))}) && !${visit}.textContent.includes(${quote(L('taskRuns.returnNotStartedDetail'))})`), true);
      check(`earlier returns still read as returns (used ${used})`, await evaluate(page, `[...${box}.querySelector(${quote(`ol[aria-label="${L('taskRuns.visitsCaption', { run: 'RUN-89' })}"]`)}).children].slice(0, 5).filter(li=>[...li.querySelectorAll('.sr-only')].some(e=>e.textContent.trim()===${quote(L('taskRuns.returnsTo'))})).length`), 2);
      check('no overflow', await evaluate(page, overflow), true);
      await evaluate(page, `${visit}.scrollIntoView({block:'center'}); true`); await pause(150); await shot(page, `custom-cancelled-used${used}`);
      await closePage(page);
    }
  });

  await step('custom-other-cap', 'Custom run held at another cap (limit_exhausted, no served target): no return-limit guidance', async () => {
    f.set({ custom: 'cap' }); const page = await open('tasks/TASK-21679?run=RUN-89');
    await waitTrue(page, `${expanded('RUN-89')}==='true'`, 'RUN-89 open');
    await pause(300);
    const box = runBox('RUN-89');
    check('P1 cause: a run limit is exhausted', await evaluate(page, `${box}.textContent.includes(${quote(L('seqwf.v2.cause.limitExhausted'))})`), true);
    check('no cancel-only / return-limit copy (finding 2)', await evaluate(page, `!${box}.textContent.includes(${quote(L('taskRuns.limitNote', { agent: 'engineering_manager' }).slice(0, 20))}) && !${box}.textContent.includes(${quote(L('taskRuns.returnsUsed', { node: 'Write report', used: 0, limit: 2 }))})`), true);
    check('no requested-not-started copy', await evaluate(page, `!${box}.textContent.includes(${quote(L('taskRuns.returnRequested', { node: 'Write report' }))})`), true);
    await evaluate(page, `${toggle('RUN-89')}.scrollIntoView({block:'start'}); true`); await pause(150); await shot(page, 'custom-other-cap');
    await closePage(page);
  });

  await step('slow-back', 'Back with a run list that answers after 8.6 s: restore on readiness; user interaction cancels a pending restore', async () => {
    f.set(); const page = await open('tasks/TASK-21679?run=RUN-89');
    await waitTrue(page, `${expanded('RUN-89')}==='true'`, 'RUN-89 open');
    await pause(300);
    const visitLink = `[...(${runBox('RUN-89')}?.querySelectorAll('a') ?? [])].find(a=>a.textContent.includes('TASK-8904'))`;
    await waitTrue(page, `Boolean(${visitLink})`, 'expanded visit link');
    await evaluate(page, `${visitLink}.scrollIntoView({block:'center'}); true`);
    const scrolled = await evaluate(page, `document.querySelector('main .overflow-y-auto').scrollTop`);
    await clickSrc(page, visitLink);
    await waitTrue(page, `location.pathname.endsWith('/tasks/TASK-8904')`, 'node task opened');
    f.setRead('loading');
    await evaluate(page, `history.back(); true`);
    await waitTrue(page, `location.pathname.endsWith('/tasks/TASK-21679')`, 'back');
    await pause(8600); f.release();
    await waitTrue(page, `document.activeElement===${visitLink}`, 'restored after readiness (finding 7)');
    await pause(200);
    check('focus on the opened link after a slow list (finding 7)', await evaluate(page, `document.activeElement===${visitLink}`), true);
    check('scroll restored (±40px)', Math.abs(await evaluate(page, `document.querySelector('main .overflow-y-auto').scrollTop`) - scrolled) <= 40, true);
    check('link inside the viewport', await evaluate(page, `(()=>{const r=${visitLink}.getBoundingClientRect();return r.top>=0&&r.bottom<=innerHeight;})()`), true);
    await shot(page, 'slow-back');
    // Interaction cancels: go again, interact while the list is still loading; no later jump or focus move.
    await clickSrc(page, visitLink);
    await waitTrue(page, `location.pathname.endsWith('/tasks/TASK-8904')`, 'node task opened again');
    f.setRead('loading');
    await evaluate(page, `history.back(); true`);
    await waitTrue(page, `location.pathname.endsWith('/tasks/TASK-21679')`, 'back again');
    await pause(400);
    await evaluate(page, `window.dispatchEvent(new PointerEvent('pointerdown')); document.querySelector('main .overflow-y-auto').scrollTop=0; true`);
    f.release();
    await waitTrue(page, `Boolean(${visitLink})`, 'rows after release');
    await pause(600);
    check('no restore after user interaction', await evaluate(page, `document.activeElement!==${visitLink} && document.querySelector('main .overflow-y-auto').scrollTop===0`), true);
    await closePage(page);
  });

  await step('cold-back', 'Cold Back (child reloaded, parent task GET delayed 500 ms): scroll and focus restore once the real scroll surface mounts', async () => {
    f.set();
    // No sessionStorage.clear() in this page's init: the reload and the Back load are new documents.
    const page = await openPage(`${base}/orgs/${org}/tasks/TASK-21679?run=RUN-89`, { width, height: 900, init: `${seedLocale(locale)}\nlocalStorage.setItem('happyranch.theme','light');` });
    await waitTrue(page, `${expanded('RUN-89')}==='true'`, 'RUN-89 open');
    await pause(300);
    const visitLink = `[...(${runBox('RUN-89')}?.querySelectorAll('a') ?? [])].find(a=>a.textContent.includes('TASK-8904'))`;
    await waitTrue(page, `Boolean(${visitLink})`, 'expanded visit link');
    await evaluate(page, `${visitLink}.scrollIntoView({block:'center'}); true`);
    await pause(150);
    const scrolled = await evaluate(page, `document.querySelector('main .overflow-y-auto').scrollTop`);
    const linkY = await evaluate(page, `${visitLink}.getBoundingClientRect().top`);
    check('scrolled away from the top before opening', scrolled > 100, true);
    await clickSrc(page, visitLink);
    await waitTrue(page, `location.pathname.endsWith('/tasks/TASK-8904')`, 'node task opened');
    await pause(300);
    await evaluate(page, `location.reload(); true`);
    await pause(1000);
    await waitTrue(page, `location.pathname.endsWith('/tasks/TASK-8904') && document.readyState==='complete'`, 'child reloaded');
    check('saved return survives the child reload', await evaluate(page, `Object.keys(sessionStorage).some(k=>k.includes('taskSubtasks.return')&&sessionStorage.getItem(k).includes('TASK-8904'))`), true);
    f.setParentDelay(500);
    await evaluate(page, `history.back(); true`);
    await waitTrue(page, `location.pathname.endsWith('/tasks/TASK-21679')`, 'back');
    await waitTrue(page, `Boolean(${visitLink})`, 'rows after the delayed classification');
    f.setParentDelay(0);
    await waitTrue(page, `document.activeElement===${visitLink}`, 'cold Back restores focus (round 3, finding 2)');
    await pause(200);
    check('cold Back: focus on the opened link', await evaluate(page, `document.activeElement===${visitLink}`), true);
    check('cold Back: scroll restored (±40px)', Math.abs(await evaluate(page, `document.querySelector('main .overflow-y-auto').scrollTop`) - scrolled) <= 40, true);
    check('cold Back: link where it was (±40px)', Math.abs(await evaluate(page, `${visitLink}.getBoundingClientRect().top`) - linkY) <= 40, true);
    await shot(page, 'cold-back');
    await closePage(page);
  });

  await step('hit-areas', 'Expand all runs, each run disclosure and run ID link have 44px-tall hit areas (web/ARCHITECTURE.md 44px controls)', async () => {
    f.set(); const page = await open('tasks/TASK-21679');
    await waitTrue(page, `Boolean(${toggle('RUN-88')}) && Boolean(${toggle('RUN-89')})`, 'run rows');
    const expandAll = `[...${list}.querySelectorAll('button')].find(b=>b.textContent.trim()===${quote(L('taskRuns.expandAllRuns'))})`;
    const ready = await waitTrue(page, `Boolean(${expandAll})`, 'Expand all runs');
    check('Expand all runs present', ready, true);
    const targets = [['Expand all runs', expandAll]];
    for (const run of ['RUN-88', 'RUN-89']) targets.push([`${run} disclosure`, toggle(run)], [`${run} ID link`, `${runBox(run)}.querySelector(${quote(`a[aria-label="${L('taskRuns.view')} ${run}"]`)})`]);
    for (const [name, el] of targets) {
      await evaluate(page, `${el}.scrollIntoView({block:'center'}); true`); await pause(100);
      // Box height plus real hit-testing 2px inside its top and bottom edges (the box is not covered by a neighbour).
      const m = await evaluate(page, `(()=>{const e=${el};if(!e)return null;const r=e.getBoundingClientRect(),x=r.left+r.width/2,hit=y=>{const t=document.elementFromPoint(x,y);return !!t&&(t===e||e.contains(t));};return {h:Math.round(r.height*10)/10,top:hit(r.top+2),bottom:hit(r.bottom-2)};})()`);
      check(`${name}: present and 44px tall (height ${m?.h})`, !!m && m.h >= 43.5, true);
      check(`${name}: whole box hit-testable`, !!m && m.top && m.bottom, true);
    }
    await evaluate(page, scrollTop); await pause(150); await shot(page, 'hit-areas');
    await closePage(page);
  });

  await step('cold-back-recall', 'Cold Back with 14 extra subtasks above the runs and only the parent /recall delayed 950 ms: the restore waits for the ordinary rows; the focused link stays where it was', async () => {
    for (const [run, visit] of [['RUN-88', 'TASK-8801'], ['RUN-89', 'TASK-8904']]) {
      f.set({ siblings: 14 });
      const page = await openPage(`${base}/orgs/${org}/tasks/TASK-21679?run=${run}`, { width, height: 900, init: `${seedLocale(locale)}\nlocalStorage.setItem('happyranch.theme','light');` });
      const visitLink = `[...(${runBox(run)}?.querySelectorAll('a') ?? [])].find(a=>a.textContent.includes(${quote(visit)}))`;
      const track = `document.querySelector('[aria-controls="track-steps-TASK-21745"]')`;
      const scroller = `document.querySelector('main .overflow-y-auto')`;
      await waitTrue(page, `${expanded(run)}==='true' && Boolean(${track})`, `${run} open`);
      check(`${run}: 14 extra subtasks listed above the runs`, await evaluate(page, `new Set([...${list}.querySelectorAll('a[href]')].map(a=>a.getAttribute('href')).filter(h=>/\\/tasks\\/TASK-90[12]\\d$/.test(h))).size`), 14);
      await pause(300);
      // Scroll only the page's own scroll surface, as a user does (scrollIntoView would also scroll its ancestors).
      await evaluate(page, `(()=>{const sc=${scroller},r=${visitLink}.getBoundingClientRect(),s=sc.getBoundingClientRect();sc.scrollTop+=r.top-s.top-sc.clientHeight/2;return true;})()`);
      await pause(150);
      const scrolled = await evaluate(page, `${scroller}.scrollTop`);
      // The link's offset inside the scrolled content: unchanged unless rows are inserted above it.
      const contentY = `(()=>{const sc=${scroller};return Math.round(${visitLink}.getBoundingClientRect().top-sc.getBoundingClientRect().top+sc.scrollTop);})()`;
      const linkOffset = await evaluate(page, contentY);
      check(`${run}: scrolled away from the top before opening`, scrolled > 300, true);
      await clickSrc(page, visitLink);
      await waitTrue(page, `location.pathname.endsWith('/tasks/${visit}')`, 'visit task opened');
      await pause(300);
      await evaluate(page, `location.reload(); true`);
      await pause(1000);
      await waitTrue(page, `location.pathname.endsWith('/tasks/${visit}') && document.readyState==='complete'`, 'child reloaded');
      // The position the page saved when the link was opened (the harness click may scroll first).
      const savedTop = await evaluate(page, `(()=>{const k=Object.keys(sessionStorage).find(k=>k.includes('taskSubtasks.return'));const v=k&&JSON.parse(sessionStorage.getItem(k));return v&&v.href.endsWith('/${visit}')?v.top:null;})()`);
      check(`${run}: return position saved across the child reload`, typeof savedTop === 'number' && savedTop > 300, true);
      f.setRecallDelay(950);
      await evaluate(page, `history.back(); true`);
      await waitTrue(page, `location.pathname.endsWith('/tasks/TASK-21679')`, 'back');
      await waitTrue(page, `Boolean(${visitLink})`, 'run link mounted');
      // Stimulus presence: the run link is back while recall (ordinary rows, Track) is still pending.
      check(`${run}: recall still pending when the run link mounted`, await evaluate(page, `!${track} && document.activeElement!==${visitLink}`), true);
      const ready = await waitTrue(page, `Boolean(${track}) && document.activeElement===${visitLink}`, 'Track rows and restored focus');
      f.setRecallDelay(0);
      check(`${run}: restored after the Track rows appeared`, ready, true);
      await pause(750);
      check(`${run}: focus on the opened link`, await evaluate(page, `document.activeElement===${visitLink}`), true);
      const finalTop = await evaluate(page, `${scroller}.scrollTop`);
      const finalOffset = await evaluate(page, contentY);
      // Where the link sat in the scroll surface when it was opened: its content offset minus the saved scrollTop.
      const savedY = await evaluate(page, `Math.round(${scroller}.getBoundingClientRect().top)`) + linkOffset - savedTop;
      const finalY = await evaluate(page, `Math.round(${visitLink}.getBoundingClientRect().top)`);
      check(`${run}: final scrollTop is the saved one (±4px; saved ${savedTop}, final ${finalTop})`, Math.abs(finalTop - savedTop) <= 4, true);
      check(`${run}: no rows inserted above the link after the restore (±4px; offset before ${linkOffset}, final ${finalOffset})`, Math.abs(finalOffset - linkOffset) <= 4, true);
      check(`${run}: focused link at its saved viewport position (±4px; saved y ${savedY}, final y ${finalY})`, Math.abs(finalY - savedY) <= 4, true);
      check(`${run}: focused link inside the viewport`, await evaluate(page, `(()=>{const r=${visitLink}.getBoundingClientRect();return r.top>=0&&r.bottom<=innerHeight;})()`), true);
      await shot(page, `cold-back-recall-${run.toLowerCase()}`);
      await closePage(page);
    }
  });

  // Round 5: the Track's default disclosure is taken from the complete rows, before the Back restore runs. A completed
  // Track (collapsed by default with 6+ children) stays collapsed and the failed Track stays open, whichever of the
  // classification (task GET) and /recall reads answers first; the focused link keeps its viewport position.
  for (const kind of ['completed', 'failed']) {
    await step(`cold-back-track-${kind}`, `Cold Back with 14 extra subtasks and the ${kind} Track left untouched, both response orders: disclosure, focus and viewport position settle as before`, async () => {
      const height = width <= 390 ? 844 : 900;
      const want = kind === 'completed' ? 'false' : 'true';
      const visit = 'TASK-8801';
      const track = `document.querySelector('[aria-controls="track-steps-TASK-21745"]')`;
      const scroller = `document.querySelector('main .overflow-y-auto')`;
      const visitLink = `[...(${runBox('RUN-88')}?.querySelectorAll('a') ?? [])].find(a=>a.textContent.includes(${quote(visit)}))`;
      // [classification delay, recall delay] on Back: classification first, then recall first.
      for (const [order, parentMs, recallMs] of [['classification first', 0, 950], ['recall first', 950, 300]]) {
        f.set({ siblings: 14, ...(kind === 'completed' ? { track: 'completed' } : {}) });
        const page = await openPage(`${base}/orgs/${org}/tasks/TASK-21679?run=RUN-88`, { width, height, init: `${seedLocale(locale)}\nlocalStorage.setItem('happyranch.theme','light');` });
        await waitTrue(page, `${expanded('RUN-88')}==='true' && Boolean(${track}) && Boolean(${visitLink})`, 'RUN-88 open with the Track');
        await pause(400);
        check(`${order}: ${kind} Track starts ${want === 'true' ? 'open' : 'collapsed'} (default, untouched)`, await evaluate(page, `${track}.getAttribute('aria-expanded')`), want);
        // Scroll only the page's scroll surface so the link sits near the bottom of the viewport (drift would hide it).
        await evaluate(page, `(()=>{const sc=${scroller};sc.scrollTop+=${visitLink}.getBoundingClientRect().top-(innerHeight-85);return true;})()`);
        await pause(200);
        const before = await evaluate(page, `[${scroller}.scrollTop, Math.round(${visitLink}.getBoundingClientRect().top)]`);
        // Direct click: real mouse input at the visible link, no scrolling first.
        const box = await evaluate(page, `(r=>({x:r.x+r.width/2,y:r.y+r.height/2}))(${visitLink}.getBoundingClientRect())`);
        for (const type of ['mouseMoved', 'mousePressed', 'mouseReleased']) await h.cdp.send('Input.dispatchMouseEvent', { type, ...box, button: 'left', clickCount: 1 }, page.sessionId);
        await waitTrue(page, `location.pathname.endsWith('/tasks/${visit}')`, 'visit task opened');
        await pause(300);
        await evaluate(page, `location.reload(); true`);
        await pause(1000);
        await waitTrue(page, `location.pathname.endsWith('/tasks/${visit}') && document.readyState==='complete'`, 'child reloaded');
        const savedTop = await evaluate(page, `(()=>{const k=Object.keys(sessionStorage).find(k=>k.includes('taskSubtasks.return'));const v=k&&JSON.parse(sessionStorage.getItem(k));return v&&v.href.endsWith('/${visit}')?v.top:null;})()`);
        check(`${order}: the click saved the scrolled position (saved ${savedTop}, before ${before[0]})`, typeof savedTop === 'number' && Math.abs(savedTop - before[0]) <= 1, true);
        check(`${order}: no Track choice saved (left untouched)`, await evaluate(page, `!Object.keys(sessionStorage).some(k=>k.includes('taskTracks.collapsed'))`), true);
        f.setParentDelay(parentMs); f.setRecallDelay(recallMs); f.served.length = 0;
        await evaluate(page, `history.back(); true`);
        await waitTrue(page, `location.pathname.endsWith('/tasks/TASK-21679')`, 'back');
        await waitTrue(page, `Boolean(${visitLink})`, 'run link mounted');
        // Stimulus presence: the reads were answered in this order, and with classification first the list mounted
        // (run link back) while /recall was still pending.
        const pending = await evaluate(page, `Boolean(document.querySelector('[data-subtasks][data-subtasks-loading]')) && !${track} && document.activeElement!==${visitLink}`);
        if (parentMs < recallMs) check(`${order}: list mounted with /recall still pending`, pending, true);
        await waitTrue(page, `Boolean(${track})`, 'Track row');
        check(`${order}: Back reads answered ${parentMs < recallMs ? 'task, then recall' : 'recall, then task'}`, f.served.slice(0, 2), parentMs < recallMs ? ['task', 'recall'] : ['recall', 'task']);
        const ready = await waitTrue(page, `Boolean(${track}) && !document.querySelector('[data-subtasks][data-subtasks-loading]') && document.activeElement===${visitLink}`, 'rows and restored focus');
        f.setParentDelay(0); f.setRecallDelay(0);
        check(`${order}: restored once the rows were complete`, ready, true);
        await pause(800);
        const after = await evaluate(page, `[${scroller}.scrollTop, Math.round(${visitLink}.getBoundingClientRect().top)]`);
        check(`${order}: ${kind} Track disclosure unchanged (aria-expanded ${want})`, await evaluate(page, `${track}.getAttribute('aria-expanded')`), want);
        check(`${order}: focus on the opened link`, await evaluate(page, `document.activeElement===${visitLink}`), true);
        check(`${order}: scrollTop restored (±4px; saved ${savedTop}, final ${after[0]})`, Math.abs(after[0] - savedTop) <= 4, true);
        check(`${order}: link at its viewport y (±4px; before ${before[1]}, final ${after[1]})`, Math.abs(after[1] - before[1]) <= 4, true);
        check(`${order}: focused link visible inside the viewport`, await evaluate(page, `(()=>{const e=${visitLink},r=e.getBoundingClientRect(),s=${scroller}.getBoundingClientRect(),t=document.elementFromPoint(r.left+r.width/2,r.top+r.height/2);return r.top>=s.top&&r.bottom<=Math.min(innerHeight,s.bottom)&&!!t&&(t===e||e.contains(t));})()`), true);
        await shot(page, `cold-back-track-${kind}-${order === 'recall first' ? 'recall-first' : 'classification-first'}`);
        await closePage(page);
      }
    });
  }

  await step('single-run', 'Single run, no other children: Subtasks stays and the run opens by default', async () => {
    f.set(); const page = await open('tasks/TASK-21690');
    await waitTrue(page, `${expanded('RUN-91')}==='true'`, 'single run open');
    await pause(300);
    check('count reads 1 run', await evaluate(page, countText), L('tasks.detail.subtasks.countRuns', { count: 1 }));
    check('Now line names QA', await evaluate(page, `${runBox('RUN-91')}.textContent.includes(${quote(L('taskRuns.nowVisit', { node: L('taskRuns.roleQA'), count: 3 }))})`), true);
    await shot(page, 'single-run');
    await closePage(page);
  });

  await step('fixed-cancelling-paused', 'Completed path (RUN-88 fixed) and Cancelling with the task-paused note', async () => {
    f.set({ run88: 'fixed' }); let page = await open('tasks/TASK-21679?run=RUN-88');
    await waitTrue(page, `${expanded('RUN-88')}==='true'`, 'open');
    await pause(300);
    check('completed with the return kept in the line', await evaluate(page, `${runBox('RUN-88')}.dataset.runState==='completed' && ${runBox('RUN-88')}.textContent.includes(${quote(L('taskRuns.lineReturnItem', { node: L('taskRuns.roleReview'), count: 2 }))})`), true);
    check('Complete end chip', await evaluate(page, `${runBox('RUN-88')}.querySelector('ol').textContent.includes(${quote(L('taskRuns.destComplete'))})`), true);
    await shot(page, 'completed-fixed');
    await closePage(page);
    f.set({ run88: 'cancelling', paused: true }); page = await open('tasks/TASK-21679');
    await waitTrue(page, `Boolean(${toggle('RUN-88')})`, 'loaded');
    check('Cancelling pill and line', await evaluate(page, `${runBox('RUN-88')}.textContent.includes(${quote(L('taskRuns.cancelling'))}) && ${runBox('RUN-88')}.textContent.includes(${quote(L('taskRuns.cancellingLine'))})`), true);
    check('task-paused note', await evaluate(page, `${list}.textContent.includes(${quote(L('taskRuns.paused'))})`), true);
    await evaluate(page, scrollTop); await pause(150); await shot(page, 'cancelling-paused');
    await closePage(page);
  });
}
