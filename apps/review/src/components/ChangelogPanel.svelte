<script>
  import { onMount } from 'svelte'
  import { page } from '$app/state'
  import { t, locale, base, formatNumber, formatDate, formatYear } from '$lib/i18n.svelte.js'
  import {
    CHANGELOG_KINDS,
    CHANGELOG_SOURCES,
    buildChangelogUrl,
    creditInitial,
    groupChangelogByMonth,
    parseChangelogKinds,
    serializeChangelogKinds,
    toggleChangelogKind,
  } from '$lib/changelog.js'

  const PAGE_SIZE = 50
  const INITIAL_CREDITS = 16

  let project = $state('glyph-atlas')
  let kinds = $state([])
  let source = $state('all')
  let includeInternal = $state(false)
  let credit = $state('')
  let month = $state('')
  let queryInput = $state('')
  let query = $state('')

  let loading = $state(true)
  let loadingMore = $state(false)
  let failed = $state(false)
  let entries = $state([])
  let projects = $state([])
  let months = $state([])
  let totals = $state(null)
  let topCredits = $state([])
  let totalMatched = $state(0)
  let hasMore = $state(false)
  let showAllCredits = $state(false)
  let brokenAvatars = $state({})
  let showBackToTop = $state(false)

  let activeController = null
  let chronicleEl = $state(null)

  // -- dates (matching /timeline UTC day formatting) ------------------------------------------------
  const tag = () => base() === 'en' ? 'en-GB' : base()
  const formats = {}
  const dateFormat = (name, options) => formats[`${tag()} ${name}`] ??= new Intl.DateTimeFormat(tag(), { timeZone: 'UTC', ...options })
  const utc = day => new Date(`${day}T00:00:00Z`)
  const longDay = day => formatDate(new Date(`${day}T12:00:00`))
  const hanziDates = () => formatYear(2026) !== '2026'
  const monthDay = day => longDay(day).slice(longDay(day).indexOf('年') + 1)
  const monthName = day => hanziDates() ? monthDay(day).replace(/月.*$/, '月') : dateFormat('month', { month: 'long' }).format(utc(day))
  const yearName = day => hanziDates() ? longDay(day).slice(0, longDay(day).indexOf('年') + 1) : dateFormat('year', { year: 'numeric' }).format(utc(day))
  const dayOfMonth = day => hanziDates() ? monthDay(day).replace(/^.*月/, '') : dateFormat('day', { day: 'numeric' }).format(utc(day))
  const weekday = day => dateFormat('weekday', { weekday: 'short' }).format(utc(day))
  const monthChipLabel = ym => {
    const sample = `${ym}-01`
    return hanziDates()
      ? `${yearName(sample)}${monthName(sample)}`
      : dateFormat('monthShort', { month: 'short', year: 'numeric' }).format(utc(sample))
  }

  const groups = $derived(groupChangelogByMonth(entries))
  const projectNames = $derived(Object.fromEntries(projects.map(p => [p.id, p.name])))
  const visibleCredits = $derived(showAllCredits ? topCredits : topCredits.slice(0, INITIAL_CREDITS))
  const activeCreditMeta = $derived.by(() => {
    if (!credit) return null
    const lower = credit.replace(/^@/, '').toLowerCase()
    const fromTop = topCredits.find(c => c.name.replace(/^@/, '').toLowerCase() === lower)
    if (fromTop) return fromTop
    for (const item of entries) {
      const hit = item.credits?.find(c => c.name.replace(/^@/, '').toLowerCase() === lower)
      if (hit) return hit
    }
    return { name: credit, image: null }
  })
  const hasFilters = $derived(kinds.length > 0 || source !== 'all' || includeInternal || Boolean(credit) || Boolean(month) || Boolean(query))
  const isKindActive = item => item === 'all' ? kinds.length === 0 : kinds.includes(item)
  const figure = value => totals ? formatNumber(value) : '—'

  function syncUrl() {
    if (typeof window === 'undefined') return
    const url = new URL(window.location.href)
    const setOrDel = (k, v, cond) => { if (cond) url.searchParams.set(k, v); else url.searchParams.delete(k) }
    const serializedKinds = serializeChangelogKinds(kinds)
    setOrDel('project', project, project && project !== 'glyph-atlas')
    setOrDel('kind', serializedKinds, Boolean(serializedKinds))
    setOrDel('source', source, source !== 'all')
    setOrDel('internal', '1', includeInternal)
    setOrDel('credit', credit, Boolean(credit))
    setOrDel('month', month, Boolean(month))
    setOrDel('q', query, Boolean(query))
    window.history.replaceState({}, '', url)
  }

  async function load({ append = false } = {}) {
    activeController?.abort()
    const controller = new AbortController()
    activeController = controller
    const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(12000)])

    if (append) loadingMore = true
    else { loading = true; failed = false }

    const url = buildChangelogUrl({
      project,
      lang: locale(),
      kinds,
      source,
      includeInternal,
      credit,
      month,
      q: query,
      offset: append ? entries.length : 0,
      limit: PAGE_SIZE,
    })

    try {
      const response = await fetch(url, { signal, headers: { accept: 'application/json' } })
      if (!response.ok) throw new Error(`HTTP ${response.status}`)
      const data = await response.json()
      if (controller.signal.aborted) return
      projects = data.projects ?? []
      months = data.months ?? []
      totals = data.totals ?? null
      topCredits = data.top_credits ?? []
      totalMatched = data.total_matched ?? 0
      hasMore = Boolean(data.has_more)
      entries = append ? [...entries, ...(data.entries ?? [])] : (data.entries ?? [])
    } catch {
      if (!controller.signal.aborted && !append) failed = true
    } finally {
      if (!controller.signal.aborted) {
        loading = false
        loadingMore = false
      }
    }
  }

  function applyAndReload() {
    syncUrl()
    load({ append: false })
  }

  function selectProject(id) {
    if (project === id) return
    project = id
    credit = ''
    month = ''
    showAllCredits = false
    applyAndReload()
  }

  function selectKind(next) {
    const updated = toggleChangelogKind(kinds, next, { includeInternal })
    if (serializeChangelogKinds(updated) === serializeChangelogKinds(kinds)) {
      if (next === 'all') syncUrl()
      return
    }
    kinds = updated
    applyAndReload()
  }

  function selectSource(next) {
    source = next
    applyAndReload()
  }

  function toggleInternal() {
    includeInternal = !includeInternal
    applyAndReload()
  }

  function toggleCredit(name) {
    credit = credit === name ? '' : name
    applyAndReload()
  }

  function selectMonth(next) {
    month = month === next ? '' : next
    applyAndReload()
    if (next && chronicleEl && typeof window !== 'undefined') {
      const reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches
      chronicleEl.scrollIntoView({ behavior: reduced ? 'auto' : 'smooth', block: 'start' })
    }
  }

  function selectScope(scope) {
    const next = query === scope ? '' : scope
    queryInput = next
    query = next
    applyAndReload()
  }

  function submitSearch(event) {
    event.preventDefault()
    query = queryInput.trim()
    applyAndReload()
  }

  function clearFilters() {
    kinds = []
    source = 'all'
    includeInternal = false
    credit = ''
    month = ''
    queryInput = ''
    query = ''
    applyAndReload()
  }

  function markBrokenAvatar(src) {
    if (!src || brokenAvatars[src]) return
    brokenAvatars = { ...brokenAvatars, [src]: true }
  }

  function scrollToTop() {
    if (typeof window === 'undefined') return
    const reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches
    window.scrollTo({ top: 0, behavior: reduced ? 'auto' : 'smooth' })
  }

  onMount(() => {
    const sp = page.url.searchParams
    if (sp.get('project')) project = sp.get('project')
    if (sp.get('kind')) {
      kinds = parseChangelogKinds(sp.get('kind'))
      if (serializeChangelogKinds(kinds) !== sp.get('kind')) syncUrl()
    }
    if (sp.get('source')) source = sp.get('source')
    if (sp.get('internal') === '1') includeInternal = true
    if (sp.get('credit')) credit = sp.get('credit')
    if (sp.get('month')) month = sp.get('month')
    if (sp.get('q')) { query = sp.get('q'); queryInput = query }
    load({ append: false })

    const onScroll = () => { showBackToTop = window.scrollY > 560 }
    window.addEventListener('scroll', onScroll, { passive: true })
    onScroll()
    return () => {
      activeController?.abort()
      window.removeEventListener('scroll', onScroll)
    }
  })
</script>

{#snippet glyph(name)}
  <svg class="glyph" viewBox="0 0 16 16" aria-hidden="true">
    {#if name === 'commit'}
      <circle cx="8" cy="8" r="2.75" /><path d="M1.5 8h3.75M10.75 8h3.75" />
    {:else if name === 'pull'}
      <circle cx="4" cy="3.75" r="1.75" /><circle cx="4" cy="12.25" r="1.75" /><circle cx="12" cy="12.25" r="1.75" /><path d="M4 5.5v5M12 10.5V7a2 2 0 0 0-2-2H8.5M10 3.5 8.5 5 10 6.5" />
    {:else if name === 'search'}
      <circle cx="7" cy="7" r="4.5" /><path d="m10.5 10.5 3.5 3.5" />
    {:else if name === 'up'}
      <path d="M8 13V3M4 7l4-4 4 4" />
    {:else}
      <path d="M3 8h10M9 4l4 4-4 4" />
    {/if}
  </svg>
{/snippet}

{#snippet creditAvatar(person, size = 18)}
  <span class="avatar credit-avatar" class:compact={size < 18} aria-hidden="true">
    {#if person?.image && !brokenAvatars[person.image]}
      <img
        src={person.image}
        alt=""
        width={size}
        height={size}
        loading="lazy"
        referrerpolicy="no-referrer"
        onerror={() => markBrokenAvatar(person.image)}
      />
    {:else}
      {creditInitial(person?.name)}
    {/if}
  </span>
{/snippet}

<div class="changelog-panel" id="changelog-top">
  <dl class="facts">
    <div><dt class="overline">{t('changelog.fact.updates')}</dt><dd>{figure(totals?.user_visible)}</dd></div>
    <div><dt class="overline">{t('changelog.fact.prs')}</dt><dd>{figure(totals?.prs)}</dd></div>
    <div><dt class="overline">{t('changelog.fact.prePr')}</dt><dd>{figure(totals?.pre_pr)}</dd></div>
    <div><dt class="overline">{t('changelog.fact.credits')}</dt><dd>{figure(totals?.credits)}</dd></div>
  </dl>

  {#if projects.length > 1}
    <nav class="projects" aria-label={t('changelog.projects.label')}>
      <button type="button" class="project-tab" aria-pressed={project === 'all'} onclick={() => selectProject('all')}>
        {t('changelog.projects.all')}
      </button>
      {#each projects as item (item.id)}
        <button type="button" class="project-tab" aria-pressed={project === item.id} onclick={() => selectProject(item.id)}>
          <span>{item.name}</span>
          <span class="tab-count">{formatNumber(item.totals.user_visible)}</span>
        </button>
      {/each}
    </nav>
  {/if}

  {#if topCredits.length}
    <section class="credits-bar" aria-labelledby="credits-title">
      <div class="credits-head">
        <h2 id="credits-title" class="overline">{t('changelog.credits.title')}</h2>
        {#if topCredits.length > INITIAL_CREDITS}
          <button type="button" class="credits-toggle" aria-expanded={showAllCredits} onclick={() => { showAllCredits = !showAllCredits }}>
            {showAllCredits ? t('changelog.credits.showLess') : t('changelog.credits.showAll', { count: topCredits.length })}
          </button>
        {/if}
      </div>
      <div class="credit-chips">
        {#each visibleCredits as person (person.user ?? person.name)}
          <button
            type="button"
            class="credit-chip"
            aria-pressed={credit === person.name}
            onclick={() => toggleCredit(person.name)}
          >
            {@render creditAvatar(person, 18)}
            <span class="credit-name">{person.name}</span>
            <span class="chip-count">{formatNumber(person.count)}</span>
          </button>
        {/each}
      </div>
    </section>
  {/if}

  <section class="controls" aria-label={t('changelog.controls.label')}>
    <div class="control-row">
      <div class="filters" role="group" aria-label={t('changelog.filter.kind')}>
        {#each CHANGELOG_KINDS as item (item)}
          <button type="button" class="filter" data-kind={item} aria-pressed={isKindActive(item)} onclick={() => selectKind(item)}>
            {#if item !== 'all'}<span class="swatch"></span>{/if}
            {t(`changelog.kind.${item}`)}
          </button>
        {/each}
      </div>

      <form class="search-form" onsubmit={submitSearch} role="search">
        <label for="changelog-search" class="visually-hidden">{t('changelog.search.label')}</label>
        <input
          id="changelog-search"
          type="search"
          bind:value={queryInput}
          placeholder={t('changelog.search.placeholder')}
        />
        <button type="submit" class="search-btn" aria-label={t('changelog.search.submit')}>
          {@render glyph('search')}
        </button>
      </form>
    </div>

    <div class="control-row secondary">
      <div class="segmented" role="group" aria-label={t('changelog.filter.source')}>
        {#each CHANGELOG_SOURCES as item (item)}
          <button type="button" aria-pressed={source === item} onclick={() => selectSource(item)}>
            {t(`changelog.source.${item === 'pre-pr' ? 'prePr' : item}`)}
          </button>
        {/each}
      </div>

      <label class="toggle-internal">
        <input type="checkbox" checked={includeInternal} onchange={toggleInternal} />
        <span>{t('changelog.filter.includeInternal')}</span>
      </label>

      {#if credit}
        <button type="button" class="active-credit" onclick={() => toggleCredit(credit)}>
          {@render creditAvatar(activeCreditMeta, 16)}
          <span>{t('changelog.credits.filtering', { name: credit })}</span>
          <span aria-hidden="true">×</span>
        </button>
      {/if}

      {#if hasFilters}
        <button type="button" class="clear-btn" onclick={clearFilters}>{t('changelog.filter.reset')}</button>
      {/if}

      {#if !loading && !failed}
        <p class="match-count">{t('changelog.matches', { count: totalMatched })}</p>
      {/if}
    </div>
  </section>

  {#if months.length > 1 || month}
    <nav class="month-jump" aria-label={t('changelog.months.label')}>
      <button type="button" class="month-pill" aria-pressed={!month} onclick={() => selectMonth('')}>
        {t('changelog.months.all')}
      </button>
      {#each months as bucket (bucket.month)}
        <button
          type="button"
          class="month-pill"
          aria-pressed={month === bucket.month}
          onclick={() => selectMonth(bucket.month)}
        >
          <span>{monthChipLabel(bucket.month)}</span>
          <span class="tab-count">{formatNumber(bucket.count)}</span>
        </button>
      {/each}
    </nav>
  {/if}

  {#if loading}
    <div class="loading-list" aria-busy="true">
      {#each [0, 1, 2, 3, 4] as idx (idx)}
        <div class="shimmer skeleton-row"></div>
      {/each}
    </div>
  {:else if failed}
    <div class="empty-state">
      <p>{t('changelog.error')}</p>
      <button type="button" class="load-more" onclick={() => load({ append: false })}>{t('changelog.retry')}</button>
    </div>
  {:else if !entries.length}
    <div class="empty-state">
      <p>{t('changelog.empty')}</p>
      {#if hasFilters}
        <button type="button" class="load-more" onclick={clearFilters}>{t('changelog.filter.reset')}</button>
      {/if}
    </div>
  {:else}
    <section class="chronicle" aria-label={t('changelog.title')} bind:this={chronicleEl}>
      {#each groups as group (group.key)}
        <section class="month" id="cl-month-{group.key}" tabindex="-1" aria-labelledby="cl-month-heading-{group.key}">
          <header class="month-head">
            <h2 id="cl-month-heading-{group.key}">
              <span class="month-name">{monthName(group.items[0].date)}</span>
              <span class="month-year">{yearName(group.items[0].date)}</span>
            </h2>
            <p class="month-count">{t('timeline.chronicle.entries', { count: group.items.length })}</p>
          </header>

          <ol class="entries">
            {#each group.items as item (item.id)}
              <li class="entry" class:internal={!item.user_visible} data-kind={item.kind} id="e-{item.id}">
                <time class="entry-date" datetime={item.date} title={longDay(item.date)}>
                  <span class="entry-day">{dayOfMonth(item.date)}</span>
                  <span class="entry-weekday">{weekday(item.date)}</span>
                </time>
                <span class="entry-mark" aria-hidden="true"></span>
                <div class="entry-body">
                  <p class="entry-meta">
                    <span class="entry-kind">{t(`changelog.kind.${item.kind}`)}</span>
                    {#if project === 'all'}
                      <span class="meta-sep">·</span>
                      <button type="button" class="meta-project-btn" onclick={() => selectProject(item.project)}>
                        {projectNames[item.project] ?? item.project}
                      </button>
                    {/if}
                    {#if item.scope}
                      <span class="meta-sep">·</span>
                      <button
                        type="button"
                        class="meta-scope"
                        aria-pressed={query === item.scope}
                        onclick={() => selectScope(item.scope)}
                      ><code>{item.scope}</code></button>
                    {/if}
                    {#if item.source === 'pre-pr'}
                      <span class="meta-badge">{t('changelog.badge.prePr')}</span>
                    {/if}
                  </p>
                  <h3>{item.title}</h3>
                  {#if item.summary}
                    <p class="entry-summary">{item.summary}</p>
                  {/if}
                  {#if item.credits?.length}
                    <div class="entry-credits">
                      <span class="credits-label">{t('changelog.credits.by')}</span>
                      {#each item.credits as person (person.user ?? person.name)}
                        <button
                          type="button"
                          class="entry-credit"
                          aria-pressed={credit === person.name}
                          onclick={() => toggleCredit(person.name)}
                        >
                          {@render creditAvatar(person, 16)}
                          <span>{person.name}</span>
                        </button>
                      {/each}
                    </div>
                  {/if}
                </div>
                <div class="cites">
                  <a
                    class="cite"
                    href={item.href}
                    rel="noopener"
                    target="_blank"
                    aria-label={item.pr ? t('timeline.cite.pull', { ref: `#${item.pr}` }) : t('timeline.cite.commit', { ref: item.commits?.[0] ?? '' })}
                  >
                    {@render glyph(item.pr ? 'pull' : 'commit')}
                    <code>{item.pr ? `#${item.pr}` : (item.commits?.length > 1 ? `${item.commits[0]} (${item.commits.length})` : (item.commits?.[0] ?? 'git'))}</code>
                  </a>
                </div>
              </li>
            {/each}
          </ol>
        </section>
      {/each}

      {#if hasMore}
        <div class="more-wrap">
          <button type="button" class="load-more" disabled={loadingMore} onclick={() => load({ append: true })}>
            {loadingMore ? t('changelog.loadingMore') : t('changelog.loadMore', { remaining: totalMatched - entries.length })}
          </button>
        </div>
      {/if}
    </section>
  {/if}

  {#if showBackToTop}
    <button type="button" class="back-to-top" onclick={scrollToTop} aria-label={t('changelog.backToTop')}>
      {@render glyph('up')}
      <span>{t('changelog.backToTop')}</span>
    </button>
  {/if}
</div>

<style>
  .changelog-panel {
    --kind-feat: var(--proposed);
    --kind-fix: var(--uncertain);
    --kind-data: var(--accent);
    --kind-perf: var(--accent);
    --kind-docs: var(--muted);
    --kind-internal: var(--faint);
    font-size: 13px;
    line-height: 1.55;
  }
  .changelog-panel > .facts {
    padding: 16px 0;
    margin: 0;
    border-bottom: 1px solid var(--line);
  }
  [data-kind='feat'] { --kind: var(--kind-feat); }
  [data-kind='fix'] { --kind: var(--kind-fix); }
  [data-kind='data'] { --kind: var(--kind-data); }
  [data-kind='perf'] { --kind: var(--kind-perf); }
  [data-kind='docs'] { --kind: var(--kind-docs); }
  [data-kind='internal'] { --kind: var(--kind-internal); }

  dl, dd, ol { margin: 0; padding: 0; }
  ol { list-style: none; }
  h2, h3 { margin: 0; }
  code { font-family: var(--ga-font-mono); }
  .swatch { flex: none; display: inline-block; width: 8px; height: 8px; background: var(--kind); }

  /* -- masthead -- */
  .masthead { display: flex; flex-wrap: wrap; align-items: flex-end; justify-content: space-between; gap: 24px 56px; padding-bottom: 22px; border-bottom: 2px solid var(--ink); }
  .masthead h1 { margin-top: 12px; font-size: clamp(40px, 6.5vw, 76px); font-weight: 500; letter-spacing: -.045em; line-height: .94; }
  .facts { display: flex; flex-wrap: wrap; gap: 14px 36px; padding-bottom: 4px; }
  .facts dd { margin-top: 4px; font-size: 15px; font-variant-numeric: tabular-nums; }
  .facts a { text-decoration: underline; text-decoration-color: var(--line-strong); text-underline-offset: 3px; }
  .facts a:hover { text-decoration-color: currentColor; }

  /* -- projects bar -- */
  .projects { display: flex; flex-wrap: wrap; gap: 6px; padding: 18px 0; border-bottom: 1px solid var(--line); }
  .project-tab { display: inline-flex; align-items: center; gap: 7px; padding: 6px 12px; border: 1px solid var(--line); border-radius: 999px; background: transparent; color: var(--muted); font-size: 12px; }
  .project-tab:hover { color: var(--ink); border-color: var(--line-strong); }
  .project-tab[aria-pressed='true'] { border-color: var(--ink); background: var(--surface); color: var(--ink); font-weight: 500; }
  .tab-count, .chip-count { font-variant-numeric: tabular-nums; color: var(--faint); }
  .project-tab[aria-pressed='true'] .tab-count, .credit-chip[aria-pressed='true'] .chip-count, .month-pill[aria-pressed='true'] .tab-count { color: var(--muted); }

  /* -- credits spotlight -- */
  .credits-bar { padding: 16px 0 18px; border-bottom: 1px solid var(--line); }
  .credits-head { display: flex; align-items: baseline; justify-content: space-between; gap: 12px; margin-bottom: 10px; }
  .credits-toggle { border: 0; padding: 0; background: transparent; color: var(--muted); font-size: 12px; text-decoration: underline; text-underline-offset: 3px; }
  .credits-toggle:hover { color: var(--ink); }
  .credit-chips { display: flex; flex-wrap: wrap; gap: 6px; }
  .credit-chip { display: inline-flex; align-items: center; gap: 6px; padding: 4px 10px 4px 5px; border: 1px solid var(--line); border-radius: 999px; background: var(--surface); color: var(--ink-soft); font-size: 12px; }
  .credit-chip:hover { border-color: var(--line-strong); color: var(--ink); }
  .credit-chip[aria-pressed='true'] { border-color: var(--accent); background: var(--accent-light); color: var(--ink); }
  .credit-name { max-width: 180px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .credit-avatar { width: 18px; height: 18px; font-size: 10px; }
  .credit-avatar.compact { width: 16px; height: 16px; font-size: 9px; }

  /* -- controls -- */
  .controls { display: flex; flex-direction: column; gap: 12px; padding: 18px 0 20px; border-bottom: 1px solid var(--line); }
  .control-row { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 12px 16px; }
  .control-row.secondary { justify-content: flex-start; gap: 10px 18px; }
  .filters { display: flex; flex-wrap: wrap; gap: 6px; }
  .filter { display: inline-flex; align-items: center; gap: 7px; padding: 6px 12px; border: 1px solid var(--line); border-radius: 999px; background: transparent; color: var(--muted); font-size: 12px; }
  .filter:hover { color: var(--ink); }
  .filter[aria-pressed='true'] { border-color: var(--ink); background: var(--surface-selected); color: var(--ink); font-weight: 500; }
  .filter[data-kind]:not([data-kind='all'])[aria-pressed='true'] { border-color: color-mix(in srgb, var(--kind) 65%, var(--ink)); }

  .search-form { display: flex; align-items: center; min-width: 240px; flex: 1 1 260px; max-width: 360px; border: 1px solid var(--line); border-radius: 7px; background: var(--surface); overflow: hidden; }
  .search-form:focus-within { border-color: var(--ink); }
  .search-form input { flex: 1; min-width: 0; border: 0; padding: 7px 11px; background: transparent; color: var(--ink); font-size: 13px; }
  .search-form input:focus { outline: none; }
  .search-btn { display: inline-flex; align-items: center; justify-content: center; width: 34px; height: 32px; border: 0; background: transparent; color: var(--muted); }
  .search-btn:hover { color: var(--ink); }

  .segmented { display: flex; gap: 2px; padding: 2px; border: 1px solid var(--line); border-radius: 7px; background: var(--surface); }
  .segmented button { border: 0; border-radius: 5px; padding: 5px 10px; background: transparent; color: var(--muted); font-size: 12px; }
  .segmented button:hover { color: var(--ink); }
  .segmented button[aria-pressed='true'] { background: var(--surface-selected); color: var(--ink); }

  .toggle-internal { display: inline-flex; align-items: center; gap: 7px; font-size: 12px; color: var(--muted); cursor: pointer; user-select: none; }
  .toggle-internal:hover { color: var(--ink); }
  .active-credit { display: inline-flex; align-items: center; gap: 6px; padding: 3px 10px 3px 4px; border: 1px solid var(--accent); border-radius: 999px; background: var(--accent-light); color: var(--ink); font-size: 12px; }
  .clear-btn { border: 0; padding: 4px 6px; background: transparent; color: var(--muted); font-size: 12px; text-decoration: underline; text-underline-offset: 3px; }
  .clear-btn:hover { color: var(--ink); }
  .match-count { margin: 0 0 0 auto; font-size: 12px; color: var(--faint); font-variant-numeric: tabular-nums; }

  /* -- month jump rail -- */
  .month-jump { display: flex; align-items: center; gap: 6px; overflow-x: auto; padding: 12px 0; border-bottom: 1px solid var(--line); scrollbar-width: thin; }
  .month-pill { flex: none; display: inline-flex; align-items: center; gap: 6px; padding: 5px 11px; border: 1px solid var(--line); border-radius: 999px; background: transparent; color: var(--muted); font-size: 12px; white-space: nowrap; }
  .month-pill:hover { color: var(--ink); border-color: var(--line-strong); }
  .month-pill[aria-pressed='true'] { border-color: var(--ink); background: var(--surface); color: var(--ink); font-weight: 500; }

  /* -- chronicle rail -- */
  .chronicle { scroll-margin-top: 24px; }
  .month { display: grid; grid-template-columns: 240px minmax(0, 1fr); column-gap: 24px; padding: 32px 0 8px; border-top: 1px solid var(--line); scroll-margin-top: 24px; }
  .month:first-of-type { border-top: 0; padding-top: 24px; }
  .month:focus { outline: none; }
  /* Defer rendering only for trailing months below the initial fold. */
  .month:nth-of-type(n + 3) { content-visibility: auto; contain-intrinsic-size: auto none auto 320px; }
  .month-head { position: sticky; top: 20px; align-self: start; }
  .month-head h2 { font-weight: 500; }
  .month-name { display: block; font-size: 38px; letter-spacing: -.04em; line-height: 1; }
  .month-year { display: block; margin-top: 8px; font-size: 13px; color: var(--muted); font-variant-numeric: tabular-nums; }
  .month-count { font-size: 12px; color: var(--faint); font-variant-numeric: tabular-nums; }

  .entry { position: relative; display: grid; grid-template-columns: 48px 21px minmax(0, 1fr) auto; column-gap: 16px; padding-bottom: 24px; scroll-margin: 96px; }
  .entry.internal { opacity: .76; }
  .entry::before { content: ''; position: absolute; inset-inline-start: 74px; top: 0; bottom: 0; width: 1px; background: var(--line); }
  .entry:first-child::before { top: 10px; }
  .entry:last-child::before { bottom: auto; height: 10px; }
  .entry:only-child::before { display: none; }
  .entry-date { display: flex; flex-direction: column; align-items: flex-end; text-align: end; }
  .entry-day { font-size: 18px; font-weight: 500; letter-spacing: -.02em; line-height: 1.1; font-variant-numeric: tabular-nums; color: var(--muted); white-space: nowrap; }
  .entry-weekday { margin-top: 2px; font-size: 11px; color: var(--faint); }
  .entry-mark { position: relative; z-index: 1; justify-self: center; margin-top: 6px; width: 9px; height: 9px; border: 1.5px solid var(--kind); background: var(--kind); box-shadow: 0 0 0 5px var(--paper); }
  .entry.internal .entry-mark { background: var(--paper); }

  .entry-body { min-width: 0; max-width: 680px; }
  .entry-meta { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; margin: 0; font-size: 11px; color: var(--muted); }
  .meta-sep { color: var(--faint); }
  .meta-project-btn { border: 0; padding: 0; background: transparent; font-size: inherit; font-weight: 500; color: var(--ink-soft); }
  .meta-project-btn:hover { color: var(--accent); text-decoration: underline; }
  .meta-scope { padding: 0 5px; border: 1px solid var(--line); border-radius: 4px; background: var(--surface-subtle); font-size: 10px; color: var(--muted); }
  .meta-scope:hover { border-color: var(--line-strong); color: var(--ink); }
  .meta-scope[aria-pressed='true'] { border-color: var(--accent); background: var(--accent-light); color: var(--ink); }
  .meta-badge { padding: 0 6px; border: 1px solid var(--line-strong); border-radius: 4px; font-size: 10px; color: var(--muted); }

  .entry h3 { margin-top: 4px; font-size: 16px; font-weight: 600; line-height: 1.35; letter-spacing: -.005em; text-wrap: balance; }
  .entry-summary { margin: 5px 0 0; color: var(--muted); font-size: 13.5px; text-wrap: pretty; }

  .entry-credits { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; margin-top: 8px; }
  .credits-label { font-size: 11px; color: var(--faint); }
  .entry-credit { display: inline-flex; align-items: center; gap: 5px; padding: 2px 8px 2px 3px; border: 1px solid var(--line); border-radius: 999px; background: var(--surface); color: var(--ink-soft); font-size: 11px; }
  .entry-credit:hover { border-color: var(--line-strong); color: var(--ink); }
  .entry-credit[aria-pressed='true'] { border-color: var(--accent); background: var(--accent-light); color: var(--ink); }

  .cites { display: flex; align-items: flex-start; justify-content: flex-end; padding-top: 2px; }
  .cite { display: inline-flex; align-items: center; gap: 6px; height: 26px; padding: 0 9px; border: 1px solid var(--line); border-radius: 6px; background: var(--surface); color: var(--muted); font-size: 11px; white-space: nowrap; }
  .cite:hover { border-color: var(--line-strong); color: var(--ink); }
  .glyph { flex: none; width: 13px; height: 13px; fill: none; stroke: currentColor; stroke-width: 1.4; stroke-linecap: round; stroke-linejoin: round; }

  .loading-list { display: grid; gap: 16px; margin-top: 28px; }
  .skeleton-row { height: 74px; border-radius: 8px; }
  .empty-state { padding: 56px 0; text-align: center; color: var(--muted); }
  .more-wrap { display: flex; justify-content: center; margin-top: 28px; }
  .load-more { padding: 9px 18px; border: 1px solid var(--line-strong); border-radius: 8px; background: var(--surface); color: var(--ink); font-size: 13px; }
  .load-more:hover:not(:disabled) { border-color: var(--ink); }
  .load-more:disabled { opacity: .6; }

  .back-to-top { position: fixed; inset-inline-end: 24px; bottom: 24px; z-index: 20; display: inline-flex; align-items: center; gap: 6px; padding: 8px 13px; border: 1px solid var(--line-strong); border-radius: 999px; background: var(--surface); color: var(--ink); font-size: 12px; box-shadow: 0 4px 14px color-mix(in srgb, var(--ink) 12%, transparent); }
  .back-to-top:hover { border-color: var(--ink); }

  @media (max-width: 960px) {
    .month { grid-template-columns: 160px minmax(0, 1fr); }
    .month-name { font-size: 28px; }
    .entry { grid-template-columns: 42px 21px minmax(0, 1fr); }
    .entry::before { inset-inline-start: 68px; }
    .cites { grid-column: 3; justify-content: flex-start; margin-top: 8px; }
  }
  @media (max-width: 700px) {
    .changelog-page { padding: 24px 20px 64px; }
    .facts { display: grid; grid-template-columns: repeat(2, minmax(0, max-content)); gap: 14px 36px; }
    .search-form { max-width: none; }
    .match-count { margin-left: 0; }
    .month { display: block; padding: 20px 0 0; }
    .month-head { top: 0; z-index: 2; display: flex; align-items: baseline; justify-content: space-between; gap: 12px; margin-bottom: 14px; padding: 8px 0; background: var(--paper); border-bottom: 1px solid var(--line); }
    .month-name, .month-year { display: inline; }
    .month-name { font-size: 20px; letter-spacing: -.02em; }
    .entry { grid-template-columns: 30px 17px minmax(0, 1fr); column-gap: 10px; padding-bottom: 22px; }
    .entry::before { inset-inline-start: 48px; }
    .back-to-top { inset-inline-end: 16px; bottom: 16px; }
  }
</style>
