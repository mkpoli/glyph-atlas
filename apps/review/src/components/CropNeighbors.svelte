<script>
  // Contextual previous and next crops on the same page in slot order: a consistent horizontal strip
  // beneath the crop context view so readers can step to nearby crops without leaving the page.
  import { onMount } from 'svelte'
  import Glyph from './Glyph.svelte'
  import ScriptText from './ScriptText.svelte'
  import { cropAddress } from '../lib/inspector.svelte.js'
  import { prefetchCrop } from '../lib/cropCache.js'

  const ORDER_KEY = 'glyph-atlas:crop-neighbors-order'

  let { item, disabled = false, onvisit = null } = $props()
  let order = $state('rtl')
  const context = $derived(item?.context_crops ?? null)
  const previous = $derived(context?.previous ?? [])
  const next = $derived(context?.next ?? [])
  const hasAny = $derived(previous.length > 0 || next.length > 0)
  const currentLabel = $derived(item?.written_character ?? item?.label ?? '')
  // R-to-L puts following crops on the left and preceding crops on the right (matching vertical CJK pages).
  const leftItems = $derived(order === 'rtl' ? [...next].reverse() : previous)
  const rightItems = $derived(order === 'rtl' ? [...previous].reverse() : next)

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
  <nav class="crop-neighbors" aria-label="Contextual crops">
    <div class="neighbor-bar">
      <div class="neighbor-order" role="group" aria-label="Strip reading order">
        <button type="button" aria-pressed={order === 'rtl'} onclick={() => setOrder('rtl')}>R→L</button>
        <button type="button" aria-pressed={order === 'ltr'} onclick={() => setOrder('ltr')}>L→R</button>
      </div>
    </div>
    <div class="neighbor-strip">
      {#each leftItems as entry (entry.id)}
        <a class="neighbor-tile" href={cropAddress(entry.id)} class:disabled={disabled}
          aria-disabled={disabled ? 'true' : undefined} tabindex={disabled ? -1 : undefined}
          onpointerenter={() => !disabled && prefetchCrop(entry.id)} onfocus={() => !disabled && prefetchCrop(entry.id)}
          onclick={e => open(e, entry.id)}>
          <span class="neighbor-thumb">{#if entry.image}<Glyph item={entry} alt="" />{:else}<span class="neighbor-blank"></span>{/if}</span>
          <span class="neighbor-label" lang="ja">{#if entry.label}<ScriptText text={entry.label} titled={false} />{:else}—{/if}</span>
        </a>
      {/each}
      <span class="neighbor-tile current" aria-current="page">
        <span class="neighbor-thumb">{#if item?.image}<Glyph {item} alt="" />{:else}<span class="neighbor-blank"></span>{/if}</span>
        <span class="neighbor-label" lang="ja">{#if currentLabel}<ScriptText text={currentLabel} titled={false} />{:else}—{/if}</span>
      </span>
      {#each rightItems as entry (entry.id)}
        <a class="neighbor-tile" href={cropAddress(entry.id)} class:disabled={disabled}
          aria-disabled={disabled ? 'true' : undefined} tabindex={disabled ? -1 : undefined}
          onpointerenter={() => !disabled && prefetchCrop(entry.id)} onfocus={() => !disabled && prefetchCrop(entry.id)}
          onclick={e => open(e, entry.id)}>
          <span class="neighbor-thumb">{#if entry.image}<Glyph item={entry} alt="" />{:else}<span class="neighbor-blank"></span>{/if}</span>
          <span class="neighbor-label" lang="ja">{#if entry.label}<ScriptText text={entry.label} titled={false} />{:else}—{/if}</span>
        </a>
      {/each}
    </div>
  </nav>
{/if}

<style>
  .crop-neighbors{margin-top:10px}
  .neighbor-bar{display:flex;justify-content:flex-end;margin-bottom:4px}
  .neighbor-order{display:inline-flex;border:1px solid var(--line);border-radius:5px;overflow:hidden;background:var(--surface)}
  .neighbor-order button{border:0;border-radius:0;background:transparent;color:var(--muted);font-family:ui-monospace,SFMono-Regular,Consolas,monospace;font-size:10px;line-height:1;padding:3px 6px;cursor:pointer}
  .neighbor-order button+button{border-left:1px solid var(--line)}
  .neighbor-order button[aria-pressed="true"]{background:var(--accent-light);color:var(--accent);font-weight:600}
  .neighbor-order button:hover:not([aria-pressed="true"]){color:var(--ink)}
  .neighbor-strip{display:grid;grid-auto-flow:column;grid-auto-columns:minmax(48px,1fr);gap:6px;overflow-x:auto;padding:2px 0 4px}
  .neighbor-tile{display:flex;flex-direction:column;align-items:center;gap:4px;padding:5px 4px;border:1px solid var(--line);border-radius:7px;background:var(--surface);color:inherit;text-decoration:none;min-width:48px}
  a.neighbor-tile:not(.disabled):hover{border-color:var(--accent);background:var(--accent-light)}
  .neighbor-tile.current{border:2px solid var(--accent);padding:4px 3px;background:var(--accent-light)}
  .neighbor-tile.disabled{opacity:.5;pointer-events:none}
  .neighbor-thumb{display:flex;align-items:center;justify-content:center;width:38px;height:38px;border-radius:4px;overflow:hidden;background:var(--paper)}
  .neighbor-thumb :global(img){max-width:100%;max-height:100%;width:auto;height:auto;object-fit:contain;display:block}
  .neighbor-blank{width:100%;height:100%}
  .neighbor-label{font-family:var(--char-font);font-size:14px;line-height:1.1;max-width:100%;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
</style>
