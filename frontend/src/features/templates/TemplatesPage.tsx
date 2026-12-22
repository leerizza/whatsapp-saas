import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { Link } from 'react-router';
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from '../../components/dialog';
import {
  Table,
  TableBody,
  TableCaption,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '../../components/table';
import { Button, Card, Field, Select, Status } from '../../components/ui';
import { api, messageOf, unwrap, workspaceHeader } from '../../lib/api';
import { text, useSubmit } from '../auth/useSubmit';
import { withKey } from '../contacts/queries';
import { accountsQuery, type Account } from '../integrations/queries';
import { meQuery, ROLE_NAMES, selectedWorkspace, workspaceQuery } from '../workspaces/queries';
import {
  bodyText,
  CATEGORIES,
  hasOtherParts,
  LANGUAGES,
  TEMPLATE_STATUS,
  templatesQuery,
  withBody,
  type Template,
} from './queries';

const READERS = new Set(['OWNER', 'ADMIN', 'OPERATOR']);
const MANAGERS = new Set(['OWNER', 'ADMIN']);
// How long the list is read again while the worker handles a request.
const SUBMIT_WAIT = 60_000;
const SYNC_WAIT = 20_000;

export function TemplatesPage() {
  const id = selectedWorkspace();
  return (
    <>
      <h1 className="text-title font-semibold">Template pesan</h1>
      {id ? (
        <Templates workspaceId={id} />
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

function Templates({ workspaceId }: { workspaceId: string }) {
  const workspace = useQuery(workspaceQuery(workspaceId));
  const me = useQuery(meQuery);
  if (workspace.isPending) return <p role="status">Memuat…</p>;
  if (workspace.isError) return <Status error={messageOf(workspace.error)} />;
  const { role } = workspace.data;
  if (!READERS.has(role)) {
    return (
      <p>
        Peran Anda: {ROLE_NAMES[role]}. Template hanya dapat dilihat oleh pemilik, admin dan
        operator.
      </p>
    );
  }
  const manager = MANAGERS.has(role);
  return (
    <>
      {me.data?.messaging_mode === 'MOCK' && (
        <p className="text-muted">
          Mode simulasi. Pengiriman template memakai penyedia tiruan; tidak ada yang dikirim ke
          Meta.
        </p>
      )}
      <TemplateList workspaceId={workspaceId} manager={manager} role={role} />
    </>
  );
}

function TemplateList({
  workspaceId,
  manager,
  role,
}: {
  workspaceId: string;
  manager: boolean;
  role: string;
}) {
  // Submitted versions by ID, and the last sync, with the moment each was requested. The
  // API answers DRAFT until the worker has the provider's answer.
  const [sent, setSent] = useState<ReadonlyMap<string, number>>(new Map());
  const [syncedAt, setSyncedAt] = useState(0);
  const submission = (template: Template, readAt: number) => {
    const at = sent.get(template.version_id);
    if (at === undefined || template.status !== 'DRAFT') return undefined;
    return readAt - at < SUBMIT_WAIT ? 'waiting' : 'unsettled';
  };
  const templates = useInfiniteQuery({
    ...templatesQuery(workspaceId),
    refetchInterval: ({ state }) => {
      const listed = state.data?.pages.flatMap((page) => page.items) ?? [];
      const waiting = listed.some((item) => submission(item, state.dataUpdatedAt) === 'waiting');
      return waiting || state.dataUpdatedAt - syncedAt < SYNC_WAIT ? 2000 : false;
    },
  });
  const accounts = useInfiniteQuery(accountsQuery(workspaceId));
  const items = templates.data?.pages.flatMap((page) => page.items) ?? [];
  const known = accounts.data?.pages.flatMap((page) => page.items) ?? [];
  const connected = known.filter((account) => account.status === 'CONNECTED');
  // Reading from the provider also works on an account that may not send.
  const readable = known.filter((account) => account.status !== 'DISCONNECTED');

  return (
    <Card title="Daftar template">
      {manager ? (
        <div className="flex flex-wrap items-end gap-3">
          <TemplateForm workspaceId={workspaceId} accounts={connected} />
          <SyncTemplates
            workspaceId={workspaceId}
            accounts={readable}
            onSynced={() => {
              // A sync settles what was unsettled, so the earlier notes no longer apply.
              setSent(new Map());
              setSyncedAt(Date.now());
            }}
          />
        </div>
      ) : (
        <p className="text-muted">
          Peran Anda: {ROLE_NAMES[role as keyof typeof ROLE_NAMES]}. Hanya pemilik dan admin yang
          dapat membuat, mengirim atau menyelaraskan template.
        </p>
      )}
      {manager && accounts.isSuccess && connected.length === 0 && (
        <p role="status">
          Belum ada akun WhatsApp yang terhubung.{' '}
          <Link className="text-accent underline" to="/integrations">
            Hubungkan akun
          </Link>{' '}
          sebelum membuat template.
        </p>
      )}

      {templates.isPending && <p role="status">Memuat template…</p>}
      {templates.isError && <Status error={messageOf(templates.error)} />}
      {templates.isSuccess && items.length === 0 && <p role="status">Belum ada template.</p>}
      {items.length > 0 && (
        <Table>
          <TableCaption>Template dalam workspace ini</TableCaption>
          <TableHeader>
            <TableRow>
              <TableHead>Nama</TableHead>
              <TableHead>Bahasa</TableHead>
              <TableHead>Kategori</TableHead>
              <TableHead>Versi</TableHead>
              <TableHead>Status</TableHead>
              <TableHead>Tindakan</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {items.map((template) => {
              const submitting = submission(template, templates.dataUpdatedAt);
              const editable =
                manager && template.status !== 'ARCHIVED' && submitting !== 'waiting';
              return (
                <TableRow key={template.id}>
                  <TableCell>{template.name}</TableCell>
                  <TableCell>{template.language}</TableCell>
                  <TableCell>
                    {CATEGORIES.find(([value]) => value === template.category)?.[1] ??
                      template.category}
                  </TableCell>
                  <TableCell>{template.version}</TableCell>
                  <TableCell className={TEMPLATE_STATUS[template.status].tone}>
                    {submitting === 'waiting' && 'Sedang diajukan…'}
                    {submitting === 'unsettled' &&
                      'Belum ada jawaban pengajuan. Selaraskan template untuk memastikannya.'}
                    {!submitting && TEMPLATE_STATUS[template.status].text}
                  </TableCell>
                  <TableCell className="space-x-2 whitespace-nowrap">
                    <TemplatePreview template={template} />
                    {editable && (
                      <TemplateForm
                        workspaceId={workspaceId}
                        accounts={connected}
                        template={template}
                      />
                    )}
                    {editable && template.status === 'DRAFT' && (
                      <SubmitTemplate
                        workspaceId={workspaceId}
                        template={template}
                        onSent={() => {
                          setSent((current) =>
                            new Map(current).set(template.version_id, Date.now()),
                          );
                        }}
                      />
                    )}
                    {manager && template.status !== 'ARCHIVED' && (
                      <ArchiveTemplate workspaceId={workspaceId} template={template} />
                    )}
                  </TableCell>
                </TableRow>
              );
            })}
          </TableBody>
        </Table>
      )}
      {templates.hasNextPage && (
        <Button variant="secondary" onClick={() => void templates.fetchNextPage()}>
          Muat lebih banyak
        </Button>
      )}
    </Card>
  );
}

function TemplatePreview({ template }: { template: Template }) {
  const [open, setOpen] = useState(false);
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button variant="secondary">Lihat</Button>
      </DialogTrigger>
      <DialogContent aria-describedby={undefined}>
        <DialogHeader>
          <DialogTitle>{template.name}</DialogTitle>
        </DialogHeader>
        <p className={TEMPLATE_STATUS[template.status].tone}>
          {TEMPLATE_STATUS[template.status].text}
        </p>
        <p className="mt-2 whitespace-pre-wrap rounded-sm border border-line/40 p-3">
          {bodyText(template) || 'Template ini tidak memiliki bagian isi.'}
        </p>
        {hasOtherParts(template) && (
          <p className="mt-2 text-muted">
            Template ini juga memiliki bagian lain, misalnya header, footer atau tombol.
          </p>
        )}
        {template.status === 'REJECTED' && (
          <p className="mt-2 text-muted">
            Alasan penolakan dari penyedia belum ditampilkan di sini; periksa di Meta Business
            Manager.
          </p>
        )}
      </DialogContent>
    </Dialog>
  );
}

function TemplateForm({
  workspaceId,
  accounts,
  template,
}: {
  workspaceId: string;
  accounts: Account[];
  template?: Template;
}) {
  const [open, setOpen] = useState(false);
  const editing = template !== undefined;
  const queryClient = useQueryClient();

  const { busy, error, onSubmit } = useSubmit(async (form) => {
    const body = {
      account_id: editing ? template.account_id : text(form, 'account_id'),
      name: editing ? template.name : text(form, 'name'),
      language: editing ? template.language : text(form, 'language'),
      category: text(form, 'category') as (typeof CATEGORIES)[number][0],
      components: withBody(template?.components ?? [], text(form, 'body')),
    };
    if (editing) {
      unwrap(
        await api.PATCH('/api/v1/templates/{id}', {
          params: { path: { id: template.id }, header: workspaceHeader(workspaceId) },
          body,
        }),
      );
    } else {
      unwrap(
        await api.POST('/api/v1/templates', {
          params: { header: withKey(workspaceId) },
          body,
        }),
      );
    }
    await queryClient.invalidateQueries({ queryKey: ['workspace', workspaceId, 'templates'] });
    setOpen(false);
    return undefined;
  });

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button variant={editing ? 'secondary' : 'primary'} disabled={!editing && !accounts[0]}>
          {editing ? 'Ubah' : 'Buat template'}
        </Button>
      </DialogTrigger>
      <DialogContent aria-describedby={undefined}>
        <DialogHeader>
          <DialogTitle>{editing ? `Ubah ${template.name}` : 'Template baru'}</DialogTitle>
        </DialogHeader>
        <form onSubmit={onSubmit} className="space-y-4">
          {editing ? (
            <p className="text-muted">
              Nama, bahasa dan akun adalah identitas template di penyedia dan tidak dapat diubah.
              Mengubah isi atau kategori setelah template diajukan membuat versi baru sebagai draf.
              {hasOtherParts(template) &&
                ' Header, footer dan tombol yang sudah ada tetap dipertahankan.'}
            </p>
          ) : (
            <>
              <Select
                label="Akun WhatsApp"
                name="account_id"
                options={accounts.map((account) => [account.id, account.label] as const)}
              />
              <Field
                label="Nama template"
                name="name"
                required
                maxLength={512}
                pattern="[a-z0-9_]+"
                hint="Huruf kecil, angka dan garis bawah, sesuai aturan penyedia."
              />
              <Select label="Bahasa" name="language" options={LANGUAGES} />
            </>
          )}
          <Select
            label="Kategori"
            name="category"
            defaultValue={template ? template.category : 'UTILITY'}
            options={CATEGORIES}
          />
          <div className="space-y-1">
            <label htmlFor="template-body" className="block font-medium">
              Isi pesan
            </label>
            <textarea
              id="template-body"
              name="body"
              required
              rows={4}
              maxLength={1024}
              defaultValue={template ? bodyText(template) : ''}
              className="w-full rounded-sm border border-line bg-surface px-3 py-2 text-ink"
              aria-describedby="template-body-hint"
            />
            <p id="template-body-hint" className="text-muted">
              Gunakan {'{{1}}'} untuk bagian yang diisi saat pengiriman.
            </p>
          </div>
          <Status error={error} />
          <DialogFooter>
            <Button
              variant="secondary"
              onClick={() => {
                setOpen(false);
              }}
            >
              Batal
            </Button>
            <Button type="submit" disabled={busy}>
              {busy ? 'Menyimpan…' : 'Simpan draf'}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

function SubmitTemplate({
  workspaceId,
  template,
  onSent,
}: {
  workspaceId: string;
  template: Template;
  onSent: () => void;
}) {
  const [open, setOpen] = useState(false);
  const queryClient = useQueryClient();
  const send = useMutation({
    mutationFn: async () =>
      unwrap(
        await api.POST('/api/v1/templates/{id}/submit', {
          params: { path: { id: template.id }, header: withKey(workspaceId) },
        }),
      ),
    onSuccess: async () => {
      setOpen(false);
      onSent();
      await queryClient.invalidateQueries({ queryKey: ['workspace', workspaceId, 'templates'] });
    },
  });

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button>Kirim ke penyedia</Button>
      </DialogTrigger>
      <DialogContent aria-describedby={undefined}>
        <DialogHeader>
          <DialogTitle>Kirim {template.name} untuk ditinjau?</DialogTitle>
        </DialogHeader>
        <p>
          Versi ini dikirim ke penyedia untuk ditinjau dan tidak dapat diubah lagi. Persetujuan
          adalah keputusan penyedia, bukan hasil langsung dari tindakan ini.
        </p>
        {template.version > 1 && (
          <p className="mt-2">
            Jika penyedia menerima perubahan ini, versi yang dipakai sebelumnya langsung berhenti
            digunakan, juga selama versi baru ditinjau.
          </p>
        )}
        <Status error={send.isError ? messageOf(send.error) : undefined} />
        <DialogFooter>
          <Button
            variant="secondary"
            onClick={() => {
              setOpen(false);
            }}
          >
            Batal
          </Button>
          <Button
            disabled={send.isPending}
            onClick={() => {
              send.mutate();
            }}
          >
            {send.isPending ? 'Mengirim…' : 'Kirim'}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function ArchiveTemplate({ workspaceId, template }: { workspaceId: string; template: Template }) {
  const [open, setOpen] = useState(false);
  const queryClient = useQueryClient();
  const archive = useMutation({
    mutationFn: async () =>
      unwrap(
        await api.POST('/api/v1/templates/{id}/archive', {
          params: { path: { id: template.id }, header: withKey(workspaceId) },
        }),
      ),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ['workspace', workspaceId, 'templates'] });
      setOpen(false);
    },
  });

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button variant="danger">Arsipkan</Button>
      </DialogTrigger>
      <DialogContent aria-describedby={undefined}>
        <DialogHeader>
          <DialogTitle>Arsipkan {template.name}?</DialogTitle>
        </DialogHeader>
        <p>
          Template disembunyikan dari daftar dan tidak dapat dipakai untuk kampanye baru. Versi lama
          tetap tersimpan karena mungkin dipakai kampanye yang sudah berjalan.
        </p>
        <Status error={archive.isError ? messageOf(archive.error) : undefined} />
        <DialogFooter>
          <Button
            variant="secondary"
            onClick={() => {
              setOpen(false);
            }}
          >
            Batal
          </Button>
          <Button
            variant="danger"
            disabled={archive.isPending}
            onClick={() => {
              archive.mutate();
            }}
          >
            {archive.isPending ? 'Mengarsipkan…' : 'Arsipkan'}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function SyncTemplates({
  workspaceId,
  accounts,
  onSynced,
}: {
  workspaceId: string;
  accounts: Account[];
  onSynced: () => void;
}) {
  const queryClient = useQueryClient();
  const [accountId, setAccountId] = useState('');
  const chosen = accountId || accounts[0]?.id || '';
  const sync = useMutation({
    mutationFn: async () =>
      unwrap(
        await api.POST('/api/v1/templates/sync', {
          params: { header: withKey(workspaceId) },
          body: { account_id: chosen },
        }),
      ),
    onSuccess: async () => {
      onSynced();
      await queryClient.invalidateQueries({ queryKey: ['workspace', workspaceId, 'templates'] });
    },
  });

  if (accounts.length === 0) return null;
  return (
    <div className="flex flex-wrap items-end gap-2">
      <Select
        label="Selaraskan dari akun"
        value={chosen}
        onChange={(event) => {
          setAccountId(event.currentTarget.value);
        }}
        options={accounts.map((account) => [account.id, account.label] as const)}
      />
      <Button
        variant="secondary"
        disabled={sync.isPending}
        onClick={() => {
          sync.mutate();
        }}
      >
        {sync.isPending ? 'Menyelaraskan…' : 'Selaraskan'}
      </Button>
      <Status
        error={sync.isError ? messageOf(sync.error) : undefined}
        success={
          sync.isSuccess
            ? 'Permintaan diterima. Status template diperbarui sesaat lagi.'
            : undefined
        }
      />
    </div>
  );
}
