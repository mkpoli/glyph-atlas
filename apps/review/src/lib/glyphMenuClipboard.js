// Clipboard and download helpers for crop and whole-page images.
// Browsers only reliably accept `image/png` in ClipboardItem, so WebP/JPEG scans are transcoded
// to PNG on a canvas while keeping `navigator.clipboard.write()` inside the click gesture.

export function canCopyImage() {
  return typeof navigator !== 'undefined'
    && typeof navigator.clipboard?.write === 'function'
    && typeof ClipboardItem === 'function'
}

async function decodeToCanvasPng(blob) {
  if (typeof createImageBitmap === 'function' && typeof OffscreenCanvas === 'function') {
    const bitmap = await createImageBitmap(blob)
    try {
      const canvas = new OffscreenCanvas(bitmap.width, bitmap.height)
      const ctx = canvas.getContext('2d')
      if (!ctx) throw new Error('Canvas 2D context unavailable')
      ctx.drawImage(bitmap, 0, 0)
      return await canvas.convertToBlob({ type: 'image/png' })
    } finally {
      bitmap.close?.()
    }
  }
  const objectUrl = URL.createObjectURL(blob)
  try {
    const img = await new Promise((resolve, reject) => {
      const el = new Image()
      el.onload = () => resolve(el)
      el.onerror = () => reject(new Error('Image decode failed'))
      el.src = objectUrl
    })
    const canvas = document.createElement('canvas')
    canvas.width = img.naturalWidth
    canvas.height = img.naturalHeight
    const ctx = canvas.getContext('2d')
    if (!ctx) throw new Error('Canvas 2D context unavailable')
    ctx.drawImage(img, 0, 0)
    const png = await new Promise(resolve => canvas.toBlob(resolve, 'image/png'))
    if (!png) throw new Error('PNG encoding failed')
    return png
  } finally {
    URL.revokeObjectURL(objectUrl)
  }
}

export async function blobToPng(blob) {
  if (!blob) throw new Error('Empty image')
  if (blob.type === 'image/png') return blob
  return decodeToCanvasPng(blob)
}

export async function fetchImageBlob(resolveUrl) {
  const url = typeof resolveUrl === 'function' ? await resolveUrl() : resolveUrl
  if (!url) throw new Error('Missing image URL')
  const response = await fetch(url)
  if (!response.ok) throw new Error(`Image fetch failed (${response.status})`)
  return { blob: await response.blob(), url }
}

/** Copies an image (sync URL or async URL resolver) as PNG to the system clipboard. */
export async function copyImageToClipboard(resolveUrl) {
  if (!canCopyImage()) throw new Error('Image clipboard unsupported')
  const pngPromise = Promise.resolve().then(async () => {
    const { blob } = await fetchImageBlob(resolveUrl)
    return blobToPng(blob)
  })
  try {
    await navigator.clipboard.write([new ClipboardItem({ 'image/png': pngPromise })])
  } catch (firstError) {
    const pngBlob = await pngPromise
    if (!pngBlob) throw firstError
    await navigator.clipboard.write([new ClipboardItem({ 'image/png': pngBlob })])
  }
}

/** Downloads an image as a file; falls back to opening the URL in a new tab if fetch is blocked. */
export async function downloadImage(resolveUrl, filename) {
  const url = typeof resolveUrl === 'function' ? await resolveUrl() : resolveUrl
  if (!url) return false
  try {
    const response = await fetch(url)
    if (!response.ok) throw new Error(`HTTP ${response.status}`)
    const blob = await response.blob()
    const objectUrl = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = objectUrl
    link.download = filename
    link.rel = 'noopener'
    document.body.append(link)
    link.click()
    link.remove()
    setTimeout(() => URL.revokeObjectURL(objectUrl), 1000)
    return true
  } catch {
    window.open(url, '_blank', 'noopener')
    return false
  }
}
