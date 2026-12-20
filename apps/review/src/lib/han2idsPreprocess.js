// Pure image preprocessing and IDS component extraction for han2ids crop character detection.

export const MODEL_SIZE = 224
const IDC = /[⿰-⿿㇯〾]/gu
const clamp = (value, min, max) => Math.min(max, Math.max(min, value))

/** Otsu threshold over a 256-bin luminance histogram. */
export function otsu(histogram, total) {
  if (!total) return 127
  let sum = 0
  for (let v = 0; v < 256; v += 1) sum += v * histogram[v]
  let wb = 0
  let sb = 0
  let best = -1
  let threshold = 127
  for (let v = 0; v < 256; v += 1) {
    wb += histogram[v]
    if (!wb) continue
    const wf = total - wb
    if (!wf) break
    sb += v * histogram[v]
    const mb = sb / wb
    const mf = (sum - sb) / wf
    const between = wb * wf * (mb - mf) ** 2
    if (between > best) {
      best = between
      threshold = v
    }
  }
  return threshold
}

/** Extract non-operator component characters from an IDS string for component lookup. */
export function idsComponents(ids) {
  if (!ids) return ''
  return ids.replace(IDC, '').replace(/[？?]/g, '')
}

/**
 * Resolve matching encoded characters and full search items for a predicted IDS.
 * Tries the full IDS first, then supplements with stripped components when fewer than 2
 * single-character candidates matched.
 */
export async function lookupIdsCandidates(ids, limit, lookup) {
  const items = []
  const seen = new Set()
  const isSingleChar = text => [...(text || '')].length === 1
  const add = list => {
    for (const item of list ?? []) {
      if (!item?.char || seen.has(item.char)) continue
      seen.add(item.char)
      items.push(item)
    }
  }
  const trimmed = (ids || '').trim()
  if (trimmed) {
    try {
      const exact = await lookup(trimmed, limit)
      add(exact?.items)
    } catch { /* fallback below */ }
  }
  const singleCount = items.filter(item => isSingleChar(item.char)).length
  const parts = idsComponents(trimmed)
  if (singleCount < 2 && [...parts].length >= 2) {
    try {
      const byParts = await lookup(parts, limit)
      add(byParts?.items)
    } catch { /* IDS reading still returned even if lookup fails */ }
  }
  const candidates = items
    .filter(item => item?.char && isSingleChar(item.char))
    .map(item => ({ text: item.char, script: item.script || 'han', item }))
  return { items, candidates }
}

/**
 * Resolve matching encoded characters and full search items across multiple beam readings.
 * Queries the primary reading first (full IDS + component fallback), then supplements with
 * unique full-IDS and component lookups from remaining beam readings in rank order.
 */
export async function lookupReadingsCandidates(readings, limit, lookup) {
  const list = Array.isArray(readings) ? readings : []
  if (!list.length) return { items: [], candidates: [] }

  const primary = await lookupIdsCandidates(list[0].ids, limit, lookup)
  const items = [...primary.items]
  const seenChars = new Set(items.map(item => item.char))
  const seenQueries = new Set()

  const firstTrimmed = (list[0].ids || '').trim()
  if (firstTrimmed) seenQueries.add(firstTrimmed)
  const firstParts = idsComponents(firstTrimmed)
  if ([...firstParts].length >= 2) seenQueries.add(firstParts)

  const secondaryQueries = []
  for (const reading of list.slice(1)) {
    const trimmed = (reading?.ids || '').trim()
    if (trimmed && !seenQueries.has(trimmed)) {
      seenQueries.add(trimmed)
      secondaryQueries.push(trimmed)
    }
    const parts = idsComponents(trimmed)
    if ([...parts].length >= 2 && !seenQueries.has(parts)) {
      seenQueries.add(parts)
      secondaryQueries.push(parts)
    }
  }

  if (secondaryQueries.length) {
    const secondaryLimit = Math.min(limit, 6)
    const lookups = await Promise.allSettled(secondaryQueries.map(q => lookup(q, secondaryLimit)))
    for (const res of lookups) {
      if (res.status !== 'fulfilled') continue
      for (const item of res.value?.items ?? []) {
        if (!item?.char || seenChars.has(item.char)) continue
        seenChars.add(item.char)
        items.push(item)
      }
    }
  }

  const isSingleChar = text => [...(text || '')].length === 1
  const candidates = items
    .filter(item => item?.char && isSingleChar(item.char))
    .map(item => ({ text: item.char, script: item.script || 'han', item }))
  return { items, candidates }
}

/**
 * Convert an RGBA crop image (already resized to fit inside 224x224) into a 3 x 224 x 224
 * Float32Array tensor normalized to [-1, 1], with border-based polarity inversion, percentile
 * auto-contrast, and optional Otsu auto-binarization.
 */
export function preprocessCropPixels(pixels, width, height, { binarize = true, contrast = true } = {}) {
  const gray = new Float32Array(width * height)
  let borderSum = 0
  let borderCount = 0
  for (let y = 0; y < height; y += 1) {
    for (let x = 0; x < width; x += 1) {
      const i = y * width + x
      const off = i * 4
      const v = 0.299 * pixels[off] + 0.587 * pixels[off + 1] + 0.114 * pixels[off + 2]
      gray[i] = v
      if (x === 0 || y === 0 || x === width - 1 || y === height - 1) {
        borderSum += v
        borderCount += 1
      }
    }
  }

  if (borderCount > 0 && borderSum / borderCount < 127) {
    for (let i = 0; i < gray.length; i += 1) gray[i] = 255 - gray[i]
  }

  const histogram = () => {
    const hist = new Uint32Array(256)
    for (let i = 0; i < gray.length; i += 1) hist[clamp(Math.round(gray[i]), 0, 255)] += 1
    return hist
  }

  if (contrast && gray.length) {
    const hist = histogram()
    const loCut = Math.floor(gray.length * 0.01)
    const hiCut = Math.ceil(gray.length * 0.99)
    let acc = 0
    let lo = 0
    let hi = 255
    for (let v = 0; v < 256; v += 1) { acc += hist[v]; if (acc >= loCut) { lo = v; break } }
    acc = 0
    for (let v = 0; v < 256; v += 1) { acc += hist[v]; if (acc >= hiCut) { hi = v; break } }
    if (hi - lo >= 16 && (lo > 4 || hi < 251)) {
      const span = hi - lo
      for (let i = 0; i < gray.length; i += 1) gray[i] = clamp(((gray[i] - lo) / span) * 255, 0, 255)
    }
  }

  if (binarize && gray.length) {
    const th = otsu(histogram(), gray.length)
    for (let i = 0; i < gray.length; i += 1) gray[i] = gray[i] <= th ? 0 : 255
  }

  const plane = MODEL_SIZE * MODEL_SIZE
  const tensor = new Float32Array(3 * plane)
  tensor.fill(1)
  const left = Math.floor((MODEL_SIZE - width) / 2)
  const top = Math.floor((MODEL_SIZE - height) / 2)
  for (let row = 0; row < height; row += 1) {
    for (let col = 0; col < width; col += 1) {
      const normalized = (gray[row * width + col] / 255 - 0.5) / 0.5
      const target = (top + row) * MODEL_SIZE + left + col
      tensor[target] = normalized
      tensor[plane + target] = normalized
      tensor[2 * plane + target] = normalized
    }
  }
  return tensor
}
