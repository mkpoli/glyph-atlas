"""Which pictures no live page of the Atlas names, against the live data of han-input and the text of the sister sites."""
import collections, glob, hashlib, io, json, os, re, subprocess, threading, concurrent.futures as cf
import numpy as np
from PIL import Image
src = open('study/count.py').read().rsplit('\nif __name__', 1)[0]; exec(compile(src, 'count', 'exec'))
Z = np.load('out/inventory.npz'); J = json.load(open('out/inventory.json')); K, O, F, S, ROLE = (Z[k] for k in ('K', 'O', 'F', 'S', 'role')); OB = J['objects']
gb = lambda m: (int(m.sum()), round(float(S[m].sum()) / 1e9, 2))
def among(keys):
    a = np.unique(np.array([int(k[:16], 16) for k in keys] or [0], np.uint64)); i = np.searchsorted(a, K); i[i == len(a)] = 0; return a[i] == K
def main():
    used = {}; os.makedirs('small', exist_ok=True); os.makedirs('data', exist_ok=True)
    try:
        c = s3(); tok = None; L = []
        while True:
            r = c.list_objects_v2(Bucket='han-input-data', **({'ContinuationToken': tok} if tok else {})); L += [(o['Key'], o['Size']) for o in r.get('Contents', [])]; tok = r.get('NextContinuationToken')
            if not tok: break
        print('han-input data', len(L), sum(s for _, s in L) / 1e6, 'MB', flush=True)
        def fetch(k):
            p = 'data/' + k; os.makedirs(os.path.dirname(p), exist_ok=True); open(p, 'wb').write(s3().get_object(Bucket='han-input-data', Key=k)['Body'].read())
        with cf.ThreadPoolExecutor(24) as e: list(e.map(fetch, [k for k, _ in L]))
    except Exception as x: print('han-input data not readable with this key:', type(x).__name__, str(x)[:200], flush=True)
    roots = ['data'] + [d for d in ('han-input/public', 'han-input/src') if os.path.isdir(d)]
    open('list.mjs', 'w').write("import { atlasImageKeys } from './han-input-list/scripts/atlas-images.mjs'\nimport { writeFileSync } from 'node:fs'\nconst k = atlasImageKeys(process.argv.slice(2)); writeFileSync('han.txt', k.join('\\n')); console.log('han-input shows', k.length)\n")
    subprocess.run(['node', '--max-old-space-size=8000', 'list.mjs', *roots], check=True); used['han-input'] = set(open('han.txt').read().split())
    for d in sorted(glob.glob('sites/*')):
        t = subprocess.run(['grep', '-rIhoE', r'(atlas/media/|media/)[0-9a-f]{64}', d], capture_output=True, text=True).stdout; used[d] = {x[-64:] for x in t.split()}; print(d, len(used[d]), flush=True)
    U = ROLE == -1; dec = set(open('study/packs-20dec.lst').read().split()); old = np.array([o.split('/')[-1] in dec for o in OB])[O]
    named = np.zeros(len(K), bool)
    for n, k in used.items(): h = among(k); named |= h; print('USED', n, 'keys', len(k), 'held', gb(h), 'unnamed by the Atlas', gb(h & U), 'of these outside the packs of 20 December', gb(h & U & ~old), flush=True)
    for n, m in (('packs of 20 December', old), ('others', ~old)): print('LEFT', n, gb(U & m), 'shown elsewhere', gb(U & m & named), 'nothing shows', gb(U & m & ~named), flush=True)
    rest = np.flatnonzero(U & ~old & ~named); print('REST by size', [(a, gb((U & ~old & ~named) & (S >= a) & (S < b))) for a, b in ((0, 5e3), (5e3, 2e4), (2e4, 6e4), (6e4, 2e5), (2e5, 1e9))])
    date = {}
    for page in s3().get_paginator('list_objects_v2').paginate(Bucket=B, Prefix='packs/'):
        for o in page.get('Contents', []): date[o['Key']] = o['LastModified'].strftime('%m-%d')
    day = collections.defaultdict(lambda: [0, 0])
    for o, n in zip(*np.unique(O[rest], return_counts=True)): day[date.get(OB[o], 'gone')][0] += int(n)
    dd = np.array([date.get(x, 'gone') for x in OB])[O[rest]]
    print('REST by day', [(d, int((dd == d).sum()), round(float(S[rest][dd == d].sum()) / 1e9, 2)) for d in sorted(set(dd))], flush=True)
    # Is a picture held a second time under another name? Same size, same bytes.
    there = np.array([x in date for x in OB])[O]; print('in packs that are gone', gb(U & ~there), 'named ones in gone packs', gb(~U & ~there), flush=True)
    rng = np.random.default_rng(5); pick = rng.choice(rest[there[rest]], 240, replace=False); live = np.flatnonzero(~U & there); order = live[np.argsort(S[live], kind='stable')]; sizes = S[order]; twin = 0; tried = 0; shape = collections.Counter()
    def look(i):
        b = get(OB[O[i]], (int(F[i]), int(F[i] + S[i] - 1))); w, h = Image.open(io.BytesIO(b)).size; a, z = np.searchsorted(sizes, [S[i], S[i] + 1]); same = False
        if z - a <= 40:
            same = any(get(OB[O[j]], (int(F[j]), int(F[j] + S[j] - 1))) == b for j in order[a:z])
        return int(S[i]), w, h, same, z - a <= 40, b
    with cf.ThreadPoolExecutor(24) as e: got = list(e.map(look, pick))
    for s, w, h, same, ok, _ in got: tried += ok; twin += same; shape['small cut' if max(w, h) <= 520 and s < 20000 else 'surroundings' if s < 200000 else 'page'] += 1
    print('SAMPLE', len(got), dict(shape), 'compared', tried, 'also held under a live name', twin, flush=True)
    show = sorted(got, key=lambda g: g[0])[::12]; ims = [Image.open(io.BytesIO(g[5])).convert('RGB') for g in show]
    for im in ims: im.thumbnail((240, 240))
    sheet = Image.new('RGB', (250 * 5, 250 * 4), 'white')
    for n, im in enumerate(ims[:20]): sheet.paste(im, (250 * (n % 5), 250 * (n // 5)))
    sheet.save('small/unused.webp', quality=90)
if __name__ == '__main__': main()
