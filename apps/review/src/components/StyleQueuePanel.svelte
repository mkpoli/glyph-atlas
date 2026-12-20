<script>
  // Active-learning style review queue (`GET /atlas/style-queue`): surfaces uncertain and
  // disagreeing crops from immutable R2 queue chunks, shows model prediction + confidence,
  // and saves confirmed labels through `/atlas/styles` in batches of 48 with undo.
  import { onMount } from 'svelte'
  import Glyph from './Glyph.svelte'
  import StyleOptions from './StyleOptions.svelte'
  import { CROP_STYLES, styleCrops, styleQueue, unstyleCrops } from '../lib/cropStyle.js'
  import { cropAddress } from '../lib/inspector.svelte.js'
  import { number } from '../lib/client.js'
  import { t } from '../lib/i18n.svelte.js'

  let items = $state([])
  let run = $state(null)
  let nextCursor = $state(null)
  let hasMore = $state(false)
  let loading = $state(true)
  let loadingMore = $state(false)
  let busy = $state(false)
  let error = $state('')
  let selected = $state(new Set())
  let chosenStyle = $state(null)
  let done = $state(null)

  const selectedItems = $derived(items.filter(item => selected.has(item.id)))
  const allSelected = $derived(items.length > 0 && selected.size === items.length)

  async function loadPage(cursor = null) {
    if (cursor) loadingMore = true
    else { loading = true; error = '' }
    try {
      const res = await styleQueue({ limit: 48, cursor })
      run = res.run ?? null
      nextCursor = res.next ?? null
      hasMore = Boolean(res.has_more)
      items = cursor ? [...items, ...(res.items ?? [])] : (res.items ?? [])
    } catch (e) {
      error = e?.message || String(e)
    } finally {
      loading = false
      loadingMore = false
    }
  }

  function toggle(id) {
    if (busy) return
    const next = new Set(selected)
    if (next.has(id)) next.delete(id)
    else next.add(id)
    selected = next
  }

  function toggleAll() {
    if (busy || !items.length) return
    selected = allSelected ? new Set() : new Set(items.map(i => i.id))
  }

  function removeStyled(styled) {
    if (!styled?.length) return
    const removed = new Set(styled.map(({ after }) => after.id))
    items = items.filter(item => !removed.has(item.id))
    const next = new Set(selected)
    for (const id of removed) next.delete(id)
    selected = next
  }

  async function applyStyle(targets = selectedItems, style = chosenStyle) {
    if (busy || !style || !targets.length) return
    busy = true; error = ''
    try {
      const { styled, refused } = await styleCrops(targets, style)
      removeStyled(styled)
      done = { style, styled, refused: refused.length }
      if (targets === selectedItems) chosenStyle = null
      if (refused.length) error = t('bulk.refused', { count: refused.length })
    } catch (e) {
      removeStyled(e.styled)
      if (e.styled?.length) done = { style, styled: e.styled, refused: e.refused?.length ?? 0 }
      error = e?.message || String(e)
    } finally {
      busy = false
    }
  }

  async function undoLast() {
    if (busy || !done?.styled?.length) return
    busy = true; error = ''
    try {
      const back = await unstyleCrops(done.styled)
      const restored = back.styled.map(({ after }) => after)
      items = [...restored, ...items]
      done = null
    } catch (e) {
      error = e?.message || String(e)
    } finally {
      busy = false
    }
  }

  const pct = value => typeof value === 'number' ? `${Math.round(value * 100)}%` : ''

  onMount(() => { loadPage() })
</script>

<div class="style-queue-panel">
  <div class="sq-bar" role="region" aria-label={t('style.label')}>
    <div class="sq-bar-row">
      <strong class="sq-count">
        {#if selected.size}{t('bulk.selected', { count: selected.size })}
        {:else}{number(items.length)}{/if}
      </strong>
      <button type="button" class="sq-btn" disabled={busy || loading || !items.length} onclick={toggleAll}>
        {allSelected ? t('quiz.bulk.none') : t('quiz.bulk.all')}
      </button>
      {#if selected.size}
        <button type="button" class="quiet-link" disabled={busy} onclick={() => selected = new Set()}>{t('bulk.clear')}</button>
      {/if}
      <StyleOptions styles={CROP_STYLES} pressed={chosenStyle} disabled={busy || !selected.size} onpress={v => chosenStyle = chosenStyle === v ? null : v} />
      {#if chosenStyle && selected.size}
        <button type="button" class="primary sq-apply" disabled={busy} onclick={() => applyStyle()}>
          {t('bulk.applyStyle', { style: t(`style.kind.${chosenStyle}`) })} ({number(selected.size)})
        </button>
      {/if}
    </div>
    {#if done?.styled?.length}
      <div class="sq-done" role="status">
        <span>{t('bulk.styled', { count: done.styled.length, style: t(`style.kind.${done.style}`) })}</span>
        <button type="button" class="sq-undo" disabled={busy} onclick={undoLast}><span aria-hidden="true">↶</span> {t('bulk.undo')}</button>
        <button type="button" class="quiet-link" onclick={() => done = null} aria-label={t('bulk.dismiss')}>×</button>
      </div>
    {/if}
    {#if error}<p class="sq-error" role="alert">{error}</p>{/if}
  </div>

  {#if loading}
    <div class="sq-grid" aria-busy="true">
      {#each Array(12) as _, i (i)}<div class="sq-card shimmer" aria-hidden="true"></div>{/each}
    </div>
  {:else if !items.length}
    <div class="sq-empty" role="status">
      <p>{t('style.label')}: 0</p>
    </div>
  {:else}
    <div class="sq-grid">
      {#each items as item (item.id)}
        {@const pred = item.style_prediction}
        {@const predValid = pred && CROP_STYLES.includes(pred.predicted)}
        <article class="sq-card" class:selected={selected.has(item.id)}>
          <button type="button" class="sq-thumb" aria-pressed={selected.has(item.id)} disabled={busy} onclick={() => toggle(item.id)}>
            <Glyph {item} alt={item.label ?? ''} />
            {#if selected.has(item.id)}<span class="sq-check" aria-hidden="true">✓</span>{/if}
          </button>
          <div class="sq-meta">
            <div class="sq-badges">
              {#if CROP_STYLES.includes(item.style)}
                <span class="sq-badge current">{t(`style.kind.${item.style}`)}</span>
              {/if}
              {#if predValid}
                <span class="sq-badge pred" class:disagree={pred.reason === 'disagree'}>
                  {t(`style.kind.${pred.predicted}`)} {pct(pred.confidence)}
                </span>
              {/if}
            </div>
            <div class="sq-actions">
              {#if predValid}
                <button type="button" class="sq-accept" disabled={busy} onclick={() => applyStyle([item], pred.predicted)}>
                  ✓ {t(`style.kind.${pred.predicted}`)}
                </button>
              {/if}
              <a class="sq-open" href={cropAddress(item.id)} target="_blank" rel="noopener" aria-label={item.id}>↗</a>
            </div>
          </div>
        </article>
      {/each}
    </div>
    {#if hasMore && nextCursor}
      <div class="sq-more">
        <button type="button" disabled={loadingMore || busy} onclick={() => loadPage(nextCursor)}>
          {loadingMore ? '…' : '→'}
        </button>
      </div>
    {/if}
  {/if}
</div>

<style>
  .style-queue-panel{display:flex;flex-direction:column;gap:14px;margin-top:8px}
  .sq-bar{display:flex;flex-direction:column;gap:8px;padding:10px 14px;background:var(--surface);border:1px solid var(--line);border-radius:10px}
  .sq-bar-row{display:flex;flex-wrap:wrap;align-items:center;gap:8px 10px}
  .sq-count{font-size:13px;font-weight:600;font-variant-numeric:tabular-nums;min-width:28px}
  .sq-btn,.sq-apply{padding:6px 12px;font-size:12px;white-space:nowrap}
  .sq-done{display:flex;align-items:center;gap:10px;font-size:12px;color:var(--muted)}
  .sq-undo{display:inline-flex;align-items:center;gap:4px;min-height:28px;padding:4px 10px;border:1px solid var(--line-strong);border-radius:6px;background:var(--surface-sunken);color:var(--ink);font-size:12px}
  .sq-error{margin:0;font-size:12px;color:var(--wrong)}
  .sq-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(144px,1fr));gap:10px}
  .sq-card{display:flex;flex-direction:column;border:1.5px solid var(--line);border-radius:8px;background:var(--surface);overflow:hidden}
  .sq-card.selected{border-color:var(--accent);background:light-dark(#f2f0ff,rgb(156 146 255 / 14%))}
  .sq-card.shimmer{aspect-ratio:1;border-color:transparent;background:var(--surface-sunken)}
  .sq-thumb{position:relative;aspect-ratio:1;width:100%;display:grid;place-items:center;overflow:hidden;padding:8px;border:0;background:var(--surface-sunken);cursor:pointer}
  .sq-thumb :global(.glyph-image){width:100%;height:100%}
  .sq-check{position:absolute;top:6px;right:6px;width:20px;height:20px;display:grid;place-items:center;border-radius:999px;background:var(--accent);color:#fff;font-size:12px;font-weight:700}
  .sq-meta{display:flex;flex-direction:column;gap:6px;padding:8px}
  .sq-badges{display:flex;flex-wrap:wrap;gap:4px;font-size:11px}
  .sq-badge{padding:2px 6px;border-radius:4px;border:1px solid var(--line);background:var(--surface-sunken);color:var(--muted);font-variant-numeric:tabular-nums}
  .sq-badge.pred{color:var(--ink)}
  .sq-badge.pred.disagree{border-color:var(--wrong);color:var(--wrong)}
  .sq-actions{display:flex;align-items:center;justify-content:space-between;gap:6px}
  .sq-accept{flex:1;padding:4px 8px;font-size:11px;border-radius:5px;white-space:nowrap}
  .sq-open{display:grid;place-items:center;width:24px;height:24px;border-radius:5px;color:var(--muted);text-decoration:none;font-size:12px}
  .sq-open:hover{background:var(--accent-light);color:var(--ink)}
  .sq-empty{padding:36px 16px;text-align:center;color:var(--muted);border:1px dashed var(--line);border-radius:10px}
  .sq-more{display:flex;justify-content:center;padding:8px 0}
</style>
