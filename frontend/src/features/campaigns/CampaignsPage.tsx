import { useInfiniteQuery, useQuery } from '@tanstack/react-query';
import { Plus } from 'lucide-react';
import { useState } from 'react';
import { Link } from 'react-router';
import { PageHeader } from '../../components/page';
import { Empty, ErrorState, Loading } from '../../components/states';
import { STATUS, StatusBadge, statusText } from '../../components/status';
import {
  Table,
  TableBody,
  TableCaption,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '../../components/table';
import { Button, buttonClass, Section, Select } from '../../components/ui';
import { messageOf } from '../../lib/api';
import { formatMoment } from '../contacts/queries';
import { ROLE_NAMES, selectedWorkspace, workspaceQuery } from '../workspaces/queries';
import {
  campaignsQuery,
  purposeName,
  READERS,
  type Campaign,
  type CampaignStatus,
} from './queries';

const FILTERS = [
  ['', 'Semua status'],
  ...(Object.keys(STATUS.campaign) as CampaignStatus[]).map(
    (value) => [value, statusText('campaign', value)] as const,
  ),
] as const;

/** A draft continues in the wizard; anything confirmed opens its monitoring page. */
export const campaignLink = (campaign: Campaign) =>
  campaign.status === 'DRAFT'
    ? `/campaigns/${campaign.id}/edit/informasi`
    : `/campaigns/${campaign.id}`;

export function CampaignsPage() {
  const id = selectedWorkspace();
  return id ? (
    <Campaigns workspaceId={id} />
  ) : (
    <>
      <PageHeader title="Kampanye" />
      <p>
        Belum ada workspace yang dipilih.{' '}
        <Link className="text-accent underline" to="/workspaces">
          Pilih workspace
        </Link>
      </p>
    </>
  );
}

function Campaigns({ workspaceId }: { workspaceId: string }) {
  const workspace = useQuery(workspaceQuery(workspaceId));
  if (workspace.isPending) return <Loading />;
  if (workspace.isError)
    return (
      <ErrorState error={messageOf(workspace.error)} onRetry={() => void workspace.refetch()} />
    );
  const { role, timezone } = workspace.data;
  if (!READERS.has(role)) {
    return (
      <>
        <PageHeader title="Kampanye" />
        <p>
          Peran Anda: {ROLE_NAMES[role]}. Kampanye hanya dapat dilihat oleh pemilik, admin dan
          operator.
        </p>
      </>
    );
  }
  return (
    <>
      <PageHeader
        title="Kampanye"
        description="Kirim template yang disetujui ke grup kontak yang sudah memberi persetujuan."
        actions={
          <Link to="/campaigns/new" className={buttonClass()}>
            <Plus className="size-4" aria-hidden />
            Buat kampanye
          </Link>
        }
      />
      <CampaignList workspaceId={workspaceId} timezone={timezone} />
    </>
  );
}

function CampaignList({ workspaceId, timezone }: { workspaceId: string; timezone: string }) {
  const [status, setStatus] = useState<CampaignStatus>();
  const campaigns = useInfiniteQuery(campaignsQuery(workspaceId, status));
  const items = campaigns.data?.pages.flatMap((page) => page.items) ?? [];
  return (
    <Section
      title="Daftar kampanye"
      actions={
        <Select
          label="Status"
          hideLabel
          value={status ?? ''}
          options={FILTERS}
          onChange={(event) => {
            setStatus((event.target.value || undefined) as CampaignStatus | undefined);
          }}
        />
      }
    >
      {campaigns.isPending ? (
        <Loading />
      ) : campaigns.isError ? (
        <ErrorState error={messageOf(campaigns.error)} onRetry={() => void campaigns.refetch()} />
      ) : items.length === 0 ? (
        <Empty>
          {status
            ? `Tidak ada kampanye berstatus ${statusText('campaign', status)}.`
            : 'Belum ada kampanye. Buat kampanye pertama Anda.'}
        </Empty>
      ) : (
        <>
          <Table>
            <TableCaption>Kampanye terbaru lebih dulu.</TableCaption>
            <TableHeader>
              <TableRow>
                <TableHead>Nama</TableHead>
                <TableHead>Tujuan</TableHead>
                <TableHead>Status</TableHead>
                <TableHead>Dibuat</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {items.map((campaign) => (
                <TableRow key={campaign.id}>
                  <TableCell>
                    <Link className="font-medium text-accent underline" to={campaignLink(campaign)}>
                      {campaign.name}
                    </Link>
                  </TableCell>
                  <TableCell>{purposeName(campaign.purpose)}</TableCell>
                  <TableCell>
                    <StatusBadge kind="campaign" value={campaign.status} />
                  </TableCell>
                  <TableCell>
                    {campaign.created_at ? formatMoment(campaign.created_at, timezone) : '—'}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
          {campaigns.hasNextPage && (
            <Button
              variant="secondary"
              disabled={campaigns.isFetchingNextPage}
              onClick={() => void campaigns.fetchNextPage()}
            >
              Muat lebih banyak
            </Button>
          )}
        </>
      )}
    </Section>
  );
}
