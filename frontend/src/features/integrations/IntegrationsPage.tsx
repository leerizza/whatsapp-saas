import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useRef, useState } from 'react';
import { Link } from 'react-router';
import { Button, Card, Field, Status } from '../../components/ui';
import { api, messageOf, unwrap, type Schemas } from '../../lib/api';
import { text } from '../auth/useSubmit';
import { meQuery, ROLE_NAMES, selectedWorkspace, workspaceQuery } from '../workspaces/queries';
import {
  ACCOUNT_STATUS,
  accountsQuery,
  formatMoment,
  WEBHOOK_STATUS,
  workspaceHeader,
  type Account,
} from './queries';

const READERS = new Set(['OWNER', 'ADMIN', 'OPERATOR']);
const GIVE_UP_MS = 60_000;

export function IntegrationsPage() {
  const id = selectedWorkspace();
  return (
    <>
      <h1 className="text-2xl font-semibold">Integrasi WhatsApp</h1>
      {id ? (
        <Integrations workspaceId={id} />
      ) : (
        <p>
          Belum ada workspace yang dipilih.{' '}
          <Link className="text-accent underline" to="/workspaces">
            Pilih workspace
          </Link>
        </p>
      )}
    </>
  );
}

function Integrations({ workspaceId }: { workspaceId: string }) {
  const workspace = useQuery(workspaceQuery(workspaceId));
  const me = useQuery(meQuery);
  if (workspace.isPending) return <p role="status">Memuat…</p>;
  if (workspace.isError) return <Status error={messageOf(workspace.error)} />;
  const { role, timezone } = workspace.data;
  if (!READERS.has(role)) {
    return (
      <p>
        Peran Anda: {ROLE_NAMES[role]}. Integrasi hanya dapat dilihat oleh pemilik, admin dan
        operator.
      </p>
    );
  }
  const owner = role === 'OWNER';
  return (
    <>
      <ModeNotice mode={me.data?.messaging_mode} />
      <Accounts workspaceId={workspaceId} owner={owner} timezone={timezone} />
      {owner ? (
        <ConnectForm workspaceId={workspaceId} mode={me.data?.messaging_mode} />
      ) : (
        <p className="text-muted">Hanya pemilik yang dapat menghubungkan atau memutus akun.</p>
      )}
    </>
  );
}

function ModeNotice({ mode }: { mode: string | undefined }) {
  if (mode === undefined) return null;
  return (
    <Card title="Mode pengiriman">
      {mode === 'MOCK' ? (
        <p>
          Simulasi. Validasi dan pengiriman memakai penyedia tiruan; tidak ada yang terkirim ke
          Meta.
        </p>
      ) : (
        <p>
          Uji Meta. Hanya akun uji dan nomor penerima yang diizinkan di server yang dapat dipakai.
        </p>
      )}
      <p className="text-muted">
        Token akses tidak pernah dimasukkan atau ditampilkan di sini; kredensial disimpan di server.
        Mode diatur oleh server, bukan dari halaman ini.
      </p>
    </Card>
  );
}

/** A queued validation: the verification time seen when it was asked, and when. */
type Queued = { since: string | null | undefined; at: number };
type Waiting = Map<string, Queued>;
type Entry = [id: string, queued: Queued];

/** A validation is done once the account shows a new verification time, or is gone. */
function outstanding(
  waiting: Waiting,
  pages: { items: Account[] }[] | undefined,
  seenAt: number,
): { open: Entry[]; gaveUp: boolean } {
  const items = pages?.flatMap((page) => page.items) ?? [];
  const unresolved = [...waiting].filter(([id, { since }]) => {
    const account = items.find((item) => item.id === id);
    return account?.status !== 'DISCONNECTED' && account?.last_verified_at === since;
  });
  const open = unresolved.filter(([, { at }]) => seenAt - at <= GIVE_UP_MS);
  return { open, gaveUp: unresolved.length > open.length };
}

function Accounts({
  workspaceId,
  owner,
  timezone,
}: {
  workspaceId: string;
  owner: boolean;
  timezone: string;
}) {
  const queryClient = useQueryClient();
  const [waiting, setWaiting] = useState<Waiting>(() => new Map());
  const [confirming, setConfirming] = useState<string>();
  const accounts = useInfiniteQuery({
    ...accountsQuery(workspaceId),
    // Polls only while a validation is queued, slower as time passes (UI guidelines).
    refetchInterval: (query) => {
      const { open } = outstanding(waiting, query.state.data?.pages, query.state.dataUpdatedAt);
      if (open.length === 0) return false;
      const oldest = Math.min(...open.map(([, { at }]) => at));
      return Math.min(2000 + (query.state.dataUpdatedAt - oldest) / 4, 15_000);
    },
  });
  const items: Account[] = accounts.data?.pages.flatMap((page) => page.items) ?? [];
  const { open, gaveUp } = outstanding(waiting, accounts.data?.pages, accounts.dataUpdatedAt);
  const pending = open.length > 0;
  const isWaiting = (id: string) => open.some(([openId]) => openId === id);

  const refresh = () =>
    queryClient.invalidateQueries({ queryKey: accountsQuery(workspaceId).queryKey });
  const action = useMutation({
    mutationFn: async ({ account, kind }: { account: Account; kind: 'validate' | 'disconnect' }) =>
      unwrap(
        await api.POST(`/api/v1/whatsapp/accounts/{id}/${kind}`, {
          params: {
            path: { id: account.id },
            header: { ...workspaceHeader(workspaceId), 'Idempotency-Key': crypto.randomUUID() },
          },
        }),
      ),
    onSuccess: (_, { account, kind }) => {
      if (kind === 'validate') {
        setWaiting((current) =>
          new Map(current).set(account.id, { since: account.last_verified_at, at: Date.now() }),
        );
      }
    },
    onSettled: () => {
      setConfirming(undefined);
      return refresh();
    },
  });

  return (
    <Card title="Akun WhatsApp">
      {accounts.isPending && <p role="status">Memuat…</p>}
      <Status
        error={
          accounts.isError
            ? messageOf(accounts.error)
            : action.isError
              ? messageOf(action.error)
              : gaveUp
                ? 'Validasi belum selesai. Periksa lagi beberapa saat lagi.'
                : undefined
        }
        success={
          pending
            ? 'Validasi dijadwalkan. Status diperbarui otomatis.'
            : action.isSuccess && action.variables.kind === 'disconnect'
              ? 'Akun diputus.'
              : undefined
        }
      />
      {accounts.isSuccess && items.length === 0 && (
        <p>Belum ada akun yang terhubung.{owner && ' Hubungkan akun pertama di bawah.'}</p>
      )}
      <ul className="divide-y divide-line/40">
        {items.map((account) => {
          const status = ACCOUNT_STATUS[account.status];
          return (
            <li key={account.id} className="space-y-2 py-3">
              <div className="flex flex-wrap items-baseline gap-x-3">
                <h3 className="font-semibold">{account.label}</h3>
                <span className={status.tone}>
                  Status: <strong>{status.text}</strong>
                </span>
              </div>
              {account.status === 'RESTRICTED' && (
                <p className="text-danger" role="alert">
                  Akun dibatasi oleh penyedia. Semua pengiriman dari nomor ini dihentikan. Periksa
                  pembayaran, profil dan verifikasi bisnis di Meta, lalu validasi lagi.
                </p>
              )}
              <dl className="grid grid-cols-[auto_1fr] gap-x-3 text-muted">
                <dt>Phone number ID</dt>
                <dd className="break-all">{account.phone_number_id}</dd>
                <dt>WABA ID</dt>
                <dd className="break-all">{account.waba_id}</dd>
                <dt>Mode</dt>
                <dd>{account.mode === 'MOCK' ? 'Simulasi' : 'Uji Meta'}</dd>
                <dt>Webhook</dt>
                <dd>{WEBHOOK_STATUS[account.webhook_status ?? 'UNKNOWN'] ?? 'Belum diketahui'}</dd>
                <dt>Terakhir divalidasi</dt>
                <dd>{formatMoment(account.last_verified_at, timezone)}</dd>
              </dl>
              {owner && account.status !== 'DISCONNECTED' && (
                <div className="flex flex-wrap gap-2">
                  {confirming === account.id ? (
                    <>
                      <span>Putuskan {account.label}? Pengiriman dari nomor ini berhenti.</span>
                      <Button
                        variant="danger"
                        autoFocus
                        disabled={action.isPending}
                        onClick={() => {
                          action.mutate({ account, kind: 'disconnect' });
                        }}
                      >
                        Ya, putuskan
                      </Button>
                      <Button
                        variant="secondary"
                        onClick={() => {
                          setConfirming(undefined);
                        }}
                      >
                        Batal
                      </Button>
                    </>
                  ) : (
                    <>
                      <Button
                        variant="secondary"
                        aria-label={`Validasi ${account.label}`}
                        disabled={action.isPending || isWaiting(account.id)}
                        onClick={() => {
                          action.mutate({ account, kind: 'validate' });
                        }}
                      >
                        {isWaiting(account.id) ? 'Memvalidasi…' : 'Validasi'}
                      </Button>
                      <Button
                        variant="danger"
                        aria-label={`Putuskan ${account.label}`}
                        onClick={() => {
                          setConfirming(account.id);
                        }}
                      >
                        Putuskan
                      </Button>
                    </>
                  )}
                </div>
              )}
            </li>
          );
        })}
      </ul>
      {accounts.hasNextPage && (
        <Button variant="secondary" onClick={() => accounts.fetchNextPage()}>
          Muat lebih banyak
        </Button>
      )}
    </Card>
  );
}

function ConnectForm({ workspaceId, mode }: { workspaceId: string; mode: string | undefined }) {
  const queryClient = useQueryClient();
  const form = useRef<HTMLFormElement>(null);
  // Sending the same form again after a failure reuses its key, so the server sees a repeat.
  const last = useRef<{ request: string; key: string }>(undefined);
  const connect = useMutation({
    mutationFn: async ({ body, key }: { body: Schemas['AccountInput']; key: string }) =>
      unwrap(
        await api.POST('/api/v1/whatsapp/accounts', {
          params: { header: { ...workspaceHeader(workspaceId), 'Idempotency-Key': key } },
          body,
        }),
      ),
    onSuccess: () => {
      last.current = undefined;
      form.current?.reset();
      return queryClient.invalidateQueries({ queryKey: accountsQuery(workspaceId).queryKey });
    },
  });

  return (
    <Card title="Hubungkan akun">
      <p className="text-muted">
        {mode === 'META_TEST'
          ? 'Mode uji Meta: hanya akun uji yang dikonfigurasi di server yang dapat dihubungkan.'
          : 'Mode simulasi: gunakan ID sintetis, misalnya waba-uji dan pn-uji-1.'}{' '}
        Menghubungkan kembali akun yang terputus memakai ID yang sama.
      </p>
      <form
        ref={form}
        className="space-y-4"
        onSubmit={(event) => {
          event.preventDefault();
          const data = new FormData(event.currentTarget);
          const body = {
            label: text(data, 'label'),
            waba_id: text(data, 'waba_id'),
            phone_number_id: text(data, 'phone_number_id'),
          };
          const request = JSON.stringify(body);
          if (last.current?.request !== request) {
            last.current = { request, key: crypto.randomUUID() };
          }
          connect.mutate({ body, key: last.current.key });
        }}
      >
        <Field label="Nama akun" name="label" required maxLength={120} />
        <Field
          label="WABA ID"
          name="waba_id"
          required
          maxLength={64}
          pattern="[A-Za-z0-9_.\-]+"
          hint="Huruf, angka, titik, garis bawah atau tanda hubung."
        />
        <Field
          label="Phone number ID"
          name="phone_number_id"
          required
          maxLength={64}
          pattern="[A-Za-z0-9_.\-]+"
        />
        <Status
          error={connect.isError ? messageOf(connect.error) : undefined}
          success={
            connect.isSuccess ? 'Akun terhubung. Jalankan validasi untuk memeriksanya.' : undefined
          }
        />
        <Button type="submit" disabled={connect.isPending}>
          Hubungkan
        </Button>
      </form>
    </Card>
  );
}
