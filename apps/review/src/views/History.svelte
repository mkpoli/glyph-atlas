<script>
  import { onMount } from 'svelte'
  import { undoOutcome } from '../lib/undoOutcome.js'
  import { tileDate } from '../lib/dating.js'
  import { goto } from '$app/navigation'
  import { page } from '$app/state'
  import { history as fetchHistory, request, stored, remember, number } from '../lib/client.js'
  import { issues } from '../lib/issues.js'
  import ScriptText from '../components/ScriptText.svelte'
  import ScriptLine from '../components/ScriptLine.svelte'
  import { t, withText, formatDateTime, localize } from '../lib/i18n.svelte.js'
  import { formAddress, slug } from '../lib/addresses.js'
  import { groupRuns } from '../lib/historyGroups.js'
  import {
    actionLabel,
    claimDetail,
    decodeGraphemeKey,
    formDecisionLabel,
    formIssueLabel,
    isInternalId,
    itemGlyph,
    manualPageLabel,
    manualPageParts,
    predicateLabel,
  } from '../lib/historyClaims.js'
  import { holdsLegacyReviewer, sessionStarted } from '../lib/session.svelte.js'
  let { inspect } = $props()
  let items = $state([]), loading = $state(true), loadingMore = $state(false), error = $state('')
  let contributor = $state(null)
  let cursor = $state(null), hasMore = $state(true)
  // Read from this browser once the page runs in it, so the page rendered on the server matches.
  let onlyMine = $state(false)
  let characterFilter = $state('')
  let requestId = 0, closed = false, filterTimer
  // True while the load-more row is on screen or close to it: scrolling down loads the next page.
  let nearEnd = $state(false)
  function watchEnd(node) {
    const observer = new IntersectionObserver(entries => { nearEnd = entries.some(entry => entry.isIntersecting) },
      { rootMargin: '0px 0px 600px 0px' })
    observer.observe(node)
    return { destroy() { observer.disconnect(); nearEnd = false } }
  }
  const KINDS = ['reviews', 'written_forms', 'form_decisions', 'claims', 'rulings', 'documents', 'collations']
  const DOC_STATUSES = new Set(['planned', 'underway', 'published'])
  const docStatus = status => (DOC_STATUSES.has(status) ? t(`roadmap.status.${status}`) : status)
  const collationHref = item => {
    const params = new URLSearchParams({ tab: 'editions', view: 'collation' })
    if (item.work === 'pianhai') {
      params.set('work', 'pianhai')
    } else if (item.work && item.work.includes('|')) {
      const [left, right] = item.work.split('|')
      if (left && right) { params.set('left', left); params.set('right', right) }
    }
    if (item.pair) params.set('head', item.pair)
    return `${localize('/stemma')}?${params.toString()}`
  }
  const collationLabel = item => item.collation_label ? t(`stemma.collation.label.${item.collation_label}`) : t('ranking.kind.collations')
  const groupSummary = group => {
    if (kindFilter === 'documents') {
      return { plain: group.items.map(entry => entry.title).filter(Boolean).slice(0, 8).join(' · ') }
    }
    if (kindFilter === 'collations') {
      const labels = [...new Set(group.items.map(collationLabel).filter(Boolean))].slice(0, 6)
      return { plain: labels.join(' · ') }
    }
    const glyphs = group.items.map(entry => itemGlyph(entry)).filter(Boolean).slice(0, 40)
    if (glyphs.length) return { glyphs }
    const kinds = [...new Set(group.items.map(entry =>
      predicateLabel(entry.predicate, t)
      ?? formDecisionLabel(entry.decision, t)
      ?? actionLabel(entry.action, t)
    ).filter(Boolean))].slice(0, 6)
    return { plain: kinds.join(' · ') }
  }
  const readKind = () => {
    const raw = page.url.searchParams.get('kind')
    return KINDS.includes(raw) ? raw : 'reviews'
  }
  const kindFilter = $derived(readKind())
  const historyUrl = (nextUser, nextKind) => {
    const params = new URLSearchParams()
    if (nextUser) params.set('user', nextUser)
    if (nextKind && nextKind !== 'reviews') params.set('kind', nextKind)
    const qs = params.toString()
    return localize('/history') + (qs ? `?${qs}` : '')
  }
  async function load(append = false) {
    shownFor = `${userFilter}|${kindFilter}`
    const id = ++requestId
    if (append) loadingMore = true
    else { loading = true; items = []; cursor = null; hasMore = true }
    error = ''
    try {
      // A reviewer's run folds into one row, so a screen of rows can take hundreds of decisions; the
      // largest page the site serves fills it in fewer round trips.
      const wantSummary = !append && Boolean(userFilter || onlyMine)
      const result = await fetchHistory({
        limit: 100, before: append ? cursor : undefined,
        kind: kindFilter === 'reviews' ? undefined : kindFilter,
        mine: (onlyMine && !userFilter) || undefined, user: userFilter || undefined,
        label: kindFilter === 'reviews' ? (characterFilter.trim() || undefined) : undefined,
        summary: wantSummary ? '1' : undefined,
      })
      if (closed || id !== requestId) return
      items = append ? [...items, ...result.items] : result.items
      if (!append) contributor = wantSummary ? (result.contributor ?? null) : null
      cursor = result.next; hasMore = Boolean(result.next)
    } catch (e) { if (!closed && id === requestId) error = e.message }
    finally { if (!closed && id === requestId) { loading = false; loadingMore = false } }
  }
  // `?user=` narrows the history to one reviewer, as the admin page links to it; it takes the place of
  // "Only mine" while it is set.
  const userFilter = $derived(page.url.searchParams.get('user') ?? '')
  let shownFor = null
  $effect(() => { const wanted = `${userFilter}|${kindFilter}`; if (shownFor !== null && wanted !== shownFor) load() })
  const clearUser = () => goto(historyUrl('', kindFilter), { replaceState: true, noScroll: true, keepFocus: true })
  const chooseKind = next => {
    if (next === kindFilter) return
    goto(historyUrl(userFilter, next), { replaceState: true, noScroll: true, keepFocus: true })
  }
  const initial = name => [...(name || '?')][0].toUpperCase()
  function toggleMine() { onlyMine = !onlyMine; remember('atlas.history.onlyMine', onlyMine); load() }
  function seekCharacter(value) {
    characterFilter = value
    clearTimeout(filterTimer)
    filterTimer = setTimeout(() => load(), 250)
  }
  const hasIssueTitle = id => issues.some(issue => issue.id === id)
  /** What a row says was decided: a written-character correction names what it changed to, for
   * `ScriptLine` to colour; otherwise the issue that was reported, or the plain verdict. */
  function decisionText(item) {
    if (item.kind === 'undo') return t('history.decision.undo')
    if (item.kind === 'passed') return t('history.decision.passed', { count: item.passed })
    if (item.kind === 'manual') return t('pages.box.drawn')
    if (item.character) return withText('history.decision.wrongCharacter', 'character', { character: item.character })
    // A wrong-character review saved before characters were named on their own kept the typed text.
    if (item.issue === 'character' && item.text) return withText('history.decision.wrongCharacter', 'character', { character: item.text })
    if (item.issue === 'removed') return t('pages.box.removed')
    if (item.issue && hasIssueTitle(item.issue)) return t(`issue.${item.issue}.title`)
    if (item.verdict === 'match') return t('history.decision.match')
    if (item.verdict === 'unsure') return t('history.decision.unsure')
    return t('history.decision.reported')
  }
  // A batch correction's edits arrive together; they read as one row, undone together.
  const rows = $derived(items.reduce((list, item) => {
    const last = list.at(-1)
    if (item.batch && last?.batch === item.batch) last.items.push(item)
    else list.push({ id: item.id, batch: item.batch ?? null, items: [item] })
    return list
  }, []))
  // A run of three or more rows by one reviewer starts folded.
  const RUN = 3
  const groups = $derived(groupRuns(rows))
  let open = $state(new Set())
  const toggle = id => { const next = new Set(open); next.has(id) ? next.delete(id) : next.add(id); open = next }
  const span = group => {
    const newest = group.items[0].at, oldest = group.items.at(-1).at
    try { return `${formatDateTime(oldest)} – ${formatDateTime(newest, { date: false })}` } catch { return oldest }
  }
  let undoing = $state('')
  async function undoBatch(batch) {
    undoing = batch; error = ''
    try {
      const { refused } = undoOutcome(await request(`/atlas/corrections/${batch}/undo`, {}))
      await load()
      if (refused) error = t('review.undoRefused', { count: refused })
    }
    catch (e) { error = e.message }
    finally { undoing = '' }
  }
  function when(at) { try { return formatDateTime(at) } catch { return at } }
  $effect(() => { if (nearEnd && hasMore && !error && !loading && !loadingMore) load(true) })
  onMount(() => {
    onlyMine = stored('atlas.history.onlyMine', false)
    // A browser from before accounts reads its history once the session has claimed its old work, so
    // its own rows are counted as its own; every other browser asks at once.
    Promise.resolve(holdsLegacyReviewer() ? sessionStarted() : null).then(() => { if (!closed) load() })
    return () => { closed = true; clearTimeout(filterTimer) }
  })
</script>

<!-- A row's character in its script's colour, or a note that it has none. -->
{#snippet label(text)}{#if text}<ScriptText {text} />{:else}{t('history.noLabel')}{/if}{/snippet}

{#snippet reviewer(item)}
  {@const who = item.reviewer ?? { name: null, user: null, image: null, mine: false }}
  {@const name = who.name ?? t('history.reviewer.anonymous')}
  <span class="history-actor" class:mine={who.mine} class:unclaimed={!who.user} title={name}>
    <span class="avatar history-avatar" aria-hidden="true">{#if who.image}<img src={who.image} alt="" loading="lazy" referrerpolicy="no-referrer" />{:else}{who.name ? initial(who.name) : '?'}{/if}</span>
    <span class="history-name">{name}{#if who.mine}<small>{t('history.reviewer.you')}</small>{/if}</span>
  </span>
{/snippet}

{#snippet entries(list)}
      {#each list as row (row.id)}
        {#if row.batch && row.items.length > 1}
          {@const item = row.items[0]}
          <li class="history-batch">
            <div class="history-row">
              <span class="history-time">{when(item.at)}</span>
              {@render reviewer(item)}
              <span class="history-label">{@render label(item.character ?? item.label)}</span>
              <span class="history-decision"><ScriptLine line={withText('history.batch', 'character', { count: row.items.length, character: item.character ?? item.label ?? '' })} />
                <span class="history-batch-labels">{#each row.items.filter(entry => entry.label).slice(0, 12) as entry (entry.id)}<button class="history-batch-crop" onclick={() => inspect(entry.target)} aria-label={t('history.row.inspect', { label: entry.label })}><ScriptText text={entry.label} /></button>{/each}</span></span>
              {#if item.reviewer?.mine}<button class="quiet-link" disabled={undoing === row.batch} onclick={() => undoBatch(row.batch)}>{t('history.batch.undo')}</button>{/if}
            </div>
          </li>
        {:else}
          {#each row.items as item (item.id)}
            <li>
              {#if item.kind === 'passed'}
                <!-- A passed round names no single crop to open. -->
                <div class="history-row passed">
                  <span class="history-time">{when(item.at)}</span>
                  {@render reviewer(item)}
                  <span class="history-label">{@render label(item.label)}</span>
                  <span class="history-decision"><ScriptLine line={decisionText(item)} />{#if item.also && hasIssueTitle(item.also)} · {t(`issue.${item.also}.title`)}{/if}</span>
                </div>
              {:else if item.kind === 'manual' && item.page}
                {@const pageParts = manualPageParts(item, t)}
                {@const pageLabel = manualPageLabel(item, t)}
                <a class="history-row manual" href={`${localize(`/pages/${encodeURIComponent(item.page)}`)}${item.target ? `?crop=${encodeURIComponent(item.target)}` : ''}`}>
                  <span class="history-time">{when(item.at)}</span>
                  {@render reviewer(item)}
                  <span class="history-label">{@render label(item.label)}</span>
                  <span class="history-decision"><ScriptLine line={decisionText(item)} /></span>
                  {#if pageLabel}<span class="history-year history-page" title={pageLabel}>{#if pageParts.bookTitle}<span class="history-page-book">{pageParts.bookTitle}</span>{/if}{#if pageParts.bookTitle && pageParts.pageText}<span aria-hidden="true">·</span>{/if}{#if pageParts.pageText}<span class="history-page-num">{pageParts.pageText}</span>{/if}</span>{/if}
                </a>
              {:else if item.kind === 'claim'}
                {@const glyph = itemGlyph(item)}
                {@const pred = predicateLabel(item.predicate, t)}
                {@const detail = claimDetail(item, t)}
                {#if item.target}
                  <button class="history-row" onclick={() => inspect(item.target)} aria-label={t('history.row.inspect', { label: glyph ?? detail?.text ?? pred ?? '' })}>
                    <span class="history-time">{when(item.at)}</span>
                    {@render reviewer(item)}
                    <span class="history-label">{@render label(glyph)}</span>
                    <span class="history-decision">{pred}{#if detail} · {#if detail.from && detail.to}<ScriptText text={detail.from} /> → <ScriptText text={detail.to} />{:else if detail.asScript}<ScriptText text={detail.text} />{:else}{detail.text}{/if}{/if}</span>
                    {#if item.scope}<span class="history-year">{item.scope}</span>{/if}
                  </button>
                {:else}
                  <div class="history-row passed">
                    <span class="history-time">{when(item.at)}</span>
                    {@render reviewer(item)}
                    <span class="history-label">{@render label(glyph)}</span>
                    <span class="history-decision">{pred}{#if detail} · {#if detail.from && detail.to}<ScriptText text={detail.from} /> → <ScriptText text={detail.to} />{:else if detail.asScript}<ScriptText text={detail.text} />{:else}{detail.text}{/if}{/if}</span>
                  </div>
                {/if}
              {:else if item.kind === 'form_decision'}
                {@const glyph = itemGlyph(item)}
                {@const decision = formDecisionLabel(item.decision, t)}
                {@const formText = item.form && !isInternalId(item.form) ? decodeGraphemeKey(item.form) : null}
                {@const issueText = formIssueLabel(item.issue, hasIssueTitle, t)}
                <a class="history-row manual" href={item.form ? localize(formAddress(item.form, '', {}, formText ?? '')) : localize(`/forms/${slug(item.family ?? '')}`)}>
                  <span class="history-time">{when(item.at)}</span>
                  {@render reviewer(item)}
                  <span class="history-label">{@render label(glyph)}</span>
                  <span class="history-decision">{decision}{#if formText} · <ScriptText text={formText} />{/if}{#if issueText} · {issueText}{/if}{#if item.note} · {item.note}{/if}</span>
                </a>
              {:else if item.kind === 'ruling'}
                {@const glyph = itemGlyph(item)}
                {@const act = actionLabel(item.action, t)}
                {@const pred = predicateLabel(item.predicate, t)}
                {@const detail = claimDetail(item, t)}
                {#if item.target}
                  <button class="history-row" onclick={() => inspect(item.target)} aria-label={t('history.row.inspect', { label: glyph ?? detail?.text ?? act ?? '' })}>
                    <span class="history-time">{when(item.at)}</span>
                    {@render reviewer(item)}
                    <span class="history-label">{@render label(glyph)}</span>
                    <span class="history-decision">{act}{#if pred} · {pred}{/if}{#if detail} · {#if detail.from && detail.to}<ScriptText text={detail.from} /> → <ScriptText text={detail.to} />{:else if detail.asScript}<ScriptText text={detail.text} />{:else}{detail.text}{/if}{/if}{#if item.reason} · {item.reason}{/if}</span>
                  </button>
                {:else}
                  <div class="history-row passed">
                    <span class="history-time">{when(item.at)}</span>
                    {@render reviewer(item)}
                    <span class="history-label">{@render label(glyph)}</span>
                    <span class="history-decision">{act}{#if pred} · {pred}{/if}{#if detail} · {#if detail.from && detail.to}<ScriptText text={detail.from} /> → <ScriptText text={detail.to} />{:else if detail.asScript}<ScriptText text={detail.text} />{:else}{detail.text}{/if}{/if}{#if item.reason} · {item.reason}{/if}</span>
                  </div>
                {/if}
              {:else if item.kind === 'written_form'}
                {@const glyph = itemGlyph(item)}
                {@const formText = item.form && !isInternalId(item.form) ? decodeGraphemeKey(item.form) : null}
                <button class="history-row" onclick={() => inspect(item.target)} aria-label={t('history.row.inspect', { label: glyph ?? formText ?? '' })}>
                  <span class="history-time">{when(item.at)}</span>
                  {@render reviewer(item)}
                  <span class="history-label">{@render label(glyph)}</span>
                  <span class="history-decision">{t('ranking.kind.written_forms')}{#if formText} · <ScriptText text={formText} />{/if}</span>
                </button>
              {:else if item.kind === 'document'}
                <a class="history-row manual" href={item.source_key ? localize(`/books/${encodeURIComponent(item.source_key)}`) : localize('/roadmap')}>
                  <span class="history-time">{when(item.at)}</span>
                  {@render reviewer(item)}
                  <span class="history-decision">{item.title}{#if item.edition} · {item.edition}{/if}{#if item.holder} · {item.holder}{/if}</span>
                  {#if item.status}<span class="history-year">{docStatus(item.status)}</span>{/if}
                </a>
              {:else if item.kind === 'collation'}
                <a class="history-row manual" href={collationHref(item)}>
                  <span class="history-time">{when(item.at)}</span>
                  {@render reviewer(item)}
                  <span class="history-decision">{collationLabel(item)}{#if item.style} · {t('stemma.collation.style')}{/if}{#if item.wrong} · {t('stemma.collation.wrong')}{/if}</span>
                  {#if item.work}<span class="history-year">{item.work === 'pianhai' ? '篇海' : item.work.replace('|', ' × ')}</span>{/if}
                </a>
              {:else}
                <button class="history-row" class:undo={item.kind === 'undo'} onclick={() => inspect(item.target)}
                        aria-label={t('history.row.inspect', { label: item.label ?? item.target })}>
                  <span class="history-time">{when(item.at)}</span>
                  {@render reviewer(item)}
                  <span class="history-label">{@render label(item.label)}</span>
                  <span class="history-decision"><ScriptLine line={decisionText(item)} />{#if item.also && hasIssueTitle(item.also)} · {t(`issue.${item.also}.title`)}{/if}</span>
                  {#if tileDate(item)}<span class="history-year">{tileDate(item)}</span>{/if}
                </button>
              {/if}
            </li>
          {/each}
        {/if}
      {/each}
{/snippet}

<section class="explore history">
  <h1 class="visually-hidden">{t('history.heading')}</h1>
  <div class="collection-toolbar">
    <div class="filter-tabs" aria-label={t('history.onlyMine.aria')}>
      <button class:active={onlyMine && !userFilter} aria-pressed={onlyMine && !userFilter} disabled={Boolean(userFilter)} onclick={toggleMine}>{t('history.onlyMine')}</button>
    </div>
    <a class="quiet-link history-ranking" href={localize('/ranking')}>{t('ranking.title')} ↗</a>
    {#if kindFilter === 'reviews'}
      <input class="history-character-filter" type="text" lang="ja" value={characterFilter}
             oninput={e => seekCharacter(e.currentTarget.value)}
             placeholder={t('history.characterFilter.placeholder')} aria-label={t('history.characterFilter.aria')} />
    {/if}
  </div>
  <div class="history-kind-tabs" role="tablist" aria-label={t('history.heading')}>
    {#each KINDS as tab (tab)}
      {@const count = contributor?.counts?.[tab] ?? null}
      <button
        type="button"
        role="tab"
        aria-selected={kindFilter === tab}
        class:active={kindFilter === tab}
        class:zero={contributor && count === 0 && kindFilter !== tab}
        onclick={() => chooseKind(tab)}
      >{t(`ranking.kind.${tab}`)}{#if count > 0}<span class="tab-count">{number(count)}</span>{/if}</button>
    {/each}
  </div>
  {#if userFilter}
    {@const profile = contributor?.user === userFilter ? contributor : items.find(item => item.reviewer?.user === userFilter)?.reviewer}
    {@const userName = profile?.name ?? (loading ? '…' : userFilter.slice(0, 8))}
    <div class="history-by-user">
      {#if profile}{@render reviewer({ reviewer: profile })}{/if}
      <span>{kindFilter === 'reviews' ? t('history.byUser', { name: userName }) : `${userName} · ${t(`ranking.kind.${kindFilter}`)}`}</span>
      {#if contributor?.user === userFilter && contributor.place}<a class="history-rank-badge" href={localize('/ranking')} title={contributor.tied ? t('ranking.place.tied', { place: number(contributor.place) }) : undefined} aria-label={contributor.tied ? t('ranking.place.tied', { place: number(contributor.place) }) : undefined}>{contributor.tied ? `=#${number(contributor.place)}` : `#${number(contributor.place)}`}</a>{/if}
      {#if contributor?.user === userFilter && contributor.total > 0}<span class="history-total-pill">{t('ranking.total', { count: contributor.total })}</span>{/if}
      <a class="quiet-link" href={historyUrl('', kindFilter)} onclick={event => { event.preventDefault(); clearUser() }}>{t('history.byUser.clear')}</a>
    </div>
  {/if}
  {#if error}<div class="error-message" role="alert">{error}<button onclick={() => load()}>{t('common.retry')}</button></div>{/if}
  {#if loading && !items.length}
    <p class="find-count" role="status">{t('history.loading')}</p>
  {:else if !items.length}
    <div class="empty"><span class="empty-mark">∅</span><h2>{t('history.empty')}</h2></div>
  {:else}
    <ul class="history-list">
      {#each groups as group (group.id)}
        {#if group.items.length >= RUN}
          {@const first = group.items[0]}
          {@const summary = groupSummary(group)}
          <li class="history-group" class:open={open.has(group.id)}>
            <button class="history-row history-group-head" aria-expanded={open.has(group.id)} onclick={() => toggle(group.id)}>
              <span class="history-time">{span(group)}</span>
              {@render reviewer(first)}
              <span class="history-group-count">{kindFilter === 'reviews' ? t('history.group.count', { count: group.items.length }) : `${t(`ranking.kind.${kindFilter}`)} ×${group.items.length}`}</span>
              <span class="history-decision history-group-labels">{#if summary.glyphs}{#each summary.glyphs as text, i (i)}{#if i}{' '}{/if}<ScriptText {text} />{/each}{:else if summary.plain}{summary.plain}{/if}</span>
              <span class="history-group-toggle" aria-hidden="true">{open.has(group.id) ? '−' : '+'}</span>
            </button>
            {#if open.has(group.id)}<ul class="history-group-rows">{@render entries(group.rows)}</ul>{/if}
          </li>
        {:else}{@render entries(group.rows)}{/if}
      {/each}
    </ul>
    <div class="load-more-row" use:watchEnd>
      {#if loadingMore}<p class="find-count" role="status">{t('history.loading')}</p>
      {:else if !hasMore}<p class="find-count" role="status">{t('history.noMore')}</p>{/if}
    </div>
  {/if}
</section>

<style>
  .history { padding-bottom: 40px; }
  .history-character-filter { max-width: 220px; font-size: 13px; }
  .history-kind-tabs { display: flex; flex-wrap: wrap; gap: 6px; margin: 10px 0 12px; }
  .history-kind-tabs button { display: inline-flex; align-items: center; gap: 6px; font-size: 12px; padding: 5px 11px; border-radius: 999px; border: 1px solid var(--line); background: var(--surface); color: var(--muted); cursor: pointer; }
  .history-kind-tabs button.active { border-color: var(--accent); background: var(--accent-light); color: var(--accent); font-weight: 500; }
  .history-kind-tabs button.zero { opacity: .6; }
  .history-kind-tabs .tab-count { font-size: 11px; font-variant-numeric: tabular-nums; opacity: .82; }
  .history-rank-badge { font-size: 11px; font-weight: 600; font-variant-numeric: tabular-nums; padding: 2px 8px; border-radius: 999px; border: 1px solid var(--accent-light); background: var(--accent-hover); color: var(--accent); text-decoration: none; }
  .history-rank-badge:hover { text-decoration: underline; text-underline-offset: 2px; }
  .history-total-pill { font-size: 12px; color: var(--muted); font-variant-numeric: tabular-nums; }
  .history-ranking { order: 2; margin-left: auto; white-space: nowrap; }
  .history-list { list-style: none; margin: 0; padding: 0; border-top: 1px solid var(--line); }
  .history-list li { border-bottom: 1px solid var(--line); }
  .history-row {
    display: flex; align-items: center; gap: 20px; width: 100%; border: 0; border-radius: 0;
    background: transparent; padding: 14px 6px; font-size: 13px; text-align: left;
  }
  .history-row:hover { background: var(--surface-tile); }
  .history-row.undo .history-decision { color: var(--wrong); }
  .history-row.passed .history-decision { color: var(--muted); }
  .history-row.manual { color: inherit; text-decoration: none; }
  .history-row.manual .history-decision { color: var(--accent); }
  .history-year { margin-left: auto; flex: 0 0 auto; color: var(--muted); font-size: 11px; font-variant-numeric: tabular-nums; }
  .history-page { display: inline-flex; align-items: baseline; gap: 4px; max-width: 300px; min-width: 0; }
  .history-page-book { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .history-page-num { flex: 0 0 auto; white-space: nowrap; }
  .history-batch-labels { margin-left: 10px; color: var(--muted); display: inline-flex; flex-wrap: wrap; gap: 2px; }
  .history-batch-crop { border: 0; background: transparent; padding: 1px 4px; border-radius: 4px; color: inherit; font: inherit; }
  .history-batch-crop:hover { background: var(--accent-light); color: var(--accent); }
  .history-batch .quiet-link { flex: 0 0 auto; }
  .history-time { flex: 0 0 150px; color: var(--muted); font-size: 11px; font-variant-numeric: tabular-nums; }
  .history-actor { flex: 0 0 150px; display: flex; align-items: center; gap: 8px; min-width: 0; color: var(--ink-soft); font-size: 12px; }
  .history-actor.unclaimed { color: var(--muted); }
  .history-actor.unclaimed .history-avatar { background: var(--surface-badge); color: var(--muted); }
  .history-actor.mine .history-avatar { box-shadow: 0 0 0 2px var(--accent); }
  .history-avatar { width: 22px; height: 22px; font-size: 10px; }
  .history-name { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .history-name small { margin-left: 5px; font-size: 10px; color: var(--accent); }
  .history-by-user { display: flex; align-items: center; gap: 12px; padding: 12px 6px; font-size: 13px; }
  .history-by-user .history-actor { flex: 0 0 auto; }
  .history-by-user .history-name { display: none; }
  .history-label { flex: 0 0 40px; font-size: 20px; text-align: center; }
  .history-decision { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .history-group-head { font-weight: 500; }
  .history-group-count { flex: 0 0 auto; color: var(--ink); }
  .history-group-labels { color: var(--muted); font-weight: 400; }
  .history-group-toggle { flex: 0 0 18px; text-align: center; color: var(--muted); font-size: 16px; }
  .history-group.open > .history-group-head { background: var(--surface-tile); }
  .history-group-rows { list-style: none; margin: 0; padding: 0 0 0 18px; border-top: 1px solid var(--line); background: var(--surface-subtle); }
  .history-group-rows li:last-child { border-bottom: 0; }
  .load-more-row { display: flex; justify-content: center; padding: 22px 0; }
  @media (max-width: 700px) {
    .history-time { flex-basis: 90px; }
    .history-row { gap: 10px; }
    .history-actor { flex-basis: 22px; }
    .history-actor .history-name { display: none; }
  }
</style>
