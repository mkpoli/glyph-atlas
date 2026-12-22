<script>
  import { untrack } from 'svelte'
  import Seo from '../components/Seo.svelte'
  import SiteLinks from '../components/SiteLinks.svelte'
  import CharacterSearch from '../components/CharacterSearch.svelte'
  import ReferenceGlyph from '../components/ReferenceGlyph.svelte'
  import ScriptText from '../components/ScriptText.svelte'
  import Glyph from '../components/Glyph.svelte'
  import ImageStyleToggle from '../components/ImageStyleToggle.svelte'
  import ZiLink from '../components/ZiLink.svelte'
  import { t, localize, delocalize, formatNumber } from '../lib/i18n.svelte.js'
  import { galleryAddress, graphemeOf } from '../lib/addresses.js'
  import { chronologyAddress } from '../lib/chronology.js'
  import { rememberLastBrowse } from '../lib/cropReturn.js'
  import { rewriteAddress } from '../lib/listAddress.js'
  import { FINE_STYLES, parseStyleParam, toggleStyleParam } from '../lib/style.js'
  import { dateLabel } from '../lib/dating.js'
  import {
    COMPARE_PRESETS,
    compareAddress,
    compareRelation,
    mergedCrops,
    styleBreakdown,
    suggestCounterparts,
    totalCropCount,
  } from '../lib/compare.js'
  import { loadCompareSide, loadMoreCompareCrops } from '../lib/compareLoad.js'

  let {
    options,
    initialLeft = null,
    initialLeftError = '',
    initialRight = null,
    initialRightError = '',
    inspect,
    ink = 'original',
    onink = () => {},
  } = $props()

  let codeA = $state(untrack(() => options.a))
  let codeB = $state(untrack(() => options.b))
  let scope = $state(untrack(() => options.scope))
  let style = $state(untrack(() => options.style))
  let order = $state(untrack(() => options.order))

  let left = $state(untrack(() => initialLeft))
  let right = $state(untrack(() => initialRight))
  let leftError = $state(untrack(() => initialLeftError))
  let rightError = $state(untrack(() => initialRightError))
  let leftLoading = $state(false)
  let rightLoading = $state(false)
  let leftLoadingMore = $state(false)
  let rightLoadingMore = $state(false)

  let queryA = $state(untrack(() => initialLeft?.card?.char ?? ''))
  let queryB = $state(untrack(() => initialRight?.card?.char ?? ''))

  let reqA = 0
  let reqB = 0

  const chosenStyles = $derived(new Set(parseStyleParam(style)))
  const relation = $derived(compareRelation(left?.card, right?.card))
  const leftCrops = $derived(mergedCrops(left?.gallery))
  const rightCrops = $derived(mergedCrops(right?.gallery))
  const leftStyles = $derived(styleBreakdown(left?.gallery))
  const rightStyles = $derived(styleBreakdown(right?.gallery))
  const leftSuggestions = $derived(!left && right?.card ? suggestCounterparts(right.card) : [])
  const rightSuggestions = $derived(!right && left?.card ? suggestCounterparts(left.card) : [])

  const pageTitle = $derived.by(() => {
    const a = left?.card?.char
    const b = right?.card?.char
    if (a && b) return `${a} · ${b} · ${t('compare.title')}`
    if (a) return `${a} · ${t('compare.title')}`
    if (b) return `${b} · ${t('compare.title')}`
    return t('compare.title')
  })

  const canonicalPath = $derived(compareAddress(codeA, codeB, { scope, style, order }))

  function syncUrl() {
    const target = localize(compareAddress(codeA, codeB, { scope, style, order }))
    rewriteAddress(target, {})
    rememberLastBrowse(target, p => delocalize(p).path)
  }

  async function fetchSide(which, codePoint) {
    const isLeft = which === 'a'
    const id = isLeft ? ++reqA : ++reqB
    if (!codePoint) {
      if (isLeft) { left = null; leftError = ''; leftLoading = false }
      else { right = null; rightError = ''; rightLoading = false }
      return
    }
    if (isLeft) { leftLoading = true; leftError = '' }
    else { rightLoading = true; rightError = '' }
    try {
      const loaded = await loadCompareSide(codePoint, { scope, style, order })
      if ((isLeft ? reqA : reqB) !== id) return
      if (isLeft) { left = loaded; queryA = loaded?.card?.char ?? '' }
      else { right = loaded; queryB = loaded?.card?.char ?? '' }
    } catch (e) {
      if ((isLeft ? reqA : reqB) !== id) return
      if (isLeft) { left = null; leftError = e.message || t('layers.readError') }
      else { right = null; rightError = e.message || t('layers.readError') }
    } finally {
      if ((isLeft ? reqA : reqB) === id) {
        if (isLeft) leftLoading = false
        else rightLoading = false
      }
    }
  }

  function pickSide(which, item) {
    const cp = item?.code_point ?? ''
    if (which === 'a') {
      codeA = cp
      queryA = item?.char ?? ''
    } else {
      codeB = cp
      queryB = item?.char ?? ''
    }
    syncUrl()
    fetchSide(which, cp)
  }

  function clearSide(which) {
    if (which === 'a') {
      codeA = ''
      queryA = ''
      left = null
      leftError = ''
    } else {
      codeB = ''
      queryB = ''
      right = null
      rightError = ''
    }
    syncUrl()
  }

  function swapSides() {
    ;[codeA, codeB] = [codeB, codeA]
    ;[queryA, queryB] = [queryB, queryA]
    ;[left, right] = [right, left]
    ;[leftError, rightError] = [rightError, leftError]
    syncUrl()
  }

  function pickPreset(preset) {
    codeA = preset.a
    codeB = preset.b
    queryA = preset.aChar
    queryB = preset.bChar
    syncUrl()
    fetchSide('a', codeA)
    fetchSide('b', codeB)
  }

  function updateFilters(change) {
    if ('scope' in change) scope = change.scope
    if ('style' in change) style = change.style
    if ('order' in change) order = change.order
    syncUrl()
    if (codeA) fetchSide('a', codeA)
    if (codeB) fetchSide('b', codeB)
  }

  async function loadMore(which) {
    const isLeft = which === 'a'
    const current = isLeft ? left : right
    if (!current || (isLeft ? leftLoadingMore : rightLoadingMore)) return
    const id = isLeft ? reqA : reqB
    if (isLeft) leftLoadingMore = true
    else rightLoadingMore = true
    try {
      const updated = await loadMoreCompareCrops(current, { scope, style, order })
      if ((isLeft ? reqA : reqB) !== id) return
      if (isLeft) left = updated
      else right = updated
    } catch {
      /* keep existing crops on load-more failure */
    } finally {
      if (isLeft) leftLoadingMore = false
      else rightLoadingMore = false
    }
  }

  function cropMeta(item) {
    const work = typeof item.source === 'string' ? item.source : item.source?.title ?? ''
    const date = item.dating?.witness ? dateLabel(item.dating.witness) : ''
    return [work, date].filter(Boolean).join(' · ')
  }

  function openCrop(item, queue, which) {
    inspect(item.id, queue, (_id, result) => {
      if (result) fetchSide(which, which === 'a' ? codeA : codeB)
    })
  }

  const scriptName = script => script ? t(`script.${script === 'han' ? 'kanji' : script}`) : ''
</script>

{#snippet sidePanel(which, side, crops, styles, loading, loadingMore, errorMsg, suggestions)}
  {@const card = side?.card}
  {@const gallery = side?.gallery}
  {@const grapheme = card ? graphemeOf(card) : null}
  {@const total = totalCropCount(gallery)}
  {@const hasMore = Boolean(gallery?.localAfter || gallery?.corpusAfter)}

  <section class="compare-column" aria-busy={loading} aria-label={which === 'a' ? t('compare.slot.first') : t('compare.slot.second')}>
    {#if errorMsg}
      <div class="error-message" role="alert">
        <span>{errorMsg}</span>
        <button onclick={() => fetchSide(which, which === 'a' ? codeA : codeB)}>{t('common.retry')}</button>
      </div>
    {:else if loading && !side}
      <div class="compare-card compare-skeleton" aria-hidden="true">
        <div class="shimmer skeleton-head"></div>
        <div class="compare-grid">
          {#each Array(8) as _, i (i)}<div class="glyph-skeleton compare-tile-skeleton"></div>{/each}
        </div>
      </div>
    {:else if side && card}
      <article class="compare-card" class:reloading={loading}>
        <header class="card-head">
          <div class="card-glyph-box">
            <ReferenceGlyph char={card.char} code_point={card.code_point} script={card.script} size="lg" />
          </div>
          <div class="card-identity">
            <div class="card-title-row">
              <h2><ScriptText text={card.char} script={card.script} /></h2>
              <code class="card-cp">{card.code_point}</code>
              {#if card.script}<span class="meta-chip">{scriptName(card.script)}</span>{/if}
              <ZiLink character={card.char} compact />
              <button class="clear-side" type="button" onclick={() => clearSide(which)} aria-label={t('compare.clear')} title={t('compare.clear')}>×</button>
            </div>
            <div class="card-links">
              <a class="quiet-link" href={localize(galleryAddress(card, scope || 'none', { style, order }))}>{t('chronology.gallery')} →</a>
              {#if card.code_point}
                <a class="quiet-link" href={localize(chronologyAddress(card.code_point, { scope }))}>{t('nav.chronology')} →</a>
              {/if}
              {#if grapheme?.code_point && grapheme.code_point !== card.code_point}
                <span class="grapheme-note">{t('compare.graphemeHead')}: <a class="quiet-link" href={localize(galleryAddress(card, 'grapheme'))}><ScriptText text={grapheme.char} /></a></span>
              {/if}
            </div>
          </div>
        </header>

        <dl class="card-stats">
          <div class="stat-item">
            <dt>{t('compare.stat.crops')}</dt>
            <dd>{formatNumber(total)}</dd>
          </div>
          <div class="stat-item">
            <dt>{t('compare.stat.collection')}</dt>
            <dd>{formatNumber(gallery.total ?? gallery.local?.length ?? 0)}</dd>
          </div>
          <div class="stat-item">
            <dt>{t('compare.stat.corpus')}</dt>
            <dd>{formatNumber(gallery.corpusTotal ?? gallery.corpus?.length ?? 0)}</dd>
          </div>
          {#if grapheme?.members?.length > 1}
            <div class="stat-item">
              <dt>{t('compare.stat.forms')}</dt>
              <dd>{formatNumber(grapheme.members.length)}</dd>
            </div>
          {/if}
        </dl>

        {#if styles.entries.length}
          <div class="style-summary" aria-label={t('chronology.filter.style')}>
            <div class="style-bar">
              {#each styles.entries as entry (entry.style)}
                <span
                  class="style-seg style-{entry.style}"
                  style="flex-grow:{entry.count}"
                  title={`${t(`style.kind.${entry.style}`)}: ${formatNumber(entry.count)}`}
                ></span>
              {/each}
            </div>
            <div class="style-legend">
              {#each styles.entries.slice(0, 4) as entry (entry.style)}
                <span class="style-legend-item">
                  <i class="style-dot style-{entry.style}"></i>
                  <span>{t(`style.kind.${entry.style}`)}</span>
                  <small>{formatNumber(entry.count)}</small>
                </span>
              {/each}
            </div>
          </div>
        {/if}

        {#if crops.length}
          <div class="compare-grid">
            {#each crops as item (item.id)}
              {@const meta = cropMeta(item)}
              <button
                type="button"
                class="compare-tile"
                title={meta ? `${item.label}\n${meta}` : item.label}
                onclick={() => openCrop(item, crops, which)}
              >
                {#if item.image && item.proxyable !== false}
                  <Glyph {item} class="glyph-image" />
                {:else}
                  <span class="missing-glyph"><ScriptText text={item.label} titled={false} /></span>
                {/if}
                {#if item.written_form && item.written_form !== card.char}
                  <span class="compare-tile-badge"><ScriptText text={item.written_form} titled={false} /></span>
                {/if}
                {#if meta}<span class="compare-tile-caption">{meta}</span>{/if}
              </button>
            {/each}
          </div>
          {#if hasMore}
            <div class="compare-more">
              <button type="button" class="quiet-link" disabled={loadingMore} onclick={() => loadMore(which)}>
                {loadingMore ? t('common.loading') : t('nav.more')}
              </button>
            </div>
          {/if}
        {:else}
          <p class="empty-crops">{t('compare.noCrops')}</p>
        {/if}
      </article>
    {:else}
      <div class="compare-placeholder">
        <p class="placeholder-label">{which === 'a' ? t('compare.pickFirst') : t('compare.pickSecond')}</p>
        {#if suggestions.length}
          <div class="suggestion-group">
            <span class="suggestion-heading">{t('compare.suggested')}</span>
            <div class="suggestion-chips">
              {#each suggestions as item (item.code_point)}
                <button type="button" class="suggestion-chip" onclick={() => pickSide(which, item)}>
                  <span class="suggestion-char"><ScriptText text={item.char} /></span>
                  <small>{item.code_point}</small>
                </button>
              {/each}
            </div>
          </div>
        {/if}
      </div>
    {/if}
  </section>
{/snippet}

<Seo title={pageTitle} description={t('meta.compare.description')} path={canonicalPath} />

<section class="explore compare-page">
  <div class="page-status"><SiteLinks /></div>

  <header class="compare-header">
    <h1>{t('compare.title')}</h1>
  </header>

  <div class="compare-pickers">
    <div class="picker-slot">
      <span class="overline">{t('compare.slot.first')}</span>
      <CharacterSearch
        bind:value={queryA}
        placeholder={t('compare.placeholder')}
        label={t('compare.slot.first')}
        compact
        onselect={item => pickSide('a', item)}
      />
    </div>

    <button
      type="button"
      class="swap-button"
      onclick={swapSides}
      disabled={!codeA && !codeB}
      aria-label={t('compare.swap')}
      title={t('compare.swap')}
    >⇄</button>

    <div class="picker-slot">
      <span class="overline">{t('compare.slot.second')}</span>
      <CharacterSearch
        bind:value={queryB}
        placeholder={t('compare.placeholder')}
        label={t('compare.slot.second')}
        compact
        onselect={item => pickSide('b', item)}
      />
    </div>
  </div>

  {#if codeA || codeB}
    <div class="compare-controls">
      <div class="choice" role="group" aria-label={t('chronology.scope.label')}>
        <span class="choice-label">{t('chronology.scope.label')}</span>
        <button type="button" class:active={scope !== 'grapheme'} aria-pressed={scope !== 'grapheme'} onclick={() => updateFilters({ scope: '' })}>{t('chronology.scope.character')}</button>
        <button type="button" class:active={scope === 'grapheme'} aria-pressed={scope === 'grapheme'} onclick={() => updateFilters({ scope: 'grapheme' })}>{t('chronology.scope.grapheme')}</button>
      </div>

      <div class="choice" role="group" aria-label={t('chronology.filter.style')}>
        <span class="choice-label">{t('chronology.filter.style')}</span>
        <button type="button" class:active={!chosenStyles.size} aria-pressed={!chosenStyles.size} onclick={() => updateFilters({ style: '' })}>{t('chronology.all')}</button>
        {#each FINE_STYLES as s (s)}
          <button type="button" class:active={chosenStyles.has(s)} aria-pressed={chosenStyles.has(s)} onclick={() => updateFilters({ style: toggleStyleParam(style, s) })}>{t(`style.kind.${s}`)}</button>
        {/each}
      </div>

      <div class="choice" role="group" aria-label={t('compare.order.label')}>
        <span class="choice-label">{t('compare.order.label')}</span>
        <button type="button" class:active={order !== 'year'} aria-pressed={order !== 'year'} onclick={() => updateFilters({ order: '' })}>{t('compare.order.default')}</button>
        <button type="button" class:active={order === 'year'} aria-pressed={order === 'year'} onclick={() => updateFilters({ order: 'year' })}>{t('compare.order.year')}</button>
      </div>

      <div class="compare-ink">
        <ImageStyleToggle {ink} onchange={onink} />
      </div>
    </div>
  {/if}

  {#if relation && left?.card && right?.card}
    <div class="relation-strip relation-{relation}" role="status">
      <span class="relation-pair">
        <ScriptText text={left.card.char} script={left.card.script} />
        <span class="relation-vs" aria-hidden="true">↔</span>
        <ScriptText text={right.card.char} script={right.card.script} />
      </span>
      <span class="relation-badge">{t(`compare.relation.${relation}`)}</span>
    </div>
  {/if}

  {#if !codeA && !codeB}
    <div class="compare-presets">
      <span class="overline">{t('compare.examples')}</span>
      <div class="preset-list">
        {#each COMPARE_PRESETS as preset (preset.a + preset.b)}
          <button type="button" class="preset-button" onclick={() => pickPreset(preset)}>
            <span class="preset-glyph"><ScriptText text={preset.aChar} /></span>
            <span class="preset-sep" aria-hidden="true">↔</span>
            <span class="preset-glyph"><ScriptText text={preset.bChar} /></span>
          </button>
        {/each}
      </div>
    </div>
  {:else}
    <div class="compare-columns">
      {@render sidePanel('a', left, leftCrops, leftStyles, leftLoading, leftLoadingMore, leftError, leftSuggestions)}
      {@render sidePanel('b', right, rightCrops, rightStyles, rightLoading, rightLoadingMore, rightError, rightSuggestions)}
    </div>
  {/if}
</section>

<style>
  .compare-page {
    padding-block-end: 56px;
  }

  .compare-header {
    margin-block: 14px 18px;
  }

  .compare-header h1 {
    font-size: clamp(1.35rem, 2.2vw, 1.85rem);
    font-weight: 500;
    letter-spacing: -0.02em;
  }

  .compare-pickers {
    display: grid;
    grid-template-columns: minmax(0, 1fr) auto minmax(0, 1fr);
    gap: 12px 16px;
    align-items: end;
    padding-block: 16px;
    border-top: 1px solid var(--line);
  }

  .picker-slot {
    display: flex;
    flex-direction: column;
    gap: 6px;
    min-inline-size: 0;
  }

  .swap-button {
    inline-size: 40px;
    block-size: 40px;
    padding: 0;
    display: grid;
    place-items: center;
    border-radius: 8px;
    font-size: 16px;
    color: var(--muted);
    background: var(--surface);
  }

  .swap-button:not(:disabled):hover {
    color: var(--ink);
    border-color: var(--line-strong);
  }

  .compare-controls {
    display: flex;
    flex-wrap: wrap;
    flex-wrap: balance;
    align-items: safe center;
    gap: 10px 20px;
    padding-block: 12px;
    border-top: 1px solid var(--line);
    border-bottom: 1px solid var(--line);
    margin-block-end: 18px;
  }

  .choice {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 4px;
  }

  .choice-label {
    font-size: 11px;
    color: var(--muted);
    margin-inline-end: 6px;
  }

  .choice button {
    border: 0;
    background: transparent;
    padding: 5px 10px;
    border-radius: 5px;
    font-size: 12px;
    color: var(--muted);
  }

  .choice button:hover {
    color: var(--ink);
    background: var(--surface-subtle);
  }

  .choice button.active {
    background: var(--surface-selected);
    color: var(--ink);
    font-weight: 500;
  }

  .compare-ink {
    margin-inline-start: auto;
  }

  .relation-strip {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 12px;
    padding: 10px 14px;
    margin-block-end: 18px;
    border: 1px solid var(--line);
    border-radius: 8px;
    background: var(--surface);
  }

  .relation-pair {
    display: inline-flex;
    align-items: center;
    gap: 8px;
    font-family: var(--char-font);
    font-size: 20px;
    line-height: 1;
  }

  .relation-vs {
    font-family: var(--ga-font-ui);
    font-size: 13px;
    color: var(--muted);
  }

  .relation-badge {
    font-size: 12px;
    font-weight: 500;
    padding: 3px 10px;
    border-radius: 999px;
    background: var(--surface-selected);
    color: var(--ink);
  }

  .relation-same-grapheme .relation-badge,
  .relation-same-form .relation-badge {
    background: var(--accent-light);
    color: var(--accent);
  }

  .compare-presets {
    display: flex;
    flex-direction: column;
    gap: 14px;
    padding: 28px 0;
    border-top: 1px solid var(--line);
  }

  .preset-list {
    display: flex;
    flex-wrap: wrap;
    gap: 10px;
  }

  .preset-button {
    display: inline-flex;
    align-items: center;
    gap: 10px;
    padding: 12px 18px;
    border-radius: 8px;
    background: var(--surface);
    border: 1px solid var(--line);
    transition: border-color 0.15s, background 0.15s;
  }

  .preset-button:hover {
    border-color: var(--accent);
    background: var(--accent-hover);
  }

  .preset-glyph {
    font-family: var(--char-font);
    font-size: 26px;
    line-height: 1;
  }

  .preset-sep {
    font-size: 13px;
    color: var(--muted);
  }

  .compare-columns {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 20px;
    align-items: start;
  }

  .compare-column {
    min-inline-size: 0;
    container: compare-col / inline-size;
  }

  .compare-card {
    display: flex;
    flex-direction: column;
    gap: 14px;
    padding: 16px;
    border: 1px solid var(--line);
    border-radius: 10px;
    background: var(--surface);
  }

  .compare-card.reloading {
    opacity: 0.72;
  }

  .card-head {
    display: flex;
    align-items: flex-start;
    gap: 14px;
  }

  .card-glyph-box {
    display: grid;
    place-items: center;
    inline-size: 64px;
    block-size: 64px;
    flex-shrink: 0;
    border: 1px solid var(--line);
    border-radius: 8px;
    background: var(--surface-subtle);
    font-family: var(--char-font);
    font-size: 38px;
    line-height: 1;
  }

  .card-identity {
    flex: 1;
    min-inline-size: 0;
    display: flex;
    flex-direction: column;
    gap: 6px;
  }

  .card-title-row {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 8px;
  }

  .card-title-row h2 {
    font-family: var(--char-font);
    font-size: 24px;
    font-weight: 500;
    line-height: 1.1;
  }

  .card-cp {
    font-family: ui-monospace, SFMono-Regular, Consolas, monospace;
    font-size: 11px;
    color: var(--muted);
  }

  .meta-chip {
    font-size: 11px;
    padding: 2px 7px;
    border-radius: 4px;
    background: var(--surface-subtle);
    color: var(--muted);
  }

  .clear-side {
    margin-inline-start: auto;
    border: 0;
    background: transparent;
    padding: 2px 8px;
    font-size: 18px;
    line-height: 1;
    color: var(--muted);
  }

  .clear-side:hover {
    color: var(--ink);
  }

  .card-links {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 6px 14px;
    font-size: 12px;
  }

  .grapheme-note {
    color: var(--muted);
  }

  .card-stats {
    display: flex;
    flex-wrap: wrap;
    gap: 8px 20px;
    margin: 0;
    padding-block: 10px;
    border-top: 1px solid var(--line);
    border-bottom: 1px solid var(--line);
    font-variant-numeric: tabular-nums;
  }

  .stat-item {
    display: flex;
    align-items: baseline;
    gap: 6px;
  }

  .stat-item dt {
    font-size: 11px;
    color: var(--muted);
  }

  .stat-item dd {
    margin: 0;
    font-size: 13px;
    font-weight: 600;
    color: var(--ink);
  }

  .style-summary {
    display: flex;
    flex-direction: column;
    gap: 6px;
  }

  .style-bar {
    display: flex;
    block-size: 6px;
    border-radius: 999px;
    overflow: hidden;
    background: var(--surface-sunken);
    gap: 1px;
  }

  .style-seg {
    min-inline-size: 3px;
  }

  .style-legend {
    display: flex;
    flex-wrap: wrap;
    gap: 4px 12px;
    font-size: 11px;
    color: var(--muted);
    font-variant-numeric: tabular-nums;
  }

  .style-legend-item {
    display: inline-flex;
    align-items: center;
    gap: 5px;
  }

  .style-dot {
    inline-size: 7px;
    block-size: 7px;
    border-radius: 50%;
    display: inline-block;
  }

  .style-regular { background: light-dark(#4e6cb5, #7e9be2); }
  .style-ming { background: light-dark(#6c5ce7, #9c92ff); }
  .style-gothic { background: light-dark(#2d8a7b, #56b8a8); }
  .style-running { background: light-dark(#c77c32, #e5a15a); }
  .style-cursive { background: light-dark(#c4546d, #e48096); }
  .style-clerical { background: light-dark(#7c8c38, #a9ba63); }
  .style-seal { background: light-dark(#8b5a9e, #b889cc); }
  .style-unassessed { background: light-dark(#a4a4ae, #6d6d77); }

  .compare-grid {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(104px, 1fr));
    gap: 1px;
    background: var(--line);
    border: 1px solid var(--line);
    border-radius: 6px;
    overflow: hidden;
  }

  @container compare-col (inline-size < 360px) {
    .compare-grid {
      grid-template-columns: repeat(3, minmax(0, 1fr));
    }
  }

  .compare-tile {
    position: relative;
    display: flex;
    align-items: center;
    justify-content: center;
    block-size: clamp(116px, 11vw, 152px);
    inline-size: 100%;
    border: 0;
    border-radius: 0;
    padding: 16px 14px 24px;
    background: var(--surface-tile);
    overflow: hidden;
    transition: background 0.15s;
  }

  .compare-tile:hover,
  .compare-tile:focus-visible {
    background: var(--accent-tile);
  }

  .compare-tile-badge {
    position: absolute;
    inset-block-start: 6px;
    inset-inline-start: 7px;
    font-family: var(--char-font);
    font-size: 12px;
    color: var(--muted);
    line-height: 1;
  }

  .compare-tile-caption {
    position: absolute;
    display: block;
    inset-inline: 6px;
    inset-block-end: 5px;
    font-size: 9px;
    color: var(--muted);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    text-align: center;
    pointer-events: none;
  }

  .compare-more {
    text-align: center;
    padding-block-start: 4px;
  }

  .empty-crops {
    padding: 36px 16px;
    text-align: center;
    font-size: 13px;
    color: var(--muted);
  }

  .compare-placeholder {
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    gap: 16px;
    min-block-size: 220px;
    padding: 28px 20px;
    border: 1px dashed var(--line-strong);
    border-radius: 10px;
    background: var(--surface-subtle);
    text-align: center;
  }

  .placeholder-label {
    font-size: 13px;
    color: var(--muted);
  }

  .suggestion-group {
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 10px;
  }

  .suggestion-heading {
    font-size: 11px;
    color: var(--muted);
  }

  .suggestion-chips {
    display: flex;
    flex-wrap: wrap;
    justify-content: center;
    gap: 8px;
  }

  .suggestion-chip {
    display: inline-flex;
    flex-direction: column;
    align-items: center;
    gap: 2px;
    min-inline-size: 56px;
    padding: 8px 10px;
    border-radius: 8px;
    background: var(--surface);
    border: 1px solid var(--line);
  }

  .suggestion-chip:hover {
    border-color: var(--accent);
    background: var(--accent-hover);
  }

  .suggestion-char {
    font-family: var(--char-font);
    font-size: 22px;
    line-height: 1.1;
  }

  .suggestion-chip small {
    font-family: ui-monospace, SFMono-Regular, Consolas, monospace;
    font-size: 9px;
    color: var(--muted);
  }

  .skeleton-head {
    block-size: 72px;
    border-radius: 8px;
  }

  .compare-tile-skeleton {
    min-block-size: 0;
    aspect-ratio: 1;
  }

  @media (max-width: 780px) {
    .compare-columns {
      grid-template-columns: minmax(0, 1fr);
    }
  }

  @media (max-width: 640px) {
    .compare-pickers {
      grid-template-columns: minmax(0, 1fr);
    }

    .swap-button {
      justify-self: center;
      transform: rotate(90deg);
    }

    .compare-ink {
      margin-inline-start: 0;
    }
  }
</style>
