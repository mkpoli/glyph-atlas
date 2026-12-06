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
});
