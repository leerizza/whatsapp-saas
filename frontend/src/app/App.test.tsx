import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import axe from 'axe-core';
import { MemoryRouter } from 'react-router';
import { beforeEach, expect, test, vi } from 'vitest';
import type { Schemas } from '../lib/api';
import { App } from './App';
import { SessionProvider } from './SessionProvider';

const { auth } = vi.hoisted(() => ({
  auth: {
    session: null as object | null,
    getSession: vi.fn(),
    onAuthStateChange: vi.fn(),
    signInWithPassword: vi.fn(),
    signUp: vi.fn(),
    resetPasswordForEmail: vi.fn(),
  },
}));
vi.mock('../lib/supabase', () => ({ auth }));

const ID = '6f1c5f0e-3f55-4c36-9d4c-0d7d6f7f1a01';
const USER = '6f1c5f0e-3f55-4c36-9d4c-0d7d6f7f1a02';
const workspace: Schemas['Workspace'] = {
  id: ID,
  name: 'Bersih Jaya',
  category: 'jasa kebersihan',
  timezone: 'Asia/Jakarta',
  status: 'ACTIVE',
  role: 'OWNER',
};
const page = (...items: object[]) => ({ items, next_cursor: null });

let routes: Record<string, (request: Request) => [status: number, body: object]>;
let requests: Request[];

beforeEach(() => {
  requests = [];
  routes = {
    'GET /api/v1/me': () => [
      200,
      { user_id: USER, email: 'ani@example.com', display_name: null, messaging_mode: 'MOCK' },
    ],
    'GET /api/v1/workspaces': () => [200, page(workspace)],
    'GET /api/v1/me/invitations': () => [200, page()],
    [`GET /api/v1/workspaces/${ID}`]: () => [200, workspace],
    [`GET /api/v1/workspaces/${ID}/members`]: () => [
      200,
      page(
        { user_id: USER, email: 'ani@example.com', role: 'OWNER', status: 'ACTIVE' },
        { user_id: ID, email: 'budi@example.com', role: 'VIEWER', status: 'ACTIVE' },
      ),
    ],
    [`GET /api/v1/workspaces/${ID}/invitations`]: () => [200, page()],
  };
  vi.stubGlobal('fetch', (request: Request) => {
    requests.push(request.clone());
    const route = routes[`${request.method} ${new URL(request.url).pathname}`];
    if (!route) throw new Error(`Unexpected request: ${request.method} ${request.url}`);
    const [status, body] = route(request);
    return Promise.resolve(Response.json(body, { status }));
  });
  auth.session = null;
  auth.getSession.mockImplementation(() => Promise.resolve({ data: { session: auth.session } }));
  auth.onAuthStateChange.mockImplementation((listen: (event: string, session: unknown) => void) => {
    queueMicrotask(() => {
      listen('INITIAL_SESSION', auth.session);
    });
    return { data: { subscription: { unsubscribe: vi.fn() } } };
  });
});

function open(path: string, signedIn = true) {
  if (signedIn) auth.session = { access_token: 'synthetic-token', user: { id: USER } };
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
  // jsdom has no layout, so colour contrast is checked in the browser tests instead.
  const { violations } = await axe.run(container, {
    rules: { 'color-contrast': { enabled: false } },
  });
  expect(violations.map((violation) => violation.id)).toEqual([]);
}

test('protected pages send signed-out visitors to the login page', async () => {
  const { container } = open('/settings', false);
  expect(await screen.findByRole('heading', { name: 'Masuk' })).toBeVisible();
  expect(requests).toEqual([]);
  await expectAccessible(container);
});

test('a failed login does not reveal the cause', async () => {
  auth.signInWithPassword.mockResolvedValue({ error: { code: 'email_not_confirmed' } });
  open('/login', false);
  await userEvent.type(await screen.findByLabelText('Email'), 'ani@example.com');
  await userEvent.type(screen.getByLabelText('Kata sandi'), 'salah');
  await userEvent.click(screen.getByRole('button', { name: 'Masuk' }));
  expect(await screen.findByText(/salah, atau email belum dikonfirmasi/)).toBeVisible();
});

test('registration gives the same answer for new and existing emails', async () => {
  const answers: (string | null)[] = [];
  for (const error of [null, { code: 'user_already_exists' }]) {
    auth.signUp.mockResolvedValueOnce({ error });
    const view = open('/register', false);
    await userEvent.type(await screen.findByLabelText('Email'), 'ani@example.com');
    await userEvent.type(screen.getByLabelText('Kata sandi baru'), 'kata-sandi-uji');
    await userEvent.click(screen.getByRole('button', { name: 'Daftar' }));
    answers.push((await screen.findByText(/Jika email dapat didaftarkan/)).textContent);
    view.unmount();
  }
  expect(answers[0]).toBe(answers[1]);
});

test('the workspace page shows simulation mode and opens a workspace', async () => {
  const { container } = open('/workspaces');
  expect(
    await screen.findByText('Mode simulasi — tidak ada pesan WhatsApp yang dikirim.'),
  ).toBeVisible();
  const button = await screen.findByRole('button', { name: 'Buka Bersih Jaya' });
  await expectAccessible(container);
  await userEvent.click(button);
  expect(await screen.findByDisplayValue('Bersih Jaya')).toBeVisible();
  expect(requests.every((r) => r.headers.get('Authorization') === 'Bearer synthetic-token')).toBe(
    true,
  );
});

test('an invitation can be accepted', async () => {
  const invitation = { id: ID, workspace_name: 'Toko Budi', role: 'OPERATOR', expires_at: '' };
  routes['GET /api/v1/me/invitations'] = () => [200, page(invitation)];
  routes[`POST /api/v1/me/invitations/${ID}/accept`] = () => {
    routes['GET /api/v1/me/invitations'] = () => [200, page()];
    return [200, workspace];
  };
  open('/workspaces');
  await userEvent.click(await screen.findByRole('button', { name: 'Terima undangan Toko Budi' }));
  await waitFor(() => {
    expect(screen.queryByText('Undangan untuk Anda')).not.toBeInTheDocument();
  });
});

test('repeating a failed invite reuses its idempotency key', async () => {
  localStorage.setItem('workspace-id', ID);
  const failure = { code: 'SERVICE_UNAVAILABLE', message: '', correlation_id: 'ref-1' };
  routes[`POST /api/v1/workspaces/${ID}/members`] = () => [503, failure];
  const { container } = open('/settings');
  const email = await screen.findByLabelText('Email anggota');
  await screen.findByText('budi@example.com');
  await expectAccessible(container);
  const submit = () => userEvent.click(screen.getByRole('button', { name: 'Undang' }));
  await userEvent.type(email, 'citra@example.com');
  await submit();
  expect(await screen.findByText(/ref-1/)).toBeVisible();
  await submit();
  await userEvent.type(email, '.id');
  await submit();
  const sent = () => requests.filter((request) => request.method === 'POST');
  await waitFor(() => {
    expect(sent()).toHaveLength(3);
  });
  const keys = sent().map((request) => request.headers.get('Idempotency-Key'));
  expect(keys[0]).toBe(keys[1]);
  expect(keys[2]).not.toBe(keys[0]);
  expect(sent()[0]?.headers.get('X-Workspace-ID')).toBe(ID);
});

test('revoking a member asks for confirmation first', async () => {
  localStorage.setItem('workspace-id', ID);
  const path = `PATCH /api/v1/workspaces/${ID}/members/${ID}`;
  routes[path] = () => [409, { code: 'LAST_OWNER', message: '', correlation_id: 'ref-2' }];
  open('/settings');
  await userEvent.click(
    await screen.findByRole('button', { name: 'Cabut akses budi@example.com' }),
  );
  expect(requests.some((request) => request.method === 'PATCH')).toBe(false);
  await userEvent.click(screen.getByRole('button', { name: 'Ya, cabut' }));
  expect(await screen.findByText(/setidaknya satu pemilik aktif/)).toBeVisible();
});

test('only owners see workspace management', async () => {
  localStorage.setItem('workspace-id', ID);
  routes[`GET /api/v1/workspaces/${ID}`] = () => [200, { ...workspace, role: 'VIEWER' }];
  open('/settings');
  const card = await screen.findByRole('region', { name: 'Bersih Jaya' });
  expect(within(card).getByText(/Peran Anda: Pengamat/)).toBeVisible();
  expect(screen.queryByText('Anggota')).not.toBeInTheDocument();
  expect(requests.some((request) => request.url.endsWith('/members'))).toBe(false);
});

const ACCOUNT_ID = '6f1c5f0e-3f55-4c36-9d4c-0d7d6f7f1a03';
const account: Schemas['Account'] = {
  id: ACCOUNT_ID,
  label: 'Nomor toko',
  waba_id: 'waba-uji',
  phone_number_id: 'pn-uji-1',
  mode: 'MOCK',
  status: 'PENDING',
  webhook_status: 'UNKNOWN',
  last_verified_at: null,
};

function withAccounts(...items: Schemas['Account'][]) {
  localStorage.setItem('workspace-id', ID);
  routes['GET /api/v1/whatsapp/accounts'] = () => [200, page(...items)];
}

test('the owner connects an account without any credential field', async () => {
  withAccounts();
  routes['POST /api/v1/whatsapp/accounts'] = () => [201, account];
  const { container } = open('/integrations');
  expect(await screen.findByText('Belum ada akun yang terhubung.', { exact: false })).toBeVisible();
  await expectAccessible(container);
  expect(screen.queryByLabelText(/token/i)).not.toBeInTheDocument();
  await userEvent.type(screen.getByLabelText('Nama akun'), 'Nomor toko');
  await userEvent.type(screen.getByLabelText('WABA ID'), 'waba-uji');
  await userEvent.type(screen.getByLabelText('Phone number ID'), 'pn-uji-1');
  await userEvent.click(screen.getByRole('button', { name: 'Hubungkan' }));
  expect(await screen.findByText(/Akun terhubung/)).toBeVisible();
  const post = requests.find((request) => request.method === 'POST');
  expect(post?.headers.get('X-Workspace-ID')).toBe(ID);
  expect(post?.headers.get('Idempotency-Key')).toBeTruthy();
  expect(await post?.json()).toEqual({
    label: 'Nomor toko',
    waba_id: 'waba-uji',
    phone_number_id: 'pn-uji-1',
  });
});

test('validation is queued and the new status appears', async () => {
  withAccounts(account);
  routes[`POST /api/v1/whatsapp/accounts/${ACCOUNT_ID}/validate`] = () => {
    routes['GET /api/v1/whatsapp/accounts'] = () => [
      200,
      page({ ...account, status: 'RESTRICTED', last_verified_at: '2026-12-15T05:00:00Z' }),
    ];
    return [202, { id: ID, status: 'QUEUED' }];
  };
  open('/integrations');
  expect(await screen.findByText('Menunggu validasi')).toBeVisible();
  await userEvent.click(screen.getByRole('button', { name: 'Validasi Nomor toko' }));
  expect(await screen.findByText('Dibatasi')).toBeVisible();
  expect(screen.getByRole('alert')).toHaveTextContent('Semua pengiriman dari nomor ini dihentikan');
  expect(screen.getByText(/15 Des 2026/)).toBeVisible(); // 12:00 WIB, the workspace timezone
  expect(screen.queryByText(/Validasi dijadwalkan/)).not.toBeInTheDocument();
});

test('disconnecting asks for confirmation first', async () => {
  withAccounts({ ...account, status: 'CONNECTED' });
  const path = `POST /api/v1/whatsapp/accounts/${ACCOUNT_ID}/disconnect`;
  routes[path] = () => [202, { id: ACCOUNT_ID, status: 'DISCONNECTED' }];
  open('/integrations');
  await userEvent.click(await screen.findByRole('button', { name: 'Putuskan Nomor toko' }));
  expect(requests.some((request) => request.method === 'POST')).toBe(false);
  await userEvent.click(screen.getByRole('button', { name: 'Ya, putuskan' }));
  expect(await screen.findByText('Akun diputus.')).toBeVisible();
});

test('operators read accounts but cannot change them; viewers see none', async () => {
  withAccounts({ ...account, status: 'CONNECTED' });
  routes[`GET /api/v1/workspaces/${ID}`] = () => [200, { ...workspace, role: 'OPERATOR' }];
  const view = open('/integrations');
  expect(await screen.findByText('Terhubung')).toBeVisible();
  expect(screen.queryByRole('button', { name: /Validasi|Putuskan|Hubungkan/ })).toBeNull();
  view.unmount();

  requests = [];
  routes[`GET /api/v1/workspaces/${ID}`] = () => [200, { ...workspace, role: 'VIEWER' }];
  open('/integrations');
  expect(await screen.findByText(/Peran Anda: Pengamat/)).toBeVisible();
  expect(requests.some((request) => request.url.includes('/whatsapp/'))).toBe(false);
});
