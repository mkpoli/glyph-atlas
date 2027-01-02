"""Write the catalogue that files published crops under another character, from their published records.

    python3 scripts/atlas3/relabel.py <relabels.json> <catalogue.sqlite>
    python3 scripts/atlas3/relabel.py --refold <catalogue.sqlite>
    python3 scripts/atlas3/publish.py <catalogue.sqlite> --dry-run
    python3 scripts/atlas3/publish.py <catalogue.sqlite>

`relabels.json` is a list of `{"id", "label", "other"}`: a crop's text id, the character it is filed
under and the one it goes to. That may be an ideographic description of a character Unicode lacks: one
the site does not hold yet becomes a character of its own, in the one spelling the site gives it, when the catalogue is published. Each crop is written as the `units` row its entry and its row in
out/atlas.sqlite make, under the new character and one revision on. The runs holding it are written under its new character and family (`unit_ngrams`),
with the crops that start them listed as they stand. Nothing is cut again, so a page need not be
exported for the few of its crops a relabel touches. A corpus glyph no review has touched is written as its
`corpus_units` row under the new character, its record where it is: the publisher moves such a glyph to the
character its source names. One a review has touched is left out, and listed.

A crop is left out, and listed, when the site holds it under another character than `label`, no longer
pending or in a style a reviewer gave it, when the site does not hold the new character, or when the new
character is neither Han nor kana nor, for a mark of no script, of the old one's Unicode category (〳 to 〱, both Lm). Its script,
category and 字母 are the new character's; outside Han and kana the crop keeps its category. The catalogue names the revision of each
crop and page it was made from (`based_on`), and the publisher refuses it once one of them has moved on.
The relabel goes to the crop's store as well, or its next export leaves the crop behind the site's
revision. A run started by a crop in a reviewer's style is left as it is, and listed. A くの字点 cut as its two halves (〳〵, 〴〵)
and moved as two crops is one mark in the runs: the runs about it pass over the lower half, which the catalogue names in
`runless`, so the publisher drops the runs it started; where a line's boxes stand out of its text's order the
two halves count as one mark in either order. `--refold` moves no crop and writes again every run whose graphemes
still spell such a half: a crop with no character by its label folded, one a review filed elsewhere by that
character. Every file but the catalogue is only read here.
"""
import argparse
import gzip
import json
import sqlite3
import sys
import unicodedata
from pathlib import Path

import static_runs
from build import OUT, PAGE
from publish import SUSPECT, graphemes_of, logical_sql

from glyph_atlas import production, refs
from glyph_atlas.field_locks import (
    Field,
    default_stage_version,
    field_writable_sql,
    write_catalogue_provenance,
)
from glyph_atlas.ngrams import fold as ngrams_fold
from glyph_atlas.representation import described, is_sequence, typed
from glyph_atlas.review.atlas import script_of_identity
from glyph_atlas.schema import Script

COLUMNS = ("id", "origin", "character", "family", "visual_group", "production", "category", "state", "revision",
           "quiz", "document", "style", "data")
BASED = ("id", "revision", "page_rev")
CORPUS = ("id", "document", "character", "family", "visual_group", "production", "style", "label", "object", "offset", "size")
RUNS = ("size", "graphemes", "text", "hand_order", "first", "second", "third", "document", "vertical")
# The category of a crop filed under a character of each script, as an export gives it.
CATEGORIES = {Script.HAN: "kanji", Script.HIRAGANA: "kana", Script.KATAKANA: "kana", Script.HENTAIGANA: "kana"}


def script_of(character):
    """The script of a character, that of its base whatever marks it carries (ツ゚), a description read in its one spelling."""
    return Script(script_of_identity(spelling(character) or character))


_PAGE_BUNDLE_CACHE: dict[tuple[int, int], dict[int, dict]] = {}


def entry_of(atlas, cid):
    """A crop's entry in its page's published bundle."""
    pid = cid // PAGE
    (rev,) = atlas.execute("SELECT rev FROM pages WHERE id=?", (pid,)).fetchone()
    key = (pid, rev)
    by_slot = _PAGE_BUNDLE_CACHE.get(key)
    if by_slot is None:
        body = json.loads(gzip.decompress((OUT / "pages" / f"{pid}-{rev}.json.gz").read_bytes()))
        by_slot = {e["slot"]: e for e in body["crops"]}
        _PAGE_BUNDLE_CACHE[key] = by_slot
    return by_slot[cid % PAGE]


def crop_of(atlas, cid):
    """A crop's row in the local copy with the names its codes stand for, or None."""
    return atlas.execute(
        f"""SELECT c.*, {logical_sql(atlas)} AS logical, p.rev AS page_rev, g.text AS character, h.text AS family_text, b.key AS document, p.key AS page_key,
        (SELECT key FROM productions WHERE id=c.production) AS production_key,
        (SELECT key FROM codes WHERE field='visual_group' AND code=c.visual_group) AS visual_key,
        (SELECT key FROM codes WHERE field='category' AND code=c.category) AS category_key,
        (SELECT key FROM codes WHERE field='state' AND code=c.state) AS state_key,
        (SELECT key FROM codes WHERE field='style' AND code=c.style) AS style_key
        FROM crops c LEFT JOIN graphemes g ON g.id=c.char LEFT JOIN graphemes h ON h.id=c.family
        JOIN books b ON b.id=c.book JOIN pages p ON p.id=c.id/{PAGE} WHERE c.id=?""", (cid,)).fetchone()


def unit(atlas, text, crop, to=None):
    """A crop's `units` row as published, or with `to` (character, family) filed under that."""
    entry = {k: v for k, v in entry_of(atlas, crop["id"]).items() if k not in ("slot", "image_place", "context_image_place")}
    # A crop on no page stands on its book's: the publisher makes that page's key itself.
    page = {} if crop["page_key"] == f"book:{crop['document']}" else {"page_id": crop["page_key"]}
    # A suspect mark is of the label it was judged under.
    data = {**entry, **page, "suspect": not to and bool(crop["flags"] & SUSPECT)}
    category = crop["category_key"]
    prod_key = crop["production_key"]
    if prod_key == "unknown":
        doc_key = crop["document"]
        source_refs = {"honkoku-data": doc_key.removeprefix("hl:")} if doc_key.startswith("hl:") else {}
        prod_info = production.production_info({"id": doc_key, "source_refs": source_refs})
        if prod_info["production"] != "unknown":
            prod_key = prod_info["production"]
            data = {
                **data,
                "production": prod_key,
                "production_label": prod_info["production_label"],
                "production_evidence": prod_info["production_evidence"],
            }
    if to:
        script, jibo = script_of(to[0]), refs.jibo_of_unit(" ".join(refs.to_code_points(to[0])))
        data = {**{k: v for k, v in data.items() if k != "jibo"}, "label": to[0], "script": str(script), **({"jibo": jibo} if jibo else {})}
        # An iteration mark (踊り字) takes the category of its script.
        category = refs.ITERATION_MARK_CATEGORIES.get(to[0][0], CATEGORIES.get(script, category))
    character, family = to or (crop["character"], crop["family_text"])
    return (text, "local", character, family, None if to else crop["visual_key"], prod_key, category,
            crop["state_key"] or "pending", crop["logical"] + bool(to), crop["quiz"], crop["document"], crop["style_key"],
            json.dumps(data, ensure_ascii=False, separators=(",", ":")))


def mark_to_mark(expected, other):
    """Whether a crop moves between two characters of no script of their own and one Unicode category (〳 to 〱, both Lm)."""
    return (bool(expected) and len(expected) == len(other) == 1 and script_of(expected) == script_of(other) == Script.UNKNOWN
            and unicodedata.category(expected) == unicodedata.category(other))


def corpus_row(atlas, text, crop, to=None):
    """A corpus glyph's `corpus_units` row as its source names it, or with `to` (character, family) filed under that.
    A glyph a form decision holds names the character the decision is withdrawn to (`form_bases`)."""
    entry = entry_of(atlas, crop["id"])
    base = atlas.execute("SELECT g.text FROM form_bases b JOIN graphemes g ON g.id=b.char WHERE b.crop=?", (crop["id"],)).fetchone()
    character, family = to or (base[0] if base else crop["character"], crop["family_text"])
    return (text, crop["document"], character, family, None if to else crop["visual_key"], crop["production_key"],
            crop["style_key"], entry.get("label"), *entry["record_place"])


def styled(atlas, cid):
    """Whether a reviewer set a crop's style, which its row then holds in place of the published one."""
    if (atlas.execute("SELECT 1 FROM sqlite_master WHERE name='crop_field_locks'").fetchone() is not None
            and atlas.execute("SELECT 1 FROM crop_field_locks WHERE crop=? AND field=?", (cid, int(Field.STYLE))).fetchone() is not None):
        return True
    return (atlas.execute("SELECT 1 FROM sqlite_master WHERE name='reviewer_styles'").fetchone() is not None
            and atlas.execute("SELECT 1 FROM reviewer_styles WHERE crop=?", (cid,)).fetchone() is not None)


def grapheme_writable(atlas, cid):
    """Whether an automated relabel may update `cid`'s grapheme (no grapheme lock or standing issue)."""
    if atlas.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='crop_field_locks'").fetchone() is None:
        return True
    row = atlas.execute(
        f"SELECT {field_writable_sql('c', Field.GRAPHEME)} FROM crops c WHERE c.id=?",
        (cid,),
    ).fetchone()
    return bool(row and row[0])


def spelling(text):
    """The one spelling the site gives the description `text`, None for anything else."""
    if not text or not is_sequence(text):
        return None
    try:
        spelt = typed(text).value
    except (ValueError, RecursionError):
        return None
    return spelt if described(spelt) else None


def spellings(atlas):
    """The text the site holds for each description, by its one spelling: that spelling itself where a
    character has it, else the first an older publish wrote."""
    found = {}
    for (text,) in atlas.execute("SELECT text FROM graphemes WHERE length(text)>1 ORDER BY id"):
        spelt = spelling(text)
        if spelt is not None and (text == spelt or spelt not in found):
            found[spelt] = text
    return found


def units(relabels, mirror, atlas, *, force_override_human=False):
    """The relabelled `units` and `corpus_units` rows, each crop's new character and family by its number, and the
    crops left out."""
    rows, corpus, moved, left = [], [], {}, {}
    written = None
    for item in relabels:
        text, expected, other = item["id"], item["label"] or None, item["other"]
        found = mirror.execute("SELECT id FROM ids WHERE text=?", (text,)).fetchone()
        crop = found and crop_of(atlas, found[0])
        held = "SELECT g.text, h.text FROM graphemes g JOIN graphemes h ON h.id=coalesce(g.head, g.id) WHERE g.text=?"
        to = atlas.execute(held, (other,)).fetchone()
        if to is None and (spelt := spelling(other)) is not None:
            written = spellings(atlas) if written is None else written
            to = atlas.execute(held, (written.get(spelt, spelt),)).fetchone() or (spelt, spelt)
        if crop and crop["character"] != expected and spelling(expected) is not None and spelling(crop["character"]) == spelling(expected):
            expected = crop["character"]
        if not crop or crop["kind"] not in (0, 1):
            left[text] = "not a crop or corpus glyph on the site"
        elif (crop["character"] or None) != expected:
            left[text] = f"filed under {crop['character']}"
        elif expected == other or to and to[0] == expected:
            left[text] = f"is filed under {expected}"
        elif not force_override_human and (crop["state_key"] or "pending") != "pending":
            left[text] = f"is {crop['state_key']}"
        elif to is None:
            left[text] = f"the site holds no {other}"
        elif script_of(to[0]) not in CATEGORIES and not mark_to_mark(expected, to[0]):
            left[text] = f"{other} is neither Han nor kana nor of {expected}'s Unicode category"
        elif not force_override_human and not grapheme_writable(atlas, crop["id"]):
            left[text] = "grapheme is human-verified or flagged"
        elif styled(atlas, crop["id"]):
            left[text] = "has a reviewer's style"
        elif not force_override_human and crop["kind"] == 1 and crop["logical"]:
            left[text] = "a corpus glyph a review has touched"
        elif crop["kind"] == 1:
            corpus.append(corpus_row(atlas, text, crop, tuple(to)))
            moved[crop["id"]] = tuple(to)
        else:
            rows.append(unit(atlas, text, crop, tuple(to)))
            moved[crop["id"]] = tuple(to)
    return rows, corpus, moved, left


def ngrams(moved, mirror, atlas, runs):
    """Every run of each crop that starts a run holding a moved one, filed and written as moved, and those
    crops that are not themselves moved: the publisher rewrites the runs of the crops a catalogue holds."""
    cids = list(moved)
    firsts = sorted({r[0] for i in range(0, len(cids), 200) for marks in [",".join(map(str, cids[i:i + 200]))] for r in runs.execute(
        f"SELECT first FROM runs WHERE first IN ({marks}) OR second IN ({marks}) OR third IN ({marks})")})
    text_of = {}

    def name(cid):
        if cid is not None and cid not in text_of:
            (text_of[cid],) = mirror.execute("SELECT text FROM ids WHERE id=?", (cid,)).fetchone()
        return text_of.get(cid)
    out = []
    for first in firsts:
        for r in runs.execute("SELECT * FROM labelled_runs WHERE first=?", (first,)):
            members = [m for m in (r["first"], r["second"], r["third"]) if m is not None]
            heads, written = graphemes_of(r["graphemes"]), graphemes_of(r["text"]) if r["text"] else None
            if any(len(parts) != len(members) for parts in (heads, written) if parts):
                # Reconstruct run text from moved / live crop labels when an earlier unlabelled member made the stored run short.
                rebuilt_written, rebuilt_heads = [], []
                for member in members:
                    if member in moved:
                        rebuilt_written.append(moved[member][0])
                        rebuilt_heads.append(moved[member][1])
                    else:
                        row = atlas.execute(
                            "SELECT g.text, h.text FROM crops c JOIN graphemes g ON g.id=c.char "
                            "JOIN graphemes h ON h.id=coalesce(g.head, g.id) WHERE c.id=?",
                            (member,),
                        ).fetchone()
                        if not row or not row[0]:
                            rebuilt_written = []
                            break
                        rebuilt_written.append(row[0])
                        rebuilt_heads.append(row[1])
                if len(rebuilt_written) != len(members):
                    continue
                written, heads = rebuilt_written, rebuilt_heads
            else:
                for i, member in enumerate(members):
                    if member in moved:
                        if written:
                            written[i] = moved[member][0]
                        if heads:
                            heads[i] = moved[member][1]
            (book,) = atlas.execute("SELECT key FROM books WHERE id=?", (r["book"],)).fetchone()
            out.append((r["size"], "".join(heads), "".join(written) if written else None, r["hand"], name(first), name(r["second"]),
                        name(r["third"]), book, 1))
    return out, [(name(first), first) for first in firsts if first not in moved]


# The halves of a くの字点 written as two characters: an upper half (〳, or 〴 voiced) and the lower half both share.
UPPER, LOWER = frozenset("〳〴"), "〵"


def halves(moved, was, runs, reversed=False):
    """The くの字点 cut as two crops that stand side by side in a run, the lower half a moved one: (kept, passed,
    run) for each, the lower half passed over after its upper half. With `reversed` (a refold), on a line whose
    boxes stand out of the text's order the lower half can come first: compatible halves are paired in line order,
    and when the lower half comes first the upper half is passed over and the lower half is filed as the whole
    mark, voiced when the upper half is (〴). `moved` gives that half the mark's grapheme."""
    pairs, taken = [], set()

    def before(cid):
        return runs.execute("SELECT * FROM runs WHERE size=2 AND second=?", (cid,)).fetchone()

    if not reversed:
        for lower in sorted(c for c in moved if was.get(c) == LOWER):
            if (run := before(lower)) and was.get(run["first"]) in UPPER and run["first"] not in taken:
                pairs.append((run["first"], lower, run))
                taken |= {run["first"], lower}
        return pairs

    def after(cid):
        return runs.execute("SELECT * FROM runs WHERE size=2 AND first=?", (cid,)).fetchone()

    half_cids = {c for c in moved if was.get(c) in UPPER or was.get(c) == LOWER}
    heads = [c for c in sorted(half_cids) if not ((prev := before(c)) and prev["first"] in half_cids)]
    for at in heads:
        while at in half_cids and at not in taken:
            taken.add(at)
            run = after(at)
            nxt = run["second"] if run else None
            if nxt in half_cids and nxt not in taken and (
                (was[at] in UPPER and was[nxt] == LOWER)
                or (was[at] == LOWER and was[nxt] in UPPER)
            ):
                taken.add(nxt)
                pairs.append((at, nxt, run))
                if was[at] == LOWER:
                    moved[at] = (moved[at][0], refs.fold_kunoji(was[nxt] + LOWER))
                nxt_run = after(nxt)
                at = nxt_run["second"] if nxt_run else None
            else:
                at = nxt
    return pairs


def over_halves(listed, pairs, moved, mirror, atlas, runs):
    """`listed` with the runs about each pair of `halves` read as one mark, every passed half (the second of its
    pair in the run) passed over as `ngrams.adjacent_ngrams` indexes them, and the crops that start no run then."""
    def name(cid):
        return cid and mirror.execute("SELECT text FROM ids WHERE id=?", (cid,)).fetchone()[0]

    def filed(cid):
        if cid in moved:
            return moved[cid]
        row = atlas.execute("SELECT g.text, h.text FROM crops c LEFT JOIN graphemes g ON g.id=c.char "
                            "LEFT JOIN graphemes h ON h.id=coalesce(g.head, g.id) WHERE c.id=?", (cid,)).fetchone()
        if row and row[0]:
            return row[0], row[1]
        # A glyph with no character stands in its runs by its label.
        label = entry_of(atlas, cid).get("label")
        return (label, ngrams_fold(label)) if label else None

    def step(cid, column):
        other = "first" if column == "second" else "second"
        row = runs.execute(f"SELECT {column} FROM runs WHERE size=2 AND {other}=?", (cid,)).fetchone()
        return row and row[0]
    passed = {p for _, p, _ in pairs}
    added, gone, runless = {}, set(), []
    for kept, half, pair in pairs:
        (book,) = atlas.execute("SELECT key FROM books WHERE id=?", (pair["book"],)).fetchone()
        prior = step(kept, "first")
        while prior in passed:
            prior = step(prior, "first")
        line, at = [prior, kept], half
        while len(line) < 4 and (at := step(at, "second")):
            if at not in passed:
                line.append(at)
        line += [None] * (4 - len(line))
        for start in (0, 1):
            if line[start] is None:
                continue
            gone.add(name(line[start]))
            for size in (2, 3):
                members = line[start:start + size]
                if None in members or not all(chars := [filed(c) for c in members]):
                    break
                added[(name(line[start]), size)] = (size, "".join(c[1] for c in chars), "".join(c[0] for c in chars), pair["hand"],
                                                    *[name(c) for c in members], *([None] * (3 - size)), book, 1)
            if not any(key[0] == name(line[start]) for key in added):
                # A kept half that ends its line starts no run once the other half is passed over.
                runless.append(name(line[start]))
        gone.add(name(half))
        runless.append(name(half))
    starting = {first for first, _ in added}
    return [r for r in listed if r[4] not in gone] + list(added.values()), [r for r in runless if r not in starting]


def refolded(atlas, runs):
    """The crops a run's graphemes spell with a half of a くの字点, each as `moved` and `was` give it: a crop with a
    character under that character's head, one with none under its label with the half folded (〳〵 to 〱, 〴 to 〲),
    and `was` its character, else its label, by which `halves` finds a mark cut in two."""
    moved, was = {}, {}
    for run in runs.execute("SELECT first, second, third, graphemes FROM runs WHERE graphemes GLOB '*[〳〴〵]*'"):
        members = [c for c in (run["first"], run["second"], run["third"]) if c is not None]
        for cid, part in zip(members, graphemes_of(run["graphemes"])):
            if cid in moved or part not in refs.KUNOJI_HALVES:
                continue
            row = atlas.execute("SELECT g.text, h.text FROM crops c LEFT JOIN graphemes g ON g.id=c.char "
                                "LEFT JOIN graphemes h ON h.id=coalesce(g.head, g.id) WHERE c.id=?", (cid,)).fetchone()
            if row and row[0]:
                moved[cid], was[cid] = (row[0], refs.fold_kunoji(row[1])), row[0]
            else:
                label = entry_of(atlas, cid).get("label") or part
                moved[cid], was[cid] = (label, refs.fold_kunoji(label)), label
    return moved, was


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("relabels", type=Path, nargs="?")
    parser.add_argument("output", type=Path)
    parser.add_argument("--refold", action="store_true",
                        help="move no crop: write again every run whose graphemes hold a half of a くの字点 (〳〴〵)")
    parser.add_argument("--ocr-version", default=None,
                        help="optional OCR/relabel provenance version stamped in the catalogue")
    parser.add_argument("--force-override-human", action="store_true",
                        help="include crops whose grapheme is human-verified or flagged")
    args = parser.parse_args()
    if (args.relabels is None) != args.refold:
        parser.error("give either relabels.json or --refold")
    if args.output.exists():
        sys.exit(f"{args.output} exists; a relabel is written into a new file")
    mirror, atlas, runs = (sqlite3.connect(f"file:{OUT / name}?mode=ro", uri=True)
                           for name in ("mirror.sqlite", "atlas.sqlite", "atlas-runs.sqlite"))
    atlas.row_factory = runs.row_factory = sqlite3.Row
    overlay = static_runs.current(OUT)
    if overlay and overlay.exists():
        static_runs.attach(runs, overlay)
        runs.execute("CREATE TEMP VIEW runs AS SELECT * FROM effective_runs")
        runs.execute("CREATE TEMP VIEW labelled_runs AS SELECT * FROM effective_forms")
    else:
        runs.execute("CREATE TEMP VIEW labelled_runs AS SELECT r.*, t.text FROM main.runs r LEFT JOIN run_text t USING(first,size)")
    if args.refold:
        rows, corpus, left = [], [], {}
        moved, was = refolded(atlas, runs)
    else:
        raw = json.loads(args.relabels.read_text(encoding="utf-8"))
        rows, corpus, moved, left = units(
            raw, mirror, atlas,
            force_override_human=args.force_override_human,
        )
        was = {found[0]: item["label"] for item in raw
               if (found := mirror.execute("SELECT id FROM ids WHERE text=?", (item["id"],)).fetchone())}
    pairs = halves(moved, was, runs, reversed=args.refold)
    listed, starts = ngrams(moved, mirror, atlas, runs)
    listed, runless = over_halves(listed, pairs, moved, mirror, atlas, runs)
    if args.refold:
        # No crop moves, so every crop whose runs are written again is listed as it stands.
        cids = {cid for _, cid in starts} | set(moved)
        starts = [(mirror.execute("SELECT text FROM ids WHERE id=?", (cid,)).fetchone()[0], cid) for cid in sorted(cids)]
    # A crop in a reviewer's style is listed nowhere, so the runs it starts keep their text until an export publishes them.
    late = {text for text, first in starts if styled(atlas, first)}
    listed = [r for r in listed if r[4] not in late]
    runless = [t for t in runless if t not in late]
    starting = [(text, crop) for text, first in starts if text not in late and (crop := crop_of(atlas, first))]
    kept = [unit(atlas, text, crop) for text, crop in starting if crop["kind"] == 0]
    corpus += [corpus_row(atlas, text, crop) for text, crop in starting if crop["kind"] == 1]
    based = []
    for text in [r[0] for r in rows + kept + corpus]:
        crop = crop_of(atlas, mirror.execute("SELECT id FROM ids WHERE text=?", (text,)).fetchone()[0])
        based.append((text, crop["revision"], crop["page_rev"]))
    db = sqlite3.connect(args.output)
    db.execute(f"CREATE TABLE units({','.join(COLUMNS)})")
    db.execute(f"CREATE TABLE based_on({','.join(BASED)})")
    db.executemany(f"INSERT INTO based_on VALUES({','.join('?' * len(BASED))})", based)
    db.execute(f"CREATE TABLE unit_ngrams({','.join(RUNS)})")
    db.executemany(f"INSERT INTO units VALUES({','.join('?' * len(COLUMNS))})", rows + kept)
    if corpus:
        db.execute(f"CREATE TABLE corpus_units({','.join(CORPUS)})")
        db.executemany(f"INSERT INTO corpus_units VALUES({','.join('?' * len(CORPUS))})", corpus)
    db.executemany(f"INSERT INTO unit_ngrams VALUES({','.join('?' * len(RUNS))})", listed)
    if runless:
        db.execute("CREATE TABLE runless(id)")
        db.executemany("INSERT INTO runless VALUES(?)", [(t,) for t in runless])
    if not args.refold:
        stamp = default_stage_version(
            "ocr",
            tool="relabel",
            version=args.ocr_version,
            recipe={"force_override_human": args.force_override_human},
            source="scripts/atlas3/relabel.py",
        )
        write_catalogue_provenance(db, [stamp])
    elif args.ocr_version:
        write_catalogue_provenance(db, [default_stage_version("ocr", tool="relabel", version=args.ocr_version, source="scripts/atlas3/relabel.py")])
    db.commit()
    done = f"{len(moved)} crops whose runs spelt a half" if args.refold else f"{len(moved)} crops relabelled"
    print(f"{done} ({len(corpus)} corpus rows), {len(kept)} listed as they are for their runs, {len(listed)} runs, {len(runless)} halves of a くの字点 that start no run -> {args.output}", flush=True)
    for text in sorted(late):
        print(f"runs left as they are: {text} starts them and has a reviewer's style", flush=True)
    for text, why in sorted(left.items()):
        print(f"left out: {text}: {why}", flush=True)


if __name__ == "__main__":
    main()
