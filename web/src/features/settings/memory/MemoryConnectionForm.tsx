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
  endpoint, failureMessage, fitsRequest, initialDraft, openAIModels, qwenModel, ready, recovery,
  validDimensions, validKey, validModel, type Draft,
} from './connection';
import { Sharing, type Save, type Workspace } from './Sharing';

type Props = {
  workspace: Workspace;
  saving: boolean;
  save: Save;
  onCancel: () => void;
  recover: (message: MessageKey) => void;
};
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

export function MemoryConnectionForm(props: Props): JSX.Element {
  const { t } = useTranslation();
  const remote = useRemoteHost();
  const { slug, status } = props.workspace;
  if (remote !== null || !slug.trim() || !status.revision || status.issue) return <p role="alert">{t('settings.memory.access')}</p>;
  return <ConnectionDraft key={JSON.stringify([slug, status.revision])} {...props} />;
}

function ConnectionDraft({ workspace, saving, save, onCancel, recover }: Props): JSX.Element {
  const { t } = useTranslation();
  const id = useId();
  const { slug, status: { revision, connection } } = workspace;
  const [draft, setDraft] = useState<Draft>(() => {
    // Project only editable fields. Status also carries dimensions and version.
    if (!connection) return initialDraft('openai');
    const { provider, model } = connection;
    if (provider === 'custom') return { provider, model, base_url: connection.base_url };
    if (connection.provider === 'qwen') return { provider, model: qwenModel, region: connection.region };
    return { provider: 'openai', model: connection.model };
  });
  const review = useRef<{ proof: string; dimensions: number; draft: Draft } | null>(null);
  const [reviewing, setReviewing] = useState(false);
  const step = useRef<HTMLElement>(null);
  const next = useRef<HTMLButtonElement>(null);
  useLayoutEffect(() => {
    if (reviewing) step.current?.querySelector('h4')?.focus();
    else if (review.current) next.current?.focus();
    else step.current?.querySelector('button')?.focus();
  }, [reviewing]);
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
      review.current = null;
      input.value = '';
    }
    function exit() {
      clear();
      setReviewing(false);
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
    review.current = null;
    setReviewing(false);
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
    const body = { ...draft, api_key: input.value };
    if (!fitsRequest({ ...body, revision })) {
      setOutcome({ error: 'settings.memory.limit' });
      return;
    }
    const attempt = new AbortController();
    active.current = attempt;
    setOutcome('busy');
    try {
      const result = await settings.testMemoryConnection(slug, body, attempt.signal, revision);
      if (active.current !== attempt) return;
      if (!validDimensions(draft, result?.dimensions)) {
        setOutcome({ error: 'settings.memory.incompatible' });
      } else if (typeof result.proof !== 'string' || !result.proof.trim()) {
        recover('settings.memory.stale');
      } else if (input.value === body.api_key && !input.matches(':autofill')) {
        review.current = { proof: result.proof, dimensions: result.dimensions, draft };
        setOutcome('success');
      } else {
        invalidate();
      }
    } catch (error) {
      if (active.current !== attempt) return;
      const message = recovery(error);
      if (message === 'settings.memory.fresh') {
        clearKey();
        setOutcome({ error: message });
      } else if (message) recover(message);
      else setOutcome({ error: failureMessage(error) });
    } finally {
      if (active.current === attempt) active.current = null;
    }
  }

  function confirm(agents: string[]): boolean {
    const tested = review.current;
    const input = keyInput.current;
    if (!tested || tested.draft !== draft || !ready(draft) || !input ||
        !validKey(input.value) || input.matches(':autofill')) {
      invalidate();
      return true;
    }
    const body = {
      revision, proof: tested.proof, dimensions: tested.dimensions,
      selection: { ...draft, api_key: input.value }, agents,
    };
    if (!fitsRequest(body)) return false;
    review.current = null;
    clearKey();
    save(() => settings.confirmMemoryConnection(slug, body));
    return true;
  }

  const region = draft.provider === 'qwen' && draft.region ? regions[draft.region] : null;
  const badUrl = draft.provider === 'custom' && !!draft.base_url && !address;
  const badModel = draft.provider === 'custom' && !!draft.model && !validModel(draft.model);
  const failed = typeof outcome === 'object';

  // Keep the same password input mounted through review without moving its
  // value into React state, an attribute, or the review record.
  const fields = (
    <div hidden={reviewing} className={reviewing ? 'hidden' : 'flex min-w-0 flex-col gap-3'}>
      <span className="text-overline text-text-secondary tracking-wider uppercase">
        {t('settings.memory.step')}
      </span>
      <h4 id={id} className="font-semibold">{t(connection ? 'settings.memory.switch' : 'settings.memory.title')}</h4>
      {connection && <p className="text-text-secondary">{t('settings.memory.unchanged')}</p>}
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
          ref={next} disabled={!canTest} aria-disabled={busy || !canTest} aria-busy={busy}
          aria-describedby={id + '-notice'} onClick={() => {
            if (outcome === 'success' && review.current) setReviewing(true);
            else void test();
          }}
          onKeyDown={event => {
            if (event.key === 'Enter' && event.repeat) event.preventDefault();
          }}
        >
          {busy && <LoaderCircle aria-hidden="true" className="animate-spin" />}
          {t(busy ? 'settings.memory.testing' : outcome === 'success' ? 'settings.memory.review' :
            failed ? 'settings.memory.retry' : 'settings.memory.test')}
        </Button>
        <Button type="button" className={`${action} bg-surface-raised`} variant="outline" onClick={cancel}>
          {t('common.cancel')}
        </Button>
      </div>
    </div>
  );

  return (
    <section ref={step} aria-labelledby={reviewing ? undefined : id}
      className="@container text-text-primary min-w-0 text-sm wrap-anywhere"
      onKeyDown={event => {
        if (!saving && event.key === 'Escape' && !event.defaultPrevented && !event.nativeEvent.isComposing) {
          event.stopPropagation();
          cancel();
        }
      }}
    >
      {reviewing && ready(draft) && (
        <Sharing workspace={workspace} selection={draft} busy={saving} onCancel={cancel}
          onBack={() => setReviewing(false)} submit={confirm} />
      )}
      {fields}
    </section>
  );
}
