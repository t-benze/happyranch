/** Compiled W4a routes, with only the desktop facade and HTTP replies simulated. */
export async function runSettingsNavigationCases(h, { org, policy, skill, held, theme, submissionOnly }) {
  const { openPage, closePage, beginCase, endCase, evaluate, check, capture, clickSrc, waitTrue, ledger, base } = h;
  const root = `/orgs/${org}/`;
  const create = 'skills/custom/new';
  const general = 'settings/organization';
  const language = 'settings/preferences';
  const name = 'main form input';
  const timeout = '[data-testid="organization-fields"] input[type=number]';
  const selected = '.settings-row[aria-current=page]';
  const gate = '[data-owner-gate]';
  const browser = `${h.seedLocale('en')}
    localStorage.setItem('happyranch.theme', ${JSON.stringify(theme)});
    window.arrivals = [];
    navigation.addEventListener('currententrychange', () => arrivals.push(location.pathname));`;
  const init = `${browser}
    const events = new Map();
    window.connectionRequest = () => events.get('app.dialogRequested')?.('{"schema":2,"dialog":"connection"}');
    window.settingsRequest = () => events.get('app.dialogRequested')?.('{"schema":2,"dialog":"settings"}');
    window.happyranchConnection = {
      on(key, fn) { events.set(key, fn); return () => events.delete(key); },
      async call() { return '{}'; }
    };`;
  const q = selector => `document.querySelector(${JSON.stringify(selector)})`;
  const button = text => `[...document.querySelectorAll('button')].find(b => b.textContent.trim() === ${JSON.stringify(text)})`;
  const pause = () => new Promise(resolve => setTimeout(resolve, 300));
  let page, start;
  const read = expression => evaluate(page, expression);
  const click = async expression => { await clickSrc(page, expression); await pause(); };
  const act = async expression => { await read(expression); await pause(); };
  const open = async (id, title, path, selector, desktop = true, prefix = root) => {
    beginCase(id, title);
    start = ledger.length;
    page = await openPage(base + prefix + path, { init: desktop ? init : browser, width: 1280, height: 820 });
    check('editor ready', await waitTrue(page, `!!${q(selector)}`, selector), true);
    check('theme', await read('document.documentElement.dataset.theme'), theme);
  };
  const finish = async (writes = []) => {
    check('exact sends', ledger.slice(start).filter(r => r.method !== 'GET').map(r => [r.method, r.path, r.body]), writes);
    await closePage(page);
    endCase();
  };
  const fill = async (selector, value) => act(`(() => {
    const el = ${q(selector)};
    el.focus();
    Object.getOwnPropertyDescriptor(Object.getPrototypeOf(el), 'value').set.call(el, ${JSON.stringify(value)});
    el.dispatchEvent(new Event('input', { bubbles: true }));
  })()`);
  const route = async (label, path, focus) => {
    check(label, await read(`[location.pathname, !!${q('[role=dialog], [data-owner-gate]')}, document.activeElement.matches('${focus}')]`),
      [root + path, false, true]);
    await capture(page, label, { theme });
  };
  const skills = q('aside a[href$="/skills"]');
  const settings = q('aside a[href$="/settings/organization"]');
  const preferences = q('.settings-row[href$="/preferences"]');
  const policySave = button(h.tr('en', 'agents.policy.save'));

  // Dispatch reconnect events without breaking the held POST. The untouched
  // pending starter needs no outage to expose a lost editor on return.
  const policyField = '[data-testid="team-escalation-policy"] textarea';
  const policyPage = policy.path.slice(root.length);
  const projection = '/api/v1' + policy.path;
  const release = projection + '/v2/releases';
  const saving = button(h.tr('en', 'agents.policy.saving'));
  const retry = button(h.tr('en', 'agents.policy.retryExact'));
  const warning = JSON.stringify(h.tr('en', 'agents.policy.msg.unknown'));
  const statusText = q('[data-testid="team-escalation-policy"] [role=status]');
  const unknown = `[${statusText}?.innerText === ${warning}, ${retry}?.disabled, ${policySave}?.disabled]`;
  const pending = `[${saving}?.disabled, !!${policySave}, !!${retry}]`;
  for (const { id, interrupt, desktop = true, starter = false } of [
    { id: 'policy-pending' },
    { id: 'policy-unknown', interrupt: true },
    { id: 'policy-browser-pending', desktop: false },
    { id: 'policy-starter-pending', starter: true },
    { id: 'policy-starter-unknown', starter: true, interrupt: true },
  ]) {
    const list = `/api/v1/orgs/${org}/${desktop && !starter ? 'teams' : 'agents'}`;
    const pair = starter ? ['Escalate starter.', 'Continue starter.'] : [policy.draft, 'Continue «raw» ordinary work.'];
    const selector = starter ? null : 'APS-' + 'b'.repeat(64);
    const posts = [];
    held.policyPosts = posts;
    if (starter) held.emptyPolicy = projection;
    await open(id, 'An unresolved activation keeps its identity until explicit retry', policyPage, policyField, desktop);
    if (!starter) await fill(policyField, policy.draft);
    await click(policySave);
    await click(button(h.tr('en', 'agents.policy.confirmSave')));
    check('one pending activation', [posts.length, await read(pending)], [1, [true, false, false]]);
    const first = posts[0];
    const body = JSON.parse(first.raw);
    check('distinct request IDs', !!body.create_request_id && !!body.activation_request_id &&
      body.create_request_id !== body.activation_request_id, true);
    check('submitted pair and selectors', [body.team, body.action, body.what_to_escalate, body.what_not_to_escalate,
      body.based_on_selector_id === selector, body.expected_selector_id === selector],
      ['eng', starter ? 'bootstrap' : 'activate', ...pair, true, true]);
    if (interrupt) {
      first.interrupt();
      await pause();
      check('unknown before navigation', await read(unknown), [true, false, false]);
    }
    await capture(page, id + '-initial', { theme });
    if (desktop) {
      check('live subscription', await read("events.has('app.dialogRequested')"), true);
      await act('settingsRequest()');
      if (starter) await route(id + '-general', general, selected);
      await click(preferences);
      check('Language selected', await read(`[location.pathname, ${q(selected)}?.innerText]`), [root + language, 'Language']);
      if (starter) await route(id + '-language', language, selected);
    }
    for (const status of starter && !interrupt ? [] : [503, 200]) {
      const from = ledger.length;
      if (status === 503) held.failedRead = list;
      await act(`(() => {
        Date.now = ((now) => () => now() + 310000)(Date.now);
        dispatchEvent(new Event('offline'));
      })()`);
      await act("dispatchEvent(new Event('online'))");
      delete held.failedRead;
      const statuses = path => ledger.slice(from).filter(r => r.method === 'GET' && r.path === path).map(r => r.status);
      check('list reread ' + status, statuses(list), [status]);
      if (status === 503) {
        check('no unavailable controls', await read(`[!!${q(policyField)}, !!${saving}, !!${policySave}, !!${retry},
          document.body.textContent.includes('Back to agents')]`), [false, false, false, false, true]);
      } else {
        check('eligible policy reread', statuses(projection), [200]);
      }
    }
    // Observe the actual return even if a background read was missing.
    if (starter) {
      await act('history.back()');
      await route(id + '-back', general, selected);
      await act('history.back()');
      await route(id + '-main', policyPage, 'main');
    } else if (desktop) await act('history.go(-2)');
    check('same editor without automatic retry', [posts.length, await read(`[location.pathname,
      ...Array.from(document.querySelectorAll('${policyField}'), el => el.value)]`)], [1, [policy.path, ...pair]]);
    await read(`${q('[data-testid="team-escalation-policy"] button')}?.scrollIntoView({ block: 'center' })`);
    check('visible policy action', await read(`${q('[data-testid="team-escalation-policy"] button')}?.checkVisibility()`), true);
    if (!interrupt) check('still pending after return', await read(pending), [true, false, false]);
    await capture(page, id + '-return', { theme });
    if (!interrupt) {
      first.interrupt();
      await pause();
    }
    check('original warning and available actions', await read(unknown), [true, false, false]);
    check('one attempt until explicit retry', posts.length, 1);
    await capture(page, id + '-settled', { theme });
    if (await read(`!!${retry}`)) await click(retry);
    check('identical retry body', posts[1]?.raw === first.raw, true);
    check('retry is pending', await read(`${saving}?.disabled`), true);
    posts[1]?.interrupt();
    await finish([['POST', release, undefined], ['POST', release, undefined]]);
    delete held.policyPosts;
    delete held.emptyPolicy;
  }
  if (submissionOnly) return;

  await open('history', 'Forward during a prompt cannot change the consented target', create, name);
  await click(settings);
  await click(skills);
  await act('history.back()');
  await act('history.back()');
  await fill(name, 'Unsent Main');
  check('Main draft entered', await read(`${q(name)}.value`), 'Unsent Main');
  await act('history.forward()');
  await fill(timeout, '90');
  await click(preferences);
  const labels = `[...document.querySelectorAll('[data-owner-status]')].map(el => el.innerText)`;
  const expected = [`Organization on This computer · ${org}: unsaved changes`];
  check('only Organization', await read(labels), expected);
  const discard = button('Discard changes and change page');
  await read(`${discard}.focus()`);
  await act('history.forward()');
  check('original prompt refocused', await read(`[location.pathname, ${labels}, document.activeElement.hasAttribute('data-owner-gate-default')]`),
    [root + general, expected, true]);
  await capture(page, 'repeat', { theme });
  await click(discard);
  await route('consented-language', language, selected);
  check('one Language arrival', await read(`arrivals.filter(p => p.endsWith('/preferences')).length`), 1);
  await act('history.back()');
  check('original timeout restored', await read(`${q(timeout)}?.value`), '');
  await act('history.back()');
  await route('retained-main', create, 'main');
  check('Main survived', await read(`${q(name)}?.value`), 'Unsent Main');
  await finish();

  await open('policy', 'Private guard leaves same-org Settings alone and guards a real exit',
    policy.path.slice(root.length), '[data-testid="team-escalation-policy"] textarea');
  await fill('[data-testid="team-escalation-policy"] textarea', policy.draft);
  check('edited policy can save', await read(`${policySave}?.disabled`), false);
  await act('settingsRequest()');
  await route('policy-general', general, selected);
  // Record an unreachable continuation as a failure and still exercise the
  // independent create cases on a build that blocked entry.
  const hasLanguage = await read(`!!${preferences}`);
  check('Language row reachable', hasLanguage, true);
  if (hasLanguage) {
    await click(preferences);
    await route('policy-language', language, selected);
    await act('history.go(-2)');
    await route('policy-return', policy.path.slice(root.length), 'main');
    check('policy intact on return', await read(`${policy.control}?.value`), policy.draft);
    await click(skills);
    await click(button('Stay on page'));
    check('Stay retains policy', await read(`${policy.control}?.value`), policy.draft);
    await click(skills);
    await click(button('Discard and continue'));
    check('left once', await read(`[location.pathname, arrivals.filter(p => p.endsWith('/skills')).length]`), [root + 'skills', 1]);
    await act('history.back()');
    check('discard retired the edit', await read(`[${policy.control}?.value, !!${q('[role=dialog], [data-owner-gate]')}, ${policySave}?.disabled]`),
      ['Escalate «raw» scope changes.', false, true]);
  }
  await finish();

  const capacity = 'settings/daemon-capacity';
  const capacityRow = q('.settings-row[href$="/daemon-capacity"]');
  const generalRow = q('.settings-row[href$="/organization"]');
  const workers = '#capacity-workers';
  const stay = button('Stay on page');
  const leave = button('Discard and continue');
  const dialogs = `[...document.querySelectorAll('[role=dialog], [role=alertdialog]')]`;
  const repeat = async (id, request, path, row, field, draft) => {
    const prompt = `[location.pathname, ${q(selected)}?.innerText ?? null, ${q(field)}?.value,
      ${dialogs}.map(el => el.querySelector('h2')?.textContent), document.activeElement === ${stay}]`;
    const title = field === workers ? 'Discard unsaved capacity changes?' : 'Discard unsaved policy changes?';
    const expected = [path, row, draft, [title], true];
    check('one private prompt', await read(prompt), expected);
    await read(`${leave}.focus()`);
    check('moved off safe default', await read(`document.activeElement === ${leave}`), true);
    await act(request);
    check('repeat keeps first decision', await read(prompt), expected);
    await capture(page, id, { theme });
    // A blocked POP visits and restores a history entry. Count new arrivals
    // from consent separately, including any redirect to a different page.
    await read('arrivals.length = 0');
  };
  const arrival = async (path) => {
    check('only original destination', await read(`[location.pathname, arrivals, ${dialogs}.length]`), [path, [path], 0]);
  };
  const escape = async () => {
    for (const type of ['keyDown', 'keyUp']) {
      await h.cdp.send('Input.dispatchKeyEvent', { type, key: 'Escape', code: 'Escape', windowsVirtualKeyCode: 27 }, page.sessionId);
    }
    await pause();
  };

  const reconnect = async () => {
    await read('Date.now = ((now) => () => now() + 310000)(Date.now)');
    for (const offline of [true, false]) {
      await h.cdp.send('Network.emulateNetworkConditions', {
        offline, latency: 0, downloadThroughput: -1, uploadThroughput: -1,
      }, page.sessionId);
    }
    await pause();
  };

  // Reconnect through the real query client. Both lists have a five-minute
  // stale time. Browser Main has no retained Settings or Connection facade.
  for (const [list, before] of [['teams', true], ['teams', false], ['agents', false]]) {
    const desktop = list === 'teams';
    const id = 'policy-' + list + (before ? '-before' : '-during');
    await open(id, 'A failed reread cannot orphan a leave decision or its draft', policyPage, policyField, desktop);
    const path = desktop ? root + language : policy.path;
    const row = desktop ? 'Language' : null;
    const endpoint = `/api/v1/orgs/${org}/${list}`;
    const pair = `[...document.querySelectorAll('${policyField}')].map(el => el.value)`;
    const prompt = `[location.pathname, ${q(selected)}?.innerText ?? null,
      ${dialogs}.map(el => el.querySelector('h2')?.textContent), document.activeElement === ${stay},
      [${stay}, ${leave}].every(b => b && !b.disabled && b.checkVisibility())]`;
    const expected = [path, row, ['Discard unsaved policy changes?'], true, true];
    const other = 'Keep this second line.\n  Exact spacing.';
    if (!desktop) {
      await click(settings);
      await act('history.back()');
    }
    await fill(policyField, policy.draft);
    await fill('[data-testid="team-escalation-policy"] label:nth-of-type(2) textarea', other);
    if (desktop) {
      check('subscribed before Settings', await read("events.has('app.dialogRequested')"), true);
      await act('settingsRequest()');
      await click(preferences);
    }
    if (!before) {
      await click(skills);
      check('focused before failure', await read(prompt), expected);
    }
    const from = ledger.length;
    held.failedRead = endpoint;
    await reconnect();
    delete held.failedRead;
    check('failed list reread', ledger.slice(from).filter(r => r.path === endpoint).map(r => [r.method, r.status]), [['GET', 503]]);
    check('unavailable editor withheld', await read(`[${pair}, !!${policySave}, document.body.textContent.includes('Back to agents')]`),
      [[], false, true]);
    if (before) await click(skills);
    check('operable after failure', await read(prompt), expected);
    await capture(page, id, { theme });
    for (const request of desktop ? ['history.back()', 'connectionRequest()'] : ['history.forward()']) {
      await read(`${leave}?.focus()`);
      await act(request);
      check('refocused after ' + request, await read(prompt), expected);
    }
    await read('arrivals.length = 0');
    if (before && await read(`!!${stay}`)) await click(stay);
    else await escape();
    check('cancel restores Skills focus without replay', await read(`[location.pathname, arrivals, ${dialogs}.length,
      document.activeElement === ${skills}]`), [path, [], 0, true]);
    const recovery = ledger.length;
    await reconnect();
    check('fresh successful read', ledger.slice(recovery).filter(r => r.path === endpoint).map(r => [r.method, r.status]), [['GET', 200]]);
    check('same draft and no deferred action', await read(`[location.pathname, ${pair}, ${dialogs}.length, arrivals]`),
      [path, [policy.draft, other], 0, []]);
    await click(skills);
    check('fresh decision', await read(prompt), expected);
    if (await read(`!!${leave}`)) {
      await click(leave);
      await arrival(root + 'skills');
      await act(desktop ? 'history.go(-3)' : 'history.back()');
      check('only saved pair on return', await read(`[location.pathname, ${pair}, ${dialogs}.length, ${policySave}?.disabled]`),
        [policy.path, ['Escalate «raw» scope changes.', 'Continue «raw» ordinary work.'], 0, true]);
    }
    await finish();
  }

  // A clean Capacity editor makes the policy decision shared. Removing its
  // last dirty owner is not evidence that the user agreed to leave.
  await open('policy-registration-lost', 'Confirmed eligibility loss cancels a shared exit', policyPage, policyField);
  await fill(policyField, policy.draft);
  await act('settingsRequest()');
  await click(capacityRow);
  await click(skills);
  check('only policy blocks the shared exit', await read(labels),
    [`Team escalation policy for lead on This computer · ${org}: unsaved changes`]);
  const teams = `/api/v1/orgs/${org}/teams`;
  const lossStart = ledger.length;
  await read('arrivals.length = 0');
  held.noManager = teams;
  await reconnect();
  delete held.noManager;
  check('received updated teams', ledger.slice(lossStart).filter(r => r.path === teams).map(r => [r.method, r.status]),
    [['GET', 200]]);
  check('no silent departure or stale consent', await read(`[location.pathname, ${q(selected)}?.innerText, arrivals,
    ${dialogs}.length, !!${q(policyField)}, ${q(workers)}?.value, document.activeElement === ${skills}]`),
      [root + capacity, 'Capacity', [], 0, false, '6', true]);
  await reconnect();
  check('renewed eligibility does not resurrect a retired draft', await read(`[location.pathname, ${policy.control}?.value, ${dialogs}.length]`),
    [root + capacity, 'Escalate «raw» scope changes.', 0]);
  await finish();

  await open('policy-forward', 'Forward cannot substitute Agents for Skills', policyPage, policyField);
  await click(settings);
  await click(q('aside a[href$="/agents"]'));
  await act('history.back()');
  await act('history.back()');
  await fill(policyField, policy.draft);
  await act('history.forward()');
  await click(skills);
  await repeat('policy-forward', 'history.forward()', root + general, 'General', policyField, policy.draft);
  await click(leave);
  await arrival(root + 'skills');
  await act('history.go(-2)');
  check('only saved policy on return', await read(`[location.pathname, ${policy.control}?.value, ${dialogs}.length]`),
    [policy.path, 'Escalate «raw» scope changes.', 0]);
  await finish();

  for (const desktop of [true, false]) {
    const id = desktop ? 'policy-back' : 'policy-browser';
    await open(id, 'An otherwise allowed Back cannot dismiss a private exit', policyPage, policyField, desktop);
    // Browser Settings is a real departure. Seed a Forward entry before editing.
    if (!desktop) {
      await click(settings);
      await act('history.back()');
    }
    await fill(policyField, policy.draft);
    if (desktop) {
      await act('settingsRequest()');
      await click(preferences);
    }
    await click(skills);
    const path = desktop ? root + language : policy.path;
    await repeat(id, desktop ? 'history.back()' : 'history.forward()', path, desktop ? 'Language' : null, policyField, policy.draft);
    if (await read(`!!${stay}`)) {
      await click(stay);
      check('Stay cancels and keeps edit', await read(`[location.pathname, ${policy.control}?.value, arrivals, ${dialogs}.length]`),
        [path, policy.draft, [], 0]);
      await click(skills);
      await click(leave);
      await arrival(root + 'skills');
    }
    await finish();
  }

  for (const desktop of [true, false]) {
    const id = desktop ? 'capacity-back' : 'capacity-browser';
    const cedar = '/orgs/cedar/';
    await open(id, 'Back cannot substitute Language for General', language, '.settings-row', desktop, cedar);
    await click(capacityRow);
    await fill(workers, '01');
    await click(generalRow);
    await repeat(id, 'history.back()', cedar + capacity, 'Capacity', workers, '01');
    await click(stay);
    check('Stay retains invalid input', await read(`[location.pathname, ${q(workers)}?.value, arrivals, ${dialogs}.length]`),
      [cedar + capacity, '01', [], 0]);
    await click(generalRow);
    await repeat(id + '-discard', 'history.back()', cedar + capacity, 'Capacity', workers, '01');
    await click(leave);
    await arrival(cedar + general);
    // If the broken exit used Back, another Back would leave the document.
    if (await read("location.pathname === '/orgs/cedar/settings/organization'")) {
      await act('history.back()');
      check('clean Capacity on return', await read(`[location.pathname, ${q(workers)}?.value, ${dialogs}.length]`),
        [cedar + capacity, '6', 0]);
    }
    await finish();
  }

  for (const choice of ['Stay', 'Escape', 'Discard']) {
    const id = 'capacity-connection-' + choice;
    await open(id, 'Connection cannot stack or replace a Capacity exit', general, '.settings-row');
    await click(capacityRow);
    await fill(workers, '01');
    await click(preferences);
    check('subscribed Connection request', await read("events.has('app.dialogRequested')"), true);
    await repeat(id, 'connectionRequest()', root + capacity, 'Capacity', workers, '01');
    if (await read(`${dialogs}.length === 1`)) {
      if (choice === 'Escape') await escape();
      else await click(choice === 'Stay' ? stay : leave);
      if (choice === 'Discard') {
        await arrival(root + language);
        await act('history.back()');
      }
      check('no stale prompt or deferred Connection', await read(`[location.pathname, ${q(workers)}?.value, ${dialogs}.length]`),
        [root + capacity, choice === 'Discard' ? '6' : '01', 0]);
      await act('connectionRequest()');
      if (choice !== 'Discard') await click(button('Discard changes and open Connection'));
      check('fresh Connection', await read(`${dialogs}.map(el => el.dataset.desktopDialog)`), ['connection']);
      await escape();
      check('closed cleanly', await read(`[location.pathname, ${q(workers)}?.value, ${dialogs}.length]`), [root + capacity, '6', 0]);
    }
    await finish();
  }

  for (const hidden of [true, false]) {
    await open(hidden ? 'hidden' : 'foreground', 'Create success opens detail only with Main in front', create, name);
    await fill(name, skill.name);
    await fill('main form label:nth-child(2) input', skill.slug);
    await fill('main form textarea', skill.skill_md_cache);
    await click(q('main form button[type=submit]'));
    check('held create', typeof held.release, 'function');
    check('pending notice before reply', await read(`!!${q('[data-owner-notice=pending]')}`), true);
    if (hidden) {
      await click(settings);
      await route('pending', general, selected);
    }
    held.release();
    check('save settled', await waitTrue(page, `!${q('[data-owner-notice]')}`, 'settlement'), true);
    await pause();
    if (hidden) {
      await route('settled', general, selected);
      await act('history.back()');
    }
    check('one saved detail, no stale gate', await read(`[location.pathname, arrivals.filter(p => p.endsWith('/custom/CS-1')).length,
      !!${q(gate)}, document.querySelector('main').innerText.includes(${JSON.stringify(skill.name)})]`),
      [root + 'skills/custom/CS-1', 1, false, true]);
    await capture(page, hidden ? 'returned' : 'created', { theme });
    await finish([['POST', `/api/v1/orgs/${org}/custom-skills`, { name: skill.name, slug: skill.slug, skill_md: skill.skill_md_cache }]]);
  }
}
