<script module>
  const ownCache = new Map()
  const cropsCache = new Map()
</script>

<script>
  // What an IDS chip opens (`lib/idsCard.js`): its description as text, coloured by layer with a line
  // under what each operator takes, a button that copies it, and the same layers as boxes laid out as
  // the operators place their parts. Pointing at a part marks it in both. `stay` and `leave` keep the
  // card while the pointer or the focus is in it.
  import { onMount } from 'svelte'
  import CopyValue from './CopyValue.svelte'
  import FigureText from './FigureText.svelte'
  import Glyph from './Glyph.svelte'
  import OperatorIcon from './OperatorIcon.svelte'
  import ScriptText from './ScriptText.svelte'
  import ZiLink from './ZiLink.svelte'
  import { normaliseParts } from '../../../cloudflare/src/customParts.ts'
  import { OP_NAMES, isNode, write } from '../lib/ids.js'
  import { decomposable, lookupChar, pickOwnIds, unencoded } from '../lib/decompose.js'
  import { cachedFigureSansDrawing, figureInfo, isVariantSequence, resolveFigureSansDrawing } from '../lib/figures.js'
  import { formCrops } from '../lib/forms.js'
  import { getFontSource, onFontSourceChange } from '../lib/fontSource.js'
  import { drawnHeads } from '../lib/grassHeads.js'
  import { cropAddress } from '../lib/inspector.svelte.js'
  import { ids as readIds } from '../lib/layers.js'
  import { isSeal } from '../lib/cardTiers.js'
  import { boxLayout, boxSize, height, readSequence, tint } from '../lib/idsView.js'
  import { placeBeside } from '../lib/popoverPlace.js'
  import { t } from '../lib/i18n.svelte.js'
  const FIGURE_CROPS_LIMIT = 6
  let { text = '', char = '', script = '', lang = '', meta = '', side = false, oncompose = null, trigger, stay, leave, hide } = $props()
  let ownIds = $state('')
  let ownLoading = $state(false)
  let figInfo = $state(null)
  let figLoading = $state(false)
  let figSansDrawing = $state(null)
  let gwFailed = $state(false)
  let cropsState = $state({ key: '', loading: false, items: [] })
  const figure = $derived(isVariantSequence(char))
  const canReadOwn = $derived(Boolean(!figure && char && !isSeal(char) && decomposable(char)))
  const shownMeta = $derived(meta || figInfo?.mj || '')
  const rawText = $derived(
    figure
      ? (figInfo?.ids || text || ownIds)
      : (canReadOwn ? (ownIds || (ownLoading ? '' : text)) : text)
  )
  // A character's own sequence is written with the grass heads its glyph draws in the site's face
  // (`grassHeads.js`); a reader's own fonts are not described.
  let fontSource = $state(getFontSource())
  let typeface = $state(typeof document === 'undefined' || document.documentElement.dataset.typeface !== 'serif' ? 'sans' : 'serif')
  $effect(() => onFontSourceChange(next => { fontSource = next }))
  $effect(() => {
    const root = document.documentElement
    const read = () => { typeface = root.dataset.typeface === 'serif' ? 'serif' : 'sans' }
    read()
    const observer = new MutationObserver(read)
    observer.observe(root, { attributes: true, attributeFilter: ['data-typeface'] })
    return () => observer.disconnect()
  })
  const face = $derived(fontSource === 'web' ? typeface : '')
  const written = $derived(char && !figure && rawText ? drawnHeads(char, rawText, face) : rawText)
  const shown = $derived(written ? (/[{&#]/.test(written) ? normaliseParts(written) : written) : '')
  const tree = $derived(shown ? readSequence(shown) : null)
  const size = $derived(tree ? boxSize(tree) : null)
  // A part's side in pixels: smaller the more parts stand beside or over each other.
  const unit = $derived(size ? Math.max(24, Math.min(46, 300 / size.width, 240 / size.height)) : 32)
  const codePoint = $derived(char ? [...char].map(c => 'U+' + c.codePointAt(0).toString(16).toUpperCase().padStart(4, '0')).join(' ') : '')
  const hasSansRef = $derived(Boolean(figInfo?.sansFont || figSansDrawing || figInfo?.compatibility))
  const hasSerifRef = $derived(Boolean(figInfo?.serif || figInfo?.compatibility))
  const key = path => path.join('.')
  let root, hovered = $state(null)
  const within = path => hovered !== null && (hovered === '' || key(path) === hovered || key(path).startsWith(hovered + '.'))
  export const element = () => root
  export function enter() { root?.querySelector('button:not([disabled]), a[href]')?.focus() }

  const place = () => {
    const at = trigger.getBoundingClientRect()
    // What it describes has gone, or been scrolled away.
    if (!trigger.isConnected || !at.width || at.bottom < 0 || at.top > innerHeight) hide()
    else {
      placeBeside(root, trigger, { side })
      // What stands over the trigger, as the count of a chip, goes under it while the card is there.
      trigger.toggleAttribute('data-card-above', root.getBoundingClientRect().bottom <= at.top)
    }
  }
  function keydown(event) {
    if (event.key === 'Escape') {
      event.preventDefault(); event.stopPropagation()
      if (root.contains(document.activeElement)) trigger.focus({ preventScroll: true })
      hide()
    } else if (event.key === 'Tab' && root.contains(document.activeElement)) {
      const focusable = [...root.querySelectorAll('button:not([disabled]), [href], [tabindex]:not([tabindex="-1"])')]
      const index = focusable.indexOf(document.activeElement)
      const next = index + (event.shiftKey ? -1 : 1)
      if (next >= 0 && next < focusable.length) {
        event.preventDefault()
        focusable[next].focus()
      } else {
        // Back to what it describes, or on from there.
        if (event.shiftKey) event.preventDefault()
        trigger.focus({ preventScroll: true })
        if (!event.shiftKey) hide()
      }
    }
  }
  const replace = () => queueMicrotask(() => { if (root?.matches(':popover-open')) place() })
  $effect(() => {
    if (!figure) {
      figInfo = null; figLoading = false; figSansDrawing = null; gwFailed = false
      cropsState = { key: '', loading: false, items: [] }
      return
    }
    const target = char
    figInfo = null; figLoading = true; figSansDrawing = null; gwFailed = false
    let cancelled = false
    figureInfo(target).then(found => {
      if (cancelled) return
      figInfo = found
      figLoading = false
      replace()
      if (!found.sansFont && !found.sansHidden && found.ids) {
        const cached = cachedFigureSansDrawing(found.ids)
        if (cached) { figSansDrawing = cached; replace(); return }
        resolveFigureSansDrawing(found.ids).then(url => {
          if (!cancelled && url) { figSansDrawing = url; replace() }
        }, () => {})
      }
    }, () => { if (!cancelled) figLoading = false })
    if (cropsCache.has(target)) {
      cropsState = { key: target, loading: false, items: cropsCache.get(target) }
      replace()
    } else {
      cropsState = { key: target, loading: true, items: [] }
      formCrops(target, FIGURE_CROPS_LIMIT).then(res => {
        const items = res?.items ?? []
        cropsCache.set(target, items)
        if (!cancelled) { cropsState = { key: target, loading: false, items }; replace() }
      }, () => {
        if (!cancelled) { cropsState = { key: target, loading: false, items: [] }; replace() }
      })
    }
    return () => { cancelled = true }
  })
  $effect(() => {
    const needFallback = figure && !figLoading && !figInfo?.ids && !text && char && decomposable(char)
    if (!canReadOwn && !needFallback) { ownIds = ''; ownLoading = false; return }
    const key = lookupChar(char)
    if (ownCache.has(key)) {
      ownIds = pickOwnIds(ownCache.get(key), { char: key, lang })
      ownLoading = false
      return
    }
    ownIds = ''
    ownLoading = true
    let cancelled = false
    readIds(key).then(found => {
      ownCache.set(key, found)
      if (!cancelled) {
        ownIds = pickOwnIds(found, { char: key, lang })
        ownLoading = false
        queueMicrotask(() => { if (!cancelled && root?.matches(':popover-open')) place() })
      }
    }).catch(() => {
      if (!cancelled) { ownIds = ''; ownLoading = false }
    })
    return () => { cancelled = true }
  })
  onMount(() => {
    root.showPopover()
    place()
    const stop = new AbortController(), options = { signal: stop.signal, capture: true }
    document.addEventListener('keydown', keydown, options)
    document.addEventListener('pointerdown', event => { if (!root.contains(event.target) && !trigger.contains(event.target)) hide() }, options)
    window.addEventListener('resize', place, options)
    window.addEventListener('scroll', event => { if (!root.contains(event.target)) place() }, options)
    return () => { stop.abort(); trigger.removeAttribute('data-card-above') }
  })
</script>

{#snippet glyph(part)}
  {@const n = unencoded(part)}
  {@const normalized = n !== null ? normaliseParts(part) : part}
  {#if n !== null && normalized === part}<span class="unencoded" title={t('form.ids.from.unencoded', { n })}>{part}</span>{:else}<ScriptText text={normalized} script="han" {lang} titled={false} />{/if}
{/snippet}

{#snippet run(part, path)}
  {#if isNode(part)}<span class="scope" style:--tint={tint(path, true)} style:--lane={height(part)}><span class="mark" class:hovered={within(path)} data-path={key(path)} title={t(`form.ids.op.${OP_NAMES[part.op]}`)}>{part.op}</span>{#each part.parts as inner, i (i)}{@render run(inner, [...path, i])}{/each}</span>{:else}<span class="mark" class:hovered={within(path)} data-path={key(path)}>{@render glyph(part)}</span>{/if}
{/snippet}

{#snippet box(part, path)}
  {#if isNode(part)}
    <div class="node {boxLayout(part)}" class:hovered={key(path) === hovered} data-op={part.op} data-path={key(path)} style:--tint={tint(path, true)}>
      <div class="head" title={t(`form.ids.op.${OP_NAMES[part.op]}`)}><OperatorIcon op={part.op} size={13} />{#if path.length}<span>{write(part)}</span>{/if}</div>
      <div class="parts">
        {#each part.parts as inner, i (i)}
          <div class="cell" data-index={i} style:flex-grow={boxSize(inner)[boxLayout(part) === 'row' ? 'width' : 'height']}>{@render box(inner, [...path, i])}</div>
        {/each}
      </div>
    </div>
  {:else}
    <div class="part" class:hovered={key(path) === hovered} data-path={key(path)} style:--tint={tint(path)}>{@render glyph(part)}</div>
  {/if}
{/snippet}

<!-- svelte-ignore a11y_no_static_element_interactions -->
<div class="ids-card" popover="manual" role="group" aria-label={tree ? t('form.ids.label') : char} bind:this={root}
  onpointerenter={stay} onpointerleave={event => { hovered = null; if (event.pointerType !== 'touch') leave() }} onfocusin={stay} onfocusout={leave}
  onpointermove={event => { hovered = event.target.closest('[data-path]')?.dataset.path ?? null }}>
  {#if char}
    <div class="char-line">
      <span class="encoded-char" lang={lang || 'ja'}><ScriptText text={char} {script} {lang} titled={false} /></span>
      {#if codePoint}<span class="char-meta">{codePoint}{#if shownMeta} · {shownMeta}{/if}</span>{/if}
      <ZiLink character={char} compact />
      <CopyValue value={char} />
    </div>
  {/if}
  {#if figure && figInfo}
    <div class="figure-refs" role="group" aria-label={t('form.figure.references')}>
      {#if hasSansRef}
        <div class="figure-ref" title={figInfo.sansSource || 'han-compose'}>
          <span class="figure-ref-glyph" lang={lang || 'ja'}><FigureText text={char} forceFace="sans" /></span>
          <span class="figure-ref-label">{t('menu.typeface.sans')}</span>
        </div>
      {/if}
      {#if hasSerifRef}
        <div class="figure-ref" title={figInfo.mjFont ? 'IPAmj明朝' : 'Atlas Serif'}>
          <span class="figure-ref-glyph" lang={lang || 'ja'}><FigureText text={char} forceFace="serif" /></span>
          <span class="figure-ref-label">{figInfo.mjFont ? 'IPAmj' : t('menu.typeface.serif')}</span>
        </div>
      {/if}
      {#if figInfo.glyphwikiSvg}
        <a class="figure-ref figure-ref-link" href={figInfo.glyphwikiPage} target="_blank" rel="noopener noreferrer" title={`GlyphWiki · ${figInfo.glyphwikiName}`}>
          <span class="figure-ref-glyph">
            {#if !gwFailed}
              <img class="gw-glyph" src={figInfo.glyphwikiSvg} alt={figInfo.glyphwikiName} loading="lazy" decoding="async" onerror={() => gwFailed = true} />
            {:else if figInfo.atlasSerifFont}
              <span class="gw-fallback" style:font-family={`"${figInfo.atlasSerifFont}", var(--char-font)`}>{char}</span>
            {:else}
              <span class="gw-missing">—</span>
            {/if}
          </span>
          <span class="figure-ref-label">GlyphWiki</span>
        </a>
      {/if}
    </div>
    <div class="figure-crops">
      <span class="figure-crops-label">{t('form.figure.crops')}</span>
      {#if cropsState.loading}
        <div class="figure-crops-strip" aria-busy="true">
          <span class="figure-crop-skeleton"></span><span class="figure-crop-skeleton"></span><span class="figure-crop-skeleton"></span>
        </div>
      {:else if cropsState.items.length}
        <div class="figure-crops-strip">
          {#each cropsState.items as item (item.id)}
            <a class="figure-crop-link" href={cropAddress(item.id)} title={item.label} aria-label={t('chips.showCharacter', { char: item.label })} onclick={hide}>
              <Glyph {item} alt="" />
            </a>
          {/each}
        </div>
      {:else}
        <span class="figure-crops-empty">{t('form.figure.noCrops')}</span>
      {/if}
    </div>
  {/if}
  {#if tree}
    <div class="line">
      <span class="sequence" role="img" aria-label={shown} lang={lang || 'ja'} style:--lanes={height(tree)}>{@render run(tree, [])}</span>
      <span class="line-actions"><ZiLink character={shown} compact /><CopyValue value={shown} /></span>
    </div>
    <div class="boxes" aria-hidden="true" lang={lang || 'ja'} style:--unit="{unit}px">{@render box(tree, [])}</div>
  {/if}
  {#if oncompose}
    <div class="card-actions">
      <button type="button" class="compose-from" onclick={() => { const start = tree ? shown : char, compose = oncompose; hide(); compose(start) }}>{t('form.ids.createFrom')}</button>
    </div>
  {/if}
</div>

<style>
  .ids-card{inset:auto;margin:0;width:max-content;max-width:min(360px,calc(100vw - 16px));padding:12px;border:1px solid var(--line);border-radius:10px;
    background:var(--surface);color:var(--ink);box-shadow:0 6px 24px var(--shadow);font-size:16px;font-weight:400;line-height:1.4;letter-spacing:normal;text-align:left;
    white-space:normal;cursor:default;overflow:auto;overscroll-behavior:contain;user-select:text;-webkit-user-select:text}
  .ids-card:popover-open{position:fixed;display:flex;flex-direction:column;gap:10px}
  .ids-card :global(.script-char[data-script]){color:inherit}
  .char-line{display:flex;align-items:center;gap:8px}
  .char-line:not(:last-child){padding-bottom:8px;border-bottom:1px solid var(--line)}
  .encoded-char{font-family:var(--char-font);font-size:24px;line-height:1.1;color:var(--ink)}
  .char-meta{font-family:ui-monospace,SFMono-Regular,Consolas,monospace;font-size:11px;color:var(--muted)}
  .char-line :global(.copy-value){opacity:1;margin:0 -4px 0 auto}
  .figure-refs{display:flex;align-items:stretch;gap:6px;padding-bottom:8px;border-bottom:1px solid var(--line)}
  .figure-ref{flex:1 1 0;min-width:64px;display:flex;flex-direction:column;align-items:center;gap:3px;padding:6px 6px 5px;
    border:1px solid var(--line);border-radius:7px;background:var(--surface-subtle);color:var(--ink);text-decoration:none}
  .figure-ref-link:hover,.figure-ref-link:focus-visible{border-color:var(--accent);color:var(--accent)}
  .figure-ref-glyph{display:grid;place-items:center;width:36px;height:36px;font-size:30px;line-height:1;font-family:var(--char-font)}
  .figure-ref-glyph :global(.ids-drawing){width:30px;height:30px;vertical-align:0}
  .gw-glyph{width:32px;height:32px;object-fit:contain;display:block}
  :global(:root[data-theme=dark]) .gw-glyph{filter:invert(1);opacity:.92}
  @media (prefers-color-scheme: dark){:global(:root:not([data-theme=light])) .gw-glyph{filter:invert(1);opacity:.92}}
  .gw-missing{font-size:16px;color:var(--muted)}
  .figure-ref-label{font-size:10px;line-height:1.2;color:var(--muted);white-space:nowrap}
  .figure-ref-link:hover .figure-ref-label{color:var(--accent)}
  .figure-crops{display:flex;flex-direction:column;gap:5px;padding-bottom:8px;border-bottom:1px solid var(--line)}
  .figure-crops:last-child{padding-bottom:0;border-bottom:0}
  .figure-crops-label{font-size:11px;line-height:1.2;color:var(--muted)}
  .figure-crops-strip{display:flex;flex-wrap:wrap;gap:5px}
  .figure-crop-link{display:block;width:40px;height:40px;border:1px solid var(--line);border-radius:6px;overflow:hidden;background:var(--surface-subtle)}
  .figure-crop-link:hover,.figure-crop-link:focus-visible{border-color:var(--accent)}
  .figure-crop-link :global(.crop-paint){width:100%;height:100%}
  .figure-crop-skeleton{width:40px;height:40px;border-radius:6px;background:var(--surface-subtle);border:1px solid var(--line)}
  .figure-crops-empty{font-size:11px;line-height:1.3;color:var(--muted)}
  .line{display:flex;align-items:flex-start;gap:8px}
  .line-actions{display:inline-flex;align-items:center;gap:6px;margin:1px -4px 0 auto;flex-shrink:0}
  .line :global(.copy-value){opacity:1}
  .card-actions{display:flex;padding-top:8px;border-top:1px solid var(--line)}
  .compose-from{width:100%;display:inline-flex;align-items:center;justify-content:center;gap:6px;padding:5px 10px;
    border:1px solid var(--line-strong);border-radius:6px;background:var(--surface-subtle);color:var(--ink);
    font:inherit;font-size:12px;line-height:1.4;cursor:pointer}
  .compose-from:hover{border-color:var(--accent);color:var(--accent);background:var(--accent-light)}
  .compose-from:focus-visible{outline:2px solid var(--focus-ring);outline-offset:2px}
  /* Each operator draws a line under what it takes, the outer lines lower; a long run wraps. */
  .sequence{min-width:0;font-family:var(--char-font);font-size:20px;line-height:calc(1.4em + var(--lanes) * 8px);line-break:anywhere;overflow-wrap:anywhere;margin-top:calc(var(--lanes) * -4px)}
  .scope{padding-bottom:calc(1px + var(--lane) * 4px);border-bottom:1.5px solid color-mix(in oklab,var(--tint) 60%,var(--ink-soft))}
  .mark{padding:1px 0;color:color-mix(in oklab,var(--ink) 76%,var(--tint));background:color-mix(in oklab,var(--tint) 14%,transparent)}
  .mark.hovered{background:color-mix(in oklab,var(--tint) 44%,transparent)}
  .unencoded{font-family:ui-monospace,monospace;font-size:.6em}

  .boxes{--leaf:calc(var(--unit) * .6);display:grid;min-width:132px;overflow:auto}
  .node{display:flex;flex-direction:column;height:100%;min-width:0;padding:3px 5px 5px;border:1.5px dashed color-mix(in oklab,var(--tint) 55%,var(--line-strong));border-radius:8px;
    background:color-mix(in oklab,var(--tint) 10%,var(--surface))}
  .head{display:flex;align-items:center;gap:5px;min-width:0;margin-bottom:3px;font:11px/1.5 var(--char-font);color:var(--muted)}
  /* The boxes give a node its width; its own sequence takes what they leave. */
  .head span{flex:1 1 0;width:0;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
  .parts{flex:1;display:flex;gap:5px;min-width:0}
  .column > .parts{flex-direction:column}
  .cell{flex:1 1 auto;display:grid;min-width:0}
  .part{display:grid;place-items:center;min-width:var(--unit);min-height:var(--unit);padding:2px 4px;border:1px solid color-mix(in oklab,var(--tint) 45%,var(--line));border-radius:6px;
    font-family:var(--char-font);font-size:var(--leaf);line-height:1.2;background:color-mix(in oklab,var(--tint) 12%,var(--surface));color:color-mix(in oklab,var(--ink) 80%,var(--tint))}
  .node.hovered,.part.hovered{border-color:var(--accent);border-style:solid}
  .part.hovered{background:color-mix(in oklab,var(--tint) 34%,var(--surface))}
  /* An enclosure: the first part fills the box, its glyph on the closed side, and the second sits
     inside it where the operator puts it. */
  .enclosure > .parts{display:grid;grid-template-columns:calc(var(--leaf) + 8px) minmax(min-content,1fr) calc(var(--leaf) + 8px);grid-template-rows:calc(var(--leaf) + 8px) minmax(min-content,1fr) calc(var(--leaf) + 8px);gap:0}
  .enclosure > .parts > .cell[data-index="0"]{grid-area:1/1/4/4}
  .enclosure > .parts > .cell[data-index="1"]{z-index:1;margin:4px}
  [data-op="⿴"] > .parts > [data-index="1"]{grid-area:2/2/3/3}
  [data-op="⿵"] > .parts > [data-index="1"]{grid-area:2/2/4/3}
  [data-op="⿶"] > .parts > [data-index="1"]{grid-area:1/2/3/3}
  [data-op="⿷"] > .parts > [data-index="1"]{grid-area:2/2/3/4}
  [data-op="⿸"] > .parts > [data-index="1"]{grid-area:2/2/4/4}
  [data-op="⿹"] > .parts > [data-index="1"]{grid-area:2/1/4/3}
  [data-op="⿺"] > .parts > [data-index="1"]{grid-area:1/2/3/4}
  [data-op="⿼"] > .parts > [data-index="1"]{grid-area:2/1/3/3}
  [data-op="⿽"] > .parts > [data-index="1"]{grid-area:1/1/3/3}
  .enclosure > .parts > [data-index="0"] > .part{place-items:start}
  [data-op="⿵"] > .parts > [data-index="0"] > .part{place-items:start center}
  [data-op="⿶"] > .parts > [data-index="0"] > .part{place-items:end center}
  [data-op="⿷"] > .parts > [data-index="0"] > .part{place-items:center start}
  [data-op="⿼"] > .parts > [data-index="0"] > .part{place-items:center end}
  [data-op="⿹"] > .parts > [data-index="0"] > .part{place-items:start end}
  [data-op="⿺"] > .parts > [data-index="0"] > .part{place-items:end start}
  [data-op="⿽"] > .parts > [data-index="0"] > .part{place-items:end}
</style>
