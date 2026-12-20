// Which font or drawing renders a registered figure, a character with an ideographic variation
// selector. A font draws a sequence only when it maps it; any other draws the character without
// its selector. Resolution order for Sans:
//   1. Direct IVS in Atlas Sans Figures (Noto Sans CJK JP)
//   2. IVD regional font index (`/fonts/ivd-sans/`): same-glyph AJ1 IVS in Atlas Sans Figures,
//      encoded JP/Plangothic char in Atlas Sans, or non-JP regional glyph (SC/TC/HK/KR) in
//      Atlas Sans Regional (Noto Sans CJK 2.004, editorial Sans returning-head cuts for 12 bases,
//      and Dotum for the other Korean glyphs Noto lacks).
//      An entry `x` says every Sans glyph looks like the plain character while the sequence is
//      attested in another shape: steps 1 to 3 are skipped.
//   3. Strict han-compose Sans composition from the sequence's IVD IDS (no placeholders/approximations)
//   4. Serif fallback (MJ Figures or Atlas Serif Figures)
import { TYPEFACE_VERSION } from '../../../cloudflare/src/typefaceVersions.ts'
import { FAMILY as MJ, drawFigure, figuresOf, isFigure } from './mjFigures.js'
import { drawn, isDescription, loadDrawing } from './ids.js'
import { compose } from '../../../cloudflare/src/compose.ts'
import { paintStrictDrawing, paintedStrictDrawing } from './composer/paint.js'

const BASE = `/atlas/fonts/${TYPEFACE_VERSION}/`
const REGIONAL_BASE = '/fonts/ivd-sans/'
const FAMILIES = {
  sans: 'Atlas Sans Figures',
  sansBase: 'Atlas Sans',
  sansRegional: 'Atlas Sans Regional',
  serif: 'Atlas Serif Figures',
}
const FIRST = 0xE0100
const hex = code => code.toString(16).toUpperCase()
const gwHex = code => code.toString(16).toLowerCase().padStart(4, '0')

/** Block filename hex for `/fonts/ivd-sans/map-<blk>.json` (1024 code points per shard). */
export const regionalBlockHex = code => (code >> 10).toString(16).padStart(2, '0')
/** Lookup key inside a regional map shard (`"<HEX>:<selIndex>"`). */
export const regionalKey = (code, selIndex) => `${hex(code)}:${selIndex}`

/** Whether `text` is one character with a variation selector, standardized (U+FE00–FE0F) or
 *  ideographic (U+E0100–E01EF). */
export const isVariantSequence = text => {
  const chars = [...text]
  if (chars.length !== 2) return false
  const selector = chars[1].codePointAt(0) ?? 0
  return (selector >= 0xFE00 && selector <= 0xFE0F) || isFigure(text)
}

let compatibilityByBase = null
/** The CJK compatibility ideograph a standardized variation sequence stands for (既 U+65E2 U+FE00 is
 *  既 U+FA42): StandardizedVariants.txt numbers a unified ideograph's compatibility ideographs from
 *  U+FE00 in code point order. Null for any other text. */
export function compatibilityOf(text) {
  const chars = [...text]
  if (chars.length !== 2) return null
  const selector = chars[1].codePointAt(0) ?? 0
  if (selector < 0xFE00 || selector > 0xFE0F) return null
  if (!compatibilityByBase) {
    /** @type {Map<string, string[]>} */
    const found = new Map()
    for (const [first, last] of [[0xF900, 0xFAFF], [0x2F800, 0x2FA1F]]) {
      for (let code = first; code <= last; code++) {
        const char = String.fromCodePoint(code), unified = char.normalize('NFC')
        if (unified !== char) found.set(unified, [...(found.get(unified) ?? []), char])
      }
    }
    compatibilityByBase = found
  }
  return compatibilityByBase.get(chars[0])?.[selector - 0xFE00] ?? null
}

/** GlyphWiki glyph name for a variation sequence (e.g. `所󠄂` -> `u6240-ue0102`, `既︀` -> `u65e2-ufe00`). */
export function glyphwikiName(text) {
  if (!isVariantSequence(text)) return ''
  const [base, selector] = [...text]
  return `u${gwHex(base.codePointAt(0))}-u${gwHex(selector.codePointAt(0))}`
}

/** GlyphWiki SVG URL for a variation sequence. */
export const glyphwikiSvgUrl = text => {
  const name = glyphwikiName(text)
  return name ? `https://glyphwiki.org/glyph/${name}.svg` : ''
}

/** GlyphWiki wiki page URL for a variation sequence. */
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

let regionalIndex = null
const regionalMaps = new Map()
const regionalFaces = new Map()

function loadRegionalIndex() {
  return regionalIndex ??= fetch(`${REGIONAL_BASE}index.json`)
    .then(r => r.ok ? r.json() : Promise.reject(new Error(`ivd-sans index: ${r.status}`)))
    .catch(error => { regionalIndex = null; throw error })
}

async function regionalEntry(code, selIndex) {
  const idx = await loadRegionalIndex().catch(() => null)
  const blk = regionalBlockHex(code)
  if (!idx || !idx.blocks?.includes(blk)) return null
  if (!regionalMaps.has(blk)) {
    regionalMaps.set(blk, fetch(`${REGIONAL_BASE}map-${blk}.json`)
      .then(r => r.ok ? r.json() : r.status === 404 ? {} : Promise.reject(new Error(`map-${blk}: ${r.status}`)))
      .catch(error => { regionalMaps.delete(blk); throw error }))
  }
  const map = await regionalMaps.get(blk).catch(() => ({}))
  const hit = map[regionalKey(code, selIndex)]
  return Array.isArray(hit) ? { kind: hit[0], target: hit[1], regions: hit[2] } : null
}

async function loadRegionalFont(chunkName) {
  if (!regionalFaces.has(chunkName)) {
    const idx = await loadRegionalIndex()
    const entry = idx.files?.find(([name]) => name === chunkName)
    if (!entry) return false
    const [, first, last] = entry
    const made = new FontFace(FAMILIES.sansRegional, `url(${REGIONAL_BASE}${chunkName}.woff2) format("woff2")`,
      { display: 'swap', unicodeRange: `U+${hex(first)}-${hex(last)}, U+E0100-E01EF` })
    document.fonts.add(made)
    regionalFaces.set(chunkName, made.load().then(() => true, error => {
      regionalFaces.delete(chunkName)
      document.fonts.delete(made)
      throw error
    }))
  }
  return regionalFaces.get(chunkName)
}

const sansDrawings = new Map()

/** Synchronously returns a cached Sans drawing URL for `ids` if already known, else null. */
export function cachedFigureSansDrawing(ids) {
  if (!ids || !isDescription(ids) || ids.includes('？')) return null
  const key = compose(ids)
  return drawn(key) || paintedStrictDrawing(key) || null
}

/**
 * Resolves a Sans SVG drawing URL for an IVD figure's IDS description using the site's pre-rendered
 * Sans drawing or han-compose in strict mode (no unresolved slots or approximate operators).
 */
export function resolveFigureSansDrawing(ids) {
  if (!ids || !isDescription(ids) || ids.includes('？')) return Promise.resolve(null)
  const key = compose(ids)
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
 * Full rendering metadata for a variation sequence `text`: which fonts map it (`sansFont`,
 * `sansText`, `sansSource`, `mjFont`, `atlasSerifFont`), the effective `{ sans, serif }` font
 * families, `sansHidden` where no Sans glyph shows its shape, its MJ id and IDS description when
 * registered in Moji_Joho, `compatibility` for a standardized variation sequence, and its GlyphWiki
 * URLs.
 */
export async function figureInfo(text) {
  const compatibility = compatibilityOf(text)
  if (!isFigure(text)) return {
    sans: null, serif: null, sansFont: null, sansText: text, sansSource: '', sansHidden: false, mjFont: null,
    atlasSerifFont: null, mj: null, ids: '', compatibility,
    glyphwikiName: glyphwikiName(text), glyphwikiSvg: glyphwikiSvgUrl(text), glyphwikiPage: glyphwikiPageUrl(text),
  }
  const [base, selector] = [...text], code = base.codePointAt(0), index = selector.codePointAt(0) - FIRST
  const [registered, sansList, serifList, regional] = await Promise.all([
    figuresOf(base).catch(() => []),
    listed('sans', code),
    listed('serif', code),
    regionalEntry(code, index),
  ])
  const mjEntry = registered.find(figure => figure.char === text) ?? null
  const has = list => list[hex(code)]?.includes(index)

  let sansFont = null
  let sansText = text
  let sansSource = ''

  // Every Sans glyph of the sequence looks like the plain character: the Serif figure stands in.
  // Any non-null regional index entry (such as a returning-hook Noto Sans cut) overrides direct
  // Atlas Sans Figures.
  const sansHidden = regional?.kind === 'x'
  const directSans = !regional && has(sansList)
  const loadSansPromise = (async () => {
    if (directSans) {
      await load('sans', code)
      sansFont = FAMILIES.sans
      sansText = text
      sansSource = 'Atlas Sans'
      return
    }
    if (!regional || sansHidden) return
    if (regional.kind === 'a') {
      const aliasCode = [...regional.target][0].codePointAt(0)
      await load('sans', aliasCode)
      sansFont = FAMILIES.sans
      sansText = regional.target
      sansSource = `Noto Sans CJK (${regional.regions})`
    } else if (regional.kind === 'c') {
      sansFont = FAMILIES.sansBase
      sansText = regional.target
      sansSource = `Noto Sans CJK (${regional.regions})`
    } else if (regional.kind === 'p') {
      sansFont = FAMILIES.sansBase
      sansText = regional.target
      sansSource = 'Plangothic'
    } else if (regional.kind === 'r') {
      const ok = await loadRegionalFont(regional.target).catch(() => false)
      if (ok) {
        sansFont = FAMILIES.sansRegional
        sansText = text
        sansSource = `Noto Sans CJK (${regional.regions})`
      }
    } else if (regional.kind === 'd') {
      const ok = await loadRegionalFont(regional.target).catch(() => false)
      if (ok) {
        sansFont = FAMILIES.sansRegional
        sansText = text
        sansSource = 'Dotum'
      }
    } else if (regional.kind === 'h') {
      const ok = await loadRegionalFont(regional.target).catch(() => false)
      if (ok) {
        sansFont = FAMILIES.sansRegional
        sansText = text
        sansSource = 'Noto Sans cut'
      }
    }
  })()

  const [hasMj, inSerif] = await Promise.all([
    mjEntry ? drawFigure(text).then(() => true) : false,
    has(serifList) ? load('serif', code) : false,
    loadSansPromise,
  ])
  const mjFont = hasMj ? MJ : null
  const atlasSerifFont = inSerif ? FAMILIES.serif : null
  const serif = mjFont ?? atlasSerifFont ?? null
  const sans = sansFont ?? serif
  return {
    sans,
    serif,
    sansFont,
    sansText,
    sansSource,
    sansHidden,
    mjFont,
    atlasSerifFont,
    mj: mjEntry?.mj ?? null,
    ids: mjEntry?.ids ?? '',
    compatibility: null,
    glyphwikiName: glyphwikiName(text),
    glyphwikiSvg: glyphwikiSvgUrl(text),
    glyphwikiPage: glyphwikiPageUrl(text),
  }
}

/** The font family that draws the figure `text` under each face, `{ sans, serif }`, null where no
 *  font maps the sequence. */
export async function figureFamilies(text) {
  const { sans, serif } = await figureInfo(text)
  return { sans, serif }
}
