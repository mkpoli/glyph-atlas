import { getContext, setContext, tick } from 'svelte'
import { authClient } from './auth.js'
import { stored, remember, forget, request } from './client.js'
import { t } from './i18n.svelte.js'

const KEY = Symbol('session')
// The id this browser reviewed under before accounts, until an account takes it over.
const LEGACY = 'atlas.reviewer'

let current = null

/**
 * What the layout knows about this browser and shares with every view: who is signed in, which is
 * known once the page runs in a browser, the image style, whether a save in the inspector goes on to
 * the next crop, and the collection-progress dialog.
 */
export function createSession(account = { user: null, known: false, providers: [] }) {
  const state = $state({ ready: false, user: account.user, providers: account.providers, signingIn: false, ink: 'original', advance: false, skipReviewed: false, progress: false })
  let starting = null, begun, progressReturn = null
  const session = {
    state,
    // Settles once `start` has read who is signed in; a save kept from an earlier page waits for it,
    // so it is never sent as a new anonymous reader before the page knows.
    started: new Promise(resolve => { begun = resolve }),
    async start() {
      // A manuscript scan is a colour photograph of paper and ink, so Original is the default and B&W
      // is the reader's choice. One preference serves the collection, the round and the reviewer.
      state.ink = stored('atlas.ink', 'original') === 'bw' ? 'bw' : 'original'
      // Most crops in the collection are right, so a save closes the inspector unless the reader has
      // chosen to go through them in a row.
      state.advance = stored('atlas.advance', false) === true
      state.skipReviewed = stored('atlas.advance.skipReviewed', false) === true
      // The page arrives knowing who is signed in, or that nobody is. If its server could not tell, the
      // browser asks, waiting out a busy database, so a reader who is signed in is never taken for a new one.
      if (!account.known) try { state.user = (await request('/api/account')).user ?? null } catch { /* Signed out. */ }
      // A browser that reviewed before accounts brings that work into its session.
      try { if (stored(LEGACY, null)) await session.ensure() } catch { /* The first write tries again. */ }
      state.ready = true
      begun()
    },
    /** The signed-in user, starting an anonymous session if there is none. */
    async ensure({ again = false } = {}) {
      // An account whose session has ended (signed out elsewhere, or banned) signs in again; it never
      // goes on saving as somebody new.
      if (again && state.user && !state.user.anonymous) { state.user = null; state.signingIn = true; throw new Error(t('client.signInAgain')) }
      if (again) state.user = null
      if (state.user) { await claimLegacy(); return state.user }
      starting ??= (async () => {
        const { data, error } = await (await authClient()).signIn.anonymous()
        // A refusal while writes are paused says so (`code: 'paused'`) and when to ask again.
        if (error) throw Object.assign(new Error(error.message), { code: error.code, status: error.status, retryAfter: error.retry_after ?? 0 })
        state.user = user(data.user)
        await claimLegacy()
        return state.user
      })().finally(() => { starting = null })
      return starting
    },
    /** Read who is signed in afresh, past the session's cached copy. */
    async refresh() {
      const { data } = await (await authClient()).getSession({ query: { disableCookieCache: true } })
      state.user = data?.user ? user(data.user) : null
      return state.user
    },
    /** Sign out; a refusal leaves the reader signed in, as the browser still is, and throws its message. */
    async signOut() {
      const { error } = await (await authClient()).signOut()
      if (error) throw new Error(error.message || t('signIn.error.other'))
      state.user = null
    },
    /** Open the sign-in form over the page. */
    signIn() { state.signingIn = true },
    setInk(value) { state.ink = value; remember('atlas.ink', value) },
    setAdvance(value) { state.advance = value; remember('atlas.advance', value) },
    setSkipReviewed(value) { state.skipReviewed = value; remember('atlas.advance.skipReviewed', value) },
    showProgress(returnTo = null) { progressReturn = returnTo; state.progress = true },
    closeProgress(fallback = null) {
      state.progress = false
      const target = progressReturn?.isConnected ? progressReturn : fallback
      progressReturn = null
      // Restore focus after `{#if session.state.progress}` unmounts the inert `showModal()` dialog.
      tick().then(() => target?.focus())
    },
  }
  current = session
  return session
}

const user = value => ({ id: value.id, name: value.name, image: value.image ?? null, anonymous: Boolean(value.isAnonymous), admin: value.role === 'admin' })

async function claimLegacy() {
  const reviewer = stored(LEGACY, null)
  if (!reviewer) return
  const response = await fetch('/api/account/claim', { method: 'POST', headers: { 'content-type': 'application/json' },
    body: JSON.stringify({ reviewer }) })
  // Held now, or held by another account, the id is settled from here. A failure tries again next time.
  if ([200, 409, 422].includes(response.status)) forget(LEGACY)
}

/** Make sure the browser is signed in before a write. */
export const ensureSignedIn = options => current?.ensure(options)
/** Settles once the page knows who is signed in. */
export const sessionStarted = () => current?.started
/** Whether this browser still holds a reviewer id from before accounts, which `start` claims. */
export const holdsLegacyReviewer = () => stored(LEGACY, null) !== null
/** Whether the page knows who reads: it arrived knowing, or it has asked. */
export const readerKnown = () => Boolean(current && (current.state.ready || current.state.user))
/** Who is signed in, as far as the page knows, without starting a session. */
export const signedInUser = () => current?.state.user ?? null

export const provideSession = session => setContext(KEY, session)
export const useSession = () => getContext(KEY)
