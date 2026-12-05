<script>
  // The crop's grapheme (字種) row, aligned on the same left-label rail as 讀音, 字樣 and 書體.
  // The trigger chip shows the grapheme's label (島岛) and opens CropGrapheme directly underneath it.
  import { tick } from 'svelte'
  import ScriptText from './ScriptText.svelte'
  import CropGrapheme from './CropGrapheme.svelte'
  import { readAs } from '../lib/identity.js'
  import { graphemeLabel, labelParts } from '$worker/graphemeLabel.ts'
  import { graphemeChoices } from '../lib/cropGraphemes.js'
  import { keyText } from '../lib/codePoints.js'
  import { t } from '../lib/i18n.svelte.js'

  let { item, disabled = false, working = null, saved = null, suggestions = [] } = $props()
  const written = $derived(item?.written_character ?? item?.label ?? '')
  const other = $derived(readAs(item))

  let resolved = $state({ char: null, own: null })
  $effect(() => {
    const asked = written
    if (!item || !asked) return
    graphemeChoices(asked).then(choices => { if (asked === written) resolved = { char: asked, own: choices.own } })
      .catch(() => {})
  })
  const graphemeHead = $derived.by(() => {
    if (other) return { code_point: other.grapheme, char: other.char }
    const filed = item?.grapheme
    if (filed && typeof filed === 'object' && filed.char) return { code_point: filed.code_point, char: filed.char }
    if (typeof filed === 'string' && keyText(filed)) return { code_point: filed, char: keyText(filed) }
    if (resolved.char === written && resolved.own?.char) return resolved.own
    return written ? { code_point: null, char: written } : null
  })
  const graphemeText = $derived(graphemeHead?.char ? graphemeLabel(graphemeHead.char) : '')
  const graphemeShown = $derived(graphemeHead?.char ? labelParts(graphemeHead.char) : { text: '', simplified: '' })

  const claim = $derived(item?.grapheme_claim ?? null)
  const disputed = $derived(claim?.status === 'disputed')
  const triggerTitle = $derived([
    other ? t('grapheme.readAs', { char: written, grapheme: graphemeText }) : graphemeText ? `${t('chips.grapheme')}: ${graphemeText}` : t('chips.grapheme'),
    disputed ? t('grapheme.disputed') : null,
    t('grapheme.change'),
  ].filter(Boolean).join('\n'))

  let open = $state(false), button = $state(null)
  const shownId = $derived(item?.id ?? null)
  $effect(() => { void shownId; open = false })
  function shut(refocus = true) { open = false; if (refocus) tick().then(() => button?.focus({ preventScroll: true })) }
</script>

<div class="grapheme-field">
  <span class="grapheme-field-label" aria-hidden="true">{t('chips.grapheme')}</span>
  <div class="grapheme-control">
    <button type="button" class="grapheme-trigger" class:claimed={other} class:disputed bind:this={button}
      aria-haspopup="dialog" aria-expanded={open} aria-label={triggerTitle} title={triggerTitle}
      {disabled} onclick={() => open = !open}>
      <span class="grapheme-value"><ScriptText text={graphemeShown.text} simplified={graphemeShown.simplified} titled={false} /></span>
      <span class="grapheme-chevron" aria-hidden="true"><svg viewBox="0 0 12 12"><path d="M3 4.5l3 3 3-3" /></svg></span>
    </button>
    {#if open}<CropGrapheme {item} {disabled} {working} {saved} {suggestions} close={shut} />{/if}
  </div>
</div>

<style>
  .grapheme-field{display:flex;align-items:center;gap:12px;margin:10px 0 8px;font-size:12px}
  .grapheme-field-label{flex:none;color:var(--muted)}
  .grapheme-control{position:relative;display:inline-flex;align-items:center}
  .grapheme-trigger{display:inline-flex;align-items:center;gap:6px;min-height:32px;padding:3px 8px 3px 10px;
    border:1px solid var(--line);border-radius:7px;background:var(--surface);color:var(--ink);
    font:inherit;line-height:1.1;cursor:pointer;
    transition:border-color 150ms ease-out,background 150ms ease-out,scale 150ms ease-out}
  .grapheme-trigger:not(:disabled):hover,.grapheme-trigger[aria-expanded="true"]{border-color:var(--accent);background:var(--accent-light)}
  .grapheme-trigger:not(:disabled):active{scale:.98}
  .grapheme-trigger:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
  .grapheme-trigger:disabled{opacity:.65;cursor:default}
  .grapheme-trigger.claimed{border-color:var(--accent);background:var(--accent-light)}
  .grapheme-trigger.claimed .grapheme-chevron{color:var(--accent)}
  .grapheme-trigger.disputed{border-style:dashed;border-color:var(--wrong);background:var(--wrong-light)}
  .grapheme-trigger.disputed .grapheme-chevron{color:var(--wrong)}
  .grapheme-value{display:inline-flex;align-items:center;font-family:var(--char-font);font-size:19px;line-height:1.15;white-space:nowrap}
  .grapheme-chevron{display:inline-flex;align-items:center;justify-content:center;width:14px;height:14px;color:var(--muted)}
  .grapheme-chevron svg{width:12px;height:12px;fill:none;stroke:currentColor;stroke-width:1.7;stroke-linecap:round;stroke-linejoin:round}
  .grapheme-trigger:disabled .grapheme-chevron svg{opacity:.4}
</style>
