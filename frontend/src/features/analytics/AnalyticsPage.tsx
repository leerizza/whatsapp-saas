import { useInfiniteQuery, useQuery } from '@tanstack/react-query';
import { Link, useSearchParams } from 'react-router';
import { PageHeader } from '../../components/page';
import { ErrorState, Loading } from '../../components/states';
import { Select } from '../../components/ui';
import { messageOf } from '../../lib/api';
import { campaignsQuery, READERS } from '../campaigns/queries';
import { selectedWorkspace, workspaceQuery } from '../workspaces/queries';
import { MetricsView } from './MetricsView';
import { MonthPicker, useMonth } from './OverviewPage';
import { campaignMetricsQuery } from './queries';

export function AnalyticsPage() {
  const id = selectedWorkspace();
  return id ? (
    <Analytics workspaceId={id} />
  ) : (
    <>
      <PageHeader title="Analitik" />
      <p>
        Belum ada workspace yang dipilih.{' '}
        <Link className="text-accent underline" to="/workspaces">
          Pilih workspace
        </Link>
      </p>
    </>
  );
}

function Analytics({ workspaceId }: { workspaceId: string }) {
  const workspace = useQuery(workspaceQuery(workspaceId));
  if (workspace.isPending) return <Loading />;
  if (workspace.isError)
    return (
      <ErrorState error={messageOf(workspace.error)} onRetry={() => void workspace.refetch()} />
    );
  return (
    <Report
      workspaceId={workspaceId}
      timezone={workspace.data.timezone}
      // Viewers read aggregates only; naming one campaign needs the campaign list.
      canPick={READERS.has(workspace.data.role)}
    />
  );
}

function CampaignPicker({
  workspaceId,
  value,
  onChange,
}: {
  workspaceId: string;
  value: string;
  onChange: (value: string) => void;
}) {
  const campaigns = useInfiniteQuery(campaignsQuery(workspaceId, undefined));
  const items = (campaigns.data?.pages.flatMap((page) => page.items) ?? []).filter(
    (campaign) => campaign.status !== 'DRAFT' && campaign.status !== 'READY',
  );
  const options = [
    ['', 'Semua kampanye'] as const,
    ...items.map((campaign) => [campaign.id, campaign.name] as const),
  ];
  return (
    <Select
      label="Kampanye"
      value={value}
      options={options}
      onChange={(event) => {
        onChange(event.target.value);
      }}
    />
  );
}

function Report({
  workspaceId,
  timezone,
  canPick,
}: {
  workspaceId: string;
  timezone: string;
  canPick: boolean;
}) {
  const [month, setMonth, period] = useMonth(timezone);
  const [search, setSearch] = useSearchParams();
  const campaignId = canPick ? (search.get('campaign') ?? '') : '';
  const metrics = useQuery(campaignMetricsQuery(workspaceId, period, campaignId || undefined));
  return (
    <>
      <PageHeader
        title="Analitik"
        description="Hasil kampanye dengan penyebut setiap tingkat. Pesan yang diterima penyedia belum tentu sampai."
        actions={
          <div className="flex flex-wrap gap-2">
            <MonthPicker timezone={timezone} month={month} onChange={setMonth} />
            {canPick && (
              <CampaignPicker
                workspaceId={workspaceId}
                value={campaignId}
                onChange={(value) => {
                  setSearch(value ? { campaign: value } : {}, { replace: true });
                }}
              />
            )}
          </div>
        }
      />
      {!canPick && (
        <p className="text-muted">
          Anda melihat angka gabungan semua kampanye. Rincian per kampanye tersedia untuk pemilik,
          admin dan operator.
        </p>
      )}
      {metrics.isPending ? (
        <Loading />
      ) : metrics.isError ? (
        <ErrorState error={messageOf(metrics.error)} onRetry={() => void metrics.refetch()} />
      ) : (
        <MetricsView metrics={metrics.data} timezone={timezone} />
      )}
    </>
  );
}
