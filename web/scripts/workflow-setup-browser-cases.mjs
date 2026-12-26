import { createTaskRunGroupingFixture, runTaskRunGroupingCases } from './task-run-grouping-browser-cases.mjs';
import { runWorkflowViewCases } from './workflow-views-browser-cases.mjs';
import { createSubtasksFixture, runSubtasksCases } from './task-run-subtasks-browser-cases.mjs';
import { createRunHistoryFixture, runRunHistoryCases } from './task-run-history-browser-cases.mjs';
import { journalKey, sha, canonical, hex32, oldClaimJournal, setupClaim, journalRecord, settlementProofs } from './setup-journal-seed.mjs';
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
/** Withdrawn from Setup and authoring (THR-436 PR 3). The fixture still serves it the way an
 * older (three-pin) server does, so each case can prove the web never offers it. */
export const DRAFT = 'release/happyranch/draft-review';
const CONNECT_PROFILE = 'a'.repeat(40);
const CUSTOM = org => `org/${org}/${'c'.repeat(32)}`;

export function createWorkflowSetupFixture(seed, baseAgent, org, orgSettings) {
  // Independent baseline databases reuse IDs; namespace only the browser copy.
  seed = copy(seed);
  seed.history?.forEach((detail, index) => { detail.run.id += `-history-${index + 1}`; });
  // Settings are keyed by org AND workflow identity. `active` is the workflow a
  // case drives; view/setCurrent/current default to it.
  let current, definitionMode, readMode, mutationMode, lookupMode, authoringMode, active = CODING;
  let general, manualTools, validations, secretsMode, secretReads;
  let binaryMode, binaryReads, registrations, registeredBinary, connect, mintMode, mints, candidate, statusMode;
  let founderMode, founderReads, capacityMode, capacityReads, secretWriteMode, secretWrites;
  let held = [], heldLookups = [], heldReads = [], originals = new Map();
  const json = (res, status, body) => {
    res.writeHead(status, { 'content-type': 'application/json', 'cache-control': 'no-store' });
    res.end(JSON.stringify(body));
  };
  const fail = (res, status, code) => json(res, status, { detail: { code } });
  // Old-server and original-operation stimuli come from real retained history.
  // Keep the current server's Setup export intact for two-pin reads.
  const retained = seed.history?.find(d => d.run.definition.identity === DRAFT);
  const draft = seed.definitions.definitions.find(d => d.pin.identity === DRAFT)
    ?? (retained && { id: retained.run.definition_id, pin: retained.run.definition, definition_json: retained.definition_json });
  const currentPins = seed.definitions.definitions.filter(d => d.pin.identity !== DRAFT);
  const oldPins = draft ? [...currentPins, draft] : currentPins;
  const latestPin = identity => copy(oldPins.filter(d => d.pin.identity === identity)
    .sort((a, b) => b.pin.version - a.pin.version)[0].pin);
  // Draft → Review baseline: the exported generic Coding view re-pinned to the
  // exported Draft v1 pin with that definition's limits (controlled stimulus).
  const draftLimits = () => {
    const def = JSON.parse(draft.definition_json);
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
  const history = createRunHistoryFixture(seed, org);
  // Controlled response data only (no validity/CAS/fence decision): the receipt an
  // older server returned for `command`, recorded as the committed original.
  const commit = (slug, command) => {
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
    return receipt;
  };
  // Old three-pin authoring rows: Coding and Draft presets plus a same-name org workflow.
  const authoring = () => {
    const def = identity => oldPins.filter(d => d.pin.identity === identity).sort((a, b) => b.pin.version - a.pin.version)[0];
    const preset = (identity, name) => { const d = def(identity); const nodes = JSON.parse(d.definition_json).nodes.map(n => n.id);
      return { identity, version: d.pin.version, definition_id: d.id, definition_digest: d.pin.definition_digest, source_digest: d.pin.source_digest,
        origin: 'release', actions: ['view'], name, node_count: nodes.length, node_names: nodes, path_count: nodes.length }; };
    const document = { format: 'org-workflow@1', name: 'Draft → Review', nodes: [
      { key: '0000000000000001', name: 'Write the brief', responsibilities: 'Write it.', paths: [{ label: 'Ready', to: { kind: 'auto' } }] },
      { key: '0000000000000002', name: 'Check the brief', responsibilities: 'Check it.', paths: [{ label: 'Approve', to: { kind: 'complete' } }] }] };
    const custom = { identity: CUSTOM(org), version: 1, definition_id: 'seq-definition-' + 'c'.repeat(64), definition_digest: 'c'.repeat(64), source_digest: 'c'.repeat(64),
      origin: 'org', actions: ['view', 'edit'], name: document.name, node_count: 2, node_names: document.nodes.map(n => n.name), path_count: 2 };
    const coding = preset(CODING, 'Coding'), draft = preset(DRAFT, 'Draft → Review');
    return { coding, draft, custom, details: {
      [coding.definition_id]: { ...coding, definition: JSON.parse(def(CODING).definition_json) },
      [draft.definition_id]: { ...draft, definition: JSON.parse(def(DRAFT).definition_json) },
      [custom.definition_id]: { ...custom, document, high_water: '0000000000000002', resolved: [] } } };
  };
  const fixture = {
    seed, grouping, subtasks, history, draftLimits,
    authoring,
    reset({ state = 'Disabled', definitions = 'current', read = 'ok', workflow = CODING, other = 'Disabled', authoringList = 'three-pin' } = {}) {
      history.active = false; authoringMode = authoringList;
      general = null; manualTools = false; validations = []; secretsMode = null; secretReads = [];
      binaryMode = 'ok'; binaryReads = []; registrations = []; registeredBinary = null;
      connect = false; mintMode = 'ok'; mints = []; candidate = null; statusMode = 'ok';
      founderMode = null; founderReads = []; capacityMode = null; capacityReads = [];
      secretWriteMode = null; secretWrites = [];
      held = []; heldLookups = []; heldReads = []; originals = new Map(); active = workflow;
      const otherId = workflow === CODING ? DRAFT : CODING;
      // `other` seeds the same org's other workflow; OTHER org starts Disabled for both.
      current = { [org]: { [workflow]: state === 'none' ? null : state === 'legacy' ? legacy() : view(1, state, workflow),
        [otherId]: other === 'none' || !draft ? null : view(1, other, otherId) },
        [OTHER]: { [CODING]: view(1, 'Disabled', CODING), [DRAFT]: draft ? view(1, 'Disabled', DRAFT) : null } };
      definitionMode = definitions; readMode = read; mutationMode = 'ok'; lookupMode = 'ok';
    },
    /** An original an older web sent and an older server committed, before this page existed. */
    seedOriginal(command, slug = org) { return copy(commit(slug, command)); },
    setAuthoring(mode) { authoringMode = mode; },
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
    enableManualTools() { manualTools = true; },
    releaseValidation() { validations.shift()?.(); },
    setBinaries(mode) { binaryMode = mode; },
    releaseBinaryRead() { binaryReads.shift()?.(); },
    releaseRegistration() { registrations.shift()?.(); },
    enableConnect() { connect = true; },
    setMint(mode) { mintMode = mode; },
    releaseMint() { mints.shift()?.(); },
    setCandidate(id, state) {
      candidate = { operation_id: id, state, retry_eligible: state === 'failed_retryable',
        profile_state: state === 'connected' ? 'committed' : null, reason: null };
    },
    setConnectStatus(mode) { statusMode = mode; },
    setFounderRead(mode) { founderMode = mode; },
    releaseFounderRead() { founderReads.shift()?.(); },
    setCapacityRead(mode) { capacityMode = mode; },
    releaseCapacityRead() { capacityReads.shift()?.(); },
    setSecretWrite(mode) { secretWriteMode = mode; },
    releaseSecretWrite() { secretWrites.shift()?.(); },
    setSecrets(mode) { secretsMode = mode; },
    releaseSecretRead() { secretReads.shift()?.(); },
    seedGeneral(cleanup) {
      if (!general) {
        general = copy(orgSettings);
        general.org.working_hours.enabled = false;
      }
      general.org.shared_artifacts.automatic_cleanup = cleanup;
      general.org.shared_artifacts.effective_status = cleanup ? 'enabled' : 'off';
    },
    handle(req, res, path, row) {
      if (connect && path === '/api/v1/auth/registration-token/runtime' && req.method === 'POST') {
        const mode = mintMode;
        if (row.delivery) Object.assign(row.delivery, { handlerInvoked: true, bodyComplete: false });
        let raw = '';
        req.on('data', chunk => { raw += chunk; });
        req.on('end', () => {
          if (row.delivery) row.delivery.bodyComplete = req.complete;
          try {
            const { name, purpose } = JSON.parse(raw);
            if (!['codex', 'claude', CONNECT_PROFILE].includes(name) || !['binary', 'adapter'].includes(purpose)) {
              fail(res, 422, 'synthetic_invalid_mint');
              return;
            }
            row.mint = { name, purpose };
          } catch {
            fail(res, 422, 'synthetic_invalid_mint');
            return;
          }
          const reply = () => json(res, 200, { token: 'fixture-only', expires_at: Math.floor(Date.now() / 1000) + 60 });
          if (mode === 'hold') mints.push(reply);
          else if (mode === 'drop') req.socket.destroy();
          else if (mode === 'unknown') fail(res, 502, 'incomplete_body');
          else reply();
        });
        return true;
      }
      if (connect && path === '/api/v1/health/prereqs' && req.method === 'GET') {
        json(res, 200, { prereqs: [] });
        return true;
      }
      if (connect && path === '/api/v1/runtime/custom-cli/status' && req.method === 'GET') {
        row.statusStimulus = statusMode;
        if (statusMode === 'denied') fail(res, 403, 'synthetic_status_denied');
        else json(res, 200, { wrapper_destination: '/private/connect-wrapper',
          operation_id: null, state: null, retry_eligible: false, profile_state: null, reason: null, ...candidate });
        return true;
      }
      if (connect && path === '/api/v1/executors/runtime/profiles' && req.method === 'GET') {
        json(res, 200, { profiles: [{ name: CONNECT_PROFILE, path: '/private/connect-wrapper', present: true }] });
        return true;
      }
      if (secretWriteMode && ['POST', 'PUT', 'DELETE'].includes(req.method)
        && [`/api/v1/orgs/${org}/secrets`, `/api/v1/orgs/${org}/secrets/SYNTHETIC_ONLY`].includes(path)) {
        const mode = secretWriteMode;
        req.resume();
        req.on('end', () => secretWrites.push(() => mode === 'unknown'
          ? fail(res, 502, 'incomplete_body') : fail(res, 422, 'invalid_request')));
        return true;
      }
      if (founderMode && path === `/api/v1/orgs/${org}/identities` && req.method === 'GET') {
        row.identityStimulus = founderMode;
        if (founderMode === 'hold') founderReads.push(() => fail(res, 403, 'synthetic_identity_denied'));
        else json(res, 200, { identities: [{ kind: 'founder', canonical_id: 'founder', lifecycle: 'founder',
          naming_status: 'ready', addressable_name: 'SyntheticFounder', name_revision: 7, canonical_definition_revision: null }] });
        return true;
      }
      if (capacityMode && path === `/api/v1/orgs/${org}/settings/daemon-capacity` && req.method === 'GET') {
        row.capacityStimulus = capacityMode;
        const values = { queue_workers: 3, host_global_session_cap: 10 };
        if (capacityMode === 'hold') capacityReads.push(() => fail(res, 403, 'synthetic_capacity_denied'));
        else json(res, 200, {
          running_at_daemon_start: values, persisted_yaml: values, next_start: values,
          running_provenance: 'Synthetic running limit', environment_shadowed: [], environment_warning: null,
          producer_envelope: 10, effective_admission_cap: 10, effective_admission_reason: 'Synthetic limit',
          producer_components: { task_workers: 3, thread_workers: 4, dream_workers: 1, wake_workers: 1, schedule_workers: 1 },
          warnings: [], revision: `sha256:${'a'.repeat(64)}`, restart_required: false, restart_pending: false,
          guidance: { queue_workers: '', host_global_session_cap: '', enforced: false }, authorization: 'synthetic',
        });
        return true;
      }
      if (secretsMode && path === `/api/v1/orgs/${org}/secrets` && req.method === 'GET') {
        if (secretsMode === 'hold') secretReads.push(() => fail(res, 401, 'synthetic_refusal'));
        else if (secretsMode === 'denied') fail(res, 401, 'synthetic_refusal');
        else json(res, 200, { key_state: 'available', revision: 1,
          secrets: [{ name: 'SYNTHETIC_ONLY', revision: 1, updated_at: '2026-12-01T00:00:00Z' }] });
        return true;
      }
      if (manualTools && path === '/api/v1/executor-binaries') {
        row.binaryStimulus = binaryMode;
        if (binaryMode === 'denied') fail(res, 403, 'synthetic_registry_denied');
        else if (binaryMode === 'hold') binaryReads.push(() => fail(res, 403, 'synthetic_registry_denied'));
        else json(res, 200, { entries: registeredBinary ? [registeredBinary] : [] });
        return true;
      }
      if (manualTools && path === '/api/v1/executor-binaries/register' && req.method === 'POST') {
        req.resume();
        req.on('end', () => registrations.push(() => {
          registeredBinary = { kind: 'codex', path: '/synthetic/path-b', valid: true, error: null };
          json(res, 200, registeredBinary);
        }));
        return true;
      }
      if (manualTools && path === '/api/v1/executor-binaries/validate' && req.method === 'POST') {
        let raw = '';
        req.on('data', chunk => { raw += chunk; });
        req.on('end', () => {
          row.body = JSON.parse(raw);
          validations.push(() => json(res, 200, { valid: true, error: null }));
        });
        return true;
      }
      if (general && path === `/api/v1/orgs/${org}/settings` && req.method === 'GET') {
        json(res, 200, general); return true;
      }
      if (general && path === `/api/v1/orgs/${org}/settings/org` && req.method === 'PUT') {
        let raw = '';
        req.on('data', chunk => { raw += chunk; });
        req.on('end', () => {
          row.body = JSON.parse(raw);
          if ('session_timeout_seconds' in row.body) general.org.session_timeout_seconds = row.body.session_timeout_seconds;
          if (row.body.working_hours?.enabled) general.org.working_hours.enabled = true;
          json(res, 200, general);
        });
        return true;
      }
      if (path === '/api/v1/orgs') { json(res, 200, { orgs: [org, OTHER].map(slug => ({ slug, root: `/private/${slug}` })), broken: [] }); return true; }
      if (/\/runtime\/workflow-setup\/orgs\//.test(path)) {
        json(res, 200, { format: 'workflow-setup-status@1', org_slug: org, state: 'installed_verified', reason: 'registered',
          attempt_time: null, backup_path: null, writer_blockers: null, integrity_report: null }); return true;
      }
      const match = path.match(/^\/api\/v1\/orgs\/([^/]+)\/(.*)$/);
      if (!match || ![org, OTHER].includes(match[1])) return false;
      const [, slug, leaf] = match;
      if (subtasks.active && subtasks.handle(req, res, leaf)) return true;
      if (history.active && history.handle(req, res, leaf)) return true;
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
      if (leaf.startsWith('workflows/sequential/authoring/v1/workflows')) {
        if (req.method !== 'GET') return false;
        const a = authoring();
        if (authoringMode === 'error') { fail(res, 503, 'synthetic_read_error'); return true; }
        if (authoringMode === 'denied') { fail(res, 403, 'synthetic_denied'); return true; }
        if (authoringMode === 'loading') return 'hang';
        const id = decodeURIComponent(leaf.split('/')[5] ?? '');
        if (id) { const d = a.details[id]; if (d && !(authoringMode === 'two-pin' && d.identity === DRAFT)) json(res, 200, d); else fail(res, 404, 'workflow_not_found'); return true; }
        const rows = authoringMode === 'draft-only' ? [a.draft] : authoringMode === 'two-pin' ? [a.coding, a.custom] : [a.coding, a.draft, a.custom];
        json(res, 200, { workflows: rows, next_after: null }); return true;
      }
      if (leaf.endsWith('/definitions')) {
        if (definitionMode === 'loading') return 'hang';
        if (definitionMode === 'denied') { fail(res, 403, 'synthetic_denied'); return true; }
        if (definitionMode === 'error') { fail(res, 503, 'synthetic_read_error'); return true; }
        const data = copy(seed.definitions);
        if (['mixed', 'reverse', 'no-coding'].includes(definitionMode)) data.definitions = copy(oldPins);
        if (definitionMode === 'reverse') data.definitions.reverse();
        if (definitionMode === 'legacy') data.definitions = data.definitions.filter(d => d.pin.version === 2);
        if (definitionMode === 'empty') data.definitions = [];
        if (definitionMode === 'two-pin') data.definitions = copy(currentPins);
        if (definitionMode === 'no-coding') data.definitions = data.definitions.filter(d => d.pin.identity !== CODING);
        if (definitionMode === 'custom-only') {
          const base = data.definitions.find(d => d.pin.identity === CODING && d.pin.compiler.endsWith('@2'));
          data.definitions = [{ ...base, id: 'seq-definition-' + 'c'.repeat(64), pin: { ...base.pin, identity: CUSTOM(slug), version: 1, definition_digest: 'c'.repeat(64) },
            definition_json: JSON.stringify({ ...JSON.parse(base.definition_json), identity: CUSTOM(slug), version: 1 }) }];
        }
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
          if (mode === 'denied') return fail(res, 403, 'synthetic_denied');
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
            const receipt = commit(slug, command);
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
  const { openPage, closePage, evaluate, waitTrue, clickSrc, capture, check, endCase, cdp, ledger, mintEvents, base, tr, seedLocale, crossTabSwitch } = h;
  // THR-436 PR 3: Draft → Review left Setup. A00.2/W01–W05 run for Coding only; the
  // retired DR-A00.2/DR-W01–W05 IDs have no alias (D01–D08 and W13 are their successors).
  if (selected.split(',').some(id => id.trim().startsWith('DR-'))) {
    throw new Error('retired workflow case, choose D01–D08 or W13');
  }
  const wf = { identity: CODING, query: '' };
  const { beginCase } = h;
  const want = id => selected === 'all' || selected.split(',').includes(id);
  const puts = from => ledger.slice(from).filter(r => r.method === 'PUT' && r.path.includes('/workflows/sequential/settings'));
  const featureReads = from => ledger.slice(from).filter(r => r.path.includes('/workflows/sequential/'));
  const label = (key, locale = 'en') => tr(locale, `seqwf.setup.${key}`);
  const button = (key, locale = 'en') => BUTTON(label(key, locale));
  const screenshotPaths = new Set();
  const locked = (key, locale = 'en') => `!${button(key, locale)} || ${button(key, locale)}.getAttribute('aria-disabled') === 'true'`;
  const text = value => `document.body.textContent.includes(${quote(value)})`;
  async function open(options = {}, { locale = 'en', theme = 'light', width = 1440, workflow = wf } = {}) {
    f.reset({ ...options, workflow: workflow.identity });
    const page = await openPage(`${base}/orgs/${org}/${options.route ?? `settings/organization${workflow.query}`}`, { width, height: width === 390 ? 844 : 900,
      init: `${seedLocale(locale)}\nlocalStorage.setItem('happyranch.theme', ${quote(theme)});${options.init ?? ''}` });
    const hasForm = !['loading','empty','malformed','error','denied','no-coding','custom-only'].includes(options.definitions) && !options.noForm;
    await waitTrue(page, hasForm ? `Boolean(${section('admission')})` : `Boolean(document.querySelector('main'))`, 'setup mounted');
    if (hasForm) await waitTrue(page, `!(${text(tr(locale,'seqwf.loading'))})`, 'settings settled');
    // PR 4: every form case first proves which workflow's definition is on screen.
    if (hasForm && !['legacy'].includes(options.state)) check('Coding definition is shown', await evaluate(page, `${section('current')}.textContent.includes(${quote(workflow.identity)})`), true);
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
    const path = `${name}.png`;
    check('screenshot path is unique', screenshotPaths.has(path), false);
    screenshotPaths.add(path);
    await capture(page, name, { scope: 'ordinary-dist/shipping-provider/synthetic-api', ...meta });
  }

  /** The exact wire bodies the pre-PR 3 web sent for Draft → Review (exported Draft v1 pin and limits). */
  const oldDraftCommand = (kind, n = 1) => {
    const pin = f.pin(DRAFT);
    if (kind === 'admission') return { format: 'workflow-sequential-admission@1', operation_key: `sequential-admission:00000000-0000-4000-8000-${String(n).padStart(12, '0')}`,
      expected_generation: 1, definition: pin, admission: 'Allowed' };
    return { ...copy(f.seed.saved.command), operation_key: `sequential-settings:00000000-0000-4000-8000-${String(n).padStart(12, '0')}`,
      expected_generation: 1, definition: pin, limits: f.draftLimits() };
  };
  // The pre-PR 3 web stored oldClaimJournal() (setup-journal-seed.mjs) before that send.
  const seedJournal = (slug, record) => `localStorage.setItem(${quote(journalKey(slug))}, ${quote(record)});`;
  /** Seeds `record` on the first document of the tab only: a reload keeps what the app stored since. */
  const seedJournalOnce = (slug, record) => `if (!sessionStorage.getItem('seeded-journal')) { sessionStorage.setItem('seeded-journal', '1'); ${seedJournal(slug, record)} }`;
  /** Delays only this page's delivery of the real response to one operation lookup (Chrome may serialize identical GETs across tabs). */
  const holdLookup = (page, key) => evaluate(page, `(() => {
    const fetch = window.fetch.bind(window);
    window.fetch = async (...args) => {
      const response = await fetch(...args);
      if (new URL(response.url).searchParams.get('operation_key') === ${quote(key)}) {
        window.heldOriginal = true;
        await new Promise(resolve => { window.releaseOriginal = resolve; });
      }
      return response;
    };
  })()`);
  const storedJournal = async page => JSON.parse(await evaluate(page, `localStorage.getItem(${quote(journalKey(org))})`)).journal;
  const setupBox = `document.getElementById('workflow-setup')`;
  const originalPanel = `document.querySelector('[aria-labelledby="seqwf-setup-original"]')`;
  const draftWords = locale => [tr(locale, 'taskRuns.draftName'), 'Draft → Review', '起草 → 评审'];
  const noDraftIn = (scope, locale) => `!(${scope}) || !${quote(draftWords(locale))}.some(w => (${scope}).textContent.includes(w))`;
  const draftRequests = from => ledger.slice(from).filter(r => (r.path + (r.search ?? '')).includes('draft-review') || r.identity === DRAFT);
  const writes = from => ledger.slice(from).filter(r => r.method !== 'GET');
  const opReads = from => ledger.slice(from).filter(r => r.method === 'GET' && r.path.endsWith('/operations'));
  const viewportOf = width => `${width}x${width === 390 ? 844 : 900}`;

  /** THR-436 PR 3: successors of the retired Draft → Review choice cases (old D01–D08 and DR-*). */
  async function runPresetWithdrawalCases() {
    if (want('D01') || want('D01-versions')) {
      const definition = version => JSON.parse(f.seed.definitions.definitions.find(d => d.pin.identity === CODING && d.pin.version === version).definition_json);
      const ceiling = (version, locale) => {
        const { limits, nodes } = definition(version);
        const { max_visits: visits, max_events: events } = limits;
        if (version === 2) return tr(locale, 'seqwf.limits', { visits, events, returns: limits.content_returns, epochs: limits.max_content_epochs });
        const revisions = limits.node_revisions ?? Object.fromEntries(nodes.map(n => [n.id, n.limits.revisions]));
        return tr(locale, 'seqwf.setup.genericLimits', {
          visits, events, recoveries: limits.max_recoveries,
          revisions: Object.entries(revisions).map(([id, count]) => `${id}: ${count}`).join(', ') || '—',
        });
      };
      const selected = (locale, version) => `${section('selected')}?.textContent.includes(${quote(tr(locale, 'settings.workflowSetup.selectedVersion', { version }))})`;
      for (const arm of [
        { route: 'settings/coding?version=2', version: 2, locale: 'en', width: 390 },
        { route: 'workflows/setup?version=3', version: 3, locale: 'zh-CN', width: 1440 },
        { route: 'settings/organization?version=2#workflow-setup', version: 2, locale: 'zh-CN', width: 390, desktop: true },
        { route: 'settings/organization?workflow=draft-review#workflow-setup', version: 3, locale: 'en', width: 1440 },
      ]) {
        const { route, version, locale, width, desktop } = arm;
        beginCase(`D01-version-${locale}-${width}-${desktop ? 'desktop' : 'web'}-${version}`, 'exact Coding version and definition ceilings');
        const from = ledger.length;
        const page = await open({ route, definitions: 'two-pin',
          init: desktop ? '\nwindow.happyranchConnection = {call: async () => "{}", on: () => () => {}};' : '' }, { locale, width });
        check('requested definition heading', await evaluate(page, selected(locale, version)), true);
        check('selected definition ceilings', await evaluate(page, `${section('selected')}?.textContent.includes(${quote(ceiling(version, locale))})`), true);
        check('saved v3 shown separately', await evaluate(page, `${section('current')}.textContent.includes(${quote(tr(locale, 'seqwf.versionLink', { identity: CODING, version: 3 }))})`), true);
        if (desktop) {
          check('same-document dialog, Main route preserved', await evaluate(page,
            `Boolean(${section('selected')}?.closest('[data-testid="desktop-settings-pane"]')) && !location.search && !location.hash && !location.pathname.includes('/settings')`), true);
        }
        check('no horizontal overflow', await evaluate(page, 'document.documentElement.scrollWidth <= innerWidth + 1'), true);
        check('view never writes', writes(from), []);
        check('no Draft-specific request', draftRequests(from), []);
        await evaluate(page, `${section('selected')}?.scrollIntoView({block:'center'})`);
        await shot(page, `coding-exact-${locale}-${width}-${desktop ? 'desktop' : 'web'}-${version}`, { locale, viewport: viewportOf(width), state: `Coding v${version}` });
        await closePage(page); endCase();
      }
      for (const [route, version] of [['settings/coding?version=1', 1], ['workflows/setup/?version=99&keep=1', 99]]) {
        beginCase(`D01-unavailable-${version}`, 'named unavailable pin requires deliberate recovery');
        const from = ledger.length, page = await open({ route, definitions: 'two-pin', noForm: true });
        check('requested version identified', await waitTrue(page, text(tr('en', 'settings.workflowSetup.versionUnavailable', { version })), 'unavailable'), true);
        check('no substitute form', await evaluate(page, `!${section('admission')}`), true);
        check('no admission read for unavailable selection', featureReads(from).filter(r => r.path.endsWith('/views/v2/settings')), []);
        const recovery = `[...document.querySelectorAll('a')].find(a => a.textContent.trim() === ${quote(tr('en', 'settings.workflowSetup.openCurrent'))})`;
        await clickSrc(page, recovery);
        check('explicit recovery chooses v3', await waitTrue(page, selected('en', 3), 'default Coding version'), true);
        check('recovery removes only the version selector', await evaluate(page, 'location.search + location.hash'), version === 99 ? '?keep=1#workflow-setup' : '#workflow-setup');
        check('recovery never writes', writes(from), []);
        await closePage(page); endCase();
      }
    }
    if (want('D01')) {
      for (const locale of ['en','zh-CN']) for (const width of [1440,390]) {
        beginCase(`D01-landing-${locale}-${width}`, '?workflow=draft-review lands on default Coding Setup with no write and no Draft fetch');
        const from = ledger.length;
        const page = await open({ route: 'settings/organization?workflow=draft-review#workflow-setup' }, { locale, width });
        check('no workflow choice control', await evaluate(page, `!${setupBox}.querySelector('[role=radiogroup]')`), true);
        check('no Draft label in Setup', await evaluate(page, noDraftIn(setupBox, locale)), true);
        check('Coding admission offered', await evaluate(page, `Boolean(${button('allow', locale)})`), true);
        check('anchor kept', await evaluate(page, 'location.hash'), '#workflow-setup');
        await pause(300);
        check('zero writes', writes(from), []);
        check('no Draft-specific request', draftRequests(from), []);
        check('no operation lookup', opReads(from), []);
        check('no horizontal overflow', await evaluate(page, 'document.documentElement.scrollWidth <= innerWidth + 1'), true);
        await evaluate(page, `${setupBox}.scrollIntoView({block:'start'})`);
        await shot(page, `withdrawn-landing-${locale}-${width}`, { locale, viewport: viewportOf(width), state: '?workflow=draft-review landing' });
        const switchFrom = ledger.length;
        await crossTabSwitch(page, locale === 'en' ? 'zh-CN' : 'en', { background: true });
        await crossTabSwitch(page, locale, { background: true });
        check('locale change sends no feature request', featureReads(switchFrom), []);
        await closePage(page); endCase();
      }
      beginCase('D01-routes', 'legacy /workflows/setup, /settings/coding and reload/back land without bounce or write');
      let from = ledger.length;
      let page = await open({ route: 'workflows/setup?workflow=draft-review&keep=1' });
      check('legacy route lands on Organization, query and anchor carried', await evaluate(page, 'location.pathname + location.search + location.hash'),
        `/orgs/${org}/settings/organization?workflow=draft-review&keep=1#workflow-setup`);
      await evaluate(page, 'location.reload()'); await pause(300);
      await waitTrue(page, `Boolean(${section('admission')}) && !(${text(tr('en','seqwf.loading'))})`, 'reloaded');
      check('reload keeps default Setup', await evaluate(page, `${section('current')}.textContent.includes(${quote(CODING)}) && ${noDraftIn(setupBox, 'en')}`), true);
      const at = await evaluate(page, 'location.href');
      await pause(500);
      check('no bounce', await evaluate(page, 'location.href'), at);
      await closePage(page);
      page = await open({ route: 'settings/coding?workflow=draft-review&keep=1' });
      check('/settings/coding lands on Organization Setup, query and anchor carried', await evaluate(page, 'location.pathname + location.search + location.hash'),
        `/orgs/${org}/settings/organization?workflow=draft-review&keep=1#workflow-setup`);
      await evaluate(page, 'history.back()'); await pause(400);
      check('Back does not return to a redirecting URL', await evaluate(page, '!location.pathname.endsWith("/settings/coding")'), true);
      await closePage(page);
      check('zero writes across routes', writes(from), []);
      check('no Draft-specific request across routes', draftRequests(from), []);
      endCase();
      for (const locale of ['en','zh-CN']) for (const width of [1440,390]) {
        beginCase(`D01-desktop-${locale}-${width}`, 'desktop Settings dialog opened from the retired URL shows default Setup');
        from = ledger.length;
        page = await open({ route: 'workflows/setup?workflow=draft-review', noForm: true, init: `\nwindow.happyranchConnection = {call: async () => '{}', on: () => () => {}};` }, { locale, width });
        check('desktop Settings pane open', await waitTrue(page, `Boolean(document.querySelector('[data-testid="desktop-settings-pane"]'))`, 'pane'), true);
        check('Setup in the dialog', await waitTrue(page, `Boolean(${section('admission')}) && !(${text(tr(locale,'seqwf.loading'))})`, 'dialog setup'), true);
        check('Main uses the Workflows background with Settings intent kept inside the dialog', await evaluate(page, 'location.pathname + location.search + location.hash'), `/orgs/${org}/workflows`);
        check('no Draft label in Setup', await evaluate(page, noDraftIn(setupBox, locale)), true);
        await pause(300);
        check('zero writes', writes(from), []);
        check('no Draft-specific request', draftRequests(from), []);
        await shot(page, `withdrawn-desktop-${locale}-${width}`, { locale, viewport: viewportOf(width), state: 'desktop dialog landing' });
        await closePage(page); endCase();
      }
      beginCase('D01-action', 'a later deliberate action from the old link targets only Coding');
      page = await open({ route: 'settings/organization?workflow=draft-review' });
      const rows = await mutation(page, 'allow');
      check('one Coding PUT', rows.map(r => [r.body.definition.identity, r.body.definition.version, r.path.endsWith('/settings/admission')]), [[CODING, f.pin(CODING).version, true]]);
      check('Draft settings untouched', f.current(org, DRAFT).generation, 1);
      await closePage(page); endCase();
    }
    if (want('D02')) {
      beginCase('D02', 'an orphaned Draft claim locks the org; Coding conflict adoption keeps its floor after release');
      const command = oldDraftCommand('admission', 2);
      const { record } = oldClaimJournal(org, command);
      f.reset({});
      const page = await open({ init: seedJournal(org, record) });
      f.seedOriginal(command); // after open(): open() resets the fixture
      check('original panel shown', await waitTrue(page, `Boolean(${originalPanel}) && ${originalPanel}.textContent.includes(${quote(command.operation_key)})`, 'panel'), true);
      check('Coding controls locked', await evaluate(page, `(${locked('allow')}) && (${locked('disable')})`), true);
      let from = ledger.length;
      await evaluate(page, `${button('allow')}.click(); ${button('disable')}.click()`);
      await evaluate(page, `${button('allow')}.focus()`);
      for (const type of ['keyDown','keyUp']) await cdp.send('Input.dispatchKeyEvent', { type, key:'Enter', code:'Enter', windowsVirtualKeyCode:13, nativeVirtualKeyCode:13, ...(type==='keyDown'?{text:'\r'}:{}) }, page.sessionId);
      await pause(150);
      check('pointer/keyboard/programmatic activation sends nothing', puts(from).length, 0);
      check('no Coding uncertain panel or Check on the form', await evaluate(page, `!document.getElementById('seqwf-setup-uncertain')`), true);
      await fire(page, 'check');
      check('exact original releases the lock', await waitTrue(page, `!${originalPanel} && !(${locked('allow')})`, 'released'), true);
      f.setMutation('stale'); f.setCurrent(f.view(4, 'Allowed', CODING), org, CODING);
      from = ledger.length;
      const [stale] = await mutation(page, 'allow');
      check('Coding Allow after release uses the Coding basis', [stale?.body.definition.identity, stale?.body.expected_generation], [CODING, 1]);
      check('conflict visible', await waitTrue(page, text(label('conflict')), 'conflict'), true);
      await waitTrue(page, `!(${locked('adopt')})`, 'adopt enabled');
      f.setMutation('ok'); await fire(page, 'adopt');
      // Continue completes after the provider's reconciling journal read (TASK-21952).
      check('Continue unlocks Coding (no pending claim)', await waitTrue(page, `!(${locked('disable')})`, 'Disable enabled'), true);
      const [next] = await mutation(page, 'disable');
      check('explicit adoption continues from the newer read', next?.body.expected_generation, 4);
      check('exactly the two deliberate Coding PUTs', puts(from).map(r => r.body.definition.identity), [CODING, CODING]);
      await closePage(page); endCase();
    }
    if (want('D03')) {
      for (const [definitions, expected] of [['mixed','form'],['reverse','form'],['two-pin','form'],['stale','form'],['no-coding','notInstalled'],['custom-only','notInstalled'],
        ['empty','seqwf.definitionsEmpty'],['malformed','seqwf.defUnparsed'],['loading','seqwf.loading'],['denied','seqwf.denied'],['error','seqwf.error']]) {
        beginCase(`D03-${definitions}`, 'no Draft choice, label or fetch for old three-pin, current two-pin, stale, missing Coding, custom-only, empty and failed reads');
        const from = ledger.length;
        const page = await open({ definitions: definitions === 'stale' ? 'mixed' : definitions, noForm: expected !== 'form' });
        if (definitions === 'stale') {
          // Cached three-pin data, then a foreground refresh returning the current two-pin list.
          f.reset({ definitions: 'two-pin' });
          await crossTabSwitch(page, 'en');
          await pause(300);
          check('refetched the definitions', ledger.slice(from).filter(r => r.path.endsWith('/views/v2/definitions')).length >= 2, true);
        }
        const key = expected === 'notInstalled' ? 'seqwf.setup.notInstalled' : expected;
        if (expected === 'form') check('Coding form', await evaluate(page, `Boolean(${button('allow')})`), true);
        else check('state text', await waitTrue(page, text(tr('en', key, { workflow: tr('en', 'seqwf.setup.workflowCoding') })), 'state'), true);
        if (expected !== 'form') check('no admission controls', await evaluate(page, `!${section('admission')}`), true);
        check('no Draft label or choice', await evaluate(page, `${noDraftIn(setupBox, 'en')} && !${setupBox}?.querySelector('[role=radiogroup]')`), true);
        await pause(200);
        check('zero writes', writes(from), []);
        check('no Draft-specific request', draftRequests(from), []);
        await closePage(page); endCase();
      }
    }
    if (want('D04')) {
      const workflowsUrl = `${base}/orgs/${org}/workflows`;
      const a = f.authoring();
      for (const locale of ['en','zh-CN']) for (const width of [1440,390]) {
        beginCase(`D04-list-${locale}-${width}`, 'authoring list from an old three-pin read omits Draft; same-name org workflow and Coding stay; fresh read grants Create');
        f.reset({ authoringList: 'three-pin' });
        // An unrelated local editor draft (an unsaved create) must survive untouched.
        const draftJournal = (() => { const journal = { format: 1, org, principal: 'founder', aliases: {}, entries: { [hex32('create')]: { draft: { revision: hex32('rev'), base: 0, highWater: '0000000000000001',
          document: { format: 'org-workflow@1', name: 'Unsaved local draft', nodes: [] } } } } };
          return JSON.stringify({ journal, digest: sha(canonical(journal)) }); })();
        const from = ledger.length;
        const page = await openPage(workflowsUrl, { width, height: width === 390 ? 844 : 900, init: `${seedLocale(locale)}\n${seedJournal(org, draftJournal)}` });
        const list = `document.querySelector('main ul[aria-label]')`;
        check('list mounted', await waitTrue(page, `Boolean(${list})`, 'list'), true);
        check('no Draft preset row or link', await evaluate(page, `![...document.querySelectorAll('main a')].some(l => l.href.includes(${quote(encodeURIComponent(a.draft.definition_id))}) || l.href.includes(${quote(a.draft.definition_id)}))
          && ![...${list}.children].some(li => li.textContent.includes(${quote(tr(locale, 'wfa.preset'))}) && !li.textContent.includes(${quote(tr(locale, 'seqwf.setup.workflowCoding'))}))`), true);
        check('Coding preset and same-name org workflow listed', await evaluate(page, `${list}.children.length === 2 && ${list}.textContent.includes(${quote(tr(locale,'seqwf.setup.workflowCoding'))}) && ${list}.textContent.includes('Write the brief')`), true);
        check('fresh read grants Create', await waitTrue(page, `Boolean(${BUTTON(tr(locale, 'wfa.new'))})`, 'create'), true);
        check('no horizontal overflow', await evaluate(page, 'document.documentElement.scrollWidth <= innerWidth + 1'), true);
        await shot(page, `withdrawn-authoring-list-${locale}-${width}`, { locale, viewport: viewportOf(width), state: 'old three-pin authoring list' });
        check('local editor draft untouched', await evaluate(page, `localStorage.getItem(${quote(journalKey(org))})`), draftJournal);
        check('zero writes', writes(from), []);
        await closePage(page); endCase();

        beginCase(`D04-detail-${locale}-${width}`, 'bookmarked Draft detail and /edit render the existing Not found; org detail is unaffected');
        const detailFrom = ledger.length;
        let detail = await openPage(`${workflowsUrl}/w/${encodeURIComponent(a.draft.definition_id)}`, { width, height: width === 390 ? 844 : 900, init: seedLocale(locale) });
        check('Not found shown', await waitTrue(detail, text(tr(locale, 'wfa.notFound')), 'not found'), true);
        check('no preset banner, nodes or edit', await evaluate(detail, `!(${text(tr(locale, 'wfa.presetBannerTitle'))}) && !document.querySelector('main ol') && !${BUTTON(tr(locale, 'wfa.editWorkflow'))}`), true);
        await shot(detail, `withdrawn-authoring-detail-${locale}-${width}`, { locale, viewport: viewportOf(width), state: 'bookmarked Draft detail' });
        await closePage(detail);
        detail = await openPage(`${workflowsUrl}/w/${encodeURIComponent(a.draft.definition_id)}/edit`, { width, height: width === 390 ? 844 : 900, init: seedLocale(locale) });
        check('/edit redirects to detail and Not found', await waitTrue(detail, `location.pathname === ${quote(`/orgs/${org}/workflows/w/${a.draft.definition_id}`)} && ${text(tr(locale, 'wfa.notFound'))}`, 'edit redirect'), true);
        await closePage(detail);
        detail = await openPage(`${workflowsUrl}/w/${encodeURIComponent(a.custom.definition_id)}`, { width, height: width === 390 ? 844 : 900, init: seedLocale(locale) });
        check('same-name org workflow detail keeps its own nodes', await waitTrue(detail, `${text('Write the brief')} && ${text('Check the brief')}`, 'org detail'), true);
        await closePage(detail);
        check('zero writes', writes(detailFrom), []);
        endCase();
      }
      for (const mode of ['draft-only', 'two-pin', 'error', 'denied', 'loading']) {
        beginCase(`D04-grant-${mode}`, 'Create needs a fresh successful list read; failed, refused or pending reads grant nothing');
        f.reset({ authoringList: mode });
        const from = ledger.length;
        const page = await openPage(workflowsUrl, { init: seedLocale('en') });
        await pause(600);
        const success = ['draft-only', 'two-pin'].includes(mode);
        check('Create offered', await waitTrue(page, `${success ? '' : '!'}Boolean(${BUTTON(tr('en', 'wfa.new'))})`, 'grant', 3000), true);
        if (mode === 'draft-only') check('only Draft listed → empty state', await evaluate(page, text(tr('en', 'wfa.listEmpty'))), true);
        check('no Draft row', await evaluate(page, `![...document.querySelectorAll('main a')].some(l => l.href.includes(${quote(a.draft.definition_id)}))`), true);
        check('zero writes', writes(from), []);
        await closePage(page); endCase();
      }
    }
    if (want('D05')) {
      for (const kind of ['admission', 'save']) {
        beginCase(`D05-${kind}`, 'orphaned Draft claim: exact original-only lookup; misses, mismatches and refusals keep custody; a match releases only its claim');
        const command = oldDraftCommand(kind, kind === 'admission' ? 5 : 6);
        const { record, claim } = oldClaimJournal(org, command);
        const from = ledger.length;
        // Seeded on the tab's first document only, so the reload below reads what is stored, not a fresh seed.
        const page = await open({ init: seedJournalOnce(org, record) });
        f.seedOriginal(command); // after open(): open() resets the fixture
        const storedClaim = async () => (await storedJournal(page)).entries[DRAFT]?.pending ?? null;
        check('panel shows the frozen original', await waitTrue(page, `Boolean(${originalPanel}) && ${originalPanel}.textContent.includes(${quote(command.operation_key)})
          && ${originalPanel}.textContent.includes(${quote(DRAFT)}) && ${originalPanel}.textContent.includes(${quote(tr('en','seqwf.setup.expectedGeneration',{generation:1}))})`, 'panel'), true);
        check('panel names the original action', await evaluate(page, `${originalPanel}.textContent.includes(${quote(label(kind === 'admission' ? 'allow' : 'save'))})`), true);
        check('nothing read before Check', opReads(from), []);
        for (const mode of ['absent','error','foreign','key','kind','pin','body','metadata','limits']) {
          f.setLookup(mode);
          const at = ledger.length;
          await clickSrc(page, `${originalPanel}.querySelector('button')`);
          await waitTrue(page, `${originalPanel}?.querySelector('button') && ${originalPanel}.querySelector('button').getAttribute('aria-disabled') !== 'true'`, 'lookup finished'); await pause(150);
          check(`${mode} keeps custody`, await evaluate(page, `Boolean(${originalPanel}) && (${locked('allow')})`), true);
          const reads = opReads(at);
          check(`${mode}: one GET of the original kind and key`, reads.map(r => [r.path.endsWith(kind === 'admission' ? '/settings/admission/operations' : '/settings/v2/operations'), new URLSearchParams(r.search).get('operation_key')]), [[true, command.operation_key]]);
          check(`${mode}: stored claim keeps its owner, key and digest`, await storedClaim(), claim);
        }
        // An access refusal fences the org's reads (shared admission policy): custody stays, nothing is sent.
        f.setLookup('denied');
        await clickSrc(page, `${originalPanel}.querySelector('button')`);
        await pause(400);
        check('denied lookup: original kept or access refused, never released', await evaluate(page, `Boolean(${originalPanel}) || ${text(tr('en','seqwf.denied'))}`), true);
        check('denied lookup sends nothing', puts(from).length, 0);
        check('denied: stored claim keeps its owner, key and digest', await storedClaim(), claim);
        await navigate(page, OTHER);
        check('other org is independent', await waitTrue(page, `!${originalPanel} && !(${locked('allow')})`, 'other org'), true);
        await navigate(page, org);
        check('remount keeps the original', await waitTrue(page, `Boolean(${originalPanel}) && ${originalPanel}.textContent.includes(${quote(command.operation_key)})`, 'remount'), true);
        check('before reload: stored claim keeps its owner, key and digest', await storedClaim(), claim);
        await evaluate(page, 'location.reload()');
        check('reload keeps the original', await waitTrue(page, `Boolean(${originalPanel}) && ${originalPanel}.textContent.includes(${quote(command.operation_key)})`, 'reload'), true);
        await waitTrue(page, `Boolean(${section('current')}) && !(${text(tr('en','seqwf.loading'))})`, 'Coding current view');
        const codingBefore = await evaluate(page, `${section('current')}.textContent`);
        f.setLookup('ok');
        await clickSrc(page, `${originalPanel}.querySelector('button')`);
        check('match releases the lock', await waitTrue(page, `!${originalPanel} && !(${locked('allow')})`, 'released'), true);
        const notice = `document.querySelector('[aria-labelledby="seqwf-setup-original-receipt"]')`;
        check('receipt filed with its own identity, outside the Coding form', await evaluate(page, `Boolean(${notice}) && ${notice}.textContent.includes(${quote(DRAFT)}) && !document.getElementById('seqwf-setup-receipt')`), true);
        check('Coding current view unchanged', await evaluate(page, `${section('current')}.textContent`), codingBefore);
        const journal = JSON.parse(await evaluate(page, `localStorage.getItem(${quote(journalKey(org))})`)).journal;
        check('journal: claim released with its exact settlement', [journal.entries[DRAFT] ?? null, journal.settledSetup], [null, { owner: claim.owner, key: claim.key, digest: claim.digest }]);
        check('zero writes during recovery', writes(from), []);
        await shot(page, `withdrawn-original-confirmed-${kind}`, { locale: 'en', viewport: '1440x900', state: 'original confirmed' });
        const [next] = await mutation(page, 'allow');
        check('subsequent Coding use sends one Coding command at the Coding basis', [next?.body.definition.identity, next?.body.expected_generation], [CODING, 1]);
        await closePage(page); endCase();
      }
      beginCase('D05-corrupt', 'corrupt storage cannot unlock: nothing is sent');
      const command = oldDraftCommand('admission', 7);
      f.reset({});
      const page = await open({ init: `localStorage.setItem(${quote(journalKey(org))}, 'broken');` });
      f.seedOriginal(command); // after open(): open() resets the fixture
      const from = ledger.length;
      await fire(page, 'allow');
      check('no-send alert', await waitTrue(page, text(tr('en','seqwf.setup.notSent')), 'not sent'), true);
      check('zero PUTs', puts(from).length, 0);
      check('journal untouched', await evaluate(page, `localStorage.getItem(${quote(journalKey(org))})`), 'broken');
      await evaluate(page, `localStorage.removeItem(${quote(journalKey(org))})`);
      await closePage(page); endCase();
    }
    if (want('D06')) {
      beginCase('D06', 'a late original receipt after another tab settled it neither relocks nor enters the Coding form');
      const from = ledger.length;
      const command = oldDraftCommand('admission', 8);
      const { record } = oldClaimJournal(org, command);
      const owner = await open({ init: seedJournal(org, record) }), observer = await open();
      f.seedOriginal(command); // after open(): open() resets the fixture
      await waitTrue(observer, `Boolean(${originalPanel})`, 'observer imports claim');
      await holdLookup(observer, command.operation_key);
      await clickSrc(observer, `${originalPanel}.querySelector('button')`);
      check('observer original withheld', await waitTrue(observer, 'window.heldOriginal === true', 'held'), true);
      await clickSrc(owner, `${originalPanel}.querySelector('button')`);
      check('owner settles', await waitTrue(owner, `!${originalPanel}`, 'owner released'), true);
      check('observer released by journal settlement', await waitTrue(observer, `!${originalPanel} && !(${locked('allow')})`, 'observer released', 3000), true);
      await evaluate(observer, 'window.releaseOriginal()'); await pause(300);
      check('late receipt does not relock or show any receipt', await evaluate(observer, `!${originalPanel} && !(${locked('allow')}) && !document.getElementById('seqwf-setup-receipt') && !document.querySelector('[aria-labelledby="seqwf-setup-original-receipt"]')`), true);
      check('exactly the two original GETs (owner, observer)', opReads(from).map(r => new URLSearchParams(r.search).get('operation_key')), [command.operation_key, command.operation_key]);
      check('zero writes', writes(from), []);
      await closePage(observer); await closePage(owner); endCase();

      // Review fix (PR #2170): the observer's imported claim A outlives its settlement proof
      // (32 later settlements evict it) while a newer Coding claim B is pending. A confirmed A
      // must hand the lock to B before any control unlocks; only B's own receipt releases it.
      // The journal end state (A settled, 32 newer proofs, B pending) is seeded directly; the
      // Node journal test drives the same history through the shipping writer.
      const codingClaim = n => ({ format: 'workflow-sequential-admission@1', operation_key: `sequential-admission:00000000-0000-4000-8000-${String(n).padStart(12, '0')}`,
        expected_generation: 1, definition: f.pin(CODING), admission: 'Allowed' });
      const evicted = claim => journalRecord(org, { claims: claim ? [setupClaim(claim)] : [], settled: settlementProofs(32) });
      const handedToB = async (page, a, b, label, locale, width) => {
        const handed = await waitTrue(page, `!${originalPanel} && document.querySelector('[aria-labelledby="seqwf-setup-uncertain"]')?.textContent.includes(${quote(b.operation_key)})`, 'B imported', 3000);
        check(`${label}: confirmed A hands the lock to pending B`, handed, true);
        check(`${label}: Coding controls stay locked`, await evaluate(page, `(${locked('allow', locale)}) && (${locked('disable', locale)})`), true);
        check(`${label}: A's receipt is filed under its own identity`, await evaluate(page, `document.querySelector('[aria-labelledby="seqwf-setup-original-receipt"]')?.textContent.includes(${quote(a.operation_key)}) ?? false`), true);
        // Soft probe: without B's panel there is no Check to press; record the failure and continue.
        if (!handed) { check(`${label}: B's Check offered`, false, true); return; }
        check('no horizontal overflow', await evaluate(page, 'document.documentElement.scrollWidth <= innerWidth + 1'), true);
        await evaluate(page, `document.querySelector('[aria-labelledby="seqwf-setup-original-receipt"]').scrollIntoView({block:'start'})`);
        await shot(page, `recovery-evicted-${label}-handed-${locale}-${width}`, { locale, viewport: viewportOf(width), state: 'A confirmed; lock handed to pending Coding claim B' });
        await fire(page, 'check', locale);
        check(`${label}: only B's own receipt releases the Coding form`, await waitTrue(page, `!document.getElementById('seqwf-setup-uncertain') && !(${locked('disable', locale)})`, 'B released', 3000), true);
        check(`${label}: B released with its own settlement`, (await storedJournal(page)).entries[CODING] ?? null, null);
      };
      const variants = [[false, 'en', 1440], [true, 'en', 1440], [true, 'zh-CN', 390], [true, 'en', 390], [true, 'zh-CN', 1440]];
      for (const [i, [late, locale, width]] of variants.entries()) {
        beginCase(late ? `D06-evicted-late-${locale}-${width}` : 'D06-evicted-remount', late
          ? 'a late original receipt arriving after its proof was evicted and a newer Coding claim is pending imports that claim before unlocking'
          : 'an observer that left Setup with an imported claim whose proof was evicted reconciles a newer pending Coding claim on Check');
        const start = ledger.length;
        const a = oldDraftCommand('admission', 11 + 2 * i), b = codingClaim(12 + 2 * i);
        const { record: recordA } = oldClaimJournal(org, a);
        const observer = await open({ init: seedJournalOnce(org, recordA) }, { locale, width });
        f.seedOriginal(a); f.seedOriginal(b); // after open(): open() resets the fixture
        check('observer imports A', await waitTrue(observer, `Boolean(${originalPanel}) && ${originalPanel}.textContent.includes(${quote(a.operation_key)})`, 'A imported'), true);
        if (!late) {
          await navigate(observer, org, 'away');
          check('observer left Setup', await waitTrue(observer, `!${section('admission')}`, 'left Setup'), true);
          await evaluate(observer, `localStorage.setItem(${quote(journalKey(org))}, ${quote(evicted(b))})`);
          await navigate(observer, org);
          check('remount retains A without its proof; Coding locked', await waitTrue(observer, `Boolean(${originalPanel}) && ${originalPanel}.textContent.includes(${quote(a.operation_key)}) && (${locked('allow', locale)})`, 'A retained'), true);
          await clickSrc(observer, `${originalPanel}.querySelector('button')`);
        } else {
          await holdLookup(observer, a.operation_key);
          await clickSrc(observer, `${originalPanel}.querySelector('button')`);
          check('A lookup withheld', await waitTrue(observer, 'window.heldOriginal === true', 'held'), true);
          // Another tab writes the evicted history and the pending B while A's GET is outstanding.
          const peer = await openPage(`${base}/orgs/${org}/settings/preferences`, { init: seedLocale(locale) });
          await evaluate(peer, `localStorage.setItem(${quote(journalKey(org))}, ${quote(evicted(b))})`);
          await closePage(peer); await pause(300);
          check('A kept while its receipt is outstanding', await evaluate(observer, `Boolean(${originalPanel}) && (${locked('allow', locale)})`), true);
          await evaluate(observer, 'window.releaseOriginal()');
        }
        await handedToB(observer, a, b, late ? 'late' : 'remount', locale, width);
        check('GETs: A once, then B once', opReads(start).map(r => new URLSearchParams(r.search).get('operation_key')), [a.operation_key, b.operation_key]);
        check('zero writes', writes(start), []);
        if (late && locale === 'en' && width === 1440) await shot(observer, 'recovery-evicted-late-confirmed', { locale, viewport: viewportOf(width), state: 'A confirmed late, B released' });
        await closePage(observer); endCase();
      }

      {
        beginCase('D06-owner', 'a lookup never adopts or releases a different owner holding the same key and digest');
        const start = ledger.length;
        const a = oldDraftCommand('admission', 31);
        const { record: recordA, claim: frozen } = oldClaimJournal(org, a);
        const observer = await open({ init: seedJournalOnce(org, recordA) });
        f.seedOriginal(a);
        check('observer imports A', await waitTrue(observer, `Boolean(${originalPanel})`, 'A imported'), true);
        const replacement = setupClaim(a, 'e'.repeat(32));
        const peer = await openPage(`${base}/orgs/${org}/settings/preferences`, { init: seedLocale('en') });
        await evaluate(peer, `localStorage.setItem(${quote(journalKey(org))}, ${quote(journalRecord(org, { claims: [replacement] }))})`);
        await closePage(peer); await pause(300);
        await clickSrc(observer, `${originalPanel}.querySelector('button')`);
        check('replacement owner is not released by the frozen owner\'s lookup', await waitTrue(observer, `Boolean(${originalPanel}) && ${originalPanel}.querySelector('button')?.getAttribute('aria-disabled') !== 'true'`, 'lookup done', 3000)
          && (await storedJournal(observer)).entries[DRAFT]?.pending, replacement);
        check('no settlement published for either owner', (await storedJournal(observer)).settledSetup ?? null, null);
        const stays = await evaluate(observer, `Boolean(${originalPanel}) && (${locked('allow')})`);
        check('lock stays (now held by the replacement)', stays, true);
        // Soft probe: the old head released the replacement, so there is no Check left to press.
        if (stays) await clickSrc(observer, `${originalPanel}.querySelector('button')`);
        check('the replacement\'s own lookup releases it', await waitTrue(observer, `!${originalPanel} && !(${locked('allow')})`, 'released', 3000), true);
        check('settlement names the replacement owner, never the frozen one', (await storedJournal(observer)).settledSetup, { owner: replacement.owner, key: replacement.key, digest: replacement.digest });
        check('frozen owner differs', frozen.owner !== replacement.owner, true);
        check('zero writes', writes(start), []);
        await closePage(observer); endCase();
      }
    }
    if (want('D07')) {
      for (const locale of ['en','zh-CN']) for (const width of [1440,390]) {
        const viewport = viewportOf(width);
        beginCase(`D07-original-${locale}-${width}`, 'localized original-operation recovery states');
        const command = oldDraftCommand('admission', 9);
        const { record } = oldClaimJournal(org, command);
        f.reset({});
        let page = await open({ init: seedJournal(org, record) }, { locale, width });
        f.seedOriginal(command); // after open(): open() resets the fixture
        check('localized panel', await waitTrue(page, `Boolean(${originalPanel}) && ${text(tr(locale,'seqwf.setup.originalElsewhere'))}`, 'panel'), true);
        check('no horizontal overflow', await evaluate(page, 'document.documentElement.scrollWidth <= innerWidth + 1'), true);
        await evaluate(page, `${originalPanel}.scrollIntoView({block:'start'})`);
        await shot(page, `withdrawn-original-uncertain-${locale}-${width}`, { locale, viewport, state: 'orphaned original uncertain' });
        for (const [mode, key] of [['absent','seqwf.setup.lookupAbsent'],['error','seqwf.setup.lookupError']]) {
          f.setLookup(mode);
          await clickSrc(page, `${originalPanel}.querySelector('button')`);
          check(`${mode} localized`, await waitTrue(page, text(tr(locale, key)), mode), true);
          await shot(page, `withdrawn-original-${mode}-${locale}-${width}`, { locale, viewport, state: `lookup ${mode}` });
        }
        f.setLookup('ok');
        await clickSrc(page, `${originalPanel}.querySelector('button')`);
        check('confirmed localized', await waitTrue(page, text(tr(locale, 'seqwf.setup.admissionConfirmed', { generation: 2 })), 'confirmed'), true);
        await shot(page, `withdrawn-original-confirmed-${locale}-${width}`, { locale, viewport, state: 'original confirmed' });
        await closePage(page); endCase();
        beginCase(`D07-refused-${locale}-${width}`, 'Coding definite refusal is shown and releases the controls');
        page = await open({ state: 'Disabled' }, { locale, width }); f.setMutation('refused');
        await mutation(page, 'allow', locale);
        check('refusal shown', await waitTrue(page, text(tr(locale,'seqwf.setup.refused',{status:422})), 'refused'), true);
        check('controls released', await evaluate(page, `!(${locked('allow', locale)})`), true);
        await evaluate(page, `document.querySelector('[role="alert"]')?.scrollIntoView({block:'center'})`);
        await shot(page, `coding-refused-${locale}-${width}`, { locale, viewport, state: 'refused' });
        await closePage(page); endCase();
        beginCase(`D07-unavailable-${locale}-${width}`, 'Coding missing from the list shows not installed and no controls');
        page = await open({ definitions: 'no-coding' }, { locale, width });
        check('not installed', await waitTrue(page, text(tr(locale,'seqwf.setup.notInstalled',{workflow:label('workflowCoding',locale)})), 'not installed'), true);
        check('no admission controls', await evaluate(page, `!${section('admission')}`), true);
        check('no horizontal overflow', await evaluate(page,'document.documentElement.scrollWidth <= innerWidth + 1'), true);
        await shot(page, `coding-not-installed-${locale}-${width}`, { locale, viewport, state: 'not installed' });
        await closePage(page); endCase();
      }
    }
    if (want('D08')) {
      beginCase('D08', 'an observer releases a pending Coding claim only after its owner receives a definite refusal');
      const sender = await open(), observer = await open();
      const journal = quote(journalKey(org));
      f.setMutation('hold-stale');
      const from = ledger.length;
      const [put] = await mutation(sender, 'allow');
      check('one pending PUT', f.heldCount(), 1);
      check('other tab imports original', await waitTrue(observer, text(put.body.operation_key), 'original key'), true);
      check('observer blocked', await evaluate(observer, locked('allow')), true);
      const claim = await evaluate(sender, `localStorage.getItem(${journal})`);
      await evaluate(sender, `localStorage.removeItem(${journal})`);
      await navigate(observer, org, 'away'); await navigate(observer, org);
      check('missing journal cannot resolve the original', await waitTrue(observer, text(put.body.operation_key), 'still imported'), true);
      await evaluate(sender, `localStorage.setItem(${journal}, 'broken')`);
      await navigate(observer, org, 'away'); await navigate(observer, org);
      check('corruption keeps the org blocked', await evaluate(observer, locked('allow')), true);
      await evaluate(sender, `localStorage.setItem(${journal}, ${quote(claim)})`);
      f.release();
      check('sender keeps local conflict', await waitTrue(sender, text(label('conflict')), 'local conflict'), true);
      check('observer can Allow Coding after refusal', await waitTrue(observer, `!(${locked('allow')})`, 'Coding unlocked', 3000), true);
      check('no automatic replay', puts(from).length, 1);
      f.setMutation('ok');
      check('deliberate observer Allow dispatches once', (await mutation(observer, 'allow')).length, 1);
      check('sender still requires adoption', await evaluate(sender, text(label('conflict'))), true);
      await closePage(observer); await closePage(sender); endCase();

      beginCase('D08-remount', 'an observer away from Setup can use Coding after two settlements, and an orphaned claim settled elsewhere releases on remount');
      const owner = await open(), away = await open();
      const start = ledger.length;
      f.setMutation('hold-stale');
      const [allow] = await mutation(owner, 'allow');
      check('observer imports generation 1 Allow', await waitTrue(away, `${text(allow.body.operation_key)} && (${locked('allow')})`, 'imported Allow'), true);
      await navigate(away, org, 'away');
      check('observer unmounted Setup', await waitTrue(away, `!${section('admission')}`, 'left Setup'), true);
      f.setCurrent(f.view(2, 'Allowed'));
      f.release();
      check('sender can adopt generation 2 after refusal', await waitTrue(owner, `${text(allow.body.operation_key)} && !(${locked('adopt')})`, 'adopt generation 2'), true);
      await fire(owner, 'adopt');
      check('sender can Disable after adoption', await waitTrue(owner, `!(${locked('disable')})`, 'Disable enabled'), true);
      f.setMutation('ok');
      await mutation(owner, 'disable');
      check('sender confirms generation 3', await waitTrue(owner, text(tr('en','seqwf.setup.admissionConfirmed',{generation:3})), 'generation 3 receipt'), true);
      await navigate(away, org);
      check('observer reads generation 3', await waitTrue(away, text(tr('en','seqwf.setup.generation',{generation:3, digest:f.current().snapshot_digest.slice(0,12) + '…'})), 'current generation'), true);
      check('Coding usable on remount', await waitTrue(away, `!${text(allow.body.operation_key)} && !(${locked('allow')})`, 'Coding unlocked', 3000), true);
      await shot(away, 'remounted-coding');
      check('only the two deliberate Coding PUTs', puts(start).map(({ body }) => [body.definition.identity, body.admission, body.expected_generation]), [[CODING, 'Allowed', 1], [CODING, 'Disabled', 2]]);
      // Orphaned Draft claim: settled by the owner tab while the observer is away.
      const command = oldDraftCommand('admission', 10);
      const { record } = oldClaimJournal(org, command);
      f.seedOriginal(command);
      await navigate(away, org, 'away');
      await evaluate(away, `localStorage.setItem(${quote(journalKey(org))}, ${quote(record)})`);
      check('owner imports the orphaned claim', await waitTrue(owner, `Boolean(${originalPanel})`, 'owner panel'), true);
      await navigate(away, org);
      check('observer imports the orphaned claim', await waitTrue(away, `Boolean(${originalPanel})`, 'observer panel'), true);
      await navigate(away, org, 'away');
      await clickSrc(owner, `${originalPanel}.querySelector('button')`);
      check('owner releases', await waitTrue(owner, `!${originalPanel}`, 'owner released'), true);
      await navigate(away, org);
      check('observer released on remount', await waitTrue(away, `!${originalPanel} && !(${locked('allow')})`, 'observer released', 3000), true);
      check('no Draft write', puts(start).filter(r => r.body.definition.identity === DRAFT), []);
      await closePage(away); await closePage(owner); endCase();

      // TASK-21952: a tab holding its own Coding send or conflict ignores storage updates, so an
      // older tab can leave Draft claim B pending meanwhile. Releasing that local ownership (explicit
      // Continue, or a late success after a peer confirmed A by lookup) must import B first.
      /** Another (older) tab adds pending Draft claim `b` to the journal as it stands now. */
      const leavePending = async (page, b, locale) => {
        const journal = await storedJournal(page);
        (journal.entries[DRAFT] ??= {}).pending = setupClaim(b);
        // The peer keeps the case's locale: the locale preference is shared across tabs.
        const peer = await openPage(`${base}/orgs/${org}/settings/preferences`, { init: seedLocale(locale) });
        await evaluate(peer, `localStorage.setItem(${quote(journalKey(org))}, ${quote(JSON.stringify({ journal, digest: sha(canonical(journal)) }))})`);
        await closePage(peer); await pause(300);
      };
      const handedB = async (page, b, label, locale, width, shotName) => {
        const shown = await waitTrue(page, `Boolean(${originalPanel}) && ${originalPanel}.textContent.includes(${quote(b.operation_key)})`, 'B panel', 1500);
        check(`${label}: B's original-operation panel visible immediately`, shown, true);
        check(`${label}: Coding controls locked`, await evaluate(page, `(${locked('allow', locale)}) && (${locked('disable', locale)})`), true);
        check(`${label}: no Coding conflict or uncertain panel left`, await evaluate(page, `!document.getElementById('seqwf-setup-uncertain') && !${text(tr(locale, 'seqwf.setup.adopt'))}`), true);
        const from = ledger.length;
        await evaluate(page, `${button('allow', locale)}?.click(); ${button('disable', locale)}?.click()`); await pause(200);
        check(`${label}: Coding activation sends nothing while B is pending`, puts(from).length, 0);
        // Soft probe: without B's panel there is no Check to press; record the failure and continue.
        if (!shown) { check(`${label}: B's Check offered`, false, true); return; }
        check('no horizontal overflow', await evaluate(page, 'document.documentElement.scrollWidth <= innerWidth + 1'), true);
        await evaluate(page, `${originalPanel}.scrollIntoView({block:'start'})`);
        await shot(page, `${shotName}-${locale}-${width}`, { locale, viewport: viewportOf(width), state: `${label}: Coding released, pending Draft claim B imported` });
        await clickSrc(page, `${originalPanel}.querySelector('button')`);
        check(`${label}: only B's original lookup releases it`, await waitTrue(page, `!${originalPanel} && !(${locked('disable', locale)})`, 'B released', 3000), true);
        check(`${label}: B released with its own settlement`, (await storedJournal(page)).entries[DRAFT] ?? null, null);
      };
      for (const [i, [locale, width]] of [['en', 1440], ['en', 390], ['zh-CN', 1440], ['zh-CN', 390]].entries()) {
        beginCase(`D08-continue-${locale}-${width}`, 'explicit Continue after a Coding conflict imports a Draft claim left pending while the conflict was held');
        let start = ledger.length;
        let b = oldDraftCommand('admission', 41 + 2 * i);
        // The browser profile is shared across cases: start from an empty journal.
        const clean = { init: `localStorage.removeItem(${quote(journalKey(org))});` };
        let sender = await open(clean, { locale, width });
        check('journal starts empty', await evaluate(sender, `localStorage.getItem(${quote(journalKey(org))})`), null);
        f.seedOriginal(b); // after open(): open() resets the fixture
        f.setMutation('hold-stale');
        const [a] = await mutation(sender, 'allow', locale);
        f.setCurrent(f.view(2, 'Allowed'));
        f.release();
        check('A refused definitely: conflict held', await waitTrue(sender, text(tr(locale, 'seqwf.setup.conflict')), 'conflict'), true);
        check('A\'s journal entry released', (await storedJournal(sender)).entries[CODING] ?? null, null);
        await leavePending(sender, b, locale);
        check('conflict ignores the storage update', await evaluate(sender, `!${originalPanel}`), true);
        await waitTrue(sender, `!(${locked('adopt', locale)})`, 'Continue enabled');
        await fire(sender, 'adopt', locale);
        await handedB(sender, b, 'continue', locale, width, 'recovery-continue-handed');
        check('PUTs: A once, no resend', puts(start).map(r => r.body.operation_key), [a?.body.operation_key]);
        check('GETs: B once', opReads(start).map(r => new URLSearchParams(r.search).get('operation_key')), [b.operation_key]);
        await closePage(sender); endCase();

        beginCase(`D08-late-success-${locale}-${width}`, 'a delayed own success after a peer confirmed A by lookup imports a Draft claim left pending meanwhile');
        start = ledger.length;
        b = oldDraftCommand('admission', 42 + 2 * i);
        sender = await open(clean, { locale, width });
        const peer = await open(clean, { locale, width });
        check('journal starts empty', await evaluate(sender, `localStorage.getItem(${quote(journalKey(org))})`), null);
        f.seedOriginal(b);
        f.setMutation('hold');
        const [late] = await mutation(sender, 'allow', locale);
        check('peer imports A', await waitTrue(peer, text(late.body.operation_key), 'A imported'), true);
        f.seedOriginal(late.body); // the server committed A; only the sender's response is delayed
        await fire(peer, 'check', locale);
        check('peer confirms A by lookup', await waitTrue(peer, `!document.getElementById('seqwf-setup-uncertain') && ${text(tr(locale, 'seqwf.setup.admissionConfirmed', { generation: 2 }))}`, 'peer released A'), true);
        await leavePending(sender, b, locale);
        check('sender still sending A', await evaluate(sender, `${text(late.body.operation_key)} && (${locked('allow', locale)})`), true);
        f.release();
        check('A\'s success receipt filed', await waitTrue(sender, text(tr(locale, 'seqwf.setup.admissionConfirmed', { generation: 2 })), 'A saved'), true);
        await handedB(sender, b, 'late success', locale, width, 'recovery-late-success-handed');
        check('PUTs: A once, no resend', puts(start).map(r => r.body.operation_key), [late.body.operation_key]);
        check('GETs: A by the peer, then B', opReads(start).map(r => new URLSearchParams(r.search).get('operation_key')), [late.body.operation_key, b.operation_key]);
        await closePage(peer); await closePage(sender); endCase();
      }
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
      check('owner confirms generation 2', await waitTrue(sender, text(tr('en','seqwf.setup.admissionConfirmed',{generation:2})), 'owner receipt'), true);
      check('imported fence released', await waitTrue(observer, `!${text(allow.body.operation_key)}`, 'imported fence released'), true);
      // Remount to read the committed generation while the observer GET is still pending.
      await navigate(observer, org, 'away'); await navigate(observer, org);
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
        check('explicit adoption unlocks Coding without sending', [await waitTrue(observer, `!(${locked('disable')})`, 'Coding unlocked'), puts(from).length], [true, 2]);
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
  }

  if (selected.startsWith('W08')) await runWorkflowViewCases(h, { org, fixture: f, selected });
  // THR-424 P8: workflow runs inside the task's Subtasks list.
  if (selected.startsWith('W12')) { await runSubtasksCases(h, { org, fixture: f.subtasks, selected }); return; }
  if (selected.startsWith('W09') || selected.startsWith('W10') || selected.startsWith('W11')) { await runTaskRunGroupingCases(h, { org, fixture: f, selected }); return; }
  // THR-436 PR 3: retained Draft → Review history (successor of the DR-W06 history view).
  if (selected.startsWith('W13')) { await runRunHistoryCases(h, { org, fixture: f, selected }); return; }
  if (want('A00.2')) {
    for (const definitions of ['current','mixed','reverse']) {
      beginCase(`A00.2-${definitions}`, 'latest Coding pin is selected without role editing or ABI fallback');
      const page = await open({ state: 'none', definitions });
      const rows = await mutation(page, 'allow');
      check('latest released pin', rows[0]?.body.definition, f.seed.saved.command.definition);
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
    check('first admission uses the installed generic v3 pin without a Save', [allow[0]?.body.expected_generation,allow[0]?.body.admission,allow[0]?.body.definition.version,allow[0]?.body.definition.compiler], [0,'Allowed',3,'workflow-sequential-compiler@2']);
    check('confirmed first generation rendered', await waitTrue(page,text(tr(locale,'seqwf.setup.admissionConfirmed',{generation:1})),'first receipt'),true);
    await evaluate(page, `document.getElementById('seqwf-setup-receipt')?.scrollIntoView({block:'center'})`);
    await shot(page,`setup-first-allow-${locale}-${width}`,{locale,viewport:`${width}x${width===390?844:900}`,state:'first Allow confirmed'});
    const disable = await mutation(page, 'disable', locale);
    check('Disable uses confirmed generation',[disable.length,disable[0]?.body.expected_generation,disable[0]?.body.admission],[1,1,'Disabled']);
    check('Setup Allow/Disable add no agent roster read', ledger.slice(mounted).filter(r=>r.path.endsWith('/agents')), []);
    await closePage(page); endCase();
    }
  }
  if (want('W01') || want('W01-legacy')) {
    beginCase('W01-legacy','different saved definition requires cap review');
    const legacy = await open({state:'legacy'}), before = ledger.length;
    await fire(legacy,'allow');
    check('different pin stays blocked', [await evaluate(legacy,locked('allow')),puts(before).length], [true,0]);
    check('old release distinguished',await evaluate(legacy,text(tr('en','seqwf.setup.versionMismatch',{version:2}))),true);
    await closePage(legacy); endCase();

    beginCase('W01-legacy-exact', 'a saved v2 pin can change admission without saving caps');
    const exact = await open({state: 'legacy', definitions: 'two-pin', route: 'settings/coding?version=2'});
    const { limits: caps, definition: savedPin } = f.current(org, CODING).snapshot;
    const [allow] = await mutation(exact, 'allow');
    check('deliberate v2 admission uses generation 1', [allow?.body.definition.version, allow?.body.expected_generation], [2, 1]);
    check('v2 admission is the closed action-only wire command', allow?.body, {
      admission: 'Allowed',
      definition: savedPin,
      expected_generation: 1,
      format: 'workflow-sequential-admission@1',
      operation_key: allow?.body.operation_key,
    });
    check('v2 operation has its own admission key', /^sequential-admission:[0-9a-f-]{36}$/.test(allow?.body?.operation_key ?? ''), true);
    check('receipt renders the prior caps separately from definition ceilings', await evaluate(exact,
      `${section('receipt')}.textContent.includes(${quote(tr('en', 'seqwf.limits', {
        returns: caps.content_returns, epochs: caps.max_content_epochs, visits: caps.max_visits, events: caps.max_events,
      }))})`), true);
    await closePage(exact); endCase();

    beginCase('W01-legacy-unconfigured', 'no admission can initialize v2');
    const absent = await open({state: 'none', definitions: 'two-pin', route: 'settings/coding?version=2'}), absentFrom = ledger.length;
    await fire(absent, 'allow');
    await fire(absent, 'disable');
    check('v2 controls and handlers stay blocked', [await evaluate(absent, locked('allow')), await evaluate(absent, locked('disable')), puts(absentFrom).length], [true, true, 0]);
    await closePage(absent); endCase();
  }
  if (want('D01')) {
    for (const route of ['settings/organization', 'workflows/setup']) {
      beginCase(`D01-unregistered-${route.split('/')[0]}`, 'cold unregistered org retains recovery without background requests');
      const from = ledger.length;
      const slug = 'synthetic-unregistered';
      const page = await openPage(`${base}/orgs/${slug}/${route}`, { init: seedLocale('en') });
      const unavailable = text(tr('en', 'settings.page.orgUnavailable'));
      check('unregistered org recovery appears', await waitTrue(page, unavailable, 'unregistered org recovery'), true);
      check('unregistered slug starts no background paths', ledger.slice(from).filter(row =>
        row.path.startsWith(`/api/v1/orgs/${slug}/`)), []);
      await closePage(page); endCase();
    }
  }
  if (want('settings-revision')) {
    const fill = async (page, field, value) => {
      await evaluate(page, `(() => {
        const input = ${field};
        Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(input, ${quote(value)});
        input.dispatchEvent(new Event('input', { bubbles: true }));
      })()`);
    };
    beginCase('settings-timeout-cleanup', 'timeout-only edit preserves a concurrent cleanup change');
    f.reset(); f.seedGeneral(true);
    const general = await openPage(`${base}/orgs/${org}/settings/organization`, { init: seedLocale('en') });
    const timeout = `document.querySelector('[data-testid="organization-fields"] input[type="number"]')`;
    const cleanup = `document.querySelector('[data-testid="storage-controls"] [role="switch"]')`;
    await waitTrue(general, `${cleanup}?.getAttribute('aria-checked') === 'true'`, 'stored cleanup ON');
    await fill(general, timeout, '731');
    f.seedGeneral(false);
    await clickSrc(general, 'document.querySelector("[data-testid=operating-controls] [role=switch]")');
    await waitTrue(general, `document.querySelector('[data-testid=operating-controls] [role=switch]')?.getAttribute('aria-checked') === 'true'`, 'Work Hours acknowledgement');
    check('new OFF merges and private timeout draft remains', await waitTrue(general,
      `${cleanup}?.getAttribute('aria-checked') === 'false' && ${timeout}?.value === '731'`, 'merged draft', 3000), true);
    const before = ledger.length;
    const save = BUTTON(tr('en', 'settings.organization.saveBar.save'));
    await clickSrc(general, save);
    await waitTrue(general, text(tr('en','settings.organization.saved')), 'timeout receipt', 3000);
    check('timeout save sends one PUT with no cleanup field', ledger.slice(before)
      .filter(r => r.method === 'PUT' && r.path.endsWith('/settings/org')).map(r => r.body), [{ session_timeout_seconds: 731 }]);
    await closePage(general); endCase();

    beginCase('settings-secrets-fresh-authority', 'a warm metadata cache stays private until a fresh resource read succeeds');
    f.reset();
    f.setSecrets('ok');
    const secretsPage = await openPage(`${base}/orgs/${org}/settings/secrets`, { init: seedLocale('en') });
    const secret = 'document.querySelector("[data-secret-row=SYNTHETIC_ONLY]")';
    check('positive control shows admitted metadata', await waitTrue(secretsPage, `Boolean(${secret})`, 'secret metadata'), true);
    const preferencesLink = `document.querySelector('a[href="/orgs/${org}/settings/preferences"]')`;
    await clickSrc(secretsPage, preferencesLink);
    check('preferences route reached', await waitTrue(secretsPage, `location.pathname.endsWith('/preferences')`, 'preferences'), true);
    f.setSecrets('hold');
    const warmFrom = ledger.length;
    await evaluate(secretsPage, `document.querySelector('a[href="/orgs/${org}/settings/secrets"]').click()`);
    check('same-document return reaches Secrets', await waitTrue(secretsPage,
      `location.pathname.endsWith('/settings/secrets')`, 'Secrets route', 2000), true);
    const deadline = Date.now() + 3000;
    while (!ledger.slice(warmFrom).some(r => r.path.endsWith('/secrets')) && Date.now() < deadline) await pause(20);
    check('return issues a new metadata GET', ledger.slice(warmFrom).some(r => r.method === 'GET' && r.path.endsWith('/secrets')), true);
    check('pending read cannot reuse cached metadata', await evaluate(secretsPage, `!${secret}`), true);
    f.setSecrets('denied');
    f.releaseSecretRead();
    check('401 refusal stays visible with zero old rows', await waitTrue(secretsPage,
      `Boolean(document.querySelector('[data-testid=secrets-load-error]')) && !${secret}`, 'denied metadata'), true);
    await closePage(secretsPage); endCase();

    beginCase('settings-cli-own-path', 'manual Validate cannot mark a newer path and Connect asks before hiding it');
    f.reset(); f.enableManualTools();
    const executors = await openPage(`${base}/orgs/${org}/settings/executors`, { init: seedLocale('en'), width: 390, height: 844 });
    const path = 'document.getElementById("binary-path-codex")';
    const row = 'document.querySelector("[data-testid=binary-row-codex]")';
    await waitTrue(executors, `Boolean(${row})`, 'registry read');
    await clickSrc(executors, `${row}.querySelector('summary')`);
    await fill(executors, path, '/synthetic/path-a');
    const from = ledger.length;
    await clickSrc(executors, `${row}.querySelectorAll('button')[0]`);
    const until = Date.now() + 3000;
    while (!ledger.slice(from).some(r => r.path.endsWith('/validate') && r.body) && Date.now() < until) await pause(20);
    check('one local probe for A', ledger.slice(from).filter(r => r.path.endsWith('/validate')).map(r => r.body), [{ path: '/synthetic/path-a' }]);
    await fill(executors, path, '/synthetic/path-b');
    f.releaseValidation();
    await pause(150);
    check('A feedback does not mark B', await evaluate(executors, `[${path}.value, ${row}.textContent.includes(${quote(tr('en','settings.executors.binaries.checkValid'))})]`), ['/synthetic/path-b', false]);
    await clickSrc(executors, 'document.querySelector("[data-testid=connect-a-cli]")');
    const keepFocused = await waitTrue(executors,
      `Boolean(document.activeElement?.closest('[data-owner-gate="prompt"]') && document.activeElement.hasAttribute('data-owner-gate-default'))`, 'Keep editing focus', 2000);
    check('Connect names its dirty owner and defaults to Keep editing', keepFocused, true);
    if (keepFocused) await clickSrc(executors, 'document.querySelector("[data-owner-gate-default]")');
    check('Keep editing retains B in the original row', await evaluate(executors, `${path}?.value ?? null`), '/synthetic/path-b');
    check('no register or Connect request left the editor', ledger.slice(from).filter(r =>
      r.method === 'POST' && !r.path.endsWith('/validate')), []);
    await closePage(executors); endCase();
  }
  if (want('settings-r3') || want('settings-r3-fresh') || want('settings-r3-mint')) {
    const executorsHref = `/orgs/${org}/settings/executors`;
    const preferencesLink = `document.querySelector('a[href="/orgs/${org}/settings/preferences"]')`;
    const selectLink = href => `document.querySelector('a[href=${quote(href)}]')`;
    const connectButton = 'document.querySelector("[data-testid=connect-a-cli]")';
    const binaryRow = 'document.querySelector("[data-testid=binary-row-codex]")';
    const binaryPath = 'document.getElementById("binary-path-codex")';
    const visibleRow = `Boolean(${binaryRow}?.getClientRects().length)`;
    const registerPath = '/api/v1/executor-binaries/register';
    const mintPath = '/api/v1/auth/registration-token/runtime';
    const statusPath = '/api/v1/runtime/custom-cli/status';
    const loc = key => BUTTON(tr('en', key));
    const connected = name => tr('en', 'settings.executors.sharedConnectStatus', {
      name: CONNECT_PROFILE, status: tr('en', `settings.executors.sharedStatus.${name}`),
    });
    const fills = async (page, input, value) => evaluate(page, `(() => {
      const el = ${input};
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(el, ${quote(value)});
      el.dispatchEvent(new Event('input', { bubbles: true }));
      return true;
    })()`);
    const requests = (since, method, path, document) => ledger.slice(since).filter(row =>
      row.method === method && row.path === path && (!document || row.document === document));
    const saw = async (test, ms = 3000) => {
      const until = Date.now() + ms;
      while (!test() && Date.now() < until) await pause(25);
      return Boolean(test());
    };
    const adapter = async (document, origin = base) => {
      const page = await openPage(`${origin}${executorsHref}?settingsDocument=${document}`, { init: seedLocale('en') });
      await waitTrue(page, `Boolean(${connectButton})`, 'Settings Connect');
      await clickSrc(page, connectButton);
      await clickSrc(page, loc('onboarding.connect.useCustom'));
      await fills(page, 'document.getElementById("adapter-name")', CONNECT_PROFILE);
      return page;
    };
    const assertNoCandidateWrite = from => check('no retry, forget or candidate submission', ledger.slice(from)
      .filter(row => row.method !== 'GET' && row.path.startsWith('/api/v1/runtime/custom-cli/'))
      .map(({method, path}) => [method, path]), []);

    if (want('settings-r3')) {
      beginCase('R3-F1-executor-revisit', 'same link and registry denial preserve the Advanced draft and exact pending Register');
      f.reset(); f.enableManualTools();
      const binary = await openPage(`${base}${executorsHref}`, { init: seedLocale('en'), width: 390, height: 844 });
      check('initial registry is rendered', await waitTrue(binary, visibleRow, 'registry'), true);
      await clickSrc(binary, `${binaryRow}.querySelector('summary')`);
      await fills(binary, binaryPath, '/synthetic/path-b');
      f.setBinaries('hold');
      const binaryFrom = ledger.length;
      await clickSrc(binary, selectLink(executorsHref));
      check('same-link starts a fresh registry read', await saw(() => requests(binaryFrom, 'GET', '/api/v1/executor-binaries').some(row => row.binaryStimulus === 'hold')), true);
      check('pending read hides the row', await evaluate(binary, `!${visibleRow}`), true);
      f.releaseBinaryRead();
      check('denial hides the row', await waitTrue(binary,
        `!${visibleRow} && Boolean(document.querySelector('[data-testid="executor-binaries-section"] [role="alert"]'))`, 'denied registry'), true);
      f.setBinaries('ok');
      await clickSrc(binary, selectLink(executorsHref));
      check('same row and draft are usable after fresh return', await waitTrue(binary,
        `${visibleRow} && ${binaryPath}?.value === '/synthetic/path-b' && ${binaryRow}.querySelector('details').open`, 'usable unchanged Advanced draft'), true);
      await clickSrc(binary, preferencesLink);
      check('real leave prompts and focuses Keep', await waitTrue(binary,
        "Boolean(document.activeElement?.closest('[data-owner-gate=prompt]') && document.activeElement.hasAttribute('data-owner-gate-default'))", 'named Keep'), true);
      await clickSrc(binary, 'document.querySelector("[data-owner-gate-default]")');
      const register = `${binaryRow}.querySelectorAll('button')[1]`;
      await clickSrc(binary, register);
      check('Register reached transport once', await saw(() => requests(binaryFrom, 'POST', registerPath).length === 1), true);
      await clickSrc(binary, selectLink(executorsHref));
      check('same-link keeps the pending original ticket', await waitTrue(binary,
        `${visibleRow} && ${register}?.disabled && ${binaryPath}?.value === '/synthetic/path-b'`, 'pending original Register'), true);
      await clickSrc(binary, preferencesLink);
      check('real leave is held while Register is pending', await waitTrue(binary, "Boolean(document.querySelector('[data-owner-gate=hold]'))", 'pending navigation'), true);
      check('exactly one Register left Settings', requests(binaryFrom, 'POST', registerPath).length, 1);
      f.releaseRegistration();
      check('matched Register permits the held leave', await waitTrue(binary,
        "location.pathname.endsWith('/preferences')", 'acknowledged leave'), true);
      await closePage(binary); endCase();

      beginCase('R3-F2-builtin-kind', 'delayed built-in mint freezes kind through the matching response');
      f.reset(); f.enableManualTools(); f.enableConnect(); f.setMint('hold');
      const builtin = await openPage(`${base}${executorsHref}`, { init: seedLocale('en') });
      await waitTrue(builtin, `Boolean(${connectButton})`, 'built-in Connect');
      await clickSrc(builtin, connectButton);
      const kind = 'document.getElementById("builtin-kind")';
      await evaluate(builtin, `(() => { ${kind}.value = 'codex'; ${kind}.dispatchEvent(new Event('change', {bubbles:true})); return true; })()`);
      const builtinFrom = ledger.length;
      await clickSrc(builtin, loc('onboarding.connect.generate'));
      check('mint holds the selected kind', await saw(() => requests(builtinFrom, 'POST', mintPath).some(r => r.mint?.name === 'codex')), true);
      check('kind and mode controls are disabled', await evaluate(builtin,
        `${kind}?.disabled && ${loc('onboarding.connect.useCustom')}?.disabled`), true);
      await evaluate(builtin, `${loc('onboarding.connect.useCustom')}?.click(); true`);
      f.releaseMint();
      check('matching response enters built-in waiting', await waitTrue(builtin,
        `Boolean(${loc('onboarding.connect.copyPrompt')}) && !${kind}`, 'built-in prompt controls'), true);
      check('one built-in mint, original kind', requests(builtinFrom, 'POST', mintPath).map(row => row.mint),
        [{name:'codex',purpose:'binary'}]);
      await closePage(builtin); endCase();

      for (const terminal of ['connected', 'expired']) {
        beginCase(`R3-F2-custom-${terminal}`, 'confirmed issuance is independent of shared status, including corrected candidate');
        f.reset(); f.enableManualTools(); f.enableConnect(); f.setMint('hold');
        const custom = await adapter('a');
        const from = ledger.length;
        await clickSrc(custom, loc('onboarding.connect.generate'));
        check('preflight precedes the mint in the same document', await saw(() => requests(from, 'POST', mintPath, 'a').some(r => r.mint)), true);
        check('initial preflight has not issued a prompt', await evaluate(custom, `!${loc('onboarding.connect.copyPrompt')}`), true);
        check('preflight and mint order', ledger.slice(from).filter(row => row.path === statusPath || row.path === mintPath)
          .map(row => [row.document, row.method, row.path]), [['a','GET',statusPath],['a','POST',mintPath]]);
        f.setConnectStatus('denied'); f.releaseMint();
        check('confirmed mint and denied shared read are distinct UI facts', await waitTrue(custom,
          `${text(tr('en','settings.executors.promptIssued'))} && ${text(tr('en','settings.executors.connectStatusUnavailable'))}`, 'issued prompt and denied status'), true);
        f.setCandidate('synthetic-a', 'failed_retryable'); f.setConnectStatus('ok');
        await clickSrc(custom, loc('settings.executors.checkConnectStatus'));
        check('candidate A can give a conditional correction with the existing prompt', await waitTrue(custom,
          `${text(connected('failed_retryable'))} && ${text(tr('en','settings.executors.correctExistingPrompt'))} && Boolean(${loc('onboarding.connect.copyPrompt')})`,
          'shared retryable status'), true);
        f.setCandidate('synthetic-b', terminal);
        check('new candidate B can reach a truthful shared terminal result', await waitTrue(custom,
          text(connected(terminal)), 'shared terminal result', 4700), true);
        const stop = ledger.length;
        await pause(2650);
        check('terminal stops polling', requests(stop, 'GET', statusPath, 'a').length, 0);
        check('no late mint or guessed personal completion', [
          requests(from, 'POST', mintPath).length,
          await evaluate(custom, text(tr('en','settings.executors.connected.custom'))),
        ], [1,false]);
        assertNoCandidateWrite(from);
        await closePage(custom); endCase();
      }

      beginCase('R3-F2-overlap-unknown', 'a second document can supply shared success before the first observation without settling unknown mint');
      f.reset(); f.enableManualTools(); f.enableConnect();
      const first = await adapter('a');
      const second = await adapter('b');
      const overlapFrom = ledger.length;
      f.setMint('hold'); await clickSrc(first, loc('onboarding.connect.generate'));
      check('first mint is still pending', await saw(() => requests(overlapFrom, 'POST', mintPath, 'a').some(r => r.mint)), true);
      f.setMint('unknown'); await clickSrc(second, loc('onboarding.connect.generate'));
      check('second document sent its own mint', await saw(() => requests(overlapFrom, 'POST', mintPath, 'b').some(r => r.mint)), true);
      f.setCandidate('synthetic-other', 'connected'); f.releaseMint();
      check('first post-mint observation describes shared success only', await waitTrue(first,
        `${text(connected('connected'))} && !${text(tr('en','settings.executors.connected.custom'))}`, 'shared success in first document'), true);
      await clickSrc(second, preferencesLink);
      check('unknown mint holds the second document despite shared success', await waitTrue(second,
        "Boolean(document.querySelector('[data-owner-gate=hold]'))", 'unknown second mint remains held'), true);
      check('one mint in each document', requests(overlapFrom, 'POST', mintPath).map(row => row.document), ['a','b']);
      assertNoCandidateWrite(overlapFrom);
      await closePage(second); await closePage(first); endCase();
    }

    if (selected === 'settings-r3-mint') {
      for (const control of ['abrupt-close', 'primed-abrupt-close', 'primed-502', 'fresh-abrupt-close']) {
        beginCase(`R3-F2-overlap-${control}`, 'observe the one trusted mint action at browser and synthetic HTTP boundaries');
        f.reset(); f.enableManualTools(); f.enableConnect();
        const first = await adapter('a');
        const origin = new URL(base);
        if (control === 'fresh-abrupt-close') origin.hostname = 'fresh-mint.localhost';
        const second = await adapter('b', origin.origin);
        const overlapFrom = ledger.length;
        const eventFrom = mintEvents.length;
        const generate = loc('onboarding.connect.generate');
        const clickMint = async page => {
          await evaluate(page, `(() => {
            window.mintClicks = [];
            (${generate}).addEventListener('click', event => window.mintClicks.push(event.isTrusted));
          })()`);
          await clickSrc(page, generate);
          return evaluate(page, 'window.mintClicks');
        };
        f.setMint('hold');
        check('one trusted click in document a', await clickMint(first), [true]);
        check('first mint is still pending', await saw(() => requests(overlapFrom, 'POST', mintPath, 'a').some(r => r.mint)), true);
        await cdp.send('Page.bringToFront', {}, second.sessionId);
        if (control.startsWith('primed-')) {
          const from = ledger.length;
          await evaluate(second, `Promise.all([0, 1, 2].map(i => fetch('/api/v1/synthetic-mint-prime?slot=' + i))).then(() => true)`);
          const sockets = requests(from, 'GET', '/api/v1/synthetic-mint-prime', 'b').map(row => row.delivery.socket);
          check('three parallel GETs completed on distinct sockets', new Set(sockets).size, 3);
        }
        f.setMint(control === 'primed-502' ? 'unknown' : 'drop');
        check('one trusted click in document b', await clickMint(second), [true]);
        check('second document sent its own mint', await saw(() => requests(overlapFrom, 'POST', mintPath, 'b').some(r => r.mint)), true);
        f.setCandidate('synthetic-other', 'connected'); f.releaseMint();
        check('first post-mint observation describes shared success only', await waitTrue(first,
          `${text(connected('connected'))} && !${text(tr('en','settings.executors.connected.custom'))}`, 'shared success in first document'), true);
        await clickSrc(second, preferencesLink);
        check('unknown mint holds the second document despite shared success', await waitTrue(second,
          "Boolean(document.querySelector('[data-owner-gate=hold]'))", 'unknown second mint remains held'), true);
        const receipts = requests(overlapFrom, 'POST', mintPath);
        const documentB = receipts.filter(row => row.document === 'b');
        const events = mintEvents.slice(eventFrom);
        const bEvents = events.filter(row => row.sessionId === second.sessionId);
        check('one DevTools request in each document', events.filter(row => row.event === 'request')
          .map(row => row.sessionId === first.sessionId ? 'a' : row.sessionId === second.sessionId ? 'b' : 'other'), ['a','b']);
        const bRequest = bEvents.find(row => row.event === 'request');
        check('CDP failure on the original b request only for abrupt close', bEvents.filter(row => row.event === 'failed')
          .map(row => row.id), control === 'primed-502' ? [] : [bRequest?.id]);
        if (control === 'fresh-abrupt-close') check('fresh control never used an already used socket',
          documentB.map(row => row.delivery.reused), [false]);
        if (control.startsWith('primed-')) {
          check('first mint on a reused socket', documentB[0]?.delivery.reused, true);
        }
        check('all mint headers reached the fixture handler', receipts.every(row => row.delivery.handlerInvoked), true);
        check('all mint bodies completed before reply or drop', receipts.every(row => row.delivery.bodyComplete), true);
        check('one mint in each document', receipts.map(row => row.document), ['a','b']);
        assertNoCandidateWrite(overlapFrom);
        await closePage(second); await closePage(first); endCase();
      }
    }

    for (const arm of selected === 'settings-r3-mint' ? [] : ['capacity', 'founder']) {
      beginCase(`R3-fresh-${arm}`, 'warm visit must read current resource before showing metadata');
      f.reset(); f.seedGeneral(true);
      const capacity = arm === 'capacity';
      const setMode = capacity ? f.setCapacityRead : f.setFounderRead;
      const release = capacity ? f.releaseCapacityRead : f.releaseFounderRead;
      setMode('ok');
      const href = `/orgs/${org}/settings/${capacity ? 'daemon-capacity' : 'organization'}`;
      const resource = `/api/v1/orgs/${org}/${capacity ? 'settings/daemon-capacity' : 'identities'}`;
      const pane = await openPage(`${base}${href}`, { init: seedLocale('en') });
      const field = capacity ? 'document.getElementById("capacity-workers")' :
        `document.querySelector('section[aria-label=${quote(tr('en','identity.founderHeading'))}] input')`;
      const previous = capacity ? '3' : 'SyntheticFounder';
      const current = `${field}?.value === ${quote(previous)}`;
      check('positive control read in the original visit', await waitTrue(pane, current, 'original metadata'), true);
      await clickSrc(pane, preferencesLink);
      check('Preferences reached', await waitTrue(pane, "location.pathname.endsWith('/preferences')", 'Preferences'), true);
      const from = ledger.length;
      setMode('hold');
      await evaluate(pane, `${selectLink(href)}.click(); true`);
      check('warm return issues new resource GET', await saw(() => requests(from, 'GET', resource).length > 0), true);
      check('prior metadata absent while pending', await evaluate(pane, `!(${current})`), true);
      setMode('ok'); release();
      const error = capacity ? tr('en', 'settings.capacity.loadError', { detail: '' }).trim() : tr('en','identity.loadError');
      check('refusal displayed without old metadata', await waitTrue(pane, `!(${current}) && ${text(error)}`, 'read denied'), true);
      const retryFrom = ledger.length;
      await clickSrc(pane, selectLink(href));
      check('fresh authorized read makes resource usable again', await waitTrue(pane, current, 'fresh metadata'), true);
      check('same-link retry actually reads', requests(retryFrom, 'GET', resource).length > 0, true);
      check('no incidental writes', ledger.slice(from).filter(row => row.method !== 'GET' && row.path !== '/api/v1/auth/bootstrap')
        .map(({method, path}) => [method,path]), []);
      await closePage(pane); endCase();
    }

    for (const arm of want('settings-r3') ? ['create', 'replace', 'delete', 'unknown'] : []) {
      beginCase(`R3-F5-secret-${arm}`, 'pending transition follows the exact save result without exposing value');
      f.reset(); f.setSecrets('ok'); f.setSecretWrite(arm === 'unknown' ? 'unknown' : 'refused');
      const page = await openPage(`${base}/orgs/${org}/settings/secrets`, { init: seedLocale('en') });
      const ownerName = 'SYNTHETIC_ONLY';
      const stored = `document.querySelector('[data-secret-row=${ownerName}]')`;
      const creating = arm === 'create';
      const deleting = arm === 'delete';
      const action = creating ? loc('settings.secrets.new') : deleting
        ? `${stored}.querySelector('button:last-child')` : `${stored}.querySelector('[data-secret-replace]')`;
      await waitTrue(page, `Boolean(${stored})`, 'admitted Secret metadata');
      await clickSrc(page, action);
      const form = 'document.querySelector("[data-testid=secrets-form]")';
      const value = `${form}?.querySelector('[data-secret-value]')`;
      if (!deleting) {
        if (creating) await fills(page, `${form}.querySelector('input')`, 'SYNTHETIC_NEW');
        await evaluate(page, `(() => {
          const el = ${value};
          Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set.call(el, 'x'.repeat(24));
          el.dispatchEvent(new Event('input', { bubbles: true }));
          return Boolean(el.value.length);
        })()`);
      }
      const from = ledger.length;
      await clickSrc(page, deleting ? 'document.querySelector("[data-testid=secrets-delete] button:last-child")'
        : `${form}.querySelector('button[type=submit]')`);
      const route = `/api/v1/orgs/${org}/secrets${creating ? '' : `/${ownerName}`}`;
      const method = creating ? 'POST' : deleting ? 'DELETE' : 'PUT';
      check('only one request enters the held response', await saw(() => requests(from, method, route).length === 1), true);
      if (!deleting) {
        await clickSrc(page, preferencesLink);
        check('navigation waits on the pending receipt', await waitTrue(page,
          "Boolean(document.querySelector('[data-owner-gate=hold]'))", 'pending Secrets owner'), true);
      }
      f.releaseSecretWrite();
      if (deleting) {
        check('Delete refusal gives deliberate retry', await waitTrue(page,
          `Boolean(${loc('settings.secrets.delete.retry')})`, 'Delete retry'), true);
        await clickSrc(page, loc('settings.secrets.delete.retry'));
        check('Delete retry reopens confirmation with no second write', requests(from, method, route).length, 1);
      } else if (arm === 'unknown') {
        check('post-send uncertainty stays held', await waitTrue(page,
          `Boolean(document.querySelector('[data-owner-gate=hold]') && !${form}.querySelector('button[type=submit]'))`,
          'unknown Secrets hold'), true);
      } else {
        check('refused pending request becomes named Keep prompt', await waitTrue(page,
          `Boolean(document.activeElement?.closest('[data-owner-gate=prompt]') && document.activeElement.hasAttribute('data-owner-gate-default')) && location.pathname.endsWith('/secrets')`,
          'refused Secret Keep'), true);
        await clickSrc(page, 'document.querySelector("[data-owner-gate-default]")');
        check('Keep restores an editable nonempty value', await evaluate(page,
          `Boolean(${value} && !${value}.readOnly && ${value}.value.length === 24)`), true);
      }
      check('no mutation replay', requests(from, method, route).length, 1);
      await closePage(page); endCase();
    }
  }
  if (want('settings-r3-layout')) {
    const local = new URL(base);
    local.hostname = `${'syntheticruntime'.repeat(3)}.localhost`;
    const path = 'document.getElementById("binary-path-codex")';
    const binary = 'document.querySelector("[data-testid=binary-row-codex]")';
    const profile = `document.querySelector('[data-testid=profile-row-${CONNECT_PROFILE}]')`;
    for (const locale of ['en', 'zh-CN']) for (const [width, height] of [[390, 844], [1440, 900]]) for (const scale of [1, 2]) {
      beginCase(`R3-F8-${locale}-${width}-${scale * 100}`, 'long scope and profile remain visible and Register stays reachable at enlarged layout');
      f.reset(); f.enableManualTools(); f.enableConnect();
      const page = await openPage(`${local.origin}/orgs/${org}/settings/executors`, { init: seedLocale(locale), width, height });
      if (scale === 2) await cdp.send('Emulation.setDeviceMetricsOverride', {
        width: width / scale, height: height / scale, deviceScaleFactor: scale, mobile: false,
      }, page.sessionId);
      check('registry and 40-character profile are visible', await waitTrue(page,
        `Boolean(${binary}?.getClientRects().length && ${profile}?.getClientRects().length)`, 'long profile and registry', 3000), true);
      const from = ledger.length;
      const summary = `${binary}.querySelector('summary')`;
      const validate = `${binary}.querySelector('button')`;
      const register = `${binary}.querySelectorAll('button')[1]`;
      const registerLabel = tr(locale, 'settings.executors.binaries.registerOn', { runtime: local.origin });
      const key = async (key, code, windowsVirtualKeyCode, modifiers = 0) => {
        for (const type of ['keyDown', 'keyUp']) await cdp.send('Input.dispatchKeyEvent', {
          type, key, code, windowsVirtualKeyCode, nativeVirtualKeyCode: windowsVirtualKeyCode, modifiers,
        }, page.sessionId);
      };
      const focus = () => evaluate(page, `(() => {
        const active = document.activeElement;
        const action = ${register};
        const style = getComputedStyle(active);
        const rect = active.getBoundingClientRect();
        const ringOutset = style.boxShadow.includes('inset') ? 0 : 4;
        const clipped = (box, x = true, y = true) =>
          (x && (rect.left - ringOutset < box.left || rect.right + ringOutset > box.right)) ||
          (y && (rect.top - ringOutset < box.top || rect.bottom + ringOutset > box.bottom));
        let ringClipped = clipped({left: 0, top: 0, right: innerWidth, bottom: innerHeight});
        for (let parent = active.parentElement; parent && !ringClipped; parent = parent.parentElement) {
          const overflow = getComputedStyle(parent);
          ringClipped = clipped(parent.getBoundingClientRect(), overflow.overflowX !== 'visible', overflow.overflowY !== 'visible');
        }
        return {
          documentFocused: document.hasFocus(),
          active: active === ${path} ? 'input' : active === ${summary} ? 'summary'
            : active === ${validate} ? 'validate' : active === action ? 'register' : active.tagName,
          enabled: Boolean(action && !action.disabled && action.getClientRects().length),
          focusVisible: active.matches(':focus-visible'),
          indicator: style.boxShadow !== 'none' || (style.outlineStyle !== 'none' && parseFloat(style.outlineWidth) > 0),
          ringClipped,
        };
      })()`);
      await clickSrc(page, summary);
      await cdp.send('Page.bringToFront', {}, page.sessionId);
      await key('Tab', 'Tab', 9);
      check('trusted Tab starts on the Advanced path input', (await focus()).active, 'input');
      await cdp.send('Input.insertText', { text: '/synthetic/path-b' }, page.sessionId);
      await key('Tab', 'Tab', 9);
      check('next trusted Tab reaches Validate', (await focus()).active, 'validate');
      await key('Tab', 'Tab', 9);
      await key('Tab', 'Tab', 9, 8);
      check('trusted Shift-Tab returns to Validate', (await focus()).active, 'validate');
      await key('Tab', 'Tab', 9);
      const before = await focus();
      check('keyboard reaches the complete Register and displays focus for this origin', before,
        { documentFocused: true, active: 'register', enabled: true, focusVisible: true, indicator: true, ringClipped: false });
      check('full translated Register label and long origin', await evaluate(page,
        `${register}?.textContent.trim() === ${quote(registerLabel)}`), true);
      check('Register announces the verified slug and long origin before action', await evaluate(page, `(() => {
        const action = ${register};
        const scope = document.getElementById(action?.getAttribute('aria-describedby'));
        return Boolean(scope?.textContent.includes(${quote(local.origin)}) && scope.textContent.includes(${quote(org)}));
      })()`), true);
      const widths = await evaluate(page, `(() => {
        const profile = ${profile};
        const status = profile?.querySelector('[data-testid=profile-health]');
        return [profile, status, ${register}].map(el => el && ({
          internalOverflow: el.scrollWidth - el.clientWidth,
          rightOverflow: Math.round(el.getBoundingClientRect().right - innerWidth),
        }));
      })()`);
      check('profile, status and Register fit the content width',
        widths.map(size => Boolean(size && size.internalOverflow <= 1 && size.rightOverflow <= 1)), [true, true, true]);
      if (widths.some(size => !size || size.internalOverflow > 1 || size.rightOverflow > 1)) {
        console.log('  layout overflow in CSS pixels (profile, status, Register):', JSON.stringify(widths));
      }
      const timing = tr(locale, 'settings.executors.binaries.intro').split('{connect}')[0].trim();
      check('visible scope copy explains when binary changes take effect', await evaluate(page, `(() => {
        const intro = ${binary}.closest('section').querySelector('p');
        return Boolean(intro?.getClientRects().length && intro.textContent.includes(${quote(timing)}));
      })()`), true);
      check('focus alone never registers', ledger.slice(from).filter(row => row.path.endsWith('/register')).length, 0);
      await evaluate(page, `(() => {
        window.registerClicks = [];
        const action = ${register};
        action.addEventListener('click', event => window.registerClicks.push([event.isTrusted, event.detail]));
      })()`);
      await key(' ', 'Space', 32);
      const until = Date.now() + 2500;
      const registered = () => ledger.slice(from).filter(row => row.method === 'POST' && row.path === '/api/v1/executor-binaries/register');
      while (!registered().length && Date.now() < until) await pause(25);
      check('one trusted keyboard click', await evaluate(page, 'window.registerClicks'), [[true, 0]]);
      check('keyboard Register sends one deliberate action', registered().length, 1);
      const pending = await focus();
      check('pending Register keeps a visible keyboard position on the path input', pending,
        { documentFocused: true, active: 'input', enabled: false, focusVisible: true, indicator: true, ringClipped: false });
      const moveDuringPending = locale === 'en' && width === 1440 && scale === 1;
      if (moveDuringPending) {
        await key('Tab', 'Tab', 9, 8);
        check('operator can leave the path input while Register is pending', (await focus()).active, 'summary');
      }
      f.releaseRegistration();
      check('the registered path and status settle in this row', await waitTrue(page,
        `Boolean(${binary}?.querySelector('code') && ${path}?.value === '' && ${register}?.disabled)`,
        'settled Register', 3000), true);
      const settled = await focus();
      if (moveDuringPending) {
        check('settlement leaves focus where the operator moved it', settled.active, 'summary');
      } else {
        check('settled Register preserves the visible keyboard position', settled,
          { documentFocused: true, active: 'input', enabled: false, focusVisible: true, indicator: true, ringClipped: false });
      }
      check('settlement did not replay Register', registered().length, 1);
      await closePage(page); endCase();
    }
  }
  if (want('W02')) {
    for (const first of ['allow','disable']) {
      beginCase(`W02-${first}`, 'same-turn admission holds navigation and isolates separately admitted orgs');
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
      const preferences = `/orgs/${org}/settings/preferences`;
      const sameDocumentLink = `document.querySelector('a[href="${preferences}"]')`;
      await clickSrc(page, sameDocumentLink);
      const hold = `document.querySelector('[data-owner-gate="hold"] [data-owner-status="pending"]')`;
      const heldNavigation = await waitTrue(page, `Boolean(${hold})`, 'pending owner hold', 2000);
      check('same-document navigation stays with the pending owner', [heldNavigation,
        await evaluate(page, `location.pathname.endsWith('/settings/organization')`)], [true, true]);
      check('one request during the hold', puts(from).length, 1);

      const other = await openPage(`${base}/orgs/${OTHER}/settings/organization`, { init: seedLocale('en') });
      await waitTrue(other, `!(${locked('allow')})`, 'independently admitted other org');
      const [otherRequest] = await mutation(other, 'allow');
      check('other org has its own pending action', puts(from).filter(r => r.path.includes(`/${OTHER}/`)).length, 1);
      f.releaseOne();
      check('settlement opens the original destination', await waitTrue(page,
        `location.pathname === ${quote(preferences)}`, 'held navigation proceeds'), true);
      check('A key never appears in B', await evaluate(other, `!(${text(original.body.operation_key)})`), true);
      check('A completion cannot release B fence',await evaluate(other,locked('allow')),true);
      f.release();
      check('B settles its own original key', await waitTrue(other, text(otherRequest.body.operation_key), 'other receipt'), true);
      await evaluate(page, `document.querySelector('a[href="/orgs/${org}/settings/organization"]').click()`);
      check('same-document return reaches the actual Setup route', await waitTrue(page,
        `location.pathname === ${quote(`/orgs/${org}/settings/organization`)}`, 'history return', 2000), true);
      check('A completion returns to its own org', await waitTrue(page, text(tr('en','seqwf.setup.admissionConfirmed',{generation:2})), 'own receipt'), true);
      check('same original key survives pane unmount and return', await evaluate(page,text(original.body.operation_key)),true);
      check('one mutation in originating org', puts(from).filter(r => r.path.includes(`/${org}/`)).length, 1);
      check('original kind/body/key unchanged', puts(from)[0].body, original.body);
      await closePage(other);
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
      // Continue completes after the provider's reconciling journal read (TASK-21952).
      check('Continue unlocks the other action', await waitTrue(page, `!(${locked(first === 'allow' ? 'disable' : 'allow')})`, 'other action enabled'), true);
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
  // Each W05 scenario starts a new synthetic server with no original receipts.
  // Match it with a fresh journal once per tab, preserving it across locale switches.
  const localeJournal = seedJournalOnce(org, journalRecord(org));
  if (want('W05')) {
    for (const locale of ['en','zh-CN']) for (const theme of ['light','dark']) for (const width of [1440,390]) {
      for (const state of ['Disabled','Allowed','none','loading','empty','error','denied','pending','conflict','uncertain','lookup-absent','lookup-error','lookup-confirmed']) {
        beginCase(`W05-${locale}-${theme}-${width}-${state}`, 'localized setup state, control bounds and screenshot');
        const options = ['loading','empty','error','denied'].includes(state) ? { definitions: state } : { state: state === 'none' ? 'none' : state === 'Allowed' ? 'Allowed' : 'Disabled' };
        const page = await open({ ...options, init: localeJournal }, { locale, theme, width });
        if (['pending','conflict','uncertain'].includes(state) || state.startsWith('lookup-')) {
          f.setMutation({pending:'hold',conflict:'stale',uncertain:'lost'}[state] || 'lost');
          if (state === 'conflict') f.setCurrent(f.view(4,'Allowed'));
          const [sent] = await mutation(page,'allow',locale);
          check('this scenario sent its own Coding Allow', [sent?.body?.definition.identity, sent?.body?.admission], [CODING, 'Allowed']);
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
    const page = await open({ init: localeJournal }, {theme,width}); f.setMutation('lost');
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
  await runPresetWithdrawalCases();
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
  if (selected === 'settings-r3-layout') check('real keyboard Register paths exercised', ledger.some(row =>
    row.method === 'POST' && row.path === '/api/v1/executor-binaries/register'), true);
  else if (selected === 'settings-r3-mint') check('real Settings mint exercised', ledger.some(row =>
    row.method === 'POST' && row.path === '/api/v1/auth/registration-token/runtime'), true);
  else if (selected === 'settings-r3-fresh') check('real Capacity and Founder reads exercised', ledger.some(row =>
    row.capacityStimulus) && ledger.some(row => row.identityStimulus), true);
  else if (selected === 'settings-r3') check('real mounted executor requests exercised', ledger.some(row =>
    row.method === 'POST' && row.path === '/api/v1/auth/registration-token/runtime') && ledger.some(row =>
    row.method === 'POST' && row.path === '/api/v1/executor-binaries/register'), true);
  else if (selected === 'W07') check('real cancel POST exercised', ledger.some(r => r.method === 'POST' && r.path.endsWith('/cancel')), true);
  else if (selected === 'W06') check('real run detail GET exercised',ledger.some(r=>r.method==='GET'&&r.path.includes('/views/v2/runs/')),true);
  else if (selected.startsWith('W08')) check('real task paged reads and no workflow mutations',ledger.some(r=>r.path.endsWith('/sequential-workflows')&&r.search.includes('cursor='))&&!ledger.some(r=>r.method!=='GET'&&r.path.includes('/workflows/')),true);
  // Read-only selections (landing, absence, authoring) assert reads and zero writes; action cases still require a PUT.
  else if (selected.split(',').every(id => /^D0[346]/.test(id))) check('real workflow reads exercised and zero writes',ledger.some(r=>r.method==='GET'&&r.path.includes('/workflows/sequential/'))&&!ledger.some(r=>r.method!=='GET'),true);
  else check('real setup GET and mutation paths exercised',ledger.some(r=>r.path.endsWith('/views/v2/definitions'))&&ledger.some(r=>r.method==='PUT'),true);
  endCase();
}
