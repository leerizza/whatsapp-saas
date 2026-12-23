import type { ReactNode } from 'react';
import { StatusBadge, statusDetail } from '../../components/status';
import { Card } from '../../components/ui';
import { formatMoment } from '../contacts/queries';
import { formatMoney } from '../campaigns/queries';
import { rateText, type Metrics } from './queries';

function Fact({ label, value, hint }: { label: string; value: ReactNode; hint?: string }) {
  return (
    <div className="rounded-sm border border-line-soft p-3">
      <dt className="text-muted">{label}</dt>
      <dd className="text-heading font-semibold">{value}</dd>
      {hint && <dd className="text-caption text-muted">{hint}</dd>}
    </div>
  );
}

/** Campaign messages of the period by status. Acceptance is never shown as delivery. */
function Statuses({ metrics }: { metrics: Metrics }) {
  const rows = [
    ['PENDING', metrics.queued ?? 0],
    ['ACCEPTED', metrics.accepted],
    ['SENT', metrics.sent ?? 0],
    ['DELIVERED', metrics.delivered],
    ['READ', metrics.read],
    ['FAILED', metrics.failed],
    ['SKIPPED', metrics.skipped ?? 0],
    ['UNKNOWN', metrics.unknown],
  ] as const;
  return (
    <Card title="Pesan kampanye menurut status">
      <dl className="grid gap-2 sm:grid-cols-2 lg:grid-cols-4">
        {rows.map(([status, count]) => (
          <div key={status} className="rounded-sm border border-line-soft p-3">
            <dt>
              <StatusBadge kind="message" value={status} />
            </dt>
            <dd className="text-heading font-semibold">{count}</dd>
          </div>
        ))}
      </dl>
      <p className="text-muted">
        Satu pesan dihitung sekali menurut status terjauhnya. "Diterima penyedia" mencakup pesan
        yang kemudian terkirim, sampai atau dibaca; "Diterima penyedia" belum berarti sampai.
      </p>
      {metrics.unknown > 0 && (
        <p role="status" className="text-danger">
          {statusDetail('message', 'UNKNOWN')}
        </p>
      )}
    </Card>
  );
}

function Rates({ metrics }: { metrics: Metrics }) {
  return (
    <Card title="Tingkat keberhasilan">
      <dl className="grid gap-2 sm:grid-cols-2">
        <Fact
          label="Tingkat sampai"
          value={rateText(
            metrics.delivery_rate,
            metrics.delivered,
            metrics.accepted,
            'diterima penyedia',
          )}
        />
        <Fact
          label="Tingkat dibaca"
          value={rateText(metrics.read_rate, metrics.read, metrics.delivered, 'yang sampai')}
        />
        <Fact
          label="Tingkat balasan"
          value={rateText(
            metrics.reply_rate,
            metrics.unique_replies ?? 0,
            metrics.delivered_recipients ?? 0,
            'penerima yang pesannya sampai',
          )}
          hint="Kontak yang membalas dalam 24 jam setelah pesan kampanye sampai."
        />
        <Fact
          label="Tingkat gagal"
          value={rateText(
            metrics.failure_rate,
            // Failures among attempted messages only (D37), so no count is shown beside it.
            null,
            metrics.attempted ?? 0,
            'yang dicoba dikirim',
          )}
        />
      </dl>
    </Card>
  );
}

function Costs({ metrics }: { metrics: Metrics }) {
  return (
    <Card title="Biaya">
      <dl className="grid gap-2 sm:grid-cols-2">
        <Fact
          label="Estimasi biaya"
          value={formatMoney(metrics.estimated_minor, metrics.currency)}
          hint="Estimasi biaya; tagihan aktual dapat berbeda."
        />
        <Fact
          label="Tagihan aktual"
          value={
            metrics.actual_minor === null || metrics.actual_minor === undefined
              ? 'Belum dilaporkan penyedia'
              : formatMoney(metrics.actual_minor, metrics.currency)
          }
        />
      </dl>
    </Card>
  );
}

export function MetricsView({ metrics, timezone }: { metrics: Metrics; timezone: string }) {
  const empty =
    metrics.accepted === 0 && (metrics.attempted ?? 0) === 0 && (metrics.queued ?? 0) === 0;
  return (
    <div className="space-y-4" aria-live="polite">
      {empty ? (
        <Card title="Pesan kampanye">
          <p>
            Belum ada pesan kampanye pada periode ini, jadi belum ada tingkat yang bisa dihitung.
          </p>
        </Card>
      ) : (
        <>
          <Statuses metrics={metrics} />
          <Rates metrics={metrics} />
        </>
      )}
      <Costs metrics={metrics} />
      <p className="text-caption text-muted">
        Data per {formatMoment(metrics.as_of, timezone)}. Periode{' '}
        {formatMoment(metrics.period_start, timezone)} sampai{' '}
        {formatMoment(metrics.period_end, timezone)}.
      </p>
    </div>
  );
}

export { Fact };
