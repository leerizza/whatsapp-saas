const KEY = 'theme';

export type Theme = 'light' | 'dark';

export function currentTheme(): Theme {
  const saved = localStorage.getItem(KEY);
  if (saved === 'light' || saved === 'dark') return saved;
  return window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
}

export function applyTheme(theme: Theme, save = false) {
  document.documentElement.classList.toggle('dark', theme === 'dark');
  if (save) localStorage.setItem(KEY, theme);
}
