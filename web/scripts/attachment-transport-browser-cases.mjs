#!/usr/bin/env node
/**
 * Attachment transport browser evidence (THR-413 P7). Not a required check.
 *
 * Drives the installed Chrome (CDP) or Firefox (geckodriver) with a disposable
 * profile against a disposable daemon from attachment-transport-venue.py. The
 * page is the ordinary production build. The main/memory/slow groups bundle
 * the transport module beside it; shipping uses only the app's own composers
 * and viewer, without importing or mounting any module in the page. A loopback proxy in
 * this process observes daemon requests and injects the faults the daemon
 * cannot produce. It never records headers other than Range and Content-Range.
 *
 *   node web/scripts/attachment-transport-browser-cases.mjs --venue SCRATCH/venue.json \
 *     --browser chrome|firefox --out DIR --tmp "$TMPDIR/browser-profile" \
 *     [--smoke | --cases a,b | --group main|memory|slow|shipping] [--mutate NAME]
 *
 * --tmp must not exist: it holds the profile and downloads and is removed.
 * --smoke checks the required media labels, then runs only download_names in main.
 * --mutate serves a deliberately broken worker, to prove that a case can fail.
 * Join names with a comma to remove two protections that cover for each other.
 */
import { spawn, execFileSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { createReadStream, existsSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, realpathSync, rmSync, statSync, writeFileSync } from 'node:fs';
import { createServer, request as httpRequest } from 'node:http';
import { dirname, join, resolve } from 'node:path';
import { DatabaseSync } from 'node:sqlite';
import { fileURLToPath } from 'node:url';

const argv = process.argv.slice(2);
const arg = (name, fallback = null) => {
  const i = argv.indexOf(`--${name}`);
  return i >= 0 ? argv[i + 1] : fallback;
};
const WEB = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const venue = JSON.parse(readFileSync(arg('venue'), 'utf8'));
const browserName = arg('browser');
const out = resolve(arg('out'));
const tmp = resolve(arg('tmp'));
const mutation = arg('mutate');
const smoke = argv.includes('--smoke');
const shippingGroup = arg('group', 'main') === 'shipping';
if (shippingGroup && !venue.shipping) throw new Error('shipping needs a fresh venue started with --shipping (isolated synthetic config only)');
if (!shippingGroup && venue.shipping) throw new Error('main/memory/slow need their own fresh venue without --shipping');
if (venue.run_group && venue.run_group !== arg('group', 'main')) throw new Error('this fresh venue belongs to another group');
if (mutation?.startsWith('shipping:') && (!shippingGroup || mutation !== 'shipping:hide-warning')) throw new Error('shipping:hide-warning is the shipping warning negative control');
if (smoke && (arg('cases') || arg('group', 'main') !== 'main' || mutation)) throw new Error('--smoke runs only the unmutated main download_names case');
const { build } = await import(join(WEB, 'node_modules/esbuild/lib/main.js'));
const sleep = (ms) => new Promise((ok) => setTimeout(ok, ms));
const MIB = 1024 * 1024;

const bundled = shippingGroup ? '' : (await build({
  entryPoints: [join(WEB, 'src/lib/attachmentTransport.ts')], bundle: true, format: 'esm', write: false, logLevel: 'error',
})).outputFiles[0].text;
const workerSource = readFileSync(join(WEB, 'public/attachment-stream-worker.js'), 'utf8');

const servedWorker = await (await fetch(`${venue.daemon}/attachment-stream-worker.js`)).text();
if (servedWorker !== workerSource) throw new Error('the venue serves another build of the worker; build web/dist again');

/** Each entry is one credible regression; the replaced text must exist. */
const MUTATIONS = {
  // The key survives its first use.
  'reusable-key': ["  registrations.delete(reg.key);\n  const response = open(reg, 0, reg.size - 1);", '  const response = open(reg, 0, reg.size - 1);'],
  'no-expiry': ['const UNUSED_DOWNLOAD_MS = 30_000;', 'const UNUSED_DOWNLOAD_MS = 300_000;'],
  'no-client-check': ["request.mode === 'navigate' || event.clientId !== reg.owner", 'false'],
  'no-owner-check': ['retire((reg) => reg.owner === owner && reg.key === data.key)', 'retire(() => true)'],
  'no-referrer-check': ['if (!request.referrer || new URL(request.referrer).origin !== self.location.origin)', 'if (false)'],
  'short-is-finished': ["if (count !== expected) throw new Refusal('closed_early');", ''],
  'no-slice-check': ["const problem = res.headers.get('ETag')", "const problem = false && res.headers.get('ETag')"],
  'no-range-check': ["res.headers.get('Content-Range') !== `bytes ${start}-${last}/${reg.size}`", 'false'],
  'no-busy-retry': ['busy < BUSY_DELAYS_MS.length', 'false'],
  'no-refresh': ["if (res.status === 401 && !refreshed)", 'if (false)'],
  'ignore-retire': ["reply({ known: retire((reg) => reg.owner === owner && reg.key === data.key) });", 'reply({ known: true });'],
  // Any failure after the start looks like a normal end of file.
  'failure-is-end': ["        end(response, reasonOf(error));\n        return;", '        finish(response);\n        controller.close();\n        return;'],
  'silent-media': ["void tell(reg, { state: 'error', reason });", ''],
  'no-range': ["? request.headers.get('Range') : null;", '? null : null;'],
  'ascii-name': ["; filename*=UTF-8''${encoded}`", '`'],
  // In the page's module, not the worker.
  'page:trust-any-origin': ['if (!globalThis.isSecureContext)', 'if (false)'],
  'no-ping': ["if (owner) owner.postMessage({ tag: TAG, kind: 'ping' });", 'if (owner) return;'],
  'no-wait-until': ['event.waitUntil(response.closed);', ''],
  // The page's status poll also wakes the worker; this one comes after the slow Download is over.
  'page:no-poll': ['CHECK_MS = 15e3', 'CHECK_MS = 6e5'],
  'no-reregister': ['if (!reg && KEY.test(key)', 'if (false && KEY.test(key)'],
  'whole-range': ['const last = Math.min(response.position + response.next - 1, response.end);', 'const last = response.end;'],
  'always-skip-waiting': ["self.addEventListener('install', () => {", "self.addEventListener('install', () => { self.skipWaiting();"],
  'accept-200': ['if (res.status === 206 || (reg.size', 'if (res.status === 200) return checkedBody(response, res, start, last);\n    if (res.status === 206 || (reg.size'],
  'any-source': ['&& typeof reg.path === \'string\' && SOURCE.test(reg.path)\n', ''],
};
function mutated(source, page = false) {
  let text = source;
  for (const name of mutation?.split(',').filter((n) => !n.startsWith('shipping:') && page === n.startsWith('page:')) ?? []) {
    const [from, to] = MUTATIONS[name];
    if (!text.includes(from)) throw new Error(`mutation ${name} does not apply`);
    text = text.replace(from, () => to);
  }
  return text;
}

const bundle = mutated(bundled, true);
// Existing proxy mutation venue: a realistic CSS regression hides the real
// warning while all storage/admission behavior remains intact. Never edits dist.
const hiddenWarningIndex = mutation === 'shipping:hide-warning'
  ? (await (await fetch(`${venue.daemon}/`)).text()).replace('</head>', '<style>[data-testid="upload-custody-refused"]{display:none!important}</style></head>') : null;

// ---------------------------------------------------------------- proxy

const daemon = new URL(venue.daemon);
const state = { records: [], rules: [], worker: null, index: null, open: 0, maxOpen: 0 };
const isFile = (path) => /\/(attachments|artifacts)\//.test(path);

function sendWorker(res) {
  if (state.worker === 'missing') {
    res.writeHead(404, { 'Content-Type': 'text/plain' }).end('missing');
    return;
  }
  res.writeHead(200, { 'Content-Type': 'text/javascript', 'Cache-Control': 'no-cache' }).end(state.worker ?? mutated(workerSource));
}

const proxy = createServer(async (req, res) => {
  const path = req.url.split('?')[0];
  if (hiddenWarningIndex && !path.startsWith('/api/') && req.headers.accept?.includes('text/html')) return void res.writeHead(200, { 'Content-Type': 'text/html' }).end(hiddenWarningIndex);
  if (path === '/assets/ev-transport.js') return void res.writeHead(200, { 'Content-Type': 'text/javascript' }).end(bundle);
  if (path === '/evil.html') return void res.writeHead(200, { 'Content-Type': 'text/html' }).end('<title>evil</title>');
  if (path === '/attachment-stream-worker.js' && (state.worker !== null || mutation)) return sendWorker(res);
  if (path === '/' && state.index) return void res.writeHead(200, { 'Content-Type': 'text/html' }).end(state.index);
  const watched = isFile(path) || path.startsWith('/attachment-stream') || (shippingGroup && path.startsWith('/api/'));
  // Shipping records route/method/status only: never bodies, proof or auth headers.
  const record = { t: Date.now(), method: req.method, path: path.startsWith('/attachment-stream/') ? '/attachment-stream/…' : shippingGroup ? path : path.split('/').slice(-1)[0], range: req.headers.range ?? null, status: null, contentRange: null, sent: 0, finished: false };
  if (watched) state.records.push(record);
  const rule = watched && !path.startsWith('/attachment-stream') ? state.rules.find((r) => r.when(record)) : null;
  const act = rule?.act(record) ?? {};
  if (act.status) {
    record.status = act.status;
    record.finished = true;
    res.writeHead(act.status, act.headers ?? {}).end(act.body ?? '');
    return;
  }
  if (act.delay) await sleep(act.delay);
  if (res.destroyed) return;
  const headers = { ...req.headers, host: daemon.host };
  if (act.ignoreRange) {
    delete headers.range;
    delete headers['if-range'];
  }
  const upstream = httpRequest({ host: daemon.hostname, port: daemon.port, path: req.url, method: req.method, headers }, (up) => {
    const reply = { ...up.headers, ...(act.replace ?? {}) };
    if (act.chunked) delete reply['content-length'];
    record.status = up.statusCode;
    record.contentRange = reply['content-range'] ?? null;
    res.writeHead(up.statusCode, reply);
    let budget = act.closeAfter ?? Infinity;
    up.on('data', (data) => {
      const part = data.subarray(0, Math.max(0, Math.min(data.length, budget)));
      budget -= part.length;
      record.sent += part.length;
      const more = res.write(part);
      if (budget <= 0) {
        if (act.cleanEnd) res.end();
        else res.destroy();
        upstream.destroy();
        return;
      }
      if (act.stall) up.pause(); // Some bytes, then silence. (Firefox shows no response before the first byte.)
      else if (act.rate) {
        up.pause();
        setTimeout(() => up.resume(), (data.length / act.rate) * 1000);
      } else if (!more) {
        up.pause();
        res.once('drain', () => up.resume());
      }
    });
    up.on('end', () => {
      record.finished = true;
      res.end();
    });
    up.on('error', () => res.destroy());
    up.on('aborted', () => res.destroy());
  });
  // Count payload reads only: the worker script shares the /attachment-stream prefix.
  if ((isFile(path) || path.startsWith('/attachment-stream/')) && record.range !== 'bytes=0-0') { // Not the identity read, whose connection may close late.
    state.open += 1;
    state.maxOpen = Math.max(state.maxOpen, state.open);
    upstream.once('close', () => { state.open -= 1; });
  }
  upstream.on('error', () => res.destroy());
  res.on('close', () => upstream.destroy());
  req.pipe(upstream);
});
await new Promise((ok) => proxy.listen(0, '127.0.0.1', ok));
const PORT = proxy.address().port;
const ORIGIN = `http://127.0.0.1:${PORT}`;

// ---------------------------------------------------------------- browsers

mkdirSync(tmp, { mode: 0o700 }); // Throws when it exists: a profile is never reused.
const profile = join(tmp, 'p');
const downloads = join(tmp, 'd');
const browserHome = join(tmp, 'home');
mkdirSync(browserHome, { mode: 0o700 });
mkdirSync(profile);
mkdirSync(downloads);
mkdirSync(out, { recursive: true });
const children = [];
let chromeSocketTmp;
const run = (command, args, socketTmp = tmp, extraEnv = {}) => {
  const child = spawn(command, args, { env: { ...process.env, HOME: browserHome, TMPDIR: socketTmp, TMP: socketTmp, TEMP: socketTmp,
    XDG_CONFIG_HOME: join(browserHome, '.config'), XDG_CACHE_HOME: join(browserHome, '.cache'), XDG_DATA_HOME: join(browserHome, '.local/share'), ...extraEnv }, stdio: ['ignore', 'ignore', 'pipe'], detached: true });
  child.on('error', (error) => { child.launchError = error.message; });
  child.stderr.on('data', (data) => { child.log = ((child.log ?? '') + data).slice(-4000); });
  children.push(child);
  return child;
};

async function chrome() {
  // Chromium puts SingletonSocket beneath TMPDIR, even with a separate profile.
  // Long task paths exceed sockaddr_un's limit. mkdtemp is exclusive and 0700.
  const task = /TASK-\d+/.exec(tmp)?.[0] ?? 'qa';
  chromeSocketTmp = mkdtempSync(`/tmp/hr-${task}-c.`);
  const child = run('google-chrome', [`--user-data-dir=${profile}`, '--headless=new', '--remote-debugging-port=0', '--no-first-run',
    '--no-default-browser-check', '--mute-audio', '--disable-background-networking', '--host-resolver-rules=MAP insecure.test 127.0.0.1', 'about:blank'], chromeSocketTmp);
  const portFile = join(profile, 'DevToolsActivePort');
  for (let i = 0; i < 100 && !existsSync(portFile) && !child.launchError && child.exitCode === null && child.signalCode === null; i += 1) await sleep(100);
  await sleep(200);
  let address;
  try {
    address = readFileSync(portFile, 'utf8').trim().split('\n');
    if (!/^\d+$/.test(address[0]) || !address[1]?.startsWith('/devtools/browser/')) throw new Error('invalid DevToolsActivePort contents');
  } catch (error) {
    throw new Error(`Chrome startup failed (${child.launchError ?? child.signalCode ?? child.exitCode ?? '10s timeout'}): ${error.message}\nChrome stderr tail:\n${child.log ?? '(empty)'}`);
  }
  const [port, path] = address;
  const socket = new WebSocket(`ws://127.0.0.1:${port}${path}`);
  await new Promise((ok, no) => { socket.onopen = ok; socket.onerror = no; });
  let id = 0;
  const pending = new Map();
  const saved = new Map();
  socket.onmessage = ({ data }) => {
    const message = JSON.parse(data);
    if (message.id) {
      const { ok, no } = pending.get(message.id);
      pending.delete(message.id);
      if (message.error) no(new Error(message.error.message));
      else ok(message.result);
    } else if (message.method === 'Browser.downloadWillBegin') saved.set(message.params.guid, { guid: message.params.guid, name: message.params.suggestedFilename, state: 'inProgress' });
    else if (message.method === 'Browser.downloadProgress') Object.assign(saved.get(message.params.guid) ?? {}, { state: message.params.state, bytes: message.params.receivedBytes });
  };
  const send = (method, params = {}, sessionId) => new Promise((ok, no) => {
    id += 1;
    pending.set(id, { ok, no });
    socket.send(JSON.stringify({ id, method, params, sessionId }));
  });
  await send('Browser.setDownloadBehavior', { behavior: 'allow', downloadPath: downloads, eventsEnabled: true });
  const open = async (url, preload = null) => {
    const { targetId } = await send('Target.createTarget', { url: 'about:blank' });
    const { sessionId } = await send('Target.attachToTarget', { targetId, flatten: true });
    const page = {
      goto: async (to) => {
        await send('Page.enable', {}, sessionId);
        const origin = () => send('Runtime.evaluate', { expression: 'performance.timeOrigin', returnByValue: true }, sessionId).then((r) => r.result.value, () => null);
        const left = await origin();
        await send('Page.navigate', { url: to }, sessionId);
        for (let i = 0; i < 100 && [left, null].includes(await origin()); i += 1) await sleep(50);
        for (let i = 0; i < 100; i += 1) {
          const r = await send('Runtime.evaluate', { expression: 'document.readyState+location.href', returnByValue: true }, sessionId).catch(() => null);
          if (r?.result?.value?.startsWith('complete') && !r.result.value.endsWith('about:blank')) return;
          await sleep(100);
        }
      },
      run: async (fn, ...args) => {
        const r = await send('Runtime.evaluate', { expression: `(${fn})(...${JSON.stringify(args)})`, awaitPromise: true, returnByValue: true, userGesture: true }, sessionId);
        if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description ?? r.exceptionDetails.text);
        return r.result.value;
      },
      front: () => send('Target.activateTarget', { targetId }),
      screenshot: async (path) => {
        const { data } = await send('Page.captureScreenshot', { format: 'png', captureBeyondViewport: false }, sessionId);
        writeFileSync(path, Buffer.from(data, 'base64'));
      },
      close: () => send('Target.closeTarget', { targetId }),
      stopWorker: async () => {
        await send('ServiceWorker.enable', {}, sessionId);
        await send('ServiceWorker.stopAllWorkers', {}, sessionId);
        await send('ServiceWorker.disable', {}, sessionId);
        await sleep(500);
      },
    };
    if (preload) {
      await send('Page.enable', {}, sessionId);
      await send('Emulation.setDeviceMetricsOverride', { width: 1440, height: 900, deviceScaleFactor: 1, mobile: false }, sessionId);
      await send('Page.addScriptToEvaluateOnNewDocument', { source: `(${preload})()` }, sessionId);
    }
    await page.goto(url);
    return page;
  };
  return {
    version: (await send('Browser.getVersion')).product, pid: child.pid, open,
    downloadStates: async () => [...saved.values()].map((d) => ({ name: d.name, state: d.state === 'inProgress' ? 'open' : d.state === 'completed' ? 'completed' : 'failed' })),
    cancelDownload: async () => send('Browser.cancelDownload', { guid: [...saved.values()].at(-1).guid }),
    close: () => send('Browser.close').catch(() => undefined),
  };
}

async function firefox() {
  // Direct execution bypasses snap.yaml's LD_LIBRARY_PATH. Use the installed
  // Snap's FFmpeg and its Mesa dependencies, without installing host packages.
  const snap = realpathSync('/snap/firefox/current');
  const binary = join(snap, 'usr/lib/firefox/firefox');
  const driver = join(snap, 'usr/lib/firefox/geckodriver');
  const libraryPath = [join(snap, 'usr/lib/x86_64-linux-gnu'),
    '/snap/mesa-2404/current/usr/lib/x86_64-linux-gnu', process.env.LD_LIBRARY_PATH].filter(Boolean).join(':');
  const port = 20000 + Math.floor(Math.random() * 20000);
  const child = run(driver, ['--port', String(port), '--allow-system-access', '--profile-root', profile], tmp, { LD_LIBRARY_PATH: libraryPath });
  const http = async (method, path, body) => {
    const r = await fetch(`http://127.0.0.1:${port}${path}`, { method, body: body ? JSON.stringify(body) : undefined, headers: { 'Content-Type': 'application/json' } });
    const { value } = await r.json();
    if (value?.error) throw new Error(`${value.error}: ${value.message}`);
    return value;
  };
  for (let i = 0; i < 50; i += 1) {
    if (await http('GET', '/status').catch(() => null)) break;
    await sleep(100);
  }
  const session = await http('POST', '/session', { capabilities: { alwaysMatch: { ...(shippingGroup ? { webSocketUrl: true } : {}), 'moz:firefoxOptions': {
    binary, args: ['-headless'],
    prefs: {
      'browser.download.folderList': 2, 'browser.download.dir': downloads, 'browser.download.useDownloadDir': true,
      'browser.helperApps.neverAsk.saveToDisk': 'application/octet-stream,text/plain,text/html',
      'browser.download.always_ask_before_handling_new_types': false, 'browser.download.alwaysOpenPanel': false,
      'browser.download.start_downloads_in_tmp_dir': false, 'media.autoplay.default': 0, 'media.volume_scale': '0.0', 'network.dns.localDomains': 'insecure.test',
    },
  } } } });
  const base = `/session/${session.sessionId}`;
  const bidiSocket = shippingGroup ? new WebSocket(session.capabilities.webSocketUrl) : null;
  if (bidiSocket) await new Promise((ok, no) => { bidiSocket.onopen = ok; bidiSocket.onerror = no; });
  let bidiId = 0;
  const bidiPending = new Map();
  if (bidiSocket) bidiSocket.onmessage = ({ data }) => {
    const message = JSON.parse(data);
    const pending = bidiPending.get(message.id);
    if (!pending) return;
    bidiPending.delete(message.id);
    if (message.type === 'error') pending.no(new Error(`${message.error}: ${message.message}`));
    else pending.ok(message.result);
  };
  const bidi = (method, params) => new Promise((ok, no) => {
    bidiId += 1;
    bidiPending.set(bidiId, { ok, no });
    bidiSocket.send(JSON.stringify({ id: bidiId, method, params }));
  });
  await http('POST', `${base}/timeouts`, { script: 900_000, pageLoad: 60_000 });
  const keep = await http('GET', `${base}/window`);
  let queue = Promise.resolve();
  // WebDriver has one current window, so commands are serialized.
  const inWindow = (handle, work) => {
    const result = queue.then(async () => {
      await http('POST', `${base}/window`, { handle });
      return work();
    });
    queue = result.catch(() => undefined);
    return result;
  };
  const system = (script) => {
    const result = queue.then(async () => {
      await http('POST', `${base}/moz/context`, { context: 'chrome' });
      try {
        return await http('POST', `${base}/execute/async`, { script: `const done = arguments[arguments.length - 1]; (async () => { ${script} })().then(done, (e) => done({ failed: String(e) }));`, args: [] });
      } finally {
        await http('POST', `${base}/moz/context`, { context: 'content' });
      }
    });
    queue = result.catch(() => undefined);
    return result;
  };
  const LIST = "const { Downloads } = ChromeUtils.importESModule('resource://gre/modules/Downloads.sys.mjs'); const all = await (await Downloads.getList(Downloads.ALL)).getAll();";
  const open = async (url, preload = null) => {
    const { handle } = await inWindow(keep, () => http('POST', `${base}/window/new`, { type: 'tab' }));
    const page = {
      goto: (to) => inWindow(handle, () => http('POST', `${base}/url`, { url: to })),
      // Start, then poll: a long wait must not block other tabs.
      run: async (fn, ...args) => {
        await inWindow(handle, () => http('POST', `${base}/execute/sync`, {
          script: `const box = window.__ev = {}; Promise.resolve().then(() => (${fn})(...${JSON.stringify(args)})).then((v) => { box.value = v ?? null; box.done = true; }, (e) => { box.error = String(e) + ' ' + (e?.stack ?? ''); box.done = true; });`, args: [] }));
        for (;;) {
          const box = await inWindow(handle, () => http('POST', `${base}/execute/sync`, { script: 'const b = window.__ev; return b && b.done ? { value: b.value, error: b.error ?? null } : null;', args: [] }));
          if (box?.error) throw new Error(box.error);
          if (box) return box.value;
          await sleep(50);
        }
      },
      front: () => inWindow(handle, () => undefined),
      screenshot: async (path) => writeFileSync(path, Buffer.from(await inWindow(handle, () => http('GET', `${base}/screenshot`)), 'base64')),
      close: () => inWindow(handle, () => http('DELETE', `${base}/window`)),
      stopWorker: async () => {
        const stopped = await system(`const manager = Cc['@mozilla.org/serviceworkers/manager;1'].getService(Ci.nsIServiceWorkerManager);
          const all = manager.getAllRegistrations(); let n = 0;
          for (let i = 0; i < all.length; i += 1) { const worker = all.queryElementAt(i, Ci.nsIServiceWorkerRegistrationInfo).activeWorker; if (worker) { await worker.terminateWorker(); n += 1; } }
          return n;`);
        must(stopped === 1, `stopped ${JSON.stringify(stopped)}`);
        await sleep(500);
      },
    };
    if (preload) {
      await bidi('browsingContext.setViewport', { context: handle, viewport: { width: 1440, height: 900 }, devicePixelRatio: 1 });
      await bidi('script.addPreloadScript', { functionDeclaration: preload.toString(), contexts: [handle] });
    }
    await page.goto(url);
    return page;
  };
  return {
    version: `Firefox ${session.capabilities.browserVersion}`, pid: child.pid, open, system,
    mediaEnvironment: { binary, driver, libraryPath },
    downloadStates: () => system(`${LIST} return all.map((d) => ({ name: PathUtils.filename(d.target.path), state: d.succeeded ? 'completed' : d.stopped ? 'failed' : 'open' }));`),
    downloadDiagnostics: () => system(`${LIST} return { directory: Services.prefs.getStringPref('browser.download.dir'), folderList: Services.prefs.getIntPref('browser.download.folderList'), useDownloadDir: Services.prefs.getBoolPref('browser.download.useDownloadDir'), neverAsk: Services.prefs.getStringPref('browser.helperApps.neverAsk.saveToDisk'), downloads: all.slice(-20).map((d) => ({ path: d.target.path, succeeded: d.succeeded, stopped: d.stopped, canceled: d.canceled, currentBytes: d.currentBytes, totalBytes: d.totalBytes, contentType: d.contentType, launchWhenSucceeded: d.launchWhenSucceeded, error: d.error ? { result: d.error.result, becauseSourceFailed: d.error.becauseSourceFailed, becauseTargetFailed: d.error.becauseTargetFailed } : null })) };`),
    cancelDownload: () => system(`${LIST} await all.at(-1).cancel();`),
    close: () => http('DELETE', base).catch(() => undefined),
  };
}

function processTree(root) {
  const parents = new Map();
  for (const name of readdirSync('/proc')) {
    if (!/^\d+$/.test(name)) continue;
    try {
      const stat = readFileSync(`/proc/${name}/stat`, 'utf8');
      parents.set(Number(name), Number(stat.slice(stat.lastIndexOf(')') + 2).split(' ')[1]));
    } catch { /* Gone. */ }
  }
  const tree = [root];
  for (const pid of tree) for (const [child, parent] of parents) if (parent === pid) tree.push(child);
  return tree;
}
function memory(root) {
  let rss = 0;
  let pss = 0;
  let largest = 0;
  for (const pid of processTree(root)) {
    try {
      const text = readFileSync(`/proc/${pid}/smaps_rollup`, 'utf8');
      const kib = (field) => Number(new RegExp(`^${field}:\\s+(\\d+)`, 'm').exec(text)?.[1] ?? 0);
      rss += kib('Rss');
      pss += kib('Pss');
      largest = Math.max(largest, kib('Pss'));
    } catch { /* Gone. */ }
  }
  return { rssMiB: Math.round(rss / 1024), pssMiB: Math.round(pss / 1024), largestProcessPssMiB: Math.round(largest / 1024) };
}

// ---------------------------------------------------------------- helpers

const fileOf = (label) => venue.files[label];
const source = (label) => (label === 'shared'
  ? { kind: 'shared', org: venue.org, name: 'shared.txt', generation: 1 }
  : { kind: 'thread', org: venue.org, threadId: venue.thread, attachmentId: fileOf(label).id });
const must = (value, reason) => { if (!value) throw new Error(reason); };
const until = async (what, probe, ms = 20_000) => {
  for (const end = Date.now() + ms; Date.now() < end; await sleep(100)) {
    const value = await probe();
    if (value) return value;
  }
  throw new Error(`timed out: ${what}`);
};
const sha256 = async (path) => {
  const hash = createHash('sha256');
  for await (const block of createReadStream(path)) hash.update(block);
  return hash.digest('hex');
};
/** Bytes requested per response, in order; enough to see every seek. */
const reads = (label) => state.records.filter((r) => r.path === fileOf(label).id && r.status === 206 && r.range !== 'bytes=0-0');
const bounds = (record) => record.contentRange.match(/(\d+)-(\d+)/).slice(1).map(Number);
const summary = (records) => {
  const merged = [];
  for (const [start, end] of records.map(bounds)) {
    const last = merged.at(-1);
    if (last && start === last[1] + 1) last[1] = end;
    else merged.push([start, end]);
  }
  return merged.map(([a, b]) => `${a}-${b}`);
};

let app;
async function open(url = `${ORIGIN}/`) {
  const page = await app.open(url);
  await page.run(async () => { window.T = (await import('/assets/ev-transport.js')).attachmentTransport(); window.H = {}; });
  return page;
}
/** A page controlled by exactly the worker served now (the product's own update path). */
async function openFresh() {
  const page = await open();
  await page.run(async () => {
    await window.T.availability();
    const registration = await navigator.serviceWorker.getRegistration();
    await registration.update();
    for (let i = 0; i < 100 && registration.installing; i += 1) await new Promise((ok) => setTimeout(ok, 50));
    await window.T.availability();
  });
  return page;
}
/** Starts a Download in the page and returns at once. */
const begin = (page, label, name = 'dl', extra = {}) => page.run((src, options, id) => {
  const handle = window.T.startDownload(src, options);
  window.H[id] = { handle, seen: [handle.snapshot().state] };
  handle.subscribe(() => { const s = handle.snapshot().state; if (window.H[id].seen.at(-1) !== s) window.H[id].seen.push(s); });
}, source(label), { filename: fileOf(label).name, ...extra }, name);
const snap = (page, name = 'dl') => page.run((id) => ({ ...window.H[id].handle.snapshot(), seen: window.H[id].seen }), name);
const settled = (page, name = 'dl') => page.run((id) => window.H[id].handle.done.then((s) => ({ ...s, seen: window.H[id].seen })), name);
const started = (page, name = 'dl', bytes = 0) => until('download started', async () => {
  const s = await snap(page, name);
  if (['failed', 'interrupted'].includes(s.state)) throw new Error(`ended early: ${s.state} ${s.error}`);
  return s.state !== 'preparing' && s.bytes >= bytes && s;
});
const diskNames = () => readdirSync(downloads);
async function savedFile(label) {
  const expected = fileOf(label);
  const waiting = Date.now();
  let path;
  try {
    path = await until('file on disk', async () => {
      // Firefox creates a zero-byte placeholder before completion. The previous
      // download's completed state must not qualify this file for removal.
      const latest = (await app.downloadStates()).at(-1);
      if (latest?.state !== 'completed') return null;
      for (const name of diskNames().filter((n) => !/\.(crdownload|part)$/.test(n))) {
        if (name !== latest.name) continue;
        const candidate = join(downloads, name);
        try {
          if (statSync(candidate).size === expected.size) return candidate;
        } catch (error) {
          if (error.code !== 'ENOENT') throw error; // Browser rename between readdir and stat.
        }
      }
      return null;
    }, 30_000);
  } catch (error) {
    receipt.downloadWait = { label, expectedSize: expected.size, directory: downloads, seconds: (Date.now() - waiting) / 1000,
      files: diskNames().slice(0, 20).map((name) => {
        try { return { name, size: statSync(join(downloads, name)).size }; }
        catch (e) { return { name, error: e.code }; }
      }),
      browser: await (app.downloadDiagnostics?.() ?? app.downloadStates()).catch((e) => ({ error: String(e) })) };
    throw error;
  }
  (receipt.downloadWaits ??= []).push({ label, expectedSize: expected.size, seconds: (Date.now() - waiting) / 1000 });
  await until('browser reports it completed', async () => (await app.downloadStates()).at(-1)?.state === 'completed');
  const result = { name: path.slice(downloads.length + 1), size: statSync(path).size, sha256: await sha256(path) };
  must(result.sha256 === expected.sha256, 'checksum differs');
  return result;
}
/**
 * A failed Firefox download keeps its `.part` file and an empty placeholder under the final name.
 * `downloads.html` is Chrome's own: it puts a signed component update (a CRX) into this folder.
 */
const finishedFiles = () => diskNames().filter((n) => !/\.(crdownload|part)$/.test(n) && n !== 'downloads.html' && statSync(join(downloads, n)).size > 0);
/** The browser must not have completed a file for this transfer, in its list or on disk. */
async function notSaved(before) {
  await until('browser gives up the download', async () => !(await app.downloadStates()).some((d) => d.state === 'open'), 30_000);
  const all = (await app.downloadStates()).slice(before);
  must(all.every((d) => d.state !== 'completed'), `a broken download was completed: ${JSON.stringify(all)}`);
  must(!finishedFiles().length, `a broken download left a finished file: ${finishedFiles()}`);
  return all.map((d) => d.state);
}
// Chrome defers media loading in a tab that was never in front.
const media = async (page, label, name = 'm') => (await page.front(), page.run(async (src, id, kind) => {
  const identity = await window.T.identify(src);
  const registered = await window.T.registerMedia(src, identity);
  const element = document.createElement(kind);
  element.preload = 'metadata';
  element.muted = true;
  const events = [];
  for (const type of ['playing', 'play', 'error', 'seeked']) element.addEventListener(type, () => events.push(type));
  window.H[id] = { registered, element, events };
  document.body.append(element);
  element.src = registered.url;
  await new Promise((ok, no) => { element.onloadedmetadata = ok; element.onerror = () => no(new Error(`media ${element.error?.code} ${element.error?.message} / ${registered.snapshot().error}`)); });
  return { duration: element.duration, type: identity.contentType, width: element.videoWidth ?? 0 };
}, source(label), name, /^(wav|tone)/.test(label) ? 'audio' : 'video'));
const seek = (page, fraction, name = 'm') => page.run(async (f, id) => {
  const { element } = window.H[id];
  const done = new Promise((ok, no) => { element.addEventListener('seeked', ok, { once: true }); setTimeout(() => no(new Error('seek timed out')), 20_000); });
  element.currentTime = element.duration * f;
  await done;
  return { at: element.currentTime, paused: element.paused };
}, fraction, name);

const fault = (act, match = () => true) => {
  let count = 0;
  state.rules = [{
    when: (r) => r.range !== 'bytes=0-0' && match(r),
    act: (r) => { count += 1; return act(count, r) ?? {}; },
  }];
  return () => count;
};
/** Quick slices, then one that takes half a minute: ending the transfer must stop it at once. */
const slowFourthSlice = () => fault((n) => ({ rate: n < 4 ? 4 * MIB : 64 * 1024 }));
const inSlowSlice = () => until('slow slice open', () => state.open === 1 && reads('mid').at(-1)?.contentRange && bounds(reads('mid').at(-1))[0] > MIB && !reads('mid').at(-1).finished);
const BUSY = { status: 429, headers: { 'Retry-After': '1', 'Content-Type': 'application/json' }, body: '{"detail":{"code":"attachment_stream_busy"}}' };

/** A fault that must end the Download as `state`/`error` with no completed file. */
async function broken(label, expectedState, expectedError, act) {
  const before = (await app.downloadStates()).length;
  const page = await open();
  const calls = fault(act);
  await begin(page, label);
  const final = await settled(page);
  state.rules = [];
  const browser = await notSaved(before);
  must(final.state === expectedState && final.error === expectedError, `got ${final.state}/${final.error}`);
  must(final.bytes < fileOf(label).size, 'a short body was counted as whole');
  await page.close();
  return { state: final.state, error: final.error, bytes: final.bytes, requests: calls(), browser };
}

/**
 * End one operation while it is still being prepared, then look for anything
 * that outlived it. `point` is where it is held: `start` is the same turn as
 * the call, `identify` the daemon read, `register` the message to the worker
 * (delivered only after the end), `lost` drops the worker's reply.
 */
async function endEarly(what, point, how) {
  const page = await open();
  await page.run(() => window.T.availability());
  const identity = what === 'media' ? await page.run((src) => window.T.identify(src), source('small')) : null;
  state.records = [];
  state.rules = point === 'identify' ? [{ when: (r) => r.range === 'bytes=0-0', act: () => ({ delay: 1000 }) }] : [];
  const before = (await app.downloadStates()).length;
  const seen = await page.run(async (src, kind, where, end, known) => {
    const keys = [];
    let frames = 0;
    let reached;
    let send = () => undefined;
    const arrived = new Promise((ok) => { reached = ok; });
    const random = crypto.getRandomValues.bind(crypto);
    crypto.getRandomValues = (array) => {
      random(array);
      if (array.length === 32) keys.push([...array].map((b) => b.toString(16).padStart(2, '0')).join(''));
      return array;
    };
    const { append } = Element.prototype;
    Element.prototype.append = function patched(...nodes) { if (nodes[0]?.tagName === 'IFRAME') frames += 1; return append.apply(this, nodes); };
    const { fetch: load } = window;
    window.fetch = (url, init) => { if (String(url).includes('/attachments/')) reached(); return load.call(window, url, init); };
    const post = ServiceWorker.prototype.postMessage;
    ServiceWorker.prototype.postMessage = function patched(message, ports) {
      if (message.kind !== 'register' || !['register', 'lost'].includes(where)) return post.call(this, message, ports);
      send = () => post.call(this, message, where === 'lost' ? [new MessageChannel().port2] : ports);
      if (where === 'lost') send();
      return reached();
    };
    const handle = kind === 'download' ? window.T.startDownload(src, { filename: 'ended.bin' }) : null;
    const operation = handle ? handle.done : (kind === 'media' ? window.T.registerMedia(src, known) : window.T.identify(src))
      .then((value) => ({ state: value.snapshot?.().state ?? 'identified', error: null }), (e) => ({ state: 'failed', error: e.code ?? String(e) }));
    if (where !== 'start') await arrived;
    if (end === 'cancel') void handle.cancel();
    if (end === 'retireAll') window.T.retireAll();
    if (end === 'pagehide') dispatchEvent(new PageTransitionEvent('pagehide'));
    if (where === 'register') send();
    const result = await Promise.race([operation, new Promise((ok) => setTimeout(() => ok({ state: 'still running', error: null }), 15_000))]);
    await new Promise((ok) => setTimeout(ok, 1500));
    Object.assign(window, { fetch: load });
    Element.prototype.append = append;
    ServiceWorker.prototype.postMessage = post;
    const [key] = keys;
    const controller = navigator.serviceWorker.controller;
    const reply = (act) => new Promise((ok) => { const c = new MessageChannel(); c.port1.onmessage = (e) => ok(e.data); act(c.port2); });
    return {
      ended: `${result.state}/${result.error}`,
      frames,
      // Never the token itself.
      bearer: key ? await reply((port) => navigator.serviceWorker.dispatchEvent(new MessageEvent('message', { data: { tag: 'happyranch-attachment-stream', kind: 'bearer', key }, source: controller, ports: [port] }))).then((a) => (a.token ? 'ANSWERED' : a.error)) : 'retired',
      inWorker: key ? await reply((port) => controller.postMessage({ tag: 'happyranch-attachment-stream', kind: 'status', key }, [port])).then((a) => a.known) : false,
      address: key && kind === 'media' ? (await fetch(`/attachment-stream/${key}`, { headers: { Range: 'bytes=0-9' } })).status : null,
    };
  }, source('small'), what, point, how, identity);
  state.rules = [];
  const result = { ...seen, requests: state.records.filter((r) => r.path === fileOf('small').id).map((r) => r.range), downloads: (await app.downloadStates()).length - before };
  await page.close();
  for (const name of finishedFiles()) rmSync(join(downloads, name));
  return result;
}
/** Nothing may be left of an operation that ended early. */
function clean(results, ended) {
  const left = Object.entries(results).filter(([, r]) => !(r.ended === ended && r.frames === 0 && r.bearer === 'retired' && !r.inWorker
    && [null, 410].includes(r.address) && r.requests.every((range) => range === 'bytes=0-0') && r.requests.length <= 1 && r.downloads === 0));
  must(!left.length, `outlived its end: ${JSON.stringify(Object.fromEntries(left))}`);
  return results;
}

// ---------------------------------------------------------------- cases

const main = {
  async download_names() {
    const results = {};
    for (const label of ['small', 'empty', 'html', 'shared']) {
      const page = await open();
      await begin(page, label);
      const final = await settled(page);
      must(final.state === 'delivered' && final.bytes === fileOf(label).size, `${label}: ${final.state} ${final.error}`);
      must(final.seen.join() === 'preparing,started,delivered', final.seen.join());
      results[label] = await savedFile(label);
      must(await page.run(() => location.pathname) !== '', 'app left');
      await page.close();
      rmSync(join(downloads, results[label].name));
    }
    must(results.small.name.includes('资料') && results.small.name.includes('final'), results.small.name);
    return results;
  },
  async slices_are_bounded() {
    const page = await open();
    state.records = [];
    state.maxOpen = 0;
    await begin(page, 'mid');
    const final = await settled(page);
    must(final.state === 'delivered', final.error);
    const saved = await savedFile('mid');
    const all = reads('mid');
    must(all.every((r) => { const [a, b] = bounds(r); return b - a + 1 <= 2 * MIB; }), 'a slice was over 2 MiB');
    must(summary(all).length === 1 && state.maxOpen === 1, `not sequential: ${summary(all)} / ${state.maxOpen} open`);
    rmSync(join(downloads, saved.name));
    await page.close();
    return { ...saved, slices: all.length, maxConcurrent: state.maxOpen };
  },
  async replay_and_stored_state() {
    const page = await open();
    const addresses = await page.run(async (src, options) => {
      const seen = [];
      const original = Element.prototype.append;
      Element.prototype.append = function append(...nodes) { for (const n of nodes) if (n.tagName === 'IFRAME') seen.push(n.src); return original.apply(this, nodes); };
      const handle = window.T.startDownload(src, options);
      await handle.done;
      Element.prototype.append = original;
      return seen;
    }, source('small'), { filename: 'replay.bin' });
    must(addresses.length === 1 && /\/attachment-stream\/[0-9a-f]{64}$/.test(addresses[0]), 'address shape');
    const before = (await app.downloadStates()).length;
    state.records = [];
    const again = await page.run(async (url) => {
      const fetched = (await fetch(url)).status; // First: a refused navigation also makes the worker forget the key.
      const frame = document.createElement('iframe');
      frame.src = url;
      await new Promise((ok) => { frame.onload = ok; document.body.append(frame); setTimeout(ok, 4000); });
      return { fetched, framed: frame.contentDocument?.body?.textContent ?? null };
    }, addresses[0]);
    must(again.fetched === 410, `replay answered ${again.fetched}`);
    await sleep(1000);
    must((await app.downloadStates()).length === before, 'replay started a download');
    must(!state.records.some((r) => r.path !== 'attachment-stream-worker.js'), `replay reached the server: ${JSON.stringify(state.records)}`);
    const stored = await page.run(async () => ({ caches: await caches.keys(), databases: (await indexedDB.databases()).map((d) => d.name), local: Object.keys(localStorage).filter((k) => /attach|stream/.test(k)) }));
    must(!stored.caches.length && !stored.databases.length && !stored.local.length, JSON.stringify(stored));
    await page.close();
    return { again, stored };
  },
  async expiry_30s() {
    const page = await open();
    const statuses = await page.run(async (src) => {
      await window.T.availability();
      const identity = await window.T.identify(src);
      const worker = navigator.serviceWorker.controller;
      const states = [];
      navigator.serviceWorker.addEventListener('message', (e) => { if (e.data.kind === 'state') states.push(e.data.reason); });
      const register = (key) => new Promise((ok) => {
        const c = new MessageChannel();
        c.port1.onmessage = (e) => ok(e.data);
        worker.postMessage({ tag: 'happyranch-attachment-stream', kind: 'register', protocol: 1, key, mode: 'download', path: `/api/v1/orgs/${src.org}/threads/${src.threadId}/attachments/${src.attachmentId}?agent=founder`, etag: identity.etag, size: identity.size, filename: 'late.bin' }, [c.port2]);
      });
      const go = (key) => new Promise((ok) => {
        const frame = document.createElement('iframe');
        frame.onload = () => ok('refused');
        frame.src = `/attachment-stream/${key}`;
        setTimeout(() => ok('download'), 3000);
        document.body.append(frame);
      });
      const ack = await register('a'.repeat(64));
      for (let i = 0; i < 31; i += 1) {
        await new Promise((ok) => setTimeout(ok, 1000));
        // Keep the worker itself alive, so this tests expiry and not a stop.
        worker.postMessage({ tag: 'happyranch-attachment-stream', kind: 'alive' });
      }
      const late = await go('a'.repeat(64));
      await register('b'.repeat(64));
      await new Promise((ok) => setTimeout(ok, 20_000));
      return { ack, late, states };
    }, source('small'));
    must(statuses.ack.ok && statuses.late === 'refused' && statuses.states.includes('expired'), JSON.stringify(statuses));
    await page.close();
    return statuses;
  },
  async wrong_source_and_etag() {
    const page = await open();
    const refused = await page.run(async (src, other) => {
      await window.T.availability();
      const identity = await window.T.identify(src);
      const ask = (change) => new Promise((ok) => {
        const c = new MessageChannel();
        c.port1.onmessage = (e) => ok(e.data.error ?? 'ok');
        navigator.serviceWorker.controller.postMessage({ tag: 'happyranch-attachment-stream', kind: 'register', protocol: 1, key: 'c'.repeat(64), mode: 'media', path: `/api/v1/orgs/${src.org}/threads/${src.threadId}/attachments/${src.attachmentId}?agent=founder`, etag: identity.etag, size: identity.size, ...change }, [c.port2]);
      });
      const results = {};
      for (const [name, change] of Object.entries({
        other_route: { path: '/api/v1/auth/bootstrap' }, other_origin: { path: '//example.invalid/x' },
        dots: { path: `/api/v1/orgs/${src.org}/threads/../../../auth/bootstrap/attachments/x?agent=founder` },
        encoded_dots: { path: `/api/v1/orgs/x/threads/%2e%2e/attachments/x?agent=founder` },
        weak_etag: { etag: `W/${identity.etag}` }, short_key: { key: 'c' }, bad_size: { size: -1 }, version: { protocol: 99 },
      })) results[name] = await ask(change);
      // Another real file under this file's ETag: the daemon's answer must not be used.
      const handle = window.T.startDownload(other, { filename: 'x.bin', identity });
      const crossed = await handle.done;
      const stale = await window.T.registerMedia(src, { ...identity, etag: `"sha256-${'0'.repeat(64)}"` });
      const answer = await fetch(stale.url, { headers: { Range: 'bytes=0-9' } });
      await new Promise((ok) => setTimeout(ok, 200));
      const shot = { status: answer.status, error: stale.snapshot().error };
      stale.retire();
      return { results, crossed, shot };
    }, source('small'), source('mid'));
    must(Object.entries(refused.results).every(([k, v]) => v === (k === 'version' ? 'worker_version' : 'invalid_registration')), JSON.stringify(refused.results));
    must(refused.crossed.state === 'failed' && refused.crossed.error === 'source_changed', JSON.stringify(refused.crossed));
    must(refused.shot.status === 502 && refused.shot.error === 'source_changed', JSON.stringify(refused.shot));
    await page.close();
    return refused;
  },
  async cross_site() {
    const page = await open();
    // The real Download, held just before its frame navigates.
    await page.run((src, options) => new Promise((ok) => {
      const original = Element.prototype.append;
      Element.prototype.append = function append(...nodes) {
        if (nodes[0]?.tagName !== 'IFRAME') return original.apply(this, nodes);
        Element.prototype.append = original;
        window.release = () => document.body.append(nodes[0]);
        window.address = nodes[0].src;
        return ok();
      };
      window.H.dl = { handle: window.T.startDownload(src, options) };
    }), source('small'), { filename: 'own.bin' });
    const address = await page.run(() => window.address);
    const before = (await app.downloadStates()).length;
    const results = {};
    for (const policy of ['unsafe-url', 'no-referrer']) {
      for (const kind of ['iframe', 'window']) {
        const evil = await app.open(`http://localhost:${PORT}/evil.html`);
        await evil.run((url, how, referrerPolicy) => {
          const node = document.createElement(how === 'iframe' ? 'iframe' : 'a');
          node.referrerPolicy = referrerPolicy;
          node[how === 'iframe' ? 'src' : 'href'] = url;
          document.body.append(node);
          // Later, so the driver gets its answer before the page is left.
          if (how === 'window') setTimeout(() => node.click(), 100);
        }, address, kind, policy);
        await sleep(1500);
        results[`${kind}/${policy}`] = (await app.downloadStates()).length - before;
        await evil.close();
      }
    }
    must(Object.values(results).every((n) => n === 0), `cross-site download: ${JSON.stringify(results)}`);
    // The refusals did not use the key up: the owner can still consume it.
    await page.run(() => window.release());
    const own = await page.run(() => window.H.dl.handle.done);
    must(own.state === 'delivered', `${own.state} ${own.error}`);
    rmSync(join(downloads, (await savedFile('small')).name));
    await page.close();
    return { crossSiteDownloads: results, owner: own.state };
  },
  /** What the browsers show the worker; it decides which checks are real. */
  async request_metadata() {
    // First, because respondWith() stops later listeners.
    state.worker = `self.addEventListener('fetch', (e) => { if (new URL(e.request.url).pathname.startsWith('/attachment-stream/')) new BroadcastChannel('ev').postMessage({ clientId: e.clientId === '' ? 'empty' : 'present', mode: e.request.mode, destination: e.request.destination, secFetchSite: e.request.headers.get('Sec-Fetch-Site'), referrer: e.request.referrer ? new URL(e.request.referrer).origin === location.origin ? 'same-origin' : 'other' : 'none' }); });
${mutated(workerSource)}`;
    const page = await openFresh();
    await page.run(() => { window.seen = []; window.channel = new BroadcastChannel('ev'); window.channel.onmessage = (e) => window.seen.push(e.data); });
    await begin(page, 'small');
    const final = await settled(page);
    await media(page, 'fast');
    const seen = await page.run(() => window.seen);
    state.worker = null;
    await (await openFresh()).close();
    must(final.state === 'delivered' && seen[0].mode === 'navigate', JSON.stringify(seen));
    await page.close();
    return { download: seen[0], media: seen.at(-1) };
  },
  async media_wrong_client() {
    const page = await open();
    await media(page, 'fast');
    const url = await page.run(() => window.H.m.registered.url);
    const other = await open();
    state.records = [];
    const results = await other.run(async (address) => {
      const framed = () => new Promise((ok) => { const f = document.createElement('iframe'); f.onload = () => ok(f.contentDocument?.body?.textContent?.trim().slice(0, 60) ?? 'blocked'); f.src = address; document.body.append(f); });
      return { otherTab: (await fetch(address, { headers: { Range: 'bytes=0-9' } })).status, framed: await framed() };
    }, url);
    const afterOther = state.records.length;
    const own = await page.run(async (address) => {
      const get = async (method, headers) => { const r = await fetch(address, { method, headers }); const n = (await r.arrayBuffer()).byteLength; return [r.status, r.headers.get('Content-Range'), n]; };
      const { etag } = window.H.m.registered.identity;
      return {
        range: await get('GET', { Range: 'bytes=10-19' }), suffix: await get('GET', { Range: 'bytes=-5' }), head: await get('HEAD', {}),
        ifRange: await get('GET', { Range: 'bytes=0-4', 'If-Range': etag }), past: await get('GET', { Range: 'bytes=999999999999-' }),
        multiple: await get('GET', { Range: 'bytes=0-1,3-4' }), post: await get('POST', {}),
      };
    }, url);
    state.records = [];
    const framed = await page.run((address) => new Promise((ok) => { const f = document.createElement('iframe'); f.onload = () => ok(f.contentDocument?.body?.textContent?.trim().slice(0, 60) ?? 'blocked'); f.src = address; document.body.append(f); }), url);
    const framedReads = state.records.length;
    must(results.otherTab === 403 && afterOther === 0, JSON.stringify({ results, afterOther }));
    must(framedReads === 0, `a framed media address read ${framedReads} (${framed})`);
    const size = fileOf('fast').size;
    must(JSON.stringify([own.range, own.suffix, own.ifRange]) === JSON.stringify([[206, `bytes 10-19/${size}`, 10], [206, `bytes ${size - 5}-${size - 1}/${size}`, 5], [206, `bytes 0-4/${size}`, 5]]), JSON.stringify(own));
    must(own.head[0] === 200 && own.head[2] === 0 && own.past[0] === 416 && own.multiple[0] === 416 && own.post[0] === 405, JSON.stringify(own));
    await page.run(() => window.H.m.registered.retire());
    const after = await page.run(async (address) => (await fetch(address)).status, url);
    must(after === 410, `retired address answered ${after}`);
    await other.close();
    await page.close();
    return { ...results, own, afterRetire: after };
  },
  async two_tabs() {
    const [a, b] = [await open(), await open()];
    await media(a, 'fast');
    await media(b, 'fast');
    fault(() => ({ rate: 4 * MIB }), (r) => r.path === fileOf('mid').id);
    await begin(b, 'mid');
    await started(b, 'dl', MIB);
    await a.run(() => window.T.retireAll());
    const urls = { a: await a.run(() => window.H.m.registered.url), b: await b.run(() => window.H.m.registered.url) };
    const probe = (page, url) => page.run(async (u) => { const r = await fetch(u, { headers: { Range: 'bytes=0-9' } }); await r.arrayBuffer(); return r.status; }, url);
    const afterRetire = { a: await probe(a, urls.a), b: await probe(b, urls.b) };
    await media(a, 'fast', 'again');
    await a.close();
    await sleep(500);
    const afterClose = { b: await probe(b, urls.b) };
    const final = await settled(b);
    state.rules = [];
    must(afterRetire.a === 410 && afterRetire.b === 206 && afterClose.b === 206 && final.state === 'delivered', JSON.stringify({ afterRetire, afterClose, final }));
    const saved = await savedFile('mid');
    rmSync(join(downloads, saved.name));
    await b.close();
    return { afterRetire, afterClose, otherTabDownload: final.state };
  },
  async page_retirement() {
    const results = {};
    for (const how of ['navigate', 'reload', 'close', 'retireAll']) {
      const before = (await app.downloadStates()).length;
      const page = await open();
      const keeper = await open();
      await keeper.run(() => window.T.availability());
      state.records = [];
      if (how === 'retireAll') slowFourthSlice();
      else fault(() => ({ rate: 2 * MIB }));
      await begin(page, 'mid');
      await started(page, 'dl', MIB);
      if (how === 'retireAll') await inSlowSlice();
      if (how === 'navigate') await page.goto(`${ORIGIN}/assets/ev-transport.js`);
      else if (how === 'reload') await page.run(() => { setTimeout(() => location.reload(), 100); });
      else if (how === 'close') await page.close();
      else {
        await page.run(() => window.T.retireAll());
        const s = await snap(page);
        must(s.state === 'interrupted' && s.error === 'retired', JSON.stringify(s));
      }
      await sleep(1500);
      const count = reads('mid').length;
      await sleep(3000);
      must(reads('mid').length === count && state.open === 0, `${how}: reads went on`);
      results[how] = await notSaved(before);
      state.rules = [];
      if (how !== 'close') await page.close();
      await keeper.close();
    }
    return results;
  },
  async cancel() {
    const results = {};
    for (const how of ['page', 'browser']) {
      const before = (await app.downloadStates()).length;
      const page = await open();
      state.records = [];
      slowFourthSlice();
      await begin(page, 'mid');
      await started(page, 'dl', MIB);
      await inSlowSlice();
      const final = how === 'page' ? await page.run(() => window.H.dl.handle.cancel()) : (await app.cancelDownload(), await settled(page));
      must(final.state === (how === 'page' ? 'cancelled' : 'interrupted'), `${how}: ${final.state} ${final.error}`);
      await sleep(500);
      must(state.open === 0, 'a read stayed open');
      results[how] = { state: final.state, error: final.error, browser: await notSaved(before) };
      state.rules = [];
      await page.close();
    }
    return results;
  },
  async retire_download_preparation() {
    const results = {};
    for (const how of ['retireAll', 'pagehide']) for (const point of ['start', 'identify', 'register']) results[`${point}/${how}`] = await endEarly('download', point, how);
    return clean(results, 'failed/retired');
  },
  async cancel_download_preparation() {
    const results = {};
    for (const point of ['start', 'identify', 'register']) results[point] = await endEarly('download', point, 'cancel');
    return clean(results, 'cancelled/null');
  },
  async retire_media_preparation() {
    const results = {};
    for (const how of ['retireAll', 'pagehide']) for (const point of ['start', 'register']) results[`${point}/${how}`] = await endEarly('media', point, how);
    return clean(results, 'failed/retired');
  },
  async retire_identify() {
    return clean({ identify: await endEarly('identify', 'identify', 'retireAll') }, 'failed/retired');
  },
  /** The worker registered the key but the page never heard so. */
  async register_reply_lost() {
    return clean({ download: await endEarly('download', 'lost', null), media: await endEarly('media', 'lost', null) }, 'failed/worker_unreachable');
  },
  /** The page retires its media while its answer to a restarted worker is on the way. */
  async retire_while_restoring_media() {
    const page = await open();
    await page.run(async (src) => { window.H.m = await window.T.registerMedia(src, await window.T.identify(src)); }, source('small'));
    await page.stopWorker();
    state.records = [];
    const result = await page.run(async () => {
      const original = MessagePort.prototype.postMessage;
      let release;
      const held = new Promise((ok) => {
        MessagePort.prototype.postMessage = function postMessage(message, ...rest) {
          if (!message?.registration) return original.call(this, message, ...rest);
          release = () => original.call(this, message, ...rest);
          return ok();
        };
      });
      const answer = fetch(window.H.m.url, { headers: { Range: 'bytes=0-9' } });
      await held;
      MessagePort.prototype.postMessage = original;
      window.T.retireAll();
      await new Promise((ok) => setTimeout(ok, 300));
      release();
      const { status } = await answer;
      const known = await new Promise((ok) => { const c = new MessageChannel(); c.port1.onmessage = (e) => ok(e.data.known); navigator.serviceWorker.controller.postMessage({ tag: 'happyranch-attachment-stream', kind: 'status', key: window.H.m.url.split('/').at(-1) }, [c.port2]); });
      return { status, known, state: window.H.m.snapshot().state };
    });
    must(result.status === 410 && !result.known && result.state === 'retired' && !state.records.some((r) => r.path === fileOf('small').id), JSON.stringify({ result, records: state.records }));
    await page.close();
    return result;
  },
  async fault_busy_then_ok() {
    const page = await open();
    const calls = fault((n) => (n === 1 || n === 2 || n === 5 ? BUSY : {}));
    await begin(page, 'small');
    const final = await settled(page);
    state.rules = [];
    must(final.state === 'delivered', `${final.state} ${final.error}`);
    const saved = await savedFile('small');
    rmSync(join(downloads, saved.name));
    await page.close();
    return { state: final.state, requests: calls(), refused: 3 };
  },
  async fault_busy_bound() {
    const first = await broken('small', 'failed', 'busy', () => BUSY);
    const later = await broken('small', 'interrupted', 'busy', (n) => (n > 2 ? BUSY : {}));
    must(first.requests === 7 && later.requests === 9, `${first.requests} / ${later.requests}`);
    return { first, later };
  },
  fault_full_200: () => broken('small', 'interrupted', 'range_ignored', (n) => (n === 2 ? { ignoreRange: true } : {})),
  fault_short_206: () => broken('small', 'interrupted', 'closed_early', (n) => (n === 2 ? { closeAfter: 1000, cleanEnd: true, chunked: true } : {})),
  fault_early_close: () => broken('small', 'interrupted', 'closed_early', (n) => (n === 2 ? { closeAfter: 100_000 } : {})),
  fault_range_mismatch: () => broken('small', 'interrupted', 'bad_range', (n) => (n === 2 ? { replace: { 'content-range': `bytes 0-524287/${fileOf('small').size}` } } : {})),
  fault_etag_change: () => broken('small', 'interrupted', 'source_changed', (n) => (n === 2 ? { replace: { etag: `"sha256-${'1'.repeat(64)}"` } } : {})),
  /** The daemon stops in the middle of a slice: the worker's own 60 s limit ends it. */
  fault_stall: () => broken('small', 'interrupted', 'timeout', (n) => (n === 2 ? { stall: true } : {})),
  fault_server_error: () => broken('small', 'interrupted', 'server_error', (n) => (n === 2 ? { status: 500 } : {})),
  async fault_bearer() {
    const page = await open();
    fault((n) => (n === 1 ? { status: 401 } : {}));
    await begin(page, 'small');
    const renewed = await settled(page);
    must(renewed.state === 'delivered', `${renewed.state} ${renewed.error}`);
    rmSync(join(downloads, (await savedFile('small')).name));
    await page.close();
    const refused = await broken('small', 'failed', 'unauthorized', () => ({ status: 401 }));
    must(refused.requests === 2, `401 sent ${refused.requests} times`);
    return { renewed: renewed.state, refused };
  },
  /** The real daemon refuses as soon as the attachment is gone. */
  async fault_access_revoked() {
    const before = (await app.downloadStates()).length;
    const page = await open();
    fault(() => ({ rate: 1 * MIB }));
    await begin(page, 'doomed');
    await started(page, 'dl', MIB);
    const db = new DatabaseSync(venue.db);
    const row = db.prepare('SELECT * FROM thread_scoped_attachments WHERE attachment_id=?').get(fileOf('doomed').id);
    db.prepare('DELETE FROM thread_scoped_attachments WHERE attachment_id=?').run(row.attachment_id);
    const final = await settled(page);
    const { id: _id, ...columns } = row;
    db.prepare(`INSERT INTO thread_scoped_attachments(${Object.keys(columns).join(',')}) VALUES(${Object.keys(columns).map(() => '?').join(',')})`).run(...Object.values(columns));
    db.close();
    state.rules = [];
    must(final.state === 'interrupted' && ['not_found', 'closed_early'].includes(final.error), `${final.state} ${final.error}`);
    const browser = await notSaved(before);
    await page.close();
    return { state: final.state, error: final.error, bytes: final.bytes, browser };
  },
  async media_faults() {
    const page = await open();
    await media(page, 'clip');
    fault(() => BUSY);
    const status = await page.run(async () => { const r = await fetch(window.H.m.registered.url, { headers: { Range: 'bytes=50000000-50000009' } }); await new Promise((ok) => setTimeout(ok, 200)); return [r.status, window.H.m.registered.snapshot()]; });
    state.rules = [];
    const back = await page.run(async () => { const r = await fetch(window.H.m.registered.url, { headers: { Range: 'bytes=50000000-50000009' } }); await r.arrayBuffer(); await new Promise((ok) => setTimeout(ok, 200)); return [r.status, window.H.m.registered.snapshot()]; });
    must(status[0] === 503 && status[1].error === 'busy' && back[0] === 206 && back[1].state === 'ready', JSON.stringify({ status, back }));
    await page.close();
    return { busy: status, recovered: back };
  },
  /** Players that are only buffering must leave the daemon's four slots free. */
  async idle_players_hold_no_slot() {
    const page = await open();
    for (let i = 0; i < 5; i += 1) await media(page, i % 2 ? 'wav' : 'clip', `m${i}`);
    await page.run(async () => { for (let i = 0; i < 5; i += 1) { await window.H[`m${i}`].element.play(); } await new Promise((ok) => setTimeout(ok, 1500)); for (let i = 0; i < 5; i += 1) window.H[`m${i}`].element.pause(); });
    await sleep(3000);
    const open_ = state.open;
    const answered = await page.run((src) => window.T.identify(src).then(() => 'ok'), source('small'));
    must(open_ === 0 && answered === 'ok', `${open_} reads open while paused`);
    await page.close();
    return { pausedPlayers: 5, openDaemonReads: open_, newRead: answered };
  },
  async media_wav() { return playAndSeek('wav'); },
  async media_mp4_tail_moov() { return playAndSeek('tail'); },
  async media_mp4_fast_start() { return playAndSeek('fast'); },
  async media_webm() { return playAndSeek('clip'); },
  async media_mp3() { return playAndSeek('tone'); },
  async paused_seeks() {
    const results = {};
    for (const label of ['wav', 'clip']) {
      const page = await open();
      await media(page, label);
      const final = await page.run(async () => {
        const { element, events } = window.H.m;
        for (const f of [0.1, 0.5, 0.9, 0.2, 0.75, 0.9, 0.3, 0.6]) { element.currentTime = element.duration * f; await new Promise((ok) => setTimeout(ok, 40)); }
        await new Promise((ok) => { const check = () => (element.seeking ? setTimeout(check, 50) : ok()); check(); });
        await new Promise((ok) => setTimeout(ok, 1500));
        return { fraction: element.currentTime / element.duration, paused: element.paused, played: element.played.length, events: events.filter((e) => e !== 'seeked') };
      });
      must(final.paused && final.played === 0 && !final.events.length && Math.abs(final.fraction - 0.6) < 0.01, JSON.stringify(final));
      results[label] = final;
      await page.close();
    }
    return results;
  },
  async missing_worker() {
    // (1) The script is gone before anything registered: honest, nothing started.
    state.worker = 'missing';
    let page = await open();
    await page.run(async () => { for (const r of await navigator.serviceWorker.getRegistrations()) await r.unregister(); });
    await page.close();
    page = await open();
    const availability = await page.run(() => window.T.availability());
    await begin(page, 'small');
    const refused = await settled(page);
    must(availability.reason === 'worker_failed' && refused.state === 'failed' && refused.error === 'worker_failed', JSON.stringify({ availability, refused }));
    state.worker = null;
    // (2) The worker vanishes between registration and navigation: the server itself must refuse.
    const direct = await page.run(async () => { const r = await fetch(`/attachment-stream/${'e'.repeat(64)}`, { headers: { Accept: 'text/html' } }); return [r.status, r.headers.get('Content-Type'), (await r.text()).slice(0, 40)]; });
    must(direct[0] === 404 && !direct[1].includes('html'), JSON.stringify(direct));
    const gone = await page.run(async (src, options) => {
      await window.T.availability();
      const registrations = await navigator.serviceWorker.getRegistrations();
      const original = Element.prototype.append;
      Element.prototype.append = function append(...nodes) { // Unregister exactly before the frame navigates.
        if (nodes[0]?.tagName === 'IFRAME') { void Promise.all(registrations.map((r) => r.unregister())).then(() => fetch('/evil.html')).then(() => { nodes[0].src = nodes[0].src.replace(/stream\/./, 'stream/z'); original.apply(this, nodes); }); return undefined; }
        return original.apply(this, nodes);
      };
      const final = await window.T.startDownload(src, options).done;
      Element.prototype.append = original;
      return { final, href: location.pathname, app: Boolean(document.getElementById('root')) };
    }, source('small'), { filename: 'x.bin' });
    must(gone.final.state === 'failed' && gone.final.error === 'not_intercepted' && gone.app, JSON.stringify(gone));
    await page.close();
    return { availability, refused: refused.error, serverAnswer: direct, gone };
  },
  async insecure_origin() {
    const page = await open(`http://insecure.test:${PORT}/`);
    const result = await page.run(async () => ({ secure: isSecureContext, availability: await window.T.availability() }));
    must(!result.secure && result.availability.reason === 'insecure_origin', JSON.stringify(result));
    await page.close();
    return result;
  },
  async worker_restart() {
    const page = await open();
    await media(page, 'clip');
    await page.stopWorker();
    const at = await seek(page, 0.7);
    must(at.paused, 'restart started playback');
    // An unused one-use key is never restored.
    const lost = await page.run(async (src) => {
      const identity = await window.T.identify(src);
      const key = 'f'.repeat(64);
      const c = new MessageChannel();
      const ack = new Promise((ok) => { c.port1.onmessage = (e) => ok(e.data); });
      navigator.serviceWorker.controller.postMessage({ tag: 'happyranch-attachment-stream', kind: 'register', protocol: 1, key, mode: 'download', path: `/api/v1/orgs/${src.org}/threads/${src.threadId}/attachments/${src.attachmentId}?agent=founder`, etag: identity.etag, size: identity.size, filename: 'x' }, [c.port2]);
      return { key, ack: await ack };
    }, source('small'));
    await page.stopWorker();
    const status = await page.run(async (k) => (await fetch(`/attachment-stream/${k}`)).status, lost.key);
    must(lost.ack.ok && status === 410, `lost key answered ${status}`);
    // A Download in progress when the worker is killed.
    const before = (await app.downloadStates()).length;
    fault(() => ({ rate: 2 * MIB }));
    await begin(page, 'mid');
    await started(page, 'dl', MIB);
    const killed = Date.now();
    await page.stopWorker();
    const final = await settled(page);
    const noticedAfter = (Date.now() - killed) / 1000;
    state.rules = [];
    must(final.state === 'interrupted' && final.error === 'worker_stopped', `${final.state} ${final.error}`);
    must(noticedAfter < 20, `the page noticed after ${noticedAfter} s; it asks every 15 s`);
    await until('browser gives up the download', async () => !(await app.downloadStates()).some((d) => d.state === 'open'), 30_000);
    const browser = (await app.downloadStates()).slice(before).map((d) => d.state).join();
    const files = finishedFiles();
    const onDisk = files.map((n) => statSync(join(downloads, n)).size);
    const observed = JSON.stringify({ browser, onDisk, size: fileOf('mid').size });
    if (browserName === 'firefox') {
      // FIREFOX_LISTS_CUT_FILE_AS_COMPLETED: when the worker itself is killed, Firefox ends the body like a normal end of
      // file, whatever the response looks like. Exact, so that a Firefox that starts to fail the download is noticed here:
      // then require `notSaved` as in Chrome and drop the warning from browser-attachment-delivery.md and the screens.
      must(browser === 'completed' && onDisk.length === 1 && onDisk[0] > 0 && onDisk[0] < fileOf('mid').size, `FIREFOX_LISTS_CUT_FILE_AS_COMPLETED changed: ${observed}`);
      rmSync(join(downloads, files[0]));
    } else must(browser === 'failed' && !files.length, `Chrome completed a cut file: ${observed}`);
    await page.close();
    return { mediaAfterRestart: at, unusedKey: status, download: { state: final.state, error: final.error, noticedAfter, browser, onDisk, size: fileOf('mid').size } };
  },
  async worker_update() {
    const version = (n) => `${mutated(workerSource)}\nself.addEventListener('message', (e) => { if (e.data === 'which') e.ports[0].postMessage(${n}); });`;
    const which = (page) => page.run(() => new Promise((ok) => { const c = new MessageChannel(); c.port1.onmessage = (e) => ok(e.data); navigator.serviceWorker.controller.postMessage('which', [c.port2]); }));
    state.worker = version(1);
    const page = await openFresh();
    const load = () => page.run(async () => { window.T = (await import('/assets/ev-transport.js')).attachmentTransport(); window.H = {}; });
    await page.run(() => window.T.availability());
    const first = await which(page);
    // The app itself is never served from the worker: a new build shows on reload.
    state.index = '<!doctype html><title>new build</title><div id="root"></div>';
    await page.goto(`${ORIGIN}/?fresh`); // Past the browser's own cache of the index.
    const title = await page.run(() => document.title);
    state.index = null;
    await page.goto(`${ORIGIN}/`);
    await load();
    // Registered but idle media: the browser sees no open request, so only the worker's own rule waits.
    const held = await page.run(async (src) => {
      window.H.held = await window.T.registerMedia(src, await window.T.identify(src));
      const r = await fetch(window.H.held.url, { headers: { Range: 'bytes=0-9' } });
      await r.arrayBuffer();
      return r.status;
    }, source('fast'));
    state.worker = version(2);
    await page.run(async () => { await (await navigator.serviceWorker.getRegistration()).update(); });
    await until('new version waiting', () => page.run(async () => Boolean((await navigator.serviceWorker.getRegistration()).waiting)));
    let whileHeld = 1;
    for (let i = 0; i < 20 && whileHeld === 1; i += 1) { // Longer than the worker's last hold.
      await page.run(() => window.T.availability());
      whileHeld = await which(page);
      await sleep(1000);
    }
    must(held === 206 && whileHeld === 1, `registered media: ${held}, version ${whileHeld} took over`);
    // Busy: the new version waits while the old one finishes a Download.
    fault(() => ({ rate: 12 * MIB }));
    await begin(page, 'mid');
    await started(page, 'dl', MIB);
    await page.run(() => window.H.held.retire());
    await page.run(() => window.T.availability());
    const during = await which(page);
    const final = await settled(page);
    state.rules = [];
    must(final.state === 'delivered', `${final.state} ${final.error}`);
    rmSync(join(downloads, (await savedFile('mid')).name));
    // Idle: the next use adopts it.
    const availability = await page.run(() => window.T.availability());
    const after = await which(page);
    await media(page, 'fast');
    state.worker = null;
    must(first === 1 && title === 'new build' && during === 1 && after === 2 && availability.available, JSON.stringify({ first, title, during, after }));
    await page.run(async () => { for (const r of await navigator.serviceWorker.getRegistrations()) await r.unregister(); });
    await page.close();
    return { first, reloadedApp: title, withIdleMedia: whileHeld, duringDownload: during, download: final.state, afterIdle: after };
  },
};

async function playAndSeek(label) {
  const page = await open();
  state.records = [];
  state.maxOpen = 0;
  const { size } = fileOf(label);
  const info = await media(page, label);
  await sleep(2500);
  const initial = reads(label);
  const initialBytes = initial.reduce((n, r) => n + r.sent, 0);
  const mark = state.records.length;
  const at = await seek(page, 0.9);
  await sleep(1500);
  const seekReads = reads(label).filter((r) => state.records.indexOf(r) >= mark);
  const played = await page.run(async () => {
    const { element } = window.H.m;
    const from = element.currentTime;
    await element.play();
    await new Promise((ok) => setTimeout(ok, 2000));
    element.pause();
    return { advanced: element.currentTime - from, frames: element.getVideoPlaybackQuality?.().totalVideoFrames ?? null, error: element.error?.code ?? null };
  });
  const all = reads(label);
  const total = all.reduce((n, r) => n + r.sent, 0);
  // Nothing between the first metadata region and the seek target was read.
  const middle = all.map(bounds).filter(([a, b]) => b > 8 * MIB && a < size * 0.85);
  const result = { ...info, size, initialBytes, initialRanges: summary(initial), seekedTo: at, seekRanges: summary(seekReads), played, totalBytes: total, maxConcurrent: state.maxOpen };
  must(initialBytes <= 8 * MIB, `metadata read ${initialBytes}`);
  must(at.paused && Math.abs(at.at / info.duration - 0.9) < 0.01, JSON.stringify(at));
  must(played.advanced > 1 && !played.error, JSON.stringify(played));
  must(!middle.length, `preceding bytes were read: ${JSON.stringify(middle.slice(0, 3))}`);
  must(total < size * 0.4, `read ${total} of ${size}`);
  await page.run(() => { window.H.m.element.removeAttribute('src'); window.H.m.element.load(); window.H.m.registered.retire(); });
  await page.close();
  return result;
}

async function measured(label) {
  const page = await open();
  await page.run((src) => window.T.identify(src), source(label));
  await sleep(2000);
  const idle = memory(app.pid);
  const samples = [];
  let sampling = true;
  const t0 = Date.now();
  const loop = (async () => { while (sampling) { samples.push({ s: (Date.now() - t0) / 1000, ...memory(app.pid) }); await sleep(100); } })();
  state.records = [];
  await begin(page, label);
  const final = await settled(page);
  const seconds = (Date.now() - t0) / 1000;
  sampling = false;
  await loop;
  must(final.state === 'delivered', `${final.state} ${final.error}`);
  const saved = await savedFile(label);
  rmSync(join(downloads, saved.name));
  await sleep(3000);
  const peak = (field, from = 0, to = 1) => Math.max(...samples.slice(Math.floor(samples.length * from), Math.ceil(samples.length * to)).map((s) => s[field]));
  const result = {
    ...saved, seconds, slices: reads(label).length, idle, samples: samples.length,
    peak: { rssMiB: peak('rssMiB'), pssMiB: peak('pssMiB'), largestProcessPssMiB: peak('largestProcessPssMiB') },
    peakPssByQuarterMiB: [0, 1, 2, 3].map((q) => peak('pssMiB', q / 4, (q + 1) / 4)), after: memory(app.pid),
  };
  await page.close();
  return result;
}

// ---------------------------------------------------------------- shipping app

const warningCopy = {
  en: 'This tab can’t save upload recovery details. Don’t reload or close it: unresolved uploads would lose Check status. New uploads and sending files are paused until saving works again.',
  'zh-CN': '此标签页无法保存上传恢复信息。请不要刷新或关闭此页面，否则尚未确认的上传将无法再检查状态。在恢复保存之前，新的上传和发送文件将暂停。',
};

/** Runs in the MAIN realm at document start, before the built app's modules. */
function shippingPreload(locale, mode) {
  const key = 'happyranch.threadUploadCustody.v1';
  localStorage.setItem('happyranch.ui.locale', locale);
  const get = Storage.prototype.getItem;
  const set = Storage.prototype.setItem;
  const remove = Storage.prototype.removeItem;
  const fault = window.__shippingFault = { mode, installedReadyState: document.readyState, reads: 0, writes: [], blocked: false, keep: [] };
  fault.actual = () => get.call(sessionStorage, key);
  Storage.prototype.getItem = function (name) {
    if (this === sessionStorage && name === key) {
      fault.reads += 1;
      if (fault.mode === 'read') throw new DOMException('synthetic custody read refusal', 'SecurityError');
    }
    return get.call(this, name);
  };
  Storage.prototype.setItem = function (name, value) {
    if (this === sessionStorage && name === key) {
      const rows = JSON.parse(value).flatMap((record) => record.rows);
      const ids = rows.map((row) => row.operationId);
      // The first refused write MUST already contain a newly bound op ID.
      // Later writes stay refused until the harness restores storage.
      if (fault.mode === 'bind' && ids.some((id) => !fault.keep.includes(id))) fault.blocked = true;
      const refused = fault.mode === 'bind' && fault.blocked;
      fault.writes.push({ method: 'setItem', ids, refused });
      if (refused) throw new DOMException('synthetic custody quota refusal', 'QuotaExceededError');
    }
    return set.call(this, name, value);
  };
  Storage.prototype.removeItem = function (name) {
    if (this === sessionStorage && name === key) {
      const refused = fault.mode === 'bind' && fault.blocked;
      fault.writes.push({ method: 'removeItem', ids: [], refused });
      if (refused) throw new DOMException('synthetic custody quota refusal', 'QuotaExceededError');
    }
    return remove.call(this, name);
  };
}

function shippingDb(sql, ...params) {
  const db = new DatabaseSync(venue.db, { readOnly: true });
  try { return db.prepare(sql).all(...params); } finally { db.close(); }
}
const uploadRequests = (records) => records.filter((r) => /\/thread-file-operations\//.test(r.path));
const beginRequests = (records) => records.filter((r) => r.method === 'PUT' && /\/thread-file-operations\/[^/]+$/.test(r.path));
const sendRequests = (records) => records.filter((r) => r.method === 'POST' && /\/threads(?:\/[^/]+\/send)?$/.test(r.path));
const shippingRows = (page, scope) => page.run((kind) => {
  const root = kind === 'new' ? document.querySelector('[role="dialog"]') : document;
  return [...root.querySelectorAll('[data-testid="upload-row"]')].map((row) => ({
    // v2 middle truncation splits the visible filename across spans; the
    // full name is carried by the truncated label's title attribute.
    name: row.innerText, file: row.querySelector('[data-testid="upload-row-name"] [title]')?.getAttribute('title') ?? null,
    state: row.dataset.state, failure: row.dataset.failure ?? null,
    buttons: [...row.querySelectorAll('button')].map((button) => ({ text: button.innerText, disabled: button.disabled })),
  }));
}, scope);
const shippingJournal = (page) => page.run(() => JSON.parse(window.__shippingFault.actual() ?? '[]'));
const rowOperations = (records) => records.flatMap((record) => record.rows.map((row) => row.operationId));

async function shippingClick(page, scope, text, rowName = null) {
  await page.run((kind, label, filename) => {
    const root = kind === 'new' ? document.querySelector('[role="dialog"]') : document;
    const row = filename ? [...root.querySelectorAll('[data-testid="upload-row"]')].find((node) => node.querySelector('[data-testid="upload-row-name"] [title]')?.getAttribute('title') === filename) : root;
    const button = [...row.querySelectorAll('button')].find((node) => node.textContent.trim() === label || node.getAttribute('aria-label') === label);
    if (!button || button.disabled) throw new Error(`missing or disabled action: ${label}`);
    button.click();
  }, scope, text, rowName);
}

async function shippingDraft(page, scope, locale, text) {
  await page.run((kind, language, body) => {
    const root = kind === 'new' ? document.querySelector('[role="dialog"]') : document;
    const change = (element, value) => {
      if (!element || element.disabled) throw new Error('draft control missing or disabled');
      const type = element instanceof HTMLTextAreaElement ? HTMLTextAreaElement : HTMLInputElement;
      Object.getOwnPropertyDescriptor(type.prototype, 'value').set.call(element, value);
      element.dispatchEvent(new Event('input', { bubbles: true }));
    };
    if (kind === 'new') {
      const byLabel = (label) => document.getElementById([...root.querySelectorAll('label')].find((node) => node.textContent.trim() === label)?.htmlFor);
      change(byLabel(language === 'en' ? 'Subject' : '主题'), `Synthetic shipping ${body}`);
      change(byLabel(language === 'en' ? 'Recipients (comma-separated agent names)' : '收件人（以逗号分隔的智能体名称）'), '@founder');
    }
    change(kind === 'new' ? root.querySelector('textarea') : root.querySelector(`textarea[aria-label="${language === 'en' ? 'Compose follow-up' : '撰写跟进消息'}"]`), body);
  }, scope, locale, text);
}

async function shippingOpenDialog(page, locale) {
  await until('New thread inbox action', () => page.run((label) => Boolean(document.querySelector(`button[aria-label="${label}"]`)), locale === 'en' ? 'New thread' : '新建会话'));
  await page.run((label) => {
    const button = document.querySelector(`button[aria-label="${label}"]`);
    if (!button || button.disabled) throw new Error('New thread action unavailable');
    button.click();
  }, locale === 'en' ? 'New thread' : '新建会话');
  await until('shipping New thread queue', () => page.run(() => Boolean(document.querySelector('[role="dialog"] [data-testid="upload-queue"]'))));
}

async function shippingPage(scope, locale = 'en', mode = 'ok') {
  const preload = `() => (${shippingPreload.toString()})(${JSON.stringify(locale)}, ${JSON.stringify(mode)})`;
  // The detail view intentionally omits the inbox and its New thread action.
  const page = await app.open(`${ORIGIN}/orgs/${venue.org}/threads${scope === 'reply' ? `/${venue.thread}` : ''}`, preload);
  try {
    if (scope === 'new') await shippingOpenDialog(page, locale);
    else await until('shipping reply queue (real capabilities)', () => page.run(() => Boolean(document.querySelector('textarea') && document.querySelector('[data-testid="upload-queue"]'))));
    const environment = await page.run(() => ({ lang: document.documentElement.lang, preload: window.__shippingFault?.installedReadyState, transportProbe: Boolean(window.T), width: innerWidth, height: innerHeight }));
    must(environment.lang === locale && environment.preload === 'loading' && !environment.transportProbe, `not a document-start shipping page: ${JSON.stringify(environment)}`);
    return page;
  } catch (error) {
    await shippingFailure(page, `open-${scope}-${locale}-${mode}`, error);
    await page.close();
    throw error;
  }
}

async function shippingFailure(page, label, error) {
  try {
    const diagnostic = await page.run(() => ({ path: location.pathname, lang: document.documentElement.lang,
      text: document.body.innerText.slice(-12000), fault: window.__shippingFault ? {
        installedReadyState: window.__shippingFault.installedReadyState, reads: window.__shippingFault.reads,
        writes: window.__shippingFault.writes, mode: window.__shippingFault.mode,
      } : null }));
    writeFileSync(join(out, `${browserName}-shipping-${label}-failure.json`), JSON.stringify({ error: error.message, ...diagnostic }, null, 1));
    await page.screenshot(join(out, `${browserName}-shipping-${label}-failure.png`));
  } catch { /* Preserve the original assertion/venue failure. */ }
}

async function shippingSelect(page, scope, locale, name) {
  return page.run((kind, language, filename) => {
    const root = kind === 'new' ? document.querySelector('[role="dialog"]') : document;
    const input = root.querySelector(`input[type="file"][aria-label="${language === 'en' ? 'Attach files' : '添加附件'}"]`);
    if (!input || input.disabled) throw new Error('shipping file input unavailable');
    const bytes = `Synthetic shipping-page attachment: ${filename}\n`;
    const selection = new DataTransfer();
    selection.items.add(new File([bytes], filename, { type: 'text/plain' }));
    input.files = selection.files;
    input.dispatchEvent(new Event('change', { bubbles: true }));
    return { name: filename, bytes, size: new TextEncoder().encode(bytes).length };
  }, scope, locale, name);
}

async function shippingShot(page, name, scope = 'reply') {
  const target = scope === 'new' ? '[role="dialog"] [data-testid="upload-queue"]' : '[data-testid="upload-queue"]';
  await page.run((selector) => document.querySelector(selector)?.scrollIntoView({ block: 'center' }), target);
  const filename = `${browserName}-${name}.png`;
  await page.screenshot(join(out, filename));
  return filename;
}

async function shippingWarning(page, scope, locale) {
  const result = await page.run((kind) => {
    const root = kind === 'new' ? document.querySelector('[role="dialog"]') : document;
    return [...root.querySelectorAll('[data-testid="upload-custody-refused"]')].map((node) => {
      const rect = node.getBoundingClientRect();
      return { text: node.textContent, state: node.dataset.custody, visible: rect.width > 0 && rect.height > 0 && getComputedStyle(node).visibility === 'visible' };
    });
  }, scope);
  must(result.length === 1 && result[0].visible && result[0].state === 'unsaved' && result[0].text === warningCopy[locale], `warning must be visible exactly once: ${JSON.stringify(result)}`);
  return result;
}

async function shippingAttemptBlockedSend(page, scope, locale, requireDisabled = true) {
  const result = await page.run((kind, language) => {
    const root = kind === 'new' ? document.querySelector('[role="dialog"]') : document;
    const label = language === 'en' ? 'Send' : '发送';
    const button = [...root.querySelectorAll('button')].find((node) => node.textContent.trim() === label || node.getAttribute('aria-label') === label);
    if (!button) throw new Error('Send button missing');
    const disabled = button.disabled;
    button.click();
    root.querySelector('textarea').dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', code: 'Enter', bubbles: true, cancelable: true }));
    return { disabled, attempted: ['click', 'Enter'] };
  }, scope, locale);
  // New thread validates an empty/file-refused draft when clicked; the reply
  // composer disables Send. A Ready file plus unsaved custody must disable both.
  if (requireDisabled) must(result.disabled, 'file Send was enabled with unsaved custody');
  await sleep(500);
  return result;
}

async function shippingReadFault(scope, locale) {
  const page = await shippingPage(scope, locale, 'read');
  try {
    // File-only draft: a refused file cannot become a text-only legacy send.
    await shippingDraft(page, scope, locale, '');
    const before = state.records.length;
    const file = await shippingSelect(page, scope, locale, `read-${scope}-${locale}.txt`);
    await until('Not started row', async () => (await shippingRows(page, scope)).some((row) => row.failure === 'custodyRefused'));
    const rows = await shippingRows(page, scope);
    must(rows.length === 1 && rows[0].state === 'failed' && rows[0].buttons.some((button) => button.text === (locale === 'en' ? 'Retry upload' : '重试上传') && !button.disabled), JSON.stringify(rows));
    const warning = await shippingWarning(page, scope, locale);
    const send = await shippingAttemptBlockedSend(page, scope, locale, scope === 'reply');
    const requests = state.records.slice(before);
    must(uploadRequests(requests).length === 0 && sendRequests(requests).length === 0, `unsaved custody issued requests: ${JSON.stringify(requests)}`);
    const fault = await page.run(() => {
      // A successful storage write cannot repair the earlier unreadable journal.
      sessionStorage.setItem('happyranch.threadUploadCustody.v1', '[]');
      return { reads: window.__shippingFault.reads, writes: window.__shippingFault.writes, actual: window.__shippingFault.actual() };
    });
    must(fault.reads > 0 && fault.writes.some((write) => !write.refused) && fault.actual === '[]', 'preload did not exercise the real sessionStorage boundary');
    await shippingWarning(page, scope, locale);
    return { file, rows, warning, send, fault, noBegin: true, noFileSend: true, requests,
      screenshot: await shippingShot(page, `shipping-read-${scope}-${locale}`, scope) };
  } catch (error) {
    await shippingFailure(page, `read-${scope}-${locale}`, error);
    throw error;
  } finally { await page.close(); }
}

async function shippingBindFault(scope) {
  const page = await shippingPage(scope);
  try {
    await shippingDraft(page, scope, 'en', `bind-fault-${scope}`);
    // Keep one genuinely uploaded file so a subsequent UI cancellation makes a
    // changed journal write after recovery. No direct call to product internals.
    const keeper = await shippingSelect(page, scope, 'en', `keeper-${scope}.txt`);
    await until('keeper Ready', async () => (await shippingRows(page, scope)).some((row) => row.state === 'ready'));
    const keep = rowOperations(await shippingJournal(page));
    must(keep.length === 1, 'keeper operation not journaled');
    await page.run((ids) => { window.__shippingFault.keep = ids; window.__shippingFault.mode = 'bind'; }, keep);
    const before = state.records.length;
    const file = await shippingSelect(page, scope, 'en', `bind-${scope}.txt`);
    await until('bound ID withdrawn', async () => (await shippingRows(page, scope)).some((row) => row.failure === 'custodyRefused'));
    const rows = await shippingRows(page, scope);
    const refused = rows.find((row) => row.file === file.name);
    must(refused?.state === 'failed' && refused.buttons.some((button) => button.text === 'Retry upload' && !button.disabled) && refused.name.includes('Not started'), JSON.stringify(rows));
    const warning = await shippingWarning(page, scope, 'en');
    const send = await shippingAttemptBlockedSend(page, scope, 'en');
    const fault = await page.run(() => ({ writes: window.__shippingFault.writes, blocked: window.__shippingFault.blocked }));
    const firstFailure = fault.writes.find((write) => write.refused);
    const withdrawn = firstFailure?.ids.filter((id) => !keep.includes(id)) ?? [];
    must(fault.blocked && withdrawn.length === 1, 'fault did not happen after new operation-ID binding');
    must(fault.writes.at(-1).ids.join() === keep.join(), 'last product journal attempt retained the withdrawn operation ID');
    must(rowOperations(await shippingJournal(page)).join() === keep.join(), 'failed operation leaked into saved custody');
    must(shippingDb('SELECT operation_id FROM thread_file_operations_v1 WHERE operation_id=?', withdrawn[0]).length === 0, 'withdrawn ID reached daemon');
    const requests = state.records.slice(before);
    must(beginRequests(requests).length === 0 && sendRequests(requests).length === 0, `requests before storage recovery: ${JSON.stringify(requests)}`);
    const screenshots = [await shippingShot(page, `shipping-bind-${scope}-unsaved-en`, scope)];
    await page.run(() => { window.__shippingFault.mode = 'ok'; });
    await shippingClick(page, scope, 'Remove file', keeper.name);
    await until('real write clears unsaved warning', () => page.run((kind) => !(kind === 'new' ? document.querySelector('[role="dialog"]') : document).querySelector('[data-testid="upload-custody-refused"]'), scope));
    await until('keeper cancellation', async () => (await shippingRows(page, scope)).some((row) => row.file === keeper.name && row.state === 'cancelled'));
    const recovered = await page.run(() => window.__shippingFault.writes);
    const failedAt = recovered.findIndex((write) => write.refused);
    must(recovered.slice(failedAt + 1).some((write) => !write.refused), 'no successful product journal write after restoration');
    must(!rowOperations(await shippingJournal(page)).includes(withdrawn[0]), 'withdrawn ID survived recovery');
    screenshots.push(await shippingShot(page, `shipping-bind-${scope}-saved-en`, scope));
    // Cancellation dirties the real service census. Its existing minute refresh
    // is deliberate; let it finish before the next independent admission case.
    await sleep(65_000);
    const retryMark = state.records.length;
    await shippingClick(page, scope, 'Retry upload', file.name);
    await until('Retry uses a fresh operation', async () => (await shippingRows(page, scope)).some((row) => row.file === file.name && row.state === 'ready'));
    const retried = rowOperations(await shippingJournal(page));
    const retryRequests = state.records.slice(retryMark);
    must(retried.length === 1 && retried[0] !== withdrawn[0] && beginRequests(retryRequests).length === 1, 'Retry did not bind exactly one fresh ID');
    // A failed row retaining operationId would POST status on it before Retry.
    // Observe that independent boundary rather than a private React field.
    must(!retryRequests.some((record) => record.path.includes(withdrawn[0])), 'Not started row retained its withdrawn operationId');
    screenshots.push(await shippingShot(page, `shipping-bind-${scope}-retry-ready-en`, scope));
    await shippingClick(page, scope, 'Send');
    await until('retried file committed', () => shippingDb('SELECT state FROM thread_file_operations_v1 WHERE operation_id=?', retried[0])[0]?.state === 'bound');
    return { keeper, file, rows, warning, send, withdrawnOperationId: withdrawn[0], savedOperationIds: keep,
      noBegin: true, noFileSend: true, requests, recoveredWrites: recovered,
      retryOperationId: retried[0], retryRequests, noRetainedOperationId: true, screenshots };
  } catch (error) {
    await shippingFailure(page, `bind-${scope}-en`, error);
    throw error;
  } finally { await page.close(); }
}

async function shippingJourney(scope, reload = false) {
  const page = await shippingPage(scope);
  try {
    const name = `shipping-${scope}-${reload ? 'reload' : 'send'}-${browserName}.txt`;
    const text = `Synthetic message ${name}`;
    await shippingDraft(page, scope, 'en', text);
    const before = state.records.length;
    const file = await shippingSelect(page, scope, 'en', name);
    await until('shipping Ready', async () => (await shippingRows(page, scope)).some((row) => row.file === name && row.state === 'ready'));
    const records = await shippingJournal(page);
    const ids = rowOperations(records);
    must(ids.length === 1, `original ID not saved: ${JSON.stringify(records)}`);
    const operation = shippingDb('SELECT operation_id,state FROM thread_file_operations_v1 WHERE operation_id=?', ids[0]);
    must(operation[0]?.state === 'ready' && beginRequests(state.records.slice(before)).length === 1, 'UI Ready was not one real daemon upload');
    const screenshots = [await shippingShot(page, `shipping-${scope}-${reload ? 'reload' : 'send'}-ready-en`, scope)];
    if (reload) {
      const mark = state.records.length;
      await page.goto(`${ORIGIN}/orgs/${venue.org}/threads${scope === 'reply' ? `/${venue.thread}` : ''}`);
      if (scope === 'new') await shippingOpenDialog(page, 'en');
      await until('original custody restored', () => page.run(() => Boolean(document.querySelector('[data-testid="upload-custody-entry"]'))));
      await sleep(1500); // Observe a settled app, including initial effects.
      const restored = await shippingJournal(page);
      const rows = await shippingRows(page, scope);
      must(rowOperations(restored).join() === ids.join() && rows.some((row) => row.file === name && row.state === 'unknown'), `original ID/unknown row not restored: ${JSON.stringify({ restored, rows })}`);
      const requests = state.records.slice(mark);
      must(uploadRequests(requests).length === 0 && sendRequests(requests).length === 0, `reload automatically queried/uploaded/sent: ${JSON.stringify(requests)}`);
      must(shippingDb('SELECT state FROM thread_file_operations_v1 WHERE operation_id=?', ids[0])[0]?.state === 'ready', 'reload changed daemon operation');
      screenshots.push(await shippingShot(page, `shipping-${scope}-restored-en`, scope));
      return { file, originalOperationId: ids[0], restored, rows, noAutomaticBeginUploadStatusSend: true, requests, screenshots };
    }
    await shippingClick(page, scope, 'Send');
    const message = await until('one committed daemon message with attachment', () => {
      const rows = shippingDb('SELECT m.thread_id,m.seq,a.thread_attachment_id,a.display_name,a.size_bytes FROM thread_messages m JOIN thread_message_attachments a ON a.thread_id=m.thread_id AND a.message_seq=m.seq WHERE m.body_markdown=?', text);
      return rows.length > 0 && rows;
    });
    must(message.length === 1 && message[0].display_name === name && message[0].size_bytes === file.size, `message/attachment mismatch: ${JSON.stringify(message)}`);
    must(shippingDb('SELECT state FROM thread_file_operations_v1 WHERE operation_id=?', ids[0])[0]?.state === 'bound', 'send did not bind original upload');
    await until('message rendered with attachment', () => page.run((body, filename) => document.body.innerText.includes(body) && [...document.querySelectorAll('button[aria-haspopup="dialog"]')].some((node) => node.textContent.includes(filename)), text, name));
    screenshots.push(await shippingShot(page, `shipping-${scope}-sent-en`));
    await page.run((filename) => [...document.querySelectorAll('button[aria-haspopup="dialog"]')].find((node) => node.textContent.includes(filename)).click(), name);
    await until('shipping viewer renders original bytes', () => page.run((filename, bytes) => [...document.querySelectorAll('[role="dialog"]')].some((node) => node.textContent.includes(filename) && node.textContent.includes(bytes.trim())), name, file.bytes));
    screenshots.push(await shippingShot(page, `shipping-${scope}-viewer-en`));
    must(beginRequests(state.records.slice(before)).length === 1 && sendRequests(state.records.slice(before)).length === 1, `expected one upload and one Send: ${JSON.stringify(state.records.slice(before))}`);
    return { file, originalOperationId: ids[0], message, viewer: 'actual text bytes rendered', requests: state.records.slice(before), screenshots };
  } catch (error) {
    await shippingFailure(page, `${scope}-${reload ? 'reload' : 'send'}-en`, error);
    throw error;
  } finally { await page.close(); }
}

const shipping = {
  shipping_read_reply_en: () => shippingReadFault('reply', 'en'),
  shipping_read_new_en: () => shippingReadFault('new', 'en'),
  shipping_read_reply_zh: () => shippingReadFault('reply', 'zh-CN'),
  shipping_read_new_zh: () => shippingReadFault('new', 'zh-CN'),
  shipping_bind_reply_en: () => shippingBindFault('reply'),
  shipping_bind_new_en: () => shippingBindFault('new'),
  shipping_send_reply_en: () => shippingJourney('reply'),
  shipping_send_new_en: () => shippingJourney('new'),
  shipping_reload_reply_en: () => shippingJourney('reply', true),
  shipping_reload_new_en: () => shippingJourney('new', true),
};

const groups = {
  main,
  shipping,
  memory: {
    warm_up: () => measured('small'),
    memory_mid: () => measured('mid'),
    memory_large: () => measured('large'),
  },
  /**
   * About 8 KiB/s, so 4 MB lasts some 460 s and its last slice about four
   * minutes. The proxy does not delay the last block of a slice, which makes
   * the whole several percent faster than size / rate.
   */
  slow: {
    async slow_download() {
      const page = await open();
      fault(() => ({ rate: 8 * 1024 }));
      await begin(page, 'slow');
      const t0 = Date.now();
      // The owning tab goes to the background, where its timers are throttled.
      const front = await open();
      await front.front();
      const visibility = await page.run(() => document.visibilityState);
      const final = await settled(page);
      state.rules = [];
      const seconds = (Date.now() - t0) / 1000;
      const longest = Math.max(...reads('slow').map((r, i, all) => ((all[i + 1]?.t ?? Date.now()) - r.t) / 1000));
      must(final.state === 'delivered' && seconds > 360, `${final.state} ${final.error} after ${seconds} s`);
      return { ...(await savedFile('slow')), visibility, seconds, slices: reads('slow').length, longestSliceSeconds: longest };
    },
  },
};

// ---------------------------------------------------------------- run

const group = groups[arg('group', 'main')];
const names = smoke ? ['download_names'] : arg('cases')?.split(',') ?? Object.keys(group);
const receipt = { browser: null, group: arg('group', 'main'), mutation, smoke,
  head: execFileSync('git', ['rev-parse', 'HEAD'], { cwd: WEB, encoding: 'utf8' }).trim(),
  node: { path: process.execPath, version: process.version },
  started: new Date().toISOString(), worker: createHash('sha256').update(mutated(workerSource)).digest('hex'), page: createHash('sha256').update(bundle).digest('hex'), cases: {} };
let failed = 0;
let finalizing;
const finalize = () => finalizing ??= (async () => {
  receipt.browserHome = browserHome;
  receipt.downloadDirectory = downloads;
  receipt.chromeSocketTmp = chromeSocketTmp ?? null;
  receipt.chromeSocketMode = chromeSocketTmp ? statSync(chromeSocketTmp).mode & 0o777 : null;
  writeFileSync(join(out, `${browserName}-${arg('group', 'main')}${mutation ? `-mutant-${mutation.replace(/[:,]/g, '-')}` : ''}.json`), `${JSON.stringify(receipt, null, 1)}\n`);
  await Promise.race([app?.close(), sleep(5000)]);
  for (const child of children) {
    try { process.kill(-child.pid, 'SIGKILL'); } catch { /* Already gone. */ }
  }
  proxy.closeAllConnections();
  proxy.close();
  await sleep(500);
  if (chromeSocketTmp) rmSync(chromeSocketTmp, { recursive: true, force: true });
  rmSync(tmp, { recursive: true, force: true });
})();
for (const [signal, code] of [['SIGINT', 130], ['SIGTERM', 143]]) process.once(signal, () => {
  receipt.signal = signal;
  void finalize().then(() => process.exit(code));
});
try {
  app = browserName === 'chrome' ? await chrome() : await firefox();
  receipt.browser = app.version;
  if (browserName === 'firefox') {
    const probe = await app.open('about:blank');
    try {
      const types = await probe.run(() => Object.fromEntries([
        'video/mp4; codecs="avc1.42c014, mp4a.40.2"',
        'audio/mp4; codecs="mp4a.40.2"',
        'video/webm; codecs="vp8, opus"',
      ].map((type) => [type, { canPlayType: document.createElement('video').canPlayType(type), mediaSource: MediaSource.isTypeSupported(type) }])));
      const codecSupportInfo = await app.system("const { Troubleshoot } = ChromeUtils.importESModule('resource://gre/modules/Troubleshoot.sys.mjs'); return (await Troubleshoot.snapshot()).media.codecSupportInfo;");
      receipt.codecPreflight = { ...app.mediaEnvironment, types, codecSupportInfo };
      must(Object.values(types).every((value) => value.canPlayType && value.mediaSource), `Firefox decoder preflight failed: ${JSON.stringify(receipt.codecPreflight)}; H.264/AAC and VP8/Opus are required. Check the installed Snap FFmpeg/Mesa libraries.`);
      console.log('firefox decoder preflight: PASS H.264/AAC, VP8/Opus');
    } finally {
      await probe.close();
    }
  }
  if (smoke) {
    const required = { fast: 'fast.mp4', tail: 'tail.mp4', clip: 'clip.webm', tone: 'tone.mp3', wav: 'long.wav' };
    for (const [label, name] of Object.entries(required)) must(fileOf(label)?.name === name && fileOf(label).size > 50_000_010, `missing or undersized MEDIA_DIR label: ${label} (${name})`);
    receipt.mediaLabels = Object.keys(required);
    console.log(`${browserName} main media labels: ${receipt.mediaLabels.join(',')}`);
  }
  for (const name of names) {
    state.rules = [];
    state.worker = null;
    for (const file of diskNames()) rmSync(join(downloads, file)); // Each case judges only its own files.
    const t0 = Date.now();
    try {
      receipt.cases[name] = { result: 'PASS', ...(await Promise.race([group[name](), sleep(arg('group', 'main') === 'main' ? 120_000 : 900_000).then(() => { throw new Error('case timed out'); })])) };
      if (receipt.cases[name].notRun) receipt.cases[name].result = 'NOT RUN';
    } catch (error) {
      failed += 1;
      receipt.cases[name] = { result: 'FAIL', error: String(error.message).slice(0, 2400) };
      if (argv.includes('--debug')) console.log(error.stack, JSON.stringify(state.records.slice(-12)));
    }
    receipt.cases[name].seconds ??= (Date.now() - t0) / 1000;
    console.log(`${browserName} ${name}: ${receipt.cases[name].result} ${receipt.cases[name].error ?? ''}`);
  }
} catch (error) {
  receipt.launchError = String(error.message);
  throw error;
} finally {
  await finalize();
}
process.exit(failed ? 1 : 0);
