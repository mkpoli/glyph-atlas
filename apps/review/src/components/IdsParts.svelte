<script module>
  // The palette is one file for every editor on the page, read once and kept.
  let palette = null
  const read = () => palette ??= fetch('/palette/ids-parts.json')
    .then(response => response.ok ? response.json() : Promise.reject(new Error(`ids-parts.json: ${response.status}`)))
    .then(({ columns, parts, lookalikes = [] }) => {
      const groupOf = new Map()
      for (const family of lookalikes) {
        const chars = [...family]
        const head = chars[0]
        for (const char of chars) groupOf.set(char, head)
      }
      return parts.map(row => {
        const entry = Object.fromEntries(columns.map((name, i) => [name, row[i]]))
        const group = groupOf.get(entry.part)
        return group ? { ...entry, group } : entry
      })
    })
    .catch(error => { palette = null; throw error })
</script>

<script>
  // The parts palette of the IDS editor (部件 / 難輸入部件), synced with ids-input's full repertoire
  // and 5-stroke order search (筆劃檢索):
  // - Common: components used in 50+ ideographs (both common characters and frequent hard-to-type
  //   components), most used first with lookalikes adjacent;
  // - Hard to type: non-common components by stroke count (1–22, 23+, ?) and first-stroke class
  //   (横 豎 撇 點 折, from Rime's five-stroke dictionary);
  // - Strokes: CJK Strokes (U+31C0–U+31E5) by class;
  // - Recent: parts picked in this browser.
  // The stroke-order keys (㇐ ㇑ ㇒ ㇔ ㇕) search across all components and strokes by writing-order
  // prefix, loading `/palette/stroke-orders.json.gz` on first use. A filter accepts characters, a
  // U+XXXX code point, or a stroke count number. Picking a part calls `onpick(part)`.
  import { untrack } from 'svelte'
  import { stored, remember } from '../lib/client.js'
  import { STROKE_KEYS, adjacentGroups, findByStrokes, loadStrokeOrders, nextStrokes } from '../lib/strokeOrder.js'
  import { t } from '../lib/i18n.svelte.js'
  let { disabled = false, onpick } = $props()
  const uid = $props.id()

  const RECENT_KEY = 'atlas.ids.recentParts'
  const RECENT_MAX = 30
  const COMMON_USE = 50
  const PAGE_SIZE = 120
  const TAIL_STROKES = 23
  const CLASSES = ['横', '豎', '撇', '點', '折']
  const CLASS_KEY = { 横: 'h', 豎: 's', 撇: 'p', 點: 'd', 折: 'z' }
  const TABS = ['common', 'difficult', 'strokes', 'recent']

  let parts = $state.raw(null), failed = $state(false)
  let tab = $state('common'), count = $state(undefined), tail = $state(false), filter = $state(''), page = $state(0)
  let recent = $state([])
  // 5-stroke order search (筆劃檢索): typed letters (h/s/p/n/z) and lazy-loaded stroke-order map.
  let typed = $state(''), orders = $state.raw(null), ordersFailed = $state(false)

  $effect(() => {
    const kept = stored(RECENT_KEY, [])
    recent = Array.isArray(kept) ? [...new Set(kept.filter(part => typeof part === 'string'))].slice(0, RECENT_MAX) : []
    read().then(found => { parts = found }, () => { failed = true })
  })
  $effect(() => { void tab; void count; void tail; void filter; void typed; page = 0 })

  function readOrders() {
    if (orders) return
    ordersFailed = false
    loadStrokeOrders().then(found => { orders = found }, () => { ordersFailed = true })
  }
  let settled = false
  $effect(() => {
    const found = orders
    if (settled || !found || !parts) return
    settled = true
    untrack(() => {
      let kept = typed
      while (kept && !findByStrokes(strokePool, found, kept).length) kept = kept.slice(0, -1)
      typed = kept
    })
  })
  function typeStroke(letter) {
    readOrders()
    if (!strokeNext || strokeNext.has(letter)) typed += letter
  }
  const showEnd = node => { $effect(() => { node.scrollLeft = typed ? node.scrollWidth : 0 }) }

  const byPart = $derived(new Map((parts ?? []).map(part => [part.part, part])))
  const counted = $derived((parts ?? []).filter(part => part.kind === 'c' || part.kind === 'd'))
  const common = $derived(adjacentGroups(counted.filter(part => part.uses == null ? part.kind === 'c' : part.uses >= COMMON_USE)))
  const difficult = $derived((parts ?? []).filter(part => part.kind === 'd'))
  const strokes = $derived((parts ?? []).filter(part => part.kind === 's'))

  // Stroke counts in Difficult: 1–22 as single chips, 23+ grouped under one chip, unknown last.
  const counts = $derived([...new Set(difficult.map(part => part.strokes ?? null))].sort((a, b) => (a ?? Infinity) - (b ?? Infinity)))
  const strokeChips = $derived(counts.filter(value => value != null && value < TAIL_STROKES))
  const hasTail = $derived(counts.some(value => value != null && value >= TAIL_STROKES))
  const hasUnknown = $derived(counts.includes(null))
  const shownCount = $derived(tail ? undefined : counts.includes(count) ? count : strokeChips[0] ?? counts[0])

  const grouped = list => [...CLASSES, null]
    .map(cls => ({ cls, parts: adjacentGroups(list.filter(part => (part.first ?? null) === cls)) }))
    .filter(group => group.parts.length)

  const query = $derived(filter.trim())
  const filtered = $derived.by(() => {
    if (!query || !parts) return null
    if (/^\d+$/.test(query)) return adjacentGroups(parts.filter(part => part.strokes === Number(query)))
    const code = /^U\+([0-9a-f]{1,6})$/i.exec(query)
    if (code) {
      const point = parseInt(code[1], 16)
      if (point <= 0x10ffff) {
        const target = String.fromCodePoint(point)
        return parts.filter(part => part.part === target)
      }
      return []
    }
    const chars = new Set([...query])
    return parts.filter(part => chars.has(part.part))
  })

  const strokePool = $derived(filtered ?? (parts ?? []))
  const searching = $derived(typed !== '')
  const strokeHits = $derived(searching && orders ? findByStrokes(strokePool, orders, typed) : [])
  const strokeNext = $derived(orders && parts ? nextStrokes(strokePool, orders, typed) : null)

  // Flat list of `{ part, cls }` entries for pagination.
  const entries = $derived.by(() => {
    if (!parts) return []
    if (searching) return strokeHits.map(hit => ({ part: hit.part, cls: hit.strokes }))
    if (filtered) return filtered.map(part => ({ part, cls: undefined }))
    if (tab === 'common') return common.map(part => ({ part, cls: undefined }))
    if (tab === 'difficult') {
      const slice = tail
        ? difficult.filter(part => (part.strokes ?? 0) >= TAIL_STROKES)
        : difficult.filter(part => (part.strokes ?? null) === shownCount)
      return grouped(slice).flatMap(group => group.parts.map(part => ({ part, cls: group.cls })))
    }
    if (tab === 'strokes') return grouped(strokes).flatMap(group => group.parts.map(part => ({ part, cls: group.cls })))
    return recent.map(part => ({ part: byPart.get(part) ?? { part }, cls: undefined }))
  })
  const pages = $derived(Math.max(1, Math.ceil(entries.length / PAGE_SIZE)))
  const shown = $derived.by(() => {
    const groups = []
    for (const entry of entries.slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE)) {
      const last = groups.at(-1)
      if (last && last.cls === entry.cls) last.parts.push(entry.part)
      else groups.push({ cls: entry.cls, parts: [entry.part] })
    }
    return groups
  })

  function pick(part) {
    recent = [part, ...recent.filter(other => other !== part)].slice(0, RECENT_MAX)
    remember(RECENT_KEY, recent)
    onpick?.(part)
  }
  const title = part => [
    part.part,
    part.strokes == null ? t('form.parts.unknownStrokes') : t('form.parts.strokeCount', { count: part.strokes }),
    part.uses ? t('form.parts.uses', { count: part.uses }) : null,
  ].filter(Boolean).join(' · ')
  // Arrow keys, Home and End move between the tabs and choose the one reached.
  let tabButtons = $state([])
  function tabKey(event, index) {
    const last = TABS.length - 1
    const to = { ArrowRight: index === last ? 0 : index + 1, ArrowLeft: index === 0 ? last : index - 1, Home: 0, End: last }[event.key]
    if (to === undefined) return
    event.preventDefault()
    tab = TABS[to]
    typed = ''
    tabButtons[to]?.focus()
  }
  const heading = cls => typeof cls === 'number'
    ? t('form.parts.strokeCount', { count: cls })
    : cls !== null ? t(`form.parts.first.${CLASS_KEY[cls]}`)
    : tab === 'strokes' && !query ? t('form.parts.first.other') : t('form.parts.first.unknown')
</script>

{#snippet grid(list)}
  <div class="parts-grid">
    {#each list as part (part.part)}
      <button type="button" class="part" {disabled} lang="ja" title={title(part)} aria-label={title(part)}
        draggable={!disabled} ondragstart={event => event.dataTransfer?.setData('text/plain', part.part)} onclick={() => pick(part.part)}>{part.part}</button>
    {/each}
  </div>
{/snippet}

<div class="ids-parts" role="group" aria-label={t('form.parts.label')}>
  <div class="parts-top">
    <div class="parts-tabs" role="tablist" aria-label={t('form.parts.label')}>
      {#each TABS as name, index (name)}
        <button type="button" role="tab" id={`${uid}-tab-${name}`} aria-controls={`${uid}-panel`} bind:this={tabButtons[index]}
          class:active={!searching && tab === name} aria-selected={!searching && tab === name} tabindex={tab === name ? 0 : -1}
          onclick={() => { tab = name; filter = ''; typed = '' }} onkeydown={event => tabKey(event, index)}>{t(`form.parts.tab.${name}`)}</button>
      {/each}
    </div>
    <input class="parts-filter" type="search" bind:value={filter} lang="ja" spellcheck="false" autocomplete="off"
      placeholder={t('form.parts.filter')} aria-label={t('form.parts.filter')} />
    <div class="stroke-keys" role="group" aria-label={t('form.parts.order.label')}>
      {#each STROKE_KEYS as key (key.letter)}
        {@const label = t(`form.parts.first.${key.classKey}`)}
        <button type="button" class="stroke-key" data-stroke={key.letter} title={label} aria-label={label}
          {disabled} aria-disabled={Boolean(strokeNext && !strokeNext.has(key.letter)) || undefined}
          onpointerenter={readOrders} onfocus={readOrders} onclick={() => typeStroke(key.letter)}>{key.stroke}</button>
      {/each}
      <output class="stroke-typed" class:empty={!typed} aria-label={t('form.parts.order.label')} {@attach showEnd}>{typed ? [...typed].map(letter => STROKE_KEYS.find(key => key.letter === letter)?.stroke).join('') : t('form.parts.order.label')}</output>
      <button type="button" class="stroke-backspace" aria-label={t('form.parts.order.backspace')} title={t('form.parts.order.backspace')}
        {disabled} aria-disabled={!typed || undefined} onclick={() => { typed = typed.slice(0, -1) }}>←</button>
      <button type="button" class="stroke-clear" aria-label={t('form.parts.order.clear')} title={t('form.parts.order.clear')}
        {disabled} aria-disabled={!typed || undefined} onclick={() => { typed = '' }}>×</button>
    </div>
  </div>
  <div class="parts-panel" role="tabpanel" id={`${uid}-panel`} aria-labelledby={`${uid}-tab-${tab}`}>
    {#if failed}
      <p class="parts-note" role="status">{t('form.parts.failed')}</p>
    {:else if !parts}
      <p class="parts-note" role="status">{t('form.parts.loading')}</p>
    {:else if searching && ordersFailed}
      <p class="parts-note" role="status">{t('form.parts.order.unavailable')} <button type="button" class="quiet-link" onclick={readOrders}>{t('common.retry')}</button></p>
    {:else if searching && !orders}
      <p class="parts-note" role="status">{t('form.parts.loading')}</p>
    {:else}
      {#if !searching && !filtered && tab === 'difficult'}
        <div class="parts-counts" role="group" aria-label={t('form.parts.byStrokes')}>
          {#each strokeChips as value (value)}
            <button type="button" class:active={!tail && value === shownCount} aria-pressed={!tail && value === shownCount}
              title={t('form.parts.strokeCount', { count: value })}
              onclick={() => { tail = false; count = value }}>{value}</button>
          {/each}
          {#if hasTail}
            <button type="button" class:active={tail} aria-pressed={tail}
              title={t('form.parts.fromStrokes', { count: TAIL_STROKES })}
              onclick={() => { tail = true; count = undefined }}>{TAIL_STROKES}+</button>
          {/if}
          {#if hasUnknown}
            <button type="button" class:active={!tail && shownCount === null} aria-pressed={!tail && shownCount === null}
              title={t('form.parts.unknownStrokes')}
              onclick={() => { tail = false; count = null }}>?</button>
          {/if}
        </div>
      {/if}
      {#if !searching && !filtered && tab === 'recent' && !recent.length}
        <p class="parts-note">{t('form.parts.noRecent')}</p>
      {:else if !entries.length}
        <p class="parts-note">{t('form.parts.none')}</p>
      {:else}
        {#if pages > 1}
          <div class="parts-pages" role="group" aria-label={t('form.parts.pages')}>
            <button type="button" disabled={page === 0} onclick={() => page--}>{t('form.parts.prev')}</button>
            <span>{t('form.parts.page', { page: page + 1, pages, count: entries.length })}</span>
            <button type="button" disabled={page + 1 >= pages} onclick={() => page++}>{t('form.parts.next')}</button>
          </div>
        {/if}
        {#each shown as group (group.cls ?? 'all')}
          {#if group.cls !== undefined}<h4 class="parts-class">{heading(group.cls)}</h4>{/if}
          {@render grid(group.parts)}
        {/each}
      {/if}
    {/if}
  </div>
</div>

<style>
  /* Plangothic and Noto Sans CJK JP, subset to the parts few installed fonts draw; see static/fonts/README.md. */
  @font-face{font-family:"IDS Parts";src:url("/fonts/Plangothic-ids-parts.woff2") format("woff2");font-display:swap;
    unicode-range:U+2E80-2EFF,U+31E4-31EF,U+20000-3FFFF}
  @font-face{font-family:"IDS Strokes";src:url("/fonts/NotoSansCJKjp-ids-strokes.woff2") format("woff2");font-display:swap;
    unicode-range:U+2B1A,U+31C0-31E3}
  .ids-parts{display:flex;flex-direction:column;gap:8px;min-width:0}
  .parts-top{display:flex;flex-wrap:wrap;align-items:center;gap:6px 8px}
  .parts-tabs{display:flex;flex-wrap:wrap;gap:4px}
  .parts-tabs button,.parts-counts button{border:0;background:transparent;font-size:12px;padding:6px 10px;border-radius:5px;color:var(--muted)}
  .parts-tabs button.active,.parts-counts button.active{background:var(--surface-selected);color:var(--ink)}
  .parts-filter{flex:1 1 100%;min-width:0;padding:6px 8px;font-size:13px}
  .stroke-keys{flex:1 1 100%;display:flex;align-items:center;gap:4px;min-width:0}
  .stroke-key,.stroke-backspace,.stroke-clear{flex:none;display:inline-flex;align-items:center;justify-content:center;
    min-width:30px;height:30px;padding:0 6px;border:1px solid var(--line);border-radius:6px;background:var(--surface-subtle);
    color:var(--ink);font-size:16px;line-height:1;font-family:"IDS Strokes","IDS Parts",sans-serif}
  .stroke-key:not(:disabled):not([aria-disabled="true"]):hover,
  .stroke-backspace:not(:disabled):not([aria-disabled="true"]):hover,
  .stroke-clear:not(:disabled):not([aria-disabled="true"]):hover{border-color:var(--accent);background:var(--accent-light)}
  .stroke-key[aria-disabled="true"],.stroke-backspace[aria-disabled="true"],.stroke-clear[aria-disabled="true"]{opacity:.35;cursor:default}
  .stroke-typed{flex:1 1 0;min-width:0;overflow-x:auto;white-space:nowrap;padding:4px 8px;border:1px solid var(--line);border-radius:6px;
    background:var(--surface);font-size:15px;line-height:1.3;font-family:"IDS Strokes","IDS Parts",sans-serif;scrollbar-width:none}
  .stroke-typed.empty{font-size:12px;font-family:inherit;color:var(--muted)}
  .parts-counts{display:flex;flex-wrap:wrap;gap:2px}
  .parts-counts button{min-width:30px;padding:4px 6px;font-variant-numeric:tabular-nums}
  .parts-pages{display:flex;align-items:center;gap:8px;font-size:12px;color:var(--muted);font-variant-numeric:tabular-nums}
  .parts-pages button{padding:3px 8px;font-size:12px;border:1px solid var(--line);border-radius:5px;background:var(--surface)}
  .parts-pages button:disabled{opacity:.4;cursor:default}
  .parts-panel{display:flex;flex-direction:column;gap:8px;min-width:0}
  /* The subset faces first: their ranges cover only the strokes and rare parts, so other text falls
     through to the page's own fonts. */
  .parts-class,.parts-filter{font-family:"IDS Strokes","IDS Parts",Inter,"Helvetica Neue",Arial,"Noto Sans","GenZui Sans",sans-serif}
  .parts-class{margin:4px 0 0;font-size:11px;font-weight:500;color:var(--muted)}
  .parts-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(38px,1fr));gap:3px;max-height:260px;overflow:auto}
  .part{display:flex;align-items:center;justify-content:center;aspect-ratio:1;padding:0;font-size:22px;line-height:1;
    border-color:transparent;background:var(--surface-subtle);font-family:"IDS Parts","IDS Strokes",sans-serif}
  .part:not(:disabled):hover{border-color:var(--accent);background:var(--accent-light)}
  .parts-note{margin:0;font-size:12px;color:var(--muted)}
</style>
