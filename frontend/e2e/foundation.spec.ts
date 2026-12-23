/** UAT-001, 029 and 032 in a real browser, the Integrations page with the MOCK worker (D15),
 * the contact import (UAT-003/005, synthetic rows only), plus the layout checks from
 * UI_UX_GUIDELINES. */
import { expect, test, type Page } from '@playwright/test';
import axe from 'axe-core';
import { randomUUID } from 'node:crypto';

const MAILBOX = process.env.LOCAL_MAILBOX_URL ?? 'http://127.0.0.1:54324';
const PASSWORD = `Uji-${randomUUID()}`;

const newEmail = (name: string) => `${name}-${randomUUID().slice(0, 8)}@example.com`;

/** Follows the newest link in the local mailbox. Nothing leaves this machine. */
async function followMail(page: Page, email: string, received: number) {
  let link = '';
  await expect(async () => {
    const query = encodeURIComponent(`to:${email}`);
    const search = await page.request.get(`${MAILBOX}/api/v1/search?query=${query}`);
    const { messages } = (await search.json()) as { messages: { ID: string }[] };
    expect(messages).toHaveLength(received);
    const message = await page.request.get(`${MAILBOX}/api/v1/message/${messages[0]?.ID ?? ''}`);
    const { HTML } = (await message.json()) as { HTML: string };
    link = /href="([^"]+\/verify\?[^"]+)"/.exec(HTML)?.[1]?.replaceAll('&amp;', '&') ?? '';
    expect(link).not.toBe('');
  }).toPass({ timeout: 15_000 });
  await page.goto(link);
}

async function register(page: Page, email: string) {
  await page.goto('/register');
  await page.getByLabel('Email').fill(email);
  await page.getByLabel('Kata sandi baru').fill(PASSWORD);
  await page.getByRole('button', { name: 'Daftar' }).click();
  await expect(page.getByText(/kami telah mengirim tautan konfirmasi/)).toBeVisible();
  await followMail(page, email, 1);
  await expect(page.getByRole('heading', { name: 'Workspace', exact: true })).toBeVisible();
}

/** Theme and sign-out live in the account menu of the header (roadmap 2b.3). */
async function account(page: Page, item: string | RegExp) {
  await page.getByRole('button', { name: 'Menu akun' }).click();
  await page.getByRole('menuitem', { name: item }).click();
}

async function signIn(page: Page, email: string, password: string) {
  await page.goto('/login');
  await page.getByLabel('Email').fill(email);
  await page.getByLabel('Kata sandi').fill(password);
  await page.getByRole('button', { name: 'Masuk' }).click();
}

async function createWorkspace(page: Page, name: string) {
  await page.getByLabel('Nama workspace').fill(name);
  await page.getByLabel('Kategori usaha').fill('ritel');
  await page.getByRole('button', { name: 'Buat workspace' }).click();
  await expect(page.getByRole('heading', { name: 'Pengaturan' })).toBeVisible();
}

test('register, sign out and reset the password', async ({ page }) => {
  const email = newEmail('ani');
  await register(page, email);
  await expect(page.getByText('Mode simulasi')).toBeVisible();
  await account(page, 'Keluar');
  await expect(page.getByRole('heading', { name: 'Masuk' })).toBeVisible();

  await page.getByRole('link', { name: 'Lupa kata sandi?' }).click();
  // The login form also has an Email field: wait until the new page has replaced it.
  await expect(page.getByRole('heading', { name: 'Lupa kata sandi' })).toBeVisible();
  await page.getByLabel('Email').fill(email);
  await page.getByRole('button', { name: 'Kirim tautan' }).click();
  await expect(page.getByText(/Jika email terdaftar/)).toBeVisible();
  await followMail(page, email, 2);
  await page.getByLabel('Kata sandi baru').fill(`${PASSWORD}-baru`);
  await page.getByRole('button', { name: 'Simpan' }).click();
  await expect(page.getByRole('heading', { name: 'Workspace', exact: true })).toBeVisible();

  await account(page, 'Keluar');
  await signIn(page, email, PASSWORD);
  await expect(page.getByText(/Email atau kata sandi salah/)).toBeVisible();
  await signIn(page, email, `${PASSWORD}-baru`);
  await expect(page.getByRole('heading', { name: 'Workspace', exact: true })).toBeVisible();
});

test('invite, accept and revoke a member', async ({ page, browser }) => {
  const memberEmail = newEmail('budi');
  const name = `Toko ${randomUUID().slice(0, 6)}`;
  await register(page, newEmail('owner'));
  await createWorkspace(page, name);
  await page.getByRole('link', { name: 'Pengguna dan Hak Akses' }).click();
  await expect(page.getByRole('heading', { name: 'Pengguna dan Hak Akses' })).toBeVisible();
  await page.getByLabel('Email anggota').fill(memberEmail);
  await page.getByRole('button', { name: 'Undang' }).click();
  await expect(page.getByText('Undangan dibuat.')).toBeVisible();
  await checkLayout(page);

  const member = await (await browser.newContext()).newPage();
  await register(member, memberEmail);
  await member.getByRole('button', { name: `Terima undangan ${name}` }).click();
  await member.getByRole('button', { name: `Buka ${name}` }).click();
  await expect(member.getByText('Peran Anda: Pengamat.')).toBeVisible();

  await page.reload();
  await page.getByRole('button', { name: `Cabut akses ${memberEmail}` }).click();
  await page.getByRole('button', { name: 'Ya, cabut' }).click();
  await expect(page.getByText('Anggota diperbarui.')).toBeVisible();
  await member.reload();
  await expect(member.getByText('Data tidak ditemukan.')).toBeVisible();
});

async function checkLayout(page: Page) {
  await page.addScriptTag({ content: axe.source });
  for (const theme of ['Mode gelap', 'Mode terang']) {
    await page.getByRole('button', { name: 'Menu akun' }).click();
    const toggle = page.getByRole('menuitem', { name: /^Mode (gelap|terang)$/ });
    if ((await toggle.textContent()) === theme) await toggle.click();
    else await page.keyboard.press('Escape');
    for (const width of [360, 768, 1440]) {
      await page.setViewportSize({ width, height: 800 });
      const overflow = await page.evaluate(
        () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
      );
      expect(overflow, `${theme} at ${width}px`).toBeLessThanOrEqual(0);
      const violations = await page.evaluate(async () => {
        const runner = (window as unknown as { axe: typeof axe }).axe;
        return (await runner.run()).violations.map((violation) => violation.id);
      });
      expect(violations, `${theme} at ${width}px`).toEqual([]);
    }
  }
}

test('connect, validate and disconnect a WhatsApp account in MOCK', async ({ page }) => {
  await register(page, newEmail('dewi'));
  await createWorkspace(page, `Toko ${randomUUID().slice(0, 6)}`);
  await page.getByRole('link', { name: 'Integrasi' }).click();
  await expect(page.getByRole('heading', { name: 'Integrasi WhatsApp' })).toBeVisible();
  await expect(page.getByText('Belum ada akun yang terhubung.', { exact: false })).toBeVisible();
  await expect(page.getByLabel(/token/i)).toHaveCount(0);

  const label = `Nomor ${randomUUID().slice(0, 6)}`;
  await page.getByLabel('Nama akun').fill(label);
  await page.getByLabel('WABA ID').fill('waba-uji');
  await page.getByLabel('Phone number ID').fill(`pn-uji-${randomUUID().slice(0, 8)}`);
  await page.getByRole('button', { name: 'Hubungkan' }).click();
  await expect(page.getByText('Menunggu validasi')).toBeVisible();

  // The outbox worker container validates through the MOCK adapter; nothing leaves the machine.
  await page.getByRole('button', { name: `Validasi ${label}` }).click();
  await expect(page.getByText('Terhubung', { exact: true })).toBeVisible({ timeout: 20_000 });
  await expect(page.getByText('Belum pernah')).toHaveCount(0);
  await checkLayout(page);

  await page.getByRole('button', { name: `Putuskan ${label}` }).click();
  await page.getByRole('button', { name: 'Ya, putuskan' }).click();
  await expect(page.getByText('Terputus', { exact: true })).toBeVisible();
});

test('layout, contrast and keyboard use', async ({ page }) => {
  await register(page, newEmail('citra'));
  await createWorkspace(page, 'Toko Tata Letak');
  await checkLayout(page);
  await page.goto('/workspaces');
  await page.keyboard.press('Tab');
  await expect(page.getByRole('link', { name: 'Lewati ke konten' })).toBeFocused();
  // The skip link lands in the content, and the next Tab reaches its first action.
  await page.keyboard.press('Enter');
  await page.keyboard.press('Tab');
  await expect(page.getByRole('main').locator(':focus')).toHaveCount(1);

  // On a phone the menu is a drawer that closes after choosing a page.
  await page.setViewportSize({ width: 360, height: 800 });
  await expect(page.getByRole('navigation', { name: 'Menu utama' })).toBeHidden();
  await page.getByRole('button', { name: 'Buka menu' }).click();
  await page.getByRole('link', { name: 'Kontak' }).click();
  await expect(page.getByRole('heading', { name: 'Kontak', exact: true })).toBeVisible();
  await expect(page.getByRole('dialog')).toBeHidden();
});

test('manage a contact, its consent and a template in MOCK', async ({ page }) => {
  await register(page, newEmail('eka'));
  await createWorkspace(page, `Toko ${randomUUID().slice(0, 6)}`);

  // An account is needed before a template can exist, and the MOCK worker validates it.
  await page.getByRole('link', { name: 'Integrasi' }).click();
  const label = `Nomor ${randomUUID().slice(0, 6)}`;
  await page.getByLabel('Nama akun').fill(label);
  await page.getByLabel('WABA ID').fill('waba-uji');
  await page.getByLabel('Phone number ID').fill(`pn-uji-${randomUUID().slice(0, 8)}`);
  await page.getByRole('button', { name: 'Hubungkan' }).click();
  await page.getByRole('button', { name: `Validasi ${label}` }).click();
  await expect(page.getByText('Terhubung', { exact: true })).toBeVisible({ timeout: 20_000 });

  await page.getByRole('link', { name: 'Kontak' }).click();
  await expect(page.getByRole('heading', { name: 'Kontak', exact: true })).toBeVisible();
  await expect(page.getByText(/Menambahkan kontak tidak berarti pelanggan setuju/)).toBeVisible();

  const phone = `+62812${String(Math.floor(Math.random() * 1e9)).padStart(9, '0')}`;
  await page.getByRole('button', { name: 'Tambah kontak' }).click();
  await page.getByLabel('Nama lengkap').fill('Siti Sintetis');
  await page.getByLabel('Nomor WhatsApp').fill(phone);
  await page.getByLabel('Label').fill('langganan');
  await page.getByRole('button', { name: 'Simpan' }).click();
  await expect(page.getByRole('cell', { name: 'Belum ada persetujuan' })).toBeVisible();

  // Consent is recorded with its evidence, and the list then says so.
  await page.getByRole('button', { name: 'Persetujuan' }).click();
  await page.getByLabel('Sumber').first().fill('formulir pendaftaran');
  await page.getByLabel('Bukti').fill(`berkas-${randomUUID().slice(0, 8)}`);
  await page.getByRole('button', { name: 'Catat persetujuan' }).click();
  await expect(page.getByText('Setuju · Pengingat janji', { exact: false })).toBeVisible();
  await page.getByRole('button', { name: 'Tutup' }).click();
  await expect(page.getByRole('cell', { name: 'Setuju', exact: true })).toBeVisible();
  await checkLayout(page);

  await page.getByRole('link', { name: 'Template' }).click();
  await expect(page.getByRole('heading', { name: 'Template pesan' })).toBeVisible();
  const name = `pengingat_${randomUUID().slice(0, 8).replaceAll('-', '')}`;
  await page.getByRole('button', { name: 'Buat template' }).click();
  await page.getByLabel('Nama template').fill(name);
  await page.getByLabel('Isi pesan').fill('Halo, janji Anda besok.');
  await page.getByRole('button', { name: 'Simpan draf' }).click();
  await expect(page.getByText('Draf', { exact: true })).toBeVisible();

  // The MOCK provider answers PENDING: acceptance for review is never approval.
  await page.getByRole('button', { name: 'Kirim ke penyedia' }).click();
  await expect(
    page.getByText(/Persetujuan adalah keputusan penyedia, bukan hasil langsung/),
  ).toBeVisible();
  await page.getByRole('button', { name: 'Kirim', exact: true }).click();
  await expect(page.getByText('Ditinjau penyedia')).toBeVisible({ timeout: 20_000 });
  await checkLayout(page);
});

test('import a synthetic CSV: map, preview, then commit', async ({ page }) => {
  await register(page, newEmail('fajar'));
  await createWorkspace(page, `Toko ${randomUUID().slice(0, 6)}`);
  await page.getByRole('link', { name: 'Kontak' }).click();
  await page.getByRole('link', { name: 'Impor kontak' }).click();
  await expect(page.getByRole('heading', { name: 'Impor kontak' })).toBeVisible();
  await expect(page.getByText(/Impor tidak mencatat persetujuan/)).toBeVisible();

  // Synthetic rows only: two valid, one without a name, one that is not a number.
  const tail = () => String(Math.floor(Math.random() * 1e7)).padStart(7, '0');
  const csv = [
    'Nama Pelanggan;No HP;Kategori',
    `Orang Sintetis Satu;0812${tail()};langganan`,
    `Orang Sintetis Dua;+62813${tail()};`,
    `;0814${tail()};`,
    'Orang Sintetis Empat;bukan nomor;',
  ].join('\n');
  await page.getByLabel('Berkas kontak').setInputFiles({
    name: 'kontak-sintetis.csv',
    mimeType: 'text/csv',
    buffer: Buffer.from(csv),
  });
  await page.getByRole('button', { name: 'Unggah' }).click();

  // The MOCK worker reads the header row; the page guesses the mapping from it.
  const name = page.getByLabel('Nama lengkap (wajib)');
  await expect(name).toHaveValue('Nama Pelanggan', { timeout: 20_000 });
  await expect(page.getByLabel('Nomor WhatsApp (wajib)')).toHaveValue('No HP');
  await expect(page.getByLabel('Label')).toHaveValue('Kategori');
  await expect(page.getByLabel('Kode negara bawaan')).toHaveValue('ID');
  await checkLayout(page);

  await page.getByRole('button', { name: 'Lihat pratinjau' }).click();
  const problems = page.getByRole('table', { name: /tidak diimpor/ });
  await expect(problems).toBeVisible({ timeout: 20_000 });
  await expect(problems.getByText('Nama kosong.')).toBeVisible();
  await expect(problems.getByText('Nomor tidak valid.')).toBeVisible();
  await checkLayout(page);

  await page.getByRole('button', { name: 'Impor 2 kontak' }).click();
  await expect(page.getByText('Impor selesai.')).toBeVisible({ timeout: 20_000 });
  await page.getByRole('link', { name: 'Lihat kontak' }).click();
  await expect(page.getByRole('cell', { name: 'Orang Sintetis Satu', exact: true })).toBeVisible();
  // Importing records no consent.
  await expect(page.getByRole('cell', { name: 'Belum ada persetujuan' })).toHaveCount(2);
});

test('campaign list and a new draft without an approved template', async ({ page }) => {
  await register(page, newEmail('gita'));
  await createWorkspace(page, `Toko ${randomUUID().slice(0, 6)}`);
  await page.getByRole('link', { name: 'Kampanye' }).click();
  await expect(page.getByRole('heading', { name: 'Kampanye', exact: true })).toBeVisible();
  await expect(page.getByText('Belum ada kampanye. Buat kampanye pertama Anda.')).toBeVisible();
  await checkLayout(page);
  // No connected account yet: the wizard says where to go instead of offering a dead form.
  await page.getByRole('link', { name: 'Buat kampanye' }).click();
  await expect(page.getByText('Belum ada akun WhatsApp yang terhubung.')).toBeVisible();
  await expect(page.getByRole('navigation', { name: 'Langkah kampanye' })).toBeVisible();
  await checkLayout(page);
  await page.getByRole('link', { name: 'Pengaturan' }).click();
  await expect(page.getByText(/belum dapat dikirim sampai pemilik/)).toBeVisible();
  await checkLayout(page);
});

test('run a campaign end to end in MOCK', async ({ page }) => {
  test.setTimeout(120_000);
  await register(page, newEmail('hana'));
  await createWorkspace(page, `Toko ${randomUUID().slice(0, 6)}`);

  await page.getByRole('link', { name: 'Integrasi' }).click();
  const label = `Nomor ${randomUUID().slice(0, 6)}`;
  await page.getByLabel('Nama akun').fill(label);
  await page.getByLabel('WABA ID').fill('waba-uji');
  await page.getByLabel('Phone number ID').fill(`pn-uji-${randomUUID().slice(0, 8)}`);
  await page.getByRole('button', { name: 'Hubungkan' }).click();
  await page.getByRole('button', { name: `Validasi ${label}` }).click();
  await expect(page.getByText('Terhubung', { exact: true })).toBeVisible({ timeout: 20_000 });

  // One synthetic contact who agreed to appointment reminders, in one group.
  await page.getByRole('link', { name: 'Kontak' }).click();
  const phone = `+62812${String(Math.floor(Math.random() * 1e9)).padStart(9, '0')}`;
  await page.getByRole('button', { name: 'Tambah kontak' }).click();
  await page.getByLabel('Nama lengkap').fill('Siti Sintetis');
  await page.getByLabel('Nomor WhatsApp').fill(phone);
  await page.getByRole('button', { name: 'Simpan' }).click();
  await page.getByRole('button', { name: 'Persetujuan' }).click();
  await page.getByLabel('Sumber').first().fill('formulir pendaftaran');
  await page.getByLabel('Bukti').fill(`berkas-${randomUUID().slice(0, 8)}`);
  await page.getByRole('button', { name: 'Catat persetujuan' }).click();
  await expect(page.getByText('Setuju · Pengingat janji', { exact: false })).toBeVisible();
  await page.getByRole('button', { name: 'Tutup' }).click();
  await page.getByRole('button', { name: 'Tambah grup' }).click();
  await page.getByLabel('Nama', { exact: true }).fill('Pelanggan uji');
  await page.getByRole('button', { name: 'Simpan' }).click();
  await page.getByRole('button', { name: 'Anggota' }).click();
  await page.getByRole('checkbox', { name: /Siti Sintetis/ }).check();
  await page.getByRole('button', { name: 'Simpan anggota' }).click();
  await expect(page.getByRole('dialog')).toBeHidden();

  // The simulator approves a template named mock_approved_… at once (D33).
  await page.getByRole('link', { name: 'Template' }).click();
  const name = `mock_approved_${randomUUID().slice(0, 8)}`;
  await page.getByRole('button', { name: 'Buat template' }).click();
  await page.getByLabel('Nama template').fill(name);
  await page.getByLabel('Isi pesan').fill('Halo {{1}}, janji Anda besok.');
  await page.getByRole('button', { name: 'Simpan draf' }).click();
  await page.getByRole('button', { name: 'Kirim ke penyedia' }).click();
  await page.getByRole('button', { name: 'Kirim', exact: true }).click();
  await expect(page.getByText('Disetujui', { exact: true })).toBeVisible({ timeout: 20_000 });

  // Nothing is sent before the owner sets this month's limit (D28).
  await page.getByRole('link', { name: 'Pengaturan' }).click();
  await page.getByLabel('Batas bulanan (Rupiah)').fill('500000');
  await page.getByRole('button', { name: 'Simpan batas' }).click();
  await expect(page.getByText(/dipesan dari Rp/)).toBeVisible();

  await page.getByRole('link', { name: 'Kampanye' }).click();
  await page.getByRole('link', { name: 'Buat kampanye' }).click();
  await page.getByLabel('Nama kampanye').fill('Pengingat uji');
  await expect(page.getByLabel('Template')).toHaveValue(/.+/);
  await page.getByRole('button', { name: 'Simpan dan lanjutkan' }).click();
  await page.getByRole('checkbox', { name: 'Pelanggan uji' }).check();
  await page.getByRole('button', { name: 'Simpan dan lanjutkan' }).click();
  await expect(page.getByLabel('Variabel {{1}}')).toHaveValue('full_name');
  await page.getByRole('button', { name: 'Simpan dan lanjutkan' }).click();
  await page.getByRole('button', { name: 'Validasi sekarang' }).click();
  await expect(page.getByText('Halo Siti Sintetis, janji Anda besok.')).toBeVisible();
  await expect(page.getByText('Estimasi biaya; tagihan aktual dapat berbeda.')).toBeVisible();
  await checkLayout(page);
  await page.getByRole('button', { name: /Konfirmasi untuk 1 penerima/ }).click();
  await page.getByRole('button', { name: 'Kirim sekarang' }).click();
  await expect(page.getByText(/tidak dapat\s+ditarik kembali/)).toBeVisible();
  await page.getByRole('button', { name: 'Ya, kirim' }).click();

  // The worker sends through the MOCK adapter; acceptance is shown as acceptance only.
  const summary = page.getByRole('region', { name: 'Ringkasan' });
  await expect(summary.getByText('Selesai', { exact: true })).toBeVisible({ timeout: 20_000 });
  const results = page.getByRole('table');
  await expect(results.getByText('Siti Sintetis')).toBeVisible({ timeout: 20_000 });
  await expect(results.getByText('Diterima penyedia')).toBeVisible();
  await expect(results.getByText(phone)).toHaveCount(0);
  await checkLayout(page);

  // Analytics of that campaign: MOCK reports acceptance only, so nothing counts as delivered.
  await page.getByRole('link', { name: 'Lihat analitik kampanye ini' }).click();
  await expect(page.getByRole('heading', { name: 'Analitik', exact: true })).toBeVisible();
  await expect(page.getByText('0% · 0 dari 1 diterima penyedia')).toBeVisible();
  await expect(page.getByText('Belum dilaporkan penyedia')).toBeVisible();
  await checkLayout(page);
  await page.getByRole('link', { name: 'Ringkasan' }).click();
  await expect(page.getByRole('heading', { name: 'Ringkasan', exact: true })).toBeVisible();
  await expect(page.getByText('Kontak aktif')).toBeVisible();
  await checkLayout(page);
});
