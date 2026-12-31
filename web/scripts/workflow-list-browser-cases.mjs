/** Controlled responses for the authoring list, in the existing workflow-setup browser venue. */
import { canonical, sha, journalKey, hex32, journalRecord, setupClaim } from './setup-journal-seed.mjs';

const quote = JSON.stringify;
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
const api = 'workflows/sequential/authoring/v1/';
const list = api + 'workflows';
const links = "[...document.querySelectorAll('main a[data-row-link]')]";
const btn = (name, scope = 'main') => `[...document.querySelectorAll('${scope} button')].find(b=>b.textContent.trim()===${quote(name)})`;
const link = row => `document.querySelector('main a[data-row-link][href$="/${row.definition_id}"]')`;
const documentFor = name => ({ format: 'org-workflow@1', name, nodes: [
  { key: '0000000000000001', name: 'Write', responsibilities: 'Write a brief.', paths: [{ label: 'Ready', to: { kind: 'auto' } }] },
  { key: '0000000000000002', name: 'Verify', responsibilities: 'Read it.', paths: [{ label: 'Done', to: { kind: 'complete' } }] },
] });

function custom(org, digit, name, version = 1, document = documentFor(name)) {
  const identity = `org/${org}/${digit.repeat(32)}`;
  const digest = sha([identity, version, document]);
  return { identity, name, version, definition_id: 'seq-definition-' + sha([digest]), definition_digest: digest,
    source_digest: sha(canonical(document)), origin: 'org', actions: ['view', 'edit', 'retire'],
    node_names: document.nodes.map(n => n.name), node_count: document.nodes.length, path_count: document.nodes.length,
    created_by: { kind: 'founder' } };
}

export async function runWorkflowListCases(h, { org, f, selected }) {
  const { openPage, closePage, evaluate, waitTrue, clickSrc, capture, check, beginCase, endCase, base, tr, seedLocale, ledger, cdp } = h;
  const root = `/orgs/${org}/workflows`;
  const key = quote(journalKey(org));
  const a = { ...custom(org, 'a', 'Weekly report', 2), created_by: { kind: 'agent', agent_id: 's3_manager', task_id: 'TASK-701' } };
  const b = custom(org, 'b', 'Release checklist'), d = custom(org, 'd', 'Retired'), e = custom(org, 'e', a.name);
  const preset = f.seed.definitions.definitions.find(x => x.pin.version === 3);
  const graph = JSON.parse(preset.definition_json);
  const coding = { ...preset.pin, origin: 'release', definition_id: preset.id, actions: ['view', 'retire'],
    name: graph.description, node_count: graph.nodes.length, node_names: graph.nodes.map(n => n.id),
    path_count: graph.nodes.reduce((n, node) => n + Object.keys(node.outcomes).length, 0) };
  const detail = (row, document = documentFor(row.name)) => row.origin === 'org'
    ? { ...row, document, high_water: document.nodes.at(-1).key, resolved: [] } : { ...row, definition: graph };
  const pin = row => ({ ...preset.pin, ...Object.fromEntries(['identity', 'version', 'definition_digest', 'source_digest'].map(k => [k, row[k]])) });
  function settings(row, generation = 2) {
    const value = f.view(generation);
    value.snapshot.definition = pin(row);
    value.snapshot.limits = { max_visits: 64, max_events: 4096, max_recoveries: 4 };
    return value;
  }
  const page = (workflows, next_after = null) => ({ workflows, next_after });
  const normal = () => [page([a, b, coding], b.identity), page([], d.identity), page([e])];
  let pages, details, held, onWrite, operation;
  function reset() {
    f.reset();
    pages = normal();
    details = new Map([a, b, coding, e].map(row => [row.definition_id, detail(row)]));
    held = [];
    onWrite = operation = null;
    for (const row of [a, b, e]) f.setCurrent(settings(row), org, row.identity);
  }
  async function pending(when, label, timeout = 3000) {
    const deadline = Date.now() + timeout;
    while (!when() && Date.now() < deadline) await sleep(20);
    check(label, !!when(), true);
  }
  const release = () => held.splice(0).forEach(send => send());
  f.listResponse = (req, res, path, row, slug, json, fail) => {
    if (!path.startsWith(api)) return false;
    if (path === list) {
      const after = new URLSearchParams(row.search).get('after');
      const index = after === null ? 0 : pages.findIndex(p => p.next_after === after) + 1;
      const result = pages[index];
      const finish = () => {
        row.released = Date.now();
        if (result?.status) fail(res, result.status, result.code ?? 'synthetic_failure');
        else json(res, 200, { workflows: result?.workflows ?? [], next_after: result?.next_after ?? null });
      };
      if (result?.hold) held.push(finish);
      else if (result?.delay) setTimeout(finish, result.delay);
      else finish();
    } else if (path.startsWith(list + '/')) {
      const value = details.get(decodeURIComponent(path.slice(list.length + 1)));
      if (typeof value === 'function') value(body => json(res, 200, body), () => fail(res, 503, 'synthetic_failure'));
      else if (value) json(res, 200, value);
      else fail(res, 404, 'workflow_not_found');
    } else if (path === api + 'operations' && operation) json(res, 200, operation);
    else if (req.method === 'PUT' && onWrite) {
      let raw = '';
      req.on('data', chunk => { raw += chunk; });
      req.on('end', () => {
        row.body = JSON.parse(raw);
        onWrite(row.body, body => json(res, 200, body), () => {
          // Lose the body after headers. Closing a reused socket before
          // headers makes Chrome replay the PUT at the transport layer.
          res.writeHead(200, { 'content-type': 'application/json', 'content-length': '1024' });
          res.write('{', () => res.destroy());
        }, (code = 'base_version_stale') => fail(res, 409, code));
      });
    } else fail(res, 404, 'operation_not_found');
    return true;
  };
  const open = (route = root, locale = 'en', width = 1440, init = `localStorage.removeItem(${key});`) =>
    openPage(base + route, { width, height: width === 390 ? 844 : 900, init: seedLocale(locale) + '\n' + init });
  const nav = (p, route) => evaluate(p, `history.pushState({}, '', ${quote(route)}); window.dispatchEvent(new PopStateEvent('popstate'))`);
  const button = (id, locale = 'en', scope) => btn(tr(locale, id), scope);
  const visible = expression => `Boolean(${expression})`;
  const text = (id, locale = 'en') => `document.body.textContent.includes(${quote(tr(locale, id))})`;
  const ready = (p, expression, label) => waitTrue(p, expression, label, 4000).then(ok => check(label, ok, true));
  const loaded = (p, locale) => ready(p, visible(button('wfa.new', locale)), 'complete grant');
  const listReads = from => ledger.slice(from).filter(r => r.path.endsWith('/' + list));
  const writes = from => ledger.slice(from).filter(r => r.method !== 'GET');
  const order = p => evaluate(p, `${links}.map(l=>l.pathname.split('/').pop())`);
  const shot = async (p, state, locale, width) => {
    check('no horizontal overflow', await evaluate(p, 'document.documentElement.scrollWidth <= innerWidth+1'), true);
    check('localized actions within clipping bounds', await evaluate(p, `[...document.querySelectorAll('main button,main a[data-row-link]')].every(el=>{
      const r=el.getBoundingClientRect();
      if (!r.width || !r.height || r.left<0 || r.right>innerWidth+1 || el.scrollWidth>el.clientWidth+1 && el.clientWidth) return false;
      for(let parent=el.parentElement;parent;parent=parent.parentElement) {
        if (!['hidden','clip'].includes(getComputedStyle(parent).overflowX)) continue;
        const box=parent.getBoundingClientRect();
        if (r.left<box.left-1 || r.right>box.right+1) return false;
      }
      return true;
    })`), true);
    await capture(p, `list-${state}-${locale}-${width}`, { state, locale, width });
  };
  const cursorOrder = from => check('each raw cursor once', listReads(from).map(r => new URLSearchParams(r.search).get('after')), [null, b.identity, d.identity]);
  if (selected === 'List-time') {
    beginCase(selected, 'cold sidebar click with fixed two-second continuation delay');
    reset();
    pages[1].delay = 2000;
    const p = await open(`/orgs/${org}/tasks`);
    const tab = `document.querySelector('a[href="${root}"]')`;
    await ready(p, visible(tab), 'Workflows link');
    const from = ledger.length;
    await evaluate(p, `(${tab}).addEventListener('click', () => {
      window.clickTime = Date.now();
      function frame() {
        const el = ${link(a)};
        if (el && el.tabIndex >= 0) {
          const r = el.getBoundingClientRect();
          if (r.width && r.height && r.top >= 0 && r.bottom < innerHeight && document.elementFromPoint(r.left+r.width/2, r.top+r.height/2) === el) {
            el.focus({preventScroll:true});
            if (document.activeElement === el) { window.usableTime = Date.now(); return; }
          }
        }
        requestAnimationFrame(() => setTimeout(frame, 0));
      }
      // Inspect after a frame, not a DOM mutation before the first paint.
      requestAnimationFrame(() => setTimeout(frame, 0));
    }, {once:true})`);
    await clickSrc(p, tab);
    await loaded(p);
    await ready(p, 'Boolean(window.usableTime)', 'painted, focusable, hit-testable A');
    const [click, usable] = await evaluate(p, '[window.clickTime,window.usableTime]');
    const [first, second, last] = listReads(from);
    const timing = { click, first: first?.released, second: second?.t, usable, release: second?.released, end: last?.released, ms: usable - click };
    first.timing = timing;
    console.log('TIMING', timing);
    check('usable before page two release', usable > click && usable < second?.released, true);
    cursorOrder(from);
    check('final order', await order(p), [a, b, coding, e].map(w => w.definition_id));
    check('zero writes', writes(from), []);
    await closePage(p);
    endCase();
    return;
  }
  const panel = `section[aria-labelledby="seqwf-setup-original"]`;
  const route = w => root + '/w/' + w.definition_id;
  const journal = p => evaluate(p, `JSON.parse(localStorage.getItem(${key}))?.journal`);
  const conflict = async (mode, locale = 'en', width = 1440) => {
    reset();
    f.setMutation(mode);
    const p = await open(route(a), locale, width);
    const allow = button('wfa.runs.allow', locale);
    await ready(p, visible(allow), 'disabled custom settings on detail');
    await clickSrc(p, allow);
    await ready(p, visible(button('seqwf.setup.adopt', locale)), 'real conflict on detail');
    const claim = setupClaim(ledger.findLast(r => r.path.endsWith('/settings/admission')).body);
    check('definite refusal releases durable send', (await journal(p)).entries[a.identity]?.pending ?? null, null);
    pages = [page([b, coding])]; // the conflicted row is gone
    const before = ledger.length;
    await nav(p, root);
    await loaded(p, locale);
    await ready(p, visible(`document.querySelector('${panel}')`), 'conflict recovery without the row');
    const auto = ledger.slice(before).filter(r => r.path.includes('/workflows/sequential/'));
    console.log('AUTOMATIC', auto.map(r => r.method + ' ' + r.path + r.search));
    check('automatic traffic limited to the list', auto.map(r => r.path.split('/sequential/')[1]), ['authoring/v1/workflows']);
    return { p, claim };
  };
  if (selected === 'List-conflict') {
    beginCase(selected, 'explicit list recovery only after a controlled detail conflict');
    const { p, claim } = await conflict('stale');
    const after = ledger.length;
    const refresh = button('workflows.refresh', 'en', panel);
    const adopt = button('seqwf.setup.adopt', 'en', panel);
    const locked = `(${adopt})?.getAttribute('aria-disabled')==='true'`;
    const unlocked = `(${adopt})?.getAttribute('aria-disabled')==='false'`;
    f.setRead('hold');
    await clickSrc(p, refresh);
    await ready(p, locked, 'fetching keeps Continue locked');
    const settled = `Boolean(document.querySelector('${panel} [role=status][aria-busy=false]'))`;
    check('one held settings GET', f.heldReadCount(), 1);
    f.releaseReads();
    await ready(p, settled, 'rejected generation read returned');
    await ready(p, locked, 'generation_stale rejects equality');
    f.setRead('ok');
    const automatic = start => ledger.slice(start).filter(r => r.path.includes('/workflows/') && !r.path.endsWith('/' + list))
      .map(r => r.method + ' ' + r.path + r.search);
    const refocus = async () => {
      const start = ledger.length;
      const tab = await openPage(base + '/__w4a_blank');
      await ready(p, 'document.hidden', 'list tab hidden');
      await closePage(tab);
      await ready(p, '!document.hidden', 'list tab visible');
      await sleep(200);
      check('no automatic history on refocus', automatic(start), []);
      check('refocus keeps equality locked', await evaluate(p, locked), true);
    };
    await refocus();
    pages = [page([b, coding], b.identity), { ...page([]), hold: true }];
    await clickSrc(p, button('workflows.refresh'));
    await pending(() => held.length === 1, 'list Refresh holds page two');
    await ready(p, visible(link(b)), 'refreshed first page');
    await refocus();
    check('page two still held', held.length, 1);
    pages[1].hold = false;
    release();
    await loaded(p);
    const reconnect = ledger.length;
    await evaluate(p, "window.dispatchEvent(new Event('offline')); window.dispatchEvent(new Event('online'))");
    await sleep(200);
    check('no automatic history on reconnect', automatic(reconnect), []);
    check('reconnect keeps equality locked', await evaluate(p, locked), true);
    for (const [mode, value] of [['error', settings(a, 3)], ['ok', settings(b, 3)], ['ok', settings(a, 1)]]) {
      f.setRead(mode);
      f.setCurrent(value, org, a.identity);
      await clickSrc(p, refresh);
      await sleep(180);
      check('failed, foreign or stale read cannot release', await evaluate(p, locked), true);
    }
    f.setCurrent(settings(a, 3), org, a.identity);
    await clickSrc(p, refresh);
    await ready(p, unlocked, 'newer settings enable Continue');
    check('no automatic release', await evaluate(p, `document.querySelector('${panel}').textContent.includes(${quote(claim.key)})`), true);
    await clickSrc(p, adopt);
    await ready(p, `!document.querySelector('${panel}')`, 'Continue reconciles');
    check('journal cleared', (await journal(p)).entries[a.identity]?.pending ?? null, null);
    check('only affected identity', ledger.slice(after).filter(r => r.path.endsWith('/views/v2/settings')).map(r => r.identity), Array(5).fill(a.identity));
    check('no resend', writes(after), []);
    await closePage(p);
    endCase();
    return;
  }
  const locales = ['en', 'zh-CN'];
  const erase = row => `(${link(row)})?.closest('li').querySelector('button')`;
  const edit = row => `(${link(row)})?.closest('li').querySelector('a[href$="/edit"]')`;
  const noGrant = (p, locale) => evaluate(p, `!(${button('wfa.new', locale)})`);
  const shown = (p, row) => ready(p, visible(link(row)), 'row ' + row.identity.slice(-1));
  const refreshList = p => clickSrc(p, button('workflows.refresh'));
  const cursors = from => listReads(from).map(r => new URLSearchParams(r.search).get('after'));
  const target = (p, path) => ready(p, `location.pathname===${quote(path)}`, 'navigation to ' + path);
  if (selected === 'List-held') {
    beginCase(selected, 'manual hold, independent tab and automatic empty continuation');
    reset();
    pages[1].hold = true;
    const sibling = await open(`/orgs/${org}/tasks`);
    await ready(sibling, visible(`document.querySelector('a[href="${root}"]')`), 'sibling route');
    await sleep(200);
    await closePage(sibling);
    const shell = new Set(ledger.map(r => r.method + ' ' + r.path));
    const from = ledger.length;
    const p = await open(root, 'en', 390);
    await shown(p, a);
    check('second response held', held.length, 1);
    check('first page not a grant', await noGrant(p), true);
    check('no false unlisted or empty state', await evaluate(p, `!(${text('wfa.listEmpty')}||${text('wfa.retire.unlistedBody')})`), true);
    const beforeDetail = ledger.length;
    const href = await evaluate(p, `(${link(a)}).href`);
    check('link to exact A', href, base + route(a));
    const tab = await openPage(href);
    await target(tab, route(a));
    await ready(tab, visible(button('wfa.runs.allow')), 'detail ready before list tail');
    check('separate detail requests', ledger.slice(beforeDetail).filter(r => r.path.includes('/workflows/')).map(r => r.path.split('/sequential/')[1]),
      ['authoring/v1/workflows/' + a.definition_id, 'views/v2/settings']);
    await closePage(tab);
    const afterDetail = ledger.length;
    release();
    await loaded(p);
    cursorOrder(from);
    check('unattributed automatic requests', [...ledger.slice(from, beforeDetail), ...ledger.slice(afterDetail)]
      .filter(r => !r.path.endsWith('/'+list) && !shell.has(r.method + ' ' + r.path)), []);
    check('ordered distinct heads', await order(p), [a, b, coding, e].map(w => w.definition_id));
    await evaluate(p, `(${link(coding)}).focus()`);
    for (let i = 0; i < 2; i++) {
      for (const type of ['keyDown', 'keyUp']) await cdp.send('Input.dispatchKeyEvent', { type, key: 'Tab', code: 'Tab', windowsVirtualKeyCode: 9 }, p.sessionId);
    }
    check('keyboard reaches final link', await evaluate(p, `document.activeElement === ${link(e)}`), true);
    await clickSrc(p, link(e));
    await target(p, route(e));
    check('zero writes', writes(from), []);
    await closePage(p);
    endCase();
    return;
  }
  async function setOffline(tab, offline) {
    await cdp.send('Network.emulateNetworkConditions', {
      offline, latency: 0, downloadThroughput: -1, uploadThroughput: -1,
    }, tab.sessionId);
    await ready(tab, `navigator.onLine===${!offline}`, offline ? 'browser offline' : 'browser reconnected');
  }
  async function checkPaused(tab, locale, mark, when) {
    // Let the observer render without waiting for a request that cannot start yet.
    await evaluate(tab, 'new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(()=>resolve(true))))');
    check(when + ' offline before page one', [await evaluate(tab, 'navigator.onLine'), cursors(mark)], [false, []]);
    check(when + ' no obsolete rows, links, Edit or Delete', [await order(tab), await evaluate(tab,
      `document.querySelectorAll('main ul[aria-label] li, main a[href$="/edit"], main li button').length`)], [[], 0]);
    check(when + ' loading without New or unlisted recovery', await evaluate(tab,
      `[${text('wfa.listLoading', locale)}, !!(${button('wfa.new', locale)}), !!document.getElementById('wf-unlisted-retires')]`), [true, false, false]);
  }

  if (selected === 'List-refresh') {
    beginCase(selected, 'new chains replace delayed tails, refusal and retry');
    const from = ledger.length;
    reset();
    pages[1].hold = true;
    const p = await open();
    await shown(p, a);
    const changed = custom(org, 'a', 'Revised', 3), added = custom(org, 'f', 'Added');
    pages = [page([changed], b.identity), page([added])];
    await refreshList(p);
    await loaded(p);
    release();
    await sleep(120);
    check('fresh chain only', await order(p), [changed.definition_id, added.definition_id]);
    pages = normal();
    pages[1].hold = true;
    await refreshList(p);
    await shown(p, a);
    const foreign = custom('workflow-other', '1', 'Other org');
    pages = [page([foreign])];
    await nav(p, '/orgs/workflow-other/workflows');
    await shown(p, foreign);
    release();
    await sleep(100);
    check('org switch drops obsolete rows', await order(p), [foreign.definition_id]);
    pages = [page([], b.identity), { ...page([e]), hold: true }];
    await nav(p, root);
    await pending(() => held.length === 1, 'empty first page requests tail');
    await ready(p, text('wfa.listLoading'), 'empty first page still loading');
    check('no premature empty result', await evaluate(p, text('wfa.listEmpty')), false);
    release();
    await shown(p, e);
    for (const [name, replies] of [
      ['first', [{ status: 503 }]], ['tail', [normal()[0], { status: 503 }]],
      ['migration', [{ status: 409, code: 'migration_required' }]],
      ['cycle', [normal()[0], page([], b.identity)]],
      ...[401, 403].map(status => [String(status), [normal()[0], { status }]]),
    ]) {
      const start = ledger.length;
      pages = replies;
      await refreshList(p);
      const retry = button(name === 'migration' ? 'wfa.checkAgain' : 'wfa.retry');
      await ready(p, visible(retry), name + ' recovery');
      check(name + ' hides data and actions', [await order(p), await noGrant(p)], [[], true]);
      // The shared transport acquires a new bearer once on 401 and repeats
      // only that GET. It must never follow the refused cursor.
      if (name === '401') {
        check('401 re-bootstrap and one retry of the refused page', ledger.slice(start).map(r =>
          r.path.endsWith('/bootstrap') ? 'bootstrap' : new URLSearchParams(r.search).get('after')),
          [null, b.identity, 'bootstrap', b.identity]);
      } else check(name + ' stopped', cursors(start).length, replies.length);
      pages = normal();
      const retryFrom = ledger.length;
      await clickSrc(p, retry);
      await loaded(p);
      cursorOrder(retryFrom);
    }
    const mark = ledger.length;
    pages = [page([changed], b.identity), page([added])];
    await setOffline(p, true);
    await refreshList(p);
    await checkPaused(p, 'en', mark, 'manual Refresh');
    await setOffline(p, false);
    await loaded(p);
    check('one fresh chain on reconnect', [cursors(mark), await order(p)], [[null, b.identity], [changed.definition_id, added.definition_id]]);
    check('no automatic history on reconnect', ledger.slice(mark).filter(r => /\/(runs|tasks|jobs|settings|operations)(\/|$)/.test(r.path)), []);
    check('zero writes', writes(from), []);
    await closePage(p);
    endCase();
    return;
  }
  if (selected === 'List-layout') {
    for (const locale of locales) for (const width of [390, 1440]) {
      beginCase(`${selected}-${locale}-${width}`, 'localized actionable list and recovery states');
      reset();
      const from = ledger.length;
      pages[0].hold = true;
      pages[1].hold = true;
      const p = await open(root, locale, width);
      await ready(p, text('wfa.listLoading', locale), 'localized loading');
      await shot(p, 'loading', locale, width);
      release();
      await shown(p, a);
      check('partial rows and no grant', [await order(p), await noGrant(p, locale)], [[a, b, coding].map(w => w.definition_id), true]);
      await shot(p, 'partial', locale, width);
      release();
      await loaded(p, locale);
      await shot(p, 'ready', locale, width);
      const switchFrom = ledger.length;
      await evaluate(p, `window.firstLink = (${link(a)}); window.firstLink.focus()`);
      await h.crossTabSwitch(p, locale === 'en' ? 'zh-CN' : 'en', { background: true });
      check('same authored name and focus', await evaluate(p, `document.activeElement === window.firstLink && window.firstLink === ${link(a)} && document.activeElement.textContent === ${quote(a.name)}`), true);
      await h.crossTabSwitch(p, locale, { background: true });
      check('no switch traffic', ledger.slice(switchFrom), []);
      pages = [{ status: 503 }];
      await clickSrc(p, button('workflows.refresh', locale));
      await ready(p, text('wfa.listError', locale), 'localized error');
      await shot(p, 'error', locale, width);
      pages = [page([])];
      await clickSrc(p, button('wfa.retry', locale));
      await loaded(p, locale);
      await ready(p, text('wfa.listEmpty', locale), 'localized empty');
      await shot(p, 'empty', locale, width);
      check('zero writes', writes(from), []);
      await closePage(p);
      endCase();
    }
    return;
  }
  const editor = "document.querySelector('#wf-name')";
  const save = button('wfa.save');
  async function fill(p, selector, value) {
    await evaluate(p, `(() => {
      const el = document.querySelector(${quote(selector)});
      Object.getOwnPropertyDescriptor(Object.getPrototypeOf(el), 'value').set.call(el, ${quote(value)});
      el.dispatchEvent(new Event('input', {bubbles:true}));
    })()`);
  }
  function receipt(command, row) {
    const { operation_key, submitted_revision, base_version, identity: target } = command;
    const saving = !!command.document;
    return { format: 'org-workflow-receipt@1', principal: 'founder', org_slug: org, action: saving ? 'save' : 'retire',
      target, operation_key, submitted_revision, base_version, request_digest: sha(canonical(command)), identity: row.identity,
      version: row.version, source_digest: row.source_digest, definition_id: row.definition_id, definition_digest: row.definition_digest,
      generation: saving ? row.version : null,
      settings_id: saving ? 'seq-settings-' + sha([org, 'founder', 'author-save/' + sha([org, operation_key])]) : null };
  }
  if (selected === 'List-create') {
    beginCase(selected, 'fresh grants per create mount and later failed refresh');
    reset();
    pages = [page([coding])];
    const p = await open();
    await loaded(p);
    check('preset-only grant', await order(p), [coding.definition_id]);
    const from = ledger.length;
    pages = normal();
    pages[1].hold = true;
    await clickSrc(p, button('wfa.new'));
    await pending(() => held.length, 'new waits for tail');
    check('no draft before grant', await journal(p) ?? null, null);
    pages[1] = { status: 503, next_after: d.identity };
    release();
    await ready(p, text('wfa.createUnavailable'), 'draft route needs its own successful read');
    const draftRoute = await evaluate(p, 'location.pathname');
    const draftKey = draftRoute.split('/').at(-1);
    check('one allocated key', Object.keys((await journal(p)).entries), [draftKey]);
    check('each route starts from page one', cursors(from), [null, b.identity, d.identity, null, b.identity]);
    await nav(p, root + '/new');
    await ready(p, text('wfa.createUnavailable'), 'failed /new');
    check('failed read allocated nothing', Object.keys((await journal(p)).entries), [draftKey]);
    pages = normal();
    pages[2].hold = true;
    await nav(p, draftRoute);
    await pending(() => held.length, 'direct draft waits through empty page');
    check('no premature editor', await evaluate(p, `!${editor}`), true);
    release();
    await ready(p, visible(editor), 'draft reopened');
    check('same key after direct open', Object.keys((await journal(p)).entries), [draftKey]);
    await fill(p, '#wf-name', 'My workflow');
    await fill(p, 'input[id^=wf-node-name]', 'Review');
    await fill(p, 'textarea[id^=wf-resp]', 'Read and decide');
    await sleep(180);
    await evaluate(p, `window.nameInput=${editor}; ${editor}.focus(); ${editor}.setSelectionRange(1,4)`);
    const switchFrom = ledger.length;
    const previous = await journal(p);
    for (const next of ['zh-CN', 'en']) {
      await h.crossTabSwitch(p, next, { background: true });
      check('draft focus and selection', await evaluate(p, `[window.nameInput===${editor} && document.activeElement===${editor},${editor}.value,${editor}.selectionStart,${editor}.selectionEnd]`),
        [true, 'My workflow', 1, 4]);
      check('stored draft retained', await journal(p), previous);
    }
    check('no switch requests', ledger.slice(switchFrom), []);
    onWrite = (command, send, drop) => {
      const row = custom(org, 'f', command.document.name, 1, command.document);
      operation = receipt(command, row);
      drop();
    };
    await clickSrc(p, save);
    const checkSave = button('wfa.checkSave');
    await ready(p, visible(checkSave), 'first save is uncertain');
    check('editing available after reply loss', await evaluate(p, `${editor}.matches(':enabled')`), true);
    await fill(p, '#wf-name', 'Later edits');
    pages = [{ status: 503 }];
    await clickSrc(p, checkSave);
    await ready(p, text('wfa.writesPaused'), 'checked receipt triggered refresh failure');
    check('only original save lookup', ledger.slice(from).filter(r=>r.path.endsWith('/operations'))
      .map(r=>new URLSearchParams(r.search).get('operation_key')), [operation.operation_key]);
    await ready(p, visible(button('wfa.retry')), 'invalidation failure visible');
    check('editor retained but saving paused', await evaluate(p, `[${editor}.value,(${save}).disabled]`), ['Later edits', true]);
    pages = [page([])];
    await clickSrc(p, button('wfa.retry'));
    await ready(p, `(${save})?.disabled===false`, 'fresh read restores save');
    check('unsaved edit kept', await evaluate(p, `${editor}.value`), 'Later edits');
    check('one save total', writes(from).map(r => r.path.split('/').at(-1)), ['save']);
    await closePage(p);
    endCase();
    return;
  }
  if (selected === 'List-save') {
    for (const mode of ['exact', 'newer', 'missing', 'error', 'early']) {
      beginCase('List-save-' + mode, 'confirmed save landing by identity');
      reset();
      const from = ledger.length;
      const p = await open(route(a) + '/edit');
      await ready(p, visible(editor), 'editing first workflow');
      await fill(p, '#wf-name', 'Confirmed');
      let saved, newer;
      onWrite = (command, send) => {
        saved = custom(org, 'a', command.document.name, 3, command.document);
        newer = custom(org, 'a', 'Later revision', 4);
        const decoy = custom(org, '1', saved.name);
        if (mode === 'exact') details.set(saved.definition_id, detail(saved, command.document));
        details.set(newer.definition_id, detail(newer));
        pages = [page(mode === 'early' ? [newer] : [decoy], b.identity), { ...page([], d.identity), hold: true },
          mode === 'early' || mode === 'error' ? { status: 503 } : page(mode === 'newer' ? [newer] : [])];
        send(receipt(command, saved));
      };
      await clickSrc(p, save);
      await pending(() => saved, 'confirmed one PUT');
      if (mode === 'exact') {
        await target(p, route(saved));
        await ready(p, `document.body.textContent.includes(${quote(tr('en', 'wfa.savedFlash', { name: 'Confirmed' }))})`, 'confirmed name');
      } else {
        await pending(() => held.length, 'held lookup');
        await target(p, route(a) + '/edit');
        pages[1].hold = false;
        release();
        if (mode === 'newer') {
          await target(p, route(newer));
          await ready(p, text('wfa.savedNewer'), 'newer-version notice');
        } else {
          await target(p, root);
          await ready(p, text('wfa.savedUnlisted'), 'unlisted notice');
        }
      }
      check('one save only', writes(from).map(r => r.path.split('/').at(-1)), ['save']);
      await closePage(p);
      endCase();
    }
    return;
  }
  const dialog = id => button(id, 'en', '[role=dialog]');
  const closeDialog = async (p, id = 'wfa.retire.close', locale = 'en') => {
    await clickSrc(p, button(id, locale, '[role=dialog]'));
    await ready(p, "!document.querySelector('[role=dialog]')", 'closed');
  };
  const confirm = dialog('wfa.retire.confirm');
  const remove = async (p, row, action = confirm) => {
    await clickSrc(p, erase(row));
    await ready(p, visible(action), 'delete confirmed target');
    await clickSrc(p, action);
  };
  if (selected === 'List-actions') {
    beginCase(selected, 'row and nested targets before and after exhaustion');
    reset();
    const from = ledger.length;
    const draft = { ...coding, identity: 'release/happyranch/draft-review', name: 'Withdrawn', version: 1, definition_id: 'withdrawn' };
    for (const hold of [true, false]) {
      pages = normal();
      pages[0].workflows.push(draft);
      pages[1].hold = hold;
      const p = await open();
      await shown(p, a);
      if (!hold) await loaded(p);
      check('withdrawn omitted, Coding view/remove only', await evaluate(p, `[!!${link(draft)},!!(${edit(coding)}),!!(${erase(coding)})]`), [false, false, true]);
      for (const row of [a, coding]) {
        await clickSrc(p, erase(row));
        await ready(p, visible(row === a ? confirm : dialog('wfa.retire.remove')), 'correct dialog');
        await closeDialog(p, 'wfa.cancel');
        await target(p, root);
      }
      for (const [src, dest] of [[`(${link(a)}).closest('li')`, route(a)], [edit(a), route(a) + '/edit'],
        [`document.querySelector('a[href$="/tasks/TASK-701"]')`, `/orgs/${org}/tasks/TASK-701`]]) {
        await clickSrc(p, src);
        await target(p, dest);
        release();
        await nav(p, root);
        await shown(p, a);
        if (!hold) await loaded(p);
      }
      release();
      await closePage(p);
    }
    const id = hex32('pending'), revision = hex32('revision'), document = documentFor('Local draft');
    const draftEntry = { draft: { revision, base: 0, highWater: '0000000000000002', document },
      pending: { action: 'save', key: hex32('save'), owner: hex32('tab'), target: null, revision, base: 0,
        digest: sha('request'), source: sha(canonical(document)) } };
    const record = { format: 1, org, principal: 'founder', aliases: {}, entries: { [id]: draftEntry } };
    const p = await open(root, 'en', 1440, `localStorage.setItem(${key},${quote(JSON.stringify({ journal: record, digest: sha(canonical(record)) }))})`);
    await shown(p, a);
    await clickSrc(p, erase(a));
    await ready(p, text('wfa.retire.locked'), 'first save veto without local draft for A');
    await closeDialog(p);
    await clickSrc(p, `document.querySelector('a[href$="/new/${id}"]')`);
    await target(p, root + '/new/' + id);
    await ready(p, visible(button('wfa.checkSave')), 'original draft status only');
    check('zero mutations', writes(from), []);
    await closePage(p);
    endCase();
    return;
  }
  const flash = row => `document.body.textContent.includes(${quote(tr('en','wfa.retire.flash',{ name: row.name }))})`;
  const checkStatus = async (q, status) => {
    await ready(q, `(() => {
      const el=(${status}), r=el.getBoundingClientRect();
      return !el.disabled && el.contains(document.elementFromPoint(r.left+r.width/2,r.top+r.height/2));
    })()`, 'status action hit-testable');
    await clickSrc(q, status);
  };
  const press = async (p, key, windowsVirtualKeyCode) => {
    for (const type of ['keyDown', 'keyUp']) await cdp.send('Input.dispatchKeyEvent', {
      type, key, code: key, windowsVirtualKeyCode, ...(type === 'keyDown' && key === 'Enter' ? { text: '\r' } : {}),
    }, p.sessionId);
  };
  const editorLocks = p => evaluate(p, `navigator.locks.query().then(({held})=>held
    .filter(l=>l.name.startsWith('workflow-editor:')).map(l=>[l.name,l.mode]).sort())`);

  async function closeNotice(reason, preview, locale, width, paused = false) {
    beginCase(`${selected}-${paused ? 'paused-' : ''}${reason}-${preview ? 'preview' : 'complete'}-${locale}-${width}`, 'Close replaces even an unfinished first list');
    reset();
    const start = ledger.length;
    pages[1].hold = preview;
    const tab = await open(root, locale, width);
    await shown(tab, a);
    if (preview) await pending(() => held.length === 1, 'cold continuation held');
    else await loaded(tab, locale);
    check('original A2 preview or complete chain', await order(tab), (preview ? [a, b, coding] : [a, b, coding, e]).map(w => w.definition_id));
    const obsolete = held.shift();
    const replacement = custom(org, 'a', 'Changed A', 3);
    const heads = reason === 'changed' ? [replacement, b, coding] : [b, coding];
    const retired = reason === 'retired';
    pages = [page(heads, b.identity), { ...page([], d.identity), hold: true }, page([e])];
    if (retired) {
      onWrite = (command, send, drop, refuse) => refuse('retired');
      await remove(tab, a, button('wfa.retire.confirm', locale, '[role=dialog]'));
      await ready(tab, text('wfa.retire.retired', locale), 'typed 409 retired');
      check('refused claim released', (await journal(tab)).entries[a.identity]?.pending ?? null, null);
    } else {
      details.delete(a.definition_id);
      await clickSrc(tab, erase(a));
      await ready(tab, text('wfa.retire.unavailable', locale), '404 on A2');
    }
    const mark = ledger.length;
    if (paused) await setOffline(tab, true);
    await closeDialog(tab, 'wfa.retire.close', locale);
    if (paused) {
      await checkPaused(tab, locale, mark, 'Close');
      if (obsolete) {
        obsolete();
        await checkPaused(tab, locale, mark, 'after obsolete tail');
      }
      check('no false retirement before reconnect', (await journal(tab))?.confirmedRetirements ?? [], []);
      check('dismissal releases locks offline', await editorLocks(tab), []);
      await setOffline(tab, false);
    }
    await pending(() => held.length === 1, 'new tail held after replacement starts', 1000);
    if (held.length) await shown(tab, heads[0]);
    check((paused ? 'Reconnect' : 'Close') + ' immediately requests page one and its continuation', cursors(mark), [null, b.identity]);
    check('only current preview, no early New', [await order(tab), await noGrant(tab, locale)], [heads.map(w => w.definition_id), true]);
    const restarted = held.length === 1;
    check('current tail held separately', restarted, true);
    release();
    if (restarted) await loaded(tab, locale);
    if (!paused) obsolete?.();
    await loaded(tab, locale);
    await sleep(200);
    cursorOrder(mark);
    check('fresh IDs after late old tail', await order(tab), [...heads, e].map(w => w.definition_id));
    check('no stale controls, current actions usable', await evaluate(tab, `[!!(${edit(a)}), !!(${erase(a)}),
      !!(${edit(heads[0])}), (${erase(heads[0])})?.disabled, !!(${edit(coding)}), (${erase(coding)})?.disabled]`),
      [false, false, true, false, false, false]);
    const success = tr(locale, 'wfa.retire.flash', { name: a.name });
    check('no success, pending or open dialog', await evaluate(tab,
      `!document.body.innerText.includes(${quote(success)}) && !${text('wfa.retire.pendingTag', locale)} && !document.querySelector('[role=dialog]')`), true);
    check('one uncached detail, no Check or history', ledger.slice(start).filter(r => r.method === 'GET' && r.path.includes('/sequential/') && !r.path.endsWith('/' + list))
      .map(r => r.path.split('/').at(-1)), [a.definition_id]);
    check('at most one A2 send', writes(start).map(r => [r.method, r.body.identity, r.body.base_version, r.body.definition_digest]),
      retired ? [['PUT', a.identity, a.version, a.definition_digest]] : []);
    check('no lock remains', await editorLocks(tab), []);
    await closePage(tab);
    endCase();
  }

  // Hold A's original PUT across page-two failure. The journal can be
  // inspected before the sender knows whether the request succeeded.
  async function retirementOrder(ordering, locale, width, paused = false) {
    beginCase(`${selected}-${paused ? 'paused-' : ''}${ordering}-${locale}-${width}`, 'verified refusal and original receipt ordering');
    reset();
    const start = ledger.length;
    const recovery = selected === 'List-recovery';
    const first = ordering.startsWith('first-');
    const duplicate = recovery && !first;
    const retryCheck = ordering.startsWith('retry-');
    const noSend = first && !['first-before-B', 'first-sending-B'].includes(ordering);
    const pair = [null, b.identity];
    const expectedReads = first ? [...pair, ...pair, ...pair] : duplicate || retryCheck ? [...pair, ...pair] : [...pair];
    const refused = recovery ? b : a;
    const draft = { revision: hex32('local'), base: refused.version, highWater: '0000000000000002', document: documentFor('Keep this draft') };
    const aliases = { [hex32('create')]: refused.identity };
    const record = { format: 1, org, principal: 'founder', aliases, entries: { [refused.identity]: { draft } } };
    pages[1] = { status: 503, hold: true };
    const tab = await open(root, locale, width, `localStorage.setItem(${key},${quote(JSON.stringify({ journal: record, digest: sha(canonical(record)) }))})`);
    await shown(tab, a);
    await pending(() => held.length === 1, 'page two outstanding');
    check('preview', await order(tab), [a, b, coding].map(w => w.definition_id));
    const replies = new Map();
    onWrite = (command, send, drop, stale) => replies.set(command.identity, { command, send, stale });
    const confirmButton = button('wfa.retire.confirm', locale, '[role=dialog]');
    const sending = button('wfa.retire.sending', locale, '[role=dialog]');
    const locks = () => editorLocks(tab);
    const expectedLocks = [refused.identity, hex32('create')].sort().map(id => [`workflow-editor:1:founder:${org}:${id}`, 'exclusive']);
    const sendDelete = async row => {
      await remove(tab, row, confirmButton);
      await pending(() => replies.has(row.identity), 'original PUT outstanding');
      const claim = (await journal(tab)).entries[row.identity].pending;
      await ready(tab, `!(${edit(row)}) && ${text('wfa.retire.pendingTag', locale)}`, 'pending blocks Edit');
      check('fresh target read', ledger.slice(start).filter(r => r.path.endsWith('/' + row.definition_id)).length, 1);
      check('verified target and command', [claim.definition, claim.command.base_version, claim.command.definition_digest, claim.digest],
        [row.definition_id, row.version, row.definition_digest, sha(canonical(replies.get(row.identity).command))]);
      return claim;
    };
    const original = await sendDelete(a);
    const fallback = 'section[aria-labelledby=wf-unlisted-retires] button';
    const status = button('wfa.retire.check', locale, '[role=dialog]');
    const notice = tr(locale, 'wfa.retire.flash', { name: a.name });
    const notices = `[...document.querySelectorAll('main [role=status]')].filter(el=>el.checkVisibility() && el.innerText.trim()===${quote(notice)})`;
    const failTail = async () => {
      release();
      await ready(tab, text('wfa.listError', locale), 'tail failed');
      check('failure clears rows and grant', [await order(tab), await noGrant(tab, locale)], [[], true]);
    };
    const sender = ordering === 'row' || ordering === 'sender-stale-first';
    if (!sender) {
      await failTail();
      await ready(tab, visible(`document.querySelector('${fallback}')`), 'journal Check status');
      check('evicted with one journal action', await evaluate(tab,
        `[${links}.length, !!document.querySelector('[role=dialog]'), document.querySelectorAll('${fallback}').length]`), [0, false, 1]);
      check('eviction releases sender locks', await locks(), []);
    }
    if (retryCheck || first) {
      if (first) pages = [page([b, coding], b.identity), page([e])];
      await clickSrc(tab, button('wfa.retry', locale));
      if (first) await loaded(tab, locale);
      else {
        await pending(() => held.length === 1, 'second tail held');
        await shown(tab, a);
        check('only pending row action and no Edit', await evaluate(tab,
          `[!!(${erase(a)}), !!(${edit(a)}), !!document.querySelector('${fallback}'), ${text('wfa.retire.pendingTag', locale)}]`), [true, false, false, true]);
      }
      check('retry keeps exact A claim', (await journal(tab)).entries[a.identity].pending, original);
    }
    if (retryCheck || ordering === 'panel' || duplicate) {
      await clickSrc(tab, retryCheck ? erase(a) : `document.querySelector('${fallback}')`);
      await ready(tab, visible(status), 'open Check for A');
      check('Check takes no locks or lookup', [await locks(), ledger.slice(start).filter(r => r.path.endsWith('/operations')).length], [[], 0]);
      if (ordering === 'retry-tail-first') {
        await failTail();
        check('Check still open after row loss', await evaluate(tab, visible(status)), true);
      }
    }
    if (first) {
      check('retry finished before first receipt', [cursors(start), await order(tab), await evaluate(tab, `${notices}.length`)],
        [[null, b.identity, null, b.identity], [b, coding, e].map(w => w.definition_id), 0]);
      const beforeB = ordering === 'first-before-B' || ordering.startsWith('first-control-');
      const scenario = ordering.replace(/^first-(control-)?/, '');
      const unavailable = scenario === 'unavailable';
      const lost = ['changed', 'revoked', 'denied', 'visit', 'org'].includes(scenario);
      const opening = (lost && !paused) || ['gap', 'return', 'pin', 'action', 'alias', 'revision'].includes(scenario);
      const readError = unavailable || scenario === 'pin' || scenario === 'action';
      const close = button('wfa.retire.close', locale, '[role=dialog]');
      const cancel = button('wfa.cancel', locale, '[role=dialog]');
      const rememberDialog = async () => {
        check('B result opens a dialog', await waitTrue(tab, "!!document.querySelector('[role=dialog]')", 'B dialog', 500), true);
        await evaluate(tab, "window.dialogB=document.querySelector('[role=dialog]'); true");
      };
      let newer, deliver;
      const beginB = async () => {
        if (!noSend) {
          newer = await sendDelete(b);
          await ready(tab, visible(sending), 'B sending');
        } else {
          if (opening) details.set(b.definition_id, send => { deliver = send; });
          if (unavailable) details.set(b.definition_id, (send, fail) => fail());
          if (scenario === 'confirm-B') await clickSrc(tab, erase(b));
          else {
            await evaluate(tab, `(${edit(b)}).focus()`);
            await press(tab, 'Tab', 9);
            await ready(tab, `document.activeElement===(${erase(b)})`, 'Tab reaches B Delete');
            await press(tab, 'Enter', 13);
          }
          if (opening) {
            await pending(() => !!deliver, 'B direct detail held');
            check('B busy awaiting detail', await evaluate(tab, `(${erase(b)}).disabled`), true);
          } else {
            await ready(tab, unavailable ? text('wfa.retire.unavailable', locale) : visible(confirmButton), 'B result');
            if (!unavailable) check('unsaved draft warning', await evaluate(tab, text('wfa.retire.unsaved', locale)), true);
          }
        }
        if (!opening) await rememberDialog();
        check('B identity and alias lock state', await locks(), unavailable ? [] : expectedLocks);
      };
      const finishRead = async () => {
        const result = scenario === 'pin' ? { ...b, definition_digest: sha('other') }
          : scenario === 'action' ? { ...b, actions: ['view'] } : b;
        deliver(detail(result));
        await ready(tab, `performance.getEntriesByType('resource').some(r=>r.name.endsWith('/${b.definition_id}'))`, 'B detail delivered');
      };
      if (!beforeB) await beginB();
      const current = scenario === 'changed' ? custom(org, 'b', 'Replacement', 2)
        : scenario === 'revoked' ? { ...b, actions: ['view'] } : b;
      if (scenario === 'denied') {
        pages = [{ status: 403 }];
        expectedReads.pop();
      } else pages[0] = page([current, coding], b.identity);
      pages[0].hold = true;
      const reply = replies.get(a.identity);
      const sameDialog = `window.dialogB?.isConnected && window.dialogB.contains(${readError ? close : noSend ? confirmButton : sending})`;
      const verifyB = async when => {
        check('same B dialog ' + when, await evaluate(tab, sameDialog), true);
        check('B locks ' + when, await locks(), readError ? [] : expectedLocks);
        check('same B claim ' + when, (await journal(tab)).entries[b.identity].pending ?? null, newer ?? null);
      };
      if (paused) {
        // Queue real settlement without modifying the journal or sending offline.
        await evaluate(tab, `void navigator.locks.request(${key},()=>new Promise(resolve=>{window.releaseJournal=resolve})); true`);
        await ready(tab, '!!window.releaseJournal', 'journal lock occupied');
      }
      const mark = ledger.length;
      reply.send(receipt(reply.command, a));
      if (paused) {
        await ready(tab, `navigator.locks.query().then(({pending})=>pending.some(l=>l.name===${key}))`, 'A receipt queued for settlement');
        await setOffline(tab, true);
        await evaluate(tab, 'window.releaseJournal(); true');
        await ready(tab, `${notices}.length === 1`, 'one A notice before reconnect');
        await checkPaused(tab, locale, mark, 'first receipt');
        await verifyB('while paused');
        check('B cannot confirm while paused', await evaluate(tab, `(${confirmButton})?.disabled`), true);
        const settled = await journal(tab);
        check('only A settled with B draft and alias intact', [settled.confirmedRetirements, settled.entries[a.identity] ?? null,
          canonical(settled.entries[b.identity]), settled.aliases], [[a.definition_id], null, canonical({ draft }), aliases]);
        await setOffline(tab, false);
      }
      await pending(() => held.length === 1, 'first receipt restarts page one');
      await ready(tab, `${notices}.length === 1 && !${links}.length`, 'one A notice during refresh gap');
      check('no borrowed grant', await noGrant(tab, locale), true);
      if (!beforeB) {
        if (opening) {
          check('opening retains both locks in gap', await locks(), expectedLocks);
          check('no early dialog', await evaluate(tab, "!document.querySelector('[role=dialog]')"), true);
          if (scenario === 'gap') {
            await finishRead();
            await rememberDialog();
            await verifyB('on detail in gap');
          }
        } else await verifyB('during refresh');
        if (scenario === 'gap' || (!opening && noSend && !readError)) {
          check('no stale confirmation action', await evaluate(tab, `(${confirmButton})?.disabled`), true);
        }
      }
      pages[0].hold = false;
      release();
      if (scenario === 'denied') {
        await ready(tab, text('wfa.listError', locale), 'list denied');
        check('no rows or grant', [await order(tab), await noGrant(tab, locale)], [[], true]);
      } else {
        await loaded(tab, locale);
        check('A alone removed after refresh', [await order(tab), (await journal(tab)).entries[a.identity] ?? null, await evaluate(tab, `${notices}.length`)],
          [[current, coding, e].map(w => w.definition_id), null, 1]);
      }
      if (beforeB) await beginB();
      if (lost) {
        if (scenario === 'visit') {
          await evaluate(tab, "history.pushState({key:'next'}, '', location.href); window.dispatchEvent(new PopStateEvent('popstate'))");
          await ready(tab, `!(${erase(b)}).disabled`, 'new visit owns B');
        } else if (scenario === 'org') {
          const other = custom('workflow-other', '1', 'Other org');
          pages = [page([other])];
          await nav(tab, '/orgs/workflow-other/workflows');
          await shown(tab, other);
          expectedReads.push(null);
        }
        const focus = button('workflows.refresh', locale);
        await evaluate(tab, `(${focus}).focus()`);
        check('lost target releases locks', await locks(), []);
        if (opening) await finishRead();
        await sleep(250);
        check('no inherited dialog or stolen focus', await evaluate(tab,
          `!document.querySelector('[role=dialog]') && document.activeElement===(${focus})`), true);
      } else {
        if (opening && scenario !== 'gap') {
          check('B stays busy and locked on return', [await evaluate(tab, `(${erase(b)}).disabled`), await locks()], [true, expectedLocks]);
          await finishRead();
          await rememberDialog();
        }
        await verifyB('after refresh');
        if (!noSend) check('still no Edit for B', await evaluate(tab, `!(${edit(b)})`), true);
      }
      if (readError) {
        const usable = await evaluate(tab, `${text('wfa.retire.unavailable', locale)} && !!(${close}) && !(${confirmButton})`);
        check('unavailable stays until Close', usable, true);
        if (usable) await closeDialog(tab, 'wfa.retire.close', locale);
        expectedReads.push(...pair);
        await loaded(tab, locale);
        check('dismissed and refreshed B', await order(tab), [b, coding, e].map(w => w.definition_id));
      } else if (noSend && !lost) {
        const present = await evaluate(tab, visible(cancel));
        check('one enabled matching confirmation with draft warning', await evaluate(tab, `document.querySelectorAll('[role=dialog]').length===1
          && (${confirmButton})?.disabled===false && ${text('wfa.retire.unsaved', locale)}
          && document.querySelector('[role=dialog]').innerText.includes(${quote(tr(locale, 'wfa.retire.title', { name: b.name }))})`), true);
        if (scenario === 'alias' || scenario === 'revision') {
          const changed = await journal(tab);
          if (scenario === 'alias') aliases[hex32('newAlias')] = b.identity;
          else draft.revision = hex32('newRevision');
          changed.aliases = aliases;
          changed.entries[b.identity].draft = draft;
          await evaluate(tab, `localStorage.setItem(${key},${quote(JSON.stringify({ journal: changed, digest: sha(canonical(changed)) }))})`);
          if (present) {
            await clickSrc(tab, confirmButton);
            await ready(tab, text('wfa.retire.changed', locale), 'coverage change refuses before send');
            await closeDialog(tab, 'wfa.retire.close', locale);
          }
          check('preserve changed journal', canonical(await journal(tab)), canonical(changed));
        } else {
          if (present) {
            await ready(tab, `document.activeElement===(${cancel})`, 'focus inside confirmation on Cancel');
            if (scenario === 'confirm-B') await clickSrc(tab, cancel);
            else if (scenario === 'escape') await press(tab, 'Escape', 27);
            else await press(tab, 'Enter', 13);
          }
          check('dismisses B', present && await waitTrue(tab, "!document.querySelector('[role=dialog]')", 'dismissal', 1500), true);
          await sleep(200);
          check('focus returns to current enabled B Delete', await evaluate(tab,
            `document.activeElement===(${erase(b)}) && !document.activeElement.disabled && document.activeElement.checkVisibility()`), true);
          await press(tab, 'Tab', 9);
          check('next Tab reaches Coding', await evaluate(tab, `document.activeElement===(${link(coding)})`), true);
        }
      }
    }
    if (duplicate) {
      const reply = replies.get(a.identity);
      operation = receipt(reply.command, a);
      pages = [page([b, coding], b.identity), page([e])];
      await checkStatus(tab, status);
      await ready(tab, `${notices}.length === 1`, 'one original confirmation');
      await loaded(tab, locale);
      check('one complete refresh', [cursors(start), await order(tab)],
        [[null, b.identity, null, b.identity], [b, coding, e].map(w => w.definition_id)]);
      check('A released', (await journal(tab)).entries[a.identity]?.pending ?? null, null);
      const during = ordering === 'during-B';
      const newer = during && await sendDelete(b);
      if (during) await ready(tab, visible(sending), 'B sending');
      await evaluate(tab, `window.noticeA=${notices}[0]; window.dialogB=document.querySelector('[role=dialog]'); true`);
      // Delay any unexpected list restart so even a temporary unmount is observable.
      const before = ledger.length;
      pages[0].hold = true;
      reply.send(operation);
      await ready(tab, "performance.getEntriesByType('resource').some(r=>r.name.endsWith('/retire'))", 'A PUT response received');
      await sleep(350);
      check('duplicate does not restart the list', [listReads(before).length, held.length], [0, 0]);
      if (during) {
        check('same B dialog still sending', await evaluate(tab,
          `window.dialogB?.isConnected && window.dialogB.contains(${sending})`), true);
        check('B exact claim intact', (await journal(tab)).entries[b.identity].pending, newer);
      }
      pages[0].hold = false;
      release();
      await loaded(tab, locale);
      check('no duplicate notice', await evaluate(tab, `${notices}.length===1 && window.noticeA===${notices}[0]`), true);
      if (!during) await sendDelete(b);
    }

    const claim = (await journal(tab)).entries[refused.identity].pending;
    if (!noSend) {
      check('bound draft', claim.discards, draft.revision);
      replies.get(refused.identity).stale();
      await ready(tab, `!JSON.parse(localStorage.getItem(${key})).journal.entries[${quote(refused.identity)}]?.pending`, 'verified release');
      if (ordering.endsWith('stale-first')) {
        await ready(tab, text('wfa.retire.stale', locale), 'refusal shown before eviction');
        await failTail();
      }
    }
    // Let the journal reread settle after release. The new no-send cases
    // already observe the final transition and never release a B claim.
    if (!noSend || ordering === 'first-confirm-B') await sleep(500);
    const settled = await journal(tab);
    check('draft and alias preserved', [canonical(settled.entries[refused.identity]), settled.aliases], [canonical({ draft }), aliases]);
    check('only verified retirements', settled.confirmedRetirements ?? [], recovery ? [a.definition_id] : []);
    const message = tr(locale, 'wfa.retire.flash', { name: refused.name });
    check('no stale pending action or false success', await evaluate(tab,
      `!${text('wfa.retire.pendingTag', locale)} && !(${status}) && !document.querySelector('${fallback}') && !document.body.innerText.includes(${quote(message)})`), true);
    if (!noSend) {
      check('locks until refusal dismissal', await locks(), sender || recovery ? expectedLocks : []);
      const back = `document.querySelector('[role=dialog] a[href="${root}"]')`;
      const usable = await evaluate(tab, `(() => {
        const alert=document.querySelector('[role=dialog] [role=alert]'), el=${back};
        if (!alert?.checkVisibility() || !alert.innerText.includes(${quote(tr(locale, 'wfa.retire.stale'))})
          || !alert.innerText.includes('base_version_stale') || el?.innerText.trim()!==${quote(tr(locale, 'wfa.backToList'))}) return false;
        const r=el.getBoundingClientRect();
        return el.contains(document.elementFromPoint(r.left+r.width/2,r.top+r.height/2));
      })()`);
      check('persistent localized refusal and usable Back', usable, true);
      if (usable) await clickSrc(tab, back);
      check('Back dismissed refusal on the list', usable && await waitTrue(tab,
        `location.pathname===${quote(root)} && !document.querySelector('[role=dialog]')`, 'Back'), true);
    }
    check('locks released on dismissal', await locks(), []);
    check('exact detail reads', ledger.slice(start).filter(r => r.path.includes('/' + list + '/')).map(r => [r.method, r.path.split('/').at(-1)]),
      (recovery ? [a, b] : [a]).map(w => ['GET', w.definition_id]));
    check('one PUT per identity', writes(start).map(r => [r.method, r.body.identity, r.body.operation_key]),
      (recovery && !noSend ? [a, b] : [a]).map(w => ['PUT', w.identity, w === a ? original.key : claim.key]));
    check('only requested original GET', ledger.slice(start).filter(r => r.path.endsWith('/operations'))
      .map(r => [r.method, new URLSearchParams(r.search).get('operation_key')]), duplicate ? [['GET', original.key]] : []);
    check('no history or settings reads', ledger.slice(start).filter(r => /\/(runs|tasks|jobs|settings)(\/|$)/.test(r.path)).length, 0);
    check('list reads remain settled', cursors(start), expectedReads);
    release();
    await closePage(tab);
    endCase();
  }
  if (selected === 'List-delete') {
    beginCase(selected, 'retire a verified head with a continuation outstanding');
    reset();
    const from = ledger.length;
    pages[1].hold = true;
    const p = await open();
    await shown(p, a);
    details.set(a.definition_id, detail({ ...a, version: 3 }));
    await clickSrc(p, erase(a));
    await ready(p, text('wfa.retire.unavailable'), 'stale version refused');
    check('no stale PUT', writes(from), []);
    await closeDialog(p);
    await pending(() => held.length === 2, 'Close starts a separate list read', 1000);
    await shown(p, a);
    check('unavailable Close supersedes the preview', cursors(from), [null, b.identity, null, b.identity]);
    const outstanding = held.length;
    check('both tails outstanding before a fresh Delete', outstanding, 2);
    details.set(a.definition_id, detail(a));
    onWrite = (command, send) => {
      pages = [page([b, coding], b.identity), { ...page([e]), hold: true }];
      send(receipt(command, a));
    };
    await remove(p, a);
    await ready(p, flash(a), 'confirmation notice');
    await pending(() => held.length === outstanding + 1, 'new read supersedes all outstanding tails');
    check('no cache grant after deletion', await noGrant(p), true);
    check('uncached detail for each open', ledger.slice(from).filter(r => r.path.endsWith('/' + a.definition_id)).length, 2);
    pages[1].hold = false;
    held.pop()();
    await loaded(p);
    release();
    await sleep(100);
    check('late reply cannot resurrect', await order(p), [b, coding, e].map(w => w.definition_id));
    pages = normal(); // simulate stale replica on refresh and new document
    await refreshList(p);
    await loaded(p);
    check('no resurrection on refresh', await evaluate(p, `!${link(a)}`), true);
    await closePage(p);
    const remount = await open(root, 'en', 1440, '');
    await loaded(remount);
    check('persisted removal', await evaluate(remount, `!${link(a)}`), true);
    check('one original PUT', writes(from).map(r => r.body.identity), [a.identity]);
    await closePage(remount);
    endCase();

    for (const view of ['en', 'zh-CN', 'away', 'other-org', 'reopened']) {
      beginCase(`List-delete-tail-${view}`, 'direct receipt after page two evicts the sending row');
      reset();
      const start = ledger.length;
      const locale = view === 'zh-CN' ? view : 'en';
      const stayed = locales.includes(view);
      pages[1] = { status: 503, hold: true };
      const tab = await open(root, locale, locale === 'en' ? 1440 : 390);
      await shown(tab, a);
      await pending(() => held.length === 1, 'page two outstanding');
      check('initial preview', await order(tab), [a, b, coding].map(w => w.definition_id));
      let reply;
      onWrite = (command, send) => { reply = () => send(receipt(command, a)); };
      await remove(tab, a, button('wfa.retire.confirm', locale, '[role=dialog]'));
      await pending(() => !!reply, 'original PUT outstanding');
      check('one uncached target read', ledger.slice(start).filter(r => r.path.endsWith('/' + a.definition_id)).length, 1);
      const claim = (await journal(tab)).entries[a.identity].pending;
      check('verified A2 target', [claim.definition, claim.command.base_version, claim.command.definition_digest],
        [a.definition_id, a.version, a.definition_digest]);
      release();
      await ready(tab, text('wfa.listError', locale), '503 before receipt');
      const fallback = 'section[aria-labelledby=wf-unlisted-retires]';
      await ready(tab, visible(button('wfa.retire.check', locale, fallback)), 'journal Check status');
      check('row and dialog evicted, one journal action', await evaluate(tab,
        `[${links}.length, !!document.querySelector('[role=dialog]'), document.querySelectorAll('${fallback} button').length]`), [0, false, 1]);
      check('no grant on failure', await noGrant(tab, locale), true);

      let destination = root;
      if (!stayed) {
        if (view === 'other-org') {
          destination = '/orgs/workflow-other/workflows';
          const foreign = custom('workflow-other', '1', 'Other org');
          pages = [page([foreign])];
          await nav(tab, destination);
          await shown(tab, foreign);
        } else {
          destination = `/orgs/${org}/tasks`;
          await nav(tab, destination);
          await ready(tab, `location.pathname===${quote(destination)} && !document.querySelector('${fallback}')`, 'left list for Tasks');
          if (view === 'reopened') {
            destination = root;
            pages = [page([b, coding])];
            await nav(tab, root);
            await loaded(tab);
            await ready(tab, visible(button('wfa.retire.check', locale, fallback)), 'new list sees pending Delete');
          }
        }
      }
      const message = tr(locale, 'wfa.retire.flash', { name: a.name });
      const notices = `[...document.querySelectorAll('main [role=status]')].filter(el=>el.checkVisibility() && el.innerText.trim()===${quote(message)}).length`;
      check('no confirmation before receipt', await evaluate(tab, notices), 0);
      if (destination === root) pages = [page([b, coding], b.identity), { ...page([e]), hold: true }];
      reply();
      await ready(tab, `JSON.parse(localStorage.getItem(${key})).journal.confirmedRetirements?.includes(${quote(a.definition_id)})`, 'direct receipt recorded');
      if (destination === root) {
        await pending(() => held.length === 1, 'fresh continuation held');
        await shown(tab, b);
        check('no early grant or resurrection', [await noGrant(tab, locale), await order(tab)], [true, [b.definition_id, coding.definition_id]]);
        release();
        await loaded(tab, locale);
        check('fresh list complete', await order(tab), [b, coding, e].map(w => w.definition_id));
        check('journal action gone', await evaluate(tab, `!document.querySelector('${fallback}')`), true);
      }
      await sleep(350);
      const settled = await journal(tab);
      check('confirmed A once, no pending', [settled.confirmedRetirements, settled.entries[a.identity]?.pending ?? null], [[a.definition_id], null]);
      check('one original PUT', writes(start).map(r => [r.method, r.path.endsWith('/retire'), r.body.operation_key]), [['PUT', true, claim.key]]);
      check('no automatic status lookup', ledger.slice(start).filter(r => r.path.endsWith('/operations')).length, 0);
      check('stay on chosen route', await evaluate(tab, 'location.pathname'), destination);
      check('one visible localized confirmation only on originating list', await evaluate(tab, notices), stayed ? 1 : 0);
      await closePage(tab);
      endCase();
    }
    await retirementOrder('row', 'en', 1440);
    for (const reason of ['gone', 'changed', 'retired']) {
      await closeNotice(reason, false, 'en', 1440);
      for (const locale of locales) {
        const width = locale === 'en' ? 1440 : 390;
        await closeNotice(reason, true, locale, width);
        for (const preview of [true, false]) await closeNotice(reason, preview, locale, width, true);
      }
    }
    for (const locale of locales) for (const width of [390, 1440]) await retirementOrder('panel', locale, width);
    for (const locale of locales) {
      const width = locale === 'en' ? 1440 : 390;
      await retirementOrder('retry-tail-first', locale, width);
      await retirementOrder('retry-stale-first', locale, width === 390 ? 1440 : 390);
      await retirementOrder('sender-stale-first', locale, width);
    }
    return;
  }
  if (selected === 'List-recovery') {
    for (const mode of ['found', 'absent', 'failure']) for (const path of ['refresh', 'reopen', 'sending']) {
      beginCase('List-recovery-' + mode + '-' + path, 'one recovery surface for lost Delete');
      reset();
      const from = ledger.length;
      if (path === 'sending') pages = [page([e], e.identity), { status: 503, hold: true }];
      const p = await open();
      if (path === 'sending') await shown(p, e);
      else await loaded(p);
      let original, loseReply;
      onWrite = (command, send, drop) => { original = receipt(command, e); loseReply = drop; };
      await remove(p, e);
      await pending(() => !!loseReply, 'Delete sent');
      const fallback = 'section[aria-labelledby=wf-unlisted-retires] button';
      if (path === 'sending') {
        // A tail error evicts the sending row and its dialog before the reply.
        release();
        await ready(p, text('wfa.listError'), 'sending row replaced');
        check('journal action during send', await evaluate(p, `document.querySelectorAll('${fallback}').length`), 1);
      }
      loseReply();
      if (path !== 'sending') {
        await ready(p, visible(dialog('wfa.retire.check')), 'uncertain after loss');
        await closeDialog(p);
        check('pending blocks edit', await evaluate(p, `!(${edit(e)})`), true);
      }
      pages = normal();
      pages[1].hold = true;
      if (mode === 'absent') pages[2] = page([]);
      if (mode === 'failure') pages[2] = { status: 503 };
      let q = p;
      if (path === 'reopen') {
        await closePage(p);
        q = await open(root, 'en', 1440, '');
      } else await refreshList(p);
      await pending(() => held.length === 1, 'second page held');
      await shown(q, a);
      check('no premature unlisted action', await evaluate(q, `!document.querySelector('${fallback}')`), true);
      release();
      if (mode === 'failure') await ready(q, text('wfa.listError'), 'tail failed');
      else await loaded(q);
      check('single row or journal action', await evaluate(q, `[!!(${erase(e)}),document.querySelectorAll('${fallback}').length]`),
        mode === 'found' ? [true, 0] : [false, 1]);
      check('replacement keeps pending and blocks Edit', await evaluate(q, `[!!(${edit(e)}),${text('wfa.retire.pendingTag')}]`), [false, true]);
      check('retains original without resend', [(await journal(q)).entries[e.identity].pending.key, writes(from).length],
        [original.operation_key, 1]);
      await clickSrc(q, mode === 'found' ? erase(e) : `document.querySelector('${fallback}')`);
      const status = dialog('wfa.retire.check');
      await ready(q, visible(status), 'original only');
      for (const [value, message] of [[null, 'wfa.checkAbsent'], [{ ...original, request_digest: '0'.repeat(64) }, 'wfa.retire.checkError']]) {
        operation = value;
        await checkStatus(q, status);
        await ready(q, text(message), message);
        check('miss or mismatch stays locked', (await journal(q)).entries[e.identity].pending.key, original.operation_key);
      }
      operation = original;
      pages = [page([a, b, coding])];
      await checkStatus(q, status);
      await ready(q, flash(e), 'matching receipt settles');
      check('settled removal', (await journal(q)).confirmedRetirements.includes(e.definition_id), true);
      check('settled once and no pending claim', [(await journal(q)).confirmedRetirements.filter(id => id === e.definition_id).length,
        (await journal(q)).entries[e.identity]?.pending ?? null], [1, null]);
      check('checks original only', ledger.slice(from).filter(r=>r.path.endsWith('/operations')).map(r=>new URLSearchParams(r.search).get('operation_key')), Array(3).fill(original.operation_key));
      check('no resend', writes(from).length, 1);
      await closePage(q);
      endCase();
    }
    await retirementOrder('before-B', 'en', 1440);
    for (const locale of locales) for (const width of [390, 1440]) await retirementOrder('during-B', locale, width);
    await retirementOrder('first-before-B', 'en', 1440);
    await retirementOrder('first-escape', 'en', 1440, true);
    await retirementOrder('first-cancel', 'zh-CN', 390, true);
    for (const scenario of ['changed', 'revoked', 'denied']) await retirementOrder('first-' + scenario, 'en', 1440, true);
    for (const scenario of ['control-return', 'control-unavailable', 'control-cancel', 'control-escape', 'pin', 'action',
      'alias', 'revision', 'changed', 'revoked', 'denied', 'visit', 'org']) {
      await retirementOrder('first-' + scenario, 'en', 1440);
    }
    for (const locale of locales) {
      for (const scenario of ['gap', 'return', 'unavailable', 'escape', 'cancel']) {
        await retirementOrder('first-' + scenario, locale, locale === 'en' ? 1440 : 390);
      }
      await retirementOrder('first-confirm-B', locale, locale === 'en' ? 1440 : 390);
      await retirementOrder('first-sending-B', locale, locale === 'en' ? 390 : 1440);
    }
    return;
  }
  if (selected === 'List-original') {
    for (const locale of locales) for (const width of [390, 1440]) {
      beginCase(`${selected}-${locale}-${width}`, 'operation conflict, peer claim and original-only lookup');
      const { p, claim } = await conflict('key', locale, width);
      const start = ledger.length;
      const refresh = button('workflows.refresh', locale, panel);
      const adopt = button('seqwf.setup.adopt', locale, panel);
      const lookup = button('seqwf.setup.check', locale, panel);
      await shot(p, 'refresh', locale, width);
      await clickSrc(p, refresh);
      await ready(p, `(${adopt})?.getAttribute('aria-disabled')==='false'`, 'operation conflict accepts equality');
      await shot(p, 'continue', locale, width);
      const next = setupClaim({ ...claim.command, definition: pin(b), operation_key: 'peer-after-conflict' });
      const peer = await openPage(base + '/__w4a_blank', { background: true });
      await evaluate(peer, `localStorage.setItem(${key}, ${quote(journalRecord(org, { claims: [next] }))})`);
      await closePage(peer);
      await clickSrc(p, adopt);
      await ready(p, visible(lookup), 'newer claim survives reconciliation');
      check('original retained', (await journal(p)).entries[b.identity].pending.key, next.key);
      check('one explicit settings read', ledger.slice(start).filter(r=>r.path.endsWith('/views/v2/settings')).map(r=>r.identity), [a.identity]);
      const remount = ledger.length;
      await closePage(p);
      const q = await open(root, locale, width, '');
      await loaded(q, locale);
      await ready(q, visible(lookup), 'imported original after reload');
      check('no original or settings prefetch', ledger.slice(remount).filter(r=>r.path.includes('/sequential/') && !r.path.endsWith('/'+list)), []);
      const switched = ledger.length;
      await evaluate(q, `(${lookup}).focus()`);
      await h.crossTabSwitch(q, locale === 'en' ? 'zh-CN' : 'en', { background: true });
      await h.crossTabSwitch(q, locale, { background: true });
      check('original control still focused', await evaluate(q, `document.activeElement === (${lookup})`), true);
      check('no language-triggered traffic', ledger.slice(switched), []);
      await clickSrc(q, lookup);
      await ready(q, text('seqwf.setup.lookupAbsent', locale), 'miss keeps lock');
      check('only original key', ledger.slice(remount).filter(r=>r.path.endsWith('/operations')).map(r=>new URLSearchParams(r.search).get('operation_key')), [next.key]);
      check('original remains uncertain', (await journal(q)).entries[b.identity].pending.key, next.key);
      check('no resend', writes(start), []);
      await closePage(q);
      endCase();
    }
    return;
  }
  if (selected === 'List-floor') {
    for (const mode of ['key', 'stale']) {
      beginCase(selected + '-' + mode, 'confirmed generation remains a floor across heads');
      reset();
      f.setCurrent(settings(a, 6), org, a.identity);
      const p = await open(route(a));
      const allow = button('wfa.runs.allow'), refresh = button('workflows.refresh', 'en', panel);
      const adopt = button('seqwf.setup.adopt', 'en', panel);
      await ready(p, visible(allow), 'initial setting');
      await clickSrc(p, allow);
      await ready(p, text('wfa.runs.allowedTitle'), 'committed generation 7');
      const next = custom(org, 'a', 'Revision', 3);
      details.set(next.definition_id, detail(next));
      f.setCurrent(settings(next, 3), org, next.identity);
      f.setMutation(mode);
      await nav(p, route(next));
      await ready(p, visible(allow), 'later head on stale replica');
      await clickSrc(p, allow);
      await ready(p, visible(button('seqwf.setup.adopt')), 'controlled second conflict');
      const start = ledger.length;
      await nav(p, root);
      await loaded(p);
      f.setCurrent(settings(next, 4), org, next.identity);
      await clickSrc(p, refresh);
      await ready(p, `(${adopt})?.getAttribute('aria-disabled')==='true' && Boolean(document.querySelector('${panel} [aria-busy=false]'))`, 'above rejected but below committed');
      f.setCurrent(settings(next, 7), org, next.identity);
      await clickSrc(p, refresh);
      await ready(p, `(${adopt})?.getAttribute('aria-disabled')==='false'`, 'reaches committed floor');
      await clickSrc(p, adopt);
      await ready(p, `!document.querySelector('${panel}')`, 'explicit Continue');
      check('no resend', writes(start), []);
      await closePage(p);
      endCase();
    }
    return;
  }
  throw new Error('Unknown list case ' + selected);
}
