import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Check } from 'lucide-react';
import { useId, useState, type ReactNode } from 'react';
import { Link, Navigate, useNavigate, useParams } from 'react-router';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '../../components/dialog';
import { PageHeader } from '../../components/page';
import { ErrorState, Loading } from '../../components/states';
import { Badge, StatusBadge } from '../../components/status';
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
import { cn } from '../../lib/utils';
import { text, useSubmit } from '../auth/useSubmit';
import { groupsQuery, withKey } from '../contacts/queries';
import { accountsQuery } from '../integrations/queries';
import { bodyText, templatesQuery, type Template } from '../templates/queries';
import { ROLE_NAMES, selectedWorkspace, workspaceQuery } from '../workspaces/queries';
import {
  campaignQuery,
  categoryFor,
  codeText,
  confirm,
  control,
  EXCLUSION_NAMES,
  EXCLUSIONS,
  formatMoney,
  inputOf,
  MANAGERS,
  placeholders,
  PURPOSES,
  READERS,
  renderQuery,
  schedule,
  STEPS,
  validate,
  zonedToUtc,
  type Campaign,
  type CampaignInput,
  type Preview,
  type Purpose,
  type Step,
} from './queries';

type Context = { workspaceId: string; role: string; timezone: string };

export function CampaignWizard() {
  const workspaceId = selectedWorkspace();
  if (!workspaceId) return <Navigate to="/workspaces" replace />;
  return <Wizard workspaceId={workspaceId} />;
}

function Wizard({ workspaceId }: { workspaceId: string }) {
  const { id, step = 'informasi' } = useParams();
  const workspace = useQuery(workspaceQuery(workspaceId));
  const campaign = useQuery({
    ...campaignQuery(workspaceId, id ?? ''),
    enabled: id !== undefined,
  });
  if (workspace.isPending || (id && campaign.isPending)) return <Loading />;
  if (workspace.isError)
    return (
      <ErrorState error={messageOf(workspace.error)} onRetry={() => void workspace.refetch()} />
    );
  if (campaign.isError)
    return <ErrorState error={messageOf(campaign.error)} onRetry={() => void campaign.refetch()} />;
  const { role, timezone } = workspace.data;
  if (!READERS.has(role)) {
    return (
      <>
        <PageHeader title="Kampanye baru" />
        <p>
          Peran Anda: {ROLE_NAMES[role]}. Kampanye hanya dapat dibuat oleh pemilik, admin dan
          operator.
        </p>
      </>
    );
  }
  const current = campaign.data;
  if (!STEPS.some(([name]) => name === step)) return <Navigate to="informasi" replace />;
  // A confirmed campaign has only its last step left; a launched one has its own page.
  if (current && current.status !== 'DRAFT' && current.status !== 'READY')
    return <Navigate to={`/campaigns/${current.id}`} replace />;
  if (current?.status === 'READY' && step !== 'kirim')
    return <Navigate to={`/campaigns/${current.id}/edit/kirim`} replace />;
  const context = { workspaceId, role, timezone };
  return (
    <>
      <PageHeader
        title={current ? current.name : 'Kampanye baru'}
        description={
          <Link className="text-accent underline" to="/campaigns">
            Kembali ke daftar kampanye
          </Link>
        }
      />
      <Steps current={step as Step} campaign={current} />
      {step === 'informasi' && <Information context={context} campaign={current} />}
      {current && step === 'penerima' && <Recipients context={context} campaign={current} />}
      {current && step === 'template' && <Variables context={context} campaign={current} />}
      {current && step === 'pratinjau' && <PreviewStep context={context} campaign={current} />}
      {current && step === 'kirim' && <Send context={context} campaign={current} />}
    </>
  );
}

function Steps({ current, campaign }: { current: Step; campaign: Campaign | undefined }) {
  const index = STEPS.findIndex(([name]) => name === current);
  return (
    <nav aria-label="Langkah kampanye">
      <ol className="flex flex-wrap gap-2">
        {STEPS.map(([name, label], position) => {
          const here = name === current;
          // Steps open once the draft exists; a confirmed campaign only sends.
          const open = campaign !== undefined && (campaign.status === 'DRAFT' || name === 'kirim');
          const content = (
            <>
              <span
                className={cn(
                  'inline-flex size-5 items-center justify-center rounded-full border text-caption',
                  here ? 'border-accent bg-accent text-on-accent' : 'border-line',
                )}
                aria-hidden
              >
                {position < index ? <Check className="size-3" /> : position + 1}
              </span>
              {label}
            </>
          );
          return (
            <li key={name}>
              {open && !here ? (
                <Link
                  to={`/campaigns/${campaign.id}/edit/${name}`}
                  className="flex items-center gap-1.5 rounded-sm px-2 py-1 hover:bg-page"
                >
                  {content}
                </Link>
              ) : (
                <span
                  aria-current={here ? 'step' : undefined}
                  className={cn(
                    'flex items-center gap-1.5 rounded-sm px-2 py-1',
                    here ? 'font-semibold text-accent' : 'text-muted',
                  )}
                >
                  {content}
                </span>
              )}
            </li>
          );
        })}
      </ol>
    </nav>
  );
}

/** Saves the whole draft; the server raises the revision and drops a stale preview. */
function useSave(context: Context, campaign: Campaign | undefined) {
  const queryClient = useQueryClient();
  return async (changes: Partial<CampaignInput>) => {
    const { workspaceId } = context;
    const saved = campaign
      ? unwrap(
          await api.PATCH('/api/v1/campaigns/{id}', {
            params: { path: { id: campaign.id }, header: workspaceHeader(workspaceId) },
            body: { ...inputOf(campaign), ...changes },
          }),
        )
      : unwrap(
          await api.POST('/api/v1/campaigns', {
            params: { header: withKey(workspaceId) },
            body: {
              ...inputOf({ id: '', name: '', status: 'DRAFT', revision: 1 }),
              ...changes,
            },
          }),
        );
    queryClient.setQueryData(campaignQuery(workspaceId, saved.id).queryKey, saved);
    await queryClient.invalidateQueries({ queryKey: ['workspace', workspaceId, 'campaigns'] });
    return saved;
  };
}

function StepActions({
  busy,
  back,
  submitLabel = 'Simpan dan lanjutkan',
}: {
  busy: boolean;
  back?: string | undefined;
  submitLabel?: string;
}) {
  return (
    <div className="flex flex-wrap gap-2">
      {back && (
        <Link className="rounded-sm border border-line px-3 py-2" to={back}>
          Kembali
        </Link>
      )}
      <Button type="submit" disabled={busy}>
        {busy ? 'Menyimpan…' : submitLabel}
      </Button>
    </div>
  );
}

function useAll<T>(query: { data?: { pages: { items: T[] }[] } | undefined }): T[] {
  return query.data?.pages.flatMap((page) => page.items) ?? [];
}

// Step 1 ------------------------------------------------------------------------------

function Information({ context, campaign }: { context: Context; campaign: Campaign | undefined }) {
  const navigate = useNavigate();
  const save = useSave(context, campaign);
  const accounts = useAll(useInfiniteQuery(accountsQuery(context.workspaceId))).filter(
    (account) => account.status === 'CONNECTED',
  );
  const templates = useAll(useInfiniteQuery(templatesQuery(context.workspaceId)));
  const [purpose, setPurpose] = useState<Purpose>(campaign?.purpose ?? 'APPOINTMENT');
  const [accountId, setAccountId] = useState(campaign?.account_id ?? accounts[0]?.id ?? '');
  const chosenAccount = accountId || accounts[0]?.id || '';
  // D29: only approved templates of this account whose category fits the purpose.
  const usable = templates.filter(
    (template) =>
      template.account_id === chosenAccount &&
      template.status === 'APPROVED' &&
      template.category === categoryFor(purpose),
  );
  const { busy, error, onSubmit } = useSubmit(async (form) => {
    const version = text(form, 'template');
    if (!version) return 'Pilih template yang disetujui.';
    const saved = await save({
      name: text(form, 'name').trim(),
      purpose,
      account_id: chosenAccount,
      template_version_id: version,
    });
    await navigate(`/campaigns/${saved.id}/edit/penerima`);
    return undefined;
  });
  return (
    <Card title="Informasi">
      {accounts.length === 0 ? (
        <p>
          Belum ada akun WhatsApp yang terhubung.{' '}
          <Link className="text-accent underline" to="/integrations">
            Hubungkan akun di Integrasi
          </Link>
        </p>
      ) : (
        <form onSubmit={(event) => void onSubmit(event)} className="space-y-4">
          <Field
            label="Nama kampanye"
            name="name"
            required
            maxLength={120}
            defaultValue={campaign?.name}
            hint="Hanya terlihat oleh tim Anda."
          />
          <Select
            label="Tujuan"
            name="purpose"
            value={purpose}
            options={PURPOSES.map(([value, label]) => [value, label] as const)}
            hint={
              categoryFor(purpose) === 'MARKETING'
                ? 'Memakai template kategori Pemasaran. Hanya kontak yang setuju menerima pemasaran yang dikirimi.'
                : 'Memakai template kategori Utilitas. Hanya kontak yang setuju untuk keperluan ini yang dikirimi.'
            }
            onChange={(event) => {
              setPurpose(event.target.value as Purpose);
            }}
          />
          <Select
            label="Akun WhatsApp"
            name="account"
            value={chosenAccount}
            options={accounts.map((account) => [account.id, account.label] as const)}
            onChange={(event) => {
              setAccountId(event.target.value);
            }}
          />
          {usable.length === 0 ? (
            <p role="status">
              Belum ada template disetujui untuk tujuan dan akun ini.{' '}
              <Link className="text-accent underline" to="/templates">
                Buka Template Pesan
              </Link>
            </p>
          ) : (
            <Select
              key={`${chosenAccount}-${purpose}`}
              label="Template"
              name="template"
              defaultValue={campaign?.template_version_id}
              options={usable.map(
                (template) =>
                  [template.version_id, `${template.name} (${template.language})`] as const,
              )}
              hint="Hanya template yang disetujui penyedia."
            />
          )}
          <Status error={error} />
          <StepActions busy={busy} />
        </form>
      )}
    </Card>
  );
}

// Step 2 ------------------------------------------------------------------------------

function Recipients({ context, campaign }: { context: Context; campaign: Campaign }) {
  const navigate = useNavigate();
  const save = useSave(context, campaign);
  const groups = useInfiniteQuery(groupsQuery(context.workspaceId));
  const items = useAll(groups);
  const legend = useId();
  const { busy, error, onSubmit } = useSubmit(async (form) => {
    const chosen = form.getAll('group').map(String);
    if (chosen.length === 0) return 'Pilih setidaknya satu grup.';
    await save({ group_ids: chosen });
    await navigate(`/campaigns/${campaign.id}/edit/template`);
    return undefined;
  });
  if (groups.isPending) return <Loading />;
  if (groups.isError)
    return <ErrorState error={messageOf(groups.error)} onRetry={() => void groups.refetch()} />;
  return (
    <Card title="Penerima">
      {items.length === 0 ? (
        <p>
          Belum ada grup kontak.{' '}
          <Link className="text-accent underline" to="/contacts">
            Buat grup di Kontak
          </Link>
        </p>
      ) : (
        <form onSubmit={(event) => void onSubmit(event)} className="space-y-4">
          <fieldset aria-labelledby={legend} className="space-y-2">
            <legend id={legend} className="font-medium">
              Grup kontak
            </legend>
            <p className="text-muted">
              Kontak yang ada di beberapa grup hanya dihitung sekali. Persetujuan dan penolakan
              diperiksa di langkah pratinjau.
            </p>
            {items.map((group) => (
              <label key={group.id} className="flex items-center gap-2">
                <input
                  type="checkbox"
                  name="group"
                  value={group.id}
                  defaultChecked={campaign.group_ids?.includes(group.id)}
                />
                {group.name}
              </label>
            ))}
          </fieldset>
          {groups.hasNextPage && (
            <Button variant="secondary" onClick={() => void groups.fetchNextPage()}>
              Muat grup lainnya
            </Button>
          )}
          <Status error={error} />
          <StepActions busy={busy} back={`/campaigns/${campaign.id}/edit/informasi`} />
        </form>
      )}
    </Card>
  );
}

// Step 3 ------------------------------------------------------------------------------

const SOURCES = [
  ['full_name', 'Nama lengkap kontak'],
  ['email', 'Email kontak'],
  ['external_reference', 'Referensi eksternal'],
  ['attr', 'Atribut khusus…'],
  ['text', 'Teks tetap…'],
] as const;

function kindOf(source: string | undefined): string {
  if (!source) return 'full_name';
  if (source.startsWith('attr:')) return 'attr';
  if (source.startsWith('text:')) return 'text';
  return source;
}

function useTemplate(context: Context, campaign: Campaign): Template | undefined {
  const templates = useAll(useInfiniteQuery(templatesQuery(context.workspaceId)));
  return templates.find((template) => template.version_id === campaign.template_version_id);
}

function Variables({ context, campaign }: { context: Context; campaign: Campaign }) {
  const navigate = useNavigate();
  const save = useSave(context, campaign);
  const template = useTemplate(context, campaign);
  const body = template ? bodyText(template) : '';
  const names = placeholders(body);
  const mapping = campaign.variable_mapping ?? {};
  const [kinds, setKinds] = useState<Record<string, string>>(() =>
    Object.fromEntries(names.map((name) => [name, kindOf(mapping[name])])),
  );
  const { busy, error, onSubmit } = useSubmit(async (form) => {
    const chosen: Record<string, string> = {};
    for (const name of names) {
      const kind = kinds[name] ?? kindOf(mapping[name]);
      const detail = text(form, `detail-${name}`).trim();
      if ((kind === 'attr' || kind === 'text') && !detail)
        return `Isi ${kind === 'attr' ? 'nama atribut' : 'teks'} untuk variabel {{${name}}}.`;
      chosen[name] = kind === 'attr' || kind === 'text' ? `${kind}:${detail}` : kind;
    }
    await save({ variable_mapping: chosen });
    await navigate(`/campaigns/${campaign.id}/edit/pratinjau`);
    return undefined;
  });
  if (!template) {
    return (
      <Card title="Template dan variabel">
        <p>
          Template kampanye ini tidak ditemukan atau sudah punya versi lebih baru. Pilih ulang
          template di langkah{' '}
          <Link className="text-accent underline" to={`/campaigns/${campaign.id}/edit/informasi`}>
            Informasi
          </Link>
          .
        </p>
      </Card>
    );
  }
  return (
    <Card title="Template dan variabel">
      <div className="space-y-1">
        <p className="font-medium">
          {template.name} ({template.language})
        </p>
        <p className="rounded-sm border border-line-soft bg-page p-3 whitespace-pre-wrap">{body}</p>
      </div>
      <form onSubmit={(event) => void onSubmit(event)} className="space-y-4">
        {names.length === 0 ? (
          <p>Template ini tidak memiliki variabel.</p>
        ) : (
          names.map((name) => {
            const kind = kinds[name] ?? 'full_name';
            const saved = mapping[name] ?? '';
            return (
              <div key={name} className="grid gap-2 sm:grid-cols-2">
                <Select
                  label={`Variabel {{${name}}}`}
                  value={kind}
                  options={SOURCES}
                  onChange={(event) => {
                    setKinds((all) => ({ ...all, [name]: event.target.value }));
                  }}
                />
                {(kind === 'attr' || kind === 'text') && (
                  <Field
                    label={kind === 'attr' ? 'Nama atribut' : 'Teks'}
                    name={`detail-${name}`}
                    maxLength={kind === 'attr' ? 64 : 1024}
                    defaultValue={saved.startsWith(`${kind}:`) ? saved.slice(kind.length + 1) : ''}
                    hint={
                      kind === 'attr' ? 'Seperti di kolom atribut kontak, misalnya jam.' : undefined
                    }
                  />
                )}
              </div>
            );
          })
        )}
        <Status error={error} />
        <StepActions busy={busy} back={`/campaigns/${campaign.id}/edit/penerima`} />
      </form>
    </Card>
  );
}

// Step 4 ------------------------------------------------------------------------------

function PreviewStep({ context, campaign }: { context: Context; campaign: Campaign }) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [preview, setPreview] = useState<Preview>();
  const run = useMutation({
    mutationFn: () => validate(context.workspaceId, campaign),
    onSuccess: async (result) => {
      setPreview(result);
      await queryClient.invalidateQueries({
        queryKey: campaignQuery(context.workspaceId, campaign.id).queryKey,
      });
    },
  });
  const manager = MANAGERS.has(context.role);
  // Fresh only for the revision on screen and the hash the server still holds (UAT-023).
  const fresh =
    preview !== undefined &&
    preview.revision === campaign.revision &&
    preview.preview_hash === campaign.preview_hash;
  // An expired quote is refused by the server (QUOTE_EXPIRED), which asks to validate again.
  return (
    <Card title="Pratinjau dan validasi">
      <p>
        Validasi memeriksa setiap kontak sekarang: nomor, persetujuan untuk tujuan ini, penolakan,
        data variabel dan batas frekuensi. Belum ada pesan yang dikirim.
      </p>
      <div className="flex flex-wrap gap-2">
        <Link
          className="rounded-sm border border-line px-3 py-2"
          to={`/campaigns/${campaign.id}/edit/template`}
        >
          Kembali
        </Link>
        <Button
          variant={preview ? 'secondary' : 'primary'}
          disabled={run.isPending}
          onClick={() => {
            run.mutate();
          }}
        >
          {run.isPending ? 'Memvalidasi…' : preview ? 'Validasi ulang' : 'Validasi sekarang'}
        </Button>
      </div>
      <Status error={run.isError ? messageOf(run.error) : undefined} />
      {preview && (
        <>
          <PreviewResult preview={preview} />
          <RenderedSample context={context} campaign={campaign} />
          {!fresh && (
            <p role="status" className="text-danger">
              Pratinjau ini sudah tidak berlaku. Validasi ulang sebelum mengonfirmasi.
            </p>
          )}
          {manager ? (
            <ConfirmForm
              context={context}
              campaign={campaign}
              preview={preview}
              fresh={fresh}
              onConfirmed={() => void navigate(`/campaigns/${campaign.id}/edit/kirim`)}
            />
          ) : (
            <p>
              Pemilik atau admin perlu mengonfirmasi kampanye ini. Konfirmasi mengunci penerima dan
              anggarannya.
            </p>
          )}
        </>
      )}
    </Card>
  );
}

function Count({ label, value }: { label: string; value: ReactNode }) {
  return (
    <div className="rounded-sm border border-line-soft p-3">
      <dt className="text-muted">{label}</dt>
      <dd className="text-heading font-semibold">{value}</dd>
    </div>
  );
}

function PreviewResult({ preview }: { preview: Preview }) {
  const counts = preview.exclusion_counts ?? {};
  const shown = (preview.exclusions ?? []) as { full_name?: string; reason?: string }[];
  return (
    <div className="space-y-4" aria-live="polite">
      <dl className="grid gap-2 sm:grid-cols-4">
        <Count label="Kontak di grup" value={preview.recipient_count ?? '—'} />
        <Count label="Memenuhi syarat" value={preview.eligible_count} />
        <Count label="Dikecualikan" value={preview.excluded_count} />
        <Count label="Duplikat digabung" value={preview.duplicate_count ?? 0} />
      </dl>
      <div className="space-y-1">
        <p className="font-medium">
          Estimasi biaya: {formatMoney(preview.quote.estimated_minor, preview.quote.currency)}{' '}
          {preview.quote.is_mock && <Badge tone="neutral">Tarif simulasi</Badge>}
        </p>
        <p className="text-muted">Estimasi biaya; tagihan aktual dapat berbeda.</p>
      </div>
      {preview.excluded_count > 0 && (
        <Table>
          <TableCaption>Alasan kontak dikecualikan.</TableCaption>
          <TableHeader>
            <TableRow>
              <TableHead>Alasan</TableHead>
              <TableHead>Jumlah</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {EXCLUSIONS.filter((reason) => (counts[reason] ?? 0) > 0).map((reason) => (
              <TableRow key={reason}>
                <TableCell>{EXCLUSION_NAMES[reason]}</TableCell>
                <TableCell>{counts[reason]}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      )}
      {shown.length > 0 && (
        <details>
          <summary className="cursor-pointer">Lihat kontak yang dikecualikan</summary>
          <ul className="mt-2 list-disc pl-5">
            {shown.map((item, index) => (
              <li key={index}>
                {item.full_name ?? 'Tanpa nama'}: {codeText(item.reason)}
              </li>
            ))}
          </ul>
        </details>
      )}
    </div>
  );
}

/** The server's renderer is the only one (D30), so the sample is exactly what is sent. */
function RenderedSample({ context, campaign }: { context: Context; campaign: Campaign }) {
  const rendered = useQuery(renderQuery(context.workspaceId, campaign.id, campaign.revision));
  if (rendered.isPending) return <Loading>Menyusun contoh pesan…</Loading>;
  if (rendered.isError) return <Status error={messageOf(rendered.error)} />;
  return (
    <div className="space-y-1">
      <p className="font-medium">Contoh pesan untuk satu penerima</p>
      <p className="rounded-sm border border-line-soft bg-page p-3 whitespace-pre-wrap">
        {rendered.data.body}
      </p>
      {rendered.data.missing_variables.length > 0 && (
        <p className="text-danger">
          Data kosong untuk variabel{' '}
          {rendered.data.missing_variables.map((v) => `{{${v}}}`).join(', ')}.
        </p>
      )}
    </div>
  );
}

function ConfirmForm({
  context,
  campaign,
  preview,
  fresh,
  onConfirmed,
}: {
  context: Context;
  campaign: Campaign;
  preview: Preview;
  fresh: boolean;
  onConfirmed: () => void;
}) {
  const queryClient = useQueryClient();
  const estimate = preview.quote.estimated_minor;
  const usable = fresh && preview.eligible_count > 0 && estimate !== null;
  const { busy, error, onSubmit } = useSubmit(async (form) => {
    if (estimate === null) return undefined;
    const rupiah = Number(text(form, 'budget'));
    const budget = Math.round(rupiah * 100);
    if (!Number.isFinite(budget) || budget < estimate)
      return `Anggaran paling sedikit ${formatMoney(estimate, preview.quote.currency)}.`;
    const saved = await confirm(context.workspaceId, preview, campaign.id, budget);
    queryClient.setQueryData(campaignQuery(context.workspaceId, campaign.id).queryKey, saved);
    onConfirmed();
    return undefined;
  });
  return (
    <form onSubmit={(event) => void onSubmit(event)} className="space-y-3">
      {estimate !== null && (
        <Field
          label="Anggaran kampanye (Rupiah)"
          name="budget"
          type="number"
          min={Math.ceil(estimate / 100)}
          step="1"
          defaultValue={Math.ceil(estimate / 100)}
          hint="Pengiriman berhenti bila anggaran ini habis."
        />
      )}
      <Status error={error} />
      <Button type="submit" disabled={!usable || busy}>
        {busy
          ? 'Mengonfirmasi…'
          : `Konfirmasi untuk ${preview.eligible_count} penerima (estimasi ${formatMoney(estimate, preview.quote.currency)})`}
      </Button>
      {preview.eligible_count === 0 && <p>Tidak ada penerima yang memenuhi syarat.</p>}
    </form>
  );
}

// Step 5 ------------------------------------------------------------------------------

function Send({ context, campaign }: { context: Context; campaign: Campaign }) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [asking, setAsking] = useState(false);
  const done = async (saved: Campaign) => {
    queryClient.setQueryData(campaignQuery(context.workspaceId, campaign.id).queryKey, saved);
    await queryClient.invalidateQueries({
      queryKey: ['workspace', context.workspaceId, 'campaigns'],
    });
    await navigate(`/campaigns/${campaign.id}`);
  };
  const start = useMutation({
    mutationFn: () => control(context.workspaceId, campaign, 'start'),
    onSuccess: done,
  });
  const reopen = useMutation({
    mutationFn: () => control(context.workspaceId, campaign, 'reopen'),
    onSuccess: async (saved) => {
      queryClient.setQueryData(campaignQuery(context.workspaceId, campaign.id).queryKey, saved);
      await navigate(`/campaigns/${campaign.id}/edit/informasi`);
    },
  });
  const later = useSubmit(async (form) => {
    const at = zonedToUtc(text(form, 'at'), context.timezone);
    await done(await schedule(context.workspaceId, campaign, at));
    return undefined;
  });
  if (campaign.status !== 'READY') {
    return (
      <Card title="Jadwal dan kirim">
        <p>
          Kampanye perlu divalidasi dan dikonfirmasi terlebih dahulu.{' '}
          <Link className="text-accent underline" to={`/campaigns/${campaign.id}/edit/pratinjau`}>
            Buka Pratinjau dan validasi
          </Link>
        </p>
      </Card>
    );
  }
  return (
    <Card title="Jadwal dan kirim">
      <p>
        <StatusBadge kind="campaign" value={campaign.status} /> Anggaran{' '}
        {formatMoney(campaign.budget_minor, campaign.currency)}. Penerima sudah dikunci saat
        konfirmasi; persetujuan dan penolakan tetap diperiksa lagi tepat sebelum setiap pesan.
      </p>
      <div className="flex flex-wrap gap-2">
        <Button
          onClick={() => {
            setAsking(true);
          }}
        >
          Kirim sekarang
        </Button>
        <Button
          variant="secondary"
          disabled={reopen.isPending}
          onClick={() => {
            reopen.mutate();
          }}
        >
          Ubah lagi (kembali ke draf)
        </Button>
      </div>
      <Status
        error={
          start.isError
            ? messageOf(start.error)
            : reopen.isError
              ? messageOf(reopen.error)
              : undefined
        }
      />
      <form onSubmit={(event) => void later.onSubmit(event)} className="space-y-3">
        <Field
          label="Atau jadwalkan pada"
          name="at"
          type="datetime-local"
          required
          hint={`Waktu ${context.timezone}. Pesan di jam tenang ditunda sampai jam tenang berakhir.`}
        />
        <Status error={later.error} />
        <Button type="submit" variant="secondary" disabled={later.busy}>
          {later.busy ? 'Menjadwalkan…' : 'Jadwalkan'}
        </Button>
      </form>
      <Dialog open={asking} onOpenChange={setAsking}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Kirim kampanye sekarang?</DialogTitle>
            <DialogDescription>
              Pesan mulai diproses segera. Pesan yang sudah diterima penyedia tidak dapat ditarik
              kembali.
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button
              variant="secondary"
              onClick={() => {
                setAsking(false);
              }}
            >
              Batal
            </Button>
            <Button
              disabled={start.isPending}
              onClick={() => {
                setAsking(false);
                start.mutate();
              }}
            >
              Ya, kirim
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </Card>
  );
}
