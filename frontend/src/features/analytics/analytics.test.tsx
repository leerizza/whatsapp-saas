import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import axe from 'axe-core';
import { MemoryRouter } from 'react-router';
import { beforeEach, expect, test, vi } from 'vitest';
import { App } from '../../app/App';
import { SessionProvider } from '../../app/SessionProvider';
import type { Schemas } from '../../lib/api';
import { monthPeriod, percent, rateText, recentMonths } from './queries';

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
const page = (...items: object[]) => ({ items, next_cursor: null });

const mixed: Schemas['Metrics'] = {
  as_of: '2026-12-23T08:00:00Z',
  period_start: '2026-11-30T17:00:00Z',
  period_end: '2026-12-31T17:00:00Z',
  contacts: 12,
  eligible: 9,
  active_campaigns: 1,
  queued: 0,
  accepted: 3,
  sent: 2,
  delivered: 2,
  read: 1,
  failed: 1,
  skipped: 0,
  unknown: 1,
  attempted: 5,
  delivered_recipients: 2,
  unique_replies: 1,
  delivery_rate: 2 / 3,
  read_rate: 0.5,
  reply_rate: 0.5,
  failure_rate: 0.2,
  estimated_minor: 120_000,
  actual_minor: null,
  currency: 'IDR',
  attribution_rule: 'REPLY_WITHIN_24H_OF_DELIVERY',
};

const nothing: Schemas['Metrics'] = {
  ...mixed,
  active_campaigns: 0,
  accepted: 0,
  sent: 0,
  delivered: 0,
  read: 0,
  failed: 0,
  unknown: 0,
  attempted: 0,
  delivered_recipients: 0,
  unique_replies: 0,
  delivery_rate: null,
  read_rate: null,
  reply_rate: null,
  failure_rate: null,
  estimated_minor: 0,
};

const usage: Schemas['Usage'] = {
  currency: 'IDR',
  reserved_minor: 120_000,
  limit_minor: 50_000_000,
  period_start: '2026-11-30T17:00:00Z',
  period_end: '2026-12-31T17:00:00Z',
  frequency_cap: 1,
  quiet_hours: { start: '21:00', end: '08:00' },
  configured: true,
};

let role: Schemas['Workspace']['role'];
let routes: Record<string, (request: Request) => [status: number, body: object]>;
let requests: Request[];

beforeEach(() => {
  role = 'VIEWER';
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
    'GET /api/v1/analytics/overview': () => [200, mixed],
    'GET /api/v1/analytics/campaigns': () => [200, mixed],
    'GET /api/v1/analytics/usage': () => [200, usage],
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

const sent = (path: string) =>
  requests.filter((r) => r.method === 'GET' && new URL(r.url).pathname === path);

test('a viewer reads the overview: every rate names its denominator', async () => {
  const { container } = open('/overview');
  expect(await screen.findByRole('link', { name: 'Ringkasan' })).toHaveAttribute(
    'aria-current',
    'page',
  );
  expect(await screen.findByText('66,7% · 2 dari 3 diterima penyedia')).toBeVisible();
  expect(screen.getByText('50% · 1 dari 2 yang sampai')).toBeVisible();
  expect(screen.getByText('50% · 1 dari 2 penerima yang pesannya sampai')).toBeVisible();
  expect(screen.getByText('20% dari 5 yang dicoba dikirim')).toBeVisible();
  // Accepted is not delivered, and an uncertain send carries the fixed warning.
  expect(
    screen.getByText('Status belum dapat dipastikan. Jangan kirim ulang sebelum diperiksa.'),
  ).toBeVisible();
  expect(screen.getByText('Belum dilaporkan penyedia')).toBeVisible();
  expect(screen.getAllByText(/Estimasi biaya; tagihan aktual dapat berbeda\./).length).toBe(2);
  expect(screen.getByText(/dipesan dari Rp\s?500\.000\./)).toBeVisible();
  await expectAccessible(container);
  const [first] = sent('/api/v1/analytics/overview');
  const query = new URL(first?.url ?? '').searchParams;
  // The workspace's month in Jakarta, as UTC instants.
  expect(query.get('period_start')).toMatch(/T17:00:00\.000Z$/);
  expect(query.get('period_end')).toMatch(/T17:00:00\.000Z$/);
});

test('an empty period shows no rate at all, never 0%', async () => {
  routes['GET /api/v1/analytics/overview'] = () => [200, nothing];
  open('/overview');
  expect(await screen.findByText(/Belum ada pesan kampanye pada periode ini/)).toBeVisible();
  expect(screen.queryByText(/0%/)).toBeNull();
  expect(screen.queryByText('Tingkat sampai')).toBeNull();
});

test('choosing an earlier month asks for that month', async () => {
  open('/overview');
  const picker = await screen.findByLabelText('Periode');
  const options = within(picker).getAllByRole('option');
  expect(options).toHaveLength(12);
  await userEvent.selectOptions(picker, options[1] ?? '');
  await screen.findByText('66,7% · 2 dari 3 diterima penyedia');
  const last = sent('/api/v1/analytics/overview').at(-1);
  const first = sent('/api/v1/analytics/overview')[0];
  expect(last?.url).not.toBe(first?.url);
});

test('viewers see Analitik for all campaigns and never ask for the campaign list', async () => {
  const { container } = open('/analytics');
  expect(await screen.findByText(/Anda melihat angka gabungan semua kampanye/)).toBeVisible();
  expect(screen.queryByLabelText('Kampanye')).toBeNull();
  expect(sent('/api/v1/campaigns')).toEqual([]);
  await expectAccessible(container);
});

test('an operator narrows Analitik to one campaign through the link from monitoring', async () => {
  role = 'OPERATOR';
  routes['GET /api/v1/campaigns'] = () => [
    200,
    page({ id: CAMPAIGN, name: 'Pengingat Desember', status: 'COMPLETED', revision: 3 }),
  ];
  open(`/analytics?campaign=${CAMPAIGN}`);
  const picker = await screen.findByLabelText('Kampanye');
  await screen.findByRole('option', { name: 'Pengingat Desember' });
  expect(picker).toHaveValue(CAMPAIGN);
  const asked = sent('/api/v1/analytics/campaigns').at(-1);
  expect(new URL(asked?.url ?? '').searchParams.get('campaign_id')).toBe(CAMPAIGN);
  await userEvent.selectOptions(picker, '');
  await screen.findByText('66,7% · 2 dari 3 diterima penyedia');
  const all = sent('/api/v1/analytics/campaigns').at(-1);
  expect(new URL(all?.url ?? '').searchParams.get('campaign_id')).toBeNull();
});

test('rates, months and periods are written the way the page promises', () => {
  expect(percent(2 / 3)).toBe('66,7%');
  expect(percent(0.5)).toBe('50%');
  expect(rateText(null, 0, 0, 'diterima')).toBe('Belum ada data (0 diterima)');
  expect(rateText(0, 0, 4, 'diterima')).toBe('0% · 0 dari 4 diterima');
  expect(recentMonths(new Date('2026-01-15T00:00:00Z'), 'Asia/Jakarta').slice(0, 2)).toEqual([
    ['2026-01', 'Januari 2026'],
    ['2025-12', 'Desember 2025'],
  ]);
  expect(monthPeriod('2026-12', 'Asia/Jakarta')).toEqual({
    start: '2026-11-30T17:00:00.000Z',
    end: '2026-12-31T17:00:00.000Z',
  });
});
