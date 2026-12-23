/**
 * One badge for every normalized status (D24). Text first: the icon and colour only
 * repeat what the label says, so status is never shown by colour alone.
 */
import {
  Archive,
  Ban,
  CircleAlert,
  CircleCheck,
  CircleDashed,
  CirclePause,
  CircleX,
  Clock,
  LoaderCircle,
  MessageCircle,
  PencilLine,
  TriangleAlert,
  Unplug,
  type LucideIcon,
} from 'lucide-react';
import type { ReactNode } from 'react';
import type { Schemas } from '../lib/api';
import { cn } from '../lib/utils';

export type Tone = 'success' | 'warning' | 'danger' | 'neutral' | 'progress';

// Only colour pairs checked by src/styles/tokens.test.ts.
const TONES: Record<Tone, string> = {
  success: 'border-line-soft bg-surface text-accent',
  warning: 'border-transparent bg-notice text-on-notice',
  danger: 'border-line-soft bg-surface text-danger',
  neutral: 'border-line-soft bg-surface text-muted',
  progress: 'border-line-soft bg-surface text-muted',
};

const TONE_ICONS: Record<Tone, LucideIcon> = {
  success: CircleCheck,
  warning: TriangleAlert,
  danger: CircleAlert,
  neutral: CircleDashed,
  progress: LoaderCircle,
};

export function Badge({
  tone,
  icon,
  className,
  children,
}: {
  tone: Tone;
  icon?: LucideIcon | undefined;
  className?: string | undefined;
  children: ReactNode;
}) {
  const Icon = icon ?? TONE_ICONS[tone];
  return (
    <span
      className={cn(
        'inline-flex items-start gap-1 rounded-sm border px-1.5 py-0.5 text-caption font-medium whitespace-nowrap',
        TONES[tone],
        className,
      )}
    >
      <Icon
        className={cn(
          'mt-0.5 size-3.5 shrink-0',
          tone === 'progress' && 'animate-spin motion-reduce:animate-none',
        )}
        aria-hidden
      />
      {children}
    </span>
  );
}

type Entry = { text: string; tone: Tone; icon: LucideIcon; detail?: string };

/** Every value the contract defines has an entry; a new value fails type checking. */
export const STATUS = {
  consent: {
    GRANTED: {
      text: 'Setuju',
      tone: 'success',
      icon: CircleCheck,
      detail: 'Setuju menerima pesan.',
    },
    REVOKED: { text: 'Menolak (opt-out)', tone: 'danger', icon: Ban },
    UNKNOWN: { text: 'Belum ada persetujuan', tone: 'neutral', icon: CircleDashed },
  } satisfies Record<Schemas['Contact']['consent_status'], Entry>,
  account: {
    PENDING: { text: 'Menunggu validasi', tone: 'neutral', icon: Clock },
    CONNECTED: { text: 'Terhubung', tone: 'success', icon: CircleCheck },
    DISCONNECTED: { text: 'Terputus', tone: 'neutral', icon: Unplug },
    RESTRICTED: { text: 'Dibatasi', tone: 'danger', icon: Ban },
    ERROR: { text: 'Gagal divalidasi', tone: 'danger', icon: CircleAlert },
  } satisfies Record<Schemas['Account']['status'], Entry>,
  webhook: {
    UNKNOWN: { text: 'Belum diketahui', tone: 'neutral', icon: CircleDashed },
    ACTIVE: { text: 'Aktif', tone: 'success', icon: CircleCheck },
    ERROR: { text: 'Bermasalah', tone: 'danger', icon: CircleAlert },
  } satisfies Record<string, Entry>,
  template: {
    DRAFT: {
      text: 'Draf',
      tone: 'neutral',
      icon: PencilLine,
      detail: 'Belum dikirim ke penyedia.',
    },
    PENDING: {
      text: 'Ditinjau penyedia',
      tone: 'neutral',
      icon: Clock,
      detail: 'Penyedia sedang meninjau template ini.',
    },
    APPROVED: { text: 'Disetujui', tone: 'success', icon: CircleCheck },
    REJECTED: { text: 'Ditolak', tone: 'danger', icon: CircleX, detail: 'Ditolak oleh penyedia.' },
    PAUSED: { text: 'Dijeda', tone: 'warning', icon: CirclePause, detail: 'Dijeda oleh penyedia.' },
    DISABLED: {
      text: 'Nonaktif',
      tone: 'danger',
      icon: Ban,
      detail: 'Tidak dapat dipakai untuk mengirim.',
    },
    ARCHIVED: { text: 'Diarsipkan', tone: 'neutral', icon: Archive },
  } satisfies Record<NonNullable<Schemas['Template']['status']>, Entry>,
  // Stored values stay the PRD's; the labels follow roadmap section 9 (approval is off).
  campaign: {
    DRAFT: { text: 'Draf', tone: 'neutral', icon: PencilLine },
    VALIDATING: { text: 'Sedang divalidasi', tone: 'progress', icon: LoaderCircle },
    READY: { text: 'Siap', tone: 'success', icon: CircleCheck, detail: 'Sudah dikonfirmasi.' },
    SCHEDULED: { text: 'Terjadwal', tone: 'neutral', icon: Clock },
    RUNNING: { text: 'Sedang diproses', tone: 'progress', icon: LoaderCircle },
    PAUSED: { text: 'Dijeda', tone: 'warning', icon: CirclePause },
    CANCELLED: { text: 'Dibatalkan', tone: 'neutral', icon: Ban },
    FAILED: { text: 'Gagal', tone: 'danger', icon: CircleX },
    COMPLETED: { text: 'Selesai', tone: 'success', icon: CircleCheck },
    COMPLETED_WITH_ERRORS: {
      text: 'Selesai sebagian',
      tone: 'warning',
      icon: TriangleAlert,
      detail: 'Sebagian pesan gagal atau statusnya belum dapat dipastikan.',
    },
  } satisfies Record<Schemas['Campaign']['status'], Entry>,
  // Acceptance by the provider is not delivery: "Diterima penyedia", never "Terkirim".
  message: {
    PENDING: { text: 'Menunggu', tone: 'neutral', icon: Clock },
    QUEUED: { text: 'Sedang dikirim', tone: 'progress', icon: LoaderCircle },
    ACCEPTED: { text: 'Diterima penyedia', tone: 'neutral', icon: CircleDashed },
    SENT: { text: 'Terkirim', tone: 'success', icon: CircleCheck },
    DELIVERED: { text: 'Sampai', tone: 'success', icon: CircleCheck },
    READ: { text: 'Dibaca', tone: 'success', icon: CircleCheck },
    FAILED: { text: 'Gagal', tone: 'danger', icon: CircleX },
    SKIPPED: { text: 'Dilewati', tone: 'neutral', icon: Ban },
    CANCELLED: { text: 'Dibatalkan', tone: 'neutral', icon: Ban },
    UNKNOWN: {
      text: 'Belum pasti',
      tone: 'warning',
      icon: TriangleAlert,
      detail: 'Status belum dapat dipastikan. Jangan kirim ulang sebelum diperiksa.',
    },
    // An inbound message of the inbox (contract v1.8.0); it was never sent by us.
    RECEIVED: { text: 'Pesan masuk', tone: 'neutral', icon: MessageCircle },
  } satisfies Record<Schemas['Message']['status'], Entry>,
} as const;

export type StatusKind = keyof typeof STATUS;
/** The contract types the webhook status as a plain string. */
export type WebhookStatus = keyof typeof STATUS.webhook;

/** The longer explanation of a status, where there is room for it (a dialog, a panel). */
export function statusDetail<K extends StatusKind>(
  kind: K,
  value: keyof (typeof STATUS)[K],
): string | undefined {
  return (STATUS[kind][value] as Entry | undefined)?.detail;
}

/** The label alone, for places that are not a badge, such as filter options. */
export function statusText<K extends StatusKind>(kind: K, value: keyof (typeof STATUS)[K]): string {
  return (STATUS[kind][value] as Entry).text;
}

export function StatusBadge<K extends StatusKind>({
  kind,
  value,
  className,
}: {
  kind: K;
  value: keyof (typeof STATUS)[K];
  className?: string;
}) {
  const entry = STATUS[kind][value] as Entry | undefined;
  // An unexpected value from the server is shown as it is, never hidden.
  if (!entry) return <Badge tone="neutral">{String(value)}</Badge>;
  return (
    <Badge tone={entry.tone} icon={entry.icon} className={className}>
      {entry.text}
    </Badge>
  );
}
