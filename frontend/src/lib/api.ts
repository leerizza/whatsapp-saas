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
  ACCOUNT_DISCONNECTED: 'Hubungkan kembali akun ini sebelum memvalidasinya.',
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
