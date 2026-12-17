import { infiniteQueryOptions, queryOptions } from '@tanstack/react-query';
import { api, unwrap, workspaceHeader, type Schemas } from '../../lib/api';

export type Contact = Schemas['Contact'];
export type Group = Schemas['Group'];
export type ConsentEvent = Schemas['ConsentEvent'];

/** Text first, colour second: consent is never shown by colour alone. */
export const CONSENT_STATUS: Record<Contact['consent_status'], { text: string; tone: string }> = {
  GRANTED: { text: 'Setuju menerima pesan', tone: 'text-accent' },
  REVOKED: { text: 'Menolak (opt-out)', tone: 'text-danger' },
  UNKNOWN: { text: 'Belum ada persetujuan', tone: 'text-muted' },
};

export const CONSENT_SCOPES = [
  ['APPOINTMENT', 'Pengingat janji'],
  ['ORDER_UPDATE', 'Status pesanan'],
  ['CUSTOMER_CARE', 'Layanan pelanggan'],
  ['CONSENTED_MARKETING', 'Promosi dengan persetujuan'],
] as const;

export const SCOPE_NAMES: Record<string, string> = {
  ALL: 'Semua keperluan',
  ...Object.fromEntries(CONSENT_SCOPES),
};

export type ContactFilters = {
  q?: string;
  tag?: string;
  group_id?: string;
  consent?: Contact['consent_status'];
  status?: Contact['status'];
};

const paged = {
  initialPageParam: null as string | null,
  getNextPageParam: (last: { next_cursor: string | null }) => last.next_cursor,
};

const page = (cursor: string | null) => ({ limit: 25, ...(cursor ? { cursor } : {}) });

/** Empty filters are left out, so the API applies its own defaults. */
function used(filters: ContactFilters) {
  return Object.fromEntries(Object.entries(filters).filter(([, value]) => value));
}

export const contactsQuery = (workspaceId: string, filters: ContactFilters) =>
  infiniteQueryOptions({
    ...paged,
    queryKey: ['workspace', workspaceId, 'contacts', filters],
    queryFn: async ({ pageParam }) =>
      unwrap(
        await api.GET('/api/v1/contacts', {
          params: {
            header: workspaceHeader(workspaceId),
            query: { ...page(pageParam), ...used(filters) },
          },
        }),
      ),
  });

/** The ETag comes back with the contact and an edit must send it in If-Match (D18). */
export const contactQuery = (workspaceId: string, contactId: string) =>
  queryOptions({
    queryKey: ['workspace', workspaceId, 'contact', contactId],
    queryFn: async () => {
      const result = await api.GET('/api/v1/contacts/{id}', {
        params: { path: { id: contactId }, header: workspaceHeader(workspaceId) },
      });
      return { contact: unwrap(result), revision: result.response.headers.get('ETag') ?? '' };
    },
  });

export const consentQuery = (workspaceId: string, contactId: string) =>
  infiniteQueryOptions({
    ...paged,
    queryKey: ['workspace', workspaceId, 'contact', contactId, 'consent'],
    queryFn: async ({ pageParam }) =>
      unwrap(
        await api.GET('/api/v1/contacts/{id}/consent', {
          params: {
            path: { id: contactId },
            header: workspaceHeader(workspaceId),
            query: page(pageParam),
          },
        }),
      ),
  });

export const groupsQuery = (workspaceId: string) =>
  infiniteQueryOptions({
    ...paged,
    queryKey: ['workspace', workspaceId, 'groups'],
    queryFn: async ({ pageParam }) =>
      unwrap(
        await api.GET('/api/v1/contact-groups', {
          params: { header: workspaceHeader(workspaceId), query: page(pageParam) },
        }),
      ),
  });

export const groupMembersQuery = (workspaceId: string, groupId: string) =>
  infiniteQueryOptions({
    ...paged,
    queryKey: ['workspace', workspaceId, 'group', groupId, 'members'],
    queryFn: async ({ pageParam }) =>
      unwrap(
        await api.GET('/api/v1/contact-groups/{id}/members', {
          params: {
            path: { id: groupId },
            header: workspaceHeader(workspaceId),
            query: page(pageParam),
          },
        }),
      ),
  });

/** A write that enqueues or creates carries a key, so a retry cannot duplicate it. */
export const withKey = (workspaceId: string) => ({
  ...workspaceHeader(workspaceId),
  'Idempotency-Key': crypto.randomUUID(),
});

export function formatMoment(value: string, timeZone: string) {
  return new Intl.DateTimeFormat('id-ID', {
    dateStyle: 'medium',
    timeStyle: 'short',
    timeZone,
  }).format(new Date(value));
}
