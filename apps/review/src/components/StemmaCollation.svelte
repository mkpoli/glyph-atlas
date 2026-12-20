<script>
  import { onMount, onDestroy, tick } from 'svelte'
  import { page } from '$app/state'
  import { replaceState } from '$app/navigation'
  import { t, localize, formatNumber } from '$lib/i18n.svelte.js'
  import { request, stored, remember, forget } from '$lib/client.js'
  import { useSession } from '$lib/session.svelte.js'
  import { pageRecord } from '$lib/pages.js'
  import { placeBeside } from '$lib/popoverPlace.js'
  import { BATCH, CATEGORIES, FILTERS, alignEditions, answered, applyAction, filterCounts, inFilter, isEmpty, keyAction, mergeAnswers, outline, progress, stripWindow } from '$lib/collation.js'

  // Headword collation across two printings of any multi-edition work: the curated 篇海 成化×正德
  // concordance (`scripts/build_pianhai_collation.py`) or any pair of editions from R2 headword
  // streams (`scripts/build_collation_editions.py`).
  let { work = 'pianhai', editions = [] } = $props()

  const session = useSession()
  const SIDES = ['c', 'z']
  const LOOKAHEAD = 3
  const editionCache = new Map()

  const hasCurated = $derived(work === 'pianhai')
  const canPickPair = $derived(editions.length >= 2)
  let useCurated = $state(false)
  let leftEd = $state(''), rightEd = $state('')
  let workKey = $state('pianhai')
  const storeKey = (wk = workKey) => `atlas.collation.${wk}`
  const outboxKey = (wk = workKey) => `atlas.collation.${wk}.outbox`

  // The pairs never change once loaded, and a filter's list is replaced whole, so neither is made deeply reactive.
  let data = $state.raw(null), failed = $state(false)
  let answers = $state({})
  let addedPairs = $state.raw(new Set())
  let filter = $state('todo'), index = $state(0), view = $state.raw([])
  let tallies = $state({}), records = $state({})
  let saving = $state(0), saveFailed = $state(false)
  let pages = $state(null)
  let tip = $state(null), tipEl = $state(null)
  let history = []
  const pending = new Map()
  let flushTimer = null, tallyTimer = null, pagesTimer = null, synced = null, syncedWork = null, closed = false
  let onServer = new Set()
  let loadSeq = 0

  const signedIn = $derived(Boolean(session.state.user && !session.state.user.anonymous))
  const items = $derived(data?.items ?? [])
  const byPair = $derived(new Map(items.map(item => [item.id, item])))
  const current = $derived(view[index] ?? null)
  const mine = $derived(current ? answers[current.id] ?? null : null)
  const tally = $derived(current ? tallies[current.id] ?? null : null)
  const counted = $derived(progress(answers))
  const counts = $derived(filterCounts(items, answers, addedPairs))
  const labelOf = id => t(`stemma.collation.label.${id}`)
  const sideName = side => {
    if (side === 'c') return data?.leftLabel || t('stemma.collation.chenghua')
    return data?.rightLabel || t('stemma.collation.zhengde')
  }

  function rebuild(keep = true) {
    const was = view[index]?.id
    view = items.filter(item => inFilter(filter, item, answers[item.id], addedPairs))
    const at = keep && was ? view.findIndex(item => item.id === was) : -1
    index = at >= 0 ? at : 0
  }

  function syncUrl() {
    try {
      const url = new URL(window.location.href)
      url.searchParams.set('filter', filter)
      if (!useCurated && leftEd && rightEd) {
        url.searchParams.set('left', leftEd)
        url.searchParams.set('right', rightEd)
      } else {
        url.searchParams.delete('left')
        url.searchParams.delete('right')
      }
      if (current) url.searchParams.set('head', current.id)
      else url.searchParams.delete('head')
      replaceState(url, {})
    } catch {}
  }

  // -- answers ------------------------------------------------------------------------------------

  const keepOutbox = (wk = workKey) => {
    if (synced) remember(outboxKey(wk), { user: synced, answers: Object.fromEntries(pending) })
  }

  function queue(answer) {
    pending.set(answer.pair, answer)
    keepOutbox()
    // While a failed send waits to be retried, the retry sends this too.
    if (saveFailed) return
    clearTimeout(flushTimer)
    flushTimer = setTimeout(flush, pending.size >= BATCH ? 0 : 2000)
  }

  function record(answer) {
    answers[answer.pair] = answer
    if (signedIn && synced) queue(answer)
    else if (signedIn) pending.set(answer.pair, answer)
    else {
      remember(storeKey(), Object.fromEntries(Object.entries(answers).filter(([, a]) => !isEmpty(a))))
    }
  }

  // A batch stays in the outbox until the site confirms it. A refused batch (4xx other than 429) would
  // be refused again, so it is dropped; anything else is sent again later.
  async function flush({ keepalive = false } = {}) {
    clearTimeout(flushTimer)
    const user = synced
    const wk = workKey
    if (!pending.size || !signedIn || !user || session.state.user?.id !== user) return
    const batch = [...pending.values()].slice(0, BATCH)
    for (const answer of batch) pending.delete(answer.pair)
    saving += 1
    let retry = false
    try {
      const result = await request('/api/collation/answers', { work: wk, answers: batch }, keepalive ? { keepalive: true } : {})
      saveFailed = false
      if (wk !== workKey) return
      for (const answer of batch) onServer.add(answer.pair)
      if (result?.tally && batch.length === 1) {
        const pair = batch[0].pair
        tallies[pair] = result.tally
        const hasAdded = Boolean(result.tally.labels?.added)
        if (hasAdded !== addedPairs.has(pair)) {
          const next = new Set(addedPairs)
          if (hasAdded) next.add(pair)
          else next.delete(pair)
          addedPairs = next
          if (filter === 'added') rebuild()
        }
      } else {
        for (const answer of batch) delete tallies[answer.pair]
        if (batch.some(a => a.label === 'added' || addedPairs.has(a.pair))) {
          fetch(`/api/collation/added?work=${encodeURIComponent(wk)}`, { headers: { accept: 'application/json' }, cache: 'no-store' })
            .then(r => r.ok ? r.json() : null)
            .then(body => {
              if (!closed && wk === workKey && Array.isArray(body?.pairs)) {
                addedPairs = new Set(body.pairs)
                if (filter === 'added') rebuild()
              }
            })
            .catch(() => {})
        }
      }
    } catch (error) {
      const status = error?.status ?? 0
      retry = !status || status === 429 || status >= 500
      // A newer answer to the same pair made meanwhile goes in its place.
      if (retry && synced === user && wk === workKey) for (const answer of batch) if (!pending.has(answer.pair)) pending.set(answer.pair, answer)
      if (wk === workKey) saveFailed = retry
    } finally {
      saving -= 1
      if (synced === user && wk === workKey) keepOutbox(wk)
      if (closed || wk !== workKey) return
      if (retry) flushTimer = setTimeout(() => { saveFailed = false; flush() }, 15000)
      else if (pending.size) flushTimer = setTimeout(flush, 2000)
    }
  }

  // Who reads decides where answers are kept: an account reads its own from the site and sends what
  // this browser kept meanwhile; anyone else plays from this browser's.
  async function syncAnswers(user, previous, wk) {
    // Another account's unsent answers and undo steps are not this reader's.
    if (previous) { pending.clear(); history = []; onServer = new Set() }
    const local = stored(storeKey(wk), {})
    if (!user) { answers = local; rebuild(); return }
    // Answers given while this loads are in `answers` already; a previous account's are not carried.
    const carried = previous ? {} : answers
    const outbox = stored(outboxKey(wk), null)
    const unsent = outbox?.user === user ? outbox.answers ?? {} : {}
    try {
      const { answers: list } = await request(`/api/collation/mine?work=${encodeURIComponent(wk)}`)
      if (synced !== user || workKey !== wk) return
      const server = Object.fromEntries(list.map(answer => [answer.pair, answer]))
      onServer = new Set(list.map(answer => answer.pair))
      const { merged, newer } = mergeAnswers(server, { ...unsent, ...local, ...carried })
      answers = Object.fromEntries(Object.entries(merged).filter(([pair]) => byPair.has(pair)))
      for (const pair of newer) if (byPair.has(pair)) pending.set(pair, merged[pair])
      keepOutbox(wk)
      forget(storeKey(wk))
      rebuild()
      if (pending.size) flush()
    } catch { saveFailed = true }
  }

  $effect(() => {
    const user = signedIn ? session.state.user.id : null
    if (!data || !session.state.ready || (synced === user && syncedWork === workKey)) return
    const previous = synced
    synced = user
    syncedWork = workKey
    syncAnswers(user, previous, workKey)
  })

  function act(action) {
    const item = current
    if (action === 'undo') return undo()
    if (action === 'prev') return go(index - 1)
    if (action === 'next') return go(index + 1)
    if (!item) return
    const prev = answers[item.id] ?? null
    history.push({ pair: item.id, prev })
    const next = applyAction(prev, action, item.id, Date.now())
    record(next)
    if (action === 'style' || action.startsWith('wrong-')) return
    if (filter === 'todo' || filter === 'shape' || filter === 'mark') {
      view = view.filter(x => x.id !== item.id)
      if (index >= view.length) index = Math.max(0, view.length - 1)
    } else index = Math.min(view.length - 1, index + 1)
    syncUrl()
  }

  function undo() {
    const step = history.pop()
    if (!step) return
    if (!step.prev && !onServer.has(step.pair) && pending.has(step.pair)) {
      // Never sent: dropping it is the whole undo.
      pending.delete(step.pair)
      delete answers[step.pair]
      if (signedIn) keepOutbox()
      else remember(storeKey(), Object.fromEntries(Object.entries(answers).filter(([, a]) => !isEmpty(a))))
    } else record(step.prev ? { ...step.prev, at: Date.now() } : { pair: step.pair, label: null, style: false, wrong: null, at: Date.now() })
    view = items.filter(item => inFilter(filter, item, answers[item.id], addedPairs))
    const at = view.findIndex(item => item.id === step.pair)
    index = at >= 0 ? at : 0
    syncUrl()
  }

  function go(to) {
    index = Math.max(0, Math.min(view.length - 1, to))
    syncUrl()
  }

  function choose(next) {
    filter = next
    rebuild(false)
    syncUrl()
  }

  // -- crops and pages ----------------------------------------------------------------------------

  const requested = new Set()
  async function load(ids) {
    const wanted = [...new Set(ids.filter(id => id && !requested.has(id)))]
    for (const id of wanted) requested.add(id)
    let cursor = 0
    await Promise.all(Array.from({ length: Math.min(4, wanted.length) }, async () => {
      while (cursor < wanted.length) {
        const id = wanted[cursor++]
        try {
          const response = await fetch(`/atlas/characters/${encodeURIComponent(id)}`, { headers: { accept: 'application/json' } })
          records[id] = response.ok ? await response.json() : false
        } catch { records[id] = false; requested.delete(id) }
      }
    }))
  }
  const heads = item => item ? [...item.c, ...item.z, item.cx] : []
  const contextOf = (item, side) => side === 'c' ? (item.c[0] ?? item.cx ?? null) : (item.z[0] ?? null)

  $effect(() => {
    if (!current) return
    load([...heads(current), ...view.slice(index + 1, index + 1 + LOOKAHEAD).flatMap(heads)])
    const pair = current.id
    clearTimeout(tallyTimer)
    if (tallies[pair]) return
    tallyTimer = setTimeout(async () => {
      try {
        const result = await request(`/api/collation/pair?work=${encodeURIComponent(workKey)}&pair=${encodeURIComponent(pair)}`)
        tallies[pair] = result.tally
      } catch {}
    }, 250)
  })

  const pageCache = new Map()
  const pageOf = key => {
    if (!key) return Promise.resolve(null)
    if (!pageCache.has(key)) pageCache.set(key, pageRecord(key).catch(() => null))
    return pageCache.get(key)
  }
  let pagesWanted = 0
  function showPages(id, side) {
    clearTimeout(pagesTimer)
    const wanted = ++pagesWanted
    pagesTimer = setTimeout(async () => {
      const crop = records[id]
      if (!crop) return
      const here = await pageOf(crop.source?.page_id)
      const [before, after] = here ? await Promise.all([pageOf(here.previous), pageOf(here.next)]) : [null, null]
      if (wanted === pagesWanted) pages = { id, side, crop, here, before, after }
    }, 180)
  }
  function hidePages() { clearTimeout(pagesTimer); pagesWanted++; pages = null }

  // -- tips ---------------------------------------------------------------------------------------

  // One tip serves the whole panel: an element's `data-tip`, or a label's explanation with examples
  // of pairs given that label, the reader's own first.
  function examplesOf(label) {
    const own = Object.values(answers).filter(a => a.label === label).sort((a, b) => b.at - a.at)
      .map(a => byPair.get(a.pair)).filter(item => item?.c.length && item.z.length && ![...item.c, ...item.z].includes(null))
      .map(item => ({ c: item.c, z: item.z, wrong: answers[item.id].wrong }))
    const seen = new Set()
    return [...own, ...(data?.examples?.[label] ?? [])].filter(x => { const key = x.c.join() + x.z.join(); return !seen.has(key) && seen.add(key) }).slice(0, 6)
  }
  async function showTip(target) {
    const label = target.dataset.label
    const text = label ? t(`stemma.collation.tip.${label}`) : target.dataset.tip
    if (!text) return
    const examples = label ? examplesOf(label) : null
    tip = { anchor: target, title: label ? labelOf(label) : null, text, examples }
    if (examples?.length) load(examples.flatMap(x => [...x.c, ...x.z]))
    await tick()
    if (!tipEl) return
    if (!tipEl.matches(':popover-open')) tipEl.showPopover()
    placeBeside(tipEl, target)
  }
  function hideTip() {
    if (tipEl?.matches(':popover-open')) tipEl.hidePopover()
    tip = null
  }
  const tipTarget = event => event.target instanceof Element ? event.target.closest('[data-tip],[data-label]') : null
  function over(event) {
    const target = tipTarget(event)
    if (target && target !== tip?.anchor) showTip(target)
    else if (!target && tip) hideTip()
  }

  // -- keys ---------------------------------------------------------------------------------------

  function keydown(event) {
    if (event.metaKey || event.ctrlKey || event.altKey || event.defaultPrevented || event.repeat || event.isComposing) return
    const target = event.target
    if (target instanceof Element && target.closest('input, textarea, select, [contenteditable]:not([contenteditable="false"])')) return
    if ((event.key === ' ' || event.key === 'Enter') && target instanceof Element && target.closest('button, a, [role=tab]')) return
    if (session.state.signingIn || document.querySelector('dialog[open]')) return
    const action = keyAction(event.key)
    if (!action) return
    event.preventDefault()
    act(action)
  }

  async function fetchEditionStream(id) {
    if (editionCache.has(id)) return editionCache.get(id)
    const res = await fetch(`/atlas/stemma/editions/${encodeURIComponent(id)}.json`, { headers: { accept: 'application/json' } })
    if (!res.ok) throw new Error(String(res.status))
    const json = await res.json()
    editionCache.set(id, json)
    return json
  }

  async function loadCollation(qHead = null) {
    const seq = ++loadSeq
    const prevWork = workKey
    if (pending.size) {
      keepOutbox(prevWork)
      await flush()
    }
    if (seq !== loadSeq || closed) return
    clearTimeout(tallyTimer); clearTimeout(pagesTimer); clearTimeout(flushTimer)
    pending.clear()
    data = null; failed = false; saveFailed = false; tallies = {}; addedPairs = new Set(); history = []; onServer = new Set(); syncedWork = null
    const wk = useCurated ? 'pianhai' : `${leftEd}|${rightEd}`
    workKey = wk
    try {
      const addedPromise = fetch(`/api/collation/added?work=${encodeURIComponent(wk)}`, { headers: { accept: 'application/json' } }).catch(() => null)
      let loaded
      if (useCurated) {
        const response = await fetch('/data/pianhai-collation.json', { headers: { accept: 'application/json' } })
        if (!response.ok) throw new Error(String(response.status))
        loaded = await response.json()
      } else {
        const [leftStream, rightStream] = await Promise.all([fetchEditionStream(leftEd), fetchEditionStream(rightEd)])
        loaded = alignEditions(leftStream, rightStream)
      }
      const addedRes = await addedPromise
      const addedBody = addedRes?.ok ? await addedRes.json().catch(() => null) : null
      if (seq !== loadSeq || closed) return
      data = loaded
      if (Array.isArray(addedBody?.pairs)) addedPairs = new Set(addedBody.pairs)
    } catch {
      if (seq === loadSeq) failed = true
      return
    }
    answers = stored(storeKey(wk), {})
    rebuild(false)
    if (qHead) {
      let at = view.findIndex(item => item.id === qHead)
      if (at < 0 && byPair.has(qHead)) { filter = 'all'; rebuild(false); at = view.findIndex(item => item.id === qHead) }
      if (at >= 0) index = at
    }
    syncUrl()
  }

  function pickLeft(next) {
    if (!next || next === leftEd) return
    if (next === rightEd) rightEd = leftEd
    leftEd = next
    useCurated = false
    loadCollation()
  }

  function pickRight(next) {
    if (!next || next === rightEd) return
    if (next === leftEd) leftEd = rightEd
    rightEd = next
    useCurated = false
    loadCollation()
  }

  function swapEditions() {
    if (useCurated || !leftEd || !rightEd) return
    const prev = leftEd
    leftEd = rightEd
    rightEd = prev
    loadCollation()
  }

  function switchCurated(val) {
    if (useCurated === val) return
    useCurated = val
    if (!val && (!leftEd || !rightEd) && editions.length >= 2) {
      leftEd = editions[0].id
      rightEd = editions[1].id
    }
    loadCollation()
  }

  onMount(async () => {
    const qFilter = page.url.searchParams.get('filter')
    const qHead = page.url.searchParams.get('head')
    const qLeft = page.url.searchParams.get('left')
    const qRight = page.url.searchParams.get('right')
    if (FILTERS.includes(qFilter)) filter = qFilter
    const edSet = new Set(editions.map(e => e.id))
    if (qLeft && qRight && qLeft !== qRight && edSet.has(qLeft) && edSet.has(qRight)) {
      leftEd = qLeft
      rightEd = qRight
      useCurated = false
    } else if (hasCurated) {
      useCurated = true
      if (editions.length >= 2) { leftEd = editions[0].id; rightEd = editions[1].id }
    } else if (editions.length >= 2) {
      useCurated = false
      leftEd = editions[0].id
      rightEd = editions[1].id
    } else {
      failed = true
      return
    }
    await loadCollation(qHead)
  })
  onDestroy(() => {
    clearTimeout(tallyTimer); clearTimeout(pagesTimer)
    if (pending.size) flush({ keepalive: true })
    closed = true
    clearTimeout(flushTimer)
  })
</script>

<svelte:window onkeydown={keydown} onpagehide={() => flush({ keepalive: true })} />
<svelte:document onvisibilitychange={() => { if (document.visibilityState === 'hidden') flush({ keepalive: true }) }} />

{#snippet head(id)}
  {@const crop = id ? records[id] : null}
  {#if !id}
    <span class="nil" data-tip={t('stemma.collation.unpublished.tip')}>{t('stemma.collation.unpublished')}</span>
  {:else if crop}
    <a href={localize('/crop/' + encodeURIComponent(id))}><img src={crop.image} alt={crop.label ?? ''} /></a>
  {:else if crop === false}
    <span class="nil">—</span>
  {:else}
    <span class="loading" aria-hidden="true"></span>
  {/if}
{/snippet}

{#snippet strip(id, side)}
  {@const crop = id ? records[id] : null}
  {@const win = crop ? stripWindow(crop.box ?? crop.crop_box, crop.context_box) : null}
  <a class="strip" href={id ? localize('/crop/' + encodeURIComponent(id)) : undefined} style:aspect-ratio={win ? win.aspect : null}
    onpointerenter={() => id && showPages(id, side)} onpointerleave={hidePages} onfocus={() => id && showPages(id, side)} onblur={hidePages}>
    {#if win}
      <img src={crop.context_image} alt="" style={win.image} />
      <span class="outline" style={win.head}></span>
    {/if}
  </a>
{/snippet}

<!-- The panel's pointer and focus handlers only place the tip of what is under them; each control keeps its own. -->
<!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
<section class="panel collation" aria-label={t('stemma.collation.tab')} onpointerover={over} onpointerleave={hideTip} onfocusin={event => { const target = tipTarget(event); if (target) showTip(target) }} onfocusout={hideTip}>
  {#if canPickPair}
    <div class="editions-bar">
      {#if hasCurated}
        <div class="preset-tabs" role="group">
          <button class:active={useCurated} onclick={() => switchCurated(true)}>{t('stemma.collation.curatedPianhai')}</button>
          <button class:active={!useCurated} onclick={() => switchCurated(false)}>{t('stemma.collation.customPair')}</button>
        </div>
      {/if}
      {#if !useCurated}
        <div class="pair-selects">
          <select aria-label="Left edition" value={leftEd} onchange={e => pickLeft(e.currentTarget.value)}>
            {#each editions as ed (ed.id)}<option value={ed.id}>{ed.label}</option>{/each}
          </select>
          <button class="swap-btn" data-tip={t('stemma.collation.swap')} aria-label={t('stemma.collation.swap')} onclick={swapEditions}>⇄</button>
          <select aria-label="Right edition" value={rightEd} onchange={e => pickRight(e.currentTarget.value)}>
            {#each editions as ed (ed.id)}<option value={ed.id}>{ed.label}</option>{/each}
          </select>
        </div>
      {/if}
    </div>
  {/if}
  <div class="bar">
    <div class="filters" role="tablist" aria-label={t('stemma.collation.tab')}>
      {#each FILTERS as f (f)}
        <button role="tab" aria-selected={filter === f} class:active={filter === f} data-tip={t(`stemma.collation.filter.${f}.tip`)} onclick={() => choose(f)}>{t(`stemma.collation.filter.${f}`)}{#if data}<span class="cnt">{formatNumber(counts[f])}</span>{/if}</button>
      {/each}
    </div>
    <div class="progress" aria-hidden="true"><i style:width={items.length ? `${(100 * counted.done) / items.length}%` : '0'}></i></div>
    <span class="status" class:failed={saveFailed}>
      {signedIn ? (saving ? t('stemma.collation.saving') : saveFailed ? t('stemma.collation.saveFailed') : t('stemma.collation.saved')) : t('stemma.collation.local')}
      · {formatNumber(counted.done)}/{formatNumber(items.length)}{#each CATEGORIES as c (c.id)}{#if counted.byLabel[c.id]}{` · ${labelOf(c.id)} ${formatNumber(counted.byLabel[c.id])}`}{/if}{/each}
    </span>
    {#if !signedIn}
      <button class="sign-in" data-tip={t('stemma.collation.signIn.tip')} onclick={() => session.signIn()}>{t('stemma.collation.signIn')}</button>
    {/if}
  </div>

  {#if failed}
    <div class="error-message">{t('stemma.collation.failed')}</div>
  {:else if !data}
    <div class="stemma-loading" aria-busy="true"></div>
  {:else if !current}
    <div class="done">{t('stemma.collation.empty')}</div>
  {:else}
    {@const score = current.score}
    <div class="meta">
      <span><b>{formatNumber(index + 1)}</b>/{formatNumber(view.length)}</span>
      {#if score != null}<span data-tip={t('stemma.collation.score.tip')}>{Math.round(score * 100)}%</span>{/if}
      {#if current.shift != null}<span class="tag" data-tip={t('stemma.collation.shift.tip')}>{t('stemma.collation.shift', { n: `${current.shift > 0 ? '+' : ''}${current.shift}` })}</span>{/if}
      {#if current.cls === 'same-char-diff-structure'}<span class="tag" data-tip={t('stemma.collation.sameChar.tip')}>{t('stemma.collation.sameChar')}</span>{/if}
      {#if current.cls === 'grp'}<span class="tag" data-tip={t('stemma.collation.group.tip')}>{t('stemma.collation.group', { group: current.group })}</span>{/if}
      {#if current.cls === 'add'}<span class="tag" data-tip={t('stemma.collation.add.tip')}>{t('stemma.collation.add')}</span>{/if}
      <span class="ids">{current.ch.join('+') || '—'} · {current.zh.join('+')}</span>
    </div>

    <div class="pair">
      {#each SIDES as side (side)}
        {@const ids = current[side]}
        <section class="side" class:wrong={mine?.wrong === side}>
          <h3>
            <span class="ed">{sideName(side)}
              <button class="mark" class:on={mine?.wrong === side} data-tip={t('stemma.collation.wrong.tip', { key: side.toUpperCase() })} onclick={() => act('wrong-' + side)}>
                <kbd>{side.toUpperCase()}</kbd>{t('stemma.collation.wrong')}{#if tally?.wrong[side]}<small>{formatNumber(tally.wrong[side])}</small>{/if}
              </button>
            </span>
            <span class="loc">{current[side + 'l']}</span>
          </h3>
          <div class="heads" class:many={ids.length > 1}>
            {#if ids.length}
              {#each ids as id, i (i)}{@render head(id)}{/each}
            {:else}
              <span class="nil">{t('stemma.collation.none')}</span>
            {/if}
          </div>
          {@render strip(contextOf(current, side), side)}
          <p class="reads" data-tip={t('stemma.collation.reads.tip')}>{current[side + 'r'].join(' · ')}</p>
        </section>
      {/each}
    </div>

    <div class="acts">
      {#each CATEGORIES as c (c.id)}
        <button class:chosen={mine?.label === c.id} data-label={c.id} onclick={() => act(c.id)}>
          <kbd>{c.key.toUpperCase()}</kbd>{labelOf(c.id)}{#if tally?.labels[c.id]}<small class="count">{formatNumber(tally.labels[c.id])}</small>{/if}
        </button>
      {/each}
      <button class="minor" class:chosen={mine?.style} data-tip={t('stemma.collation.style.tip')} onclick={() => act('style')}>
        <kbd>S</kbd>{t('stemma.collation.style')}{#if tally?.style}<small class="count">{formatNumber(tally.style)}</small>{/if}
      </button>
      <button class="minor" class:chosen={mine?.label === 'skip'} data-tip={t('stemma.collation.skip.tip')} onclick={() => act('skip')}><kbd>0</kbd>{t('stemma.collation.skip')}</button>
      <button class="minor" data-tip={t('stemma.collation.undo.tip')} onclick={() => act('undo')}><kbd>U</kbd>{t('stemma.collation.undo')}</button>
    </div>

    <div class="nav">
      <button onclick={() => act('prev')} disabled={index === 0}>← {t('stemma.collation.prev')}</button>
      <span data-tip={t('stemma.collation.legend.tip')}>{CATEGORIES.map(c => `${c.key.toUpperCase()} ${labelOf(c.id)}`).join(' · ')} · S {t('stemma.collation.style')} · C/Z {t('stemma.collation.wrong')}</span>
      <button onclick={() => act('next')} disabled={index >= view.length - 1}>{t('stemma.collation.next')} →</button>
    </div>
  {/if}

  {#if data?.credit}
    <p class="credit">{t('stemma.collation.credit', data.credit)}</p>
  {/if}
</section>

<div bind:this={tipEl} class="collation-tip" popover="manual" role="tooltip">
  {#if tip}
    {#if tip.title}<strong>{tip.title}</strong>{/if}
    <span>{tip.text}</span>
    {#if tip.examples}
      {#if tip.examples.length}
        <div class="examples">
          {#each tip.examples as example, i (i)}
            <figure>
              {#each ['c', 'z'] as side (side)}
                {#each example[side] as id (id)}
                  {@const crop = records[id]}
                  {#if crop}<img src={crop.image} alt="" class:wrong={example.wrong === side} />{:else}<i></i>{/if}
                {/each}
              {/each}
            </figure>
          {/each}
        </div>
      {:else}
        <small>{t('stemma.collation.noExamples')}</small>
      {/if}
    {/if}
  {/if}
</div>

{#if pages}
  {@const box = pages.crop.box ?? pages.crop.crop_box}
  <div class="pages" aria-hidden="true">
    {#if pages.here}
      {#each [[pages.after, 'after'], [pages.here, 'here'], [pages.before, 'before']] as [shown, place] (place)}
        <figure class:here={place === 'here'}>
          {#if shown?.image_url}
            <div class="sheet">
              <img src={shown.image_url} alt="" />
              {#if place === 'here' && outline(box, shown)}<span class="outline" style={outline(box, shown)}></span>{/if}
            </div>
          {/if}
          <figcaption>{t(`stemma.collation.page.${place}`, { side: sideName(pages.side) })}</figcaption>
        </figure>
      {/each}
    {:else if pages.crop.context_image && pages.crop.context_box}
      <figure class="here">
        <div class="sheet">
          <img src={pages.crop.context_image} alt="" />
          {#if outline(box, pages.crop.context_box)}<span class="outline" style={outline(box, pages.crop.context_box)}></span>{/if}
        </div>
        <figcaption>{t('stemma.collation.page.here', { side: sideName(pages.side) })}</figcaption>
      </figure>
    {/if}
  </div>
{/if}

<style>
  .panel {
    background: var(--surface);
    border: 1px solid var(--line);
    border-radius: var(--ga-radius-lg);
    padding: 16px 20px 18px;
    margin-bottom: 18px;
  }
  .editions-bar {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 8px 12px;
    padding-bottom: 12px;
    margin-bottom: 12px;
    border-bottom: 1px solid var(--line);
  }
  .preset-tabs { display: inline-flex; gap: 4px; }
  .preset-tabs button {
    border: 1px solid var(--line);
    background: transparent;
    color: var(--muted);
    font-size: var(--ga-text-sm);
    padding: 4px 10px;
    border-radius: var(--ga-radius-xs);
    white-space: nowrap;
  }
  .preset-tabs button.active { background: var(--accent-light); border-color: var(--accent); color: var(--accent); font-weight: 500; }
  .pair-selects { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; flex: 1 1 auto; min-width: 0; }
  .pair-selects select {
    flex: 1 1 200px;
    min-width: 0;
    max-width: 100%;
    font-size: var(--ga-text-sm);
    padding: 5px 8px;
    border-radius: var(--ga-radius-xs);
    border: 1px solid var(--line);
    background: var(--surface);
    color: var(--ink);
  }
  .swap-btn {
    border: 1px solid var(--line);
    background: transparent;
    color: var(--muted);
    font-size: var(--ga-text-md);
    padding: 3px 9px;
    border-radius: var(--ga-radius-xs);
    cursor: pointer;
  }
  .swap-btn:hover { background: var(--surface-subtle); color: var(--ink); }
  .bar {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 8px 16px;
    padding-bottom: 14px;
    border-bottom: 1px solid var(--line);
    margin-bottom: 16px;
  }
  .filters { display: flex; flex-wrap: wrap; gap: 2px; }
  .filters button { display: inline-flex; align-items: baseline; gap: 5px; }
  .filters .cnt {
    font-family: var(--ga-font-mono);
    font-size: 10px;
    font-weight: 400;
    font-variant-numeric: tabular-nums;
    opacity: .72;
  }
  .filters button.active .cnt { opacity: .9; }
  .filters button, .sign-in, .nav button {
    border: 0;
    background: transparent;
    color: var(--muted);
    font-size: var(--ga-text-md);
    padding: 6px 11px;
    border-radius: var(--ga-radius-xs);
    white-space: nowrap;
  }
  .filters button:hover, .nav button:hover:not(:disabled) { background: var(--surface-subtle); color: var(--ink); }
  .filters button.active { background: var(--accent-light); color: var(--accent); font-weight: 500; }
  .progress { flex: 0 1 140px; min-width: 60px; height: 4px; border-radius: 2px; background: var(--surface-sunken); overflow: hidden; }
  .progress i { display: block; height: 100%; background: var(--accent-solid); }
  .status {
    flex: 1 1 0;
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    font-size: var(--ga-text-sm);
    color: var(--muted);
    font-variant-numeric: tabular-nums;
  }
  .status.failed { color: var(--wrong); }
  .sign-in { color: var(--accent); border: 1px solid var(--accent); }
  .sign-in:hover { background: var(--accent-light); }
  .meta {
    display: flex;
    flex-wrap: wrap;
    gap: 6px 14px;
    align-items: baseline;
    font-size: var(--ga-text-md);
    color: var(--muted);
    margin-bottom: 12px;
    font-variant-numeric: tabular-nums;
  }
  .meta b { color: var(--ink); font-weight: 600; }
  .meta .ids { font-family: var(--ga-font-mono); font-size: var(--ga-text-sm); }
  .tag { font-size: var(--ga-text-sm); padding: 2px 8px; border-radius: 4px; background: var(--accent-light); color: var(--accent); }
  .pair { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; }
  .side {
    border: 1px solid var(--line);
    border-radius: 10px;
    padding: 12px 14px;
    display: grid;
    grid-template-columns: minmax(0, 1fr) auto;
    gap: 12px;
    align-items: stretch;
    background: var(--surface);
  }
  .side.wrong { border-color: var(--wrong); box-shadow: 0 0 0 1px var(--wrong); }
  .side h3 {
    grid-column: 1 / -1;
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 10px;
    font-size: var(--ga-text-md);
    font-weight: 600;
  }
  .ed { display: flex; align-items: center; gap: 10px; }
  .loc { font-weight: 400; color: var(--muted); font-size: var(--ga-text-sm); }
  .mark {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    font-size: var(--ga-text-sm);
    font-weight: 400;
    padding: 3px 8px;
    border-radius: 5px;
    border: 1px solid var(--line);
    background: transparent;
    color: var(--muted);
  }
  .mark.on { border-color: var(--wrong); color: var(--wrong); background: var(--wrong-light); }
  .heads {
    height: 380px;
    border-radius: 6px;
    background: var(--surface-sunken);
    display: flex;
    align-items: center;
    justify-content: center;
    gap: 12px;
    overflow: hidden;
    padding: 12px;
  }
  .heads a { display: contents; }
  .heads img { min-width: 0; max-width: 100%; max-height: 92%; height: 280px; width: auto; object-fit: contain; }
  .heads.many img { height: auto; max-height: 70%; }
  .nil { font-size: 34px; color: var(--faint); }
  .loading { width: 40%; height: 60%; border-radius: 6px; background: var(--surface-subtle); }
  .strip {
    position: relative;
    display: block;
    height: 380px;
    width: auto;
    max-width: 200px;
    min-width: 48px;
    overflow: hidden;
    border-radius: 6px;
    background: var(--surface-sunken);
    cursor: zoom-in;
  }
  .strip img { position: absolute; max-width: none; pointer-events: none; }
  .outline { position: absolute; border: 2px solid var(--accent-solid); border-radius: 2px; pointer-events: none; }
  .reads { grid-column: 1 / -1; font-family: var(--char-font); font-size: 17px; color: var(--muted); overflow-wrap: anywhere; }
  .acts { display: grid; grid-template-columns: repeat(auto-fill, minmax(118px, 1fr)); gap: 8px; margin-top: 16px; }
  .acts button {
    position: relative;
    display: flex;
    align-items: center;
    justify-content: center;
    gap: 6px;
    font-size: 16px;
    padding: 12px 4px;
    border-radius: 8px;
    border: 1px solid var(--line);
    background: var(--surface);
    color: var(--ink);
    white-space: nowrap;
  }
  .acts button:hover { border-color: var(--line-hover); }
  .acts button.chosen { border-color: var(--accent-solid); background: var(--accent-light); color: var(--accent); }
  .acts .minor { font-size: var(--ga-text-md); color: var(--muted); }
  kbd {
    font: 10px/1.2 var(--ga-font-mono);
    color: var(--muted);
    border: 1px solid var(--line);
    border-radius: 3px;
    padding: 1px 5px;
  }
  .count, .mark small {
    font: 10px/1 var(--ga-font-mono);
    color: var(--accent);
    background: var(--accent-light);
    border-radius: 8px;
    padding: 2px 5px;
  }
  .acts .count { position: absolute; top: 3px; right: 4px; }
  .nav { display: flex; justify-content: space-between; align-items: center; gap: 12px; margin-top: 12px; font-size: var(--ga-text-sm); color: var(--muted); }
  .nav span { text-align: center; }
  .nav button:disabled { opacity: .4; }
  .done, .stemma-loading { padding: 80px 0; text-align: center; color: var(--muted); }
  .credit { margin-top: 16px; font-size: var(--ga-text-sm); color: var(--muted); }
  .collation-tip:popover-open {
    position: fixed;
    inset: auto;
    margin: 0;
    width: max-content;
    max-width: min(460px, calc(100vw - 16px));
    padding: 10px 12px;
    border: 1px solid var(--line);
    border-radius: 9px;
    background: var(--surface);
    color: var(--ink);
    box-shadow: 0 8px 28px var(--shadow);
    font-size: var(--ga-text-md);
    line-height: 1.5;
    pointer-events: none;
    overflow: hidden;
  }
  .collation-tip strong { display: block; margin-bottom: 2px; }
  .collation-tip span, .collation-tip small { display: block; color: var(--muted); }
  .examples { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 8px; }
  .examples figure { margin: 0; display: flex; gap: 2px; padding: 3px; border-radius: 5px; background: var(--surface-sunken); }
  .examples img, .examples i { display: block; width: 56px; height: 56px; object-fit: contain; border: 2px solid transparent; border-radius: 3px; }
  .examples img.wrong { border-color: var(--wrong); }
  .pages {
    position: fixed;
    inset: 2vh 1.5vw;
    z-index: 30;
    display: flex;
    justify-content: center;
    align-items: center;
    gap: 12px;
    padding: 12px;
    background: color-mix(in srgb, var(--paper) 94%, transparent);
    border: 1px solid var(--line);
    border-radius: 12px;
    box-shadow: 0 20px 60px var(--shadow);
    pointer-events: none;
  }
  .pages figure { margin: 0; display: flex; flex-direction: column; align-items: center; gap: 6px; flex: 1 1 0; min-width: 0; max-height: 100%; }
  .pages figure.here { flex-grow: 2.6; }
  .sheet { position: relative; display: inline-block; max-width: 100%; line-height: 0; }
  .sheet img { display: block; width: auto; height: auto; max-width: 100%; max-height: calc(96vh - 64px); border-radius: 6px; }
  .pages figcaption { font-size: var(--ga-text-md); color: var(--muted); }
  .pages .here figcaption { color: var(--accent); }
  @media (max-width: 760px) {
    .panel { padding: 12px; }
    .pair { grid-template-columns: 1fr; }
    .heads, .strip { height: 260px; }
    .heads img { height: 190px; }
    .acts { grid-template-columns: repeat(3, minmax(0, 1fr)); }
    .acts button { font-size: 15px; padding: 11px 4px; }
    .acts kbd, .side kbd { display: none; }
    .nav span { display: none; }
    .pages { display: none; }
  }
</style>
