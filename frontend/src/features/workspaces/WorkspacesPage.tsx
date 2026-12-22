import { useInfiniteQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { useNavigate } from 'react-router';
import { Loading } from '../../components/states';
import { Button, Card, Section, Status } from '../../components/ui';
import { api, messageOf, unwrap, type Schemas } from '../../lib/api';
import { myInvitationsQuery, ROLE_NAMES, selectWorkspace, workspacesQuery } from './queries';
import { WorkspaceForm } from './WorkspaceForm';
import { PageHeader } from '../../components/page';

export function WorkspacesPage() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const workspaces = useInfiniteQuery(workspacesQuery);
  const invitations = useInfiniteQuery(myInvitationsQuery);

  async function open(id: string) {
    selectWorkspace(id);
    await navigate('/settings');
  }

  const create = useMutation({
    mutationFn: async (body: Schemas['WorkspaceInput']) =>
      unwrap(await api.POST('/api/v1/workspaces', { body })),
    onSuccess: async ({ id }) => {
      await queryClient.invalidateQueries({ queryKey: workspacesQuery.queryKey });
      await open(id);
    },
  });
  const accept = useMutation({
    mutationFn: async (id: string) =>
      unwrap(await api.POST('/api/v1/me/invitations/{id}/accept', { params: { path: { id } } })),
    onSettled: async () => {
      await queryClient.invalidateQueries({ queryKey: workspacesQuery.queryKey });
      await queryClient.invalidateQueries({ queryKey: myInvitationsQuery.queryKey });
    },
  });

  const items = workspaces.data?.pages.flatMap((page) => page.items) ?? [];
  const pending = invitations.data?.pages.flatMap((page) => page.items) ?? [];

  return (
    <>
      <PageHeader title="Workspace" />
      {(pending.length > 0 || accept.isError) && (
        <Card title="Undangan untuk Anda">
          <ul className="space-y-2">
            {pending.map((invitation) => (
              <li key={invitation.id} className="flex flex-wrap items-center justify-between gap-2">
                <span>
                  {invitation.workspace_name} sebagai {ROLE_NAMES[invitation.role]}
                </span>
                <Button
                  disabled={accept.isPending}
                  aria-label={`Terima undangan ${invitation.workspace_name}`}
                  onClick={() => {
                    accept.mutate(invitation.id);
                  }}
                >
                  Terima
                </Button>
              </li>
            ))}
          </ul>
          <Status error={accept.isError ? messageOf(accept.error) : undefined} />
        </Card>
      )}
      <Section title="Workspace Anda">
        {workspaces.isPending && <Loading />}
        <Status error={workspaces.isError ? messageOf(workspaces.error) : undefined} />
        {workspaces.isSuccess && items.length === 0 && (
          <p className="text-muted">Belum ada workspace. Buat yang pertama di bawah.</p>
        )}
        {items.length > 0 && (
          <ul className="divide-y divide-line-soft rounded-md border border-line-soft bg-surface">
            {items.map((workspace) => (
              <li
                key={workspace.id}
                className="flex flex-wrap items-center justify-between gap-2 px-3 py-2"
              >
                <span className="min-w-0">
                  <span className="font-medium">{workspace.name}</span>
                  <span className="block text-caption text-muted">
                    {ROLE_NAMES[workspace.role]}
                  </span>
                </span>
                <Button
                  size="sm"
                  variant="secondary"
                  aria-label={`Buka ${workspace.name}`}
                  onClick={() => open(workspace.id)}
                >
                  Buka
                </Button>
              </li>
            ))}
          </ul>
        )}
        {workspaces.hasNextPage && (
          <Button variant="secondary" onClick={() => workspaces.fetchNextPage()}>
            Muat lebih banyak
          </Button>
        )}
      </Section>
      <Card title="Buat workspace">
        <WorkspaceForm
          submitLabel="Buat workspace"
          busy={create.isPending}
          error={create.isError ? messageOf(create.error) : undefined}
          onSubmit={create.mutate}
        />
      </Card>
    </>
  );
}
