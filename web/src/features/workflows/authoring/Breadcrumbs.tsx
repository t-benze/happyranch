import { Link, useParams } from 'react-router-dom';
import { useTranslation } from '@/hooks/i18n';

/** Workflows › [parent] › current. Leaving a dirty editor is confirmed by its navigation blocker. */
export function Breadcrumbs({ parent, current }: { parent?: { label: string; to: string }; current?: string }): JSX.Element {
  const { slug = '' } = useParams();
  const { t } = useTranslation();
  const sep = <span aria-hidden="true">›</span>;
  return <nav aria-label={t('seqwf.breadcrumb')} className="text-text-muted mb-3 flex flex-wrap items-center gap-1 text-xs">
    {current ? <Link className="hover:underline" to={`/orgs/${slug}/workflows`}>{t('seqwf.title')}</Link>
      : <span aria-current="page" className="text-text-primary">{t('seqwf.title')}</span>}
    {parent && <>{sep}<Link className="hover:underline wrap-anywhere" to={parent.to}>{parent.label}</Link></>}
    {current && <>{sep}<span aria-current="page" className="text-text-primary wrap-anywhere">{current}</span></>}
  </nav>;
}
