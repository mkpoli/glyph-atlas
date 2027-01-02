<script>
  import { untrack } from 'svelte'
  import Glyph from '../components/Glyph.svelte'
  import ReferenceGlyph from '../components/ReferenceGlyph.svelte'
  import ViewSwitch from '../components/ViewSwitch.svelte'
  import { labelParts, labelSize } from '$worker/graphemeLabel.ts'
  import { catalogue, graphemeCounts, number, shuffleSeed } from '../lib/client.js'
  import { characterAddress, graphemeAddress } from '../lib/addresses.js'
  import { codesOf } from '../lib/graphemeGroups.js'
  import { writtenLabel } from '../lib/identity.js'
  import { candidates, occurrences } from '../lib/layers.js'
  import {
    LENGTH_PRESETS,
    PER_OPTIONS,
    SAMPLE_CROP_LIMIT,
    SCRIPT_GROUPS,
    SORTS,
    buildGraphemePage,
    graphemeListHref,
    pageWindow,
    pickNextSeed,
    sampleRandomCrops,
    sortOrderAfterChange,
    toggleScriptGroupParam,
  } from '../lib/graphemeList.js'
  import { localize, t } from '../lib/i18n.svelte.js'

  const MEMBER_PREVIEW = 24
  const SAMPLE_POOL = 16

  let { params, initial = null } = $props()
  let counts = $state.raw(null)
  let loading = $state(false)
  let error = $state('')
  let expanded = $state({})
  let openRows = $state({})
  let cropSamples = $state({})
  const sampleSeq = new Map()

  const shown = $derived(counts ? buildGraphemePage(counts, params) : initial)
  const slots = $derived(shown ? pageWindow(shown.page, shown.pages) : [])
  const basePath = $derived(localize('/graphemes'))

  const href = (patch = {}) => graphemeListHref(basePath, { ...params, ...patch })
  const groupHref = group => localize(group.alone ? characterAddress(group.key) : graphemeAddress(group.key, group.char))
  const memberHref = label => localize(characterAddress(codesOf(label)))
  const cropHref = item => localize('/crop/' + encodeURIComponent(item.id))
  const glyphs = group => (group.alone ? 1 : labelSize(group.char))

  function lengthLabel(preset) {
    if (preset === 'all') return t('explore.filter.all')
    if (preset === '2-') return '2+'
    if (preset === '10-') return '10+'
    if (preset === '5-9') return '5–9'
    return preset
  }

  function toggleExpanded(key) {
    expanded = { ...expanded, [key]: !expanded[key] }
  }

  async function loadSamples(group, { reshuffle = false } = {}) {
    const key = group.key
    const existing = cropSamples[key]
    if (!reshuffle && (existing?.status === 'ready' || existing?.status === 'loading')) return
    const seed = pickNextSeed(existing?.seed ?? null, shuffleSeed)
    const seq = (sampleSeq.get(key) ?? 0) + 1
    sampleSeq.set(key, seq)
    cropSamples = {
      ...cropSamples,
      [key]: { status: 'loading', items: existing?.items ?? [], seed, error: '' },
    }
    try {
      let picked = []
      if (group.local === undefined || group.local > 0) {
        const res = await catalogue({ grapheme: key, limit: SAMPLE_POOL, seed })
        picked = sampleRandomCrops(res?.items ?? [], SAMPLE_CROP_LIMIT)
        if (!picked.length) {
          const fallback = await occurrences(key, {
            expand: group.alone ? 'none' : 'grapheme',
            limit: SAMPLE_POOL * 2,
          })
          picked = sampleRandomCrops(fallback?.items ?? [], SAMPLE_CROP_LIMIT, { shuffle: true })
        }
      }
      if (picked.length < SAMPLE_CROP_LIMIT && (group.corpus ?? 0) > 0) {
        const scope = group.alone ? 'character' : 'grapheme'
        const leads = picked.length
          ? await candidates(key, SAMPLE_POOL * 2, null, { scope }).catch(() => null)
          : await candidates(key, SAMPLE_POOL * 2, null, { scope })
        const corpusItems = (leads?.glyph_items ?? []).map(item => ({
          ...item,
          label: writtenLabel(item),
          origin: 'corpus',
        }))
        const corpusPicked = sampleRandomCrops(corpusItems, SAMPLE_CROP_LIMIT, { shuffle: true })
        picked = sampleRandomCrops([...picked, ...corpusPicked], SAMPLE_CROP_LIMIT)
      }
      if (sampleSeq.get(key) !== seq) return
      cropSamples = {
        ...cropSamples,
        [key]: { status: 'ready', items: picked, seed, error: '' },
      }
    } catch (failure) {
      if (sampleSeq.get(key) !== seq) return
      cropSamples = {
        ...cropSamples,
        [key]: {
          status: 'error',
          items: existing?.items ?? [],
          seed,
          error: failure?.message || t('graphemes.cropsLoadError'),
        },
      }
    }
  }

  function onRowToggle(group, isOpen) {
    const key = group.key
    if (Boolean(openRows[key]) !== isOpen) {
      openRows = { ...openRows, [key]: isOpen }
    }
    if (isOpen) loadSamples(group)
  }

  async function loadCounts() {
    loading = true
    error = ''
    try {
      counts = await graphemeCounts()
    } catch (failure) {
      error = failure?.message || t('graphemes.loadError')
    } finally {
      loading = false
    }
  }

  $effect(() => {
    if (initial) {
      error = ''
      return
    }
    if (!counts && !untrack(() => loading || error)) {
      untrack(() => loadCounts())
    }
  })
</script>

<section class="explore graphemes-page">
  <header class="graphemes-head">
    <div class="graphemes-head-top">
      <div>
        <p class="overline">{t('graphemes.overline')}</p>
        <h1>{t('graphemes.title')}</h1>
      </div>
      <ViewSwitch active="graphemes" label={t('nav.forms')} items={[{ id: 'forms', path: '/forms', label: t('nav.forms') }, { id: 'graphemes', path: '/graphemes', label: t('graphemes.title') }]} />
    </div>
    {#if shown}
      <p class="graphemes-summary">
        {#if shown.total > 0}
          {t('graphemes.showing', {
            start: number(shown.start),
            end: number(shown.end),
            total: number(shown.total),
          })}
        {:else}
          {t('graphemes.empty')}
        {/if}
        <span class="meta-divider">·</span>
        <a class="quiet-link" href={localize('/hierarchy')}>{t('hierarchy.title')} →</a>
      </p>
    {/if}
  </header>

  <div class="graphemes-toolbar">
    <nav class="filter-tabs" aria-label={t('explore.filter.label')}>
      {#each SCRIPT_GROUPS as group (group)}
        {@const active = group === 'all' ? params.group === 'all' : params.group !== 'all' && params.group.split(',').includes(group)}
        <a
          class="filter-tab"
          class:active
          aria-current={active ? 'true' : undefined}
          href={href({ group: toggleScriptGroupParam(params.group, group), page: 1 })}
        >{t(`explore.filter.${group}`)}</a>
      {/each}
    </nav>

    <div class="graphemes-controls">
      <nav class="length-pills" aria-label={t('graphemes.length.aria')}>
        {#each LENGTH_PRESETS as preset (preset)}
          {@const count = shown?.lengthCounts?.[preset]}
          <a
            class="length-pill"
            class:active={params.length === preset}
            class:empty-bucket={count === 0 && params.length !== preset}
            aria-current={params.length === preset ? 'true' : undefined}
            href={href({ length: preset, page: 1 })}
          >
            <span>{lengthLabel(preset)}</span>
            {#if count !== undefined}<small>{number(count)}</small>{/if}
          </a>
        {/each}
      </nav>

      <div class="graphemes-right-controls">
        <nav class="sort-toggle" aria-label={t('graphemes.sort.aria')}>
          {#each SORTS as option (option)}
            <a
              class:active={params.sort === option}
              aria-current={params.sort === option ? 'true' : undefined}
              href={href({ sort: option, order: sortOrderAfterChange(params.sort, option, params.order), page: 1 })}
            >{t(`graphemes.sort.${option}`)}</a>
          {/each}
        </nav>

        {#if params.sort !== 'code'}
          <a
            class="order-toggle"
            href={href({ order: params.order === 'desc' ? 'asc' : 'desc', page: 1 })}
            aria-label={t(params.order === 'desc' ? 'graphemes.order.switchAsc' : 'graphemes.order.switchDesc')}
          >
            <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
              {#if params.order === 'desc'}
                <path d="M8 3v10M4.5 9.5 8 13l3.5-3.5" />
              {:else}
                <path d="M8 13V3M4.5 6.5 8 3l3.5 3.5" />
              {/if}
            </svg>
            <span>{t(params.order === 'desc' ? 'graphemes.order.desc' : 'graphemes.order.asc')}</span>
          </a>
        {/if}

        <nav class="per-toggle" aria-label={t('graphemes.perPage.aria')}>
          {#each PER_OPTIONS as option (option)}
            <a
              class:active={params.per === option}
              aria-current={params.per === option ? 'true' : undefined}
              href={href({ per: option, page: 1 })}
            >{option}</a>
          {/each}
        </nav>
      </div>
    </div>
  </div>

  {#if error}
    <div class="error-message" role="alert">
      {error}
      <button type="button" onclick={loadCounts}>{t('common.retry')}</button>
    </div>
  {/if}

  {#if loading && !shown}
    <p class="find-count" role="status">{t('history.loading')}</p>
  {:else if shown && shown.items.length === 0}
    <div class="empty">
      <span class="empty-mark" aria-hidden="true">∅</span>
      <h2>{t('graphemes.empty')}</h2>
    </div>
  {:else if shown}
    {#if shown.pages > 1}
      <nav class="pager pager-top" aria-label={t('graphemes.pagination.topAria')}>
        <span class="pager-status">
          {t('graphemes.pageOf', { page: number(shown.page), pages: number(shown.pages) })}
        </span>
        <div class="pager-step">
          {#if shown.page > 1}
            <a class="pager-link" rel="prev" href={href({ page: shown.page - 1 })}>{t('graphemes.prev')}</a>
          {:else}
            <span class="pager-link disabled" aria-disabled="true">{t('graphemes.prev')}</span>
          {/if}
          {#if shown.page < shown.pages}
            <a class="pager-link" rel="next" href={href({ page: shown.page + 1 })}>{t('graphemes.next')}</a>
          {:else}
            <span class="pager-link disabled" aria-disabled="true">{t('graphemes.next')}</span>
          {/if}
        </div>
      </nav>
    {/if}

    <ol class="grapheme-rows" role="list" start={shown.start}>
      {#each shown.items as group (group.key)}
        {@const parts = group.alone ? { text: group.char, simplified: '' } : labelParts(group.char)}
        {@const isExpanded = Boolean(expanded[group.key])}
        {@const isOpen = Boolean(openRows[group.key])}
        {@const sample = cropSamples[group.key]}
        {@const shownMembers = isExpanded ? group.members : group.members.slice(0, MEMBER_PREVIEW)}
        {@const hiddenCount = group.members.length - shownMembers.length}
        {@const skeletonCount = Math.min(Math.max(group.count || 1, 1), SAMPLE_CROP_LIMIT)}
        <li class="grapheme-row">
          <details
            class="row-details"
            open={isOpen}
            ontoggle={event => onRowToggle(group, event.currentTarget.open)}
          >
            <summary class="row-summary">
              <span class="row-identity">
                <a
                  class="row-grapheme"
                  class:pair={glyphs(group) === 2}
                  class:trio={glyphs(group) === 3}
                  href={groupHref(group)}
                >
                  <ReferenceGlyph char={parts.text} simplified={parts.simplified} size="lg" />
                  <span class="row-meta">
                    <code>{group.key}</code>
                    <span class="row-metrics">
                      <span class="length-badge" class:multi={group.members.length > 1}>
                        {t('explore.grapheme.forms', { count: group.members.length })}
                      </span>
                      <span class="crop-count">
                        {t('graphemes.crops', { count: group.count })}
                      </span>
                    </span>
                  </span>
                </a>
              </span>

              <span class="member-chips">
                {#each shownMembers as member (member.label)}
                  <a class="member-chip" href={memberHref(member.label)}>
                    <ReferenceGlyph char={member.label} size="sm" />
                    {#if member.count > 0}<small>{number(member.count)}</small>{/if}
                  </a>
                {/each}
                {#if hiddenCount > 0}
                  <button
                    type="button"
                    class="member-more"
                    aria-expanded="false"
                    onclick={event => { event.preventDefault(); event.stopPropagation(); toggleExpanded(group.key) }}
                  >+{number(hiddenCount)}</button>
                {:else if isExpanded && group.members.length > MEMBER_PREVIEW}
                  <button
                    type="button"
                    class="member-more"
                    aria-expanded="true"
                    onclick={event => { event.preventDefault(); event.stopPropagation(); toggleExpanded(group.key) }}
                  >{t('graphemes.showLess')}</button>
                {/if}
              </span>
            </summary>

            {#if isOpen || sample}
              <div class="row-crops">
                <div class="row-crops-bar">
                  {#if group.count > 1}
                    <button
                      type="button"
                      class="crops-shuffle"
                      disabled={sample?.status === 'loading'}
                      onclick={() => loadSamples(group, { reshuffle: true })}
                    >
                      <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                        <path d="M2 5h2.5c1.5 0 2.5 6 4.5 6H14" />
                        <path d="M11.5 8.5 14 11l-2.5 2.5" />
                        <path d="M2 11h2.5c.8 0 1.4-.9 2-2" />
                        <path d="M8.8 5.8c.5-.5 1-.8 1.7-.8H14" />
                        <path d="M11.5 2.5 14 5l-2.5 2.5" />
                      </svg>
                      <span>{t('explore.shuffle')}</span>
                    </button>
                  {/if}
                  <a class="crops-all" href={groupHref(group)}>{t('graphemes.viewAll')} →</a>
                </div>

                {#if sample?.status === 'error' && !sample.items.length}
                  <div class="crops-error" role="alert">
                    <span>{sample.error}</span>
                    <button type="button" onclick={() => loadSamples(group, { reshuffle: true })}>{t('common.retry')}</button>
                  </div>
                {:else if !sample || (sample.status === 'loading' && !sample.items.length)}
                  <ul class="crop-picks" role="list" aria-busy="true">
                    {#each Array.from({ length: skeletonCount }, (_, idx) => idx) as idx (idx)}
                      <li class="crop-pick-skeleton" aria-hidden="true"></li>
                    {/each}
                  </ul>
                {:else if sample.items.length > 0}
                  <ul
                    class="crop-picks"
                    class:shuffling={sample.status === 'loading'}
                    role="list"
                    aria-label={t('graphemes.cropsAria')}
                  >
                    {#each sample.items as item (item.id)}
                      <li>
                        <a
                          class="crop-pick"
                          href={cropHref(item)}
                          aria-label={t('character.glyph.alt', { label: item.label || group.char })}
                        >
                          <Glyph {item} alt="" class="crop-pick-img" />
                          {#if group.members.length > 1 && item.label}
                            <span class="crop-pick-label" lang="ja">{item.label}</span>
                          {/if}
                        </a>
                      </li>
                    {/each}
                  </ul>
                {:else}
                  <p class="crops-empty">{t('graphemes.cropsEmpty')}</p>
                {/if}
              </div>
            {/if}
          </details>
        </li>
      {/each}
    </ol>

    {#if shown.pages > 1}
      <nav class="pager pager-bottom" aria-label={t('graphemes.pagination.aria')}>
        {#if shown.page > 1}
          <a class="pager-link" rel="prev" href={href({ page: shown.page - 1 })}>{t('graphemes.prev')}</a>
        {:else}
          <span class="pager-link disabled" aria-disabled="true">{t('graphemes.prev')}</span>
        {/if}

        <ul class="pager-pages" role="list">
          {#each slots as slot, i (`${slot}-${i}`)}
            {#if slot === '…'}
              <li class="pager-gap" aria-hidden="true">…</li>
            {:else if slot === shown.page}
              <li><span class="pager-num current" aria-current="page">{number(slot)}</span></li>
            {:else}
              <li><a class="pager-num" href={href({ page: slot })}>{number(slot)}</a></li>
            {/if}
          {/each}
        </ul>

        {#if shown.page < shown.pages}
          <a class="pager-link" rel="next" href={href({ page: shown.page + 1 })}>{t('graphemes.next')}</a>
        {:else}
          <span class="pager-link disabled" aria-disabled="true">{t('graphemes.next')}</span>
        {/if}
      </nav>
    {/if}
  {/if}
</section>

<style>
  .graphemes-page {
    padding-bottom: 48px;
  }

  .graphemes-head {
    display: flex;
    flex-direction: column;
    gap: 6px;
    padding-bottom: 16px;
  }

  .graphemes-head-top {
    display: flex;
    flex-wrap: wrap;
    align-items: flex-end;
    justify-content: space-between;
    gap: 12px 20px;
  }

  .graphemes-head h1 {
    font-size: var(--ga-text-2xl, 25px);
    font-weight: 500;
    letter-spacing: -0.6px;
  }

  .graphemes-summary {
    font-size: var(--ga-text-md, 12px);
    color: var(--muted);
    font-variant-numeric: tabular-nums;
  }

  .graphemes-toolbar {
    display: flex;
    flex-direction: column;
    gap: 12px;
    border-top: 1px solid var(--line);
    border-bottom: 1px solid var(--line);
    padding: 14px 0;
    margin-bottom: 16px;
  }

  .filter-tabs {
    display: flex;
    flex-wrap: wrap;
    gap: 4px;
  }

  .filter-tab {
    display: inline-flex;
    align-items: center;
    min-height: 32px;
    padding: 6px 12px;
    border-radius: 5px;
    font-size: 12px;
    color: var(--muted);
    white-space: nowrap;
    transition: background 0.14s, color 0.14s;
  }

  .filter-tab:hover {
    color: var(--ink);
    background: var(--surface-subtle);
  }

  .filter-tab.active {
    background: var(--surface-selected);
    color: var(--ink);
    font-weight: 500;
  }

  .graphemes-controls {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 10px 16px;
  }

  .length-pills {
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
  }

  .length-pill {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    min-height: 30px;
    padding: 4px 10px;
    border: 1px solid var(--line);
    border-radius: 6px;
    background: var(--surface);
    font-size: 12px;
    color: var(--ink);
    white-space: nowrap;
    font-variant-numeric: tabular-nums;
    transition: border-color 0.14s, background 0.14s, color 0.14s;
  }

  .length-pill small {
    font-size: 10px;
    color: var(--muted);
  }

  .length-pill:hover {
    border-color: var(--line-strong);
  }

  .length-pill.active {
    border-color: var(--accent);
    background: var(--accent-light);
    color: var(--accent);
    font-weight: 500;
  }

  .length-pill.active small {
    color: var(--accent);
  }

  .length-pill.empty-bucket {
    color: var(--muted);
    background: var(--surface-subtle);
  }

  .graphemes-right-controls {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 10px;
    margin-left: auto;
  }

  .sort-toggle {
    display: inline-flex;
    gap: 2px;
    border: 1px solid var(--line);
    border-radius: 6px;
    padding: 2px;
    background: var(--surface);
  }

  .sort-toggle a {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    min-height: 24px;
    padding: 2px 8px;
    border-radius: 4px;
    font-size: 12px;
    color: var(--muted);
    white-space: nowrap;
  }

  .sort-toggle a:hover {
    color: var(--ink);
  }

  .sort-toggle a.active {
    background: var(--surface-selected);
    color: var(--ink);
    font-weight: 500;
  }

  .order-toggle {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    min-height: 30px;
    padding: 4px 10px;
    border: 1px solid var(--line);
    border-radius: 6px;
    background: var(--surface);
    font-size: 12px;
    color: var(--ink);
    white-space: nowrap;
  }

  .order-toggle:hover {
    border-color: var(--line-strong);
  }

  .order-toggle svg {
    width: 14px;
    height: 14px;
    color: var(--muted);
    flex-shrink: 0;
  }

  .per-toggle {
    display: inline-flex;
    gap: 2px;
    border: 1px solid var(--line);
    border-radius: 6px;
    padding: 2px;
    background: var(--surface);
    font-variant-numeric: tabular-nums;
  }

  .per-toggle a {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    min-width: 30px;
    min-height: 24px;
    padding: 2px 7px;
    border-radius: 4px;
    font-size: 11px;
    color: var(--muted);
  }

  .per-toggle a:hover {
    color: var(--ink);
  }

  .per-toggle a.active {
    background: var(--surface-selected);
    color: var(--ink);
    font-weight: 500;
  }

  .grapheme-rows {
    list-style: none;
    margin: 0;
    padding: 0;
    display: flex;
    flex-direction: column;
    gap: 8px;
  }

  .grapheme-row {
    border: 1px solid var(--line);
    border-radius: 8px;
    background: var(--surface);
    transition: border-color 0.14s;
  }

  .grapheme-row:has(> .row-details[open]) {
    border-color: var(--line-strong);
  }

  .row-details {
    display: block;
  }

  .row-details::details-content {
    interpolate-size: allow-keywords;
    overflow: clip;
    contain: layout;
  }

  .row-details:not([open])::details-content {
    block-size: 0;
  }

  @media (prefers-reduced-motion: no-preference) {
    .row-details::details-content {
      transition: block-size, content-visibility, display;
      transition-duration: 0.22s;
      transition-timing-function: ease-in-out;
      transition-behavior: allow-discrete;
    }
  }

  .row-summary {
    list-style: none;
    display: grid;
    grid-template-columns: minmax(196px, 240px) minmax(0, 1fr) 16px;
    align-items: center;
    gap: 12px 16px;
    padding: 12px 16px;
    border-radius: 8px;
    cursor: pointer;
    user-select: none;
    transition: background 0.14s;
  }

  .row-summary::-webkit-details-marker {
    display: none;
  }

  .row-summary:hover {
    background: var(--surface-subtle);
  }

  .row-summary::after {
    content: "";
    inline-size: 14px;
    block-size: 14px;
    justify-self: end;
    flex-shrink: 0;
    background-color: var(--muted);
    mask: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 16 16'%3E%3Cpath fill='none' stroke='%23000' stroke-width='1.8' stroke-linecap='round' stroke-linejoin='round' d='M4 6l4 4 4-4'/%3E%3C/svg%3E") no-repeat center / contain;
    rotate: 0deg;
  }

  .row-details[open] > .row-summary::after {
    rotate: 180deg;
    background-color: var(--accent);
  }

  @media (prefers-reduced-motion: no-preference) {
    .row-summary::after {
      transition: rotate 0.2s, background-color 0.14s;
    }
  }

  .row-summary:hover::after {
    background-color: var(--ink);
  }

  .row-details[open] > .row-summary {
    border-radius: 8px 8px 0 0;
  }

  .row-identity {
    min-width: 0;
  }

  .row-grapheme {
    display: flex;
    align-items: center;
    gap: 12px;
    min-width: 0;
    border-radius: 6px;
  }

  .row-grapheme:hover code {
    color: var(--accent);
  }

  .row-grapheme.pair :global(.reference-glyph span) {
    font-size: 24px;
  }

  .row-grapheme.trio :global(.reference-glyph span) {
    font-size: 18px;
  }

  .row-meta {
    display: flex;
    flex-direction: column;
    gap: 4px;
    min-width: 0;
  }

  .row-meta code {
    font-family: var(--ga-font-mono, "GenZui Sans", ui-monospace, monospace);
    font-size: 11px;
    color: var(--muted);
    transition: color 0.14s;
  }

  .row-metrics {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 6px 8px;
    font-variant-numeric: tabular-nums;
  }

  .length-badge {
    display: inline-flex;
    align-items: center;
    padding: 2px 7px;
    border-radius: 4px;
    background: var(--surface-badge);
    color: var(--muted);
    font-size: 11px;
    font-weight: 500;
    white-space: nowrap;
  }

  .length-badge.multi {
    background: var(--accent-light);
    color: var(--accent);
  }

  .crop-count {
    font-size: 11px;
    color: var(--muted);
    white-space: nowrap;
  }

  .member-chips {
    list-style: none;
    margin: 0;
    padding: 0;
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
    align-items: center;
  }

  .member-chip {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    min-height: 32px;
    padding: 4px 8px;
    border: 1px solid var(--line);
    border-radius: 6px;
    background: var(--surface-subtle);
    font-variant-numeric: tabular-nums;
    transition: border-color 0.14s, background 0.14s, color 0.14s;
  }

  .member-chip:hover,
  .member-chip:focus-visible {
    border-color: var(--accent);
    background: var(--accent-light);
    color: var(--accent);
  }

  .member-chip small {
    font-size: 10px;
    color: var(--muted);
  }

  .member-chip:hover small,
  .member-chip:focus-visible small {
    color: var(--accent);
  }

  .member-more {
    min-height: 32px;
    padding: 4px 10px;
    border: 1px dashed var(--line-strong);
    border-radius: 6px;
    background: transparent;
    color: var(--accent);
    font-size: 11px;
    font-weight: 500;
    font-variant-numeric: tabular-nums;
  }

  .member-more:hover {
    background: var(--accent-light);
    border-color: var(--accent);
  }

  .row-crops {
    display: flex;
    flex-direction: column;
    gap: 10px;
    padding: 12px 16px 14px;
    border-top: 1px solid var(--line);
    background: var(--surface-subtle);
    border-radius: 0 0 8px 8px;
  }

  .row-crops-bar {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
  }

  .crops-shuffle {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    min-height: 28px;
    padding: 3px 9px;
    border: 1px solid var(--line);
    border-radius: 5px;
    background: var(--surface);
    color: var(--ink);
    font-size: 11px;
    font-weight: 500;
    transition: border-color 0.14s, color 0.14s, background 0.14s;
  }

  .crops-shuffle:hover:not(:disabled) {
    border-color: var(--line-strong);
    color: var(--accent);
  }

  .crops-shuffle:disabled {
    opacity: 0.55;
    cursor: default;
  }

  .crops-shuffle svg {
    width: 13px;
    height: 13px;
    color: var(--muted);
    flex-shrink: 0;
  }

  .crops-shuffle:hover:not(:disabled) svg {
    color: var(--accent);
  }

  .crops-all {
    margin-left: auto;
    font-size: 11px;
    font-weight: 500;
    color: var(--muted);
    white-space: nowrap;
    transition: color 0.14s;
  }

  .crops-all:hover,
  .crops-all:focus-visible {
    color: var(--accent);
  }

  .crop-picks {
    list-style: none;
    margin: 0;
    padding: 0;
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(68px, 76px));
    gap: 8px;
    transition: opacity 0.16s;
  }

  .crop-picks.shuffling {
    opacity: 0.5;
  }

  .crop-pick {
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 4px;
    padding: 5px;
    border: 1px solid var(--line);
    border-radius: 6px;
    background: var(--surface);
    color: inherit;
    text-decoration: none;
    transition: border-color 0.14s, background 0.14s;
  }

  .crop-pick:hover,
  .crop-pick:focus-visible {
    border-color: var(--accent);
    background: var(--accent-light);
  }

  .crop-pick :global(.crop-pick-img) {
    width: 58px;
    height: 58px;
    border-radius: 4px;
    flex: none;
  }

  .crop-pick-label {
    font-size: 12px;
    line-height: 1.1;
    color: var(--muted);
  }

  .crop-pick:hover .crop-pick-label,
  .crop-pick:focus-visible .crop-pick-label {
    color: var(--accent);
  }

  .crop-pick-skeleton {
    height: 70px;
    border-radius: 6px;
    border: 1px solid var(--line);
    background: var(--surface-disabled, var(--surface));
  }

  .crops-empty {
    margin: 0;
    font-size: 12px;
    color: var(--muted);
  }

  .crops-error {
    display: flex;
    align-items: center;
    gap: 10px;
    font-size: 12px;
    color: var(--muted);
  }

  .crops-error button {
    min-height: 28px;
    padding: 3px 9px;
    border: 1px solid var(--line);
    border-radius: 5px;
    background: var(--surface);
    color: var(--ink);
    font-size: 11px;
  }

  .pager {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    font-variant-numeric: tabular-nums;
  }

  .pager-top {
    margin-bottom: 12px;
  }

  .pager-status {
    font-size: 12px;
    color: var(--muted);
  }

  .pager-step {
    display: flex;
    gap: 6px;
  }

  .pager-bottom {
    margin-top: 20px;
    padding-top: 16px;
    border-top: 1px solid var(--line);
    flex-wrap: wrap;
  }

  .pager-pages {
    list-style: none;
    margin: 0;
    padding: 0;
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: center;
    gap: 4px;
  }

  .pager-link,
  .pager-num {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    min-width: 36px;
    min-height: 36px;
    padding: 0 10px;
    border: 1px solid var(--line);
    border-radius: 6px;
    background: var(--surface);
    font-size: 12px;
    color: var(--ink);
    transition: border-color 0.14s, background 0.14s, color 0.14s;
  }

  .pager-link:not(.disabled):hover,
  .pager-num:not(.current):hover {
    border-color: var(--line-strong);
    background: var(--surface-subtle);
  }

  .pager-num.current {
    border-color: var(--accent);
    background: var(--accent-light);
    color: var(--accent);
    font-weight: 600;
  }

  .pager-link.disabled {
    opacity: 0.45;
    cursor: default;
  }

  .pager-gap {
    padding: 0 4px;
    color: var(--muted);
    font-size: 12px;
  }

  @media (max-width: 760px) {
    .row-summary {
      grid-template-columns: minmax(0, 1fr) 16px;
      gap: 10px 12px;
      padding: 12px;
    }

    .row-summary::after {
      grid-column: 2;
      grid-row: 1;
    }

    .member-chips {
      grid-column: 1 / -1;
      grid-row: 2;
    }

    .row-crops {
      padding: 12px;
    }

    .graphemes-right-controls {
      margin-left: 0;
      width: 100%;
      justify-content: space-between;
    }
  }

  @media (pointer: coarse) {
    .filter-tab,
    .length-pill,
    .sort-toggle a,
    .order-toggle,
    .per-toggle a,
    .member-chip,
    .member-more,
    .crops-shuffle,
    .pager-link,
    .pager-num {
      min-height: 40px;
    }
  }
</style>
