import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import axe from 'axe-core';
import { MemoryRouter } from 'react-router';
import { beforeEach, expect, test, vi } from 'vitest';
import { App } from '../../app/App';
import { SessionProvider } from '../../app/SessionProvider';
import type { Schemas } from '../../lib/api';
import { backoff, placeholders, zonedToUtc } from './queries';

const { auth } = vi.hoisted(() => ({
  auth: {
    getSession: vi.fn(),
    onAuthStateChange: vi.fn(),
  },
}));
vi.mock('../../lib/supabase', () => ({ auth }));

const ID = '6f1c5f0e-3f55-4c36-9d4c-0d7d6f7f1a01';
const USER = '6f1c5f0e-3f55-4c36-9d4c-0d7d6f7f1a02';
const CAMPAIGN = '6f1c5f0e-3f55-4c36-9d4c-0d7d6f7f1a03';
const ACCOUNT = '6f1c5f0e-3f55-4c36-9d4c-0d7d6f7f1a04';
const VERSION = '6f1c5f0e-3f55-4c36-9d4c-0d7d6f7f1a05';
const GROUP = '6f1c5f0e-3f55-4c36-9d4c-0d7d6f7f1a06';
const page = (...items: object[]) => ({ items, next_cursor: null });
const HASH = 'a'.repeat(64);

const draft: Schemas['Campaign'] = {
  id: CAMPAIGN,
  name: 'Pengingat Desember',
  account_id: ACCOUNT,
  template_version_id: VERSION,
  purpose: 'APPOINTMENT',
  group_ids: [GROUP],
  variable_mapping: { '1': 'full_name' },
  budget_minor: 0,
  currency: 'IDR',
  status: 'DRAFT',
  revision: 2,
  preview_hash: null,
  created_at: '2026-12-23T03:00:00Z',
};

const preview: Schemas['CampaignPreview'] = {
  revision: 2,
  preview_hash: HASH,
  eligible_count: 2,
  excluded_count: 1,
  exclusions: [{ contact_id: GROUP, full_name: 'Dedi Sintetis', reason: 'OPTED_OUT' }],
  sample_messages: ['Halo Siti Sintetis.'],
  quote: {
    quote_id: GROUP,
    currency: 'IDR',
    estimated_minor: 60000,
    rate_version: 'mock-1',
    expires_at: '2026-12-23T04:00:00Z',
    is_mock: true,
  },
  recipient_count: 3,
  duplicate_count: 1,
  exclusion_counts: {
    ARCHIVED: 0,
    INVALID_NUMBER: 0,
    OPTED_OUT: 1,
    NO_CONSENT_FOR_PURPOSE: 0,
    MISSING_VARIABLE: 0,
    FREQUENCY_CAP: 0,
  },
};

let role: Schemas['Workspace']['role'];
let routes: Record<string, (request: Request) => [status: number, body: object]>;
let requests: Request[];

beforeEach(() => {
  role = 'OWNER';
  requests = [];
  routes = {
    'GET /api/v1/me': () => [
      200,
      { user_id: USER, email: 'ani@example.com', display_name: null, messaging_mode: 'MOCK' },
    ],
    'GET /api/v1/workspaces': () => [200, page()],
    'GET /api/v1/me/invitations': () => [200, page()],
    [`GET /api/v1/workspaces/${ID}`]: () => [
      200,
      {
        id: ID,
        name: 'Bersih Jaya',
        category: 'jasa',
        timezone: 'Asia/Jakarta',
        status: 'ACTIVE',
        role,
      },
    ],
    'GET /api/v1/whatsapp/accounts': () => [
      200,
      page({
        id: ACCOUNT,
        label: 'Nomor toko',
        waba_id: 'waba',
        phone_number_id: 'pn',
        status: 'CONNECTED',
        mode: 'MOCK',
      }),
    ],
    'GET /api/v1/templates': () => [
      200,
      page({
        id: GROUP,
        account_id: ACCOUNT,
        name: 'pengingat',
        language: 'id',
        category: 'UTILITY',
        components: [{ type: 'BODY', text: 'Halo {{1}}.' }],
        version_id: VERSION,
        version: 1,
        status: 'APPROVED',
      }),
    ],
  };
  vi.stubGlobal('fetch', (request: Request) => {
    requests.push(request.clone());
    const url = new URL(request.url);
    const route = routes[`${request.method} ${url.pathname}`];
    if (!route) throw new Error(`Unexpected request: ${request.method} ${request.url}`);
    const [status, body] = route(request);
    return Promise.resolve(Response.json(body, { status }));
  });
  const session = { access_token: 'synthetic-token', user: { id: USER } };
  auth.getSession.mockResolvedValue({ data: { session } });
  auth.onAuthStateChange.mockImplementation((listen: (event: string, s: unknown) => void) => {
    queueMicrotask(() => {
      listen('INITIAL_SESSION', session);
    });
    return { data: { subscription: { unsubscribe: vi.fn() } } };
  });
  localStorage.setItem('workspace-id', ID);
});

function open(path: string) {
  return render(
    <QueryClientProvider
      client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}
    >
      <SessionProvider>
        <MemoryRouter initialEntries={[path]}>
          <App />
        </MemoryRouter>
      </SessionProvider>
    </QueryClientProvider>,
  );
}

async function expectAccessible(container: HTMLElement) {
  const { violations } = await axe.run(container, {
    rules: { 'color-contrast': { enabled: false } },
  });
  expect(violations.map((violation) => violation.id)).toEqual([]);
}

const sent = (method: string, path: string) =>
  requests.filter((r) => r.method === method && new URL(r.url).pathname === path);

test('the list labels statuses and filters on the server', async () => {
  routes['GET /api/v1/campaigns'] = (request) => {
    const status = new URL(request.url).searchParams.get('status');
    const all = [
      { ...draft, status: 'RUNNING', revision: 3 },
      { ...draft, id: GROUP, name: 'Kabar pesanan', status: 'COMPLETED_WITH_ERRORS' },
    ];
    return [200, page(...all.filter((c) => !status || c.status === status))];
  };
  const { container } = open('/campaigns');
  expect(await screen.findByRole('link', { name: 'Kampanye' })).toHaveAttribute(
    'aria-current',
    'page',
  );
  expect(await screen.findByText('Sedang diproses')).toBeVisible();
  expect(screen.getByText('Selesai sebagian')).toBeVisible();
  await expectAccessible(container);
  await userEvent.selectOptions(screen.getByLabelText('Status'), 'RUNNING');
  expect(await screen.findByText('Pengingat Desember')).toBeVisible();
  expect(screen.queryByText('Kabar pesanan')).toBeNull();
  expect(sent('GET', '/api/v1/campaigns').at(-1)?.url).toContain('status=RUNNING');
});

test('viewers are told campaigns are not for them, with no campaign request', async () => {
  role = 'VIEWER';
  open('/campaigns');
  expect(await screen.findByText(/Kampanye hanya dapat dilihat/)).toBeVisible();
  expect(sent('GET', '/api/v1/campaigns')).toEqual([]);
});

test('the first step saves a server draft and moves to the recipients', async () => {
  routes['POST /api/v1/campaigns'] = () => [201, { ...draft, revision: 1, group_ids: [] }];
  routes[`GET /api/v1/campaigns/${CAMPAIGN}`] = () => [200, { ...draft, revision: 1 }];
  routes['GET /api/v1/contact-groups'] = () => [200, page({ id: GROUP, name: 'Pelanggan' })];
  const { container } = open('/campaigns/new');
  await userEvent.type(await screen.findByLabelText('Nama kampanye'), 'Pengingat Desember');
  expect(await screen.findByRole('option', { name: 'pengingat (id)' })).toBeInTheDocument();
  await expectAccessible(container);
  await userEvent.click(screen.getByRole('button', { name: 'Simpan dan lanjutkan' }));
  expect(await screen.findByRole('checkbox', { name: 'Pelanggan' })).toBeVisible();
  const [created] = sent('POST', '/api/v1/campaigns');
  expect(created?.headers.get('Idempotency-Key')).toBeTruthy();
  expect(await created?.json()).toMatchObject({
    name: 'Pengingat Desember',
    purpose: 'APPOINTMENT',
    account_id: ACCOUNT,
    template_version_id: VERSION,
  });
});

test('a marketing purpose offers no utility template', async () => {
  open('/campaigns/new');
  await userEvent.selectOptions(await screen.findByLabelText('Tujuan'), 'CONSENTED_MARKETING');
  expect(await screen.findByText(/Belum ada template disetujui/)).toBeVisible();
});

test('the preview names the reasons and the confirm states count and estimate', async () => {
  let stored = { ...draft };
  routes[`GET /api/v1/campaigns/${CAMPAIGN}`] = () => [200, stored];
  routes[`POST /api/v1/campaigns/${CAMPAIGN}/validate`] = () => {
    stored = { ...draft, preview_hash: HASH };
    return [200, preview];
  };
  routes[`GET /api/v1/campaigns/${CAMPAIGN}/render`] = () => [
    200,
    { contact_id: GROUP, body: 'Halo Siti Sintetis.', components: [], missing_variables: [] },
  ];
  routes[`POST /api/v1/campaigns/${CAMPAIGN}/confirm`] = () => {
    stored = { ...draft, preview_hash: HASH, status: 'READY', budget_minor: 60000 };
    return [200, stored];
  };
  const { container } = open(`/campaigns/${CAMPAIGN}/edit/pratinjau`);
  await userEvent.click(await screen.findByRole('button', { name: 'Validasi sekarang' }));
  expect(await screen.findByText('Sudah berhenti berlangganan')).toBeVisible();
  expect(screen.getByText('Tarif simulasi')).toBeVisible();
  expect(screen.getByText('Estimasi biaya; tagihan aktual dapat berbeda.')).toBeVisible();
  expect(
    await screen.findByText('Halo Siti Sintetis.', { selector: 'p.whitespace-pre-wrap' }),
  ).toBeVisible();
  const button = await screen.findByRole('button', { name: /Konfirmasi untuk 2 penerima/ });
  expect(button).toHaveAccessibleName(/Rp\s?600\)/);
  await expectAccessible(container);
  await userEvent.click(button);
  expect(await screen.findByRole('button', { name: 'Kirim sekarang' })).toBeVisible();
  expect(await sent('POST', `/api/v1/campaigns/${CAMPAIGN}/confirm`)[0]?.json()).toMatchObject({
    revision: 2,
    preview_hash: HASH,
    approved_budget_minor: 60000,
  });
});

test('operators validate but leave the confirmation to owner or admin', async () => {
  role = 'OPERATOR';
  routes[`GET /api/v1/campaigns/${CAMPAIGN}`] = () => [200, { ...draft, preview_hash: HASH }];
  routes[`POST /api/v1/campaigns/${CAMPAIGN}/validate`] = () => [200, preview];
  routes[`GET /api/v1/campaigns/${CAMPAIGN}/render`] = () => [
    200,
    { contact_id: GROUP, body: 'Halo.', components: [], missing_variables: [] },
  ];
  open(`/campaigns/${CAMPAIGN}/edit/pratinjau`);
  await userEvent.click(await screen.findByRole('button', { name: 'Validasi sekarang' }));
  expect(await screen.findByText(/Pemilik atau admin perlu mengonfirmasi/)).toBeVisible();
  expect(screen.queryByRole('button', { name: /Konfirmasi untuk/ })).toBeNull();
});

test('a preview the server no longer holds cannot be confirmed (UAT-023)', async () => {
  // Someone changed the draft: the stored hash is gone, the revision moved on.
  routes[`GET /api/v1/campaigns/${CAMPAIGN}`] = () => [200, { ...draft, revision: 3 }];
  routes[`POST /api/v1/campaigns/${CAMPAIGN}/validate`] = () => [200, preview];
  routes[`GET /api/v1/campaigns/${CAMPAIGN}/render`] = () => [
    200,
    { contact_id: GROUP, body: 'Halo.', components: [], missing_variables: [] },
  ];
  open(`/campaigns/${CAMPAIGN}/edit/pratinjau`);
  await userEvent.click(await screen.findByRole('button', { name: 'Validasi sekarang' }));
  expect(await screen.findByText(/Pratinjau ini sudah tidak berlaku/)).toBeVisible();
  expect(screen.getByRole('button', { name: /Konfirmasi untuk/ })).toBeDisabled();
});

test('a preview whose hash the server dropped cannot be confirmed either', async () => {
  // Same revision, but the server cleared the hash: the audience moved after validation.
  routes[`GET /api/v1/campaigns/${CAMPAIGN}`] = () => [200, { ...draft, preview_hash: null }];
  routes[`POST /api/v1/campaigns/${CAMPAIGN}/validate`] = () => [200, preview];
  routes[`GET /api/v1/campaigns/${CAMPAIGN}/render`] = () => [
    200,
    { contact_id: GROUP, body: 'Halo.', components: [], missing_variables: [] },
  ];
  open(`/campaigns/${CAMPAIGN}/edit/pratinjau`);
  await userEvent.click(await screen.findByRole('button', { name: 'Validasi sekarang' }));
  expect(await screen.findByText(/Pratinjau ini sudah tidak berlaku/)).toBeVisible();
  expect(screen.getByRole('button', { name: /Konfirmasi untuk/ })).toBeDisabled();
});

test('monitoring warns about uncertain sends and cancels with the fixed sentence', async () => {
  const running = {
    ...draft,
    status: 'RUNNING' as const,
    revision: 3,
    launched_at: '2026-12-23T03:10:00Z',
    message_counts: { ACCEPTED: 1, UNKNOWN: 1 },
  };
  routes[`GET /api/v1/campaigns/${CAMPAIGN}`] = () => [200, running];
  routes[`GET /api/v1/campaigns/${CAMPAIGN}/results`] = () => [
    200,
    page(
      {
        id: GROUP,
        direction: 'OUTBOUND',
        status: 'UNKNOWN',
        created_at: '2026-12-23T03:10:00Z',
        last_error_code: 'LEASE_EXPIRED',
        contact_id: GROUP,
        contact_name: 'Siti Sintetis',
      },
      {
        id: VERSION,
        direction: 'OUTBOUND',
        status: 'SKIPPED',
        created_at: '2026-12-23T03:10:00Z',
        last_error_code: 'NO_CONSENT_FOR_PURPOSE',
        contact_id: VERSION,
        contact_name: 'Budi Sintetis',
      },
    ),
  ];
  routes[`POST /api/v1/campaigns/${CAMPAIGN}/cancel`] = () => [
    202,
    { ...running, status: 'CANCELLED' },
  ];
  const { container } = open(`/campaigns/${CAMPAIGN}`);
  const table = await screen.findByRole('table');
  expect(within(table).getByText('Siti Sintetis')).toBeVisible();
  expect(within(table).getByText('Belum setuju untuk keperluan ini')).toBeVisible();
  expect(
    screen.getAllByText('Status belum dapat dipastikan. Jangan kirim ulang sebelum diperiksa.')
      .length,
  ).toBeGreaterThan(0);
  expect(screen.getAllByText('Diterima penyedia').length).toBeGreaterThan(0);
  await expectAccessible(container);
  await userEvent.click(screen.getByRole('button', { name: 'Batalkan kampanye' }));
  const dialog = await screen.findByRole('dialog');
  expect(
    within(dialog).getByText(/Pesan yang sudah diterima penyedia tidak dapat ditarik kembali\./),
  ).toBeVisible();
  await userEvent.click(within(dialog).getByRole('button', { name: 'Ya, batalkan' }));
  expect(await screen.findAllByText('Dibatalkan')).not.toHaveLength(0);
  expect(await sent('POST', `/api/v1/campaigns/${CAMPAIGN}/cancel`)[0]?.json()).toEqual({
    revision: 3,
  });
});

test('a paused campaign says why and resumes', async () => {
  const paused = {
    ...draft,
    status: 'PAUSED' as const,
    status_reason: 'BUDGET_EXHAUSTED' as const,
    launched_at: '2026-12-23T03:10:00Z',
    message_counts: { ACCEPTED: 7, PENDING: 13 },
  };
  routes[`GET /api/v1/campaigns/${CAMPAIGN}`] = () => [200, paused];
  routes[`GET /api/v1/campaigns/${CAMPAIGN}/results`] = () => [200, page()];
  routes[`POST /api/v1/campaigns/${CAMPAIGN}/resume`] = () => [
    202,
    { ...paused, status: 'RUNNING', status_reason: null },
  ];
  open(`/campaigns/${CAMPAIGN}`);
  expect(await screen.findByText('Batas penggunaan bulan ini sudah tercapai.')).toBeVisible();
  await userEvent.click(screen.getByRole('button', { name: 'Lanjutkan' }));
  expect(await screen.findByRole('button', { name: 'Jeda' })).toBeVisible();
});

test('the owner sets the monthly limit in Rupiah', async () => {
  routes[`GET /api/v1/workspaces/${ID}`] = () => [
    200,
    {
      id: ID,
      name: 'Bersih Jaya',
      category: 'jasa',
      timezone: 'Asia/Jakarta',
      status: 'ACTIVE',
      role,
    },
  ];
  const usage = {
    currency: 'IDR',
    reserved_minor: 0,
    limit_minor: 0,
    period_start: '2026-11-30T17:00:00Z',
    period_end: '2026-12-31T17:00:00Z',
    frequency_cap: 1,
    quiet_hours: { start: '21:00', end: '08:00' },
    configured: false,
  };
  routes['GET /api/v1/usage/limits'] = () => [200, usage];
  routes['PUT /api/v1/usage/limits'] = () => [
    200,
    { ...usage, limit_minor: 50_000_000, configured: true },
  ];
  open('/settings');
  expect(await screen.findByText(/belum dapat dikirim sampai pemilik/)).toBeVisible();
  await userEvent.type(screen.getByLabelText('Batas bulanan (Rupiah)'), '500000');
  await userEvent.click(screen.getByRole('button', { name: 'Simpan batas' }));
  expect(await screen.findByText(/dipesan dari Rp\s?500\.000\./)).toBeVisible();
  expect(await sent('PUT', '/api/v1/usage/limits')[0]?.json()).toEqual({
    limit_minor: 50_000_000,
    currency: 'IDR',
    frequency_cap: 1,
    quiet_hours: { start: '21:00', end: '08:00' },
  });
});

test('polling starts fast and slows with watching time, not with earlier saves', () => {
  expect([0, 29_999, 30_000, 119_999, 120_000, 599_999, 600_000, 3_600_000].map(backoff)).toEqual([
    2_000, 2_000, 5_000, 5_000, 15_000, 15_000, 30_000, 30_000,
  ]);
});

test('placeholders and workspace time are read the way the server reads them', () => {
  expect(placeholders('{{10}} {{2}} {{nama}} {{2}}')).toEqual(['2', '10', 'nama']);
  // 09:00 in Jakarta (UTC+7) is 02:00 UTC.
  expect(zonedToUtc('2026-12-24T09:00', 'Asia/Jakarta').toISOString()).toBe(
    '2026-12-24T02:00:00.000Z',
  );
});
