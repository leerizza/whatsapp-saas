import { useSyncExternalStore } from 'react';
import { infiniteQueryOptions, queryOptions } from '@tanstack/react-query';
import { api, unwrap, type Schemas } from '../../lib/api';

export type Role = Schemas['Workspace']['role'];
export type AssignableRole = Schemas['MemberInput']['role'];

export const ROLE_NAMES: Record<Role, string> = {
  OWNER: 'Pemilik',
  ADMIN: 'Admin',
  OPERATOR: 'Operator',
  VIEWER: 'Pengamat',
};

export const ASSIGNABLE_ROLES = [
  ['ADMIN', ROLE_NAMES.ADMIN],
  ['OPERATOR', ROLE_NAMES.OPERATOR],
  ['VIEWER', ROLE_NAMES.VIEWER],
] as const;

export const TIMEZONES = [
  ['Asia/Jakarta', 'WIB (Jakarta)'],
  ['Asia/Makassar', 'WITA (Makassar)'],
  ['Asia/Jayapura', 'WIT (Jayapura)'],
] as const;

/** The header only selects context; the API checks membership on every request. */
export function inWorkspace(id: string) {
  return { path: { id }, header: { 'X-Workspace-ID': id } };
}

const page = (cursor: string | null) => ({ limit: 25, ...(cursor ? { cursor } : {}) });

const paged = {
  initialPageParam: null as string | null,
  getNextPageParam: (last: { next_cursor: string | null }) => last.next_cursor,
};

export const meQuery = queryOptions({
  queryKey: ['me'],
  queryFn: async () => unwrap(await api.GET('/api/v1/me')),
});

export const workspacesQuery = infiniteQueryOptions({
  ...paged,
  queryKey: ['workspaces'],
  queryFn: async ({ pageParam }) =>
    unwrap(await api.GET('/api/v1/workspaces', { params: { query: page(pageParam) } })),
});

export const myInvitationsQuery = infiniteQueryOptions({
  ...paged,
  queryKey: ['my-invitations'],
  queryFn: async ({ pageParam }) =>
    unwrap(await api.GET('/api/v1/me/invitations', { params: { query: page(pageParam) } })),
});

export const workspaceQuery = (id: string) =>
  queryOptions({
    queryKey: ['workspace', id],
    queryFn: async () =>
      unwrap(await api.GET('/api/v1/workspaces/{id}', { params: inWorkspace(id) })),
  });

export const membersQuery = (id: string) =>
  infiniteQueryOptions({
    ...paged,
    queryKey: ['workspace', id, 'members'],
    queryFn: async ({ pageParam }) =>
      unwrap(
        await api.GET('/api/v1/workspaces/{id}/members', {
          params: { ...inWorkspace(id), query: page(pageParam) },
        }),
      ),
  });

export const invitationsQuery = (id: string) =>
  infiniteQueryOptions({
    ...paged,
    queryKey: ['workspace', id, 'invitations'],
    queryFn: async ({ pageParam }) =>
      unwrap(
        await api.GET('/api/v1/workspaces/{id}/invitations', {
          params: { ...inWorkspace(id), query: page(pageParam) },
        }),
      ),
  });

const SELECTED = 'workspace-id';
const listeners = new Set<() => void>();

export const selectedWorkspace = () => localStorage.getItem(SELECTED);
export const selectWorkspace = (id: string) => {
  localStorage.setItem(SELECTED, id);
  listeners.forEach((listen) => {
    listen();
  });
};

function subscribe(listen: () => void) {
  listeners.add(listen);
  // Another tab may switch the workspace too.
  window.addEventListener('storage', listen);
  return () => {
    listeners.delete(listen);
    window.removeEventListener('storage', listen);
  };
}

/** The selected workspace, re-rendering when it changes. Context only: the API decides access. */
export function useSelectedWorkspace() {
  return useSyncExternalStore(subscribe, selectedWorkspace);
}
