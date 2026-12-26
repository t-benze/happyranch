/** Provider-aware task-attribute definition hooks (THR-390 PR6); network work belongs to the provider. */
import { useData } from '@/design-system/providers/DataContext';

export const useDefinitionList = (enabled = true, visit?: number | null) => useData().taskAttributes.useDefinitionList(enabled, visit);
export const useDefinitionReads = (ids: readonly string[],
    enabled: boolean, visit?: number | null) =>
  useData().taskAttributes.useDefinitionReads(ids, enabled, visit);
export const useDefinition = (definitionId: string | null) => useData().taskAttributes.useDefinition(definitionId);
export const useDefinitionVersions = (definitionId: string, versions: readonly number[], enabled: boolean) =>
  useData().taskAttributes.useDefinitionVersions(definitionId, versions, enabled);
export const useTaskAttributeActions = () => useData().taskAttributes.useTaskAttributeActions();
