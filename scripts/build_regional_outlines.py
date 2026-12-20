"""Build host outline records (`apps/review/src/lib/hostOutlines.json.gz`) for regional IDS forms
whose shape differs from han-compose's default Noto Sans CJK JP glyph, and include the GlyphWiki
outlines ids-input uses for IRG UCV and NUCV forms.

Two sources, both in Noto Sans CJK Regular (SIL OFL 1.1) so stroke weight and metrics match the site:
1. Regional Noto Sans CJK faces (KR, SC, TC, HK) from NotoSansCJK-Regular.ttc for every non-J
   BabelStone regional form with an `&X-…;` part whose regional face draws a distinct glyph from JP.
2. Native-host part swaps where all five Noto Sans CJK faces share the JP glyph, keeping the host's
   unchanged parts and fitting the replacement component into the replaced part's box (e.g. 黙 MT:
   黙's native 犬 + 灬 with 黑's native top in 里's box).
"""

from __future__ import annotations

import base64
import gzip
import json
import math
import re
import struct
from collections import defaultdict
from pathlib import Path
from typing import Any

from fontTools.pens.recordingPen import RecordingPen
from fontTools.ttLib import TTCollection

ROOT = Path(__file__).resolve().parents[1]
HOST_OUTLINES = ROOT / "apps" / "review" / "src" / "lib" / "hostOutlines.json.gz"
# GlyphWiki outlines of the IRG UCV and NUCV forms, from ids-input's UCV data; the composer reads
# them as host outlines for the form references the UCV form data names.
UCV_OUTLINES = ROOT / "apps" / "review" / "src" / "lib" / "ucvOutlines.json.gz"
NOTO_TTC = Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc")
NOTO_VF_TTC = Path.home() / ".nix-profile/share/fonts/opentype/noto-cjk/NotoSansCJK-VF.otf.ttc"
# Face indices in NotoSansCJK-Regular.ttc / NotoSansCJK-VF.otf.ttc: 0=JP, 1=KR, 2=SC, 3=TC, 4=HK
REGION_FACE = {"J": 0, "K": 1, "G": 2, "T": 3, "H": 4}
FLAG_TO_FACE = {"G": "G", "T": "T", "H": "H", "K": "K", "M": "H"}
QUANT = 4


def _contours_from_glyph(glyph_set: Any, glyph_name: str) -> list[tuple[str, list[tuple[float, float]]]]:
    """Extract (ops, points) contours from a CFF/OTF glyph via RecordingPen."""
    pen = RecordingPen()
    glyph_set[glyph_name].draw(pen)
    contours: list[tuple[str, list[tuple[float, float]]]] = []
    ops: list[str] = []
    pts: list[tuple[float, float]] = []
    for cmd, args in pen.value:
        if cmd == "moveTo":
            if ops:
                contours.append(("".join(ops), pts))
            ops = ["M"]
            pts = [args[0]]
        elif cmd == "lineTo":
            ops.append("L")
            pts.append(args[0])
        elif cmd == "curveTo":
            ops.append("C")
            pts.extend(args)
        elif cmd == "qCurveTo":
            # Split or encode quadratic curves if ever present
            ops.append(f"Q{len(args)}")
            pts.extend(args)
        elif cmd == "closePath":
            if ops:
                contours.append(("".join(ops), pts))
                ops, pts = [], []
    if ops:
        contours.append(("".join(ops), pts))
    return contours


def _contour_box(pts: list[tuple[float, float]]) -> tuple[float, float, float, float]:
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    return min(xs), min(ys), max(xs), max(ys)


def _encode_record(contours: list[tuple[str, list[tuple[float, float]]]]) -> dict[str, Any]:
    """Encode contours into han-compose's host/outlines.json.gz record format."""
    x0 = y0 = float("inf")
    x1 = y1 = float("-inf")
    ink = 0.0
    packed: list[list[str]] = []
    for ops, pts in contours:
        if not pts:
            continue
        flat: list[int] = []
        n = len(pts)
        for i, (x, y) in enumerate(pts):
            x0, y0 = min(x0, x), min(y0, y)
            x1, y1 = max(x1, x), max(y1, y)
            nx, ny = pts[(i + 1) % n]
            ink += math.hypot(nx - x, ny - y)
            flat.append(round(x * QUANT))
            flat.append(round(y * QUANT))
        raw = struct.pack(f"<{len(flat)}h", *flat)
        zeros = b"\x00" * len(raw)
        packed.append([ops, base64.b64encode(raw).decode("ascii"), base64.b64encode(zeros).decode("ascii")])
    return {
        "G": {"v": 0, "b": [round(x0, 2), round(y0, 2), round(x1, 2), round(y1, 2)], "p": packed},
        "ink": round(ink, 1),
    }


def _reverse_contour(ops: str, pts: list[tuple[float, float]]) -> tuple[str, list[tuple[float, float]]]:
    """Reverse a closed contour's winding direction while preserving exact curve geometry."""
    tokens = re.findall(r"Q\d+|[MLC]", ops)
    if not tokens or tokens[0] != "M" or not pts:
        return ops, pts
    segs: list[tuple[str, tuple[float, float], list[tuple[float, float]], tuple[float, float]]] = []
    cur = pts[0]
    idx = 1
    for tok in tokens[1:]:
        if tok == "L":
            end = pts[idx]
            segs.append(("L", cur, [], end))
            cur = end
            idx += 1
        elif tok == "C":
            c1, c2, end = pts[idx], pts[idx + 1], pts[idx + 2]
            segs.append(("C", cur, [c1, c2], end))
            cur = end
            idx += 3
        elif tok.startswith("Q"):
            n = int(tok[1:])
            ctrl = list(pts[idx : idx + n - 1])
            end = pts[idx + n - 1]
            segs.append((tok, cur, ctrl, end))
            cur = end
            idx += n
    if cur != pts[0]:
        segs.append(("L", cur, [], pts[0]))
    rev_ops = ["M"]
    rev_pts = [pts[0]]
    for kind, start, ctrl, _end in reversed(segs):
        rev_ops.append(kind)
        rev_pts.extend(reversed(ctrl))
        rev_pts.append(start)
    return "".join(rev_ops), rev_pts


def _contours_from_svg_d(d: str) -> list[tuple[str, list[tuple[float, float]]]]:
    """Parse an SVG path `d` from han-compose (y down, ASCENT=880) into font-unit (y up) contours
    with CFF winding direction (CCW outer contours, CW holes)."""
    tokens = re.findall(r"[MLQCZ]|[-+]?(?:\d+\.?\d*|\.\d+)", d)
    contours: list[tuple[str, list[tuple[float, float]]]] = []
    ops: list[str] = []
    pts: list[tuple[float, float]] = []
    i = 0
    cmd = ""
    while i < len(tokens):
        tok = tokens[i]
        if tok in "MLQCZ":
            cmd = tok
            i += 1
            if cmd == "Z":
                if ops:
                    contours.append(_reverse_contour("".join(ops), pts))
                    ops, pts = [], []
                continue
        if cmd == "M":
            if ops:
                contours.append(_reverse_contour("".join(ops), pts))
            ops = ["M"]
            pts = [(float(tokens[i]), 880.0 - float(tokens[i + 1]))]
            i += 2
            cmd = "L"
        elif cmd == "L":
            ops.append("L")
            pts.append((float(tokens[i]), 880.0 - float(tokens[i + 1])))
            i += 2
        elif cmd == "Q":
            ops.append("Q2")
            pts.append((float(tokens[i]), 880.0 - float(tokens[i + 1])))
            pts.append((float(tokens[i + 2]), 880.0 - float(tokens[i + 3])))
            i += 4
        elif cmd == "C":
            ops.append("C")
            pts.append((float(tokens[i]), 880.0 - float(tokens[i + 1])))
            pts.append((float(tokens[i + 2]), 880.0 - float(tokens[i + 3])))
            pts.append((float(tokens[i + 4]), 880.0 - float(tokens[i + 5])))
            i += 6
        else:
            raise ValueError(f"unexpected SVG path command {cmd!r}")
    if ops:
        contours.append(_reverse_contour("".join(ops), pts))
    return contours


def _vf_weight_for_scale(sx: float, sy: float, base_wght: float = 400.0) -> float:
    """Compensate optical stroke weight for non-uniform scaling using the Noto CJK VF `wght` axis.
    Biases toward the tighter axis so compressed vertical stems keep Regular optical weight."""
    eff = 0.65 * min(sx, sy) + 0.35 * max(sx, sy)
    return max(100.0, min(900.0, round(base_wght / eff, 1)))


def _cut_hei_top_from_tc_mo(tc_font: Any, wght: float | None = None) -> list[tuple[str, list[tuple[float, float]]]]:
    """Extract &X-00067; (top of 黑) from Noto Sans CJK TC 默 (U+9ED8), where it is natively
    designed as a narrow left-side component with a flat bottom horizontal and optical stem weight."""
    gs = tc_font.getGlyphSet(location={"wght": wght}) if wght is not None else tc_font.getGlyphSet()
    cmap = tc_font.getBestCmap()
    contours = _contours_from_glyph(gs, cmap[ord("默")])
    return [
        (ops, pts)
        for ops, pts in contours
        if _contour_box(pts)[2] < 515.0 and _contour_box(pts)[1] > 165.0
    ]


def _swap_mo_mt(tc_font: Any, vf_tc_font: Any | None = None) -> dict[str, Any]:
    """Build 黙 (MT, ⿱⿰&X-00067;犬灬) keeping 黙's native 犬 + 灬 (via han-compose's clean cut
    `㇯黙里`) and placing TC 默's native left-side &X-00067; (weight-compensated via Noto Sans CJK
    VF when available) into 里's bounding box."""
    import subprocess

    script = (
        'import { compose } from "han-compose";'
        'import { exportSource, sourceFor } from "han-compose/source";'
        'import { COMPOSER_VERSION } from "../cloudflare/src/composerVersions.ts";'
        'const exported = exportSource(`https://ids-input-composer.mkpoli.workers.dev/${COMPOSER_VERSION}/`);'
        'const base = await compose(sourceFor("㇯黙里", { exported, fontStyle: "sans" }), "㇯黙里");'
        'const rest = await compose(sourceFor("㇯黙犬", { exported, fontStyle: "sans" }), "㇯黙犬");'
        'const li = rest.parts.find(p => p.box[1] < 400 && p.box[0] < 400).box;'
        'console.log(JSON.stringify({ d: base.d, li }));'
    )
    out = subprocess.check_output(["bun", "-e", script], cwd=ROOT / "apps" / "review", text=True)
    data = json.loads(out.strip().splitlines()[-1])
    kept_contours = _contours_from_svg_d(data["d"])

    # Convert 里's SVG box [x, y_top, w, h] (y down, ASCENT=880) to font units [x0, y0, x1, y1] (y up).
    lx, ly, lw, lh = data["li"]
    lx0, ly0, lx1, ly1 = lx, 880.0 - (ly + lh), lx + lw, 880.0 - ly

    probe = _cut_hei_top_from_tc_mo(vf_tc_font, wght=400.0) if vf_tc_font is not None else _cut_hei_top_from_tc_mo(tc_font)
    px0 = min(_contour_box(pts)[0] for _, pts in probe)
    py0 = min(_contour_box(pts)[1] for _, pts in probe)
    px1 = max(_contour_box(pts)[2] for _, pts in probe)
    py1 = max(_contour_box(pts)[3] for _, pts in probe)

    sx = (lx1 - lx0) / (px1 - px0)
    sy = (ly1 - ly0) / (py1 - py0)
    if vf_tc_font is not None:
        wght = _vf_weight_for_scale(sx, sy)
        hei_top = _cut_hei_top_from_tc_mo(vf_tc_font, wght=wght)
    else:
        hei_top = probe

    hx0 = min(_contour_box(pts)[0] for _, pts in hei_top)
    hy0 = min(_contour_box(pts)[1] for _, pts in hei_top)
    hx1 = max(_contour_box(pts)[2] for _, pts in hei_top)
    hy1 = max(_contour_box(pts)[3] for _, pts in hei_top)

    sx = (lx1 - lx0) / (hx1 - hx0)
    sy = (ly1 - ly0) / (hy1 - hy0)
    fitted_hei_top = [
        (ops, [(lx0 + (x - hx0) * sx, ly0 + (y - hy0) * sy) for x, y in pts])
        for ops, pts in hei_top
    ]
    return _encode_record(kept_contours + fitted_hei_top)


def build_host_outlines(babelstone_bytes: bytes) -> dict[str, str]:
    """Write `apps/review/src/lib/hostOutlines.json.gz` when NotoSansCJK-Regular.ttc is available,
    or read its existing form map otherwise. Returns `{form: '&R-…;'}`."""
    if not NOTO_TTC.exists():
        if HOST_OUTLINES.exists():
            return json.loads(gzip.decompress(HOST_OUTLINES.read_bytes())).get("forms", {})
        return {}

    from glyph_atlas import custom_parts

    written = custom_parts.table()
    ttc = TTCollection(str(NOTO_TTC))
    fonts = {reg: ttc.fonts[idx] for reg, idx in REGION_FACE.items()}
    cmaps = {reg: font.getBestCmap() for reg, font in fonts.items()}
    glyph_sets = {reg: font.getGlyphSet() for reg, font in fonts.items()}

    bs: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for line in gzip.decompress(babelstone_bytes).decode().splitlines():
        if line.startswith("#"):
            continue
        char, _, rest = line.partition("\t")
        for tok in rest.split():
            m = re.fullmatch(r"([^(]+)(?:\(([^)]*)\))?", tok)
            if m:
                reg = re.sub(r"\[[^\]]*\]", "", m.group(2) or "")
                bs[char].append((m.group(1), reg))

    records: dict[str, dict[str, Any]] = {}
    forms: dict[str, str] = {}
    form_chars: dict[str, set[str]] = defaultdict(set)
    candidates: list[tuple[str, str, str, str]] = []

    for char, entries in sorted(bs.items()):
        if len(char) != 1:
            continue
        reg_entries = [(d, r) for d, r in entries if any(f in "GHTJKPVMSU" for f in r)]
        j_entries = [d for d, r in reg_entries if "J" in r]
        if not j_entries or len(j_entries) == len(reg_entries):
            continue
        jp_cid = cmaps["J"].get(ord(char))
        if jp_cid is None:
            continue
        for desc, reg in reg_entries:
            if "J" in reg:
                continue
            if not custom_parts.TOKEN.search(desc) or written.unknown(desc):
                continue
            form = written.spelt(desc)
            if not (custom_parts.IDENTIFIER.search(form) and custom_parts._arity(form[0])
                    and all(custom_parts.IDENTIFIER.fullmatch(tok) for tok in custom_parts.TOKEN.findall(form))
                    and not custom_parts.PRIVATE.search(form) and custom_parts.UNWRITTEN not in form):
                continue
            for flag in reg:
                face = FLAG_TO_FACE.get(flag)
                cid = cmaps[face].get(ord(char)) if face else None
                if face and cid and cid != jp_cid:
                    candidates.append((char, form, face, cid))
                    form_chars[form].add(char)
                    break

    for char, form, face, cid in candidates:
        if len(form_chars[form]) != 1:
            continue
        entity = f"&R-{ord(char):04X}-{face};"
        if entity not in records:
            records[entity] = _encode_record(_contours_from_glyph(glyph_sets[face], cid))
        forms[form] = entity

    # Native-host part swap: 黙 (MT, ⿱⿰&X-00067;犬灬) keeps 黙's 犬+灬 and replaces 里 with TC 默's
    # native left-side &X-00067; (weight-compensated via Noto Sans CJK VF when available).
    vf_tc = TTCollection(str(NOTO_VF_TTC)).fonts[REGION_FACE["T"]] if NOTO_VF_TTC.exists() else None
    mo_form = "⿱⿰&X-00067;犬灬"
    mo_entity = "&R-9ED9-M;"
    records[mo_entity] = _swap_mo_mt(fonts["T"], vf_tc)
    forms[mo_form] = mo_entity

    if UCV_OUTLINES.exists():
        ucv = json.loads(gzip.decompress(UCV_OUTLINES.read_bytes()))
        records.update(ucv.get("records", {}))
        # The UCV forms name a few CHISE components by &CDP-…; their outlines are filed by the
        # GlyphWiki name the UCV list gives them.
        from build_ucv_parts_data import part_names

        for reference in part_names():
            glyph = f"&GW-{reference[1:-1].lower()};"
            if reference.startswith("&CDP-") and glyph in records:
                records[reference] = records[glyph]

    payload = {
        "license": "SIL OFL 1.1; GlyphWiki data and article licence",
        "source": "Noto Sans CJK Regular (JP/KR/SC/TC/HK); GlyphWiki glyphs of the IRG UCV and NUCV forms via ids-input at a0eab3e814a8018ddfb41d1df767b4cea673ea4a",
        "records": dict(sorted(records.items())),
        "forms": dict(sorted(forms.items())),
    }
    HOST_OUTLINES.write_bytes(gzip.compress(json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8"), mtime=0))
    return forms
