import { useInfiniteQuery, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  ChevronsUpDown,
  CircleUser,
  FileText,
  LayoutDashboard,
  LogOut,
  Megaphone,
  ChartColumn,
  Menu as MenuIcon,
  Moon,
  Plug,
  Settings,
  Sun,
  UserCog,
  Users,
  type LucideIcon,
} from 'lucide-react';
import { useState } from 'react';
import { NavLink, Outlet, useNavigate } from 'react-router';
import {
  Menu,
  MenuContent,
  MenuItem,
  MenuLabel,
  MenuRadioGroup,
  MenuRadioItem,
  MenuSeparator,
  MenuTrigger,
} from '../components/menu';
import { Sheet, SheetContent, SheetTrigger } from '../components/sheet';
import { Button } from '../components/ui';
import {
  meQuery,
  ROLE_NAMES,
  selectWorkspace,
  useSelectedWorkspace,
  workspaceQuery,
  workspacesQuery,
} from '../features/workspaces/queries';
import { auth } from '../lib/supabase';
import { Brand } from '../components/brand';
import { applyTheme, currentTheme } from '../lib/theme';

/**
 * Only pages that exist are listed (roadmap section 4). Kotak Masuk and Otomatisasi
 * join when their sprint delivers them;
 * Penagihan stays out until Phase 2. Hiding a link is convenience: the API checks access.
 */
const GROUPS: { label: string; links: [to: string, text: string, icon: LucideIcon][] }[] = [
  {
    label: 'Workspace',
    links: [
      ['/overview', 'Ringkasan', LayoutDashboard],
      ['/contacts', 'Kontak', Users],
      ['/templates', 'Template Pesan', FileText],
      ['/campaigns', 'Kampanye', Megaphone],
      ['/analytics', 'Analitik', ChartColumn],
    ],
  },
  {
    label: 'Administrasi',
    links: [
      ['/integrations', 'Integrasi', Plug],
      ['/settings/members', 'Pengguna dan Hak Akses', UserCog],
      ['/settings', 'Pengaturan', Settings],
    ],
  },
];

const ALL_LINKS = GROUPS.flatMap((group) => group.links.map(([to]) => to));

// The product name is still an open decision (DECISIONS.md); this is the current app title.

function Navigation({ onNavigate }: { onNavigate?: () => void }) {
  return (
    <nav aria-label="Menu utama" className="space-y-5">
      {GROUPS.map((group) => (
        <div key={group.label} className="space-y-1">
          <p id={`nav-${group.label}`} className="px-3 text-caption font-medium text-muted">
            {group.label}
          </p>
          <ul aria-labelledby={`nav-${group.label}`} className="space-y-0.5">
            {group.links.map(([to, text, Icon]) => (
              <li key={to}>
                <NavLink
                  to={to}
                  // Pengaturan is not current on its own child page, Pengguna dan Hak Akses.
                  end={ALL_LINKS.some((other) => other !== to && other.startsWith(`${to}/`))}
                  onClick={onNavigate}
                  className="flex items-center gap-2 rounded-sm px-3 py-2 hover:bg-page aria-[current=page]:bg-page aria-[current=page]:font-semibold aria-[current=page]:text-accent"
                >
                  <Icon className="size-4 shrink-0" aria-hidden />
                  {text}
                </NavLink>
              </li>
            ))}
          </ul>
        </div>
      ))}
    </nav>
  );
}

function MobileNavigation() {
  const [open, setOpen] = useState(false);
  return (
    <Sheet open={open} onOpenChange={setOpen}>
      <SheetTrigger asChild>
        <Button
          variant="ghost"
          size="sm"
          icon={MenuIcon}
          aria-label="Buka menu"
          className="md:hidden"
        />
      </SheetTrigger>
      <SheetContent title="Menu">
        <Brand className="px-3" />
        <Navigation
          onNavigate={() => {
            setOpen(false);
          }}
        />
      </SheetContent>
    </Sheet>
  );
}

function WorkspaceSwitcher({ selected }: { selected: string | null }) {
  const navigate = useNavigate();
  const current = useQuery({ ...workspaceQuery(selected ?? ''), enabled: selected !== null });
  const workspaces = useInfiniteQuery(workspacesQuery);
  const items = workspaces.data?.pages.flatMap((page) => page.items) ?? [];
  const name = current.data?.name ?? 'Pilih workspace';

  return (
    <Menu>
      <MenuTrigger asChild>
        <Button
          variant="ghost"
          aria-label={`Workspace: ${name}`}
          className="max-w-[min(16rem,60vw)] justify-start"
        >
          <span className="truncate">{name}</span>
          <ChevronsUpDown className="size-4 shrink-0 text-muted" aria-hidden />
        </Button>
      </MenuTrigger>
      <MenuContent align="start" className="max-w-72">
        {items.length > 0 && (
          <MenuRadioGroup
            value={selected ?? ''}
            onValueChange={(id) => {
              selectWorkspace(id);
            }}
          >
            <MenuLabel>Workspace Anda</MenuLabel>
            {items.map((workspace) => (
              <MenuRadioItem key={workspace.id} value={workspace.id}>
                <span className="min-w-0 flex-1 truncate">{workspace.name}</span>
                <span className="text-caption text-muted">{ROLE_NAMES[workspace.role]}</span>
              </MenuRadioItem>
            ))}
          </MenuRadioGroup>
        )}
        {items.length > 0 && <MenuSeparator />}
        <MenuItem
          onSelect={() => {
            void navigate('/workspaces');
          }}
        >
          Semua workspace dan undangan
        </MenuItem>
      </MenuContent>
    </Menu>
  );
}

function AccountMenu({ email }: { email: string | undefined }) {
  const queryClient = useQueryClient();
  const [theme, setTheme] = useState(currentTheme);

  return (
    <Menu>
      <MenuTrigger asChild>
        <Button variant="ghost" size="sm" icon={CircleUser} aria-label="Menu akun" />
      </MenuTrigger>
      <MenuContent className="max-w-72">
        {email && <MenuLabel className="truncate">{email}</MenuLabel>}
        {email && <MenuSeparator />}
        <MenuItem
          onSelect={() => {
            const next = theme === 'dark' ? 'light' : 'dark';
            applyTheme(next, true);
            setTheme(next);
          }}
        >
          {theme === 'dark' ? (
            <Sun className="size-4" aria-hidden />
          ) : (
            <Moon className="size-4" aria-hidden />
          )}
          {theme === 'dark' ? 'Mode terang' : 'Mode gelap'}
        </MenuItem>
        <MenuItem
          onSelect={() => {
            void auth.signOut({ scope: 'local' }).then(() => {
              queryClient.clear();
            });
          }}
        >
          <LogOut className="size-4" aria-hidden />
          Keluar
        </MenuItem>
      </MenuContent>
    </Menu>
  );
}

export function AppLayout() {
  const me = useQuery(meQuery);
  const selected = useSelectedWorkspace();

  return (
    <div className="min-h-screen md:grid md:grid-cols-[15rem_minmax(0,1fr)]">
      <a
        href="#content"
        className="sr-only focus:not-sr-only focus:absolute focus:z-50 focus:bg-surface focus:p-2"
      >
        Lewati ke konten
      </a>
      <aside className="hidden border-r border-line-soft bg-surface py-4 md:sticky md:top-0 md:flex md:h-screen md:flex-col md:gap-6 md:px-3">
        <Brand className="px-3" />
        <Navigation />
      </aside>
      <div className="min-w-0">
        <header className="flex h-14 items-center gap-2 border-b border-line-soft bg-surface px-4">
          <MobileNavigation />
          <WorkspaceSwitcher selected={selected} />
          <div className="ml-auto">
            <AccountMenu email={me.data?.email} />
          </div>
        </header>
        {me.data?.messaging_mode === 'MOCK' && (
          <p role="status" className="bg-notice px-4 py-2 text-on-notice">
            Mode simulasi — tidak ada pesan WhatsApp yang dikirim.
          </p>
        )}
        <main id="content" tabIndex={-1} className="max-w-6xl space-y-6 p-4 outline-none md:p-6">
          {/* A new workspace remounts the page, so nothing of the previous one stays on screen. */}
          <Outlet key={selected ?? 'none'} />
        </main>
      </div>
    </div>
  );
}
