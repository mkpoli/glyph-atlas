<script>
  /**
   * Multiselect material filter popover for Quick Review.
   *
   * Uses the native Popover API (`popover="auto"`) with CSS Anchor Positioning gated in
   * `@supports (position-area: block-end)` so the panel flips cleanly at viewport edges
   * without custom JS positioning.
   */
  import { t, locale } from '../lib/i18n.svelte.js'
  import { QUIZ_MATERIALS, materialsFromScope, scopeFromMaterials } from '../lib/reviewRounds.js'

  let { value = 'not:printed/type', disabled = false, onchange = () => {} } = $props()

  const panelId = 'quiz-material-panel'
  const selected = $derived(materialsFromScope(value))
  const selectedSet = $derived(new Set(selected))
  const allSelected = $derived(selected.length === QUIZ_MATERIALS.length)

  const labelFor = kind => t(`production.kind.${kind.replaceAll('/', '_')}`)

  const summary = $derived.by(() => {
    if (allSelected) return t('quiz.material.all')
    if (selected.length <= 2) {
      const names = selected.map(labelFor)
      try {
        return new Intl.ListFormat(locale(), { style: 'narrow', type: 'conjunction' }).format(names)
      } catch {
        return names.join(', ')
      }
    }
    return t('quiz.material.selectedCount', { count: selected.length, total: QUIZ_MATERIALS.length })
  })

  function toggle(kind) {
    const next = new Set(selectedSet)
    if (next.has(kind)) {
      if (next.size <= 1) return
      next.delete(kind)
    } else {
      next.add(kind)
    }
    const nextScope = scopeFromMaterials(next)
    if (nextScope !== value) onchange(nextScope)
  }

  function selectAll() {
    if (allSelected) return
    onchange('all')
  }
</script>

<div class="material-filter">
  <span class="material-filter-label" id="quiz-material-label">{t('quiz.material.label')}</span>
  <button
    type="button"
    class="material-trigger"
    popovertarget={panelId}
    aria-labelledby="quiz-material-label quiz-material-value"
    {disabled}
  >
    <span id="quiz-material-value" class="material-value">{summary}</span>
    <span class="material-caret" aria-hidden="true">▾</span>
  </button>
  <div id={panelId} popover="auto" class="material-panel">
    <div class="material-list" role="group" aria-label={t('quiz.material.aria')}>
      {#each QUIZ_MATERIALS as kind (kind)}
        {@const checked = selectedSet.has(kind)}
        {@const locked = checked && selected.length === 1}
        <label class="material-option" class:checked class:locked>
          <input
            type="checkbox"
            {checked}
            disabled={locked}
            onchange={() => toggle(kind)}
          />
          <span>{labelFor(kind)}</span>
        </label>
      {/each}
    </div>
    {#if !allSelected}
      <div class="material-footer">
        <button type="button" class="material-all" onclick={selectAll}>{t('quiz.material.all')}</button>
      </div>
    {/if}
  </div>
</div>

<style>
  .material-filter {
    display: inline-flex;
    align-items: center;
    gap: 10px;
    font-size: 12px;
    color: var(--muted);
  }

  .material-trigger {
    display: inline-flex;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    min-width: 13em;
    max-width: 100%;
    padding: 7px 12px;
    border: 1px solid var(--line);
    border-radius: 6px;
    background: var(--surface);
    color: var(--ink);
    font: inherit;
    cursor: pointer;
    anchor-name: --quiz-material-trigger;
  }

  .material-trigger:hover:not(:disabled) {
    border-color: var(--line-strong);
  }

  .material-trigger:focus-visible {
    outline: 3px solid var(--focus-ring);
    outline-offset: 2px;
  }

  .material-trigger:disabled {
    cursor: default;
    opacity: .55;
  }

  .material-value {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .material-caret {
    color: var(--muted);
    font-size: 11px;
    flex-shrink: 0;
  }

  .material-panel {
    min-width: 15em;
    max-width: min(22em, calc(100vw - 24px));
    padding: 6px;
    border: 1px solid var(--line);
    border-radius: 9px;
    background: var(--surface);
    color: var(--ink);
    box-shadow: 0 12px 30px var(--shadow-menu);
    font-size: 12px;
  }

  @supports (position-area: block-end) {
    .material-panel {
      position-anchor: --quiz-material-trigger;
      inset: auto;
      margin: 4px 0 0;
      position-area: block-end span-inline-end;
      position-try-fallbacks: flip-block, flip-inline, flip-block flip-inline;
    }
  }

  .material-list {
    display: flex;
    flex-direction: column;
    gap: 2px;
  }

  .material-option {
    display: flex;
    align-items: center;
    gap: 8px;
    padding: 7px 10px;
    border-radius: 5px;
    color: var(--ink);
    cursor: pointer;
    user-select: none;
  }

  .material-option:hover:not(.locked) {
    background: var(--accent-hover);
    color: var(--accent);
  }

  .material-option.checked {
    font-weight: 500;
  }

  .material-option.locked {
    cursor: default;
    opacity: .65;
  }

  .material-option input[type='checkbox'] {
    accent-color: var(--accent-solid);
    margin: 0;
    cursor: inherit;
  }

  .material-footer {
    margin-top: 6px;
    padding-top: 6px;
    border-top: 1px solid var(--line);
    display: flex;
    justify-content: flex-end;
  }

  .material-all {
    border: 0;
    background: transparent;
    padding: 4px 8px;
    border-radius: 5px;
    font-size: 11px;
    color: var(--accent);
    cursor: pointer;
  }

  .material-all:hover {
    background: var(--accent-hover);
  }
</style>
