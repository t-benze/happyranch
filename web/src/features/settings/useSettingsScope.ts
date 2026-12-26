import { useLayoutEffect, useMemo, useRef } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { listOrgsAtTarget } from '@/hooks/orgs';
import { useTranslation } from '@/hooks/i18n';
import { appEntryName } from '@/lib/native/appStatus';
import { useNativeAppStatus, useTargetGeneration, useTargetIdentity } from '@/lib/native/hooks';
import { currentGeneration, getAppStatus, isNativeTarget } from '@/lib/native/target';
import type { MessageKey } from '@/lib/i18n';

let nextVisit = 0;

export function useSettingsScope(slug: string | undefined, visit: string, enabled: boolean) {
  const { t } = useTranslation();
  const target = useNativeAppStatus();
  const generation = useTargetGeneration();
  const identity = useTargetIdentity();
  const native = isNativeTarget();
  const runtime = native
    ? target?.target && appEntryName(target.target, t('desktopHeader.thisComputer'))
    : window.location.origin;
  const ownerTarget = useRef({ slug, identity, runtime });
  if (ownerTarget.current.slug !== slug || (identity !== null && identity !== ownerTarget.current.identity)) {
    ownerTarget.current = { slug, identity, runtime };
  } else if (identity !== null && runtime) {
    ownerTarget.current.runtime = runtime;
  }
  const ready = !native || target?.state === 'ready' || target?.state === 'busy';
  const queryClient = useQueryClient();
  // A history POP can revisit the same location key. Assign the read a new
  // identity when the visit or target readiness changes.
  const context = JSON.stringify([generation, slug, visit, enabled, ready]);
  const visitId = useMemo(() => `${context}:${++nextVisit}`, [context]);
  const queryKey = ['settings-org-list', generation, slug, visitId] as const;
  const query = useQuery({
    queryKey,
    queryFn: ({ signal }) => listOrgsAtTarget(generation!, signal),
    enabled: enabled && Boolean(slug && generation && ready),
    refetchOnMount: 'always',
    retry: false,
    gcTime: 0,
  });
  const verified = enabled && ready && query.isFetchedAfterMount && query.isSuccess
    ? query.data?.orgs.find((entry) => entry.slug === slug)
    : undefined;
  const label = verified && runtime ? t('settings.page.scope', { org: verified.slug, runtime }) : null;
  const error: MessageKey | null = !slug ? 'desktopDialogs.settings.noOrg'
    : !runtime || !ready ? 'settings.page.runtimeUnavailable'
    : query.isError ? 'settings.page.orgLookupError'
    : query.isFetchedAfterMount && !verified ? 'settings.page.orgUnavailable'
    : null;
  const admittedVisit = label === null ? null : visitId;
  const readVisit = useMemo(() => admittedVisit === null ? null : ++nextVisit, [admittedVisit]);
  const admission = useRef<number | null>(null);
  useLayoutEffect(() => {
    admission.current = readVisit;
    return () => { admission.current = null; };
  }, [readVisit]);

  const canAct = (): boolean => {
    if (readVisit === null || admission.current !== readVisit || currentGeneration() !== generation
      || queryClient.getQueryState(queryKey)?.status !== 'success') return false;
    const app = getAppStatus();
    return !native || app?.target?.kind === 'local' && app.state === 'ready';
  };
  return {
    label, runtime: ownerTarget.current.runtime, error, retry: query.refetch, generation, readVisit, canAct,
    key: JSON.stringify([slug, ownerTarget.current.identity]),
  };
}

export type SettingsScope = ReturnType<typeof useSettingsScope>;
