<script>
  import { tick } from 'svelte'
  import EditionYearField from '$components/EditionYearField.svelte'
  import { t } from '$lib/i18n.svelte.js'
  import { formatEditionYear, statedEditionYear } from '$lib/editionYear.js'

  // `target` says where the date is saved (`editionYearTargets`).
  let { edition, target, onsaved } = $props()

  let open = $state(false)
  let value = $state('')
  let saving = $state(false)
  let error = $state('')
  let form = $state()

  const current = $derived(edition.year ?? '')
  // A submission without a year of its own takes the one its label states; the emptied field shows it.
  const stated = $derived(target.submission ? statedEditionYear(edition.edition) : null)
  const shown = $derived(formatEditionYear(current))

  const focusTag = () => tick().then(() => [...document.querySelectorAll('[data-year-of]')].find(tag => tag.dataset.yearOf === target.key)?.focus())

  async function edit() {
    value = current
    error = ''
    open = true
    await tick()
    form?.querySelector('input')?.focus()
  }

  function close() {
    open = false
    focusTag()
  }

  async function save(event) {
    event.preventDefault()
    if (value === null || saving) return
    if (value === current) return close()
    saving = true
    error = ''
    try {
      const response = edition.id
        ? await fetch(`/api/roadmap/editions/${encodeURIComponent(edition.id)}`, { method: 'PATCH', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ year: value || '' }) })
        : target.submission
          ? await fetch(`/api/roadmap/submissions/${encodeURIComponent(target.submission)}`, { method: 'PATCH', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ year: value || null }) })
          : await fetch('/api/roadmap/overrides', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ target_type: 'edition', work_title: target.work_title, edition_match: target.edition_match, op: 'patch', patch: { year: value } }) })
      const payload = await response.json().catch(() => ({}))
      if (!response.ok) { error = payload.detail || t('client.saveFailed'); return }
      focusTag()
      open = false
      onsaved(payload)
    } catch {
      error = t('client.saveFailed')
    } finally {
      saving = false
    }
  }
</script>

{#if open}
  <form class="year-editor" bind:this={form} onsubmit={save} onkeydown={event => { if (event.key === 'Escape') { event.stopPropagation(); close() } }}>
    <EditionYearField bind:value {stated} label={false} />
    <button type="submit" class="save" disabled={saving || value === null}>{t('roadmap.year.save')}</button>
    <button type="button" class="cancel" onclick={close}>{t('roadmap.propose.cancel')}</button>
    {#if error}<span class="error" role="alert">{error}</span>{/if}
  </form>
{:else}
  <button type="button" class="year-tag" class:empty={!shown} data-year-of={target.key} aria-label={shown ? `${t('roadmap.year.edit')} ${shown}` : undefined} title={shown ? t('roadmap.year.edit') : undefined} onclick={edit}>{shown || t('roadmap.year.add')}</button>
{/if}

<style>
  .year-tag { margin-inline-start: 6px; padding: 0 5px; border: 1px solid transparent; border-radius: 4px; background: light-dark(#f2f2f5, #25252d); color: var(--muted); font-family: var(--ui-font, inherit); font-size: 11px; line-height: inherit; font-variant-numeric: tabular-nums; vertical-align: 1px; }
  .year-tag.empty { border: 1px dashed var(--line-strong); background: transparent; }
  .year-tag:hover { border-color: var(--accent); color: var(--accent); }
  .year-editor { display: flex; flex-wrap: wrap; align-items: flex-start; gap: 6px; margin: 6px 0; font-family: var(--ui-font, inherit); }
  .save, .cancel { padding: 6px 12px; border-radius: 7px; font-size: 12px; }
  .save { border-color: var(--accent-solid); background: var(--accent-solid); color: var(--on-color); }
  .cancel { border-color: transparent; background: transparent; color: var(--muted); }
  .error { flex-basis: 100%; color: var(--wrong); font-size: 12px; }
</style>
