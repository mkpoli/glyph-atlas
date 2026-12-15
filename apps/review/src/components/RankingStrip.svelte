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
      top = (data.items ?? []).slice(0, 8)
    } catch { /* Quietly skip strip when offline. */ }
  })
</script>

{#if top.length && preferences().gamification_ui}
  <aside class="ranking-strip" aria-label={t('ranking.overline')}>
    <span class="ranking-strip-label">{t('ranking.strip.title')}</span>
    <ol class="ranking-strip-podium">
      {#each top as row, i (row.user ?? `${row.place}-${i}`)}
        <li data-place={row.place <= 3 ? row.place : undefined}>
          <span class="ranking-strip-place" title={row.tied ? t('ranking.place.tied', { place: number(row.place) }) : undefined} aria-label={row.tied ? t('ranking.place.tied', { place: number(row.place) }) : undefined}>{row.tied ? `=#${number(row.place)}` : `#${number(row.place)}`}</span>
          <span class="avatar ranking-strip-avatar" class:unnamed={row.anonymous} aria-hidden="true">
            {#if row.image}<img src={row.image} alt="" loading="lazy" referrerpolicy="no-referrer" />
            {:else}{row.anonymous ? '?' : initial(row.name)}{/if}
          </span>
          {#if row.user}
            <a class="ranking-strip-name" href={localize('/history') + '?user=' + encodeURIComponent(row.user)}>
              {row.anonymous ? t('ranking.anonymous') : row.name}
            </a>
          {:else}
            <span class="ranking-strip-name">{row.anonymous ? t('ranking.anonymous') : row.name}</span>
          {/if}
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
  .ranking-strip-podium { list-style: none; margin: 0; padding: 0; display: flex; align-items: center; gap: 14px; flex-wrap: wrap; flex: 1; min-width: 0; }
  .ranking-strip-podium li { display: inline-flex; align-items: center; gap: 6px; min-width: 0; --medal: var(--muted); }
  .ranking-strip-podium li[data-place='1'] { --medal: light-dark(#b07d12, #f2c94c); }
  .ranking-strip-podium li[data-place='2'] { --medal: light-dark(#64748b, #cbd5e1); }
  .ranking-strip-podium li[data-place='3'] { --medal: light-dark(#a45a2a, #e09662); }
  .ranking-strip-place { font-variant-numeric: tabular-nums; font-weight: 600; color: var(--medal); white-space: nowrap; }
  .ranking-strip-avatar { width: 20px; height: 20px; font-size: 10px; flex-shrink: 0; }
  .ranking-strip-podium li[data-place] .ranking-strip-avatar { box-shadow: 0 0 0 1.5px var(--medal); }
  .ranking-strip-avatar.unnamed { background: var(--surface-badge); color: var(--muted); }
  .ranking-strip-name { max-width: 120px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--ink); font-weight: 500; }
  a.ranking-strip-name:hover { color: var(--accent); text-decoration: underline; }
  .ranking-strip-count { font-variant-numeric: tabular-nums; color: var(--muted); }
  .ranking-strip-link { margin-left: auto; font-size: 12px; white-space: nowrap; color: var(--accent); }
  @media (max-width: 1320px) { .ranking-strip-podium li:nth-child(n + 7) { display: none; } }
  @media (max-width: 1050px) { .ranking-strip-podium li:nth-child(n + 5) { display: none; } }
  @media (max-width: 700px) {
    .ranking-strip { gap: 8px 12px; padding: 8px 12px; }
    .ranking-strip-podium { gap: 10px; }
    .ranking-strip-podium li:nth-child(n + 4) { display: none; }
  }
</style>
