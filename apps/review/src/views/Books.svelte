<script>
  import { onMount, untrack } from 'svelte'
  import { page } from '$app/state'
  import BookFilterBar from '../components/BookFilterBar.svelte'
  import ViewSwitch from '../components/ViewSwitch.svelte'
  import DateMark from '../components/DateMark.svelte'
  import ProductionBadge from '../components/ProductionBadge.svelte'
  import SourceCredit from '../components/SourceCredit.svelte'
  import { number } from '../lib/client.js'
  import { bookList, bookExportUrl, bookExportable } from '../lib/pages.js'
  import { downloadBookImagesZip } from '../lib/bookZip.js'
  import {
    BOOK_PRODUCTIONS,
    BOOK_STYLES,
    KNOWN_BOOK_TAGS,
    bookCentury,
    bookHasPages,
    bookProduction,
    bookStyles,
    bookTags,
    countBookFacets,
    filterBookItems,
    parsePeriodParam,
    parseProductionParam,
    parseStyleParam,
    parseTagParam,
    serializeBookParams,
    sortBookTags,
    sortPeriodKeys,
  } from '../lib/bookFilters.js'
  import { groupGenreHierarchy, roadmapWorkAnchor } from '../lib/bookHierarchy.js'
  import { t, locale, localize, delocalize } from '../lib/i18n.svelte.js'
  import { rememberLastBrowse } from '../lib/cropReturn.js'
  import { rewriteAddress } from '../lib/listAddress.js'
  const genreLabel = key => key === 'other' ? t('books.genre.other') : t(`roadmap.stage.${key}`)
  const tagLabel = id => KNOWN_BOOK_TAGS.has(id) ? t(`books.tag.${id}`) : id
  const itemHref = item => item.has_pages === false
    ? localize('/') + '?' + new URLSearchParams({ work: item.id })
    : localize('/books/' + encodeURIComponent(item.id))
  const roadmapStageHref = key => localize('/roadmap') + '#stage-' + encodeURIComponent(key)
  const roadmapWorkHref = title => localize('/roadmap') + '#' + encodeURIComponent(roadmapWorkAnchor(title))
  // The books of the dataset, found by what a reader knows of one: a word of its title, holder,
  // corpus, shelfmark, genre or date. Choosing a book opens its pages.
  let { initialQuery = '', initial = null } = $props()
  const CATALOGUE_LIMIT = 5000
  const CORPUS_BATCH = 50
  const ORDERS = ['count', 'title']

  const first = untrack(() => initial)
  let find = $state(untrack(() => initialQuery)), books = $state(first?.books ?? []), total = $state(first?.total ?? 0), loading = $state(!first), error = $state('')
  let activeGenre = $state(''), order = $state('count'), reversed = $state(false)
  let activeStyles = $state([]), activeProductions = $state([]), activePeriods = $state([]), activeTags = $state([]), pagesOnly = $state(false)
  let collapsedGenres = $state(new Set()), openBooks = $state(new Set()), toggledCorpora = $state(new Map()), corpusLimits = $state({})
  const toggleBook = (key, isOpen) => {
    if (query || openBooks.has(key) === isOpen) return
    const next = new Set(openBooks)
    if (isOpen) next.add(key); else next.delete(key)
    openBooks = next
  }
  const corpusOpen = (corpus, solo) => Boolean(query)
    || (hasAdvancedFilter && matchedBookCount <= CORPUS_BATCH)
    || (toggledCorpora.has(corpus.key) ? toggledCorpora.get(corpus.key) : (solo && corpus.books.length <= CORPUS_BATCH))
  const toggleCorpus = (corpus, solo, isOpen) => {
    if (query || (hasAdvancedFilter && matchedBookCount <= CORPUS_BATCH) || corpusOpen(corpus, solo) === isOpen) return
    const next = new Map(toggledCorpora)
    next.set(corpus.key, isOpen)
    toggledCorpora = next
  }
  let answered = 0, closed = false, timer
  let atlasExport = $state(null)

  const formatSize = bytes => {
    if (!Number.isFinite(bytes) || bytes <= 0) return ''
    const mib = bytes / (1024 * 1024)
    return mib >= 10 ? `${mib.toFixed(0)} MiB` : `${mib.toFixed(1)} MiB`
  }
  const atlasFile = kind => atlasExport?.files?.find(f => f.kind === kind) ?? null
  const atlasHref = file => `/atlas/datasets/atlas/${encodeURIComponent(atlasExport.latest)}/${encodeURIComponent(file.name)}`
  let activeZip = $state(null), zipController = null

  async function toggleZip(bookId) {
    if (activeZip?.id === bookId && !activeZip.error) {
      zipController?.abort()
      return
    }
    zipController?.abort()
    const controller = new AbortController()
    zipController = controller
    activeZip = { id: bookId, done: 0, total: 0, error: '' }
    try {
      const result = await downloadBookImagesZip(bookId, {
        signal: controller.signal,
        onProgress: p => {
          if (!closed && zipController === controller) activeZip = { id: bookId, done: p.done, total: p.total, error: '' }
        },
      })
      if (!closed && zipController === controller) {
        activeZip = result.skipped > 0
          ? { id: bookId, done: result.downloaded, total: result.total, error: `${number(result.skipped)} / ${number(result.total)} skipped` }
          : null
      }
    } catch (failure) {
      if (zipController === controller) {
        if (failure?.name === 'AbortError' || closed) activeZip = null
        else activeZip = { id: bookId, done: 0, total: 0, error: failure.message || 'ZIP failed' }
      }
    } finally {
      if (zipController === controller) zipController = null
    }
  }

  const titles = $derived(new Intl.Collator(locale(), { numeric: true }))
  const query = $derived(find.trim())
  const hasAdvancedFilter = $derived(activeStyles.length > 0 || activeProductions.length > 0 || activePeriods.length > 0 || activeTags.length > 0 || pagesOnly)
  const hasAnyFilter = $derived(Boolean(query) || hasAdvancedFilter)
  const filteredBooks = $derived(filterBookItems(books, {
    query,
    styles: activeStyles,
    productions: activeProductions,
    periods: activePeriods,
    tags: activeTags,
    pagesOnly,
  }))
  const sortBooks = $derived((a, b) => (reversed ? -1 : 1) * (order === 'title' ? titles.compare(a.title, b.title) : b.boxCount - a.boxCount)
    || titles.compare(a.title, b.title) || a.key.localeCompare(b.key))
  const allGenres = $derived(groupGenreHierarchy(filteredBooks, { countOf: b => b.box_count ?? 0, sortBooks }))
  const catalogueGenreKeys = $derived(new Set(groupGenreHierarchy(books, { countOf: b => b.box_count ?? 0 }).map(g => g.key)))
  const effectiveGenre = $derived(activeGenre && catalogueGenreKeys.has(activeGenre) ? activeGenre : '')
  const genreChips = $derived(effectiveGenre && !allGenres.some(g => g.key === effectiveGenre)
    ? [...allGenres, { key: effectiveGenre, bookCount: 0 }]
    : allGenres)
  const genres = $derived(effectiveGenre ? allGenres.filter(g => g.key === effectiveGenre) : allGenres)
  const matchedBookCount = $derived(genres.reduce((sum, g) => sum + g.bookCount, 0))
  const allGenresBookCount = $derived(allGenres.reduce((sum, g) => sum + g.bookCount, 0))

  const catalogueMeta = $derived.by(() => {
    const styles = new Set()
    const productions = new Set()
    const periods = new Set()
    const tags = new Set()
    let withPages = false, withoutPages = false
    for (const item of books) {
      const own = bookStyles(item)
      if (own.length) for (const s of own) styles.add(s)
      else styles.add('unassessed')
      productions.add(bookProduction(item))
      periods.add(bookCentury(item))
      for (const tag of bookTags(item)) tags.add(tag)
      if (bookHasPages(item)) withPages = true
      else withoutPages = true
    }
    return { styles, productions, periods, tags, hasPageToggle: withPages && withoutPages }
  })
  const availableStyles = $derived.by(() => {
    const list = BOOK_STYLES.filter(s => catalogueMeta.styles.has(s) || activeStyles.includes(s))
    return list.length > 1 || activeStyles.length > 0 ? list : []
  })
  const availableProductions = $derived(BOOK_PRODUCTIONS.filter(p => catalogueMeta.productions.has(p) || activeProductions.includes(p)))
  const availablePeriods = $derived(sortPeriodKeys(new Set([...catalogueMeta.periods, ...activePeriods])))
  const availableTags = $derived(sortBookTags(new Set([...catalogueMeta.tags, ...activeTags])))
  const facets = $derived(countBookFacets(books, {
    query,
    genre: effectiveGenre,
    styles: activeStyles,
    productions: activeProductions,
    periods: activePeriods,
    tags: activeTags,
    pagesOnly,
  }))

  const groupTags = group => {
    const tags = new Set()
    for (const ver of group.versions) {
      for (const vol of ver.volumes) {
        for (const tag of bookTags(vol.item)) tags.add(tag)
      }
    }
    return sortBookTags(tags)
  }

  function toggleGenre(key, isOpen) {
    if (query) return
    const next = new Set(collapsedGenres)
    if (isOpen) next.delete(key)
    else next.add(key)
    collapsedGenres = next
  }

  function sortBy(by) {
    reversed = by === order ? !reversed : false
    order = by
  }

  const corpusShown = key => corpusLimits[key] ?? CORPUS_BATCH
  function showMoreCorpus(key) {
    corpusLimits = { ...corpusLimits, [key]: corpusShown(key) + CORPUS_BATCH }
  }

  const firstCover = book => {
    for (const ver of book.versions) {
      for (const vol of ver.volumes) {
        if (vol.item.cover_url) return vol.item.cover_url
      }
    }
    return ''
  }
  // The query, genre and advanced filters the address holds.
  const asked = $derived(page.url.searchParams.get('q')?.trim() ?? '')
  const askedGenre = $derived(page.url.searchParams.get('genre')?.trim() ?? '')
  const askedStyle = $derived(page.url.searchParams.get('style') ?? '')
  const askedProduction = $derived(page.url.searchParams.get('production') ?? '')
  const askedPeriod = $derived(page.url.searchParams.get('period') ?? '')
  const askedTag = $derived(page.url.searchParams.get('tag') ?? '')
  const askedPages = $derived(page.url.searchParams.get('pages') === '1')
  let seen = null, seenGenre = null, seenStyle = null, seenProduction = null, seenPeriod = null, seenTag = null, seenPages = null
  $effect(() => {
    const wanted = asked
    if (seen !== null && wanted !== seen && wanted !== find.trim()) find = wanted
    seen = wanted
  })
  $effect(() => {
    const wantedGenre = askedGenre
    if (wantedGenre !== seenGenre) activeGenre = wantedGenre
    seenGenre = wantedGenre
  })
  $effect(() => {
    if (askedStyle !== seenStyle) activeStyles = parseStyleParam(askedStyle)
    seenStyle = askedStyle
  })
  $effect(() => {
    if (askedProduction !== seenProduction) activeProductions = parseProductionParam(askedProduction)
    seenProduction = askedProduction
  })
  $effect(() => {
    if (askedPeriod !== seenPeriod) activePeriods = parsePeriodParam(askedPeriod)
    seenPeriod = askedPeriod
  })
  $effect(() => {
    if (askedTag !== seenTag) activeTags = parseTagParam(askedTag)
    seenTag = askedTag
  })
  $effect(() => {
    if (askedPages !== seenPages) pagesOnly = askedPages
    seenPages = askedPages
  })

  const address = (overrides = {}) => {
    const params = serializeBookParams({
      q: overrides.q !== undefined ? overrides.q : find.trim(),
      genre: overrides.genre !== undefined ? overrides.genre : activeGenre,
      styles: overrides.styles !== undefined ? overrides.styles : activeStyles,
      productions: overrides.productions !== undefined ? overrides.productions : activeProductions,
      periods: overrides.periods !== undefined ? overrides.periods : activePeriods,
      tags: overrides.tags !== undefined ? overrides.tags : activeTags,
      pagesOnly: overrides.pagesOnly !== undefined ? overrides.pagesOnly : pagesOnly,
    })
    const qs = params.toString()
    return localize('/books') + (qs ? '?' + qs : '')
  }

  function syncAddress(overrides = {}) {
    const target = address(overrides)
    rewriteAddress(target)
    rememberLastBrowse(target, p => delocalize(p).path)
  }

  function setStyles(next) {
    activeStyles = next
    syncAddress({ styles: next })
  }
  function setProductions(next) {
    activeProductions = next
    syncAddress({ productions: next })
  }
  function setPeriods(next) {
    activePeriods = next
    syncAddress({ periods: next })
  }
  function setTags(next) {
    activeTags = sortBookTags(next)
    syncAddress({ tags: activeTags })
  }
  function toggleTag(tag, event) {
    event?.preventDefault?.()
    event?.stopPropagation?.()
    const next = activeTags.includes(tag) ? activeTags.filter(v => v !== tag) : [...activeTags, tag]
    setTags(next)
  }
  function setPagesOnly(next) {
    pagesOnly = next
    syncAddress({ pagesOnly: next })
  }
  function resetFilters() {
    activeStyles = []
    activeProductions = []
    activePeriods = []
    activeTags = []
    pagesOnly = false
    syncAddress({ styles: [], productions: [], periods: [], tags: [], pagesOnly: false })
  }

  async function load({ append = false } = {}) {
    const current = ++answered
    loading = true
    error = ''
    try {
      const result = await bookList('', append ? books.length : 0, CATALOGUE_LIMIT)
      if (closed || current !== answered) return
      books = append ? [...books, ...result.books] : result.books
      total = result.total
    } catch (failure) { if (!closed && current === answered) error = failure.message }
    finally { if (!closed && current === answered) loading = false }
  }

  function onSearchInput() {
    clearTimeout(timer)
    timer = setTimeout(() => {
      syncAddress({ q: find.trim() })
    }, 250)
  }

  onMount(() => {
    seen = asked
    if (!first) load()
    const controller = new AbortController()
    fetch('/atlas/datasets/index.json', { signal: controller.signal, headers: { accept: 'application/json' } })
      .then(r => r.ok ? r.json() : null)
      .then(data => { if (!closed && data?.datasets?.atlas?.latest) atlasExport = data.datasets.atlas })
      .catch(() => {})
    return () => { closed = true; clearTimeout(timer); controller.abort(); zipController?.abort() }
  })
</script>

<section class="explore books">
  <header class="books-head">
    <div class="books-title-row">
      <div class="books-title-lead">
        <h1>{t('books.heading')}</h1>
        <ViewSwitch active="books" label={t('nav.books')} items={[{ id: 'books', path: '/books', label: t('nav.books') }, { id: 'roadmap', path: '/roadmap', label: t('roadmap.title') }]} />
      </div>
      <div class="books-title-links">
        {#if atlasExport}
          {@const tsv = atlasFile('tsv')}
          {@const pq = atlasFile('parquet')}
          {#if tsv || pq}
            <span class="atlas-export-group">
              <span class="atlas-export-label">{t('books.export.all')}</span>
              {#if tsv}
                <a class="export-pill" href={atlasHref(tsv)} download rel="nofollow" title={`${t('books.export.all')} · ${atlasExport.latest} (${formatSize(tsv.bytes)})`}>TSV.gz</a>
              {/if}
              {#if pq}
                <a class="export-pill" href={atlasHref(pq)} download rel="nofollow" title={`${t('books.export.all')} · ${atlasExport.latest} (${formatSize(pq.bytes)})`}>Parquet</a>
              {/if}
            </span>
          {/if}
        {/if}
        <a class="books-roadmap-link" href={localize('/stemma')}>{t('stemma.title')} →</a>
        <a class="books-roadmap-link" href={localize('/roadmap')}>{t('roadmap.title')} →</a>
      </div>
    </div>
    <input class="books-find" type="search" bind:value={find} oninput={onSearchInput} placeholder={t('books.find')}
           aria-label={t('books.findAria')} autocomplete="off" />
    {#if !loading && !error && books.length}
      <div class="books-controls">
        {#if genreChips.length > 1 || effectiveGenre}
          <div class="genre-chips" role="group" aria-label={t('books.heading')}>
            <button class="genre-chip" aria-pressed={!effectiveGenre} onclick={() => { activeGenre = ''; syncAddress({ genre: '' }) }}>
              {t('explore.works.all')}<span>{allGenresBookCount}</span>
            </button>
            {#each genreChips as g (g.key)}
              <button class="genre-chip" aria-pressed={effectiveGenre === g.key} onclick={() => { const next = effectiveGenre === g.key ? '' : g.key; activeGenre = next; syncAddress({ genre: next }) }}>
                {genreLabel(g.key)}<span>{g.bookCount}</span>
              </button>
            {/each}
          </div>
        {/if}
        <div class="books-toolbar-end">
          <p class="find-count" role="status">{t('books.found', { count: matchedBookCount })}</p>
          <div class="books-order" role="group" aria-label={t('explore.works.order')}>
            {#each ORDERS as by (by)}
              <button aria-pressed={order === by} onclick={() => sortBy(by)}>
                {t(`explore.works.order.${by}`)}{#if order === by}<span>{(by === 'title') === reversed ? '↓' : '↑'}</span>{/if}
              </button>
            {/each}
          </div>
        </div>
      </div>
      <BookFilterBar
        {availableStyles}
        {availableProductions}
        {availablePeriods}
        {availableTags}
        hasPageToggle={catalogueMeta.hasPageToggle}
        styleCounts={facets.styleCounts}
        productionCounts={facets.productionCounts}
        periodCounts={facets.periodCounts}
        tagCounts={facets.tagCounts}
        styles={activeStyles}
        productions={activeProductions}
        periods={activePeriods}
        tags={activeTags}
        {pagesOnly}
        hasActive={hasAdvancedFilter}
        onstyles={setStyles}
        onproductions={setProductions}
        onperiods={setPeriods}
        ontags={setTags}
        onpages={setPagesOnly}
        onreset={resetFilters}
      />
    {/if}
  </header>
  {#if error}<div class="error-message" role="alert">{error}<button onclick={() => load()}>{t('common.retry')}</button></div>{/if}
  {#if loading && !books.length}<p class="find-count" role="status">{t('books.loading')}</p>
  {:else if !genres.length && !error && (hasAnyFilter || Boolean(effectiveGenre))}
    <div class="empty">
      <span class="empty-mark">∅</span>
      <h2>{query && !hasAdvancedFilter && !effectiveGenre ? t('books.none', { query }) : t('books.filter.none')}</h2>
      {#if hasAdvancedFilter}<button type="button" class="empty-reset" onclick={resetFilters}>{t('common.reset')}</button>{/if}
    </div>
  {:else if !books.length && !error}<div class="empty"><span class="empty-mark">∅</span><h2>{t('books.empty')}</h2></div>
  {:else}
    {#snippet volumeCard(vol)}
      {@const item = vol.item}
      {@const itemStyles = bookStyles(item)}
      <li class="book-card volume-card" class:no-cover={!item.cover_url}>
        {#if item.cover_url}<span class="book-cover volume-cover" role="presentation">
          <img src={item.cover_url} alt="" loading="lazy" decoding="async" />
        </span>{/if}
        <div class="book-text">
          <a class="book-title" href={itemHref(item)} title={item.title || item.id} lang="ja">{vol.label}</a>
          <span class="book-meta">{#if item.shelfmark}<span class="book-shelfmark">{item.shelfmark}</span>{/if}{#if itemStyles.length}<span class="style-badge">{itemStyles.map(s => t(`style.kind.${s}`)).join(' · ')}</span>{/if}{#if item.production}<ProductionBadge {item} />{/if}{#if Object.keys(item.dating ?? {}).length}<DateMark {item} />{/if}
            <span class="book-counts">{#if item.page_count > 0}{t('books.pages', { count: item.page_count })}{' · '}{/if}{t('pages.boxes.count', { count: item.box_count })}</span>{#if bookExportable(item)}<span class="book-export"><a class="export-pill" href={bookExportUrl(item.id, 'tsv')} download rel="nofollow" title={t('books.export.tsv')} aria-label={t('books.export.tsv')}>TSV</a><a class="export-pill" href={bookExportUrl(item.id, 'json')} download rel="nofollow" title={t('books.export.json')} aria-label={t('books.export.json')}>JSON</a><button type="button" class="export-pill" class:busy={activeZip?.id === item.id && !activeZip.error} onclick={() => toggleZip(item.id)} title={activeZip?.id === item.id && !activeZip.error ? t('books.export.cancel') : t('books.export.zip')} aria-label={activeZip?.id === item.id && !activeZip.error ? t('books.export.cancel') : t('books.export.zip')}>{activeZip?.id === item.id && !activeZip.error ? (activeZip.total ? `${number(activeZip.done)}/${number(activeZip.total)} ×` : '… ×') : 'ZIP'}</button>{#if activeZip?.id === item.id && activeZip.error}<span class="export-error" role="alert">{activeZip.error}</span>{/if}</span>{/if}</span>
          {#if item.holder || item.licence}<SourceCredit {item} />{/if}
        </div>
      </li>
    {/snippet}

    {#snippet bookItem(group, inCorpus = false)}
      {#if group.standalone}
        {@const book = group.versions[0].volumes[0].item}
        {@const itemStyles = bookStyles(book)}
        {@const itemTags = bookTags(book)}
        <li class="book-card" class:no-cover={!book.cover_url}>
          <!-- The cover is hidden from a screen reader and out of the tab order: the title below opens
               the same book, and the photo says nothing it does not. A book without one takes the row. -->
          {#if book.cover_url}<span class="book-cover" role="presentation">
            <img src={book.cover_url} alt="" loading="lazy" decoding="async" />
          </span>{/if}
          <div class="book-text">
            <a class="book-title" href={itemHref(book)} lang="ja">{book.title || book.id}</a>
            <span class="book-meta">{#if book.shelfmark}<span class="book-shelfmark">{book.shelfmark}</span>{/if}{#if itemStyles.length}<span class="style-badge">{itemStyles.map(s => t(`style.kind.${s}`)).join(' · ')}</span>{/if}{#if book.production}<ProductionBadge item={book} />{/if}{#if Object.keys(book.dating ?? {}).length}<DateMark item={book} />{/if}
              <span class="book-counts">{#if book.page_count > 0}{t('books.pages', { count: book.page_count })}{' · '}{/if}{t('pages.boxes.count', { count: book.box_count })}</span>{#if bookExportable(book)}<span class="book-export"><a class="export-pill" href={bookExportUrl(book.id, 'tsv')} download rel="nofollow" title={t('books.export.tsv')} aria-label={t('books.export.tsv')}>TSV</a><a class="export-pill" href={bookExportUrl(book.id, 'json')} download rel="nofollow" title={t('books.export.json')} aria-label={t('books.export.json')}>JSON</a><button type="button" class="export-pill" class:busy={activeZip?.id === book.id && !activeZip.error} onclick={() => toggleZip(book.id)} title={activeZip?.id === book.id && !activeZip.error ? t('books.export.cancel') : t('books.export.zip')} aria-label={activeZip?.id === book.id && !activeZip.error ? t('books.export.cancel') : t('books.export.zip')}>{activeZip?.id === book.id && !activeZip.error ? (activeZip.total ? `${number(activeZip.done)}/${number(activeZip.total)} ×` : '… ×') : 'ZIP'}</button>{#if activeZip?.id === book.id && activeZip.error}<span class="export-error" role="alert">{activeZip.error}</span>{/if}</span>{/if}{#if group.roadmapTitle && !inCorpus}<a class="roadmap-jump" href={roadmapWorkHref(group.roadmapTitle)}>{t('roadmap.title')} ↗</a>{/if}</span>
            {#if itemTags.length}
              <span class="book-tags" role="group" aria-label={t('books.tags.label')}>
                {#each itemTags as tag (tag)}
                  <button type="button" class="tag-chip" aria-pressed={activeTags.includes(tag)} onclick={e => toggleTag(tag, e)}>{tagLabel(tag)}</button>
                {/each}
              </span>
            {/if}
            {#if book.holder || book.licence}<SourceCredit item={book} />{/if}
          </div>
        </li>
      {:else}
        {@const cover = firstCover(group)}
        {@const bookIsOpen = Boolean(query) || openBooks.has(group.key)}
        {@const gTags = groupTags(group)}
        <li class="book-group-item">
          <details class="book-group" open={bookIsOpen} ontoggle={e => toggleBook(group.key, e.currentTarget.open)}>
            <summary class="book-group-summary">
              <span class="book-group-head">
                <span class="book-group-title" lang="ja">{group.title}</span>
                <span class="book-counts">
                  {#if group.versions.length > 1}{t('books.editions', { count: group.versions.length })}{' · '}{/if}{t('books.volumes', { count: group.volumeCount })}{#if group.pageCount > 0}{' · '}{t('books.pages', { count: group.pageCount })}{/if}{' · '}{t('pages.boxes.count', { count: group.boxCount })}
                </span>
                {#if gTags.length}
                  <span class="book-tags" role="group" aria-label={t('books.tags.label')}>
                    {#each gTags as tag (tag)}
                      <button type="button" class="tag-chip" aria-pressed={activeTags.includes(tag)} onclick={e => toggleTag(tag, e)}>{tagLabel(tag)}</button>
                    {/each}
                  </span>
                {/if}
              </span>
              <span class="genre-summary-end">
                {#if group.filterKey}
                  <a class="roadmap-jump" href={localize('/') + '?' + new URLSearchParams({ work: group.filterKey })} onclick={e => e.stopPropagation()}>{t('nav.explore')} ↗</a>
                {/if}
                {#if group.roadmapTitle && !inCorpus}
                  <a class="roadmap-jump" href={roadmapWorkHref(group.roadmapTitle)} onclick={e => e.stopPropagation()}>{t('roadmap.title')} ↗</a>
                {/if}
              </span>
              {#if cover}<span class="book-cover group-cover" role="presentation">
                <img src={cover} alt="" loading="lazy" decoding="async" />
              </span>{/if}
            </summary>
            {#if bookIsOpen}
            <div class="book-group-body">
              {#each group.versions as ver (ver.key)}
                {#if ver.label}
                  <details class="version-group" open={Boolean(query) || group.versions.length === 1}>
                    <summary class="version-group-summary">
                      <span class="version-group-head">
                        <span class="version-group-title" lang="ja">{ver.label}</span>
                        <span class="book-counts">{t('books.volumes', { count: ver.volumes.length })}{#if ver.pageCount > 0}{' · '}{t('books.pages', { count: ver.pageCount })}{/if}{' · '}{t('pages.boxes.count', { count: ver.boxCount })}</span>
                      </span>
                      {#if ver.filterKey}
                        <a class="roadmap-jump" href={localize('/') + '?' + new URLSearchParams({ work: ver.filterKey })} onclick={e => e.stopPropagation()}>{t('nav.explore')} ↗</a>
                      {/if}
                    </summary>
                    <ul class="volume-list">
                      {#each ver.volumes as vol (vol.id)}
                        {@render volumeCard(vol)}
                      {/each}
                    </ul>
                  </details>
                {:else}
                  <ul class="volume-list volume-list-direct">
                    {#each ver.volumes as vol (vol.id)}
                      {@render volumeCard(vol)}
                    {/each}
                  </ul>
                {/if}
              {/each}
            </div>
            {/if}
          </details>
        </li>
      {/if}
    {/snippet}

    <div class="genre-list">
      {#each genres as genre (genre.key)}
        <details class="genre-group" open={Boolean(query) || !collapsedGenres.has(genre.key)} ontoggle={e => toggleGenre(genre.key, e.currentTarget.open)}>
          <summary class="genre-group-summary">
            <span class="genre-group-title">{genreLabel(genre.key)}</span>
            <span class="genre-summary-end">
              <span class="book-counts">
                {t('books.found', { count: genre.bookCount })}{' · '}{t('books.volumes', { count: genre.volumeCount })}{#if genre.pageCount > 0}{' · '}{t('books.pages', { count: genre.pageCount })}{/if}{' · '}{t('pages.boxes.count', { count: genre.boxCount })}
              </span>
              {#if genre.key !== 'other'}
                <a class="roadmap-jump" href={roadmapStageHref(genre.key)} onclick={e => e.stopPropagation()}>{t('roadmap.title')} ↗</a>
              {/if}
            </span>
          </summary>
          {#if genre.corpora?.length}
            <div class="corpus-list">
              {#each genre.corpora as corpus (corpus.key)}
                {@const limit = query ? corpus.books.length : corpusShown(corpus.key)}
                {@const isCorpusOpen = corpusOpen(corpus, genre.corpora.length === 1)}
                <details class="corpus-group" open={isCorpusOpen} ontoggle={e => toggleCorpus(corpus, genre.corpora.length === 1, e.currentTarget.open)}>
                  <summary class="corpus-group-summary">
                    <span class="corpus-group-head">
                      <span class="corpus-group-title" lang={corpus.lang}>{corpus.title || t('books.genre.other')}</span>
                      {#if corpus.holder && corpus.holder !== corpus.title}<span class="corpus-source-holder">{corpus.holder}</span>{/if}
                    </span>
                    <span class="genre-summary-end">
                      <span class="book-counts">
                        {t('books.found', { count: corpus.bookCount })}{' · '}{t('books.volumes', { count: corpus.volumeCount })}{#if corpus.pageCount > 0}{' · '}{t('books.pages', { count: corpus.pageCount })}{/if}{' · '}{t('pages.boxes.count', { count: corpus.boxCount })}
                      </span>
                      {#if corpus.title}
                        <a class="roadmap-jump" href={roadmapWorkHref(corpus.title)} onclick={e => e.stopPropagation()}>{t('roadmap.title')} ↗</a>
                      {/if}
                    </span>
                  </summary>
                  {#if isCorpusOpen}
                  <ul class="book-list corpus-book-list">
                    {#each corpus.books.slice(0, limit) as group (group.key)}
                      {@render bookItem(group, true)}
                    {/each}
                  </ul>
                  {#if corpus.books.length > limit}
                    <div class="corpus-more-wrap">
                      <button class="corpus-more" onclick={() => showMoreCorpus(corpus.key)}>
                        {t('books.more')} ({limit} / {corpus.books.length})
                      </button>
                    </div>
                  {/if}
                  {/if}
                </details>
              {/each}
            </div>
          {:else}
            <ul class="book-list">
              {#each genre.books as group (group.key)}
                {@render bookItem(group)}
              {/each}
            </ul>
          {/if}
        </details>
      {/each}
    </div>
  {/if}
  {#if books.length < total && !error}
    <button class="books-more" onclick={() => load({ append: true })} disabled={loading}>{t('books.more')}</button>
  {/if}
</section>

<style>
  .books{padding-bottom:48px}
  .books-head{display:grid;gap:10px;margin-bottom:18px}
  .books-title-row{display:flex;align-items:baseline;justify-content:space-between;gap:12px;flex-wrap:wrap}
  .books-title-lead{display:flex;align-items:center;flex-wrap:wrap;gap:12px 18px}
  .atlas-export-group{display:inline-flex;align-items:center;gap:5px}
  .atlas-export-label{font-size:11px;color:var(--muted)}
  .books-title-links{display:flex;align-items:baseline;gap:16px;flex-wrap:wrap}
  .books-head h1{font-size:28px;font-weight:500;letter-spacing:-.6px;margin:0}
  .books-roadmap-link{font-size:13px;color:var(--accent);text-decoration:none}
  .books-roadmap-link:hover{text-decoration:underline}
  .genre-summary-end{display:inline-flex;align-items:center;gap:10px;margin-left:auto;flex-wrap:wrap}
  .roadmap-jump{font-size:11px;color:var(--accent);text-decoration:none;white-space:nowrap}
  .roadmap-jump:hover{text-decoration:underline}
  .books-find{width:100%;font-size:14px;padding:10px 12px;border-color:var(--line-strong)}
  .books-controls{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:10px}
  .genre-chips{display:flex;flex-wrap:wrap;gap:6px}
  .genre-chip{display:inline-flex;align-items:center;gap:6px;padding:5px 10px;border:1px solid var(--line);border-radius:999px;background:var(--surface);color:var(--ink-soft);font-size:12px;cursor:pointer}
  .genre-chip span{font-size:11px;color:var(--muted);font-variant-numeric:tabular-nums}
  .genre-chip:hover,.genre-chip[aria-pressed="true"]{border-color:var(--accent);background:var(--accent-light);color:var(--accent)}
  .genre-chip[aria-pressed="true"] span{color:var(--accent)}
  .books-toolbar-end{display:flex;align-items:center;gap:12px;margin-left:auto}
  .books-toolbar-end .find-count{margin:0}
  .books-order{display:flex;gap:4px}
  .books-order button{display:inline-flex;align-items:center;gap:4px;padding:4px 8px;border:1px solid var(--line);border-radius:5px;background:transparent;font-size:11px;color:var(--muted);cursor:pointer}
  .books-order button[aria-pressed="true"]{border-color:var(--accent);background:var(--accent-light);color:var(--accent)}
  .genre-list{display:grid;gap:18px}
  .genre-group{border:1px solid var(--line);border-radius:8px;overflow:hidden}
  .genre-group-summary{padding:11px 12px;background:var(--surface-sunken);flex-wrap:wrap;gap:8px 12px}
  .genre-group[open]>.genre-group-summary{border-bottom:1px solid var(--line)}
  .genre-group-title{font-size:14px;font-weight:600;color:var(--ink)}
  .genre-group-summary .book-counts,.corpus-group-summary .book-counts{margin-left:auto}
  .corpus-list{display:grid}
  .corpus-group{border-bottom:1px solid var(--line)}
  .corpus-group:last-child{border-bottom:0}
  .corpus-group-summary{padding:11px 12px 11px 20px;flex-wrap:wrap;gap:6px 12px}
  .corpus-group[open]>.corpus-group-summary{border-bottom:1px solid var(--line);background:var(--surface-sunken)}
  .corpus-group-summary:hover{background:var(--surface-sunken)}
  .corpus-group-head{display:flex;align-items:baseline;gap:8px;flex-wrap:wrap;min-width:0}
  .corpus-group-title{font-size:14px;font-weight:500;color:var(--ink)}
  .corpus-source-holder{font-size:11px;color:var(--muted)}
  .corpus-book-list{padding-left:18px}
  .corpus-more-wrap{padding:10px 12px 12px 28px;border-top:1px solid var(--line)}
  .corpus-more{font-size:12px;padding:6px 12px}
  .book-list{list-style:none;margin:0;padding:0}
  .book-card{display:grid;grid-template-columns:63px minmax(0,1fr);gap:16px;align-items:center;padding:12px 10px;border-bottom:1px solid var(--line);font-size:13px}
  .book-list>.book-card:last-child,.book-list>.book-group-item:last-child{border-bottom:0}
  .book-card.no-cover{grid-template-columns:minmax(0,1fr)}
  /* The cover is the book's first page, small: it stands where the first letter of the title is, and
     keeps that height on every row. */
  .book-cover{display:block;height:84px;width:63px;border:1px solid var(--line);border-radius:4px;background:var(--surface-sunken);overflow:hidden;flex:none}
  .book-cover img{width:100%;height:100%;object-fit:cover;object-position:top center}
  .book-text{display:grid;gap:4px;min-width:0}
  .book-title{font-size:15px;font-weight:500;justify-self:start}
  .book-shelfmark{font-size:11px;color:var(--ink-soft)}
  .style-badge{display:inline-block;font-size:10px;line-height:1.5;font-weight:500;white-space:nowrap;color:var(--accent);background:var(--accent-light);border-radius:4px;padding:0 5px}
  .book-tags{display:flex;flex-wrap:wrap;gap:4px;margin-top:2px}
  .tag-chip{display:inline-flex;align-items:center;padding:1px 7px;border:1px solid var(--line);border-radius:999px;background:var(--surface-sunken);color:var(--ink-soft);font:inherit;font-size:10px;line-height:1.5;white-space:nowrap;cursor:pointer}
  .tag-chip:hover,.tag-chip[aria-pressed="true"]{border-color:var(--accent);background:var(--accent-light);color:var(--accent)}
  .tag-chip[aria-pressed="true"]{font-weight:500}
  .tag-chip:focus-visible{outline:2px solid var(--focus-ring);outline-offset:1px}
  .empty-reset{margin-top:10px;font-size:12px;padding:6px 12px}
  .book-meta{display:flex;gap:10px;align-items:baseline;flex-wrap:wrap}
  .book-counts{font-size:11px;color:var(--ink-soft);font-variant-numeric:tabular-nums}
  .book-export{display:inline-flex;align-items:center;gap:4px}
  .export-pill{display:inline-flex;align-items:center;padding:1px 6px;border:1px solid var(--line);border-radius:4px;background:var(--surface);color:var(--muted);font-size:10px;font-weight:500;text-decoration:none;letter-spacing:.02em;white-space:nowrap;cursor:pointer;font-variant-numeric:tabular-nums;line-height:1.4}
  .export-pill:hover,.export-pill.busy{border-color:var(--accent);background:var(--accent-light);color:var(--accent)}
  .export-error{font-size:10px;color:var(--danger,#b42318)}
  .book-card :global(.source-credit){margin-top:2px}
  .book-group-item{border-bottom:1px solid var(--line)}
  .genre-group-summary,.corpus-group-summary,.book-group-summary,.version-group-summary{list-style:none;display:flex;align-items:center;gap:10px;cursor:pointer}
  .genre-group-summary::-webkit-details-marker,.corpus-group-summary::-webkit-details-marker,.book-group-summary::-webkit-details-marker,.version-group-summary::-webkit-details-marker{display:none}
  .book-group-summary{padding:12px 10px}
  .book-group-summary:hover,.version-group-summary:hover{background:var(--surface-sunken)}
  .genre-group-summary::before,.corpus-group-summary::before,.book-group-summary::before,.version-group-summary::before{content:'';flex:none;width:12px;height:12px;background:currentColor;color:var(--muted);mask:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 12 12'%3E%3Cpath d='M2.5 4.25 6 7.75l3.5-3.5' fill='none' stroke='%23000' stroke-width='1.6' stroke-linecap='round' stroke-linejoin='round'/%3E%3C/svg%3E") center/contain no-repeat;-webkit-mask:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 12 12'%3E%3Cpath d='M2.5 4.25 6 7.75l3.5-3.5' fill='none' stroke='%23000' stroke-width='1.6' stroke-linecap='round' stroke-linejoin='round'/%3E%3C/svg%3E") center/contain no-repeat;transform:rotate(-90deg)}
  details[open]>.genre-group-summary::before,details[open]>.corpus-group-summary::before,details[open]>.book-group-summary::before,details[open]>.version-group-summary::before{transform:rotate(0deg)}
  .book-group-head,.version-group-head{display:grid;gap:3px;min-width:0;flex:1}
  .book-group-title{font-size:16px;font-weight:500}
  .group-cover{width:42px;height:56px}
  .book-group-body{padding:0 0 8px 22px;border-top:1px solid var(--line)}
  .version-group{border-bottom:1px solid var(--line)}
  .version-group:last-child{border-bottom:0}
  .version-group-summary{padding:10px 8px}
  .version-group-title{font-size:13px;font-weight:500;color:var(--ink)}
  .volume-list{list-style:none;margin:0;padding:0 0 4px 22px}
  .volume-list-direct{padding-left:0}
  .volume-card{grid-template-columns:45px minmax(0,1fr);gap:12px;padding:9px 8px;border-bottom:1px solid var(--line)}
  .volume-card:last-child{border-bottom:0}
  .volume-cover{width:45px;height:60px}
  .volume-card .book-title{font-size:14px}
  .books-more{margin-top:14px;font-size:12px;padding:9px 16px}
  @media(prefers-reduced-motion:no-preference){
    .genre-group-summary::before,.corpus-group-summary::before,.book-group-summary::before,.version-group-summary::before{transition:transform .16s ease}
    @supports(interpolate-size:allow-keywords){
      .genre-group::details-content,.version-group::details-content{interpolate-size:allow-keywords;block-size:0;overflow:clip;contain:layout;transition:block-size .18s ease,content-visibility .18s allow-discrete}
      .genre-group[open]::details-content,.version-group[open]::details-content{block-size:auto}
    }
  }
</style>
