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
      <span class="lf-label">{layer.label()}</span>
      <span class="layer-divider" aria-hidden="true"></span>
      <div class="layer-options">
        <button type="button" class:active={active === 'has'} aria-pressed={active === 'has'} onclick={() => toggle(layer.key, 'has')}>{t('layerFilter.has')}</button>
        <button type="button" class:active={active === 'none'} aria-pressed={active === 'none'} onclick={() => toggle(layer.key, 'none')}>{t('layerFilter.none')}</button>
        <button type="button" class:active={active === 'unknown'} aria-pressed={active === 'unknown'}
                title={t(unknownLayerLabel(layer.unknownKey))}
                onclick={() => toggle(layer.key, 'unknown')}>
          <span>{t('form.structureUnknown.short')}</span>{#if unknownCount != null}<small>{formatNumber(unknownCount)}</small>{/if}
        </button>
      </div>
    </div>
  {/each}
</nav>

<style>
  .layer-filter{display:flex;flex-wrap:wrap;gap:8px;align-items:center}
  .layer-group{display:inline-flex;align-items:center;height:33px;padding:2px;border:1px solid var(--line);border-radius:8px;background:transparent;box-sizing:border-box;flex-shrink:0;transition:border-color .15s}
  .layer-group.has-active{border-color:color-mix(in srgb, var(--accent) 55%, var(--line))}
  .lf-label{display:inline-flex;align-items:center;height:27px;margin:0;padding:0 8px 0 9px;font-size:12px;font-weight:500;color:var(--muted);white-space:nowrap;user-select:none;line-height:1}
  .layer-group.has-active .lf-label{color:var(--ink-soft)}
  .layer-divider{width:1px;height:14px;background:var(--line);flex:none;margin-right:2px}
  .layer-options{display:inline-flex;align-items:center;gap:2px}
  button{display:inline-flex;align-items:center;gap:4px;height:27px;border:0;border-radius:6px;background:transparent;padding:0 8px;font-size:12px;line-height:1;color:var(--ink-soft);white-space:nowrap;cursor:pointer;transition:background-color .12s, color .12s}
  button:hover{background:var(--accent-light);color:var(--ink)}
  button.active{background:var(--accent-light);color:var(--accent);font-weight:500}
  small{font-size:11px;color:var(--muted);font-variant-numeric:tabular-nums}
  button.active small{color:var(--accent)}
</style>
