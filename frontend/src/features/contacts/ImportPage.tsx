/**
 * Contact import (FR-05, roadmap 2b.6): upload, map the columns, preview, confirm, result.
 *
 * The file is read by the worker only (D23). After the upload it reads the header row of
 * each worksheet (INSPECT_IMPORT), which is what the mapping step offers. The import job ID
 * lives in the address, so a reload or a second tab continues the same import.
 */

import { queryOptions, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { FileUp } from 'lucide-react';
import { useState, type SyntheticEvent } from 'react';
import { Link, useSearchParams } from 'react-router';
import { PageHeader } from '../../components/page';
import { Empty, ErrorState, Loading } from '../../components/states';
import {
  Table,
  TableBody,
  TableCaption,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '../../components/table';
import { Button, Select, Status, buttonClass } from '../../components/ui';
import { api, messageOf, unwrap, workspaceHeader, type Schemas } from '../../lib/api';
import { ROLE_NAMES, selectedWorkspace, workspaceQuery } from '../workspaces/queries';
import { withKey } from './queries';

type ImportJob = Schemas['ImportJob'];
type Worksheet = NonNullable<ImportJob['worksheets']>[number];
/** What the API puts in `errors` (RowError on the server). The contract types the items
 * loosely, so each one is checked before it is shown. */
type RowError = { row_number: number; field: string; error_code: string };

const isRowError = (value: unknown): value is RowError =>
  typeof value === 'object' &&
  value !== null &&
  typeof (value as RowError).row_number === 'number' &&
  typeof (value as RowError).field === 'string' &&
  typeof (value as RowError).error_code === 'string';

const MANAGERS = new Set(['OWNER', 'ADMIN']);
const MAX_BYTES = 10 * 1024 * 1024; // the server's limit (D23); checked there too

/** The contact fields a column can fill, in the order the form asks for them. */
export const FIELDS = [
  { key: 'full_name', label: 'Nama lengkap', required: true },
  { key: 'phone_number', label: 'Nomor WhatsApp', required: true },
  { key: 'external_reference', label: 'Referensi internal', required: false },
  { key: 'email', label: 'Email', required: false },
  { key: 'tags', label: 'Label', required: false },
] as const;
type FieldKey = (typeof FIELDS)[number]['key'];
type Mapping = Partial<Record<FieldKey, string>>;

const FIELD_NAMES: Record<string, string> = Object.fromEntries(
  FIELDS.map((field) => [field.key, field.label]),
);

/** Header names that usually mean a field, compared without case, spaces or punctuation. */
const GUESSES: Record<FieldKey, string[]> = {
  full_name: ['nama', 'namalengkap', 'name', 'fullname', 'namapelanggan', 'pelanggan'],
  phone_number: [
    'telepon',
    'telp',
    'hp',
    'nohp',
    'nomorhp',
    'nomor',
    'nomorwhatsapp',
    'whatsapp',
    'wa',
    'nowa',
    'phone',
    'phonenumber',
    'mobile',
  ],
  external_reference: ['referensi', 'idpelanggan', 'kodepelanggan', 'customerid', 'reference'],
  email: ['email', 'surel', 'emailaddress'],
  tags: ['label', 'labels', 'tag', 'tags', 'kategori'],
};

const squash = (name: string) => name.toLowerCase().replace(/[^a-z0-9]/g, '');

export function guessMapping(columns: string[]): Mapping {
  const found: Mapping = {};
  for (const field of FIELDS) {
    const column = columns.find((name) => GUESSES[field.key].includes(squash(name)));
    if (column) found[field.key] = column;
  }
  return found;
}

/** Regions for a number written without a country code. Never guessed by the server. */
const REGIONS = [
  ['ID', 'Indonesia (+62)'],
  ['MY', 'Malaysia (+60)'],
  ['SG', 'Singapura (+65)'],
  ['PH', 'Filipina (+63)'],
  ['TH', 'Thailand (+66)'],
  ['VN', 'Vietnam (+84)'],
  ['AU', 'Australia (+61)'],
  ['GB', 'Inggris (+44)'],
  ['US', 'Amerika Serikat (+1)'],
] as const;

/** Reasons from the worker. None of them quotes the file. */
const PROBLEMS: Record<string, string> = {
  NAME_MISSING: 'Nama kosong.',
  PHONE_MISSING: 'Nomor kosong.',
  PHONE_INVALID: 'Nomor tidak valid.',
  PHONE_AMBIGUOUS_REGION: 'Nomor tanpa kode negara, dan kode negara bawaan tidak cocok.',
  EXTERNAL_REFERENCE_TAKEN: 'Referensi ini sudah dipakai kontak lain.',
  DUPLICATE_IN_FILE: 'Nomor ini muncul lebih dari sekali; baris terakhir yang dipakai.',
  FILE_UNREADABLE: 'Berkas tidak dapat dibaca. Pastikan formatnya CSV atau XLSX.',
  FILE_HAS_NO_HEADER: 'Baris pertama berkas harus berisi nama kolom.',
  FILE_TOO_MANY_ROWS: 'Berkas berisi lebih dari 10.000 baris. Pecah menjadi beberapa berkas.',
  FILE_UNPACKS_TOO_LARGE: 'Isi berkas XLSX terlalu besar untuk dibaca.',
  WORKSHEET_NOT_FOUND: 'Worksheet yang dipilih tidak ada di berkas.',
  UNKNOWN_COLUMN: 'Ada kolom yang dipilih tetapi tidak ada di berkas. Periksa pemetaan kolom.',
  STORAGE_UNAVAILABLE: 'Berkas tidak dapat dibaca dari penyimpanan saat ini. Coba lagi nanti.',
  FILE_CHANGED: 'Berkas tersimpan berubah sejak pratinjau. Unggah ulang berkasnya.',
};

const problem = (code: string) => PROBLEMS[code] ?? `Kode masalah: ${code}.`;

const importQuery = (workspaceId: string, jobId: string) =>
  queryOptions({
    queryKey: ['workspace', workspaceId, 'import', jobId],
    queryFn: async () =>
      unwrap(
        await api.GET('/api/v1/contacts/import/{id}', {
          params: { path: { id: jobId }, header: workspaceHeader(workspaceId) },
        }),
      ),
    // The worker answers within seconds; the page asks again only while it is working.
    refetchInterval: ({ state }) => (working(state.data) ? 1000 : false),
  });

const working = (job: ImportJob | undefined) =>
  job !== undefined &&
  (job.state === 'PROCESSING' || (job.state === 'UPLOADED' && !job.worksheets));

/** The reason a failed import gives; the server writes only a code. */
const errorCode = (job: ImportJob) => {
  const value = job.counts?.error;
  return typeof value === 'string' ? value : '';
};

const count = (job: ImportJob, key: string) => {
  const value = job.counts?.[key];
  return typeof value === 'number' ? value : 0;
};

export function ImportPage() {
  const id = selectedWorkspace();
  return (
    <>
      <PageHeader
        title="Impor kontak"
        description="Unggah berkas CSV atau XLSX, cocokkan kolomnya, lalu periksa pratinjau sebelum kontak disimpan. Impor tidak mencatat persetujuan pelanggan."
      />
      {id ? (
        <Import workspaceId={id} />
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

function Import({ workspaceId }: { workspaceId: string }) {
  const workspace = useQuery(workspaceQuery(workspaceId));
  const [params, setParams] = useSearchParams();
  const jobId = params.get('job');
  if (workspace.isPending) return <Loading />;
  if (workspace.isError)
    return (
      <ErrorState error={messageOf(workspace.error)} onRetry={() => void workspace.refetch()} />
    );
  if (!MANAGERS.has(workspace.data.role)) {
    return (
      <p>
        Peran Anda: {ROLE_NAMES[workspace.data.role]}. Hanya pemilik dan admin yang dapat mengimpor
        kontak.
      </p>
    );
  }
  const start = (next: string | null) => {
    setParams(next ? { job: next } : {});
  };
  return jobId ? (
    <Job
      workspaceId={workspaceId}
      jobId={jobId}
      restart={() => {
        start(null);
      }}
    />
  ) : (
    <Upload workspaceId={workspaceId} onUploaded={start} />
  );
}

const STEPS = ['Unggah berkas', 'Cocokkan kolom', 'Pratinjau', 'Selesai'] as const;

function Steps({ current }: { current: number }) {
  return (
    <ol className="flex flex-wrap gap-x-6 gap-y-1 text-caption" aria-label="Langkah impor">
      {STEPS.map((step, index) => (
        <li
          key={step}
          aria-current={index === current ? 'step' : undefined}
          className={index === current ? 'font-semibold text-accent' : 'text-muted'}
        >
          {index + 1}. {step}
        </li>
      ))}
    </ol>
  );
}

function Upload({
  workspaceId,
  onUploaded,
}: {
  workspaceId: string;
  onUploaded: (jobId: string) => void;
}) {
  const [file, setFile] = useState<File | null>(null);
  const [tooLarge, setTooLarge] = useState(false);
  const upload = useMutation({
    mutationFn: async (chosen: File) =>
      unwrap(
        await api.POST('/api/v1/contacts/import', {
          params: { header: withKey(workspaceId) },
          // The contract types a binary part as a string; the browser sends the File.
          body: { file: chosen as unknown as string },
          bodySerializer: (body) => {
            const form = new FormData();
            form.append('file', body.file as unknown as Blob);
            return form;
          },
        }),
      ),
    onSuccess: (job) => {
      onUploaded(job.id);
    },
  });

  function submit(event: SyntheticEvent) {
    event.preventDefault();
    if (file && !tooLarge) upload.mutate(file);
  }

  return (
    <>
      <Steps current={0} />
      <form onSubmit={submit} className="max-w-[30rem] space-y-4">
        <div className="space-y-1">
          <label htmlFor="import-file" className="block font-medium">
            Berkas kontak
          </label>
          <input
            id="import-file"
            type="file"
            accept=".csv,.xlsx,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            aria-describedby="import-file-hint"
            className="block w-full text-body file:mr-3 file:rounded-sm file:border file:border-line file:bg-surface file:px-3 file:py-1.5 file:font-medium"
            onChange={(event) => {
              const chosen = event.currentTarget.files?.[0] ?? null;
              setFile(chosen);
              setTooLarge(chosen !== null && chosen.size > MAX_BYTES);
            }}
          />
          <p id="import-file-hint" className="text-caption text-muted">
            CSV atau XLSX, paling besar 10 MB. Baris pertama berisi nama kolom, misalnya Nama dan
            Nomor WhatsApp. Gunakan data pelanggan Anda sendiri yang sah untuk dihubungi.
          </p>
        </div>
        <Status
          error={
            tooLarge
              ? 'Berkas lebih besar dari 10 MB.'
              : upload.isError
                ? messageOf(upload.error)
                : undefined
          }
        />
        <Button type="submit" icon={FileUp} disabled={!file || tooLarge || upload.isPending}>
          {upload.isPending ? 'Mengunggah…' : 'Unggah'}
        </Button>
      </form>
    </>
  );
}

function Job({
  workspaceId,
  jobId,
  restart,
}: {
  workspaceId: string;
  jobId: string;
  restart: () => void;
}) {
  const job = useQuery(importQuery(workspaceId, jobId));
  // Set when the person goes back from the preview to change the mapping.
  const [remapping, setRemapping] = useState(false);
  const [mapping, setMapping] = useState<Mapping | null>(null);
  const [worksheet, setWorksheet] = useState<string | null>(null);
  const [region, setRegion] = useState('ID');

  if (job.isPending) return <Loading>Memuat impor…</Loading>;
  if (job.isError)
    return (
      <>
        <ErrorState error={messageOf(job.error)} onRetry={() => void job.refetch()} />
        <Button variant="secondary" onClick={restart}>
          Unggah berkas lain
        </Button>
      </>
    );
  const data = job.data;
  const sheets = data.worksheets?.filter((sheet) => sheet.columns.length > 0) ?? null;

  if (data.state === 'UPLOADED' && !sheets) {
    return (
      <>
        <Steps current={1} />
        <Loading>Membaca nama kolom berkas…</Loading>
      </>
    );
  }
  if (data.state === 'PROCESSING') {
    return (
      <>
        <Steps current={data.preview_version ? 3 : 2} />
        <Loading>Memproses berkas…</Loading>
      </>
    );
  }
  if (data.state === 'COMMITTED') return <Result job={data} restart={restart} />;
  if (data.state === 'FAILED' && !sheets) {
    return (
      <>
        <Steps current={0} />
        <ErrorState error={problem(errorCode(data))} />
        <Button variant="secondary" onClick={restart}>
          Unggah berkas lain
        </Button>
      </>
    );
  }
  if (data.state === 'PREVIEWED' && !remapping) {
    return (
      <Preview
        workspaceId={workspaceId}
        job={data}
        onRemap={() => {
          setRemapping(true);
        }}
      />
    );
  }
  const chosen = sheets?.find((sheet) => sheet.name === worksheet) ?? sheets?.[0];
  return (
    <MapColumns
      workspaceId={workspaceId}
      job={data}
      sheets={sheets ?? []}
      sheet={chosen}
      mapping={mapping ?? guessMapping(chosen?.columns ?? [])}
      region={region}
      onSheet={(name) => {
        setWorksheet(name);
        const next = sheets?.find((sheet) => sheet.name === name);
        setMapping(guessMapping(next?.columns ?? []));
      }}
      onMapping={setMapping}
      onRegion={setRegion}
      onPreviewed={() => {
        setRemapping(false);
      }}
      restart={restart}
    />
  );
}

function MapColumns({
  workspaceId,
  job,
  sheets,
  sheet,
  mapping,
  region,
  onSheet,
  onMapping,
  onRegion,
  onPreviewed,
  restart,
}: {
  workspaceId: string;
  job: ImportJob;
  sheets: Worksheet[];
  sheet: Worksheet | undefined;
  mapping: Mapping;
  region: string;
  onSheet: (name: string) => void;
  onMapping: (mapping: Mapping) => void;
  onRegion: (region: string) => void;
  onPreviewed: () => void;
  restart: () => void;
}) {
  const queryClient = useQueryClient();
  const [missing, setMissing] = useState<string[]>([]);
  const columns = sheet?.columns ?? [];
  const preview = useMutation({
    mutationFn: async () =>
      unwrap(
        await api.POST('/api/v1/contacts/import/{id}/preview', {
          params: { path: { id: job.id }, header: withKey(workspaceId) },
          body: {
            ...(sheet?.name ? { worksheet: sheet.name } : {}),
            mapping: Object.fromEntries(Object.entries(mapping).filter(([, column]) => column)),
            default_region: region,
          },
        }),
      ),
    onSuccess: (next) => {
      queryClient.setQueryData(importQuery(workspaceId, job.id).queryKey, next);
      onPreviewed();
    },
  });

  function submit(event: SyntheticEvent) {
    event.preventDefault();
    const absent = FIELDS.filter((field) => field.required && !mapping[field.key]).map(
      (field) => field.label,
    );
    setMissing(absent);
    if (absent.length === 0) preview.mutate();
  }

  const failed = job.state === 'FAILED' ? problem(errorCode(job)) : undefined;
  return (
    <>
      <Steps current={1} />
      <form onSubmit={submit} className="max-w-[30rem] space-y-4" noValidate>
        {sheets.length > 1 && (
          <Select
            label="Worksheet"
            value={sheet?.name ?? ''}
            onChange={(event) => {
              onSheet(event.currentTarget.value);
            }}
            options={sheets.map((item) => [item.name ?? '', item.name ?? 'Berkas CSV'] as const)}
          />
        )}
        <fieldset className="space-y-3">
          <legend className="mb-1 font-medium">Kolom berkas untuk tiap data kontak</legend>
          {FIELDS.map((field) => (
            <Select
              key={field.key}
              label={field.required ? `${field.label} (wajib)` : field.label}
              value={mapping[field.key] ?? ''}
              required={field.required}
              error={
                field.required && missing.includes(field.label) ? 'Pilih kolomnya.' : undefined
              }
              onChange={(event) => {
                onMapping({ ...mapping, [field.key]: event.currentTarget.value });
              }}
              options={[
                ['', field.required ? '— Pilih kolom —' : '— Tidak dipakai —'],
                ...columns.map((column) => [column, column] as const),
              ]}
            />
          ))}
        </fieldset>
        <Select
          label="Kode negara bawaan"
          hint="Dipakai untuk nomor yang ditulis tanpa kode negara, misalnya 0812…. Nomor yang sudah diawali + tidak berubah."
          value={region}
          onChange={(event) => {
            onRegion(event.currentTarget.value);
          }}
          options={REGIONS}
        />
        <Status error={preview.isError ? messageOf(preview.error) : failed} />
        <div className="flex flex-wrap gap-2">
          <Button type="submit" disabled={preview.isPending}>
            {preview.isPending ? 'Meminta pratinjau…' : 'Lihat pratinjau'}
          </Button>
          <Button variant="secondary" onClick={restart}>
            Unggah berkas lain
          </Button>
        </div>
      </form>
    </>
  );
}

function Summary({ items }: { items: readonly (readonly [string, number])[] }) {
  return (
    <dl className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
      {items.map(([label, value]) => (
        <div key={label} className="rounded-md border border-line-soft bg-surface p-3">
          <dt className="text-caption text-muted">{label}</dt>
          <dd className="text-title font-semibold tabular-nums">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

function Preview({
  workspaceId,
  job,
  onRemap,
}: {
  workspaceId: string;
  job: ImportJob;
  onRemap: () => void;
}) {
  const queryClient = useQueryClient();
  const valid = count(job, 'valid');
  const commit = useMutation({
    mutationFn: async () =>
      unwrap(
        await api.POST('/api/v1/contacts/import/{id}/commit', {
          params: { path: { id: job.id }, header: withKey(workspaceId) },
          body: { preview_version: job.preview_version ?? '' },
        }),
      ),
    onSuccess: async (next) => {
      queryClient.setQueryData(importQuery(workspaceId, job.id).queryKey, next);
      await queryClient.invalidateQueries({ queryKey: ['workspace', workspaceId, 'contacts'] });
    },
  });
  const errors = (job.errors ?? []).filter(isRowError);
  const invalid = count(job, 'invalid');

  return (
    <>
      <Steps current={2} />
      <Summary
        items={[
          ['Baris dibaca', count(job, 'rows')],
          ['Kontak baru', count(job, 'new')],
          ['Diperbarui', count(job, 'updated')],
          ['Tidak valid', invalid],
          ['Duplikat di berkas', count(job, 'duplicate_in_file')],
          ['Konflik referensi', count(job, 'conflict')],
        ]}
      />
      <p className="max-w-prose text-muted">
        Belum ada yang disimpan. Kontak baru tercatat tanpa persetujuan; kontak yang sudah ada
        diperbarui nama, email, referensi dan labelnya, dan persetujuannya tidak berubah.
      </p>
      {errors.length > 0 ? (
        <>
          <h2 className="text-heading font-semibold">Baris yang tidak diimpor</h2>
          <Table>
            <TableCaption>Baris yang tidak diimpor dan alasannya</TableCaption>
            <TableHeader>
              <TableRow>
                <TableHead>Baris</TableHead>
                <TableHead>Data</TableHead>
                <TableHead>Masalah</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {errors.map((error) => (
                <TableRow key={`${error.row_number}-${error.field}`}>
                  <TableCell className="tabular-nums">{error.row_number}</TableCell>
                  <TableCell>{FIELD_NAMES[error.field] ?? error.field}</TableCell>
                  <TableCell>{problem(error.error_code)}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
          {invalid > errors.length && (
            <p className="text-caption text-muted">
              Menampilkan {errors.length} dari {invalid} baris yang tidak valid.
            </p>
          )}
        </>
      ) : (
        <Empty>Semua baris dapat diimpor.</Empty>
      )}
      <Status error={commit.isError ? messageOf(commit.error) : undefined} />
      <div className="flex flex-wrap gap-2">
        <Button
          disabled={valid === 0 || commit.isPending}
          onClick={() => {
            commit.mutate();
          }}
        >
          {commit.isPending ? 'Mengimpor…' : `Impor ${valid} kontak`}
        </Button>
        <Button variant="secondary" onClick={onRemap}>
          Ubah pemetaan
        </Button>
      </div>
    </>
  );
}

function Result({ job, restart }: { job: ImportJob; restart: () => void }) {
  return (
    <>
      <Steps current={3} />
      <Status success="Impor selesai." />
      <Summary
        items={[
          ['Kontak baru', count(job, 'inserted')],
          ['Diperbarui', count(job, 'updated')],
          ['Tidak diimpor', count(job, 'invalid') + count(job, 'conflict')],
        ]}
      />
      <div className="flex flex-wrap gap-2">
        <Link className={buttonClass()} to="/contacts">
          Lihat kontak
        </Link>
        <Button variant="secondary" onClick={restart}>
          Impor berkas lain
        </Button>
      </div>
    </>
  );
}
