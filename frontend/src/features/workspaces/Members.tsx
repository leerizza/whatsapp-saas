import { useInfiniteQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { Loading } from '../../components/states';
import { Button, Card, Select, Status } from '../../components/ui';
import { api, messageOf, unwrap, type Schemas } from '../../lib/api';
import {
  ASSIGNABLE_ROLES,
  inWorkspace,
  membersQuery,
  ROLE_NAMES,
  type AssignableRole,
} from './queries';

type Change = { userId: string; body: Schemas['MemberUpdate'] };

export function Members({ workspaceId }: { workspaceId: string }) {
  const queryClient = useQueryClient();
  const members = useInfiniteQuery(membersQuery(workspaceId));
  const [confirming, setConfirming] = useState<string>();
  const update = useMutation({
    mutationFn: async ({ userId, body }: Change) => {
      const context = inWorkspace(workspaceId);
      return unwrap(
        await api.PATCH('/api/v1/workspaces/{id}/members/{user_id}', {
          params: { ...context, path: { ...context.path, user_id: userId } },
          body,
        }),
      );
    },
    onSettled: () => {
      setConfirming(undefined);
      return queryClient.invalidateQueries({ queryKey: membersQuery(workspaceId).queryKey });
    },
  });

  return (
    <Card title="Anggota">
      {members.isPending && <Loading />}
      <Status
        error={
          members.isError
            ? messageOf(members.error)
            : update.isError
              ? messageOf(update.error)
              : undefined
        }
        success={update.isSuccess ? 'Anggota diperbarui.' : undefined}
      />
      <ul className="divide-y divide-line-soft">
        {members.data?.pages
          .flatMap((page) => page.items)
          .map((member) => (
            <li key={member.user_id} className="flex flex-wrap items-center gap-2 py-2">
              <span className="min-w-0 flex-1 [overflow-wrap:anywhere]">
                {member.email}
                {member.status === 'REVOKED' && ' (akses dicabut)'}
              </span>
              {member.role === 'OWNER' ? (
                <span>{ROLE_NAMES.OWNER}</span>
              ) : member.status === 'REVOKED' ? (
                <span className="text-muted">Undang kembali untuk memulihkan akses</span>
              ) : confirming === member.user_id ? (
                <>
                  <span>Cabut akses?</span>
                  <Button
                    size="sm"
                    variant="danger"
                    disabled={update.isPending}
                    autoFocus
                    onClick={() => {
                      update.mutate({ userId: member.user_id, body: { status: 'REVOKED' } });
                    }}
                  >
                    Ya, cabut
                  </Button>
                  <Button
                    size="sm"
                    variant="secondary"
                    onClick={() => {
                      setConfirming(undefined);
                    }}
                  >
                    Batal
                  </Button>
                </>
              ) : (
                <>
                  <Select
                    label={`Peran ${member.email}`}
                    hideLabel
                    options={ASSIGNABLE_ROLES}
                    value={member.role}
                    disabled={update.isPending}
                    onChange={(event) => {
                      const role = event.target.value as AssignableRole;
                      update.mutate({ userId: member.user_id, body: { role } });
                    }}
                  />
                  <Button
                    size="sm"
                    variant="danger"
                    aria-label={`Cabut akses ${member.email}`}
                    onClick={() => {
                      setConfirming(member.user_id);
                    }}
                  >
                    Cabut akses
                  </Button>
                </>
              )}
            </li>
          ))}
      </ul>
      {members.hasNextPage && (
        <Button variant="secondary" onClick={() => members.fetchNextPage()}>
          Muat lebih banyak
        </Button>
      )}
    </Card>
  );
}
