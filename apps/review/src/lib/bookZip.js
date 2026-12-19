// Client-side per-book image ZIP packager: fetches a book's JSON index and its hosted WebP
// crop and page images at a paced rate (safely under Cloudflare's 300 req / 10s edge rule),
// packs them with `index.tsv` and `index.json` in uncompressed STORE-mode ZIP format (WebP
// is already compressed), and triggers a browser download.

const exportJsonUrl = id => '/atlas/books/' + encodeURIComponent(id) + '/export?format=json'

const HOSTED_MEDIA_RE = /^\/atlas\/media\/[a-f0-9]{64}\.webp$/
const DEFAULT_CONCURRENCY = 6
const DEFAULT_MIN_INTERVAL_MS = 45 // <= 22 req/s, well under 300 req / 10s edge limit
const MAX_RETRIES = 3

const encoder = new TextEncoder()

// Standard IEEE 802.3 CRC-32 table.
const CRC_TABLE = new Uint32Array(256)
for (let i = 0; i < 256; i++) {
  let c = i
  for (let k = 0; k < 8; k++) c = (c & 1) ? (0xedb88320 ^ (c >>> 1)) : (c >>> 1)
  CRC_TABLE[i] = c >>> 0
}

export function crc32(bytes) {
  let c = 0xffffffff
  for (let i = 0; i < bytes.length; i++) c = CRC_TABLE[(c ^ bytes[i]) & 0xff] ^ (c >>> 8)
  return (c ^ 0xffffffff) >>> 0
}

export function safeStem(value, fallback = 'item') {
  return String(value ?? '').replace(/[^a-zA-Z0-9._-]+/g, '_').replace(/^_+|_+$/g, '') || fallback
}

function dosDateTime(date = new Date()) {
  const year = Math.max(1980, date.getFullYear()) - 1980
  const dosDate = ((year & 0x7f) << 9) | (((date.getMonth() + 1) & 0x0f) << 5) | (date.getDate() & 0x1f)
  const dosTime = ((date.getHours() & 0x1f) << 11) | ((date.getMinutes() & 0x3f) << 5) | ((date.getSeconds() >> 1) & 0x1f)
  return { dosDate, dosTime }
}

const MAX_ZIP_ENTRIES = 0xffff
const MAX_ZIP_UINT32 = 0xffffffff

/** Build a valid uncompressed (STORE) ZIP archive from `{ name, data: Uint8Array }` entries. */
export function buildZip(entries, now = new Date()) {
  if (entries.length > MAX_ZIP_ENTRIES) {
    throw new Error(`ZIP archive exceeds ${MAX_ZIP_ENTRIES} entries (${entries.length}).`)
  }
  const { dosDate, dosTime } = dosDateTime(now)
  const localParts = []
  const centralParts = []
  let offset = 0

  for (const entry of entries) {
    const nameBytes = encoder.encode(entry.name)
    const data = entry.data instanceof Uint8Array ? entry.data : new Uint8Array(entry.data)
    const crc = crc32(data)
    const size = data.byteLength
    if (size > MAX_ZIP_UINT32 || offset > MAX_ZIP_UINT32) {
      throw new Error('ZIP archive exceeds 4 GiB standard ZIP limit.')
    }

    const local = new Uint8Array(30 + nameBytes.length)
    const lv = new DataView(local.buffer)
    lv.setUint32(0, 0x04034b50, true) // Local file header signature
    lv.setUint16(4, 20, true) // Version needed to extract (2.0)
    lv.setUint16(6, 0x0800, true) // General purpose bit flag: UTF-8 filename
    lv.setUint16(8, 0, true) // Compression method: 0 (STORE)
    lv.setUint16(10, dosTime, true)
    lv.setUint16(12, dosDate, true)
    lv.setUint32(14, crc, true)
    lv.setUint32(18, size, true)
    lv.setUint32(22, size, true)
    lv.setUint16(26, nameBytes.length, true)
    lv.setUint16(28, 0, true)
    local.set(nameBytes, 30)
    localParts.push(local, data)

    const central = new Uint8Array(46 + nameBytes.length)
    const cv = new DataView(central.buffer)
    cv.setUint32(0, 0x02014b50, true) // Central directory header signature
    cv.setUint16(4, 20, true) // Version made by
    cv.setUint16(6, 20, true) // Version needed
    cv.setUint16(8, 0x0800, true) // UTF-8 flag
    cv.setUint16(10, 0, true) // STORE
    cv.setUint16(12, dosTime, true)
    cv.setUint16(14, dosDate, true)
    cv.setUint32(16, crc, true)
    cv.setUint32(20, size, true)
    cv.setUint32(24, size, true)
    cv.setUint16(28, nameBytes.length, true)
    cv.setUint16(30, 0, true)
    cv.setUint16(32, 0, true)
    cv.setUint16(34, 0, true)
    cv.setUint16(36, 0, true)
    cv.setUint32(38, 0, true)
    cv.setUint32(42, offset, true)
    central.set(nameBytes, 46)
    centralParts.push(central)

    offset += local.byteLength + size
  }

  let centralSize = 0
  for (const part of centralParts) centralSize += part.byteLength
  if (offset > MAX_ZIP_UINT32 || centralSize > MAX_ZIP_UINT32) {
    throw new Error('ZIP archive exceeds 4 GiB standard ZIP limit.')
  }

  const eocd = new Uint8Array(22)
  const ev = new DataView(eocd.buffer)
  ev.setUint32(0, 0x06054b50, true) // End of central directory signature
  ev.setUint16(4, 0, true)
  ev.setUint16(6, 0, true)
  ev.setUint16(8, entries.length, true)
  ev.setUint16(10, entries.length, true)
  ev.setUint32(12, centralSize, true)
  ev.setUint32(16, offset, true)
  ev.setUint16(20, 0, true)

  return new Blob([...localParts, ...centralParts, eocd], { type: 'application/zip' })
}

const tsvCell = value => value === null || value === undefined ? '' : String(value).replace(/[\t\r\n]+/g, ' ')

function formatZipTsv(bookKey, items) {
  const lines = [
    'id\tchar\thead\tcode_point\tbook\tpage_id\tpage_number\tline_id\tx\ty\tw\th\tstate\timage\tpage_image\tpage_width\tpage_height\tcontext_image\timage_file\tpage_image_file',
  ]
  for (const item of items) {
    lines.push([
      tsvCell(item.id),
      tsvCell(item.char),
      tsvCell(item.head),
      tsvCell(item.code_point),
      tsvCell(bookKey),
      tsvCell(item.page_id),
      tsvCell(item.page_number),
      tsvCell(item.line_id),
      tsvCell(item.box?.x),
      tsvCell(item.box?.y),
      tsvCell(item.box?.w),
      tsvCell(item.box?.h),
      tsvCell(item.state),
      tsvCell(item.image),
      tsvCell(item.page_image),
      tsvCell(item.page_width),
      tsvCell(item.page_height),
      tsvCell(item.context_image),
      tsvCell(item.image_file),
      tsvCell(item.page_image_file),
    ].join('\t'))
  }
  return lines.join('\n') + '\n'
}

function sleep(ms, signal) {
  if (ms <= 0) return Promise.resolve()
  return new Promise((resolve, reject) => {
    if (signal?.aborted) return reject(new DOMException('Aborted', 'AbortError'))
    const timer = setTimeout(() => { signal?.removeEventListener('abort', onAbort); resolve() }, ms)
    const onAbort = () => { clearTimeout(timer); reject(new DOMException('Aborted', 'AbortError')) }
    signal?.addEventListener('abort', onAbort, { once: true })
  })
}

async function fetchBytesWithRetry(url, { fetchImpl, signal, sleepImpl }) {
  for (let attempt = 0; attempt <= MAX_RETRIES; attempt++) {
    if (signal?.aborted) throw new DOMException('Aborted', 'AbortError')
    try {
      const res = await fetchImpl(url, { signal })
      if (res.ok) return new Uint8Array(await res.arrayBuffer())
      if (res.status === 404) return null
      if ((res.status === 429 || res.status >= 500) && attempt < MAX_RETRIES) {
        const retryAfter = Number(res.headers?.get?.('retry-after'))
        const waitMs = Number.isFinite(retryAfter) && retryAfter > 0
          ? Math.min(retryAfter * 1000, 65_000)
          : (attempt + 1) * 1500
        await sleepImpl(waitMs, signal)
        continue
      }
      return null
    } catch (error) {
      if (error?.name === 'AbortError' || signal?.aborted) throw error
      if (attempt < MAX_RETRIES) {
        await sleepImpl((attempt + 1) * 1000, signal)
        continue
      }
      return null
    }
  }
  return null
}

/**
 * Assemble a book's images + index into a ZIP Blob (`{ blob, filename, downloaded, skipped, total }`).
 * Only fetches same-origin hosted `/atlas/media/*.webp` assets; external IIIF URLs remain in `index.tsv`/`index.json`.
 */
export async function buildBookImagesZip(bookId, {
  onProgress = () => {},
  signal,
  fetchImpl = fetch,
  concurrency = DEFAULT_CONCURRENCY,
  minIntervalMs = DEFAULT_MIN_INTERVAL_MS,
  sleepImpl = sleep,
} = {}) {
  const indexRes = await fetchImpl(exportJsonUrl(bookId), { signal })
  if (!indexRes.ok) {
    let message = `Export failed (${indexRes.status})`
    try { const err = await indexRes.json(); if (err?.detail) message = err.detail } catch { /* ignore */ }
    throw new Error(message)
  }
  const payload = await indexRes.json()
  const items = Array.isArray(payload.items) ? payload.items : []

  // Collect unique hosted media fetches: hosted full pages first, then individual crops.
  const tasks = []
  const pageUrlToFile = new Map()
  const cropUrlToFile = new Map()
  const usedPageNames = new Set()

  for (const item of items) {
    if (HOSTED_MEDIA_RE.test(item.page_image ?? '') && !pageUrlToFile.has(item.page_image)) {
      let base = safeStem(item.page_id || (item.page_number != null ? `p${String(item.page_number).padStart(4, '0')}` : 'page'), 'page')
      let name = `pages/${base}.webp`
      for (let n = 2; usedPageNames.has(name); n++) name = `pages/${base}_${n}.webp`
      usedPageNames.add(name)
      pageUrlToFile.set(item.page_image, name)
      tasks.push({ url: item.page_image, name, kind: 'page' })
    }
  }
  for (const item of items) {
    if (HOSTED_MEDIA_RE.test(item.image ?? '')) {
      const existing = cropUrlToFile.get(item.image)
      if (!existing) {
        const name = `crops/${safeStem(item.id, 'crop')}.webp`
        cropUrlToFile.set(item.image, name)
        tasks.push({ url: item.image, name, kind: 'crop' })
      }
    }
  }

  const total = tasks.length
  let done = 0
  let skipped = 0
  onProgress({ done, total, phase: 'downloading' })

  const downloadedFiles = new Map()
  let cursor = 0
  let nextSlotAt = 0

  async function worker() {
    while (true) {
      if (signal?.aborted) throw new DOMException('Aborted', 'AbortError')
      const idx = cursor++
      if (idx >= tasks.length) return
      const task = tasks[idx]
      if (minIntervalMs > 0) {
        const now = Date.now()
        const scheduled = Math.max(now, nextSlotAt)
        nextSlotAt = scheduled + minIntervalMs
        if (scheduled > now) await sleepImpl(scheduled - now, signal)
      }
      const bytes = await fetchBytesWithRetry(task.url, { fetchImpl, signal, sleepImpl })
      if (bytes) downloadedFiles.set(task.name, bytes)
      else skipped++
      done++
      onProgress({ done, total, phase: 'downloading' })
    }
  }

  const workerCount = Math.min(Math.max(1, concurrency), Math.max(1, tasks.length))
  await Promise.all(Array.from({ length: workerCount }, () => worker()))

  if (total > 0 && downloadedFiles.size === 0) {
    throw new Error('Could not download any images; please try again later.')
  }

  onProgress({ done: total, total, phase: 'packing' })

  const enrichedItems = items.map(item => {
    const imgFile = cropUrlToFile.get(item.image)
    const pageFile = pageUrlToFile.get(item.page_image)
    return {
      ...item,
      image_file: imgFile && downloadedFiles.has(imgFile) ? imgFile : '',
      page_image_file: pageFile && downloadedFiles.has(pageFile) ? pageFile : '',
    }
  })

  const entries = [
    { name: 'index.tsv', data: encoder.encode(formatZipTsv(payload.book?.id ?? bookId, enrichedItems)) },
    { name: 'index.json', data: encoder.encode(JSON.stringify({ ...payload, items: enrichedItems })) },
    ...tasks.flatMap(task => {
      const data = downloadedFiles.get(task.name)
      return data ? [{ name: task.name, data }] : []
    }),
  ]

  const blob = buildZip(entries)
  const filename = `${safeStem(payload.book?.id ?? bookId, 'book')}-images.zip`
  return { blob, filename, downloaded: downloadedFiles.size, skipped, total }
}

/** Build and trigger a browser download of `<book>-images.zip`. */
export async function downloadBookImagesZip(bookId, options = {}) {
  const result = await buildBookImagesZip(bookId, options)
  const url = URL.createObjectURL(result.blob)
  try {
    const link = document.createElement('a')
    link.href = url
    link.download = result.filename
    document.body.appendChild(link)
    link.click()
    link.remove()
  } finally {
    setTimeout(() => URL.revokeObjectURL(url), 10_000)
  }
  return result
}
