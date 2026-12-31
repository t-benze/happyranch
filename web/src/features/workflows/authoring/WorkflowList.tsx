/** Workflows list (THR-424 v4): definitions only; no runs, launch, assignment or admission. */
import { useCallback, useLayoutEffect, useRef, useState } from 'react';
import { Link, useLocation, useNavigate, useParams } from 'react-router-dom';
import { Pencil, Plus } from 'lucide-react';
import { Button } from '@/design-system/primitives/Button';
import { PageTitle } from '@/design-system/patterns/PageTitle';
import { useTranslation } from '@/hooks/i18n';
import { useSequentialSettingsFence } from '@/hooks/workflows';
import type { AuthorSummary } from '@/hooks/workflowAuthoring';
import { ApiError } from '@/lib/api';
import type { RetireClaim } from '@/lib/workflowDrafts';
import { OriginalOperation } from '@/shared/workflows/SequentialSetup';
import { errorCode, isSetupUnavailable, ListRetireNotice, useCreateAdmission, usePendingSaves, useRetire, wasRetired, withoutRetired, type PendingCreate, type PendingSaves, type RetireFlow, type SavedFlash } from './hooks';
import { summaryOf } from './model';
import { Banner, PresetTag, SetupUnavailable, Tag, isWithdrawnPreset, usePresetNodeName, useWorkflowName } from './parts';
import { Breadcrumbs } from './Breadcrumbs';
import { CreatedBy } from './CreatedBy';
import { RetireButton, RetireDialog, UnlistedRetires } from './RetireDialog';

export const detailPath = (slug: string, id: string): string => `/orgs/${slug}/workflows/w/${encodeURIComponent(id)}`;

export function WorkflowList(): JSX.Element {
  const { slug = '' } = useParams();
  const { t } = useTranslation();
  const navigate = useNavigate();
  // Creating is founder-only: New workflow shows only after a fresh successful read of the
  // Founder-only list in this mount (useCreateAdmission). Never while loading, on cached
  // data still refreshing, or on an unreadable list.
  const { q, allowed: canCreate, partial, restart } = useCreateAdmission(slug);
  const pending = usePendingSaves(slug, { includeSending: true });
  // WorkflowsPage remounts per org and view. A late PUT and a journal check
  // can confirm the same operation, even after the sending row disappears.
  const { key, state } = useLocation();
  const active = useRef<string | null>(null);
  const [notice, setNotice] = useState<{ key: string; flash: SavedFlash }>();
  useLayoutEffect(() => {
    active.current = key;
    return () => { active.current = null; };
  }, [key]);
  const notify = useCallback((flash: SavedFlash) => {
    if (active.current === key) setNotice({ key, flash });
  }, [key]);
  const flash = notice?.key === key ? notice.flash : state as SavedFlash | null;
  // A row this page confirmed deleted never comes back from a list read that was already in flight.
  // A withdrawn preset from an older server or cached read is never offered (no row, link or edit).
  // A paused replacement hasn't started page one, so both the preview and
  // any cached success still belong to the previous read.
  const loading = q.isPending || q.fetchStatus !== 'idle';
  const visible = q.isFetching ? partial : !loading && q.isSuccess ? q.data : [];
  const rows = withoutRetired(slug, visible).filter(w => !isWithdrawnPreset(w) && !pending.retiredDefinitions.has(w.definition_id));
  // Unresolved Deletes whose workflow isn't listed (a committed Delete hides it): recovery by the
  // persisted claim alone. While the list is loading, nothing is known yet; when it fails, all of them.
  const listed = new Set(rows.map(w => w.identity));
  const unlisted = !loading ? pending.retireClaims.filter(c => !listed.has(c.command.identity)) : [];
  // An unconfirmed org workflow run setting (Allow runs from a detail view) keeps its read-only
  // original-only Check here, and a refused conflict its explicit release from a qualifying read,
  // even after that workflow is gone (THR-436 recovery, shared memory).
  const runFence = useSequentialSettingsFence();
  const runOriginal = (runFence?.phase === 'uncertain' || runFence?.phase === 'conflict') && runFence.command.definition.identity.startsWith('org/') ? runFence : null;
  return <ListRetireNotice.Provider value={notify}><div className="max-w-290">
    <Breadcrumbs />
    <PageTitle className="mt-2.5 mb-5 sm:items-end" title={t('seqwf.title')} lede={t('wfa.listLede')}
      actions={<>
        <Button variant="outline" onClick={restart}>{t('workflows.refresh')}</Button>
        {canCreate && <Button onClick={() => navigate(`/orgs/${slug}/workflows/new`)}><Plus aria-hidden="true" />{t('wfa.new')}</Button>}
      </>} />
    {flash?.savedUnlisted && <Banner tone="warn">{t('wfa.savedUnlisted')}</Banner>}
    {flash?.retired !== undefined && <Banner tone="ok"><span className="wrap-anywhere">{t(flash.retiredPreset ? 'wfa.retire.flashPreset' : 'wfa.retire.flash', { name: flash.retired })}</span></Banner>}
    <PendingCreates slug={slug} creates={pending.creates} />
    <UnlistedRetires key={key} slug={slug} claims={unlisted} />
    {runOriginal && <div className="mb-4"><OriginalOperation key={runOriginal.command.operation_key} slug={slug} fence={runOriginal} manualRefresh note="wfa.runs.originalNote" /></div>}
    {!loading && q.isError && <div role="alert" className="border-border-default bg-surface-raised flex flex-col items-center gap-2 rounded-lg border p-6 text-center">
      {isSetupUnavailable(q.error) ? <SetupUnavailable code={errorCode(q.error)} onCheck={() => void q.refetch()} />
        : <><h2 className="font-display text-text-primary text-lg">{t('wfa.listError')}</h2>
          <p className="text-text-muted text-sm">{t('wfa.listErrorBody')}</p>
          <p className="text-text-muted font-mono text-xs">{errorCode(q.error)}</p>
          <Button variant="outline" onClick={() => void q.refetch()}>{t('wfa.retry')}</Button></>}
    </div>}
    {!loading && q.isSuccess && !rows.length && <div className="border-border-default bg-surface-raised rounded-lg border p-6 text-center">
      <h2 className="font-display text-text-primary text-lg">{t('wfa.listEmpty')}</h2>
      <p className="text-text-muted mt-1 text-sm">{t('wfa.listEmptyBody')}</p>
    </div>}
    <WorkflowRows key={`rows-${key}`} slug={slug} rows={rows} pending={pending} loading={loading} error={q.error} />
    {loading && <p role="status" aria-busy="true" className="text-text-muted p-6 text-center">{t('wfa.listLoading')}</p>}
  </div></ListRetireNotice.Provider>;
}

/** A refresh can temporarily remove every row. Keep only the active interaction's owner,
 * never a stale row or a grant. A different target or a revoked action starts fresh. */
function WorkflowRows({ slug, rows, pending, loading, error }: {
  slug: string; rows: readonly AuthorSummary[]; pending: PendingSaves; loading: boolean; error: unknown;
}): JSX.Element | null {
  const { t } = useTranslation();
  const [active, setActive] = useState<AuthorSummary | null>(null);
  const denied = error instanceof ApiError && (error.status === 401 || error.status === 403);
  const retained = active && !denied && !wasRetired(slug, active.definition_id)
    && !rows.some(w => w.identity === active.identity || w.definition_id === active.definition_id) ? active : null;
  if (!rows.length && !retained) return null;
  const items = retained ? [...rows, retained] : rows;
  return <ul hidden={!rows.length} aria-label={t('seqwf.title')} className="flex flex-col gap-2.5">
    {items.map(w => <RowRetire key={JSON.stringify([w.identity, w.definition_id, w.version, w.definition_digest, w.origin, w.actions.includes('retire')])}
      w={w} slug={slug} listed={w !== retained} loading={loading} pending={pending} setActive={setActive} />)}
  </ul>;
}

function RowRetire({ w, slug, listed, loading, pending, setActive }: {
  w: AuthorSummary; slug: string; listed: boolean; loading: boolean; pending: PendingSaves;
  setActive: React.Dispatch<React.SetStateAction<AuthorSummary | null>>;
}): JSX.Element {
  const name = useWorkflowName()(w);
  const retire = useRetire(slug, w, name);
  const { kind } = retire.phase;
  // Keep the flow from activation, including the locked detail read and
  // any notice. Only Check and refusal survive terminal row loss. An
  // unresolved send then belongs to the journal.
  const keep = kind === 'uncertain' || kind === 'refused'
    || ((listed || loading) && kind !== 'closed');
  useLayoutEffect(() => {
    if (!keep) return;
    setActive(w);
    return () => setActive(current => current === w ? null : current);
  }, [keep, w, setActive]);
  return <>
    {listed && <Row w={w} slug={slug} name={name} retire={retire} pending={pending.identities.has(w.identity)}
      retiring={pending.retires.has(w.identity)} shownClaim={pending.retireClaims.find(c => c.command.identity === w.identity)} />}
    {w.actions.includes('retire') && <RetireDialog flow={retire} preset={w.origin === 'release'} name={name} slug={slug} canConfirm={listed} />}
  </>;
}

function Row({ w, slug, name, retire, pending, retiring, shownClaim }: {
  w: AuthorSummary; slug: string; name: string; retire: RetireFlow; pending: boolean; retiring: boolean; shownClaim?: RetireClaim;
}): JSX.Element {
  const { t } = useTranslation();
  const presetNode = usePresetNodeName();
  const names = w.origin === 'release' ? w.node_names.map(presetNode) : w.node_names;
  const shown = names.slice(0, 4);
  const retirable = w.actions.includes('retire');
  const unconfirmed = retirable && (retiring || retire.unresolved);
  // While a Delete from this browser is unconfirmed the editor can't open, so Edit is not offered.
  const editable = w.actions.includes('edit') && !unconfirmed;
  // The whole row opens the workflow: the title link is stretched over the row (no row onClick, so
  // clicks in the portaled dialog never navigate) and the real inner controls sit above it. Only the
  // controls are raised, so the gap between them still opens the row; Delete gets its own raised box
  // because a disabled button ignores pointer events and must not fall through to the row link.
  return <li className="border-border-default bg-surface-raised hover:border-border-strong hover:bg-surface-hover has-[[data-row-link]:focus-visible]:ring-ring relative flex items-center gap-3.5 rounded-lg border px-4 py-3.5 transition-colors has-[[data-row-link]:focus-visible]:ring-2">
    <div className="flex min-w-0 flex-1 flex-col gap-y-0.5">
      <div className="flex flex-wrap items-center gap-x-2.5"><h2 className="font-display m-0 min-w-0 text-lg font-medium wrap-anywhere"><Link data-row-link className="text-text-primary outline-none after:absolute after:inset-0 after:rounded-lg hover:underline" to={detailPath(slug, w.definition_id)}>{name}</Link></h2>
        {w.origin === 'release' && <PresetTag />}
        {pending && <Tag tone="danger">{t('wfa.pendingTag')}</Tag>}
        {unconfirmed && <Tag tone="danger">{t('wfa.retire.pendingTag')}</Tag>}</div>
      <div className="text-text-secondary text-caption">
        {t('wfa.nodeCount', { count: w.node_count })} · {t(summaryOf(w.node_count, w.path_count) === 'several' ? 'wfa.severalPaths' : 'wfa.onePath')}
      </div>
      <CreatedBy w={w} slug={slug} nameTo={detailPath(slug, w.definition_id)} />
      <div className="text-text-primary truncate text-body-sm"><span className="sr-only">{t('wfa.nodesSr')} </span>
        {shown.map((n, i) => <span key={i}>{i > 0 && <span aria-hidden="true" className="text-text-muted mx-1.5">·</span>}{n}</span>)}
        {names.length > 4 && <span className="text-text-secondary font-semibold"> {t('wfa.more', { count: names.length - 4 })}</span>}
      </div>
    </div>
    {(editable || retirable) && <div className="flex gap-0.5">
      {editable && <Button asChild variant="ghost" size="icon" className="relative z-10"><Link to={`${detailPath(slug, w.definition_id)}/edit`} aria-label={t('wfa.editNamed', { name })}><Pencil aria-hidden="true" /></Link></Button>}
      {retirable && <span className="relative z-10 flex"><RetireButton flow={retire} preset={w.origin === 'release'} name={name} icon claim={shownClaim} /></span>}
    </div>}
  </li>;
}

/**
 * First saves from this browser that never confirmed. Their identity is unknown, so they
 * are never matched to a listed workflow; each links to its original draft, where Check
 * save status reads that original request.
 */
export function PendingCreates({ slug, creates }: { slug: string; creates: readonly PendingCreate[] }): JSX.Element | null {
  const { t } = useTranslation();
  if (!creates.length) return null;
  return <section aria-labelledby="wf-pending-creates" className="border-attention/35 bg-attention-soft mb-4 rounded-lg border px-4 py-3.5">
    <h2 id="wf-pending-creates" className="text-text-primary text-body-sm font-semibold">{t('wfa.pendingCreatesTitle', { count: creates.length })}</h2>
    <p className="text-text-secondary mt-0.5 text-caption">{t('wfa.pendingCreatesBody')}</p>
    <ul className="mt-2 grid gap-1.5">{creates.map(c => <li key={c.key} className="flex flex-wrap items-center gap-x-2.5 gap-y-1">
      <Link className="text-text-primary text-sm font-semibold wrap-anywhere hover:underline" to={`/orgs/${slug}/workflows/new/${c.key}`}>
        {c.name || t('wfa.untitledWorkflow')}</Link>
      <Tag tone="danger">{t('wfa.pendingTag')}</Tag>
      <span className="text-text-muted text-caption">{t('wfa.pendingCreateCheck')}</span>
    </li>)}</ul>
  </section>;
}
