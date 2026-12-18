import { Link, useParams } from 'react-router-dom';
import { useQueryClient } from '@tanstack/react-query';
import {
  Drawer,
  DrawerContent,
  DrawerTitle,
} from '@/design-system/primitives/Drawer';
import { IdBadge } from '@/design-system/patterns/IdBadge';
import { Markdown } from '@/design-system/patterns/Markdown';
import { Button } from '@/design-system/primitives/Button';
import { retiredSuccessor, useKBEntry, useKbRoutes } from '@/hooks/kb';
import { useTasksRoutes } from '@/hooks/tasks';
import { useTranslation } from '@/hooks/i18n';
import { relativeKbAge } from './strings';

export interface KbEntryDetailPaneProps {
  /** Requested slug, including historical links. */
  entrySlug: string;
  /** Called when the drawer closes. */
  onClose: () => void;
}

export function KbEntryDetailPane({
  entrySlug,
  onClose,
}: KbEntryDetailPaneProps): JSX.Element {
  const { t, locale } = useTranslation();
  const queryClient = useQueryClient();
  const { slug: orgSlug } = useParams<{ slug: string }>();
  const kbRoutes = useKbRoutes();
  const tasksRoutes = useTasksRoutes();

  const entryQuery = useKBEntry(entrySlug);
  const successor = retiredSuccessor(entryQuery.error);
  const entry = successor ? undefined : entryQuery.data;

  return (
    <Drawer open onOpenChange={(o) => !o && onClose()}>
      <DrawerContent className="flex flex-col max-sm:w-full">
        {/* Header */}
        <header className="border-b border-border-default p-4">
          {entry ? (
            <>
              <div className="text-text-muted font-mono text-xs tabular-nums">{entrySlug}</div>
              <DrawerTitle className="font-display text-text-primary mt-1 text-lg font-medium">
                {entry.title}
              </DrawerTitle>
              <p className="text-text-muted mt-1 text-xs">
                {t('kb.entryMeta', { type: entry.type, age: relativeKbAge(entry.updated_at, locale, t), author: t('kb.authoredBy', { agent: entry.authored_by }) })}
              </p>
              {entry.tags.length > 0 && (
                <div className="mt-1.5 flex flex-wrap gap-1.5">
                  {entry.tags.map((t) => (
                    <span key={t} className="inline-flex items-center rounded-full bg-surface-sunken px-2 py-0.5 text-xs text-text-muted border border-border-subtle">
                      {t}
                    </span>
                  ))}
                </div>
              )}
            </>
          ) : (
            <>
              <div className="text-text-muted font-mono text-xs tabular-nums">
                {entrySlug}
              </div>
              <DrawerTitle className="font-display text-text-primary mt-1 text-lg font-medium">
                {successor ? t('kb.retired') : t('kb.drawerLoading')}
              </DrawerTitle>
            </>
          )}
        </header>

        {/* Body */}
        <section className="flex-1 overflow-y-auto p-4">
          {entryQuery.isLoading ? (
            <div className="animate-pulse space-y-4 p-2">
              <div className="bg-surface-raised h-4 w-3/4 rounded-sm" />
              <div className="bg-surface-raised h-4 w-1/2 rounded-sm" />
              <div className="bg-surface-raised h-32 rounded-sm" />
            </div>
          ) : successor ? (
            <Link
              className="text-accent-default break-words hover:underline"
              to={kbRoutes.detail(successor)}
            >
              {t('kb.survivor', { slug: successor })}
            </Link>
          ) : entryQuery.isError ? (
            <div className="text-center space-y-3 p-4">
              <p className="text-feedback-danger text-sm">
                {t('kb.entryError')}
              </p>
              <Button
                size="sm"
                variant="outline"
                onClick={() =>
                  queryClient.invalidateQueries({
                    queryKey: ['kb-entry', orgSlug, entrySlug],
                  })
                }
              >
                {t('kb.retry')}
              </Button>
            </div>
          ) : entry ? (
            <div className="space-y-4">
              <Markdown body={entry.body} mermaidLoadingLabel={t('common.mermaidLoading')} remoteImageLabel={t('common.remoteImageBlocked')} />

              {/* Source task badge */}
              {entry.source_task && (
                <p className="text-text-muted mt-8 text-xs">
                  {entry.source_task.startsWith('DREAM-') ? (
                    <>{t('kb.sourceDreamLabel')} <code>{entry.source_task}</code></>
                  ) : (
                    <>
                      {t('kb.sourceTaskLabel')}{' '}
                      <IdBadge kind="task" id={entry.source_task} to={tasksRoutes.detail(entry.source_task)} />
                    </>
                  )}
                </p>
              )}

              {/* Related entries */}
              {entry.related_entries && entry.related_entries.length > 0 && (
                <div className="text-text-muted mt-3 text-xs">
                  <div>{t('kb.relatedEntriesLabel')}</div>
                  <ul className="mt-1 list-disc pl-6">
                    {entry.related_entries.map((slug) => (
                      <li key={slug}>
                        <Link
                          to={kbRoutes.detail(slug)}
                          className="text-accent-default hover:underline"
                        >
                          {slug}
                        </Link>
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
          ) : null}
        </section>
      </DrawerContent>
    </Drawer>
  );
}
