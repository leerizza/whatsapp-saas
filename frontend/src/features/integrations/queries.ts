import { infiniteQueryOptions } from '@tanstack/react-query';
import { api, unwrap, type Schemas } from '../../lib/api';

export type Account = Schemas['Account'];

/** Text first, colour second: status is never shown by colour alone. */
export const ACCOUNT_STATUS: Record<Account['status'], { text: string; tone: string }> = {
  PENDING: { text: 'Menunggu validasi', tone: 'text-muted' },
  CONNECTED: { text: 'Terhubung', tone: 'text-accent' },
  DISCONNECTED: { text: 'Terputus', tone: 'text-muted' },
  RESTRICTED: { text: 'Dibatasi', tone: 'text-danger' },
  ERROR: { text: 'Gagal divalidasi', tone: 'text-danger' },
};

export const WEBHOOK_STATUS: Record<string, string> = {
  UNKNOWN: 'Belum diketahui',
  ACTIVE: 'Aktif',
  ERROR: 'Bermasalah',
};

/** Accounts are chosen by the X-Workspace-ID header; the API checks membership. */
export const workspaceHeader = (workspaceId: string) => ({ 'X-Workspace-ID': workspaceId });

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
