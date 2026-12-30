<script>
  import '../app.css'
  import '../layers.css'
  import '../drawn-forms.css'
  import '../script-colors.css'
  import ChatLinks from '../components/ChatLinks.svelte'
  import LinkMark from '../components/LinkMark.svelte'
  import { onMount, untrack } from 'svelte'
  import { afterNavigate, beforeNavigate, goto, pushState } from '$app/navigation'
  import { noteArrival, noteNavigation, rememberEditedCrop } from '$lib/keptViews.js'
  import { page } from '$app/state'
  import DatabaseStatus from '$components/DatabaseStatus.svelte'
  import CropContextTip from '$components/CropContextTip.svelte'
  import FeedbackDialog from '$components/FeedbackDialog.svelte'
  import SiteSelect from '$components/SiteSelect.svelte'
  import SponsorButton from '$components/SponsorButton.svelte'
  import NotificationBell from '$components/NotificationBell.svelte'
  import { createFeedback, provideFeedback } from '$lib/feedback.svelte.js'
  import { createInspector, provideInspector } from '$lib/inspector.svelte.js'
  import { clearCropReturn, consumeCropReturn, isBrowseReturnPath, isCropPath, isPagePath, relocalizeReturnTarget, rememberCropReturn, rememberLastBrowse, shouldClearReturn } from '$lib/cropReturn.js'
  import { advanceFrom, isReviewedItem } from '$lib/inspectQueue.js'
  import { prefetchCrop, forgetCrop } from '$lib/cropCache.js'
  import { number } from '$lib/client.js'
  import { createSession, provideSession } from '$lib/session.svelte.js'
  import { makeEarlyPress } from '$lib/earlyPress.js'
  import { favouritesSaved, hydrateFavourites, loadFavourites } from '$lib/favourites.svelte.js'
  import { hydratePreferences, loadPreferences, preferences, preferencesRevision } from '$lib/preferences.svelte.js'
  import { THEMES, setTheme, showThemeColor } from '$lib/theme.js'
  import { TYPEFACES, setTypeface } from '$lib/typeface.js'
  import { FONT_SOURCES, setFontSource } from '$lib/fontSource.js'
  import { SECONDARY_NAV_GROUPS, isSecondarySection } from '$lib/navigation.js'
  import { t, around, LOCALES, locale, localName, loadLocale, setLocale, useLocale, localize, delocalize } from '$lib/i18n.svelte.js'
  let { data, children } = $props()
  // Set from the address before anything renders, so the server and the browser draw the same words.
  // The layout also draws error pages, which have no route to carry the language.
  useLocale(untrack(() => delocalize(page.url.pathname).tag))
  // Moving to another language's address changes it for the pages that follow.
  $effect.pre(() => useLocale(delocalize(page.url.pathname).tag))
  const inspector = provideInspector(createInspector())
  const session = provideSession(createSession(untrack(() => data.account)))
  const feedback = provideFeedback(createFeedback())
  let menuButton, menuRoot, menu = $state(false), exporting = $state(false), savedNotice = $state(''), myPlace = $state(null), myTied = $state(false)
  let moreRoot, moreTrigger, morePanel, moreOpen = $state(false), morePreview = false
  let rankFetchedFor = null, bootstrappedFor = null, bootstrapping = $state(false), bootstrapNotifications = $state(null)
  const path = $derived(delocalize(page.url.pathname).path)
  // A run's page is part of Explore; a round's address is part of Quick Review.
  const section = $derived(path.startsWith('/pages') || path.startsWith('/books') || path.startsWith('/roadmap') ? '/books' : path.startsWith('/forms') || path.startsWith('/graphemes') ? '/forms' : path.startsWith('/stemma') ? '/stemma' : path.startsWith('/favourites') ? '/favourites' : path.startsWith('/review/') ? '/review' : path.startsWith('/sequence/') || path.startsWith('/flagged') ? '/' : path)
  const inMore = $derived(isSecondarySection(path))
  const isCurrentPath = target => path === target || path.startsWith(`${target}/`)
  function positionMoreFallback() {
    if (!moreTrigger || !morePanel || CSS.supports('position-area', 'block-end')) return
    const triggerRect = moreTrigger.getBoundingClientRect()
    const panelRect = morePanel.getBoundingClientRect()
    const gap = 8
    const top = triggerRect.bottom + gap + panelRect.height > window.innerHeight
      ? Math.max(gap, triggerRect.top - gap - panelRect.height)
      : triggerRect.bottom + gap
    const left = Math.min(Math.max(gap, triggerRect.left), Math.max(gap, window.innerWidth - panelRect.width - gap))
    morePanel.style.top = `${top}px`
    morePanel.style.left = `${left}px`
  }
  function onMoreToggle(event) {
    moreOpen = event.newState === 'open'
    if (moreOpen) positionMoreFallback()
    else morePreview = false
  }
  function onMoreEnter(event) {
    if (event.pointerType === 'touch' || !window.matchMedia('(hover: hover)').matches || moreOpen) return
    if (typeof morePanel?.showPopover !== 'function') return
    morePreview = true
    try { morePanel.showPopover({ source: moreTrigger }) } catch { morePanel.showPopover() }
  }
  function onMoreLeave() {
    if (morePreview && moreOpen && typeof morePanel?.hidePopover === 'function') morePanel.hidePopover()
  }
  function onMoreTriggerClick(event) {
    if (morePreview && moreOpen) {
      morePreview = false
      event.preventDefault()
    }
  }
  function onMoreFocusOut(event) {
    if (moreOpen && event.relatedTarget && !moreRoot?.contains(event.relatedTarget)) {
      morePanel?.hidePopover?.()
    }
  }
  function closeMore() {
    if (moreOpen && typeof morePanel?.hidePopover === 'function') morePanel.hidePopover()
  }
  $effect(() => {
    const root = moreRoot
    if (!root) return
    root.addEventListener('pointerenter', onMoreEnter)
    root.addEventListener('pointerleave', onMoreLeave)
    return () => {
      root.removeEventListener('pointerenter', onMoreEnter)
      root.removeEventListener('pointerleave', onMoreLeave)
    }
  })
  // A crop page is a crop opened over the collection; a crop the inspector opened takes over from it.
  // Closing it moves to the collection's address in place, and Back opens it again.
  const routed = $derived(inspector.routed)
  const shown = $derived(inspector.shown)
  const place = $derived(inspector.place)
  const { queue, index, anchor } = $derived(place)
  const step = to => to >= 0 && to < queue.length ? () => inspector.stepTo(to) : null
  // A list its view loads a page at a time goes on past its last row: stepping there asks for the next
  // page and goes on once it has come (`awaiting`, the place to go to). The page is asked for a few crops
  // before the end, so stepping seldom waits.
  const NEAR_END = 5
  // A wait ends when the reader moves to another crop; one made by saving skips reviewed crops as the save would.
  let awaiting = $state(null)
  const onward = (to, skip = false) => (skip ? null : step(to)) ?? (to === queue.length && inspector.growing
    ? () => { awaiting = { to, from: shown?.id, skip }; inspector.more() } : null)
  $effect(() => {
    if (!awaiting) return
    if (shown?.id !== awaiting.from) { awaiting = null; return }
    let to = awaiting.to
    if (awaiting.skip) while (to < queue.length && isReviewed(queue[to])) to++
    if (to < queue.length) { awaiting = null; untrack(() => inspector.stepTo(to)) }
    else if (!inspector.growing) awaiting = null
    else if (to > awaiting.to) { awaiting = { ...awaiting, to }; untrack(() => inspector.more()) }
  })
  $effect(() => { if (index >= 0 && queue.length - index <= NEAR_END) untrack(() => inspector.more()) })
  // From a crop the list does not hold, Previous returns to the one it was reached from.
  const previous = $derived(step(index >= 0 ? index - 1 : anchor))
  const next = $derived(anchor >= 0 ? onward(anchor + 1) : null)
  // A crop page's record is what its load read. Once this session writes to that crop the record is
  // stale, and handing it to the dialog again (Back, or a link to the same crop) would reopen it at
  // the old revision and have its next save refused; the dialog then reads the crop itself.
  let written = $state({}), reviewedIds = $state({})
  const isReviewed = item => isReviewedItem(item) || Boolean(reviewedIds[item.id])
  const advanceIndex = $derived(advanceFrom(queue, place, { skipReviewed: session.state.skipReviewed, isReviewed }))
  // Past the list's last row, or its last that waits for a review, saving goes on to the first of the next page.
  const advanceNext = $derived(advanceIndex >= 0 ? step(advanceIndex) : anchor >= 0 ? onward(queue.length, session.state.skipReviewed) : null)
  const initial = $derived(routed && shown?.id === routed.id && !written[routed.id] ? page.data.record : null)
  // The cut a crop page's address cites, for the crop that page shows.
  const cited = $derived(routed && shown?.id === routed.id ? page.data.cited ?? null : null)
  // The list's own row for the crop on show, drawn while its record loads.
  const preview = $derived(index >= 0 && queue[index].image ? queue[index] : null)
  // The crops either side are read ahead once this one is on show, so stepping finds them ready.
  $effect(() => {
    const near = [...new Set([queue[advanceIndex], queue[index + 1], queue[index - 1]].filter(Boolean))]
    // A moment later, so the crop on show is read first.
    const timer = setTimeout(() => { for (const item of near) prefetchCrop(item.id) }, 400)
    return () => clearTimeout(timer)
  })
  const position = $derived(index >= 0 ? `${number(index + 1)} / ${number(queue.length)}` : '')
  $effect(() => { document.documentElement.lang = locale() })
  // Load favourites, preferences, rank chip, and notifications in one bootstrap call per signed-in user.
  $effect(() => {
    if (!session.state.ready) return
    const user = session.state.user
    const uid = user?.id ?? null
    if (!uid) {
      bootstrappedFor = null
      bootstrapping = false
      rankFetchedFor = null
      myPlace = null
      myTied = false
      bootstrapNotifications = null
      loadFavourites(null)
      loadPreferences(null)
      return
    }
    if (bootstrappedFor === uid) return
    bootstrappedFor = uid
    bootstrapping = true
    const favBefore = favouritesSaved(), prefBefore = preferencesRevision()
    fetch('/api/account/bootstrap').then(r => r.ok ? r.json() : null).then(body => {
      if (bootstrappedFor !== uid) return
      if (!body) { loadFavourites(user, true); loadPreferences(user); return }
      hydrateFavourites(user, body.favourites, favBefore)
      if (user.anonymous || !body.preferences) loadPreferences(user)
      else hydratePreferences(user, body.preferences, prefBefore)
      rankFetchedFor = uid
      myPlace = body.standing?.place ?? null
      myTied = Boolean(body.standing?.tied)
      bootstrapNotifications = body.notifications ? { userId: uid, data: body.notifications } : null
    }).catch(() => {
      if (bootstrappedFor !== uid) return
      loadFavourites(user, true)
      loadPreferences(user)
    }).finally(() => {
      if (bootstrappedFor === uid) bootstrapping = false
    })
  })
  $effect(() => {
    if (!session.state.ready || bootstrapping) return
    const uid = session.state.user?.id ?? null
    if (!uid || !preferences().gamification_ui) { myPlace = null; myTied = false; rankFetchedFor = null; return }
    if (rankFetchedFor === uid) return
    rankFetchedFor = uid
    fetch('/api/ranking/me').then(r => r.ok ? r.json() : null).then(d => {
      if (rankFetchedFor === uid) { myPlace = d?.standing?.place ?? null; myTied = Boolean(d?.standing?.tied) }
    }).catch(() => {})
  })
  // Set on the document so the single image rule in app.css reaches every view.
  $effect(() => { document.documentElement.dataset.ink = session.state.ink })
  function close() {
    if (page.state.inspect && !page.state.inspect.standalone) inspector.close()
    else if (shown) {
      const raw = consumeCropReturn(p => delocalize(p).path)
      const target = raw ? relocalizeReturnTarget(raw, p => delocalize(p).path, localize) : null
      if (target) goto(target)
      else pushState(localize('/'), { closed: true })
    }
  }
  // A write that keeps the inspector open (a crop's style): the crop's tile and record are stale all
  // the same, so the next open reads it afresh.
  function changed(id, result, was = null) {
    forgetCrop(id)
    rememberEditedCrop(id)
    inspector.update?.(id, result, 'changed', was)
    written = { ...written, [id]: true }
  }
  // A write that decided a crop without the inspector closing for it: a line correction, which moves
  // labels, or a save that landed after the inspector closed or moved on.
  function reviewed(id, result, was = null) {
    forgetCrop(id)
    rememberEditedCrop(id)
    inspector.reviewed(id)
    inspector.update?.(id, result, 'saved', was)
    written = { ...written, [id]: true }
    reviewedIds = { ...reviewedIds, [id]: true }
  }
  // The reader declined to judge the crop; a round counts it as skipped.
  const skipped = id => inspector.update?.(id, null, 'skipped')
  // Skip took a checked crop back to unreviewed: the list shows it so, and the reader is told.
  function reopened(id, record, was) {
    forgetCrop(id)
    rememberEditedCrop(id)
    reviewedIds = { ...reviewedIds, [id]: false }
    inspector.update?.(id, record, 'changed', was)
    savedNotice = t('character.reopened')
    setTimeout(() => savedNotice = '', 3500)
  }
  function saved(id, result, was = null) {
    // Where to go on to is settled before the list hears of the save and changes what it shows.
    const go = session.state.advance ? advanceNext : null
    reviewed(id, result, was)
    savedNotice = t('app.saved')
    setTimeout(() => savedNotice = '', 2000)
    if (go) go()
    else close()
  }
  // The address bar, not `page.url`: a view may have rewritten the address in place since the page loaded.
  // The scheme the server rendered with, read back once the page is in the browser.
  let theme = $state('system')
  function chooseTheme(value) { setTheme(value); theme = value }
  // The face the server rendered with, read back the same way.
  let typeface = $state('sans')
  function chooseTypeface(value) { setTypeface(value); typeface = value }
  // The font source the server rendered with, read back the same way.
  let fontSource = $state('web')
  function chooseFontSource(value) { setFontSource(value); fontSource = value }
  let localeSwitch = 0
  async function chooseLocale(tag) {
    const token = ++localeSwitch
    try { await loadLocale(tag) } catch { /* navigate anyway; SSR or next load will recover */ }
    if (token !== localeSwitch) return
    setLocale(tag); menu = false; goto(localize(delocalize(location.pathname).path, tag) + location.search, { noScroll: true, keepFocus: true })
  }
  function exportReviews() { menu = false; exporting = true }
  function showProgress() { menu = false; session.showProgress(menuButton) }
  // A new page closes whatever the last one left open.
  beforeNavigate(navigation => {
    noteNavigation(navigation.type)
    if (navigation.type !== 'popstate' && navigation.to && navigation.from) {
      const toPath = delocalize(navigation.to.url.pathname).path
      const currentPath = typeof location !== 'undefined' ? location.pathname : navigation.from.url.pathname
      const currentSearch = typeof location !== 'undefined' ? location.search : navigation.from.url.search
      const fromPath = delocalize(currentPath).path
      if (isCropPath(toPath) && !isCropPath(fromPath) && !isPagePath(fromPath)) {
        rememberCropReturn(currentPath + currentSearch, p => delocalize(p).path)
        inspector.finish()
      }
    }
  })
  afterNavigate(navigation => {
    menu = false; closeMore(); inspector.arrived(navigation.type); noteArrival(navigation.type)
    // Back to a crop opened over a list navigates to the list, whose address `navigation.to` names; the
    // address bar has the crop's.
    const arrived = delocalize(location.pathname).path
    if (shouldClearReturn(arrived)) {
      clearCropReturn()
      inspector.finish()
    }
    if (isBrowseReturnPath(arrived)) {
      rememberLastBrowse(location.pathname + location.search, p => delocalize(p).path)
    }
  })
  $effect(() => inspector.track())
  // Once the dialog has gone, by its close button or by Back, the focus returns to what opened it.
  let wasShown = false, loadingDialog = false
  $effect(() => { const now = Boolean(shown); void page.state.inspect; inspector.settle(); if (wasShown && !now) inspector.restoreFocus(); wasShown = now })
  // Load the crop dialog chunk on demand when a non-crop page opens the inspector; `/crop/[id]`
  // registers it synchronously for SSR. On a chunk fetch failure (e.g. stale deploy), fall back to
  // full navigation so the crop page still opens.
  $effect(() => {
    const id = shown?.id
    if (id && !inspector.dialog && !loadingDialog) {
      loadingDialog = true
      import('$components/CharacterDialog.svelte')
        .then(mod => inspector.registerDialog(mod.default))
        .catch(() => { if (shown?.id === id) location.reload() })
        .finally(() => { loadingDialog = false })
    }
  })
  onMount(() => {
    theme = document.documentElement.dataset.theme || 'system'; showThemeColor(theme)
    typeface = document.documentElement.dataset.typeface || 'sans'
    fontSource = document.documentElement.dataset.fontSource || 'web'
    // Another control on the page (the design page's scheme switch) changes the same attribute.
    const observer = new MutationObserver(() => { theme = document.documentElement.dataset.theme || 'system' })
    observer.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] })
    session.start()
    // Until now the page was the server's markup, with no handlers; this marks it live.
    document.documentElement.dataset.hydrated = ''
    makeEarlyPress()
    return () => observer.disconnect()
  })
  const FRIEND_LINKS = [
    { href: 'https://www.openguji.com/', label: () => t('footer.friend.openGuji') },
  ]
</script>

{#snippet destinations()}<a class:active={section === '/'} aria-current={section === '/' ? 'page' : undefined} href={localize('/')}>{t('nav.explore')}</a>{#if data.forms}<a class:active={section === '/forms'} aria-current={section === '/forms' ? 'page' : undefined} href={localize('/forms')}>{t('nav.forms')}</a>{/if}{#if data.books}<a class:active={section === '/books'} aria-current={section === '/books' ? 'page' : undefined} href={localize('/books')}>{t('nav.books')}</a>{/if}<a class:active={section === '/stemma'} aria-current={section === '/stemma' ? 'page' : undefined} href={localize('/stemma')}>{t('nav.stemma')}</a>{/snippet}
<!-- The menu closes on Escape, handing focus back to its button, and on a tap or click outside it. -->
<svelte:window onkeydown={event => { if (menu && event.key === 'Escape') { menu = false; menuButton.focus() } }} onpointerdown={event => { if (menu && !menuRoot.contains(event.target)) menu = false }} />
<a href="#main-content" class="skip-link visually-hidden">{t('app.skipToContent')}</a>
<header class="site-header"><SiteSelect>{#if localName()}<span class="local-name" lang={locale()}>{localName()}</span>{:else}<span lang="en">GLYPH <b>ATLAS</b></span>{/if}<small class="slogan" lang="ja">Let's 集字!</small></SiteSelect>
  <nav class="site-nav" aria-label={t('app.nav.aria')}>{@render destinations()}<div class="nav-more" bind:this={moreRoot} onfocusout={onMoreFocusOut}><button bind:this={moreTrigger} type="button" class="nav-more-trigger" class:active={inMore} popovertarget="nav-more-menu" popovertargetaction="toggle" aria-controls="nav-more-menu" aria-expanded={moreOpen} onclick={onMoreTriggerClick}><span>{t('nav.more')}</span><svg class="nav-more-chevron" class:up={moreOpen} viewBox="0 0 10 10" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M1.5 3.5 5 7l3.5-3.5"/></svg></button><div id="nav-more-menu" class="nav-more-panel" popover="auto" bind:this={morePanel} ontoggle={onMoreToggle}><div class="nav-more-grid">{#each SECONDARY_NAV_GROUPS as group (group.id)}<div class="nav-more-group"><p class="nav-more-heading">{t(`nav.group.${group.id}`)}</p><ul>{#each group.items as item (item.path)}<li><a class:active={isCurrentPath(item.path)} aria-current={isCurrentPath(item.path) ? 'page' : undefined} href={localize(item.path)} onclick={closeMore}>{t(item.labelKey)}</a></li>{/each}</ul></div>{/each}</div></div></div></nav>
  <div class="header-actions"><SponsorButton /><a class="review-link" class:current={section === '/review'} href={localize('/review')}>{t('nav.quickReview')} <span>↗</span></a>{#if myPlace && preferences().gamification_ui}<a class="rank-chip" class:current={section === '/ranking'} href={localize('/ranking')} title={myTied ? t('ranking.place.tied', { place: number(myPlace) }) : undefined} aria-label={t(myTied ? 'ranking.chip.ariaTied' : 'ranking.chip.aria', { place: number(myPlace) })}>{myTied ? `=#${number(myPlace)}` : `#${number(myPlace)}`}</a>{/if}<a class="collections-link" class:current={section === '/favourites'} aria-current={section === '/favourites' ? 'page' : undefined} href={localize('/favourites')} aria-label={t('favourites.title')} title={t('favourites.title')}><svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 2.5l2.9 6 6.6.9-4.8 4.6 1.2 6.5L12 17.4 6.1 20.5l1.2-6.5-4.8-4.6 6.6-.9z"/></svg></a><NotificationBell initial={bootstrapNotifications} {bootstrapping} />{#if session.state.user && !session.state.user.anonymous}<a class="account-link" class:current={section === '/account'} href={localize('/account')} aria-label={t('account.link', { name: session.state.user.name })}><span class="avatar">{#if session.state.user.image}<img src={session.state.user.image} alt="" />{:else}{session.state.user.name.slice(0, 1).toUpperCase()}{/if}</span></a>{:else}<button class="sign-in-link" onclick={() => session.signIn()} aria-label={t('signIn.open')}><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="8" r="4"/><path d="M4 21c0-4.4 3.6-8 8-8s8 3.6 8 8"/></svg><span>{t('signIn.open')}</span></button>{/if}<div class="header-menu" bind:this={menuRoot} onfocusout={event => { if (event.relatedTarget && !menuRoot.contains(event.relatedTarget)) menu = false }}><button bind:this={menuButton} class="icon-button menu-button" aria-label={t('app.menu')} aria-expanded={menu} aria-controls="site-menu" onclick={() => menu = !menu}><span class="menu-dots" aria-hidden="true">···</span><svg class="menu-bars" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><path d="M4 7h16M4 12h16M4 17h16"/></svg></button><div id="site-menu" class="options-menu" hidden={!menu}><div class="menu-quick"><a class="menu-review" aria-current={section === '/review' ? 'page' : undefined} href={localize('/review')}>{t('nav.quickReview')}</a><a aria-current={section === '/favourites' ? 'page' : undefined} href={localize('/favourites')}><svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 2.5l2.9 6 6.6.9-4.8 4.6 1.2 6.5L12 17.4 6.1 20.5l1.2-6.5-4.8-4.6 6.6-.9z"/></svg><span>{t('favourites.title')}</span></a></div><nav class="menu-nav" aria-label={t('app.nav.aria')}>{@render destinations()}{#each SECONDARY_NAV_GROUPS as group (group.id)}<div class="menu-nav-group"><small>{t(`nav.group.${group.id}`)}</small>{#each group.items as item (item.path)}<a class:active={isCurrentPath(item.path)} aria-current={isCurrentPath(item.path) ? 'page' : undefined} href={localize(item.path)}>{t(item.labelKey)}{#if item.path === '/ranking' && myPlace && preferences().gamification_ui}<span class="menu-rank" title={myTied ? t('ranking.place.tied', { place: number(myPlace) }) : undefined}>{myTied ? `=#${number(myPlace)}` : `#${number(myPlace)}`}</span>{/if}</a>{/each}</div>{/each}</nav>{#if session.state.user && !session.state.user.anonymous}<a class="menu-account" href={localize('/account')} aria-label={t('account.link', { name: session.state.user.name })}><span class="avatar small">{#if session.state.user.image}<img src={session.state.user.image} alt="" />{:else}{session.state.user.name.slice(0, 1).toUpperCase()}{/if}</span><span class="menu-account-name">{session.state.user.name}</span></a>{:else}<button class="menu-account" onclick={() => { menu = false; session.signIn() }}><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="8" r="4"/><path d="M4 21c0-4.4 3.6-8 8-8s8 3.6 8 8"/></svg><span>{t('signIn.open')}</span></button>{/if}{#if session.state.user?.admin}<a class="menu-admin" href={localize('/admin')}>{t('admin.title')}</a>{/if}<button onclick={showProgress}>{t('explore.collectionProgress')}</button><button onclick={exportReviews}>{t('export.menuItem')}</button><button onclick={() => { menu = false; feedback.open() }}>{t('feedback.button')}</button>{#if LOCALES.length > 1}<div class="language-group"><small>{t('menu.language')}</small><div class="language-options">{#each LOCALES as loc (loc.tag)}<button lang={loc.tag} class:active={locale() === loc.tag} aria-pressed={locale() === loc.tag} onclick={() => chooseLocale(loc.tag)}>{loc.name}</button>{/each}</div></div>{/if}<div class="language-group"><small>{t('menu.theme')}</small><div class="language-options">{#each THEMES as value (value)}<button aria-pressed={theme === value} onclick={() => chooseTheme(value)}>{t(`menu.theme.${value}`)}</button>{/each}</div></div><div class="language-group"><small>{t('menu.typeface')}</small><div class="language-options">{#each TYPEFACES as value (value)}<button class="typeface-option" data-face={value} aria-pressed={typeface === value} onclick={() => chooseTypeface(value)}>{t(`menu.typeface.${value}`)}</button>{/each}</div></div><div class="language-group" role="group" aria-labelledby="menu-font-source"><small id="menu-font-source">{t('menu.fontSource')}</small><div class="language-options">{#each FONT_SOURCES as value (value)}<button class="font-source-option" data-font-source={value} aria-pressed={fontSource === value} onclick={() => chooseFontSource(value)}>{t(`menu.fontSource.${value}`)}</button>{/each}</div></div></div></div></div>
</header>
<main id="main-content" tabindex="-1">
  {@render children()}
</main>
<!-- The dataset's own licence covers the records and annotations made here; images and texts keep the
     terms of their sources, which each crop's "Source & rights" link shows. -->
<footer class="site-footer">
  <nav class="footer-nav" aria-label={t('app.nav.aria')}>
    {#each SECONDARY_NAV_GROUPS as group (group.id)}
      <div class="footer-group">
        <p class="footer-heading">{t(`nav.group.${group.id}`)}</p>
        <ul>
          {#each group.items as item (item.path)}
            <li><a aria-current={isCurrentPath(item.path) ? 'page' : undefined} href={localize(item.path)}>{t(item.labelKey)}</a></li>
          {/each}
        </ul>
      </div>
    {/each}
    <div class="footer-group">
      <p class="footer-heading">{t('footer.friends')}</p>
      <ul>
        {#each FRIEND_LINKS as item (item.href)}
          <li><a href={item.href} rel="noopener" target="_blank">{item.label()}<span class="footer-ext" aria-hidden="true">↗</span></a></li>
        {/each}
      </ul>
    </div>
  </nav>
  <p class="footer-meta">{around('footer.data', 'license')[0]}<a href="https://creativecommons.org/licenses/by-sa/4.0/" rel="license noopener" target="_blank"><LinkMark name="cc" />CC BY-SA 4.0</a>{around('footer.data', 'license')[1]}
    · {t('footer.images')}
    · {around('footer.code', 'license')[0]}<a href="https://github.com/mkpoli/glyph-atlas/blob/main/LICENSE" rel="noopener" target="_blank"><LinkMark name="code" />MIT</a>{around('footer.code', 'license')[1]}
    · <a href="https://github.com/mkpoli/glyph-atlas" rel="noopener" target="_blank"><LinkMark name="github" />GitHub</a>
    · <button type="button" class="footer-feedback-link" onclick={() => feedback.open()}>{t('feedback.button')}</button>
    · <ChatLinks /></p>
</footer>
{#if shown && inspector.dialog}{@const Dialog = inspector.dialog}<Dialog id={shown.id} {preview} {changed} {reviewed} {skipped} {reopened} {close} {saved} opening={inspector.opening} {previous} {next} {advanceNext} {position} {initial} {cited} />{/if}
{#if savedNotice}<!-- In the top layer, over a crop's dialog that stays open. --><div class="save-toast" role="status" popover="manual" {@attach node => node.showPopover?.()}>✓ {savedNotice}</div>{/if}
<DatabaseStatus />
<CropContextTip />
<FeedbackDialog />
{#if exporting}{#await import('$components/ExportReviews.svelte') then { default: ExportReviews }}<ExportReviews close={() => { exporting = false; menuButton?.focus() }} />{/await}{/if}
{#if session.state.signingIn}{#await import('$components/SignInDialog.svelte') then { default: SignInDialog }}<SignInDialog close={() => session.state.signingIn = false} />{/await}{/if}
{#if session.state.progress}{#await import('$components/CollectionProgress.svelte') then { default: CollectionProgress }}<CollectionProgress close={() => session.closeProgress(menuButton)} />{/await}{/if}
