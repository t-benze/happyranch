// node --experimental-transform-types --test web/scripts/workflow-refusal.test.mjs
import { registerHooks } from 'node:module';
import { existsSync } from 'node:fs';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { dirname, resolve } from 'node:path';
import { test } from 'node:test';
import assert from 'node:assert/strict';
const src = resolve(dirname(fileURLToPath(import.meta.url)), '../src');
registerHooks({ resolve(specifier, context, next) {
  let base;
  if (specifier.startsWith('@/')) base = resolve(src, specifier.slice(2));
  else if (specifier.startsWith('.') && context.parentURL?.endsWith('.ts')) base = resolve(dirname(fileURLToPath(context.parentURL)), specifier);
  if (base) for (const path of [base + '.ts', base + '/index.ts']) if (existsSync(path)) return next(pathToFileURL(path).href, context);
  return next(specifier, context);
} });
const { parseWorkflowRefusal, renderWorkflowRefusal } = await import('../src/lib/workflowRefusal.ts');
const { classifyTaskError, renderTaskError } = await import('../src/features/tasks/strings.ts');
const { translate } = await import('../src/lib/i18n/catalog.ts');

test('cancel error and run diagnostic use only closed fields and translate in place', () => {
  const causes = ['root_journal_exhausted', 'call_budget_exhausted', 'call_deadline_exceeded',
    'native_obligation_unsettled', 'history_allowance_exhausted', 'history_invalid',
    'authority_unavailable', 'unclassified'];
  for (const cause of causes) {
    const input = { cause, journal_bytes: 579, private: 'synthetic-private-web-token' };
    assert.deepEqual(parseWorkflowRefusal(input), { cause, journal_bytes: 579 });
    const view = classifyTaskError({ status: 409, code: 'sequential_cancellation_reconciliation_required',
      detail: input }, 'tasks.dialog.cancel.failed');
    assert.equal(view.kind, 'workflowRefusal');
    const en = renderTaskError(view, (key, params) => translate('en', key, params));
    const zh = renderTaskError(view, (key, params) => translate('zh-CN', key, params));
    assert.match(en, /Journal bytes charged: 579/);
    assert.match(zh, /日志字节数：579/);
    assert.notEqual(en, zh);
    assert.equal(en.includes('synthetic-private-web-token') || zh.includes('synthetic-private-web-token'), false);
    assert.equal(renderWorkflowRefusal({ cause, journal_bytes: 579 }, (key, params) => translate('en', key, params)), en);
  }
  for (const bad of [null, {}, { cause: 'synthetic-private-web-token', journal_bytes: 1 },
    { cause: 'history_invalid', journal_bytes: -1 }, { cause: 'history_invalid', journal_bytes: 1.5 },
    { cause: 'history_invalid', journal_bytes: '1' }]) assert.equal(parseWorkflowRefusal(bad), null);
  assert.deepEqual(classifyTaskError({ status: 409, code: 'sequential_cancellation_reconciliation_required',
    detail: { cause: 'synthetic-private-web-token', journal_bytes: 1 } }, 'tasks.dialog.cancel.failed'),
  { kind: 'raw', text: 'sequential_cancellation_reconciliation_required' });
  assert.deepEqual(classifyTaskError({ status: 403 }, 'tasks.dialog.cancel.failed'),
    { kind: 'message', key: 'tasks.pause.error.forbidden' });
});
