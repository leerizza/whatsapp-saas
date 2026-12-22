/** Shared components of roadmap phase 2b.2: behaviour, labelling and axe. */
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import axe from 'axe-core';
import { Plus } from 'lucide-react';
import { describe, expect, test, vi } from 'vitest';
import { cn } from '../lib/utils';
import { Menu, MenuContent, MenuItem, MoreActions } from './menu';
import { Empty, ErrorState, Loading } from './states';
import { Badge, STATUS, StatusBadge, statusText, type StatusKind } from './status';
import { Button, Field, Select, Textarea } from './ui';

async function expectAccessible(container: HTMLElement) {
  // jsdom has no layout; colour contrast is checked by src/styles/tokens.test.ts. The
  // landmark rule does not apply: these components are rendered outside any page.
  const { violations } = await axe.run(container, {
    rules: { 'color-contrast': { enabled: false }, region: { enabled: false } },
  });
  expect(violations.map((violation) => violation.id)).toEqual([]);
}

describe('Button', () => {
  test('variants, sizes and a hidden icon', async () => {
    const { container } = render(
      <div>
        <Button icon={Plus}>Tambah kontak</Button>
        <Button variant="secondary" size="sm">
          Batal
        </Button>
        <Button variant="danger">Arsipkan</Button>
        <Button variant="ghost" icon={Plus} aria-label="Tambah grup" />
      </div>,
    );
    expect(screen.getByRole('button', { name: 'Tambah kontak' })).toHaveAttribute('type', 'button');
    expect(screen.getByRole('button', { name: 'Tambah grup' })).toBeVisible();
    for (const icon of container.querySelectorAll('svg')) {
      expect(icon).toHaveAttribute('aria-hidden', 'true');
    }
    await expectAccessible(container);
  });

  test('a caller class wins over the default', () => {
    render(<Button className="w-full px-6">Masuk</Button>);
    const button = screen.getByRole('button', { name: 'Masuk' });
    expect(button).toHaveClass('w-full', 'px-6');
    expect(button).not.toHaveClass('px-3');
  });
});

test('tailwind-merge keeps a D24 text size next to a colour', () => {
  expect(cn('text-caption text-accent')).toBe('text-caption text-accent');
  expect(cn('text-caption', 'text-title')).toBe('text-title');
  expect(cn('shadow-overlay', 'shadow-none')).toBe('shadow-none');
});

describe('form fields', () => {
  test('hint and error are tied to the control', async () => {
    const { container } = render(
      <form>
        <Field label="Nama lengkap" hint="Sesuai KTP." error="Nama wajib diisi." />
        <Textarea label="Isi pesan" hint="Gunakan {{1}}." />
        <Select label="Grup" error="Pilih grup." options={[['a', 'Langganan']]} />
      </form>,
    );
    const name = screen.getByLabelText('Nama lengkap');
    expect(name).toBeInvalid();
    expect(name).toHaveAccessibleDescription('Sesuai KTP. Nama wajib diisi.');
    expect(screen.getByLabelText('Isi pesan')).not.toBeInvalid();
    expect(screen.getByLabelText('Isi pesan')).toHaveAccessibleDescription('Gunakan {{1}}.');
    expect(screen.getByLabelText('Grup')).toHaveAccessibleDescription('Pilih grup.');
    await expectAccessible(container);
  });
});

describe('status badge', () => {
  const kinds = Object.keys(STATUS) as StatusKind[];

  test.each(kinds)('every %s status has a label and a hidden icon', async (kind) => {
    const values = Object.keys(STATUS[kind]) as (keyof (typeof STATUS)[typeof kind])[];
    const { container } = render(
      <ul>
        {values.map((value) => (
          <li key={String(value)}>
            <StatusBadge kind={kind} value={value} />
          </li>
        ))}
      </ul>,
    );
    for (const value of values) {
      expect(screen.getByText(statusText(kind, value))).toBeVisible();
    }
    expect(container.querySelectorAll('svg[aria-hidden="true"]')).toHaveLength(values.length);
    await expectAccessible(container);
  });

  test('an unexpected value is shown as it is', () => {
    render(<StatusBadge kind="webhook" value={'PAUSED' as 'ACTIVE'} />);
    expect(screen.getByText('PAUSED')).toBeVisible();
  });

  test('the progress tone stops spinning when motion is reduced', () => {
    const { container } = render(<Badge tone="progress">Sedang diajukan…</Badge>);
    expect(container.querySelector('svg')).toHaveClass('motion-reduce:animate-none');
  });
});

describe('states', () => {
  test('loading and empty are announced', async () => {
    const { container } = render(
      <div>
        <Loading />
        <Empty>Belum ada grup.</Empty>
      </div>,
    );
    const [loading, empty] = screen.getAllByRole('status');
    expect(loading).toHaveTextContent('Memuat…');
    expect(empty).toHaveTextContent('Belum ada grup.');
    await expectAccessible(container);
  });

  test('an error offers a retry only when one is given', async () => {
    const retry = vi.fn();
    const { rerender } = render(<ErrorState error="Koneksi terputus." />);
    expect(screen.getByText('Koneksi terputus.')).toBeVisible();
    expect(screen.queryByRole('button', { name: 'Coba lagi' })).not.toBeInTheDocument();
    rerender(<ErrorState error="Koneksi terputus." onRetry={retry} />);
    await userEvent.click(screen.getByRole('button', { name: 'Coba lagi' }));
    expect(retry).toHaveBeenCalledOnce();
  });
});

describe('row actions menu', () => {
  test('keyboard opens it, selects an item and returns focus', async () => {
    const user = userEvent.setup();
    const archive = vi.fn();
    const { container } = render(
      <Menu>
        <MoreActions label="Tindakan lain untuk Siti Sintetis" />
        <MenuContent>
          <MenuItem>Ubah</MenuItem>
          <MenuItem disabled>Kirim ke penyedia</MenuItem>
          <MenuItem danger onSelect={archive}>
            Arsipkan
          </MenuItem>
        </MenuContent>
      </Menu>,
    );
    await expectAccessible(container);
    const trigger = screen.getByRole('button', { name: 'Tindakan lain untuk Siti Sintetis' });
    trigger.focus();
    await user.keyboard('{Enter}');
    const menu = await screen.findByRole('menu');
    const items = within(menu).getAllByRole('menuitem');
    expect(items.map((item) => item.textContent)).toEqual([
      'Ubah',
      'Kirim ke penyedia',
      'Arsipkan',
    ]);
    expect(items[1]).toHaveAttribute('aria-disabled', 'true');
    await expectAccessible(document.body);

    await user.click(within(menu).getByRole('menuitem', { name: 'Arsipkan' }));
    expect(archive).toHaveBeenCalledOnce();
    expect(screen.queryByRole('menu')).not.toBeInTheDocument();
    expect(trigger).toHaveFocus();

    await user.keyboard('{Enter}');
    await screen.findByRole('menu');
    await user.keyboard('{Escape}');
    expect(screen.queryByRole('menu')).not.toBeInTheDocument();
    expect(trigger).toHaveFocus();
  });
});
