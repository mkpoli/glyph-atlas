<script>
  import { t, formatNumber } from '../lib/i18n.svelte.js'
  import { FINE_STYLES, parseStyleParam, toggleStyleParam } from '../lib/style.js'
  // `counts` holds the crops of each fine style, as the gallery's two lists report them together.
  let { counts = null, value = '', onchange = () => {} } = $props()
  const selected = $derived(new Set(parseStyleParam(value)))
  const visible = $derived(
    counts
      ? FINE_STYLES.filter(style => (counts[style] ?? 0) > 0 || selected.has(style))
      : FINE_STYLES
  )
  const total = $derived(counts ? FINE_STYLES.reduce((sum, style) => sum + (counts[style] ?? 0), 0) : null)
</script>

<nav class="style-filter" aria-label={t('styleFilter.label')}>
  <button class:active={!selected.size} aria-pressed={!selected.size} onclick={() => onchange('')}>
    <span>{t('styleFilter.all')}</span>{#if total != null}<small>{formatNumber(total)}</small>{/if}
  </button>
  {#each visible as style (style)}
    <button class:active={selected.has(style)} aria-pressed={selected.has(style)} data-style={style}
            onclick={() => onchange(toggleStyleParam(value, style, visible))}>
      <span>{t(`style.kind.${style}`)}</span>{#if counts}<small>{formatNumber(counts[style] ?? 0)}</small>{/if}
    </button>
  {/each}
</nav>

<style>
  .style-filter{display:flex;flex-wrap:wrap;gap:8px;padding:12px 0 2px}
  button{display:flex;align-items:center;gap:8px;border:1px solid var(--line);background:transparent;border-radius:8px;padding:7px 12px;font-size:12px;white-space:nowrap;flex-shrink:0}
  small{font-size:11px;color:var(--muted);font-variant-numeric:tabular-nums}
  .active{border-color:var(--accent);background:var(--accent-light);color:var(--accent)}
</style>
