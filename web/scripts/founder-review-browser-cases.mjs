// From web after locked setup. HR_PLAYWRIGHT_ROOT points to the installed
// Playwright index.js (as in screenshot-harness/capacity-states.mjs).
// node scripts/founder-review-browser-cases.mjs [--head SHA] [--out DIR]
// Use --width 390|1440, --locale en|zh-CN, --theme light|dark or --case NAME
// for focused checks. Only static fixture assets are served, on a private port.
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { mkdirSync, mkdtempSync, readFileSync, rmdirSync, writeFileSync } from 'node:fs';
import { createServer } from 'node:http';
import { tmpdir } from 'node:os';
import { extname, join, resolve } from 'node:path';
import { parseArgs } from 'node:util';
import { gzipSync } from 'node:zlib';
import { build } from 'vite';

const args = parseArgs({ options: Object.fromEntries(['head', 'out', 'width', 'locale', 'theme', 'case'].map(k => [k, { type: 'string' }])) }).values;
const git = (...params) => execFileSync('git', params, { encoding: 'utf8' }).trim();
if (args.head) {
  assert.equal(git('rev-parse', 'HEAD'), args.head);
  assert.equal(git('status', '--porcelain', '--', ':/'), '');
}
const playwright = await import(process.env.HR_PLAYWRIGHT_ROOT ?? 'playwright');
const { chromium } = playwright.default ?? playwright;
const sha = bytes => createHash('sha256').update(bytes).digest('hex');
const entry = 'scripts/fixtures/founder-review.html';
const { output } = await build({ logLevel: 'error', build: {
  rollupOptions: { input: resolve(entry) }, write: false, sourcemap: false,
} });
const assets = new Map(output.map(file => ['/' + file.fileName, file.code ?? file.source]));
for (const font of ['HankenGrotesk-wght', 'Newsreader-opsz-wght', 'JetBrainsMono-wght']) {
  const path = '/fonts/' + font + '.ttf';
  assets.set(path, readFileSync('public' + path));
}
const mime = { '.js': 'text/javascript', '.css': 'text/css', '.ttf': 'font/ttf', '.html': 'text/html' };
const requests = [];
const server = createServer((request, response) => {
  requests.push(request.url);
  if (request.method !== 'GET' || !assets.has(request.url)) return response.writeHead(404).end();
  response.writeHead(200, { 'Content-Type': mime[extname(request.url)] }).end(assets.get(request.url));
});
await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
const url = `http://127.0.0.1:${server.address().port}/${entry}`;
const recordings = { head: args.head ?? 'working tree', assets: Object.fromEntries([...assets].map(([k, v]) => [k, sha(v)])), checks: [], shots: {}, contrast: {} };
if (args.out) mkdirSync(args.out, { recursive: true });

const target = { org: 'cedar', source: 'TASK-840', run: 'weekly-digest' };
const pins = { ...target, wait: 'waiting-3', version: 3, cas: 7, subject: 'ordered-draft-3' };
const next = { ...pins, wait: 'waiting-4', version: 4, cas: 9, subject: 'ordered-draft-4' };
const forward = { token: 'p1', label: 'Approve', target: 'Build', outcome: 'forward' };
const correction = { token: 'p2', label: 'Request changes', target: 'Draft design', outcome: 'correction', preview: 'notReviewed' };
const complete = { token: 'p3', label: 'Publish later', outcome: 'complete' };
const operation = { identity: pins, choice: 'p1', note: '  09:00\n界 ', operation: 'original-selection' };
const input = (view, overrides) => ({ target, runLabel: 'RUN-72', view, ...overrides });

function variants(option, values) {
  if (!args[option]) return values;
  assert(values.includes(args[option]), option);
  return [args[option]];
}

async function run(browser, width, theme, locale) {
  const size = Number(width);
  const key = [locale, width, theme].join('-');
  const context = await browser.newContext({ locale, viewport: { width: size, height: size === 390 ? 844 : 900 }, reducedMotion: 'reduce' });
  const errors = [];
  context.on('weberror', e => errors.push(e.error().message));
  context.on('request', req => {
    if (req.method() !== 'GET' || !req.url().startsWith(new URL(url).origin + '/')) errors.push('unexpected request');
  });
  const page = await context.newPage();
  page.setDefaultTimeout(2500);
  await page.goto(url);
  await page.waitForFunction(() => window.fixture);
  await page.evaluate(value => { document.documentElement.dataset.theme = value; }, theme);
  const L = (en, zh) => locale === 'en' ? en : zh;
  const output = v => ({
    id: 'OUT-72-D' + v, task: 'TASK-84' + v, title: L('Weekly digest · Design', '每周摘要 · 设计稿'),
    producer: 'Draft design', slot: 'a', version: v, text: '  <a> 09:00\n界 & ' + v + '  ',
  });
  const first = {
    state: 'verified', identity: pins, round: 1, paused: false,
    title: L('Review design', '审核设计稿'), question: L('Is the delivery schedule clear enough to build?', '发送时间的显示是否足够清楚，可以开始开发吗？'),
    current: [output(3)], previous: null, choices: [forward, correction], action: { state: 'ready' },
  };
  const second = {
    ...first, identity: next, round: 2, current: [output(4)], previous: [output(3)],
    priorNote: L('Show the time zone beside 09:00.', '请在 09:00 旁标明时区。'),
  };
  const button = name => page.getByRole('button', { name });
  const note = page.getByRole('textbox');
  const approve = button(/^Approve/);
  const change = button(/^Request changes/);
  const cancelName = L('Cancel run', '取消运行');
  const cancel = button(cancelName);
  const dialog = page.getByRole('dialog');
  const text = () => page.locator('main').innerText();
  const render = async data => page.evaluate(value => window.fixture.render(value), data);
  const show = (view, overrides) => render(input(view, overrides));
  const reset = async (view = first) => {
    await render(null);
    await page.evaluate(() => { window.fixture.events.length = 0; window.scrollTo(0, 0); });
    await show(view);
  };
  const events = () => page.evaluate(() => window.fixture.events);
  const focus = locator => locator.evaluate(el => el === document.activeElement);
  const restoredFocus = async locator => (await page.waitForFunction(el => el === document.activeElement, await locator.elementHandle())).jsonValue();
  const press = key => page.keyboard.press(key);
  const targetFailures = [];
  const shot = async name => {
    const modal = await dialog.count() > 0;
    if (modal) await dialog.getByRole('button').last().click({ trial: true });
    const visible = await page.evaluate(async () => {
      await document.fonts.ready;
      const root = document.querySelector('[role=dialog]') ?? document.querySelector('main');
      await Promise.allSettled(root.getAnimations({ subtree: true }).map(animation => animation.finished));
      const controls = [...root.querySelectorAll('button,textarea,pre')];
      const metrics = {};
      for (const selector of ['section', 'h2', 'li', 'textarea', 'section button', 'button[aria-describedby]', 'cancel']) {
        const el = selector === 'cancel' ? [...root.querySelectorAll('section button')].at(-1) : root.querySelector(selector);
        if (!el) continue;
        const { x, y, width, height } = el.getBoundingClientRect();
        const style = getComputedStyle(el);
        metrics[selector] = { x, y, width, height, ...Object.fromEntries(
          'padding gap lineHeight color fontSize fontFamily fontWeight backgroundColor borderRadius'.split(' ').map(k => [k, style[k]])) };
      }
      const origin = [scrollX, scrollY];
      const fixtureLanguage = document.querySelector('main > div > button:first-child');
      const targets = [];
      const fits = controls.length > 0 && document.documentElement.scrollWidth <= innerWidth && controls.every(el => {
        el.scrollIntoView({ block: 'center', inline: 'center', behavior: 'instant' });
        const r = el.getBoundingClientRect();
        if (r.left < 0 || r.top < 0 || r.right > innerWidth + 1 || r.bottom > innerHeight + 1) return false;
        for (let parent = el.parentElement; parent; parent = parent.parentElement) {
          const box = parent.getBoundingClientRect();
          const style = getComputedStyle(parent);
          const left = box.left + parent.clientLeft, top = box.top + parent.clientTop;
          if (style.overflowX !== 'visible' && (r.left < left - 1 || r.right > left + parent.clientWidth + 1)) {
            throw Error(`${el.tagName} x ${r.left}..${r.right} clipped by ${parent.tagName} ${left}..${left + parent.clientWidth}`);
          }
          if (style.overflowY !== 'visible' && (r.top < top - 1 || r.bottom > top + parent.clientHeight + 1)) {
            throw Error(`${el.tagName} y ${r.top}..${r.bottom} clipped by ${parent.tagName} ${top}..${top + parent.clientHeight}`);
          }
          // A fixed portal is bounded by the viewport, not the scrolled body's box.
          if (parent === root && style.position === 'fixed') break;
        }
        const hit = (x, y) => el.contains(document.elementFromPoint(x, y));
        const cx = r.x + r.width / 2, cy = r.y + r.height / 2;
        if (el.matches('button') && el !== fixtureLanguage) {
          const overlaps = controls.some(other => {
            if (other === el) return false;
            const b = other.getBoundingClientRect();
            return b.left < r.right && b.right > r.left && b.top < r.bottom && b.bottom > r.top;
          });
          const reachable = el.disabled ? null : [r.left + 1, cx, r.right - 1].every(x => hit(x, cy)) &&
            [r.top + 1, r.bottom - 1].every(y => hit(cx, y));
          targets.push({ label: el.getAttribute('aria-label') ?? el.innerText, width: r.width, height: r.height,
            scrollX, scrollY, overlaps, reachable });
        } else if (r.height < 16) return false;
        return (el.disabled || hit(cx, cy)) && el.scrollWidth <= el.clientWidth + 1;
      });
      window.scrollTo(...origin);
      return { metrics, fits, targets, controls: controls.length };
    });
    assert(visible.fits, name + ' control bounds');
    for (const target of visible.targets) {
      if (target.width < 44 || target.height < 44 || target.overlaps || target.reachable === false) {
        targetFailures.push({ name, ...target });
      }
    }
    if (name === 'FW09-first') {
      assert.equal(visible.metrics.section.width, size === 390 ? 344 : 724);
      assert.equal(visible.metrics['button[aria-describedby]'].width, size === 390 ? 318 : 337);
    }
    if (!args.out) return;
    const file = `${key}-${name}.png`;
    // Fixed overlays only cover the viewport, even above a long output list.
    const bytes = await page.screenshot({ fullPage: !modal, animations: 'disabled', path: join(args.out, file),
      mask: name === 'FW16-refused' ? [note] : [] });
    recordings.shots[file] = { sha: sha(bytes), controls: visible.controls, metrics: visible.metrics, targets: visible.targets };
  };

  const exposed = [];
  async function withheld(state) {
    if ((await text()).includes('RUN-72')) exposed.push(state);
    assert.doesNotMatch(await text(), /OUT-|old draft|Draft design|Approve/, state + ' leaked review data');
    assert.equal(await page.locator('section,textarea,pre,[role=dialog]').count(), 0);
    assert.equal(await cancel.count(), 0);
    const retry = !['checking', 'denied', 'missing'].includes(state);
    assert.equal(await page.getByRole('button').count(), retry ? 2 : 1, state + ' plus fixture language');
    if (retry) assert(await button(state === 'stale' ? L('Open current review', '打开当前审核') : L('Retry', '重试')).isEnabled());
  }

  async function freshness() {
    await reset();
    for (const [state, message] of Object.entries({
      checking: L('Checking', '正在核对'), failed: L('refresh', '刷新'), denied: L('access', '无权'),
      missing: L('found', '找不到'), history: L('history', '历史'), budget: L('limits', '额度'),
      authority: L('verify access', '访问权限'), stale: L('out of date', '已过期'),
    })) {
      await show(first);
      assert((await text()).includes('RUN-72'));
      assert.equal(await note.inputValue(), '');
      await note.fill('old draft');
      await show({ state });
      assert((await text()).includes(message), state);
      await withheld(state);
      assert.equal(await note.count(), 0);
      assert.equal(await approve.count(), 0);
      assert.equal(await cancel.count(), 0);
      await shot('FW07-' + state);
    }
    await button(L('Open current review', '打开当前审核')).click();
    await show({ state: 'failed' });
    await button(L('Retry', '重试')).click();
    assert.deepEqual(await events(), [['retry', target], ['retry', target]]);
    for (const part of ['org', 'source', 'run']) {
      await show(first);
      await note.fill('old draft');
      await show(first, { target: { ...target, [part]: 'other' } });
      await withheld(part);
      assert(!(await text()).includes('OUT-72'));
      assert.equal(await cancel.count(), 0);
    }
    for (const bad of [{ wait: '' }, { cas: -1 }, { version: 4 }, { subject: '' }]) {
      await show(first);
      await note.fill('old draft');
      await show({ ...first, identity: { ...pins, ...bad } });
      await withheld(Object.keys(bad)[0]);
      assert.equal(await approve.count(), 0);
    }
    await shot('FW08-mismatch');
    await show({ state: 'checking' });
    await withheld('checking');
    await show(first, { linkedWait: 'older' });
    assert.match(await text(), /RUN-72/);
    assert.match(await text(), /OUT-72-D3/);
    assert.equal(await note.inputValue(), '');
    assert(await approve.isEnabled());
    assert.deepEqual(await events(), [['retry', target], ['retry', target]]);
    assert((await text()).includes(L('was replaced', '已被替换')));
    await shot('FW07-replaced');
    for (const replacement of [{ wait: 'equal-bytes' }, { subject: 'changed' }, { cas: 8 }]) {
      await show(first);
      await note.fill('obsolete');
      await show({ ...first, identity: { ...pins, ...replacement } });
      assert.equal(await note.inputValue(), '', 'old draft crossed review identity');
    }
    await note.fill('v3');
    await show(second);
    assert.equal(await note.inputValue(), '');
    await approve.click();
    assert.deepEqual((await events()).at(-1), ['decide', { identity: next, choice: 'p1', note: '' }]);
    await show({ state: 'stale' });
    assert.equal(await change.count(), 0);
    await shot('FW18-stale');
    assert(!(await text()).includes('OUT-'));
    assert.equal(await cancel.count(), 0);
    for (const state of ['confirmed', 'queued', 'cancelling', 'completed', 'cancelled']) {
      await show({ state, run: target });
      assert.equal(await page.locator('section,textarea,main section button').count(), 0);
      assert((await text()).includes('RUN-72'));
      assert.equal(await cancel.count(), 0);
      await shot(state === 'queued' ? 'FW23-queued' : 'FW18-' + state);
    }
  }

  async function comparison() {
    await reset();
    assert((await text()).includes(L('Round 1', '第 1 轮')));
    assert(!(await text()).includes(L('change summary', '变更摘要')));
    assert((await approve.innerText()).includes('v3'));
    await shot('FW09-first');
    await show(second);
    const body = await text();
    assert(body.includes(L('Round 2', '第 2 轮')) && body.includes(L('No change summary provided.', '未提供变更摘要。')));
    assert.equal(await page.locator('blockquote').textContent(), second.priorNote);
    await shot('FW09-second');
    const prep = { ...output(1), producer: 'Prep', slot: 'z', id: 'OUT-1', text: 'α\n' + '文 '.repeat(1500) + 'Ω' };
    const joined = { ...second, identity: { ...next, subject: 'prep-1-draft-4' },
      current: [prep, output(4)], previous: [prep, output(3)] };
    const consequences = [];
    for (const paused of [false, true]) {
      await reset({ ...joined, paused });
      const description = page.locator(`[id="${await approve.getAttribute('aria-describedby')}"]`);
      assert(await description.isVisible());
      consequences.push(await description.innerText());
      assert.equal(await approve.locator('span').last().innerText(), 'v4');
      assert.deepEqual(await events(), []);
      if (paused) await shot('FW23-joined-paused');
      await note.fill('both');
      await approve.click();
      assert.deepEqual(await events(), [['decide', { identity: joined.identity, choice: 'p1', note: 'both' }]]);
    }
    assert.deepEqual(consequences, [
      L('Start Build with all current outputs and your note.', '将全部当前产出和备注交给 Build，开始下一步。'),
      L('Queue Build until Resume. It will receive all current outputs and your note.', 'Build 将排队等待恢复，届时会收到全部当前产出和备注。'),
    ], 'whole joined set before approval');
    await reset(joined);
    const views = button(L(/^View v/, /^查看 v/));
    assert.equal(await views.count(), 4);
    await shot('FW09-ordered');
    const inspectOutputs = async (review, prefix) => {
      for (const [i, member] of [...review.current, ...review.previous].entries()) {
        const trigger = views.nth(i);
        const which = i < review.current.length ? L('Current output', '当前产出') : L('Previous output', '上次产出');
        assert((await trigger.getAttribute('aria-label')).includes(member.id), 'ordered output ID');
        await trigger.press('Enter');
        const details = await dialog.innerText();
        assert(details.includes(`${which} · ${member.title} v${member.version}`), 'output set and version');
        assert(details.includes([member.producer, member.slot, member.task, member.id].join(' · ')), 'output provenance');
        const pre = dialog.locator('pre');
        assert.equal(sha(await pre.textContent()), sha(member.text), 'authorized output bytes');
        await pre.evaluate(el => { el.scrollTop = el.scrollHeight; });
        if (member === prep) assert(await pre.evaluate(el => el.scrollTop > 0));
        // Capture both sides of the changed slot. All retained links still open and return.
        if (review === joined || member.slot === '6') await shot(prefix + i);
        else await dialog.getByRole('button').last().click({ trial: true });
        await press('Escape');
        await dialog.waitFor({ state: 'hidden' });
        assert(await restoredFocus(trigger));
      }
    };
    await inspectOutputs(joined, 'FW09-output-');
    await shot('FW09-prior-focus');
    const old = Array.from({ length: 9 }, (_, i) => ({ ...output(i + 1), slot: String(i + 1), producer: 'Step ' + (i + 1) }));
    const retained = [...old.slice(0, 5), { ...output(10), slot: '6', producer: 'Step 6' }];
    const revised = {
      ...second, identity: { ...next, wait: 'waiting-10', version: 10, cas: 19, subject: 'ordered-six' },
      previous: old, current: retained, choices: [{ ...complete, token: 'p7' }],
    };
    await show(revised);
    assert.equal(await views.count(), 15);
    assert.deepEqual(await views.evaluateAll(links => links.map(link => link.getAttribute('aria-label').split(' · ').at(-1))),
      [...retained, ...old].map(member => member.id));
    await shot('FW09-retained');
    await inspectOutputs(revised, 'FW09-retained-');
    assert.deepEqual(await events(), []);
    await button(/^Publish later/).press('Enter');
    assert.deepEqual(await events(), [['decide', { identity: revised.identity, choice: 'p7', note: '' }]]);
    await show({ ...second, current: [{ ...output(4), text: output(3).text }] });
    for (const [i, id] of ['OUT-72-D4', 'OUT-72-D3'].entries()) {
      await views.nth(i).click();
      assert((await dialog.innerText()).includes(id));
      assert.equal(await dialog.locator('pre').textContent(), output(3).text);
      await dialog.getByRole('button').last().click({ trial: true });
      await press('Escape');
      await dialog.waitFor({ state: 'hidden' });
      assert(await restoredFocus(views.nth(i)));
    }
    await views.first().click();
    await show({ state: 'denied' });
    await withheld('denied');
    assert.equal(await page.locator('pre').count(), 0);
    assert(!(await text()).includes('OUT-'));
    await show({ ...first, current: [] });
    assert(await approve.isDisabled() && await change.isDisabled());
    await shot('FW09-empty');
    await show({ ...second, previous: null });
    assert((await text()).includes(L('Previous output unavailable', '无法获取上次产出')));
    await shot('FW09-prior-unavailable');
    await button(L('Retry', '重试')).click();
    await show({ ...joined, current: [prep, { ...output(4), text: null }] });
    assert(await approve.isDisabled() && await change.isDisabled());
    assert(await cancel.isEnabled());
    await shot('FW09-missing');
    await button(L('Retry', '重试')).click();
    await show(second);
    assert(await approve.isEnabled());
    assert.deepEqual(await events(), [['decide', { identity: revised.identity, choice: 'p7', note: '' }], ['retry', target], ['retry', target]]);
  }

  async function outcomes() {
    const label = '<a href="#">Approve</a> 界' + 'unbroken'.repeat(8);
    await reset({ ...first, choices: [{ ...correction, label, target: 'Earlier X' }, complete] });
    const literal = button(/^<a/);
    assert.equal(await literal.locator('a').count(), 0);
    assert((await literal.textContent()).includes(label));
    assert((await text()).includes('Earlier X'));
    await shot('FW10-literal');
    await literal.press('Space');
    assert.deepEqual(await events(), [['decide', { identity: pins, choice: 'p2', note: '' }]]);
    for (const [reason, expected] of Object.entries({
      result: L('result limit', '结果上限'), visit: L('visit limit', '访问次数上限'), capacity: L('another event', '新事件'),
    })) {
      await reset({ ...first, choices: [{ ...forward, outcome: 'disabled', reason }, complete] });
      assert(await approve.isDisabled());
      assert((await text()).includes(expected), reason);
      await approve.evaluate(button => button.click());
      await press('Tab');
      assert(!(await focus(approve)));
      assert.deepEqual(await events(), []);
      await shot('FW12-' + reason);
      await button(/^Publish later/).press('Enter');
      assert.deepEqual(await events(), [['decide', { identity: pins, choice: 'p3', note: '' }]]);
    }
    for (const [reason, expected] of [['revision', L('Return limit', '退回上限')], ['result', L('result limit', '结果上限')]]) {
      const other = reason === 'result' ? complete : forward;
      await reset({ ...second, choices: [other, { ...correction, outcome: 'exhausted', reason }] });
      assert((await text()).includes(expected), 'exhausted reason');
      assert((await text()).includes(L('No new draft', '不会开始新一轮起草')));
      assert((await text()).includes(L('manager can only cancel', '经理只能取消')));
      await note.fill('record only');
      await shot(reason === 'revision' ? 'FW13-exhausted' : 'FW13-result');
      await change.click();
      assert.deepEqual(await events(), [['decide', { identity: next, choice: 'p2', note: 'record only' }]]);
    }
    await show({ state: 'cancelOnly', identity: next });
    assert.equal(await change.count(), 0);
    assert(await cancel.isEnabled());
    await shot('FW13-cancel-only');
    await reset({ ...first, paused: true });
    assert((await text()).includes(L('Queue Build', 'Build 将排队')));
    await shot('FW23-paused');
    await approve.click();
    assert.equal((await events())[0][1].choice, 'p1');
  }

  async function omission() {
    const before = 'a 界', after = '" 界';
    const warning = L('Draft too large', '草稿过大');
    const preview = { identity: pins, token: 'p2', note: before, omitted: false };
    const withPreview = p => ({ ...first, choices: [forward, { ...correction, preview: p }] });
    await reset(withPreview(null));
    await note.fill(before);
    await show(withPreview(preview));
    assert(await change.isEnabled() && !(await text()).includes(warning));
    await shot('FW14-fits');
    await note.fill(after);
    assert(await change.isDisabled(), 'old equal-length preview');
    await shot('FW14-checking');
    for (const wrong of [{ token: 'p1' }, { identity: next }]) {
      await show(withPreview({ ...preview, note: after, ...wrong }));
      assert(await change.isDisabled(), 'wrong preview binding');
    }
    await show(withPreview({ ...preview, note: after, omitted: true }));
    assert((await text()).includes(warning));
    await shot('FW14-omitted');
    await change.click();
    assert.deepEqual(await events(), [['preview', pins, before], ['preview', pins, after],
      ['decide', { identity: pins, choice: 'p2', note: after }]]);
  }

  async function bytes() {
    for (const value of ['', ' \n 界 \n ', 'x'.repeat(1999), '界'.repeat(666) + 'x', 'x'.repeat(2000), '界'.repeat(666) + 'xx']) {
      await reset();
      await note.fill(value);
      assert((await text()).includes(`${Buffer.byteLength(value)} / 2000`), 'UTF-8 with whitespace');
      await approve.click();
      assert.deepEqual(await events(), [['decide', { identity: pins, choice: 'p1', note: value }]]);
    }
    for (const value of ['x'.repeat(2001), '界'.repeat(666) + 'xxx']) {
      await reset();
      await note.fill(value);
      assert.equal(await note.inputValue(), value);
      assert((await text()).includes('2001 / 2000'));
      assert.equal(await note.getAttribute('aria-invalid'), 'true');
      assert((await page.getByRole('alert').innerText()).includes('2,000'));
      assert(await approve.isDisabled() && await change.isDisabled() && await cancel.isEnabled());
      assert.deepEqual(await events(), []);
      await shot('FW15-over-' + (value.startsWith('x') ? 'ascii' : 'zh'));
      await note.press('Backspace');
      assert((await text()).includes('2000 / 2000'));
      await shot('FW15-boundary-' + (value.startsWith('x') ? 'ascii' : 'zh'));
      await change.press('Enter');
      assert.deepEqual(await events(), [['decide', { identity: pins, choice: 'p2', note: value.slice(0, -1) }]]);
    }
  }

  async function locks() {
    await reset();
    await note.fill('synthetic edit');
    await approve.dblclick();
    await change.evaluate(el => el.click());
    await cancel.evaluate(el => el.click());
    await press('Enter');
    assert(await note.evaluate(el => el.readOnly));
    assert(await approve.isDisabled() && await change.isDisabled() && await cancel.isDisabled());
    assert.deepEqual(await events(), [['decide', { identity: pins, choice: 'p1', note: 'synthetic edit' }]]);
    await show({ ...first, action: { state: 'refused' } });
    const alert = page.getByRole('alert');
    const guidance = L('This content may contain an org secret. Remove sensitive content before posting. Short secret values can match ordinary text. Replace the value in Settings > Secrets.',
      '此内容可能包含组织密钥。请移除敏感内容后再发布。较短的密钥值也可能匹配普通文本。请在“设置 > 密钥”中替换该值。');
    assert(await alert.isVisible());
    const explained = await alert.innerText() === guidance;
    assert(!(await text()).includes('synthetic edit'));
    assert.equal(await note.inputValue(), 'synthetic edit');
    assert(await note.isEditable());
    assert.equal((await events()).length, 1);
    await shot('FW16-refused');
    assert(await cancel.isEnabled());
    await approve.evaluate(el => el.click());
    await change.evaluate(el => el.click());
    assert.equal((await events()).length, 1, 'refused note must be revised before sending');
    assert(await approve.isDisabled() && await change.isDisabled());
    await note.fill('revised');
    assert.deepEqual({ explained, cleared: (await alert.textContent()) === '' }, { explained: true, cleared: true });
    assert.equal((await events()).length, 1);
    await shot('FW16-corrected');
    await note.fill('synthetic edit');
    assert(await approve.isDisabled() && await change.isDisabled(), 'reverting to the refused note blocks resubmission');
    await note.fill('revised');
    assert(await approve.isEnabled() && await change.isEnabled());
    assert.equal((await events()).length, 1);
    await change.press('Enter');
    assert.equal((await events()).length, 2);
    assert.deepEqual((await events())[1], ['decide', { identity: pins, choice: 'p2', note: 'revised' }]);
    await show({ ...first, action: { state: 'noRoom' } });
    assert((await text()).includes(L('no room', '没有足够空间')));
    assert(await cancel.isEnabled() && await change.isEnabled());
    await shot('FW20-no-room');
    for (const state of ['submitting', 'uncertain', 'noReceipt', 'checkingOriginal', 'unconfirmed']) {
      await reset({ ...first, action: { state, original: operation } });
      assert.equal(await note.inputValue(), operation.note);
      assert(await note.evaluate(el => el.readOnly));
      assert(await approve.isDisabled() && await change.isDisabled() && await cancel.isDisabled());
      assert((await text()).includes('Approve · v3'));
      await shot('FW19-' + state);
      const check = button(L('Check original decision', '核对原决定'));
      if (state === 'submitting' || state === 'checkingOriginal') {
        assert.equal(await check.count(), 0);
        assert.deepEqual(await events(), []);
      } else {
        await check.press('Enter');
        await press('Enter');
        assert.deepEqual(await events(), [['check', pins, operation.operation]]);
        assert(await approve.isDisabled());
      }
    }
    await reset();
    await change.press('Space');
    await press('Space');
    await press('Enter');
    assert.deepEqual(await events(), [['decide', { identity: pins, choice: 'p2', note: '' }]]);
    await show({ ...second, action: { state: 'uncertain', original: operation } });
    assert.equal(await note.count(), 0);
  }

  async function cancellation() {
    await reset();
    await note.fill(operation.note);
    for (const escape of [true, false]) {
      await cancel.press('Enter');
      assert((await dialog.innerText()).includes('RUN-72'));
      assert((await dialog.innerText()).includes(L('discards your unsent note', '丢弃未提交的备注')));
      await shot('FW24-confirm-' + (escape ? 'escape' : 'keep'));
      if (escape) await press('Escape');
      else await button(L('Keep reviewing', '继续审核')).click();
      await dialog.waitFor({ state: 'hidden' });
      assert(await restoredFocus(cancel), 'cancel focus restored');
      assert.equal(await note.inputValue(), operation.note);
      assert.deepEqual(await events(), []);
    }
    await cancel.click();
    const same = { ...pins, wait: 'new-wait' };
    await show({ ...first, identity: same }, { linkedWait: pins.wait });
    assert.equal(await dialog.count(), 0, 'obsolete confirmation');
    assert.deepEqual(await events(), []);
    assert.equal(await note.inputValue(), '');
    await shot('FW24-invalidated');
    await note.fill('discard');
    await cancel.click();
    await dialog.getByRole('button', { name: cancelName }).press('Enter');
    await press('Enter');
    assert.deepEqual(await events(), [['cancel', same]]);
    assert.equal(await note.inputValue(), '');
    assert(await approve.isDisabled());
    await shot('FW24-sent');
    await reset({ state: 'cancelOnly', identity: pins });
    await cancel.click();
    await dialog.getByRole('button', { name: cancelName }).click();
    assert.deepEqual(await events(), [['cancel', pins]]);
  }

  async function badgeContrast(hover) {
    if (hover) await approve.hover();
    else await page.mouse.move(0, 0);
    const badge = approve.locator('span').last();
    assert.equal(await badge.innerText(), 'v3');
    await approve.evaluate(async el => {
      await document.fonts.ready;
      await Promise.allSettled(el.getAnimations({ subtree: true }).map(animation => animation.finished));
    });
    // Sample the rendered badge padding, including any wash over the button.
    const png = await page.screenshot();
    const result = await badge.evaluate(async (el, data) => {
      const image = new Image();
      image.src = 'data:image/png;base64,' + data;
      await image.decode();
      const ctx = document.createElement('canvas').getContext('2d');
      const { x, y, height } = el.getBoundingClientRect();
      ctx.drawImage(image, Math.floor(x + 2), Math.floor(y + height / 2), 1, 1, 0, 0, 1, 1);
      const pixel = () => [...ctx.getImageData(0, 0, 1, 1).data].slice(0, 3);
      const surface = pixel();
      ctx.fillStyle = getComputedStyle(el).color;
      ctx.fillRect(0, 0, 1, 1);
      const foreground = pixel();
      const luminance = rgb => rgb.reduce((sum, channel, i) => {
        const c = channel / 255;
        return sum + [0.2126, 0.7152, 0.0722][i] * (c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4);
      }, 0);
      const [low, high] = [luminance(surface), luminance(foreground)].sort((a, b) => a - b);
      return { hover: el.closest('button').matches(':hover'), surface, foreground, ratio: (high + 0.05) / (low + 0.05) };
    }, png.toString('base64'));
    assert.equal(result.hover, hover);
    return result;
  }

  async function switching() {
    const peer = await context.newPage();
    await peer.goto(url);
    await peer.waitForFunction(() => window.fixture);
    await page.bringToFront();
    const lang = () => page.locator('html').getAttribute('lang');
    assert.equal(await lang(), locale);
    const switchBothWays = async () => {
      await page.evaluate(() => {
        const focused = document.activeElement;
        const field = document.querySelector('textarea');
        window.beforeSwitch = { focused, field, value: field.value, start: field.selectionStart, end: field.selectionEnd };
      });
      const before = await events();
      const traffic = requests.length;
      for (const other of [L('zh-CN', 'en'), locale]) {
        await peer.getByRole('button').click();
        await page.waitForFunction(expected => document.documentElement.lang === expected, other);
        assert(await page.evaluate(() => {
          const { focused, field, value, start, end } = window.beforeSwitch;
          return focused === document.activeElement && field === document.querySelector('textarea') &&
            field.value === value && field.selectionStart === start && field.selectionEnd === end;
        }), 'mounted focus, value and selection');
        assert.equal(page.url(), url);
        assert.equal(await page.locator('textarea').getAttribute('placeholder'), other === 'en' ? 'Add context for your decision' : '补充决定的理由或建议');
        assert.equal(await page.locator('section button[aria-describedby]').first().textContent(), 'Approvev3');
        assert.deepEqual(await events(), before);
        assert.equal(requests.length, traffic, 'locale HTTP');
      }
    };
    await reset();
    const contrast = [await badgeContrast(false), await badgeContrast(true)];
    recordings.contrast[key] = contrast;
    console.log(key, 'badge', JSON.stringify(contrast));
    assert(contrast.every(sample => sample.ratio >= 4.5), 'badge contrast at rest and on hover');
    await shot('FW28-badge-hover');
    await page.mouse.move(0, 0);
    await note.fill(operation.note);
    await note.evaluate(el => el.setSelectionRange(1, 7));
    await switchBothWays();
    await press('Tab');
    assert(await focus(approve));
    await shot('FW28-focus');
    await press('Shift+Tab');
    assert(await focus(note));
    await change.focus();
    await switchBothWays();
    await press('Space');
    assert.deepEqual(await events(), [['decide', { identity: pins, choice: 'p2', note: operation.note }]]);
    await reset({ ...first, action: { state: 'submitting', original: operation } });
    await note.focus();
    await switchBothWays();
    assert(await change.isDisabled() && await cancel.isDisabled());
    await reset({ ...first, action: { state: 'uncertain', original: operation } });
    await button(L('Check original decision', '核对原决定')).focus();
    await switchBothWays();
    await press('Enter');
    assert.deepEqual(await events(), [['check', pins, operation.operation]]);
    await reset();
    await cancel.click();
    await button(L('Keep reviewing', '继续审核')).focus();
    await switchBothWays();
    await dialog.getByRole('button', { name: cancelName }).click();
    assert.deepEqual(await events(), [['cancel', pins]]);
    await reset();
    await button(L(/^View v3/, /^查看 v3/)).focus();
    await switchBothWays();
    await press('Enter');
    assert.equal(await dialog.locator('pre').textContent(), first.current[0].text);
    assert.deepEqual(await events(), []);
    await peer.close();
  }

  try {
    const checks = { freshness, comparison, outcomes, omission, bytes, locks, cancellation, switching };
    for (const name of variants('case', Object.keys(checks))) {
      console.log(key, name);
      await checks[name]();
      assert.deepEqual(exposed, [], 'RUN-72 exposed before matching authorized review');
      assert.deepEqual(targetFailures, [], '44px non-overlapping reachable run controls');
      assert.deepEqual(errors, []);
      recordings.checks.push([key, name]);
    }
  } finally {
    await context.close();
  }
}

// Chrome's singleton socket cannot use long task paths. Only its socket
// directory needs a short name. Playwright keeps profiles under task TMPDIR.
const sockets = mkdtempSync('/tmp/founder-review-');
let browser;
try {
  browser = await chromium.launch({ channel: 'chrome', env: { ...process.env, TMPDIR: sockets, XDG_CONFIG_HOME: join(tmpdir(), 'config') } });
  recordings.browser = browser.version();
  for (const width of variants('width', ['390', '1440'])) {
    for (const theme of variants('theme', ['light', 'dark'])) {
      for (const locale of variants('locale', ['en', 'zh-CN'])) await run(browser, width, theme, locale);
    }
  }
  console.log('PASS', recordings.checks.length, 'groups', Object.keys(recordings.shots).length, 'screenshots');
  if (args.out) writeFileSync(join(args.out, 'receipt.json.gz'), gzipSync(JSON.stringify(recordings)));
} finally {
  await browser?.close();
  server.close();
  rmdirSync(sockets);
}
