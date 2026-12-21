<script>
  import { damageCause } from '../lib/sourceDamage.js'
  import { damageLabel } from '../components/SourceDamage.svelte'
  import CropRoles from '../components/CropRoles.svelte'
  import { cropRole, inRoles, roleCounts, roleGroups } from '../lib/cropRoles.js'
  import { onMount, tick, untrack } from 'svelte'
  import FormText from '../components/FormText.svelte'
  import Glyph from '../components/Glyph.svelte'
  import IdsPick from '../components/IdsPick.svelte'
  import ReferenceGlyph from '../components/ReferenceGlyph.svelte'
  import SourceCredit from '../components/SourceCredit.svelte'
  import CopyValue from '../components/CopyValue.svelte'
  import { isDescription } from '../lib/ids.js'
  import { sameBox } from '../lib/cropBox.js'
  import { pendingCropWindow } from '../lib/cropPaint.js'
  import { viewerLinks } from '../lib/iiifViewers.js'
  import { pageRecord, drawBox, updateManualBox, savePageOrder } from '../lib/pages.js'
  import { character as fetchCharacter, cropPixels, mergeCrops, request, undoMerge } from '../lib/client.js'
  import { forgetCrop } from '../lib/cropCache.js'
  import { MERGE_MAX_CROPS, buildMergePayload, evaluateMergeSelection } from '../lib/cropMerge.js'
  import {
    buildBatchRequest,
    computeListScrollTop,
    editHasChanges,
    handlePositions,
    isUnitHighlighted,
    movePageBox,
    resizePageBox,
  } from '../lib/pageBatchEdit.js'
  import { mixedPageOrder, insertUnitsInReadingOrder, moveUnitOrder, orderChanged, sortUnitsByReadingOrder } from '../lib/readingOrder.js'
  import { resolvePageWritingMode } from '../lib/writingMode.js'
  import { t, localize } from '../lib/i18n.svelte.js'
  // A page with every box drawn over its photo: on the site, the published page and its crops, the
  // photo from the holder's IIIF image service or, for a page no service serves, the site's own
  // copy; on the local review service, every page of the
  // dataset, where with Draw on a drag on the photo records a new box in page pixels that then asks
  // for its character. `focus` is a crop the page opens on, marked and centred. `initial` is the page
  // as the server rendered it, shown at once.
  let { pageId = '', focus = '', initial = null, inspect } = $props()
  const first = untrack(() => initial?.id === pageId ? initial : null)
  let data = $state(first), error = $state(''), notice = $state('')
  // Hold sidebar crop thumbnails back until the main page photo finishes (or times out), so dozens of
  // tiny thumbnails do not starve the primary page photo over HTTP/2.
  let thumbsReady = $state(Boolean(first && !first.image_url))
  let pageImg = $state(null)
  let stage = $state(null), asideEl = $state(null), listEl = $state(null), scale = $state(1), tx = $state(0), ty = $state(0), fitted = 1
  let drawing = $state(false), draft = $state(null), busy = $state(false), open = $state(null)
  let editing = $state(false), adding = $state(false), selectedIds = $state([]), edits = $state({}), newBoxes = $state([]), saveProgress = $state(null)
  let mergeDialogOpen = $state(false), mergeError = $state(''), lastMerge = $state(null)
  let orderIds = $state(null), orderReset = $state(false), showFrames = $state(true), showNumbers = $state(false), showHelp = $state(false)
  let entryPopupId = $state(null), popupInput = $state(null)
  let dragIndex = $state(-1), dropIndex = $state(-1)
  let drag = null, closed = false, generation = 0
  const MIN_BOX = 3

  const isManualCrop = unit => Boolean(unit && (unit.isNew || String(unit.id).startsWith('mc:')))
  const effectiveBox = unit => (unit ? (unit.isNew ? unit.box : (edits[unit.id]?.box ?? unit.box)) : null)
  const editedBoxFor = unit => {
    const edited = unit ? edits[unit.id]?.box : null
    return edited && !sameBox(edited, unit.box) ? edited : null
  }
  const hasValidBox = box => Boolean(box && box.w > 0 && box.h > 0)
  const sidebarCropBox = unit => {
    const edited = editedBoxFor(unit)
    if (edited) return edited
    if (unit && !unit.image) {
      const box = effectiveBox(unit)
      return hasValidBox(box) ? box : null
    }
    return null
  }
  const sidebarGlyphItem = unit => {
    if (!unit) return unit
    const cropBox = sidebarCropBox(unit)
    if (!unit.box_pending && !cropBox) return unit
    if (unit.page_image) return unit
    if (!data?.image_url || !(data?.width > 0) || !(data?.height > 0)) return unit
    const [sx, sy] = Array.isArray(unit.source_scale) && unit.source_scale[0] > 0 && unit.source_scale[1] > 0 ? unit.source_scale : [1, 1]
    return { ...unit, page_image: data.image_url, page_box: { x: 0, y: 0, w: Math.round(data.width * sx), h: Math.round(data.height * sy) } }
  }
  const hasSidebarPreview = unit => Boolean(unit && (
    unit.image
    || pendingCropWindow(sidebarGlyphItem(unit), sidebarCropBox(unit))
  ))
  const effectiveChar = unit => (unit ? (unit.isNew ? (unit.character ?? '') : (edits[unit.id]?.character ?? unit.character ?? '')) : '')
  const pageWritingMode = $derived(resolvePageWritingMode(data))
  const baselineUnits = $derived(data?.mixed
    ? mixedPageOrder(data.units, data.ranked_ids, pageWritingMode)
    : data?.units ?? [])
  const serverUnits = $derived(baselineUnits.filter(u => !edits[u.id]?.retire))
  const rawUnits = $derived([...serverUnits, ...newBoxes])
  const allUnits = $derived.by(() => {
    if (!orderIds) {
      if (data?.order_custom || data?.mixed) {
        return newBoxes.length ? insertUnitsInReadingOrder(serverUnits, newBoxes, effectiveBox, pageWritingMode) : serverUnits
      }
      const datasetUnits = []
      const manualUnits = []
      for (const unit of serverUnits) {
        if (isManualCrop(unit)) manualUnits.push(unit)
        else datasetUnits.push(unit)
      }
      const guessedUnits = [...manualUnits, ...newBoxes]
      return guessedUnits.length
        ? insertUnitsInReadingOrder(datasetUnits, guessedUnits, effectiveBox, pageWritingMode)
        : serverUnits
    }
    const byId = new Map(rawUnits.map(u => [u.id, u]))
    const ordered = []
    const seen = new Set()
    for (const id of orderIds) {
      const unit = byId.get(id)
      if (unit && !seen.has(id)) { ordered.push(unit); seen.add(id) }
    }
    const unseen = []
    for (const unit of rawUnits) {
      if (!seen.has(unit.id)) unseen.push(unit)
    }
    return unseen.length ? insertUnitsInReadingOrder(ordered, unseen, effectiveBox, pageWritingMode) : ordered
  })
  let roles = $state(roleGroups)
  const counts = $derived(roleCounts(allUnits))
  const tagged = $derived(counts.headword + counts.nonheadword > 0)
  // Editing, sequence numbers and order changes always refer to the complete page.
  const shownUnits = $derived(editing || drawing ? allUnits : allUnits.filter(unit => inRoles(unit, roles)))
  const position = $derived(new Map(allUnits.map((unit, index) => [unit.id, index])))
  const unitRole = unit => tagged ? cropRole(unit) : undefined
  const roleLabel = unit => unit.role === 'gloss' ? t('cropRole.gloss') : t(`cropRole.${cropRole(unit)}`)
  const unitById = id => allUnits.find(u => u.id === id) ?? null
  const isEdited = unit => Boolean(unit && (unit.isNew || editHasChanges(unit, edits[unit.id])))
  const dirtyEntries = $derived([
    ...(data ? data.units.filter(u => editHasChanges(u, edits[u.id])).map(u => ({ unit: u, edit: edits[u.id] })) : []),
    ...newBoxes.map(u => ({ unit: u, edit: { box: u.box, character: u.character } })),
  ])
  const baselineOrderIds = $derived(baselineUnits.map(u => u.id))
  const orderDirty = $derived(
    orderReset || (orderIds !== null && orderChanged(baselineOrderIds, allUnits.map(u => u.id))),
  )
  const dirtyCount = $derived(dirtyEntries.length + (orderDirty ? 1 : 0))
  const selectedSet = $derived(new Set(selectedIds))
  const selectedUnits = $derived(selectedIds.map(id => unitById(id)).filter(Boolean))
  const selectedId = $derived(editing && selectedUnits.length === 1 ? selectedUnits[0].id : null)
  const selectedUnit = $derived(editing && selectedUnits.length === 1 ? selectedUnits[0] : null)
  const selectedIndex = $derived(selectedUnit ? allUnits.findIndex(u => u.id === selectedUnit.id) : -1)
  const selectedBox = $derived(selectedUnit ? effectiveBox(selectedUnit) : null)
  const isMergeableUnit = unit => Boolean(unit && !isManualCrop(unit) && !unit.proposed)
  const mergeCheck = $derived(evaluateMergeSelection(selectedUnits, { getBox: effectiveBox, isMergeable: isMergeableUnit }))
  const canMerge = $derived(editing && mergeCheck.ok)
  const mergeUnionBox = $derived(canMerge ? mergeCheck.union : null)
  const mergeDisabledReason = $derived.by(() => {
    if (!editing || selectedUnits.length < 2 || mergeCheck.ok) return ''
    if (mergeCheck.reason === 'too_far') return t('pages.merge.tooFar')
    if (mergeCheck.reason === 'too_many') return t('pages.merge.tooMany', { max: MERGE_MAX_CROPS })
    if (mergeCheck.reason === 'unmergeable') return t('pages.merge.unmergeable')
    return t('pages.merge.hint')
  })
  const badgeFontSize = $derived(Math.max(10, Math.min(28, Math.round(12 / Math.max(scale, 0.25)))))

  function selectSingle(id) {
    selectedIds = id ? [id] : []
    mergeDialogOpen = false
    mergeError = ''
  }

  function toggleSelected(id) {
    if (!id || busy) return
    if (selectedSet.has(id)) {
      selectedIds = selectedIds.filter(item => item !== id)
    } else {
      selectedIds = [...selectedIds, id]
    }
    entryPopupId = null
  }

  function clearSelection() {
    selectedIds = []
    mergeDialogOpen = false
    mergeError = ''
  }

  function toggleEditing() {
    if (!data) return
    editing = !editing
    if (editing) {
      drawing = false
      if (!selectedIds.length && focus && unitById(focus)) {
        selectedIds = [focus]
        scrollListToUnit(focus, { align: 'center', smooth: false })
      }
    } else {
      adding = false
      clearSelection()
    }
  }

  function openMergePreview() {
    if (!canMerge || busy) return
    adding = false
    entryPopupId = null
    mergeError = ''
    mergeDialogOpen = true
  }

  async function confirmPageMerge({ target, sources, character }) {
    if (busy || !data || !target || !sources?.length) return
    busy = true
    mergeError = ''
    error = ''
    const mergeId = crypto.randomUUID()
    const payload = buildMergePayload({
      id: mergeId,
      target: { id: target.id, revision: target.revision, box: effectiveBox(target) },
      sources: sources.map(u => ({ id: u.id, revision: u.revision, box: effectiveBox(u) })),
      box: mergeUnionBox,
      character,
    })
    try {
      const result = await mergeCrops(payload)
      const mergedIds = result.merged ?? payload.sources
      for (const id of [target.id, ...mergedIds]) forgetCrop(id)
      const cleaned = { ...edits }
      for (const id of [target.id, ...mergedIds]) delete cleaned[id]
      edits = cleaned
      mergeDialogOpen = false
      selectedIds = [target.id]
      lastMerge = { id: result.id ?? mergeId, targetId: target.id, merged: mergedIds }
      await loadPage(data.id, { keepView: true })
    } catch (e) {
      mergeError = e.message
    } finally {
      busy = false
    }
  }

  async function undoPageMerge() {
    if (busy || !lastMerge?.id || !data) return
    busy = true
    error = ''
    const current = lastMerge
    try {
      const res = await undoMerge(current.id)
      const refused = res?.results?.find(item => item?.refused)
      if (refused) {
        error = refused.refused
        return
      }
      for (const id of [current.targetId, ...(current.merged ?? [])]) forgetCrop(id)
      lastMerge = null
      await loadPage(data.id, { keepView: true })
    } catch (e) {
      error = e.message
    } finally {
      busy = false
    }
  }

  function updateEdit(unit, patch) {
    if (unit.isNew) {
      newBoxes = newBoxes.map(b => (b.id === unit.id ? { ...b, ...patch } : b))
      return
    }
    const prev = edits[unit.id] ?? { box: unit.box ? { ...unit.box } : null, character: unit.character ?? '', badCrop: false, retire: false }
    const next = { ...prev, ...patch }
    const copy = { ...edits }
    if (editHasChanges(unit, next)) copy[unit.id] = next
    else delete copy[unit.id]
    edits = copy
    if (next.retire && selectedSet.has(unit.id)) selectedIds = selectedIds.filter(id => id !== unit.id)
  }

  function resetUnit(unit) {
    if (!unit) return
    if (unit.isNew) {
      newBoxes = newBoxes.filter(b => b.id !== unit.id)
      if (selectedSet.has(unit.id)) selectedIds = selectedIds.filter(id => id !== unit.id)
      return
    }
    if (!edits[unit.id]) return
    const copy = { ...edits }
    delete copy[unit.id]
    edits = copy
  }

  async function removeManualUnit(unit) {
    if (!unit || !isManualCrop(unit) || busy) return
    if (unit.isNew) {
      resetUnit(unit)
      return
    }
    busy = true
    error = ''
    try {
      await updateManualBox(data.id, unit.id, { active: false })
      data = { ...data, units: (data.units ?? []).filter(u => u.id !== unit.id) }
      if (edits[unit.id]) {
        const copy = { ...edits }
        delete copy[unit.id]
        edits = copy
      }
      if (orderIds) orderIds = orderIds.filter(id => id !== unit.id)
      if (selectedSet.has(unit.id)) selectedIds = selectedIds.filter(id => id !== unit.id)
      notice = t('pages.box.removed')
      setTimeout(() => { if (notice === t('pages.box.removed')) notice = '' }, 3200)
    } catch (e) {
      error = e.message
    } finally {
      busy = false
    }
  }

  function autoSort(direction) {
    if (!allUnits.length || busy) return
    const sorted = sortUnitsByReadingOrder(allUnits, effectiveBox, direction)
    orderIds = sorted.map(u => u.id)
    orderReset = false
  }

  function moveInOrder(fromIndex, toIndex) {
    if (busy) return
    const ids = allUnits.map(u => u.id)
    if (fromIndex < 0 || fromIndex >= ids.length) return
    const clamped = Math.max(0, Math.min(ids.length - 1, toIndex))
    if (clamped === fromIndex) return
    orderIds = moveUnitOrder(ids, fromIndex, clamped)
    orderReset = false
    if (selectedId) tick().then(() => scrollListToUnit(selectedId, { align: 'nearest' }))
  }

  function resetOrder() {
    if (busy) return
    if (orderIds !== null) {
      orderIds = null
      orderReset = false
    } else if (data?.order_custom) {
      orderReset = !orderReset
    }
  }

  function discardBatch() {
    edits = {}
    newBoxes = []
    orderIds = null
    orderReset = false
    adding = false
    selectedIds = selectedIds.filter(id => !String(id).startsWith('new:'))
    error = ''
  }

  async function saveBatch() {
    const items = dirtyEntries
    const hasOrderWork = orderDirty
    if ((!items.length && !hasOrderWork) || busy) return
    busy = true
    error = ''
    const total = items.length + (hasOrderWork ? 1 : 0)
    saveProgress = { done: 0, total }
    let saved = 0
    const failed = []
    const createdIdMap = new Map()
    const retiredIds = new Set()
    const orderSnapshot = allUnits.map(u => u.id)
    for (const { unit, edit } of items) {
      try {
        if (unit.isNew) {
          const created = await drawBox(data.id, {
            box: unit.box,
            character: (unit.character ?? '').trim() || null,
            document_id: data.document_id ?? null,
            idempotency_key: unit.idemKey,
          })
          if (created?.item?.id) {
            createdIdMap.set(unit.id, created.item.id)
            if (orderIds) orderIds = orderIds.map(id => (id === unit.id ? created.item.id : id))
          }
          saved++
          newBoxes = newBoxes.filter(b => b.id !== unit.id)
          if (selectedSet.has(unit.id)) selectedIds = selectedIds.filter(id => id !== unit.id)
        } else if (String(unit.id).startsWith('mc:')) {
          await updateManualBox(data.id, unit.id, {
            box: edit.box ?? unit.box,
            character: (edit.character ?? unit.character ?? '').trim() || null,
            ...(edit.retire ? { active: false } : {}),
          })
          if (edit.retire) retiredIds.add(unit.id)
          saved++
          const copy = { ...edits }
          delete copy[unit.id]
          edits = copy
        } else {
          const detail = await fetchCharacter(unit.id)
          const req = buildBatchRequest(detail, edit, cropPixels(detail))
          if (req) {
            await request(req.route, req.payload)
            if (edit.retire) {
              retiredIds.add(unit.id)
              data = { ...data, units: (data.units ?? []).filter(u => u.id !== unit.id) }
            }
            saved++
          }
          const copy = { ...edits }
          delete copy[unit.id]
          edits = copy
        }
      } catch (e) {
        failed.push(`${unitLabel(unit)}: ${e.message}`)
      }
      saveProgress = { done: saveProgress.done + 1, total }
    }
    if (hasOrderWork) {
      try {
        if (orderReset) {
          await savePageOrder(data.id, { reset: true })
          orderReset = false
          orderIds = null
          saved++
        } else {
          const resolvedIds = orderSnapshot
            .map(id => createdIdMap.get(id) ?? id)
            .filter(id => !retiredIds.has(id) && !String(id).startsWith('new:'))
          if (resolvedIds.length) {
            await savePageOrder(data.id, {
              crop_ids: resolvedIds,
              document_id: data.document_id ?? null,
            })
            orderIds = null
            saved++
          }
        }
      } catch (e) {
        failed.push(`${t('pages.order.title')}: ${e.message}`)
      }
      saveProgress = { done: saveProgress.done + 1, total }
    }
    saveProgress = null
    busy = false
    if (failed.length) error = failed.join(' · ')
    if (saved > 0) {
      changed(t('pages.batch.saved', { count: saved }))
    }
  }

  async function loadPage(id, { keepView = false } = {}) {
    const current = ++generation
    error = ''
    try {
      const result = await pageRecord(id)
      if (closed || current !== generation) return null
      data = result
      if (!keepView) { await tick(); fit(); centreFocus() }
      return result
    } catch (e) { if (!closed && current === generation) error = e.message }
    return null
  }

  function fit() {
    if (!stage || !data?.width) return
    const r = stage.getBoundingClientRect()
    fitted = Math.min(r.width / data.width, r.height / data.height)
    scale = fitted
    tx = (r.width - data.width * scale) / 2
    ty = (r.height - data.height * scale) / 2
  }
  /** Scroll the right-hand glyph list so `unitId` is brought into view. */
  function scrollListToUnit(unitId, { align = 'center', smooth = true } = {}) {
    if (!unitId) return
    tick().then(() => {
      if (!listEl) return
      const item = Array.from(listEl.querySelectorAll('button[data-list-unit]')).find(el => el.dataset.listUnit === unitId)
      if (!item) return
      const behavior = smooth ? 'smooth' : 'auto'
      const listScrolls = listEl.scrollHeight > listEl.clientHeight
      if (listScrolls) {
        const target = computeListScrollTop(
          listEl.getBoundingClientRect(),
          item.getBoundingClientRect(),
          listEl.scrollTop,
          { align },
        )
        listEl.scrollTo({ top: target, behavior })
      }
      if (asideEl && asideEl.scrollHeight > asideEl.clientHeight) {
        const target = computeListScrollTop(
          asideEl.getBoundingClientRect(),
          item.getBoundingClientRect(),
          asideEl.scrollTop,
          { align: listScrolls ? 'nearest' : align },
        )
        asideEl.scrollTo({ top: target, behavior })
      }
    })
  }
  /** Opens on the focused crop: centred, its longer side a twelfth of the view's shorter one, or the whole page if that is nearer. */
  function centreFocus() {
    const box = data?.units.find(unit => unit.id === focus)?.box
    if (!stage || !box) return
    const r = stage.getBoundingClientRect()
    scale = Math.min(8, Math.max(fitted, Math.min(r.width, r.height) / (Math.max(box.w, box.h) * 12)))
    tx = r.width / 2 - (box.x + box.w / 2) * scale
    ty = r.height / 2 - (box.y + box.h / 2) * scale
    scrollListToUnit(focus, { align: 'center', smooth: false })
  }
  function zoomAt(factor, cx, cy) {
    const next = Math.min(8, Math.max(fitted * 0.5, scale * factor))
    tx = cx - (cx - tx) * next / scale
    ty = cy - (cy - ty) * next / scale
    scale = next
  }
  function zoomCentre(factor) {
    const r = stage.getBoundingClientRect()
    zoomAt(factor, r.width / 2, r.height / 2)
  }
  function wheel(e) {
    e.preventDefault()
    const r = stage.getBoundingClientRect()
    zoomAt(Math.exp(-e.deltaY * 0.0015), e.clientX - r.left, e.clientY - r.top)
  }
  /** The pointer's place on the page, in the page pixels boxes are stored in. */
  function point(e) {
    const r = stage.getBoundingClientRect()
    return { x: Math.min(data.width, Math.max(0, (e.clientX - r.left - tx) / scale)),
             y: Math.min(data.height, Math.max(0, (e.clientY - r.top - ty) / scale)) }
  }
  function rectangle(a, b) {
    const x = Math.round(Math.min(a.x, b.x)), y = Math.round(Math.min(a.y, b.y))
    return { x, y, w: Math.round(Math.max(a.x, b.x)) - x, h: Math.round(Math.max(a.y, b.y)) - y }
  }

  function down(e) {
    if (e.button !== 0 || !data || busy) return
    e.preventDefault()
    stage.setPointerCapture(e.pointerId)
    if (editing && adding) {
      const start = point(e)
      drag = { kind: 'add-new', start }
      draft = rectangle(start, start)
      return
    }
    const toggle = e.shiftKey || e.ctrlKey || e.metaKey
    if (editing && !toggle) {
      const handle = e.target?.dataset?.handle
      if (handle && selectedUnit && selectedBox) {
        drag = { kind: 'resize', unit: selectedUnit, handle, start: point(e), origin: { ...selectedBox } }
        return
      }
      const uid = e.target?.dataset?.unit
      if (uid && uid === selectedId && selectedUnit && selectedBox) {
        drag = { kind: 'move', unit: selectedUnit, start: point(e), origin: { ...selectedBox }, moved: false }
        return
      }
    }
    if (drawing && data.drawable) { const start = point(e); drag = { kind: 'draw', start }; draft = rectangle(start, start) }
    else drag = { kind: 'pan', x: e.clientX, y: e.clientY, tx, ty, moved: false, target: e.target, toggle }
  }
  function move(e) {
    if (!drag) return
    if (drag.kind === 'resize') {
      const cur = point(e)
      const next = resizePageBox(drag.origin, drag.handle, cur.x - drag.start.x, cur.y - drag.start.y, data.width, data.height)
      updateEdit(drag.unit, { box: next })
      return
    }
    if (drag.kind === 'move') {
      const cur = point(e)
      const dx = cur.x - drag.start.x, dy = cur.y - drag.start.y
      if (Math.abs(dx) + Math.abs(dy) > 1) drag.moved = true
      const next = movePageBox(drag.origin, dx, dy, data.width, data.height)
      updateEdit(drag.unit, { box: next })
      return
    }
    if (drag.kind === 'draw' || drag.kind === 'add-new') { draft = rectangle(drag.start, point(e)); return }
    const dx = e.clientX - drag.x, dy = e.clientY - drag.y
    if (Math.abs(dx) + Math.abs(dy) > 3) drag.moved = true
    tx = drag.tx + dx; ty = drag.ty + dy
  }
  async function up() {
    const finished = drag
    drag = null
    if (!finished) return
    if (finished.kind === 'resize') return
    if (finished.kind === 'move') {
      if (!finished.moved && finished.unit?.id) {
        tick().then(() => scrollListToUnit(finished.unit.id, { align: 'center' }))
      }
      return
    }
    if (finished.kind === 'add-new') {
      const box = draft
      draft = null
      if (!box || box.w < MIN_BOX || box.h < MIN_BOX) return
      const id = `new:${crypto.randomUUID()}`
      newBoxes = [...newBoxes, { id, idemKey: crypto.randomUUID(), box, character: '', manual: true, isNew: true }]
      selectedIds = [id]
      entryPopupId = id
      adding = false
      scrollListToUnit(id)
      tick().then(() => popupInput?.focus())
      return
    }
    if (finished.kind === 'pan') {
      // A click on a box without a drag selects it in batch edit mode (Shift/Ctrl/Cmd toggles multi-select), or opens its inspector.
      const id = !finished.moved && finished.target?.dataset?.unit
      if (id) {
        const unit = unitById(id)
        if (editing) {
          if (unit) {
            if (finished.toggle) toggleSelected(unit.id)
            else {
              selectSingle(unit.id)
              scrollListToUnit(unit.id)
            }
          }
        } else choose(unit)
      } else if (!finished.moved && editing && !finished.toggle) {
        clearSelection()
      }
      return
    }
    const box = draft
    draft = null
    if (!box || box.w < MIN_BOX || box.h < MIN_BOX) return
    busy = true
    try {
      const result = await drawBox(data.id, { box, document_id: data.document_id ?? null, idempotency_key: crypto.randomUUID() })
      await loadPage(data.id, { keepView: true })
      if (result.item) {
        editing = true
        selectedIds = [result.item.id]
        entryPopupId = result.item.id
        tick().then(() => {
          popupInput?.focus()
          scrollListToUnit(result.item.id, { align: 'center' })
        })
      }
    } catch (e) { error = e.message }
    finally { busy = false }
  }

  // A box drawn here or proposed by the mark detector is named in the dialog; a box that came with
  // the dataset has its own reviewer.
  const onPage = unit => unit.manual || unit.detected
  function centreUnit(unit) {
    const box = effectiveBox(unit)
    if (!stage || !box) return
    const r = stage.getBoundingClientRect()
    scale = Math.min(8, Math.max(fitted, Math.min(r.width, r.height) / (Math.max(box.w, box.h) * 10)))
    tx = r.width / 2 - (box.x + box.w / 2) * scale
    ty = r.height / 2 - (box.y + box.h / 2) * scale
  }
  function choose(unit, event = null) {
    if (!unit) return
    if (editing) {
      if (event?.shiftKey || event?.ctrlKey || event?.metaKey) {
        toggleSelected(unit.id)
        return
      }
      selectSingle(unit.id)
      centreUnit(unit)
      tick().then(() => scrollListToUnit(unit.id, { align: 'nearest' }))
      return
    }
    if (onPage(unit)) open = unit
    else inspect(unit.id, shownUnits.filter(item => item.character && !onPage(item)).map(item => ({ id: item.id })),
      (_id, result) => { if (result && data) loadPage(data.id, { keepView: true }) })
  }
  function changed(message) {
    notice = message
    setTimeout(() => { if (notice === message) notice = '' }, 2000)
    loadPage(data.id, { keepView: true })
  }
  function keys(e) {
    if (!data || open || mergeDialogOpen || e.defaultPrevented || e.target.closest?.('input,textarea,select,dialog,[contenteditable="true"]')) return
    if (e.key === 'e' || e.key === 'E') { toggleEditing(); e.preventDefault() }
    else if ((e.key === 'a' || e.key === 'A') && editing) { adding = !adding; e.preventDefault() }
    else if ((e.key === 'm' || e.key === 'M') && editing && canMerge && !e.ctrlKey && !e.metaKey && !e.altKey) { openMergePreview(); e.preventDefault() }
    else if (e.key === 'd' || e.key === 'D') { if (data.drawable) { drawing = !drawing; if (drawing) { editing = false; adding = false; clearSelection(); showFrames = true } e.preventDefault() } }
    else if ((e.key === 'f' || e.key === 'F') && !editing && !e.ctrlKey && !e.metaKey && !e.altKey) { showFrames = !showFrames; e.preventDefault() }
    else if (editing && selectedUnit && selectedBox && ['ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight'].includes(e.key)) {
      const step = e.shiftKey ? 10 : 2
      const dx = e.key === 'ArrowLeft' ? -step : e.key === 'ArrowRight' ? step : 0
      const dy = e.key === 'ArrowUp' ? -step : e.key === 'ArrowDown' ? step : 0
      updateEdit(selectedUnit, { box: movePageBox(selectedBox, dx, dy, data.width, data.height) })
      e.preventDefault()
    }
    else if (editing && !busy && !e.ctrlKey && !e.metaKey && !e.altKey && (e.key === 'Delete' || e.key === 'Backspace') && selectedUnit) {
      if (isManualCrop(selectedUnit)) removeManualUnit(selectedUnit)
      else updateEdit(selectedUnit, { retire: !edits[selectedUnit.id]?.retire, badCrop: false })
      e.preventDefault()
    }
    else if (editing && (e.ctrlKey || e.metaKey) && !e.shiftKey && e.key.toLowerCase() === 'z' && newBoxes.length > 0) {
      resetUnit(newBoxes[newBoxes.length - 1])
      e.preventDefault()
    }
    else if (e.key === '+' || e.key === '=') { zoomCentre(1.25); e.preventDefault() }
    else if (e.key === '-') { zoomCentre(0.8); e.preventDefault() }
    else if (e.key === '0') { fit(); e.preventDefault() }
    else if (e.key === '?' && !e.ctrlKey && !e.metaKey && !e.altKey) { showHelp = !showHelp; e.preventDefault() }
    else if (e.key === 'Escape') {
      if (entryPopupId) entryPopupId = null
      else if (showHelp) showHelp = false
      else if (drag?.kind === 'draw' || drag?.kind === 'add-new') { drag = null; draft = null }
      else if (adding) adding = false
      else if (selectedIds.length > 0) clearSelection()
      else if (editing && dirtyCount === 0) editing = false
    }
  }

  // Registered by hand because the wheel has to be non-passive to keep the page from scrolling.
  $effect(() => {
    const element = stage
    if (!element) return
    element.addEventListener('wheel', wheel, { passive: false })
    return () => element.removeEventListener('wheel', wheel)
  })
  $effect(() => {
    const id = pageId
    roles = roleGroups
    closed = false
    if (id && initial?.id === id) {
      generation++
      data = initial; drawing = false; editing = false; adding = false; selectedIds = []; mergeDialogOpen = false; mergeError = ''; lastMerge = null; edits = {}; newBoxes = []; orderIds = null; orderReset = false; thumbsReady = !initial.image_url
      tick().then(() => { if (!closed) { fit(); centreFocus() } })
    } else if (id) {
      data = null; drawing = false; editing = false; adding = false; selectedIds = []; mergeDialogOpen = false; mergeError = ''; lastMerge = null; edits = {}; newBoxes = []; orderIds = null; orderReset = false; thumbsReady = false; loadPage(id)
    }
  })
  // If the main page photo is already cached/loaded on hydrate, or stalled on an external IIIF server,
  // release sidebar thumbnails without waiting forever.
  $effect(() => {
    const page = data
    if (!page || thumbsReady) return
    if (!page.image_url) { thumbsReady = true; return }
    if (pageImg?.complete && pageImg.getAttribute('src') === page.image_url) { thumbsReady = true; return }
    const timer = setTimeout(() => { thumbsReady = true }, 2000)
    return () => clearTimeout(timer)
  })
  // Another crop of the same page opens on it without reloading the page.
  $effect(() => {
    focus
    if (focus) roles = roleGroups
    untrack(() => { if (data?.id === pageId) centreFocus() })
  })
  onMount(() => {
    const resized = () => { if (data) fit() }
    window.addEventListener('resize', resized)
    return () => { closed = true; window.removeEventListener('resize', resized) }
  })
  // The code point names the character even where no font draws it, as with the 구결자 of the private-use area.
  const unitLabel = unit => unit.code_point || unit.character || t('pages.box.unidentified')
  const origin = unit => unit.proposed ? t('pages.box.proposed') : unit.detected ? t('pages.box.confirmed')
    : unit.manual ? t('pages.box.drawn') : t('pages.box.imported')
  const proposedCount = $derived(data ? shownUnits.filter(unit => unit.proposed).length : 0)
  // The page's source under its title: holder, licence, dates and records, then the viewers its manifest opens in.
  const credit = $derived(data ? { holder: data.holder, attribution: data.attribution, licence: data.licence, rights_url: data.rights_url,
    catalogue_url: data.catalogue_url, honkoku_url: data.honkoku_url, dating: data.dating, dates: data.dates } : null)
  const viewers = $derived(viewerLinks(data))
</script>

<svelte:window onkeydown={keys} />

<section class="page-view">
  <div class="page-toolbar">
    {#if data}
      <!-- The book the page was photographed from; a page of a record that names no book goes to the list. -->
      <a class="quiet-link" href={data.document_id ? localize('/books/' + encodeURIComponent(data.document_id)) : localize('/books')}>← {t('books.back')}</a>
      <strong class="page-title">{data.document_title ?? data.document_id} · {t('pages.pageNumber', { number: data.seq + 1 })}</strong>
      <span class="toolbar-space"></span>
      <button class="draw-toggle" class:active={editing} aria-pressed={editing} onclick={toggleEditing}>
        {editing ? t('pages.batch.on') : t('pages.batch.off')} <kbd>E</kbd>
      </button>
      {#if editing}
        <button type="button" class="draw-toggle" class:active={adding} aria-pressed={adding} onclick={() => { adding = !adding }}>
          {adding ? t('pages.batch.adding') : t('pages.batch.add')} <kbd>A</kbd>
        </button>
        <button type="button" class="draw-toggle page-merge-action" class:active={canMerge} disabled={busy || !canMerge}
                title={mergeDisabledReason || t('pages.merge.hint')}
                onclick={openMergePreview}>
          {selectedUnits.length >= 2 ? t('pages.merge.actionCount', { count: selectedUnits.length }) : t('pages.merge.off')} <kbd>M</kbd>
        </button>
      {/if}
      {#if editing && dirtyCount > 0}
        <button class="batch-save" disabled={busy} onclick={saveBatch}>
          {saveProgress ? t('pages.batch.saving', saveProgress) : t('pages.batch.save', { count: dirtyCount })}
        </button>
        <button class="batch-discard" disabled={busy} onclick={discardBatch}>{t('pages.batch.discard')}</button>
      {/if}
      {#if data.drawable && !editing}
        <button type="button" class="draw-toggle" class:active={drawing} aria-pressed={drawing} onclick={() => { drawing = !drawing; if (drawing) { editing = false; adding = false; showFrames = true } }}
                title={t('pages.draw.hint')}>{drawing ? t('pages.draw.on') : t('pages.draw.off')} <kbd>D</kbd></button>
      {/if}
      {#if !editing}
        <button type="button" class="draw-toggle" class:active={showFrames} aria-pressed={showFrames} onclick={() => showFrames = !showFrames}
                title={t('pages.frames.hint')}>{t('pages.frames.label')} <kbd>F</kbd></button>
        <button type="button" class="draw-toggle" class:active={showNumbers} aria-pressed={showNumbers} onclick={() => showNumbers = !showNumbers}
                title={t('pages.order.showNumbers')}># {t('pages.order.numbers')}</button>
      {/if}
      <div class="zoom-controls">
        <button aria-label={t('pages.zoom.out')} onclick={() => zoomCentre(0.8)}>−</button>
        <button aria-label={t('pages.zoom.fit')} onclick={fit}>{Math.round(scale * 100)}%</button>
        <button aria-label={t('pages.zoom.in')} onclick={() => zoomCentre(1.25)}>+</button>
      </div>
      <button class="draw-toggle page-help-toggle" class:active={showHelp} aria-pressed={showHelp}
              aria-expanded={showHelp} aria-label={t('pages.help.title')} title={t('pages.help.title')}
              onclick={() => showHelp = !showHelp}>?</button>
      <a class="quiet-link" class:disabled={!data.previous} aria-disabled={!data.previous} href={data.previous ? localize('/pages/' + encodeURIComponent(data.previous)) : undefined}>{t('pages.previous')}</a>
      <a class="quiet-link" class:disabled={!data.next} aria-disabled={!data.next} href={data.next ? localize('/pages/' + encodeURIComponent(data.next)) : undefined}>{t('pages.next')}</a>
    {/if}
  </div>
  {#if data && (credit.holder || credit.licence || credit.attribution || viewers)}
    <div class="page-sources">
      {#if credit.holder || credit.licence || credit.attribution}<SourceCredit item={credit} />{/if}
      <!-- The manifest with its copy button, then the viewers that open it at this page. -->
      {#if viewers}<p class="page-viewers"><span class="copyable"><a href={viewers.manifest} target="_blank" rel="noreferrer">{t('pages.source.manifest')}</a><CopyValue value={viewers.manifest} /></span>{'\u00a0· '}{t('pages.source.openIn')}<a href={viewers.curation} target="_blank" rel="noreferrer">{t('pages.source.curationViewer')}</a>{'\u00a0· '}<a href={viewers.universal} target="_blank" rel="noreferrer">{t('pages.source.universalViewer')}</a></p>{/if}
    </div>
  {/if}
  {#if error}<div class="error-message" role="alert">{error}<button onclick={() => loadPage(pageId)}>{t('common.retry')}</button></div>{/if}
  {#if data && showHelp}
    <section class="page-help-panel" aria-label={t('pages.help.title')}>
      <div class="page-help-head">
        <strong>{t('pages.help.title')}</strong>
        <button type="button" class="page-help-close" aria-label={t('common.close')} onclick={() => showHelp = false}>×</button>
      </div>
      <dl class="page-help-grid">
        <div>
          <dt>{t('pages.help.edit.title')} <kbd>E</kbd></dt>
          <dd>{t('pages.help.edit.body')}</dd>
        </div>
        <div>
          <dt>{t('pages.help.add.title')} <kbd>A</kbd></dt>
          <dd>{t('pages.help.add.body')}</dd>
        </div>
        <div>
          <dt>{t('pages.help.merge.title')} <kbd>M</kbd></dt>
          <dd>{t('pages.help.merge.body')}</dd>
        </div>
        <div>
          <dt>{t('pages.help.order.title')} <kbd>↑</kbd> <kbd>↓</kbd></dt>
          <dd>{t('pages.help.order.body')}</dd>
        </div>
        <div>
          <dt>{t('pages.help.remove.title')} <kbd>Del</kbd></dt>
          <dd>{t('pages.help.remove.body')}</dd>
        </div>
        <div>
          <dt>{t('pages.help.save.title')} <kbd>+</kbd> <kbd>−</kbd> <kbd>0</kbd></dt>
          <dd>{t('pages.help.save.body')}</dd>
        </div>
      </dl>
    </section>
  {/if}
  {#if lastMerge}
    <p class="page-merge-notice" role="status" aria-live="polite">
      <span>{t('character.merge.done', { count: lastMerge.merged.length + 1 })}</span>
      <button type="button" class="page-merge-undo" disabled={busy} onclick={undoPageMerge}>{t('bulk.undo')}</button>
    </p>
  {/if}
  {#if data}
    {#if tagged && !editing && !drawing}
      <div class="page-roles"><CropRoles {counts} {roles} onchange={value => { roles = value; showFrames = true }} /></div>
    {/if}
    <div class="page-workspace">
      <!-- svelte-ignore a11y_no_static_element_interactions -->
      <div class="page-stage" class:drawing={(drawing && data.drawable) || (editing && adding)} bind:this={stage}
           ondragstart={e => e.preventDefault()}
           onpointerdown={down} onpointermove={move} onpointerup={up} onpointercancel={() => { drag = null; draft = null }}>
        <!-- A page with no photo is a blank sheet of its size, its boxes where they stand on it. -->
        <div class="page-sheet" class:blank={!data.image_url} style="width:{data.width}px;height:{data.height}px;transform:translate({tx}px,{ty}px) scale({scale})">
          {#if data.image_url}<img bind:this={pageImg} src={data.image_url} alt={t('pages.photoAlt', { number: data.seq + 1 })} draggable="false" fetchpriority="high" decoding="async" onload={() => thumbsReady = true} onerror={() => thumbsReady = true} />{/if}
          <svg viewBox="0 0 {data.width} {data.height}" aria-hidden="true">
            {#each shownUnits as unit (unit.id)}
              {@const idx = position.get(unit.id)}
              {@const box = effectiveBox(unit)}
              {#if box}
                {#if editing || showFrames}
                  <rect data-unit={unit.id} data-role={unitRole(unit)} class="unit-box"
                        class:damaged={!!damageCause(unit)}
                        class:auxiliary={unitRole(unit) === 'nonheadword' && unit.role !== 'gloss'}
                        class:manual={unit.manual || (unit.detected && !unit.proposed)}
                        class:proposed={unit.proposed}
                        class:unidentified={!effectiveChar(unit)}
                        class:focused={!editing && unit.id === focus}
                        class:edited={isEdited(unit)}
                        class:bad-crop={Boolean(edits[unit.id]?.badCrop || edits[unit.id]?.retire)}
                        class:selected={editing && selectedUnits.length === 1 && unit.id === selectedId}
                        class:merge-selected={editing && selectedUnits.length >= 2 && selectedSet.has(unit.id)}
                        x={box.x} y={box.y} width={box.w} height={box.h} vector-effect="non-scaling-stroke" />
                {/if}
                {#if editing || showNumbers}
                  <g class="order-badge" class:selected={editing && selectedSet.has(unit.id)}>
                    <text x={box.x + box.w - 2} y={box.y + badgeFontSize} font-size={badgeFontSize} text-anchor="end">{idx + 1}</text>
                  </g>
                {/if}
              {/if}
            {/each}
            {#if editing && mergeUnionBox}
              <rect class="merge-union-box" x={mergeUnionBox.x} y={mergeUnionBox.y} width={mergeUnionBox.w} height={mergeUnionBox.h} vector-effect="non-scaling-stroke" />
            {/if}
            {#if editing && selectedUnit && selectedBox}
              {@const r = Math.max(4, 5.5 / scale)}
              {#each handlePositions(selectedBox) as h (h.name)}
                <rect data-handle={h.name} class="resize-handle handle-{h.name}"
                      x={h.x - r} y={h.y - r} width={r * 2} height={r * 2} vector-effect="non-scaling-stroke" />
              {/each}
            {/if}
            {#if draft}<rect class="draft-box" x={draft.x} y={draft.y} width={draft.w} height={draft.h} vector-effect="non-scaling-stroke" />{/if}
          </svg>
        </div>
        {#if !data.image_url}<p class="stage-status">{t('pages.photoMissing')}</p>{/if}
        {#if busy}<p class="stage-status" role="status">{saveProgress ? t('pages.batch.saving', saveProgress) : t('common.saving')}</p>{/if}
        {#if editing && entryPopupId && selectedUnit?.id === entryPopupId && selectedBox}
          {@const pad = Math.round(Math.max(selectedBox.w, selectedBox.h) * 0.14)}
          {@const vx = Math.max(0, selectedBox.x - pad)}
          {@const vy = Math.max(0, selectedBox.y - pad)}
          {@const vw = Math.min(data.width - vx, selectedBox.w + pad * 2)}
          {@const vh = Math.min(data.height - vy, selectedBox.h + pad * 2)}
          <!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
          <div class="entry-popup" role="dialog" aria-label={t('pages.batch.character')}
               onpointerdown={e => e.stopPropagation()}
               onkeydown={e => {
                 if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); entryPopupId = null }
               }}>
            <div class="entry-popup-head">
              <strong>{t('pages.batch.character')}</strong>
              <button type="button" class="page-help-close" aria-label={t('common.close')} onclick={() => entryPopupId = null}>×</button>
            </div>
            {#if data.image_url}
              <div class="entry-popup-crop">
                <svg viewBox="{vx} {vy} {vw} {vh}" aria-hidden="true">
                  <image href={data.image_url} width={data.width} height={data.height} />
                  <rect x={selectedBox.x} y={selectedBox.y} width={selectedBox.w} height={selectedBox.h}
                        fill="none" stroke="var(--accent-solid)" stroke-width="2" vector-effect="non-scaling-stroke" />
                </svg>
              </div>
            {/if}
            <div class="batch-char-row">
              <input bind:this={popupInput} type="text" value={effectiveChar(selectedUnit)}
                     placeholder={t('pages.box.unidentified')}
                     oninput={e => updateEdit(selectedUnit, { character: e.currentTarget.value })}
                     onkeydown={e => {
                       if (e.key === 'Enter') {
                         e.preventDefault()
                         entryPopupId = null
                         adding = true
                       }
                     }} />
              {#if effectiveChar(selectedUnit)}
                <button type="button" class="batch-clear-char" aria-label={t('pages.box.leaveUnidentified')}
                        title={t('pages.box.leaveUnidentified')}
                        onclick={() => updateEdit(selectedUnit, { character: '' })}>×</button>
              {/if}
            </div>
            <div class="batch-ids-row">
              <IdsPick char={effectiveChar(selectedUnit)} disabled={busy}
                       onuse={sequence => updateEdit(selectedUnit, { character: sequence })} />
              {#if isDescription(effectiveChar(selectedUnit))}
                <span class="batch-ids-preview"><FormText text={effectiveChar(selectedUnit)} /></span>
              {/if}
            </div>
            {#if allUnits.length > 1 && selectedIndex >= 0}
              <div class="order-seq-row">
                <label class="order-seq-field">
                  <span>{t('pages.order.sequence')}</span>
                  <input type="number" min="1" max={allUnits.length} value={selectedIndex + 1}
                         onchange={e => {
                           const val = Number(e.currentTarget.value)
                           if (Number.isFinite(val)) moveInOrder(selectedIndex, Math.round(val) - 1)
                         }} />
                  <span class="order-seq-total">/ {allUnits.length}</span>
                </label>
                <div class="order-nudge">
                  <button type="button" aria-label={t('pages.order.moveUp')} disabled={selectedIndex <= 0}
                          onclick={() => moveInOrder(selectedIndex, selectedIndex - 1)}>↑</button>
                  <button type="button" aria-label={t('pages.order.moveDown')} disabled={selectedIndex >= allUnits.length - 1}
                          onclick={() => moveInOrder(selectedIndex, selectedIndex + 1)}>↓</button>
                </div>
              </div>
            {/if}
            <div class="entry-popup-actions">
              <button type="button" class="entry-popup-done" onclick={() => { entryPopupId = null; adding = true }}>
                {t('common.done')}
              </button>
              <button type="button" class="batch-flag negative" disabled={busy}
                      onclick={() => { const u = selectedUnit; entryPopupId = null; removeManualUnit(u) }}>
                {t('pages.batch.delete')}
              </button>
            </div>
          </div>
        {/if}
      </div>
      <aside class="page-boxes" bind:this={asideEl}>
        <h2>{t('pages.boxes.count', { count: shownUnits.length })}{#if proposedCount}<span class="proposed-count">{t('pages.boxes.proposed', { count: proposedCount })}</span>{/if}</h2>
        {#if editing && allUnits.length > 1}
          <div class="order-toolbar" role="group" aria-label={t('pages.order.title')}>
            <span class="order-label">{t('pages.order.title')}</span>
            <div class="order-buttons">
              <button type="button" onclick={() => autoSort('vertical-rtl')} title={t('pages.order.verticalRtlHint')}>
                ↓← {t('pages.order.verticalRtl')}
              </button>
              <button type="button" onclick={() => autoSort('horizontal-ltr')} title={t('pages.order.horizontalLtrHint')}>
                →↓ {t('pages.order.horizontalLtr')}
              </button>
              {#if orderIds !== null || data.order_custom}
                <button type="button" class:active={orderReset} onclick={resetOrder}>
                  {orderReset ? t('pages.order.resetting') : t('pages.order.reset')}
                </button>
              {/if}
            </div>
          </div>
        {/if}
        {#if editing && selectedUnits.length >= 2}
          <div class="batch-panel multi-select-panel" role="region" aria-label={t('pages.merge.selectedCount', { count: selectedUnits.length })}>
            <div class="multi-select-head">
              <strong>{t('pages.merge.selectedCount', { count: selectedUnits.length })}</strong>
              <button type="button" class="multi-select-clear" disabled={busy} onclick={clearSelection}>{t('pages.merge.clearSelection')}</button>
            </div>
            {#if mergeDisabledReason}
              <p class="multi-select-warning" role="status">{mergeDisabledReason}</p>
            {/if}
            <button type="button" class="batch-save multi-merge-btn" disabled={busy || !canMerge} onclick={openMergePreview}>
              {t('pages.merge.previewAction', { count: selectedUnits.length })}
            </button>
          </div>
        {:else if editing && selectedUnit && selectedBox}
          <div class="batch-panel">
            <label class="batch-field">
              <span>{t('pages.batch.character')}</span>
              <div class="batch-char-row">
                <input type="text" value={effectiveChar(selectedUnit)}
                       placeholder={t('pages.box.unidentified')}
                       oninput={e => updateEdit(selectedUnit, { character: e.currentTarget.value })} />
                {#if isManualCrop(selectedUnit) && effectiveChar(selectedUnit)}
                  <button type="button" class="batch-clear-char" aria-label={t('pages.box.leaveUnidentified')}
                          title={t('pages.box.leaveUnidentified')}
                          onclick={() => updateEdit(selectedUnit, { character: '' })}>×</button>
                {/if}
              </div>
            </label>
            <div class="batch-ids-row">
              <IdsPick char={effectiveChar(selectedUnit)} disabled={busy}
                       onuse={sequence => updateEdit(selectedUnit, { character: sequence })} />
              {#if isDescription(effectiveChar(selectedUnit))}
                <span class="batch-ids-preview"><FormText text={effectiveChar(selectedUnit)} /></span>
              {/if}
            </div>
            {#if allUnits.length > 1 && selectedIndex >= 0}
              <div class="order-seq-row">
                <label class="order-seq-field">
                  <span>{t('pages.order.sequence')}</span>
                  <input type="number" min="1" max={allUnits.length} value={selectedIndex + 1}
                         onchange={e => {
                           const val = Number(e.currentTarget.value)
                           if (Number.isFinite(val)) moveInOrder(selectedIndex, Math.round(val) - 1)
                         }} />
                  <span class="order-seq-total">/ {allUnits.length}</span>
                </label>
                <div class="order-nudge">
                  <button type="button" aria-label={t('pages.order.moveUp')} disabled={selectedIndex <= 0}
                          onclick={() => moveInOrder(selectedIndex, selectedIndex - 1)}>↑</button>
                  <button type="button" aria-label={t('pages.order.moveDown')} disabled={selectedIndex >= allUnits.length - 1}
                          onclick={() => moveInOrder(selectedIndex, selectedIndex + 1)}>↓</button>
                </div>
              </div>
            {/if}
            <div class="batch-coords">{selectedBox.x}, {selectedBox.y} · {selectedBox.w}×{selectedBox.h}</div>
            <div class="batch-actions">
              {#if isManualCrop(selectedUnit)}
                <button class="batch-flag negative" disabled={busy}
                        onclick={() => removeManualUnit(selectedUnit)}>
                  {t('pages.batch.delete')}
                </button>
              {:else}
                <button class="batch-flag" class:active={Boolean(edits[selectedUnit.id]?.retire)}
                        aria-pressed={Boolean(edits[selectedUnit.id]?.retire)}
                        onclick={() => updateEdit(selectedUnit, { retire: !edits[selectedUnit.id]?.retire, badCrop: false })}>
                  {t('pages.batch.delete')}
                </button>
                <button class="batch-flag" class:active={Boolean(edits[selectedUnit.id]?.badCrop)}
                        aria-pressed={Boolean(edits[selectedUnit.id]?.badCrop)}
                        onclick={() => updateEdit(selectedUnit, { badCrop: !edits[selectedUnit.id]?.badCrop, retire: false })}>
                  {t('pages.batch.badCrop')}
                </button>
              {/if}
              {#if !selectedUnit.isNew}
                <button class="batch-reset" disabled={!isEdited(selectedUnit)} onclick={() => resetUnit(selectedUnit)}>
                  {t('pages.batch.reset')}
                </button>
              {/if}
            </div>
          </div>
        {/if}
        {#if data.drawable && !editing}<p class="page-note">{t('pages.draw.hint')}</p>{/if}
        {#if shownUnits.length}
          <ul bind:this={listEl}>
            {#each shownUnits as unit (unit.id)}
              {@const idx = position.get(unit.id)}
              {@const highlighted = editing ? selectedSet.has(unit.id) : isUnitHighlighted(unit.id, { editing, selectedId, focus })}
              <li class:drop-target={editing && dropIndex === idx && dragIndex !== idx}
                  draggable={editing}
                  ondragstart={e => {
                    if (!editing) return
                    dragIndex = idx
                    e.dataTransfer?.setData('text/plain', unit.id)
                  }}
                  ondragover={e => {
                    if (!editing || dragIndex < 0) return
                    e.preventDefault()
                    dropIndex = idx
                  }}
                  ondragleave={() => { if (dropIndex === idx) dropIndex = -1 }}
                  ondrop={e => {
                    if (!editing || dragIndex < 0) return
                    e.preventDefault()
                    const from = dragIndex
                    dragIndex = -1
                    dropIndex = -1
                    moveInOrder(from, idx)
                  }}
                  ondragend={() => { dragIndex = -1; dropIndex = -1 }}>
                {#if editing}
                  <input type="checkbox" class="box-select" checked={selectedSet.has(unit.id)} disabled={busy}
                         aria-label={t('pages.merge.selectUnit', { label: effectiveChar(unit) || unitLabel(unit) })}
                         onchange={() => toggleSelected(unit.id)} />
                {/if}
                <button data-list-unit={unit.id} data-role={unitRole(unit)} title={origin(unit)} onclick={e => choose(unit, e)}
                        class:manual={onPage(unit) && !unit.proposed}
                        class:proposed={unit.proposed}
                        class:focused={highlighted && selectedUnits.length <= 1}
                        class:merge-selected={editing && selectedUnits.length >= 2 && selectedSet.has(unit.id)}
                        class:edited={isEdited(unit)}
                        aria-current={highlighted ? 'true' : undefined}>
                  {#if editing}<span class="drag-grip" aria-hidden="true">⋮⋮</span>{/if}
                  <span class="box-seq">{idx + 1}</span>
                  {#if hasSidebarPreview(unit)}<span class="box-glyph" style:background={unit.tone ?? undefined}>{#if thumbsReady}<Glyph item={sidebarGlyphItem(unit)} cropBox={sidebarCropBox(unit)} alt="" />{/if}</span>{/if}
                  <span class="box-ref">{#if isDescription(effectiveChar(unit))}<FormText text={effectiveChar(unit)} inline card={false} />{:else if effectiveChar(unit)}<ReferenceGlyph char={effectiveChar(unit)} code_point={unit.code_point ?? ''} size="sm" />{:else}<span class="box-none">?</span>{/if}</span>
                  <span class="box-name">{#if isDescription(effectiveChar(unit))}<FormText text={effectiveChar(unit)} inline card={false} />{:else}{effectiveChar(unit) || unitLabel(unit)}{/if}</span>
                  {#if damageCause(unit)}<span class="damage">{damageLabel(damageCause(unit))}</span>{/if}
                  <small>{unit.isNew ? t('pages.batch.new') : isEdited(unit) ? t('pages.batch.modified') : tagged ? roleLabel(unit) : origin(unit)}</small>
                </button>
                {#if editing && isManualCrop(unit)}
                  <button type="button" class="box-remove-inline" disabled={busy}
                          aria-label={t('pages.batch.delete')} title={t('pages.batch.delete')}
                          onclick={() => removeManualUnit(unit)}>×</button>
                {/if}
              </li>
            {/each}
          </ul>
        {/if}
      </aside>
    </div>
  {:else if !error}<p class="find-count" role="status">{t('pages.loading')}</p>{/if}
</section>
{#if open && data}{#await import('../components/DrawnBoxDialog.svelte') then { default: DrawnBoxDialog }}<DrawnBoxDialog unit={open} page={data} close={() => open = null} {changed} />{/await}{/if}
{#if mergeDialogOpen && canMerge && data}
  {#await import('../components/PageMergeDialog.svelte') then { default: PageMergeDialog }}
    <PageMergeDialog
      units={selectedUnits}
      page={data}
      unionBox={mergeUnionBox}
      getBox={effectiveBox}
      getChar={effectiveChar}
      getSeq={u => position.get(u.id) ?? null}
      getGlyphItem={sidebarGlyphItem}
      getCropBox={sidebarCropBox}
      {busy}
      error={mergeError}
      onconfirm={confirmPageMerge}
      onclose={() => { mergeDialogOpen = false; mergeError = '' }}
    />
  {/await}
{/if}
{#if notice}<div class="save-toast" role="status">✓ {notice}</div>{/if}

<style>
  .page-view{display:flex;flex-direction:column;height:calc(100dvh - 89px);padding:0 4.4vw 16px}
  .page-toolbar{display:flex;align-items:center;gap:18px;padding:12px 0;flex-wrap:wrap;font-size:13px}
  .page-title{font-weight:500}
  .page-sources{display:grid;gap:2px;margin:-4px 0 10px}
  .page-viewers{margin:0;font-size:11px;line-height:1.5;color:var(--faint)}
  .page-viewers a{color:inherit;text-decoration:underline;text-underline-offset:2px;white-space:nowrap}
  .page-viewers a:hover{color:var(--muted)}
  .page-viewers :global(.copy-value){width:18px;height:18px;margin-left:2px;vertical-align:-4px;opacity:.75}
  .page-viewers :global(.copy-value svg){width:12px;height:12px}
  .toolbar-space{flex:1}
  .quiet-link.disabled{opacity:.4;pointer-events:none}
  .draw-toggle{display:flex;align-items:center;gap:10px;font-size:12px;padding:8px 14px}
  .draw-toggle.active{background:var(--accent-solid);border-color:var(--accent-solid);color:var(--on-color)}
  .draw-toggle kbd{font:inherit;font-size:10px;border:1px solid currentColor;border-radius:3px;padding:1px 5px;opacity:.7}
  .batch-save{font-size:12px;padding:8px 14px;background:var(--accent-solid);border-color:var(--accent-solid);color:var(--on-color);font-weight:500}
  .batch-discard{font-size:12px;padding:8px 12px}
  .zoom-controls{display:flex}
  .zoom-controls button{font-size:12px;padding:7px 11px;border-radius:0;min-width:36px;font-variant-numeric:tabular-nums}
  .zoom-controls button:first-child{border-radius:6px 0 0 6px}
  .zoom-controls button:last-child{border-radius:0 6px 6px 0}
  .zoom-controls button+button{margin-left:-1px}
  .page-help-toggle{min-width:30px;justify-content:center;padding:7px 9px;font-weight:600}
  .page-help-panel{margin:0 0 10px;padding:10px 14px;border:1px solid var(--line);border-radius:8px;background:var(--surface-badge);font-size:12px}
  .page-help-head{display:flex;align-items:center;justify-content:space-between;margin-bottom:8px;font-size:12px;color:var(--ink)}
  .page-help-close{border:0;background:transparent;color:var(--muted);font-size:16px;line-height:1;padding:2px 6px;border-radius:4px;cursor:pointer}
  .multi-select-panel{border-color:var(--accent)}
  .multi-select-head{display:flex;align-items:center;justify-content:space-between;gap:8px;font-size:12px;color:var(--ink)}
  .multi-select-clear{font-size:11px;padding:3px 8px;border:1px solid var(--line);border-radius:5px;background:var(--surface);color:var(--muted);cursor:pointer}
  .multi-select-clear:hover:not(:disabled){color:var(--ink);border-color:var(--line-strong)}
  .multi-select-warning{margin:0;padding:6px 8px;border-radius:6px;background:light-dark(#fdecea,#3b1d1b);color:light-dark(#b3261e,#ffb4ab);font-size:11px;line-height:1.4}
  .multi-merge-btn{width:100%;font-size:12px;padding:7px 10px}
  .multi-merge-btn:disabled{opacity:.5;cursor:not-allowed}
  .box-select{flex:none;width:15px;height:15px;margin:0 0 0 2px;accent-color:var(--accent-solid);cursor:pointer}
  .page-merge-notice{display:flex;align-items:center;justify-content:space-between;gap:10px;margin:0 0 10px;padding:8px 12px;border:1px solid var(--accent);border-radius:8px;background:var(--accent-light);color:var(--ink);font-size:13px}
  .page-merge-undo{min-block-size:28px;padding:4px 10px;border:1px solid var(--accent);border-radius:6px;background:var(--surface);color:var(--accent);font-size:12px;font-weight:600;cursor:pointer}
  .page-merge-undo:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
  .unit-box.merge-selected{stroke:var(--accent-solid);stroke-width:2.5;fill:color-mix(in srgb,var(--accent-solid) 16%,transparent)}
  .merge-union-box{fill:none;stroke:var(--accent-solid);stroke-width:2.5;stroke-dasharray:6 4;pointer-events:none}
  .page-boxes li button.merge-selected{border-color:var(--accent);background:var(--accent-light)}
  .page-help-close:hover{background:var(--surface);color:var(--ink)}
  .page-help-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:8px 16px;margin:0}
  .page-help-grid dt{display:flex;align-items:center;gap:4px;font-weight:600;color:var(--ink);margin-bottom:2px}
  .page-help-grid dd{margin:0;color:var(--muted);line-height:1.45}
  .page-help-grid kbd{font:inherit;font-size:10px;padding:1px 4px;border:1px solid var(--line);border-radius:3px;background:var(--surface);color:var(--ink)}
  .entry-popup{position:absolute;top:50%;left:50%;transform:translate(-50%,-50%);z-index:20;width:min(320px,calc(100% - 24px));max-height:calc(100% - 24px);overflow:auto;display:grid;gap:8px;padding:12px 14px;border:1px solid var(--line-strong);border-radius:10px;background:var(--surface);box-shadow:0 12px 32px rgba(0,0,0,.22);cursor:default}
  .entry-popup-head{display:flex;align-items:center;justify-content:space-between;font-size:13px;color:var(--ink)}
  .entry-popup-crop{display:flex;justify-content:center;align-items:center;padding:6px;border:1px solid var(--line);border-radius:6px;background:light-dark(#f4f1ea,#1e1d1a)}
  .entry-popup-crop svg{width:108px;height:108px;display:block}
  .entry-popup-actions{display:flex;gap:6px;margin-top:2px}
  .entry-popup-actions button{flex:1;font-size:12px;padding:6px 10px}
  .entry-popup-done{background:var(--accent-solid);border-color:var(--accent-solid);color:var(--on-color);font-weight:500}
  .page-workspace{flex:1;min-height:0;display:grid;grid-template-columns:minmax(0,1fr) 272px;gap:16px}
  /* Scan backing and annotations retain their source-viewing colours. */
  .page-stage{position:relative;overflow:hidden;background:light-dark(#e7e7ea, #e7e7ea);border:1px solid var(--line);border-radius:8px;touch-action:none;user-select:none;-webkit-user-select:none;cursor:grab;min-height:320px}
  .page-stage:active{cursor:grabbing}
  .page-stage.drawing{cursor:crosshair}
  .page-sheet{position:absolute;left:0;top:0;transform-origin:0 0}
  .page-sheet.blank{background:light-dark(#fbfaf7, #fbfaf7);box-shadow:0 0 0 1px var(--line)}
  .page-sheet img{display:block;width:100%;height:100%;user-select:none;pointer-events:none;image-orientation:none}
  .page-sheet svg{position:absolute;inset:0;width:100%;height:100%}
  .unit-box{fill:light-dark(#d0890014, #d0890014);stroke:light-dark(#c07c00, #c07c00);stroke-width:1.5;cursor:pointer}
  .page-roles{padding:0 0 8px}
  .unit-box[data-role="headword"]{stroke-width:2}
  .page-boxes button[data-role] .box-glyph{outline:2px solid var(--role-color);outline-offset:-2px}
  .unit-box.auxiliary{stroke-dasharray:1 2}
  .unit-box.manual{fill:light-dark(#6356e51f, #6356e51f);stroke:var(--accent-solid);stroke-width:2}
  .unit-box.unidentified{stroke-dasharray:5 3}
  .unit-box.focused{fill:light-dark(#6356e533, #6356e533);stroke:var(--accent-solid);stroke-width:3}
  .unit-box.proposed{fill:light-dark(#0e8a7a2e, #0e8a7a2e);stroke:light-dark(#0e8a7a, #0e8a7a);stroke-width:2.5;stroke-dasharray:3 2}
  .unit-box[data-role]{stroke:var(--role-color);fill:color-mix(in srgb,var(--role-color) 8%,transparent)}
  .unit-box.damaged{stroke:light-dark(#b04408,#ff9748);stroke-width:2.5;stroke-dasharray:7 2;fill:#e779161a}
  .damage{font-size:11px;font-weight:600;color:light-dark(#924205,#ffc689)}
  .unit-box.edited{fill:light-dark(#0e8a7a29, #0e8a7a29);stroke:light-dark(#0e8a7a, #0e8a7a);stroke-width:2.5}
  .unit-box.bad-crop{fill:light-dark(#d9302526, #d9302526);stroke:light-dark(#d93025, #d93025);stroke-dasharray:4 2}
  .unit-box.selected{fill:light-dark(#6356e533, #6356e533);stroke:var(--accent-solid);stroke-width:3;cursor:move}
  .resize-handle{fill:#fff;stroke:var(--accent-solid);stroke-width:2}
  .handle-nw,.handle-se{cursor:nwse-resize}
  .handle-ne,.handle-sw{cursor:nesw-resize}
  .handle-n,.handle-s{cursor:ns-resize}
  .handle-e,.handle-w{cursor:ew-resize}
  .page-stage.drawing .unit-box{pointer-events:none}
  .draft-box{fill:light-dark(#6356e526, #6356e526);stroke:var(--accent-solid);stroke-width:2;stroke-dasharray:4 3}
  .stage-status{position:absolute;left:12px;bottom:12px;background:var(--toast-surface);color:var(--on-color);border-radius:20px;padding:6px 14px;font-size:12px}
  .batch-panel{flex:none;display:grid;gap:8px;padding:10px;margin:8px 0 4px;border:1px solid var(--line);border-radius:8px;background:var(--surface-badge)}
  .batch-field{display:grid;gap:4px;font-size:11px;color:var(--muted)}
  .batch-char-row{display:flex;align-items:center;gap:6px}
  .batch-char-row input{flex:1;min-width:0;padding:6px 8px;border:1px solid var(--line);border-radius:6px;background:var(--surface);color:var(--ink);font-size:15px}
  .batch-clear-char{flex:none;width:28px;height:30px;padding:0;font-size:16px;line-height:1;color:var(--muted)}
  .batch-ids-row{display:flex;flex-wrap:wrap;align-items:center;gap:8px}
  .batch-ids-row :global(.ids-open){font-size:11px;padding:5px 8px}
  .batch-ids-preview{display:inline-flex;align-items:center;font-size:18px;color:var(--ink)}
  .batch-coords{font-size:11px;color:var(--muted);font-variant-numeric:tabular-nums}
  .batch-actions{display:flex;gap:6px}
  .batch-actions button{flex:1;font-size:11px;padding:6px 8px}
  .batch-flag.active{background:light-dark(#d93025, #e05246);border-color:transparent;color:#fff}
  .batch-flag.negative{color:light-dark(#c62828, #ff6b60);border-color:light-dark(#d9302544, #ff6b6055)}
  .batch-flag.negative:hover{background:light-dark(#d93025, #e05246);border-color:transparent;color:#fff}
  .page-boxes li button.edited small{color:light-dark(#0e8a7a, #3ec4b2);font-weight:600}
  .page-note{flex:none;font-size:12px;color:var(--muted)}
  .page-note.missing{padding:40px;text-align:center}
  .page-boxes{display:flex;flex-direction:column;min-height:0;overflow:hidden;border-left:1px solid var(--line);padding-left:16px}
  .page-boxes h2{flex:none;font-size:13px;font-weight:500;margin-bottom:6px}
  .page-boxes ul{flex:1;min-height:0;overflow:auto;list-style:none;margin:12px 0 0;padding:0;display:flex;flex-direction:column;gap:4px}
  .page-boxes li{display:flex;align-items:center;gap:4px}
  .page-boxes li button{display:flex;align-items:center;gap:8px;flex:1;min-width:0;padding:6px 8px;border:1px solid transparent;background:transparent;text-align:left;font-size:12px}
  .page-boxes li .box-remove-inline{flex:none;width:24px;height:24px;padding:0;justify-content:center;font-size:15px;color:var(--muted);border-radius:5px}
  .page-boxes li .box-remove-inline:hover{color:light-dark(#d93025, #ff6b60);background:var(--surface-badge)}
  .page-boxes li button:hover{background:var(--surface-badge)}
  .box-glyph,.box-ref{width:30px;height:30px;flex:none;display:flex;align-items:center;justify-content:center;font-size:20px;background:var(--surface-tile);border-radius:5px;overflow:hidden}
  .box-glyph img{width:100%;height:100%;object-fit:contain}
  .page-boxes li button.focused{border-color:var(--accent-solid);background:var(--accent-light)}
  .box-none{color:var(--muted)}
  .box-name{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
  .page-boxes small{color:var(--muted);font-size:10px}
  .page-boxes .manual small{color:var(--accent)}
  .page-boxes .proposed small,.proposed-count{color:var(--proposed)}
  .proposed-count::before{content:'·';margin:0 6px;color:var(--muted)}
  .order-badge{pointer-events:none}
  .order-badge text{fill:light-dark(#5a3900, #5a3900);stroke:light-dark(#fff, #fff);stroke-width:3px;paint-order:stroke;font-weight:700;font-variant-numeric:tabular-nums}
  .order-badge.selected text{fill:var(--accent-solid)}
  .order-toolbar{flex:none;display:grid;gap:6px;padding:8px 10px;margin:8px 0 4px;border:1px solid var(--line);border-radius:8px;background:var(--surface-badge)}
  .order-label{font-size:11px;color:var(--muted);font-weight:500}
  .order-buttons{display:flex;flex-wrap:wrap;gap:5px}
  .order-buttons button{font-size:11px;padding:4px 8px}
  .order-buttons button.active{background:light-dark(#d93025, #e05246);border-color:transparent;color:#fff}
  .order-seq-row{display:flex;align-items:center;justify-content:space-between;gap:6px}
  .order-seq-field{display:flex;align-items:center;gap:5px;font-size:11px;color:var(--muted)}
  .order-seq-field input{width:54px;padding:4px 6px;border:1px solid var(--line);border-radius:6px;background:var(--surface);color:var(--ink);font-size:12px;font-variant-numeric:tabular-nums}
  .order-seq-total{font-variant-numeric:tabular-nums;color:var(--muted)}
  .order-nudge{display:flex;gap:4px}
  .order-nudge button{font-size:11px;padding:4px 8px;min-width:26px}
  .drag-grip{color:var(--muted);font-size:11px;cursor:grab;user-select:none;letter-spacing:-1px}
  .box-seq{min-width:20px;font-size:11px;color:var(--muted);font-variant-numeric:tabular-nums;text-align:right;flex:none}
  .page-boxes li.drop-target{border-top:2px solid var(--accent-solid)}
  @media(max-height:560px){
    .page-boxes{display:block;overflow:auto}
    .page-boxes ul{min-height:0;overflow:visible}
  }
  @media(max-width:700px){
    .page-view{height:calc(100dvh - 73px);padding:0 16px 12px}
    .page-workspace{grid-template-columns:1fr;grid-template-rows:minmax(0,1fr) auto}
    .page-boxes{display:block;overflow:auto;border-left:0;padding-left:0;max-height:160px}
    .page-boxes ul{min-height:0;overflow:visible}
  }
</style>
