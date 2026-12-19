#!/usr/bin/env python3
"""Export per-edition ordered headword lists and SHA-256 manifest from atlas.sqlite.

Each classical dictionary edition is written to `<out>/<edition>.tsv` in reading
order (`volume`, `page_seq`, `slot`) with columns:
  char      UTF-8 grapheme text (encoded scalar or IDS sequence; empty if unlabelled)
  locator   `<volume>:<page_seq>:<slot>` within the edition
  tier      `reviewed` (state=checked), `flagged` (state=flagged), or `machine`
  crop_id   Crockford base-32 public crop ID (links to `/crop/<crop_id>`)

No crop images are exported; per-edition holder terms stay with the hosted media.
`<out>/manifest.json` records each TSV's SHA-256 digest, counts, and edition metadata.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parent.parent
DEFAULT_DB = REPO / "work/atlas-v3/out/atlas.sqlite"
DEFAULT_SOURCES = REPO / "data/sources"
DEFAULT_OUT = REPO / "out/edition-headwords"

CROCKFORD = "0123456789abcdefghjkmnpqrstvwxyz"

# Classical dictionary edition prefixes -> (work_id, work_title, family)
DICTIONARY_EDITIONS: dict[str, tuple[str, str, str]] = {
    # 廣韻 (7)
    "guangyun-chongxiu": ("guangyun", "廣韻", "rhyme"),
    "guangyun-siku": ("guangyun", "廣韻", "rhyme"),
    "guangyun-naj": ("guangyun", "廣韻", "rhyme"),
    "guangyun-jusong": ("guangyun", "廣韻", "rhyme"),
    "guangyun-photographs": ("guangyun", "廣韻", "rhyme"),
    "guangyun-song": ("guangyun", "廣韻", "rhyme"),
    "guangyun-ioc": ("guangyun", "廣韻", "rhyme"),
    # 切韻
    "qieyun-wangsan-gugong": ("qieyun", "刊謬補缺切韻", "rhyme"),
    # 集韻 (4)
    "jiyun-song": ("jiyun", "集韻", "rhyme"),
    "jiyun-wul": ("jiyun", "集韻", "rhyme"),
    "jiyun-tianyige": ("jiyun", "集韻", "rhyme"),
    "jiyun-qing": ("jiyun", "集韻", "rhyme"),
    # 改併五音集韻 (3)
    "wuyin-jiyun-jin": ("wuyin-jiyun", "改併五音集韻", "rhyme"),
    "wuyin-jiyun-yuan": ("wuyin-jiyun", "改併五音集韻", "rhyme"),
    "wuyin-jiyun-ming": ("wuyin-jiyun", "改併五音集韻", "rhyme"),
    # 古今韻會舉要 (2)
    "yunhui-zhsy": ("yunhui", "古今韻會舉要", "rhyme"),
    "yunhui-ncl": ("yunhui", "古今韻會舉要", "rhyme"),
    # 洪武正韻 / 中原音韻
    "hongwu-zhengyun-commons": ("hongwu-zhengyun", "洪武正韻", "rhyme"),
    "zhongyuan-yinyun-njlib": ("zhongyuan-yinyun", "中原音韻", "rhyme"),
    # 大廣益會玉篇 + 新修絫音引證群籍玉篇 (6)
    "yupian-songben": ("yupian", "大廣益會玉篇", "radical"),
    "yupian-zecuntang": ("yupian", "大廣益會玉篇", "radical"),
    "yupian-shoryobu": ("yupian", "大廣益會玉篇", "radical"),
    "yupian-ming": ("yupian", "大廣益會玉篇", "radical"),
    "yupian-yuan": ("yupian", "大廣益會玉篇", "radical"),
    "yupian-jin": ("yupian", "大廣益會玉篇", "radical"),
    # 類篇 (5)
    "leipian-naj": ("leipian", "類篇", "radical"),
    "leipian-shanghai": ("leipian", "類篇", "radical"),
    "leipian-zhsy": ("leipian", "類篇", "radical"),
    "leipian-guangxu": ("leipian", "類篇", "radical"),
    "leipian-qing": ("leipian", "類篇", "radical"),
    # 龍龕手鏡 (5)
    "longkan-koten": ("longkan", "龍龕手鏡", "radical"),
    "longkan-shanghai": ("longkan", "龍龕手鏡", "radical"),
    "longkan-nlk": ("longkan", "龍龕手鏡", "radical"),
    "longkan-song": ("longkan", "龍龕手鏡", "radical"),
    "longkan-goryeo": ("longkan", "龍龕手鏡", "radical"),
    # 字彙 (3) + 字彙補 (1)
    "zihui-hyl": ("zihui", "字彙", "radical"),
    "zihui-edo": ("zihui", "字彙", "radical"),
    "zihui-naj": ("zihui", "字彙", "radical"),
    "zihuibu-hyl": ("zihuibu", "字彙補", "radical"),
    # 正字通 (3)
    "zhengzitong-hyl": ("zhengzitong", "正字通", "radical"),
    "zhengzitong-naj": ("zhengzitong", "正字通", "radical"),
    "zhengzitong-nlc": ("zhengzitong", "正字通", "radical"),
    # 康熙字典 (3)
    "kangxi-zidian-nlk": ("kangxi", "康熙字典", "radical"),
    "kangxi-zidian-wul": ("kangxi", "康熙字典", "radical"),
    "kangxi-zidian-nlk2": ("kangxi", "康熙字典", "radical"),
    # 日本古辭書 (HDIC)
    "hdic-krm": ("ruiju-myogisho", "類聚名義抄", "jp-dict"),
    "hdic-ktb": ("tenrei-bansho-myogi", "篆隷萬象名義", "jp-dict"),
    "hdic-tsj": ("shinsen-jikyo", "新撰字鏡", "jp-dict"),
    # 字樣・小學書
    "ganlu-zishu-ndl": ("ganlu-zishu", "干祿字書", "orthography"),
    "wujing-wenzi-wul": ("wujing-wenzi", "五經文字", "orthography"),
    "peixi-nlc": ("peixi", "佩觿", "orthography"),
    "jiujing-ziyang-wul": ("jiujing-ziyang", "九經字樣", "orthography"),
    "guwen-sishengyun-wul": ("guwen-sishengyun", "古文四聲韻", "orthography"),
    "hanjian-naj": ("hanjian", "汗簡", "orthography"),
    # 越南字書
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
    "kangxi-zidian-wul": "清坊刻本題道光七年重刊（早大）",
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


def public_id(crop_id: int) -> str:
    """Encode an integer crop ID in lowercase Crockford base-32 (matching atlas3.ts)."""
    if crop_id < 0:
        raise ValueError(f"negative crop_id: {crop_id}")
    out: list[str] = []
    n = crop_id
    while True:
        out.append(CROCKFORD[n % 32])
        n //= 32
        if n == 0:
            break
    return "".join(reversed(out))


def parse_vol_key(book_key: str) -> tuple[int, str]:
    tail = book_key.split(":", 1)[1] if ":" in book_key else ""
    m = re.search(r"\d+", tail)
    return (int(m.group(0)) if m else 999999, tail)


def parse_page_seq(page_key: str) -> int:
    tail = page_key.rsplit(":", 1)[-1]
    return int(tail) if tail.isdigit() else 0


def is_encoded_scalar(text: str) -> bool:
    """True when `text` is a single assigned Unicode character (not IDS/PUA/empty)."""
    if len(text) != 1:
        return False
    cp = ord(text)
    if 0xE000 <= cp <= 0xF8FF or 0xF0000 <= cp <= 0x10FFFF:
        return False
    if 0x2FF0 <= cp <= 0x2FFF:
        return False
    return True


def state_to_tier(state: int, checked_code: int = 1, flagged_code: int = 2) -> str:
    if state == checked_code:
        return "reviewed"
    if state == flagged_code:
        return "flagged"
    return "machine"


def load_source_metadata(sources_dir: Path) -> dict[str, dict]:
    meta: dict[str, dict] = {}
    if not sources_dir.exists():
        return meta
    for p in sorted(sources_dir.glob("*.yaml")):
        with open(p, encoding="utf-8") as f:
            d = yaml.safe_load(f) or {}
        copies = d.get("copies")
        if isinstance(copies, list):
            stem = d.get("corpus") or d.get("id") or p.stem
            prefixes = {stem, p.stem}
            if p.stem == "guangyun-zecuntang":
                prefixes.add("guangyun")
            if p.stem in ("daguangyi-yupian", "xinxiu-yupian"):
                prefixes.add("yupian")
            if p.stem == "longkan-shoujing":
                prefixes.add("longkan")
            for c in copies:
                if not isinstance(c, dict) or not c.get("id"):
                    continue
                info = {
                    "printing": c.get("printing") or "",
                    "holder": c.get("holder") or c.get("of") or "",
                    "licence": c.get("licence") or d.get("licence") or "",
                }
                for pref in prefixes:
                    meta[f"{pref}-{c['id']}"] = info
                if p.stem == "dainam-quac-am-tu-vi":
                    meta["dainam-quac-am-tu-vi"] = info
        else:
            sid = d.get("id") or p.stem
            meta[sid] = {
                "printing": d.get("printing") or d.get("name") or "",
                "holder": d.get("holder") or d.get("publisher") or "",
                "licence": d.get("licence") or "",
            }
    return meta


def export_editions(
    db_path: Path,
    out_dir: Path,
    sources_dir: Path = DEFAULT_SOURCES,
    min_crops: int = 1,
) -> dict:
    """Export per-edition ordered headword TSVs and return the manifest dict."""
    out_dir.mkdir(parents=True, exist_ok=True)
    source_meta = load_source_metadata(sources_dir)

    db = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        # Read state codes if codes table is present
        checked_code, flagged_code = 1, 2
        try:
            code_map = dict(
                db.execute("SELECT key, code FROM codes WHERE field='state'").fetchall()
            )
            checked_code = code_map.get("checked", 1)
            flagged_code = code_map.get("flagged", 2)
        except sqlite3.OperationalError:
            pass

        book_rows = db.execute("SELECT id, key, title FROM books").fetchall()
        edition_books: dict[str, list[tuple[int, str, str]]] = defaultdict(list)
        for bid, bkey, btitle in book_rows:
            prefix = bkey.split(":", 1)[0]
            if prefix in DICTIONARY_EDITIONS:
                edition_books[prefix].append((bid, bkey, btitle or ""))

        manifest_editions = []
        for prefix in sorted(edition_books.keys()):
            books = sorted(edition_books[prefix], key=lambda r: parse_vol_key(r[1]))
            bid_to_vol = {bid: parse_vol_key(bkey)[1] for bid, bkey, _ in books}
            bids = [b[0] for b in books]
            b_ph = ",".join("?" * len(bids))

            page_rows = db.execute(
                f"SELECT id, book, key FROM pages WHERE book IN ({b_ph})", bids
            ).fetchall()
            pid_meta = {
                pid: (
                    parse_vol_key(f"{prefix}:{bid_to_vol[bid]}")[0],
                    parse_page_seq(pkey),
                    pid,
                    bid_to_vol[bid],
                )
                for pid, bid, pkey in page_rows
            }

            crop_rows = db.execute(
                f"""
                SELECT c.id, c.book, c.state, g.text
                FROM crops c
                LEFT JOIN graphemes g ON g.id = c.char
                WHERE c.book IN ({b_ph}) AND c.kind < 2
                """,
                bids,
            ).fetchall()

            if len(crop_rows) < min_crops:
                continue

            # Order by (volume_num, page_seq, page_id, slot)
            ordered = []
            for cid, bid, state, text in crop_rows:
                pid = cid >> 24
                slot = cid & 0xFFFFFF
                vnum, pseq, _, vstr = pid_meta.get(
                    pid, (parse_vol_key(f"{prefix}:{bid_to_vol[bid]}")[0], 0, pid, bid_to_vol[bid])
                )
                ordered.append(((vnum, pseq, pid, slot), cid, vstr, pseq, slot, state, text or ""))
            ordered.sort(key=lambda x: x[0])

            encoded_set: set[str] = set()
            unencoded_set: set[str] = set()
            reviewed_n = 0
            flagged_n = 0
            unlabelled_n = 0

            lines = ["char\tlocator\ttier\tcrop_id\n"]
            for _, cid, vstr, pseq, slot, state, text in ordered:
                tier = state_to_tier(state, checked_code, flagged_code)
                if tier == "reviewed":
                    reviewed_n += 1
                elif tier == "flagged":
                    flagged_n += 1
                if not text:
                    unlabelled_n += 1
                elif is_encoded_scalar(text):
                    encoded_set.add(text)
                else:
                    unencoded_set.add(text)
                locator = f"{vstr}:{pseq}:{slot}"
                lines.append(f"{text}\t{locator}\t{tier}\t{public_id(cid)}\n")

            tsv_bytes = "".join(lines).encode("utf-8")
            tsv_name = f"{prefix}.tsv"
            (out_dir / tsv_name).write_bytes(tsv_bytes)
            sha256 = hashlib.sha256(tsv_bytes).hexdigest()

            work_id, work_title, family = DICTIONARY_EDITIONS[prefix]
            m = source_meta.get(prefix, {})
            manifest_editions.append({
                "id": prefix,
                "work_id": work_id,
                "work_title": work_title,
                "family": family,
                "label": EDITION_LABELS.get(prefix, m.get("printing") or prefix),
                "holder": m.get("holder", ""),
                "licence": m.get("licence", ""),
                "file": tsv_name,
                "sha256": sha256,
                "bytes": len(tsv_bytes),
                "volumes": len(books),
                "pages": len(page_rows),
                "total_crops": len(ordered),
                "unique_encoded": len(encoded_set),
                "unique_unencoded": len(unencoded_set),
                "unlabelled_crops": unlabelled_n,
                "reviewed_crops": reviewed_n,
                "flagged_crops": flagged_n,
            })

        manifest = {
            "schema": "glyph-atlas-edition-headwords/1",
            "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "editions_count": len(manifest_editions),
            "editions": manifest_editions,
        }
        (out_dir / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        return manifest
    finally:
        db.close()


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--db", type=Path, default=DEFAULT_DB, help="Path to atlas.sqlite")
    ap.add_argument("--sources", type=Path, default=DEFAULT_SOURCES, help="Path to data/sources/")
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT, help="Output directory")
    ap.add_argument("--min-crops", type=int, default=100, help="Minimum crops per edition")
    args = ap.parse_args()

    manifest = export_editions(args.db, args.out, args.sources, min_crops=args.min_crops)
    total_crops = sum(e["total_crops"] for e in manifest["editions"])
    print(
        f"Exported {manifest['editions_count']} editions ({total_crops:,} crops) to {args.out}"
    )


if __name__ == "__main__":
    main()
