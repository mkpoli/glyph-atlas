<script>
  // The 構形 of a character's forms, treated as folders of forms that edit in realtime:
  // - Add a folder by opening IdsComposer (starting from the grapheme or an existing structure).
  // - Rename a folder inline (empty folders rename in place; non-empty folders move all their forms
  //   atomically in one batch submission, merging if the target folder already exists).
  // - Remove a folder (empty folders disappear immediately; folders with reader-filed forms retract
  //   those filings in one batch; folded sub-folders split off).
  // - Move forms between folders by dragging, click-to-pick + click-folder, or keyboard arrows.
  // Every edit reflects immediately to the parent page via `onupdate` / `changed` without closing.
  import { onDestroy, onMount, tick, untrack } from 'svelte'
  import { flip } from 'svelte/animate'
  import { crossfade, slide as slideDown } from 'svelte/transition'
  import { cubicOut } from 'svelte/easing'
  import FormText from './FormText.svelte'
  import IdsLabel from './IdsLabel.svelte'
  import LazyIdsComposer from './LazyIdsComposer.svelte'
  import CharacterSearch from './CharacterSearch.svelte'
  import { setStructure, setStructuresBatch, setFold, setStructureOrder, setFormLink, setStructureBoardForm, getStructureHistory, recordStructureHistory, restoreStructureHistory } from '../lib/cropForms.js'
  import { composable, customStructure, formLinkGroups, headTarget, NAMES, proposed } from '../lib/structures.js'
  import { isDescription } from '../lib/ids.js'
  import { groupByJibo } from '../lib/kanaJibo.js'
  import { signedInUser } from '../lib/session.svelte.js'
  import { formatDateTime, t } from '../lib/i18n.svelte.js'

  let { of = '', grapheme = '', initialOrder = [], forms = [], known: opened = new Map(), read, current = null, close, changed = () => {}, onupdate = null } = $props()
  const id = $props.id()
  let dialog, board = $state(null)
  let known = $state(untrack(() => opened)), added = $state([]), query = $state('')
  let creating = $state(false), createStart = $state(null), createTemplateId = $state(null), createSeq = $state(0)
  let createBtn = $state(null), composerEl = $state(null)
  let renaming = $state(null), renameDraft = $state(''), renameComposing = $state(false), renameInput = $state(null)
  let trays = $state([]), folds = $state(new Map()), held = $state(null), lifted = $state(null), over = $state(null), reorderAt = $state(null), linkOver = $state(null), dragging = $state(false)
  let formLinks = $state([]), justLinked = $state(null)
  let history = $state([]), historyOpen = $state(false), historyLoading = $state(false)
  let cursorVersion = $state(null), redoStack = $state([])
  let pendingConfirm = $state(null)
  let busy = $state(null), landed = $state(null), highlighted = $state(null), error = $state(''), notice = $state(''), said = $state('')
  let appliedInitialOrder = false
  const orderKey = $derived((grapheme || of || '').trim())
  const me = $derived(signedInUser()?.id ?? null)
  const listed = $derived.by(() => {
    const seen = new Set()
    return [...forms, ...added].filter(form => composable(form.char) && !seen.has(form.char) && seen.add(form.char))
  })
  // The 構形 a form's description gives it, as first read: putting the form back there takes the
  // reader's filing back.
  const home = new Map()
  // What names a tray's 構形 in a save: an encoded character its description puts there, else a
  // described form, else a regional shape of `of`, else its id.
  const naming = form => form.regions ? [1, { char: form.char, of: form.of ?? of }] : isDescription(form.char) ? [2, { char: form.char }] : [3, { char: form.char }]

  function absorb(found, { dropIds = null } = {}) {
    if (found?.added?.length) {
      const existing = new Set([...forms.map(f => f.char), ...added.map(f => f.char)])
      const extra = found.added.filter(char => composable(char) && !existing.has(char)).map(char => ({ char, script: '', lang: '' }))
      if (extra.length) added = [...added, ...extra]
    }
    const next = dropIds ? trays.filter(tray => !dropIds.has(tray.id)) : [...trays]
    const links = new Map(), filled = new Set()
    const trayOf = (trayId, label) => next.find(tray => tray.id === trayId) ?? next[next.push({ id: trayId, label, rank: 0, target: { structure: trayId } }) - 1]
    const roots = new Set()
    for (const item of found?.folds ?? []) {
      if (dropIds?.has(item.id) || dropIds?.has(item.head)) continue
      if (item.root) roots.add(item.root)
      if (item.root && item.rootLabel) trayOf(item.root, item.rootLabel)
      trayOf(item.id, item.label)
      if (item.head && item.head !== item.id) links.set(item.id, { head: item.head, by: item.by ?? [] })
    }
    for (const form of listed) {
      const stands = found.get(form.char)
      if (!stands) continue
      roots.add(stands.id)
      trayOf(stands.id, stands.label)
      const tray = stands.part ? trayOf(stands.part.id, stands.part.label) : trayOf(stands.id, stands.label)
      filled.add(tray.id)
      if (stands.part && !links.has(stands.part.id)) {
        const parentId = stands.part.parent ?? stands.id
        if (parentId !== stands.part.id) links.set(stands.part.id, { head: parentId, by: stands.part.by ?? [] })
      }
      if (stands.by) continue
      home.set(form.char, tray.id)
      const [rank, target] = naming(form)
      if (rank > tray.rank) Object.assign(tray, { rank, target })
      // A tray that only layouts of it stand under (⿺辶禺 by 𽓻 alone) is named by one of them.
      const named = headTarget(stands, target), head = named && trayOf(stands.id, stands.label)
      if (head && !head.rank) Object.assign(head, { rank: 0.5, target: named })
    }
    // A tray with no form left on the board keeps the immediate fold it was last seen in, unless that would cycle.
    const leadsTo = (fromId, targetId) => {
      let at = fromId
      const seen = new Set([at])
      while (links.has(at)) {
        const nxt = links.get(at).head
        if (nxt === targetId) return true
        if (seen.has(nxt)) break
        seen.add(nxt)
        at = nxt
      }
      return false
    }
    for (const [part, link] of folds) {
      if (filled.has(part) || links.has(part) || roots.has(part) || dropIds?.has(part)) continue
      const parentId = link.head
      if (parentId && parentId !== part && !dropIds?.has(parentId) && !leadsTo(parentId, part)) links.set(part, { ...link, head: parentId })
    }
    if (!appliedInitialOrder && initialOrder.length && next.length) {
      const rank = new Map(initialOrder.map((trayId, idx) => [trayId, idx]))
      next.sort((a, b) => (rank.get(a.id) ?? Infinity) - (rank.get(b.id) ?? Infinity))
      appliedInitialOrder = true
    }
    if (found?.links) {
      const merged = new Map()
      for (const link of formLinks) merged.set(`${link.a}\0${link.b}`, link)
      for (const link of found.links) merged.set(`${link.a}\0${link.b}`, link)
      formLinks = [...merged.values()]
    }
    known = found; trays = next; folds = links
  }

  // The tray a form stands in: the 構形 it is built as, folded or not.
  const innerOf = char => { const stands = known.get(char); return stands ? stands.part?.id ?? stands.id : null }
  // The immediate parent tray of a folded tray, or null for a top-level tray.
  const parentOf = (trayId, map = folds) => map.get(trayId)?.head ?? null
  // The top-level tray a folded tray ends in, however many nested folds lead there.
  const headOf = (trayId, map = folds) => {
    let at = trayId
    const seen = new Set([at])
    while (map.has(at)) {
      const nxt = map.get(at).head
      if (seen.has(nxt)) break
      seen.add(nxt)
      at = nxt
    }
    return at
  }
  const isAncestor = (ancestorId, nodeId, map = folds) => {
    let at = nodeId
    const seen = new Set([at])
    while (map.has(at)) {
      const nxt = map.get(at).head
      if (nxt === ancestorId) return true
      if (seen.has(nxt)) break
      seen.add(nxt)
      at = nxt
    }
    return false
  }
  const labelOf = trayId => trays.find(tray => tray.id === trayId)?.label ?? ''
  const filled = $derived(trays.map(tray => ({ ...tray, forms: listed.filter(form => innerOf(form.char) === tray.id) })))
  const heads = $derived.by(() => {
    const ids = new Set(filled.map(tray => tray.id))
    const childrenOf = new Map()
    for (const tray of filled) {
      const parent = parentOf(tray.id)
      if (!parent || !ids.has(parent) || parent === tray.id) continue
      if (!childrenOf.has(parent)) childrenOf.set(parent, [])
      childrenOf.get(parent).push(tray)
    }
    const build = (tray, seen) => {
      const nextSeen = new Set([...seen, tray.id])
      const parts = (childrenOf.get(tray.id) ?? [])
        .filter(child => !nextSeen.has(child.id))
        .map(child => build(child, nextSeen))
      return { ...tray, parts }
    }
    return filled
      .filter(tray => { const p = parentOf(tray.id); return !p || !ids.has(p) || p === tray.id })
      .map(tray => build(tray, new Set()))
  })
  const loose = $derived(listed.filter(form => !known.get(form.char)))
  // Unfiled kana stand under their 字母, as on the character page; other forms share one unlabelled tray.
  const looseGroups = $derived(groupByJibo(loose, { min: 1 }) ?? (loose.length ? [{ id: '', label: '', items: loose }] : []))
  const existingStructures = $derived.by(() => {
    const seen = new Set()
    const out = []
    const walk = tray => {
      const label = (tray?.label ?? '').trim()
      if (label && !seen.has(label)) {
        seen.add(label)
        out.push({ id: tray.id, label, count: tray.forms.length })
      }
      for (const part of tray.parts ?? []) walk(part)
    }
    for (const head of heads) walk(head)
    return out
  })

  // How a form stands in a tray, folded or not, for a move shown before the site answers.
  const standsIn = (trayId, by, labelOverride = null) => {
    const link = folds.get(trayId), head = link ? headOf(trayId) : trayId
    const label = labelOverride ?? labelOf(head)
    const parent = link?.head
    return { id: head, label, by, others: [], part: link ? { id: trayId, label: labelOverride ?? labelOf(trayId), by: link.by, ...(parent && parent !== head ? { parent } : {}) } : null }
  }
  const attachFolds = (map, foldMap, addedList = added) => {
    const entries = [...foldMap.entries()].map(([id, link]) => {
      const root = headOf(id, foldMap)
      return { id, label: labelOf(id), head: link.head, root, rootLabel: labelOf(root), by: link.by ?? [] }
    })
    if (entries.length) map.folds = entries
    map.added = addedList.map(form => form.char)
    return map
  }
  // The 構形 the reader's own filing of a form names: another reader's may hold the form elsewhere.
  const mineOf = char => {
    const stands = known.get(char)
    if (!me || !stands) return null
    return stands.by?.includes(me) ? stands.part?.id ?? stands.id : (stands.others ?? []).find(other => other.by.includes(me))?.id ?? null
  }
  const foldedByMe = trayId => Boolean(me && folds.get(trayId)?.by.includes(me))
  const isAdded = char => added.some(form => form.char === char) && !forms.some(form => form.char === char)
  const canTakeOut = char => Boolean(me && (mineOf(char) || isAdded(char) || innerOf(char)))

  // Where what is held can be put. A form goes to every tray but the one it stands in; a tray into
  // any tray other than itself, its immediate parent, or its own descendants. Either goes out of
  // the reader's own word for it.
  const OUT = 'out'
  const out = $derived(held && canTakeOut(held) ? t('structure.take', { form: held }) : lifted && foldedByMe(lifted) ? t('structure.split', { structure: labelOf(lifted) }) : '')
  // A proposed form can be filed where it stands, which confirms it.
  const proposedHere = char => known.has(char) && proposed(char, known.get(char).by)
  const targets = $derived.by(() => {
    const open = held ? trays.filter(tray => tray.id !== innerOf(held) || proposedHere(held))
      : lifted ? trays.filter(tray => tray.id !== lifted && tray.id !== parentOf(lifted) && !isAncestor(lifted, tray.id)) : []
    return [...open.map(tray => tray.id), ...(out ? [OUT] : [])]
  })
  const offer = tray => held ? `${tray.label} · ${t('structure.place', { form: held })}` : t('structure.merge', { structure: tray.label })
  // A form's chip, not the copy of it still leaving another tray (its slot is inert while it goes).
  const chipOf = char => [...(board?.querySelectorAll(`.token > [data-form="${CSS.escape(char)}"]`) ?? [])].find(chip => !chip.closest('[inert]'))
  const handleOf = trayId => board?.querySelector(`.tray:not([inert]) > .tray-head > h3 > [data-handle="${CSS.escape(trayId)}"]`)
  const calm = () => matchMedia('(prefers-reduced-motion: reduce)').matches
  const [send, receive] = crossfade({ duration: () => calm() ? 0 : 280, easing: cubicOut })
  const slide = { duration: () => calm() ? 0 : 220, easing: cubicOut }

  let reads = 0
  async function refresh(names, opts) {
    const turn = ++reads, asked = [...new Set(names)].filter(composable), chunks = []
    for (let from = 0; from < asked.length; from += NAMES) chunks.push(asked.slice(from, from + NAMES))
    const found = await Promise.all(chunks.map(chunk => read(chunk, new Map())))
    if (turn === reads) {
      const merged = new Map([...[...known].filter(([char]) => !asked.includes(char)), ...found.flatMap(part => [...part])])
      const seenFolds = new Map()
      for (const item of found.flatMap(part => part?.folds ?? [])) seenFolds.set(item.id, item)
      if (seenFolds.size) merged.folds = [...seenFolds.values()]
      const seenLinks = new Map()
      for (const part of found) for (const link of part?.links ?? []) seenLinks.set(`${link.a}\0${link.b}`, link)
      merged.links = [...seenLinks.values()]
      const seenAdded = new Set(found.flatMap(part => part?.added ?? []))
      if (seenAdded.size) merged.added = [...seenAdded]
      absorb(merged, opts)
    }
  }
  let wrote = false

  const canUndo = $derived.by(() => {
    if (!me || busy || !history.length) return false
    const cur = cursorVersion ?? history[0]?.version
    return history.some(item => item.version < cur)
  })
  const canRedo = $derived(Boolean(me && !busy && redoStack.length))

  function captureSnapshot() {
    return {
      placements: listed.map(form => {
        const stands = known.get(form.char)
        const inner = stands ? (stands.part?.id ?? stands.id) : null
        const label = stands ? (stands.part?.label ?? stands.label) : undefined
        const claimed = Boolean(stands && (mineOf(form.char) || stands.by?.length))
        return { form: form.char, structure: inner, ...(label ? { label } : {}), ...(claimed ? { claimed: true } : {}) }
      }),
      folds: [...folds.entries()].map(([part, link]) => ({ part, head: link.head })),
      order: heads.map(tray => tray.id),
      links: formLinks.map(({ a, b }) => ({ a, b })),
      added: added.map(form => form.char),
    }
  }
  async function loadHistory() {
    if (!orderKey) return
    historyLoading = true
    try {
      const res = await getStructureHistory(orderKey)
      history = res.items ?? []
      if (cursorVersion == null && history.length) cursorVersion = history[0].version
    } catch { /* non-fatal */ } finally { historyLoading = false }
  }
  async function logOp(action, summary, baseline = null) {
    if (!orderKey || !me) return
    try {
      const res = await recordStructureHistory(orderKey, {
        action,
        summary,
        snapshot: captureSnapshot(),
        ...(history.length === 0 && baseline ? { baseline } : {}),
      })
      history = res.items ?? history
      cursorVersion = res.version ?? cursorVersion
      redoStack = []
    } catch { /* non-fatal: primary write already succeeded */ }
  }
  async function applyRestore(version, { action = 'restore', nextCursor = version, pushRedo = null } = {}) {
    if (!orderKey || !me || busy) return
    pendingConfirm = null
    release()
    busy = 'history'
    error = ''
    notice = ''
    wrote = true
    try {
      const res = await restoreStructureHistory(orderKey, version, { action })
      history = res.items ?? history
      cursorVersion = nextCursor
      if (pushRedo != null) redoStack = [...redoStack, pushRedo]
      else if (action === 'restore') redoStack = []
      const snap = res.snapshot
      if (snap) {
        const baseSet = new Set(forms.map(f => f.char))
        added = (snap.added ?? []).filter(char => composable(char) && !baseSet.has(char)).map(char => ({ char, script: '', lang: '' }))
        formLinks = (snap.links ?? []).map(l => ({ ...l, by: me }))
        if (snap.order?.length) {
          const rank = new Map(snap.order.map((tid, idx) => [tid, idx]))
          trays = [...trays].sort((a, b) => (rank.get(a.id) ?? Infinity) - (rank.get(b.id) ?? Infinity))
        }
      }
      await refresh([...new Set([...listed.map(f => f.char), ...(snap?.added ?? []), ...(snap?.placements?.map(p => p.form) ?? [])])])
      onupdate?.(known, heads.map(tray => tray.id))
      changed(known)
      said = t('structure.restored', { version })
    } catch (failure) {
      error = failure.message
    } finally {
      busy = null
    }
  }
  function undo() {
    if (!canUndo) return
    const cur = cursorVersion ?? history[0]?.version
    const target = history.find(item => item.version < cur)
    if (!target) return
    return applyRestore(target.version, { action: 'undo', nextCursor: target.version, pushRedo: cur })
  }
  function redo() {
    if (!canRedo) return
    const targetVersion = redoStack[redoStack.length - 1]
    redoStack = redoStack.slice(0, -1)
    return applyRestore(targetVersion, { action: 'redo', nextCursor: targetVersion })
  }
  function opLabel(entry) {
    if (entry.action === 'baseline') return t('structure.baseline')
    const translated = t(`structure.op.${entry.action}`)
    return translated === `structure.op.${entry.action}` ? entry.action : translated
  }
  function opDetail(entry) {
    if (entry.action === 'baseline') return ''
    return (entry.summary || '').replace(/^(?:Undo|Redo|Restore)\s*→\s*/i, '').replace(/^Split\s+/i, '').replace(/^[+−-]\s*/, '')
  }
  function formatTime(iso) {
    if (!iso) return ''
    try { return formatDateTime(iso) } catch { return iso.slice(0, 16).replace('T', ' ') }
  }
  let confirmCancelBtn = $state(null)
  function openConfirm(spec) {
    pendingConfirm = spec
    tick().then(() => confirmCancelBtn?.focus({ preventScroll: true }))
  }
  function handleDialogKeydown(event) {
    if (event.key === 'Escape' && pendingConfirm) {
      event.preventDefault()
      event.stopPropagation()
      pendingConfirm = null
      return
    }
    if (!me || busy) return
    if (event.defaultPrevented || event.target?.closest?.('.ids-composer')) return
    const tag = event.target?.tagName
    if (tag === 'INPUT' || tag === 'TEXTAREA') return
    const mod = event.metaKey || event.ctrlKey
    if (!mod) return
    if (event.key.toLowerCase() === 'z' && !event.shiftKey) {
      if (canUndo) { event.preventDefault(); undo() }
    } else if ((event.key.toLowerCase() === 'z' && event.shiftKey) || event.key.toLowerCase() === 'y') {
      if (canRedo) { event.preventDefault(); redo() }
    }
  }

  // A move shows at once, reflects immediately to the parent page via `onupdate`, and is read again
  // once saved. A save the site refuses restores the prior snapshot.
  async function commit(mark, to, change, save, { dropIds = null, checkDispute = true, action = 'edit', summary = '' } = {}) {
    const before = [known, trays, folds], item = () => mark.tray ? labelOf(mark.tray) : mark
    const baseline = captureSnapshot()
    const focus = () => (mark.tray ? handleOf(mark.tray) : chipOf(mark))?.focus({ preventScroll: true })
    busy = mark.tray ?? mark; error = ''; notice = ''; wrote = true; reads += 1
    change()
    attachFolds(known, folds)
    onupdate?.(known, heads.map(tray => tray.id))
    await tick()
    focus()
    let saved = true, refreshed = true
    try { await save() } catch (failure) { saved = false; [known, trays, folds] = before; onupdate?.(known, heads.map(tray => tray.id)); error = failure.message }
    // Read again either way: the site may hold a save whose answer was lost.
    try { await refresh(listed.map(form => form.char), saved && dropIds ? { dropIds } : undefined) } catch (failure) { refreshed = false; if (saved) error = failure.message }
    busy = null
    const stood = mark.tray ? (parentOf(mark.tray) ?? mark.tray) : innerOf(mark)
    const laid = mark.tray && folds.has(mark.tray) && !folds.get(mark.tray).by.length
    const disputed = saved && refreshed && checkDispute && to && stood !== to && !laid
    if (saved) {
      onupdate?.(known, heads.map(tray => tray.id))
      changed(known)
      if (refreshed && !disputed) logOp(action, summary || item(), baseline)
    }
    if (disputed) notice = t('structure.disputed', { item: item() })
    said = [...new Set([item(), labelOf(stood)])].filter(Boolean).join(' · ')
    await tick()
    focus()
    return saved && refreshed && !disputed
  }

  function place(char, tray) {
    if (innerOf(char) === tray.id && !proposedHere(char)) return
    if (mineOf(char) && home.get(char) === tray.id && (known.get(char)?.by?.length ?? 0) <= 1) return takeOut(char)
    return commit(char, tray.id, () => { known = new Map([...known, [char, standsIn(tray.id, [me])]]); landed = tray.id }, () => setStructure(char, tray.target), { action: 'place', summary: `${char} → ${tray.label}` })
  }
  function takeOut(char) {
    const mine = mineOf(char), back = home.get(char)
    if (!mine || busy) return
    release()
    return commit(char, back, () => {
      if (back) { known = new Map([...known, [char, standsIn(back, null)]]); landed = back }
      else { const next = new Map(known); next.delete(char); known = next }
    }, () => setStructure(char, { structure: mine }, { remove: true }), { action: 'take_out', summary: `${char} ✕ ${labelOf(mine) || ''}`.trim() })
  }
  function dissociate(char) {
    if (!me || busy || !innerOf(char)) return
    const fromLabel = labelOf(innerOf(char))
    release()
    return commit(char, null, () => {
      const next = new Map(known)
      next.delete(char)
      known = attachFolds(next, folds)
    }, () => setStructure(char, {}, { dissociate: true }), { checkDispute: false, action: 'dissociate', summary: `${char} ✕ ${fromLabel || ''}`.trim() })
  }
  function requestDismissForm(char) {
    if (!me || busy) return
    const structureLabel = labelOf(innerOf(char))
    const message = isAdded(char)
      ? t('structure.confirmRemoveForm', { form: char })
      : t('structure.confirmDissociateForm', { form: char, structure: structureLabel || '' })
    openConfirm({
      kind: 'form',
      key: char,
      message,
      onConfirm: () => { pendingConfirm = null; dismissForm(char) },
    })
  }
  async function dismissForm(char) {
    if (!me || busy) return
    if (isAdded(char)) {
      const mine = mineOf(char)
      const baseline = captureSnapshot()
      release()
      const prevAdded = added, prevKnown = known
      added = added.filter(form => form.char !== char)
      const next = new Map(known)
      next.delete(char)
      known = attachFolds(next, folds)
      wrote = true
      onupdate?.(known, heads.map(tray => tray.id))
      said = t('structure.take', { form: char })
      try {
        if (orderKey) await setStructureBoardForm(orderKey, char, { remove: true })
        if (mine) await setStructure(char, { structure: mine }, { remove: true })
        changed(known)
        logOp('remove_form', `− ${char}`, baseline)
      } catch (failure) {
        added = prevAdded
        known = prevKnown
        onupdate?.(known, heads.map(tray => tray.id))
        error = failure.message
      }
      return
    }
    if (mineOf(char)) return takeOut(char)
    if (innerOf(char)) return dissociate(char)
  }
  // One tray folded into another: it and any nested trays within it now stand under that parent,
  // preserving multi-layer inclusion.
  function fold(from, into) {
    const tray = trays.find(tray => tray.id === from), target = trays.find(tray => tray.id === into)
    if (!tray || !target || busy || from === into || isAncestor(from, into)) return
    return commit({ tray: from }, into, () => {
      const nextFolds = new Map([...folds, [from, { head: into, by: [me] }]])
      const rootId = headOf(into, nextFolds)
      const rootLabel = labelOf(rootId)
      const part = { id: from, label: tray.label, by: [me], ...(into !== rootId ? { parent: into } : {}) }
      const nextKnown = new Map([...known].map(([char, stands]) => {
        const inner = innerOf(char)
        if (inner === from) return [char, { ...stands, id: rootId, label: rootLabel, part }]
        if (inner && isAncestor(from, inner, nextFolds)) {
          const p = parentOf(inner, nextFolds)
          return [char, { ...stands, id: rootId, label: rootLabel, part: stands.part ? { ...stands.part, ...(p && p !== rootId ? { parent: p } : {}) } : stands.part }]
        }
        return [char, stands]
      }))
      known = attachFolds(nextKnown, nextFolds)
      folds = nextFolds
      landed = into
    }, () => setFold(tray.target, target.target), { action: 'fold', summary: `${tray.label} ⊂ ${target.label}` })
  }
  // The reader's fold of a tray taken back: it stands on its own again, keeping its own nested trays.
  function split(from) {
    const tray = trays.find(tray => tray.id === from)
    if (!tray || !foldedByMe(from) || busy) return
    release()
    return commit({ tray: from }, from, () => {
      const nextFolds = new Map([...folds].filter(([part]) => part !== from))
      const nextKnown = new Map([...known].map(([char, stands]) => {
        const inner = innerOf(char)
        if (inner === from) return [char, { ...stands, id: from, label: tray.label, part: null }]
        if (inner && isAncestor(from, inner, nextFolds)) {
          const p = parentOf(inner, nextFolds)
          const nextPart = stands.part ? { ...stands.part } : null
          if (nextPart) {
            if (p && p !== from) nextPart.parent = p
            else delete nextPart.parent
          }
          return [char, { ...stands, id: from, label: tray.label, part: nextPart }]
        }
        return [char, stands]
      }))
      known = attachFolds(nextKnown, nextFolds)
      folds = nextFolds
      landed = from
    }, () => setFold({ structure: from }, null), { action: 'split', summary: tray.label })
  }

  // Folder rename: empty folder renames in place; non-empty folder moves all its forms atomically.
  function startRename(tray) {
    if (busy || !me) return
    release()
    closeCreate()
    error = ''
    notice = ''
    renaming = tray.id
    renameDraft = tray.label
    renameComposing = false
    tick().then(() => { renameInput?.focus(); renameInput?.select() })
  }
  function cancelRename(restoreFocus = false) {
    const prev = renaming
    renaming = null
    renameDraft = ''
    renameComposing = false
    error = ''
    if (restoreFocus && prev) tick().then(() => handleOf(prev)?.focus({ preventScroll: true }))
  }
  async function applyRename(tray, rawSequence) {
    if (busy || !me) return
    error = ''
    let created
    try { created = await customStructure(rawSequence) } catch (failure) { error = failure.message || t('layers.readError'); return }
    if (created.problem) {
      error = created.problem === 'unstructured' ? t('structure.unstructured') : t('structure.invalid')
      return
    }
    cancelRename()
    if (created.id === tray.id || created.label === tray.label) return
    const existing = trays.find(other => other.id !== tray.id && (other.id === created.id || other.label === created.label))
    const targetId = existing ? existing.id : created.id
    const targetLabel = existing ? existing.label : created.label
    const targetSpec = existing ? existing.target : { label: created.label }
    const members = tray.forms.map(form => form.char)
    const allChildFolds = [...folds.entries()].filter(([, link]) => link.head === tray.id)
    const childFolds = allChildFolds
      .filter(([, link]) => link.by.includes(me))
      .map(([partId]) => trays.find(other => other.id === partId))
      .filter(Boolean)
    if (!members.length && !allChildFolds.length) {
      if (existing) {
        trays = trays.filter(other => other.id !== tray.id)
      } else {
        trays = trays.map(other => other.id === tray.id ? { ...other, id: targetId, label: targetLabel, rank: 0, target: { label: targetLabel } } : other)
      }
      landed = targetId
      await tick()
      handleOf(targetId)?.focus({ preventScroll: true })
      return
    }
    if (!members.length && !childFolds.length) {
      notice = t('structure.removeDerived')
      return
    }
    const dropIds = allChildFolds.length === childFolds.length ? new Set([tray.id]) : null
    await commit(
      { tray: targetId },
      targetId,
      () => {
        if (existing && dropIds) {
          trays = trays.filter(other => other.id !== tray.id)
        } else if (dropIds) {
          trays = trays.map(other => other.id === tray.id ? { ...other, id: targetId, label: targetLabel, rank: 0, target: { label: targetLabel } } : other)
        } else if (!existing) {
          trays = [...trays, { id: targetId, label: targetLabel, rank: 0, target: { label: targetLabel } }]
        }
        const nextKnown = new Map(known)
        for (const char of members) nextKnown.set(char, standsIn(targetId, [me], targetLabel))
        known = nextKnown
        if (childFolds.length) {
          folds = new Map([...folds].map(([part, link]) => [part, link.head === tray.id && link.by.includes(me) ? { ...link, head: targetId } : link]))
        }
        landed = targetId
      },
      async () => {
        if (members.length) await setStructuresBatch(members.map(form => ({ form, ...targetSpec })))
        for (const part of childFolds) {
          if (part.id !== targetId) await setFold(part.target, targetSpec)
        }
      },
      { dropIds, checkDispute: false, action: 'rename_folder', summary: `${tray.label} → ${targetLabel}` },
    )
  }

  function requestRemoveFolder(tray) {
    if (busy || !me) return
    openConfirm({
      kind: 'tray',
      key: tray.id,
      message: t('structure.confirmDeleteFolder', { structure: tray.label, count: tray.forms.length }),
      onConfirm: () => { pendingConfirm = null; removeFolder(tray) },
    })
  }

  // Folder removal: empty folder disappears immediately; folded sub-folder splits off; folder with
  // reader-filed forms retracts those filings atomically in one batch and drops the empty folder.
  async function removeFolder(tray) {
    if (busy || !me) return
    release()
    if (renaming === tray.id) cancelRename()
    error = ''
    notice = ''
    if (foldedByMe(tray.id)) return split(tray.id)
    const hasChildren = [...folds.values()].some(link => link.head === tray.id)
    if (!tray.forms.length) {
      if (hasChildren) {
        notice = t('structure.removeDerived')
        return
      }
      trays = trays.filter(other => other.id !== tray.id)
      return
    }
    const mine = tray.forms.filter(form => mineOf(form.char) === tray.id)
    if (!mine.length) {
      notice = t('structure.removeDerived')
      return
    }
    const dropIds = !hasChildren && mine.length === tray.forms.length ? new Set([tray.id]) : null
    await commit(
      { tray: tray.id },
      null,
      () => {
        const nextKnown = new Map(known)
        for (const form of mine) {
          const back = home.get(form.char)
          if (back && back !== tray.id) nextKnown.set(form.char, standsIn(back, null))
          else nextKnown.delete(form.char)
        }
        known = nextKnown
        if (dropIds) trays = trays.filter(other => !dropIds.has(other.id))
      },
      () => setStructuresBatch(mine.map(form => ({ form: form.char, structure: tray.id, remove: true }))),
      { dropIds, checkDispute: false, action: 'delete_folder', summary: `− ${tray.label}` },
    )
  }

  async function reorderTray(fromId, targetId, side) {
    if (busy || !me || !fromId || !targetId || fromId === targetId) return
    const fromIdx = trays.findIndex(tray => tray.id === fromId)
    const targetIdx = trays.findIndex(tray => tray.id === targetId)
    if (fromIdx < 0 || targetIdx < 0) return
    const baseline = captureSnapshot()
    const prevTrays = trays
    const beforeHeads = heads.map(tray => tray.id)
    const next = [...trays]
    const [moved] = next.splice(fromIdx, 1)
    const insertAt = next.findIndex(tray => tray.id === targetId) + (side === 'after' ? 1 : 0)
    next.splice(insertAt, 0, moved)
    trays = next
    const afterHeads = heads.map(tray => tray.id)
    if (beforeHeads.length === afterHeads.length && beforeHeads.every((id, i) => id === afterHeads[i])) {
      trays = prevTrays
      return
    }
    landed = fromId
    wrote = true
    error = ''
    notice = ''
    onupdate?.(known, afterHeads)
    const pos = afterHeads.indexOf(fromId) + 1
    said = `${labelOf(fromId)} · ${pos}/${afterHeads.length}`
    await tick()
    handleOf(fromId)?.focus({ preventScroll: true })
    if (!orderKey) return
    try {
      await setStructureOrder(orderKey, afterHeads)
      changed(known)
      logOp('reorder', `${labelOf(fromId)} #${pos}`, baseline)
    } catch (failure) {
      trays = prevTrays
      onupdate?.(known, beforeHeads)
      error = failure.message
    }
  }

  const canonicalPair = (a, b) => a < b ? [a, b] : [b, a]
  const areLinked = (a, b) => {
    const [x, y] = canonicalPair(a, b)
    return formLinks.some(link => link.a === x && link.b === y)
  }
  async function linkForms(fromChar, targetChar) {
    if (busy || !me || !fromChar || !targetChar || fromChar === targetChar) return
    const [a, b] = canonicalPair(fromChar, targetChar)
    if (areLinked(a, b)) return
    const baseline = captureSnapshot()
    const prevLinks = formLinks
    formLinks = [...formLinks, { a, b, by: me }]
    const targetTrayId = innerOf(targetChar)
    const fromTrayId = innerOf(fromChar)
    const moveNeeded = targetTrayId && fromTrayId !== targetTrayId
    const targetTray = moveNeeded ? trays.find(tray => tray.id === targetTrayId) : null
    error = ''
    notice = ''
    wrote = true
    justLinked = null
    await tick()
    const trayForms = targetTrayId ? listed.filter(f => innerOf(f.char) === targetTrayId || f.char === fromChar) : listed
    const groupEntry = formLinkGroups(trayForms, formLinks).find(e => e.kind === 'group' && e.forms.some(f => f.char === a) && e.forms.some(f => f.char === b))
    if (groupEntry) justLinked = groupEntry.key
    said = t('structure.link', { a, b })
    try {
      await setFormLink(a, b, { grapheme: orderKey })
      const logged = targetTray ? await place(fromChar, targetTray) : false
      if (!logged) { changed(known); logOp('link', `${a} ↔ ${b}`, baseline) }
    } catch (failure) {
      formLinks = prevLinks
      justLinked = null
      error = failure.message
    }
  }
  async function unlinkForms(aChar, bChar) {
    if (busy || !me) return
    const [a, b] = canonicalPair(aChar, bChar)
    if (!areLinked(a, b)) return
    const baseline = captureSnapshot()
    const prevLinks = formLinks
    formLinks = formLinks.filter(link => !(link.a === a && link.b === b))
    error = ''
    notice = ''
    wrote = true
    said = t('structure.unlink', { a, b })
    try {
      await setFormLink(a, b, { grapheme: orderKey, remove: true })
      changed(known)
      logOp('unlink', `${a} ↮ ${b}`, baseline)
    } catch (failure) {
      formLinks = prevLinks
      error = failure.message
    }
  }

  function release() {
    stopScroll()
    if (grip) { const { node, moved } = grip; grip = null; if (moved) settle(node) }
    held = null; lifted = null; over = null; reorderAt = null; linkOver = null; dragging = false
  }
  const holding = (kind, key) => (kind === 'form' ? held : lifted) === key
  function pick(kind, key) {
    if (busy || !me) return
    if (holding(kind, key)) return release()
    release()
    if (kind === 'form') held = key
    else lifted = key
  }
  function drop(to) {
    const char = held, from = lifted, tray = trays.find(tray => tray.id === to)
    if (to === OUT) return char ? dismissForm(char) : split(from)
    release()
    if (tray && char) place(char, tray)
    else if (tray && from) fold(from, tray.id)
  }

  // A drag with a mouse, a pen, or touch; a tap still picks up, and the board scrolls outside handles.
  let grip = null, skipClick = false, skipTimer = 0, scrollFrame = 0, scrollAt = 0
  function aim(element) {
    const inner = element?.closest?.('[data-tray]')
    if (held) return inner && targets.includes(inner.dataset.tray) ? inner.dataset.tray : null
    for (let tray = inner; tray; tray = tray.parentElement?.closest('[data-tray]')) if (targets.includes(tray.dataset.tray)) return tray.dataset.tray
    return null
  }
  const trayAt = (x, y) => aim(document.elementsFromPoint(x, y).find(element => !grip.node.contains(element)))
  function idsTargetAt(x, y) {
    if (!held || !isDescription(held)) return null
    const hit = document.elementsFromPoint(x, y).find(element => !grip.node.contains(element) && board?.contains(element) && element.closest?.('[data-form]'))
    const formEl = hit?.closest?.('[data-form]')
    const target = formEl?.dataset?.form
    if (!target || target === held || !isDescription(target) || areLinked(held, target)) return null
    return target
  }
  function reorderTargetAt(x, y) {
    if (!board || !lifted || folds.has(lifted)) return null
    const nodes = [...board.querySelectorAll(':scope > .tray[data-tray]:not(.loose):not(.out)')]
      .filter(el => el.dataset.tray !== lifted && !el.inert)
    if (!nodes.length) return null
    const boardRect = board.getBoundingClientRect()
    for (const el of nodes) {
      const r = el.getBoundingClientRect()
      if (x >= r.left && x <= r.right && y >= r.top && y <= r.bottom) {
        const stacked = r.width >= boardRect.width * 0.65
        if (stacked) {
          const band = Math.min(34, Math.max(18, r.height * 0.28))
          if (y - r.top <= band) return { trayId: el.dataset.tray, side: 'before', axis: 'y' }
          if (r.bottom - y <= band) return { trayId: el.dataset.tray, side: 'after', axis: 'y' }
          return null
        }
        const band = Math.min(34, Math.max(18, r.width * 0.28))
        if (x - r.left <= band) return { trayId: el.dataset.tray, side: 'before', axis: 'x' }
        if (r.right - x <= band) return { trayId: el.dataset.tray, side: 'after', axis: 'x' }
        return null
      }
    }
    if (x < boardRect.left - 24 || x > boardRect.right + 24 || y < boardRect.top - 24 || y > boardRect.bottom + 24) return null
    const sameRow = nodes.filter(el => {
      const r = el.getBoundingClientRect()
      return y >= r.top - 14 && y <= r.bottom + 14
    })
    const pool = sameRow.length ? sameRow : nodes
    let best = null, bestDist = Infinity
    for (const el of pool) {
      const r = el.getBoundingClientRect()
      const cx = (r.left + r.right) / 2, cy = (r.top + r.bottom) / 2
      const d = Math.hypot(x - cx, y - cy)
      if (d < bestDist) { bestDist = d; best = { el, r } }
    }
    if (!best) return null
    const stacked = !sameRow.length || best.r.width >= boardRect.width * 0.65
    const side = stacked
      ? (y < best.r.top + best.r.height / 2 ? 'before' : 'after')
      : (x < best.r.left + best.r.width / 2 ? 'before' : 'after')
    return { trayId: best.el.dataset.tray, side, axis: stacked ? 'y' : 'x' }
  }
  function stopScroll() { if (scrollFrame) { cancelAnimationFrame(scrollFrame); scrollFrame = 0 } scrollAt = 0 }
  function positionDragged() {
    if (!grip || !grip.moved) return
    const dx = (grip.lastX - grip.x) + ((dialog?.scrollLeft ?? 0) - grip.scrollLeft)
    const dy = (grip.lastY - grip.y) + ((dialog?.scrollTop ?? 0) - grip.scrollTop)
    grip.node.style.translate = `${dx}px ${dy}px`
    if (lifted && !folds.has(lifted)) {
      linkOver = null
      const under = trayAt(grip.lastX, grip.lastY)
      if (under === OUT) {
        reorderAt = null
        over = OUT
      } else {
        const slot = under && folds.has(under) ? null : reorderTargetAt(grip.lastX, grip.lastY)
        if (slot) { reorderAt = slot; over = null }
        else { reorderAt = null; over = under }
      }
    } else if (held && isDescription(held)) {
      reorderAt = null
      const idsHit = idsTargetAt(grip.lastX, grip.lastY)
      if (idsHit) { linkOver = idsHit; over = null }
      else { linkOver = null; over = trayAt(grip.lastX, grip.lastY) }
    } else {
      reorderAt = null
      linkOver = null
      over = trayAt(grip.lastX, grip.lastY)
    }
  }
  function stepScroll(now) {
    if (!grip || !grip.moved || !dialog) { stopScroll(); return }
    const dt = scrollAt ? Math.min(64, now - scrollAt) : 16
    scrollAt = now
    const box = dialog.getBoundingClientRect()
    // In the drawer the header stays on top, so the board's visible top is the header's bottom.
    const top = matchMedia(DRAWER).matches ? dialog.querySelector(':scope > header')?.getBoundingClientRect().bottom ?? box.top : box.top
    const zone = Math.min(72, (box.bottom - top) / 3)
    let speed = 0
    if (grip.lastY < top + zone) speed = -Math.min(1.5, (top + zone - grip.lastY) / zone)
    else if (grip.lastY > box.bottom - zone) speed = Math.min(1.5, (grip.lastY - (box.bottom - zone)) / zone)
    if (speed !== 0) {
      const prev = dialog.scrollTop
      dialog.scrollTop += speed * 0.55 * dt
      if (dialog.scrollTop !== prev) positionDragged()
    }
    scrollFrame = requestAnimationFrame(stepScroll)
  }
  function down(event, kind, key) {
    if (grip || busy || !me || event.button !== 0 || !event.isPrimary) return
    grip = {
      pointer: event.pointerId,
      x: event.clientX,
      y: event.clientY,
      lastX: event.clientX,
      lastY: event.clientY,
      scrollLeft: dialog?.scrollLeft ?? 0,
      scrollTop: dialog?.scrollTop ?? 0,
      node: event.currentTarget.closest(kind === 'form' ? '.token' : '.tray'),
      kind,
      key,
      moved: false,
    }
    try { event.currentTarget.setPointerCapture(event.pointerId) } catch {}
  }
  function move(event) {
    if (!grip || event.pointerId !== grip.pointer) return
    grip.lastX = event.clientX
    grip.lastY = event.clientY
    const dx = event.clientX - grip.x, dy = event.clientY - grip.y
    if (!grip.moved) {
      if (Math.hypot(dx, dy) < 6) return
      const active = grip
      grip = null
      release()
      grip = active
      window.getSelection?.()?.removeAllRanges()
      grip.moved = true; dragging = true
      if (grip.kind === 'form') held = grip.key
      else lifted = grip.key
      if (!scrollFrame) scrollFrame = requestAnimationFrame(stepScroll)
    }
    positionDragged()
  }
  function settle(node) {
    const from = node.style.translate
    node.style.translate = ''
    if (!calm()) node.animate([{ translate: from }, { translate: '0 0' }], { duration: 180, easing: 'ease-out' })
  }
  function up(event) {
    if (!grip || event.pointerId !== grip.pointer) return
    const { node, moved } = grip
    grip = null
    stopScroll()
    if (!moved) return
    skipClick = true
    clearTimeout(skipTimer)
    skipTimer = setTimeout(() => { skipClick = false }, 400)
    if (linkOver && held) {
      const from = held, target = linkOver
      release()
      linkForms(from, target)
      tick().then(() => { if (node.isConnected && !node.inert) settle(node) })
      return
    }
    if (reorderAt && lifted) {
      const { trayId, side } = reorderAt
      const from = lifted
      release()
      reorderTray(from, trayId, side)
      tick().then(() => { if (node.isConnected && !node.inert) settle(node) })
      return
    }
    if (!over) { settle(node); release(); return }
    drop(over)
    tick().then(() => { if (node.isConnected && !node.inert) settle(node) })
  }
  function lost(event) {
    if (!grip || event.pointerId !== grip.pointer) return
    const { node, moved } = grip
    grip = null
    stopScroll()
    if (moved) { settle(node); release() }
  }
  function blockMenu(event) { if (me && !busy) event.preventDefault() }
  onDestroy(() => { stopScroll(); clearTimeout(skipTimer) })
  function tap(event, kind, key) {
    if (skipClick) { skipClick = false; event.stopPropagation(); return }
    if ((held || lifted) && !holding(kind, key)) return
    event.stopPropagation()
    pick(kind, key)
  }
  let spaced = false
  function keys(event, kind, key) {
    if (!holding(kind, key)) return
    const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[event.key]
    if (step && kind === 'tray' && event.shiftKey && !folds.has(key)) {
      event.preventDefault()
      const idx = heads.findIndex(tray => tray.id === key)
      const nextIdx = idx + step
      if (idx >= 0 && nextIdx >= 0 && nextIdx < heads.length) {
        reorderTray(key, heads[nextIdx].id, step < 0 ? 'before' : 'after')
      }
      return
    }
    if (step) {
      event.preventDefault()
      const order = [...board.querySelectorAll('[data-tray]')].map(element => element.dataset.tray).filter(to => targets.includes(to)), at = order.indexOf(over)
      over = order[at < 0 ? (step > 0 ? 0 : order.length - 1) : (at + step + order.length) % order.length] ?? null
      const tray = trays.find(tray => tray.id === over)
      said = over === OUT ? out : tray ? offer(tray) : ''
      if (over) board.querySelector(`[data-tray="${CSS.escape(over)}"]`)?.scrollIntoView({ block: 'nearest', inline: 'nearest' })
    } else if ((event.key === 'Enter' || event.key === ' ') && over) {
      event.preventDefault()
      spaced = event.key === ' '
      drop(over)
    } else if (event.key === 'Escape') { event.preventDefault(); event.stopPropagation(); release() }
  }
  function keyup(event) { if (event.key === ' ' && spaced) { spaced = false; event.preventDefault() } }
  function clicked(event) {
    if (!held && !lifted) return
    const to = aim(event.target)
    if (to) drop(to)
    else release()
  }

  // On a phone the board is a drawer: a downward swipe that starts on its header, away from the header's
  // buttons, carries it down and closes it once it has gone far enough or fast enough.
  const DRAWER = '(max-width: 700px)'
  let swiping = null, settling = 0
  function swipeStart(event) {
    if (swiping !== null || !event.isPrimary || !matchMedia(DRAWER).matches || event.button > 0 || event.target.closest('button, a, input')) return
    const header = event.currentTarget, from = event.clientY, began = event.timeStamp
    let moved = 0
    swiping = event.pointerId
    clearTimeout(settling)
    try { header.setPointerCapture(event.pointerId) } catch {}
    const move = e => {
      if (e.pointerId !== swiping) return
      moved = Math.max(0, e.clientY - from)
      dialog.style.transition = 'none'
      dialog.style.transform = moved ? `translateY(${moved}px)` : ''
    }
    const end = e => {
      if (e.pointerId !== swiping) return
      swiping = null
      header.removeEventListener('pointermove', move)
      header.removeEventListener('pointerup', end)
      header.removeEventListener('pointercancel', end)
      const fast = moved / Math.max(1, e.timeStamp - began) > 0.5
      const away = e.type === 'pointerup' && (moved > dialog.offsetHeight / 4 || (fast && moved > 24))
      dialog.style.transition = calm() ? 'none' : 'transform .18s ease-out'
      dialog.style.transform = away ? 'translateY(100%)' : ''
      const done = () => { dialog.style.transition = ''; dialog.style.transform = ''; if (away) dialog.close() }
      if (calm() || !moved) done()
      else settling = setTimeout(done, 180)
    }
    header.addEventListener('pointermove', move)
    header.addEventListener('pointerup', end)
    header.addEventListener('pointercancel', end)
  }

  // Require both press and release outside the dialog bounds so dragging or text selection that
  // crosses onto the backdrop does not close the dialog.
  let pressedOutside = false
  const outsideDialog = event => {
    if (!dialog) return false
    const box = dialog.getBoundingClientRect()
    return event.clientX < box.left || event.clientX > box.right || event.clientY < box.top || event.clientY > box.bottom
  }
  function dialogPointerDown(event) {
    pressedOutside = event.target === dialog && outsideDialog(event)
  }
  function dialogPointerUp(event) {
    const closeNow = pressedOutside && event.target === dialog && outsideDialog(event)
    pressedOutside = false
    if (closeNow) dialog.close()
    else if (event.target === dialog) release()
  }

  async function add(item) {
    query = ''
    error = ''
    notice = ''
    highlighted = null
    if (!composable(item.char)) return
    const wasListed = listed.some(form => form.char === item.char)
    if (!wasListed) {
      const baseline = captureSnapshot()
      const prevAdded = added
      added = [...added, { char: item.char, script: item.script ?? '', lang: item.lang ?? '' }]
      wrote = true
      try {
        if (me && orderKey) await setStructureBoardForm(orderKey, item.char)
        await refresh([item.char])
        onupdate?.(known, heads.map(tray => tray.id))
        changed(known)
        logOp('add_form', `+ ${item.char}`, baseline)
      } catch (failure) {
        added = prevAdded
        error = failure.message
        return
      }
    }
    const trayId = innerOf(item.char)
    if (trayId) landed = null
    await tick()
    if (trayId) landed = trayId
    highlighted = item.char
    said = [item.char, trayId ? labelOf(trayId) : ''].filter(Boolean).join(' · ')
    await tick()
    const chip = chipOf(item.char)
    chip?.scrollIntoView({ block: 'nearest', inline: 'nearest' })
    chip?.focus({ preventScroll: true })
  }
  async function createStructure(sequence) {
    error = ''
    notice = ''
    let created
    try { created = await customStructure(sequence) } catch (failure) { error = failure.message || t('layers.readError'); return }
    if (created.problem) {
      error = created.problem === 'unstructured' ? t('structure.unstructured') : t('structure.invalid')
      return
    }
    closeCreate()
    query = ''
    const existing = trays.find(tray => tray.id === created.id || tray.label === created.label)
    if (existing) {
      landed = existing.id
      await tick()
      const handle = handleOf(existing.id)
      handle?.scrollIntoView({ block: 'nearest', inline: 'nearest' })
      handle?.focus({ preventScroll: true })
      return
    }
    trays = [...trays, { id: created.id, label: created.label, rank: 0, target: { label: created.label } }]
    landed = created.id
    await tick()
    const handle = handleOf(created.id)
    handle?.scrollIntoView({ block: 'nearest', inline: 'nearest' })
    handle?.focus({ preventScroll: true })
  }
  function toggleCreate() {
    if (creating) { closeCreate(); return }
    release()
    cancelRename()
    error = ''
    notice = ''
    creating = true
    createStart = null
    createTemplateId = null
    createSeq += 1
    tick().then(() => composerEl?.scrollIntoView({ block: 'nearest', behavior: calm() ? 'auto' : 'smooth' }))
  }
  function closeCreate({ refocus = false } = {}) {
    creating = false
    createStart = null
    createTemplateId = null
    if (refocus) tick().then(() => createBtn?.focus())
  }
  function useExistingStructure(tpl) {
    createTemplateId = tpl.id
    createStart = tpl.label
    createSeq += 1
  }
  function handleRenameKeydown(event, tray) {
    if (event.key === 'Escape') {
      event.preventDefault()
      event.stopPropagation()
      cancelRename(true)
    } else if (event.key === 'Enter') {
      event.preventDefault()
      if (event.isComposing || event.keyCode === 229) return
      applyRename(tray, renameDraft)
    }
  }

  const titleOf = form => form.regions ? `${form.char} ${form.regions}` : proposedHere(form.char) ? `${form.char} · ${t('chips.derived')}` : form.char
  function cancel(event) {
    if (pendingConfirm) { event.preventDefault(); pendingConfirm = null }
    else if (renaming) { event.preventDefault(); cancelRename(true) }
    else if (held || lifted) { event.preventDefault(); release() }
    else if (creating) { event.preventDefault(); closeCreate({ refocus: true }) }
  }
  function closed() { if (wrote && busy) changed(known); close() }
  onMount(() => {
    if (!dialog.open) dialog.showModal()
    absorb(opened)
    loadHistory()
    if (current) tick().then(() => chipOf(current)?.focus({ preventScroll: true }))
    refresh(listed.map(form => form.char)).catch(failure => { error = failure.message })
  })
</script>

{#snippet token(form)}
  {@const removable = canTakeOut(form.char)}
  {@const mine = Boolean(mineOf(form.char) || isAdded(form.char))}
  <button type="button" class="piece" class:current={form.char === current} data-form={form.char} aria-pressed={held === form.char} aria-busy={busy === form.char}
    aria-disabled={!me || Boolean(busy)} title={titleOf(form)} aria-label={titleOf(form)}
    onpointerdown={event => down(event, 'form', form.char)} onpointermove={move} onpointerup={up} onpointercancel={lost} onlostpointercapture={lost} oncontextmenu={blockMenu}
    onclick={event => tap(event, 'form', form.char)} onkeydown={event => keys(event, 'form', form.char)}>
    <FormText text={form.char} ids={(known.get(form.char)?.part ?? known.get(form.char))?.label ?? ''} script={form.script} lang={form.lang} />{#if proposedHere(form.char)}<sup aria-hidden="true">*</sup>{/if}
  </button>{#if removable}<button type="button" class="take" class:subtle={!mine} disabled={Boolean(busy)} aria-label={t('structure.take', { form: form.char })} title={t('structure.take', { form: form.char })}
    onclick={event => { event.stopPropagation(); requestDismissForm(form.char) }}>×</button>{/if}
{/snippet}

{#snippet linkIcon()}
  <svg viewBox="0 0 16 16" width="12" height="12" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
    <path d="M6.8 9.2a3 3 0 0 0 4.2 0l1.7-1.7a3 3 0 0 0-4.2-4.2L7.5 4.3" />
    <path d="M9.2 6.8a3 3 0 0 0-4.2 0L3.3 8.5a3 3 0 0 0 4.2 4.2l1-1" />
  </svg>
{/snippet}

{#snippet undoIcon()}
  <svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
    <path d="M4.5 6.5H10a3.5 3.5 0 1 1 0 7H8" />
    <path d="M6.8 4 4.2 6.5 6.8 9" />
  </svg>
{/snippet}
{#snippet redoIcon()}
  <svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
    <path d="M11.5 6.5H6a3.5 3.5 0 1 0 0 7h2" />
    <path d="M9.2 4 11.8 6.5 9.2 9" />
  </svg>
{/snippet}
{#snippet historyIcon()}
  <svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
    <path d="M2.5 8a5.5 5.5 0 1 0 1.4-3.7L2.5 5.7" />
    <path d="M2.5 2.8v2.9h2.9" />
    <path d="M8 5v3.2l2.1 1.3" />
  </svg>
{/snippet}
{#snippet alertIcon()}
  <svg viewBox="0 0 16 16" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
    <circle cx="8" cy="8" r="6" />
    <path d="M8 5.2v3.3" />
    <circle cx="8" cy="11.1" r=".5" fill="currentColor" stroke="none" />
  </svg>
{/snippet}
{#snippet tokenWrap(form)}
  <span class="token" class:mine={canTakeOut(form.char)} class:held={held === form.char} class:dragging={dragging && held === form.char}
    class:linking={dragging && held === form.char && Boolean(linkOver)} class:link-target={linkOver === form.char} class:saving={busy === form.char}
    class:confirming={pendingConfirm?.kind === 'form' && pendingConfirm.key === form.char}
    class:highlighted={highlighted === form.char} onanimationend={() => { if (highlighted === form.char) highlighted = null }}>
    {@render token(form)}{#if linkOver === form.char}<span class="link-badge" aria-hidden="true">{@render linkIcon()}</span>{/if}
  </span>
{/snippet}

{#snippet tokens(list)}
  {#each formLinkGroups(list, formLinks) as entry (entry.key)}
    <span class="token-slot" animate:flip={slide}>
      {#if entry.kind === 'group'}
        <span class="token-group" class:just-linked={justLinked === entry.key}
          onanimationend={event => { event.stopPropagation(); if (justLinked === entry.key) justLinked = null }}>
          {#each entry.forms as form, idx (form.char)}
            {@render tokenWrap(form)}
            {#if idx < entry.forms.length - 1}
              {@const nextForm = entry.forms[idx + 1]}
              {@const edge = entry.edges.find(e => (e.a === form.char && e.b === nextForm.char) || (e.a === nextForm.char && e.b === form.char)) ?? { a: form.char, b: nextForm.char }}
              <button type="button" class="link-join" disabled={!me || Boolean(busy)}
                aria-label={t('structure.unlink', { a: edge.a, b: edge.b })} title={t('structure.unlink', { a: edge.a, b: edge.b })}
                onclick={event => { event.stopPropagation(); unlinkForms(edge.a, edge.b) }}>{@render linkIcon()}</button>
            {/if}
          {/each}
        </span>
      {:else}
        <span class="token-slot" in:receive|global={{ key: entry.form.char }} out:send|global={{ key: entry.form.char }}>
          {@render tokenWrap(entry.form)}
        </span>
      {/if}
    </span>
  {/each}
{/snippet}

{#snippet caption(tray)}
  {#if renaming === tray.id}
    <div class="tray-rename-wrap">
      <form class="tray-rename" onsubmit={event => { event.preventDefault(); applyRename(tray, renameDraft) }}>
        <label class="sr-only" for="{id}-rename-{tray.id}">{t('structure.rename')}</label>
        <input id="{id}-rename-{tray.id}" class="tray-rename-input" type="text" bind:this={renameInput} bind:value={renameDraft}
          disabled={Boolean(busy)} placeholder={t('structure.newPlaceholder')}
          onkeydown={event => handleRenameKeydown(event, tray)} />
        <button type="button" class="tray-act" class:active={renameComposing} disabled={Boolean(busy)}
          aria-expanded={renameComposing} title={t('form.ids.compose')} aria-label={t('form.ids.compose')}
          onclick={event => { event.stopPropagation(); renameComposing = !renameComposing }}>IDS</button>
        <button type="submit" class="tray-act save" disabled={Boolean(busy) || !renameDraft.trim()}
          title={t('structure.renameSave')} aria-label={t('structure.renameSave')}>✓</button>
        <button type="button" class="tray-act" disabled={Boolean(busy)}
          title={t('structure.close')} aria-label={t('structure.close')}
          onclick={event => { event.stopPropagation(); cancelRename(true) }}>×</button>
      </form>
      {#if renameComposing}
        <div class="tray-rename-composer">
          <LazyIdsComposer disabled={Boolean(busy)} start={renameDraft.trim() || tray.label} char={of} useLabel={t('structure.renameSave')} onuse={seq => applyRename(tray, seq)} />
        </div>
      {/if}
    </div>
  {:else}
    <div class="tray-head">
      <h3 lang="zh">
        <button type="button" class="handle" data-handle={tray.id} aria-pressed={lifted === tray.id} aria-busy={busy === tray.id} aria-disabled={!me || Boolean(busy)}
          onpointerdown={event => down(event, 'tray', tray.id)} onpointermove={move} onpointerup={up} onpointercancel={lost} onlostpointercapture={lost} oncontextmenu={blockMenu}
          onclick={event => tap(event, 'tray', tray.id)} ondblclick={event => { event.stopPropagation(); startRename(tray) }} onkeydown={event => keys(event, 'tray', tray.id)}><IdsLabel text={tray.label} caption /></button>
        <span class="tray-count" aria-hidden="true">{tray.forms.length}</span>
      </h3>
      {#if me}
        <div class="tray-actions">
          <button type="button" class="tray-act" disabled={Boolean(busy)}
            aria-label={t('structure.renameFolder', { structure: tray.label })} title={t('structure.rename')}
            onclick={event => { event.stopPropagation(); startRename(tray) }}>✎</button>
          <button type="button" class="tray-act remove" disabled={Boolean(busy)}
            aria-label={foldedByMe(tray.id) ? t('structure.split', { structure: tray.label }) : t('structure.removeFolder', { structure: tray.label })}
            title={foldedByMe(tray.id) ? t('structure.split', { structure: tray.label }) : t('structure.remove')}
            onclick={event => { event.stopPropagation(); requestRemoveFolder(tray) }}>×</button>
        </div>
      {/if}
    </div>
  {/if}
{/snippet}

{#snippet body(tray)}
  {@render caption(tray)}
  <div class="tray-forms">
    {@render tokens(tray.forms)}
    {#if !tray.forms.length && !(over === tray.id && held)}
      <span class="tray-empty">{t('structure.empty')}</span>
    {/if}
    {#if over === tray.id && held}<span class="ghost" aria-hidden="true"><FormText text={held} /></span>{/if}
  </div>
{/snippet}

{#snippet trayList(list, depth = 0)}
  {#each list as tray (tray.id)}
    <section class="tray" class:part={depth > 0} data-depth={depth}
      class:target={targets.includes(tray.id)} class:over={over === tray.id} class:lifted={lifted === tray.id} class:dragging={dragging && lifted === tray.id}
      class:saving={busy === tray.id} class:landed={landed === tray.id} class:empty={!tray.forms.length}
      class:confirming={pendingConfirm?.kind === 'tray' && pendingConfirm.key === tray.id}
      class:insert-before={depth === 0 && reorderAt?.trayId === tray.id && reorderAt.side === 'before'}
      class:insert-after={depth === 0 && reorderAt?.trayId === tray.id && reorderAt.side === 'after'}
      data-insert-axis={depth === 0 && reorderAt?.trayId === tray.id ? reorderAt.axis : undefined}
      onanimationend={event => { if (depth > 0) event.stopPropagation(); if (landed === tray.id) landed = null }} data-tray={tray.id}
      in:receive={{ key: 'tray ' + tray.id }} out:send={{ key: 'tray ' + tray.id }} animate:flip={slide}
      aria-label={targets.includes(tray.id) ? offer(tray) : tray.label}>
      {@render body(tray)}
      {@render trayList(tray.parts, depth + 1)}
      {#if over === tray.id && lifted}<div class="ghost within" lang="zh" aria-hidden="true">{labelOf(lifted)}</div>{/if}
    </section>
  {/each}
{/snippet}

<svelte:window onkeyup={keyup} />

<!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
<dialog class="structure-dialog" bind:this={dialog} aria-labelledby="{id}-title" oncancel={cancel} onclose={closed}
  onkeydown={handleDialogKeydown} onpointerdown={dialogPointerDown} onpointerup={dialogPointerUp}>
  <!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
  <header onpointerdown={swipeStart}>
    <span class="grip" aria-hidden="true"></span>
    <h1 class="overline" id="{id}-title">{t('structure.arrange')}</h1>
    <div class="header-actions">
      {#if me}
        <div class="hdr-group" role="group" aria-label="{t('structure.undo')} / {t('structure.redo')}">
          <button type="button" class="hdr-btn hdr-seg" disabled={!canUndo} title="{t('structure.undo')} (Ctrl+Z)" aria-label={t('structure.undo')} onclick={undo}>
            {@render undoIcon()}<span>{t('structure.undo')}</span>
          </button>
          <button type="button" class="hdr-btn hdr-seg" disabled={!canRedo} title="{t('structure.redo')} (Ctrl+Shift+Z)" aria-label={t('structure.redo')} onclick={redo}>
            {@render redoIcon()}<span>{t('structure.redo')}</span>
          </button>
        </div>
      {/if}
      {#if orderKey}
        <button type="button" class="hdr-btn" class:active={historyOpen} aria-expanded={historyOpen} onclick={() => { historyOpen = !historyOpen; if (historyOpen) loadHistory() }}>
          {@render historyIcon()}<span>{t('structure.history')}</span>{#if history.length}<span class="hdr-badge">{history.length}</span>{/if}
        </button>
      {/if}
      <span class="hdr-sep" aria-hidden="true"></span>
      <button type="button" class="icon-button" aria-label={t('structure.close')} onclick={() => dialog.close()}>×</button>
    </div>
  </header>
  {#if pendingConfirm}
    <div class="confirm-bar" role="alertdialog" aria-live="assertive" transition:slideDown={{ duration: calm() ? 0 : 150 }}>
      <span class="confirm-icon">{@render alertIcon()}</span>
      <span class="confirm-msg">{pendingConfirm.message}</span>
      <div class="confirm-actions">
        <button type="button" class="confirm-cancel" bind:this={confirmCancelBtn} onclick={() => { pendingConfirm = null }}>{t('structure.cancel')}</button>
        <button type="button" class="confirm-ok" onclick={() => pendingConfirm?.onConfirm()}>{t('structure.confirm')}</button>
      </div>
    </div>
  {/if}
  {#if historyOpen}
    <section class="history-panel" aria-label={t('structure.history')} transition:slideDown={{ duration: calm() ? 0 : 180 }}>
      <div class="history-head">
        <span class="history-title">{t('structure.history')}</span>
        {#if history.length}<span class="history-count">{history.length}</span>{/if}
        <button type="button" class="history-close" aria-label={t('structure.close')} onclick={() => { historyOpen = false }}>×</button>
      </div>
      {#if historyLoading && !history.length}
        <p class="history-empty">…</p>
      {:else if !history.length}
        <p class="history-empty">{t('structure.historyEmpty')}</p>
      {:else}
        <ol class="history-list">
          {#each history as entry (entry.version)}
            {@const isCurrent = entry.version === (cursorVersion ?? history[0]?.version)}
            {@const detail = opDetail(entry)}
            <li class="history-row" class:current={isCurrent}>
              <span class="history-dot" aria-hidden="true"></span>
              <span class="history-ver">v{entry.version}</span>
              <span class="history-op">{opLabel(entry)}</span>
              {#if detail}<span class="history-detail" lang="zh">{detail}</span>{/if}
              <span class="history-meta" title={entry.created_at}>{formatTime(entry.created_at)}</span>
              {#if isCurrent}
                <span class="history-current">{t('structure.current')}</span>
              {:else if me}
                <button type="button" class="history-restore" disabled={Boolean(busy)} onclick={() => applyRestore(entry.version)}>{t('structure.restore')}</button>
              {/if}
            </li>
          {/each}
        </ol>
      {/if}
    </section>
  {/if}
  <!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -->
  <div class="board" class:holding={held || lifted} class:dragging data-ids-quiet={held || lifted ? '' : undefined} bind:this={board} onclick={clicked}>
    {@render trayList(heads, 0)}
    {#each looseGroups as group (group.id)}
      <section class="tray loose" animate:flip={slide} aria-labelledby={group.label ? `${id}-${group.id}` : undefined}>
        {#if group.label}<div class="tray-head"><h3 id="{id}-{group.id}" lang="zh" title={t('chips.jibo')}><span class="sr-only">{t('chips.jibo')}</span><span class="jibo"><IdsLabel text={group.label} caption /></span><span class="tray-count" aria-hidden="true">{group.items.length}</span></h3></div>{/if}
        <div class="tray-forms">{@render tokens(group.items)}</div>
      </section>
    {/each}
    {#if out}
      <button type="button" class="tray out target" class:over={over === OUT} data-tray={OUT}>{out}</button>
    {/if}
  </div>
  <footer>
    <div class="structure-tools">
      {#if me}
        <button type="button" class="structure-create" bind:this={createBtn} aria-expanded={creating} aria-controls="{id}-composer" disabled={Boolean(busy)}
          onclick={toggleCreate}>+ {t('structure.create')}</button>
      {/if}
      <div class="structure-tool structure-form-group">
        <span class="structure-tool-label" aria-hidden="true">{t('form.add')}</span>
        <CharacterSearch compact codePoints bind:value={query} label={t('form.add')} placeholder={t('search.placeholder')} onselect={add} />
      </div>
    </div>
    {#if creating && me}
      <div id="{id}-composer" class="structure-composer" bind:this={composerEl}>
        <div class="structure-composer-head">
          <span class="structure-composer-title">{t('structure.create')}</span>
          <button type="button" class="structure-composer-close" aria-label={t('structure.close')} title={t('structure.close')}
            onclick={() => closeCreate({ refocus: true })}>×</button>
        </div>
        {#if existingStructures.length}
          <div class="structure-templates" role="group" aria-label={t('structure.startExisting')}>
            <span class="structure-composer-title">{t('structure.startExisting')}</span>
            <div class="structure-template-chips">
              {#each existingStructures as tpl (tpl.id)}
                <button type="button" class="structure-template" class:active={createTemplateId === tpl.id} aria-pressed={createTemplateId === tpl.id}
                  disabled={Boolean(busy)} title={tpl.label} onclick={() => useExistingStructure(tpl)}>
                  <IdsLabel text={tpl.label} card={false} />{#if tpl.count}<small class="structure-template-count" aria-hidden="true">{tpl.count}</small>{/if}
                </button>
              {/each}
            </div>
          </div>
        {/if}
        {#key createSeq}
          <LazyIdsComposer disabled={Boolean(busy)} start={createStart ?? (query.trim() || of)} char={of} useLabel={t('structure.create')} onuse={createStructure} />
        {/key}
      </div>
    {/if}
    {#if error}<p class="structure-error" role="alert">{error}</p>{/if}
    {#if notice}<p class="structure-notice" role="status">{notice}</p>{/if}
  </footer>
  <p class="said" aria-live="polite">{said}</p>
</dialog>

<style>
  .structure-dialog{inset:0;margin:auto;width:min(940px,calc(100vw - 32px));height:fit-content;max-height:calc(100dvh - 32px);padding:20px 24px 24px;
    border:1px solid var(--line);border-radius:12px;background:var(--surface);color:var(--ink);box-shadow:0 20px 60px var(--shadow);overflow:auto;overscroll-behavior:contain}
  .structure-dialog[open]{display:flex;flex-direction:column;gap:16px}
  .structure-dialog::backdrop{background:light-dark(#16151f40, rgb(0 0 0 / 50%));overflow:hidden;overscroll-behavior:contain}
  header{display:flex;align-items:center;justify-content:space-between;gap:12px}
  header h1{margin:0;font-weight:500}
  .board{display:flex;flex-wrap:wrap;align-items:flex-start;gap:12px}
  .board.dragging,.board.dragging :global(*){cursor:grabbing;-webkit-user-select:none;user-select:none}
  .tray{position:relative;display:flex;flex-direction:column;gap:8px;min-width:160px;padding:10px 12px 12px;border:1px solid var(--line);border-radius:10px;background:var(--paper);
    transition:border-color .15s,background-color .15s,box-shadow .15s}
  .tray.insert-before[data-insert-axis="y"]::before,.tray.insert-after[data-insert-axis="y"]::after{
    content:"";position:absolute;left:6px;right:6px;height:3px;border-radius:999px;background:var(--accent);box-shadow:0 0 8px var(--accent);pointer-events:none;z-index:4}
  .tray.insert-before[data-insert-axis="y"]::before{top:-8px}
  .tray.insert-after[data-insert-axis="y"]::after{bottom:-8px}
  .tray.insert-before[data-insert-axis="x"]::before,.tray.insert-after[data-insert-axis="x"]::after{
    content:"";position:absolute;top:6px;bottom:6px;width:3px;border-radius:999px;background:var(--accent);box-shadow:0 0 8px var(--accent);pointer-events:none;z-index:4}
  .tray.insert-before[data-insert-axis="x"]::before{left:-8px}
  .tray.insert-after[data-insert-axis="x"]::after{right:-8px}
  .tray.empty{border-style:dashed}
  .tray-head{display:flex;align-items:center;justify-content:space-between;gap:8px}
  .tray h3{display:flex;align-items:center;gap:6px;margin:0;font-size:15px;font-weight:400;line-height:1.3;min-width:0}
  .tray-count{font-size:11px;font-variant-numeric:tabular-nums;color:var(--muted);padding:1px 5px;border-radius:99px;background:var(--surface);border:1px solid var(--line)}
  .tray-actions{display:inline-flex;align-items:center;gap:2px;flex:none}
  .tray-act{display:inline-flex;align-items:center;justify-content:center;min-width:24px;height:24px;padding:0 5px;border:1px solid transparent;border-radius:5px;
    background:transparent;color:var(--muted);font-size:13px;line-height:1;cursor:pointer}
  .tray-act:not(:disabled):hover{color:var(--ink);border-color:var(--line);background:var(--surface)}
  .tray-act.active{color:var(--accent);border-color:var(--accent);background:var(--accent-light)}
  .tray-act.save:not(:disabled){color:var(--good)}
  .tray-act.save:not(:disabled):hover{border-color:var(--good)}
  .tray-act.remove:not(:disabled):hover{color:var(--wrong);border-color:var(--wrong)}
  .tray-rename-wrap{display:flex;flex-direction:column;gap:8px}
  .tray-rename{display:flex;align-items:center;gap:4px}
  .tray-rename-input{flex:1 1 120px;min-width:0;padding:3px 7px;font-size:14px;font-family:var(--char-font);border:1px solid var(--accent);border-radius:5px;
    background:var(--surface);color:var(--ink)}
  .tray-rename-composer{padding:10px;border:1px solid var(--line);border-radius:8px;background:var(--surface)}
  .tray-empty{font-size:12px;color:var(--muted);align-self:center;padding:6px 4px}
  /* A caption is the tray's handle, marked by a grip. */
  .handle{display:inline-flex;align-items:center;gap:6px;border:0;border-radius:4px;background:transparent;padding:0;font:inherit;color:inherit;text-align:left;cursor:grab;-webkit-user-select:none;user-select:none;-webkit-touch-callout:none}
  .handle:not([aria-disabled="true"]){touch-action:none}
  .handle::before{content:"";flex:none;width:6px;height:10px;opacity:.45;background:radial-gradient(circle,currentColor 1px,transparent 1.2px) 0 0/3px 3.34px}
  .handle[aria-disabled="true"]{cursor:default}
  .handle[aria-disabled="true"]::before{display:none}
  .handle:not([aria-disabled="true"]):hover{color:var(--accent)}
  /* A tray folded into another stands within it, alternating surface/paper across nested layers. */
  .tray.part{min-width:0;padding:8px 10px 10px;background:var(--surface)}
  .tray.part .tray.part{background:var(--paper)}
  .tray.part .tray.part .tray.part{background:var(--surface)}
  .tray.part .tray.part .tray.part .tray.part{background:var(--paper)}
  .tray[inert] .tray.part{visibility:hidden}
  .tray.lifted{border-color:var(--accent);box-shadow:0 0 0 2px var(--accent)}
  .tray.dragging{position:relative;z-index:3;scale:1.02;box-shadow:0 10px 24px var(--shadow)}
  .tray.saving{opacity:.7}
  .ghost.within{align-self:flex-start;font-size:15px;padding:8px 10px}
  .tray.loose{border-style:dotted;background:transparent}
  .tray.loose .jibo{padding:2px 4px;color:var(--muted)}
  .tray-forms{position:relative;display:flex;flex-wrap:wrap;gap:6px;min-height:36px}
  .tray.out{flex:1 1 100%;align-items:center;justify-content:center;min-height:44px;font-size:13px;color:var(--accent);background:transparent}
  .tray.target{border-style:dashed;border-color:var(--accent);cursor:copy}
  .tray.over{border-style:solid;background:var(--accent-light);box-shadow:0 0 0 2px var(--accent)}
  .tray.landed{animation:landed .7s ease-out}
  @keyframes landed{from{background:var(--accent-light);box-shadow:0 0 0 2px var(--accent)}}
  .token-slot{display:inline-flex}
  .token{position:relative;display:inline-flex;align-items:stretch;border-radius:7px;transition:transform .16s ease-out,box-shadow .16s ease-out}
  .token.link-target{transform:scale(1.05);box-shadow:0 0 0 2px var(--accent),0 0 18px color-mix(in srgb,var(--accent) 45%,transparent);z-index:2}
  .token.link-target .piece{border-color:var(--accent);background:var(--accent-light)}
  .token.dragging.linking .piece{border-color:var(--accent);box-shadow:0 0 0 2px var(--accent),0 0 14px color-mix(in srgb,var(--accent) 35%,transparent)}
  .link-badge{position:absolute;top:-9px;right:-9px;display:inline-flex;align-items:center;justify-content:center;width:20px;height:20px;border-radius:999px;
    background:var(--accent);color:var(--on-color,#fff);box-shadow:0 2px 8px color-mix(in srgb,var(--accent) 55%,transparent);pointer-events:none;
    animation:linkPulse .9s ease-in-out infinite}
  @keyframes linkPulse{0%,100%{transform:scale(1)}50%{transform:scale(1.16)}}
  .token-group{display:inline-flex;flex-wrap:wrap;align-items:center;gap:3px;padding:3px 5px;border:1.5px solid color-mix(in srgb,var(--accent) 55%,var(--line));
    border-radius:10px;background:color-mix(in srgb,var(--accent-light) 55%,var(--surface));transition:border-color .2s,background-color .2s,box-shadow .2s}
  .token-group.just-linked{animation:linkFuse .75s cubic-bezier(.22,1.2,.36,1)}
  @keyframes linkFuse{
    0%{transform:scale(.92);box-shadow:0 0 0 0 color-mix(in srgb,var(--accent) 70%,transparent)}
    45%{transform:scale(1.04);box-shadow:0 0 0 8px color-mix(in srgb,var(--accent) 22%,transparent),0 0 22px color-mix(in srgb,var(--accent) 45%,transparent)}
    100%{transform:scale(1);box-shadow:0 0 0 14px transparent}
  }
  .link-join{display:inline-flex;align-items:center;justify-content:center;width:24px;height:24px;padding:0;border-radius:999px;
    border:1px solid color-mix(in srgb,var(--accent) 45%,var(--line));background:var(--surface);color:var(--accent);
    transition:color .15s,border-color .15s,background-color .15s,transform .15s}
  .link-join:not(:disabled):hover,.link-join:not(:disabled):focus-visible{color:var(--wrong);border-color:var(--wrong);
    background:color-mix(in srgb,var(--wrong) 10%,var(--surface));transform:scale(1.1)}
  .piece sup{font-size:11px;line-height:1;color:var(--muted);margin-left:-4px;align-self:flex-start}
  .piece{display:inline-flex;align-items:baseline;gap:6px;padding:4px 10px;font-size:22px;line-height:1.2;cursor:grab;-webkit-user-select:none;user-select:none;-webkit-touch-callout:none;
    font-family:var(--char-font)}
  .piece:not([aria-disabled="true"]){touch-action:none}
  .piece[aria-disabled="true"]{cursor:default}
  .piece:not([aria-disabled="true"]):hover{border-color:var(--accent)}
  .piece.current{border-color:var(--line-strong);box-shadow:inset 0 -2px 0 var(--line-strong)}
  .token.mine .piece{border-right:0;border-top-right-radius:0;border-bottom-right-radius:0}
  .take{padding:0 7px;font-size:15px;line-height:1;color:var(--muted);border-top-left-radius:0;border-bottom-left-radius:0;transition:opacity .15s,color .15s,border-color .15s}
  .take.subtle{opacity:.45}
  .token:hover .take.subtle,.token:focus-within .take.subtle{opacity:1}
  .take:not(:disabled):hover{color:var(--wrong);border-color:var(--wrong)}
  .token.held .piece,.token.held .take{border-color:var(--accent);background:var(--accent-light)}
  .token.held:not(.dragging){box-shadow:0 0 0 2px var(--accent)}
  .token.dragging{z-index:2;scale:1.06;filter:drop-shadow(0 8px 14px var(--shadow))}
  .token.saving{opacity:.55}
  .token.highlighted .piece{animation:landed .9s ease-out}
  .ghost{display:inline-flex;align-items:baseline;padding:4px 10px;border:1px dashed var(--accent);border-radius:7px;font-size:22px;line-height:1.2;color:var(--accent);opacity:.75;
    font-family:var(--char-font)}
  footer{display:flex;flex-direction:column;gap:8px;padding-top:10px;border-top:1px solid var(--line)}
  .structure-tools{display:flex;flex-wrap:wrap;align-items:flex-end;justify-content:space-between;gap:12px 16px}
  .structure-tool{display:flex;flex-direction:column;gap:4px;min-width:0}
  .structure-form-group{flex:1 1 220px;max-width:300px;margin-left:auto}
  .structure-tool-label{font-size:12px;line-height:1.2;color:var(--muted)}
  footer :global(.character-search){width:100%;min-width:0}
  .structure-create{white-space:nowrap;font-size:13px;padding:6px 12px}
  .structure-create[aria-expanded="true"]{color:var(--accent);border-color:var(--accent);background:var(--accent-light)}
  .structure-composer{display:flex;flex-direction:column;gap:12px;padding:12px;border:1px solid var(--line);border-radius:10px;background:var(--paper)}
  .structure-composer-head{display:flex;align-items:center;justify-content:space-between;gap:8px}
  .structure-composer-title{font-size:11px;color:var(--muted)}
  .structure-composer-close{border:0;background:transparent;color:var(--muted);padding:2px 6px;font-size:18px;line-height:1;border-radius:5px}
  .structure-composer-close:hover{color:var(--ink);background:var(--surface)}
  .structure-templates{display:flex;flex-direction:column;gap:6px}
  .structure-template-chips{display:flex;flex-wrap:wrap;gap:6px;max-height:132px;overflow:auto}
  .structure-template{display:inline-flex;align-items:center;gap:5px;padding:4px 9px;font-size:15px;line-height:1.25;font-family:var(--char-font);background:var(--surface)}
  .structure-template:not(:disabled):hover{border-color:var(--accent)}
  .structure-template.active{border-color:var(--accent);background:var(--accent-light);color:var(--accent)}
  .structure-template-count{font-size:11px;font-variant-numeric:tabular-nums;color:var(--muted);padding:0 4px;border-radius:99px;background:var(--paper);border:1px solid var(--line)}
  .structure-error,.structure-notice{margin:0;font-size:12px;line-height:1.4;color:var(--wrong)}
  .structure-notice{color:var(--muted)}
  .header-actions{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
  .hdr-group{display:inline-flex;align-items:center;border-radius:7px;overflow:hidden;border:1px solid var(--line);background:var(--paper)}
  .hdr-btn{display:inline-flex;align-items:center;gap:5px;padding:5px 10px;font-size:12px;font-weight:500;line-height:1.2;border:1px solid var(--line);border-radius:7px;background:var(--paper);color:var(--ink);cursor:pointer;transition:border-color .15s,background .15s,color .15s}
  .hdr-btn.hdr-seg{border:0;border-radius:0;background:transparent}
  .hdr-btn.hdr-seg + .hdr-btn.hdr-seg{border-left:1px solid var(--line)}
  .hdr-btn:hover:not(:disabled){border-color:var(--line-strong);background:var(--surface)}
  .hdr-btn.hdr-seg:hover:not(:disabled){background:var(--surface)}
  .hdr-btn:disabled{opacity:.38;cursor:default}
  .hdr-btn.active{border-color:var(--accent);background:var(--accent-light);color:var(--accent)}
  .hdr-badge{display:inline-flex;align-items:center;justify-content:center;min-width:17px;height:17px;padding:0 5px;border-radius:999px;font-size:10px;font-weight:600;font-variant-numeric:tabular-nums;background:var(--line);color:var(--ink)}
  .hdr-btn.active .hdr-badge{background:var(--accent);color:#fff}
  .hdr-sep{width:1px;height:18px;background:var(--line);margin:0 2px}
  .confirm-bar{display:flex;align-items:center;gap:10px;flex-wrap:wrap;padding:10px 14px;border:1px solid color-mix(in srgb, var(--wrong) 45%, var(--line));border-radius:9px;background:color-mix(in srgb, var(--wrong) 7%, var(--paper));box-shadow:0 2px 10px color-mix(in srgb, var(--wrong) 8%, transparent)}
  .confirm-icon{display:inline-flex;color:var(--wrong);flex-shrink:0}
  .confirm-msg{flex:1 1 200px;font-size:13px;font-weight:500;line-height:1.4;color:var(--ink);font-family:var(--char-font)}
  .confirm-actions{display:flex;align-items:center;gap:6px;flex-shrink:0;margin-left:auto}
  .confirm-cancel,.confirm-ok{padding:5px 12px;font-size:12px;font-weight:500;border-radius:6px;cursor:pointer;border:1px solid var(--line);background:var(--surface);color:var(--ink);transition:filter .15s,border-color .15s}
  .confirm-cancel:hover{border-color:var(--line-strong)}
  .confirm-ok{border-color:light-dark(#b91c1c, #dc2626);background:light-dark(#b91c1c, #dc2626);color:#fff}
  .confirm-ok:hover{filter:brightness(1.08)}
  .token.confirming .piece,.token.confirming .take{border-color:var(--wrong);box-shadow:0 0 0 2px color-mix(in srgb, var(--wrong) 28%, transparent)}
  .tray.confirming{border-color:var(--wrong);box-shadow:0 0 0 2px color-mix(in srgb, var(--wrong) 22%, transparent)}
  .history-panel{border:1px solid var(--line);border-radius:10px;background:var(--paper);overflow:hidden}
  .history-head{display:flex;align-items:center;gap:6px;padding:7px 12px;border-bottom:1px solid var(--line);background:color-mix(in srgb, var(--surface) 60%, var(--paper))}
  .history-title{font-size:11px;font-weight:600;letter-spacing:.04em;text-transform:uppercase;color:var(--muted)}
  .history-count{font-size:10px;font-weight:600;font-variant-numeric:tabular-nums;padding:1px 6px;border-radius:999px;background:var(--line);color:var(--ink)}
  .history-close{margin-left:auto;border:0;background:transparent;color:var(--muted);font-size:15px;line-height:1;padding:2px 5px;border-radius:4px;cursor:pointer}
  .history-close:hover{color:var(--ink);background:var(--line)}
  .history-empty{margin:0;padding:12px;font-size:12px;color:var(--muted)}
  .history-list{list-style:none;margin:0;padding:8px 10px;max-height:200px;overflow:auto;display:flex;flex-direction:column;gap:2px;position:relative}
  .history-row{display:flex;align-items:center;gap:8px;padding:6px 8px 6px 20px;border-radius:7px;font-size:12px;position:relative;transition:background .12s}
  .history-row::before{content:'';position:absolute;left:9px;top:0;bottom:0;width:1px;background:var(--line)}
  .history-row:first-child::before{top:50%}
  .history-row:last-child::before{bottom:50%}
  .history-row:only-child::before{display:none}
  .history-dot{position:absolute;left:6px;top:50%;width:7px;height:7px;border-radius:999px;transform:translateY(-50%);background:var(--paper);border:1.5px solid var(--line-strong);z-index:1}
  .history-row.current{background:color-mix(in srgb, var(--accent) 10%, transparent)}
  .history-row.current .history-dot{background:var(--accent);border-color:var(--accent);box-shadow:0 0 0 3px color-mix(in srgb, var(--accent) 20%, transparent)}
  .history-ver{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:11px;font-weight:600;font-variant-numeric:tabular-nums;padding:1px 6px;border-radius:4px;background:var(--line);color:var(--ink);flex-shrink:0}
  .history-row.current .history-ver{background:var(--accent);color:#fff}
  .history-op{font-weight:500;color:var(--ink);flex-shrink:0}
  .history-detail{flex:1 1 auto;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-family:var(--char-font);color:var(--muted)}
  .history-meta{margin-left:auto;font-size:11px;color:var(--muted);flex-shrink:0;font-variant-numeric:tabular-nums}
  .history-current{padding:2px 8px;font-size:11px;font-weight:500;border-radius:999px;background:color-mix(in srgb, var(--accent) 16%, transparent);color:var(--accent);flex-shrink:0}
  .history-restore{padding:3px 9px;font-size:11px;font-weight:500;border:1px solid var(--line);border-radius:6px;background:var(--surface);color:var(--ink);cursor:pointer;flex-shrink:0;transition:border-color .15s,color .15s}
  .history-restore:hover:not(:disabled){border-color:var(--accent);color:var(--accent)}
  .history-restore:disabled{opacity:.42;cursor:default}
  .sr-only{position:absolute;width:1px;height:1px;padding:0;margin:-1px;overflow:hidden;clip-path:inset(50%);white-space:nowrap;border:0}
  .said{position:absolute;width:1px;height:1px;margin:-1px;overflow:hidden;clip-path:inset(50%);white-space:nowrap}
  .grip{display:none}
  @media(max-width:700px){
    .structure-dialog{inset:auto 0 0;margin:0;width:100%;max-width:none;max-height:calc(100dvh - 48px);padding:0 16px calc(16px + env(safe-area-inset-bottom));
      border-width:1px 0 0;border-radius:16px 16px 0 0;box-shadow:0 -12px 40px var(--shadow)}
    .structure-dialog[open]{animation:drawer-up .24s cubic-bezier(.2,.8,.2,1)}
    header{position:sticky;top:0;z-index:5;margin:0 -16px;padding:20px 16px 10px;background:var(--surface);border-bottom:1px solid var(--line);touch-action:none}
    .grip{display:block;position:absolute;top:8px;left:50%;width:36px;height:4px;translate:-50% 0;border-radius:999px;background:var(--line-strong)}
    .header-actions{gap:6px}
    .hdr-btn{padding:7px 9px}
    .tray.dragging,.token.dragging{z-index:6}
    .hdr-btn > span:not(.hdr-badge){position:absolute;width:1px;height:1px;margin:-1px;overflow:hidden;clip-path:inset(50%);white-space:nowrap}
    .piece,.ghost{font-size:19px;padding:3px 8px}
  }
  @keyframes drawer-up{from{transform:translateY(100%)}}
  @media(prefers-reduced-motion:reduce){.structure-dialog[open]{animation:none}}
  @media(prefers-reduced-motion:reduce){.tray{transition:none}.tray.landed,.token.highlighted .piece,.token-group.just-linked,.link-badge{animation-duration:1ms}}
</style>
