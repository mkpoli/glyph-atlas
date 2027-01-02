<script module>
  let cachedHierarchy = null
</script>

<script>
  // Which work the grid shows: every work, or one. The list is the catalogue's own count of crops per
  // work, so a work with nothing to show is not offered. `count` is the number each row shows. A chosen
  // work keeps its name after a refresh drops it from the list, so the toggle never claims all works
  // while one is still applied. The list runs from the work with most crops down; it can be turned
  // round, or put in order of title, and the choice is kept for the next visit. The search and how far
  // the list was scrolled outlast the menu, so reopening it picks up where the last search left off.
  // A work whose crops are all reviewed carries a tick, and a chosen volume can step to the one before or after it in its edition.
  // Until the list and its grouping are in, the menu shows placeholder rows; a list that failed to come offers a retry.
  import { onMount } from 'svelte'
  import { t, locale } from '../lib/i18n.svelte.js'
  import { number } from '../lib/client.js'
  import { loadLazyComponent, reloadIfOutdated } from '../lib/lazyComponent.js'
  const genreLabel = key => key === 'other' ? t('books.genre.other') : t(`roadmap.stage.${key}`)

  let { works = [], value = '', loading = false, failed = false, onprepare = null, onretry = null, onchange = () => {} } = $props()
  let open = $state(false), find = $state(''), root = $state(null), field = $state(null), toggleButton = $state(null), list = $state(null)
  let named = $state(null), scrolled = 0, restoring = false
  // Load bookHierarchy (and its roadmap stage catalogue) only when the menu is opened or a work is active.
  let hierarchy = $state.raw(cachedHierarchy)
  let hierarchyFailed = $state(false)
  let hierarchyLoad = null
  let reloadAllowed = false
  let alive = true
  onMount(() => () => { alive = false })
  function preloadHierarchy({ allowReload = false } = {}) {
    if (allowReload) reloadAllowed = true
    if (hierarchy || hierarchyLoad) return
    hierarchyFailed = false
    hierarchyLoad = loadLazyComponent(() => import('../lib/bookHierarchy.js'), {
      onOutdated: () => (reloadAllowed && alive ? reloadIfOutdated({ reload: () => { if (alive) window.location.reload() } }) : false),
    }).then(mod => {
      if (mod) {
        cachedHierarchy = mod
        if (alive) hierarchy = mod
      }
    }).catch(() => {
      if (alive) hierarchyFailed = true
    }).finally(() => {
      hierarchyLoad = null
      reloadAllowed = false
    })
  }
  $effect(() => {
    if (open || value) preloadHierarchy({ allowReload: open })
  })
  // Until the works and their grouping are in, the menu shows rows of these widths (percent of the row).
  const SKELETON = [58, 44, 66, 38, 52, 47, 61]
  const pending = $derived(open && !(failed && !works.length) && (loading && !works.length || !hierarchy && !hierarchyFailed))
  const ORDERS = ['count', 'title']
  const KEPT = 'explore.works.order'
  let order = $state('count'), reversed = $state(false)
  try {
    const kept = JSON.parse(localStorage.getItem(KEPT) ?? 'null')
    if (ORDERS.includes(kept?.order)) { order = kept.order; reversed = kept.reversed === true }
  } catch { /* no storage: the default order stands */ }
  const titles = $derived(new Intl.Collator(locale(), { numeric: true }))
  const name = work => work.title ?? work.id
  const size = work => work.count ?? work.total
  const query = $derived(find.trim().toLowerCase())
  const filtered = $derived(query
    ? (hierarchy
      ? works.filter(work => hierarchy.bookMatchesQuery(work, query))
      : works.filter(work => `${work.title ?? ''} ${work.id}`.toLowerCase().includes(query)))
    : works)
  const sortBooks = $derived((a, b) => (reversed ? -1 : 1) * (order === 'title' ? titles.compare(a.title, b.title) : b.count - a.count)
    || titles.compare(a.title, b.title) || a.key.localeCompare(b.key))
  const fallbackWorks = $derived(hierarchyFailed
    ? [...filtered].sort((a, b) => (reversed ? -1 : 1) * (order === 'title' ? titles.compare(name(a), name(b)) : (size(b) ?? 0) - (size(a) ?? 0))
      || titles.compare(name(a), name(b)) || a.id.localeCompare(b.id))
    : [])
  const allGenres = $derived(hierarchy && (open || value) ? hierarchy.groupGenreHierarchy(works, { countOf: size, sortBooks }) : [])
  const genres = $derived(query && hierarchy ? hierarchy.groupGenreHierarchy(filtered, { countOf: size, sortBooks }) : allGenres)
  const selectedValues = $derived(value ? value.split(',').map(s => s.trim()).filter(Boolean) : [])
  const selectedSet = $derived(new Set(selectedValues))
  const singleValue = $derived(selectedValues.length === 1 ? selectedValues[0] : '')
  const labelForId = id => works.find(w => w.id === id)?.title ?? (named?.id === id ? named.title : null) ?? (hierarchy ? hierarchy.findWorkLabel(allGenres, id) : null) ?? id
  const chosen = $derived.by(() => {
    if (!selectedValues.length) return null
    if (selectedValues.length === 1) {
      const id = selectedValues[0]
      return works.find(work => work.id === id) ?? (named?.id === id ? named : { id, title: labelForId(id) })
    }
    const first = labelForId(selectedValues[0])
    return { id: value, title: `${first} +${selectedValues.length - 1}` }
  })
  const versionHasValue = ver => selectedValues.length > 0 && (selectedSet.has(ver.filterKey) || ver.volumes.some(vol => selectedSet.has(vol.id)))
  const bookHasValue = book => selectedValues.length > 0 && (selectedSet.has(book.filterKey) || book.versions.some(versionHasValue))
  const corpusHasValue = corpus => selectedValues.length > 0 && corpus.books.some(bookHasValue)
  const genreHasValue = genre => selectedValues.length > 0 && genre.books.some(bookHasValue)
  const around = $derived(hierarchy && singleValue ? hierarchy.neighbourVolumes(allGenres, singleValue) : { prev: null, next: null })
  const nextUnfinished = $derived(hierarchy && singleValue ? hierarchy.nextUnfinishedVolume(allGenres, singleValue) : null)
  const rawProgress = item => {
    if (!item) return { reviewed: 0, left: 0 }
    if (hierarchy) return hierarchy.workProgress(item)
    if (typeof item.reviewed === 'number' && typeof item.left === 'number') {
      return { reviewed: item.reviewed, left: item.left }
    }
    const n = key => Number(item[key] ?? 0)
    return { reviewed: n('checked') + n('flagged') + n('hard'), left: n('pending') + n('seen') + n('skipped') }
  }
  const progressInfo = item => {
    const { reviewed, left } = rawProgress(item)
    const total = reviewed + left
    if (!total) return null
    if (left === 0) return { state: 'done', reviewed, left, total, percent: 100 }
    if (reviewed === 0) return { state: 'unstarted', reviewed, left, total, percent: 0 }
    return { state: 'progress', reviewed, left, total, percent: Math.max(1, Math.min(99, Math.round(reviewed / total * 100))) }
  }
  const chosenNode = $derived(
    singleValue
      ? (works.find(work => work.id === singleValue) ?? (hierarchy ? hierarchy.findWorkNode(allGenres, singleValue) : null))
      : null
  )
  const chosenProgress = $derived(progressInfo(chosenNode))
  // A row's hover text: its title, then how many of its crops are reviewed and how many are left.
  const rowTitle = (item, label = item?.title ?? item?.id ?? '') => {
    const info = progressInfo(item)
    return info
      ? `${label}\n${t('explore.works.progress', { reviewed: number(info.reviewed), left: number(info.left) })}`
      : label
  }

  // Choosing the order in use turns it round.
  function sort(by) {
    reversed = by === order ? !reversed : false
    order = by
    try { localStorage.setItem(KEPT, JSON.stringify({ order, reversed })) } catch { /* not kept */ }
    scrolled = 0
    restoring = false
    if (list) list.scrollTop = 0
  }

  // The list is rebuilt each time the menu opens; restore its scroll position once layout settles.
  $effect(() => {
    if (!list || !scrolled || (!hierarchy && !hierarchyFailed)) return
    const target = scrolled
    restoring = true
    const apply = () => {
      if (!list || !restoring) return
      list.scrollTop = target
    }
    apply()
    const frame = requestAnimationFrame(apply)
    const timer = setTimeout(() => { apply(); restoring = false }, 220)
    return () => { cancelAnimationFrame(frame); clearTimeout(timer); restoring = false }
  })

  function clear() {
    find = ''
    scrolled = 0
    restoring = false
    if (list) list.scrollTop = 0
    field?.focus()
  }

  function close() {
    if (list && !restoring) scrolled = list.scrollTop
    open = false
  }

  function choose(work) {
    if (!work) {
      named = null
      close()
      toggleButton?.focus()
      onchange('')
      return
    }
    const next = new Set(selectedSet)
    if (next.has(work.id)) next.delete(work.id)
    else next.add(work.id)
    named = next.size === 1 && next.has(work.id) ? work : null
    onchange([...next].join(','))
  }

  function step(work) {
    if (!work) return
    named = work
    close()
    onchange(work.id)
  }

  function left(event) {
    // A press on a button gives it no focus in Safari, so focus that goes nowhere has not left the menu.
    if (open && event.relatedTarget && !root?.contains(event.relatedTarget)) close()
  }

  function toggle() {
    if (open) close()
    else { open = true; preloadHierarchy({ allowReload: true }); onprepare?.(); queueMicrotask(() => field?.focus()) }
  }

  function outside(event) {
    if (open && !root?.contains(event.target)) close()
  }
</script>

<svelte:window onpointerdown={outside} />

<!-- svelte-ignore a11y_no_static_element_interactions -->
<div class="work-control" bind:this={root} onfocusout={left} onkeydown={e => { if (e.key === 'Escape' && open) { e.preventDefault(); close(); toggleButton?.focus() } }}>
  <button class="work-toggle" class:active={Boolean(chosen)} bind:this={toggleButton} aria-expanded={open} aria-label={t('explore.works.label')}
          title={chosen ? rowTitle(chosenNode, chosen.title ?? chosen.id) : undefined}
          onpointerenter={() => { preloadHierarchy(); onprepare?.() }} onfocus={() => { preloadHierarchy(); onprepare?.() }} onclick={toggle}>
    <span class="work-name" lang={chosen ? 'ja' : undefined}>{chosen ? (chosen.title ?? chosen.id) : t('explore.works.all')}</span>
    {#if chosenProgress}
      <i class="work-pill" class:done={chosenProgress.state === 'done'} class:progress={chosenProgress.state === 'progress'}
         aria-label={chosenProgress.state === 'done' ? t('explore.works.reviewed') : t('explore.works.progress', { reviewed: number(chosenProgress.reviewed), left: number(chosenProgress.left) })}>
        {chosenProgress.state === 'done' ? '✓' : `${chosenProgress.percent}%`}
      </i>
    {/if}
    <span class="work-caret" aria-hidden="true">⌄</span>
  </button>
  {#if around.prev || around.next}
    <span class="work-step">
      <button type="button" aria-label={t('explore.works.previous')} title={around.prev ? `${t('explore.works.previous')}: ${around.prev.title ?? around.prev.id}` : t('explore.works.previous')} disabled={!around.prev} onclick={() => step(around.prev)}>‹</button>
      <button type="button" aria-label={t('explore.works.next')} title={around.next ? `${t('explore.works.next')}: ${around.next.title ?? around.next.id}` : t('explore.works.next')} disabled={!around.next} onclick={() => step(around.next)}>›</button>
      {#if chosenProgress || nextUnfinished}
        <button type="button" class="work-step-unfinished" aria-label={t('explore.works.nextUnfinished')} title={nextUnfinished ? `${t('explore.works.nextUnfinished')}: ${nextUnfinished.title ?? nextUnfinished.id}` : t('explore.works.nextUnfinished')} disabled={!nextUnfinished} onclick={() => step(nextUnfinished)}>»</button>
      {/if}
    </span>
  {/if}
  {#if open}
    <div class="work-menu" role="dialog" aria-label={t('explore.works.label')}>
      <div class="work-find">
        <input bind:this={field} bind:value={find} aria-label={t('explore.works.find')} placeholder={t('explore.works.find')}
               oninput={() => { scrolled = 0; restoring = false; if (list) list.scrollTop = 0 }} />
        {#if find}<button type="button" class="work-clear" aria-label={t('search.clear')} title={t('search.clear')} onclick={clear}>×</button>{/if}
      </div>
      <div class="work-order" role="group" aria-label={t('explore.works.order')}>
        {#each ORDERS as by (by)}
          <button aria-pressed={order === by} onclick={() => sort(by)}>{t(`explore.works.order.${by}`)}{#if order === by}<span>{(by === 'title') === reversed ? '↓' : '↑'}</span>{/if}</button>
        {/each}
      </div>
      {#snippet rowMeta(item, count)}
        {@const info = progressInfo(item)}
        {#if info}
          {#if info.state === 'done'}
            <i class="work-done" role="img" aria-label={t('explore.works.reviewed')} title={t('explore.works.reviewed')}>✓</i>
          {/if}
          <progress class="work-bar" class:done={info.state === 'done'} class:progress={info.state === 'progress'}
                    value={info.reviewed} max={info.total} aria-hidden="true"></progress>
          <small class="work-count" class:done={info.state === 'done'} class:progress={info.state === 'progress'}>
            {#if info.state === 'progress' && count === info.total}
              <b class="work-reviewed">{number(info.reviewed)}</b>/{number(info.total)}
            {:else}
              {number(count)}
            {/if}
          </small>
        {:else}
          <small class="work-count">{number(count)}</small>
        {/if}
      {/snippet}
      {#snippet bookNode(book)}
        {#if book.standalone}
          {@const work = book.versions[0].volumes[0].item}
          <li><button class:chosen={selectedSet.has(work.id)} aria-pressed={selectedSet.has(work.id)} onclick={() => choose(work)} title={rowTitle(work)}>
            <span lang="ja">{name(work)}</span>{@render rowMeta(work, size(work))}
          </button></li>
        {:else}
          <li class="work-group-item">
            <details class="work-book" open={Boolean(query) || bookHasValue(book)}>
              <summary class="work-summary work-book-summary" class:chosen-row={selectedSet.has(book.filterKey)} title={rowTitle(book, book.title)}>
                <span class="work-group-label" lang="ja">{book.title}</span>
                {#if book.filterKey}
                  <button type="button" class="work-pick" class:chosen={selectedSet.has(book.filterKey)} aria-pressed={selectedSet.has(book.filterKey)}
                    onclick={e => { e.preventDefault(); e.stopPropagation(); choose({ id: book.filterKey, title: book.title }) }}>{t('nav.explore')}</button>
                {/if}
                {@render rowMeta(book, book.count)}
              </summary>
              <div class="work-book-body">
                {#each book.versions as ver (ver.key)}
                  {#if ver.label}
                    <details class="work-version" open={Boolean(query) || book.versions.length === 1 || versionHasValue(ver)}>
                      <summary class="work-summary work-version-summary" class:chosen-row={selectedSet.has(ver.filterKey)} title={rowTitle(ver, ver.label)}>
                        <span class="work-group-label" lang="ja">{ver.label}</span>
                        {#if ver.filterKey}
                          <button type="button" class="work-pick" class:chosen={selectedSet.has(ver.filterKey)} aria-pressed={selectedSet.has(ver.filterKey)}
                            onclick={e => { e.preventDefault(); e.stopPropagation(); choose({ id: ver.filterKey, title: `${book.title}（${ver.label}）` }) }}>{t('nav.explore')}</button>
                        {/if}
                        {@render rowMeta(ver, ver.count)}
                      </summary>
                      <ul class="work-volumes">
                        {#each ver.volumes as vol (vol.id)}
                          <li><button class:chosen={selectedSet.has(vol.id)} aria-pressed={selectedSet.has(vol.id)} onclick={() => choose(vol.item)} title={rowTitle(vol.item)}>
                            <span lang="ja">{vol.label}</span>{@render rowMeta(vol.item, vol.count)}
                          </button></li>
                        {/each}
                      </ul>
                    </details>
                  {:else}
                    <ul class="work-volumes work-volumes-direct">
                      {#each ver.volumes as vol (vol.id)}
                        <li><button class:chosen={selectedSet.has(vol.id)} aria-pressed={selectedSet.has(vol.id)} onclick={() => choose(vol.item)} title={rowTitle(vol.item)}>
                          <span lang="ja">{vol.label}</span>{@render rowMeta(vol.item, vol.count)}
                        </button></li>
                      {/each}
                    </ul>
                  {/if}
                {/each}
              </div>
            </details>
          </li>
        {/if}
      {/snippet}
      <ul class="work-list" bind:this={list} aria-busy={pending}
          onwheel={() => { restoring = false }}
          onpointerdown={() => { restoring = false }}
          onscroll={e => { if (!restoring) scrolled = e.currentTarget.scrollTop }}>
        <li><button class:chosen={!value} onclick={() => choose(null)}>{t('explore.works.all')}</button></li>
        {#if failed && !works.length}
          <li class="work-load-error" role="alert">
            <span>{t('explore.works.failed')}</span>
            {#if onretry}<button type="button" class="quiet-link" onclick={onretry}>{t('common.retry')}</button>{/if}
          </li>
        {:else if pending}
          <li class="visually-hidden" role="status">{t('common.loading')}</li>
          {#each SKELETON as width, i (i)}
            <li class="work-skeleton" aria-hidden="true"><span class="shimmer" style:inline-size="{width}%"></span><span class="shimmer"></span></li>
          {/each}
        {:else if hierarchy}
          {#each genres as genre (genre.key)}
            <li class="work-genre-item">
              <details class="work-genre" open={Boolean(query) || genres.length === 1 || genreHasValue(genre)}>
                <summary class="work-summary work-genre-summary" title={genreLabel(genre.key)}>
                  <span class="work-group-label">{genreLabel(genre.key)}</span>
                  <small>{number(genre.count)}</small>
                </summary>
                {#if genre.corpora?.length}
                  <ul class="work-genre-books">
                    {#each genre.corpora as corpus (corpus.key)}
                      <li class="work-corpus-item">
                        <details class="work-corpus" open={Boolean(query) || genre.corpora.length === 1 || corpusHasValue(corpus)}>
                          <summary class="work-summary work-corpus-summary" title={corpus.title || t('books.genre.other')}>
                            <span class="work-group-label" lang={corpus.lang}>{corpus.title || t('books.genre.other')}</span>
                            <small>{number(corpus.count)}</small>
                          </summary>
                          <ul class="work-genre-books">
                            {#each corpus.books as book (book.key)}
                              {@render bookNode(book)}
                            {/each}
                          </ul>
                        </details>
                      </li>
                    {/each}
                  </ul>
                {:else}
                  <ul class="work-genre-books">
                    {#each genre.books as book (book.key)}
                      {@render bookNode(book)}
                    {/each}
                  </ul>
                {/if}
              </details>
            </li>
          {:else}
            <li class="work-none">{t('explore.works.none')}</li>
          {/each}
        {:else if hierarchyFailed}
          <li class="work-load-error" role="alert">
            <span>{t('explore.works.groupsFailed')}</span>
            <button type="button" class="quiet-link" onclick={() => preloadHierarchy({ allowReload: true })}>{t('common.retry')}</button>
          </li>
          {#each fallbackWorks as work (work.id)}
            <li><button class:chosen={selectedSet.has(work.id)} aria-pressed={selectedSet.has(work.id)} onclick={() => choose(work)} title={rowTitle(work)}>
              <span lang="ja">{name(work)}</span>{@render rowMeta(work, size(work))}
            </button></li>
          {:else}
            <li class="work-none">{t('explore.works.none')}</li>
          {/each}
        {/if}
      </ul>
    </div>
  {/if}
</div>

<style>
  .work-control{position:relative;min-width:0;padding-left:25px;border-left:1px solid var(--line)}
  .work-toggle{display:flex;align-items:center;gap:8px;max-width:320px;border:0;background:transparent;padding:8px 0;font-size:12px}
  .work-toggle.active{color:var(--accent);font-weight:500}
  .work-toggle.active .work-caret{color:var(--accent)}
  .work-caret{color:var(--muted);flex:none}
  .work-name{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
  .work-pill{flex:none;display:inline-flex;align-items:center;justify-content:center;min-inline-size:22px;padding:1px 6px;border-radius:999px;font-style:normal;font-size:10px;font-weight:600;line-height:1.4;font-variant-numeric:tabular-nums;background:var(--surface-badge);color:var(--ink-soft)}
  .work-pill.progress{background:var(--accent-light);color:var(--accent)}
  .work-pill.done{background:var(--good-light);color:light-dark(#2e6b4c,#82cda3)}
  .work-control:has(.work-step){display:flex;align-items:center;gap:8px}
  .work-control:has(.work-step) .work-toggle{min-width:0;flex:0 1 auto}
  .work-step{display:inline-flex;flex:none}
  .work-step button{display:grid;place-items:center;min-inline-size:28px;min-block-size:28px;padding:0;border:1px solid var(--line-strong);border-radius:0;background:var(--surface);font-size:16px;line-height:1;color:var(--ink)}
  .work-step button:first-child{border-radius:6px 0 0 6px}
  .work-step button:last-child{border-radius:0 6px 6px 0}
  .work-step button+button{margin-left:-1px}
  .work-step button:hover:not(:disabled){position:relative;z-index:1;border-color:var(--accent);background:var(--accent-light);color:var(--accent)}
  .work-step button:disabled{opacity:.38;border-color:var(--line);background:var(--surface-disabled);color:var(--muted);cursor:default}
  .work-done{flex:none;font-style:normal;font-size:11px;font-weight:700;line-height:1;color:light-dark(#2e6b4c,#82cda3)}
  .work-bar{appearance:none;border:0 solid;overflow:clip;flex:none;inline-size:36px;block-size:5px;border-radius:999px;background:light-dark(rgb(0 0 0 / 10%),rgb(255 255 255 / 14%));--work-bar-fill:var(--muted)}
  .work-bar.progress{--work-bar-fill:var(--accent)}
  .work-bar.done{--work-bar-fill:var(--good)}
  .work-bar::-webkit-progress-bar{background:transparent}
  .work-bar::-webkit-progress-value{background:var(--work-bar-fill);border-radius:999px}
  .work-bar::-moz-progress-bar{background:var(--work-bar-fill);border-radius:999px}
  .work-menu{position:absolute;top:42px;left:0;z-index:8;width:460px;max-width:calc(100vw - 32px);padding:12px;border:1px solid var(--line);border-radius:9px;background:var(--surface);box-shadow:0 14px 40px var(--shadow-soft)}
  .work-find{position:relative}
  .work-menu input{width:100%;font-size:13px;padding:9px 34px 9px 10px}
  .work-menu .work-clear{position:absolute;top:50%;right:4px;transform:translateY(-50%);display:grid;place-items:center;width:26px;height:26px;padding:0;font-size:16px;line-height:1;color:var(--muted)}
  .work-order{display:flex;gap:4px;margin-top:8px}
  .work-menu .work-order button{width:auto;gap:4px;padding:4px 8px;font-size:11px;color:var(--muted)}
  .work-menu .work-order button[aria-pressed="true"]{background:var(--accent-light);color:var(--accent)}
  .work-list{list-style:none;margin:8px 0 0;padding:0;max-height:400px;overflow:auto}
  .work-menu button{display:flex;align-items:center;gap:8px;width:100%;border:0;border-radius:5px;background:transparent;padding:7px 10px;text-align:left;font-size:13px}
  .work-menu button:hover,.work-menu button.chosen{background:var(--accent-light);color:var(--accent)}
  .work-menu li button span{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
  .work-menu small{font-size:11px;color:var(--muted);font-variant-numeric:tabular-nums;flex-shrink:0;text-align:right}
  .work-count{min-inline-size:64px}
  .work-count.done{color:light-dark(#2e6b4c,#82cda3);font-weight:500}
  .work-reviewed{font-weight:500;color:var(--accent)}
  @media(forced-colors:active){
    .work-bar{border:1px solid CanvasText;background:Canvas}
    .work-bar::-webkit-progress-value{background:Highlight}
    .work-bar::-moz-progress-bar{background:Highlight}
    .work-pill{border:1px solid CanvasText}
  }
  .work-genre-item{margin-top:4px;padding-top:4px;border-top:1px solid var(--line)}
  .work-genre-books{list-style:none;margin:0;padding:2px 0 2px 10px}
  .work-summary{list-style:none;display:flex;align-items:center;gap:8px;padding:7px 10px;border-radius:5px;cursor:pointer;font-size:13px}
  .work-summary::-webkit-details-marker{display:none}
  .work-summary:hover,.work-summary.chosen-row{background:var(--accent-light);color:var(--accent)}
  .work-menu .work-pick{width:auto;flex:none;padding:2px 6px;border:1px solid var(--line);border-radius:4px;font-size:10px;color:var(--muted);background:var(--surface)}
  .work-menu .work-pick:hover,.work-menu .work-pick.chosen{border-color:var(--accent);background:var(--accent);color:#fff}
  .work-summary::before{content:'';flex:none;width:10px;height:10px;background:currentColor;color:var(--muted);mask:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 12 12'%3E%3Cpath d='M2.5 4.25 6 7.75l3.5-3.5' fill='none' stroke='%23000' stroke-width='1.6' stroke-linecap='round' stroke-linejoin='round'/%3E%3C/svg%3E") center/contain no-repeat;-webkit-mask:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 12 12'%3E%3Cpath d='M2.5 4.25 6 7.75l3.5-3.5' fill='none' stroke='%23000' stroke-width='1.6' stroke-linecap='round' stroke-linejoin='round'/%3E%3C/svg%3E") center/contain no-repeat;transform:rotate(-90deg)}
  details[open]>.work-summary::before{transform:rotate(0deg)}
  .work-genre-summary{font-size:12px;font-weight:600;color:var(--ink-soft);padding:6px 8px}
  .work-corpus-summary{font-size:12px;font-weight:500;color:var(--ink);padding:6px 8px}
  .work-book-summary{font-weight:500}
  .work-version-summary{font-size:12px;color:var(--ink-soft);padding:6px 10px 6px 20px}
  .work-group-label{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
  .work-volumes{list-style:none;margin:0;padding:0 0 4px 26px}
  .work-volumes-direct{padding-left:18px}
  .work-volumes button{padding:5px 10px;font-size:12px}
  .work-none{padding:10px;font-size:12px;color:var(--muted)}
  .work-skeleton{display:flex;align-items:center;justify-content:space-between;gap:16px;padding:10px}
  .work-skeleton span{display:block;block-size:10px;border-radius:999px}
  .work-skeleton span+span{flex:none;inline-size:40px}
  .work-load-error{display:flex;align-items:center;justify-content:space-between;gap:8px;margin-top:4px;padding:6px 10px;border-top:1px solid var(--line);font-size:12px;color:var(--muted)}
  .work-menu .work-load-error button{width:auto;flex:none;padding:2px 6px;font-size:12px;color:var(--accent)}
  @media(prefers-reduced-motion:no-preference){
    .work-summary::before{transition:transform .16s ease}
    @supports(interpolate-size:allow-keywords){
      .work-genre::details-content,.work-corpus::details-content,.work-book::details-content,.work-version::details-content{interpolate-size:allow-keywords;block-size:0;overflow:clip;contain:layout;transition:block-size .18s ease,content-visibility .18s allow-discrete}
      .work-genre[open]::details-content,.work-corpus[open]::details-content,.work-book[open]::details-content,.work-version[open]::details-content{block-size:auto}
    }
  }
  /* On a narrow screen the control may start a line or end one, so the menu spans the toolbar, under the button. */
  @media(max-width:700px){.work-menu .work-order button{padding:9px 12px;font-size:12px}.work-control{position:static;padding-left:12px}.work-toggle{max-width:160px;font-size:11px}.work-menu{top:auto;left:0;right:0;width:auto;max-width:none;margin-top:6px}}
</style>
