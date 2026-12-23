<script>
  // Every character an IDS pattern finds, each with its crops under the other filters, most first: the crops
  // below come a page at a time, one character after another. A press opens the character's gallery.
  import FormText from './FormText.svelte'
  import { characterAddress } from '../lib/addresses.js'
  import { formatNumber, localize, t } from '../lib/i18n.svelte.js'
  import { codesOf } from '../lib/graphemeGroups.js'
  let { items = [], onchoose = () => {} } = $props()
  const STEP = 60
  let shown = $state(STEP)
  $effect.pre(() => { void items; shown = STEP })
  function press(event, item) {
    if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return
    event.preventDefault()
    onchoose(item)
  }
</script>

<section class="matched" aria-label={t('explore.meta.characters', { count: items.length })}>
  <p>{t('explore.meta.characters', { count: items.length })}</p>
  <ul>
    {#each items.slice(0, shown) as item (item.char)}
      <li><a href={localize(characterAddress(codesOf(item.char)))} onclick={event => press(event, item)}><FormText text={item.char} card={false} tag={false} inline /><small>{formatNumber(item.count)}</small></a></li>
    {/each}
    {#if items.length > shown}<li><button type="button" onclick={() => shown += STEP * 5}>{t('forms.showMore', { count: items.length - shown })}</button></li>{/if}
  </ul>
</section>

<style>
  .matched{margin:14px 0 6px}
  p{margin:0 0 8px;font-size:12px;color:var(--muted);font-variant-numeric:tabular-nums}
  ul{display:flex;flex-wrap:wrap;gap:4px;margin:0;padding:0;list-style:none;max-height:236px;overflow-y:auto;scrollbar-width:thin;scrollbar-color:var(--line) transparent}
  a,button{display:inline-flex;align-items:baseline;gap:5px;height:34px;padding:0 8px;box-sizing:border-box;border:1px solid var(--line);border-radius:7px;background:transparent;color:var(--ink);text-decoration:none;white-space:nowrap;cursor:pointer}
  a{font:20px/32px var(--char-font)}
  button{align-items:center;font-size:12px;color:var(--ink-soft)}
  a:hover,button:hover{border-color:var(--accent);background:var(--accent-light)}
  a:focus-visible,button:focus-visible{outline:2px solid var(--focus-ring);outline-offset:-2px}
  small{font:11px/1 var(--ga-font-ui);color:var(--muted);font-variant-numeric:tabular-nums}
</style>
