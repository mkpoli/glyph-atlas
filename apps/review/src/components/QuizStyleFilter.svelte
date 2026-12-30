<script>
  /**
   * Multiselect script style filter popover for Quick Review.
   *
   * Mirrors MaterialFilter using the native Popover API (`popover="auto"`) with CSS Anchor
   * Positioning gated in `@supports (position-area: block-end)`.
   */
  import { locale, t } from '../lib/i18n.svelte.js'
  import { QUIZ_STYLES, stylesFromScope, scopeFromStyles } from '../lib/reviewRounds.js'

  let { value = '', disabled = false, onchange = () => {} } = $props()

  const panelId = 'quiz-style-panel'
  const selected = $derived(stylesFromScope(value))
  const selectedSet = $derived(new Set(selected))
  const allSelected = $derived(selected.length === QUIZ_STYLES.length)

  const labelFor = style => t(`style.kind.${style}`)
  const descFor = style => t(`styleFilter.desc.${style}`)

  const summary = $derived.by(() => {
    if (allSelected) return t('styleFilter.all')
    if (selected.length === QUIZ_STYLES.length - 1) {
      const excluded = QUIZ_STYLES.find(style => !selectedSet.has(style))
      return t('quiz.style.except', { style: labelFor(excluded) })
    }
    if (selected.length <= 2) {
      try {
        return new Intl.ListFormat(locale(), { style: 'short', type: 'conjunction' }).format(selected.map(labelFor))
      } catch {
        return selected.map(labelFor).join(' · ')
      }
    }
    return `${labelFor(selected[0])} +${selected.length - 1}`
  })

  function toggle(style) {
    const next = new Set(selectedSet)
    if (next.has(style)) {
      if (next.size <= 1) return
      next.delete(style)
    } else {
      next.add(style)
    }
    const nextScope = scopeFromStyles(next)
    if (nextScope !== value) onchange(nextScope)
  }

  function selectAll() {
    if (allSelected) return
    onchange('')
  }
</script>

<div class="style-scope-filter">
  <span class="style-scope-label" id="quiz-style-label">{t('styleFilter.label')}</span>
  <button
    type="button"
    class="style-scope-trigger"
    popovertarget={panelId}
    aria-labelledby="quiz-style-label quiz-style-value"
    {disabled}
  >
    <span id="quiz-style-value" class="style-scope-value">{summary}</span>
    <span class="style-scope-caret" aria-hidden="true">▾</span>
  </button>
  <div id={panelId} popover="auto" class="style-scope-panel">
    <div class="style-scope-list" role="group" aria-label={t('quiz.style.aria')}>
      {#each QUIZ_STYLES as style (style)}
        {@const checked = selectedSet.has(style)}
        {@const locked = checked && selected.length === 1}
        <label class="style-scope-option" class:checked class:locked={locked || disabled} title={descFor(style)}>
          <input
            type="checkbox"
            {checked}
            disabled={disabled || locked}
            onchange={() => toggle(style)}
          />
          <span class="style-scope-option-text">
            <span>{labelFor(style)}</span>
          </span>
        </label>
      {/each}
    </div>
    {#if !allSelected}
      <div class="style-scope-footer">
        <button type="button" class="style-scope-all" {disabled} onclick={selectAll}>{t('styleFilter.all')}</button>
      </div>
    {/if}
  </div>
</div>

<style>
  .style-scope-filter {
    display: inline-flex;
    align-items: center;
    gap: 10px;
    font-size: 12px;
    color: var(--muted);
  }

  .style-scope-trigger {
    display: inline-flex;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    min-width: 11em;
    max-width: 100%;
    padding: 7px 12px;
    border: 1px solid var(--line);
    border-radius: 6px;
    background: var(--surface);
    color: var(--ink);
    font: inherit;
    cursor: pointer;
    anchor-name: --quiz-style-trigger;
  }

  .style-scope-trigger:hover:not(:disabled) {
    border-color: var(--line-strong);
  }

  .style-scope-trigger:focus-visible {
    outline: 3px solid var(--focus-ring);
    outline-offset: 2px;
  }

  .style-scope-trigger:disabled {
    cursor: default;
    opacity: .55;
  }

  .style-scope-value {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .style-scope-caret {
    color: var(--muted);
    font-size: 11px;
    flex-shrink: 0;
  }

  .style-scope-panel {
    min-width: 16em;
    max-width: min(24em, calc(100vw - 24px));
    padding: 6px;
    border: 1px solid var(--line);
    border-radius: 9px;
    background: var(--surface);
    color: var(--ink);
    box-shadow: 0 12px 30px var(--shadow-menu);
    font-size: 12px;
  }

  @supports (position-area: block-end) {
    .style-scope-panel {
      position-anchor: --quiz-style-trigger;
      inset: auto;
      margin: 4px 0 0;
      position-area: block-end span-inline-end;
      position-try-fallbacks: flip-block, flip-inline, flip-block flip-inline;
    }
  }

  .style-scope-list {
    display: flex;
    flex-direction: column;
    gap: 2px;
  }

  .style-scope-option {
    display: flex;
    align-items: flex-start;
    gap: 8px;
    padding: 7px 10px;
    border-radius: 5px;
    color: var(--ink);
    cursor: pointer;
    user-select: none;
  }

  .style-scope-option:hover:not(.locked) {
    background: var(--accent-hover);
    color: var(--accent);
  }

  .style-scope-option.checked {
    font-weight: 500;
  }

  .style-scope-option.locked {
    cursor: default;
    opacity: .65;
  }

  .style-scope-option input[type='checkbox'] {
    accent-color: var(--accent-solid);
    margin: 2px 0 0;
    cursor: inherit;
    flex-shrink: 0;
  }

  .style-scope-option-text {
    display: flex;
    flex-direction: column;
    gap: 1px;
    min-width: 0;
  }

  .style-scope-option-text small {
    font-size: 10px;
    font-weight: 400;
    color: var(--muted);
  }

  .style-scope-footer {
    margin-top: 6px;
    padding-top: 6px;
    border-top: 1px solid var(--line);
    display: flex;
    justify-content: flex-end;
  }

  .style-scope-all {
    border: 0;
    background: transparent;
    padding: 4px 8px;
    border-radius: 5px;
    font-size: 11px;
    color: var(--accent);
    cursor: pointer;
  }

  .style-scope-all:hover {
    background: var(--accent-hover);
  }
</style>
