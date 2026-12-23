// Dynamic 1200x630 Open Graph card renderer for Cloudflare Workers.
// Builds a Swiss-editorial archival gallery SVG (matching static/og-image.png and build-og-cards.mjs),
// decodes R2 WebP crops/scans via @jsquash/webp into compact PNG data URIs, fetches dynamic subsetted
// Google Fonts TTFs for the exact characters on the card, and rasterizes to PNG via @resvg/resvg-wasm.
import { initWasm as initResvgWasm, Resvg } from '@resvg/resvg-wasm';
import resvgWasm from '@resvg/resvg-wasm/index_bg.wasm';
import decodeWebp, { init as initWebpWasm } from '@jsquash/webp/decode';
import webpWasm from '@jsquash/webp/codec/dec/webp_dec.wasm';
import { mediaPlace } from './atlas3Media';

export type OgTile = {
  /** Top-left short character or badge (e.g. '永', 'p.1'). */
  label?: string;
  /** Bottom-left monospace caption (e.g. 'U+6C38', '1400s', 'Couvreur'). */
  meta?: string;
  /** Embedded PNG or JPEG data URI (`data:image/png;base64,...`). */
  dataUri?: string | null;
  /** Violet accent frame and subtle lavender tile tint. */
  featured?: boolean;
};

export type OgCardSpec = {
  lang?: string;
  site?: string;
  eyebrow?: string;
  title: string;
  subtitle?: string;
  badges?: string[];
  footer?: string;
  layout: 'grid-3x3' | 'grid-2x2' | 'hero-single' | 'timeline-4';
  tiles: OgTile[];
};

const WIDTH = 1200;
const HEIGHT = 630;
const MAX_DIRECT_BYTES = 900_000;
const MAX_MEDIA_BYTES = 12_000_000;

let resvgReady: Promise<void> | null = null;
let webpReady: Promise<void> | null = null;

async function toWasmInput(imported: unknown): Promise<WebAssembly.Module | Uint8Array> {
  if (imported instanceof WebAssembly.Module || imported instanceof Uint8Array) return imported;
  if (imported instanceof ArrayBuffer) return new Uint8Array(imported);
  if (typeof imported === 'string') {
    const fs = await (Function('m', 'return import(m)')('node:fs') as Promise<{ readFileSync(p: string): Uint8Array }>);
    return new Uint8Array(fs.readFileSync(imported));
  }
  throw new TypeError('Unsupported WASM module import');
}

async function ensureResvg(): Promise<void> {
  if (!resvgReady) {
    resvgReady = (async () => {
      const mod = await toWasmInput(resvgWasm);
      await initResvgWasm(mod);
    })().catch(error => {
      resvgReady = null;
      throw error;
    });
  }
  await resvgReady;
}

async function ensureWebp(): Promise<void> {
  if (!webpReady) {
    webpReady = (async () => {
      const input = await toWasmInput(webpWasm);
      const compiled = input instanceof WebAssembly.Module
        ? input
        : await (WebAssembly as unknown as { compile(bytes: BufferSource): Promise<WebAssembly.Module> }).compile(input as BufferSource);
      await initWebpWasm(compiled);
    })().catch(error => {
      webpReady = null;
      throw error;
    });
  }
  await webpReady;
}

// --- Pure-JS RGBA -> PNG encoder (with optional box/bilinear downsampling) ---

const CRC_TABLE = new Uint32Array(256);
for (let n = 0; n < 256; n++) {
  let c = n;
  for (let k = 0; k < 8; k++) c = (c & 1) ? (0xedb88320 ^ (c >>> 1)) : (c >>> 1);
  CRC_TABLE[n] = c >>> 0;
}

function crc32(buf: Uint8Array): number {
  let c = 0xffffffff;
  for (let i = 0; i < buf.length; i++) c = CRC_TABLE[(c ^ buf[i]) & 0xff] ^ (c >>> 8);
  return (c ^ 0xffffffff) >>> 0;
}

function pngChunk(type: string, data: Uint8Array): Uint8Array {
  const out = new Uint8Array(12 + data.length);
  const view = new DataView(out.buffer);
  view.setUint32(0, data.length);
  for (let i = 0; i < 4; i++) out[4 + i] = type.charCodeAt(i);
  out.set(data, 8);
  view.setUint32(8 + data.length, crc32(out.subarray(4, 8 + data.length)));
  return out;
}

/** Downsample RGBA pixels so max(width, height) <= maxDim using bilinear sampling. */
export function downsampleRgba(
  rgba: Uint8Array,
  width: number,
  height: number,
  maxDim: number,
): { data: Uint8Array; width: number; height: number } {
  if (maxDim <= 0 || (width <= maxDim && height <= maxDim)) return { data: rgba, width, height };
  const scale = maxDim / Math.max(width, height);
  const dstW = Math.max(1, Math.round(width * scale));
  const dstH = Math.max(1, Math.round(height * scale));
  const out = new Uint8Array(dstW * dstH * 4);
  const xRatio = width / dstW;
  const yRatio = height / dstH;
  for (let y = 0; y < dstH; y++) {
    const srcY = Math.min(height - 1, Math.floor((y + 0.5) * yRatio));
    const srcRow = srcY * width * 4;
    const dstRow = y * dstW * 4;
    for (let x = 0; x < dstW; x++) {
      const srcX = Math.min(width - 1, Math.floor((x + 0.5) * xRatio));
      const si = srcRow + srcX * 4;
      const di = dstRow + x * 4;
      out[di] = rgba[si];
      out[di + 1] = rgba[si + 1];
      out[di + 2] = rgba[si + 2];
      out[di + 3] = rgba[si + 3];
    }
  }
  return { data: out, width: dstW, height: dstH };
}

/** Encode an RGBA buffer into a PNG byte array using Web CompressionStream('deflate'). */
export async function rgbaToPng(rgba: Uint8Array, width: number, height: number, maxDim = 0): Promise<Uint8Array> {
  const scaled = downsampleRgba(rgba, width, height, maxDim);
  const w = scaled.width, h = scaled.height;
  const stride = w * 4;
  const raw = new Uint8Array(h * (stride + 1));
  for (let y = 0; y < h; y++) {
    raw[y * (stride + 1)] = 0; // filter: None
    raw.set(scaled.data.subarray(y * stride, (y + 1) * stride), y * (stride + 1) + 1);
  }
  const cs = new CompressionStream('deflate');
  const writer = cs.writable.getWriter();
  writer.write(raw);
  writer.close();
  const compressed = new Uint8Array(await new Response(cs.readable).arrayBuffer());
  const ihdr = new Uint8Array(13);
  const iv = new DataView(ihdr.buffer);
  iv.setUint32(0, w);
  iv.setUint32(4, h);
  ihdr[8] = 8; // bit depth
  ihdr[9] = 6; // color type RGBA
  const sig = new Uint8Array([137, 80, 78, 71, 13, 10, 26, 10]);
  const c1 = pngChunk('IHDR', ihdr);
  const c2 = pngChunk('IDAT', compressed);
  const c3 = pngChunk('IEND', new Uint8Array(0));
  const out = new Uint8Array(sig.length + c1.length + c2.length + c3.length);
  let off = 0;
  for (const part of [sig, c1, c2, c3]) {
    out.set(part, off);
    off += part.length;
  }
  return out;
}

function bytesToBase64(bytes: Uint8Array): string {
  let binary = '';
  const chunkSize = 0x8000;
  for (let i = 0; i < bytes.length; i += chunkSize) {
    binary += String.fromCharCode(...bytes.subarray(i, i + chunkSize));
  }
  return btoa(binary);
}

/** Extract the 64-hex media key from `/atlas/media/<key>.webp` or a bare 64-hex key. */
export function extractMediaKey(pathOrKey: string | null | undefined): string | null {
  if (!pathOrKey) return null;
  const match = /([a-f0-9]{64})(?:\.[a-z0-9]+)?$/i.exec(pathOrKey);
  return match ? match[1].toLowerCase() : null;
}

/** Read a crop or page image from R2 MEDIA and convert it to a PNG/JPEG data URI suitable for resvg. */
export async function mediaToDataUri(
  env: Env,
  pathOrKey: string | null | undefined,
  maxDim = 220,
  ctx?: ExecutionContext,
): Promise<string | null> {
  const key = extractMediaKey(pathOrKey);
  if (!key) return null;
  const place = await mediaPlace(env, key, ctx);
  if (!place || place.size <= 0 || place.size > MAX_MEDIA_BYTES) return null;
  const object = await env.MEDIA.get(place.object, { range: { offset: place.offset, length: place.size } });
  if (!object) return null;
  const buf = await object.arrayBuffer();
  const type = place.type.toLowerCase();
  if ((type === 'image/png' || type === 'image/jpeg') && buf.byteLength <= MAX_DIRECT_BYTES) {
    return `data:${type};base64,${bytesToBase64(new Uint8Array(buf))}`;
  }
  if (type === 'image/webp') {
    try {
      await ensureWebp();
      const decoded = await decodeWebp(buf);
      const png = await rgbaToPng(new Uint8Array(decoded.data.buffer), decoded.width, decoded.height, maxDim);
      return `data:image/png;base64,${bytesToBase64(png)}`;
    } catch {
      return null;
    }
  }
  return null;
}

// --- Dynamic Google Fonts TTF subsetting ---

const FONT_FAMILIES: Record<string, string[]> = {
  ja: ['Noto Sans JP', 'Noto Sans TC'],
  'ja-x-classical': ['Noto Sans JP', 'Noto Sans TC'],
  ko: ['Noto Sans KR', 'Noto Sans TC', 'Noto Sans JP'],
  'ko-Kore': ['Noto Sans KR', 'Noto Sans TC', 'Noto Sans JP'],
  'zh-Hans': ['Noto Sans SC', 'Noto Sans TC', 'Noto Sans JP'],
};

const DEFAULT_FONT_FAMILIES = ['Noto Sans TC', 'Noto Sans JP', 'Noto Sans SC'];

export function fontFamiliesForLang(lang?: string): string[] {
  return (lang && FONT_FAMILIES[lang]) || DEFAULT_FONT_FAMILIES;
}

export function fontFamilyForLang(lang?: string): string {
  return fontFamiliesForLang(lang)[0];
}

export function collectCardChars(spec: OgCardSpec): string {
  const parts = [
    '…·–',
    spec.site ?? 'Glyph Atlas',
    spec.eyebrow ?? '',
    spec.title,
    spec.subtitle ?? '',
    ...(spec.badges ?? []),
    spec.footer ?? 'glyphatlas.org',
    ...spec.tiles.flatMap(t => [t.label ?? '', t.meta ?? '']),
  ];
  const unique = new Set<string>();
  for (const part of parts) {
    for (const ch of part) {
      if (ch.trim()) unique.add(ch);
    }
  }
  return [...unique].slice(0, 260).join('');
}

/** Fetch tiny subsetted TTF fonts from Google Fonts for the exact characters present on the card. */
export async function fetchSubsetFonts(family: string, chars: string): Promise<Uint8Array[]> {
  if (!chars) return [];
  const cssUrl = `https://fonts.googleapis.com/css2?family=${encodeURIComponent(family).replaceAll('%20', '+')}:wght@400;700&text=${encodeURIComponent(chars)}`;
  try {
    // Legacy UA makes Google Fonts serve TTF URLs (which resvg-wasm consumes directly).
    const cssRes = await fetch(cssUrl, { headers: { 'User-Agent': 'Mozilla/4.0' } });
    if (!cssRes.ok) return [];
    const css = await cssRes.text();
    const urls = [...css.matchAll(/src:\s*url\(([^)]+)\)/g)].map(m => m[1]).slice(0, 4);
    if (!urls.length) return [];
    const fetched = await Promise.all(urls.map(async u => {
      const res = await fetch(u);
      return res.ok ? new Uint8Array(await res.arrayBuffer()) : null;
    }));
    const out: Uint8Array[] = [];
    for (const buf of fetched) if (buf && buf.byteLength > 0) out.push(buf);
    return out;
  } catch {
    return [];
  }
}

// --- SVG layout engine (1200x630 Swiss-editorial gallery style) ---

const esc = (s: string) => s
  .replaceAll('&', '&amp;')
  .replaceAll('<', '&lt;')
  .replaceAll('>', '&gt;')
  .replaceAll('"', '&quot;')
  .replaceAll("'", '&#39;');

const isWideChar = (cp: number) =>
  (cp >= 0x1100 && cp <= 0x115f)
  || (cp >= 0x2e80 && cp <= 0xa4cf)
  || (cp >= 0xac00 && cp <= 0xd7a3)
  || (cp >= 0xf900 && cp <= 0xfaff)
  || (cp >= 0xfe10 && cp <= 0xfe6f)
  || (cp >= 0xff00 && cp <= 0xff60)
  || (cp >= 0x20000 && cp <= 0x3ffff);

/** Approximate visual width in half-width units (ASCII ~1, CJK ~1.9). */
export function textUnits(text: string): number {
  let u = 0;
  for (const ch of text) {
    const cp = ch.codePointAt(0) ?? 0;
    u += isWideChar(cp) ? 1.9 : (ch === ' ' ? 0.55 : 1);
  }
  return u;
}

/** Truncate to a maximum half-width unit budget with an ellipsis. */
export function clipUnits(text: string, maxUnits: number): string {
  const clean = text.replace(/\s+/g, ' ').trim();
  if (textUnits(clean) <= maxUnits) return clean;
  let out = '';
  let u = 0;
  for (const ch of clean) {
    const w = isWideChar(ch.codePointAt(0) ?? 0) ? 1.9 : (ch === ' ' ? 0.55 : 1);
    if (u + w > maxUnits - 1.5) return out.trimEnd() + '…';
    out += ch;
    u += w;
  }
  return out;
}

/** Wrap mixed CJK/Latin text into at most `maxLines`, breaking at spaces or CJK boundaries. */
export function wrapLines(text: string, maxUnits: number, maxLines: number): string[] {
  const clean = text.replace(/\s+/g, ' ').trim();
  if (!clean) return [];
  const lines: string[] = [];
  let cur = '';
  let curUnits = 0;
  let lastBreak = -1;
  const chars = [...clean];

  for (let i = 0; i < chars.length; i++) {
    const ch = chars[i];
    const cp = ch.codePointAt(0) ?? 0;
    const wide = isWideChar(cp);
    const w = wide ? 1.9 : (ch === ' ' ? 0.55 : 1);

    if (curUnits + w > maxUnits && cur.length > 0) {
      if (lines.length === maxLines - 1) {
        lines.push(clipUnits(cur + chars.slice(i).join(''), maxUnits));
        return lines;
      }
      if (!wide && lastBreak > 0 && cur.length - lastBreak < 14) {
        lines.push(cur.slice(0, lastBreak).trimEnd());
        const tail = cur.slice(lastBreak).trimStart() + ch;
        cur = tail;
        curUnits = textUnits(cur);
        lastBreak = -1;
      } else {
        lines.push(cur.trimEnd());
        cur = ch === ' ' ? '' : ch;
        curUnits = ch === ' ' ? 0 : w;
        lastBreak = -1;
      }
      continue;
    }

    if (ch === ' ' || ch === '·' || ch === '/' || ch === '-' || ch === '（' || ch === '、') {
      lastBreak = cur.length + (ch === '（' ? 0 : 1);
    }
    cur += ch;
    curUnits += w;
  }
  if (cur.trim()) lines.push(cur.trim());
  return lines.slice(0, maxLines);
}

const hasSafeFontGlyph = (label: string) => {
  for (const ch of label) {
    const cp = ch.codePointAt(0) ?? 0;
    // Skip CJK Ext A (U+3400..4DBF) and supplementary plane CJK/Tangut/etc. (> U+FFFF) that Noto Sans subsets lack.
    if ((cp >= 0x3400 && cp <= 0x4dbf) || cp > 0xffff) return false;
  }
  return true;
};

function renderGrid3x3(tiles: OgTile[], fontFamily: string): string {
  const px = 618, py = 52, pw = 524, ph = 526;
  const cols = 3, rows = 3;
  const cw = (pw - 2) / cols;
  const ch = (ph - 2) / rows;
  const cells: string[] = [];

  for (let i = 0; i < 9; i++) {
    const tile = tiles[i];
    const col = i % cols;
    const row = Math.floor(i / cols);
    const x = px + 1 + col * cw;
    const y = py + 1 + row * ch;
    const featured = tile?.featured ?? (i === 4 && Boolean(tile));
    const fill = featured ? '#eae7fa' : '#f4f4f5';
    const dotFill = featured ? '#6356e5' : '#458665';

    cells.push(`<rect x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${(cw - 1).toFixed(1)}" height="${(ch - 1).toFixed(1)}" fill="${fill}"/>`);
    if (tile?.label && hasSafeFontGlyph(tile.label)) {
      cells.push(`<text x="${(x + 12).toFixed(1)}" y="${(y + 24).toFixed(1)}" font-family="${esc(fontFamily)}" font-weight="700" font-size="14" fill="#19191c">${esc(clipUnits(tile.label, 8))}</text>`);
    }
    if (tile?.dataUri) {
      const ix = x + (cw - 102) / 2;
      const iy = y + (ch - 102) / 2 - 2;
      if (featured) {
        cells.push(`<rect x="${(ix - 4).toFixed(1)}" y="${(iy - 4).toFixed(1)}" width="110" height="110" fill="#eae7fa" stroke="#6356e5" stroke-width="2"/>`);
      }
      cells.push(`<image x="${ix.toFixed(1)}" y="${iy.toFixed(1)}" width="102" height="102" href="${tile.dataUri}" preserveAspectRatio="xMidYMid meet"/>`);
    }
    if (tile?.meta) {
      cells.push(`<circle cx="${(x + 15).toFixed(1)}" cy="${(y + ch - 16).toFixed(1)}" r="3" fill="${dotFill}"/>`);
      cells.push(`<text x="${(x + 24).toFixed(1)}" y="${(y + ch - 12).toFixed(1)}" font-family="${esc(fontFamily)}" font-weight="400" font-size="11" fill="#77777f">${esc(clipUnits(tile.meta, 16))}</text>`);
    }
  }

  return `<rect x="${px}" y="${py}" width="${pw}" height="${ph}" fill="#e3e3e7" stroke="#e3e3e7" stroke-width="1"/>${cells.join('')}`;
}

function renderGrid2x2(tiles: OgTile[], fontFamily: string): string {
  const px = 618, py = 52, pw = 524, ph = 526;
  const cols = 2, rows = 2;
  const cw = (pw - 1) / cols;
  const ch = (ph - 1) / rows;
  const cells: string[] = [];

  for (let i = 0; i < 4; i++) {
    const tile = tiles[i];
    const col = i % cols;
    const row = Math.floor(i / cols);
    const x = px + col * cw;
    const y = py + row * ch;
    const featured = tile?.featured ?? (i === 0 && Boolean(tile));
    const fill = featured ? '#eae7fa' : '#f4f4f5';
    const dotFill = featured ? '#6356e5' : '#458665';

    cells.push(`<rect x="${(x + 1).toFixed(1)}" y="${(y + 1).toFixed(1)}" width="${(cw - 1).toFixed(1)}" height="${(ch - 1).toFixed(1)}" fill="${fill}"/>`);
    if (tile?.label) {
      cells.push(`<text x="${(x + 16).toFixed(1)}" y="${(y + 30).toFixed(1)}" font-family="${esc(fontFamily)}" font-weight="700" font-size="16" fill="#19191c">${esc(clipUnits(tile.label, 12))}</text>`);
    }
    if (tile?.dataUri) {
      const ix = x + (cw - 160) / 2;
      const iy = y + (ch - 160) / 2;
      if (featured) {
        cells.push(`<rect x="${(ix - 4).toFixed(1)}" y="${(iy - 4).toFixed(1)}" width="168" height="168" fill="#eae7fa" stroke="#6356e5" stroke-width="2"/>`);
      }
      cells.push(`<image x="${ix.toFixed(1)}" y="${iy.toFixed(1)}" width="160" height="160" href="${tile.dataUri}" preserveAspectRatio="xMidYMid meet"/>`);
    }
    if (tile?.meta) {
      cells.push(`<circle cx="${(x + 20).toFixed(1)}" cy="${(y + ch - 18).toFixed(1)}" r="3.5" fill="${dotFill}"/>`);
      cells.push(`<text x="${(x + 30).toFixed(1)}" y="${(y + ch - 14).toFixed(1)}" font-family="${esc(fontFamily)}" font-weight="400" font-size="12" fill="#77777f">${esc(clipUnits(tile.meta, 22))}</text>`);
    }
  }

  return `<rect x="${px}" y="${py}" width="${pw}" height="${ph}" fill="#e3e3e7" stroke="#e3e3e7" stroke-width="1"/>${cells.join('')}`;
}

function renderTimeline4(tiles: OgTile[], fontFamily: string): string {
  const px = 618, py = 52, pw = 524, ph = 526;
  const pad = 22, gap = 16;
  const cw = (pw - pad * 2 - gap) / 2;
  const ch = (ph - pad * 2 - gap) / 2;
  const parts: string[] = [
    `<rect x="${px}" y="${py}" width="${pw}" height="${ph}" fill="#f4f4f5" stroke="#e3e3e7" stroke-width="1"/>`,
    `<line x1="${px + pad}" y1="${py + ph / 2}" x2="${px + pw - pad}" y2="${py + ph / 2}" stroke="#d6d3e8" stroke-width="2"/>`,
  ];

  for (let i = 0; i < 4; i++) {
    const tile = tiles[i];
    const col = i % 2;
    const row = Math.floor(i / 2);
    const x = px + pad + col * (cw + gap);
    const y = py + pad + row * (ch + gap);
    const featured = tile?.featured ?? (i === 2 && Boolean(tile));
    const fill = featured ? '#eae7fa' : '#fafafa';
    const stroke = featured ? '#6356e5' : '#e3e3e7';
    const dotFill = featured ? '#6356e5' : '#458665';

    parts.push(`<rect x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${cw.toFixed(1)}" height="${ch.toFixed(1)}" fill="${fill}" stroke="${stroke}" stroke-width="${featured ? 1.5 : 1}"/>`);
    if (tile?.label) {
      parts.push(`<circle cx="${(x + 18).toFixed(1)}" cy="${(y + 24).toFixed(1)}" r="4" fill="${dotFill}"/>`);
      parts.push(`<text x="${(x + 29).toFixed(1)}" y="${(y + 29).toFixed(1)}" font-family="${esc(fontFamily)}" font-weight="700" font-size="14" fill="#19191c">${esc(clipUnits(tile.label, 14))}</text>`);
    }
    if (tile?.dataUri) {
      const ix = x + (cw - 132) / 2;
      const iy = y + 46;
      if (featured) {
        parts.push(`<rect x="${(ix - 3).toFixed(1)}" y="${(iy - 3).toFixed(1)}" width="138" height="138" fill="#eae7fa" stroke="#6356e5" stroke-width="2"/>`);
      }
      parts.push(`<image x="${ix.toFixed(1)}" y="${iy.toFixed(1)}" width="132" height="132" href="${tile.dataUri}" preserveAspectRatio="xMidYMid meet"/>`);
    }
    if (tile?.meta) {
      parts.push(`<text x="${(x + cw / 2).toFixed(1)}" y="${(y + ch - 16).toFixed(1)}" text-anchor="middle" font-family="${esc(fontFamily)}" font-weight="400" font-size="12" fill="#77777f">${esc(clipUnits(tile.meta, 20))}</text>`);
    }
  }
  return parts.join('');
}

function renderHeroSingle(tiles: OgTile[], fontFamily: string): string {
  const px = 618, py = 52, pw = 524, ph = 526;
  const tile = tiles[0];
  const parts: string[] = [
    `<rect x="${px}" y="${py}" width="${pw}" height="${ph}" fill="#f4f4f5" stroke="#e3e3e7" stroke-width="1"/>`,
  ];
  if (tile?.dataUri) {
    const pad = 28;
    const iw = pw - pad * 2;
    const ih = ph - pad * 2 - (tile.meta ? 28 : 0);
    parts.push(`<rect x="${px + pad - 4}" y="${py + pad - 4}" width="${iw + 8}" height="${ih + 8}" fill="#ffffff" stroke="#d6d3e8" stroke-width="1.5"/>`);
    parts.push(`<image x="${px + pad}" y="${py + pad}" width="${iw}" height="${ih}" href="${tile.dataUri}" preserveAspectRatio="xMidYMid meet"/>`);
  }
  if (tile?.meta) {
    parts.push(`<circle cx="${px + 30}" cy="${py + ph - 22}" r="4" fill="#6356e5"/>`);
    parts.push(`<text x="${px + 42}" y="${py + ph - 17}" font-family="${esc(fontFamily)}" font-weight="400" font-size="13" fill="#77777f">${esc(clipUnits(tile.meta, 42))}</text>`);
  }
  return parts.join('');
}

/** Build the deterministic 1200x630 SVG string for a dynamic OG card. */
export function renderOgSvg(spec: OgCardSpec): string {
  const fontFamily = fontFamiliesForLang(spec.lang).join(', ');
  const site = spec.site ?? 'Glyph Atlas';
  const eyebrow = clipUnits(spec.eyebrow ?? 'glyphatlas.org', 46);
  const footer = clipUnits(spec.footer ?? 'glyphatlas.org', 48);

  const titleLen = textUnits(spec.title);
  const titleSize = titleLen <= 14 ? 50 : titleLen <= 28 ? 40 : 33;
  const titleLineHeight = Math.round(titleSize * 1.24);
  const titleMaxUnits = titleSize >= 48 ? 17 : titleSize >= 38 ? 22 : 27;
  const titleLines = wrapLines(spec.title, titleMaxUnits, 3);

  const subtitleLines = spec.subtitle ? wrapLines(spec.subtitle, 42, 2) : [];

  // Vertically center the copy block between brand (y=110) and footer (y=556).
  const badges = (spec.badges ?? []).filter(Boolean).slice(0, 3);
  const blockH = titleLines.length * titleLineHeight
    + (subtitleLines.length ? 16 + subtitleLines.length * 30 : 0)
    + (badges.length ? 22 + 30 : 0);
  const startY = Math.max(158, Math.round(118 + (430 - blockH) / 2));

  const titleSvg = titleLines.map((line, i) =>
    `<text x="58" y="${startY + i * titleLineHeight + titleSize}" font-family="${esc(fontFamily)}" font-weight="700" font-size="${titleSize}" fill="#19191c">${esc(line)}</text>`,
  ).join('');

  let nextY = startY + titleLines.length * titleLineHeight + 18;
  const subtitleSvg = subtitleLines.map((line, i) =>
    `<text x="58" y="${nextY + i * 30 + 20}" font-family="${esc(fontFamily)}" font-weight="400" font-size="20" fill="#55555d">${esc(line)}</text>`,
  ).join('');
  if (subtitleLines.length) nextY += subtitleLines.length * 30 + 22;

  let badgeX = 58;
  const badgesSvg = badges.map((raw, idx) => {
    const label = clipUnits(raw, 20);
    const w = Math.max(64, Math.round(textUnits(label) * 9.2 + 24));
    if (badgeX + w > 580) return '';
    const bg = idx === 0 ? '#eeebff' : '#f0f0f3';
    const fg = idx === 0 ? '#6356e5' : '#55555d';
    const el = `<rect x="${badgeX}" y="${nextY}" width="${w}" height="30" rx="5" fill="${bg}"/>`
      + `<text x="${badgeX + 12}" y="${nextY + 20}" font-family="${esc(fontFamily)}" font-weight="700" font-size="14" fill="${fg}">${esc(label)}</text>`;
    badgeX += w + 10;
    return el;
  }).join('');

  // Choose right panel layout; automatically degrade 3x3 -> 2x2 -> hero-single when few real images exist.
  const withImage = spec.tiles.filter(t => t.dataUri);
  let effectiveLayout = spec.layout;
  if (effectiveLayout === 'grid-3x3' && withImage.length <= 1) effectiveLayout = 'hero-single';
  else if (effectiveLayout === 'grid-3x3' && withImage.length <= 4) effectiveLayout = 'grid-2x2';
  else if (effectiveLayout === 'grid-2x2' && withImage.length <= 1) effectiveLayout = 'hero-single';
  else if (effectiveLayout === 'timeline-4' && withImage.length <= 1) effectiveLayout = 'hero-single';

  const rightPanel = effectiveLayout === 'grid-3x3' ? renderGrid3x3(spec.tiles, fontFamily)
    : effectiveLayout === 'grid-2x2' ? renderGrid2x2(spec.tiles, fontFamily)
    : effectiveLayout === 'timeline-4' ? renderTimeline4(spec.tiles, fontFamily)
    : renderHeroSingle(spec.tiles, fontFamily);

  return `<svg xmlns="http://www.w3.org/2000/svg" width="${WIDTH}" height="${HEIGHT}" viewBox="0 0 ${WIDTH} ${HEIGHT}">
  <rect width="${WIDTH}" height="${HEIGHT}" fill="#fafafa"/>
  <g transform="translate(58, 52)">
    <rect x="4" y="4" width="11" height="11" fill="#19191c"/>
    <rect x="21" y="4" width="11" height="11" fill="#19191c"/>
    <rect x="4" y="21" width="11" height="11" fill="#19191c"/>
    <rect x="21" y="21" width="11" height="11" fill="none" stroke="#19191c" stroke-width="2.2"/>
    <text x="50" y="18" font-family="${esc(fontFamily)}" font-weight="700" font-size="16" fill="#19191c">${esc(site)}</text>
    <text x="50" y="36" font-family="${esc(fontFamily)}" font-weight="400" font-size="13" fill="#77777f">${esc(eyebrow)}</text>
  </g>
  ${titleSvg}
  ${subtitleSvg}
  ${badgesSvg}
  <g transform="translate(58, 566)">
    <circle cx="4" cy="-4" r="4" fill="#6356e5"/>
    <text x="18" y="0" font-family="${esc(fontFamily)}" font-weight="400" font-size="15" fill="#77777f">${esc(footer)}</text>
  </g>
  ${rightPanel}
</svg>`;
}

/** Rasterize an OgCardSpec to a 1200x630 PNG buffer. */
export async function renderOgPng(
  spec: OgCardSpec,
  options: { fetchFonts?: (family: string, chars: string) => Promise<Uint8Array[]> } = {},
): Promise<Uint8Array> {
  await ensureResvg();
  const families = fontFamiliesForLang(spec.lang);
  const chars = collectCardChars(spec);
  const fetchFonts = options.fetchFonts ?? fetchSubsetFonts;
  const fontBuffers = (await Promise.all(families.map(family => fetchFonts(family, chars)))).flat();
  const svg = renderOgSvg(spec);
  const resvg = new Resvg(svg, {
    fitTo: { mode: 'width', value: WIDTH },
    font: {
      fontBuffers,
      loadSystemFonts: false,
      defaultFontFamily: families[0],
    },
  });
  return resvg.render().asPng();
}
