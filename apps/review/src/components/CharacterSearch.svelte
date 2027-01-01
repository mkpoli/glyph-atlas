<script>
  import ScriptLegend from './ScriptLegend.svelte'
  // The search box and its candidate list: type what you see, pick the character. トモ is two code
  // points and one printed character (𪜈); ネ is a character the Meiji page prints as 𛄧. Choosing a
  // row is not a widening of a search — it is choosing which character to look at.
  //
  // Three things this box has to survive, because a Japanese keyboard does all three:
  // an IME composing とも (Enter commits the composition, it does not pick a candidate), a fast
  // typist whose earlier query answers after a later one, and a reader who clears the box and
  // expects the page behind it to come back.
  //
  // A page may give the box a `browse` snippet, shown while the box is empty and focused, and a
  // `token`: the grapheme that snippet chose, by its head, shown in the box until the reader removes it or types.
  // A page whose candidates open pages gives `groupOf`, the grapheme it holds a candidate's crops under: the
  // candidates then show as the grapheme cards the collection's browser shows, each leading to its grapheme's
  // page, and the characters it holds none of fold away beneath them in cards of their own.
  // A `lead` snippet is a row the page puts above the candidates while the list is open.
  import { onMount, tick } from 'svelte'
  import ReferenceGlyph from './ReferenceGlyph.svelte'
  import { graphemeLabel, labelParts } from '$worker/graphemeLabel.ts'
  import ScriptText from './ScriptText.svelte'
  import GraphemeCard from './GraphemeCard.svelte'
  import { suggest, countsLabel, ownLabel } from '../lib/layers.js'
  import { searchTags } from '../lib/irgCandidates.js'
  import { t } from '../lib/i18n.svelte.js'
  import { dedupeGraphemeItems } from '../lib/identity.js'
  import { compatibility, isSequence } from '$worker/representation.ts'
  import { idsCharacter } from '$worker/category.ts'

  let {
    value = $bindable(''),
    placeholder = t('search.placeholder'),
    label = t('search.label'),
    autofocus = false,
    onselect = () => {},
    oninput = () => {},
    onsubmit = null,
    compact = false,
    browse = null,
    token = '',
    tokenLabel = '',
    ontokenclear = () => {},
    groupOf = null,
    onform = () => {},
    // How many crops the page a row opens can list, where the page knows; undefined until it does, and
    // null where it never will.
    countOf = () => null,
    // Rows name the code point rather than the reading.
    codePoints = false,
    // A row can be dragged, as its character.
    draggable = false,
    // Show one candidate row per grapheme, collapsing variant forms (e.g. 総 and 總) into one choice.
    graphemes = false,
    // A page that searches by image gives `onimage`: the box then offers it, and an image dropped on or
    // pasted into the box goes to it.
    onimage = null,
    // A box that takes characters as typed (what a joined crop reads): Enter submits them to `onsubmit` at
    // once, and the rows wait for the arrows. Latin letters are a reading to search by: Enter on them takes
    // the first row, once the search answers, and never the letters. Backspace in the empty box goes to `onerase`.
    runs = false,
    onerase = null,
    lead = null,
    // A box that can file under a grapheme nobody has made yet gives `oncreate`: the list then ends in a
    // button that makes the typed character or description one, where no row is it already.
    oncreate = null,
    // When viewing a character page, `onaddtab` lets the user add another character as a tab via `+`.
    onaddtab = null,
    addTabMode = $bindable(false),
  } = $props()

  export function focus() {
    input?.focus()
  }

  const listId = `candidates-${Math.random().toString(36).slice(2, 9)}`
  let root = $state(null), input = $state(null), open = $state(false), active = $state(-1), items = $state([])
  const PAGE = 8, CEILING = 48   // the service answers up to 48 candidates for one query
  let limit = $state(PAGE)
  let loading = $state(false), failed = $state(false), answer = $state(null)
  let options = $state([]), closed = false, timer, generation = 0
  let pending = null, composing = false, quiet = false, list = $state(null)
  // Enter pressed in a run box while its search was still out: it acts once the answer lands.
  let entered = false
  const isRun = text => runs && Boolean(text.trim()) && !/[A-Za-z]/.test(text)
  // The list takes the side of the box with room for it: the box under a selection sits at the bottom
  // edge of the window, where a list below it would run off the page.
  let flipped = $state(false), room = $state(null), inlineRoom = $state(null), inlineStart = $state(0)
  const MIN_BELOW = 200   // less than this under the box shows too few rows to choose from

  // A card's other forms, offered under it (`more`): those its grapheme is written with that the card does
  // not list, as the candidate's grapheme names them, where that is the card's own grapheme (`of`). A seal
  // character's card of its own, or one the site files apart from the service, offers none. A compatibility
  // ideograph is no form of its own (`cardTiers.js`), unless crops are filed under it.
  const withMore = (card, grapheme) => {
    if (card.alone || !grapheme?.code_point || (card.grapheme ?? card.key) !== grapheme.code_point) return card
    const listed = new Set(card.members.map(member => member.label))
    const more = (grapheme.members ?? []).filter(member => !listed.has(member.char) && (!compatibility(member.char) || countOf(member.char) > 0))
      .map(member => ({ label: member.char, count: countOf(member.char) ?? null }))
    return { ...card, of: grapheme.code_point, forms: card.members.length + more.length, more }
  }
  // The graphemes the candidates belong to, once each and in the candidates' order, and the candidates
  // that belong to none the page holds; those of a grapheme a card shows are among its other forms.
  const cards = $derived.by(() => {
    if (!groupOf) return []
    const seen = new Map()
    for (const item of items) {
      const group = groupOf(item)
      if (!group) continue
      if (!seen.has(group.key)) seen.set(group.key, { ...withMore(group, item.grapheme), tags: [] })
      const tags = seen.get(group.key).tags
      for (const tag of searchTags(item, t)) if (!tags.includes(tag)) tags.push(tag)
    }
    return [...seen.values()]
  })
  const shown = $derived(new Set(cards.flatMap(card => card.of ? [card.of] : [])))
  const others = $derived(groupOf ? items.filter(item => !groupOf(item) && !shown.has(item.grapheme?.code_point)) : [])
  // Those in cards of their own, each of the forms the query found, then the rest; what its grapheme holds in
  // all is not said.
  const unheld = $derived.by(() => {
    const found = new Map()
    for (const item of others) {
      const { code_point: key, char } = item.grapheme ?? item
      const card = found.get(key) ?? { key, char: char ?? item.char, alone: false, count: null, members: [], grapheme: item.grapheme, tags: [] }
      found.set(key, card)
      card.members.push({ label: item.char, count: countOf(item.char) ?? null })
      for (const tag of searchTags(item, t)) if (!card.tags.includes(tag)) card.tags.push(tag)
    }
    return [...found.values()].map(({ grapheme, ...card }) => withMore(card, grapheme))
  })
  const carded = $derived(Boolean(groupOf))
  // One row per grapheme, by its head, and under it a row for each form the query found in it that is not
  // the head (𭗐 under 𫶔); the members the service adds after those it found (rank 8) get none.
  const graphemeRows = list => dedupeGraphemeItems(list).flatMap(row => {
    const key = row.grapheme?.code_point ?? row.code_point, seen = new Set([row.grapheme?.char ?? row.char])
    const forms = list.filter(item => (item.grapheme?.code_point ?? item.code_point) === key && item.rank !== 8 && !seen.has(item.char) && seen.add(item.char))
    return [row, ...forms.map(form => ({ ...form, form_row: true }))]
  })
  const visibleItems = $derived(graphemes ? graphemeRows(items) : items)
  // Each grapheme row also shows the grapheme's other forms, each one a pick: every member but the head
  // and the forms that have a row of their own. A long family shows its first few.
  const STRIP = 12
  const stripOf = (item, shown) => {
    if (!graphemes || item.form_row || !item.grapheme?.members?.length) return { forms: [], more: 0 }
    const rest = item.grapheme.members.filter(member => member?.char && !shown.has(member.char))
    return { forms: rest.slice(0, STRIP), more: Math.max(0, rest.length - STRIP) }
  }
  // A form the list shows anywhere, as a head or a row (𭗐 filed under 嵌), is in no strip.
  const strips = $derived.by(() => {
    const shown = new Set(visibleItems.flatMap(item => [item.char, item.form_row ? null : item.grapheme?.char]).filter(Boolean))
    return visibleItems.map(item => stripOf(item, shown))
  })
  // The grapheme row each row belongs to; a group's strip follows its last row.
  const headOf = $derived(visibleItems.reduce((heads, item, index) => [...heads, item.form_row ? heads[index - 1] ?? index : index], []))
  // Which of the highlighted row's forms the arrows stand on, or -1 for the row itself.
  let formAt = $state(-1)
  const stripPick = (index, at) => ({ ...strips[index].forms[at], form_row: true, grapheme: visibleItems[index].grapheme })
  const typedText = $derived(value.trim())
  const pointsOf = text => [...text].map(c => 'U+' + c.codePointAt(0).toString(16).toUpperCase().padStart(4, '0')).join(' ')
  // One character of at most four code points or a well-formed description, as the service files a new
  // grapheme, written as it is stored: a compatibility ideograph or an unnormalised sequence is the
  // character it stands for (docs/decisions/0013-finer-forms.md).
  const graphemeText = text => Boolean(text) && text === text.normalize('NFC') && !/[\p{Cc}\p{Cf}\p{Cs}\p{Z}]/u.test(text) && !/^\p{M}/u.test(text)
    && (isSequence(text) ? idsCharacter(text) : [...text].length <= 4 && [...new Intl.Segmenter(undefined, { granularity: 'grapheme' }).segment(text)].length === 1)
  // Made already: a named or attested row that is the text or holds it as a form, or an encoded character
  // the typed description spells (⿱山敢 is 𭗐). A description the service only composes has no name and
  // no occurrence.
  const creatable = $derived(Boolean(oncreate) && Boolean(answer) && !loading && graphemeText(typedText)
    && !items.some(item => item.spelled || (item.name || item.occurrence_count > 0) && (item.char === typedText || item.grapheme?.char === typedText)))
  // The button is the last option the arrows reach.
  const optionCount = $derived(visibleItems.length + (creatable ? 1 : 0))
  function create() { const text = typedText; open = false; oncreate(text) }
  // The rows in the graphemes they belong to: the service lists a grapheme's forms together, the ones
  // the query found first, so 时 shows 時 = 时 = 旹 under one heading.
  const blocks = $derived.by(() => {
    const found = []
    visibleItems.forEach((item, index) => {
      const key = item.grapheme?.code_point ?? item.code_point, last = found.at(-1)
      if (last?.key === key) last.entries.push({ item, index })
      else found.push({ key, grapheme: item.grapheme, entries: [{ item, index }] })
    })
    return found
  })

  function rowCount(item) {
    const count = countOf(item.char)
    return count === null ? countsLabel(item.candidates) || ownLabel(item) : count === undefined ? '' : count ? t('explore.meta.glyphs', { count }) : t('layers.noOccurrenceYet')
  }

  function searchSignal() {
    pending?.abort()
    pending = new AbortController()
    return AbortSignal.any([pending.signal, AbortSignal.timeout(8000)])
  }

  function reset() {
    clearTimeout(timer)
    pending?.abort()
    generation += 1
    items = []; answer = null; active = -1; loading = false; failed = false; open = false; entered = false
  }
  export function close() { reset() }

  function seek(text) {
    clearTimeout(timer)
    pending?.abort()
    const current = ++generation
    // Old rows go as soon as the query changes: Enter during the wait must not pick a character the
    // reader has already typed past.
    items = []; active = -1; answer = null; failed = false; entered = false
    if (!text.trim()) { loading = false; open = Boolean(browse) && document.activeElement === input; return }
    loading = true; open = true
    timer = setTimeout(async () => {
      try {
        const result = await suggest(text, limit, searchSignal())
        if (closed || current !== generation) return
        answer = result; items = result?.items ?? []; formAt = -1; active = visibleItems.length && !isRun(text) ? 0 : -1
        // A reading the reader pressed Enter on takes its first row; a reading with none is not text to keep.
        if (entered) { entered = false; loading = false; if (open && active >= 0) choose() }
      } catch {
        if (!closed && current === generation) { failed = true; items = [] }
      } finally {
        if (!closed && current === generation) loading = false
      }
    }, 120)
  }

  function typed(text) {
    value = text
    limit = PAGE
    seek(text)
    oninput(text)
  }

  /** More of the same ranking: the reader is not asked to type more to see the rest. */
  async function more() {
    if (!value.trim() || loading || limit >= CEILING) return
    const current = generation
    const asked = value
    limit = Math.min(limit + PAGE, CEILING)
    loading = true
    try {
      const result = await suggest(asked, limit, searchSignal())
      // The answer only lands if it is still the query on screen.
      if (closed || current !== generation || value !== asked) return
      // The highlighted row stays the same row when the new page adds rows above it.
      const was = visibleItems[active], keyOf = item => item && `${item.form_row ? 'form:' : ''}${item.code_point}`
      answer = result; items = result?.items ?? []; formAt = -1
      if (was) active = Math.max(0, visibleItems.findIndex(item => keyOf(item) === keyOf(was)))
    } catch {
      if (!closed && current === generation) failed = true
    } finally {
      if (!closed && current === generation) loading = false
    }
  }

  /** An image dropped on the box or pasted into it, for a page that searches by image. */
  function imageOf(transfer) {
    if (!onimage || !transfer) return null
    const files = [...(transfer.files ?? [])], items = [...(transfer.items ?? [])]
    return files.find(f => f.type.startsWith('image/')) ?? items.find(i => i.kind === 'file' && i.type.startsWith('image/'))?.getAsFile() ?? null
  }

  function clear() {
    reset()
    limit = PAGE
    value = ''
    oninput('')
    input?.focus()
  }

  // Enter in the box opens the first candidate, with or without cards: トモ still opens 𪜈. Over cards it is the
  // first candidate a card shows, unless every candidate is folded away.
  const shownFirst = $derived(cards.length ? Math.max(0, items.findIndex(item => groupOf(item))) : 0)
  function choose(index = carded ? shownFirst : active, at = -1) {
    if (loading || index < 0) return
    const item = at >= 0 && strips[index]?.forms[at] ? stripPick(index, at) : (carded ? items : visibleItems)[index]
    if (!item) return
    const picked = graphemes && item.grapheme && !item.form_row ? { ...item, char: item.grapheme.char ?? item.char, code_point: item.grapheme.code_point ?? item.code_point } : item
    value = picked.char
    open = false
    if (onaddtab && addTabMode) {
      addTabMode = false
      onaddtab(picked)
    } else {
      onselect(picked)
    }
  }

  function addCandidate(item, event) {
    event?.stopPropagation()
    if (!item || !onaddtab) return
    value = item.char ?? value
    open = false
    addTabMode = false
    onaddtab(item)
  }

  function toggleAddTabMode() {
    addTabMode = !addTabMode
    input?.focus()
    if (addTabMode) {
      if (value.trim() && !items.length) seek(value)
      else if (items.length || browse) open = true
    }
  }

  function keys(event) {
    // An IME committing とも sends Enter with isComposing true (229 on older engines). That Enter
    // belongs to the composition, not to this list.
    if (event.isComposing || event.keyCode === 229) return
    if (event.key === 'Tab' && browsing) { open = false; return }
    if (event.key === 'ArrowDown' && browsing) {
      event.preventDefault()
      root.querySelector('.browse-panel button')?.focus()
      return
    }
    if ((event.key === 'ArrowDown' || event.key === 'ArrowUp') && open && carded) {
      // The cards are buttons: the arrows walk into them, as they walk into the browse panel.
      event.preventDefault()
      const buttons = focusable()
      buttons[event.key === 'ArrowDown' ? 0 : buttons.length - 1]?.focus()
      return
    }
    // Right from the end of the text steps along the highlighted grapheme's forms, left steps back to the row.
    // The row the arrows stand on keeps its place, so the arrows go on from it when they leave the strip.
    const head = open && !carded && active >= 0 ? headOf[active] : -1, strip = head >= 0 ? strips[head] : null
    const plain = !event.shiftKey && !event.altKey && !event.ctrlKey && !event.metaKey
    if (plain && event.key === 'ArrowRight' && strip?.forms.length && (formAt >= 0 || input?.selectionStart === value.length)) {
      event.preventDefault(); formAt = Math.min(formAt + 1, strip.forms.length - 1); return
    }
    if (plain && event.key === 'ArrowLeft' && strip && formAt >= 0) { event.preventDefault(); formAt -= 1; return }
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      // The first arrow opens a closed list, and the page must not scroll while it does.
      event.preventDefault()
      if (!open) { open = true; if (visibleItems.length && active < 0) active = 0; return }
      if (!optionCount) return
      formAt = -1
      active = (active + (event.key === 'ArrowDown' ? 1 : optionCount - 1) + (active < 0 && event.key === 'ArrowUp' ? 1 : 0)) % optionCount
      return
    }
    if (event.key === 'Enter' && !event.ctrlKey && !event.metaKey && !event.altKey) {
      const row = open && active >= 0 && (carded ? items[active] : visibleItems[active])
      if (runs) {
        event.preventDefault()
        if (row) choose(formAt >= 0 ? headOf[active] : undefined, formAt)
        else if (isRun(value)) { const typed = value; reset(); onsubmit?.(typed) }
        else if (loading) entered = true
        return
      }
      if (loading) return
      if (creatable && open && active === visibleItems.length) { event.preventDefault(); create(); return }
      if (row) { event.preventDefault(); choose(formAt >= 0 ? headOf[active] : undefined, formAt) }
      else if (onsubmit) { event.preventDefault(); onsubmit(value) }
      return
    }
    if (event.key === 'Escape') { entered = false; if (open) { event.preventDefault(); open = false } }
    if (event.key === 'Backspace' && token && !value) { event.preventDefault(); ontokenclear() }
    // A held Backspace that empties the box stops there; it does not go on into the run.
    else if (event.key === 'Backspace' && onerase && !value) { event.preventDefault(); if (!event.repeat) onerase() }
  }

  const browsing = $derived(open && Boolean(browse) && !value.trim())

  // What a closed fold holds takes no focus, so the arrows pass over it to what follows.
  const focusable = () => [...(list?.querySelectorAll('a[href], button:not(:disabled), summary') ?? [])]
    .filter(element => !element.closest('details:not([open])') || element.matches('details > summary'))
  /** Arrow keys among the cards' buttons; Escape, or an arrow past either end, returns to the box. */
  function walk(event) {
    if (event.key === 'Escape') { event.preventDefault(); done(); return }
    if (event.key !== 'ArrowDown' && event.key !== 'ArrowUp') return
    event.preventDefault()
    const buttons = focusable(), at = buttons.indexOf(document.activeElement)
    const next = at + (event.key === 'ArrowDown' ? 1 : -1)
    if (next < 0 || next >= buttons.length) { quiet = true; input?.focus(); quiet = false; return }
    buttons[next].focus()
  }
  function chose(action, argument) { open = false; action(argument) }

  /** Closes the browse panel and puts focus back in the box without opening the panel again. */
  function done() {
    open = false
    quiet = true
    input?.focus()
    quiet = false
  }

  function blurred() {
    // A tap on a row has to land before the list closes, so the close waits one turn. Focus moving
    // into the list (a Tab into the browse panel) keeps it open.
    setTimeout(() => { if (!root?.contains(document.activeElement)) { open = false; entered = false } }, 120)
  }

  // Keep the highlighted row visible when the arrow keys walk past the bottom of the list.
  $effect(() => {
    const index = active, at = formAt
    if (!open || index < 0) return
    ;(at >= 0 ? document.getElementById(`${listId}-${headOf[index]}-${at}`) : options[index])?.scrollIntoView({ block: 'nearest' })
  })

  /** The part of the window the list may fill: the visible viewport, less any panel between it and
   * the box that clips what it holds (a dialog, a scrolling pane). */
  function visibleBounds() {
    const view = window.visualViewport
    const top = view?.offsetTop ?? 0
    const left = view?.offsetLeft ?? 0
    const width = Math.min(view?.width ?? window.innerWidth, document.documentElement.clientWidth || window.innerWidth)
    const bounds = { top, bottom: top + (view?.height ?? window.innerHeight), left, right: left + width }
    for (let node = root?.parentElement; node && node !== document.body; node = node.parentElement) {
      const style = getComputedStyle(node)
      if (style.overflowX === 'visible' && style.overflowY === 'visible') continue
      const rect = node.getBoundingClientRect()
      if (style.overflowY !== 'visible') {
        bounds.top = Math.max(bounds.top, rect.top)
        bounds.bottom = Math.min(bounds.bottom, rect.bottom)
      }
      if (style.overflowX !== 'visible') {
        bounds.left = Math.max(bounds.left, rect.left)
        bounds.right = Math.min(bounds.right, rect.right)
      }
    }
    return bounds
  }

  /** Open the list above the box when the window leaves too little below it, and cap its height and
   * width to the space the viewport has. */
  function place() {
    if (!open || !root) return
    const box = root.getBoundingClientRect(), bounds = visibleBounds()
    const below = bounds.bottom - box.bottom - 8, above = box.top - bounds.top - 8
    flipped = below < MIN_BELOW && above > below
    room = Math.max(0, Math.floor(flipped ? above : below))
    const rtl = getComputedStyle(root).direction === 'rtl'
    const shift = Math.max(0, Math.ceil(rtl ? box.right - bounds.right : bounds.left - box.left))
    const edge = Math.max(0, (rtl ? box.right - bounds.left : bounds.right - box.left) - shift)
    inlineStart = shift
    inlineRoom = Math.max(0, Math.floor(Math.min(edge, Math.max(Math.min(box.width, edge), edge - 8))))
  }

  // The window changes under an open list (a phone keyboard, a resize, a panel scrolled), so the side
  // is chosen again.
  $effect(() => {
    if (!open || !root) { flipped = false; room = null; inlineRoom = null; inlineStart = 0; return }
    place()
    const view = window.visualViewport
    let frame = 0
    const again = () => {
      if (frame) return
      frame = requestAnimationFrame(() => { frame = 0; place() })
    }
    window.addEventListener('resize', again)
    document.addEventListener('scroll', again, { capture: true, passive: true })
    view?.addEventListener('resize', again)
    view?.addEventListener('scroll', again)
    return () => {
      cancelAnimationFrame(frame)
      window.removeEventListener('resize', again)
      document.removeEventListener('scroll', again, { capture: true })
      view?.removeEventListener('resize', again)
      view?.removeEventListener('scroll', again)
    }
  })

  // Cards drawn again (the site's counts arrive, a further page is read) take the focus of the one the arrows
  // stood on with them: it goes back to the box, where the arrows start again.
  $effect(() => {
    void cards; void unheld
    tick().then(() => { if (open && carded && document.activeElement === document.body) { quiet = true; input?.focus(); quiet = false } })
  })

  onMount(() => {
    if (autofocus) input?.focus()
    return () => { closed = true; clearTimeout(timer); pending?.abort() }
  })
</script>

{#snippet row(item, index, grouped = false)}
  <div class="candidate-row"><button type="button" class="candidate" id={`${listId}-${index}`} role="option"
          bind:this={options[index]}
          aria-selected={index === active} class:active={index === active}
          draggable={draggable || undefined} ondragstart={draggable ? event => event.dataTransfer?.setData('text/plain', item.char) : undefined}
          onpointerenter={() => { active = index; formAt = -1 }} onclick={() => choose(index)}
          title={[item.name, item.reason].filter(Boolean).join(' · ')}>
    <ReferenceGlyph char={item.char} code_point={item.code_point} script={item.script} size="lg" />
    <span class="candidate-body">
      <span class="candidate-line">
        <b class="candidate-char"><ReferenceGlyph char={item.char} code_point={item.code_point} script={item.script} size="sm" /></b>
        <span class="candidate-reading">{#if item.reading && !codePoints}<ScriptText text={item.reading} />{:else}{item.code_point}{/if}</span>
        {#if item.kind === 'ligature'}<span class="tag">{t('search.ligature')}</span>{/if}
        {#each searchTags(item, t) as tag (tag)}<span class="tag code">{tag}</span>{/each}
        {#if item.variant_of}<span class="tag">{t('chips.relation.variant')}</span>{/if}
      </span>
      <span class="candidate-counts">{rowCount(item)}{#if !grouped && item.grapheme?.character_count > 1}<span> · <ScriptText {...labelParts(item.grapheme.char)} /></span>{/if}</span>
    </span>
  </button>{#if onaddtab}<button type="button" class="candidate-add-tab" aria-label={t('explore.tabs.addCandidate', { char: item.char })} title={t('explore.tabs.addCandidate', { char: item.char })} onclick={e => addCandidate(item, e)}>+</button>{/if}</div>
{/snippet}

{#snippet graphemeRow(item, index)}
  {@const head = item.grapheme?.char ?? item.char}
  {@const headCode = item.grapheme?.code_point ?? item.code_point}
  {@const headScript = item.grapheme?.script ?? item.script}
  <div class="candidate-row"><button type="button" class="candidate" id={`${listId}-${index}`} role="option"
          bind:this={options[index]}
          aria-selected={index === active} class:active={index === active}
          onpointerenter={() => { active = index; formAt = -1 }} onclick={() => choose(index)}
          title={[item.grapheme?.name ?? item.name, item.reason].filter(Boolean).join(' · ')}>
    <ReferenceGlyph char={head} code_point={headCode} script={headScript} size="lg" />
    <span class="candidate-body">
      <span class="candidate-line">
        <b class="candidate-char"><ScriptText {...labelParts(head)} titled={false} /></b>
        <span class="candidate-reading">{#if item.reading && !codePoints}<ScriptText text={item.reading} />{:else}{headCode}{/if}</span>
        {#each searchTags(item, t) as tag (tag)}<span class="tag code">{tag}</span>{/each}
      </span>
      <span class="candidate-counts">{#if item.grapheme?.character_count > 1}{t('explore.grapheme.forms', { count: item.grapheme.character_count })}{:else}{rowCount(item)}{/if}</span>
    </span>
  </button>{#if onaddtab}<button type="button" class="candidate-add-tab" aria-label={t('explore.tabs.addCandidate', { char: head })} title={t('explore.tabs.addCandidate', { char: head })} onclick={e => addCandidate({ ...item, char: head, code_point: headCode }, e)}>+</button>{/if}</div>
{/snippet}

{#snippet formRow(item, index)}
  <div class="candidate-row candidate-form-row"><button type="button" class="candidate" id={`${listId}-${index}`} role="option"
          bind:this={options[index]}
          aria-selected={index === active} class:active={index === active}
          onpointerenter={() => { active = index; formAt = -1 }} onclick={() => choose(index)}
          title={[item.name, item.reason].filter(Boolean).join(' · ')}>
    <ReferenceGlyph char={item.char} code_point={item.code_point} script={item.script} size="md" />
    <span class="candidate-body">
      <span class="candidate-line">
        <b class="candidate-char"><ScriptText {...labelParts(item.char)} titled={false} /></b>
        <span class="candidate-reading">{#if item.reading && !codePoints}<ScriptText text={item.reading} />{:else}{item.code_point}{/if}</span>
        {#each searchTags(item, t) as tag (tag)}<span class="tag code">{tag}</span>{/each}
      </span>
      <span class="candidate-counts">{rowCount(item)}</span>
    </span>
  </button></div>
{/snippet}

{#snippet formStrip(index)}
  {#if strips[index]?.forms.length}
    <div class="candidate-forms" role="group" aria-label={t('explore.grapheme.forms', { count: visibleItems[index].grapheme.character_count })}>
      {#each strips[index].forms as form, at (form.code_point)}
        <button type="button" class="candidate-form" id={`${listId}-${index}-${at}`} role="option" tabindex="-1"
                aria-selected={index === headOf[active] && at === formAt} class:active={index === headOf[active] && at === formAt}
                title={`${form.char} ${form.code_point}`} aria-label={`${form.char} ${form.code_point}`}
                onpointerenter={() => { if (headOf[active] !== index) active = index; formAt = at }}
                onpointerleave={() => { formAt = -1 }} onclick={() => choose(index, at)}>
          <ReferenceGlyph char={form.char} code_point={form.code_point} size="md" />
        </button>
      {/each}
      {#if strips[index].more}<span class="candidate-forms-more">+{strips[index].more}</span>{/if}
    </div>
  {/if}
{/snippet}

{#snippet unheldCards()}
  {#each unheld as group (group.key)}<div class="search-card"><GraphemeCard {group} onform={form => chose(onform, form)} /></div>{/each}
{/snippet}

<div class="character-search" class:compact class:flipped style={[room == null ? '' : `--candidate-room:${room}px`, inlineRoom == null ? '' : `--candidate-inline:${inlineRoom}px`, inlineStart ? `--candidate-start:${inlineStart}px` : ''].filter(Boolean).join(';') || undefined} bind:this={root} onfocusout={blurred}>
  <form class="find" role="search" onsubmit={e => { e.preventDefault(); if (onsubmit) onsubmit(value); else choose() }}>
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><circle cx="11" cy="11" r="6.5"/><path d="m16 16 4.5 4.5"/></svg>
    {#if token}<button type="button" class="find-token" aria-label={tokenLabel} onclick={() => { ontokenclear(); input?.focus() }}><ScriptText {...labelParts(token)} /> ×</button>{/if}
    <input bind:this={input} aria-label={label} bind:value placeholder={placeholder}
           autocomplete="off" spellcheck="false" role="combobox" aria-expanded={open}
           aria-controls={listId} aria-autocomplete="list" aria-busy={loading}
           aria-activedescendant={open && !carded && active >= 0 ? (formAt >= 0 ? `${listId}-${headOf[active]}-${formAt}` : `${listId}-${active}`) : undefined}
           oncompositionstart={() => { composing = true; reset() }}
           oncompositionend={e => { composing = false; typed(e.currentTarget.value) }}
           oninput={e => { if (!composing && !e.isComposing) typed(e.currentTarget.value) }}
           onfocus={() => { if (quiet) return; if (value.trim() && !items.length) seek(value); else if (items.length || browse) open = true }}
           onkeydown={keys}
           onpaste={e => { const image = imageOf(e.clipboardData); if (image) { e.preventDefault(); e.stopPropagation(); onimage(image) } }}
           ondragover={e => { if (onimage) e.preventDefault() }}
           ondrop={e => { const image = imageOf(e.dataTransfer); if (image) { e.preventDefault(); onimage(image) } }} />
    {#if value}<button type="button" class="find-clear" aria-label={t('search.clear')} onclick={clear}>×</button>{/if}
    {#if onaddtab}<button type="button" class="find-add-tab" aria-pressed={addTabMode} aria-label={t('explore.tabs.addMode')} title={t('explore.tabs.addMode')} onclick={toggleAddTabMode}>+</button>{/if}
    {#if onimage}<button type="button" class="find-image" aria-label={t('imageSearch.open')} title={t('imageSearch.open')} onclick={() => onimage(null)}><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true"><path d="M4 8.5A1.5 1.5 0 0 1 5.5 7h2.2l1.4-2h5.8l1.4 2h2.2A1.5 1.5 0 0 1 20 8.5v9a1.5 1.5 0 0 1-1.5 1.5h-13A1.5 1.5 0 0 1 4 17.5z"/><circle cx="12" cy="12.5" r="3.4"/></svg></button>{/if}
  </form>

  {#if browsing}
    <!-- Pressing a button in the panel keeps focus in the box: Safari does not focus a clicked button,
         and the box's blur would close the panel before the click lands. -->
    <!-- svelte-ignore a11y_no_static_element_interactions -->
    <div class="candidate-list browse-panel" id={listId} onmousedown={e => e.preventDefault()}
         onkeydown={e => { if (e.key === 'Escape') { e.preventDefault(); done() } }}>{@render browse(done)}</div>
  {:else if open}
    <!-- Pressing a candidate or link keeps focus in the box, as in the panel above, so blur does not close the list before the click lands. -->
    <!-- svelte-ignore a11y_no_static_element_interactions -->
    <div class="candidate-list" class:carded bind:this={list} onmousedown={e => { if (e.target.closest('a, button')) e.preventDefault() }} onkeydown={e => { if (carded || (lead && document.activeElement?.closest('.candidate-lead'))) walk(e) }}>
      {#if lead}<div class="candidate-lead">{@render lead()}</div>{/if}
      <div id={listId} role={carded ? 'group' : 'listbox'} aria-label={t('search.candidates.label')}>
      {#if loading}<p class="candidate-status" role="status">{t('search.searching')}</p>{/if}
      {#if failed}<p class="candidate-status" role="alert">{t('search.failed')} <button type="button" onclick={() => seek(value)}>{t('common.tryAgain')}</button></p>{/if}
      {#if answer?.recombination?.elements?.length && items.some(item => item.recombined)}
        <div class="candidate-recombine-bar">
          <span class="candidate-recombine-label">{t('search.recombined')}</span>
          <span class="candidate-recombine-chips">{#each answer.recombination.elements as part (part)}<span class="candidate-recombine-chip">{part}</span>{/each}</span>
        </div>
      {/if}
      {#if carded}
        {#each cards as group (group.key)}
          <div class="search-card"><div class="search-card-body"><GraphemeCard {group} onform={form => chose(onform, form)} /></div>{#if onaddtab}<button type="button" class="candidate-add-tab" aria-label={t('explore.tabs.addCandidate', { char: group.char })} title={t('explore.tabs.addCandidate', { char: group.char })} onclick={e => addCandidate({ code_point: group.key, char: group.char }, e)}>+</button>{/if}</div>
        {/each}
        {#if cards.length && others.length}
          <details class="candidate-others"><summary>{t('search.others', { count: others.length })}</summary>{@render unheldCards()}</details>
        {:else}{@render unheldCards()}{/if}
      {:else if graphemes}
        {#each visibleItems as item, index (item.form_row ? `form:${item.grapheme?.code_point}:${item.code_point}` : item.grapheme?.code_point ?? item.code_point)}
          {#if item.form_row}{@render formRow(item, index)}{:else}{@render graphemeRow(item, index)}{/if}
          {#if !visibleItems[index + 1]?.form_row}{@render formStrip(headOf[index])}{/if}
        {/each}
      {:else}
        {#each blocks as block (`${block.key}:${block.entries[0].index}`)}
          {#if block.grapheme?.character_count > 1}
            <div class="candidate-grapheme" role="group" aria-label={`${t('chips.grapheme')} ${graphemeLabel(block.grapheme.char ?? block.entries[0].item.char)}`}>
              <p class="candidate-grapheme-head" aria-hidden="true">{t('chips.grapheme')} <ScriptText {...labelParts(block.grapheme.char ?? block.entries[0].item.char)} /> · {t('explore.grapheme.forms', { count: block.grapheme.character_count })}</p>
              {#each block.entries as { item, index } (item.code_point)}{@render row(item, index, true)}{/each}
            </div>
          {:else}
            {#each block.entries as { item, index } (item.code_point)}{@render row(item, index)}{/each}
          {/if}
        {/each}
      {/if}
      {#if items.length && (!carded || others.length)}<div class="candidate-legend"><ScriptLegend /></div>{/if}
      {#if !loading && !failed && !items.length && answer}
        <p class="candidate-status">{answer.hint ?? t('search.noMatch')}</p>
      {/if}
      {#if answer?.more > 0 && limit < CEILING}
        <button type="button" class="candidate-more" onclick={more} disabled={loading}>
          {loading ? t('search.loading') : t('search.moreCandidates')}
        </button>
      {:else if answer?.more > 0}
        <p class="candidate-status">{t('search.narrowQuery')}</p>
      {/if}
      {#if creatable}
        <button type="button" class="candidate-create" id={`${listId}-${visibleItems.length}`} role="option"
          aria-selected={active === visibleItems.length} class:active={active === visibleItems.length}
          onpointerenter={() => { active = visibleItems.length }} onclick={create}>
          <span aria-hidden="true">+</span> {t('grapheme.create')} <ReferenceGlyph char={typedText} code_point={pointsOf(typedText)} size="sm" />
        </button>
      {/if}
      </div>
    </div>
  {/if}
</div>

<style>
  .tag.code{text-transform:none;letter-spacing:0}
  .find-image{flex-shrink:0;display:grid;place-items:center;width:30px;height:30px;padding:0;border:0;border-radius:6px;background:transparent;color:var(--muted)}
  .find-image:hover{color:var(--accent);background:var(--accent-light)}
  .find-image svg{width:19px;height:19px}
  .find-add-tab{flex-shrink:0;display:grid;place-items:center;width:28px;height:28px;padding:0;border:1px solid var(--line);border-radius:6px;background:transparent;color:var(--muted);font-size:17px;line-height:1}
  .find-add-tab:hover{color:var(--accent);border-color:var(--accent);background:var(--accent-light)}
  .find-add-tab[aria-pressed='true']{color:var(--on-color);border-color:var(--accent-solid);background:var(--accent-solid)}
  .candidate-add-tab{flex-shrink:0;display:grid;place-items:center;width:28px;height:28px;padding:0;border:1px solid var(--line);border-radius:6px;background:var(--surface);color:var(--muted);font-size:16px;line-height:1;align-self:center}
  .candidate-add-tab:hover{color:var(--accent);border-color:var(--accent);background:var(--accent-light)}
  .candidate-row{display:flex;align-items:center;gap:8px;padding-right:12px}
  .candidate-row .candidate{flex:1;min-width:0}
  .candidate-legend{padding:10px 14px;border-top:1px solid var(--line)}
  .candidate-list.carded{padding:8px}
  .carded .candidate-legend{margin-top:8px}
  .search-card{display:flex;align-items:flex-start;gap:8px;padding:10px;border:1px solid var(--line);border-radius:9px;background:var(--surface);font-size:12px}
  .search-card-body{flex:1;min-width:0}
  .search-card + .search-card,:global(.search-card) + .candidate-others{margin-top:8px}
  .candidate-others{margin-top:8px;color:var(--muted)}
  .candidate-others summary{cursor:pointer;padding:8px 6px;font-size:12px}
  .candidate-others .search-card{opacity:.8}
  .candidate-grapheme{margin:4px 6px;border:1px solid var(--line);border-radius:9px}
  .candidate-form-row{margin-inline-start:30px;border-inline-start:2px solid var(--line)}
  .candidate-forms{display:flex;flex-wrap:wrap;align-items:center;gap:2px;margin:0 12px 4px 30px;padding:2px 0 2px 8px;border-inline-start:2px solid var(--line)}
  .candidate-form{display:grid;place-items:center;min-width:32px;min-height:32px;padding:2px;border:1px solid transparent;border-radius:6px;background:none;color:inherit;cursor:pointer}
  .candidate-form:hover,.candidate-form.active{background:var(--accent-light);border-color:var(--accent)}
  .candidate-forms-more{padding-inline:6px;color:var(--muted);font-size:12px}
  .candidate-form-row .candidate{min-height:40px;padding-block:6px}
  .candidate-create{position:sticky;bottom:-4px;z-index:1;display:flex;align-items:center;gap:6px;width:calc(100% + 8px);margin:2px -4px -4px;
    padding:10px 14px;border:0;border-top:1px solid var(--line);border-radius:0 0 10px 10px;background:var(--surface);
    font-size:.85rem;color:var(--accent);cursor:pointer;text-align:start}
  .candidate-create:hover,.candidate-create.active{background:var(--accent-light)}
  .candidate-create:focus-visible{outline:2px solid var(--accent);outline-offset:-2px}
  .candidate-grapheme-head{margin:0;padding:6px 10px 2px;font-size:12px;color:var(--muted)}
  .candidate-recombine-bar{display:flex;flex-wrap:wrap;align-items:center;gap:6px;padding:7px 12px;border-bottom:1px solid var(--line);font-size:12px;color:var(--muted)}
  .candidate-recombine-label{font-weight:600;color:var(--ink)}
  .candidate-recombine-chips{display:flex;flex-wrap:wrap;gap:4px}
  .candidate-recombine-chip{display:inline-grid;place-items:center;min-width:22px;padding:1px 6px;border:1px solid var(--line);border-radius:5px;background:var(--surface);color:var(--ink);font-size:13px;line-height:1.3}
</style>
