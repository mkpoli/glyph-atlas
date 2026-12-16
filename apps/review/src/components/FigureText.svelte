<script>
  // A registered figure, a character with an ideographic variation selector, rendered under the
  // reader's chosen face (`lib/figures.js`): Atlas Sans Figures or a han-compose Sans drawing in
  // Sans mode, and MJ Figures / Atlas Serif Figures in Serif mode (also used as fallback when Sans
  // cannot reproduce the sequence). `forceFace` ('sans' | 'serif') pins a specific face for
  // side-by-side comparison previews.
  import { isFigure } from '../lib/mjFigures.js'
  import { cachedFigureSansDrawing, figureInfo, resolveFigureSansDrawing } from '../lib/figures.js'
  let { text = '', forceFace = '' } = $props()
  let info = $state(null)
  let sansDrawing = $state(null)
  $effect(() => {
    const of = text
    info = null
    sansDrawing = null
    if (!isFigure(of)) return
    let live = true
    figureInfo(of).then(found => {
      if (!live) return
      info = found
      if (!found.sansFont && found.ids) {
        const cached = cachedFigureSansDrawing(found.ids)
        if (cached) { sansDrawing = cached; return }
        resolveFigureSansDrawing(found.ids).then(url => {
          if (live && url) sansDrawing = url
        }, () => {})
      }
    }, () => {})
    return () => { live = false }
  })
  const face = name => name ? `"${name}"` : null
</script>

{#if forceFace === 'serif'}
  <span class:figure={info?.serif} style:--figure-sans={face(info?.serif)} style:--figure-serif={face(info?.serif)}>{text}</span>
{:else if forceFace === 'sans'}
  {#if sansDrawing}
    <span class="figure-sans ids-drawing" style:--drawing={`url("${sansDrawing}")`}><span class="ids-copy">{text}</span></span>
  {:else}
    <span class:figure={info?.sans} style:--figure-sans={face(info?.sans)} style:--figure-serif={face(info?.sans)}>{text}</span>
  {/if}
{:else if sansDrawing}
  <span class="figure-dual"><span class="figure-sans ids-drawing" style:--drawing={`url("${sansDrawing}")`}><span class="ids-copy">{text}</span></span><span class="figure-serif figure" style:--figure-serif={face(info?.serif)}>{text}</span></span>
{:else}
  <span class:figure={info?.sans || info?.serif} style:--figure-sans={face(info?.sans)} style:--figure-serif={face(info?.serif)}>{text}</span>
{/if}

<style>
  .figure{font-family:var(--figure-sans,var(--char-face)),var(--char-font)}
  :global(:root[data-typeface=serif]) .figure{font-family:var(--figure-serif,var(--char-face)),var(--char-font)}
  .figure-dual{display:inline}
  .figure-sans{position:relative;display:inline-block;width:1em;height:1em;vertical-align:-0.12em;background:currentColor;
    -webkit-print-color-adjust:exact;print-color-adjust:exact;
    -webkit-mask:var(--drawing) center/contain no-repeat;mask:var(--drawing) center/contain no-repeat}
  .figure-dual .figure-serif{display:none}
  :global(:root[data-typeface=serif]) .figure-dual .figure-sans{display:none}
  :global(:root[data-typeface=serif]) .figure-dual .figure-serif{display:inline}
  .ids-copy{position:absolute;inset:0;overflow:hidden;white-space:nowrap;color:transparent;clip-path:inset(50%)}
  @media (forced-colors: active){.figure-sans{forced-color-adjust:none;background:CanvasText}}
</style>
