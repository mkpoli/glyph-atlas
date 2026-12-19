<script>
  import Seo from '$components/Seo.svelte'
  import LinkMark from '$components/LinkMark.svelte'
  import { t, localize } from '$lib/i18n.svelte.js'

  const REPO = 'https://github.com/mkpoli/glyph-atlas'
  const RARE_SITE = 'https://rare.glyphatlas.org'

  const LAYERS = [
    { id: 'grapheme', code: 'grapheme', example: '假仮 · 戸（戶户戸） · ね（ネ𛂔𛄧）', url: '/grapheme/U+4EEE' },
    { id: 'structure', code: 'structure', example: '峰（⿰山夆） / 峯（⿱山夆）', url: '/grapheme/U+5CF0' },
    { id: 'form', code: 'form', example: '説 · 說 · 说 · 突󠄃 · ⿰月兊', url: '/grapheme/U+8AAA' },
    { id: 'glyph', code: 'glyph / crop', example: 'crop#…', url: null },
    { id: 'style', code: 'style', example: '楷 · 行 · 草 · 篆 · 隸', url: null },
  ]

  const PASSES = ['curated', 'pass1', 'pass2', 'pass3', 'pass4', 'rulings']

  const CASES = [
    {
      id: 'utsu',
      pair: '欝 (U+6B1D) / 鬱 (U+9B31)',
      links: [
        { label: '鬱', path: '/grapheme/' + encodeURIComponent('鬱') },
        { label: '欝', path: '/form/' + encodeURIComponent('欝') },
      ],
    },
    {
      id: 'to',
      pair: '戶 (U+6236) / 户 (U+6237) / 戸 (U+6238)',
      links: [{ label: '戸', path: '/grapheme/' + encodeURIComponent('戸') }],
    },
    {
      id: 'mergers',
      pair: '后 / 後 · 弁 / 辨瓣辯 · 郁 / 鬱',
      links: [
        { label: '后', path: '/grapheme/' + encodeURIComponent('后') },
        { label: '後', path: '/grapheme/' + encodeURIComponent('後') },
        { label: '弁', path: '/grapheme/' + encodeURIComponent('弁') },
      ],
    },
    {
      id: 'compat',
      pair: '說 (U+F96F, U+F9A1) · 突 (U+FA55 → U+7A81 U+E0103)',
      links: [
        { label: '說', path: '/grapheme/' + encodeURIComponent('說') },
        { label: '突', path: '/grapheme/' + encodeURIComponent('突') },
      ],
    },
    {
      id: 'unencoded',
      pair: '⿰月兊 · U+F0000 (事)',
      links: [{ label: '事', path: '/grapheme/' + encodeURIComponent('事') }],
    },
    {
      id: 'kanaSeal',
      pair: 'ね / ネ / 𛂔 / 𛄧 · 春 / 萅 / 𽌇',
      links: [
        { label: 'ね', path: '/grapheme/' + encodeURIComponent('ね') },
        { label: '春', path: '/grapheme/' + encodeURIComponent('春') },
      ],
    },
  ]

  const TOC = ['principle', 'layers', 'grouping', 'examples', 'rulings']
</script>

<Seo title={t('hierarchy.title')} description={t('hierarchy.intro')} />

<article class="hierarchy">
  <header class="hierarchy-head">
    <h1>{t('hierarchy.title')}</h1>
    <p class="hierarchy-intro">{t('hierarchy.intro')}</p>
    <nav class="hierarchy-toc" aria-label={t('hierarchy.toc.aria')}>
      {#each TOC as id (id)}
        <a href={`#${id}`}>{t(`hierarchy.${id}.title`)}</a>
      {/each}
    </nav>
  </header>

  <section id="principle">
    <h2>{t('hierarchy.principle.title')}</h2>
    <p>{t('hierarchy.principle.body1')}</p>
    <p>{t('hierarchy.principle.body2')}</p>
  </section>

  <section id="layers">
    <h2>{t('hierarchy.layers.title')}</h2>
    <p>{t('hierarchy.layers.intro')}</p>
    <div
      class="table-wrapper"
      tabindex="0"
      role="region"
      aria-labelledby="layers-table-caption"
    >
      <table
        class="hierarchy-table"
        style={`--label-1: "${t('hierarchy.layers.col.layer')}"; --label-2: "${t('hierarchy.layers.col.holds')}"; --label-3: "${t('hierarchy.layers.col.example')}";`}
      >
        <caption id="layers-table-caption" class="visually-hidden">{t('hierarchy.layers.title')}</caption>
        <thead>
          <tr>
            <th scope="col">{t('hierarchy.layers.col.layer')}</th>
            <th scope="col">{t('hierarchy.layers.col.holds')}</th>
            <th scope="col">{t('hierarchy.layers.col.example')}</th>
          </tr>
        </thead>
        <tbody>
          {#each LAYERS as row (row.id)}
            <tr>
              <th scope="row">
                <span class="layer-name">{t(`hierarchy.layer.${row.id}.name`)}</span>
                <code class="layer-code">{row.code}</code>
              </th>
              <td>{t(`hierarchy.layer.${row.id}.holds`)}</td>
              <td class="glyph-cell">
                {#if row.url}
                  <a href={localize(row.url)}>{row.example}</a>
                {:else}
                  <span>{row.example}</span>
                {/if}
              </td>
            </tr>
          {/each}
        </tbody>
      </table>
    </div>
    <p class="hierarchy-note">{t('hierarchy.layers.pagesNote')}</p>
  </section>

  <section id="grouping">
    <h2>{t('hierarchy.grouping.title')}</h2>
    <p>{t('hierarchy.grouping.intro')}</p>
    <ol class="pass-list">
      {#each PASSES as id (id)}
        <li id={`grouping-${id}`}>
          <h3>{t(`hierarchy.pass.${id}.title`)}</h3>
          <p>{t(`hierarchy.pass.${id}.body`)}</p>
        </li>
      {/each}
    </ol>
  </section>

  <section id="examples">
    <h2>{t('hierarchy.examples.title')}</h2>
    <p>{t('hierarchy.examples.intro')}</p>
    <div class="case-list">
      {#each CASES as item (item.id)}
        <article class="case-card" id={`case-${item.id}`}>
          <header class="case-head">
            <div class="case-title-wrap">
              <h3>{t(`hierarchy.case.${item.id}.title`)}</h3>
              <span class="case-pair">{item.pair}</span>
            </div>
            <div class="case-links">
              {#each item.links as link (link.path)}
                <a class="case-chip" href={localize(link.path)}>{link.label}</a>
              {/each}
            </div>
          </header>
          <p class="case-status"><strong>{t(`hierarchy.case.${item.id}.status`)}</strong></p>
          <p>{t(`hierarchy.case.${item.id}.body`)}</p>
        </article>
      {/each}
    </div>
  </section>

  <section id="rulings">
    <h2>{t('hierarchy.rulings.title')}</h2>
    <p>{t('hierarchy.rulings.body')}</p>
    <ul class="hierarchy-links">
      <li><a href={`${REPO}/blob/main/data/vocab/grapheme-rulings.tsv`} rel="noopener" target="_blank"><LinkMark name="code" />grapheme-rulings.tsv ↗</a></li>
      <li><a href={`${REPO}/blob/main/data/vocab/graphemes.yaml`} rel="noopener" target="_blank"><LinkMark name="code" />graphemes.yaml ↗</a></li>
      <li><a href={`${REPO}/blob/main/src/glyph_atlas/shape_families.py`} rel="noopener" target="_blank"><LinkMark name="code" />shape_families.py ↗</a></li>
      <li><a href={`${REPO}/issues`} rel="noopener" target="_blank"><LinkMark name="github" />{t('hierarchy.rulings.issues')} ↗</a></li>
      <li><a href={RARE_SITE} rel="noopener" target="_blank">{t('hierarchy.rulings.rare')} ↗</a></li>
    </ul>
  </section>
</article>

<style>
  .hierarchy {
    max-width: 780px;
    margin: auto;
    padding: 40px 20px 72px;
    font-size: 14px;
    line-height: 1.75;
  }
  .hierarchy h1 {
    font-size: 30px;
    font-weight: 500;
    letter-spacing: -.6px;
  }
  .hierarchy-intro {
    color: var(--muted);
    margin: 8px 0 18px;
  }
  .hierarchy-toc {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
    margin-bottom: 12px;
  }
  .hierarchy-toc a {
    display: inline-flex;
    align-items: center;
    padding: 5px 11px;
    border: 1px solid var(--line);
    border-radius: 999px;
    background: var(--surface);
    font-size: 12px;
    font-weight: 500;
    text-decoration: none;
  }
  .hierarchy-toc a:hover {
    border-color: var(--line-hover);
  }
  .hierarchy section {
    margin-top: 32px;
    scroll-margin-top: 24px;
  }
  .hierarchy h2 {
    font-size: 18px;
    font-weight: 600;
    margin: 0 0 10px;
  }
  .hierarchy h3 {
    font-size: 15px;
    font-weight: 600;
    margin: 0 0 4px;
  }
  .hierarchy p + p {
    margin-top: 10px;
  }
  .hierarchy a {
    text-decoration: underline;
    text-underline-offset: 2px;
  }
  .hierarchy-note {
    margin-top: 12px;
    color: var(--muted);
    font-size: 13px;
  }

  .table-wrapper {
    margin-top: 14px;
    overflow: auto;
    max-inline-size: 100%;
    border: 1px solid var(--line);
    border-radius: 10px;
    background: var(--surface);
    container-type: inline-size;
  }
  .hierarchy-table {
    width: 100%;
    border-collapse: separate;
    border-spacing: 0;
    font-size: 13px;
    line-height: 1.6;
  }
  .hierarchy-table thead {
    position: sticky;
    inset-block-start: 0;
    z-index: 1;
    background: var(--surface-subtle);
  }
  .hierarchy-table th,
  .hierarchy-table td {
    padding: 11px 14px;
    text-align: left;
    vertical-align: top;
    border-bottom: 1px solid var(--line);
  }
  .hierarchy-table thead th {
    font-size: 12px;
    font-weight: 600;
    color: var(--muted);
    white-space: nowrap;
  }
  .hierarchy-table tbody tr:last-child th,
  .hierarchy-table tbody tr:last-child td {
    border-bottom: 0;
  }
  .hierarchy-table tbody th {
    position: sticky;
    inset-inline-start: 0;
    background: var(--surface);
    font-weight: 600;
    white-space: nowrap;
  }
  .layer-name {
    display: block;
  }
  .layer-code {
    display: inline-block;
    margin-top: 2px;
    font-size: 11px;
    font-weight: 400;
    color: var(--muted);
    font-family: ui-monospace, SFMono-Regular, Consolas, monospace;
  }
  .glyph-cell {
    font-family: var(--char-font);
    white-space: nowrap;
  }

  @container (width < 560px) {
    .hierarchy-table,
    .hierarchy-table thead,
    .hierarchy-table tbody,
    .hierarchy-table tr,
    .hierarchy-table th,
    .hierarchy-table td {
      display: block;
    }
    .hierarchy-table thead {
      display: none;
    }
    .hierarchy-table tr {
      border-bottom: 1px solid var(--line);
      padding: 8px 0;
    }
    .hierarchy-table tr:last-child {
      border-bottom: 0;
    }
    .hierarchy-table th,
    .hierarchy-table td {
      border-bottom: 0;
      padding: 4px 14px;
      white-space: normal;
    }
    .hierarchy-table tbody th {
      position: static;
      padding-bottom: 2px;
    }
    .hierarchy-table td:nth-child(2)::before {
      content: var(--label-2) ": ";
      font-weight: 600;
      color: var(--muted);
    }
    .hierarchy-table td:nth-child(3)::before {
      content: var(--label-3) ": ";
      font-weight: 600;
      color: var(--muted);
      font-family: var(--ga-font-ui);
    }
  }

  .pass-list {
    margin: 14px 0 0;
    padding-left: 20px;
    display: grid;
    gap: 14px;
  }
  .pass-list li {
    scroll-margin-top: 24px;
  }

  .case-list {
    display: grid;
    gap: 14px;
    margin-top: 14px;
  }
  .case-card {
    padding: 16px 18px;
    border: 1px solid var(--line);
    border-radius: 10px;
    background: var(--surface);
    scroll-margin-top: 24px;
  }
  .case-head {
    display: flex;
    flex-wrap: wrap;
    align-items: flex-start;
    justify-content: space-between;
    gap: 8px 14px;
    margin-bottom: 8px;
  }
  .case-title-wrap {
    display: flex;
    flex-direction: column;
    gap: 2px;
  }
  .case-pair {
    font-family: var(--char-font);
    font-size: 13px;
    color: var(--muted);
  }
  .case-links {
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
  }
  .case-chip {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    min-width: 30px;
    height: 30px;
    padding: 0 8px;
    border: 1px solid var(--line);
    border-radius: 7px;
    background: var(--surface-subtle);
    font-family: var(--char-font);
    font-size: 15px;
    text-decoration: none;
  }
  .case-chip:hover {
    border-color: var(--accent);
    background: var(--accent-light);
    color: var(--accent);
  }
  .case-status {
    font-size: 13px;
    margin-bottom: 6px;
  }

  .hierarchy-links {
    list-style: none;
    padding: 0;
    margin: 14px 0 0;
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
  }
  .hierarchy-links a {
    display: inline-flex;
    align-items: center;
    padding: 7px 13px;
    border: 1px solid var(--line);
    background: var(--surface);
    border-radius: 8px;
    text-decoration: none;
    font-weight: 500;
    font-size: 13px;
  }
  .hierarchy-links a:hover {
    border-color: var(--line-hover);
  }
</style>
