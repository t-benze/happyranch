/**
 * KbPage — the Knowledge surface (§4.5).
 *
 * List view: folder rail (filters by topic) + stacked entry feed.
 *
 * Usage label: "viewed Nx (CLI)" from kb_views data (PRD §4.5 K1).
 *
 * Search: debounced 200ms search via /kb/search.
 *
 * States: Loading skeleton, Empty ("No entries yet"), Error (retry).
 */
import { useEffect, useMemo, useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import { useQueryClient } from '@tanstack/react-query';
import { useKbRoutes, useKBList, useKBSearch, useKBStats } from '@/hooks/kb';
import { useDensity } from '@/hooks/density';
import { ContentWrap } from '@/design-system/layouts/ContentWrap/ContentWrap';
import { PageTitle } from '@/design-system/patterns/PageTitle';
import { EmptyState } from '@/design-system/patterns/EmptyState';
import { Input } from '@/design-system/primitives/Input';
import { Button } from '@/design-system/primitives/Button';
import { cn } from '@/lib/utils';
import { KbEntryCard } from './KbEntryCard';
import { KbEntryDetailPane } from './KbEntryDetailPane';
import { ComposeKbEntryDialog } from './ComposeKbEntryDialog';
import { useTranslation } from '@/hooks/i18n';
import { formatCountFor } from '@/lib/i18n';
import { features } from '@/config/features';

const COMPOSE_ENABLED = features.kb_compose_ui;

/* ------------------------------------------------------------------ */
/*  Folder rail icons + grouped rail (KB-01)                           */
/* ------------------------------------------------------------------ */

const RAIL_ICON_PROPS = {
  width: 16,
  height: 16,
  viewBox: '0 0 24 24',
  fill: 'none',
  stroke: 'currentColor',
  strokeWidth: 1.9,
  'aria-hidden': true,
} as const;

/** Library/drawer glyph for the "All entries" row (matches a-knowledge). */
function LibraryIcon(): JSX.Element {
  return (
    <svg className="shrink-0" {...RAIL_ICON_PROPS}>
      <path d="M3 5h18v14H3z" />
      <path d="M3 9h18" />
    </svg>
  );
}

/** Folder glyph for each per-type row (matches a-knowledge). */
function FolderIcon(): JSX.Element {
  return (
    <svg className="shrink-0" {...RAIL_ICON_PROPS}>
      <path d="M3 7a2 2 0 012-2h4l2 2h6a2 2 0 012 2v8a2 2 0 01-2 2H5a2 2 0 01-2-2z" />
    </svg>
  );
}

/**
 * GroupedFolderRail — KB-01 + THR-099 P2 faceted rail. Renders the design's
 * (a-knowledge) faceted rail: a TYPE section (the "All entries" total row +
 * one row per existing `type`, with folder icons and per-value counts) and a
 * TAGS section (pills over the existing `tags[]` field). Both are backed by
 * fields that already ship on KBEntry.
 */
function GroupedFolderRail({
  folders,
  counts,
  total,
  selected,
  onSelect,
  tags,
  selectedTag,
  onSelectTag,
}: {
  folders: string[];
  counts: Map<string, number>;
  total: number;
  selected: string | null;
  onSelect: (type: string | null) => void;
  /** Tag facet values (sorted by frequency), backed by the `tags[]` field. */
  tags: string[];
  /** The active tag filter, or null when no tag narrows the feed. */
  selectedTag: string | null;
  onSelectTag: (tag: string | null) => void;
}): JSX.Element {
  const { t, locale } = useTranslation();
  const rowClass = (active: boolean) =>
    cn(
      'flex w-full items-center gap-2 rounded-md px-2.5 py-1.5 text-left text-sm',
      active
        ? 'bg-accent-soft text-accent-text font-medium'
        : 'text-text-muted hover:bg-surface-raised',
    );
  const countClass = 'ml-auto font-mono text-xs tabular-nums';
  const tagPillClass = (active: boolean) =>
    cn(
      'inline-flex max-w-full items-center rounded-full border px-2.5 py-1',
      active
        ? 'border-transparent bg-accent-soft text-accent-text font-medium'
        : 'border-border-subtle bg-surface-sunken text-text-muted hover:bg-surface-raised',
    );

  return (
    <div className="space-y-4">
      {/* TYPE — the "All entries" total row plus one row per existing `type`,
          folded into a single design-matching section (was Library + Folders). */}
      <section>
        <h3 className="text-eyebrow text-text-muted mb-1.5 px-2.5 uppercase">
          {t('kb.railTypeSection')}
        </h3>
        <button
          type="button"
          onClick={() => onSelect(null)}
          className={rowClass(selected == null)}
        >
          <LibraryIcon />
          <span>{t('kb.railAllEntries')}</span>
          <span className={countClass}>{formatCountFor(locale, total)}</span>
        </button>
        {folders.length > 0 && (
          <ul className="mt-0.5 space-y-0.5">
            {folders.map((f) => (
              <li key={f}>
                <button
                  type="button"
                  onClick={() => onSelect(f)}
                  className={rowClass(selected === f)}
                >
                  <FolderIcon />
                  <span className="truncate">{f}</span>
                  <span className={countClass}>{formatCountFor(locale, counts.get(f) ?? 0)}</span>
                </button>
              </li>
            ))}
          </ul>
        )}
      </section>

      {/* TAGS — faceted pills over the existing `tags[]` field. Selecting a tag
          narrows the feed client-side; selecting it again clears the filter. */}
      {tags.length > 0 && (
        <section>
          <h3 className="text-eyebrow text-text-muted mb-1.5 px-2.5 uppercase">
            {t('kb.railTagsSection')}
          </h3>
          {/* THR-376 r2 K4: tag chips are mono 11.5 (tags are identifiers); the
              size sits on the container because cn/twMerge would drop the
              unknown text-task-meta against the chip's text colour. */}
          <div className="text-task-meta flex flex-wrap gap-1.5 px-2.5 font-mono">
            {tags.map((t) => {
              const active = selectedTag === t;
              return (
                <button
                  key={t}
                  type="button"
                  aria-pressed={active}
                  onClick={() => onSelectTag(active ? null : t)}
                  className={tagPillClass(active)}
                  title={t}
                >
                  {/* QA-2: a long tag truncates inside the rail width; the
                      button's accessible name and title keep the full tag. */}
                  <span className="truncate">{t}</span>
                </button>
              );
            })}
          </div>
        </section>
      )}
    </div>
  );
}

/* ------------------------------------------------------------------ */
/*  Loading skeleton                                                   */
/* ------------------------------------------------------------------ */

function LoadingSkeleton(): JSX.Element {
  const { t } = useTranslation();
  return (
    <div role="status" aria-label={t('kb.loading')} className="animate-pulse space-y-4">
      {[1, 2, 3, 4].map((i) => (
        <div key={i} className="space-y-2">
          <div className="flex items-center gap-2">
            <div className="h-3 w-20 rounded-sm bg-surface-raised" />
            <div className="h-3 w-16 rounded-sm bg-surface-raised" />
          </div>
          <div className="h-4 w-3/4 rounded-sm bg-surface-raised" />
          <div className="h-3 w-1/2 rounded-sm bg-surface-raised" />
        </div>
      ))}
    </div>
  );
}

/* ------------------------------------------------------------------ */
/*  Main page                                                          */
/* ------------------------------------------------------------------ */

export function KbPage(): JSX.Element {
  const { t, locale } = useTranslation();
  // Read only this route's explicit entry segment. App mounts AppRoutes below
  // an outer `*` route, whose inherited splat is the complete location even
  // on the KB index; using it here would open a bogus detail drawer.
  const { entrySlug, '*': entryPath } = useParams<{
    entrySlug?: string;
    '*'?: string;
  }>();
  // Undo only the legacy LF escape from useRealKbRoutes after router decoding.
  const openSlug = entrySlug
    ? [entrySlug.replace(/%0A$/, '\n'), entryPath].filter(Boolean).join('/')
    : undefined;
  const navigate = useNavigate();
  const [folder, setFolder] = useState<string | null>(null);
  const [searchInput, setSearchInput] = useState('');
  const [debouncedQ, setDebouncedQ] = useState('');
  // Active tag facet (THR-099 P2). Narrows the document feed client-side over
  // the already-fetched entries' `tags[]` — no new route or param.
  const [selectedTag, setSelectedTag] = useState<string | null>(null);
  const [composeOpen, setComposeOpen] = useState(false);
  const { density } = useDensity();
  const queryClient = useQueryClient();
  const routes = useKbRoutes();

  // 200ms debounce — coalesces rapid keystrokes into a single /kb/search request.
  useEffect(() => {
    const id = setTimeout(() => setDebouncedQ(searchInput.trim()), 200);
    return () => clearTimeout(id);
  }, [searchInput]);

  const isSearching = searchInput.trim().length > 0;
  const searchDebouncing = searchInput.trim() !== debouncedQ;

  // Fetch live KB entries, filtered by type (folder)
  const listQuery = useKBList(folder ? { type: folder } : undefined);
  // Unfiltered list backing the folder rail's counts (KB-01). Kept separate
  // from the feed query so per-folder counts and the "All entries" total stay
  // stable regardless of the active folder/search. Same route, no params —
  // when no folder is selected this dedupes with listQuery's cache.
  const railListQuery = useKBList();
  const searchQuery = useKBSearch(debouncedQ);
  const statsQuery = useKBStats();

  // Build a slug→view_count map from the stats endpoint.
  // When stats are still loading, statsQuery.data is undefined → map stays empty.
  // Once loaded, entries without a recorded view are absent from the map and
  // get `viewCount=0` (so the label always renders once stats are available).
  const statsLoaded = !!statsQuery.data;
  const viewCountBySlug = useMemo(() => {
    const map = new Map<string, number>();
    if (statsQuery.data?.entries) {
      for (const s of statsQuery.data.entries) {
        map.set(s.slug, s.view_count);
      }
    }
    return map;
  }, [statsQuery.data?.entries]);

  // Search hits carry ranking/title/snippet only. Join the existing unfiltered
  // metadata by slug without manufacturing detail fields or dropping misses.
  const searchEntries = useMemo(() => {
    if (!searchQuery.data || !railListQuery.data) return undefined;
    const metadata = new Map(railListQuery.data.entries.map((entry) => [entry.slug, entry]));
    const entries = [];
    for (const hit of searchQuery.data.hits) {
      const entry = metadata.get(hit.slug);
      if (!entry) return undefined;
      entries.push({ ...entry, title: hit.title, snippet: hit.snippet });
    }
    return entries;
  }, [searchQuery.data, railListQuery.data]);
  const rawEntries = useMemo(
    () => isSearching ? (searchEntries ?? []) : (listQuery.data?.entries ?? []),
    [isSearching, searchEntries, listQuery.data?.entries],
  );

  // When searching, /kb/search returns matches across ALL types — apply
  // the selected folder/type client-side so the active pill stays honored.
  // The selected tag facet (THR-099 P2) narrows further, client-side, over
  // the already-fetched entries' `tags[]` (no new route).
  const liveEntries = useMemo(() => {
    let entries = rawEntries;
    if (isSearching && folder) {
      entries = entries.filter((e) => e.type === folder);
    }
    if (selectedTag) {
      entries = entries.filter((e) => e.tags.includes(selectedTag));
    }
    return entries;
  }, [rawEntries, folder, isSearching, selectedTag]);

  // Derive the grouped folder rail (KB-01) from the unfiltered library:
  // one folder per existing `type` value, each with its live count, plus the
  // total backing the "All entries" row. Counts come from railListQuery so
  // they stay stable when a folder filter narrows the feed.
  const railEntries = useMemo(
    () => railListQuery.data?.entries ?? [],
    [railListQuery.data?.entries],
  );
  const folderCounts = useMemo(() => {
    const counts = new Map<string, number>();
    for (const e of railEntries) {
      counts.set(e.type, (counts.get(e.type) ?? 0) + 1);
    }
    return counts;
  }, [railEntries]);
  const railFolders = useMemo(
    () => Array.from(folderCounts.keys()).sort(),
    [folderCounts],
  );

  // Tag facet (THR-099 P2): one pill per distinct tag across the unfiltered
  // library, ordered by frequency (per-value counts back the ordering, per the
  // brief) then alphabetically, and capped so the rail stays a facet, not a
  // wall. Backed entirely by the existing `tags[]` field.
  const railTags = useMemo(() => {
    const tagCounts = new Map<string, number>();
    for (const e of railEntries) {
      for (const t of e.tags) {
        tagCounts.set(t, (tagCounts.get(t) ?? 0) + 1);
      }
    }
    return Array.from(tagCounts.entries())
      .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
      .slice(0, 12)
      .map(([tag]) => tag);
  }, [railEntries]);

  // Do not present cached/refetching metadata or a prior debounced query as
  // a completed current search. A missing join is recoverable, never empty.
  const loading = isSearching
    ? searchDebouncing || searchQuery.isLoading || !!searchQuery.isFetching ||
      railListQuery.isLoading || !!railListQuery.isFetching
    : listQuery.isLoading;
  const searchFailed = searchQuery.isError || railListQuery.isError ||
    (!loading && searchEntries === undefined);

  const isListEmpty = liveEntries.length === 0;

  return (
    <div className="flex h-full max-sm:flex-col">
      {/* Folder rail */}
      <aside
        aria-label={t('kb.filterLabel')}
        className="w-rail shrink-0 overflow-y-auto border-r border-border-default bg-surface-sunken p-3 max-sm:max-h-64 max-sm:w-full max-sm:border-r-0 max-sm:border-b"
      >
        <div className="mb-3">
          <Input
            aria-label={t('kb.searchLabel')}
            placeholder={t('kb.searchPlaceholder')}
            value={searchInput}
            onChange={(e) => setSearchInput(e.target.value)}
          />
        </div>
        <GroupedFolderRail
          folders={railFolders}
          counts={folderCounts}
          total={railEntries.length}
          selected={folder}
          onSelect={setFolder}
          tags={railTags}
          selectedTag={selectedTag}
          onSelectTag={setSelectedTag}
        />
      </aside>

      {/* Main feed area — THR-099: cap the main content region at max-w-content
          (1180) while the folder rail stays functional and full-height. Mirrors
          Slice 3a/3b: the pinned header inner and the scroll-body inner both use
          <ContentWrap> so the header eyebrow/title column aligns above the feed
          columns at 1180 with matching 26px gutters. main is the flex sizer;
          the body <ContentWrap> owns the internal scroll. */}
      <main className="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden bg-surface-canvas">
        <header className="shrink-0 border-b border-border-subtle">
          <ContentWrap>
            <PageTitle
              eyebrow={t('kb.headerEyebrow', { count: liveEntries.length, number: formatCountFor(locale, liveEntries.length) })}
              title={t('kb.pageTitle')}
              actions={COMPOSE_ENABLED && (
                <Button size="sm" onClick={() => setComposeOpen(true)}>
                  {t('kb.composeButton')}
                </Button>
              )}
            />
          </ContentWrap>
        </header>

        {/* Content — capped + scrolled inside <ContentWrap>. The min-h-0 flex-1
            sizer gives the wrap a definite height so the feed scrolls internally
            and the header stays pinned; per-branch p-4 gutters are dropped since
            the wrap now owns the 26px padding (avoids doubling to 42px). */}
        <div className="min-h-0 flex-1">
          <ContentWrap>
            {loading ? (
              <LoadingSkeleton />
            ) : (isSearching ? searchFailed : listQuery.isError) ? (
              <div className="text-center space-y-3">
                <p className="text-feedback-danger text-sm">
                  {t('kb.loadError')}
                </p>
                <Button
                  size="sm"
                  variant="outline"
                  onClick={() => {
                    queryClient.invalidateQueries({ queryKey: ['kb-list'] });
                    queryClient.invalidateQueries({ queryKey: ['kb-search'] });
                  }}
                >
                  {t('kb.retry')}
                </Button>
              </div>
            ) : isListEmpty ? (
              isSearching ? (
                <EmptyState
                  title={t('kb.emptySearchTitle')}
                  body={t('kb.emptySearchBody')}
                />
              ) : (
                <EmptyState
                  title={t('kb.emptyListTitle')}
                  body={t('kb.emptyListBody')}
                />
              )
            ) : (
              <ul className="space-y-2">
                {liveEntries.map((entry) => (
                  <li key={entry.slug}>
                    <KbEntryCard
                      entry={entry}
                      snippet={isSearching ? searchEntries?.find((match) => match.slug === entry.slug)?.snippet : undefined}
                      to={routes.detail(entry.slug)}
                      active={openSlug === entry.slug}
                      density={density}
                      viewCount={
                        statsLoaded
                          ? (viewCountBySlug.get(entry.slug) ?? 0)
                          : undefined
                      }
                    />
                  </li>
                ))}
              </ul>
            )}
          </ContentWrap>
        </div>
      </main>

      {/* Detail drawer */}
      {openSlug && (
        <KbEntryDetailPane
          entrySlug={openSlug}
          onClose={() => navigate(routes.inbox())}
        />
      )}
      {composeOpen && (
        <ComposeKbEntryDialog onClose={() => setComposeOpen(false)} />
      )}
    </div>
  );
}
