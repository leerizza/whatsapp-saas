import { queryOptions } from '@tanstack/react-query';
import { api, unwrap, workspaceHeader, type Schemas } from '../../lib/api';
import { zonedToUtc } from '../campaigns/queries';

export type Metrics = Schemas['Metrics'];
export type Period = { start: string; end: string };

const header = (workspaceId: string) => ({ header: workspaceHeader(workspaceId) });

export const overviewQuery = (workspaceId: string, period: Period) =>
  queryOptions({
    queryKey: ['workspace', workspaceId, 'analytics', 'overview', period.start, period.end],
    queryFn: async () =>
      unwrap(
        await api.GET('/api/v1/analytics/overview', {
          params: {
            ...header(workspaceId),
            query: { period_start: period.start, period_end: period.end },
          },
        }),
      ),
  });

export const campaignMetricsQuery = (
  workspaceId: string,
  period: Period,
  campaignId: string | undefined,
) =>
  queryOptions({
    queryKey: [
      'workspace',
      workspaceId,
      'analytics',
      'campaigns',
      period.start,
      period.end,
      campaignId ?? 'all',
    ],
    queryFn: async () =>
      unwrap(
        await api.GET('/api/v1/analytics/campaigns', {
          params: {
            ...header(workspaceId),
            query: {
              period_start: period.start,
              period_end: period.end,
              ...(campaignId ? { campaign_id: campaignId } : {}),
            },
          },
        }),
      ),
  });

/** The month's limit for every member, viewers included (D40). */
export const analyticsUsageQuery = (workspaceId: string) =>
  queryOptions({
    queryKey: ['workspace', workspaceId, 'analytics', 'usage'],
    queryFn: async () =>
      unwrap(await api.GET('/api/v1/analytics/usage', { params: header(workspaceId) })),
  });

const MONTHS = [
  'Januari',
  'Februari',
  'Maret',
  'April',
  'Mei',
  'Juni',
  'Juli',
  'Agustus',
  'September',
  'Oktober',
  'November',
  'Desember',
];

/** This month and the eleven before it, as [value, label] with the workspace's calendar. */
export function recentMonths(now: Date, timeZone: string): (readonly [string, string])[] {
  const parts = new Intl.DateTimeFormat('en-CA', { timeZone, year: 'numeric', month: '2-digit' })
    .formatToParts(now)
    .reduce<Record<string, string>>((all, part) => ({ ...all, [part.type]: part.value }), {});
  let year = Number(parts['year']);
  let month = Number(parts['month']);
  const found: (readonly [string, string])[] = [];
  for (let step = 0; step < 12; step += 1) {
    found.push([`${year}-${String(month).padStart(2, '0')}`, `${MONTHS[month - 1]} ${year}`]);
    month -= 1;
    if (month === 0) {
      month = 12;
      year -= 1;
    }
  }
  return found;
}

/** A month ("2026-12") as the instants where it starts and ends in the workspace's zone. */
export function monthPeriod(month: string, timeZone: string): Period {
  const [year = 0, number = 1] = month.split('-').map(Number);
  const following =
    number === 12 ? `${year + 1}-01` : `${year}-${String(number + 1).padStart(2, '0')}`;
  return {
    start: zonedToUtc(`${month}-01T00:00`, timeZone).toISOString(),
    end: zonedToUtc(`${following}-01T00:00`, timeZone).toISOString(),
  };
}

/** A rate as a percentage with one decimal, written the Indonesian way ("66,7%"). */
export function percent(rate: number): string {
  const tenths = Math.round(rate * 1000);
  const whole = Math.trunc(tenths / 10);
  const decimal = tenths % 10;
  return decimal === 0 ? `${whole}%` : `${whole},${decimal}%`;
}

/** D37: every rate names its denominator; with none, it is unknown, never 0%. */
export function rateText(
  rate: number | null | undefined,
  part: number | null,
  whole: number,
  of: string,
) {
  if (rate === null || rate === undefined || whole === 0) return `Belum ada data (0 ${of})`;
  return part === null
    ? `${percent(rate)} dari ${whole} ${of}`
    : `${percent(rate)} · ${part} dari ${whole} ${of}`;
}
