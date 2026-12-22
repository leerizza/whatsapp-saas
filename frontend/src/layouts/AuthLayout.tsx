import type { ReactNode } from 'react';
import { Brand } from '../components/brand';

export function AuthLayout({ title, children }: { title: string; children: ReactNode }) {
  return (
    <main className="mx-auto flex min-h-screen max-w-sm flex-col justify-center gap-6 p-4">
      <Brand />
      <div className="space-y-4 rounded-md border border-line-soft bg-surface p-6">
        <h1 className="text-title font-semibold">{title}</h1>
        {children}
      </div>
    </main>
  );
}
