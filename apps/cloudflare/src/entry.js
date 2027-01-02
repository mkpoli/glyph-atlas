// The deployed Worker: the site SvelteKit builds (`site.wrangler.jsonc` tells its adapter where), which
// answers every request, the hourly cron, and mail routed to the contact address (`contact.ts`).
import site from '../../review/.svelte-kit/cloudflare/_worker.js';
import worker, { wroteLately } from './index.ts';
import { providers, viewer } from './auth.ts';
import { formsAvailable } from './routes/forms.ts';
import { pastCopies, toBrowser, toSite } from './edgeCopy.ts';
import { pageVersion } from './pageVersion.ts';
import { hourly } from './accounts.ts';
import { grantAwards } from './awards.ts';
import { writesPaused } from './freeze.ts';
import { receiveMail } from './contact.ts';
import { limited } from './rateLimit.ts';
import { refreshStandings } from './routes/ranking.ts';
import { repairAssetCache } from './assetCache.ts';
import { withStorage } from './storage.ts';

// Expose the API worker and server helpers to SvelteKit without bundling apps/cloudflare
// (and its better-auth / zod / kysely dependency tree) a second time inside apps/review.
globalThis.__GLYPH_ATLAS_API__ = { worker, viewer, providers, formsAvailable, pageVersion, toSite };

// The OAuth calls another server makes (the Matrix homeserver exchanging a sign-in code) post forms
// with no Origin, which the site's cross-site form check refuses; they go to the API directly.
const SERVER_TO_SERVER = /^\/api\/auth\/oauth2\/(token|revoke|introspect)$/;

// Hot read-only binary, health, and public API endpoints that have no SvelteKit page logic or CSRF check;
// routing them straight to the API worker avoids SvelteKit router + handle hook CPU on every
// crop tile, font chunk, avatar, public API call, and health check.
const DIRECT_GET = /^\/(?:atlas\/(?:media|fonts|composer|ids)\/|atlas\/datasets(?:\/|$)|api\/(?:avatars|v1)\/|og\/v1\/|health$)/;
const PUBLIC_API = /^\/api\/v1\//;

function bypassSite(request) {
  const { pathname } = new URL(request.url);
  if (SERVER_TO_SERVER.test(pathname)) return true;
  if (PUBLIC_API.test(pathname)) return true;
  if (request.method === 'OPTIONS' && pathname.startsWith('/atlas/composer/')) return true;
  return (request.method === 'GET' || request.method === 'HEAD') && DIRECT_GET.test(pathname);
}

// What the API answers; the adapter looks in the edge cache before the site's own code.
const API_READ = /^\/(?:api|atlas|layers)\//;
const afterWrite = request => (request.method === 'GET' || request.method === 'HEAD') && wroteLately(request.headers.get('cookie')) && API_READ.test(new URL(request.url).pathname);

export default {
  // An address that asks too much is refused before the site or the API reads anything (`rateLimit.ts`).
  fetch: async (request, bindings, ctx) => {
    const env = withStorage(bindings);
    const refused = await limited(request, env);
    if (refused) return refused;
    const response = bypassSite(request) ? await worker.fetch(request, env, ctx) : await site.fetch(afterWrite(request) ? pastCopies(request) : request, env, ctx);
    return repairAssetCache(request, toBrowser(response));
  },
  scheduled: async (_controller, bindings) => {
    const env = withStorage(bindings);
    await hourly(env);
    if (!writesPaused(env)) {
      await refreshStandings(env);
      await grantAwards(env);
    }
  },
  email: (message, env) => receiveMail(message, env),
};
