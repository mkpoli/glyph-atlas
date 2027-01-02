<script>
  import { onMount } from 'svelte'
  import { page } from '$app/state'
  import Seo from '$components/Seo.svelte'
  import { t, formatNumber, localize } from '$lib/i18n.svelte.js'

  let index = $state(null)
  let loading = $state(true)
  let failed = $state(false)
  let copied = $state(null)

  const entries = $derived(
    index?.datasets
      ? Object.values(index.datasets).sort((a, b) => (b.counts?.crops ?? 0) - (a.counts?.crops ?? 0))
      : [],
  )

  const formatBytes = bytes => {
    if (!Number.isFinite(bytes) || bytes <= 0) return '0 B'
    const units = ['B', 'KiB', 'MiB', 'GiB']
    let n = bytes
    let i = 0
    while (n >= 1024 && i < units.length - 1) {
      n /= 1024
      i++
    }
    return `${n >= 10 || i === 0 ? n.toFixed(0) : n.toFixed(1)} ${units[i]}`
  }

  // A dataset of one script has the name its search tab has; one the page does not know has its own.
  function titleOf(entry) {
    switch (entry.script) {
      case 'atlas': return t('datasets.fullIndex')
      case 'kana': return t('explore.filter.kana')
      case 'kanji': return t('explore.filter.kanji')
      case 'seal': return t('explore.filter.seal')
      case 'tangut': return t('explore.filter.tangut')
      case 'hangul': return t('explore.filter.hangul')
      case 'gugyeol': return t('explore.filter.gugyeol')
      default: return entry.title
    }
  }

  const REPO = 'https://github.com/mkpoli/glyph-atlas'
  const fileUrl = (entry, name) => `/atlas/datasets/${entry.script}/${entry.latest}/${name}`
  const hfSnippet = entry =>
    `from datasets import load_dataset\nds = load_dataset("${entry.huggingface_repo}", split="train")`
  const curlSnippet = (entry, archive) => {
    const origin = typeof location !== 'undefined' ? location.origin : 'https://glyphatlas.org'
    return `curl -LO ${origin}${fileUrl(entry, archive.name)}\ntar -xzf ${archive.name}`
  }
  const apiCurlSnippet = $derived(
    `curl -s ${typeof location !== 'undefined' ? location.origin : 'https://glyphatlas.org'}/api/v1/characters/U+6F22`,
  )

  async function copyText(id, text) {
    try {
      await navigator.clipboard.writeText(text)
      copied = id
      setTimeout(() => { if (copied === id) copied = null }, 1800)
    } catch { /* ignore clipboard refusal */ }
  }

  onMount(() => {
    const controller = new AbortController()
    fetch('/atlas/datasets/index.json', {
      signal: AbortSignal.any([controller.signal, AbortSignal.timeout(10000)]),
      headers: { accept: 'application/json' },
    })
      .then(res => {
        if (!res.ok) throw new Error(String(res.status))
        return res.json()
      })
      .then(payload => { index = payload })
      .catch(err => { if (err?.name !== 'AbortError') failed = true })
      .finally(() => { loading = false })
    return () => controller.abort()
  })
</script>

<Seo title={t('datasets.title')} data={{
  '@type': 'Dataset',
  name: t('app.name'),
  alternateName: ['Glyph Atlas', '字形大圖譜', '字形大図譜'],
  description: t('meta.description'),
  url: page.url.origin + '/datasets',
  license: 'https://creativecommons.org/licenses/by-sa/4.0/',
  isAccessibleForFree: true,
  creator: { '@type': 'Person', name: 'mkpoli', url: 'https://mkpo.li/' },
  distribution: [{
    '@type': 'DataDownload',
    encodingFormat: 'application/json',
    contentUrl: page.url.origin + '/atlas/datasets/index.json',
  }],
}} />

<article class="datasets">
  <header class="datasets-head">
    <h1>{t('datasets.title')}</h1>
    <p class="datasets-meta">
      <a href="#api">API v1</a>
      · <a href="/atlas/datasets/index.json" target="_blank" rel="noopener">index.json</a>
      · <a href={localize('/hierarchy')}>{t('hierarchy.title')}</a>
      · <a href="https://creativecommons.org/licenses/by-sa/4.0/" target="_blank" rel="license noopener">CC BY-SA 4.0</a>
    </p>
  </header>

  <section id="api" class="dataset-card api-card">
    <div class="card-head">
      <div>
        <h2>{t('datasets.api.title')}</h2>
        <span class="version-tag">v1</span>
      </div>
      <div class="mirror-links">
        <a class="hf-link" href={`${REPO}/blob/main/docs/api.md`} target="_blank" rel="noopener">{t('datasets.api.docs')} ↗</a>
        <a class="hf-link" href={`${REPO}/blob/main/docs/openapi.yaml`} target="_blank" rel="noopener">{t('datasets.api.openapi')} ↗</a>
      </div>
    </div>

    <ul class="api-endpoints">
      <li>
        <span class="http-method">GET</span>
        <code>/api/v1/characters/&#123;key&#125;</code>
        <a class="download-link" href="/api/v1/characters/U+6F22" target="_blank" rel="noopener">{t('datasets.api.example')} ↗</a>
      </li>
      <li>
        <span class="http-method">GET</span>
        <code>/api/v1/glyphs/&#123;id&#125;</code>
      </li>
    </ul>

    <div class="snippet">
      <div class="snippet-bar">
        <span>Shell</span>
        <button type="button" onclick={() => copyText('api-curl', apiCurlSnippet)}>
          {copied === 'api-curl' ? t('datasets.copied') : t('datasets.copy')}
        </button>
      </div>
      <pre><code>{apiCurlSnippet}</code></pre>
    </div>
  </section>

  {#if loading}
    <p class="datasets-status">{t('datasets.loading')}</p>
  {:else if failed}
    <p class="datasets-status">{t('datasets.failed')}</p>
  {:else if entries.length === 0}
    <p class="datasets-status">{t('datasets.empty')}</p>
  {:else}
    <div class="dataset-list">
      {#each entries as entry (entry.script)}
        {@const archive = (entry.files ?? []).find(f => f.kind === 'archive')}
        {@const tsv = (entry.files ?? []).find(f => f.kind === 'tsv')}
        {@const parquets = (entry.files ?? []).filter(f => f.kind === 'parquet')}
        <section class="dataset-card">
          <div class="card-head">
            <div>
              <h2>{titleOf(entry)}</h2>
              <span class="version-tag">{entry.latest}</span>
            </div>
            <div class="mirror-links">
              {#if entry.huggingface_repo}
                <a
                  class="hf-link"
                  href={`https://huggingface.co/datasets/${entry.huggingface_repo}`}
                  target="_blank"
                  rel="noopener"
                >{t('datasets.huggingface')}</a>
              {/if}
              {#if entry.kaggle_dataset}
                <a
                  class="hf-link"
                  href={`https://www.kaggle.com/datasets/${entry.kaggle_dataset}`}
                  target="_blank"
                  rel="noopener"
                >{t('datasets.kaggle')}</a>
              {/if}
            </div>
          </div>

          <dl class="stat-row">
            <div><dt>{t('datasets.crops')}</dt><dd>{formatNumber(entry.counts?.crops ?? 0)}</dd></div>
            <div><dt>{t('datasets.characters')}</dt><dd>{formatNumber(entry.counts?.distinct_chars ?? 0)}</dd></div>
            <div><dt>{t('datasets.books')}</dt><dd>{formatNumber(entry.counts?.books ?? 0)}</dd></div>
            <div><dt>{t('datasets.checked')}</dt><dd>{formatNumber(entry.counts?.checked ?? 0)}</dd></div>
          </dl>

          <div class="download-row">
            {#if archive}
              <a class="download-primary" href={fileUrl(entry, archive.name)} download>
                {t('datasets.archive')} ({formatBytes(archive.bytes)})
              </a>
            {/if}
            {#if tsv}
              <a class="download-primary" href={fileUrl(entry, tsv.name)} download>
                TSV.gz ({formatBytes(tsv.bytes)})
              </a>
            {/if}
            {#each parquets as pq, i (pq.name)}
              <a class="download-secondary" href={fileUrl(entry, pq.name)} download>
                {parquets.length > 1 ? `${t('datasets.parquet')} #${i + 1}` : t('datasets.parquet')} ({formatBytes(pq.bytes)})
              </a>
            {/each}
            <a class="download-link" href={fileUrl(entry, 'manifest.json')} target="_blank" rel="noopener">manifest.json</a>
            {#if (entry.files ?? []).some(f => f.name === 'ATTRIBUTION.md')}
              <a class="download-link" href={fileUrl(entry, 'ATTRIBUTION.md')} target="_blank" rel="noopener">ATTRIBUTION.md</a>
            {:else if (entry.files ?? []).some(f => f.name === 'README.md')}
              <a class="download-link" href={fileUrl(entry, 'README.md')} target="_blank" rel="noopener">README.md</a>
            {/if}
          </div>

          <div class="snippets">
            {#if entry.huggingface_repo}
              {@const id = `hf-${entry.script}`}
              <div class="snippet">
                <div class="snippet-bar">
                  <span>Python</span>
                  <button type="button" onclick={() => copyText(id, hfSnippet(entry))}>
                    {copied === id ? t('datasets.copied') : t('datasets.copy')}
                  </button>
                </div>
                <pre><code>{hfSnippet(entry)}</code></pre>
              </div>
            {/if}
            {#if archive}
              {@const id = `curl-${entry.script}`}
              <div class="snippet">
                <div class="snippet-bar">
                  <span>Shell</span>
                  <button type="button" onclick={() => copyText(id, curlSnippet(entry, archive))}>
                    {copied === id ? t('datasets.copied') : t('datasets.copy')}
                  </button>
                </div>
                <pre><code>{curlSnippet(entry, archive)}</code></pre>
              </div>
            {/if}
          </div>

          {#if entry.books?.length}
            <details class="books-details">
              <summary>{t('datasets.sources')} ({formatNumber(entry.books.length)})</summary>
              <table class="books-table">
                <thead>
                  <tr>
                    <th>{t('datasets.book')}</th>
                    <th class="num">{t('datasets.crops')}</th>
                    <th class="num">{t('datasets.characters')}</th>
                    <th>{t('datasets.licence')}</th>
                  </tr>
                </thead>
                <tbody>
                  {#each entry.books as b (b.id)}
                    <tr>
                      <td>{b.title || b.id} <span class="book-id">{b.id}</span></td>
                      <td class="num">{formatNumber(b.crops)}</td>
                      <td class="num">{formatNumber(b.distinct_chars)}</td>
                      <td><code>{b.licence}</code></td>
                    </tr>
                  {/each}
                </tbody>
              </table>
            </details>
          {/if}
        </section>
      {/each}
    </div>
  {/if}
</article>

<style>
  .datasets { max-width: 860px; margin: auto; padding: 40px 20px 64px; font-size: 14px; }
  .datasets-head { display: flex; flex-wrap: wrap; align-items: baseline; justify-content: space-between; gap: 12px; margin-bottom: 24px; }
  .datasets-head h1 { font-size: 30px; font-weight: 500; letter-spacing: -.6px; }
  .datasets-meta { font-size: 12px; color: var(--muted); }
  .datasets-meta a { text-decoration: underline; text-underline-offset: 2px; }
  .datasets-status { color: var(--muted); padding: 28px 0; }
  .dataset-list { display: grid; gap: 20px; }
  .dataset-card { border: 1px solid var(--line); border-radius: 10px; background: var(--surface); padding: 22px 24px; display: grid; gap: 18px; }
  .api-card { margin-bottom: 20px; }
  .api-endpoints { list-style: none; margin: 0; padding: 12px 0; border-top: 1px solid var(--line); border-bottom: 1px solid var(--line); display: grid; gap: 8px; }
  .api-endpoints li { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; font-size: 13px; }
  .api-endpoints code { font-family: ui-monospace, SFMono-Regular, Consolas, monospace; font-size: 12px; }
  .http-method { font-family: ui-monospace, SFMono-Regular, Consolas, monospace; font-size: 11px; font-weight: 600; padding: 1px 6px; border: 1px solid var(--line); border-radius: 4px; background: var(--surface-subtle); color: var(--muted); }
  .card-head { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 12px; }
  .card-head > div { display: flex; align-items: baseline; gap: 10px; }
  .card-head h2 { font-size: 20px; font-weight: 600; }
  .version-tag { font-family: ui-monospace, SFMono-Regular, Consolas, monospace; font-size: 11px; color: var(--muted); padding: 2px 7px; border: 1px solid var(--line); border-radius: 4px; }
  .mirror-links { display: flex; flex-wrap: wrap; gap: 8px; }
  .hf-link { font-size: 12px; padding: 6px 11px; border: 1px solid var(--line); border-radius: 6px; background: var(--surface-subtle); }
  .hf-link:hover { border-color: var(--line-strong); }
  .stat-row { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px; margin: 0; padding: 12px 0; border-top: 1px solid var(--line); border-bottom: 1px solid var(--line); }
  .stat-row dt { font-size: 11px; color: var(--muted); }
  .stat-row dd { margin: 4px 0 0; font-size: 18px; font-weight: 600; font-variant-numeric: tabular-nums; }
  .download-row { display: flex; flex-wrap: wrap; align-items: center; gap: 10px; }
  .download-primary { padding: 9px 14px; border-radius: 6px; background: var(--accent-solid); color: var(--on-color); font-size: 12px; font-weight: 500; }
  .download-primary:hover { background: var(--accent-solid-hover); }
  .download-secondary { padding: 8px 13px; border-radius: 6px; border: 1px solid var(--line); background: var(--surface-subtle); font-size: 12px; }
  .download-secondary:hover { border-color: var(--line-strong); }
  .download-link { font-size: 12px; color: var(--muted); text-decoration: underline; text-underline-offset: 2px; }
  .download-link:hover { color: var(--ink); }
  .snippets { display: grid; gap: 10px; }
  .snippet { border: 1px solid var(--line); border-radius: 7px; overflow: hidden; background: var(--surface-subtle); }
  .snippet-bar { display: flex; align-items: center; justify-content: space-between; padding: 6px 12px; border-bottom: 1px solid var(--line); font-size: 11px; color: var(--muted); }
  .snippet-bar button { padding: 3px 8px; font-size: 11px; border-radius: 4px; }
  .snippet pre { margin: 0; padding: 10px 12px; overflow-x: auto; font-size: 12px; line-height: 1.5; font-family: ui-monospace, SFMono-Regular, Consolas, monospace; }
  .books-details summary { font-size: 12px; color: var(--muted); }
  .books-table { width: 100%; border-collapse: collapse; margin-top: 10px; font-size: 12px; }
  .books-table th, .books-table td { text-align: left; padding: 7px 8px; border-bottom: 1px solid var(--line); }
  .books-table th { font-weight: 500; color: var(--muted); }
  .books-table .num { text-align: right; font-variant-numeric: tabular-nums; }
  .book-id { font-family: ui-monospace, SFMono-Regular, Consolas, monospace; font-size: 11px; color: var(--muted); margin-left: 6px; }
  @media (max-width: 640px) {
    .stat-row { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  }
</style>
