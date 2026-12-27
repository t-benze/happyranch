#!/usr/bin/env node
/**
 * Settings → Secrets browser evidence (org secrets v1, Slice C). Not a
 * required check; never part of Vitest or Product E2E.
 *
 * Drives headless Chrome over CDP (the w4a venue flags) against the ordinary
 * production dist, served same-origin by a loopback server that PROXIES
 * `/api/*` to a real, task-private daemon (synthetic runtime and orgs, a
 * task-private D-Bus session and keyring; see the slice's run-group script).
 * Fixture cases reshape exactly one response through a runner-side table
 * and are labelled `evidence: "fixture"`; there is no app seam.
 *
 *   node web/scripts/org-secrets-browser-cases.mjs --dist <dist> --daemon-home <dir> \
 *     --out <dir> --head <sha> --phase AV|FX|LK|RC|RL [--chrome google-chrome] \
 *     [--daemon-out <file>] [--runtime-root <dir>] [--sentinel-carry <task-tmp file>]
 *
 * Privacy: values are synthetic sentinels (hrsyn-*); bodies, values and the
 * daemon token are never written to the output dir. Receipts hold booleans,
 * counts, statuses, codes and paths only. The optional sentinel-carry file
 * (task-private scratch, mode 0600) holds only synthetic hrsyn-* strings so a
 * later phase scans for the values earlier phases stored; a phase with zero
 * sentinels reports `vacuous: true` and exits nonzero.
 */
import { spawn } from 'node:child_process';
import { createHash, randomBytes } from 'node:crypto';
import { existsSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync, statSync, writeFileSync } from 'node:fs';
import { createServer, request as httpRequest } from 'node:http';
import { extname, join } from 'node:path';

const argv = process.argv.slice(2);
const arg = (name, fallback = null) => {
  const i = argv.indexOf(`--${name}`);
  return i >= 0 ? argv[i + 1] : fallback;
};
const dist = arg('dist');
const daemonHome = arg('daemon-home');
const outDir = arg('out');
const head = arg('head', 'unknown');
const phase = arg('phase', 'AV');
const chromeBin = arg('chrome', process.env.CHROME_BIN || 'google-chrome');
const onlyCases = arg('cases') ? new Set(arg('cases').split(',')) : null;
// S8 boundary: the daemon's stdout/stderr file (the venue redirects it) and the
// synthetic runtime root, in addition to daemon-home *.log.
const daemonOut = arg('daemon-out');
const runtimeRoot = arg('runtime-root');
// Task-private file (never under output/) carrying earlier phases' synthetic
// sentinels, so LK/RC/RL scan for the values actually stored in the daemon.
const sentinelCarry = arg('sentinel-carry');
if (!dist || !daemonHome || !outDir) throw new Error('usage: --dist --daemon-home --out --head --phase');
mkdirSync(outDir, { recursive: true });

const sleep = (ms) => new Promise((ok) => setTimeout(ok, ms));
const sha256 = (buf) => createHash('sha256').update(buf).digest('hex');
const DAEMON_PORT = Number(readFileSync(join(daemonHome, 'daemon.port'), 'utf8').trim());
// In memory only; never printed, logged or written.
const TOKEN = readFileSync(join(daemonHome, 'daemon.token'), 'utf8').trim();
const ORG = 'demo';
const LOCALE_KEY = 'happyranch.ui.locale';
const THEME_KEY = 'happyranch.theme';
const VIEW = {
  V1: { width: 1440, height: 900, dsf: 1, mobile: false },
  V2: { width: 1040, height: 720, dsf: 1, mobile: false },
  V3: { width: 380, height: 280, dsf: 2, mobile: false },
  V4: { width: 390, height: 844, dsf: 1, mobile: true },
};
const sentinel = (kind) => `hrsyn-${kind}-${randomBytes(4).toString('hex')}`;
const SENTINELS = [];
const track = (value) => { SENTINELS.push(value); return value; };
const carried = sentinelCarry && existsSync(sentinelCarry) ? JSON.parse(readFileSync(sentinelCarry, 'utf8')) : [];
for (const v of carried) if (typeof v === 'string' && v.startsWith('hrsyn-')) SENTINELS.push(v);
const sentinelsCarried = SENTINELS.length;

// ------------------------------------------------------------------ direct daemon API (seeding only)
async function api(method, path, body, headers = {}) {
  const res = await fetch(`http://127.0.0.1:${DAEMON_PORT}/api/v1${path}`, {
    method,
    headers: { Authorization: `Bearer ${TOKEN}`, ...(body !== undefined ? { 'Content-Type': 'application/json' } : {}), ...headers },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  let json = null;
  try { json = await res.json(); } catch { /* none */ }
  return { status: res.status, json };
}
const seedCreate = (org, name, value) => api('POST', `/orgs/${org}/secrets`, { name, value }, { 'X-Secret-Operation': crypto.randomUUID() });
const seedDelete = (org, name) => api('DELETE', `/orgs/${org}/secrets/${encodeURIComponent(name)}`, undefined, { 'X-Secret-Operation': crypto.randomUUID() });
const listMeta = async (org) => (await api('GET', `/orgs/${org}/secrets`)).json;
async function ensureOrg(slug) {
  const r = await api('POST', '/orgs', { slug });
  return r.status === 200 || r.status === 201 || r.json?.detail?.code === 'org_exists';
}

// ------------------------------------------------------------------ S3 shape oracle
const SHAPES = {
  list: ['key_state', 'revision', 'secrets'],
  row: ['name', 'updated_at', 'revision'],
  write: ['name', 'updated_at', 'revision', 'operation_id'],
  del: ['name', 'deleted', 'revision', 'operation_id'],
  keyStatus: ['key_state', 'hold_reason'],
  committedWrite: ['operation_id', 'outcome', 'name', 'updated_at', 'revision', 'action'],
  committedDel: ['operation_id', 'outcome', 'name', 'deleted', 'revision', 'action'],
  unknown: ['operation_id', 'outcome'],
  error: ['detail'],
  errorDetail: ['code', 'message'],
};
const keysEq = (obj, keys) => !!obj && typeof obj === 'object' && !Array.isArray(obj) && JSON.stringify(Object.keys(obj).sort()) === JSON.stringify([...keys].sort());
function shapeOk(method, path, status, body) {
  if (status >= 400) return keysEq(body, SHAPES.error) && keysEq(body.detail, SHAPES.errorDetail);
  if (/\/secrets$/.test(path) && method === 'GET') return keysEq(body, SHAPES.list) && Array.isArray(body.secrets) && body.secrets.every((r) => keysEq(r, SHAPES.row));
  if (/\/secrets\/key-status$/.test(path)) return keysEq(body, SHAPES.keyStatus);
  if (/\/secrets\/operations\//.test(path)) return keysEq(body, SHAPES.unknown) || keysEq(body, SHAPES.committedWrite) || keysEq(body, SHAPES.committedDel);
  if (method === 'DELETE') return keysEq(body, SHAPES.del);
  if (method === 'POST' || method === 'PUT') return keysEq(body, SHAPES.write);
  return false;
}

// ------------------------------------------------------------------ proxy + fixtures
const LEDGER = [];
/** Current fixture: (ctx) => 'forward' | handled. ctx: { req, body, path, method, respond, forward } */
let fixture = null;
const releases = [];
const MIME = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.svg': 'image/svg+xml', '.png': 'image/png', '.woff2': 'font/woff2', '.json': 'application/json', '.ico': 'image/x-icon' };

function forward(req, body) {
  return new Promise((ok, fail) => {
    const headers = { ...req.headers, host: `127.0.0.1:${DAEMON_PORT}` };
    delete headers['content-length'];
    if (body.length) headers['content-length'] = String(body.length);
    const up = httpRequest({ host: '127.0.0.1', port: DAEMON_PORT, method: req.method, path: req.url, headers }, (res) => {
      const chunks = [];
      res.on('data', (c) => chunks.push(c));
      res.on('end', () => ok({ status: res.statusCode, headers: res.headers, body: Buffer.concat(chunks) }));
      res.on('error', fail);
    });
    up.on('error', fail);
    up.end(body);
  });
}

function scanBuf(buf) {
  const s = buf.toString('utf8');
  return SENTINELS.some((v) => s.includes(v));
}

async function startServer() {
  const server = createServer(async (req, res) => {
    const url = new URL(req.url, 'http://x');
    if (url.pathname === '/__blank') { res.writeHead(200, { 'content-type': 'text/html' }); return res.end('<!doctype html><title>b</title>'); }
    if (url.pathname.startsWith('/api/')) {
      const chunks = [];
      for await (const c of req) chunks.push(c);
      const body = Buffer.concat(chunks);
      const op = req.headers['x-secret-operation'];
      const row = {
        t: Date.now(), method: req.method, path: url.pathname, opId: op === undefined ? null : sha256(String(op)).slice(0, 12), opHeader: op === undefined ? null : /^[0-9a-f-]{36}$/.test(String(op)) ? 'uuid' : 'invalid',
        urlOrHeaderSentinel: SENTINELS.some((v) => req.url.includes(v) || JSON.stringify(req.headers).includes(v)),
        reqBodySentinel: scanBuf(body), reqValueBytes: null, status: null, resSentinel: false, shapeOk: null, code: null, fixture: null,
      };
      if (body.length && /\/secrets/.test(url.pathname)) {
        try { const parsed = JSON.parse(body.toString('utf8')); if (typeof parsed.value === 'string') row.reqValueBytes = Buffer.byteLength(parsed.value, 'utf8'); row._value = parsed.value; } catch { /* not json */ }
      }
      LEDGER.push(row);
      const respond = (status, json, label) => {
        row.status = status; row.fixture = label;
        const buf = Buffer.from(JSON.stringify(json));
        row.resSentinel = scanBuf(buf);
        if (/\/secrets/.test(url.pathname)) { row.shapeOk = shapeOk(req.method, url.pathname, status, json); row.code = json?.detail?.code ?? null; }
        res.writeHead(status, { 'content-type': 'application/json' });
        res.end(buf);
      };
      const destroy = (label) => { row.status = 'destroyed'; row.fixture = label; req.socket.destroy(); };
      try {
        const ctx = { req, body, path: url.pathname, method: req.method, row, respond, destroy, forward: () => forward(req, body), hold: () => new Promise((ok) => releases.push(ok)) };
        if (fixture && (await fixture(ctx)) === 'handled') return;
        const up = await forward(req, body);
        row.status = up.status;
        row.resSentinel = scanBuf(up.body);
        if (/\/secrets/.test(url.pathname)) {
          let parsed = null; try { parsed = JSON.parse(up.body.toString('utf8')); } catch { /* */ }
          row.shapeOk = shapeOk(req.method, url.pathname, up.status, parsed);
          row.code = parsed?.detail?.code ?? null;
        }
        const headers = { ...up.headers }; delete headers['transfer-encoding'];
        res.writeHead(up.status, headers);
        res.end(up.body);
      } catch (error) {
        row.status = 'proxy-error';
        if (!res.headersSent) { res.writeHead(502); res.end(); }
      }
      return;
    }
    let file = join(dist, decodeURIComponent(url.pathname));
    if (!existsSync(file) || statSync(file).isDirectory()) file = join(dist, 'index.html');
    res.writeHead(200, { 'content-type': MIME[extname(file)] || 'application/octet-stream' });
    res.end(readFileSync(file));
  });
  await new Promise((ok) => server.listen(0, '127.0.0.1', ok));
  return { server, base: `http://127.0.0.1:${server.address().port}` };
}

// ------------------------------------------------------------------ CDP
class CDP {
  constructor(url) {
    this.ws = new WebSocket(url); this.nextId = 1; this.pending = new Map(); this.handlers = new Map();
    this.ready = new Promise((ok, fail) => { this.ws.addEventListener('open', () => ok()); this.ws.addEventListener('error', () => fail(new Error('CDP error'))); });
    this.ws.addEventListener('message', (event) => {
      const m = JSON.parse(typeof event.data === 'string' ? event.data : Buffer.from(event.data).toString('utf8'));
      if (m.id !== undefined) { const p = this.pending.get(m.id); if (!p) return; this.pending.delete(m.id); m.error ? p.reject(new Error(JSON.stringify(m.error))) : p.resolve(m.result); return; }
      for (const h of this.handlers.get(m.method) || []) h(m);
    });
  }
  async send(method, params = {}, sessionId) {
    await this.ready;
    const id = this.nextId++;
    const payload = { id, method, params }; if (sessionId) payload.sessionId = sessionId;
    const p = new Promise((ok, fail) => { const timer = setTimeout(() => { this.pending.delete(id); fail(new Error(`CDP timeout ${method}`)); }, 30000); this.pending.set(id, { resolve: (v) => { clearTimeout(timer); ok(v); }, reject: (e) => { clearTimeout(timer); fail(e); } }); });
    this.ws.send(JSON.stringify(payload));
    return p;
  }
  on(method, handler) { this.handlers.set(method, [...(this.handlers.get(method) || []), handler]); }
}

async function waitForDevTools(dir) {
  const file = join(dir, 'DevToolsActivePort');
  for (let i = 0; i < 300; i++) { if (existsSync(file)) { const [port, path] = readFileSync(file, 'utf8').split('\n'); if (Number(port) > 0 && path) return { port: Number(port), path: path.trim() }; } await sleep(100); }
  throw new Error('no DevToolsActivePort');
}

// ------------------------------------------------------------------ runner
const cases = [];
const shots = [];
let current = null;
const consoleHits = { console: 0, exceptions: 0 };
function begin(id, title, evidence = 'real') { current = { id, title, evidence, checks: [], pass: false }; cases.push(current); console.log(`\n=== ${id} (${evidence}): ${title}`); }
function end() { current.pass = current.checks.length > 0 && current.checks.every((c) => c.ok); console.log(`--- ${current.id} ${current.pass ? 'PASS' : 'FAIL'}`); }
function check(name, actual, expected) {
  const ok = JSON.stringify(actual) === JSON.stringify(expected);
  current.checks.push({ name, actual, expected, ok });
  console.log(`${ok ? 'PASS' : 'FAIL'} ${name}${ok ? '' : ` actual=${JSON.stringify(actual)} expected=${JSON.stringify(expected)}`}`);
}
const want = (id) => !onlyCases || onlyCases.has(id);

async function main() {
  const { server, base } = await startServer();
  const udd = mkdtempSync('/tmp/hros-');
  const chrome = spawn(chromeBin, [
    '--headless=new', '--remote-debugging-port=0', `--user-data-dir=${udd}`, '--no-sandbox', '--no-first-run', '--no-default-browser-check',
    '--disable-gpu', '--disable-dev-shm-usage', '--disable-extensions', '--disable-background-networking', '--hide-scrollbars',
    '--disable-crash-reporter', '--disable-background-timer-throttling', '--disable-renderer-backgrounding', '--font-render-hinting=none', 'about:blank',
  ], { stdio: 'ignore', env: { ...process.env, TMPDIR: udd } });
  let cdp;
  let chromeVersion = null;
  try {
    const dt = await waitForDevTools(udd);
    chromeVersion = (await (await fetch(`http://127.0.0.1:${dt.port}/json/version`)).json()).Browser;
    cdp = new CDP(`ws://127.0.0.1:${dt.port}${dt.path}`);
    await cdp.ready;
    cdp.on('Runtime.consoleAPICalled', (m) => { if (SENTINELS.some((v) => JSON.stringify(m.params.args).includes(v))) consoleHits.console++; });
    cdp.on('Runtime.exceptionThrown', (m) => { if (SENTINELS.some((v) => JSON.stringify(m.params.exceptionDetails).includes(v))) consoleHits.exceptions++; });

    // -------------------------------------------------- page helpers
    async function openPage(path, { view = 'V1', locale = 'en', theme = 'light', init = '' } = {}) {
      const { targetId } = await cdp.send('Target.createTarget', { url: 'about:blank' });
      const { sessionId } = await cdp.send('Target.attachToTarget', { targetId, flatten: true });
      for (const d of ['Page', 'Runtime', 'Network']) await cdp.send(`${d}.enable`, {}, sessionId);
      await cdp.send('Network.setBlockedURLs', { urls: ['*fonts.googleapis.com*', '*fonts.gstatic.com*'] }, sessionId);
      const v = VIEW[view];
      await cdp.send('Emulation.setDeviceMetricsOverride', { width: v.width, height: v.height, deviceScaleFactor: v.dsf, mobile: v.mobile }, sessionId);
      const prelude = `try{localStorage.setItem(${JSON.stringify(LOCALE_KEY)},${JSON.stringify(locale)});localStorage.setItem(${JSON.stringify(THEME_KEY)},${JSON.stringify(theme)});}catch(e){}`;
      await cdp.send('Page.addScriptToEvaluateOnNewDocument', { source: `(()=>{if(!sessionStorage.getItem('__hros')){sessionStorage.setItem('__hros','1');${prelude}}})();${init}` }, sessionId);
      const page = { targetId, sessionId, view };
      const loaded = new Promise((ok) => { const h = (m) => { if (m.sessionId === sessionId) ok(); }; cdp.on('Page.loadEventFired', h); });
      await cdp.send('Page.navigate', { url: `${base}${path}` }, sessionId);
      await Promise.race([loaded, sleep(15000)]);
      return page;
    }
    const closePage = async (page) => { try { await cdp.send('Target.closeTarget', { targetId: page.targetId }); } catch { /* */ } };
    async function ev(page, expression) {
      const r = await cdp.send('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true }, page.sessionId);
      if (r.exceptionDetails) throw new Error(`eval: ${r.exceptionDetails.exception?.description || r.exceptionDetails.text}`);
      return r.result.value;
    }
    async function waitTrue(page, expression, label, timeout = 15000) {
      const deadline = Date.now() + timeout;
      while (Date.now() < deadline) { if ((await ev(page, expression).catch(() => false)) === true) return true; await sleep(100); }
      console.log(`  (timeout: ${label})`);
      return false;
    }
    async function click(page, selectorExpr) {
      await cdp.send('Page.bringToFront', {}, page.sessionId);
      const box = await ev(page, `(() => { const el = (${selectorExpr}); if (!el) return null; el.scrollIntoView({block:'center'}); const r = el.getBoundingClientRect(); return {x:r.left+r.width/2,y:r.top+r.height/2}; })()`);
      if (!box) throw new Error(`click: not found ${selectorExpr}`);
      for (const type of ['mouseMoved', 'mousePressed', 'mouseReleased']) await cdp.send('Input.dispatchMouseEvent', { type, x: box.x, y: box.y, button: 'left', clickCount: 1 }, page.sessionId);
    }
    const insertText = (page, text) => cdp.send('Input.insertText', { text }, page.sessionId);
    async function key(page, keyName, code = keyName, keyCode = 0, modifiers = 0) {
      const text = keyName === 'Enter' ? '\r' : undefined;
      await cdp.send('Input.dispatchKeyEvent', { type: 'keyDown', key: keyName, code, windowsVirtualKeyCode: keyCode, modifiers, text }, page.sessionId);
      await cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', key: keyName, code, windowsVirtualKeyCode: keyCode, modifiers }, page.sessionId);
    }
    const enter = (page) => key(page, 'Enter', 'Enter', 13);
    const escape = (page) => key(page, 'Escape', 'Escape', 27);
    async function capture(page, name, meta) {
      await sleep(300);
      const { data } = await cdp.send('Page.captureScreenshot', { format: 'png' }, page.sessionId);
      const buf = Buffer.from(data, 'base64');
      mkdirSync(join(outDir, 'shots'), { recursive: true });
      writeFileSync(join(outDir, 'shots', `${name}.png`), buf);
      shots.push({ name, file: `shots/${name}.png`, sha256: sha256(buf), bytes: buf.length, head, ...meta });
    }
    async function clipShot(page, selector) {
      const r = await ev(page, `(() => { const el = document.querySelector(${JSON.stringify(selector)}); if (!el) return null; const b = el.getBoundingClientRect(); return {x:b.left,y:b.top,width:b.width,height:b.height}; })()`);
      if (!r) return null;
      const { data } = await cdp.send('Page.captureScreenshot', { format: 'png', clip: { ...r, scale: 1 } }, page.sessionId);
      return sha256(Buffer.from(data, 'base64'));
    }
    const q = (sel) => `document.querySelector(${JSON.stringify(sel)})`;
    const byText = (sel, text) => `Array.from(document.querySelectorAll(${JSON.stringify(sel)})).find(e => e.textContent.trim() === ${JSON.stringify(text)})`;
    const byLabel = (label) => `Array.from(document.querySelectorAll('button')).find(e => e.getAttribute('aria-label') === ${JSON.stringify(label)})`;
    const paneReady = (page) => waitTrue(page, `!!document.querySelector('[data-testid=secrets-list],[data-testid=secrets-empty],[data-testid=secrets-load-error]')`, 'pane ready');
    const value = (page) => ev(page, `(document.querySelector('[data-secret-value]')||{}).value ?? null`);
    const text = (page) => ev(page, 'document.body.innerText');
    /** O-LEAK S1–S3 in page: counts only; the allowed editor is excluded from S2. */
    async function leak(page) {
      return ev(page, `(() => { const S = ${JSON.stringify(SENTINELS)}; const ed = document.querySelector('[data-secret-value]'); const has = (s) => typeof s === 'string' && S.some(v => s.includes(v));
        let text = has(document.body.innerText) ? 1 : 0, attrs = 0, inputs = 0, editor = 0, storage = 0, url = 0;
        for (const el of document.querySelectorAll('*')) for (const a of el.attributes) if (has(a.value)) attrs++;
        for (const el of document.querySelectorAll('input,textarea')) { if (el === ed) { if (has(el.value)) editor++; } else if (has(el.value)) inputs++; }
        for (const st of [localStorage, sessionStorage]) for (let i = 0; i < st.length; i++) { const k = st.key(i); if (has(k) || has(st.getItem(k))) storage++; }
        if (has(JSON.stringify(history.state))) storage++; if (has(location.href)) url++; if (has(document.title)) url++;
        return { text, attrs, inputs, storage, url, editor }; })()`);
    }
    const noLeak = { text: 0, attrs: 0, inputs: 0, storage: 0, url: 0, editor: 0 };
    const editorOnly = { ...noLeak, editor: 1 };
    const muts = (from) => LEDGER.slice(from).filter((r) => ['POST', 'PUT', 'DELETE'].includes(r.method) && /\/secrets/.test(r.path) && !/key-status/.test(r.path));
    /** Distinct UI attempts (operation ids); a browser-level resend reuses the id. */
    const attempts = (from) => new Set(muts(from).map((r) => r.opId)).size;
    const gets = (from, re) => LEDGER.slice(from).filter((r) => r.method === 'GET' && re.test(r.path));
    async function openSecrets(opts = {}) {
      const page = await openPage(`/orgs/${opts.org || ORG}/settings/secrets`, opts);
      await paneReady(page);
      return page;
    }
    async function clickNew(page) { await click(page, `Array.from(document.querySelectorAll('[data-testid=secrets-pane] button')).find(b => /New org secret|新建组织密钥/.test(b.textContent))`); await waitTrue(page, `!!${q('[data-testid=secrets-form]')}`, 'form'); }
    async function fillNew(page, name, val) {
      await click(page, q('[data-testid=secrets-form] input'));
      if (name) await insertText(page, name);
      await click(page, q('[data-secret-value]'));
      if (val) await insertText(page, val);
    }
    const submit = (page) => click(page, q('[data-testid=secrets-form] button[type=submit]'));
    const notice = (page) => ev(page, `(${q('[data-testid=secrets-live]')}||{}).innerText||''`);
    const rows = (page) => ev(page, `Array.from(document.querySelectorAll('[data-secret-row]')).map(e => e.dataset.secretRow)`);
    const gateOpen = (page) => ev(page, `Array.from(document.querySelectorAll('[role=dialog],[role=alertdialog]')).some(d => /Keep editing|继续编辑/.test(d.innerText))`);
    const holdOpen = (page) => ev(page, `Array.from(document.querySelectorAll('[role=dialog],[role=alertdialog]')).some(d => /Waiting for a save result|unknown/i.test(d.innerText))`);

    // ================================================== phases
    if (phase === 'AV') {
      // Fresh org for the empty state.
      await ensureOrg(ORG); await ensureOrg('demo2');
      for (const r of (await listMeta(ORG))?.secrets ?? []) await seedDelete(ORG, r.name);

      if (want('C01')) {
        begin('C01', 'Nav: Secrets follows Workflow setup in Organization; route and heading');
        const page = await openPage(`/orgs/${ORG}/settings/daemon-capacity`);
        await waitTrue(page, `Array.from(document.querySelectorAll('aside a')).some(a => a.textContent.trim() === 'Secrets')`, 'nav');
        const nav = await ev(page, `Array.from(document.querySelectorAll('aside a')).map(a => a.textContent.trim())`);
        check('nav order (Workflow setup → Secrets)', nav.includes('Workflow setup') && nav.indexOf('Secrets') === nav.indexOf('Workflow setup') + 1, true);
        const from = LEDGER.length;
        await click(page, byText('aside a', 'Secrets'));
        await paneReady(page);
        check('URL', await ev(page, 'location.pathname'), `/orgs/${ORG}/settings/secrets`);
        check('heading', await ev(page, `(${q('[data-settings-page=secrets] h2')}||{}).textContent`), 'Org Secrets');
        check('one GET /secrets after nav', gets(from, /\/secrets$/).length >= 1, true);
        check('S3 shapes', LEDGER.slice(from).filter((r) => r.shapeOk === false).length, 0);
        await closePage(page); end();
      }

      if (want('C04')) {
        begin('C04', 'Empty OS02 with notices once (D4); V1 EN/ZH light/dark + V4');
        for (const [locale, theme, view] of [['en', 'light', 'V1'], ['en', 'dark', 'V1'], ['zh-CN', 'light', 'V1'], ['zh-CN', 'dark', 'V1'], ['en', 'light', 'V4']]) {
          const page = await openSecrets({ locale, theme, view });
          if (locale === 'en' && theme === 'light' && view === 'V1') {
            const body = await text(page);
            check('empty copy', body.includes('No org secrets yet'), true);
            const count = (s) => body.split(s).length - 1;
            check('intro once', count('Add credentials here instead of pasting'), 1);
            check('lifecycle once', count('Changes apply to new sessions. Running sessions retain'), 1);
            check('trust once', count('This computer’s shared OS account is the trust boundary'), 1);
            check('New enabled', await ev(page, `!Array.from(document.querySelectorAll('button')).find(b => b.textContent.includes('New org secret')).disabled`), true);
            check('O-FLOW pane', await ev(page, `(() => { const p = ${q('[data-testid=secrets-pane]')}; return p.scrollWidth <= p.clientWidth && document.documentElement.scrollWidth <= innerWidth; })()`), true);
          }
          await capture(page, `1-empty-P-${view}-${theme === 'light' ? 'L' : 'D'}-${locale}`, { state: 'OS02 empty', view, theme, locale, evidence: 'real' });
          await closePage(page);
        }
        end();
      }

      if (want('C07')) {
        begin('C07', 'Required-only client validation: zero requests');
        const page = await openSecrets();
        await clickNew(page);
        check('focus on Name', await ev(page, `document.activeElement === ${q('[data-testid=secrets-form] input')}`), true);
        const from = LEDGER.length;
        await submit(page);
        await sleep(300);
        check('both errors', [await ev(page, `!!${q('[data-testid=secrets-name-error]')}`), await ev(page, `!!${q('[data-testid=secrets-value-error]')}`)], [true, true]);
        check('focus first invalid (name)', await ev(page, `document.activeElement === ${q('[data-testid=secrets-form] input')}`), true);
        check('error linked', await ev(page, `${q('[data-testid=secrets-form] input')}.getAttribute('aria-describedby').includes(${q('[data-testid=secrets-name-error]')}.id)`), true);
        await insertText(page, 'EXAMPLE_ONLY_NAME');
        await enter(page);
        await sleep(300);
        check('value error, focus value', await ev(page, `document.activeElement === ${q('[data-secret-value]')}`), true);
        check('0 requests', muts(from).length, 0);
        await capture(page, '5-invalid-required-P-V1-L-en', { state: 'OS09 required', view: 'V1', theme: 'light', locale: 'en', evidence: 'real' });
        await closePage(page); end();
      }

      let createdName = 'EXAMPLE_API_TOKEN';
      if (want('C06')) {
        begin('C06', 'Create via UI (real): one POST, UUID header, success after O-MATCH, P1→P5');
        const VA = track(sentinel('A'));
        const multi = `${VA}\nline-two\nline-three`;
        const page = await openSecrets();
        await clickNew(page);
        await fillNew(page, createdName, multi);
        check('P1 leak (editor only)', await leak(page), editorOnly);
        check('O-CONCEAL computed disc', await ev(page, `getComputedStyle(${q('[data-secret-value]')}).webkitTextSecurity`), 'disc');
        check('multiline kept in .value', (await value(page)) === multi, true);
        await capture(page, '4-new-typed-P-V1-L-en', { state: 'OS04 typed (concealed)', view: 'V1', theme: 'light', locale: 'en', evidence: 'real' });
        const from = LEDGER.length;
        await submit(page);
        await waitTrue(page, `!${q('[data-testid=secrets-form]')}`, 'form closed');
        await sleep(400);
        const m = muts(from);
        check('exactly 1 POST', m.map((r) => r.method), ['POST']);
        check('uuid header', m[0]?.opHeader, 'uuid');
        check('body carries the typed value exactly (boolean)', m[0]?._value === multi, true);
        check('status 201', m[0]?.status, 201);
        check('success copy', (await notice(page)).includes('Secret saved. Changes apply to new sessions.'), true);
        check('row present', (await rows(page)).includes(createdName), true);
        check('focus on row Replace', await ev(page, `document.activeElement?.dataset?.secretReplace`), createdName);
        check('P5 leak none', await leak(page), noLeak);
        check('S5 responses carry no sentinel', LEDGER.slice(from).filter((r) => r.resSentinel).length, 0);
        check('S6 urls/headers carry no sentinel', LEDGER.slice(from).filter((r) => r.urlOrHeaderSentinel).length, 0);
        check('S3 shapes', LEDGER.slice(from).filter((r) => r.shapeOk === false).length, 0);
        await capture(page, '10-saved-P-V1-L-en', { state: 'OS08 saved', view: 'V1', theme: 'light', locale: 'en', evidence: 'real' });
        // Reopen gives blank (C46 within page).
        await clickNew(page);
        check('reopen blank', [await ev(page, `${q('[data-testid=secrets-form] input')}.value`), await value(page)], ['', '']);
        await click(page, byText('[data-testid=secrets-form] button', 'Cancel'));
        await closePage(page);
        // C46: reload → no restored draft.
        const p2 = await openSecrets();
        check('C46 reload: no form, no leak', [await ev(p2, `!!${q('[data-testid=secrets-form]')}`), await leak(p2)], [false, noLeak]);
        await closePage(p2); end();
      }

      if (want('C06d')) {
        begin('C06d', 'Duplicate submit: double click and Enter twice send exactly one POST');
        const page = await openSecrets();
        await clickNew(page);
        await fillNew(page, 'EXAMPLE_DUP_CHECK', track(sentinel('A')));
        const from = LEDGER.length;
        const box = await ev(page, `(() => { const r = ${q('[data-testid=secrets-form] button[type=submit]')}.getBoundingClientRect(); return {x:r.left+r.width/2,y:r.top+r.height/2}; })()`);
        for (const clickCount of [1, 2]) for (const type of ['mousePressed', 'mouseReleased']) await cdp.send('Input.dispatchMouseEvent', { type, x: box.x, y: box.y, button: 'left', clickCount }, page.sessionId);
        await enter(page); await enter(page);
        await sleep(1200);
        check('exactly 1 POST', muts(from).length, 1);
        await closePage(page);
        await seedDelete(ORG, 'EXAMPLE_DUP_CHECK');
        end();
      }

      if (want('C09')) {
        begin('C09', 'Duplicate name 409 → OS10 + Replace via the draft gate, blank value, no PUT');
        const page = await openSecrets();
        await clickNew(page);
        const VX = track(sentinel('A'));
        await fillNew(page, createdName, VX);
        const from = LEDGER.length;
        await submit(page);
        await waitTrue(page, `!!${q('[data-testid=secrets-name-error]')}`, 'exists');
        check('409 secret_exists', muts(from).map((r) => [r.status, r.code]), [[409, 'secret_exists']]);
        check('OS10 copy', (await text(page)).includes('A secret with this name already exists'), true);
        check('P3 leak (editor only)', await leak(page), editorOnly);
        await capture(page, '6-duplicate-P-V1-L-en', { state: 'OS10 duplicate', view: 'V1', theme: 'light', locale: 'en', evidence: 'real' });
        await click(page, byText('[data-testid=secrets-form] button', 'Replace value'));
        await sleep(300);
        check('draft gate prompt shown', await gateOpen(page), true);
        await click(page, `Array.from(document.querySelectorAll('[role=dialog] button,[role=alertdialog] button')).find(b => /^(Discard|放弃)/.test(b.textContent.trim()))`);
        await waitTrue(page, `${q('[data-testid=secrets-form]')}?.dataset.mode === 'replace'`, 'replace form');
        check('replace opened with blank value', await value(page), '');
        check('no PUT sent', muts(from).filter((r) => r.method === 'PUT').length, 0);
        check('old value gone (leak none)', await leak(page), noLeak);
        await click(page, byText('[data-testid=secrets-form] button', 'Cancel'));
        await closePage(page); end();
      }

      if (want('D')) {
        begin('D', 'Real daemon validation and boundaries through the UI');
        const page = await openSecrets();
        const tryName = async (name, val = track(sentinel('A'))) => {
          await clickNew(page); await fillNew(page, name, val);
          const before = (await listMeta(ORG)).revision;
          const from = LEDGER.length; await submit(page);
          await waitTrue(page, `${q('[data-testid=secrets-form]')}?.dataset.phase !== 'pending'`, 'settled');
          await sleep(300);
          const m = muts(from).map((r) => [r.status, r.code]);
          const after = (await listMeta(ORG)).revision;
          const kept = await value(page);
          return { m, revisionUnchanged: before === after, keptDraft: kept === val, noSuccess: !(await notice(page)).includes('saved') };
        };
        const closeForm = async () => {
          await click(page, byText('[data-testid=secrets-form] button', 'Cancel'));
          await sleep(300);
          if (await gateOpen(page)) await click(page, `Array.from(document.querySelectorAll('[role=dialog] button,[role=alertdialog] button')).find(b => /^(Discard|放弃)/.test(b.textContent.trim()))`);
          await waitTrue(page, `!${q('[data-testid=secrets-form]')}`, 'closed');
        };
        for (const [id, name, code, copy] of [
          ['D01', 'PATH', 'reserved_name', 'reserved for HappyRanch'], ['D02', 'HOME', 'reserved_name', 'reserved for HappyRanch'],
          ['D03', 'HAPPYRANCH_EXAMPLE', 'reserved_name', 'reserved for HappyRanch'], ['D04a', 'ANTHROPIC_API_KEY', 'reserved_name', 'reserved for HappyRanch'],
          ['D04b', 'OPENAI_EXAMPLE', 'reserved_name', 'reserved for HappyRanch'], ['D05', 'example_api_token', 'invalid_name', 'isn’t supported'],
          ['D07a', 'A'.repeat(129), 'invalid_name', 'isn’t supported'], ['D07b', '1ABC', 'invalid_name', 'isn’t supported'], ['D07c', 'EXAMPLE-NAME', 'invalid_name', 'isn’t supported'],
        ]) {
          const r = await tryName(name);
          check(`${id} ${code}`, r.m, [[422, code]]);
          check(`${id} copy`, (await text(page)).includes(copy), true);
          check(`${id} draft kept, revision unchanged, no success`, [r.keptDraft, r.revisionUnchanged, r.noSuccess], [true, true, true]);
          if (id === 'D05') {
            await capture(page, '5-invalid-name-P-V1-L-en', { state: 'OS09 invalid_name', view: 'V1', theme: 'light', locale: 'en', evidence: 'real' });
          }
          if (id === 'D01') await capture(page, '5-reserved-P-V1-L-en', { state: 'OS11 reserved', view: 'V1', theme: 'light', locale: 'en', evidence: 'real' });
          await closeForm();
        }
        // D06: 128-char name accepted.
        const long = 'A' + 'B'.repeat(127);
        {
          await clickNew(page); await fillNew(page, long, track(sentinel('A')));
          const from = LEDGER.length; await submit(page);
          await waitTrue(page, `!${q('[data-testid=secrets-form]')}`, 'closed');
          check('D06 128-char name 201', muts(from).map((r) => r.status), [201]);
          check('D06 O-FLOW with long name', await ev(page, `(() => { const p = ${q('[data-testid=secrets-pane]')}; return p.scrollWidth <= p.clientWidth; })()`), true);
        }
        // D09: 65,537 bytes ASCII → 413 (on demo; nothing written).
        {
          const big = 'x'.repeat(65529) + randomBytes(4).toString('hex');
          const r = await tryName('EXAMPLE_TOO_BIG', big);
          check('D09 413 value_too_large', r.m, [[413, 'value_too_large']]);
          check('D09 copy', (await text(page)).includes('This value is too large'), true);
          await closeForm();
        }
        // D12: whitespace and CRLF preserved exactly.
        {
          const ws = `  ${track(sentinel('A'))}\r\ninner  \t\n\n`;
          await clickNew(page); await fillNew(page, 'EXAMPLE_WS', ws);
          const from = LEDGER.length; await submit(page);
          await waitTrue(page, `!${q('[data-testid=secrets-form]')}`, 'closed');
          const m = muts(from);
          check('D12 201 and body byte-equal', [m[0]?.status, m[0]?._value === ws.replace(/\r\n/g, '\n') || m[0]?._value === ws], [201, true]);
          check('D12 name not transformed', (await rows(page)).includes('EXAMPLE_WS'), true);
        }
        await closePage(page);
        // S2: D08/D10/D11 each on a fresh, empty isolated org store.
        const sizeCase = async (id, org, name, val, expectStatus, budget) => {
          await ensureOrg(org);
          const meta = await listMeta(org);
          check(`${id} precondition: fresh empty store (${budget})`, [meta.secrets.length, meta.revision], [0, 0]);
          const p = await openSecrets({ org });
          await clickNew(p); await fillNew(p, name, val);
          const from = LEDGER.length; await submit(p);
          await waitTrue(p, `${q('[data-testid=secrets-form]')}?.dataset.phase !== 'pending'`, 'settled', 20000);
          await sleep(500);
          const m = muts(from);
          check(`${id} status`, m.map((r) => r.status), [expectStatus]);
          check(`${id} outgoing value bytes`, m[0]?.reqValueBytes, Buffer.byteLength(val, 'utf8'));
          await closePage(p);
          return m;
        };
        await sizeCase('D08', 'demo-d08', 'EXAMPLE_MAX_ASCII', 'x'.repeat(65528) + randomBytes(4).toString('hex'), 201, 'count 0/128, bytes 0/131072; value 65,536 B');
        await sizeCase('D10a', 'demo-d10a', 'EXAMPLE_MAX_MB', '€'.repeat(21845) + 'a', 201, 'count 0/128, bytes 0/131072; value 65,536 B multibyte');
        await sizeCase('D10b', 'demo-d10b', 'EXAMPLE_OVER_MB', '€'.repeat(21845) + 'ab', 413, 'count 0/128, bytes 0/131072; value 65,537 B multibyte');
        // D11a count limit: fresh org, seed 128 small secrets, then the 129th via UI.
        {
          const org = 'demo-d11a';
          await ensureOrg(org);
          check('D11a precondition fresh empty store', (await listMeta(org)).secrets.length, 0);
          for (let i = 0; i < 128; i++) await seedCreate(org, `EXAMPLE_SEED_${String(i).padStart(3, '0')}`, `seed-${i}`);
          check('D11a seeded 128 (budget: count 128/128)', (await listMeta(org)).secrets.length, 128);
          const p = await openSecrets({ org });
          await clickNew(p); await fillNew(p, 'EXAMPLE_ONE_MORE', track(sentinel('A')));
          const from = LEDGER.length; await submit(p);
          await waitTrue(p, `${q('[data-testid=secrets-form]')}?.dataset.phase !== 'pending'`, 'settled');
          await sleep(300);
          check('D11a 413 environment_budget_exceeded', muts(from).map((r) => [r.status, r.code]), [[413, 'environment_budget_exceeded']]);
          check('D11a copy', (await text(p)).includes('reached its Org Secrets limit'), true);
          await closePage(p);
        }
        // D11b total budget: another fresh org.
        {
          const org = 'demo-d11b';
          await ensureOrg(org);
          check('D11b precondition fresh empty store', (await listMeta(org)).secrets.length, 0);
          check('D11b seed EXAMPLE_BIG_A 65,536 B (Σ 65,551/131,072)', (await seedCreate(org, 'EXAMPLE_BIG_A', 'y'.repeat(65536))).status, 201);
          const p = await openSecrets({ org });
          await clickNew(p); await fillNew(p, 'EXAMPLE_BIG_B', 'z'.repeat(65512) + randomBytes(4).toString('hex'));
          const from = LEDGER.length; await submit(p);
          await waitTrue(p, `${q('[data-testid=secrets-form]')}?.dataset.phase !== 'pending'`, 'settled', 20000);
          await sleep(300);
          check('D11b 413 environment_budget_exceeded', muts(from).map((r) => [r.status, r.code]), [[413, 'environment_budget_exceeded']]);
          await closePage(p);
        }
        end();
      }

      // S2: restore the SU-POP three-row fixture on demo.
      if (want('SUPOP')) {
        begin('SU-POP', 'Restore and assert the three-row fixture on demo');
        for (const r of (await listMeta(ORG)).secrets) await seedDelete(ORG, r.name);
        const LONG = 'EXAMPLE_VERY_LONG_INTEGRATION_CREDENTIAL_NAME_FOR_WRAPPING_CHECKS_PRIMARY_REGION';
        for (const name of ['EXAMPLE_API_TOKEN', 'EXAMPLE_SERVICE_PASSWORD', LONG]) await seedCreate(ORG, name, `seed-${randomBytes(4).toString('hex')}`);
        check('three rows', (await listMeta(ORG)).secrets.map((r) => r.name).sort(), ['EXAMPLE_API_TOKEN', 'EXAMPLE_SERVICE_PASSWORD', LONG].sort());
        end();
      }

      if (want('C05')) {
        begin('C05', 'Populated OS03 + long name; captures across viewports/themes/locales');
        for (const [view, theme, locale] of [['V1', 'light', 'en'], ['V1', 'dark', 'en'], ['V1', 'light', 'zh-CN'], ['V1', 'dark', 'zh-CN'], ['V2', 'light', 'en'], ['V3', 'light', 'en'], ['V4', 'light', 'en'], ['V4', 'dark', 'en']]) {
          const page = await openSecrets({ view, theme, locale });
          const flow = await ev(page, `(() => { const p = ${q('[data-testid=secrets-pane]')}; const pr = p.getBoundingClientRect(); const over = Array.from(p.querySelectorAll('*')).filter(e => e.getBoundingClientRect().right > pr.right + 1).length; return { pane: p.scrollWidth <= p.clientWidth, desc: over, doc: document.documentElement.scrollWidth <= innerWidth }; })()`);
          check(`O-FLOW ${view} ${theme} ${locale}`, [flow.pane, flow.desc, view === 'V1' ? flow.doc : true], [true, 0, true]);
          if (view === 'V1' && theme === 'light' && locale === 'en') {
            check('no value column', (await text(page)).includes('Value'), false);
            check('row action accessible names', await ev(page, `!!${byLabel('Replace value for EXAMPLE_API_TOKEN')} && !!${byLabel('Delete EXAMPLE_API_TOKEN')}`), true);
            check('absolute time title', await ev(page, `Array.from(document.querySelectorAll('[data-secret-row] time')).every(t => t.title.length > 0 && t.dateTime.length > 0)`), true);
          }
          await capture(page, `2-populated-P-${view}-${theme === 'light' ? 'L' : 'D'}-${locale}`, { state: 'OS03 populated + long name', view, theme, locale, evidence: 'real' });
          await closePage(page);
        }
        end();
      }

      if (want('FORMS')) {
        begin('FORMS', 'New/Replace/Delete-confirm captures (V1 EN/ZH L/D, V3, V4 EN/ZH)');
        const combos = [['V1', 'light', 'en'], ['V1', 'dark', 'en'], ['V1', 'light', 'zh-CN'], ['V1', 'dark', 'zh-CN'], ['V3', 'light', 'en'], ['V4', 'light', 'en'], ['V4', 'light', 'zh-CN']];
        for (const [view, theme, locale] of combos) {
          const tag = `${view}-${theme === 'light' ? 'L' : 'D'}-${locale}`;
          const page = await openSecrets({ view, theme, locale });
          await clickNew(page);
          await capture(page, `4-new-P-${tag}`, { state: 'OS04 new', view, theme, locale, evidence: 'real' });
          await click(page, `Array.from(document.querySelectorAll('[data-testid=secrets-form] button')).find(b => /Cancel|取消/.test(b.textContent))`);
          if (view !== 'V3') {
            await click(page, `document.querySelector('[data-secret-replace="EXAMPLE_API_TOKEN"]')`);
            await waitTrue(page, `${q('[data-testid=secrets-form]')}?.dataset.mode === 'replace'`, 'replace');
            if (view === 'V1' && locale === 'en' && theme === 'light') {
              check('Replace focus on blank New value', await ev(page, `document.activeElement === ${q('[data-secret-value]')} && document.activeElement.value === ''`), true);
              check('provider-rotation note once', ((await text(page)).split('rotate or revoke it with its provider').length - 1), 1);
            }
            await capture(page, `7-replace-P-${tag}`, { state: 'OS05 replace', view, theme, locale, evidence: 'real' });
            await click(page, `Array.from(document.querySelectorAll('[data-testid=secrets-form] button')).find(b => /Cancel|取消/.test(b.textContent))`);
          }
          if (!(view === 'V1' && locale === 'zh-CN') && view !== 'V3') {
            await click(page, `Array.from(document.querySelectorAll('[data-secret-row="EXAMPLE_API_TOKEN"] button')).at(-1)`);
            await waitTrue(page, `!!${q('[data-testid=secrets-delete]')}`, 'delete confirm');
            if (view === 'V1' && locale === 'en' && theme === 'light') check('Delete focus on Cancel', await ev(page, `document.activeElement?.textContent?.trim()`), 'Cancel');
            await capture(page, `8-delete-confirm-P-${tag}`, { state: 'OS06 delete confirm', view, theme, locale, evidence: 'real' });
          }
          await closePage(page);
        }
        end();
      }

      if (want('C11')) {
        begin('C11', 'Replace via UI (real): one PUT, success after O-MATCH, VA/VB P5');
        const VB = track(sentinel('B'));
        const page = await openSecrets();
        const before = (await listMeta(ORG)).secrets.find((r) => r.name === 'EXAMPLE_API_TOKEN').updated_at;
        await click(page, `document.querySelector('[data-secret-replace="EXAMPLE_API_TOKEN"]')`);
        await waitTrue(page, `${q('[data-testid=secrets-form]')}?.dataset.mode === 'replace'`, 'replace');
        await insertText(page, VB);
        const from = LEDGER.length;
        await submit(page);
        await waitTrue(page, `!${q('[data-testid=secrets-form]')}`, 'closed');
        await sleep(300);
        check('exactly 1 PUT 200', muts(from).map((r) => [r.method, r.status, r.opHeader]), [['PUT', 200, 'uuid']]);
        check('success copy', (await notice(page)).includes('Value replaced. Changes apply to new sessions.'), true);
        check('updated time changed', (await listMeta(ORG)).secrets.find((r) => r.name === 'EXAMPLE_API_TOKEN').updated_at !== before, true);
        check('P5 leak none (VA, VB)', await leak(page), noLeak);
        await click(page, `document.querySelector('[data-secret-replace="EXAMPLE_API_TOKEN"]')`);
        check('reopen blank', await value(page), '');
        await click(page, byText('[data-testid=secrets-form] button', 'Cancel'));
        await closePage(page); end();
      }

      if (want('C11f')) {
        begin('C11f', 'Replace a name deleted elsewhere → 404 not-found copy, no recreate');
        await seedCreate(ORG, 'EXAMPLE_GONE', 'seed');
        const page = await openSecrets();
        await click(page, `document.querySelector('[data-secret-replace="EXAMPLE_GONE"]')`);
        await waitTrue(page, `${q('[data-testid=secrets-form]')}?.dataset.mode === 'replace'`, 'replace');
        await insertText(page, track(sentinel('B')));
        await seedDelete(ORG, 'EXAMPLE_GONE');
        const from = LEDGER.length;
        await submit(page);
        await waitTrue(page, `!!${q('[data-testid=secrets-form-failure]')}`, 'failure');
        check('404 secret_not_found', muts(from).map((r) => [r.status, r.code]), [[404, 'secret_not_found']]);
        check('not-found copy', (await text(page)).includes('no longer exists in Org Secrets'), true);
        check('submit disabled (no retry for removed name)', await ev(page, `${q('[data-testid=secrets-form] button[type=submit]')}.disabled`), true);
        check('no recreate', (await listMeta(ORG)).secrets.some((r) => r.name === 'EXAMPLE_GONE'), false);
        await click(page, byText('[data-testid=secrets-form] button', 'Cancel'));
        if (await gateOpen(page)) await click(page, `Array.from(document.querySelectorAll('[role=dialog] button,[role=alertdialog] button')).find(b => /^(Discard|放弃)/.test(b.textContent.trim()))`);
        await closePage(page); end();
      }

      if (want('C12')) {
        begin('C12', 'Delete: Cancel sends nothing; confirm sends one DELETE; row removed');
        await seedCreate(ORG, 'EXAMPLE_TO_DELETE', 'seed');
        const page = await openSecrets();
        const from = LEDGER.length;
        await click(page, byLabel('Delete EXAMPLE_TO_DELETE'));
        await waitTrue(page, `!!${q('[data-testid=secrets-delete]')}`, 'confirm');
        check('confirmation names secret, org, computer', await ev(page, `${q('[data-testid=secrets-delete]')}.innerText.includes('EXAMPLE_TO_DELETE') && ${q('[data-testid=secrets-delete]')}.innerText.includes('demo') && ${q('[data-testid=secrets-delete]')}.innerText.includes('This computer')`), true);
        await click(page, byText('[data-testid=secrets-delete] button', 'Cancel'));
        check('Cancel: 0 requests', muts(from).length, 0);
        await click(page, byLabel('Delete EXAMPLE_TO_DELETE'));
        await waitTrue(page, `!!${q('[data-testid=secrets-delete]')}`, 'confirm');
        await click(page, byText('[data-testid=secrets-delete] button', 'Delete secret'));
        await waitTrue(page, `!${q('[data-testid=secrets-delete]')}`, 'closed');
        await sleep(400);
        check('one DELETE 200', muts(from).map((r) => [r.method, r.status]), [['DELETE', 200]]);
        check('success copy', (await notice(page)).includes('Secret deleted.'), true);
        check('row removed', (await rows(page)).includes('EXAMPLE_TO_DELETE'), false);
        await closePage(page); end();
      }

      if (want('C13')) {
        begin('C13', 'Delete a name already deleted elsewhere → 404, refetch, no success');
        await seedCreate(ORG, 'EXAMPLE_RACE', 'seed');
        const page = await openSecrets();
        await click(page, byLabel('Delete EXAMPLE_RACE'));
        await waitTrue(page, `!!${q('[data-testid=secrets-delete]')}`, 'confirm');
        await seedDelete(ORG, 'EXAMPLE_RACE');
        const from = LEDGER.length;
        await click(page, byText('[data-testid=secrets-delete] button', 'Delete secret'));
        await waitTrue(page, `!!${q('[data-testid=secrets-delete-failure]')}`, 'failure');
        await sleep(400);
        check('404', muts(from).map((r) => [r.status, r.code]), [[404, 'secret_not_found']]);
        check('row gone via refetch, no success', [(await rows(page)).includes('EXAMPLE_RACE'), (await notice(page)).includes('deleted')], [false, false]);
        await closePage(page); end();
      }

      if (want('C18')) {
        begin('C18/C18b/C19/C20', 'Unsent draft: prompt on nav/Escape/Cancel; keep preserves; discard clears; stale consent');
        const page = await openSecrets();
        await clickNew(page);
        const VA = track(sentinel('A'));
        await fillNew(page, 'EXAMPLE_DRAFT', VA);
        const from = LEDGER.length;
        await click(page, byText('aside a', 'General'));
        await sleep(300);
        check('nav → prompt', await gateOpen(page), true);
        check('Keep editing focused', await ev(page, `document.activeElement?.textContent?.trim()`), 'Keep editing');
        await capture(page, '17-discard-prompt-P-V1-L-en', { state: 'discard prompt', view: 'V1', theme: 'light', locale: 'en', evidence: 'real' });
        // C19: typing/Enter behind the prompt changes nothing.
        // Real key events go to the focused element (as user typing does).
        // CDP Input.insertText is an editing command on the frame's last
        // selection, not keyboard input, so it is not used here.
        for (const ch of 'zzz') {
          await cdp.send('Input.dispatchKeyEvent', { type: 'keyDown', key: ch, code: 'KeyZ', windowsVirtualKeyCode: 90, text: ch }, page.sessionId);
          await cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', key: ch, code: 'KeyZ', windowsVirtualKeyCode: 90 }, page.sessionId);
        }
        check('C19 typing behind the prompt changes nothing', (await value(page)) === VA, true);
        await enter(page);
        await sleep(300);
        // Enter activates the focused Keep editing button (the default).
        check('C19 Enter = Keep editing; value intact; 0 requests', [await gateOpen(page), (await value(page)) === VA, muts(from).length], [false, true, 0]);
        await click(page, byText('aside a', 'General'));
        await sleep(300);
        await key(page, 'Tab', 'Tab', 9);
        check('focus trapped in prompt', await ev(page, `!!document.activeElement.closest('[role=dialog],[role=alertdialog]')`), true);
        await escape(page);
        await sleep(300);
        check('Escape = keep editing (same value, same page)', [await gateOpen(page), await value(page) === VA, await ev(page, 'location.pathname')], [false, true, `/orgs/${ORG}/settings/secrets`]);
        // Escape in form → prompt; Keep editing.
        await click(page, q('[data-secret-value]'));
        await escape(page);
        await sleep(300);
        check('Escape in form → prompt', await gateOpen(page), true);
        await click(page, byText('[role=dialog] button,[role=alertdialog] button', 'Keep editing'));
        // C20: edit then leave → prompt again.
        await click(page, q('[data-secret-value]'));
        await insertText(page, 'more');
        await click(page, byText('[data-testid=secrets-form] button', 'Cancel'));
        await sleep(300);
        check('Cancel after a new edit → prompt again', await gateOpen(page), true);
        await click(page, `Array.from(document.querySelectorAll('[role=dialog] button,[role=alertdialog] button')).find(b => /^(Discard|放弃)/.test(b.textContent.trim()))`);
        await sleep(300);
        check('C18b discard: form gone, P5', [await ev(page, `!!${q('[data-testid=secrets-form]')}`), await leak(page)], [false, noLeak]);
        await clickNew(page);
        check('reopen blank', [await ev(page, `${q('[data-testid=secrets-form] input')}.value`), await value(page)], ['', '']);
        check('0 mutations', muts(from).length, 0);
        await click(page, byText('[data-testid=secrets-form] button', 'Cancel'));
        await closePage(page); end();
      }

      if (want('C47')) {
        begin('C47', 'O-CONCEAL (i)–(iv) in Chrome, light and dark');
        for (const theme of ['light', 'dark']) {
          const page = await openSecrets({ theme });
          await clickNew(page);
          await click(page, q('[data-secret-value]'));
          check(`${theme} (i) computed disc`, await ev(page, `getComputedStyle(${q('[data-secret-value]')}).webkitTextSecurity`), 'disc');
          await insertText(page, 'WWWW\nMMMM  ');
          await ev(page, `document.activeElement.blur(), true`);
          const a = await clipShot(page, '[data-secret-value]');
          await click(page, q('[data-secret-value]'));
          await ev(page, `(() => { const el = ${q('[data-secret-value]')}; el.select(); return true; })()`);
          await insertText(page, 'iiii\nllll  ');
          await ev(page, `document.activeElement.blur(), true`);
          const b = await clipShot(page, '[data-secret-value]');
          check(`${theme} (ii) glyph-independent clip`, a !== null && a === b, true);
          check(`${theme} (iii) no reveal/copy control`, await ev(page, `!Array.from(${q('[data-testid=secrets-form]')}.querySelectorAll('button')).some(b => /show|reveal|copy|显示|复制/i.test(b.textContent + (b.getAttribute('aria-label')||'')))`), true);
          check(`${theme} (iv) copy/cut/dragstart prevented`, await ev(page, `['copy','cut','dragstart'].map(t => { const e = new Event(t, {bubbles:true,cancelable:true}); ${q('[data-secret-value]')}.dispatchEvent(e); return e.defaultPrevented; })`), [true, true, true]);
          await click(page, byText('[data-testid=secrets-form] button', 'Cancel'));
          if (await gateOpen(page)) await click(page, `Array.from(document.querySelectorAll('[role=dialog] button,[role=alertdialog] button')).find(b => /^(Discard|放弃)/.test(b.textContent.trim()))`);
          await closePage(page);
        }
        end();
      }

      if (want('C23b')) {
        begin('C23b', 'Live locale EN→ZH→EN keeps nodes, focus, selection and value; zero /api requests (V1 and V4 ZH)');
        for (const view of ['V1', 'V4']) {
          const page = await openSecrets({ view });
          await clickNew(page);
          const VA = track(sentinel('A'));
          await fillNew(page, 'EXAMPLE_LOCALE', VA);
          await ev(page, `(() => { const el = ${q('[data-secret-value]')}; el.setSelectionRange(2, 5); window.__ed = el; window.__form = ${q('[data-testid=secrets-form]')}; return true; })()`);
          const from = LEDGER.length;
          for (const locale of ['zh-CN', 'en']) {
            const other = await openPage('/__blank');
            await ev(other, `(localStorage.setItem(${JSON.stringify(LOCALE_KEY)}, ${JSON.stringify(locale)}), true)`);
            await closePage(other);
            await waitTrue(page, `document.documentElement.lang === ${JSON.stringify(locale)} || ${q('[data-settings-page=secrets] h2')}.textContent === ${JSON.stringify(locale === 'en' ? 'Org Secrets' : '组织密钥')}`, `locale ${locale}`);
            await sleep(300);
            const st = await ev(page, `(() => { const el = ${q('[data-secret-value]')}; return { sameEditor: el === window.__ed, sameForm: ${q('[data-testid=secrets-form]')} === window.__form, focus: document.activeElement === el, sel: [el.selectionStart, el.selectionEnd], heading: ${q('[data-settings-page=secrets] h2')}.textContent }; })()`);
            check(`${view} → ${locale} identity/focus/selection`, [st.sameEditor, st.sameForm, st.focus, st.sel], [true, true, true, [2, 5]]);
            check(`${view} → ${locale} value unchanged`, (await value(page)) === VA, true);
            if (locale === 'zh-CN') {
              check(`${view} ZH heading`, st.heading, '组织密钥');
              await capture(page, `C23b-unsent-new-P-${view}-L-zh-CN`, { state: 'C23b unsent New after live switch', view, theme: 'light', locale: 'zh-CN', evidence: 'real' });
            }
          }
          check(`${view} zero /api requests in switch window`, LEDGER.slice(from).filter((r) => r.path.startsWith('/api/')).length, 0);
          await closePage(page);
        }
        end();
      }
    }

    if (phase === 'FX') {
      const LONG = 'EXAMPLE_VERY_LONG_INTEGRATION_CREDENTIAL_NAME_FOR_WRAPPING_CHECKS_PRIMARY_REGION';
      const isMut = (ctx, method) => ctx.method === method && /\/secrets/.test(ctx.path) && !/key-status|operations/.test(ctx.path);
      const once = (pred, fn) => { let used = false; return async (ctx) => { if (used || !pred(ctx)) return 'forward'; used = true; return fn(ctx); }; };
      const discardIfPrompt = async (page) => { if (await gateOpen(page)) await click(page, `Array.from(document.querySelectorAll('[role=dialog] button,[role=alertdialog] button')).find(b => /^(Discard|放弃)/.test(b.textContent.trim()))`); };
      const lostAfterCommit = (method) => once((c) => isMut(c, method), async (ctx) => { const up = await ctx.forward(); ctx.row.status = up.status; ctx.destroy('FX-LOST'); return 'handled'; });

      if (want('C03')) {
        begin('C03', 'Loading OS01 (FX-HOLD-GET)', 'fixture');
        fixture = once((c) => c.method === 'GET' && /\/secrets$/.test(c.path), async (ctx) => { await sleep(3000); return 'forward'; });
        const page = await openPage(`/orgs/${ORG}/settings/secrets`);
        await waitTrue(page, `!!${q('[data-testid=secrets-loading]')}`, 'loading');
        check('loading copy, busy, no rows, New absent', await ev(page, `(() => { const l = ${q('[data-testid=secrets-loading]')}; return [l.innerText.includes('Loading Org Secrets…'), l.getAttribute('aria-busy'), !!document.querySelector('[data-secret-row]'), !!document.querySelector('[data-testid=secrets-empty]')]; })()`), [true, 'true', false, false]);
        await capture(page, '3-loading-P-V1-L-en', { state: 'OS01 loading', view: 'V1', theme: 'light', locale: 'en', evidence: 'fixture FX-HOLD-GET' });
        await paneReady(page); fixture = null; await closePage(page); end();
      }

      if (want('C40')) {
        begin('C40', 'Load failure OS14 (FX-503R); V1 EN/ZH, V4 EN/ZH', 'fixture');
        for (const [view, locale] of [['V1', 'en'], ['V1', 'zh-CN'], ['V4', 'en'], ['V4', 'zh-CN']]) {
          fixture = async (ctx) => { if (ctx.method === 'GET' && /\/secrets$/.test(ctx.path)) { ctx.respond(503, { detail: { code: 'store_unavailable', message: 'store_unavailable' } }, 'FX-503R'); return 'handled'; } return 'forward'; };
          const page = await openSecrets({ view, locale });
          if (view === 'V1' && locale === 'en') {
            check('OS14 copy with org and computer', (await text(page)).includes('Couldn’t load Org Secrets for demo on This computer.'), true);
            check('not shown as empty; New not offered', [await ev(page, `!!${q('[data-testid=secrets-empty]')}`), await ev(page, `Array.from(document.querySelectorAll('button')).some(b => b.textContent.includes('New org secret') && !b.disabled)`)], [false, false]);
            check('daemon message never shown', (await text(page)).includes('store_unavailable'), false);
          }
          await capture(page, `15-load-error-P-${view}-L-${locale}`, { state: 'OS14 load failure', view, theme: 'light', locale, evidence: 'fixture FX-503R' });
          fixture = null;
          if (view === 'V1' && locale === 'en') {
            const from = LEDGER.length;
            await click(page, `Array.from(document.querySelectorAll('button')).find(b => b.textContent.includes('Retry loading Org Secrets'))`);
            await paneReady(page);
            await waitTrue(page, `!!${q('[data-testid=secrets-list]')}`, 'list');
            check('Retry sends a GET only', [gets(from, /\/secrets$/).length >= 1, muts(from).length], [true, 0]);
          }
          await closePage(page);
        }
        end();
      }

      if (want('C14')) {
        begin('C14', 'Response lost after commit (FX-LOST POST) → OS13 hold; Check → committed → success; no second POST', 'fixture');
        const VA = track(sentinel('A'));
        for (const [view, theme, locale] of [['V1', 'light', 'en'], ['V1', 'dark', 'en'], ['V1', 'light', 'zh-CN'], ['V1', 'dark', 'zh-CN'], ['V3', 'light', 'en'], ['V4', 'light', 'en'], ['V4', 'light', 'zh-CN']]) {
          const name = `EXAMPLE_LOST_${view}_${theme}_${locale.replace('-', '')}`.toUpperCase();
          const page = await openSecrets({ view, theme, locale });
          await clickNew(page); await fillNew(page, name, VA);
          fixture = lostAfterCommit('POST');
          const from = LEDGER.length;
          await submit(page);
          await waitTrue(page, `${q('[data-testid=secrets-form]')}?.dataset.phase === 'unknown'`, 'unknown');
          fixture = null;
          const main = view === 'V1' && theme === 'light' && locale === 'en';
          if (main) {
            check('OS13 copy + Check result', [(await text(page)).includes('The save result is unknown. Check the result before trying again.'), await ev(page, `!!Array.from(document.querySelectorAll('button')).find(b => b.textContent.trim() === 'Check result')`)], [true, true]);
            check('editor read-only; no Save/Cancel/Discard', await ev(page, `[${q('[data-secret-value]')}.readOnly, !!${q('[data-testid=secrets-form] button[type=submit]')}, Array.from(document.querySelectorAll('button')).some(b => /^Cancel$|Discard/.test(b.textContent.trim()))]`), [true, false, false]);
            check('Replace/Delete/New disabled while held', await ev(page, `Array.from(document.querySelectorAll('[data-secret-row] button')).every(b => b.disabled)`), true);
            check('P4 leak (editor only)', await leak(page), editorOnly);
            // C45: Enter in the read-only editor and a nav attempt send nothing; nav is held.
            await click(page, q('[data-secret-value]')); await enter(page);
            await click(page, byText('aside a', 'General'));
            await sleep(400);
            check('C21b nav held (hold panel, no discard)', [await holdOpen(page), await ev(page, `Array.from(document.querySelectorAll('[role=dialog] button,[role=alertdialog] button')).some(b => /^(Discard|放弃)/.test(b.textContent.trim()))`), await ev(page, 'location.pathname')], [true, false, `/orgs/${ORG}/settings/secrets`]);
            await capture(page, '9-held-nav-unknown-P-V1-L-en', { state: 'unknown hold panel on nav', view, theme, locale, evidence: 'fixture FX-LOST' });
            await click(page, `Array.from(document.querySelectorAll('[role=dialog] button,[role=alertdialog] button')).find(b => /^Back to/.test(b.textContent.trim()))`);
            await sleep(300);
            check('one UI attempt (one operation id) so far', attempts(from), 1);
            check('any browser resend reused the id and was refused (operation_reused), never a second write', muts(from).slice(1).every((r) => r.code === 'operation_reused' || r.status === 'destroyed'), true);
            await capture(page, `11-unknown-P-${view}-L-en`, { state: 'OS13 unknown (create)', view, theme, locale, evidence: 'fixture FX-LOST' });
            await click(page, byText('button', 'Check result'));
            await waitTrue(page, `!${q('[data-testid=secrets-form]')}`, 'resolved');
            await sleep(300);
            check('committed → success copy, row present', [(await notice(page)).includes('Secret saved.'), (await rows(page)).includes(name)], [true, true]);
            check('no second attempt; one GET operations', [attempts(from), gets(from, /\/operations\//).length], [1, 1]);
            check('daemon committed exactly once', (await listMeta(ORG)).secrets.filter((r) => r.name === name).length, 1);
            check('P5 leak none', await leak(page), noLeak);
          } else {
            await capture(page, `11-unknown-P-${view}-${theme === 'light' ? 'L' : 'D'}-${locale}`, { state: 'OS13 unknown (create)', view, theme, locale, evidence: 'fixture FX-LOST' });
            await click(page, `Array.from(document.querySelectorAll('button')).find(b => /Check result|检查结果/.test(b.textContent))`);
            await waitTrue(page, `!${q('[data-testid=secrets-form]')}`, 'resolved');
          }
          await closePage(page);
        }
        end();
      }

      if (want('C15')) {
        begin('C15', 'Never arrived (FX-PRE) → unknown stays held across 3 checks; no release; no "not saved"', 'fixture');
        const page = await openSecrets();
        await clickNew(page); await fillNew(page, 'EXAMPLE_NEVER_ARRIVED', track(sentinel('A')));
        // Every send of this attempt (incl. a browser-level resend) is dropped before forwarding.
        fixture = async (ctx) => { if (isMut(ctx, 'POST')) { ctx.destroy('FX-PRE'); return 'handled'; } return 'forward'; };
        const from = LEDGER.length;
        await submit(page);
        await waitTrue(page, `${q('[data-testid=secrets-form]')}?.dataset.phase === 'unknown'`, 'unknown');
        fixture = null;
        for (let i = 0; i < 3; i++) {
          await click(page, byText('button', 'Check result'));
          await waitTrue(page, `(${q('[data-testid=secrets-unknown]')}?.innerText||'').includes('still unknown')`, 'still');
          await sleep(200);
        }
        const ops = LEDGER.slice(from).filter((r) => /\/operations\//.test(r.path)).map((r) => r.path);
        check('3 checks, same operation id', [ops.length, new Set(ops).size], [3, 1]);
        check('still held, read-only, no success, no "not saved"', await ev(page, `[${q('[data-testid=secrets-form]')}.dataset.phase, ${q('[data-secret-value]')}.readOnly, document.body.innerText.includes('Secret saved'), /hasn’t been saved|not saved/.test(document.body.innerText)]`), ['unknown', true, false, false]);
        check('no release/acknowledge control', await ev(page, `Array.from(document.querySelectorAll('button')).some(b => /release|acknowledge|discard|dismiss/i.test(b.textContent))`), false);
        check('daemon saw no write', (await listMeta(ORG)).secrets.some((r) => r.name === 'EXAMPLE_NEVER_ARRIVED'), false);
        check('UI sent exactly 1 mutation attempt (one operation id)', attempts(from), 1);
        await capture(page, '12-still-unknown-P-V1-L-en', { state: 'C15 still unknown', view: 'V1', theme: 'light', locale: 'en', evidence: 'fixture FX-PRE' });
        await closePage(page); end();
      }

      if (want('C16')) {
        begin('C16', 'Resend (FX-REPLAY) → 409 operation_reused = unknown; Check → committed', 'fixture');
        const page = await openSecrets();
        await clickNew(page); await fillNew(page, 'EXAMPLE_REPLAYED', track(sentinel('A')));
        fixture = once((c) => isMut(c, 'POST'), async (ctx) => { await ctx.forward(); const second = await ctx.forward(); ctx.respond(second.status, JSON.parse(second.body.toString('utf8')), 'FX-REPLAY'); return 'handled'; });
        const from = LEDGER.length;
        await submit(page);
        await waitTrue(page, `${q('[data-testid=secrets-form]')}?.dataset.phase === 'unknown'`, 'unknown');
        fixture = null;
        check('409 operation_reused shown as unknown', [muts(from)[0]?.code, (await text(page)).includes('The save result is unknown')], ['operation_reused', true]);
        await click(page, byText('button', 'Check result'));
        await waitTrue(page, `!${q('[data-testid=secrets-form]')}`, 'resolved');
        check('success after check', (await notice(page)).includes('Secret saved.'), true);
        await closePage(page); end();
      }

      if (want('C17')) {
        begin('C17/C17D', 'Replace and Delete responses lost → OS13 wording; Check → committed', 'fixture');
        const page = await openSecrets();
        await click(page, `document.querySelector('[data-secret-replace="EXAMPLE_SERVICE_PASSWORD"]')`);
        await waitTrue(page, `${q('[data-testid=secrets-form]')}?.dataset.mode === 'replace'`, 'replace');
        await insertText(page, track(sentinel('B')));
        fixture = lostAfterCommit('PUT');
        await submit(page);
        await waitTrue(page, `${q('[data-testid=secrets-form]')}?.dataset.phase === 'unknown'`, 'unknown');
        fixture = null;
        check('replace unknown copy', (await text(page)).includes('The replace result is unknown.'), true);
        await click(page, byText('button', 'Check result'));
        await waitTrue(page, `!${q('[data-testid=secrets-form]')}`, 'resolved');
        check('replace success', (await notice(page)).includes('Value replaced.'), true);
        await seedCreate(ORG, 'EXAMPLE_DEL_LOST', 'seed');
        await click(page, `Array.from(document.querySelectorAll('button')).find(b => b.textContent.includes('Retry loading')) || document.body`);
        await closePage(page);
        const p2 = await openSecrets();
        await click(p2, byLabel('Delete EXAMPLE_DEL_LOST'));
        await waitTrue(p2, `!!${q('[data-testid=secrets-delete]')}`, 'confirm');
        fixture = lostAfterCommit('DELETE');
        await click(p2, byText('[data-testid=secrets-delete] button', 'Delete secret'));
        await waitTrue(p2, `${q('[data-testid=secrets-delete]')}?.dataset.phase === 'unknown'`, 'unknown');
        fixture = null;
        check('delete unknown copy, row kept', [(await text(p2)).includes('The delete result is unknown.'), (await rows(p2)).includes('EXAMPLE_DEL_LOST')], [true, true]);
        await click(p2, byText('button', 'Check result'));
        await waitTrue(p2, `!${q('[data-testid=secrets-delete]')}`, 'resolved');
        await sleep(400);
        check('delete success, row removed', [(await notice(p2)).includes('Secret deleted.'), (await rows(p2)).includes('EXAMPLE_DEL_LOST')], [true, false]);
        await closePage(p2); end();
      }

      if (want('C42')) {
        begin('C42', 'Mismatched/malformed receipts never prove success', 'fixture');
        const page = await openSecrets();
        await clickNew(page); await fillNew(page, 'EXAMPLE_RECEIPT_CHECK', track(sentinel('A')));
        fixture = lostAfterCommit('POST');
        await submit(page);
        await waitTrue(page, `${q('[data-testid=secrets-form]')}?.dataset.phase === 'unknown'`, 'unknown');
        for (const [label, rewrite] of [
          ['action', (j) => ({ ...j, action: 'replace' })], ['name', (j) => ({ ...j, name: 'EXAMPLE_OTHER' })],
          ['id', (j) => ({ ...j, operation_id: '00000000-0000-4000-8000-000000000000' })], ['malformed', (j) => ({ ...j, extra: true })],
        ]) {
          fixture = once((c) => /\/operations\//.test(c.path), async (ctx) => { const up = await ctx.forward(); ctx.respond(200, rewrite(JSON.parse(up.body.toString('utf8'))), `FX-RCPT-${label}`); return 'handled'; });
          await click(page, byText('button', 'Check result'));
          await waitTrue(page, `(${q('[data-testid=secrets-unknown]')}?.innerText||'').includes('still unknown')`, 'still');
          check(`${label}: still held, no success`, [await ev(page, `${q('[data-testid=secrets-form]')}?.dataset.phase`), (await notice(page)).includes('saved')], ['unknown', false]);
          await sleep(200);
        }
        fixture = null;
        await click(page, byText('button', 'Check result'));
        await waitTrue(page, `!${q('[data-testid=secrets-form]')}`, 'resolved');
        check('genuine receipt resolves', (await notice(page)).includes('Secret saved.'), true);
        await closePage(page); end();
      }

      if (want('C43')) {
        begin('C43', '503 after commit (FX-503C) is UNKNOWN, not a failure', 'fixture');
        const page = await openSecrets();
        await clickNew(page); await fillNew(page, 'EXAMPLE_503_AFTER', track(sentinel('A')));
        fixture = once((c) => isMut(c, 'POST'), async (ctx) => { await ctx.forward(); ctx.respond(503, { detail: { code: 'store_unavailable', message: 'store_unavailable' } }, 'FX-503C'); return 'handled'; });
        await submit(page);
        await waitTrue(page, `${q('[data-testid=secrets-form]')}?.dataset.phase === 'unknown'`, 'unknown');
        fixture = null;
        check('OS13 not OS12', [(await text(page)).includes('The save result is unknown'), (await text(page)).includes('It hasn’t been saved')], [true, false]);
        await click(page, byText('button', 'Check result'));
        await waitTrue(page, `!${q('[data-testid=secrets-form]')}`, 'resolved');
        check('resolved as saved', (await notice(page)).includes('Secret saved.'), true);
        await closePage(page); end();
      }

      if (want('C13r')) {
        begin('C13r', 'Confirmed delete refusal (FX-401) keeps the row; Retry delete needs a fresh confirmation with a new id', 'fixture');
        const page = await openSecrets();
        await click(page, byLabel('Delete EXAMPLE_API_TOKEN'));
        await waitTrue(page, `!!${q('[data-testid=secrets-delete]')}`, 'confirm');
        fixture = once((c) => isMut(c, 'DELETE'), async (ctx) => { ctx.respond(401, { detail: { code: 'unauthorized', message: 'unauthorized' } }, 'FX-401'); return 'handled'; });
        const from = LEDGER.length;
        await click(page, byText('[data-testid=secrets-delete] button', 'Delete secret'));
        await waitTrue(page, `!!${q('[data-testid=secrets-delete-failure]')}`, 'failed');
        fixture = null;
        check('delete-failed copy, row kept', [(await text(page)).includes('Couldn’t delete this secret for demo on This computer.'), (await rows(page)).includes('EXAMPLE_API_TOKEN')], [true, true]);
        await click(page, byText('[data-testid=secrets-delete] button', 'Retry delete'));
        await sleep(200);
        check('fresh confirmation, focus Cancel, nothing sent yet', [await ev(page, `${q('[data-testid=secrets-delete]')}.dataset.phase`), await ev(page, `document.activeElement?.textContent?.trim()`), muts(from).length], ['confirm', 'Cancel', 1]);
        await click(page, byText('[data-testid=secrets-delete] button', 'Cancel'));
        await closePage(page); end();
      }

      if (want('C28F')) {
        begin('C28F', 'key_locked 423 (FX-423) on create → locked-not-saved copy, draft kept', 'fixture');
        const page = await openSecrets();
        await clickNew(page);
        const VA = track(sentinel('A'));
        await fillNew(page, 'EXAMPLE_LOCKED_423', VA);
        fixture = once((c) => isMut(c, 'POST'), async (ctx) => { ctx.respond(423, { detail: { code: 'key_locked', message: 'key_locked' } }, 'FX-423'); return 'handled'; });
        await submit(page);
        await waitTrue(page, `!!${q('[data-testid=secrets-form-failure]')}`, 'failure');
        fixture = null;
        check('copy, draft kept, no success', [(await text(page)).includes('Secrets are locked, so this hasn’t been saved.'), (await value(page)) === VA, (await notice(page)).includes('saved')], [true, true, false]);
        check('P3 leak editor only', await leak(page), editorOnly);
        await capture(page, '5-error-locked-P-V1-L-en', { state: 'invalid/error (423)', view: 'V1', theme: 'light', locale: 'en', evidence: 'fixture FX-423' });
        await click(page, byText('[data-testid=secrets-form] button', 'Cancel'));
        await sleep(300);
        await discardIfPrompt(page);
        await closePage(page);
        for (const [view, locale] of [['V1', 'zh-CN'], ['V4', 'en'], ['V4', 'zh-CN']]) {
          const p = await openSecrets({ view, locale });
          await clickNew(p); await fillNew(p, 'EXAMPLE_LOCKED_423', VA);
          fixture = once((c) => isMut(c, 'POST'), async (ctx) => { ctx.respond(423, { detail: { code: 'key_locked', message: 'key_locked' } }, 'FX-423'); return 'handled'; });
          await submit(p);
          await waitTrue(p, `!!${q('[data-testid=secrets-form-failure]')}`, 'failure');
          fixture = null;
          await capture(p, `5-error-locked-P-${view}-L-${locale}`, { state: 'invalid/error (423)', view, theme: 'light', locale, evidence: 'fixture FX-423' });
          await click(p, `Array.from(document.querySelectorAll('[data-testid=secrets-form] button')).find(b => /Cancel|取消/.test(b.textContent))`);
          await sleep(300);
          await discardIfPrompt(p);
          await closePage(p);
        }
        end();
      }

      if (want('C21')) {
        begin('C21', 'Pending save holds same-org settings navigation (General link); on release the result lands, then the navigation completes', 'fixture');
        for (const [view, locale] of [['V1', 'en'], ['V1', 'zh-CN'], ['V4', 'en'], ['V4', 'zh-CN']]) {
          const page = await openSecrets({ view, locale });
          const name = `EXAMPLE_PENDING_${view}_${locale.replace('-', '')}`.toUpperCase();
          await clickNew(page); await fillNew(page, name, track(sentinel('A')));
          let release;
          fixture = once((c) => isMut(c, 'POST'), async (ctx) => { await new Promise((ok) => { release = ok; }); return 'forward'; });
          await submit(page);
          await waitTrue(page, `${q('[data-testid=secrets-form]')}?.dataset.phase === 'pending'`, 'pending');
          await capture(page, `9-pending-P-${view}-L-${locale}`, { state: 'OS07 pending', view, theme: 'light', locale, evidence: 'fixture FX-DELAY' });
          if (view === 'V1' && locale === 'en') {
            check('Saving… shown; no Cancel', [(await text(page)).includes('Saving…'), await ev(page, `Array.from(${q('[data-testid=secrets-form]')}.querySelectorAll('button')).some(b => b.textContent.trim() === 'Cancel')`)], [true, false]);
            await click(page, byText('aside a', 'General'));
            await sleep(400);
            check('nav held with no Discard', [await holdOpen(page), await ev(page, `Array.from(document.querySelectorAll('[role=dialog] button,[role=alertdialog] button')).some(b => /^(Discard|放弃)/.test(b.textContent.trim()))`)], [true, false]);
            release(); fixture = null;
            await waitTrue(page, `location.pathname.endsWith('/settings/organization')`, 'transition completed after result', 15000);
            check('transition completed after the result', await ev(page, 'location.pathname'), `/orgs/${ORG}/settings/organization`);
            check('save committed for demo', (await listMeta(ORG)).secrets.some((r) => r.name === name), true);
          } else {
            release(); fixture = null;
            await waitTrue(page, `!${q('[data-testid=secrets-form]')}`, 'resolved');
          }
          await closePage(page);
        }
        end();
      }

      if (want('C39')) {
        begin('C39', 'Refresh fails after a confirmed save (FX-REFRESH-FAIL) → OS08 refresh copy; Retry sends GET only', 'fixture');
        const page = await openSecrets();
        await clickNew(page); await fillNew(page, 'EXAMPLE_REFRESH_FAIL', track(sentinel('A')));
        let created = false;
        fixture = async (ctx) => {
          if (isMut(ctx, 'POST')) { created = true; return 'forward'; }
          if (created && ctx.method === 'GET' && /\/secrets$/.test(ctx.path)) { created = false; ctx.respond(503, { detail: { code: 'store_unavailable', message: 'store_unavailable' } }, 'FX-REFRESH-FAIL'); return 'handled'; }
          return 'forward';
        };
        await submit(page);
        await waitTrue(page, `(${q('[data-testid=secrets-live]')}?.innerText||'').includes('Couldn’t refresh the list')`, 'refresh failed');
        fixture = null;
        const from = LEDGER.length;
        await click(page, `Array.from(document.querySelectorAll('button')).find(b => b.textContent.trim() === 'Retry loading Org Secrets')`);
        await sleep(800);
        check('Retry: GET only, 0 mutations', [gets(from, /\/secrets$/).length >= 1, muts(from).length], [true, 0]);
        await closePage(page); end();
      }

      if (want('C26F')) {
        begin('C26F', 'Check status (FX-KS + labelled locked list): checking, locked, available, failure; one in flight', 'fixture');
        let state = 'locked';
        let holdKs = null;
        fixture = async (ctx) => {
          if (ctx.method === 'GET' && /\/secrets$/.test(ctx.path) && state === 'locked') { const up = await ctx.forward(); const j = JSON.parse(up.body.toString('utf8')); ctx.respond(200, { ...j, key_state: 'locked' }, 'FX-LOCKED-LIST'); return 'handled'; }
          if (/key-status/.test(ctx.path)) {
            if (holdKs) await holdKs;
            if (state === 'fail') { ctx.respond(500, { detail: { code: 'store_unavailable', message: 'store_unavailable' } }, 'FX-KS-fail'); return 'handled'; }
            ctx.respond(200, { key_state: state === 'locked' ? 'locked' : 'available', hold_reason: state === 'locked' ? 'org_secrets_locked' : null }, `FX-KS-${state}`); return 'handled';
          }
          return 'forward';
        };
        const page = await openSecrets();
        await waitTrue(page, `!!${q('[data-testid=secrets-locked]')}`, 'locked');
        let releaseKs; holdKs = new Promise((ok) => { releaseKs = ok; });
        const from = LEDGER.length;
        await click(page, `Array.from(document.querySelectorAll('button')).find(b => b.textContent.trim() === 'Check secrets status')`);
        await sleep(200);
        await click(page, `Array.from(document.querySelectorAll('button')).find(b => b.textContent.trim() === 'Check secrets status')`);
        check('checking copy, button disabled', [(await text(page)).includes('Checking secrets status…'), await ev(page, `Array.from(document.querySelectorAll('button')).find(b => b.textContent.trim() === 'Check secrets status').disabled`)], [true, true]);
        await capture(page, '14-checking-P-V1-L-en', { state: 'OS17 checking', view: 'V1', theme: 'light', locale: 'en', evidence: 'fixture FX-KS' });
        releaseKs(); holdKs = null;
        await sleep(600);
        check('one key-status request; stays locked', [LEDGER.slice(from).filter((r) => /key-status/.test(r.path)).length, await ev(page, `!!${q('[data-testid=secrets-locked]')}`)], [1, true]);
        state = 'fail';
        await click(page, `Array.from(document.querySelectorAll('button')).find(b => b.textContent.trim() === 'Check secrets status')`);
        check('failure copy', await waitTrue(page, `document.body.innerText.includes('Couldn’t check secrets status. Try again.')`, 'fail copy'), true);
        state = 'available';
        await click(page, `Array.from(document.querySelectorAll('button')).find(b => b.textContent.trim() === 'Check secrets status')`);
        await waitTrue(page, `!${q('[data-testid=secrets-locked]')}`, 'available');
        check('available → New enabled, 0 mutations', [await ev(page, `!Array.from(document.querySelectorAll('button')).find(b => b.textContent.includes('New org secret')).disabled`), muts(from).length], [true, 0]);
        fixture = null; await closePage(page); end();
      }

      if (want('C49')) {
        begin('C49', 'Unsupported renderer (FX-NOCONCEAL init script) fails closed', 'fixture');
        const page = await openSecrets({ init: `(() => { const o = CSS.supports.bind(CSS); CSS.supports = (...a) => (String(a[0]).includes('text-security') ? false : o(...a)); })();` });
        check('New/Replace disabled with copy; Delete enabled; no editor', await ev(page, `[Array.from(document.querySelectorAll('button')).find(b => b.textContent.includes('New org secret')).disabled, Array.from(document.querySelectorAll('[data-secret-replace]')).every(b => b.disabled), Array.from(document.querySelectorAll('[data-secret-row] button')).filter(b => b.textContent.trim()==='Delete').every(b => !b.disabled), !!document.querySelector('[data-testid=secrets-conceal-unsupported]'), !!document.querySelector('[data-secret-value]')]`), [true, true, true, true, false]);
        await capture(page, '18-fail-closed-P-V1-L-en', { state: 'C49 fail closed', view: 'V1', theme: 'light', locale: 'en', evidence: 'fixture FX-NOCONCEAL' });
        await closePage(page); end();
      }
    }

    if (phase === 'LK') {
      if (want('C25')) {
        begin('C25', 'Real SU-LOCK: names and times listed; Delete enabled; New/Replace disabled with reason');
        for (const [view, theme, locale] of [['V1', 'light', 'en'], ['V1', 'dark', 'en'], ['V1', 'light', 'zh-CN'], ['V1', 'dark', 'zh-CN'], ['V4', 'light', 'en'], ['V4', 'light', 'zh-CN'], ['V2', 'light', 'en']]) {
          const from = LEDGER.length;
          const page = await openSecrets({ view, theme, locale });
          await waitTrue(page, `!!${q('[data-testid=secrets-locked]')}`, 'locked');
          if (view === 'V1' && theme === 'light' && locale === 'en') {
            check('daemon reports locked (receipt)', (await listMeta(ORG)).key_state, 'locked');
            check('rows listed', (await rows(page)).length >= 3, true);
            check('Delete enabled; New/Replace disabled with reason', await ev(page, `[Array.from(document.querySelectorAll('[data-secret-row] button')).filter(b => b.textContent.trim()==='Delete').every(b => !b.disabled), Array.from(document.querySelectorAll('[data-secret-replace]')).every(b => b.disabled), Array.from(document.querySelectorAll('button')).find(b => b.textContent.includes('New org secret')).disabled, document.body.innerText.includes('Unavailable while secrets are locked.')]`), [true, true, true, true]);
            check('OS15 copy', (await text(page)).includes('Secrets locked. Log in to this computer or unlock its OS keychain, then check status.'), true);
            check('S3 shapes', LEDGER.slice(from).filter((r) => r.shapeOk === false).length, 0);
          }
          await capture(page, `13-locked-P-${view}-${theme === 'light' ? 'L' : 'D'}-${locale}`, { state: 'OS15 locked (real)', view, theme, locale, evidence: 'real' });
          await closePage(page);
        }
        end();
      }
      if (want('C27')) {
        begin('C27', 'Real locked: Delete works (never reads the key)');
        const page = await openSecrets();
        const from = LEDGER.length;
        await click(page, byLabel('Delete EXAMPLE_SERVICE_PASSWORD'));
        await waitTrue(page, `!!${q('[data-testid=secrets-delete]')}`, 'confirm');
        await click(page, byText('[data-testid=secrets-delete] button', 'Delete secret'));
        await waitTrue(page, `!${q('[data-testid=secrets-delete]')}`, 'done');
        await sleep(400);
        check('one DELETE 200, row removed, still locked', [muts(from).map((r) => r.status), (await rows(page)).includes('EXAMPLE_SERVICE_PASSWORD'), await ev(page, `!!${q('[data-testid=secrets-locked]')}`)], [[200], false, true]);
        await closePage(page); end();
      }
    }

    if (phase === 'RC') {
      begin('C26R', 'Real SU-RECOVER: keyring unlocked by controller; Check status → available → New enabled');
      const page = await openSecrets();
      check('starts locked', await waitTrue(page, `!!${q('[data-testid=secrets-locked]')}`, 'locked'), true);
      writeFileSync(join(outDir, 'await-unlock'), '1');
      const deadline = Date.now() + 60000;
      while (!existsSync(join(outDir, 'unlocked')) && Date.now() < deadline) await sleep(200);
      check('controller unlocked', existsSync(join(outDir, 'unlocked')), true);
      const from = LEDGER.length;
      await click(page, `Array.from(document.querySelectorAll('button')).find(b => b.textContent.trim() === 'Check secrets status')`);
      await waitTrue(page, `!${q('[data-testid=secrets-locked]')}`, 'available', 20000);
      check('real key-status available; New enabled; 0 mutations', [LEDGER.slice(from).filter((r) => /key-status/.test(r.path)).map((r) => r.status), await ev(page, `!Array.from(document.querySelectorAll('button')).find(b => b.textContent.includes('New org secret')).disabled`), muts(from).length], [[200], true, 0]);
      await closePage(page); end();
    }

    if (phase === 'RL') {
      begin('C28C', 'Real SU-RELOCK: keyring relocked while the daemon holds the key → stays available; create succeeds');
      const page = await openSecrets();
      check('not shown locked', await ev(page, `!${q('[data-testid=secrets-locked]')}`), true);
      await clickNew(page); await fillNew(page, 'EXAMPLE_AFTER_RELOCK', track(sentinel('A')));
      const from = LEDGER.length;
      await submit(page);
      await waitTrue(page, `!${q('[data-testid=secrets-form]')}`, 'closed');
      check('201 with cached key', muts(from).map((r) => r.status), [201]);
      await closePage(page); end();
    }
  } finally {
    try { cdp?.ws.close(); } catch { /* */ }
    chrome.kill('SIGTERM');
    await sleep(500);
    try { rmSync(udd, { recursive: true, force: true }); } catch { /* */ }
    server.close();
  }

  // S8: daemon logs (scan in memory; booleans only).
  let daemonLogHits = 0;
  const s8 = { filesScanned: 0, bytesScanned: 0, skippedOver50MB: 0, roots: [] };
  const scanFile = (p, st) => {
    if (st.size >= 50e6) { s8.skippedOver50MB++; return; }
    const s = readFileSync(p, 'utf8'); s8.filesScanned++; s8.bytesScanned += st.size;
    if (SENTINELS.some((v) => s.includes(v))) daemonLogHits++;
  };
  const scanDir = (dir, pattern) => { for (const n of readdirSync(dir)) { const p = join(dir, n); const st = statSync(p); if (st.isDirectory()) scanDir(p, pattern); else if (pattern.test(n)) scanFile(p, st); } };
  const LOGISH = /\.(log|out|jsonl)(\.\d+)?$/;
  for (const [root, label] of [[daemonHome, 'daemon-home *.log|*.out|*.jsonl'], [runtimeRoot, 'runtime-root *.log|*.out|*.jsonl']]) {
    if (root && existsSync(root)) { scanDir(root, LOGISH); s8.roots.push(label); }
  }
  if (daemonOut && existsSync(daemonOut)) { scanFile(daemonOut, statSync(daemonOut)); s8.roots.push('daemon stdout/stderr file'); }
  if (sentinelCarry) writeFileSync(sentinelCarry, JSON.stringify(SENTINELS), { mode: 0o600 });
  const leakSummary = {
    sentinelsUsed: SENTINELS.length,
    sentinelsCarried,
    // Zero sentinels make every count below vacuous (nothing to find).
    vacuous: SENTINELS.length === 0,
    S4_console: consoleHits.console, S4_exceptions: consoleHits.exceptions,
    S5_responses: LEDGER.filter((r) => r.resSentinel).length,
    S6_urlOrHeaders: LEDGER.filter((r) => r.urlOrHeaderSentinel).length,
    S6_nonMutationBodies: LEDGER.filter((r) => r.reqBodySentinel && !(['POST', 'PUT'].includes(r.method) && /\/secrets/.test(r.path))).length,
    S8_daemonLogs: daemonLogHits,
    S8_scope: s8,
    // Real responses only; a fixture that deliberately sends a malformed receipt (C42) is excluded.
    S3_shapeViolations: LEDGER.filter((r) => r.shapeOk === false && !r.fixture).length,
    S3_intentionalMalformedFixtures: LEDGER.filter((r) => r.shapeOk === false && r.fixture).length,
    secretsResponsesChecked: LEDGER.filter((r) => r.shapeOk !== null).length,
  };
  const receipt = {
    phase, head, chromeVersion, daemonPort: DAEMON_PORT,
    pass: cases.every((c) => c.pass), cases: cases.map(({ id, title, evidence, pass, checks }) => ({ id, title, evidence, pass, checks: checks.map(({ name, ok, actual, expected }) => ({ name, ok, ...(ok ? {} : { actual, expected }) })) })),
    leak: leakSummary,
    ledger: LEDGER.map(({ _value, ...rest }) => rest),
    screenshots: shots,
  };
  writeFileSync(join(outDir, 'receipt.json'), JSON.stringify(receipt, null, 2));
  console.log(`\nphase ${phase}: ${cases.filter((c) => c.pass).length}/${cases.length} cases pass; leak ${JSON.stringify(leakSummary)}`);
  process.exitCode = receipt.pass && !leakSummary.vacuous && leakSummary.S4_console + leakSummary.S4_exceptions + leakSummary.S5_responses + leakSummary.S6_urlOrHeaders + leakSummary.S6_nonMutationBodies + leakSummary.S8_daemonLogs + leakSummary.S3_shapeViolations === 0 ? 0 : 1;
}

main().catch((error) => { console.error(error.stack || String(error)); process.exitCode = 2; });
