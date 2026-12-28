"""One page picture put together from the overlapping surroundings pictures of a page, against those pictures; and samples to look at."""
import io, json, os, random, re, collections, multiprocessing as mp
import numpy as np
from PIL import Image
import pillow_jxl  # noqa: F401
src = open('study/count.py').read().rsplit('\nif __name__', 1)[0]; exec(compile(src, 'count', 'exec'))
import ssimulacra2
def save(im, **o): b = io.BytesIO(); im.save(b, **o); return b.getvalue()
def load(b): return Image.open(io.BytesIO(b)).convert('RGB')
def score(a, b):
    p = [f'/tmp/{os.getpid()}{c}.png' for c in 'ab']; a.save(p[0], compress_level=1); b.save(p[1], compress_level=1); return ssimulacra2.compute_ssimulacra2(*p)
HOW = {'webp80': dict(format='WEBP', quality=80, method=6), 'webp90': dict(format='WEBP', quality=90, method=6), 'avif60': dict(format='AVIF', quality=60, speed=6), 'avif70': dict(format='AVIF', quality=70, speed=6)}
def page(key):
    d = json.loads(plain(get(key))); seen = {}
    for c in d.get('crops') or []:
        b, m, p = c.get('context_box'), c.get('context_image'), c.get('context_image_place')
        if b and m and p: seen[m] = (b, p)
    if len(seen) < 30: return None
    v = list(seen.values()); pics = [load(get(p[0], (p[1], p[1] + p[2] - 1))) for _, p in v]
    scales = [im.width / b['w'] for im, (b, _) in zip(pics, v)]; s = float(np.max(scales))
    if s > 1.02 or max(b['x'] + b['w'] for b, _ in v) > 9000: s = min(s, 1.0)
    W = int(max(b['x'] + b['w'] for b, _ in v) * s) + 2; H = int(max(b['y'] + b['h'] for b, _ in v) * s) + 2
    total = np.zeros((H, W, 3), np.float32); many = np.zeros((H, W, 1), np.float32)
    for im, (b, _), t in zip(pics, v, scales):
        x, y, w, h = (round(b[k] * s) for k in 'xywh'); a = np.asarray(im.resize((w, h), Image.LANCZOS) if im.size != (w, h) else im, np.float32)
        g = (t / s) ** 4; total[y:y + h, x:x + w] += a * g; many[y:y + h, x:x + w] += g
    mos = Image.fromarray(np.where(many > 0, total / np.maximum(many, 1e-6), 255).clip(0, 255).round().astype(np.uint8))
    out = dict(key=key, n=len(v), stored=sum(p[2] for _, p in v), scale=[round(float(q), 3) for q in np.percentile(scales, [0, 50, 100])], size=(W, H)); rng = random.Random(key); pick = rng.sample(range(len(v)), 5); keep = []
    for n, o in HOW.items():
        b = save(mos, **o); back = load(b); out[n] = len(b); q = []
        for i in pick:
            x, y, w, h = (round(v[i][0][k] * s) for k in 'xywh'); cut = back.crop((x, y, x + w, y + h)).resize(pics[i].size, Image.LANCZOS); c = pics[i].size; r = (max(0, c[0] // 2 - 250), max(0, c[1] // 2 - 250), min(c[0], c[0] // 2 + 250), min(c[1], c[1] // 2 + 250))
            q.append(score(pics[i].crop(r), cut.crop(r)))
            if i == pick[0]: keep = keep or [pics[i].crop(r)]; keep.append(cut.crop(r))
        out[n + '_q'] = [round(z, 1) for z in q]
    sheet = Image.new('RGB', (sum(k.width + 8 for k in keep), max(k.height for k in keep)), 'white'); x = 0
    for k in keep: sheet.paste(k, (x, 0)); x += k.width + 8
    sheet.save(f"small/page-{key.split('/')[-1].split('.')[0]}.webp", lossless=True); return out
def main():
    os.makedirs('small', exist_ok=True); pages = {}
    for k, size in names('v3/pages/'):
        m = re.search(r'/(\d+)-(\d+)', k)
        if m and (m[1] not in pages or int(m[2]) > pages[m[1]][0]): pages[m[1]] = (int(m[2]), k)
    ks = [k for _, k in sorted(pages.values())]; random.seed(11); random.shuffle(ks); R = []
    del _l.c
    with mp.Pool(4) as pool:
        for r in pool.imap_unordered(page, ks[:400]):
            if r: R.append(r); print(json.dumps(r), flush=True)
            if len(R) >= 40: pool.terminate(); break
    s = sum(r['stored'] for r in R); print('PAGES', len(R), 'stored MB', s / 1e6, {n: (round(sum(r[n] for r in R) / s, 4), round(float(np.median([q for r in R for q in r[n + '_q']])), 1), round(float(np.percentile([q for r in R for q in r[n + '_q']], 5)), 1), round(sum(r[n] for r in R) / len(R) / 1e6, 2)) for n in HOW})
    Z = np.load('out/inventory.npz'); J = json.load(open('out/inventory.json')); K, O, F, S, ROLE = (Z[k] for k in ('K', 'O', 'F', 'S', 'role')); rng = np.random.default_rng(4)
    FORM = {**HOW, 'avif50': dict(format='AVIF', quality=50, speed=6), 'jxl80': dict(format='JXL', quality=80)}
    for i, r in enumerate(J['roles']):
        if 'image' != r and r != 'photo' and r != 'record image': continue
        at = np.flatnonzero(ROLE == i)
        for j in rng.choice(at, 6, replace=False):
            im = load(get(J['objects'][O[j]], (int(F[j]), int(F[j] + S[j] - 1)))); w, h = im.size; box = (max(0, w // 2 - 200), max(0, h // 2 - 200), min(w, w // 2 + 200), min(h, h // 2 + 200)); tiles, note = [im.crop(box)], [f'now {S[j]}']
            for n, o in FORM.items(): b = save(im, **o); tiles.append(load(b).crop(box)); note.append(f'{n} {len(b)}')
            sheet = Image.new('RGB', (sum(t.width + 8 for t in tiles), tiles[0].height), 'white'); x = 0
            for t in tiles: sheet.paste(t, (x, 0)); x += t.width + 8
            name = f"small/{r.replace(' ', '-')}-{j}.webp"; sheet.save(name, lossless=True); print('SHEET', name, ' | '.join(note), flush=True)
if __name__ == '__main__': main()
