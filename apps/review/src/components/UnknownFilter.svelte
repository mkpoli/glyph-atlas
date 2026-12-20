<script>
  import { t, formatNumber } from '../lib/i18n.svelte.js'
  import { UNKNOWN_LAYERS, unknownLayerLabel } from '../lib/unknownStates.js'
  let { counts = null, value = '', onchange = () => {} } = $props()
</script>

<nav class="unknown-filter" aria-label={t('form.structureUnknown.short')}>
  {#each UNKNOWN_LAYERS as layer (layer)}
    {@const count = counts?.[layer]}
    <button type="button" class:active={value === layer} aria-pressed={value === layer} onclick={() => onchange(layer)}>
      <span><span class="unknown-mark" aria-hidden="true">？</span>{t(unknownLayerLabel(layer))}</span>{#if count != null}<small>{formatNumber(count)}</small>{/if}
    </button>
  {/each}
</nav>

<style>
  .unknown-filter{display:flex;flex-wrap:wrap;gap:8px}
  button{display:flex;align-items:center;gap:8px;border:1px solid var(--line);background:transparent;border-radius:8px;padding:7px 12px;font-size:12px;white-space:nowrap;flex-shrink:0}
  .unknown-mark{margin-right:4px}
  small{font-size:11px;color:var(--muted);font-variant-numeric:tabular-nums}
  .active{border-color:var(--accent);background:var(--accent-light);color:var(--accent)}
</style>
