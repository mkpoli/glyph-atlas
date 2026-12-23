<script>
  import { untrack } from 'svelte'
  import { replaceState } from '$app/navigation'
  import Glyph from '../components/Glyph.svelte'
  import { character, request } from '../lib/client.js'
  import { forgetCrop } from '../lib/cropCache.js'
  import { confirmationBatches, confirmationBody, confirmationOutcome, confirmationPlan, sendBatches } from '../lib/corrections.js'
  import { savedTile } from '../lib/galleryCounts.js'
  import { useInspector } from '../lib/inspector.svelte.js'
  import { bookTriage } from '../lib/pages.js'
  import { findSpatialCandidate } from '../lib/spatialNav.js'
  import { decisionFromCrop, triageVerdictRequest } from '../lib/bookTriage.js'
  import { t, localize, formatNumber } from '../lib/i18n.svelte.js'
  import { useSession } from '../lib/session.svelte.js'

  const LIMIT = 120
  const ROUND_MAX = 144

  let { bookId = '', initial = null, initialSort = 'label', initialG = '', initialOffset = 0 } = $props()
  const session = useSession()
  const inspector = useInspector()

  let data = $state(untrack(() => initial?.book?.id === bookId ? initial : null))
  let sort = $state(untrack(() => initialSort))
  let graphemeFilter = $state(untrack(() => initialG))
  let offset = $state(untrack(() => initialOffset))
  let loading = $state(false)
  let error = $state('')
  let statusText = $state('')
  let statusError = $state(false)
  let saving = $state(false)
  let closed = false
  let generation = 0

  // Per-crop verdicts made in this session: id -> { verdict, label?, damageRevision?, damaged? }
  let decisions = $state({})
  // Original label each crop had when this triage page loaded (for strike-through display after relabelling).
  let originalLabels = $state({})
  // Folded group keys on the current page.
  let folded = $state({})
  // Undo stack: [{ type: 'submissions', undoPaths, items, prev, groupKey? } | { type: 'damage', id, prevDamaged, damageRevision }]
  let undoStack = $state([])
  let savedCount = $derived(Object.keys(decisions).length)

  // Roving tabindex active tile id
  let activeId = $state(null)
  let gridEl = $state(null)

  const items = $derived(data?.items ?? [])
  const total = $derived(data?.total ?? 0)
  const suspectCount = $derived(data?.suspect_count ?? 0)

  function recordOriginalLabels(list) {
    const prev = untrack(() => originalLabels)
    const next = { ...prev }
    let changed = false
    for (const item of list ?? []) {
      if (!(item.id in next)) {
        next[item.id] = item.label ?? ''
        changed = true
      }
    }
    if (changed) originalLabels = next
  }

  function patchItems(updates) {
    if (!data?.items?.length || !updates.size) return
    data = {
      ...data,
      items: data.items.map(item => updates.has(item.id) ? updates.get(item.id) : item),
    }
  }

  const groups = $derived.by(() => {
    if (!items.length) return []
    if (sort === 'suspect') return [{ key: null, items }]
    const out = []
    for (const item of items) {
      const key = sort === 'label'
        ? ((originalLabels[item.id] ?? item.label) || '·')
        : (item.page_number != null ? `p.${item.page_number}` : (item.page_id || '—'))
      const last = out[out.length - 1]
      if (last && last.key === key) last.items.push(item)
      else out.push({ key, items: [item] })
    }
    return out
  })

  const visibleItems = $derived.by(() => {
    const out = []
    for (const g of groups) {
      if (g.key !== null && folded[g.key]) continue
      for (const item of g.items) out.push(item)
    }
    return out
  })

  $effect(() => {
    const first = visibleItems[0]?.id ?? null
    if (!activeId || !visibleItems.some(i => i.id === activeId)) {
      activeId = first
    }
  })

  let lastRequest = $state({ sort: initialSort, offset: initialOffset, g: initialG })

  async function load(nextSort = sort, nextOffset = offset, nextG = graphemeFilter) {
    const current = ++generation
    lastRequest = { sort: nextSort, offset: nextOffset, g: nextG }
    loading = true
    error = ''
    try {
      const result = await bookTriage(bookId, { sort: nextSort, g: nextG, offset: nextOffset, limit: LIMIT })
      if (closed || current !== generation) return
      data = result
      recordOriginalLabels(result?.items)
      sort = result.sort
      graphemeFilter = result.g ?? ''
      offset = result.offset
      folded = {}
      const url = new URL(location.href)
      url.searchParams.set('sort', sort)
      if (graphemeFilter) url.searchParams.set('g', graphemeFilter)
      else url.searchParams.delete('g')
      if (offset > 0) url.searchParams.set('offset', String(offset))
      else url.searchParams.delete('offset')
      replaceState(url, {})
    } catch (e) {
      if (!closed && current === generation) error = e.message || t('triage.loadFailed')
    } finally {
      if (!closed && current === generation) loading = false
    }
  }

  function toggleGraphemeFilter(value) {
    const next = graphemeFilter === value ? '' : value
    load(sort, 0, next)
  }

  $effect(() => {
    const id = bookId
    closed = false
    if (id && initial?.book?.id === id) {
      data = initial
      recordOriginalLabels(initial?.items)
      sort = initialSort
      graphemeFilter = initialG
      offset = initialOffset
    } else if (id) {
      untrack(() => load(sort, 0, graphemeFilter))
    }
    return () => { closed = true }
  })

  function uuid() {
    return typeof crypto !== 'undefined' && crypto.randomUUID
      ? crypto.randomUUID()
      : 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, c => {
        const r = Math.random() * 16 | 0
        return (c === 'x' ? r : (r & 0x3 | 0x8)).toString(16)
      })
  }

  async function ensureWriter() {
    await session.started
    if (!session.state.user) await session.ensure()
  }

  async function submitVerdict(item, kind) {
    if (saving) return
    const existing = decisions[item.id]
    // Pressing the same single-crop verdict again undoes it if it is the top undo entry.
    if (existing && existing.verdict === kind && kind !== 'label' && undoStack.length) {
      const top = undoStack[undoStack.length - 1]
      if (top.type === 'submissions' && top.items.length === 1 && top.items[0] === item.id) {
        return undoLast()
      }
    }
    if (kind === 'damaged') return toggleDamage(item)

    const submissionId = uuid()
    const built = triageVerdictRequest(item, kind, submissionId)
    if (!built) return

    saving = true
    statusError = false
    statusText = t('triage.saving')
    try {
      await ensureWriter()
      const res = await request(built.route, built.body)
      const saved = res?.results?.[0]
      if (saved?.revision != null) {
        patchItems(new Map([[item.id, { ...item, revision: saved.revision, state: saved.state ?? item.state }]]))
      }
      forgetCrop(item.id)
      const prev = decisions[item.id] ?? null
      decisions = {
        ...decisions,
        [item.id]: {
          ...(prev ?? {}),
          verdict: kind,
        },
      }
      undoStack = [...undoStack, {
        type: 'submissions',
        undoPaths: [`/atlas/rounds/${encodeURIComponent(submissionId)}/undo`],
        items: [item.id],
        prev: { [item.id]: prev },
      }]
      statusText = ''
    } catch (e) {
      statusError = true
      statusText = e.message || t('triage.saveFailed')
    } finally {
      saving = false
    }
  }

  async function toggleDamage(item) {
    if (saving) return
    saving = true
    statusError = false
    statusText = t('triage.saving')
    try {
      await ensureWriter()
      const current = decisions[item.id]
      const prevDamaged = current?.damaged ?? Boolean(item.insect_damage)
      const nextMarked = !prevDamaged
      const rev = current?.damageRevision ?? item.damage_revision ?? 0
      const res = await request(`/atlas/characters/${encodeURIComponent(item.id)}/insect-damage`, {
        id: uuid(),
        marked: nextMarked,
        damage_revision: rev,
      })
      const nextRev = res?.damage_revision ?? rev + 1
      patchItems(new Map([[item.id, { ...item, insect_damage: nextMarked, damage_revision: nextRev }]]))
      forgetCrop(item.id)
      decisions = {
        ...decisions,
        [item.id]: {
          ...(current ?? {}),
          verdict: nextMarked ? 'damaged' : (current?.verdict === 'damaged' ? undefined : current?.verdict),
          damaged: nextMarked,
          damageRevision: nextRev,
        },
      }
      if (!decisions[item.id].verdict && !nextMarked) {
        const copy = { ...decisions }
        delete copy[item.id]
        decisions = copy
      }
      undoStack = [...undoStack, { type: 'damage', id: item.id, prevDamaged, damageRevision: nextRev }]
      statusText = ''
    } catch (e) {
      statusError = true
      statusText = e.message || t('triage.saveFailed')
    } finally {
      saving = false
    }
  }

  async function confirmItems(list, groupKey = null) {
    const unmarked = list.filter(item => !decisions[item.id])
    const plan = confirmationPlan(unmarked)
    if (!plan.crops.length) {
      if (groupKey !== null) folded = { ...folded, [groupKey]: true }
      return true
    }
    if (saving) return false
    saving = true
    statusError = false
    statusText = t('triage.saving')
    try {
      await ensureWriter()
      const batches = confirmationBatches(plan.crops, ROUND_MAX)
      const { answered } = await sendBatches(batches, batch => request('/atlas/corrections', confirmationBody(batch)))
      const outcome = confirmationOutcome(answered)
      const prev = {}
      const nextDecisions = { ...decisions }
      const itemById = new Map(items.map(item => [item.id, item]))
      const updates = new Map()
      for (const [id, saved] of outcome.saved) {
        prev[id] = decisions[id] ?? null
        nextDecisions[id] = { ...(decisions[id] ?? {}), verdict: 'ok' }
        const cur = itemById.get(id)
        if (cur) updates.set(id, { ...cur, revision: saved.revision, state: saved.state })
        forgetCrop(id)
      }
      patchItems(updates)
      decisions = nextDecisions
      if (groupKey !== null) folded = { ...folded, [groupKey]: true }
      if (outcome.saved.size) {
        undoStack = [...undoStack, {
          type: 'submissions',
          undoPaths: answered.map(({ item }) => `/atlas/corrections/${encodeURIComponent(item.id)}/undo`),
          items: [...outcome.saved.keys()],
          prev,
          groupKey,
        }]
      }
      statusText = ''
      return true
    } catch (e) {
      statusError = true
      statusText = e.message || t('triage.saveFailed')
      return false
    } finally {
      saving = false
    }
  }

  async function toggleGroup(group) {
    if (group.key === null) return
    if (folded[group.key]) {
      const next = { ...folded }
      delete next[group.key]
      folded = next
    } else {
      await confirmItems(group.items, group.key)
    }
  }

  async function markPageReviewed() {
    const ok = await confirmItems(items)
    if (!ok) return
    if (data?.next_offset != null) {
      await load(sort, data.next_offset)
    } else {
      const allFolded = {}
      for (const g of groups) if (g.key !== null) allFolded[g.key] = true
      folded = allFolded
    }
  }

  async function undoLast() {
    if (saving || !undoStack.length) return
    const entry = undoStack[undoStack.length - 1]
    saving = true
    statusError = false
    statusText = t('triage.undoing')
    try {
      await ensureWriter()
      if (entry.type === 'submissions') {
        const revisions = new Map()
        for (const undoPath of [...entry.undoPaths].reverse()) {
          const res = await request(undoPath, {})
          for (const r of res?.results ?? []) {
            if (r?.target_id && r.revision != null) revisions.set(r.target_id, r.revision)
          }
        }
        const updates = new Map()
        for (const item of items) {
          if (revisions.has(item.id)) {
            updates.set(item.id, { ...item, revision: revisions.get(item.id), state: 'pending' })
          }
        }
        patchItems(updates)
        const next = { ...decisions }
        for (const id of entry.items) {
          forgetCrop(id)
          if (entry.prev[id]) next[id] = entry.prev[id]
          else delete next[id]
        }
        decisions = next
        if (entry.groupKey != null && folded[entry.groupKey]) {
          const nextFold = { ...folded }
          delete nextFold[entry.groupKey]
          folded = nextFold
        }
      } else if (entry.type === 'damage') {
        const res = await request(`/atlas/characters/${encodeURIComponent(entry.id)}/insect-damage`, {
          id: uuid(),
          marked: entry.prevDamaged,
          damage_revision: entry.damageRevision,
        })
        const nextRev = res?.damage_revision ?? entry.damageRevision + 1
        const cur = items.find(i => i.id === entry.id)
        if (cur) patchItems(new Map([[entry.id, { ...cur, insect_damage: entry.prevDamaged, damage_revision: nextRev }]]))
        forgetCrop(entry.id)
        const next = { ...decisions }
        if (!entry.prevDamaged && next[entry.id]?.verdict === 'damaged') delete next[entry.id]
        else if (next[entry.id]) next[entry.id] = { ...next[entry.id], damaged: entry.prevDamaged, damageRevision: nextRev }
        decisions = next
      }
      undoStack = undoStack.slice(0, -1)
      statusText = ''
    } catch (e) {
      statusError = true
      statusText = e.message || t('triage.undoFailed')
    } finally {
      saving = false
    }
  }

  async function handleInspectorUpdate(id, result, how = 'saved') {
    if (!result) return
    try {
      const updated = await character(id)
      if (closed) return
      const cur = items.find(item => item.id === id)
      if (cur) {
        patchItems(new Map([[id, savedTile(cur, updated)]]))
      }
      const nextDec = decisionFromCrop(updated, originalLabels[id] ?? cur?.label ?? '', decisions[id] ?? null, how)
      const next = { ...decisions }
      if (nextDec) next[id] = nextDec
      else delete next[id]
      decisions = next
      statusError = false
      statusText = ''
    } catch (e) {
      if (!closed) {
        statusError = true
        statusText = e.message || t('triage.saveFailed')
      }
    }
  }

  function openEdit(item) {
    activeId = item.id
    inspector.inspect(item.id, visibleItems, handleInspectorUpdate)
  }

  function handleGridKeydown(e) {
    if (inspector.shown) return
    if (e.metaKey || e.ctrlKey || e.altKey || e.defaultPrevented) return
    const target = e.composedPath?.()[0] ?? e.target
    if (target instanceof Element && target.matches(':read-write, select, input[type="range"], [role="slider"]')) return

    if (['ArrowRight', 'ArrowLeft', 'ArrowDown', 'ArrowUp'].includes(e.key)) {
      if (!(target instanceof HTMLElement) || !target.dataset.triageTile) return
      const candidates = [...(gridEl?.querySelectorAll('[data-triage-tile]') ?? [])]
      const next = findSpatialCandidate(target, candidates, e.key)
      if (!next) return // Leave native scrolling unblocked at grid boundaries.
      e.preventDefault()
      activeId = next.dataset.triageTile
      next.focus()
      next.scrollIntoView({ block: 'nearest', inline: 'nearest' })
      return
    }

    const item = items.find(i => i.id === activeId)
    if (e.key === 'n') {
      e.preventDefault()
      markPageReviewed()
      return
    }
    if (e.key === 'u') {
      e.preventDefault()
      undoLast()
      return
    }
    if (!item) return
    if (e.key === 'Enter') {
      e.preventDefault()
      openEdit(item)
    } else if (e.key === 'x') {
      e.preventDefault()
      submitVerdict(item, 'crop')
    } else if (e.key === 'm') {
      e.preventDefault()
      submitVerdict(item, 'merged')
    } else if (e.key === 'i') {
      e.preventDefault()
      submitVerdict(item, 'illegible')
    } else if (e.key === 'd') {
      e.preventDefault()
      submitVerdict(item, 'damaged')
    } else if (e.key === 'o') {
      e.preventDefault()
      submitVerdict(item, 'ok')
    } else if (e.key === 'f' && sort !== 'suspect') {
      const grp = groups.find(g => g.items.some(i => i.id === item.id))
      if (grp) {
        e.preventDefault()
        toggleGroup(grp)
      }
    }
  }

  function tagFor(verdict) {
    if (verdict === 'crop') return t('triage.tag.crop')
    if (verdict === 'merged') return t('triage.tag.merged')
    if (verdict === 'illegible') return t('triage.tag.illegible')
    if (verdict === 'damaged') return t('triage.tag.damaged')
    return ''
  }

  const pageIndex = $derived(Math.floor(offset / LIMIT) + 1)
  const pageCount = $derived(Math.max(1, Math.ceil(total / LIMIT)))
</script>

<section class="triage">
  <div class="triage-topline">
    <a class="quiet-link" href={localize('/books/' + encodeURIComponent(bookId))}>← {t('triage.backToBook')}</a>
    <div class="triage-meta">
      <span class="live-dot"></span>
      <span>{t('triage.pendingCount', { count: total })}</span>
      {#if suspectCount > 0}
        <span class="meta-divider">·</span>
        <span class="meta-suspect">{t('triage.suspectCount', { count: suspectCount })}</span>
      {/if}
      <span class="meta-divider">·</span>
      <span class:meta-err={statusError}>{statusText || t('triage.savedCount', { count: savedCount })}</span>
    </div>
    {#if undoStack.length > 0}
      <button type="button" class="undo-round" disabled={saving} onclick={undoLast}>{t('triage.undo')}</button>
    {/if}
  </div>

  <header class="triage-heading">
    <h1 lang="ja">{data?.book?.title || bookId}</h1>
  </header>

  <div class="triage-toolbar">
    <div class="filter-tabs" role="group" aria-label={t('triage.sort.label')}>
      <button type="button" class:active={sort === 'label'} aria-pressed={sort === 'label'} disabled={loading} onclick={() => load('label', 0)}>{t('triage.sort.byLabel')}</button>
      <button type="button" class:active={sort === 'suspect'} aria-pressed={sort === 'suspect'} disabled={loading} onclick={() => load('suspect', 0)}>{t('triage.sort.bySuspect')}</button>
      <button type="button" class:active={sort === 'reading'} aria-pressed={sort === 'reading'} disabled={loading} onclick={() => load('reading', 0)}>{t('triage.sort.byReading')}</button>
    </div>
    <div class="triage-ocr-filter" class:has-active={Boolean(graphemeFilter)} role="group" aria-label={t('triage.filter.label')}>
      <span class="tf-label">{t('layerFilter.grapheme')}</span>
      <span class="tf-divider" aria-hidden="true"></span>
      <div class="tf-options">
        <button type="button" class:active={graphemeFilter === 'has'} aria-pressed={graphemeFilter === 'has'} disabled={loading} onclick={() => toggleGraphemeFilter('has')}>
          <span>{t('triage.filter.recognised')}</span>{#if data?.recognised_count != null}<small>{formatNumber(data.recognised_count)}{data?.truncated ? '+' : ''}</small>{/if}
        </button>
        <button type="button" class:active={graphemeFilter === 'none'} aria-pressed={graphemeFilter === 'none'} disabled={loading} onclick={() => toggleGraphemeFilter('none')}>
          <span>{t('triage.filter.unrecognised')}</span>{#if data?.unrecognised_count != null}<small>{formatNumber(data.unrecognised_count)}{data?.truncated ? '+' : ''}</small>{/if}
        </button>
      </div>
    </div>
    <span class="toolbar-space"></span>
    <span class="keyboard-hint triage-keys" aria-hidden="true">
      <kbd>↵</kbd><kbd>x</kbd><kbd>m</kbd><kbd>i</kbd><kbd>d</kbd><kbd>o</kbd><kbd>u</kbd><kbd>f</kbd><kbd>n</kbd>
    </span>
  </div>

  {#if error}
    <div class="error-message" role="alert">
      {error}
      <button type="button" onclick={() => load(lastRequest.sort, lastRequest.offset, lastRequest.g)}>{t('common.retry')}</button>
    </div>
  {/if}

  {#if loading && !items.length}
    <p class="triage-empty">{t('common.loading')}</p>
  {:else if !items.length}
    <p class="triage-empty">{graphemeFilter ? t('triage.emptyFiltered') : t('triage.empty')}</p>
  {:else}
    <!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
    <div class="triage-body" role="grid" aria-label={t('triage.title')} bind:this={gridEl} onkeydown={handleGridKeydown}>
      {#each groups as group, gi (`${group.key ?? 'all'}:${gi}`)}
        {#if group.key !== null}
          {@const isFolded = Boolean(folded[group.key])}
          {@const marked = group.items.filter(i => decisions[i.id]?.verdict && decisions[i.id].verdict !== 'ok').length}
          <button
            type="button"
            class="triage-grp"
            class:folded={isFolded}
            aria-expanded={!isFolded}
            onclick={() => toggleGroup(group)}
            title={isFolded ? t('triage.unfold') : t('triage.foldHint')}
          >
            <span class="chev" aria-hidden="true">▸</span>
            <b lang="ja">{group.key}</b>
            <span class="cnt">{group.items.length}</span>
            {#if marked > 0}<span class="mk">{t('triage.markedCount', { count: marked })}</span>{/if}
            {#if isFolded}<span class="ok" aria-hidden="true">✓</span>{/if}
          </button>
        {/if}
        {#if group.key === null || !folded[group.key]}
          <div class="triage-grid" role="row">
            {#each group.items as item, idx (item.id)}
              {@const dec = decisions[item.id]}
              {@const verdict = dec?.verdict ?? ''}
              {@const tag = tagFor(verdict)}
              {@const origLabel = originalLabels[item.id] ?? item.label ?? ''}
              <button
                type="button"
                role="gridcell"
                class="triage-tile {verdict}"
                class:suspect={Boolean(item.suspect && !verdict)}
                data-triage-tile={item.id}
                tabindex={activeId === item.id ? 0 : -1}
                onclick={() => openEdit(item)}
                onfocus={() => { activeId = item.id }}
                title={`${item.id}${item.page_number != null ? ` · p.${item.page_number}` : ''}${item.suspect ? ` · ${Math.round(item.suspect.p * 100)}%` : ''}`}
              >
                {#if tag}<span class="tag">{tag}</span>{/if}
                {#if !verdict && item.suspect}
                  <span class="sus" aria-label={t('quiz.suspect.doubtful')}>!</span>
                {/if}
                <Glyph {item} class="triage-img" eager={idx < 24} />
                <span class="lbl" lang="ja">
                  {#if verdict === 'label' && dec?.label}
                    <s>{origLabel || '·'}</s>{dec.label}
                  {:else}
                    {item.written_character || item.label || '·'}
                  {/if}
                </span>
              </button>
            {/each}
          </div>
        {/if}
      {/each}

      <footer class="triage-actionbar">
        <div class="triage-pager-nav">
          <button type="button" class="triage-btn" disabled={loading || offset === 0} onclick={() => load(sort, Math.max(0, offset - LIMIT))}>
            {t('triage.prev')}
          </button>
          <span class="cnt">{pageIndex} / {pageCount}</span>
          <button type="button" class="triage-btn" disabled={loading || data?.next_offset == null} onclick={() => load(sort, data.next_offset)}>
            {t('triage.next')}
          </button>
        </div>
        <button type="button" class="primary triage-reviewed" disabled={saving || loading} onclick={markPageReviewed} title={t('triage.pageReviewedHint')}>
          <span>{t('triage.pageReviewed')}</span><kbd>n</kbd>
        </button>
      </footer>
    </div>
  {/if}
</section>

<style>
  .triage { padding: var(--ga-space-6) var(--ga-gutter) 0; }
  .triage-topline { display: flex; align-items: center; gap: 20px; min-height: 32px; }
  .triage-meta { margin-left: auto; display: flex; align-items: center; gap: 6px; font-size: var(--ga-text-sm); color: var(--muted); font-variant-numeric: tabular-nums; white-space: nowrap; }
  .meta-suspect { color: var(--uncertain); }
  .meta-err { color: var(--wrong); }
  .triage-heading { margin: var(--ga-space-4) 0 var(--ga-space-4); }
  .triage-heading h1 { font-size: var(--ga-text-2xl); font-weight: 500; letter-spacing: -.5px; line-height: 1.25; }
  .triage-toolbar { display: flex; flex-wrap: wrap; align-items: center; gap: 12px 20px; border-top: 1px solid var(--line); border-bottom: 1px solid var(--line); padding: 12px 0; margin-bottom: var(--ga-space-4); }
  .triage-ocr-filter { display: inline-flex; align-items: center; height: 33px; padding: 2px; border: 1px solid var(--line); border-radius: 8px; background: transparent; box-sizing: border-box; flex-shrink: 0; transition: border-color .15s; }
  .triage-ocr-filter.has-active { border-color: color-mix(in srgb, var(--accent) 55%, var(--line)); }
  .triage-ocr-filter .tf-label { display: inline-flex; align-items: center; height: 27px; margin: 0; padding: 0 8px 0 9px; font-size: 12px; font-weight: 500; color: var(--muted); white-space: nowrap; user-select: none; line-height: 1; }
  .triage-ocr-filter.has-active .tf-label { color: var(--ink-soft); }
  .triage-ocr-filter .tf-divider { width: 1px; height: 14px; background: var(--line); flex: none; margin-right: 2px; }
  .triage-ocr-filter .tf-options { display: inline-flex; align-items: center; gap: 2px; }
  .triage-ocr-filter button { display: inline-flex; align-items: center; gap: 4px; height: 27px; border: 0; border-radius: 6px; background: transparent; padding: 0 8px; font-size: 12px; line-height: 1; color: var(--ink-soft); white-space: nowrap; cursor: pointer; transition: background-color .12s, color .12s; }
  .triage-ocr-filter button:hover:not(:disabled) { background: var(--accent-light); color: var(--ink); }
  .triage-ocr-filter button.active { background: var(--accent-light); color: var(--accent); font-weight: 500; }
  .triage-ocr-filter small { font-size: 11px; color: var(--muted); font-variant-numeric: tabular-nums; }
  .triage-ocr-filter button.active small { color: var(--accent); }
  .triage-keys { display: inline-flex; gap: 2px; }
  .triage-btn { border: 1px solid var(--line); background: var(--surface); color: var(--ink); font-size: var(--ga-text-md); padding: 8px 13px; border-radius: var(--ga-radius-sm); }
  .triage-btn:hover:not(:disabled) { border-color: var(--line-strong); }
  .triage-empty { color: var(--muted); text-align: center; padding: 64px 0; font-size: var(--ga-text-base); }

  .triage-grp { all: unset; box-sizing: border-box; width: 100%; margin: 18px 0 8px; display: flex; align-items: baseline; gap: 10px; padding: 6px 4px; border-bottom: 1px solid var(--line); cursor: pointer; transition: background .14s; }
  .triage-grp:first-child { margin-top: 4px; }
  .triage-grp:hover { background: var(--surface-subtle); }
  .triage-grp:focus-visible { outline: 3px solid var(--focus-ring); outline-offset: 2px; border-radius: var(--ga-radius-xs); }
  .triage-grp .chev { color: var(--muted); font-size: var(--ga-text-md); transition: transform .15s; transform: rotate(90deg); display: inline-block; }
  .triage-grp.folded .chev { transform: none; }
  .triage-grp.folded { opacity: .65; margin: 4px 0; }
  .triage-grp.folded:hover { opacity: 1; }
  .triage-grp b { font-family: var(--char-font); font-size: 22px; font-weight: 500; line-height: 1.1; }
  .triage-grp .cnt { font-family: var(--ga-font-mono); font-size: var(--ga-text-sm); color: var(--muted); font-variant-numeric: tabular-nums; }
  .triage-grp .mk { font-size: var(--ga-text-xs); color: var(--wrong); background: var(--wrong-light); padding: 2px 7px; border-radius: var(--ga-radius-full); }
  .triage-grp .ok { color: var(--good); font-weight: 600; margin-inline-start: auto; }

  .triage-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(96px, 1fr)); gap: 8px; }
  .triage-tile { position: relative; display: grid; grid-template-rows: 84px auto; border: 1.5px solid transparent; border-radius: var(--ga-radius-sm); background: var(--surface-sunken); cursor: pointer; overflow: hidden; padding: 0; font: inherit; color: inherit; text-align: center; transition: border-color .13s, background .13s; }
  .triage-tile:hover { border-color: var(--line-hover); background: var(--accent-tile); }
  .triage-tile:focus-visible { outline: 3px solid var(--focus-ring); outline-offset: 2px; z-index: 1; }
  .triage-tile :global(.triage-img) { width: 100%; height: 84px; padding: 6px; object-fit: contain; display: block; }
  .triage-tile .lbl { font-family: var(--char-font); font-size: var(--ga-text-xl); line-height: 1.45; border-top: 1px solid var(--line); background: var(--surface); padding: 1px 4px; }
  .triage-tile .lbl s { color: var(--muted); font-size: var(--ga-text-md); margin-inline-end: 3px; }
  .triage-tile.suspect { border-color: var(--uncertain); }
  .triage-tile.ok { border-color: var(--good); background: var(--good-light); opacity: .7; }
  .triage-tile.label { border-color: var(--accent); background: var(--accent-light); }
  .triage-tile.label .lbl { color: var(--accent); }
  .triage-tile.crop { border-color: var(--wrong); background: var(--wrong-light); }
  .triage-tile.merged { border-color: var(--uncertain); background: var(--uncertain-light); }
  .triage-tile.illegible { border-color: var(--line-strong); background: var(--surface-skipped); }
  .triage-tile.damaged { border-color: var(--fault); background: var(--wrong-light); }
  .triage-tile .tag { position: absolute; top: 4px; right: 4px; font-size: var(--ga-text-xs); font-weight: 600; padding: 1px 6px; border-radius: var(--ga-radius-xs); color: var(--on-color); background: var(--wrong-solid); z-index: 1; }
  .triage-tile.merged .tag { background: var(--uncertain); }
  .triage-tile.illegible .tag { background: var(--muted); }
  .triage-tile.damaged .tag { background: var(--fault); }
  .triage-tile .sus { position: absolute; top: 4px; left: 4px; width: 18px; height: 18px; display: grid; place-items: center; border-radius: var(--ga-radius-xs); background: var(--uncertain-badge); color: var(--uncertain-ink); font-size: var(--ga-text-sm); font-weight: 700; z-index: 1; }

  .triage-actionbar { position: sticky; bottom: 0; z-index: 3; background: var(--overlay-page); backdrop-filter: blur(15px); border-top: 1px solid var(--line); display: flex; align-items: center; justify-content: space-between; gap: 16px; margin-top: var(--ga-space-6); padding: 16px 0 22px; }
  .triage-pager-nav { display: flex; align-items: center; gap: 10px; }
  .triage-pager-nav .cnt { font-family: var(--ga-font-mono); font-size: var(--ga-text-sm); color: var(--muted); font-variant-numeric: tabular-nums; }
  .triage-reviewed { gap: 16px; padding: 11px 18px; font-size: var(--ga-text-base); }
  .triage-reviewed span { font-size: inherit; }
  .triage-reviewed kbd { font-family: var(--ga-font-mono); font-size: var(--ga-text-xs); padding: 1px 6px; border: 1px solid rgb(255 255 255 / 35%); border-radius: var(--ga-radius-xs); color: var(--on-color); }

  @media (max-width: 720px) {
    .triage { padding: 18px 20px 0; }
    .triage-keys { display: none; }
  }
</style>
