import { useQuery } from '@tanstack/react-query';
import { useParams } from 'react-router-dom';
import { dreams as dreamsApi } from '@/lib/api';
import type { DreamsApi } from './DataContext';
import type { DreamListParams } from '@/lib/api/dreams';

function useRealOrgSlug(): string {
  const { slug } = useParams<{ slug: string }>();
  return slug ?? '';
}

function useDreamsList(params?: DreamListParams) {
  const slug = useRealOrgSlug();
  return useQuery({
    queryKey: ['dreams-list', slug, params],
    queryFn: () => dreamsApi.listDreams(slug, params),
    enabled: !!slug,
  });
}

function useDream(dreamId: string | undefined) {
  const slug = useRealOrgSlug();
  return useQuery({
    queryKey: ['dream', slug, dreamId],
    queryFn: () => dreamsApi.getDream(slug, dreamId as string),
    enabled: !!slug && !!dreamId,
  });
}

export const realDreamsApi: DreamsApi = {
  useDreamsList: useDreamsList as DreamsApi['useDreamsList'],
  useDream: useDream as DreamsApi['useDream'],
};
