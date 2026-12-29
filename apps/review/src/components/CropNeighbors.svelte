<script>
  // Contextual previous and next crops on the same page in slot order: a consistent horizontal strip
  // beneath the crop context view so readers can step to nearby crops or merge nearby split crops.
  import { onMount } from 'svelte'
  import Glyph from './Glyph.svelte'
  import ScriptText from './ScriptText.svelte'
  import { canAddToMerge } from '../lib/cropMerge.js'
  import { cropAddress } from '../lib/inspector.svelte.js'
  import { prefetchCrop } from '../lib/cropCache.js'
  import { t } from '../lib/i18n.svelte.js'

  const ORDER_KEY = 'glyph-atlas:crop-neighbors-order'

  let {
    item,
    cropBox = null,
    disabled = false,
    mergeable = false,
    merging = false,
    earlier = null,
    selectedIds = [],
    mergeDisabledReason = '',
    canPreviewMerge = false,
    onvisit = null,
    ontogglemerge = null,
    ontoggleselect = null,
    onpreviewmerge = null,
    oncancelmerge = null,
  } = $props()

  let order = $state('rtl')
  const context = $derived(item?.context_crops ?? null)
  const previous = $derived(context?.previous ?? [])
  const next = $derived(context?.next ?? [])
  const allNeighbors = $derived([...previous, ...next])
  const hasAny = $derived(allNeighbors.length > 0)
  const currentLabel = $derived(item?.written_character ?? item?.label ?? '')
  const selectedSet = $derived(new Set(selectedIds))
  const activeBoxes = $derived([
    item?.box,
    ...allNeighbors.filter(e => selectedSet.has(e.id)).map(e => e.box),
  ].filter(Boolean))
  const isFarNeighbor = entry => Boolean(
    merging
    && !selectedSet.has(entry.id)
    && item?.box
    && entry?.box
    && !canAddToMerge(activeBoxes, entry.box),
  )
  const anySelectableNeighbor = $derived(
    selectedIds.length > 0 || allNeighbors.some(entry => !isFarNeighbor(entry)),
  )

  onMount(() => {
    try {
      const saved = localStorage.getItem(ORDER_KEY)
      if (saved === 'ltr' || saved === 'rtl') order = saved
    } catch { /* Ignore storage errors. */ }
  })

  function setOrder(value) {
    order = value
    try { localStorage.setItem(ORDER_KEY, value) } catch { /* Ignore storage errors. */ }
  }

  function open(event, targetId) {
    if (disabled) {
      event.preventDefault()
      return
    }
    if (!onvisit || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || event.button !== 0) return
    event.preventDefault()
    onvisit(targetId)
  }
</script>

{#if hasAny}
  <nav class="crop-neighbors" aria-label={t('character.neighbors.label')}>
    <div class="neighbor-bar">
      <div class="neighbor-actions">
        {#if mergeable}
          <button type="button" class="merge-toggle" aria-pressed={merging} disabled={disabled}
            onclick={() => ontogglemerge?.()}>
            {t('character.merge.action')}
          </button>
        {/if}
        {#if earlier}{@render earlier()}{/if}
      </div>
      <div class="neighbor-order" role="group" aria-label={t('character.neighbors.order')}>
        <button type="button" aria-pressed={order === 'rtl'} onclick={() => setOrder('rtl')}>R→L</button>
        <button type="button" aria-pressed={order === 'ltr'} onclick={() => setOrder('ltr')}>L→R</button>
      </div>
    </div>
    {#if merging}
      <div class="merge-panel" role="region" aria-label={t('character.merge.action')}>
        {#if !anySelectableNeighbor}
          <div class="merge-controls">
            <p class="merge-warning" role="status">{t('pages.merge.tooFar')}</p>
            <button type="button" class="merge-cancel" disabled={disabled} onclick={() => oncancelmerge?.()}>
              {t('common.cancel')}
            </button>
          </div>
        {:else if selectedIds.length === 0}
          <div class="merge-controls">
            <p class="merge-hint">{t('character.merge.pick')}</p>
            <button type="button" class="merge-cancel" disabled={disabled} onclick={() => oncancelmerge?.()}>
              {t('common.cancel')}
            </button>
          </div>
        {:else}
          {#if mergeDisabledReason}
            <p class="merge-warning" role="status">{mergeDisabledReason}</p>
          {/if}
          <div class="merge-controls">
            <span class="merge-count">{t('pages.merge.selectedCount', { count: selectedIds.length + 1 })}</span>
            <button type="button" class="primary merge-submit" disabled={disabled || !canPreviewMerge}
              onclick={() => onpreviewmerge?.()}>
              {t('pages.merge.previewAction', { count: selectedIds.length + 1 })}
            </button>
            <button type="button" class="merge-cancel" disabled={disabled} onclick={() => oncancelmerge?.()}>
              {t('common.cancel')}
            </button>
          </div>
        {/if}
      </div>
    {/if}
    <!-- DOM stays in reading order (previous -> current -> next); dir flips visual layout for R-to-L. -->
    <div class="neighbor-strip" dir={order}>
      {#each previous as entry (entry.id)}
        {#if merging}
          {@const far = isFarNeighbor(entry)}
          <button type="button" class="neighbor-tile selectable" class:selected={selectedSet.has(entry.id)} class:far={far}
            dir="ltr" aria-pressed={selectedSet.has(entry.id)} disabled={disabled || far}
            title={far ? t('pages.merge.tooFar') : undefined}
            onclick={() => ontoggleselect?.(entry)}>
            {#if selectedSet.has(entry.id)}<span class="select-mark" aria-hidden="true">✓</span>{/if}
            <span class="neighbor-thumb">{#if entry.image}<Glyph item={entry} alt="" />{:else}<span class="neighbor-blank"></span>{/if}</span>
            <span class="neighbor-label" lang="ja">{#if entry.label}<ScriptText text={entry.label} titled={false} />{:else}—{/if}</span>
          </button>
        {:else}
          <a class="neighbor-tile" dir="ltr" href={cropAddress(entry.id)} class:disabled={disabled}
            aria-disabled={disabled ? 'true' : undefined} tabindex={disabled ? -1 : undefined}
            onpointerenter={() => !disabled && prefetchCrop(entry.id)} onfocus={() => !disabled && prefetchCrop(entry.id)}
            onclick={e => open(e, entry.id)}>
            <span class="neighbor-thumb">{#if entry.image}<Glyph item={entry} alt="" />{:else}<span class="neighbor-blank"></span>{/if}</span>
            <span class="neighbor-label" lang="ja">{#if entry.label}<ScriptText text={entry.label} titled={false} />{:else}—{/if}</span>
          </a>
        {/if}
      {/each}
      <span class="neighbor-tile current" dir="ltr" aria-current="page">
        <span class="neighbor-thumb">{#if item?.image}<Glyph {item} {cropBox} eager alt="" />{:else}<span class="neighbor-blank"></span>{/if}</span>
        <span class="neighbor-label" lang="ja">{#if currentLabel}<ScriptText text={currentLabel} titled={false} />{:else}—{/if}</span>
      </span>
      {#each next as entry (entry.id)}
        {#if merging}
          {@const far = isFarNeighbor(entry)}
          <button type="button" class="neighbor-tile selectable" class:selected={selectedSet.has(entry.id)} class:far={far}
            dir="ltr" aria-pressed={selectedSet.has(entry.id)} disabled={disabled || far}
            title={far ? t('pages.merge.tooFar') : undefined}
            onclick={() => ontoggleselect?.(entry)}>
            {#if selectedSet.has(entry.id)}<span class="select-mark" aria-hidden="true">✓</span>{/if}
            <span class="neighbor-thumb">{#if entry.image}<Glyph item={entry} alt="" />{:else}<span class="neighbor-blank"></span>{/if}</span>
            <span class="neighbor-label" lang="ja">{#if entry.label}<ScriptText text={entry.label} titled={false} />{:else}—{/if}</span>
          </button>
        {:else}
          <a class="neighbor-tile" dir="ltr" href={cropAddress(entry.id)} class:disabled={disabled}
            aria-disabled={disabled ? 'true' : undefined} tabindex={disabled ? -1 : undefined}
            onpointerenter={() => !disabled && prefetchCrop(entry.id)} onfocus={() => !disabled && prefetchCrop(entry.id)}
            onclick={e => open(e, entry.id)}>
            <span class="neighbor-thumb">{#if entry.image}<Glyph item={entry} alt="" />{:else}<span class="neighbor-blank"></span>{/if}</span>
            <span class="neighbor-label" lang="ja">{#if entry.label}<ScriptText text={entry.label} titled={false} />{:else}—{/if}</span>
          </a>
        {/if}
      {/each}
    </div>
  </nav>
{:else if earlier}
  <div class="crop-neighbors">
    <div class="neighbor-bar">
      <div class="neighbor-actions">{@render earlier()}</div>
    </div>
  </div>
{/if}

<style>
  .crop-neighbors{margin-top:10px}
  .neighbor-bar{display:flex;justify-content:flex-end;align-items:center;gap:8px;margin-bottom:4px}
  .neighbor-actions{display:inline-flex;align-items:center;flex-wrap:wrap;gap:6px;margin-inline-end:auto}
  .merge-toggle{min-block-size:24px;padding:3px 8px;border:1px solid var(--line);border-radius:5px;background:var(--surface);color:var(--ink);font-size:11px;line-height:1.2;cursor:pointer}
  .merge-toggle:hover:not(:disabled){border-color:var(--accent);color:var(--accent)}
  .merge-toggle[aria-pressed="true"]{border-color:var(--accent);background:var(--accent-light);color:var(--accent);font-weight:600}
  .merge-toggle:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
  .neighbor-order{display:inline-flex;border:1px solid var(--line);border-radius:5px;background:var(--surface)}
  .neighbor-order button{border:0;border-radius:0;background:transparent;color:var(--muted);font-family:ui-monospace,SFMono-Regular,Consolas,monospace;font-size:10px;line-height:1;min-block-size:24px;padding:3px 6px;cursor:pointer}
  .neighbor-order button:first-child{border-radius:4px 0 0 4px}
  .neighbor-order button:last-child{border-radius:0 4px 4px 0}
  .neighbor-order button+button{border-left:1px solid var(--line)}
  .neighbor-order button:focus-visible{outline:2px solid var(--accent);outline-offset:-2px;position:relative;z-index:1}
  .neighbor-order button[aria-pressed="true"]{background:var(--accent-light);color:var(--accent);font-weight:600}
  .neighbor-order button:hover:not([aria-pressed="true"]){color:var(--ink)}
  .neighbor-strip{display:grid;grid-auto-flow:column;grid-auto-columns:minmax(48px,1fr);gap:6px;overflow-x:auto;padding:2px 0 4px}
  .neighbor-tile{position:relative;display:flex;flex-direction:column;align-items:center;gap:4px;padding:5px 4px;border:1px solid var(--line);border-radius:7px;background:var(--surface);color:inherit;text-decoration:none;min-width:48px}
  a.neighbor-tile:not(.disabled):hover,button.neighbor-tile.selectable:not(:disabled):hover{border-color:var(--accent);background:var(--accent-light)}
  button.neighbor-tile.selectable{cursor:pointer;font:inherit}
  button.neighbor-tile.selectable:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
  button.neighbor-tile.selectable.selected{border:2px solid var(--accent);padding:4px 3px;background:var(--accent-light)}
  button.neighbor-tile.selectable.far{opacity:.42;cursor:not-allowed;border-style:dashed}
  .select-mark{position:absolute;top:2px;right:4px;font-size:10px;font-weight:700;color:var(--accent);line-height:1}
  .neighbor-tile.current{border:2px solid var(--accent);padding:4px 3px;background:var(--accent-light)}
  .neighbor-tile.disabled{opacity:.5;pointer-events:none}
  .neighbor-thumb{display:flex;align-items:center;justify-content:center;width:38px;height:38px;border-radius:4px;overflow:hidden;background:var(--paper)}
  .neighbor-blank{width:100%;height:100%}
  .neighbor-label{font-family:var(--char-font);font-size:14px;line-height:1.1;max-width:100%;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
  .merge-panel{margin:4px 0 6px;padding:6px 8px;border:1px solid var(--accent);border-radius:7px;background:var(--accent-light);display:flex;flex-direction:column;gap:6px}
  .merge-hint{margin:0;font-size:12px;color:var(--ink);margin-inline-end:auto}
  .merge-warning{margin:0;padding:4px 8px;border-radius:5px;background:light-dark(#fdecea,#3b1d1b);color:light-dark(#b3261e,#ffb4ab);font-size:11px;line-height:1.35;margin-inline-end:auto}
  .merge-count{font-size:12px;font-weight:600;color:var(--ink);margin-inline-end:auto}
  .merge-controls{display:flex;flex-wrap:wrap;align-items:center;gap:6px}
  .merge-submit,.merge-cancel{min-block-size:26px;padding:3px 10px;font-size:12px;border-radius:5px;cursor:pointer}
  .merge-submit:disabled{opacity:.5;cursor:not-allowed}
  .merge-cancel{border:1px solid var(--line);background:var(--surface);color:var(--ink)}
</style>
