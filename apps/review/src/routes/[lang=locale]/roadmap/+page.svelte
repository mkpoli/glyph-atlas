<script>
  import { onMount } from 'svelte'
  import Seo from '$components/Seo.svelte'
  import ViewSwitch from '$components/ViewSwitch.svelte'
  import EditionYearEditor from '$components/EditionYearEditor.svelte'
  import RoadmapProposeCard from '$components/RoadmapProposeCard.svelte'
  import { request } from '$lib/client.js'
  import { useSession } from '$lib/session.svelte.js'
  import { around, locale, t, localize, formatNumber } from '$lib/i18n.svelte.js'
  import { HOLDER_LANG, STAGES, detailedTally, editionManifests, editionStats, editionVolumes, editionYearTargets, filterStagesByQuery, filterStagesByStatus, groupStagesByDivision, isPartOfBook, mergeSubmissions, parseCommunityNote, publishedTotals, roadmapItemKey, sortWorksByNewest, sortWorksByVotes } from '$lib/roadmap.js'
  import { formatEditionYear, parseEditionYear } from '$lib/editionYear.js'
  import { roadmapWorkAnchor } from '$lib/bookHierarchy.js'

  const STATUSES = ['published', 'underway', 'planned']
  const VALID_FILTERS = new Set(['published', 'underway', 'planned', 'open'])
  // A published copy opens its books on this site; prefix-scoped sources include `:` so `codh` does
  // not also match `codh-omt` or `codh-tensho`.
  const sourceQuery = source => source.includes(':') ? source : `${source}:`
  const booksAddress = (edition, work) => localize('/books') + '?' + new URLSearchParams({
    q: edition.book || (edition.source ? sourceQuery(edition.source) : work.title),
  })
  const stageBooksAddress = stageKey => localize('/books') + '?' + new URLSearchParams({ genre: stageKey })
  const workBooksAddress = work => localize('/books') + '?' + new URLSearchParams({ q: work.title })
  const session = useSession()
  // Each date, unless the edition label already shows it. A doubtful one is always shown, for its mark.
  const dateTag = (edition, value) => {
    const year = formatEditionYear(value)
    return year && (year.endsWith('?') || !edition.edition.includes(year)) ? year : ''
  }
  const stoneTag = edition => dateTag(edition, edition.stone)
  const yearTag = edition => edition.year === edition.stone ? '' : dateTag(edition, edition.year)
  const imagesTag = edition => edition.pages
    ? t('roadmap.edition.images', { pages: edition.pages.replaceAll('-', '–').replaceAll(',', ', ') }) : ''
  const pct = (part, total) => total ? Math.round(part / total * 100) : 0

  let published = $state(null)
  let dynamicStages = $state(null)
  let submissions = $state([])
  let overrides = $state([])
  let accounts = $state(null)
  let voteCounts = $state({})
  let myVotes = $state(new Set())
  // Until the counts and the reader's own votes are read, the vote buttons wait.
  let votesRead = $state(false)
  let pendingVotes = $state(new Set())
  let sortMode = $state('default')
  let statusFilter = $state(null)
  let searchQuery = $state('')
  let openVolumes = $state(new Set())
  let volumesBySource = $state({})
  let openDivisions = $state(new Set(['jing']))
  let openStages = $state(new Set(['dictionaries']))
  const touchedVotes = new Set()

  function yearSaved({ edition, item, override }) {
    if (edition && dynamicStages) {
      dynamicStages = dynamicStages.map(stage => ({
        ...stage,
        works: stage.works.map(work => ({
          ...work,
          editions: work.editions.map(ed => ed.id === edition.id ? { ...ed, year: edition.year } : ed),
        })),
      }))
    }
    if (item) submissions = submissions.map(submission => submission.id === item.id ? { ...submission, year: item.year } : submission)
    if (override) overrides = [...overrides, override]
  }

  async function refreshDynamicCatalog(signal) {
    try {
      const res = await fetch('/api/roadmap', { signal, headers: { accept: 'application/json' } })
      if (!res.ok) return false
      const payload = await res.json()
      if (payload?.dynamic && Array.isArray(payload.stages) && payload.stages.length > 0) {
        dynamicStages = payload.stages
        if (payload.accounts && typeof payload.accounts === 'object') accounts = payload.accounts
        return true
      }
      return false
    } catch {
      return false
    }
  }

  async function toggleVolumes(edition, work) {
    const source = edition?.source
    if (!source) return
    const next = new Set(openVolumes)
    if (next.has(source)) {
      next.delete(source)
      openVolumes = next
      return
    }
    next.add(source)
    openVolumes = next
    if (volumesBySource[source]?.status === 'loaded' || volumesBySource[source]?.status === 'loading') return
    volumesBySource = { ...volumesBySource, [source]: { status: 'loading', items: [], total: 0 } }
    try {
      const q = sourceQuery(source)
      const res = await fetch(`/atlas/books?${new URLSearchParams({ q, limit: '200' })}`, {
        headers: { accept: 'application/json' },
      })
      if (!res.ok) throw new Error(String(res.status))
      const payload = await res.json()
      const items = editionVolumes(payload?.books ?? [], source, work?.title ?? '')
      volumesBySource = {
        ...volumesBySource,
        [source]: { status: 'loaded', items, total: Number(payload?.total ?? items.length) },
      }
    } catch {
      volumesBySource = { ...volumesBySource, [source]: { status: 'error', items: [], total: 0 } }
    }
  }

  const displayStages = $derived(dynamicStages ?? mergeSubmissions(STAGES, submissions, accounts, overrides))
  // Only an admin can redate an edition.
  const yearTargets = $derived(session.state.user?.admin ? editionYearTargets(displayStages) : new Map())
  const hasActiveFilter = $derived(Boolean(statusFilter) || searchQuery.trim().length > 0)
  const visibleStages = $derived(filterStagesByQuery(filterStagesByStatus(displayStages, statusFilter), searchQuery))
  const summary = $derived(detailedTally(displayStages))
  const visibleDivisions = $derived(groupStagesByDivision(visibleStages, summary))
  const count = $derived(summary.editions)
  const liveTotals = $derived(publishedTotals(displayStages, published))
  const allExpanded = $derived(
    visibleDivisions.length > 0
      && visibleDivisions.every(d => (hasActiveFilter || openDivisions.has(d.key)) && d.stages.every(s => hasActiveFilter || openStages.has(s.key)))
  )

  function toggleAllSections() {
    if (allExpanded) {
      openDivisions = new Set()
      openStages = new Set()
    } else {
      openDivisions = new Set(visibleDivisions.map(d => d.key))
      openStages = new Set(visibleDivisions.flatMap(d => d.stages.map(s => s.key)))
    }
  }

  function handleDivisionToggle(key, isOpen) {
    if (hasActiveFilter) return
    const next = new Set(openDivisions)
    if (isOpen) {
      next.add(key)
      // When opening a collapsed division that has no open subcategory yet, open its subcategories so its works are visible right away.
      const div = visibleDivisions.find(d => d.key === key)
      if (div && !div.stages.some(s => openStages.has(s.key))) {
        const nextStages = new Set(openStages)
        for (const s of div.stages) nextStages.add(s.key)
        openStages = nextStages
      }
    } else {
      next.delete(key)
    }
    openDivisions = next
  }

  function handleStageToggle(key, isOpen) {
    if (hasActiveFilter) return
    const next = new Set(openStages)
    if (isOpen) next.add(key)
    else next.delete(key)
    openStages = next
  }

  function toggleStatusFilter(next) {
    statusFilter = statusFilter === next ? null : next
    if (typeof window !== 'undefined') {
      const url = new URL(window.location.href)
      if (statusFilter) url.searchParams.set('status', statusFilter)
      else url.searchParams.delete('status')
      window.history.replaceState(window.history.state, '', url)
    }
  }

  const voteAriaLabel = (work, edition, voteCount) => {
    const target = edition ? `${work.title} ${edition.edition}` : work.title
    const suffix = voteCount > 0 ? ` (${formatNumber(voteCount)})` : ''
    return `${target} · ${t('roadmap.vote')}${suffix}`
  }

  async function toggleVote(key) {
    if (!key || pendingVotes.has(key)) return
    const wasVoted = myVotes.has(key)
    const prevCount = Number(voteCounts[key] ?? 0)
    touchedVotes.add(key)
    const nextPending = new Set(pendingVotes); nextPending.add(key); pendingVotes = nextPending

    const optimisticMine = new Set(myVotes)
    if (wasVoted) optimisticMine.delete(key)
    else optimisticMine.add(key)
    myVotes = optimisticMine
    voteCounts = { ...voteCounts, [key]: Math.max(0, prevCount + (wasVoted ? -1 : 1)) }

    try {
      const res = await request('/api/roadmap/votes', { item_key: key, voted: !wasVoted })
      const settledMine = new Set(myVotes)
      if (res.voted) settledMine.add(key)
      else settledMine.delete(key)
      myVotes = settledMine
      voteCounts = { ...voteCounts, [key]: Number(res.count ?? 0) }
    } catch {
      const rolledBack = new Set(myVotes)
      if (wasVoted) rolledBack.add(key)
      else rolledBack.delete(key)
      myVotes = rolledBack
      voteCounts = { ...voteCounts, [key]: prevCount }
    } finally {
      const donePending = new Set(pendingVotes); donePending.delete(key); pendingVotes = donePending
    }
  }

  onMount(() => {
    const initialStatus = new URLSearchParams(window.location.search).get('status')
    if (initialStatus && VALID_FILTERS.has(initialStatus)) statusFilter = initialStatus
    const hash = window.location.hash.slice(1)
    if (hash.startsWith('stage-')) {
      const stageKey = hash.slice('stage-'.length)
      const parentDiv = visibleDivisions.find(d => d.stages.some(s => s.key === stageKey))
      if (parentDiv) {
        openDivisions = new Set([...openDivisions, parentDiv.key])
        openStages = new Set([...openStages, stageKey])
      }
    } else if (hash.startsWith('division-')) {
      const divKey = hash.slice('division-'.length)
      const parentDiv = visibleDivisions.find(d => d.key === divKey)
      if (parentDiv) {
        openDivisions = new Set([...openDivisions, parentDiv.key])
        openStages = new Set([...openStages, ...parentDiv.stages.map(s => s.key)])
      }
    }
    const controller = new AbortController()
    const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(10000)])
    fetch('/atlas/collection/status', { signal, headers: { accept: 'application/json' } })
      .then(response => response.ok ? response.json() : null)
      .then(payload => { if (payload?.published) published = payload.published })
      .catch(() => {})
    refreshDynamicCatalog(signal).then(loaded => {
      if (loaded || controller.signal.aborted) return
      fetch('/api/roadmap/submissions', { signal, headers: { accept: 'application/json' } })
        .then(response => response.ok ? response.json() : null)
        .then(payload => {
          if (Array.isArray(payload?.items)) submissions = payload.items
          if (Array.isArray(payload?.overrides)) overrides = payload.overrides
          if (payload?.accounts && typeof payload.accounts === 'object') accounts = payload.accounts
        })
        .catch(() => {})
    })
    fetch('/api/roadmap/votes', { signal, headers: { accept: 'application/json' } })
      .then(response => response.ok ? response.json() : null)
      .then(payload => {
        if (payload?.counts && typeof payload.counts === 'object') {
          const merged = { ...payload.counts }
          for (const k of touchedVotes) {
            if (k in voteCounts) merged[k] = voteCounts[k]
          }
          voteCounts = merged
        }
        if (Array.isArray(payload?.mine)) {
          const mergedMine = new Set(payload.mine)
          for (const k of touchedVotes) {
            if (myVotes.has(k)) mergedMine.add(k)
            else mergedMine.delete(k)
          }
          myVotes = mergedMine
        }
      })
      .catch(() => {})
      .finally(() => { if (!controller.signal.aborted) votesRead = true })
    return () => controller.abort()
  })
</script>

<Seo title={t('roadmap.title')} />

<article class="roadmap">
  <header class="roadmap-head">
    <div class="roadmap-head-lead">
      <h1>{t('roadmap.title')}</h1>
      <ViewSwitch active="roadmap" label={t('nav.books')} items={[{ id: 'books', path: '/books', label: t('nav.books') }, { id: 'roadmap', path: '/roadmap', label: t('roadmap.title') }]} />
    </div>
    <div class="roadmap-head-right">
      <div class="roadmap-tally" role="group" aria-label={t('roadmap.status')}>
        {#each STATUSES as status (status)}
          <button
            type="button"
            class="tally-btn"
            class:active={statusFilter === status}
            aria-pressed={statusFilter === status}
            onclick={() => toggleStatusFilter(status)}
          >
            <span class="status" data-status={status}>{t(`roadmap.status.${status}`)}</span>
            <span class="tally-count">{formatNumber(count[status])}</span>
          </button>
        {/each}
      </div>
      <div class="roadmap-sort" role="group" aria-label={t('roadmap.sort.label')}>
        <button type="button" class:active={sortMode === 'default'} aria-pressed={sortMode === 'default'} onclick={() => { sortMode = 'default' }}>{t('roadmap.sort.default')}</button>
        <button type="button" class:active={sortMode === 'newest'} aria-pressed={sortMode === 'newest'} onclick={() => { sortMode = 'newest' }}>{t('roadmap.sort.newest')}</button>
        <button type="button" class:active={sortMode === 'votes'} aria-pressed={sortMode === 'votes'} onclick={() => { sortMode = 'votes' }}>{t('roadmap.sort.votes')}</button>
      </div>
      <button type="button" class="toggle-all-btn" aria-expanded={allExpanded} onclick={toggleAllSections}>
        {allExpanded ? t('roadmap.collapseAll') : t('roadmap.expandAll')}
      </button>
    </div>
  </header>

  <section class="roadmap-summary" aria-label={t('roadmap.stats.summary')}>
    <div class="progress-track" role="img" aria-label={t('roadmap.stats.progressBar', { published: count.published, underway: count.underway, total: count.total, percent: pct(count.published, count.total) })}>
      <span class="bar-published" style:width="{count.total ? (count.published / count.total * 100) : 0}%"></span>
      <span class="bar-underway" style:width="{count.total ? (count.underway / count.total * 100) : 0}%"></span>
    </div>
    <dl class="summary-grid">
      <div>
        <dt>{t('roadmap.stats.editions')}</dt>
        <dd><strong>{formatNumber(count.published)}</strong><span class="denom"> / {formatNumber(count.total)}</span> <span class="pct">{pct(count.published, count.total)}%</span></dd>
        <dd class="sub">
          <span>{t('roadmap.stats.editionsBreakdown', { chosen: count.chosen, open: count.open })}</span>
          {#if count.open > 0}
            <button type="button" class="sub-filter" class:active={statusFilter === 'open'} aria-pressed={statusFilter === 'open'} onclick={() => toggleStatusFilter('open')}>{t('roadmap.edition.open')}</button>
          {/if}
        </dd>
      </div>
      <div>
        <dt>{t('roadmap.stats.works')}</dt>
        <dd><strong>{formatNumber(summary.works.published)}</strong><span class="denom"> / {formatNumber(summary.works.total)}</span> <span class="pct">{pct(summary.works.published, summary.works.total)}%</span></dd>
        <dd class="sub sub-filters">
          <button type="button" class="sub-filter" class:active={statusFilter === 'underway'} aria-pressed={statusFilter === 'underway'} onclick={() => toggleStatusFilter('underway')}>{t('roadmap.status.underway')} {formatNumber(summary.works.underway)}</button>
          <span aria-hidden="true">·</span>
          <button type="button" class="sub-filter" class:active={statusFilter === 'planned'} aria-pressed={statusFilter === 'planned'} onclick={() => toggleStatusFilter('planned')}>{t('roadmap.status.planned')} {formatNumber(summary.works.planned)}</button>
        </dd>
      </div>
      <div>
        <dt>{t('roadmap.stats.holders')}</dt>
        <dd><strong>{formatNumber(summary.holders)}</strong></dd>
      </div>
      {#if liveTotals.crops > 0}
        <div>
          <dt>{t('roadmap.stats.publishedCrops')}</dt>
          <dd><strong>{formatNumber(liveTotals.crops)}</strong></dd>
          <dd class="sub">{t('roadmap.stats.publishedDetail', { pages: liveTotals.pages, volumes: liveTotals.books })}</dd>
        </div>
      {/if}
    </dl>
  </section>

  <RoadmapProposeCard oncreated={item => { if (dynamicStages) refreshDynamicCatalog(); else submissions = [item, ...submissions] }} />

  <div class="roadmap-search">
    <input
      type="search"
      bind:value={searchQuery}
      placeholder={t('roadmap.search.placeholder')}
      aria-label={t('roadmap.search.placeholder')}
    />
    {#if searchQuery.trim()}
      <button type="button" class="search-clear" aria-label={t('roadmap.search.clear')} onclick={() => { searchQuery = '' }}>×</button>
    {/if}
  </div>

  {#if visibleDivisions.length}
  <div class="roadmap-tree" aria-label={t('roadmap.title')}>
    {#each visibleDivisions as division, divIndex (division.key)}
      {@const divOpen = hasActiveFilter || openDivisions.has(division.key)}
      <details
        class="division"
        id="division-{division.key}"
        open={divOpen}
        ontoggle={e => handleDivisionToggle(division.key, e.currentTarget.open)}
      >
        <summary class="division-head">
          <span class="division-title"><span class="stage-order">{divIndex + 1}</span>{t(`roadmap.division.${division.key}`)}</span>
          {#if division.stats.editions.total > 0}
            <span class="stage-meta">
              <span>{t('roadmap.stats.stageProgress', { published: division.stats.editions.published, total: division.stats.editions.total, works: division.stats.works })}</span>
              <span class="mini-track" aria-hidden="true">
                <span class="bar-published" style:width="{division.stats.editions.published / division.stats.editions.total * 100}%"></span>
                <span class="bar-underway" style:width="{division.stats.editions.underway / division.stats.editions.total * 100}%"></span>
              </span>
            </span>
          {/if}
        </summary>
        <div class="division-body">
          {#each division.stages as stage, stageIndex (stage.key)}
            {@const stageStats = summary.byStage[stage.key]}
            {@const stageOpen = hasActiveFilter || openStages.has(stage.key)}
            <details
              class="stage"
              id="stage-{stage.key}"
              open={stageOpen}
              ontoggle={e => handleStageToggle(stage.key, e.currentTarget.open)}
            >
              <summary class="stage-head">
                <span class="stage-title"><span class="stage-order">{divIndex + 1}.{stageIndex + 1}</span>{t(`roadmap.stage.${stage.key}`)}</span>
                {#if stageStats.editions.total > 0}
                  <span class="stage-meta">
                    {#if stageStats.editions.published > 0}
                      <a class="stage-books-link" href={stageBooksAddress(stage.key)} onclick={e => e.stopPropagation()}>{t('nav.books')} →</a>
                    {/if}
                    <span>{t('roadmap.stats.stageProgress', { published: stageStats.editions.published, total: stageStats.editions.total, works: stageStats.works.total })}</span>
                    <span class="mini-track" aria-hidden="true">
                      <span class="bar-published" style:width="{stageStats.editions.published / stageStats.editions.total * 100}%"></span>
                      <span class="bar-underway" style:width="{stageStats.editions.underway / stageStats.editions.total * 100}%"></span>
                    </span>
                  </span>
                {/if}
              </summary>
              {#if stage.works.length}
                <div class="table-wrapper" tabindex="0" role="region" aria-label={t(`roadmap.stage.${stage.key}`)}>
                  <table>
                    <thead>
                      <tr>
                        <th scope="col">{t('roadmap.work')}</th>
                        <th scope="col">{t('roadmap.edition')}</th>
                        <th scope="col">{t('roadmap.holder')}</th>
                        {#if liveTotals.crops > 0}<th scope="col" class="num-col">{t('roadmap.stats.crops')}</th>{/if}
                        <th scope="col">{t('roadmap.status')}</th>
                      </tr>
                    </thead>
                    {#each (sortMode === 'votes' ? sortWorksByVotes(stage.works, voteCounts) : sortMode === 'newest' ? sortWorksByNewest(stage.works) : stage.works) as work (work.title + (work.by ?? ''))}
                      {@const lang = work.lang ?? 'zh-Hant'}
                      {@const hasPublished = work.editions.some(ed => ed.status === 'published')}
                      <tbody class="roadmap-work" id={roadmapWorkAnchor(work.title, work.by)}>
                        {#each work.editions.length ? work.editions : [null] as edition, row (row)}
                          {@const stats = edition ? editionStats(edition, published) : null}
                          {@const voteKey = (!edition || edition.status !== 'published') ? roadmapItemKey(work, edition) : null}
                          {@const voteCount = voteKey ? Number(voteCounts[voteKey] ?? 0) : 0}
                          {@const isVoted = voteKey ? myVotes.has(voteKey) : false}
                          <tr>
                            {#if row === 0}<th scope="rowgroup" rowspan={Math.max(1, work.editions.length)} {lang}>{#if hasPublished}<a class="work-title work-books-link" href={workBooksAddress(work)}>{work.title}</a>{:else}<span class="work-title">{work.title}</span>{/if}{#if work.aliases?.length}{@const label = around('roadmap.otherTitles', 'titles')}<small lang={locale()}>{label[0]}<span {lang}>{work.aliases.join('、')}</span>{label[1]}</small>{/if}{#if work.by || work.volumes}<small class="work-meta">{#if work.by}<span>{work.by}</span>{/if}{#if work.by && work.volumes}<span aria-hidden="true"> · </span>{/if}{#if work.volumes}<span class="work-volumes">{work.volumes}</span>{/if}</small>{/if}{#if work.desc}<p class="work-desc">{work.desc}</p>{/if}{#if work.credit}<small class="work-credit">{#if work.creditImage}<img class="credit-avatar" src={work.creditImage} alt="" />{/if}{t('roadmap.creditTag', { name: work.credit })}</small>{/if}</th>{/if}
                            {#if edition}
                              {@const yearTarget = yearTargets.get(edition)}
                              {@const hasLiveBooks = edition.status === 'published' || (stats && stats.crops > 0)}
                              {@const canExpandVolumes = Boolean(edition.source && stats && stats.books > 1)}
                              {@const volumesOpen = canExpandVolumes && openVolumes.has(edition.source)}
                              {@const volState = volumesOpen ? volumesBySource[edition.source] : null}
                              {@const volProgress = edition.totalVolumes && stats && stats.books < edition.totalVolumes ? `${formatNumber(stats.books)}/${formatNumber(edition.totalVolumes)}` : null}
                              <td class="edition" {lang}>
                                <div>{#if hasLiveBooks}<a href={booksAddress(edition, work)}>{edition.edition}</a>{#if edition.links?.length}{#each edition.links as link (link.href)} <a class="edition-link" href={link.href} rel="noopener" target="_blank">{link.label}<span aria-hidden="true"> ↗</span></a>{/each}{:else if edition.href} <a class="ext-scan" href={edition.href} rel="noopener" target="_blank" title={edition.holder || edition.edition} aria-label={edition.holder || edition.edition}>↗</a>{/if}{:else if edition.links?.length}{edition.edition}{#each edition.links as link (link.href)} <a class="edition-link" href={link.href} rel="noopener" target="_blank">{link.label}<span aria-hidden="true"> ↗</span></a>{/each}{:else if edition.href}<a href={edition.href} rel="noopener" target="_blank">{edition.edition}<span aria-hidden="true"> ↗</span></a>{:else}{edition.edition}{/if}{#each editionManifests(edition) as manifest, index (manifest)}<a class="edition-iiif" href={manifest} rel="noopener" target="_blank" title="IIIF Manifest">IIIF{editionManifests(edition).length > 1 ? ` ${formatNumber(index + 1)}` : ''}</a>{/each}{#if stoneTag(edition)}<span class="edition-volumes">{t('roadmap.stoneYear', { year: stoneTag(edition) })}</span>{/if}{#if yearTarget}{#key yearTarget.key}<EditionYearEditor {edition} target={yearTarget} onsaved={yearSaved} />{/key}{:else if yearTag(edition)}<span class="edition-volumes" title={parseEditionYear(edition.year)?.uncertain ? t('roadmap.year.doubtful') : undefined}>{yearTag(edition)}</span>{/if}{#if isPartOfBook(edition)}{@const only = around('roadmap.edition.part', 'part')}<span class="edition-part" lang={locale()}>{only[0]}{#if edition.part}<span {lang}>{edition.part}</span>{only[1]}{#if edition.pages}{` · ${imagesTag(edition)}`}{/if}{:else}{imagesTag(edition)}{only[1]}{/if}</span>{/if}{#if edition.volumes}<span class="edition-volumes">{edition.volumes}</span>{/if}{#if edition.credit && edition.credit !== work.credit}<span class="edition-credit">{#if edition.creditImage}<img class="credit-avatar" src={edition.creditImage} alt="" />{/if}{t('roadmap.creditTag', { name: edition.credit })}</span>{/if}</div>
                                {#if edition.brief}
                                  <p class="edition-brief">{edition.brief}</p>
                                {/if}
                                {#if edition.note}
                                  {@const note = parseCommunityNote(edition.note)}
                                  {#if note.text}
                                    <p class="edition-note">{note.text}</p>
                                  {/if}
                                  {#if note.links.length}
                                    <p class="edition-note-links">{#each note.links as link}<a class="edition-link" href={link.href} rel="noopener" target="_blank" title={link.href}>{link.label}<span aria-hidden="true"> ↗</span></a>{/each}</p>
                                  {/if}
                                {/if}
                                {#if volumesOpen}
                                  <div class="volume-list" aria-busy={volState?.status === 'loading'}>
                                    {#if volState?.status === 'loading'}
                                      <span class="vol-loading">…</span>
                                    {:else if volState?.items?.length}
                                      {#each volState.items as vol (vol.id)}
                                        <a class="vol-chip" class:empty={vol.crops === 0} href={localize(`/books/${encodeURIComponent(vol.id)}`)} title={`${vol.title} · ${t('roadmap.stats.editionPages', { pages: vol.pages })} · ${formatNumber(vol.crops)}`}>
                                          <span class="vol-label">{vol.label}</span>
                                          <span class="vol-meta">{formatNumber(vol.crops)}</span>
                                        </a>
                                      {/each}
                                      {#if volState.total > volState.items.length}
                                        <a class="vol-more" href={booksAddress(edition, work)}>{t('nav.books')} ({formatNumber(volState.total)}) →</a>
                                      {/if}
                                    {:else}
                                      <a class="vol-more" href={booksAddress(edition, work)}>{t('nav.books')} →</a>
                                    {/if}
                                  </div>
                                {/if}
                              </td>
                              <td class="holder" lang={HOLDER_LANG[edition.holder] ?? 'zh-Hant'}>{edition.holder}</td>
                              {#if liveTotals.crops > 0}
                                <td class="edition-stats num-col" data-label={t('roadmap.stats.crops')}>
                                  {#if stats}
                                    <strong>{formatNumber(stats.crops)}</strong>
                                    <small>{t('roadmap.stats.editionPages', { pages: stats.pages })}{#if canExpandVolumes} · <button type="button" class="volumes-toggle" class:open={volumesOpen} aria-expanded={volumesOpen} onclick={() => toggleVolumes(edition, work)}>{volProgress ? `${volProgress}${t('roadmap.stats.editionVolumes', { volumes: '' })}` : t('roadmap.stats.editionVolumes', { volumes: stats.books })}<span class="volumes-caret" aria-hidden="true">{volumesOpen ? '▾' : '▸'}</span></button>{:else if stats.books > 1} · {t('roadmap.stats.editionVolumes', { volumes: stats.books })}{/if}</small>
                                  {:else if edition.pageCount}
                                    <small>{t('roadmap.stats.editionPages', { pages: edition.pageCount })}</small>
                                  {:else}
                                    <span class="dash">—</span>
                                  {/if}
                                </td>
                              {/if}
                              <td class="status-col"><span class="status-cell"><span class="status" data-status={edition.status}>{t(`roadmap.status.${edition.status}`)}</span>{#if voteKey}<button type="button" class="vote-btn" class:voted={isVoted} aria-pressed={isVoted} aria-label={voteAriaLabel(work, edition, voteCount)} title={isVoted ? t('roadmap.voted') : t('roadmap.vote')} disabled={!votesRead || pendingVotes.has(voteKey)} aria-busy={!votesRead} onclick={() => toggleVote(voteKey)}><span class="vote-arrow" aria-hidden="true">▲</span>{#if voteCount > 0}<span class="vote-count">{formatNumber(voteCount)}</span>{/if}</button>{/if}</span></td>
                            {:else}
                              <td class="open" colspan={liveTotals.crops > 0 ? 3 : 2}>{t('roadmap.edition.open')}</td>
                              <td class="status-col"><span class="status-cell"><span class="status" data-status="planned">{t('roadmap.status.planned')}</span><button type="button" class="vote-btn" class:voted={isVoted} aria-pressed={isVoted} aria-label={voteAriaLabel(work, null, voteCount)} title={isVoted ? t('roadmap.voted') : t('roadmap.vote')} disabled={!votesRead || pendingVotes.has(voteKey)} aria-busy={!votesRead} onclick={() => toggleVote(voteKey)}><span class="vote-arrow" aria-hidden="true">▲</span>{#if voteCount > 0}<span class="vote-count">{formatNumber(voteCount)}</span>{/if}</button></span></td>
                            {/if}
                          </tr>
                        {/each}
                      </tbody>
                    {/each}
                  </table>
                </div>
              {/if}
            </details>
          {/each}
        </div>
      </details>
    {/each}
  </div>
  {:else}
    <p class="roadmap-empty">{t('roadmap.search.empty')}</p>
  {/if}

  <section class="roadmap-acknowledgements" aria-labelledby="roadmap-ack-heading">
    <h2 id="roadmap-ack-heading">{t('roadmap.acknowledgements.title')}</h2>
    <p>{t('roadmap.acknowledgements.body')}</p>
  </section>
</article>

<style>
  .roadmap { padding: 24px 24px 64px; font-size: 13px; line-height: 1.5; }
  .roadmap-head { display: flex; flex-wrap: wrap; align-items: baseline; justify-content: space-between; gap: 12px 32px; margin-bottom: 18px; }
  .roadmap-head-lead { display: flex; align-items: center; flex-wrap: wrap; gap: 12px 18px; }
  .roadmap-head-right { display: flex; flex-wrap: wrap; align-items: center; gap: 10px 20px; }
  .roadmap h1 { font-size: 28px; font-weight: 500; letter-spacing: -.6px; margin: 0; }
  .roadmap-tally { display: flex; flex-wrap: wrap; gap: 6px; margin: 0; }
  .tally-btn { display: inline-flex; align-items: center; gap: 6px; padding: 3px 10px; border-radius: 999px; border: 1px solid transparent; background: transparent; color: inherit; font: inherit; cursor: pointer; transition: border-color .15s, background-color .15s, color .15s; }
  .tally-btn:hover { border-color: var(--line); }
  .tally-btn.active { border-color: var(--accent); background: var(--accent-light); color: var(--accent); }
  .tally-btn.active .status { color: var(--accent); }
  .tally-count { font-variant-numeric: tabular-nums; font-weight: 600; }
  .roadmap-sort { display: inline-flex; border: 1px solid var(--line); border-radius: 999px; padding: 2px; gap: 2px; }
  .roadmap-sort button { border: 0; background: transparent; color: var(--muted); font: inherit; font-size: 12px; padding: 3px 10px; border-radius: 999px; cursor: pointer; transition: background-color .15s, color .15s; }
  .roadmap-sort button:hover { color: var(--ink); }
  .roadmap-sort button.active { background: var(--accent-light); color: var(--accent); font-weight: 600; }
  .toggle-all-btn { border: 1px solid var(--line); background: transparent; color: var(--muted); font: inherit; font-size: 12px; padding: 4px 12px; border-radius: 999px; cursor: pointer; transition: border-color .15s, color .15s, background-color .15s; }
  .toggle-all-btn:hover { border-color: var(--accent); color: var(--accent); }
  .toggle-all-btn[aria-expanded='true'] { border-color: var(--accent); background: var(--accent-light); color: var(--accent); font-weight: 500; }

  .roadmap-summary { padding: 16px 18px; border: 1px solid var(--line); border-radius: 12px; margin-bottom: 28px; }
  .progress-track { display: flex; height: 6px; border-radius: 999px; background: light-dark(#ececed, #2e2e35); overflow: hidden; margin-bottom: 16px; }
  .bar-published { display: block; height: 100%; background: var(--accent); }
  .bar-underway { display: block; height: 100%; background: var(--accent); opacity: .38; }
  .summary-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 14px 24px; margin: 0; }
  .summary-grid dt { font-size: 11px; color: var(--muted); margin-bottom: 2px; }
  .summary-grid dd { margin: 0; font-variant-numeric: tabular-nums; }
  .summary-grid strong { font-size: 20px; font-weight: 500; letter-spacing: -.4px; }
  .summary-grid .denom { color: var(--muted); font-size: 13px; }
  .summary-grid .pct { font-size: 12px; color: var(--accent); font-weight: 500; margin-inline-start: 4px; }
  .summary-grid .sub { font-size: 11px; color: var(--muted); margin-top: 2px; display: flex; flex-wrap: wrap; align-items: center; gap: 4px 6px; }
  .sub-filter { border: 0; background: transparent; color: inherit; font: inherit; padding: 1px 6px; margin: -1px -4px; border-radius: 999px; cursor: pointer; text-decoration: underline; text-decoration-color: var(--line); text-underline-offset: 2px; transition: background-color .15s, color .15s; }
  .sub-filter:hover { color: var(--accent); text-decoration-color: currentColor; }
  .sub-filter.active { background: var(--accent-light); color: var(--accent); font-weight: 600; text-decoration: none; }

  .roadmap-search { position: relative; margin-bottom: 16px; }
  .roadmap-search input { width: 100%; box-sizing: border-box; padding: 9px 36px 9px 14px; border: 1px solid var(--line); border-radius: 10px; background: light-dark(#fff, #16161b); color: var(--ink); font: inherit; font-size: 13px; transition: border-color .15s; }
  .roadmap-search input:focus { outline: none; border-color: var(--accent); }
  .roadmap-search input::-webkit-search-cancel-button { display: none; }
  .search-clear { position: absolute; inset-inline-end: 8px; inset-block-start: 50%; transform: translateY(-50%); border: 0; background: transparent; color: var(--muted); font-size: 18px; line-height: 1; padding: 4px 6px; cursor: pointer; }
  .search-clear:hover { color: var(--ink); }
  .roadmap-empty { padding: 28px 16px; text-align: center; color: var(--muted); border: 1px dashed var(--line); border-radius: 12px; margin: 0; }
  .roadmap-tree { display: flex; flex-direction: column; gap: 14px; }
  .division { border: 1px solid var(--line); border-radius: 12px; background: light-dark(#fff, #16161b); scroll-margin-top: 72px; }
  .division-head, .stage-head { list-style: none; display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 8px 20px; cursor: pointer; user-select: none; }
  .division-head::-webkit-details-marker, .stage-head::-webkit-details-marker { display: none; }
  .division-head { padding: 12px 16px; border-radius: 11px; transition: background-color .15s; }
  .division-head:hover { background: light-dark(#f8f8fa, #1e1e26); }
  .division[open] > .division-head { border-bottom: 1px solid var(--line); border-end-start-radius: 0; border-end-end-radius: 0; }
  .division-title, .stage-title { display: inline-flex; align-items: center; gap: 8px; }
  .division-title { font-size: 16px; font-weight: 600; }
  .stage-title { font-size: 14.5px; font-weight: 600; }
  .division-title::before, .stage-title::before { content: ''; inline-size: 0.9em; block-size: 0.9em; flex-shrink: 0; background-color: var(--muted); mask: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 16 16'%3E%3Cpath d='M3.5 5.5L8 10l4.5-4.5' fill='none' stroke='black' stroke-width='1.8' stroke-linecap='round' stroke-linejoin='round'/%3E%3C/svg%3E") no-repeat center / contain; rotate: -90deg; }
  .division[open] > .division-head .division-title::before,
  .stage[open] > .stage-head .stage-title::before { rotate: 0deg; background-color: var(--accent); }
  @media (prefers-reduced-motion: no-preference) {
    .division-title::before, .stage-title::before { transition: rotate .18s ease, background-color .18s ease; }
    .division::details-content, .stage::details-content { transition: block-size .24s ease, content-visibility .24s ease allow-discrete, display .24s ease allow-discrete; }
  }
  .division::details-content, .stage::details-content { interpolate-size: allow-keywords; overflow: clip; contain: layout; }
  .division:not([open])::details-content, .stage:not([open])::details-content { block-size: 0; }
  .division-body { padding: 8px 16px 14px; display: flex; flex-direction: column; gap: 12px; }
  .stage { scroll-margin-top: 72px; }
  .stage + .stage { padding-top: 6px; border-top: 1px dashed var(--line); }
  .stage-head { padding: 6px 6px 8px; border-radius: 8px; transition: background-color .15s; }
  .stage-head:hover { background: light-dark(#f8f8fa, #1e1e26); }
  .stage[open] > .stage-head { border-bottom: 1px solid var(--line); border-end-start-radius: 0; border-end-end-radius: 0; }
  .credit-avatar { width: 15px; height: 15px; border-radius: 50%; object-fit: cover; vertical-align: -3px; margin-inline-end: 4px; }
  .work-credit { font-size: 11px; color: var(--muted); }
  .edition-credit { display: inline-block; margin-inline-start: 8px; font-size: 11px; color: var(--muted); }
  .roadmap-acknowledgements { margin-top: 40px; padding-top: 18px; border-top: 1px solid var(--line); }
  .roadmap-acknowledgements h2 { font-size: 15px; font-weight: 600; margin: 0 0 6px; }
  .roadmap-acknowledgements p { margin: 0; color: var(--muted); font-size: 13px; }
  .stage-order { color: var(--muted); font-variant-numeric: tabular-nums; font-weight: 400; font-size: 12px; }
  .stage-meta { display: flex; align-items: center; gap: 10px; font-size: 12px; color: var(--muted); font-variant-numeric: tabular-nums; }
  .mini-track { display: inline-flex; width: 64px; height: 4px; border-radius: 999px; background: light-dark(#ececed, #2e2e35); overflow: hidden; }

  .table-wrapper { container-type: inline-size; max-inline-size: 100%; overflow-x: auto; }
  table { width: 100%; border-collapse: collapse; }
  thead th { text-align: start; font-size: 11px; font-weight: 500; color: var(--muted); padding: 10px 12px 6px 0; }
  tbody { border-bottom: 1px solid var(--line); }
  tbody th, tbody td { text-align: start; vertical-align: top; padding: 8px 12px 8px 0; font-weight: 400; }
  tbody th { width: 22%; }
  .work-title { display: block; font-family: var(--char-font); font-size: 16px; }
  .stage { scroll-margin-top: 72px; }
  .stage-books-link { font-size: 12px; color: var(--accent); text-decoration: none; white-space: nowrap; }
  .stage-books-link:hover { text-decoration: underline; }
  .roadmap-work { scroll-margin-top: 72px; }
  .roadmap-work:target { background: var(--accent-light); }
  .work-books-link { color: inherit; text-decoration: underline; text-decoration-color: var(--line); text-underline-offset: 3px; }
  .work-books-link:hover { color: var(--accent); text-decoration-color: currentColor; }
  .ext-scan { margin-inline-start: 4px; color: var(--muted); text-decoration: none !important; font-size: 12px; }
  .ext-scan:hover { color: var(--accent); }
  tbody th small { display: block; color: var(--muted); font-size: 12px; margin-top: 2px; }
  .work-volumes { font-variant-numeric: tabular-nums; }
  .work-desc { margin: 5px 0 0; font-family: var(--ui-font, inherit); font-size: 11.5px; line-height: 1.45; color: var(--muted); }
  .edition { font-family: var(--char-font); font-size: 14px; }
  .edition-volumes { display: inline-block; margin-inline-start: 6px; padding: 0 5px; border-radius: 4px; background: light-dark(#f2f2f5, #25252d); color: var(--muted); font-family: var(--ui-font, inherit); font-size: 11px; font-variant-numeric: tabular-nums; vertical-align: 1px; }
  .edition-part { display: inline-block; margin-inline-start: 6px; padding: 0 5px; border-radius: 4px; background: var(--accent-light); color: var(--accent); font-family: var(--ui-font, inherit); font-size: 11px; font-variant-numeric: tabular-nums; vertical-align: 1px; }
  .edition-link { display: inline-block; margin-inline-start: 6px; padding: 1px 6px; border: 1px solid var(--line); border-radius: 4px; background: var(--surface); color: var(--muted); font-size: 11px; line-height: 1.35; text-decoration: none; vertical-align: 1px; white-space: nowrap; }
  .edition-link:hover { border-color: var(--accent); color: var(--accent); background: var(--accent-light); text-decoration: none; }
  .edition-iiif { display: inline-block; margin-inline-start: 6px; padding: 1px 5px; border: 1px solid var(--line); border-radius: 4px; background: var(--surface); color: var(--muted); font-family: ui-monospace, SFMono-Regular, Consolas, monospace; font-size: 10px; font-weight: 600; line-height: 1.3; text-decoration: none; vertical-align: 1px; white-space: nowrap; }
  .edition-iiif:hover { border-color: var(--accent); color: var(--accent); background: var(--accent-light); text-decoration: none; }
  .edition-brief { margin: 3px 0 0; font-family: var(--ui-font, inherit); font-size: 11.5px; line-height: 1.45; color: var(--muted); }
  .edition-note { margin: 3px 0 0; font-family: var(--ui-font, inherit); font-size: 11.5px; line-height: 1.45; color: var(--muted); white-space: pre-line; overflow-wrap: anywhere; }
  .edition-note-links { display: flex; flex-wrap: wrap; gap: 4px; margin: 3px 0 0; }
  .edition-note-links .edition-link { margin-inline-start: 0; }
  .edition a { text-decoration: underline; text-decoration-color: var(--line); text-underline-offset: 3px; }
  .edition a:hover { text-decoration-color: currentColor; }
  .holder { width: 22%; color: var(--muted); }
  .num-col { text-align: end; white-space: nowrap; font-variant-numeric: tabular-nums; }
  .edition-stats { width: 13%; }
  .edition-stats strong { display: block; font-weight: 500; font-size: 13px; }
  .edition-stats small { display: block; color: var(--muted); font-size: 11px; }
  .volumes-toggle { display: inline-flex; align-items: center; gap: 2px; padding: 0 4px; margin: 0 -4px; border: 0; border-radius: 4px; background: transparent; color: var(--accent); font: inherit; cursor: pointer; text-decoration: underline; text-decoration-color: color-mix(in srgb, var(--accent) 40%, transparent); text-underline-offset: 2px; transition: background-color .15s; }
  .volumes-toggle:hover, .volumes-toggle.open { background: var(--accent-light); text-decoration: none; }
  .volumes-caret { font-size: 10px; line-height: 1; }
  .volume-list { display: flex; flex-wrap: wrap; gap: 5px; margin-top: 8px; font-family: var(--ui-font, inherit); }
  .vol-chip { display: inline-flex; align-items: baseline; gap: 5px; padding: 2px 7px; border-radius: 6px; border: 1px solid var(--line); background: light-dark(#fafafb, #1e1e24); color: var(--ink); font-size: 11px; line-height: 1.4; text-decoration: none !important; font-variant-numeric: tabular-nums; transition: border-color .15s, background-color .15s, color .15s; }
  .vol-chip:hover { border-color: var(--accent); background: var(--accent-light); color: var(--accent); }
  .vol-chip.empty { border-style: dashed; color: var(--muted); opacity: .7; }
  .vol-label { font-family: var(--char-font); font-size: 12px; }
  .vol-meta { color: var(--muted); font-size: 10px; }
  .vol-chip:hover .vol-meta { color: var(--accent); }
  .vol-more { display: inline-flex; align-items: center; padding: 2px 6px; font-size: 11px; color: var(--accent); text-decoration: none !important; }
  .vol-more:hover { text-decoration: underline !important; }
  .vol-loading { font-size: 11px; color: var(--muted); }
  .dash { color: var(--muted); }
  .open { color: var(--muted); }
  tbody td:last-child { width: 1%; white-space: nowrap; padding-right: 0; }
  .status-cell { display: inline-flex; align-items: center; gap: 8px; }
  .status { display: inline-flex; align-items: center; gap: 6px; font-size: 12px; white-space: nowrap; }
  .status::before { content: ''; width: 8px; height: 8px; border-radius: 50%; border: 1.5px solid var(--muted); box-sizing: border-box; }
  .status[data-status='underway']::before { border-color: var(--accent); background: linear-gradient(90deg, var(--accent) 50%, transparent 50%); }
  .status[data-status='published']::before { border-color: var(--accent); background: var(--accent); }
  .status[data-status='planned'] { color: var(--muted); }
  .vote-btn { display: inline-flex; align-items: center; justify-content: center; gap: 4px; min-width: 28px; min-height: 24px; padding: 0 7px; border-radius: 999px; border: 1px solid var(--line); background: transparent; color: var(--muted); font: inherit; font-size: 11px; line-height: 1; font-variant-numeric: tabular-nums; cursor: pointer; transition: border-color .15s, color .15s, background-color .15s; }
  .vote-btn:hover { border-color: var(--accent); color: var(--accent); }
  .vote-btn.voted { border-color: var(--accent); background: var(--accent-light); color: var(--accent); font-weight: 600; }
  .vote-btn:disabled { opacity: .6; cursor: progress; }
  .vote-arrow { font-size: 8px; line-height: 1; }

  @container (width < 700px) {
    thead { display: none; }
    table, tbody, tr, tbody th, tbody td { display: block; width: auto; }
    tbody { padding: 10px 0; }
    tbody th { padding: 0 0 6px; }
    tbody tr + tr { margin-top: 10px; }
    tbody td { padding: 0; }
    tbody td:last-child { width: auto; margin-top: 2px; }
    .holder { width: auto; font-size: 12px; }
    .num-col { text-align: start; }
    .edition-stats { width: auto; margin-top: 2px; }
    .edition-stats strong, .edition-stats small { display: inline; }
    .edition-stats small { margin-inline-start: 6px; }
    .edition-stats::before { content: attr(data-label) ': '; color: var(--muted); font-size: 11px; }
  }
  @media (max-width: 700px) {
    .roadmap { padding: 16px 16px 48px; }
  }
</style>
