// Which font or drawing renders a registered figure, a character with an ideographic variation
// selector. A font draws a sequence only when it maps it; any other draws the character without
// its selector. Three fonts map sequences: MJ Figures, the Moji_Joho collection's reference font
// (`mjFigures.js`), and the figure files of Atlas Sans and Atlas Serif (docs/typefaces.md), whose
// lists say which sequences each holds. When the reader selects Sans and Atlas Sans Figures does
// not map a sequence, han-compose can reproduce it in Sans from its IVD IDS description.
import { TYPEFACE_VERSION } from '../../../cloudflare/src/typefaceVersions.ts'
import { FAMILY as MJ, drawFigure, figuresOf, isFigure } from './mjFigures.js'
import { drawn, isDescription, loadDrawing } from './ids.js'
import { paintStrictDrawing, paintedStrictDrawing } from './composer/paint.js'

const BASE = `/atlas/fonts/${TYPEFACE_VERSION}/`
const FAMILIES = { sans: 'Atlas Sans Figures', serif: 'Atlas Serif Figures' }
const FIRST = 0xE0100
const hex = code => code.toString(16).toUpperCase()
const gwHex = code => code.toString(16).toLowerCase().padStart(4, '0')

/** GlyphWiki glyph name for an IVD variation sequence (e.g. `所󠄂` -> `u6240-ue0102`). */
export function glyphwikiName(text) {
  if (!isFigure(text)) return ''
  const [base, selector] = [...text]
  return `u${gwHex(base.codePointAt(0))}-u${gwHex(selector.codePointAt(0))}`
}

/** GlyphWiki SVG URL for an IVD variation sequence. */
export const glyphwikiSvgUrl = text => {
  const name = glyphwikiName(text)
  return name ? `https://glyphwiki.org/glyph/${name}.svg` : ''
}

/** GlyphWiki wiki page URL for an IVD variation sequence. */
export const glyphwikiPageUrl = text => {
  const name = glyphwikiName(text)
  return name ? `https://glyphwiki.org/wiki/${name}` : ''
}

const lists = new Map()
/** The sequences of the 256 code points around `code` that `face` draws, as base in hex -> selectors
 *  counted from U+E0100; empty where the face has no file there. A failed read is asked again. */
function listed(face, code) {
  const name = (code >> 8).toString(16).padStart(3, '0'), key = `${face}/${name}`
  if (!lists.has(key)) lists.set(key, fetch(`${BASE}${face}/figures/${name}.json`)
    .then(response => response.ok ? response.json() : response.status === 404 ? {} : Promise.reject(new Error(`${key}: ${response.status}`)))
    .catch(error => { lists.delete(key); throw error }))
  return lists.get(key)
}

const faces = new Map()
/** Load the file of `face` that draws the sequences on `code`, once; a failed load rejects and is tried again next time. */
function load(face, code) {
  const block = code >> 8, name = block.toString(16).padStart(3, '0'), key = `${face}/${name}`
  if (!faces.has(key)) {
    const made = new FontFace(FAMILIES[face], `url(${BASE}${face}/figures/${name}.woff2) format("woff2")`,
      { display: 'swap', unicodeRange: `U+${hex(block << 8)}-${hex((block << 8) + 0xFF)}, U+E0100-E01EF` })
    document.fonts.add(made)
    faces.set(key, made.load().then(() => true, error => { faces.delete(key); document.fonts.delete(made); throw error }))
  }
  return faces.get(key)
}

const sansDrawings = new Map()

/** Synchronously returns a cached Sans drawing URL for `ids` if already known, else undefined/null. */
export function cachedFigureSansDrawing(ids) {
  if (!ids || !isDescription(ids) || ids.includes('？')) return null
  const key = ids.normalize('NFC')
  return drawn(key) || paintedStrictDrawing(key) || null
}

/**
 * Resolves a Sans SVG drawing URL for an IVD figure's IDS description using the site's pre-rendered
 * Sans drawing or han-compose in strict mode (no unresolved slots or approximate operators).
 */
export function resolveFigureSansDrawing(ids) {
  if (!ids || !isDescription(ids) || ids.includes('？')) return Promise.resolve(null)
  const key = ids.normalize('NFC')
  const ready = drawn(key) || paintedStrictDrawing(key)
  if (ready) return Promise.resolve(ready)
  if (!sansDrawings.has(key)) {
    const req = loadDrawing(key)
      .then(url => url ?? paintStrictDrawing(key))
      .catch(() => null)
      .then(url => {
        if (!url) sansDrawings.delete(key)
        return url
      })
    sansDrawings.set(key, req)
  }
  return sansDrawings.get(key)
}

/**
 * Full rendering metadata for a registered IVD figure `text`: which fonts map it (`sansFont`,
 * `mjFont`, `atlasSerifFont`), the effective `{ sans, serif }` font families, its MJ id and IDS
 * description when registered in Moji_Joho, and its GlyphWiki URLs.
 */
export async function figureInfo(text) {
  const [base, selector] = [...text], code = base.codePointAt(0), index = selector.codePointAt(0) - FIRST
  const [registered, sansList, serifList] = await Promise.all([
    figuresOf(base).catch(() => []),
    listed('sans', code),
    listed('serif', code),
  ])
  const mjEntry = registered.find(figure => figure.char === text) ?? null
  const has = list => list[hex(code)]?.includes(index)
  const [hasMj, inSans, inSerif] = await Promise.all([
    mjEntry ? drawFigure(text).then(() => true) : false,
    has(sansList) ? load('sans', code) : false,
    has(serifList) ? load('serif', code) : false,
  ])
  const mjFont = hasMj ? MJ : null
  const sansFont = inSans ? FAMILIES.sans : null
  const atlasSerifFont = inSerif ? FAMILIES.serif : null
  const serif = mjFont ?? atlasSerifFont ?? null
  const sans = sansFont ?? serif
  return {
    sans,
    serif,
    sansFont,
    mjFont,
    atlasSerifFont,
    mj: mjEntry?.mj ?? null,
    ids: mjEntry?.ids ?? '',
    glyphwikiName: glyphwikiName(text),
    glyphwikiSvg: glyphwikiSvgUrl(text),
    glyphwikiPage: glyphwikiPageUrl(text),
  }
}

/** The font family that draws the figure `text` under each face, `{ sans, serif }`, null where no
 *  font maps the sequence: Atlas Sans Figures when it maps it, else MJ Figures or Atlas Serif
 *  Figures. Rejects when a list or a font could not be read, so the caller keeps nothing and the
 *  next call asks again. */
export async function figureFamilies(text) {
  const { sans, serif } = await figureInfo(text)
  return { sans, serif }
}
