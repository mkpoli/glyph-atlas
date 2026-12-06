<script>
  // A form written as an ideographic description sequence for a selection, as a crop's form picker
  // writes one: a button that opens the composer, which hands the whole sequence to `onuse` and closes.
  // `char` is the character the composer starts from when nothing was typed.
  // `items` are the currently selected crops, kept visible in a pinned strip while composing.
  import Glyph from './Glyph.svelte'
  import { t } from '../lib/i18n.svelte.js'
  let { char = '', items = [], disabled = false, title, onuse } = $props()
  let open = $state(false)
  const MAX_THUMBS = 24
  const shown = $derived(items.slice(0, MAX_THUMBS))
  const extra = $derived(Math.max(0, items.length - MAX_THUMBS))
</script>

<div class="ids-pick">
  <button type="button" class="ids-open" {disabled} {title} aria-expanded={open} onclick={() => open = !open}>{t('form.ids.compose')}</button>
  {#if open && !disabled}
    <div class="ids-panel">
      {#if shown.length}
        <div class="ids-selected-strip" aria-label={t('quiz.focus.selectedCrops')}>
          {#each shown as item (item.id)}
            <span class="ids-selected-thumb"><Glyph {item} eager /></span>
          {/each}
          {#if extra > 0}<span class="ids-selected-more">+{extra}</span>{/if}
        </div>
      {/if}
      <div class="ids-composer-scroll">
        {#await import('./IdsComposer.svelte') then { default: IdsComposer }}<IdsComposer {disabled} {char} start={char} onuse={sequence => { open = false; onuse(sequence) }} />{/await}
      </div>
    </div>
  {/if}
</div>

<style>
  .ids-pick{display:contents}
  .ids-open{white-space:nowrap;font-size:13px;padding:6px 10px}
  .ids-open[aria-expanded="true"]{color:var(--accent);border-color:var(--accent)}
  .ids-panel{flex-basis:100%;order:10;display:flex;flex-direction:column;gap:10px;max-height:min(65vh,560px);overflow:hidden;padding:12px;border:1px solid var(--line);border-radius:10px;background:var(--surface)}
  .ids-selected-strip{flex:none;display:flex;align-items:center;gap:6px;overflow-x:auto;overscroll-behavior-x:contain;padding-bottom:8px;border-bottom:1px solid var(--line)}
  .ids-selected-thumb{flex:none;width:54px;height:54px;padding:4px;border:1px solid var(--line);border-radius:6px;background:var(--surface-sunken);display:flex;align-items:center;justify-content:center}
  .ids-selected-thumb :global(.crop-paint),
  .ids-selected-thumb :global(img){max-width:100%;max-height:100%}
  .ids-selected-more{flex:none;padding:0 8px;font-size:11px;color:var(--muted);font-variant-numeric:tabular-nums}
  .ids-composer-scroll{flex:1;min-height:0;overflow:auto}
</style>
