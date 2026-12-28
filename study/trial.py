"""Ten characters with their page picture in tiles, for a trial on a local copy of the site."""
import json, os, random, re, multiprocessing as mp
src = open('study/corpora.py').read().split('\ndef total(', 1)[0]; exec(compile(src, 'corpora', 'exec'))
BOOKS = ['yupian-yuan:231', 'guangyun-shaoxing:89', 'yayu-zilanguan:296', 'ancientdoc-leishu:yiwenleiju:p0029', 'hl:db756a349241476df2db53a0cfcd6cd6:77']
PAGES = ['822', '1124', '516', '1621', '760']
def book(name):
    P = collections.defaultdict(dict)
    for r in records(get(name)):
        q = (r.get('source') or {}).get('page_id')
        if q in BOOKS and r.get('context_image') and r.get('context_box'):
            p = place(r['context_image'])
            if p: P[q][r['context_image']] = (r['context_box'], p, {k: r.get(k) for k in ('id', 'char', 'crop_box', 'image', 'context_image')})
    return {k: list(v.values()) for k, v in P.items()}
def bundle_page(n):
    new = max(((int(re.search(r'-(\d+)', k)[1]), k) for k, _ in names(f'v3/pages/{n}-')), default=None); d = json.loads(plain(get(new[1]))); seen = {}
    for c in d['crops']:
        if c.get('context_box') and c.get('context_image') and c.get('context_image_place'):
            seen[c['context_image']] = (c['context_box'], c['context_image_place'], {k: c.get(k) for k in ('id', 'char', 'label', 'crop_box', 'image', 'context_image')})
    return n, list(seen.values())
def make(a):
    name, v = a; rng = random.Random(name); one = rng.choice([x for x in v if x[2].get('crop_box')]); v2 = [(b, p) for b, p, _ in v]; mos, pics, scales, s, cover = mosaic(v2); W, H = mos.size; d = 'small/' + re.sub(r'\W+', '_', name); os.makedirs(d, exist_ok=True); T = 256; at = 0; index = []
    with open(d + '/tiles.bin', 'wb') as f:
        for y in range((H + T - 1) // T):
            for x in range((W + T - 1) // T):
                b = save(mos.crop((x * T, y * T, min(W, (x + 1) * T), min(H, (y + 1) * T))), **HOW['webp90']); f.write(b); index.append([at, len(b)]); at += len(b)
    whole = save(mos, **HOW['webp90']); open(d + '/page.webp', 'wb').write(whole); b, p, r = one; now = get(p[0], (p[1], p[1] + p[2] - 1)); open(d + '/now.webp', 'wb').write(now)
    json.dump(dict(page=name, crop=r, context_box=b, scale=s, width=W, height=H, tile=T, across=(W + T - 1) // T, index=index), open(d + '/page.json', 'w')); return name, r['id'], r.get('char') or r.get('label'), len(now), len(whole), at, len(index), len(v)
def main():
    os.makedirs('small', exist_ok=True); random.seed(17); packs = list(J['record_packs']); random.shuffle(packs); todo = {}
    with mp.Pool(4) as pool:
        for P in pool.imap_unordered(book, packs[:120]):
            for k, v in P.items():
                if len(v) > len(todo.get(k, [])): todo[k] = v
        todo.update(pool.map(bundle_page, PAGES)); print({k: len(v) for k, v in todo.items()}, flush=True)
        for r in pool.imap_unordered(make, [(k, v[:600]) for k, v in todo.items() if v]): print(*r, flush=True)
if __name__ == '__main__': main()
