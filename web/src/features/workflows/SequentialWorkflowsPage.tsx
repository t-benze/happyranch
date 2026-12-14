/**
 * Historical definition overview and run detail. Agents initiate runs from their
 * tasks; no view has a start, retry, reassign or merge control. The Workflows tab
 * itself (founder definitions) is `WorkflowsRoutes`; Setup is in Settings.
 */
import type { ReactNode } from 'react';
import { Link, useParams } from 'react-router-dom';
import { ContentWrap } from '@/design-system/layouts/ContentWrap/ContentWrap';
import { useTranslation } from '@/hooks/i18n';
import { useSequentialDefinition } from '@/hooks/workflows';
import { parseDefinition, type DefEdge, type DefView } from '@/lib/workflowSequentialView';
import { WorkflowSetupStatusCard } from '@/shared/workflows/SequentialTaskBanner';
import { SequentialRunDetail } from './SequentialRunDetail';
import { ReadOnlyNote, ReadState } from '@/shared/workflows/SequentialCommon';

export function SequentialWorkflowsPage({ view }: { view: 'definition' | 'run' }): JSX.Element {
  const { slug = '', definitionId = '', runId = '' } = useParams();
  const { t } = useTranslation();
  const base = `/orgs/${slug}/workflows`;
  // THR-424 v4: Runs and Setup are no longer Workflows sub-tabs. A run's detail and a
  // historical definition stay reachable by link (task run cards, run history).
  return <ContentWrap>
    <nav aria-label={t('seqwf.breadcrumb')} className="text-text-muted mb-3 flex flex-wrap items-center gap-1 text-xs">
      <Link className="hover:underline" to={base}>{t('seqwf.title')}</Link>
      <span aria-hidden="true">›</span><span className="text-text-primary font-mono wrap-anywhere">{view === 'run' ? runId : definitionId}</span>
    </nav>
    {view === 'definition'
      ? <DefinitionOverview key={JSON.stringify([slug, definitionId])} id={definitionId} setupCard={<WorkflowSetupStatusCard key={slug} />} />
      : <SequentialRunDetail key={JSON.stringify([slug, runId])} slug={slug} runId={runId} setupCard={<WorkflowSetupStatusCard key={slug} />} />}
  </ContentWrap>;
}

export function useEdgeText(): (outcome: string, edge: DefEdge) => string {
  const { t } = useTranslation();
  return (outcome, e) => e.action === 'next'
    ? t(e.consume_counter ? 'seqwf.edge.return' : 'seqwf.edge.next', { outcome, node: e.node })
    : e.action === 'hold' ? t('seqwf.edge.hold', { outcome })
      : e.action === 'fail' ? t('seqwf.edge.fail', { outcome, code: e.code })
        : t('seqwf.edge.terminal', { outcome, condition: e.condition });
}

/** The setup card keeps one tree slot in every read state (loading, error, loaded) so it never remounts. */
function DefinitionOverview({ id, setupCard }: { id: string; setupCard: ReactNode }): JSX.Element {
  const { t } = useTranslation();
  const q = useSequentialDefinition(id);
  return <>
    <ReadState q={q}>{() => <h1 className="font-display text-h1 text-text-primary wrap-anywhere">{t('seqwf.versionLink', { identity: q.data!.pin.identity, version: q.data!.pin.version })}</h1>}</ReadState>
    {setupCard}
    {!q.isError && q.data && <DefinitionLoaded d={q.data} />}
  </>;
}

function DefinitionLoaded({ d }: { d: NonNullable<ReturnType<typeof useSequentialDefinition>['data']> }): JSX.Element {
  const { t } = useTranslation();
  const parsed = parseDefinition(d.definition_json);
  return <>
    <ReadOnlyNote />
    <dl className="text-text-muted mt-3 grid grid-cols-1 gap-x-4 gap-y-1 text-xs sm:grid-cols-2">
      <div><dt className="inline">{t('seqwf.definitionDigest')} </dt><dd className="inline font-mono break-all">{d.pin.definition_digest}</dd></div>
      <div><dt className="inline">{t('seqwf.sourceDigest')} </dt><dd className="inline font-mono break-all">{d.pin.source_digest}</dd></div>
    </dl>
    {parsed ? <DefinitionBody def={parsed} /> : <section className="mt-4"><p>{t('seqwf.defUnparsed')}</p><pre className="mt-2 text-xs whitespace-pre-wrap break-all">{d.definition_json}</pre></section>}
  </>;
}

function DefinitionBody({ def }: { def: DefView }): JSX.Element {
  const { t } = useTranslation();
  const edgeText = useEdgeText();
  return <>
    <p className="text-text-primary mt-3">{def.description}</p>
    <section className="mt-6" aria-labelledby="seqwf-process">
      <h2 id="seqwf-process" className="text-h2 text-text-primary">{t('seqwf.process')}</h2>
      <ol className="mt-3 flex flex-col gap-3">{def.nodes.map((n, index) => <li key={n.id} className="border-border-default bg-surface-raised rounded-lg border p-4 text-sm wrap-anywhere">
        <h3 className="font-medium">{t('seqwf.nodeHeading', { index: index + 1, node: n.id, role: n.role })}{n.id === def.entry ? ` · ${t('seqwf.entry')}` : ''}</h3>
        <p className="text-text-muted mt-2 text-xs">{t('seqwf.responsibilities')}</p>
        <ul className="ml-6 list-disc">{n.responsibilities.map((r, i) => <li key={i}>{r}</li>)}</ul>
        <p className="text-text-muted mt-2 text-xs">{t('seqwf.inputs')}</p>
        <p className="font-mono text-xs">{n.inputs.map(i => `${i.name} ← ${i.source}${i.required ? '' : ` (${t('seqwf.optional')})`}`).join(' · ') || '—'}</p>
        <p className="text-text-muted mt-2 text-xs">{t('seqwf.output')}</p>
        <p className="font-mono text-xs">{`${n.output.slot}: ${n.output.type}`}</p>
        <p className="text-text-muted mt-2 text-xs">{t('seqwf.checks')}</p>
        <p className="font-mono text-xs">{n.checks.join(' · ')}</p>
        <p className="text-text-muted mt-2 text-xs">{t('seqwf.outcomes')}</p>
        <ul className="ml-6 list-disc">{n.outcomes.map(o => <li key={o.outcome}>{edgeText(o.outcome, o.edge)}</li>)}</ul>
      </li>)}</ol>
    </section>
    <section className="mt-6 grid grid-cols-1 gap-3 md:grid-cols-2">
      <div className="border-border-default rounded-lg border p-4 text-sm wrap-anywhere">
        <h2 className="text-h2 text-text-primary">{t('seqwf.roles')}</h2>
        <ul className="mt-2 flex flex-col gap-1">{def.roles.map(r => <li key={r.name}><span className="font-medium">{r.name}</span> — {t('seqwf.roleLine', { eligibility: r.eligibility, independent: r.independentOf.join(', ') || '—' })}</li>)}</ul>
      </div>
      <div className="border-border-default rounded-lg border p-4 text-sm wrap-anywhere">
        <h2 className="text-h2 text-text-primary">{t('seqwf.limitsHeading')}</h2>
        <p className="mt-2">{t('seqwf.limits', { returns: def.limits.content_returns, epochs: def.limits.max_content_epochs, visits: def.limits.max_visits, events: def.limits.max_events })}</p>
        <p className="text-text-muted mt-2 text-xs">{t('seqwf.runInputs')}</p>
        <p className="font-mono text-xs">{def.inputs.map(i => `${i.name}: ${i.contract}`).join(' · ')}</p>
        <p className="text-text-muted mt-2 text-xs">{t('seqwf.terminals')}</p>
        <ul className="font-mono text-xs">{def.terminals.map(c => <li key={c.name}>{`${c.name}: ${c.output} [${c.requires.join(', ')}]`}</li>)}</ul>
        <p className="text-text-muted mt-2 text-xs">{t('seqwf.noRepositoryInSetup')}</p>
      </div>
    </section>
  </>;
}
