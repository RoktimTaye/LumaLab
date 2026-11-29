import { defineConfig } from '@playwright/test'

const baseURL = process.env.RELEASE_BASE_URL
const apiURL = process.env.RELEASE_API_BASE_URL
const sha = process.env.RELEASE_SHA
if (!baseURL || !apiURL || !/^[a-f0-9]{40}$/.test(sha ?? '')) throw new Error('Missing release target identity')
for (const [value, suffix] of [[baseURL, '.vercel.app'], [apiURL, '.onrender.com']]) {
  const url = new URL(value)
  if (url.protocol !== 'https:' || url.origin !== value || !url.hostname.endsWith(suffix)
      || url.username || url.password || url.port) throw new Error('Invalid release origin')
}

export default defineConfig({
  testDir: './tests/release',
  testMatch: 'smoke.spec.ts',
  workers: 1,
  retries: 0,
  fullyParallel: false,
  timeout: 120_000,
  expect: { timeout: 30_000 },
  globalTimeout: 480_000,
  reporter: './tests/release/sanitized-reporter.ts',
  use: { baseURL, browserName: 'chromium', trace: 'off', video: 'off', screenshot: 'off',
         actionTimeout: 30_000, navigationTimeout: 60_000, acceptDownloads: true },
})
