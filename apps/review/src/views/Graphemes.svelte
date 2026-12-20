<script>
  import { untrack } from 'svelte'
  import ReferenceGlyph from '../components/ReferenceGlyph.svelte'
  import { labelParts, labelSize } from '$worker/graphemeLabel.ts'
  import { graphemeCounts, number } from '../lib/client.js'
  import { characterAddress, graphemeAddress } from '../lib/addresses.js'
  import { codesOf } from '../lib/graphemeGroups.js'
  import {
    LENGTH_PRESETS,
    PER_OPTIONS,
    SCRIPT_GROUPS,
    SORTS,
    buildGraphemePage,
    graphemeListHref,
    pageWindow,
    sortOrderAfterChange,
  } from '../lib/graphemeList.js'
  import { localize, t } from '../lib/i18n.svelte.js'

  const MEMBER_PREVIEW = 24

  let { params, initial = null } = $props()
  let counts = $state.raw(null)
  let loading = $state(false)
  let error = $state('')
  let expanded = $state({})

  const shown = $derived(counts ? buildGraphemePage(counts, params) : initial)
  const slots = $derived(shown ? pageWindow(shown.page, shown.pages) : [])
  const basePath = $derived(localize('/graphemes'))

  const href = (patch = {}) => graphemeListHref(basePath, { ...params, ...patch })
  const groupHref = group => localize(group.alone ? characterAddress(group.key) : graphemeAddress(group.key, group.char))
  const memberHref = label => localize(characterAddress(codesOf(label)))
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
    <p class="overline">{t('graphemes.overline')}</p>
    <h1>{t('graphemes.title')}</h1>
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
      </p>
    {/if}
  </header>

  <div class="graphemes-toolbar">
    <nav class="filter-tabs" aria-label={t('explore.filter.label')}>
      {#each SCRIPT_GROUPS as group (group)}
        <a
          class="filter-tab"
          class:active={params.group === group}
          aria-current={params.group === group ? 'true' : undefined}
          href={href({ group, page: 1 })}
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
        {@const shownMembers = isExpanded ? group.members : group.members.slice(0, MEMBER_PREVIEW)}
        {@const hiddenCount = group.members.length - shownMembers.length}
        <li class="grapheme-row">
          <div class="row-identity">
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
          </div>

          <ul class="member-chips" role="list">
            {#each shownMembers as member (member.label)}
              <li>
                <a class="member-chip" href={memberHref(member.label)}>
                  <ReferenceGlyph char={member.label} size="sm" />
                  {#if member.count > 0}<small>{number(member.count)}</small>{/if}
                </a>
              </li>
            {/each}
            {#if hiddenCount > 0}
              <li>
                <button
                  type="button"
                  class="member-more"
                  aria-expanded="false"
                  onclick={() => toggleExpanded(group.key)}
                >+{number(hiddenCount)}</button>
              </li>
            {:else if isExpanded && group.members.length > MEMBER_PREVIEW}
              <li>
                <button
                  type="button"
                  class="member-more"
                  aria-expanded="true"
                  onclick={() => toggleExpanded(group.key)}
                >{t('graphemes.showLess')}</button>
              </li>
            {/if}
          </ul>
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
    display: grid;
    grid-template-columns: minmax(196px, 240px) minmax(0, 1fr);
    align-items: start;
    gap: 12px 20px;
    padding: 12px 16px;
    border: 1px solid var(--line);
    border-radius: 8px;
    background: var(--surface);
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
    .grapheme-row {
      grid-template-columns: 1fr;
      gap: 10px;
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
    .pager-link,
    .pager-num {
      min-height: 40px;
    }
  }
</style>
