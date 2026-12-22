/**
 * Dropdown menu in the shadcn/ui shape over Radix (D22), with D24 tokens. Used for row
 * actions: one visible action per row, the rest behind "…". Radix handles focus, arrow
 * keys, typeahead and returning focus to the trigger.
 */
import * as Primitive from '@radix-ui/react-dropdown-menu';
import { Check, Ellipsis } from 'lucide-react';
import type { ComponentProps, Ref } from 'react';
import { cn } from '../lib/utils';
import { Button } from './ui';

export const Menu = Primitive.Root;
export const MenuTrigger = Primitive.Trigger;

/** The "…" trigger; `label` names the row it acts on, for screen readers. */
export function MoreActions({ label, ref }: { label: string; ref?: Ref<HTMLButtonElement> }) {
  return (
    <Primitive.Trigger asChild>
      <Button ref={ref} variant="ghost" size="sm" icon={Ellipsis} aria-label={label} />
    </Primitive.Trigger>
  );
}

export function MenuContent({ className, ...props }: ComponentProps<typeof Primitive.Content>) {
  return (
    <Primitive.Portal>
      <Primitive.Content
        align="end"
        sideOffset={4}
        className={cn(
          'z-50 min-w-40 rounded-md border border-line-soft bg-surface p-1 text-ink shadow-overlay',
          className,
        )}
        {...props}
      />
    </Primitive.Portal>
  );
}

export function MenuItem({
  className,
  danger = false,
  ...props
}: ComponentProps<typeof Primitive.Item> & { danger?: boolean }) {
  return (
    <Primitive.Item
      className={cn(
        'flex cursor-pointer items-center gap-2 rounded-sm px-2 py-1.5 outline-none select-none',
        'data-[disabled]:cursor-not-allowed data-[disabled]:opacity-60 data-[highlighted]:bg-page',
        danger && 'text-danger',
        className,
      )}
      {...props}
    />
  );
}

export function MenuLabel({ className, ...props }: ComponentProps<typeof Primitive.Label>) {
  return (
    <Primitive.Label
      className={cn('px-2 py-1.5 text-caption font-medium text-muted', className)}
      {...props}
    />
  );
}

export function MenuSeparator({ className, ...props }: ComponentProps<typeof Primitive.Separator>) {
  return (
    <Primitive.Separator className={cn('-mx-1 my-1 h-px bg-line-soft', className)} {...props} />
  );
}

export const MenuRadioGroup = Primitive.RadioGroup;

/** A choice among several, such as the current workspace; the check marks the chosen one. */
export function MenuRadioItem({
  className,
  children,
  ...props
}: ComponentProps<typeof Primitive.RadioItem>) {
  return (
    <Primitive.RadioItem
      className={cn(
        'flex cursor-pointer items-center gap-2 rounded-sm py-1.5 pr-2 pl-7 outline-none select-none',
        'relative data-[highlighted]:bg-page',
        className,
      )}
      {...props}
    >
      <Primitive.ItemIndicator className="absolute left-2 inline-flex">
        <Check className="size-4 text-accent" aria-hidden />
      </Primitive.ItemIndicator>
      {children}
    </Primitive.RadioItem>
  );
}
