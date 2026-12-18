// node --test web/scripts/kb-age.test.mjs
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { build } from 'esbuild';
import { fileURLToPath } from 'node:url';

const web = fileURLToPath(new URL('../', import.meta.url));
const bundle = await build({
  absWorkingDir: web,
  stdin: {
    contents: `export { relativeKbAge } from '@/features/kb/strings';
               export { translate } from '@/lib/i18n';`,
    resolveDir: web,
  },
  alias: { '@': './src' },
  bundle: true, write: false, format: 'esm', platform: 'node',
});
const { relativeKbAge, translate } = await import('data:text/javascript;base64,' +
  Buffer.from(bundle.outputFiles[0].contents).toString('base64'));

test('KB age treats naive times as UTC in a non-UTC browser', t => {
  const previous = process.env.TZ;
  process.env.TZ = 'Asia/Shanghai';
  t.after(() => {
    if (previous === undefined) delete process.env.TZ;
    else process.env.TZ = previous;
  });
  t.mock.method(Date, 'now', () => Date.parse('2026-01-02T04:04:05Z'));
  const age = (stamp, locale = 'en') => relativeKbAge(stamp, locale,
    (key, params) => translate(locale, key, params));
  for (const stamp of ['2026-01-02T03:04:05', '2026-01-02 03:04:05.123456',
    '2026-01-02T03:04:05+00:00', '2026-01-02T11:04:05+08:00', '2026-01-02T03:04:05Z']) {
    assert.equal(age(stamp), '1h', stamp);
    assert.equal(age(stamp, 'zh-CN'), '1 小时', stamp);
  }
  assert.equal(age('2026-01-02'), '4h');
  assert.equal(age('invalid'), 'Age unavailable');
});
