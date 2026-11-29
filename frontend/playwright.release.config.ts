import { defineConfig } from '@playwright/test'

const target = process.env.RELEASE_BASE_URL
if (!target) throw new Error('RELEASE_BASE_URL is required; never default to production')
const url = new URL(target)
if (url.username || url.password || url.search || url.hash || url.pathname !== '/') {
  throw new Error('RELEASE_BASE_URL must be an origin without credentials')
}
if (url.protocol !== 'https:' && !(url.protocol === 'http:' && ['127.0.0.1', 'localhost'].includes(url.hostname))) {
  throw new Error('Use HTTPS for remote release checks')
}
if (process.env.RELEASE_API_BASE_URL) {
  const api = new URL(process.env.RELEASE_API_BASE_URL)
  if (api.username || api.password || api.search || api.hash || api.pathname !== '/' ||
      (api.protocol !== 'https:' && !(api.protocol === 'http:' && ['127.0.0.1', 'localhost'].includes(api.hostname)))) {
    throw new Error('RELEASE_API_BASE_URL must be an HTTPS origin, or HTTP loopback for tests')
  }
}

export default defineConfig({
  testDir: './tests/release',
  fullyParallel: false,
  workers: 1,
  retries: 0,
  timeout: 90_000,
  expect: { timeout: 20_000 },
  // Live responses contain private image tokens. Do not publish traces or HARs.
  reporter: [['list'], ['junit', { outputFile: process.env.RELEASE_JUNIT_PATH ?? 'release-results/junit.xml' }]],
  outputDir: 'release-results/browser',
  use: {
    baseURL: url.origin,
    browserName: 'chromium',
    channel: process.env.PLAYWRIGHT_CHANNEL,
    headless: true,
    trace: 'off',
    video: 'off',
    screenshot: 'only-on-failure',
    acceptDownloads: true,
    viewport: { width: 1440, height: 900 },
  },
})
