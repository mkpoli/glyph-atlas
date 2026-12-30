<script>
  import { onMount } from 'svelte'
  import FormText from './FormText.svelte'
  import Glyph from './Glyph.svelte'
  import IdsPick from './IdsPick.svelte'
  import ReferenceGlyph from './ReferenceGlyph.svelte'
  import { isDescription } from '../lib/ids.js'
  import { t } from '../lib/i18n.svelte.js'

  let {
    units = [],
    page = null,
    unionBox = null,
    getBox = u => u?.box,
    getChar = u => u?.character ?? '',
    getSeq = () => null,
    getGlyphItem = u => u,
    getCropBox = () => null,
    lockTarget = false,
    busy = false,
    error = '',
    onconfirm = null,
    onclose = null,
  } = $props()

  let dialog = $state(null)
  let targetId = $state('')
  let character = $state('')
  let userEditedChar = false

  // Initialize surviving target and suggested character from the selected units.
  $effect(() => {
    if (!units.length) return
    if (lockTarget) {
      targetId = units[0].id
    } else if (!targetId || !units.some(u => u.id === targetId)) {
      targetId = units[0].id
    }
    if (!userEditedChar) {
      const target = units.find(u => u.id === targetId) ?? units[0]
      const firstChar = getChar(target) || units.map(getChar).find(Boolean) || ''
      character = firstChar
    }
  })

  const targetUnit = $derived(units.find(u => u.id === targetId) ?? units[0] ?? null)
  const sourceUnits = $derived(targetUnit ? units.filter(u => u.id !== targetUnit.id) : [])
  const distinctChars = $derived.by(() => {
    const seen = new Set()
    const list = []
    for (const u of units) {
      const ch = (getChar(u) ?? '').trim()
      if (ch && !seen.has(ch)) {
        seen.add(ch)
        list.push(ch)
      }
    }
    return list
  })

  const previewViewBox = $derived.by(() => {
    if (!unionBox || !page?.width || !page?.height) return null
    const pad = Math.round(Math.max(unionBox.w, unionBox.h) * 0.16)
    const vx = Math.max(0, unionBox.x - pad)
    const vy = Math.max(0, unionBox.y - pad)
    const vw = Math.min(page.width - vx, unionBox.w + pad * 2)
    const vh = Math.min(page.height - vy, unionBox.h + pad * 2)
    return `${vx} ${vy} ${vw} ${vh}`
  })

  function pickTarget(unit) {
    if (lockTarget) return
    targetId = unit.id
    if (!userEditedChar) {
      const ch = getChar(unit)
      if (ch) character = ch
    }
  }

  function handleSubmit(e) {
    e.preventDefault()
    if (busy || !targetUnit || sourceUnits.length < 1) return
    onconfirm?.({
      target: targetUnit,
      sources: sourceUnits,
      character: character.trim(),
    })
  }

  function requestClose() {
    if (busy) return
    dialog?.close()
  }

  onMount(() => {
    if (!dialog) return
    dialog.showModal()

    // Fallback light-dismiss when `closedby="any"` is unsupported (e.g. Safari).
    let cleanupBackdrop = null
    if (!('closedBy' in HTMLDialogElement.prototype)) {
      const outside = e => {
        const r = dialog.getBoundingClientRect()
        return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom
      }
      let pressedOutside = false
      const onDown = e => { pressedOutside = outside(e) }
      const onUp = e => { if (pressedOutside && outside(e) && !busy) dialog.close() }
      dialog.addEventListener('pointerdown', onDown)
      dialog.addEventListener('pointerup', onUp)
      cleanupBackdrop = () => {
        dialog.removeEventListener('pointerdown', onDown)
        dialog.removeEventListener('pointerup', onUp)
      }
    }
    return () => cleanupBackdrop?.()
  })
</script>

<dialog
  class="page-merge-dialog"
  bind:this={dialog}
  closedby="any"
  aria-labelledby="page-merge-title"
  oncancel={e => { if (busy) e.preventDefault() }}
  onclose={() => {
    if (dialog) dialog.returnValue = ''
    onclose?.()
  }}
>
  <form class="merge-form" onsubmit={handleSubmit}>
    <header class="merge-head">
      <h1 id="page-merge-title">{t('pages.merge.previewTitle')}</h1>
      <button type="button" class="icon-button" aria-label={t('common.close')} disabled={busy} onclick={requestClose}>×</button>
    </header>

    <div class="merge-visual">
      <div class="merge-sources" role="radiogroup" aria-label={t('pages.merge.surviving')}>
        <span class="merge-section-label">{t('pages.merge.selectedList', { count: units.length })}</span>
        <div class="merge-source-list">
          {#each units as unit (unit.id)}
            {@const seq = getSeq(unit)}
            {@const ch = getChar(unit)}
            {@const isTarget = unit.id === targetUnit?.id}
            <button
              type="button"
              role="radio"
              aria-checked={isTarget}
              class="merge-source-card"
              class:target={isTarget}
              class:locked={lockTarget}
              disabled={busy || (lockTarget && !isTarget)}
              onclick={() => pickTarget(unit)}
            >
              <span class="merge-source-thumb" style:background={unit.tone ?? undefined}>
                <Glyph item={getGlyphItem(unit)} cropBox={getCropBox(unit)} alt="" />
              </span>
              <span class="merge-source-meta">
                <span class="merge-source-char">
                  {#if isDescription(ch)}
                    <FormText text={ch} inline card={false} />
                  {:else if ch}
                    {ch}
                  {:else}
                    <span class="muted">?</span>
                  {/if}
                </span>
                <span class="merge-source-id">{#if seq !== null}#{seq + 1} · {/if}<code>{unit.id}</code></span>
              </span>
              {#if isTarget}
                <span class="merge-keep-badge">{t('pages.merge.keepId')}</span>
              {/if}
            </button>
          {/each}
        </div>
      </div>

      <div class="merge-arrow" aria-hidden="true">→</div>

      <div class="merge-result">
        <span class="merge-section-label">{t('pages.merge.resultPreview')}</span>
        {#if page?.image_url && unionBox && previewViewBox}
          <figure class="merge-preview-frame">
            <svg viewBox={previewViewBox} preserveAspectRatio="xMidYMid meet" role="img" aria-label={t('pages.merge.resultPreview')}>
              <image href={page.image_url} width={page.width} height={page.height} />
              {#each units as unit (unit.id)}
                {@const b = getBox(unit)}
                {#if b}
                  <rect
                    x={b.x} y={b.y} width={b.w} height={b.h}
                    class="merge-piece-outline"
                    vector-effect="non-scaling-stroke"
                  />
                {/if}
              {/each}
              <rect
                x={unionBox.x} y={unionBox.y} width={unionBox.w} height={unionBox.h}
                class="merge-union-outline"
                vector-effect="non-scaling-stroke"
              />
            </svg>
          </figure>
        {/if}
        {#if unionBox}
          <div class="merge-coords">{unionBox.x}, {unionBox.y} · {unionBox.w}×{unionBox.h}</div>
        {/if}
      </div>
    </div>

    <div class="merge-target-char">
      <label class="merge-char-field" for="page-merge-char-input">
        <span class="merge-section-label">{t('pages.merge.mergeInto')}</span>
        <div class="merge-char-row">
          <span class="merge-char-preview" aria-hidden="true">
            {#if isDescription(character.trim())}
              <FormText text={character.trim()} inline card={false} />
            {:else if character.trim()}
              <ReferenceGlyph char={character.trim()} size="md" />
            {:else}
              <span class="muted">?</span>
            {/if}
          </span>
          <!-- svelte-ignore a11y_autofocus -->
          <input
            id="page-merge-char-input"
            type="text"
            maxlength="640"
            autofocus
            disabled={busy}
            value={character}
            placeholder={t('pages.box.unidentified')}
            oninput={e => { userEditedChar = true; character = e.currentTarget.value }}
          />
          {#if character}
            <button
              type="button"
              class="merge-clear-btn"
              disabled={busy}
              aria-label={t('pages.box.leaveUnidentified')}
              title={t('pages.box.leaveUnidentified')}
              onclick={() => { userEditedChar = true; character = '' }}
            >×</button>
          {/if}
        </div>
      </label>

      <div class="merge-char-tools">
        <IdsPick
          char={character}
          disabled={busy}
          onuse={seq => { userEditedChar = true; character = seq }}
        />
        {#if distinctChars.length > 0}
          <div class="merge-char-chips" role="group" aria-label={t('pages.merge.existingChars')}>
            {#each distinctChars as ch (ch)}
              <button
                type="button"
                class="merge-chip"
                class:active={character.trim() === ch}
                disabled={busy}
                onclick={() => { userEditedChar = true; character = ch }}
              >
                {#if isDescription(ch)}<FormText text={ch} inline card={false} />{:else}{ch}{/if}
              </button>
            {/each}
          </div>
        {/if}
      </div>
    </div>

    {#if targetUnit && sourceUnits.length > 0}
      <p class="merge-id-summary">
        {t('pages.merge.idSummary', {
          target: targetUnit.id,
          sources: sourceUnits.map(u => u.id).join(', '),
        })}
      </p>
    {/if}

    {#if error}
      <div class="error-message" role="alert">{error}</div>
    {/if}

    <footer class="merge-footer">
      <button type="button" class="merge-cancel" disabled={busy} onclick={requestClose}>
        {t('common.cancel')}
      </button>
      <button type="submit" class="merge-confirm" disabled={busy || !targetUnit || sourceUnits.length < 1}>
        {#if busy}
          {t('common.saving')}
        {:else if character.trim()}
          {t('pages.merge.confirmAs', { count: units.length, character: character.trim() })}
        {:else}
          {t('character.merge.confirm', { count: units.length })}
        {/if}
      </button>
    </footer>
  </form>
</dialog>

<style>
  dialog.page-merge-dialog {
    padding: 0;
    border: 1px solid var(--line-strong);
    border-radius: 12px;
    background: var(--surface);
    color: var(--ink);
    width: min(560px, calc(100vw - 32px));
    max-height: calc(100dvh - 32px);
    box-shadow: 0 20px 48px rgba(0, 0, 0, .28);
    margin: auto;
  }
  dialog.page-merge-dialog:modal {
    overscroll-behavior: contain;
  }
  dialog.page-merge-dialog::backdrop {
    background: rgba(0, 0, 0, .48);
    overflow: hidden;
    overscroll-behavior: contain;
  }
  .merge-form {
    display: grid;
    gap: 14px;
    padding: 18px 20px;
  }
  .merge-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
  }
  .merge-head h1 {
    margin: 0;
    font-size: 16px;
    font-weight: 600;
    color: var(--ink);
  }
  .icon-button {
    width: 30px;
    height: 30px;
    padding: 0;
    border: 1px solid transparent;
    border-radius: 6px;
    background: transparent;
    color: var(--muted);
    font-size: 18px;
    line-height: 1;
    cursor: pointer;
  }
  .icon-button:hover:not(:disabled) {
    background: var(--surface-badge);
    color: var(--ink);
  }
  .merge-section-label {
    display: block;
    font-size: 11px;
    font-weight: 600;
    letter-spacing: .02em;
    color: var(--muted);
    margin-bottom: 6px;
  }
  .merge-visual {
    display: grid;
    grid-template-columns: minmax(0, 1fr) auto 176px;
    gap: 12px;
    align-items: start;
  }
  .merge-source-list {
    display: grid;
    gap: 6px;
    max-height: 220px;
    overflow: auto;
  }
  .merge-source-card {
    display: flex;
    align-items: center;
    gap: 8px;
    width: 100%;
    padding: 6px 8px;
    border: 1px solid var(--line);
    border-radius: 8px;
    background: var(--surface-badge);
    color: var(--ink);
    text-align: left;
    cursor: pointer;
    font: inherit;
    font-size: 12px;
  }
  .merge-source-card:hover:not(:disabled) {
    border-color: var(--accent);
  }
  .merge-source-card.target {
    border-color: var(--accent-solid);
    background: var(--accent-light);
  }
  .merge-source-thumb {
    width: 32px;
    height: 32px;
    flex: none;
    display: flex;
    align-items: center;
    justify-content: center;
    border-radius: 5px;
    background: var(--surface-tile);
    overflow: hidden;
  }
  .merge-source-thumb :global(img) {
    width: 100%;
    height: 100%;
    object-fit: contain;
  }
  .merge-source-meta {
    flex: 1;
    min-width: 0;
    display: grid;
    gap: 1px;
  }
  .merge-source-char {
    font-family: var(--char-font);
    font-size: 15px;
    line-height: 1.2;
  }
  .merge-source-id {
    font-size: 10px;
    color: var(--muted);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .merge-source-id code {
    font-family: ui-monospace, SFMono-Regular, Consolas, monospace;
  }
  .merge-keep-badge {
    flex: none;
    font-size: 10px;
    font-weight: 600;
    padding: 2px 6px;
    border-radius: 999px;
    background: var(--accent-solid);
    color: var(--on-color);
  }
  .merge-arrow {
    align-self: center;
    font-size: 18px;
    color: var(--muted);
    padding-top: 18px;
  }
  .merge-result {
    display: grid;
    justify-items: center;
  }
  .merge-result .merge-section-label {
    justify-self: start;
  }
  .merge-preview-frame {
    margin: 0;
    width: 176px;
    height: 176px;
    padding: 8px;
    border: 1px solid var(--line);
    border-radius: 10px;
    background: light-dark(#f4f1ea, #1e1d1a);
    display: flex;
    align-items: center;
    justify-content: center;
  }
  .merge-preview-frame svg {
    width: 100%;
    height: 100%;
    display: block;
  }
  .merge-piece-outline {
    fill: none;
    stroke: light-dark(#c07c00, #e5a93c);
    stroke-width: 1.5;
    stroke-dasharray: 4 3;
    opacity: .85;
  }
  .merge-union-outline {
    fill: none;
    stroke: var(--accent-solid);
    stroke-width: 2.5;
  }
  .merge-coords {
    margin-top: 6px;
    font-size: 11px;
    color: var(--muted);
    font-variant-numeric: tabular-nums;
  }
  .merge-target-char {
    display: grid;
    gap: 8px;
    padding-top: 4px;
    border-top: 1px solid var(--line);
  }
  .merge-char-field {
    display: grid;
    gap: 0;
  }
  .merge-char-row {
    display: flex;
    align-items: center;
    gap: 8px;
  }
  .merge-char-preview {
    width: 42px;
    height: 42px;
    flex: none;
    display: flex;
    align-items: center;
    justify-content: center;
    border: 1px solid var(--line);
    border-radius: 8px;
    background: var(--surface-tile);
    font-family: var(--char-font);
    font-size: 24px;
  }
  .merge-char-row input {
    flex: 1;
    min-width: 0;
    min-block-size: 38px;
    padding: 6px 10px;
    border: 1px solid var(--line);
    border-radius: 7px;
    background: var(--surface);
    color: var(--ink);
    font-family: var(--char-font);
    font-size: 18px;
  }
  .merge-clear-btn {
    width: 32px;
    height: 36px;
    flex: none;
    padding: 0;
    font-size: 16px;
    color: var(--muted);
  }
  .merge-char-tools {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 8px;
  }
  .merge-char-chips {
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
  }
  .merge-chip {
    min-block-size: 28px;
    padding: 2px 10px;
    border: 1px solid var(--line);
    border-radius: 999px;
    background: var(--surface-badge);
    color: var(--ink);
    font-family: var(--char-font);
    font-size: 14px;
    cursor: pointer;
  }
  .merge-chip.active {
    border-color: var(--accent-solid);
    background: var(--accent-light);
    color: var(--accent);
    font-weight: 600;
  }
  .merge-id-summary {
    margin: 0;
    font-size: 11px;
    color: var(--muted);
    font-family: ui-monospace, SFMono-Regular, Consolas, monospace;
    word-break: break-all;
  }
  .merge-footer {
    display: flex;
    justify-content: flex-end;
    gap: 8px;
    padding-top: 6px;
    border-top: 1px solid var(--line);
  }
  .merge-cancel {
    min-block-size: 34px;
    padding: 6px 14px;
    font-size: 13px;
  }
  .merge-confirm {
    min-block-size: 34px;
    padding: 6px 16px;
    font-size: 13px;
    font-weight: 600;
    background: var(--accent-solid);
    border-color: var(--accent-solid);
    color: var(--on-color);
  }
  .muted {
    color: var(--muted);
  }
  @media (max-width: 560px) {
    .merge-visual {
      grid-template-columns: 1fr;
    }
    .merge-arrow {
      justify-self: center;
      padding: 0;
      transform: rotate(90deg);
    }
    .merge-result {
      justify-items: stretch;
    }
    .merge-preview-frame {
      width: 100%;
      height: 160px;
    }
  }
</style>
