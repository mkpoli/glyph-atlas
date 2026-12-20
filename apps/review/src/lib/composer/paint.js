import { compose } from '../../../../cloudflare/src/compose.ts'

// Descriptions the site holds no drawing of (`loadDrawing` in `ids.js` answers null), drawn in the
// browser by han-compose, so a form derived for a character page or typed after the last drawing run
// is drawn where it is shown. Each is drawn once a page, as an SVG in the 1000-unit box the stored
// drawings use, and kept as an object URL. A part no code point names is drawn by the name the
// composer knows it by (`parts.js`).

const painted = new Map(), painting = new Map()
const paintedStrict = new Map(), paintingStrict = new Map()
// A sequence that could not be drawn is tried again after five minutes, as `loadDrawing` asks again
// after a miss, so a failed request does not keep it as text for the whole visit.
const MISS_MS = 5 * 60 * 1000

// Load han-compose and its outline manifest only when a page actually needs to paint an undrawn IDS,
// keeping the ~134 KB composer chunk out of routes that only render stored drawings or normal glyphs.
let renderer = null
const loadRenderer = () => renderer ??= Promise.all([
  import('han-compose/drawing-svg'),
  import('./config.js'),
  import('./parts.js'),
]).then(([{ drawingSvg }, { composerPainter }, { composerText }]) => ({ drawingSvg, composerPainter, composerText }))
  .catch(error => { renderer = null; throw error })

/** The browser's drawing of the description `text`: its URL, null where it cannot be drawn, undefined until known. */
export const paintedDrawing = text => painted.get(compose(text))

/** The browser's strict drawing of `text` (no empty slots or approximate operators): URL, null, or undefined. */
export const paintedStrictDrawing = text => paintedStrict.get(compose(text))

/** Draws the description `text` once, answering its URL or null. */
export function paintDrawing(text) {
  text = compose(text)
  if (painted.has(text)) return Promise.resolve(painted.get(text))
  if (typeof Worker === 'undefined') return Promise.resolve(null)
  // A part no code point names with no drawing is an empty slot (`parts.js`), drawn as the editor's placeholder.
  if (!painting.has(text)) painting.set(text, loadRenderer().then(async ({ drawingSvg, composerPainter, composerText }) => {
    const sequence = await composerText(text)
    const drawn = await composerPainter().paint(sequence)
    return drawn?.d ? URL.createObjectURL(new Blob([drawingSvg(drawn, { placeholders: true })], { type: 'image/svg+xml' })) : null
  }).catch(() => null).then(url => {
    painted.set(text, url)
    painting.delete(text)
    if (url === null) setTimeout(() => painted.delete(text), MISS_MS)
    return url
  }))
  return painting.get(text)
}

/**
 * Draws `text` with han-compose only when it can be reproduced cleanly (no unresolved slots,
 * no placeholder `⬚`/`？`, and no approximate operators). Used for Sans rendering of IVD sequences
 * where falling back to the Serif font is preferable to an incomplete composition.
 */
export function paintStrictDrawing(text) {
  text = compose(text)
  if (paintedStrict.has(text)) return Promise.resolve(paintedStrict.get(text))
  if (typeof Worker === 'undefined') return Promise.resolve(null)
  if (!paintingStrict.has(text)) paintingStrict.set(text, loadRenderer().then(async ({ drawingSvg, composerPainter, composerText }) => {
    const sequence = await composerText(text)
    if (!sequence || sequence.includes('⬚') || sequence.includes('？')) return null
    const drawn = await composerPainter().paint(sequence)
    if (!drawn?.d || drawn.slots?.length || drawn.approximate?.length) return null
    return URL.createObjectURL(new Blob([drawingSvg(drawn, { placeholders: false })], { type: 'image/svg+xml' }))
  }).catch(() => null).then(url => {
    paintedStrict.set(text, url)
    paintingStrict.delete(text)
    if (url === null) setTimeout(() => paintedStrict.delete(text), MISS_MS)
    return url
  }))
  return paintingStrict.get(text)
}
