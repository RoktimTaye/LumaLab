import { afterEach, expect, test, vi } from 'vitest'

afterEach(() => { vi.unstubAllEnvs(); vi.resetModules() })

test('free deployment advertises and enforces the smaller upload budget', async () => {
  vi.stubEnv('VITE_RESOURCE_PROFILE', 'free')
  const { UPLOAD_LIMITS, UPLOAD_LIMIT_LABELS } = await import('../../src/lib/uploadLimits')
  expect(UPLOAD_LIMIT_LABELS).toEqual({ megabytes: 5, megapixels: 2, side: '2,048' })
  const { inspectFile } = await import('../../src/lib/editor')
  const jpeg = new Uint8Array([255, 216, 255])
  expect(inspectFile(jpeg, 'image.jpg', UPLOAD_LIMITS.bytes)).toBe('JPEG')
  expect(() => inspectFile(jpeg, 'image.jpg', UPLOAD_LIMITS.bytes + 1)).toThrow('exceeds 5 MB')
})
