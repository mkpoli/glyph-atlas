#!/usr/bin/env bun
/**
 * Render per-page, per-locale Open Graph social preview cards (1200x630 JPEG) in the same
 * Swiss-editorial archival gallery style as `apps/review/static/og-image.png`.
 *
 *   bun apps/review/tools/build-og-cards.mjs
 */
import { mkdirSync, readFileSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import Browser from './browser.mjs'

const REVIEW = new URL('..', import.meta.url).pathname
const LOCALES_DIR = join(REVIEW, 'src/locales')
const CROPS_DIR = join(REVIEW, 'tools/og-crops')
const OUT_DIR = join(REVIEW, 'static/og')

const LOCALE_TAGS = ['en', 'ja', 'zh-Hant', 'zh-Hans', 'ko', 'ko-Kore', 'vi', 'vi-Hani', 'lzh', 'ja-x-classical']

const CROPS = [
  { char: '永', cp: 'U+6C38', file: 'U+6C38_3.png' },
  { char: '文', cp: 'U+6587', file: 'U+6587_3.png' },
  { char: '字', cp: 'U+5B57', file: 'U+5B57_2.png' },
  { char: '書', cp: 'U+66F8', file: 'U+66F8_3.png' },
  { char: '春', cp: 'U+6625', file: 'U+6625_3.png', featured: true },
  { char: '風', cp: 'U+98A8', file: 'U+98A8_3.png' },
  { char: '山', cp: 'U+5C71', file: 'U+5C71_0.png' },
  { char: '水', cp: 'U+6C34', file: 'U+6C34_hi_6.png' },
  { char: '花', cp: 'U+82B1', file: 'U+82B1_hi_7.png' },
]

const cropDataUri = Object.fromEntries(
  CROPS.map(c => [c.char, `data:image/png;base64,${readFileSync(join(CROPS_DIR, c.file)).toString('base64')}`]),
)

const en = JSON.parse(readFileSync(join(LOCALES_DIR, 'en.json'), 'utf8'))
const loadLocale = tag => {
  const cat = JSON.parse(readFileSync(join(LOCALES_DIR, `${tag}.json`), 'utf8'))
  return key => cat[key] ?? en[key] ?? ''
}

const esc = s => String(s ?? '').replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;').replaceAll('"', '&quot;')
const clip = (s, max = 145) => {
  const clean = String(s ?? '').replace(/\s+/g, ' ').trim()
  if (clean.length <= max) return clean
  const cut = clean.slice(0, max - 1)
  const sp = cut.lastIndexOf(' ')
  return (sp > max * 0.65 ? cut.slice(0, sp) : cut).trimEnd() + '…'
}

const PAGES = [
  { slug: 'roadmap', titleKey: 'roadmap.title', descKey: 'meta.description', visual: 'roadmap' },
  { slug: 'datasets', titleKey: 'datasets.title', descKey: 'meta.description', visual: 'datasets' },
  { slug: 'timeline', titleKey: 'timeline.title', descKey: 'meta.description', visual: 'timeline' },
  { slug: 'stemma', titleKey: 'stemma.title', descKey: 'stemma.description', visual: 'stemma' },
  { slug: 'hierarchy', titleKey: 'hierarchy.title', descKey: 'hierarchy.intro', visual: 'hierarchy' },
  { slug: 'about', titleKey: 'about.title', descKey: 'about.intro', visual: 'grid' },
  { slug: 'ranking', titleKey: 'ranking.title', descKey: 'ranking.hint', visual: 'grid' },
  { slug: 'contact', titleKey: 'contact.title', descKey: 'contact.intro', visual: 'grid' },
  { slug: 'changelog', titleKey: 'changelog.title', descKey: 'meta.description', visual: 'timeline' },
  { slug: 'books', titleKey: 'books.heading', descKey: 'meta.description', visual: 'grid' },
  { slug: 'graphemes', titleKey: 'graphemes.title', descKey: 'graphemes.description', visual: 'grid' },
  { slug: 'crop-counts', titleKey: 'cropCounts.title', descKey: 'meta.description', visual: 'datasets' },
  { slug: 'blog', titleKey: 'blog.title', descKey: 'blog.intro', visual: 'grid' },
  { slug: 'style-space', titleKey: 'styleSpace.title', descKey: 'styleSpace.description', visual: 'grid' },
]

function rightVisual(page, t) {
  if (page.visual === 'roadmap') {
    const rows = [
      { crop: '書', label: t('roadmap.stage.dictionaries'), pct: 86, accent: false },
      { crop: '春', label: t('roadmap.stage.calligraphy'), pct: 68, accent: true },
      { crop: '永', label: t('roadmap.stage.classics'), pct: 52, accent: false },
      { crop: '文', label: t('roadmap.stage.corpora'), pct: 94, accent: false },
    ]
    return `<div class="panel panel-list">
      ${rows.map(r => `
        <div class="stage-row ${r.accent ? 'featured' : ''}">
          <div class="mini-crop ${r.accent ? 'framed' : ''}"><img src="${cropDataUri[r.crop]}" alt="" /></div>
          <div class="stage-body">
            <div class="stage-head">
              <span class="stage-name">${esc(r.label)}</span>
              <span class="dot ${r.accent ? 'violet' : 'green'}"></span>
            </div>
            <div class="bar"><span style="width:${r.pct}%" class="${r.accent ? 'violet' : 'green'}"></span></div>
          </div>
        </div>
      `).join('')}
    </div>`
  }
  if (page.visual === 'datasets') {
    const rows = [
      { crop: '永', name: 'Han · 漢字', meta: 'Parquet · tar.gz · Hugging Face', featured: true },
      { crop: '文', name: 'Kana · 仮名・変体仮名', meta: 'Parquet · tar.gz · CC BY-SA 4.0', featured: false },
      { crop: '字', name: 'Tangut · 西夏文', meta: 'Parquet · tar.gz · CC BY-SA 4.0', featured: false },
      { crop: '風', name: 'Chữ Nôm · 喃字', meta: 'Parquet · tar.gz · CC BY-SA 4.0', featured: false },
    ]
    return `<div class="panel panel-list">
      ${rows.map(r => `
        <div class="stage-row ${r.featured ? 'featured' : ''}">
          <div class="mini-crop ${r.featured ? 'framed' : ''}"><img src="${cropDataUri[r.crop]}" alt="" /></div>
          <div class="stage-body">
            <div class="stage-head">
              <span class="stage-name">${esc(r.name)}</span>
              <span class="badge">CC BY-SA 4.0</span>
            </div>
            <div class="mono-meta">${esc(r.meta)}</div>
          </div>
        </div>
      `).join('')}
    </div>`
  }
  if (page.visual === 'timeline') {
    const stops = [
      { year: 'c. 600', crop: '永', cp: 'U+6C38', featured: false },
      { year: 'c. 1000', crop: '書', cp: 'U+66F8', featured: false },
      { year: 'c. 1400', crop: '春', cp: 'U+6625', featured: true },
      { year: 'c. 1700', crop: '花', cp: 'U+82B1', featured: false },
    ]
    return `<div class="panel panel-timeline">
      <div class="rail"></div>
      <div class="timeline-grid">
        ${stops.map(s => `
          <div class="tl-card ${s.featured ? 'featured' : ''}">
            <div class="tl-year"><span class="dot ${s.featured ? 'violet' : 'green'}"></span>${s.year}</div>
            <div class="tl-crop ${s.featured ? 'framed' : ''}"><img src="${cropDataUri[s.crop]}" alt="" /></div>
            <div class="tl-foot">${s.crop} · ${s.cp}</div>
          </div>
        `).join('')}
      </div>
    </div>`
  }
  if (page.visual === 'stemma') {
    return `<div class="panel panel-stemma">
      <svg class="stemma-lines" viewBox="0 0 500 526" fill="none">
        <path d="M250 164 V246 M250 246 H102 V334 M250 246 V334 M250 246 H398 V334" stroke="#c7c4d6" stroke-width="2" />
        <path d="M250 164 V334" stroke="#6356e5" stroke-width="2.5" />
      </svg>
      <div class="stemma-top">
        <div class="stemma-node featured">
          <div class="stemma-crop framed"><img src="${cropDataUri['春']}" alt="" /></div>
          <span class="mono-meta">U+6625 · Root</span>
        </div>
      </div>
      <div class="stemma-children">
        <div class="stemma-node"><div class="stemma-crop"><img src="${cropDataUri['永']}" alt="" /></div><span class="mono-meta">Edition A</span></div>
        <div class="stemma-node featured"><div class="stemma-crop framed"><img src="${cropDataUri['書']}" alt="" /></div><span class="mono-meta">Edition B</span></div>
        <div class="stemma-node"><div class="stemma-crop"><img src="${cropDataUri['風']}" alt="" /></div><span class="mono-meta">Edition C</span></div>
      </div>
    </div>`
  }
  if (page.visual === 'hierarchy') {
    const tiers = [
      { code: '01', name: '字種 · Grapheme', sample: '春 (U+6625)', crop: '春', featured: false },
      { code: '02', name: '構形 · Structure', sample: '⿱𡗗日', crop: '書', featured: false },
      { code: '03', name: '字体 · Form', sample: 'Variant cluster', crop: '永', featured: true },
      { code: '04', name: '字形 · Glyph crop', sample: 'Manuscript occurrence', crop: '花', featured: false },
    ]
    return `<div class="panel panel-list">
      ${tiers.map(r => `
        <div class="stage-row ${r.featured ? 'featured' : ''}">
          <div class="mini-crop ${r.featured ? 'framed' : ''}"><img src="${cropDataUri[r.crop]}" alt="" /></div>
          <div class="stage-body">
            <div class="stage-head">
              <span class="stage-name">${esc(r.name)}</span>
              <span class="badge">${r.code}</span>
            </div>
            <div class="mono-meta">${esc(r.sample)}</div>
          </div>
        </div>
      `).join('')}
    </div>`
  }
  // Default 3x3 specimen grid (matches og-image.png)
  return `<div class="panel grid-3x3">
    ${CROPS.map(c => `
      <div class="tile ${c.featured ? 'featured' : ''}">
        <span class="tile-char">${c.char}</span>
        <div class="tile-crop ${c.featured ? 'framed' : ''}"><img src="${cropDataUri[c.char]}" alt="" /></div>
        <div class="tile-foot"><span class="dot ${c.featured ? 'violet' : 'green'}"></span>${c.cp}</div>
      </div>
    `).join('')}
  </div>`
}

function renderHtml(tag, page, t) {
  const site = t('app.name')
  const title = t(page.titleKey)
  const desc = clip(t(page.descKey), tag === 'en' || tag === 'vi' ? 148 : 74)
  const isLongTitle = title.length > 16
  return `<!doctype html>
<html lang="${tag}">
<head>
<meta charset="utf-8" />
<style>
  * { box-sizing: border-box; margin: 0; padding: 0; }
  body {
    width: 1200px; height: 630px; overflow: hidden;
    background: #fafafa; color: #19191c;
    font-family: Inter, "Helvetica Neue", Arial, "GenZui Sans", "Noto Sans CJK TC", "Noto Sans CJK JP", "Noto Sans CJK SC", "Noto Sans CJK KR", "Noto Sans", sans-serif;
    display: grid; grid-template-columns: 560px 1fr; gap: 40px;
    padding: 52px 58px;
  }
  .left { display: flex; flex-direction: column; justify-content: space-between; min-width: 0; }
  .brand { display: flex; align-items: center; gap: 16px; }
  .brand svg { width: 38px; height: 38px; flex: none; }
  .brand-text { display: flex; flex-direction: column; gap: 2px; }
  .brand-en { font-size: 15px; font-weight: 700; letter-spacing: .04em; color: #19191c; }
  .brand-local { font-size: 13px; color: #77777f; letter-spacing: .08em; }
  .copy { display: flex; flex-direction: column; gap: 18px; padding-right: 8px; }
  h1 {
    font-size: ${isLongTitle ? '44px' : '54px'};
    line-height: 1.15; font-weight: 750; letter-spacing: -0.02em; color: #19191c;
    text-wrap: balance;
  }
  .desc {
    font-size: 20px; line-height: 1.5; color: #55555d; font-weight: 400;
  }
  .foot {
    display: flex; align-items: center; gap: 10px;
    font-family: ui-monospace, SFMono-Regular, Consolas, monospace;
    font-size: 15px; color: #77777f; letter-spacing: .02em;
  }
  .dot { width: 8px; height: 8px; border-radius: 50%; display: inline-block; flex: none; }
  .dot.violet { background: #6356e5; }
  .dot.green { background: #458665; }

  .right { display: flex; align-items: center; justify-content: center; min-width: 0; }
  .panel {
    width: 100%; height: 100%;
    border: 1px solid #e3e3e7; background: #e3e3e7;
    overflow: hidden;
  }
  /* 3x3 specimen grid */
  .grid-3x3 {
    display: grid; grid-template-columns: repeat(3, 1fr); grid-template-rows: repeat(3, 1fr); gap: 1px;
  }
  .tile {
    background: #f4f4f5; padding: 10px 12px;
    display: flex; flex-direction: column; justify-content: space-between; align-items: center; position: relative;
  }
  .tile.featured { background: #eae7fa; }
  .tile-char { align-self: flex-start; font-size: 14px; font-weight: 500; color: #19191c; line-height: 1; }
  .tile-crop { width: 100px; height: 100px; display: grid; place-items: center; }
  .tile-crop img { max-width: 100%; max-height: 100%; object-fit: contain; display: block; }
  .framed img { padding: 3px; border: 2px solid #6356e5; background: #eae7fa; }
  .tile-foot {
    align-self: flex-start; display: flex; align-items: center; gap: 6px;
    font-family: ui-monospace, SFMono-Regular, Consolas, monospace; font-size: 11px; color: #77777f;
  }
  .tile-foot .dot { width: 6px; height: 6px; }

  /* List panels (roadmap, datasets, hierarchy) */
  .panel-list {
    display: grid; grid-template-rows: repeat(4, 1fr); gap: 1px;
  }
  .stage-row {
    background: #f4f4f5; padding: 16px 22px;
    display: flex; align-items: center; gap: 20px;
  }
  .stage-row.featured { background: #eae7fa; }
  .mini-crop { width: 82px; height: 82px; flex: none; display: grid; place-items: center; }
  .mini-crop img { max-width: 100%; max-height: 100%; object-fit: contain; display: block; }
  .stage-body { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 10px; }
  .stage-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
  .stage-name { font-size: 19px; font-weight: 600; color: #19191c; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .bar { height: 7px; background: #e3e3e7; border-radius: 4px; overflow: hidden; }
  .bar span { display: block; height: 100%; border-radius: 4px; }
  .bar span.green { background: #458665; }
  .bar span.violet { background: #6356e5; }
  .badge {
    font-family: ui-monospace, SFMono-Regular, Consolas, monospace;
    font-size: 11px; font-weight: 600; color: #6356e5; background: #eeebff;
    padding: 3px 8px; border-radius: 4px; flex: none;
  }
  .mono-meta {
    font-family: ui-monospace, SFMono-Regular, Consolas, monospace;
    font-size: 13px; color: #77777f;
  }

  /* Timeline panel */
  .panel-timeline {
    background: #f4f4f5; position: relative; padding: 28px 24px;
    display: flex; align-items: center;
  }
  .rail {
    position: absolute; left: 24px; right: 24px; top: 50%; height: 2px; background: #d6d3e8;
  }
  .timeline-grid {
    position: relative; z-index: 1; width: 100%;
    display: grid; grid-template-columns: repeat(2, 1fr); gap: 18px;
  }
  .tl-card {
    background: #fafafa; border: 1px solid #e3e3e7; padding: 16px;
    display: flex; flex-direction: column; align-items: center; gap: 10px;
  }
  .tl-card.featured { background: #eae7fa; border-color: #6356e5; }
  .tl-year {
    align-self: flex-start; display: flex; align-items: center; gap: 7px;
    font-family: ui-monospace, SFMono-Regular, Consolas, monospace; font-size: 13px; font-weight: 600; color: #19191c;
  }
  .tl-crop { width: 112px; height: 112px; display: grid; place-items: center; }
  .tl-crop img { max-width: 100%; max-height: 100%; object-fit: contain; display: block; }
  .tl-foot { font-family: ui-monospace, SFMono-Regular, Consolas, monospace; font-size: 12px; color: #77777f; }

  /* Stemma panel */
  .panel-stemma {
    background: #f4f4f5; position: relative; padding: 34px 24px;
    display: flex; flex-direction: column; justify-content: space-between;
  }
  .stemma-lines { position: absolute; inset: 0; width: 100%; height: 100%; pointer-events: none; }
  .stemma-top, .stemma-children { position: relative; z-index: 1; display: flex; justify-content: center; gap: 22px; }
  .stemma-node {
    background: #fafafa; border: 1px solid #e3e3e7; padding: 12px;
    display: flex; flex-direction: column; align-items: center; gap: 8px; width: 146px;
  }
  .stemma-node.featured { background: #eae7fa; border-color: #6356e5; }
  .stemma-crop { width: 96px; height: 96px; display: grid; place-items: center; }
  .stemma-crop img { max-width: 100%; max-height: 100%; object-fit: contain; display: block; }
</style>
</head>
<body>
  <div class="left">
    <div class="brand">
      <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32" fill="none">
        <path d="M4 4h9v9H4zM19 4h9v9h-9zM4 19h9v9H4z" fill="#19191c"/>
        <path d="M19 19h9v9h-9z" stroke="#19191c" stroke-width="2"/>
      </svg>
      <div class="brand-text">
        <span class="brand-en">${esc(site === 'Glyph Atlas' ? 'Glyph Atlas' : `${site} · Glyph Atlas`)}</span>
        <span class="brand-local">glyphatlas.org/${esc(tag)}/${esc(page.slug)}</span>
      </div>
    </div>
    <div class="copy">
      <h1>${esc(title)}</h1>
      <p class="desc">${esc(desc)}</p>
    </div>
    <div class="foot">
      <span class="dot violet"></span>
      <span>glyphatlas.org</span>
    </div>
  </div>
  <div class="right">${rightVisual(page, t)}</div>
</body>
</html>`
}

const browser = await Browser.launch({ width: 1200, height: 630 })
try {
  let count = 0
  for (const tag of LOCALE_TAGS) {
    const t = loadLocale(tag)
    const dir = join(OUT_DIR, tag)
    mkdirSync(dir, { recursive: true })
    for (const page of PAGES) {
      const html = renderHtml(tag, page, t)
      await browser.send('Page.setDocumentContent', {
        frameId: (await browser.send('Page.getFrameTree')).frameTree.frame.id,
        html,
      })
      await browser.evaluate('document.fonts.ready')
      const { data } = await browser.send('Page.captureScreenshot', {
        format: 'jpeg',
        quality: 90,
        clip: { x: 0, y: 0, width: 1200, height: 630, scale: 1 },
      })
      writeFileSync(join(dir, `${page.slug}.jpg`), Buffer.from(data, 'base64'))
      count++
    }
  }
  console.log(`Generated ${count} OG cards under apps/review/static/og/`)
} finally {
  await browser.close()
}
