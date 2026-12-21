"""Regression checks for shipped 4-stroke split 艹 Noto Sans cuts."""
import json
from functools import cache
from io import BytesIO
from pathlib import Path

from fontTools.ttLib import TTFont

ROOT = Path(__file__).resolve().parents[1]
EXCLUDED_NON_GRASS = {0x66B5, 0x8332, 0x83EB}  # 暵(廿), 茲(䒑), 菫(廿)


@cache
def load_woff(chunk_name: str) -> TTFont:
    return TTFont(BytesIO((ROOT / f"apps/review/static/fonts/ivd-sans/{chunk_name}.woff2").read_bytes()))


def uvs_variants(font: TTFont, base: int) -> dict[int, str]:
    return {
        sel: gname
        for table in font["cmap"].tables if table.format == 14
        for sel, pairs in table.uvsDict.items()
        for code, gname in pairs if code == base
    }


def grass_rows() -> list[tuple[int, int, list[str]]]:
    rows = []
    for line in (ROOT / "data/vocab/ivd-regional-fonts.tsv").read_text().splitlines():
        if not line or line.startswith("#") or line.startswith("sequence"):
            continue
        cols = line.split("\t")
        if cols[2] == "noto-cut" and cols[6].startswith("noto-cut-grass-"):
            base, sel = (int(x, 16) for x in cols[0].split())
            rows.append((base, sel, cols))
    return rows


def test_grass_cuts_cover_all_266_bases_and_exclude_nian_items():
    rows = grass_rows()
    bases = {base for base, _, _ in rows}
    assert len(bases) == 266
    assert bases.isdisjoint(EXCLUDED_NON_GRASS)
    # Key compounds, standard 艹 bases, KR looks-plain bases, inverted KS pairs, and 3-stroke joins
    for expected in (
        0x5854, 0x60F9, 0x614C, 0x6479, 0x82AF, 0x8349, 0x83EF, 0x842C, 0x85CF, 0x861A,
        0x44C6, 0x44E1, 0x453C, 0x7479, 0x827B, 0x827C, 0x82D6, 0x82FC, 0x831F, 0x8326,
        0x8372, 0x8480, 0x8646,
    ):
        assert expected in bases

    # Verify excluded 廿/䒑 bases are NOT cut as 艹 (served from native Noto Sans regional, zero Dotum)
    tsv = {}
    dotum_rows = []
    for line in (ROOT / "data/vocab/ivd-regional-fonts.tsv").read_text().splitlines():
        if not line or line.startswith("#") or line.startswith("sequence"):
            continue
        cols = line.split("\t")
        if cols[2] == "dotum":
            dotum_rows.append(cols[0])
        base = int(cols[0].split()[0], 16)
        if base in EXCLUDED_NON_GRASS and cols[2] in ("dotum", "noto-cut", "regional"):
            tsv[base] = cols[2]
    assert dotum_rows == []
    assert tsv == {0x66B5: "regional", 0x8332: "regional", 0x83EB: "regional"}


def test_inverted_grass_pairs_joins_and_ping_hk_override():
    # 6 inverted SC/JP pairs: E0100 is 3-stroke 艹 (jp-char), E0101 is 4-stroke 十十 (noto-cut)
    for base in (0x44C6, 0x44C7, 0x44E1, 0x7479, 0x8372, 0x8480):
        block = f"{base >> 10:02x}"
        mapping = json.loads((ROOT / f"apps/review/static/fonts/ivd-sans/map-{block}.json").read_text())
        assert mapping[f"{base:X}:0"][0] == "c"
        assert mapping[f"{base:X}:1"][0] == "h"
        assert mapping[f"{base:X}:1"][2] == "Noto Sans cut"

    # 4 bases natively 4-stroke 十十 in Noto Sans JP: 3-stroke selector -> joined noto-cut, 4-stroke -> jp-char
    for base, join_idx, plain_idx in ((0x827C, 0, 1), (0x82D6, 0, 1), (0x82FC, 1, 0), (0x8326, 0, 1)):
        block = f"{base >> 10:02x}"
        mapping = json.loads((ROOT / f"apps/review/static/fonts/ivd-sans/map-{block}.json").read_text())
        assert mapping[f"{base:X}:{join_idx}"][0] == "h"
        assert mapping[f"{base:X}:{join_idx}"][2] == "Noto Sans cut"
        assert mapping[f"{base:X}:{plain_idx}"][0] == "c"

    # 荓 (U+8353 E0103): 4-stroke 十十 + 并 served natively from Noto Sans HK
    mapping = json.loads((ROOT / "apps/review/static/fonts/ivd-sans/map-20.json").read_text())
    entry = mapping["8353:3"]
    assert entry[0] == "r" and "KR" in entry[2]


def test_every_grass_cut_is_shipped_with_preserved_metrics_and_bounds():
    rows = grass_rows()
    maps: dict[str, dict] = {}
    for base, sel, cols in rows:
        block = f"{base >> 10:02x}"
        if block not in maps:
            maps[block] = json.loads((ROOT / f"apps/review/static/fonts/ivd-sans/map-{block}.json").read_text())
        entry = maps[block][f"{base:X}:{sel - 0xE0100}"]
        assert entry[0] == "h" and entry[2] == "Noto Sans cut"
        font = load_woff(entry[1])
        plain_name = font.getBestCmap()[base]
        cut_name = uvs_variants(font, base)[sel]
        assert cut_name != plain_name
        assert font["hmtx"][cut_name][0] == font["hmtx"][plain_name][0]
        glyf = font["glyf"]
        g_plain, g_cut = glyf[plain_name], glyf[cut_name]
        assert (g_cut.xMin, g_cut.yMin, g_cut.xMax, g_cut.yMax) == (
            g_plain.xMin, g_plain.yMin, g_plain.xMax, g_plain.yMax
        )
        # Splitting the 艹 horizontal bar increases contour count by at least 1 (or alters contour geometry)
        assert g_cut.getCoordinates(glyf)[0] != g_plain.getCoordinates(glyf)[0]


def test_misc_noto_cuts_for_hao_zhuo_and_yu_are_shipped():
    for base, sel in ((0x6DCF, 0xE0102), (0x72B3, 0xE0100), (0x7AAC, 0xE0103)):
        block = f"{base >> 10:02x}"
        mapping = json.loads((ROOT / f"apps/review/static/fonts/ivd-sans/map-{block}.json").read_text())
        entry = mapping[f"{base:X}:{sel - 0xE0100}"]
        assert entry[0] == "h" and entry[2] == "Noto Sans cut"
        font = load_woff(entry[1])
        plain_name = font.getBestCmap()[base]
        cut_name = uvs_variants(font, base)[sel]
        assert cut_name != plain_name
        assert font["hmtx"][cut_name][0] == font["hmtx"][plain_name][0]
