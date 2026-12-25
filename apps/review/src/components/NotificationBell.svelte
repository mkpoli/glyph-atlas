<script>
  import { afterNavigate } from '$app/navigation'
  import { formatDateTime, localize, t } from '../lib/i18n.svelte.js'
  import { number } from '../lib/client.js'
  import { preferences, savePreferences } from '../lib/preferences.svelte.js'
  import { useSession } from '../lib/session.svelte.js'
  import AwardBadgeIcon from './AwardBadgeIcon.svelte'

  let { initial = null, bootstrapping = false } = $props()
  const session = useSession()
  let open = $state(false), items = $state([]), unread = $state(0), loaded = $state(false), busy = $state(false)
  let root, trigger, fetchedKey = null, consumedInitial = null

  const user = $derived(session.state.user)
  const prefs = $derived(preferences())
  const wantAwards = $derived(Boolean(prefs.gamification_ui && prefs.notify_awards))
  const wantWork = $derived(Boolean(prefs.notify_work))
  const visible = $derived(Boolean(user && !user.anonymous && (wantAwards || wantWork)))
  const when = at => { try { return formatDateTime(at) } catch { return String(at) } }

  async function load(key) {
    try {
      const response = await fetch('/api/notifications')
      if (!response.ok || fetchedKey !== key) return
      const data = await response.json()
      items = data.items ?? []
      unread = data.unread ?? 0
      loaded = true
    } catch { /* Quietly skip when offline. */ }
  }

  $effect(() => {
    if (!session.state.ready || bootstrapping) return
    const key = visible ? `${user.id}:${wantAwards ? 1 : 0}:${wantWork ? 1 : 0}` : null
    if (!key) {
      fetchedKey = null
      if (initial) consumedInitial = initial
      items = []
      unread = 0
      open = false
      return
    }
    if (fetchedKey === key) return
    fetchedKey = key
    if (initial && initial !== consumedInitial && initial.userId === user.id && !initial.data.muted) {
      consumedInitial = initial
      items = initial.data.items ?? []
      unread = initial.data.unread ?? 0
      loaded = true
      return
    }
    load(key)
  })

  async function markSeen() {
    if (busy || unread === 0) return
    busy = true
    try {
      const response = await fetch('/api/notifications/seen', { method: 'POST', headers: { 'content-type': 'application/json' }, body: '{}' })
      if (response.ok) {
        unread = 0
        items = items.map(item => ({ ...item, unread: false }))
      }
    } catch { /* Ignore transient error. */ }
    finally { busy = false }
  }

  async function mute(field) {
    if (busy || !user) return
    busy = true
    try {
      await savePreferences(user, { [field]: false })
      if (field === 'notify_awards' && !wantWork) open = false
      if (field === 'notify_work' && !wantAwards) open = false
    } catch { /* Ignore transient error. */ }
    finally { busy = false }
  }

  function toggle() {
    open = !open
    if (open && unread > 0) markSeen()
  }

  afterNavigate(() => { open = false })
</script>

<svelte:window
  onkeydown={event => { if (open && event.key === 'Escape') { open = false; trigger?.focus() } }}
  onpointerdown={event => { if (open && root && !root.contains(event.target)) open = false }}
/>

{#if visible}
  <div class="notif-root" bind:this={root} onfocusout={event => { if (event.relatedTarget && !root.contains(event.relatedTarget)) open = false }}>
    <button
      type="button"
      bind:this={trigger}
      class="icon-button notif-button"
      aria-label={unread > 0 ? t('notifications.ariaUnread', { count: number(unread) }) : t('notifications.title')}
      aria-expanded={open}
      aria-controls="notif-popover"
      onclick={toggle}
    >
      <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
        <path d="M18 8a6 6 0 0 0-12 0c0 7-3 9-3 9h18s-3-2-3-9"/>
        <path d="M13.73 21a2 2 0 0 1-3.46 0"/>
      </svg>
      {#if unread > 0}<span class="notif-dot" aria-hidden="true">{unread > 9 ? '9+' : number(unread)}</span>{/if}
    </button>

    {#if open}
      <div id="notif-popover" class="notif-popover" role="region" aria-label={t('notifications.title')}>
        <header class="notif-head">
          <strong>{t('notifications.title')}</strong>
          {#if unread > 0}
            <button type="button" class="quiet-link" disabled={busy} onclick={markSeen}>{t('notifications.markRead')}</button>
          {/if}
        </header>

        {#if !loaded}
          <p class="notif-empty">{t('history.loading')}</p>
        {:else if !items.length}
          <p class="notif-empty">{t('notifications.empty')}</p>
        {:else}
          <ul class="notif-list">
            {#each items as item (item.id)}
              <li class:unread={item.unread}>
                {#if item.type === 'work'}
                  <a class="notif-item" href={item.crop ? localize('/crop/' + encodeURIComponent(item.crop)) : localize('/history')} onclick={() => open = false}>
                    <span class="notif-emblem work" aria-hidden="true">
                      <svg viewBox="0 0 24 24" width="17" height="17" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M20 6L9 17l-5-5"/></svg>
                    </span>
                    <div class="notif-body">
                      <span class="notif-text">{t(`notifications.work.${item.action}`, { who: item.by_anonymous || !item.by_name ? t('ranking.anonymous') : item.by_name })}</span>
                      <time class="notif-time" datetime={item.at}>{when(item.at)}</time>
                    </div>
                  </a>
                {:else}
                  <a class="notif-item" href={localize('/account')} onclick={() => open = false}>
                    {#if item.type === 'retro_summary'}
                      <div class="notif-retro-icons" aria-hidden="true">
                        {#each item.badges as badge (badge)}<AwardBadgeIcon {badge} size={22} />{/each}
                      </div>
                      <div class="notif-body">
                        <span class="notif-text">{t('notifications.retroSummary', { count: item.count })}</span>
                        <time class="notif-time" datetime={item.at}>{t('awards.retro')}</time>
                      </div>
                    {:else}
                      <AwardBadgeIcon badge={item.badge} size={26} />
                      <div class="notif-body">
                        <span class="notif-text">{t('notifications.awardEarned', { badge: t(`awards.badge.${item.badge}`) })}</span>
                        <time class="notif-time" datetime={item.at}>{when(item.at)}</time>
                      </div>
                    {/if}
                  </a>
                {/if}
              </li>
            {/each}
          </ul>
        {/if}

        <footer class="notif-foot">
          <div class="notif-mutes">
            {#if wantAwards}
              <button type="button" class="quiet-link" disabled={busy} onclick={() => mute('notify_awards')}>{t('notifications.mute')}</button>
            {/if}
            {#if wantWork}
              <button type="button" class="quiet-link" disabled={busy} onclick={() => mute('notify_work')}>{t('notifications.muteWork')}</button>
            {/if}
          </div>
          <a class="quiet-link" href={localize('/account')} onclick={() => open = false}>{t('ranking.me.manage')}</a>
        </footer>
      </div>
    {/if}
  </div>
{/if}

<style>
  .notif-root { position: relative; }
  .notif-button { position: relative; display: inline-flex; align-items: center; justify-content: center; width: 34px; height: 34px; border-radius: 50%; color: var(--muted); }
  .notif-button:hover { color: var(--ink); background: var(--surface-selected); }
  .notif-dot { position: absolute; top: 2px; right: 2px; min-width: 15px; height: 15px; padding: 0 3px; border-radius: 999px; background: var(--accent); color: var(--on-color); font-size: 9px; font-weight: 600; line-height: 15px; text-align: center; font-variant-numeric: tabular-nums; }
  .notif-popover { position: absolute; right: 0; top: 42px; z-index: 10; width: 320px; max-width: calc(100vw - 24px); background: var(--surface); border: 1px solid var(--line); border-radius: 10px; box-shadow: 0 14px 34px var(--shadow-menu); overflow: hidden; }
  .notif-head { display: flex; align-items: center; justify-content: space-between; padding: 11px 14px; border-bottom: 1px solid var(--line); font-size: 13px; }
  .notif-head button { font-size: 11px; padding: 0; border: 0; background: transparent; }
  .notif-empty { padding: 22px 14px; text-align: center; font-size: 12px; color: var(--muted); margin: 0; }
  .notif-list { list-style: none; margin: 0; padding: 0; max-height: 320px; overflow-y: auto; }
  .notif-list li { border-bottom: 1px solid var(--line); }
  .notif-list li:last-child { border-bottom: 0; }
  .notif-list li.unread { background: var(--accent-hover); }
  .notif-item { display: flex; align-items: center; gap: 10px; padding: 10px 14px; text-decoration: none; color: inherit; }
  .notif-item:hover { background: var(--surface-selected); }
  .notif-retro-icons { display: inline-flex; align-items: center; gap: 2px; flex-shrink: 0; }
  .notif-emblem { display: inline-flex; align-items: center; justify-content: center; width: 28px; height: 28px; border-radius: 8px; background: var(--accent-hover); color: var(--accent); flex-shrink: 0; }
  .notif-emblem.work { background: var(--good-light); color: var(--good); }
  .notif-body { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
  .notif-text { font-size: 12px; line-height: 1.4; color: var(--ink); }
  .notif-time { font-size: 10px; color: var(--muted); }
  .notif-foot { display: flex; align-items: center; justify-content: space-between; gap: 10px; padding: 9px 14px; border-top: 1px solid var(--line); background: var(--paper); font-size: 11px; }
  .notif-mutes { display: flex; flex-wrap: wrap; gap: 8px; }
  .notif-foot button { font-size: 11px; padding: 0; border: 0; background: transparent; color: var(--muted); }
  .notif-foot button:hover { color: var(--ink); }
  /* On a phone the list hangs from the header, which is wide enough for it. */
  @media (max-width: 700px) { .notif-root { position: static; } .notif-button { width: 44px; height: 44px; } .notif-popover { right: 12px; top: calc(100% + 4px); } }
</style>
