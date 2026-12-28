import { useLayoutEffect, useRef, useState } from 'react';
import { Button } from '@/design-system/primitives/Button';
import { Label } from '@/design-system/primitives/Label';
import { useTranslation } from '@/hooks/i18n';
import type { settings } from '@/lib/api';
import { endpoint, type Selection } from './connection';

export type Workspace = {
  slug: string;
  status: settings.MemoryConnectionStatus;
  names: ReadonlyMap<string, string>;
};
export type Save = (send: () => Promise<settings.MemoryConnectionStatus>) => void;

export const row = 'flex flex-wrap items-center gap-2';
export const stack = 'flex min-w-0 flex-col gap-3';
export const warning = 'bg-attention-soft flex flex-col gap-1.25 rounded-md border border-attention-soft px-3.5 py-3';
export const action = 'min-h-10 max-w-full whitespace-normal @max-md:px-button-sm-inline @md:min-h-9.5';

export function Destination({ selection }: { selection: Selection }): JSX.Element {
  const { t } = useTranslation();
  const regions = {
    beijing: t('settings.memory.beijing'),
    singapore: t('settings.memory.singapore'),
    'hong-kong': t('settings.memory.hongKong'),
  };
  return (
    <div className="flex min-w-0 flex-col gap-1.25">
      <strong className="font-semibold">
        {selection.provider === 'qwen' ? t('settings.memory.studio') :
          selection.provider === 'openai' ? 'OpenAI' : t('settings.memory.custom')}
        {selection.provider === 'qwen' && ` · ${regions[selection.region]}`} · <bdi>{selection.model}</bdi>
      </strong>
      <code dir="ltr" className="text-xs leading-4.5 font-medium">{endpoint(selection)}</code>
    </div>
  );
}

export function Policy(): JSX.Element {
  const { t } = useTranslation();
  return (
    <div className="flex flex-col gap-1.25">
      <strong className="font-semibold">{t('settings.memory.receives')}</strong>
      <p className="text-text-secondary">{t('settings.memory.inputs')}</p>
      <strong className="font-semibold">{t('settings.memory.excludes')}</strong>
      <p className="text-text-secondary">{t('settings.memory.exclusions')}</p>
      <p className="text-text-secondary">{t('settings.memory.earlier')}</p>
    </div>
  );
}

export function agentLabel(names: Workspace['names'], id: string): string {
  const name = names.get(id);
  return name && name !== id ? `${name} (${id})` : id;
}

// Add always carries existing grants. A replacement always starts empty.
export function Sharing({ workspace, selection, adding = false, busy, onBack, onCancel, submit }: {
  workspace: Workspace;
  selection: Selection;
  adding?: boolean;
  busy: boolean;
  onBack?: () => void;
  onCancel: () => void;
  submit: (agents: string[]) => boolean;
}): JSX.Element {
  const { t } = useTranslation();
  const { slug, names, status } = workspace;
  const [picked, setPicked] = useState<string[]>([]);
  const [tooLarge, setTooLarge] = useState(false);
  const limitRef = useRef<HTMLParagraphElement>(null);
  // Only a rejected submit disables the focused button. Keep focus on the checkbox for count errors.
  useLayoutEffect(() => {
    if (tooLarge) limitRef.current?.focus();
  }, [tooLarge]);

  const existing = adding ? status.agents : [];
  const choices = [...names.keys()].filter(id => !existing.includes(id));
  const agents = [...existing, ...picked];
  const limit = tooLarge || agents.length > 256;
  const disabled = !picked.length || limit;
  return (
    <div className={stack}>
      {!adding && (
        <h4 tabIndex={-1} className="text-overline text-text-secondary tracking-wider uppercase outline-none">
          {t('settings.memory.reviewStep')}
        </h4>
      )}
      {adding && (
        <p>{t('settings.memory.kept', { agents: existing.map(id => agentLabel(names, id)).join(', ') })}</p>
      )}
      <div className={warning}>
        <Destination selection={selection} />
        <p className="text-text-secondary">{t('settings.memory.cost')}</p>
      </div>
      <fieldset disabled={busy} className="min-w-0">
        <legend className="mb-2 font-semibold">{t('settings.memory.choose', { slug })}</legend>
        <div className="grid min-w-0 grid-cols-1 gap-3 @md:grid-cols-2">
          {choices.map(id => (
            <Label key={id} className="border-border-default has-checked:bg-accent-soft has-checked:border-accent-default flex min-h-10 min-w-0 cursor-pointer items-center gap-2.5 rounded-sm border px-3 py-2 text-sm leading-5 font-semibold">
              <input
                className="accent-accent-default focus-visible:ring-accent-default size-4.25 shrink-0 focus-visible:ring-2 focus-visible:ring-offset-2"
                type="checkbox" value={id} checked={picked.includes(id)}
                onChange={event => {
                  setTooLarge(false);
                  setPicked(event.target.checked ? [...picked, id] : picked.filter(item => item !== id));
                }}
              />
              <code className="min-w-0 text-xs leading-4.5 font-medium">{names.get(id)}</code>
            </Label>
          ))}
        </div>
      </fieldset>
      <Policy />
      {!adding && status.enabled && <p className={warning}>{t('settings.memory.replace')}</p>}
      <strong role="status" className="font-semibold">
        {picked.length ? t('settings.memory.selected', { agents: agents.map(id => agentLabel(names, id)).join(', ') })
          : t('settings.memory.none')}
      </strong>
      {limit && (
        <p ref={limitRef} role="alert" tabIndex={-1}
          className="text-feedback-danger focus:outline-accent-default focus:outline-2 focus:outline-offset-2">
          {t('settings.memory.limit')}
        </p>
      )}
      <div className={row}>
        <Button type="button" className={`${action} w-full @md:w-auto`} disabled={disabled}
          aria-disabled={busy || disabled} aria-busy={busy}
          onClick={() => {
            if (!busy && !disabled && !submit(agents)) setTooLarge(true);
          }}>
          {t(busy ? 'settings.memory.saving' : adding ? 'settings.memory.add' : 'settings.memory.enable')}
        </Button>
        {onBack && <Button type="button" className={action} variant="outline" disabled={busy} onClick={onBack}>
          {t('settings.memory.back')}
        </Button>}
        <Button type="button" className={action} variant="outline" disabled={busy} onClick={onCancel}>
          {t('common.cancel')}
        </Button>
      </div>
    </div>
  );
}
