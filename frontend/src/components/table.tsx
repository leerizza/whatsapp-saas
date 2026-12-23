/**
 * Data table in the shadcn/ui shape, with this project's tokens. Plain HTML elements, so
 * screen readers get real table semantics and the header row stays associated with its
 * cells. Wide content scrolls inside the wrapper instead of pushing the page sideways, and
 * the actions column stays in view while it scrolls (roadmap 2b.4).
 */

import type { ComponentProps } from 'react';
import { cn } from '../lib/utils';

/**
 * `scrollLabel` is for a table with no links or buttons in it: on a narrow screen its
 * wrapper scrolls, and only a focusable, named region lets the keyboard scroll it
 * (axe `scrollable-region-focusable`). Tables with controls already have a focus stop.
 */
export function Table({
  className,
  scrollLabel,
  ...props
}: ComponentProps<'table'> & { scrollLabel?: string | undefined }) {
  return (
    <div
      className="w-full overflow-x-auto rounded-md border border-line-soft bg-surface focus-visible:outline-2 focus-visible:outline-accent"
      {...(scrollLabel ? { tabIndex: 0, role: 'region', 'aria-label': scrollLabel } : {})}
    >
      <table className={cn('w-full border-collapse text-left', className)} {...props} />
    </div>
  );
}

export function TableHeader({ className, ...props }: ComponentProps<'thead'>) {
  return <thead className={cn('border-b border-line-soft', className)} {...props} />;
}

export function TableBody(props: ComponentProps<'tbody'>) {
  return <tbody {...props} />;
}

export function TableRow({ className, ...props }: ComponentProps<'tr'>) {
  return <tr className={cn('border-b border-line-soft last:border-0', className)} {...props} />;
}

export function TableHead({ className, ...props }: ComponentProps<'th'>) {
  return (
    <th
      scope="col"
      className={cn('px-3 py-2 text-caption font-medium whitespace-nowrap text-muted', className)}
      {...props}
    />
  );
}

export function TableCell({ className, ...props }: ComponentProps<'td'>) {
  return <td className={cn('px-3 py-2 align-middle', className)} {...props} />;
}

const STICKY = 'sticky right-0 bg-surface text-right shadow-[-1px_0_0_var(--line-soft)]';

/** The last column, kept in view on narrow screens. Its header is for screen readers. */
export function ActionsHead() {
  return (
    <th scope="col" className={cn('px-3 py-2', STICKY)}>
      <span className="sr-only">Tindakan</span>
    </th>
  );
}

export function ActionsCell({ className, ...props }: ComponentProps<'td'>) {
  return <td className={cn('px-2 py-1.5 whitespace-nowrap', STICKY, className)} {...props} />;
}

export function TableCaption({ className, ...props }: ComponentProps<'caption'>) {
  return <caption className={cn('sr-only', className)} {...props} />;
}
