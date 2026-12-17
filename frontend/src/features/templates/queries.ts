import { infiniteQueryOptions } from '@tanstack/react-query';
import { api, unwrap, workspaceHeader, type Schemas } from '../../lib/api';

export type Template = Schemas['Template'];
export type TemplateInput = Schemas['TemplateInput'];

/** Text first, colour second: a template status is never shown by colour alone. */
export const TEMPLATE_STATUS: Record<
  NonNullable<Template['status']>,
  { text: string; tone: string }
> = {
  DRAFT: { text: 'Draf, belum dikirim ke penyedia', tone: 'text-muted' },
  PENDING: { text: 'Menunggu peninjauan penyedia', tone: 'text-muted' },
  APPROVED: { text: 'Disetujui', tone: 'text-accent' },
  REJECTED: { text: 'Ditolak penyedia', tone: 'text-danger' },
  PAUSED: { text: 'Dijeda penyedia', tone: 'text-danger' },
  DISABLED: { text: 'Tidak dapat dipakai', tone: 'text-danger' },
  ARCHIVED: { text: 'Diarsipkan', tone: 'text-muted' },
};

export const CATEGORIES = [
  ['UTILITY', 'Utilitas (transaksional)'],
  ['MARKETING', 'Pemasaran'],
  ['AUTHENTICATION', 'Autentikasi'],
] as const;

export const LANGUAGES = [
  ['id', 'Indonesia (id)'],
  ['en_US', 'Inggris Amerika (en_US)'],
] as const;

export const templatesQuery = (workspaceId: string) =>
  infiniteQueryOptions({
    initialPageParam: null as string | null,
    getNextPageParam: (last: { next_cursor: string | null }) => last.next_cursor,
    queryKey: ['workspace', workspaceId, 'templates'],
    queryFn: async ({ pageParam }) =>
      unwrap(
        await api.GET('/api/v1/templates', {
          params: {
            header: workspaceHeader(workspaceId),
            query: { limit: 25, ...(pageParam ? { cursor: pageParam } : {}) },
          },
        }),
      ),
  });

/** The body text of a template, which is the only part this page edits. */
export function bodyText(template: Template): string {
  const body = template.components.find((part) => part['type'] === 'BODY');
  return typeof body?.['text'] === 'string' ? body['text'] : '';
}

export const bodyComponents = (value: string) => [{ type: 'BODY', text: value }];
