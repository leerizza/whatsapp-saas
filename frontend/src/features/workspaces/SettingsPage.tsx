import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link } from 'react-router';
import { Card, Status } from '../../components/ui';
import { api, messageOf, unwrap, type Schemas } from '../../lib/api';
import { inWorkspace, ROLE_NAMES, selectedWorkspace, workspaceQuery } from './queries';
import { WorkspaceForm } from './WorkspaceForm';
import { Loading } from '../../components/states';
import { PageHeader } from '../../components/page';
import { UsageLimits } from '../campaigns/UsageLimits';

const ChooseLink = () => (
  <Link className="text-accent underline" to="/workspaces">
    Pilih workspace
  </Link>
);

export function SettingsPage() {
  const id = selectedWorkspace();
  return (
    <>
      <PageHeader title="Pengaturan" />
      {id ? (
        <Settings id={id} />
      ) : (
        <p>
          Belum ada workspace yang dipilih. <ChooseLink />
        </p>
      )}
    </>
  );
}

function Settings({ id }: { id: string }) {
  const queryClient = useQueryClient();
  const workspace = useQuery(workspaceQuery(id));
  const update = useMutation({
    mutationFn: async (body: Schemas['WorkspaceInput']) =>
      unwrap(await api.PATCH('/api/v1/workspaces/{id}', { params: inWorkspace(id), body })),
    onSuccess: async (data) => {
      queryClient.setQueryData(workspaceQuery(id).queryKey, data);
      await queryClient.invalidateQueries({ queryKey: ['workspaces'] });
    },
  });

  if (workspace.isPending) return <Loading />;
  if (workspace.isError) {
    return (
      <>
        <Status error={messageOf(workspace.error)} />
        <ChooseLink />
      </>
    );
  }
  const { name, category, timezone, role } = workspace.data;
  if (role !== 'OWNER') {
    return (
      <>
        <Card title={name}>
          <p>
            Peran Anda: {ROLE_NAMES[role]}. Hanya pemilik yang dapat mengubah profil workspace.
            Pengguna dikelola di{' '}
            <Link className="text-accent underline" to="/settings/members">
              Pengguna dan Hak Akses
            </Link>
            .
          </p>
        </Card>
        {(role === 'ADMIN' || role === 'OPERATOR') && (
          <UsageLimits workspaceId={id} owner={false} />
        )}
      </>
    );
  }
  return (
    <>
      <Card title="Profil workspace">
        <WorkspaceForm
          key={id}
          initial={{ name, category, timezone }}
          submitLabel="Simpan"
          busy={update.isPending}
          error={update.isError ? messageOf(update.error) : undefined}
          success={update.isSuccess ? 'Perubahan tersimpan.' : undefined}
          onSubmit={update.mutate}
        />
      </Card>
      <UsageLimits workspaceId={id} owner />
    </>
  );
}
