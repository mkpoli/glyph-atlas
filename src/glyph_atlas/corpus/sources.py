"""Which local corpora can be searched, and what each one carries.

A corpus is a directory laid out the way :mod:`glyph_atlas.tables` writes one
(``documents.parquet``, ``pages.parquet``, ``lines/`` or ``lines.parquet``,
``page_texts.parquet``, ``units.parquet``). Nothing here assumes a corpus is
character-segmented: the broad transcription corpora have no units at all, and that
is exactly why they are worth indexing.

Rights travel with a corpus, not with a hit, so a search result can always say who
holds the image and under what licence it may be shown.
"""

from __future__ import annotations

import json
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

#: Default location of the shared read-only corpora, relative to the repo root.
DEFAULT_ROOT = "shared-work"

MANIFEST_NAME = "MANIFEST.json"
DOCUMENTS = "documents.parquet"
PAGES = "pages.parquet"
PAGE_TEXTS = "page_texts.parquet"
LINES = "lines.parquet"
LINES_DIR = "lines"
UNITS = "units.parquet"

#: Text columns per table, most authoritative first. The order matters: a line's
#: ``text_raw`` is what the transcriber wrote, ``text`` is its normalised form.
TEXT_COLUMNS = {
    "lines": ("text_raw", "text"),
    "page_texts": ("text_raw",),
    "pages": ("transcription",),
    "units": ("text_source", "unicode"),
}


@dataclass
class Corpus:
    """One searchable dataset directory on disk."""

    name: str
    directory: Path
    #: Character-level rows, if the corpus has them.
    has_units: bool = False
    has_lines: bool = False
    has_page_texts: bool = False
    #: Rows per table, read from MANIFEST.json when present.
    counts: dict[str, int] = field(default_factory=dict)
    schema_version: int | None = None
    manifest_command: str | None = None
    #: Why this corpus is not searchable, when it is not.
    problem: str | None = None
    #: Free-form provenance notes for the API surface.
    note: str | None = None

    def table(self, name: str) -> Path | None:
        """The path of a table, accepting both a single file and a shard directory."""
        if name in ("lines", "units"):
            single = self.directory / f"{name}.parquet"
            if single.exists():
                return single
            shard_dir = self.directory / name
            if shard_dir.is_dir() and any(shard_dir.glob("*.parquet")):
                return shard_dir
            return None
        path = self.directory / f"{name}.parquet"
        return path if path.exists() else None

    def parquet_files(self, name: str) -> list[Path]:
        path = self.table(name)
        if path is None:
            return []
        if path.is_dir():
            return sorted(path.glob("*.parquet"))
        return [path]

    @property
    def searchable(self) -> bool:
        return self.problem is None and (self.has_lines or self.has_page_texts or self.has_units)

    @property
    def id_family(self) -> str:
        return ID_FAMILIES.get(self.name, self.name)

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.name,
            "id_family": self.id_family,
            "directory": self.directory.name,
            "searchable": self.searchable,
            "has_units": self.has_units,
            "has_lines": self.has_lines,
            "has_page_texts": self.has_page_texts,
            "counts": self.counts,
            "schema_version": self.schema_version,
            "problem": self.problem,
            "note": self.note,
        }


#: Directories that look like a corpus but are *derived* from other corpora: a
#: gallery, a crop set, a merge. Counting them would double-count the same manuscript
#: glyphs and inflate every total, so they are never discovered as sources.
DERIVED_CORPORA = frozenset(
    {
        "ainu-gallery",  # crop gallery derived from the Ainu record imports
        "classifier",  # model artefacts
        "detector",
        "synthetic",  # rendered, not manuscript
    }
)

#: A manifest key that marks a directory as derived, so a future derived set is
#: excluded by declaring itself rather than by being added to the list above.
DERIVED_MARKER = "derived_from"

#: Unit id prefixes, from the importers. This is the real bound on a lookup: a
#: well-formed id names its corpus, so exactly one unit table is opened instead of all.
UNIT_ID_PREFIXES = {
    "codh-omt:": "kokatsuji",
    "codh:": "codh-full",
    "hi:": "hilab",
    "hl:": "honkoku-lines",
    "hk:": "ainu-records",
    "ws:": "wikisource",
    "hng:": "hng",
    "hng-kiridashi:": "hng-kiridashi",
    "daijiten:": "daijiten",
    "rare-compendium:": "rare-compendium",
    "irg-ws2024:": "irg-ws2024",
    "irg-ws-archive:": "irg-ws-archive",
    "nijl-kokusho:": "nijl-kokusho",
    "gl:": "glossary-headwords",
    "krm:": "hdic-krm",
    "eo:": "nogeoldae-eonhae",
    "ks:": "wikisource-ko-glyphs",
    "ktb:": "hdic-ktb",
    "tsj:": "hdic-tsj",
    "gy-photographs:": "guangyun-photographs",
    "gy-ioc:": "guangyun-ioc",
    "gy-song:": "guangyun-song",
    "gy-jusong:": "guangyun-jusong",
    "gy-naj:": "guangyun-naj",
    "gy-chongxiu:": "guangyun-chongxiu",
    "gy-siku:": "guangyun-siku",
    "gy-shaoxing:": "guangyun-shaoxing",
    "lk-song:": "longkan-song",
    "lk-goryeo:": "longkan-goryeo",
    "lk-koten:": "longkan-koten",
    "lk-nlk:": "longkan-nlk",
    "lk-cnts:": "longkan-cnts",
    "lk-shanghai:": "longkan-shanghai",
    "lk-npm:": "longkan-npm",
    "yp-yuan:": "yupian-yuan",
    "yp-ming:": "yupian-ming",
    "yp-shoryobu:": "yupian-shoryobu",
    "yp-zecuntang:": "yupian-zecuntang",
    "yp-songben:": "yupian-songben",
    "yp-ncl-silijian:": "yupian-ncl-silijian",
    "yp-ncl-jindetang:": "yupian-ncl-jindetang",
    "yp-ncl-yuansha:": "yupian-ncl-yuansha",
    "yp-quanbu:": "yupian-quanbu",
    "jy-song:": "jiyun-song",
    "lp-zhsy:": "leipian-zhsy",
    "wyjy-yuan:": "wuyin-jiyun-yuan",
    "wyjy-ming:": "wuyin-jiyun-ming",
    "yh-zhsy:": "yunhui-zhsy",
    "yh-ncl:": "yunhui-ncl",
    "yh-ncl-yuan:": "yunhui-ncl-yuan",
    "jy-qing:": "jiyun-qing",
    "jy-tianyige:": "jiyun-tianyige",
    "jy-wul:": "jiyun-wul",
    "wyjy-jin:": "wuyin-jiyun-jin",
    "wyjy-ncl-ming:": "wuyin-jiyun-ncl-ming",
    "wyjy-kaiyuan:": "wuyin-jiyun-kaiyuan",
    "wyjy-npm-chenghua:": "wuyin-jiyun-npm-chenghua",
    "lp-qing:": "leipian-qing",
    "lp-guangxu:": "leipian-guangxu",
    "lp-naj:": "leipian-naj",
    "lp-shanghai:": "leipian-shanghai",
    "lp-npm:": "leipian-npm",
    "hwzy-commons:": "hongwu-zhengyun-commons",
    "wjwz-wul:": "wujing-wenzi-wul",
    "jjzy-wul:": "jiujing-ziyang-wul",
    "glzs-ndl:": "ganlu-zishu-ndl",
    "px-nlc:": "peixi-nlc",
    "hj-naj:": "hanjian-naj",
    "gwssy-wul:": "guwen-sishengyun-wul",
    "lsg-nlc:": "liushugu-nlc",
    "kxzd-wul:": "kangxi-zidian-wul",
    "kxzd-nlk:": "kangxi-zidian-nlk",
    "kxzd-nlk2:": "kangxi-zidian-nlk2",
    "zyyy-njlib:": "zhongyuan-yinyun-njlib",
    "zzt-naj:": "zhengzitong-naj",
    "zzt-nlc:": "zhengzitong-nlc",
    "zzt-hyl:": "zhengzitong-hyl",
    "zh-naj:": "zihui-naj",
    "zh-hyl:": "zihui-hyl",
    "zh-edo:": "zihui-edo",
    "zh-ncl-1615:": "zihui-ncl-1615",
    "zh-zjlib:": "zihui-zjlib",
    "zhb-hyl:": "zihuibu-hyl",
    "qyws-gugong:": "qieyun-wangsan-gugong",
    "dnqatv:": "dainam-quac-am-tu-vi",
    "yp-jin:": "yupian-jin",
    "yp-jin-nlc:": "yupian-jin-nlc",
    "ph-zhiyuan:": "pianhai-zhiyuan",
    "ph-taihe:": "pianhai-taihe",
    "ph-chenghua:": "pianhai-chenghua",
    "ph-npm-jin:": "pianhai-npm-jin",
    "ph-npm-chenghua:": "pianhai-npm-chenghua",
    "ph-zinbun-zhengde:": "pianhai-zinbun-zhengde",
    "ph-npm-neifu:": "pianhai-npm-neifu",
    "yayu-naj:": "yayu-zilanguan",
    "daio-ku:": "daio-kokushi-goroku",
    "hs-gzl:": "hanshu-guzilei",
    "nom-ocr:": "nom-ocr-data",
    "og:": "open-guji",
    "ad-cc:": "ancientdoc-chuci",
    "ad-yj:": "ancientdoc-yijia",
    "ad-rj:": "ancientdoc-rujia",
    "ad-swp:": "ancientdoc-shiwenping",
    "ad-ys:": "ancientdoc-yishu",
    "ad-zj:": "ancientdoc-zongji",
    "ad-bj:": "ancientdoc-bieji",
    "ad-bjj:": "ancientdoc-bingjia",
    "ad-zjj:": "ancientdoc-zajia",
    "ad-zhj:": "ancientdoc-zhuanji",
    "ad-lsh:": "ancientdoc-leishu",
    "ad-pl:": "ancientdoc-pulu",
    "ad-xsh:": "ancientdoc-xiaoshuo",
    "ad-tw:": "ancientdoc-tianwen",
    "gc:": "gunjin-chokuyu",
}

#: Which page/line numbering convention a corpus publishes under. Two records are only
#: ever merged inside one family. ``ainu-records`` numbers pages from 0 where the
#: Honkoku platform numbers from 1 — a real off-by-one, confirmed by comparing page
#: text — but that is a finding about one pair of corpora, not a general rule, so it
#: is recorded here as a family boundary rather than applied as an arithmetic fix.
ID_FAMILIES = {
    "honkoku-lines": "honkoku-platform",
    "honkoku-data": "honkoku-platform",
    "honkoku-user": "honkoku-platform",
    "ndl-minhon": "ndl-minhon",
    "ainu-records": "ainu-records-0based",
    "codh": "codh-omt",
    "codh-full": "codh-omt",
    "kokatsuji": "codh-omt",
    "hilab": "hilab",
    "hng": "hng",
    "hng-kiridashi": "hng-kiridashi",
    "daijiten": "daijiten",
    "rare-compendium": "rare-compendium",
    "irg-ws2024": "irg-ws2024",
    "irg-ws-archive": "irg-ws-archive",
    "nijl-kokusho": "nijl-kokusho",
    "glossary-headwords": "glossary-headwords",
    "hdic-krm": "hdic-krm",
    "hdic-ktb": "hdic-ktb",
    "hdic-tsj": "hdic-tsj",
    "guangyun-photographs": "guangyun-photographs",
    "guangyun-ioc": "guangyun-ioc",
    "guangyun-song": "guangyun-song",
    "guangyun-jusong": "guangyun-jusong",
    "guangyun-naj": "guangyun-naj",
    "guangyun-chongxiu": "guangyun-chongxiu",
    "guangyun-siku": "guangyun-siku",
    "guangyun-shaoxing": "guangyun-shaoxing",
    "longkan-song": "longkan-song",
    "longkan-goryeo": "longkan-goryeo",
    "longkan-koten": "longkan-koten",
    "longkan-nlk": "longkan-nlk",
    "longkan-cnts": "longkan-cnts",
    "longkan-shanghai": "longkan-shanghai",
    "longkan-npm": "longkan-npm",
    "yupian-yuan": "yupian-yuan",
    "yupian-ming": "yupian-ming",
    "yupian-shoryobu": "yupian-shoryobu",
    "yupian-zecuntang": "yupian-zecuntang",
    "yupian-songben": "yupian-songben",
    "yupian-ncl-silijian": "yupian-ncl-silijian",
    "yupian-ncl-jindetang": "yupian-ncl-jindetang",
    "yupian-ncl-yuansha": "yupian-ncl-yuansha",
    "yupian-quanbu": "yupian-quanbu",
    "jiyun-song": "jiyun-song",
    "leipian-zhsy": "leipian-zhsy",
    "wuyin-jiyun-yuan": "wuyin-jiyun-yuan",
    "wuyin-jiyun-ming": "wuyin-jiyun-ming",
    "yunhui-zhsy": "yunhui-zhsy",
    "yunhui-ncl": "yunhui-ncl",
    "yunhui-ncl-yuan": "yunhui-ncl-yuan",
    "jiyun-qing": "jiyun-qing",
    "jiyun-tianyige": "jiyun-tianyige",
    "jiyun-wul": "jiyun-wul",
    "wuyin-jiyun-jin": "wuyin-jiyun-jin",
    "wuyin-jiyun-ncl-ming": "wuyin-jiyun-ncl-ming",
    "wuyin-jiyun-kaiyuan": "wuyin-jiyun-kaiyuan",
    "wuyin-jiyun-npm-chenghua": "wuyin-jiyun-npm-chenghua",
    "leipian-qing": "leipian-qing",
    "leipian-guangxu": "leipian-guangxu",
    "leipian-naj": "leipian-naj",
    "leipian-shanghai": "leipian-shanghai",
    "leipian-npm": "leipian-npm",
    "hongwu-zhengyun-commons": "hongwu-zhengyun-commons",
    "wujing-wenzi-wul": "wujing-wenzi-wul",
    "jiujing-ziyang-wul": "jiujing-ziyang-wul",
    "ganlu-zishu-ndl": "ganlu-zishu-ndl",
    "peixi-nlc": "peixi-nlc",
    "hanjian-naj": "hanjian-naj",
    "guwen-sishengyun-wul": "guwen-sishengyun-wul",
    "liushugu-nlc": "liushugu-nlc",
    "kangxi-zidian-wul": "kangxi-zidian-wul",
    "kangxi-zidian-nlk": "kangxi-zidian-nlk",
    "kangxi-zidian-nlk2": "kangxi-zidian-nlk2",
    "zhongyuan-yinyun-njlib": "zhongyuan-yinyun-njlib",
    "zhengzitong-naj": "zhengzitong-naj",
    "zhengzitong-nlc": "zhengzitong-nlc",
    "zhengzitong-hyl": "zhengzitong-hyl",
    "zihui-naj": "zihui-naj",
    "zihui-hyl": "zihui-hyl",
    "zihui-edo": "zihui-edo",
    "zihui-ncl-1615": "zihui-ncl-1615",
    "zihui-zjlib": "zihui-zjlib",
    "zihuibu-hyl": "zihuibu-hyl",
    "qieyun-wangsan-gugong": "qieyun-wangsan-gugong",
    "dainam-quac-am-tu-vi": "dainam-quac-am-tu-vi",
    "yupian-jin": "yupian-jin",
    "yupian-jin-nlc": "yupian-jin-nlc",
    "pianhai-zhiyuan": "pianhai-zhiyuan",
    "pianhai-taihe": "pianhai-taihe",
    "pianhai-chenghua": "pianhai-chenghua",
    "pianhai-npm-jin": "pianhai-npm-jin",
    "pianhai-npm-chenghua": "pianhai-npm-chenghua",
    "pianhai-zinbun-zhengde": "pianhai-zinbun-zhengde",
    "pianhai-npm-neifu": "pianhai-npm-neifu",
    "yayu-zilanguan": "yayu-zilanguan",
    "daio-kokushi-goroku": "daio-kokushi-goroku",
    "hanshu-guzilei": "hanshu-guzilei",
    "nom-ocr-data": "nom-ocr-data",
    "open-guji": "open-guji",
    "ancientdoc-chuci": "ancientdoc-chuci",
    "ancientdoc-yijia": "ancientdoc-yijia",
    "ancientdoc-rujia": "ancientdoc-rujia",
    "ancientdoc-shiwenping": "ancientdoc-shiwenping",
    "ancientdoc-yishu": "ancientdoc-yishu",
    "ancientdoc-zongji": "ancientdoc-zongji",
    "ancientdoc-bieji": "ancientdoc-bieji",
    "ancientdoc-bingjia": "ancientdoc-bingjia",
    "ancientdoc-zajia": "ancientdoc-zajia",
    "ancientdoc-zhuanji": "ancientdoc-zhuanji",
    "ancientdoc-leishu": "ancientdoc-leishu",
    "ancientdoc-pulu": "ancientdoc-pulu",
    "ancientdoc-xiaoshuo": "ancientdoc-xiaoshuo",
    "ancientdoc-tianwen": "ancientdoc-tianwen",
    "gunjin-chokuyu": "gunjin-chokuyu",
    "codh-tensho": "codh-tensho",
    "nogeoldae-eonhae": "nogeoldae-eonhae",
    "wikisource-ko-glyphs": "wikisource-ko-glyphs",
}

#: Known corpora, with the rights and shape a caller needs before showing a result.
#: ``note`` is what the gallery shows next to a source filter.
KNOWN: tuple[dict[str, Any], ...] = (
    {
        "name": "viet-dien",
        "note": "Việt Điển Hán-Nôm page text with source scan links. Most OCR is uncorrected; "
                "page metadata records correction status. Text reuse is limited to attributed research.",
    },
    {
        "name": "honkoku-lines",
        "note": "1.17M transcribed lines with per-line image rectangles; the only "
        "broad corpus that carries line geometry, so it is the preferred "
        "source for located occurrences.",
    },
    {
        "name": "honkoku-data",
        "note": "246k page transcriptions from the same platform, no geometry. "
        "Broader than honkoku-lines and reaches documents the line corpus "
        "does not cover; matches are page-level metadata only.",
    },
    {
        "name": "ainu-records",
        "note": "Ainu record pass over a slice of the same platform; lines and "
        "column detections but no per-line rectangles in the lines table.",
    },
    {
        "name": "codh-full",
        "note": "CODH char dataset: 1.08M located character units.",
    },
    {
        "name": "hilab",
        "note": "HI Lab char dataset: 325k located character units.",
    },
    {
        "name": "kokatsuji",
        "note": "Kokatsuji dataset: 36.8k located character units with page images.",
    },
    {
        "name": "hng",
        "note": "HNG char dataset: 49.8k located character crops, no page images.",
    },
    {
        "name": "hng-kiridashi",
        "note": "HNG 切り出しデータ: 10.3k character boxes on Gallica pages of Pelliot chinois 2334 and 2195.",
    },
    {
        "name": "daijiten",
        "note": "上田万年等編『大字典』（啓成社、1917年）headword glyphs: 14.9k character crops from HNG daijiten-data.",
    },
    {
        "name": "rare-compendium",
        "note": "珍字集覽（Rare Character Compendium）sighting crops: single-character cuts from rare.glyphatlas.org.",
    },
    {
        "name": "irg-ws2024",
        "note": "IRG Working Set 2024 evidence crops: single-character cuts from hc.jsecs.org/irg/ws2024/.",
    },
    {
        "name": "irg-ws-archive",
        "note": "IRG Working Sets 2017 & 2021 archive evidence crops: single-character cuts from hc.jsecs.org/irg/.",
    },
    {
        "name": "nijl-kokusho",
        "note": "NIJL「日本古典籍体現系オープンデータセット」: NDL古典籍OCR v3 line boxes and Kokusho IIIF page URIs.",
    },
    {
        "name": "glossary-headwords",
        "note": "倭語類解 vol. 1 headwords: 1.4k Han character boxes on National Library of Korea pages, "
                "labelled from the ko.wikisource transcription (scripts/cut_glossary_headwords.py).",
    },
    {
        "name": "hdic-krm",
        "note": "観智院本類聚名義抄 headwords on the NDL facsimile (貴重図書複製会, 1937), "
                "labelled from HDIC's KRM database (scripts/cut_hdic_headwords.py).",
    },
    {
        "name": "hdic-ktb",
        "note": "高山寺本篆隷萬象名義 headwords on the NDL 崇文叢書 edition, labelled from HDIC's KTB database, "
                "with the seal-script forms HDIC boxed (scripts/cut_hdic_headwords.py).",
    },
    {
        "name": "hdic-tsj",
        "note": "天治本新撰字鏡 headwords on the NDL 六合館 edition (1916), labelled from HDIC's TSJ database "
                "(scripts/cut_hdic_headwords.py).",
    },
    {
        "name": "guangyun-photographs",
        "note": "澤存堂本廣韻 headwords on nk2028's photographs of the printing, labelled from nk2028's 廣韻 tables "
                "(scripts/cut_guangyun_headwords.py). The photographs name 韻典網 as their source and no holder; the pages are flat reproductions "
                "of a pre-1900 print, recorded as public domain.",
    },
    {
        "name": "guangyun-ioc",
        "note": "澤存堂本廣韻 headwords on 東京大學東洋文化研究所's scanned copy (倉石文庫), labelled from nk2028's 廣韻 "
                "tables (scripts/cut_guangyun_headwords.py).",
    },
    {
        "name": "guangyun-song",
        "note": "大宋重修廣韻（宋刊本）headwords on the National Diet Library's Song print (WA35-3), labelled from nk2028's "
                "廣韻 tables (scripts/cut_guangyun_headwords.py). A label is the 澤存堂本 table's headword; the Song print may show a variant of it.",
    },
    {
        "name": "guangyun-jusong",
        "note": "鉅宋廣韻（宋乾道五年 1169 建寧府黃三八郎刻本，上海圖書館藏・中華再造善本影印）headwords aligned against nk2028's "
                "廣韻 tables (scripts/cut_stream_headwords.py). A label is the 澤存堂本 table's headword; the Song print may show a variant of it.",
    },
    {
        "name": "guangyun-naj",
        "note": "鉅宋廣韻（宋乾道五年 1169 建寧府黃三八郎刻本，國立公文書館內閣文庫藏完本 重003-0003）headwords aligned against nk2028's "
                "廣韻 tables (scripts/cut_stream_headwords.py). A label is the 澤存堂本 table's headword; the Song print may show a variant of it.",
    },
    {
        "name": "guangyun-chongxiu",
        "note": "大宋重修廣韻（四庫全書本，五卷，Wikimedia Commons 重修廣韻卷一–卷五）headwords aligned against nk2028's "
                "廣韻 tables (scripts/cut_stream_headwords.py).",
    },
    {
        "name": "guangyun-siku",
        "note": "原本廣韻（四庫全書本，五卷，Wikimedia Commons 原本廣韻卷一–卷五）headwords aligned against nk2028's "
                "廣韻 tables (scripts/cut_stream_headwords.py, keep-all-cuts).",
    },
    {
        "name": "guangyun-shaoxing",
        "note": "大宋重修廣韻（宋紹興年間 1131–1162 刻本，存卷一、二、四，中國國家圖書館藏 11277）headwords aligned against nk2028's "
                "廣韻 tables (scripts/cut_stream_headwords.py, keep-all-cuts).",
    },
    {
        "name": "longkan-cnts",
        "note": "(新修)龍龕手鑑（四部叢刊續編影印宋本，商務印書館 1934，三冊，韓國國立中央圖書館藏 CNTS-00047969657）headwords cut by their place on "
                "the page and aligned against qingque-data's 龍龕手鏡 table. A label scoped to the grapheme names a printed form of that "
                "character, or a match that is not certain.",
    },
    {
        "name": "longkan-nlk",
        "note": "(新修)龍龕手鑑（三冊，韓國國立中央圖書館藏 CNTS-00047969657）headwords aligned against qingque-data's 龍龕手鏡 table "
                "(scripts/cut_table_headwords.py).",
    },
    {
        "name": "longkan-shanghai",
        "note": "龍龕手鑑（四卷彩繪舊抄本，上海圖書館藏 Shanghai_龍龕手鑑四卷）headwords aligned against qingque-data's 龍龕手鏡 table "
                "(scripts/cut_table_headwords.py).",
    },
    {
        "name": "longkan-npm",
        "note": "龍龕手鑑（宋高宗時 1127–1162 浙江刻本，六冊，國立故宮博物院藏 故善001281–001286）headwords aligned against qingque-data's "
                "龍龕手鏡 table (scripts/cut_stream_headwords.py --reader longkan, keep-all-cuts).",
    },
    {
        "name": "leipian-naj",
        "note": "類篇（清康熙四十五年 1706 揚州詩局刻本，二十四冊，国立公文書館内閣文庫藏 NAJDA-278-0093）headwords aligned against "
                "Kanseki Repository KR1j0029 (scripts/cut_stream_headwords.py).",
    },
    {
        "name": "leipian-shanghai",
        "note": "類篇（十五卷，上海圖書館藏 GJ2300758）headwords aligned against Kanseki Repository KR1j0029 "
                "(scripts/cut_stream_headwords.py, keep-all-cuts).",
    },
    {
        "name": "leipian-npm",
        "note": "類篇（景抄宋刊大字本，七冊，國立故宮博物院藏 故善014139–014145）headwords aligned against Kanseki Repository KR1j0029 "
                "(scripts/cut_stream_headwords.py, keep-all-cuts).",
    },
    {
        "name": "yupian-yuan",
        "note": "大廣益會玉篇（元延祐二年 1315 圓沙書院刻本，中國國家圖書館藏・中華再造善本影印）headwords matched against HDIC's "
                "Songben Yupian radicals (scripts/cut_radical_headwords.py).",
    },
    {
        "name": "yupian-ming",
        "note": "大廣益會玉篇（明宣德六年 1431 清江書堂刊本，國立國會圖書館藏 寄別5-8-1-4）headwords matched against HDIC's "
                "Songben Yupian radicals (scripts/cut_radical_headwords.py).",
    },
    {
        "name": "yupian-shoryobu",
        "note": "大廣益會玉篇（宋刊本・元版補刻，宮內廳書陵部藏 515-106，慶應義塾大學斯道文庫 bibid 043739）headwords aligned against HDIC's "
                "Songben Yupian table (scripts/cut_stream_headwords.py --reader syp, keep-all-cuts).",
    },
    {
        "name": "yupian-zecuntang",
        "note": "大廣益會玉篇（清康熙四十三年 1704 序張氏澤存堂刊本，東京大學東洋文化研究所藏 倉石文庫 10505）headwords aligned against HDIC's "
                "Songben Yupian table (scripts/cut_stream_headwords.py --reader syp, keep-all-cuts).",
    },
    {
        "name": "yupian-songben",
        "note": "大廣益會玉篇（欽定四庫全書薈要本，摛藻堂寫本影印，三十卷七冊，Wikimedia Commons 玉篇卷一~卷三–玉篇卷二十六~卷三十）headwords aligned against HDIC's "
                "Songben Yupian table (scripts/cut_stream_headwords.py --reader syp, keep-all-cuts).",
    },
    {
        "name": "yupian-ncl-silijian",
        "note": "大廣益會玉篇（明司禮監刊本，三十卷十冊，國家圖書館（臺北）藏 110.2 00971）headwords aligned against HDIC's "
                "Songben Yupian table (scripts/cut_stream_headwords.py --reader syp, keep-all-cuts).",
    },
    {
        "name": "yupian-ncl-jindetang",
        "note": "大廣益會玉篇（明正德十四年 1519 詹氏進德堂刊後代修補本，三十卷四冊，國家圖書館（臺北）藏 110.2 00970）headwords aligned against HDIC's "
                "Songben Yupian table (scripts/cut_stream_headwords.py --reader syp, keep-all-cuts).",
    },
    {
        "name": "yupian-ncl-yuansha",
        "note": "大廣益會玉篇（明宣德十年 1435 圓沙書院覆元泰定二年刊本，三十卷八冊，國家圖書館（臺北）藏 110.2 00969）headwords aligned against HDIC's "
                "Songben Yupian table (scripts/cut_stream_headwords.py --reader syp, keep-all-cuts).",
    },
    {
        "name": "yupian-quanbu",
        "note": "新刊全補切義大字玉篇廣韻（明刊本，三十卷首一卷四冊，書號 よ1128）headwords aligned against the Yuansha-order Yupian TSV "
                "(scripts/cut_stream_headwords.py --reader yuansha-yupian, keep-all-cuts).",
    },
    {
        "name": "jiyun-song",
        "note": "集韻（宋刻本，中國國家圖書館藏・中華再造善本影印 ZHSY000075）headwords aligned against Kanseki Repository "
                "KR1j0057 (scripts/cut_stream_headwords.py).",
    },
    {
        "name": "leipian-zhsy",
        "note": "類篇（清初毛氏汲古閣影宋抄本，上海圖書館藏・中華再造善本影印 ZHSY100362）headwords aligned against "
                "Kanseki Repository KR1j0029 (scripts/cut_stream_headwords.py).",
    },
    {
        "name": "wuyin-jiyun-yuan",
        "note": "改併五音集韻（元前至元二十六年 1289 琴臺張仁刊本，國家圖書館（臺灣）藏 NCL-01097）headwords aligned against "
                "Kanseki Repository KR1j0064 (scripts/cut_stream_headwords.py).",
    },
    {
        "name": "wuyin-jiyun-ming",
        "note": "改併五音集韻（明成化六年至七年 1470–1471 金臺大隆福寺刊本，國家圖書館（臺灣）藏 NCL-01099）headwords aligned against "
                "Kanseki Repository KR1j0064 (scripts/cut_stream_headwords.py).",
    },
    {
        "name": "yunhui-zhsy",
        "note": "古今韻會舉要（元刻本，中國國家圖書館藏・中華再造善本影印 ZHSY000537）headwords aligned against "
                "Kanseki Repository KR1j0065 (scripts/cut_stream_headwords.py).",
    },
    {
        "name": "yunhui-ncl",
        "note": "古今韻會舉要（明覆元刊本，二十二冊，國家圖書館（臺北）藏 NCL-01113）headwords aligned against "
                "Kanseki Repository KR1j0065 (scripts/cut_stream_headwords.py).",
    },
    {
        "name": "yunhui-ncl-yuan",
        "note": "古今韻會舉要（元刊本，國家圖書館（臺北）藏 NCL-01109）headwords aligned against "
                "Kanseki Repository KR1j0065 (scripts/cut_stream_headwords.py, keep-all-cuts).",
    },
    {
        "name": "jiyun-qing",
        "note": "集韻（清康熙四十五年 1706 揚州使院刊本，國家圖書館（臺灣）藏 NCL-01074）headwords aligned against "
                "Kanseki Repository KR1j0057 (scripts/cut_stream_headwords.py).",
    },
    {
        "name": "jiyun-tianyige",
        "note": "集韻（清影宋抄本，天一閣博物院藏 Tianyige-330000-1705-0000003）headwords aligned against "
                "Kanseki Repository KR1j0057 (scripts/cut_stream_headwords.py).",
    },
    {
        "name": "jiyun-wul",
        "note": "集韻（清康熙四十五年 1706 揚州使院刊本，早稲田大学図書館藏 WUL-ho04_00021）headwords aligned against "
                "Kanseki Repository KR1j0057 (scripts/cut_stream_headwords.py).",
    },
    {
        "name": "hongwu-zhengyun-commons",
        "note": "洪武正韻（十六卷刻本，Wikimedia Commons）headwords aligned against Kanseki Repository KR1j0068 "
                "(scripts/cut_stream_headwords.py).",
    },
    {
        "name": "wujing-wenzi-wul",
        "note": "五經文字（三卷刻本，早稲田大学図書館藏 WUL-ro12_00250）headwords aligned against Kanseki Repository KR1j0024 "
                "(scripts/cut_stream_headwords.py).",
    },
    {
        "name": "jiujing-ziyang-wul",
        "note": "新加九經字樣（一卷刻本，早稲田大学図書館藏 WUL-i04_01919_0805）headwords aligned against Kanseki Repository KR1j0025 "
                "(scripts/cut_stream_headwords.py).",
    },
    {
        "name": "ganlu-zishu-ndl",
        "note": "干祿字書（一卷刻本，国立国会図書館藏 NDL2539641）headwords aligned against Kanseki Repository KR1j0023 "
                "(scripts/cut_stream_headwords.py).",
    },
    {
        "name": "peixi-nlc",
        "note": "佩觿（三卷刻本，中國國家圖書館藏 NLC892-411999016491-35201）headwords aligned against Kanseki Repository KR1j0027 "
                "(scripts/cut_stream_headwords.py).",
    },
    {
        "name": "hanjian-naj",
        "note": "汗簡（七卷刻本，国立公文書館（内閣文庫）藏 NAJDA-278-0085）headwords aligned against Kanseki Repository KR1j0026 "
                "(scripts/cut_stream_headwords.py).",
    },
    {
        "name": "guwen-sishengyun-wul",
        "note": "新集古文四聲韻（五卷刻本，早稲田大学図書館藏 WUL-ho04_00037）headwords aligned against Kanseki Repository KR1j0028 "
                "(scripts/cut_stream_headwords.py).",
    },
    {
        "name": "liushugu-nlc",
        "note": "六書故（三十三卷刻本，中國國家圖書館藏 NLC892-412004000220）headwords aligned against Kanseki Repository KR1j0034 "
                "(scripts/cut_stream_headwords.py).",
    },
    {
        "name": "kangxi-zidian-wul",
        "note": "康熙字典（清坊刻本，題道光七年 1827 重刊，三十二冊，早稲田大学図書館藏 WUL-ho04_02491）headwords aligned against Unicode Unihan kKangXi "
                "(scripts/cut_stream_headwords.py --reader unihan-kangxi --mode sparse).",
    },
    {
        "name": "kangxi-zidian-nlk",
        "note": "康熙字典（清刻本，四十冊，韓國國立中央圖書館藏 CNTS-00047968173）headwords aligned against Unicode Unihan kKangXi "
                "(scripts/cut_stream_headwords.py --reader unihan-kangxi --mode sparse).",
    },
    {
        "name": "kangxi-zidian-nlk2",
        "note": "康熙字典（文久三年（1863）和刻上欄附篆本，三十九冊，韓國國立中央圖書館藏CNTS-00047969701）headwords aligned against Unicode Unihan kKangXi "
                "(scripts/cut_stream_headwords.py --reader unihan-kangxi --mode sparse).",
    },
    {
        "name": "zhongyuan-yinyun-njlib",
        "note": "中原音韻二卷（明刻本，明王文璧增註，南京圖書館藏 NJlib-0117745）headwords aligned against Wikisource 中原音韻/正文 "
                "(scripts/cut_stream_headwords.py --reader wikisource-zyyy --mode sparse).",
    },
    {
        "name": "zhengzitong-naj",
        "note": "正字通（清白鹿書院刊本，国立公文書館内閣文庫藏 NAJDA-278-0124）headwords aligned against Unicode Unihan kKangXi radical-stroke order "
                "(scripts/cut_stream_headwords.py --reader unihan-kangxi --mode sparse).",
    },
    {
        "name": "zhengzitong-nlc",
        "note": "正字通（清畏堂清康熙間刻本，中國國家圖書館藏 NLC892-312002104797）headwords aligned against Unicode Unihan kKangXi radical-stroke order "
                "(scripts/cut_stream_headwords.py --reader unihan-kangxi --mode sparse).",
    },
    {
        "name": "zhengzitong-hyl",
        "note": "正字通（清畏堂康熙二十四年序刊本，十三冊，哈佛燕京圖書館藏 Harvard HOLLIS 990043223450203941）headwords aligned against Unicode Unihan kKangXi radical-stroke order "
                "(scripts/cut_stream_headwords.py --reader unihan-kangxi --mode sparse).",
    },
    {
        "name": "zihui-naj",
        "note": "字彙（明刊清印本，十四冊，国立公文書館内閣文庫藏 NAJDA-278-0100）headwords aligned against Unicode Unihan kKangXi radical-stroke order "
                "(scripts/cut_stream_headwords.py --reader unihan-kangxi --mode sparse).",
    },
    {
        "name": "zihui-hyl",
        "note": "字彙（明萬曆四十三年 1615 刊本，十四冊，Harvard-Yenching Library 藏）headwords aligned against Unicode Unihan kKangXi radical-stroke order "
                "(scripts/cut_stream_headwords.py --reader unihan-kangxi --mode sparse).",
    },
    {
        "name": "zihui-edo",
        "note": "字彙（江戸和刻本，十四冊，国立公文書館内閣文庫藏 NAJDA-278-0094）headwords aligned against Unicode Unihan kKangXi radical-stroke order "
                "(scripts/cut_stream_headwords.py --reader unihan-kangxi --mode sparse).",
    },
    {
        "name": "zihui-ncl-1615",
        "note": "字彙（明萬曆四十三年1615江東梅氏原刊本，十四冊，國家圖書館（臺北）藏 110.2 01037）headwords aligned against Unicode Unihan kKangXi radical-stroke order "
                "(scripts/cut_stream_headwords.py --reader unihan-kangxi --mode sparse, keep-all-cuts).",
    },
    {
        "name": "zihui-zjlib",
        "note": "字彙（十二冊，浙江圖書館藏 ZJLib-6264eb840aa54158f3941145）headwords aligned against Unicode Unihan kKangXi radical-stroke order "
                "(scripts/cut_stream_headwords.py --reader unihan-kangxi --mode sparse, keep-all-cuts).",
    },
    {
        "name": "zihuibu-hyl",
        "note": "字彙補（清康熙五年1666吳任臣刊本，十二冊，北京大學圖書館藏）headwords aligned against Unicode Unihan kKangXi radical-stroke order "
                "(scripts/cut_stream_headwords.py --reader unihan-kangxi --mode sparse).",
    },
    {
        "name": "qieyun-wangsan-gugong",
        "note": "刊謬補缺切韻（唐寫本・宋濂跋本・王三，故宮博物院藏）headwords aligned against nk2028/tshet-uinh-data 王三.csv "
                "(scripts/cut_stream_headwords.py --reader wangsan).",
    },
    {
        "name": "dainam-quac-am-tu-vi",
        "note": "大南國音字彙（Đại Nam Quấc âm tự vị，1895–1896 西貢鉛印本，Huình-Tịnh Paulus Của）Chữ Nôm / Hán-Nôm headwords "
                "aligned page-by-page against Vietnamese Wikisource (scripts/cut_dainam_headwords.py).",
    },
    {
        "name": "yayu-zilanguan",
        "note": "雅余八卷（明萬曆二十五年 1597 滋蘭館刊本，國立公文書館內閣文庫藏 子135-0005）character crops from Kandian Guji OCR "
                "aligned onto NAJ IIIF scans (glyph_atlas.importers.kandian).",
    },
    {
        "name": "daio-kokushi-goroku",
        "note": "（圓通）大應國師語錄（應安五年 1372 西京龍翔禪寺刊五山版，京都大學附屬圖書館谷村文庫藏 RB00010892）character crops "
                "from Hellohistory/Shadowscript (CC-BY-4.0, Kandian Guji API) aligned onto Kyoto University IIIF scans "
                "(glyph_atlas.importers.shadowscript).",
    },
    {
        "name": "hanshu-guzilei",
        "note": "漢書古字類一卷（清光緒二十一年 1895 寶樹堂遺書刊本，中國社會科學院圖書館藏，Wikimedia Commons NCPSSD-70042200）character crops "
                "from Hellohistory/Shadowscript (CC-BY-4.0, Kandian Guji API) matched 1:1 to 300 DPI Commons PDF pages "
                "(glyph_atlas.importers.shadowscript).",
    },
    {
        "name": "nom-ocr-data",
        "note": "越南漢喃古籍OCR語料庫（Aerbote88/nom-ocr-data，CC-BY-4.0，VNPF／越南國家圖書館／哥倫比亞大學圖書館 Digitizing Vietnam）"
                "13 works of human-corrected Hán-Nôm character crops seeded by Kandianguji and Nôm Na Việt OCR "
                "(glyph_atlas.importers.nom_ocr_data).",
    },
    {
        "name": "open-guji",
        "note": "開源古籍逐字書影（open-guji/book-text，CC-BY-SA-4.0）：四庫全書總目、全唐文、文淵閣本四史等十部書的逐字框與定字，"
                "由 open-guji-cv 從書影切出，校對中的冊為機器定字 (glyph_atlas.importers.open_guji).",
    },
    {
        "name": "ancientdoc-chuci",
        "note": "AncientDoc古籍語料・楚辭類（ByteDance/AncientDoc，CC0-1.0，哈佛燕京圖書館藏刻本：《楚辭集註》《楚辭朱註》《楚辭新註》）"
                "character crops detected on GPU and aligned to label.csv OCR text (glyph_atlas.importers.ancientdoc).",
    },
    {
        "name": "ancientdoc-yijia",
        "note": "AncientDoc古籍語料・醫家類（ByteDance/AncientDoc，CC0-1.0，哈佛燕京圖書館藏刻本10種：《思濟堂方書》《温疫方論》《丹方彙編》《醫門法律》等）"
                "character crops detected on GPU and aligned to label.csv OCR text (glyph_atlas.importers.ancientdoc).",
    },
    {
        "name": "ancientdoc-rujia",
        "note": "AncientDoc古籍語料・儒家類（ByteDance/AncientDoc，CC0-1.0，哈佛燕京圖書館藏刻本11種：《桓寬-鹽鐵論》《二程全書》《揚雄-新纂門目五臣音註揚子法言》《明宣宗-五倫書》等）"
                "character crops detected on GPU and aligned to label.csv OCR text (glyph_atlas.importers.ancientdoc).",
    },
    {
        "name": "ancientdoc-shiwenping",
        "note": "AncientDoc古籍語料・詩文評類（ByteDance/AncientDoc，CC0-1.0，哈佛燕京圖書館藏刻本20種：《六一詩話》《唐詩品彙一》《隨園詩話一》《韻語陽秋》等）"
                "character crops detected on GPU and aligned to label.csv OCR text (glyph_atlas.importers.ancientdoc).",
    },
    {
        "name": "ancientdoc-yishu",
        "note": "AncientDoc古籍語料・藝術類（ByteDance/AncientDoc，CC0-1.0，哈佛燕京圖書館藏刻本9種：《畫禪室隨筆》《樂記》《書譜》《墨池編》等）"
                "character crops detected on GPU and aligned to label.csv OCR text (glyph_atlas.importers.ancientdoc).",
    },
    {
        "name": "ancientdoc-zongji",
        "note": "AncientDoc古籍語料・總集類（ByteDance/AncientDoc，CC0-1.0，哈佛燕京圖書館藏刻本10種：《批點明詩七言律》《唐詩紀事》《瀋國勉學書院集》《河嶽英靈集》等）"
                "character crops detected on GPU and aligned to label.csv OCR text (glyph_atlas.importers.ancientdoc).",
    },
    {
        "name": "ancientdoc-bieji",
        "note": "AncientDoc古籍語料・別集類（ByteDance/AncientDoc，CC0-1.0，哈佛燕京圖書館藏刻本10種：《安陽集》《昌谷集-李賀》《晉王右軍集》《東坡全集》等）"
                "character crops detected on GPU and aligned to label.csv OCR text (glyph_atlas.importers.ancientdoc).",
    },
    {
        "name": "ancientdoc-bingjia",
        "note": "AncientDoc古籍語料・兵家類（ByteDance/AncientDoc，CC0-1.0，哈佛燕京圖書館藏刻本6種、鈔本4種：《兵法集要》《軍事布營法規》《戰守全書》《武經七書講義全彙合參》等）"
                "character crops detected on GPU and aligned to label.csv OCR text (glyph_atlas.importers.ancientdoc).",
    },
    {
        "name": "ancientdoc-zajia",
        "note": "AncientDoc古籍語料・雜家類（ByteDance/AncientDoc，CC0-1.0，哈佛燕京圖書館藏刻本10種：《同書》《徐氏筆精》《淮南子》《扉屑集》等）"
                "character crops detected on GPU and aligned to label.csv OCR text (glyph_atlas.importers.ancientdoc).",
    },
    {
        "name": "ancientdoc-zhuanji",
        "note": "AncientDoc古籍語料・傳記類（ByteDance/AncientDoc，CC0-1.0，哈佛燕京圖書館藏刻本10種：《歷代小史》《晏子春秋》《杜甫-杜工部集》《說郛-續四六》等）"
                "character crops detected on GPU and aligned to label.csv OCR text (glyph_atlas.importers.ancientdoc).",
    },
    {
        "name": "ancientdoc-leishu",
        "note": "AncientDoc古籍語料・類書類（ByteDance/AncientDoc，CC0-1.0，哈佛燕京圖書館藏刻本4種：《博雅備考》《玉海纂》《藝文類聚》《冊府元龜》）"
                "character crops detected on GPU and aligned to label.csv OCR text (glyph_atlas.importers.ancientdoc).",
    },
    {
        "name": "ancientdoc-pulu",
        "note": "AncientDoc古籍語料・譜錄類（ByteDance/AncientDoc，CC0-1.0，哈佛燕京圖書館藏刻本10種：《文房十二友》《文房圖贊》《曹氏墨林》《方氏墨譜》等）"
                "character crops detected on GPU and aligned to label.csv OCR text (glyph_atlas.importers.ancientdoc).",
    },
    {
        "name": "ancientdoc-xiaoshuo",
        "note": "AncientDoc古籍語料・小說家類（ByteDance/AncientDoc，CC0-1.0，哈佛燕京圖書館藏刻本7種：《(新鐫)笑林廣記》《明朝小史》《山海經廣註》《枕函小史》等）"
                "character crops detected on GPU and aligned to label.csv OCR text (glyph_atlas.importers.ancientdoc).",
    },
    {
        "name": "ancientdoc-tianwen",
        "note": "AncientDoc古籍語料・天文算法類（ByteDance/AncientDoc，CC0-1.0，哈佛燕京圖書館藏刻本5種、活字本1種、鈔本2種：《天文圖說》《靈臺儀象志》《乾坤正切序》《天文揭要》等）"
                "character crops detected on GPU and aligned to label.csv OCR text (glyph_atlas.importers.ancientdoc).",
    },
    {
        "name": "gunjin-chokuyu",
        "note": "陸海軍人へ勅諭寫（軍人勅諭，明治十五年 1882 一月四日勅諭・大阪鎮臺參謀部御用銅石版所水口臥龍舘石版，個人蔵・zeb寄贈）"
                "detected and classified on GPU with keep-all-cuts (2,768 cuts: 2,319 labelled, 449 unlabelled).",
    },
    {
        "name": "wuyin-jiyun-jin",
        "note": "崇慶新雕改併五音集韻（金崇慶元年 1212 荊珍刻本，中國國家圖書館藏 NLC892-412004000251-401912）headwords "
                "aligned against Kanseki Repository KR1j0064 (scripts/cut_stream_headwords.py).",
    },
    {
        "name": "wuyin-jiyun-ncl-ming",
        "note": "改併五音集韻（明刊本，十五卷五冊，國家圖書館（臺北）藏 110.31 01098）headwords aligned against Kanseki "
                "Repository KR1j0064 (scripts/cut_stream_headwords.py, keep-all-cuts).",
    },
    {
        "name": "wuyin-jiyun-kaiyuan",
        "note": "改併五音集韻（明萬曆十七年 1589 晉安芝山開元寺刊本，十五卷十冊，國家圖書館（臺北）藏 110.31 01105）headwords "
                "aligned against Kanseki Repository KR1j0064 (scripts/cut_stream_headwords.py, keep-all-cuts).",
    },
    {
        "name": "wuyin-jiyun-npm-chenghua",
        "note": "改併五音集韻（明成化間金臺大隆福寺集資刊本，十五卷五冊，國立故宮博物院藏 故善012377–012381）headwords "
                "aligned against Kanseki Repository KR1j0064 (scripts/cut_stream_headwords.py, keep-all-cuts).",
    },
    {
        "name": "leipian-guangxu",
        "note": "類篇（清光緒二年 1876 歸安姚覲元川東官舍刻本，中國國家圖書館藏）headwords aligned against Kanseki Repository KR1j0029 (scripts/cut_stream_headwords.py).",
    },
    {
        "name": "leipian-qing",
        "note": "類篇（清康熙四十五年 1706 揚州詩局刻本，天津圖書館藏 NLC892-GBZX0301012293-286461）headwords aligned "
                "against Kanseki Repository KR1j0029 (scripts/cut_stream_headwords.py).",
    },
    {
        "name": "longkan-song",
        "note": "龍龕手鏡 headwords on the 宋刻本 of the National Library of China (中華再造善本影印, Wikimedia Commons), labelled "
                "from 青雀古籍's table of the book (scripts/cut_table_headwords.py). A label is the table's headword; the print may show a variant of it.",
    },
    {
        "name": "longkan-goryeo",
        "note": "龍龕手鏡卷一 headwords on the 高麗本 facsimile (京城帝國大學法文學部影印, 1929, National Diet Library), labelled "
                "from 青雀古籍's table of the book (scripts/cut_table_headwords.py). A label is the table's headword; the print may show a variant of it.",
    },
    {
        "name": "longkan-koten",
        "note": "龍龕手鏡 headwords on the 1934 日本古典全集 reprint of the 續古逸叢書本 Song edition (National Diet Library), labelled "
                "from 青雀古籍's table of the book (scripts/cut_table_headwords.py). A label is the table's headword; the print may show a variant of it.",
    },
    {
        "name": "pianhai-zhiyuan",
        "note": "改併五音類聚四聲篇海（元至元重刊本，中國國家圖書館藏 SBGJ15875）headwords aligned against 《篇海字头索引》 "
                "(scripts/cut_stream_headwords.py --reader pianhai). A label is the index's headword; the print may show a variant of it.",
    },
    {
        "name": "pianhai-taihe",
        "note": "泰和五音新改併類聚四聲篇（金泰和荊國器刊本，國家圖書館（臺北）藏）headwords aligned against 《篇海字头索引》 "
                "(scripts/cut_stream_headwords.py --reader pianhai). A label is the index's headword; the print may show a variant of it.",
    },
    {
        "name": "pianhai-chenghua",
        "note": "成化丁亥重刊改併五音類聚四聲篇海（明成化三年1467重刊本，九冊，北京大學圖書館藏 via Internet Archive 02076727.cn–02076735.cn）"
                "headwords aligned against 《篇海字头索引》 (scripts/cut_stream_headwords.py --reader pianhai, keep-all-cuts).",
    },
    {
        "name": "pianhai-npm-jin",
        "note": "泰和五音新改併類聚四聲篇（金崇慶間刊元修補本，十冊，國立故宮博物院藏 故善004077–004086）"
                "headword boxes drawn by 玄晖allen (篇海金刊本原书与切框数据, 2026-12-22; revision 2026-12-23; scripts/ingest_pianhai_allen.py jin).",
    },
    {
        "name": "pianhai-npm-chenghua",
        "note": "改併五音類聚四聲篇（明成化丁亥至庚寅1467–1470金臺大隆福寺集資刊本，五冊，國立故宮博物院藏 故善012372–012376）"
                "headwords aligned against 《篇海字头索引》 (scripts/cut_stream_headwords.py --reader pianhai, keep-all-cuts).",
    },
    {
        "name": "pianhai-zinbun-zhengde",
        "note": "改併五音類聚四聲篇（明正德十年1515重刊本，京都大學人文科學研究所東方學デジタル圖書館）"
                "headword boxes drawn by 玄晖allen (篇海两版原书与切框数据, 2026-12-18; revisions 2026-12-21 and 2026-12-24), labelled where both printings read alike.",
    },
    {
        "name": "pianhai-npm-neifu",
        "note": "改併五音類聚四聲篇（明成化內府刊本，十冊，國立故宮博物院藏 故善012362–012371）"
                "headword boxes drawn by 玄晖allen (篇海成化内府本原书与切框数据, 2026-12-21; revisions 2026-12-22 and 2026-12-24; scripts/ingest_pianhai_allen.py, keep-all-cuts).",
    },
    {
        "name": "yupian-jin",
        "note": "新修絫音引證群籍玉篇 headwords on the 金刻本 of the National Library of China (中華再造善本影印, Wikimedia Commons), "
                "labelled from 青雀古籍's table of the book (scripts/cut_table_headwords.py). A label is the table's headword; the print may show a variant of it.",
    },
    {
        "name": "yupian-jin-nlc",
        "note": "新修絫音引證群籍玉篇（金刻本，三十卷十二冊，中國國家圖書館藏 11540）headwords aligned by character order against 青雀古籍's "
                "table of the book (scripts/cut_table_headwords.py, with missing leaves supplied from ZHSY000526 by table page/entry order).",
    },
    {
        "name": "codh-tensho",
        "note": "CODH's 篆書字体データセット: seal forms of 説文解字, 新撰篆書字典 and 聯珠篆文 on their holders' pages, on "
                "a small seal character or on the 親字 CODH files them under (`atlas import tensho`).",
    },
    {
        "name": "nogeoldae-eonhae",
        "note": "老乞大諺解: 13.2k hanja and 1.8k 언해 hangul boxes on National Library of Korea pages, labelled from "
                "zh.wikisource's 老乞大 and ko.wikisource's 노걸대언해 (scripts/cut_eonhae.py).",
    },
    {
        "name": "wikisource-ko-glyphs",
        "note": "Hanja and hangul boxes on ko.wikisource's transcribed scans of 諺解 and other Korean books, "
                "labelled from each page's transcription (scripts/cut_ko_scans.py).",
    },
)


def discover(root: str | Path = DEFAULT_ROOT) -> list[Corpus]:
    """Every corpus directory under `root`, with its shape filled in."""
    base = Path(root)
    found: list[Corpus] = []
    known = {k["name"]: k["note"] for k in KNOWN}
    if not base.is_dir():
        return found
    for child in sorted(p for p in base.iterdir() if p.is_dir()):
        # A dot-folder is an importer's staging or swap folder, never a corpus.
        if child.name.startswith("."):
            continue
        if child.name in DERIVED_CORPORA or _declares_itself_derived(child):
            continue
        directory = child.resolve() if child.is_symlink() else child
        if child.name in {"honkoku-data", "wikisource"}:
            source = "honkoku" if child.name == "honkoku-data" else "wikisource"
            current = base / f"{source}-collection" / "current"
            if (current / "MANIFEST.json").is_file():
                directory = current.resolve()
        corpus = _describe(directory, known.get(child.name))
        if corpus is not None:
            corpus.name = child.name
            found.append(corpus)
    return found


def _declares_itself_derived(directory: Path) -> bool:
    """Whether a directory's own manifest says it was derived from other corpora."""
    manifest = directory / MANIFEST_NAME
    if not manifest.is_file():
        return False
    try:
        payload = json.loads(manifest.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    marker = payload.get(DERIVED_MARKER)
    return bool(marker)


def _describe(directory: Path, note: str | None) -> Corpus | None:
    manifest = directory / MANIFEST_NAME
    counts: dict[str, int] = {}
    version = None
    command = None
    if manifest.exists():
        try:
            payload = json.loads(manifest.read_text(encoding="utf-8"))
            counts = {k: int(v) for k, v in (payload.get("tables") or {}).items()}
            version = payload.get("schema_version")
            command = payload.get("command")
        except (ValueError, OSError):
            counts = {}
    has_units = _has(directory, UNITS)
    has_lines = _has(directory, LINES) or _has_dir(directory, LINES_DIR)
    has_page_texts = _has(directory, PAGE_TEXTS)
    if not (has_units or has_lines or has_page_texts or _has(directory, DOCUMENTS)):
        return None
    problem = None
    if not (has_units or has_lines or has_page_texts):
        problem = "no searchable text table (documents/pages only)"
    return Corpus(
        name=directory.name,
        directory=directory,
        has_units=has_units,
        has_lines=has_lines,
        has_page_texts=has_page_texts,
        counts=counts,
        schema_version=version,
        manifest_command=command,
        problem=problem,
        note=note,
    )


def _has(directory: Path, name: str) -> bool:
    return (directory / name).exists()


def _has_dir(directory: Path, name: str) -> bool:
    path = directory / name
    return path.is_dir() and any(path.glob("*.parquet"))


def documents_of(corpus: Corpus) -> dict[str, dict[str, Any]]:
    """Document metadata keyed by id, for joining context onto a hit.

    Read column-projected so the join stays cheap even for a 7.5k-document corpus.
    """
    import pyarrow.parquet as pq

    path = corpus.table("documents")
    if path is None:
        return {}
    wanted = [
        "id",
        "title",
        "holder",
        "shelfmark",
        "production",
        "genre",
        "text_register",
        "dating",
        "image_rights",
        "text_rights",
        "source_refs",
    ]
    out: dict[str, dict[str, Any]] = {}
    for file in [path] if path.is_file() else sorted(path.glob("*.parquet")):
        schema = pq.ParquetFile(file).schema_arrow
        cols = [c for c in wanted if c in schema.names]
        for batch in pq.ParquetFile(file).iter_batches(batch_size=4096, columns=cols):
            data = batch.to_pydict()
            for i in range(batch.num_rows):
                out[data["id"][i]] = {c: _plain(data[c][i]) for c in cols}
    return out


def pages_of(corpus: Corpus) -> dict[str, dict[str, Any]]:
    """Page metadata keyed by id: image service, canvas and page size."""
    import pyarrow.parquet as pq

    path = corpus.table("pages")
    if path is None:
        return {}
    wanted = ["id", "document_id", "seq", "canvas", "image", "width", "height", "transcription"]
    out: dict[str, dict[str, Any]] = {}
    for batch in pq.ParquetFile(path).iter_batches(batch_size=8192, columns=wanted):
        data = batch.to_pydict()
        for i in range(batch.num_rows):
            out[data["id"][i]] = {c: _plain(data[c][i]) for c in wanted}
    return out


def _plain(value: Any) -> Any:
    """Arrow/pydantic scalars to something JSON can carry."""
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)


#: Tables that hold *text occurrences*: a transcription of a page or a line.
#: ``units`` is deliberately absent — a unit is a located character, retrieved through
#: the glyph path, and walking 1.4M of them to find text occurrences costs a full
#: scan and yields nothing.
TEXT_OCCURRENCE_TABLES = ("lines", "page_texts")


def iter_text_rows(
    corpus: Corpus,
    tables: Sequence[str] = TEXT_OCCURRENCE_TABLES,
) -> Iterator[tuple[str, str, dict[str, Any]]]:
    """Yield ``(table, column, row)`` for every text-bearing row of a corpus.

    Columns are projected so a scan touches the two or three text columns it needs
    rather than whole rows, and batches are streamed so peak memory stays flat.
    """
    import pyarrow.parquet as pq

    for table in tables:
        columns = TEXT_COLUMNS.get(table, ())
        for file in corpus.parquet_files(table):
            schema = pq.ParquetFile(file).schema_arrow
            names = schema.names
            # `box` and `meta` are projected too: without them a line hit cannot
            # carry the rectangle that makes it a located occurrence.
            keep = [
                c for c in ("id", "page_id", "document_id", "seq", "box", "meta", "vertical") if c in names
            ]
            use = keep + [c for c in columns if c in names]
            if len(use) == len(keep):
                continue
            for batch in pq.ParquetFile(file).iter_batches(batch_size=16384, columns=use):
                data = batch.to_pydict()
                for i in range(batch.num_rows):
                    row = {c: data[c][i] for c in use}
                    for column in columns:
                        if column in row and isinstance(row[column], str):
                            yield table, column, row
                            break
