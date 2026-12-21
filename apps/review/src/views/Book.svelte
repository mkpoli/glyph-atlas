<script>
  import { untrack } from 'svelte'
  import CopyValue from '../components/CopyValue.svelte'
  import FeedbackButton from '../components/FeedbackButton.svelte'
  import DateMark from '../components/DateMark.svelte'
  import Glyph from '../components/Glyph.svelte'
  import ProductionBadge from '../components/ProductionBadge.svelte'
  import SourceCredit from '../components/SourceCredit.svelte'
  import { number } from '../lib/client.js'
  import { bookRecord, bookCrops, bookExportUrl, bookExportable } from '../lib/pages.js'
  import { downloadBookImagesZip } from '../lib/bookZip.js'
  import { t, localize } from '../lib/i18n.svelte.js'
  import { useInspector } from '../lib/inspector.svelte.js'
  import { showsCropContext } from '../lib/cropContextHover.svelte.js'
  // One book and its pages (or its crops directly when the book has standalone crops and no pages).
  let { bookId = '', initial = null } = $props()
  const inspector = useInspector()
  let book = $state(untrack(() => initial?.id === bookId ? initial : null)), error = $state(''), closed = false
  let crops = $state([]), cropsCursor = $state(null), cropsLoading = $state(false), cropsError = $state('')
  let generation = 0, cropsGeneration = 0
  let zipState = $state(null), zipError = $state(''), zipController = null

  async function startZip() {
    if (!book || zipController) return
    zipError = ''
    zipController = new AbortController()
    zipState = { done: 0, total: 0, phase: 'downloading' }
    try {
      const result = await downloadBookImagesZip(book.id, {
        signal: zipController.signal,
        onProgress: progress => { if (!closed) zipState = progress },
      })
      if (!closed && result.skipped > 0) {
        zipError = `${number(result.skipped)} / ${number(result.total)} skipped`
      }
    } catch (failure) {
      if (failure?.name !== 'AbortError' && !closed) zipError = failure.message || 'ZIP failed'
    } finally {
      zipController = null
      if (!closed) zipState = null
    }
  }

  function cancelZip() {
    zipController?.abort()
  }

  async function loadCrops(id, cursor = null) {
    const current = cursor ? cropsGeneration : ++cropsGeneration
    cropsLoading = true
    cropsError = ''
    try {
      const result = await bookCrops(id, { cursor })
      if (closed || current !== cropsGeneration) return
      const incoming = (result?.items ?? []).filter(item => item.origin !== 'corpus' || item.proxyable !== false)
      crops = cursor ? [...crops, ...incoming] : incoming
      cropsCursor = result?.next ?? null
    } catch (failure) {
      if (!closed && current === cropsGeneration) cropsError = failure.message
    } finally {
      if (!closed && current === cropsGeneration) cropsLoading = false
    }
  }

  async function load(id = bookId) {
    const current = ++generation
    error = ''
    try { const result = await bookRecord(id); if (!closed && current === generation) book = result }
    catch (failure) { if (!closed && current === generation) error = failure.message }
  }

  $effect(() => {
    const id = bookId
    closed = false
    zipError = ''
    crops = []
    cropsCursor = null
    cropsError = ''
    cropsGeneration++
    if (id && initial?.id === id) { generation++; book = initial; error = '' }
    else if (id) { book = null; load(id) }
    return () => { closed = true; zipController?.abort() }
  })

  const hasPlacedPages = $derived(Boolean(book?.pages?.some(p => p.units > 0)))
  const showCrops = $derived(Boolean(book && book.box_count > 0 && !hasPlacedPages))

  $effect(() => {
    const current = book
    if (current && current.box_count > 0 && !current.pages.some(p => p.units > 0)) {
      untrack(() => loadCrops(current.id))
    }
  })
</script>

<section class="explore book">
  <a class="quiet-link" href={localize('/books')}>← {t('books.back')}</a>
  {#if error}<div class="error-message" role="alert">{error}<button onclick={() => load()}>{t('common.retry')}</button></div>{/if}
  {#if book}
    <header class="book-head">
      <h1 lang="ja">{book.title || book.id}</h1>
      <p class="book-facts">
        {#if book.shelfmark}<span>{book.shelfmark}</span>{/if}
        {#if book.production}<ProductionBadge item={book} />{/if}
        {#if Object.keys(book.dating).length}<DateMark item={book} />{/if}
        <span>{#if book.page_count > 0}{t('books.pages', { count: book.page_count })} · {/if}{t('pages.boxes.count', { count: book.box_count })}</span>
        <span class="copyable"><code>{book.id}</code><CopyValue value={book.id} /></span>
      </p>
      {#if bookExportable(book) || book.box_count > 0}
        <div class="book-actions">
          {#if bookExportable(book)}
            <span class="book-export-label">{t('books.export')}</span>
            <a class="export-link" href={bookExportUrl(book.id, 'tsv')} download rel="nofollow" title={t('books.export.tsv')} aria-label={t('books.export.tsv')}>↓ TSV</a>
            <a class="export-link" href={bookExportUrl(book.id, 'json')} download rel="nofollow" title={t('books.export.json')} aria-label={t('books.export.json')}>↓ JSON</a>
            {#if zipState}
              <button type="button" class="export-link busy" onclick={cancelZip} title={t('books.export.cancel')} aria-label={t('books.export.cancel')}>
                {zipState.total ? `${number(zipState.done)} / ${number(zipState.total)}` : '…'} ×
              </button>
            {:else}
              <button type="button" class="export-link" onclick={startZip} title={t('books.export.zip')} aria-label={t('books.export.zip')}>↓ ZIP</button>
            {/if}
          {/if}
          {#if book.box_count > 0}
            <a class="export-link" href={localize('/') + '?' + new URLSearchParams({ work: book.id })}>{t('books.explore')} ↗</a>
            <a class="export-link" href={localize('/books/' + encodeURIComponent(book.id) + '/triage')}>{t('books.triage')} ↗</a>
          {/if}
          <FeedbackButton subject={`Book: ${book.title || book.id} (${book.id})`} kind="data" />
          {#if zipError}<span class="export-error" role="alert">{zipError}</span>{/if}
        </div>
      {/if}
      <SourceCredit item={book} />
    </header>
    {#if hasPlacedPages}
      <h2 class="book-pages-head">{t('books.pages.heading')}</h2>
      <!-- Every tile carries its box count, so the row keeps one rhythm; a page without boxes greys it. -->
      <ol class="book-pages">
        {#each book.pages as page (page.id)}
          <li><a class:shapeless={!page.width || !page.height} href={localize('/pages/' + encodeURIComponent(page.id))}>
            {#if page.thumb_url}<span class="page-photo" style={page.width && page.height ? `aspect-ratio:${page.width}/${page.height}` : ''}>
              <img src={page.thumb_url} alt="" loading="lazy" decoding="async" />
            </span>{/if}
            <span class="page-label"><span>{t('pages.pageNumber', { number: page.seq + 1 })}</span>
              <small class:zero={!page.units}>{page.units ? number(page.units) : 0}</small></span>
          </a></li>
        {/each}
      </ol>
    {:else if showCrops}
      {#if cropsError}<div class="error-message" role="alert">{cropsError}<button onclick={() => loadCrops(book.id, cropsCursor)}>{t('common.retry')}</button></div>{/if}
      {#if crops.length}
        <div class="book-crops">
          {#each crops as item, i (item.id)}
            <button type="button" class="book-crop" use:showsCropContext={{ item }} onclick={() => inspector.inspect(item.id, crops)} aria-label={t('explore.tile.inspect', { label: item.label || item.id })}>
              <Glyph {item} class="book-crop-image" eager={i < 24} />
              <span class="book-crop-label" lang="ja">{item.label || '·'}</span>
            </button>
          {/each}
        </div>
        {#if cropsCursor}
          <div class="book-crops-more">
            <button type="button" class="export-link" disabled={cropsLoading} onclick={() => loadCrops(book.id, cropsCursor)}>
              {cropsLoading ? t('quiz.loadMore.loading') : t('favourites.more')}
            </button>
          </div>
        {/if}
      {:else if cropsLoading}
        <p class="find-count" role="status">{t('books.loading')}</p>
      {:else if !cropsError && !book.pages.length}
        <div class="empty"><span class="empty-mark">∅</span><h2>{t('books.pages.empty')}</h2></div>
      {/if}
      {#if book.pages.length}
        <details class="book-pages-details">
          <summary class="book-pages-summary">{t('books.pages.heading')} ({number(book.pages.length)})</summary>
          <ol class="book-pages">
            {#each book.pages as page (page.id)}
              <li><a class:shapeless={!page.width || !page.height} href={localize('/pages/' + encodeURIComponent(page.id))}>
                {#if page.thumb_url}<span class="page-photo" style={page.width && page.height ? `aspect-ratio:${page.width}/${page.height}` : ''}>
                  <img src={page.thumb_url} alt="" loading="lazy" decoding="async" />
                </span>{/if}
                <span class="page-label"><span>{t('pages.pageNumber', { number: page.seq + 1 })}</span>
                  <small class:zero={!page.units}>{page.units ? number(page.units) : 0}</small></span>
              </a></li>
            {/each}
          </ol>
        </details>
      {/if}
    {:else if book.pages.length}
      <h2 class="book-pages-head">{t('books.pages.heading')}</h2>
      <ol class="book-pages">
        {#each book.pages as page (page.id)}
          <li><a class:shapeless={!page.width || !page.height} href={localize('/pages/' + encodeURIComponent(page.id))}>
            {#if page.thumb_url}<span class="page-photo" style={page.width && page.height ? `aspect-ratio:${page.width}/${page.height}` : ''}>
              <img src={page.thumb_url} alt="" loading="lazy" decoding="async" />
            </span>{/if}
            <span class="page-label"><span>{t('pages.pageNumber', { number: page.seq + 1 })}</span>
              <small class:zero={!page.units}>{page.units ? number(page.units) : 0}</small></span>
          </a></li>
        {/each}
      </ol>
    {:else}
      <div class="empty"><span class="empty-mark">∅</span><h2>{t('books.pages.empty')}</h2></div>
    {/if}
  {:else if !error}<p class="find-count" role="status">{t('books.loading')}</p>{/if}
</section>

<style>
  .book{padding-bottom:48px}
  .book-head{display:grid;gap:6px;margin:14px 0 20px}
  .book-head h1{font-size:26px;font-weight:500;letter-spacing:-.4px;margin:0}
  .book-facts{display:flex;flex-wrap:wrap;gap:12px;align-items:baseline;margin:0;font-size:12px;color:var(--muted)}
  .book-facts .copyable{display:inline-flex;align-items:center;gap:4px;color:var(--faint)}
  .book-facts code{font-size:11px}
  .book-actions{display:flex;flex-wrap:wrap;align-items:center;gap:6px;margin-top:4px}
  .book-export-label{font-size:11px;color:var(--muted);margin-right:2px}
  .export-link{display:inline-flex;align-items:center;gap:4px;padding:3px 9px;border:1px solid var(--line);border-radius:5px;background:var(--surface);color:var(--ink-soft);font-size:11px;font-weight:500;text-decoration:none;white-space:nowrap;cursor:pointer;font-variant-numeric:tabular-nums}
  .export-link:hover,.export-link.busy{border-color:var(--accent);background:var(--accent-light);color:var(--accent)}
  .export-error{font-size:11px;color:var(--danger,#b42318)}
  .book-pages-head{font-size:13px;font-weight:500;margin:0 0 8px}
  .book-pages{list-style:none;margin:0;padding:0;display:grid;grid-template-columns:repeat(auto-fill,minmax(124px,1fr));gap:12px}
  /* A page is shown by its photo, in the shape the page has, with its number and its box count below;
     a record without a size gives the photo the shape of most pages (3:4). */
  .book-pages a{display:grid;gap:6px;border:1px solid var(--line);border-radius:6px;padding:6px 6px 8px;font-size:12px;background:var(--surface)}
  .page-photo{display:block;aspect-ratio:3/4;border-radius:3px;background:var(--surface-sunken);overflow:hidden}
  .shapeless .page-photo{aspect-ratio:3/4}
  .page-photo img{width:100%;height:100%;object-fit:cover;object-position:top center}
  .page-label{display:flex;align-items:baseline;justify-content:space-between;gap:6px;white-space:nowrap;padding:0 2px}
  .book-pages a:hover{border-color:var(--line-strong)}
  .book-pages small.zero{background:var(--surface-selected);color:var(--muted)}
  .book-pages small{min-width:26px;text-align:center;background:var(--accent-light);color:var(--accent);border-radius:10px;padding:1px 7px;font-size:10px;font-variant-numeric:tabular-nums}
  .book-crops{display:grid;grid-template-columns:repeat(auto-fill,minmax(84px,1fr));gap:8px}
  .book-crop{display:grid;gap:4px;justify-items:center;padding:6px;border:1px solid var(--line);border-radius:6px;background:var(--surface);color:var(--ink);cursor:pointer}
  .book-crop:hover{border-color:var(--line-strong)}
  .book-crop :global(.book-crop-image){width:100%;aspect-ratio:1/1;border-radius:3px;overflow:hidden}
  .book-crop :global(.book-crop-image img){width:100%;height:100%;object-fit:contain}
  .book-crop-label{font-size:13px;line-height:1.2;color:var(--ink-soft)}
  .book-crops-more{display:flex;justify-content:center;margin-top:16px}
  .book-pages-details{margin-top:24px;border-top:1px solid var(--line);padding-top:14px}
  .book-pages-summary{cursor:pointer;font-size:13px;font-weight:500;color:var(--ink-soft);margin-bottom:10px}
</style>
