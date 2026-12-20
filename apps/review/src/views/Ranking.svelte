<script>
  import { onMount } from 'svelte'
  import { goto } from '$app/navigation'
  import { page } from '$app/state'
  import { request, number } from '../lib/client.js'
  import { t, localize } from '../lib/i18n.svelte.js'
  import { useSession } from '../lib/session.svelte.js'
  import AwardBadgeIcon from '$components/AwardBadgeIcon.svelte'
  import DailyTasksCard from '$components/DailyTasksCard.svelte'
  const session = useSession()
  const KINDS = ['all', 'reviews', 'written_forms', 'form_decisions', 'claims', 'rulings', 'documents', 'collations', 'streak']
  const BREAKDOWN_KINDS = ['reviews', 'written_forms', 'form_decisions', 'claims', 'rulings', 'documents', 'collations']
  let kind = $state('all'), items = $state([]), mine = $state(null), loading = $state(true), error = $state('')
  const initial = name => [...(name || '?')][0].toUpperCase()
  const historyHref = (userId, partKind = kind) => {
    const params = new URLSearchParams({ user: userId })
    if (partKind && partKind !== 'all' && partKind !== 'streak' && partKind !== 'reviews') params.set('kind', partKind)
    return `${localize('/history')}?${params.toString()}`
  }
  const formatTotal = (count, selected = kind) => t(selected === 'streak' ? 'ranking.streak' : 'ranking.total', { count })
  const breakdownOf = row => BREAKDOWN_KINDS
    .map(key => ({ key, count: Number(row?.[key] ?? 0) }))
    .filter(part => part.count > 0)
  const formatPlace = (row, prefixed = false) => {
    const n = number(row.place)
    if (row.tied) return prefixed ? `=#${n}` : `=${n}`
    return prefixed ? `#${n}` : n
  }
  const tiedLabel = row => row?.tied ? t('ranking.place.tied', { place: number(row.place) }) : undefined

  function readKind() {
    const raw = page.url.searchParams.get('kind')
    return KINDS.includes(raw) ? raw : 'all'
  }

  async function load(selected = kind) {
    loading = true; error = ''
    try {
      const suffix = selected === 'all' ? '' : `?kind=${encodeURIComponent(selected)}`
      const [board, own] = await Promise.all([
        request(`/api/ranking${suffix}`),
        fetch(`/api/ranking/me${suffix}`).then(r => r.ok ? r.json() : { standing: null }).catch(() => ({ standing: null })),
      ])
      if (selected !== kind) return
      items = board.items
      mine = own.standing
    } catch (failure) {
      if (selected === kind) error = failure.message
    } finally {
      if (selected === kind) loading = false
    }
  }

  function choose(next) {
    if (next === kind) return
    kind = next
    const url = localize('/ranking') + (next === 'all' ? '' : `?kind=${encodeURIComponent(next)}`)
    goto(url, { replaceState: true, noScroll: true, keepFocus: true })
    load(next)
  }

  onMount(() => { kind = readKind(); load(kind) })
</script>

<section class="explore ranking">
  <header class="ranking-head">
    <p class="overline">{t('ranking.overline')}</p>
    <h1>{t('ranking.title')}</h1>
    <p class="ranking-hint">{t('ranking.hint')}</p>
    <div class="ranking-tabs" role="tablist" aria-label={t('ranking.overline')}>
      {#each KINDS as tab (tab)}
        <button
          type="button"
          role="tab"
          aria-selected={kind === tab}
          class:active={kind === tab}
          onclick={() => choose(tab)}
        >{t(`ranking.kind.${tab}`)}</button>
      {/each}
    </div>
  </header>

  {#if session.state.user}<DailyTasksCard />{/if}
  {#if mine && (mine.place || mine.all_total > 0)}
    {@const myParts = kind === 'all' ? breakdownOf(mine) : []}
    <div class="ranking-me">
      <span class="ranking-me-place" title={tiedLabel(mine)} aria-label={tiedLabel(mine)}>{mine.place ? formatPlace(mine, true) : '—'}</span>
      <span class="ranking-me-who">
        {#if session.state.user?.id}<a class="ranking-name-link" href={historyHref(session.state.user.id)}><strong>{t('ranking.me.label')}</strong></a>{:else}<strong>{t('ranking.me.label')}</strong>{/if}
        {#if mine.hidden}
          <small>{t('ranking.me.hidden')} · <a href={localize('/account')}>{t('ranking.me.manage')}</a></small>
        {:else if !mine.place}
          <small>{t('ranking.me.unranked')}</small>
        {/if}
        {#if myParts.length}
          <span class="ranking-breakdown">
            {#each myParts as part, i (part.key)}{#if i > 0}<span class="breakdown-sep" aria-hidden="true">·</span>{/if}{#if session.state.user?.id}<a class="ranking-breakdown-link" href={historyHref(session.state.user.id, part.key)}>{t(`ranking.kind.${part.key}`)} {number(part.count)}</a>{:else}<span>{t(`ranking.kind.${part.key}`)} {number(part.count)}</span>{/if}{/each}
          </span>
        {/if}
      </span>
      {#if session.state.user?.id}<a class="quiet-link ranking-history" href={historyHref(session.state.user.id)}>{t('nav.history')} ↗</a>{/if}
      <span class="ranking-total" class:streak-total={kind === 'streak' && mine.total > 0}>{#if kind === 'streak' && mine.total > 0}<span aria-hidden="true">🔥</span> {/if}{formatTotal(mine.total, kind)}</span>
    </div>
  {/if}

  {#if error}<div class="error-message" role="alert">{error}<button onclick={() => load(kind)}>{t('common.retry')}</button></div>{/if}
  {#if loading && !items.length}<p class="find-count" role="status">{t('history.loading')}</p>
  {:else if !items.length}<div class="empty"><span class="empty-mark">∅</span><h2>{t('ranking.empty')}</h2></div>
  {:else}
    <ol class="ranking-list">
      {#each items as row, i (row.user ?? `${row.place}-${i}`)}
        {@const rowParts = kind === 'all' ? breakdownOf(row) : []}
        <li class:mine={row.user && row.user === session.state.user?.id} class:podium={row.place <= 3} data-place={row.place <= 3 ? row.place : undefined}>
          <span class="ranking-place" class:tied={row.tied} title={tiedLabel(row)} aria-label={tiedLabel(row)}>{formatPlace(row)}</span>
          <span class="avatar ranking-avatar" class:unnamed={row.anonymous} aria-hidden="true">{#if row.image}<img src={row.image} alt="" loading="lazy" referrerpolicy="no-referrer" />{:else}{row.anonymous ? '?' : initial(row.name)}{/if}</span>
          <span class="ranking-who">
            {#if row.anonymous}
              <span class="ranking-name-row">{#if row.user}<a class="ranking-name-link" href={historyHref(row.user)}>{t('ranking.anonymous')}</a>{:else}<span>{t('ranking.anonymous')}</span>{/if}{#if kind !== 'streak' && row.streak > 0}<span class="ranking-streak" title={t('ranking.streak', { count: row.streak })} aria-label={t('ranking.streak', { count: row.streak })}><span aria-hidden="true">🔥</span><span>{number(row.streak)}</span></span>{/if}</span>
              {#if row.name}<small>{row.name}</small>{/if}
            {:else}
              <span class="ranking-name-row">
                {#if row.user}<a class="ranking-name-link" href={historyHref(row.user)}>{row.name}</a>{:else}<span>{row.name}</span>{/if}
                {#if row.badge}<span class="ranking-badge"><AwardBadgeIcon badge={row.badge} size={14} /><span>{t(`awards.badge.${row.badge}`)}</span></span>{/if}
                {#if kind !== 'streak' && row.streak > 0}<span class="ranking-streak" title={t('ranking.streak', { count: row.streak })} aria-label={t('ranking.streak', { count: row.streak })}><span aria-hidden="true">🔥</span><span>{number(row.streak)}</span></span>{/if}
              </span>
            {/if}
            {#if rowParts.length}
              <span class="ranking-breakdown">
                {#each rowParts as part, i (part.key)}{#if i > 0}<span class="breakdown-sep" aria-hidden="true">·</span>{/if}{#if row.user}<a class="ranking-breakdown-link" href={historyHref(row.user, part.key)}>{t(`ranking.kind.${part.key}`)} {number(part.count)}</a>{:else}<span>{t(`ranking.kind.${part.key}`)} {number(part.count)}</span>{/if}{/each}
              </span>
            {/if}
          </span>
          <span class="ranking-end">
            {#if row.user}<a class="quiet-link ranking-history" href={historyHref(row.user)}>{t('nav.history')} ↗</a>{/if}
            <span class="ranking-total" class:streak-total={kind === 'streak'}>{#if kind === 'streak'}<span aria-hidden="true">🔥</span> {/if}{formatTotal(row.total, kind)}</span>
          </span>
        </li>
      {/each}
    </ol>
  {/if}
</section>

<style>
  .ranking { max-width: calc(820px + 8.8vw); margin: auto; padding-bottom: 48px; }
  .ranking-head h1 { font-size: 28px; font-weight: 500; letter-spacing: -.6px; margin: 6px 0 6px; }
  .ranking-hint { font-size: 12px; line-height: 1.5; color: var(--muted); margin-bottom: 14px; }
  .ranking-tabs { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 16px; }
  .ranking-tabs button { font-size: 12px; padding: 6px 12px; border-radius: 999px; border: 1px solid var(--line); background: var(--surface); color: var(--muted); cursor: pointer; }
  .ranking-tabs button.active { border-color: var(--accent); background: var(--accent-light); color: var(--accent); font-weight: 500; }
  .ranking-me { display: flex; align-items: center; gap: 14px; padding: 12px 14px; margin-bottom: 14px; border: 1px solid var(--accent-light); border-radius: 10px; background: var(--accent-hover); font-size: 13px; }
  .ranking-me-place { flex: 0 0 auto; min-width: 38px; text-align: right; white-space: nowrap; font-variant-numeric: tabular-nums; font-weight: 600; color: var(--accent); font-size: 15px; }
  .ranking-me-who { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 2px; }
  .ranking-me-who small { font-size: 11px; color: var(--muted); }
  .ranking-me-who small a { color: var(--accent); text-decoration: none; }
  .ranking-list { list-style: none; margin: 0; padding: 0; border-top: 1px solid var(--line); display: grid; grid-template-columns: minmax(34px, auto) auto minmax(0, 1fr) auto; }
  .ranking-list li { display: grid; grid-column: 1 / -1; grid-template-columns: subgrid; align-items: center; column-gap: 14px; padding: 12px 8px; border-bottom: 1px solid var(--line); font-size: 13px; }
  .ranking-list li.mine { background: var(--accent-hover); }
  .ranking-place { text-align: right; white-space: nowrap; font-variant-numeric: tabular-nums; color: var(--muted); font-size: 13px; }
  .ranking-end { display: inline-flex; align-items: center; justify-content: flex-end; gap: 14px; }
  .podium[data-place='1'] { --medal: light-dark(#b07d12, #f2c94c); }
  .podium[data-place='2'] { --medal: light-dark(#64748b, #cbd5e1); }
  .podium[data-place='3'] { --medal: light-dark(#a45a2a, #e09662); }
  .podium .ranking-place { color: var(--medal, var(--ink)); font-weight: 600; font-size: 15px; }
  .ranking-avatar.unnamed { background: var(--surface-badge); color: var(--muted); }
  .podium .ranking-avatar { box-shadow: 0 0 0 2px var(--medal, var(--accent-light)); }
  .ranking-who { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 3px; }
  .ranking-who > :not(.ranking-breakdown) { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .ranking-breakdown { display: flex; flex-wrap: wrap; align-items: baseline; gap: 2px 6px; font-size: 11px; line-height: 1.35; color: var(--muted); font-variant-numeric: tabular-nums; }
  .ranking-breakdown-link { color: inherit; text-decoration: none; }
  .ranking-breakdown-link:hover { color: var(--accent); text-decoration: underline; text-underline-offset: 2px; }
  .breakdown-sep { opacity: .55; }
  .ranking-name-row { display: inline-flex; align-items: center; flex-wrap: wrap; gap: 6px 8px; min-width: 0; }
  .ranking-name-link { color: inherit; text-decoration: none; }
  .ranking-name-link:hover { text-decoration: underline; text-underline-offset: 2px; }
  .ranking-badge { display: inline-flex; align-items: center; gap: 5px; font-size: 10px; padding: 2px 7px 2px 4px; border-radius: 999px; border: 1px solid var(--accent-light); background: var(--accent-hover); color: var(--accent); font-weight: 500; white-space: nowrap; flex-shrink: 0; }
  .ranking-streak { display: inline-flex; align-items: center; gap: 3px; font-size: 10px; font-weight: 700; font-variant-numeric: tabular-nums; padding: 2px 7px; border-radius: 999px; background: color-mix(in srgb, #e07020 14%, transparent); color: light-dark(#c45100, #f5a25d); border: 1px solid color-mix(in srgb, #e07020 35%, transparent); white-space: nowrap; flex-shrink: 0; }
  .ranking-who small { font-size: 10px; color: var(--muted); font-family: ui-monospace, SFMono-Regular, Consolas, monospace; }
  .ranking-history { font-size: 11px; white-space: nowrap; }
  .ranking-total { flex: 0 0 auto; font-variant-numeric: tabular-nums; font-weight: 500; }
  .ranking-total.streak-total { color: light-dark(#c45100, #f5a25d); }
  @media (max-width: 700px) { .ranking-history { display: none; } .ranking-list li { column-gap: 10px; } }
</style>
