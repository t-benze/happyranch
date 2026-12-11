/** D34 paging on the shipping routed app/provider; synthetic HTTP, no daemon. */
export async function runWorkflowViewCases(h, { org, fixture: f, selected }) {
  const { openPage, closePage, evaluate, waitTrue, clickSrc, capture, check, beginCase, endCase, base, tr, seedLocale, ledger } = h;
  const quote = JSON.stringify;
  const button = label => `[...document.querySelectorAll('main button')].find(b => b.textContent.trim() === ${quote(label)})`;
  const runLink = id => `document.querySelector('main a[href$="/workflows/runs/${id}"]')`;
  const firstId = f.seed.paging.first.runs[0].id;
  const lastId = f.seed.paging.last.runs[0].id;
  for (const locale of ['en', 'zh-CN']) for (const width of [390, 1440]) {
    if (selected !== 'W08' && selected !== `W08-${locale}-${width}`) continue;
    for (const surface of ['runs', 'task']) {
      beginCase(`W08-${surface}-${locale}-${width}`, 'fresh cursor pages, restart and access refusal');
      f.reset();
      const from = ledger.length;
      const route = surface === 'runs' ? 'workflows/runs' : `tasks/${f.seed.paging.task.id}`;
      let page = await openPage(`${base}/orgs/${org}/${route}`, { width, height: width === 390 ? 844 : 900, init: seedLocale(locale) });
      check('first page mounted', await waitTrue(page, `Boolean(${runLink(firstId)})`, 'first page'), true);
      if (surface === 'task') {
        check('all task pages grouped together', await waitTrue(page, `Boolean(${runLink(lastId)}) && document.querySelectorAll('main h3 button[aria-expanded]').length === 33`, 'all grouped pages'), true);
        check('task cursor GET carries original cursor', ledger.slice(from).some(r => r.path.endsWith('/sequential-workflows') && r.search.includes('cursor=')), true);
        const toggle = "document.querySelector('main h3 button[aria-expanded]')";
        const geometry = await evaluate(page, `(() => { const el=${toggle}; el.scrollIntoView({block:'center'}); el.focus(); const r=el.getBoundingClientRect(); return {bounds:r.left>=0&&r.right<=innerWidth+1,focus:document.activeElement===el,overflow:document.documentElement.scrollWidth>innerWidth+1}; })()`);
        check('group collapse reachable/focused/no overflow', geometry, {bounds:true,focus:true,overflow:false});
        await capture(page, `views-task-all-${locale}-${width}`, {locale,width,state:'all pages grouped',surface});
        await closePage(page); f.reset(); f.setRead('denied-last');
        page = await openPage(`${base}/orgs/${org}/${route}`, {width,height:width===390?844:900,init:seedLocale(locale)});
        check('later page access denial discards every group', await waitTrue(page, `document.body.textContent.includes(${quote(tr(locale,'taskRuns.unavailable'))}) && !${runLink(firstId)} && !${runLink(lastId)}`, 'grouped later denial'), true);
        await capture(page, `views-task-denied-${locale}-${width}`, {locale,width,state:'later page denied',surface});
        f.setRead('ok'); await clickSrc(page, button(tr(locale,'taskRuns.retry')));
        check('read Retry restarts all pages', await waitTrue(page, `Boolean(${runLink(firstId)}) && Boolean(${runLink(lastId)})`, 'grouped retry'), true);
        await closePage(page); f.reset(); f.setRead('hold-last');
        page = await openPage(`${base}/orgs/${org}/${route}`, {width,height:width===390?844:900,init:seedLocale(locale)});
        await waitTrue(page, `document.body.textContent.includes(${quote(tr(locale,'taskRuns.loading'))})`, 'grouped loading');
        f.setRead('denied');
        await evaluate(page, "history.pushState({}, '', '/orgs/workflow-other/tasks/" + f.seed.paging.task.id + "'); window.dispatchEvent(new PopStateEvent('popstate'));");
        await waitTrue(page, `document.body.textContent.includes(${quote(tr(locale,'taskRuns.unavailable'))})`, 'other org task denied');
        f.releaseReads();
        check('late prior-org task pages stay hidden', await waitTrue(page, `!${runLink(firstId)} && !${runLink(lastId)} && document.body.textContent.includes(${quote(tr(locale,'taskRuns.unavailable'))})`, 'task late fence'), true);
        await capture(page, `views-task-late-${locale}-${width}`, {locale,width,surface,state:'late response'});
        await closePage(page); endCase(); continue;
      }

      const next = button(tr(locale, 'seqwf.page.next'));
      const refresh = button(tr(locale, 'seqwf.page.refresh'));
      if (!await waitTrue(page, `Boolean(${next})`, 'D34 next navigation')) throw new Error('D34 next navigation missing');
      for (const state of ['first', 'last']) {
        if (state === 'last') {
          await clickSrc(page, next);
          check('next page mounted', await waitTrue(page, `Boolean(${runLink(lastId)}) && !${runLink(firstId)}`, 'last page'), true);
          check('last page has no next', await evaluate(page, `!${next}`), true);
        }
        const control = state === 'first' ? next : refresh;
        const geometry = await evaluate(page, `(() => { const el=${control}; el.scrollIntoView({block:'center'}); el.focus(); const r=el.getBoundingClientRect(); return {bounds:r.left>=0&&r.right<=innerWidth+1&&r.top>=0&&r.bottom<=innerHeight+1,focus:document.activeElement===el,overflow:document.documentElement.scrollWidth>innerWidth+1}; })()`);
        check('paging control reachable/focused/no document overflow', geometry, { bounds: true, focus: true, overflow: false });
        await capture(page, `views-${surface}-${state}-${locale}-${width}`, { locale, width, state, surface });
      }
      check('next request carries cursor', ledger.slice(from).some(r => r.url?.includes('cursor=') || r.query?.cursor || r.search?.includes('cursor=')), true);
      await clickSrc(page, refresh);
      check('refresh restarts first page', await waitTrue(page, `Boolean(${runLink(firstId)}) && !${runLink(lastId)}`, 'refreshed first'), true);
      f.setRead('denied'); await clickSrc(page, next);
      check('later page rechecks access and hides content', await waitTrue(page, `document.body.textContent.includes(${quote(tr(locale, surface === 'task' ? 'seqwf.banner.denied' : 'seqwf.denied'))}) && !${runLink(firstId)} && !${runLink(lastId)}`, 'later access denial'), true);
      await capture(page, `views-${surface}-denied-${locale}-${width}`, { locale, width, surface });
      if (surface === 'runs') {
        await closePage(page);
        f.reset();
        page = await openPage(`${base}/orgs/${org}/workflows/runs`, { width, height: width === 390 ? 844 : 900, init: seedLocale(locale) });
        check('first page available for late-response case', await waitTrue(page, `Boolean(${runLink(firstId)})`, 'reopened first page'), true);
        f.setRead('hold'); await clickSrc(page, next);
        await waitTrue(page, `!${runLink(firstId)}`, 'next pending');
        for (let i=0;i<250 && !f.heldReadCount();i++) await new Promise(resolve => setTimeout(resolve,20));
        check('prior-org page response actually held',f.heldReadCount(),1);
        f.setRead('denied');
        await evaluate(page, `(() => { history.pushState({}, '', '/orgs/workflow-other/workflows/runs'); window.dispatchEvent(new PopStateEvent('popstate')); })()`);
        await waitTrue(page, `document.body.textContent.includes(${quote(tr(locale, 'seqwf.denied'))})`, 'other org denied');
        f.releaseReads();
        await new Promise(resolve => setTimeout(resolve, 150));
        check('late prior-org page cannot restore denied data', await evaluate(page, `!${runLink(firstId)} && !${runLink(lastId)} && document.body.textContent.includes(${quote(tr(locale, 'seqwf.denied'))})`), true);
      }
      await closePage(page); endCase();
    }
  }
}
