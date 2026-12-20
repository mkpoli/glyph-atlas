<script>
  import { untrack, tick } from 'svelte'
  import { replaceState } from '$app/navigation'
  import Glyph from '../components/Glyph.svelte'
  import { request } from '../lib/client.js'
  import { bookTriage } from '../lib/pages.js'
  import { findSpatialCandidate } from '../lib/spatialNav.js'
  import { t, localize } from '../lib/i18n.svelte.js'
  import { useSession } from '../lib/session.svelte.js'

  const LIMIT = 120
  const ROUND_MAX = 144

  let { bookId = '', initial = null, initialSort = 'label', initialOffset = 0 } = $props()
  const session = useSession()

  let data = $state(untrack(() => initial?.book?.id === bookId ? initial : null))
  let sort = $state(untrack(() => initialSort))
  let offset = $state(untrack(() => initialOffset))
  let loading = $state(false)
  let error = $state('')
  let statusText = $state('')
  let statusError = $state(false)
  let saving = $state(false)
  let closed = false
  let generation = 0

  // Per-crop verdicts made in this session: id -> { verdict, label?, roundId?, damageRevision?, damaged? }
  let decisions = $state({})
  // Folded group keys on the current page.
  let folded = $state({})
  // Undo stack: [{ type: 'round', roundIds, items, prev } | { type: 'damage', id, prevDamaged, damageRevision }]
  let undoStack = $state([])
  let savedCount = $derived(Object.keys(decisions).length)

  // Roving tabindex active tile id
  let activeId = $state(null)
  let gridEl = $state(null)

  // Inline edit dialog state
  let dialogEl = $state(null)
  let inputEl = $state(null)
  let editing = $state(null)
  let editLabel = $state('')

  const items = $derived(data?.items ?? [])
  const families = $derived(data?.families ?? {})
  const total = $derived(data?.total ?? 0)
  const suspectCount = $derived(data?.suspect_count ?? 0)

  const groups = $derived.by(() => {
    if (!items.length) return []
    if (sort === 'suspect') return [{ key: null, items }]
    const out = []
    for (const item of items) {
      const key = sort === 'label'
        ? (item.label || '·')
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

  // Safari fallback for <dialog closedby="any"> light-dismiss
  $effect(() => {
    const dlg = dialogEl
    if (!dlg || typeof HTMLDialogElement === 'undefined' || 'closedBy' in HTMLDialogElement.prototype) return
    const outside = (e) => {
      const r = dlg.getBoundingClientRect()
      return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom
    }
    let pressedOutside = false
    const onDown = (e) => { pressedOutside = outside(e) }
    const onUp = (e) => { if (pressedOutside && outside(e)) dlg.close('') }
    dlg.addEventListener('pointerdown', onDown)
    dlg.addEventListener('pointerup', onUp)
    return () => {
      dlg.removeEventListener('pointerdown', onDown)
      dlg.removeEventListener('pointerup', onUp)
    }
  })

  async function load(nextSort = sort, nextOffset = offset) {
    const current = ++generation
    loading = true
    error = ''
    try {
      const result = await bookTriage(bookId, { sort: nextSort, offset: nextOffset, limit: LIMIT })
      if (closed || current !== generation) return
      data = result
      sort = result.sort
      offset = result.offset
      folded = {}
      const url = new URL(location.href)
      url.searchParams.set('sort', sort)
      if (offset > 0) url.searchParams.set('offset', String(offset))
      else url.searchParams.delete('offset')
      replaceState(url, {})
    } catch (e) {
      if (!closed && current === generation) error = e.message || t('triage.loadFailed')
    } finally {
      if (!closed && current === generation) loading = false
    }
  }

  $effect(() => {
    const id = bookId
    closed = false
    if (id && initial?.book?.id === id) {
      data = initial
      sort = initialSort
      offset = initialOffset
    } else if (id) {
      untrack(() => load(sort, 0))
    }
    return () => { closed = true }
  })

  function cropAnswer(item, verdict, issue = null, character = null) {
    const base = {
      id: item.id,
      revision: item.revision ?? 0,
      ...(item.image_sha256 ? { image_sha256: item.image_sha256 } : {}),
      ...(item.source_revision != null ? { source_revision: item.source_revision } : {}),
      verdict,
    }
    if (issue) base.issue = issue
    if (character) base.character = character
    return base
  }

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

  async function submitVerdict(item, kind, newLabel = null) {
    if (saving) return
    const existing = decisions[item.id]
    // Pressing the same single-crop verdict again undoes it if it is the top undo entry.
    if (existing && existing.verdict === kind && kind !== 'label' && undoStack.length) {
      const top = undoStack[undoStack.length - 1]
      if (top.type === 'round' && top.items.length === 1 && top.items[0] === item.id) {
        return undoLast()
      }
    }
    if (kind === 'damaged') return toggleDamage(item)

    saving = true
    statusError = false
    statusText = t('triage.saving')
    try {
      await ensureWriter()
      const roundId = uuid()
      let answer
      if (kind === 'ok') answer = cropAnswer(item, 'match')
      else if (kind === 'crop') answer = cropAnswer(item, 'wrong', 'crop')
      else if (kind === 'merged') answer = cropAnswer(item, 'wrong', 'merged')
      else if (kind === 'illegible') answer = cropAnswer(item, 'unsure')
      else if (kind === 'label') answer = cropAnswer(item, 'wrong', 'character', newLabel)
      else return

      await request('/atlas/rounds', {
        id: roundId,
        answers: [answer],
        seen: [item.id],
        skipped: [],
      })
      const prev = decisions[item.id] ?? null
      decisions = {
        ...decisions,
        [item.id]: { verdict: kind, label: newLabel ?? undefined, roundId },
      }
      undoStack = [...undoStack, { type: 'round', roundIds: [roundId], items: [item.id], prev: { [item.id]: prev } }]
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
    if (!unmarked.length) {
      if (groupKey !== null) folded = { ...folded, [groupKey]: true }
      return true
    }
    if (saving) return false
    saving = true
    statusError = false
    statusText = t('triage.saving')
    try {
      await ensureWriter()
      const roundIds = []
      const prev = {}
      const nextDecisions = { ...decisions }
      for (let i = 0; i < unmarked.length; i += ROUND_MAX) {
        const chunk = unmarked.slice(i, i + ROUND_MAX)
        const roundId = uuid()
        await request('/atlas/rounds', {
          id: roundId,
          answers: chunk.map(item => cropAnswer(item, 'match')),
          seen: chunk.map(item => item.id),
          skipped: [],
        })
        roundIds.push(roundId)
        for (const item of chunk) {
          prev[item.id] = null
          nextDecisions[item.id] = { verdict: 'ok', roundId }
        }
      }
      decisions = nextDecisions
      if (groupKey !== null) folded = { ...folded, [groupKey]: true }
      undoStack = [...undoStack, { type: 'round', roundIds, items: unmarked.map(i => i.id), prev, groupKey }]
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
      if (entry.type === 'round') {
        for (const roundId of [...entry.roundIds].reverse()) {
          await request(`/atlas/rounds/${encodeURIComponent(roundId)}/undo`, {})
        }
        const next = { ...decisions }
        for (const id of entry.items) {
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
        const next = { ...decisions }
        if (!entry.prevDamaged && next[entry.id]?.verdict === 'damaged') delete next[entry.id]
        else if (next[entry.id]) next[entry.id] = { ...next[entry.id], damaged: entry.prevDamaged, damageRevision: res?.damage_revision ?? entry.damageRevision + 1 }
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

  async function openEdit(item) {
    activeId = item.id
    editing = item
    editLabel = decisions[item.id]?.label ?? item.label ?? ''
    await tick()
    if (dialogEl && !dialogEl.open) {
      dialogEl.showModal()
      inputEl?.focus()
      inputEl?.select()
    }
  }

  function onDialogClose() {
    if (!dialogEl) return
    const action = dialogEl.returnValue
    dialogEl.returnValue = ''
    const item = editing
    editing = null
    if (!item || !action || action === 'close') return
    if (action === 'label') {
      const next = editLabel.trim()
      if (!next) return
      if (next === (item.label ?? '')) submitVerdict(item, 'ok')
      else submitVerdict(item, 'label', next)
    } else if (['crop', 'merged', 'illegible', 'damaged'].includes(action)) {
      submitVerdict(item, action)
    }
  }

  function pickCandidate(ch) {
    editLabel = ch
    if (dialogEl?.open) dialogEl.close('label')
  }

  function contextStyle(item) {
    const b = item?.context_box
    if (!b || b.w == null || b.h == null) return ''
    return `left:${b.x * 100}%;top:${b.y * 100}%;width:${b.w * 100}%;height:${b.h * 100}%`
  }

  function handleGridKeydown(e) {
    if (dialogEl?.open) return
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
  <header class="triage-bar">
    <a class="quiet-link" href={localize('/books/' + encodeURIComponent(bookId))}>← {t('triage.backToBook')}</a>
    <h1 class="triage-title" lang="ja">{data?.book?.title || bookId}</h1>
    <span class="triage-spacer"></span>
    <span class="triage-keys" aria-hidden="true">
      <kbd>↵</kbd> <kbd>x</kbd> <kbd>m</kbd> <kbd>i</kbd> <kbd>d</kbd> <kbd>o</kbd> <kbd>u</kbd> <kbd>f</kbd> <kbd>n</kbd>
    </span>
    <div class="triage-seg" role="group" aria-label={t('triage.sort.label')}>
      <button type="button" aria-pressed={sort === 'label'} disabled={loading} onclick={() => load('label', 0)}>{t('triage.sort.byLabel')}</button>
      <button type="button" aria-pressed={sort === 'suspect'} disabled={loading} onclick={() => load('suspect', 0)}>{t('triage.sort.bySuspect')}</button>
      <button type="button" aria-pressed={sort === 'reading'} disabled={loading} onclick={() => load('reading', 0)}>{t('triage.sort.byReading')}</button>
    </div>
    <span class="triage-pill">{t('triage.pendingCount', { count: total })}</span>
    {#if suspectCount > 0}
      <span class="triage-pill suspect">{t('triage.suspectCount', { count: suspectCount })}</span>
    {/if}
    <span class="triage-pill" class:err={statusError}>
      {statusText || t('triage.savedCount', { count: savedCount })}
    </span>
    {#if undoStack.length > 0}
      <button type="button" class="triage-btn" disabled={saving} onclick={undoLast}>{t('triage.undo')}</button>
    {/if}
  </header>

  {#if error}
    <div class="error-message" role="alert">
      {error}
      <button type="button" onclick={() => load(sort, offset)}>{t('common.retry')}</button>
    </div>
  {/if}

  {#if loading && !items.length}
    <p class="triage-empty">{t('common.loading')}</p>
  {:else if !items.length}
    <p class="triage-empty">{t('triage.empty')}</p>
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
                  {#if verdict === 'label'}
                    <s>{item.label || '·'}</s>{dec.label}
                  {:else}
                    {item.label || '·'}
                  {/if}
                </span>
              </button>
            {/each}
          </div>
        {/if}
      {/each}

      <footer class="triage-pager">
        <button type="button" class="triage-btn" disabled={loading || offset === 0} onclick={() => load(sort, Math.max(0, offset - LIMIT))}>
          {t('triage.prev')}
        </button>
        <span class="cnt">{pageIndex} / {pageCount}</span>
        <button type="button" class="triage-btn" disabled={loading || data?.next_offset == null} onclick={() => load(sort, data.next_offset)}>
          {t('triage.next')}
        </button>
        <span class="triage-spacer"></span>
        <button type="button" class="triage-btn primary" disabled={saving || loading} onclick={markPageReviewed} title={t('triage.pageReviewedHint')}>
          {t('triage.pageReviewed')} <kbd>n</kbd>
        </button>
      </footer>
    </div>
  {/if}
</section>

<dialog class="triage-dialog" closedby="any" aria-labelledby="triage-ed-title" bind:this={dialogEl} onclose={onDialogClose}>
  {#if editing}
    <form method="dialog" class="triage-form">
      <div class="triage-ed" class:has-ctx={Boolean(editing.context_image)}>
        <div class="ed-crop">
          <Glyph item={editing} class="ed-glyph" eager />
        </div>
        {#if editing.context_image}
          <div class="ed-ctx">
            <img src={editing.context_image} alt="" />
            {#if editing.context_box}<i style={contextStyle(editing)}></i>{/if}
          </div>
        {/if}
        <div class="ed-col">
          <div class="ed-meta">
            <h1 id="triage-ed-title">{editing.id}{#if editing.page_number != null} · p.{editing.page_number}{/if}</h1>
            <a href={localize('/crop/' + encodeURIComponent(editing.id))} target="_blank" rel="noopener">{t('triage.openCrop')} ↗</a>
          </div>
          <input
            type="text"
            class="ed-input"
            bind:this={inputEl}
            bind:value={editLabel}
            autocomplete="off"
            aria-label={t('triage.labelInput')}
          />
          {#if families[editing.label]?.length}
            <div class="ed-cands">
              {#each families[editing.label] as ch}
                <button type="button" class:cur={ch === editLabel} onclick={() => pickCandidate(ch)} lang="ja">{ch}</button>
              {/each}
            </div>
          {/if}
        </div>
      </div>
      <div class="ed-acts">
        <button class="triage-btn primary" value="label" type="submit">{t('triage.save')} <kbd>↵</kbd></button>
        <button class="triage-btn bad" value="crop" type="submit">{t('triage.action.crop')} <kbd>x</kbd></button>
        <button class="triage-btn mer" value="merged" type="submit">{t('triage.action.merged')} <kbd>m</kbd></button>
        <button class="triage-btn unk" value="illegible" type="submit">{t('triage.action.illegible')} <kbd>i</kbd></button>
        <button class="triage-btn dmg" value="damaged" type="submit">{t('triage.action.damaged')} <kbd>d</kbd></button>
        <span class="triage-spacer"></span>
        <button class="triage-btn" value="close" type="submit">{t('common.close')}</button>
      </div>
    </form>
  {/if}
</dialog>

<style>
  .triage { max-width: 1360px; margin: 0 auto; padding: 12px 16px 64px; }
  .triage-bar { display: flex; flex-wrap: wrap; align-items: center; gap: 8px 12px; padding-bottom: 12px; border-bottom: 1px solid var(--line); margin-bottom: 12px; }
  .triage-title { font-size: 16px; font-weight: 600; margin: 0; }
  .triage-spacer { flex: 1; }
  .triage-keys { display: inline-flex; gap: 4px; color: var(--muted); font-size: 11px; }
  .triage-bar kbd, .triage-pager kbd, .ed-acts kbd { font: 11px var(--mono, monospace); padding: 1px 5px; border: 1px solid var(--line); border-bottom-width: 2px; border-radius: 4px; color: var(--muted); }
  .primary kbd { color: #fff; border-color: rgb(255 255 255 / 40%); }
  .triage-seg { display: inline-flex; border: 1px solid var(--line); border-radius: 7px; overflow: hidden; background: var(--surface); }
  .triage-seg button { border: 0; background: none; color: var(--muted); font: inherit; font-size: 13px; padding: 5px 10px; cursor: pointer; }
  .triage-seg button[aria-pressed='true'] { background: var(--accent-light); color: var(--accent); font-weight: 600; }
  .triage-pill { font-size: 12px; color: var(--muted); padding: 4px 10px; border: 1px solid var(--line); border-radius: 999px; font-variant-numeric: tabular-nums; white-space: nowrap; }
  .triage-pill.suspect { color: var(--uncertain, #996c1f); border-color: var(--uncertain, #996c1f); }
  .triage-pill.err { color: var(--wrong); border-color: var(--wrong); }
  .triage-btn { border: 1px solid var(--line); background: var(--surface); color: var(--ink); font: inherit; font-size: 13px; padding: 6px 12px; border-radius: 7px; cursor: pointer; white-space: nowrap; }
  .triage-btn:hover:not(:disabled) { border-color: var(--line-strong); }
  .triage-btn:disabled { opacity: .5; cursor: default; }
  .triage-btn.primary { background: var(--accent-solid, #6356e5); border-color: var(--accent-solid, #6356e5); color: #fff; }
  .triage-empty { color: var(--muted); text-align: center; padding: 48px 0; }

  .triage-grp { all: unset; box-sizing: border-box; width: 100%; margin: 12px 0 6px; display: flex; align-items: center; gap: 8px; padding: 6px 8px; border-radius: 7px; cursor: pointer; background: var(--surface); border: 1px solid var(--line); }
  .triage-grp:hover { border-color: var(--line-strong); }
  .triage-grp:focus-visible { outline: 2px solid var(--accent); }
  .triage-grp .chev { color: var(--muted); transition: transform .15s; transform: rotate(90deg); }
  .triage-grp.folded .chev { transform: none; }
  .triage-grp.folded { opacity: .7; }
  .triage-grp b { font-size: 20px; font-weight: 500; line-height: 1; }
  .triage-grp .cnt { font-size: 12px; color: var(--muted); font-variant-numeric: tabular-nums; }
  .triage-grp .mk { font-size: 11px; color: var(--wrong); background: var(--wrong-light); padding: 1px 6px; border-radius: 999px; }
  .triage-grp .ok { color: var(--good, #458665); font-weight: 700; margin-inline-start: auto; }

  .triage-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(86px, 1fr)); gap: 6px; }
  .triage-tile { position: relative; display: grid; grid-template-rows: 74px auto; border: 1px solid var(--line); border-radius: 7px; background: var(--surface); cursor: pointer; overflow: hidden; padding: 0; font: inherit; color: inherit; text-align: center; }
  .triage-tile:hover { border-color: var(--line-strong); }
  .triage-tile:focus-visible { outline: 2px solid var(--accent); outline-offset: 1px; }
  .triage-tile :global(.triage-img) { width: 100%; height: 74px; object-fit: contain; display: block; }
  .triage-tile .lbl { font-size: 17px; line-height: 1.45; border-top: 1px solid var(--line); }
  .triage-tile .lbl s { color: var(--muted); font-size: 12px; margin-inline-end: 3px; }
  .triage-tile.suspect { border-color: var(--uncertain, #996c1f); }
  .triage-tile.ok { border-color: light-dark(#9ec9b0, #2f5c43); opacity: .72; }
  .triage-tile.label { border-color: var(--accent); background: var(--accent-light); }
  .triage-tile.crop { border-color: var(--wrong); background: var(--wrong-light); }
  .triage-tile.merged { border-color: var(--uncertain, #996c1f); }
  .triage-tile.illegible { border-color: var(--line-strong); background: var(--surface-sunken); }
  .triage-tile.damaged { border-color: light-dark(#b04408, #ff9748); }
  .triage-tile .tag { position: absolute; top: 3px; right: 3px; font-size: 10px; font-weight: 600; padding: 1px 5px; border-radius: 4px; color: #fff; background: var(--wrong); z-index: 1; }
  .triage-tile.merged .tag { background: var(--uncertain, #996c1f); }
  .triage-tile.illegible .tag { background: var(--muted); }
  .triage-tile.damaged .tag { background: light-dark(#b04408, #d96b27); }
  .triage-tile .sus { position: absolute; top: 3px; left: 3px; width: 17px; height: 17px; display: grid; place-items: center; border-radius: 4px; background: var(--uncertain, #996c1f); color: #fff; font-size: 11px; font-weight: 700; z-index: 1; }

  .triage-pager { display: flex; align-items: center; gap: 10px; margin-top: 20px; padding-top: 12px; border-top: 1px solid var(--line); }
  .triage-pager .cnt { font-size: 12px; color: var(--muted); font-variant-numeric: tabular-nums; }

  .triage-dialog { border: 1px solid var(--line); border-radius: 14px; background: var(--surface); color: var(--ink); padding: 0; width: min(920px, 95vw); box-shadow: 0 20px 60px rgb(0 0 0 / 35%); }
  .triage-dialog:modal { overscroll-behavior: contain; }
  .triage-dialog::backdrop { background: rgb(0 0 0 / 55%); overflow: hidden; overscroll-behavior: contain; }
  .triage-ed { display: grid; grid-template-columns: 180px minmax(220px, 1fr); gap: 16px; padding: 16px; align-items: start; }
  .triage-ed.has-ctx { grid-template-columns: 180px auto minmax(220px, 1fr); }
  .ed-crop { border: 1px solid var(--line); border-radius: 7px; height: 196px; display: grid; place-items: center; background: var(--surface-tile); overflow: hidden; }
  .ed-crop :global(.ed-glyph) { width: 100%; height: 192px; object-fit: contain; }
  .ed-ctx { position: relative; max-width: 100%; overflow: hidden; border-radius: 7px; border: 1px solid var(--line); line-height: 0; }
  .ed-ctx img { height: min(420px, 58vh); max-width: 100%; object-fit: contain; display: block; }
  .ed-ctx i { position: absolute; outline: 2px solid var(--wrong); outline-offset: 1px; box-shadow: 0 0 0 999px rgb(0 0 0 / 18%); }
  .ed-col { display: grid; gap: 10px; align-content: start; }
  .ed-meta { display: flex; gap: 10px; align-items: baseline; justify-content: space-between; }
  .ed-meta h1 { font-size: 13px; font-family: var(--mono, monospace); font-weight: 500; color: var(--muted); margin: 0; }
  .ed-meta a { font-size: 12px; color: var(--accent); }
  .ed-input { width: 100%; font-size: 26px; padding: 6px 12px; border: 1px solid var(--line); border-radius: 7px; background: var(--surface-sunken); color: var(--ink); }
  .ed-cands { display: flex; flex-wrap: wrap; gap: 6px; max-height: 150px; overflow: auto; }
  .ed-cands button { font-size: 20px; min-width: 40px; height: 40px; border: 1px solid var(--line); border-radius: 7px; background: var(--surface-tile); color: var(--ink); cursor: pointer; }
  .ed-cands button:hover, .ed-cands button.cur { border-color: var(--accent); background: var(--accent-light); }
  .ed-acts { display: flex; gap: 8px; flex-wrap: wrap; padding: 12px 16px; border-top: 1px solid var(--line); background: var(--surface-sunken); }
  .ed-acts .bad { color: var(--wrong); }
  .ed-acts .mer { color: var(--uncertain, #996c1f); }
  .ed-acts .unk { color: var(--muted); }
  .ed-acts .dmg { color: light-dark(#b04408, #ff9748); }

  @media (max-width: 720px) {
    .triage-keys { display: none; }
    .triage-ed { grid-template-columns: 1fr; }
    .ed-crop { height: 120px; }
    .ed-ctx img { height: 260px; }
  }
</style>
