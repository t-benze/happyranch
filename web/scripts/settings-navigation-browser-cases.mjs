/** Compiled W4a routes, with only the desktop facade and HTTP replies simulated. */
export async function runSettingsNavigationCases(h, { org, policy, skill, held, theme }) {
  const { openPage, closePage, beginCase, endCase, evaluate, check, capture, clickSrc, waitTrue, ledger, base } = h;
  const root = `/orgs/${org}/`;
  const create = 'skills/custom/new';
  const general = 'settings/organization';
  const language = 'settings/preferences';
  const name = 'main form input';
  const timeout = '[data-testid="organization-fields"] input[type=number]';
  const selected = '.settings-row[aria-current=page]';
  const gate = '[data-owner-gate]';
  const init = `${h.seedLocale('en')}
    localStorage.setItem('happyranch.theme', ${JSON.stringify(theme)});
    const events = new Map();
    window.arrivals = [];
    navigation.addEventListener('currententrychange', () => arrivals.push(location.pathname));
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
  const open = async (id, title, path, selector) => {
    beginCase(id, title);
    start = ledger.length;
    page = await openPage(base + root + path, { init, width: 1280, height: 820 });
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
