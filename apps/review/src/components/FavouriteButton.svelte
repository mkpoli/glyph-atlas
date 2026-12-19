<script>
  // A star for the crop on show; starred crops are listed on the favourites page.
  import { isFavourite, setFavourite } from '../lib/favourites.svelte.js'
  import { t } from '../lib/i18n.svelte.js'
  let { id, shortcut = false } = $props()
  const starred = $derived(isFavourite(id))
  let failed = $state('')
  export async function toggle() {
    failed = ''
    try { await setFavourite(id, !starred) } catch (error) { failed = error.message }
  }
  const label = $derived(starred ? t('favourites.remove') : t('favourites.add'))
</script>

<button type="button" class="icon-button favourite" class:starred aria-pressed={starred} aria-keyshortcuts={shortcut ? 'f' : undefined}
        title={failed || (shortcut ? `${label} (F)` : label)}
        aria-label={label} onclick={toggle}>
  <svg viewBox="0 0 24 24" fill={starred ? 'currentColor' : 'none'} stroke="currentColor" stroke-width="1.6" stroke-linejoin="round" aria-hidden="true"><path d="M12 3.5l2.6 5.3 5.9.9-4.3 4.1 1 5.8-5.2-2.7-5.2 2.7 1-5.8-4.3-4.1 5.9-.9z"/></svg>{#if shortcut}<kbd class="favourite-key" aria-hidden="true">F</kbd>{/if}
</button>

<style>
  .favourite{display:inline-flex;align-items:center;gap:4px;width:auto;min-width:30px;color:var(--muted);padding:4px 6px}
  .favourite svg{width:20px;height:20px;flex-shrink:0}
  .favourite-key{font-family:ui-monospace,SFMono-Regular,Consolas,monospace;font-size:9px;padding:1px 4px;border:1px solid var(--line);border-radius:4px;color:var(--muted);line-height:1.2}
  @media(hover:none) and (pointer:coarse){.favourite-key{display:none}}
  @media(max-width:700px){.favourite-key{display:none}}
  .favourite:hover{color:var(--ink)}
  .favourite.starred{color:var(--accent)}
</style>
