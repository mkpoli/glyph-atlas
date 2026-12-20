<script>
  // A registered figure, a character with an ideographic variation selector, rendered under the
  // reader's chosen face (`lib/figures.js`): native/regional Noto Sans CJK or Plangothic when
  // mapped by the IVD regional font index, else strict han-compose Sans composition, and MJ Figures
  // / Atlas Serif Figures in Serif mode (also used as fallback when Sans cannot reproduce it).
  // `forceFace` ('sans' | 'serif') pins a specific face for side-by-side comparison previews. A
  // standardized variation sequence, which few fonts map, shows its compatibility ideograph.
  import { isFigure } from '../lib/mjFigures.js'
  import { cachedFigureSansDrawing, compatibilityOf, figureInfo, resolveFigureSansDrawing } from '../lib/figures.js'
  import { getFontSource, onFontSourceChange } from '../lib/fontSource.js'
  let { text = '', forceFace = '' } = $props()
  let info = $state(null)
  let sansDrawing = $state(null)
  let fontSource = $state(getFontSource())
  $effect(() => onFontSourceChange(next => { fontSource = next }))
  $effect(() => {
    const of = text
    info = null
    sansDrawing = null
    if (fontSource !== 'web' || !isFigure(of)) return
    let live = true
    figureInfo(of).then(found => {
      if (!live) return
      info = found
      if (!found.sansFont && !found.sansHidden && found.ids) {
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
  const compatibility = $derived(compatibilityOf(text))
  const forcedFamily = $derived(forceFace === 'sans' ? 'Atlas Sans' : forceFace === 'serif' ? 'Atlas Serif' : null)
  const aliasedSans = $derived(Boolean(info?.sansFont && info.sansText && info.sansText !== text))
</script>

{#if compatibility}
  <span class="figure-sans-text figure" style:--figure-sans={face(forcedFamily)} style:--figure-serif={face(forcedFamily)}><span class="figure-visual" aria-hidden="true">{compatibility}</span><span class="ids-copy">{text}</span></span>
{:else if forceFace === 'serif'}
  <span class:figure={info?.serif} style:--figure-sans={face(info?.serif)} style:--figure-serif={face(info?.serif)}>{text}</span>
{:else if forceFace === 'sans'}
  {#if aliasedSans}
    <span class="figure-sans-text figure" style:--figure-sans={face(info.sansFont)} style:--figure-serif={face(info.sansFont)}><span class="figure-visual" aria-hidden="true">{info.sansText}</span><span class="ids-copy">{text}</span></span>
  {:else if sansDrawing}
    <span class="figure-sans ids-drawing" style:--drawing={`url("${sansDrawing}")`}><span class="ids-copy">{text}</span></span>
  {:else}
    <span class:figure={info?.sans} style:--figure-sans={face(info?.sans)} style:--figure-serif={face(info?.sans)}>{text}</span>
  {/if}
{:else if aliasedSans}
  <span class="figure-dual"><span class="figure-sans-text figure" style:--figure-sans={face(info.sansFont)}><span class="figure-visual" aria-hidden="true">{info.sansText}</span><span class="ids-copy">{text}</span></span><span class="figure-serif figure" style:--figure-serif={face(info?.serif)}>{text}</span></span>
{:else if sansDrawing}
  <span class="figure-dual"><span class="figure-sans ids-drawing" style:--drawing={`url("${sansDrawing}")`}><span class="ids-copy">{text}</span></span><span class="figure-serif figure" style:--figure-serif={face(info?.serif)}>{text}</span></span>
{:else}
  <span class:figure={info?.sans || info?.serif} style:--figure-sans={face(info?.sans)} style:--figure-serif={face(info?.serif)}>{text}</span>
{/if}

<style>
  .figure{font-family:var(--figure-sans,var(--char-face)),var(--char-font)}
  :global(:root[data-typeface=serif]) .figure{font-family:var(--figure-serif,var(--char-face)),var(--char-font)}
  :global(:root[data-font-source=system]) .figure,:global(:root[data-font-source=browser]) .figure{font-family:var(--char-font)}
  .figure-dual{display:inline}
  .figure-sans-text{position:relative;display:inline}
  .figure-visual{user-select:none;-webkit-user-select:none}
  .figure-sans{position:relative;display:inline-block;width:1em;height:1em;vertical-align:-0.12em;background:currentColor;
    -webkit-print-color-adjust:exact;print-color-adjust:exact;
    -webkit-mask:var(--drawing) center/contain no-repeat;mask:var(--drawing) center/contain no-repeat}
  .figure-dual .figure-serif{display:none}
  :global(:root[data-typeface=serif]) .figure-dual .figure-sans,
  :global(:root[data-typeface=serif]) .figure-dual .figure-sans-text{display:none}
  :global(:root[data-typeface=serif]) .figure-dual .figure-serif{display:inline}
  .ids-copy{position:absolute;inset:0;overflow:hidden;white-space:nowrap;color:transparent;clip-path:inset(50%)}
  @media (forced-colors: active){.figure-sans{forced-color-adjust:none;background:CanvasText}}
</style>
