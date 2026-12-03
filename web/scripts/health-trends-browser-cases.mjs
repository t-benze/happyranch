/**
 * THR-408 W2 Health trends line joins and restart evidence, for
 * `w4a-browser-evidence.mjs --slice health-trends` (evidence tooling only; not
 * a required check, not wired into CI).
 *
 * Venue: the real built SPA on the real `/orgs/:slug/health` route, served
 * same-origin next to a synthetic `/api/v1` stub. The page URL's
 * `trendsFixture` selects a bucketed `/metrics/history` body; only this server
 * reads it. Every assertion reads the rendered SVG or inspector text.
 *
 *   HT-SPLIT   24h, 5-min buckets: two adjacent buckets each observe 4 of 5
 *              minute slots, so the collection gap between them may exceed
 *              180s (e.g. 00:03:00 -> 00:06:10). The line must break there;
 *              full and 4/5-next-to-full neighbours (provably <180s) stay joined.
 *   HT-MINUTE  1h, 1-min buckets: one empty minute stays joined (gap provably
 *              <180s), two empty minutes break the line.
 *   HT-RESTART 1h: a restart at a bucket boundary reads previous boot -> new
 *              boot (never new -> new); an in-bucket restart whose first boot
 *              is unknown says so instead of inventing a pair.
 * Each case runs in en and zh-CN at 1440x900 and 390x844, light and dark, with
 * document overflow and percent-sign checks and one screenshot per combination.
 */
const BOOT_A = 'a1a1a1a1-0000-4000-8000-000000000001';
const BOOT_B = 'b2b2b2b2-0000-4000-8000-000000000002';
const BOOT_C = 'c3c3c3c3-0000-4000-8000-000000000003';
const SERIES = ['tasks', 'executor_sessions', 'host_queue', 'run_step_queue', 'jobs'];
const METHODS = ['GET', 'POST', 'PUT', 'PATCH', 'DELETE', 'HEAD', 'OPTIONS', 'BREW'];

/** Bucketed history ending at the current minute; `shape(i)` overrides a bucket. */
function history({ buckets, seconds, shape = () => ({}) }) {
  const until = Math.floor(Date.now() / 60e3) * 60e3;
  const since = until - buckets * seconds * 1e3;
  const slots = seconds / 60;
  const rows = Array.from({ length: buckets }, (_, i) => {
    const o = shape(i);
    const gap = o.gap ?? false;
    const observed = gap ? 0 : (o.observed ?? slots);
    return {
      since: new Date(since + i * seconds * 1e3).toISOString(),
      until: new Date(since + (i + 1) * seconds * 1e3).toISOString(),
      samples: observed, expected_slots: slots, observed_slots: observed, invalid_samples: 0, gap,
      restart: gap ? null : {
        epoch_count: o.epochs ?? 1, unknown_samples: 0, spans_restart: o.spans ?? false, changed_since_previous: o.changed ?? false,
        first_boot_id: o.first === undefined ? (o.boot ?? BOOT_A) : o.first, last_boot_id: o.boot ?? BOOT_A,
        earliest_daemon_started_at: null, latest_daemon_started_at: null,
      },
    };
  });
  const series = Object.fromEntries(SERIES.map((name) => [name, {
    max: rows.map((r, i) => (r.gap ? null : 5 + Math.round(2 * Math.sin(i / 6)))),
    mean: rows.map((r, i) => (r.gap ? null : 4 + Math.round(2 * Math.sin(i / 6)))),
    samples: rows.map((r) => r.samples),
  }]));
  const observed = rows.reduce((n, r) => n + r.observed_slots, 0);
  return {
    mode: 'bucketed', definition_version: 1, since: new Date(since).toISOString(), until: new Date(until).toISOString(), interval: '[since,until)',
    bucket_seconds: seconds, buckets: rows, series,
    coverage: { status: 'observed', legacy_rows_pending: 0, converted_this_request: 0, samples: observed, invalid_samples: 0,
      earliest_observed_at: rows[0].since, latest_observed_at: rows.at(-1).since, expected_slots: buckets * slots, observed_slots: observed,
      missing_slots: buckets * slots - observed, widest_missing_slots: 2, cadence_seconds: 60, basis: 'sampled UTC minute slots; not uptime',
      gaps_may_include_unconverted_legacy: false },
    limitations: [],
  };
}

const FIXTURES = {
  repair: { window: '0', body: () => repairHistory() },
  contrast: { window: '0', body: () => repairHistory() },
  removal: { window: '1', body: () => history({ buckets: 288, seconds: 300 }) },
  // Buckets 10 and 11: 4 of 5 slots each (the 190s split). 9 -> 10 is a full
  // bucket next to a 4/5 one (bound exactly 180s, joined).
  split: { window: '1', body: () => history({ buckets: 288, seconds: 300, shape: (i) => (i === 10 || i === 11 ? { observed: 4 } : {}) }) },
  // Bucket 25 empty (bridged, <180s); 40 and 41 empty (broken).
  minute: { window: '0', body: () => history({ buckets: 60, seconds: 60, shape: (i) => (i === 25 || i === 40 || i === 41 ? { gap: true } : {}) }) },
  // Boundary restart at 30 (A -> B); in-bucket restart at 50 with an unknown first boot.
  restart: { window: '0', body: () => history({ buckets: 60, seconds: 60, shape: (i) => (
    i === 30 ? { boot: BOOT_B, changed: true }
      : i === 50 ? { boot: BOOT_C, first: null, spans: true, epochs: 2 }
        : i > 50 ? { boot: BOOT_C } : i > 30 ? { boot: BOOT_B } : {}) }) },
};

function repairHistory({ pending = 0, unknown = 0, markers = true, buckets = 60, seconds = 60 } = {}) {
  const body = history({ buckets, seconds, shape: i => i === 29 ? { gap: true } : {} });
  for (const [i, bucket] of body.buckets.entries()) if (bucket.restart) {
    Object.assign(bucket.restart, { epoch_count: 0, unknown_samples: bucket.samples,
      first_boot_id: null, last_boot_id: null, inferred_from_uptime: markers && (i === 0 || i === 30) });
  }
  Object.assign(body.coverage, { status: pending ? 'partial' : 'observed', restart_evidence_pending: pending,
    restart_evidence_unavailable: unknown, legacy_json_rows_examined: pending ? 256 : 0 });
  return body;
}

export function createHealthTrendsFixture() {
  function handle(request, response, p, ref) {
    if (p === '/api/v1/metrics/receipts' && ref.searchParams.get('trendsFixture') === 'removal') {
      response.writeHead(200, { 'content-type': 'application/json', 'cache-control': 'no-store' });
      response.end(JSON.stringify({items: [], more_results_available: false, next_cursor: null, source_available: true, observed_at: new Date().toISOString()}));
      return true;
    }
    if (p !== '/api/v1/metrics/history' && p !== '/api/v1/metrics') return false;
    const fixture = FIXTURES[ref.searchParams.get('trendsFixture')];
    const repair = ['repair', 'contrast'].includes(ref.searchParams.get('trendsFixture'));
    if (!fixture || (p === '/api/v1/metrics' && !repair && ref.searchParams.get('trendsFixture') !== 'removal')) return false;
    const state = ref.searchParams.get('repairState') || 'normal';
    if (repair && p === '/api/v1/metrics/history' && state === 'denied') {
      response.writeHead(403, { 'content-type': 'application/json' });
      response.end(JSON.stringify({ detail: 'synthetic denial' }));
      return true;
    }
    response.writeHead(200, { 'content-type': 'application/json', 'cache-control': 'no-store' });
    const now = new Date().toISOString();
    const source = { status: 'fresh', observed_at: now };
    let body = fixture.body();
    if (repair) {
      if (state === 'pending') body = repairHistory({ pending: 333 });
      if (state === 'unknown') body = repairHistory({ unknown: 59, markers: false });
      if (state === 'old') body = history({ buckets: 60, seconds: 60, shape: i => ({ boot: i >= 30 ? BOOT_B : BOOT_A, changed: i === 30 }) });
      if (state === 'empty' || state === 'unavailable') {
        body = history({ buckets: 60, seconds: 60, shape: () => ({ gap: true }) });
        body.coverage.status = state;
        body.coverage.samples = 0;
      }
      if (new URL(request.url, 'http://127.0.0.1').searchParams.get('buckets') === '288') {
        body = repairHistory({ pending: 2000, markers: false, buckets: 288, seconds: 300 });
      }
    }
    const payload = JSON.stringify(p === '/api/v1/metrics' ? {
      as_of: now, uptime_seconds: 100, boot_id: BOOT_A, daemon_started_at: now,
      tasks: { pending_and_in_flight: 3 }, jobs_in_flight: 0, executor_sessions_active: 2, run_step_queue_depth: 1,
      loops: {}, http: repair ? Object.fromEntries(METHODS.map(method => [`${method} /synthetic/${method.toLowerCase()}`, {count: 1, p50: .01, p95: .02, max: .03}])) : {}, sources: Object.fromEntries(['tasks', 'jobs', 'executor_sessions', 'host_admission', 'host_residue', 'host_receipts', 'loops', 'http', 'run_step_queue', 'backend_probe'].map(k => [k, source])),
      persistence: { status: 'fresh', last_success_at: now, failures_total: 0 },
      host_sessions: { wired: true, backend: { name: 'synthetic', healthy: true, version: '1', probed_at: 0, capabilities: {} },
        admission: repair ? { active: 1, cap: 1, queue_depth: 2, oldest_wait_seconds: 12,
          head_stall_reason: state === 'null' ? null : state === 'gate' ? 'synthetic_pressure' : state === 'code' ? 'unknown_synthetic_code' : 'capacity_full', shutdown: false }
          : { active: 2, cap: 4, queue_depth: 0, oldest_wait_seconds: 0, head_stall_reason: null, shutdown: false },
        residue: { admission_blocked: true, block_reason: 'evidence_pending', survivors_count: 1,
          cleanup_recovery: {state:'publishing_evidence', outstanding_count:2, cause_count:1, last_checked_at:now, next_check_at:null, reason:'evidence_pending', host_cause:null} },
        receipts: { published_total: 0, window_size: 0, observed_at: now, by_terminal_reason: {}, by_cleanup_status: {}, cleanup_duration_seconds: { max: null, last: null }, quiescent_count: 0, with_residue_count: 0 } },
      // An older daemon's extra fields must be ignored by a newer bundle.
      ...(!repair ? { launch_attempts: { source_available: true, counts: { eligible: 4, started: 3, failed_before_start: 1, unresolved: 2, failure_after_start: 1 }, not_measured: 0, observed_at: now } } : {}),
    } : body);
    if (repair && state === 'loading' && p === '/api/v1/metrics/history') setTimeout(() => response.end(payload), 4000);
    else response.end(payload);
    return true;
  }
  return { handle };
}

/** In-page: is bucket `a`'s point on the same polyline as bucket `b`'s (tasks chart)? */
const joinedExpr = (chartLabel, a, b) => `(() => {
  const slider = [...document.querySelectorAll('[role="slider"]')].find((el) => el.getAttribute('aria-label') === ${JSON.stringify(chartLabel)});
  const svg = slider && slider.querySelector('svg');
  if (!svg) return 'no-chart';
  const xs = [...svg.querySelectorAll('circle')].filter((c) => c.getAttribute('r') !== '4.5').map((c) => Number(c.getAttribute('cx')).toFixed(1));
  const lines = [...svg.querySelectorAll('polyline')].map((l) => l.getAttribute('points').split(' ').map((pt) => pt.split(',')[0]));
  const valued = ${JSON.stringify([a, b])}.map((i) => xs[window.__htValuedIndex(i)]);
  if (valued.some((v) => v === undefined)) return 'no-point';
  return lines.some((pts) => pts.includes(valued[0]) && pts.includes(valued[1]));
})()`;

export async function runHealthTrendsCases(h, { org, only = '' }) {
  const { cdp, openPage, closePage, capture, check, beginCase, endCase, evaluate, waitTrue, base, tr, crossTabSwitch, ledger } = h;
  const press = async (page, key, code, vk) => {
    for (const type of ['keyDown', 'keyUp']) await cdp.send('Input.dispatchKeyEvent', { type, key, code, windowsVirtualKeyCode: vk }, page.sessionId);
  };
  const short = (id) => id.slice(0, 8);
  const seed = (locale, theme, window) => `try { localStorage.setItem('happyranch.ui.locale', ${JSON.stringify(locale)}); localStorage.setItem('happyranch.theme', ${JSON.stringify(theme)}); localStorage.setItem('hr-health-window', ${JSON.stringify(window)}); } catch (e) {}`;
  const cases = [
    ['HT-PR2', 'repair', 'capacity, uptime evidence, incomplete ranges and HTTP method contrast'],
    ['HT-MARKER', 'repair', 'base/candidate inferred marker and pending-text regression proof'],
    ['HT-CONTRAST', 'contrast', 'all HTTP method badges in both themes, base/candidate measurement'],
    ['HT-REMOVAL', 'removal', 'obsolete drawer URLs and cleanup in Work now'],
    ['HT-SPLIT', 'split', 'line breaks across a possibly >180s gap split between adjacent 4/5-slot buckets'],
    ['HT-MINUTE', 'minute', 'one empty minute joined (<180s provable); two empty minutes broken'],
    ['HT-RESTART', 'restart', 'boundary restart reads previous boot -> new boot; unknown first boot is not a pair'],
  ].filter(([id]) => !only || only.split(',').includes(id));

  for (const [id, name, title] of cases) {
    beginCase(id, title);
    const gaps = FIXTURES[name].body().buckets.map((b) => b.gap);
    for (const locale of ['en', 'zh-CN']) for (const theme of ['light', 'dark']) for (const [width, height] of [[1440, 900], [390, 844]]) {
      const tag = `${locale}-${theme}-${width}`;
      const page = await openPage(`${base}/orgs/${org}/health?trendsFixture=${name}${name === 'removal' ? '&evidence=unresolved&evidenceOrg=synthetic' : ''}`, { init: seed(locale, theme, FIXTURES[name].window), width, height });
      const chartLabel = tr(locale, 'health.trends.chartLabel', { series: tr(locale, 'health.metric.tasks') });
      await evaluate(page, `(() => { const gaps = ${JSON.stringify(gaps)}; window.__htValuedIndex = (i) => gaps.slice(0, i).filter((g) => !g).length; return true; })()`);
      check(`${tag} chart rendered`, await waitTrue(page, `(() => { const s = [...document.querySelectorAll('[role="slider"]')].find((el) => el.getAttribute('aria-label') === ${JSON.stringify(chartLabel)}); return !!s && !!s.querySelector('svg polyline'); })()`, 'tasks chart'), true);
      if (name === 'repair' || name === 'contrast') {
        const context = `document.getElementById('health-context-title').closest('section')`;
        const work = `document.getElementById('health-work-title').closest('section')`;
        if (name === 'repair') {
          check(`${tag} C5 localized capacity reason`, await evaluate(page, `${work}.textContent.includes(${JSON.stringify(tr(locale, 'health.work.capacityFull'))})`), true);
          await evaluate(page, `${work}.scrollIntoView({block:'center'})`);
          await capture(page, `pr2-capacity-${tag}`, {locale, theme, viewport:`${width}x${height}`});
          check(`${tag} R2-R5/R11 context counts two inferred buckets`, await evaluate(page, `${context}.textContent.includes(${JSON.stringify(tr(locale, 'health.coverage.restarts', {count:2}))})`), true);
          await evaluate(page, `(() => { const slider=[...document.querySelectorAll('[role="slider"]')].find(el=>el.getAttribute('aria-label')===${JSON.stringify(chartLabel)}); slider.scrollIntoView({block:'center'}); slider.focus(); })()`);
          await press(page, 'Home', 'Home', 36);
          const inspector = `document.querySelector('section[aria-labelledby="health-inspector-title"]')`;
          check(`${tag} R11 first-bucket inspector inferred`, await waitTrue(page, `${inspector}?.textContent.includes(${JSON.stringify(tr(locale, 'health.trends.inspect.restartInferred'))})`, 'inferred inspector', id === 'HT-MARKER' ? 1000 : 15000), true);
          await evaluate(page, `${inspector}.scrollIntoView({block:'center'})`);
          await capture(page, `pr2-inferred-${tag}`, {locale, theme, viewport:`${width}x${height}`});
        }
        if (id === 'HT-MARKER') {
          await closePage(page);
          const pendingPage = await openPage(`${base}/orgs/${org}/health?trendsFixture=repair&repairState=pending`, {init:seed(locale,theme,'0'),width,height});
          await waitTrue(pendingPage, `!!document.querySelector('[role="slider"] svg')`, 'pending gauges');
          check(`${tag} R10/R16 pending text without erasing gauges`, await evaluate(pendingPage, `${context}.textContent.includes(${JSON.stringify(tr(locale,'health.coverage.restartPending',{count:333}))}) && !!document.querySelector('[role="slider"] svg polyline')`), true);
          await closePage(pendingPage);
          continue;
        }
        // Measure actual sRGB pixels, including alpha composition through ancestors.
        const measurements = await evaluate(page, `(() => {
          const canvas=document.createElement('canvas'); canvas.width=canvas.height=1;
          const ctx=canvas.getContext('2d',{willReadFrequently:true});
          const rgba=color=>{ctx.clearRect(0,0,1,1);ctx.fillStyle=color;ctx.fillRect(0,0,1,1);return [...ctx.getImageData(0,0,1,1).data].map(v=>v/255);};
          const over=(a,b)=>a.slice(0,3).map((v,i)=>v*a[3]+b[i]*(1-a[3]));
          const lum=c=>c.map(v=>v<=.04045?v/12.92:((v+.055)/1.055)**2.4).reduce((n,v,i)=>n+v*[.2126,.7152,.0722][i],0);
          return ${JSON.stringify(METHODS)}.map(method=>{
            const el=[...document.querySelectorAll('table span')].find(el=>el.textContent===method);
            if(!el)return {method,ratio:0,error:'missing badge'};
            let bg=[1,1,1]; const ancestors=[]; for(let p=el;p;p=p.parentElement)ancestors.unshift(p);
            for(const p of ancestors)bg=over(rgba(getComputedStyle(p).backgroundColor),bg);
            const style=getComputedStyle(el),fg=over(rgba(style.color),bg),a=lum(fg),b=lum(bg);
            return {method,ratio:(Math.max(a,b)+.05)/(Math.min(a,b)+.05),color:style.color,background:style.backgroundColor,foreground:fg,composedBackground:bg,fontSize:style.fontSize};
          });
        })()`);
        for (const measurement of measurements) check(`${tag} U1 contrast ${JSON.stringify(measurement)}`, measurement.ratio >= 4.5, true);
        await evaluate(page, `[...document.querySelectorAll('table span')].find(el=>el.textContent==='GET').closest('table').scrollIntoView({block:'start'})`);
        await capture(page, `pr2-methods-${tag}`, {locale, theme, viewport:`${width}x${height}`});
        check(`${tag} U2 no overflow`, await evaluate(page, 'document.scrollingElement.scrollWidth <= document.scrollingElement.clientWidth'), true);
        if (name === 'contrast') {
          await closePage(page);
          continue;
        }
        // Locale switching preserves the selected interval/control and adds no traffic.
        await evaluate(page, `(() => { const s=[...document.querySelectorAll('[role="slider"]')].find(el=>el.getAttribute('aria-label')===${JSON.stringify(chartLabel)}); s.focus(); window.pr2Slider=s; window.pr2Value=s.getAttribute('aria-valuenow'); })()`);
        const from = ledger.length;
        const nextLocale = locale === 'en' ? 'zh-CN' : 'en';
        const { localeEnd } = await crossTabSwitch(page, nextLocale);
        check(`${tag} U2 locale has no API traffic`, ledger.slice(from, localeEnd), []);
        check(`${tag} U2 focus and interval survive locale`, await evaluate(page, `document.activeElement===window.pr2Slider && window.pr2Slider.getAttribute('aria-valuenow')===window.pr2Value`), true);
        const choose24 = `(() => { const b=[...document.querySelectorAll('[role="radio"]')].find(el=>el.textContent.includes(${JSON.stringify(tr(nextLocale,'health.window.24h'))})); b.click(); })()`;
        await evaluate(page, choose24);
        check(`${tag} R16 new 24h range has pending text, no previous markers`, await waitTrue(page, `${context}.textContent.includes(${JSON.stringify(tr(nextLocale,'health.coverage.restartPending',{count:2000}))}) && !${context}.textContent.includes(${JSON.stringify(tr(nextLocale,'health.coverage.restarts',{count:2}))})`, 'range-scoped pending'), true);
        await closePage(page);
        // Old/null/gate codes plus loading, empty, unavailable, denial and unknown evidence.
        for (const state of ['null','gate','code','pending','unknown','old','loading','empty','unavailable','denied']) {
          const other = await openPage(`${base}/orgs/${org}/health?trendsFixture=repair&repairState=${state}`, {init:seed(locale,theme,'0'),width,height});
          await waitTrue(other, `!!document.getElementById('health-work-title')`, 'Health state');
          if (['null','gate','code'].includes(state)) {
            const expected = state === 'null' ? tr(locale,'health.work.headNone') : state === 'gate' ? 'synthetic_pressure' : 'unknown_synthetic_code';
            check(`${tag} C5 ${state} preserved`, await waitTrue(other, `${work}.textContent.includes(${JSON.stringify(expected)})`, state), true);
          } else if (state === 'old') {
            check(`${tag} R10 old optional fields absent`, await waitTrue(other, `${context}.textContent.includes(${JSON.stringify(tr(locale,'health.coverage.restarts',{count:1}))})`, 'old explicit restart'), true);
          } else {
            const expected = state === 'pending' ? tr(locale,'health.coverage.restartPending',{count:333})
              : state === 'unknown' ? tr(locale,'health.coverage.restartIncomplete')
                : state === 'loading' ? tr(locale,'health.context.windowPending',{window:tr(locale,'health.window.1h')})
                  : state === 'empty' ? tr(locale,'health.coverage.empty')
                    : state === 'denied' ? tr(locale,'health.trends.error') : tr(locale,'health.coverage.unavailable');
            check(`${tag} R10/R16 ${state} honest text`, await waitTrue(other, `document.querySelector('main').textContent.includes(${JSON.stringify(expected)})`, state), true);
            check(`${tag} ${state} no unqualified absence`, await evaluate(other, `!${context}.textContent.includes(${JSON.stringify(tr(locale,'health.coverage.noRestarts'))})`), true);
          }
          await closePage(other);
        }
        continue;
      }
      if (name === 'removal') {
        check(`${tag} obsolete bookmarked drawer opens plain Health`, await evaluate(page, `!document.querySelector('[role="dialog"]') && !new URL(location.href).searchParams.has('evidence')`), true);
        check(`${tag} retired investigation and launch series absent`, await evaluate(page, `!document.getElementById('health-investigation-title') && document.querySelectorAll('[role="slider"]').length === 5`), true);
        check(`${tag} Cleanup inside Work now`, await evaluate(page, `document.getElementById('health-work-title').closest('section').textContent.includes(${JSON.stringify(tr(locale, 'health.work.cleanup'))})`), true);
        check(`${tag} cleanup source freshness and reason`, await evaluate(page, `(() => { const text=document.getElementById('health-work-title').closest('section').textContent; return text.includes('evidence_pending') && text.includes(${JSON.stringify(tr(locale, 'health.freshness.fresh'))}); })()`), true);
        check(`${tag} no overflow`, await evaluate(page, 'document.scrollingElement.scrollWidth <= document.scrollingElement.clientWidth'), true);
        await capture(page, `health-removal-top-${tag}`, {locale, theme, viewport:`${width}x${height}`});
        await evaluate(page, `document.getElementById('health-work-title').scrollIntoView({block:'start'})`);
        await capture(page, `health-removal-work-${tag}`, {locale, theme, viewport:`${width}x${height}`});
        await evaluate(page, `document.querySelector('[data-return-id="health-ev-trigger-receipts"]').click()`);
        check(`${tag} retained receipt drawer opens`, await waitTrue(page, `!!document.querySelector('[role="dialog"]') && document.querySelector('[role="dialog"]').textContent.includes(${JSON.stringify(tr(locale, 'health.ev.rc.empty'))})`, 'receipt drawer'), true);
        await evaluate(page, `(() => { const b=[...document.querySelectorAll('[role="dialog"] button')].find(b=>b.textContent===${JSON.stringify(tr(locale,'health.ev.close'))}); b.click(); })()`);
        check(`${tag} receipt close restores opener focus`, await waitTrue(page, `!document.querySelector('[role="dialog"]') && document.activeElement?.getAttribute('data-return-id') === 'health-ev-trigger-receipts'`, 'receipt close focus'), true);
        await closePage(page);
        const restoredURL = `${base}/orgs/${org}/health?trendsFixture=removal`;
        const restored = await openPage(restoredURL, { init: seed(locale, theme, '1') + `sessionStorage.setItem('hr-health-return', JSON.stringify({href:${JSON.stringify(`/orgs/${org}/health?trendsFixture=removal`)},view:{kind:'failed_before_start',org:'synthetic',cursors:[null],page:0,epoch:1},selectedAt:null,pageScroll:0,listScroll:0,focus:null}));`, width, height });
        await waitTrue(restored, `!!document.getElementById('health-work-title')`, 'restored Health');
        check(`${tag} obsolete restored drawer opens plain Health`, await evaluate(restored, `!document.querySelector('[role="dialog"]') && !!document.getElementById('health-work-title')`), true);
        await closePage(restored);
        continue;
      }
      const joined = (a, b) => evaluate(page, joinedExpr(chartLabel, a, b));
      if (name === 'split') {
        check(`${tag} F1 4/5 -> 4/5 buckets (gap may exceed 180s) not joined`, await joined(10, 11), false);
        check(`${tag} control: full -> 4/5 bucket (bound 180s) joined`, await joined(9, 10), true);
        check(`${tag} control: full -> full joined`, await joined(12, 13), true);
      } else if (name === 'minute') {
        check(`${tag} single empty minute bridged (gap provably <180s)`, await joined(24, 26), true);
        check(`${tag} two empty minutes broken`, await joined(39, 42), false);
      } else {
        check(`${tag} line not joined across the boundary restart`, await joined(29, 30), false);
        const select = async (index) => {
          await evaluate(page, `(() => { const s = [...document.querySelectorAll('[role="slider"]')].find((el) => el.getAttribute('aria-label') === ${JSON.stringify(chartLabel)}); s.scrollIntoView({ block: 'center' }); s.focus(); return true; })()`);
          await press(page, 'End', 'End', 35);
          for (let i = 59; i > index; i -= 1) await press(page, 'ArrowLeft', 'ArrowLeft', 37);
        };
        const restartText = `(() => { const section = document.querySelector('section[aria-labelledby="health-inspector-title"]'); const dt = section && [...section.querySelectorAll('dt')].find((d) => d.textContent === ${JSON.stringify(tr(locale, 'health.trends.inspect.restart'))}); return dt ? dt.nextElementSibling.textContent : null; })()`;
        await select(30);
        const boundary = await evaluate(page, restartText);
        check(`${tag} F2 boundary restart previous -> new boot`, boundary?.includes(tr(locale, 'health.trends.inspect.restartExplicit', { from: short(BOOT_A), to: short(BOOT_B), count: 1 })), true);
        check(`${tag} F2 never new -> new`, boundary?.includes(`${short(BOOT_B)} → ${short(BOOT_B)}`), false);
        await evaluate(page, `(() => { const section = document.querySelector('section[aria-labelledby="health-inspector-title"]'); section.scrollIntoView({ block: 'center' }); return true; })()`);
        await capture(page, `ht-restart-boundary-${tag}`, { locale, theme, viewport: `${width}x${height}`, fixture: name });
        await select(50);
        const unknown = await evaluate(page, restartText);
        check(`${tag} F2 unknown first boot uses non-transition wording`, unknown?.includes(tr(locale, 'health.trends.inspect.restartExplicitNoPair', { to: short(BOOT_C), count: 2 })), true);
        check(`${tag} F2 unknown first boot shows no arrow`, unknown?.includes('→'), false);
      }
      check(`${tag} no document horizontal overflow`, await evaluate(page, 'document.scrollingElement.scrollWidth <= document.scrollingElement.clientWidth'), true);
      check(`${tag} no percent text`, await evaluate(page, `document.querySelector('main').innerText.includes('%')`), false);
      if (name !== 'restart') {
        // Select the bucket under test so the inspector shows its slot coverage.
        await evaluate(page, `(() => { const s = [...document.querySelectorAll('[role="slider"]')].find((el) => el.getAttribute('aria-label') === ${JSON.stringify(chartLabel)}); s.focus(); return true; })()`);
        await press(page, 'Home', 'Home', 36);
        for (let i = 0; i < (name === 'split' ? 10 : 25); i += 1) await press(page, 'ArrowRight', 'ArrowRight', 39);
        await evaluate(page, `(() => { const s = [...document.querySelectorAll('[role="slider"]')].find((el) => el.getAttribute('aria-label') === ${JSON.stringify(chartLabel)}); s.closest('figure').scrollIntoView({ block: 'start' }); return true; })()`);
        await capture(page, `ht-${name}-${tag}`, { locale, theme, viewport: `${width}x${height}`, fixture: name });
      }
      await closePage(page);
    }
    endCase();
  }
}
