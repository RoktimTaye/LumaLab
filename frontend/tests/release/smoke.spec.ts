import { test, expect } from '@playwright/test'

const api = process.env.RELEASE_API_BASE_URL!
const site = process.env.RELEASE_BASE_URL!
const sha = process.env.RELEASE_SHA!

test('candidate identity, SPA, browser CORS and upload-edit-export-delete', async ({ page, request }) => {
  const health = await request.get(`${api}/api/v1/health`)
  expect(health.status()).toBe(200)
  expect(await health.json()).toEqual({ status: 'ready' })
  const identity = await request.get(`${api}/api/v1/release`)
  expect((await identity.json()).commit).toBe(sha)
  const metadata = await request.get(`${site}/release.json`)
  expect(metadata.headers()['content-type']).toContain('application/json')
  expect(await metadata.json()).toEqual({ commit: sha, api_origin: api, resource_profile: 'free' })
  const openapi = await request.get(`${api}/api/openapi.json`)
  expect(openapi.status()).toBe(200)
  expect(Object.keys((await openapi.json()).paths).some(path => path.includes('__test'))).toBe(false)
  const presets = await request.get(`${api}/api/v1/presets`)
  expect(presets.status()).toBe(200)
  expect((await presets.json()).length).toBeGreaterThan(0)

  await page.goto('/')
  await expect(page.locator('h1')).toBeVisible()
  await expect(page.getByText(/Up to 5 MB/).first()).toBeVisible()
  await page.goto('/studio')
  await expect(page.getByRole('button', { name: 'Choose a photograph', exact: true })).toBeVisible()
  // A real static asset must stay an image under the SPA rewrite.
  const sample = await request.get(`${site}/images/alpine.jpg`)
  expect(sample.headers()['content-type']).toContain('image/jpeg')
  const dimensions = await page.evaluate(async () => {
    const image = new Image()
    image.src = '/images/alpine.jpg'
    await image.decode()
    return [image.width, image.height]
  })
  expect(dimensions).toEqual([1600, 1067])
  expect(dimensions[0] * dimensions[1]).toBeLessThanOrEqual(2_000_000)

  // Generate only synthetic image bytes in memory; never use production photos.
  const png = await page.evaluate(() => {
    const canvas = document.createElement('canvas')
    canvas.width = 48; canvas.height = 32
    const context = canvas.getContext('2d')!
    context.fillStyle = '#608090'; context.fillRect(0, 0, 48, 32)
    return canvas.toDataURL('image/png').split(',')[1]
  })
  let session: { image_id: string; access_token: string } | undefined
  try {
    const uploaded = page.waitForResponse(response => response.url() === `${api}/api/v1/images` && response.request().method() === 'POST')
    await page.getByLabel('Photograph file', { exact: true }).setInputFiles({ name: 'release-smoke.png', mimeType: 'image/png', buffer: Buffer.from(png, 'base64') })
    const response = await uploaded
    if (response.status() === 201) session = await response.json()
    expect(response.status()).toBe(201)
    expect(response.headers()['access-control-allow-origin']).toBe(site)
    expect(new URL(response.url()).origin).toBe(api)
    await expect(page.getByRole('region', { name: 'Photograph workspace' }).getByRole('status')).toHaveText('Preview is up to date.')
    const preview = page.waitForResponse(response => response.url().endsWith('/preview')
      && response.request().method() === 'POST' && response.request().postDataJSON()?.adjustments?.brightness === 120)
    await page.getByLabel('Brightness', { exact: true }).fill('120')
    expect((await preview).status()).toBe(200)
    await expect(page.getByRole('region', { name: 'Photograph workspace' }).getByRole('status')).toHaveText('Preview is up to date.')
    await page.getByRole('button', { name: /^(Export image|Export)$/ }).click()
    const exported = page.waitForResponse(response => response.url().endsWith('/export'))
    const download = page.waitForEvent('download')
    await page.getByRole('button', { name: 'Download JPEG' }).click()
    const jpeg = await exported
    expect(jpeg.status()).toBe(200)
    expect(jpeg.headers()['content-type']).toContain('image/jpeg')
    const bytes = await jpeg.body()
    expect([...bytes.subarray(0, 3)]).toEqual([255, 216, 255])
    expect(bytes.length).toBeGreaterThan(100)
    const exportedSize = await page.evaluate(async base64 => {
      const blob = await (await fetch(`data:image/jpeg;base64,${base64}`)).blob()
      const bitmap = await createImageBitmap(blob)
      const canvas = document.createElement('canvas')
      canvas.width = bitmap.width; canvas.height = bitmap.height
      const context = canvas.getContext('2d')!
      context.drawImage(bitmap, 0, 0)
      const result = { dimensions: [bitmap.width, bitmap.height], red: context.getImageData(24, 16, 1, 1).data[0] }
      bitmap.close()
      return result
    }, bytes.toString('base64'))
    expect(exportedSize.dimensions).toEqual([48, 32])
    expect(exportedSize.red).toBeGreaterThan(101) // Original synthetic red channel is 96.
    expect(await (await download).failure()).toBeNull()
  } finally {
    if (session) {
      // Browser fetch exercises preflight for Authorization and DELETE too.
      const result = await page.evaluate(async ({ api, session }) => {
        const response = await fetch(`${api}/api/v1/images/${session.image_id}`, {
          method: 'DELETE', headers: { Authorization: `Bearer ${session.access_token}` },
        })
        return response.status
      }, { api, session })
      expect(result).toBe(204)
    }
  }
  // Client rejection must be clear and must not send a 5 MB upload to hosting.
  let unexpectedUpload = false
  page.on('request', r => { if (r.method() === 'POST' && r.url() === `${api}/api/v1/images`) unexpectedUpload = true })
  await page.getByLabel('Photograph file', { exact: true }).setInputFiles({ name: 'oversize.png', mimeType: 'image/png', buffer: Buffer.alloc(5_000_001) })
  await expect(page.getByRole('alert')).toContainText('5 MB')
  expect(unexpectedUpload).toBe(false)
  // Verify the API independently enforces its public free limit with browser CORS.
  const rejected = await page.evaluate(async api => {
    const form = new FormData()
    form.append('file', new Blob([new Uint8Array(5_000_001)], { type: 'image/png' }), 'oversize.png')
    const response = await fetch(`${api}/api/v1/images`, { method: 'POST', body: form })
    return response.status
  }, api)
  expect(rejected).toBe(413)
})
