<script>
  import { t, formatNumber } from '../lib/i18n.svelte.js'
  import { unknownLayerLabel } from '../lib/unknownStates.js'
  let { g = '', st = '', fm = '', counts = null, onchange = () => {} } = $props()
  const layers = [
    { key: 'g', unknownKey: 'grapheme', label: () => t('layerFilter.grapheme') },
    { key: 'st', unknownKey: 'structure', label: () => t('layerFilter.structure') },
    { key: 'fm', unknownKey: 'form', label: () => t('layerFilter.form') },
  ]
  const current = key => (key === 'g' ? g : key === 'st' ? st : fm)
  const toggle = (key, state) => {
    const next = current(key) === state ? '' : state
    onchange({ g, st, fm, [key]: next })
  }
</script>

<nav class="layer-filter" aria-label={t('layerFilter.label')}>
  {#each layers as layer (layer.key)}
    {@const active = current(layer.key)}
    {@const unknownCount = counts?.[layer.unknownKey]}
    <div class="layer-group" class:has-active={Boolean(active)} role="group" aria-label={layer.label()}>
      <span class="layer-name">{layer.label()}</span>
      <button type="button" class:active={active === 'has'} aria-pressed={active === 'has'} onclick={() => toggle(layer.key, 'has')}>{t('layerFilter.has')}</button>
      <button type="button" class:active={active === 'none'} aria-pressed={active === 'none'} onclick={() => toggle(layer.key, 'none')}>{t('layerFilter.none')}</button>
      <button type="button" class="unknown-btn" class:active={active === 'unknown'} aria-pressed={active === 'unknown'}
              title={t(unknownLayerLabel(layer.unknownKey))} aria-label={t(unknownLayerLabel(layer.unknownKey))}
              onclick={() => toggle(layer.key, 'unknown')}>
        <span aria-hidden="true">？</span>{#if unknownCount != null}<small>{formatNumber(unknownCount)}</small>{/if}
      </button>
    </div>
  {/each}
</nav>

<style>
  .layer-filter{display:flex;flex-wrap:wrap;gap:8px;align-items:center}
  .layer-group{display:inline-flex;align-items:stretch;border:1px solid var(--line);border-radius:8px;overflow:hidden;background:transparent;flex-shrink:0}
  .layer-group.has-active{border-color:var(--accent)}
  .layer-name{display:inline-flex;align-items:center;padding:0 9px;font-size:11px;color:var(--muted);background:var(--surface-subtle, transparent);border-right:1px solid var(--line);white-space:nowrap;user-select:none}
  button{display:inline-flex;align-items:center;gap:4px;border:0;border-right:1px solid var(--line);background:transparent;padding:6px 9px;font-size:12px;color:var(--ink);white-space:nowrap;cursor:pointer}
  button:last-child{border-right:0}
  button:hover{background:var(--accent-light)}
  button.active{background:var(--accent-light);color:var(--accent);font-weight:500}
  small{font-size:11px;color:var(--muted);font-variant-numeric:tabular-nums}
  button.active small{color:var(--accent)}
</style>
