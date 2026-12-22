/**
 * Dialog built on the shadcn/ui pattern over Radix primitives, styled with this project's
 * own tokens rather than a second palette, so the contrast check still holds.
 *
 * Radix gives what the guidelines ask of a dialog: focus moves in and returns to the
 * trigger, Escape closes, the title is announced and the background is inert.
 */

import * as DialogPrimitive from '@radix-ui/react-dialog';
import { X } from 'lucide-react';
import { useState, type ComponentProps, type RefObject } from 'react';
import { cn } from '../lib/utils';

export const Dialog = DialogPrimitive.Root;
export const DialogTrigger = DialogPrimitive.Trigger;
export const DialogClose = DialogPrimitive.Close;

/**
 * A dialog opened from a row menu is controlled by the row: it has no trigger of its own,
 * and `returnFocus` names the "…" button that focus goes back to when it closes.
 */
export type Opened = {
  open?: boolean | undefined;
  onOpenChange?: ((open: boolean) => void) | undefined;
  returnFocus?: RefObject<HTMLElement | null> | undefined;
};

/** [open, setOpen, controlled]: uncontrolled dialogs keep their own state and trigger. */
export function useOpened({ open, onOpenChange }: Opened) {
  const [own, setOwn] = useState(false);
  return open === undefined
    ? ([own, setOwn, false] as const)
    : ([open, onOpenChange ?? (() => undefined), true] as const);
}

export function DialogContent({
  className,
  children,
  returnFocus,
  onCloseAutoFocus,
  ...props
}: ComponentProps<typeof DialogPrimitive.Content> & {
  returnFocus?: RefObject<HTMLElement | null> | undefined;
}) {
  return (
    <DialogPrimitive.Portal>
      <DialogPrimitive.Overlay className="fixed inset-0 z-40 bg-ink/40" />
      <DialogPrimitive.Content
        className={cn(
          'fixed top-1/2 left-1/2 z-50 w-[min(32rem,calc(100vw-2rem))] max-h-[calc(100vh-2rem)]',
          '-translate-x-1/2 -translate-y-1/2 overflow-y-auto rounded-md border border-line-soft',
          'bg-surface p-4 text-ink shadow-overlay',
          className,
        )}
        onCloseAutoFocus={(event) => {
          onCloseAutoFocus?.(event);
          if (returnFocus?.current) {
            event.preventDefault();
            returnFocus.current.focus();
          }
        }}
        {...props}
      >
        {children}
        <DialogPrimitive.Close className="absolute top-3 right-3 cursor-pointer rounded-sm p-1">
          <X aria-hidden="true" className="size-4" />
          <span className="sr-only">Tutup</span>
        </DialogPrimitive.Close>
      </DialogPrimitive.Content>
    </DialogPrimitive.Portal>
  );
}

export function DialogHeader({ className, ...props }: ComponentProps<'div'>) {
  return <div className={cn('mb-4 space-y-1 pr-8', className)} {...props} />;
}

export function DialogFooter({ className, ...props }: ComponentProps<'div'>) {
  return <div className={cn('mt-4 flex flex-wrap justify-end gap-2', className)} {...props} />;
}

export function DialogTitle({ className, ...props }: ComponentProps<typeof DialogPrimitive.Title>) {
  return (
    <DialogPrimitive.Title className={cn('text-heading font-semibold', className)} {...props} />
  );
}

export function DialogDescription({
  className,
  ...props
}: ComponentProps<typeof DialogPrimitive.Description>) {
  return <DialogPrimitive.Description className={cn('text-muted', className)} {...props} />;
}
