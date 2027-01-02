import { afterEach, beforeEach, describe, expect, it } from 'bun:test';
import { changelogRoute } from './changelog';
import { BROWSER_POLICY, edgeCopy, pastCopies, toBrowser, toSite, unstored } from './edgeCopy';
import { ranking } from './routes/ranking';

// The edge cache as the zone serves it: a shorter `max-age` leaves as four hours.
const ZONE_TTL = 14400;
const store = new Map<string, Response>();
const zone = {
  match: async (key: Request | string) => {
    const kept = store.get(typeof key === 'string' ? key : key.url);
    if (!kept) return undefined;
    const headers = new Headers(kept.headers);
    headers.set('cache-control', (headers.get('cache-control') ?? '').replace(/max-age=(\d+)/, (_, n) => `max-age=${Math.max(Number(n), ZONE_TTL)}`));
    headers.set('cf-cache-status', 'HIT');
    return new Response(kept.clone().body, { status: kept.status, headers });
  },
  put: async (key: Request, response: Response) => { store.set(key.url, response.clone()); },
  delete: async (key: Request) => store.delete(key.url),
};
const pending: Promise<unknown>[] = [];
const ctx = { waitUntil: (work: Promise<unknown>) => { pending.push(work); } } as unknown as ExecutionContext;

/** What SvelteKit's adapter does around the site, then the Worker's way out. */
async function visit(request: Request, api: () => Promise<Response>): Promise<Response> {
  const asked = request.headers.get('cache-control') ?? '';
  const kept = asked.includes('no-cache') ? undefined : await zone.match(request);
  if (kept) return toBrowser(kept);
  const response = toSite(await api());
  if (!/private|no-cache|no-store/i.test(response.headers.get('cache-control') ?? 'no-store')) await zone.put(request, response);
  await Promise.all(pending.splice(0));
  return toBrowser(response);
}
const policy = (response: Response) => [response.headers.get('cache-control'), response.headers.get(BROWSER_POLICY)];

let before: unknown;
beforeEach(() => { before = (globalThis as any).caches; (globalThis as any).caches = { default: zone }; store.clear(); });
afterEach(() => { (globalThis as any).caches = before; });

describe('answers from the edge cache', () => {
  it('leave with the value the route gave them, first and later', async () => {
    const request = new Request('https://glyphatlas.org/atlas/books');
    let asked = 0;
    const api = async () => { asked += 1; return Response.json(asked, { headers: { 'cache-control': 'public, max-age=60, s-maxage=300' } }); };
    for (const expected of [1, 1]) {
      const response = await visit(request, api);
      expect(policy(response)).toEqual(['public, max-age=60, s-maxage=300', null]);
      expect(await response.json()).toBe(expected);
    }
    // A browser that has just written reads afresh.
    expect(await (await visit(pastCopies(request), api)).json()).toBe(2);
  });

  it('keep private and unstored answers out of the store', async () => {
    const request = new Request('https://glyphatlas.org/api/x');
    for (const value of ['private, no-cache', 'no-store', 'no-cache']) {
      expect(policy(await visit(request, async () => Response.json(1, { headers: { 'cache-control': value } })))).toEqual([value, null]);
    }
    expect(policy(await visit(request, async () => unstored(Response.json(1), 'public, max-age=60')))).toEqual(['public, max-age=60', null]);
    expect(store.size).toBe(0);
  });

  it('are not stored a second time by the adapter', async () => {
    await zone.put(new Request('https://glyphatlas.org/_kept'), edgeCopy(Response.json(1, { headers: { 'cache-control': 'public, max-age=300' } })));
    const response = await visit(new Request('https://glyphatlas.org/api/y'), async () => (await zone.match('https://glyphatlas.org/_kept'))!);
    expect(policy(response)).toEqual(['public, max-age=300', null]);
    expect([...store.keys()]).toEqual(['https://glyphatlas.org/_kept']);
  });

  it('a kept ranking stays five minutes in the browser', async () => {
    const env = {} as Env;
    await zone.put(new Request('https://glyphatlas.org/api/ranking?kind=all'), edgeCopy(Response.json({}, { headers: { 'cache-control': 'public, max-age=300' } })));
    const url = new URL('https://glyphatlas.org/api/ranking');
    expect(policy(await visit(new Request(url), () => ranking(env, url, ctx)))).toEqual(['public, max-age=300', null]);
  });
});

describe('the changelog', () => {
  it('shows a new upload as soon as its version is read', async () => {
    const files = new Map<string, unknown>();
    let etag = 'a', reads = 0;
    const env = { MEDIA: {
      head: async () => ({ etag }),
      get: async (key: string) => { reads += 1; const file = files.get(key); return file ? { json: async () => file } : null; },
    }, ATLAS: { prepare: () => ({ bind: () => ({ all: async () => ({ results: [] }) }) }) } } as unknown as Env;
    const entry = (id: string) => ({ id, date: '2027-01-02', title: id, kind: 'feat', project: 'glyph-atlas', source: 'pr', user_visible: true, credits: [] });
    const publish = (...ids: string[]) => {
      files.set('changelog/manifest.json', { projects: [], generated_at: etag });
      files.set('changelog/glyph-atlas/en.json', { entries: ids.map(entry), meta: { totals: {} } });
    };
    const url = new URL('https://glyphatlas.org/api/changelog?project=glyph-atlas&lang=en');
    const ids = async () => {
      const response = await visit(new Request(url), () => changelogRoute(env, url, ctx));
      expect(policy(response)).toEqual(['no-cache', null]);
      return ((await response.json()) as any).entries.map((item: any) => item.id);
    };
    const clock = Date.now; let now = clock();
    Date.now = () => now;
    try {
      publish('one');
      expect(await ids()).toEqual(['one']);
      const first = reads;
      expect(await ids()).toEqual(['one']);
      expect(reads).toBe(first);
      etag = 'b'; publish('two', 'one'); now += 31_000;
      expect(await ids()).toEqual(['two', 'one']);
    } finally { Date.now = clock; }
  });
});
