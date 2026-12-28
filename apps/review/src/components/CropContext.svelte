<script>
  import { untrack } from 'svelte'
  import { goto } from '$app/navigation'
  import { request } from '../lib/client.js'
  import Glyph from './Glyph.svelte'
  import BoxEditor, { nudged } from './BoxEditor.svelte'
  import { t } from '../lib/i18n.svelte.js'
  import { pageLink } from '../lib/licence.js'
  import { lineRubies } from '../lib/cropReadings.js'
  import ReadingRuby from './ReadingRuby.svelte'
  import { boxInside, canOpenPageOnDoubleClick, clipInset, displayedBox, frameTargetBox, nextFrameState, shouldLayerImage, toSource, wheelFactor, ZOOM_MAX, zoomAbout, zoomFloor } from '../lib/cropBox.js'
  import { cropCut, isPaddedCrop } from '../lib/cropPaint.js'
  import { pageRecord } from '../lib/pages.js'
  import { glyphMenuChar, glyphMenuIds, glyphMenuPageImage, glyphMenuWork } from '../lib/glyphMenuData.js'
  import { barePlaces, neighbourBoxes, neighbourOf, nextSide } from '../lib/pageNeighbours.js'
  // `cropBox` is a box drawn over the crop (a redraw), in source pixels; while `editing` is active
  // the view stays pinned so dragging moves the outline and never the page, then frames on the
  // updated box once editing ends or on Home/reset. `editing` turns the box into one the reader
  // moves and resizes here, and `onedit` hears each new box, in source pixels, `onexit` an Escape.
  // `page` is the link to the whole page the crop was cut from (`pageLink`), offered in the view's
  // corner and on double-click; omit to derive it from the crop record, or pass `false` to disable.
  // `run` is the other boxes of a run the reader is reading the crop in, in source pixels,
  // outlined on the page.
  let { item, detail = null, cropBox = null, disabled = false, editing = false, page = null, run = [],
    onedit = null, onexit = null, describedby = undefined, onload = () => {}, onerror = () => {} } = $props()
  const isCorpus = $derived((detail ?? item)?.origin === 'corpus')
  const menuChar = $derived(item?.id ? glyphMenuChar(detail ?? item) : '')
  const menuIds = $derived(item?.id ? glyphMenuIds(detail ?? item) : '')
  const menuPageImage = $derived(fullPageSrc || glyphMenuPageImage(detail ?? item))
  const menuWork = $derived(item?.id ? glyphMenuWork(detail ?? item) : '')
  // A supplied record names the crop shown: the same crop, revision and image (or source revision).
  const matches = (supplied, shown) => supplied.id === shown.id && supplied.revision === shown.revision
    && (shown.source_revision === undefined || supplied.source_revision === shown.source_revision)
    && (shown.image_sha256 === undefined || supplied.image_sha256 === shown.image_sha256)
  // A supplied record is in place from the first render, the server's included, so the page around
  // the crop is in the page's HTML and its photo loads with the document.
  const first = untrack(() => detail && matches(detail, item) ? detail : null)
  let viewport = $state(null), data = $state(first), loading = $state(!first), detailFailed = $state(false)
  let contextReady = $state(false), contextFailed = $state(false), fullReady = $state(false), fullFailed = $state(false)
  let expandPage = $state(false)
  // The pages beside the crop's page, nearest first on each side, loaded as the reader pans past its
  // edge (`pageNeighbours.js`). `home` is the crop's page record and the side its next page lies on;
  // `sideRun` counts each side's cuts, so a page asked for before a cut is not added after it, and a
  // side whose page could not be read is asked again after `RETRY_MS`.
  let beside = $state({ left: [], right: [] }), besideEnd = { left: false, right: false }, besideBusy = { left: false, right: false }
  let home = null, besideRun = 0, sideRun = { left: 0, right: 0 }, retryAt = { left: 0, right: 0 }
  const pageRecords = new Map()
  const BESIDE_MAX = 8, RETRY_MS = 5000
  let pageSize = $state({ width: 0, height: 0 }), contextSize = $state({ width: 0, height: 0 }), cropSize = $state({ width: 0, height: 0 }), size = $state({ width: 400, height: 380 })
  let zoom = $state(1), pan = $state({ x: 0, y: 0 }), dragging = $state(false)
  let cropReady = $state(false), cropFailed = $state(false), cropDetailFailed = $state(false), notified = $state(null)
  // `pointer` pans with one finger or the mouse; a second finger turns it into a `pinch`.
  let pointer = null, pinch = null, dragged = false, lastDragAt = -Infinity
  const touches = new Map()
  // A box drag in progress: zoom and pan wait for it, since the drag is measured at the scale it began.
  let boxHeld = $state(false)
  $effect(() => { if (!editing) boxHeld = false })

  let rendered = first
  $effect(() => {
    const { id, revision, image_sha256, source_revision } = item
    const supplied = detail, fromCorpus = isCorpus
    // The record rendered with is already shown, and its photos may have loaded before hydration.
    if (rendered && supplied === rendered) { rendered = null; return }
    rendered = null
    // A claim replaces the record and moves neither the crop nor its photos: what is on screen stays, since
    // a photo that is already in place never loads again.
    const on = untrack(() => data)
    if (supplied && on && matches(supplied, on) && matches(supplied, { id, revision, image_sha256, source_revision })
      && supplied.context_image === on.context_image && supplied.image === on.image) { data = supplied; return }
    const abort = new AbortController()
    data = null; loading = true; detailFailed = false
    contextReady = false; contextFailed = false; fullReady = false; fullFailed = false
    expandPage = false
    cropReady = false; cropFailed = false; cropDetailFailed = false; notified = null
    pageSize = { width: 0, height: 0 }; contextSize = { width: 0, height: 0 }; cropSize = { width: 0, height: 0 }; zoom = 1; pan = { x: 0, y: 0 }
    pinnedFrame = null; settledFrame = null
    beside = { left: [], right: [] }; besideEnd = { left: false, right: false }; besideBusy = { left: false, right: false }
    home = null; besideRun += 1; sideRun = { left: 0, right: 0 }; retryAt = { left: 0, right: 0 }; pageRecords.clear()
    pointer = null; pinch = null; touches.clear(); dragged = false; lastDragAt = -Infinity; dragging = false
    if (supplied) {
      if (matches(supplied, { id, revision, image_sha256, source_revision })) data = supplied
      else detailFailed = true
      loading = false
      return () => abort.abort()
    }
    request('/atlas/characters/' + encodeURIComponent(id), undefined, { signal: abort.signal })
      .then(result => {
        if (abort.signal.aborted) return
        // A context from another revision or image must never surround the crop being judged.
        if (matches(result, { id, revision, image_sha256, source_revision })) data = result
        else detailFailed = true
      })
      .catch(() => { if (!abort.signal.aborted) detailFailed = true })
      .finally(() => { if (!abort.signal.aborted) loading = false })
    return () => abort.abort()
  })
  $effect(() => {
    if (!viewport) return
    const observer = new ResizeObserver(entries => {
      const rect = entries[0].contentRect
      if (rect.width && rect.height) size = { width: rect.width, height: rect.height }
    })
    observer.observe(viewport)
    return () => observer.disconnect()
  })
  // The wheel zooms about the pointer, a trackpad pinch too; it is bound here since it must stop the
  // page scrolling, which a passive listener cannot.
  $effect(() => {
    if (!viewport) return
    const wheel = event => {
      if (!ready || disabled || !event.deltaY || event.target.closest('button, a')) return
      event.preventDefault()
      if (boxHeld) return
      magnify(wheelFactor(event), at(event))
    }
    // Safari sends a trackpad pinch as gesture events; a touch pinch is the pointers' own.
    let gesture = 1
    const pinching = event => {
      if (!ready || disabled || touches.size) return
      event.preventDefault()
      if (boxHeld) return
      if (event.type === 'gesturestart') gesture = 1
      else { magnify(event.scale / gesture, at(event)); gesture = event.scale }
    }
    viewport.addEventListener('wheel', wheel, { passive: false })
    viewport.addEventListener('gesturestart', pinching)
    viewport.addEventListener('gesturechange', pinching)
    return () => {
      viewport.removeEventListener('wheel', wheel)
      viewport.removeEventListener('gesturestart', pinching)
      viewport.removeEventListener('gesturechange', pinching)
    }
  })
  const pageTarget = $derived(page === false ? null : (page ?? (data ? pageLink(data) : pageLink(item))))
  // The rubies of the crop's line: the one readers give its run, and those its transcription gives.
  const read = $derived(lineRubies(data))
  const contextual = $derived(Boolean(data?.context !== false && data?.context_box && data?.crop_box && data?.context_image))
  const fullPageSrc = $derived(data?.page_image || (!isCorpus && data?.full_page_available !== false && data?.image_sha256 ? '/images/' + data.image_sha256 : null))
  const canLoadFullPage = $derived(contextual && Boolean(fullPageSrc) && data?.context_image !== fullPageSrc)
  const fullPageBounds = $derived(
    data?.page_box
      ? data.page_box
      : pageSize.width > 0 && pageSize.height > 0
        ? { x: 0, y: 0, w: pageSize.width, h: pageSize.height }
        : null,
  )
  // The whole page where it is on the plane: its photograph loaded, or a context that is the page's own photograph.
  const wholePage = $derived(fullReady && fullPageBounds ? fullPageBounds
    : contextReady && data?.context_basis === 'page_photo' ? data.context_box : null)
  const besideBoxes = $derived(wholePage ? neighbourBoxes(wholePage, beside) : { left: [], right: [] })
  // The pages' extent across the plane: the crop's page and those loaded beside it.
  const span = $derived(wholePage ? {
    x0: besideBoxes.left.at(-1)?.x ?? wholePage.x,
    x1: besideBoxes.right.at(-1) ? besideBoxes.right.at(-1).x + besideBoxes.right.at(-1).w : wholePage.x + wholePage.w,
  } : null)
  // The box shown and outlined: an active edit, a saved redraw awaiting re-cut, else the cut crop.
  const crop = $derived(displayedBox(data, cropBox))
  // While editing, keep the view pinned to the box that editing started from (or the last Home reset)
  // so dragging or nudging moves the outline and never the page underneath. Once editing ends, or
  // when opening a crop with a saved redraw, frame on the updated box (unless no imagery covers it).
  let pinnedFrame = $state(null)
  let settledFrame = untrack(() => crop)
  const frameTarget = $derived(frameTargetBox({
    crop,
    fallback: data?.crop_box ?? null,
    contextBox: data?.context_box ?? null,
    contextual,
    fullPageAvailable: canLoadFullPage && !fullFailed,
  }))
  const frame = $derived(editing ? (pinnedFrame ?? frameTarget) : frameTarget)
  const outsideContext = $derived(Boolean(contextual && frame && !boxInside(frame, data.context_box)))
  const fullPage = $derived(canLoadFullPage && (fullReady || expandPage || outsideContext || contextFailed))
  const ready = $derived(contextual && (fullReady || (contextReady && (!outsideContext || !fullPage || fullFailed))))
  $effect(() => {
    const isEditing = editing
    const current = frameTarget
    untrack(() => {
      const next = nextFrameState({ editing: isEditing, crop: current, pinned: pinnedFrame, settled: settledFrame })
      pinnedFrame = next.pinned
      settledFrame = next.settled
      if (next.recenter) {
        zoom = 1; pan = { x: 0, y: 0 }
        if (viewport) { viewport.scrollLeft = 0; viewport.scrollTop = 0 }
      }
    })
  })
  $effect(() => {
    if ((ready || cropReady) && notified !== 'loaded') { notified = 'loaded'; onload(item.id) }
    else if (!ready && !cropReady && !loading && cropFailed
      && (!contextual || (contextFailed && (!fullPage || fullFailed))) && notified !== 'failed') {
      notified = 'failed'; onerror(item.id)
    }
  })
  // Every crop opens on one rule: centred, its longer side about a third of the view's shorter one,
  // with the page around it. Nothing reframes it afterwards but the reader's own zoom and pan.
  const unit = $derived(frame ? Math.max(frame.w, frame.h) : 1)
  const baseScale = $derived(frame ? Math.min(Math.min(size.width, size.height) * .34 / unit, 8) : 1)
  const scale = $derived(baseScale * zoom)
  // With the whole page in, the reader can zoom out until all of it shows.
  const leastZoom = $derived(zoomFloor(wholePage, size, baseScale))
  // Both images and the crop mask use source-image pixels, not the page's metadata scale.
  const origin = $derived(frame ? {
    x: size.width / 2 - (frame.x + frame.w / 2) * scale + pan.x,
    y: size.height / 2 - (frame.y + frame.h / 2) * scale + pan.y,
  } : { x: 0, y: 0 })
  // Until the page arrives, the crop itself stands where the page will put it: the same rule, written
  // for the stylesheet so it holds from the first paint, before any script measures the view. The box is
  // the record's, else a listing row's page box in source pixels; with neither, the image's own
  // proportions fill the rule's square. Display crops cut with a margin (`atlas.crop_bounds`) are
  // scaled to their cut bounds and clipped to the box, so loading the page around it keeps the crop's
  // exact range and scale.
  const rawKnown = $derived(data?.crop_box ?? item.crop_box ?? (item.box ? toSource(item, item.box) : null))
  const known = $derived(rawKnown?.w > 0 && rawKnown?.h > 0 ? rawKnown : null)
  const cut = $derived(known ? cropCut(known, {
    padded: isPaddedCrop(item, { corpus: isCorpus, data }),
    contextBox: !isCorpus || data?.context_basis === 'derived_viewport' || data?.context_basis === 'page_photo' ? data?.context_box : null,
  }) : null)
  const early = $derived.by(() => {
    if (!known) return ''
    const side = `min(34cqw, 34cqh, ${8 * Math.max(known.w, known.h)}px)`, longer = Math.max(known.w, known.h)
    const rect = cut ?? known
    return [
      `width:calc(${side} * ${known.w / longer})`,
      `height:calc(${side} * ${known.h / longer})`,
      `--crop-left:${100 * (rect.x - known.x) / known.w}%`,
      `--crop-top:${100 * (rect.y - known.y) / known.h}%`,
      `--crop-width:${100 * rect.w / known.w}%`,
      `--crop-height:${100 * rect.h / known.h}%`,
    ].join(';')
  })
  const transform = $derived(`translate(${origin.x}px, ${origin.y}px) scale(${scale})`)
  // Keep higher-resolution local images layered above coarser page photos when scaled up:
  // a downscaled 3000px page photo or 900px IIIF context must not replace a sharper crop cutout.
  const contextSharper = $derived(shouldLayerImage(contextSize, data?.context_box, pageSize, fullPageBounds))
  const showContext = $derived(Boolean(!contextFailed && (!fullReady || !contextReady || contextSharper)))
  const activeBg = $derived(
    fullReady && !contextSharper ? { size: pageSize, box: fullPageBounds }
      : contextReady ? { size: contextSize, box: data?.context_box }
      : fullReady ? { size: pageSize, box: fullPageBounds }
      : null,
  )
  const cropDetailSrc = $derived(data?.image || item?.image || null)
  const cropSharper = $derived(Boolean(
    ready && cut && data?.crop_box && cropDetailSrc && !cropDetailFailed && activeBg
    && shouldLayerImage(cropSize, cut, activeBg.size, activeBg.box),
  ))
  const cropClip = $derived(cut && data?.crop_box ? clipInset(data.crop_box, cut) : '')
  // The page picture in square tiles (`context_tiles`): only those the view shows are asked for, and one
  // asked for stays, so panning adds tiles and never drops them.
  const tiles = $derived(contextual ? data.context_tiles ?? null : null)
  const seenTiles = new Set()
  let loadedTiles = $state(0)
  const tilesInView = $derived.by(() => {
    if (!tiles || !frame) return []
    const step = tiles.size / tiles.scale, last = tiles.across - 1, down = tiles.down - 1
    const edge = (value, most) => Math.min(most, Math.max(0, Math.floor(value / step)))
    const x0 = edge(-origin.x / scale, last), x1 = edge((size.width - origin.x) / scale, last)
    const y0 = edge(-origin.y / scale, down), y1 = edge((size.height - origin.y) / scale, down)
    const out = []
    for (let y = y0; y <= y1; y++) for (let x = x0; x <= x1; x++) out.push(y * tiles.across + x)
    return out
  })
  const drawnTiles = $derived.by(() => { for (const n of tilesInView) seenTiles.add(n); return [...seenTiles] })
  const tileStyle = n => {
    const step = tiles.size / tiles.scale, x = n % tiles.across, y = Math.floor(n / tiles.across)
    return `left:${x * step}px;top:${y * step}px;width:${Math.min(tiles.size, tiles.width - x * tiles.size) / tiles.scale}px;height:${Math.min(tiles.size, tiles.height - y * tiles.size) / tiles.scale}px`
  }
  const doneTiles = new Set()
  const onTile = n => { doneTiles.add(n); loadedTiles = doneTiles.size }
  $effect(() => {
    if (!tiles || contextReady || !loadedTiles) return
    if (tilesInView.every(n => doneTiles.has(n))) { contextSize = { width: tiles.width, height: tiles.height }; contextReady = true }
  })
  const onContextLoad = img => { contextSize = { width: img.naturalWidth, height: img.naturalHeight }; contextReady = true }
  const onPageLoad = img => { pageSize = { width: img.naturalWidth, height: img.naturalHeight }; fullReady = true }
  const onCropDetailLoad = img => { cropSize = { width: img.naturalWidth, height: img.naturalHeight } }
  const settledImg = (onLoad, onError) => img => untrack(() => {
    if (img.complete) { if (img.naturalWidth) onLoad(img); else onError?.() }
  })
  const mask = $derived(crop ? `left:${origin.x + crop.x * scale}px;top:${origin.y + crop.y * scale}px;width:${crop.w * scale}px;height:${crop.h * scale}px` : '')
  // A viewport-sized shade stays complete even when the crop is panned far off screen.
  const shadePath = $derived(crop ? `M0 0H${size.width}V${size.height}H0Z M${origin.x + crop.x * scale} ${origin.y + crop.y * scale}h${crop.w * scale}v${crop.h * scale}h${-crop.w * scale}Z` : '')

  export function reset() {
    if (editing && frameTarget) pinnedFrame = frameTarget
    zoom = 1; pan = { x: 0, y: 0 }
    // Panning belongs to our transform. Keep native scroll state neutral as well,
    // including browsers recovering a focused descendant from an older render.
    if (viewport) { viewport.scrollLeft = 0; viewport.scrollTop = 0 }
  }
  // Once the whole page is in, bare canvas beyond its edge brings in the page on that side, and the
  // next beyond it; a page with no photograph ends that side.
  $effect(() => {
    if (!span || !data?.page_id || disabled) return
    const bare = barePlaces({ x0: -origin.x / scale, x1: (size.width - origin.x) / scale }, span)
    untrack(() => { for (const side of ['left', 'right']) if (bare[side]) turnTo(side) })
  })
  // A page record, read once a crop; a failed read is forgotten so it can be asked again.
  function readPage(id) {
    if (!pageRecords.has(id)) pageRecords.set(id, pageRecord(id).catch(error => { pageRecords.delete(id); throw error }))
    return pageRecords.get(id)
  }
  const boxesOf = record => (record?.units ?? []).map(unit => unit.box)
  // The crop's page and the side its next page lies on: read from its own boxes, else from the next
  // page's where it has too few (a title page), else the left.
  function homePage() {
    home ??= (async () => {
      const record = await readPage(data.page_id)
      const next = nextSide(boxesOf(record))
        ?? (record.next ? nextSide(boxesOf(await readPage(record.next).catch(() => null))) : null)
      return { record, next: next ?? 'left' }
    })().catch(error => { home = null; throw error })
    return home
  }
  async function turnTo(side) {
    if (besideEnd[side] || besideBusy[side] || beside[side].length >= BESIDE_MAX || Date.now() < retryAt[side]) return
    besideBusy[side] = true
    const run = besideRun, cuts = sideRun[side]
    const current = () => run === besideRun && cuts === sideRun[side]
    try {
      const { record, next } = await homePage()
      if (!current()) return
      const from = beside[side].at(-1) ?? record
      const id = side === next ? from.next : from.previous
      const found = id ? neighbourOf(await readPage(id)) : null
      if (!current()) return
      if (found) beside = { ...beside, [side]: [...beside[side], found] }
      else besideEnd[side] = true
    } catch {
      if (current()) retryAt[side] = Date.now() + RETRY_MS
    } finally {
      if (run === besideRun) besideBusy[side] = false
    }
  }
  // A page beside whose photograph fails ends its side there; a page asked for meanwhile is dropped.
  function dropBeside(side, index) {
    beside = { ...beside, [side]: beside[side].slice(0, index) }
    besideEnd[side] = true
    sideRun[side] += 1
  }
  function limitPan(next) {
    const bounds = wholePage ? { x: span.x0, y: wholePage.y, w: span.x1 - span.x0, h: wholePage.h } : data.context_box
    const center = { x: frame.x + frame.w / 2, y: frame.y + frame.h / 2 }
    // Keep some photograph in reach at an edge; reset always returns to the reviewed crop.
    const edge = 32
    return {
      x: Math.max(edge - size.width / 2 + (center.x - bounds.x - bounds.w) * scale,
        Math.min(size.width / 2 - edge + (center.x - bounds.x) * scale, next.x)),
      y: Math.max(edge - size.height / 2 + (center.y - bounds.y - bounds.h) * scale,
        Math.min(size.height / 2 - edge + (center.y - bounds.y) * scale, next.y)),
    }
  }
  // A point of the view, from an event's place on the screen.
  function at(event) {
    const rect = viewport.getBoundingClientRect()
    return { x: event.clientX - rect.left, y: event.clientY - rect.top }
  }
  // Zoom by `factor` about `point` of the view (its centre by default), keeping the page under it.
  function magnify(factor, point = null, from = { zoom, pan }) {
    if (!ready || disabled || boxHeld) return
    expandPage = true
    const next = zoomAbout({ ...from, factor, point, size, min: leastZoom })
    zoom = next.zoom
    pan = limitPan(next.pan)
  }
  const midpoint = ([a, b]) => ({ x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 })
  const spread = ([a, b]) => Math.hypot(a.x - b.x, a.y - b.y)
  function down(event) {
    if (!ready || disabled || boxHeld || event.button !== 0 || event.target.closest('button, a')) return
    // A second finger on the view pinches: zoom follows the fingers' spread and pan their midpoint.
    if (pointer && !pinch && event.pointerType === 'touch' && touches.size === 1 && !touches.has(event.pointerId)) {
      event.preventDefault()
      touches.set(event.pointerId, at(event))
      viewport.setPointerCapture(event.pointerId)
      const points = [...touches.values()]
      pinch = { spread: Math.max(spread(points), 1), mid: midpoint(points), zoom, pan: { ...pan } }
      dragged = true
      return
    }
    if (pointer) return
    dragged = false
    expandPage = true
    event.preventDefault()
    viewport.focus({ preventScroll: true })
    // While editing, the box editor takes a drag on the box or its handles; anywhere else still pans.
    pointer = { id: event.pointerId, x: event.clientX, y: event.clientY, pan: { ...pan } }
    if (event.pointerType === 'touch') touches.set(event.pointerId, at(event))
    dragging = true
    viewport.setPointerCapture(event.pointerId)
  }
  function move(event) {
    if (touches.has(event.pointerId)) touches.set(event.pointerId, at(event))
    if (pinch && touches.has(event.pointerId)) {
      lastDragAt = event.timeStamp
      const points = [...touches.values()], mid = midpoint(points)
      magnify(spread(points) / pinch.spread, mid, {
        zoom: pinch.zoom,
        pan: { x: pinch.pan.x + mid.x - pinch.mid.x, y: pinch.pan.y + mid.y - pinch.mid.y },
      })
      return
    }
    if (!pointer || pointer.id !== event.pointerId) return
    if (Math.hypot(event.clientX - pointer.x, event.clientY - pointer.y) > 6) {
      dragged = true
      lastDragAt = event.timeStamp
    }
    pan = limitPan({ x: pointer.pan.x + event.clientX - pointer.x, y: pointer.pan.y + event.clientY - pointer.y })
  }
  function up(event) {
    if (!touches.has(event.pointerId) && (!pointer || pointer.id !== event.pointerId)) return
    if (dragged) lastDragAt = event.timeStamp
    if (viewport.hasPointerCapture(event.pointerId)) viewport.releasePointerCapture(event.pointerId)
    release(event.pointerId)
  }
  function release(id) {
    touches.delete(id)
    if (pinch) {
      // The finger left behind pans on from where the pinch left the page.
      pinch = null
      const [other, place] = [...touches][0] ?? []
      const rect = viewport.getBoundingClientRect()
      pointer = other === undefined ? null : { id: other, x: place.x + rect.left, y: place.y + rect.top, pan: { ...pan } }
      dragging = Boolean(pointer)
      return
    }
    if (pointer?.id !== id) return
    touches.clear()
    pointer = null; dragging = false
  }
  function lost(event) {
    if (touches.has(event.pointerId) || pointer?.id === event.pointerId) release(event.pointerId)
  }
  function dblclick(event) {
    if (!canOpenPageOnDoubleClick({
      disabled,
      editing,
      dragged,
      lastDragAt,
      now: event.timeStamp,
      pageHref: pageTarget?.href,
      interactiveTarget: Boolean(event.target?.closest?.('button, a')),
    })) return
    event.preventDefault()
    goto(pageTarget.href)
  }
  function keydown(event) {
    if (event.ctrlKey || event.metaKey || event.altKey) return
    const directions = { ArrowLeft: [1, 0], ArrowRight: [-1, 0], ArrowUp: [0, 1], ArrowDown: [0, -1] }
    // While editing, the arrows move the box a few screen pixels, and with Shift grow or shrink it from
    // its right and bottom; Enter or Escape leaves the editing.
    if (editing && (event.key === 'Escape' || event.key === 'Enter')) { event.preventDefault(); event.stopPropagation(); onexit?.(); return }
    if (editing && directions[event.key] && crop) {
      event.preventDefault(); event.stopPropagation()
      // A step is a few screen pixels, and never less than one page pixel, which is what a box is kept in.
      const page = data?.source_scale ?? [1, 1]
      onedit?.(nudged(crop, event, page.map(p => Math.max(3 / scale, p))), event.shiftKey ? 'resize' : 'move')
      return
    }
    // Consume viewer arrows even while loading, so they cannot advance the review queue.
    if (directions[event.key]) {
      event.preventDefault(); event.stopPropagation()
      if (ready && !disabled) {
        expandPage = true
        const [x, y] = directions[event.key], distance = event.shiftKey ? 96 : 32
        pan = limitPan({ x: pan.x + x * distance, y: pan.y + y * distance })
      }
    } else if (['Home', '+', '=', '-'].includes(event.key)) {
      event.preventDefault(); event.stopPropagation()
      if (event.key === 'Home') { if (!disabled) reset() }
      else magnify(event.key === '-' ? 1 / 1.25 : 1.25)
    }
    // Escape and Ctrl/Cmd+Enter keep their surrounding review actions.
  }
</script>

<div class="crop-viewer">
  <!-- This bounded image widget supplies arrow/Home/zoom keyboard controls alongside pointer panning. -->
  <!-- svelte-ignore a11y_no_noninteractive_tabindex, a11y_no_noninteractive_element_interactions -->
  <div class="crop-viewport" class:ready class:dragging bind:this={viewport} tabindex="0"
       data-crop-id={item?.id ?? undefined} data-glyph={menuChar || undefined} data-glyph-ids={menuIds || undefined}
       data-glyph-image={(detail ?? item)?.image || undefined}
       data-page-id={(detail ?? item)?.page_id ?? undefined}
       data-page-href={pageTarget?.href || undefined}
       data-page-image={menuPageImage || undefined}
       data-work={menuWork || undefined}
       role="application" aria-label={t('crop.viewer.label')} aria-describedby={editing ? describedby : undefined}
       aria-busy={loading} data-ready={ready} data-pan-x={pan.x} data-pan-y={pan.y} data-zoom={zoom}
       onpointerdown={down} onpointermove={move} onpointerup={up} onpointercancel={up}
       onlostpointercapture={lost} ondblclick={dblclick} onkeydown={keydown}>
    <!-- One crop image from the first paint: where the page will put it once the record is in, and by
         the same rule before then, so neither the record nor the page around it moves it. -->
    {#if !ready && item.image && !cropFailed}<Glyph {item} useWindow={false} class={known ? 'crop-early placed' : 'crop-early'} frame={early} eager
      alt={contextual ? '' : t('character.glyph.alt', { label: item.label })} draggable="false" onload={() => cropReady = true} onerror={() => cropFailed = true} />{/if}
    {#if contextual}
      <div class="crop-plane" style={`transform:${transform}`} aria-hidden="true">
        {#if fullPage && !fullFailed && fullPageSrc}<img class="page-photo" src={fullPageSrc} alt="" draggable="false" fetchpriority={outsideContext ? 'high' : 'low'}
          style={`width:${fullPageBounds?.w ?? pageSize.width}px;height:${fullPageBounds?.h ?? pageSize.height}px;visibility:${fullReady ? 'visible' : 'hidden'}`}
          onload={event => onPageLoad(event.currentTarget)}
          onerror={() => fullFailed = true}
          {@attach settledImg(onPageLoad, () => fullFailed = true)} />{/if}
        {#each ['left', 'right'] as side}{#each besideBoxes[side] as box, index (beside[side][index].id)}<img class="beside-photo" src={beside[side][index].src} alt="" draggable="false"
          style={`left:${box.x}px;top:${box.y}px;width:${box.w}px;height:${box.h}px`} onerror={() => dropBeside(side, index)} />{/each}{/each}
        {#if tiles}{#each drawnTiles as n (n)}<img class="context-tile" src={`${tiles.src}/${n}.webp`} alt="" draggable="false" fetchpriority="high" style={tileStyle(n)}
          onload={() => onTile(n)} onerror={() => contextFailed = true} {@attach settledImg(() => onTile(n), () => contextFailed = true)} />{/each}
        {:else if showContext}<img class="context-photo" src={data.context_image} alt="" draggable="false" fetchpriority="high"
          style={`left:${data.context_box.x}px;top:${data.context_box.y}px;width:${data.context_box.w}px;height:${data.context_box.h}px;visibility:${contextReady ? 'visible' : 'hidden'}`}
          onload={event => onContextLoad(event.currentTarget)} onerror={() => contextFailed = true}
          {@attach settledImg(onContextLoad, () => contextFailed = true)} />{/if}
        {#if cut && data?.crop_box && cropDetailSrc && !cropDetailFailed}<img class="crop-detail" src={cropDetailSrc} alt="" draggable="false"
          style={`left:${cut.x}px;top:${cut.y}px;width:${cut.w}px;height:${cut.h}px;${cropClip ? `clip-path:${cropClip};` : ''}visibility:${cropSharper ? 'visible' : 'hidden'}`}
          onload={event => onCropDetailLoad(event.currentTarget)} onerror={() => cropDetailFailed = true}
          {@attach settledImg(onCropDetailLoad, () => cropDetailFailed = true)} />{/if}
      </div>
      {#if ready}
        <svg class="context-shade" viewBox={`0 0 ${size.width} ${size.height}`} preserveAspectRatio="none" aria-hidden="true"><path d={shadePath} fill-rule="evenodd" />{#each run as box}<rect class="run-outline" x={origin.x + box.x * scale} y={origin.y + box.y * scale} width={box.w * scale} height={box.h * scale} />{/each}</svg>
        {#if editing}<BoxEditor bind:held={boxHeld} box={crop} {scale} {origin} {disabled} onedit={(box, mode) => onedit?.(box, mode)}
          onstart={() => { expandPage = true; viewport.focus({ preventScroll: true }) }} />
        {:else}<span class="crop-mask" style={mask} aria-hidden="true"></span>{/if}
      {/if}
    {/if}
    {#if !loading && !ready && (detailFailed || !contextual || (contextFailed && (!fullPage || fullFailed)))}<span class="crop-only" class:beside-page={pageTarget}>{t('crop.only')}</span>{/if}
    <!-- Leaving for the page would drop a box being drawn, so the link waits for the drawing to end. -->
    {#if pageTarget && !editing}<div class="crop-tools crop-page"><a href={pageTarget.href} draggable="false" aria-disabled={disabled || undefined}
      onclick={event => { if (disabled) event.preventDefault() }} aria-label={t('crop.wholePage')} title={t('crop.wholePage')}><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 3h8l4 4v14H6z M14 3v4h4"/><rect x="9" y="11" width="4" height="4"/></svg></a></div>{/if}
    <div class="crop-tools" aria-label={t('crop.tools.label')}>
      <button type="button" class="zoom-out" aria-label={t('crop.zoomOut')} title={t('crop.zoomOut')} disabled={disabled || !ready || zoom <= leastZoom} onclick={() => magnify(1 / 1.25)}>−</button>
      <button type="button" class="reset-crop" aria-label={t('crop.returnToCrop')} title={t('crop.returnToCrop.title')} disabled={disabled || !ready} onclick={reset}><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M8 4H4v4m12-4h4v4M4 16v4h4m12-4v4h-4M9 9h6v6H9z"/></svg></button>
      <button type="button" class="zoom-in" aria-label={t('crop.zoomIn')} title={t('crop.zoomIn')} disabled={disabled || !ready || zoom >= ZOOM_MAX} onclick={() => magnify(1.25)}>+</button>
    </div>
  </div>
  {#if data?.text?.trim()}<div class="context-text"><span>{t('crop.transcription')}</span><p lang="ja">{#if read}{#each read as part}{#if part.value}<ReadingRuby value={part.value} />{:else}{part.text}{/if}{/each}{:else}{data.text}{/if}</p></div>{/if}
</div>

<style>
  .crop-viewer{width:100%;min-width:0}
  /* Keep the scan canvas, shade and crop mask independent of the UI scheme. */
  .crop-viewport{height:380px;position:relative;container-type:size;overflow:clip;border-radius:12px;background:light-dark(#ebe8e3, #ebe8e3);isolation:isolate;touch-action:none;outline-offset:4px;user-select:none}
  .crop-viewport.ready{cursor:grab}
  .crop-viewport.dragging{cursor:grabbing}
  .crop-viewport:focus-visible{outline:2px solid var(--accent)}
  .crop-plane{position:absolute;left:0;top:0;transform-origin:0 0;pointer-events:none}
  .crop-plane img{position:absolute;display:block;max-width:none;max-height:none;object-fit:fill;filter:none;pointer-events:none}
  .page-photo{left:0;top:0}
  .context-shade{position:absolute;inset:0;width:100%;height:100%;pointer-events:none;fill:light-dark(rgb(24 20 17 / 42%), rgb(24 20 17 / 42%))}
  .run-outline{fill:none;stroke:light-dark(#cfc8ff, #cfc8ff);stroke-width:2}
  .crop-mask{position:absolute;pointer-events:none;box-shadow:0 0 12px 3px light-dark(rgb(24 20 17 / 24%), rgb(24 20 17 / 24%))}
  /* The framing rule: centred, its longer side 34% of the view's shorter one. */
  .crop-viewport :global(.crop-early){position:absolute;left:50%;top:50%;width:min(34cqw,34cqh);height:min(34cqw,34cqh);translate:-50% -50%;max-width:none;max-height:none;filter:none;pointer-events:none}
  /* Placed, the crop's box is its rectangle on the page, and the image sits inside at its cut bounds. */
  .crop-viewport :global(.crop-early.placed){-webkit-mask:none;mask:none;overflow:hidden}
  .crop-viewport :global(.crop-early.placed img){position:absolute;left:var(--crop-left,0);top:var(--crop-top,0);width:var(--crop-width,100%);height:var(--crop-height,100%);max-width:none;max-height:none;object-fit:fill}
  .crop-tools{position:absolute;right:12px;bottom:12px;display:flex;gap:2px;background:light-dark(rgb(255 255 255 / 94%), rgb(27 27 31 / 94%));padding:3px;border-radius:8px;box-shadow:0 2px 12px light-dark(rgb(0 0 0 / 12%), rgb(0 0 0 / 40%));cursor:default}
  .crop-page{right:auto;left:12px}
  .crop-tools :is(button,a){display:flex;align-items:center;justify-content:center;width:32px;height:32px;padding:0;border:0;border-radius:5px;background:transparent;font-size:22px;color:var(--ink);cursor:pointer}
  .crop-tools :is(button:enabled,a):hover{background:var(--accent-light)}
  .crop-tools :is(button:disabled,a[aria-disabled]){opacity:.35;cursor:default}
  .crop-tools a[aria-disabled]:hover{background:transparent}
  .crop-tools svg{width:18px;height:18px;fill:none;stroke:currentColor;stroke-width:1.5}
  .crop-only{position:absolute;left:12px;bottom:18px;font-size:11px;color:var(--muted);background:light-dark(rgb(255 255 255 / 90%), rgb(27 27 31 / 90%));padding:4px 7px;border-radius:4px}
  .crop-only.beside-page{left:62px}
  .context-text{margin-top:10px;text-align:left;font-size:11px;color:var(--muted)}
  .context-text p{font-size:15px;line-height:1.8;max-height:7em;overflow:auto;overflow-wrap:anywhere;margin:4px 0 0;color:var(--ink)}
  @media(max-width:760px){.crop-viewport{height:300px}}
</style>
