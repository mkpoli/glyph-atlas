"""Sample pictures of each role in other formats: size, likeness to the stored picture, time. And how often a page's area is stored."""
import collections, csv, io, json, os, random, sys, time, concurrent.futures as cf, multiprocessing as mp
import numpy as np
from PIL import Image
import pillow_jxl  # noqa: F401
sys.argv = ['']; import importlib.util
src = open('study/count.py').read().rsplit('\nif __name__', 1)[0]; exec(compile(src, 'count', 'exec'))
import ssimulacra2
Z = np.load('out/inventory.npz'); J = json.load(open('out/inventory.json')); K, O, F, S, ROLE = (Z[k] for k in ('K', 'O', 'F', 'S', 'role'))
random.seed(7); N = 240
FORMS = {'webp90': dict(format='WEBP', quality=90, method=4), 'webp80': dict(format='WEBP', quality=80, method=6), 'webp70': dict(format='WEBP', quality=70, method=6),
         'webp60': dict(format='WEBP', quality=60, method=6), 'avif70': dict(format='AVIF', quality=70, speed=6), 'avif60': dict(format='AVIF', quality=60, speed=6),
         'avif50': dict(format='AVIF', quality=50, speed=6), 'jxl80': dict(format='JXL', quality=80), 'webp-ll': dict(format='WEBP', lossless=True, quality=100, method=6)}
def score(a, b):
    pa, pb = f'/tmp/{os.getpid()}a.png', f'/tmp/{os.getpid()}b.png'; a.save(pa, compress_level=1); b.save(pb, compress_level=1)
    return ssimulacra2.compute_ssimulacra2(pa, pb)
def one(i):
    try:
        raw = get(J['objects'][O[i]], (int(F[i]), int(F[i] + S[i] - 1))); im = Image.open(io.BytesIO(raw)); im.load(); rgb = im.convert('RGB'); w, h = rgb.size
        a = np.asarray(rgb).astype(int); colour = float(np.abs(a - a.mean(2, keepdims=True)).mean()); lossless = b'VP8L' in raw[:64]
        row = dict(i=int(i), role=int(ROLE[i]), w=w, h=h, size=len(raw), lossless=lossless, colour=round(colour, 2)); pics = {}
        todo = dict(FORMS)
        big = rgb if max(w, h) >= 48 else rgb.resize((w * 3, h * 3), Image.NEAREST)
        for n, o in todo.items():
            if n == 'webp-ll' and w * h > 1.5e6: continue
            t = time.process_time(); b = io.BytesIO(); rgb.save(b, **o); row[n + '_t'] = round(time.process_time() - t, 3); row[n] = b.tell(); b.seek(0); back = Image.open(b).convert('RGB')
            crop = lambda p: p if w * h <= 1.5e6 else p.crop((w // 2 - 500, h // 2 - 500, w // 2 + 500, h // 2 + 500))
            if n != 'webp-ll': row[n + '_q'] = round(score(crop(big), crop(back if big is rgb else back.resize(big.size, Image.NEAREST))), 2)
        g = io.BytesIO(); rgb.convert('L').convert('RGB').save(g, format='WEBP', quality=80, method=6); row['webp80-grey'] = g.tell()
        return row
    except Exception as e: return dict(i=int(i), role=int(ROLE[i]), error=f'{type(e).__name__} {e}'[:120])
def area(key):
    """Of one page: the area its surroundings pictures cover, counted once, against the sum of them all."""
    d = json.loads(plain(get(key))); seen = {}
    for c in d.get('crops') or []:
        b, m = c.get('context_box'), c.get('context_image')
        if b and m: seen[m] = (b['x'], b['y'], b['w'], b['h'], (c.get('context_image_place') or [0, 0, 0])[2])
    if not seen: return None
    v = list(seen.values()); W = max(x + w for x, _, w, _, _ in v); H = max(y + h for _, y, _, h, _ in v); q = max(W, H) / 1500; g = np.zeros((int(H / q) + 2, int(W / q) + 2), bool)
    for x, y, w, h, _ in v: g[max(0, int(y / q)):int((y + h) / q) + 1, max(0, int(x / q)):int((x + w) / q) + 1] = True
    return len(v), sum(w * h for _, _, w, h, _ in v), float(g.sum()) * q * q, float(W) * H, sum(s for *_, s in v)
def main():
    names_ = J['roles']; todo = []
    for r in range(-1, len(names_)):
        at = np.flatnonzero(ROLE == r)
        if not len(at): continue
        # Weighted by bytes, so that the sample speaks for the storage; a third is drawn evenly.
        p = S[at] / S[at].sum(); rng = np.random.default_rng(r + 5); n = min(N, len(at))
        todo += list(set(rng.choice(at, n * 2 // 3, p=p).tolist() + rng.choice(at, n // 3).tolist()))
    print('sample', len(todo), flush=True)
    with mp.Pool(4) as pool: rows = list(pool.imap_unordered(one, todo, chunksize=4))
    ok = [r for r in rows if 'error' not in r]; print('errors', len(rows) - len(ok), [r for r in rows if 'error' in r][:3])
    cols = sorted({k for r in ok for k in r}); w = csv.DictWriter(open('out/forms.csv', 'w'), cols); w.writeheader(); w.writerows(ok)
    for r in range(-1, len(names_)):
        x = [a for a in ok if a['role'] == r]
        if not x: continue
        s = sum(a['size'] for a in x); print(f"\n== {'nothing' if r < 0 else names_[r]}: {len(x)}, median {int(np.median([a['w'] for a in x]))}x{int(np.median([a['h'] for a in x]))}, lossless {np.mean([a['lossless'] for a in x]):.2f}, colour {np.median([a['colour'] for a in x]):.1f}")
        for n in [*FORMS, 'webp80-grey']:
            y = [a for a in x if n in a]
            if y: print(f"{n:12} {sum(a[n] for a in y) / sum(a['size'] for a in y):.3f}", *( [f"q median {np.median([a[n + '_q'] for a in y]):.1f} low5 {np.percentile([a[n + '_q'] for a in y], 5):.1f}", f"s {np.mean([a[n + '_t'] for a in y]):.3f}"] if n + '_q' in y[0] else []))
    pages = {}
    for k, size in names('v3/pages/'):
        m = re.search(r'/(\d+)-(\d+)', k)
        if m and (m[1] not in pages or int(m[2]) > pages[m[1]][0]): pages[m[1]] = (int(m[2]), k)
    ks = [k for _, k in pages.values()]; random.shuffle(ks)
    with cf.ThreadPoolExecutor(12) as e: A = [a for a in e.map(area, ks[:6000]) if a]
    a = np.array(A); print('\npages with surroundings', len(a), 'pictures a page', a[:, 0].mean(), 'area stored / area covered', a[:, 1].sum() / a[:, 2].sum(), 'covered / page', a[:, 2].sum() / a[:, 3].sum(), 'MB a page', a[:, 4].mean() / 1e6, 'megapixels a page', a[:, 3].mean() / 1e6)
    np.save('out/area.npy', a)
if __name__ == '__main__': main()
