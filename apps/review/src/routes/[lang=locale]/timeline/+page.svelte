<script>
  import { onMount } from 'svelte'
  import Seo from '$components/Seo.svelte'
  import { t, localize, formatNumber } from '$lib/i18n.svelte.js'
  import { MILESTONES, TIMELINE_CATEGORIES } from '$lib/siteTimeline.js'

  let stats = $state(null)
  let community = $state(null)
  let category = $state('all')

  const filtered = $derived(category === 'all' ? MILESTONES : MILESTONES.filter(m => m.category === category))

  const chatTotal = $derived.by(() => {
    if (!community) return 0
    const platforms = community.platforms ?? community.counts ?? community
    if (typeof platforms === 'object' && platforms !== null) {
      let sum = 0
      for (const v of Object.values(platforms)) {
        if (typeof v === 'number' && Number.isFinite(v)) sum += v
        else if (v && typeof v === 'object' && typeof v.members === 'number') sum += v.members
      }
      return sum
    }
    return 0
  })

  // Build SVG polyline & area paths for cumulative signed-in contributor growth.
  const chart = $derived.by(() => {
    const pts = stats?.user_growth ?? []
    if (pts.length < 2) return null
    const w = 840, h = 140, padX = 4, padY = 12
    const maxY = Math.max(1, pts[pts.length - 1].cum_named)
    const coords = pts.map((p, i) => {
      const x = padX + (i / (pts.length - 1)) * (w - padX * 2)
      const y = h - padY - (p.cum_named / maxY) * (h - padY * 2)
      return { x, y, day: p.day, value: p.cum_named }
    })
    const line = coords.map(c => `${c.x.toFixed(1)},${c.y.toFixed(1)}`).join(' ')
    const area = `${coords[0].x.toFixed(1)},${h - padY} ${line} ${coords[coords.length - 1].x.toFixed(1)},${h - padY}`
    return { w, h, line, area, first: pts[0], last: pts[pts.length - 1], maxY }
  })

  onMount(() => {
    const controller = new AbortController()
    const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(10000)])
    fetch('/api/timeline', { signal, headers: { accept: 'application/json' } })
      .then(r => r.ok ? r.json() : null)
      .then(data => { if (data?.totals) stats = data })
      .catch(() => {})
    fetch('/api/community', { signal, headers: { accept: 'application/json' } })
      .then(r => r.ok ? r.json() : null)
      .then(data => { if (data) community = data })
      .catch(() => {})
    return () => controller.abort()
  })
</script>

<Seo title={t('timeline.title')} />

<article class="timeline-page">
  <header class="timeline-head">
    <div>
      <p class="eyebrow">{t('timeline.eyebrow')}</p>
      <h1>{t('timeline.title')}</h1>
    </div>
    <span class="since-pill">{t('timeline.since', { date: '2026-09-11' })}</span>
  </header>

  {#if stats}
    <section class="snapshot" aria-label={t('timeline.snapshot')}>
      <dl class="snapshot-grid">
        <div>
          <dt>{t('timeline.metric.crops')}</dt>
          <dd><strong>{formatNumber(stats.totals.crops)}</strong></dd>
          <dd class="sub">{t('timeline.metric.pagesBooks', { pages: stats.totals.pages, books: stats.totals.books })}</dd>
        </div>
        <div>
          <dt>{t('timeline.metric.graphemes')}</dt>
          <dd><strong>{formatNumber(stats.totals.graphemes)}</strong></dd>
          <dd class="sub">{t('timeline.metric.dictionaries', { count: stats.totals.dictionaries })}</dd>
        </div>
        <div>
          <dt>{t('timeline.metric.contributors')}</dt>
          <dd><strong>{formatNumber(stats.totals.users_named)}</strong></dd>
          <dd class="sub">{t('timeline.metric.decisions', { count: stats.totals.decisions })}</dd>
        </div>
        {#if chatTotal > 0}
          <div>
            <dt>{t('timeline.metric.community')}</dt>
            <dd><strong>{formatNumber(chatTotal)}</strong></dd>
            <dd class="sub"><a href={localize('/contact')}>{t('timeline.metric.platforms')}{'\u00A0'}↗</a></dd>
          </div>
        {/if}
      </dl>
    </section>
  {/if}

  {#if chart}
    <section class="growth-card" aria-label={t('timeline.growth.title')}>
      <header class="growth-head">
        <h2>{t('timeline.growth.title')}</h2>
        <span class="growth-range">{chart.first.day} — {chart.last.day} · <strong>{formatNumber(chart.last.cum_named)}</strong></span>
      </header>
      <svg
        class="growth-svg"
        viewBox={`0 0 ${chart.w} ${chart.h}`}
        preserveAspectRatio="none"
        role="img"
        aria-label={t('timeline.growth.aria', { start: chart.first.day, end: chart.last.day, count: chart.last.cum_named })}
      >
        <polygon class="growth-area" points={chart.area} />
        <polyline class="growth-line" vector-effect="non-scaling-stroke" points={chart.line} />
      </svg>
    </section>
  {/if}

  <section class="chronicle" aria-label={t('timeline.chronicle.title')}>
    <header class="chronicle-head">
      <h2>{t('timeline.chronicle.title')}</h2>
      <div class="filter-pills" role="tablist" aria-label={t('timeline.chronicle.filter')}>
        {#each TIMELINE_CATEGORIES as cat (cat)}
          <button
            type="button"
            role="tab"
            class="filter-pill"
            aria-selected={category === cat}
            onclick={() => category = cat}
          >{t(`timeline.category.${cat}`)}</button>
        {/each}
      </div>
    </header>

    <ol class="rail">
      {#each filtered as item (item.id)}
        <li class="event" data-category={item.category}>
          <div class="event-date">
            <time datetime={item.date}>{item.date}</time>
            <span class="cat-tag" data-category={item.category}>{t(`timeline.category.${item.category}`)}</span>
          </div>
          <div class="event-body">
            <h3>{t(`timeline.event.${item.id}.title`)}</h3>
            <p>{t(`timeline.event.${item.id}.body`)}</p>
            <div class="event-links">
              {#if item.route}
                <a class="quiet-link" href={localize(item.route)}>{t('timeline.openPage')} →</a>
              {/if}
              {#if item.href && item.ref}
                <a class="quiet-link ref-link" href={item.href} rel="noopener" target="_blank">{item.ref} ↗</a>
              {/if}
            </div>
          </div>
        </li>
      {/each}
    </ol>
  </section>
</article>

<style>
  .timeline-page { max-width: 920px; margin: 0 auto; padding: 24px 24px 64px; font-size: 13px; line-height: 1.55; }
  .timeline-head { display: flex; align-items: flex-end; justify-content: space-between; gap: 12px 24px; flex-wrap: wrap; margin-bottom: 20px; }
  .eyebrow { margin: 0 0 4px; font-size: 11px; text-transform: uppercase; letter-spacing: .08em; color: var(--muted); }
  .timeline-head h1 { margin: 0; font-size: 28px; font-weight: 500; letter-spacing: -.6px; }
  .since-pill { font-size: 11px; color: var(--muted); padding: 3px 10px; border: 1px solid var(--line); border-radius: 999px; font-variant-numeric: tabular-nums; }

  .snapshot { padding: 16px 18px; border: 1px solid var(--line); border-radius: 12px; background: var(--surface); margin-bottom: 18px; }
  .snapshot-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 14px 20px; margin: 0; }
  .snapshot-grid dt { font-size: 11px; color: var(--muted); margin-bottom: 2px; }
  .snapshot-grid dd { margin: 0; font-variant-numeric: tabular-nums; }
  .snapshot-grid strong { font-size: 22px; font-weight: 500; letter-spacing: -.4px; }
  .snapshot-grid .sub { font-size: 11px; color: var(--muted); margin-top: 2px; }
  .snapshot-grid .sub a { color: var(--accent); text-decoration: none; }
  .snapshot-grid .sub a:hover { text-decoration: underline; }

  .growth-card { padding: 16px 18px; border: 1px solid var(--line); border-radius: 12px; background: var(--surface); margin-bottom: 28px; }
  .growth-head { display: flex; align-items: baseline; justify-content: space-between; gap: 12px; flex-wrap: wrap; margin-bottom: 10px; }
  .growth-head h2 { margin: 0; font-size: 15px; font-weight: 600; }
  .growth-range { font-size: 12px; color: var(--muted); font-variant-numeric: tabular-nums; }
  .growth-svg { width: 100%; height: 130px; display: block; }
  .growth-area { fill: color-mix(in srgb, var(--accent) 14%, transparent); }
  .growth-line { fill: none; stroke: var(--accent); stroke-width: 2.2; stroke-linecap: round; stroke-linejoin: round; }

  .chronicle-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap; margin-bottom: 18px; padding-bottom: 10px; border-bottom: 1px solid var(--line); }
  .chronicle-head h2 { margin: 0; font-size: 16px; font-weight: 600; }
  .filter-pills { display: flex; flex-wrap: wrap; gap: 6px; }
  .filter-pill { padding: 4px 11px; border-radius: 999px; border: 1px solid var(--line); background: var(--bg); color: var(--muted); font-size: 12px; cursor: pointer; }
  .filter-pill[aria-selected="true"] { background: var(--accent); border-color: var(--accent); color: #fff; font-weight: 600; }

  .rail { list-style: none; margin: 0; padding: 0 0 0 18px; border-left: 2px solid var(--line); display: flex; flex-direction: column; gap: 18px; }
  .event { position: relative; padding: 12px 16px; border: 1px solid var(--line); border-radius: 10px; background: var(--surface); }
  .event::before { content: ''; position: absolute; left: -25px; top: 17px; width: 10px; height: 10px; border-radius: 50%; background: var(--accent); border: 2px solid var(--bg); }
  .event-date { display: flex; align-items: center; gap: 8px; margin-bottom: 4px; font-size: 11px; color: var(--muted); font-variant-numeric: tabular-nums; }
  .cat-tag { padding: 1px 7px; border-radius: 999px; border: 1px solid var(--line); background: var(--bg); font-size: 10px; }
  .event-body h3 { margin: 0 0 4px; font-size: 14px; font-weight: 600; }
  .event-body p { margin: 0; color: var(--muted); font-size: 13px; }
  .event-links { display: flex; gap: 14px; margin-top: 8px; font-size: 11px; }
  .ref-link { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; }
</style>
