<script>
  import { onMount } from 'svelte'
  import Seo from '$components/Seo.svelte'
  import RoadmapProposeCard from '$components/RoadmapProposeCard.svelte'
  import { t, localize, formatNumber } from '$lib/i18n.svelte.js'
  import { HOLDER_LANG, STAGES, detailedTally, editionStats, publishedTotals } from '$lib/roadmap.js'

  const summary = detailedTally()
  const count = summary.editions
  const STATUSES = ['published', 'underway', 'planned']
  // A published copy opens its books on this site; any other opens the holder's scan.
  const address = edition => edition.book ? localize('/books') + '?' + new URLSearchParams({ q: edition.book }) : edition.href
  const pct = (part, total) => total ? Math.round(part / total * 100) : 0

  let published = $state(null)
  let submissions = $state([])
  const liveTotals = $derived(publishedTotals(STAGES, published))

  onMount(() => {
    const controller = new AbortController()
    const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(10000)])
    fetch('/atlas/collection/status', { signal, headers: { accept: 'application/json' } })
      .then(response => response.ok ? response.json() : null)
      .then(payload => { if (payload?.published) published = payload.published })
      .catch(() => {})
    fetch('/api/roadmap/submissions', { signal, headers: { accept: 'application/json' } })
      .then(response => response.ok ? response.json() : null)
      .then(payload => { if (Array.isArray(payload?.items)) submissions = payload.items })
      .catch(() => {})
    return () => controller.abort()
  })
</script>

<Seo title={t('roadmap.title')} />

<article class="roadmap">
  <header class="roadmap-head">
    <h1>{t('roadmap.title')}</h1>
    <dl class="roadmap-tally">
      {#each STATUSES as status (status)}
        <div><dt><span class="status" data-status={status}>{t(`roadmap.status.${status}`)}</span></dt><dd>{formatNumber(count[status])}</dd></div>
      {/each}
    </dl>
  </header>

  <section class="roadmap-summary" aria-label={t('roadmap.stats.summary')}>
    <div class="progress-track" role="img" aria-label={t('roadmap.stats.progressBar', { published: count.published, underway: count.underway, total: count.total, percent: pct(count.published, count.total) })}>
      <span class="bar-published" style:width="{count.total ? (count.published / count.total * 100) : 0}%"></span>
      <span class="bar-underway" style:width="{count.total ? (count.underway / count.total * 100) : 0}%"></span>
    </div>
    <dl class="summary-grid">
      <div>
        <dt>{t('roadmap.stats.editions')}</dt>
        <dd><strong>{formatNumber(count.published)}</strong><span class="denom"> / {formatNumber(count.total)}</span> <span class="pct">{pct(count.published, count.total)}%</span></dd>
        <dd class="sub">{t('roadmap.stats.editionsBreakdown', { chosen: count.chosen, open: count.open })}</dd>
      </div>
      <div>
        <dt>{t('roadmap.stats.works')}</dt>
        <dd><strong>{formatNumber(summary.works.published)}</strong><span class="denom"> / {formatNumber(summary.works.total)}</span> <span class="pct">{pct(summary.works.published, summary.works.total)}%</span></dd>
        <dd class="sub">{t('roadmap.stats.worksBreakdown', { underway: summary.works.underway, planned: summary.works.planned })}</dd>
      </div>
      <div>
        <dt>{t('roadmap.stats.holders')}</dt>
        <dd><strong>{formatNumber(summary.holders)}</strong></dd>
      </div>
      {#if liveTotals.crops > 0}
        <div>
          <dt>{t('roadmap.stats.publishedCrops')}</dt>
          <dd><strong>{formatNumber(liveTotals.crops)}</strong></dd>
          <dd class="sub">{t('roadmap.stats.publishedDetail', { pages: liveTotals.pages, volumes: liveTotals.books })}</dd>
        </div>
      {/if}
    </dl>
  </section>

  <RoadmapProposeCard oncreated={item => { submissions = [item, ...submissions] }} />

  {#if submissions.length}
    <section class="stage community-stage" aria-label={t('roadmap.community.title')}>
      <div class="stage-head">
        <h2>{t('roadmap.community.title')}</h2>
        <div class="stage-meta"><span>{formatNumber(submissions.length)}</span></div>
      </div>
      <div class="table-wrapper" tabindex="0" role="region" aria-label={t('roadmap.community.title')}>
        <table>
          <thead>
            <tr>
              <th scope="col">{t('roadmap.work')}</th>
              <th scope="col">{t('roadmap.edition')}</th>
              <th scope="col">{t('roadmap.holder')}</th>
              <th scope="col" class="num-col">{t('roadmap.community.pages')}</th>
              <th scope="col">{t('roadmap.community.credit')}</th>
              <th scope="col">{t('roadmap.status')}</th>
            </tr>
          </thead>
          <tbody>
            {#each submissions as item (item.id)}
              <tr>
                <th scope="row">
                  <a href={item.source_url ?? item.manifest_url} rel="noopener" target="_blank">
                    <span class="work-title">{item.title}</span><span aria-hidden="true"> ↗</span>
                  </a>
                  <small>{t(`roadmap.stage.${item.stage}`)}</small>
                </th>
                <td class="edition">
                  {#if item.edition}{item.edition}{:else}<a href={item.manifest_url} rel="noopener" target="_blank">IIIF ↗</a>{/if}
                </td>
                <td class="holder">{item.holder ?? '—'}</td>
                <td class="num-col">{item.page_count ? formatNumber(item.page_count) : '—'}</td>
                <td class="credit-cell">
                  {#if item.credit?.image}<img class="credit-avatar" src={item.credit.image} alt="" />{/if}
                  <span>{item.credit?.name ?? t('roadmap.community.anonymous')}</span>
                </td>
                <td><span class="status" data-status={item.status}>{t(`roadmap.status.${item.status}`)}</span></td>
              </tr>
            {/each}
          </tbody>
        </table>
      </div>
    </section>
  {/if}

  {#each STAGES as stage, index (stage.key)}
    {@const stageStats = summary.byStage[stage.key]}
    <section class="stage">
      <div class="stage-head">
        <h2><span class="stage-order">{index + 1}</span>{t(`roadmap.stage.${stage.key}`)}</h2>
        {#if stageStats.editions.total > 0}
          <div class="stage-meta">
            <span>{t('roadmap.stats.stageProgress', { published: stageStats.editions.published, total: stageStats.editions.total, works: stageStats.works.total })}</span>
            <span class="mini-track" aria-hidden="true">
              <span class="bar-published" style:width="{stageStats.editions.published / stageStats.editions.total * 100}%"></span>
              <span class="bar-underway" style:width="{stageStats.editions.underway / stageStats.editions.total * 100}%"></span>
            </span>
          </div>
        {/if}
      </div>
      {#if stage.works.length}
        <div class="table-wrapper" tabindex="0" role="region" aria-label={t(`roadmap.stage.${stage.key}`)}>
          <table>
            <thead>
              <tr>
                <th scope="col">{t('roadmap.work')}</th>
                <th scope="col">{t('roadmap.edition')}</th>
                <th scope="col">{t('roadmap.holder')}</th>
                {#if liveTotals.crops > 0}<th scope="col" class="num-col">{t('roadmap.stats.crops')}</th>{/if}
                <th scope="col">{t('roadmap.status')}</th>
              </tr>
            </thead>
            {#each stage.works as work (work.title + (work.by ?? ''))}
              {@const lang = work.lang ?? 'zh-Hant'}
              <tbody>
                {#each work.editions.length ? work.editions : [null] as edition, row (row)}
                  {@const stats = edition ? editionStats(edition, published) : null}
                  <tr>
                    {#if row === 0}<th scope="rowgroup" rowspan={Math.max(1, work.editions.length)} {lang}><span class="work-title">{work.title}</span>{#if work.by}<small>{work.by}</small>{/if}</th>{/if}
                    {#if edition}
                      <td class="edition" {lang}>{#if address(edition)}<a href={address(edition)} rel={edition.book ? undefined : 'noopener'} target={edition.book ? undefined : '_blank'}>{edition.edition}{#if !edition.book}<span aria-hidden="true"> ↗</span>{/if}</a>{:else}{edition.edition}{/if}{#if edition.credit}<span class="edition-credit">{t('roadmap.creditTag', { name: edition.credit })}</span>{/if}</td>
                      <td class="holder" lang={HOLDER_LANG[edition.holder] ?? 'zh-Hant'}>{edition.holder}</td>
                      {#if liveTotals.crops > 0}
                        <td class="edition-stats num-col" data-label={t('roadmap.stats.crops')}>
                          {#if stats}
                            <strong>{formatNumber(stats.crops)}</strong>
                            <small>{t('roadmap.stats.editionPages', { pages: stats.pages })}{#if stats.books > 1} · {t('roadmap.stats.editionVolumes', { volumes: stats.books })}{/if}</small>
                          {:else}
                            <span class="dash">—</span>
                          {/if}
                        </td>
                      {/if}
                      <td><span class="status" data-status={edition.status}>{t(`roadmap.status.${edition.status}`)}</span></td>
                    {:else}
                      <td class="open" colspan={liveTotals.crops > 0 ? 3 : 2}>{t('roadmap.edition.open')}</td>
                      <td><span class="status" data-status="planned">{t('roadmap.status.planned')}</span></td>
                    {/if}
                  </tr>
                {/each}
              </tbody>
            {/each}
          </table>
        </div>
      {/if}
    </section>
  {/each}
</article>

<style>
  .roadmap { padding: 24px 24px 64px; font-size: 13px; line-height: 1.5; }
  .roadmap-head { display: flex; flex-wrap: wrap; align-items: baseline; justify-content: space-between; gap: 12px 32px; margin-bottom: 18px; }
  .roadmap h1 { font-size: 28px; font-weight: 500; letter-spacing: -.6px; margin: 0; }
  .roadmap-tally { display: flex; flex-wrap: wrap; gap: 8px 20px; margin: 0; }
  .roadmap-tally div { display: flex; align-items: center; gap: 8px; }
  .roadmap-tally dd { margin: 0; font-variant-numeric: tabular-nums; font-weight: 600; }

  .roadmap-summary { padding: 16px 18px; border: 1px solid var(--line); border-radius: 12px; margin-bottom: 28px; }
  .progress-track { display: flex; height: 6px; border-radius: 999px; background: light-dark(#ececed, #2e2e35); overflow: hidden; margin-bottom: 16px; }
  .bar-published { display: block; height: 100%; background: var(--accent); }
  .bar-underway { display: block; height: 100%; background: var(--accent); opacity: .38; }
  .summary-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 14px 24px; margin: 0; }
  .summary-grid dt { font-size: 11px; color: var(--muted); margin-bottom: 2px; }
  .summary-grid dd { margin: 0; font-variant-numeric: tabular-nums; }
  .summary-grid strong { font-size: 20px; font-weight: 500; letter-spacing: -.4px; }
  .summary-grid .denom { color: var(--muted); font-size: 13px; }
  .summary-grid .pct { font-size: 12px; color: var(--accent); font-weight: 500; margin-inline-start: 4px; }
  .summary-grid .sub { font-size: 11px; color: var(--muted); margin-top: 2px; }

  .stage + .stage { margin-top: 32px; }
  .credit-cell { white-space: nowrap; font-size: 12px; color: var(--muted); }
  .credit-avatar { width: 16px; height: 16px; border-radius: 50%; object-fit: cover; vertical-align: -3px; margin-inline-end: 5px; }
  .edition-credit { display: inline-block; margin-inline-start: 8px; font-size: 11px; color: var(--muted); }
  .stage-head { display: flex; flex-wrap: wrap; align-items: baseline; justify-content: space-between; gap: 8px 20px; padding-bottom: 8px; border-bottom: 1px solid var(--line); }
  .stage h2 { display: flex; align-items: baseline; gap: 10px; font-size: 16px; font-weight: 600; margin: 0; }
  .stage-order { color: var(--muted); font-variant-numeric: tabular-nums; font-weight: 400; }
  .stage-meta { display: flex; align-items: center; gap: 10px; font-size: 12px; color: var(--muted); font-variant-numeric: tabular-nums; }
  .mini-track { display: inline-flex; width: 64px; height: 4px; border-radius: 999px; background: light-dark(#ececed, #2e2e35); overflow: hidden; }

  .table-wrapper { container-type: inline-size; max-inline-size: 100%; overflow-x: auto; }
  table { width: 100%; border-collapse: collapse; }
  thead th { text-align: start; font-size: 11px; font-weight: 500; color: var(--muted); padding: 10px 12px 6px 0; }
  tbody { border-bottom: 1px solid var(--line); }
  tbody th, tbody td { text-align: start; vertical-align: top; padding: 8px 12px 8px 0; font-weight: 400; }
  tbody th { width: 22%; }
  .work-title { display: block; font-family: var(--char-font); font-size: 16px; }
  tbody th small { display: block; color: var(--muted); font-size: 12px; margin-top: 2px; }
  .edition { font-family: var(--char-font); font-size: 14px; }
  .edition a { text-decoration: underline; text-decoration-color: var(--line); text-underline-offset: 3px; }
  .edition a:hover { text-decoration-color: currentColor; }
  .holder { width: 22%; color: var(--muted); }
  .num-col { text-align: end; white-space: nowrap; font-variant-numeric: tabular-nums; }
  .edition-stats { width: 13%; }
  .edition-stats strong { display: block; font-weight: 500; font-size: 13px; }
  .edition-stats small { display: block; color: var(--muted); font-size: 11px; }
  .dash { color: var(--muted); }
  .open { color: var(--muted); }
  tbody td:last-child { width: 1%; white-space: nowrap; padding-right: 0; }
  .status { display: inline-flex; align-items: center; gap: 6px; font-size: 12px; white-space: nowrap; }
  .status::before { content: ''; width: 8px; height: 8px; border-radius: 50%; border: 1.5px solid var(--muted); box-sizing: border-box; }
  .status[data-status='underway']::before { border-color: var(--accent); background: linear-gradient(90deg, var(--accent) 50%, transparent 50%); }
  .status[data-status='published']::before { border-color: var(--accent); background: var(--accent); }
  .status[data-status='planned'] { color: var(--muted); }

  @container (width < 700px) {
    thead { display: none; }
    table, tbody, tr, tbody th, tbody td { display: block; width: auto; }
    tbody { padding: 10px 0; }
    tbody th { padding: 0 0 6px; }
    tbody tr + tr { margin-top: 10px; }
    tbody td { padding: 0; }
    tbody td:last-child { width: auto; margin-top: 2px; }
    .holder { width: auto; font-size: 12px; }
    .num-col { text-align: start; }
    .edition-stats { width: auto; margin-top: 2px; }
    .edition-stats strong, .edition-stats small { display: inline; }
    .edition-stats small { margin-inline-start: 6px; }
    .edition-stats::before { content: attr(data-label) ': '; color: var(--muted); font-size: 11px; }
  }
  @media (max-width: 700px) {
    .roadmap { padding: 16px 16px 48px; }
  }
</style>
