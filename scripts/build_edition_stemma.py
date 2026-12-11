#!/usr/bin/env python3
"""Refresh apps/review/static/data/edition-stemma.json from atlas.sqlite.

Recomputes witness dates, chronological NJ outgroup roots, Unicode block
reference rows (URO, Ext.A, Ext.B-J, Unencoded/IDS), coverage-safe Jaccard
parsimony distances, orthographic variant substitution families
(graphemes.head), and rooted NJ/UPGMA trees from the local atlas.sqlite
catalogue while preserving precomputed Stage 2 visual embeddings unless
--refresh-live-boxes is requested.

Usage:
  uv run python scripts/build_edition_stemma.py
  uv run python scripts/build_edition_stemma.py --db work/atlas-v3/out/atlas.sqlite --out apps/review/static/data/edition-stemma.json
"""
from __future__ import annotations

import argparse
import io
import json
import math
import sqlite3
import sys
import urllib.request
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from export_edition_headwords import (  # noqa: E402
    DEFAULT_DB,
    DICTIONARY_EDITIONS,
    public_id,
)

REPO = Path(__file__).resolve().parent.parent
DEFAULT_STEMMA_JSON = REPO / "apps/review/static/data/edition-stemma.json"

UNICODE_REF_SPECS: list[tuple[str, str]] = [
    ("ref-uro", "Unicode URO (U+4E00–9FFF)"),
    ("ref-ext-a", "Unicode Ext.A (U+3400–4DBF)"),
    ("ref-ext-bj", "Unicode Ext.B–J (U+20000+)"),
    ("ref-unencoded", "Unencoded / IDS"),
]


def classify_unicode_ref(ch: str) -> str:
    """Classify a grapheme string into one of the four Unicode REF rows."""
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
    """Compute per-work percentage breakdown across the 4 Unicode REF rows."""
    rows: list[dict[str, Any]] = []
    buckets_per_work: list[dict[str, int]] = []
    totals: list[int] = []
    for chars in work_char_sets:
        counts: dict[str, int] = defaultdict(int)
        for ch in chars:
            counts[classify_unicode_ref(ch)] += 1
        buckets_per_work.append(counts)
        totals.append(len(chars) or 1)
    for ref_id, label in UNICODE_REF_SPECS:
        values = [round(counts.get(ref_id, 0) / tot, 4) for counts, tot in zip(buckets_per_work, totals)]
        rows.append({"id": ref_id, "label": label, "values": values})
    return rows


def edition_for_book_key(book_key: str) -> str | None:
    """Resolve a books.key (e.g. 'zhengzitong-hyl:10' or 'guangyun-siku-v1') to its edition ID."""
    base = book_key.split(":", 1)[0]
    if base in DICTIONARY_EDITIONS:
        return base
    for ed in DICTIONARY_EDITIONS:
        if base.startswith(ed + "-"):
            return ed
    return None


def load_witness_dates(conn: sqlite3.Connection) -> dict[str, dict[str, Any]]:
    """Load earliest attested witness date per edition prefix from book_dates."""
    rows = conn.execute(
        """
        SELECT b.key, d.start, d.end, d.label, d.axis
        FROM books b
        JOIN book_dates d ON d.book = b.id
        WHERE d.start IS NOT NULL
        """
    ).fetchall()
    by_ed: dict[str, list[tuple[int, int, str, str]]] = defaultdict(list)
    for book_key, y0, y1, label, axis in rows:
        prefix = edition_for_book_key(book_key)
        if prefix is not None:
            by_ed[prefix].append((int(y0), int(y1 if y1 is not None else y0), label or str(y0), axis or "witness"))

    result: dict[str, dict[str, Any]] = {}
    for ed, items in by_ed.items():
        # Prefer witness dates over composed dates, then earliest start year
        items.sort(key=lambda t: (0 if t[3] == "witness" else 1, t[0], t[1]))
        y0, y1, label, axis = items[0]
        result[ed] = {
            "witness_year": y0,
            "witness_year_to": y1,
            "witness_label": label,
            "witness_kind": axis,
        }
    return result


def pick_chronological_outgroup(
    editions: list[str],
    witness_dates: dict[str, dict[str, Any]],
) -> tuple[str | None, str | None]:
    """Choose the earliest surviving witness edition (falling back to composed) as NJ outgroup."""
    witness_only: list[tuple[int, int, str, str]] = []
    all_dated: list[tuple[int, int, str, str]] = []
    for ed in editions:
        info = witness_dates.get(ed)
        if info and info.get("witness_year") is not None:
            entry = (
                int(info["witness_year"]),
                int(info.get("witness_year_to", info["witness_year"])),
                ed,
                info["witness_label"],
            )
            all_dated.append(entry)
            if info.get("witness_kind", "witness") == "witness":
                witness_only.append(entry)
    pool = witness_only or all_dated
    if not pool:
        return None, None
    pool.sort()
    _, _, ed, label = pool[0]
    return ed, label


def upgma_tree(labels: list[str], dist: list[list[float]]) -> dict[str, Any]:
    """Build a rooted UPGMA dendrogram dict compatible with the /stemma viewer."""
    n = len(labels)
    if n == 0:
        return {}
    if n == 1:
        return {"name": labels[0], "height": 0.0}

    clusters: dict[int, dict[str, Any]] = {
        i: {"node": {"name": labels[i], "height": 0.0}, "size": 1, "height": 0.0}
        for i in range(n)
    }
    d: dict[tuple[int, int], float] = {}
    for i in range(n):
        for j in range(i + 1, n):
            d[(i, j)] = float(dist[i][j])

    next_id = n
    while len(clusters) > 1:
        keys = sorted(clusters)
        best_pair = (keys[0], keys[1])
        best_dist = math.inf
        for idx_a, a in enumerate(keys):
            for b in keys[idx_a + 1 :]:
                val = d[(a, b)]
                if val < best_dist:
                    best_dist = val
                    best_pair = (a, b)
        a, b = best_pair
        ca, cb = clusters[a], clusters[b]
        h = max(best_dist / 2.0, ca["height"], cb["height"])
        node = {
            "height": round(h, 5),
            "children": [
                {**ca["node"], "length": round(max(0.0, h - ca["height"]), 5)},
                {**cb["node"], "length": round(max(0.0, h - cb["height"]), 5)},
            ],
        }
        new_size = ca["size"] + cb["size"]
        for k in keys:
            if k in (a, b):
                continue
            da = d[(min(a, k), max(a, k))]
            db = d[(min(b, k), max(b, k))]
            d[(k, next_id)] = (da * ca["size"] + db * cb["size"]) / new_size
        del clusters[a]
        del clusters[b]
        clusters[next_id] = {"node": node, "size": new_size, "height": h}
        next_id += 1

    return next(iter(clusters.values()))["node"]


def nj_tree(
    labels: list[str],
    dist: list[list[float]],
    outgroup: str | None = None,
) -> dict[str, Any]:
    """Build a Neighbor-Joining tree rooted at outgroup (or midpoint fallback)."""
    n = len(labels)
    if n == 0:
        return {}
    if n == 1:
        return {"name": labels[0], "length": 0.0}
    if n == 2:
        half = round(max(0.0, float(dist[0][1]) / 2.0), 5)
        return {
            "length": 0.0,
            "children": [
                {"name": labels[0], "length": half},
                {"name": labels[1], "length": half},
            ],
        }

    # Build unrooted adjacency list via classic Saitou-Nei NJ
    active = list(range(n))
    adj: dict[int, list[tuple[int, float]]] = defaultdict(list)
    dm: dict[tuple[int, int], float] = {}
    for i in range(n):
        for j in range(n):
            dm[(i, j)] = float(dist[i][j])
    next_id = n

    while len(active) > 2:
        k = len(active)
        r = {i: sum(dm[(i, j)] for j in active if j != i) for i in active}
        best_q = math.inf
        best_pair = (active[0], active[1])
        for idx_i, i in enumerate(active):
            for j in active[idx_i + 1 :]:
                q = (k - 2) * dm[(i, j)] - r[i] - r[j]
                if q < best_q:
                    best_q = q
                    best_pair = (i, j)
        i, j = best_pair
        dij = dm[(i, j)]
        li = max(0.0, 0.5 * dij + (r[i] - r[j]) / (2.0 * (k - 2)))
        lj = max(0.0, dij - li)
        u = next_id
        next_id += 1
        adj[u].append((i, li))
        adj[i].append((u, li))
        adj[u].append((j, lj))
        adj[j].append((u, lj))
        for m in active:
            if m in (i, j):
                continue
            d_um = max(0.0, 0.5 * (dm[(i, m)] + dm[(j, m)] - dij))
            dm[(u, m)] = d_um
            dm[(m, u)] = d_um
        dm[(u, u)] = 0.0
        active = [x for x in active if x not in (i, j)] + [u]

    a, b = active
    dab = max(0.0, dm[(a, b)])
    adj[a].append((b, dab))
    adj[b].append((a, dab))

    # Root at outgroup edge if present, else at last internal node
    root_idx = labels.index(outgroup) if outgroup in labels else 0
    nbr, edge_len = adj[root_idx][0]

    def build_subtree(node: int, parent: int, length: float) -> dict[str, Any]:
        children = [build_subtree(c, node, w) for c, w in adj[node] if c != parent]
        out: dict[str, Any] = {"length": round(max(0.0, length), 5)}
        if node < n:
            out["name"] = labels[node]
        if children:
            out["children"] = children
        return out

    half_edge = round(edge_len / 2.0, 5)
    return {
        "length": 0.0,
        "children": [
            {"name": labels[root_idx], "length": half_edge},
            build_subtree(nbr, root_idx, half_edge),
        ],
    }


def compute_coverage_safe_parsimony(
    editions: list[str],
    ed_chars: dict[str, set[str]],
) -> tuple[list[list[float]], int]:
    """Compute coverage-safe Jaccard parsimony distance on informative sites (2..n-2)."""
    n = len(editions)
    char_presence: dict[str, list[int]] = defaultdict(list)
    for i, ed in enumerate(editions):
        for ch in ed_chars[ed]:
            char_presence[ch].append(i)

    informative = [ch for ch, idxs in char_presence.items() if 2 <= len(idxs) <= max(2, n - 2)]
    inf_sets = [ed_chars[ed] & set(informative) for ed in editions]
    mat = [[0.0] * n for _ in range(n)]
    for i in range(n):
        for j in range(i + 1, n):
            union = len(inf_sets[i] | inf_sets[j])
            dist = 1.0 - (len(inf_sets[i] & inf_sets[j]) / union) if union else 0.0
            mat[i][j] = mat[j][i] = round(dist, 4)
    return mat, len(informative)


def compute_variant_substitutions(
    conn: sqlite3.Connection,
    editions: list[str],
    ed_char_crops: dict[str, dict[str, str]],
    outgroup: str | None = None,
) -> dict[str, Any]:
    """Compute coverage-immune orthographic variant substitution matrix via graphemes.head."""
    n = len(editions)
    head_map: dict[str, str] = {}
    for ch, head in conn.execute(
        """
        SELECT g.text, h.text
        FROM graphemes g
        JOIN graphemes h ON h.id = g.head
        WHERE g.head IS NOT NULL AND h.text IS NOT NULL AND h.text != ''
        """
    ):
        head_map[ch] = head

    # family head -> {edition_idx -> set of attested forms}
    fam_ed_forms: dict[str, dict[int, set[str]]] = defaultdict(lambda: defaultdict(set))
    for i, ed in enumerate(editions):
        for ch in ed_char_crops[ed]:
            head = head_map.get(ch, ch)
            fam_ed_forms[head][i].add(ch)

    # Keep families where at least 2 distinct forms appear across editions
    informative_fams: list[tuple[str, dict[int, set[str]]]] = []
    for head, by_ed in fam_ed_forms.items():
        if len(by_ed) < 2:
            continue
        all_forms = set().union(*by_ed.values())
        if len(all_forms) >= 2:
            informative_fams.append((head, by_ed))

    mat = [[0.0] * n for _ in range(n)]
    for i in range(n):
        for j in range(i + 1, n):
            shared_fams = 0
            diff_fams = 0
            for _, by_ed in informative_fams:
                if i in by_ed and j in by_ed:
                    shared_fams += 1
                    if by_ed[i].isdisjoint(by_ed[j]):
                        diff_fams += 1
            dist = (diff_fams / shared_fams) if shared_fams else 0.0
            mat[i][j] = mat[j][i] = round(dist, 4)

    # Rank critical variant families by number of participating editions & split balance
    critical: list[dict[str, Any]] = []
    for head, by_ed in informative_fams:
        form_eds: dict[str, list[str]] = defaultdict(list)
        for i, forms in by_ed.items():
            # Pick deterministic primary form for edition i
            primary = sorted(forms)[0]
            form_eds[primary].append(editions[i])
        if len(form_eds) < 2:
            continue
        ordered_forms = sorted(form_eds.items(), key=lambda kv: (-len(kv[1]), kv[0]))
        balance = min(len(ordered_forms[0][1]), len(ordered_forms[1][1]))
        critical.append(
            {
                "_score": (len(by_ed), balance, head),
                "head": head,
                "forms": [
                    {
                        "form": form,
                        "editions": eds,
                        "crops": {ed: ed_char_crops[ed][form] for ed in eds if form in ed_char_crops[ed]},
                    }
                    for form, eds in ordered_forms
                ],
            }
        )
    critical.sort(key=lambda item: (-item["_score"][0], -item["_score"][1], item["_score"][2]))
    for item in critical:
        del item["_score"]

    return {
        "variant_sub_dist": mat,
        "nj_variant": nj_tree(editions, mat, outgroup=outgroup),
        "upgma_variant": upgma_tree(editions, mat),
        "variant_sub_count": len(informative_fams),
        "critical_variants": critical[:25],
    }


def load_edition_char_crops(conn: sqlite3.Connection) -> dict[str, dict[str, str]]:
    """Load earliest public crop_id per (edition_prefix, char) in reading order."""
    ed_char_crops: dict[str, dict[str, str]] = defaultdict(dict)
    rows = conn.execute(
        """
        SELECT b.key, c.id, g.text
        FROM crops c
        JOIN books b ON b.id = c.book
        JOIN graphemes g ON g.id = c.char
        WHERE c.kind < 2 AND g.text IS NOT NULL AND g.text != ''
        ORDER BY b.key, c.id
        """
    )
    for book_key, crop_id, ch in rows:
        ed = edition_for_book_key(book_key)
        if ed is None:
            continue
        if ch not in ed_char_crops[ed]:
            ed_char_crops[ed][ch] = public_id(int(crop_id))
    return ed_char_crops


def refresh_stemma(db_path: Path, existing_path: Path, out_path: Path) -> dict[str, Any]:
    """Refresh witness dates, outgroups, unicode_refs, parsimony, and variant data."""
    data = json.loads(existing_path.read_text(encoding="utf-8"))
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        witness_dates = load_witness_dates(conn)
        ed_char_crops = load_edition_char_crops(conn)

        # Stage 1: witness metadata on editions
        for ed_obj in data["stage1"]["editions"]:
            info = witness_dates.get(ed_obj["id"])
            if info:
                ed_obj.update(info)

        # Stage 1: Unicode REF rows on work_analysis
        work_char_sets: list[set[str]] = []
        for w in data["stage1"]["works"]:
            chars: set[str] = set()
            for ed in w["editions"]:
                chars.update(ed_char_crops.get(ed, {}).keys())
            work_char_sets.append(chars)
        data["stage1"]["work_analysis"]["unicode_refs"] = compute_unicode_refs(work_char_sets)

        # Per-work outgroups + Stage 3 parsimony & variant substitutions
        for work_id, pw in data["stage1"]["per_work"].items():
            eds = pw["editions"]
            outgroup, outgroup_label = pick_chronological_outgroup(eds, witness_dates)
            pw["outgroup"] = outgroup
            pw["outgroup_label"] = outgroup_label

            if work_id in data["stage3"]:
                s3 = data["stage3"][work_id]
                ed_chars = {ed: set(ed_char_crops.get(ed, {}).keys()) for ed in eds}
                pars_mat, inf_count = compute_coverage_safe_parsimony(eds, ed_chars)
                s3["parsimony_dist"] = pars_mat
                s3["informative_site_count"] = inf_count
                s3["nj_parsimony"] = nj_tree(eds, pars_mat, outgroup=outgroup)
                s3["upgma_parsimony"] = upgma_tree(eds, pars_mat)

                var_data = compute_variant_substitutions(conn, eds, ed_char_crops, outgroup=outgroup)
                s3.update(var_data)
    finally:
        conn.close()

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return data


def crop_box_from_context(
    im: Any,
    context_box: dict[str, Any],
    box: dict[str, Any],
) -> Any | None:
    """Crop a redrawn bounding box from a context_image, accounting for scale."""
    cw = float(context_box.get("w") or 0)
    ch = float(context_box.get("h") or 0)
    bw = float(box.get("w") or 0)
    bh = float(box.get("h") or 0)
    if cw <= 0 or ch <= 0 or bw <= 0 or bh <= 0:
        return None
    cx = float(context_box.get("x") or 0)
    cy = float(context_box.get("y") or 0)
    bx = float(box.get("x") or 0)
    by = float(box.get("y") or 0)
    if bx < cx or by < cy or bx + bw > cx + cw or by + bh > cy + ch:
        return None
    sx = im.width / cw
    sy = im.height / ch
    x0 = max(0, int(round((bx - cx) * sx)))
    y0 = max(0, int(round((by - cy) * sy)))
    x1 = min(im.width, int(round((bx + bw - cx) * sx)))
    y1 = min(im.height, int(round((by + bh - cy) * sy)))
    if x1 - x0 < 4 or y1 - y0 < 4:
        return None
    return im.crop((x0, y0, x1, y1))


def ink_normalize_pil(im: Any) -> tuple[Any, Any] | None:
    """Normalize a PIL image to 224x224 RGB dark-ink-on-white + L2-normed 64x64 ink vector."""
    import numpy as np
    from PIL import Image

    arr = np.asarray(im.convert("L"), dtype=np.float32)
    if arr.size < 64:
        return None
    p_bg = float(np.percentile(arr, 85))
    p_fg = float(np.percentile(arr, 5))
    if p_bg - p_fg < 12.0:
        p_bg = float(arr.max())
        p_fg = float(arr.min())
        if p_bg - p_fg < 5.0:
            return None
    ink = np.clip((p_bg - arr) / (p_bg - p_fg), 0.0, 1.0)
    ink = np.clip((ink - 0.22) / 0.78, 0.0, 1.0)
    ys, xs = np.where(ink > 0.25)
    if len(ys) < 10:
        y0, y1, x0, x1 = 0, ink.shape[0], 0, ink.shape[1]
    else:
        y0, y1 = int(ys.min()), int(ys.max()) + 1
        x0, x1 = int(xs.min()), int(xs.max()) + 1
    cropped = ink[y0:y1, x0:x1]
    h, w = cropped.shape
    if h < 4 or w < 4:
        return None
    side = max(h, w)
    pad = max(2, int(round(side * 0.12)))
    canvas_side = side + 2 * pad
    canvas = np.zeros((canvas_side, canvas_side), dtype=np.float32)
    yo = (canvas_side - h) // 2
    xo = (canvas_side - w) // 2
    canvas[yo : yo + h, xo : xo + w] = cropped
    pil_gray = Image.fromarray((np.clip(1.0 - canvas, 0.0, 1.0) * 255.0).astype(np.uint8), mode="L")
    pil_224 = pil_gray.resize((224, 224), Image.Resampling.BICUBIC).convert("RGB")
    pil_64 = Image.fromarray((np.clip(canvas, 0.0, 1.0) * 255.0).astype(np.uint8), mode="L").resize(
        (64, 64), Image.Resampling.BILINEAR
    )
    v64 = np.asarray(pil_64, dtype=np.float32).ravel() / 255.0
    norm = float(np.linalg.norm(v64))
    if norm > 1e-6:
        v64 /= norm
    return pil_224, v64


def rescore_live_boxes(
    data: dict[str, Any],
    api_base: str = "https://glyphatlas.org",
    works: set[str] | None = None,
) -> int:
    """Re-score Stage 2 pair_diffs items whose crops have live redrawn boxes (revision > 0)."""
    import numpy as np
    import timm
    import torch
    from PIL import Image
    from timm.data import create_transform, resolve_model_data_config

    base = api_base.rstrip("/")
    stage2 = data.get("stage2", {})
    target_works = [w for w in stage2 if works is None or w in works]

    # Collect unique crop IDs across target works' pair_diffs
    crop_ids: set[str] = set()
    for w in target_works:
        for pd in stage2[w].get("pair_diffs", {}).values():
            for grp in ("divergent", "similar"):
                for item in pd.get(grp, []):
                    if item.get("crop_a"):
                        crop_ids.add(item["crop_a"])
                    if item.get("crop_b"):
                        crop_ids.add(item["crop_b"])

    def fetch_json(cid: str) -> tuple[str, dict[str, Any] | None]:
        try:
            req = urllib.request.Request(
                f"{base}/atlas/characters/{cid}",
                headers={"Accept": "application/json", "User-Agent": "Mozilla/5.0"},
            )
            with urllib.request.urlopen(req, timeout=15) as resp:
                return cid, json.loads(resp.read().decode("utf-8"))
        except Exception:
            return cid, None

    live_meta: dict[str, dict[str, Any]] = {}
    with ThreadPoolExecutor(max_workers=12) as pool:
        for cid, meta in pool.map(fetch_json, sorted(crop_ids)):
            if meta:
                live_meta[cid] = meta

    # Find pair items with at least one redrawn crop (revision > 0)
    affected_items: list[dict[str, Any]] = []
    needed_cids: set[str] = set()
    for w in target_works:
        for pd in stage2[w].get("pair_diffs", {}).values():
            for grp in ("divergent", "similar"):
                for item in pd.get(grp, []):
                    ca, cb = item.get("crop_a"), item.get("crop_b")
                    ma, mb = live_meta.get(ca), live_meta.get(cb)
                    if (ma and (ma.get("revision") or 0) > 0) or (mb and (mb.get("revision") or 0) > 0):
                        affected_items.append(item)
                        if ca:
                            needed_cids.add(ca)
                        if cb:
                            needed_cids.add(cb)

    if not affected_items:
        return 0

    def fetch_crop_pil(cid: str) -> tuple[str, Any | None]:
        meta = live_meta.get(cid)
        if not meta:
            return cid, None
        use_ctx = (meta.get("revision") or 0) > 0 and meta.get("context_image") and meta.get("context_box") and meta.get("box")
        path = meta["context_image"] if use_ctx else meta.get("image")
        if not path:
            return cid, None
        url = path if path.startswith("http") else f"{base}{path}"
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=20) as resp:
                im = Image.open(io.BytesIO(resp.read()))
                im.load()
            if use_ctx:
                cropped = crop_box_from_context(im, meta["context_box"], meta["box"])
                if cropped is not None:
                    return cid, cropped
            return cid, im
        except Exception:
            return cid, None

    normed: dict[str, tuple[Any, Any]] = {}
    with ThreadPoolExecutor(max_workers=8) as pool:
        for cid, im in pool.map(fetch_crop_pil, sorted(needed_cids)):
            if im is not None:
                n = ink_normalize_pil(im)
                if n is not None:
                    normed[cid] = n

    if not normed:
        return 0

    device = "cuda" if torch.cuda.is_available() else "cpu"
    model = timm.create_model("convnext_tiny.dinov3_lvd1689m", pretrained=True, num_classes=0).to(device).eval()
    cfg = resolve_model_data_config(model)
    transform = create_transform(**cfg, is_training=False)

    ordered_cids = sorted(normed)
    dino_vecs: dict[str, Any] = {}
    with torch.no_grad():
        batch = torch.stack([transform(normed[cid][0]) for cid in ordered_cids]).to(device)
        feats = model(batch).float().cpu().numpy()
        norms = np.linalg.norm(feats, axis=1, keepdims=True)
        feats = feats / np.maximum(norms, 1e-6)
        for cid, vec in zip(ordered_cids, feats):
            dino_vecs[cid] = vec

    updated = 0
    for item in affected_items:
        ca, cb = item.get("crop_a"), item.get("crop_b")
        if ca in dino_vecs and cb in dino_vecs:
            dino_d = float(1.0 - np.dot(dino_vecs[ca], dino_vecs[cb]))
            ink_d = float(1.0 - np.dot(normed[ca][1], normed[cb][1]))
            item["dist"] = round(max(0.0, 0.7 * dino_d + 0.3 * ink_d), 4)
            updated += 1

    # Re-sort divergent (desc) and similar (asc) lists after updating distances
    for w in target_works:
        for pd in stage2[w].get("pair_diffs", {}).values():
            if "divergent" in pd:
                pd["divergent"].sort(key=lambda x: -float(x.get("dist", 0.0)))
            if "similar" in pd:
                pd["similar"].sort(key=lambda x: float(x.get("dist", 0.0)))

    return updated


def build_visual_matrices(
    editions: list[str],
    sample_chars: list[str],
    ed_char_crops: dict[str, dict[str, str]],
    dino_vecs: dict[str, Any],
    ink_vecs: dict[str, Any],
    outgroup: str | None = None,
) -> dict[str, Any]:
    """Build Stage 2 dino/struct/combined distance matrices and rooted NJ/UPGMA trees."""
    import numpy as np

    n = len(editions)
    dino_mat = [[0.0] * n for _ in range(n)]
    struct_mat = [[0.0] * n for _ in range(n)]
    comb_mat = [[0.0] * n for _ in range(n)]

    for i in range(n):
        for j in range(i + 1, n):
            ed_i, ed_j = editions[i], editions[j]
            d_list: list[float] = []
            s_list: list[float] = []
            for ch in sample_chars:
                ci = ed_char_crops.get(ed_i, {}).get(ch)
                cj = ed_char_crops.get(ed_j, {}).get(ch)
                if ci in dino_vecs and cj in dino_vecs and ci in ink_vecs and cj in ink_vecs:
                    d_list.append(max(0.0, float(1.0 - np.dot(dino_vecs[ci], dino_vecs[cj]))))
                    s_list.append(max(0.0, float(1.0 - np.dot(ink_vecs[ci], ink_vecs[cj]))))
            if d_list:
                dd = float(np.mean(d_list))
                sd = float(np.mean(s_list))
                cd = 0.7 * dd + 0.3 * sd
                dino_mat[i][j] = dino_mat[j][i] = round(dd, 4)
                struct_mat[i][j] = struct_mat[j][i] = round(sd, 4)
                comb_mat[i][j] = comb_mat[j][i] = round(cd, 4)

    return {
        "dino_dist": dino_mat,
        "struct_dist": struct_mat,
        "combined_dist": comb_mat,
        "nj_combined": nj_tree(editions, comb_mat, outgroup=outgroup),
        "upgma_combined": upgma_tree(editions, comb_mat),
        "nj_dino": nj_tree(editions, dino_mat, outgroup=outgroup),
        "upgma_dino": upgma_tree(editions, dino_mat),
        "nj_struct": nj_tree(editions, struct_mat, outgroup=outgroup),
        "upgma_struct": upgma_tree(editions, struct_mat),
    }


def recompute_visual_matrices(
    data: dict[str, Any],
    db_path: Path,
    api_base: str = "https://glyphatlas.org",
    works: set[str] | None = None,
) -> int:
    """Re-embed all aligned sample_chars on CUDA (using redrawn live boxes) and rebuild visual matrices/trees."""
    import numpy as np
    import timm
    import torch
    from PIL import Image
    from timm.data import create_transform, resolve_model_data_config

    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        ed_char_crops = load_edition_char_crops(conn)
    finally:
        conn.close()

    base = api_base.rstrip("/")
    stage2 = data.get("stage2", {})
    target_works = [w for w in stage2 if works is None or w in works]

    crop_ids: set[str] = set()
    for w in target_works:
        s2 = stage2[w]
        for ed in s2.get("editions", []):
            for ch in s2.get("sample_chars", []):
                cid = ed_char_crops.get(ed, {}).get(ch)
                if cid:
                    crop_ids.add(cid)

    if not crop_ids:
        return 0

    def fetch_json(cid: str) -> tuple[str, dict[str, Any] | None]:
        try:
            req = urllib.request.Request(
                f"{base}/atlas/characters/{cid}",
                headers={"Accept": "application/json", "User-Agent": "Mozilla/5.0"},
            )
            with urllib.request.urlopen(req, timeout=15) as resp:
                return cid, json.loads(resp.read().decode("utf-8"))
        except Exception:
            return cid, None

    live_meta: dict[str, dict[str, Any]] = {}
    with ThreadPoolExecutor(max_workers=12) as pool:
        for cid, meta in pool.map(fetch_json, sorted(crop_ids)):
            if meta:
                live_meta[cid] = meta

    def fetch_crop_pil(cid: str) -> tuple[str, Any | None]:
        meta = live_meta.get(cid)
        if not meta:
            return cid, None
        use_ctx = (meta.get("revision") or 0) > 0 and meta.get("context_image") and meta.get("context_box") and meta.get("box")
        path = meta["context_image"] if use_ctx else meta.get("image")
        if not path:
            return cid, None
        url = path if path.startswith("http") else f"{base}{path}"
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=20) as resp:
                im = Image.open(io.BytesIO(resp.read()))
                im.load()
            if use_ctx:
                cropped = crop_box_from_context(im, meta["context_box"], meta["box"])
                if cropped is not None:
                    return cid, cropped
            return cid, im
        except Exception:
            return cid, None

    normed: dict[str, tuple[Any, Any]] = {}
    with ThreadPoolExecutor(max_workers=8) as pool:
        for cid, im in pool.map(fetch_crop_pil, sorted(live_meta)):
            if im is not None:
                n = ink_normalize_pil(im)
                if n is not None:
                    normed[cid] = n

    if not normed:
        return 0

    device = "cuda" if torch.cuda.is_available() else "cpu"
    model = timm.create_model("convnext_tiny.dinov3_lvd1689m", pretrained=True, num_classes=0).to(device).eval()
    cfg = resolve_model_data_config(model)
    transform = create_transform(**cfg, is_training=False)

    ordered_cids = sorted(normed)
    dino_vecs: dict[str, Any] = {}
    ink_vecs: dict[str, Any] = {cid: normed[cid][1] for cid in ordered_cids}
    batch_size = 64
    with torch.no_grad():
        for start in range(0, len(ordered_cids), batch_size):
            chunk = ordered_cids[start : start + batch_size]
            batch = torch.stack([transform(normed[cid][0]) for cid in chunk]).to(device)
            feats = model(batch).float().cpu().numpy()
            norms = np.linalg.norm(feats, axis=1, keepdims=True)
            feats = feats / np.maximum(norms, 1e-6)
            for cid, vec in zip(chunk, feats):
                dino_vecs[cid] = vec

    rebuilt = 0
    for w in target_works:
        s2 = stage2[w]
        outgroup = data.get("stage1", {}).get("per_work", {}).get(w, {}).get("outgroup")
        updated_fields = build_visual_matrices(
            s2["editions"], s2.get("sample_chars", []), ed_char_crops, dino_vecs, ink_vecs, outgroup=outgroup
        )
        s2.update(updated_fields)
        rebuilt += 1
    return rebuilt


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--db", type=Path, default=DEFAULT_DB, help="Path to atlas.sqlite")
    ap.add_argument("--existing", type=Path, default=DEFAULT_STEMMA_JSON, help="Existing edition-stemma.json to refresh")
    ap.add_argument("--out", type=Path, default=DEFAULT_STEMMA_JSON, help="Output edition-stemma.json path")
    ap.add_argument("--rescore-live-boxes", action="store_true", help="Re-embed redrawn Stage 2 crops (revision > 0) on CUDA")
    ap.add_argument("--recompute-visual-matrices", action="store_true", help="Re-embed all aligned sample_chars on CUDA and rebuild Stage 2 matrices/trees")
    ap.add_argument("--api-base", default="https://glyphatlas.org", help="Live API base URL for --rescore-live-boxes / --recompute-visual-matrices")
    ap.add_argument("--work", action="append", help="Limit visual re-scoring/matrix rebuild to specific work ID(s)")
    args = ap.parse_args()
    data = refresh_stemma(args.db, args.existing, args.out)
    target_works = set(args.work) if args.work else None
    rescored = 0
    rebuilt_works = 0
    if args.rescore_live_boxes:
        rescored = rescore_live_boxes(data, api_base=args.api_base, works=target_works)
    if args.recompute_visual_matrices:
        rebuilt_works = recompute_visual_matrices(data, args.db, api_base=args.api_base, works=target_works)
    if args.rescore_live_boxes or args.recompute_visual_matrices:
        args.out.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(
        f"Refreshed {args.out}: {len(data['stage1']['works'])} works, "
        f"{len(data['stage1']['editions'])} editions, "
        f"{len(data['stage3'])} multi-edition stemmata"
        + (f", {rescored} live-box pair items re-scored" if args.rescore_live_boxes else "")
        + (f", {rebuilt_works} visual matrices rebuilt" if args.recompute_visual_matrices else "")
    )


if __name__ == "__main__":
    main()
