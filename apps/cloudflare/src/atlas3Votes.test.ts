import { beforeEach, describe, expect, it } from 'bun:test';
import { gzipSync } from 'node:zlib';
import { cropVotes, restoreVotes, votesKey } from './atlas3Votes';

// The Workers cache, as far as these reads use it.
const edge = new Map<string, Response>();
(globalThis as any).caches = { default: {
  match: async (request: Request) => edge.get(request.url)?.clone(),
  put: async (request: Request, response: Response) => { edge.set(request.url, response.clone()); },
} };
beforeEach(() => edge.clear());

const ENGINES = [{ name: 'NDLkotenOCR', sha256: 'fd75' }, { name: 'Atlas classifier', sha256: '4360' }];
const STORED = { cut: 1, models: 3,
  visual: { candidates: [{ text: '三', score: 0.77, engine: 0 }], votes: [{ text: '三', score: 0.88, engine: 1, members: ['三'] }] },
  context: { line_id: 'hk:1:L13', anchor: 9, source_text: '三', candidates: [['三', 0, 'モ載タリ', '十日ノ旅']] } };

let page = 100;
function setup() {
  // Each test takes its own page, since objects are held per isolate.
  const p = ++page, objects = new Map([[votesKey('20261020T120000', p), gzipSync(JSON.stringify({ 5: STORED, 6: { cut: 0, models: null, context: STORED.context } }))]]);
  const reads: string[] = [];
  const MEDIA = { get: async (name: string) => {
    reads.push(name);
    const bytes = objects.get(name);
    // A copy of exactly these bytes: a Buffer's `.buffer` can be its whole shared pool.
    return bytes ? { arrayBuffer: async () => new Uint8Array(bytes).buffer } : null;
  } };
  const ATLAS = { prepare: (sql: string) => ({ first: async () => {
    expect(sql).toContain("field='build'");
    return { key: '20261020T120000' };
  } }) };
  return { env: { MEDIA, ATLAS } as unknown as Env, id: (slot: number) => p * 2 ** 24 + slot, reads };
}

describe('model votes', () => {
  it('answer a crop’s readings only for the cut they were made on', async () => {
    const { env, id, reads } = setup();
    expect(await cropVotes(env, id(5), 1)).toEqual(STORED);
    expect(await cropVotes(env, id(5), 2)).toBeNull();
    expect(await cropVotes(env, id(7), 0)).toBeNull();
    expect(reads).toHaveLength(1);
  });

  it('read the objects of the layout’s build', async () => {
    const { env, id, reads } = setup();
    await cropVotes(env, id(5), 1);
    expect(reads[0]).toBe(`v3/votes/20261020T120000/${Math.floor(id(5) / 2 ** 24)}.json.gz`);
  });

  it('answer null for a page with no object', async () => {
    const { env } = setup();
    expect(await cropVotes(env, 99_999 * 2 ** 24, 0)).toBeNull();
  });

  it('restore the routes’ answer with the engines named', async () => {
    const back = restoreVotes(ENGINES, STORED);
    expect(back.visual).toEqual({ status: 'ready', engines: ENGINES, verified: false,
      candidates: [{ text: '三', score: 0.77, engine: 'NDLkotenOCR' }],
      votes: [{ text: '三', score: 0.88, engine: 'Atlas classifier', members: ['三'] }] });
    expect(back.context).toEqual({ status: 'ready', basis: 'transcription', line_id: 'hk:1:L13', anchor: 9, source_text: '三',
      candidates: [{ text: '三', engine: 'Nearby transcription', offset: 0, before: 'モ載タリ', after: '十日ノ旅' }] });
    expect(restoreVotes(null, null)).toEqual({ visual: { status: 'unavailable', candidates: [] },
      context: { status: 'unavailable', candidates: [], basis: 'transcription' } });
  });

  it('restore same-lineage edition suggestions when present', () => {
    const withEdition = {
      ...STORED,
      edition: { candidates: [['析', 'guangyun-naj', 'abc123', 'bracketed-substitution']] },
    };
    const back = restoreVotes(ENGINES, withEdition);
    expect(back.edition).toEqual({
      status: 'ready',
      basis: 'same-lineage',
      candidates: [{
        text: '析',
        source_edition: 'guangyun-naj',
        source_crop_id: 'abc123',
        match_kind: 'bracketed-substitution',
        engine: 'Same-lineage edition',
      }],
    });
  });

  it('omits CJK-only visual engines for non-CJK scripts while keeping context, edition, and script-native engines', () => {
    const withEdition = {
      ...STORED,
      edition: { candidates: [['𘂆', 'tangut-ed', 'xyz', 'exact-anchor']] },
    };
    for (const script of ['tangut', 'hangul', 'gugyeol', 'seal']) {
      const back = restoreVotes(ENGINES, withEdition, script);
      expect(back.visual).toEqual({ status: 'unavailable', candidates: [] });
      expect(back.context.status).toBe('ready');
      expect(back.edition?.candidates).toHaveLength(1);
    }
    // Han and kana crops keep the CJK/kana visual engines.
    expect(restoreVotes(ENGINES, STORED, 'han').visual.status).toBe('ready');
    expect(restoreVotes(ENGINES, STORED, 'hiragana').visual.status).toBe('ready');
    // Derived symbol-parts OCR candidates are also dropped on non-CJK scripts.
    const withSymbolParts = {
      cut: 1,
      models: 3,
      visual: {
        candidates: [{ text: '▲衛', engine: 'Separated symbol OCR', basis: 'symbol-parts' }],
        votes: [{ text: '衛', score: 0.4, engine: 0 }],
      },
    };
    expect(restoreVotes(ENGINES, withSymbolParts, 'hangul').visual).toEqual({ status: 'unavailable', candidates: [] });
    // A dedicated non-CJK visual engine passes through untouched.
    const mixedEngines = [...ENGINES, { name: 'TangutOCR', sha256: 'abcd' }];
    const mixedStored = {
      cut: 1,
      models: 4,
      visual: {
        candidates: [{ text: '衛', score: 0.28, engine: 1 }, { text: '𘂆', score: 0.91, engine: 2 }],
        votes: [{ text: '𘂆', score: 0.91, engine: 2 }],
      },
    };
    const kept = restoreVotes(mixedEngines, mixedStored, 'tangut');
    expect(kept.visual).toEqual({
      status: 'ready',
      engines: [{ name: 'TangutOCR', sha256: 'abcd' }],
      verified: false,
      candidates: [{ text: '𘂆', score: 0.91, engine: 'TangutOCR' }],
      votes: [{ text: '𘂆', score: 0.91, engine: 'TangutOCR' }],
    });
  });
});
