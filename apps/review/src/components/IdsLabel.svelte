<script>
  // A 構形's label: its description, which opens its card (`IdsCard`), or a character with none. The
  // card of a `caption` leaves the forms under it clear. Any custom part (`&X-NNNNN;`, or legacy `{n}`)
  // is spelt as its identifier and drawn inline from the composer's drawing while keeping the identifier
  // selectable for copy.
  import { normaliseParts } from '../../../cloudflare/src/customParts.ts'
  import { paintDrawing, paintedDrawing } from '../lib/composer/paint.js'
  import { tokens } from '../lib/decompose.js'
  import { isPart } from '../lib/ids.js'
  import { idsCard } from '../lib/idsCard.js'
  let { text = '', caption = false, oncompose = null, card = true } = $props()
  const shown = $derived(/[{&#]/.test(text) ? normaliseParts(text) : text)
  const pieces = $derived(tokens(shown))
  let loaded = $state(0)
  const partDrawing = token => (void loaded, isPart(token) ? paintedDrawing(token) : null)
  $effect(() => {
    for (const token of pieces)
      if (isPart(token) && paintedDrawing(token) === undefined) paintDrawing(token).then(url => { if (url) loaded++ })
  })
</script>

<span class="ids-label" lang="zh" {@attach card ? idsCard(shown, { side: caption, oncompose }) : null}>{#each pieces as token, at (at)}{#if partDrawing(token)}<span class="ids-drawing ids-part" style:--drawing={`url("${partDrawing(token)}")`}><span class="ids-copy">{token}</span></span>{:else}{token}{/if}{/each}</span>

<style>
  .ids-label:global([role=button]){cursor:help;border-radius:3px}
  .ids-label:global([role=button]:is(:hover,[aria-expanded=true])){color:var(--accent)}
  .ids-label:focus-visible{outline:2px solid var(--focus-ring);outline-offset:2px}
  .ids-drawing{position:relative;display:inline-block;width:1em;height:1em;vertical-align:-0.12em;background:currentColor;
    -webkit-print-color-adjust:exact;print-color-adjust:exact;
    -webkit-mask:var(--drawing) center/contain no-repeat;mask:var(--drawing) center/contain no-repeat}
  .ids-copy{position:absolute;inset:0;overflow:hidden;white-space:nowrap;color:transparent;clip-path:inset(50%)}
  @media (forced-colors: active){.ids-drawing{forced-color-adjust:none;background:CanvasText}}
</style>
