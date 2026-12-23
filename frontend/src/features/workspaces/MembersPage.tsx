/**
 * Pengguna dan Hak Akses (roadmap 2b.5): members, invitations and what each role may do,
 * split out of `/settings`. Only the owner manages members (FR-02); the API enforces it,
 * and this page only avoids asking for what it would refuse.
 */

import { useQuery } from '@tanstack/react-query';
import { Link } from 'react-router';
import { PageHeader } from '../../components/page';
import { Loading } from '../../components/states';
import {
  Table,
  TableBody,
  TableCaption,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '../../components/table';
import { Card, Section, Status } from '../../components/ui';
import { messageOf } from '../../lib/api';
import { Invitations } from './Invitations';
import { Members } from './Members';
import { ROLE_NAMES, selectedWorkspace, workspaceQuery, type Role } from './queries';

/** What the app lets each role do today; SECURITY.md and the API are the authority. */
const ACCESS: [Role, string][] = [
  [
    'OWNER',
    'Semua hak Admin, ditambah mengubah profil workspace, mengelola pengguna dan undangan, serta menghubungkan dan memutus akun WhatsApp.',
  ],
  [
    'ADMIN',
    'Mengelola kontak, grup, persetujuan dan impor kontak, serta membuat dan mengajukan template pesan. Dapat melihat akun WhatsApp.',
  ],
  ['OPERATOR', 'Melihat kontak, template pesan dan akun WhatsApp tanpa mengubahnya.'],
  [
    'VIEWER',
    'Tidak dapat melihat data kontak atau isi pesan. Laporan ringkasan untuk peran ini menyusul bersama halaman Analitik.',
  ],
];

const ChooseLink = () => (
  <Link className="text-accent underline" to="/workspaces">
    Pilih workspace
  </Link>
);

export function MembersPage() {
  const id = selectedWorkspace();
  return (
    <>
      <PageHeader
        title="Pengguna dan Hak Akses"
        description="Undang orang ke workspace ini, atur perannya, dan cabut aksesnya bila perlu."
      />
      {id ? (
        <Access id={id} />
      ) : (
        <p>
          Belum ada workspace yang dipilih. <ChooseLink />
        </p>
      )}
    </>
  );
}

function Access({ id }: { id: string }) {
  const workspace = useQuery(workspaceQuery(id));
  if (workspace.isPending) return <Loading />;
  if (workspace.isError) {
    return (
      <>
        <Status error={messageOf(workspace.error)} />
        <ChooseLink />
      </>
    );
  }
  const { name, role } = workspace.data;
  return (
    <>
      {role === 'OWNER' ? (
        <>
          <Members workspaceId={id} />
          <Invitations workspaceId={id} />
        </>
      ) : (
        <Card title={name}>
          <p>Peran Anda: {ROLE_NAMES[role]}. Hanya pemilik yang dapat mengelola pengguna.</p>
        </Card>
      )}
      <Section title="Hak akses per peran">
        <Table>
          <TableCaption>Apa yang dapat dilakukan tiap peran</TableCaption>
          <TableHeader>
            <TableRow>
              <TableHead>Peran</TableHead>
              <TableHead>Hak akses</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {ACCESS.map(([key, text]) => (
              <TableRow key={key}>
                <TableCell className="font-medium whitespace-nowrap">{ROLE_NAMES[key]}</TableCell>
                <TableCell className="whitespace-normal">{text}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </Section>
    </>
  );
}
