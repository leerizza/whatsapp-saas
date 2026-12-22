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
        'inline-flex items-start gap-1 rounded-sm border px-1.5 py-0.5 text-caption font-medium',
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

type Entry = { text: string; tone: Tone; icon: LucideIcon };

/** Every value the contract defines has an entry; a new value fails type checking. */
export const STATUS = {
  consent: {
    GRANTED: { text: 'Setuju menerima pesan', tone: 'success', icon: CircleCheck },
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
    DRAFT: { text: 'Draf, belum dikirim ke penyedia', tone: 'neutral', icon: PencilLine },
    PENDING: { text: 'Menunggu peninjauan penyedia', tone: 'neutral', icon: Clock },
    APPROVED: { text: 'Disetujui', tone: 'success', icon: CircleCheck },
    REJECTED: { text: 'Ditolak penyedia', tone: 'danger', icon: CircleX },
    PAUSED: { text: 'Dijeda penyedia', tone: 'warning', icon: CirclePause },
    DISABLED: { text: 'Tidak dapat dipakai', tone: 'danger', icon: Ban },
    ARCHIVED: { text: 'Diarsipkan', tone: 'neutral', icon: Archive },
  } satisfies Record<NonNullable<Schemas['Template']['status']>, Entry>,
} as const;

export type StatusKind = keyof typeof STATUS;
/** The contract types the webhook status as a plain string. */
export type WebhookStatus = keyof typeof STATUS.webhook;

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
