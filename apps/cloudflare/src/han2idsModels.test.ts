import { describe, expect, test } from 'bun:test';
import { han2idsModelFile } from './han2idsModels';

describe('han2idsModelFile', () => {
  test('rejects unknown file names', async () => {
    const res = await han2idsModelFile('../secret.json', new Request('https://glyphatlas.org/atlas/han2ids/models/../secret.json'));
    expect(res).toBeNull();
  });

  test('proxies allowed model files with cache headers', async () => {
    const calls: string[] = [];
    const fakeFetch = (async (input: RequestInfo | URL) => {
      calls.push(String(input));
      return new Response('["<pad>","<bos>","<eos>","<unk>"]', {
        status: 200,
        headers: { 'content-length': '33' },
      });
    }) as typeof fetch;

    const res = await han2idsModelFile('itos.json', new Request('https://glyphatlas.org/atlas/han2ids/models/itos.json'), undefined, fakeFetch);
    expect(res).not.toBeNull();
    expect(res!.status).toBe(200);
    expect(res!.headers.get('content-type')).toContain('application/json');
    expect(res!.headers.get('cache-control')).toBe('public, max-age=86400');
    expect(calls).toEqual(['https://ids.mkpo.li/ocr/models/itos.json']);
  });

  test('caches each model release separately', async () => {
    const store = new Map<string, Response>();
    const original = Object.getOwnPropertyDescriptor(globalThis, 'caches');
    Object.defineProperty(globalThis, 'caches', {
      configurable: true,
      value: {
        default: {
          match: async (key: Request) => store.get(key.url)?.clone(),
          put: async (key: Request, value: Response) => { store.set(key.url, value); },
        },
      },
    });
    try {
      let release = 'old';
      const fakeFetch = (async () => new Response(release)) as unknown as typeof fetch;
      const read = async (query: string) => {
        const waits: Promise<unknown>[] = [];
        const ctx = { waitUntil: (wait: Promise<unknown>) => { waits.push(wait); } } as unknown as ExecutionContext;
        const request = new Request(`https://glyphatlas.org/atlas/han2ids/models/encoder-int8.onnx${query}`);
        const body = await (await han2idsModelFile('encoder-int8.onnx', request, ctx, fakeFetch))!.text();
        await Promise.all(waits);
        return body;
      };
      expect(await read('?v=0.13.0')).toBe('old');
      release = 'new';
      expect(await read('?v=0.13.0')).toBe('old');
      expect(await read('?v=0.14.0')).toBe('new');
      expect(await read('')).toBe('new');
      expect(await read('?v=anything')).toBe('new');
      expect(store.size).toBe(3);
    } finally {
      if (original) Object.defineProperty(globalThis, 'caches', original);
      else delete (globalThis as { caches?: unknown }).caches;
    }
  });
});
