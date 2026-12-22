import { MessagesSquare } from 'lucide-react';
import { cn } from '../lib/utils';

/** The product mark. The name is the current app title; the product name is an open decision. */
export function Brand({ className }: { className?: string }) {
  return (
    <p className={cn('flex items-center gap-2 font-semibold', className)}>
      <MessagesSquare className="size-5 text-accent" aria-hidden />
      Kampanye WhatsApp
    </p>
  );
}
