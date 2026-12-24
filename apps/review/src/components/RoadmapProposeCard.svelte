<script>
  import { t, localize, formatNumber } from '$lib/i18n.svelte.js'
  import { useSession } from '$lib/session.svelte.js'
  import { DIVISIONS } from '$lib/roadmap.js'
  import { statedEditionYear } from '$lib/editionYear.js'
  import EditionYearField from '$components/EditionYearField.svelte'

  let { oncreated = () => {} } = $props()

  const session = useSession()
  const STAGES = DIVISIONS.flatMap(division => division.stages)

  let url = $state('')
  let checking = $state(false)
  let submitting = $state(false)
  let error = $state('')
  let success = $state('')
  let preview = $state(null)

  let title = $state('')
  let edition = $state('')
  let year = $state('')
  let holder = $state('')
  let stage = $state('dictionaries')
  let note = $state('')
  let volumeUrls = $state('')

  const signedIn = $derived(Boolean(session.state.user && !session.state.user.anonymous))

  async function checkManifest(e) {
    e?.preventDefault()
    if (!url.trim() || checking) return
    checking = true
    error = ''
    success = ''
    preview = null
    try {
      const response = await fetch('/api/roadmap/submissions/preview', {
        method: 'POST',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ url: url.trim() }),
      })
      const payload = await response.json().catch(() => ({}))
      if (!response.ok) {
        error = payload.detail || t('roadmap.propose.checkFailed')
        return
      }
      preview = payload
      volumeUrls = (payload.volume_manifests ?? [payload.manifest_url]).join('\n')
      title = payload.title || ''
      holder = payload.holder || ''
      edition = ''
      year = ''
      note = ''
    } catch {
      error = t('roadmap.propose.checkFailed')
    } finally {
      checking = false
    }
  }

  async function submitProposal(e) {
    e?.preventDefault()
    if (!preview || preview.duplicate || submitting || year === null) return
    submitting = true
    error = ''
    try {
      const response = await fetch('/api/roadmap/submissions', {
        method: 'POST',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({
          url: preview.manifest_url,
          volume_manifests: volumeUrls.split(/\r?\n/).map(url => url.trim()).filter(Boolean),
          title: title.trim() || preview.title,
          edition: edition.trim() || null,
          year: year || null,
          holder: holder.trim() || preview.holder || null,
          stage,
          note: note.trim() || null,
        }),
      })
      const payload = await response.json().catch(() => ({}))
      if (!response.ok) {
        error = payload.detail || t('roadmap.propose.submitFailed')
        return
      }
      if (payload.item) oncreated(payload.item)
      success = t('roadmap.propose.submitted', { title: payload.item?.title ?? title })
      url = ''
      volumeUrls = ''
      preview = null
      title = ''
      edition = ''
      year = ''
      holder = ''
      note = ''
    } catch {
      error = t('roadmap.propose.submitFailed')
    } finally {
      submitting = false
    }
  }
</script>

<section id="propose" class="propose-card" aria-label={t('roadmap.propose.title')}>
  <header class="propose-head">
    <h2>{t('roadmap.propose.title')}</h2>
    {#if !signedIn}
      <a class="quiet-link" href={localize('/account')}>{t('roadmap.propose.signIn')} ↗</a>
    {/if}
  </header>

  {#if signedIn}
    <form class="propose-url-row" onsubmit={checkManifest}>
      <label class="sr-only" for="iiif-url">{t('roadmap.propose.urlLabel')}</label>
      <input
        id="iiif-url"
        type="url"
        bind:value={url}
        placeholder="https://kokusho.nijl.ac.jp/biblio/... or .../manifest.json"
        required
      />
      <button type="submit" class="propose-btn" disabled={checking || !url.trim()}>
        {checking ? t('roadmap.propose.checking') : t('roadmap.propose.check')}
      </button>
    </form>

    {#if error}
      <p class="propose-msg error" role="alert">{error}</p>
    {/if}
    {#if success}
      <p class="propose-msg ok" role="status">✓ {success}</p>
    {/if}

    {#if preview}
      <form class="propose-preview" onsubmit={submitProposal}>
        <div class="preview-meta">
          <span class="meta-pill">IIIF v{preview.iiif_version}</span>
          <span class="meta-pill">{t('roadmap.propose.pages', { count: formatNumber(preview.page_count) })}</span>
          {#if preview.rights}
            <span class="meta-pill rights" title={preview.rights}>{preview.rights}</span>
          {/if}
        </div>

        {#if preview.duplicate}
          <p class="propose-msg warn" role="alert">
            {preview.duplicate.kind === 'book'
              ? t('roadmap.propose.duplicateBook', { key: preview.duplicate.key })
              : t('roadmap.propose.duplicateSubmission', { title: preview.duplicate.title })}
          </p>
        {/if}

        <div class="preview-fields">
          <label class="wide">
            <span>IIIF</span>
            <textarea bind:value={volumeUrls} rows="3" placeholder={'https://example.org/volume-1/manifest.json\nhttps://example.org/volume-2/manifest.json'}></textarea>
          </label>
          <label>
            <span>{t('roadmap.work')}</span>
            <input type="text" bind:value={title} maxlength="300" required />
          </label>
          <label>
            <span>{t('roadmap.edition')}</span>
            <input type="text" bind:value={edition} maxlength="300" placeholder={t('roadmap.propose.editionPlaceholder')} />
          </label>
          <EditionYearField bind:value={year} stated={statedEditionYear(edition)} />
          <label>
            <span>{t('roadmap.holder')}</span>
            <input type="text" bind:value={holder} maxlength="200" />
          </label>
          <label>
            <span>{t('roadmap.propose.stage')}</span>
            <select bind:value={stage}>
              {#each STAGES as s (s)}
                <option value={s}>{t(`roadmap.stage.${s}`)}</option>
              {/each}
            </select>
          </label>
          <label class="wide">
            <span>{t('roadmap.propose.note')}</span>
            <input type="text" bind:value={note} maxlength="1000" placeholder={t('roadmap.propose.notePlaceholder')} />
          </label>
        </div>

        <div class="preview-actions">
          <button type="submit" class="propose-btn primary" disabled={submitting || year === null || Boolean(preview.duplicate)}>
            {submitting ? t('roadmap.propose.submitting') : t('roadmap.propose.submit')}
          </button>
          <button type="button" class="propose-btn ghost" onclick={() => { preview = null; error = '' }}>
            {t('roadmap.propose.cancel')}
          </button>
        </div>
      </form>
    {/if}
  {/if}
</section>

<style>
  .propose-card { padding: 16px 18px; border: 1px solid var(--line); border-radius: 12px; margin-bottom: 28px; background: var(--surface); }
  .propose-head { display: flex; align-items: baseline; justify-content: space-between; gap: 12px; flex-wrap: wrap; }
  .propose-head h2 { font-size: 15px; font-weight: 600; margin: 0; }
  .propose-url-row { display: flex; gap: 8px; margin-top: 12px; }
  .propose-url-row input { flex: 1; min-width: 0; padding: 7px 10px; border-radius: 7px; border: 1px solid var(--line); background: var(--bg); color: var(--ink); font-size: 13px; }
  .propose-btn { padding: 7px 13px; border-radius: 7px; border: 1px solid var(--line); background: var(--bg); color: var(--ink); font-size: 12px; font-weight: 600; cursor: pointer; white-space: nowrap; }
  .propose-btn:hover:not(:disabled) { border-color: var(--accent); color: var(--accent); }
  .propose-btn.primary { background: var(--accent); border-color: var(--accent); color: #fff; }
  .propose-btn.primary:hover:not(:disabled) { opacity: .92; color: #fff; }
  .propose-btn.ghost { background: transparent; color: var(--muted); }
  .propose-btn:disabled { opacity: .55; cursor: default; }
  .propose-msg { margin: 10px 0 0; font-size: 12px; }
  .propose-msg.error { color: var(--wrong); }
  .propose-msg.warn { color: #b85c00; }
  :global([data-theme="dark"]) .propose-msg.warn { color: #f5a25d; }
  .propose-msg.ok { color: var(--good); }
  .propose-preview { margin-top: 14px; padding-top: 14px; border-top: 1px solid var(--line); }
  .preview-meta { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 12px; }
  .meta-pill { font-size: 11px; padding: 2px 8px; border-radius: 999px; background: var(--bg); border: 1px solid var(--line); color: var(--muted); font-variant-numeric: tabular-nums; max-width: 320px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .preview-fields { display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 10px 14px; }
  .preview-fields label { display: flex; flex-direction: column; gap: 4px; font-size: 11px; color: var(--muted); }
  .preview-fields label.wide { grid-column: 1 / -1; }
  .preview-fields input, .preview-fields select, .preview-fields textarea { padding: 6px 9px; border-radius: 7px; border: 1px solid var(--line); background: var(--bg); color: var(--ink); font-size: 13px; }
  .preview-actions { display: flex; gap: 8px; margin-top: 14px; }
  .sr-only { position: absolute; width: 1px; height: 1px; padding: 0; margin: -1px; overflow: hidden; clip: rect(0,0,0,0); border: 0; }
  @media (max-width: 640px) { .propose-url-row { flex-direction: column; } }
</style>
