import { cva, type VariantProps } from 'class-variance-authority';
import { CircleAlert, type LucideIcon } from 'lucide-react';
import { useId, type ComponentProps, type ReactNode } from 'react';
import { cn } from '../lib/utils';

const CONTROL =
  'w-full rounded-sm border border-line bg-surface px-3 py-2 text-ink aria-invalid:border-danger';

const button = cva(
  'inline-flex cursor-pointer items-center justify-center gap-1.5 rounded-sm font-medium disabled:cursor-not-allowed disabled:opacity-60',
  {
    variants: {
      variant: {
        primary: 'bg-accent text-on-accent',
        secondary: 'border border-line bg-surface text-ink',
        ghost: 'text-ink hover:bg-page',
        danger: 'border border-danger bg-surface text-danger',
      },
      size: { md: 'px-3 py-2', sm: 'px-2.5 py-1 text-caption' },
    },
    defaultVariants: { variant: 'primary', size: 'md' },
  },
);

/** An icon-only button needs `aria-label`; the icon itself is hidden from screen readers. */
/** The button look, for a link that acts as the main step of a page. */
export const buttonClass = button;

export function Button({
  variant,
  size,
  icon: Icon,
  className,
  children,
  ...props
}: ComponentProps<'button'> & VariantProps<typeof button> & { icon?: LucideIcon | undefined }) {
  return (
    <button type="button" className={cn(button({ variant, size }), className)} {...props}>
      {Icon && <Icon className="size-4 shrink-0" aria-hidden />}
      {children}
    </button>
  );
}

/** Label, optional hint and the field's own error, all tied to the control by ID. */
function useDescription(hint: string | undefined, error: string | undefined) {
  const id = useId();
  const described = [hint && `${id}-hint`, error && `${id}-error`].filter(Boolean).join(' ');
  const below = (
    <>
      {hint && (
        <p id={`${id}-hint`} className="text-muted">
          {hint}
        </p>
      )}
      {error && (
        <p id={`${id}-error`} className="flex items-start gap-1 text-danger">
          <CircleAlert className="mt-0.5 size-4 shrink-0" aria-hidden />
          {error}
        </p>
      )}
    </>
  );
  return {
    id,
    below,
    control: {
      id,
      'aria-describedby': described || undefined,
      'aria-invalid': error ? true : undefined,
    },
  };
}

type Described = { label: string; hint?: string | undefined; error?: string | undefined };

export function Field({
  label,
  hint,
  error,
  className,
  ...props
}: ComponentProps<'input'> & Described) {
  const { id, below, control } = useDescription(hint, error);
  return (
    <div className="space-y-1">
      <label htmlFor={id} className="block font-medium">
        {label}
      </label>
      <input className={cn(CONTROL, className)} {...control} {...props} />
      {below}
    </div>
  );
}

export function Textarea({
  label,
  hint,
  error,
  className,
  ...props
}: ComponentProps<'textarea'> & Described) {
  const { id, below, control } = useDescription(hint, error);
  return (
    <div className="space-y-1">
      <label htmlFor={id} className="block font-medium">
        {label}
      </label>
      <textarea className={cn(CONTROL, className)} {...control} {...props} />
      {below}
    </div>
  );
}

export function Select({
  label,
  hideLabel = false,
  hint,
  error,
  options,
  className,
  ...props
}: ComponentProps<'select'> &
  Described & {
    hideLabel?: boolean;
    options: readonly (readonly [value: string, text: string])[];
  }) {
  const { id, below, control } = useDescription(hint, error);
  return (
    <div className="space-y-1">
      <label htmlFor={id} className={hideLabel ? 'sr-only' : 'block font-medium'}>
        {label}
      </label>
      <select className={cn(CONTROL, className)} {...control} {...props}>
        {options.map(([value, text]) => (
          <option key={value} value={value}>
            {text}
          </option>
        ))}
      </select>
      {below}
    </div>
  );
}

export function Card({ title, children }: { title: string; children: ReactNode }) {
  const id = useId();
  return (
    <section
      aria-labelledby={id}
      className="space-y-4 rounded-md border border-line-soft bg-surface p-4"
    >
      <h2 id={id} className="text-heading font-semibold">
        {title}
      </h2>
      {children}
    </section>
  );
}

/** Always present, so screen readers announce text that appears later. */
export function Status({
  error,
  success,
}: {
  error?: string | undefined;
  success?: string | undefined;
}) {
  return (
    <div aria-live="polite">
      {error && (
        <p className="text-danger">
          <strong>Gagal:</strong> {error}
        </p>
      )}
      {success && <p className="text-accent">{success}</p>}
    </div>
  );
}

/** A titled region without a frame, for a page part whose content brings its own frame. */
export function Section({
  title,
  actions,
  children,
}: {
  title: string;
  actions?: ReactNode;
  children: ReactNode;
}) {
  const id = useId();
  return (
    <section aria-labelledby={id} className="space-y-3">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <h2 id={id} className="text-heading font-semibold">
          {title}
        </h2>
        {actions && <div className="flex flex-wrap items-end gap-2">{actions}</div>}
      </div>
      {children}
    </section>
  );
}
