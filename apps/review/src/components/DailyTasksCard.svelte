<script>
  import { onMount } from 'svelte'
  import { number } from '../lib/client.js'
  import { localize, t } from '../lib/i18n.svelte.js'
  import { preferences } from '../lib/preferences.svelte.js'
  import { useSession } from '../lib/session.svelte.js'

  const session = useSession()
  let data = $state(null), loaded = $state(false)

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

  onMount(load)
</script>

{#if preferences().gamification_ui && loaded && data?.enabled}
  <section class="daily-card" aria-label={t('daily.title')}>
    <header class="daily-head">
      <h2>{t('daily.title')}</h2>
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

    <dl class="daily-rhythm">
      <div><dt>{t('daily.active30')}</dt><dd>{number(data.active_days_30d)}</dd></div>
      <div><dt>{t('daily.activeWeek')}</dt><dd>{number(data.active_days_week)}</dd></div>
      <div><dt>{t('daily.currentRun')}</dt><dd>{number(data.current_run)}</dd></div>
    </dl>
  </section>
{/if}

<style>
  .daily-card { background: var(--surface); border: 1px solid var(--line); border-radius: 12px; padding: 18px 20px; margin-bottom: 16px; }
  .daily-head { display: flex; align-items: baseline; justify-content: space-between; gap: 10px; flex-wrap: wrap; }
  .daily-head h2 { font-size: 15px; font-weight: 600; margin: 0; }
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
  .daily-rhythm { display: flex; flex-wrap: wrap; gap: 10px 20px; margin: 12px 0 0; padding-top: 12px; border-top: 1px solid var(--line); }
  .daily-rhythm div { display: flex; align-items: baseline; gap: 6px; font-size: 12px; }
  .daily-rhythm dt { color: var(--muted); }
  .daily-rhythm dd { margin: 0; font-variant-numeric: tabular-nums; font-weight: 600; color: var(--ink); }
</style>
