// Built SPA only. HR_PLAYWRIGHT_ROOT is Playwright's index.js. HR_CHROME_PATH
// selects an installed browser. Run with a fresh --out directory per capture.
import assert from 'node:assert/strict';
import { mkdirSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { createServer, findDist } from './harness.mjs';

const { chromium } = (await import(process.env.HR_PLAYWRIGHT_ROOT)).default;
const out = process.argv[process.argv.indexOf('--out') + 1];
assert(process.argv.includes('--out') && out);
mkdirSync(out, { recursive: true });
const revision = 'sha256:' + 'a'.repeat(64);
const changed = 'sha256:' + 'b'.repeat(64);
const pair = (queue_workers, host_global_session_cap) => ({ queue_workers, host_global_session_cap });
const usage = (busy_tasks, task_sessions, total_sessions) => ({ busy_tasks, task_sessions, total_sessions });
const initial = {
  live_apply_supported: true, active: pair(6, 13), usage: usage(6, 6, 11), safety_cap: null,
  running_at_daemon_start: pair(6, 13), running_provenance: 'startup',
  next_start: pair(6, 13), persisted_yaml: pair(null, null), revision,
  environment_shadowed: [], environment_warning: null, warnings: [],
  effective_admission_cap: 13, effective_admission_reason: 'host',
  producer_envelope: 13, producer_components: {
    task_workers: 6, thread_workers: 4, dream_workers: 1, wake_workers: 1, schedule_workers: 1,
  },
  restart_required: false, restart_pending: false,
  guidance: { queue_workers: '4–6', host_global_session_cap: '11–13', enforced: false },
  authorization: 'Local operator; daemon bearer required. Bearer authorization cannot be attributed to a verified person.',
};
const saved = (w, h) => ({ next_start: pair(w, h), persisted_yaml: pair(w, h) });
const applied = (w, h) => ({
  ...initial, ...saved(w, h), active: pair(w, h), effective_admission_cap: h, revision: changed,
  producer_components: { ...initial.producer_components, task_workers: w },
  producer_envelope: JSON.rawJSON(String(BigInt(w) + 7n)),
});
const pending = { ...initial, ...saved(8, 13) };
const path = '/api/v1/orgs/alpha/settings/daemon-capacity';
const faults = [];
let response, traffic = 0;
const writes = [];
const server = await createServer({ root: findDist(), api: [
  { path: '/api/v1/auth/bootstrap', method: 'GET', json: { token: 'synthetic' } },
  { path: '/api/v1/orgs', method: 'GET', json: { orgs: [{ slug: 'alpha', root: '/synthetic' }] } },
  { path: '/api/v1/metrics', method: 'GET', json: {} },
  { path: '/api/v1/orgs/alpha/identities', method: 'GET', json: { identities: [] } },
  { path: '/api/v1/orgs/alpha/settings', method: 'GET', json: { org: {}, system: {} } },
  { path: '/api/v1/orgs/alpha/dashboard/summary', method: 'GET', json: { counts: {}, recent_tasks: [], agents: [] } },
  { path, handler: async (req, res) => {
    const invoke = response;
    if (req.method === 'PUT') {
      let raw = '';
      for await (const part of req) raw += part;
      const { rationale, ...body } = JSON.parse(raw);
      writes.push({ body, ifMatch: req.headers['if-match'], authorized: !!req.headers.authorization,
        reasonMatches: rationale === why, laterReason: rationale === newer });
    } else if (req.method !== 'GET') faults.push('method');
    const reply = await invoke(req.method);
    if (!reply) return res.destroy();
    res.writeHead(reply.status ?? 200, { 'content-type': 'application/json' });
    res.end(JSON.stringify(reply.body));
  } },
  { path: /^\/api\//, handler(req, res) {
    faults.push(req.method + ' ' + req.url.split('?')[0]);
    res.writeHead(599); res.end();
  } },
] });
// Isolate every exchange. A closed reused HTTP/1 socket can cause a browser
// to retransmit a single fetch before response headers arrive. Keep both
// browser and wire counters, including on an actual dropped response.
server.server.maxRequestsPerSocket = 1;
server.server.on('request', () => traffic++);
server.server.on('upgrade', (_, socket) => { faults.push('upgrade'); socket.destroy(); });
const browser = await chromium.launch({ executablePath: process.env.HR_CHROME_PATH });
const why = 'fixture-' + crypto.randomUUID();
const newer = 'later-' + crypto.randomUUID();
const ok = body => ({ body });
const hold = () => Promise.withResolvers();
const shots = {};
const labels = [];
const route = server.url + '/orgs/alpha/settings/daemon-capacity';

// Reopen by mouse and press once on real Keep focus. Observe the event at
// capture, before either the document listener or the dialog can dismiss.
async function escapeOnReopen(p, review) {
  const pressed = hold();
  await p.exposeFunction('escapeOnKeep', () => pressed.resolve(p.keyboard.press('Escape')));
  await review.scrollIntoViewIfNeeded();
  const box = await review.boundingBox();
  await p.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
  await p.mouse.down();
  await review.evaluate(button => {
    const trace = { keys: [], returns: 0 };
    let start, frames = 0;
    const elapsed = () => performance.now() - start;
    const listeners = new AbortController();
    const options = { capture: true, signal: listeners.signal };
    button.addEventListener('click', event => {
      start = performance.now();
      trace.click = event.isTrusted && event.detail === 1;
      requestAnimationFrame(function tick() {
        frames++;
        if (!trace.keys.length && !listeners.signal.aborted) requestAnimationFrame(tick);
      });
    }, options);
    window.addEventListener('focusin', event => {
      if (event.target.id === 'capacity-keep' && !trace.focus) {
        trace.focus = { trusted: event.isTrusted, ms: elapsed(), frames };
        window.escapeOnKeep();
      }
      if (event.target === button) trace.returns++;
    }, options);
    window.addEventListener('keydown', event => {
      if (event.key !== 'Escape') return;
      const dialog = event.target.closest('.capacity-compare[role=dialog]');
      trace.keys.push({ trusted: event.isTrusted, ms: elapsed(), frames, repeat: event.repeat,
        target: event.target.id, focused: event.target === document.activeElement,
        open: dialog?.dataset.state === 'open', visible: event.target.checkVisibility({ visibilityProperty: true })
          && !!dialog?.checkVisibility({ visibilityProperty: true }),
        pointer: dialog && getComputedStyle(dialog).pointerEvents });
    }, options);
    window.finishEscapeTrace = () => { listeners.abort(); return trace; };
    // Align the mouse release to the start of a real frame. No frame wait
    // or Playwright actionability check between click, focus and Escape.
    return new Promise(requestAnimationFrame);
  });
  await p.mouse.up();
  await Promise.race([pressed.promise, p.waitForTimeout(2000).then(() => { throw new Error('Keep never focused'); })]);
  const closed = await p.locator('.capacity-compare').waitFor({ state: 'detached', timeout: 1500 })
    .then(() => true, error => { if (error.name !== 'TimeoutError') throw error; return false; });
  if (closed) await p.waitForSelector('#capacity-review:focus');
  const restored = await review.evaluate(button => button === document.activeElement);
  const trace = await p.evaluate(() => window.finishEscapeTrace());
  console.log('reopen Escape', JSON.stringify({ ...trace, closed, restored }));
  assert.equal(trace.keys.length, 1);
  const [key] = trace.keys;
  assert(trace.click && trace.focus?.trusted && key.trusted && !key.repeat);
  assert(key.focused && key.target === 'capacity-keep' && key.open && key.visible);
  assert(trace.focus.ms >= 0 && key.ms >= trace.focus.ms && !trace.focus.frames && !key.frames,
    'missed focused pre-frame interval');
  assert(closed, 'one focused pre-frame Escape must dismiss comparison');
  assert(restored && trace.returns === 1, 'restore Review focus once');
}

async function exercise(width, locale, theme, crossing, enter, composition) {
  const tag = [width, locale === 'en' ? 'en' : 'zh', theme].join('-');
  const ctx = await browser.newContext({
    viewport: { width, height: width === 390 ? 844 : 900 }, serviceWorkers: 'block',
    reducedMotion: theme === 'dark' ? 'reduce' : 'no-preference', hasTouch: true,
  });
  await ctx.route('**/*', r => {
    if (new URL(r.request().url()).origin === server.url) return r.continue();
    faults.push('egress'); return r.abort();
  });
  const p = await ctx.newPage();
  p.setDefaultTimeout(3200);
  let clientPuts = 0, requestsIssued = 0, socketEvents = 0;
  p.on('request', r => { requestsIssued++; if (r.method() === 'PUT') clientPuts++; });
  p.on('websocket', socket => {
    socketEvents++;
    socket.on('framesent', () => socketEvents++);
    socket.on('close', () => socketEvents++);
  });
  p.on('pageerror', () => faults.push('pageerror'));
  await p.addInitScript(({ locale, theme }) => {
    localStorage.setItem('happyranch.ui.locale', locale);
    localStorage.setItem('happyranch.theme', theme);
  }, { locale, theme });
  const id = name => p.locator('#capacity-' + name);
  const workers = id('workers'), cap = id('cap'), reason = id('reason'), apply = id('apply');
  const wait = name => id(name).waitFor({ state: 'visible' });
  const show = async (snapshot = initial) => {
    response = () => ok(snapshot);
    await p.goto(route);
    await wait('workers');
  };
  const note = label => { labels.push(tag + '-' + label); console.log(tag, label); };
  const shot = async label => {
    await p.mouse.move(2, 3);
    await p.evaluate(() => document.fonts.ready);
    // Measure settled feedback colors, including pointer departure.
    await p.waitForTimeout(300);
    const name = tag + '-' + label;
    const bounds = await p.evaluate(() => {
      const scope = document.querySelector('[role=dialog]') ?? document.querySelector('#settings-pane');
      return [...scope.querySelectorAll('input,textarea,button,label,p,th,td,h2,strong,span')].filter(e => {
        if (!e.getClientRects().length) return false;
        const r = e.getBoundingClientRect();
        if (r.left < -1 || r.right > innerWidth + 1 || e.scrollWidth > e.clientWidth + 1 && e.clientWidth > 0) return true;
        let scrollable = false;
        for (let n = e.parentElement; n && n !== document.body; n = n.parentElement) {
          const b = n.getBoundingClientRect(), css = getComputedStyle(n);
          if (['hidden','clip'].includes(css.overflowX) && (r.left < b.left - 1 || r.right > b.right + 1)) return true;
          if (['auto','scroll'].includes(css.overflowY)) scrollable = true;
          if (!scrollable && ['hidden','clip'].includes(css.overflowY)
            && (r.top < b.top - 1 || r.bottom > b.bottom + 1)) return true;
        }
        return false;
      }).map(e => e.id || e.tagName);
    });
    assert.deepEqual(bounds, [], name + ' clipping');
    shots[name] = await p.evaluate(() => {
      const metrics = {};
      for (const el of document.querySelectorAll('#settings-heading,#settings-scope,#settings-pane form, .capacity-card,.capacity-row,.capacity-row label,.capacity-row p,#capacity-workers-active,#capacity-cap-active,.capacity-stepper,#capacity-effect,#capacity-apply,#capacity-cancel,#capacity-pending,#capacity-refresh,#capacity-reason-help,#capacity-count,#capacity-receipt,#capacity-file,.capacity-actions,#capacity-activate,#capacity-replace,#capacity-reason,.capacity-stepper button,.capacity-stepper input')) {
        const r = el.getBoundingClientRect(), css = getComputedStyle(el);
        const row = el.closest('.capacity-row')?.querySelector('input')?.id;
        const key = el.id || [row, el.tagName, el.className].filter(Boolean).join('.');
        metrics[key] = { rect: [r.x, r.y, r.width, r.height],
          ...Object.fromEntries('padding margin gap fontFamily fontSize fontWeight lineHeight color backgroundColor borderRadius boxShadow letterSpacing borderTop borderBottom borderLeft borderRight outline outlineOffset transitionDuration'.split(' ').map(k => [k, css[k]])) };
      }
      return metrics;
    });
    await p.screenshot({ path: join(out, name + '.png'), mask: await reason.count() && await reason.inputValue() ? [reason, id('draft-reason')] : [], maskColor: "gray" });
    note(label);
  };
  try {
    const valid = async (w, h, expected) => {
      assert.equal(await workers.inputValue(), String(w));
      assert.equal(await cap.inputValue(), String(h));
      if (expected !== undefined) assert(await reason.inputValue() === expected, 'reason equality');
    };
    const rejected = (status, code) => ({ status, body: { detail: { code, artifact_state: 'unknown' } } });
    const pendingPut = async (latest = initial) => {
      const put = hold(), started = hold();
      response = method => {
        if (method !== 'PUT') return ok(latest);
        started.resolve();
        return put.promise;
      };
      await apply.click();
      await Promise.race([started.promise, p.waitForTimeout(1500).then(() => { throw new Error('missing PUT'); })]);
      return put;
    };
    const generalLink = p.locator('.settings-row[href$="/settings/organization"]').first();
    const hidden = () => p.waitForSelector('#capacity-workers', { state: 'detached' });
    const uncertain = rejected(503, 'config_publication_uncertain');
    // F3: a different request can renew the editing context with no
    // Capacity request in flight. Exercise the real metrics retry, and
    // hold both bootstrap and the following Capacity read independently.
    const renew = async changedOwner => {
      const retry = p.waitForResponse(r => r.url().endsWith('/metrics') && r.status() === 200);
      const started = hold(), resume = hold();
      await p.route('**/api/v1/metrics', r => r.fulfill({ status: 401, json: {} }), { times: 1 });
      await p.route('**/api/v1/auth/bootstrap', async r => {
        started.resolve();
        await resume.promise;
        await r.fulfill({ json: { token: changedOwner ? crypto.randomUUID() : 'synthetic' } });
      }, { times: 1 });
      await p.evaluate(() => dispatchEvent(new Event('visibilitychange')));
      await Promise.race([started.promise, p.waitForTimeout(2000).then(() => { throw new Error('missing bootstrap'); })]);
      const during = await privateView();
      resume.resolve();
      await (await retry).finished();
      return during;
    };
    const privateView = () => p.evaluate(() => ({
      editor: !!document.querySelector('#capacity-workers,#capacity-reason,#capacity-draft-reason'),
      actions: !!document.querySelector('#capacity-apply,#capacity-ack,#capacity-review,#capacity-check,#capacity-activate'),
      dialog: !!document.querySelector('[role=dialog]'),
    }));
    const withheld = { editor: false, actions: false, dialog: false };
    // Observe a single trusted Enter gesture, including browser default
    // actions after focus moves. Never record field contents or headers.
    const checkEnter = async (start, snapshot) => {
      const previous = crossing ? 1 : 0;
      const counts = () => [clientPuts, writes.length - start];
      const direct = enter === 'workers' || enter === 'cap';
      const from = direct ? enter : enter === 'review' ? 'review' : enter === 'apply' ? 'workers-plus' : 'keep';
      const to = enter === 'review' ? 'keep' : enter === 'apply' ? 'apply' : 'workers';
      const repeat = !direct && enter !== 'released';
      const expected = crossing ? newer : why;
      response = method => method === 'PUT' ? rejected(422, 'unexpected') : ok(snapshot);
      if (from !== 'keep') await id(from).focus();
      await p.waitForSelector('#capacity-' + from + ':focus');
      assert.deepEqual(counts(), [previous, previous]);
      await p.evaluate(() => {
        window.enterTrace = [];
        for (const type of ['keydown', 'focusin', 'click', 'submit', 'keyup']) {
          window.addEventListener(type, e => window.enterTrace.push({
            type, id: e.target.id, trusted: e.isTrusted, repeat: e.repeat,
            focused: document.activeElement.id, submitter: e.submitter?.id, ms: Math.round(performance.now()),
          }), true);
        }
      });
      await p.keyboard.down('Enter');
      if (repeat) {
        if (enter === 'apply') await apply.focus();
        await p.waitForSelector('#capacity-' + to + ':focus');
        await p.waitForTimeout(460);
        assert.deepEqual(counts(), [previous, previous]);
        assert.equal(await apply.isEnabled(), snapshot !== pending && enter !== 'review');
        await p.keyboard.down('Enter');
      }
      await p.keyboard.up('Enter');
      const released = counts();
      await p.waitForTimeout(200);
      const events = await p.evaluate(() => window.enterTrace);
      console.log(tag, crossing ?? 'draft', enter, JSON.stringify({ events, released, settled: counts() }));
      const keys = events.filter(e => e.type === 'keydown' || e.type === 'keyup');
      assert(events.every(e => e.trusted));
      assert.deepEqual(keys.map(e => e.type), repeat ? ['keydown', 'keydown', 'keyup'] : ['keydown', 'keyup']);
      assert(!keys[0].repeat && keys[0].id === 'capacity-' + from && keys[0].focused === keys[0].id);
      if (repeat) {
        assert(keys[1].repeat && keys[1].id === 'capacity-' + to && keys[1].focused === keys[1].id);
        assert(events.slice(1, events.indexOf(keys[1])).some(e => e.type === 'focusin' && e.id === keys[1].id));
      }
      assert.deepEqual([released, counts()], [[previous, previous], [previous, previous]], 'Enter must not send');
      assert.deepEqual(events.filter(e => e.type === 'click' || e.type === 'submit').map(e => e.id),
        direct ? [] : ['capacity-' + from]);
      if (enter === 'review') {
        assert(await id('draft-reason').textContent() === expected);
        await p.keyboard.press('Escape');
        await p.waitForSelector('#capacity-review:focus');
      } else if (from === 'keep') await p.waitForSelector('#capacity-workers:focus');
      await valid(9, 15, expected);
      assert.equal(await id('ack').count(), 0);
      if (snapshot === pending || enter === 'review') {
        assert(await apply.isDisabled());
        if (snapshot === pending) {
          for (const name of ['activate', 'replace']) assert.equal(await id(name).getAttribute('aria-pressed'), 'false');
        }
        return;
      }
      assert(await apply.isEnabled());
      await confirmApply(snapshot, counts, previous);
    };
    const expectedWrite = snapshot => ({ body: { ...pair(9, 15), apply_live: true,
      expected_active: snapshot.active, expected_saved: snapshot.next_start },
      ifMatch: '"' + snapshot.revision + '"', authorized: true, reasonMatches: !crossing, laterReason: !!crossing });
    const confirmApply = async (snapshot, counts, previous, pointer = false) => {
      const result = { ...applied(9, 15), revision: 'sha256:' + 'c'.repeat(64) };
      const methods = [];
      response = method => { methods.push(method); return ok(result); };
      const read = p.waitForRequest(r => new URL(r.url()).pathname === path && r.method() === 'GET');
      if (pointer) await apply.click();
      else await apply.press('Enter');
      assert(!!(await read).headers().authorization);
      await id('outcome').filter({ hasText: locale === 'en' ? 'Applied and saved' : '已生效并保存' }).waitFor();
      await valid(9, 15);
      assert(await apply.isDisabled());
      assert.deepEqual(methods, ['PUT', 'GET']);
      assert.deepEqual(counts(), [previous + 1, previous + 1]);
      assert.deepEqual(writes.at(-1), expectedWrite(snapshot));
      console.log(tag, enter, pointer ? 'deliberate pointer Apply' : 'deliberate keyboard Apply', methods, counts(), '9/15 confirmed');
    };
    // Keep a real Chromium composition open through keyup. A raw key
    // omits the text event, while committing first exercises ordinary Enter.
    const checkComposition = async start => {
      const { field, mode } = composition;
      const counts = () => [clientPuts, writes.length - start];
      response = method => method === 'PUT' ? rejected(422, 'unexpected') : ok(initial);
      await id('keep').press('Enter');
      await p.waitForSelector('#capacity-workers:focus');
      await valid(9, 15, why);
      assert(await apply.isEnabled());
      const input = id(field);
      await input.focus();
      await input.evaluate(el => {
        el.setSelectionRange(el.value.length - 1, el.value.length);
        const events = [];
        window.compositionTrace = () => events.map(({ event, focused }) => ({
          type: event.type, id: event.target.id, trusted: event.isTrusted, focused,
          key: event.key, code: event.keyCode, composing: event.isComposing,
          prevented: event.defaultPrevented, submitter: event.submitter?.id,
        }));
        for (const type of ['compositionstart', 'compositionupdate', 'compositionend', 'beforeinput',
          'input', 'keydown', 'keypress', 'keyup', 'focusin', 'click', 'submit']) {
          window.addEventListener(type, event => events.push({ event, focused: document.activeElement.id }), true);
        }
      });
      const trace = () => p.evaluate(() => window.compositionTrace());
      const cdp = await ctx.newCDPSession(p);
      const text = field === 'workers' ? '9' : '5';
      const commit = () => cdp.send('Input.insertText', { text });
      await cdp.send('Input.imeSetComposition', { text, selectionStart: 1, selectionEnd: 1 });
      const editing = await trace();
      assert(editing.some(e => e.type === 'compositionstart' && e.trusted));
      assert(editing.some(e => e.type === 'input' && e.trusted && e.composing));
      assert(!editing.some(e => e.type === 'compositionend'));
      if (mode === 'committed') await commit();
      await valid(9, 15, why);
      assert(await apply.isEnabled() && await input.evaluate(el => el === document.activeElement));
      assert.deepEqual(counts(), [0, 0]);
      if (mode === 'raw') {
        const key = { key: 'Enter', code: 'Enter', windowsVirtualKeyCode: 13 };
        await cdp.send('Input.dispatchKeyEvent', { ...key, type: 'rawKeyDown' });
        await cdp.send('Input.dispatchKeyEvent', { ...key, type: 'keyUp' });
      } else await p.keyboard.press('Enter');
      const released = counts();
      await p.waitForTimeout(200);
      const events = await trace();
      const settled = counts();
      if (settled[1]) assert.deepEqual(writes[start], expectedWrite(initial));
      console.log(tag, field, mode, JSON.stringify({ events, released, settled, paired: !!settled[1] }));
      const keys = events.filter(e => e.type === 'keydown' || e.type === 'keyup');
      assert.deepEqual(keys.map(e => e.type), ['keydown', 'keyup']);
      assert(keys.every(e => e.trusted && e.key === 'Enter' && e.id === 'capacity-' + field && e.focused === e.id));
      assert(keys.every(e => e.composing === (mode !== 'committed')));
      if (mode === 'active') {
        assert(!keys[0].prevented);
        assert(events.some(e => e.type === 'keypress' && e.trusted && e.composing && !e.prevented));
      }
      if (mode === 'raw') assert(!events.some(e => e.type === 'keypress'));
      assert.equal(events.some(e => e.type === 'compositionend'), mode === 'committed');
      assert.deepEqual([released, settled], [[0, 0], [0, 0]], 'editing must not send');
      assert(!events.some(e => e.type === 'click' || e.type === 'submit'));
      if (mode !== 'committed') await commit();
      const completed = await trace();
      console.log(tag, field, mode, 'completion', JSON.stringify(completed.slice(events.length)));
      assert.equal(completed.filter(e => e.type === 'compositionend').length, 1);
      await valid(9, 15, why);
      assert(await input.evaluate(el => el === document.activeElement));
      assert.equal(await id('ack').count(), 0);
      assert(await apply.isEnabled());
      assert.deepEqual(counts(), [0, 0]);
      await confirmApply(initial, counts, 0, field === 'cap');
    };
    if (enter && !crossing) {
      const snapshot = enter === 'pending' ? pending : initial;
      const start = writes.length;
      await show(snapshot);
      await valid(6, 13);
      await workers.fill(enter === 'apply' ? '8' : '9');
      await cap.fill('15');
      await reason.fill(why);
      await reason.press('Enter');
      assert(await reason.inputValue() === why + '\n');
      await reason.press('Backspace');
      if (snapshot === pending) {
        await id('replace').click();
        await id('ack').check();
      }
      assert(await apply.isEnabled());
      if (['held', 'pending', 'review', 'composition'].includes(enter)) {
        let warned = false;
        p.once('dialog', d => { warned = d.type() === 'beforeunload'; return d.accept(); });
        const read = p.waitForRequest(r => new URL(r.url()).pathname === path && r.method() === 'GET');
        await p.reload();
        assert(warned && !!(await read).headers().authorization);
        await wait('review');
        await valid(9, 15, why);
        assert(await apply.isDisabled());
        if (enter !== 'review') await id('review').click();
      }
      if (composition) await checkComposition(start);
      else await checkEnter(start, snapshot);
      note('draft-Enter-' + (composition ? composition.field + '-' + composition.mode : enter));
      return;
    }
    // Use a fresh context for each sent write. Observe the wire before
    // renewing through metrics, then separate B's reads from A's review.
    if (crossing) {
      const start = writes.length;
      const reads = [];
      p.on('request', request => {
        if (request.method() === 'GET' && new URL(request.url()).pathname === path) {
          reads.push(!!request.headers().authorization);
        }
      });
      await show();
      await valid(6, 13);
      await p.evaluate(() => {
        const original = sessionStorage.getItem('happyranch.token');
        window.matchesInitialOwner = () => !!original && original === sessionStorage.getItem('happyranch.token');
      });
      const matches = () => p.evaluate(() => window.matchesInitialOwner());
      assert(await matches());
      await workers.fill('8');
      await reason.fill(why);
      const put = await pendingPut();
      const overlap = hold();
      const counts = n => {
        assert.deepEqual(reads, Array(n).fill(true));
        assert.deepEqual([clientPuts, writes.length - start], [1, 1]);
      };
      const gate = p.locator('[role=alertdialog][data-owner-gate]');
      const held = async (status, phase) => {
        await generalLink.press('Enter');
        await gate.locator('[data-owner-gate-default]:focus').waitFor();
        if (status === 'unknown') await gate.locator('[data-owner-status]:not([data-owner-status=pending])').waitFor();
        const decision = [await gate.getAttribute('data-owner-gate'),
          await gate.locator('[data-owner-status]').getAttribute('data-owner-status')];
        console.log(tag, crossing, phase, decision, { original: await matches(), reads: reads.length, puts: clientPuts });
        assert.deepEqual(decision, ['hold', status], crossing + ' ' + phase);
        const text = await gate.innerText();
        assert(!/save failed|not been sent|nothing was sent|保存失败|尚未发送|未发送/i.test(text));
        if (status === 'unknown') assert(/is unknown|结果未知/.test(text));
        assert(!text.includes(why) && !text.includes(newer));
        assert.equal(await gate.getByRole('button').count(), 1);
        await p.keyboard.press('Escape');
        assert(await gate.isVisible());
        await gate.locator('[data-owner-gate-default]').click();
        await gate.waitFor({ state: 'detached' });
        assert.equal(p.url(), route);
      };
      const refresh = async reply => {
        response = () => reply;
        const read = p.waitForResponse(r => new URL(r.url()).pathname === path && r.request().method() === 'GET');
        await id('refresh').click();
        const result = await read;
        assert.equal(result.status(), reply.status ?? 200);
        await result.finished();
        await p.waitForSelector('#capacity-refresh:enabled');
      };
      try {
        counts(1);
        assert(writes[start].reasonMatches && writes[start].authorized);
        assert.deepEqual(writes[start].body, { ...pair(8, 13), apply_live: true,
          expected_active: pair(6, 13), expected_saved: pair(6, 13) });
        await workers.fill('9');
        await cap.fill('15');
        await reason.fill(newer);
        await held('pending', 'sent');
        assert.deepEqual(await renew(true), withheld);
        assert(!(await matches()));
        await refresh(rejected(503, 'unavailable'));
        assert.deepEqual(await privateView(), withheld);
        await held('pending', 'failed-read');
        counts(2);
        response = () => overlap.promise;
        const issued = p.waitForRequest(r => new URL(r.url()).pathname === path && r.method() === 'GET');
        await id('refresh').click();
        await issued;
        const settled = crossing === 'loss'
          ? p.waitForEvent('requestfailed', r => r.method() === 'PUT')
          : p.waitForResponse(r => r.request().method() === 'PUT' && r.status() === (crossing === 'late' ? 200 : 503))
            .then(r => r.finished());
        put.resolve(crossing === 'loss' ? null : crossing === 'late' ? ok(applied(8, 13)) : uncertain);
        await settled;
        await held('unknown', 'settled');
        overlap.resolve(ok(applied(8, 13)));
        await p.waitForSelector('#capacity-refresh:enabled');
        assert.deepEqual(await privateView(), withheld);
        counts(3);
        await refresh(ok(applied(7, 14)));
        assert(!(await matches()));
        await valid(7, 14);
        assert(await workers.isDisabled() && await cap.isDisabled());
        assert.equal(await p.locator('#capacity-reason,#capacity-draft-reason,#capacity-review,#capacity-ack,#capacity-apply,#capacity-submitted').count(), 0);
        const visible = await p.locator('body').innerText();
        assert(!visible.includes(why) && !visible.includes(newer));
        await held('unknown', 'other-owner');
        counts(4);
        await renew(false);
        assert(await matches());
        assert.deepEqual(await privateView(), withheld);
        response = () => ok(crossing === 'uncertain' ? pending : applied(8, 13));
        await id('refresh').click();
        await wait('review');
        await valid(9, 15, newer);
        await wait('checked');
        assert.match(await id('submitted').innerText(), /8.*13/);
        assert(!/Applied and saved|已生效并保存/.test(await id('outcome').innerText()));
        assert(await apply.isDisabled() && await id('cancel').isDisabled());
        await held('unknown', 'matching-read');
        counts(5);
        await id('review').click();
        await p.waitForSelector('#capacity-keep:focus');
        assert.deepEqual(await p.locator('.capacity-compare tbody td').allTextContents(),
          ['9', crossing === 'uncertain' ? '6' : '8', '8', '15', '13', '13']);
        assert(await id('draft-reason').textContent() === newer);
        if (enter) {
          await checkEnter(start, applied(8, 13));
          note('F3-sent-loss-Enter-' + enter);
          return;
        }
        await id('keep').click();
        await valid(9, 15, newer);
        assert.equal(await id('ack').count(), 0);
        await id('cancel').click();
        await generalLink.click();
        await p.waitForURL(/settings\/organization/);
        counts(5);
        note('F3-sent-' + crossing + '-reviewed-General');
      } finally {
        put.resolve(uncertain);
        overlap.resolve(ok(initial));
      }
      return;
    }
    await show();
    assert.equal(await workers.getAttribute('inputmode'), 'numeric');
    assert.equal(await p.locator('label[for=capacity-workers]').innerText(), locale === 'en' ? 'Tasks at once' : '同时运行的任务数');
    assert.equal(await p.locator('label[for=capacity-cap]').innerText(), locale === 'en' ? 'Total sessions' : '会话总数');
    assert(await apply.isDisabled());
    await shot('idle');
    const start = writes.length;
    const rects = () => p.locator('.capacity-stepper button,.capacity-stepper input').evaluateAll(els =>
      els.map(e => { const { x, y, width, height } = e.getBoundingClientRect(); return [x, y, width, height]; }));
    const baseline = await rects();
    assert.equal(baseline.length, 6);
    const tap = async i => {
      const [x, y, w, h] = baseline[i];
      await p.touchscreen.tap(x + w / 2, y + h / 2);
      await p.waitForTimeout(70);
      assert.deepEqual(await rects(), baseline);
    };
    await tap(2); await tap(2);
    assert.equal(await workers.inputValue(), '8');
    assert.equal(await cap.inputValue(), '13');
    assert.match(await id('effect').innerText(), /8.*(5.*13|13.*5)/s);
    await shot('fit');
    response = () => ok({ ...initial, usage: usage(8, 6, 13) });
    await id('refresh').click();
    await id('effect').filter({ hasText: '15' }).waitFor();
    assert.match(await id('effect').innerText(), /6.*(7.*13|13.*7).*15/s);
    await shot('limited');
    await tap(5); await tap(5);
    assert.equal(await cap.inputValue(), '15');
    assert.match(await id('effect').innerText(), /8.*(7.*15|15.*7)/s);
    await cap.blur();
    assert.equal(await reason.inputValue(), '');
    await shot('total');
    const current = locale === 'en' ? 'In effect · ' : '生效中 · ';
    const leading = {};
    for (const [key, text] of [['workers-active', current + '6'], ['cap-active', current + '13'], ['count', '0 / 1,000']]) {
      assert(await id(key).isVisible(), key);
      assert.equal(await id(key).innerText(), text);
      const { fontSize, lineHeight, rect } = shots[tag + '-total']['capacity-' + key];
      leading[key] = [fontSize, lineHeight, rect[3]];
    }
    assert.deepEqual(leading, {
      'workers-active': ['13px', '18.85px', 18.84375],
      'cap-active': ['13px', '18.85px', 18.84375],
      count: ['13px', '18.85px', 18.84375],
    }, tag + ' current labels and reason counter');
    await id('cancel').click();
    assert.equal(await workers.inputValue(), '6');
    assert.equal(await cap.inputValue(), '13');
    assert.equal(writes.length, start);
    note('stationary-cancel');

    if (tag === '1440-en-light') {
      await show(pending);
      await workers.fill('9');
      await cap.fill('15');
      await reason.fill(why);
      await id('replace').click();
      await id('ack').check();
      assert.equal(await id('replace').getAttribute('aria-pressed'), 'true');
      assert(await id('ack').isChecked() && await apply.isEnabled());

      const fresh = hold();
      let reads = 0, warned = false;
      response = method => { if (method === 'GET') reads++; return fresh.promise; };
      p.once('dialog', dialog => { warned = dialog.type() === 'beforeunload'; return dialog.accept(); });
      const requested = p.waitForRequest(r => new URL(r.url()).pathname === path && r.method() === 'GET');
      await p.reload({ waitUntil: 'domcontentloaded' });
      assert(!!(await requested).headers().authorization, 'authorized recovery read');
      await p.getByText('Loading daemon capacity…').waitFor();
      assert(warned);
      assert.equal(await p.locator('#capacity-reason,#capacity-workers,#capacity-review').count(), 0);
      fresh.resolve(ok(pending));
      const review = id('review');
      const unresolved = async () => {
        await wait('review');
        await valid(9, 15, why);
        assert(await id('outcome').getByText(/Draft recovered/).isVisible());
        assert(await apply.isDisabled() && await id('cancel').isDisabled());
        assert.equal(await p.locator('#capacity-ack,#capacity-activate,#capacity-replace').count(), 0);
        assert.deepEqual([reads, clientPuts, writes.length], [1, 0, start]);
      };
      await unresolved();
      await review.press('Enter');
      await p.waitForSelector('#capacity-keep:focus');
      assert.deepEqual(await p.locator('.capacity-compare tbody td').allTextContents(), ['9', '6', '8', '15', '13', '13']);
      assert(await id('draft-reason').textContent() === why);
      await shot('recovered-comparison');
      await p.keyboard.press('Escape');
      await p.waitForSelector('.capacity-compare', { state: 'detached' });
      await p.waitForSelector('#capacity-review:focus');
      await unresolved();
      try {
        await escapeOnReopen(p, review);
      } finally {
        await unresolved();
        note('recovered-unresolved-9-15-reason-no-consent-no-put');
      }
      await review.click();
      await id('keep').click();
      await valid(9, 15, why);
      for (const name of ['activate', 'replace']) assert.equal(await id(name).getAttribute('aria-pressed'), 'false');
      assert(await apply.isDisabled());
      assert.equal(await id('ack').count(), 0);
      await id('cancel').click();
      assert.deepEqual([clientPuts, writes.length], [0, start]);
      note('focused-reopen-escape');
      await show();
    }
    const confirm = async () => {
      await id('outcome').filter({ hasText: locale === 'en' ? 'Applied and saved' : '已生效并保存' }).waitFor();
    };
    const reload = async () => {
      await p.reload();
      await wait('workers');
    };
    const switchMounted = async () => {
      await reason.focus();
      const before = traffic, issued = requestsIssued, events = socketEvents;
      await p.evaluate(() => {
        const e = document.activeElement;
        e.setSelectionRange(1, 5);
        window.sameFocus = () => document.activeElement === e && e.selectionStart === 1 && e.selectionEnd === 5;
      });
      for (const value of [locale === 'en' ? 'zh-CN' : 'en', locale]) {
        await p.evaluate(next => {
          const key = 'happyranch.ui.locale';
          localStorage.setItem(key, next);
          dispatchEvent(new StorageEvent('storage', { key, newValue: next, storageArea: localStorage }));
        }, value);
        await p.waitForFunction(lang => document.documentElement.lang === lang, value);
        await p.waitForTimeout(80);
        assert(await p.evaluate(() => window.sameFocus()), 'focus and selection after switch');
        await valid(8, 15, why);
        assert.equal(traffic, before);
        assert.equal(requestsIssued, issued);
        assert.equal(socketEvents, events);
      }
    };
    const send = async (result, action, expected, after = result) => {
      const index = writes.length;
      response = method => method === 'PUT' ? ok(result) : ok(after);
      await apply.click();
      await confirm();
      assert.equal(writes.length, index + 1);
      assert.deepEqual(writes[index].body, { ...result.active, apply_live: true, expected_active: expected.active,
        expected_saved: expected.next_start, ...(action && { pending_action: action, confirm_pending: true }) });
      assert.equal(writes[index].ifMatch, '"' + expected.revision + '"');
      assert(writes[index].authorized);
    };
    await workers.focus();
    await p.keyboard.press('Shift+Tab');
    await p.keyboard.press('Space');
    await valid(5, 13);
    assert(await id('workers-minus').evaluate(e => e.matches(':focus-visible')));
    await p.keyboard.press('Tab');
    await p.keyboard.press('Tab');
    await p.keyboard.press('Enter');
    await valid(6, 13);
    await workers.fill('8');
    await cap.fill('15');
    await reason.fill(why);
    await switchMounted();
    const gate = hold();
    const next = applied(8, 15);
    response = method => method === 'PUT' ? gate.promise : ok(next);
    const priorRequests = clientPuts;
    assert(await apply.isEnabled());
    await apply.evaluate(e => e.form.requestSubmit());
    await p.waitForTimeout(120);
    assert.deepEqual([clientPuts, writes.length], [priorRequests, start], 'form submission is not Apply');
    await apply.evaluate(e => { e.click(); e.click(); e.form.requestSubmit(); });
    await id('outcome').filter({ hasText: locale === 'en' ? 'Applying changes' : '正在应用' }).waitFor();
    await p.waitForTimeout(120);
    assert.equal(writes.length, start + 1);
    await switchMounted();
    await shot('submitting');
    await reason.fill(newer);
    gate.resolve(ok(next));
    await confirm();
    await valid(8, 15, newer);
    assert(await apply.isDisabled());
    assert.deepEqual(writes[start], { body: { ...pair(8, 15), apply_live: true, expected_active: pair(6, 13),
      expected_saved: pair(6, 13) }, ifMatch: '"' + revision + '"', authorized: true, reasonMatches: true, laterReason: false });
    assert.equal(writes.length, start + 1);
    assert.equal(clientPuts, priorRequests + 1);
    await shot('newer');
    await reload();
    await valid(8, 15, newer);
    assert(await apply.isDisabled());
    await id('review').click();
    await id('replace-draft').click();
    await reload();
    assert.equal(await reason.count(), 0);
    note('mounted-switch-single-pair-reason-only-reload');

    await show(pending);
    await shot('pending');
    await cap.fill('15');
    await reason.fill(why);
    assert(await apply.isDisabled());
    await id('replace').click();
    assert(await apply.isDisabled());
    await id('ack').check();
    assert(await apply.isEnabled());
    await reason.fill(newer);
    assert(await apply.isDisabled());
    await id('ack').check();
    await cap.fill('14');
    assert(await apply.isDisabled());
    await id('cancel').click();
    await valid(6, 13);
    await wait('pending');
    await cap.fill('15');
    await reason.fill(why);
    await id('replace').click();
    await id('ack').check();
    await send(applied(6, 15), 'replace', pending);
    await show(pending);
    await id('activate').click();
    await reason.fill(why);
    await id('ack').check();
    const active = { ...applied(8, 13), revision };
    await send(active, 'activate', pending);
    note('pending-both-actions');

    await show(pending);
    await id('activate').click();
    await reason.fill(why);
    await id('ack').check();
    response = method => method === 'PUT'
      ? { status: 409, body: { detail: { code: 'stale_revision', latest: active } } } : ok(active);
    await apply.click();
    await wait('check');
    await shot('conflict');
    await workers.fill('9');
    await cap.fill('15');
    await reason.fill(newer);
    await reload();
    await valid(9, 15, newer);
    await shot('recovered');
    assert(await apply.isDisabled());
    await id('review').focus();
    await p.keyboard.press('Enter');
    await wait('keep');
    await shot('review');
    await p.keyboard.press('Escape');
    await p.waitForFunction(() => document.activeElement?.id === 'capacity-review');
    await valid(9, 15, newer);
    await id('review').click();
    await id('keep').click();
    await valid(9, 15, newer);
    await send(applied(9, 15), null, active);
    assert(writes.at(-1).laterReason);
    note('same-revision-conflict-final');

    const waiting = hold();
    response = () => waiting.promise;
    await p.goto(route, { waitUntil: 'domcontentloaded' });
    await p.getByText(locale === 'en' ? 'Loading daemon capacity…' : '正在加载容量设置…').waitFor();
    await shot('loading');
    waiting.resolve({ status: 503, body: {} });
    await wait('refresh');
    await shot('failure');
    response = () => ok(initial);
    await id('refresh').click();
    await wait('workers');
    await valid(6, 13);
    for (const [name, body] of [
      ['empty', {}], ['readonly', { ...initial, authorization: 'read-only' }],
      ['legacy', { ...initial, live_apply_supported: undefined }],
      ['partial', { ...initial, safety_cap: undefined }],
      ['override', { ...pending, environment_shadowed: ['queue_workers'], next_start: pair(6, 13) }],
    ]) {
      response = () => ok(body);
      await p.goto(route);
      await wait('refresh');
      assert.equal(await workers.count(), 0);
      assert.equal(await apply.count(), 0);
      await shot(name);
    }
    await show({ ...initial, usage: null });
    await shot('unknown');
    assert(!/\d/.test(await id('effect').innerText()));
    await show();
    await workers.fill('4');
    assert.match(await id('effect').innerText(), /6.*3/s);
    await shot('task-drain');
    await id('cancel').click();
    await show({ ...initial, usage: usage(6, 6, 12) });
    await cap.fill('10');
    await shot('drain');
    assert.match(await id('effect').innerText(), /12.*9/s);
    for (const [name, w, h, busy, tasks, total, expected] of [
      ['sessions12', 6, 10, 6, 6, 12, /12.*9/s], ['sessions10', 6, 10, 6, 6, 10, /10.*9/s],
      ['sessions9', 6, 10, 6, 6, 9, /9.*(one|1)/s], ['tasks6', 4, 13, 6, 6, 10, /6.*3/s],
      ['tasks4', 4, 13, 4, 4, 8, /4.*3/s], ['tasks3', 4, 13, 3, 3, 7, /3.*(one|1)/s],
      ['five', 8, 13, 6, 6, 11, /8.*(5.*13|13.*5)/s],
      ['seven', 8, 13, 8, 6, 13, /6.*(7.*13|13.*7).*15/s],
      ['explicit15', 8, 15, 8, 6, 13, /8.*(7.*15|15.*7)/s],
    ]) {
      await show({ ...applied(w, h), usage: usage(busy, tasks, total) });
      assert.match(await id('effect').innerText(), expected);
      await shot(name);
    }
    await show({ ...initial, usage: usage(4, 4, 4), effective_admission_cap: 4, safety_cap: 4 });
    await cap.fill('15');
    assert.doesNotMatch(await id('effect').innerText(), /15/);
    await shot('fallback');
    await id('cancel').click();
    await show();
    await workers.fill('8');
    await reason.fill(why);
    const beforeChange = writes.length;
    await p.evaluate(() => sessionStorage.setItem('happyranch.token', 'changed-fixture'));
    await apply.click();
    await p.waitForSelector('#capacity-workers', { state: 'detached' });
    assert.equal(writes.length, beforeChange);
    note('authority-change-before-submit');
    // Detailed D fault matrix. All fixtures below supply observations, never
    // compute the answer from the request. Every retry needs another click.
    const fail = async (reply, latest) => {
      const sent = clientPuts;
      const index = writes.length;
      response = method => method === 'PUT' ? reply : ok(latest);
      await apply.click();
      await wait('check');
      console.log('PUT deltas at browser / server', clientPuts - sent, writes.length - index);
      assert.equal(clientPuts, sent + 1);
      assert.equal(writes.length, index + 1);
      assert(await apply.isDisabled());
      await id('check').click();
      await wait('review');
      assert.equal(writes.length, index + 1);
      assert(!/Applied and saved|已生效并保存/.test(await id('outcome').innerText()));
      await id('review').click();
      await wait('keep');
    };
    const edit = async () => {
      await show();
      await workers.fill('8');
      await reason.fill(why);
    };
    await edit();
    const late = hold();
    response = method => method === 'PUT' ? late.promise : ok(initial);
    await apply.click();
    await workers.fill('9');
    await cap.fill('15');
    await reason.fill(newer);
    late.resolve(rejected(503, 'config_publication_uncertain'));
    await wait('check');
    response = () => rejected(503, 'unavailable');
    await id('check').click();
    await id('outcome').filter({ hasText: locale === 'en' ? 'Could not refresh' : '无法刷新' }).waitFor();
    assert(await apply.isDisabled());
    await valid(9, 15, newer);
    await shot('failed-check');
    const partial = { ...pending, revision: changed };
    response = () => ok(partial);
    await id('check').click();
    await id('review').click();
    await wait('keep');
    const cells = await p.locator('[role=dialog] tbody td').allTextContents();
    assert.deepEqual(cells, ['9', '6', '8', '15', '13', '13']);
    await shot('saved-only');
    await id('keep').click();
    await valid(9, 15, newer);
    await id('replace').click();
    await id('ack').check();
    await send(applied(9, 15), 'replace', partial);
    note('saved-new-active-old-resolution');

    for (const [name, reply, latest] of [
      ['lost-before', null, initial],
      ['lost-after', null, applied(8, 13)],
      ['malformed-success', ok({ ...applied(8, 13), usage: undefined }), initial],
      ['mismatched-success', ok(partial), partial],
      ['unknown-audit', rejected(503, 'config_publication_uncertain'), applied(8, 13)],
      ['other-writer', rejected(409, 'stale_revision'), applied(7, 14)],
    ]) {
      await edit();
      await fail(reply, latest);
      await id('keep').click();
      await valid(8, latest.active.host_global_session_cap, why);
      if (name === 'lost-after' || name === 'unknown-audit') assert(await apply.isDisabled());
      else {
        if (name === 'mismatched-success') {
          await id('activate').click();
          await id('ack').check();
        }
        await send(applied(8, latest.active.host_global_session_cap), name === 'mismatched-success' ? 'activate' : null, latest);
      }
      note(name);
    }
    await edit();
    const rejectedPut = hold();
    response = () => rejectedPut.promise;
    await apply.click();
    await reason.fill(newer);
    rejectedPut.resolve(rejected(503, 'config_write_failed'));
    await id('outcome').locator('[role=alert]').waitFor();
    await valid(8, 13, newer);
    await send(applied(8, 13), null, initial);
    assert(writes.at(-1).laterReason);
    note('late-rejection-newer-reason');
    await edit();
    response = () => rejected(409, 'org_secret_content_refused');
    await apply.click();
    await id('outcome').locator('[role=alert]').filter({ hasText: locale === 'en' ? 'org secret' : '组织密钥' }).waitFor();
    assert(!await reason.inputValue());
    response = () => ok(initial);
    await reload();
    assert.equal(await reason.count(), 0);
    note('sensitive-refusal-clears');

    // This GET is issued while a PUT is in flight. Settle it after the
    // successful PUT and its independent readback have both arrived.
    await edit();
    const putGate = hold(), readGate = hold(), issued = hold();
    response = method => {
      if (method === 'PUT') return putGate.promise;
      issued.resolve();
      return readGate.promise;
    };
    await apply.click();
    await id('refresh').click();
    await Promise.race([issued.promise, p.waitForTimeout(1500).then(() => { throw new Error('missing overlapping read'); })]);
    response = () => ok(applied(8, 13));
    putGate.resolve(ok(applied(8, 13)));
    await confirm();
    readGate.resolve(ok(initial));
    await p.waitForTimeout(240);
    await valid(8, 13);
    await confirm();
    note('reordered-read-after-verified-write');

    // Change only the authenticated fixture during the delayed reload.
    await edit();
    const delayed = hold(), requested = hold();
    response = () => { requested.resolve(); return delayed.promise; };
    await p.reload({ waitUntil: 'domcontentloaded' });
    await Promise.race([requested.promise, p.waitForTimeout(1500).then(() => { throw new Error('reload missing read'); })]);
    assert.equal(await workers.count(), 0);
    await p.evaluate(() => sessionStorage.setItem('happyranch.token', 'another-fixture'));
    delayed.resolve(ok(initial));
    await wait('refresh');
    assert.equal(await reason.count(), 0);
    response = () => ok(initial);
    await id('refresh').click();
    await wait('workers');
    await valid(6, 13);
    assert.equal(await reason.count(), 0);
    await workers.fill('8');
    await reason.fill(why);
    response = () => rejected(403, 'remote_read_only');
    await p.reload();
    await wait('refresh');
    assert.equal(await workers.count(), 0);
    assert.equal(await reason.count(), 0);
    await shot('denied');
    note('changed-context-and-denied');

    await show();
    const putCount = writes.length, clientCount = clientPuts;
    for (const invalid of ['01', '0', '1.5', '1e2', '-1', '9007199254740993']) {
      await workers.fill(invalid);
      await reason.fill(why);
      await valid(invalid, 13, why);
      assert(await apply.isDisabled());
      await apply.evaluate(e => {
        e.form.requestSubmit();
        // Exercise the delegated guard even when native click() is disabled.
        e.dispatchEvent(new MouseEvent('click', { bubbles: true }));
      });
    }
    await p.waitForTimeout(120);
    assert.equal(clientPuts, clientCount);
    assert.equal(writes.length, putCount);
    const general = p.locator('.settings-row[href$="/settings/organization"]').first();
    await general.focus();
    await p.keyboard.press('Enter');
    await p.locator('[data-owner-gate-default]').click();
    await valid('9007199254740993', 13, why);
    await id('cancel').click();
    await workers.fill('8');
    await reason.fill(why);
    response = () => rejected(401, 'unauthorized');
    await apply.click();
    await p.waitForSelector('#capacity-workers', { state: 'detached' });
    assert.equal(writes.length, putCount + 1);
    note('invalid-and-single-send-401');
    await show();
    await p.evaluate(() => {
      const write = Storage.prototype.setItem;
      Storage.prototype.setItem = function(key, value) {
        if (key === 'happyranch.capacity.draft.v1') throw new DOMException('Unavailable');
        return write.call(this, key, value);
      };
    });
    await workers.fill('9');
    await reason.fill(newer);
    await valid(9, 13, newer);
    await id('outcome').filter({ hasText: locale === 'en' ? 'Keep this page open' : '保持页面打开' }).waitFor();
    assert(await p.evaluate(() => !dispatchEvent(new Event('beforeunload', { cancelable: true }))));
    await shot('memory-only');
    note('no-storage-warning');
    await id('cancel').click();
    // Exercise the transitions after the first receipt, not just the intermediate banner.
    const forbidden = rejected(403, 'remote_read_only');
    const stale = rejected(409, 'stale_revision');
    const latest = applied(7, 14);
    const missing = locale === 'en' ? 'Not set' : '未设置';
    const cleanStart = async (snapshot = initial) => {
      response = () => ok(snapshot);
      await p.goto(route + '?fixture=' + crypto.randomUUID());
      await wait('workers');
    };
    // F1/F7/F10: the second tap uses exactly the first coordinate. Check
    // actual click targets as well as both values and all viewport boxes.
    for (const [code, status] of [
      ['audit_failed', 503], ['invalid_settings_candidate', 422], ['config_write_failed', 503],
      ['quota', 0], ['quota-restored', 0],
    ]) {
      for (const [field, index, delta] of [
        ['workers', 2, 1], ['workers', 0, -1], ['cap', 5, 1], ['cap', 3, -1],
      ]) {
        await cleanStart();
        await p.evaluate(() => document.fonts.ready);
        await workers.fill('8');
        await reason.fill(why);
        const alert = id('outcome').locator('[role=alert]');
        if (status) {
          response = () => rejected(status, code);
          await apply.click();
          await alert.waitFor();
          assert((await alert.innerText()).trim());
        } else {
          await p.evaluate(() => {
            const write = Storage.prototype.setItem;
            window.restoreStorage = () => { Storage.prototype.setItem = write; };
            Storage.prototype.setItem = function(key, value) {
              if (key === 'happyranch.capacity.draft.v1') throw new DOMException('QuotaExceededError');
              return write.call(this, key, value);
            };
          });
        }
        if (code === 'quota-restored') {
          await workers.fill('7');
          await workers.fill('8');
          await alert.waitFor();
          await p.evaluate(() => {
            window.restoreStorage();
            // A disappearing warning can clamp a scrolled viewport.
            for (let el = document.querySelector('#capacity-panel'); el; el = el.parentElement) {
              if (getComputedStyle(el).overflowY === 'auto') el.scrollTop = el.scrollHeight;
            }
          });
        }
        const key = 'fixed-' + code + '-' + field + (delta > 0 ? '-plus' : '-minus');
        const puts = [clientPuts, writes.length];
        await valid(8, 13, why);
        const boxes = await rects();
        assert.equal(boxes.length, 6);
        const [x, y, w, h] = boxes[index];
        const button = 'capacity-' + field + (delta > 0 ? '-plus' : '-minus');
        const values = i => field === 'workers' ? [8 + i * delta, 13] : [8, 13 + i * delta];
        await p.evaluate(() => {
          window.presses = [];
          document.addEventListener('click', e => {
            window.presses.push([e.target.closest('button')?.id, e.timeStamp]);
          }, true);
        });
        const steps = [];
        for (const i of [1, 2]) {
          await p.touchscreen.tap(x + w / 2, y + h / 2);
          steps.push(await p.evaluate(() => ({
            values: [...document.querySelectorAll('.capacity-stepper input')].map(e => e.value),
            hit: window.presses.at(-1), warning: !!document.querySelector('#capacity-outcome [role=alert]'),
          })));
          steps.at(-1).boxes = await rects();
          assert.deepEqual([clientPuts, writes.length], puts);
          if (i === 1) await p.waitForTimeout(80);
        }
        console.log(tag, key, JSON.stringify({ boxes, steps }));
        assert.deepEqual(steps.map(s => s.values), [values(1).map(String), values(2).map(String)], key);
        assert.deepEqual(await p.evaluate(() => window.presses.map(hit => hit[0])), [button, button], key);
        for (const step of steps) {
          assert.deepEqual(step.boxes, boxes, key);
          assert(step.warning, key);
        }
        if (index === 2) await shot(key);
        await valid(...values(2), why);
        if (field === 'workers' && delta === -1) {
          // Back at 6/13. A reason alone cannot submit.
          assert(await apply.isDisabled());
          await id('workers-minus').click();
          await valid(5, 13, why);
        }
        assert.deepEqual([clientPuts, writes.length], puts);
        await send(applied(...values(field === 'workers' && delta === -1 ? 3 : 2)), null, initial);
        assert.equal(clientPuts, puts[0] + 1);
        assert(writes.at(-1).reasonMatches);
        if (index !== 2) note(key);
      }
    }

    for (const changedOwner of [true, false]) {
      await p.evaluate(() => sessionStorage.removeItem('happyranch.token'));
      await cleanStart(pending);
      await id('activate').click();
      await reason.fill(why);
      await id('ack').check();
      assert(await apply.isEnabled());
      const puts = [clientPuts, writes.length];
      const label = changedOwner ? 'changed' : 'same';
      const during = await renew(changedOwner);
      const delay = hold(), issued = hold();
      response = () => { issued.resolve(); return delay.promise; };
      await id('refresh').click();
      await Promise.race([issued.promise, p.waitForTimeout(1500).then(() => { throw new Error('missing refresh'); })]);
      const delayedView = await privateView();
      delay.resolve(rejected(503, 'unavailable'));
      await p.waitForSelector('#capacity-refresh:enabled');
      const failedView = await privateView();
      console.log(tag, label, { during, delayedView, failedView });
      assert.deepEqual(failedView, withheld, label + ' failed read after metrics renewal');
      assert.deepEqual(during, withheld, label + ' awaiting bootstrap');
      assert.deepEqual(delayedView, withheld, label + ' awaiting fresh authority');
      for (const reply of [ok({}), ok({ ...pending, usage: undefined }), forbidden]) {
        response = () => reply;
        const read = p.waitForResponse(r => r.url().endsWith('/daemon-capacity'));
        await id('refresh').click();
        await (await read).finished();
        await p.waitForSelector('#capacity-refresh:enabled');
        assert.deepEqual(await privateView(), withheld);
      }
      assert(await p.evaluate(() => !dispatchEvent(new Event('beforeunload', { cancelable: true }))));
      response = () => ok(pending);
      await id('refresh').click();
      await wait('workers');
      assert(await apply.isDisabled());
      assert.equal(await id('ack').count(), 0);
      if (changedOwner) {
        await valid(6, 13);
        assert.equal(await reason.count() + await id('review').count(), 0);
      } else {
        await valid(8, 13, why);
        await id('review').click();
        await wait('keep');
        assert.deepEqual(await renew(true), withheld, 'open comparison during renewal');
        assert.deepEqual(await privateView(), withheld);
        assert.deepEqual(await renew(false), withheld);
        await id('refresh').click();
        await id('review').click();
        await id('keep').click();
        await valid(8, 13, why);
        assert(await apply.isDisabled());
        assert.equal(await id('ack').count(), 0);
      }
      assert.deepEqual([clientPuts, writes.length], puts);
      note('F3-renewal-' + label);
    }

    // F3: a new exit still needs a visible decision while access is
    // withdrawn, even if the private leave dialog disappeared mid-decision.
    for (const leaveOpen of [false, true]) {
      await cleanStart(pending);
      const here = p.url();
      const puts = [clientPuts, writes.length];
      await workers.fill('9');
      await cap.fill('15');
      await reason.fill(why);
      await id('replace').click();
      await id('ack').check();
      assert(await apply.isEnabled());
      if (leaveOpen) {
        await generalLink.click();
        await p.locator('[role=dialog][data-owner-gate=prompt]').waitFor();
      }
      assert.deepEqual(await renew(false), withheld);
      response = () => rejected(503, 'unavailable');
      const failed = p.waitForResponse(r => r.url().endsWith('/daemon-capacity') && r.status() === 503);
      await id('refresh').click();
      await (await failed).finished();
      await p.waitForSelector('#capacity-refresh:enabled');
      assert.deepEqual(await privateView(), withheld);
      assert.equal(await p.locator('[data-owner-gate]').count(), 0);
      const prompt = p.locator('[role=alertdialog][data-owner-gate=prompt]');
      for (const keyboard of [true, false]) {
        if (keyboard) await generalLink.press('Enter');
        else await generalLink.click();
        await prompt.locator('[data-owner-gate-default]:focus').waitFor();
        assert.equal(p.url(), here);
        assert(!(await prompt.innerText()).includes(why));
        if (keyboard) await p.keyboard.press('Escape');
        else await prompt.locator('[data-owner-gate-default]').click();
        await prompt.waitFor({ state: 'detached' });
        assert.deepEqual(await privateView(), withheld);
      }
      response = () => ok(pending);
      await id('refresh').click();
      await wait('review');
      await valid(9, 15, why);
      assert.equal(p.url(), here);
      assert.equal(await p.locator('[data-owner-gate],#capacity-ack,#capacity-replace,#capacity-activate').count(), 0);
      assert(await apply.isDisabled() && await id('cancel').isDisabled());
      assert.deepEqual([clientPuts, writes.length], puts);
      note('F3-withdrawal-' + (leaveOpen ? 'private-exit' : 'control'));
    }

    await cleanStart();
    await workers.fill('8');
    await reason.fill(why);
    const prior = hold(), requestedPrior = hold();
    const beforeRenewal = [clientPuts, writes.length];
    response = () => { requestedPrior.resolve(); return prior.promise; };
    await id('refresh').click();
    await Promise.race([requestedPrior.promise, p.waitForTimeout(1500).then(() => { throw new Error('missing earlier GET'); })]);
    await renew(false);
    prior.resolve(ok(initial));
    await p.waitForSelector('#capacity-refresh:enabled');
    assert.deepEqual(await privateView(), withheld, 'late GET issued before renewal');
    response = () => ok(initial);
    await id('refresh').click();
    await wait('review');
    await valid(8, 13, why);
    assert(await apply.isDisabled());
    assert.deepEqual([clientPuts, writes.length], beforeRenewal);
    note('F3-renewal-late-same');

    await cleanStart();
    await workers.fill('8');
    await reason.fill(why);
    const clickCount = writes.length;
    await send(applied(8, 13), null, initial);
    await p.evaluate(() => document.fonts.ready);
    const confirmed = await rects();
    for (const i of [5, 5, 2, 2]) {
      const [x, y, w, h] = confirmed[i];
      await p.touchscreen.tap(x + w / 2, y + h / 2);
      await p.waitForTimeout(80);
      assert.deepEqual(await rects(), confirmed, 'F1 stationary after confirmation');
    }
    await valid(10, 15);
    assert(!/Applied and saved|已生效并保存/.test(await id('outcome').innerText()));
    assert.equal(writes.length, clickCount + 1);
    await shot('after-confirmation');
    note('F1-stationary-8-13-to-10-15');

    // A short active value must not mask a width change in the draft.
    for (const [field, index] of [['workers', 0], ['cap', 3]]) {
      for (const delta of [-1, 1]) {
        await cleanStart();
        await p.evaluate(() => document.fonts.ready);
        await valid(6, 13);
        const puts = [clientPuts, writes.length];
        const boxes = await rects();
        assert.equal(boxes.length, 6);
        const input = id(field);
        const from = delta < 0 ? 100000000 : 99999999;
        await input.selectText();
        const typing = [];
        for (const digit of String(from)) {
          await input.press(digit);
          typing.push(await rects());
        }
        assert.equal(await input.inputValue(), String(from));
        assert(await input.evaluate(e => e === document.activeElement && e.selectionStart === e.value.length
          && e.selectionEnd === e.value.length));
        const readable = e => e.scrollWidth <= e.clientWidth && e.scrollLeft === 0;
        assert(await input.evaluate(readable));
        await input.blur();
        const entered = await rects();
        const [x, y, w, h] = entered[index + (delta > 0 ? 2 : 0)];
        const steps = [];
        for (let i = 0; i < 2; i++) {
          await p.touchscreen.tap(x + w / 2, y + h / 2);
          steps.push({ value: await input.inputValue(), boxes: await rects() });
          if (!i) await p.waitForTimeout(80);
        }
        const key = 'F1-F11-' + field + (delta > 0 ? '-up' : '-down');
        assert.deepEqual(steps.map(step => step.value), [String(from + delta), String(from + 2 * delta)], key);
        for (const actual of [...typing, entered, ...steps.map(step => step.boxes)]) assert.deepEqual(actual, boxes, key);
        assert.deepEqual([clientPuts, writes.length], puts);
        await input.fill(String(Number.MAX_SAFE_INTEGER));
        assert.deepEqual(await rects(), boxes, key);
        assert(await input.evaluate(readable), key + ' visible max draft');
        await shot(key);
        await id('cancel').click();
        await valid(6, 13);
        assert.deepEqual([clientPuts, writes.length], puts);
      }
    }

    for (const variant of ['matched', 'newer', 'unrelated']) {
      const ordinary = variant === 'newer';
      await cleanStart();
      await workers.fill('8');
      await reason.fill(why);
      const put = await pendingPut();
      if (ordinary) await reason.fill(newer);
      response = () => forbidden;
      await id('refresh').click();
      await hidden();
      if (variant === 'unrelated') {
        await p.evaluate(() => {
          const key = 'happyranch.capacity.draft.v1';
          const unrelated = JSON.stringify({ owner: crypto.randomUUID(), draft: { reason: crypto.randomUUID() } });
          sessionStorage.setItem(key, unrelated);
          window.unrelatedIntact = () => sessionStorage.getItem(key) === unrelated;
        });
      }
      const settled = p.waitForResponse(r => r.request().method() === 'PUT' && r.status() === 409);
      put.resolve(rejected(409, 'org_secret_content_refused'));
      await (await settled).finished();
      await p.waitForTimeout(180);
      if (variant === 'unrelated') assert(await p.evaluate(() => window.unrelatedIntact()));
      response = () => ok(initial);
      await reload();
      if (ordinary) {
        await valid(8, 13, newer);
        assert(await apply.isDisabled());
      } else {
        assert.equal(await reason.count(), 0, 'F2 refused reason on authorized reload');
      }
      note('F2-denied-then-refused-' + variant);
    }

    for (const reply of [rejected(422, 'invalid'), ok(applied(8, 13))]) {
      await cleanStart();
      await workers.fill('8');
      await reason.fill(why);
      const put = await pendingPut();
      const count = writes.length;
      await p.evaluate(() => sessionStorage.setItem('happyranch.token', crypto.randomUUID()));
      put.resolve(reply);
      await hidden();
      assert.equal(await reason.count() + await apply.count(), 0);
      response = () => ok(initial);
      await id('refresh').click();
      await wait('workers');
      await valid(6, 13);
      assert.equal(await reason.count(), 0);
      assert.equal(writes.length, count);
      note('F3-changed-context-' + (reply.status ?? 200));
    }

    for (const accepted of [true, false]) {
      await cleanStart();
      await workers.fill('8');
      await reason.fill(why);
      const count = writes.length, requests = clientPuts;
      response = method => method === 'PUT' ? accepted ? ok(applied(8, 13)) : null : forbidden;
      await apply.click();
      if (!accepted) await id('check').click();
      await hidden();
      assert.equal(await reason.count() + await apply.count(), 0);
      response = () => ok(applied(8, 13));
      // A different editing context cannot inspect or settle the held draft.
      await p.evaluate(() => {
        const key = 'happyranch.token', original = sessionStorage.getItem(key);
        sessionStorage.setItem(key, crypto.randomUUID());
        window.restoreContext = () => sessionStorage.setItem(key, original);
      });
      const wrongOwner = p.waitForResponse(r => r.url().endsWith('/daemon-capacity') && r.status() === 200);
      await id('refresh').click();
      await (await wrongOwner).finished();
      await p.waitForSelector('#capacity-refresh:enabled');
      assert.equal(await reason.count() + await apply.count() + await id('review').count(), 0);
      await p.evaluate(() => window.restoreContext());
      await id('refresh').click();
      await wait('review');
      assert(await apply.isDisabled());
      assert(!/Applied and saved|已生效并保存/.test(await id('outcome').innerText()));
      await id('review').click();
      await id('replace-draft').click();
      await valid(8, 13);
      await generalLink.click();
      await p.waitForURL(/settings\/organization/);
      assert.equal(writes.length, count + 1);
      assert.equal(clientPuts, requests + 1);
      note('F4-denied-' + (accepted ? 'readback' : 'check') + '-resolved-General');
    }

    for (const reply of [stale, uncertain, ok({ ...applied(8, 13), usage: undefined })]) {
      await cleanStart();
      await workers.fill('8');
      await reason.fill(why);
      const put = await pendingPut();
      const reading = hold();
      let reads = 0;
      response = () => ++reads === 1 ? reading.promise : ok(latest);
      await id('refresh').click();
      await p.waitForTimeout(100);
      assert.equal(reads, 1);
      put.resolve(reply);
      await wait('check');
      reading.resolve(ok(initial));
      await p.waitForSelector('#capacity-check:enabled, #capacity-review');
      assert.equal(await id('review').count(), 0, 'F5 overlapping read granted review');
      assert(await apply.isDisabled());
      await id('check').click();
      await wait('review');
      assert.equal(reads, 2);
      assert.match(await id('saved').innerText(), /7.*14/);
      note('F5-overlap-locked-' + (reply.status ?? 200));
    }

    for (const [name, reply, edited] of [
      ['undo', stale, true], ['untouched', stale, false], ['reason-loss', null, false],
      ['reason-conflict', stale, false], ['reason-reject', rejected(422, 'invalid'), false],
    ]) {
      await cleanStart();
      await workers.fill('8');
      await reason.fill(why);
      const put = await pendingPut();
      if (edited) { await workers.fill('6'); await cap.fill('15'); }
      if (name === 'untouched') await workers.fill('9');
      await reason.fill(newer);
      put.resolve(reply);
      if (name === 'reason-reject') await id('outcome').locator('[role=alert]').waitFor();
      else {
        await wait('check');
        response = () => rejected(503, 'unavailable');
        await id('check').click();
        await id('outcome').filter({ hasText: locale === 'en' ? 'Could not refresh' : '无法刷新' }).waitFor();
        assert(await apply.isDisabled());
      }
      const w = edited ? 6 : name === 'untouched' ? 9 : 8;
      await valid(w, edited ? 15 : 13, newer);
      response = () => ok(latest);
      await reload();
      await id('review').click();
      await id('keep').click();
      await valid(w, edited ? 15 : 14, newer);
      await reload();
      await valid(w, edited ? 15 : 14, newer);
      assert(await apply.isDisabled());
      note('F6-keep-reload-' + name);
    }

    await cleanStart();
    await workers.fill('8');
    await reason.fill(why);
    await p.evaluate(() => {
      const write = Storage.prototype.setItem;
      Storage.prototype.setItem = function(key, value) {
        if (key === 'happyranch.capacity.draft.v1') throw new DOMException('QuotaExceededError');
        return write.call(this, key, value);
      };
    });
    await workers.fill('9');
    await reason.fill(newer);
    await valid(9, 13, newer);
    await id('outcome').filter({ hasText: locale === 'en' ? 'Keep this page open' : '保持页面打开' }).waitFor();
    assert(await p.evaluate(() => !dispatchEvent(new Event('beforeunload', { cancelable: true }))));
    await reload();
    await valid(6, 13);
    assert.equal(await reason.count(), 0);
    note('F7-late-quota-no-stale-recovery');

    await cleanStart();
    await workers.fill('8');
    await reason.fill(why);
    await fail(null, initial);
    const fileCells = () => p.locator('[role=dialog] tbody tr td:last-child').allTextContents();
    assert.deepEqual(await fileCells(), [missing, missing]);
    assert.match(await id('saved').innerText(), /6.*13/);
    await shot('missing-both');
    await id('keep').click();
    await send(applied(8, 13), null, initial);
    const single = { ...pending, persisted_yaml: pair(8, null) };
    await cleanStart(single);
    assert((await id('pending').innerText()).includes(missing));
    await id('activate').click();
    await reason.fill(why);
    await id('ack').check();
    await send(applied(8, 13), 'activate', single);
    await cleanStart(single);
    await id('activate').click();
    await reason.fill(why);
    await id('ack').check();
    response = () => ok({ ...single, active: pair(8, 13) });
    await apply.click();
    await wait('check');
    assert(await apply.isDisabled());
    note('F8-raw-vs-resolved-confirm-both');

    await cleanStart({ ...initial, usage: usage(0, 0, 0) });
    await workers.fill('15');
    assert.doesNotMatch(await id('effect').innerText(), /wait|等待/i);
    assert.match(await id('effect').innerText(), /13.*15/s);
    await cleanStart({ ...applied(8, 13), running_at_daemon_start: pair(6, 15), usage: usage(8, 6, 13) });
    assert.match(await id('effect').innerText(), /6.*(7.*13|13.*7).*15.*2/s);
    await shot('startup-differs');
    note('F9-no-impossible-wait-and-current-fit');
    for (const [status, code] of [[503, 'audit_failed'], [503, 'config_publication_uncertain']]) {
      await cleanStart();
      await workers.fill('8');
      await reason.fill(why);
      response = () => rejected(status, code);
      await apply.click();
      await id('outcome').locator('[role=alert]').first().waitFor();
      const help = await id('reason-help').innerText();
      assert.match(help, /alpha/);
      assert.match(help, /token|令牌/);
      assert.match(help, /may fail|可能失败/);
      assert.equal(await id('check').count(), Number(code !== 'audit_failed'));
      await shot(code);
      note('F10-' + code);
    }

    const max = Number.MAX_SAFE_INTEGER;
    const large = w => ({ ...applied(w, 13), usage: null });
    await cleanStart();
    await workers.fill('9'.repeat(15000));
    await reason.fill('x'.repeat(4000));
    assert.equal((await workers.inputValue()).length, 15000);
    assert.equal((await reason.inputValue()).length, 4000);
    assert(await apply.isDisabled());
    await workers.fill('9007199254740992');
    await reason.fill(why);
    assert(await apply.isDisabled());
    for (const invalid of [{ active: pair(max + 1, 13) }, { safety_cap: max + 1 },
      { usage: usage(max + 1, 0, 0) }, { usage: usage(2, 4, 3) }, { next_start: pair(1.5, 13) },
      { effective_admission_cap: max + 1 }, { persisted_yaml: pair(6, max + 1) },
      { producer_components: { ...initial.producer_components, task_workers: max + 1 } }]) {
      response = () => ok({ ...initial, ...invalid });
      await p.goto(route);
      await wait('refresh');
      assert.equal(await apply.count(), 0);
    }
    await cleanStart();
    await workers.fill(String(max));
    await reason.fill(why);
    await send(large(max), null, initial);
    await reload();
    await valid(max, 13);
    assert(await id('workers-plus').isDisabled());
    const readable = el => el.scrollWidth <= el.clientWidth && el.scrollLeft === 0;
    assert(await workers.evaluate(readable), 'F11 exact visible max');
    await shot('max');
    const longPositions = await rects();
    await id('workers-minus').click();
    await valid(max - 1, 13);
    assert.deepEqual(await rects(), longPositions, 'F11 stable large targets');
    await id('workers-plus').click();
    await cap.fill(String(max));
    assert(await cap.evaluate(readable));
    await cap.fill('13');
    await workers.fill('6');
    await reason.fill(why);
    await send(applied(6, 13), null, large(max));
    await reload();
    await valid(6, 13);
    for (let delta = 0; delta <= 7; delta++) {
      await cleanStart(large(max - delta));
      await valid(max - delta, 13);
      assert(await workers.evaluate(readable));
      assert(!/900719925474099[2-9]/.test(await id('panel').innerText()));
    }
    note('F11-safe-envelope-max-readback-reload-lower');

    await p.clock.install();
    await show();
    assert.match(await id('effect').innerText(), /6/);
    await p.clock.fastForward(31_000);
    await id('effect').filter({ hasText: locale === 'en' ? 'usage is unavailable' : '用量不可用' }).waitFor();
    assert(!/\d/.test(await id('effect').innerText()));
    note('idle-expiry');
    assert(!faults.length);

  } catch (error) {
    await p.screenshot({ path: join(out, tag + '-at-failure.png'), mask: [reason, id('draft-reason')] });
    throw error;
  } finally {
    await ctx.close();
  }
}

try {
  for (const width of [390, 1440]) for (const locale of ['en', 'zh-CN']) for (const theme of ['light', 'dark']) {
    if (process.env.CAPTURE && process.env.CAPTURE !== [width, locale, theme].join('-')) continue;
    for (const field of ['workers', 'cap']) for (const mode of ['active', 'committed', 'raw']) {
      await exercise(width, locale, theme, null, 'composition', { field, mode });
    }
    for (const crossing of ['uncertain', 'loss', 'late']) await exercise(width, locale, theme, crossing);
    for (const enter of ['held', 'pending', 'review', 'workers', 'cap', 'apply']) await exercise(width, locale, theme, null, enter);
    for (const enter of ['released', 'held']) await exercise(width, locale, theme, 'loss', enter);
    await exercise(width, locale, theme);
  }
  assert.deepEqual(faults, []);
  assert(labels.length > 0, 'no matching capture profile');
} finally {
  await browser.close();
  server.server.closeAllConnections();
  await server.close();
  // Keep the full computed tables small enough to transfer independently.
  for (const [name, data] of Object.entries(shots)) {
    writeFileSync(join(out, name + '.json'), JSON.stringify(data));
  }
  writeFileSync(join(out, 'checks.json'), JSON.stringify({ partial: !!process.env.CAPTURE, labels, writes, faults, traffic }, null, 2));
}
