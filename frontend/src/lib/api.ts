import createClient from 'openapi-fetch';
import type { components, paths } from '../types/api';
import { env } from './env';
import { auth } from './supabase';

export type Schemas = components['schemas'];

export const api = createClient<paths>({
  baseUrl: env.apiBaseUrl,
  fetch: (request) => globalThis.fetch(request),
});

api.use({
  async onRequest({ request }) {
    const { data } = await auth.getSession();
    if (data.session) request.headers.set('Authorization', `Bearer ${data.session.access_token}`);
    return request;
  },
});

const MESSAGES: Record<string, string> = {
  UNAUTHENTICATED: 'Sesi Anda berakhir. Silakan masuk kembali.',
  FORBIDDEN: 'Peran Anda tidak mengizinkan tindakan ini.',
  NOT_FOUND: 'Data tidak ditemukan.',
  VALIDATION_ERROR: 'Periksa kembali isian Anda.',
  LAST_OWNER: 'Workspace harus memiliki setidaknya satu pemilik aktif.',
  ALREADY_MEMBER: 'Orang ini sudah menjadi anggota.',
  ALREADY_INVITED: 'Orang ini sudah memiliki undangan yang menunggu.',
  NOT_PENDING: 'Undangan ini sudah tidak menunggu persetujuan.',
  WORKSPACE_LIMIT: 'Anda telah mencapai batas jumlah workspace.',
  ACCOUNT_IN_USE: 'Phone number ID ini sudah terhubung. Periksa kembali ID-nya.',
  ACCOUNT_NOT_ALLOWED:
    'Dalam mode uji, hanya akun uji yang dikonfigurasi di server yang dapat dihubungkan.',
  ACCOUNT_MODE_MISMATCH:
    'Akun ini milik mode lain (simulasi atau uji Meta), jadi tidak dapat diproses dalam mode aplikasi saat ini.',
  ACCOUNT_DISCONNECTED: 'Hubungkan kembali akun ini sebelum memvalidasinya.',
  ACCOUNT_NOT_CONNECTED: 'Hubungkan dan validasi akun WhatsApp sebelum mengajukan template.',
  UNKNOWN_ACCOUNT: 'Akun WhatsApp ini tidak ada di workspace ini.',
  CONTACT_EXISTS: 'Nomor atau referensi ini sudah dipakai kontak lain.',
  UNKNOWN_CONTACT: 'Salah satu kontak sudah tidak ada. Muat ulang halaman.',
  GROUP_EXISTS: 'Grup dengan nama ini sudah ada.',
  STALE_REVISION: 'Data ini baru saja diubah orang lain. Tutup lalu buka lagi untuk memuatnya.',
  SUPPRESSION_UNAVAILABLE: 'Penolakan belum dapat dicatat. Hubungi pengelola aplikasi.',
  TEMPLATE_EXISTS: 'Akun ini sudah memiliki template dengan nama dan bahasa tersebut.',
  TEMPLATE_ARCHIVED: 'Template yang diarsipkan tidak dapat diubah atau diajukan.',
  TEMPLATE_IDENTITY_FIXED: 'Akun, nama dan bahasa template tidak dapat diubah.',
  VERSION_NOT_DRAFT: 'Versi ini sudah diajukan. Ubah isi atau kategorinya untuk membuat draf baru.',
  SUBMISSION_IN_PROGRESS: 'Versi ini sedang diajukan. Coba lagi sebentar lagi.',
  SUBMISSION_UNKNOWN:
    'Penyedia belum memastikan pengajuan terakhir. Selaraskan template dahulu, lalu coba lagi.',
  PROVIDER_VERSION_LOCKED:
    'Penyedia belum menerima perubahan karena template ini sedang ditinjau atau dinonaktifkan. Selaraskan untuk melihat status terbarunya.',
  FILE_EMPTY: 'Berkas kosong. Pilih berkas yang berisi kontak.',
  FILE_TOO_LARGE: 'Berkas lebih besar dari 10 MB.',
  UPLOAD_EXISTS: 'Berkas yang sama sudah diunggah. Buka impor sebelumnya atau ubah berkasnya.',
  STORAGE_UNAVAILABLE: 'Penyimpanan berkas sedang tidak tersedia. Coba lagi nanti.',
  IMPORT_BUSY: 'Impor ini sedang diproses. Tunggu sampai selesai.',
  IMPORT_COMMITTED: 'Impor ini sudah disimpan dan tidak dapat diubah.',
  PREVIEW_STALE: 'Pratinjau sudah tidak berlaku. Minta pratinjau baru sebelum mengimpor.',
  UNKNOWN_COLUMN: 'Ada kolom yang dipilih tetapi tidak ada di berkas. Periksa pemetaan kolom.',
  WORKSHEET_NOT_FOUND: 'Worksheet yang dipilih tidak ada di berkas.',
  IDEMPOTENCY_CONFLICT: 'Permintaan ini bentrok dengan permintaan sebelumnya. Muat ulang halaman.',
};

/** Selects the workspace for routes without one in the path. The API checks membership. */
export const workspaceHeader = (workspaceId: string) => ({ 'X-Workspace-ID': workspaceId });

export class RequestError extends Error {}

/** Returns the data or throws a message that can be shown to the user. */
export function unwrap<T>(result: {
  data?: T;
  error?: Schemas['Error'] | undefined;
  response: Response;
}): T {
  if (result.data !== undefined) return result.data;
  const known = result.error ? MESSAGES[result.error.code] : undefined;
  const reference = result.error ? ` (${result.error.correlation_id})` : '';
  throw new RequestError(known ?? `Terjadi gangguan. Coba lagi nanti.${reference}`);
}

export function messageOf(error: unknown): string {
  return error instanceof RequestError
    ? error.message
    : 'Tidak dapat terhubung ke server. Periksa koneksi Anda.';
}
