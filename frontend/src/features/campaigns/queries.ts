import { infiniteQueryOptions, queryOptions } from '@tanstack/react-query';
import { api, unwrap, workspaceHeader, type Schemas } from '../../lib/api';

export type Campaign = Schemas['Campaign'];
export type CampaignStatus = Campaign['status'];
export type CampaignInput = Schemas['CampaignInput'];
export type Preview = Schemas['CampaignPreview'];
export type Purpose = NonNullable<Campaign['purpose']>;
export type Reason = NonNullable<Campaign['status_reason']>;
export type Exclusion = keyof NonNullable<Preview['exclusion_counts']>;
export type Usage = Schemas['Usage'];

export const READERS = new Set(['OWNER', 'ADMIN', 'OPERATOR']);
export const MANAGERS = new Set(['OWNER', 'ADMIN']);

/** D29: the purpose decides the template category the provider charges for. */
export const PURPOSES: readonly (readonly [Purpose, string, 'UTILITY' | 'MARKETING'])[] = [
  ['APPOINTMENT', 'Pengingat janji', 'UTILITY'],
  ['ORDER_UPDATE', 'Kabar pesanan', 'UTILITY'],
  ['CUSTOMER_CARE', 'Layanan pelanggan', 'UTILITY'],
  ['CONSENTED_MARKETING', 'Pemasaran (dengan persetujuan)', 'MARKETING'],
];
export const purposeName = (purpose: Purpose | undefined) =>
  PURPOSES.find(([value]) => value === purpose)?.[1] ?? '—';
export const categoryFor = (purpose: Purpose) =>
  PURPOSES.find(([value]) => value === purpose)?.[2] ?? 'UTILITY';

export const EXCLUSION_NAMES: Record<Exclusion, string> = {
  ARCHIVED: 'Kontak diarsipkan',
  INVALID_NUMBER: 'Nomor tidak valid atau kosong',
  OPTED_OUT: 'Sudah berhenti berlangganan',
  NO_CONSENT_FOR_PURPOSE: 'Belum setuju untuk keperluan ini',
  MISSING_VARIABLE: 'Data variabel kosong',
  FREQUENCY_CAP: 'Melewati batas frekuensi',
};
// The order the server checks them in, so the list reads the same way.
export const EXCLUSIONS = Object.keys(EXCLUSION_NAMES) as Exclusion[];

export const REASON_NAMES: Record<Reason, string> = {
  MANUAL: 'Dijeda oleh pengguna.',
  ACCOUNT_NOT_CONNECTED: 'Akun WhatsApp tidak terhubung atau dibatasi. Periksa Integrasi.',
  TEMPLATE_NOT_APPROVED: 'Template tidak lagi disetujui penyedia.',
  BUDGET_LIMIT_MISSING: 'Batas penggunaan bulan ini belum diatur pemilik.',
  BUDGET_EXHAUSTED: 'Batas penggunaan bulan ini sudah tercapai.',
  CAMPAIGN_BUDGET_EXHAUSTED: 'Anggaran kampanye ini sudah habis.',
  RATE_MISSING: 'Tarif untuk sebagian penerima belum tersedia.',
};

/** Where in the wizard a draft continues. One URL per step (plan 3.3). */
export const STEPS = [
  ['informasi', 'Informasi'],
  ['penerima', 'Penerima'],
  ['template', 'Template dan variabel'],
  ['pratinjau', 'Pratinjau dan validasi'],
  ['kirim', 'Jadwal dan kirim'],
] as const;
export type Step = (typeof STEPS)[number][0];

const paged = {
  initialPageParam: null as string | null,
  getNextPageParam: (last: { next_cursor: string | null }) => last.next_cursor,
};
const cursor = (pageParam: string | null) => (pageParam ? { cursor: pageParam } : {});

export const campaignsQuery = (workspaceId: string, status: CampaignStatus | undefined) =>
  infiniteQueryOptions({
    ...paged,
    queryKey: ['workspace', workspaceId, 'campaigns', status ?? 'all'],
    queryFn: async ({ pageParam }) =>
      unwrap(
        await api.GET('/api/v1/campaigns', {
          params: {
            header: workspaceHeader(workspaceId),
            query: { limit: 25, ...(status ? { status } : {}), ...cursor(pageParam) },
          },
        }),
      ),
  });

export const campaignQuery = (workspaceId: string, campaignId: string) =>
  queryOptions({
    queryKey: ['workspace', workspaceId, 'campaign', campaignId],
    queryFn: async () =>
      unwrap(
        await api.GET('/api/v1/campaigns/{id}', {
          params: { path: { id: campaignId }, header: workspaceHeader(workspaceId) },
        }),
      ),
  });

export const resultsQuery = (workspaceId: string, campaignId: string) =>
  infiniteQueryOptions({
    ...paged,
    queryKey: ['workspace', workspaceId, 'campaign', campaignId, 'results'],
    queryFn: async ({ pageParam }) =>
      unwrap(
        await api.GET('/api/v1/campaigns/{id}/results', {
          params: {
            path: { id: campaignId },
            header: workspaceHeader(workspaceId),
            query: { limit: 50, ...cursor(pageParam) },
          },
        }),
      ),
  });

export const usageQuery = (workspaceId: string) =>
  queryOptions({
    queryKey: ['workspace', workspaceId, 'usage'],
    queryFn: async () =>
      unwrap(
        await api.GET('/api/v1/usage/limits', {
          params: { header: workspaceHeader(workspaceId) },
        }),
      ),
  });

/** Amounts are stored in minor units (D28); IDR and USD both have two decimals. */
export function formatMoney(minor: number | null | undefined, currency = 'IDR') {
  if (minor === null || minor === undefined) return 'Belum dapat diperkirakan';
  // Decimals are set here, not left to the ICU version: whole Rupiah show none, cents show two.
  const value = minor / 100;
  const digits = Number.isInteger(value) ? 0 : 2;
  return new Intl.NumberFormat('id-ID', {
    style: 'currency',
    currency,
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  }).format(value);
}

/** The {{n}} or {{name}} placeholders of a body, once each, in the provider's order. */
export function placeholders(body: string): string[] {
  const found = [...body.matchAll(/\{\{\s*([A-Za-z0-9_]{1,64})\s*\}\}/g)].map((m) => m[1] ?? '');
  const unique = [...new Set(found)];
  const numbered = unique.filter((name) => /^\d+$/.test(name)).sort((a, b) => +a - +b);
  return [...numbered, ...unique.filter((name) => !/^\d+$/.test(name))];
}

/**
 * The UTC instant of a wall-clock time in a timezone, without a date library: the offset
 * at that moment is read back from Intl and applied, twice so a DST edge settles.
 */
export function zonedToUtc(local: string, timeZone: string): Date {
  const [date = '', time = '00:00'] = local.split('T');
  const [y = 0, mo = 1, d = 1] = date.split('-').map(Number);
  const [h = 0, mi = 0] = time.split(':').map(Number);
  const wanted = Date.UTC(y, mo - 1, d, h, mi);
  let guess = wanted;
  for (let i = 0; i < 2; i++) guess = wanted - offsetAt(new Date(guess), timeZone);
  return new Date(guess);
}

function offsetAt(moment: Date, timeZone: string): number {
  const parts = Object.fromEntries(
    new Intl.DateTimeFormat('en-US', {
      timeZone,
      hourCycle: 'h23',
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
      second: '2-digit',
    })
      .formatToParts(moment)
      .map((part) => [part.type, part.value]),
  );
  const asUtc = Date.UTC(
    Number(parts['year']),
    Number(parts['month']) - 1,
    Number(parts['day']),
    Number(parts['hour']),
    Number(parts['minute']),
    Number(parts['second']),
  );
  return asUtc - Math.floor(moment.getTime() / 1000) * 1000;
}

const withKey = (workspaceId: string) => ({
  ...workspaceHeader(workspaceId),
  'Idempotency-Key': crypto.randomUUID(),
});

type Control = 'start' | 'pause' | 'resume' | 'cancel' | 'reopen';

/** One transition, revision-checked by the server. The answer is the campaign as stored:
 * a start is "accepted for processing", never shown as sent (UI guidelines). */
export async function control(workspaceId: string, campaign: Campaign, operation: Control) {
  const params = { path: { id: campaign.id }, header: withKey(workspaceId) };
  const body = { revision: campaign.revision };
  const calls = {
    start: () => api.POST('/api/v1/campaigns/{id}/start', { params, body }),
    pause: () => api.POST('/api/v1/campaigns/{id}/pause', { params, body }),
    resume: () => api.POST('/api/v1/campaigns/{id}/resume', { params, body }),
    cancel: () => api.POST('/api/v1/campaigns/{id}/cancel', { params, body }),
    reopen: () => api.POST('/api/v1/campaigns/{id}/reopen', { params, body }),
  };
  return unwrap(await calls[operation]());
}

export async function schedule(workspaceId: string, campaign: Campaign, at: Date) {
  return unwrap(
    await api.POST('/api/v1/campaigns/{id}/schedule', {
      params: { path: { id: campaign.id }, header: withKey(workspaceId) },
      body: { revision: campaign.revision, schedule_at: at.toISOString() },
    }),
  );
}

export async function validate(workspaceId: string, campaign: Campaign) {
  return unwrap(
    await api.POST('/api/v1/campaigns/{id}/validate', {
      params: { path: { id: campaign.id }, header: withKey(workspaceId) },
      body: { revision: campaign.revision },
    }),
  );
}

export async function confirm(
  workspaceId: string,
  preview: Preview,
  campaignId: string,
  budget: number,
) {
  return unwrap(
    await api.POST('/api/v1/campaigns/{id}/confirm', {
      params: { path: { id: campaignId }, header: withKey(workspaceId) },
      body: {
        revision: preview.revision,
        preview_hash: preview.preview_hash,
        quote_id: preview.quote.quote_id,
        approved_budget_minor: budget,
      },
    }),
  );
}

export const renderQuery = (workspaceId: string, campaignId: string, revision: number) =>
  queryOptions({
    queryKey: ['workspace', workspaceId, 'campaign', campaignId, 'render', revision],
    queryFn: async () =>
      unwrap(
        await api.GET('/api/v1/campaigns/{id}/render', {
          params: { path: { id: campaignId }, header: workspaceHeader(workspaceId) },
        }),
      ),
  });

/** What a draft holds, as the input the server takes back on every step. */
export function inputOf(campaign: Campaign): CampaignInput {
  return {
    name: campaign.name,
    account_id: campaign.account_id ?? '',
    template_version_id: campaign.template_version_id ?? '',
    purpose: campaign.purpose ?? 'APPOINTMENT',
    group_ids: campaign.group_ids ?? [],
    variable_mapping: campaign.variable_mapping ?? {},
    budget_minor: campaign.budget_minor ?? 0,
    currency: campaign.currency ?? 'IDR',
  };
}

/**
 * Polling that slows down with the time the page has been watching, not with the number of
 * updates (the wizard's saves would otherwise start it at its slowest): every 2 s for the
 * first 30 s, every 5 s up to 2 minutes, every 15 s up to 10 minutes, then every 30 s.
 */
export function backoff(watchingMs: number) {
  if (watchingMs < 30_000) return 2_000;
  if (watchingMs < 120_000) return 5_000;
  if (watchingMs < 600_000) return 15_000;
  return 30_000;
}

const CODES: Record<string, string> = {
  ...EXCLUSION_NAMES,
  SUPPRESSED: 'Nomor ada di daftar penolakan',
  NO_RECIPIENT: 'Tidak ada nomor tujuan',
  CAMPAIGN_CANCELLED: 'Kampanye dibatalkan sebelum pesan ini dikirim',
  ACCOUNT_MODE: 'Akun milik mode lain',
  LEASE_EXPIRED: 'Pengiriman terputus; hasilnya belum pasti',
  MOCK: 'Ditolak (simulasi)',
  '429': 'Dibatasi penyedia, dicoba lagi',
};

/** A message's last error code in words; an unknown code is shown as it is. */
export const codeText = (code: string | null | undefined) => (code ? (CODES[code] ?? code) : '');
