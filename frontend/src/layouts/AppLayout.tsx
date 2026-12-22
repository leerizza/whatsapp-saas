import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { NavLink, Outlet } from 'react-router';
import { Button } from '../components/ui';
import { meQuery } from '../features/workspaces/queries';
import { auth } from '../lib/supabase';
import { applyTheme, currentTheme } from '../lib/theme';

const LINKS = [
  ['/workspaces', 'Workspace'],
  ['/contacts', 'Kontak'],
  ['/templates', 'Template'],
  ['/integrations', 'Integrasi'],
  ['/settings', 'Pengaturan'],
] as const;

export function AppLayout() {
  const me = useQuery(meQuery);
  const queryClient = useQueryClient();
  const [theme, setTheme] = useState(currentTheme);

  function toggleTheme() {
    const next = theme === 'dark' ? 'light' : 'dark';
    applyTheme(next, true);
    setTheme(next);
  }

  async function signOut() {
    await auth.signOut({ scope: 'local' });
    queryClient.clear();
  }

  return (
    <div className="min-h-screen md:flex">
      <a
        href="#content"
        className="sr-only focus:not-sr-only focus:absolute focus:bg-surface focus:p-2"
      >
        Lewati ke konten
      </a>
      <aside className="flex flex-wrap items-center gap-2 border-b border-line/40 bg-surface p-4 md:w-56 md:flex-col md:items-stretch md:border-r md:border-b-0">
        <nav aria-label="Menu utama" className="flex flex-1 flex-wrap gap-1 md:flex-col">
          {LINKS.map(([to, text]) => (
            <NavLink
              key={to}
              to={to}
              className="rounded-sm px-3 py-2 aria-[current=page]:bg-accent aria-[current=page]:text-on-accent"
            >
              {text}
            </NavLink>
          ))}
        </nav>
        <Button variant="secondary" onClick={toggleTheme}>
          {theme === 'dark' ? 'Mode terang' : 'Mode gelap'}
        </Button>
        <Button variant="secondary" onClick={signOut}>
          Keluar
        </Button>
      </aside>
      <div className="min-w-0 flex-1">
        {me.data?.messaging_mode === 'MOCK' && (
          <p role="status" className="bg-notice px-4 py-2 text-on-notice">
            Mode simulasi — tidak ada pesan WhatsApp yang dikirim.
          </p>
        )}
        <main id="content" className="max-w-4xl space-y-4 p-4">
          <Outlet />
        </main>
      </div>
    </div>
  );
}
