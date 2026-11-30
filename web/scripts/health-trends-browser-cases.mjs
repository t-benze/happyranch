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
const SERIES = ['tasks', 'executor_sessions', 'host_queue', 'run_step_queue', 'jobs', 'launch_failed_before_start'];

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

export function createHealthTrendsFixture() {
  function handle(request, response, p, ref) {
    if (p !== '/api/v1/metrics/history') return false;
    const fixture = FIXTURES[ref.searchParams.get('trendsFixture')];
    if (!fixture) return false;
    response.writeHead(200, { 'content-type': 'application/json', 'cache-control': 'no-store' });
    response.end(JSON.stringify(fixture.body()));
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
  const { cdp, openPage, closePage, capture, check, beginCase, endCase, evaluate, waitTrue, base, tr } = h;
  const press = async (page, key, code, vk) => {
    for (const type of ['keyDown', 'keyUp']) await cdp.send('Input.dispatchKeyEvent', { type, key, code, windowsVirtualKeyCode: vk }, page.sessionId);
  };
  const short = (id) => id.slice(0, 8);
  const seed = (locale, theme, window) => `try { localStorage.setItem('happyranch.ui.locale', ${JSON.stringify(locale)}); localStorage.setItem('happyranch.theme', ${JSON.stringify(theme)}); localStorage.setItem('hr-health-window', ${JSON.stringify(window)}); } catch (e) {}`;
  const cases = [
    ['HT-SPLIT', 'split', 'line breaks across a possibly >180s gap split between adjacent 4/5-slot buckets'],
    ['HT-MINUTE', 'minute', 'one empty minute joined (<180s provable); two empty minutes broken'],
    ['HT-RESTART', 'restart', 'boundary restart reads previous boot -> new boot; unknown first boot is not a pair'],
  ].filter(([id]) => !only || only.split(',').includes(id));

  for (const [id, name, title] of cases) {
    beginCase(id, title);
    const gaps = FIXTURES[name].body().buckets.map((b) => b.gap);
    for (const locale of ['en', 'zh-CN']) for (const theme of ['light', 'dark']) for (const [width, height] of [[1440, 900], [390, 844]]) {
      const tag = `${locale}-${theme}-${width}`;
      const page = await openPage(`${base}/orgs/${org}/health?trendsFixture=${name}`, { init: seed(locale, theme, FIXTURES[name].window), width, height });
      const chartLabel = tr(locale, 'health.trends.chartLabel', { series: tr(locale, 'health.metric.tasks') });
      await evaluate(page, `(() => { const gaps = ${JSON.stringify(gaps)}; window.__htValuedIndex = (i) => gaps.slice(0, i).filter((g) => !g).length; return true; })()`);
      check(`${tag} chart rendered`, await waitTrue(page, `(() => { const s = [...document.querySelectorAll('[role="slider"]')].find((el) => el.getAttribute('aria-label') === ${JSON.stringify(chartLabel)}); return !!s && !!s.querySelector('svg polyline'); })()`, 'tasks chart'), true);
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
