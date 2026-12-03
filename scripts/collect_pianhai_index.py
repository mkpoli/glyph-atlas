#!/usr/bin/env python3
"""Export the public Tencent Docs 《篇海字头索引》 spreadsheet to CSV files.

    uv run scripts/collect_pianhai_index.py --output cache/pianhai-index

Fetches the public `opendoc` protobuf blocks for the sheet tabs (`headwords`, `zabu`, `radicals`, `editions`)
and writes UTF-8 CSVs. The table is used locally to place and label crops and is not republished.
"""
from __future__ import annotations

import argparse
import base64
import csv
import json
import struct
import urllib.request
import zlib
from pathlib import Path

DOC_ID = "DQm5tZUJtdEJST2ta"
TABS = (
    ("BB08J2", "headwords.csv"),
    ("5by7q8", "zabu.csv"),
    ("l8asob", "radicals.csv"),
    ("zon1db", "editions.csv"),
)
BLOCK_ROWS = 256
MAX_COL = 31


def _read_varint(buf: bytes, i: int) -> tuple[int, int]:
    val = 0
    shift = 0
    while i < len(buf):
        b = buf[i]
        i += 1
        val |= (b & 0x7F) << shift
        if not (b & 0x80):
            return val, i
        shift += 7
    return val, i


def _parse_pb(buf: bytes) -> list[tuple[int, int, int | bytes]]:
    out: list[tuple[int, int, int | bytes]] = []
    i = 0
    n = len(buf)
    while i < n:
        key, i = _read_varint(buf, i)
        fn, wt = key >> 3, key & 7
        if wt == 0:
            v, i = _read_varint(buf, i)
            out.append((fn, wt, v))
        elif wt == 1:
            out.append((fn, wt, buf[i : i + 8]))
            i += 8
        elif wt == 2:
            ln, i = _read_varint(buf, i)
            out.append((fn, wt, buf[i : i + ln]))
            i += ln
        elif wt == 5:
            out.append((fn, wt, buf[i : i + 4]))
            i += 4
        else:
            break
    return out


def _decode_rich_text(buf: bytes) -> str:
    runs: list[str] = []
    for rfn, rwt, rv in _parse_pb(buf):
        if rfn == 3 and rwt == 2 and isinstance(rv, bytes):
            for tfn, twt, tv in _parse_pb(rv):
                if tfn == 3 and twt == 2 and isinstance(tv, bytes):
                    for ufn, uwt, uv in _parse_pb(tv):
                        if ufn == 1 and uwt == 2 and isinstance(uv, bytes):
                            runs.append(uv.decode("utf-8", errors="replace"))
    return "".join(runs)


def _decode_cell(cvals: list[tuple[int, int, int | bytes]], strings: list[str], rich: list[str]) -> str:
    ctype = 0
    vbuf = b""
    for fn, wt, v in cvals:
        if fn == 1 and wt == 0 and isinstance(v, int):
            ctype = v
        elif fn == 2 and wt == 2 and isinstance(v, bytes):
            vbuf = v
    if not ctype:
        return ""
    vf = _parse_pb(vbuf)
    if ctype == 4:  # plain shared string
        idx = 0
        for fn, wt, v in vf:
            if fn == 1 and wt == 0 and isinstance(v, int):
                idx = v
        return strings[idx] if idx < len(strings) else ""
    if ctype == 6:  # rich-text shared string
        idx = 0
        for fn, wt, v in vf:
            if fn == 1 and wt == 0 and isinstance(v, int):
                idx = v
        return rich[idx] if idx < len(rich) else ""
    if ctype == 2:  # integer / number
        for fn, wt, v in vf:
            if fn == 1 and wt == 0 and isinstance(v, int):
                return str(v)
            if fn == 2 and wt == 1 and isinstance(v, bytes):
                d = struct.unpack("<d", v)[0]
                return str(int(d)) if d == int(d) else str(d)
        return "0"
    if ctype == 3:  # float
        for fn, wt, v in vf:
            if wt == 1 and isinstance(v, bytes):
                d = struct.unpack("<d", v)[0]
                return str(int(d)) if d == int(d) else str(d)
            if fn == 1 and wt == 0 and isinstance(v, int):
                return str(v)
        return ""
    if ctype == 5:  # formula cached value
        for fn, wt, v in vf:
            if fn == 2 and wt == 2 and isinstance(v, bytes):
                return v.decode("utf-8", errors="replace")
            if fn == 1 and wt == 0 and isinstance(v, int):
                return strings[v] if v < len(strings) else str(v)
        return ""
    return ""


def fetch_tab(tab: str, doc_id: str = DOC_ID) -> list[list[str]]:
    all_cells: dict[tuple[int, int], str] = {}
    max_row: int | None = None
    r0 = 0
    while True:
        r1 = r0 + BLOCK_ROWS - 1
        url = (
            f"https://docs.qq.com/dop-api/opendoc?tab={tab}&u=&noEscape=1&enableSmartsheetSplit=1"
            f"&startrow={r0}&endrow={r1}&needSheetState=1&sliceStates=1"
            f"&block_end_col={MAX_COL}&block_end_row={r1}&block_start_col=0&block_start_row={r0}"
            f"&id={doc_id}&normal=1&outformat=1&wb=1&nowb=0&xsrf="
        )
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "Mozilla/5.0", "Referer": f"https://docs.qq.com/sheet/{doc_id}?tab={tab}"},
        )
        payload = json.loads(urllib.request.urlopen(req, timeout=20).read().decode("utf-8"))
        text_obj = payload["clientVars"]["collab_client_vars"]["initialAttributedText"]["text"][0]
        if max_row is None:
            max_row = int(text_obj.get("max_row", 0))
        blocks = text_obj.get("block_datas", [])
        if not blocks:
            break
        for block in blocks:
            rs = zlib.decompress(base64.b64decode(block["related_sheet"]))
            wrapper = next(v for fn, wt, v in _parse_pb(rs) if fn == 1 and wt == 2 and isinstance(v, bytes))
            strings: list[str] = []
            rich: list[str] = []
            for fn, wt, v in _parse_pb(wrapper):
                if fn != 5 or wt != 2 or not isinstance(v, bytes):
                    continue
                sub = _parse_pb(v)
                kind = [sv for sfn, swt, sv in sub if sfn == 1 and swt == 0]
                if not kind or kind[0] != 18:
                    continue
                f19 = next(sv for sfn, swt, sv in sub if sfn == 19 and swt == 2 and isinstance(sv, bytes))
                for cfn, cwt, cv in _parse_pb(f19):
                    if cfn == 5 and cwt == 2 and isinstance(cv, bytes):
                        for sfn, swt, sv in _parse_pb(cv):
                            if swt != 2 or not isinstance(sv, bytes):
                                continue
                            if sfn == 1:
                                txts = [
                                    tv.decode("utf-8", errors="replace")
                                    for tfn, twt, tv in _parse_pb(sv)
                                    if tfn == 1 and twt == 2 and isinstance(tv, bytes)
                                ]
                                strings.append("".join(txts))
                            elif sfn == 2:
                                rich.append(_decode_rich_text(sv))
                    elif cfn == 6 and cwt == 2 and isinstance(cv, bytes):
                        row = 0
                        col = 0
                        cvals: list[tuple[int, int, int | bytes]] = []
                        for xfn, xwt, xv in _parse_pb(cv):
                            if xfn == 1 and xwt == 0 and isinstance(xv, int):
                                row = xv
                            elif xfn == 2 and xwt == 0 and isinstance(xv, int):
                                col = xv
                            elif xfn == 3 and xwt == 2 and isinstance(xv, bytes):
                                cvals = _parse_pb(xv)
                        val = _decode_cell(cvals, strings, rich)
                        if val != "":
                            all_cells[(row, col)] = val
        r0 += BLOCK_ROWS
        if r0 > max_row:
            break
    if not all_cells:
        return []
    mr = max(r for r, _ in all_cells)
    mc = max(c for _, c in all_cells)
    rows: list[list[str]] = []
    for r in range(mr + 1):
        row = [all_cells.get((r, c), "") for c in range(mc + 1)]
        if any(row):
            rows.append(row)
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--output", type=Path, default=Path("cache/pianhai-index"))
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    for tab, filename in TABS:
        rows = fetch_tab(tab)
        dest = args.output / filename
        with dest.open("w", encoding="utf-8", newline="") as handle:
            csv.writer(handle).writerows(rows)
        print(f"{dest}: {len(rows)} rows", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
