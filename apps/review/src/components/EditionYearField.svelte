<script>
  import { t } from '$lib/i18n.svelte.js'
  import { composeEditionYear, parseEditionYear } from '$lib/editionYear.js'

  // `value` is the date as the roadmap stores it (`1501`, `1573/1620`, either with a trailing `?`), `''` when no
  // year is typed and null while the years typed are no date. `stated` is the date the edition label gives.
  let { value = $bindable(''), stated = null, label = true } = $props()

  const id = $props.id()
  const given = parseEditionYear(value)
  let first = $state(given ? String(given.start) : '')
  let last = $state(given && given.end !== given.start ? String(given.end) : '')
  let doubtful = $state(given?.uncertain ?? false)
  let settled = $state(false)

  const labelled = $derived(parseEditionYear(stated))
  const typed = $derived(Boolean(first.trim() || last.trim()))
  const invalid = $derived(settled && value === null)

  function compose() {
    value = composeEditionYear(first, last, doubtful)
    if (value !== null) settled = false
  }

  function toggleDoubt() {
    if (!typed && labelled) {
      first = String(labelled.start)
      last = labelled.end === labelled.start ? '' : String(labelled.end)
      doubtful = true
    } else doubtful = !doubtful
    compose()
  }
</script>

<div class="year-field" role="group" aria-label={label ? undefined : t('roadmap.year')} aria-labelledby={label ? `${id}-label` : undefined}>
  {#if label}<span id="{id}-label">{t('roadmap.year')}</span>{/if}
  <div class="year-row">
    <input type="text" inputmode="numeric" maxlength="4" autocomplete="off" bind:value={first} oninput={compose} onchange={() => { settled = true }} placeholder={!typed && labelled ? String(labelled.start) : ''} aria-label={t('roadmap.year.first')} aria-invalid={invalid} aria-describedby={invalid ? `${id}-error` : undefined} />
    <span aria-hidden="true">–</span>
    <input type="text" inputmode="numeric" maxlength="4" autocomplete="off" bind:value={last} oninput={compose} onchange={() => { settled = true }} placeholder={!typed && labelled && labelled.end !== labelled.start ? String(labelled.end) : ''} aria-label={t('roadmap.year.last')} aria-invalid={invalid} aria-describedby={invalid ? `${id}-error` : undefined} />
    <button type="button" class="doubt" aria-pressed={doubtful && typed} disabled={!typed && !labelled} onclick={toggleDoubt}><span aria-hidden="true">?</span>{t('roadmap.year.doubtful')}</button>
  </div>
  {#if invalid}<span class="year-error" id="{id}-error" role="alert">{t('roadmap.year.invalid')}</span>{/if}
</div>

<style>
  .year-field { display: flex; flex-direction: column; gap: 4px; font-size: 11px; color: var(--muted); }
  .year-row { display: flex; align-items: center; gap: 6px; }
  .year-row input { width: 60px; padding: 6px 9px; border: 1px solid var(--line); border-radius: 7px; background: var(--bg); color: var(--ink); font-size: 13px; font-variant-numeric: tabular-nums; }
  .year-row input[aria-invalid='true'] { border-color: var(--wrong); }
  .doubt { display: inline-flex; align-items: center; gap: 5px; margin-inline-start: 2px; padding: 6px 10px; border-radius: 7px; background: transparent; color: var(--muted); font-size: 12px; white-space: nowrap; }
  .doubt span { font-weight: 700; }
  .doubt:not(:disabled):hover { border-color: var(--accent); color: var(--accent); }
  .doubt[aria-pressed='true'] { border-color: var(--accent); background: var(--accent-light); color: var(--accent); }
  .year-error { color: var(--wrong); }
</style>
