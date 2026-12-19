"""Edition stemma of the classical dictionaries: what /stemma shows, computed from headword crops.

Input is one ordered headword stream per edition (corpus crops, `kind = 1`, in reading order) plus
optional glyph vectors for a sample of shared headwords. Output is the JSON document the page reads:

- stage1: headword inventories per edition and per work, set distances, trees, MDS and MST;
- stage2: woodblock distances from glyph vectors (DINOv3 + 64x64 ink maps) and per-pair glyph pairs;
- stage3: headword order, parsimony-informative splits, variant-form substitutions and concordance.

Everything here is deterministic and free of I/O; scripts/build_edition_stemma.py feeds it.
"""
from __future__ import annotations

import hashlib
import math
import re
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

CROCKFORD = "0123456789abcdefghjkmnpqrstvwxyz"
PAGE_SHIFT = 24
SLOT_MASK = (1 << PAGE_SHIFT) - 1

MIN_UNIQUE_CHARS = 100  # editions below this are fragments and stay out of the cross-book matrices
LOW_COVERAGE = 0.35  # share of the work's headword union under which an edition is marked partial
VISUAL_SAMPLE = 80  # shared headwords compared glyph by glyph per work
MIN_ALIGNED = 10  # fewer headwords with a glyph in every edition leave the work without a glyph comparison
BOOTSTRAP_ITERS = 500
PAIR_DIVERGENT, PAIR_SIMILAR = 8, 6

# Edition id -> (work id, work title, family). Editions found in data/sources and on the site but not
# listed here join the work of a listed sibling copy from the same source file.
DICTIONARY_EDITIONS: dict[str, tuple[str, str, str]] = {
    "guangyun-chongxiu": ("guangyun", "廣韻", "rhyme"),
    "guangyun-siku": ("guangyun", "廣韻", "rhyme"),
    "guangyun-naj": ("guangyun", "廣韻", "rhyme"),
    "guangyun-jusong": ("guangyun", "廣韻", "rhyme"),
    "guangyun-photographs": ("guangyun", "廣韻", "rhyme"),
    "guangyun-song": ("guangyun", "廣韻", "rhyme"),
    "guangyun-ioc": ("guangyun", "廣韻", "rhyme"),
    "qieyun-wangsan-gugong": ("qieyun", "刊謬補缺切韻", "rhyme"),
    "jiyun-song": ("jiyun", "集韻", "rhyme"),
    "jiyun-wul": ("jiyun", "集韻", "rhyme"),
    "jiyun-tianyige": ("jiyun", "集韻", "rhyme"),
    "jiyun-qing": ("jiyun", "集韻", "rhyme"),
    "wuyin-jiyun-jin": ("wuyin-jiyun", "改併五音集韻", "rhyme"),
    "wuyin-jiyun-yuan": ("wuyin-jiyun", "改併五音集韻", "rhyme"),
    "wuyin-jiyun-ming": ("wuyin-jiyun", "改併五音集韻", "rhyme"),
    "yunhui-zhsy": ("yunhui", "古今韻會舉要", "rhyme"),
    "yunhui-ncl": ("yunhui", "古今韻會舉要", "rhyme"),
    "hongwu-zhengyun-commons": ("hongwu-zhengyun", "洪武正韻", "rhyme"),
    "zhongyuan-yinyun-njlib": ("zhongyuan-yinyun", "中原音韻", "rhyme"),
    "yupian-songben": ("yupian", "大廣益會玉篇", "radical"),
    "yupian-zecuntang": ("yupian", "大廣益會玉篇", "radical"),
    "yupian-shoryobu": ("yupian", "大廣益會玉篇", "radical"),
    "yupian-ming": ("yupian", "大廣益會玉篇", "radical"),
    "yupian-yuan": ("yupian", "大廣益會玉篇", "radical"),
    "yupian-jin": ("yupian", "大廣益會玉篇", "radical"),
    "leipian-naj": ("leipian", "類篇", "radical"),
    "leipian-shanghai": ("leipian", "類篇", "radical"),
    "leipian-zhsy": ("leipian", "類篇", "radical"),
    "leipian-guangxu": ("leipian", "類篇", "radical"),
    "leipian-qing": ("leipian", "類篇", "radical"),
    "longkan-koten": ("longkan", "龍龕手鏡", "radical"),
    "longkan-shanghai": ("longkan", "龍龕手鏡", "radical"),
    "longkan-nlk": ("longkan", "龍龕手鏡", "radical"),
    "longkan-song": ("longkan", "龍龕手鏡", "radical"),
    "longkan-goryeo": ("longkan", "龍龕手鏡", "radical"),
    "zihui-hyl": ("zihui", "字彙", "radical"),
    "zihui-edo": ("zihui", "字彙", "radical"),
    "zihui-naj": ("zihui", "字彙", "radical"),
    "zihuibu-hyl": ("zihuibu", "字彙補", "radical"),
    "zhengzitong-hyl": ("zhengzitong", "正字通", "radical"),
    "zhengzitong-naj": ("zhengzitong", "正字通", "radical"),
    "zhengzitong-nlc": ("zhengzitong", "正字通", "radical"),
    "kangxi-zidian-nlk": ("kangxi", "康熙字典", "radical"),
    "kangxi-zidian-wul": ("kangxi", "康熙字典", "radical"),
    "kangxi-zidian-nlk2": ("kangxi", "康熙字典", "radical"),
    "pianhai-npm-jin": ("pianhai", "改併五音類聚四聲篇海", "radical"),
    "hdic-krm": ("ruiju-myogisho", "類聚名義抄", "jp-dict"),
    "hdic-ktb": ("tenrei-bansho-myogi", "篆隷萬象名義", "jp-dict"),
    "hdic-tsj": ("shinsen-jikyo", "新撰字鏡", "jp-dict"),
    "ganlu-zishu-ndl": ("ganlu-zishu", "干祿字書", "orthography"),
    "wujing-wenzi-wul": ("wujing-wenzi", "五經文字", "orthography"),
    "peixi-nlc": ("peixi", "佩觿", "orthography"),
    "jiujing-ziyang-wul": ("jiujing-ziyang", "九經字樣", "orthography"),
    "guwen-sishengyun-wul": ("guwen-sishengyun", "古文四聲韻", "orthography"),
    "hanjian-naj": ("hanjian", "汗簡", "orthography"),
    "dainam-quac-am-tu-vi": ("dainam", "大南國音字彙", "vn-dict"),
}

EDITION_LABELS: dict[str, str] = {
    "guangyun-chongxiu": "大宋重修廣韻（四庫全書本）",
    "guangyun-siku": "原本廣韻（四庫全書本）",
    "guangyun-naj": "鉅宋廣韻 宋乾道五年刻本（內閣文庫）",
    "guangyun-jusong": "鉅宋廣韻 宋乾道五年刻本（上圖・卷四配元刻）",
    "guangyun-photographs": "張氏澤存堂本（早大・韻典網）",
    "guangyun-song": "大宋重修廣韻 宋刊本（日本國會）",
    "guangyun-ioc": "張氏澤存堂本（東大倉石文庫）",
    "qieyun-wangsan-gugong": "故宮唐寫本（宋濂跋・王三）",
    "jiyun-song": "宋刻本（國圖・再造善本）",
    "jiyun-wul": "清康熙揚州使院刊本（早大）",
    "jiyun-tianyige": "清影宋抄本（天一閣）",
    "jiyun-qing": "清康熙揚州使院刊本（國圖臺北）",
    "wuyin-jiyun-jin": "金崇慶元年荊珍刻本（國圖）",
    "wuyin-jiyun-yuan": "元前至元廿六年琴臺張仁刊本（國圖臺北）",
    "wuyin-jiyun-ming": "明成化大隆福寺刊本（國圖臺北）",
    "yunhui-zhsy": "元刻本（國圖・再造善本）",
    "yunhui-ncl": "明覆元刊本（國圖臺北）",
    "hongwu-zhengyun-commons": "四庫全書本",
    "zhongyuan-yinyun-njlib": "明王文璧增註刻本（南京圖）",
    "yupian-songben": "四庫薈要本（摛藻堂寫本）",
    "yupian-zecuntang": "清康熙張氏澤存堂刊本（東文研）",
    "yupian-shoryobu": "宋刊元補本（宮內廳書陵部）",
    "yupian-ming": "明宣德清江書堂刊本（日本國會）",
    "yupian-yuan": "元延祐圓沙書院刻本（國圖）",
    "yupian-jin": "金刻新修絫音引證群籍玉篇（國圖）",
    "leipian-naj": "清康熙揚州詩局刻本（內閣文庫）",
    "leipian-shanghai": "上海圖書館藏本（十五卷）",
    "leipian-zhsy": "清初毛氏汲古閣影宋抄本（國圖）",
    "leipian-guangxu": "清光緒姚覲元川東官舍刻本（國圖）",
    "leipian-qing": "清康熙揚州詩局刻本（天津圖）",
    "longkan-koten": "續古逸叢書影宋本（日本國會）",
    "longkan-shanghai": "彩繪舊抄本（上海圖）",
    "longkan-nlk": "(新修)龍龕手鑑（韓國國立中央圖書館）",
    "longkan-song": "宋刻本（國圖・再造善本）",
    "longkan-goryeo": "高麗本（日本國會）",
    "zihui-hyl": "明萬曆四十三年刊本（哈佛燕京）",
    "zihui-edo": "天明七年和刻本（內閣文庫）",
    "zihui-naj": "明刊清印本（內閣文庫）",
    "zihuibu-hyl": "清康熙五年刊本（哈佛燕京）",
    "zhengzitong-hyl": "清畏堂康熙廿四年序刊本（哈佛燕京）",
    "zhengzitong-naj": "清白鹿書院刊本（內閣文庫）",
    "zhengzitong-nlc": "清畏堂康熙刻本（國圖）",
    "kangxi-zidian-nlk": "清刻本四十冊（韓國國立中央圖）",
    "kangxi-zidian-wul": "清道光七年五雲堂重刊本（早大）",
    "kangxi-zidian-nlk2": "文久三年和刻附篆本三十九冊（韓國國立中央圖）",
    "hdic-krm": "觀智院本（HDIC）",
    "hdic-ktb": "高山寺本（HDIC）",
    "hdic-tsj": "天治本（HDIC）",
    "ganlu-zishu-ndl": "刻本（日本國會）",
    "wujing-wenzi-wul": "刻本（早大）",
    "peixi-nlc": "刻本（國圖）",
    "jiujing-ziyang-wul": "刻本（早大）",
    "guwen-sishengyun-wul": "刻本（早大）",
    "hanjian-naj": "刻本（內閣文庫）",
    "dainam-quac-am-tu-vi": "西貢鉛印本（1895–1896）",
}

UNICODE_REF_SPECS: list[tuple[str, str]] = [
    ("ref-uro", "Unicode URO (U+4E00–9FFF)"),
    ("ref-ext-a", "Unicode Ext.A (U+3400–4DBF)"),
    ("ref-ext-bj", "Unicode Ext.B–J (U+20000+)"),
    ("ref-unencoded", "Unencoded / IDS"),
]


def public_id(crop_id: int) -> str:
    """Crockford base-32 public crop id, as /crop/<id> uses."""
    if crop_id < 0:
        raise ValueError(f"negative crop_id: {crop_id}")
    if crop_id == 0:
        return "0"
    out = []
    while crop_id:
        crop_id, r = divmod(crop_id, 32)
        out.append(CROCKFORD[r])
    return "".join(reversed(out))


# ---------------------------------------------------------------------------------------------------
# Edition registry


@dataclass(frozen=True)
class EditionInfo:
    id: str
    work_id: str
    work_title: str
    family: str
    label: str
    holder: str
    printing: str
    dating: tuple[int, int, str] | None = None  # (start, end, label) of the copy in data/sources


def _source_copies(sources_dir: Path) -> list[tuple[str, str, dict[str, Any], dict[str, Any]]]:
    """(source file stem, corpus prefix, source dict, copy dict) for every copy in data/sources."""
    out: list[tuple[str, str, dict[str, Any], dict[str, Any]]] = []
    for path in sorted(sources_dir.glob("*.yaml")):
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        copies = data.get("copies")
        if not isinstance(copies, list):
            # A single-copy transcription (HDIC) is its own edition.
            if data.get("kind") == "transcription-corpus" and data.get("id"):
                out.append((path.stem, "", data, {"id": data["id"], "holder": data.get("publisher") or ""}))
            continue
        corpus = str(data.get("corpus") or data.get("id") or path.stem)
        for copy in copies:
            if isinstance(copy, dict) and copy.get("id"):
                out.append((path.stem, corpus, data, copy))
    return out


def edition_registry(sources_dir: Path, book_bases: Iterable[str]) -> dict[str, EditionInfo]:
    """Editions present on the site: the listed ones plus unlisted copies of the same sources."""
    bases = set(book_bases)
    copies = _source_copies(sources_dir)
    meta: dict[str, tuple[str, dict[str, Any], dict[str, Any]]] = {}
    for stem, corpus, data, copy in copies:
        meta[f"{corpus}-{copy['id']}" if corpus else copy["id"]] = (stem, data, copy)
        if stem == "dainam-quac-am-tu-vi":
            meta[corpus] = (stem, data, copy)

    work_of_stem: dict[str, tuple[str, str, str]] = {}
    for ed, (stem, _, _) in meta.items():
        if ed in DICTIONARY_EDITIONS:
            work_of_stem.setdefault(stem, DICTIONARY_EDITIONS[ed])

    registry: dict[str, EditionInfo] = {}
    for ed in sorted(bases):
        found = meta.get(ed)
        if ed in DICTIONARY_EDITIONS:
            work_id, work_title, family = DICTIONARY_EDITIONS[ed]
        elif found and found[0] in work_of_stem:
            work_id, work_title, family = work_of_stem[found[0]]
        else:
            continue
        copy = found[2] if found else {}
        holder = str(copy.get("holder") or copy.get("of") or "")
        printing = str(copy.get("printing") or copy.get("edition") or "")
        label = EDITION_LABELS.get(ed) or (f"{printing}（{holder}）" if printing and holder else printing or holder or ed)
        registry[ed] = EditionInfo(ed, work_id, work_title, family, label, holder, printing, copy_dating(copy))
    return registry


def copy_dating(copy: dict[str, Any]) -> tuple[int, int, str] | None:
    """The earliest dated entry of a copy's `dating` list, as (start, end, label)."""
    spans = [(int(d["start"]), int(d.get("end") or d["start"])) for d in copy.get("dating") or []
             if isinstance(d, dict) and d.get("start") is not None]
    if not spans:
        return None
    start, end = min(spans)
    return start, end, str(start) if start == end else f"{start}–{end}"


def book_base(book_key: str) -> str:
    """The edition part of a book key: `zhengzitong-hyl:10` -> `zhengzitong-hyl`."""
    return book_key.split(":", 1)[0]


def volume_of(book_key: str) -> tuple[int, str]:
    tail = book_key.split(":", 1)[1] if ":" in book_key else ""
    m = re.search(r"\d+", tail)
    return (int(m.group(0)) if m else 999999, tail)


def page_seq(page_key: str) -> int:
    tail = page_key.rsplit(":", 1)[-1]
    return int(tail) if tail.isdigit() else 0


# ---------------------------------------------------------------------------------------------------
# Inputs


@dataclass
class Headword:
    crop: int  # internal crop id (page << 24 | slot)
    volume: str
    char: str


@dataclass
class EditionData:
    info: EditionInfo
    volumes: int
    stream: list[Headword]  # reading order
    crops: int  # headword crops, labelled or not
    witness: dict[str, Any] | None = None  # witness_year, witness_year_to, witness_label, witness_kind

    @property
    def chars(self) -> set[str]:
        return {h.char for h in self.stream}

    def first_crop(self) -> dict[str, int]:
        first: dict[str, int] = {}
        for h in self.stream:
            first.setdefault(h.char, h.crop)
        return first


def witness_of(dates: list[tuple[int, int | None, str, str]]) -> dict[str, Any] | None:
    """Earliest dated witness of an edition's volumes, falling back to the composition date."""
    if not dates:
        return None
    items = sorted(((0 if axis == "witness" else 1, y0, y1 if y1 is not None else y0, label) for y0, y1, label, axis in dates))
    kind, y0, y1, label = items[0]
    return {"witness_year": y0, "witness_year_to": y1, "witness_label": label or str(y0),
            "witness_kind": "witness" if kind == 0 else "composed"}


# ---------------------------------------------------------------------------------------------------
# Trees and embeddings


def upgma_tree(labels: list[str], dist: list[list[float]]) -> dict[str, Any]:
    """Rooted UPGMA dendrogram in the viewer's node shape (`name`, `height`, `length`, `children`)."""
    n = len(labels)
    if n == 0:
        return {}
    if n == 1:
        return {"name": labels[0], "height": 0.0}
    clusters: dict[int, dict[str, Any]] = {
        i: {"node": {"name": labels[i], "height": 0.0}, "size": 1, "height": 0.0, "leaves": frozenset([labels[i]])}
        for i in range(n)
    }
    d = {(i, j): float(dist[i][j]) for i in range(n) for j in range(i + 1, n)}
    next_id = n
    while len(clusters) > 1:
        keys = sorted(clusters)
        best, pair = math.inf, (keys[0], keys[1])
        for ia, a in enumerate(keys):
            for b in keys[ia + 1:]:
                if d[(a, b)] < best:
                    best, pair = d[(a, b)], (a, b)
        a, b = pair
        ca, cb = clusters.pop(a), clusters.pop(b)
        h = max(best / 2.0, ca["height"], cb["height"])
        node = {"height": round(h, 5), "children": [
            {**ca["node"], "length": round(max(0.0, h - ca["height"]), 5)},
            {**cb["node"], "length": round(max(0.0, h - cb["height"]), 5)},
        ]}
        size = ca["size"] + cb["size"]
        for k in clusters:
            da, db = d[(min(a, k), max(a, k))], d[(min(b, k), max(b, k))]
            d[(k, next_id)] = (da * ca["size"] + db * cb["size"]) / size
        clusters[next_id] = {"node": node, "size": size, "height": h, "leaves": ca["leaves"] | cb["leaves"]}
        next_id += 1
    return next(iter(clusters.values()))["node"]


def nj_tree(labels: list[str], dist: list[list[float]], outgroup: str | None = None) -> dict[str, Any]:
    """Saitou–Nei neighbour joining, rooted on the outgroup's edge (first label when none)."""
    n = len(labels)
    if n == 0:
        return {}
    if n == 1:
        return {"name": labels[0], "length": 0.0}
    if n == 2:
        half = round(max(0.0, float(dist[0][1]) / 2.0), 5)
        return {"length": 0.0, "children": [{"name": labels[0], "length": half}, {"name": labels[1], "length": half}]}
    active = list(range(n))
    adj: dict[int, list[tuple[int, float]]] = defaultdict(list)
    dm = {(i, j): float(dist[i][j]) for i in range(n) for j in range(n)}
    next_id = n
    while len(active) > 2:
        k = len(active)
        r = {i: sum(dm[(i, j)] for j in active if j != i) for i in active}
        best, pair = math.inf, (active[0], active[1])
        for ii, i in enumerate(active):
            for j in active[ii + 1:]:
                q = (k - 2) * dm[(i, j)] - r[i] - r[j]
                if q < best:
                    best, pair = q, (i, j)
        i, j = pair
        dij = dm[(i, j)]
        li = max(0.0, 0.5 * dij + (r[i] - r[j]) / (2.0 * (k - 2)))
        lj = max(0.0, dij - li)
        u = next_id
        next_id += 1
        adj[u] += [(i, li), (j, lj)]
        adj[i].append((u, li))
        adj[j].append((u, lj))
        for m in active:
            if m not in (i, j):
                dm[(u, m)] = dm[(m, u)] = max(0.0, 0.5 * (dm[(i, m)] + dm[(j, m)] - dij))
        dm[(u, u)] = 0.0
        active = [x for x in active if x not in (i, j)] + [u]
    a, b = active
    dab = max(0.0, dm[(a, b)])
    adj[a].append((b, dab))
    adj[b].append((a, dab))

    root = labels.index(outgroup) if outgroup in labels else 0
    nbr, edge = adj[root][0]

    def build(node: int, parent: int, length: float) -> dict[str, Any]:
        out: dict[str, Any] = {"length": round(max(0.0, length), 5)}
        if node < n:
            out["name"] = labels[node]
        children = [build(c, node, w) for c, w in adj[node] if c != parent]
        if children:
            out["children"] = children
        return out

    half = round(edge / 2.0, 5)
    return {"length": 0.0, "children": [{"name": labels[root], "length": half}, build(nbr, root, half)]}


def tree_splits(node: dict[str, Any], leaves: frozenset[str]) -> set[frozenset[str]]:
    """Non-trivial splits of a tree, each as the side without the alphabetically first leaf."""
    first = min(leaves)
    splits: set[frozenset[str]] = set()

    def walk(nd: dict[str, Any]) -> frozenset[str]:
        if "children" not in nd:
            return frozenset([nd["name"]])
        below = frozenset().union(*(walk(c) for c in nd["children"]))
        if 1 < len(below) < len(leaves) - 1:
            splits.add(leaves - below if first in below else below)
        return below

    walk(node)
    return splits


def annotate_bootstrap(node: dict[str, Any], leaves: frozenset[str], counts: dict[frozenset[str], int], total: int) -> None:
    first = min(leaves)

    def walk(nd: dict[str, Any]) -> frozenset[str]:
        if "children" not in nd:
            return frozenset([nd["name"]])
        below = frozenset().union(*(walk(c) for c in nd["children"]))
        if 1 < len(below) < len(leaves) - 1:
            key = leaves - below if first in below else below
            nd["bootstrap"] = round(100.0 * counts.get(key, 0) / total, 1)
        return below

    walk(node)


def mst(ids: list[str], dist: list[list[float]]) -> list[dict[str, Any]]:
    """Prim's minimum spanning tree."""
    n = len(ids)
    if n < 2:
        return []
    inside = [False] * n
    inside[0] = True
    edges = []
    for _ in range(n - 1):
        best, bu, bv = math.inf, -1, -1
        for u in range(n):
            if inside[u]:
                for v in range(n):
                    if not inside[v] and dist[u][v] < best:
                        best, bu, bv = float(dist[u][v]), u, v
        inside[bv] = True
        edges.append({"source": ids[bu], "target": ids[bv], "distance": round(best, 5)})
    return edges


def mds_2d(dist: list[list[float]]) -> list[list[float]]:
    """Classical MDS (principal coordinates) in two dimensions."""
    import numpy as np

    n = len(dist)
    if n < 3:
        return [[float(i), 0.0] for i in range(n)]
    d = np.asarray(dist, dtype=float)
    d = 0.5 * (d + d.T)
    np.fill_diagonal(d, 0.0)
    h = np.eye(n) - np.ones((n, n)) / n
    b = -0.5 * h @ (d ** 2) @ h
    vals, vecs = np.linalg.eigh(b)
    idx = np.argsort(vals)[::-1][:2]
    coords = vecs[:, idx] * np.sqrt(np.maximum(vals[idx], 0.0))
    # Fix the eigenvectors' signs so a rebuild on the same data draws the same map.
    for k in range(coords.shape[1]):
        col = coords[:, k]
        if col[int(np.argmax(np.abs(col)))] < 0:
            coords[:, k] = -col
    return [[round(float(x), 4), round(float(y), 4)] for x, y in coords]


def mantel(a: list[list[float]], b: list[list[float]]) -> float | None:
    """Pearson r between the upper triangles of two distance matrices."""
    import numpy as np

    n = len(a)
    if n < 3 or len(b) != n:
        return None
    iu = np.triu_indices(n, k=1)
    va, vb = np.asarray(a, dtype=float)[iu], np.asarray(b, dtype=float)[iu]
    if np.std(va) < 1e-9 or np.std(vb) < 1e-9:
        return None
    return round(float(np.corrcoef(va, vb)[0, 1]), 4)


def r4(mat: list[list[float]], digits: int = 4) -> list[list[float]]:
    return [[round(float(v), digits) for v in row] for row in mat]


# ---------------------------------------------------------------------------------------------------
# Stage 1: headword inventories


def classify_unicode_ref(ch: str) -> str:
    if len(ch) != 1:
        return "ref-unencoded"
    cp = ord(ch)
    if 0x4E00 <= cp <= 0x9FFF:
        return "ref-uro"
    if 0x3400 <= cp <= 0x4DBF:
        return "ref-ext-a"
    if cp >= 0x20000:
        return "ref-ext-bj"
    return "ref-unencoded"


def compute_unicode_refs(work_char_sets: list[set[str]]) -> list[dict[str, Any]]:
    counts = [Counter(classify_unicode_ref(c) for c in chars) for chars in work_char_sets]
    totals = [len(chars) or 1 for chars in work_char_sets]
    return [
        {"id": ref, "label": label, "values": [round(c.get(ref, 0) / t, 4) for c, t in zip(counts, totals)]}
        for ref, label in UNICODE_REF_SPECS
    ]


def set_distances(char_sets: dict[str, set[str]], ids: list[str]) -> dict[str, list[list[float]]]:
    """Jaccard, overlap (Szymkiewicz–Simpson), IDF-weighted cosine, containment and shared counts."""
    n = len(ids)
    df: Counter[str] = Counter()
    for eid in ids:
        df.update(char_sets[eid])
    idf = {ch: math.log((n + 1.0) / (cnt + 1.0)) + 1.0 for ch, cnt in df.items()}
    norms = {eid: math.sqrt(sum(idf[ch] ** 2 for ch in char_sets[eid])) or 1.0 for eid in ids}
    jac = [[0.0] * n for _ in range(n)]
    ovl = [[0.0] * n for _ in range(n)]
    cos = [[0.0] * n for _ in range(n)]
    con = [[0.0] * n for _ in range(n)]
    shared = [[0] * n for _ in range(n)]
    for i in range(n):
        si = char_sets[ids[i]]
        shared[i][i] = len(si)
        con[i][i] = 1.0
        for j in range(i + 1, n):
            sj = char_sets[ids[j]]
            inter = si & sj
            k = len(inter)
            shared[i][j] = shared[j][i] = k
            union = len(si) + len(sj) - k
            jac[i][j] = jac[j][i] = max(0.0, 1.0 - (k / union if union else 0.0))
            low = min(len(si), len(sj))
            ovl[i][j] = ovl[j][i] = max(0.0, 1.0 - (k / low if low else 0.0))
            dot = sum(idf[ch] ** 2 for ch in inter)
            cos[i][j] = cos[j][i] = max(0.0, 1.0 - dot / (norms[ids[i]] * norms[ids[j]]))
            con[i][j] = k / len(si) if si else 0.0
            con[j][i] = k / len(sj) if sj else 0.0
    return {"jaccard": jac, "overlap": ovl, "idf_cosine": cos, "containment": con, "shared": shared}


def _analysis(char_sets: dict[str, set[str]], ids: list[str]) -> dict[str, Any]:
    m = set_distances(char_sets, ids)
    return {
        "idf_cosine": r4(m["idf_cosine"]),
        "overlap": r4(m["overlap"]),
        "jaccard": r4(m["jaccard"]),
        "containment": r4(m["containment"]),
        "shared": m["shared"],
        "upgma_idf": upgma_tree(ids, m["idf_cosine"]),
        "nj_idf": nj_tree(ids, m["idf_cosine"]),
        "upgma_overlap": upgma_tree(ids, m["overlap"]),
        "mds_2d": mds_2d(m["idf_cosine"]),
        "mst": mst(ids, m["idf_cosine"]),
    }


def pick_outgroup(editions: list[str], witness: dict[str, dict[str, Any] | None]) -> tuple[str | None, str | None]:
    """The earliest surviving witness roots NJ trees; composition dates count only when none is dated."""
    dated = [(w["witness_year"], w["witness_year_to"], ed, w["witness_label"], w["witness_kind"])
             for ed in editions if (w := witness.get(ed)) and w.get("witness_year") is not None]
    pool = [d for d in dated if d[4] == "witness"] or dated
    if not pool:
        return None, None
    _, _, ed, label, _ = min(pool)
    return ed, label


def build_stage1(editions: list[EditionData]) -> dict[str, Any]:
    kept = [e for e in editions if len(e.chars) >= MIN_UNIQUE_CHARS]
    kept.sort(key=lambda e: e.info.id)
    char_sets = {e.info.id: e.chars for e in kept}
    work_editions: dict[str, list[EditionData]] = defaultdict(list)
    for e in kept:
        work_editions[e.info.work_id].append(e)
    work_chars = {w: set().union(*(e.chars for e in eds)) for w, eds in work_editions.items()}

    ed_rows = []
    for e in kept:
        union = len(work_chars[e.info.work_id]) or 1
        coverage = round(len(e.chars) / union, 4)
        row: dict[str, Any] = {
            "id": e.info.id, "work_id": e.info.work_id, "work_title": e.info.work_title, "family": e.info.family,
            "label": e.info.label, "full_label": f"{e.info.work_title}・{e.info.label}", "holder": e.info.holder,
            "printing": e.info.printing, "volumes": e.volumes, "crops": e.crops, "unique_chars": len(e.chars),
            "coverage_pct": coverage, "low_coverage": coverage < LOW_COVERAGE,
        }
        if e.witness:
            row.update(e.witness)
        ed_rows.append(row)
    eids = [e.info.id for e in kept]

    works = []
    for wid in sorted(work_editions):
        eds = work_editions[wid]
        works.append({
            "id": wid, "title": eds[0].info.work_title, "family": eds[0].info.family,
            "edition_count": len(eds), "editions": [e.info.id for e in eds],
            "unique_chars": len(work_chars[wid]), "total_crops": sum(e.crops for e in eds),
        })
    wids = [w["id"] for w in works]
    work_analysis = _analysis(work_chars, wids)
    work_analysis["unicode_refs"] = compute_unicode_refs([work_chars[w] for w in wids])

    witness = {e.info.id: e.witness for e in kept}
    per_work: dict[str, Any] = {}
    for w in works:
        ids = w["editions"]
        if len(ids) < 2:
            continue
        m = set_distances(char_sets, ids)
        df: Counter[str] = Counter()
        for eid in ids:
            df.update(char_sets[eid])
        uniq = {eid: sorted(ch for ch in char_sets[eid] if df[ch] == 1) for eid in ids}
        exclusives = []
        if len(ids) >= 3:
            for i in range(len(ids)):
                for j in range(i + 1, len(ids)):
                    ex = sorted(ch for ch in char_sets[ids[i]] & char_sets[ids[j]] if df[ch] == 2)
                    if ex:
                        exclusives.append({"a": ids[i], "b": ids[j], "count": len(ex), "sample": ex[:15]})
            exclusives.sort(key=lambda x: (-x["count"], x["a"], x["b"]))
        outgroup, outgroup_label = pick_outgroup(ids, witness)
        per_work[w["id"]] = {
            "work_id": w["id"], "title": w["title"], "editions": ids,
            "shared_all_count": sum(1 for c in df.values() if c == len(ids)),
            "shared_most_count": sum(1 for c in df.values() if c >= max(2, len(ids) - 1)),
            "shared_2plus_count": sum(1 for c in df.values() if c >= 2),
            "jaccard": r4(m["jaccard"]), "overlap": r4(m["overlap"]), "idf_cosine": r4(m["idf_cosine"]),
            "containment": r4(m["containment"]), "shared": m["shared"],
            "upgma_idf": upgma_tree(ids, m["idf_cosine"]),
            "nj_idf": nj_tree(ids, m["idf_cosine"], outgroup=outgroup),
            "upgma_overlap": upgma_tree(ids, m["overlap"]),
            "unique_per_edition": {eid: {"count": len(u), "sample": u[:25]} for eid, u in uniq.items()},
            "pair_exclusives": exclusives[:10],
            "outgroup": outgroup, "outgroup_label": outgroup_label,
        }

    return {
        "editions": ed_rows, "edition_ids": eids, "edition_analysis": _analysis(char_sets, eids),
        "works": works, "work_ids": wids, "work_analysis": work_analysis, "per_work": per_work,
    }


# ---------------------------------------------------------------------------------------------------
# Stage 3: order, splits, variants


def fenwick_inversions(arr: list[int]) -> int:
    """Inversions of a sequence in O(m log m)."""
    ranks = {v: i + 1 for i, v in enumerate(sorted(set(arr)))}
    bit = [0] * (len(ranks) + 1)
    inv = 0
    for idx, v in enumerate(arr):
        r = ranks[v]
        s, x = 0, r
        while x > 0:
            s += bit[x]
            x -= x & -x
        inv += idx - s
        x = r
        while x < len(bit):
            bit[x] += 1
            x += x & -x
    return inv


def compute_coverage_safe_parsimony(editions: list[str], ed_chars: dict[str, set[str]]) -> tuple[list[list[float]], int]:
    """Jaccard on parsimony-informative headwords (present in 2..n-2 editions); shared absence never counts."""
    n = len(editions)
    presence: Counter[str] = Counter()
    for ed in editions:
        presence.update(ed_chars[ed])
    informative = {ch for ch, k in presence.items() if 2 <= k <= max(2, n - 2)}
    sets = [ed_chars[ed] & informative for ed in editions]
    mat = [[0.0] * n for _ in range(n)]
    for i in range(n):
        for j in range(i + 1, n):
            union = len(sets[i] | sets[j])
            mat[i][j] = mat[j][i] = round(1.0 - len(sets[i] & sets[j]) / union, 4) if union else 0.0
    return mat, len(informative)


def compute_variant_substitutions(
    editions: list[str],
    ed_char_crops: dict[str, dict[str, str]],
    head_of: Callable[[str], str],
    outgroup: str | None = None,
) -> dict[str, Any]:
    """Distance from 字種 families printed with disjoint forms; immune to how much of each edition is cut."""
    n = len(editions)
    families: dict[str, dict[int, set[str]]] = defaultdict(lambda: defaultdict(set))
    for i, ed in enumerate(editions):
        for ch in ed_char_crops[ed]:
            families[head_of(ch)][i].add(ch)
    informative = [(h, by) for h, by in sorted(families.items()) if len(by) >= 2 and len(set().union(*by.values())) >= 2]
    mat = [[0.0] * n for _ in range(n)]
    for i in range(n):
        for j in range(i + 1, n):
            shared = diff = 0
            for _, by in informative:
                if i in by and j in by:
                    shared += 1
                    diff += by[i].isdisjoint(by[j])
            mat[i][j] = mat[j][i] = round(diff / shared, 4) if shared else 0.0
    critical = []
    for head, by in informative:
        form_eds: dict[str, list[str]] = defaultdict(list)
        for i, forms in sorted(by.items()):
            form_eds[min(forms)].append(editions[i])
        if len(form_eds) < 2:
            continue
        ordered = sorted(form_eds.items(), key=lambda kv: (-len(kv[1]), kv[0]))
        critical.append((
            (-len(by), -min(len(ordered[0][1]), len(ordered[1][1])), head),
            {"head": head, "forms": [
                {"form": f, "editions": eds, "crops": {ed: ed_char_crops[ed][f] for ed in eds if f in ed_char_crops[ed]}}
                for f, eds in ordered
            ]},
        ))
    critical.sort(key=lambda t: t[0])
    return {
        "variant_sub_dist": mat,
        "nj_variant": nj_tree(editions, mat, outgroup=outgroup),
        "upgma_variant": upgma_tree(editions, mat),
        "variant_sub_count": len(informative),
        "critical_variants": [c for _, c in critical[:25]],
    }


def build_stage3(
    stage1: dict[str, Any],
    by_id: dict[str, EditionData],
    head_of: Callable[[str], str],
    visual: dict[str, Any],
) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for wid, pw in stage1["per_work"].items():
        ids = pw["editions"]
        n = len(ids)
        streams = {eid: by_id[eid].stream for eid in ids}
        counts = {eid: Counter(h.char for h in streams[eid]) for eid in ids}
        # Position of each headword printed once in an edition: (volume, index in reading order).
        uniq = {eid: {h.char: (h.volume, k) for k, h in enumerate(streams[eid]) if counts[eid][h.char] == 1} for eid in ids}
        first = {eid: by_id[eid].first_crop() for eid in ids}
        char_vols = {eid: defaultdict(set) for eid in ids}
        for eid in ids:
            for h in streams[eid]:
                char_vols[eid][h.char].add(h.volume)
        layout = {
            eid: {"volumes": by_id[eid].volumes, "crops": len(streams[eid]), "unique_chars": len(counts[eid]),
                  "single_occ_chars": len(uniq[eid])}
            for eid in ids
        }

        order = [[0.0] * n for _ in range(n)]
        local = [[0.0] * n for _ in range(n)]
        vshift = [[0.0] * n for _ in range(n)]
        shared_uniq = [[0] * n for _ in range(n)]
        for i in range(n):
            for j in range(i + 1, n):
                pi, pj = uniq[ids[i]], uniq[ids[j]]
                common = sorted(set(pi) & set(pj), key=lambda c: pi[c][1])
                m = len(common)
                shared_uniq[i][j] = shared_uniq[j][i] = m
                if m < 2:
                    continue
                order[i][j] = order[j][i] = fenwick_inversions([pj[c][1] for c in common]) / (m * (m - 1) / 2.0)
                rank_j = {c: k for k, c in enumerate(sorted(common, key=lambda c: pj[c][1]))}
                checked = swaps = 0
                for k in range(m - 1):
                    r1, r2 = rank_j[common[k]], rank_j[common[k + 1]]
                    if abs(r1 - r2) <= 30:
                        checked += 1
                        swaps += r1 > r2
                local[i][j] = local[j][i] = swaps / checked if checked else 0.0
                vshift[i][j] = vshift[j][i] = sum(1 for c in common if pi[c][0] != pj[c][0]) / m

        near: set[tuple[str, str]] = set()
        for eid in ids:
            seq = [h.char for h in streams[eid] if h.char in uniq[eid]]
            for k, c1 in enumerate(seq):
                for c2 in seq[k + 1:k + 6]:
                    if c1 != c2:
                        near.add((c1, c2) if c1 < c2 else (c2, c1))
        min_side = 2 if n >= 4 else 1
        inversions = []
        for c1, c2 in sorted(near):
            pos, neg, gaps = [], [], []
            for eid in ids:
                up = uniq[eid]
                if c1 in up and c2 in up and up[c1][0] == up[c2][0]:
                    (pos if up[c1][1] < up[c2][1] else neg).append(eid)
                    gaps.append(abs(up[c1][1] - up[c2][1]))
            if len(pos) >= min_side and len(neg) >= min_side and max(gaps) <= 40:
                inversions.append({
                    "a": c1, "b": c2, "a_before_b": pos, "b_before_a": neg,
                    "crops_a": {eid: public_id(first[eid][c1]) for eid in pos + neg},
                    "max_gap": int(max(gaps)), "score": min(len(pos), len(neg)) * (len(pos) + len(neg)),
                })
        inversions.sort(key=lambda x: (-x["score"], x["max_gap"], x["a"], x["b"]))
        critical_inv, seen = [], set()
        for item in inversions:
            if item["a"] in seen or item["b"] in seen:
                continue
            critical_inv.append(item)
            seen |= {item["a"], item["b"]}
            if len(critical_inv) >= 20:
                break

        present: dict[str, list[str]] = defaultdict(list)
        for eid in ids:
            for ch in counts[eid]:
                present[ch].append(eid)
        splits: dict[tuple[str, ...], list[str]] = defaultdict(list)
        for ch, eds in present.items():
            if (n >= 4 and 2 <= len(eds) <= n - 2) or (n == 3 and len(eds) == 2):
                splits[tuple(sorted(eds))].append(ch)
        top_splits = [
            {"present": list(p), "absent": sorted(set(ids) - set(p)), "count": len(chs), "sample": sorted(chs)[:18]}
            for p, chs in sorted(splits.items(), key=lambda kv: (-len(kv[1]), kv[0]))[:12]
        ]
        if n >= 3:
            parsimony, informative_count = compute_coverage_safe_parsimony(ids, {eid: set(counts[eid]) for eid in ids})
        else:  # two editions have no parsimony-informative headword; their set distance stands in
            parsimony, informative_count = pw["jaccard"], 0

        vol_shifts = []
        for ch, eds in sorted(present.items()):
            if len(eds) < (3 if n >= 4 else 2):
                continue
            vol_map = {eid: next(iter(char_vols[eid][ch])) for eid in eds if len(char_vols[eid][ch]) == 1}
            if len(vol_map) >= 2 and len(set(vol_map.values())) >= 2 and (n < 4 or max(Counter(vol_map.values()).values()) >= 2):
                vol_shifts.append({"char": ch, "volumes": vol_map, "n_editions": len(vol_map),
                                   "crops": {eid: public_id(first[eid][ch]) for eid in vol_map}})
        vol_shifts.sort(key=lambda x: (-x["n_editions"], x["char"]))

        l_max = max(max(row) for row in local) or 1.0
        p_max = max(max(row) for row in parsimony) or 1.0
        combined = [[0.0 if i == j else 0.5 * local[i][j] / l_max + 0.5 * parsimony[i][j] / p_max for j in range(n)]
                    for i in range(n)]
        outgroup = pw.get("outgroup")

        vis = visual.get(wid)
        concordance: dict[str, Any] = {"mantel_order_vs_visual": None, "mantel_parsimony_vs_visual": None,
                                       "mantel_combined_vs_visual": None, "anomalies": []}
        if vis:
            vm = vis["combined_dist"]
            concordance["mantel_order_vs_visual"] = mantel(local, vm)
            concordance["mantel_parsimony_vs_visual"] = mantel(parsimony, vm)
            concordance["mantel_combined_vs_visual"] = mantel(combined, vm)
            if n >= 3:
                v_max = max(max(row) for row in vm) or 1.0
                s_max = max(max(row) for row in combined) or 1.0
                anomalies = []
                for i in range(n):
                    for j in range(i + 1, n):
                        vn, sn = vm[i][j] / v_max, combined[i][j] / s_max
                        if abs(vn - sn) >= 0.22:
                            anomalies.append({"a": ids[i], "b": ids[j], "visual_norm": round(vn, 3), "struct_norm": round(sn, 3),
                                              "gap": round(vn - sn, 3),
                                              "kind": "text_close_visual_far" if vn > sn else "visual_close_text_far"})
                anomalies.sort(key=lambda x: -abs(x["gap"]))
                concordance["anomalies"] = anomalies[:6]

        ed_char_crops = {eid: {ch: public_id(cid) for ch, cid in first[eid].items()} for eid in ids}
        out[wid] = {
            "work_id": wid, "title": pw["title"], "editions": ids, "layout": layout,
            "shared_uniq_counts": shared_uniq,
            "order_kendall_dist": r4(order, 5), "local_swap_rate": r4(local, 5), "vol_shift_rate": r4(vshift),
            "parsimony_dist": parsimony, "structural_combined": r4(combined),
            "nj_structural": nj_tree(ids, combined, outgroup=outgroup), "upgma_structural": upgma_tree(ids, combined),
            "nj_order": nj_tree(ids, local, outgroup=outgroup), "upgma_order": upgma_tree(ids, local),
            "nj_parsimony": nj_tree(ids, parsimony, outgroup=outgroup), "upgma_parsimony": upgma_tree(ids, parsimony),
            "informative_site_count": informative_count, "top_splits": top_splits, "critical_inversions": critical_inv,
            "vol_shifts_count": len(vol_shifts), "vol_shifts_sample": vol_shifts[:15], "concordance": concordance,
            **compute_variant_substitutions(ids, ed_char_crops, head_of, outgroup=outgroup),
        }
    return out


# ---------------------------------------------------------------------------------------------------
# Stage 2: woodblock glyph comparison


def is_single_han(s: str) -> bool:
    if len(s) != 1:
        return False
    cp = ord(s)
    return 0x3400 <= cp <= 0x9FFF or 0x20000 <= cp <= 0x323AF or 0xF900 <= cp <= 0xFAFF


def visual_sample(shared: Iterable[str], n: int = VISUAL_SAMPLE) -> list[str]:
    """A sample of shared headwords that a growing corpus disturbs little: smallest hashes win."""
    pool = sorted(shared)
    han = [c for c in pool if is_single_han(c)]
    pool = han if len(han) >= n else pool
    return sorted(pool, key=lambda c: hashlib.sha1(c.encode("utf-8")).hexdigest())[:n]


def visual_requests(stage1: dict[str, Any], by_id: dict[str, EditionData]) -> dict[str, dict[str, dict[str, int]]]:
    """work -> edition -> sampled headword -> crop id whose glyph the visual stage compares."""
    out: dict[str, dict[str, dict[str, int]]] = {}
    for wid, pw in stage1["per_work"].items():
        ids = pw["editions"]
        first = {eid: by_id[eid].first_crop() for eid in ids}
        shared = set.intersection(*(set(first[eid]) for eid in ids))
        sample = visual_sample(shared)
        out[wid] = {eid: {ch: first[eid][ch] for ch in sample} for eid in ids}
    return out


@dataclass
class Glyph:
    dino: Any  # L2-normalised DINOv3 feature
    ink: Any  # L2-normalised 64x64 ink density
    image: str  # served image of the crop as compared


def build_stage2(
    stage1: dict[str, Any],
    requests: dict[str, dict[str, dict[str, int]]],
    glyphs: dict[int, Glyph],
    seed: int = 42,
) -> dict[str, Any]:
    import numpy as np

    out: dict[str, Any] = {}
    for wid, pw in stage1["per_work"].items():
        ids = pw["editions"]
        n = len(ids)
        req = requests[wid]
        sample = sorted(set().union(*(req[eid].keys() for eid in ids)), key=lambda c: hashlib.sha1(c.encode("utf-8")).hexdigest())
        # Only headwords with a glyph in every edition: a pair without glyphs must not read as identical.
        chars = [ch for ch in sample if all(req[eid].get(ch) in glyphs for eid in ids)]
        if len(chars) < MIN_ALIGNED:
            continue
        m = len(chars)
        dino = np.full((m, n, n), np.nan)
        ink = np.full((m, n, n), np.nan)
        for c, ch in enumerate(chars):
            for i in range(n):
                gi = glyphs.get(req[ids[i]].get(ch, -1))
                if gi is None:
                    continue
                dino[c, i, i] = ink[c, i, i] = 0.0
                for j in range(i + 1, n):
                    gj = glyphs.get(req[ids[j]].get(ch, -1))
                    if gj is None:
                        continue
                    dino[c, i, j] = dino[c, j, i] = max(0.0, 1.0 - float(np.dot(gi.dino, gj.dino)))
                    ink[c, i, j] = ink[c, j, i] = max(0.0, 1.0 - float(np.dot(gi.ink, gj.ink)))
        comb = 0.7 * dino + 0.3 * ink

        def mean(t: Any) -> list[list[float]]:
            with np.errstate(all="ignore"):
                mat = np.nan_to_num(np.nanmean(t, axis=0), nan=0.0)
            np.fill_diagonal(mat, 0.0)
            return r4(mat.tolist())

        dino_m, ink_m, comb_m = mean(dino), mean(ink), mean(comb)
        outgroup = pw.get("outgroup")
        nj_comb, up_comb = nj_tree(ids, comb_m, outgroup=outgroup), upgma_tree(ids, comb_m)
        if n >= 4 and m >= 15:
            rng = np.random.default_rng(seed)
            leaves = frozenset(ids)
            nj_counts: Counter[frozenset[str]] = Counter()
            up_counts: Counter[frozenset[str]] = Counter()
            for _ in range(BOOTSTRAP_ITERS):
                boot = mean(comb[rng.integers(0, m, size=m)])
                nj_counts.update(tree_splits(nj_tree(ids, boot, outgroup=outgroup), leaves))
                up_counts.update(tree_splits(upgma_tree(ids, boot), leaves))
            annotate_bootstrap(nj_comb, leaves, nj_counts, BOOTSTRAP_ITERS)
            annotate_bootstrap(up_comb, leaves, up_counts, BOOTSTRAP_ITERS)

        pair_diffs = {}
        for i in range(n):
            for j in range(i + 1, n):
                scored = []
                for c, ch in enumerate(chars):
                    if np.isnan(comb[c, i, j]):
                        continue
                    ca, cb = req[ids[i]][ch], req[ids[j]][ch]
                    scored.append({"char": ch, "dist": round(float(comb[c, i, j]), 4), "dino": round(float(dino[c, i, j]), 4),
                                   "struct": round(float(ink[c, i, j]), 4), "img_a": glyphs[ca].image, "img_b": glyphs[cb].image,
                                   "crop_a": public_id(ca), "crop_b": public_id(cb)})
                scored.sort(key=lambda x: (-x["dist"], x["char"]))
                pair_diffs[f"{ids[i]}|{ids[j]}"] = {"n_compared": len(scored), "divergent": scored[:PAIR_DIVERGENT],
                                                     "similar": scored[::-1][:PAIR_SIMILAR] if len(scored) > PAIR_DIVERGENT else []}
        out[wid] = {
            "work_id": wid, "title": pw["title"], "editions": ids, "n_aligned_chars": m,
            "dino_dist": dino_m, "struct_dist": ink_m, "combined_dist": comb_m,
            "nj_combined": nj_comb, "upgma_combined": up_comb,
            "nj_dino": nj_tree(ids, dino_m, outgroup=outgroup), "upgma_dino": upgma_tree(ids, dino_m),
            "nj_struct": nj_tree(ids, ink_m, outgroup=outgroup), "upgma_struct": upgma_tree(ids, ink_m),
            "pair_diffs": pair_diffs,
        }
    return out


# ---------------------------------------------------------------------------------------------------


@dataclass
class Build:
    stage1: dict[str, Any]
    requests: dict[str, dict[str, dict[str, int]]] = field(default_factory=dict)


def plan(editions: list[EditionData]) -> Build:
    stage1 = build_stage1(editions)
    by_id = {e.info.id: e for e in editions}
    return Build(stage1, visual_requests(stage1, by_id))


def assemble(build: Build, editions: list[EditionData], head_of: Callable[[str], str], glyphs: dict[int, Glyph]) -> dict[str, Any]:
    by_id = {e.info.id: e for e in editions}
    stage2 = build_stage2(build.stage1, build.requests, glyphs) if glyphs else {}
    stage3 = build_stage3(build.stage1, by_id, head_of, stage2)
    return {"stage1": build.stage1, "stage2": stage2, "stage3": stage3}
