#!/usr/bin/env python3
"""Align 廣韻 dictionary pages against 廣韻.csv using han2ids bipartite headword matching
and variant-aware double-row gloss DP (including top-of-page continuation glosses).

Requires `han2ids` on PYTHONPATH (or run with the `han2ids` venv) for headword IDS reading,
plus `models/classifier/artifacts/classifier.onnx` for small-character gloss alignment.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from PIL import Image

from glyph_atlas.charid_han2ids import Han2IDSCharIDClassifier
from glyph_atlas.classify import Classifier
from glyph_atlas.dictionary_align import (
    DISAMBIGUATE_SHINJITAI,
    align_gloss_best_order,
    align_leading_gloss,
    entry_head_count,
    fill_headword_slots,
    gloss_supports_entry,
    load_guangyun_entries,
    load_ids_table,
    load_rhyme_starts,
    locate_page_window,
    match_headwords_bipartite,
    order_page_stream,
    resolve_low_prob_gloss,
    rhyme_number_heads,
)

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CSV = ROOT / "cache/tshet-uinh-data/韻書/廣韻.csv"
DEFAULT_CLF = ROOT / "models/classifier/artifacts/classifier.onnx"
DEFAULT_HAN2IDS = Path.home() / "projects/Philology/han2ids"
DEFAULT_IDS_CORPUS = Path.home() / "projects/Philology/ids-input/data/ids-corpus.json.gz"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pages_json", type=Path, help="Quiz-bench or page JSON file to align in place")
    parser.add_argument("--edition", action="append", default=[], help="Restrict to edition(s) (repeatable)")
    parser.add_argument("--guangyun-csv", type=Path, default=DEFAULT_CSV)
    parser.add_argument("--classifier", type=Path, default=DEFAULT_CLF)
    parser.add_argument(
        "--charid-checkpoint",
        type=Path,
        default=None,
        help="Optional 20k+ han2ids CosFace char-ID checkpoint (replaces --classifier for gloss alignment)",
    )
    parser.add_argument("--han2ids-root", type=Path, default=DEFAULT_HAN2IDS)
    parser.add_argument("--ids-corpus", type=Path, default=DEFAULT_IDS_CORPUS)
    parser.add_argument("--checkpoint", type=Path, default=None, help="han2ids .pt checkpoint")
    parser.add_argument("--overwrite", action="store_true", help="Overwrite existing 't' labels")
    parser.add_argument("--skip-glosses", action="store_true", help="Align headwords only")
    args = parser.parse_args(argv)

    sys.path.insert(0, str(args.han2ids_root / "src"))
    from han2ids.infer import Han2IDS

    ckpt = args.checkpoint or (args.han2ids_root / "models/han2ids-v0.15-zitools-soup.pt")
    entries = load_guangyun_entries(args.guangyun_csv)
    rhyme_starts = load_rhyme_starts(args.guangyun_csv)
    c2ids = load_ids_table(args.ids_corpus)
    reader = Han2IDS(ckpt)

    clf = None
    class_to_idx: dict[str, int] = {}
    other_idx = 0
    if not args.skip_glosses:
        if args.charid_checkpoint and args.charid_checkpoint.exists():
            clf = Han2IDSCharIDClassifier(args.charid_checkpoint, han2ids_reader=reader)
            class_to_idx = {c: i for i, c in enumerate(clf.classes)}
            other_idx = class_to_idx["other"]
        elif args.classifier.exists():
            clf = Classifier(args.classifier)
            class_to_idx = {c: i for i, c in enumerate(clf.classes)}
            other_idx = class_to_idx.get("other", len(clf.classes) - 1)

    base_dir = args.pages_json.parent
    pages = json.loads(args.pages_json.read_text(encoding="utf-8"))
    editions = set(args.edition)

    tot_hw = tot_hw_m = tot_gl = tot_gl_m = 0
    for page in pages:
        if editions and page.get("edition") not in editions:
            continue
        active = page.get("active") or []
        hw_indices, stream = order_page_stream(active)
        if not hw_indices:
            continue
        im = Image.open(base_dir / page["scan"]).convert("RGB")
        crops = [im.crop(tuple(c["b"])) for c in active]
        probs = clf.probabilities_many(crops) if clf is not None else None
        preds: list[tuple[str, float]] = []
        for idx in hw_indices:
            r = reader.read(crops[idx], tta=False)
            preds.append((r.unified or r.ids, float(getattr(r, "confidence", 0.5) or 0.5)))

        start, end = locate_page_window(preds, entries, c2ids)
        cand_hws = [e[0] for e in entries[start:end]]
        hw_probs = probs[hw_indices] if probs is not None else None
        aligned = match_headwords_bipartite(
            preds,
            cand_hws,
            c2ids,
            hw_probs=hw_probs,
            class_to_idx=class_to_idx if probs is not None else None,
            other_idx=other_idx,
        )

        matched = {pos: start + ej for pos, (ej, _, _) in aligned.items()}
        n_entry = entry_head_count(matched, len(hw_indices), len(entries) - 1)
        matched = {pos: epos for pos, epos in matched.items() if pos < n_entry}
        slots = fill_headword_slots(matched, n_entry)
        slot_heads = {hw_indices[pos] for pos in slots}
        for pos in rhyme_number_heads(matched, rhyme_starts):
            active[hw_indices[pos]]["r"] = "heading"
        if n_entry < len(hw_indices):
            cut = next(i for i, (h, _) in enumerate(stream) if h == hw_indices[n_entry])
            stream = stream[:cut] if n_entry else []

        pmap: dict[int, int] = {}
        written: set[int] = set()
        for pos, bidx in enumerate(hw_indices):
            if args.overwrite:
                active[bidx]["t"] = ""
            epos = matched.get(pos, slots.get(pos))
            if epos is not None:
                pmap[bidx] = epos
                if args.overwrite or not active[bidx].get("t"):
                    written.add(bidx)
                    active[bidx]["t"] = entries[epos][0]

        gl_all = [i for i, c in enumerate(active) if c["r"] == "gloss"]
        if clf is not None and probs is not None:
            if args.overwrite:
                for i in gl_all:
                    active[i]["t"] = ""
            # Read OOV / low-confidence gloss boxes and shinjitai-ambiguous boxes (声/聲, 国/國, 獣/獸) with han2ids
            oov_ids: dict[int, str] = {}
            for gidx in gl_all:
                row = probs[gidx]
                top_lbl = clf.classes[int(row.argmax())]
                top_ch = chr(int("0x" + top_lbl.removeprefix("U+"), 0)) if top_lbl.startswith("U+") else top_lbl
                if float(row[other_idx]) >= 0.12 or float(row.max()) < 0.35 or top_ch in DISAMBIGUATE_SHINJITAI:
                    r = reader.read(crops[gidx], tta=False)
                    oov_ids[gidx] = r.unified or r.ids
            first_epos = next((pmap[h] for h in hw_indices if h in pmap), -1)
            for seg_idx, (hw_idx, gloss_boxes) in enumerate(stream):
                if not gloss_boxes:
                    continue
                if hw_idx < 0:
                    al = align_leading_gloss(
                        probs,
                        gloss_boxes,
                        entries,
                        first_epos,
                        class_to_idx,
                        other_idx,
                        oov_ids=oov_ids,
                        c2ids=c2ids,
                        idx_to_class=clf.classes,
                    )
                    for gidx, (gch, gp, in_v) in al.items():
                        if (args.overwrite or not active[gidx].get("t")) and (gp >= 0.02 or not in_v):
                            active[gidx]["t"] = gch
                    continue
                if hw_idx not in pmap:
                    continue
                gloss_text = entries[pmap[hw_idx]][1]
                if not gloss_text:
                    continue
                al = align_gloss_best_order(
                    probs,
                    gloss_boxes,
                    gloss_text,
                    class_to_idx,
                    other_idx,
                    oov_ids=oov_ids,
                    c2ids=c2ids,
                    idx_to_class=clf.classes,
                    is_page_end=(seg_idx == len(stream) - 1),
                )
                if hw_idx in slot_heads and not gloss_supports_entry(al, len(gloss_boxes)):
                    if hw_idx in written:
                        active[hw_idx]["t"] = ""
                    continue
                exact_len = len(gloss_boxes) == len(gloss_text)
                seg_hits = sum(1 for _, (_, gp, _) in al.items() if gp >= 0.05)
                seg_confident = exact_len or (len(gloss_boxes) >= 3 and seg_hits >= max(2, len(gloss_boxes) // 2))
                for gidx, (gch, gp, in_v) in al.items():
                    if not (args.overwrite or not active[gidx].get("t")):
                        continue
                    if gp >= 0.02 or (seg_confident and gp >= 1e-4) or not in_v:
                        active[gidx]["t"] = gch
                    else:
                        if gidx not in oov_ids:
                            r = reader.read(crops[gidx], tta=False)
                            oov_ids[gidx] = r.unified or r.ids
                        resolved = resolve_low_prob_gloss(
                            gch,
                            gp,
                            probs[gidx],
                            clf.classes,
                            oov_ids[gidx],
                            c2ids,
                            seg_confident=seg_confident,
                        )
                        if resolved:
                            active[gidx]["t"] = resolved

        hw_indices = [i for i in hw_indices if active[i]["r"] == "headword"]
        hw_m = sum(1 for i in hw_indices if active[i].get("t"))
        gl_m = sum(1 for i in gl_all if active[i].get("t"))
        page["counts"]["mapped"] = sum(1 for c in active if c.get("t"))
        tot_hw += len(hw_indices)
        tot_hw_m += hw_m
        tot_gl += len(gl_all)
        tot_gl_m += gl_m
        print(f"  {page['id']:22s} | win [{start:5d}:{end:5d}] | hw {hw_m:2d}/{len(hw_indices):2d} | gl {gl_m:3d}/{len(gl_all):3d}")

    tmp = args.pages_json.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(pages, ensure_ascii=False), encoding="utf-8")
    tmp.replace(args.pages_json)
    print(f"TOTAL: hw {tot_hw_m}/{tot_hw} ({100*tot_hw_m/max(1,tot_hw):.1f}%) | gl {tot_gl_m}/{tot_gl} ({100*tot_gl_m/max(1,tot_gl):.1f}%)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
