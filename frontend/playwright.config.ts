import { defineConfig } from '@playwright/test';

/** Needs the running stack: `make up`, then `make e2e`. */
export default defineConfig({
  testDir: './e2e',
  workers: 1,
  forbidOnly: !!process.env.CI,
  retries: 0,
  reporter: [['list'], ['html', { open: 'never' }]],
  use: { baseURL: 'http://localhost:5173', trace: 'retain-on-failure', locale: 'id-ID' },
});
