import { env } from '$env/dynamic/private'
import { familyCodes } from '$lib/forms.js'
import { booksAvailable } from '$lib/pages.js'

// Which optional views this backend serves: forms once a clustering is published, the books and page
// photos only on the local review service.
// Who is signed in comes from the session's signed cookie, so the header draws it in the first paint.
// `known` says the session was read, whoever it named; without it the browser asks.
export async function load({ fetch, platform, request }) {
  const unread = { user: null, known: false }
  const bridge = globalThis.__GLYPH_ATLAS_API__
  const hosted = Boolean(platform?.env && !env.ATLAS_REVIEW_API && bridge?.formsAvailable)
  const [forms, books, reader] = await Promise.all([
    hosted ? bridge.formsAvailable(platform.env).catch(() => false) : familyCodes(fetch).then(codes => codes !== null),
    hosted ? true : booksAvailable(fetch),
    platform?.env && bridge?.viewer ? bridge.viewer(platform.env, request).then(user => ({ user, known: true }), () => unread) : unread,
  ])
  return { forms, books, account: { ...reader, providers: platform?.env && bridge?.providers ? bridge.providers(platform.env) : [] } }
}
