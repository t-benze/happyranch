/**
 * THR-305 build-time UI flag rows for `w4a-browser-evidence.mjs --slice feature-flags`.
 *
 * Runs against a real compiled bundle whose own `[features]` build-log line
 * names its profile (`--expect-profile production|local|local-wh-off`). The
 * stateful settings fixture below is server-side only: the shipping app
 * receives ordinary GET/PUT responses. Every phase captures its ledger cursor
 * BEFORE the triggering action and asserts only after a positive settle.
 */
import { readFileSync } from 'node:fs';

export const FF_PROFILES = {
  production: { profile: 'production', work_hours_ui: false, kb_compose_ui: false, task_attributes_ui: true },
  local: { profile: 'local', work_hours_ui: true, kb_compose_ui: false, task_attributes_ui: true },
  'local-wh-off': { profile: 'local', work_hours_ui: false, kb_compose_ui: false, task_attributes_ui: true },
};

/** Parse the single `[features]` line of a build log and check it against the expected profile. */
export function readBuildLog(file, expectName) {
  const expectValues = FF_PROFILES[expectName];
  if (!expectValues) throw new Error(`--expect-profile must be one of ${Object.keys(FF_PROFILES).join('|')}`);
  const lines = readFileSync(file, 'utf8').split('\n').filter((line) => line.includes('[features] profile='));
  if (lines.length !== 1) throw new Error(`build log ${file} must carry exactly one [features] line (found ${lines.length})`);
  const line = lines[0].slice(lines[0].indexOf('[features]')).trim();
  const field = (name) => new RegExp(`(?:^|\\s)${name}=([^\\s(]+)`).exec(line)?.[1];
  // The task_attributes_ui field must be present as a literal boolean: a log
  // that omits it must not match the `false` profile by coercion.
  const taskAttributes = field('task_attributes_ui');
  if (taskAttributes !== 'true' && taskAttributes !== 'false') {
    throw new Error(`build log ${file} [features] line must name task_attributes_ui=true|false (found ${taskAttributes ?? 'nothing'})`);
  }
  const observed = {
    profile: field('profile'),
    work_hours_ui: field('work_hours_ui') === 'true',
    kb_compose_ui: field('kb_compose_ui') === 'true',
    task_attributes_ui: taskAttributes === 'true',
  };
  const matches = Object.entries(expectValues).every(([key, value]) => observed[key] === value);
  return { line, observed, expected: expectValues, matches };
}

const FIXTURE_DETAIL = 'ff fixture raw detail';

/** THR-390 PR7: synthetic task served by the fixture for the task-attributes flag cases. */
export const FF_TASK_ID = 'TASK-FF-1';
const ffTaskRecord = () => ({
  task_id: FF_TASK_ID, team: 'ff', brief: 'SYNTHETIC feature-flag task', status: 'in_progress', block_kind: null,
  assigned_agent: 'ff_agent', parent_task_id: null, revisit_of_task_id: null, created_at: '2026-11-20T02:00:00Z',
  updated_at: '2026-11-20T02:00:00Z', closed_at: null, cancelled_at: null, session_timeout_seconds: null,
});

/** Server-side stateful settings fixture (GET settings / PUT settings/org) for this slice only. */
export function createFeatureFlagsFixture(settings, org) {
  const initial = structuredClone(settings);
  let state = structuredClone(initial);
  const settingsPath = `/api/v1/orgs/${org}/settings`;
  const writePath = `${settingsPath}/org`;
  const json = (response, status, body) => {
    response.writeHead(status, { 'content-type': 'application/json', 'cache-control': 'no-store' });
    response.end(JSON.stringify(body));
  };
  return {
    initial,
    get state() { return state; },
    reset(wh) {
      state = structuredClone(initial);
      if (wh === 'disabled') state.org.working_hours.enabled = false;
    },
    /** Returns true when the request was answered here. `row` is the ledger row captured before any await. */
    handle(request, response, path, ref, row) {
      if (request.method === 'GET' && path === settingsPath) { json(response, 200, state); return true; }
      // The generic stub answers unknown paths with {}; the naming UI on
      // Settings needs the real list shape.
      if (request.method === 'GET' && path === `/api/v1/orgs/${org}/identities`) { json(response, 200, { identities: [] }); return true; }
      // FLAG01 (THR-390 PR8): the Tasks list needs the real roots list shape.
      if (request.method === 'GET' && path === `/api/v1/orgs/${org}/tasks/roots`) { json(response, 200, { tasks: [], next_cursor: null }); return true; }
      // THR-390 PR7: one synthetic task and its (empty) attribute projection for FF-*-TASKATTR.
      if (request.method === 'GET' && path === `/api/v1/orgs/${org}/tasks/${FF_TASK_ID}`) { json(response, 200, { task: ffTaskRecord(), results: null, audit_log: [], revisit_chain: [], direct_revisits: [], predecessor_prior_status: null, active_chain: null }); return true; }
      if (request.method === 'GET' && path === `/api/v1/orgs/${org}/tasks/${FF_TASK_ID}/attributes`) {
        json(response, 200, { task_id: FF_TASK_ID, editability: { can_edit: true, refusal_reason: null }, attributes: [] });
        return true;
      }
      if (request.method === 'GET') return false;
      let raw = '';
      request.on('data', (chunk) => { raw += chunk; });
      request.on('end', () => {
        try { row.body = raw ? JSON.parse(raw) : null; } catch { row.body = { unparsed: raw }; }
        if (path !== writePath || request.method !== 'PUT') {
          row.unexpected = true;
          row.status = 405;
          json(response, 405, { detail: 'feature-flags slice: unexpected write' });
          return;
        }
        if (ref.searchParams.get('settingsFixture') === 'error') {
          row.status = 422;
          json(response, 422, { detail: FIXTURE_DETAIL });
          return;
        }
        // Approximation for preservation evidence only: shallow-merge the patch.
        const patch = row.body || {};
        const { working_hours: wh, ...rest } = patch;
        state = { ...state, org: { ...state.org, ...rest, ...(wh ? { working_hours: { ...state.org.working_hours, ...wh } } : {}) } };
        row.status = 200;
        json(response, 200, state);
      });
      return true;
    },
  };
}

const quote = JSON.stringify;
const pause = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

export async function runFeatureFlagsCases(h, { org, expectProfile, buildLog, distIndexSha256 }) {
  const { openPage, closePage, evaluate, waitTrue, clickSrc, check, beginCase, endCase, capture, cdp, tr, base, seedLocale, chineseNavigator, ledger, fixture } = h;
  const expected = FF_PROFILES[expectProfile];
  const wh = expected.work_hours_ui;
  const meta = (extra) => ({ profile: expectProfile, distIndexSha256, ...extra });
  const root = `/orgs/${org}`;
  const settingsUrl = `${root}/settings/organization`;
  const reset = async (whState) => { await fetch(`${base}/__ff_reset${whState ? `?wh=${whState}` : ''}`); };
  const short = (locale) => (locale === 'en' ? 'en' : 'zh-CN');

  const isFeature = (row) => row.path.startsWith(`/api/v1/orgs/${org}/work-hours`) || (row.path === `/api/v1/orgs/${org}/settings/org` && row.body && typeof row.body === 'object' && 'working_hours' in row.body);
  const writes = (rows) => rows.filter((row) => row.method !== 'GET');
  const settingsWrites = (rows) => rows.filter((row) => row.path === `/api/v1/orgs/${org}/settings/org` && row.method !== 'GET');
  const shared = (rows) => [...new Set(rows.filter((row) => row.method === 'GET' && !isFeature(row)).map((row) => row.path))].sort();
  const brief = (row) => ({ method: row.method, path: row.path, search: row.search, ...(row.body !== undefined ? { body: row.body } : {}), ...(row.status ? { status: row.status } : {}), ...(row.unexpected ? { unexpected: true } : {}) });
  const settingsWritePath = `/api/v1/orgs/${org}/settings/org`;
  /** Key-order-independent form for body comparison. */
  const canon = (value) => (Array.isArray(value) ? value.map(canon)
    : value && typeof value === 'object' ? Object.fromEntries(Object.keys(value).sort().map((key) => [key, canon(value[key])]))
    : value);
  const timeoutPatch = { session_timeout_seconds: 90 };
  /**
   * The complete non-GET set of a phase: every row finished, none unexpected, and
   * exactly the allowed method/path/search/status/body list (count included).
   * Failed, unexpected and unfinished rows stay visible in the check output.
   */
  function checkWrites(id, phase, rows, allowed) {
    const nonGet = writes(rows);
    check(`${id} ${phase}: unfinished non-GET rows`, nonGet.filter((row) => row.body === undefined || row.status === undefined).map(brief), []);
    check(`${id} ${phase}: unexpected non-GET rows`, nonGet.filter((row) => row.unexpected).map(brief), []);
    check(`${id} ${phase}: complete non-GET set (${allowed.length} allowed)`,
      nonGet.map((row) => canon({ method: row.method, path: row.path, search: row.search, status: row.status ?? null, body: row.body ?? null })),
      allowed.map((row) => canon({ method: 'PUT', path: settingsWritePath, search: '', ...row })));
  }
  /** Bounded observation window after a positive settle, then wait for in-flight bodies. */
  async function observe(from) {
    await pause(600);
    const deadline = Date.now() + 3000;
    while (writes(ledger.slice(from)).some((row) => row.body === undefined) && Date.now() < deadline) await pause(50);
    return ledger.slice(from);
  }

  const navWorkHours = `[...document.querySelectorAll('nav a')].filter(a => (a.getAttribute('href') || '').includes('/work-hours'))`;
  const anyWorkHoursLink = `document.querySelectorAll('a[href*="/work-hours"]').length`;
  const settingsReady = (locale) => `(() => {
    const heading = [...document.querySelectorAll('h1,h2,h3')].some(e => e.textContent.trim() === ${quote(tr(locale, 'settings.panel.organization.title'))});
    const time = [...document.querySelectorAll('input')].some(i => i.value === '02:00');
    return heading && time;
  })()`;
  const switchSel = `document.querySelector('button[role="switch"][aria-labelledby="work-hours-switch-label"]')`;
  const workReady = locale => `location.hash === '#work-hours' &&
    document.querySelector('#settings-heading')?.textContent === ${quote(tr(locale, 'settings.nav.workHours'))} &&
    Boolean(${switchSel}?.getClientRects().length)`;
  const button = (label, scope = 'document') => `[...${scope}.querySelectorAll('button')].find(b => b.textContent.trim() === ${quote(label)})`;
  const openDialog = `document.querySelector('[role="dialog"][data-state="open"]')`;
  const textIn = (text) => `document.body.textContent.includes(${quote(text)})`;
  const whDialogTexts = (locale) => [tr(locale, 'settings.organization.disableDialog.title'), tr(locale, 'workHours.eligibilityEditor.title')];

  beginCase(`FF-BUILD-${expectProfile}`, 'the dist under test is the build whose [features] line matches the expected profile');
  const log = readBuildLog(buildLog, expectProfile);
  check('build log [features] line matches the expected profile', log.matches, true);
  current(h).buildLog = log;
  endCase();
  if (!log.matches) throw new Error(`build log does not match --expect-profile ${expectProfile}: ${log.line}`);

  // ---------------------------------------------------------------- Settings ▸ Organization
  for (const locale of ['en', 'zh-CN']) {
    for (const [width, height] of [[1440, 900], [390, 844]]) {
      const id = `FF-${wh ? 'ON' : 'OFF'}-SETTINGS-${short(locale)}-${width}`;
      beginCase(id, `${expectProfile}: Settings ▸ Organization Work Hours UI ${wh ? 'present' : 'absent'}`);
      await reset();
      const from = ledger.length;
      const page = await openPage(`${base}${settingsUrl}`, { init: `${seedLocale(locale)}\n${chineseNavigator}`, width, height });
      check(`${id} settled on Organization heading and fixture values`, await waitTrue(page, settingsReady(locale), `${id} settle`), true);
      const workLink = `document.querySelector('a[href="${settingsUrl}#work-hours"]')`;
      check(`${id} dedicated Work Hours destination`, await evaluate(page, `Boolean(${workLink})`), wh);
      if (wh) {
        await clickSrc(page, workLink);
        check(`${id} Work Hours pane`, await waitTrue(page, workReady(locale), 'Work Hours'), true);
      }
      const rows = await observe(from);
      check(`${id} Work Hours nav link ${wh ? 'present' : 'absent'}`, (await evaluate(page, `${navWorkHours}.length`)) > 0, wh);
      check(`${id} operating heading ${wh ? 'present' : 'absent'}`, await evaluate(page, textIn(tr(locale, 'settings.organization.operating.heading'))), wh);
      check(`${id} operating-controls ${wh ? 'present' : 'absent'}`, await evaluate(page, `Boolean(document.querySelector('[data-testid="operating-controls"]'))`), wh);
      check(`${id} Work Hours switch ${wh ? 'present' : 'absent'}`, await evaluate(page, `Boolean(${switchSel})`), wh);
      check(`${id} eligibility Edit ${wh ? 'present' : 'absent'}`, await evaluate(page, `Boolean(${button(tr(locale, 'settings.organization.operating.editEligibility'))})`), wh);
      if (!wh) {
        check(`${id} no /work-hours link anywhere`, await evaluate(page, anyWorkHoursLink), 0);
        check(`${id} no Work Hours dialog copy in the document (portals included)`, await evaluate(page, `[${whDialogTexts(locale).map(quote).join(',')}].some(t => document.body.textContent.includes(t))`), false);
        check(`${id} no open dialog`, await evaluate(page, `Boolean(${openDialog})`), false);
      }
      check(`${id} feature-specific requests`, rows.filter(isFeature).map(brief), []);
      check(`${id} settings writes`, settingsWrites(rows).map(brief), []);
      check(`${id} unexpected writes`, writes(rows).map(brief), []);
      check(`${id} shared reads observed (nonvacuous)`, shared(rows).includes(`/api/v1/orgs/${org}/settings`), true);
      current(h).shared = shared(rows);
      await capture(page, `${id}`, meta({ locale, viewport: `${width}x${height}`, state: 'settings-organization' }));
      await closePage(page);
      endCase();
    }
  }

  // ---------------------------------------------------------------- direct + legacy URLs
  const urls = [
    { n: 'overview', path: `${root}/work-hours` },
    { n: 'wakes', path: `${root}/work-hours?view=wakes` },
    { n: 'detail', path: `${root}/work-hours/dev_agent` },
    { n: 'schedule', path: `${root}/schedule` },
  ];
  const region = (locale, detail) => `document.querySelector('[role="region"][aria-label="${detail
    ? (locale === 'en' ? 'Schedule reconciliation table' : '计划来源核对表')
    : (locale === 'en' ? 'Work Hours roster table' : '工时智能体列表')}"]')`;
  for (const locale of ['en', 'zh-CN']) {
    for (const { n, path } of urls) {
      const id = `FF-${wh ? 'ON' : 'OFF'}-URL-${short(locale)}-${n}`;
      beginCase(id, `${expectProfile}: ${path} ${wh ? 'renders Work Hours' : 'uses the existing not-found route'}`);
      await reset();
      const from = ledger.length;
      const page = await openPage(`${base}${path}`, { init: `${seedLocale(locale)}\n${chineseNavigator}` });
      if (!wh) {
        const notFound = `Boolean([...document.querySelectorAll('main a[href="/"]')].find(a => a.textContent.trim() === ${quote(tr(locale, 'shell.notFound.goHome'))}))`;
        check(`${id} not-found body settled`, await waitTrue(page, notFound, `${id} not-found`), true);
        const before = await evaluate(page, `({ href: location.href, length: history.length })`);
        const rows = await observe(from);
        const after = await evaluate(page, `({ href: location.href, length: history.length })`);
        check(`${id} location unchanged (no redirect)`, after, before);
        check(`${id} location is the requested URL`, after.href, `${base}${path}`);
        check(`${id} no Work Hours region`, await evaluate(page, `Boolean(${region(locale, false)}) || Boolean(${region(locale, true)})`), false);
        check(`${id} no /work-hours link anywhere`, await evaluate(page, anyWorkHoursLink), 0);
        check(`${id} feature-specific requests`, rows.filter(isFeature).map(brief), []);
        check(`${id} unexpected writes`, writes(rows).map(brief), []);
      } else {
        const ready = n === 'overview' ? `Boolean(${region(locale, false)})`
          : n === 'detail' ? `Boolean(${region(locale, true)})`
          : textIn('Reviewed 3 PRs — «raw» summary.');
        check(`${id} Work Hours ${n} rendered`, await waitTrue(page, ready, `${id} ready`), true);
        const rows = await observe(from);
        if (n === 'schedule') check(`${id} legacy redirect to the Wakes view`, await evaluate(page, `location.pathname + location.search`), `${root}/work-hours?view=wakes`);
        else check(`${id} location kept`, await evaluate(page, `location.href`), `${base}${path}`);
        const read = n === 'overview' ? `/api/v1/orgs/${org}/teams` : n === 'detail' ? `/api/v1/orgs/${org}/work-hours/next-wakes` : `/api/v1/orgs/${org}/work-hours`;
        check(`${id} existing page read observed`, rows.some((row) => row.method === 'GET' && row.path === read), true);
        check(`${id} unexpected writes`, writes(rows).map(brief), []);
      }
      await capture(page, id, meta({ locale, viewport: '1440x900', url: path }));
      await closePage(page);
      endCase();
    }
  }

  // Reload and wait for the NEW document, so a settle check cannot pass on the old one.
  // A dirty form raises the existing unsaved-changes beforeunload prompt; it is
  // accepted here and reported to the caller.
  async function reload(page) {
    let prompted = false;
    const loaded = cdp.waitFor('Page.loadEventFired', { sessionId: page.sessionId });
    const dialog = cdp.waitFor('Page.javascriptDialogOpening', { sessionId: page.sessionId, timeout: 5000 })
      .then(async (params) => { prompted = params.type; await cdp.send('Page.handleJavaScriptDialog', { accept: true }, page.sessionId); })
      .catch(() => undefined);
    await cdp.send('Page.reload', { ignoreCache: true }, page.sessionId);
    await loaded;
    await Promise.race([dialog, pause(0)]);
    return prompted;
  }

  // Type into the session-timeout input through real input events.
  async function typeTimeout(page, value) {
    await clickSrc(page, `document.querySelector('input[type="number"][min="1"]')`);
    await evaluate(page, `(() => { const i = document.querySelector('input[type="number"][min="1"]'); i.select(); return true; })()`);
    await cdp.send('Input.insertText', { text: value }, page.sessionId);
    await pause(200);
  }

  if (expectProfile === 'production') {
    // -------------------------------------------------------------- FF-OFF-SAVE: unrelated Save works
    {
      const id = 'FF-OFF-SAVE-en-1440';
      beginCase(id, 'production: general Organization Save is one PUT without working_hours; readback preserves stored Work Hours');
      await reset();
      const page = await openPage(`${base}${settingsUrl}`, { init: `${seedLocale('en')}\n${chineseNavigator}` });
      check(`${id} settled`, await waitTrue(page, settingsReady('en'), `${id} settle`), true);
      await typeTimeout(page, '90');
      check(`${id} save bar shown`, await waitTrue(page, `Boolean(${button(tr('en', 'settings.organization.saveBar.save'))})`, 'save bar'), true);
      // Record whether the general "Saved" banner is ever inserted (from the
      // mutation records themselves, so a transient insertion is not missed).
      await evaluate(page, `(() => { window.__ffSaved = false; const saved = ${quote(tr('en', 'settings.organization.saved'))}; new MutationObserver((records) => { for (const r of records) for (const n of r.addedNodes) if ((n.textContent || '').includes(saved)) window.__ffSaved = true; }).observe(document.body, { subtree: true, childList: true }); return true; })()`);
      const from = ledger.length;
      await clickSrc(page, button(tr('en', 'settings.organization.saveBar.save')));
      check(`${id} save settled (save bar cleared, no error)`, await waitTrue(page, `!${button(tr('en', 'settings.organization.saveBar.save'))} && !document.querySelector('[data-owner-notice]')`, 'save settle'), true);
      const rows = await observe(from);
      const put = settingsWrites(rows);
      checkWrites(id, 'save', rows, [{ status: 200, body: timeoutPatch }]);
      check(`${id} body keys (timeout only)`, Object.keys(put[0]?.body || {}).sort(), ['session_timeout_seconds']);
      check(`${id} body session_timeout_seconds`, put[0]?.body?.session_timeout_seconds, 90);
      check(`${id} no working_hours in the body`, 'working_hours' in (put[0]?.body || {}), false);
      // Observations, not assertions: the existing org re-sync effect resets the
      // general save state when the response differs from the loaded data
      // (identical on the pre-flag base, WH on). The settled success above is
      // the save-bar clear without an error.
      current(h).generalSavedBanner = { insertedDuringSave: await evaluate(page, 'window.__ffSaved'), visibleAfterSettle: await evaluate(page, textIn(tr('en', 'settings.organization.saved'))) };
      check(`${id} feature-specific requests`, rows.filter(isFeature).map(brief), []);
      current(h).saveLedger = rows.map(brief);
      await capture(page, `${id}-after-save`, meta({ locale: 'en', viewport: '1440x900', state: 'after-save' }));
      // Readback: the same phase continues through a reload of the Organization page.
      await reload(page);
      check(`${id} readback settled`, await waitTrue(page, settingsReady('en'), 'readback settle'), true);
      check(`${id} readback timeout field`, await evaluate(page, `document.querySelector('input[type="number"][min="1"]').value`), '90');
      const all = await observe(from);
      checkWrites(id, 'save+readback', all, [{ status: 200, body: timeoutPatch }]);
      check(`${id} save+readback: feature-specific requests (incl. GET /work-hours*)`, all.filter(isFeature).map(brief), []);
      check(`${id} stored working_hours preserved (fixture evidence only)`, fixture.state.org.working_hours, fixture.initial.org.working_hours);
      await capture(page, `${id}-readback`, meta({ locale: 'en', viewport: '1440x900', state: 'readback' }));
      await closePage(page);
      endCase();
    }

    // -------------------------------------------------------------- FF-OFF-SAVE-ERR: general error ownership
    {
      const id = 'FF-OFF-SAVE-ERR-en-1440';
      beginCase(id, 'production: timeout save shows the localized owner failure and 422 detail; stored state unchanged');
      await reset();
      const page = await openPage(`${base}${settingsUrl}?settingsFixture=error`, { init: `${seedLocale('en')}\n${chineseNavigator}` });
      check(`${id} settled`, await waitTrue(page, settingsReady('en'), `${id} settle`), true);
      await typeTimeout(page, '90');
      await waitTrue(page, `Boolean(${button(tr('en', 'settings.organization.saveBar.save'))})`, 'save bar');
      const from = ledger.length;
      await clickSrc(page, button(tr('en', 'settings.organization.saveBar.save')));
      const failure = tr('en', 'owners.save.failed', {
        page: tr('en', 'owners.page.settings.organization'), computer: tr('en', 'owners.computer.thisComputer'), org,
      });
      const notice = `document.querySelector('[data-owner-notice="failed"]')`;
      check(`${id} localized failure shown`, await waitTrue(page, `${notice}?.firstElementChild?.textContent === ${quote(failure)}`, 'save failure'), true);
      const rows = await observe(from);
      checkWrites(id, 'save', rows, [{ status: 422, body: timeoutPatch }]);
      check(`${id} no working_hours in the body`, settingsWrites(rows).map((row) => 'working_hours' in (row.body || {})), [false]);
      check(`${id} save: feature-specific requests`, rows.filter(isFeature).map(brief), []);
      check(`${id} verbatim 422 detail`, await evaluate(page, `${notice}?.lastElementChild?.textContent`), FIXTURE_DETAIL);
      check(`${id} stored state unchanged`, fixture.state, fixture.initial);
      await capture(page, id, meta({ locale: 'en', viewport: '1440x900', state: 'save-error' }));
      current(h).unsavedPromptOnReload = await reload(page);
      check(`${id} readback settled`, await waitTrue(page, settingsReady('en'), 'readback'), true);
      check(`${id} readback timeout still unset`, await evaluate(page, `document.querySelector('input[type="number"][min="1"]').value`), '');
      const all = await observe(from);
      checkWrites(id, 'save+readback', all, [{ status: 422, body: timeoutPatch }]);
      check(`${id} save+readback: feature-specific requests (incl. GET /work-hours*)`, all.filter(isFeature).map(brief), []);
      check(`${id} readback: stored state unchanged`, fixture.state, fixture.initial);
      await closePage(page);
      endCase();
    }

    {
      const id = 'FF-OFF-SAVE-DREAMING-en-1440';
      beginCase(id, 'production: toggling dreaming saves only the three editable dreaming fields');
      await reset();
      const from = ledger.length;
      const page = await openPage(`${base}${settingsUrl}`, { init: `${seedLocale('en')}\n${chineseNavigator}` });
      const toggle = `[...document.querySelectorAll('h4')].find(h => h.textContent === ${quote(tr('en', 'settings.organization.dreaming.heading'))})?.nextElementSibling.querySelector('[role="switch"]')`;
      const save = button(tr('en', 'settings.organization.saveBar.save'));
      const expectedWrites = [{ status: 200, body: { dreaming: {
        enabled: false, schedule: { time: '02:00', timezone: 'UTC' }, catch_up_on_startup: false,
      } } }];
      check(`${id} enabled on load`, await waitTrue(page, `${settingsReady('en')} && ${toggle}?.getAttribute('aria-checked') === 'true'`, 'enabled'), true);
      await clickSrc(page, toggle);
      check(`${id} unsaved edit`, await waitTrue(page, `Boolean(${save}) && ${toggle}?.getAttribute('aria-checked') === 'false'`, 'toggle'), true);
      await clickSrc(page, save);
      check(`${id} save settled`, await waitTrue(page, `!${save} && !document.querySelector('[data-owner-notice]')`, 'save settle'), true);
      checkWrites(id, 'save', await observe(from), expectedWrites);
      await reload(page);
      check(`${id} disabled on readback`, await waitTrue(page, `${settingsReady('en')} && ${toggle}?.getAttribute('aria-checked') === 'false'`, 'readback'), true);
      checkWrites(id, 'save+readback', await observe(from), expectedWrites);
      await capture(page, id, meta({ locale: 'en', viewport: '1440x900', state: 'dreaming-disabled' }));
      await closePage(page);
      endCase();
    }

    // -------------------------------------------------------------- FF-OFF-KB
    {
      const id = 'FF-OFF-KB-en-1440';
      beginCase(id, 'production: Knowledge has no Compose action and no POST /kb');
      await reset();
      const from = ledger.length;
      const page = await openPage(`${base}${root}/kb`, { init: `${seedLocale('en')}\n${chineseNavigator}` });
      check(`${id} KB page settled`, await waitTrue(page, textIn(tr('en', 'kb.pageTitle')), 'kb settle'), true);
      const rows = await observe(from);
      check(`${id} no Compose action`, await evaluate(page, `Boolean(${button(tr('en', 'kb.composeButton'))})`), false);
      check(`${id} no POST /kb`, rows.filter((row) => row.method === 'POST' && row.path === `/api/v1/orgs/${org}/kb`).map(brief), []);
      await capture(page, id, meta({ locale: 'en', viewport: '1440x900', state: 'kb' }));
      await closePage(page);
      endCase();
    }

    // -------------------------------------------------------------- FF-PROD-TASKATTR (THR-390 PR9)
    // task_attributes_ui is on in production since PR9: the same card and one
    // attributes GET as the local FF-ON-TASKATTR case.
    {
      const id = 'FF-PROD-TASKATTR-en-1440';
      beginCase(id, 'production: task detail shows the Attributes card with one attributes GET (flag on since PR9)');
      await reset();
      const from = ledger.length;
      const page = await openPage(`${base}${root}/tasks/${FF_TASK_ID}`, { init: `${seedLocale('en')}\n${chineseNavigator}` });
      check(`${id} task detail settled`, await waitTrue(page, textIn(tr('en', 'tasks.rail.heading')), 'task detail settle'), true);
      check(`${id} card settled`, await waitTrue(page, textIn(tr('en', 'tasks.attributes.card.noDefs')), 'card settle'), true);
      const rows = await observe(from);
      check(`${id} Attributes card present`, await evaluate(page, "Boolean(document.querySelector('[data-testid=task-attributes-card]'))"), true);
      check(`${id} attributes GET count`, rows.filter((row) => row.path === `/api/v1/orgs/${org}/tasks/${FF_TASK_ID}/attributes`).length, 1);
      check(`${id} no attribute writes`, rows.filter((row) => row.method !== 'GET' && /\/attributes/.test(row.path)).map(brief), []);
      await capture(page, id, meta({ locale: 'en', viewport: '1440x900', state: 'task-detail' }));
      await closePage(page);
      endCase();
    }
  }

  if (expectProfile === 'local') {
    // -------------------------------------------------------------- FF-ON-SAVE-SWITCH
    {
      const id = 'FF-ON-SAVE-SWITCH-en-1440';
      beginCase(id, 'local: enabling the Work Hours switch saves a working_hours-only PUT; readback checked; schedules preserved');
      await reset('disabled');
      const page = await openPage(`${base}${settingsUrl}#work-hours`, { init: `${seedLocale('en')}\n${chineseNavigator}` });
      check(`${id} settled with the switch off`, await waitTrue(page, `${workReady('en')} && ${switchSel}?.getAttribute('aria-checked') === 'false'`, `${id} settle`), true);
      const from = ledger.length;
      await clickSrc(page, switchSel);
      check(`${id} saved banner`, await waitTrue(page, textIn(tr('en', 'settings.organization.workHoursSaved')), 'wh banner'), true);
      const rows = await observe(from);
      checkWrites(id, 'save', rows, [{ status: 200, body: { working_hours: { enabled: true } } }]);
      check(`${id} no confirmation dialog on enable`, await evaluate(page, `Boolean(${openDialog})`), false);
      await reload(page);
      check(`${id} readback switch checked`, await waitTrue(page, `${switchSel}?.getAttribute('aria-checked') === 'true'`, 'readback'), true);
      const { enabled: _enabled, ...schedules } = fixture.state.org.working_hours;
      const { enabled: _initial, ...initialSchedules } = fixture.initial.org.working_hours;
      check(`${id} schedules preserved (fixture evidence only)`, schedules, initialSchedules);
      checkWrites(id, 'save+readback', await observe(from), [{ status: 200, body: { working_hours: { enabled: true } } }]);
      await capture(page, id, meta({ locale: 'en', viewport: '1440x900', state: 'switch-enabled-readback' }));
      await closePage(page);
      endCase();
    }

    // -------------------------------------------------------------- FF-ON-SAVE-ELIG
    {
      const id = 'FF-ON-SAVE-ELIG-zh-CN-390';
      const locale = 'zh-CN';
      beginCase(id, 'local: eligibility edit → review → confirm saves working_hours.agents only (zh-CN, 390)');
      await reset();
      const page = await openPage(`${base}${settingsUrl}#work-hours`, { init: `${seedLocale(locale)}\n${chineseNavigator}`, width: 390, height: 844 });
      check(`${id} settled`, await waitTrue(page, workReady(locale), `${id} settle`), true);
      const edit = button(tr(locale, 'settings.organization.operating.editEligibility'));
      await clickSrc(page, edit);
      check(`${id} editor open`, await waitTrue(page, `Boolean(${openDialog}) && ${openDialog}.textContent.includes(${quote(tr(locale, 'workHours.eligibilityEditor.title'))})`, 'editor'), true);
      await pause(500); // let the Radix open animation settle before pointer input
      await clickSrc(page, `[...${openDialog}.querySelectorAll('button')].find(b => b.textContent.includes('dev_agent'))`);
      await pause(200);
      await clickSrc(page, button(tr(locale, 'workHours.dialog.reviewImpact'), openDialog));
      check(`${id} impact preview shown`, await waitTrue(page, `Boolean(${button(tr(locale, 'workHours.dialog.confirmSave'), openDialog)})`, 'preview'), true);
      const from = ledger.length;
      await clickSrc(page, button(tr(locale, 'workHours.dialog.confirmSave'), openDialog));
      check(`${id} zh-CN saved banner`, await waitTrue(page, textIn(tr(locale, 'settings.organization.workHoursSaved')), 'banner'), true);
      check(`${id} dialog closed`, await waitTrue(page, `!${openDialog}`, 'dialog closed'), true);
      await pause(500);
      const focused = await evaluate(page, `(() => { const a = document.activeElement; return { tag: a?.tagName, text: (a?.textContent || '').trim().slice(0, 40), isEdit: a === ${edit} }; })()`);
      // Recorded, not asserted: after a confirmed eligibility save the existing
      // dialog leaves focus on <body> (identical on the pre-flag base build).
      current(h).focusAfterClose = focused;
      const rows = await observe(from);
      checkWrites(id, 'save', rows, [{ status: 200, body: { working_hours: { agents: { mode: 'all', include: [], exclude: ['support_bot', 'dev_agent'] } } } }]);
      await capture(page, id, meta({ locale, viewport: '390x844', state: 'eligibility-saved' }));
      await closePage(page);
      endCase();
    }

    // -------------------------------------------------------------- FF-ON-SAVE-ERR
    {
      const id = 'FF-ON-SAVE-ERR-en-1440';
      beginCase(id, 'local: disable → confirm with a 422 shows the raw Work Hours detail; stored state unchanged; switch stays on');
      await reset();
      const page = await openPage(`${base}${settingsUrl}?settingsFixture=error#work-hours`, { init: `${seedLocale('en')}\n${chineseNavigator}` });
      check(`${id} settled with the switch on`, await waitTrue(page, `${workReady('en')} && ${switchSel}?.getAttribute('aria-checked') === 'true'`, `${id} settle`), true);
      await clickSrc(page, switchSel);
      check(`${id} disable confirmation open`, await waitTrue(page, `Boolean(${openDialog}) && ${openDialog}.textContent.includes(${quote(tr('en', 'settings.organization.disableDialog.title'))})`, 'confirm'), true);
      await pause(500); // let the Radix open animation settle before pointer input
      const from = ledger.length;
      await clickSrc(page, button(tr('en', 'settings.organization.disableDialog.confirm'), openDialog));
      check(`${id} Work Hours alert shows the raw detail`, await waitTrue(page, `[...document.querySelectorAll('[role="alert"]')].some(a => a.textContent === ${quote(FIXTURE_DETAIL)})`, 'wh alert'), true);
      const rows = await observe(from);
      checkWrites(id, 'save', rows, [{ status: 422, body: { working_hours: { enabled: false } } }]);
      check(`${id} switch remains on`, await evaluate(page, `${switchSel}?.getAttribute('aria-checked')`), 'true');
      check(`${id} stored state unchanged`, fixture.state, fixture.initial);
      await capture(page, id, meta({ locale: 'en', viewport: '1440x900', state: 'wh-save-error' }));
      await closePage(page);
      endCase();
    }

    // -------------------------------------------------------------- FF-ON-TASKATTR (THR-390 PR7)
    {
      const id = 'FF-ON-TASKATTR-en-1440';
      beginCase(id, 'local: task detail shows the Attributes card with one attributes GET');
      await reset();
      const from = ledger.length;
      const page = await openPage(`${base}${root}/tasks/${FF_TASK_ID}`, { init: `${seedLocale('en')}\n${chineseNavigator}` });
      check(`${id} task detail settled`, await waitTrue(page, textIn(tr('en', 'tasks.rail.heading')), 'task detail settle'), true);
      check(`${id} card settled`, await waitTrue(page, textIn(tr('en', 'tasks.attributes.card.noDefs')), 'card settle'), true);
      const rows = await observe(from);
      check(`${id} Attributes card present`, await evaluate(page, "Boolean(document.querySelector('[data-testid=task-attributes-card]'))"), true);
      check(`${id} attributes GET count`, rows.filter((row) => row.path === `/api/v1/orgs/${org}/tasks/${FF_TASK_ID}/attributes`).length, 1);
      check(`${id} no attribute writes`, rows.filter((row) => row.method !== 'GET' && /\/attributes/.test(row.path)).map(brief), []);
      await capture(page, id, meta({ locale: 'en', viewport: '1440x900', state: 'task-detail' }));
      await closePage(page);
      endCase();
    }
  }

  // ---------------------------------------------------------------- FLAG01 (THR-390 PR8)
  // Tasks list attribute filters: off in production (attr_* in the
  // URL is ignored and never sent, no clause controls); on in local.
  const attrOn = expected.task_attributes_ui;
  for (const width of [1440, 390]) {
    const id = `FLAG01-tasks-${expectProfile}-en-${width}`;
    beginCase(id, `${expectProfile}: Tasks list attribute filters ${attrOn ? 'present' : 'absent'}; attr_* ${attrOn ? 'sent' : 'never sent'}`);
    const from = ledger.length;
    const page = await openPage(`${base}${root}/tasks?attr_min=effort%3D3&attr_set=ready`, { init: `${seedLocale('en')}\n${chineseNavigator}`, width, height: width === 390 ? 844 : 900 });
    await waitTrue(page, `document.body.innerText.includes(${quote(tr('en', 'tasks.page.title'))})`, `${id} settle`);
    await pause(1200);
    const roots = ledger.slice(from).filter((row) => row.path === `/api/v1/orgs/${org}/tasks/roots`);
    check(`${id} roots requested`, roots.length > 0, true);
    check(`${id} list rendered (no error boundary)`, await evaluate(page, `Boolean(document.querySelector('[data-testid="tasks-page-header"]'))`), true);
    check(`${id} attr_* ${attrOn ? 'sent by ordinary owners' : 'never sent'}`, roots.some((row) => row.search.includes('attr_')), attrOn);
    check(`${id} attribute chips`, await evaluate(page, `Boolean(document.querySelector('[data-testid="tasks-attr-chips"]'))`), attrOn);
    await capture(page, id, meta({ locale: 'en', viewport: `${width}x${width === 390 ? 844 : 900}`, state: 'tasks-attr-flag' }));
    await closePage(page);
    endCase();
  }
}

function current(h) {
  return h.currentCase();
}
