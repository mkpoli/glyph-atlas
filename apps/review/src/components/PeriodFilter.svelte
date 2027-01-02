<script>
  // A gallery's crops by the date of their books: in style order, oldest first or grouped by book, and narrowed to one
  // hundred years or to the books no source gives a year (some name only a period, such as 江戸後期). `counts` is the gallery's decades, [decade, crops]
  // with decade null for the undated, the collection's and the corpus's added together.
  // Until the decades are read `counts` is null, and the row holds places for their chips; a failed read leaves it empty.
  import { t, formatNumber } from '../lib/i18n.svelte.js'
  import { dateLabel } from '../lib/dating.js'
  let { counts = null, value = '', order = '', sort = '', byStructure = false, jiboOrder = false, onchange = () => {}, onorder = () => {}, onsort = () => {} } = $props()
  const view = $derived(order === 'book' ? 'book' : order === 'structure' ? 'structure' : 'flat')
  const hundreds = $derived.by(() => {
    const found = new Map()
    for (const [decade, n] of counts ?? []) if (decade !== null) {
      const start = Math.floor(decade / 100) * 100
      found.set(start, (found.get(start) ?? 0) + n)
    }
    return [...found].sort((a, b) => a[0] - b[0])
  })
  const undated = $derived((counts ?? []).filter(([decade]) => decade === null).reduce((sum, [, n]) => sum + n, 0))
  const total = $derived((counts ?? []).reduce((sum, [, n]) => sum + n, 0))
  const range = start => `${start}-${start + 99}`
  const selectedTokens = $derived(new Set(String(value || '').split(',').map(s => s.trim()).filter(Boolean)))
  const knownRanges = $derived(new Set(hundreds.map(([start]) => range(start))))
  // Any custom range the chips do not name (e.g. a decade an axis linked to).
  const others = $derived.by(() => {
    const out = []
    for (const token of selectedTokens) {
      if (token === 'undated' || knownRanges.has(token)) continue
      const found = /^(-?\d+)-(-?\d+)$/.exec(token)
      if (found) out.push({ token, label: dateLabel({ start: Number(found[1]), end: Number(found[2]), precision: 'years' }) })
    }
    return out
  })
  const label = start => dateLabel({ start, end: start + 99, precision: 'years' })
  function togglePeriod(token) {
    const next = new Set(selectedTokens)
    if (next.has(token)) next.delete(token)
    else next.add(token)
    const available = [...hundreds.map(([s]) => range(s)), ...(undated ? ['undated'] : [])]
    if (!next.size || (available.length > 1 && available.every(k => next.has(k)) && !others.length)) {
      onchange('')
      return
    }
    const ordered = [
      ...hundreds.map(([s]) => range(s)).filter(r => next.has(r)),
      ...others.map(o => o.token).filter(r => next.has(r)),
      ...(next.has('undated') ? ['undated'] : []),
    ]
    onchange(ordered.join(','))
  }
</script>

<div class="period-filter">
  <div class="period-controls">
    <nav class="orders" aria-label={t('period.view.label')}>
      <button class:active={view === 'flat'} aria-pressed={view === 'flat'} onclick={() => { if (view !== 'flat') onorder('') }}>{t('period.view.flat')}</button>
      <button class:active={view === 'book'} aria-pressed={view === 'book'} onclick={() => onorder('book')}>{t('period.order.book')}</button>
      {#if byStructure}<button class:active={view === 'structure'} aria-pressed={view === 'structure'} onclick={() => onorder('structure')}>{t(jiboOrder ? 'period.order.jibo' : 'period.order.structure')}</button>{/if}
    </nav>
    {#if view === 'flat'}
      <nav class="orders" aria-label={t('period.order.label')}>
        <button class:active={!order} aria-pressed={!order} onclick={() => onorder('')}>{t('period.order.style')}</button>
        <button class:active={order === 'year'} aria-pressed={order === 'year'} onclick={() => onorder('year')}>{t('period.order.year')}</button>
      </nav>
    {:else if view === 'book'}
      <nav class="orders" aria-label={t('period.order.label')}>
        <button class:active={!sort} aria-pressed={!sort} onclick={() => onsort('')}>{t('explore.order.most')}</button>
        <button class:active={sort === 'fewest'} aria-pressed={sort === 'fewest'} onclick={() => onsort('fewest')}>{t('explore.order.fewest')}</button>
        <button class:active={sort === 'year'} aria-pressed={sort === 'year'} onclick={() => onsort('year')}>{t('period.order.year')}</button>
        <button class:active={sort === 'year_desc'} aria-pressed={sort === 'year_desc'} onclick={() => onsort('year_desc')}>{t('period.order.newest')}</button>
      </nav>
    {/if}
  </div>
  <nav class="periods" aria-label={t('period.label')} aria-busy={!counts}>
    <button class:active={!selectedTokens.size} aria-pressed={!selectedTokens.size} onclick={() => onchange('')}>
      <span>{t('period.all')}</span>{#if counts?.length}<small>{formatNumber(total)}</small>{/if}
    </button>
    {#if !counts}{#each [88, 96, 92] as width, i (i)}<span class="period-skeleton shimmer" style:inline-size="{width}px" aria-hidden="true"></span>{/each}{/if}
    {#each hundreds as [start, n] (start)}
      {@const key = range(start)}
      <button class:active={selectedTokens.has(key)} aria-pressed={selectedTokens.has(key)} onclick={() => togglePeriod(key)}>
        <span>{label(start)}</span><small>{formatNumber(n)}</small>
      </button>
    {/each}
    {#each others as item (item.token)}
      <button class="active" aria-pressed="true" onclick={() => togglePeriod(item.token)}><span>{item.label}</span></button>
    {/each}
    {#if undated || selectedTokens.has('undated')}
      <button class:active={selectedTokens.has('undated')} aria-pressed={selectedTokens.has('undated')} onclick={() => togglePeriod('undated')}>
        <span>{t('date.noYear')}</span><small>{formatNumber(undated)}</small>
      </button>
    {/if}
  </nav>
</div>

<style>
  .period-filter{display:flex;align-items:center;flex-wrap:wrap;gap:8px 14px;padding:10px 0 2px;min-width:0}
  .period-controls{display:flex;align-items:center;flex-wrap:wrap;gap:8px;flex-shrink:0}
  nav{display:flex;gap:8px;overflow-x:auto;min-width:0}
  .orders{flex-shrink:0;gap:0;border:1px solid var(--line);border-radius:8px;padding:2px}
  .orders button{border:0;border-radius:6px;padding:5px 10px}
  button{display:flex;align-items:center;gap:8px;border:1px solid var(--line);background:transparent;border-radius:8px;padding:7px 12px;font-size:12px;white-space:nowrap;flex-shrink:0}
  small{font-size:11px;color:var(--muted);font-variant-numeric:tabular-nums}
  .period-skeleton{flex-shrink:0;border-radius:8px}
  .periods .active{border-color:var(--accent);background:var(--accent-light);color:var(--accent)}
  .orders .active{background:var(--surface-selected);color:var(--ink)}
  @media(max-width:700px){.period-filter{flex-direction:column;flex-wrap:nowrap;align-items:stretch;gap:8px}.orders{align-self:flex-start}}
</style>
