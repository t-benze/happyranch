/** D34 paging on the shipping routed app/provider; synthetic HTTP, no daemon. */
export async function runWorkflowViewCases(h, { org, fixture: f, selected }) {
  const { openPage, closePage, evaluate, waitTrue, clickSrc, capture, check, beginCase, endCase, base, tr, seedLocale, ledger } = h;
  const quote = JSON.stringify;
  const button = label => `[...document.querySelectorAll('main button')].find(b => b.textContent.trim() === ${quote(label)})`;
  const runLink = id => `document.querySelector('main a[href$="/workflows/runs/${id}"]')`;
  // A controlled failure on page two must disappear with the whole list on access loss.
  const tail = f.seed.paging.last.runs[0];
  Object.assign(tail, {state:'finished', progress:null, terminal_outcome:'failed', hold:null, active_visit_id:null,
    cancellation:{origin:'source_terminal',step_task_id:'TASK-933',reason:'Shutdown unconfirmed',cleanup:'pending',timing_uncertain:false}});
  const dark = selected.endsWith('-dark');
  const suffix = dark ? '-dark' : '';
  const init = locale => seedLocale(locale) + (dark ? "\nlocalStorage.setItem('happyranch.theme','dark');" : '');
  const firstId = f.seed.paging.first.runs[0].id;
  const lastId = f.seed.paging.last.runs[0].id;
  // Each collapsed card already links from its header. Check the View run link inside its history too.
  const toggles = "[...document.querySelectorAll('main h3 button[aria-expanded]')]";
  const toggleFor = run => `${toggles}.find(b => b.textContent.match(/RUN-\\d+/)?.[0] === ${quote(run.display_id)})`;
  const firstCard = toggleFor(f.seed.paging.first.runs[0]);
  const lastCard = toggleFor(f.seed.paging.last.runs[0]);
  const allCards = `Boolean(${firstCard}) && Boolean(${lastCard}) && ${toggles}.length === 33`;
  const taskUnavailable = locale => `document.body.textContent.includes(${quote(tr(locale,'taskRuns.unavailableTitle'))}) && document.body.textContent.includes(${quote(tr(locale,'taskRuns.unavailableTask'))})`;
  const noCards = `${toggles}.length === 0 && !${runLink(firstId)} && !${runLink(lastId)}`;
  for (const locale of ['en', 'zh-CN']) for (const width of [390, 1024, 1440]) {
    if (selected !== 'W08' && selected !== `W08-${locale}-${width}${suffix}`) continue;
    // THR-424 v4 removed the Workflows Runs list sub-tab; paging/refusal is
    // covered on the task page, its only remaining run-history surface.
    for (const surface of ['task']) {
      beginCase(`W08-${surface}-${locale}-${width}${suffix}`, 'fresh cursor pages, restart and access refusal');
      f.reset();
      const reason = quote(locale === 'zh-CN' ? '未确认关闭' : 'Shutdown unconfirmed');
      const onTail = `${lastCard}?.closest('section').innerText.includes(${reason})`;
      const hidden = `!document.querySelector('main').textContent.includes(${reason})`;
      const from = ledger.length;
      const route = `tasks/${f.seed.paging.task.id}`;
      let page = await openPage(`${base}/orgs/${org}/${route}`, { width, height: width === 390 ? 844 : 900, init: init(locale) });
      check('first page mounted', await waitTrue(page, `Boolean(${firstCard})`, 'first page'), true);
      if (surface === 'task') {
        check('all task pages grouped together', await waitTrue(page, allCards, 'all grouped pages'), true);
        check('page two shows shutdown reason', await waitTrue(page, onTail, 'tail failure'), true);
        check('task cursor GET carries original cursor', ledger.slice(from).some(r => r.path.endsWith('/sequential-workflows') && r.search.includes('cursor=')), true);
        const toggle = "document.querySelector('main h3 button[aria-expanded]')";
        const geometry = await evaluate(page, `(() => { const el=${toggle}; el.scrollIntoView({block:'center'}); el.focus(); const r=el.getBoundingClientRect(); return {bounds:r.left>=0&&r.right<=innerWidth+1,focus:document.activeElement===el,overflow:document.documentElement.scrollWidth>innerWidth+1}; })()`);
        check('group collapse reachable/focused/no overflow', geometry, {bounds:true,focus:true,overflow:false});
        // Separate user interactions so the second click sees the first committed expansion.
        for (const [card, id] of [[firstCard, firstId], [lastCard, lastId]]) {
          if (await evaluate(page, `${card}.getAttribute('aria-expanded') === 'false'`)) await clickSrc(page, card);
          const history = `document.getElementById(${card}.getAttribute('aria-controls'))`;
          check('expanded history links to '+id, await waitTrue(page,
            `${card}.getAttribute('aria-expanded') === 'true' && Boolean(${history}?.querySelector('a[href$="/workflows/runs/${id}"]')?.getClientRects().length)`,
            'history link'), true);
        }
        check('expanded first and last cards link to their runs', await waitTrue(page, `Boolean(${runLink(firstId)}) && Boolean(${runLink(lastId)}) && ${firstCard}.getAttribute('aria-expanded') === 'true' && ${lastCard}.getAttribute('aria-expanded') === 'true'`, 'expanded run links'), true);
        await evaluate(page, `${lastCard}.closest('section').scrollIntoView({block:'center'})`);
        await capture(page, `views-task-all-${locale}-${width}${suffix}`, {locale,width,state:'all pages grouped',surface});
        await closePage(page); f.reset(); f.setRead('denied-last');
        page = await openPage(`${base}/orgs/${org}/${route}`, {width,height:width===390?844:900,init:init(locale)});
        check('later page access denial discards every group', await waitTrue(page, `${taskUnavailable(locale)} && ${noCards}`, 'grouped later denial'), true);
        await capture(page, `views-task-denied-${locale}-${width}${suffix}`, {locale,width,state:'later page denied',surface});
        check('denial clears page two failure', await evaluate(page, hidden), true);
        const retryStart = ledger.length;
        f.setRead('ok'); await clickSrc(page, button(tr(locale,'taskRuns.retry')));
        check('read Retry restarts all pages', await waitTrue(page, `${allCards} && !document.body.textContent.includes(${quote(tr(locale,'taskRuns.unavailableTitle'))})`, 'grouped retry'), true);
        check('restored page two failure', await waitTrue(page, onTail, 'restored failure'), true);
        check('restarts without cursor',ledger.slice(retryStart).filter(r=>r.path.endsWith('/sequential-workflows'))[0]?.search.includes('cursor='),false);
        await closePage(page); f.reset(); f.setRead('hold-last');
        page = await openPage(`${base}/orgs/${org}/${route}`, {width,height:width===390?844:900,init:init(locale)});
        await waitTrue(page, `document.body.textContent.includes(${quote(tr(locale,'taskRuns.loading'))})`, 'grouped loading');
        f.setRead('denied');
        await evaluate(page, "history.pushState({}, '', '/orgs/workflow-other/tasks/" + f.seed.paging.task.id + "'); window.dispatchEvent(new PopStateEvent('popstate'));");
        await waitTrue(page, taskUnavailable(locale), 'other org task denied');
        f.releaseReads();
        await new Promise(resolve => setTimeout(resolve, 150));
        check('late prior-org task pages stay hidden', await waitTrue(page, `${noCards} && ${taskUnavailable(locale)}`, 'task late fence'), true);
        check('late response cannot restore failure', await evaluate(page, hidden), true);
        await capture(page, `views-task-late-${locale}-${width}${suffix}`, {locale,width,surface,state:'late response'});
        await closePage(page); endCase();
      }
    }
  }
}
