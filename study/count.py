"""What the image packs hold: pictures by role and size, records, and what no published page names. Reads only."""
import random, time
import collections, concurrent.futures as cf, gzip, json, multiprocessing as mp, os, re, sys, threading
import boto3, numpy as np
from botocore.config import Config
B = 'glyph-atlas'
_l = threading.local()
def s3():
    if not hasattr(_l, 'c'):
        _l.c = boto3.client('s3', endpoint_url=os.environ['R2_ENDPOINT'], aws_access_key_id=os.environ['R2_KEY'], aws_secret_access_key=os.environ['R2_SECRET'],
                            region_name='auto', config=Config(max_pool_connections=4, retries={'max_attempts': 8, 'mode': 'adaptive'}, read_timeout=120))
    return _l.c
def get(key, rng=None):
    a = {'Bucket': B, 'Key': key}
    if rng: a['Range'] = f'bytes={rng[0]}-{rng[1]}'
    for left in (4, 3, 2, 1, 0):
        try: return s3().get_object(**a)['Body'].read()
        except Exception:
            if not left: raise
            del _l.c; time.sleep(2)
def names(prefix):
    out, tok = [], None
    while True:
        r = s3().list_objects_v2(Bucket=B, Prefix=prefix, **({'ContinuationToken': tok} if tok else {}))
        out += [(o['Key'], o['Size']) for o in r.get('Contents', [])]; tok = r.get('NextContinuationToken')
        if not tok: return out
def plain(b): return gzip.decompress(b) if b[:2] == b'\x1f\x8b' else b
MEDIA = re.compile(rb'"(\w+)":\s*"(?:https://glyphatlas\.org)?/atlas/media/([0-9a-f]{64})\.webp"')
ANY = re.compile(rb'(?<![0-9a-f])([0-9a-f]{64})(?![0-9a-f])')
def shard(key):
    d = json.loads(plain(get(key))); p = key.split('/')[-1][:3]
    return d['objects'], [(int((p + k)[:16], 16), v[0], v[1], v[2]) for k, v in d['keys'].items()]
def bundle(key):
    """Fields that name pictures and records, by whether they belong to the crop as it is now or to an earlier version."""
    d = json.loads(plain(get(key))); media = []; recs = []; kinds = collections.Counter()
    def walk(x, path, now):
        if isinstance(x, dict):
            for k, v in x.items():
                if k in ('image', 'context_image', 'photo', 'page_image') and isinstance(v, str) and '/atlas/media/' in v:
                    media.append((('' if now else 'earlier ') + k, int(v.rsplit('/', 1)[1][:16], 16)))
                elif isinstance(v, list) and len(v) == 3 and isinstance(v[0], str) and v[0].startswith('packs/') and 'record' in k:
                    recs.append((now, v[0], v[1], v[2]))
                else: walk(v, path + (k,), now and k not in ('cuts', 'earlier', 'versions', 'history', 'previous'))
        elif isinstance(x, list):
            for v in x: 
                if isinstance(v, list) and len(v) == 3 and isinstance(v[0], str) and v[0].startswith('packs/'): recs.append((False, v[0], v[1], v[2]))
                else: walk(v, path, now)
    walk(d, (), True)
    return key, len(d.get('crops') or []), media, recs
def pack(a):
    """Records of one pack: which pictures they name."""
    name, places = a; b = get(name); out = []; bad = 0; n = 0
    for now, off, size in places:
        t = b[off:off + size]
        if t[:1] != b'{': bad += 1; continue
        n += size
        for f, h in MEDIA.findall(t): out.append(((b'' if now else b'earlier ') + b'record ' + f, int(h[:16], 16)))
    return name, len(b), n, bad, out
def head(a):
    name, size = a; h = get(name, (0, 31))
    return name, size, 'webp' if h[8:12] == b'WEBP' else 'gzip' if h[:2] == b'\x1f\x8b' else 'png' if h[1:4] == b'PNG' else 'jpeg' if h[:2] == b'\xff\xd8' else 'json' if h[:1] in b'{[' else h[:8].hex()
def scan(a):
    b = plain(get(a[0])); return a[0], [int(h[:16], 16) for h in ANY.findall(b)]
def run(fn, items, threads=12, chunk=8):
    with mp.Pool(4) as pool:
        yield from pool.imap_unordered(Threads(fn, threads), [items[i:i + chunk * threads] for i in range(0, len(items), chunk * threads)])
class Threads:
    def __init__(self, fn, n): self.fn, self.n = fn, n
    def __call__(self, part):
        with cf.ThreadPoolExecutor(self.n) as e: return list(e.map(self.fn, part))
LIMIT = int(os.environ.get('LIMIT', 0)); T0 = time.time()
_print = print
def print(*a, **k): _print(f'[{time.time() - T0:.0f}s]', *a, **k)
def main():
    os.makedirs('out', exist_ok=True); R = {}
    P = dict(names('packs/')); print('packs', len(P), sum(P.values()) / 1e9, flush=True)
    ob, K, O, F, S = {}, [], [], [], []
    for part in run(shard, [k for k, _ in names('v3/media/')], 8, 4):
        for objs, rows in part:
            ix = [ob.setdefault(o, len(ob)) for o in objs]; r = np.array(rows, dtype=np.uint64)
            K.append(r[:, 0]); O.append(np.array(ix)[r[:, 1].astype(int)].astype(np.int32)); F.append(r[:, 2].astype(np.int64)); S.append(r[:, 3].astype(np.int64))
    K, O, F, S = map(np.concatenate, (K, O, F, S)); o = np.argsort(K); K, O, F, S = K[o], O[o], F[o], S[o]
    print('pictures', len(K), S.sum() / 1e9, flush=True)
    pages = {}
    allpages = names('v3/pages/')
    for k, size in allpages:
        m = re.search(r'/(\d+)[-/](\d+)', k)
        if m and (m[1] not in pages or int(m[2]) > pages[m[1]][0]): pages[m[1]] = (int(m[2]), k)
    print('bundles', len(allpages), 'pages', len(pages), allpages[0][0], flush=True)
    if LIMIT: random.seed(3); pages = dict(random.sample(sorted(pages.items()), LIMIT))
    refs = collections.defaultdict(list); recs = collections.defaultdict(list); crops = 0
    for part in run(bundle, [k for _, k in pages.values()], 8, 4):
        for key, n, media, rr in part:
            crops += n
            for f, h in media: refs[f].append(h)
            for now, name, off, size in rr: recs[name].append((now, off, size))
    print('crops in bundles', crops, {k: len(v) for k, v in refs.items()}, 'record packs', len(recs), 'records', sum(map(len, recs.values())), flush=True)
    rb = pb = bad = 0
    for part in run(pack, [(n, v) for n, v in recs.items() if n in P], 2, 1):
        for name, size, n, b, out in part:
            pb += size; rb += n; bad += b
            for f, h in out: refs[f.decode()].append(h)
    print('record packs GB', pb / 1e9, 'named records GB', rb / 1e9, 'not json', bad, 'missing', [n for n in recs if n not in P][:5], flush=True)
    small = [] if LIMIT else [(k, s) for k, s in names('v3/') if not k.startswith(('v3/pages/', 'v3/media/', 'v3/votes/')) and s < 64e6] + [(k, s) for k, s in names('stemma/') + names('similar/current') + names('changelog/')]
    for part in run(scan, small, 8, 8):
        for key, hs in part: refs['file ' + '/'.join(key.split('/')[:2])].extend(hs)
    # A picture's role: the first of these that names it.
    order = sorted(refs, key=lambda f: ('earlier' in f, f.startswith('file'), 'context' in f, f))
    role = np.full(len(K), -1, np.int8); table = []
    for i, f in enumerate(order):
        h = np.unique(np.array(refs[f], np.uint64)); at = np.searchsorted(K, h); at[at == len(K)] = 0; at = at[K[at] == h]
        table.append((f, len(refs[f]), len(h), len(at), round(S[at].sum() / 1e9, 2), int((role[at] == -1).sum()), round(S[at][role[at] == -1].sum() / 1e9, 2)))
        role[at[role[at] == -1]] = i
    print('field | named | distinct | held | GB | first named here | GB')
    for t in table: print(*t, sep=' | ')
    print('named by nothing', int((role == -1).sum()), S[role == -1].sum() / 1e9, flush=True)
    used = set(ob) | set(recs)
    loose = [] if LIMIT else [(n, s) for n, s in P.items() if n not in used]; kinds = collections.Counter(); kb = collections.Counter(); L = []
    for part in run(head, loose, 8, 8):
        for n, s, k in part: kinds[k] += 1; kb[k] += s; L.append((n, s, k))
    print('packs named by nothing', len(loose), kinds, {k: round(v / 1e9, 2) for k, v in kb.items()})
    np.savez_compressed('out/inventory.npz', K=K, O=O, F=F, S=S, role=role)
    json.dump({'objects': list(ob), 'roles': order, 'table': table, 'loose': L, 'record_packs': {n: len(v) for n, v in recs.items()}}, open('out/inventory.json', 'w'))
if __name__ == "__main__": main()
