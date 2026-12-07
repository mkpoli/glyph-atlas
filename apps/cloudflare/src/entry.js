// The deployed Worker: the site SvelteKit builds (`site.wrangler.jsonc` tells its adapter where), which
// answers every request, the hourly cron, and mail routed to the contact address (`contact.ts`).
import site from '../../review/.svelte-kit/cloudflare/_worker.js';
import worker from './index.ts';
import { providers, viewer } from './auth.ts';
import { formsAvailable } from './routes/forms.ts';
import { catalogueVersion } from './atlas3Stamps.ts';
import { hourly } from './accounts.ts';
import { grantAwards } from './awards.ts';
import { writesPaused } from './freeze.ts';
import { receiveMail } from './contact.ts';
import { limited } from './rateLimit.ts';
import { refreshStandings } from './routes/ranking.ts';

// Expose the API worker and server helpers to SvelteKit without bundling apps/cloudflare
// (and its better-auth / zod / kysely dependency tree) a second time inside apps/review.
globalThis.__GLYPH_ATLAS_API__ = { worker, viewer, providers, formsAvailable, catalogueVersion };

// The OAuth calls another server makes (the Matrix homeserver exchanging a sign-in code) post forms
// with no Origin, which the site's cross-site form check refuses; they go to the API directly.
const SERVER_TO_SERVER = /^\/api\/auth\/oauth2\/(token|revoke|introspect)$/;

export default {
  // An address that asks too much is refused before the site or the API reads anything (`rateLimit.ts`).
  fetch: async (request, env, ctx) => await limited(request, env)
    ?? (SERVER_TO_SERVER.test(new URL(request.url).pathname) ? worker.fetch(request, env, ctx) : site.fetch(request, env, ctx)),
  scheduled: async (_controller, env) => {
    await hourly(env);
    if (!writesPaused(env)) {
      await refreshStandings(env);
      await grantAwards(env);
    }
  },
  email: (message, env) => receiveMail(message, env),
};
