<script>
  import { t, formatNumber } from '../lib/i18n.svelte.js'
  import { FINE_STYLES, parseStyleParam, toggleStyleParam } from '../lib/style.js'
  // `counts` holds the crops of each fine style, and `reviewed` how many of them are reviewed.
  let { counts = null, reviewed = null, value = '', onchange = () => {} } = $props()
  const selected = $derived(new Set(parseStyleParam(value)))
  const visible = $derived(
    counts
      ? FINE_STYLES.filter(style => (counts[style] ?? 0) > 0 || selected.has(style))
      : FINE_STYLES
  )
  const total = $derived(counts ? FINE_STYLES.reduce((sum, style) => sum + (counts[style] ?? 0), 0) : null)
  const totalReviewed = $derived(
    counts && reviewed ? FINE_STYLES.reduce((sum, style) => sum + (reviewed[style] ?? 0), 0) : null
  )
  const progressTitle = (rev, count) =>
    rev == null ? undefined : t('explore.works.progress', { reviewed: formatNumber(rev), left: formatNumber(Math.max(0, count - rev)) })
</script>

<nav class="style-filter" aria-label={t('styleFilter.label')}>
  <button class:active={!selected.size} aria-pressed={!selected.size} title={total != null ? progressTitle(totalReviewed, total) : undefined} onclick={() => onchange('')}>
    <span>{t('styleFilter.all')}</span>{#if total != null}<small>{#if totalReviewed != null}<span class="reviewed" class:zero={totalReviewed === 0}>{formatNumber(totalReviewed)}</span>/{/if}{formatNumber(total)}</small>{/if}
  </button>
  {#each visible as style (style)}
    {@const count = counts ? (counts[style] ?? 0) : null}
    {@const rev = counts && reviewed ? (reviewed[style] ?? 0) : null}
    <button class:active={selected.has(style)} aria-pressed={selected.has(style)} data-style={style} title={count != null ? progressTitle(rev, count) : undefined}
            onclick={() => onchange(toggleStyleParam(value, style, visible))}>
      <span>{t(`style.kind.${style}`)}</span>{#if count != null}<small>{#if rev != null}<span class="reviewed" class:zero={rev === 0}>{formatNumber(rev)}</span>/{/if}{formatNumber(count)}</small>{/if}
    </button>
  {/each}
</nav>

<style>
  .style-filter{display:flex;flex-wrap:wrap;gap:8px;padding:12px 0 2px}
  button{display:flex;align-items:center;gap:8px;border:1px solid var(--line);background:transparent;border-radius:8px;padding:7px 12px;font-size:12px;white-space:nowrap;flex-shrink:0}
  small{font-size:11px;color:var(--muted);font-variant-numeric:tabular-nums}
  .reviewed{color:var(--good);font-weight:500}
  .reviewed.zero{color:var(--muted);font-weight:400}
  .active{border-color:var(--accent);background:var(--accent-light);color:var(--accent)}
</style>
