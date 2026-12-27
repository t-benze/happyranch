import { Check, LoaderCircle } from 'lucide-react';
import { useId, useLayoutEffect, useRef, useState } from 'react';
import { Button } from '@/design-system/primitives/Button';
import { Input } from '@/design-system/primitives/Input';
import { Label } from '@/design-system/primitives/Label';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/design-system/primitives/Select';
import { useTranslation } from '@/hooks/i18n';
import { settings } from '@/lib/api';
import type { MessageKey } from '@/lib/i18n';
import { useRemoteHost } from '@/lib/remotePolicy';
import {
  endpoint, failureMessage, initialDraft, openAIModels, qwenModel, ready,
  validDimensions, validKey, validModel, type Draft,
} from './connection';

type Props = { slug: string; onCancel: () => void };
type Outcome = 'idle' | 'busy' | 'success' | 'edited' | { error: MessageKey };

const control = 'h-10 w-full min-w-0 px-2.25 py-1.5 @md:h-9.5';
const action = 'min-h-10 @max-md:px-button-sm-inline @md:min-h-9.5';
const label = 'mb-1.25 block text-sm font-semibold leading-5';

function Choice<T extends string>({ title, value, choices, change, placeholder }: {
  title: string;
  value: T | '';
  choices: Record<T, string>;
  change: (value: T) => void;
  placeholder?: string;
}): JSX.Element {
  const id = useId();
  return (
    <div className="min-w-0">
      <Label className={label} htmlFor={id}>{title}</Label>
      <Select value={value} onValueChange={option => {
        if (Object.hasOwn(choices, option)) change(option as T);
      }}>
        <SelectTrigger id={id} className={`${control} gap-button-gap`}>
          <SelectValue placeholder={placeholder} />
        </SelectTrigger>
        <SelectContent>
          {Object.entries<string>(choices).map(([key, text]) => (
            <SelectItem value={key} key={key}>{text}</SelectItem>
          ))}
        </SelectContent>
      </Select>
    </div>
  );
}

export function MemoryConnectionForm({ slug, onCancel }: Props): JSX.Element {
  const { t } = useTranslation();
  const remote = useRemoteHost();
  if (remote !== null || !slug.trim()) return <p role="alert">{t('settings.memory.access')}</p>;
  return <ConnectionDraft key={slug} slug={slug} onCancel={onCancel} />;
}

function ConnectionDraft({ slug, onCancel }: Props): JSX.Element {
  const { t } = useTranslation();
  const id = useId();
  const [draft, setDraft] = useState(() => initialDraft('openai'));
  const [outcome, setOutcome] = useState<Outcome>('idle');
  const [keyState, setKeyState] = useState<'empty' | 'invalid' | 'valid'>('empty');
  const keyInput = useRef<HTMLInputElement>(null);
  const active = useRef<AbortController | null>(null);
  const address = endpoint(draft);
  const busy = outcome === 'busy';
  const canTest = ready(draft) && keyState === 'valid';
  const regions = {
    beijing: t('settings.memory.beijing'),
    singapore: t('settings.memory.singapore'),
    'hong-kong': t('settings.memory.hongKong'),
  };

  // Keep the key only in the live password control. Wipe even on a cached
  // page exit or when the parent changes org without calling Cancel.
  useLayoutEffect(() => {
    const input = keyInput.current!;
    function clear() {
      active.current?.abort();
      active.current = null;
      input.value = '';
    }
    function exit() {
      clear();
      setKeyState('empty');
      setOutcome('idle');
    }
    window.addEventListener('pagehide', exit);
    return () => {
      window.removeEventListener('pagehide', exit);
      clear();
    };
  }, []);

  function invalidate() {
    active.current?.abort();
    active.current = null;
    setOutcome(previous =>
      previous === 'busy' || previous === 'success' || previous === 'edited' ? 'edited' : 'idle');
  }

  function clearKey() {
    if (keyInput.current) keyInput.current.value = '';
    setKeyState('empty');
  }

  function edit(next: Draft) {
    invalidate();
    if (next.provider !== draft.provider ||
        (next.provider === 'custom' && draft.provider === 'custom' && next.base_url !== draft.base_url) ||
        (next.provider === 'qwen' && draft.provider === 'qwen' && next.region !== draft.region)) {
      clearKey();
    }
    setDraft(next);
  }

  function cancel() {
    invalidate();
    clearKey();
    setDraft(initialDraft('openai'));
    setOutcome('idle');
    onCancel();
  }

  async function test() {
    const input = keyInput.current;
    if (active.current || !input || !canTest ||
        input.matches(':autofill') || !validKey(input.value)) return;
    const attempt = new AbortController();
    active.current = attempt;
    setOutcome('busy');
    try {
      const result = await settings.testMemoryConnection(slug, { ...draft, api_key: input.value }, attempt.signal);
      if (active.current !== attempt) return;
      setOutcome(validDimensions(draft, result?.dimensions) ? 'success' : { error: 'settings.memory.incompatible' });
    } catch (error) {
      if (active.current === attempt) setOutcome({ error: failureMessage(error) });
    } finally {
      if (active.current === attempt) active.current = null;
    }
  }

  const region = draft.provider === 'qwen' && draft.region ? regions[draft.region] : null;
  const badUrl = draft.provider === 'custom' && !!draft.base_url && !address;
  const badModel = draft.provider === 'custom' && !!draft.model && !validModel(draft.model);
  const failed = typeof outcome === 'object';

  return (
    <section
      aria-labelledby={id}
      className="@container text-text-primary flex min-w-0 flex-col gap-3 text-sm wrap-anywhere"
      onKeyDown={event => {
        if (event.key === 'Escape' && !event.defaultPrevented && !event.nativeEvent.isComposing) {
          event.stopPropagation();
          cancel();
        }
      }}
    >
      <span className="text-overline text-text-secondary tracking-wide uppercase">
        {t('settings.memory.step')}
      </span>
      <h4 id={id} className="font-semibold">{t('settings.memory.title')}</h4>
      <div className="grid min-w-0 grid-cols-1 gap-3 @md:grid-cols-2">
        <Choice<Draft['provider']>
          title={t('settings.memory.provider')}
          value={draft.provider}
          choices={{ openai: 'OpenAI', qwen: t('settings.memory.qwen'), custom: t('settings.memory.custom') }}
          change={provider => edit(initialDraft(provider))}
        />
        {draft.provider === 'openai' && (
          <Choice<typeof openAIModels[number]>
            title={t('settings.memory.model')}
            value={draft.model}
            choices={{ [openAIModels[0]]: openAIModels[0], [openAIModels[1]]: openAIModels[1] }}
            change={model => edit({ ...draft, model })}
          />
        )}
        {draft.provider === 'qwen' && (
          <>
            <div>
              <Label htmlFor={id + '-model'} className={label}>{t('settings.memory.model')}</Label>
              <Input id={id + '-model'} className={control} readOnly value={qwenModel} />
            </div>
            <Choice<keyof typeof regions>
              title={t('settings.memory.region')}
              value={draft.region}
              choices={regions}
              placeholder={t('settings.memory.chooseRegion')}
              change={region => edit({ ...draft, region })}
            />
          </>
        )}
        {draft.provider === 'custom' && (
          <>
            <div>
              <Label htmlFor={id + '-model'} className={label}>{t('settings.memory.modelId')}</Label>
              <Input
                id={id + '-model'} className={control} value={draft.model}
                autoComplete="off" spellCheck={false} autoCapitalize="none" required
                aria-invalid={badModel} aria-describedby={badModel ? id + '-model-error' : undefined}
                onChange={event => edit({ ...draft, model: event.target.value })}
              />
              {badModel && <p id={id + '-model-error'} className="text-feedback-danger mt-1">{t('settings.memory.badModel')}</p>}
            </div>
            <div className="col-span-full">
              <Label htmlFor={id + '-url'} className={label}>{t('settings.memory.base')}</Label>
              <Input
                id={id + '-url'} className={control} value={draft.base_url} inputMode="url"
                autoComplete="off" spellCheck={false} autoCapitalize="none" required
                aria-invalid={badUrl} aria-describedby={id + '-url-help'}
                onChange={event => edit({ ...draft, base_url: event.target.value })}
              />
              <p id={id + '-url-help'} className={badUrl ? 'text-feedback-danger mt-1' : 'text-text-secondary mt-1 text-xs'}>
                {t(badUrl ? 'settings.memory.badUrl' : 'settings.memory.urlHelp')}
              </p>
            </div>
          </>
        )}
      </div>
      <div>
        <Label htmlFor={id + '-key'} className={label}>{t('settings.memory.key')}</Label>
        <Input
          ref={keyInput} id={id + '-key'} type="password" className={control} required
          autoComplete="new-password" spellCheck={false} autoCapitalize="none"
          aria-invalid={keyState === 'invalid'} aria-describedby={id + '-key-help'}
          onChange={event => {
            invalidate();
            if (event.target.matches(':autofill')) {
              clearKey();
              return;
            }
            const value = event.target.value;
            setKeyState(!value ? 'empty' : validKey(value) ? 'valid' : 'invalid');
          }}
        />
        <p id={id + '-key-help'} className="text-text-secondary mt-1 text-xs">
          {t('settings.memory.keyHelp')}
          {keyState === 'invalid' && <span className="text-feedback-danger block">{t('settings.memory.badKey')}</span>}
        </p>
      </div>
      <div className="bg-surface-canvas border-border-default flex flex-col gap-1.25 rounded-md border px-3.5 py-3" id={id + '-notice'}>
        <strong className="font-semibold">
          {t('settings.memory.destination')}
          {draft.provider === 'qwen' && ` · ${t('settings.memory.studio')}`}
          {region && ` · ${region}`}
          {validModel(draft.model) && <> · <bdi className="inline-block max-w-full">{draft.model}</bdi></>}
        </strong>
        {address ? <code dir="ltr" className="text-xs leading-4.5 font-medium">{address}</code>
          : draft.provider === 'qwen' && <p>{t('settings.memory.chooseRegion')}</p>}
        <p className="text-text-secondary">{t('settings.memory.disclosure')}</p>
        <code lang="en" className="text-xs leading-4.5 font-medium">The orchard opens at dawn.</code>
        <p className="text-text-secondary">{t('settings.memory.charge')}</p>
      </div>
      {failed && (
        <p role="alert" className="border-danger bg-danger-soft rounded-md border px-3.5 py-3">
          <strong className="block font-semibold">{t('settings.memory.failed')}</strong>
          {t(outcome.error)}
        </p>
      )}
      <div role="status" className="empty:hidden">
        {outcome === 'success' && (
          <p className="text-accent-text flex items-start gap-2 font-semibold">
            <Check aria-hidden="true" className="mt-0.5 size-4 shrink-0" />
            {t('settings.memory.success')}
          </p>
        )}
        {outcome === 'edited' && t('settings.memory.edited')}
        {busy && <span className="sr-only">{t('settings.memory.testing')}</span>}
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <Button
          type="button"
          className={`${action} w-full disabled:border-border-default disabled:bg-surface-sunken disabled:text-text-secondary disabled:opacity-100 @md:w-auto`}
          disabled={!canTest} aria-disabled={busy || !canTest} aria-busy={busy}
          aria-describedby={id + '-notice'} onClick={test}
          onKeyDown={event => {
            if (event.key === 'Enter' && event.repeat) event.preventDefault();
          }}
        >
          {busy && <LoaderCircle aria-hidden="true" className="animate-spin" />}
          {t(busy ? 'settings.memory.testing' : failed ? 'settings.memory.retry' : 'settings.memory.test')}
        </Button>
        <Button type="button" className={`${action} bg-surface-raised`} variant="outline" onClick={cancel}>
          {t('common.cancel')}
        </Button>
      </div>
    </section>
  );
}
