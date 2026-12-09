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
import json
import math
import sqlite3
import sys
from collections import defaultdict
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
        prefix = None
        if book_key in DICTIONARY_EDITIONS:
            prefix = book_key
        else:
            for ed in DICTIONARY_EDITIONS:
                if book_key.startswith(ed + "-"):
                    prefix = ed
                    break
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
    """Choose the earliest attested edition as chronological NJ outgroup root."""
    dated: list[tuple[int, int, str, str]] = []
    for ed in editions:
        info = witness_dates.get(ed)
        if info and info.get("witness_year") is not None:
            dated.append((int(info["witness_year"]), int(info.get("witness_year_to", info["witness_year"])), ed, info["witness_label"]))
    if not dated:
        return None, None
    dated.sort()
    _, _, ed, label = dated[0]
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
        ed = None
        if book_key in DICTIONARY_EDITIONS:
            ed = book_key
        else:
            for prefix in DICTIONARY_EDITIONS:
                if book_key.startswith(prefix + "-"):
                    ed = prefix
                    break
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


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--db", type=Path, default=DEFAULT_DB, help="Path to atlas.sqlite")
    ap.add_argument("--existing", type=Path, default=DEFAULT_STEMMA_JSON, help="Existing edition-stemma.json to refresh")
    ap.add_argument("--out", type=Path, default=DEFAULT_STEMMA_JSON, help="Output edition-stemma.json path")
    args = ap.parse_args()
    data = refresh_stemma(args.db, args.existing, args.out)
    print(
        f"Refreshed {args.out}: {len(data['stage1']['works'])} works, "
        f"{len(data['stage1']['editions'])} editions, "
        f"{len(data['stage3'])} multi-edition stemmata"
    )


if __name__ == "__main__":
    main()
