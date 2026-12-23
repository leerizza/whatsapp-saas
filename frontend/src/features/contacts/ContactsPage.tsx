import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router';
import {
  Dialog,
  DialogContent,
  DialogDescription,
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
import { StatusBadge, statusText } from '../../components/status';
import { Button, Field, Section, Select, Status, buttonClass } from '../../components/ui';
import { Menu, MenuContent, MenuItem, MoreActions } from '../../components/menu';
import { Archive, FileUp, Pencil, Trash2 } from 'lucide-react';
import { api, messageOf, unwrap, workspaceHeader } from '../../lib/api';
import { text, useSubmit } from '../auth/useSubmit';
import { ROLE_NAMES, selectedWorkspace, workspaceQuery } from '../workspaces/queries';
import {
  CONSENT_SCOPES,
  consentQuery,
  contactQuery,
  contactsQuery,
  formatMoment,
  groupMembersQuery,
  groupsQuery,
  SCOPE_NAMES,
  withKey,
  type Contact,
  type ContactFilters,
  type Group,
} from './queries';
import { PageHeader } from '../../components/page';

const READERS = new Set(['OWNER', 'ADMIN', 'OPERATOR']);
const MANAGERS = new Set(['OWNER', 'ADMIN']);

export function ContactsPage() {
  const id = selectedWorkspace();
  return (
    <>
      <PageHeader
        title="Kontak"
        description="Menambahkan kontak tidak berarti pelanggan setuju menerima pesan. Persetujuan dicatat terpisah."
      />
      {id ? (
        <Contacts workspaceId={id} />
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

function Contacts({ workspaceId }: { workspaceId: string }) {
  const workspace = useQuery(workspaceQuery(workspaceId));
  if (workspace.isPending) return <Loading />;
  if (workspace.isError)
    return (
      <ErrorState error={messageOf(workspace.error)} onRetry={() => void workspace.refetch()} />
    );
  const { role, timezone } = workspace.data;
  if (!READERS.has(role)) {
    return (
      <p>
        Peran Anda: {ROLE_NAMES[role]}. Kontak hanya dapat dilihat oleh pemilik, admin dan operator.
      </p>
    );
  }
  const manager = MANAGERS.has(role);
  return (
    <>
      <ContactList workspaceId={workspaceId} manager={manager} timezone={timezone} role={role} />
      <Groups workspaceId={workspaceId} manager={manager} />
    </>
  );
}

function ContactList({
  workspaceId,
  manager,
  timezone,
  role,
}: {
  workspaceId: string;
  manager: boolean;
  timezone: string;
  role: string;
}) {
  const [filters, setFilters] = useState<ContactFilters>({ status: 'ACTIVE' });
  const groups = useInfiniteQuery(groupsQuery(workspaceId));
  const contacts = useInfiniteQuery(contactsQuery(workspaceId, filters));
  const items = contacts.data?.pages.flatMap((page) => page.items) ?? [];
  const groupOptions = groups.data?.pages.flatMap((page) => page.items) ?? [];

  function change(part: Partial<ContactFilters>) {
    setFilters((current) => ({ ...current, ...part }));
  }

  return (
    <Section
      title="Daftar kontak"
      actions={
        manager && (
          <>
            <Link className={buttonClass({ variant: 'secondary' })} to="/contacts/import">
              <FileUp aria-hidden className="size-4 shrink-0" />
              Impor kontak
            </Link>
            <ContactForm workspaceId={workspaceId} />
          </>
        )
      }
    >
      <div className="flex flex-wrap items-end gap-3">
        <div className="min-w-48 flex-1">
          <Field
            label="Cari"
            type="search"
            defaultValue={filters.q ?? ''}
            placeholder="Nama, nomor atau referensi"
            onChange={(event) => {
              change({ q: event.currentTarget.value });
            }}
          />
        </div>
        <Select
          label="Grup"
          value={filters.group_id ?? ''}
          onChange={(event) => {
            change({ group_id: event.currentTarget.value });
          }}
          options={[['', 'Semua grup'], ...groupOptions.map((g) => [g.id, g.name] as const)]}
        />
        <Select
          label="Persetujuan"
          value={filters.consent ?? ''}
          onChange={(event) => {
            change({
              consent: (event.currentTarget.value || undefined) as Contact['consent_status'],
            });
          }}
          options={[
            ['', 'Semua status'],
            ['GRANTED', statusText('consent', 'GRANTED')],
            ['REVOKED', statusText('consent', 'REVOKED')],
            ['UNKNOWN', statusText('consent', 'UNKNOWN')],
          ]}
        />
        <Select
          label="Arsip"
          value={filters.status ?? 'ACTIVE'}
          onChange={(event) => {
            change({ status: event.currentTarget.value as Contact['status'] });
          }}
          options={[
            ['ACTIVE', 'Aktif'],
            ['ARCHIVED', 'Diarsipkan'],
          ]}
        />
      </div>

      {contacts.isPending && <Loading>Memuat kontak…</Loading>}
      {contacts.isError && (
        <ErrorState error={messageOf(contacts.error)} onRetry={() => void contacts.refetch()} />
      )}
      {contacts.isSuccess && items.length === 0 && (
        <Empty>Belum ada kontak yang cocok dengan penyaring ini.</Empty>
      )}
      {items.length > 0 && (
        <Table>
          <TableCaption>Kontak dalam workspace ini</TableCaption>
          <TableHeader>
            <TableRow>
              <TableHead>Nama</TableHead>
              <TableHead>Nomor</TableHead>
              <TableHead>Persetujuan</TableHead>
              <TableHead>Label</TableHead>
              <TableHead>Diperbarui</TableHead>
              <ActionsHead />
            </TableRow>
          </TableHeader>
          <TableBody>
            {items.map((contact) => (
              <TableRow key={contact.id}>
                <TableCell className="min-w-40 font-medium">{contact.full_name}</TableCell>
                <TableCell className="whitespace-nowrap tabular-nums">
                  {contact.phone_number ?? 'Tanpa nomor'}
                </TableCell>
                <TableCell>
                  <StatusBadge kind="consent" value={contact.consent_status} />
                </TableCell>
                <TableCell>{contact.tags.join(', ') || '—'}</TableCell>
                <TableCell className="whitespace-nowrap text-muted tabular-nums">
                  {formatMoment(contact.updated_at, timezone)}
                </TableCell>
                <ActionsCell>
                  <ContactActions
                    workspaceId={workspaceId}
                    contact={contact}
                    manager={manager}
                    role={role}
                    timezone={timezone}
                  />
                </ActionsCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      )}
      {contacts.hasNextPage && (
        <Button variant="secondary" onClick={() => void contacts.fetchNextPage()}>
          Muat lebih banyak
        </Button>
      )}
    </Section>
  );
}

/** One visible action per row; the rest sit behind "…" and open their dialogs from there. */
function ContactActions({
  workspaceId,
  contact,
  manager,
  role,
  timezone,
}: {
  workspaceId: string;
  contact: Contact;
  manager: boolean;
  role: string;
  timezone: string;
}) {
  const more = useRef<HTMLButtonElement>(null);
  const [dialog, setDialog] = useState<'edit' | 'archive' | null>(null);
  const close = (open: boolean) => {
    if (!open) setDialog(null);
  };
  const active = contact.status === 'ACTIVE';
  return (
    <div className="inline-flex items-center gap-1">
      <ConsentPanel
        workspaceId={workspaceId}
        contact={contact}
        manager={manager}
        role={role}
        timezone={timezone}
      />
      {manager && (
        <>
          <Menu modal={false}>
            <MoreActions ref={more} label={`Tindakan lain untuk ${contact.full_name}`} />
            <MenuContent>
              <MenuItem
                onSelect={() => {
                  setDialog('edit');
                }}
              >
                <Pencil className="size-4" aria-hidden />
                Ubah
              </MenuItem>
              {active && (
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
          <ContactForm
            workspaceId={workspaceId}
            contact={contact}
            open={dialog === 'edit'}
            onOpenChange={close}
            returnFocus={more}
          />
          {active && (
            <ArchiveContact
              workspaceId={workspaceId}
              contact={contact}
              open={dialog === 'archive'}
              onOpenChange={close}
              returnFocus={more}
            />
          )}
        </>
      )}
    </div>
  );
}

function ContactForm({
  workspaceId,
  contact,
  ...opened
}: { workspaceId: string; contact?: Contact } & Opened) {
  const [open, setOpen, controlled] = useOpened(opened);
  const editing = contact !== undefined;
  // The form is filled from the same read that gave the revision. Filling it from the list
  // would let an older list overwrite a newer contact under a fresh revision (D18).
  const current = useQuery({
    ...contactQuery(workspaceId, contact?.id ?? ''),
    enabled: open && editing,
    gcTime: 0,
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
  });

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      {!controlled && (
        <DialogTrigger asChild>
          <Button variant={editing ? 'secondary' : 'primary'}>
            {editing ? 'Ubah' : 'Tambah kontak'}
          </Button>
        </DialogTrigger>
      )}
      <DialogContent returnFocus={opened.returnFocus} aria-describedby={undefined}>
        <DialogHeader>
          <DialogTitle>{editing ? 'Ubah kontak' : 'Kontak baru'}</DialogTitle>
        </DialogHeader>
        {editing && current.isFetching && <Loading>Memuat kontak…</Loading>}
        {editing && !current.isFetching && current.isError && (
          <Status error={messageOf(current.error)} />
        )}
        {(!editing || (current.isSuccess && !current.isFetching)) && (
          <ContactFields
            workspaceId={workspaceId}
            saved={editing ? current.data : undefined}
            onClose={() => {
              setOpen(false);
            }}
          />
        )}
      </DialogContent>
    </Dialog>
  );
}

function ContactFields({
  workspaceId,
  saved,
  onClose,
}: {
  workspaceId: string;
  saved: { contact: Contact; revision: string } | undefined;
  onClose: () => void;
}) {
  const queryClient = useQueryClient();
  const contact = saved?.contact;

  const { busy, error, onSubmit } = useSubmit(async (form) => {
    const phone = text(form, 'phone_number');
    const body = {
      full_name: text(form, 'full_name'),
      // Sent empty as null, so that a reference can also be removed.
      external_reference: text(form, 'external_reference') || null,
      tags: text(form, 'tags')
        .split(',')
        .map((tag) => tag.trim())
        .filter(Boolean),
    };
    if (saved) {
      unwrap(
        await api.PATCH('/api/v1/contacts/{id}', {
          params: {
            path: { id: saved.contact.id },
            header: { ...workspaceHeader(workspaceId), 'If-Match': saved.revision },
          },
          // A contact the provider knows without a number keeps that.
          body: phone ? { ...body, phone_number: phone } : body,
        }),
      );
    } else {
      unwrap(
        await api.POST('/api/v1/contacts', {
          params: { header: withKey(workspaceId) },
          body: { ...body, phone_number: phone },
        }),
      );
    }
    await queryClient.invalidateQueries({ queryKey: ['workspace', workspaceId, 'contacts'] });
    onClose();
    return undefined;
  });

  return (
    <form onSubmit={onSubmit} className="space-y-4">
      <Field
        label="Nama lengkap"
        name="full_name"
        required
        maxLength={150}
        defaultValue={contact?.full_name ?? ''}
      />
      <Field
        label="Nomor WhatsApp"
        name="phone_number"
        required={!contact || contact.phone_number !== null}
        placeholder="+6281200000001"
        hint="Format internasional, diawali tanda plus."
        defaultValue={contact?.phone_number ?? ''}
      />
      <Field
        label="Referensi internal"
        name="external_reference"
        maxLength={128}
        hint="Opsional, misalnya nomor pelanggan."
        defaultValue={contact?.external_reference ?? ''}
      />
      <Field
        label="Label"
        name="tags"
        hint="Pisahkan dengan koma."
        defaultValue={contact?.tags.join(', ') ?? ''}
      />
      <Status error={error} />
      <DialogFooter>
        <Button variant="secondary" onClick={onClose}>
          Batal
        </Button>
        <Button type="submit" disabled={busy}>
          {busy ? 'Menyimpan…' : 'Simpan'}
        </Button>
      </DialogFooter>
    </form>
  );
}

function ArchiveContact({
  workspaceId,
  contact,
  ...opened
}: { workspaceId: string; contact: Contact } & Opened) {
  const [open, setOpen, controlled] = useOpened(opened);
  const queryClient = useQueryClient();
  const archive = useMutation({
    mutationFn: async () =>
      unwrap(
        await api.DELETE('/api/v1/contacts/{id}', {
          params: { path: { id: contact.id }, header: workspaceHeader(workspaceId) },
        }),
      ),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ['workspace', workspaceId, 'contacts'] });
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
      <DialogContent returnFocus={opened.returnFocus}>
        <DialogHeader>
          <DialogTitle>Arsipkan {contact.full_name}?</DialogTitle>
          <DialogDescription>
            Kontak disembunyikan dari daftar aktif. Riwayat dan catatan persetujuan tetap tersimpan.
          </DialogDescription>
        </DialogHeader>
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

function ConsentPanel({
  workspaceId,
  contact,
  manager,
  role,
  timezone,
}: {
  workspaceId: string;
  contact: Contact;
  manager: boolean;
  role: string;
  timezone: string;
}) {
  const [open, setOpen] = useState(false);
  const queryClient = useQueryClient();
  // Only owners and admins may read the history; an operator sees the opt-out form alone.
  const history = useInfiniteQuery({
    ...consentQuery(workspaceId, contact.id),
    enabled: open && manager,
  });
  const events = history.data?.pages.flatMap((page) => page.items) ?? [];

  async function done() {
    await queryClient.invalidateQueries({ queryKey: ['workspace', workspaceId, 'contacts'] });
    await queryClient.invalidateQueries({
      queryKey: ['workspace', workspaceId, 'contact', contact.id, 'consent'],
    });
  }

  const grant = useSubmit(async (form) => {
    unwrap(
      await api.POST('/api/v1/contacts/{id}/consent', {
        params: { path: { id: contact.id }, header: withKey(workspaceId) },
        body: {
          scope: text(form, 'scope') as (typeof CONSENT_SCOPES)[number][0],
          source: text(form, 'source'),
          evidence_ref: text(form, 'evidence_ref'),
          occurred_at: new Date().toISOString(),
        },
      }),
    );
    await done();
    return undefined;
  });

  const optOut = useSubmit(async (form) => {
    unwrap(
      await api.POST('/api/v1/contacts/{id}/opt-out', {
        params: { path: { id: contact.id }, header: withKey(workspaceId) },
        body: { source: text(form, 'source'), occurred_at: new Date().toISOString() },
      }),
    );
    await done();
    return undefined;
  });

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button variant="secondary" size="sm">
          Persetujuan
        </Button>
      </DialogTrigger>
      <DialogContent aria-describedby={undefined}>
        <DialogHeader>
          <DialogTitle>Persetujuan {contact.full_name}</DialogTitle>
        </DialogHeader>
        <p className="flex flex-wrap items-center gap-2">
          Status sekarang: <StatusBadge kind="consent" value={contact.consent_status} />
        </p>

        {manager && (
          <form onSubmit={grant.onSubmit} className="mt-4 space-y-3 border-t border-line-soft pt-4">
            <h3 className="font-medium">Catat persetujuan</h3>
            <Select label="Keperluan" name="scope" options={CONSENT_SCOPES} />
            <Field
              label="Sumber"
              name="source"
              required
              maxLength={80}
              hint="Misalnya: formulir pendaftaran"
            />
            <Field
              label="Bukti"
              name="evidence_ref"
              required
              maxLength={256}
              hint="Rujukan berkas atau nomor tanda terima. Bukti wajib; label keperluan saja tidak cukup."
            />
            <Status error={grant.error} />
            <Button type="submit" disabled={grant.busy}>
              {grant.busy ? 'Menyimpan…' : 'Catat persetujuan'}
            </Button>
          </form>
        )}

        <form onSubmit={optOut.onSubmit} className="mt-4 space-y-3 border-t border-line-soft pt-4">
          <h3 className="font-medium">Catat penolakan (opt-out)</h3>
          <p className="text-muted">
            Penolakan berlaku untuk semua keperluan dan tidak dapat dibatalkan.
          </p>
          <Field label="Sumber" name="source" required maxLength={80} hint="Misalnya: telepon" />
          <Status error={optOut.error} />
          <Button type="submit" variant="danger" disabled={optOut.busy}>
            {optOut.busy ? 'Menyimpan…' : 'Catat penolakan'}
          </Button>
        </form>

        {manager ? (
          <div className="mt-4 border-t border-line-soft pt-4">
            <h3 className="font-medium">Riwayat</h3>
            {history.isPending && <Loading>Memuat riwayat…</Loading>}
            {history.isError && (
              <ErrorState error={messageOf(history.error)} onRetry={() => void history.refetch()} />
            )}
            {history.isSuccess && events.length === 0 && <p>Belum ada catatan.</p>}
            <ul className="space-y-1">
              {events.map((event) => (
                <li key={event.id}>
                  {event.action === 'GRANTED' ? 'Setuju' : 'Menolak'} · {SCOPE_NAMES[event.scope]} ·{' '}
                  {formatMoment(event.occurred_at, timezone)} · {event.source}
                </li>
              ))}
            </ul>
            {history.hasNextPage && (
              <Button variant="secondary" onClick={() => void history.fetchNextPage()}>
                Muat lebih banyak
              </Button>
            )}
          </div>
        ) : (
          <p className="mt-4 text-muted">
            Peran Anda: {ROLE_NAMES[role as keyof typeof ROLE_NAMES]}. Riwayat persetujuan hanya
            dapat dibaca pemilik dan admin.
          </p>
        )}
      </DialogContent>
    </Dialog>
  );
}

function Groups({ workspaceId, manager }: { workspaceId: string; manager: boolean }) {
  const groups = useInfiniteQuery(groupsQuery(workspaceId));
  const items = groups.data?.pages.flatMap((page) => page.items) ?? [];
  return (
    <Section title="Grup" actions={manager && <GroupForm workspaceId={workspaceId} />}>
      {!manager && <p className="text-muted">Hanya pemilik dan admin yang dapat mengubah grup.</p>}
      {groups.isPending && <Loading>Memuat grup…</Loading>}
      {groups.isError && (
        <ErrorState error={messageOf(groups.error)} onRetry={() => void groups.refetch()} />
      )}
      {groups.isSuccess && items.length === 0 && <Empty>Belum ada grup.</Empty>}
      {items.length > 0 && (
        <ul className="divide-y divide-line-soft rounded-md border border-line-soft bg-surface">
          {items.map((group) => (
            <li key={group.id} className="flex flex-wrap items-center gap-2 px-3 py-2">
              <span className="min-w-0 flex-1">
                <span className="font-medium">{group.name}</span>
                {group.description && (
                  <span className="block text-caption text-muted">{group.description}</span>
                )}
              </span>
              {manager && <GroupActions workspaceId={workspaceId} group={group} />}
            </li>
          ))}
        </ul>
      )}
      {groups.hasNextPage && (
        <Button variant="secondary" onClick={() => void groups.fetchNextPage()}>
          Muat lebih banyak
        </Button>
      )}
    </Section>
  );
}

function GroupActions({ workspaceId, group }: { workspaceId: string; group: Group }) {
  const more = useRef<HTMLButtonElement>(null);
  const [dialog, setDialog] = useState<'edit' | 'delete' | null>(null);
  const close = (open: boolean) => {
    if (!open) setDialog(null);
  };
  return (
    <div className="inline-flex items-center gap-1">
      <GroupMembers workspaceId={workspaceId} group={group} />
      <Menu modal={false}>
        <MoreActions ref={more} label={`Tindakan lain untuk grup ${group.name}`} />
        <MenuContent>
          <MenuItem
            onSelect={() => {
              setDialog('edit');
            }}
          >
            <Pencil className="size-4" aria-hidden />
            Ubah
          </MenuItem>
          <MenuItem
            danger
            onSelect={() => {
              setDialog('delete');
            }}
          >
            <Trash2 className="size-4" aria-hidden />
            Hapus
          </MenuItem>
        </MenuContent>
      </Menu>
      <GroupForm
        workspaceId={workspaceId}
        group={group}
        open={dialog === 'edit'}
        onOpenChange={close}
        returnFocus={more}
      />
      <DeleteGroup
        workspaceId={workspaceId}
        group={group}
        open={dialog === 'delete'}
        onOpenChange={close}
        returnFocus={more}
      />
    </div>
  );
}

function GroupForm({
  workspaceId,
  group,
  ...opened
}: { workspaceId: string; group?: Group } & Opened) {
  const [open, setOpen, controlled] = useOpened(opened);
  const editing = group !== undefined;
  const queryClient = useQueryClient();
  const { busy, error, onSubmit } = useSubmit(async (form) => {
    const body = {
      name: text(form, 'name'),
      ...(text(form, 'description') ? { description: text(form, 'description') } : {}),
    };
    if (editing) {
      unwrap(
        await api.PATCH('/api/v1/contact-groups/{id}', {
          params: { path: { id: group.id }, header: workspaceHeader(workspaceId) },
          body,
        }),
      );
    } else {
      unwrap(
        await api.POST('/api/v1/contact-groups', {
          params: { header: withKey(workspaceId) },
          body,
        }),
      );
    }
    await queryClient.invalidateQueries({ queryKey: ['workspace', workspaceId, 'groups'] });
    setOpen(false);
    return undefined;
  });

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      {!controlled && (
        <DialogTrigger asChild>
          <Button variant={editing ? 'secondary' : 'primary'}>
            {editing ? 'Ubah' : 'Tambah grup'}
          </Button>
        </DialogTrigger>
      )}
      <DialogContent returnFocus={opened.returnFocus} aria-describedby={undefined}>
        <DialogHeader>
          <DialogTitle>{editing ? 'Ubah grup' : 'Grup baru'}</DialogTitle>
        </DialogHeader>
        <form onSubmit={onSubmit} className="space-y-4">
          <Field
            label="Nama"
            name="name"
            required
            maxLength={120}
            defaultValue={group?.name ?? ''}
          />
          <Field
            label="Keterangan"
            name="description"
            maxLength={500}
            defaultValue={group?.description ?? ''}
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
              {busy ? 'Menyimpan…' : 'Simpan'}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

function DeleteGroup({
  workspaceId,
  group,
  ...opened
}: { workspaceId: string; group: Group } & Opened) {
  const [open, setOpen, controlled] = useOpened(opened);
  const queryClient = useQueryClient();
  const remove = useMutation({
    mutationFn: async () =>
      unwrap(
        await api.DELETE('/api/v1/contact-groups/{id}', {
          params: { path: { id: group.id }, header: workspaceHeader(workspaceId) },
        }),
      ),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ['workspace', workspaceId, 'groups'] });
      setOpen(false);
    },
  });

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      {!controlled && (
        <DialogTrigger asChild>
          <Button variant="danger">Hapus</Button>
        </DialogTrigger>
      )}
      <DialogContent returnFocus={opened.returnFocus}>
        <DialogHeader>
          <DialogTitle>Hapus grup {group.name}?</DialogTitle>
          <DialogDescription>
            Hanya keanggotaan grup yang dihapus. Kontak, persetujuan dan riwayatnya tetap ada.
          </DialogDescription>
        </DialogHeader>
        <Status error={remove.isError ? messageOf(remove.error) : undefined} />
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
            disabled={remove.isPending}
            onClick={() => {
              remove.mutate();
            }}
          >
            {remove.isPending ? 'Menghapus…' : 'Hapus'}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

/**
 * Membership is replaced as a whole, so every current member is loaded before the form can
 * be saved. Saving a partial list would silently drop the members that were never loaded.
 */
function GroupMembers({ workspaceId, group }: { workspaceId: string; group: Group }) {
  const [open, setOpen] = useState(false);
  // Only the changes are kept; membership itself comes from the server.
  const [changed, setChanged] = useState<Map<string, boolean>>(new Map());
  const queryClient = useQueryClient();
  const members = useInfiniteQuery({ ...groupMembersQuery(workspaceId, group.id), enabled: open });
  const contacts = useInfiniteQuery({
    ...contactsQuery(workspaceId, { status: 'ACTIVE' }),
    enabled: open,
  });
  const { hasNextPage, isFetchingNextPage, fetchNextPage } = members;
  const loaded = members.isSuccess && !hasNextPage;
  const current = members.data?.pages.flatMap((page) => page.items) ?? [];
  const choices = contacts.data?.pages.flatMap((page) => page.items) ?? [];
  const isMember = (id: string) => current.some((member) => member.id === id);
  const selected = (id: string) => changed.get(id) ?? isMember(id);
  const chosen = [
    ...new Set([...current, ...choices].filter((contact) => selected(contact.id)).map((c) => c.id)),
  ];

  // Every page of members is read before saving, because a save replaces the whole list.
  useEffect(() => {
    if (open && hasNextPage && !isFetchingNextPage) void fetchNextPage();
  }, [open, hasNextPage, isFetchingNextPage, fetchNextPage]);

  function toggle(id: string) {
    setChanged((previous) => new Map(previous).set(id, !selected(id)));
  }

  const save = useMutation({
    mutationFn: async () =>
      unwrap(
        await api.PUT('/api/v1/contact-groups/{id}/members', {
          params: { path: { id: group.id }, header: withKey(workspaceId) },
          body: { contact_ids: chosen },
        }),
      ),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ['workspace', workspaceId] });
      setOpen(false);
      setChanged(new Map());
    },
  });

  // Members outside the page of contacts shown stay selected and are kept on save.
  const hidden = current.filter(
    (member) => !choices.some((choice) => choice.id === member.id) && selected(member.id),
  );

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        setOpen(next);
        if (!next) setChanged(new Map());
      }}
    >
      <DialogTrigger asChild>
        <Button variant="secondary" size="sm">
          Anggota
        </Button>
      </DialogTrigger>
      <DialogContent aria-describedby={undefined}>
        <DialogHeader>
          <DialogTitle>Anggota grup {group.name}</DialogTitle>
        </DialogHeader>
        {(members.isPending || !loaded) && <Loading>Memuat anggota…</Loading>}
        {members.isError && (
          <ErrorState error={messageOf(members.error)} onRetry={() => void members.refetch()} />
        )}
        {contacts.isError && (
          <ErrorState error={messageOf(contacts.error)} onRetry={() => void contacts.refetch()} />
        )}
        {loaded && (
          <fieldset className="space-y-2">
            <legend className="sr-only">Pilih kontak</legend>
            {choices.map((contact) => (
              <label key={contact.id} className="flex items-center gap-2">
                <input
                  type="checkbox"
                  checked={selected(contact.id)}
                  onChange={() => {
                    toggle(contact.id);
                  }}
                />
                <span>
                  {contact.full_name} · {contact.phone_number ?? 'Tanpa nomor'}
                </span>
              </label>
            ))}
            {contacts.hasNextPage && (
              <Button variant="secondary" onClick={() => void contacts.fetchNextPage()}>
                Muat kontak lain
              </Button>
            )}
            {hidden.length > 0 && (
              <p className="text-muted">
                {hidden.length} anggota tidak tampil di halaman ini dan tetap menjadi anggota.
              </p>
            )}
          </fieldset>
        )}
        <Status error={save.isError ? messageOf(save.error) : undefined} />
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
            disabled={!loaded || save.isPending}
            onClick={() => {
              save.mutate();
            }}
          >
            {save.isPending ? 'Menyimpan…' : 'Simpan anggota'}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
