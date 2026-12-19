"""Extract headword-to-grapheme links (俗字, 訛字, 古文, 或體, 上同) from cached dictionary glosses.

Many historical dictionaries list popular (俗), erroneous (訛/誤), ancient (古文), or variant (或體/重文)
headwords directly beside their canonical character (正字), recording the relation in the entry gloss
(`上同`, `同上`, `俗`, `上俗下正`, `正作X`, `或作Y`, etc.).

This module reads the cached dictionary tables in exact cutter order (matching the `entry_id` keys used
by `cut_stream_headwords.py` and `cut_table_headwords.py`), applies high-precision deterministic gloss
rules to produce `attested` links, queues ambiguous variant-cue entries for an optional LLM classifier
(`derived` links), and resolves every target headword to its Atlas grapheme head key (`U+XXXX`).
"""
from __future__ import annotations

import csv
import json
import re
import subprocess
from bisect import bisect_left
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from . import guangyun, longkan, refs, yupian


#: Single-character CJK ideograph check (BMP + Ext A + Compatibility + Ext B..I).
def is_cjk(ch: str) -> bool:
    if len(ch) != 1:
        return False
    cp = ord(ch)
    return (0x3400 <= cp <= 0x9FFF) or (0xF900 <= cp <= 0xFAFF) or (0x20000 <= cp <= 0x3FFFF)


#: Characters that are grammatical/meta words in glosses rather than target headwords.
_META_STOP = set(
    "上下前後左右中內外此彼音義意聲韻切反文字體体讀訓本舊今古俗正通或亦並竝皆"
    "一二三四五六七八九十百千万萬也者之於于與及則而為曰云謂某非是同異見出作部凡案欽"
)

#: Common lexical `同X` compounds in glosses (e.g. `同志` = "same aspiration" for 友) that are NOT variant pointers.
_SAME_AS_LEXICAL_STOP = set("志心類姓宗門僚官列輩母父氣源流舟室居時年日道鄉里郡國盟色物器用歸等然")

#: Punctuation stripped when normalizing short glosses.
_PUNCT = re.compile(r"[，。、；：？！《》「」『』〔〕（）()\[\]【】〈〉\s　·…]+")

#: Pure/opening backward-reference glosses (referring to the preceding anchor headword).
#: Excludes `同上切`/`同上反`/`同上音`/`同上韻` (which mean same pronunciation, not same character).
_BACKWARD_PURE = re.compile(
    r"^(?:[並竝亦又皆]?)(?:(?:上同|同上|同前)(?![切反音韻])|古文同上|同上古文|上同古文|上同俗|同上俗|"
    r"古文|俗字|俗體|俗体|俗訛|俗誤|訛字|誤字|或體|或体|或作|籀文|篆文|省文|俗|訛|誤)"
    r"(?:$|出|見|亦|又|本|今|古|説|說|玉|廣|集|字|按|注|註|《)"
)

#: Explicit target character in gloss: `同X`, `正作X`, `本作X`, `俗X字`, `X之俗字`, `古文X字`.
_EXPLICIT_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("same_as", re.compile(r"^同([\u3400-\u9fff\uf900-\ufaff\U00020000-\U0003ffff])(?:[字。，；\s]|$)")),
    ("standard_form", re.compile(r"^(?:正|本)作([\u3400-\u9fff\uf900-\ufaff\U00020000-\U0003ffff])(?:[。，；\s]|$)")),
    ("vulgar_of", re.compile(r"^(?:俗|訛|誤)([\u3400-\u9fff\uf900-\ufaff\U00020000-\U0003ffff])字(?:[。，；\s]|$)")),
    ("vulgar_of", re.compile(r"^([\u3400-\u9fff\uf900-\ufaff\U00020000-\U0003ffff])(?:之)?(?:俗|訛|誤|省)字?(?:[。，；\s]|$)")),
    ("ancient_of", re.compile(r"^(?:古文|籀文)([\u3400-\u9fff\uf900-\ufaff\U00020000-\U0003ffff])字?(?:[。，；\s]|$)")),
)

#: Variant markers confirming a multi-headword run in rhyme/radical dictionaries (集韻, 類篇, 洪武正韻, etc.).
#: Avoids bare `俗` (matches book title 風俗通) and bare `同` (matches 鍾同用).
_RUN_VARIANT_CUES = (
    "或作", "亦作", "古作", "俗作", "或从", "或從", "或省", "省作", "亦書作", "隸省作", "隷省作",
    "古文", "籀文", "篆文", "二同", "三同", "四同", "並同", "竝同", "同上", "上同", "俗字", "訛字",
)

#: Sources whose Kanripo text is prose/treatise or non-lemma-run format where `multi-headword-run` should not auto-fire.
_NO_MULTI_RUN_SOURCES = frozenset({"peixi", "guwen-sishengyun", "jiujing-ziyang", "yunhui"})

#: Non-headword markers that indicate a Kanripo `pending` run captured a header or preface rather than a variant group.
_RUN_HEADER_NOISE = set("欽定凡部第卷文重音切反案提要臣等謹")

#: 36-initial (三十六字母) headers printed before headword groups in 五音集韻.
_WUYIN_INITIALS = set("見溪羣群疑端透定泥知徹澄娘幫滂並明非敷奉微精清從心邪照穿牀床審禪影曉匣喻來日")

#: Broad cues that mark a non-matched entry as worth queuing for optional LLM review.
_AMBIGUOUS_CUES = re.compile(r"(?:上同|同上|同前|俗|訛|譌|誤|正作|或作|亦作|古文|籀文|義見上|見上)")
#: Non-variant noise stripped before testing `_AMBIGUOUS_CUES` (book titles & fanqie spellings).
_AMBIGUOUS_NOISE = re.compile(r"(?:風俗通|訛[\u3400-\u9fff][切反]|楚俗|民俗|世俗|流俗|習俗|風俗)")

#: Mid-gloss explicit `正作X` / `本作X` pointer (e.g. `俗音非。正作扉。`).
_MID_STANDARD = re.compile(r"(?:^|[。，；\s])(?:正|本)作([\u3400-\u9fff\uf900-\ufaff\U00020000-\U0003ffff])(?:[。，；\s]|$)")

#: Longkan forward-buffer cues (glosses that open a variant run ending at 正/今).
_LONGKAN_FORWARD = re.compile(r"^(?:[二三四五六七八九]?俗|或作|或|訛|誤|通|古文|古|省)(?:[。，、；\s]|$)")
_LONGKAN_BACKWARD = re.compile(r"^(?:古文[。，、\s]*)?(?:上同|同上|同前)(?![切反音韻])")
_LONGKAN_CLOSE = re.compile(r"^(?:正|今)(?:[。，、；\s音]|$)")
_LONGKAN_COUNT = re.compile(r"[二三四五六七八九十][。．]?$")

#: Kangxi gloss citation prefix (e.g. `廣韻集韻韻會𡘋`, `字彚補`, `玉篇集韻𡘋`).
_KX_CITE = (
    r"^(?:(?:唐韻|廣韻|集韻|韻會|韻㑹|正韻|字彙|字彚|字彙補|字彚補|正字通|說文|説文|玉篇|"
    r"篇海|類篇|龍龕|海篇|五音集韻|切韻|六書正譌|六書故|𡘋|並|竝|亦|又|皆|按|註|\s)*)"
)
_KX_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("same_as", re.compile(_KX_CITE + r"同([\u3400-\u9fff\uf900-\ufaff\U00020000-\U0003ffff])(?:[字。，；\s註詳]|$)")),
    ("same_as", re.compile(_KX_CITE + r"與([\u3400-\u9fff\uf900-\ufaff\U00020000-\U0003ffff])同")),
    ("ancient_of", re.compile(_KX_CITE + r"(?:古文|籀文|篆文)([\u3400-\u9fff\uf900-\ufaff\U00020000-\U0003ffff])字")),
    ("vulgar_of", re.compile(_KX_CITE + r"(?:俗|訛|譌|省文)([\u3400-\u9fff\uf900-\ufaff\U00020000-\U0003ffff])字")),
    ("standard_form", re.compile(_KX_CITE + r"([\u3400-\u9fff\uf900-\ufaff\U00020000-\U0003ffff])(?:本|正)字")),
    ("vulgar_of", re.compile(_KX_CITE + r"([\u3400-\u9fff\uf900-\ufaff\U00020000-\U0003ffff])(?:之)?(?:俗|訛|譌)字")),
    ("ancient_of", re.compile(_KX_CITE + r"([\u3400-\u9fff\uf900-\ufaff\U00020000-\U0003ffff])(?:古|俗|訛|譌)作([\u3400-\u9fff\uf900-\ufaff\U00020000-\U0003ffff])")),
)

#: Ganlu Zishu explicit pair/triple markers.
_GANLU_PAIR = re.compile(r"^[並竝]?上[俗通訛誤]下正")
_GANLU_TRIPLE = re.compile(r"^[並竝]?上(?:俗中通|中通|通中俗)下正")

#: Meaning-distinction pattern (e.g. 上童幼下僮僕, 上酒器下鐘磬) — NOT a variant pair.
_MEANING_SPLIT = re.compile(r"上[^俗通訛誤正下]{1,8}下[^正]")


@dataclass(frozen=True)
class DictEntry:
    """One headword entry in a dictionary, in printed order."""

    source: str
    entry_id: str
    char: str
    gloss: str
    volume: str = "1"
    section: str = ""
    run_index: int = 0
    run_chars: tuple[str, ...] = ()
    ref_hint: str = ""


@dataclass(frozen=True)
class GraphemeLink:
    """An extracted or LLM-classified link from a dictionary headword crop to its target grapheme."""

    source: str
    entry_id: str
    char: str
    char_grapheme: str | None
    target_char: str
    target_grapheme: str
    relation: str
    tier: str  # "attested" (deterministic gloss rule) or "derived" (LLM)
    confidence: float
    method: str  # "dict-gloss" or "dict-gloss-llm"
    gloss: str
    reason: str


@dataclass(frozen=True)
class AmbiguousEntry:
    """A dictionary entry with a variant cue that deterministic rules did not settle."""

    source: str
    entry_id: str
    char: str
    prev_char: str
    next_char: str
    run_chars: tuple[str, ...]
    gloss: str
    reason: str


@dataclass(frozen=True)
class LLMDecision:
    """Structured decision returned by an optional LLM classifier for one `AmbiguousEntry`."""

    source: str
    entry_id: str
    target_char: str | None  # None means "not a variant of another character"
    relation: str = "variant"
    confidence: float = 0.7
    reason: str = ""


LLMRunner = Callable[[list[AmbiguousEntry]], list[LLMDecision]]


def grapheme_key(ch: str) -> str | None:
    """Resolve a single CJK character to its Atlas grapheme head key (`U+XXXX`), or None."""
    if not is_cjk(ch):
        return None
    cp = refs.to_code_point(ch)
    if not cp:
        return None
    return refs.grapheme(cp) or cp


def _clean_gloss(gloss: str) -> str:
    return _PUNCT.sub("", gloss or "")


def _classify_backward_relation(clean: str) -> str:
    if any(k in clean for k in ("俗訛", "俗誤", "訛", "誤")):
        return "corrupt"
    if "俗" in clean:
        return "vulgar"
    if any(k in clean for k in ("古文", "籀文", "篆文")):
        return "ancient"
    if any(k in clean for k in ("或體", "或体", "或作", "省文", "省")):
        return "variant"
    return "same_as"


def _has_ambiguous_cue(gloss: str) -> bool:
    return bool(_AMBIGUOUS_CUES.search(_AMBIGUOUS_NOISE.sub("", gloss or "")))


def _explicit_target(gloss: str) -> tuple[str, str] | None:
    """If `gloss` explicitly names a target character (`同X`, `正作X`, `俗X字`, `X之俗字`, `古文X`), return `(relation, target)`."""
    text = (gloss or "").strip().lstrip("（(〔[")
    for relation, pat in _EXPLICIT_PATTERNS:
        m = pat.match(text)
        if m:
            target = m.group(1)
            if not is_cjk(target) or target in _META_STOP:
                continue
            if relation == "same_as" and target in _SAME_AS_LEXICAL_STOP:
                continue
            return relation, target
    m_mid = _MID_STANDARD.search(text)
    if m_mid:
        target = m_mid.group(1)
        if is_cjk(target) and target not in _META_STOP:
            return "standard_form", target
    return None


# ---------------------------------------------------------------------------
# Dictionary source readers (matching cutter entry_id conventions 1-to-1)
# ---------------------------------------------------------------------------

def read_guangyun(table: Path) -> list[DictEntry]:
    """Read 廣韻 (`cache/tshet-uinh-data`) with exact `entry_id` from `glyph_atlas.guangyun`."""
    by_leaf = guangyun.read_entries(table)
    out: list[DictEntry] = []
    for (vol, _leaf, _side), cols in sorted(by_leaf.items()):
        for _col, rows in sorted(cols.items()):
            for e in rows:
                row = e.row
                out.append(DictEntry(
                    source="guangyun-zecuntang",
                    entry_id=e.entry_id,
                    char=e.head.char,
                    gloss=(row.get("釋義") or "").strip(),
                    volume=vol,
                    section=str(row.get("小韻號") or ""),
                    ref_hint=(row.get("釋義參照") or "").strip(),
                ))
    return out


def read_wangsan(table: Path) -> list[DictEntry]:
    """Read 王三切韻 (`cache/tshet-uinh-data/韻書/王三.csv`) with `ws-00001` IDs."""
    csv_file = table / "韻書" / "王三.csv" if table.is_dir() else table
    out: list[DictEntry] = []
    with csv_file.open(encoding="utf-8", newline="") as fh:
        for seq, row in enumerate(csv.DictReader(fh), start=1):
            head = (row.get("字頭") or "").strip()
            if not head:
                continue
            out.append(DictEntry(
                source="qieyun-wangsan",
                entry_id=f"ws-{seq:05d}",
                char=head,
                gloss=(row.get("釋義") or "").strip(),
                volume="1",
                section=str(row.get("小韻號") or ""),
            ))
    return out


def read_syp(table: Path) -> list[DictEntry]:
    """Read 大廣益會玉篇 (`cache/hdic/SYP.tsv`) with `SYID` IDs."""
    tsv = table / "SYP.tsv" if table.is_dir() else table
    out: list[DictEntry] = []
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
        out.append(DictEntry(
            source="daguangyi-yupian",
            entry_id=entry_id,
            char=char,
            gloss=(row.get("SY_def") or "").strip(),
            volume=row.get("SY_vol_radical", ""),
            section=row.get("SY_radical", ""),
        ))
    return out


def read_table_reader(source: str, table_csv: Path, reader_mod: Any, edition: str) -> list[DictEntry]:
    """Read `longkan` or `yupian` CSV using its existing reader, emitting `{row}-{sub}` IDs."""
    pages = reader_mod.read(table_csv, edition)
    out: list[DictEntry] = []
    for page_num in sorted(pages):
        for entry in pages[page_num]:
            if entry.tone == "note":
                continue
            flds = longkan.fields(entry)
            chars = tuple(c or "" for c in flds)
            for sub, ch in enumerate(flds):
                if not ch:
                    continue
                out.append(DictEntry(
                    source=source,
                    entry_id=f"{entry.row}-{sub}",
                    char=ch,
                    gloss=entry.gloss.strip(),
                    volume=entry.volume,
                    section=f"{entry.volume}:{entry.section}:{entry.tone}",
                    run_index=sub,
                    run_chars=chars,
                ))
    return out


def read_pianhai(table: Path) -> list[DictEntry]:
    """Read 篇海 (`cache/pianhai-index/headwords.csv`) with `r00001` IDs and full gloss text."""
    csv_file = table / "headwords.csv" if table.is_dir() else table
    out: list[DictEntry] = []
    with csv_file.open(encoding="utf-8-sig", newline="") as fh:
        reader = csv.reader(fh)
        header = next(reader, None)
        if not header:
            return out
        col_head = next((i for i, h in enumerate(header) if "字头" in h), 1)
        col_gloss = next((i for i, h in enumerate(header) if "义项" in h), 3)
        col_vol = next((i for i, h in enumerate(header) if "卷目" in h), 4)
        col_rad = next((i for i, h in enumerate(header) if "部首" in h), 5)
        col_rel = next((i for i, h in enumerate(header) if "关联字" in h), 10)
        for row_num, parts in enumerate(reader, start=1):
            head = parts[col_head].strip() if col_head < len(parts) else ""
            if not head:
                continue
            gloss = parts[col_gloss].strip() if col_gloss < len(parts) else ""
            vol = parts[col_vol].strip() if col_vol < len(parts) else ""
            rad = parts[col_rad].strip() if col_rad < len(parts) else ""
            rel = parts[col_rel].strip() if col_rel < len(parts) else ""
            out.append(DictEntry(
                source="pianhai",
                entry_id=f"r{row_num:05d}",
                char=head,
                gloss=gloss,
                volume=vol,
                section=f"{vol}:{rad}",
                ref_hint=rel,
            ))
    return out


def read_kanripo(source: str, folder: Path) -> list[DictEntry]:
    """Read a Kanripo dictionary (`KR1j*.txt`) with exact `v{vol:02d}-{seq:05d}` IDs from `cut_stream_headwords.py`."""
    out: list[DictEntry] = []
    files = sorted(folder.glob("KR*_*.txt"))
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
        lines = [ln for ln in fp.read_text(encoding="utf-8").splitlines()
                 if not ln.startswith("#") and not ln.startswith("<pb:")]
        body = "".join(lines).replace("¶", "").replace(")(", "")
        start_idx = body.find("○")
        if start_idx >= 0:
            body = body[start_idx:]
        pos = 0
        seq = 0
        # `(token, counts_as_headword)`: for ganlu-zishu, `□` preserves printed pair/triple alignment
        # without shifting `seq` (which must match `cut_stream_headwords.py`).
        pending: list[tuple[str, bool]] = []
        while pos < len(body):
            ch = body[pos]
            if ch == "○":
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
                gloss = body[pos + 1 : end - 1].strip()
                if pending:
                    run_tuple = tuple(tok for tok, _ in pending)
                    for k_i, (head, is_hw) in enumerate(pending):
                        if not is_hw:
                            continue
                        seq += 1
                        out.append(DictEntry(
                            source=source,
                            entry_id=f"v{int(vol):02d}-{seq:05d}",
                            char=head,
                            gloss=gloss,
                            volume=vol,
                            section=vol,
                            run_index=k_i,
                            run_chars=run_tuple,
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
                pending.append((body[pos:end], True))
                pos = end
            elif body.startswith("&KR", pos):
                end = body.find(";", pos)
                if end > pos:
                    pending.append((body[pos : end + 1], True))
                    pos = end + 1
                else:
                    pos += 1
            else:
                if is_cjk(ch):
                    pending.append((ch, True))
                elif source == "ganlu-zishu" and ch == "□":
                    pending.append((ch, False))
                pos += 1
    return out


#: Section start `(page, entry)` -> Kangxi volume number (matching `cut_stream_headwords.py`).
_KANGXI_VOL_BOUNDS: tuple[tuple[tuple[int, int], str], ...] = (
    ((75, 1), "2"), ((91, 1), "3"), ((146, 5), "4"), ((171, 1), "5"),
    ((223, 1), "6"), ((254, 22), "7"), ((281, 11), "8"), ((307, 1), "9"),
    ((356, 1), "10"), ((375, 1), "11"), ((416, 28), "12"), ((477, 1), "13"),
    ((489, 1), "14"), ((509, 1), "15"), ((565, 1), "16"), ((603, 1), "17"),
    ((665, 1), "18"), ((705, 27), "19"), ((725, 1), "20"), ((755, 24), "21"),
    ((839, 20), "22"), ((877, 1), "23"), ((944, 26), "24"), ((973, 1), "25"),
    ((1017, 1), "26"), ((1076, 19), "27"), ((1111, 1), "28"), ((1133, 1), "29"),
    ((1204, 1), "30"), ((1267, 42), "31"), ((1295, 1), "32"), ((1345, 1), "33"),
    ((1399, 1), "34"), ((1433, 1), "35"), ((1465, 1), "36"), ((1518, 36), "37"),
    ((1539, 1), "39"),
)

_KX_ENTRY_RE = re.compile(
    r"(?:[\)\u3000\n]|^)(?:[一二三四五六七八九十廿卅]{1,3}\u3000*)?"
    r"([\u3400-\u9fff\uf900-\ufaff\U00020000-\U000323af])"
    r"(?:古文[^\(\n]{1,12}\u3000*)?"
    r"\(((?:唐韻|廣韻|集韻|韻會|韻㑹|正韻|字彙|字彚|正字通|說文|説文|玉篇|篇海|類篇|龍龕|海篇|五音|改併|切韻|俗|同|補|音|按|註|本|或|古)[^)]{0,240})\)"
)


def read_kangxi(kr_dir: Path, ucd_unihan_dir: Path) -> list[DictEntry]:
    """Read 康熙字典 (`KR1j0048`) paired with Unihan `kKangXi` indices (`kx-{pg:04d}-{idx:02d}`)."""
    dict_file = ucd_unihan_dir / "Unihan_DictionaryIndices.txt"
    irg_file = ucd_unihan_dir / "Unihan_IRGSources.txt"
    if not dict_file.is_file():
        return []

    kx_val = re.compile(r"^(\d+)\.(\d{2})0$")
    by_pos: dict[tuple[int, int], tuple[int, str]] = {}
    for ln in dict_file.read_text(encoding="utf-8").splitlines():
        if "\tkKangXi\t" not in ln:
            continue
        cp, _, val = ln.split("\t", 2)
        m = kx_val.match(val.strip())
        if m:
            code = int(cp.split("+")[1], 16)
            key = (int(m.group(1)), int(m.group(2)))
            prev = by_pos.get(key)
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

    bound_keys = [b[0] for b in _KANGXI_VOL_BOUNDS]
    vol_char_to_ids: dict[tuple[str, str], list[str]] = {}
    for (pg, idx), (_, ch) in sorted(by_pos.items()):
        pos = bisect_left(bound_keys, (pg, idx + 1)) - 1
        vol = _KANGXI_VOL_BOUNDS[max(0, pos)][1]
        vol_char_to_ids.setdefault((vol, ch), []).append(f"kx-{pg:04d}-{idx:02d}")

    out: list[DictEntry] = []
    seen_ids: set[str] = set()
    for fp in sorted(kr_dir.glob("KR*_*.txt")):
        m_vol = fp.stem.rsplit("_", 1)[-1]
        if not m_vol.isdigit() or int(m_vol) <= 1:
            continue
        vol = str(int(m_vol))
        lines = [ln for ln in fp.read_text(encoding="utf-8").splitlines()
                 if not ln.startswith("#") and not ln.startswith("<pb:")]
        body = "\n".join(lines).replace("¶", "")
        for m in _KX_ENTRY_RE.finditer(body):
            head = m.group(1)
            gloss = m.group(2).strip()
            eids = vol_char_to_ids.get((vol, head))
            if not eids or len(eids) != 1 or eids[0] in seen_ids:
                continue
            seen_ids.add(eids[0])
            out.append(DictEntry(
                source="kangxi-zidian",
                entry_id=eids[0],
                char=head,
                gloss=gloss,
                volume=vol,
                section=vol,
            ))
    return out


# ---------------------------------------------------------------------------
# Deterministic gloss extraction
# ---------------------------------------------------------------------------

def _make_link(
    entry: DictEntry,
    target_char: str,
    relation: str,
    reason: str,
    *,
    tier: str = "attested",
    confidence: float = 0.95,
    method: str = "dict-gloss",
    stats: dict[str, int] | None = None,
) -> GraphemeLink | None:
    """Create a `GraphemeLink` if `target_char` resolves to a grapheme different from `entry.char`'s."""
    target_g = grapheme_key(target_char)
    if not target_g:
        return None
    char_g = grapheme_key(entry.char)
    if char_g == target_g:
        if stats is not None:
            stats["already_same_grapheme"] = stats.get("already_same_grapheme", 0) + 1
        return None
    return GraphemeLink(
        source=entry.source,
        entry_id=entry.entry_id,
        char=entry.char,
        char_grapheme=char_g,
        target_char=target_char,
        target_grapheme=target_g,
        relation=relation,
        tier=tier,
        confidence=confidence,
        method=method,
        gloss=entry.gloss[:120],
        reason=reason,
    )


def _extract_ganlu(entries: list[DictEntry], stats: dict[str, int]) -> tuple[list[GraphemeLink], list[AmbiguousEntry]]:
    """干祿字書: explicit `(上俗下正)` / `(上通下正)` / `(上俗中通下正)` pair and triple runs."""
    links: list[GraphemeLink] = []
    ambiguous: list[AmbiguousEntry] = []
    i = 0
    while i < len(entries):
        first = entries[i]
        # Collect all entries belonging to the same parenthesized run (preserving `□` placeholder slots).
        group = [first]
        i += 1
        while (
            i < len(entries)
            and entries[i].run_chars == first.run_chars
            and entries[i].gloss == first.gloss
            and entries[i].run_index > group[-1].run_index
        ):
            group.append(entries[i])
            i += 1

        run_len = len(first.run_chars) if first.run_chars else len(group)
        # Skip preface/提要 prose runs captured before the first dictionary entry.
        if run_len > 24 or any(c in _RUN_HEADER_NOISE for c in first.run_chars):
            continue

        slots: list[DictEntry | None] = [None] * run_len
        for g in group:
            if 0 <= g.run_index < run_len:
                slots[g.run_index] = g

        gloss = first.gloss
        clean = _clean_gloss(gloss)
        if _MEANING_SPLIT.search(clean) and not (_GANLU_PAIR.match(clean) or _GANLU_TRIPLE.match(clean)):
            continue
        if _GANLU_TRIPLE.match(clean):
            if run_len % 3 == 0:
                for k in range(0, run_len, 3):
                    a, b, c = slots[k], slots[k + 1], slots[k + 2]
                    if c is not None and is_cjk(c.char):
                        for src_e, rel in ((a, "vulgar"), (b, "variant")):
                            if src_e is None:
                                continue
                            lnk = _make_link(src_e, c.char, rel, "ganlu-triple", stats=stats)
                            if lnk:
                                links.append(lnk)
            else:
                for g in group:
                    ambiguous.append(AmbiguousEntry(g.source, g.entry_id, g.char, "", "", g.run_chars, g.gloss, "ganlu-triple-misaligned"))
        elif _GANLU_PAIR.match(clean):
            if run_len % 2 == 0:
                rel = "vulgar" if "俗" in clean[:6] else "corrupt" if ("訛" in clean[:6] or "誤" in clean[:6]) else "variant"
                for k in range(0, run_len, 2):
                    a, b = slots[k], slots[k + 1]
                    if a is not None and b is not None and is_cjk(b.char):
                        lnk = _make_link(a, b.char, rel, "ganlu-pair", stats=stats)
                        if lnk:
                            links.append(lnk)
            else:
                for g in group:
                    ambiguous.append(AmbiguousEntry(g.source, g.entry_id, g.char, "", "", g.run_chars, g.gloss, "ganlu-pair-misaligned"))
        elif len(group) > 1 and _AMBIGUOUS_CUES.search(gloss):
            for g in group:
                ambiguous.append(AmbiguousEntry(g.source, g.entry_id, g.char, "", "", g.run_chars, g.gloss, "ganlu-ambiguous-run"))
    return links, ambiguous


def _extract_kangxi(entries: list[DictEntry], stats: dict[str, int]) -> tuple[list[GraphemeLink], list[AmbiguousEntry]]:
    """康熙字典: explicit cited-dictionary variant glosses (`廣韻集韻韻會𡘋同萬`, `字彚補古文下字`, `玉篇集韻𡘋呵本字`)."""
    links: list[GraphemeLink] = []
    ambiguous: list[AmbiguousEntry] = []
    for e in entries:
        gloss = e.gloss.strip()
        matched = False
        for rel, pat in _KX_PATTERNS:
            m = pat.match(gloss)
            if not m:
                continue
            target = m.group(1)
            # For `X古作Y`, confirm Y is this entry's own headword.
            if m.lastindex and m.lastindex >= 2 and m.group(2) != e.char:
                continue
            if not is_cjk(target):
                continue
            if rel == "same_as" and (target in _META_STOP or target in _SAME_AS_LEXICAL_STOP):
                continue
            if rel != "same_as" and target in (_META_STOP - {"上", "下", "一", "二", "三", "四", "五", "六", "七", "八", "九", "十", "古", "今", "文", "正", "同", "本"}):
                continue
            lnk = _make_link(e, target, rel, "kangxi-gloss", stats=stats)
            if lnk:
                links.append(lnk)
            matched = True
            break
        if not matched:
            exp = _explicit_target(gloss)
            if exp:
                rel, tgt = exp
                lnk = _make_link(e, tgt, rel, "explicit-gloss", stats=stats)
                if lnk:
                    links.append(lnk)
            elif _has_ambiguous_cue(gloss):
                ambiguous.append(AmbiguousEntry(e.source, e.entry_id, e.char, "", "", (), e.gloss, "kangxi-cue"))
    return links, ambiguous


def _extract_longkan(entries: list[DictEntry], stats: dict[str, int]) -> tuple[list[GraphemeLink], list[AmbiguousEntry]]:
    """龍龕手鏡: forward-closing `俗`/`或作` runs ending in `正`/`今`, backward `同上`, and multi-char fields."""
    links: list[GraphemeLink] = []
    ambiguous: list[AmbiguousEntry] = []
    buf: list[tuple[DictEntry, str]] = []
    prev_section = ""
    last_anchor: str | None = None

    for idx, e in enumerate(entries):
        if e.section != prev_section:
            buf.clear()
            last_anchor = None
            prev_section = e.section

        # Multi-headword cell (e.g. `鏞銿 | 音容。大鍾也。二。`): trailing chars link to first char.
        if e.run_index > 0 and e.run_chars and is_cjk(e.run_chars[0]):
            if not _MEANING_SPLIT.search(_clean_gloss(e.gloss)):
                lnk = _make_link(e, e.run_chars[0], "variant", "longkan-multi-field", stats=stats)
                if lnk:
                    links.append(lnk)
            continue

        gloss = e.gloss.strip()
        clean = _clean_gloss(gloss)

        # Forward-closing target (`正。...` or `今，...` or ends with group count 二/三/四 when buffer non-empty).
        if buf and (_LONGKAN_CLOSE.match(gloss) or _LONGKAN_COUNT.search(gloss)):
            if is_cjk(e.char):
                for b_entry, b_rel in buf:
                    lnk = _make_link(b_entry, e.char, b_rel, "longkan-forward-run", stats=stats)
                    if lnk:
                        links.append(lnk)
                last_anchor = e.char
            buf.clear()
            continue

        # Buffer opening/continuing a forward variant run (`俗。`, `三俗`, `或作。`, etc.).
        if _LONGKAN_FORWARD.match(gloss) and len(clean) <= 6:
            buf.append((e, _classify_backward_relation(clean)))
            if len(buf) > 8:
                buf.clear()
            continue

        # Unrelated entry breaks any open forward buffer.
        buf.clear()

        exp = _explicit_target(gloss)
        if exp:
            rel, tgt = exp
            lnk = _make_link(e, tgt, rel, "explicit-gloss", stats=stats)
            if lnk:
                links.append(lnk)
            continue

        if last_anchor and _LONGKAN_BACKWARD.match(gloss):
            lnk = _make_link(e, last_anchor, _classify_backward_relation(clean), "longkan-backward-gloss", stats=stats)
            if lnk:
                links.append(lnk)
            continue

        if is_cjk(e.char):
            last_anchor = e.char

        if _has_ambiguous_cue(gloss):
            prev_ch = entries[idx - 1].char if idx > 0 else ""
            next_ch = entries[idx + 1].char if idx + 1 < len(entries) else ""
            ambiguous.append(AmbiguousEntry(e.source, e.entry_id, e.char, prev_ch, next_ch, e.run_chars, e.gloss, "longkan-cue"))
    return links, ambiguous


def extract_links(entries: list[DictEntry]) -> tuple[list[GraphemeLink], list[AmbiguousEntry], dict[str, int]]:
    """Extract deterministic `attested` grapheme links and queue ambiguous entries for optional LLM review."""
    stats: dict[str, int] = {
        "entries": len(entries),
        "links": 0,
        "already_same_grapheme": 0,
        "ambiguous": 0,
    }
    if not entries:
        return [], [], stats

    source = entries[0].source
    if source == "ganlu-zishu":
        links, ambiguous = _extract_ganlu(entries, stats)
        stats["links"] = len(links)
        stats["ambiguous"] = len(ambiguous)
        return links, ambiguous, stats
    if source == "longkan-shoujing":
        links, ambiguous = _extract_longkan(entries, stats)
        stats["links"] = len(links)
        stats["ambiguous"] = len(ambiguous)
        return links, ambiguous, stats
    if source == "kangxi-zidian":
        links, ambiguous = _extract_kangxi(entries, stats)
        stats["links"] = len(links)
        stats["ambiguous"] = len(ambiguous)
        return links, ambiguous, stats

    links: list[GraphemeLink] = []
    ambiguous: list[AmbiguousEntry] = []
    last_anchor: str | None = None
    last_section: str = ""

    for idx, e in enumerate(entries):
        if e.section != last_section:
            last_anchor = None
            last_section = e.section

        gloss = e.gloss.strip()
        clean = _clean_gloss(gloss)

        # 1. Multi-headword run in Kanripo rhyme/radical dictionaries (集韻, 類篇, 洪武正韻, etc.)
        if len(e.run_chars) > 1:
            if e.source in _NO_MULTI_RUN_SOURCES:
                continue
            if len(e.run_chars) > 6 or any(c in _RUN_HEADER_NOISE for c in e.run_chars):
                continue
            if _GANLU_PAIR.match(clean) and len(e.run_chars) == 2 and e.run_index == 0:
                if is_cjk(e.run_chars[1]):
                    rel = "vulgar" if "俗" in clean[:6] else "corrupt" if ("訛" in clean[:6] or "誤" in clean[:6]) else "variant"
                    lnk = _make_link(e, e.run_chars[1], rel, "inline-pair-forward", stats=stats)
                    if lnk:
                        links.append(lnk)
                continue
            if e.run_index == 0:
                if is_cjk(e.char):
                    last_anchor = e.char
                continue
            # Trailing headword in a multi-headword run (e.g. `恫痌恿(説文痛也一曰呻吟或作痌恿)`).
            lead = e.run_chars[0]
            # In 五音集韻, a 36-initial header (見溪羣疑...) can precede the true headword.
            if e.source == "wuyin-jiyun" and lead in _WUYIN_INITIALS and re.search(r"切|反", gloss[:10]):
                continue
            if is_cjk(lead) and lead not in _META_STOP and not _MEANING_SPLIT.search(clean):
                if any(cue in gloss for cue in _RUN_VARIANT_CUES):
                    rel = (
                        "vulgar" if ("俗作" in gloss or "俗字" in gloss)
                        else "corrupt" if "訛字" in gloss
                        else "ancient" if any(k in gloss for k in ("古作", "古文", "籀文", "篆文"))
                        else "variant"
                    )
                    lnk = _make_link(e, lead, rel, "multi-headword-run", stats=stats)
                    if lnk:
                        links.append(lnk)
                    continue
                ambiguous.append(AmbiguousEntry(e.source, e.entry_id, e.char, lead, "", e.run_chars, e.gloss, "multi-headword-no-cue"))
            continue

        # 2. Explicit target character named in the gloss (`同X`, `正作X`, `俗X字`, `X之俗字`, `古文X`)
        exp = _explicit_target(gloss)
        if exp:
            rel, tgt = exp
            lnk = _make_link(e, tgt, rel, "explicit-gloss", stats=stats)
            if lnk:
                links.append(lnk)
            continue

        # 3. Explicit backward reference (`上同`, `同上`, `古文`, `並古文`, `俗`, `訛`, etc.)
        if last_anchor and (_BACKWARD_PURE.match(clean) or (e.ref_hint == "上" and any(k in clean for k in ("上同", "同上", "亦同", "古文", "俗", "訛", "誤")))):
            rel = _classify_backward_relation(clean)
            lnk = _make_link(e, last_anchor, rel, "backward-gloss", stats=stats)
            if lnk:
                links.append(lnk)
            continue

        # 4. Otherwise this entry is a normal anchor headword; still queue if gloss has an unresolved variant cue.
        prev_ch = last_anchor or (entries[idx - 1].char if idx > 0 else "")
        next_ch = entries[idx + 1].char if idx + 1 < len(entries) else ""
        if is_cjk(e.char):
            last_anchor = e.char

        if e.ref_hint == "上" or _has_ambiguous_cue(gloss):
            ambiguous.append(AmbiguousEntry(e.source, e.entry_id, e.char, prev_ch, next_ch, e.run_chars, e.gloss, "ambiguous-cue"))

    stats["links"] = len(links)
    stats["ambiguous"] = len(ambiguous)
    return links, ambiguous, stats


# ---------------------------------------------------------------------------
# Optional LLM classifier hook (pluggable runner or pre-computed JSONL)
# ---------------------------------------------------------------------------

def decisions_to_links(
    ambiguous: list[AmbiguousEntry],
    decisions: list[LLMDecision],
    *,
    min_confidence: float = 0.7,
) -> list[GraphemeLink]:
    """Validate LLM decisions and convert accepted ones into `derived` `GraphemeLink` records."""
    by_key = {(a.source, a.entry_id): a for a in ambiguous}
    out: list[GraphemeLink] = []
    for d in decisions:
        if not d.target_char or d.confidence < min_confidence:
            continue
        item = by_key.get((d.source, d.entry_id))
        if item is None:
            continue
        entry = DictEntry(source=item.source, entry_id=item.entry_id, char=item.char, gloss=item.gloss)
        lnk = _make_link(
            entry,
            d.target_char,
            d.relation or "variant",
            d.reason or "llm-classified",
            tier="derived",
            confidence=round(float(d.confidence), 3),
            method="dict-gloss-llm",
        )
        if lnk:
            out.append(lnk)
    return out


def classify_ambiguous(
    ambiguous: list[AmbiguousEntry],
    runner: LLMRunner,
    *,
    min_confidence: float = 0.7,
) -> list[GraphemeLink]:
    """Run an injected LLM classifier over `ambiguous` entries and return validated `derived` links."""
    if not ambiguous:
        return []
    return decisions_to_links(ambiguous, runner(ambiguous), min_confidence=min_confidence)


def load_llm_decisions(path: Path) -> list[LLMDecision]:
    """Read pre-computed LLM decisions from a JSONL file (`{source, entry_id, target_char, relation, confidence, reason}`)."""
    out: list[LLMDecision] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        row = json.loads(line)
        out.append(LLMDecision(
            source=str(row["source"]),
            entry_id=str(row["entry_id"]),
            target_char=row.get("target_char"),
            relation=str(row.get("relation") or "variant"),
            confidence=float(row.get("confidence", 0.7)),
            reason=str(row.get("reason") or ""),
        ))
    return out


def subprocess_llm_runner(cmd: list[str]) -> LLMRunner:
    """Build an `LLMRunner` that pipes `AmbiguousEntry` JSONL on stdin to `cmd` and parses `LLMDecision` JSONL from stdout."""
    def _run(items: list[AmbiguousEntry]) -> list[LLMDecision]:
        payload = "\n".join(json.dumps(asdict(it), ensure_ascii=False) for it in items) + "\n"
        proc = subprocess.run(cmd, input=payload, text=True, capture_output=True, check=True)
        out: list[LLMDecision] = []
        for line in proc.stdout.splitlines():
            line = line.strip()
            if not line:
                continue
            row = json.loads(line)
            out.append(LLMDecision(
                source=str(row["source"]),
                entry_id=str(row["entry_id"]),
                target_char=row.get("target_char"),
                relation=str(row.get("relation") or "variant"),
                confidence=float(row.get("confidence", 0.7)),
                reason=str(row.get("reason") or ""),
            ))
        return out
    return _run


# ---------------------------------------------------------------------------
# Default cached-dictionary registry
# ---------------------------------------------------------------------------

def discover_sources(cache: Path) -> dict[str, Callable[[], list[DictEntry]]]:
    """Return `{source_id: reader_fn}` for every dictionary whose cached text exists under `cache`."""
    found: dict[str, Callable[[], list[DictEntry]]] = {}

    gy = cache / "tshet-uinh-data"
    if (gy / "韻書" / "廣韻.csv").exists():
        found["guangyun-zecuntang"] = lambda p=gy: read_guangyun(p)
    if (gy / "韻書" / "王三.csv").exists():
        found["qieyun-wangsan"] = lambda p=gy: read_wangsan(p)

    syp = cache / "hdic" / "SYP.tsv"
    if syp.exists():
        found["daguangyi-yupian"] = lambda p=syp: read_syp(p)

    qq_root = cache / "qingque-data"
    if qq_root.exists():
        lk_csvs = sorted(qq_root.rglob("龙龛手镜.csv"))
        if lk_csvs:
            found["longkan-shoujing"] = lambda p=lk_csvs[-1]: read_table_reader("longkan-shoujing", p, longkan, "宋本（国图）")
        yp_csvs = sorted(qq_root.rglob("新修玉篇.csv"))
        if yp_csvs:
            found["xinxiu-yupian"] = lambda p=yp_csvs[-1]: read_table_reader("xinxiu-yupian", p, yupian, "金刻本")

    ph = cache / "pianhai-index" / "headwords.csv"
    if ph.exists():
        found["pianhai"] = lambda p=ph: read_pianhai(p)

    kanripo_map = {
        "ganlu-zishu": "KR1j0023",
        "wujing-wenzi": "KR1j0024",
        "jiujing-ziyang": "KR1j0025",
        "peixi": "KR1j0027",
        "guwen-sishengyun": "KR1j0028",
        "leipian": "KR1j0029",
        "jiyun": "KR1j0057",
        "wuyin-jiyun": "KR1j0064",
        "yunhui": "KR1j0065",
        "hongwu-zhengyun": "KR1j0068",
    }
    for source_id, kr_id in kanripo_map.items():
        kr_dir = cache / "kanripo" / kr_id
        if kr_dir.exists():
            found[source_id] = lambda s=source_id, d=kr_dir: read_kanripo(s, d)

    kx_dir = cache / "kanripo" / "KR1j0048"
    unihan_dir = cache / "ucd" / "unihan"
    if kx_dir.exists() and (unihan_dir / "Unihan_DictionaryIndices.txt").exists():
        found["kangxi-zidian"] = lambda kd=kx_dir, ud=unihan_dir: read_kangxi(kd, ud)

    return found
