import { describe, expect, it } from 'bun:test';
import { Database } from 'bun:sqlite';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import {
  clipUnits,
  collectCardChars,
  downsampleRgba,
  extractMediaKey,
  fontFamiliesForLang,
  fontFamilyForLang,
  renderOgPng,
  renderOgSvg,
  rgbaToPng,
  wrapLines,
  type OgCardSpec,
} from './ogRenderer';
import { bookSampleCropsQuery } from './routes/og';

const SAMPLE_HEX = 'a72001544b697dfd24c6f0eabc42cdfd435b93959b6a304952f2e644d98b26dd';

describe('ogRenderer utilities', () => {
  it('extracts 64-hex media keys from paths and bare keys', () => {
    expect(extractMediaKey(`/atlas/media/${SAMPLE_HEX}.webp`)).toBe(SAMPLE_HEX);
    expect(extractMediaKey(SAMPLE_HEX.toUpperCase())).toBe(SAMPLE_HEX);
    expect(extractMediaKey('/atlas/media/not-a-key.webp')).toBeNull();
    expect(extractMediaKey(null)).toBeNull();
  });

  it('picks locale-appropriate Noto Sans CJK font families with cross-CJK fallbacks', () => {
    expect(fontFamilyForLang('ja')).toBe('Noto Sans JP');
    expect(fontFamilyForLang('ko')).toBe('Noto Sans KR');
    expect(fontFamilyForLang('zh-Hans')).toBe('Noto Sans SC');
    expect(fontFamilyForLang('zh-Hant')).toBe('Noto Sans TC');
    expect(fontFamilyForLang('en')).toBe('Noto Sans TC');
    expect(fontFamilyForLang(undefined)).toBe('Noto Sans TC');
    expect(fontFamiliesForLang('en')).toEqual(['Noto Sans TC', 'Noto Sans JP', 'Noto Sans SC']);
    expect(fontFamiliesForLang('ja')).toEqual(['Noto Sans JP', 'Noto Sans TC']);
  });

  it('wraps mixed CJK and Latin titles cleanly within line limits', () => {
    const lines = wrapLines('古典漢法辭典（Couvreur, Dictionnaire classique de la langue chinoise, 1911）', 22, 3);
    expect(lines.length).toBeGreaterThanOrEqual(2);
    expect(lines.length).toBeLessThanOrEqual(3);
    expect(lines[0]).toContain('古典漢法辭典');
    expect(clipUnits('short', 20)).toBe('short');
    expect(clipUnits('a very long line that needs truncation', 12)).toMatch(/…$/);
  });

  it('downsamples large RGBA buffers and encodes a valid PNG header', async () => {
    const w = 40, h = 20;
    const rgba = new Uint8Array(w * h * 4);
    for (let i = 0; i < rgba.length; i += 4) {
      rgba[i] = 40; rgba[i + 1] = 60; rgba[i + 2] = 180; rgba[i + 3] = 255;
    }
    const scaled = downsampleRgba(rgba, w, h, 10);
    expect(scaled.width).toBe(10);
    expect(scaled.height).toBe(5);

    const png = await rgbaToPng(rgba, w, h, 10);
    // PNG magic bytes: 89 50 4E 47 0D 0A 1A 0A
    expect(Array.from(png.subarray(0, 8))).toEqual([137, 80, 78, 71, 13, 10, 26, 10]);
    const view = new DataView(png.buffer, png.byteOffset, png.byteLength);
    expect(view.getUint32(16)).toBe(10); // IHDR width
    expect(view.getUint32(20)).toBe(5);  // IHDR height
  });
});

describe('renderOgSvg and renderOgPng', () => {
  const dummyTile = (label: string, meta: string) => ({
    label,
    meta,
    dataUri: 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==',
  });

  it('renders 3x3 grid when 5+ crops are present and degrades to 2x2 or hero-single for fewer', () => {
    const nine = Array.from({ length: 9 }, (_, i) => dummyTile(`字${i}`, `U+5B5${i}`));
    const svg9 = renderOgSvg({ title: '古典漢法辭典', layout: 'grid-3x3', tiles: nine, badges: ['1911', '1,053 pages'] });
    expect((svg9.match(/<image /g) ?? []).length).toBe(9);
    expect(svg9).toContain('古典漢法辭典');
    expect(svg9).toContain('1,053 pages');

    const three = nine.slice(0, 3);
    const svg3 = renderOgSvg({ title: 'Sparse Book', layout: 'grid-3x3', tiles: three });
    expect((svg3.match(/<image /g) ?? []).length).toBe(3);

    const one = nine.slice(0, 1);
    const svg1 = renderOgSvg({ title: 'Single Crop', layout: 'grid-3x3', tiles: one });
    expect((svg1.match(/<image /g) ?? []).length).toBe(1);
  });

  it('collects unique characters for font subsetting and rasterizes a 1200x630 PNG', async () => {
    const spec: OgCardSpec = {
      lang: 'zh-Hant',
      title: '古典漢法辭典',
      subtitle: '1911 · 1,053 pages',
      badges: ['1911', '42,810 crops'],
      layout: 'grid-3x3',
      tiles: Array.from({ length: 9 }, (_, i) => dummyTile('春', `U+662${i}`)),
    };
    const chars = collectCardChars(spec);
    expect(chars).toContain('古');
    expect(chars).toContain('典');
    expect(chars).toContain('春');

    const png = await renderOgPng(spec, { fetchFonts: async () => [] });
    expect(Array.from(png.subarray(0, 8))).toEqual([137, 80, 78, 71, 13, 10, 26, 10]);
    const view = new DataView(png.buffer, png.byteOffset, png.byteLength);
    expect(view.getUint32(16)).toBe(1200);
    expect(view.getUint32(20)).toBe(630);
  });
});

describe('D1 query plan cost guard for OG book sampling', () => {
  it('uses COVERING INDEX crop_book_style with no table scan and no temp B-tree', () => {
    const db = new Database(':memory:');
    const migrations = join(import.meta.dir, '..', 'migrations-atlas');
    db.exec(readFileSync(join(migrations, '0001_init.sql'), 'utf8'));
    db.exec(readFileSync(join(migrations, '0031_browse_style.sql'), 'utf8'));
    const plan = db.query(`EXPLAIN QUERY PLAN ${bookSampleCropsQuery()}`).all(42) as { detail: string }[];
    const details = plan.map(r => r.detail).join('\n');
    expect(details).toContain('USING COVERING INDEX crop_book_style');
    expect(details).not.toContain('SCAN crops');
    expect(details).not.toContain('USE TEMP B-TREE');
    db.close();
  });
});
