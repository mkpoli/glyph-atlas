import { compatibility } from './representation';

const isVariationSelector = (cp: number) =>
  (cp >= 0xFE00 && cp <= 0xFE0F) || (cp >= 0xE0100 && cp <= 0xE01EF);

const isPrivateUse = (cp: number) =>
  (cp >= 0xE000 && cp <= 0xF8FF) || (cp >= 0xF0000 && cp <= 0xFFFFD) || (cp >= 0x100000 && cp <= 0x10FFFD);

const isControlOrUnsafe = (cp: number) =>
  cp <= 0x20 || (cp >= 0x7F && cp <= 0x9F) || cp === 0x2F || cp === 0x5C || cp === 0x25 || cp === 0x3F || cp === 0x23;

const formatPoint = (cp: number) => 'U+' + cp.toString(16).toUpperCase().padStart(4, '0');

export const pointOfText = (value: string): string =>
  [...value].map(ch => formatPoint(ch.codePointAt(0)!)).join(' ');

const isValidCodePoint = (cp: number) => cp <= 0x10FFFF && (cp < 0xD800 || cp > 0xDFFF);

export function codePointToText(key: string): string | null {
  if (!/^U\+[0-9A-F]{4,6}(\s+U\+[0-9A-F]{4,6})*$/i.test(key?.trim() ?? '')) return null;
  const points = key.trim().split(/\s+/).map(p => parseInt(p.slice(2), 16));
  return points.every(isValidCodePoint) ? String.fromCodePoint(...points) : null;
}

/**
 * Normalizes a glyph/form string to NFC without collapsing CJK compatibility ideographs
 * (since NFC would rewrite e.g. U+F96F to U+8AAA).
 */
function normalizePreservingCompatibility(value: string): string {
  const chars = [...value];
  if (chars.some(ch => compatibility(ch))) return value;
  return value.normalize('NFC');
}

/**
 * Unencoded (display) URL segment for a grapheme or form text:
 * literal NFC text, with `U+XXXX` in place for variation selectors, PUA,
 * CJK compatibility ideographs, control/unsafe characters, lone ASCII, and lone combining marks.
 */
export function glyphSlugRaw(value: string): string {
  const normalized = normalizePreservingCompatibility(value);
  const chars = [...normalized];
  if (!chars.length) return '';
  return chars.map(ch => {
    const cp = ch.codePointAt(0)!;
    if (
      isVariationSelector(cp) ||
      isPrivateUse(cp) ||
      compatibility(ch) ||
      isControlOrUnsafe(cp) ||
      (chars.length === 1 && (cp <= 0x7F || /\p{M}/u.test(ch)))
    ) {
      return formatPoint(cp);
    }
    return ch;
  }).join('');
}

/** Wire-encoded URL path segment for a grapheme or form text (`+` kept unescaped for `U+XXXX`). */
export function glyphSlug(value: string): string {
  return encodeURIComponent(glyphSlugRaw(value)).replace(/%2B/gi, '+');
}

/** Wire-encoded URL path segment from a code-point key (`U+5047` or `U+304B U+309A`). */
export function slugFromCodePoint(codePoint: string): string {
  const text = codePointToText(codePoint);
  return text ? glyphSlug(text) : codePoint.trim().split(/\s+/).join('-');
}

const LEGACY_CP_RE = /^U\+[0-9A-F]{4,6}(-U\+[0-9A-F]{4,6})*$/i;
const INLINE_CP_RE = /U\+([0-9A-F]{4,6})/gi;

export type DecodedGlyphSlug = {
  text: string;
  codePoint: string;
  raw: string;
  encoded: string;
  isCanonical: boolean;
  wasLegacyCodePoint: boolean;
};

/**
 * Parses a URL path segment (either raw decoded SvelteKit param or percent-encoded browser segment)
 * for `/grapheme/...`, `/form/...`, `/chronology/...`, `/review/...`, `/forms/...`.
 * Accepts both the new text-first format (`假`, `か゚`, `說U+E0102`, `⿰月兊`, `U+F0000`, `U+F96F`)
 * and legacy `U+XXXX` / `U+XXXX-U+YYYY` slugs.
 * Returns null for opaque IDs (`fm:...`, `st:...`, `jibo:...`) or invalid code points.
 */
export function decodeGlyphSlug(segment: string): DecodedGlyphSlug | null {
  if (!segment) return null;
  let decoded: string;
  try {
    decoded = decodeURIComponent(segment);
  } catch {
    return null;
  }
  if (!decoded || /^(fm|st|jibo):/i.test(decoded)) return null;

  let text = '';
  let wasLegacyCodePoint = false;
  if (LEGACY_CP_RE.test(decoded)) {
    const parts = decoded.split('-').map(p => parseInt(p.slice(2), 16));
    if (parts.some(p => !isValidCodePoint(p))) return null;
    text = normalizePreservingCompatibility(String.fromCodePoint(...parts));
    wasLegacyCodePoint = true;
  } else {
    let invalid = false;
    const expanded = decoded.replace(INLINE_CP_RE, (_, hex) => {
      const cp = parseInt(hex, 16);
      if (!isValidCodePoint(cp)) { invalid = true; return ''; }
      return String.fromCodePoint(cp);
    });
    if (invalid || !expanded) return null;
    text = normalizePreservingCompatibility(expanded);
  }
  const raw = glyphSlugRaw(text);
  if (!raw) return null;
  const encoded = encodeURIComponent(raw).replace(/%2B/gi, '+');
  const codePoint = pointOfText(text);
  return {
    text,
    codePoint,
    raw,
    encoded,
    isCanonical: decoded === raw && (segment === encoded || segment === raw),
    wasLegacyCodePoint: wasLegacyCodePoint && decoded !== raw,
  };
}

/** Whether a decoded text is an IVS (base character + variation selector). */
export function isIvsText(text: string): boolean {
  const chars = [...text];
  return chars.length === 2 && isVariationSelector(chars[1].codePointAt(0)!);
}

/**
 * Given a language-stripped pathname (e.g. `/character/U+5047`, `/grapheme/U+5047`, `/form/U+5047`),
 * returns the canonical replacement pathname if a 301 redirect applies, or null otherwise.
 */
export function canonicalRedirectPath(strippedPath: string): string | null {
  const match = /^\/(character|grapheme|form|chronology|review|forms)\/([^/]+)$/.exec(strippedPath);
  if (!match) return null;
  const [, route, rawSegment] = match;
  const decoded = decodeGlyphSlug(rawSegment);
  if (!decoded) return null;
  if (route === 'character') return `/form/${decoded.encoded}`;
  if (route === 'form') return rawSegment !== decoded.encoded ? `/form/${decoded.encoded}` : null;
  if (decoded.wasLegacyCodePoint) return `/${route}/${decoded.encoded}`;
  return null;
}
