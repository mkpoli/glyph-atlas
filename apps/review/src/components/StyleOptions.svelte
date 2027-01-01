<script>
  // One button per style: `pressed` is filled, `dashed` (a style taken from the page or document) has a dashed
  // border, and `held` (a choice not saved yet) is unfilled with an "unsaved" mark. `name` gives a button's accessible name.
  import { t } from '../lib/i18n.svelte.js'
  let { styles = [], pressed = null, dashed = null, held = null, disabled = false, keys = false, name = style => t(`style.kind.${style}`), onpress } = $props()
  const full = style => style === held ? `${name(style)} · ${t('style.unsaved')}` : name(style)
</script>

<div class="style-options">
  {#each styles as style, i (style)}
    <button type="button" class="style-option" class:chosen={style === pressed} class:held={style === held} class:inherited={style === dashed && style !== pressed} {disabled}
      aria-pressed={style === pressed} aria-label={full(style)} aria-keyshortcuts={keys ? `Shift+${i + 1}` : undefined} title={keys ? `${full(style)} (⇧${i + 1})` : full(style)}
      onclick={() => onpress(style)}>{t(`style.kind.${style}`)}{#if style === held}<span class="unsaved">{t('style.unsaved')}</span>{:else if keys && i < 9}<kbd class="style-key" aria-hidden="true">⇧{i + 1}</kbd>{/if}</button>
  {/each}
  {#if held && !styles.includes(held)}<span class="unsaved" role="status">{t('style.unsaved')}</span>{/if}
</div>

<style>
  .style-options{display:flex;flex-wrap:wrap;gap:8px;min-width:0}
  .style-option{display:inline-flex;align-items:center;gap:5px;height:32px;padding:0 10px;border:1px solid var(--line);border-radius:6px;background:var(--surface);color:var(--ink);font:inherit;font-size:12px;white-space:nowrap;cursor:pointer}
  .style-key{font-family:ui-monospace,SFMono-Regular,Consolas,monospace;font-size:9px;color:var(--muted);line-height:1}
  @media(hover:none) and (pointer:coarse){.style-key{display:none}}
  @media(max-width:700px){.style-key{display:none}}
  .style-option:hover:not(:disabled){border-color:var(--accent)}
  .style-option.inherited{border-style:dashed;border-color:var(--line-strong);color:var(--accent)}
  .style-option.chosen{border-color:var(--accent);background:var(--accent-light);color:var(--accent);font-weight:600}
  .style-option.held{background:var(--surface)}
  .unsaved{align-self:center;color:var(--ink);font-size:11px;font-weight:400;white-space:nowrap}
  .style-option:disabled{opacity:.5;cursor:default}
  .style-option:focus-visible{outline:3px solid var(--focus-ring);outline-offset:2px}
  @media(max-width:700px){.style-option{height:36px}}
</style>
