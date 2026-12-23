<script>
  import { onDestroy } from 'svelte'
  import { t, formatNumber } from '../lib/i18n.svelte.js'
  import { FINE_STYLES, STYLE_GROUPS, STYLES_IN, parseStyleParam, toggleStyleGroup, toggleStyleParam } from '../lib/style.js'
  // `counts` holds the crops of each fine style, or of each style group where a listing counts by group,
  // `reviewed` how many are reviewed, and `flagged` how many need fixing.
  let { counts = null, reviewed = null, flagged = null, value = '', onchange = () => {}, inline = false, grouped: forceGrouped = null } = $props()
  const uid = $props.id()
  const allId = `${uid}-all`
  const selected = $derived(new Set(parseStyleParam(value)))
  // Counts by group name `formal`, which no fine style is called; then each chip is a group.
  const grouped = $derived(forceGrouped ?? (Boolean(counts) && 'formal' in counts))
  const keys = $derived(grouped ? STYLE_GROUPS : FINE_STYLES)
  const on = style => grouped ? STYLES_IN[style].some(s => selected.has(s)) : selected.has(style)
  const label = style => grouped && style !== 'unassessed' ? t(`styleFilter.${style}`) : t(`style.kind.${style}`)
  const describe = style => t(grouped && style === 'cursive' ? 'styleFilter.desc.runningCursive' : `styleFilter.desc.${style}`)
  const visible = $derived(
    counts
      ? keys.filter(style => (counts[style] ?? 0) > 0 || on(style))
      : keys
  )
  const total = $derived(counts ? keys.reduce((sum, style) => sum + (counts[style] ?? 0), 0) : null)
  const totalReviewed = $derived(
    counts && reviewed ? keys.reduce((sum, style) => sum + (reviewed[style] ?? 0), 0) : null
  )
  const totalFlagged = $derived(
    counts && flagged ? keys.reduce((sum, style) => sum + (flagged[style] ?? 0), 0) : 0
  )
  const totalChecked = $derived(totalReviewed != null ? Math.max(0, totalReviewed - totalFlagged) : null)

  // Progressive fallback for browsers without native `interestfor` (Firefox/Safari): show/hide the
  // `popover="hint"` tooltip on hover/focus while keeping it hoverable (WCAG 1.4.13) and Escape-dismissible.
  const hasNativeInterest = () => typeof HTMLButtonElement !== 'undefined' && 'interestForElement' in HTMLButtonElement.prototype
  let openTip = null
  let hideTimer = null
  function cancelHide() {
    if (hideTimer != null) { clearTimeout(hideTimer); hideTimer = null }
  }
  function closeTip(el = openTip) {
    cancelHide()
    if (!el) return
    try { if (el.matches(':popover-open')) el.hidePopover() } catch {}
    if (openTip === el) openTip = null
  }
  function showTip(id) {
    if (hasNativeInterest()) return
    cancelHide()
    const el = document.getElementById(id)
    if (!el || typeof el.showPopover !== 'function') return
    if (openTip && openTip !== el) closeTip(openTip)
    try { if (!el.matches(':popover-open')) el.showPopover() } catch {}
    openTip = el
  }
  function scheduleHide(id) {
    if (hasNativeInterest()) return
    cancelHide()
    hideTimer = setTimeout(() => {
      const el = document.getElementById(id)
      if (el) closeTip(el)
    }, 120)
  }
  onDestroy(() => closeTip())
</script>

{#snippet tipContent(id, title, desc, count, chk, fix, rev)}
  <div {id} popover="hint" role="tooltip" class="style-tip" style:position-anchor="--{id}"
       onpointerenter={cancelHide} onpointerleave={() => scheduleHide(id)}>
    <p class="tip-title">{title}</p>
    <p class="tip-desc">{desc}</p>
    {#if count != null}
      <dl class="tip-counts">
        {#if chk != null}
          <div><dt><i class="dot checked" aria-hidden="true"></i>{t('progress.scripts.checked')}</dt><dd class="checked" class:zero={chk === 0}>{formatNumber(chk)}</dd></div>
          {#if fix > 0}
            <div><dt><i class="dot fixing" aria-hidden="true"></i>{t('progress.scripts.needFixing')}</dt><dd class="fixing">{formatNumber(fix)}</dd></div>
          {/if}
          <div><dt><i class="dot pending" aria-hidden="true"></i>{t('progress.scripts.pending')}</dt><dd>{formatNumber(Math.max(0, count - (rev ?? 0)))}</dd></div>
        {/if}
        <div class="tip-total"><dt>{t('progress.scripts.total')}</dt><dd>{formatNumber(count)}</dd></div>
      </dl>
    {/if}
  </div>
{/snippet}

<nav class="style-filter" class:inline aria-label={t('styleFilter.label')}>
  <button class:active={!selected.size} aria-pressed={!selected.size}
          interestfor={allId} aria-describedby={allId} style:anchor-name="--{allId}"
          onpointerenter={() => showTip(allId)} onpointerleave={() => scheduleHide(allId)}
          onfocusin={() => showTip(allId)} onfocusout={() => scheduleHide(allId)}
          onclick={() => { closeTip(); onchange('') }}>
    <span>{t('styleFilter.all')}</span>{#if total != null}<small>{#if totalChecked != null}<span class="checked" class:zero={totalChecked === 0}>{formatNumber(totalChecked)}</span>{#if totalFlagged > 0}+<span class="fixing">{formatNumber(totalFlagged)}</span>{/if}/{/if}{formatNumber(total)}</small>{/if}
  </button>
  {@render tipContent(allId, t('styleFilter.all'), t('styleFilter.desc.all'), total, totalChecked, totalFlagged, totalReviewed)}
  {#each visible as style (style)}
    {@const tipId = `${uid}-${style}`}
    {@const count = counts ? (counts[style] ?? 0) : null}
    {@const rev = counts && reviewed ? (reviewed[style] ?? 0) : null}
    {@const fix = counts && flagged ? (flagged[style] ?? 0) : 0}
    {@const chk = rev != null ? Math.max(0, rev - fix) : null}
    <button class:active={on(style)} aria-pressed={on(style)} data-style={style}
            interestfor={tipId} aria-describedby={tipId} style:anchor-name="--{tipId}"
            onpointerenter={() => showTip(tipId)} onpointerleave={() => scheduleHide(tipId)}
            onfocusin={() => showTip(tipId)} onfocusout={() => scheduleHide(tipId)}
            onclick={() => { closeTip(); onchange(grouped ? toggleStyleGroup(value, style, visible) : toggleStyleParam(value, style, visible)) }}>
      <span>{label(style)}</span>{#if count != null}<small>{#if chk != null}<span class="checked" class:zero={chk === 0}>{formatNumber(chk)}</span>{#if fix > 0}+<span class="fixing">{formatNumber(fix)}</span>{/if}/{/if}{formatNumber(count)}</small>{/if}
    </button>
    {@render tipContent(tipId, label(style), describe(style), count, chk, fix, rev)}
  {/each}
</nav>

<style>
  .style-filter{display:flex;flex-wrap:wrap;gap:8px;padding:12px 0 2px}
  .style-filter.inline{padding:0}
  button{display:flex;align-items:center;gap:8px;border:1px solid var(--line);background:transparent;border-radius:8px;padding:7px 12px;font-size:12px;white-space:nowrap;flex-shrink:0;--interest-delay-start:.15s;interest-delay-start:var(--interest-delay-start);--interest-delay-end:.1s;interest-delay-end:var(--interest-delay-end)}
  .style-filter:has([interestfor]:is(:interest-source, .interest-source)) [interestfor]{--interest-delay-start:0s}
  small{font-size:11px;color:var(--muted);font-variant-numeric:tabular-nums}
  .checked{color:var(--good);font-weight:500}
  .checked.zero{color:var(--muted);font-weight:400}
  .fixing{color:var(--wrong);font-weight:500}
  .active{border-color:var(--accent);background:var(--accent-light);color:var(--accent)}

  .style-tip{width:max-content;max-width:min(260px, calc(100vw - 24px));padding:10px 12px;border:1px solid var(--line);border-radius:9px;background:var(--surface);color:var(--ink);box-shadow:0 10px 26px var(--shadow-menu);font-size:12px;line-height:1.45}
  @supports (position-area: block-end){
    .style-tip{inset:auto;margin:6px 0 0;position-area:block-end span-inline-end;position-try-fallbacks:flip-block, flip-inline, flip-block flip-inline}
  }
  .tip-title{margin:0;font-weight:600;font-size:12px;color:var(--ink)}
  .tip-desc{margin:3px 0 0;font-size:11px;color:var(--ink-soft)}
  .tip-counts{margin:8px 0 0;padding-top:7px;border-top:1px solid var(--line);display:flex;flex-direction:column;gap:4px;font-size:11px}
  .tip-counts > div{display:flex;align-items:center;justify-content:space-between;gap:14px}
  .tip-counts dt{display:flex;align-items:center;gap:6px;color:var(--muted);margin:0}
  .tip-counts dd{margin:0;font-variant-numeric:tabular-nums;color:var(--ink-soft)}
  .tip-counts dd.checked{color:var(--good)}
  .tip-counts dd.checked.zero{color:var(--muted)}
  .tip-counts dd.fixing{color:var(--wrong)}
  .tip-counts .tip-total{margin-top:2px;padding-top:4px;border-top:1px solid var(--line)}
  .tip-counts .tip-total dt,.tip-counts .tip-total dd{color:var(--ink);font-weight:500}
  .dot{width:7px;height:7px;border-radius:50%;flex:none;display:inline-block}
  .dot.checked{background:var(--good)}
  .dot.fixing{background:var(--wrong)}
  .dot.pending{background:var(--line-strong)}
</style>
