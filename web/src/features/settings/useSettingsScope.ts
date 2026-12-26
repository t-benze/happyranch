import { useLayoutEffect, useRef } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { listOrgsAtTarget } from '@/hooks/orgs';
import { useTranslation } from '@/hooks/i18n';
import { appEntryName } from '@/lib/native/appStatus';
import { useNativeAppStatus, useTargetGeneration } from '@/lib/native/hooks';
import { currentGeneration, getAppStatus, isNativeTarget } from '@/lib/native/target';
import type { MessageKey } from '@/lib/i18n';

export function useSettingsScope(slug: string | undefined, visit: string, enabled: boolean) {
  const { t } = useTranslation();
  const target = useNativeAppStatus();
  const generation = useTargetGeneration();
  const native = isNativeTarget();
  const runtime = native
    ? target?.target && appEntryName(target.target, t('desktopHeader.thisComputer'))
    : window.location.origin;
  const ready = !native || target?.state === 'ready' || target?.state === 'busy';
  const queryClient = useQueryClient();
  const queryKey = ['settings-org-list', generation, slug, visit] as const;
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
  const admissionKey = label && enabled ? JSON.stringify([slug, generation, visit]) : null;
  const admission = useRef<string | null>(null);
  useLayoutEffect(() => {
    admission.current = admissionKey;
    return () => { admission.current = null; };
  }, [admissionKey]);

  const canAct = (): boolean => {
    if (admissionKey === null || admission.current !== admissionKey || currentGeneration() !== generation
      || queryClient.getQueryState(queryKey)?.status !== 'success') return false;
    const app = getAppStatus();
    return !native || app?.target?.kind === 'local' && app.state === 'ready';
  };
  return { label, runtime, error, retry: query.refetch, generation, canAct, key: JSON.stringify([slug, generation]) };
}

export type SettingsScope = ReturnType<typeof useSettingsScope>;
