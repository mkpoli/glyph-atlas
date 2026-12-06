<script>
  // Contextual previous and next crops on the same page in slot order: a consistent horizontal strip
  // beneath the crop context view so readers can step to nearby crops without leaving the page.
  import Glyph from './Glyph.svelte'
  import ScriptText from './ScriptText.svelte'
  import { cropAddress } from '../lib/inspector.svelte.js'
  import { prefetchCrop } from '../lib/cropCache.js'

  let { item, disabled = false, onvisit = null } = $props()
  const context = $derived(item?.context_crops ?? null)
  const previous = $derived(context?.previous ?? [])
  const next = $derived(context?.next ?? [])
  const hasAny = $derived(previous.length > 0 || next.length > 0)
  const currentLabel = $derived(item?.written_character ?? item?.label ?? '')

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
    <div class="neighbor-strip">
      {#each previous as entry (entry.id)}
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
      {#each next as entry (entry.id)}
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
  .crop-neighbors{margin-top:12px}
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
