/** Saved definition (THR-424 v4): numbered nodes, responsibilities and labelled destinations. */
import { Link, Navigate, useLocation, useParams } from 'react-router-dom';
import { Lock, Pencil } from 'lucide-react';
import { Button } from '@/design-system/primitives/Button';
import { PageTitle } from '@/design-system/patterns/PageTitle';
import { useTranslation } from '@/hooks/i18n';
import { ApiError } from '@/lib/api';
import type { AuthorDetail } from '@/hooks/workflowAuthoring';
import { errorCode, isSetupUnavailable, useAuthorWorkflow, usePendingSaves, useRetire, wasRetired, type SavedFlash } from './hooks';
import { summaryOf } from './model';
import { Banner, CantProceedRow, DestinationText, EntryTag, HoldText, NodeNumber, PresetTag, SetupUnavailable, isWithdrawnPreset, nodeLabelOf, useDetailNodes, useWorkflowName } from './parts';
import { Breadcrumbs } from './Breadcrumbs';
import { CreatedBy } from './CreatedBy';
import { PendingRetireBanner, RetireButton, RetireDialog, RetireRecoveryDetail } from './RetireDialog';
import { RunAdmission } from './RunAdmission';

export function WorkflowDetail(): JSX.Element {
  const { slug = '', definitionId = '' } = useParams();
  const { t } = useTranslation();
  const q = useAuthorWorkflow(slug, definitionId);
  const flash = (useLocation().state as SavedFlash | null) ?? undefined;
  const name = useWorkflowName();
  const journal = usePendingSaves(slug);
  // A workflow this page confirmed deleted: its detail URL (for example browser Back) lands on the list.
  if (wasRetired(slug, definitionId)) return <Navigate replace to={`/orgs/${slug}/workflows`} />;
  // A withdrawn preset (from an older server or a cached read) gets the existing Not found state.
  const withdrawn = q.isSuccess && isWithdrawnPreset(q.data);
  const missing = withdrawn || q.isError && q.error instanceof ApiError && q.error.status === 404;
  if (missing) {
    // A 404 alone proves nothing. Only this browser's persisted, verified Delete receipt redirects; an
    // unresolved Delete of this definition offers Check status (its original request); anything else is Not found.
    if (!journal.ready) return <><Breadcrumbs current={t('wfa.loadingShort')} /><p aria-busy="true" className="text-text-muted">{t('wfa.detailLoading')}</p></>;
    if (journal.retiredDefinitions.has(definitionId)) return <Navigate replace to={`/orgs/${slug}/workflows`} />;
    const claim = journal.retireClaims.find(c => c.definition === definitionId);
    if (claim) return <RetireRecoveryDetail slug={slug} claim={claim} />;
  }
  if (q.isPending) return <><Breadcrumbs current={t('wfa.loadingShort')} /><p aria-busy="true" className="text-text-muted">{t('wfa.detailLoading')}</p></>;
  if (q.isError || withdrawn) {
    return <><Breadcrumbs current={missing ? t('wfa.notFoundCrumb') : t('wfa.detailErrorCrumb')} />
      <div role="alert" className="border-border-default bg-surface-raised flex max-w-290 flex-col items-start gap-2 rounded-lg border p-6">
        {isSetupUnavailable(q.error) ? <SetupUnavailable heading="h1" code={errorCode(q.error)} onCheck={() => void q.refetch()} />
          : <><h1 className="font-display text-text-primary text-lg">{missing ? t('wfa.notFound') : t('wfa.detailError')}</h1>
            <p className="text-text-muted text-sm">{missing ? t('wfa.notFoundBody') : <span className="font-mono text-xs">{errorCode(q.error)}</span>}</p>
            {missing ? <Button asChild variant="outline"><Link to={`/orgs/${slug}/workflows`}>{t('wfa.backToList')}</Link></Button>
              : <Button variant="outline" onClick={() => void q.refetch()}>{t('wfa.retry')}</Button>}</>}
      </div></>;
  }
  return <Loaded d={q.data} slug={slug} flash={flash} title={name(q.data)} />;
}

/**
 * Round-6 rule 6: this workflow's editor is open in another tab of this browser. This tab shows
 * the saved definition read-only, with no take-over and no Edit, Save, Check or Discard.
 */
export function WorkflowOpenElsewhere({ d, slug, title }: { d: AuthorDetail; slug: string; title: string }): JSX.Element {
  return <Loaded d={d} slug={slug} title={title} openElsewhere />;
}

function Loaded({ d, slug, flash, title, openElsewhere = false }: { d: AuthorDetail; slug: string; flash?: SavedFlash; title: string; openElsewhere?: boolean }): JSX.Element {
  const { t } = useTranslation();
  const nodes = useDetailNodes()(d);
  // Founder-only on the server (actions include 'retire'); never in a tab where another tab edits it (rule 6).
  const retirable = !openElsewhere && d.actions.includes('retire');
  const preset = d.origin === 'release';
  const retire = useRetire(slug, d, title);
  // ONE journal snapshot for this page: the pending Delete shown here and the retirement RunAdmission
  // honours come from the same verified read (a remounted panel never starts its own, empty read).
  const journal = usePendingSaves(slug);
  // The journal claim this page displays; the banner's Check status binds it at click time.
  const shownClaim = journal.retireClaims.find(c => c.command.identity === d.identity);
  const pendingRetire = (!!shownClaim || retire.unresolved) && retirable;
  // While a Delete from this browser is unconfirmed the editor can't open, so Edit is not offered.
  const canEdit = !openElsewhere && d.actions.includes('edit') && d.origin === 'org';
  const editable = canEdit && !pendingRetire;
  const label = nodeLabelOf(nodes?.map(n => n.name) ?? [], t('wfa.untitledNode'));
  return <div className="max-w-290">
    <Breadcrumbs current={title} />
    {flash?.saved && <Banner tone="ok"><span className="wrap-anywhere">{t('wfa.savedFlash', { name: flash.saved })}</span></Banner>}
    {flash?.savedNewer && <Banner tone="warn">{t('wfa.savedNewer')}</Banner>}
    {openElsewhere && <Banner tone="warn" role="status" action={<Button asChild variant="outline" size="sm"><Link to={`/orgs/${slug}/workflows`}>{t('wfa.backToList')}</Link></Button>}>
      <strong>{t('wfa.lockedTitle')}</strong> {t('wfa.lockedBody')}</Banner>}
    <PageTitle className="mt-2.5 mb-5 sm:items-end" title={<><span className="wrap-anywhere">{title}</span>{d.origin === 'release' && <span className="ml-2 align-middle"><PresetTag /></span>}</>}
      lede={<>{t('wfa.detailLede', { count: d.node_count, paths: t(summaryOf(d.node_count, d.path_count) === 'several' ? 'wfa.severalPaths' : 'wfa.onePath') })}
        <CreatedBy w={d} slug={slug} className="text-text-secondary text-body-sm mt-1 block wrap-anywhere" /></>}
      actions={(editable || retirable) && <>{retirable && <RetireButton flow={retire} preset={preset} name={title} claim={shownClaim} />}{editable && <Button asChild><Link to={`/orgs/${slug}/workflows/w/${encodeURIComponent(d.definition_id)}/edit`}><Pencil aria-hidden="true" />{t('wfa.editWorkflow')}</Link></Button>}</>} />
    {pendingRetire && <PendingRetireBanner flow={retire} claim={shownClaim} />}
    {retirable && <RetireDialog flow={retire} preset={preset} name={title} slug={slug} />}
    {d.origin === 'release' && <Banner tone="info" role="note"><strong>{t('wfa.presetBannerTitle')}</strong> {t('wfa.presetBanner')}</Banner>}
    {d.origin === 'org' && !openElsewhere && !pendingRetire && <RunAdmission key={d.definition_id} d={d} journal={journal} />}
    {d.origin === 'org' && !canEdit && !openElsewhere && <Banner tone="info" role="note"><Lock aria-hidden="true" className="mr-1 inline size-3.5" />{t('wfa.readOnly')}</Banner>}
    {!nodes ? <p role="alert">{t('seqwf.defUnparsed')}</p>
      : <ol aria-label={t('wfa.nodesAria')} className="grid gap-3">{nodes.map((n, i) => <li key={n.key} className="border-border-default bg-surface-raised rounded-lg border px-4.5 py-4">
        <div className="mb-2.5 flex items-center gap-2.5">
          <NodeNumber n={i + 1} />
          <h2 className="m-0 text-h3 font-semibold wrap-anywhere"><span className="sr-only">{t('wfa.nodeSr', { n: i + 1 })} </span>{n.name}</h2>
          {i === 0 && <EntryTag />}
        </div>
        <div className="pl-8.5">
          <h3 className="text-text-secondary mb-1 text-xs font-semibold">{t('wfa.responsibilities')}</h3>
          {n.responsibilities.length === 1 ? <p className="text-text-primary mb-3 max-w-prose text-sm whitespace-pre-wrap wrap-anywhere">{n.responsibilities[0]}</p>
            : <ul className="mb-3 ml-5 max-w-prose list-disc text-sm wrap-anywhere">{n.responsibilities.map((r, k) => <li key={k}>{r}</li>)}</ul>}
          <h3 className="text-text-secondary mb-1.5 text-xs font-semibold">{t(n.paths.length > 1 ? 'wfa.nextPathsChoose' : 'wfa.nextPath')}</h3>
          <ul className="grid gap-1.5">
            {n.paths.map((p, k) => <li key={k} className="border-border-default bg-surface-sunken flex flex-wrap items-center gap-x-2.5 gap-y-1 rounded-sm border px-2.5 py-1.5">
              <span className="text-text-primary min-w-35 text-sm font-semibold wrap-anywhere">{p.label}</span>
              {p.hold ? <HoldText /> : <DestinationText resolved={p.resolved} nodeLabel={label} from={i} />}
            </li>)}
            <CantProceedRow />
          </ul>
        </div>
      </li>)}</ol>}
  </div>;
}
