// Intentionally does not import ../e2e/fixtures: deployed apps have no /__test/reset.
import { test, expect } from '@playwright/test'

test('deployed API, preset catalogue and release identity are ready', async ({ request }) => {
  const health = await request.get('/api/v1/health')
  expect(health.status()).toBe(200)
  expect(await health.json()).toEqual({ status: 'ready' })
  const presets = await request.get('/api/v1/presets')
  expect(presets.status()).toBe(200)
  const catalogue = await presets.json()
  expect(Array.isArray(catalogue)).toBe(true)
  expect(catalogue.length).toBeGreaterThan(0)
  if (process.env.RELEASE_SHA) {
    const identity = await request.get('/release.json')
    expect(identity.status()).toBe(200)
    expect((await identity.json()).commit).toBe(process.env.RELEASE_SHA)
  }
  // The published API schema must not advertise test reset hooks.
  const schema = await request.get('/api/openapi.json')
  expect(schema.status()).toBe(200)
  expect(Object.keys((await schema.json()).paths)).not.toContain('/__test/reset')
})

test('upload, adjust and download a real JPEG through the deployed UI', async ({ page, request }) => {
  const errors: string[] = []
  page.on('pageerror', error => errors.push(error.name))
  // Keep bearer tokens in memory, never in assertion output or test attachments.
  let session: { image_id: string; access_token: string } | undefined
  page.on('response', async response => {
    if (new URL(response.url()).pathname === '/api/v1/images' && response.status() === 201) {
      session = await response.json()
    }
  })
  try {
    await page.goto('/')
    await expect(page.locator('h1')).toBeVisible()
    await page.goto('/studio')
    const bytes = await page.evaluate(() => {
      const canvas = document.createElement('canvas')
      canvas.width = 64; canvas.height = 48
      const context = canvas.getContext('2d')!
      const gradient = context.createLinearGradient(0, 0, 64, 48)
      gradient.addColorStop(0, '#204080'); gradient.addColorStop(1, '#e0b060')
      context.fillStyle = gradient; context.fillRect(0, 0, 64, 48)
      return canvas.toDataURL('image/png').split(',')[1]
    })
    const uploaded = page.waitForResponse(response =>
      new URL(response.url()).pathname === '/api/v1/images' && response.status() === 201)
    await page.getByLabel('Photograph file', { exact: true }).setInputFiles({
      name: 'release-smoke.png', mimeType: 'image/png', buffer: Buffer.from(bytes, 'base64'),
    })
    session = await (await uploaded).json()
    const brightness = page.getByLabel('Brightness', { exact: true })
    await brightness.fill('110')
    await expect(brightness).toHaveValue('110')
    const exportButton = page.getByRole('button', { name: 'Export image', exact: true })
    await expect(exportButton).toBeEnabled()
    await exportButton.click()
    const pending = page.waitForEvent('download')
    await page.getByRole('button', { name: 'Download JPEG', exact: true }).click()
    const download = await pending
    expect(await download.failure()).toBeNull()
    const stream = await download.createReadStream()
    expect(stream).not.toBeNull()
    const chunks: Buffer[] = []
    for await (const chunk of stream!) chunks.push(chunk)
    const jpeg = Buffer.concat(chunks)
    expect([...jpeg.subarray(0, 2)]).toEqual([255, 216])
    expect([...jpeg.subarray(-2)]).toEqual([255, 217])
    const dimensions = await page.evaluate(async bytes => {
      const bitmap = await createImageBitmap(new Blob([new Uint8Array(bytes)], { type: 'image/jpeg' }))
      const size = [bitmap.width, bitmap.height]
      bitmap.close()
      return size
    }, [...jpeg])
    expect(dimensions).toEqual([64, 48])
    expect(errors).toEqual([])
  } finally {
    if (session) {
      const removed = await request.delete(`/api/v1/images/${encodeURIComponent(session.image_id)}`, {
        headers: { Authorization: `Bearer ${session.access_token}` },
      })
      expect([204, 404, 410]).toContain(removed.status())
    }
  }
})
