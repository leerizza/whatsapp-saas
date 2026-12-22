/** The loading, empty and error states every list and page uses (roadmap 2b.2). */
import { LoaderCircle, RotateCw } from 'lucide-react';
import type { ReactNode } from 'react';
import { Button, Status } from './ui';

export function Loading({ children = 'Memuat…' }: { children?: ReactNode }) {
  return (
    <p role="status" className="flex items-center gap-2 text-muted">
      <LoaderCircle className="size-4 animate-spin motion-reduce:animate-none" aria-hidden />
      {children}
    </p>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return (
    <p role="status" className="text-muted">
      {children}
    </p>
  );
}

/** A failed request, with a retry when the caller can repeat it. */
export function ErrorState({ error, onRetry }: { error: string; onRetry?: () => void }) {
  return (
    <div className="flex flex-wrap items-center gap-3">
      <Status error={error} />
      {onRetry && (
        <Button variant="secondary" size="sm" icon={RotateCw} onClick={onRetry}>
          Coba lagi
        </Button>
      )}
    </div>
  );
}
