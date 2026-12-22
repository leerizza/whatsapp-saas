import { useId, type ComponentProps, type ReactNode } from 'react';

const CONTROL =
  'w-full rounded-sm border border-line bg-surface px-3 py-2 text-ink aria-invalid:border-danger';

export function Button({
  variant = 'primary',
  className = '',
  ...props
}: ComponentProps<'button'> & { variant?: 'primary' | 'secondary' | 'danger' }) {
  const styles = {
    primary: 'bg-accent text-on-accent',
    secondary: 'border border-line bg-surface text-ink',
    danger: 'border border-danger bg-surface text-danger',
  }[variant];
  return (
    <button
      type="button"
      className={`cursor-pointer rounded-sm px-3 py-2 font-medium disabled:cursor-not-allowed disabled:opacity-60 ${styles} ${className}`}
      {...props}
    />
  );
}

export function Field({
  label,
  hint,
  ...props
}: ComponentProps<'input'> & { label: string; hint?: string }) {
  const id = useId();
  return (
    <div className="space-y-1">
      <label htmlFor={id} className="block font-medium">
        {label}
      </label>
      <input
        id={id}
        className={CONTROL}
        aria-describedby={hint ? `${id}-hint` : undefined}
        {...props}
      />
      {hint && (
        <p id={`${id}-hint`} className="text-muted">
          {hint}
        </p>
      )}
    </div>
  );
}

export function Select({
  label,
  hideLabel = false,
  options,
  ...props
}: ComponentProps<'select'> & {
  label: string;
  hideLabel?: boolean;
  options: readonly (readonly [value: string, text: string])[];
}) {
  const id = useId();
  return (
    <div className="space-y-1">
      <label htmlFor={id} className={hideLabel ? 'sr-only' : 'block font-medium'}>
        {label}
      </label>
      <select id={id} className={CONTROL} {...props}>
        {options.map(([value, text]) => (
          <option key={value} value={value}>
            {text}
          </option>
        ))}
      </select>
    </div>
  );
}

export function Card({ title, children }: { title: string; children: ReactNode }) {
  const id = useId();
  return (
    <section
      aria-labelledby={id}
      className="space-y-4 rounded-md border border-line/40 bg-surface p-4"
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
