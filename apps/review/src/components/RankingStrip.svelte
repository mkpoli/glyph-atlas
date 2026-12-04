<script>
  import { onMount } from 'svelte'
  import { number } from '../lib/client.js'
  import { t, localize } from '../lib/i18n.svelte.js'
  import { preferences } from '../lib/preferences.svelte.js'

  let top = $state([])
  const initial = name => [...(name || '?')][0].toUpperCase()

  onMount(async () => {
    try {
      const response = await fetch('/api/ranking')
      if (!response.ok) return
      const data = await response.json()
      top = (data.items ?? []).slice(0, 3)
    } catch { /* Quietly skip strip when offline. */ }
  })
</script>

{#if top.length && preferences().gamification_ui}
  <aside class="ranking-strip" aria-label={t('ranking.overline')}>
    <span class="ranking-strip-label">{t('ranking.strip.title')}</span>
    <ol class="ranking-strip-podium">
      {#each top as row (row.user ?? row.place)}
        <li>
          <span class="ranking-strip-place">#{number(row.place)}</span>
          <span class="avatar ranking-strip-avatar" class:unnamed={row.anonymous} aria-hidden="true">
            {#if row.image}<img src={row.image} alt="" loading="lazy" referrerpolicy="no-referrer" />
            {:else}{row.anonymous ? '?' : initial(row.name)}{/if}
          </span>
          <span class="ranking-strip-name">{row.anonymous ? t('ranking.anonymous') : row.name}</span>
          <span class="ranking-strip-count">{number(row.total)}</span>
        </li>
      {/each}
    </ol>
    <a class="quiet-link ranking-strip-link" href={localize('/ranking')}>{t('ranking.strip.all')} ↗</a>
  </aside>
{/if}

<style>
  .ranking-strip { display: flex; align-items: center; gap: 14px; flex-wrap: wrap; padding: 10px 14px; margin-bottom: 12px; border: 1px solid var(--line); border-radius: 10px; background: var(--surface); font-size: 12px; }
  .ranking-strip-label { font-family: ui-monospace, SFMono-Regular, Consolas, monospace; font-size: 10px; letter-spacing: 1.2px; text-transform: uppercase; color: var(--muted); white-space: nowrap; }
  .ranking-strip-podium { list-style: none; margin: 0; padding: 0; display: flex; align-items: center; gap: 16px; flex-wrap: wrap; flex: 1; min-width: 0; }
  .ranking-strip-podium li { display: inline-flex; align-items: center; gap: 6px; min-width: 0; }
  .ranking-strip-place { font-variant-numeric: tabular-nums; font-weight: 600; color: var(--accent); }
  .ranking-strip-avatar { width: 20px; height: 20px; font-size: 10px; flex-shrink: 0; }
  .ranking-strip-avatar.unnamed { background: var(--surface-badge); color: var(--muted); }
  .ranking-strip-name { max-width: 140px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--ink); font-weight: 500; }
  .ranking-strip-count { font-variant-numeric: tabular-nums; color: var(--muted); }
  .ranking-strip-link { margin-left: auto; font-size: 12px; white-space: nowrap; color: var(--accent); }
  @media (max-width: 700px) { .ranking-strip { gap: 8px 12px; padding: 8px 12px; } .ranking-strip-podium { gap: 10px; } }
</style>
