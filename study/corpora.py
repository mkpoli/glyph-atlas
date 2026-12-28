"""One page picture for 40 pages of the book corpora, and for both halves: tiles of a page picture against one file."""
import collections, io, json, os, random, re, subprocess, multiprocessing as mp
import numpy as np
from PIL import Image
src = open('study/mosaic.py').read().split('\ndef page(key)', 1)[0].replace('import pillow_jxl  # noqa: F401\n', ''); exec(compile(src, 'mosaic', 'exec'))
Z = np.load('out/inventory.npz'); J = json.load(open('out/inventory.json')); K, O, F, S, ROLE = (Z[k] for k in ('K', 'O', 'F', 'S', 'role')); OB = J['objects']
KEY = re.compile(r'([0-9a-f]{64})')
def place(url):
    m = KEY.search(url)
    if not m: return None
    k = int(m[1][:16], 16); i = int(np.searchsorted(K, np.uint64(k)))
    return (OB[O[i]], int(F[i]), int(S[i])) if i < len(K) and int(K[i]) == k else None
def records(b):
    t = b.decode('utf8', 'replace'); d = json.JSONDecoder(); i = 0
    while True:
        i = t.find('{"', i)
        if i < 0: return
        try: r, i = d.raw_decode(t, i); yield r
        except ValueError: i += 1
def mosaic(v):
    pics = [load(get(p[0], (p[1], p[1] + p[2] - 1))) for _, p in v]; scales = [im.width / b['w'] for im, (b, _) in zip(pics, v)]; s = min(float(np.max(scales)), 1.0) if max(b['x'] + b['w'] for b, _ in v) > 9000 or max(scales) > 1.02 else float(np.max(scales))
    W = int(max(b['x'] + b['w'] for b, _ in v) * s) + 2; H = int(max(b['y'] + b['h'] for b, _ in v) * s) + 2
    total = np.zeros((H, W, 3), np.float32); many = np.zeros((H, W, 1), np.float32)
    for im, (b, _), t in zip(pics, v, scales):
        x, y, w, h = (round(b[k] * s) for k in 'xywh'); a = np.asarray(im.resize((w, h), Image.LANCZOS) if im.size != (w, h) else im, np.float32); h, w = min(h, H - y), min(w, W - x)
        g = (t / s) ** 4; total[y:y + h, x:x + w] += a[:h, :w] * g; many[y:y + h, x:x + w] += g
    return Image.fromarray(np.where(many > 0, total / np.maximum(many, 1e-6), 255).clip(0, 255).round().astype(np.uint8)), pics, scales, s, float((many > 0).mean())
def measure(a):
    name, v = a; mos, pics, scales, s, cover = mosaic(v); W, H = mos.size; out = dict(page=name, n=len(v), stored=sum(p[2] for _, p in v), size=(W, H), scale=[round(float(q), 3) for q in np.percentile(scales, [0, 50, 100])], cover=round(cover, 3))
    rng = random.Random(name); pick = rng.sample(range(len(v)), min(5, len(v))); keep = []; view = rng.sample(range(len(v)), min(12, len(v)))
    out['cut_bytes'] = float(np.mean([v[i][1][2] for i in view])); out['cut_px'] = float(np.mean([v[i][0]['w'] * s for i in view]))
    for n, o in (('webp80', HOW['webp80']), ('webp90', HOW['webp90']), ('avif70', HOW['avif70'])):
        b = save(mos, **o); back = load(b); out[n] = len(b); q = []
        for i in pick:
            x, y, w, h = (round(v[i][0][k] * s) for k in 'xywh'); cut = back.crop((x, y, x + w, y + h)).resize(pics[i].size, Image.LANCZOS); c = pics[i].size; r = (max(0, c[0] // 2 - 250), max(0, c[1] // 2 - 250), min(c[0], c[0] // 2 + 250), min(c[1], c[1] // 2 + 250))
            q.append(score(pics[i].crop(r), cut.crop(r)))
            if i == pick[0]: keep = keep or [pics[i].crop(r)]; keep.append(cut.crop(r))
        out[n + '_q'] = [round(z, 1) for z in q]
    small = mos.resize((max(1, W * 1000 // max(W, H)), max(1, H * 1000 // max(W, H))), Image.LANCZOS); out['small1000'] = len(save(small, format='WEBP', quality=75, method=6))
    for t in (256, 384, 512, 768):
        z = {(x, y): len(save(mos.crop((x * t, y * t, min(W, (x + 1) * t), min(H, (y + 1) * t))), **HOW['webp90'])) for y in range((H + t - 1) // t) for x in range((W + t - 1) // t)}
        need = []; rows = []
        for i in view:
            x, y, w, h = (round(v[i][0][k] * s) for k in 'xywh'); xs = range(x // t, min(x + w - 1, W - 1) // t + 1); ys = range(y // t, min(y + h - 1, H - 1) // t + 1)
            need.append((len(xs) * len(ys), sum(z[a, b] for a in xs for b in ys))); rows.append(len(ys))
        out[f'tile{t}'] = [sum(z.values()), len(z), round(float(np.mean([a for a, _ in need])), 2), round(float(np.mean([b for _, b in need]))), round(float(np.mean(rows)), 2), max(b for _, b in need)]
    sheet = Image.new('RGB', (sum(k.width + 8 for k in keep), max(k.height for k in keep)), 'white'); x = 0
    for k in keep: sheet.paste(k, (x, 0)); x += k.width + 8
    sheet.save('small/corpus-' + re.sub(r'\W+', '_', name) + '.webp', lossless=True); return out
def books(name):
    """Pages with hosted surroundings among the records of one pack."""
    P = collections.defaultdict(dict)
    for r in records(get(name)):
        if r.get('context_image') and r.get('context_box'):
            p = place(r['context_image'])
            if p: P[(r.get('source') or {}).get('page_id')][r['context_image']] = (r['context_box'], p)
    return name, {k: list(v.values()) for k, v in P.items()}
def halves(key):
    d = json.loads(plain(get(key))); seen = {}
    for c in d.get('crops') or []:
        if c.get('context_box') and c.get('context_image') and c.get('context_image_place'): seen[c['context_image']] = (c['context_box'], c['context_image_place'])
    return key, list(seen.values())
def total(tag, R):
    s = sum(r['stored'] for r in R); print('TOTAL', tag, json.dumps(dict(pages=len(R), stored_mb=round(s / 1e6, 1), cut_kb=round(np.mean([r['cut_bytes'] for r in R]) / 1e3, 1), cover=round(float(np.mean([r['cover'] for r in R])), 3), small1000_kb=round(np.mean([r['small1000'] for r in R]) / 1e3, 1),
        **{n: [round(sum(r[n] for r in R) / s, 4), round(float(np.median(sum((r[n + '_q'] for r in R), []))), 1), round(float(np.percentile(sum((r[n + '_q'] for r in R), []), 5)), 1), round(np.mean([r[n] for r in R]) / 1e6, 2)] for n in ('webp80', 'webp90', 'avif70')},
        **{f'tile{t}': dict(of_stored=round(sum(r[f'tile{t}'][0] for r in R) / s, 4), tiles_page=round(np.mean([r[f'tile{t}'][1] for r in R]), 1), tiles_view=round(np.mean([r[f'tile{t}'][2] for r in R]), 1), kb_view=round(np.mean([r[f'tile{t}'][3] for r in R]) / 1e3, 1), kb_view_median=round(np.median([r[f'tile{t}'][3] for r in R]) / 1e3, 1), rows_view=round(np.mean([r[f'tile{t}'][4] for r in R]), 1)) for t in (256, 384, 512, 768)})), flush=True)
def main():
    os.makedirs('small', exist_ok=True); random.seed(17); packs = list(J['record_packs']); random.shuffle(packs); todo = []; seen = collections.Counter(); hold = collections.Counter()
    first = packs[:120]
    with mp.Pool(4) as pool:
        for name, P in pool.imap_unordered(books, first):
            for k, v in P.items():
                hold[str(k).split(':')[0]] += sum(p[2] for _, p in v)
            big = [(k, v) for k, v in P.items() if k and len(v) >= 30]; random.shuffle(big)
            if big: todo += [(k, v[:600]) for k, v in big[:2]]
        print('packs read', len(first), 'GB of surroundings by corpus', {k: round(n / 1e9, 2) for k, n in hold.most_common(20)}, 'pages to choose from', len(todo), flush=True)
        random.shuffle(todo); R = []
        for r in pool.imap_unordered(measure, todo[:40]): R.append(r); print(json.dumps(r), flush=True)
        total('book corpora', R); pages = {}
        for l in open('study/pages.lst'):
            m = re.match(r'(\d+)-(\d+)', l)
            if m and (m[1] not in pages or int(m[2]) > pages[m[1]][0]): pages[m[1]] = (int(m[2]), 'v3/pages/' + l.strip())
        ks = [k for _, k in sorted(pages.values())]; random.shuffle(ks); Q = []
        for key, v in pool.imap_unordered(halves, ks[:250]):
            if len(v) >= 30 and len(Q) < 24: Q.append((key.split('/')[-1][:-8], v))
        R = []
        for r in pool.imap_unordered(measure, Q): R.append(r); print(json.dumps(r), flush=True)
        total('page bundles', R)
if __name__ == '__main__': main()
