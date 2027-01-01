// Copy to tests/verification-playwright/playwright.ci.config.ts
// Proof run against an already-deployed app: every test keeps its trace.
// It does not import playwright.config.ts, which starts a local server. Copy over
// the settings your specs depend on (testIdAttribute, timeouts, headers).
// A trace records request cookies and headers, so treat it like the sign-in state itself.
import { defineConfig, devices } from '@playwright/test';

const baseURL = process.env.VERIFICATION_BASE_URL;
if (!baseURL) throw new Error('VERIFICATION_BASE_URL is not set');

export default defineConfig({
  testDir: '.',
  outputDir: 'test-results',
  forbidOnly: true,
  retries: 0,
  workers: 1,
  reporter: 'list',
  use: { baseURL, trace: 'on' },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'] } }],
});
