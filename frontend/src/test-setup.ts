import '@testing-library/jest-dom/vitest';
import { cleanup } from '@testing-library/react';
import { afterEach, vi } from 'vitest';

// jsdom has no matchMedia.
vi.stubGlobal('matchMedia', () => ({ matches: false }));

afterEach(() => {
  cleanup();
  localStorage.clear();
});
