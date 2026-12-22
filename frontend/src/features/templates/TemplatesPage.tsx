import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useRef, useState } from 'react';
import { Link } from 'react-router';
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
  useOpened,
  type Opened,
} from '../../components/dialog';
import {
  Table,
  TableBody,
  TableCaption,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
  ActionsCell,
  ActionsHead,
} from '../../components/table';
import { Empty, ErrorState, Loading } from '../../components/states';
import { Badge, StatusBadge, statusDetail } from '../../components/status';
import { Button, Field, Section, Select, Status, Textarea } from '../../components/ui';
import { Menu, MenuContent, MenuItem, MoreActions } from '../../components/menu';
import { Archive, Eye, Pencil } from 'lucide-react';
import { api, messageOf, unwrap, workspaceHeader } from '../../lib/api';
import { text, useSubmit } from '../auth/useSubmit';
import { withKey } from '../contacts/queries';
import { accountsQuery, type Account } from '../integrations/queries';
import { ROLE_NAMES, selectedWorkspace, workspaceQuery } from '../workspaces/queries';
import {
  bodyText,
  CATEGORIES,
  hasOtherParts,
  LANGUAGES,
  templatesQuery,
  withBody,
  type Template,
} from './queries';
import { PageHeader } from '../../components/page';

const READERS = new Set(['OWNER', 'ADMIN', 'OPERATOR']);
const MANAGERS = new Set(['OWNER', 'ADMIN']);
// How long the list is read again while the worker handles a request.
const SUBMIT_WAIT = 60_000;
const SYNC_WAIT = 20_000;

export function TemplatesPage() {
  const id = selectedWorkspace();
  return (
    <>
      <PageHeader title="Template pesan" />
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
  if (workspace.isPending) return <Loading />;
  if (workspace.isError)
    return (
      <ErrorState error={messageOf(workspace.error)} onRetry={() => void workspace.refetch()} />
    );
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
    <Section
      title="Daftar template"
      actions={
        manager && (
          <>
            <SyncTemplates
              workspaceId={workspaceId}
              accounts={readable}
              onSynced={() => {
                // A sync settles what was unsettled, so the earlier notes no longer apply.
                setSent(new Map());
                setSyncedAt(Date.now());
              }}
            />
            <TemplateForm workspaceId={workspaceId} accounts={connected} />
          </>
        )
      }
    >
      {!manager && (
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

      {templates.isPending && <Loading>Memuat template…</Loading>}
      {templates.isError && (
        <ErrorState error={messageOf(templates.error)} onRetry={() => void templates.refetch()} />
      )}
      {templates.isSuccess && items.length === 0 && <Empty>Belum ada template.</Empty>}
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
              <ActionsHead />
            </TableRow>
          </TableHeader>
          <TableBody>
            {items.map((template) => {
              const submitting = submission(template, templates.dataUpdatedAt);
              const editable =
                manager && template.status !== 'ARCHIVED' && submitting !== 'waiting';
              return (
                <TableRow key={template.id}>
                  <TableCell className="font-medium">{template.name}</TableCell>
                  <TableCell>{template.language}</TableCell>
                  <TableCell>
                    {CATEGORIES.find(([value]) => value === template.category)?.[1] ??
                      template.category}
                  </TableCell>
                  <TableCell>{template.version}</TableCell>
                  <TableCell>
                    {submitting === 'waiting' && <Badge tone="progress">Sedang diajukan…</Badge>}
                    {submitting === 'unsettled' && (
                      <span className="space-y-1">
                        <Badge tone="warning">Belum ada jawaban</Badge>
                        <span className="block text-caption text-muted">
                          Selaraskan template untuk memastikannya.
                        </span>
                      </span>
                    )}
                    {!submitting && <StatusBadge kind="template" value={template.status} />}
                  </TableCell>
                  <ActionsCell>
                    <TemplateActions
                      workspaceId={workspaceId}
                      template={template}
                      accounts={connected}
                      manager={manager}
                      editable={editable}
                      onSent={() => {
                        setSent((current) => new Map(current).set(template.version_id, Date.now()));
                      }}
                    />
                  </ActionsCell>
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
    </Section>
  );
}

/**
 * One visible action per row: sending a draft when that is possible, otherwise viewing it.
 * Everything else sits behind "…" and opens its dialog from there.
 */
function TemplateActions({
  workspaceId,
  template,
  accounts,
  manager,
  editable,
  onSent,
}: {
  workspaceId: string;
  template: Template;
  accounts: Account[];
  manager: boolean;
  editable: boolean;
  onSent: () => void;
}) {
  const more = useRef<HTMLButtonElement>(null);
  const [dialog, setDialog] = useState<'view' | 'edit' | 'archive' | null>(null);
  const close = (open: boolean) => {
    if (!open) setDialog(null);
  };
  const sendable = editable && template.status === 'DRAFT';
  const archivable = manager && template.status !== 'ARCHIVED';
  return (
    <div className="inline-flex items-center gap-1">
      {sendable ? (
        <SubmitTemplate workspaceId={workspaceId} template={template} onSent={onSent} />
      ) : (
        <TemplatePreview template={template} />
      )}
      {(sendable || editable || archivable) && (
        <Menu modal={false}>
          <MoreActions ref={more} label={`Tindakan lain untuk ${template.name}`} />
          <MenuContent>
            {sendable && (
              <MenuItem
                onSelect={() => {
                  setDialog('view');
                }}
              >
                <Eye className="size-4" aria-hidden />
                Lihat
              </MenuItem>
            )}
            {editable && (
              <MenuItem
                onSelect={() => {
                  setDialog('edit');
                }}
              >
                <Pencil className="size-4" aria-hidden />
                Ubah
              </MenuItem>
            )}
            {archivable && (
              <MenuItem
                danger
                onSelect={() => {
                  setDialog('archive');
                }}
              >
                <Archive className="size-4" aria-hidden />
                Arsipkan
              </MenuItem>
            )}
          </MenuContent>
        </Menu>
      )}
      {sendable && (
        <TemplatePreview
          template={template}
          open={dialog === 'view'}
          onOpenChange={close}
          returnFocus={more}
        />
      )}
      {editable && (
        <TemplateForm
          workspaceId={workspaceId}
          accounts={accounts}
          template={template}
          open={dialog === 'edit'}
          onOpenChange={close}
          returnFocus={more}
        />
      )}
      {archivable && (
        <ArchiveTemplate
          workspaceId={workspaceId}
          template={template}
          open={dialog === 'archive'}
          onOpenChange={close}
          returnFocus={more}
        />
      )}
    </div>
  );
}

function TemplatePreview({ template, ...opened }: { template: Template } & Opened) {
  const [open, setOpen, controlled] = useOpened(opened);
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      {!controlled && (
        <DialogTrigger asChild>
          <Button variant="secondary" size="sm">
            Lihat
          </Button>
        </DialogTrigger>
      )}
      <DialogContent returnFocus={opened.returnFocus} aria-describedby={undefined}>
        <DialogHeader>
          <DialogTitle>{template.name}</DialogTitle>
        </DialogHeader>
        <p className="flex flex-wrap items-center gap-2">
          <StatusBadge kind="template" value={template.status} />
          <span className="text-muted">{statusDetail('template', template.status)}</span>
        </p>
        <p className="mt-2 whitespace-pre-wrap rounded-sm border border-line-soft p-3">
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
  ...opened
}: {
  workspaceId: string;
  accounts: Account[];
  template?: Template;
} & Opened) {
  const [open, setOpen, controlled] = useOpened(opened);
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
      {!controlled && (
        <DialogTrigger asChild>
          <Button variant={editing ? 'secondary' : 'primary'} disabled={!editing && !accounts[0]}>
            {editing ? 'Ubah' : 'Buat template'}
          </Button>
        </DialogTrigger>
      )}
      <DialogContent returnFocus={opened.returnFocus} aria-describedby={undefined}>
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
          <Textarea
            label="Isi pesan"
            name="body"
            required
            rows={4}
            maxLength={1024}
            defaultValue={template ? bodyText(template) : ''}
            hint="Gunakan {{1}} untuk bagian yang diisi saat pengiriman."
          />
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
        <Button size="sm">Kirim ke penyedia</Button>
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

function ArchiveTemplate({
  workspaceId,
  template,
  ...opened
}: { workspaceId: string; template: Template } & Opened) {
  const [open, setOpen, controlled] = useOpened(opened);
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
      {!controlled && (
        <DialogTrigger asChild>
          <Button variant="danger">Arsipkan</Button>
        </DialogTrigger>
      )}
      <DialogContent returnFocus={opened.returnFocus} aria-describedby={undefined}>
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
