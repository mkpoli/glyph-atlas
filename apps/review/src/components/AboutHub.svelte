<script>
  import { onMount, tick, untrack } from 'svelte'
  import LinkMark from '$components/LinkMark.svelte'
  import ChangelogPanel from '$components/ChangelogPanel.svelte'
  import { t, around, locale, base, localize, formatNumber, formatCompactNumber, formatDate, formatYear } from '$lib/i18n.svelte.js'
  import { CHATS } from '$lib/community.js'
  import {
    FOUNDED, MILESTONES, TIMELINE_CATEGORIES,
    axisDays, corpusIndex, corpusRanking, dailySeries, dayNumber, dayOf, layoutFlags, monthGroups, niceScale,
  } from '$lib/siteTimeline.js'

  let { initialSection = 'about' } = $props()
  const REPO = 'https://github.com/mkpoli/glyph-atlas'
  const dataLicence = $derived(around('footer.data', 'license'))
  const codeLicence = $derived(around('footer.code', 'license'))
  let chronicleTab = $state(untrack(() => initialSection === 'changelog' ? 'changelog' : 'milestones'))
  $effect(() => {
    if (initialSection === 'changelog') chronicleTab = 'changelog'
  })

  const SERIES = ['publications', 'reviews', 'accounts']
  const CATEGORIES = TIMELINE_CATEGORIES.filter(cat => cat !== 'all')
  const names = corpusIndex()

  let stats = $state(null)
  let failed = $state(false)
  let community = $state(null)
  let category = $state('all')
  let series = $state('publications')
  let plotWidth = $state(0)
  // The day under the pointer or the arrow keys: an index into `daily`.
  let at = $state(null)
  // The chronicle entry a chart label just led to.
  let lit = $state(null)

  // -- dates ----------------------------------------------------------------------------------------
  // Days are UTC, as the API groups them. `formatDate` reads a moment in the reader's own zone, so it
  // is given the day's noon there; the formats below read the day in UTC.
  const tag = () => base() === 'en' ? 'en-GB' : base()
  const formats = {}
  const dateFormat = (name, options) => formats[`${tag()} ${name}`] ??= new Intl.DateTimeFormat(tag(), { timeZone: 'UTC', ...options })
  const utc = day => new Date(`${day}T00:00:00Z`)
  const longDay = day => formatDate(new Date(`${day}T12:00:00`))
  // A language that writes its dates in Chinese numerals: the month and day are what follows the year.
  const hanziDates = () => formatYear(2026) !== '2026'
  const monthDay = day => longDay(day).slice(longDay(day).indexOf('年') + 1)
  const shortDay = day => hanziDates() ? monthDay(day) : dateFormat('short', { day: 'numeric', month: 'short' }).format(utc(day))
  const monthName = day => hanziDates() ? monthDay(day).replace(/月.*$/, '月') : dateFormat('month', { month: 'long' }).format(utc(day))
  const yearName = day => hanziDates() ? longDay(day).slice(0, longDay(day).indexOf('年') + 1) : dateFormat('year', { year: 'numeric' }).format(utc(day))
  const dayOfMonth = day => hanziDates() ? monthDay(day).replace(/^.*月/, '') : dateFormat('day', { day: 'numeric' }).format(utc(day))
  const weekday = day => dateFormat('weekday', { weekday: 'short' }).format(utc(day))
  const percent = share => (formats[`${tag()} percent`] ??= new Intl.NumberFormat(tag(), { style: 'percent', minimumFractionDigits: 1, maximumFractionDigits: 1 })).format(share)
  const signed = count => `+${formatNumber(count)}`

  const today = $derived(stats?.at?.slice(0, 10) ?? new Date().toISOString().slice(0, 10))
  const dayCount = $derived(Math.max(1, dayNumber(today) - dayNumber(FOUNDED) + 1))

  // -- snapshot -------------------------------------------------------------------------------------
  const chatTotal = $derived.by(() => {
    if (!community || typeof community !== 'object') return 0
    let sum = 0
    for (const value of Object.values(community.platforms ?? community.counts ?? community)) {
      if (typeof value === 'number' && Number.isFinite(value)) sum += value
      else if (value && typeof value === 'object' && typeof value.members === 'number') sum += value.members
    }
    return sum
  })
  const figure = value => stats ? formatNumber(value) : '—'

  // -- growth ---------------------------------------------------------------------------------------
  const daily = $derived.by(() => {
    if (!stats) return []
    const points = series === 'accounts'
      ? (stats.user_growth ?? []).map(point => ({ day: point.day, value: point.cum_named, delta: point.named }))
      : ((series === 'reviews' ? stats.reviews_growth : stats.publications_growth) ?? []).map(point => ({ day: point.day, value: point.cum, delta: point.count }))
    return dailySeries(points, stats.at?.slice(0, 10))
  })
  const summary = $derived.by(() => {
    if (!daily.length) return null
    return {
      first: daily[0],
      last: daily.at(-1),
      week: daily.slice(-7).reduce((sum, point) => sum + point.delta, 0),
      peak: daily.reduce((best, point) => point.delta > best.delta ? point : best, daily[0]),
    }
  })

  let ruler = null
  /** The drawn width of `text` in the page's own face. */
  function textWidth(text, weight, size) {
    if (typeof document === 'undefined') return text.length * size * .62
    ruler ??= document.createElement('canvas').getContext('2d')
    ruler.font = `${weight} ${size}px ${getComputedStyle(document.documentElement).fontFamily}`
    return ruler.measureText(text).width * 1.05
  }

  const chart = $derived.by(() => {
    if (daily.length < 2 || !plotWidth) return null
    const W = plotWidth, compact = W < 560, H = compact ? 300 : 380
    const scale = niceScale(daily.at(-1).value)
    const tickLabels = scale.ticks.map(value => formatCompactNumber(value))
    const endLabel = formatNumber(daily.at(-1).value)
    const endWidth = Math.ceil(textWidth(endLabel, 600, 12)) + 14
    const lanes = compact ? 2 : 3, laneHeight = 19
    const x0 = Math.max(28, Math.ceil(Math.max(...tickLabels.map(label => textWidth(label, 400, 11)))) + 12)
    const x1 = W - endWidth - 12
    const first = daily[0].n, last = daily.at(-1).n
    const x = n => x0 + (n - first) / (last - first) * (x1 - x0)
    const marks = MILESTONES.filter(item => dayNumber(item.date) >= first && dayNumber(item.date) <= last).map(item => {
      const label = t(`timeline.event.${item.id}.mark`)
      return { item, label, n: dayNumber(item.date), x: x(dayNumber(item.date)), width: textWidth(label, item.major ? 600 : 500, 11) }
    })
    const places = layoutFlags(marks.map(mark => ({ id: mark.item.id, x: mark.x, width: mark.width, major: mark.item.major })), { lanes, min: x0, max: W - 2 })
    // Only the rows that hold a label take room above the plot.
    const highest = Math.min(lanes, ...[...places.values()].map(place => place.lane))
    const y0 = 10 + (lanes - highest) * laneHeight + 10, y1 = H - 30
    const y = value => y1 - value / scale.max * (y1 - y0)
    const path = daily.map((point, i) => `${i ? 'L' : 'M'}${x(point.n).toFixed(1)},${y(point.value).toFixed(1)}`).join('')
    const pins = marks.map(mark => {
      const place = places.get(mark.item.id)
      return { ...mark, place, y: y(daily[mark.n - first].value), baseline: place ? 10 + (place.lane - highest) * laneHeight + 13 : 0, textX: place ? (place.side === 'right' ? place.from : place.to) : 0 }
    })
    return {
      W, H, x0, x1, y0, y1, x, y,
      line: path,
      area: `${path}L${x1.toFixed(1)},${y1}L${x0},${y1}Z`,
      yTicks: scale.ticks.map((value, i) => ({ value, y: y(value), label: tickLabels[i] })),
      xTicks: axisDays(first, last, x1 - x0, compact ? 64 : 84).map(n => ({ x: x(n), label: shortDay(dayOf(n)) })),
      dots: daily.length <= (x1 - x0) / 14 ? daily.filter(point => point.delta > 0).map(point => ({ x: x(point.n), y: y(point.value) })) : [],
      pins,
      end: { x: x1, y: y(daily.at(-1).value), label: endLabel, width: endWidth },
    }
  })

  const tip = $derived.by(() => {
    const point = at === null ? null : daily[at]
    if (!chart || !point) return null
    const x = chart.x(point.n), y = chart.y(point.value)
    return {
      point, x, y,
      // A running total only rises, so the space above and to the left of a point is clear of the curve.
      left: x > 260,
      bottom: chart.H - y + 12,
      marks: MILESTONES.filter(item => item.date === point.day),
    }
  })

  // The day the slider reads out: the chosen one, or the latest.
  const spoken = $derived((at === null ? null : daily[at]) ?? daily.at(-1))

  function scrub(event) {
    if (!chart) return
    const left = event.currentTarget.getBoundingClientRect().left
    const ratio = (event.clientX - left - chart.x0) / (chart.x1 - chart.x0)
    at = Math.max(0, Math.min(daily.length - 1, Math.round(ratio * (daily.length - 1))))
  }

  function stepDay(event) {
    const last = daily.length - 1
    const moves = { ArrowLeft: -1, ArrowDown: -1, ArrowRight: 1, ArrowUp: 1, PageDown: -7, PageUp: 7 }
    if (event.key === 'Escape') { at = null; return }
    if (event.key in moves) at = Math.max(0, Math.min(last, (at ?? last) + moves[event.key]))
    else if (event.key === 'Home') at = 0
    else if (event.key === 'End') at = last
    else return
    event.preventDefault()
  }

  function chooseSeries(event, name) {
    series = name
    at = null
    if (event.type === 'keydown') tick().then(() => document.getElementById(`growth-tab-${name}`)?.focus())
  }

  function seriesKey(event) {
    const moves = { ArrowLeft: -1, ArrowRight: 1 }
    if (!(event.key in moves)) return
    event.preventDefault()
    chooseSeries(event, SERIES[(SERIES.indexOf(series) + moves[event.key] + SERIES.length) % SERIES.length])
  }

  // -- corpora --------------------------------------------------------------------------------------
  const ranking = $derived(stats ? corpusRanking(stats.top_corpora ?? [], stats.totals.crops, stats.totals.dictionaries) : null)

  // -- chronicle ------------------------------------------------------------------------------------
  const counts = Object.fromEntries(TIMELINE_CATEGORIES.map(cat => [cat, cat === 'all' ? MILESTONES.length : MILESTONES.filter(item => item.category === cat).length]))
  const groups = $derived(monthGroups(category === 'all' ? MILESTONES : MILESTONES.filter(item => item.category === category)))

  /** From a label on the chart to its entry in the chronicle. */
  async function jump(event, id) {
    event.preventDefault()
    chronicleTab = 'milestones'
    category = 'all'
    await tick()
    const entry = document.getElementById(`m-${id}`)
    if (!entry) return
    lit = id
    entry.scrollIntoView({ block: 'center', behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' })
    setTimeout(() => { if (lit === id) lit = null }, 2200)
  }

  function jumpToSection(id, tab = null) {
    if (tab) chronicleTab = tab
    tick().then(() => {
      document.getElementById(id)?.scrollIntoView({
        block: 'start',
        behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth',
      })
    })
  }

  onMount(() => {
    const controller = new AbortController()
    const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(10000)])
    fetch('/api/timeline', { signal, headers: { accept: 'application/json' } })
      .then(response => response.ok ? response.json() : null)
      .then(data => { if (data?.totals) stats = data; else failed = true })
      .catch(() => { if (!controller.signal.aborted) failed = true })
    fetch('/api/community', { signal, headers: { accept: 'application/json' } })
      .then(response => response.ok ? response.json() : null)
      .then(data => { if (data) community = data })
      .catch(() => {})
    if (initialSection === 'timeline') jumpToSection('timeline')
    else if (initialSection === 'changelog') jumpToSection('chronicle', 'changelog')
    return () => controller.abort()
  })
</script>

{#snippet glyph(name)}
  <svg class="glyph" viewBox="0 0 16 16" aria-hidden="true">
    {#if name === 'commit'}
      <circle cx="8" cy="8" r="2.75" /><path d="M1.5 8h3.75M10.75 8h3.75" />
    {:else if name === 'pull'}
      <circle cx="4" cy="3.75" r="1.75" /><circle cx="4" cy="12.25" r="1.75" /><circle cx="12" cy="12.25" r="1.75" /><path d="M4 5.5v5M12 10.5V7a2 2 0 0 0-2-2H8.5M10 3.5 8.5 5 10 6.5" />
    {:else}
      <path d="M3 8h10M9 4l4 4-4 4" />
    {/if}
  </svg>
{/snippet}

<article class="timeline-page about-hub">
  <header class="masthead" id="overview">
    <div class="masthead-title">
      <p class="overline">{t('timeline.eyebrow')}</p>
      <h1>{t('about.title')}</h1>
      <p class="about-intro">{t('about.intro')}</p>
      <nav class="hub-jump" aria-label={t('about.title')}>
        <button type="button" onclick={() => jumpToSection('overview')}>{t('about.title')}</button>
        <button type="button" onclick={() => jumpToSection('timeline')}>{t('timeline.title')}</button>
        <button type="button" onclick={() => jumpToSection('chronicle', 'milestones')}>{t('timeline.chronicle.title')}</button>
        <button type="button" onclick={() => jumpToSection('chronicle', 'changelog')}>{t('changelog.title')}</button>
      </nav>
    </div>
    <dl class="facts">
      <div><dt class="overline">{t('timeline.fact.founded')}</dt><dd><time datetime={FOUNDED}>{longDay(FOUNDED)}</time></dd></div>
      <div><dt class="overline">{t('timeline.fact.day')}</dt><dd>{formatNumber(dayCount)}</dd></div>
      {#if !failed}
        <div><dt class="overline">{t('timeline.fact.publications')}</dt><dd>{figure(stats?.totals.publications)}</dd></div>
        <div><dt class="overline">{t('timeline.fact.proposals')}</dt><dd><a href={localize('/roadmap')}>{figure(stats?.totals.roadmap_proposals)}</a></dd></div>
      {/if}
    </dl>
  </header>

  <section class="about-overview">
    <div class="about-lead">
      <blockquote class="about-epigraph">
        <div class="epigraph-source" lang="lzh">
          <p>夫文字之盛，自生民以來，倉頡造字，四海異俗，各有其書。或圓或方，或繁或簡，非一人所生，亦非一邦之物也。其形萬變，其用殊異，因時易制，古今遞襲，更替不斷，正俗互引，紛然莫可殫紀，何其宏富焉！</p>
          <p>欲格其實，窮其義，究其源，明其道者，必先遍覽其跡，博攷其體，參稽古今，互證異同，然後庶幾得察其幽微，尋其脈絡矣。今盍盡集天下萬世之所書，旁搜衆證，網羅古今，比勘校讎，以爲廣觀乎？</p>
        </div>
        {#if locale() !== 'lzh'}
          <div class="epigraph-translation">
            <p>{t('about.epigraph.p1')}</p>
            <p>{t('about.epigraph.p2')}</p>
          </div>
        {/if}
      </blockquote>

      <div class="about-side">
        <div class="about-grid">
          <section>
            <h2>{t('about.records.title')}</h2>
            <p>{t('about.records.body')}</p>
          </section>
          <section>
            <h2>{t('about.licensing.title')}</h2>
            <p>{dataLicence[0]}<a href="https://creativecommons.org/licenses/by-sa/4.0/" rel="license noopener" target="_blank"><LinkMark name="cc" />CC BY-SA 4.0</a>{dataLicence[1]} · {t('footer.images')}</p>
            <p>{codeLicence[0]}<a href={`${REPO}/blob/main/LICENSE`} rel="noopener" target="_blank"><LinkMark name="code" />MIT</a>{codeLicence[1]}</p>
          </section>
        </div>

        <ul class="about-links">
          <li><a href={localize('/stemma')}>{t('stemma.title')}</a></li>
          <li><a href={localize('/hierarchy')}>{t('hierarchy.title')}</a></li>
          <li><a href={localize('/datasets')}>{t('datasets.title')}</a></li>
          <li><a href={`${localize('/datasets')}#api`}>{t('datasets.api.title')}</a></li>
          <li><a href={localize('/ranking')}>{t('ranking.title')}</a></li>
          <li><a href={localize('/blog')}>{t('blog.title')}</a></li>
          <li><a href={localize('/roadmap')}>{t('roadmap.title')}</a></li>
          <li><a href={localize('/design')}>{t('nav.design')}</a></li>
          <li><a href={localize('/privacy')}><LinkMark name="privacy" />{t('footer.privacy')}</a></li>
          <li><a href={localize('/contact')}>{t('contact.title')}</a></li>
          <li><a href={REPO} rel="noopener" target="_blank"><LinkMark name="github" />GitHub ↗</a></li>
        </ul>
      </div>
    </div>
  </section>

  {#if !failed}
    <section id="timeline" aria-label={t('timeline.snapshot')}>
      <dl class="ledger" class:pending={!stats}>
        <div>
          <dt>{t('timeline.metric.crops')}</dt>
          <dd class="figure">{figure(stats?.totals.crops)}</dd>
          <dd class="sub">{#if stats}{t('timeline.metric.pagesBooks', { pages: stats.totals.pages, books: stats.totals.books })}{:else}&nbsp;{/if}</dd>
        </div>
        <div>
          <dt>{t('timeline.metric.graphemes')}</dt>
          <dd class="figure">{figure(stats?.totals.graphemes)}</dd>
          <dd class="sub">{#if stats}{t('timeline.metric.dictionaries', { count: stats.totals.dictionaries })}{:else}&nbsp;{/if}</dd>
        </div>
        <div>
          <dt>{t('timeline.metric.decisionsLabel')}</dt>
          <dd class="figure">{figure(stats?.totals.decisions)}</dd>
          <dd class="sub">{#if stats}{t('timeline.metric.people', { contributors: stats.totals.contributors, accounts: stats.totals.users_named })}{:else}&nbsp;{/if}</dd>
        </div>
        <div>
          <dt>{t('timeline.metric.community')}</dt>
          <dd class="figure">{chatTotal > 0 ? formatNumber(chatTotal) : '—'}</dd>
          <dd class="sub"><a href={localize('/contact')}>{CHATS.map(chat => chat.name).join(' · ')}</a></dd>
        </div>
      </dl>
    </section>

    <section class="block growth" aria-labelledby="growth-title">
      <header class="block-head">
        <h2 id="growth-title">{t('timeline.growth.title')}</h2>
        <div class="segmented" role="tablist" aria-labelledby="growth-title">
          {#each SERIES as name (name)}
            <button
              type="button"
              role="tab"
              id="growth-tab-{name}"
              aria-selected={series === name}
              aria-controls="growth-panel"
              tabindex={series === name ? 0 : -1}
              onclick={event => chooseSeries(event, name)}
              onkeydown={seriesKey}
            >{t(`timeline.seriesTab.${name}`)}</button>
          {/each}
        </div>
      </header>

      <div id="growth-panel" role="tabpanel" aria-labelledby="growth-tab-{series}">
        {#if summary}
          <div class="growth-lede">
            <p class="growth-figure"><strong>{formatNumber(summary.last.value)}</strong><span>{t(`timeline.series.${series}`)}</span></p>
            <dl class="growth-facts">
              <div><dt>{t('timeline.growth.last7')}</dt><dd>{signed(summary.week)}</dd></div>
              {#if summary.peak.delta > 0}
                <div><dt>{t('timeline.growth.peak')}</dt><dd>{signed(summary.peak.delta)} <time datetime={summary.peak.day}>{shortDay(summary.peak.day)}</time></dd></div>
              {/if}
              <div><dt>{t('timeline.growth.since')}</dt><dd><time datetime={summary.first.day}>{longDay(summary.first.day)}</time></dd></div>
            </dl>
          </div>
        {/if}

        {#if !stats}
          <div class="plot-pending shimmer"></div>
        {:else if daily.length >= 2}
          <!-- The curve is drawn for the eye. The plot is a slider over its days: the pointer or the arrow
               keys pick a day, and the day's date, total and addition are read out. -->
          <div
            class="plot"
            bind:clientWidth={plotWidth}
            role="slider"
            tabindex="0"
            aria-label={t(`timeline.series.${series}`)}
            aria-valuemin={0}
            aria-valuemax={daily.length - 1}
            aria-valuenow={at ?? daily.length - 1}
            aria-valuetext={t('timeline.growth.point', { date: longDay(spoken.day), total: spoken.value, added: spoken.delta })}
            onpointermove={scrub}
            onpointerdown={scrub}
            onpointerleave={event => { if (event.pointerType === 'mouse') at = null }}
            onkeydown={stepDay}
            onblur={() => at = null}
          >
            {#if chart}
              <svg class="growth-svg" width={chart.W} height={chart.H} viewBox={`0 0 ${chart.W} ${chart.H}`} aria-hidden="true">
                <defs>
                  <linearGradient id="timeline-area" x1="0" y1="0" x2="0" y2="1">
                    <stop class="area-top" offset="0" /><stop class="area-bottom" offset="1" />
                  </linearGradient>
                </defs>
                {#each chart.yTicks as line (line.value)}
                  <line class="grid" class:zero={line.value === 0} x1={chart.x0} x2={chart.x1} y1={line.y} y2={line.y} />
                  <text class="axis" x={chart.x0 - 10} y={line.y} dy="0.34em" text-anchor="end">{line.label}</text>
                {/each}
                {#each chart.xTicks as mark (mark.x)}
                  <line class="tick" x1={mark.x} x2={mark.x} y1={chart.y1} y2={chart.y1 + 5} />
                  <text class="axis" x={mark.x} y={chart.y1 + 20} text-anchor="middle">{mark.label}</text>
                {/each}
                <path class="area" d={chart.area} />
                <path class="line" d={chart.line} />
                {#each chart.dots as dot (dot.x)}<circle class="dot" cx={dot.x} cy={dot.y} r="2.5" />{/each}
                {#each chart.pins as pin (pin.item.id)}
                  {@const size = pin.item.major ? 9 : 7}
                  <g class="pin" class:major={pin.item.major} data-category={pin.item.category}>
                    {#if pin.place}
                      <line class="stem" x1={pin.x} x2={pin.x} y1={pin.baseline - 9} y2={pin.y - size / 2 - 3} />
                      <a href="#m-{pin.item.id}" tabindex="-1" onclick={event => jump(event, pin.item.id)}>
                        <text class="flag" x={pin.textX} y={pin.baseline} text-anchor={pin.place.side === 'right' ? 'start' : 'end'}>{pin.label}</text>
                      </a>
                    {/if}
                    <rect class="pin-ring" x={pin.x - size / 2 - 2} y={pin.y - size / 2 - 2} width={size + 4} height={size + 4} />
                    <rect class="pin-mark" x={pin.x - size / 2} y={pin.y - size / 2} width={size} height={size} />
                  </g>
                {/each}
                <circle class="end-dot" cx={chart.end.x} cy={chart.end.y} r="4.5" />
                <rect class="end-badge" x={chart.end.x + 10} y={chart.end.y - 11} width={chart.end.width} height="22" rx="4" />
                <text class="end-value" x={chart.end.x + 10 + chart.end.width / 2} y={chart.end.y} dy="0.36em" text-anchor="middle">{chart.end.label}</text>
                {#if tip}
                  <line class="cross" x1={tip.x} x2={tip.x} y1={chart.y0} y2={chart.y1} />
                  <circle class="cross-dot" cx={tip.x} cy={tip.y} r="5" />
                {/if}
              </svg>
              {#if tip}
                <div class="tip" class:left={tip.left} style:left="{tip.x}px" style:bottom="{tip.bottom}px">
                  <time datetime={tip.point.day}>{weekday(tip.point.day)} {longDay(tip.point.day)}</time>
                  <dl>
                    <div><dt>{t(`timeline.seriesTab.${series}`)}</dt><dd><strong>{formatNumber(tip.point.value)}</strong></dd></div>
                    <div><dt>{t('timeline.growth.added')}</dt><dd class:quiet={tip.point.delta === 0}>{signed(tip.point.delta)}</dd></div>
                  </dl>
                  {#each tip.marks as item (item.id)}
                    <p class="tip-mark" data-category={item.category}><span class="swatch" class:major={item.major}></span>{t(`timeline.event.${item.id}.title`)}</p>
                  {/each}
                </div>
              {/if}
            {/if}
          </div>
          <ul class="legend" aria-label={t('timeline.chronicle.title')}>
            {#each CATEGORIES as cat (cat)}
              <li data-category={cat}><span class="swatch major"></span>{t(`timeline.category.${cat}`)}</li>
            {/each}
          </ul>
        {/if}
      </div>
    </section>

    <section class="block corpora" aria-labelledby="corpora-title">
      <header class="block-head">
        <h2 id="corpora-title">{t('timeline.corpora.title')}</h2>
        <a class="quiet-link" href={localize('/roadmap')}>{t('roadmap.title')}{' '}→</a>
      </header>
      {#if !ranking}
        <div class="corpora-pending shimmer"></div>
      {:else if ranking.rows.length}
        <table class="corpora-table">
          <thead>
            <tr>
              <th scope="col" class="rank"><span class="visually-hidden">{t('timeline.corpora.rank')}</span></th>
              <th scope="col">{t('timeline.corpora.corpus')}</th>
              <th scope="col" colspan="2">{t('timeline.corpora.share')}</th>
              <th scope="col" class="num">{t('timeline.corpora.crops')}</th>
            </tr>
          </thead>
          <tbody>
            {#each ranking.rows as row (row.key)}
              {@const name = names.get(row.key)}
              <tr>
                <td class="rank">{formatNumber(row.rank)}</td>
                <th scope="row" class="corpus">
                  {#if name}
                    <span class="corpus-title" lang={name.lang}>{name.title}</span>
                    <span class="corpus-edition">{#if name.edition}<span lang={name.lang}>{name.edition}</span>{/if}<code>{row.key}</code></span>
                  {:else}
                    <code class="corpus-key">{row.key}</code>
                  {/if}
                </th>
                <td class="bar" aria-hidden="true"><span style:width="{Math.max(.4, row.width * 100)}%"></span></td>
                <td class="share">{percent(row.share)}</td>
                <td class="num crops">
                  <strong>{formatNumber(row.crops)}</strong>
                  <small>{t('timeline.corpora.vols', { count: row.books })} · {t('timeline.corpora.pages', { count: row.pages })}</small>
                </td>
              </tr>
            {/each}
            {#if ranking.rest}
              <tr class="rest">
                <td class="rank"></td>
                <th scope="row" class="corpus"><span class="corpus-rest">{t('timeline.corpora.others', { count: ranking.rest.count })}</span></th>
                <td class="bar" aria-hidden="true"><span style:width="{Math.max(.4, ranking.rest.width * 100)}%"></span></td>
                <td class="share">{percent(ranking.rest.share)}</td>
                <td class="num crops"><strong>{formatNumber(ranking.rest.crops)}</strong></td>
              </tr>
            {/if}
          </tbody>
        </table>
      {/if}
    </section>
  {/if}

  <section class="block chronicle" id="chronicle" aria-labelledby="chronicle-title">
    <header class="block-head">
      <div class="chronicle-lead">
        <h2 id="chronicle-title">{chronicleTab === 'changelog' ? t('changelog.title') : t('timeline.chronicle.title')}</h2>
        <div class="segmented" role="tablist" aria-label={t('timeline.chronicle.title')}>
          <button type="button" role="tab" aria-selected={chronicleTab === 'milestones'} onclick={() => chronicleTab = 'milestones'}>{t('timeline.chronicle.title')}</button>
          <button type="button" role="tab" aria-selected={chronicleTab === 'changelog'} onclick={() => chronicleTab = 'changelog'}>{t('changelog.title')}</button>
        </div>
      </div>
      {#if chronicleTab === 'milestones'}
        <div class="filters" role="group" aria-label={t('timeline.chronicle.filter')}>
          {#each TIMELINE_CATEGORIES as cat (cat)}
            <button type="button" class="filter" data-category={cat} aria-pressed={category === cat} onclick={() => category = cat}>
              {#if cat !== 'all'}<span class="swatch major"></span>{/if}{t(`timeline.category.${cat}`)}<span class="filter-count">{formatNumber(counts[cat])}</span>
            </button>
          {/each}
        </div>
      {/if}
    </header>

    {#if chronicleTab === 'changelog'}
      <ChangelogPanel />
    {:else}
    {#each groups as group (group.key)}
      <section class="month" aria-labelledby="month-{group.key}">
        <header class="month-head">
          <h3 id="month-{group.key}"><span class="month-name">{monthName(group.items[0].date)}</span> <span class="month-year">{yearName(group.items[0].date)}</span></h3>
          <p class="month-count">{t('timeline.chronicle.entries', { count: group.items.length })}</p>
        </header>
        <ol class="entries">
          {#each group.items as item (item.id)}
            <li class="entry" class:major={item.major} class:lit={lit === item.id} id="m-{item.id}" data-category={item.category}>
              <time class="entry-date" datetime={item.date} title={longDay(item.date)}>
                <span class="entry-day">{dayOfMonth(item.date)}</span>
                <span class="entry-weekday">{weekday(item.date)}</span>
              </time>
              <span class="entry-mark" aria-hidden="true"></span>
              <div class="entry-body">
                <p class="entry-kind">{t(`timeline.category.${item.category}`)}</p>
                <h4>{t(`timeline.event.${item.id}.title`)}</h4>
                <p class="entry-text">{t(`timeline.event.${item.id}.body`)}</p>
              </div>
              <div class="cites">
                {#if item.href && item.ref}
                  <a class="cite" href={item.href} rel="noopener" target="_blank" aria-label={t(item.ref.startsWith('#') ? 'timeline.cite.pull' : 'timeline.cite.commit', { ref: item.ref })}>
                    {@render glyph(item.ref.startsWith('#') ? 'pull' : 'commit')}<code>{item.ref}</code>
                  </a>
                {/if}
                {#if item.route}
                  <a class="cite" href={localize(item.route)}>{@render glyph('open')}{t('timeline.openPage')}</a>
                {/if}
              </div>
            </li>
          {/each}
        </ol>
      </section>
    {/each}
    {/if}
  </section>
</article>

<style>
  .about-intro { color: var(--muted); margin: 12px 0 0; max-width: 62ch; font-size: 14px; line-height: 1.65; }
  .hub-jump { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 14px; }
  .hub-jump button { padding: 5px 12px; border: 1px solid var(--line); border-radius: 999px; background: var(--surface); color: var(--muted); font-size: 12px; font-weight: 500; }
  .hub-jump button:hover { color: var(--ink); border-color: var(--line-strong); }
  .about-overview { padding: 26px 0 28px; border-bottom: 1px solid var(--line); }
  .about-lead { display: grid; grid-template-columns: minmax(0, 62ch) minmax(280px, 1fr); gap: 22px 44px; align-items: start; }
  .about-epigraph { margin: 0; max-width: 62ch; padding: 18px 22px; border-inline-start: 3px solid var(--line-strong); background: var(--surface); border-radius: 0 10px 10px 0; }
  .about-side { display: flex; flex-direction: column; gap: 20px; }
  .epigraph-source { font-family: var(--char-font); font-size: 15.5px; line-height: 1.9; color: var(--ink); }
  .epigraph-translation { margin-top: 14px; padding-top: 12px; border-top: 1px solid var(--line); font-size: 13.5px; line-height: 1.75; color: var(--muted); }
  .about-epigraph p { margin: 0; }
  .about-epigraph p + p { margin-top: 10px; }
  .about-grid { display: flex; flex-direction: column; gap: 18px; font-size: 13.5px; line-height: 1.68; }
  .about-grid h2 { font-size: 15px; font-weight: 600; margin: 0 0 6px; }
  .about-grid p { margin: 0; color: var(--muted); }
  .about-grid p + p { margin-top: 8px; }
  .about-grid a { color: var(--ink); text-decoration: underline; text-underline-offset: 2px; }
  .about-links { list-style: none; padding: 0; margin: 0; display: flex; flex-wrap: wrap; gap: 8px; }
  .about-links a { display: inline-flex; align-items: center; padding: 6px 12px; border: 1px solid var(--line); background: var(--surface); border-radius: 8px; text-decoration: none; font-size: 12.5px; font-weight: 500; }
  .about-links a:hover { border-color: var(--line-hover); }
  .chronicle-lead { display: flex; flex-wrap: wrap; align-items: center; gap: 12px 18px; }
  @media (max-width: 900px) { .about-lead { grid-template-columns: 1fr; } }
  .timeline-page {
    /* One hue for each kind of milestone, here and on the chart. */
    --kind-corpora: var(--accent);
    --kind-site: var(--proposed);
    --kind-community: var(--uncertain);
    max-width: var(--ga-content-max);
    margin: 0 auto;
    padding: 40px var(--ga-gutter) 96px;
    font-size: 13px;
    line-height: 1.55;
  }
  [data-category='corpora'] { --kind: var(--kind-corpora); }
  [data-category='site'] { --kind: var(--kind-site); }
  [data-category='community'] { --kind: var(--kind-community); }
  dl, dd, ol, ul { margin: 0; padding: 0; }
  ol, ul { list-style: none; }
  h3, h4 { margin: 0; }
  code { font-family: var(--ga-font-mono); }

  /* A milestone's mark: an open square, filled for a major one. */
  .swatch { flex: none; display: inline-block; width: 8px; height: 8px; border: 1.5px solid var(--kind); background: transparent; }
  .swatch.major { background: var(--kind); }

  /* -- masthead ---------------------------------------------------------------------------------- */
  .masthead { display: flex; flex-wrap: wrap; align-items: flex-end; justify-content: space-between; gap: 24px 56px; padding-bottom: 22px; border-bottom: 2px solid var(--ink); }
  .masthead h1 { margin-top: 12px; font-size: clamp(44px, 7vw, 84px); font-weight: 500; letter-spacing: -.045em; line-height: .92; }
  .facts { display: flex; flex-wrap: wrap; gap: 14px 40px; padding-bottom: 4px; }
  .facts dd { margin-top: 4px; font-size: 15px; font-variant-numeric: tabular-nums; }
  .facts a { text-decoration: underline; text-decoration-color: var(--line-strong); text-underline-offset: 3px; }
  .facts a:hover { text-decoration-color: currentColor; }

  /* -- snapshot ---------------------------------------------------------------------------------- */
  .ledger { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); border-bottom: 1px solid var(--line); }
  .ledger > div { min-width: 0; padding: 22px 28px 24px; border-inline-start: 1px solid var(--line); }
  .ledger > div:first-child { padding-inline-start: 0; border-inline-start: 0; }
  .ledger dt { font-size: 12px; color: var(--muted); }
  .ledger .figure { margin-top: 8px; font-size: clamp(30px, 3.5vw, 50px); font-weight: 500; letter-spacing: -.04em; line-height: 1.05; font-variant-numeric: tabular-nums; overflow-wrap: anywhere; }
  .ledger.pending .figure { color: var(--faint); }
  .ledger .sub { margin-top: 10px; font-size: 12px; color: var(--muted); font-variant-numeric: tabular-nums; }
  .ledger .sub a { text-decoration: underline; text-decoration-color: var(--line-strong); text-underline-offset: 3px; }
  .ledger .sub a:hover { color: var(--ink); text-decoration-color: currentColor; }

  /* -- sections ---------------------------------------------------------------------------------- */
  .block { margin-top: 72px; }
  .block-head { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 12px 24px; padding-top: 14px; border-top: 1px solid var(--ink); }
  .block-head h2 { font-size: 22px; font-weight: 500; letter-spacing: -.02em; line-height: 1.2; }

  .segmented { display: flex; gap: 2px; padding: 2px; border: 1px solid var(--line); border-radius: 7px; background: var(--surface); }
  .segmented button { border: 0; border-radius: 5px; padding: 6px 12px; background: transparent; color: var(--muted); font-size: 12px; }
  .segmented button:hover { color: var(--ink); }
  .segmented button[aria-selected='true'] { background: var(--surface-selected); color: var(--ink); }

  /* -- growth ------------------------------------------------------------------------------------ */
  .growth-lede { display: flex; flex-wrap: wrap; align-items: flex-end; justify-content: space-between; gap: 16px 40px; margin-top: 26px; }
  .growth-figure { display: flex; flex-wrap: wrap; align-items: baseline; gap: 4px 14px; }
  .growth-figure strong { font-size: clamp(36px, 4.4vw, 60px); font-weight: 500; letter-spacing: -.04em; line-height: 1; font-variant-numeric: tabular-nums; }
  .growth-figure span { font-size: 14px; color: var(--muted); }
  .growth-facts { display: flex; flex-wrap: wrap; gap: 10px 36px; padding-bottom: 4px; }
  .growth-facts dt { font-size: 11px; color: var(--muted); }
  .growth-facts dd { margin-top: 2px; font-size: 14px; font-variant-numeric: tabular-nums; }
  .growth-facts dd time { color: var(--muted); margin-inline-start: 4px; }
  .growth-facts div:last-child dd time { color: inherit; margin: 0; }

  .plot { position: relative; margin-top: 18px; min-height: 300px; touch-action: pan-y; cursor: crosshair; border-radius: 4px; }
  .plot:focus-visible { outline: 3px solid var(--focus-ring); outline-offset: 3px; }
  .plot-pending { margin-top: 18px; height: 380px; border-radius: 8px; }
  .growth-svg { display: block; overflow: visible; }
  .growth-svg text { font-variant-numeric: tabular-nums; }
  .grid { stroke: var(--line); stroke-width: 1; shape-rendering: crispEdges; }
  .grid.zero { stroke: var(--line-strong); }
  .tick { stroke: var(--line-strong); stroke-width: 1; shape-rendering: crispEdges; }
  .axis { fill: var(--muted); font-size: 11px; }
  .area-top { stop-color: var(--accent); stop-opacity: .2; }
  .area-bottom { stop-color: var(--accent); stop-opacity: 0; }
  .area { fill: url(#timeline-area); }
  .line { fill: none; stroke: var(--accent); stroke-width: 2; stroke-linejoin: round; stroke-linecap: round; }
  .dot { fill: var(--paper); stroke: var(--accent); stroke-width: 1.5; }
  .stem { stroke: var(--line-strong); stroke-width: 1; shape-rendering: crispEdges; }
  .flag { fill: var(--muted); font-size: 11px; font-weight: 500; }
  .pin.major .flag { fill: var(--ink); font-weight: 600; }
  .pin a { cursor: pointer; }
  .pin a:hover .flag { text-decoration: underline; }
  .pin-ring { fill: var(--paper); }
  .pin-mark { fill: var(--paper); stroke: var(--kind); stroke-width: 1.5; }
  .pin.major .pin-mark { fill: var(--kind); }
  .end-dot { fill: var(--accent); stroke: var(--paper); stroke-width: 2; }
  .end-badge { fill: var(--accent-solid); }
  .end-value { fill: var(--on-color); font-size: 12px; font-weight: 600; }
  .cross { stroke: var(--ink); stroke-width: 1; shape-rendering: crispEdges; opacity: .55; }
  .cross-dot { fill: var(--accent); stroke: var(--paper); stroke-width: 2.5; }

  .tip { position: absolute; z-index: 2; min-width: 190px; max-width: 280px; margin-inline-start: 14px; padding: 10px 12px 11px; border: 1px solid var(--line); border-radius: 8px; background: var(--surface); box-shadow: 0 8px 28px var(--shadow-soft); font-size: 12px; line-height: 1.4; pointer-events: none; }
  .tip.left { margin-inline-start: -14px; transform: translateX(-100%); }
  .tip time { display: block; color: var(--muted); font-size: 11px; }
  .tip dl { display: grid; gap: 3px; margin-top: 7px; }
  .tip dl div { display: flex; align-items: baseline; justify-content: space-between; gap: 20px; }
  .tip dt { color: var(--muted); }
  .tip dd { font-variant-numeric: tabular-nums; }
  .tip dd strong { font-size: 15px; font-weight: 600; }
  .tip dd.quiet { color: var(--faint); }
  .tip-mark { display: flex; align-items: baseline; gap: 7px; margin-top: 8px; padding-top: 8px; border-top: 1px solid var(--line); font-weight: 500; }
  .tip-mark + .tip-mark { margin-top: 4px; padding-top: 0; border-top: 0; }

  .legend { display: flex; flex-wrap: wrap; gap: 6px 20px; margin-top: 12px; font-size: 11px; color: var(--muted); }
  .legend li { display: flex; align-items: center; gap: 7px; }

  /* -- corpora ----------------------------------------------------------------------------------- */
  .corpora-pending { margin-top: 18px; height: 460px; border-radius: 8px; }
  .corpora-table { width: 100%; margin-top: 10px; border-collapse: collapse; }
  .corpora-table thead th { padding: 10px 16px 8px 0; text-align: start; font-size: 11px; font-weight: 500; color: var(--muted); }
  .corpora-table tbody tr { border-top: 1px solid var(--line); }
  .corpora-table td, .corpora-table tbody th { padding: 13px 16px 13px 0; vertical-align: middle; text-align: start; font-weight: 400; }
  .corpora-table .num { text-align: end; padding-inline-end: 0; white-space: nowrap; font-variant-numeric: tabular-nums; }
  .rank { width: 34px; color: var(--faint); font-variant-numeric: tabular-nums; }
  .corpus { width: 36%; }
  .corpus-title { display: block; font-family: var(--char-font); font-size: 16px; line-height: 1.35; }
  .corpus-edition { display: flex; flex-wrap: wrap; align-items: baseline; gap: 2px 8px; margin-top: 2px; font-size: 12px; color: var(--muted); }
  .corpus-edition code, .corpus-key { padding: 1px 5px; border: 1px solid var(--line); border-radius: 4px; background: var(--surface-subtle); font-size: 10px; color: var(--muted); white-space: nowrap; }
  .corpus-key { font-size: 12px; color: var(--ink); }
  .corpus-rest { color: var(--muted); }
  .bar span { display: block; height: 10px; min-width: 2px; border-radius: 0 3px 3px 0; background: var(--accent); }
  .rest .bar span { background: var(--line-strong); }
  .corpora-table td.share { width: 1%; padding-inline-end: 32px; white-space: nowrap; text-align: end; color: var(--muted); font-variant-numeric: tabular-nums; }
  .corpora-table .crops { width: 1%; padding-inline-start: 24px; }
  .crops strong { display: block; font-size: 15px; font-weight: 600; }
  .crops small { display: block; margin-top: 1px; font-size: 11px; color: var(--muted); }

  /* -- chronicle --------------------------------------------------------------------------------- */
  .filters { display: flex; flex-wrap: wrap; gap: 6px; }
  .filter { display: inline-flex; align-items: center; gap: 7px; padding: 6px 12px; border: 1px solid var(--line); border-radius: 999px; background: transparent; color: var(--muted); font-size: 12px; }
  .filter:hover { color: var(--ink); }
  .filter[aria-pressed='true'] { border-color: var(--ink); background: var(--surface); color: var(--ink); }
  .filter-count { font-variant-numeric: tabular-nums; color: var(--faint); }
  .filter[aria-pressed='true'] .filter-count { color: var(--muted); }

  .month { display: grid; grid-template-columns: 264px minmax(0, 1fr); column-gap: 24px; padding: 36px 0 8px; border-top: 1px solid var(--line); }
  .month:first-of-type { margin-top: 18px; border-top: 0; padding-top: 18px; }
  .month-head { position: sticky; top: 20px; align-self: start; }
  .month-head h3 { font-weight: 500; }
  .month-name { display: block; font-size: 42px; letter-spacing: -.04em; line-height: 1; }
  .month-year { display: block; margin-top: 8px; font-size: 13px; color: var(--muted); font-variant-numeric: tabular-nums; }
  .month-count { font-size: 12px; color: var(--faint); font-variant-numeric: tabular-nums; }

  .entry { position: relative; display: grid; grid-template-columns: 52px 21px minmax(0, 1fr) auto; column-gap: 16px; padding-bottom: 30px; scroll-margin: 96px; }
  /* The rail runs through a month's marks, from the first to the last. */
  .entry::before { content: ''; position: absolute; inset-inline-start: 78px; top: 0; bottom: 0; width: 1px; background: var(--line); }
  .entry:first-child::before { top: 10px; }
  .entry:last-child::before { bottom: auto; height: 10px; }
  .entry:only-child::before { display: none; }
  .entry-date { display: flex; flex-direction: column; align-items: flex-end; text-align: end; }
  .entry-day { font-size: 20px; font-weight: 500; letter-spacing: -.02em; line-height: 1.1; font-variant-numeric: tabular-nums; color: var(--muted); white-space: nowrap; }
  .entry-weekday { margin-top: 3px; font-size: 11px; color: var(--faint); }
  .entry-mark { position: relative; z-index: 1; justify-self: center; margin-top: 6px; width: 9px; height: 9px; border: 1.5px solid var(--kind); background: var(--paper); box-shadow: 0 0 0 5px var(--paper); }
  .entry-body { min-width: 0; max-width: 640px; border-radius: 4px; }
  .entry-kind { font-size: 11px; color: var(--muted); line-height: 1.3; }
  .entry h4 { margin-top: 4px; font-size: 17px; font-weight: 600; line-height: 1.35; letter-spacing: -.005em; text-wrap: balance; }
  .entry-text { margin-top: 5px; color: var(--muted); font-size: 14px; text-wrap: pretty; }

  .entry.major { padding-bottom: 38px; }
  .entry.major .entry-day { font-size: 32px; letter-spacing: -.04em; line-height: 1; color: var(--ink); }
  .entry.major .entry-mark { margin-top: 5px; width: 13px; height: 13px; background: var(--kind); }
  .entry.major h4 { font-size: 28px; font-weight: 500; letter-spacing: -.025em; line-height: 1.18; }
  .entry.major .entry-text { margin-top: 8px; font-size: 15px; color: var(--ink-soft); }

  .entry.lit .entry-body { animation: lit 2.2s ease-out; }
  @keyframes lit {
    from { background: var(--accent-light); box-shadow: 0 0 0 10px var(--accent-light); }
    to { background: transparent; box-shadow: 0 0 0 10px transparent; }
  }

  .cites { display: flex; flex-wrap: wrap; align-content: flex-start; justify-content: flex-end; gap: 6px; padding-top: 2px; }
  .cite { display: inline-flex; align-items: center; gap: 6px; height: 26px; padding: 0 9px; border: 1px solid var(--line); border-radius: 6px; background: var(--surface); color: var(--muted); font-size: 11px; white-space: nowrap; }
  .cite:hover { border-color: var(--line-strong); color: var(--ink); }
  .cite code { font-size: 11px; }
  .glyph { flex: none; width: 13px; height: 13px; fill: none; stroke: currentColor; stroke-width: 1.4; stroke-linecap: round; stroke-linejoin: round; }

  @media (max-width: 960px) {
    .ledger { grid-template-columns: repeat(2, minmax(0, 1fr)); }
    .ledger > div:nth-child(odd) { padding-inline-start: 0; border-inline-start: 0; }
    .ledger > div:nth-child(n + 3) { border-top: 1px solid var(--line); }
    .month { grid-template-columns: 168px minmax(0, 1fr); }
    .month-name { font-size: 28px; }
    .entry { grid-template-columns: 44px 21px minmax(0, 1fr); }
    .entry::before { inset-inline-start: 70px; }
    .cites { grid-column: 3; justify-content: flex-start; margin-top: 10px; }
    .corpus { width: 42%; }
    .corpora-table td.share { padding-inline-end: 20px; }
  }
  @media (max-width: 700px) {
    .timeline-page { padding: 24px 20px 64px; }
    .masthead { padding-bottom: 18px; }
    .facts { display: grid; grid-template-columns: repeat(2, minmax(0, max-content)); gap: 14px 40px; }
    .ledger > div { padding: 16px 16px 18px; }
    .block { margin-top: 52px; }
    .block-head h2 { font-size: 20px; }
    .growth-lede { margin-top: 20px; }
    .segmented button { padding: 9px 12px; }
    .filter { padding: 9px 13px; }
    .cite { height: 32px; padding: 0 11px; }

    .corpora-table, .corpora-table tbody { display: block; }
    .corpora-table thead { display: none; }
    .corpora-table tbody tr { display: grid; grid-template-columns: 22px minmax(0, 1fr) auto; column-gap: 8px; padding: 12px 0; }
    .corpora-table td, .corpora-table tbody th { display: block; width: auto; padding: 0; }
    .corpora-table .crops { grid-column: 3; grid-row: 1; }
    .corpora-table .bar { grid-column: 2; grid-row: 2; align-self: center; margin-top: 10px; }
    .corpora-table td.share { grid-column: 3; grid-row: 2; width: auto; margin-top: 8px; padding: 0; }
    .corpus-title { font-size: 15px; }

    .month { display: block; padding: 20px 0 0; }
    .month:first-of-type { padding-top: 8px; }
    .month-head { top: 0; z-index: 2; display: flex; align-items: baseline; justify-content: space-between; gap: 12px; margin-bottom: 14px; padding: 8px 0; background: var(--paper); border-bottom: 1px solid var(--line); }
    .month-name, .month-year { display: inline; }
    .month-name { font-size: 20px; letter-spacing: -.02em; }
    .entry { grid-template-columns: 30px 17px minmax(0, 1fr); column-gap: 10px; padding-bottom: 26px; }
    .entry::before { inset-inline-start: 48px; }
    .entry.major .entry-day { font-size: 24px; }
    .entry.major h4 { font-size: 21px; }
  }
</style>
