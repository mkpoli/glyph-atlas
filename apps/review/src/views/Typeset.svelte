<script>
  import { onMount, untrack } from 'svelte'
  import Seo from '../components/Seo.svelte'
  import Glyph from '../components/Glyph.svelte'
  import ImageStyleToggle from '../components/ImageStyleToggle.svelte'
  import { t, localize, delocalize, formatNumber as number } from '../lib/i18n.svelte.js'
  import { rewriteAddress } from '../lib/listAddress.js'
  import { rememberLastBrowse } from '../lib/cropReturn.js'
  import { FINE_STYLES } from '../lib/style.js'
  import { dateLabel } from '../lib/dating.js'
  import {
    TYPESET_DEFAULT_DIRECTION,
    TYPESET_DEFAULT_SIZE,
    TYPESET_MAX_CHARS,
    TYPESET_PRESETS,
    TYPESET_SIZES,
    createHistory,
    fillMissingSelections,
    parsePassage,
    pushHistory,
    randomizeAll,
    randomizeSlot,
    redoHistory,
    typesetAddress,
    undoHistory,
  } from '../lib/typeset.js'
  import { loadPoolsForChars } from '../lib/typesetLoad.js'

  let {
    options = { text: '', direction: TYPESET_DEFAULT_DIRECTION, style: '', expand: 'none' },
    inspect = () => {},
    ink = 'original',
    onink = () => {},
  } = $props()

  let draft = $state(untrack(() => options.text))
  let activeText = $state(untrack(() => options.text))
  let direction = $state(untrack(() => options.direction || TYPESET_DEFAULT_DIRECTION))
  let style = $state(untrack(() => options.style || ''))
  let expand = $state(untrack(() => options.expand || 'none'))
  let cellSize = $state(TYPESET_DEFAULT_SIZE)

  // Candidate pools keyed by codePoint for the current style/expand setting.
  let pools = $state(new Map())
  let loadedCodes = $state(new Set())
  let failedCodes = $state(new Set())
  let pendingCodes = $state(new Set())
  let selection = $state([])
  let history = $state(createHistory())
  let loading = $state(false)
  let statusMessage = $state('')
  let hoveredSlot = $state(null)
  let flashedSlot = $state(-1)

  let toolbarEl = $state(null)
  let sheetViewportEl = $state(null)
  let formEl = $state(null)

  const poolCache = new Map()
  let loadController = null
  let loadRun = 0
  let flashTimer = null

  const parsed = $derived(parsePassage(activeText, TYPESET_MAX_CHARS))
  const totalUnique = $derived(parsed.uniqueChars.length)
  const settledUnique = $derived(parsed.uniqueChars.filter(c => !pendingCodes.has(c.codePoint)).length)
  const matchedSlots = $derived(selection.filter(Boolean).length)
  const failedSlots = $derived(parsed.slots.filter(slot => failedCodes.has(slot.codePoint)).length)
  const missingSlots = $derived(
    parsed.slots.filter(slot => loadedCodes.has(slot.codePoint) && !pools.get(slot.codePoint)?.length).length,
  )
  const nothingFound = $derived(!loading && parsed.slots.length > 0 && missingSlots === parsed.slots.length)
  const styleName = $derived(style ? style.split(',').map(s => t(`style.kind.${s}`)).join(' · ') : '')
  const canShuffleAll = $derived(
    parsed.slots.some(slot => (pools.get(slot.codePoint)?.length ?? 0) > 1),
  )
  const canUndo = $derived(history.past.length > 0)
  const canRedo = $derived(history.future.length > 0)
  const sizeIndex = $derived(TYPESET_SIZES.indexOf(cellSize))
  const canShrink = $derived(sizeIndex > 0)
  const canGrow = $derived(sizeIndex >= 0 && sizeIndex < TYPESET_SIZES.length - 1)

  const inspectedCrop = $derived(hoveredSlot != null ? selection[hoveredSlot] ?? null : null)
  const inspectedSlot = $derived(hoveredSlot != null ? parsed.slots[hoveredSlot] ?? null : null)
  const inspectedPoolSize = $derived(inspectedSlot ? (pools.get(inspectedSlot.codePoint)?.length ?? 0) : 0)

  const canonicalPath = $derived(typesetAddress({ text: activeText, direction, style, expand }))

  function syncUrl() {
    if (typeof window === 'undefined') return
    const target = localize(typesetAddress({ text: activeText, direction, style, expand }))
    rewriteAddress(target, {})
    rememberLastBrowse(target, p => delocalize(p).path)
  }

  function announce(message) {
    statusMessage = ''
    queueMicrotask(() => { statusMessage = message })
  }

  function flashCell(slotIndex) {
    flashedSlot = slotIndex
    if (flashTimer) clearTimeout(flashTimer)
    flashTimer = setTimeout(() => { flashedSlot = -1 }, 240)
  }

  async function loadCurrentPassage({ retry = false } = {}) {
    loadController?.abort()
    const run = ++loadRun
    const controller = new AbortController()
    loadController = controller

    const currentParsed = parsePassage(activeText, TYPESET_MAX_CHARS)
    if (!retry) {
      pools = new Map()
      loadedCodes = new Set()
      hoveredSlot = null
      history = createHistory()
      selection = new Array(currentParsed.slots.length).fill(null)
    }
    const chars = currentParsed.uniqueChars.filter(c => !loadedCodes.has(c.codePoint) || failedCodes.has(c.codePoint))
    failedCodes = new Set()
    pendingCodes = new Set(chars.map(c => c.codePoint))

    if (!chars.length) {
      loading = false
      return
    }

    loading = true
    await loadPoolsForChars(chars, {
      style,
      expand,
      cache: poolCache,
      signal: controller.signal,
      onChar(codePoint, items, complete) {
        if (run !== loadRun) return
        pendingCodes = new Set([...pendingCodes].filter(c => c !== codePoint))
        // One collection may fail while the other gives cuts: they are shown, and Retry asks again.
        if (!complete) failedCodes = new Set(failedCodes).add(codePoint)
        if (!items) return
        pools = new Map(pools).set(codePoint, items)
        loadedCodes = new Set(loadedCodes).add(codePoint)
        selection = fillMissingSelections(currentParsed.slots, pools, selection)
      },
    })
    if (run === loadRun) {
      loading = false
      if (!retry) scrollVerticalStart()
      if (nothingFound) announce(noneText())
      else if (failedSlots || missingSlots) announce([missingSlots && missingText(), failedSlots && failedText()].filter(Boolean).join(' · '))
      else if (retry) announce(t('typeset.status.ready', { matched: number(matchedSlots), total: number(parsed.slots.length) }))
    }
  }

  const noneText = () => style ? t('typeset.noneStyle', { style: styleName }) : t('typeset.none')
  const missingText = () => style
    ? t('typeset.status.missingStyle', { count: missingSlots, style: styleName })
    : t('typeset.status.missing', { count: missingSlots })
  const failedText = () => t('typeset.status.failed', { count: failedSlots })
  const missingCell = char => style ? t('typeset.cell.missingStyle', { char, style: styleName }) : t('typeset.cell.missing', { char })

  function scrollVerticalStart() {
    if (direction !== 'vertical' || !sheetViewportEl) return
    requestAnimationFrame(() => {
      if (!sheetViewportEl) return
      // In vertical-rl inside an LTR scroll container, the right edge is the start of the text.
      sheetViewportEl.scrollLeft = sheetViewportEl.scrollWidth
    })
  }

  function submitPassage(event) {
    event?.preventDefault()
    activeText = draft
    syncUrl()
    loadCurrentPassage()
  }

  function applyPreset(preset) {
    draft = preset.text
    activeText = preset.text
    syncUrl()
    loadCurrentPassage()
  }

  function onTextareaKeydown(event) {
    if (event.key === 'Enter' && (event.metaKey || event.ctrlKey)) {
      event.preventDefault()
      if (event.isComposing || event.keyCode === 229) return
      formEl?.requestSubmit()
    }
  }

  function handleShuffleAll() {
    if (!canShuffleAll) return
    history = pushHistory(history, selection.slice())
    selection = randomizeAll(parsed.slots, pools, selection)
    announce(t('typeset.status.shuffled'))
  }

  function handleRandomizeSlot(slotIndex) {
    const slot = parsed.slots[slotIndex]
    if (!slot) return
    const pool = pools.get(slot.codePoint)
    if (!pool || pool.length <= 1) return
    const next = randomizeSlot(slotIndex, parsed.slots, pools, selection)
    if (next === selection) return
    history = pushHistory(history, selection.slice())
    selection = next
    flashCell(slotIndex)
    announce(t('typeset.status.rerolled', { char: slot.char }))
  }

  function handleUndo() {
    if (!canUndo) return
    const res = undoHistory(history, selection.slice())
    if (!res.changed) return
    history = res.history
    // A snapshot taken before a character loaded holds no crop for it, so it keeps the one it shows.
    selection = fillMissingSelections(parsed.slots, pools, parsed.slots.map((_, i) => res.state[i] ?? selection[i]))
    announce(t('typeset.status.undone'))
  }

  function handleRedo() {
    if (!canRedo) return
    const res = redoHistory(history, selection.slice())
    if (!res.changed) return
    history = res.history
    selection = fillMissingSelections(parsed.slots, pools, parsed.slots.map((_, i) => res.state[i] ?? selection[i]))
    announce(t('typeset.status.redone'))
  }

  function setDirection(next) {
    if (direction === next) return
    direction = next
    syncUrl()
    if (next === 'vertical') scrollVerticalStart()
  }

  function toggleExpand() {
    expand = expand === 'grapheme' ? 'none' : 'grapheme'
    syncUrl()
    if (activeText) loadCurrentPassage()
  }

  function setStyle(next) {
    if (style === next) return
    style = next
    syncUrl()
    if (activeText) loadCurrentPassage()
  }

  function stepSize(delta) {
    const nextIdx = sizeIndex + delta
    if (nextIdx < 0 || nextIdx >= TYPESET_SIZES.length) return
    cellSize = TYPESET_SIZES[nextIdx]
  }

  function openInspector(event, crop) {
    event.stopPropagation()
    if (!crop?.id) return
    inspect(crop.id, selection.filter(Boolean))
  }

  function onGlobalKeydown(event) {
    const tag = event.target?.tagName
    const editing = tag === 'TEXTAREA' || tag === 'INPUT' || tag === 'SELECT' || event.target?.isContentEditable
    if (editing) return
    if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'z') {
      event.preventDefault()
      if (event.shiftKey) handleRedo()
      else handleUndo()
      return
    }
    if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'y') {
      event.preventDefault()
      handleRedo()
      return
    }
    if (!event.metaKey && !event.ctrlKey && !event.altKey && event.key.toLowerCase() === 'r') {
      if (canShuffleAll) {
        event.preventDefault()
        handleShuffleAll()
      }
    }
  }

  // Fallback roving tabindex for browsers without native `focusgroup` support.
  function setupToolbarFocusgroup(bar) {
    if (!bar || 'focusGroup' in HTMLElement.prototype) return () => {}
    const controls = () => [...bar.querySelectorAll('button, select')]
    const list = controls()
    list.forEach((el, i) => { el.tabIndex = i === 0 ? 0 : -1 })

    const onFocusIn = ({ target }) => {
      const items = controls()
      if (!items.includes(target)) return
      items.forEach(el => { el.tabIndex = el === target ? 0 : -1 })
    }
    const onKeyDown = event => {
      const items = controls()
      const idx = items.indexOf(document.activeElement)
      if (idx < 0) return
      const rtl = getComputedStyle(bar).direction === 'rtl'
      const step = event.key === 'ArrowRight' ? (rtl ? -1 : 1)
        : event.key === 'ArrowLeft' ? (rtl ? 1 : -1)
        : 0
      if (step !== 0) {
        event.preventDefault()
        const next = items[(idx + step + items.length) % items.length]
        next?.focus()
      } else if (event.key === 'Home') {
        event.preventDefault()
        items[0]?.focus()
      } else if (event.key === 'End') {
        event.preventDefault()
        items[items.length - 1]?.focus()
      }
    }
    bar.addEventListener('focusin', onFocusIn)
    bar.addEventListener('keydown', onKeyDown)
    return () => {
      bar.removeEventListener('focusin', onFocusIn)
      bar.removeEventListener('keydown', onKeyDown)
    }
  }

  $effect(() => {
    const bar = toolbarEl
    if (!bar) return
    return setupToolbarFocusgroup(bar)
  })

  onMount(() => {
    if (activeText) loadCurrentPassage()
    return () => {
      loadController?.abort()
      if (flashTimer) clearTimeout(flashTimer)
    }
  })
</script>

<svelte:window onkeydown={onGlobalKeydown} />

<Seo title={t('typeset.title')} path={canonicalPath} />

<section class="typeset-page">
  <header class="typeset-head">
    <p class="overline">{t('typeset.overline')}</p>
    <h1>{t('typeset.title')}</h1>
  </header>

  <form class="typeset-composer" bind:this={formEl} onsubmit={submitPassage}>
    <label for="typeset-input" class="visually-hidden">{t('typeset.input.label')}</label>
    <textarea
      id="typeset-input"
      class="typeset-textarea"
      bind:value={draft}
      placeholder={t('typeset.input.placeholder')}
      onkeydown={onTextareaKeydown}
      spellcheck="false"
    ></textarea>
    <div class="typeset-composer-bar">
      <div class="typeset-presets" role="group" aria-label={t('typeset.presets')}>
        <span class="presets-label">{t('typeset.presets')}</span>
        {#each TYPESET_PRESETS as preset (preset.id)}
          <button type="button" class="preset-chip" class:active={activeText === preset.text} onclick={() => applyPreset(preset)}>{preset.label}</button>
        {/each}
      </div>
      <div class="typeset-submit-group">
        {#if parsed.truncated}
          <span class="truncated-note">{t('typeset.status.truncated', { max: number(TYPESET_MAX_CHARS) })}</span>
        {/if}
        <button type="submit" class="primary typeset-submit" disabled={!draft.trim()}>{t('typeset.submit')}</button>
      </div>
    </div>
  </form>

  <div
    class="typeset-toolbar"
    role="toolbar"
    focusgroup="toolbar wrap"
    aria-label={t('typeset.toolbar.aria')}
    aria-controls="typeset-sheet"
    bind:this={toolbarEl}
  >
    <div class="toolbar-group" role="group" aria-label={t('typeset.toolbar.random')}>
      <button
        type="button"
        class="tb-btn tb-accent"
        aria-disabled={!canShuffleAll ? 'true' : undefined}
        onclick={handleShuffleAll}
        title={`${t('typeset.shuffleAll')} (R)`}
      >
        <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M16 3h5v5M4 20 21 3M21 16v5h-5M15 15l6 6M4 4l5 5"/></svg>
        <span>{t('typeset.shuffleAll')}</span>
      </button>
      <button
        type="button"
        class="tb-btn"
        aria-disabled={!canUndo ? 'true' : undefined}
        onclick={handleUndo}
        title={`${t('typeset.undo')} (Ctrl+Z)`}
      >
        <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M9 14 4 9l5-5"/><path d="M4 9h10.5a5.5 5.5 0 0 1 0 11H11"/></svg>
        <span>{t('typeset.undo')}</span>
        {#if history.past.length > 0}<small class="tb-count">{number(history.past.length)}</small>{/if}
      </button>
      <button
        type="button"
        class="tb-btn"
        aria-disabled={!canRedo ? 'true' : undefined}
        onclick={handleRedo}
        title={`${t('typeset.redo')} (Ctrl+Shift+Z)`}
      >
        <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m15 14 5-5-5-5"/><path d="M20 9H9.5a5.5 5.5 0 0 0 0 11H13"/></svg>
        <span>{t('typeset.redo')}</span>
      </button>
    </div>

    <span class="toolbar-sep" role="separator" aria-orientation="vertical"></span>

    <div class="toolbar-group" role="group" aria-label={t('typeset.toolbar.layout')}>
      <button
        type="button"
        class="tb-btn"
        aria-pressed={direction === 'vertical'}
        onclick={() => setDirection('vertical')}
      >{t('typeset.direction.vertical')}</button>
      <button
        type="button"
        class="tb-btn"
        aria-pressed={direction === 'horizontal'}
        onclick={() => setDirection('horizontal')}
      >{t('typeset.direction.horizontal')}</button>
      <button
        type="button"
        class="tb-btn tb-icon"
        aria-disabled={!canShrink ? 'true' : undefined}
        aria-label={t('typeset.size.smaller')}
        title={t('typeset.size.smaller')}
        onclick={() => stepSize(-1)}
      >−</button>
      <button
        type="button"
        class="tb-btn tb-icon"
        aria-disabled={!canGrow ? 'true' : undefined}
        aria-label={t('typeset.size.larger')}
        title={t('typeset.size.larger')}
        onclick={() => stepSize(1)}
      >+</button>
    </div>

    <span class="toolbar-sep" role="separator" aria-orientation="vertical"></span>

    <div class="toolbar-group" role="group" aria-label={t('typeset.toolbar.filter')}>
      <button
        type="button"
        class="tb-btn"
        aria-pressed={expand === 'grapheme'}
        onclick={toggleExpand}
      >{t('typeset.expand.grapheme')}</button>
      <select
        class="tb-select"
        aria-label={t('style.label')}
        value={style}
        onchange={e => setStyle(e.currentTarget.value)}
      >
        <option value="">{t('typeset.style.all')}</option>
        {#each FINE_STYLES as s (s)}
          <option value={s}>{t(`style.kind.${s}`)}</option>
        {/each}
      </select>
      <ImageStyleToggle {ink} onchange={onink} />
    </div>
  </div>

  <p class="visually-hidden" role="status">{statusMessage}</p>

  {#if activeText.trim()}
    <div class="typeset-stage">
      <div class="typeset-status-bar">
        {#if loading}
          <span>{t('typeset.status.loading', { done: number(settledUnique), total: number(totalUnique) })}</span>
        {:else}
          <span class="status-result">
            <span>{t('typeset.status.ready', { matched: number(matchedSlots), total: number(parsed.slots.length) })}</span>
            {#if missingSlots && !nothingFound}
              <span>{missingText()}</span>
              {#if style}<button type="button" class="status-action" onclick={() => setStyle('')}>{t('typeset.style.all')}</button>{/if}
            {/if}
            {#if failedSlots}
              <span class="status-failed">{failedText()}</span>
              <button type="button" class="status-action" onclick={() => loadCurrentPassage({ retry: true })}>{t('common.retry')}</button>
            {/if}
          </span>
        {/if}
        {#if inspectedSlot && !nothingFound}
          <span class="status-inspect">
            <strong class="script-char">{inspectedSlot.char}</strong>
            {#if inspectedCrop}
              {#if inspectedCrop.work || inspectedCrop.document_id}
                <span>{inspectedCrop.work || inspectedCrop.document_id}</span>
              {/if}
              {#if dateLabel(inspectedCrop.dating)}
                <span>{dateLabel(inspectedCrop.dating)}</span>
              {/if}
              <span>{t('typeset.info.pool', { count: inspectedPoolSize })}</span>
            {:else if loadedCodes.has(inspectedSlot.codePoint)}
              <span>{missingCell(inspectedSlot.char)}</span>
            {:else if failedCodes.has(inspectedSlot.codePoint)}
              <span>{t('typeset.cell.failed', { char: inspectedSlot.char })}</span>
            {/if}
          </span>
        {/if}
      </div>

      {#if nothingFound}
        <div class="typeset-empty" id="typeset-sheet">
          <p>{noneText()}</p>
          {#if style}<button type="button" class="tb-btn" onclick={() => setStyle('')}>{t('typeset.style.all')}</button>{/if}
        </div>
      {:else}
        <div
          id="typeset-sheet"
          class="typeset-viewport"
          class:vertical={direction === 'vertical'}
          class:horizontal={direction === 'horizontal'}
          style={`--cell-size:${cellSize}px`}
          bind:this={sheetViewportEl}
        >
          <div class="typeset-sheet" class:vertical={direction === 'vertical'} class:horizontal={direction === 'horizontal'}>
            {#each parsed.lines as line, lineIndex (lineIndex)}
              <div class="typeset-line" class:empty-line={line.length === 0}>
                {#each line as token, tokenIndex (tokenIndex)}
                  {#if token.kind === 'space'}
                    <span class="typeset-space" aria-hidden="true"></span>
                  {:else if token.kind === 'punct'}
                    <span class="typeset-punct script-char">{token.char}</span>
                  {:else}
                    {@const crop = selection[token.slotIndex] ?? null}
                    {@const pool = pools.get(token.codePoint) ?? null}
                    {@const isLoaded = loadedCodes.has(token.codePoint)}
                    {@const failed = failedCodes.has(token.codePoint)}
                    {@const rerollable = (pool?.length ?? 0) > 1}
                    <div
                      class="typeset-cell"
                      class:loading={!isLoaded && !failed}
                      class:failed={failed && !isLoaded}
                      class:missing={isLoaded && !crop}
                      class:rerollable
                      class:flashed={flashedSlot === token.slotIndex}
                      onpointerenter={() => { hoveredSlot = token.slotIndex }}
                      onfocusin={() => { hoveredSlot = token.slotIndex }}
                    >
                      {#if crop}
                        <button
                          type="button"
                          class="cell-roll"
                          aria-label={t('typeset.cell.reroll', { char: token.char })}
                          onclick={() => handleRandomizeSlot(token.slotIndex)}
                        >
                          {#key crop.id}<Glyph item={crop} class="glyph-image typeset-glyph" eager={token.slotIndex < 48} />{/key}
                        </button>
                        <button
                          type="button"
                          class="cell-inspect"
                          aria-label={t('typeset.cell.inspect', { char: token.char })}
                          title={t('typeset.cell.inspect', { char: token.char })}
                          onclick={event => openInspector(event, crop)}
                        >↗</button>
                      {:else if !isLoaded}
                        <span class="cell-placeholder script-char" aria-hidden={failed ? 'true' : undefined} title={failed ? t('typeset.cell.failed', { char: token.char }) : undefined}>{token.char}</span>
                        {#if failed}<span class="visually-hidden">{t('typeset.cell.failed', { char: token.char })}</span>{/if}
                      {:else}
                        <a
                          class="cell-missing script-char"
                          href={localize(`/?q=${encodeURIComponent(token.char)}`)}
                          title={missingCell(token.char)}
                        >{token.char}</a>
                      {/if}
                    </div>
                  {/if}
                {/each}
              </div>
            {/each}
          </div>
        </div>
      {/if}
    </div>
  {:else}
    <div class="typeset-empty">
      <p>{t('typeset.empty')}</p>
    </div>
  {/if}
</section>

<style>
  .typeset-page {
    padding: 24px 4.4vw 48px;
    display: flex;
    flex-direction: column;
    gap: 18px;
  }

  .typeset-head {
    display: flex;
    flex-direction: column;
    gap: 6px;
  }

  .typeset-head h1 {
    font-size: 28px;
    font-weight: 500;
    letter-spacing: -0.6px;
  }

  .typeset-composer {
    display: flex;
    flex-direction: column;
    gap: 10px;
    padding: 14px;
    background: var(--surface);
    border: 1px solid var(--line);
    border-radius: 10px;
  }

  .typeset-textarea {
    field-sizing: content;
    width: 100%;
    height: auto;
    min-block-size: 3lh;
    max-block-size: 10lh;
    font-family: var(--char-font);
    font-size: 16px;
    line-height: 1.65;
    padding: 10px 12px;
    resize: vertical;
    background: var(--paper);
  }

  .typeset-composer-bar {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
  }

  .typeset-presets {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 6px;
  }

  .presets-label {
    font-size: 11px;
    color: var(--muted);
    margin-inline-end: 2px;
  }

  .preset-chip {
    padding: 5px 10px;
    font-size: 12px;
    border-radius: 999px;
    background: var(--surface-subtle);
    border: 1px solid var(--line);
    color: var(--ink-soft);
  }

  .preset-chip.active {
    background: var(--accent-light);
    border-color: var(--accent);
    color: var(--accent);
  }

  .typeset-submit-group {
    display: flex;
    align-items: center;
    gap: 10px;
    margin-inline-start: auto;
  }

  .truncated-note {
    font-size: 11px;
    color: var(--uncertain);
  }

  .typeset-submit {
    padding: 9px 18px;
    gap: 8px;
  }

  .typeset-toolbar {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 8px 10px;
    padding: 10px 12px;
    background: var(--surface);
    border: 1px solid var(--line);
    border-radius: 10px;
  }

  .toolbar-group {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 6px;
  }

  .toolbar-sep {
    display: block;
    inline-size: 0;
    block-size: 20px;
    border-inline-start: 1px solid var(--line);
  }

  .tb-btn {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    gap: 6px;
    min-inline-size: 28px;
    min-block-size: 32px;
    padding: 5px 10px;
    font-size: 12px;
    border-radius: 6px;
    border: 1px solid var(--line);
    background: var(--paper);
    color: var(--ink);
  }

  .tb-icon {
    min-inline-size: 32px;
    padding-inline: 8px;
    font-size: 15px;
    line-height: 1;
  }

  .tb-accent {
    background: var(--accent-light);
    border-color: var(--accent);
    color: var(--accent);
    font-weight: 500;
  }

  .tb-btn[aria-pressed='true'] {
    background: var(--surface-selected);
    border-color: var(--ink);
    color: var(--ink);
    font-weight: 500;
  }

  .tb-btn[aria-disabled='true'] {
    opacity: 0.42;
    cursor: default;
  }

  .tb-count {
    font-size: 10px;
    color: var(--muted);
    font-variant-numeric: tabular-nums;
  }

  .tb-select {
    min-block-size: 32px;
    padding: 4px 10px;
    font-size: 12px;
    border-radius: 6px;
    border: 1px solid var(--line);
    background: var(--paper);
    color: var(--ink);
  }

  @media (hover: hover) {
    .tb-btn:not([aria-disabled='true']):hover {
      border-color: var(--line-strong);
      background: var(--surface-subtle);
    }
    .tb-accent:not([aria-disabled='true']):hover {
      background: var(--accent-hover);
    }
    .preset-chip:hover {
      border-color: var(--line-strong);
    }
  }

  @media (pointer: coarse) {
    .tb-btn,
    .tb-select {
      min-inline-size: 40px;
      min-block-size: 40px;
    }
  }

  @media (forced-colors: active) {
    .tb-btn[aria-pressed='true'] {
      border-color: Highlight;
      outline: 2px solid Highlight;
    }
    .toolbar-sep {
      border-inline-start-color: ButtonText;
    }
  }

  .typeset-stage {
    display: flex;
    flex-direction: column;
    gap: 10px;
  }

  .typeset-status-bar {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 8px 16px;
    font-size: 12px;
    color: var(--muted);
    min-block-size: 20px;
    font-variant-numeric: tabular-nums;
  }

  .status-result {
    display: inline-flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 4px 12px;
  }

  .status-failed {
    color: var(--uncertain);
  }

  .status-action {
    padding: 4px 10px;
    font-size: 12px;
    border-radius: 6px;
    border: 1px solid var(--line);
    background: var(--surface);
    color: var(--ink);
  }

  .status-inspect {
    display: inline-flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 8px;
    color: var(--ink-soft);
  }

  .status-inspect strong {
    font-size: 15px;
    color: var(--ink);
  }

  .typeset-viewport {
    background: var(--surface-tile);
    border: 1px solid var(--line);
    border-radius: 10px;
    padding: 28px 24px;
    overflow-x: auto;
  }

  .typeset-viewport.vertical {
    display: flex;
    justify-content: safe flex-end;
    min-block-size: calc(var(--cell-size) * 7 + 56px);
  }

  .typeset-sheet.vertical {
    writing-mode: vertical-rl;
    display: flex;
    flex-direction: column;
    gap: 18px;
    max-height: min(74vh, calc(var(--cell-size) * 14));
  }

  .typeset-sheet.horizontal {
    writing-mode: horizontal-tb;
    display: flex;
    flex-direction: column;
    gap: 14px;
  }

  .typeset-line {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 4px;
  }

  .typeset-line.empty-line {
    min-inline-size: calc(var(--cell-size) * 0.5);
    min-block-size: calc(var(--cell-size) * 0.5);
  }

  .typeset-space {
    display: block;
    inline-size: calc(var(--cell-size) * 0.5);
    block-size: calc(var(--cell-size) * 0.5);
    flex-shrink: 0;
  }

  .typeset-punct {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    inline-size: calc(var(--cell-size) * 0.55);
    block-size: calc(var(--cell-size) * 0.55);
    font-size: calc(var(--cell-size) * 0.42);
    color: var(--muted);
    user-select: none;
    flex-shrink: 0;
  }

  .typeset-cell {
    position: relative;
    writing-mode: horizontal-tb;
    width: var(--cell-size);
    height: var(--cell-size);
    flex-shrink: 0;
    border-radius: 6px;
    border: 1px solid transparent;
    display: flex;
    align-items: center;
    justify-content: center;
  }

  @media (prefers-reduced-motion: no-preference) {
    .typeset-cell {
      transition: border-color 0.14s ease, background-color 0.14s ease, transform 0.14s ease;
    }
    .typeset-cell.flashed {
      transform: scale(0.93);
    }
  }

  .typeset-cell.loading {
    background: var(--surface-sunken);
    border-color: var(--line);
  }

  .typeset-cell.missing {
    border: 1px dashed var(--line-strong);
    background: var(--surface-subtle);
  }

  .typeset-cell.failed {
    border: 1px dashed var(--uncertain);
  }

  .cell-roll {
    width: 100%;
    height: 100%;
    padding: 4px;
    border: 0;
    border-radius: 6px;
    background: transparent;
    display: flex;
    align-items: center;
    justify-content: center;
  }

  .typeset-cell:not(.rerollable) .cell-roll {
    cursor: default;
  }

  :global(.typeset-glyph) {
    display: block;
    width: 100%;
    height: 100%;
    max-width: 100%;
    max-height: 100%;
  }

  .cell-inspect {
    position: absolute;
    top: 2px;
    right: 2px;
    width: 22px;
    height: 22px;
    padding: 0;
    border: 1px solid var(--line);
    border-radius: 4px;
    background: var(--surface);
    color: var(--muted);
    font-size: 11px;
    line-height: 1;
    display: grid;
    place-items: center;
    opacity: 0;
  }

  @media (hover: hover) {
    .typeset-cell.rerollable:hover {
      border-color: var(--accent);
      background: var(--accent-tile);
    }
    .typeset-cell:hover .cell-inspect {
      opacity: 1;
    }
    .cell-inspect:hover {
      color: var(--ink);
      border-color: var(--line-strong);
    }
  }

  .typeset-cell:focus-within .cell-inspect {
    opacity: 1;
  }

  .cell-placeholder,
  .cell-missing {
    width: 100%;
    height: 100%;
    display: grid;
    place-items: center;
    font-size: calc(var(--cell-size) * 0.46);
    color: var(--muted);
  }

  .cell-placeholder {
    opacity: 0.45;
  }

  .typeset-empty {
    display: grid;
    justify-items: center;
    gap: 14px;
    padding: 64px 20px;
    text-align: center;
    background: var(--surface-tile);
    border: 1px dashed var(--line);
    border-radius: 10px;
    color: var(--muted);
    font-size: 14px;
  }

  @media (max-width: 700px) {
    .typeset-page {
      padding: 16px 20px 36px;
    }
    .typeset-viewport {
      padding: 18px 14px;
    }
    .typeset-sheet.vertical {
      max-height: min(65vh, calc(var(--cell-size) * 10));
    }
  }
</style>
