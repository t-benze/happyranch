#!/usr/bin/env node
/**
 * W4a browser-evidence harness (THR-118 W4a-1 health + dreams; W4b todos + work-hours + audit; W4c agents + skills; W4d KB + Usage; later W4 slices add rows).
 *
 * Same mechanism as `w3b-jobs-browser-evidence.mjs` (no new dependency): ONE
 * isolated headless Chrome driven over the DevTools Protocol against the
 * ORDINARY production SPA bundle (no build flag), served same-origin next to a
 * synthetic `/api/v1` stub whose every request lands in a server-side ledger.
 * Expected copy is read from the shipped typed catalogs.
 *
 * Everything route-specific lives in three tables so a later slice only adds
 * rows: `API_ROUTES` (synthetic daemon payloads), `VIEW_ROUTES` (case V) and
 * `SWITCH_ROUTES` (case S). Cases (receipt.json; exit 1 if any fails):
 *   G  the ordinary bundle carries every VIEW_ROUTES row's zh-CN catalog copy;
 *   V  each VIEW_ROUTES row in en and zh-CN at 1440x900 and 390x844:
 *      <html lang>, localized chrome, daemon values verbatim, no document-level
 *      horizontal overflow, optional `contained` (every clipping card holds
 *      its rows: scrollWidth <= clientWidth), PNG + sha256;
 *   S  each SWITCH_ROUTES row (an input/dialog surface): focus the control,
 *      switch en -> zh-CN -> en via the storage-event path; the SAME container
 *      and control nodes, focus (and draft, when the row types one), localized
 *      copy, ZERO /api requests per switch window.
 *
 * Build + run (from web/):
 *   npm run build:local -- --outDir <tmp>/dist-local
 *   node scripts/w4a-browser-evidence.mjs --dist <tmp>/dist-local \
 *     --out <evidence dir> --head <sha>
 *
 * THR-438 publication and audit replay: --slice kb-publication
 * Add --expect-compose true for the VITE_ENABLE_KB_COMPOSE=true build.
 * THR-305: a plain `vite build`/`npm run build` selects the PRODUCTION flag
 * profile, which hides the Work Hours UI; slices that exercise Work Hours need
 * the local dist above. `--slice feature-flags` instead runs against any of
 * the three profiles and requires the dist's own build log:
 *   node scripts/w4a-browser-evidence.mjs --slice feature-flags --dist <dist> \
 *     --expect-profile production|local|local-wh-off --build-log <build.log> --out <dir>
 * THR-390 PR8 list attribute filters (local dist, task_attributes_ui=true):
 *   node scripts/w4a-browser-evidence.mjs --slice task-attr-list --dist <tmp>/dist-local --out <dir> --head <sha> [--tal-case F05,STA01,...]
 * THR-402 Create agent (one entry point) vs. first-roster auto-selection (ordinary dist):
 *   node scripts/w4a-browser-evidence.mjs --slice agents-create --dist <dist> --out <dir> --head <sha> [--ac-case AC-W,AC-T,AC-AUTO,AC-CLOSE,AC-MGR,AC-TEAMS,AC-LOC]
 * THR-408 W2 Health trends line joins + restart evidence (ordinary dist):
 *   node scripts/w4a-browser-evidence.mjs --slice health-trends --dist <dist> --out <dir> --head <sha> [--ht-case HT-SPLIT,HT-MINUTE,HT-RESTART]
 * Coding setup cases reuse this runner with --slice workflow-setup
 * --workflow-fixture <schema-load first_save export> [--workflow-case W01,...].
 */
import { runLocaleActivationCases } from './w5-locale-browser-cases.mjs';
import { runHeaderLanguageCases } from './header-language-browser-cases.mjs';
import { runWorkHoursCases, workHoursFixture } from './work-hours-browser-cases.mjs';
import { createFeatureFlagsFixture, runFeatureFlagsCases } from './feature-flags-browser-cases.mjs';
import { createWorkflowSetupFixture, runWorkflowSetupCases } from './workflow-setup-browser-cases.mjs';
import { createTaskAttrListFixture, runTaskAttrListCases } from './task-attr-list-browser-cases.mjs';
import { createTaskAttributeDefinitionFixture, runTaskAttributeDefinitionCases } from './task-attribute-definition-browser-cases.mjs';
import { createAgentsCreateFixture, runAgentsCreateCases } from './agents-create-autoselect-browser-cases.mjs';
import { runSettingsNavigationCases } from './settings-navigation-browser-cases.mjs';
import { createHealthTrendsFixture, runHealthTrendsCases } from './health-trends-browser-cases.mjs';
import { spawn } from 'node:child_process';
import { createHash } from 'node:crypto';
import { createServer } from 'node:http';
import { existsSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, rmSync, statSync, writeFileSync } from 'node:fs';
import { dirname, extname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = dirname(fileURLToPath(import.meta.url));
const { en } = await import(join(HERE, '../src/lib/i18n/locales/en.ts'));
const { zhCN } = await import(join(HERE, '../src/lib/i18n/locales/zh-CN.ts'));
const CATALOG = { en, 'zh-CN': zhCN };
/** Catalog lookup with named params and explicit plurals (mirrors catalog.ts). */
function tr(locale, key, params = {}) {
  let value = CATALOG[locale][key];
  if (value === undefined) throw new Error(`harness: unknown catalog key ${key}`);
  if (typeof value !== 'string') {
    const n = Number(params.count);
    value = locale === 'en' && n === 1 && value.one !== undefined ? value.one : value.other;
  }
  return value.replace(/\{(\w+)\}/g, (m, name) => (name in params ? String(params[name]) : m));
}

function arg(name, fallback) {
  const index = process.argv.indexOf(`--${name}`);
  return index === -1 || index + 1 >= process.argv.length ? fallback : process.argv[index + 1];
}

const dist = arg('dist') && resolve(arg('dist'));
const outDir = resolve(arg('out', '.w4a-evidence'));
const head = arg('head', 'unknown');
const chromeBin = arg('chrome', process.env.CHROME_BIN || 'google-chrome');

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const sha256 = (buffer) => createHash('sha256').update(buffer).digest('hex');

const ORG = arg('slice') === 'settings-navigation' ? 'willow' : 'test-org';
const LOCALE_KEY = 'happyranch.ui.locale';
const EXTERNAL_BLOCK = ['https://*', 'http://*.com/*', 'http://*.net/*'];
const MIME = {
  '.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8', '.css': 'text/css; charset=utf-8',
  '.json': 'application/json; charset=utf-8', '.svg': 'image/svg+xml', '.png': 'image/png',
  '.woff2': 'font/woff2', '.woff': 'font/woff', '.ttf': 'font/ttf', '.ico': 'image/x-icon',
};

function distJs(dir) {
  const out = [];
  const walk = (d) => {
    for (const entry of readdirSync(d, { withFileTypes: true })) {
      const p = join(d, entry.name);
      if (entry.isDirectory()) walk(p);
      else if (p.endsWith('.js')) out.push(p);
    }
  };
  walk(dir);
  return out;
}

// ------------------------------------------------------------------ CDP driver
class CDP {
  constructor(url) {
    this.ws = new WebSocket(url);
    this.nextId = 1;
    this.pending = new Map();
    this.handlers = new Map();
    this.ready = new Promise((ok, fail) => {
      this.ws.addEventListener('open', () => ok());
      this.ws.addEventListener('error', () => fail(new Error('CDP websocket error')));
    });
    this.ws.addEventListener('close', () => {
      for (const pending of this.pending.values()) pending.reject(new Error('CDP websocket closed'));
      this.pending.clear();
    });
    this.ws.addEventListener('message', (event) => {
      const message = JSON.parse(typeof event.data === 'string' ? event.data : Buffer.from(event.data).toString('utf8'));
      if (message.id !== undefined) {
        const pending = this.pending.get(message.id);
        if (!pending) return;
        this.pending.delete(message.id);
        if (message.error) pending.reject(new Error(JSON.stringify(message.error)));
        else pending.resolve(message.result);
        return;
      }
      for (const handler of [...(this.handlers.get(message.method) || [])]) handler(message);
    });
  }

  async send(method, params = {}, sessionId) {
    await this.ready;
    const id = this.nextId++;
    const payload = { id, method, params };
    if (sessionId) payload.sessionId = sessionId;
    const promise = new Promise((ok, fail) => {
      const timer = setTimeout(() => {
        this.pending.delete(id);
        fail(new Error(`CDP command timed out: ${method} (${sessionId || 'browser'})`));
      }, 30000);
      this.pending.set(id, {
        resolve: value => { clearTimeout(timer); ok(value); },
        reject: error => { clearTimeout(timer); fail(error); },
      });
    });
    this.ws.send(JSON.stringify(payload));
    return promise;
  }

  waitFor(method, { sessionId, timeout = 30000 } = {}) {
    return new Promise((ok, fail) => {
      const handler = (message) => {
        if (sessionId && message.sessionId !== sessionId) return;
        off();
        clearTimeout(timer);
        ok(message.params);
      };
      this.handlers.set(method, [...(this.handlers.get(method) || []), handler]);
      const off = () => this.handlers.set(method, (this.handlers.get(method) || []).filter((h) => h !== handler));
      const timer = setTimeout(() => { off(); fail(new Error(`timeout waiting for CDP ${method}`)); }, timeout);
    });
  }

  close() {
    try { this.ws.close(); } catch { /* closed */ }
  }
}

async function waitForDevTools(userDataDir, timeout = 30000) {
  const file = join(userDataDir, 'DevToolsActivePort');
  const deadline = Date.now() + timeout;
  while (Date.now() < deadline) {
    if (existsSync(file)) {
      const [port, path] = readFileSync(file, 'utf8').split('\n');
      if (port && Number(port) > 0 && path) return { port: Number(port), path: path.trim() };
    }
    await sleep(100);
  }
  throw new Error(`Chrome DevTools port file not found at ${file}`);
}


// ------------------------------------------------------------------ synthetic API
const now = Date.now();
const iso = (msAgo) => new Date(now - msAgo).toISOString();
const LEDGER = [];
const HUNG = [];
let retirementSettingsGate = 'loaded';

// Daemon bytes that must survive every locale unchanged.
const HEALTH_SNAPSHOT = {
  uptime_seconds: 3 * 3600 + 14 * 60,
  loops: { work_hours_scheduler_loop: { last_tick_iso: iso(30e3), interval_seconds: 60, last_duration_seconds: 0.012 } },
  http: {
    __all__: { count: 120, p50: 0.01, p95: 0.05, max: 0.2 },
    'GET /api/v1/orgs/{slug}/tasks': { count: 42, p50: 0.008, p95: 0.02, max: 0.05 },
  },
  tasks: { pending_and_in_flight: 4 }, jobs_in_flight: 2, executor_sessions_active: 1, run_step_queue_depth: 7,
};
const DREAM_BASE = {
  scheduled_for: iso(9 * 3600e3), window_start: null, window_end: iso(8 * 3600e3), started_at: iso(9 * 3600e3),
  ended_at: null, transcript_path: null, founder_thread_id: null, error: null, summary: null,
};
const DREAMS = [
  { ...DREAM_BASE, dream_id: 'DREAM-0012', agent_name: 'engineering_manager', local_date: '2026-09-30', status: 'completed',
    summary: 'Routine nightly reflection — «raw» summary.', new_learnings_count: 2, kb_candidate_count: 0 },
  { ...DREAM_BASE, dream_id: 'DREAM-0011', agent_name: 'product_lead', local_date: '2026-09-30', status: 'completed',
    summary: 'Identified a recurring pattern.', new_learnings_count: 1, kb_candidate_count: 3, founder_thread_id: 'THR-010' },
  { ...DREAM_BASE, dream_id: 'DREAM-0009', agent_name: 'dev_agent', local_date: '2026-09-29', status: 'failed',
    new_learnings_count: 0, kb_candidate_count: 0, error: 'Executor API returned 503' },
];
const DREAM_DETAIL = {
  ...DREAMS[1], transcript: '## Reflection\n\nIdentified a recurring pattern.',
  kb_candidates: [{
    id: 7, dream_id: 'DREAM-0011', agent_name: 'product_lead', slug: 'spanish-after-hours', title: 'Spanish after-hours routing',
    topic: 'support', rationale: 'Seen three times this week.',
    status: 'pending', publication: 'historical_unpublished', promoted_kb_slug: null,
  }, {
    id: 8, dream_id: 'DREAM-0011', agent_name: 'product_lead', slug: 'oak', title: 'Oak guide',
    topic: 'ops', rationale: 'WhyOak', status: 'promoted', publication: 'promoted', promoted_kb_slug: 'oak-2',
  }, {
    id: 9, dream_id: 'DREAM-0011', agent_name: 'product_lead', slug: 'elm', title: 'Elm guide',
    topic: 'ops', rationale: 'WhyElm', status: 'rejected', publication: 'rejected', promoted_kb_slug: null,
  }],
};

// W4b todos
const TODO_WEEKLY = {
  schedule_id: 'SCHEDULE-042', agent_name: 'investment_advisor', team: 'engineering', kind: 'weekly',
  fire_at: '2026-07-25T01:00:00Z', recurrence: { day: 'Sat', time: '09:00' }, timezone: 'Asia/Shanghai',
  normalized_brief: 'Send the weekly market update — «raw» brief',
  source_instruction: 'Every Saturday, send me the weekly market update.',
  status: 'armed', active: 1, expires_at: '2026-10-23T12:00:00Z', indefinite: 0, spawned_task_ids: ['TASK-8899'],
  last_fired_at: '2026-07-18T01:00:00Z', fire_count: 3, created_at: '2026-07-01T00:00:00Z', updated_at: '2026-07-20T00:00:00Z',
};
const TODO_MONTHLY = {
  schedule_id: 'SCHEDULE-120', agent_name: 'portfolio_agent', team: 'engineering', kind: 'recurring',
  fire_at: '2026-08-10T01:00:00Z',
  recurrence: { freq: 'MONTHLY', interval: 2, ordinal: 'second', byday: ['MO'], time: '09:00', tz: 'Asia/Shanghai', until: null, count: 6, anchor_date: '2026-08-10' },
  timezone: 'Asia/Shanghai', normalized_brief: 'Review the recurring portfolio allocation',
  source_instruction: 'Review the portfolio on the second Monday every other month.',
  status: 'armed', active: 1, expires_at: null, indefinite: 0, spawned_task_ids: [], last_fired_at: null, fire_count: 0,
  created_at: '2026-07-01T00:00:00Z', updated_at: '2026-07-20T00:00:00Z',
};
const TODO_FAILED = {
  ...TODO_WEEKLY, schedule_id: 'SCHEDULE-071', agent_name: 'dev_agent', normalized_brief: 'Sync the customer changelog',
  status: 'failed', recurrence: { day: 'Fri', time: '17:00' }, timezone: 'America/Chicago', fire_count: 6,
};


// W4b work-hours
const WH = {
  enabled: true,
  agents: { mode: 'all', include: [], exclude: ['support_bot'] },
  default: { mode: 'windowed', window: { start: '09:00', end: '17:00', timezone: 'UTC' }, interval: '2h', days: ['mon', 'tue', 'wed', 'thu', 'fri'], catch_up_on_startup: false },
  teams: { eng: { mode: null, window: { start: null, end: null, timezone: 'America/Los_Angeles' }, interval: null, days: null, catch_up_on_startup: null } },
  overrides: { dev_agent: { mode: null, window: { start: null, end: '19:00', timezone: null }, interval: '30m', days: null, catch_up_on_startup: null } },
};
const WH_SETTINGS = {
  system: {
    claude_cli_path: { value: '/c', restart_required: true }, codex_cli_path: { value: '/c', restart_required: true },
    opencode_cli_path: { value: '/c', restart_required: true }, pi_cli_path: { value: '/c', restart_required: true },
    session_timeout_seconds: { value: 1800, restart_required: false }, queue_workers: { value: 3, restart_required: true },
    host_global_session_cap: { value: 13, restart_required: true }, protocol_dir: { value: 'protocol', restart_required: true },
  },
  org: {
    session_timeout_seconds: null,
    dreaming: { enabled: true, schedule: { time: '02:00', timezone: 'UTC' }, catch_up_on_startup: false },
    threads: { enabled: true, default_turn_cap: 500, invocation_timeout_seconds: null },
    working_hours: WH,
    // Settings → Organization renders the Shared Artifacts cleanup card (THR-417)
    // and, since THR-424 v4, Workflow setup; both need a complete org snapshot.
    shared_artifacts: {
      automatic_cleanup: false, effective_status: 'off', visibility: { available: true, reason: null },
      safety_checks: { complete_preview_windows: null, required_preview_windows: 7, refusal_reason: null },
      first_effective_on_at: null, legacy_file_count: null, legacy_bytes: null, legacy_deadline: null,
      legacy_deadline_projected: false, earliest_possible_permanent_deletion_at: null,
    },
  },
};
const WH_AGENT = (name, prompt) => ({ name, team: 'eng', role: 'worker', executor: 'claude', description: null, repos: {}, system_prompt: prompt });
const WH_WAKE = (o) => ({
  work_hour_id: 'WH-1', agent_name: 'dev_agent', local_date: '2026-09-30', slot: '09:00', mode: 'windowed',
  scheduled_for: '2026-09-30T09:00:00Z', started_at: null, ended_at: null, status: 'completed', routine_count: 2,
  spawned_task_ids: ['TASK-77'], spawned_task_count: 1, summary: 'Reviewed 3 PRs — «raw» summary.', transcript_path: null,
  session_id: null, error: null, created_at: '2026-09-30T09:00:00Z', ...o,
});


// W4b audit — one entry per narrative shape the V row asserts. Timestamps are
// one minute old so every row groups under the catalog TODAY header.
const AUDIT_ENTRIES = [
  { id: 4, task_id: 'TASK-1', session_id: 's1', agent: 'dev_agent', action: 'completion_report',
    payload: { status: 'completed', confidence: 90 }, timestamp: iso(60e3) },
  { id: 3, task_id: 'TASK-2', session_id: 's2', agent: 'code_reviewer', action: 'review_verdict',
    payload: { verdict: 'APPROVE' }, timestamp: iso(61e3) },
  { id: 2, task_id: 'THR-020', session_id: 's3', agent: 'engineering_manager', action: 'thread_dispatch',
    payload: { task_id: 'TASK-410', target_agent: 'qa_engineer', team: 'engineering' }, timestamp: iso(62e3),
    _thread_dream_id: 'DREAM-0011' },
  { id: 1, task_id: 'TASK-9', session_id: 's4', agent: null, action: 'session_end',
    payload: { duration_seconds: 80, token_usage: { total: 1500 } }, timestamp: iso(63e3) },
];


// W4c agents — a team manager (`lead`) so team-escalation-policy renders; a pending enrollment.
const W4C_LEAD = { name: 'lead', team: 'eng', role: 'manager', executor: 'claude', description: 'Leads «raw» engineering', repos: {}, system_prompt: 'You lead the eng team.' };
const W4C_ENROLLMENT = { name: 'new_hire_bot', team: 'eng', role: 'worker', executor: 'codex', description: 'Pending «raw» enrollment', status: 'pending', enrolled_by: 'lead', created_at: '2026-09-30T08:00:00Z' };
const W4C_POLICY = {
  team: 'eng', target_manager: 'lead', can_mutate: true,
  family: 'v2', contract_version: 'v2', selector_id: `APS-${'b'.repeat(64)}`, selector_epoch: 4,
  bootstrap_template: { title: 'Canonical legacy policy', normative_text: 'Normative text', clauses: [{ id: 'esc-one', category: 'protected', condition: 'Stop.', action: 'escalate_to_founder' }], continuation_phrase: 'routine follow-through' },
  v2_starter: { policy_id: 'team-eng-dual-text', title: 'Engineering escalation policy', what_to_escalate: 'Escalate starter.', what_not_to_escalate: 'Continue starter.' },
  active: {
    family: 'v2', activation_id: `APV2A-${'e'.repeat(64)}`, selector_epoch: 4, action: 'activate',
    created_at: '2026-09-03T00:00:00Z', actor_attribution: 'shared local operator credential',
    release: { id: `APV2-${'d'.repeat(64)}`, policy_id: 'team-eng-dual-text', version: 2, title: 'Eng «raw» policy title',
      what_to_escalate: 'Escalate «raw» scope changes.', what_not_to_escalate: 'Continue «raw» ordinary work.',
      digest: 'd'.repeat(64), actor_attribution: 'shared local operator credential' },
  },
};

// W4c skills
const W4C_SKILL = (o) => ({
  skill_id: 'pdf-tools', name: 'PDF Tools «raw»', type: 'managed', source: 'bundled', system_contract: false,
  visibility_category: 'toggleable', policy_class: 'standard', status: 'active', version: '1.4.2',
  validation_state: 'validated', assigned_agent_count: 1, effective_agent_count: 1, has_assigned_not_yet_effective: false,
  summary: 'Read and fill «raw» PDF forms.', ...o,
});
const W4C_SKILL_DETAIL = { ...W4C_SKILL({}), description: 'Full «raw» description of PDF tools.', when_to_use: 'When a «raw» PDF arrives.', owner: 'platform',
  validation: { ok: true, errors: [] }, assignments: [{ agent: 'dev_agent', assigned: true, effective: true, state: 'effective' }] };
const W4C_SKILL_STATUS = { skill_id: 'pdf-tools', source: 'bundled', in_catalog: true, validated: true, current_version: '1.4.2',
  assignments: [{ agent: 'dev_agent', assigned: true, effective: true, materialized_version: '1.4.2', state: 'effective' }],
  last_validation: null };
const W4C_VALIDATION = { label: 'Recent', events: [
  { id: 2, skill_id: 'pdf-tools', slug: 'pdf-tools', agent: 'dev_agent', source: 'first_party', severity: 'error', ok: false, version: '1.4.2',
    findings: ['Missing «raw» frontmatter field'], reason_codes: ['frontmatter_missing'], created_at: iso(5 * 60e3) },
  { id: 1, skill_id: 'pdf-tools', slug: 'pdf-tools', agent: null, source: 'materialization', severity: 'info', ok: true, version: '1.4.1',
    findings: [], reason_codes: [], created_at: iso(2 * 3600e3) },
] };
const W4C_CUSTOM = { skill_id: 'CS-1', slug: 'release-notes', name: 'Release Notes «raw»', description: 'Draft «raw» release notes.',
  current_version_id: 3, retired_at: null, validation_state: 'validated', content_hash: 'f'.repeat(64),
  skill_md_cache: '---\nname: release-notes\n---\n# Release «raw» notes', hidden_reason: null,
  reference_files: [{ path: 'references/checklist.md', size_bytes: 32, content: '# Review checklist\nCheck inputs.' }, { path: 'references/notes.txt', size_bytes: 14, content: 'Review context' }] };
const W4C_POLICY_HISTORY = { items: [], next_cursor: null };
// The shared /agents roster. W4c adds the `lead` manager (the policy page and
// entry card require a live manager with a unique teams.yaml registration);
// the W4b EligibilityEditor S row derives its expected live count from this list.
const ROSTER = [WH_AGENT('dev_agent', '## Routine Tasks\n- Review open PRs\n- Triage bugs'), WH_AGENT('support_bot', 'No routine section here.'), W4C_LEAD];

// Focused shipping Pane fixture. A valid revision is required for actual editing.
const PROMPT_DRAFT = '# 指令 🐎\n\n正文  \n\n    code\n\n```text\n例子\n```\n';
const SAFEGUARD_ROSTER = ROSTER.map(agent => ({ ...agent, revision: 'a'.repeat(64) }));
let safeguardPrompt = { system_prompt: W4C_LEAD.system_prompt, revision: 'a'.repeat(64) };
let safeguardReadback = null;
const SAFEGUARD_TASKS = ['delegated', 'blocked_on_job'].map((block_kind, index) => ({
  task_id: `TASK-CASE-${index ? 'B' : 'A'}`, assigned_agent: 'lead', team: 'eng',
  brief: 'Raw task brief / 原文', status: 'in_progress', block_kind,
  created_at: iso(3600e3), updated_at: iso(5 * 60e3),
  revisit_of_task_id: 'TASK-CASE-P', direct_revisits: ['TASK-CASE-R'],
}));

/** pathname -> payload (or (search) => payload). Later W4 slices add rows here. */
const W4D_KB = { slug: 'raw-knowledge', title: 'Authored «raw» Knowledge', type: 'RAW_Type', topic: 'Raw_Topic', tags: ['Raw_Tag'], body: 'Authored «raw» KB body.', authored_by: 'Raw_Agent', source_task: 'TASK-0042', related_entries: [], updated_at: iso(3600e3) };
// W4d-2 Usage response fixtures: windows are org wall-clock parts, not viewer instants.
const USAGE_META = {
  generated_at: '2026-09-29T06:03:00Z', data_through: '2026-09-29T06:03:00Z', timezone: 'Asia/Shanghai',
  current_window: { start_utc: '2026-09-22T06:03:00Z', end_utc: '2026-09-29T06:03:00Z', start_local: '2026-09-22T14:03:00+08:00', end_local: '2026-09-29T14:03:00+08:00' },
  previous_window: { start_utc: '2026-09-15T06:03:00Z', end_utc: '2026-09-22T06:03:00Z', start_local: '2026-09-15T14:03:00+08:00', end_local: '2026-09-22T14:03:00+08:00' },
};
const USAGE_WORKLOAD = { ...USAGE_META, agents: [{ agent: 'Raw_Agent',
  current: { task_runs: 12345, thread_wakes: 62, recorded_runtime: { seconds: 15000, known: 71, total: 72 }, deliveries: 2, delivery_unclassified_results: 1, replies: 22, reply_outcome_coverage: { recorded: 22, total_consumed: 24 } },
  previous: { task_runs: 12340, thread_wakes: 62, recorded_runtime: { seconds: 15000, known: 71, total: 72 }, deliveries: 0, delivery_unclassified_results: 0, replies: 22, reply_outcome_coverage: { recorded: 22, total_consumed: 24 } },
  deltas: { task_runs: { kind: 'absolute', value: 5, withheld_reason: null }, thread_wakes: { kind: 'no_change', value: 0, withheld_reason: null }, deliveries: { kind: 'new_from_zero', value: 2, withheld_reason: null }, replies: { kind: 'withheld', value: null, withheld_reason: 'reply_outcome_not_recorded' } },
}] };
const USAGE_COHORTS = [null, 'Raw_Model', 'Other_Model'].map(model => ({ executor: 'Raw_CLI', model, model_unpinned: model === null, current_runs: 20, previous_runs: 20 }));
const USAGE_UNATTRIBUTED = { worker_task: 0, manager_decision: 0, thread_reply: 0, thread_followup: 0, dream: 0, task_unclassified: 0, recovery: 1 };
const USAGE_ROWS = ['worker_task', 'manager_decision', 'thread_reply', 'thread_followup', 'dream'].map(run_type => {
  const period = { runs: 20, usage_coverage: { known: 20, total: 20, ratio: 1 }, fresh_input: { value: 12000, n_reported: 20, partial_count: 0 }, reread: { value: 54000, n_reported: 20, partial_count: 0 }, output: { value: 4100, n_reported: 20, partial_count: 0 }, decline_waste: run_type.startsWith('thread_') ? { state: 'no_declines', declined: 0, total: 20, rate: 0, usage_known: 0, fresh_input: { value: null, n_reported: 0 }, reread: { value: null, n_reported: 0 }, output: { value: null, n_reported: 0 } } : null };
  return { run_type, current: period, previous: period, deltas: { runs: { kind: 'absolute', value: 0, withheld_reason: null }, fresh_input: { kind: 'percent', value: -0.4, withheld_reason: null } } };
});
const USAGE_EFFICIENCY = search => ({ ...USAGE_META, cohorts: USAGE_COHORTS, rows: new URLSearchParams(search).has('executor') ? USAGE_ROWS : [], unattributed: { current: USAGE_UNATTRIBUTED, previous: USAGE_UNATTRIBUTED } });
const USAGE_REFRESH_FAILED = new Set();

const HOST_CLEANUP_CASES = ['checking', 'retrying', 'survivor', 'publication', 'stopped', 'unavailable', 'missing', 'clear', 'unrelated', 'inotify'];
const DISCOVERY_CODES = ['home_mode', 'home_owner', 'spool_mode', 'spool_owner', 'directory_unsafe',
  'directory_unavailable', 'foreign_record', 'invalid_record', 'unknown_entry', 'read_unavailable', 'persistent_pending'];
let pollMode = 'retrying';
function hostCleanupMetrics(mode) {
  const scenario = mode;
  const variant = { busy: 'checking', mixed: 'publication', pressure: 'survivor', offline: 'stopped',
    stale: 'inotify', malformed: 'checking', unknown: 'checking', fallback: 'unavailable', unwired: 'unavailable', scoped: 'unrelated' };
  mode = DISCOVERY_CODES.includes(mode) ? 'checking' : variant[scenario] ?? mode;
  const state = mode === 'publication' ? 'publishing_evidence' : ['stopped', 'unavailable'].includes(mode) ? 'unavailable' : ['clear', 'unrelated'].includes(mode) ? 'idle' : mode === 'checking' ? 'checking' : 'retrying';
  const recovery = {
    state, outstanding_count: ['clear', 'unrelated'].includes(mode) ? 0 : 1,
    cause_count: mode === 'clear' ? 0 : 1,
    last_checked_at: '2026-11-29T02:32:51Z',
    next_check_at: ['unavailable', 'idle'].includes(state) ? null : '2026-11-29T02:33:51Z',
    reason: mode === 'survivor' ? 'survivors_present' : mode === 'publication' ? 'evidence_pending' : state === 'unavailable' ? 'coordinator_unavailable' : mode === 'clear' ? 'clear' : mode === 'unrelated' ? 'unrelated_block' : 'checking',
    host_cause: mode === 'inotify' ? 'inotify_watch_pressure' : null,
  };
  if (DISCOVERY_CODES.includes(scenario)) recovery.discovery_reason = scenario;
  if (['busy', 'offline', 'stale', 'pressure'].includes(scenario)) recovery.discovery_reason = 'home_mode';
  if (scenario === 'mixed') recovery.discovery_reason = 'invalid_record';
  if (scenario === 'pressure') recovery.host_cause = 'inotify_watch_pressure';
  if (scenario === 'malformed') recovery.discovery_reason = ['home_mode'];
  if (scenario === 'unknown') recovery.discovery_reason = 'private-canary';
  if (['busy', 'unwired', 'fallback'].includes(scenario)) {
    Object.assign(recovery, { outstanding_count: null, cause_count: null, last_checked_at: null, next_check_at: null });
  }
  const unavailable = ['unwired', 'fallback'].includes(scenario);
  const stale = scenario === 'stale';
  const as_of = new Date().toISOString();
  const host_residue = { status: unavailable ? 'unavailable' : stale ? 'stale' : 'fresh',
    observed_at: unavailable ? null : stale ? new Date(Date.now() - 60000).toISOString() : as_of };
  return { ...HEALTH_SNAPSHOT, as_of, sources: { host_residue }, host_sessions: {
    wired: scenario !== 'unwired', backend: { name: 'linux-systemd-cgroup-v2', version: '0.1', healthy: true, probed_at: 0, capabilities: {} },
    admission: { cap: 13, active: 0, queue_depth: 1, oldest_wait_seconds: 12, shutdown: false },
    residue: { admission_blocked: !unavailable && mode !== 'clear', block_reason: unavailable || mode === 'clear' ? null : 'measurement_unhealthy',
      ...(scenario === 'scoped' ? { scope_blocks: { unavailable: false, by_kind: { host: 0, org: 1, agent: 0, session: 0 } } } : {}),
      survivors_count: mode === 'survivor' ? 1 : 0,
      ...(mode === 'missing' ? {} : { cleanup_recovery: recovery }) },
    receipts: { published_total: 1, window_size: 1, by_terminal_reason: { cancelled: 1 }, by_cleanup_status: { incomplete: 1 }, quiescent_count: 0, with_residue_count: 0 },
  } };
}

const composeEnabled = arg('expect-compose', 'false') === 'true';
const kbAudit = ['kb_published', 'kb_updated'].map((action, i) => ({
  id: 6 - i, task_id: 'kb:oak', agent: 'worker', action, timestamp: iso(50000 + i),
  payload: { v: 1, source: 'agent', actor_id: 'worker', slug: 'oak', revision_sha256: 'a'.repeat(64),
    ...(i ? { before_sha256: 'b'.repeat(64) } : { author_id: 'worker', requested_slug: 'oak', dream_id: null, candidate_id: null }) },
}));
const archiveId = 'c'.repeat(64);
const cleanupRun = 'd'.repeat(64);
const importRun = 'e'.repeat(64);
kbAudit.unshift(
  { id: 10, task_id: 'kb:oak', agent: 'manager', action: 'kb_restored', timestamp: iso(10000),
    payload: { v: 1, actor_id: 'manager', slug: 'oak', archive_id: archiveId, reverses_audit_id: 8,
      revision_sha256: 'a'.repeat(64) } },
  { id: 9, task_id: 'kb:~cleanup', agent: 'manager', action: 'kb_cleanup_completed', timestamp: iso(20000),
    payload: { v: 1, actor_id: 'manager', run_id: cleanupRun, plan_digest: cleanupRun, confirmation_ref: null,
      counts: { scanned: 2, protected: 0, flagged: 0, retired: 1, skipped: 0, remaining: 0 } } },
  { id: 8, task_id: 'kb:oak', agent: 'manager', action: 'kb_retired', timestamp: iso(30000),
    payload: { v: 1, actor_id: 'manager', slug: 'oak', archive_id: archiveId, run_id: cleanupRun,
      before_sha256: 'a'.repeat(64), reason: 'duplicate', survivor_slug: 'oak-2' } },
  { id: 7, task_id: 'kb:~import', agent: 'manager', action: 'kb_import_completed', timestamp: iso(40000),
    payload: { v: 1, actor_id: 'manager', run_id: importRun, plan_digest: importRun, confirmation_ref: null,
      counts: { scanned: 2, protected: 0, flagged: 0, publish: 1, blocked: 0, collisions: 1 } } },
);
const API_ROUTES = {
  [`/api/v1/orgs/${ORG}/kb/oak`]: { ...W4D_KB, slug: 'oak', body: 'Ordinary oak body' },
  [`/api/v1/orgs/${ORG}/kb/oak%0A`]: { ...W4D_KB, slug: 'oak\n', body: 'Legacy oak body' },
  [`/api/v1/orgs/${ORG}/kb/oak-2`]: { ...W4D_KB, slug: 'oak-2', title: 'Oak guide', topic: 'ops', type: 'precedent',
    tags: [], body: 'OakBody', authored_by: 'product_lead', source_task: 'DREAM-0011' },
  [`/api/v1/orgs/${ORG}/kb/search`]: { hits: [{ slug: 'raw-knowledge', title: W4D_KB.title, snippet: 'Search result marker', score: 5 }] },
  [`/api/v1/orgs/${ORG}/usage/workload`]: USAGE_WORKLOAD,
  [`/api/v1/orgs/${ORG}/usage/efficiency`]: USAGE_EFFICIENCY,
  [`/api/v1/orgs/${ORG}/kb`]: { entries: [W4D_KB] },
  [`/api/v1/orgs/${ORG}/kb/stats`]: { entries: [{ slug: W4D_KB.slug, view_count: 1000 }] },
  [`/api/v1/orgs/${ORG}/kb/raw-knowledge`]: W4D_KB,
  '/api/v1/auth/bootstrap': { token: 'w4a-evidence-token' },
  '/api/v1/orgs': { orgs: [{ slug: ORG, root: `/runtime/${ORG}` }], broken: [] },
  [`/api/v1/orgs/${ORG}/dashboard/summary`]: { org_age_days: 12 },
  // W4a-1 health
  '/api/v1/metrics': HEALTH_SNAPSHOT,
  // THR-408 W1: the page reads bounded bucketed history (three samples).
  '/api/v1/metrics/history': {
    mode: 'bucketed', definition_version: 1, since: iso(24 * 3600e3), until: iso(0), interval: '[since,until)', bucket_seconds: 60,
    buckets: [3, 2, 1].map((n) => ({ since: iso(n * 60e3), until: iso((n - 1) * 60e3), samples: 1, expected_slots: 1, observed_slots: 1, invalid_samples: 0, gap: false, restart: null })),
    series: { run_step_queue: { max: [1, 2, 3], mean: [1, 2, 3], samples: [1, 1, 1] } },
    coverage: { status: 'observed', legacy_rows_pending: 0, converted_this_request: 0, samples: 3, invalid_samples: 0, earliest_observed_at: iso(180e3), latest_observed_at: iso(60e3),
      expected_slots: 1440, observed_slots: 3, missing_slots: 1437, widest_missing_slots: 1437, cadence_seconds: 60, basis: 'utc_minute_slots', gaps_may_include_unconverted_legacy: false },
    limitations: [],
  },
  // W4a-1 dreams
  [`/api/v1/orgs/${ORG}/dreams`]: search => ({ dreams: DREAMS.map(d => ({ ...d, pending_kb_candidate_count: 0,
    ...(search.includes('include_candidates=pending') ? { pending_kb_candidates: [] } : {}) })) }),
  [`/api/v1/orgs/${ORG}/dreams/DREAM-0011`]: DREAM_DETAIL,
  // W4b todos
  [`/api/v1/orgs/${ORG}/schedules`]: { schedules: [TODO_WEEKLY, TODO_MONTHLY, TODO_FAILED] },
  [`/api/v1/orgs/${ORG}/schedules/SCHEDULE-042`]: TODO_WEEKLY,
  [`/api/v1/orgs/${ORG}/schedules/SCHEDULE-120`]: TODO_MONTHLY,
  // W4b work-hours
  [`/api/v1/orgs/${ORG}/settings`]: WH_SETTINGS,
  // Settings → Organization founder-name editor (synthetic, no identities).
  [`/api/v1/orgs/${ORG}/identities`]: { identities: [] },
  // workflow-setup's second org ('workflow-other') also hosts Setup in Settings → Organization.
  ['/api/v1/orgs/workflow-other/settings']: WH_SETTINGS,
  ['/api/v1/orgs/workflow-other/identities']: { identities: [] },
  [`/api/v1/orgs/${ORG}/settings/daemon-capacity`]: {
    live_apply_supported: true, active: { queue_workers: 6, host_global_session_cap: 13 },
    usage: null, safety_cap: null,
    running_at_daemon_start: { queue_workers: 6, host_global_session_cap: 13 },
    running_provenance: 'Resolved when the HappyRanch service started',
    persisted_yaml: { queue_workers: 6, host_global_session_cap: 13 },
    next_start: { queue_workers: 6, host_global_session_cap: 13 },
    environment_shadowed: [], environment_warning: null,
    producer_envelope: 13,
    producer_components: { task_workers: 6, thread_workers: 4, dream_workers: 1, wake_workers: 1, schedule_workers: 1 },
    effective_admission_cap: 13,
    effective_admission_reason: 'Startup-loaded host supervisor policy',
    warnings: [], revision: `sha256:${'a'.repeat(64)}`,
    restart_required: false, restart_pending: false,
    guidance: { queue_workers: 'Empirical worker guidance', host_global_session_cap: 'Empirical cap guidance', enforced: false },
    authorization: 'Local operator; daemon bearer required. Bearer authorization cannot be attributed to a verified person.',
  },
  [`/api/v1/orgs/${ORG}/agents`]: { agents: ROSTER },
  [`/api/v1/orgs/${ORG}/teams`]: { teams: [{ name: 'eng', manager: 'lead', workers: ['dev_agent', 'support_bot'] }] },
  [`/api/v1/orgs/${ORG}/work-hours`]: { work_hours: [
    WH_WAKE({}),
    WH_WAKE({ work_hour_id: 'WH-2', slot: '11:00', scheduled_for: '2026-09-30T11:00:00Z', status: 'failed', routine_count: 1, spawned_task_ids: [], summary: null, error: 'Executor exited 137' }),
    WH_WAKE({ work_hour_id: 'WH-3', agent_name: 'qa_engineer', status: 'weird_state', routine_count: 0, spawned_task_ids: [], summary: null }),
  ] },
  [`/api/v1/orgs/${ORG}/work-hours/next-wakes`]: { agent: 'dev_agent', enabled: true, timezone: 'America/Los_Angeles', mode: 'windowed', next_wakes: ['2026-10-01T15:00:00-07:00'], error: null },
  // W4b audit
  [`/api/v1/orgs/${ORG}/audit`]: { entries: AUDIT_ENTRIES, next_cursor: null },
  // W4c agents
  [`/api/v1/orgs/${ORG}/agents/enrollments`]: { enrollments: [W4C_ENROLLMENT] },
  ...Object.fromEntries(ROSTER.flatMap((a) => [
    [`/api/v1/orgs/${ORG}/agents/${a.name}/memory/entries/`, { entries: [] }],
    [`/api/v1/orgs/${ORG}/agents/${a.name}/cleanup-activity`, { activities: [] }],
  ])),
  [`/api/v1/orgs/${ORG}/tasks`]: { tasks: [], next_cursor: null },
  [`/api/v1/orgs/${ORG}/jobs/`]: { jobs: [] },
  '/api/v1/executors/runtime/profiles': { profiles: [] },
  '/api/v1/health/prereqs': { prereqs: ['claude', 'codex'].map((tool) => ({ tool, present: true, path: `/usr/bin/${tool}`, hint: '' })) },
  [`/api/v1/orgs/${ORG}/agents/lead/team-escalation-policy`]: W4C_POLICY,
  [`/api/v1/orgs/${ORG}/agents/lead/team-escalation-policy/v2/history`]: W4C_POLICY_HISTORY,
  // W4c skills
  [`/api/v1/orgs/${ORG}/skills/catalog`]: { items: [W4C_SKILL({})] },
  [`/api/v1/orgs/${ORG}/skills/catalog/pdf-tools`]: W4C_SKILL_DETAIL,
  [`/api/v1/orgs/${ORG}/skills/pdf-tools/status`]: W4C_SKILL_STATUS,
  [`/api/v1/orgs/${ORG}/skills/validation`]: W4C_VALIDATION,
  [`/api/v1/orgs/${ORG}/custom-skills/catalog`]: { skills: [W4C_CUSTOM] },
  [`/api/v1/orgs/${ORG}/custom-skills/CS-1`]: W4C_CUSTOM,
  [`/api/v1/orgs/${ORG}/custom-skills/CS-1/eligibility`]: { rules: [{ scope_type: 'team', scope_target: 'eng', effect: 'allow' }], revision: 2 },
  [`/api/v1/orgs/${ORG}/custom-skills/CS-1/versions`]: { versions: [{ id: 3, content_hash: 'f'.repeat(64), created_at: '2026-09-30T08:00:00Z', author_kind: 'founder', validation_state: 'validated' }] },
};

function api(pathname, search) {
  const row = API_ROUTES[pathname];
  if (row === undefined) return {};
  return typeof row === 'function' ? row(search) : row;
}

function startServer(root) {
  return new Promise((ok, fail) => {
    const server = createServer((request, response) => {
      try {
        const url = new URL(request.url, 'http://127.0.0.1');
        const p = url.pathname;
        if (p.startsWith('/api/')) {
          // The row is captured before any body read; handlers attach to THIS row.
          const row = { method: request.method, path: p, search: url.search, t: Date.now() };
          LEDGER.push(row);
          if ((p.endsWith('/events') || p.includes('/stream') || p.endsWith('/tail'))
              && !(selectedSlice === 'workflow-setup' && wfFixture.grouping.active && /\/tasks\/[^/]+\/events$/.test(p))) {
            response.writeHead(200, { 'content-type': 'text/event-stream', 'cache-control': 'no-store' });
            HUNG.push(response);
            return;
          }
          // Usage-only scenario fixtures, selected by the evidence page URL.
          // These exercise ordinary shipping fetches; no app/bundle seam is added.
          const ref = new URL(request.headers.referer || 'http://127.0.0.1');
          if (selectedSlice === 'host-cleanup' && p === '/api/v1/metrics') {
            const mode = ref.searchParams.get('hostCleanup') || 'checking';
            row.hostCleanup = mode;
            row.served = mode === 'retrying' ? pollMode : mode;
            if (['initial-error', 'refresh-error'].includes(row.served)) {
              setTimeout(() => {
                response.writeHead(503, { 'content-type': 'application/json' });
                response.end('{}');
              }, mode === 'initial-error' ? 1800 : 0);
              return;
            }
            response.writeHead(200, { 'content-type': 'application/json', 'cache-control': 'no-store' });
            response.end(JSON.stringify(hostCleanupMetrics(row.served))); return;
          }
          // The header → Settings draft case mounts AgentKnowledge alongside
          // the prompt. Its successful history read requires the list shape.
          if (selectedSlice === 'header-language' && request.method === 'GET'
              && p === `/api/v1/orgs/${ORG}/agents/lead/knowledge/imports`) {
            response.writeHead(200, { 'content-type': 'application/json' });
            response.end(JSON.stringify({ operations: [] })); return;
          }
          if (selectedSlice === 'header-language' && p === `/api/v1/orgs/${ORG}/tasks/roots`) {
            response.writeHead(200, { 'content-type': 'application/json', 'cache-control': 'no-store' });
            response.end(JSON.stringify({ tasks: [], next_cursor: null })); return;
          }
          if (['agents-safeguard', 'header-language'].includes(selectedSlice)) {
            const state = ref.searchParams.get('agentsFixture') || 'populated';
            if (p === `/api/v1/orgs/${ORG}/agents/lead/system-prompt` && request.method === 'PUT') {
              const row = LEDGER.at(-1);
              let body = '';
              request.on('data', chunk => { body += chunk; });
              request.on('end', () => {
                row.body = JSON.parse(body);
                safeguardPrompt = { system_prompt: row.body.system_prompt, revision: 'b'.repeat(64) };
                response.writeHead(200, { 'content-type': 'application/json', 'cache-control': 'no-store' });
                response.end(JSON.stringify({ agent: 'lead', ...safeguardPrompt }));
              });
              return;
            }
            if (p === `/api/v1/orgs/${ORG}/agents`) {
              const payload = { agents: SAFEGUARD_ROSTER.map(agent => agent.name === 'lead' ? { ...agent, ...safeguardPrompt } : agent) };
              if (url.searchParams.has('_prompt_readback')) {
                LEDGER.at(-1).cacheControl = request.headers['cache-control'];
                safeguardReadback = () => {
                  response.writeHead(200, { 'content-type': 'application/json', 'cache-control': 'no-store' });
                  response.end(JSON.stringify(payload));
                  safeguardReadback = null;
                };
                HUNG.push(response); return;
              }
              response.writeHead(200, { 'content-type': 'application/json', 'cache-control': 'no-store' });
              response.end(JSON.stringify(payload)); return;
            }
            if (p === `/api/v1/orgs/${ORG}/tasks`) {
              if (state === 'loading') { HUNG.push(response); return; }
              response.writeHead(state === 'error' ? 500 : 200, { 'content-type': 'application/json', 'cache-control': 'no-store' });
              response.end(JSON.stringify(state === 'error' ? { detail: 'Raw diagnostic' } : { tasks: state === 'empty' ? [] : SAFEGUARD_TASKS, next_cursor: null })); return;
            }
          }
          if (selectedSlice === 'assistant-retirement') {
            if (p.includes('/assistant')) {
              response.writeHead(404, { 'content-type': 'application/json' });
              response.end(JSON.stringify({ detail: 'retired synthetic fixture' })); return;
            }
            if (p === `/api/v1/orgs/${ORG}/tasks/roots`) {
              response.writeHead(200, { 'content-type': 'application/json' });
              response.end(JSON.stringify({ tasks: [], next_cursor: null })); return;
            }
            if (p === `/api/v1/orgs/${ORG}/settings`) {
              const gate = retirementSettingsGate;
              LEDGER.at(-1).settingsGate = gate;
              if (gate === 'loading') { HUNG.push(response); return; }
              if (gate === 'error' || gate === 'no-data') {
                response.writeHead(gate === 'error' ? 503 : 200, { 'content-type': 'application/json' });
                response.end(JSON.stringify(gate === 'error' ? { detail: 'retirement fixture error' } : null)); return;
              }
            }
          }
          if (selectedSlice === 'locale-activation' && p === '/api/v1/orgs' && ref.searchParams.has('localeStartup')) { HUNG.push(response); return; }
          if (selectedSlice === 'feature-flags' && ffFixture.handle(request, response, p, ref, row)) return;
          if (selectedSlice === 'task-attr-definitions' && tadFixture.handle(request, response, p, url, row)) return;
          if (selectedSlice === 'task-attr-list' && talFixture.handle(request, response, p, url, row)) return;
          if (selectedSlice === 'agents-create' && acFixture.handle(request, response, p, url, row)) return;
          if (selectedSlice === 'health-trends' && htFixture.handle(request, response, p, ref)) return;
          if (selectedSlice === 'workflow-setup') {
            const handled = wfFixture.handle(request, response, p, row);
            if (handled === 'hang') { HUNG.push(response); return; }
            if (handled) return;
          }
          if (selectedSlice === 'settings-navigation' && request.method === 'GET') {
            response.on('finish', () => { row.status = response.statusCode; });
            if (p === held.emptyPolicy) {
              const { team, target_manager, can_mutate, bootstrap_template, v2_starter, selector_id } = W4C_POLICY;
              response.writeHead(200, { 'content-type': 'application/json', 'cache-control': 'no-store' });
              response.end(JSON.stringify({ team, target_manager, can_mutate, bootstrap_template, v2_starter, selector_id,
                family: 'empty', selector_epoch: 0, bootstrap_required: true }));
              return;
            }
            if (p === held.noManager) {
              response.writeHead(200, { 'content-type': 'application/json', 'cache-control': 'no-store' });
              response.end(JSON.stringify({ teams: [{ ...API_ROUTES[p].teams[0], manager: null }] }));
              return;
            }
            if (p === held.failedRead) {
              response.writeHead(503, { 'content-type': 'application/json', 'cache-control': 'no-store' });
              response.end(JSON.stringify({ detail: 'Unavailable' }));
              return;
            }
          }
          if (held.policyPosts && request.method === 'POST' &&
              p === `/api/v1/orgs/${ORG}/agents/lead/team-escalation-policy/v2/releases`) {
            const posts = held.policyPosts;
            let raw = '';
            request.setEncoding('utf8');
            request.on('data', chunk => { raw += chunk; });
            request.on('end', () => posts.push({
              raw,
              // Terminate with a definite HTTP response. Closing a pooled
              // socket without headers can trigger a Chromium transport retry.
              interrupt() {
                row.status = 503;
                response.writeHead(503, { 'content-type': 'application/json' });
                response.end(JSON.stringify({ detail: 'Outcome unavailable' }));
              },
            }));
            return;
          }
          if (selectedSlice === 'settings-navigation' && request.method === 'POST' && p === `/api/v1/orgs/${ORG}/custom-skills`) {
            let body = '';
            request.on('data', chunk => { body += chunk; });
            request.on('end', () => {
              row.body = JSON.parse(body);
              held.release = () => {
                delete held.release;
                response.writeHead(201, { 'content-type': 'application/json' });
                response.end(JSON.stringify(W4C_CUSTOM));
              };
            });
            return;
          }
          if (selectedSlice === 'work-hours-reachability') {
            const fixture = workHoursFixture(p, ref, { org: ORG, settings: WH_SETTINGS, roster: ROSTER });
            if (fixture !== undefined) { response.writeHead(200, { 'content-type': 'application/json', 'cache-control': 'no-store' }); response.end(JSON.stringify(fixture)); return; }
          }
          const fixture = ref.searchParams.get('publicationFixture');
          if (ref.pathname.endsWith('/kb') && p === `/api/v1/orgs/${ORG}/dreams`) {
            // An older daemon would still send actionable data to the former Knowledge queue.
            response.writeHead(200, { 'content-type': 'application/json', 'cache-control': 'no-store' });
            response.end(JSON.stringify({ dreams: DREAMS.map(d => ({ ...d, pending_kb_candidate_count: 1,
              pending_kb_candidates: [DREAM_DETAIL.kb_candidates[0]] })) }));
            return;
          }
          if (fixture && [`/api/v1/orgs/${ORG}/kb`, `/api/v1/orgs/${ORG}/dreams`].includes(p)) {
            if (fixture === 'loading') { HUNG.push(response); return; }
            response.writeHead(fixture === 'denied' ? 403 : fixture === 'error' ? 503 : 200,
              { 'content-type': 'application/json', 'cache-control': 'no-store' });
            response.end(JSON.stringify(fixture === 'empty' ? { dreams: [], entries: [] } : { detail: 'Unavailable' }));
            return;
          }
          if (ref.searchParams.get('task_id')?.startsWith('kb:') && p === `/api/v1/orgs/${ORG}/audit`) {
            response.writeHead(200, { 'content-type': 'application/json', 'cache-control': 'no-store' });
            response.end(JSON.stringify({ entries: kbAudit.filter(e => e.task_id === url.searchParams.get('task_id')
              && (!url.searchParams.has('action') || url.searchParams.get('action') === e.action)), next_cursor: null }));
            return;
          }
          const mode = ref.searchParams.get('usageFixture');
          if (p.includes('/usage/') && mode === 'loading') { HUNG.push(response); return; }
          if (p.includes('/usage/') && (mode === 'error' || (mode === 'stale' && USAGE_REFRESH_FAILED.has(p + url.search + ref.search)))) {
            response.writeHead(503, { 'content-type': 'application/json', 'cache-control': 'no-store' });
            response.end(JSON.stringify({ detail: 'Raw diagnostic' })); return;
          }
          if (p.includes('/usage/') && mode === 'stale') USAGE_REFRESH_FAILED.add(p + url.search + ref.search);
          if (p === `/api/v1/orgs/${ORG}/kb/old-rule`) {
            response.writeHead(410, { 'content-type': 'application/json' });
            response.end(JSON.stringify({ detail: { code: 'kb_entry_retired', survivor_slug: 'oak-2', archive_id: 'archive-1' } }));
            return;
          }
          let payload = api(p, url.search);
          if (ref.searchParams.has('retiredHistory') && p === `/api/v1/orgs/${ORG}/dreams/DREAM-0011`) {
            payload = { ...DREAM_DETAIL, kb_candidates: [{ ...DREAM_DETAIL.kb_candidates[1], promoted_kb_slug: 'old-rule' }] };
          }
          if (ref.searchParams.has('legacyHistory') && p === `/api/v1/orgs/${ORG}/dreams/DREAM-0011`) {
            payload = { ...DREAM_DETAIL, kb_candidates: ['oak\n', 'search', 'stats'].map((slug, i) => ({
              ...DREAM_DETAIL.kb_candidates[1], id: 20 + i, slug, promoted_kb_slug: slug, title: `Legacy ${slug}`,
            })) };
          }
          if (p.includes('/usage/') && mode === 'empty-zone') payload = { ...payload, timezone: '' };
          if (p.includes('/usage/') && mode === 'empty') payload = p.endsWith('/workload') ? { ...USAGE_META, agents: [] } : { ...USAGE_META, cohorts: [], rows: [], unattributed: { current: USAGE_UNATTRIBUTED, previous: null } };
          response.writeHead(200, { 'content-type': 'application/json; charset=utf-8', 'cache-control': 'no-store' });
          response.end(JSON.stringify(payload));
          return;
        }
        if (selectedSlice === 'feature-flags' && p === '/__ff_reset') {
          ffFixture.reset(url.searchParams.get('wh'));
          response.writeHead(204, { 'cache-control': 'no-store' });
          response.end();
          return;
        }
        if (p === '/__w4a_blank') {
          response.writeHead(200, { 'content-type': 'text/html; charset=utf-8', 'cache-control': 'no-store' });
          response.end('<!doctype html><title>w4a second tab</title>');
          return;
        }
        let file = p === '/' ? join(root, 'index.html') : join(root, decodeURIComponent(p));
        if (!existsSync(file) || statSync(file).isDirectory()) file = join(root, 'index.html');
        response.writeHead(200, { 'content-type': MIME[extname(file)] || 'application/octet-stream', 'cache-control': 'no-store' });
        response.end(readFileSync(file));
      } catch (error) {
        response.writeHead(500);
        response.end(String(error));
      }
    });
    server.on('error', fail);
    server.listen(0, '127.0.0.1', () => ok({ server, url: `http://127.0.0.1:${server.address().port}` }));
  });
}

const seedLocale = (locale) => `try { localStorage.setItem(${JSON.stringify(LOCALE_KEY)}, ${JSON.stringify(locale)}); } catch (e) {}`;
const CHINESE_NAVIGATOR = `(() => {
  Object.defineProperty(Navigator.prototype, 'language', { get: () => 'zh-CN', configurable: true });
  Object.defineProperty(Navigator.prototype, 'languages', { get: () => ['zh-CN', 'zh'], configurable: true });
})();`;
// textContent, not innerText: CSS text-transform must not hide catalog bytes.
const bodyHas = (s) => `document.body.textContent.includes(${JSON.stringify(s)})`;
const langIs = (l) => `document.documentElement.lang === ${JSON.stringify(l)}`;
const noOverflow = `document.documentElement.scrollWidth <= innerWidth + 1`;
/** Cards (parents of rows matching `rowSel`) whose content is wider than the card; `cards` keeps it non-vacuous. */
const cardsContain = (rowSel) => `(() => {
  const cards = [...new Set([...document.querySelectorAll(${JSON.stringify(rowSel)})].map((a) => a.parentElement))];
  return { cards: cards.length > 0, over: cards.filter((c) => c.scrollWidth > c.clientWidth).map((c) => \`clientW=\${c.clientWidth} scrollW=\${c.scrollWidth}\`) };
})()`;

// ------------------------------------------------------------------ route tables
/** W4c: every bordered rounded card on the page (parent of any child) must hold its content. */
const BORDERED_CARD_CHILD = '[class*="rounded"][class*="border"] > *';
const DREAM_CARD = (id) => `[...document.querySelectorAll('li > button')].find((b) => b.textContent.includes(${JSON.stringify(id)}))`;

/**
 * Case V rows. `keys` are catalog keys (string or [key, params]) that must be
 * visible; `verbatim` are daemon bytes that must render unchanged; `ready` is
 * the content predicate; optional `prep(page, h)` drives the page to the state.
 */
const USAGE_BUTTON = label => `[...document.querySelectorAll('#usage-efficiency-heading ~ * button, section[aria-labelledby="usage-efficiency-heading"] button')].find(b => b.textContent.trim() === ${JSON.stringify(label)})`;
async function chooseUsage(page, h) {
  await h.waitTrue(page, bodyHas('Raw_CLI'), 'Usage cohort options');
  await h.clickSrc(page, USAGE_BUTTON('Raw_CLI'));
  // The default response inserts a table above/below the same controls. Finish
  // that layout change before measuring a named-model button for a real click.
  await h.waitTrue(page, `document.querySelectorAll('section table').length === 2`, 'default Efficiency response');
  await h.waitTrue(page, `Boolean(${USAGE_BUTTON('Raw_Model')})`, 'named model option');
  await h.clickSrc(page, USAGE_BUTTON('Raw_Model'));
  await h.waitTrue(page, `${USAGE_BUTTON('Raw_Model')}.getAttribute('aria-pressed') === 'true' && document.querySelectorAll('section table').length === 2`, 'selected named Efficiency response');
}
const usageGeometry = (locale, width) => [['labelled scroll regions, contained sections, sticky identity and narrow hint', `(() => {
  const sections = [...document.querySelectorAll('section[aria-labelledby^="usage-"]')];
  const regions = sections.flatMap(s => [...s.querySelectorAll('[role="region"]')]);
  const hints = regions.map(r => r.previousElementSibling);
  return { sections: sections.length, tables: document.querySelectorAll('section table').length, regions: regions.length,
    contained: sections.every(s => s.scrollWidth <= s.clientWidth + 1),
    labelled: regions.every(r => r.getAttribute('aria-label') === (r.closest('section').getAttribute('aria-labelledby').includes('workload') ? ${JSON.stringify(tr(locale, 'usage.scrollLabel', { label: tr(locale, 'usage.workloadTable') }))} : ${JSON.stringify(tr(locale, 'usage.scrollLabel', { label: tr(locale, 'usage.efficiencyTable') }))}) && r.tabIndex === 0),
    sticky: regions.every(r => [...r.querySelectorAll('th:first-child')].every(th => getComputedStyle(th).position === 'sticky')),
    hint: hints.every(p => p.textContent === ${JSON.stringify(tr(locale, 'usage.scrollHint'))} && (getComputedStyle(p).display !== 'none') === ${width < 768}),
    overflow: regions.every(r => r.scrollWidth > r.clientWidth) };
})()`, { sections: 2, tables: 2, regions: 2, contained: true, labelled: true, sticky: true, hint: true, overflow: width === 390 }]];

const VIEW_ROUTES = [
  {
    id: 'usage-unselected', route: 'usage', path: `/orgs/${ORG}/usage`, ready: () => bodyHas('Raw_Agent'),
    keys: ['usage.chooseCohort', 'usage.chooseCliFirst', 'usage.workload', 'usage.efficiency'], verbatim: ['Raw_Agent', 'Raw_CLI', 'Asia/Shanghai'],
    checks: () => [['first load retains no selected CLI/model and no Efficiency figures', `document.querySelectorAll('section table').length === 1 && document.querySelector('section[aria-labelledby="usage-efficiency-heading"]').querySelectorAll('button[aria-pressed="true"]').length === 0`, true]],
  },
  {
    id: 'usage-populated', route: 'usage', path: `/orgs/${ORG}/usage`, ready: () => bodyHas('Raw_Agent'), prep: chooseUsage,
    keys: ['usage.title', 'usage.compare', 'usage.workload', 'usage.efficiency', 'usage.workloadQuestion', 'usage.efficiencyQuestion', 'usage.agent', 'usage.taskRuns', 'usage.threadWakes', 'usage.runtime', 'usage.deliveries', 'usage.replies', 'usage.runType', 'usage.runs', 'usage.freshMedian', 'usage.rereadMedian', 'usage.outputMedian', 'usage.declineWaste', 'usage.workerTask', 'usage.managerDecision', 'usage.threadReply', 'usage.threadFollowup', 'usage.dream', 'usage.unpinned', 'usage.runtimeFootnote', 'usage.deliveryFootnote', 'usage.countFootnote', 'usage.freshFootnote', 'usage.rereadFootnote', 'usage.outputFootnote', 'usage.declineFootnote', 'usage.medianFootnote', 'usage.usageMissingFootnote'],
    verbatim: ['Raw_Agent', 'Raw_CLI', 'Raw_Model', 'Asia/Shanghai', '12,345'], checks: usageGeometry,
  },
  {
    id: 'usage-empty', route: 'usage', path: `/orgs/${ORG}/usage?usageFixture=empty`, ready: locale => bodyHas(tr(locale, 'usage.workloadEmpty')),
    keys: ['usage.workloadEmpty', 'usage.efficiencyEmpty', 'usage.taskRunsDefinition', 'usage.threadWakesDefinition', 'usage.runtimeDefinition', 'usage.deliveriesDefinition', 'usage.repliesDefinition'], verbatim: ['Asia/Shanghai'],
    checks: locale => [['localized Workload definitions list accessible name', `document.querySelector('section[aria-labelledby="usage-workload-heading"] ul').getAttribute('aria-label')`, tr(locale, 'usage.workloadDefinitions')]],
  },
  {
    id: 'usage-loading', route: 'usage', path: `/orgs/${ORG}/usage?usageFixture=loading`, ready: () => `document.querySelectorAll('[data-testid="usage-skeleton"]').length === 2`,
    keys: ['usage.workloadLoading', 'usage.efficiencyOptionsLoading', 'usage.taskRuns', 'usage.freshMedian'], verbatim: [],
    checks: () => [['two loading sections remain busy without figures', `document.querySelectorAll('[aria-busy="true"]').length`, 2]],
  },
  {
    id: 'usage-error', route: 'usage', path: `/orgs/${ORG}/usage?usageFixture=error`, ready: locale => bodyHas(tr(locale, 'usage.loadError', { view: tr(locale, 'usage.efficiency') })),
    keys: [['usage.loadError', { view: '@usage.workload' }], ['usage.loadError', { view: '@usage.efficiency' }], 'usage.retry', 'usage.workloadFailed', 'usage.efficiencyOptionsFailed'], verbatim: [],
    checks: locale => [['independent retry controls and Compare survive', `(() => { const sections = [...document.querySelectorAll('section[aria-labelledby^="usage-"]')]; return sections.length === 2 && sections.every(s => { const buttons = [...s.querySelectorAll('button')]; return buttons.length === 1 && buttons[0].textContent.trim() === ${JSON.stringify(tr(locale, 'usage.retry'))}; }) && Boolean(document.querySelector('[role="switch"]')); })()`, true]],
  },
  {
    id: 'usage-stale', route: 'usage', path: `/orgs/${ORG}/usage?usageFixture=stale`, ready: () => bodyHas('Raw_Agent'),
    prep: async (page, h) => {
      await chooseUsage(page, h);
      await h.clickSrc(page, `document.querySelector('[role="switch"]')`);
      await h.waitTrue(page, bodyHas('−0.4%'), 'comparison');
      await sleep(31000);
      await h.clickSrc(page, `document.querySelector('[role="switch"]')`);
      const stale = tr(await h.evaluate(page, 'document.documentElement.lang'), 'usage.stale');
      await h.waitTrue(page, `(() => { const sections = [...document.querySelectorAll('section[aria-labelledby^="usage-"]')]; return sections.length === 2 && sections.every(s => s.textContent.includes(${JSON.stringify(stale)})); })()`, 'both stale Usage responses');
    },
    keys: ['usage.stale', 'usage.retry'], verbatim: ['Raw_Agent', 'Raw_Model', 'Asia/Shanghai'],
    checks: (locale) => [['stale data retains original timestamp and cohort', `(() => { const sections = [...document.querySelectorAll('section[aria-labelledby^="usage-"]')]; return sections.length === 2 && sections.every(s => s.textContent.includes(${JSON.stringify(tr(locale, 'usage.dataThrough', { stamp: locale === 'en' ? 'Sep 29, 14:03 (Asia/Shanghai)' : '9月29日 14:03 (Asia/Shanghai)' }))})) && ${USAGE_BUTTON('Raw_Model')}.getAttribute('aria-pressed') === 'true'; })()`, true]],
  },
  {
    id: 'kb-list', route: 'kb', path: `/orgs/${ORG}/kb`, ready: () => bodyHas(W4D_KB.title),
    keys: ['kb.pageTitle', 'kb.railAllEntries', 'kb.railTagsSection', ['kb.headerEyebrow', { count: 1, number: '1' }], ['kb.viewedLabel', { count: 1000, number: '1,000' }]],
    verbatim: [W4D_KB.title, 'RAW_Type', 'Raw_Tag', 'raw-knowledge'],
    checks: () => [
      ['heading and entry text fit their containers', `(() => {
        const main = document.querySelector('main main');
        const heading = main?.querySelector('h1');
        const title = [...(main?.querySelectorAll('a div') ?? [])].find(el => el.textContent === ${JSON.stringify(W4D_KB.title)});
        if (!main || !heading || !title) return false;
        return [heading, title].every(el => {
          const range = document.createRange(); range.selectNodeContents(el);
          const rects = [...range.getClientRects()];
          if (!rects.length) return false;
          return rects.every(r => {
            if (r.width <= 0 || r.left < 0 || r.right > innerWidth) return false;
            for (let parent = el; parent; parent = parent.parentElement) {
              if (!['hidden', 'auto', 'scroll', 'clip'].includes(getComputedStyle(parent).overflowX)) continue;
              const box = parent.getBoundingClientRect();
              if (r.left < box.left - 1 || r.right > box.right + 1) return false;
            }
            return true;
          });
        });
      })()`, true],
      ['raw type has no text transform', `(() => { const badge = [...document.querySelectorAll('main a span')].find(el => el.textContent === 'RAW_Type'); return Boolean(badge && getComputedStyle(badge).textTransform === 'none'); })()`, true],
    ],
  },
  {
    id: 'retiredKnowledgeLink', route: 'retired KB', path: `/orgs/${ORG}/kb/old-rule`,
    ready: locale => `${bodyHas(tr(locale, 'kb.retired'))} || ${bodyHas(tr(locale, 'kb.entryError'))}`,
    keys: ['kb.retired', ['kb.survivor', { slug: 'oak-2' }]], verbatim: ['old-rule'],
    checks: () => [['survivor link', `document.querySelector('[role="dialog"] a')?.pathname`, `/orgs/${ORG}/kb/oak-2`]],
  },
  {
    id: 'retiredKnowledgeLink-dream', route: 'Dreams → retired KB', path: `/orgs/${ORG}/dreams?retiredHistory=1`,
    ready: () => bodyHas('DREAM-0011'),
    prep: async (page, h) => {
      await h.clickSrc(page, DREAM_CARD('DREAM-0011'));
      const link = `document.querySelector('[role="dialog"] a[href$="/kb/old-rule"]')`;
      await h.waitTrue(page, `Boolean(${link})`, 'retired history link');
      await h.clickSrc(page, link);
      await h.waitTrue(page, `Boolean(document.querySelector('[role="dialog"] a[href$="/kb/oak-2"]') || document.querySelector('[role="dialog"] .text-feedback-danger'))`, 'retired detail');
    },
    keys: ['kb.retired', ['kb.survivor', { slug: 'oak-2' }]], verbatim: ['old-rule'],
  },
  {
    id: 'kb-detail', route: 'kb detail', path: `/orgs/${ORG}/kb/raw-knowledge`, ready: () => bodyHas(W4D_KB.body),
    keys: ['kb.pageTitle', 'kb.sourceTaskLabel', ['kb.authoredBy', { agent: 'Raw_Agent' }]],
    verbatim: [W4D_KB.title, W4D_KB.body, 'Raw_Agent', 'TASK-0042'],
    // Bind the bounds oracle to this open drawer and its verbatim authored title.
    checks: () => [['drawer fits viewport', `(() => { const el = [...document.querySelectorAll('[role="dialog"][data-state="open"]')].find(d => d.querySelector('h2')?.textContent === ${JSON.stringify(W4D_KB.title)}); if (!el) return false; const r = el.getBoundingClientRect(); return r.left >= 0 && r.right <= innerWidth; })()`, true]],
  },
  {
    id: 'knowledgeWithoutQueue', route: 'kb', path: `/orgs/${ORG}/kb`, ready: () => bodyHas(W4D_KB.title),
    keys: ['kb.pageTitle'], verbatim: [W4D_KB.title],
    checks: locale => [
      ['no queue or hidden decision targets', `![...document.querySelectorAll('button,ul,[tabindex]')].some(n =>
        /Candidates|候选条目|pending review|待审核|Spanish after-hours routing/.test(n.getAttribute('aria-label') || n.textContent))`, true],
      ['Compose profile', bodyHas(tr(locale, 'kb.composeButton')), composeEnabled],
    ],
  },
  ...['kb', 'dreams'].flatMap(route => ['loading', 'empty', 'denied', 'error'].map(mode => {
    const key = mode === 'loading' ? route + '.loading' : mode === 'empty'
      ? (route === 'kb' ? 'kb.emptyListTitle' : 'dreams.empty.title')
      : (route === 'kb' ? 'kb.loadError' : 'dreams.error.load');
    return {
      id: `${route}-publication-${mode}`, route, path: `/orgs/${ORG}/${route}?publicationFixture=${mode}`,
      ready: locale => mode === 'loading'
        ? `!!document.querySelector('[aria-label="' + ${JSON.stringify(tr(locale, key))} + '"]')`
        : bodyHas(tr(locale, key)),
      keys: mode === 'loading' ? [] : [key], verbatim: [],
      checks: () => [['no review controls', `!document.querySelector('[aria-label="Accept"], [aria-label="Dismiss"], [aria-label="接受"], [aria-label="忽略"]')`, true]],
    };
  })),
  ...[false, true].map(single => ({
    id: single ? 'kbScopeFilters-action' : 'kbScopeFilters', route: 'audit',
    path: `/orgs/${ORG}/audit?task_id=kb%3Aoak${single ? '&action=kb_published' : ''}`,
    ready: () => bodyHas('worker'), verbatim: ['kb:oak'],
    keys: ['kb_published', ...(single ? [] : ['kb_updated', 'kb_retired', 'kb_restored'])].map(action =>
      [`audit.n.${action}`, { agent: action.startsWith('kb_re') ? 'manager' : 'worker', target: 'kb:oak' }]),
    checks: () => [
      ['one row per action', `document.body.textContent.split('kb:oak').length - 1`, single ? 1 : 4],
      ['no task or thread links', `![...document.querySelectorAll('a')].some(a => a.textContent.includes('kb:oak'))`, true],
    ],
  })),
  ...['cleanup', 'import'].map(kind => ({
    id: `kbScopeFilters-${kind}`, route: 'audit',
    path: `/orgs/${ORG}/audit?task_id=kb%3A~${kind}`,
    ready: () => bodyHas('manager'), verbatim: [],
    keys: [[`audit.n.kb_${kind}_completed`, { agent: 'manager' }]],
  })),
  {
    id: 'health', route: 'health', path: `/orgs/${ORG}/health`,
    // THR-376 r2 H1 renders the HTTP method as a badge beside the verbatim route template.
    ready: () => `${bodyHas('work_hours_scheduler_loop')} && ${bodyHas('/api/v1/orgs/{slug}/tasks')}`,
    keys: [
      'health.title', 'health.panel.scope', 'health.metric.uptime', 'health.metric.queue',
      // THR-408 W2: this legacy fixture has raw `loops` but no `loop_health`,
      // so the late-loop block says lateness is unknown and lists the raw tick.
      'health.diagnostics.title', 'health.diag.loops.title', 'health.diag.loops.unknown', 'health.loops.column.lastDuration',
      'health.http.title', 'health.http.allRoutes', ['health.diag.http.window', { count: '1,024' }],
      'health.context.scope', 'health.work.cleanup', 'health.work.title',
      ['health.trends.title', { window: '@health.window.24h' }], ['health.trends.snapshots', { count: 3 }],
      'health.trends.inspect.titleNone', 'health.trends.def.title',
      ['health.uptime.hours', { hours: 3, minutes: 14 }], ['health.loops.interval', { value: 60 }],
    ],
    verbatim: ['work_hours_scheduler_loop', '/api/v1/orgs/{slug}/tasks'],
  },
  {
    id: 'dreams', route: 'dreams', path: `/orgs/${ORG}/dreams`,
    ready: () => `${bodyHas('DREAM-0012')} && ${bodyHas('DREAM-0009')}`,
    keys: [
      ['dreams.header.eyebrow', { count: 2 }], 'dreams.header.statement', ['dreams.feed.count', { count: 3 }],
      'dreams.status.completed', 'dreams.status.failed', 'dreams.quiet.title', 'dreams.thread.open', 'dreams.thread.none',
      'dreams.rail.overview', 'dreams.rail.candidates', 'dreams.rail.scheduleNote', ['dreams.count.reflections', { count: 3 }],
    ],
    verbatim: ['DREAM-0012', 'engineering_manager', 'Routine nightly reflection — «raw» summary.', 'Executor API returned 503', '2026-09-30'],
  },
  {
    id: 'dreamHistoryPublishedLinks-legacy', route: 'dreams (detail drawer)', path: `/orgs/${ORG}/dreams?legacyHistory=1`,
    ready: () => bodyHas('DREAM-0011'),
    prep: async (page, h) => {
      await h.clickSrc(page, DREAM_CARD('DREAM-0011'));
      await h.waitTrue(page, bodyHas('Legacy oak'), 'legacy history');
    },
    keys: [['dreams.candidate.published', { agent: 'product_lead' }]],
    verbatim: ['Legacy oak', 'Legacy search', 'Legacy stats'],
    checks: locale => [
      ['exact legacy link', `[...document.querySelectorAll('[role="dialog"] a[href*="/kb/"]')].map(a => a.pathname)`, [`/orgs/${ORG}/kb/oak%250A`]],
      ...['search', 'stats'].map(slug => [`${slug} stays localized published history without a link`,
        `(() => {
          const card = [...document.querySelectorAll('[role="dialog"] h4')].find(h => h.textContent === 'Legacy ${slug}')?.parentElement;
          return card?.textContent.includes(${JSON.stringify(tr(locale, 'dreams.candidate.published', { agent: 'product_lead' }))}) && !card.querySelector('a');
        })()`, true]),
    ],
  },
  {
    id: 'dreamHistoryPublishedLinks', route: 'dreams (detail drawer)', path: `/orgs/${ORG}/dreams`,
    ready: () => `${bodyHas('DREAM-0011')}`,
    prep: async (page, h) => {
      await h.clickSrc(page, DREAM_CARD('DREAM-0011'));
      await h.waitTrue(page, bodyHas('Spanish after-hours routing'), 'drawer content');
    },
    keys: [
      ['dreams.candidate.historical', { agent: 'product_lead' }], ['dreams.candidate.rejected', { agent: 'product_lead' }],
      ['dreams.candidate.open', { slug: 'oak-2' }], ['dreams.count.candidates', { count: 3 }], 'dreams.rail.candidates',
    ],
    checks: () => [
      ['only published entry linked', `[...document.querySelectorAll('[role="dialog"] a[href*="/kb/"]')].map(a => a.pathname)`, [`/orgs/${ORG}/kb/oak-2`]],
      ['no decisions', `![...document.querySelectorAll('[role="dialog"] button')].some(n => /Accept|Dismiss|接受|忽略/.test(n.textContent))`, true],
    ],
    verbatim: ['product_lead · 2026-09-30', 'Spanish after-hours routing', 'spanish-after-hours', 'Seen three times this week.'],
  },
  {
    id: 'todos', route: 'todos', path: `/orgs/${ORG}/todos`,
    ready: () => `${bodyHas('SCHEDULE-042')} && ${bodyHas('SCHEDULE-120')} && ${bodyHas('SCHEDULE-071')}`,
    keys: [
      'todos.list.eyebrow', 'todos.list.title', 'todos.list.subtitle', 'todos.list.trustLine',
      'todos.filter.all', 'todos.group.active', 'todos.group.paused', 'todos.group.needsAttention', 'todos.group.history',
      'todos.filter.allAgents', ['todos.list.summaryActive', { count: 2, n: '2' }], ['todos.list.summaryAttention', { count: 1, n: '1' }],
      'todos.status.armed', 'todos.status.failed', 'todos.row.nextFire', ['todos.row.runs', { count: 3, n: '3' }],
      ['todos.schedule.every', { day: '@todos.weekdayShort.sat', time: '09:00' }],
      ['todos.schedule.wasEvery', { day: '@todos.weekdayShort.fri', time: '17:00' }],
      ['todos.recurrence.endsAfter', { count: '6' }],
    ],
    verbatim: ['SCHEDULE-042', 'investment_advisor', 'portfolio_agent', 'Send the weekly market update — «raw» brief', 'Asia/Shanghai'],
    contained: () => cardsContain(`a[href^="/orgs/${ORG}/todos/"]`),
  },
  {
    id: 'todo-detail', route: 'todos/:scheduleId', path: `/orgs/${ORG}/todos/SCHEDULE-042`,
    ready: () => `${bodyHas('Every Saturday, send me the weekly market update.')}`,
    keys: [
      'todos.list.title', 'todos.action.pause', 'todos.action.edit', 'todos.action.cancel', 'todos.row.nextFire',
      'todos.detail.recurrence', 'todos.kind.weekly', 'todos.detail.schedule', 'todos.detail.timezone', 'todos.detail.review',
      'todos.detail.normalized', 'todos.detail.original', 'todos.detail.activity', 'todos.detail.runs', 'todos.detail.lastFired',
      'todos.detail.viewActivity', 'todos.detail.recordDetails', 'todos.detail.created', 'todos.detail.updated',
      'todos.detail.team', 'todos.detail.scheduleId',
      ['todos.schedule.every', { day: '@todos.weekdayShort.sat', time: '09:00' }],
    ],
    verbatim: ['SCHEDULE-042', 'investment_advisor', 'engineering', 'Asia/Shanghai', 'TASK-8899', 'task_id=SCHEDULE-042',
      'Every Saturday, send me the weekly market update.', 'Send the weekly market update — «raw» brief'],
  },
  {
    id: 'todo-detail-recurring', route: 'todos/:scheduleId (recurring)', path: `/orgs/${ORG}/todos/SCHEDULE-120`,
    ready: () => `${bodyHas('Review the portfolio on the second Monday every other month.')}`,
    keys: [
      'todos.kind.recurring',
      ['todos.recurrence.endsAfter', { count: '6' }],
    ],
    verbatim: ['SCHEDULE-120', 'portfolio_agent', 'Asia/Shanghai'],
  },
  {
    id: 'work-hours', route: 'work-hours', path: `/orgs/${ORG}/work-hours`,
    ready: () => `${bodyHas('support_bot')} && ${bodyHas('America/Los_Angeles')}`,
    keys: [
      'workHours.header.eyebrow', 'workHours.header.title', 'workHours.header.wakeHistory', 'workHours.tabs.overview',
      'workHours.tabs.wakes', 'workHours.statusBar.label', 'workHours.statusBar.on', 'workHours.manageOperatingControl',
      'workHours.editOrgDefault', 'workHours.editTeamPlaceholder', 'workHours.roster.cadence', 'workHours.roster.eligibility',
      'workHours.eligibility.eligible', 'workHours.eligibility.excluded', 'workHours.onDot.on', 'workHours.onDot.off',
      ['workHours.cadence.every', { interval: '30m' }],
    ],
    verbatim: ['dev_agent', 'support_bot', 'windowed', '09:00–19:00 mon,tue,wed,thu,fri America/Los_Angeles'],
  },
  {
    id: 'work-hours-agent', route: 'work-hours/:agent', path: `/orgs/${ORG}/work-hours/dev_agent`,
    ready: () => `${bodyHas('Review open PRs')} && ${bodyHas('window.timezone')}`,
    keys: [
      'workHours.detail.backToWorkHours', 'workHours.detail.provenanceHeading', ['workHours.editTeam', { team: 'eng' }],
      'workHours.detail.editAgent', 'workHours.detail.col.leaf', 'workHours.detail.col.effective', 'workHours.provenance.org',
      'workHours.provenance.agent', ['workHours.provenance.teamNamed', { team: 'eng' }], 'workHours.detail.nextWakes',
      ['workHours.detail.dispatches', { tasks: 'Review open PRs; Triage bugs' }], 'workHours.detail.routineHeading',
      'workHours.detail.routineReadOnly', 'workHours.detail.routineInfo',
    ],
    verbatim: ['dev_agent', 'window.timezone', '▶ 30m', '▶ America/Los_Angeles', '(America/Los_Angeles)', 'Review open PRs', 'Triage bugs', '## Routine Tasks'],
  },
  {
    id: 'work-hours-wakes', route: 'work-hours?view=wakes', path: `/orgs/${ORG}/work-hours?view=wakes`,
    ready: () => `${bodyHas('Executor exited 137')} && ${bodyHas('weird_state')}`,
    keys: [
      'workHours.wakes.eyebrow', 'workHours.wakes.title', 'workHours.wakes.description', 'workHours.wakes.viewOnly',
      'workHours.wakes.status.completed', 'workHours.wakes.status.failed', ['workHours.wakes.cardCount', { count: 2 }],
      ['workHours.wakes.cardCount', { count: 1 }], ['workHours.wakes.routines', { count: 2 }],
    ],
    // The eyebrow "{n} wakes across {n} agents" is split by <span> nodes; textContent still matches:
    // en "3 wakes across 2 agents", zh-CN "3 次唤醒，涉及 2 个智能体" (add as a bodyHas literal per locale if desired).
    verbatim: ['dev_agent', 'qa_engineer', 'weird_state', 'Reviewed 3 PRs — «raw» summary.', 'Executor exited 137', 'TASK-77', '2026-09-30', '09:00'],
  },
  {
    id: 'audit', route: 'audit', path: `/orgs/${ORG}/audit`,
    ready: () => `${bodyHas('TASK-410')} && ${bodyHas('code_reviewer')}`,
    keys: [
      'audit.page.eyebrow', 'audit.page.title', 'audit.page.export',
      'audit.since.24h', 'audit.since.7d', 'audit.since.all',
      'audit.rail.title', 'audit.class.dispatch', 'audit.class.completed', 'audit.class.merge',
      'audit.class.escalation', 'audit.class.failure',
      'audit.clean.title', ['audit.clean.body', { count: 4 }],
      'audit.day.today', 'audit.timeline.fromDream', 'audit.timeline.end',
      ['audit.n.completion_report', { agent: 'dev_agent', target: 'TASK-1' }],
      ['audit.n.review_verdict', { agent: 'code_reviewer', target: 'TASK-2' }],
      ['audit.n.thread_dispatch.to', { agent: 'engineering_manager', task: 'TASK-410', who: 'qa_engineer' }],
      ['audit.n.session_end', { agent: '@audit.n.subject.system', target: 'TASK-9' }],
      ['audit.detail.confidence', { value: 90 }],
      ['audit.detail.team', { team: 'engineering' }],
      ['audit.detail.minutesSeconds', { m: 1, s: 20 }],
    ],
    verbatim: ['dev_agent', 'code_reviewer', 'engineering_manager', 'qa_engineer', 'TASK-1', 'TASK-410', 'APPROVE', 'completed · '],
  },
  {
    id: 'agents', route: 'agents', path: `/orgs/${ORG}/agents`,
    ready: () => `${bodyHas('support_bot')} && ${bodyHas('dev_agent')}`,
    keys: ['agents.page.title', 'agents.page.meta', 'agents.page.createAgent', 'agents.tab.active', 'agents.tab.pending'],
    verbatim: ['dev_agent', 'support_bot', 'lead', 'worker', 'manager'],
    checks: () => [['roster roles are exact daemon bytes', `(() => {
      const roster = document.querySelectorAll('aside')[1];
      return [...roster.querySelectorAll('li > button')].map((button) => [
        button.querySelector('.font-display').textContent,
        [...button.querySelectorAll('div')].find((node) => node.classList.contains('mt-0.5') && node.classList.contains('text-xs')).textContent,
      ]);
    })()`, ROSTER.map((agent) => [agent.name, agent.role])]],
    contained: () => cardsContain('li > button > *'),
  },
  {
    id: 'agent-detail', route: 'agents/:agent_name', path: `/orgs/${ORG}/agents/lead`,
    ready: (locale) => `${bodyHas(tr(locale, 'agents.policy.entryTitle'))}`,
    keys: [
      'agents.page.title', 'agents.field.description', 'agents.field.systemPrompt', 'agents.executor.label', 'agents.detail.model',
      'agents.detail.repos', 'agents.detail.learnings', 'agents.detail.recentTasks',
      'agents.policy.entryTitle', ['agents.policy.entryMeta', { team: 'eng', name: 'lead' }], 'agents.policy.open',
    ],
    verbatim: ['lead', 'support_bot', 'eng', 'manager', 'worker'],
    checks: (_locale, width) => [['main min-height and body direction match breakpoint', `(() => {
      const roster = document.querySelectorAll('aside')[1];
      const body = roster.parentElement;
      const main = body.querySelector(':scope > main');
      return { minHeight: getComputedStyle(main).minHeight, direction: getComputedStyle(body).flexDirection };
    })()`, { minHeight: width < 768 ? '0px' : 'auto', direction: width < 768 ? 'column' : 'row' }]],
    contained: () => cardsContain(BORDERED_CARD_CHILD),
  },
  {
    id: 'agent-policy', route: 'agents/:agent_name/team-escalation-policy', path: `/orgs/${ORG}/agents/lead/team-escalation-policy`,
    ready: (locale) => `${bodyHas(tr(locale, 'agents.policy.history.empty'))}`,
    keys: [
      // Agent/team identifiers stay byte-verbatim; the freeform policy title is separate.
      'agents.policy.title', ['agents.policy.backTo', { name: 'lead' }], 'agents.policy.teamOwned', ['agents.policy.ownedBy', { team: 'eng' }],
      'agents.policy.whatTo', 'agents.policy.whatNot', 'agents.policy.save', 'agents.policy.history.title', 'agents.policy.history.empty',
    ],
    verbatim: ['Eng «raw» policy title', 'team-eng-dual-text', `APV2-${'d'.repeat(64)}`, `APS-${'b'.repeat(64)}`],
    contained: () => cardsContain(BORDERED_CARD_CHILD),
  },
  {
    id: 'skills', route: 'skills', path: `/orgs/${ORG}/skills`,
    ready: () => `${bodyHas('PDF Tools «raw»')}`,
    keys: ['skills.catalog.heading', 'skills.catalog.runtimeValidation', 'skills.addCustom', 'skills.card.assigned', 'skills.card.effective'],
    verbatim: ['PDF Tools «raw»', 'Read and fill «raw» PDF forms.', '1.4.2'],
    contained: () => cardsContain(BORDERED_CARD_CHILD),
  },
  {
    id: 'skill-detail', route: 'skills/:skillId', path: `/orgs/${ORG}/skills/pdf-tools`,
    ready: () => `${bodyHas('Full «raw» description of PDF tools.')}`,
    keys: ['skills.detail.back', 'skills.detail.whenToUse', 'skills.detail.whereEffective', 'skills.detail.perAgent', 'skills.catalog.source'],
    verbatim: ['PDF Tools «raw»', 'When a «raw» PDF arrives.', 'dev_agent', '1.4.2'],
    contained: () => cardsContain(BORDERED_CARD_CHILD),
  },
  {
    id: 'skills-validation', route: 'skills/validation', path: `/orgs/${ORG}/skills/validation`,
    ready: () => `${bodyHas('Missing «raw» frontmatter field')}`,
    keys: ['skills.validation.description', 'skills.validation.filters'],
    verbatim: ['Missing «raw» frontmatter field', 'pdf-tools', 'dev_agent', '1.4.2'],
    contained: () => cardsContain('article[data-event-id] > *'),
  },
  {
    id: 'skills-custom', route: 'skills/custom', path: `/orgs/${ORG}/skills/custom`,
    ready: () => `${bodyHas('Release Notes «raw»')}`,
    keys: ['skills.customList.title', 'skills.addCustom', 'skills.view.current'],
    verbatim: ['Release Notes «raw»', 'Draft «raw» release notes.', 'v3'],
    contained: () => cardsContain('article[data-source="custom"] > *'),
  },
  {
    id: 'skills-custom-new', route: 'skills/custom/new', path: `/orgs/${ORG}/skills/custom/new`,
    ready: (locale) => `${bodyHas(tr(locale, 'skills.create.title'))}`,
    keys: ['skills.create.title', 'skills.create.name', 'skills.create.slug', 'skills.create.descriptionLabel', 'skills.backToCustom'],
    verbatim: [],
    contained: () => cardsContain(BORDERED_CARD_CHILD),
  },
  {
    id: 'skills-custom-detail', route: 'skills/custom/:skillId', path: `/orgs/${ORG}/skills/custom/CS-1`,
    ready: (locale) => `${bodyHas(tr(locale, 'skills.customDetail.versions'))}`,
    keys: ['skills.backToCustom', 'skills.customDetail.metadata', 'skills.customDetail.versions', 'skills.customDetail.eligibility', 'skills.customDetail.currentGuidance', 'skills.customDetail.references', 'skills.customDetail.referenceAuthoring', 'skills.customDetail.retire'],
    verbatim: ['release-notes', 'references/checklist.md', 'references/notes.txt', '# Review checklist', 'Review context'],
    prep: async (page, h) => { await h.evaluate(page, `(() => { const section = document.getElementById('reference-files-heading').closest('section'); for (const detail of section.querySelectorAll('details')) detail.open = true; section.scrollIntoView(); return true; })()`); },
    checks: (locale) => [
      ['reference byte size', bodyHas(tr(locale, 'skills.customDetail.referenceBytes', { size: 32 })), true],
      ['reference contents expanded', `document.querySelectorAll('[aria-labelledby="reference-files-heading"] details[open]').length`, 2],
    ],
    contained: () => cardsContain(BORDERED_CARD_CHILD),
  },
];

/**
 * Case S rows (surfaces with an input or dialog). `open` drives to the
 * surface; `container`/`control` are DOM expressions; `copy(locale)` lists
 * catalog strings that must be visible after each switch; `draft` (optional)
 * is typed into the control first.
 */
const SWITCH_ROUTES = [
  ...[1440, 390].map((width) => ({
    id: `skills-reference-draft-${width}`, width, height: width === 390 ? 844 : 900, path: `/orgs/${ORG}/skills/custom/CS-1`,
    open: async (page, h) => { await h.waitTrue(page, `Boolean(document.querySelector('textarea'))`, 'version editor'); },
    control: `document.querySelector('textarea')`,
    container: `(CONTROL || { closest: () => null }).closest('section')`,
    draft: 'Unsent guidance draft',
    copy: (locale) => [tr(locale, 'skills.customDetail.references'), tr(locale, 'skills.customDetail.referenceAuthoring')],
    checks: () => [['selection preserved', `(() => { const e = document.querySelector('textarea'); return [e.selectionStart, e.selectionEnd]; })()`, [21, 21]]],
    shot: `zh-skills-reference-draft-switch-${width}`,
  })),
  {
    id: 'usage-cohort-compare', path: `/orgs/${ORG}/usage`,
    open: async (page, h) => { await chooseUsage(page, h); await h.clickSrc(page, `document.querySelector('[role="switch"]')`); await h.waitTrue(page, bodyHas('−0.4%'), 'comparison response'); await h.evaluate(page, `window.__usageCompare = document.querySelector('[role="switch"]'); window.__usageTable = document.querySelectorAll('section table')[1]; true`); },
    control: USAGE_BUTTON('Raw_Model'), container: `CONTROL.closest('section')`,
    copy: locale => [tr(locale, 'usage.efficiencyLoaded', { executor: 'Raw_CLI', model: 'Raw_Model' }), tr(locale, 'usage.unpinned'), tr(locale, 'usage.noChange'), tr(locale, 'usage.withheldReply').trim(), locale === 'en' ? '12.0K' : '1.2万', locale === 'en' ? 'Sep 29, 14:03' : '9月29日 14:03'],
    checks: () => [['Compare, cohort, table and route kept', `window.__usageCompare === document.querySelector('[role="switch"]') && window.__usageCompare.getAttribute('aria-checked') === 'true' && window.__w4aCtl.deref().getAttribute('aria-pressed') === 'true' && window.__usageTable === document.querySelectorAll('section table')[1] && location.pathname === '/orgs/${ORG}/usage'`, true], ['exact token tooltip kept', `window.__usageTable.querySelector('[title="12,000"]') !== null`, true]],
    // Normal action after both measured switches: change the model and observe its real request.
    after: async (page, h) => { await h.clickSrc(page, USAGE_BUTTON('Other_Model')); await h.waitTrue(page, `${USAGE_BUTTON('Other_Model')}.getAttribute('aria-pressed') === 'true'`, 'normal action'); },
    shot: 'zh-usage-cohort-compare-switch-1440',
  },
  {
    id: 'kb-retired-link', path: `/orgs/${ORG}/kb/old-rule`,
    open: async (page, h) => h.waitTrue(page, bodyHas(tr('en', 'kb.retired')), 'retired KB entry'),
    control: `document.querySelector('[role="dialog"] a[href$="/kb/oak-2"]')`,
    container: `CONTROL.closest('[role="dialog"]')`,
    copy: locale => [tr(locale, 'kb.retired'), tr(locale, 'kb.survivor', { slug: 'oak-2' })],
    shot: 'zh-kb-retired-switch-1440',
  },
  {
    id: 'dream-published-link', path: `/orgs/${ORG}/dreams`,
    open: async (page, h) => {
      await h.waitTrue(page, bodyHas('DREAM-0011'), 'feed');
      await h.clickSrc(page, DREAM_CARD('DREAM-0011'));
      await h.waitTrue(page, bodyHas('Spanish after-hours routing'), 'drawer content');
    },
    control: `document.querySelector('[role="dialog"] a[href$="/kb/oak-2"]')`,
    container: `CONTROL.closest('[role="dialog"]')`,
    copy: locale => [tr(locale, 'dreams.candidate.open', { slug: 'oak-2' }), tr(locale, 'dreams.rail.candidates')],
    shot: 'zh-dream-drawer-switch-1440',
  },
  ...(composeEnabled ? [1440, 390].map(width => ({
    id: `kb-compose-draft-${width}`, width, height: width === 390 ? 844 : 900, path: `/orgs/${ORG}/kb`,
    open: async (page, h) => {
      await h.waitTrue(page, bodyHas(W4D_KB.title), 'kb ready');
      await h.clickSrc(page, `[...document.querySelectorAll('button')].find(n => n.textContent === ${JSON.stringify(tr('en', 'kb.composeButton'))})`);
    },
    control: `document.querySelector('[role="dialog"] textarea')`, container: `CONTROL.closest('[role="dialog"]')`,
    draft: 'Unsent knowledge',
    checks: () => [['selection kept', `[document.activeElement.selectionStart, document.activeElement.selectionEnd]`, [2, 6]]],
    copy: locale => [tr(locale, 'kb.composeDialogTitle')], shot: `zh-compose-${width}`,
  })) : []),
  {
    // Recurring Edit dialog: the "Repeat every" number input. `open` clears it via the
    // React-compatible native setter so the typed draft equals the control value exactly.
    id: 'todo-edit-dialog', path: `/orgs/${ORG}/todos/SCHEDULE-120`,
    open: async (page, h) => {
      await h.waitTrue(page, bodyHas('Review the portfolio on the second Monday every other month.'), 'detail');
      const EDIT = `[...document.querySelectorAll('button')].find((b) => b.textContent.trim() === ${JSON.stringify(tr('en', 'todos.action.edit'))})`;
      await h.clickSrc(page, EDIT);
      await h.waitTrue(page, `Boolean(document.getElementById('edit-recurrence-interval'))`, 'edit dialog');
      await h.evaluate(page, `(() => {
        const i = document.getElementById('edit-recurrence-interval');
        Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(i, '');
        i.dispatchEvent(new Event('input', { bubbles: true }));
        return true;
      })()`);
    },
    control: `document.getElementById('edit-recurrence-interval')`,
    container: `(CONTROL || { closest: () => null }).closest('[role="dialog"]')`,
    draft: '3',
    copy: (locale) => [
      tr(locale, 'todos.edit.title'), tr(locale, 'todos.edit.repeatEvery'), tr(locale, 'todos.edit.monthlyPattern'),
      tr(locale, 'todos.edit.namedWeekday'), tr(locale, 'todos.edit.save'), tr(locale, 'todos.edit.rephase'),
    ],
    shot: 'zh-todo-edit-switch-1440',
  },
  {
    // TierEditorDialog (team tier, empty interval so the typed draft equals the value).
    id: 'work-hours-tier-editor', path: `/orgs/${ORG}/work-hours/dev_agent`,
    open: async (page, h) => {
      await h.waitTrue(page, bodyHas('window.timezone'), 'detail table');
      await h.clickSrc(page, `[...document.querySelectorAll('button')].find((b) => b.textContent === ${JSON.stringify(tr('en', 'workHours.editTeam', { team: 'eng' }))})`);
      await h.waitTrue(page, `Boolean(document.querySelector('[role="dialog"] input[placeholder="2h"]'))`, 'tier dialog');
    },
    control: `document.querySelector('[role="dialog"] input[placeholder="2h"]')`,
    container: `(CONTROL || { closest: () => null }).closest('[role="dialog"]')`,
    draft: '5h',
    copy: (locale) => [
      tr(locale, 'workHours.editTeam', { team: 'eng' }),
      tr(locale, 'workHours.tier.description', { tier: tr(locale, 'workHours.tier.kind.team') }),
      tr(locale, 'workHours.tier.inheritedGhost', { value: '09:00', source: tr(locale, 'workHours.provenance.org') }),
      tr(locale, 'workHours.dialog.reviewImpact'),
    ],
    shot: 'zh-work-hours-tier-editor-switch-1440',
  },
  {
    // Shared EligibilityEditorDialog, mounted by Settings > Organization. Draft = a toggled
    // include chip (no text input), so no `draft`; the toggled state is checked via copy
    // (the live result line counts the toggled agent).
    id: 'eligibility-editor', path: `/orgs/${ORG}/settings/organization#work-hours`,
    open: async (page, h) => {
      const editLabel = (l) => tr(l, 'settings.organization.operating.editEligibility');
      await h.waitTrue(page, `[...document.querySelectorAll('button')].some((b) => b.textContent === ${JSON.stringify(editLabel('en'))})`, 'org section');
      await h.clickSrc(page, `[...document.querySelectorAll('button')].find((b) => b.textContent === ${JSON.stringify(editLabel('en'))})`);
      const CHIP = `[...document.querySelectorAll('[role="dialog"] button[aria-pressed]')].find((b) => b.textContent === 'support_bot')`;
      await h.waitTrue(page, `Boolean(${CHIP})`, 'eligibility dialog chip');
      await sleep(400); // let the dialog open animation settle so the click lands on the chip
      // toggle support_bot OFF the exclude list (mode 'all' => only the exclude picker renders)
      await h.clickSrc(page, CHIP);
      await h.waitTrue(page, `${CHIP}.getAttribute('aria-pressed') === 'false'`, 'support_bot toggled');
    },
    control: `[...document.querySelectorAll('[role="dialog"] button[aria-pressed]')].find((b) => b.textContent === 'support_bot')`,
    container: `(CONTROL || { closest: () => null }).closest('[role="dialog"]')`,
    copy: (locale) => [
      tr(locale, 'workHours.eligibilityEditor.title'),
      tr(locale, 'workHours.eligibilityEditor.description'),
      tr(locale, 'workHours.eligibilityEditor.exclude'),
      // W4c added the `lead` manager to the shared roster: mode 'all' with support_bot
      // toggled off the exclude list makes EVERY roster agent eligible (was 2, now 3).
      tr(locale, 'workHours.eligibilityEditor.liveResult', { count: ROSTER.length, n: ROSTER.length }),
      tr(locale, 'workHours.dialog.reviewImpact'),
    ],
    shot: 'zh-eligibility-editor-switch-1440',
  },
  {
    // AddAgentDialog (Agents page "Create agent"): the agent-name input.
    id: 'add-agent-dialog', path: `/orgs/${ORG}/agents`,
    open: async (page, h) => {
      await h.waitTrue(page, bodyHas('support_bot'), 'agents roster');
      await h.clickSrc(page, `[...document.querySelectorAll('button')].find((b) => b.textContent.trim() === ${JSON.stringify(tr('en', 'agents.page.createAgent'))})`);
      await h.waitTrue(page, `Boolean(document.getElementById('agent-name'))`, 'add agent dialog');
      await sleep(400);
    },
    control: `document.getElementById('agent-name')`,
    container: `(CONTROL || { closest: () => null }).closest('[role="dialog"]')`,
    draft: 'new_bot',
    copy: (locale) => [tr(locale, 'agents.create.titleAgent'), tr(locale, 'agents.add.name'), tr(locale, 'agents.add.team'), tr(locale, 'agents.add.role'), tr(locale, 'agents.page.createAgent')],
    shot: 'zh-add-agent-dialog-switch-1440',
  },
  {
    // Team escalation policy draft: the "What to escalate" textarea, cleared via the
    // React-compatible native setter so the typed draft equals the control value exactly.
    id: 'agent-policy-draft', path: `/orgs/${ORG}/agents/lead/team-escalation-policy`,
    open: async (page, h) => {
      await h.waitTrue(page, `Boolean(document.querySelector('[data-testid="team-escalation-policy"] textarea'))`, 'policy editor');
      await h.evaluate(page, `(() => {
        const i = document.querySelector('[data-testid="team-escalation-policy"] textarea');
        Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set.call(i, '');
        i.dispatchEvent(new Event('input', { bubbles: true }));
        return true;
      })()`);
    },
    control: `document.querySelector('[data-testid="team-escalation-policy"] textarea')`,
    container: `(CONTROL || { closest: () => null }).closest('[data-testid="team-escalation-policy"]')`,
    draft: 'Escalate draft «raw» change.',
    copy: (locale) => [tr(locale, 'agents.policy.title'), tr(locale, 'agents.policy.whatTo'), tr(locale, 'agents.policy.whatNot'), tr(locale, 'agents.policy.save')],
    shot: 'zh-agent-policy-draft-switch-1440',
  },
];

const selectedSlice = arg('slice', 'all');
if (!['kb-publication', 'all', 'skill-references', 'kb', 'usage', 'usage-fallback', 'settings-navigation', 'work-hours-reachability', 'locale-activation', 'agents-safeguard', 'header-language', 'assistant-retirement', 'feature-flags', 'workflow-setup', 'task-attr-list', 'task-attr-definitions', 'agents-create', 'host-cleanup', 'health-trends'].includes(selectedSlice)) throw new Error('unknown --slice');
const expectProfile = arg('expect-profile');
const buildLog = arg('build-log') && resolve(arg('build-log'));
if (selectedSlice === 'feature-flags' && (!['production', 'local', 'local-wh-off'].includes(expectProfile) || !buildLog || !existsSync(buildLog))) {
  console.error('--slice feature-flags requires --expect-profile production|local|local-wh-off and an existing --build-log <file>');
  process.exit(2);
}
const ffFixture = createFeatureFlagsFixture(WH_SETTINGS, ORG);
const talFixture = createTaskAttrListFixture(ORG);
const tadFixture = createTaskAttributeDefinitionFixture(ORG);
const acFixture = createAgentsCreateFixture(ORG);
const held = {};
const htFixture = createHealthTrendsFixture();
const wfFixture = selectedSlice === 'workflow-setup'
  ? createWorkflowSetupFixture(JSON.parse(readFileSync(arg('workflow-fixture'), 'utf8')), W4C_LEAD, ORG) : null;
// F1 repair: reuse the real populated and switch cases with only malformed
// response metadata. Keep the independent raw-string oracle out of formatters.
const emptyZoneChecks = () => [['both Usage sections retain raw Data-through and Generated timestamps', `(() => { const sections = [...document.querySelectorAll('section[aria-labelledby^="usage-"]')]; return sections.length === 2 && sections.every(s => s.textContent.split('2026-09-29T06:03:00Z').length - 1 === 2); })()`, true]];
const populatedUsage = VIEW_ROUTES.find(row => row.id === 'usage-populated');
const switchUsage = SWITCH_ROUTES.find(row => row.id === 'usage-cohort-compare');
const EMPTY_ZONE_VIEW = {
  ...populatedUsage, id: 'usage-empty-zone', path: `/orgs/${ORG}/usage?usageFixture=empty-zone`,
  verbatim: populatedUsage.verbatim.filter(value => value !== 'Asia/Shanghai').concat('2026-09-29T06:03:00Z'),
  checks: (locale, width) => [...populatedUsage.checks(locale, width), ...emptyZoneChecks()],
};
const EMPTY_ZONE_SWITCH = {
  ...switchUsage, id: 'usage-empty-zone-switch', path: EMPTY_ZONE_VIEW.path,
  copy: locale => switchUsage.copy(locale).map(value => value === (locale === 'en' ? 'Sep 29, 14:03' : '9月29日 14:03') ? '2026-09-29T06:03:00Z' : value),
  checks: locale => [...switchUsage.checks(locale), ...emptyZoneChecks()],
  shot: 'zh-usage-empty-zone-switch-1440',
};
const ACTIVE_VIEWS = selectedSlice === 'kb-publication'
  ? VIEW_ROUTES.filter(r => /^(retiredKnowledgeLink|knowledgeWithoutQueue|dreamHistoryPublishedLinks|kbScopeFilters|kb-|dreams)/.test(r.id)) : ['settings-navigation', 'work-hours-reachability', 'locale-activation', 'header-language', 'assistant-retirement', 'feature-flags', 'workflow-setup', 'task-attr-list', 'task-attr-definitions', 'agents-create', 'host-cleanup', 'health-trends'].includes(selectedSlice) ? [] : selectedSlice === 'usage-fallback' ? [EMPTY_ZONE_VIEW] : selectedSlice === 'skill-references' ? VIEW_ROUTES.filter(row => row.id === 'skills-custom-detail') : selectedSlice === 'all' ? VIEW_ROUTES : VIEW_ROUTES.filter(row => selectedSlice === 'usage' ? row.id.startsWith('usage-') : row.id.startsWith('kb-') || row.id === 'knowledgeWithoutQueue');
const ACTIVE_SWITCHES = selectedSlice === 'kb-publication'
  ? SWITCH_ROUTES.filter(r => /^(kb-retired-link|dream-published-link|kb-compose-draft)/.test(r.id)) : ['settings-navigation', 'work-hours-reachability', 'locale-activation', 'header-language', 'assistant-retirement', 'feature-flags', 'workflow-setup', 'task-attr-list', 'task-attr-definitions', 'agents-create', 'host-cleanup', 'health-trends'].includes(selectedSlice) ? [] : selectedSlice === 'usage-fallback' ? [EMPTY_ZONE_SWITCH] : selectedSlice === 'skill-references' ? SWITCH_ROUTES.filter(row => row.id.startsWith('skills-reference-draft-')) : selectedSlice === 'all' ? SWITCH_ROUTES : SWITCH_ROUTES.filter(row => selectedSlice === 'usage' && row.id.startsWith('usage-'));

/** Resolve a VIEW_ROUTES key spec; a param value '@key' is itself translated. */
function expected(locale, spec) {
  const [key, params = {}] = Array.isArray(spec) ? spec : [spec];
  const resolved = Object.fromEntries(Object.entries(params).map(([k, v]) => [k, typeof v === 'string' && v.startsWith('@') ? tr(locale, v.slice(1)) : v]));
  return { key, text: tr(locale, key, resolved) };
}

async function main() {
  if (!dist || !existsSync(join(dist, 'index.html'))) throw new Error('missing --dist <dir> (ordinary build)');
  mkdirSync(outDir, { recursive: true });
  const cases = [];
  const screenshots = [];
  let current = null;
  const beginCase = (id, title) => { current = { id, title, checks: [], pass: false }; cases.push(current); console.log(`\n=== ${id}: ${title}`); };
  const endCase = () => { current.pass = current.checks.length > 0 && current.checks.every((c) => c.ok); console.log(`--- ${current.id} ${current.pass ? 'PASS' : 'FAIL'}`); };
  function check(name, actual, expectedValue) {
    const ok = JSON.stringify(actual) === JSON.stringify(expectedValue);
    current.checks.push({ name, actual, expected: expectedValue, ok });
    console.log(`${ok ? 'PASS' : 'FAIL'} ${name}${ok ? '' : ` — actual=${JSON.stringify(actual)} expected=${JSON.stringify(expectedValue)}`}`);
  }

  const joined = distJs(dist).map((f) => readFileSync(f, 'utf8')).join('\n');
  const bundleKeys = [...new Set(ACTIVE_VIEWS.flatMap((row) => row.keys.map((spec) => (Array.isArray(spec) ? spec[0] : spec))))];
  // Template text before the first placeholder is what a minifier keeps verbatim.
  const literal = (key) => { const v = CATALOG['zh-CN'][key]; return (typeof v === 'string' ? v : v.other).split('{')[0].trim(); };
  const fingerprint = {
    indexHtmlSha256: sha256(readFileSync(join(dist, 'index.html'))),
    zhCatalogLiterals: Object.fromEntries(bundleKeys.map((key) => [key, literal(key) === '' || joined.includes(JSON.stringify(literal(key)).slice(1, -1)) || joined.includes(literal(key))])),
  };
  const { server, url: base } = await startServer(dist);
  // Unique, private and short for Chrome's singleton socket. Never remove
  // a pre-existing profile that may belong to another evidence run.
  const userDataDir = mkdtempSync(join(process.env.TMPDIR || "/tmp", `w4a-${process.pid}-`));
  let chrome;
  let cdp;
  let chromeVersion = null;
  const browserObservations = { console: [], exceptions: [], failedRequests: [], responses: [] };
  try {
    // Keep singleton paths short while allocating
    // anonymous font mappings on an available task-owned temp filesystem.
    chrome = spawn(chromeBin, [
      '--headless=new', '--lang=zh-CN', '--remote-debugging-port=0', `--user-data-dir=${userDataDir}`,
      '--no-sandbox', '--no-first-run', '--no-default-browser-check', '--disable-gpu', '--disable-dev-shm-usage',
      '--disable-extensions', '--disable-background-networking', '--hide-scrollbars', '--disable-crash-reporter',
      '--disable-background-timer-throttling', '--disable-renderer-backgrounding', 'about:blank',
    ], { stdio: ['ignore', 'ignore', 'ignore'], env: { ...process.env, TMPDIR: arg('chrome-temp', userDataDir) } });
    const devtools = await waitForDevTools(userDataDir);
    chromeVersion = (await (await fetch(`http://127.0.0.1:${devtools.port}/json/version`)).json()).Browser;
    cdp = new CDP(`ws://127.0.0.1:${devtools.port}${devtools.path}`);
    await cdp.ready;
    if (['workflow-setup', 'kb-publication', 'kb', 'all'].includes(selectedSlice)) {
      const urls = new Map();
      cdp.handlers.set('Network.requestWillBeSent', [message => urls.set(message.params.requestId, message.params.request.url)]);
      for (const [event, key, fields] of [
        ['Runtime.consoleAPICalled', 'console', p => ({ type: p.type, args: p.args.map(a => a.value ?? a.description) })],
        ['Runtime.exceptionThrown', 'exceptions', p => ({ text: p.exceptionDetails.text, description: p.exceptionDetails.exception?.description })],
        ['Network.loadingFailed', 'failedRequests', p => ({ url: urls.get(p.requestId), error: p.errorText, canceled: p.canceled, blocked: p.blockedReason })],
        ['Network.responseReceived', 'responses', p => ({ url: p.response.url, status: p.response.status, mimeType: p.response.mimeType })],
      ]) {
        cdp.handlers.set(event, [message => browserObservations[key].push({ sessionId: message.sessionId, ...fields(message.params) })]);
      }
    }

    async function openPage(url, { init = '', width = 1440, height = 900, background = false } = {}) {
      const { targetId } = await cdp.send('Target.createTarget', { url: 'about:blank', background });
      const { sessionId } = await cdp.send('Target.attachToTarget', { targetId, flatten: true });
      for (const domain of ['Page', 'Runtime', 'Network']) await cdp.send(`${domain}.enable`, {}, sessionId);
      // Offline isolation: every non-loopback request (the external webfont
      // CSS/woff2) is refused, so a hung third-party fetch can never stall the
      // load event. Fonts fall back to local faces; recorded in the receipt.
      await cdp.send('Network.setBlockedURLs', { urls: EXTERNAL_BLOCK }, sessionId);
      await cdp.send('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: 1, mobile: false }, sessionId);
      let initializationScript;
      if (init) initializationScript = (await cdp.send('Page.addScriptToEvaluateOnNewDocument', { source: init }, sessionId)).identifier;
      const loaded = cdp.waitFor('Page.loadEventFired', { sessionId });
      await cdp.send('Page.navigate', { url }, sessionId);
      await loaded;
      return { targetId, sessionId, initializationScript };
    }
    const closePage = async (page) => { try { await cdp.send('Target.closeTarget', { targetId: page.targetId }); } catch { /* closed */ } };
    async function evaluate(page, expression) {
      const result = await cdp.send('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true }, page.sessionId);
      if (result.exceptionDetails) throw new Error(`evaluate failed: ${result.exceptionDetails.exception?.description || result.exceptionDetails.text}`);
      return result.result.value;
    }
    async function waitTrue(page, expression, label, timeout = 15000) {
      const deadline = Date.now() + timeout;
      while (Date.now() < deadline) {
        if ((await evaluate(page, expression).catch(() => false)) === true) return true;
        await sleep(100);
      }
      console.log(`  (timeout waiting for ${label})`);
      return false;
    }
    async function clickSrc(page, src) {
      await cdp.send('Page.bringToFront', {}, page.sessionId);
      const box = await evaluate(page, `(() => { const el = (${src}); if (!el) return null; el.scrollIntoView({ block: 'center' }); const r = el.getBoundingClientRect(); return { x: r.left + r.width / 2, y: r.top + r.height / 2 }; })()`);
      if (!box) throw new Error(`clickSrc: not found ${src.slice(0, 120)}`);
      for (const type of ['mouseMoved', 'mousePressed', 'mouseReleased']) {
        await cdp.send('Input.dispatchMouseEvent', { type, x: box.x, y: box.y, button: 'left', clickCount: 1 }, page.sessionId);
      }
    }
    async function capture(page, name, meta) {
      await cdp.send('Page.bringToFront', {}, page.sessionId);
      await sleep(250);
      const { data } = await cdp.send('Page.captureScreenshot', { format: 'png' }, page.sessionId);
      const buffer = Buffer.from(data, 'base64');
      writeFileSync(join(outDir, `${name}.png`), buffer);
      screenshots.push({ name, file: `${name}.png`, sha256: sha256(buffer), bytes: buffer.length, ...meta });
    }
    /**
     * Second same-origin tab writes the preference -> `storage` event in `page`.
     * The switch and its quiescence complete BEFORE `page` is brought back to
     * the front, so `localeEnd` (ledger length at that moment) splits the
     * ledger: [start, localeEnd) holds everything the locale switch caused;
     * [localeEnd, …) holds the tab-return traffic, which a page may legitimately
     * issue on its own (e.g. Health's approved THR-408 D3 refetch on return).
     */
    async function crossTabSwitch(page, locale, { background = false } = {}) {
      const other = await openPage(`${base}/__w4a_blank`, { background });
      await evaluate(other, `(() => { localStorage.setItem(${JSON.stringify(LOCALE_KEY)}, ${JSON.stringify(locale)}); return true; })()`);
      await waitTrue(page, langIs(locale), `storage-event switch to ${locale}`, 5000);
      await sleep(600); // quiescence: any switch-caused request lands in the ledger
      const localeEnd = LEDGER.length;
      await closePage(other);
      await cdp.send('Page.bringToFront', {}, page.sessionId);
      await waitTrue(page, langIs(locale), `storage-event switch to ${locale}`, 5000);
      await sleep(600); // quiescence: any tab-return request lands in the ledger
      return { localeEnd };
    }
    /** The same tab round trip WITHOUT a preference write: the page's own tab-return traffic. */
    async function tabReturnControl(page) {
      const other = await openPage(`${base}/__w4a_blank`);
      await sleep(600);
      const start = LEDGER.length;
      await closePage(other);
      await cdp.send('Page.bringToFront', {}, page.sessionId);
      await sleep(600);
      return LEDGER.slice(start);
    }
    const h = { clickSrc, waitTrue, evaluate };

    if (selectedSlice === 'agents-safeguard') {
      // Observe all HTTP methods and transport activity, including sockets whose
      // messages would not appear in the synthetic HTTP ledger.
      const transport = [];
      for (const name of ['webSocketCreated', 'webSocketClosed', 'webSocketFrameSent', 'webSocketFrameReceived', 'eventSourceMessageReceived']) {
        cdp.handlers.set(`Network.${name}`, [message => transport.push({ name, sessionId: message.sessionId, params: message.params })]);
      }
      const HTTP = [];
      cdp.handlers.set('Network.requestWillBeSent', [message => HTTP.push({ sessionId: message.sessionId, method: message.params.request.method, url: message.params.request.url, type: message.params.type })]);
      const EDIT = locale => `[...document.querySelectorAll('main button')].find(b => b.textContent.trim() === ${JSON.stringify(tr(locale, 'agents.prompt.edit'))})`;
      const TEXTAREA = `document.querySelector('main textarea')`;
      // Actual element/text bounds, clipping ancestors and hit testing after
      // scrolling the original control into view; screenshots remain human evidence.
      const reachable = expression => `(() => {
        const el = (${expression}); if (!el) return { found: false };
        el.scrollIntoView({ block: 'center', inline: 'nearest' });
        const r = el.getBoundingClientRect(), css = getComputedStyle(el);
        const clips = [];
        for (let p = el.parentElement; p; p = p.parentElement) {
          const s = getComputedStyle(p), b = p.getBoundingClientRect();
          if (/(hidden|clip|auto|scroll)/.test(s.overflowX) && (r.left < b.left - 1 || r.right > b.right + 1)) clips.push(p.tagName + ':x');
          if (/(hidden|clip|auto|scroll)/.test(s.overflowY) && (r.top < b.top - 1 || r.bottom > b.bottom + 1)) clips.push(p.tagName + ':y');
        }
        const hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
        const text = document.createRange(); text.selectNodeContents(el);
        const textBounds = el.matches('button') || (el.matches('a') && !el.querySelector('div,p'))
          ? [...text.getClientRects()].every(b => b.left >= r.left - 1 && b.right <= r.right + 1 && b.left >= 0 && b.right <= innerWidth + 1) : true;
        return { found: true, bounds: r.width > 0 && r.height > 0 && r.left >= 0 && r.right <= innerWidth + 1 && r.top >= 0 && r.bottom <= innerHeight + 1,
          clips, textBounds, readable: Number.parseFloat(css.fontSize) >= 10 && css.visibility === 'visible' && css.opacity !== '0' && css.color !== 'rgba(0, 0, 0, 0)',
          reachable: hit === el || el.contains(hit) };
      })()`;
      const reachExpected = { found: true, bounds: true, clips: [], textBounds: true, readable: true, reachable: true };
      // Human evidence for the recent-task labels/state messages themselves:
      // every occurrence of each target text (its innermost element in <main>)
      // is scrolled into view and captured, never the Edit control. Sequential
      // shots continue until every occurrence has been visible in one; the set
      // measured immediately before AND after each shot (no scroll between)
      // is recorded with the page target id, so DOM and image agree.
      const targetVisibility = texts => `(() => {
        const main = document.querySelector('main'), out = [];
        ${JSON.stringify(texts)}.forEach((t, ti) => [...main.querySelectorAll('*')]
          .filter(e => e.textContent.includes(t) && ![...e.children].some(c => c.textContent.includes(t)))
          .forEach((e, oi) => {
            const r = e.getBoundingClientRect(), css = getComputedStyle(e);
            let visible = r.width > 0 && r.height > 0 && r.left >= 0 && r.top >= 0 && r.right <= innerWidth + 1 && r.bottom <= innerHeight + 1
              && css.visibility === 'visible' && css.opacity !== '0';
            for (let p = e.parentElement; visible && p; p = p.parentElement) {
              const s = getComputedStyle(p), b = p.getBoundingClientRect();
              if (/(hidden|clip|auto|scroll)/.test(s.overflowX) && (r.left < b.left - 1 || r.right > b.right + 1)) visible = false;
              if (/(hidden|clip|auto|scroll)/.test(s.overflowY) && (r.top < b.top - 1 || r.bottom > b.bottom + 1)) visible = false;
            }
            const hit = visible && document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
            out.push({ key: ti + ':' + oi, text: t, visible: Boolean(hit) && (hit === e || e.contains(hit)) });
          }));
        return out;
      })()`;
      async function captureTargets(page, name, texts, meta) {
        const all = await evaluate(page, targetVisibility(texts));
        const pending = new Set(all.map(row => row.key));
        const missing = texts.filter((t, ti) => !all.some(row => row.key.startsWith(ti + ':')));
        const shots = [];
        while (pending.size && shots.length < all.length) {
          const [ti, oi] = [...pending][0].split(':').map(Number);
          await evaluate(page, `(() => { const t = ${JSON.stringify(texts)}[${ti}]; const e = [...document.querySelectorAll('main *')]
            .filter(e => e.textContent.includes(t) && ![...e.children].some(c => c.textContent.includes(t)))[${oi}]; e.scrollIntoView({ block: 'center', inline: 'nearest' }); return true; })()`);
          await sleep(150);
          const before = (await evaluate(page, targetVisibility(texts))).filter(row => row.visible).map(row => row.key);
          if (!before.some(key => pending.has(key))) break;
          const file = shots.length ? `${name}-${shots.length + 1}` : name;
          await capture(page, file, { ...meta, pageTarget: page.targetId, visibleTargets: before });
          const after = (await evaluate(page, targetVisibility(texts))).filter(row => row.visible).map(row => row.key);
          shots.push({ file, before, after });
          for (const key of before) pending.delete(key);
        }
        return { missing, uncaptured: [...pending], shotsStable: shots.every(s => JSON.stringify(s.before) === JSON.stringify(s.after)), shots: shots.length };
      }
      // Recent-task card header (shared TaskCard): the owned ID, status pill,
      // waiting qualifier and age must each read as ONE line (not a phrase
      // stacked glyph by glyph), and every header text line box must stay inside
      // its element, the card, the viewport and clipping ancestors on both axes.
      const headerLines = (id, owned) => `(() => {
        const owned = ${JSON.stringify(owned)};
        const link = document.querySelector('main a[href="/orgs/${ORG}/tasks/TASK-CASE-${id}"]');
        const header = link && link.firstElementChild, card = link && link.parentElement;
        if (!header) return { found: false, errors: [] };
        header.scrollIntoView({ block: 'center', inline: 'nearest' });
        const c = card.getBoundingClientRect(), errors = [], seen = [];
        const lineCount = el => { const range = document.createRange(); range.selectNodeContents(el);
          const boxes = [...range.getClientRects()].filter(b => b.width > 0).sort((x, y) => x.top - y.top);
          let lines = 0, bottom = -Infinity;
          for (const b of boxes) { if (b.top >= bottom - 1) { lines += 1; bottom = b.bottom; } else bottom = Math.max(bottom, b.bottom); }
          return { boxes, lines }; };
        for (const el of header.querySelectorAll('span:not([aria-hidden])')) {
          const r = el.getBoundingClientRect(), { boxes, lines } = lineCount(el), name = JSON.stringify(el.textContent);
          const out = b => b.left < c.left - 1 || b.right > c.right + 1 || b.top < c.top - 1 || b.bottom > c.bottom + 1 || b.left < 0 || b.top < 0 || b.right > innerWidth + 1 || b.bottom > innerHeight + 1;
          if (!r.width || !r.height || out(r)) errors.push(name + ' element outside card/viewport');
          if (boxes.some(b => out(b) || b.left < r.left - 1 || b.right > r.right + 1 || b.top < r.top - 1 || b.bottom > r.bottom + 1)) errors.push(name + ' text line box outside element/card/viewport');
          for (let p = el.parentElement; p; p = p.parentElement) {
            const s = getComputedStyle(p), b = p.getBoundingClientRect();
            if (/(hidden|clip|auto|scroll)/.test(s.overflowX) && (r.left < b.left - 1 || r.right > b.right + 1)) errors.push(name + ' x-clipped by ' + p.tagName);
            if (/(hidden|clip|auto|scroll)/.test(s.overflowY) && (r.top < b.top - 1 || r.bottom > b.bottom + 1)) errors.push(name + ' y-clipped by ' + p.tagName);
          }
          const label = owned.find(t => el.textContent.trim() === t);
          const pill = owned.some(t => t.startsWith('· ') && [...el.children].some(k => k.textContent.trim() === t));
          if (label || pill) { seen.push(label || 'status pill'); if (lines !== 1) errors.push(name + ' split across ' + lines + ' lines'); }
        }
        return { found: true, owned: new Set(seen).size, errors };
      })()`;
      const headerOwned = (locale, id) => [`TASK-CASE-${id}`, `· ${tr(locale, id === 'A' ? 'tasks.waiting.subtasks' : 'tasks.waiting.jobs')}`, tr(locale, 'tasks.age.minutes', { count: 5 })];
      const headerExpected = { found: true, owned: 4, errors: [] };
      if (arg('agents-case', 'all') !== 'switch') {
      beginCase('C9-V', 'C9 focused Agents populated/loading/empty/error en/zh-CN at 390/1440');
      for (const locale of ['en', 'zh-CN']) for (const [width, height] of [[390, 844], [1440, 900]]) {
        let comfortablePad = null;
        for (const state of ['populated', 'loading', 'empty', 'error']) {
          const page = await openPage(`${base}/orgs/${ORG}/agents/lead?agentsFixture=${state}`, { init: `${seedLocale(locale)}\n${CHINESE_NAVIGATOR}\nDate.now = () => ${now};`, width, height });
          if (!await waitTrue(page, `Boolean(${EDIT(locale)}) && !${EDIT(locale)}.disabled`, 'valid enabled Pane editor')) throw new Error('C9 fixture prerequisite: enabled editor absent');
          const stateCopy = state === 'populated' ? 'Raw task brief / 原文' : tr(locale, state === 'loading' ? 'agents.detail.loadingTasks' : 'agents.detail.noTasks');
          check(`C9 Agents ${state} ${locale} ${width} task state copy`, await waitTrue(page, bodyHas(stateCopy), 'recent task state'), true);
          check(`C9 Agents ${state} ${locale} ${width} html lang`, await evaluate(page, langIs(locale)), true);
          check(`C9 Agents ${state} ${locale} ${width} document bounds`, await evaluate(page, noOverflow), true);
          if (state === 'populated') {
            for (const text of [tr(locale, 'tasks.waiting.subtasks'), tr(locale, 'tasks.waiting.jobs'), tr(locale, 'tasks.age.minutes', { count: 5 }), tr(locale, 'tasks.row.supersedes', { id: 'TASK-CASE-P' }), tr(locale, 'tasks.row.supersededBy', { id: 'TASK-CASE-R' })]) {
              check(`C9 Agents ${locale} ${width} ${text}`, await evaluate(page, bodyHas(text)), true);
            }
            for (const id of ['A', 'B', 'P', 'R']) {
              const link = `document.querySelector('main a[href="/orgs/${ORG}/tasks/TASK-CASE-${id}"]')`;
              check(`C9 Agents ${locale} ${width} raw ${id} original link/control bounds`, await evaluate(page, reachable(link)), reachExpected);
              check(`C9 Agents ${locale} ${width} ${id} sibling lineage`, await evaluate(page, `Boolean(${link}) && !${link}.parentElement.closest('a')`), true);
            }
            comfortablePad = await evaluate(page, `Number.parseFloat(getComputedStyle(document.querySelector('main a[href="/orgs/${ORG}/tasks/TASK-CASE-A"]').parentElement).paddingLeft)`);
            for (const id of ['A', 'B']) check(`C9 Agents ${locale} ${width} ${id} recent-task header labels one line, inside card/viewport`, await evaluate(page, headerLines(id, headerOwned(locale, id))), headerExpected);
          }
          const targets = state === 'populated'
            ? [tr(locale, 'tasks.waiting.subtasks'), tr(locale, 'tasks.waiting.jobs'), tr(locale, 'tasks.age.minutes', { count: 5 }), tr(locale, 'tasks.row.supersedes', { id: 'TASK-CASE-P' }), tr(locale, 'tasks.row.supersededBy', { id: 'TASK-CASE-R' })]
            : [stateCopy];
          const captured = await captureTargets(page, `c9-${locale}-${state}-${width}`, targets, { locale, state, viewport: `${width}x${height}` });
          check(`C9 Agents ${state} ${locale} ${width} recent-task targets visibly captured`, { missing: captured.missing, uncaptured: captured.uncaptured, stable: captured.shotsStable, shot: captured.shots > 0 }, { missing: [], uncaptured: [], stable: true, shot: true });
          check(`C9 Agents ${state} ${locale} ${width} Edit readable/reachable`, await evaluate(page, reachable(EDIT(locale))), reachExpected);
          if (state === 'populated') {
            await clickSrc(page, `document.querySelector('main a[href="/orgs/${ORG}/tasks/TASK-CASE-A"]')`);
            check(`C9 Agents ${locale} ${width} original task navigation action`, await waitTrue(page, `location.pathname === '/orgs/${ORG}/tasks/TASK-CASE-A'`, 'original task navigation'), true);
          }
          await closePage(page);
        }
        // The same header at the user's compact density (narrower card padding).
        const compact = await openPage(`${base}/orgs/${ORG}/agents/lead?agentsFixture=populated`, { init: `${seedLocale(locale)}\ntry { localStorage.setItem('happyranch.density', 'compact'); } catch (e) {}\n${CHINESE_NAVIGATOR}\nDate.now = () => ${now};`, width, height });
        check(`C9 Agents compact ${locale} ${width} populated rows`, await waitTrue(compact, `Boolean(document.querySelector('main a[href="/orgs/${ORG}/tasks/TASK-CASE-B"]'))`, 'compact recent tasks'), true);
        const compactPad = await evaluate(compact, `Number.parseFloat(getComputedStyle(document.querySelector('main a[href="/orgs/${ORG}/tasks/TASK-CASE-A"]').parentElement).paddingLeft)`);
        check(`C9 Agents compact ${locale} ${width} compact card padding rendered`, { compactPad, narrower: compactPad < comfortablePad }, { compactPad, narrower: true });
        for (const id of ['A', 'B']) check(`C9 Agents compact ${locale} ${width} ${id} recent-task header labels one line, inside card/viewport`, await evaluate(compact, headerLines(id, headerOwned(locale, id))), headerExpected);
        const compactShots = await captureTargets(compact, `c9-${locale}-populated-compact-${width}`, headerOwned(locale, 'A').concat(headerOwned(locale, 'B').slice(0, 2)), { locale, state: 'populated', density: 'compact', viewport: `${width}x${height}` });
        check(`C9 Agents compact ${locale} ${width} header targets visibly captured`, { missing: compactShots.missing, uncaptured: compactShots.uncaptured, stable: compactShots.shotsStable, shot: compactShots.shots > 0 }, { missing: [], uncaptured: [], stable: true, shot: true });
        // Density persists per origin: restore the default before later comfortable pages.
        check(`C9 Agents compact ${locale} ${width} density preference restored`, await evaluate(compact, `(() => { localStorage.removeItem('happyranch.density'); return localStorage.getItem('happyranch.density'); })()`), null);
        await closePage(compact);
      }
      endCase();
      }
      beginCase('C9', 'C9 Agents SystemPromptEditor locale preservation');
      for (const [width, height] of [[390, 844], [1440, 900]]) {
        safeguardPrompt = { system_prompt: W4C_LEAD.system_prompt, revision: 'a'.repeat(64) };
        const page = await openPage(`${base}/orgs/${ORG}/agents/lead`, { init: `${seedLocale('en')}\n${CHINESE_NAVIGATOR}\nDate.now = () => ${now};`, width, height });
        if (!await waitTrue(page, `Boolean(${EDIT('en')}) && !${EDIT('en')}.disabled`, 'valid enabled pre-switch editor')) throw new Error('C9 fixture prerequisite: enabled editor absent');
        await clickSrc(page, EDIT('en'));
        if (!await waitTrue(page, `Boolean(${TEXTAREA}) && !${TEXTAREA}.disabled`, 'actual prompt editor')) throw new Error('C9 fixture prerequisite: editable prompt absent');
        await evaluate(page, `(() => { const el = ${TEXTAREA}; el.focus(); el.select(); return true; })()`);
        await cdp.send('Input.insertText', { text: PROMPT_DRAFT }, page.sessionId);
        await sleep(200);
        await evaluate(page, `(() => { const el = ${TEXTAREA}; el.setSelectionRange(3, 8); window.__c9Editor = el; window.__c9Section = el.closest('section'); return true; })()`);
        check(`C9 ${width} valid focused pre-switch draft/selection`, await evaluate(page, `(() => { const el = window.__c9Editor; return [el.value, el.disabled, document.activeElement === el, el.selectionStart, el.selectionEnd]; })()`), [PROMPT_DRAFT, false, true, 3, 8]);
        await sleep(600);
        for (const locale of ['zh-CN', 'en']) {
          const from = LEDGER.length, networkFrom = HTTP.length, transportFrom = transport.length;
          await crossTabSwitch(page, locale);
          // FIRST read is the retained DOM node; never look up/refocus/reopen it
          // before the causal remount assertion has observed its connectedness.
          const retained = await evaluate(page, `window.__c9Editor.isConnected && window.__c9Section.isConnected && window.__c9Section.contains(window.__c9Editor)`);
          check(`C9 ${width} -> ${locale} retained-DOM same-node/connected`, retained, true);
          if (!retained) break;
          check(`C9 ${width} -> ${locale} same actual editor node`, await evaluate(page, `window.__c9Editor === ${TEXTAREA}`), true);
          check(`C9 ${width} -> ${locale} draft/focus/selection`, await evaluate(page, `(() => { const el = window.__c9Editor; return [el.value, document.activeElement === el, el.selectionStart, el.selectionEnd]; })()`), [PROMPT_DRAFT, true, 3, 8]);
          check(`C9 ${width} -> ${locale} zero HTTP any method`, LEDGER.slice(from), []);
          check(`C9 ${width} -> ${locale} zero page HTTP any method`, HTTP.slice(networkFrom).filter(row => row.sessionId === page.sessionId), []);
          check(`C9 ${width} -> ${locale} zero WS/SSE restart/messages`, transport.slice(transportFrom).filter(row => row.sessionId === page.sessionId), []);
          check(`C9 ${width} -> ${locale} accessible prompt label`, await evaluate(page, `window.__c9Editor.getAttribute('aria-label')`), tr(locale, 'agents.field.systemPrompt'));
          for (const key of ['common.cancel', 'agents.prompt.save']) {
            const button = `[...window.__c9Section.querySelectorAll('button')].find(b => b.textContent.trim() === ${JSON.stringify(tr(locale, key))})`;
            check(`C9 ${width} -> ${locale} ${key} readable/reachable`, await evaluate(page, reachable(button)), reachExpected);
          }
          check(`C9 ${width} -> ${locale} editor readable/reachable`, await evaluate(page, reachable('window.__c9Editor')), reachExpected);
          await capture(page, `c9-draft-${locale}-${width}`, { locale, viewport: `${width}x${height}`, state: 'authored multiline, selection 3:8' });
        }
        if (await evaluate(page, `window.__c9Editor.isConnected`).catch(() => false)) {
          for (const key of ['common.cancel', 'agents.prompt.save']) {
            await cdp.send('Input.dispatchKeyEvent', { type: 'rawKeyDown', key: 'Tab', code: 'Tab', windowsVirtualKeyCode: 9 }, page.sessionId);
            await cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'Tab', code: 'Tab', windowsVirtualKeyCode: 9 }, page.sessionId);
            check(`C9 ${width} original ${key} keyboard reachable`, await evaluate(page, `document.activeElement.textContent.trim()`), tr('en', key));
          }
          const before = LEDGER.length;
          await clickSrc(page, `[...window.__c9Section.querySelectorAll('button')].find(b => b.textContent.trim() === ${JSON.stringify(tr('en', 'common.cancel'))})`);
          check(`C9 ${width} original Agents Cancel closes editor`, await waitTrue(page, `!${TEXTAREA}`, 'Cancel closes editor'), true);
          check(`C9 ${width} original Agents Cancel no PUT`, LEDGER.slice(before).filter(row => row.method === 'PUT'), []);
          // Original Agents action, distinct from an unrelated Usage GET.
          // Reuse the prompt owner's payload/readback contract; no mismatch matrix.
          await clickSrc(page, EDIT('en'));
          if (!await waitTrue(page, `Boolean(${TEXTAREA}) && !${TEXTAREA}.disabled`, 'fresh actual editor after Cancel')) throw new Error('C9 fresh editor prerequisite absent');
          await evaluate(page, `(() => { const el = ${TEXTAREA}; el.focus(); el.select(); return true; })()`);
          await cdp.send('Input.insertText', { text: PROMPT_DRAFT }, page.sessionId);
          await sleep(200);
          const actionFrom = LEDGER.length;
          await clickSrc(page, `[...${TEXTAREA}.closest('section').querySelectorAll('button')].find(b => b.textContent.trim() === ${JSON.stringify(tr('en', 'agents.prompt.save'))})`);
          if (!await waitTrue(page, bodyHas(tr('en', 'agents.prompt.saving')), 'original Save enters pending')) throw new Error('C9 original Save did not enter pending');
          const deadline = Date.now() + 5000;
          while (!safeguardReadback && Date.now() < deadline) await sleep(50);
          if (!safeguardReadback) throw new Error('C9 actual owned fresh GET not reached');
          check(`C9 ${width} original Save prompt-only PUT/frozen base`, LEDGER.slice(actionFrom).filter(row => row.method === 'PUT').map(row => ({ path: row.path, body: row.body })),
            [{ path: `/api/v1/orgs/${ORG}/agents/lead/system-prompt`, body: { system_prompt: PROMPT_DRAFT, expected_revision: 'a'.repeat(64) } }]);
          check(`C9 ${width} original Save fresh readback GET`, LEDGER.slice(actionFrom).filter(row => row.path === `/api/v1/orgs/${ORG}/agents` && row.method === 'GET').map(row => [new URLSearchParams(row.search).has('_prompt_readback'), row.cacheControl]), [[true, 'no-cache, no-store']]);
          check(`C9 ${width} Saved absent while matching GET held`, await evaluate(page, `!${bodyHas(tr('en', 'agents.prompt.saved'))}`), true);
          check(`C9 ${width} editor disabled through readback`, await evaluate(page, `${TEXTAREA}.disabled`), true);
          safeguardReadback();
          check(`C9 ${width} original Save completes after matching body/revision`, await waitTrue(page, bodyHas(tr('en', 'agents.prompt.saved')), 'matching GET releases Saved'), true);
          check(`C9 ${width} authored body after Save`, await evaluate(page, `[...document.querySelectorAll('main pre')].some(el => el.textContent === ${JSON.stringify(PROMPT_DRAFT)})`), true);
        }
        await closePage(page);
      }
      endCase();
    } else if (selectedSlice === 'assistant-retirement') {
      // Ordinary compiled SPA plus synthetic API only. The full ledger and
      // actual browser transport observations never prove backend route absence.
      const transport = [];
      for (const name of ['webSocketCreated', 'eventSourceMessageReceived']) {
        cdp.handlers.set(`Network.${name}`, [message => transport.push({ name, sessionId: message.sessionId, params: message.params })]);
      }
      const absent = `!document.querySelector('[data-assistant-open], [data-testid*="assistant"], [aria-label="Open assistant"], [aria-label="打开助手"]')`;
      const nav = `([...document.querySelectorAll('[data-testid="settings-content"] aside a')].map(a => a.getAttribute('href').split('/').at(-1)))`;
      const expectedNav = ['organization', 'organization#workflow-setup', 'secrets', 'task-attributes',
        'organization#storage', 'daemon-capacity', 'executors', 'preferences'];
      const root = `/orgs/${ORG}/settings`;
      for (const locale of ['en', 'zh-CN']) for (const width of [390, 1440]) {
        retirementSettingsGate = 'loaded';
        const options = { init: seedLocale(locale), width, height: width === 390 ? 844 : 900 };
        for (const [section, heading] of [
          ['daemon-capacity', 'settings.capacity.title'], ['organization', 'settings.panel.organization.title'],
          ['executors', 'settings.panel.executors.title'], ['preferences', 'settings.panel.preferences.title'],
        ]) {
          beginCase(`retirement-${locale}-${width}-${section}`, 'ordinary Settings, shell controls, removed launchers and keyboard');
          const page = await openPage(`${base}${root}/${section}`, options);
          check('surviving Settings heading', await waitTrue(page, `([...document.querySelectorAll('main h2')].some(e => e.textContent === ${JSON.stringify(tr(locale, heading))}))`, 'surviving heading'), true);
          if (section === 'daemon-capacity') {
            check('loaded Capacity fields survive', await waitTrue(page, `document.getElementById('capacity-workers')?.value === '6' && document.getElementById('capacity-cap')?.value === '13'`, 'loaded Capacity'), true);
          }
          check('production Settings destinations in scope order', await evaluate(page, nav), expectedNav);
          check('requested locale', await evaluate(page, 'document.documentElement.lang'), locale);
          check('no Assistant launcher or dock', await evaluate(page, absent), true);
          check('no Assistant settings link', await evaluate(page, `!document.querySelector('a[href$="/settings/assistant"]')`), true);
          check('ordinary Tasks navigation survives', await evaluate(page, `Boolean(document.querySelector('a[href="/orgs/${ORG}/tasks"]'))`), true);
          check('header language selector survives moved main', await evaluate(page, `Boolean(document.querySelector('[role="combobox"][aria-label=${JSON.stringify(tr(locale, 'common.language'))}]'))`), true);
          await capture(page, `retirement-${locale}-${width}-${section}`, { locale, viewport: `${width}x${options.height}`, scope: 'ordinary-dist/synthetic-api' });
          await cdp.send('Page.bringToFront', {}, page.sessionId);
          await evaluate(page, `(() => { window.__retirementKeys = []; document.addEventListener('keydown', e => { if (e.code === 'KeyK') queueMicrotask(() => window.__retirementKeys.push({trusted:e.isTrusted,prevented:e.defaultPrevented,ctrl:e.ctrlKey,meta:e.metaKey})); }); document.body.focus(); return true; })()`);
          const locationBefore = await evaluate(page, 'location.pathname');
          for (const modifiers of [2, 4]) {
            await cdp.send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'k', code: 'KeyK', windowsVirtualKeyCode: 75, modifiers }, page.sessionId);
            await cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'k', code: 'KeyK', windowsVirtualKeyCode: 75, modifiers }, page.sessionId);
          }
          await sleep(200);
          check('real Ctrl-K and Meta-K are unbound', await evaluate(page, 'window.__retirementKeys'), [
            { trusted: true, prevented: false, ctrl: true, meta: false },
            { trusted: true, prevented: false, ctrl: false, meta: true },
          ]);
          check('chords preserve route', await evaluate(page, 'location.pathname'), locationBefore);
          check('chords create no dock', await evaluate(page, absent), true);
          if (section === 'preferences') {
            check('Preferences language inputs survive', await evaluate(page, `document.querySelectorAll('input[name="happyranch-ui-language"]').length`), 2);
            const themeBefore = await evaluate(page, 'document.documentElement.dataset.theme');
            check('ordinary theme starts with a valid attribute', ['light', 'dark'].includes(themeBefore), true);
            const themeAfter = themeBefore === 'dark' ? 'light' : 'dark';
            await clickSrc(page, `document.querySelector('button[aria-label=${JSON.stringify(tr(locale, themeBefore === 'dark' ? 'shell.switchToLight' : 'shell.switchToDark'))}]')`);
            check('ordinary theme control operates', await waitTrue(page, `document.documentElement.dataset.theme === ${JSON.stringify(themeAfter)}`, 'theme change'), true);
            const next = locale === 'en' ? 'zh-CN' : 'en';
            await clickSrc(page, `document.querySelector('input[name="happyranch-ui-language"][value="${next}"]')`);
            check('Preferences changes client language', await waitTrue(page, langIs(next), 'Preferences language switch'), true);
          }
          await closePage(page); endCase();
        }
        for (const gate of ['loaded', 'loading', 'error', 'no-data']) for (const suffix of ['', '/assistant', '/unknown-retirement']) {
          beginCase(`retirement-fallback-${locale}-${width}-${gate}-${suffix || 'default'}`, 'default/legacy/unknown redirect outside data gate');
          retirementSettingsGate = gate;
          const gateFrom = LEDGER.length;
          const page = await openPage(`${base}${root}${suffix}?settingsFixture=${gate}`, options);
          check('Capacity redirect without waiting for Settings data', await waitTrue(page, `location.pathname === ${JSON.stringify(root + '/daemon-capacity')}`, 'Capacity redirect'), true);
          check('no Assistant controls after fallback', await evaluate(page, absent), true);
          const gateDeadline = Date.now() + 5000;
          while (!LEDGER.slice(gateFrom).some(row => row.path.endsWith('/settings') && row.settingsGate === gate) && Date.now() < gateDeadline) await sleep(50);
          check('requested Settings gate exercised', LEDGER.slice(gateFrom).some(row => row.path.endsWith('/settings') && row.settingsGate === gate), true);
          const gateReady = gate === 'loaded'
            ? `document.getElementById('capacity-workers')?.value === '6' && document.getElementById('capacity-cap')?.value === '13'`
            : gate === 'loading' ? bodyHas(tr(locale, 'settings.page.loading'))
            : gate === 'error' ? bodyHas(tr(locale, 'settings.page.loadError'))
            : `document.querySelector('[data-settings-page="daemon-capacity"]') !== null && !document.getElementById('capacity-workers') && !(${bodyHas(tr(locale, 'settings.page.loading'))}) && !(${bodyHas(tr(locale, 'settings.page.loadError'))})`;
          check('requested Settings gate renders', await waitTrue(page, gateReady, `${gate} Settings gate`), true);
          await capture(page, `retirement-fallback-${locale}-${width}-${gate}-${suffix ? suffix.slice(1) : 'default'}`, { locale, viewport: `${width}x${options.height}`, gate, scope: 'ordinary-dist/synthetic-api' });
          await closePage(page); endCase();
        }
      }
      beginCase('retirement-network', 'no retired browser HTTP/socket activity across all cases; synthetic API only');
      check('zero retired HTTP requests', LEDGER.filter(row => /\/assistant(?:\/|$)/.test(row.path)), []);
      check('zero retired transport activity', transport.filter(row => JSON.stringify(row.params).includes('/assistant')), []);
      check('nonvacuous ordinary Settings HTTP', LEDGER.some(row => row.path.endsWith('/settings')), true);
      endCase();
    } else if (selectedSlice === 'host-cleanup') {
      // Health is a routed dialog outside the background page's main element.
      const notice = `document.querySelector('[data-health-panel] aside[aria-label]')`;
      // Same shipped Health route and existing 15s query. Query fixture selector
      // is read only by this server, never by the application.
      for (const mode of HOST_CLEANUP_CASES) for (const locale of ['en', 'zh-CN']) for (const [width, height] of [[390, 844], [1440, 900]]) {
        beginCase(`host-cleanup-${mode}-${locale}-${width}`, 'C12 real built Health notice, bilingual bounded state');
        const page = await openPage(`${base}/orgs/${ORG}/health?hostCleanup=${mode}`, { init: seedLocale(locale), width, height });
        const shown = !['missing', 'clear'].includes(mode);
        const key = ['stopped', 'unavailable'].includes(mode) ? 'health.cleanup.unavailable' : mode === 'survivor' ? 'health.cleanup.survivors' : mode === 'publication' ? 'health.cleanup.publication' : mode === 'unrelated' ? 'health.cleanup.unrelated' : 'health.cleanup.checking';
        check('ordinary metrics reached', await waitTrue(page, bodyHas(tr(locale, 'health.metric.uptime')), 'Health loaded'), true);
        check('localized notice or intentional absence', await waitTrue(page, shown ? bodyHas(tr(locale, key)) : `!(${notice})`, 'cleanup presentation'), true);
        check('notice count', await evaluate(page, `document.querySelectorAll('[data-health-panel] aside[aria-label]').length`), shown ? 1 : 0);
        check('no document overflow', await evaluate(page, `document.documentElement.scrollWidth <= innerWidth`), true);
        if (mode === 'clear' || mode === 'missing') {
          const expected = tr(locale, mode === 'clear' ? 'health.inv.cleanupClear' : 'health.inv.cleanupBlocked');
          check('legacy block or verified clear', await evaluate(page, bodyHas(expected)), true);
          await evaluate(page, `document.querySelector('section[aria-labelledby="health-work-title"] h3:nth-of-type(2)').scrollIntoView({block:'center',behavior:'instant'})`);
        }
        if (shown) {
          const counts = hostCleanupMetrics(mode).host_sessions.residue;
          check('real counts in notice', await evaluate(page, `${notice}.textContent.includes(${JSON.stringify(tr(locale, 'health.cleanup.counts', { outstanding: counts.cleanup_recovery.outstanding_count, causes: counts.cleanup_recovery.cause_count, survivors: counts.survivors_count }))})`), true);
          check('last check visible', await evaluate(page, `${notice}.textContent.includes(${JSON.stringify(tr(locale, 'health.cleanup.last', { time: '' }))})`), true);
          const dateExpression = value => `new Intl.DateTimeFormat(${JSON.stringify(locale === 'en' ? 'en-US' : locale)}, { year: 'numeric', month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' }).format(new Date(${JSON.stringify(value)}))`;
          check('last check uses the served instant', await evaluate(page, `${notice}.textContent.includes(${dateExpression(counts.cleanup_recovery.last_checked_at)})`), true);
          if (counts.cleanup_recovery.next_check_at) check('next check uses the served instant', await evaluate(page, `${notice}.textContent.includes(${dateExpression(counts.cleanup_recovery.next_check_at)})`), true);
          check('next check only while scheduled', await evaluate(page, `${notice}.textContent.includes(${JSON.stringify(tr(locale, 'health.cleanup.next', { time: '' }))})`), !['stopped', 'unavailable', 'unrelated'].includes(mode));
          check('advisory inotify copy only for observed pressure', await evaluate(page, `${notice}.textContent.includes(${JSON.stringify(tr(locale, 'health.cleanup.inotify'))})`), mode === 'inotify');
          check('no native identity/raw diagnostics/manual action', await evaluate(page, `!${notice}.querySelector('button,a,input') && !/THR-|sess-|scope|private|raw-error|token=|pid:/i.test(${notice}.textContent)`), true);
          check('notice text stays inside viewport', await evaluate(page, `(() => { const el=${notice}; const range=document.createRange(); range.selectNodeContents(el); return [...range.getClientRects()].every(r=>r.left>=0 && r.right<=innerWidth+1); })()`), true);
        }
        await capture(page, `host-cleanup-${mode}-${locale}-${width}`, { mode, locale, width, height });
        await closePage(page);
        endCase();
      }
      const panel = 'document.querySelector(\'section[aria-labelledby="health-work-title"]\')';
      const cleanupRow = locale => `[...${panel}.querySelectorAll('dt')].find(el=>el.textContent===${JSON.stringify(tr(locale, 'health.inv.cleanup'))})?.nextElementSibling`;
      const inside = (selector, text) => `Boolean((${selector})?.textContent.includes(${JSON.stringify(text)}))`;
      async function inspectCleanup(page, mode, locale, width, height, code, primary, extra) {
        const row = cleanupRow(locale);
        const label = `host-cleanup-${mode}-${locale}-${width}`;
        const detail = code && tr(locale, 'health.cleanup.lastIssue', { problem: tr(locale, 'health.cleanup.' + code) });
        const impact = tr(locale, 'health.cleanup.impact');
        check('actual locale', await evaluate(page, langIs(locale)), true);
        check('notice presence', await evaluate(page, `Boolean(${notice})`), Boolean(primary));
        check('only fixed text', await evaluate(page, `!/raw-error|token=|private-canary/.test(document.body.textContent)`), true);
        for (const [name, selector] of [['notice', notice], ['panel', row]]) {
          const exists = await evaluate(page, `Boolean(${selector})`);
          if (!exists) {
            check(name + ' intentionally absent', name === 'notice' && !primary, true);
            continue;
          }
          if (primary) check(name + ' primary', await evaluate(page, inside(selector, tr(locale, 'health.cleanup.' + primary))), true);
          if (detail) check(name + ' last reason and remedy', await evaluate(page, inside(selector, detail)), true);
          else check(name + ' no inferred remedy', await evaluate(page, inside(selector, tr(locale, 'health.cleanup.lastIssue', { problem: '' }))), false);
          if (mode === 'busy') check(name + ' unknown counts', await evaluate(page, inside(selector, tr(locale, 'health.cleanup.counts', { outstanding: '—', causes: '—', survivors: 0 }))), true);
          if (extra && (name === 'panel' || mode !== 'scoped')) check(name + ' concurrent condition', await evaluate(page, inside(selector, tr(locale, extra))), true);
          check(name + ' host-wide impact only while active', await evaluate(page, inside(selector, impact)), Boolean(code && !['stale', 'paused'].includes(primary)));
          if (['stale', 'paused'].includes(primary)) {
            for (const key of ['next', 'checking', 'inotify', 'publication']) {
              check(name + ' no stale promise ' + key, await evaluate(page, inside(selector, tr(locale, 'health.cleanup.' + key, { time: '' }))), false);
            }
          }
          await evaluate(page, `(${selector}).scrollIntoView({block:'center', behavior:'instant'})`);
          check(name + ' text within width', await evaluate(page, `(() => { const el=(${selector}); const r=document.createRange(); r.selectNodeContents(el); return el.scrollWidth<=el.clientWidth+1 && [...r.getClientRects()].every(b=>b.left>=0 && b.right<=innerWidth+1); })()`), true);
          const text = await evaluate(page, `(${selector}).innerText`);
          await capture(page, label + '-' + name, { mode, locale, width, height, text });
        }
      }
      const scenarios = [
        ...DISCOVERY_CODES.map(code => [code, code, 'impact']),
        ['busy', 'home_mode', 'impact'], ['mixed', 'invalid_record', 'publication'],
        ['pressure', 'home_mode', 'survivors', 'health.cleanup.inotify'],
        ['offline', 'home_mode', 'paused'], ['stale', 'home_mode', 'stale', 'health.cleanup.pressureSeen'],
        ['malformed', null, 'checking'], ['unknown', null, 'checking'],
        ['fallback', null, null, 'health.cleanup.unknown'], ['unwired', null, null, 'health.cleanup.unknown'],
        ['scoped', null, 'unrelated', 'health.scope.title'],
      ];
      for (const locale of ['en', 'zh-CN']) for (const [width, height] of [[390, 844], [1440, 900]]) {
        const open = mode => openPage(`${base}/orgs/${ORG}/health?hostCleanup=${mode}`, { init: seedLocale(locale), width, height });
        for (const [mode, code, primary, extra] of scenarios) {
          beginCase(`host-cleanup-${mode}-${locale}-${width}`, 'Discovery, freshness and remedy in both Health views');
          const page = await open(mode);
          check('metrics received', await waitTrue(page, bodyHas(tr(locale, 'health.metric.uptime')), 'metrics'), true);
          await inspectCleanup(page, mode, locale, width, height, code, primary, extra);
          await closePage(page);
          endCase();
        }
        beginCase(`host-cleanup-error-${locale}-${width}`, 'Initial read in progress then failed');
        const page = await open('initial-error');
        check('loading', await waitTrue(page, inside(cleanupRow(locale), tr(locale, 'health.inv.loading')), 'loading', 2500), true);
        check('no claim while loading', await evaluate(page, `Boolean(${notice})`), false);
        check('first error', await waitTrue(page, bodyHas(tr(locale, 'health.liveError')), 'first error'), true);
        await inspectCleanup(page, 'initial-error', locale, width, height, null, null, 'health.cleanup.unknown');
        await closePage(page);
        endCase();
      }

      for (const initial of ['en', 'zh-CN']) for (const [width, height] of [[390, 844], [1440, 900]]) {
        const label = initial === 'en' ? `host-cleanup-locale-${width}` : `host-cleanup-locale-zh-CN-${width}`;
        const switches = initial === 'en' ? ['zh-CN', 'en'] : ['en', 'zh-CN'];
        beginCase(label, 'existing Health window action, selection/focus and request-free locale switches');
        pollMode = 'retrying';
        const init = seedLocale(initial) + "localStorage.setItem('hr-health-window', '1');";
        const page = await openPage(`${base}/orgs/${ORG}/health?hostCleanup=retrying`, { init, width, height });
        await waitTrue(page, bodyHas(tr(initial, 'health.cleanup.checking')), 'cleanup loaded');
        // Exercise original action first; its history request is excluded from
        // the later locale windows. The control is not replaced by the notice.
        const actionStart = LEDGER.length;
        await clickSrc(page, `document.querySelectorAll('[data-health-panel] [role="radio"]')[0]`);
        await sleep(700);
        const historyReads = LEDGER.slice(actionStart).filter(r => r.path === '/api/v1/metrics/history');
        await evaluate(page, `window.cleanupControl=document.querySelector('[data-health-panel] [role="radio"][aria-checked="true"]'); window.cleanupControl.focus(); window.cleanupNotice=${notice}; true`);
        // Control: Health's approved tab-return reads (THR-408 D3) without any
        // locale change. The locale assertion below still requires ZERO requests
        // caused by the switch; the return traffic is accounted separately and
        // must be exactly the control's GET reads, nothing else.
        const control = await tabReturnControl(page);
        const readSet = rows => [...new Set(rows.map(r => `${r.method} ${r.path}`))].sort();
        check('control: tab return issues the approved Health reads', readSet(control), ['GET /api/v1/metrics', 'GET /api/v1/metrics/history']);
        for (const locale of switches) {
          const start = LEDGER.length;
          const { localeEnd } = await crossTabSwitch(page, locale);
          check(`${locale}: zero locale-caused HTTP between polls`, LEDGER.slice(start, localeEnd), []);
          check(`${locale}: tab return traffic equals the no-locale control`, readSet(LEDGER.slice(localeEnd)), readSet(control));
          check(`${locale}: same selected control, focus and notice`, await evaluate(page, `document.activeElement===window.cleanupControl && window.cleanupControl.getAttribute('aria-checked')==='true' && ${notice}===window.cleanupNotice && localStorage.getItem('hr-health-window')==='0'`), true);
          check(`${locale}: localized original action`, await evaluate(page, `window.cleanupControl.textContent.trim()`), tr(locale, 'health.window.1h'));
          check(`${locale}: localized notice`, await evaluate(page, `${notice}.textContent.includes(${JSON.stringify(tr(locale, 'health.cleanup.checking'))})`), true);
        }
        pollMode = 'home_mode';
        // A separate observation window verifies the existing poll cadence;
        // bootstrap/history traffic and the action above cannot satisfy it.
        const start = LEDGER.length;
        const deadline = Date.now() + 17000;
        while (Date.now() < deadline && !LEDGER.slice(start).some(r => r.path === '/api/v1/metrics')) await sleep(100);
        const polls = LEDGER.filter(r => r.path === '/api/v1/metrics' && r.hostCleanup === 'retrying');
        const last = polls.slice(-2);
        check('separate normal 15s metrics poll', last.length === 2 && last[1].t-last[0].t >= 14000 && last[1].t-last[0].t <= 17000, true);
        check('original history-window action requested history', historyReads.map(r => new URLSearchParams(r.search).get('buckets')), ['60']);
        check('first poll adds reason', await waitTrue(page, inside(notice, tr(initial, 'health.cleanup.home_mode')), 'fault', 1500), true);
        for (const locale of switches) {
          const before = LEDGER.length;
          const { localeEnd } = await crossTabSwitch(page, locale);
          check('no discovery locale traffic', LEDGER.slice(before, localeEnd), []);
          check('same tab-return control', readSet(LEDGER.slice(localeEnd)), readSet(control));
          check('translated discovery detail', await evaluate(page, inside(notice, tr(locale, 'health.cleanup.home_mode'))), true);
        }
        pollMode = 'refresh-error';
        await tabReturnControl(page);
        check('failed refresh visible', await waitTrue(page, bodyHas(tr(initial, 'health.liveError')), 'cached error'), true);
        await inspectCleanup(page, 'refresh-error', initial, width, height, 'home_mode', 'stale');
        for (const [mode, present] of [['clear', false], ['home_mode', true]]) {
          pollMode = mode;
          const before = LEDGER.length;
          const until = Date.now() + 17500;
          while (Date.now() < until && !LEDGER.slice(before).some(r => r.served === mode)) await sleep(100);
          check('poll without extra requests ' + mode, LEDGER.slice(before).filter(r => r.path === '/api/v1/metrics').map(r => r.served), [mode]);
          check('notice after ' + mode, await waitTrue(page, present ? inside(notice, tr(initial, 'health.cleanup.impact')) : `!${notice}`, 'poll update', 1500), true);
          check('panel after ' + mode, await evaluate(page, inside(cleanupRow(initial), tr(initial, present ? 'health.cleanup.home_mode' : 'health.inv.cleanupClear'))), true);
          check('focus after ' + mode, await evaluate(page, `document.activeElement===window.cleanupControl && window.cleanupControl.getAttribute('aria-checked')==='true'`), true);
          await inspectCleanup(page, 'poll-' + mode, initial, width, height, present ? 'home_mode' : null, present ? 'impact' : null);
        }
        await capture(page, label, { locale: initial, width, height });
        await closePage(page);
        endCase();
      }
    } else if (selectedSlice === 'header-language') {
      await runHeaderLanguageCases({ ...h, openPage, closePage, capture, check, beginCase, endCase, cdp, ledger: LEDGER, base, tr, seedLocale, chineseNavigator: CHINESE_NAVIGATOR, selectedCase: arg('header-case', 'all') });
    } else if (selectedSlice === 'locale-activation') {
      await runLocaleActivationCases({ ...h, openPage, closePage, capture, check, beginCase, endCase, cdp, ledger: LEDGER, base, tr, startupOnly: arg('locale-case', 'all') === 'startup', geometryOnly: arg('locale-case', 'all') === 'geometry' });
    } else if (selectedSlice === 'workflow-setup') {
      await runWorkflowSetupCases({ ...h, openPage, closePage, capture, check, beginCase, endCase, crossTabSwitch, cdp, ledger: LEDGER, base, tr, seedLocale }, { org: ORG, fixture: wfFixture, selected: arg('workflow-case', 'all') });
    } else if (selectedSlice === 'task-attr-list') {
      await runTaskAttrListCases({ ...h, openPage, closePage, capture, check, beginCase, endCase, crossTabSwitch, cdp, ledger: LEDGER, base, tr, seedLocale, chineseNavigator: CHINESE_NAVIGATOR, fixture: talFixture }, { org: ORG, only: arg('tal-case', '') });
    } else if (selectedSlice === 'task-attr-definitions') {
      await runTaskAttributeDefinitionCases({ ...h, openPage, closePage, capture, check, beginCase, endCase, crossTabSwitch, cdp, ledger: LEDGER, base, tr, seedLocale, fixture: tadFixture }, { org: ORG, only: arg('tad-case', ''), context: arg('tad-context', ''), outcome: arg('tad-outcome', '') });
    } else if (selectedSlice === 'agents-create') {
      await runAgentsCreateCases({ ...h, openPage, closePage, capture, check, beginCase, endCase, crossTabSwitch, cdp, ledger: LEDGER, base, tr, seedLocale, fixture: acFixture }, { org: ORG, only: arg('ac-case', '') });
    } else if (selectedSlice === 'health-trends') {
      await runHealthTrendsCases({ ...h, openPage, closePage, capture, check, beginCase, endCase, crossTabSwitch, cdp, ledger: LEDGER, base, tr }, { org: ORG, only: arg('ht-case', '') });
    } else if (selectedSlice === 'feature-flags') {
      await runFeatureFlagsCases({ ...h, openPage, closePage, capture, check, beginCase, endCase, cdp, ledger: LEDGER, base, tr, seedLocale, chineseNavigator: CHINESE_NAVIGATOR, fixture: ffFixture, currentCase: () => current }, { org: ORG, expectProfile, buildLog, distIndexSha256: fingerprint.indexHtmlSha256 });
    } else if (selectedSlice === 'settings-navigation') {
      API_ROUTES['/api/v1/orgs'].orgs.push({ slug: 'cedar', root: '/runtime/cedar' });
      for (const [path, reply] of Object.entries(API_ROUTES)) {
        if (path.startsWith('/api/v1/orgs/willow/')) API_ROUTES[path.replace('/willow/', '/cedar/')] = reply;
      }
      await runSettingsNavigationCases({ ...h, cdp, openPage, closePage, capture, check, beginCase, endCase, ledger: LEDGER, base, seedLocale, tr },
        { org: ORG, policy: SWITCH_ROUTES.find(row => row.id === 'agent-policy-draft'), skill: W4C_CUSTOM, held,
          submissionOnly: arg('settings-case') === 'submission', theme: arg('theme', 'light') });
    } else if (selectedSlice === 'work-hours-reachability') {
      await runWorkHoursCases({ ...h, openPage, closePage, capture, check, beginCase, endCase, crossTabSwitch, cdp, ledger: LEDGER, base, tr, seedLocale, chineseNavigator: CHINESE_NAVIGATOR }, { org: ORG, geometryOnly: arg('work-hours-case', 'all') === 'geometry', entryOnly: arg('work-hours-case', 'all') === 'entry', longOnly: arg('work-hours-case', 'all') === 'long-cell', editorOnly: ['editor', 'editor-keyboard'].includes(arg('work-hours-case', 'all')), editorRed: arg('work-hours-case', 'all') === 'editor-red', editorKeyboard: arg('work-hours-case', 'all') === 'editor-keyboard' });
    } else {
    // ============================================================ G
    beginCase('G', 'ordinary bundle (no build flag) carries the zh-CN catalog copy of every V route');
    for (const [key, present] of Object.entries(fingerprint.zhCatalogLiterals)) check(`G ordinary JS contains zh-CN ${key}`, present, true);
    endCase();

    // ============================================================ V
    beginCase('V', `${ACTIVE_VIEWS.map((r) => r.id).join(' + ')}, en/zh-CN, 1440x900 + 390x844`);
    for (const locale of ['en', 'zh-CN']) {
      const short = locale === 'en' ? 'en' : 'zh';
      for (const [w, ht] of [[1440, 900], [390, 844]]) {
        for (const row of ACTIVE_VIEWS) {
          const start = LEDGER.length;
          if (row.id === 'usage-stale') USAGE_REFRESH_FAILED.clear();
          const page = await openPage(`${base}${row.path}`, { init: `${seedLocale(locale)}\n${CHINESE_NAVIGATOR}`, width: w, height: ht });
          await waitTrue(page, row.ready(locale), `${row.id} content`);
          if (row.prep) await row.prep(page, h);
          await sleep(400);
          check(`V ${row.id} ${locale} ${w} <html lang>`, await evaluate(page, langIs(locale)), true);
          for (const spec of row.keys) {
            const { key, text } = expected(locale, spec);
            check(`V ${row.id} ${locale} ${w} shows ${key}`, await evaluate(page, bodyHas(text)), true);
          }
          for (const value of row.verbatim) check(`V ${row.id} ${locale} ${w} verbatim ${value}`, await evaluate(page, bodyHas(value)), true);
          check(`V ${row.id} ${locale} ${w} no document horizontal overflow`, await evaluate(page, noOverflow), true);
          if (row.contained) check(`V ${row.id} ${locale} ${w} cards contain their rows`, await evaluate(page, row.contained()), { cards: true, over: [] });
          for (const [label, expression, result] of row.checks?.(locale, w) ?? []) {
            check(`V ${row.id} ${locale} ${w} ${label}`, await evaluate(page, expression), result);
          }
          await capture(page, `${short}-${row.id}-${w}`, { viewport: `${w}x${ht}`, locale, route: row.route });
          if (row.id.startsWith('retiredKnowledgeLink')) {
            const survivor = `document.querySelector('[role="dialog"] a[href$="/kb/oak-2"]')`;
            check('retired history has no review actions', LEDGER.slice(start).filter(r => r.method !== 'GET'), []);
            if (await evaluate(page, `Boolean(${survivor})`)) {
              await h.clickSrc(page, survivor);
              await waitTrue(page, bodyHas('OakBody'), 'survivor body');
            }
          }
          if (row.id.startsWith('dreamHistoryPublishedLinks')) {
            check('drawer ready without errors', browserObservations.exceptions.filter(e => e.sessionId === page.sessionId), []);
            const legacy = row.id.endsWith('-legacy');
            const target = legacy ? 'oak%0A' : 'oak-2';
            const link = `document.querySelector('[role="dialog"] a[href*="/kb/oak"]')`;
            const hasLink = await evaluate(page, `Boolean(${link})`);
            check('published oak link present', hasLink, true);
            if (hasLink) {
              await evaluate(page, `${link}.focus()`);
              for (const type of ['keyDown', 'keyUp']) await cdp.send('Input.dispatchKeyEvent',
                { type, key: 'Enter', code: 'Enter', windowsVirtualKeyCode: 13 }, page.sessionId);
              await waitTrue(page, legacy ? `${bodyHas('Legacy oak body')} || ${bodyHas('Ordinary oak body')}` : bodyHas('OakBody'), 'published KB detail');
              check('GET actual published slug', LEDGER.slice(start).some(r => r.method === 'GET' && r.path.endsWith(`/kb/${target}`)), true);
              if (legacy) {
                check('legacy body displayed', await evaluate(page, bodyHas('Legacy oak body')), true);
                check('ordinary oak never fetched', LEDGER.slice(start).filter(r => r.path.endsWith('/kb/oak')), []);
              }
              check('no false task link', await evaluate(page, `!document.querySelector('a[href*="tasks/DREAM-"]')`), true);
              await capture(page, `${short}-${target}-${w}`, { locale, route: 'kb' });
              await evaluate(page, 'history.back()');
              await waitTrue(page, bodyHas('DREAM-0011'), 'return to Dreams');
            }
          }
          if (row.id === 'knowledgeWithoutQueue') {
            await evaluate(page, `document.querySelector('aside input').focus()`);
            await cdp.send('Input.insertText', { text: 'raw' }, page.sessionId);
            await waitTrue(page, bodyHas('Search result marker'), 'ordinary search');
          }
          if (row.route.startsWith('kb')) check('no dreams fetch on Knowledge', LEDGER.slice(start).filter(r => r.path.includes('/dreams')), []);
          if (row.id.startsWith('kbScopeFilters')) check('audit scope reaches API',
            LEDGER.slice(start).some(r => r.path.endsWith('/audit') && new URLSearchParams(r.search).get('task_id')
              === new URL(row.path, base).searchParams.get('task_id')), true);
          if (/^(retiredKnowledgeLink|knowledgeWithoutQueue|dreamHistoryPublishedLinks|kbScopeFilters)/.test(row.id)) {
            check('no untranslated keys', await evaluate(page, `!/(?:kb|dreams|audit)\\.[a-z]+\\.[a-z]+/.test(document.body.innerText)`), true);
            check('no browser exceptions', browserObservations.exceptions.filter(e => e.sessionId === page.sessionId), []);
            check('no console errors', browserObservations.console.filter(e => e.sessionId === page.sessionId && e.type === 'error'), []);
          }
          await closePage(page);
        }
      }
    }
    endCase();

    // ============================================================ S
    beginCase('S', `${ACTIVE_SWITCHES.map((r) => r.id).join(' + ')}: en -> zh-CN -> en keeps nodes, focus (and draft), zero /api requests`);
    for (const row of ACTIVE_SWITCHES) {
      const page = await openPage(`${base}${row.path}`, { init: `${seedLocale('en')}\n${CHINESE_NAVIGATOR}`, width: row.width ?? 1440, height: row.height ?? 900 });
      await row.open(page, h);
      await sleep(400);
      const CONTROL = `(${row.control})`;
      const CONTAINER = row.container.replace('CONTROL', CONTROL);
      await waitTrue(page, `Boolean(${CONTROL})`, `${row.id} control`);
      await evaluate(page, `(() => { ${CONTROL}.focus(); return true; })()`);
      if (row.draft) { await cdp.send('Input.insertText', { text: row.draft }, page.sessionId); await sleep(200); }
      if (row.id.startsWith('kb-compose-draft')) await evaluate(page, `${CONTROL}.setSelectionRange(2, 6)`);
      await evaluate(page, `(() => { window.__w4aBox = new WeakRef(${CONTAINER}); window.__w4aCtl = new WeakRef(${CONTROL}); return true; })()`);
      const state = `(() => {
        const box = window.__w4aBox.deref(); const ctl = window.__w4aCtl.deref();
        return {
          sameContainer: Boolean(box && box === ${CONTAINER} && box.isConnected && box.contains(ctl)),
          sameControl: Boolean(ctl && ctl === ${CONTROL} && ctl.isConnected),
          value: ctl && 'value' in ctl && ctl.tagName !== 'BUTTON' ? ctl.value : null,
          focused: document.activeElement === ctl, lang: document.documentElement.lang,
        };
      })()`;
      check(`S ${row.id} before switch: focus`, await evaluate(page, `document.activeElement === window.__w4aCtl.deref()`), true);
      for (const locale of ['zh-CN', 'en']) {
        const from = LEDGER.length;
        // Keep the tested tab foregrounded. Returning from a foreground helper tab
        // independently refetches global metrics, even with no locale change.
        const publicationSwitch = row.id === 'kb-retired-link' || row.id === 'dream-published-link' || row.id.startsWith('kb-compose-draft');
        await crossTabSwitch(page, locale, { background: publicationSwitch });
        const s = await evaluate(page, state);
        check(`S ${row.id} -> ${locale} same container node`, s.sameContainer, true);
        check(`S ${row.id} -> ${locale} same control node`, s.sameControl, true);
        if (row.draft) check(`S ${row.id} -> ${locale} draft value kept`, s.value, row.draft);
        for (const [label, expression, result] of row.checks?.(locale) ?? []) check(`S ${row.id} -> ${locale} ${label}`, await evaluate(page, expression), result);
        check(`S ${row.id} -> ${locale} focus kept`, s.focused, true);
        for (const text of row.copy(locale)) check(`S ${row.id} -> ${locale} shows "${text}"`, await evaluate(page, bodyHas(text)), true);
        check(`S ${row.id} -> ${locale} <html lang>`, s.lang, locale);
        check(`S ${row.id} -> ${locale} zero /api requests in switch window`, LEDGER.slice(from), []);
        if (locale === 'zh-CN' && row.shot) await capture(page, row.shot, { viewport: `${row.width ?? 1440}x${row.height ?? 900}`, locale, state: `${row.id} after en->zh-CN switch` });
      }
      if (row.after) {
        const from = LEDGER.length;
        await row.after(page, h); await sleep(400);
        check(`S ${row.id} ordinary user action executes after switches`, LEDGER.slice(from).some(r => r.path.endsWith('/usage/efficiency') && new URLSearchParams(r.search).get('model') === 'Other_Model'), true);
      }
      await closePage(page);
    }
    check('no review POST', LEDGER.filter(r => r.method === 'POST' && r.path.includes('/dreams/candidates/')), []);
    endCase();
    }
  } catch (error) {
    writeFileSync(join(outDir, 'incomplete-receipt.json'), JSON.stringify({ head, incomplete: true, error: String(error), cases, screenshots, ledger: LEDGER }, null, 2) + '\n');
    throw error;
  } finally {
    for (const response of HUNG) { try { response.destroy(); } catch { /* gone */ } }
    if (cdp) cdp.close();
    if (chrome && chrome.exitCode === null && chrome.signalCode === null) {
      // kill() only sends the signal; wait before removing a writable profile.
      await new Promise((resolve, reject) => {
        const deadline = setTimeout(() => reject(new Error('Chrome teardown timed out')), 5000);
        chrome.once('close', () => { clearTimeout(deadline); resolve(); });
        chrome.kill('SIGKILL');
      });
    }
    server.closeAllConnections?.();
    server.close();
    rmSync(userDataDir, { recursive: true, force: true, maxRetries: 5, retryDelay: 100 });
  }

  const failed = cases.filter((c) => !c.pass);
  const receipt = {
    head, generatedAt: new Date().toISOString(), node: process.version,
    chrome: { path: chromeBin, version: chromeVersion, lang: 'Chrome --lang=zh-CN; per-case actual navigator read-back in locale-activation receipt' },
    externalRequestsBlocked: EXTERNAL_BLOCK,
    dist: fingerprint,
    routes: { view: ACTIVE_VIEWS.map((r) => r.id), switch: ACTIVE_SWITCHES.map((r) => r.id), api: Object.keys(API_ROUTES) },
    summary: cases.map((c) => ({ id: c.id, title: c.title, pass: c.pass, checks: c.checks.length, failedChecks: c.checks.filter((x) => !x.ok).map((x) => x.name) })),
    cases, screenshots, ledger: LEDGER, ...(selectedSlice === 'workflow-setup' ? { browserObservations } : {}),
    passed: cases.length - failed.length, failed: failed.length,
  };
  writeFileSync(join(outDir, 'receipt.json'), `${JSON.stringify(receipt, null, 2)}\n`);
  writeFileSync(join(outDir, 'SHA256SUMS'), screenshots.map((s) => `${s.sha256}  ${s.file}`).join('\n') + '\n');
  console.log(`\n${receipt.passed}/${cases.length} cases passed; ${screenshots.length} screenshots in ${outDir}`);
  process.exitCode = failed.length ? 1 : 0;
}

main().catch((error) => {
  console.error(error && error.stack ? error.stack : String(error));
  process.exitCode = 1;
});
