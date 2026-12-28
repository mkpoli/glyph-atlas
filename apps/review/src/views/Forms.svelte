<script>
  import { onMount, onDestroy, untrack } from 'svelte'
  import { tileDate } from '../lib/dating.js'
  import SiteLinks from '../components/SiteLinks.svelte'
  import ViewSwitch from '../components/ViewSwitch.svelte'
  import { page } from '$app/state'
  import Glyph from '../components/Glyph.svelte'
  import ReferenceGlyph from '../components/ReferenceGlyph.svelte'
  import ScriptText from '../components/ScriptText.svelte'
  import FormText from '../components/FormText.svelte'
  import IdsComposer from '../components/IdsComposer.svelte'
  import OriginText from '../components/OriginText.svelte'
  import FormReview from '../components/FormReview.svelte'
  import GlyphContext from '../components/GlyphContext.svelte'
  import StyleOptions from '../components/StyleOptions.svelte'
  import { CROP_STYLES, styleCrops, unstyleCrops } from '../lib/cropStyle.js'
  import { fromAction } from 'svelte/attachments'
  import { showsContext, clearContext } from '../lib/glyphContext.svelte.js'
  import { useInspector, cropAddress } from '../lib/inspector.svelte.js'
  import { families as loadFamilies, family as loadFamily, members as loadMembers, paletteOf, split as loadSplit } from '../lib/forms.js'
  import { history, step, undo, redo } from '../lib/formHistory.svelte.js'
  import { number } from '../lib/client.js'
  import { suggest } from '../lib/layers.js'
  import { t, around, localize, delocalize } from '../lib/i18n.svelte.js'
  import { rememberLastBrowse } from '../lib/cropReturn.js'
  import { rewriteAddress } from '../lib/listAddress.js'
  import { graphemeAddress, slug } from '../lib/addresses.js'
  import { graphemeLabel, labelParts, labelSize } from '$worker/graphemeLabel.ts'
  import { originTitle } from '../lib/origin.js'

  // The family the address names; none, the first of the list. `onshow` is told each family shown.
  let { initialFamily = '', onshow = () => {} } = $props()
  let list = $state([]), filter = $state(''), current = $state(null), code = $state(untrack(() => initialFamily))
  let active = $state(0), open = $state(null), glyphs = $state([]), total = $state(0), order = $state('typical')
  let chosen = $state(new Set()), anchor = null, busy = $state(false), error = $state(''), notice = $state('')
  let correcting = $state(false), correction = $state('')
  // Explicit crop-style assignment for the opened cluster's selection (or all loaded members), saved
  // through the canonical `/atlas/styles` writer in batches of 48 with revision-guarded undo.
  let styleChoice = $state(null), styleDone = $state(null)
  // Clusters picked together with ctrl/cmd-click, shift-click or X; one form then names them all.
  let picked = $state(new Set()), pickAnchor = null, arrange = $state('shape')
  // A cluster divided by shape on request; groups are a way to select glyphs, not a stored result.
  let splitK = $state(0), groups = $state([])
  // What is on its way: a family being switched to, an opened cluster's glyphs, a split.
  let loadingFamily = $state(''), loadingMembers = $state(false), loadingSplit = $state(false)
  // Cluster by cluster review of every glyph, entered from the cluster grid.
  let reviewing = $state(false)
  // The description editor, for a form Unicode lacks; it starts from the family character's structure.
  let composing = $state(false)
  // A cluster is done once it is named or marked, or every glyph has a form or was reported as not belonging.
  const isOpen = c => !c.form && !c.issue && c.assigned + c.rejected < c.count
  // A cluster joins its form's panel once it is done, or once more than half of its glyphs not reported
  // have one form; the glyphs still without a form are counted on it there.
  const grouped = c => !isOpen(c) || 2 * c.majority_count > c.count - c.rejected
  const unnamed = c => c.form || c.issue ? 0 : c.count - c.assigned - c.rejected
  const cluster = $derived(current?.items[active] ?? null)
  const styleTargets = $derived.by(() => {
    if (!open) return []
    const pool = splitK ? groups.flatMap(g => g.items) : glyphs
    const byId = new Map(pool.map(g => [g.id, g]))
    const list = chosen.size ? [...chosen].map(id => byId.get(id) ?? { id }) : pool
    return list.map(g => ({
      id: g.id,
      ...(g.revision == null ? {} : { revision: g.revision }),
      style: g.crop_style ?? null,
      style_basis: g.crop_style_basis ?? null,
      style_inherited: g.crop_style_inherited ?? null,
    }))
  })
  function patchCropStyles(styled) {
    if (!styled?.length) return
    const updates = new Map(styled.map(({ after }) => [after.id, after]))
    const patch = g => {
      const next = updates.get(g.id)
      return next ? { ...g, revision: next.revision, crop_style: next.style, crop_style_basis: next.style_basis, crop_style_inherited: next.style_inherited } : g
    }
    glyphs = glyphs.map(patch)
    if (splitK) groups = groups.map(group => ({ ...group, items: group.items.map(patch) }))
  }
  async function applyStyle() {
    if (busy || history.busy || !styleChoice || !styleTargets.length) return
    const style = styleChoice
    busy = true; error = ''
    try {
      const { styled, refused, kept } = await styleCrops(styleTargets, style)
      patchCropStyles(styled)
      styleDone = { style, styled, refused: refused.length, kept: kept.length }
      styleChoice = null
      if (refused.length) error = t('bulk.refused', { count: refused.length })
    } catch (e) {
      patchCropStyles(e.styled)
      if (e.styled?.length) styleDone = { style, styled: e.styled, refused: e.refused?.length ?? 0, kept: e.kept?.length ?? 0 }
      error = e.message
    } finally { busy = false }
  }
  async function undoStyle() {
    if (busy || history.busy || !styleDone?.styled?.length) return
    busy = true; error = ''
    try {
      const back = await unstyleCrops(styleDone.styled)
      patchCropStyles(back.styled)
      styleDone = null
      notice = t('forms.notice.undone')
      setTimeout(() => notice = '', 2200)
    } catch (e) {
      patchCropStyles(e.styled)
      error = e.message
    } finally { busy = false }
  }
  // The box asks the search Explore asks: a character, a variant of it, a reading (そうろう finds 候), a
  // code point or a description. The list keeps the families of the characters it answers, in its order.
  let found = $state(null), finding = $state(false), findFailed = $state(false), composingFind = false, findTimer, findRequest = 0, findAbort = null
  // A character's own family first: 仿 may also stand in 倣's family and still have its own.
  const familyByChar = $derived.by(() => {
    const by = new Map(list.map(f => [f.char, f]))
    for (const f of list) for (const char of f.label.split(/ [=~] /)) if (!by.has(char)) by.set(char, f)
    return by
  })
  const shown = $derived.by(() => {
    if (!filter.trim()) return list
    // Only the answer to the query in the box: an older one is never picked from.
    if (found?.query !== filter) return []
    const seen = new Set()
    return found.items.flatMap(item => {
      const f = familyByChar.get(item.char) ?? familyByChar.get(item.grapheme?.char)
      if (!f || seen.has(f.code_point)) return []
      seen.add(f.code_point); return [f]
    })
  })
  function find(text) {
    clearTimeout(findTimer); findAbort?.abort()
    const request = ++findRequest
    findFailed = false
    if (!text.trim()) { found = null; finding = false; return }
    finding = true
    findTimer = setTimeout(async () => {
      findAbort = new AbortController()
      try {
        const answer = await suggest(text, 48, AbortSignal.any([findAbort.signal, AbortSignal.timeout(8000)]))
        if (request === findRequest) found = { query: text, items: answer?.items ?? [] }
      } catch {
        if (request === findRequest) { found = { query: text, items: [] }; findFailed = true }
      } finally {
        if (request === findRequest) finding = false
      }
    }, 120)
  }
  // Characters the search answers that have no family here: the reader is told they have no forms yet.
  const formless = $derived(found?.query === filter && !shown.length ? found.items.filter(item => !familyByChar.has(item.char)).slice(0, 6).map(item => item.char).join(' ') : '')
  // The list holds thousands of families; only the rows in view, and a few either side, are drawn.
  // ROW is the height the stylesheet gives each row.
  const ROW = 50, OVERSCAN = 10
  let familyList = $state(null), listTop = $state(0), listHeight = $state(1000)
  const rows = $derived.by(() => {
    const from = Math.max(0, Math.floor(listTop / ROW) - OVERSCAN)
    const to = Math.min(shown.length, Math.ceil((listTop + listHeight) / ROW) + OVERSCAN)
    return { from, to, items: shown.slice(from, to) }
  })
  function refilter() { if (familyList) familyList.scrollTop = 0; listTop = 0; if (!composingFind) find(filter) }
  // A list scrolled before the page hydrated starts from where it was scrolled to.
  $effect(() => { if (familyList) listTop = familyList.scrollTop })
  const byForm = $derived(new Map((current?.forms ?? []).map(f => [f.char, f])))
  // The forms a key or a click assigns: the encoded ones, then the descriptions already in use.
  const palette = $derived(paletteOf(current))
  const pickedClusters = $derived((current?.items ?? []).filter(c => picked.has(c.id)))
  const composerTarget = $derived(JSON.stringify(chosen.size ? ['glyphs', ...chosen]
    : ['clusters', ...(pickedClusters.length ? pickedClusters.map(c => c.id) : [cluster?.id])]))
  const target = $derived(chosen.size ? t('forms.target.selectedGlyphs', { count: chosen.size })
    : pickedClusters.length > 1 ? t('forms.target.clusters', { clusters: pickedClusters.length, glyphs: number(pickedClusters.reduce((n, c) => n + c.count, 0)) })
    : pickedClusters.length === 1 ? t('forms.target.clusterGlyphs', { label: pickedClusters[0].label, count: pickedClusters[0].count })
    : cluster ? t('forms.target.clusterGlyphs', { label: cluster.label, count: cluster.count }) : '')

  // Only the latest list asked for is shown: one read after a decision replaces an older one on its way.
  let listRequest = 0
  async function refreshList(options) {
    const request = ++listRequest, items = (await loadFamilies(options)).items
    if (request === listRequest) list = items
  }
  // A finished cluster is shown with the others of its form, or of its report. One whose glyphs were
  // named one by one goes with the form most of them have.
  const groupOf = c => c.form ?? c.issue ?? c.majority ?? 'reported'
  const ISSUE_GROUPS = ['mixed', 'character', 'crop', 'reported']
  // The order of the panels: the most used form first. A form no glyph has any more (each was named
  // otherwise one by one) follows the used ones, so a group's clusters stay together and the keys move
  // through the grid as it is drawn; the reported ones come last.
  function ranking(loaded) {
    const keys = new Set([...(loaded.usage ?? []).map(u => u.char),
      ...loaded.items.filter(grouped).map(groupOf).filter(key => !ISSUE_GROUPS.includes(key)), ...ISSUE_GROUPS])
    return new Map([...keys].map((key, i) => [key, i]))
  }
  /** A family as the grid shows it: clusters without a clear form first, in their own order; then the
   *  others by form. */
  function arranged(loaded) {
    const rank = ranking(loaded)
    loaded.items = [...loaded.items.filter(c => !grouped(c)), ...loaded.items.filter(grouped).sort((a, b) => rank.get(groupOf(a)) - rank.get(groupOf(b)))]
    return loaded
  }
  // The grid's sections: the open clusters, then a group a form. Each cluster keeps its index in `items`.
  // The glyphs of a grouped cluster named with another form are shown in that form's panel, under the
  // cluster's label.
  const sections = $derived.by(() => {
    const open = [], groups = new Map()
    const groupFor = key => groups.get(key) ?? groups.set(key, { key, items: [], strays: [], glyphs: 0 }).get(key)
    ;(current?.items ?? []).forEach((c, i) => {
      if (!grouped(c)) { open.push({ c, i }); return }
      const strays = c.issue ? [] : c.strays ?? [], group = groupFor(groupOf(c))
      group.items.push({ c, i }); group.glyphs += c.count - strays.reduce((n, s) => n + s.count, 0)
      for (const stray of strays) { const other = groupFor(stray.form); other.strays.push({ c, i, stray }); other.glyphs += stray.count }
    })
    const rank = current ? ranking(current) : new Map()
    return { open, groups: [...groups.values()].sort((a, b) => (rank.get(a.key) ?? rank.size) - (rank.get(b.key) ?? rank.size)) }
  })
  // How many of the family's glyphs each form names, against the whole family.
  const usage = $derived((current?.usage ?? []).map(u => ({ ...u, share: current.count ? u.count / current.count : 0 })))
  const percent = share => share >= 0.01 || !share ? number(Math.round(100 * share)) : '<' + number(1)
  async function pick(codePoint, keep = false) {
    error = ''
    code = codePoint
    const address = localize('/forms/' + slug(codePoint))
    if (page.url.pathname !== address) rewriteAddress(address)
    rememberLastBrowse(address, p => delocalize(p).path)
    const keepId = keep ? current?.items[active]?.id : null
    if (!keep) loadingFamily = codePoint
    let loaded
    try { loaded = await loadFamily(codePoint, arrange) } finally { if (loadingFamily === codePoint) loadingFamily = '' }
    // A family picked while this one loaded replaces it.
    if (code !== codePoint) return
    current = arranged(loaded)
    onshow(current)
    if (keepId) active = Math.max(0, current.items.findIndex(c => c.id === keepId))
    if (!keep) { picked = new Set(); pickAnchor = null; reviewing = false; composing = false; active = Math.max(0, current.items.findIndex(isOpen)); close() }
  }
  async function show(index) {
    active = index; open = current.items[index].id; chosen = new Set(); anchor = null
    // An opened cluster is the only target; clusters picked on the grid are let go.
    picked = new Set(); pickAnchor = null
    await members(0)
  }
  // An opened cluster's first glyphs, with its tiles shown as placeholders until they come. Only the
  // latest request is shown: another cluster or order asked for meanwhile replaces it.
  let membersRequest = 0
  async function members(offset) {
    const request = ++membersRequest
    glyphs = []; total = 0; loadingMembers = true
    try {
      const page = await loadMembers(open, offset, 240, order)
      if (request === membersRequest) { glyphs = page.items; total = page.total }
    } finally { if (request === membersRequest) loadingMembers = false }
  }
  async function reorder(value) { order = value; chosen = new Set(); anchor = null; await members(0) }
  async function more() {
    const request = membersRequest, page = await loadMembers(open, glyphs.length, 240, order)
    if (request === membersRequest) glyphs = [...glyphs, ...page.items]
  }
  // A glyph opens in the crop inspector, stepping through the glyphs on show. A save there may move a
  // glyph to another form or character, so the open cluster is read again once the inspector closes.
  const inspector = useInspector()
  let edited = $state(false)
  function openCrop(id, event) {
    if (event && (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey)) return
    event?.preventDefault(); clearContext()
    const shown = splitK ? groups.flatMap(group => group.items) : glyphs
    inspector.inspect(id, shown, () => { edited = true })
  }
  $effect(() => {
    if (page.state.inspect || !edited) return
    untrack(async () => {
      edited = false
      if (!open) return
      const wasOpen = open, k = splitK, request = ++membersRequest
      const [read, split] = await Promise.all([loadMembers(wasOpen, 0, Math.min(500, Math.max(240, glyphs.length)), order),
        k ? loadSplit(wasOpen, k) : null])
      // Only the answer for the cluster and split still on show replaces them; a selected glyph stays
      // selected while either list still holds it.
      if (request !== membersRequest || open !== wasOpen || splitK !== k) return
      glyphs = read.items; total = read.total; anchor = null
      if (split) groups = split.groups
      const shown = new Set([...read.items.map(glyph => glyph.id), ...(split?.groups.flatMap(group => group.ids) ?? [])])
      chosen = new Set([...chosen].filter(id => shown.has(id)))
    })
  })
  function close() { clearContext(); membersRequest++; open = null; glyphs = []; loadingMembers = false; chosen = new Set(); anchor = null; splitK = 0; groups = []; styleChoice = null; styleDone = null }
  async function divide(k) {
    splitK = k; chosen = new Set(); anchor = null; groups = []; loadingSplit = Boolean(k)
    const cluster = open
    let result
    try { result = k ? (await loadSplit(cluster, k)).groups : [] } finally { if (splitK === k && open === cluster) loadingSplit = false }
    // Only the answer for the split still asked for is shown.
    if (splitK === k && open === cluster) groups = result
  }
  function selectGroup(group) {
    const next = new Set(chosen)
    const all = group.ids.every(id => next.has(id))
    for (const id of group.ids) all ? next.delete(id) : next.add(id)
    chosen = next
  }
  function toggleId(id) {
    const next = new Set(chosen)
    next.has(id) ? next.delete(id) : next.add(id)
    chosen = next
  }
  function toggle(index, event) {
    const next = new Set(chosen)
    if (event.shiftKey && anchor != null) {
      const [from, to] = [Math.min(anchor, index), Math.max(anchor, index)]
      for (let i = from; i <= to; i++) next.add(glyphs[i].id)
    } else if (next.has(glyphs[index].id)) next.delete(glyphs[index].id)
    else next.add(glyphs[index].id)
    anchor = index; chosen = next
  }
  async function apply(form, kind = null) {
    if (busy || history.busy || (!cluster && !chosen.size)) return
    busy = true; error = ''
    try {
      const units = [...chosen]
      const targets = units.length ? [] : pickedClusters.length ? pickedClusters.map(c => c.id) : [cluster.id]
      const result = { count: 0 }
      await step({ family: code, cluster: open ?? targets[0] }, async send => {
        // A decision covers at most 1,000 glyphs; a larger selection is sent in parts.
        for (let i = 0; i < units.length; i += 1000)
          result.count += (await send({ kind: kind ?? 'glyph', units: units.slice(i, i + 1000), ...(kind === 'inherit' ? {} : { form }) })).count
        // One decision per cluster, so each keeps its own record and can be withdrawn on its own.
        for (const id of targets) result.count += (await send({ kind: 'cluster', cluster: id, form })).count
      })
      picked = new Set(); pickAnchor = null
      notice = form ? t('forms.notice.assigned', { form, count: result.count })
        : kind === 'inherit' ? t('forms.notice.inherited', { count: result.count }) : t('forms.notice.cleared', { count: result.count })
      setTimeout(() => notice = '', 2200)
      const wasOpen = open, index = active, unfinished = isOpen(cluster ?? {})
      await pick(code, true)
      await refreshList()
      if (wasOpen) { const page = await loadMembers(wasOpen, 0, Math.min(500, Math.max(240, glyphs.length)), order); glyphs = page.items; chosen = new Set(); if (splitK) groups = (await loadSplit(wasOpen, splitK)).groups }
      // An open cluster just named moved down to its form, and the next open cluster took its place;
      // a finished one renamed stays selected in its new group.
      else if (!units.length && unfinished) active = nextOpen(Math.max(-1, index - targets.length))
    } catch (e) { error = e.message } finally { busy = false }
  }
  // A cluster marked mixed holds more than one form; one reported as a whole reports every glyph that
  // follows it. Picked clusters are marked together, one decision each.
  async function markClusters(issue) {
    if (busy || history.busy || !cluster) return
    busy = true; error = ''
    try {
      const targets = pickedClusters.length ? pickedClusters.map(c => c.id) : [cluster.id], index = active, unfinished = isOpen(cluster)
      const wrong = issue === 'character' && correction.trim() ? { character: correction.trim() } : {}
      let count = 0
      await step({ family: code, cluster: targets[0] }, async send => {
        for (const id of targets) count += (await send({ kind: 'cluster', cluster: id, issue, ...wrong })).count
      })
      picked = new Set(); pickAnchor = null; correcting = false; correction = ''
      notice = issue === 'mixed' ? t('forms.notice.mixed', { count: targets.length }) : t('forms.notice.reported', { count, issue: issueName(issue) })
      setTimeout(() => notice = '', 2200)
      const wasOpen = open
      await pick(code, true)
      await refreshList()
      // An opened cluster stays on show with its marks; from the grid, the next open cluster takes the place
      // of an open one, and a finished one stays selected in its new group.
      if (wasOpen) { const page = await loadMembers(wasOpen, 0, Math.min(500, Math.max(240, glyphs.length)), order); glyphs = page.items; chosen = new Set(); if (splitK) groups = (await loadSplit(wasOpen, splitK)).groups }
      else if (unfinished) active = nextOpen(Math.max(-1, index - targets.length))
    } catch (e) { error = e.message } finally { busy = false }
  }
  const issueName = issue => issue === 'crop' ? t('forms.reportIssue.crop') : t('forms.reportIssue.character')
  // A bad crop or a glyph of another character is not a form: it is reported, and leaves the family.
  async function flag(issue) {
    if (busy || history.busy || !chosen.size) return
    busy = true; error = ''
    try {
      const units = [...chosen], result = { count: 0 }
      await step({ family: code, cluster: open }, async send => {
        for (let i = 0; i < units.length; i += 1000)
          result.count += (await send({ kind: 'glyph', units: units.slice(i, i + 1000), issue,
            ...(issue === 'character' && correction.trim() ? { character: correction.trim() } : {}) })).count
      })
      notice = t('forms.notice.reported', { count: result.count, issue: issueName(issue) })
      setTimeout(() => notice = '', 2200)
      correcting = false; correction = ''
      await pick(code, true)
      await refreshList()
      const page = await loadMembers(open, 0, Math.min(500, Math.max(240, glyphs.length)), order); glyphs = page.items; chosen = new Set()
      if (splitK) groups = (await loadSplit(open, splitK)).groups
    } catch (e) { error = e.message } finally { busy = false }
  }
  // A cluster where more than half of the glyphs not reported already have one form is named with it.
  // From an opened cluster the next open one opens, so a run of clusters is confirmed one key each.
  const acceptable = c => Boolean(c?.majority && !c.form && !c.issue && 2 * c.majority_count > c.count - c.rejected
    && (!picked.size || (picked.size === 1 && picked.has(c.id))))
  async function accept() {
    const target = cluster
    if (busy || chosen.size || !acceptable(target)) return
    const wasOpen = open
    if (wasOpen) close()
    await apply(target.majority)
    try { if (wasOpen && !error && isOpen(current.items[active] ?? {})) await show(active) } catch (e) { error = e.message }
  }
  // The next cluster with glyphs still to name, after `from` and then from the top: one can sit in a
  // form's panel below the open ones.
  function nextOpen(from) {
    const after = current.items.findIndex((c, i) => i > from && isOpen(c))
    const first = after >= 0 ? after : current.items.findIndex(isOpen)
    return first >= 0 ? first : Math.min(from + 1, current.items.length - 1)
  }
  async function reviewed({ reported, issue, mixed, form, count }) {
    notice = [mixed ? t('forms.notice.mixed', { count: 1 }) : '',
      reported ? t('forms.notice.reported', { count: reported, issue: issueName(issue) }) : '',
      form ? t('forms.notice.assigned', { form, count }) : ''].filter(Boolean).join(' · ')
    if (notice) setTimeout(() => notice = '', 2200)
    await pick(code, true)
    await refreshList()
  }
  // Taking a step back, or making it again, returns to where it was made: its family, and its cluster
  // in the grid, the opened cluster or the review.
  let reviewRound = $state(0)
  async function takeBack(again) {
    if (busy || history.busy) return
    busy = true; error = ''
    try {
      const entry = again ? await redo() : await undo()
      if (!entry) return
      notice = t(again ? 'forms.notice.redone' : 'forms.notice.undone')
      setTimeout(() => notice = '', 2200)
      if (entry.family !== code) await pick(entry.family)
      else await pick(code, true)
      await refreshList()
      const at = current.items.findIndex(c => c.id === entry.cluster)
      if (open) { const page = await loadMembers(open, 0, Math.min(500, Math.max(240, glyphs.length)), order); glyphs = page.items; chosen = new Set(); if (splitK) groups = (await loadSplit(open, splitK)).groups }
      else if (at >= 0) { active = at; if (reviewing) reviewRound++; else scrollActive() }
    } catch (e) { error = e.message } finally { busy = false }
  }
  // Ctrl+Z and Ctrl+Y take back the page's own changes; a key a field or the IDS editor took is theirs.
  function historyKeys(event) {
    if (!(event.ctrlKey || event.metaKey) || event.altKey || event.defaultPrevented || event.target.closest?.('input, textarea, .ids-composer')) return false
    const key = event.key.toLowerCase()
    if (key === 'z' || key === 'y') { event.preventDefault(); takeBack(key === 'y' || event.shiftKey); return true }
    return false
  }
  const clusterIssue = issue => issue === 'mixed' ? t('forms.mixed') : issue === 'crop' ? t('forms.cluster.crop') : t('forms.cluster.character', { char: graphemeLabel(current.char) })
  function leaveReview(index) { reviewing = false; active = Math.min(index, current.items.length - 1); scrollActive() }
  function keydown(event) {
    // The inspector's keys are its own while it is open over the page.
    if (page.state.inspect || historyKeys(event) || reviewing) return
    if (!current || event.target.closest?.('input, textarea, .ids-composer') || event.metaKey || event.ctrlKey || event.altKey) return
    const keys = '1234567890'
    if (keys.includes(event.key) && palette[keys.indexOf(event.key)]) { event.preventDefault(); apply(palette[keys.indexOf(event.key)].char) }
    else if (!open && (event.key === 'j' || event.key === 'ArrowDown')) { event.preventDefault(); active = Math.min(active + 1, current.items.length - 1); scrollActive() }
    else if (!open && (event.key === 'k' || event.key === 'ArrowUp')) { event.preventDefault(); active = Math.max(active - 1, 0); scrollActive() }
    else if (event.key === 'Enter' && !open) { event.preventDefault(); show(active) }
    else if (!open && (event.key === 'r' || event.key === 'R')) { event.preventDefault(); reviewing = true }
    else if (!open && (event.key === 'x' || event.key === 'X')) { event.preventDefault(); togglePick() }
    else if (!chosen.size && (event.key === 'v' || event.key === 'V')) { event.preventDefault(); accept() }
    else if (!chosen.size && (event.key === 'm' || event.key === 'M')) { event.preventDefault(); markClusters('mixed') }
    else if (event.key === 'Escape' && !open && picked.size) { event.preventDefault(); picked = new Set() }
    else if (event.key === 'Escape' && open) { event.preventDefault(); close() }
    // Clearing gives selected glyphs back to their cluster, or a cluster its unnamed state.
    else if (event.key === 'Backspace' && chosen.size) { event.preventDefault(); apply(null, 'inherit') }
    else if (event.key === 'Backspace' && (cluster?.form || cluster?.issue)) { event.preventDefault(); apply(null) }
  }
  function choose(index, event) {
    const id = current.items[index].id
    const from0 = pickAnchor == null ? -1 : current.items.findIndex(c => c.id === pickAnchor)
    if (event.shiftKey && from0 >= 0) {
      const next = new Set(picked)
      const [from, to] = [Math.min(from0, index), Math.max(from0, index)]
      for (let i = from; i <= to; i++) next.add(current.items[i].id)
      picked = next
    } else if (event.ctrlKey || event.metaKey) {
      const next = new Set(picked.size ? picked : [current.items[active].id])
      next.has(id) ? next.delete(id) : next.add(id)
      picked = next; pickAnchor = id
    } else { picked = new Set(); pickAnchor = id }
    active = index
  }
  function togglePick() {
    const id = current.items[active].id, next = new Set(picked)
    next.has(id) ? next.delete(id) : next.add(id)
    picked = next; pickAnchor = id
  }
  async function rearrange(value) { arrange = value; const id = cluster?.id; await pick(code, true); active = Math.max(0, current.items.findIndex(c => c.id === id)) }
  onDestroy(() => { clearContext(); clearTimeout(findTimer); findAbort?.abort() })
  function scrollActive() { requestAnimationFrame(() => document.querySelector('.form-cluster.active')?.scrollIntoView({ block: 'nearest' })) }
  onMount(async () => {
    // The family on show first; the list of thousands of families after it, or before it when the
    // address names none.
    try {
      if (!initialFamily) await refreshList()
      // A list that fails says so unless the family failed too.
      await pick(initialFamily || list[0]?.code_point)
        .finally(() => initialFamily && refreshList({ priority: 'low' }).catch(e => { error ||= e.message }))
    } catch (e) { error = e.message }
  })
</script>

<svelte:window onkeydown={keydown} />

<!-- A glyph of the open cluster: a click selects it for the form buttons, ↗ opens it in the inspector. -->
{#snippet member(glyph, select, dated)}
  <div class="member-cell">
    <button class="member" class:selected={chosen.has(glyph.id)} class:own={glyph.basis === 'form_glyph'}
            aria-pressed={chosen.has(glyph.id)} onclick={select} use:showsContext={{ id: glyph.id }}>
      {#if glyph.image}<Glyph item={glyph} alt="" />{/if}
      {#if glyph.reported}<span class="member-flag" title={t('forms.reported', { reason: glyph.reported })}>{glyph.character ?? '⚠'}</span>
      {:else if glyph.basis === 'form_glyph'}<span class="member-form">{glyph.form ?? '×'}</span>{/if}
      {#if CROP_STYLES.includes(glyph.crop_style)}<span class="member-style" class:own-style={glyph.crop_style_basis === 'unit'}>{t(`style.kind.${glyph.crop_style}`)}</span>{/if}
      {#if dated && tileDate(glyph)}<span class="member-year">{tileDate(glyph)}</span>{/if}
    </button>
    <a class="member-open" href={cropAddress(glyph.id)} aria-label={t('forms.member.open', { id: glyph.id })} title={t('forms.member.open', { id: glyph.id })} onclick={event => openCrop(glyph.id, event)}>↗</a>
  </div>
{/snippet}

<!-- Where a form of the family comes from: its 字母, else its 字源. -->
{#snippet source(char)}{#if byForm.get(char)?.jibo}<ScriptText text={byForm.get(char).jibo} />{:else}<OriginText origin={byForm.get(char)?.origin} />{/if}{/snippet}

<!-- A cluster on the grid. A finished one sits in its form's panel without a frame of its own; the
     panel header names its form or report. -->
{#snippet clusterCard(c, i, compact = false)}
  <li class="form-cluster" class:active={i === active} class:picked={picked.has(c.id)} class:assigned={c.form || c.issue}>
    <button class="cluster-select" onclick={event => choose(i, event)} ondblclick={() => show(i)} aria-pressed={i === active || picked.has(c.id)}>
      <span class="cluster-head">
        <strong lang="ja">{c.label}</strong><span>{number(c.count)}</span>
        {#if compact}{#if unnamed(c)}<span class="cluster-open">{t('forms.unnamed', { count: number(unnamed(c)) })}</span>{/if}
        {:else if c.assigned}<span class="cluster-open">{around('forms.haveForm', 'glyph', { count: c.assigned })[0]}<span class="inline-glyph"><FormText text={c.majority} inline /></span>{around('forms.haveForm', 'glyph', { count: c.assigned })[1]}</span>
        {:else}<span class="cluster-open">{t('corpus.unassigned')}</span>{/if}
      </span>
      <span class="cluster-samples">{#each c.representatives as r (r.id)}{#if r.image}<Glyph item={r} alt="" class="glyph-image cluster-crop" {@attach fromAction(showsContext, () => ({ id: r.id, pin: false }))} />{/if}{/each}</span>
    </button>
    {#if c.unusual.length}
      <div class="cluster-outliers">
        <small>{t('forms.leastTypical')}</small>
        <span class="cluster-samples">{#each c.unusual as g (g.id)}{#if g.image}<Glyph item={g} alt="" class="glyph-image cluster-crop" {@attach fromAction(showsContext, () => ({ id: g.id, pin: false }))} />{/if}{/each}</span>
      </div>
    {/if}
    <span class="cluster-foot">
      {#if c.exceptions}<small>{t('forms.setIndividually', { count: c.exceptions })}</small>{/if}
      <button class="quiet-link" onclick={() => show(i)}>{t('forms.open', { count: c.count })}</button>
    </span>
  </li>
{/snippet}

<!-- A cluster's glyphs named with this panel's form, while the cluster itself sits in its own form's panel. -->
{#snippet strayCard(c, i, stray)}
  <li class="form-cluster stray">
    <button class="cluster-select" onclick={event => choose(i, event)} ondblclick={() => show(i)}>
      <span class="cluster-head">
        <strong lang="ja">{c.label}</strong><span>{number(stray.count)}</span>
        <span class="cluster-open"><span class="inline-glyph"><FormText text={groupOf(c)} inline /></span></span>
      </span>
      <span class="cluster-samples">{#each stray.glyphs as g (g.id)}{#if g.image}<Glyph item={g} alt="" class="glyph-image cluster-crop" {@attach fromAction(showsContext, () => ({ id: g.id, pin: false }))} />{/if}{/each}</span>
    </button>
    <span class="cluster-foot"><button class="quiet-link" onclick={() => show(i)}>{t('forms.open', { count: c.count })}</button></span>
  </li>
{/snippet}

<section class="forms">
  <div class="page-status">
    <h1 class="visually-hidden">{t('forms.heading')}</h1>
    <ViewSwitch active="forms" label={t('nav.forms')} items={[{ id: 'forms', path: '/forms', label: t('nav.forms') }, { id: 'graphemes', path: '/graphemes', label: t('graphemes.title') }]} />
    <SiteLinks />
    {#if list.length}<div class="collection-meta"><span class="live-dot"></span><span>{t('explore.meta.glyphs', { count: list.reduce((n, f) => n + f.count, 0) })}</span><span class="meta-divider">/</span><span>{t('forms.clusters.count', { count: list.reduce((n, f) => n + f.clusters, 0) })}</span><span class="meta-divider">·</span><a class="quiet-link" href={localize('/hierarchy')}>{t('hierarchy.title')} →</a></div>{/if}
  </div>
  {#if error}<p class="error-message">{error}</p>{/if}
  <div class="forms-layout">
    <aside class="family-list" aria-label={t('forms.families.label')}>
      <input type="search" placeholder={t('forms.findFamily.placeholder')} bind:value={filter} oninput={refilter} aria-label={t('forms.findFamily.aria')} aria-busy={finding}
             oncompositionstart={() => { composingFind = true; find('') }} oncompositionend={() => { composingFind = false; refilter() }}
             onkeydown={event => { if (event.key === 'Enter' && !event.isComposing && event.keyCode !== 229 && !finding && filter.trim() && shown[0]) { event.preventDefault(); pick(shown[0].code_point) } }} />
      {#if filter.trim() && !shown.length}<p class="family-status" role="status">{finding || found?.query !== filter ? t('search.searching') : findFailed ? t('search.failed') : formless ? t('forms.findFamily.noForms', { chars: formless }) : t('search.noMatch')}</p>{/if}
      <div class="family-scroll" bind:this={familyList} bind:clientHeight={listHeight} onscroll={event => listTop = event.currentTarget.scrollTop}>
      <ol aria-busy={!list.length && !error} style:padding-top={`${rows.from * ROW}px`} style:padding-bottom={`${(shown.length - rows.to) * ROW}px`}>
        {#if !list.length && !error}{#each Array(12) as _, i (i)}<li class="family-skeleton" aria-hidden="true"><span class="shimmer"></span><span class="shimmer"></span></li>{/each}{/if}
        {#each rows.items as f, k (f.code_point)}
          <li aria-posinset={rows.from + k + 1} aria-setsize={shown.length}><button class:current={f.code_point === code} onclick={() => pick(f.code_point)}>
            <span class="family-char" class:pair={labelSize(f.char) === 2} class:trio={labelSize(f.char) === 3}><ScriptText {...labelParts(f.char)} /></span>
            <span class="family-meta"><span>{number(f.count)}</span><small>{t('forms.clusters.count', { count: f.clusters })}</small></span>
            <span class="family-progress" aria-label={t('forms.percentDone', { count: f.assigned + f.rejected ? Math.max(1, Math.round(100 * (f.assigned + f.rejected) / f.count)) : 0 })}><i style={`width:${100 * f.assigned / f.count}%`}></i><i class="rejected" style={`width:${100 * f.rejected / f.count}%`}></i></span>
          </button></li>
        {/each}
      </ol>
      </div>
    </aside>

    {#if loadingFamily || (!current && !error)}
      <div class="family-panel" aria-busy="true">
        <div class="family-title"><span class="shimmer title-skeleton" aria-hidden="true"></span><span class="shimmer line-skeleton" aria-hidden="true"></span></div>
        <div class="palette-skeleton" aria-hidden="true">{#each Array(6) as _, i (i)}<span class="shimmer"></span>{/each}</div>
        <ol class="cluster-grid" aria-hidden="true">
          {#each Array(6) as _, i (i)}<li class="form-cluster cluster-skeleton"><span class="shimmer line-skeleton"></span><span class="cluster-samples">{#each Array(12) as _, j (j)}<span class="shimmer"></span>{/each}</span></li>{/each}
        </ol>
      </div>
    {:else if current}
      <div class="family-panel">
        <div class="family-title">
          <h2><a class="family-link" href={localize(graphemeAddress(current.code_point, current.char))} aria-label={t('chips.showCharacter', { char: graphemeLabel(current.char) })}><ScriptText {...labelParts(current.char)} /></a></h2>
          <p><strong>{number(current.count)}</strong> {t('forms.glyphsLabel')} · {number(current.clusters)} {t('forms.clustersLabel')} · <strong>{number(current.assigned)}</strong> {t('forms.assignedLabel')}{#if current.rejected}{' · '}<strong>{number(current.rejected)}</strong> {t('forms.rejectedLabel')}{/if}</p>
          <span class="history-actions">
            <button disabled={busy || history.busy || !history.done.length} onclick={() => takeBack(false)} title={t('forms.undo.title')}>↶ {t('forms.undo')}</button>
            <button disabled={busy || history.busy || !history.undone.length} onclick={() => takeBack(true)} title={t('forms.redo.title')}>↷ {t('forms.redo')}</button>
          </span>
        </div>

        {#if usage.length}
          <ol class="form-usage" aria-label={t('forms.usage.label')}>
            {#each usage as u (u.char)}
              <li title={`${u.char} · ${t('forms.glyphs.count', { count: u.count })} · ${percent(u.share)}%`}>
                <span class="usage-form"><FormText text={u.char} /></span>
                <span class="usage-bar"><i style={`width:${100 * u.count / usage[0].count}%`}></i></span>
                <span class="usage-count">{number(u.count)}</span>
                <span class="usage-share">{percent(u.share)}%</span>
              </li>
            {/each}
          </ol>
        {/if}

        {#if reviewing}
          {#key reviewRound}<FormReview family={current} start={active} {isOpen} onsaved={reviewed} onexit={leaveReview} />{/key}
        {:else}

        <div class="form-palette" aria-label={t('forms.palette.label')}>
          <p class="palette-target">{#if target}{t('forms.appliesTo')} <strong>{target}</strong>{:else}{t('forms.chooseCluster')}{/if}</p>
          <div class="palette-forms">
            {#each palette as form, i (form.char)}
              {#if form.described}
                <button class="form-choice described" disabled={busy || !target} onclick={() => apply(form.char)} title={form.char}>
                  <span class="form-description"><FormText text={form.char} stacked /></span>
                  {#if i < 10}<kbd>{'1234567890'[i]}</kbd>{/if}
                </button>
              {:else}
                <button class="form-choice" disabled={busy || !target} onclick={() => apply(form.char)} title={form.name ?? form.code_point}>
                  <ReferenceGlyph char={form.char} code_point={form.code_point} size="lg" script={form.script} />
                  {#if form.jibo}<span class="form-source"><ScriptText text={form.jibo} /></span>{:else if form.origin}<span class="form-source" title={originTitle(form.origin)}><OriginText origin={form.origin} titled={false} /></span>{:else}<span class="form-source"></span>{/if}
                  <small>{form.code_point}</small>
                  {#if i < 10}<kbd>{'1234567890'[i]}</kbd>{/if}
                </button>
              {/if}
            {/each}
            <button class="form-choice form-compose" disabled={busy} aria-expanded={composing} onclick={() => composing = !composing}>{t('form.ids.compose')}</button>
            <div class="palette-other">
              {#if chosen.size}
                <button disabled={busy} onclick={() => apply(null)}>{t('forms.notThisForm')}</button>
                <button disabled={busy} onclick={() => flag('crop')}>{t('issue.crop.title')}</button>
                {#if correcting}
                  <form class="correct-char" onsubmit={event => { event.preventDefault(); flag('character') }}>
                    <input bind:value={correction} maxlength="640" placeholder={t('forms.actual.placeholder')} aria-label={t('forms.actual.aria')} />
                    <button disabled={busy}>{t('forms.report')}</button>
                  </form>
                {:else}<button disabled={busy} onclick={() => correcting = true}>{t('forms.wrongCharacter')}</button>{/if}
                <button disabled={busy} onclick={() => apply(null, 'inherit')}>{t('forms.followCluster')} <kbd>⌫</kbd></button>
              {:else}
                {#if acceptable(cluster)}<button class="accept-majority" disabled={busy} onclick={accept}>{t('forms.acceptMajority', { glyph: cluster.majority })} <kbd>V</kbd></button>{/if}
                <button disabled={busy || !cluster} onclick={() => markClusters('mixed')}>{t('forms.mixed')} <kbd>M</kbd></button>
                <button disabled={busy || !cluster} onclick={() => markClusters('crop')}>{t('forms.cluster.crop')}</button>
                {#if correcting}
                  <form class="correct-char" onsubmit={event => { event.preventDefault(); markClusters('character') }}>
                    <input bind:value={correction} maxlength="640" placeholder={t('forms.actual.placeholder')} aria-label={t('forms.actual.aria')} />
                    <button disabled={busy}>{t('forms.report')}</button>
                  </form>
                {:else}<button disabled={busy || !cluster} onclick={() => correcting = true}>{t('forms.cluster.character', { char: graphemeLabel(current.char) })}…</button>{/if}
                <button disabled={busy || !(cluster?.form || cluster?.issue)} onclick={() => apply(null)}>{t('forms.clearCluster')} <kbd>⌫</kbd></button>
              {/if}
            </div>
          </div>
          {#if open}
            <div class="palette-style" role="group" aria-label={t('style.label')}>
              <span class="palette-style-label" aria-hidden="true">{t('style.label')}</span>
              <StyleOptions styles={CROP_STYLES} pressed={styleChoice} disabled={busy || !styleTargets.length} onpress={value => styleChoice = styleChoice === value ? null : value} />
              {#if styleChoice}<button class="primary" disabled={busy || !styleTargets.length} onclick={applyStyle}>{t('bulk.applyStyle', { style: t(`style.kind.${styleChoice}`) })} ({number(styleTargets.length)})</button>{/if}
              {#if styleDone?.styled?.length}
                <span class="palette-style-done" role="status">{t('bulk.styled', { count: styleDone.styled.length, style: t(`style.kind.${styleDone.style}`) })}</span>
                <button type="button" class="palette-style-undo" disabled={busy} title={t('forms.undo.title')} onclick={undoStyle}><span aria-hidden="true">↶</span> {t('bulk.undo')}</button>
                <button type="button" class="quiet-link" onclick={() => styleDone = null} aria-label={t('bulk.dismiss')}>×</button>
              {/if}
            </div>
          {/if}
          {#if composing}
            <div class="palette-composer">
              {#key composerTarget}
                <IdsComposer disabled={busy || !target} start={!chosen.size && pickedClusters.length <= 1 ? (pickedClusters[0] ?? cluster)?.form ?? '' : ''} char={current.char} onuse={form => { composing = false; apply(form) }} />
              {/key}
            </div>
          {/if}
        </div>

        {#if open}
          <div class="cluster-members">
            <div class="members-heading">
              <button class="quiet-link" onclick={close}>{t('forms.allClusters')}</button>
              <h3>{cluster.label} <small>{t('forms.glyphs.count', { count: total || cluster.count })}</small></h3>
              <label class="split-control">{t('forms.splitInto')}
                <select value={splitK} onchange={event => divide(Number(event.currentTarget.value))}>
                  <option value={0}>—</option>{#each [2, 3, 4, 5, 6, 8] as k (k)}<option value={k}>{k}</option>{/each}
                </select>
              </label>
              {#if !splitK}<div class="filter-tabs" role="group" aria-label={t('forms.order.label')}>
                <button class:active={order === 'typical'} aria-pressed={order === 'typical'} onclick={() => reorder('typical')}>{t('forms.order.typical')}</button>
                <button class:active={order === 'unusual'} aria-pressed={order === 'unusual'} onclick={() => reorder('unusual')}>{t('forms.order.unusual')}</button>
              </div>{/if}
              {#if cluster.form}<span class="cluster-form"><FormText text={cluster.form} /> <small>{@render source(cluster.form)}</small></span>
              {:else if cluster.issue}<span class="cluster-issue" class:reported={cluster.issue !== 'mixed'}>{clusterIssue(cluster.issue)}</span>{/if}
              {#if chosen.size}<button class="quiet-link" onclick={() => chosen = new Set()}>{t('forms.clearSelection')}</button>{/if}
            </div>
            {#if splitK && loadingSplit}
              {#each Array(2) as _, g (g)}<section class="split-group" aria-hidden="true"><div class="member-grid">{#each Array(12) as _, i (i)}<span class="member shimmer"></span>{/each}</div></section>{/each}
            {:else if splitK}
              {#each groups as group, g (g)}
                <section class="split-group">
                  <header><strong>{t('forms.group', { number: g + 1 })}</strong><span>{t('forms.glyphs.count', { count: group.count })}</span>
                    <button class="quiet-link" onclick={() => selectGroup(group)}>{group.ids.every(id => chosen.has(id)) ? t('forms.selectAll.deselect', { count: group.count }) : t('forms.selectAll.select', { count: group.count })}</button></header>
                  <div class="member-grid">
                    {#each group.items as glyph (glyph.id)}
                      {@render member(glyph, () => toggleId(glyph.id), false)}
                    {/each}
                  </div>
                  {#if group.count > group.items.length}<p class="split-more">{t('forms.moreLikeThese', { count: group.count - group.items.length })}</p>{/if}
                </section>
              {/each}
            {:else}
            <div class="member-grid" aria-busy={loadingMembers}>
              {#if loadingMembers}{#each Array(Math.min(cluster.count, 36)) as _, i (i)}<span class="member shimmer" aria-hidden="true"></span>{/each}{/if}
              {#each glyphs as glyph, i (glyph.id)}
                {@render member(glyph, event => toggle(i, event), true)}
              {/each}
            </div>
            {#if !loadingMembers && glyphs.length < total}<div class="load-more"><button onclick={more}>{t('forms.showMore', { count: total - glyphs.length })}</button></div>{/if}
            {/if}
          </div>
        {:else}
          <div class="forms-toolbar">
            <p class="keyboard-hint forms-keys">{t('forms.keyboardHint')}</p>
            <button class="review-start" onclick={() => reviewing = true}>{t('forms.review.start')} <kbd>R</kbd></button>
            <div class="filter-tabs" role="group" aria-label={t('forms.clusterOrder.label')}>
              <button class:active={arrange === 'shape'} aria-pressed={arrange === 'shape'} onclick={() => rearrange('shape')}>{t('forms.arrange.shape')}</button>
              <button class:active={arrange === 'size'} aria-pressed={arrange === 'size'} onclick={() => rearrange('size')}>{t('forms.arrange.size')}</button>
            </div>
          </div>
          {#if sections.open.length}
            <ol class="cluster-grid">
              {#each sections.open as { c, i } (c.id)}{@render clusterCard(c, i)}{/each}
            </ol>
          {/if}
          {#each sections.groups as group (group.key)}
            <section class="form-group">
              <header>
                {#if ISSUE_GROUPS.includes(group.key)}<span class="cluster-issue" class:reported={group.key !== 'mixed'}>{group.key === 'reported' ? t('forms.group.reported') : clusterIssue(group.key)}</span>
                {:else}<span class="group-form"><FormText text={group.key} /></span><span class="group-source">{@render source(group.key)}</span>{/if}
                <span class="group-meta">{t('forms.clusters.count', { count: group.items.length })} · {t('forms.glyphs.count', { count: group.glyphs })}</span>
              </header>
              <ol class="cluster-grid compact">
                {#each group.items as { c, i } (c.id)}{@render clusterCard(c, i, true)}{/each}
                {#each group.strays as { c, i, stray } (c.id)}{@render strayCard(c, i, stray)}{/each}
              </ol>
            </section>
          {/each}
        {/if}
        {/if}
      </div>
    {/if}
  </div>
  {#if notice}<div class="save-toast" role="status">{notice}</div>{/if}
  <GlyphContext onopen={openCrop} />
</section>

<style>
  .forms{padding:24px 4.4vw 60px}
  .forms-layout{border-top:1px solid var(--line);padding-top:18px;display:grid;grid-template-columns:220px minmax(0,1fr);gap:32px;align-items:start}
  .family-list{position:sticky;top:16px;max-height:calc(100dvh - 32px);display:flex;flex-direction:column;gap:10px}
  .family-list input{width:100%;font-size:13px;padding:9px 11px}
  .family-status{margin:0;font-size:13px;color:var(--muted)}
  .family-scroll{overflow:auto;border-top:1px solid var(--line)}.family-list ol{list-style:none;margin:0;padding:0}
  .family-list li:not(.family-skeleton){height:50px}
  .family-list button{display:grid;grid-template-columns:40px 1fr;grid-template-rows:auto 3px;align-content:center;gap:4px 10px;width:100%;height:100%;border:0;border-bottom:1px solid var(--line);border-radius:0;background:transparent;padding:9px 6px;text-align:left}
  .family-list button.current{background:var(--accent-light)}
  .family-char{grid-row:1/3;font-size:24px;line-height:1.3;font-family:var(--char-font)}
  .family-char.pair{font-size:19px;line-height:1.65;white-space:nowrap}
  .family-char.trio{font-size:13px;line-height:2.4;white-space:nowrap}
  .family-meta{display:flex;justify-content:space-between;font-size:12px;font-variant-numeric:tabular-nums}
  .family-meta small{font-size:10px;color:var(--muted)}
  .family-progress{display:flex;background:light-dark(#ececef, #2e2e35);border-radius:2px;overflow:hidden}.family-progress i{display:block;height:100%;background:var(--accent)}.family-progress i.rejected{background:var(--wrong);opacity:.55}
  .family-title{display:flex;align-items:baseline;gap:18px;border-bottom:1px solid var(--line);padding-bottom:12px}
  .family-link{color:inherit;text-decoration:none}.family-link:hover{color:var(--accent)}
  .family-title h2{font-size:48px;font-weight:500;font-family:var(--char-font)}
  .family-title p{font-size:12px;color:var(--muted)}
  .history-actions{margin-left:auto;display:flex;gap:4px}.history-actions button{font-size:11px;padding:6px 10px}.family-title strong{color:var(--ink);font-weight:500}
  .form-palette{position:sticky;top:0;z-index:3;background:var(--overlay-page);padding:14px 0;border-bottom:1px solid var(--line)}
  .palette-target{font-size:12px;color:var(--muted);margin-bottom:10px}.palette-target strong{color:var(--ink);font-weight:500}
  .palette-forms{display:flex;flex-wrap:wrap;gap:6px;align-items:stretch}
  .form-choice{position:relative;display:flex;flex-direction:column;align-items:center;gap:2px;min-width:66px;padding:8px 8px 6px;background:var(--surface)}
  .form-choice:not(:disabled):hover{border-color:var(--accent);background:var(--accent-hover)}
  .form-source{font-size:12px;min-height:16px;font-family:var(--char-font)}
  .form-choice small{font-size:8px;color:var(--muted);font-family:"GenZui Sans",ui-monospace,monospace}
  .form-choice kbd{position:absolute;top:4px;right:5px;font-size:8px;color:var(--faint);font-family:"GenZui Sans",ui-monospace,monospace}
  .form-choice.described{justify-content:center;font-size:22px;line-height:1.2;padding:8px 12px;font-family:var(--char-font)}
  .form-choice.form-compose{justify-content:center;font-size:12px;color:var(--muted);border-style:dashed}
  .form-choice.form-compose[aria-expanded="true"]{color:var(--accent);border-color:var(--accent)}
  .palette-composer{margin-top:12px;max-width:560px;padding:12px;border:1px solid var(--line);border-radius:10px;background:var(--surface)}
  .palette-other{display:flex;flex-wrap:wrap;gap:6px;margin-left:auto;align-content:flex-start;max-width:260px}.palette-other button{font-size:11px;padding:8px 11px}
  .palette-other kbd{font-size:9px;color:var(--muted)}
  .palette-other .accept-majority{color:var(--accent);border-color:light-dark(#cfc9f7, #756ab9);background:var(--accent-light)}
  .forms-toolbar{display:flex;align-items:center;justify-content:space-between;gap:16px;flex-wrap:wrap;margin:10px 0 12px}.forms-keys{margin:0}
  .review-start{margin-left:auto;font-size:12px;padding:8px 13px;background:var(--action-surface);color:var(--on-color);border-color:var(--action-surface)}.review-start kbd{font-size:9px;opacity:.7}
  .form-cluster.picked{border-color:var(--accent);background:light-dark(#f3f1ff, rgb(156 146 255 / 10%))}
  .form-usage{list-style:none;margin:0;padding:12px 0;border-bottom:1px solid var(--line);display:grid;grid-template-columns:repeat(auto-fill,minmax(240px,1fr));gap:4px 28px}
  .form-usage li{display:grid;grid-template-columns:30px minmax(0,1fr) auto 3.2em;align-items:center;gap:10px;font-size:12px;font-variant-numeric:tabular-nums}
  .usage-form{font-size:20px;line-height:1.2;text-align:center;font-family:var(--char-font)}
  .usage-bar{height:8px;background:light-dark(#ececef, #2e2e35);border-radius:2px;overflow:hidden}.usage-bar i{display:block;height:100%;background:var(--accent);border-radius:0 4px 4px 0}
  .usage-count{color:var(--ink)}.usage-share{color:var(--muted);text-align:right}
  .form-group{margin-top:22px}
  .form-group header{display:flex;align-items:center;gap:10px;margin-bottom:8px}
  .group-form{font-size:26px;line-height:1.2;color:var(--accent);font-family:var(--char-font)}
  .group-source{font-size:13px;color:var(--muted)}.group-meta{font-size:11px;color:var(--muted);margin-left:auto}
  .form-group .cluster-issue{margin-left:0}
  .cluster-grid.compact{grid-template-columns:repeat(auto-fill,minmax(min(330px,100%),1fr));gap:0;border:1px solid var(--line);border-radius:9px;background:var(--surface);overflow:hidden}
  .compact .form-cluster,.compact .form-cluster.assigned{border:0;border-radius:0;background:transparent}
  .compact .form-cluster.active{box-shadow:inset 0 0 0 2px var(--accent)}
  .compact .form-cluster.picked{background:light-dark(#f3f1ff, rgb(156 146 255 / 10%))}
  .compact .cluster-head{font-size:11px;color:var(--muted)}
  .compact .cluster-samples{grid-template-columns:repeat(auto-fill,minmax(38px,1fr));gap:3px}
  .cluster-grid{list-style:none;margin:0;padding:0;display:grid;align-items:start;grid-template-columns:repeat(auto-fill,minmax(360px,1fr));gap:12px}
  .form-cluster{border:1.5px solid var(--line);border-radius:9px;background:var(--surface);overflow:hidden}
  .form-cluster.active{border-color:var(--accent);box-shadow:0 0 0 3px var(--accent-wash)}
  .form-cluster.assigned{background:light-dark(#fbfbfe, #202027)}
  .compact .form-cluster.stray{background:light-dark(#f4f4f8, #1b1b21)}
  .cluster-select{display:block;width:100%;border:0;border-radius:0;background:transparent;padding:12px 12px 8px;text-align:left}
  .cluster-head{display:flex;align-items:center;gap:10px;font-size:12px;margin-bottom:8px}
  .cluster-head>span:nth-child(2){color:var(--muted);font-variant-numeric:tabular-nums}
  .cluster-form{margin-left:auto;display:flex;align-items:center;gap:6px;font-size:12px;color:var(--accent);background:var(--accent-light);border-radius:14px;padding:2px 10px}
  .cluster-form .inline-glyph{font-size:18px}
  .cluster-open{margin-left:auto;font-size:10px;color:var(--muted)}
  .cluster-issue{margin-left:auto;font-size:11px;color:var(--uncertain);background:var(--uncertain-light);border-radius:14px;padding:3px 10px}
  .cluster-issue.reported{color:var(--wrong);background:var(--wrong-light)}
  .cluster-samples{display:grid;grid-template-columns:repeat(6,minmax(0,1fr));gap:4px}
  .cluster-samples :global(.cluster-crop){aspect-ratio:1;height:auto}
  .cluster-outliers{padding:2px 12px 10px}.cluster-outliers small{display:block;font-size:10px;color:var(--muted);margin-bottom:6px}
  .cluster-foot{display:flex;align-items:center;justify-content:space-between;padding:0 12px 10px;font-size:10px;color:var(--muted)}
  .cluster-foot .quiet-link{margin-left:auto;font-size:11px}
  .cluster-members{margin-top:16px}
  .members-heading{display:flex;align-items:center;gap:18px;margin-bottom:12px}
  .members-heading h3{font-size:16px;font-weight:500}.members-heading small{font-size:11px;color:var(--muted);font-weight:400;margin-left:6px}
  .member-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(84px,1fr));gap:4px}
  .family-skeleton{display:grid;grid-template-columns:40px 1fr;gap:10px;padding:12px 6px;border-bottom:1px solid var(--line)}.family-skeleton span{height:22px;border-radius:4px}
  .title-skeleton{width:52px;height:56px;border-radius:6px}.line-skeleton{display:block;width:220px;height:12px;border-radius:4px}
  .palette-skeleton{display:flex;gap:6px;padding:14px 0;border-bottom:1px solid var(--line)}.palette-skeleton span{width:66px;height:82px;border-radius:7px}
  .cluster-skeleton{padding:12px 12px 16px}.cluster-skeleton .line-skeleton{width:120px;margin-bottom:10px}.cluster-skeleton .cluster-samples span{aspect-ratio:1;border-radius:3px}
  span.member{display:block}
  .member-cell{position:relative}.member-cell>.member{width:100%}
  .member-open{position:absolute;right:3px;bottom:3px;display:grid;place-items:center;width:22px;height:22px;border-radius:5px;font-size:12px;line-height:1;color:var(--muted);text-decoration:none;background:var(--surface);opacity:0;transition:opacity .12s}
  .member-cell:hover .member-open,.member-open:focus-visible,.member-cell:has(.selected) .member-open{opacity:1}
  .member-open:hover{color:var(--ink);background:var(--accent-light)}
  @media(hover:none){.member-open{opacity:1}}
  .member{position:relative;aspect-ratio:1;padding:6px;border:1.5px solid transparent;border-radius:5px;background:var(--surface-sunken)}
  .member.selected{border-color:var(--accent);background:light-dark(#e7e3ff, rgb(156 146 255 / 20%))}
  .member.own{border-style:dashed;border-color:light-dark(#b3acd9, #8c80bb)}
  .split-control{display:flex;align-items:center;gap:6px;font-size:11px;color:var(--muted)}.split-control select{font-size:12px;padding:4px 6px;border:1px solid var(--line);border-radius:5px;background:var(--surface)}
  .split-group{margin-bottom:22px}.split-group header{display:flex;align-items:baseline;gap:12px;font-size:13px;margin-bottom:8px}.split-group header span{color:var(--muted);font-size:11px}.split-more{font-size:11px;color:var(--muted);margin-top:6px}
  .member-flag{position:absolute;top:3px;right:5px;font-size:12px;color:var(--wrong)}
  .correct-char{display:flex;gap:4px}.correct-char input{width:64px;padding:6px 8px;font-size:14px}.correct-char button{font-size:11px;padding:6px 9px}
  .member-year{position:absolute;bottom:3px;left:5px;font-size:9px;line-height:1;color:var(--muted);font-variant-numeric:tabular-nums;pointer-events:none}
  .member-style{position:absolute;top:3px;left:5px;font-size:9px;line-height:1.2;padding:1px 4px;border-radius:3px;background:var(--surface);color:var(--muted);border:1px solid var(--line);pointer-events:none}
  .member-style.own-style{color:var(--accent);border-color:var(--accent-soft,var(--accent))}
  .palette-style{display:flex;flex-wrap:wrap;align-items:center;gap:8px 10px;margin-top:10px;padding-top:10px;border-top:1px solid var(--line);font-size:12px}
  .palette-style-label{font-size:12px;color:var(--muted)}
  .palette-style button:not(.style-option):not(.quiet-link){padding:6px 12px;font-size:12px;white-space:nowrap}
  .palette-style-done{font-size:12px;color:var(--muted)}
  .palette-style-undo{display:inline-flex;align-items:center;gap:4px;min-height:28px;padding:4px 10px;border:1px solid var(--line-strong);border-radius:6px;background:var(--surface-sunken);color:var(--ink);font-size:12px;font-weight:500;white-space:nowrap}
  .palette-style-undo:hover:not(:disabled){border-color:var(--accent-solid);color:var(--accent)}
  .member-form{position:absolute;top:3px;right:5px;font-size:14px;color:var(--accent);font-family:var(--char-font)}
  @media(max-width:900px){.forms-layout{grid-template-columns:1fr}.family-list{position:static;max-height:260px}.cluster-grid{grid-template-columns:1fr}}
  @media(max-width:700px){.forms{padding:16px 16px 40px}.form-choice{min-width:54px}.palette-other{flex-direction:row;margin-left:0;width:100%}}
</style>
