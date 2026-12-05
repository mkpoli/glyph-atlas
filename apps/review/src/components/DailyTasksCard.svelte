<script>
  import { onMount } from 'svelte'
  import { number } from '../lib/client.js'
  import { localize, t } from '../lib/i18n.svelte.js'
  import { preferences } from '../lib/preferences.svelte.js'
  import { useSession } from '../lib/session.svelte.js'

  const session = useSession()
  let data = $state(null), loaded = $state(false), freezing = $state(false)

  const LINKS = {
    review_session: '/review',
    form_work: '/forms',
    claim_work: '/',
  }

  async function load() {
    if (!session.state.user) return
    try {
      const response = await fetch('/api/daily-tasks')
      if (!response.ok) return
      data = await response.json()
      loaded = true
    } catch { /* Quietly skip when offline. */ }
  }

  async function freezeToday() {
    if (freezing || !data || data.active_today || data.frozen_today || data.freezes_available <= 0) return
    freezing = true
    try {
      const response = await fetch('/api/daily-tasks/freeze', { method: 'POST' })
      if (response.ok) data = await response.json()
    } catch { /* Quietly skip when offline. */ }
    finally { freezing = false }
  }

  onMount(load)
</script>

{#if preferences().gamification_ui && loaded && data?.enabled}
  <section class="daily-card" aria-label={t('daily.title')}>
    <header class="daily-head">
      <div class="daily-title-row">
        <h2>{t('daily.title')}</h2>
        {#if data.current_run > 0}
          <span class="streak-pill" class:frozen={data.frozen_today} title={t('daily.currentRun')}>
            <span aria-hidden="true">{data.frozen_today ? '❄' : '🔥'}</span>
            {number(data.current_run)}
          </span>
        {/if}
      </div>
      <span class="daily-meta">{data.today} · <a href={localize('/account')}>{data.timezone}</a></span>
    </header>

    <ul class="daily-list">
      {#each data.tasks as task (task.id)}
        <li class:done={task.done}>
          <span class="daily-check" aria-hidden="true">{task.done ? '✓' : '○'}</span>
          <span class="daily-label">{t(`daily.task.${task.id}`)}</span>
          <span class="daily-progress">{number(task.progress)}/{number(task.target)}</span>
          {#if !task.done}
            <a class="quiet-link daily-go" href={localize(LINKS[task.id])}>{t('daily.go')} ↗</a>
          {/if}
        </li>
      {/each}
    </ul>

    {#if data.days?.length}
      <div class="streak-strip" role="list" aria-label={t('daily.streakStrip')}>
        {#each data.days as day (day.date)}
          <span
            class="day-cell"
            class:active={day.status === 'active'}
            class:frozen={day.status === 'frozen'}
            class:today={day.date === data.today}
            role="listitem"
            title={`${day.date} · ${t(`daily.dayStatus.${day.status}`)}`}
          >{day.status === 'frozen' ? '❄' : ''}</span>
        {/each}
      </div>
    {/if}

    <div class="daily-foot">
      <dl class="daily-rhythm">
        <div><dt>{t('daily.currentRun')}</dt><dd>{number(data.current_run)}</dd></div>
        <div><dt>{t('daily.bestStreak')}</dt><dd>{number(data.best_streak ?? data.current_run)}</dd></div>
        <div><dt>{t('daily.freezes')}</dt><dd class="freeze-count">❄ {number(data.freezes_available ?? 0)}/{number(data.freezes_max ?? 2)}</dd></div>
        <div><dt>{t('daily.active30')}</dt><dd>{number(data.active_days_30d)}</dd></div>
        <div><dt>{t('daily.activeWeek')}</dt><dd>{number(data.active_days_week)}</dd></div>
      </dl>

      {#if data.frozen_today}
        <span class="freeze-state">❄ {t('daily.frozenToday')}</span>
      {:else if !data.active_today && data.current_run > 0 && (data.freezes_available ?? 0) > 0}
        <button type="button" class="freeze-btn" onclick={freezeToday} disabled={freezing}>
          ❄ {t('daily.freezeToday')}
        </button>
      {/if}
    </div>
  </section>
{/if}

<style>
  .daily-card { background: var(--surface); border: 1px solid var(--line); border-radius: 12px; padding: 18px 20px; margin-bottom: 16px; }
  .daily-head { display: flex; align-items: baseline; justify-content: space-between; gap: 10px; flex-wrap: wrap; }
  .daily-title-row { display: inline-flex; align-items: center; gap: 8px; }
  .daily-head h2 { font-size: 15px; font-weight: 600; margin: 0; }
  .streak-pill { display: inline-flex; align-items: center; gap: 3px; font-size: 12px; font-weight: 700; font-variant-numeric: tabular-nums; padding: 1px 8px; border-radius: 999px; background: color-mix(in srgb, #e07020 14%, transparent); color: #c45100; border: 1px solid color-mix(in srgb, #e07020 35%, transparent); }
  .streak-pill.frozen { background: color-mix(in srgb, #2e86de 14%, transparent); color: #1b6ec2; border-color: color-mix(in srgb, #2e86de 35%, transparent); }
  :global([data-theme="dark"]) .streak-pill { color: #f5a25d; }
  :global([data-theme="dark"]) .streak-pill.frozen { color: #74b9ff; }
  .daily-meta { font-size: 11px; color: var(--muted); font-variant-numeric: tabular-nums; }
  .daily-meta a { color: var(--muted); text-decoration: underline; text-underline-offset: 2px; }
  .daily-meta a:hover { color: var(--accent); }
  .daily-list { list-style: none; margin: 12px 0 0; padding: 0; }
  .daily-list li { display: flex; align-items: center; gap: 10px; padding: 9px 0; border-top: 1px solid var(--line); font-size: 13px; }
  .daily-list li:first-child { border-top: 0; }
  .daily-check { width: 18px; text-align: center; color: var(--muted); font-weight: 600; }
  .daily-list li.done .daily-check { color: var(--good); }
  .daily-label { flex: 1; min-width: 0; color: var(--ink); }
  .daily-list li.done .daily-label { color: var(--muted); }
  .daily-progress { font-size: 12px; font-variant-numeric: tabular-nums; color: var(--muted); }
  .daily-go { font-size: 11px; white-space: nowrap; color: var(--accent); }
  .streak-strip { display: grid; grid-template-columns: repeat(14, minmax(0, 1fr)); gap: 5px; margin: 12px 0 0; padding-top: 12px; border-top: 1px solid var(--line); }
  .day-cell { height: 18px; border-radius: 4px; border: 1px solid var(--line); background: var(--bg); display: grid; place-items: center; font-size: 10px; line-height: 1; color: transparent; }
  .day-cell.active { background: color-mix(in srgb, var(--accent) 78%, #e07020); border-color: transparent; }
  .day-cell.frozen { background: color-mix(in srgb, #2e86de 22%, var(--surface)); border-color: color-mix(in srgb, #2e86de 55%, transparent); color: #1b6ec2; }
  :global([data-theme="dark"]) .day-cell.frozen { color: #74b9ff; }
  .day-cell.today { outline: 1.5px solid var(--ink); outline-offset: 1px; }
  .daily-foot { display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap; margin: 12px 0 0; padding-top: 12px; border-top: 1px solid var(--line); }
  .daily-rhythm { display: flex; flex-wrap: wrap; gap: 8px 18px; margin: 0; }
  .daily-rhythm div { display: flex; align-items: baseline; gap: 6px; font-size: 12px; }
  .daily-rhythm dt { color: var(--muted); }
  .daily-rhythm dd { margin: 0; font-variant-numeric: tabular-nums; font-weight: 600; color: var(--ink); }
  .freeze-count { color: #1b6ec2; }
  :global([data-theme="dark"]) .freeze-count { color: #74b9ff; }
  .freeze-state { font-size: 11px; font-weight: 600; color: #1b6ec2; }
  :global([data-theme="dark"]) .freeze-state { color: #74b9ff; }
  .freeze-btn { font-size: 11px; font-weight: 600; padding: 4px 10px; border-radius: 6px; border: 1px solid color-mix(in srgb, #2e86de 45%, var(--line)); background: color-mix(in srgb, #2e86de 10%, var(--surface)); color: #1b6ec2; cursor: pointer; }
  .freeze-btn:hover:not(:disabled) { background: color-mix(in srgb, #2e86de 18%, var(--surface)); }
  .freeze-btn:disabled { opacity: 0.6; cursor: default; }
  :global([data-theme="dark"]) .freeze-btn { color: #74b9ff; }
</style>
