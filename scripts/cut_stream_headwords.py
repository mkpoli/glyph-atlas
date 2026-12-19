#!/usr/bin/env python3
"""Cut a dictionary's headwords from a scan of an edition whose page breaks differ from the table's.

    uv run scripts/cut_stream_headwords.py guangyun-zecuntang jusong work/guangyun-jusong \
        --table cache/tshet-uinh-data --pdf cache/commons/jusong-guangyun \
        --fonts <serif CJK font>,cache/fonts/PlangothicP1-Regular.ttf,... \
        --report work/guangyun-jusong.report.json

Instead of requiring a page-number column for the target printing, this script reads the table as one
ordered stream of headwords across the book, locates each half-leaf's contiguous slice `[start, end)`
by finding the strongest monotonic chain of high-similarity font-anchor matches in the search window,
and then runs `glyph_atlas.tape` (`solve`, `posterior`) on that slice. Every aligned
headword is kept, including IDS-only and blank labels; scores remain review metadata.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import re
import sys
from bisect import bisect_left
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path
from urllib.parse import quote

import numpy as np
import yaml
from PIL import Image

from glyph_atlas import align, guangyun, images, longkan, pianhai, tables, tape
from glyph_atlas.classify import Classifier
from glyph_atlas.detect import Detector
from glyph_atlas.importers.honkoku_data import canvas_page, canvases, fetch_manifest
from glyph_atlas.net import DownloadError
from glyph_atlas.registry import SOURCES
from glyph_atlas.review.suggestions import classifier_path
from glyph_atlas.schema import (
    Box,
    Classification,
    Dating,
    Document,
    Licence,
    Line,
    Page,
    Register,
    ReviewState,
    Rights,
    Script,
    Unit,
    UnitRole,
)

RUN = Path("models/align/runs/collection-v2.yaml")
SEGMENTATION = "stream-tape-v1"
COST = 0.5
ANCHOR_HIT = 0.62
MIN_CHAIN = 4
MIN_CHAIN_SCORE = 0.8
MAX_STEP = 15
PAD = 8


@dataclass(frozen=True)
class StreamEntry:
    entry_id: str
    volume: str
    char: str
    gloss: int
    encoded: bool
    meta: dict
    role: UnitRole = UnitRole.HEADWORD
    edition_page: int | None = None


_JIYUN_VOLUME_STARTS: dict[str, str] = {
    "一東": "1",
    "十虞": "2",
    "一先": "3",
    "十二庚": "4",
    "一蕫": "5",
    "二十七銑": "6",
    "一送": "7",
    "三十二霰": "8",
    "一屋": "9",
    "十八藥": "10",
}


def _is_encoded_char(text: str) -> bool:
    if len(text) != 1:
        return False
    cp = ord(text)
    pua = (0xE000 <= cp <= 0xF8FF) or (0xF0000 <= cp <= 0xFFFFD) or (0x100000 <= cp <= 0x10FFFD)
    return not pua


def _cjk_len(text: str) -> int:
    return len(re.sub(r"[^\u3400-\u9FFF\uF900-\uFAFF\U00020000-\U0003FFFF]", "", text))


def build_edition_page_spans(stream: list[StreamEntry]) -> dict[int, tuple[int, int]]:
    """Map each `edition_page` present in `stream` to its contiguous `[lo, hi)` index span."""
    spans: dict[int, tuple[int, int]] = {}
    for idx, entry in enumerate(stream):
        ep = entry.edition_page
        if ep is None:
            continue
        if ep not in spans:
            spans[ep] = (idx, idx + 1)
        else:
            lo, _ = spans[ep]
            spans[ep] = (lo, idx + 1)
    return spans


def edition_page_window(
    spans: dict[int, tuple[int, int]],
    expected_page: int,
    pad_pages: int = 1,
) -> tuple[int, int] | None:
    """Return the combined `[lo, hi)` stream slice covering `expected_page ± pad_pages`."""
    lo: int | None = None
    hi: int | None = None
    for p in range(expected_page - pad_pages, expected_page + pad_pages + 1):
        span = spans.get(p)
        if span is None:
            continue
        lo = span[0] if lo is None else min(lo, span[0])
        hi = span[1] if hi is None else max(hi, span[1])
    if lo is None or hi is None:
        return None
    return (lo, hi)


def read_stream(kind: str, table: Path, edition: str | None = None) -> list[StreamEntry]:
    """Read a headword table into one ordered list of `StreamEntry` records."""
    if kind == "guangyun":
        by_leaf = guangyun.read_entries(table)
        out: list[StreamEntry] = []
        for (vol, _leaf, _side), cols in sorted(by_leaf.items()):
            for _col, rows in sorted(cols.items()):
                for e in rows:
                    row = e.row
                    meta = {
                        "entry_id": e.entry_id,
                        "volume": vol,
                        "小韻號": row.get("小韻號", ""),
                        "反切": row.get("反切", ""),
                        "音韻地位": row.get("音韻地位", ""),
                    }
                    if e.corrected:
                        meta["standard_form"] = e.corrected
                    out.append(StreamEntry(
                        entry_id=e.entry_id,
                        volume=vol,
                        char=e.head.char,
                        gloss=e.head.gloss,
                        encoded=e.encoded,
                        meta=meta,
                    ))
        return out
    if kind == "guangyun-csv":
        csv_path = table / "广韵.csv" if table.is_dir() else table
        if not csv_path.is_file():
            raise FileNotFoundError(f"no 广韵.csv at {csv_path}")
        raw_rows: list[tuple[int, int, int, dict[str, str]]] = []
        with csv_path.open(encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            use_edition = bool(edition and reader.fieldnames and edition in reader.fieldnames)
            for row_num, values in enumerate(reader, 1):
                vol_s = (values.get("卷序") or "1").strip() or "1"
                vol_n = int(vol_s) if vol_s.isdigit() else 1
                ep: int | None = None
                if use_edition:
                    ps = (values.get(edition or "") or "").strip()
                    if ps.isdigit():
                        ep = int(ps)
                sort_ep = ep if ep is not None else 999999
                raw_rows.append((vol_n, sort_ep, row_num, values))
        if edition:
            raw_rows.sort(key=lambda item: (item[0], item[1], item[2]))
        out = []
        for vol_n, sort_ep, row_num, values in raw_rows:
            char = (values.get("字头") or "").strip()
            if not char:
                continue
            entry_id = (values.get("广韵ID") or "").strip() or f"gycsv-{row_num:05d}"
            ep = sort_ep if sort_ep != 999999 else None
            meta = {
                "entry_id": entry_id,
                "volume": str(vol_n),
                "韵目": (values.get("韵目") or "").strip(),
                "反切": (values.get("反切") or "").strip(),
                "地位": (values.get("地位") or "").strip(),
            }
            if ep is not None:
                meta["edition_page"] = ep
            out.append(StreamEntry(
                entry_id=entry_id,
                volume=str(vol_n),
                char=char,
                gloss=_cjk_len(values.get("注文") or ""),
                encoded=_is_encoded_char(char),
                meta=meta,
                edition_page=ep,
            ))
        return out
    if kind == "jiyun-csv":
        csv_path = table / "集韵.csv" if table.is_dir() else table
        if not csv_path.is_file():
            raise FileNotFoundError(f"no 集韵.csv at {csv_path}")
        page_col = edition or "明州页码"
        deduped: list[tuple[int, dict[str, str], int | None, str]] = []
        last_pos_key: tuple[int | None, str] | None = None
        with csv_path.open(encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            has_page_col = bool(reader.fieldnames and page_col in reader.fieldnames)
            for row_num, values in enumerate(reader, 1):
                ps = (values.get(page_col) or "").strip() if has_page_col else ""
                ep = int(ps) if ps.isdigit() else None
                pos_idx = (values.get("述古明州索引") or "").strip()
                pos_key = (ep, pos_idx) if (ep is not None and pos_idx) else None
                if pos_key is not None and pos_key == last_pos_key:
                    # Skip duplicate 〖同上〗 rows pointing to the exact same printed headword position.
                    continue
                last_pos_key = pos_key
                deduped.append((row_num, values, ep, pos_idx))
        out = []
        vol = "1"
        i = 0
        n_rows = len(deduped)
        while i < n_rows:
            row_num, values, ep, pos_idx = deduped[i]
            rhyme = (values.get("韵目") or "").strip()
            if rhyme in _JIYUN_VOLUME_STARTS:
                vol = _JIYUN_VOLUME_STARTS[rhyme]
            raw_head = (values.get("字头") or "").strip()
            if "｜" in raw_head:
                parts = [p.strip() for p in raw_head.split("｜") if p.strip()]
                j = i + 1
                while j < n_rows and (deduped[j][1].get("字头") or "").strip() == raw_head and (deduped[j][1].get("训释") or "").strip() == "〖同上〗":
                    j += 1
                group_rows = deduped[i:j]
                for k, (g_num, g_vals, g_ep, g_pos) in enumerate(group_rows):
                    ch = parts[k] if k < len(parts) else parts[-1]
                    m_pos = re.match(r"(\d+)行(\d+)字", g_pos)
                    meta = {
                        "entry_id": f"jycsv-{g_num:05d}",
                        "volume": vol,
                        "韵目": (g_vals.get("韵目") or "").strip(),
                        "反切": (g_vals.get("反切") or "").strip(),
                    }
                    if g_ep is not None:
                        meta["edition_page"] = g_ep
                    if m_pos:
                        meta["col"] = int(m_pos.group(1))
                        meta["col_pos"] = int(m_pos.group(2))
                    gloss_text = g_vals.get("训释") or ""
                    gloss_len = 0 if gloss_text.strip() == "〖同上〗" else _cjk_len(gloss_text)
                    out.append(StreamEntry(
                        entry_id=f"jycsv-{g_num:05d}",
                        volume=vol,
                        char=ch,
                        gloss=gloss_len,
                        encoded=_is_encoded_char(ch),
                        meta=meta,
                        edition_page=g_ep,
                    ))
                i = j
            else:
                m_pos = re.match(r"(\d+)行(\d+)字", pos_idx)
                meta = {
                    "entry_id": f"jycsv-{row_num:05d}",
                    "volume": vol,
                    "韵目": rhyme,
                    "反切": (values.get("反切") or "").strip(),
                }
                if ep is not None:
                    meta["edition_page"] = ep
                if m_pos:
                    meta["col"] = int(m_pos.group(1))
                    meta["col_pos"] = int(m_pos.group(2))
                out.append(StreamEntry(
                    entry_id=f"jycsv-{row_num:05d}",
                    volume=vol,
                    char=raw_head,
                    gloss=_cjk_len(values.get("训释") or ""),
                    encoded=_is_encoded_char(raw_head),
                    meta=meta,
                    edition_page=ep,
                ))
                i += 1
        return out
    if kind == "pianhai":
        return [
            StreamEntry(
                entry_id=e.entry_id,
                volume=e.volume,
                char=e.char,
                gloss=e.gloss,
                encoded=e.encoded,
                meta={"entry_id": e.entry_id, **e.meta},
            )
            for e in pianhai.read_entries(table, edition=edition)
        ]
    if kind == "longkan":
        if table.is_dir():
            direct = table / "龙龛手镜.csv"
            csv_path = direct if direct.exists() else next(table.rglob("龙龛手镜.csv"), None)
            if csv_path is None:
                raise FileNotFoundError(f"no 龙龛手镜.csv under {table}")
        else:
            csv_path = table
        rows_list: list[tuple[int, int, longkan.Entry]] = []
        with csv_path.open(encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            use_edition = bool(edition and reader.fieldnames and edition in reader.fieldnames)
            for row_num, values in enumerate(reader, 1):
                if use_edition:
                    page_str = (values.get(edition or "") or "").strip()
                    if not page_str.isdigit():
                        continue
                    sort_key = int(page_str)
                else:
                    sort_key = row_num
                entry = longkan.Entry(
                    row_num,
                    (values.get("字头") or "").strip(),
                    values.get("注文") or "",
                    (values.get("卷序") or "1").strip() or "1",
                    (values.get("部首") or "").strip(),
                    (values.get("四声") or "").strip(),
                    sort_key,
                    values.get("校勘记") or "",
                )
                rows_list.append((sort_key, row_num, entry))
        if edition:
            rows_list.sort(key=lambda item: (item[0], item[1]))
        out = []
        for _sort_key, row_num, entry in rows_list:
            chars = longkan.fields(entry)
            gloss_len = longkan.length(entry.gloss)
            for k, ch in enumerate(chars):
                text = ch or ""
                one = len(text) == 1
                cp = ord(text) if one else 0
                pua = (0xE000 <= cp <= 0xF8FF) or (0xF0000 <= cp <= 0xFFFFD) or (0x100000 <= cp <= 0x10FFFD)
                entry_id = f"lk-{row_num:05d}" if len(chars) == 1 else f"lk-{row_num:05d}-{k + 1}"
                out.append(StreamEntry(
                    entry_id=entry_id,
                    volume=entry.volume,
                    char=text,
                    gloss=gloss_len if k == len(chars) - 1 else 0,
                    encoded=one and not pua,
                    meta={
                        "entry_id": entry_id,
                        "volume": entry.volume,
                        "radical": entry.section,
                        "tone": entry.tone,
                    },
                ))
        return out
    if kind == "xinxiu-yupian":
        from glyph_atlas import yupian as _yupian
        csv_path = table / "新修玉篇.csv" if table.is_dir() else table
        by_page = _yupian.read(csv_path, edition=edition or "金刻本")
        out = []
        for page_no in sorted(by_page):
            for entry in by_page[page_no]:
                chars = entry.heads if entry.heads is not None else longkan.fields(entry)
                gloss_len = longkan.length(entry.gloss)
                for k, ch in enumerate(chars):
                    text = ch or ""
                    one = len(text) == 1
                    cp = ord(text) if one else 0
                    pua = (0xE000 <= cp <= 0xF8FF) or (0xF0000 <= cp <= 0xFFFFD) or (0x100000 <= cp <= 0x10FFFD)
                    entry_id = f"xx-{entry.row:05d}" if len(chars) == 1 else f"xx-{entry.row:05d}-{k + 1}"
                    out.append(StreamEntry(
                        entry_id=entry_id,
                        volume=entry.volume,
                        char=text,
                        gloss=gloss_len if k == len(chars) - 1 else 0,
                        encoded=one and not pua,
                        meta={
                            "entry_id": entry_id,
                            "volume": entry.volume,
                            "radical": entry.section,
                            "table_page": page_no,
                        },
                    ))
        return out
    if kind == "syp":
        tsv = table / "SYP.tsv" if table.is_dir() else table
        out = []
        header: list[str] | None = None
        for line in tsv.read_text(encoding="utf-8").splitlines():
            if not line.strip() or line.startswith("#"):
                continue
            parts = line.split("\t")
            if header is None:
                header = parts
                continue
            row = dict(zip(header, parts, strict=False))
            entry_id = row.get("SYID", "").strip()
            char = row.get("Entry", "").strip()
            if not entry_id or not char:
                continue
            m = re.match(r"v(\d+)#", row.get("SY_vol_radical", ""))
            vol = m.group(1) if m else "1"
            one = len(char) == 1
            cp = ord(char) if one else 0
            pua = (0xE000 <= cp <= 0xF8FF) or (0xF0000 <= cp <= 0xFFFFD) or (0x100000 <= cp <= 0x10FFFD)
            gloss = len(re.sub(r"[^\u3400-\u9FFF\uF900-\uFAFF\U00020000-\U0003FFFF]", "", row.get("SY_def", "")))
            out.append(StreamEntry(
                entry_id=entry_id,
                volume=vol,
                char=char,
                gloss=gloss,
                encoded=one and not pua,
                meta={
                    "entry_id": entry_id,
                    "volume": vol,
                    "vol_radical": row.get("SY_vol_radical", ""),
                    "radical": row.get("SY_radical", ""),
                },
            ))
        return out
    if kind == "yuansha-yupian":
        if table.is_dir():
            direct = table / "圆沙大广益会玉篇_合册页码.tsv"
            tsv = direct if direct.exists() else next(table.glob("*.tsv"), None)
            if tsv is None:
                raise FileNotFoundError(f"no Yuansha Yupian TSV under {table}")
        else:
            tsv = table
        syp_gloss: dict[tuple[str, str] | str, int] = {}
        syp_path = tsv.parent / "SYP.tsv"
        if syp_path.is_file():
            syp_header: list[str] | None = None
            for line in syp_path.read_text(encoding="utf-8").splitlines():
                if not line.strip() or line.startswith("#"):
                    continue
                parts = line.split("\t")
                if syp_header is None:
                    syp_header = parts
                    continue
                srow = dict(zip(syp_header, parts, strict=False))
                sch = srow.get("Entry", "").strip()
                if not sch:
                    continue
                m = re.match(r"v(\d+)#", srow.get("SY_vol_radical", ""))
                svol = m.group(1) if m else "1"
                g = len(re.sub(r"[^\u3400-\u9FFF\uF900-\uFAFF\U00020000-\U0003FFFF]", "", srow.get("SY_def", "")))
                syp_gloss.setdefault((svol, sch), g)
                syp_gloss.setdefault(sch, g)
        out = []
        with tsv.open(encoding="utf-8-sig", newline="") as handle:
            for row_num, row in enumerate(csv.DictReader(handle, delimiter="\t"), 1):
                seq_str = (row.get("序号") or "").strip()
                entry_id = f"ys-{int(seq_str):05d}" if seq_str.isdigit() else f"ys-{row_num:05d}"
                vol = (row.get("卷") or "1").strip() or "1"
                raw_char = (row.get("字头") or "").strip()
                char = "" if raw_char in ("", "□") else raw_char
                one = len(char) == 1
                cp = ord(char) if one else 0
                pua = (0xE000 <= cp <= 0xF8FF) or (0xF0000 <= cp <= 0xFFFFD) or (0x100000 <= cp <= 0x10FFFD)
                encoded = one and not pua
                typ = (row.get("类型") or "").strip()
                if typ and typ != "正字":
                    gloss = 2
                elif encoded:
                    gloss = syp_gloss.get((vol, char), syp_gloss.get(char, 6))
                else:
                    gloss = 6
                meta = {
                    "entry_id": entry_id,
                    "volume": vol,
                    "radical": (row.get("部首") or "").strip(),
                    "rad_seq": (row.get("部序") or "").strip(),
                    "type": typ,
                    "hepage": (row.get("合页") or "").strip(),
                    "ce": (row.get("册") or "").strip(),
                    "page": (row.get("页码") or "").strip(),
                }
                parent = (row.get("属字") or "").strip()
                if parent:
                    meta["parent"] = parent
                note = (row.get("提示") or "").strip()
                if note:
                    meta["note"] = note
                out.append(StreamEntry(
                    entry_id=entry_id,
                    volume=vol,
                    char=char,
                    gloss=gloss,
                    encoded=encoded,
                    meta=meta,
                ))
        return out
    if kind == "kanripo":
        out = []
        files = sorted(table.glob("KR*_*.txt"))
        has_numbered = any(
            fp.stem.rsplit("_", 1)[-1].isdigit() and int(fp.stem.rsplit("_", 1)[-1]) > 0
            for fp in files
        )
        for fp in files:
            m_vol = fp.stem.rsplit("_", 1)[-1]
            if not m_vol.isdigit():
                continue
            if int(m_vol) == 0 and has_numbered:
                continue
            vol = "1" if int(m_vol) == 0 else str(int(m_vol))
            lines = [ln for ln in fp.read_text(encoding="utf-8").splitlines() if not ln.startswith("#") and not ln.startswith("<pb:")]
            body = "".join(lines).replace("¶", "").replace(")(", "")
            start_idx = body.find("○")
            if start_idx >= 0:
                body = body[start_idx:]
            pos = 0
            seq = 0
            pending: list[tuple[str, bool]] = []
            while pos < len(body):
                ch = body[pos]
                if ch == "○":
                    # Rhyme numbers (e.g. 二○冬, 十一○模) precede ○ and are not headwords.
                    pending.clear()
                    pos += 1
                elif ch == "(":
                    depth = 1
                    end = pos + 1
                    while end < len(body) and depth > 0:
                        if body[end] == "(":
                            depth += 1
                        elif body[end] == ")":
                            depth -= 1
                        end += 1
                    gloss_len = max(0, end - pos - 2)
                    if pending:
                        for k_i, (head, enc) in enumerate(pending):
                            seq += 1
                            out.append(StreamEntry(
                                entry_id=f"v{int(vol):02d}-{seq:05d}",
                                volume=vol,
                                char=head,
                                gloss=gloss_len if k_i == len(pending) - 1 else 0,
                                encoded=enc,
                                meta={"volume": vol, "seq": seq},
                            ))
                        pending.clear()
                    pos = end
                elif ch == "[":
                    depth = 1
                    end = pos + 1
                    while end < len(body) and depth > 0:
                        if body[end] == "[":
                            depth += 1
                        elif body[end] == "]":
                            depth -= 1
                        end += 1
                    pending.append((body[pos:end], False))
                    pos = end
                elif body.startswith("&KR", pos):
                    end = body.find(";", pos)
                    if end > pos:
                        pending.append((body[pos : end + 1], False))
                        pos = end + 1
                    else:
                        pos += 1
                else:
                    cp = ord(ch)
                    if (0x3400 <= cp <= 0x9FFF) or (0xF900 <= cp <= 0xFAFF) or (0x20000 <= cp <= 0x3FFFF):
                        pending.append((ch, True))
                    pos += 1
        return out
    if kind == "kanripo-spaced":
        out = []
        tok = re.compile(r"^(&[A-Za-z0-9-]+;|[\u3400-\u9fff\uf900-\ufaff\U00020000-\U000323af])\u3000{2,}(.*)")
        for fp in sorted(table.glob("KR*_*.txt")):
            m_vol = fp.stem.rsplit("_", 1)[-1]
            if not m_vol.isdigit() or int(m_vol) == 0:
                continue
            vol = str(int(m_vol))
            seq = 0
            for ln in fp.read_text(encoding="utf-8").splitlines():
                m = tok.match(ln)
                if not m:
                    continue
                head = m.group(1)
                seq += 1
                out.append(StreamEntry(
                    entry_id=f"v{int(vol):02d}-{seq:05d}",
                    volume=vol,
                    char=head,
                    gloss=len(m.group(2).strip()),
                    encoded=len(head) == 1,
                    meta={"volume": vol, "seq": seq},
                ))
        return out
    if kind == "kanripo-kangxi":
        out = []
        kx_re = re.compile(
            r"(?:[\)\u3000\n]|^)(?:[一二三四五六七八九十廿卅]{1,3}\u3000*)?"
            r"(&[A-Za-z0-9-]+;|[\u3400-\u9fff\uf900-\ufaff\U00020000-\U000323af])"
            r"(?:古文[^\(\n]{1,12}\u3000*)?"
            r"\((?:唐韻|廣韻|集韻|韻會|韻㑹|正韻|字彙|字彚|正字通|說文|玉篇|篇海|類篇|龍龕|海篇|五音|改併|切韻|俗|同|補|音|按|註|本|或|古)"
        )
        for fp in sorted(table.glob("KR*_*.txt")):
            m_vol = fp.stem.rsplit("_", 1)[-1]
            if not m_vol.isdigit() or int(m_vol) <= 1:
                continue
            vol = str(int(m_vol))
            lines = [ln for ln in fp.read_text(encoding="utf-8").splitlines() if not ln.startswith("#") and not ln.startswith("<pb:")]
            body = "\n".join(lines).replace("¶", "")
            for seq, m in enumerate(kx_re.finditer(body), start=1):
                head = m.group(1)
                out.append(StreamEntry(
                    entry_id=f"v{int(vol):02d}-{seq:05d}",
                    volume=vol,
                    char=head,
                    gloss=40,
                    encoded=len(head) == 1,
                    meta={"volume": vol, "seq": seq},
                ))
        return out
    if kind == "unihan-kangxi":
        idx_file = table / "Unihan_DictionaryIndices.txt" if table.is_dir() else table
        irg_file = (table / "Unihan_IRGSources.txt") if table.is_dir() else table.with_name("Unihan_IRGSources.txt")
        by_pos: dict[tuple[int, int], tuple[int, str]] = {}
        kx_val = re.compile(r"^(\d+)\.(\d{2})0$")
        for ln in idx_file.read_text(encoding="utf-8").splitlines():
            if "\tkKangXi\t" not in ln:
                continue
            cp, _, val = ln.split("\t", 2)
            m = kx_val.match(val.strip())
            if m:
                code = int(cp.split("+")[1], 16)
                key = (int(m.group(1)), int(m.group(2)))
                prev = by_pos.get(key)
                # Prefer unified ideographs over CJK Compatibility Ideographs (U+F900..U+FAFF) when sharing (pg, idx).
                if prev is None or (0xF900 <= prev[0] <= 0xFAFF and not (0xF900 <= code <= 0xFAFF)):
                    by_pos[key] = (code, chr(code))
        if irg_file.is_file():
            gkx_val = re.compile(r"^GKX-(\d+)\.(\d{2})$")
            for ln in irg_file.read_text(encoding="utf-8").splitlines():
                if "\tkIRG_GSource\tGKX-" not in ln:
                    continue
                cp, _, val = ln.split("\t", 2)
                m = gkx_val.match(val.strip())
                if m:
                    code = int(cp.split("+")[1], 16)
                    key = (int(m.group(1)), int(m.group(2)))
                    if key not in by_pos:
                        by_pos[key] = (code, chr(code))
        # Exact (page, entry) starts of the 36 Kangxi sections + 補遺/備考 (verified against Unihan kKangXi).
        bounds = [
            ((75, 1), "2"), ((91, 1), "3"), ((146, 5), "4"),
            ((171, 1), "5"), ((223, 1), "6"), ((254, 22), "7"),
            ((281, 11), "8"), ((307, 1), "9"), ((356, 1), "10"),
            ((375, 1), "11"), ((416, 28), "12"), ((477, 1), "13"),
            ((489, 1), "14"), ((509, 1), "15"), ((565, 1), "16"),
            ((603, 1), "17"), ((665, 1), "18"), ((705, 27), "19"),
            ((725, 1), "20"), ((755, 24), "21"), ((839, 20), "22"),
            ((877, 1), "23"), ((944, 26), "24"), ((973, 1), "25"),
            ((1017, 1), "26"), ((1076, 19), "27"), ((1111, 1), "28"),
            ((1133, 1), "29"), ((1204, 1), "30"), ((1267, 42), "31"),
            ((1295, 1), "32"), ((1345, 1), "33"), ((1399, 1), "34"),
            ((1433, 1), "35"), ((1465, 1), "36"), ((1518, 36), "37"),
            ((1539, 1), "39"),
        ]
        keys = [b[0] for b in bounds]
        out = []
        for (pg, idx), (_, ch) in sorted(by_pos.items()):
            pos = bisect_left(keys, (pg, idx + 1)) - 1
            vol = bounds[max(0, pos)][1]
            out.append(StreamEntry(
                entry_id=f"kx-{pg:04d}-{idx:02d}",
                volume=vol,
                char=ch,
                gloss=40,
                encoded=True,
                meta={"volume": vol, "kangxi_ref": f"{pg:04d}.{idx:02d}0"},
            ))
        return out
    if kind == "wikisource-zyyy":
        ws_file = table / "zhengwen.wikitext" if table.is_dir() else table
        txt = ws_file.read_text(encoding="utf-8")
        body = re.sub(r"\{\{Header.*?\}\}", "", txt, flags=re.DOTALL)
        body = re.sub(r"\{\{!\|([^|}]*)\|[^}]*\}\}", r"\1", body)
        body = re.sub(r"\{\{[^}]*\}\}", "", body)
        body = re.sub(r"\[[^\]]*\]", "", body)
        body = re.sub(r"（[^）]*）", "", body)
        body = re.sub(r"\([^)]*\)", "", body)
        out = []
        seq = 0
        rhyme = ""
        for ln in body.splitlines():
            ln = ln.strip()
            if not ln:
                continue
            if ln.startswith("==") and not ln.startswith("==="):
                rhyme = ln.strip("= ")
                continue
            if ln.startswith("="):
                continue
            for ch in ln:
                cp = ord(ch)
                if (0x3400 <= cp <= 0x9FFF) or (0xF900 <= cp <= 0xFAFF) or (0x20000 <= cp <= 0x3FFFF):
                    seq += 1
                    out.append(StreamEntry(
                        entry_id=f"zyyy-{seq:05d}",
                        volume="1",
                        char=ch,
                        gloss=20,
                        encoded=True,
                        meta={"volume": "1", "seq": seq, **({"rhyme": rhyme} if rhyme else {})},
                    ))
        return out
    if kind == "wangsan":
        csv_file = table / "韻書" / "王三.csv" if table.is_dir() else table
        out = []
        with csv_file.open(encoding="utf-8", newline="") as fh:
            for seq, row in enumerate(csv.DictReader(fh), start=1):
                head = (row.get("字頭") or "").strip()
                if not head:
                    continue
                gloss = len((row.get("釋義") or "").strip())
                cp = ord(head) if len(head) == 1 else 0
                is_cjk = (0x3400 <= cp <= 0x9FFF) or (0xF900 <= cp <= 0xFAFF) or (0x20000 <= cp <= 0x3FFFF)
                out.append(StreamEntry(
                    entry_id=f"ws-{seq:05d}",
                    volume="1",
                    char=head,
                    gloss=gloss,
                    encoded=is_cjk,
                    meta={
                        "volume": "1",
                        "seq": seq,
                        "page": row.get("頁號", ""),
                        "rhyme": row.get("韻目原貌", ""),
                    },
                ))
        return out
    if kind == "plain-list":
        txt_file = next(table.glob("*.txt"), None) if table.is_dir() else table
        if txt_file is None or not txt_file.is_file():
            raise FileNotFoundError(f"no headword list under {table}")
        out = []
        seq = 0
        for raw in txt_file.read_text(encoding="utf-8-sig").splitlines():
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            seq += 1
            char = "" if line == "□" else line
            one = len(char) == 1
            cp = ord(char) if one else 0
            pua = (0xE000 <= cp <= 0xF8FF) or (0xF0000 <= cp <= 0xFFFFD) or (0x100000 <= cp <= 0x10FFFD)
            encoded = one and not pua
            out.append(StreamEntry(
                entry_id=f"pl-{seq:05d}",
                volume="1",
                char=char,
                gloss=40,
                encoded=encoded,
                meta={"entry_id": f"pl-{seq:05d}", "volume": "1", "seq": seq},
            ))
        return out
    raise SystemExit(f"unknown stream reader {kind!r}")


def document_of(source: dict, copy: dict, volume: str) -> Document:
    vol_cfg = next((v for v in copy.get("volumes", []) if isinstance(v, dict) and str(v["volume"]) == str(volume)), {})
    printing = vol_cfg.get("printing", copy.get("printing", source["printing"]))
    copy_dating = vol_cfg["dating"] if "dating" in vol_cfg else copy.get("dating", [])
    corpus = source.get("corpus", "guangyun")
    return Document(
        id=f"{corpus}-{copy['id']}:{volume}",
        title=f"{source['work']}{source['volumes'][volume]}（{printing}，{copy['of']}）",
        source_refs={source["id"]: source["volumes"][volume], "images": copy["repository"]},
        holder=copy["holder"],
        shelfmark=copy.get("shelfmark"),
        production=copy.get("production", "printed/woodblock"),
        origin=copy.get("origin", "china"),
        genre=["dictionary"],
        text_register=Register(source["register"]),
        image_kind=copy["image_kind"],
        dating=[Dating(literal=str(d["literal"]), start=d["start"], end=d["end"], kind=d["kind"], evidence=d["evidence"])
                for d in [*copy_dating, *source["dating"]]],
        image_rights=Rights(licence=Licence(copy["licence"]), holder=copy["holder"], attribution=copy["attribution"],
                            evidence=copy.get("licence_evidence", copy["repository"])),
        text_rights=Rights(licence=Licence(source["licence"]), holder=source["publisher"], attribution=source["attribution"],
                           evidence=source["licence_evidence"]),
        meta={"volume": source["volumes"][volume], "edition": vol_cfg.get("title", copy["title"]), "copy": copy["id"]},
    )


def leaves(copy: dict, folder: Path | None, only: set[int] | None) -> Iterator[tuple[int, str, str | None, Image.Image | None]]:
    """Yield `(leaf_number, url, canvas_id, image)` in scan order."""
    if copy.get("kind") in ("ndl-iiif", "iiif-manifests"):
        if copy.get("kind") == "ndl-iiif":
            pids = [str(p) for p in copy["pids"]] if copy.get("pids") else [str(copy["pid"])]
            manifest_urls = [f"https://dl.ndl.go.jp/api/iiif/{pid}/manifest.json" for pid in pids]
        else:
            manifest_urls = [str(u) for u in copy["manifests"]]
        cache = images.images_root()
        cached_rows = {r.url: r for r in images._read_index(cache) if r.superseded_by is None}
        index = 0
        for m_url in manifest_urls:
            local = None
            if "digital.archives.go.jp/api/iiif/" in m_url:
                nid = m_url.rstrip("/").split("/")[-2]
                cand = Path("cache/naj") / nid / "manifest.json"
                if cand.is_file():
                    local = json.loads(cand.read_text(encoding="utf-8"))
            manifest = local if local is not None else fetch_manifest(m_url)
            for canvas in canvases(manifest):
                index += 1
                if only is not None and index not in only:
                    continue
                if copy.get("kind") == "ndl-iiif":
                    canvas_id, url, _, _ = canvas_page(canvas)
                else:
                    canvas_id = canvas.get("@id")
                    url = canvas["images"][0]["resource"]["@id"]
                try:
                    row = cached_rows.get(url)
                    path = images._file_for(cache, row) if row is not None else None
                    if path is None or not path.is_file():
                        images.fetch(url)
                        path = images.path_for(url)
                    if path is None:
                        raise images.ImageError(f"cached image missing for {url}")
                    image = Image.open(path).convert("RGB")
                except (DownloadError, images.ImageError, OSError) as exc:
                    print(json.dumps({"leaf": index, "error": str(exc)}, ensure_ascii=False), flush=True)
                    yield index, url, canvas_id, None
                    continue
                yield index, url, canvas_id, image
        return
    if copy.get("kind") == "local-images":
        if folder is None:
            raise SystemExit("--pdf is required as the image directory for local-images copies")
        base_url = copy["url_prefix"].rstrip("/")
        resolve = images.resolver()
        files = sorted(p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"})
        for index, path in enumerate(files, start=1):
            if only is not None and index not in only:
                continue
            url = f"{base_url}/{quote(path.name)}"
            if resolve(url) is None:
                images.register(path.resolve(), url)
            yield index, url, None, Image.open(path).convert("RGB")
        return
    if folder is None:
        raise SystemExit("--pdf is required for PDF copies")
    import pymupdf

    file_specs = copy["files"] if "files" in copy else [{"file": copy["file"], "sha1": copy.get("sha1")}]
    resolve = images.resolver()
    leaf_no = 0
    for spec in file_specs:
        fname = spec["file"] if isinstance(spec, dict) else spec
        expected_sha = spec.get("sha1") if isinstance(spec, dict) else None
        path = folder / fname
        if expected_sha and hashlib.sha1(path.read_bytes()).hexdigest() != expected_sha:
            raise SystemExit(f"{path} is not the file its source pins")
        with pymupdf.open(path) as document:
            for index in range(len(document)):
                leaf_no += 1
                if only is not None and leaf_no not in only:
                    continue
                embedded = document[index].get_images(full=True)
                if copy.get("kind") == "local-pdf":
                    url = f"{copy['repository']}#file={quote(fname)}&page={index + 1}"
                elif copy.get("kind") == "archive-pdf":
                    url = f"https://archive.org/download/{quote(Path(fname).stem, safe='')}/{quote(fname, safe='')}#page={index + 1}"
                else:
                    url = f"https://commons.wikimedia.org/wiki/Special:FilePath/{quote(fname.replace(' ', '_'))}#page={index + 1}"
                if len(embedded) == 1:
                    data = document.extract_image(embedded[0][0])
                    try:
                        img = Image.open(io.BytesIO(data["image"])).convert("RGB")
                    except OSError:
                        pix = document[index].get_pixmap(dpi=150)
                        data = {"image": pix.tobytes("jpeg"), "ext": "jpg"}
                        img = Image.open(io.BytesIO(data["image"])).convert("RGB")
                elif len(embedded) > 1:
                    pix = document[index].get_pixmap(dpi=150)
                    data = {"image": pix.tobytes("jpeg"), "ext": "jpg"}
                    img = Image.open(io.BytesIO(data["image"])).convert("RGB")
                else:
                    continue
                if resolve(url) is None:
                    scratch = folder / f".{leaf_no}.{data['ext']}"
                    scratch.write_bytes(data["image"])
                    try:
                        images.register(scratch, url)
                    finally:
                        scratch.unlink(missing_ok=True)
                yield leaf_no, url, None, img


def halves(
    image: Image.Image,
    boxes: list[Box],
    *,
    gutter_x: float | None = None,
    default_split: float | None = None,
) -> list[tuple[str, list[Box]]]:
    if image.width <= image.height:
        return [("single", boxes)]
    fallback = default_split if default_split is not None else image.width / 2
    split = gutter_x if gutter_x is not None and 0.25 * image.width <= gutter_x <= 0.75 * image.width else fallback
    return [
        ("right", [b for b in boxes if b.x + b.w / 2 > split]),
        ("left", [b for b in boxes if b.x + b.w / 2 <= split]),
    ]


def native(box: Box, times: int) -> Box:
    x0, y0 = box.x // times, box.y // times
    x1, y1 = -(-(box.x + box.w) // times), -(-(box.y + box.h) // times)
    return Box(x=x0, y=y0, w=x1 - x0, h=y1 - y0)


def sparse_half(
    boxes: list[Box],
    lowest: float,
    highest: float,
    min_height_ratio: float = tape.LEAST,
) -> tape.Half | None:
    """Variant of `tape.half` for long-gloss or narrow-gloss dictionaries with as few as 1 headword per half-leaf."""
    if len(boxes) < 40:
        return None
    strength, pitch, phase, tilt = tape.comb(boxes, lowest, highest)
    origin = phase / (2 * np.pi) * pitch
    centres = np.array([(b.x + b.w / 2, b.y + b.h / 2) for b in boxes], float)
    across = (centres[:, 0] - centres[:, 1] * tilt - origin) / pitch
    down = centres[:, 1] + centres[:, 0] * tilt
    gloss = float(np.median([b.h for b in boxes]))
    tall_ratio = min(tape.TALL, min_height_ratio)
    tall = [i for i, b in enumerate(boxes) if b.h >= tall_ratio * gloss]
    wide = [i for i in tall if boxes[i].w >= tape.WIDE * pitch]
    if len(wide) < 1:
        return None
    odd = float(np.angle(np.exp(1j * np.pi * across[wide]).mean()) / np.pi) % 2
    column = np.round((across - odd) / 2).astype(int)
    found: list[tuple[int, Box, float]] = []
    taken: set[int] = set()
    for i in wide:
        if boxes[i].h >= min_height_ratio * gloss:
            found.append((int(column[i]), boxes[i], float(down[i] - boxes[i].h / 2)))
    parts = [i for i in tall if i not in wide]

    def offset(i: int) -> float:
        return float(across[i] - odd - 2 * column[i])

    def overlap(i: int, j: int) -> float:
        a, b = boxes[i], boxes[j]
        return min(a.y + a.h, b.y + b.h) - max(a.y, b.y)

    for i in parts:
        if i in taken:
            continue
        mates = [
            j for j in parts
            if j != i and j not in taken and column[j] == column[i] and offset(i) * offset(j) < 0
            and overlap(i, j) >= tape.MEETS * min(boxes[i].h, boxes[j].h)
        ]
        if mates:
            j = max(mates, key=lambda m: overlap(i, m))
            taken |= {i, j}
            a, b = boxes[i], boxes[j]
            x1, y1, x2, y2 = min(a.x, b.x), min(a.y, b.y), max(a.x + a.w, b.x + b.w), max(a.y + a.h, b.y + b.h)
            if y2 - y1 >= min_height_ratio * gloss:
                found.append((int(column[i]), Box(x=x1, y=y1, w=x2 - x1, h=y2 - y1),
                              min(float(down[i] - a.h / 2), float(down[j] - b.h / 2))))
        else:
            taken.add(i)
            if boxes[i].h >= min_height_ratio * gloss:
                found.append((int(column[i]), boxes[i], float(down[i] - boxes[i].h / 2)))
    heights = np.array([b.h for b in boxes]) / 2
    top, bottom = float(np.percentile(down - heights, 1)), float(np.percentile(down + heights, 99))
    used = sorted({int(c) for c in column if (column == c).sum() >= 6}, reverse=True)

    def middle(c: int, y: float) -> float:
        return origin + (odd + 2 * c) * pitch + y * tilt

    height = bottom - top
    first = used[0] if used else 0
    candidates = sorted((((first - c) * height + place - top, c, box) for c, box, place in found if c in used), key=lambda z: z[0])
    return tape.Half(strength, pitch, tilt, gloss, top, bottom, used, middle, candidates)


def match_sparse(
    crops: np.ndarray,
    mat: np.ndarray,
    valid: np.ndarray,
    lo: int,
    hi: int,
    sim_min: float = 0.52,
    max_step: int = 60,
    gap_pen: float = 0.008,
) -> list[tuple[int, int, float]]:
    """Best strictly increasing `(candidate_idx, stream_idx, similarity)` chain in `stream[lo:hi]`."""
    if lo >= hi or len(crops) == 0:
        return []
    sub = mat[lo:hi]
    v = valid[lo:hi]
    sim = crops @ sub.T
    sim[:, ~v] = -1.0
    hits: list[tuple[int, int, float]] = []
    k = min(3, hi - lo)
    for j in range(len(crops)):
        top = np.argpartition(sim[j], -k)[-k:] if k < hi - lo else np.arange(hi - lo)
        for off in top:
            val = float(sim[j, off])
            if val >= sim_min:
                hits.append((j, lo + int(off), val))
    if not hits:
        return []
    hits.sort()
    dp = [h[2] - 0.50 for h in hits]
    prev = [-1] * len(hits)
    for b_idx, (jb, ib, sb) in enumerate(hits):
        for a_idx in range(b_idx - 1, -1, -1):
            ja, ia, _ = hits[a_idx]
            if jb - ja > 12:
                break
            if ja < jb and 0 < ib - ia <= max_step:
                cand = dp[a_idx] + (sb - 0.50) - gap_pen * (ib - ia - 1)
                if cand > dp[b_idx]:
                    dp[b_idx] = cand
                    prev[b_idx] = a_idx
    best = int(np.argmax(dp))
    chain: list[tuple[int, int, float]] = []
    cur = best
    while cur != -1:
        chain.append(hits[cur])
        cur = prev[cur]
    chain.reverse()
    return chain


def locate(crops: np.ndarray, mat: np.ndarray, valid: np.ndarray, lo: int, hi: int) -> tuple[int, int, int, float] | None:
    """Find the strongest monotonic chain of font-anchor hits inside `stream[lo:hi]`."""
    if lo >= hi or len(crops) == 0:
        return None
    sub = mat[lo:hi]
    v = valid[lo:hi]
    sim = crops @ sub.T
    sim[:, ~v] = -1.0
    hits: list[tuple[int, int, float]] = []
    k = min(2, hi - lo)
    for j in range(len(crops)):
        if k == 1:
            top = [0]
        else:
            top = np.argpartition(sim[j], -k)[-k:]
        for off in top:
            val = float(sim[j, off])
            if val >= ANCHOR_HIT:
                hits.append((j, lo + int(off), val))
    if len(hits) < MIN_CHAIN:
        return None
    hits.sort()
    dp = [h[2] - 0.5 for h in hits]
    prev = [-1] * len(hits)
    for b_idx, (jb, ib, sb) in enumerate(hits):
        for a_idx in range(b_idx - 1, -1, -1):
            ja, ia, _ = hits[a_idx]
            if jb - ja > MAX_STEP:
                break
            if ja < jb and 0 < ib - ia <= MAX_STEP:
                cand = dp[a_idx] + (sb - 0.5)
                if cand > dp[b_idx]:
                    dp[b_idx] = cand
                    prev[b_idx] = a_idx
    best_end = int(np.argmax(dp))
    chain = []
    cur = best_end
    while cur != -1:
        chain.append(hits[cur])
        cur = prev[cur]
    chain.reverse()
    if len(chain) < MIN_CHAIN or dp[best_end] < MIN_CHAIN_SCORE:
        return None
    return chain[0][1], chain[-1][1] + 1, len(chain), float(dp[best_end])


def ordered(found: list[tuple[int, int, bool]]) -> set[int]:
    """Longest strictly increasing sequence of stream start positions among borne-out half-leaves."""
    tails: list[int] = []
    chain: dict[int, tuple[int, int | None]] = {}
    last_of: list[int] = []
    for index, start, good in found:
        if not good:
            continue
        at = bisect_left(tails, start)
        chain[index] = (start, last_of[at - 1] if at else None)
        if at == len(tails):
            tails.append(start)
            last_of.append(index)
        else:
            tails[at], last_of[at] = start, index
    kept: set[int] = set()
    index = last_of[-1] if last_of else None
    while index is not None:
        kept.add(index)
        index = chain[index][1]
    return kept


def _unpaired_id(leaf: int, side: str, box: Box, seen: set[str]) -> str:
    """Stable geometry-derived ID for an unpaired cut (quantised native centre, collision-safe)."""
    cx = ((box.x + box.w // 2) // 16) * 16
    cy = ((box.y + box.h // 2) // 16) * 16
    base = f"u{leaf:04d}-{side[0]}-{cx:04d}-{cy:04d}"
    cand = base
    n = 2
    while cand in seen:
        cand = f"{base}-{n}"
        n += 1
    seen.add(cand)
    return cand


def _split_gap_ranges(lo: int, hi: int, weights: list[int]) -> list[tuple[int, int]]:
    """Proportionally split `[lo, hi)` across gap half-leaves; yields empty ranges only when exhausted."""
    if lo >= hi or not weights:
        return []
    total_w = sum(max(1, w) for w in weights)
    cursor = lo
    out: list[tuple[int, int]] = []
    for idx, w in enumerate(weights):
        if cursor >= hi:
            out.append((hi, hi))
            continue
        span_len = max(1, round((hi - lo) * max(1, w) / total_w))
        end = hi if idx == len(weights) - 1 else min(hi, cursor + span_len)
        out.append((cursor, end))
        cursor = end
    return out


GLOSS_PENALTY = 0.25


def is_double_column_gloss(patch: np.ndarray, w: int, h: int) -> bool:
    """Return True if a candidate crop looks like a 2x2 or flat 1x2 double-line interlinear gloss (`雙行小字`)."""
    if patch.ndim != 2 or patch.shape[0] < 20 or patch.shape[1] < 20 or w <= 0 or h <= 0:
        return False
    bg = float(np.percentile(patch, 85))
    ink = (patch < max(30.0, bg - 35.0)).astype(np.float32)
    xs = np.where(ink.mean(axis=0) > 0.02)[0]
    ys = np.where(ink.mean(axis=1) > 0.02)[0]
    if len(xs) < 10 or len(ys) < 10:
        return False
    ink = ink[ys[0] : ys[-1] + 1, xs[0] : xs[-1] + 1]
    ih, iw = ink.shape
    vband = ink.mean(axis=0)[int(iw * 0.35) : int(iw * 0.65) + 1]
    hband = ink.mean(axis=1)[int(ih * 0.35) : int(ih * 0.65) + 1]
    if len(vband) == 0 or len(hband) == 0:
        return False
    v_min = float(vband.min())
    h_min = float(hband.min())
    vx = int(iw * 0.35) + int(np.argmin(vband))
    hy = int(ih * 0.35) + int(np.argmin(hband))
    if v_min <= 0.02 and h_min <= 0.02:
        q_inks = (
            float(ink[:hy, :vx].mean()),
            float(ink[:hy, vx:].mean()),
            float(ink[hy:, :vx].mean()),
            float(ink[hy:, vx:].mean()),
        )
        if min(q_inks) >= 0.06:
            return True
    return (
        v_min == 0.0
        and (h / w) < 0.75
        and min(float(ink[:, :vx].mean()), float(ink[:, vx:].mean())) >= 0.06
    )


def detect_gloss_candidates(image: Image.Image, candidates: list[tuple[int, int, Box]]) -> list[bool]:
    """Flag candidate boxes that resemble merged double-line interlinear glosses (`雙行小字`)."""
    gray = np.asarray(image.convert("L"), dtype=np.float32)
    ih, iw = gray.shape
    flags: list[bool] = []
    for _, _, b in candidates:
        x1 = max(0, min(iw, b.x))
        y1 = max(0, min(ih, b.y))
        x2 = max(x1, min(iw, b.x + b.w))
        y2 = max(y1, min(ih, b.y + b.h))
        flags.append(is_double_column_gloss(gray[y1:y2, x1:x2], b.w, b.h))
    return flags


def apply_gloss_penalty(alike: np.ndarray, gloss_flags: list[bool], penalty: float = GLOSS_PENALTY) -> np.ndarray:
    """Apply a soft similarity penalty to double-line gloss candidates without dropping any box."""
    if not any(gloss_flags):
        return alike
    out = alike.copy()
    for j, flagged in enumerate(gloss_flags):
        if flagged and j < out.shape[1]:
            out[:, j] = out[:, j] - penalty
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("source")
    parser.add_argument("copy")
    parser.add_argument("output", type=Path)
    parser.add_argument("--table", type=Path, required=True)
    parser.add_argument("--pdf", type=Path)
    parser.add_argument("--fonts", required=True)
    parser.add_argument("--reader", default="guangyun", help="stream reader name (default: guangyun)")
    parser.add_argument("--edition", help="edition page-index column name in CSV tables (overrides source YAML edition)")
    parser.add_argument("--mode", choices=("tape", "sparse"), default="tape", help="alignment mode: tape (default) or sparse (long-gloss dictionaries)")
    parser.add_argument("--leaves", help="comma-separated page/frame numbers")
    parser.add_argument("--layout", action=argparse.BooleanOptionalAction, default=True,
                        help="use glyph-cutter kyokaku border and gutter layout gating (default: on)")
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()

    source = yaml.safe_load((SOURCES / f"{args.source}.yaml").read_text(encoding="utf-8"))
    copy = next((c for c in source["copies"] if c["id"] == args.copy), None)
    if copy is None:
        raise SystemExit(f"{args.source}.yaml lists no copy {args.copy!r}")
    edition_name = args.edition or copy.get("edition")
    stream = read_stream(args.reader, args.table, edition=edition_name)
    page_spans = build_edition_page_spans(stream)
    only = {int(n) for n in args.leaves.split(",")} if args.leaves else None

    run = align.load_run(RUN)
    detector = Detector(run.detector, score=run.score, nms=run.nms, providers=["CUDAExecutionProvider"])
    classifier = Classifier(classifier_path(), providers=["CUDAExecutionProvider"])
    if classifier.features(Image.new("L", (64, 64), 255)) is None:
        raise SystemExit("the classifier export has no features")
    anchors = tape.Anchors(args.fonts.split(","), classifier.features)

    # Precompute font anchor matrix once for the entire stream.
    vecs = [anchors(e.char) if e.encoded and len(e.char) == 1 else None for e in stream]
    dim = next(v.shape[0] for v in vecs if v is not None)
    mat = np.zeros((len(stream), dim), dtype=np.float32)
    valid = np.zeros(len(stream), dtype=bool)
    for i, v in enumerate(vecs):
        if v is not None:
            mat[i] = v
            valid[i] = True

    enlarge = int(copy["enlarge"])
    top_cut = float(copy["top_cut"]) if copy.get("top_cut") else None
    bottom_cut = float(copy["bottom_cut"]) if copy.get("bottom_cut") else None
    left_cut = float(copy["left_cut"]) if copy.get("left_cut") else None
    right_cut = float(copy["right_cut"]) if copy.get("right_cut") else None
    heads = copy["heads"]
    rows_grid = copy["rows"]

    found: list[dict] = []
    last_end: int | None = None
    last_group: str | None = None
    misses = 0
    half_seq = 0
    page_offset_samples: list[int] = []

    pad = int(copy.get("pad", PAD))
    for leaf, url, canvas, image in leaves(copy, args.pdf, only):
        if image is None:
            found.append({"leaf": leaf, "side": "both", "url": url, "skipped": "download failed"})
            continue
        if "#" in url:
            base, frag = url.split("#", 1)
            m_file = re.search(r"(?:^|&)file=([^&]+)", frag)
            group = f"{base}#{m_file.group(1)}" if m_file else base
        else:
            group = ""
        if args.mode == "sparse" and last_group is not None and group != last_group:
            last_end = None
            misses = 0
        last_group = group
        big = image if enlarge == 1 else image.resize((image.width * enlarge, image.height * enlarge), Image.Resampling.LANCZOS)
        boxes = [box for box, _ in detector.boxes_at(big, float(copy["scale"]))]
        gutter_x: float | None = None
        if args.layout:
            try:
                from glyph_atlas import layout_profile
                page_layout, _ = layout_profile.analyze_for_source(image, f"{args.source}-{args.copy}")
            except ImportError:
                page_layout = None
            if page_layout is not None:
                boxes = layout_profile.filter_boxes_by_layout(boxes, page_layout, enlarge=enlarge)
                gutter_x = layout_profile.gutter_split_x(page_layout, big.width, enlarge=enlarge)
        if top_cut is not None:
            lo_y = big.height * top_cut
            boxes = [b for b in boxes if b.y >= lo_y]
        if bottom_cut is not None:
            hi_y = big.height * bottom_cut
            boxes = [b for b in boxes if b.y + b.h <= hi_y]
        if left_cut is not None:
            lo_x = big.width * left_cut
            boxes = [b for b in boxes if b.x >= lo_x]
        if right_cut is not None:
            hi_x = big.width * right_cut
            boxes = [b for b in boxes if b.x + b.w <= hi_x]

        default_split = ((left_cut or 0.0) + (right_cut or 1.0)) * big.width / 2 if (left_cut is not None or right_cut is not None) else None
        for side, part in halves(big, boxes, gutter_x=gutter_x, default_split=default_split):
            half_seq += 1
            expected_ep: int | None = (
                half_seq - round(float(np.median(page_offset_samples)))
                if page_spans and page_offset_samples
                else None
            )
            if args.mode == "sparse":
                page = sparse_half(part, *copy["pitch"], min_height_ratio=float(copy.get("min_height_ratio", tape.LEAST)))
                if page is None or not page.candidates:
                    found.append({"leaf": leaf, "side": side, "url": url, "canvas": canvas, "size": image.size, "group": group, "skipped": "no grid"})
                    misses += 1
                    continue
                page.candidates = tape.recut(big, page)
                gloss_flags = detect_gloss_candidates(big, page.candidates)
                page.candidates = [c for c, is_gloss in zip(page.candidates, gloss_flags) if not is_gloss]
                if not page.candidates:
                    found.append({"leaf": leaf, "side": side, "url": url, "canvas": canvas, "size": image.size, "group": group, "skipped": "no grid"})
                    misses += 1
                    continue
                crops = np.stack([classifier.features(big.crop((b.x, b.y, b.x + b.w, b.y + b.h))) for _, _, b in page.candidates])
                chain: list[tuple[int, int, float]] = []
                narrow = False
                if last_end is not None and misses < 5:
                    chain = match_sparse(crops, mat, valid, max(0, last_end - 5), min(len(stream), last_end + 140), sim_min=0.52)
                    narrow = bool(chain)
                if not chain and last_end is not None:
                    chain = match_sparse(crops, mat, valid, max(0, last_end - 5), min(len(stream), last_end + 600), sim_min=0.60)
                if not chain:
                    c_glob = match_sparse(crops, mat, valid, 0, len(stream), sim_min=0.65)
                    if len(c_glob) >= 2 and sum(s - 0.50 for _, _, s in c_glob) >= 0.55:
                        chain = c_glob
                good = bool(chain) and (len(chain) >= 2 or (narrow and chain[0][2] >= 0.72))
                if good:
                    raw_s, raw_e = chain[0][1], chain[-1][1] + 1
                    mean_sim = float(np.mean([s for _, _, s in chain]))
                    found.append({
                        "leaf": leaf, "side": side, "url": url, "canvas": canvas, "size": image.size, "group": group,
                        "start": raw_s, "end": raw_e, "chain": len(chain),
                        "chain_score": round(sum(s - 0.50 for _, _, s in chain), 2),
                        "cost": round(1.0 - mean_sim, 4), "page": page, "pairs": chain, "good": True,
                    })
                    last_end = raw_e
                    misses = 0
                    print(json.dumps({
                        "leaf": leaf, "side": side, "span": [raw_s, raw_e], "chain": len(chain),
                        "cost": round(1.0 - mean_sim, 2), "good": True,
                    }), flush=True)
                else:
                    found.append({
                        "leaf": leaf, "side": side, "url": url, "canvas": canvas, "size": image.size, "group": group,
                        "page": page, "crops": crops, "skipped": "no anchor chain",
                    })
                    misses += 1
                continue

            page = tape.half(part, *copy["pitch"])
            if page is None or len(page.candidates) < 10:
                found.append({"leaf": leaf, "side": side, "url": url, "canvas": canvas, "size": image.size, "raw_boxes": part, "skipped": "no grid"})
                misses += 1
                continue
            page.candidates = tape.recut(big, page)
            gloss_flags = detect_gloss_candidates(big, page.candidates)
            crops = np.stack([classifier.features(big.crop((b.x, b.y, b.x + b.w, b.y + b.h))) for _, _, b in page.candidates])

            loc = None
            if expected_ep is not None:
                ep_win = edition_page_window(page_spans, expected_ep, pad_pages=1)
                if ep_win is not None:
                    loc = locate(crops, mat, valid, ep_win[0], ep_win[1])
            if loc is None and last_end is not None and misses < 3:
                loc = locate(crops, mat, valid, max(0, last_end - 30), min(len(stream), last_end + 350))
            if loc is None and last_end is not None:
                loc = locate(crops, mat, valid, max(0, last_end - 30), min(len(stream), last_end + 2500))
            if loc is None:
                loc = locate(crops, mat, valid, 0, len(stream))
            if loc is None and expected_ep is not None and expected_ep in page_spans:
                # Transcription-guided fallback: when OCR anchors are sparse on a worn page,
                # solve directly against the exact edition page's headwords and accept only if tape cost passes.
                ep_s, ep_e = page_spans[expected_ep]
                loc = (ep_s, ep_e, 0, 0.0)

            if loc is None:
                found.append({"leaf": leaf, "side": side, "url": url, "canvas": canvas, "size": image.size, "page": page, "crops": crops, "skipped": "no anchor chain"})
                misses += 1
                continue

            raw_s, raw_e, chain_len, chain_score = loc
            s = max(0, raw_s - pad)
            e = min(len(stream), raw_e + pad)
            slots = [
                tape.Slot(char=x.char if x.encoded and len(x.char) == 1 else None, gloss=x.gloss, entry=idx)
                for idx, x in enumerate(stream[s:e], s)
            ]
            alike = apply_gloss_penalty(tape.similarity(slots, crops, anchors), gloss_flags)
            best_cost, h_best, r_best = min(
                (tape.solve(slots, page, alike, h * page.pitch, r * page.pitch)[1] / len(slots), h, r)
                for h in heads
                for r in rows_grid
            )
            good = best_cost <= COST
            recovered_count = 0
            if good:
                init_pairs, _ = tape.solve(slots, page, alike, h_best * page.pitch, r_best * page.pitch)
                recovered = tape.recover_gaps(
                    big, page, slots, init_pairs, anchors, classifier.features,
                    h_best * page.pitch, r_best * page.pitch,
                )
                if recovered:
                    recovered_count = len(recovered)
                    aligned_idx = set(init_pairs.values())
                    kept_idx = [
                        ci for ci, (_, _, cb) in enumerate(page.candidates)
                        if ci in aligned_idx or not any(tape.overlap_ratio(cb, rb) > 0.35 for _, _, rb in recovered)
                    ]
                    new_feats = [classifier.features(big.crop((b.x, b.y, b.x + b.w, b.y + b.h))) for _, _, b in recovered]
                    new_flags = detect_gloss_candidates(big, recovered)
                    merged = [
                        (page.candidates[ci], crops[ci], gloss_flags[ci]) for ci in kept_idx
                    ] + [
                        (cand, feat, flag) for cand, feat, flag in zip(recovered, new_feats, new_flags)
                    ]
                    merged.sort(key=lambda item: item[0][0])
                    page.candidates = [item[0] for item in merged]
                    crops = np.stack([item[1] for item in merged])
                    gloss_flags = [item[2] for item in merged]
                    alike = apply_gloss_penalty(tape.similarity(slots, crops, anchors), gloss_flags)
                    best_cost = tape.solve(slots, page, alike, h_best * page.pitch, r_best * page.pitch)[1] / len(slots)
            found.append({
                "leaf": leaf, "side": side, "url": url, "canvas": canvas, "size": image.size,
                "start": raw_s, "end": raw_e, "slice": (s, e), "chain": chain_len, "chain_score": round(chain_score, 2),
                "cost": float(best_cost), "head": h_best, "row": r_best, "page": page, "crops": crops, "slots": slots, "alike": alike,
                "gloss_flags": gloss_flags, "recovered": recovered_count,
                "good": good,
            })
            if good:
                last_end = raw_e
                misses = 0
                if page_spans and chain_len > 0:
                    matched_eps = [stream[i].edition_page for i in range(raw_s, raw_e) if stream[i].edition_page is not None]
                    if matched_eps:
                        page_offset_samples.append(half_seq - round(float(np.median(matched_eps))))
            else:
                misses += 1
            print(json.dumps({
                "leaf": leaf, "side": side, "span": [raw_s, raw_e], "chain": chain_len,
                "cost": round(best_cost, 2), "recovered": recovered_count, "good": good,
            }), flush=True)

    if args.mode == "sparse":
        # Run monotonic LIS per source file so out-of-order fascicle bindings (e.g. Kangxi PDFs) don't drop volumes.
        groups: dict[str, list[tuple[int, int, bool]]] = {}
        for k, f in enumerate(found):
            if "start" in f:
                groups.setdefault(f.get("group", ""), []).append((k, f["start"], f["good"]))
        in_order: set[int] = set()
        for grp_items in groups.values():
            in_order |= ordered(grp_items)
        # Pass 2: bracketed backfill for missed half-leaves sitting between two in-order neighbors in the same file.
        by_group_idx: dict[str, list[int]] = {}
        for k, f in enumerate(found):
            by_group_idx.setdefault(f.get("group", ""), []).append(k)
        for idxs in by_group_idx.values():
            kept_pos = [p for p, k in enumerate(idxs) if k in in_order]
            for a_p, b_p in pairwise(kept_pos):
                lo = found[idxs[a_p]]["end"]
                hi = found[idxs[b_p]]["start"]
                if not (0 < hi - lo <= 150):
                    continue
                for p in range(a_p + 1, b_p):
                    k = idxs[p]
                    f = found[k]
                    if "crops" not in f:
                        continue
                    chain = match_sparse(f["crops"], mat, valid, lo, hi, sim_min=0.55)
                    if chain and (len(chain) >= 2 or chain[0][2] >= 0.65):
                        mean_sim = float(np.mean([s for _, _, s in chain]))
                        f["start"] = chain[0][1]
                        f["end"] = chain[-1][1] + 1
                        f["chain"] = len(chain)
                        f["chain_score"] = round(sum(s - 0.50 for _, _, s in chain), 2)
                        f["cost"] = round(1.0 - mean_sim, 4)
                        f["pairs"] = chain
                        f["good"] = True
                        f.pop("skipped", None)
                        in_order.add(k)
                        lo = f["end"]
                    f.pop("crops", None)
        for f in found:
            f.pop("crops", None)
    else:
        in_order = ordered([(k, f["start"], f["good"]) for k, f in enumerate(found) if "start" in f])
        # Pass 2: bracketed gap backfill for missed/rejected half-leaves between two in-order neighbors (keep-all-cuts).
        kept_idx = sorted(in_order)
        for a_k, b_k in pairwise(kept_idx):
            lo = found[a_k]["end"]
            hi = found[b_k]["start"]
            if lo >= hi:
                continue
            gap_ks = [k for k in range(a_k + 1, b_k) if "page" in found[k] and "crops" in found[k]]
            if not gap_ks:
                continue
            weights = [max(1, len(found[k]["page"].candidates)) for k in gap_ks]
            for k, (raw_s, raw_e) in zip(gap_ks, _split_gap_ranges(lo, hi, weights)):
                if raw_s >= raw_e:
                    continue
                f = found[k]
                s = max(0, raw_s - pad)
                e = min(len(stream), raw_e + pad)
                if s >= e:
                    continue
                slots = [
                    tape.Slot(char=x.char if x.encoded and len(x.char) == 1 else None, gloss=x.gloss, entry=idx)
                    for idx, x in enumerate(stream[s:e], s)
                ]
                alike = apply_gloss_penalty(tape.similarity(slots, f["crops"], anchors), f.get("gloss_flags") or [])
                best_cost, h_best, r_best = min(
                    (tape.solve(slots, f["page"], alike, h * f["page"].pitch, r * f["page"].pitch)[1] / len(slots), h, r)
                    for h in heads
                    for r in rows_grid
                )
                f["start"] = raw_s
                f["end"] = raw_e
                f["slice"] = (s, e)
                f["chain"] = 0
                f["chain_score"] = 0.0
                f["cost"] = float(best_cost)
                f["head"] = h_best
                f["row"] = r_best
                f["slots"] = slots
                f["alike"] = alike
                f["good"] = True
                f["backfilled"] = True
                f.pop("skipped", None)
                in_order.add(k)
        for f in found:
            f.pop("crops", None)

    corpus = source.get("corpus", "guangyun")
    prefix = source.get("prefix", "gy")
    documents: dict[str, Document] = {}
    pages: dict[int, Page] = {}
    # Deduplicate overlapping margin entries by highest posterior * similarity.
    best_for_entry: dict[str, tuple[float, dict, tape.Slot, int, float, float, dict]] = {}
    report = []

    for k, f in enumerate(found):
        row = {key: f[key] for key in ("leaf", "side", "skipped", "start", "end", "chain", "chain_score", "cost", "recovered") if key in f}
        if k in in_order:
            row["kept"] = 0
            if args.mode == "sparse":
                for j, stream_idx, sim_val in f["pairs"]:
                    entry = stream[stream_idx]
                    slot = tape.Slot(char=entry.char if entry.encoded and len(entry.char) == 1 else None, gloss=entry.gloss, entry=stream_idx)
                    score = float(sim_val)
                    prev_best = best_for_entry.get(entry.entry_id)
                    if prev_best is None or score > prev_best[0]:
                        if prev_best is not None:
                            prev_best[6]["kept"] -= 1
                        best_for_entry[entry.entry_id] = (score, f, slot, j, float(sim_val), float(sim_val), row)
                        row["kept"] += 1
            else:
                slots = f["slots"]
                page = f["page"]
                alike = f["alike"]
                best_map, _ = tape.solve(slots, page, alike, f["head"] * page.pitch, f["row"] * page.pitch)
                post = tape.posterior(slots, page, alike, f["head"] * page.pitch, f["row"] * page.pitch)
                for n, slot in enumerate(slots):
                    j = best_map.get(n)
                    if j is None:
                        continue
                    sim_val = 0.0 if np.isnan(alike[n, j]) else float(alike[n, j])
                    entry = stream[slot.entry]
                    score = float(post[n, j]) * sim_val
                    rank = (0 if f.get("backfilled") else 1, score)
                    prev_best = best_for_entry.get(entry.entry_id)
                    if prev_best is None or rank > prev_best[0]:
                        if prev_best is not None:
                            prev_best[6]["kept"] -= 1
                        best_for_entry[entry.entry_id] = (rank, f, slot, j, float(post[n, j]), sim_val, row)
                        row["kept"] += 1
        else:
            row.setdefault("skipped", "page not borne out" if not f.get("good") else "out of order")
        report.append(row)

    # Dedupe key for sparse mode uses float; normalize best_for_entry values cleanly when iterating.
    lines: list[Line] = []
    units: list[Unit] = []
    used_candidates: dict[tuple[int, str], set[int]] = {}
    seen_unpaired_ids: set[str] = set()
    backfilled_kept = 0
    for _, f, slot, j, chance, sim_val, _ in sorted(best_for_entry.values(), key=lambda x: x[2].entry):
        entry = stream[slot.entry]
        box = native(f["page"].candidates[j][2], enlarge)
        volume = entry.volume
        page_id = f"{corpus}-{copy['id']}:{f['leaf']}"
        documents.setdefault(volume, document_of(source, copy, volume))
        if f["leaf"] not in pages:
            pages[f["leaf"]] = Page(
                id=page_id, document_id=documents[volume].id, seq=f["leaf"] - 1, canvas=f.get("canvas"),
                image=f["url"], width=f["size"][0], height=f["size"][1], image_kind=copy["image_kind"],
                transcription={"source": source["id"], "entry": f"{f['start']}-{f['end']}", "revision": source["revision"]},
            )
        doc_id = pages[f["leaf"]].document_id
        used_candidates.setdefault((f["leaf"], f["side"]), set()).add(j)
        is_backfill = bool(f.get("backfilled"))
        if is_backfill:
            # Backfilled leaves lack anchor-chain evidence: keep canonical identity blank and store the guess in meta.
            uid = _unpaired_id(f["leaf"], f["side"], box, seen_unpaired_ids)
            line_id = f"{prefix}-{copy['id']}:{uid}"
            lines.append(Line(
                id=line_id, page_id=page_id, seq=len(lines), vertical=True, box=box,
                text_raw="", text="", match_method="stream-tape-backfill",
                match_confidence=float(min(chance, 1.0)),
                meta={"source": source["id"], "copy": copy["id"], "leaf": f["leaf"], "side": f["side"],
                      "candidate_id": uid, "suggested_char": entry.char, "suggested_entry_id": entry.entry_id, **entry.meta},
            ))
            units.append(Unit(
                id=f"{line_id}:0", document_id=doc_id, page_id=page_id, line_id=line_id, seq=0,
                box=box, text_source="",
                unicode=None,
                classification=Classification.UNIDENTIFIED,
                script=Script.HAN, method="detect-align", review=ReviewState.MACHINE,
                upstream={"source": source["id"], "copy": copy["id"]},
                meta={"segmentation": SEGMENTATION, "posterior": round(chance, 4), "similarity": round(sim_val, 3),
                      "page_cost": round(float(f["cost"]), 3), "label": "backfilled headword candidate",
                      "backfilled": True, "candidate_id": uid,
                      "suggested_char": entry.char, "suggested_entry_id": entry.entry_id},
            ))
            backfilled_kept += 1
            continue
        line_id = f"{prefix}-{copy['id']}:{entry.entry_id}"
        lines.append(Line(
            id=line_id, page_id=page_id, seq=len(lines), vertical=True, box=box,
            text_raw=entry.char, text=entry.char, match_method="stream-tape",
            match_confidence=float(min(chance, 1.0)),
            meta={"source": source["id"], "copy": copy["id"], "leaf": f["leaf"], "side": f["side"], **entry.meta},
        ))
        units.append(Unit(
            id=f"{line_id}:0", document_id=doc_id, page_id=page_id, line_id=line_id, seq=0,
            box=box, role=entry.role, text_source=entry.char,
            unicode=f"U+{ord(entry.char):04X}" if entry.encoded else None,
            classification=Classification.IDENTIFIED if entry.encoded else Classification.UNIDENTIFIED,
            script=Script.HAN, method="detect-align", review=ReviewState.MACHINE,
            upstream={"source": source["id"], "entry_id": entry.entry_id, "copy": copy["id"]},
            meta={"segmentation": SEGMENTATION, "posterior": round(chance, 4), "similarity": round(sim_val, 3),
                  "page_cost": round(float(f["cost"]), 3), "label": "table headword",
                  **({"standard_form": entry.meta["standard_form"]} if "standard_form" in entry.meta else {})},
        ))

    # Keep-all-cuts: emit every remaining unpaired headword candidate box across all body half-leaves
    # (including missed, out-of-order, and no-grid half-leaves between the first and last matched half-leaf).
    kept_sorted = sorted(in_order)
    first_body = kept_sorted[0] if kept_sorted else 0
    last_body = kept_sorted[-1] if kept_sorted else len(found) - 1
    unpaired_kept = 0
    for k in range(first_body, last_body + 1):
        f = found[k]
        if "size" not in f:
            continue
        page_obj = f.get("page")
        raw_boxes = f.get("raw_boxes")
        if page_obj is not None:
            cand_iter = [(j, cand_box) for j, (_, _, cand_box) in enumerate(page_obj.candidates)]
        elif raw_boxes:
            cand_iter = list(enumerate(raw_boxes))
        else:
            continue
        # Resolve volume from this half-leaf or the nearest kept neighbour.
        if "start" in f:
            volume = stream[min(f["start"], len(stream) - 1)].volume
        elif kept_sorted:
            nearest = min(kept_sorted, key=lambda idx: abs(idx - k))
            volume = stream[min(found[nearest]["start"], len(stream) - 1)].volume
        else:
            volume = stream[0].volume
        page_id = f"{corpus}-{copy['id']}:{f['leaf']}"
        documents.setdefault(volume, document_of(source, copy, volume))
        if f["leaf"] not in pages:
            entry_span = f"{f['start']}-{f['end']}" if "start" in f else "unaligned"
            pages[f["leaf"]] = Page(
                id=page_id, document_id=documents[volume].id, seq=f["leaf"] - 1, canvas=f.get("canvas"),
                image=f["url"], width=f["size"][0], height=f["size"][1], image_kind=copy["image_kind"],
                transcription={"source": source["id"], "entry": entry_span, "revision": source["revision"]},
            )
        doc_id = pages[f["leaf"]].document_id
        used = used_candidates.get((f["leaf"], f["side"]), set())
        skip_reason = f.get("skipped")
        for j, cand_box in cand_iter:
            if j in used:
                continue
            box = native(cand_box, enlarge)
            uid = _unpaired_id(f["leaf"], f["side"], box, seen_unpaired_ids)
            line_id = f"{prefix}-{copy['id']}:{uid}"
            lines.append(Line(
                id=line_id, page_id=page_id, seq=len(lines), vertical=True, box=box,
                text_raw="", text="", match_method="stream-tape-unpaired",
                match_confidence=0.0,
                meta={"source": source["id"], "copy": copy["id"], "leaf": f["leaf"], "side": f["side"],
                      "volume": volume, "candidate_id": uid,
                      **({"skipped": skip_reason} if skip_reason else {})},
            ))
            units.append(Unit(
                id=f"{line_id}:0", document_id=doc_id, page_id=page_id, line_id=line_id, seq=0,
                box=box, text_source="",
                unicode=None,
                classification=Classification.UNIDENTIFIED,
                script=Script.HAN, method="detect-align", review=ReviewState.MACHINE,
                upstream={"source": source["id"], "copy": copy["id"]},
                meta={"segmentation": SEGMENTATION, "posterior": 0.0, "similarity": 0.0,
                      "page_cost": round(float(f.get("cost", 0.0)), 3), "label": "unaligned headword candidate",
                      "candidate_id": uid,
                      **({"backfilled": True} if f.get("backfilled") else {}),
                      **({"skipped": skip_reason} if skip_reason else {})},
            ))
            unpaired_kept += 1

    # Order lines and units in reading order within each page (right-to-left column, top-to-bottom).
    page_seq = {p.id: p.seq for p in pages.values()}
    order_key = lambda ln: (page_seq.get(ln.page_id, 0), -((ln.box.x + ln.box.w // 2) // 48) if ln.box else 0, ln.box.y if ln.box else 0)
    lines.sort(key=order_key)
    for seq_idx, ln in enumerate(lines):
        ln.seq = seq_idx
    line_order = {ln.id: seq_idx for seq_idx, ln in enumerate(lines)}
    units.sort(key=lambda u: line_order.get(u.line_id, 0))

    args.output.mkdir(parents=True, exist_ok=True)
    command = " ".join(["scripts/cut_stream_headwords.py", *sys.argv[1:]])
    order = sorted(documents, key=lambda v: (len(v), v))
    from glyph_atlas import cutter_meta

    stream_features = ["gloss-penalty", "recover-gaps"]
    if args.layout:
        stream_features.extend(["paper-sheet", "gutter"])
    stamped_docs = cutter_meta.stamp_documents(
        [documents[v] for v in order],
        cutter_meta.build_cutter_meta(
            "cut_stream_headwords",
            segmentation=SEGMENTATION,
            layout=args.layout,
            features=stream_features,
            extra={"mode": args.mode, "reader": args.reader},
        ),
    )
    tables.write(args.output / "documents.parquet", stamped_docs, Document)
    tables.write(args.output / "pages.parquet", [pages[leaf] for leaf in sorted(pages)], Page)
    tables.write(args.output / "lines.parquet", lines, Line)
    tables.write(args.output / "units.parquet", units, Unit, command=command)
    totals = {
        "half_leaves": len(found),
        "used": len(in_order),
        "kept": len(units),
        "aligned": len(units) - unpaired_kept - backfilled_kept,
        "backfilled": backfilled_kept,
        "unpaired": unpaired_kept,
        "stream_headwords": len(stream),
        "skipped": dict(Counter(r["skipped"] for r in report if "skipped" in r)),
    }
    if args.report:
        fonts_sha = {Path(p).name: hashlib.sha256(Path(p).read_bytes()).hexdigest() for p in args.fonts.split(",")}
        args.report.write_text(json.dumps({"totals": totals, "fonts": fonts_sha, "pages": report}, ensure_ascii=False, indent=1))
    print(json.dumps(totals, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
