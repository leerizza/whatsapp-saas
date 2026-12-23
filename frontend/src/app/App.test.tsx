import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import axe from 'axe-core';
import { MemoryRouter } from 'react-router';
import { beforeEach, expect, test, vi } from 'vitest';
import type { Schemas } from '../lib/api';
import { guessMapping } from '../features/contacts/ImportPage';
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
    signOut: vi.fn(),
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
  const { container } = open('/settings/members');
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
  open('/settings/members');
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

test('members live on their own page, which explains every role', async () => {
  localStorage.setItem('workspace-id', ID);
  const { container } = open('/settings/members');
  expect(await screen.findByRole('heading', { name: 'Pengguna dan Hak Akses' })).toBeVisible();
  expect(await screen.findByText('budi@example.com')).toBeVisible();
  expect(screen.getByLabelText('Email anggota')).toBeVisible();
  const roles = screen.getByRole('table', { name: 'Apa yang dapat dilakukan tiap peran' });
  expect(within(roles).getAllByRole('row')).toHaveLength(5);
  await expectAccessible(container);
  // The settings page keeps only the workspace profile.
  const nav = screen.getByRole('navigation', { name: 'Menu utama' });
  await userEvent.click(within(nav).getByRole('link', { name: 'Pengaturan' }));
  expect(await screen.findByDisplayValue('Bersih Jaya')).toBeVisible();
  expect(screen.queryByLabelText('Email anggota')).not.toBeInTheDocument();
});

test('a non-owner sees the roles but not the members', async () => {
  localStorage.setItem('workspace-id', ID);
  routes[`GET /api/v1/workspaces/${ID}`] = () => [200, { ...workspace, role: 'ADMIN' }];
  open('/settings/members');
  expect(await screen.findByText(/Hanya pemilik yang dapat mengelola pengguna/)).toBeVisible();
  expect(screen.getByRole('table', { name: 'Apa yang dapat dilakukan tiap peran' })).toBeVisible();
  expect(screen.queryByLabelText('Email anggota')).not.toBeInTheDocument();
  expect(requests.some((request) => request.url.includes('/members'))).toBe(false);
});

test('the header switches workspace and keeps the page', async () => {
  const OTHER = '6f1c5f0e-3f55-4c36-9d4c-0d7d6f7f1a09';
  const other = { ...workspace, id: OTHER, name: 'Toko Dua', role: 'ADMIN' as const };
  localStorage.setItem('workspace-id', ID);
  routes['GET /api/v1/workspaces'] = () => [200, page(workspace, other)];
  routes[`GET /api/v1/workspaces/${OTHER}`] = () => [200, other];
  const { container } = open('/settings');
  expect(await screen.findByDisplayValue('Bersih Jaya')).toBeVisible();
  const switcher = await screen.findByRole('button', { name: 'Workspace: Bersih Jaya' });
  await expectAccessible(container);

  await userEvent.click(switcher);
  const choice = await screen.findByRole('menuitemradio', { name: /Toko Dua/ });
  expect(screen.getByRole('menuitemradio', { name: /Bersih Jaya/ })).toBeChecked();
  await userEvent.click(choice);

  expect(await screen.findByRole('button', { name: 'Workspace: Toko Dua' })).toBeVisible();
  // Toko Dua is not owned, so its settings page shows the role notice instead of the form.
  expect(await screen.findByRole('region', { name: 'Toko Dua' })).toBeVisible();
  expect(screen.queryByDisplayValue('Bersih Jaya')).not.toBeInTheDocument();
  expect(localStorage.getItem('workspace-id')).toBe(OTHER);
  // The page asked for the new workspace with its own header; the API decides access.
  const asked = requests.filter((r) => r.url.endsWith(`/workspaces/${OTHER}`));
  expect(asked.map((r) => r.headers.get('X-Workspace-ID'))).toContain(OTHER);
});

test('theme and sign-out live in the account menu', async () => {
  localStorage.setItem('workspace-id', ID);
  open('/settings');
  await userEvent.click(await screen.findByRole('button', { name: 'Menu akun' }));
  expect(within(await screen.findByRole('menu')).getByText('ani@example.com')).toBeVisible();
  await userEvent.click(screen.getByRole('menuitem', { name: 'Mode gelap' }));
  expect(document.documentElement).toHaveClass('dark');
  expect(localStorage.getItem('theme')).toBe('dark');

  auth.signOut.mockResolvedValue({ error: null });
  await userEvent.click(screen.getByRole('button', { name: 'Menu akun' }));
  await userEvent.click(await screen.findByRole('menuitem', { name: 'Keluar' }));
  expect(auth.signOut).toHaveBeenCalledWith({ scope: 'local' });
  document.documentElement.classList.remove('dark');
});

test('the navigation lists only pages that exist, in two groups', async () => {
  localStorage.setItem('workspace-id', ID);
  open('/settings');
  const nav = await screen.findByRole('navigation', { name: 'Menu utama' });
  expect(within(nav).getByRole('list', { name: 'Workspace' })).toBeVisible();
  expect(
    within(nav)
      .getAllByRole('link')
      .map((link) => link.textContent),
  ).toEqual([
    'Ringkasan',
    'Kontak',
    'Template Pesan',
    'Kampanye',
    'Analitik',
    'Integrasi',
    'Pengguna dan Hak Akses',
    'Pengaturan',
  ]);
  expect(within(nav).getByRole('link', { name: 'Pengaturan' })).toHaveAttribute(
    'aria-current',
    'page',
  );
  // On the child page only the child is current.
  await userEvent.click(within(nav).getByRole('link', { name: 'Pengguna dan Hak Akses' }));
  await waitFor(() => {
    expect(within(nav).getByRole('link', { name: 'Pengguna dan Hak Akses' })).toHaveAttribute(
      'aria-current',
      'page',
    );
  });
  expect(within(nav).getByRole('link', { name: 'Pengaturan' })).not.toHaveAttribute('aria-current');
});

/** Row actions other than the main one sit behind the row's "…" menu (roadmap 2b.4). */
async function rowAction(item: string) {
  await userEvent.click(await screen.findByRole('button', { name: /^Tindakan lain untuk/ }));
  await userEvent.click(await screen.findByRole('menuitem', { name: item }));
}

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

// Contacts and templates (Sprint 2) ----------------------------------------------

const CONTACT_ID = '6f1c5f0e-3f55-4c36-9d4c-0d7d6f7f1a10';
const GROUP_ID = '6f1c5f0e-3f55-4c36-9d4c-0d7d6f7f1a11';
const TEMPLATE_ID = '6f1c5f0e-3f55-4c36-9d4c-0d7d6f7f1a12';

const contact: Schemas['Contact'] = {
  id: CONTACT_ID,
  full_name: 'Siti Sintetis',
  phone_number: '+6281200000001',
  external_reference: null,
  email: null,
  status: 'ACTIVE',
  custom_attributes: {},
  tags: ['langganan'],
  consent_status: 'UNKNOWN',
  updated_at: '2026-12-15T05:00:00Z',
};

const template: Schemas['Template'] = {
  id: TEMPLATE_ID,
  account_id: ACCOUNT_ID,
  name: 'pengingat_janji',
  language: 'id',
  category: 'UTILITY',
  components: [{ type: 'BODY', text: 'Halo, janji Anda besok.' }],
  version_id: GROUP_ID,
  version: 1,
  status: 'DRAFT',
};

function withContacts(...items: Schemas['Contact'][]) {
  localStorage.setItem('workspace-id', ID);
  routes['GET /api/v1/contacts'] = () => [200, page(...items)];
  routes['GET /api/v1/contact-groups'] = () => [200, page()];
}

function withTemplates(...items: Schemas['Template'][]) {
  localStorage.setItem('workspace-id', ID);
  routes['GET /api/v1/templates'] = () => [200, page(...items)];
  routes['GET /api/v1/whatsapp/accounts'] = () => [200, page({ ...account, status: 'CONNECTED' })];
}

/** The newest matching request, so a filter change is read rather than the first load. */
function queryOf(method: string, path: string) {
  const found = requests.findLast(
    (request) => request.method === method && new URL(request.url).pathname === path,
  );
  return found ? new URL(found.url).searchParams : null;
}

test('the contact list shows consent in words and filters by it', async () => {
  withContacts(contact);
  const { container } = open('/contacts');
  expect(await screen.findByText('Belum ada persetujuan')).toBeVisible();
  expect(screen.getByText(/Menambahkan kontak tidak berarti pelanggan setuju/)).toBeVisible();
  await expectAccessible(container);

  await userEvent.selectOptions(screen.getByLabelText('Persetujuan'), 'GRANTED');
  await waitFor(() => {
    expect(queryOf('GET', '/api/v1/contacts')?.get('consent')).toBe('GRANTED');
  });
});

test('creating a contact carries an idempotency key', async () => {
  withContacts();
  routes['POST /api/v1/contacts'] = () => [201, contact];
  open('/contacts');
  await userEvent.click(await screen.findByRole('button', { name: 'Tambah kontak' }));
  await userEvent.type(screen.getByLabelText('Nama lengkap'), 'Siti Sintetis');
  await userEvent.type(screen.getByLabelText('Nomor WhatsApp'), '+6281200000001');
  await userEvent.click(screen.getByRole('button', { name: 'Simpan' }));
  await waitFor(() => {
    const sent = requests.find((request) => request.method === 'POST');
    expect(sent?.headers.get('Idempotency-Key')).toBeTruthy();
  });
});

test('editing a contact sends back the revision it read', async () => {
  withContacts(contact);
  const newer = { ...contact, tags: ['langganan', 'vip'] };
  routes[`GET /api/v1/contacts/${CONTACT_ID}`] = () => [200, newer];
  routes[`PATCH /api/v1/contacts/${CONTACT_ID}`] = () => [200, contact];
  // The ETag travels in a header, so the stubbed response sets one.
  const original = globalThis.fetch;
  vi.stubGlobal('fetch', async (request: Request) => {
    const response = await original(request);
    if (new URL(request.url).pathname === `/api/v1/contacts/${CONTACT_ID}`) {
      return new Response(await response.clone().text(), {
        status: response.status,
        headers: { 'Content-Type': 'application/json', ETag: '"revisi-1"' },
      });
    }
    return response;
  });

  open('/contacts');
  await rowAction('Ubah');
  // The list is older than the contact: the form shows what belongs to the revision.
  expect(await screen.findByLabelText('Label')).toHaveValue('langganan, vip');
  await userEvent.clear(screen.getByLabelText('Nama lengkap'));
  await userEvent.type(screen.getByLabelText('Nama lengkap'), 'Siti Baru');
  await userEvent.click(screen.getByRole('button', { name: 'Simpan' }));
  await waitFor(() => {
    const sent = requests.find((request) => request.method === 'PATCH');
    expect(sent?.headers.get('If-Match')).toBe('"revisi-1"');
  });
  // A dialog opened from the row menu hands focus back to that menu's button when it closes.
  await waitFor(() => {
    expect(screen.getByRole('button', { name: /^Tindakan lain untuk/ })).toHaveFocus();
  });
});

test('an operator records an opt-out but sees no grant form or history', async () => {
  withContacts(contact);
  routes[`GET /api/v1/workspaces/${ID}`] = () => [200, { ...workspace, role: 'OPERATOR' }];
  routes[`POST /api/v1/contacts/${CONTACT_ID}/opt-out`] = () => [
    201,
    { id: ID, status: 'REVOKED' },
  ];
  open('/contacts');
  await userEvent.click(await screen.findByRole('button', { name: 'Persetujuan' }));
  expect(screen.queryByRole('button', { name: 'Catat persetujuan' })).toBeNull();
  expect(
    screen.getByText(/Riwayat persetujuan hanya dapat dibaca pemilik dan admin/),
  ).toBeVisible();
  expect(requests.some((request) => request.url.includes('/consent'))).toBe(false);

  await userEvent.type(screen.getByLabelText('Sumber'), 'telepon');
  await userEvent.click(screen.getByRole('button', { name: 'Catat penolakan' }));
  await waitFor(() => {
    expect(requests.some((request) => request.url.includes('/opt-out'))).toBe(true);
  });
});

test('viewers are told their role and no contact is requested', async () => {
  withContacts(contact);
  routes[`GET /api/v1/workspaces/${ID}`] = () => [200, { ...workspace, role: 'VIEWER' }];
  open('/contacts');
  expect(await screen.findByText(/Peran Anda: Pengamat/)).toBeVisible();
  expect(requests.some((request) => request.url.includes('/api/v1/contacts'))).toBe(false);
});

test('a draft template can be sent for review and says what that means', async () => {
  withTemplates(template);
  routes[`POST /api/v1/templates/${TEMPLATE_ID}/submit`] = () => [
    202,
    { id: ID, status: 'QUEUED' },
  ];
  const { container } = open('/templates');
  expect(await screen.findByText('Draf')).toBeVisible();
  await expectAccessible(container);

  await userEvent.click(screen.getByRole('button', { name: 'Kirim ke penyedia' }));
  expect(
    screen.getByText(/Persetujuan adalah keputusan penyedia, bukan hasil langsung/),
  ).toBeVisible();
  await userEvent.click(screen.getByRole('button', { name: 'Kirim' }));
  await waitFor(() => {
    const sent = requests.find((request) => request.url.includes('/submit'));
    expect(sent?.headers.get('Idempotency-Key')).toBeTruthy();
  });
});

test('an approved template cannot be sent again and shows its wording', async () => {
  withTemplates({ ...template, status: 'APPROVED', version: 2 });
  open('/templates');
  expect(await screen.findByText('Disetujui')).toBeVisible();
  expect(screen.queryByRole('button', { name: 'Kirim ke penyedia' })).toBeNull();
  await userEvent.click(screen.getByRole('button', { name: 'Lihat' }));
  expect(screen.getByText('Halo, janji Anda besok.')).toBeVisible();
});

test('syncing templates names the account and operators cannot start it', async () => {
  withTemplates(template);
  routes['POST /api/v1/templates/sync'] = () => [202, { id: ID, status: 'QUEUED' }];
  const view = open('/templates');
  await userEvent.click(await screen.findByRole('button', { name: 'Selaraskan' }));
  await waitFor(() => {
    expect(requests.some((request) => request.url.endsWith('/templates/sync'))).toBe(true);
  });
  view.unmount();

  requests = [];
  routes[`GET /api/v1/workspaces/${ID}`] = () => [200, { ...workspace, role: 'OPERATOR' }];
  open('/templates');
  expect(await screen.findByText('Draf')).toBeVisible();
  expect(
    screen.queryByRole('button', { name: /Selaraskan|Buat template|Kirim ke penyedia/ }),
  ).toBeNull();
});

const failure = (code: string) => ({ code, message: 'x', correlation_id: ID, details: {} });

test('a refused form says why instead of blaming the connection', async () => {
  withContacts();
  routes['POST /api/v1/contacts'] = () => [409, failure('CONTACT_EXISTS')];
  open('/contacts');
  await userEvent.click(await screen.findByRole('button', { name: 'Tambah kontak' }));
  await userEvent.type(screen.getByLabelText('Nama lengkap'), 'Siti Sintetis');
  await userEvent.type(screen.getByLabelText('Nomor WhatsApp'), '+6281200000001');
  await userEvent.click(screen.getByRole('button', { name: 'Simpan' }));
  expect(await screen.findByText(/sudah dipakai kontak lain/)).toBeVisible();
});

test('editing the wording keeps the other parts of a template', async () => {
  const header = { type: 'HEADER', format: 'TEXT', text: 'Toko' };
  const buttons = { type: 'BUTTONS', buttons: [{ type: 'QUICK_REPLY', text: 'Ya' }] };
  const body = { type: 'BODY', text: 'Halo {{1}}', example: { body_text: [['Siti']] } };
  withTemplates({ ...template, status: 'APPROVED', components: [header, body, buttons] });
  let sent: Promise<unknown> | undefined;
  routes[`PATCH /api/v1/templates/${TEMPLATE_ID}`] = (request) => {
    sent = request.json();
    return [200, template];
  };
  open('/templates');
  await rowAction('Ubah');
  expect(screen.getByText(/Header, footer dan tombol yang sudah ada/)).toBeVisible();
  await userEvent.type(screen.getByLabelText('Isi pesan'), ' baru');
  await userEvent.click(screen.getByRole('button', { name: 'Simpan draf' }));
  await waitFor(() => {
    expect(sent).toBeDefined();
  });
  expect(await sent).toMatchObject({
    components: [header, { ...body, text: 'Halo {{1}} baru' }, buttons],
  });
});

test('a submitted version is locked until the answer arrives', async () => {
  withTemplates(template);
  routes[`POST /api/v1/templates/${TEMPLATE_ID}/submit`] = () => [
    202,
    { id: ID, status: 'QUEUED' },
  ];
  open('/templates');
  await userEvent.click(await screen.findByRole('button', { name: 'Kirim ke penyedia' }));
  await userEvent.click(screen.getByRole('button', { name: 'Kirim' }));
  expect(await screen.findByText('Sedang diajukan…')).toBeVisible();
  expect(screen.queryByRole('button', { name: 'Kirim ke penyedia' })).toBeNull();
  await userEvent.click(screen.getByRole('button', { name: /^Tindakan lain untuk/ }));
  expect(await screen.findByRole('menuitem', { name: 'Arsipkan' })).toBeVisible();
  expect(screen.queryByRole('menuitem', { name: 'Ubah' })).toBeNull();
  await userEvent.keyboard('{Escape}');

  // The list is read again without a reload.
  routes['GET /api/v1/templates'] = () => [200, page({ ...template, status: 'PENDING' })];
  expect(await screen.findByText('Ditinjau penyedia', {}, { timeout: 4000 })).toBeVisible();
});

test('an unknown outcome tells the user to sync, also on a restricted account', async () => {
  withTemplates(template);
  routes['GET /api/v1/whatsapp/accounts'] = () => [200, page({ ...account, status: 'RESTRICTED' })];
  routes[`POST /api/v1/templates/${TEMPLATE_ID}/submit`] = () => [
    409,
    failure('SUBMISSION_UNKNOWN'),
  ];
  open('/templates');
  expect(await screen.findByRole('button', { name: 'Selaraskan' })).toBeEnabled();
  await userEvent.click(await screen.findByRole('button', { name: 'Kirim ke penyedia' }));
  await userEvent.click(screen.getByRole('button', { name: 'Kirim' }));
  expect(await screen.findByText(/Selaraskan template dahulu/)).toBeVisible();
});

// Contact import (2b.6) -------------------------------------------------------------------

const JOB = '6f1c5f0e-3f55-4c36-9d4c-0d7d6f7f1a09';
const importJob = (changes: Partial<Schemas['ImportJob']> = {}): Schemas['ImportJob'] => ({
  id: JOB,
  state: 'UPLOADED',
  preview_version: null,
  counts: {},
  errors: [],
  created_at: '2026-12-23T03:00:00Z',
  committed_at: null,
  worksheets: [{ name: null, columns: ['Nama Pelanggan', 'No HP', 'Kategori'] }],
  ...changes,
});

function withImport(job: Schemas['ImportJob']) {
  localStorage.setItem('workspace-id', ID);
  routes[`GET /api/v1/contacts/import/${JOB}`] = () => [200, job];
}

test('guessMapping matches common header names and leaves the rest unused', () => {
  expect(guessMapping(['Nama Pelanggan', 'No. HP', 'E-mail', 'Catatan'])).toEqual({
    full_name: 'Nama Pelanggan',
    phone_number: 'No. HP',
    email: 'E-mail',
  });
  expect(guessMapping(['Kolom A'])).toEqual({});
});

test('the import starts with an upload and says that importing records no consent', async () => {
  localStorage.setItem('workspace-id', ID);
  routes['POST /api/v1/contacts/import'] = () => [201, importJob({ worksheets: null })];
  routes[`GET /api/v1/contacts/import/${JOB}`] = () => [200, importJob()];
  const { container } = open('/contacts/import');
  const upload = await screen.findByRole('button', { name: 'Unggah' });
  expect(screen.getByText(/Impor tidak mencatat persetujuan/)).toBeVisible();
  expect(upload).toBeDisabled();
  await expectAccessible(container);

  const file = new File(['Nama Pelanggan,No HP\nOrang Sintetis,+628120000001'], 'kontak.csv', {
    type: 'text/csv',
  });
  await userEvent.upload(screen.getByLabelText('Berkas kontak'), file);
  await userEvent.click(upload);
  const sent = requests.find((request) => request.method === 'POST');
  expect(sent?.headers.get('Idempotency-Key')).toBeTruthy();
  expect(sent?.headers.get('Content-Type')).toMatch(/^multipart\/form-data/);
  // The page moves on to the mapping once the worker has read the columns.
  expect(await screen.findByLabelText('Nama lengkap (wajib)')).toHaveValue('Nama Pelanggan');
});

test('a file over 10 MB is refused before it is sent', async () => {
  localStorage.setItem('workspace-id', ID);
  open('/contacts/import');
  const big = new File([new Uint8Array(10 * 1024 * 1024 + 1)], 'besar.csv', { type: 'text/csv' });
  await userEvent.upload(await screen.findByLabelText('Berkas kontak'), big);
  expect(screen.getByText(/lebih besar dari 10 MB/)).toBeVisible();
  expect(screen.getByRole('button', { name: 'Unggah' })).toBeDisabled();
});

test('the mapping guesses columns, offers worksheets and sends the chosen region', async () => {
  withImport(
    importJob({
      worksheets: [
        { name: 'Pelanggan', columns: ['Nama', 'Telepon'] },
        { name: 'Kosong', columns: [] },
        { name: 'Cabang', columns: ['Nama Lengkap', 'HP', 'Label'] },
      ],
    }),
  );
  let body: unknown;
  routes[`POST /api/v1/contacts/import/${JOB}/preview`] = (request) => {
    void request.json().then((value: unknown) => (body = value));
    return [202, importJob({ state: 'PROCESSING' })];
  };
  const { container } = open(`/contacts/import?job=${JOB}`);
  const sheet = await screen.findByLabelText('Worksheet');
  // A worksheet without a header is not offered.
  expect(within(sheet).queryByText('Kosong')).toBeNull();
  expect(screen.getByLabelText('Nomor WhatsApp (wajib)')).toHaveValue('Telepon');
  await expectAccessible(container);

  await userEvent.selectOptions(sheet, 'Cabang');
  expect(screen.getByLabelText('Nama lengkap (wajib)')).toHaveValue('Nama Lengkap');
  expect(screen.getByLabelText('Label')).toHaveValue('Label');
  await userEvent.selectOptions(screen.getByLabelText('Kode negara bawaan'), 'MY');
  await userEvent.click(screen.getByRole('button', { name: 'Lihat pratinjau' }));
  await waitFor(() => {
    expect(body).toEqual({
      worksheet: 'Cabang',
      mapping: { full_name: 'Nama Lengkap', phone_number: 'HP', tags: 'Label' },
      default_region: 'MY',
    });
  });
});

test('a required field without a column is named and nothing is sent', async () => {
  withImport(importJob({ worksheets: [{ name: null, columns: ['Kolom A', 'Kolom B'] }] }));
  open(`/contacts/import?job=${JOB}`);
  await userEvent.click(await screen.findByRole('button', { name: 'Lihat pratinjau' }));
  expect(screen.getAllByText('Pilih kolomnya.')).toHaveLength(2);
  expect(requests.some((request) => request.method === 'POST')).toBe(false);
});

test('a refused mapping explains the unknown column', async () => {
  withImport(importJob());
  routes[`POST /api/v1/contacts/import/${JOB}/preview`] = () => [
    422,
    {
      code: 'UNKNOWN_COLUMN',
      message: 'These fields name a column the file does not have.',
      correlation_id: 'c-1',
    },
  ];
  open(`/contacts/import?job=${JOB}`);
  await userEvent.click(await screen.findByRole('button', { name: 'Lihat pratinjau' }));
  expect(await screen.findByText(/tidak ada di berkas/)).toBeVisible();
});

test('the preview shows counts and row problems, then commits the bound version', async () => {
  withImport(
    importJob({
      state: 'PREVIEWED',
      preview_version: 'v1',
      counts: {
        rows: 4,
        valid: 3,
        invalid: 1,
        duplicate_in_file: 0,
        new: 2,
        updated: 1,
        conflict: 0,
      },
      errors: [{ row_number: 3, field: 'phone_number', error_code: 'PHONE_INVALID' }],
    }),
  );
  let body: unknown;
  routes[`POST /api/v1/contacts/import/${JOB}/commit`] = (request) => {
    void request.json().then((value: unknown) => (body = value));
    return [
      202,
      importJob({
        state: 'COMMITTED',
        counts: { inserted: 2, updated: 1, invalid: 1, conflict: 0 },
        committed_at: '2026-12-23T03:05:00Z',
      }),
    ];
  };
  const { container } = open(`/contacts/import?job=${JOB}`);
  const table = await screen.findByRole('table', { name: /tidak diimpor/ });
  expect(within(table).getByText('Nomor tidak valid.')).toBeVisible();
  expect(within(table).getByText('Nomor WhatsApp')).toBeVisible();
  expect(screen.getByText('Kontak baru').nextSibling).toHaveTextContent('2');
  expect(screen.getByText(/persetujuannya tidak berubah/)).toBeVisible();
  await expectAccessible(container);

  await userEvent.click(screen.getByRole('button', { name: 'Impor 3 kontak' }));
  expect(await screen.findByText('Impor selesai.')).toBeVisible();
  expect(body).toEqual({ preview_version: 'v1' });
  expect(screen.getByRole('link', { name: 'Lihat kontak' })).toHaveAttribute('href', '/contacts');
});

test('a file the worker could not read sends the person back to upload', async () => {
  withImport(
    importJob({ state: 'FAILED', worksheets: null, counts: { error: 'FILE_HAS_NO_HEADER' } }),
  );
  open(`/contacts/import?job=${JOB}`);
  expect(await screen.findByText(/Baris pertama berkas harus berisi nama kolom/)).toBeVisible();
  await userEvent.click(screen.getByRole('button', { name: 'Unggah berkas lain' }));
  expect(await screen.findByLabelText('Berkas kontak')).toBeVisible();
});

test('only owners and admins can import', async () => {
  localStorage.setItem('workspace-id', ID);
  routes[`GET /api/v1/workspaces/${ID}`] = () => [200, { ...workspace, role: 'OPERATOR' }];
  open('/contacts/import');
  expect(await screen.findByText(/Hanya pemilik dan admin yang dapat/)).toBeVisible();
  expect(screen.queryByLabelText('Berkas kontak')).toBeNull();
});
