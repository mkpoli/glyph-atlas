<script>
  /**
   * Advanced filter bar for `/books`: inline multi-select typeface/script style pills (楷書・行書・草書・宋體…),
   * viewport-aware native popovers for tags, production medium, and century/period, and a page-availability toggle.
   */
  import { t, formatNumber } from '../lib/i18n.svelte.js'
  import { dateLabel } from '../lib/dating.js'
  import { KNOWN_BOOK_TAGS, groupBookTags, parsePeriodKey } from '../lib/bookFilters.js'

  let {
    availableStyles = [],
    availableProductions = [],
    availablePeriods = [],
    availableTags = [],
    hasPageToggle = false,
    styleCounts = {},
    productionCounts = {},
    periodCounts = {},
    tagCounts = {},
    styles = [],
    productions = [],
    periods = [],
    tags = [],
    pagesOnly = false,
    hasActive = false,
    onstyles = () => {},
    onproductions = () => {},
    onperiods = () => {},
    ontags = () => {},
    onpages = () => {},
    onreset = () => {},
  } = $props()

  const tagPanelId = 'books-tag-panel'
  const productionPanelId = 'books-production-panel'
  const periodPanelId = 'books-period-panel'

  const styleLabel = kind => t(`style.kind.${kind}`)
  const productionLabel = kind => t(`production.kind.${kind.replaceAll('/', '_')}`)
  const tagLabel = id => KNOWN_BOOK_TAGS.has(id) ? t(`books.tag.${id}`) : id
  const periodLabel = key => {
    if (key === 'undated') return t('date.noYear')
    const parsed = parsePeriodKey(key)
    return parsed ? dateLabel(parsed) : key
  }

  function toggleIn(list, value, order) {
    if (list.includes(value)) return list.filter(v => v !== value)
    const next = [...list, value]
    if (!order) return next
    const rank = new Map(order.map((k, i) => [k, i]))
    return next.sort((a, b) => (rank.get(a) ?? 999) - (rank.get(b) ?? 999))
  }

  const tagSummary = $derived(
    tags.length === 1 ? tagLabel(tags[0])
      : tags.length > 1 ? formatNumber(tags.length) : '',
  )
  const tagGroups = $derived(groupBookTags(availableTags))
  const productionSummary = $derived(
    productions.length === 1 ? productionLabel(productions[0])
      : productions.length > 1 ? formatNumber(productions.length) : '',
  )
  const periodSummary = $derived(
    periods.length === 1 ? periodLabel(periods[0])
      : periods.length > 1 ? formatNumber(periods.length) : '',
  )
  const showTags = $derived(availableTags.length > 0 || tags.length > 0)
  const showProduction = $derived(availableProductions.length > 1 || productions.length > 0)
  const showPeriod = $derived(availablePeriods.length > 1 || periods.length > 0)
  const showBar = $derived(availableStyles.length > 0 || showTags || showProduction || showPeriod || hasPageToggle || hasActive)
</script>

{#if showBar}
  <div class="books-filters" role="region" aria-label={t('books.filter.label')}>
    {#if availableStyles.length > 0}
      <div class="filter-group filter-styles" role="group" aria-label={t('style.label')}>
        <span class="filter-label" aria-hidden="true">{t('style.label')}</span>
        <div class="filter-pills">
          {#each availableStyles as kind (kind)}
            {@const active = styles.includes(kind)}
            {@const count = styleCounts[kind] ?? 0}
            <button
              type="button"
              class="filter-pill"
              aria-pressed={active}
              onclick={() => onstyles(toggleIn(styles, kind, availableStyles))}
            >
              <span>{styleLabel(kind)}</span>
              <small>{formatNumber(count)}</small>
            </button>
          {/each}
        </div>
      </div>
    {/if}

    {#if showTags || showProduction || showPeriod || hasPageToggle || pagesOnly || hasActive}
      <div class="filter-secondary">
        {#if showTags}
          <div class="facet-wrap">
            <button
              type="button"
              class="facet-trigger tag-trigger"
              class:active={tags.length > 0}
              popovertarget={tagPanelId}
            >
              <span>{t('books.tags.label')}</span>
              {#if tagSummary}<strong class="facet-badge">{tagSummary}</strong>{/if}
              <span class="facet-caret" aria-hidden="true">▾</span>
            </button>
            <div id={tagPanelId} popover="auto" class="facet-panel tag-panel">
              <div class="facet-list" role="group" aria-label={t('books.tags.label')}>
                {#each tagGroups as group (group.key)}
                  <div class="facet-group-head">{t(`books.tagGroup.${group.key}`)}</div>
                  {#each group.tags as tag (tag)}
                    {@const checked = tags.includes(tag)}
                    {@const count = tagCounts[tag] ?? 0}
                    <label class="facet-option" class:checked class:empty-opt={!checked && count === 0}>
                      <input
                        type="checkbox"
                        {checked}
                        onchange={() => ontags(toggleIn(tags, tag, availableTags))}
                      />
                      <span class="facet-option-name">{tagLabel(tag)}</span>
                      <small>{formatNumber(count)}</small>
                    </label>
                  {/each}
                {/each}
              </div>
              {#if tags.length > 0}
                <div class="facet-footer">
                  <button type="button" class="facet-clear" onclick={() => ontags([])}>{t('common.reset')}</button>
                </div>
              {/if}
            </div>
          </div>
        {/if}

        {#if showProduction}
          <div class="facet-wrap">
            <button
              type="button"
              class="facet-trigger production-trigger"
              class:active={productions.length > 0}
              popovertarget={productionPanelId}
            >
              <span>{t('quiz.material.label')}</span>
              {#if productionSummary}<strong class="facet-badge">{productionSummary}</strong>{/if}
              <span class="facet-caret" aria-hidden="true">▾</span>
            </button>
            <div id={productionPanelId} popover="auto" class="facet-panel production-panel">
              <div class="facet-list" role="group" aria-label={t('quiz.material.label')}>
                {#each availableProductions as kind (kind)}
                  {@const checked = productions.includes(kind)}
                  <label class="facet-option" class:checked>
                    <input
                      type="checkbox"
                      {checked}
                      onchange={() => onproductions(toggleIn(productions, kind, availableProductions))}
                    />
                    <span class="facet-option-name">{productionLabel(kind)}</span>
                    <small>{formatNumber(productionCounts[kind] ?? 0)}</small>
                  </label>
                {/each}
              </div>
              {#if productions.length > 0}
                <div class="facet-footer">
                  <button type="button" class="facet-clear" onclick={() => onproductions([])}>{t('common.reset')}</button>
                </div>
              {/if}
            </div>
          </div>
        {/if}

        {#if showPeriod}
          <div class="facet-wrap">
            <button
              type="button"
              class="facet-trigger period-trigger"
              class:active={periods.length > 0}
              popovertarget={periodPanelId}
            >
              <span>{t('period.label')}</span>
              {#if periodSummary}<strong class="facet-badge">{periodSummary}</strong>{/if}
              <span class="facet-caret" aria-hidden="true">▾</span>
            </button>
            <div id={periodPanelId} popover="auto" class="facet-panel period-panel">
              <div class="facet-list" role="group" aria-label={t('period.label')}>
                {#each availablePeriods as key (key)}
                  {@const checked = periods.includes(key)}
                  <label class="facet-option" class:checked>
                    <input
                      type="checkbox"
                      {checked}
                      onchange={() => onperiods(toggleIn(periods, key, availablePeriods))}
                    />
                    <span class="facet-option-name">{periodLabel(key)}</span>
                    <small>{formatNumber(periodCounts[key] ?? 0)}</small>
                  </label>
                {/each}
              </div>
              {#if periods.length > 0}
                <div class="facet-footer">
                  <button type="button" class="facet-clear" onclick={() => onperiods([])}>{t('common.reset')}</button>
                </div>
              {/if}
            </div>
          </div>
        {/if}

        {#if hasPageToggle || pagesOnly}
          <button
            type="button"
            class="filter-pill"
            aria-pressed={pagesOnly}
            onclick={() => onpages(!pagesOnly)}
          >
            <span>{t('books.filter.pages')}</span>
          </button>
        {/if}

        {#if hasActive}
          <button type="button" class="filter-reset" onclick={onreset}>{t('common.reset')}</button>
        {/if}
      </div>
    {/if}

    {#if tags.length > 0}
      <div class="active-tags" role="group" aria-label={t('books.tags.label')}>
        {#each tags as tag (tag)}
          <button
            type="button"
            class="active-tag-chip"
            aria-label={`${t('common.reset')}: ${tagLabel(tag)}`}
            onclick={() => ontags(tags.filter(v => v !== tag))}
          >
            <span>{tagLabel(tag)}</span>
            <span class="active-tag-x" aria-hidden="true">×</span>
          </button>
        {/each}
      </div>
    {/if}
  </div>
{/if}

<style>
  .books-filters {
    display: flex;
    flex-direction: column;
    gap: 8px;
    padding-top: 2px;
  }

  .filter-group {
    display: flex;
    align-items: center;
    gap: 8px;
    flex-wrap: wrap;
  }

  .filter-label {
    font-size: 11px;
    color: var(--muted);
    white-space: nowrap;
    flex-shrink: 0;
  }

  .filter-pills {
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
  }

  .filter-pill {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    min-block-size: 28px;
    padding: 4px 10px;
    border: 1px solid var(--line);
    border-radius: 999px;
    background: var(--surface);
    color: var(--ink-soft);
    font: inherit;
    font-size: 12px;
    line-height: 1.2;
    cursor: pointer;
    white-space: nowrap;
  }

  .filter-pill small {
    font-size: 11px;
    color: var(--muted);
    font-variant-numeric: tabular-nums;
  }

  @media (hover: hover) {
    .filter-pill:hover {
      border-color: var(--accent);
      background: var(--accent-light);
      color: var(--accent);
    }
  }

  .filter-pill[aria-pressed='true'] {
    border-color: var(--accent);
    background: var(--accent-light);
    color: var(--accent);
    font-weight: 500;
  }

  .filter-pill[aria-pressed='true'] small {
    color: var(--accent);
  }

  .filter-pill:focus-visible,
  .facet-trigger:focus-visible,
  .filter-reset:focus-visible {
    outline: 3px solid var(--focus-ring);
    outline-offset: 2px;
  }

  .filter-secondary {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 8px;
  }

  .facet-wrap {
    display: inline-flex;
  }

  .facet-trigger {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    min-block-size: 28px;
    padding: 4px 10px;
    border: 1px solid var(--line);
    border-radius: 6px;
    background: var(--surface);
    color: var(--ink-soft);
    font: inherit;
    font-size: 12px;
    line-height: 1.2;
    cursor: pointer;
    white-space: nowrap;
  }

  .tag-trigger {
    anchor-name: --books-tag-trigger;
  }

  .production-trigger {
    anchor-name: --books-production-trigger;
  }

  .period-trigger {
    anchor-name: --books-period-trigger;
  }

  @media (hover: hover) {
    .facet-trigger:hover {
      border-color: var(--line-strong);
      color: var(--ink);
    }
  }

  .facet-trigger.active {
    border-color: var(--accent);
    background: var(--accent-light);
    color: var(--accent);
  }

  .facet-badge {
    font-size: 11px;
    font-weight: 600;
    font-variant-numeric: tabular-nums;
  }

  .facet-caret {
    font-size: 10px;
    color: var(--muted);
  }

  .facet-trigger.active .facet-caret {
    color: var(--accent);
  }

  .facet-panel {
    min-width: 14em;
    max-width: min(22em, calc(100vw - 24px));
    max-height: min(60vh, 24em);
    overflow-y: auto;
    padding: 6px;
    border: 1px solid var(--line);
    border-radius: 9px;
    background: var(--surface);
    color: var(--ink);
    box-shadow: 0 12px 30px var(--shadow-menu);
    font-size: 12px;
  }

  .tag-panel {
    max-height: min(74vh, 34em);
  }

  @supports (position-area: block-end) {
    .facet-panel {
      inset: auto;
      margin: 4px 0 0;
      position-area: block-end span-inline-end;
      position-try-fallbacks: flip-block, flip-inline, flip-block flip-inline;
    }

    .tag-panel {
      position-anchor: --books-tag-trigger;
    }

    .production-panel {
      position-anchor: --books-production-trigger;
    }

    .period-panel {
      position-anchor: --books-period-trigger;
    }
  }

  .facet-list {
    display: flex;
    flex-direction: column;
    gap: 2px;
  }

  .facet-option {
    display: flex;
    align-items: center;
    gap: 8px;
    padding: 6px 8px;
    border-radius: 5px;
    color: var(--ink);
    cursor: pointer;
    user-select: none;
  }

  @media (hover: hover) {
    .facet-option:hover {
      background: var(--accent-hover);
      color: var(--accent);
    }
  }

  .facet-option.checked {
    font-weight: 500;
  }

  .facet-option.empty-opt {
    opacity: 0.55;
  }

  .facet-group-head {
    padding: 6px 8px 2px;
    font-size: 10px;
    font-weight: 600;
    letter-spacing: 0.04em;
    color: var(--muted);
    text-transform: uppercase;
  }

  .facet-group-head:first-child {
    padding-top: 2px;
  }

  .active-tags {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 6px;
  }

  .active-tag-chip {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    min-block-size: 24px;
    padding: 2px 9px;
    border: 1px solid var(--accent);
    border-radius: 999px;
    background: var(--accent-light);
    color: var(--accent);
    font: inherit;
    font-size: 11px;
    font-weight: 500;
    line-height: 1.2;
    cursor: pointer;
    white-space: nowrap;
  }

  .active-tag-chip:focus-visible {
    outline: 3px solid var(--focus-ring);
    outline-offset: 2px;
  }

  .active-tag-x {
    font-size: 12px;
    line-height: 1;
    opacity: 0.75;
  }

  .facet-option input[type='checkbox'] {
    accent-color: var(--accent-solid);
    margin: 0;
    cursor: inherit;
    flex-shrink: 0;
  }

  .facet-option-name {
    flex: 1;
    min-width: 0;
  }

  .facet-option small {
    font-size: 11px;
    color: var(--muted);
    font-variant-numeric: tabular-nums;
  }

  .facet-footer {
    margin-top: 6px;
    padding-top: 6px;
    border-top: 1px solid var(--line);
    display: flex;
    justify-content: flex-end;
  }

  .facet-clear,
  .filter-reset {
    border: 0;
    background: transparent;
    padding: 4px 8px;
    border-radius: 5px;
    font: inherit;
    font-size: 11px;
    color: var(--accent);
    cursor: pointer;
  }

  @media (hover: hover) {
    .facet-clear:hover,
    .filter-reset:hover {
      background: var(--accent-hover);
    }
  }

  @media (pointer: coarse) {
    .filter-pill,
    .facet-trigger {
      min-block-size: 36px;
    }
  }
</style>
