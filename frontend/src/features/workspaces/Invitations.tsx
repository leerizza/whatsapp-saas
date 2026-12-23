import { useInfiniteQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { useRef } from 'react';
import { Button, Card, Field, Select, Status } from '../../components/ui';
import { api, messageOf, unwrap, type Schemas } from '../../lib/api';
import { text } from '../auth/useSubmit';
import {
  ASSIGNABLE_ROLES,
  invitationsQuery,
  inWorkspace,
  ROLE_NAMES,
  type AssignableRole,
} from './queries';

type Invite = { body: Schemas['MemberInput']; key: string };

export function Invitations({ workspaceId }: { workspaceId: string }) {
  const queryClient = useQueryClient();
  const form = useRef<HTMLFormElement>(null);
  // Sending the same form again after a network failure reuses its key, so the server
  // can recognise the repeat.
  const last = useRef<{ request: string; key: string }>(undefined);
  const invitations = useInfiniteQuery(invitationsQuery(workspaceId));
  const refresh = () =>
    queryClient.invalidateQueries({ queryKey: invitationsQuery(workspaceId).queryKey });

  const invite = useMutation({
    mutationFn: async ({ body, key }: Invite) => {
      const context = inWorkspace(workspaceId);
      return unwrap(
        await api.POST('/api/v1/workspaces/{id}/members', {
          params: { ...context, header: { ...context.header, 'Idempotency-Key': key } },
          body,
        }),
      );
    },
    onSuccess: () => {
      last.current = undefined;
      form.current?.reset();
      return refresh();
    },
  });
  const cancel = useMutation({
    mutationFn: async (invitationId: string) => {
      const context = inWorkspace(workspaceId);
      return unwrap(
        await api.DELETE('/api/v1/workspaces/{id}/invitations/{invitation_id}', {
          params: { ...context, path: { ...context.path, invitation_id: invitationId } },
        }),
      );
    },
    onSettled: refresh,
  });

  return (
    <Card title="Undang anggota">
      <p className="text-muted">
        Tidak ada email yang dikirim. Minta orang tersebut mendaftar atau masuk dengan email ini,
        lalu menerima undangan di halaman Workspace.
      </p>
      <form
        ref={form}
        className="max-w-[30rem] space-y-4"
        onSubmit={(event) => {
          event.preventDefault();
          const data = new FormData(event.currentTarget);
          const body = { email: text(data, 'email'), role: text(data, 'role') as AssignableRole };
          const request = JSON.stringify(body);
          if (last.current?.request !== request) {
            last.current = { request, key: crypto.randomUUID() };
          }
          invite.mutate({ body, key: last.current.key });
        }}
      >
        <Field label="Email anggota" name="email" type="email" autoComplete="off" required />
        <Select label="Peran" name="role" options={ASSIGNABLE_ROLES} defaultValue="VIEWER" />
        <Status
          error={invite.isError ? messageOf(invite.error) : undefined}
          success={invite.isSuccess ? 'Undangan dibuat.' : undefined}
        />
        <Button type="submit" disabled={invite.isPending}>
          {invite.isPending ? 'Memproses…' : 'Undang'}
        </Button>
      </form>
      <h3 className="font-semibold">Undangan menunggu</h3>
      <Status
        error={
          invitations.isError
            ? messageOf(invitations.error)
            : cancel.isError
              ? messageOf(cancel.error)
              : undefined
        }
      />
      {invitations.data?.pages[0]?.items.length === 0 && (
        <p className="text-muted">Tidak ada undangan yang menunggu.</p>
      )}
      <ul className="divide-y divide-line-soft">
        {invitations.data?.pages
          .flatMap((page) => page.items)
          .map((invitation) => (
            <li key={invitation.id} className="flex flex-wrap items-center gap-2 py-2">
              <span className="min-w-0 flex-1 [overflow-wrap:anywhere]">
                {invitation.email} · {ROLE_NAMES[invitation.role]}
              </span>
              <Button
                size="sm"
                variant="secondary"
                disabled={cancel.isPending}
                aria-label={`Batalkan undangan ${invitation.email}`}
                onClick={() => {
                  cancel.mutate(invitation.id);
                }}
              >
                Batalkan
              </Button>
            </li>
          ))}
      </ul>
      {invitations.hasNextPage && (
        <Button variant="secondary" onClick={() => invitations.fetchNextPage()}>
          Muat lebih banyak
        </Button>
      )}
    </Card>
  );
}
