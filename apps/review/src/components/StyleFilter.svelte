<script>
  import { t, formatNumber } from '../lib/i18n.svelte.js'
  import { FINE_STYLES, parseStyleParam, toggleStyleParam } from '../lib/style.js'
  // `counts` holds the crops of each fine style, `reviewed` how many are reviewed, and `flagged` how many need fixing.
  let { counts = null, reviewed = null, flagged = null, value = '', onchange = () => {} } = $props()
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
  const totalFlagged = $derived(
    counts && flagged ? FINE_STYLES.reduce((sum, style) => sum + (flagged[style] ?? 0), 0) : 0
  )
  const totalChecked = $derived(totalReviewed != null ? Math.max(0, totalReviewed - totalFlagged) : null)
  const progressTitle = (label, rev, fix, count) => {
    if (rev == null) return undefined
    if (fix > 0) {
      return t('explore.filter.summary', {
        label,
        crops: t('explore.meta.crops', { count }),
        reviewed: t('explore.bottom.checked', { count: Math.max(0, rev - fix) }),
        fixing: t('explore.bottom.flagged', { count: fix }),
      })
    }
    return t('explore.works.progress', { reviewed: formatNumber(rev), left: formatNumber(Math.max(0, count - rev)) })
  }
</script>

<nav class="style-filter" aria-label={t('styleFilter.label')}>
  <button class:active={!selected.size} aria-pressed={!selected.size} title={total != null ? progressTitle(t('styleFilter.all'), totalReviewed, totalFlagged, total) : undefined} onclick={() => onchange('')}>
    <span>{t('styleFilter.all')}</span>{#if total != null}<small>{#if totalChecked != null}<span class="checked" class:zero={totalChecked === 0}>{formatNumber(totalChecked)}</span>{#if totalFlagged > 0}+<span class="fixing">{formatNumber(totalFlagged)}</span>{/if}/{/if}{formatNumber(total)}</small>{/if}
  </button>
  {#each visible as style (style)}
    {@const count = counts ? (counts[style] ?? 0) : null}
    {@const rev = counts && reviewed ? (reviewed[style] ?? 0) : null}
    {@const fix = counts && flagged ? (flagged[style] ?? 0) : 0}
    {@const chk = rev != null ? Math.max(0, rev - fix) : null}
    <button class:active={selected.has(style)} aria-pressed={selected.has(style)} data-style={style} title={count != null ? progressTitle(t(`style.kind.${style}`), rev, fix, count) : undefined}
            onclick={() => onchange(toggleStyleParam(value, style, visible))}>
      <span>{t(`style.kind.${style}`)}</span>{#if count != null}<small>{#if chk != null}<span class="checked" class:zero={chk === 0}>{formatNumber(chk)}</span>{#if fix > 0}+<span class="fixing">{formatNumber(fix)}</span>{/if}/{/if}{formatNumber(count)}</small>{/if}
    </button>
  {/each}
</nav>

<style>
  .style-filter{display:flex;flex-wrap:wrap;gap:8px;padding:12px 0 2px}
  button{display:flex;align-items:center;gap:8px;border:1px solid var(--line);background:transparent;border-radius:8px;padding:7px 12px;font-size:12px;white-space:nowrap;flex-shrink:0}
  small{font-size:11px;color:var(--muted);font-variant-numeric:tabular-nums}
  .checked{color:var(--good);font-weight:500}
  .checked.zero{color:var(--muted);font-weight:400}
  .fixing{color:var(--wrong);font-weight:500}
  .active{border-color:var(--accent);background:var(--accent-light);color:var(--accent)}
</style>
