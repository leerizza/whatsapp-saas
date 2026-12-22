import { infiniteQueryOptions } from '@tanstack/react-query';
import { api, unwrap, workspaceHeader, type Schemas } from '../../lib/api';

export type Account = Schemas['Account'];

export const accountsQuery = (workspaceId: string) =>
  infiniteQueryOptions({
    queryKey: ['workspace', workspaceId, 'accounts'],
    initialPageParam: null as string | null,
    getNextPageParam: (last: { next_cursor: string | null }) => last.next_cursor,
    queryFn: async ({ pageParam }) =>
      unwrap(
        await api.GET('/api/v1/whatsapp/accounts', {
          params: {
            header: workspaceHeader(workspaceId),
            query: { limit: 25, ...(pageParam ? { cursor: pageParam } : {}) },
          },
        }),
      ),
  });

export function formatMoment(value: string | null | undefined, timeZone: string) {
  if (!value) return 'Belum pernah';
  return new Intl.DateTimeFormat('id-ID', {
    dateStyle: 'medium',
    timeStyle: 'short',
    timeZone,
  }).format(new Date(value));
}
