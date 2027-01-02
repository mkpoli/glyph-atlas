<script>
  import { onDestroy, onMount } from 'svelte'
  import Seo from '$components/Seo.svelte'
  import Glyph from '$components/Glyph.svelte'
  import IdsLabel from '$components/IdsLabel.svelte'
  import { formAddress, graphemeAddress } from '$lib/addresses.js'
  import { rareNewUrl, rareRecordUrl } from '$lib/rareLink.js'
  import { filterByRcc, formatBatchTsv, IDC_PREFIXES, resolveRccBatch, unencodedQueryUrl } from '$lib/unencoded.js'
  import { t, locale, localize, formatNumber } from '$lib/i18n.svelte.js'

  const EMPTY_STRETCHES = 6
  const pointOf = ch => 'U+' + ch.codePointAt(0).toString(16).toUpperCase().padStart(4, '0')

  let sightings = $state('all')
  let reviewed = $state('all')
  let evidence = $state('all')
  let rccFilter = $state('all')
  let prefix = $state('')

  let items = $state([])
  let next = $state(null)
  let loading = $state(true)
  let loadingMore = $state(false)
  let failed = $state(false)

  // Map of IDS -> { status: 'ok' | 'error', codes: string[] }.
  let rccMap = $state(new Map())
  let selected = $state(new Set())
  let copied = $state(false)

  let requestSeq = 0
  let rccAbort = null

  const visible = $derived(filterByRcc(items, rccMap, rccFilter))
  const selectedItems = $derived(visible.filter(item => selected.has(item.ids)))
  const missingLoadedCount = $derived(items.filter(item => {
    const e = rccMap.get(item.ids)
    return e?.status === 'ok' && e.codes.length === 0
  }).length)
  const inRccLoadedCount = $derived(items.filter(item => {
    const e = rccMap.get(item.ids)
    return e?.status === 'ok' && e.codes.length > 0
  }).length)

  function startRccLookup(newItems, { retryErrors = false } = {}) {
    const pending = newItems.filter(i => {
      const existing = rccMap.get(i.ids)
      return !existing || (retryErrors && existing.status === 'error')
    })
    if (!pending.length) return
    const controller = new AbortController()
    rccAbort = controller
    const seq = requestSeq
    resolveRccBatch(pending, (ids, result) => {
      if (seq !== requestSeq) return
      const copy = new Map(rccMap)
      copy.set(ids, result)
      rccMap = copy
    }, { signal: controller.signal })
  }

  async function load({ append = false } = {}) {
    const seq = append ? requestSeq : ++requestSeq
    if (!append) {
      rccAbort?.abort()
      rccAbort = null
      loading = true
      failed = false
      selected = new Set()
    } else {
      if (!next || loadingMore) return
      loadingMore = true
    }

    try {
      let after = append ? next : '', data, incoming
      // A narrow filter can leave a stretch of the list empty; the next ones are read until some match.
      for (let tries = 0; tries < EMPTY_STRETCHES; tries++) {
        const response = await fetch(unencodedQueryUrl({ sightings, reviewed, evidence, prefix, after }), { headers: { accept: 'application/json' } })
        if (!response.ok) throw new Error(String(response.status))
        data = await response.json()
        if (seq !== requestSeq) return
        incoming = Array.isArray(data.items) ? data.items : []
        after = data.next
        if (incoming.length || !after) break
      }
      items = append ? [...items, ...incoming] : incoming
      next = data.next ?? null
      startRccLookup(incoming)
    } catch {
      if (seq !== requestSeq) return
      if (!append) failed = true
    } finally {
      if (seq === requestSeq) {
        loading = false
        loadingMore = false
      }
    }
  }

  function applyFilter() {
    load({ append: false })
  }

  function togglePrefix(idc) {
    prefix = prefix === idc ? '' : idc
    applyFilter()
  }

  function toggleSelect(ids) {
    const copy = new Set(selected)
    if (copy.has(ids)) copy.delete(ids)
    else copy.add(ids)
    selected = copy
  }

  function selectAllMissing() {
    const copy = new Set(selected)
    for (const item of visible) {
      const entry = rccMap.get(item.ids)
      if (entry?.status === 'ok' && entry.codes.length === 0) copy.add(item.ids)
    }
    selected = copy
  }

  function clearSelection() {
    selected = new Set()
  }

  async function copySelectedTsv() {
    if (!selectedItems.length) return
    const origin = typeof window !== 'undefined' ? window.location.origin : 'https://glyphatlas.org'
    const text = formatBatchTsv(selectedItems, rccMap, { origin, loc: locale() })
    try {
      await navigator.clipboard.writeText(text)
      copied = true
      setTimeout(() => { copied = false }, 2200)
    } catch {
      // Fallback: download as TSV file when clipboard is unavailable.
      const blob = new Blob([text], { type: 'text/tab-separated-values;charset=utf-8' })
      const href = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = href
      a.download = 'glyph-atlas-unencoded.tsv'
      a.click()
      URL.revokeObjectURL(href)
    }
  }

  onMount(() => { load({ append: false }) })
  onDestroy(() => { rccAbort?.abort() })
</script>

<Seo title={t('unencoded.title')} />

<section class="explore unencoded-page">
  <header class="page-head">
    <h1>{t('unencoded.title')}</h1>
    <div class="summary-pills" aria-live="polite">
      <span class="pill">{t('unencoded.loaded', { count: formatNumber(items.length) })}</span>
      {#if missingLoadedCount > 0}
        <span class="pill pill-missing">{t('unencoded.rcc.missingCount', { count: formatNumber(missingLoadedCount) })}</span>
      {/if}
      {#if inRccLoadedCount > 0}
        <span class="pill pill-in">{t('unencoded.rcc.inCount', { count: formatNumber(inRccLoadedCount) })}</span>
      {/if}
    </div>
  </header>

  <div class="controls">
    <label class="control">
      <span>{t('unencoded.filter.sightings')}</span>
      <select bind:value={sightings} onchange={applyFilter}>
        <option value="all">{t('unencoded.sightings.all')}</option>
        <option value="1">{t('unencoded.sightings.one')}</option>
        <option value="2plus">{t('unencoded.sightings.twoPlus')}</option>
      </select>
    </label>

    <label class="control">
      <span>{t('unencoded.filter.reviewed')}</span>
      <select bind:value={reviewed} onchange={applyFilter}>
        <option value="all">{t('unencoded.reviewed.all')}</option>
        <option value="unchecked">{t('unencoded.reviewed.unchecked')}</option>
        <option value="checked">{t('unencoded.reviewed.checked')}</option>
      </select>
    </label>

    <label class="control">
      <span>{t('unencoded.filter.evidence')}</span>
      <select bind:value={evidence} onchange={applyFilter}>
        <option value="all">{t('unencoded.sightings.all')}</option>
        <option value="proposal">{t('unencoded.evidence.proposal')}</option>
        <option value="rare">{t('hierarchy.rulings.rare')}</option>
        <option value="book">{t('unencoded.evidence.book')}</option>
      </select>
    </label>

    <label class="control">
      <span>{t('unencoded.filter.rcc')}</span>
      <select bind:value={rccFilter}>
        <option value="all">{t('unencoded.rcc.all')}</option>
        <option value="missing">{t('unencoded.rcc.missing')}</option>
        <option value="in_rcc">{t('unencoded.rcc.in')}</option>
      </select>
    </label>

    <div class="idc-bar" role="group" aria-label={t('unencoded.filter.structure')}>
      {#each IDC_PREFIXES as idc (idc)}
        <button type="button" class="idc-btn" class:active={prefix === idc} onclick={() => togglePrefix(idc)}>{idc}</button>
      {/each}
    </div>
  </div>

  {#if items.length}
    <div class="batch-bar">
      <div class="batch-left">
        <button type="button" class="btn-subtle" onclick={selectAllMissing} disabled={!missingLoadedCount}>
          {t('unencoded.batch.selectMissing')}
        </button>
        {#if selectedItems.length}
          <span class="selected-count">{t('unencoded.batch.selected', { count: formatNumber(selectedItems.length) })}</span>
          <button type="button" class="btn-primary" onclick={copySelectedTsv}>
            {copied ? t('unencoded.batch.copied') : t('unencoded.batch.copyTsv')}
          </button>
          <button type="button" class="btn-subtle" onclick={clearSelection}>{t('unencoded.batch.clear')}</button>
        {/if}
      </div>
    </div>
  {/if}

  {#if loading}
    <p class="status-msg" role="status">{t('search.loading')}</p>
  {:else if failed}
    <p class="status-msg" role="alert">{t('unencoded.failed')}</p>
    <button type="button" class="btn-subtle" onclick={() => load({ append: false })}>{t('common.retry')}</button>
  {:else if !visible.length}
    <!-- With more of the list to read, nothing is known to be missing yet. -->
    {#if !next}<p class="status-msg">{t('unencoded.empty')}</p>{/if}
  {:else}
    <div class="table-wrap">
      <table>
        <thead>
          <tr>
            <th scope="col" class="col-check"></th>
            <th scope="col" class="col-crop">{t('unencoded.col.crop')}</th>
            <th scope="col" class="col-ids">{t('unencoded.col.ids')}</th>
            <th scope="col" class="col-count">{t('unencoded.col.sightings')}</th>
            <th scope="col" class="col-source">{t('unencoded.col.source')}</th>
            <th scope="col" class="col-rcc">{t('unencoded.col.rcc')}</th>
            <th scope="col" class="col-actions">{t('unencoded.col.actions')}</th>
          </tr>
        </thead>
        <tbody>
          {#each visible as item (item.ids)}
            {@const rcc = rccMap.get(item.ids)}
            {@const codes = rcc?.status === 'ok' ? rcc.codes : null}
            {@const variantOf = item.grapheme || rcc?.formOf || null}
            {@const variantHref = variantOf ? localize(graphemeAddress(pointOf(variantOf), variantOf)) : null}
            {@const encodedChar = rcc?.encoded || null}
            {@const encodedHref = encodedChar ? localize(graphemeAddress(pointOf(encodedChar), encodedChar)) : null}
            {@const irgList = Array.isArray(item.irg) ? item.irg : []}
            {@const promoteHref = rareNewUrl({ ids: item.normalized_ids || item.ids, cropId: item.sample?.id ?? '', grapheme: variantOf ?? '', loc: locale() })}
            {@const cropHref = item.sample?.id ? localize(`/crop/${item.sample.id}`) : null}
            {@const formHref = localize(formAddress(item.ids))}
            {@const pageHref = item.sample?.page_id ? localize(`/pages/${encodeURIComponent(item.sample.page_id)}`) : null}
            <tr class:is-selected={selected.has(item.ids)}>
              <td class="col-check">
                <input
                  type="checkbox"
                  checked={selected.has(item.ids)}
                  onchange={() => toggleSelect(item.ids)}
                  aria-label={item.ids}
                />
              </td>
              <td class="col-crop">
                {#if item.sample?.image && cropHref}
                  <a class="crop-thumb" href={cropHref}>
                    <Glyph item={{ ...item.sample, label: item.ids }} class="unencoded-glyph" />
                  </a>
                {:else if cropHref}
                  <a class="crop-fallback" href={cropHref}>{item.sample.id}</a>
                {:else}
                  <span class="muted">—</span>
                {/if}
              </td>
              <td class="col-ids">
                <a class="ids-link" href={formHref}><IdsLabel text={item.ids} /></a>
                {#if variantOf && variantHref}
                  <div class="ids-meta">
                    <a class="variant-tag" href={variantHref}>{t('unencoded.variantOf', { char: variantOf })}</a>
                  </div>
                {/if}
              </td>
              <td class="col-count">
                <span class="count-main">{formatNumber(item.total_count)}</span>
                {#if item.checked_count > 0}
                  <span class="count-checked" title={t('unencoded.reviewed.checked')}>{formatNumber(item.checked_count)}✓</span>
                {:else}
                  <span class="count-unreviewed">{t('unencoded.reviewed.unchecked')}</span>
                {/if}
              </td>
              <td class="col-source">
                {#if item.sample?.title || item.sample?.document}
                  <div class="source-book">{item.sample.title || item.sample.document}</div>
                {/if}
                <div class="source-loc">
                  {#if pageHref}
                    <a href={pageHref}>{item.sample.page_id}</a>
                  {/if}
                  {#if item.sample?.line_id}
                    <span class="line-id">{item.sample.line_id}</span>
                  {/if}
                </div>
              </td>
              <td class="col-rcc">
                <div class="membership-badges">
                  {#if rcc === undefined}
                    <span class="rcc-checking">…</span>
                  {:else if rcc.status === 'error'}
                    <button type="button" class="rcc-badge rcc-error" onclick={() => startRccLookup([item], { retryErrors: true })}>
                      {t('common.retry')}
                    </button>
                  {:else if codes && codes.length}
                    {#each codes as code (code)}
                      <a class="rcc-badge rcc-in" href={rareRecordUrl(code, locale())} target="_blank" rel="noopener noreferrer">{code}</a>
                    {/each}
                  {:else}
                    <span class="rcc-badge rcc-missing">{t('unencoded.rcc.notYet')}</span>
                  {/if}
                  {#if encodedChar && encodedHref}
                    <a class="rcc-badge rcc-encoded" href={encodedHref}>{t('unencoded.encodedAs', { char: encodedChar })}</a>
                  {/if}
                  {#each irgList as ref (ref.code)}
                    <a class="rcc-badge rcc-irg" href={ref.url} target="_blank" rel="noopener noreferrer" title={ref.sources.join(' ')}>{ref.code}</a>
                    {#each ref.sources.slice(0, 2) as src (src)}
                      <span class="rcc-badge rcc-src">{src}</span>
                    {/each}
                  {/each}
                </div>
              </td>
              <td class="col-actions">
                <div class="action-links">
                  {#if cropHref}
                    <a class="action-btn" href={cropHref}>{t('unencoded.action.review')}</a>
                  {/if}
                  {#if promoteHref && (!codes || codes.length === 0)}
                    <a class="action-btn action-promote" href={promoteHref} target="_blank" rel="noopener noreferrer">{t('unencoded.action.promote')}</a>
                  {/if}
                </div>
              </td>
            </tr>
          {/each}
        </tbody>
      </table>
    </div>
  {/if}

  {#if !loading && !failed && next}
    <div class="paging">
      <button type="button" class="btn-subtle" disabled={loadingMore} onclick={() => load({ append: true })}>
        {loadingMore ? t('search.loading') : t('unencoded.loadMore')}
      </button>
    </div>
  {/if}
</section>

<style>
  .unencoded-page { max-width: calc(1080px + 8.8vw); margin: auto; padding-bottom: 48px; }
  .page-head { display: flex; align-items: baseline; justify-content: space-between; flex-wrap: wrap; gap: 12px; margin-bottom: 16px; }
  h1 { font-size: 28px; font-weight: 500; margin: 6px 0; }
  .summary-pills { display: flex; flex-wrap: wrap; gap: 6px; }
  .pill { font-size: 12px; padding: 3px 9px; border-radius: 999px; border: 1px solid var(--line); background: var(--surface); color: var(--muted); font-variant-numeric: tabular-nums; }
  .pill-missing { color: var(--accent); border-color: color-mix(in srgb, var(--accent) 40%, var(--line)); }
  .pill-in { color: var(--ink); }

  .controls { display: flex; flex-wrap: wrap; align-items: center; gap: 10px 14px; margin-bottom: 14px; padding: 12px 14px; border: 1px solid var(--line); border-radius: 10px; background: var(--surface); }
  .control { display: flex; align-items: center; gap: 7px; font-size: 13px; color: var(--muted); }
  .control select { appearance: none; max-width: 100%; min-height: 34px; padding: 6px 28px 6px 10px; border: 1px solid var(--line); border-radius: 6px; color: var(--ink); font-size: 13px;
    background: linear-gradient(45deg, transparent 50%, currentColor 50%) right 14px center / 5px 5px no-repeat, linear-gradient(-45deg, transparent 50%, currentColor 50%) right 10px center / 5px 5px no-repeat, var(--bg); cursor: pointer; }
  .control select:hover { border-color: var(--line-strong); }
  .control select:focus-visible { outline: 2px solid var(--accent); outline-offset: 1px; }

  .idc-bar { display: flex; flex-wrap: wrap; gap: 4px; margin-left: auto; }
  .idc-btn { width: 30px; height: 30px; display: inline-flex; align-items: center; justify-content: center; border: 1px solid var(--line); border-radius: 6px; background: var(--bg); color: var(--ink); font-size: 15px; cursor: pointer; }
  .idc-btn:hover { border-color: var(--accent); color: var(--accent); }
  .idc-btn.active { background: var(--accent); border-color: var(--accent); color: var(--bg); }

  .batch-bar { display: flex; align-items: center; justify-content: space-between; gap: 10px; margin-bottom: 12px; }
  .batch-left { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; }
  .selected-count { font-size: 12px; color: var(--muted); font-variant-numeric: tabular-nums; }

  .btn-subtle, .btn-primary { padding: 6px 12px; border-radius: 6px; font-size: 12px; cursor: pointer; border: 1px solid var(--line); background: var(--surface); color: var(--ink); }
  .btn-subtle:hover:not(:disabled) { border-color: var(--accent); color: var(--accent); }
  .btn-primary { background: var(--accent); border-color: var(--accent); color: var(--bg); font-weight: 500; }
  .btn-subtle:disabled { opacity: .45; cursor: default; }

  .status-msg { padding: 24px 0; color: var(--muted); font-size: 14px; }
  .table-wrap { overflow-x: auto; border: 1px solid var(--line); border-radius: 10px; background: var(--surface); }
  table { width: 100%; border-collapse: collapse; }
  th, td { text-align: left; padding: 10px 12px; border-bottom: 1px solid var(--line); vertical-align: middle; }
  tbody tr:last-child td { border-bottom: 0; }
  tbody tr:hover { background: color-mix(in srgb, var(--accent) 4%, transparent); }
  tbody tr.is-selected { background: color-mix(in srgb, var(--accent) 8%, transparent); }
  th { font-size: 12px; color: var(--muted); font-weight: 500; white-space: nowrap; }

  .col-check { width: 32px; text-align: center; }
  .col-crop { width: 64px; }
  .crop-thumb { display: inline-flex; width: 48px; height: 48px; align-items: center; justify-content: center; border-radius: 6px; overflow: hidden; border: 1px solid var(--line); background: var(--bg); }
  .crop-thumb :global(.unencoded-glyph) { width: 100%; height: 100%; }
  .crop-fallback { font-size: 11px; font-family: monospace; color: var(--muted); }

  .ids-link { font-size: 20px; color: var(--ink); text-decoration: none; white-space: nowrap; }
  .ids-link:hover { color: var(--accent); text-decoration: underline; text-underline-offset: 3px; }
  .ids-meta { margin-top: 3px; }
  .variant-tag { display: inline-block; padding: 1px 7px; border-radius: 999px; border: 1px solid var(--line); background: var(--bg); font-size: 11px; color: var(--muted); text-decoration: none; white-space: nowrap; }
  .variant-tag:hover { border-color: var(--accent); color: var(--accent); }

  .col-count { white-space: nowrap; font-variant-numeric: tabular-nums; }
  .count-main { font-size: 15px; font-weight: 500; }
  .count-checked { margin-left: 6px; font-size: 11px; padding: 2px 6px; border-radius: 999px; background: color-mix(in srgb, var(--accent) 14%, transparent); color: var(--accent); }
  .count-unreviewed { margin-left: 6px; font-size: 11px; color: var(--muted); }

  .col-source { max-width: 280px; }
  .source-book { font-size: 13px; color: var(--ink); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .source-loc { font-size: 11px; color: var(--muted); display: flex; flex-wrap: wrap; gap: 6px; margin-top: 2px; }
  .source-loc a { color: inherit; text-decoration: underline; text-underline-offset: 2px; }
  .line-id { font-family: monospace; opacity: .85; }

  .rcc-checking { color: var(--muted); font-size: 12px; }
  .membership-badges { display: flex; flex-wrap: wrap; gap: 4px; align-items: center; }
  .rcc-badge { display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 11px; font-weight: 500; text-decoration: none; white-space: nowrap; }
  .rcc-in { background: color-mix(in srgb, var(--accent) 14%, transparent); color: var(--accent); border: 1px solid color-mix(in srgb, var(--accent) 35%, transparent); }
  .rcc-in:hover, .rcc-irg:hover, .rcc-encoded:hover { text-decoration: underline; }
  .rcc-irg { background: color-mix(in srgb, #2e7d32 12%, transparent); color: light-dark(#1b5e20, #81c784); border: 1px solid color-mix(in srgb, #2e7d32 32%, transparent); }
  .rcc-src { background: var(--bg); color: var(--muted); border: 1px solid var(--line); font-family: monospace; font-size: 10px; }
  .rcc-encoded { background: color-mix(in srgb, #c62828 10%, transparent); color: light-dark(#b71c1c, #ef9a9a); border: 1px solid color-mix(in srgb, #c62828 30%, transparent); }
  .rcc-missing { background: var(--bg); color: var(--muted); border: 1px solid var(--line); }
  .rcc-error { background: var(--bg); color: var(--muted); border: 1px dashed var(--line); cursor: pointer; }
  .rcc-error:hover { border-color: var(--accent); color: var(--accent); }

  .action-links { display: flex; flex-wrap: wrap; gap: 6px; }
  .action-btn { display: inline-block; padding: 4px 9px; border-radius: 6px; border: 1px solid var(--line); background: var(--bg); color: var(--ink); font-size: 12px; text-decoration: none; white-space: nowrap; }
  .action-btn:hover { border-color: var(--accent); color: var(--accent); }
  .action-promote { border-color: color-mix(in srgb, var(--accent) 50%, var(--line)); color: var(--accent); }

  .paging { display: flex; justify-content: center; margin-top: 18px; }
  .muted { color: var(--muted); }

  @media (max-width: 780px) {
    .idc-bar { margin-left: 0; }
    th, td { padding: 8px; }
    .col-source { max-width: 180px; }
  }
</style>
