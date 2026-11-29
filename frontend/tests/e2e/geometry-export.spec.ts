import { test, expect } from './fixtures'

for (const geometry of [{ rotation: true, straighten: false, crop: false }, { rotation: false, straighten: true, crop: false }, { rotation: true, straighten: true, crop: true }]) {
  test(`export resolution matches JPEG bytes: ${JSON.stringify(geometry)}`, async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 })
    await page.goto('/studio')
    await page.getByRole('button', { name: 'Try a sample photograph' }).click()
    const exportButton = page.getByRole('button', { name: 'Export image', exact: true })
    await expect(exportButton).toBeEnabled()
    if (geometry.crop) {
      await page.getByRole('button', { name: 'Crop', exact: true }).click()
      await page.getByLabel('Aspect ratio', { exact: true }).selectOption('4:3')
      await page.getByRole('button', { name: 'Apply crop' }).click()
      await expect(exportButton).toBeEnabled()
    }
    await page.locator('summary').filter({ hasText: 'Rotate & straighten' }).click()
    if (geometry.rotation) await page.getByRole('button', { name: 'Rotate right', exact: true }).click()
    if (geometry.straighten) await page.locator('#straighten').fill('15')
    await expect(exportButton).toBeEnabled()
    await exportButton.click()
    const resolution = await page.getByRole('dialog').locator('dl > div').filter({ has: page.locator('dt', { hasText: 'Resolution' }) }).locator('dd').innerText()
    const pending = page.waitForEvent('download')
    await page.getByRole('button', { name: 'Download JPEG' }).click()
    const download = await pending
    expect(await download.failure()).toBeNull()
    const stream = await download.createReadStream()
    const chunks: Buffer[] = []
    for await (const chunk of stream!) chunks.push(chunk)
    const size = await page.evaluate(async bytes => {
      const image = await createImageBitmap(new Blob([new Uint8Array(bytes)], { type: 'image/jpeg' }))
      const result = `${image.width} × ${image.height}`
      image.close()
      return result
    }, [...Buffer.concat(chunks)])
    expect(resolution).toBe(size)
  })
}
