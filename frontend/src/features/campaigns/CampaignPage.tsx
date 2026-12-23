import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { Link, Navigate, useParams } from 'react-router';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '../../components/dialog';
import { PageHeader } from '../../components/page';
import { Empty, ErrorState, Loading } from '../../components/states';
import { STATUS, StatusBadge, statusDetail } from '../../components/status';
import {
  Table,
  TableBody,
  TableCaption,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '../../components/table';
import { Button, Card, Section, Status } from '../../components/ui';
import { messageOf } from '../../lib/api';
import { formatMoment } from '../contacts/queries';
import { ROLE_NAMES, selectedWorkspace, workspaceQuery } from '../workspaces/queries';
import {
  backoff,
  campaignQuery,
  codeText,
  control,
  formatMoney,
  purposeName,
  READERS,
  REASON_NAMES,
  resultsQuery,
  type Campaign,
} from './queries';

const ACTIVE = new Set<Campaign['status']>(['RUNNING', 'SCHEDULED', 'VALIDATING']);
const PAUSABLE = new Set<Campaign['status']>(['RUNNING', 'SCHEDULED']);
const CANCELLABLE = new Set<Campaign['status']>([
  'DRAFT',
  'READY',
  'SCHEDULED',
  'RUNNING',
  'PAUSED',
]);
type MessageStatus = keyof typeof STATUS.message;
const MESSAGE_ORDER = Object.keys(STATUS.message) as MessageStatus[];

export function CampaignPage() {
  const workspaceId = selectedWorkspace();
  const { id } = useParams();
  if (!workspaceId || !id) return <Navigate to="/campaigns" replace />;
  return <Monitor workspaceId={workspaceId} campaignId={id} />;
}

function Monitor({ workspaceId, campaignId }: { workspaceId: string; campaignId: string }) {
  // When this page started watching; polling slows down from here.
  const [since] = useState(() => Date.now());
  const workspace = useQuery(workspaceQuery(workspaceId));
  // The worker moves the campaign; the page reads it again, more slowly over time.
  const campaign = useQuery({
    ...campaignQuery(workspaceId, campaignId),
    refetchInterval: (query) =>
      query.state.data && ACTIVE.has(query.state.data.status) ? backoff(Date.now() - since) : false,
  });
  if (workspace.isPending || campaign.isPending) return <Loading />;
  if (workspace.isError)
    return (
      <ErrorState error={messageOf(workspace.error)} onRetry={() => void workspace.refetch()} />
    );
  if (campaign.isError)
    return <ErrorState error={messageOf(campaign.error)} onRetry={() => void campaign.refetch()} />;
  const { role, timezone } = workspace.data;
  if (!READERS.has(role)) {
    return (
      <p>
        Peran Anda: {ROLE_NAMES[role]}. Kampanye hanya dapat dilihat oleh pemilik, admin dan
        operator.
      </p>
    );
  }
  const current = campaign.data;
  if (current.status === 'DRAFT')
    return <Navigate to={`/campaigns/${current.id}/edit/informasi`} replace />;
  return (
    <>
      <PageHeader
        title={current.name}
        description={
          <span className="flex flex-wrap gap-x-4">
            <Link className="text-accent underline" to="/campaigns">
              Kembali ke daftar kampanye
            </Link>
            <Link className="text-accent underline" to={`/analytics?campaign=${current.id}`}>
              Lihat analitik kampanye ini
            </Link>
          </span>
        }
        actions={<Controls workspaceId={workspaceId} campaign={current} />}
      />
      <Summary campaign={current} timezone={timezone} />
      <Counts campaign={current} />
      <Results
        workspaceId={workspaceId}
        campaign={current}
        timezone={timezone}
        polling={ACTIVE.has(current.status)}
        since={since}
      />
    </>
  );
}

function Summary({ campaign, timezone }: { campaign: Campaign; timezone: string }) {
  const when = (value: string | null | undefined) => (value ? formatMoment(value, timezone) : '—');
  const detail = statusDetail('campaign', campaign.status);
  return (
    <Card title="Ringkasan">
      <div aria-live="polite" className="space-y-1">
        <p>
          <StatusBadge kind="campaign" value={campaign.status} />{' '}
          {campaign.status === 'PAUSED' && campaign.status_reason
            ? REASON_NAMES[campaign.status_reason]
            : detail}
        </p>
        {campaign.status === 'READY' && (
          <p>
            <Link className="text-accent underline" to={`/campaigns/${campaign.id}/edit/kirim`}>
              Kirim atau jadwalkan kampanye ini
            </Link>
          </p>
        )}
      </div>
      <dl className="grid gap-x-6 gap-y-2 sm:grid-cols-2">
        <div>
          <dt className="text-muted">Tujuan</dt>
          <dd>{purposeName(campaign.purpose)}</dd>
        </div>
        <div>
          <dt className="text-muted">Anggaran</dt>
          <dd>{formatMoney(campaign.budget_minor, campaign.currency)}</dd>
        </div>
        <div>
          <dt className="text-muted">Jadwal</dt>
          <dd>{campaign.schedule_at ? when(campaign.schedule_at) : 'Langsung'}</dd>
        </div>
        <div>
          <dt className="text-muted">Pesan dibuat</dt>
          <dd>{when(campaign.launched_at)}</dd>
        </div>
        <div>
          <dt className="text-muted">Waktu selesai</dt>
          <dd>{when(campaign.completed_at)}</dd>
        </div>
      </dl>
    </Card>
  );
}

function Counts({ campaign }: { campaign: Campaign }) {
  const counts = campaign.message_counts;
  if (!counts) return null;
  const shown = MESSAGE_ORDER.filter((status) => (counts[status] ?? 0) > 0);
  return (
    <Section title="Status pesan">
      <dl className="grid gap-2 sm:grid-cols-3 lg:grid-cols-5">
        {shown.map((status) => (
          <div key={status} className="rounded-sm border border-line-soft p-3">
            <dt>
              <StatusBadge kind="message" value={status} />
            </dt>
            <dd className="text-heading font-semibold">{counts[status]}</dd>
          </div>
        ))}
      </dl>
      <p className="text-muted">
        "Diterima penyedia" belum berarti sampai ke penerima; status berikutnya datang dari
        penyedia.
      </p>
      {(counts['UNKNOWN'] ?? 0) > 0 && (
        <p role="status" className="text-danger">
          {statusDetail('message', 'UNKNOWN')}
        </p>
      )}
    </Section>
  );
}

function Controls({ workspaceId, campaign }: { workspaceId: string; campaign: Campaign }) {
  const queryClient = useQueryClient();
  const [cancelling, setCancelling] = useState(false);
  const act = useMutation({
    mutationFn: (operation: 'pause' | 'resume' | 'cancel') =>
      control(workspaceId, campaign, operation),
    onSuccess: async (saved) => {
      queryClient.setQueryData(campaignQuery(workspaceId, campaign.id).queryKey, saved);
      await queryClient.invalidateQueries({ queryKey: ['workspace', workspaceId, 'campaigns'] });
    },
  });
  return (
    <div className="space-y-1">
      <div className="flex flex-wrap gap-2">
        {PAUSABLE.has(campaign.status) && (
          <Button
            variant="secondary"
            disabled={act.isPending}
            onClick={() => {
              act.mutate('pause');
            }}
          >
            Jeda
          </Button>
        )}
        {campaign.status === 'PAUSED' && (
          <Button
            disabled={act.isPending}
            onClick={() => {
              act.mutate('resume');
            }}
          >
            Lanjutkan
          </Button>
        )}
        {CANCELLABLE.has(campaign.status) && (
          <Button
            variant="danger"
            disabled={act.isPending}
            onClick={() => {
              setCancelling(true);
            }}
          >
            Batalkan kampanye
          </Button>
        )}
      </div>
      <Status error={act.isError ? messageOf(act.error) : undefined} />
      <Dialog open={cancelling} onOpenChange={setCancelling}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Batalkan kampanye?</DialogTitle>
            <DialogDescription>
              Pesan yang belum dikirim dibatalkan. Pesan yang sudah diterima penyedia tidak dapat
              ditarik kembali.
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button
              variant="secondary"
              onClick={() => {
                setCancelling(false);
              }}
            >
              Jangan batalkan
            </Button>
            <Button
              variant="danger"
              onClick={() => {
                setCancelling(false);
                act.mutate('cancel');
              }}
            >
              Ya, batalkan
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}

function Results({
  workspaceId,
  campaign,
  timezone,
  polling,
  since,
}: {
  workspaceId: string;
  campaign: Campaign;
  timezone: string;
  polling: boolean;
  since: number;
}) {
  const results = useInfiniteQuery({
    ...resultsQuery(workspaceId, campaign.id),
    enabled: campaign.launched_at !== null && campaign.launched_at !== undefined,
    refetchInterval: () => (polling ? backoff(Date.now() - since) : false),
  });
  const items = results.data?.pages.flatMap((page) => page.items) ?? [];
  return (
    <Section title="Hasil per penerima">
      {!campaign.launched_at ? (
        <Empty>Pesan dibuat saat kampanye mulai berjalan.</Empty>
      ) : results.isPending ? (
        <Loading />
      ) : results.isError ? (
        <ErrorState error={messageOf(results.error)} onRetry={() => void results.refetch()} />
      ) : items.length === 0 ? (
        <Empty>Tidak ada penerima yang memenuhi syarat saat kampanye berjalan.</Empty>
      ) : (
        <>
          <Table scrollLabel="Tabel hasil per penerima">
            <TableCaption>Urut sesuai waktu pesan dibuat.</TableCaption>
            <TableHeader>
              <TableRow>
                <TableHead>Kontak</TableHead>
                <TableHead>Status</TableHead>
                <TableHead>Keterangan</TableHead>
                <TableHead>Dibuat</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {items.map((message) => (
                <TableRow key={message.id}>
                  <TableCell>{message.contact_name ?? '—'}</TableCell>
                  <TableCell>
                    <StatusBadge kind="message" value={message.status} />
                  </TableCell>
                  <TableCell className="[overflow-wrap:anywhere]">
                    {message.status === 'UNKNOWN'
                      ? statusDetail('message', 'UNKNOWN')
                      : codeText(message.last_error_code)}
                  </TableCell>
                  <TableCell>{formatMoment(message.created_at, timezone)}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
          {results.hasNextPage && (
            <Button
              variant="secondary"
              disabled={results.isFetchingNextPage}
              onClick={() => void results.fetchNextPage()}
            >
              Muat lebih banyak
            </Button>
          )}
        </>
      )}
    </Section>
  );
}
