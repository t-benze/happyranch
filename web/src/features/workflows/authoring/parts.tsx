/** Shared presentation for the Workflows list, detail and editor (THR-424 v4 layout). */
import type { ReactNode } from 'react';
import { ArrowRight, CircleCheck, Lock, Star, TriangleAlert, Undo2, LogIn, Info, CircleCheckBig } from 'lucide-react';
import { Button } from '@/design-system/primitives/Button';
import { useTranslation } from '@/hooks/i18n';
import type { MessageKey } from '@/lib/i18n';
import type { AuthorDetail, AuthorSummary } from '@/hooks/workflowAuthoring';
import { parseSetupDefinition } from '@/lib/workflowSequentialView';
/** Plain join: tailwind-merge would read the custom `text-body-sm`/`text-overline` sizes as colours and drop them. */
const cn = (...parts: Array<string | false | null | undefined>): string => parts.filter(Boolean).join(' ');
import { isReturn, type EditorState, type Resolved } from './model';

const iconCls = 'size-3.5 shrink-0';

/** Text always carries the meaning; icon and colour repeat it. */
export function DestinationText({ resolved, nodeLabel, from, auto, small }: {
  resolved: Resolved; nodeLabel: (index: number) => string; from: number; auto?: boolean; small?: boolean;
}): JSX.Element {
  const { t } = useTranslation();
  const autoTag = auto ? <span className="border-border-strong text-text-secondary rounded-full border px-1.5 text-overline font-medium">{t('wfa.auto')}</span> : null;
  // min-w-0 + wrap-anywhere: a 128-byte unbroken node name wraps inside its flex cell.
  const base = cn('inline-flex min-w-0 max-w-full items-center gap-1.5 font-semibold wrap-anywhere', small ? 'text-xs' : 'text-body-sm');
  if (resolved.kind === 'none') return <span className={cn(base, 'text-danger')}><TriangleAlert aria-hidden="true" className={iconCls} />{t('wfa.dest.none')}</span>;
  if (resolved.kind === 'missing') return <span className={cn(base, 'text-danger')}><TriangleAlert aria-hidden="true" className={iconCls} />{t('wfa.dest.removed')}</span>;
  if (resolved.kind === 'complete') return <span className={cn(base, 'text-accent-text')}><CircleCheck aria-hidden="true" className={iconCls} />{t('wfa.complete')}{autoTag}</span>;
  if (isReturn(from, resolved)) return <span className={cn(base, 'text-attention-text')}><Undo2 aria-hidden="true" className={iconCls} /><span className="sr-only">{t('wfa.dest.returnsTo')} </span><span className="min-w-0">{nodeLabel(resolved.index)}</span>{autoTag}</span>;
  return <span className={cn(base, 'text-text-primary')}><ArrowRight aria-hidden="true" className={cn(iconCls, 'text-text-secondary')} /><span className="sr-only">{t('wfa.dest.goesTo')} </span><span className="min-w-0">{nodeLabel(resolved.index)}</span>{autoTag}</span>;
}

export function NodeNumber({ n }: { n: number }): JSX.Element {
  return <span aria-hidden="true" className="bg-surface-sunken border-border-strong inline-grid size-6 shrink-0 place-items-center rounded-full border text-xs font-bold">{n}</span>;
}

export function Tag({ children, tone = 'plain', className }: { children: ReactNode; tone?: 'plain' | 'preset' | 'danger'; className?: string }): JSX.Element {
  return <span className={cn('inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-overline font-semibold',
    tone === 'preset' ? 'bg-info-soft text-info' : tone === 'danger' ? 'bg-danger-soft text-danger' : 'border-border-strong text-text-secondary border', className)}>{children}</span>;
}

export function PresetTag(): JSX.Element {
  const { t } = useTranslation();
  return <Tag tone="preset"><Star aria-hidden="true" className="size-3" />{t('wfa.preset')}</Tag>;
}
export function EntryTag({ small }: { small?: boolean }): JSX.Element {
  const { t } = useTranslation();
  return <Tag>{!small && <LogIn aria-hidden="true" className="size-3" />}{t('wfa.entry')}</Tag>;
}

/** `stack` puts the action below the text on narrow screens, so a wide action never squeezes the text. */
export function Banner({ tone, children, action, role = 'status', id, stack = false, busy }: { tone: 'ok' | 'info' | 'warn' | 'bad'; children: ReactNode; action?: ReactNode; role?: 'status' | 'alert' | 'note'; id?: string; stack?: boolean; busy?: boolean }): JSX.Element {
  const Icon = tone === 'ok' ? CircleCheckBig : tone === 'info' ? Info : TriangleAlert;
  return <div id={id} role={role} aria-busy={busy} className={cn('mb-4 flex items-start gap-2.5 rounded-md border px-3.5 py-3 text-body-sm',
    tone === 'ok' && 'bg-accent-soft text-accent-text border-accent-default/30',
    tone === 'info' && 'bg-info-soft text-text-primary border-info/25',
    tone === 'warn' && 'bg-attention-soft text-text-primary border-attention/35',
    tone === 'bad' && 'bg-danger-soft text-text-primary border-danger/30')}>
    <Icon aria-hidden="true" className={cn('mt-0.5 size-4 shrink-0', tone === 'info' && 'text-info', tone === 'warn' && 'text-attention-text', tone === 'bad' && 'text-danger')} />
    {stack ? <div className="flex min-w-0 flex-1 flex-col gap-2 sm:flex-row sm:items-start sm:gap-2.5">
      <div className="min-w-0 sm:flex-1">{children}</div>
      {action && <div className="min-w-0 sm:shrink-0">{action}</div>}
    </div> : <>
      <div className="min-w-0 flex-1">{children}</div>
      {action && <div className="shrink-0">{action}</div>}
    </>}
  </div>;
}

/**
 * Authoring storage isn't set up on this server (THR-424 #86). Plain-language copy; the raw code
 * sits under a collapsed Technical details. Callers keep their own card and heading level.
 */
export function SetupUnavailable({ code, onCheck, heading: Heading = 'h2' }: { code: string; onCheck: () => void; heading?: 'h1' | 'h2' }): JSX.Element {
  const { t } = useTranslation();
  return <>
    <Heading className="font-display text-text-primary text-lg">{t('wfa.setupNeeded')}</Heading>
    <p className="text-text-muted text-sm">{t('wfa.setupNeededBody')}</p>
    <details>
      <summary className="text-text-secondary text-body-sm cursor-pointer font-medium">{t('wfa.technicalDetails')}</summary>
      <p className="text-text-muted mt-1 font-mono text-xs">{code}</p>
    </details>
    <Button variant="outline" onClick={onCheck}>{t('wfa.checkAgain')}</Button>
  </>;
}

/** The engine adds "Can't proceed" (BLOCK → hold for the initiating manager) to every node. */
export function CantProceedRow(): JSX.Element {
  const { t } = useTranslation();
  return <li className="border-border-default bg-surface-canvas text-text-secondary flex flex-wrap items-center gap-x-2.5 gap-y-1 rounded-sm border border-dashed px-2.5 py-1.5 text-body-sm">
    <span className="text-text-primary min-w-35 font-semibold">{t('wfa.cantProceed')}</span>
    <span className="inline-flex items-center gap-1.5"><Lock aria-hidden="true" className={iconCls} />{t('wfa.cantProceedHolds')}</span>
    <span className="text-text-muted text-xs">{t('wfa.builtIn')}</span>
  </li>;
}

// ---- release presets -------------------------------------------------------

const PRESET_NAMES: Record<string, MessageKey> = {
  'release/happyranch/coding': 'seqwf.setup.workflowCoding',
};
const PRESET_NODES: Record<string, MessageKey> = {
  develop: 'wfa.presetNode.develop', review: 'wfa.presetNode.review', qa: 'wfa.presetNode.qa',
  finalize: 'wfa.presetNode.finalize',
};
/**
 * Shipped presets withdrawn from fresh use (THR-436: Draft → Review). An older server or a
 * cached read may still list one; authoring never shows it (no row, banner, link or edit),
 * and its detail URL renders the existing Not found state. Org workflows are never matched.
 */
const WITHDRAWN_PRESETS: ReadonlySet<string> = new Set(['release/happyranch/draft-review']);
export const isWithdrawnPreset = (w: Pick<AuthorSummary, 'identity' | 'origin'>): boolean => w.origin === 'release' && WITHDRAWN_PRESETS.has(w.identity);
const PRESET_OUTCOMES: Record<string, MessageKey> = {
  produced: 'wfa.presetOutcome.produced', APPROVE: 'wfa.presetOutcome.approve', REQUEST_CHANGES: 'wfa.presetOutcome.requestChanges',
  PASS: 'wfa.presetOutcome.pass', REVISE: 'wfa.presetOutcome.revise', merged: 'wfa.presetOutcome.merged',
  held: 'wfa.presetOutcome.held', uncertain: 'wfa.presetOutcome.uncertain',
};

/** Display name for a list/detail entry; release presets show their product name. */
export function useWorkflowName(): (w: Pick<AuthorSummary, 'identity' | 'origin' | 'name'>) => string {
  const { t } = useTranslation();
  return w => (w.origin === 'release' && PRESET_NAMES[w.identity] ? t(PRESET_NAMES[w.identity]) : w.name.trim());
}
export function usePresetNodeName(): (id: string) => string {
  const { t } = useTranslation();
  return id => (PRESET_NODES[id] ? t(PRESET_NODES[id]) : id);
}

export interface ViewNode {
  key: string; name: string; responsibilities: string[];
  /** One row per authored (or shipped) path; "Can't proceed" is shown separately. */
  paths: Array<{ label: string; resolved: Resolved; auto?: boolean; hold?: boolean }>;
}

/** Read-only view model for a saved org document or a shipped preset definition. */
export function useDetailNodes(): (d: AuthorDetail) => ViewNode[] | null {
  const { t } = useTranslation();
  const presetNode = usePresetNodeName();
  return d => {
    if (d.origin === 'org') {
      const nodes = d.document.nodes;
      return nodes.map((n, i) => ({ key: n.key, name: n.name.trim(), responsibilities: [n.responsibilities],
        paths: n.paths.map(p => ({ label: p.label.trim(), auto: p.to.kind === 'auto',
          resolved: p.to.kind === 'complete' || (p.to.kind === 'auto' && i === nodes.length - 1) ? { kind: 'complete' as const }
            : p.to.kind === 'auto' ? { kind: 'node' as const, key: nodes[i + 1].key, index: i + 1 }
              : (() => { const j = nodes.findIndex(x => x.key === (p.to as { key: string }).key); return j < 0 ? { kind: 'missing' as const } : { kind: 'node' as const, key: nodes[j].key, index: j }; })() })) }));
    }
    const def = parseSetupDefinition(JSON.stringify(d.definition));
    if (!def) return null;
    const ids = def.nodes.map(n => n.id);
    return def.nodes.map(n => ({ key: n.id, name: presetNode(n.id), responsibilities: n.responsibilities,
      paths: n.outcomes.filter(o => o.outcome !== 'BLOCK').map(o => {
        const label = PRESET_OUTCOMES[o.outcome] ? t(PRESET_OUTCOMES[o.outcome]) : o.outcome;
        if (o.edge.action === 'next') {
          const j = ids.indexOf(o.edge.node);
          return { label, resolved: j < 0 ? { kind: 'missing' as const } : { kind: 'node' as const, key: o.edge.node, index: j } };
        }
        if (o.edge.action === 'terminal') return { label, resolved: { kind: 'complete' as const } };
        return { label, resolved: { kind: 'none' as const }, hold: true };
      }) }));
  };
}

export function nodeLabelOf(names: string[], untitled: string): (index: number) => string {
  return index => `${index + 1} · ${names[index] || untitled}`;
}
export const editorNames = (s: EditorState): string[] => s.nodes.map(n => n.name.trim());

export function HoldText(): JSX.Element {
  const { t } = useTranslation();
  return <span className="text-attention-text inline-flex items-center gap-1.5 text-body-sm font-semibold"><Lock aria-hidden="true" className={iconCls} />{t('wfa.holdsForManager')}</span>;
}
