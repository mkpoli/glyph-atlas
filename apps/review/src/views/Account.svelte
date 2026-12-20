<script>
  import { onMount, tick } from 'svelte'
  import { goto } from '$app/navigation'
  import { addPasskey, authClient, deviceName, passkeys } from '../lib/auth.js'
  import { useSession } from '../lib/session.svelte.js'
  import { isPaused } from '../lib/busy.svelte.js'
  import { availableTimezones, browserTimezone, loadPreferences, preferences, savePreferences } from '../lib/preferences.svelte.js'
  import { number } from '../lib/client.js'
  import { t, formatDateTime, localize } from '../lib/i18n.svelte.js'
  import ProviderIcon from '$components/ProviderIcon.svelte'
  import AwardBadgeIcon from '$components/AwardBadgeIcon.svelte'
  import DailyTasksCard from '$components/DailyTasksCard.svelte'
  import SignIn from '$components/SignIn.svelte'
  import Switch from '$components/Switch.svelte'
  const session = useSession()
  const NAMES = { github: 'GitHub', google: 'Google', discord: 'Discord', line: 'LINE', kakao: 'Kakao' }
  let name = $state(''), renaming = $state(false), nameInput = $state(null), accounts = $state([]), keys = $state([]), sessions = $state([]), current = $state('')
  let connected = $state({}), standing = $state(null), awards = $state([]), level = $state(null), proposedDocs = $state([]), loaded = $state(false), busy = $state(''), error = $state(''), notice = $state(''), canPasskey = $state(false), email = $state('')
  const user = $derived(session.state.user)
  const prefs = $derived(preferences())
  const timezones = availableTimezones()
  const detectedTimezone = $derived(browserTimezone())
  const PREF_TOGGLES = [
    ['gamification_ui', 'gamificationUi'],
    ['public_ranking', 'publicRanking'],
    ['public_badges', 'publicBadges'],
    ['notify_awards', 'notifyAwards'],
    ['notify_work', 'notifyWork'],
    ['notify_toasts', 'notifyToasts'],
    ['email_digest', 'emailDigest'],
  ]
  const linked = $derived(new Set(accounts.map(account => account.providerId)))
  // An account keeps one way in: the last sign-in method cannot be removed. Its address takes a code.
  const methods = $derived(accounts.length + keys.length + (email && !email.endsWith('.invalid') ? 1 : 0))

  async function load() {
    const client = await authClient()
    const [mine, listed, open, now, who, rank, earned, docs] = await Promise.all([client.listAccounts(), client.passkey.listUserPasskeys(), client.listSessions(), client.getSession(),
      fetch('/api/account/connections').then(response => response.ok ? response.json() : { items: [] }).catch(() => ({ items: [] })),
      fetch('/api/ranking/me').then(response => response.ok ? response.json() : { standing: null }).catch(() => ({ standing: null })),
      fetch('/api/awards/me').then(response => response.ok ? response.json() : { items: [] }).catch(() => ({ items: [] })),
      fetch('/api/roadmap/submissions/mine').then(response => response.ok ? response.json() : { items: [] }).catch(() => ({ items: [] })),
      loadPreferences(user, true)])
    connected = Object.fromEntries(who.items.map(item => [item.provider, item]))
    standing = rank.standing ?? null
    awards = earned.items ?? []
    level = earned.level ?? null
    proposedDocs = docs.items ?? []
    accounts = (mine.data ?? []).filter(account => account.providerId !== 'credential')
    keys = listed.data ?? []
    sessions = (open.data ?? []).sort((a, b) => (b.updatedAt > a.updatedAt ? 1 : -1))
    current = now.data?.session?.token ?? ''
    email = now.data?.user?.email ?? ''
    loaded = true
  }
  async function act(key, work, done = '') {
    busy = key; error = ''; notice = ''
    try {
      const result = await work(await authClient())
      if (result?.error) throw result.error
      notice = done
      await load()
    } catch (failure) { if (failure?.code !== 'AUTH_CANCELLED') error = failure?.message || t('signIn.error.other') }
    finally { busy = '' }
  }
  // A picture: the initial, an account elsewhere, Gravatar, or an upload cropped to a square here.
  const UPLOAD_MAX = 256 * 1024
  let pictureInput = $state()
  async function picture(source, bytes = null) {
    busy = 'picture'; error = ''; notice = ''
    try {
      const response = await fetch('/api/account/avatar?source=' + source, { method: 'POST',
        headers: { 'content-type': bytes ? bytes.type : 'application/json' }, body: bytes ?? '{}' })
      const value = await response.json()
      if (!response.ok) throw new Error(isPaused(response, value) ? t('client.paused')
        : source === 'gravatar' && response.status === 404 ? t('account.picture.noGravatar') : value.detail)
      await session.refresh()
      notice = t('account.picture.saved')
    } catch (failure) { error = failure.message || t('signIn.error.other') } finally { busy = '' }
  }
  async function encodeCanvas(canvas, type, quality) {
    if (typeof canvas.convertToBlob === 'function') return canvas.convertToBlob({ type, quality })
    return new Promise((resolve, reject) => canvas.toBlob(blob => blob ? resolve(blob) : reject(new Error(t('account.picture.unreadable'))), type, quality))
  }
  async function upload(event) {
    const file = event.currentTarget.files?.[0]
    event.currentTarget.value = ''
    if (!file) return
    let bitmap
    try {
      bitmap = await createImageBitmap(file)
      const side = Math.min(bitmap.width, bitmap.height), size = Math.min(256, side)
      const canvas = typeof OffscreenCanvas === 'function' ? new OffscreenCanvas(size, size) : Object.assign(document.createElement('canvas'), { width: size, height: size })
      canvas.getContext('2d').drawImage(bitmap, (bitmap.width - side) / 2, (bitmap.height - side) / 2, side, side, 0, 0, size, size)
      // Prefer WebP; Safari/WebKit lacks WebP canvas encoding and falls back to PNG, so use PNG when it fits or JPEG otherwise.
      let blob = await encodeCanvas(canvas, 'image/webp', 0.86)
      if (!['image/webp', 'image/png', 'image/jpeg'].includes(blob.type) || blob.size > UPLOAD_MAX) {
        blob = await encodeCanvas(canvas, 'image/jpeg', 0.86)
      }
      if (!['image/webp', 'image/png', 'image/jpeg'].includes(blob.type)) throw new Error(t('account.picture.unreadable'))
      await picture('upload', blob)
    } catch (failure) { error = failure.message || t('account.picture.unreadable') }
    finally { bitmap?.close() }
  }
  const pictured = $derived(session.state.providers.filter(provider => linked.has(provider) && (provider === 'github' || connected[provider]?.image?.startsWith('https://'))))
  const pictureFrom = $derived(!session.state.user?.image ? 'initial' : session.state.user.image.startsWith('/api/avatars/') ? 'upload'
    : session.state.user.image.includes('gravatar.com') ? 'gravatar' : session.state.user.image.includes('avatars.githubusercontent.com') ? 'github'
    : pictured.find(provider => connected[provider]?.image === session.state.user.image) ?? 'other')
  function startRename() {
    name = user?.name ?? ''
    renaming = true
    tick().then(() => { nameInput?.focus(); nameInput?.select() })
  }
  function cancelRename() {
    renaming = false
    name = user?.name ?? ''
  }
  const rename = async event => {
    event.preventDefault()
    await act('name', async client => { const r = await client.updateUser({ name: name.trim() }); await session.refresh(); return r }, t('account.name.saved'))
    if (!error) renaming = false
  }
  const link = provider => act(provider, client => client.linkSocial({ provider, callbackURL: location.pathname }))
  const unlink = provider => act(provider, client => client.unlinkAccount({ accountId: accounts.find(account => account.providerId === provider).id }))
  const addKey = () => act('add', client => addPasskey(client), t('account.passkeys.added'))
  const dropKey = id => act(id, client => client.passkey.deletePasskey({ id }))
  const revoke = token => act(token, client => client.revokeSession({ token }))
  const revokeOthers = () => act('others', client => client.revokeOtherSessions())
  async function updatePref(key, value) {
    busy = `pref:${key}`; error = ''; notice = ''
    try {
      await savePreferences(user, { [key]: value })
      notice = t('account.preferences.saved')
    } catch (failure) { error = failure?.message || t('signIn.error.other') }
    finally { busy = '' }
  }
  async function signOut() {
    error = ''; notice = ''
    try { await session.signOut() } catch (failure) { error = failure.message; return }
    goto(localize('/'))
  }
  // A browser and its system, read from the session's user agent, which is all a session records of its device.
  const device = agent => deviceName(agent ?? '') || t('account.sessions.unknown')
  const when = at => { try { return formatDateTime(at) } catch { return String(at) } }
  $effect(() => { if (user && !user.anonymous) name = user.name })
  onMount(async () => {
    canPasskey = (await passkeys()).supported
    if (user && !user.anonymous) await load().catch(failure => error = failure.message)
  })
</script>

<section class="account">
  {#if !user || user.anonymous}
    <div class="account-card account-guest"><SignIn done={() => { load(); }} /></div>
  {:else}
    <header class="account-head">
      <span class="avatar large" aria-hidden="true">{#if session.state.user.image}<img src={session.state.user.image} alt="" />{:else}{user.name.slice(0, 1).toUpperCase()}{/if}</span>
      <div>
        <p class="overline">{t('account.overline')}</p>
        {#if renaming}
          <form class="account-inline-rename" onsubmit={rename}>
            <input bind:this={nameInput} bind:value={name} maxlength="64" aria-label={t('account.name.title')} onkeydown={e => { if (e.key === 'Escape') cancelRename() }} />
            <button type="submit" class="primary" disabled={busy === 'name' || !name.trim() || name.trim() === user.name}>{t('account.name.save')}</button>
            <button type="button" class="quiet-link" disabled={busy === 'name'} onclick={cancelRename}>{t('common.cancel')}</button>
          </form>
        {:else}
          <div class="account-name-row">
            <h1>{user.name}</h1>
            <button type="button" class="quiet-link account-rename-btn" onclick={startRename}>{t('account.name.rename')}</button>
          </div>
        {/if}
        {#if email && !email.endsWith('.invalid')}<p class="account-email">{email}</p>{/if}
      </div>
      <button class="account-sign-out" onclick={signOut}>{t('account.signOut')}</button>
    </header>
    {#if error}<p class="error-message" role="alert">{error}</p>{/if}
    {#if notice}<p class="replaced-note" role="status">{notice}</p>{/if}
    {#if !loaded}<div class="account-card"><div class="account-loading shimmer"></div></div>{:else}

    <DailyTasksCard />

    {#if prefs.gamification_ui && standing && standing.all_total > 0}
      <div class="account-card account-standing">
        <div class="account-card-head">
          <h2>{t('account.standing.title')}</h2>
          <span class="standing-links">
            <a class="quiet-link" href={localize('/history') + '?user=' + encodeURIComponent(user.id)}>{t('nav.history')} ↗</a>
            <a class="quiet-link" href={localize('/ranking')}>{t('ranking.strip.all')} ↗</a>
          </span>
        </div>
        <div class="standing-summary">
          <span class="standing-place" title={standing.tied ? t('ranking.place.tied', { place: number(standing.place) }) : undefined} aria-label={standing.tied ? t('ranking.place.tied', { place: number(standing.place) }) : undefined}>{standing.place ? (standing.tied ? `=#${number(standing.place)}` : `#${number(standing.place)}`) : '—'}</span>
          <span class="standing-total">{t('ranking.total', { count: standing.all_total })}</span>
          {#if standing.hidden}<span class="standing-hidden">{t('ranking.me.hidden')}</span>{/if}
        </div>
        <dl class="standing-breakdown">
          {#if standing.reviews > 0}<div><dt>{t('ranking.kind.reviews')}</dt><dd><a class="standing-breakdown-link" href={localize('/history') + '?user=' + encodeURIComponent(user.id)}>{number(standing.reviews)}</a></dd></div>{/if}
          {#if standing.written_forms > 0}<div><dt>{t('ranking.kind.written_forms')}</dt><dd><a class="standing-breakdown-link" href={localize('/history') + '?user=' + encodeURIComponent(user.id) + '&kind=written_forms'}>{number(standing.written_forms)}</a></dd></div>{/if}
          {#if standing.form_decisions > 0}<div><dt>{t('ranking.kind.form_decisions')}</dt><dd><a class="standing-breakdown-link" href={localize('/history') + '?user=' + encodeURIComponent(user.id) + '&kind=form_decisions'}>{number(standing.form_decisions)}</a></dd></div>{/if}
          {#if standing.claims > 0}<div><dt>{t('ranking.kind.claims')}</dt><dd><a class="standing-breakdown-link" href={localize('/history') + '?user=' + encodeURIComponent(user.id) + '&kind=claims'}>{number(standing.claims)}</a></dd></div>{/if}
          {#if standing.rulings > 0}<div><dt>{t('ranking.kind.rulings')}</dt><dd><a class="standing-breakdown-link" href={localize('/history') + '?user=' + encodeURIComponent(user.id) + '&kind=rulings'}>{number(standing.rulings)}</a></dd></div>{/if}
          {#if standing.documents > 0}<div><dt>{t('ranking.kind.documents')}</dt><dd><a class="standing-breakdown-link" href={localize('/history') + '?user=' + encodeURIComponent(user.id) + '&kind=documents'}>{number(standing.documents)}</a></dd></div>{/if}
          {#if standing.collations > 0}<div><dt>{t('ranking.kind.collations')}</dt><dd><a class="standing-breakdown-link" href={localize('/history') + '?user=' + encodeURIComponent(user.id) + '&kind=collations'}>{number(standing.collations)}</a></dd></div>{/if}
        </dl>
      </div>
    {/if}

    {#if prefs.gamification_ui && awards.length > 0}
      <div class="account-card account-awards">
        <div class="account-card-head">
          <h2>{t('awards.title')}</h2>
          <span class="awards-count">{#if level}{t('awards.level', { level: number(level.level), points: number(level.points) })} · {/if}{number(awards.length)}</span>
        </div>
        {#if level}
          <div class="level-bar" role="progressbar" aria-valuenow={level.points} aria-valuemin={level.current_level_points} aria-valuemax={level.next_level_points} aria-label={t('awards.level', { level: number(level.level), points: number(level.points) })}>
            <div class="level-fill" style:width={`${Math.round(level.progress * 100)}%`}></div>
          </div>
          <p class="level-hint">{t('awards.nextLevel', { remaining: number(Math.max(0, level.next_level_points - level.points)), next: number(level.level + 1) })}</p>
        {/if}
        <ul class="awards-grid">
          {#each awards as item (item.badge)}
            {@const pinned = prefs.featured_badge === item.badge}
            <li class="award-pill" class:pinned data-category={item.category}>
              <AwardBadgeIcon badge={item.badge} size={30} />
              <div class="award-meta">
                <span class="award-name">{t(`awards.badge.${item.badge}`)}</span>
                <small class="award-date">{item.retro ? t('awards.retro') : when(item.at)}</small>
              </div>
              <button
                type="button"
                class="quiet-link award-pin"
                aria-pressed={pinned}
                disabled={busy === 'pref:featured_badge'}
                onclick={() => updatePref('featured_badge', pinned ? null : item.badge)}
              >{pinned ? t('awards.pinned') : t('awards.pin')}</button>
            </li>
          {/each}
        </ul>
      </div>
    {/if}

    {#if proposedDocs.length > 0}
      <div class="account-card account-docs">
        <div class="account-card-head">
          <h2>{t('account.documents.title')}</h2>
          <a class="quiet-link" href={localize('/roadmap#propose')}>{t('account.documents.propose')} ↗</a>
        </div>
        <ul class="account-list">
          {#each proposedDocs as doc (doc.id)}
            <li>
              <a href={doc.source_url ?? doc.manifest_url} rel="noopener" target="_blank">{doc.title} ↗</a>
              <span class="account-meta">{doc.holder ? `${doc.holder} · ` : ''}{t(`roadmap.status.${doc.status}`)}</span>
            </li>
          {/each}
        </ul>
      </div>
    {/if}

    <div class="account-card">
      <h2>{t('account.picture.title')}</h2>
      <p class="account-hint">{t('account.picture.hint')}</p>
      <div class="picture-choices">
        <span class="avatar large" aria-hidden="true">{#if session.state.user.image}<img src={session.state.user.image} alt="" referrerpolicy="no-referrer" />{:else}{[...user.name][0]?.toUpperCase()}{/if}</span>
        <div class="picture-options" role="group" aria-label={t('account.picture.title')}>
          <button aria-pressed={pictureFrom === 'initial'} disabled={busy === 'picture'} onclick={() => picture('initial')}>{t('account.picture.initial')}</button>
          {#each pictured as provider (provider)}<button aria-pressed={pictureFrom === provider} disabled={busy === 'picture'} onclick={() => picture(provider)}>{NAMES[provider]}</button>{/each}
          {#if email && !email.endsWith('.invalid')}<button aria-pressed={pictureFrom === 'gravatar'} disabled={busy === 'picture'} onclick={() => picture('gravatar')}>Gravatar</button>{/if}
          <button aria-pressed={pictureFrom === 'upload'} disabled={busy === 'picture'} onclick={() => pictureInput.click()}>{t('account.picture.upload')}</button>
          <input class="visually-hidden" type="file" accept="image/*" bind:this={pictureInput} onchange={upload} tabindex="-1" aria-hidden="true" />
        </div>
      </div>
    </div>

    <div class="account-card">
      <h2>{t('account.name.title')}</h2>
      <p class="account-hint">{t('account.name.hint')}</p>
      <form class="account-row-form" onsubmit={rename}>
        <input bind:value={name} maxlength="64" aria-label={t('account.name.title')} />
        <button class="primary" disabled={busy === 'name' || !name.trim() || name.trim() === user.name}>{t('account.name.save')}</button>
      </form>
    </div>

    <div class="account-card">
      <h2>{t('account.preferences.title')}</h2>
      <ul class="account-list pref-list">
        {#each PREF_TOGGLES as [key, label] (key)}
          <li>
            <span id={`pref-label-${key}`}>{t(`account.preferences.${label}`)}</span>
            <Switch
              checked={Boolean(prefs[key])}
              aria-labelledby={`pref-label-${key}`}
              disabled={busy === `pref:${key}`}
              onchange={value => updatePref(key, value)}
            />
          </li>
        {/each}
        <li class="pref-tz-row">
          <label for="pref-timezone">{t('account.preferences.timezone')}</label>
          <div class="pref-tz-controls">
            <select
              id="pref-timezone"
              value={prefs.timezone}
              disabled={busy === 'pref:timezone'}
              onchange={event => updatePref('timezone', event.currentTarget.value)}
            >
              {#if !timezones.includes(prefs.timezone)}<option value={prefs.timezone}>{prefs.timezone}</option>{/if}
              {#each timezones as tz (tz)}<option value={tz}>{tz}</option>{/each}
            </select>
            {#if detectedTimezone && detectedTimezone !== prefs.timezone}
              <button type="button" class="quiet-link" disabled={busy === 'pref:timezone'} onclick={() => updatePref('timezone', detectedTimezone)}>
                {t('account.preferences.useBrowserTimezone', { timezone: detectedTimezone })}
              </button>
            {/if}
          </div>
        </li>
      </ul>
    </div>

    <div class="account-card">
      <h2>{t('account.methods.title')}</h2>
      <ul class="account-list">
        {#if email && !email.endsWith('.invalid')}<li><span class="method-icon"><svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.7"><rect x="3" y="5" width="18" height="14" rx="2"/><path d="m4 7 8 6 8-6"/></svg></span><span>{t('account.methods.email')}<small>{email}</small></span></li>{/if}
        {#each session.state.providers as provider (provider)}
          {@const who = connected[provider]}
          <li><span class="method-icon"><ProviderIcon name={provider} /></span>
            <span>{NAMES[provider]}{#if linked.has(provider)}<small>{[who?.handle ? '@' + who.handle : null, who?.name, who?.email].filter(Boolean).join(' · ') || t('account.methods.connected')}{who ? ' · ' + t('account.methods.since', { date: when(who.connected) }) : ''}</small>{/if}</span>
            {#if who?.image}<img class="method-avatar" src={who.image} alt="" referrerpolicy="no-referrer" />{/if}
            {#if linked.has(provider)}<button class="quiet-link" disabled={methods < 2 || busy === provider} onclick={() => unlink(provider)}>{t('account.methods.unlink')}</button>
            {:else}<button disabled={busy === provider} onclick={() => link(provider)}>{t('account.methods.link')}</button>{/if}</li>
        {/each}
      </ul>
    </div>

    <div class="account-card">
      <div class="account-card-head"><h2>{t('account.passkeys.title')}</h2>{#if canPasskey}<button disabled={busy === 'add'} onclick={addKey}>{t('account.passkeys.add')}</button>{/if}</div>
      <p class="account-hint">{t('account.passkeys.hint')}</p>
      {#if keys.length}
        <ul class="account-list">
          {#each keys as key (key.id)}
            <li><span class="method-icon"><ProviderIcon name="passkey" /></span><span>{key.name || t('account.passkeys.unnamed')}<small>{t('account.passkeys.created', { date: when(key.createdAt) })}{key.backedUp ? ' · ' + t('account.passkeys.synced') : ''}</small></span>
              <button class="quiet-link" disabled={busy === key.id} onclick={() => dropKey(key.id)}>{t('account.remove')}</button></li>
          {/each}
        </ul>
      {/if}
    </div>

    <div class="account-card">
      <div class="account-card-head"><h2>{t('account.sessions.title')}</h2>{#if sessions.length > 1}<button class="quiet-link" disabled={busy === 'others'} onclick={revokeOthers}>{t('account.sessions.revokeOthers')}</button>{/if}</div>
      <ul class="account-list">
        {#each sessions as open (open.id)}
          <li><span class="session-dot" class:here={open.token === current}></span><span>{device(open.userAgent)}<small>{open.token === current ? t('account.sessions.here') : t('account.sessions.active', { date: when(open.updatedAt) })}</small></span>
            {#if open.token !== current}<button class="quiet-link" disabled={busy === open.token} onclick={() => revoke(open.token)}>{t('account.sessions.revoke')}</button>{/if}</li>
        {/each}
      </ul>
    </div>
    {/if}
  {/if}
</section>

<style>
  .account { max-width: 680px; margin: auto; padding: 40px 20px 60px; display: grid; gap: 16px; }
  .account-head { display: flex; align-items: center; gap: 18px; margin-bottom: 10px; }
  .account-head h1 { font-size: 28px; font-weight: 500; letter-spacing: -.6px; margin-top: 4px; }
  .account-email { font-size: 12px; color: var(--muted); margin-top: 4px; }
  .account-sign-out { margin-left: auto; font-size: 12px; white-space: nowrap; }
  .account-head > div { min-width: 0; flex: 1; }
  .account-head h1 { overflow-wrap: anywhere; }
  .account-name-row { display: flex; align-items: baseline; flex-wrap: wrap; gap: 6px 12px; }
  .account-rename-btn { font-size: 12px; white-space: nowrap; }
  .account-inline-rename { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; margin-top: 6px; }
  .account-inline-rename input { min-width: 0; flex: 1 1 160px; max-width: 260px; font-size: 15px; padding: 6px 10px; }
  .account-inline-rename .primary { gap: 0; padding: 7px 14px; font-size: 12px; }
  @media (max-width: 700px) { .account-head { gap: 14px; } .account-head h1 { font-size: 22px; } .avatar.large { width: 44px; height: 44px; } }
  .account-card { background: var(--surface); border: 1px solid var(--line); border-radius: 12px; padding: 22px 24px; }
  .account-guest { max-width: 440px; width: 100%; margin: 20px auto; padding: 34px 32px 26px; }
  .account-card h2 { font-size: 15px; font-weight: 600; }
  .account-card-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
  .standing-links { display: inline-flex; align-items: center; gap: 14px; }
  .standing-breakdown-link { color: inherit; text-decoration: none; }
  .standing-breakdown-link:hover { color: var(--accent); text-decoration: underline; text-underline-offset: 2px; }
  .account-card-head button { font-size: 12px; padding: 8px 12px; }
  .account-hint { font-size: 12px; line-height: 1.5; color: var(--muted); margin: 6px 0 14px; }
  .account-row-form { display: flex; gap: 8px; }
  .account-row-form input { flex: 1; font-size: 14px; padding: 10px 12px; }
  .account-row-form .primary { gap: 0; padding: 10px 16px; }
  .account-list { list-style: none; margin: 12px 0 0; padding: 0; }
  .account-list li { display: flex; align-items: center; gap: 12px; padding: 12px 0; border-top: 1px solid var(--line); font-size: 13px; }
  .account-list li:first-child { border-top: 0; }
  .account-list li > span:nth-child(2) { flex: 1; display: flex; flex-direction: column; gap: 2px; min-width: 0; }
  .account-list small { font-size: 11px; color: var(--muted); overflow: hidden; text-overflow: ellipsis; }
  .account-list button:not(.quiet-link):not([role='switch']) { font-size: 12px; padding: 7px 12px; }
  .method-avatar { width: 26px; height: 26px; border-radius: 50%; object-fit: cover; flex-shrink: 0; }
  .method-icon { width: 18px; display: grid; place-items: center; flex-shrink: 0; }
  .picture-choices { display: flex; align-items: center; gap: 18px; }
  .picture-options { display: flex; flex-wrap: wrap; gap: 6px; }
  .picture-options button { font-size: 12px; padding: 8px 12px; }
  .picture-options button[aria-pressed='true'] { border-color: var(--accent); color: var(--accent); background: var(--accent-light); }
  .account-loading { height: 220px; border-radius: 8px; }
  .session-dot { width: 8px; height: 8px; margin: 0 5px; border-radius: 50%; background: var(--line-strong); flex-shrink: 0; }
  .session-dot.here { background: var(--good); box-shadow: 0 0 0 4px var(--good-light); }
  .pref-list li { justify-content: space-between; }
  .pref-list li > span:first-child, .pref-list li > label { flex: 1; min-width: 0; }
  .pref-tz-row { flex-wrap: wrap; gap: 8px 12px; }
  .pref-tz-controls { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
  .pref-tz-controls select { font-size: 12px; padding: 6px 10px; border: 1px solid var(--line-strong); border-radius: 8px; background: var(--surface); color: var(--ink); max-width: 240px; }
  .standing-summary { display: flex; align-items: baseline; gap: 12px; flex-wrap: wrap; margin-top: 12px; }
  .standing-place { font-size: 24px; font-weight: 600; font-variant-numeric: tabular-nums; color: var(--accent); }
  .standing-total { font-size: 14px; font-weight: 500; font-variant-numeric: tabular-nums; }
  .standing-hidden { font-size: 11px; color: var(--muted); }
  .standing-breakdown { display: flex; flex-wrap: wrap; gap: 10px 18px; margin: 14px 0 0; padding-top: 12px; border-top: 1px solid var(--line); }
  .standing-breakdown div { display: flex; align-items: baseline; gap: 6px; font-size: 12px; }
  .standing-breakdown dt { color: var(--muted); }
  .standing-breakdown dd { margin: 0; font-variant-numeric: tabular-nums; font-weight: 500; }
  .awards-count { font-size: 12px; color: var(--muted); font-variant-numeric: tabular-nums; }
  .level-bar { height: 6px; border-radius: 999px; background: var(--surface-badge); overflow: hidden; margin-top: 10px; }
  .level-fill { height: 100%; background: var(--accent); border-radius: 999px; }
  .level-hint { font-size: 11px; color: var(--muted); margin: 5px 0 0; font-variant-numeric: tabular-nums; }
  .awards-grid { list-style: none; margin: 12px 0 0; padding: 0; display: grid; grid-template-columns: repeat(auto-fill, minmax(220px, 1fr)); gap: 8px; }
  .award-pill { display: flex; align-items: center; gap: 10px; padding: 10px 12px; border-radius: 10px; border: 1px solid var(--line); background: var(--paper); }
  .award-pill[data-category='special'], .award-pill[data-category='exclusive'] { border-color: var(--accent-light); background: var(--accent-hover); }
  .award-pill.pinned { border-color: var(--accent); }
  .award-meta { display: flex; flex-direction: column; gap: 2px; min-width: 0; flex: 1; }
  .award-pin { font-size: 10px; padding: 3px 6px; border: 0; background: transparent; color: var(--muted); white-space: nowrap; }
  .award-pill.pinned .award-pin { color: var(--accent); font-weight: 600; }
  .award-name { font-size: 13px; font-weight: 500; color: var(--ink); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .award-date { font-size: 10px; color: var(--muted); }
</style>
