import { useQuery } from '@tanstack/react-query';
import { useState } from 'react';
import { Link } from 'react-router';
import { PageHeader } from '../../components/page';
import { ErrorState, Loading } from '../../components/states';
import { Card, Select } from '../../components/ui';
import { messageOf } from '../../lib/api';
import { formatMoney } from '../campaigns/queries';
import { selectedWorkspace, workspaceQuery } from '../workspaces/queries';
import { Fact, MetricsView } from './MetricsView';
import { analyticsUsageQuery, monthPeriod, overviewQuery, recentMonths } from './queries';

export function OverviewPage() {
  const id = selectedWorkspace();
  return id ? (
    <Overview workspaceId={id} />
  ) : (
    <>
      <PageHeader title="Ringkasan" />
      <p>
        Belum ada workspace yang dipilih.{' '}
        <Link className="text-accent underline" to="/workspaces">
          Pilih workspace
        </Link>
      </p>
    </>
  );
}

function Overview({ workspaceId }: { workspaceId: string }) {
  const workspace = useQuery(workspaceQuery(workspaceId));
  if (workspace.isPending) return <Loading />;
  if (workspace.isError)
    return (
      <ErrorState error={messageOf(workspace.error)} onRetry={() => void workspace.refetch()} />
    );
  return <Dashboard workspaceId={workspaceId} timezone={workspace.data.timezone} />;
}

export function MonthPicker({
  timezone,
  month,
  onChange,
}: {
  timezone: string;
  month: string;
  onChange: (month: string) => void;
}) {
  const [months] = useState(() => recentMonths(new Date(), timezone));
  return (
    <Select
      label="Periode"
      value={month}
      options={months}
      onChange={(event) => {
        onChange(event.target.value);
      }}
    />
  );
}

export function useMonth(timezone: string) {
  const [month, setMonth] = useState(() => recentMonths(new Date(), timezone)[0]?.[0] ?? '');
  return [month, setMonth, monthPeriod(month, timezone)] as const;
}

function Dashboard({ workspaceId, timezone }: { workspaceId: string; timezone: string }) {
  const [month, setMonth, period] = useMonth(timezone);
  const metrics = useQuery(overviewQuery(workspaceId, period));
  const usage = useQuery(analyticsUsageQuery(workspaceId));
  return (
    <>
      <PageHeader
        title="Ringkasan"
        description="Kontak dan hasil kampanye workspace ini. Angka dihitung dari pesan kampanye yang dibuat pada periode yang dipilih."
        actions={<MonthPicker timezone={timezone} month={month} onChange={setMonth} />}
      />
      {metrics.isPending ? (
        <Loading />
      ) : metrics.isError ? (
        <ErrorState error={messageOf(metrics.error)} onRetry={() => void metrics.refetch()} />
      ) : (
        <>
          <Card title="Kontak dan kampanye">
            <dl className="grid gap-2 sm:grid-cols-3">
              <Fact label="Kontak aktif" value={metrics.data.contacts ?? 0} />
              <Fact
                label="Kontak yang dapat dihubungi"
                value={metrics.data.eligible ?? 0}
                hint="Punya nomor atau ID WhatsApp dan sudah memberi persetujuan untuk setidaknya satu keperluan."
              />
              <Fact
                label="Kampanye aktif"
                value={metrics.data.active_campaigns ?? 0}
                hint="Terjadwal, sedang diproses atau dijeda."
              />
            </dl>
          </Card>
          <MetricsView metrics={metrics.data} timezone={timezone} />
        </>
      )}
      {usage.isSuccess && (
        <Card title="Batas penggunaan bulan ini">
          <p>
            {usage.data.configured
              ? `${formatMoney(usage.data.reserved_minor, usage.data.currency)} dipesan dari ${formatMoney(usage.data.limit_minor, usage.data.currency)}.`
              : 'Pemilik belum mengatur batas bulan ini; kampanye belum dapat dikirim.'}{' '}
            Estimasi biaya; tagihan aktual dapat berbeda.
          </p>
        </Card>
      )}
    </>
  );
}
