// Build-time profile must match the API environment. No automatic downscaling:
// users choose whether to supply a smaller photograph.
const free = import.meta.env.VITE_RESOURCE_PROFILE === 'free'

export const UPLOAD_LIMITS = {
  bytes: free ? 5_000_000 : 10_000_000,
  pixels: free ? 2_000_000 : 24_000_000,
  side: free ? 2_048 : 10_000,
}

export const UPLOAD_LIMIT_LABELS = {
  megabytes: UPLOAD_LIMITS.bytes / 1_000_000,
  megapixels: UPLOAD_LIMITS.pixels / 1_000_000,
  side: UPLOAD_LIMITS.side.toLocaleString('en-US'),
}
