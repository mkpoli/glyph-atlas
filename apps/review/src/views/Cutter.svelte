<script>
  // Cut a book in the browser: the reader opens pictures or a PDF, boxes the characters and takes them away as
  // a ZIP. No page is sent anywhere.
  import { onMount, tick, untrack } from 'svelte'
  import { beforeNavigate, goto } from '$app/navigation'
  import Seo from '../components/Seo.svelte'
  import Switch from '../components/Switch.svelte'
  import BoxEditor, { nudged } from '../components/BoxEditor.svelte'
  import FormText from '../components/FormText.svelte'
  import { isDescription } from '../lib/ids.js'
  import { clampPageBox, movePageBox } from '../lib/pageBatchEdit.js'
  import { wheelFactor } from '../lib/cropBox.js'
  import { findCharacters, pageAreas, stop } from '../lib/cutter/client.js'
  import { closeBooks, droppedFiles, pagesOf } from '../lib/cutter/sources.js'
  import { beside, divide, insert, join, makeUnit, sorted, unitsOf } from '../lib/cutter/boxes.js'
  import { forget, hold, keeper, keptBooks, reopen } from '../lib/cutter/store.js'
  import { bring, few, MOST, onText, whole } from '../lib/cutter/view.js'
  import { FIRST_LINE, SAMPLE, samplePage } from '../lib/cutter/sample.js'
  import { delocalize, t, formatDate, formatNumber } from '../lib/i18n.svelte.js'

  const MIN_BOX = 6

  // -- the pages -------------------------------------------------------------------------------------

  let pages = $state.raw([]), at = $state(0), refused = $state([]), opening = $state(false), dragOver = $state(false)
  let filePicker = $state(null), folderPicker = $state(null)
  // Bumped after each change to a page record; the records themselves stay plain, a long book holds many.
  let rev = $state(0)
  // A copy, new after each change, so that whatever shows the page follows it; changes go to `pages[at]`.
  const page = $derived((rev, pages[at] ? { ...pages[at] } : null))
  const units = $derived(page?.units ?? [])
  const boxed = $derived((rev, pages.filter(p => p.units.length).length))

  async function add(found, first = pages.length, fresh = true) {
    pages = [...pages, ...found.map(p => ({ units: [], width: 0, height: 0, ...p, past: [], areas: [] }))]
    if (fresh) for (const record of pages.slice(first)) changed(record, false)
    await tick(); await show(first)
  }
  async function open(given) {
    if (opening) return
    opening = true; refused = []
    try {
      const files = await given
      if (!files.length) return
      const found = await pagesOf(files)
      if (gone) { closeBooks(); return }
      refused = found.refused
      if (found.pages.length) await add(found.pages)
    } finally { opening = false }
  }
  function dropped(event) {
    event.preventDefault(); dragOver = false
    open(droppedFiles(event.dataTransfer))
  }

  let sheet = $state(null), shown = 0, going = $state(0), drawn = $state(0), unreadable = $state(false)
  async function show(next) {
    const record = pages[next]
    if (!record) return
    going = next; unreadable = false
    const ticket = ++shown
    try {
      const bitmap = await record.open()
      if (ticket !== shown) { bitmap.close(); return }
      // The page before stays, with its own boxes, until this one can be drawn.
      leave(next); record.width = bitmap.width; record.height = bitmap.height; rev++
      await tick()
      if (!sheet) { bitmap.close(); return }
      sheet.width = bitmap.width; sheet.height = bitmap.height
      sheet.getContext('2d').drawImage(bitmap, 0, 0); drawn++
      place()
      if (!few(record.units) || record.areas.length) { bitmap.close(); return }
      record.areas = (await pageAreas(bitmap).catch(() => [])).map(([x, y, w, h]) => ({ x, y, w, h })); rev++
      if (ticket === shown && !moved && !chosen.length) place()
    } catch { if (ticket === shown) { leave(next); record.width = 0; unreadable = true; rev++ } }
  }

  function leave(next) { commit(); if (at !== next) { at = next; bookChanged = true; keep() } chosen = []; adding = false; drag = null; draft = null }

  // -- the boxes -------------------------------------------------------------------------------------

  let chosen = $state([]), adding = $state(false), several = $state(false), rtl = $state(true)
  // Each edit has its number; this browser or a ZIP holds the work up to `kept`.
  let edits = $state(0), kept = $state(0)
  const one = $derived(chosen.length === 1 ? units.find(unit => unit.id === chosen[0]) ?? null : null)
  const index = $derived(one ? units.indexOf(one) : -1)

  /** Keeps the page's boxes as they were, for undo, then sets the new ones. */
  function set(next, { step = true } = {}) {
    const record = pages[at]
    if (step) record.past = [...record.past.slice(-99), record.units]
    record.units = next; changed(record)
  }
  function undo() {
    const record = pages[at]
    if (!record?.past.length) return
    // Found boxes taken away can be found again.
    if (record.units === record.added) record.found = false
    record.units = record.past.at(-1); record.past = record.past.slice(0, -1); chosen = []; changed(record)
  }
  const patch = (id, change, options) => set(units.map(unit => unit.id === id ? { ...unit, ...change } : unit), options)
  function choose(id) {
    chosen = [id]
    const unit = pages[at].units.find(u => u.id === id)
    // On a phone the frame is lower while the chosen character stands under it.
    if (unit) tick().then(() => { if (stage) view = bring(frame(), view, unit.box) })
  }
  function pick(id, more) { if (more) chosen = chosen.includes(id) ? chosen.filter(c => c !== id) : [...chosen, id]; else choose(id) }
  function joinChosen() { const { units: next, made } = join(units, chosen); if (made) { set(next); choose(made.id) } }
  function divideChosen() { const { units: next, made } = divide(units, chosen[0], rtl); if (made.length) { set(next); choose(made[0].id) } }
  function removeChosen() { if (chosen.length) { set(units.filter(unit => !chosen.includes(unit.id))); chosen = [] } }
  function moveTo(to) {
    if (!one || to < 0 || to >= units.length) return
    const rest = units.filter(unit => unit !== one)
    set([...rest.slice(0, to), one, ...rest.slice(to)])
  }
  function turn(next) {
    rtl = next; bookChanged = true
    for (const record of pages) if (record.units.length) { record.past = [...record.past.slice(-99), record.units]; record.units = sorted(record.units, next); changed(record) }
    keep()
  }

  const TRAINED_ON = { text: '『日本古典籍くずし字データセット』（CODH）・AncientDoc・開源古籍 · CC BY-SA 4.0', href: 'https://github.com/mkpoli/glyph-atlas/blob/main/docs/licensing.md#character-finder' }
  // `finding` counts the pages: `{ done, total }`. The page in view is looked at on each press, others once.
  let finding = $state.raw(null), halt = $state(false), unfound = $state(''), heard = $state('')
  async function find() {
    if (finding) { halt = true; return }
    commit(); halt = false; unfound = ''; heard = ''
    const [first, ...rest] = [...pages.slice(at), ...pages.slice(0, at)], waiting = [first, ...rest.filter(p => !p.found)]
    finding = { done: 0, total: waiting.length }
    try {
      for (const record of waiting) {
        if (halt || gone) break
        try { await findOn(record) } catch { if (!gone) unfound = record.source.split('/').pop() }
        finding = { done: finding.done + 1, total: waiting.length }
      }
    } finally { finding = null }
  }
  async function findOn(record) {
    const bitmap = await record.open()
    if (gone) { bitmap.close(); return }
    record.width ||= bitmap.width; record.height ||= bitmap.height
    const found = unitsOf(await findCharacters(bitmap))
    if (gone) return
    const next = beside(record.units, found, rtl), added = next.length - record.units.length
    if (added) { record.past = [...record.past.slice(-99), record.units]; record.units = record.added = next }
    record.found = true; changed(record, added > 0)
    if (record !== pages[at]) return
    heard = next.length ? t('pages.boxes.count', { count: next.length }) : t('cutter.find.none')
    if (!moved && !chosen.length && !adding) place()
  }

  let editing = false, held = $state(false)
  $effect(() => { if (!held) editing = false })
  function edited(box, mode) {
    commit()
    const next = mode === 'move' ? movePageBox(one.box, box.x - one.box.x, box.y - one.box.y, page.width, page.height) : clampPageBox(box, page.width, page.height)
    patch(one.id, { box: next, kind: 'drawn', probability: null }, { step: !editing }); editing = held
  }
  /** Enter keeps the character and goes to the next box, so a page is named without the mouse. */
  function named(event) {
    if (event.key !== 'Enter' || event.isComposing) return
    event.preventDefault()
    const next = units[index + 1]
    name(event.currentTarget.value)
    if (next) { choose(next.id); tick().then(() => field?.select()) }
  }
  /** Takes what stands in the field, which a drag on the page would otherwise lose. */
  function commit() { if (field && one) name(field.value) }
  function name(value) { const text = value.trim(); if (one && text !== one.text) patch(one.id, { text }) }

  // The field follows the chosen box, also when two boxes in turn hold the same text.
  let field = $state(null)
  $effect(() => { if (field) field.value = one?.text ?? '' })

  /** The chosen character, large, with a little of what stands around it. */
  let portrait = $state(null)
  $effect(() => {
    drawn
    if (!portrait || !one || !sheet) return
    const { x, y, w, h } = one.box, side = Math.max(w, h) * 1.25, context = portrait.getContext('2d')
    context.fillStyle = '#fff'; context.fillRect(0, 0, portrait.width, portrait.height)
    context.imageSmoothingQuality = 'high'
    context.drawImage(sheet, x + (w - side) / 2, y + (h - side) / 2, side, side, 0, 0, portrait.width, portrait.height)
  })

  // -- the view --------------------------------------------------------------------------------------

  let stage = $state(null), view = $state.raw({ scale: 1, x: 0, y: 0 }), moved = false, drag = null, draft = $state(null)
  const touches = new Map()
  let pinch = null
  const frame = () => ({ w: stage.clientWidth, h: stage.clientHeight })

  function place(all = false) {
    if (!stage || !page?.width) return
    view = all ? whole(frame(), page) : onText(frame(), page, { boxes: page.units.map(unit => unit.box), areas: page.areas, rtl })
    moved = all
  }
  function zoom(factor, x = stage.clientWidth / 2, y = stage.clientHeight / 2) {
    const least = whole(frame(), page).scale / 2, scale = Math.min(MOST, Math.max(least, view.scale * factor))
    view = { scale, x: x - (x - view.x) * scale / view.scale, y: y - (y - view.y) * scale / view.scale }; moved = true
  }
  function wheel(event) {
    event.preventDefault()
    const { left, top } = stage.getBoundingClientRect()
    zoom(wheelFactor(event), event.clientX - left, event.clientY - top)
  }
  const point = event => {
    const { left, top } = stage.getBoundingClientRect()
    return { x: Math.min(page.width, Math.max(0, (event.clientX - left - view.x) / view.scale)), y: Math.min(page.height, Math.max(0, (event.clientY - top - view.y) / view.scale)) }
  }
  const between = (a, b) => ({ x: Math.round(Math.min(a.x, b.x)), y: Math.round(Math.min(a.y, b.y)), w: Math.round(Math.abs(a.x - b.x)), h: Math.round(Math.abs(a.y - b.y)) })
  const spread = () => {
    const [a, b] = [...touches.values()], { left, top } = stage.getBoundingClientRect()
    return { far: Math.hypot(a.x - b.x, a.y - b.y), x: (a.x + b.x) / 2 - left, y: (a.y + b.y) / 2 - top }
  }
  function down(event) {
    // A box under the first finger keeps the page still.
    if (event.button !== 0 || !page?.width || held) return
    stage.setPointerCapture(event.pointerId)
    stage.focus({ preventScroll: true })
    touches.set(event.pointerId, { x: event.clientX, y: event.clientY })
    if (touches.size === 2) { drag = null; draft = null; pinch = spread(); return }
    if (adding) { drag = { pointer: event.pointerId, from: point(event) }; draft = between(drag.from, drag.from) }
    else drag = { pointer: event.pointerId, x: event.clientX, y: event.clientY, view, id: event.target?.dataset?.unit, more: event.shiftKey || event.ctrlKey || event.metaKey, moved: false }
  }
  function move(event) {
    if (touches.has(event.pointerId)) touches.set(event.pointerId, { x: event.clientX, y: event.clientY })
    if (pinch && touches.size === 2) {
      const now = spread()
      view = { ...view, x: view.x + now.x - pinch.x, y: view.y + now.y - pinch.y }
      zoom(now.far / pinch.far, now.x, now.y); pinch = now
      return
    }
    if (drag?.pointer !== event.pointerId) return
    if (drag.from) { draft = between(drag.from, point(event)); return }
    const dx = event.clientX - drag.x, dy = event.clientY - drag.y
    if (Math.abs(dx) + Math.abs(dy) > 4) drag.moved = moved = true
    if (drag.moved) view = { ...drag.view, x: drag.view.x + dx, y: drag.view.y + dy }
  }
  function up(event) {
    touches.delete(event.pointerId)
    if (pinch) { if (!touches.size) pinch = null; return }
    if (drag?.pointer !== event.pointerId) return
    const done = drag; drag = null
    if (done.from) {
      const box = draft; draft = null
      if (!box || box.w < MIN_BOX || box.h < MIN_BOX) return
      put(box)
    } else if (!done.moved) { if (done.id) pick(done.id, done.more || several); else chosen = [] }
  }
  function put(box) {
    const unit = makeUnit(clampPageBox(box, page.width, page.height))
    set(insert(units, unit, rtl)); chosen = [unit.id]; adding = false
  }
  /** Without a pointer a box is put in the middle of the view; the arrow keys then move and size it. */
  function putInMiddle() {
    const side = Math.max(MIN_BOX, Math.round(64 / view.scale)), { w, h } = frame()
    put({ x: Math.round((w / 2 - view.x) / view.scale - side / 2), y: Math.round((h / 2 - view.y) / view.scale - side / 2), w: side, h: side })
  }
  function toggleAdding() { adding = !adding; if (adding) stage?.focus({ preventScroll: true }) }
  function step(by) {
    if (!units.length) return
    choose(units[one ? Math.min(units.length - 1, Math.max(0, index + by)) : by > 0 ? 0 : units.length - 1].id)
  }
  function lost(event) { touches.delete(event.pointerId); drag = null; draft = null; pinch = null }

  function keys(event) {
    if (!page || event.target.closest?.('input,textarea,select,dialog,[contenteditable="true"]')) return
    const key = event.key.toLowerCase(), command = event.ctrlKey || event.metaKey
    if (command) { if (key === 'z' && !event.shiftKey) { event.preventDefault(); undo() } return }
    if (event.altKey) return
    const box = one && nudged(one.box, event, [1, 1])
    if (box) edited(box, event.shiftKey ? 'resize' : 'move')
    else if (key === 'f') { if (!event.repeat) find() }
    else if (key === 'a') toggleAdding()
    else if (key === 'enter' && adding && event.target === stage) putInMiddle()
    else if (key === 'n') step(1)
    else if (key === 'p') step(-1)
    else if (key === 'm' && chosen.length > 1) joinChosen()
    else if (key === 's' && one) divideChosen()
    else if ((key === 'delete' || key === 'backspace') && chosen.length) removeChosen()
    else if (key === 'escape') { if (adding) { adding = false; drag = null; draft = null } else chosen = [] }
    else if (key === 'pagedown') show(going + 1)
    else if (key === 'pageup') show(going - 1)
    else if (key === '+' || key === '=') zoom(1.25)
    else if (key === '-') zoom(.8)
    else if (key === '0') place(!moved)
    else return
    event.preventDefault()
  }

  $effect(() => {
    const element = stage
    if (!element) return
    element.addEventListener('wheel', wheel, { passive: false })
    const observer = new ResizeObserver(() => untrack(() => { if (!moved && !chosen.length) place() }))
    observer.observe(element)
    return () => { element.removeEventListener('wheel', wheel); observer.disconnect() }
  })

  // -- the kept books ---------------------------------------------------------------------------------

  let books = $state.raw([]), busyBook = $state(null), removing = $state(null), removal = $state(null)
  let keepFailed = $state(false), write = null, release = null, writing = null, bookChanged = false, failedAt = 0
  /** Milliseconds before a failed write is tried again: each try copies the files that are not yet kept. */
  const AGAIN = 30_000
  const unwritten = new Set()

  /** Notes that a page is no longer as it was written. An edit is work that would be lost. */
  function changed(record, edit = true) { if (edit) edits++; unwritten.add(record); rev++; keep() }
  /** Writes what has changed. A sample page is kept once somebody works on it. */
  function keep() {
    if (gone || keepFailed && Date.now() - failedAt < AGAIN || writing || !unwritten.size && !(write && bookChanged)) return
    if (!write && !edits && !pages.some(p => p.origin instanceof Blob)) return
    writing = writeAll().finally(() => { writing = null; keep() })
  }
  async function writeAll() {
    let some = []
    const turned = bookChanged
    try {
      if (!write) { const id = crypto.randomUUID(); release = await hold(id); write = keeper(id) }
      const upTo = edits
      some = [...unwritten]
      unwritten.clear(); bookChanged = false
      await write(pages, some, { rtl, at })
      kept = Math.max(kept, upTo); keepFailed = false
    } catch { for (const record of some) unwritten.add(record); bookChanged ||= turned; keepFailed = true; failedAt = Date.now() }
  }
  async function written() { while (writing) await writing }
  /** The last try before the page is left, also right after a failed one. */
  async function settled() { await written(); if (keepFailed) { failedAt = 0; keep(); await written() } }

  const listBooks = () => keptBooks().catch(() => []).then(found => books = found)
  async function resume(book) {
    if (opening) return
    const from = document.activeElement
    opening = true; busyBook = null; refused = []
    let free = null
    try {
      free = await hold(book.id)
      if (!free) { busyBook = book.id; return }
      const again = await reopen(book.id)
      if (gone) { closeBooks(); free(); return }
      if (!again.pages.length) throw new Error('no pages')
      write = again.write; release = free; rtl = book.rtl
      at = Math.min(book.at, again.pages.length - 1)
      await add(again.pages, at, false)
      document.querySelector('.cutter .stage')?.focus()
    } catch { if (!write) { free?.(); closeBooks() } refused = [book.name] }
    finally { opening = false; if (!pages.length && !gone) { await tick(); from?.focus() } }
  }
  function askRemoval(book) { removing = book; removal.showModal() }
  async function remove() {
    const { id } = removing
    removal.close(); busyBook = null
    const free = await hold(id).catch(() => null)
    if (!free) { busyBook = id; return }
    await forget(id).catch(() => {}); free(); await listBooks(); await tick()
    document.querySelector('.cutter .book, .cutter .drop button')?.focus()
  }
  /** Back to the list of books. A new start of the page also frees what this book held in memory. */
  async function close() {
    commit(); await settled()
    if (edits === kept) location.reload(); else ask({ reload: true })
  }

  // -- the ZIP ---------------------------------------------------------------------------------------

  let zipping = $state(null), zipFailed = $state(false)
  async function save() {
    zipping = { done: 0, total: boxed }; zipFailed = false
    try {
      const { bookZip } = await import('../lib/cutter/export.js')
      commit()
      const upTo = edits
      const blob = await bookZip(pages, { rtl, onprogress: (done, total) => zipping = { done, total } })
      const link = Object.assign(document.createElement('a'), { href: URL.createObjectURL(blob), download: 'crops.zip' })
      link.click()
      setTimeout(() => URL.revokeObjectURL(link.href), 60_000)
      kept = Math.max(kept, upTo)
    } catch { zipFailed = true }
    finally { zipping = null }
  }

  // Leaving the page loses the boxes, so it is asked first; the browser asks when the tab closes.
  let asking = $state(null), dialog = $state(null), gone = false, leaving = false
  beforeNavigate(async navigation => {
    commit()
    const to = navigation.to?.url
    if (to && delocalize(to.pathname).path === delocalize(location.pathname).path) return
    if (navigation.willUnload) { if (edits !== kept) navigation.cancel(); return }
    if (leaving || edits === kept && !writing && !keepFailed) return
    navigation.cancel()
    const way = { to, back: navigation.type === 'popstate' ? navigation.delta : 0 }
    // The last change may still be on its way into the store.
    await settled()
    if (gone) return
    if (edits === kept) depart(way); else ask(way)
  })
  function ask(way) { asking = way; if (!dialog.open) dialog.showModal() }
  function discard() { const way = asking; kept = edits; unwritten.clear(); dialog.close(); depart(way) }
  function depart({ to, back, reload }) {
    leaving = halt = true
    if (reload) location.reload()
    else if (back) history.go(back); else goto(to)
  }

  onMount(() => {
    listBooks()
    // What was still waiting behind the last write is written before the book is let go.
    return () => { gone = true; written().then(() => write && unwritten.size ? writeAll() : null).then(() => release?.()); stop(); closeBooks() }
  })
  const chooseFiles = event => { const files = [...event.currentTarget.files]; event.currentTarget.value = ''; open(files) }
  const numbered = (p, n) => p.number > 1 || pages[n + 1]?.origin === p.origin
</script>

<Seo title={t('cutter.title')} description={t('cutter.description')} index={false} />
<svelte:window onkeydown={keys} />

<dialog class="leave" bind:this={dialog} aria-labelledby="cutter-leave" onclose={() => asking = null}>
  <h2 id="cutter-leave">{t('style.unsaved')}</h2>
  <div class="row">
    <button type="button" class="ga-button ga-button--primary" onclick={() => { dialog.close(); save() }} disabled={!boxed || !!zipping}>{t('cutter.zip')}</button>
    <button type="button" class="ga-button" onclick={discard}>{t('pages.batch.discard')}</button>
    <button type="button" class="ga-button" onclick={() => dialog.close()}>{t('common.cancel')}</button>
  </div>
</dialog>

<dialog class="leave" bind:this={removal} aria-labelledby="cutter-remove" onclose={() => removing = null}>
  <h2 id="cutter-remove">{removing ? t('cutter.kept.remove', { name: removing.name }) : ''}</h2>
  <div class="row">
    <button type="button" class="ga-button ga-button--primary" onclick={remove}>{t('pages.batch.delete')}</button>
    <!-- svelte-ignore a11y_autofocus -->
    <button type="button" class="ga-button" autofocus onclick={() => removal.close()}>{t('common.cancel')}</button>
  </div>
</dialog>

<input class="visually-hidden" type="file" multiple accept="image/*,.pdf,application/pdf" bind:this={filePicker} tabindex="-1" aria-hidden="true" onchange={chooseFiles} />
<input class="visually-hidden" type="file" webkitdirectory bind:this={folderPicker} tabindex="-1" aria-hidden="true" onchange={chooseFiles} />

{#snippet credit(source)}<a class="credit" href={source.href} target="_blank" rel="noreferrer" lang="ja">{source.text}</a>{/snippet}

<!-- svelte-ignore a11y_no_static_element_interactions -->
<section class="cutter" class:over={dragOver} class:start={!pages.length} ondragover={event => { event.preventDefault(); dragOver = true }}
         ondragleave={event => { if (!event.currentTarget.contains(event.relatedTarget)) dragOver = false }} ondrop={dropped}>
  {#if !pages.length}
    <header><h1>{t('cutter.title')}</h1><p class="lead">{t('cutter.lead')}</p></header>
    {#if books.length}
      <section class="kept" aria-labelledby="cutter-kept">
        <h2 id="cutter-kept">{t('cutter.kept')}</h2>
        <ul>
          {#each books as book (book.id)}
            <li>
              <button type="button" class="book" disabled={opening} onclick={() => resume(book)}>
                <b>{book.name}</b>
                <span>{t('books.pages', { count: book.pages })} · {t('pages.boxes.count', { count: book.boxes })} · {formatDate(new Date(book.changed))}</span>
              </button>
              {#if busyBook === book.id}<span class="fault" role="alert">{t('cutter.kept.busy')}</span>{/if}
              <button type="button" class="ga-button" disabled={opening} aria-label="{t('pages.batch.delete')}: {book.name}" onclick={() => askRemoval(book)}>{t('pages.batch.delete')}</button>
            </li>
          {/each}
        </ul>
      </section>
    {/if}
    <div class="drop">
      <p>{opening ? t('common.loading') : t('cutter.drop')}</p>
      <div class="row">
        <button type="button" class="ga-button ga-button--primary" disabled={opening} onclick={() => filePicker.click()}>{t('cutter.files')}</button>
        <button type="button" class="ga-button folder" disabled={opening} onclick={() => folderPicker.click()}>{t('cutter.folder')}</button>
      </div>
      {#if refused.length}<p class="fault" role="alert">{t('cutter.refused', { names: refused.slice(0, 3).join(', ') })}</p>{/if}
    </div>
    <div class="sample">
      <button type="button" class="line" disabled={opening} onclick={() => add([samplePage()])}>
        <span class="tiles" aria-hidden="true">
          {#each FIRST_LINE as [x, y, w, h] (y)}
            {@const side = Math.max(w, h) * 1.15}
            <span style="background-image:url({SAMPLE.picture});background-size:{SAMPLE.width / side * 100}% auto;background-position:{(x + (w - side) / 2) / (SAMPLE.width - side) * 100}% {(y + (h - side) / 2) / (SAMPLE.height - side) * 100}%"></span>
          {/each}
        </span>
        <span class="try">{t('cutter.sample')}</span>
      </button>
      {@render credit(SAMPLE.credit)}
    </div>
  {:else}
    <header class="head">
      <h1>{t('cutter.title')}</h1>
      <Switch checked={rtl} onchange={turn}>{t('cutter.rtl')}</Switch>
      <div class="zoom">
        <button type="button" aria-label={t('pages.zoom.out')} onclick={() => zoom(.8)}>−</button>
        <button type="button" aria-label={t('pages.zoom.fit')} onclick={() => place(!moved)}>{Math.round(view.scale * 100)}%</button>
        <button type="button" aria-label={t('pages.zoom.in')} onclick={() => zoom(1.25)}>+</button>
      </div>
      <button type="button" class="ga-button" onclick={close}>{t('common.close')}</button>
      <button type="button" class="ga-button ga-button--primary" disabled={!boxed || !!zipping} onclick={save}>
        {zipping ? t('cutter.zip.making', { done: formatNumber(zipping.done), total: formatNumber(zipping.total) }) : t('cutter.zip')}
      </button>
    </header>
    <div class="faults" role="alert">
      {#if keepFailed}<p class="fault">{t('cutter.kept.failed')}</p>{/if}
      {#if unfound}<p class="fault">{t('cutter.find.failed', { name: unfound })}</p>{/if}
      {#if zipFailed}<p class="fault">{t('cutter.zip.failed')}</p>{/if}
      {#if refused.length}<p class="fault">{t('cutter.refused', { names: refused.slice(0, 3).join(', ') })}</p>{/if}
    </div>
    <div class="desk" class:picked={!!one}>
      <nav class="pages" aria-label={t('cutter.pages')}>
        <ul>
          {#each pages as p, n (p)}
            <li><button type="button" class:current={n === going} aria-current={n === going ? 'page' : undefined} onclick={() => show(n)}>
              <span class="name">{p.source.split('/').pop()}{numbered(p, n) ? ` · ${formatNumber(p.number)}` : ''}</span><small>{(rev, p.units.length ? formatNumber(p.units.length) : '')}</small>
            </button></li>
          {/each}
        </ul>
        <button type="button" class="ga-button" disabled={opening} onclick={() => filePicker.click()}>{t('cutter.more')}</button>
      </nav>
      <!-- svelte-ignore a11y_no_noninteractive_tabindex, a11y_no_noninteractive_element_interactions -->
      <div class="stage" class:adding bind:this={stage} tabindex="0" role="application" aria-label={t('cutter.stage')} aria-keyshortcuts="A Enter N P M S Delete Control+Z"
           onpointerdown={down} onpointermove={move} onpointerup={up} onpointercancel={lost}>
        {#if page?.width}
          <div class="sheet" style="width:{page.width}px;height:{page.height}px;transform:translate({view.x}px,{view.y}px) scale({view.scale})">
            <canvas bind:this={sheet}></canvas>
            <svg viewBox="0 0 {page.width} {page.height}" aria-hidden="true">
              {#each units as unit (unit.id)}
                <rect data-unit={unit.id} class="unit" class:drawn={unit.kind === 'drawn'} class:chosen={chosen.includes(unit.id)}
                      x={unit.box.x} y={unit.box.y} width={unit.box.w} height={unit.box.h} vector-effect="non-scaling-stroke" />
              {/each}
              {#if draft}<rect class="draft" x={draft.x} y={draft.y} width={draft.w} height={draft.h} vector-effect="non-scaling-stroke" />{/if}
            </svg>
          </div>
          {#if one && !adding && !several}<BoxEditor box={one.box} scale={view.scale} origin={{ x: view.x, y: view.y }} onedit={edited} snug bind:held />{/if}
        {/if}
        {#if unreadable}<p class="status" role="alert">{t('cutter.unreadable')}</p>
        {:else if (rev, page?.found && !units.length)}<p class="status">{t('cutter.find.none')}</p>{/if}
      </div>
      <aside class="side">
        {#if one}
          <canvas class="portrait" width="480" height="480" bind:this={portrait} aria-hidden="true"></canvas>
          <div class="letter">
            <input class="ga-input" type="text" bind:this={field} aria-label={t('pages.batch.character')} placeholder={t('pages.batch.character')} autocomplete="off" enterkeyhint="next"
                   onkeydown={named} onchange={event => name(event.currentTarget.value)} />
            {#if isDescription(one.text)}<span class="drawn-form"><FormText text={one.text} /></span>{/if}
          </div>
          <div class="row order">
            <span role="status">{formatNumber(index + 1)} / {formatNumber(units.length)}</span>
            <button type="button" class="ga-button" aria-label={t('pages.order.moveUp')} disabled={index < 1} onclick={() => moveTo(index - 1)}>↑</button>
            <button type="button" class="ga-button" aria-label={t('pages.order.moveDown')} disabled={index >= units.length - 1} onclick={() => moveTo(index + 1)}>↓</button>
          </div>
        {/if}
        {#if page?.credit}{@render credit(page.credit)}{/if}
        {#if (rev, page?.found)}{@render credit(TRAINED_ON)}{/if}
      </aside>
    </div>
    <div class="tools">
      <button type="button" class="ga-button finder" class:on={finding} disabled={halt && !!finding} aria-keyshortcuts="F" onclick={find}>{#if finding}{t('cutter.find.stop')} <small>{formatNumber(finding.done)} / {formatNumber(finding.total)}</small>{:else}{t('cutter.find')} <kbd>F</kbd>{/if}</button>
      <span class="visually-hidden" role="status">{heard}</span>
      <button type="button" class="ga-button" class:on={adding} aria-pressed={adding} onclick={toggleAdding}>{adding ? t('pages.batch.adding') : t('pages.batch.add')} <kbd>A</kbd></button>
      <button type="button" class="ga-button touch" class:on={several} aria-pressed={several} onclick={() => several = !several}>{t('cutter.choose')}</button>
      <button type="button" class="ga-button" disabled={chosen.length < 2} onclick={joinChosen}>{t('cutter.join')} <kbd>M</kbd></button>
      <button type="button" class="ga-button" disabled={!one} onclick={divideChosen}>{t('cutter.divide')} <kbd>S</kbd></button>
      <button type="button" class="ga-button" disabled={!chosen.length} onclick={removeChosen}>{t('pages.batch.delete')} <kbd>Del</kbd></button>
      <button type="button" class="ga-button" disabled={!page?.past.length} onclick={undo}>{t('bulk.undo')}</button>
    </div>
  {/if}
</section>

<style>
  .cutter{display:grid;grid-template:"head" auto "tools" auto "faults" auto "desk" minmax(0,1fr) / minmax(0,1fr);height:calc(100dvh - 89px);padding:0 4.4vw 16px;font-size:13px}
  .cutter.start{display:flex;flex-direction:column;gap:20px;height:auto;padding-top:32px;padding-bottom:48px}
  .cutter.over .drop,.cutter.over .stage{border-color:var(--accent);background:var(--accent-light)}
  h1{margin:0;font-size:25px;font-weight:500;letter-spacing:-.7px}
  .lead{margin:6px 0 0;max-width:62ch;color:var(--muted);font-size:14px;line-height:1.6}
  .drop{display:grid;place-content:center;justify-items:center;gap:20px;min-height:260px;padding:32px 16px;border:1px dashed var(--line-strong);border-radius:14px;background:var(--surface);text-align:center}
  .drop p{margin:0;font-size:17px}
  .row{display:flex;flex-wrap:wrap;align-items:center;gap:8px}
  .fault{margin:0;padding-bottom:8px;color:var(--wrong);font-size:12px;overflow-wrap:anywhere}
  .drop .fault{padding:0;font-size:13px}
  .kept{display:grid;gap:8px}
  .kept h2{margin:0;font-size:13px;font-weight:500;color:var(--muted)}
  .kept ul{display:grid;margin:0;padding:0;border:1px solid var(--line);border-radius:14px;background:var(--surface);list-style:none;overflow:hidden}
  .kept li{display:flex;align-items:center;gap:12px;padding-right:12px}
  .kept li + li{border-top:1px solid var(--line)}
  .book{flex:1;min-width:0;display:grid;gap:4px;padding:12px 0 12px 16px;border:0;background:none;text-align:left}
  .book b{overflow:hidden;font-size:15px;font-weight:500;text-overflow:ellipsis;white-space:nowrap}
  .book span{color:var(--muted);font-size:12px}
  .kept .fault{padding:0}
  .book:hover b{color:var(--accent)}
  .book:focus-visible{outline-offset:-3px;border-radius:14px}
  .sample{display:grid;gap:8px;justify-items:start}
  .line{display:flex;align-items:center;gap:20px;width:100%;padding:12px 20px 12px 12px;border:1px solid var(--line);border-radius:14px;background:var(--surface);text-align:left}
  .line:hover{border-color:var(--accent)}
  .tiles{flex:1;min-width:0;display:flex;gap:6px;overflow:hidden}
  .tiles span{flex:1 1 0;max-width:72px;aspect-ratio:1;border-radius:5px;background-repeat:no-repeat;box-shadow:inset 0 0 0 1px light-dark(#c07c0055,#c07c0055)}
  .try{flex:none;color:var(--accent);font-weight:500}
  .credit{color:var(--muted);font-size:11px;line-height:1.5;text-underline-offset:2px}
  .head{grid-area:head;display:flex;flex-wrap:wrap;align-items:center;gap:8px 12px;padding:12px 0 8px}
  .head h1{flex:1;font-size:17px;letter-spacing:0}
  .faults{grid-area:faults}
  .tools{grid-area:tools;display:flex;flex-wrap:wrap;gap:8px;padding-bottom:12px}
  .head .ga-button,.tools .ga-button,.side .ga-button,.pages .ga-button{min-height:36px;font-size:12px}
  .tools .on{background:var(--accent-solid);border-color:var(--accent-solid);color:var(--on-color)}
  .touch{display:none}
  kbd{margin-left:4px;padding:1px 5px;border:1px solid currentColor;border-radius:3px;font:inherit;font-size:10px;opacity:.6}
  .zoom{display:flex}
  .zoom button{min-width:36px;min-height:36px;padding:7px 11px;border-radius:0;font-size:12px;font-variant-numeric:tabular-nums}
  .zoom button:first-child{border-radius:6px 0 0 6px}
  .zoom button:last-child{border-radius:0 6px 6px 0}
  .zoom button+button{margin-left:-1px}
  .desk{grid-area:desk;min-height:0;display:grid;grid-template-columns:200px minmax(0,1fr) 240px;gap:16px}
  .pages{display:flex;flex-direction:column;gap:8px;min-height:0}
  .pages ul{flex:1;min-height:0;overflow:auto;margin:0;padding:0;list-style:none;scrollbar-width:thin;scrollbar-color:var(--scrollbar) transparent}
  .pages li button{display:flex;align-items:center;gap:8px;width:100%;min-height:36px;padding:6px 8px;border:1px solid transparent;border-radius:6px;background:transparent;text-align:left;font-size:12px}
  .pages li button:hover{background:var(--surface-badge)}
  .pages li button.current{border-color:var(--accent);background:var(--accent-light)}
  .name{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
  .pages small{color:var(--muted);font-variant-numeric:tabular-nums}
  /* The boxes keep their colours in both schemes, since the scan under them does. */
  .stage{position:relative;overflow:hidden;min-height:0;border:1px solid var(--line);border-radius:8px;background:light-dark(#e7e7ea,#1d1d21);cursor:grab;touch-action:none;user-select:none;-webkit-user-select:none}
  .stage:focus-visible{outline:3px solid var(--focus-ring);outline-offset:2px}
  .stage.adding{cursor:crosshair}
  .sheet{position:absolute;left:0;top:0;transform-origin:0 0}
  .sheet canvas{display:block;width:100%;height:100%}
  .sheet svg{position:absolute;inset:0;width:100%;height:100%}
  .unit{fill:light-dark(#d0890014,#d0890014);stroke:light-dark(#c07c00,#c07c00);stroke-width:1.5;cursor:pointer}
  .unit.drawn{fill:light-dark(#0e8a7a1f,#0e8a7a1f);stroke:light-dark(#0e8a7a,#0e8a7a)}
  .unit.chosen{fill:light-dark(#6356e533,#6356e533);stroke:var(--accent-solid);stroke-width:2.5}
  .adding .unit{pointer-events:none}
  .draft{fill:light-dark(#6356e526,#6356e526);stroke:var(--accent-solid);stroke-width:2;stroke-dasharray:4 3}
  .leave{padding:24px;border:1px solid var(--line);border-radius:14px;background:var(--surface);color:var(--ink);box-shadow:0 30px 90px var(--shadow)}
  .leave::backdrop{background:var(--backdrop)}
  .leave h2{margin:0 0 20px;font-size:17px;font-weight:500}
  .finder small{margin-left:4px;font-size:11px;font-variant-numeric:tabular-nums}
  .status{position:absolute;left:12px;bottom:12px;margin:0;padding:6px 14px;border-radius:20px;background:var(--toast-surface);color:var(--on-color);font-size:12px}
  .side{display:flex;flex-direction:column;gap:12px;min-height:0;margin:-5px;padding:5px;overflow:auto;scrollbar-width:thin;scrollbar-color:var(--scrollbar) transparent}
  .portrait{width:100%;aspect-ratio:1;border:1px solid var(--line);border-radius:8px}
  .letter{display:flex;align-items:center;gap:8px}
  .letter .ga-input{flex:1;min-width:0;font-size:24px}
  .drawn-form{font-size:32px}
  .order{color:var(--muted);font-variant-numeric:tabular-nums}
  .order span{flex:1}
  @media(pointer:coarse){.touch{display:inline-flex}kbd{display:none}}
  @media(max-width:1000px){.desk{grid-template:"pages pages" auto "stage side" minmax(0,1fr) / minmax(0,1fr) 220px}.pages{grid-area:pages;flex-direction:row}.pages ul{display:flex}.pages li button{max-width:160px}}
  @media(max-width:700px){
    .cutter{grid-template:"head" auto "faults" auto "desk" auto "tools" auto / minmax(0,1fr);height:auto;padding:0 16px}
    .cutter.start{padding-top:20px}
    .folder,kbd{display:none}
    .touch{display:inline-flex}
    .head h1{flex:1 0 50%}
    .head .zoom{order:1;margin-left:auto}
    .head > :global(.ga-switch){order:1}
    .desk{grid-template:"pages" auto "stage" 58dvh "side" auto / minmax(0,1fr)}
    .desk.picked{grid-template-rows:auto max(240px,42dvh) auto}
    .side{display:grid;grid-template-columns:112px minmax(0,1fr);gap:8px 12px;overflow:visible}
    .portrait{grid-row:1 / 3}
    .side .credit{grid-column:1/-1}
    .line{flex-direction:column;align-items:stretch;gap:12px;padding:12px}
    .tiles{flex:none;gap:4px}
    .tools{position:sticky;bottom:0;z-index:2;display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:6px;margin:12px -16px 0;padding:8px 16px calc(8px + env(safe-area-inset-bottom));border-top:1px solid var(--line);background:var(--paper)}
    .tools .ga-button{min-height:44px;padding-inline:6px}
    .finder{grid-column:1 / -1}
  }
</style>
