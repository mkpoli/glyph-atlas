"""What the pictures and packs are that nothing names: age, size, kind, and how much whole packs hold of them."""
import io, json, random, collections
import numpy as np
from PIL import Image
src = open('study/count.py').read().rsplit('\nif __name__', 1)[0]; exec(compile(src, 'count', 'exec'))
Z = np.load('out/inventory.npz'); J = json.load(open('out/inventory.json')); K, O, F, S, ROLE = (Z[k] for k in ('K', 'O', 'F', 'S', 'role')); N = len(J['objects'])
os.makedirs('small', exist_ok=True); np.savez_compressed('small/role.npz', role=np.packbits(ROLE == -1), n=len(ROLE))
day, size = {}, {}
tok = None
while True:
    r = s3().list_objects_v2(Bucket=B, Prefix='packs/', **({'ContinuationToken': tok} if tok else {}))
    for o in r['Contents']: day[o['Key']] = o['LastModified'].strftime('%m-%d'); size[o['Key']] = o['Size']
    tok = r.get('NextContinuationToken')
    if not tok: break
dead = np.bincount(O[ROLE == -1], S[ROLE == -1], N); full = np.bincount(O, S, N); cnt = np.bincount(O[ROLE == -1], minlength=N)
share = dead / np.maximum(full, 1); g = lambda m: (int(m.sum()), round(dead[m].sum() / 1e9, 2), round(sum(size.get(J['objects'][i], 0) for i in np.flatnonzero(m)) / 1e9, 2))
print('packs whole unnamed', g(share > .9999), '90%+', g((share > .9) & (share <= .9999)), '50-90%', g((share > .5) & (share <= .9)), '0-50%', g((share > 0) & (share <= .5)))
by = collections.defaultdict(lambda: [0, 0, 0.0, 0.0])
for i in np.flatnonzero(cnt): a = by[day.get(J['objects'][i], '?')]; a[0] += 1; a[1] += int(cnt[i]); a[2] += dead[i] / 1e9; a[3] += full[i] / 1e9
print('DAY packs pictures dead-GB all-GB'); [print(d, a[0], a[1], round(a[2], 2), round(a[3], 2)) for d, a in sorted(by.items())]
lo = collections.defaultdict(lambda: [0, 0.0])
for n, s, k in J['loose']: a = lo[(day.get(n, 'gone'), k)]; a[0] += 1; a[1] += s / 1e9
print('LOOSE'); [print(*d, a[0], round(a[1], 2)) for d, a in sorted(lo.items())]
json.dump([[n, s, k, day.get(n)] for n, s, k in J['loose']], open('small/loose.json', 'w'))
at = np.flatnonzero(ROLE == -1); rng = np.random.default_rng(2); dims = collections.Counter()
for i in rng.choice(at, 400, replace=False):
    im = Image.open(io.BytesIO(get(J['objects'][O[i]], (int(F[i]), int(F[i] + S[i] - 1))))); e = max(im.size); dims['cut <=240' if e <= 240 else '241-480' if e <= 480 else '481-1280' if e <= 1280 else 'page'] += 1
print('DIMS', dims, 'by bytes', {k: round(float(S[at][(S[at] > a) & (S[at] <= b)].sum() / 1e9), 2) for k, a, b in (('<8K', 0, 8192), ('8-32K', 8192, 32768), ('32-128K', 32768, 131072), ('>128K', 131072, 1 << 40))})
