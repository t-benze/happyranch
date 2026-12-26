/**
 * Public, provider-aware settings hooks.
 *
 * One-liner forwarders into `useData().settings` so compositions never
 * reach into `design-system/providers/` directly.
 */
import { useData } from '@/design-system/providers/DataContext';

// Re-export the mint helper so compositions never import from @/lib/api directly.
export { mintRegistrationToken } from '@/lib/api/settings';
export type {
  RegistrationTokenMintRequest,
  RegistrationTokenMintResponse,
} from '@/lib/api/settings';

export const useSettings: ReturnType<
  typeof useData
>['settings']['useSettings'] = (scope) => useData().settings.useSettings(scope);

export const useUpdateOrgSettings: ReturnType<
  typeof useData
>['settings']['useUpdateOrgSettings'] = (generation) =>
  useData().settings.useUpdateOrgSettings(generation);

export const useDaemonCapacity: ReturnType<typeof useData>['settings']['useDaemonCapacity'] = (generation) => useData().settings.useDaemonCapacity(generation);
export const useUpdateDaemonCapacity = () => useData().settings.useUpdateDaemonCapacity();

export const useNextWakes:ReturnType<
  typeof useData
>['settings']['useNextWakes'] = (agent, count) =>
  useData().settings.useNextWakes(agent, count);
