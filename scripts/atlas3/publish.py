"""Publish a catalogue in today's export format into the new layout (decision record 0005).

    python3 publish.py <catalogue.sqlite> [--dry-run]
    python3 publish.py [<catalogue.sqlite>] --replacements [--dry-run]

The catalogue is what export_cloudflare.py / export_cloudflare_corpus.py write: `units`, and when
present `corpus_units`, `media`, `unit_ngrams`, `runless`, `pages`, `document_dating`, `unit_redirects`, `based_on`. A `media` table also adds its
images to the image key map (`media_map.py`).

- Ids come from out/mirror.sqlite. A new text id gets a page and slot once; the allocation and a
  record of the pending publish are saved in one transaction before anything is sent.
- Only what differs from the local copy (out/atlas.sqlite, out/atlas-runs.sqlite) is sent, and a
  field the catalogue does not carry keeps its published value. Review-owned columns change only
  when the catalogue's revision is at least the published one, and in D1 only while the crop's
  revision is unchanged; the outcome is read back.
- A known crop with another box or image on its own page is re-cut: same id, its cut moves on.
- A publish that would move a known crop to another page, or add or re-cut a box overlapping another
  crop on its page (IoU >= 0.5), is refused with a report: those need the slot matcher. A box a
  reviewer redrew on the site (`box_pending`) names its crop by itself and is published as it is.
- Order: page bundles to R2, then the rows to glyph-atlas-v3 in parts that never split a page (its
  crops and its revision go together), then the runs to glyph-atlas-v3-runs. Each part counts as
  applied when its stamp is in that database's `imports`, and is then replayed on the local copy.
- A publish stopped after allocating is finished by the next run before anything else.
- A crop the catalogue carries with `origin='withdrawn'` (a document taken off the site,
  `withdraw.py`; such a catalogue holds nothing else) is first deleted in glyph-atlas-v3 under its
  revision guard and read back. Only a crop D1 no longer holds is retired, its bundle entry keeping
  only its id and cut, its images leaving the image key map unless another entry names them, and a
  retired entry naming it as its replacement names the next live crop on its redirect chain. A crop
  reviewed on the site since stays as it is, and the publish ends by listing it as refused.
- A catalogue's `corpus_flags` (id, character, finding, realigned, transcribed), as `flags.py` writes
  it, sends each named corpus glyph to the Flagged view as the Worker's admin flag does: its finding
  in `corpus_flags`, its first row in `corpus_rows`, and a `flag` event under a submission of the
  actor `publish` (one submission per finding), which moves its state to `flagged` one revision on,
  its review overlay and tally. Each glyph is judged on D1's row: one anything was written about
  already (a `corpus_rows` row), a collected crop, one whose character is no longer the one the
  finding was made against, or one this site may not show is left as it is. In D1 each flag waits on
  the crop's revision, character, kind and quiz and on no `corpus_rows` row, and a submission keeps
  only the glyphs D1 flagged under it; the outcome is read back into the local copy and
  `flags-outcome.json`, a glyph D1 refused counted as refused, not flagged.
- A catalogue's `crop_issues` (id, character, issue), as `issues.py` writes it, flags each named
  collected crop with its issue (a bad cut, a merge...): an event of kind `flag` under a submission of
  the actor `publish` (one submission per issue) moves it to `flagged` one revision on, with its review
  overlay and tally. Only a crop D1 shows unreviewed (pending or seen) under the named character is flagged, in D1 under its
  revision; the outcome is read back as the corpus flags' is, into `flags-outcome.json`.
- A catalogue's `book_styles` (document, style), as `styles.py` writes it, gives every collected crop
  and corpus glyph of each book that style, except one a review event gave a style of its own, and
  moves their tally cells; in D1 only while the crop's revision is unchanged. No bundle changes. The
  dry run counts the crop rows, index entries and tally cells it writes (`styles.json`), and the send
  needs `--approve-styles` naming that count of crops.
- A catalogue's `record_places` (id, object, offset, size, and the place it replaces), as `record_credits.py` or
  `pack_corpus_images.py` writes it, points each named corpus glyph at its record in that pack, which sits beside
  the catalogue for the publish to verify and upload (with an optional `media` table for newly packed images).
  Only the bundles, their pages' revisions, and any added media shards change.
- Every live crop published (`units`, `corpus_units`, and `record_places` whose packs sit beside the catalogue)
  must be proxyable and serve its `image` from `/atlas/media/`, never from an external URL; when media shards are
  checked, every referenced 64-hex `/atlas/media/` key must already be mapped or added by the catalogue's `media`.
- A standalone `crop_roles` catalogue (crop_roles.py) fills missing structural roles on collected crops
  after checking their page, box and cut. Archive records use `record_places`.
- A catalogue's `credits` (attribution, credit), as `credits.py` writes it, gives every published page
  and crop entry that carries the attribution the credit in its place, or none where it names no one.
  Only their bundles change, and the revisions of their pages.
- A catalogue whose `units` carry `visual` and `context` sets the published crops' model votes for
  their cut in the page objects `v3/votes/<build>/<page>.json.gz` (votes.py), uploaded once the D1
  parts naming their model codes have landed; a reading that is not ready, or a retirement, removes the
  crop's entry.
- A page's facts are the catalogue's (`pages`), with the pages before and after it in its book (`previous`,
  `next`) set here: for every book the catalogue carries a page of, the pages the site holds with facts once
  the publish lands, by page number. A page whose neighbours change is published again like any other
  change of its facts.
- A statement over STATEMENT_BYTES stops the publish before anything is allocated.
- A publish that sent something ends by publishing the answers (`answers.py`), so the counts follow it.

With `--replacements` the publish also reads `source-unit_redirects.sqlite` (the catalogue's own
`unit_redirects` win) and sets `replaced_by` on every retired bundle entry whose value differs from the
first live crop on its chain, catalogued or not; without a catalogue it does only that.

One publish runs at a time (a lock on out/mirror.lock).
"""
import argparse
import fcntl
import gzip
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
import unicodedata
from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta
from pathlib import Path

import claims
import media_map
import votes
from build import (
    ACTIVE_DECISION,
    CORPUS_PAGE,
    PAGE,
    WRITTEN,
    bundle_entry,
    char_text,
    horizontal,
    replacement,
    shuffle,
)
from pack_names import addressed
from pull import real
from run_answers import PREFIX as ANSWER_PREFIX
from run_answers import RUN_TEXT, Answers, pending, uploaded

from glyph_atlas import registry
from glyph_atlas.field_locks import (
    FIELD_NAMES,
    STAGE_RUN_COLUMNS,
    Field,
    cut_writable_sql,
    encode_lock_value,
    field_writable_sql,
    negative_verdict_sql,
    read_catalogue_provenance,
    register_pipeline_run,
    run_id_subquery,
    stamp_upsert_sql,
)

ROOT = Path(__file__).resolve().parents[2]
# Copies of the live tables and the build output live outside the repository.
HERE = Path(os.environ.get("ATLAS3_DIR", ROOT / "work/atlas-v3"))
OUT = HERE / "out"
CF = ROOT / "apps/cloudflare"
BUNX = shutil.which("bunx") or "bunx"
# The rclone remotes that reach the site's two stores (docs/file-storage.md). A file whose name never takes
# other contents goes to NEW_REMOTE; one replaced under its name stays in R2, which the site asks first.
# BOTH_REMOTE lists and deletes across the two.
R2_REMOTE = os.environ.get("ATLAS3_R2_REMOTE", "r2")
NEW_REMOTE = os.environ.get("ATLAS_NEW_REMOTE", "b2")
BOTH_REMOTE = os.environ.get("ATLAS_BOTH_REMOTE", "atlasfiles")
LASTING_PREFIXES = ("packs/", "v3/pages/", "v3/pub/")
BUCKET = "glyph-atlas"
BUNDLE_PREFIX = "v3/pages/"
CROP_COLS = ("id", "kind", "book", "char", "form", "cluster", "visual_group", "production", "category", "style",
             "state", "quiz", "year", "cut", "revision", "flags", "priority", "family", "shuffle", "bumps")
# Columns a review owns.
REVIEW_OWNED = ("char", "state", "style", "quiz", "kind", "flags")
# What a crop takes when it is new and the catalogue does not say.
DEFAULTS = {"form": None, "cluster": None, "category": None, "year": None, "cut": 0, "flags": 0, "priority": 1, "family": None,
            "bumps": 0}
SUSPECT = 1
# The mark states, the pending state and the event kind of a re-cut that clears a mark, as migrations
# 0003 and 0009 and the first build number them. The publication's own events name actor and
# submission 0.
MARK_STATES, PENDING, RECUT_KIND = (3, 4), 0, 7
# What a bundle entry keeps of each earlier cut: enough to show and cite its pixels.
CUT_FIELDS = ("box", "crop_box", "context_box", "image", "image_sha256", "image_size", "image_place",
              "context_image", "context_image_place")
# The facts of a page that name the pages before and after it in its book, which the page view links to.
LINKS = ("previous", "next")


def page_links(pages):
    """Each page's neighbours in its book, {key: (previous, next)}, from the book's pages as (key, page
    number) pairs: the pages by number, then by key, one with no number after every numbered one. The
    first page has no previous, the last no next."""
    ordered = sorted(pages, key=lambda page: (not isinstance(page[1], int), page[1] if isinstance(page[1], int) else 0, page[0]))
    keys = [None, *(key for key, _ in ordered), None]
    return {key: (keys[i], keys[i + 2]) for i, key in enumerate(keys[1:-1])}


def merged_cuts(*lists):
    """Earlier cuts by number, a later list's entry replacing an earlier one's, in cut order."""
    by = {c["cut"]: c for cuts in lists for c in cuts or []}
    return [by[k] for k in sorted(by)]


RUN_KEY = ("size", "graphemes", "hand", "shuffle", "first")
# D1 takes an imported file whole; parts stay under the size the publication scripts use.
PART_BYTES = 40 * 1024 ** 2
# D1 refuses a statement over 100 KB.
STATEMENT_BYTES = 90_000
# Crops one style statement names.
RESTYLE = 400
KEEP = object()
# The actor a publish writes its flags under, and the glyphs one submission names (FLAG_MAX in the Worker).
PUBLISHER, FLAG_MAX = "publish", 96
# The rows a flag writes about its crop, which the read-back takes from D1.
FLAG_TABLES = ("corpus_rows", "corpus_flags", "reviews", "events")


def take_keyed(atlas, database, table, ids_, mapped=None):
    """D1 id -> local id for rows of a table keyed by `key` (`actors`, `submissions`): a key the local copy
    holds keeps its id; one it lacks goes in under its own with the columns both hold, the columns in
    `mapped` through their map (a submission's actor)."""
    ids_ = sorted({i for i in ids_ if i is not None})
    if not ids_:
        return {}
    rows = query(database, f"SELECT * FROM {table} WHERE id IN ({','.join(map(str, ids_))})")
    keys = sorted({r["key"] for r in rows})
    local = dict(atlas.execute(f"SELECT key, id FROM {table} WHERE key IN ({','.join(lit(k) for k in keys)})")) if keys else {}
    cols = [c[1] for c in atlas.execute(f"PRAGMA table_info({table})") if c[1] != "id"]
    out = {}
    for r in rows:
        if r["key"] in local:
            out[r["id"]] = local[r["key"]]
        else:
            values = [mapped[c].get(r[c], r[c]) if mapped and c in mapped else r.get(c) for c in cols]
            cur = atlas.execute(f"INSERT INTO {table}({','.join(cols)}) VALUES({','.join('?' * len(cols))})", values)
            local[r["key"]] = out[r["id"]] = cur.lastrowid
    return out


def take_events(atlas, database, rows):
    """Insert D1's event rows into the local copy under the local copy's own ids, the actors and
    submissions they name mapped by key (those the local copy lacks go in first) and an undo's `reverses`
    moved to the event's new local id. D1 and the local copy number their rows separately, so a D1 id can
    be one the local copy gave another crop."""
    if not rows:
        return
    submissions = sorted({r["submission"] for r in rows})
    sub_actors = {r["id"]: r["actor"] for r in query(
        database, f"SELECT id, actor FROM submissions WHERE id IN ({','.join(map(str, submissions))})")} if submissions else {}
    actors = take_keyed(atlas, database, "actors", {r["actor"] for r in rows} | set(sub_actors.values()))
    subs = take_keyed(atlas, database, "submissions", submissions, {"actor": actors})
    cols = [c[1] for c in atlas.execute("PRAGMA table_info(events)") if c[1] != "id"]
    new_ids, reverses = {}, {}
    for r in sorted(rows, key=lambda row: row["id"]):
        values = [actors.get(r["actor"], r["actor"]) if c == "actor" else
                  subs.get(r["submission"], r["submission"]) if c == "submission" else
                  None if c == "reverses" else r.get(c) for c in cols]
        cur = atlas.execute(f"INSERT INTO events({','.join(cols)}) VALUES({','.join('?' * len(cols))})", values)
        new_ids[r["id"]] = cur.lastrowid
        if r.get("reverses") is not None:
            reverses[cur.lastrowid] = r["reverses"]
    for new, old in reverses.items():
        if old in new_ids:
            atlas.execute("UPDATE events SET reverses=? WHERE id=?", (new_ids[old], new))
# A crop facts load (crop_facts.py) names its run in `pending` with this prefix.
FACTS_RUN = "crop-facts/"
# A withdrawn crop's bundle entry: retired, with no record.
WITHDRAWN = {"withdrawn": True}
GONE = ("retired", "withdrawn")


MEDIA_KEY_RE = re.compile(r"^/atlas/media/([0-9a-f]{64})\.webp$")


def hosted_media_key(url):
    """The 64-hex media key of a hosted `/atlas/media/<key>.webp` URL, or None."""
    if not isinstance(url, str):
        return None
    match = MEDIA_KEY_RE.fullmatch(url)
    return match.group(1) if match else None


def validate_catalogue_images(src, catalogue_dir, tables, media_placed, published_place):
    """Validate hosted images and return the required pack lengths for crops, contexts and scans."""
    bad, unmapped, missing_packs = [], [], []
    linked = registry.linked_sources()
    needed = defaultdict(dict)
    ends = media_map.pack_ends(media_placed.values())
    media_dir = OUT / "media"
    check_map = "media" in tables or (media_dir.is_dir() and any(media_dir.glob("*.json.gz")))

    def check_url(cid, field, url, *, required):
        if url is None or url == "":
            if required:
                bad.append(f"{cid} ({field}={url!r})")
            return
        key = hosted_media_key(url)
        if key is None:
            bad.append(f"{cid} ({field}={url!r})")
        elif check_map and key not in media_placed:
            needed[key[:3]][key[3:]] = (cid, field)

    if "units" in tables:
        for row_id, raw in src.execute("SELECT id, data FROM units WHERE origin='local' ORDER BY id"):
            data = json.loads(raw)
            if data.get("proxyable") is False:
                bad.append(f"{row_id} (proxyable=false)")
                continue
            check_url(row_id, "image", data.get("image"), required=True)
            check_url(row_id, "context_image", data.get("context_image"), required=False)

    if "pages" in tables:
        for row_id, raw in src.execute("SELECT id, data FROM pages"):
            check_url(row_id, "photo", json.loads(raw).get("photo"), required=False)

    for table in ("corpus_units", "record_places"):
        if table not in tables:
            continue
        by_pack = defaultdict(list)
        for row_id, obj, offset, size in src.execute(f"SELECT id, object, offset, size FROM {table} ORDER BY object, offset"):
            # An unchanged corpus_units pointer keeps its already-published record; new or moved records must be verified.
            if table == "corpus_units" and published_place(row_id) == [obj, offset, size]:
                continue
            if not addressed(obj):
                sys.exit(f"{row_id}'s record moves to {obj}, a numbered pack the bucket may hold with other bytes; "
                         "name the catalogue's packs by their content first (address_packs.py); nothing published")
            by_pack[obj].append((row_id, offset, size))
        for obj, entries in by_pack.items():
            pack_path = (catalogue_dir / obj) if catalogue_dir is not None else None
            if pack_path is None or not pack_path.is_file():
                missing_packs.append(f"{obj} (e.g. {entries[0][0]})")
                continue
            with pack_path.open("rb") as pack:
                for row_id, offset, size in entries:
                    # A new or moved record is served from its pack, so the pack goes up with the publication.
                    media_map.require_range(ends, obj, offset, size)
                    pack.seek(offset)
                    record = json.loads(pack.read(size))
                    if record.get("proxyable") is False:
                        bad.append(f"{row_id} (proxyable=false)")
                        continue
                    check_url(row_id, "image", record.get("image"), required=True)
                    if not registry.is_linked_page_context(record, linked):
                        check_url(row_id, "context_image", record.get("context_image"), required=False)

    if missing_packs:
        sys.exit(f"{len(missing_packs)} record packs are missing beside the catalogue ({', '.join(missing_packs[:5])}); "
                 "keep the packs beside the catalogue so crop images can be verified; nothing published")
    if bad:
        sys.exit(f"{len(bad)} crops have non-proxyable or unhosted images, for example {', '.join(bad[:5])}; "
                 "pack them into /atlas/media/ first; nothing published")
    # Resolve existing images a shard at a time, including catalogues without a media table.
    for prefix, keys in needed.items():
        shard = media_map.read_shard(prefix)
        for suffix, (cid, field) in keys.items():
            place = shard["keys"].get(suffix)
            if place is None:
                unmapped.append(f"{cid} ({field}=/atlas/media/{prefix}{suffix}.webp)")
            else:
                index, offset, size = place[:3]
                media_map.require_range(ends, shard["objects"][index], offset, size)
    if unmapped:
        sys.exit(f"{len(unmapped)} images point at /atlas/media/ keys absent from the media map, for example "
                 f"{', '.join(unmapped[:5])}; include their media table first; nothing published")
    return ends


def image_keys(entry):
    """The hosted image keys a bundle entry names, its earlier cuts' among them; a linked page image names none."""
    return {key for e in (entry, *entry.get("cuts", ())) for field in ("image", "context_image")
            if (url := e.get(field) or "") and not url.startswith("https://")
            and (key := url.rsplit("/", 1)[-1].removesuffix(".webp"))}


def photo_key(facts):
    """The image key of the hosted photograph a page's facts name, or None."""
    return (facts or {}).get("photo", "").rsplit("/", 1)[-1].removesuffix(".webp") or None


def lit(v):
    if v is None:
        return "NULL"
    if isinstance(v, bool):
        return str(int(v))
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float):
        return real(v)
    return "'" + str(v).replace("'", "''") + "'"


def insert(table, cols, values):
    return f"INSERT INTO {table}({','.join(cols)}) VALUES({','.join(map(lit, values))});"


def iou(a, b):
    if not a or not b:
        return 0.0
    x = max(0, min(a["x"] + a["w"], b["x"] + b["w"]) - max(a["x"], b["x"]))
    y = max(0, min(a["y"] + a["h"], b["y"] + b["h"]) - max(a["y"], b["y"]))
    inter = x * y
    union = a["w"] * a["h"] + b["w"] * b["h"] - inter
    return inter / union if union > 0 else 0.0


def wrangler(*args, capture=False):
    return subprocess.run([BUNX, "wrangler", *args], cwd=CF, capture_output=capture, text=True, check=False)


def stale_rectangle(data):
    """Whether a record's `crop_box`, the rectangle the page view outlines, is another than its `box`: `crop_box` is the
    box in the pixels of the picture the crop was cut from, `source_scale` of them to a page pixel. A record still
    waiting for its cut (`box_pending`) keeps the old one."""
    box, drawn, scale = data.get("box"), data.get("crop_box"), data.get("source_scale") or (1, 1)
    if not box or not drawn or data.get("box_pending"):
        return False
    return any(abs(drawn[k] - box[k] * scale[i % 2]) > 1.5 * max(1, scale[i % 2]) for i, k in enumerate("xywh"))


def pending_boxes(crops, chunk=500):
    """The boxes reviewers redrew on the site that still wait for a cut, by crop: `reviews.x..h` on D1."""
    crops = sorted(c for c in crops if c is not None)
    return {r["crop"]: {k: r[k] for k in "xywh"} for i in range(0, len(crops), chunk)
            for r in query("glyph-atlas-v3", "SELECT crop, x, y, w, h FROM reviews WHERE x IS NOT NULL AND crop IN ("
                           + ",".join(map(str, crops[i:i + chunk])) + ")")} if crops else {}


def site_held(crops, chunk=500):
    """What people hold of each crop as D1 has it, since the local copy takes in no lock set on the site: its
    character and revision, whether it is flagged and by whom, and its locks by field. A crop nobody holds is left out."""
    crops, held = sorted(crops), {}
    for i in range(0, len(crops), chunk):
        for r in query("glyph-atlas-v3", (
                f"WITH c AS (SELECT * FROM crops WHERE id IN ({','.join(map(str, crops[i:i + chunk]))})) "
                f"SELECT c.id, c.revision, g.text AS char, {negative_verdict_sql('c')} AS flagged, c.state={FLAGGED} AS reviewed, "
                f"(SELECT json_object('by',a.key,'submission',s.key,'at',e.at) FROM events e LEFT JOIN actors a ON a.id=e.actor "
                f"LEFT JOIN submissions s ON s.id=e.submission WHERE e.id={LAST_VERDICT}) AS flag, "
                "(SELECT k.key FROM reviews r JOIN codes k ON k.field='style' AND k.code=r.base_style WHERE r.crop=c.id) AS base_style, "
                "l.field, l.verified_value, l.actor, l.submission, l.at FROM c LEFT JOIN graphemes g ON g.id=c.char "
                "LEFT JOIN crop_field_locks l ON l.crop=c.id")):
            if not r["flagged"] and r["field"] is None:
                continue
            crop = held.setdefault(r["id"], {"char": r["char"], "revision": r["revision"], "base_style": r["base_style"], "flag": None, "locks": {}})
            if r["flagged"]:
                # An issue the forms tool holds is no reviewer's flag; its own decisions say who raised it.
                crop["flag"] = {"flag": "review" if r["reviewed"] else "forms", **(json.loads(r["flag"]) if r["flag"] else {"by": None, "submission": None, "at": None})}
            if r["field"] is not None:
                crop["locks"][r["field"]] = {"value": r["verified_value"], "by": r["actor"], "submission": r["submission"], "at": r["at"]}
    return held


def keep_before(m, run, units):
    """The `units` and `corpus_units` rows of the crops in `replaced` as published now, and the runs about them,
    in the run's `before.sqlite`."""
    from relabel import COLUMNS, CORPUS, RUNS, corpus_row, crop_of, ngrams, unit
    names = {r["id"] for r in units}
    db = sqlite3.connect(run / "before.sqlite")
    db.execute(f"CREATE TABLE units({','.join(COLUMNS)})")
    db.execute(f"CREATE TABLE corpus_units({','.join(CORPUS)})")
    for text, cid in sorted({(e["id"], e["crop"]) for e in m.replaced}):
        crop = crop_of(m.atlas, cid)
        if crop is None:
            continue
        if crop["kind"] == 1:
            db.execute(f"INSERT INTO corpus_units VALUES({','.join('?' * len(CORPUS))})", corpus_row(m.atlas, text, crop))
        elif text in names:
            db.execute(f"INSERT INTO units VALUES({','.join('?' * len(COLUMNS))})", unit(m.atlas, text, crop))
    # Every run of the crops that start one holding a crop whose label goes, spelt as now.
    labels = {e["crop"]: m.atlas.execute("SELECT g.text, h.text FROM crops c JOIN graphemes g ON g.id=c.char "
                                         "JOIN graphemes h ON h.id=coalesce(g.head, g.id) WHERE c.id=?", (e["crop"],)).fetchone()
              for e in m.replaced if e["change"] == "grapheme"}
    db.execute(f"CREATE TABLE unit_ngrams({','.join(RUNS)})")
    if labels := {cid: tuple(label) for cid, label in labels.items() if label}:
        db.executemany(f"INSERT INTO unit_ngrams VALUES({','.join('?' * len(RUNS))})", ngrams(labels, m.ids, m.atlas, m.runs)[0])
    db.commit()
    db.close()


def as_kept(graphemes, text, members, kept_as):
    """A run's graphemes and text with each crop left out of the publication (`kept_as`, its character and that one's head)
    as the site keeps it. A run that cannot be spelt so has no graphemes."""
    for i, member in enumerate(members):
        if member in kept_as:
            heads, written = graphemes_of(graphemes), graphemes_of(text) if text else None
            if not kept_as[member] or len(heads) != len(members) or (written and len(written) != len(members)):
                return "", None
            heads[i] = kept_as[member][1]
            if written:
                written[i] = kept_as[member][0]
            graphemes, text = "".join(heads), "".join(written) if written else None
    return graphemes, text


def person_holds(held, field):
    """What a person holds of one field of a crop (`site_held`), as a list: nothing for an empty label, which
    a flag or a withdrawn claim leaves open. A box is held by every lock on the crop, since each was set on its pixels."""
    if held is None:
        return []
    locks = [{"field": FIELD_NAMES[Field(f)], **lock} for f, lock in sorted(held["locks"].items()) if field == Field.BBOX or f == field]
    if field == Field.GRAPHEME and held["char"] is None and not any(lock["value"] is not None for lock in locks):
        return []
    if locks or not held["flag"] or field == Field.STYLE:
        return locks
    value = encode_lock_value(held["char"]) if field == Field.GRAPHEME else None
    return [{"field": FIELD_NAMES[Field(field)], "value": value, **held["flag"]}]


D1_QUERY_META = {"queries": 0, "rows_read": 0, "rows_written": 0}


def query(database, sql):
    for _ in range(5):
        out = wrangler("d1", "execute", database, "--remote", "--json", "--command", sql, capture=True)
        try:
            payload = json.loads(out.stdout)[0]
            meta = payload.get("meta") or {}
            D1_QUERY_META["queries"] += 1
            D1_QUERY_META["rows_read"] += int(meta.get("rows_read") or 0)
            D1_QUERY_META["rows_written"] += int(meta.get("rows_written") or 0)
            return payload["results"]
        except (json.JSONDecodeError, KeyError, IndexError, TypeError):
            time.sleep(15)
    sys.exit(f"could not read {database}; rerun to finish")


# A crop's revision as the old site and the offline store count it, as the Worker computes it
# (routes/review.ts `LOGICAL`): from the revision the last publication that spoke for the crop gave it,
# plus every event since but a mark; without one, its revision less every mark.
MARKED = "({e}.kind IN (3,4) OR ({e}.kind=5 AND coalesce((SELECT k.kind FROM events k WHERE k.id={e}.reverses),3) IN (3,4)))"
# A publication's change to what a reviewer sees, as an event (visible_change; routes/review.ts PUBLISHED).
PUBLISHED = 8
# Events the store never counts: marks, and the publication's own (a re-cut clearing a mark, RECUT_KIND 7,
# and its changes, PUBLISHED). Only events up to the crop's revision count, so a statement that writes an
# event before moving the crop on reads the same count on either side of it.
# A style a reviewer gave one crop on the site (routes/review.ts STYLE_KIND), or took back to the
# publication's: the store does not count it either.
STYLE_KIND = 9
UNCOUNTED = f"(e.kind IN (7,{PUBLISHED},{STYLE_KIND}) OR " + MARKED.format(e="e") + ")"
# Whether a reviewer gave crop `c` a style of its own: its latest style event names one. A publication
# leaves such a crop's style as it is, and one taken back to the publication's follows publications again.
# Crops a statement of the publication's styles names: about 20 bytes each, well under STATEMENT_BYTES.
BASE_CHUNK = 3000
OWN_STYLE = (f"coalesce((SELECT e.style IS NOT NULL FROM events e WHERE e.crop=c.id AND e.kind={STYLE_KIND} "
             "ORDER BY e.revision DESC LIMIT 1),0)")
# The event that left crop `c` flagged: who flagged it, and when. None where the forms tool reported it, whose decisions say so.
FLAGGED = "(SELECT code FROM codes WHERE field='state' AND key='flagged')"
LAST_VERDICT = (f"(SELECT v.id FROM events v WHERE v.crop=c.id AND v.kind IN (0,1,2,6) AND v.state=c.state AND c.state={FLAGGED} "
                "ORDER BY v.revision DESC LIMIT 1)")
# Crops D1 last answered as keeping a reviewer's style (OWN_STYLE), as the local copy last took their rows
# (`take_row`): it holds D1's row for them, so their style is not the publication's.
REVIEWER_STYLES = "CREATE TABLE IF NOT EXISTS reviewer_styles(crop INTEGER PRIMARY KEY)"


def _logical(anchors=True, bumps=True):
    """`LOGICAL`, for a database with or without the anchors (`review_revisions`) and the `bumps` column."""
    anchored = ("(SELECT a.revision+(SELECT count(*) FROM events e WHERE e.crop=a.crop AND e.revision>a.at "
                "AND e.revision<=c.revision AND NOT " + UNCOUNTED + ") FROM review_revisions a WHERE a.crop=c.id)") if anchors else "NULL"
    return (f"coalesce({anchored},c.revision{'-c.bumps' if bumps else ''}-(SELECT count(*) FROM events e WHERE e.crop=c.id "
            "AND e.revision<=c.revision AND " + UNCOUNTED + "))")


LOGICAL = _logical()


def logical_sql(db):
    """`LOGICAL` for a database, with each part only where the database has what it reads: a copy that took
    an earlier migration 0016 may have the anchors and not `bumps`."""
    anchors = db.execute("SELECT 1 FROM sqlite_master WHERE name='review_revisions'").fetchone() is not None
    return _logical(anchors, "bumps" in {r[1] for r in db.execute("PRAGMA table_info(crops)")})


SET_BITS = {"char": 1, "state": 2, "quiz": 4, "cut": 8, "kind": 16, "flags": 32}
EVERYTHING = sum(SET_BITS.values())


def visible_change(sets, source, store=None):
    """The statements of a change to what a reviewer sees of crops (`sets`, column to SQL value, for the
    crops `source` selects as `FROM crops c WHERE ...`): a publication event (PUBLISHED) one revision on,
    holding the character, state, quiz and cut it set (null for one it left), then the crop moved on to it.
    The event is the boundary no earlier view crosses, nor an undo of a review whose character, state or cut
    it changed; the store does not count it. Only when the publication speaks for the crop (`store`, the
    catalogue's revision) is the store's revision recorded there. Every writer of a field a review decides
    (char, state, kind, quiz, flags) or of the cut goes through here; one that records its own event need not."""
    held = {c: sets.get(c, "NULL") for c in ("char", "state", "quiz")}
    # Which columns it set, so a cleared character is told from one left alone (routes/review.ts SET_BITS).
    mask = sum(bit for column, bit in SET_BITS.items() if column in sets)
    # D1 holds no event past a crop's revision; a local copy that took D1's row back over an event of its own
    # may, and keeps that one.
    statements = [(f"INSERT OR IGNORE INTO events(crop,revision,cut,gen,actor,submission,at,kind,label,state,quiz,published) SELECT c.id,"
                   f"c.revision+1,{sets.get('cut', 'c.cut')},(SELECT gen FROM generation WHERE id=0),0,0,{round(time.time() * 1000)},{PUBLISHED},"
                   f"{held['char']},{held['state']},{held['quiz']},{mask} {source};"),
                  f"UPDATE crops SET {','.join(f'{c}={v}' for c, v in sets.items())},revision=revision+1 WHERE id IN (SELECT c.id {source});"]
    if store is not None:
        statements.insert(1, f"INSERT INTO review_revisions(crop,revision,at) SELECT c.id,{store},c.revision+1 {source} "
                             "ON CONFLICT(crop) DO UPDATE SET revision=excluded.revision,at=excluded.at;")
    return statements


# The review migrations, each with a query that finds what it made. Each is applied where that is missing,
# so a copy that took an earlier one (a mirror built after it, or one on another machine) is not touched again.
REVIEW_MIGRATIONS = (
    ("0015", "0015_review_evidence.sql", "SELECT 1 AS n FROM pragma_table_info('submissions') WHERE name='evidence'"),
    ("0016", "0016_review_revisions.sql",
     ("SELECT 1 AS n FROM (SELECT (SELECT count(*) FROM sqlite_master WHERE name IN ('review_revisions','event_reviews'))"
      "+(SELECT count(*) FROM pragma_table_info('crops') WHERE name='bumps')"
      "+(SELECT count(*) FROM pragma_table_info('events') WHERE name='published') AS k) WHERE k=4")),
    ("0018", "0018_touched.sql",
     "SELECT 1 AS n FROM (SELECT count(*) AS k FROM sqlite_master WHERE name IN ('touched','absorbing')) WHERE k=2"),
    ("0054", "0054_field_provenance.sql",
     ("SELECT 1 AS n FROM (SELECT (SELECT count(*) FROM sqlite_master WHERE name IN ('model_versions','pipeline_runs','crop_field_locks','field_lock_audit'))"
      "+(SELECT count(*) FROM pragma_table_info('crops') WHERE name IN ('bbox_run','grapheme_run','form_run','style_run')) AS k) WHERE k=8")),
)


def missing_only(sql, columns):
    """A migration's statements less each `ALTER TABLE t ADD COLUMN c` whose column a database has
    (`columns(table)`), so a copy that took part of it takes the rest."""
    kept, code = [], re.sub(r"--[^\n]*", "", sql)
    for statement in (part.strip() for part in code.split(";")):
        added = re.match(r"ALTER TABLE (\w+) ADD COLUMN (\w+)", statement)
        if statement and not (added and added[2] in columns(added[1])):
            kept.append(statement + ";")
    return "\n".join(kept) + "\n"


def migrate_reviews(atlas, dry):
    """Migrations 0015, 0016 and 0018 on D1 and on the local copy, where each lacks what it makes: a copy that
    took part of one takes the rest. They reach D1 before the Worker that reads them deploys; the local copy
    takes them here. A dry run changes neither."""
    if dry:
        return
    for number, name, made in REVIEW_MIGRATIONS:
        sql = (CF / "migrations-atlas" / name).read_text()
        path = OUT / "publish" / f"{number}.sql"
        path.parent.mkdir(parents=True, exist_ok=True)
        if not query("glyph-atlas-v3", made):
            part = missing_only(sql, lambda t: {r["name"] for r in query("glyph-atlas-v3", f"SELECT name FROM pragma_table_info('{t}')")})
            # A database that took an earlier form of it holds its stamp already, and send() takes a present
            # stamp as applied: what it lacks then goes under a stamp of its own.
            stamp = f"migration:{number}"
            if applied("glyph-atlas-v3", stamp):
                stamp += f"+{hashlib.sha256(part.encode()).hexdigest()[:8]}"
            path.write_text(part + f"\nINSERT OR IGNORE INTO imports(stamp, at) VALUES({lit(stamp)}, unixepoch());\n")
            send("glyph-atlas-v3", path, stamp)
            if not query("glyph-atlas-v3", made):
                sys.exit(f"migration {number} did not apply; rerun")
            print(f"migration {number} applied to glyph-atlas-v3", flush=True)
        if not atlas.execute(made).fetchone():
            local = missing_only(sql, lambda t: {r[1] for r in atlas.execute(f"PRAGMA table_info({t})")})
            stamp = f"\nINSERT OR IGNORE INTO imports(stamp, at) VALUES('migration:{number}', unixepoch());\n"
            atlas.executescript("BEGIN;\n" + local + stamp + "COMMIT;\n")


RUNS_DATABASE = "glyph-atlas-v3-runs"
# The grapheme claims that read a crop as a grapheme, as the Worker files them (`filedClaimsQuery`): on
# the crop's effective cut, by one range of `current_claim_object`. The publisher reads every one.
FILING = ("asserted", "accepted", "adjudicated")
CLAIMED = ("SELECT c.crop, c.object FROM current_claims c CROSS JOIN crops k ON k.id = c.crop LEFT JOIN reviews r ON r.crop = k.id "
           "WHERE c.predicate = 'has_grapheme' AND c.object IS NOT NULL AND c.scope = '' AND c.slot = '' "
           f"AND c.status IN ({','.join(map(repr, FILING))}) AND c.cut = k.cut + (r.x IS NOT NULL)")


def claimed_heads(atlas, recut, crops=None, moved=None):
    """{crop: head} of the crops a grapheme claim reads as a grapheme, of `crops` alone where named:
    the head of the family that grapheme is filed under in the local copy, else the grapheme itself.
    A crop this publish cuts again leaves its claims on the old cut, as the Worker reads them once the
    new cut lands. `moved` ({character: (old head, new head)}) are heads a load moves, whether or not the
    local copy holds them moved."""
    heads, moved = {}, moved or {}
    named = "" if crops is None else f" AND c.crop IN ({','.join(map(str, crops)) or 'NULL'})"
    for r in query("glyph-atlas-v3", CLAIMED + named):
        if r["crop"] in recut:
            continue
        text = char_text(r["object"])
        if text in moved:
            heads[r["crop"]] = moved[text][1]
            continue
        row = atlas.execute("SELECT coalesce(h.text, g.text) FROM graphemes g LEFT JOIN graphemes h ON h.id = g.head WHERE g.text = ?",
                            (text,)).fetchone()
        heads[r["crop"]] = row[0] if row else text
    return heads


def joins(ch):
    """Whether a code point belongs to the grapheme before it: a mark, a variation selector, a joiner,
    or a conjoining vowel or final consonant jamo."""
    point = ord(ch)
    return (unicodedata.category(ch).startswith("M") or 0xFE00 <= point <= 0xFE0F or 0xE0100 <= point <= 0xE01EF or ch == "\u200d"
            or 0x1160 <= point <= 0x11FF or 0xD7B0 <= point <= 0xD7FB)


def graphemes_of(text):
    """A run's graphemes, one crop each, as the Worker segments them for the scripts the site holds."""
    out = []
    for ch in text:
        if out and (joins(ch) or out[-1].endswith("\u200d")):
            out[-1] += ch
        else:
            out.append(ch)
    return out


def refolded(graphemes, members, heads):
    """A run's graphemes with each claimed crop folded to the head its claim reads, as the Worker
    files it (`refileRuns`); unchanged where no crop of it is claimed."""
    parts = graphemes_of(graphemes)
    if not any(c in heads for c in members) or len(parts) != len(members):
        return graphemes
    return "".join(heads.get(c, part) for c, part in zip(members, parts, strict=True))


RUN_COLS = (*RUN_KEY, "second", "third", "book")


def counted_in(size, graphemes):
    """A run more under a key, counted only if the statement before changed a row."""
    return (f"INSERT INTO run_stats(size,graphemes,n,down) SELECT {size},{lit(graphemes)},1,1 WHERE changes()=1 "
            "ON CONFLICT(size,graphemes) DO UPDATE SET n=n+1,down=down+1;")


def move_sql(run, graphemes):
    """The statements that move one run to another key with its counts, as the Worker moves it
    (`runMoveStatements`): only from the key it was read under, each count following only a move that
    happened, so a move made by another write first is neither undone nor counted twice."""
    size, old = run["size"], run["graphemes"]
    where = " AND ".join(f"{c}={lit(run[c])}" for c in RUN_KEY)
    return [f"UPDATE OR IGNORE runs SET graphemes={lit(graphemes)} WHERE {where};", counted_in(size, graphemes),
            f"UPDATE run_stats SET n=n-1,down=down-1 WHERE size={size} AND graphemes={lit(old)} AND changes()=1;",
            f"DELETE FROM run_stats WHERE size={size} AND graphemes={lit(old)} AND n<=0;"]


def removal_sql(first, size):
    """A run taken out under whatever key it holds when the part lands, its count with it: a claim may
    have filed it under another key since it was read."""
    held = f"(size,graphemes) IN (SELECT size,graphemes FROM runs WHERE first={first} AND size={size})"
    return [f"UPDATE run_stats SET n=n-1,down=down-1 WHERE {held};", f"DELETE FROM run_stats WHERE n<=0 AND {held};",
            f"DELETE FROM runs WHERE first={first} AND size={size};"]


def addition_sql(key, value):
    """A run of a claimed crop put in, counted only if it went in."""
    return [insert("runs", RUN_COLS, (*key, *value)).replace("INSERT INTO", "INSERT OR IGNORE INTO", 1), counted_in(key[0], key[1])]


ANSWERS_OWED = "CREATE TABLE IF NOT EXISTS answers_owed(kind TEXT, a INTEGER, b INTEGER, PRIMARY KEY(kind, a, b)) WITHOUT ROWID"


def snapshot(runs, keys):
    """Take into the local copy, and nowhere else, D1's rows of the runs `keys` names ((first, size)),
    the counts of every key they or the local copy file them under, and how their crops are written:
    D1 holds what the Worker filed, and the local copy follows it. The books and shards of a run that
    differed owe their answers again (`answers_owed`), which the next publish that sends writes."""
    runs.execute(ANSWERS_OWED)
    firsts = sorted({first for first, _ in keys})
    for i in range(0, len(firsts), 200):
        marks = ",".join(map(str, firsts[i:i + 200]))
        live = [r for r in query(RUNS_DATABASE, f"SELECT * FROM runs WHERE first IN ({marks})") if (r["first"], r["size"]) in keys]
        held = [dict(r) for r in runs.execute(f"SELECT * FROM runs WHERE first IN ({marks})") if (r["first"], r["size"]) in keys]
        if {tuple(r[c] for c in RUN_COLS) for r in live} == {tuple(r[c] for c in RUN_COLS) for r in held}:
            continue
        counted = sorted({(r["size"], r["graphemes"]) for r in live + held})
        crops = sorted({r[c] for r in live + held for c in ("first", "second", "third") if r[c] is not None})
        # A list a size: D1 takes an expression a hundred deep at most, and a term a key is one deeper each.
        stats = query(RUNS_DATABASE, "SELECT * FROM run_stats WHERE " + " OR ".join(
            f"(size={size} AND graphemes IN ({','.join(lit(g) for n, g in counted if n == size)}))" for size in sorted({n for n, _ in counted}))) if counted else []
        written = query(RUNS_DATABASE, f"SELECT crop, char FROM run_written WHERE crop IN ({','.join(map(str, crops))})")
        runs.executemany("DELETE FROM runs WHERE first=? AND size=?", [(r["first"], r["size"]) for r in held])
        runs.executemany(f"INSERT INTO runs({','.join(RUN_COLS)}) VALUES({','.join('?' * len(RUN_COLS))})", [[r[c] for c in RUN_COLS] for r in live])
        runs.executemany("DELETE FROM run_stats WHERE size=? AND graphemes=?", counted)
        runs.executemany("INSERT INTO run_stats(size,graphemes,n,down) VALUES(?,?,?,?)", [(r["size"], r["graphemes"], r["n"], r["down"]) for r in stats])
        runs.executemany("DELETE FROM run_written WHERE crop=?", [(c,) for c in crops])
        runs.executemany("INSERT INTO run_written(crop,char) VALUES(?,?)", [(r["crop"], r["char"]) for r in written])
        owed = {("book", r["book"], 0) for r in live + held if r["graphemes"]}
        owed |= {("shard", r["size"], ord(r["graphemes"][0])) for r in live + held if r["graphemes"]}
        runs.executemany("INSERT OR IGNORE INTO answers_owed VALUES(?,?,?)", sorted(owed))
    runs.commit()


def take_moves(runs):
    """The local copy takes D1's rows of the runs a grapheme claim moved (`run_moves`) before the publish
    compares against it (`snapshot`); the crops whose claims moved them."""
    moves = query(RUNS_DATABASE, "SELECT first, size, crop FROM run_moves")
    snapshot(runs, {(r["first"], r["size"]) for r in moves})
    return {r["crop"] for r in moves}


# The runs of crops, read from D1 a batch at a time: those they start, the pairs they end, and the
# trigrams they are second or third in, found by the pairs before them (`cropRunsQuery`).
CROP_RUNS = """SELECT r.* FROM runs r WHERE r.first IN ({ids})
  UNION SELECT r.* FROM runs r INDEXED BY run_second WHERE r.second IN ({ids}) AND r.size = 2
  UNION SELECT t.* FROM runs p INDEXED BY run_second CROSS JOIN runs t ON t.first = p.first WHERE p.second IN ({ids}) AND p.size = 2 AND +t.size = 3
  UNION SELECT t.* FROM runs p INDEXED BY run_second CROSS JOIN runs q INDEXED BY run_second ON q.second = p.first AND q.size = 2 CROSS JOIN runs t ON t.first = q.first
    WHERE p.second IN ({ids}) AND p.size = 2 AND +t.size = 3"""
# The head each crop's own family names, and the character it is written with.
CROP_HEADS = """SELECT k.id, g.text AS char, coalesce(h.text, g.text, f.text) AS head FROM crops k LEFT JOIN graphemes g ON g.id = k.char
  LEFT JOIN graphemes h ON h.id = g.head LEFT JOIN graphemes f ON f.id = k.family WHERE k.id IN ({ids})"""


# The newest claim resolution a reconcile has filed (`current_claims.at`), kept with the local copy.
RECONCILED = "CREATE TABLE IF NOT EXISTS reconciled(id INTEGER PRIMARY KEY CHECK(id = 0), at TEXT NOT NULL)"
RECONCILE_OVERLAP = timedelta(minutes=10)


def reconcile(m, run):
    """File again, once the publish's runs have landed, the runs of every crop whose grapheme claim
    changed since the last reconcile and of every crop in `run_moves`, from the claims as they stand: a
    claimed crop to the head its claim reads, one no claim reads any longer back to its own family's
    head, every other crop as its run holds it. A claim disputed meanwhile, a claim a redrawn box or a
    new cut stopped (its crop is in `run_moves` while a claim reads it) and a filing the Worker could not
    finish are put right. A batch's runs are read before its claims and sent at once, each move guarded
    as the Worker's are, so a claim changed after the read files its runs itself and is not undone.
    `run_written` is written where it differs, `run_moves` keeps the runs a claim still reads, and the
    local copy takes D1's rows after (`snapshot`). Returns how many runs moved."""
    m.runs.execute(RECONCILED)
    since = (m.runs.execute("SELECT at FROM reconciled").fetchone() or ("",))[0]
    logged = query(RUNS_DATABASE, "SELECT first, size, crop FROM run_moves")
    # A claim's time is taken before its write commits, so one can land after a newer one was read:
    # the claims of the last RECONCILE_OVERLAP before the watermark are read again, at the cost of reads.
    after = "" if not since else (datetime.fromisoformat(since) - RECONCILE_OVERLAP).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
    changed = query("glyph-atlas-v3", "SELECT crop, max(at) AS at FROM current_claims WHERE predicate = 'has_grapheme' "
                                      f"AND crop IS NOT NULL AND at > {lit(after)} GROUP BY crop")
    newest = max([since, *(r["at"] for r in changed)])
    listed = {(r["first"], r["size"], r["crop"]) for r in logged}
    crops = sorted({r["crop"] for r in logged} | {r["crop"] for r in changed})
    read, moved = set(), 0
    for i in range(0, len(crops), 100):
        batch = crops[i:i + 100]
        ids = ",".join(map(str, batch))
        rows = query(RUNS_DATABASE, CROP_RUNS.format(ids=ids))
        held = {r["crop"]: r["char"] for r in query(RUNS_DATABASE, f"SELECT crop, char FROM run_written WHERE crop IN ({ids})")}
        own = {r["id"]: r for r in query("glyph-atlas-v3", CROP_HEADS.format(ids=ids))}
        members = sorted({c for r in rows for c in (r["first"], r["second"], r["third"]) if c is not None} | set(batch))
        heads = claimed_heads(m.atlas, set(), members)
        statements, holds = [], set()
        for r in rows:
            run_members = [r["first"], r["second"], r["third"]][:r["size"]]
            parts = graphemes_of(r["graphemes"] or "")
            read.add((r["first"], r["size"]))
            holds |= {(r["first"], r["size"], c) for c in run_members}
            if len(parts) != len(run_members):
                continue
            fold = {c: heads.get(c) or own[c]["head"] for c in run_members if c in heads or (c in own and own[c]["head"])}
            # A run a claim files otherwise than its crop's own family is listed, as the Worker lists one it moves, so
            # that a claim that stops reading its crop files the run back, whoever filed it here.
            statements += [f"INSERT OR IGNORE INTO run_moves(first,size,crop) VALUES({r['first']},{r['size']},{c});" for c in run_members
                           if c in batch and c in heads and heads[c] != own.get(c, {}).get("head") and (r["first"], r["size"], c) not in listed]
            graphemes = "".join(fold.get(c, part) for c, part in zip(run_members, parts, strict=True))
            if graphemes != r["graphemes"]:
                statements += move_sql(r, graphemes)
                moved += 1
        for c in batch:
            char, head = own.get(c, {}).get("char"), heads.get(c, own.get(c, {}).get("head"))
            if char is None or head is None:
                continue
            if char != head and held.get(c) != char:
                statements.append(insert("run_written", ("crop", "char"), (c, char)).replace("INSERT INTO", "INSERT OR REPLACE INTO", 1))
            elif char == head and c in held:
                statements.append(f"DELETE FROM run_written WHERE crop={c};")
        statements += [f"DELETE FROM run_moves WHERE first={r['first']} AND size={r['size']} AND crop={r['crop']};"
                       for r in logged if r["crop"] in batch and (r["crop"] not in heads or (r["first"], r["size"], r["crop"]) not in holds)]
        if statements:
            body = "\n".join(statements)
            stamp = f"{run.name}.reconcile.{hashlib.sha256(body.encode()).hexdigest()[:12]}"
            path = run / f"reconcile-{stamp.rsplit('.', 1)[1]}.sql"
            path.write_text(body + f"\nINSERT INTO imports(stamp, at) VALUES({lit(stamp)}, unixepoch());\n")
            if not send(RUNS_DATABASE, path, stamp):
                sys.exit(f"{path.name} did not apply; rerun to finish {run.name}")
    snapshot(m.runs, read)
    m.runs.execute("INSERT OR REPLACE INTO reconciled VALUES(0, ?)", (newest,))
    m.runs.commit()
    return moved


# The mark of the pass that resolved every crop's claims by the box and image each rests on, once (`settle_claims`).
SETTLED_BY_BOX = "claims settled by box"


def published_entry(m, run, cid):
    """A crop's bundle entry as this publish leaves it, or {}."""
    p = m.atlas.execute("SELECT rev FROM pages WHERE id=?", (cid // PAGE,)).fetchone()
    for folder in (run / "pages", OUT / "pages"):
        if p and (path := folder / f"{cid // PAGE}-{p['rev']}.json.gz").exists():
            return next((e for e in json.loads(gzip.decompress(path.read_bytes()))["crops"] if e["slot"] == cid % PAGE), {})
    return {}


def settle_claims(m, run):
    """Resolve the claims on the crops this publish cut again (`claims.settle_statements`): those made on the box published
    hold, those on a box drawn since or before wait for it. Crops no claim is on are read and left. The first publish to
    run it resolves every crop a claim is on, once, for the slots resolved by cut alone before."""
    path = run / "recut.json"
    recut = {row[0]: row for row in json.loads(path.read_text())} if path.exists() else {}
    claimed, crops = [], sorted(recut)
    once = not m.ids.execute("SELECT 1 FROM meta WHERE key=?", (SETTLED_BY_BOX,)).fetchone()
    if once:
        claimed = [r["crop"] for r in query("glyph-atlas-v3", "SELECT DISTINCT crop FROM assertions WHERE crop IS NOT NULL")]
        for cid in claimed:
            if cid not in recut and (row := m.atlas.execute("SELECT cut FROM crops WHERE id=?", (cid,)).fetchone()):
                recut[cid] = claims.shown_as(cid, row["cut"], published_entry(m, run, cid))
        claimed = [c for c in claimed if c in recut]
    for i in range(0, len(crops), 500):
        claimed += [r["crop"] for r in query("glyph-atlas-v3", "SELECT DISTINCT crop FROM assertions WHERE crop IN ("
                                             + ",".join(map(str, crops[i:i + 500])) + ")")]
    if claimed:
        send_claims(run, [recut[c] for c in sorted(set(claimed))])
    if once:
        m.ids.execute("INSERT OR REPLACE INTO meta VALUES(?, ?)", (SETTLED_BY_BOX, run.name))
        m.ids.commit()


def send_claims(run, shown):
    body = "\n".join(claims.settle_statements(shown))
    stamp = f"{run.name}.claims.{hashlib.sha256(body.encode()).hexdigest()[:12]}"
    path = run / f"claims-{stamp.rsplit('.', 1)[1]}.sql"
    path.write_text(body + f"\nINSERT INTO imports(stamp, at) VALUES({lit(stamp)}, unixepoch());\n")
    if not send("glyph-atlas-v3", path, stamp):
        sys.exit(f"{path.name} did not apply; rerun to finish {run.name}")


def applied(database, stamp):
    return query(database, f"SELECT count(*) AS n FROM imports WHERE stamp={lit(stamp)}")[0]["n"] == 1


def send(database, file, stamp):
    """Import one SQL file; D1 applies it whole or not at all, and wrangler can report an applied file
    as failed, so it counts as applied when its stamp is there."""
    for _ in range(4):
        if applied(database, stamp):
            return True
        wrangler("d1", "execute", database, "--remote", "--yes", "--file", str(file))
        time.sleep(5)
    return applied(database, stamp)


def r2_pack_lengths():
    """The length of each pack R2 holds under `packs/`, from one listing."""
    listing = subprocess.run(["rclone", "lsf", f"{BOTH_REMOTE}:{BUCKET}/packs", "--files-only", "--max-depth", "1",
                              "--format", "ps", "--separator", " ", "--s3-no-check-bucket"], capture_output=True, text=True, check=False)
    if listing.returncode:
        sys.exit(f"cannot verify image packs in R2: {listing.stderr.strip() or 'rclone lsf failed'}")
    lengths = {}
    for line in listing.stdout.splitlines():
        name, _, size = line.rpartition(" ")
        if size.isdecimal():
            lengths[f"packs/{name}"] = int(size)
    return lengths


def verify_media_packs(ends, held=None):
    """Check that R2 holds the byte ranges the image map will serve. One listing covers a whole catalogue;
    `held` is one already taken."""
    ends = ends.copy()
    media_map.queued_ranges(ends)
    if not ends:
        return
    held = r2_pack_lengths() if held is None else held
    missing = {obj for obj, end in ends.items() if held.get(obj, -1) < end}
    if missing:
        sys.exit(f"{len(missing)} image packs missing or too short in R2, for example {', '.join(sorted(missing)[:5])}. "
                 "Upload the complete packs first, or keep them beside the catalogue for the publish to send.")


def unused_catalogue_packs(ends, catalogue_dir):
    """The packs beside a catalogue that the publication reads nothing from: copies of images the map
    already serves from their first pack, and records that stay where they were published."""
    folder = catalogue_dir / "packs" if catalogue_dir is not None else None
    if folder is None or not folder.is_dir():
        return []
    return sorted(p for p in folder.glob("*.bin") if f"packs/{p.name}" not in ends)


def send_catalogue_packs(ends, catalogue_dir):
    """Upload the packs beside a catalogue that the publication serves from and R2 lacks, and no other:
    an unused pack would sit in the bucket with nothing pointing at it. Returns R2's pack lengths after."""
    if not ends:
        return {}
    held = r2_pack_lengths()
    beside = {obj: end for obj, end in ends.items() if catalogue_dir is not None and (catalogue_dir / obj).is_file()}
    todo = sorted(obj for obj, end in beside.items() if held.get(obj, -1) < end)
    if not todo:
        return held
    # A pack held too short is mended in both stores: the site and the listing take R2's copy first.
    for remote, packs in ((NEW_REMOTE, todo), (R2_REMOTE, [obj for obj in todo if obj in held])):
        if not packs:
            continue
        names = "".join(obj.removeprefix("packs/") + "\n" for obj in packs)
        done = subprocess.run(["rclone", "copy", str(catalogue_dir / "packs"), f"{remote}:{BUCKET}/packs", "--files-from-raw", "-",
                               "--no-check-dest", "--transfers", "8", "--s3-no-check-bucket"], input=names, text=True, check=False)
        if done.returncode:
            sys.exit(f"uploading {len(packs)} packs to {remote} failed; rerun to finish (a pack named by its content is sent again unchanged)")
    print(f"sent {len(todo)} packs the publication serves from", flush=True)
    return {**held, **{obj: (catalogue_dir / obj).stat().st_size for obj in todo}}


def upload(files, prefix=BUNDLE_PREFIX):
    """Files to their store under a prefix, through rclone's S3 interface. A page bundle's name carries its
    revision and a publication's files sit under its own `v3/pub/<pub>/`, so resending them writes the
    same bytes again. The image key shards (`v3/media/`), the alias shards (`v3/aliases/`) and
    `v3/pointer.json` have fixed names: a resend replaces the object with the local file."""
    if not files:
        return
    folder = files[0].parent
    names = "\n".join(f.name for f in files) + "\n"
    remote = NEW_REMOTE if prefix.startswith(LASTING_PREFIXES) else R2_REMOTE
    for attempt in range(4):
        done = subprocess.run(["rclone", "copy", str(folder), f"{remote}:{BUCKET}/{prefix}", "--files-from-raw", "-",
                               "--no-check-dest", "--transfers", "16", "--s3-no-check-bucket",
                               "--header-upload", "Content-Type: application/json",
                               "--header-upload", "Content-Encoding: gzip"], input=names, text=True, check=False)
        if done.returncode == 0:
            return
        time.sleep(10 * (attempt + 1))
    sys.exit(f"upload to {prefix} failed; rerun to finish")


def releases_base(atlas, overlay):
    """Whether a publish releases a corpus glyph's base: no form decision holds the glyph and no review
    overlay (a `units` row of origin 'corpus', text ids in `overlay`) speaks for it. Before the crop facts
    load has put the decisions in the local copy, every base is kept."""
    tables = {r[0] for r in atlas.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if not {"form_glyphs", "form_clusters"} <= tables or \
            "cluster" not in {r[1] for r in atlas.execute("PRAGMA table_info(crops)")}:
        return lambda cid, text: False

    def released(cid, text):
        if text in overlay:
            return False
        row = atlas.execute("SELECT kind FROM crops WHERE id=?", (cid,)).fetchone()
        return row is not None and row[0] == 1 and not atlas.execute(f"SELECT {ACTIVE_DECISION}", (cid,)).fetchone()[0]
    return released


def book_titles(src, tables):
    """The title the catalogue gives each document, which the site lists its books by: the page records'
    for a document that has any, else the corpus export's, in the order of `books.py`'s `titles`."""
    found = {}
    if "corpus_documents" in tables:
        found.update(src.execute("SELECT document, title FROM corpus_documents WHERE title <> ''"))
    if "pages" in tables:
        stated = {}
        for r in src.execute("SELECT document, data FROM pages ORDER BY id"):
            if title := json.loads(r["data"]).get("title"):
                stated.setdefault(r["document"], title)
        found.update(stated)
    return found


class Mirror:
    def __init__(self, *, force_override_human=False):
        self.force_override_human = force_override_human
        self.titled = {}  # the titles the catalogue gives its documents
        self.retitle = False  # whether a book that has another title takes the catalogue's
        self.retitled = {}  # the title each book had that takes another, by book id, with the new one
        self.ids = sqlite3.connect(OUT / "mirror.sqlite")
        self.ids.executescript("""
          CREATE TABLE IF NOT EXISTS book_years(key TEXT PRIMARY KEY, year INTEGER) WITHOUT ROWID;
          CREATE TABLE IF NOT EXISTS pending(run TEXT PRIMARY KEY);
          CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT);
        """)
        self.atlas = sqlite3.connect(OUT / "atlas.sqlite")
        self.atlas.row_factory = sqlite3.Row
        self.runs = sqlite3.connect(OUT / "atlas-runs.sqlite")
        self.runs.row_factory = sqlite3.Row
        for db in (self.atlas, self.runs):
            db.execute("CREATE TABLE IF NOT EXISTS imports(stamp TEXT PRIMARY KEY, at INTEGER NOT NULL)")
        # The runs' answers are written again for the books and crops a publish changes (run_answers.py).
        # `run_first` already indexes `runs(first)`; drop any legacy duplicate `run_first_all` and keep
        # `run_third_all` partial so 2-character runs (`third IS NULL`) are not indexed.
        self.runs.execute("DROP INDEX IF EXISTS run_first_all")
        for name, cols, where in (
            ("run_book_all", "book, size, graphemes", ""),
            ("run_second_all", "second", ""),
            ("run_third_all", "third", " WHERE third IS NOT NULL"),
        ):
            self.runs.execute(f"CREATE INDEX IF NOT EXISTS {name} ON runs({cols}){where}")
        self.atlas.execute(REVIEWER_STYLES)
        self.atlas.commit()
        self.runs.commit()
        self.head, self.runs_sql = [], []
        # Each page's vote entries by slot, read from out/votes/ when first touched, and the pages changed.
        self.votes, self.voted = {}, set()
        self.page_sql = defaultdict(list)
        # Crops the catalogue speaks for, with the style it gives them: what taking a reviewer's style back returns to.
        self.base_styles = []
        # The publication's style for crops whose style changed or that D1 may hold a reviewer's style for.
        self.style_rows = []
        self.touched_pages = defaultdict(dict)
        self.guarded, self.stale, self.relabelled, self.runs_seen = [], [], [], set()
        self.skipped_locked = []
        # The crops and fields where the catalogue says it replaces a person's value, and the values it replaces.
        self.replaces, self.replaced = set(), []
        # What people hold of the crops the catalogue changes, as D1 has it (`site_held`).
        self.held = {}
        # Statements after every other: locks put back (undo.py) beside values the publication has set by then.
        self.restore_sql = []
        # Re-cut crops whose seen or hard mark went, one more revision on in D1.
        self.unmarked = set()
        flagged = self.atlas.execute(f"SELECT {FLAGGED}").fetchone()[0]
        self.flagged = -1 if flagged is None else flagged
        self.has_locks = (
            self.atlas.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='crop_field_locks'"
            ).fetchone()
            is not None
        )
        self.stage_stamps = {}
        self.stage_runs = {}

    def load_provenance(self, src):
        """Load stage provenance stamps from a catalogue, registering them in local atlas and D1 SQL."""
        if not self.has_locks:
            return
        stamps = read_catalogue_provenance(src)
        for stage, stamp in sorted(stamps.items()):
            self.stage_stamps[stage] = stamp
            self.stage_runs[stage] = register_pipeline_run(
                self.atlas,
                stage=stamp.stage,
                version=stamp.version,
                recipe_hash=stamp.recipe_hash,
                code_commit=stamp.code_commit,
                artifact_sha256=stamp.artifact_sha256,
                source=stamp.source,
            )
            self.head += stamp_upsert_sql(stamp)

    def _stage_stamp(self, stage):
        """Return ``(column, local_run_id, d1_expr)`` for ``stage``, or ``None`` if schema lacks locks.

        When the catalogue carries no stamp for ``stage``, returns ``(column, None, "NULL")`` so an
        unstamped automated overwrite resets the field's provenance to ``legacy`` instead of falsely
        crediting a previous model run.
        """
        if not self.has_locks:
            return None
        col = STAGE_RUN_COLUMNS[stage]
        stamp = self.stage_stamps.get(stage)
        if stamp is None:
            return col, None, "NULL"
        return col, self.stage_runs[stage], run_id_subquery(stamp)

    def may_replace(self, cid, field):
        """Whether the catalogue names the crop's field as one where it replaces a person's value."""
        return self.force_override_human or (cid, int(field)) in self.replaces

    def _no_newer_lock_sql(self, cid, fields):
        """Guard that no lock on `fields` was added after planning (`self.made`)."""
        made = getattr(self, "made", None)
        if made is None or self.force_override_human:
            return "1=1"
        listed = ",".join(str(int(f)) for f in fields)
        return f"NOT EXISTS (SELECT 1 FROM crop_field_locks _nl WHERE _nl.crop={cid} AND _nl.field IN ({listed}) AND _nl.at>{made})"

    def _no_newer_style_sql(self, cid):
        """Guard that no reviewer style event or style lock landed after planning (`self.made`)."""
        made = getattr(self, "made", None)
        if made is None or self.force_override_human:
            return "1=1"
        return (f"{self._no_newer_lock_sql(cid, (Field.STYLE,))} "
                f"AND NOT EXISTS (SELECT 1 FROM events _se WHERE _se.crop={cid} AND _se.kind={STYLE_KIND} AND _se.at>{made})")

    def _override_audit_sql(self, cid, fields, *, reason, condition, value=None, values=None, new_cut=None):
        """What a person held of `fields` goes into `field_lock_audit` before the catalogue's value replaces it,
        with who set it and when, and its locks go. A flag holds the box or the label without a lock."""
        at, listed = round(time.time() * 1000), ",".join(str(int(f)) for f in fields)
        why = f"'reason',{lit(reason)}"
        val_map = dict(values) if values is not None else ({Field.GRAPHEME: value} if value is not None else {})
        if val_map:
            cases = " ".join(f"WHEN {int(f)} THEN {lit(v)}" for f, v in val_map.items())
            new_val_sql = f"CASE l.field {cases} END"
        else:
            new_val_sql = "NULL"
        lock_guard = self._no_newer_lock_sql(cid, fields)
        full_cond = f"({condition}) AND {lock_guard}"
        statements = [
            (f"INSERT INTO field_lock_audit(crop,field,action,old_cut,new_cut,old_value,new_value,actor,submission,reason,at) "
             f"SELECT l.crop,l.field,'override',l.cut,{lit(new_cut)},l.verified_value,{new_val_sql},'publish',"
             f"l.submission,json_object({why},'by',l.actor,'at',l.at),{at} "
             f"FROM crop_field_locks l WHERE l.crop={cid} AND l.field IN ({listed}) AND ({full_cond});")]
        if (field := fields[0]) in (Field.BBOX, Field.GRAPHEME):
            old = "json_quote(g.text)" if field == Field.GRAPHEME else "NULL"
            labelled = " AND c.char IS NOT NULL" if field == Field.GRAPHEME else ""
            flag_new_val = val_map.get(field, value)
            statements.append(
                f"INSERT INTO field_lock_audit(crop,field,action,old_cut,new_cut,old_value,new_value,actor,submission,reason,at) "
                f"SELECT c.id,{int(field)},'override',c.cut,{lit(new_cut)},{old},{lit(flag_new_val)},'publish',s.key,"
                f"json_object({why},'by',a.key,'at',e.at,'flag',CASE WHEN c.state={FLAGGED} THEN 'review' ELSE 'forms' END),{at} FROM crops c LEFT JOIN graphemes g ON g.id=c.char "
                f"LEFT JOIN events e ON e.id={LAST_VERDICT} LEFT JOIN actors a ON a.id=e.actor LEFT JOIN submissions s ON s.id=e.submission "
                f"WHERE c.id={cid}{labelled} AND {negative_verdict_sql('c')} "
                f"AND NOT EXISTS (SELECT 1 FROM crop_field_locks l WHERE l.crop=c.id AND l.field IN ({listed})) AND ({full_cond});")
        statements.append(f"DELETE FROM crop_field_locks WHERE crop={cid} AND field IN ({listed}) AND ({full_cond});")
        return statements

    def _label_json(self, char):
        """A grapheme id's text as a lock holds it."""
        row = char is not None and self.atlas.execute("SELECT text FROM graphemes WHERE id=?", (char,)).fetchone()
        return encode_lock_value(row[0]) if row else None

    def _style_json(self, style_code):
        """A style code's key as a lock holds it."""
        row = style_code is not None and self.atlas.execute("SELECT key FROM codes WHERE field='style' AND code=?", (style_code,)).fetchone()
        return encode_lock_value(row[0]) if row else None

    def restore_lock(self, cid, field, lock, char=None, cut=None):
        """A person's lock put back beside the value it held (undo.py), where the crop took that value."""
        if field == Field.GRAPHEME:
            took = f" AND c.char IS {lit(char)}"
        elif field == Field.BBOX and cut is not None:
            took = f" AND c.cut IS {lit(cut)}"
        else:
            took = ""
        at = round(time.time() * 1000)
        inserted = (f"EXISTS (SELECT 1 FROM crop_field_locks l WHERE l.crop=c.id AND l.field={int(field)} "
                    f"AND l.cut=c.cut AND l.revision=c.revision AND l.at IS {lit(lock['at'])} "
                    f"AND l.actor IS {lit(lock['by'])} AND l.submission IS {lit(lock['submission'])})")
        self.restore_sql += [
            (f"INSERT INTO crop_field_locks(crop,field,cut,revision,verified_value,actor,submission,at) SELECT c.id,{int(field)},c.cut,c.revision,"
             f"{lit(lock['value'])},{lit(lock['by'])},{lit(lock['submission'])},{lit(lock['at'])} FROM crops c WHERE c.id={cid}{took} "
             "ON CONFLICT(crop,field) DO NOTHING;"),
            (f"INSERT INTO field_lock_audit(crop,field,action,old_cut,new_cut,old_value,new_value,actor,submission,reason,at) "
             f"SELECT c.id,{int(field)},'lock',NULL,c.cut,NULL,{lit(lock['value'])},'publish',{lit(lock['submission'])},"
             f"json_object('reason','undo','by',{lit(lock['by'])},'at',{lit(lock['at'])}),{at} FROM crops c WHERE c.id={cid}{took} AND {inserted};")]

    def has(self, table, key, value):
        return self.atlas.execute(f"SELECT 1 FROM {table} WHERE {key}=?", (value,)).fetchone() is not None

    def emit(self, table, cols, values, page=None):
        (self.page_sql[page] if page else self.head).append(insert(table, cols, values))
        self.atlas.execute(f"INSERT INTO {table}({','.join(cols)}) VALUES({','.join('?' * len(cols))})", values)

    def code(self, field, key):
        if key is None or key == "":
            return None
        row = self.ids.execute("SELECT code FROM codes WHERE field=? AND key=?", (field, key)).fetchone()
        if row:
            code = row[0]
        else:
            code = (self.ids.execute("SELECT max(code) FROM codes WHERE field=?", (field,)).fetchone()[0] or 0) + 1
            self.ids.execute("INSERT INTO codes VALUES(?,?,?)", (field, key, code))
        if not self.atlas.execute("SELECT 1 FROM codes WHERE field=? AND code=?", (field, code)).fetchone():
            self.emit("codes", ("field", "code", "key"), (field, code, key))
        return code

    def book(self, key):
        """A book's id, the book added where the site lacks it. A new book takes the title the catalogue
        gives it (`titled`), and a book the site holds with no title takes it once; with `retitle`, a book
        that has another title takes it too."""
        key = key or "unknown"
        title = self.titled.get(key)
        row = self.ids.execute("SELECT id FROM books WHERE key=?", (key,)).fetchone()
        if row:
            bid = row[0]
        else:
            bid = (self.ids.execute("SELECT max(id) FROM books").fetchone()[0] or 0) + 1
            self.ids.execute("INSERT INTO books VALUES(?,?)", (key, bid))
        if not self.has("books", "id", bid):
            self.emit("books", ("id", "key", "title"), (bid, key, title))
        elif title:
            held = self.atlas.execute("SELECT title FROM books WHERE id=?", (bid,)).fetchone()[0]
            if held is None or (self.retitle and held != title):
                # A retitle holds whatever title D1 has, so D1 and the local copy end with the same one.
                untitled = "" if self.retitle else " AND title IS NULL"
                self.head.append(f"UPDATE books SET title={lit(title)} WHERE id={bid}{untitled};")
                self.atlas.execute(f"UPDATE books SET title=? WHERE id=?{untitled}", (title, bid))
                if held is not None:
                    self.retitled[bid] = (held, title)
        return bid

    def grapheme(self, text):
        text = char_text(text)
        if not text:
            return None
        row = self.atlas.execute("SELECT id FROM graphemes WHERE text=?", (text,)).fetchone()
        if row:
            return row[0]
        gid = (self.atlas.execute("SELECT max(id) FROM graphemes").fetchone()[0] or 0) + 1
        self.emit("graphemes", ("id", "text", "head"), (gid, text, None))
        return gid

    def production(self, key):
        key = key or "unknown"
        row = self.atlas.execute("SELECT id FROM productions WHERE key=?", (key,)).fetchone()
        if row:
            return row[0]
        parent = self.production(key.rsplit("/", 1)[0]) if "/" in key else None
        pid = (self.atlas.execute("SELECT max(id) FROM productions").fetchone()[0] or 0) + 1
        self.emit("productions", ("id", "key", "parent"), (pid, key, parent))
        return pid

    def page(self, key, document):
        row = self.ids.execute("SELECT id, book FROM pages WHERE key=?", (key,)).fetchone()
        if row:
            pid, bid = row
        else:
            pid = (self.ids.execute("SELECT max(id) FROM pages").fetchone()[0] or 0) + 1
            bid = self.book(document)
            self.ids.execute("INSERT INTO pages VALUES(?,?,?,0)", (key, pid, bid))
        if not self.has("pages", "id", pid):
            self.emit("pages", ("id", "key", "book", "rev", "next_slot"), (pid, key, bid, 0, 0), page=pid)
        return pid

    def known(self, text_id):
        row = self.ids.execute("SELECT id FROM ids WHERE text=?", (text_id,)).fetchone()
        return row[0] if row else None

    def allocate(self, text_id, page_key, document):
        pid = self.page(page_key, document)
        slot = self.ids.execute("SELECT next_slot FROM pages WHERE id=?", (pid,)).fetchone()[0]
        self.ids.execute("UPDATE pages SET next_slot=next_slot+1 WHERE id=?", (pid,))
        cid = pid * PAGE + slot
        self.ids.execute("INSERT INTO ids VALUES(?,?)", (text_id, cid))
        return cid

    def logical(self, cid):
        """The crop's revision as the store counts it, in the local copy (`LOGICAL`); a dry run over a copy
        without migration 0016 counts its revision less the events the store never counts."""
        return self.atlas.execute(f"SELECT {logical_sql(self.atlas)} FROM crops c WHERE c.id=?", (cid,)).fetchone()[0]

    def page_key(self, pid):
        return self.ids.execute("SELECT key FROM pages WHERE id=?", (pid,)).fetchone()[0]

    def crop(self, given, bundle, catalogue_revision, review_columns, suspect=None, restored=False, retired_at=None,
             *, settling_redraw=None):
        """`given` holds the columns the catalogue carries; the rest keep their value (or DEFAULTS when
        new). review_columns: whether the catalogue speaks for the review-owned columns."""
        cid, pid = given["id"], given["id"] // PAGE
        old = self.atlas.execute("SELECT * FROM crops WHERE id=?", (cid,)).fetchone()
        row = {c: (old[c] if old else DEFAULTS.get(c)) for c in CROP_COLS}
        row.update({c: v for c, v in given.items() if v is not KEEP})
        # A catalogue knows no marks: a crop it holds pending keeps the seen or hard mark it has on the site,
        # now that a publication speaks against the revision less its marks.
        if old and old["state"] in MARK_STATES and row["state"] == PENDING:
            row["state"] = old["state"]
        # A flag stands until a person settles it, whatever state the catalogue gives: only a new box answers it.
        if old and self.has_locks and "cut" not in given and old["state"] == self.flagged and row["state"] != old["state"]:
            row["state"] = old["state"]
        # A re-cut releases the crop's locks, and one on its style does not open the style for that.
        if old and int(Field.STYLE) in self.held.get(cid, {"locks": {}})["locks"] and not self.may_replace(cid, Field.STYLE):
            row["style"] = old["style"]
        if suspect is not None:
            row["flags"] = (row["flags"] & ~SUSPECT) | (SUSPECT if suspect else 0)
        changed = []
        page_changed = False
        if old is None:
            if self.stage_stamps:
                populated = {
                    "cutter": True,
                    "ocr": row.get("char") is not None,
                    "form": row.get("form") is not None or row.get("cluster") is not None,
                    "style": row.get("style") is not None,
                }
                active_stages = [s for s in sorted(self.stage_stamps) if populated.get(s)]
                extra_cols = tuple(STAGE_RUN_COLUMNS[s] for s in active_stages)
                all_cols = CROP_COLS + extra_cols
                local_vals = tuple(row[c] for c in CROP_COLS) + tuple(
                    self.stage_runs[s] for s in active_stages
                )
                d1_vals = ",".join(
                    [lit(row[c]) for c in CROP_COLS]
                    + [run_id_subquery(self.stage_stamps[s]) for s in active_stages]
                )
                self.page_sql[pid].append(f"INSERT INTO crops({','.join(all_cols)}) VALUES({d1_vals});")
                self.atlas.execute(
                    f"INSERT INTO crops({','.join(all_cols)}) VALUES({','.join('?' * len(all_cols))})",
                    local_vals,
                )
            else:
                self.emit("crops", CROP_COLS, tuple(row[c] for c in CROP_COLS), page=pid)
            if restored:
                # A crop put back keeps the events of its earlier life. Its revision is a new one, above every
                # revision it had: the catalogue's, every event's and the one it was retired at (its retired
                # entry's; main() refuses a restore without it). A publication event there, holding all it
                # set, is the boundary no view or undo from before crosses; the store's revision is recorded at it.
                self.page_sql[pid] += [
                    (f"UPDATE crops SET revision=max({catalogue_revision},{int(retired_at)},"
                     f"(SELECT coalesce(max(revision),0) FROM events WHERE crop={cid}))+1 WHERE id={cid};"),
                    (f"INSERT OR IGNORE INTO events(crop,revision,cut,gen,actor,submission,at,kind,label,state,quiz,published) SELECT id,revision,"
                     f"cut,(SELECT gen FROM generation WHERE id=0),0,0,{round(time.time() * 1000)},{PUBLISHED},char,state,quiz,{EVERYTHING} "
                     f"FROM crops WHERE id={cid};"),
                    (f"INSERT INTO review_revisions(crop,revision,at) SELECT id,{catalogue_revision},revision FROM crops "
                     f"WHERE id={cid} ON CONFLICT(crop) DO UPDATE SET revision=excluded.revision,at=excluded.at;")]
                for statement in self.page_sql[pid][-3:]:
                    self.atlas.execute(statement)
                self.guarded.append(cid)
        else:
            logical = self.logical(cid)
            speaks = review_columns and catalogue_revision >= logical
            if review_columns and not speaks:
                self.stale.append(cid)
            changed = [c for c in CROP_COLS[1:] if c not in ("revision", "shuffle", "bumps") and old[c] != row[c]
                       and (c not in REVIEW_OWNED or speaks)]
            # A crop D1 last answered as keeping a reviewer's style: the local row is D1's, not the publication's.
            marked = self.has("reviewer_styles", "crop", cid)
            if speaks and (old["style"] != row["style"] or marked):
                # The style the publication gives the crop, which taking a reviewer's style back returns to: sent when
                # it moved, or when the local copy holds a reviewer's style in its place.
                self.base_styles.append((cid, row["style"]))
            # A crop's script category belongs to its character: a review on the site sets the two together.
            # The catalogue's category is taken only where the catalogue speaks for the character; a crop that
            # keeps a review's character, or the form a decision moved it to, keeps the category beside it.
            # Where the character changes too, the category goes to D1 in the statement that sets the
            # character, under its guard.
            if "category" in changed and not speaks:
                changed.remove("category")
                row["category"] = old["category"]
            # So does the family, so a label D1 keeps never parts from it.
            with_char = [c for c in ("category", "family") if c in changed and "char" in changed]
            own = [c for c in changed if c not in REVIEW_OWNED and c != "cut" and c not in with_char]
            reviewed = [c for c in changed if c in REVIEW_OWNED]
            if own:
                own_sets = [f"{c}={lit(row[c])}" for c in own]
                if ("form" in own or "cluster" in own) and (form_stamp := self._stage_stamp("form")):
                    col, run_id, subq = form_stamp
                    own_sets.append(f"{col}={subq}")
                    row[col] = run_id
                    changed.append(col)
                self.page_sql[pid].append(f"UPDATE crops SET {','.join(own_sets)} WHERE id={cid};")
            # A change to a field a review decides (char, state, kind, quiz, flags) or to the cut moves the
            # crop's revision on with a boundary (visible_change); a style, a document's fact, does not. A new
            # cut always applies, as the bundle carries it, and leaves the store's revision as it is; a
            # review-owned change applies only while nobody has reviewed the crop since the revision the
            # mirror holds, and records the catalogue's revision.
            base = old["revision"]
            recut_blocked = False
            if "cut" in changed:
                if self.has_locks and not settling_redraw and not self.may_replace(cid, Field.BBOX):
                    local_cut_ok = self.atlas.execute(
                        f"SELECT {cut_writable_sql('c')} FROM crops c WHERE c.id=?", (cid,)
                    ).fetchone()
                    if local_cut_ok is not None and not local_cut_ok[0]:
                        recut_blocked = True
                        changed.remove("cut")
                        row["cut"] = old["cut"]
                        self.skipped_locked.append((cid, bundle.get("id"), "recut"))
                    else:
                        cut_sets = {"cut": str(row["cut"])}
                        if cutter_stamp := self._stage_stamp("cutter"):
                            col, run_id, subq = cutter_stamp
                            cut_sets[col] = subq
                            row[col] = run_id
                            changed.append(col)
                        cut_where = f"FROM crops c WHERE c.id={cid} AND {cut_writable_sql('c')}"
                        self.page_sql[pid] += visible_change(cut_sets, cut_where)
                        base += 1
                        self.guarded.append(cid)
                else:
                    recut_fields = (Field.BBOX, Field.GRAPHEME, Field.FORM, Field.STYLE)
                    recut_guard = ""
                    if self.has_locks and not settling_redraw:
                        recut_vals = {Field.BBOX: encode_lock_value(bundle.get("box"))}
                        if "char" in reviewed:
                            recut_vals[Field.GRAPHEME] = self._label_json(row["char"])
                        if "style" in reviewed:
                            recut_vals[Field.STYLE] = self._style_json(row["style"])
                        self.page_sql[pid] += self._override_audit_sql(
                            cid, recut_fields,
                            reason="recut",
                            condition=f"EXISTS (SELECT 1 FROM crops c WHERE c.id={cid} AND c.revision={base})",
                            values=recut_vals,
                            new_cut=row["cut"],
                        )
                        if not self.force_override_human:
                            recut_guard = f" AND c.revision={base} AND {self._no_newer_lock_sql(cid, recut_fields)}"
                    cut_sets = {"cut": str(row["cut"])}
                    if not settling_redraw and (cutter_stamp := self._stage_stamp("cutter")):
                        col, run_id, subq = cutter_stamp
                        cut_sets[col] = subq
                        row[col] = run_id
                        changed.append(col)
                    cut_where = f"FROM crops c WHERE c.id={cid}{recut_guard}"
                    if settling_redraw:
                        # Only while the box waiting on the site is the one cut: a box drawn since keeps its own cut to come.
                        x, y, w, h = (int(settling_redraw[k]) for k in "xywh")
                        cut_where += (f" AND EXISTS (SELECT 1 FROM reviews _r WHERE _r.crop=c.id AND _r.x={x} AND _r.y={y} "
                                      f"AND _r.w={w} AND _r.h={h})")
                    self.page_sql[pid] += visible_change(cut_sets, cut_where)
                    base += 1
                    self.guarded.append(cid)
            decided = [c for c in reviewed if c != "style"]
            row["revision"] = base + (1 if decided else 0)
            if row["revision"] != old["revision"]:
                changed.append("revision")
            if speaks and decided:
                sets = {c: lit(row[c]) for c in decided} | {c: lit(row[c]) for c in with_char}
                decided_guard = ""
                if "char" in decided and (ocr_stamp := self._stage_stamp("ocr")):
                    col, run_id, subq = ocr_stamp
                    sets[col] = subq
                    row[col] = run_id
                    changed.append(col)
                if self.has_locks and "char" in decided:
                    if self.may_replace(cid, Field.GRAPHEME):
                        self.page_sql[pid] += self._override_audit_sql(
                            cid, (Field.GRAPHEME,), reason="relabel", value=self._label_json(row["char"]),
                            condition=f"EXISTS (SELECT 1 FROM crops c WHERE c.id={cid} AND c.revision={base})",
                        )
                        decided_guard = f" AND {self._no_newer_lock_sql(cid, (Field.GRAPHEME,))}"
                    else:
                        decided_guard = f" AND {field_writable_sql('c', Field.GRAPHEME)}"
                self.page_sql[pid] += visible_change(
                    sets, f"FROM crops c WHERE c.id={cid} AND c.revision={base}{decided_guard}", catalogue_revision
                )
                self.guarded.append(cid)
            elif speaks and (reviewed or catalogue_revision != logical):
                page_changed = True
                if catalogue_revision != logical:
                    # The store's revision for the crop from here on, at the crop's own revision.
                    self.page_sql[pid].append(
                        f"INSERT INTO review_revisions(crop,revision,at) SELECT id,{catalogue_revision},{base} FROM crops "
                        f"WHERE id={cid} AND revision={base} ON CONFLICT(crop) DO UPDATE SET revision=excluded.revision,at=excluded.at;")
                if decided:
                    decided_guard = ""
                    decided_sets = [f"{c}={lit(row[c])}" for c in decided]
                    if "char" in decided and (ocr_stamp := self._stage_stamp("ocr")):
                        col, run_id, subq = ocr_stamp
                        decided_sets.append(f"{col}={subq}")
                        row[col] = run_id
                        changed.append(col)
                    if self.has_locks and "char" in decided:
                        if self.may_replace(cid, Field.GRAPHEME):
                            self.page_sql[pid] += self._override_audit_sql(
                                cid, (Field.GRAPHEME,), reason="relabel", value=self._label_json(row["char"]),
                                condition=f"EXISTS (SELECT 1 FROM crops c WHERE c.id={cid} AND c.revision={base})",
                            )
                            decided_guard = f" AND {self._no_newer_lock_sql(cid, (Field.GRAPHEME,))}"
                        else:
                            decided_guard = f" AND {field_writable_sql('crops', Field.GRAPHEME)}"
                    self.page_sql[pid].append(f"UPDATE crops SET {','.join(decided_sets)} "
                                              f"WHERE id={cid} AND revision={base}{decided_guard};")
                self.guarded.append(cid)
            if speaks and ("style" in reviewed or marked):
                # A style moves no revision. A crop a reviewer gave one on the site keeps it, which only D1 knows:
                # the store does not count that event, and the local copy may not hold it. One the read-back found
                # keeping a reviewer's style is sent the publication's even when its local row shows no change, since
                # the reviewer may have taken theirs back since; it is read back again either way. No page changes, and
                # no revision guard: what a reviewer decided about the style is OWN_STYLE, and a re-cut or a mark
                # reset sent before it moves the revision.
                style_stamp = self._stage_stamp("style")
                style_set = f"style={lit(row['style'])}" + (f",{style_stamp[0]}={style_stamp[2]}" if style_stamp else "")
                if style_stamp and "style" in reviewed:
                    row[style_stamp[0]] = style_stamp[1]
                    changed.append(style_stamp[0])
                if self.has_locks and self.may_replace(cid, Field.STYLE):
                    style_guard = self._no_newer_style_sql(cid)
                    self.style_rows += self._override_audit_sql(
                        cid, (Field.STYLE,), reason="style",
                        condition=f"EXISTS (SELECT 1 FROM crops c WHERE c.id={cid} AND c.style IS NOT {lit(row['style'])}) AND {style_guard}",
                        values={Field.STYLE: self._style_json(row["style"])},
                    )
                    self.style_rows.append(
                        f"UPDATE crops AS c SET {style_set} WHERE c.id={cid} "
                        f"AND c.style IS NOT {lit(row['style'])} AND {style_guard};"
                    )
                else:
                    style_lock = f" AND {field_writable_sql('c', Field.STYLE)}" if self.has_locks else ""
                    self.style_rows.append(
                        f"UPDATE crops AS c SET {style_set} WHERE c.id={cid} "
                        f"AND NOT {OWN_STYLE}{style_lock} AND c.style IS NOT {lit(row['style'])};"
                    )
                if not self.guarded or self.guarded[-1] != cid:
                    self.guarded.append(cid)
            if old["kind"] == 1 and given.get("kind") == 1 and not review_columns and "char" in given:
                # A followed glyph retains its character; the incoming character becomes the base
                # restored when its decision is withdrawn. Stage exactly what the remote guards allow,
                # since the run projection below reads these local crops.
                upstream = row["char"]
                base = self.atlas.execute("SELECT char FROM form_bases WHERE crop=?", (cid,)).fetchone()
                # The legacy drain retained bases after withdrawal. Once no decision is active, a
                # publication supplies the new upstream character, so that old base can be released.
                active = ACTIVE_DECISION
                if base is not None and not self.atlas.execute(f"SELECT {active}", (cid,)).fetchone()[0]:
                    self.page_sql[pid].append(f"DELETE FROM form_bases WHERE crop={cid} AND NOT {active.replace('?', str(cid))};")
                    self.atlas.execute("DELETE FROM form_bases WHERE crop=?", (cid,))
                    base = None
                    page_changed = True
                base_changed = base is not None and base[0] != upstream
                crop_changed = (
                    base is None
                    and (self.may_replace(cid, Field.GRAPHEME) or self.logical(cid) == 0)
                    and old["char"] != upstream
                )
                if base_changed or crop_changed:
                    self.page_sql[pid].append(f"UPDATE form_bases SET char={lit(upstream)} WHERE crop={cid} AND char IS NOT {lit(upstream)};")
                    self.atlas.execute("UPDATE form_bases SET char=? WHERE crop=?", (upstream, cid))
                    # An unreviewed glyph takes the new character a revision on, so no view from before stands. It
                    # has no review to protect, so no event records it, and `bumps` keeps the store's count.
                    ocr_stamp = self._stage_stamp("ocr")
                    corpus_char_set = f"char={lit(upstream)},revision=revision+1,bumps=bumps+1" + (
                        f",{ocr_stamp[0]}={ocr_stamp[2]}" if ocr_stamp else ""
                    )
                    if self.has_locks and self.may_replace(cid, Field.GRAPHEME):
                        corpus_rev = old["revision"]
                        corpus_nl = self._no_newer_lock_sql(cid, (Field.GRAPHEME,))
                        self.page_sql[pid] += self._override_audit_sql(
                            cid, (Field.GRAPHEME,), reason="corpus-char", value=self._label_json(upstream),
                            condition=(
                                f"EXISTS (SELECT 1 FROM crops c WHERE c.id={cid} AND c.revision={corpus_rev} "
                                f"AND NOT EXISTS (SELECT 1 FROM form_bases WHERE crop={cid}))"
                            ),
                        )
                        self.page_sql[pid].append(
                            f"UPDATE crops SET {corpus_char_set} WHERE id IN "
                            f"(SELECT c.id FROM crops c WHERE c.id={cid} AND c.revision={corpus_rev} "
                            f"AND NOT EXISTS (SELECT 1 FROM form_bases WHERE crop={cid}) AND {corpus_nl});"
                        )
                    else:
                        corpus_guard = f" AND {field_writable_sql('c', Field.GRAPHEME)}" if self.has_locks else ""
                        self.page_sql[pid].append(f"UPDATE crops SET {corpus_char_set} WHERE id IN "
                                                  f"(SELECT c.id FROM crops c WHERE c.id={cid} AND {LOGICAL}=0 "
                                                  f"AND NOT EXISTS (SELECT 1 FROM form_bases WHERE crop={cid}){corpus_guard});")
                    self.guarded.append(cid)
                    # Conditional row writes travel with the page even when only its base changed.
                    page_changed = True
                if crop_changed:
                    changed.append("char")
                    row["revision"], row["bumps"] = old["revision"] + 1, old["bumps"] + 1
                    changed += ["revision", "bumps"]
                    if ocr_stamp := self._stage_stamp("ocr"):
                        row[ocr_stamp[0]] = ocr_stamp[1]
                        changed.append(ocr_stamp[0])
                else:
                    row["char"] = old["char"]
            if "char" in changed:
                self.relabelled.append(cid)
            if changed:
                self.atlas.execute(f"UPDATE crops SET {','.join(f'{c}=?' for c in changed)} WHERE id=?",
                                   [row[c] for c in changed] + [cid])
            if recut_blocked:
                return
        bundle = {k: v for k, v in bundle.items() if v is not None}
        self.touched_pages[pid][cid % PAGE] = (bundle, old is None or bool(changed) or page_changed)

    def unmark(self, cid):
        """A crop re-cut while marked seen or hard: rounds showed or skipped its old box, so at the new
        cut it is pending again, one revision on, with an event recording it, as the old site judged
        marks against the current box. Only while it still holds a mark, so a review since stands."""
        pid, held = cid // PAGE, f"state IN ({','.join(map(str, MARK_STATES))})"
        self.page_sql[pid] += [
            (f"INSERT INTO events(crop, revision, cut, gen, actor, submission, at, kind, label, state) SELECT id, revision + 1, cut, "
             f"(SELECT gen FROM generation WHERE id = 0), 0, 0, {round(time.time() * 1000)}, {RECUT_KIND}, char, {PENDING} "
             f"FROM crops WHERE id = {cid} AND {held};"),
            f"UPDATE reviews SET state = {PENDING} WHERE crop = {cid} AND {held};",
            f"UPDATE crops SET state = {PENDING}, revision = revision + 1 WHERE id = {cid} AND {held};"]
        self.guarded.append(cid)
        # A state the catalogue sets has taken the mark already, and nothing moves here.
        if self.atlas.execute(f"SELECT {held} FROM crops WHERE id=?", (cid,)).fetchone()[0]:
            self.unmarked.add(cid)

    def settle_redraw(self, cid, box, new_cut=None):
        """A crop re-cut to the box a reviewer redrew on the site: the redraw is published, so the review
        stops holding it as pending (`box_pending`, and the cut claims name). A box redrawn again since
        differs from the one cut, and stays pending for the next publication.

        When `crop_field_locks` is present, carry the bbox lock to `new_cut` and invalidate (delete +
        audit) any grapheme/form/style locks anchored to older cuts, guarded on the pending redraw box."""
        x, y, w, h = (int(box[k]) for k in "xywh")
        pid = cid // PAGE
        if self.has_locks and new_cut is not None:
            at = round(time.time() * 1000)
            box_json = encode_lock_value({"x": x, "y": y, "w": w, "h": h})
            pending_match = (
                f"EXISTS (SELECT 1 FROM reviews r WHERE r.crop={cid} AND r.x={x} AND r.y={y} AND r.w={w} AND r.h={h})"
            )
            stmts = [
                (f"INSERT INTO field_lock_audit(crop,field,action,old_cut,new_cut,old_value,new_value,actor,submission,reason,at) "
                 f"SELECT crop,field,'carry',cut,{new_cut},verified_value,{lit(box_json)},'publish',NULL,'redraw-settled',{at} "
                 f"FROM crop_field_locks WHERE crop={cid} AND field={int(Field.BBOX)} AND cut<{new_cut} AND {pending_match};"),
                (f"UPDATE crop_field_locks SET cut={new_cut},verified_value={lit(box_json)},at={at} "
                 f"WHERE crop={cid} AND field={int(Field.BBOX)} AND cut<{new_cut} AND {pending_match};"),
                (f"INSERT INTO field_lock_audit(crop,field,action,old_cut,new_cut,old_value,new_value,actor,submission,reason,at) "
                 f"SELECT crop,field,'invalidate',cut,{new_cut},verified_value,NULL,'publish',NULL,'redraw-cut-changed',{at} "
                 f"FROM crop_field_locks WHERE crop={cid} AND field IN (1,2,3) AND cut<{new_cut} AND {pending_match};"),
                f"DELETE FROM crop_field_locks WHERE crop={cid} AND field IN (1,2,3) AND cut<{new_cut} AND {pending_match};",
            ]
            self.page_sql[pid] += stmts
            for s in stmts:
                self.atlas.execute(s)
        self.page_sql[pid].append(
            f"UPDATE reviews SET x=NULL,y=NULL,w=NULL,h=NULL WHERE crop={cid} AND x={x} AND y={y} AND w={w} AND h={h};")

    def vote_slots(self, pid):
        if pid not in self.votes:
            self.votes[pid] = votes.read(OUT / "votes", pid)
        return self.votes[pid]

    def vote(self, cid, cut, visual, context):
        """The crop's votes for its cut from the catalogue's readings; its page object changes only when
        they differ."""
        key, stored = votes.visual(visual)
        new = votes.entry(cut, self.code("models", key), stored, votes.context(context))
        slots, slot = self.vote_slots(cid // PAGE), cid % PAGE
        existing = slots.get(slot)
        if existing and existing.get("cut") == cut and existing.get("edition"):
            if new is None:
                new = {"cut": cut, "models": None, "edition": existing["edition"]}
            else:
                new = {**new, "edition": existing["edition"]}
        if existing == new:
            return
        if new is None:
            del slots[slot]
        else:
            slots[slot] = new
        self.voted.add(cid // PAGE)

    def retire(self, cid, text_id, mirror_revision, withdrawn=False):
        pid = cid // PAGE
        # Naming a crop's box in `replaces` opens a re-cut and no removal, which could not be undone.
        if self.has_locks and not self.force_override_human:
            writable = self.atlas.execute(
                f"SELECT {cut_writable_sql('c')} FROM crops c WHERE c.id=?", (cid,)
            ).fetchone()
            if writable is not None and not writable[0]:
                self.skipped_locked.append((cid, text_id, "retire"))
                return
        # The entry keeps the crop's cut, so a crop put back continues from it.
        cut = self.atlas.execute("SELECT cut FROM crops WHERE id=?", (cid,)).fetchone()["cut"]
        if self.has_locks and self.force_override_human:
            self.page_sql[pid] += self._override_audit_sql(
                cid, (Field.BBOX, Field.GRAPHEME, Field.FORM, Field.STYLE),
                reason="retire",
                condition=f"EXISTS (SELECT 1 FROM crops c WHERE c.id={cid} AND c.revision={mirror_revision})",
            )
            self.page_sql[pid].append(f"DELETE FROM crops WHERE id={cid} AND revision={mirror_revision};")
        elif self.has_locks:
            self.page_sql[pid].append(
                f"DELETE FROM crops WHERE id={cid} AND revision={mirror_revision} AND {cut_writable_sql('crops')};"
            )
        else:
            self.page_sql[pid].append(f"DELETE FROM crops WHERE id={cid} AND revision={mirror_revision};")
        if self.vote_slots(pid).pop(cid % PAGE, None) is not None:
            self.voted.add(pid)
        self.atlas.execute("DELETE FROM crops WHERE id=?", (cid,))
        self.guarded.append(cid)
        # A retired entry also keeps the revision it was retired at, which a crop put back goes past; a
        # withdrawn one keeps its id and cut alone.
        kept = WITHDRAWN if withdrawn else {"revision": mirror_revision}
        self.touched_pages[pid][cid % PAGE] = ({"id": text_id, "retired": True, "cut": cut, **kept}, True)


def fits(groups):
    """Stop when a statement is over D1's limit; run before anything is allocated or committed."""
    for group in groups:
        if long := [s for s in group if len(s.encode()) > STATEMENT_BYTES]:
            sys.exit(f"a statement of {len(long[0].encode())} bytes is over D1's limit, nothing sent: {long[0][:200]}")


def write_parts(run, name, groups):
    """Groups of statements in files of at most PART_BYTES (a group larger than that is a part of its
    own); a group is never split. Each file carries its own stamp and is applied in order."""
    fits(groups)
    parts, current, size = [], [], 0
    for group in groups:
        n = sum(len(s.encode()) + 1 for s in group)
        if current and size + n > PART_BYTES:
            parts.append(current)
            current, size = [], 0
        current += group
        size += n
    if current:
        parts.append(current)
    for k, part in enumerate(parts):
        stamp = f"{run.name}.{name}.{k:04}"
        (run / f"{name}-{k:04}.sql").write_text(
            "\n".join(part) + f"\nINSERT INTO imports(stamp, at) VALUES({lit(stamp)}, unixepoch());\n")
    return len(parts)


def journal(run):
    path = run / "journal"
    return path.read_text().split("\n") if path.exists() else []


def mark(run, line):
    with (run / "journal").open("a") as f:
        f.write(line + "\n")


# A crop's tally cell as the Worker keys it (`applyStatements` in routes/review.ts).
TALLY_CELL = ("c.kind,coalesce(c.char,-1),coalesce(c.family,-1),c.book,coalesce(c.production,-1),coalesce(c.style,-1),"
              "c.state,c.quiz,coalesce((c.year-CASE WHEN c.year<0 THEN 9 ELSE 0 END)/10*10,-1)")


def tally_cell(row):
    """A crop row's tally cell, as TALLY_CELL reads it."""
    return [row["kind"], *(-1 if row[k] is None else row[k] for k in ("char", "family")), row["book"],
            *(-1 if row[k] is None else row[k] for k in ("production", "style")), row["state"], row["quiz"],
            -1 if row["year"] is None else row["year"] // 10 * 10]


_CROP_INDEX_RE = re.compile(
    r"CREATE\s+INDEX\s+(?:IF\s+NOT\s+EXISTS\s+)?(\w+)\s+ON\s+crops\s*\((.*?)\)(?:\s+WHERE\s+([^;]+))?\s*;",
    re.IGNORECASE | re.DOTALL,
)


def _migration_style_indexes():
    """Return {name: where_clause_or_empty} for every crops index holding `style` in migrations-atlas."""
    found = {}
    migrations_dir = CF / "migrations-atlas"
    if not migrations_dir.is_dir():
        return found
    for path in sorted(migrations_dir.glob("*.sql")):
        text = re.sub(r"--[^\n]*", "", path.read_text(encoding="utf-8"))
        for match in _CROP_INDEX_RE.finditer(text):
            name, cols, where = match.group(1), match.group(2), (match.group(3) or "").strip()
            if re.search(r"\bstyle\b", cols):
                found[name] = " ".join(where.split())
    return found


def style_index_entries(atlas, crops):
    """For each index of `crops` that holds `style`, how many of these crops it lists."""
    atlas.execute("CREATE TEMP TABLE IF NOT EXISTS restyle(id INTEGER PRIMARY KEY)")
    atlas.execute("DELETE FROM restyle")
    atlas.executemany("INSERT INTO restyle VALUES(?)", [(c,) for c in crops])
    indexes = {}
    for name, sql in atlas.execute("SELECT name, sql FROM sqlite_master WHERE type='index' AND tbl_name='crops' AND sql IS NOT NULL"):
        head, _, where = sql.partition(" WHERE ")
        if "style" not in head.split("(", 1)[1]:
            continue
        indexes[name] = where.strip()
    for name, where in _migration_style_indexes().items():
        indexes.setdefault(name, where)
    out = {}
    for name, where in sorted(indexes.items()):
        out[name] = atlas.execute("SELECT count(*) FROM crops WHERE id IN (SELECT id FROM restyle)"
                                  + (f" AND ({where})" if where else "")).fetchone()[0]
    return out


def take_row(atlas, cid, row, counted):
    """Put D1's row of one crop in the local copy (`row`, its columns by name), or take the crop out of it
    where D1 holds none (`row` None). `counted` is what D1 counts for the crop, None with no row: the
    revision the store counts (`revision`, LOGICAL), which the next publication speaks against, the crop's
    own revision then (`at`), and whether it keeps a reviewer's style (`own`, OWN_STYLE), which a
    publication leaves as it is."""
    if counted and counted["own"]:
        atlas.execute("INSERT OR IGNORE INTO reviewer_styles VALUES(?)", (cid,))
    else:
        atlas.execute("DELETE FROM reviewer_styles WHERE crop=?", (cid,))
    if counted:
        atlas.execute("INSERT INTO review_revisions(crop,revision,at) VALUES(?,?,?) ON CONFLICT(crop) DO UPDATE "
                      "SET revision=excluded.revision,at=excluded.at", (cid, counted["revision"], counted["at"]))
    if row is None:
        atlas.execute("DELETE FROM crops WHERE id=?", (cid,))
    else:
        row_keys = set(row.keys()) if hasattr(row, "keys") else set()
        prov_cols = tuple(
            c for c in ("bbox_run", "grapheme_run", "form_run", "style_run") if c in row_keys
        )
        cols = CROP_COLS + prov_cols
        updates = ",".join(f"{c}=excluded.{c}" for c in cols[1:])
        atlas.execute(
            f"INSERT INTO crops({','.join(cols)}) VALUES({','.join('?' * len(cols))}) "
            f"ON CONFLICT(id) DO UPDATE SET {updates}",
            [row[c] for c in cols],
        )


# Rows of `absorbing`, and graphemes, one query reads.
ABSORB_CHUNK = 1000


def absorb(atlas, ids):
    """Take what `absorbing` holds into the local copy (`atlas`) and empty it; the number of crops it held.
    A publication of the answers copies there the row of every crop the site changed (answers.py
    `bump`), each with the revision the store counts for it, whether it keeps a reviewer's style, and its
    base where a forms decision moved it (`form_bases`): the local copy holds the base D1 holds or none,
    since `Mirror.crop` stages a followed glyph's change from it. The graphemes the rows name and the
    codes D1 holds go in first, the codes also into the id allocator (`ids`, out/mirror.sqlite), which
    numbers the next code a publish needs; no other grapheme is copied. Everything is read and compared
    before anything is written: an id or code that stands for another text or key here stops the run
    with `absorbing` as it was. `absorbing` is emptied once both local databases have committed, so a
    run that stops anywhere is finished by the next."""
    held, last = [], -1
    while True:
        chunk = query("glyph-atlas-v3", f"SELECT crop, through, row FROM absorbing WHERE crop > {last} ORDER BY crop LIMIT {ABSORB_CHUNK}")
        held += chunk
        if len(chunk) < ABSORB_CHUNK:
            break
        last = chunk[-1]["crop"]
    if not held:
        return 0
    rows = {r["crop"]: json.loads(r["row"]) if r["row"] else None for r in held}
    named = sorted({row[c] for row in rows.values() if row for c in ("char", "family", "base") if row[c] is not None})
    graphemes = [g for i in range(0, len(named), ABSORB_CHUNK)
                 for g in query("glyph-atlas-v3", f"SELECT id, text, head FROM graphemes WHERE id IN ({','.join(map(str, named[i:i + ABSORB_CHUNK]))})")]
    codes = [(c["field"], c["code"], c["key"]) for c in query("glyph-atlas-v3", "SELECT field, code, key FROM codes")]
    clashes, new_graphemes, new_codes, new_ids = [], [], [], []
    for g in graphemes:
        here = [tuple(r) for r in atlas.execute("SELECT id, text FROM graphemes WHERE id=? OR text=?", (g["id"], g["text"]))]
        if any(row != (g["id"], g["text"]) for row in here):
            clashes.append(f"grapheme {g['id']} is {g['text']!r} in D1 and the local copy holds {here}")
        elif not here:
            new_graphemes.append((g["id"], g["text"], g["head"]))
    for code in codes:
        field = code[0]
        here = [tuple(r) for r in atlas.execute("SELECT field, code, key FROM codes WHERE field=? AND (code=? OR key=?)", code)]
        if any(row != code for row in here):
            clashes.append(f"code {code} of D1 is {here} in the local copy")
        elif not here:
            new_codes.append(code)
            # The allocator takes it too, so the next code of its field is numbered after it.
            allocated = [tuple(r) for r in ids.execute("SELECT field, code, key FROM codes WHERE field=? AND (code=? OR key=?)", code)]
            if any(row != code for row in allocated):
                clashes.append(f"code {code} of D1 is {allocated} in out/mirror.sqlite")
            elif not allocated:
                new_ids.append((field, code[2], code[1]))
    if clashes:
        sys.exit(f"glyph-atlas-v3 and the local copy number {len(clashes)} graphemes or codes differently, for example: "
                 f"{clashes[0]}; nothing absorbed, and `absorbing` keeps its {len(held)} crops")
    atlas.execute(REVIEWER_STYLES)
    atlas.executemany("INSERT INTO graphemes(id,text,head) VALUES(?,?,?)", new_graphemes)
    atlas.executemany("INSERT INTO codes(field,code,key) VALUES(?,?,?)", new_codes)
    ids.executemany("INSERT INTO codes(field,key,code) VALUES(?,?,?)", new_ids)
    taken = removed = neither = 0
    for crop, row in rows.items():
        if row is None and not atlas.execute("SELECT 1 FROM crops WHERE id=?", (crop,)).fetchone():
            neither += 1
            continue
        take_row(atlas, crop, row, row and {"revision": row["logical"], "at": row["revision"], "own": row["own_style"]})
        if row and row["based"]:
            atlas.execute("INSERT INTO form_bases(crop,char) VALUES(?,?) ON CONFLICT(crop) DO UPDATE SET char=excluded.char",
                          (crop, row["base"]))
        elif row:
            atlas.execute("DELETE FROM form_bases WHERE crop=?", (crop,))
        taken, removed = taken + (row is not None), removed + (row is None)
    # The allocator first: a code it holds and the local copy lacks is copied again by the next run, and
    # one the local copy alone held would leave the allocator to give its number to another key.
    ids.commit()
    atlas.commit()
    query("glyph-atlas-v3", f"DELETE FROM absorbing WHERE through <= {max(r['through'] for r in held)}")
    print(f"absorbed {len(held)} crops from glyph-atlas-v3: {taken} rows taken, {removed} removed, {neither} in neither "
          f"database, with {len(new_graphemes)} graphemes and {len(new_codes)} codes", flush=True)
    return len(held)


def leftover(migrated=True):
    """Whether `absorbing` holds crops: a publication of the answers copied them and stopped before the
    local copy took them. Every writer that plans against the local copy takes them first (`absorb`), so
    its plan stands on the site's rows and no row it writes is replaced by an older one of theirs. A
    caller that applies no migration asks first whether D1 has the table (`migrated` false)."""
    return bool((migrated or query("glyph-atlas-v3", "SELECT name FROM sqlite_master WHERE name='absorbing'"))
                and query("glyph-atlas-v3", "SELECT crop FROM absorbing LIMIT 1"))


def deliver(m, run, *, no_runs=False):
    """Finish a publish whose ids are allocated. Every step can run again: bundles to R2, then each
    part to D1, then the same part to the local copy, in order; then the guarded rows are read back."""
    skip_runs = no_runs or (run / "no-runs").exists()
    # Image places first, so no crop is listed before its image can be served. The local shards change
    # only here, in a run recorded as pending, so a run that stopped before leaves none for the next.
    if "media merged" not in journal(run):
        if (run / "media.json").exists():
            media_map.merge(json.loads((run / "media.json").read_text()))
        if (run / "unmapped.json").exists():
            media_map.remove(json.loads((run / "unmapped.json").read_text()))
        mark(run, "media merged")
    media_map.send(upload)
    if "uploaded" not in journal(run):
        upload(sorted((run / "pages").iterdir()))
        mark(run, "uploaded")
    targets = (("glyph-atlas-v3", "atlas", m.atlas),) if skip_runs else (
        ("glyph-atlas-v3", "atlas", m.atlas),
        ("glyph-atlas-v3-runs", "runs", m.runs),
    )
    for database, name, local in targets:
        for part in sorted(run.glob(f"{name}-*.sql")):
            stamp = f"{run.name}.{name}.{part.stem.rsplit('-', 1)[1]}"
            if local.execute("SELECT 1 FROM imports WHERE stamp=?", (stamp,)).fetchone():
                continue
            if not send(database, part, stamp):
                sys.exit(f"{part.name} did not apply; rerun to finish {run.name}")
            local.executescript("BEGIN;\n" + part.read_text() + "COMMIT;\n")
        if name == "atlas" and "read back" not in journal(run):
            sent = json.loads((run / "flags.json").read_text()) if (run / "flags.json").exists() else {}
            texts = {m.known(i): i for i in sent.get("flagged", [])}
            flagged, kept = sorted(texts), []
            # Each flagged glyph's tally cell as the local copy counts it now, before D1's rows replace its own.
            counted = {cid: tally_cell(row) for cid in flagged
                       if (row := m.atlas.execute("SELECT * FROM crops WHERE id=?", (cid,)).fetchone())}
            # A guarded change D1 refused (the crop was reviewed meanwhile) leaves D1's row; take it.
            guarded, refused = json.loads((run / "guarded.json").read_text()), []
            # Restyled crops moved their local tally cells as the local copy's rows stood; one whose row
            # D1 holds otherwise moves on to the cell of D1's row.
            restyled = set(json.loads((run / "restyled.json").read_text())) if (run / "restyled.json").exists() else set()
            # 1,000 ids a query (about 8 KB of SQL), so a publish of many crops reads back in few queries.
            for i in range(0, len(guarded), 1000):
                chunk = guarded[i:i + 1000]
                found = {r["id"]: r for r in query(database, f"SELECT * FROM crops WHERE id IN ({','.join(map(str, chunk))})")}
                # The revision D1 counts for each crop as the store does, which the next publication speaks against,
                # and whether it keeps a reviewer's style. One query, so the read-back adds no round trip.
                logical = {r["id"]: r for r in query(database, f"SELECT c.id,c.revision AS at,{LOGICAL} AS revision,{OWN_STYLE} AS own "
                                                              f"FROM crops c WHERE c.id IN ({','.join(map(str, chunk))})")}
                for cid in chunk:
                    local = m.atlas.execute("SELECT * FROM crops WHERE id=?", (cid,)).fetchone()
                    # The local copy holds what the publication meant D1 to have; any column D1 holds otherwise was
                    # kept by a write since (a revision alone can coincide with one).
                    if (cid in found) != (local is not None) or (local and any(found[cid][c] != local[c] for c in CROP_COLS)):
                        refused.append(cid)
                    if cid in restyled:
                        before, now = local and tally_cell(local), cid in found and tally_cell(found[cid])
                        for cell, step in ((before, -1), (now, 1)):
                            if cell and before != now:
                                m.atlas.execute("INSERT INTO tally(gen,kind,char,family,book,production,style,state,quiz,decade,n) "
                                                "SELECT gen,?,?,?,?,?,?,?,?,?,? FROM generation WHERE id=0 "
                                                "ON CONFLICT DO UPDATE SET n=n+excluded.n", [*cell, step])
                    take_row(m.atlas, cid, found.get(cid), logical.get(cid))
            # A flagged glyph's corpus row, finding, overlay and events as D1 holds them: a flag D1 refused
            # (a round or a review wrote about the glyph first) leaves D1's rows.
            # Every flagged crop's local rows go before any of D1's come in.
            for i in range(0, len(flagged), 200):
                for table in FLAG_TABLES:
                    m.atlas.execute(f"DELETE FROM {table} WHERE crop IN ({','.join(map(str, flagged[i:i + 200]))})")
            for i in range(0, len(flagged), 200):
                ids, chunk = flagged[i:i + 200], ",".join(map(str, flagged[i:i + 200]))
                for table in FLAG_TABLES:
                    found = query(database, f"SELECT * FROM {table} WHERE crop IN ({chunk})")
                    if table == "events":
                        # Flagged by this publish: D1 holds the event it wrote, at its time.
                        d1_mine = {r["crop"] for r in found if r["at"] == sent["at"]}
                        take_events(m.atlas, database, found)
                        continue
                    cols = [c[1] for c in m.atlas.execute(f"PRAGMA table_info({table})")]
                    m.atlas.executemany(f"INSERT INTO {table}({','.join(cols)}) VALUES({','.join('?' * len(cols))})",
                                        [[r.get(c) for c in cols] for r in found])
                for cid in ids:
                    if cid in d1_mine:
                        # Flagged: its revision moved on in D1 by the flag, which is no newer review.
                        refused = [c for c in refused if c != cid]
                    else:
                        kept.append(texts[cid])
                        if cid not in refused:
                            refused.append(cid)
                    # The local tally follows the crop's row: out of the cell it counted, into its row's now.
                    row = m.atlas.execute("SELECT * FROM crops WHERE id=?", (cid,)).fetchone()
                    before, now = counted.get(cid), tally_cell(row) if row else None
                    for cell, step in ((before, -1), (now, 1)):
                        if cell is not None and before != now:
                            m.atlas.execute("INSERT INTO tally(gen,kind,char,family,book,production,style,state,quiz,decade,n) "
                                            "SELECT gen,?,?,?,?,?,?,?,?,?,? FROM generation WHERE id=0 "
                                            "ON CONFLICT DO UPDATE SET n=n+excluded.n", [*cell, step])
            m.atlas.commit()
            if sent:
                # What the publish flagged once D1 has answered: a glyph D1 refused is not flagged.
                outcome = {"flagged": [t for t in sent.get("flagged", []) if t not in set(kept)], "refused": kept}
                (run / "flags-outcome.json").write_text(json.dumps(outcome))
                print(f"flags: {len(outcome['flagged'])} flagged, {len(kept)} refused by D1 (a round or review came "
                      f"first; ids in {run.name}/flags-outcome.json)", flush=True)
            (run / "refused-by-d1.json").write_text(json.dumps(refused))
            if refused:
                print(f"{len(refused)} changes kept D1's newer review instead (ids in {run.name}/refused-by-d1.json)", flush=True)
            mark(run, "read back")
    # The claims on the crops cut again, which hold or wait by the box each rests on, now that the new cuts have landed.
    if "claims settled" not in journal(run):
        settle_claims(m, run)
        mark(run, "claims settled")
    # The runs of claimed and moved crops, filed from the claims as they stand once the publish's runs
    # have landed, whatever was claimed, disputed or redrawn while it was under way.
    if not skip_runs and "reconciled" not in journal(run):
        if m.runs.execute("SELECT 1 FROM sqlite_master WHERE name='run_written'").fetchone():
            moved = reconcile(m, run)
            if moved:
                print(f"{moved} runs filed again from the grapheme claims", flush=True)
        mark(run, "reconciled")
    # The runs' answers, once both databases hold what they count: the books and shards the publish
    # changed or owed since (`answers_owed`), and Explore's grids, written again from the local copies;
    # those whose bytes R2 lacks go up.
    if not skip_runs and "run answers" not in journal(run):
        m.runs.execute(ANSWERS_OWED)
        owed = m.runs.execute("SELECT kind, a, b FROM answers_owed").fetchall()
        if ((run / "run-answers.json").exists() or owed) and m.runs.execute("SELECT 1 FROM sqlite_master WHERE name='run_written'").fetchone():
            touched = json.loads((run / "run-answers.json").read_text()) if (run / "run-answers.json").exists() \
                else {"books": [], "shards": [], "texts": []}
            touched["books"] = sorted(set(touched["books"]) | {a for kind, a, _ in owed if kind == "book"})
            touched["shards"] = sorted({tuple(k) for k in touched["shards"]} | {(a, b) for kind, a, b in owed if kind == "shard"})
            # The runs' texts, which the local copy alone holds, then the answers they count.
            m.runs.execute(RUN_TEXT)
            m.runs.executemany("DELETE FROM run_text WHERE first=? AND size=?", [t[:2] for t in touched["texts"] if t[2] is None])
            m.runs.executemany("INSERT OR REPLACE INTO run_text VALUES(?,?,?)", [t for t in touched["texts"] if t[2] is not None])
            m.runs.commit()
            if touched["books"] or touched["shards"]:
                written = Answers()
                written.books(touched["books"])
                written.shards({tuple(k) for k in touched["shards"]})
                written.grids()
                written.close()
        for folder, paths in sorted(pending().items()):
            upload(paths, ANSWER_PREFIX + (folder + "/" if folder else ""))
            uploaded(paths)
        m.runs.executemany("DELETE FROM answers_owed WHERE kind=? AND a=? AND b=?", owed)
        m.runs.commit()
        mark(run, "run answers")
    # The vote objects go once D1 holds the model codes they name; out/votes/ takes each as it goes up.
    voted = sorted((run / "votes").glob("*.json.gz")) if (run / "votes").exists() else []
    if voted and "votes uploaded" not in journal(run):
        upload(voted, votes.prefix(m.build))
        (OUT / "votes").mkdir(exist_ok=True)
        for path in voted:
            shutil.copy2(path, OUT / "votes" / path.name)
        mark(run, "votes uploaded")
    for path in (run / "pages").iterdir():
        shutil.copy2(path, OUT / "pages" / path.name)
        page, rev = path.name.split(".")[0].split("-")
        for older in (OUT / "pages").glob(f"{page}-*.json.gz"):
            if int(older.name.split(".")[0].split("-")[1]) < int(rev):
                older.unlink()
    m.ids.execute("DELETE FROM pending WHERE run=?", (run.name,))
    m.ids.commit()
    mark(run, "done")


def delete_withdrawn(m, run, crops, dry):
    """Delete withdrawn crops, (id, catalogue revision) pairs, in glyph-atlas-v3 while their revision is
    the catalogue's, and return the ids D1 still holds: those were reviewed since. Nothing local changes
    here, so a publish that stops later and runs again deletes nothing more and finds the same ids. A
    dry run sends nothing and returns none."""
    if dry or not crops:
        return []
    stamp, path = f"{run.name}.withdraw", run / "withdraw.sql"
    path.write_text("".join(f"DELETE FROM crops WHERE id={cid} AND revision={rev};\n" for cid, rev in crops)
                    + f"INSERT INTO imports(stamp, at) VALUES({lit(stamp)}, unixepoch());\n")
    if not send("glyph-atlas-v3", path, stamp):
        sys.exit(f"{run.name}/{path.name} did not apply; nothing else was sent. Publish the withdrawal again")
    kept, ids = [], [cid for cid, _ in crops]
    for i in range(0, len(ids), 200):
        kept += [r["id"] for r in query("glyph-atlas-v3", f"SELECT id FROM crops WHERE id IN ({','.join(map(str, ids[i:i + 200]))})")]
    return kept


def refuse_withdrawals(run):
    """End the publish with the withdrawn crops D1 kept, if any."""
    path = run / "refused-withdrawals.txt"
    if path.exists():
        refused = path.read_text().split()
        sys.exit(f"{len(refused)} withdrawn crops were reviewed on the site since and stay live with their records and "
                 f"images: {', '.join(refused[:10])} (all in {run.name}/refused-withdrawals.txt). Write the withdrawal "
                 "again with withdraw.py to take them off at their new revision")


def published_bundles(m, cached):
    """Every page's published bundle as (page id, body), read one at a time unless already read."""
    for pid, rev in m.atlas.execute("SELECT id, rev FROM pages WHERE rev > 0 ORDER BY id").fetchall():
        if pid in cached:
            yield pid, cached[pid]
            continue
        path = OUT / "pages" / f"{pid}-{rev}.json.gz"
        if not path.exists():
            sys.exit(f"page {pid} has revision {rev} but no bundle {path.name}; nothing published")
        yield pid, json.loads(gzip.decompress(path.read_bytes()))


def finish_unfinished(m):
    for (name,) in m.ids.execute("SELECT run FROM pending ORDER BY run").fetchall():
        print(f"finishing {name}", flush=True)
        run = OUT / "publish" / name
        ends = {}
        if (run / "image-packs.json").exists():
            ends = json.loads((run / "image-packs.json").read_text())
        elif (run / "media.json").exists():
            # A run allocated before the full list of ranges was recorded.
            ends = media_map.pack_ends(row[1:4] for row in json.loads((run / "media.json").read_text()))
        verify_media_packs(ends)
        deliver(m, run)
        if (OUT / "publish" / name / "refused-withdrawals.txt").exists():
            print(f"WARNING: {name} left withdrawn crops live that were reviewed on the site since; "
                  f"see {name}/refused-withdrawals.txt", file=sys.stderr, flush=True)


def main():
    parser = argparse.ArgumentParser(description="Publish a catalogue into the new layout.")
    parser.add_argument("catalogue", type=Path, nargs="?")
    parser.add_argument("--dry-run", action="store_true", help="write the parts and bundles, publish nothing")
    parser.add_argument("--retitle", action="store_true", help="give the catalogue's books its titles where the site has others")
    parser.add_argument("--approve-styles", type=int, metavar="N",
                        help="send a book_styles catalogue that changes exactly N crops, the figure its dry run reported")
    parser.add_argument("--replacements", action="store_true",
                        help="name the replacement of every retired crop from source-unit_redirects.sqlite")
    parser.add_argument("--migrate", action="store_true",
                        help="only apply migrations 0015, 0016 and 0018 where they are missing, on D1 and the local copy, stamped")
    parser.add_argument("--force-override-human", action="store_true",
                        help="override human field locks and log audit rows instead of skipping locked fields")
    parser.add_argument("--no-runs", action="store_true",
                        help="skip glyph-atlas-v3-runs reads, SQL generation, reconciliation, and run answer uploads")
    args = parser.parse_args()
    if args.catalogue is None and not args.replacements and not args.migrate:
        parser.error("a catalogue, --replacements, or both")
    catalogue, dry = args.catalogue, args.dry_run
    (OUT / "publish").mkdir(parents=True, exist_ok=True)
    lock = open(OUT / "mirror.lock", "w")  # noqa: SIM115 -- held until the process exits
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print("another publish holds out/mirror.lock; waiting for it", flush=True)
        fcntl.flock(lock, fcntl.LOCK_EX)
    m = Mirror(force_override_human=args.force_override_human)
    # The id allocation belongs to one build of the databases; a mirror from another build would hand
    # live ids to other crops.
    build_id = m.ids.execute("SELECT value FROM meta WHERE key='build'").fetchone()
    if not build_id:
        sys.exit("out/mirror.sqlite names no build; it is not the mirror of glyph-atlas-v3")
    m.build = build_id[0]
    if not dry and not applied("glyph-atlas-v3", f"build:{build_id[0]}"):
        sys.exit(f"glyph-atlas-v3 was not loaded from build {build_id[0]}; this mirror does not belong to it")
    # A crop facts load writes the same tables and objects; it finishes first.
    if m.ids.execute("SELECT 1 FROM pending WHERE run LIKE 'fill/%'").fetchone():
        sys.exit("the crop fill is unfinished; finish it with fill.py --send first")
    for (name,) in m.ids.execute("SELECT run FROM pending WHERE run LIKE ?", (FACTS_RUN + "%",)):
        sys.exit(f"the crop facts load {name.removeprefix(FACTS_RUN)} is unfinished; finish it with crop_facts.py --send first")
    # Revisions are counted over the history's events (`reverses`, migration 0009) and saved beside its
    # submissions; a local copy without the history cannot count them.
    if (not m.atlas.execute("SELECT 1 FROM sqlite_master WHERE name='submissions'").fetchone()
            or "reverses" not in {r[1] for r in m.atlas.execute("PRAGMA table_info(events)")}):
        sys.exit("the local copy has no review history; run load_history.py first")
    migrate_reviews(m.atlas, dry)
    m.has_locks = (
        m.atlas.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='crop_field_locks'"
        ).fetchone()
        is not None
    )
    if args.migrate:
        if dry:
            sys.exit("--migrate applies the migrations; it has no dry run")
        print("review migrations in place on glyph-atlas-v3 and the local copy", flush=True)
        return
    # What a stopped publication of the answers left in `absorbing` goes into the local copy before anything
    # is planned against it (`leftover`). A dry run changes nothing, so it stops there.
    if not dry:
        if leftover():
            absorb(m.atlas, m.ids)
    elif leftover(False):
        sys.exit("glyph-atlas-v3 holds crops a stopped publication of the answers copied; run a publish (not a dry run) "
                 "or answers.py to take them first")
    if not dry:
        finish_unfinished(m)
    elif m.ids.execute("SELECT 1 FROM pending").fetchone():
        sys.exit("an earlier publish is unfinished; run a publish (not a dry run) to finish it first")
    # The cutover fills these columns once, before publications resume.
    missing = {"family", "priority"} - {r[1] for r in m.atlas.execute("PRAGMA table_info(crops)")}
    if missing:
        sys.exit(f"the local copy lacks crops columns {sorted(missing)}; run fill.py --send first")
    src = sqlite3.connect(f"file:{catalogue}?mode=ro", uri=True) if catalogue else sqlite3.connect(":memory:")
    src.row_factory = sqlite3.Row
    tables = {r[0] for r in src.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    m.load_provenance(src)
    # A styles catalogue (styles.py) changes up to every crop of a book on an approved count; it carries
    # nothing else, so nothing reaches D1 before its count is checked.
    if "book_styles" in tables and tables - {"book_styles", "provenance"}:
        sys.exit(f"a book_styles catalogue holds book_styles alone, not {sorted(tables - {'book_styles', 'provenance'})}; nothing published")
    m.titled, m.retitle = book_titles(src, tables), args.retitle
    if "record_places" in tables and tables - {"record_places", "media"}:
        sys.exit(f"a record_places catalogue holds record_places (and media) alone, not {sorted(tables - {'record_places', 'media'})}; nothing published")
    if "record_places" in tables:
        unaddressed = [(i, o) for i, o in src.execute("SELECT id, object FROM record_places") if not addressed(o)]
        if unaddressed:
            sys.exit(f"{len(unaddressed)} record_places rows sit in numbered packs, for example "
                     f"{unaddressed[0][0]} in {unaddressed[0][1]}; name the packs by their content first")
    if "crop_roles" in tables and (tables != {"crop_roles"} or args.replacements):
        sys.exit("crop_roles must be published alone without replacements")
    if "credits" in tables and tables - {"credits"}:
        sys.exit(f"a credits catalogue holds credits alone, not {sorted(tables - {'credits'})}; nothing published")
    # Witness years: the catalogue's own dating rows, else the dating already published (dates reach
    # D1 apart from catalogues). A book with neither keeps its crops' years.
    years = dict(m.ids.execute("SELECT key, year FROM book_years"))
    if "document_dating" in tables:
        dated = {r["document"]: r["start"] for r in src.execute("SELECT document, start FROM document_dating WHERE axis='witness'")}
        years.update(dated)
        m.ids.executemany("INSERT OR REPLACE INTO book_years VALUES(?,?)", dated.items())
    # A corpus glyph published for the first time has its record in a pack named by its content; a numbered
    # pack may already be in the bucket with other bytes. Glyphs published before keep their places.
    if "corpus_units" in tables:
        unaddressed = [(i, o) for i, o in src.execute("SELECT id, object FROM corpus_units WHERE object NOT GLOB 'packs/*.bin' "
                                                      "OR length(object) <> 73") if not addressed(o) and m.known(i) is None]
        if unaddressed:
            sys.exit(f"{len(unaddressed)} new corpus glyphs have their records in numbered packs, for example "
                     f"{unaddressed[0][0]} in {unaddressed[0][1]}; name the packs by their content first (address_packs.py)")
    media, fresh_media = {}, []
    if "media" in tables:
        # Checked against the map now, merged into the local shards once the run is pending (`deliver`). An
        # image the map already holds is served from its place there, so its crop names that place.
        _grown, fresh_media, media = media_map.grow(src.execute("SELECT key, object, offset, size, content_type FROM media"))

    def place(data, field):
        key = (data.get(field) or "").rsplit("/", 1)[-1].split(".")[0]
        return media.get(key)

    bundles = {}

    def stored(pid):
        p = m.atlas.execute("SELECT rev FROM pages WHERE id=?", (pid,)).fetchone()
        if not p or p["rev"] == 0:
            return {"crops": []}
        path = OUT / "pages" / f"{pid}-{p['rev']}.json.gz"
        if not path.exists():
            sys.exit(f"page {pid} has revision {p['rev']} but no bundle {path.name}; refusing to rebuild it from nothing")
        return json.loads(gzip.decompress(path.read_bytes()))

    def bundle_of(pid):
        if pid not in bundles:
            bundles[pid] = stored(pid)
            bundles[pid]["by_slot"] = {e["slot"]: e for e in bundles[pid]["crops"]}
        return bundles[pid]

    def published_facts(pid):
        """The facts a page is published with, or None. A bundle read for them alone is not kept: a book's
        other pages are many, and most are read for nothing else."""
        return (bundles[pid] if pid in bundles else stored(pid)).get("page")

    def entry(cid):
        return bundle_of(cid // PAGE)["by_slot"].get(cid % PAGE, {})

    def published_place(text_id):
        cid = m.known(text_id)
        return entry(cid).get("record_place") if cid is not None else None

    # A catalogue made from published records (relabel.py) says what it was made from. A crop reviewed or a
    # page published since, here or on the site, would be put back, so it is made again instead.
    if "based_on" in tables:
        based, moved_on = {m.known(r["id"]): r for r in src.execute("SELECT id, revision, page_rev FROM based_on")}, []
        for cid, r in based.items():
            row = cid is not None and m.atlas.execute("SELECT c.revision, p.rev FROM crops c JOIN pages p ON p.id=c.id/? WHERE c.id=?",
                                                      (PAGE, cid)).fetchone()
            if not row or tuple(row) != (r["revision"], r["page_rev"]):
                moved_on.append(r["id"])
        for i in range(0, len(numbers := sorted(cid for cid in based if cid is not None)), 200):
            chunk = numbers[i:i + 200]
            live = {row["id"]: row["revision"] for row in query(
                "glyph-atlas-v3", f"SELECT id, revision FROM crops WHERE id IN ({','.join(map(str, chunk))})")}
            moved_on += [based[cid]["id"] for cid in chunk if live.get(cid) != based[cid]["revision"]]
        if moved_on:
            sys.exit(f"{len(set(moved_on))} crops were reviewed or published since the catalogue was made, for example "
                     f"{min(moved_on)}; make it again (after answers.py, which takes the site's reviews); nothing published")

    # Identity checks a publish without the slot matcher can make.
    columns = "id, origin, character, visual_group, production, category, state, revision, quiz, document, style, data"
    unit_columns = {r[1] for r in src.execute("PRAGMA table_info(units)")} if "units" in tables else set()
    # A catalogue carries each crop's review priority; one that does not keeps the published one.
    with_priority = "priority" in unit_columns
    if with_priority:
        columns += ", priority"
    with_family = "family" in unit_columns
    if with_family:
        columns += ", family"
    with_votes = {"visual", "context"} <= unit_columns
    if with_votes:
        columns += ", visual, context"
    units = list(src.execute(f"SELECT {columns} FROM units WHERE origin IN ('local', 'retired', 'withdrawn') ORDER BY id")) if "units" in tables else []
    overlay = {r["id"]: r for r in src.execute(f"SELECT {columns} FROM units WHERE origin='corpus'")} if "units" in tables else {}
    retiring = {r["id"] for r in units if r["origin"] in GONE}
    withdrawing = [r for r in units if r["origin"] == "withdrawn"]
    if withdrawing and (len(withdrawing) < len(units) or "corpus_units" in tables or args.replacements):
        sys.exit("a withdrawal catalogue (withdraw.py) holds withdrawn units alone and is published without "
                 "--replacements; nothing published")
    pack_ends = validate_catalogue_images(src, catalogue.parent if catalogue else None, tables, media, published_place)
    # Changed shards from an interrupted command go with this send, so their packs go up with it.
    media_map.queued_ranges(pack_ends)
    if unused := unused_catalogue_packs(pack_ends, catalogue.parent if catalogue else None):
        print(f"Unused packs beside the catalogue: {len(unused)} ({sum(p.stat().st_size for p in unused) / 1e9:.2f} GB); "
              "they hold nothing this publication reads and stay local", flush=True)
    # A live crop with another box or image on its own page is re-cut: it keeps its id and its cut
    # moves on, so claims and reviews made on the old cut stay with it.
    recut = set()
    for r in units:
        # A live crop, or a retired one put back, against the entry it had.
        if r["origin"] == "local" and (cid := m.known(r["id"])) is not None and (
                m.atlas.execute("SELECT 1 FROM crops WHERE id=?", (cid,)).fetchone() or entry(cid).get("retired")):
            data, published = json.loads(r["data"]), entry(cid)
            if (data.get("box") and published.get("box") and data["box"] != published["box"]) or \
                    (data.get("image_sha256") and published.get("image_sha256") and data["image_sha256"] != published["image_sha256"]):
                recut.add(r["id"])
    if misplaced := [r["id"] for r in units if r["id"] in recut and stale_rectangle(json.loads(r["data"]))]:
        sys.exit(f"{len(misplaced)} re-cut crops carry a crop_box that is not their box, e.g. {misplaced[0]}: the page view would "
                 "outline the old cut; cut them with recut.py; nothing published")
    # A box a reviewer redrew on the site waits in `reviews` for its cut; a re-cut to exactly that box is the
    # reviewer's, whatever it covers (as `box_pending` says in a catalogue taken from the site).
    drawn = pending_boxes([m.known(i) for i in recut])
    # The re-cuts that take a new place: one cut again in the box it has still holds that place against other crops.
    boxes = {r["id"]: json.loads(r["data"]).get("box") for r in units if r["id"] in recut}
    moved = {i for i, box in boxes.items() if box != entry(m.known(i)).get("box")}
    # Each crop cut again as the claims on it find it (`settle_claims`).
    cut_again = []

    def settles(rid, data):
        """Whether a re-cut is of the box waiting on the site, as D1 holds it: the local copy takes in none."""
        box = data.get("box")
        return (rid in recut and isinstance(box, dict) and not data.get("box_pending")
                and drawn.get(m.known(rid)) == {k: int(box[k]) for k in "xywh"})

    def redrawn(rid, data):
        return bool(data.get("box_pending")) or settles(rid, data)
    # What the catalogue changes on crops people hold, asked of D1, which the local copy lags behind. A change it does not
    # name in `replaces` leaves the crop out whole, so the page's record and D1 keep the same box and label.
    if "replaces" in tables:
        fields = {name: field for field, name in FIELD_NAMES.items()}
        for r in src.execute("SELECT id, field FROM replaces"):
            if r["field"] not in ("bbox", "grapheme", "style"):
                sys.exit(f"replaces names the field {r['field']!r} of {r['id']}; it takes bbox, grapheme or style; nothing published")
            if (cid := m.known(r["id"])) is not None:
                m.replaces.add((cid, int(fields[r["field"]])))
    kept, kept_gone = {}, set()
    if m.has_locks:
        asked = defaultdict(list)
        for r in units:
            cid = m.known(r["id"])
            row = cid is not None and m.atlas.execute(
                "SELECT g.text AS char, k.key AS style FROM crops c LEFT JOIN graphemes g ON g.id=c.char "
                "LEFT JOIN codes k ON k.field='style' AND k.code=c.style WHERE c.id=?", (cid,)).fetchone()
            if not row or r["origin"] == "withdrawn":
                continue
            if r["origin"] == "retired":
                asked[r["id"]].append((None, None))
            elif (r["id"] in recut and not settles(r["id"], json.loads(r["data"]))):
                asked[r["id"]].append((Field.BBOX, None))
            if r["origin"] == "local" and r["revision"] >= m.logical(cid):
                if (r["character"] or None) != row["char"]:
                    asked[r["id"]].append((Field.GRAPHEME, encode_lock_value(r["character"] or None)))
                if (r["style"] or "unassessed") != (row["style"] or "unassessed") and m.may_replace(cid, Field.STYLE):
                    asked[r["id"]].append((Field.STYLE, encode_lock_value(r["style"] or "unassessed")))
        if "corpus_units" in tables:
            for r in src.execute("SELECT id, character FROM corpus_units"):
                cid = m.known(r["id"])
                if cid is None:
                    continue
                if (cid, int(Field.BBOX)) in m.replaces or (cid, int(Field.STYLE)) in m.replaces:
                    sys.exit(f"replaces names a box or a style of {r['id']}, a corpus glyph; only its label can be replaced; nothing published")
                o = overlay.get(r["id"])
                char = (o["character"] if o else None) or r["character"]
                moves = m.atlas.execute(
                    "SELECT EXISTS (SELECT 1 FROM form_bases b WHERE b.crop=c.id) FROM crops c LEFT JOIN graphemes g ON g.id=c.char "
                    "WHERE c.id=? AND g.text IS NOT ?", (cid, char)).fetchone()
                # With a review overlay the glyph is written as a collected crop is, else as its source names it.
                if moves and (o["revision"] >= m.logical(cid) if o else
                              not moves[0] and (m.may_replace(cid, Field.GRAPHEME) or m.logical(cid) == 0)):
                    asked[r["id"]].append((Field.GRAPHEME, encode_lock_value(char)))
        m.held, kept, behind_site, made = site_held({m.known(i) for i in asked}), {}, [], round(time.time() * 1000)
        m.made = made
        for i, changes in sorted(asked.items()):
            cid = m.known(i)
            # A crop held on the site and changed there since the local copy took it: every write under its revision
            # would be refused while its page's record went out, so it waits for answers.py.
            if cid in m.held and m.held[cid]["revision"] != m.atlas.execute("SELECT revision FROM crops WHERE id=?", (cid,)).fetchone()[0]:
                kept[i] = changes[0][0]
                behind_site.append(i)
                continue
            # A removal (None) answers to whatever holds the box, and only --force-override-human opens it.
            holding = [(Field.BBOX if field is None else field, new, person) for field, new in changes
                       if (person := person_holds(m.held.get(cid), Field.BBOX if field is None else field))]
            stays = [field for field, _, _ in holding
                     if not (m.force_override_human if changes[0][0] is None else m.may_replace(cid, field))]
            # Changing both a held box and its label requires naming both `bbox` and `grapheme`.
            if (not stays and not m.force_override_human
                    and any(f == Field.BBOX for f, _, _ in holding)
                    and any(f == Field.GRAPHEME for f, _ in changes)
                    and not m.may_replace(cid, Field.GRAPHEME)):
                stays.append(Field.GRAPHEME)
            if stays:
                kept[i] = stays[0]
                continue
            label = m.held[cid]["char"] if holding else None
            m.replaced += [{"id": i, "crop": cid, "change": FIELD_NAMES[field], "made": made, **held,
                            **({"from": label, "to": json.loads(new) if new else None} if field == Field.GRAPHEME else
                               {"base_style": m.held[cid]["base_style"]} if field == Field.STYLE else {})}
                           for field, new, person in holding for held in person]
        if kept:
            gone = kept_gone = {r["id"] for r in units if r["origin"] == "retired"} & kept.keys()
            m.skipped_locked += [(m.known(i), i, "retire" if i in gone else "recut" if field == Field.BBOX else "relabel")
                                 for i, field in sorted(kept.items())]
            units, recut, moved, retiring = [r for r in units if r["id"] not in kept], recut - kept.keys(), moved - kept.keys(), retiring - kept.keys()
            if unnamed := sorted(kept.keys() - set(behind_site)):
                print(f"{len(unnamed)} crops hold a reviewer's lock or flag on the site that this catalogue does not name in `replaces`, and are "
                      f"left as they are, e.g. {unnamed[0]} ({FIELD_NAMES[kept[unnamed[0]]]})", flush=True)
            if behind_site:
                print(f"{len(behind_site)} crops people hold have changed on the site since the local copy, and are left as they are, e.g. "
                      f"{behind_site[0]}; run answers.py and publish them again", flush=True)
    refused = []
    for r in units:
        data = json.loads(r["data"])
        page_key = data.get("page_id") or f"book:{r['document']}"
        cid = m.known(r["id"])
        if cid is not None:
            published = entry(cid)
            current = m.logical(cid) if m.atlas.execute("SELECT 1 FROM crops WHERE id=?", (cid,)).fetchone() else None
            if r["origin"] == "withdrawn":
                # The read-back after the D1 deletion decides each withdrawn crop on its own.
                pass
            elif r["origin"] in GONE:
                if current is not None and r["revision"] < current:
                    refused.append(f"{r['id']}: {r['origin']} at revision {r['revision']}, reviewed since (revision {current})")
            elif current is None and published.get("retired") and "revision" not in published:
                # A crop put back takes a revision above every one it had; without the one it was retired at,
                # a revision a publication gave it then without an event could be reused.
                refused.append(f"{r['id']}: retired without its revision recorded, so it cannot be put back safely")
            elif m.page_key(cid // PAGE) != page_key:
                refused.append(f"{r['id']}: page {m.page_key(cid // PAGE)} -> {page_key}")
            elif r["id"] in moved and data.get("box") and not redrawn(r["id"], data):
                # Against every other crop's published box, re-cut ones too, so two crops cannot trade glyphs.
                # A box a reviewer redrew on the site is the crop's own, whatever it covers.
                for e in bundle_of(cid // PAGE)["crops"]:
                    if e["id"] != r["id"] and not e.get("retired") and e["id"] not in retiring \
                            and iou(data["box"], e.get("box")) >= 0.5:
                        refused.append(f"{r['id']}: re-cut box overlaps published crop {e['id']} (IoU {iou(data['box'], e['box']):.2f})")
                        break
            continue
        if r["origin"] in GONE:
            continue
        pid_row = m.ids.execute("SELECT id FROM pages WHERE key=?", (page_key,)).fetchone()
        if pid_row and data.get("box"):
            for e in bundle_of(pid_row[0])["crops"]:
                if not e.get("retired") and e["id"] not in retiring | moved and iou(data["box"], e.get("box")) >= 0.5:
                    refused.append(f"{r['id']}: new box overlaps published crop {e['id']} (IoU {iou(data['box'], e['box']):.2f})")
                    break
    # New and re-cut boxes against each other, page by page.
    fresh = defaultdict(list)
    for r in units:
        if r["origin"] == "local" and (m.known(r["id"]) is None or r["id"] in recut):
            data = json.loads(r["data"])
            # A crop cut again in the box it has takes no new place.
            if data.get("box") and (r["id"] not in recut or r["id"] in moved):
                fresh[data.get("page_id") or f"book:{r['document']}"].append((r["id"], data["box"]))
    for boxes in fresh.values():
        for i, (a, box_a) in enumerate(boxes):
            for b, box_b in boxes[i + 1:]:
                if iou(box_a, box_b) >= 0.5:
                    refused.append(f"{a} and {b}: two new or re-cut boxes on one glyph (IoU {iou(box_a, box_b):.2f})")
    if refused:
        report = OUT / "publish" / f"refused-{time.strftime('%Y%m%dT%H%M%S')}.txt"
        report.write_text("\n".join(refused) + "\n")
        sys.exit(f"{len(refused)} crops need the slot matcher or are newer on the site; nothing published. See {report}")

    stamp = time.strftime("%Y%m%dT%H%M%S") + f".{time.time_ns() % 10**9:09d}-" + (
        f"{catalogue.parent.name}-{catalogue.stem}" if catalogue else "replacements")
    run = OUT / "publish" / stamp
    (run / "pages").mkdir(parents=True)

    # A withdrawal deletes its live crops in D1 first and goes on only with those D1 no longer holds: a
    # crop reviewed on the site since keeps its row, its record and its images, and the publish ends
    # by refusing it.
    kept_live = set()
    if withdrawing:
        live_now = [(cid, r["revision"]) for r in withdrawing if (cid := m.known(r["id"])) is not None
                    and m.atlas.execute("SELECT 1 FROM crops WHERE id=?", (cid,)).fetchone()]
        # Every bundle is read below; a missing one stops the publish before D1 is touched.
        for pid, rev in m.atlas.execute("SELECT id, rev FROM pages WHERE rev > 0").fetchall():
            if not (OUT / "pages" / f"{pid}-{rev}.json.gz").exists():
                sys.exit(f"page {pid} has revision {rev} but no bundle {pid}-{rev}.json.gz; nothing published")
        if dry:
            print(f"dry run: {len(live_now)} withdrawn crops would be deleted in D1 and read back before anything else is sent",
                  flush=True)
        kept_live = set(delete_withdrawn(m, run, live_now, dry))
    withdraw_refused = sorted(r["id"] for r in withdrawing if m.known(r["id"]) in kept_live)
    retiring -= set(withdraw_refused)
    # The local copy takes D1's rows for them with the run's read-back (`deliver`).
    m.guarded += sorted(kept_live)

    # A retired crop names the crop it was retired in favour of by integer id: the first text id on its
    # redirect chain that is a live crop after this publish, past retired crops and text ids with no crop.
    replaced = {}
    if args.replacements:
        replaced = dict(sqlite3.connect(f"file:{HERE / 'source-unit_redirects.sqlite'}?mode=ro", uri=True)
                        .execute("SELECT id, target FROM unit_redirects"))
    if "unit_redirects" in tables:
        replaced.update(src.execute("SELECT id, target FROM unit_redirects"))
    catalogued_live = {r["id"] for r in units if r["origin"] == "local"}

    def live(text):
        if text in catalogued_live or ("corpus_units" in tables and src.execute("SELECT 1 FROM corpus_units WHERE id=?", (text,)).fetchone()):
            return True
        cid = None if text in retiring else m.known(text)
        return cid is not None and m.atlas.execute("SELECT 1 FROM crops WHERE id=?", (cid,)).fetchone() is not None

    replacing, unresolved = {}, []
    for r in units:
        if r["origin"] == "retired" and r["id"] in replaced:
            try:
                found = replacement(r["id"], replaced, live)
            except ValueError as loop:
                found = None
                unresolved.append(f"{r['id']}: its redirects loop ({loop})")
            else:
                if found is None:
                    unresolved.append(f"{r['id']}: no live crop on its redirect chain from {replaced[r['id']]}")
            # A chain with no live crop leaves `replaced_by` unset; the site answers that the crop is retired.
            replacing[r["id"]] = found
    naming = []
    if args.replacements:
        # Every other retired crop with a redirect: a mirror id with no row and a retired entry.
        catalogued = {r["id"] for r in units}
        for text in sorted(replaced.keys() - catalogued):
            cid = m.known(text)
            if cid is None or m.atlas.execute("SELECT 1 FROM crops WHERE id=?", (cid,)).fetchone() or not entry(cid).get("retired") \
                    or entry(cid).get("withdrawn") or text in retiring:
                continue
            try:
                found = replacement(text, replaced, live)
            except ValueError as loop:
                found = None
                unresolved.append(f"{text}: its redirects loop ({loop})")
            else:
                if found is None:
                    unresolved.append(f"{text}: no live crop on its redirect chain from {replaced[text]}")
            replacing[text] = found
            naming.append((cid, text))

    # What the withdrawn crops leave behind: a retired entry naming one as its replacement is named
    # again from the redirects (or names none), and an image another entry also names stays mapped.
    shared = set()
    if withdrawing:
        gone = {cid for r in withdrawing if r["id"] not in withdraw_refused and (cid := m.known(r["id"])) is not None}
        leaving = set().union(*(image_keys(entry(cid)) for cid in gone)) if gone else set()
        redirects = HERE / "source-unit_redirects.sqlite"
        if redirects.exists():
            replaced = dict(sqlite3.connect(f"file:{redirects}?mode=ro", uri=True).execute("SELECT id, target FROM unit_redirects"))
        for pid, body in published_bundles(m, bundles):
            for e in body["crops"]:
                cid = pid * PAGE + e["slot"]
                if cid in gone or e.get("withdrawn"):
                    continue
                shared |= image_keys(e) & leaving
                if e.get("retired") and e.get("replaced_by") in gone:
                    try:
                        found = replacement(e["id"], replaced, live) if e["id"] in replaced else None
                    except ValueError as loop:
                        found = None
                        unresolved.append(f"{e['id']}: its redirects loop ({loop})")
                    replacing[e["id"]] = found
                    naming.append((cid, e["id"]))
        if shared:
            print(f"{len(shared)} images of withdrawn crops are named by other crops too and stay mapped", flush=True)

    # When a re-cut's new cut is recorded (`cut_at`), as the old site timed its crop versions.
    cut_time = datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")

    # The crops whose value of a person's the catalogue replaces, as they stand before it, for undo.py.
    if m.replaced:
        keep_before(m, run, units)

    n, crop_ids, retired = 0, {}, set()
    for r in units:
        data = json.loads(r["data"])
        if r["origin"] == "withdrawn":
            if r["id"] in withdraw_refused:
                continue
            cid = m.known(r["id"])
            current = cid is not None and m.atlas.execute("SELECT revision FROM crops WHERE id=?", (cid,)).fetchone()
            if current:
                m.retire(cid, r["id"], current["revision"], withdrawn=True)
                retired.add(cid)
                n += 1
            elif cid is not None and entry(cid) and not entry(cid).get("withdrawn"):
                # Retired before: its entry gives up its record too.
                m.touched_pages[cid // PAGE][cid % PAGE] = ({"id": r["id"], "retired": True, "cut": entry(cid).get("cut", 0),
                                                             **WITHDRAWN}, True)
                n += 1
            continue
        if r["origin"] == "retired":
            cid = m.known(r["id"])
            current = cid is not None and m.atlas.execute("SELECT revision FROM crops WHERE id=?", (cid,)).fetchone()
            if current:
                m.retire(cid, r["id"], current["revision"])
                retired.add(cid)
                n += 1
            elif cid is None:
                # A crop retired before it reached the new layout still gets a number, kept only in its
                # page's bundle, so its reviews, claims and links resolve.
                cid = m.allocate(r["id"], data.get("page_id") or f"book:{r['document']}", r["document"])
                m.touched_pages[cid // PAGE][cid % PAGE] = ({"id": r["id"], "retired": True, **bundle_entry(data)}, True)
                n += 1
            elif entry(cid) and not entry(cid).get("retired"):
                # Already removed from D1 `crops` by an on-site merge: write the tombstone into the R2 bundle.
                m.touched_pages[cid // PAGE][cid % PAGE] = ({"id": r["id"], "retired": True, "cut": entry(cid).get("cut", 0),
                                                             **bundle_entry(data)}, True)
                n += 1
            if r["id"] in replacing:
                naming.append((cid, r["id"]))
            continue
        cid = m.known(r["id"]) or m.allocate(r["id"], data.get("page_id") or f"book:{r['document']}", r["document"])
        crop_ids[r["id"]] = cid
        char = m.grapheme(r["character"])
        given = {"id": cid, "kind": 0, "book": m.book(r["document"]), "char": char,
                 "family": m.grapheme(r["family"]) if with_family else KEEP,
                 "visual_group": m.code("visual_group", r["visual_group"]), "production": m.production(r["production"]),
                 "category": m.code("category", r["category"]),
                 # A crop with no style is unassessed: galleries page by style and hold no crop without one.
                 "style": m.code("style", r["style"] or "unassessed"),
                 "state": m.code("state", r["state"]), "quiz": r["quiz"], "year": years.get(r["document"], KEEP),
                 "revision": r["revision"], "priority": r["priority"] if with_priority else KEEP, "shuffle": shuffle(cid)}
        bundle = {"id": r["id"], **bundle_entry(data)}
        previous, row = entry(cid), m.atlas.execute("SELECT cut, state FROM crops WHERE id=?", (cid,)).fetchone()
        old_cut = row["cut"] if row else previous.get("cut", 0)
        if r["id"] in recut:
            # The version the crop had joins its earlier cuts, with when it was recorded, so a citation of it
            # still finds its pixels; the new cut is recorded now.
            given["cut"] = old_cut + 1
            bundle["cuts"] = merged_cuts(previous.get("cuts"), bundle.get("cuts"),
                                         [{"cut": old_cut, **{k: previous[k] for k in CUT_FIELDS if k in previous},
                                           **({"at": previous["cut_at"]} if previous.get("cut_at") else {})}])
            bundle["cut_at"] = cut_time
            cut_again.append(claims.shown_as(cid, old_cut + 1, bundle))
        elif row is None and previous.get("retired"):
            given["cut"] = old_cut
        for field in ("image", "context_image"):
            if place(data, field):
                bundle[field + "_place"] = place(data, field)
        settling = settles(r["id"], data)
        m.crop(given, bundle, r["revision"], True, suspect=bool(data.get("suspect")),
               restored=row is None and bool(previous.get("retired")), retired_at=previous.get("revision"),
               settling_redraw=data["box"] if settling else None)
        if r["id"] in recut and row is not None and row["state"] in MARK_STATES:
            m.unmark(cid)
        # A unit still marked pending carries the redrawn box over its old image: nothing was cut yet.
        if settling:
            m.settle_redraw(cid, data["box"], new_cut=given["cut"])
        if with_votes:
            m.vote(cid, given.get("cut", row["cut"] if row else 0), r["visual"], r["context"])
        n += 1

    if "corpus_units" in tables:
        for r in src.execute("SELECT * FROM corpus_units ORDER BY id"):
            if r["id"] in kept:
                continue
            source = r["id"].split("|")[0].split(":")[0]
            cid = m.known(r["id"])
            if cid is None:
                # New corpus glyphs fill the newest synthetic page of their source and book, then open the next.
                prefix = f"corpus:{source}:{r['document'] or ''}:"
                last = m.ids.execute("SELECT key, next_slot FROM pages WHERE substr(key, 1, ?) = ? "
                                     "AND substr(key, ? + 1) NOT GLOB '*[^0-9]*' ORDER BY id DESC LIMIT 1",
                                     (len(prefix), prefix, len(prefix))).fetchone()
                key = last[0] if last and last[1] < CORPUS_PAGE else f"{prefix}{int(last[0].rsplit(':', 1)[1]) + 1 if last else 0}"
                cid = m.allocate(r["id"], key, r["document"] or source)
            crop_ids[r["id"]] = cid
            o = overlay.get(r["id"])
            # An upstream glyph speaks for the review columns only through its review overlay.
            char = m.grapheme((o["character"] if o else None) or r["character"])
            filed = o["family"] if o and with_family else r["family"]
            given = {"id": cid, "kind": 1, "book": m.book(r["document"] or source), "char": char,
                     "family": m.grapheme(filed),
                     "visual_group": m.code("visual_group", r["visual_group"]), "production": m.production(r["production"]),
                     "style": m.code("style", (o["style"] if o else None) or r["style"] or "unassessed"),
                     "state": m.code("state", o["state"] if o else "pending"), "quiz": o["quiz"] if o else 1,
                     "year": years.get(r["document"], KEEP), "revision": o["revision"] if o else 0, "shuffle": shuffle(cid),
                     # A corpus glyph's script category is its review overlay's, as the old site listed it.
                     "category": m.code("category", o["category"]) if o else None}
            m.crop(given, {"id": r["id"], "label": r["label"], "record_place": [r["object"], r["offset"], r["size"]]},
                   o["revision"] if o else 0, o is not None)
            n += 1

    # When each crop's current cut was recorded and its other encodings, from the history load's catalogue:
    # set on the entry this publish writes for the crop, else on its published entry.
    if "cut_facts" in tables:
        unknown, gone = [], 0
        for r in src.execute("SELECT id, cut_at, encodings FROM cut_facts ORDER BY id"):
            if r["id"] in kept:
                continue
            cid = m.known(r["id"])
            if cid is None:
                unknown.append(r["id"])
                continue
            facts = {"cut_at": r["cut_at"], "encodings": json.loads(r["encodings"]) or None}
            pid, slot = cid // PAGE, cid % PAGE
            if slot in m.touched_pages.get(pid, {}):
                written, changed = m.touched_pages[pid][slot]
                if not written.get("retired"):
                    m.touched_pages[pid][slot] = ({**written, **{k: v for k, v in facts.items() if v is not None}}, changed)
                continue
            old = entry(cid)
            if not old or old.get("retired"):
                gone += 1
                continue
            new = {k: v for k, v in {**old, **facts}.items() if k != "slot" and v is not None}
            if new != {k: v for k, v in old.items() if k != "slot"}:
                m.touched_pages[pid][slot] = (new, False)
        if unknown:
            sys.exit(f"{len(unknown)} cut_facts rows name crops the mirror lacks: {unknown[:5]}; nothing published")
        if gone:
            print(f"cut_facts: {gone} crops retired or without an entry, left as they are", flush=True)

    if "crop_roles" in tables:
        from crop_roles import Binding

        for uid, raw in src.execute("SELECT id, binding FROM crop_roles ORDER BY id"):
            cid = m.known(uid)
            row = m.atlas.execute("SELECT c.kind, c.cut, p.key, p.rev FROM crops c JOIN pages p ON p.id=c.id/? "
                                  "WHERE c.id=?", (PAGE, cid)).fetchone()
            if not row or row["kind"] != 0:
                sys.exit(f"{uid}: missing or non-collected crop")
            pid, slot = divmod(cid, PAGE)
            bundle = bundle_of(pid)
            if (bundle["key"], bundle["rev"]) != (row["key"], row["rev"]) or len(bundle["by_slot"]) != len(bundle["crops"]):
                sys.exit(f"{uid}: inconsistent page")
            old = entry(cid)
            try:
                binding = Binding.model_validate_json(raw)
                if binding.id != uid or slot in m.touched_pages.get(pid, {}) or old.get("record_place"):
                    raise ValueError(f"{uid}: inconsistent crop binding")
                updated = binding.update(old, row["key"], row["cut"])
            except ValueError as exc:
                sys.exit(f"{exc}; nothing published")
            if updated:
                del updated["slot"]
                m.touched_pages[pid][slot] = (updated, False)

    # A corpus glyph's record written again in another pack: its entry points there, and nothing else moves.
    if "record_places" in tables:
        unplaced, moved = [], []
        guard_cut = "expected_cut" in {r[1] for r in src.execute("PRAGMA table_info(record_places)")}
        for r in src.execute("SELECT * FROM record_places ORDER BY id"):
            cid = m.known(r["id"])
            old = entry(cid) if cid is not None else {}
            if not old.get("record_place") or old.get("retired"):
                unplaced.append(r["id"])
                continue
            if guard_cut:
                row = m.atlas.execute("SELECT kind, cut FROM crops WHERE id=?", (cid,)).fetchone()
                if old["id"] != r["id"] or not row or tuple(row) != (1, r["expected_cut"]):
                    sys.exit(f"{r['id']}: stale corpus cut; nothing published")
            place = [r["object"], r["offset"], r["size"]]
            if old["record_place"] == place:
                continue
            # A record published since the catalogue was written holds what the catalogue's does not.
            if old["record_place"] != [r["old_object"], r["old_offset"], r["old_size"]]:
                moved.append(r["id"])
                continue
            m.touched_pages[cid // PAGE][cid % PAGE] = (
                {**{k: v for k, v in old.items() if k != "slot"}, "record_place": place}, False)
        if moved:
            sys.exit(f"{len(moved)} glyphs' records have been published since the catalogue was written, e.g. {moved[0]}; "
                     "write it again; nothing published")
        if unplaced:
            sys.exit(f"{len(unplaced)} record_places rows name glyphs with no published record, e.g. {unplaced[0]}; nothing published")

    # A credit shown otherwise than it was published: each published page and crop entry that carries the
    # catalogue's attribution takes the credit, and loses the field where that names no one.
    credited = {}
    if "credits" in tables:
        credits, crops = dict(src.execute("SELECT attribution, credit FROM credits")), 0

        def with_credit(record):
            credit = credits[record["attribution"]]
            # A retired entry's new record is laid over its old one, so a credit that goes is named as none.
            kept = {k: v for k, v in record.items() if k != "attribution"}
            return {**kept, "attribution": credit} if credit or record.get("retired") else kept
        for p in m.atlas.execute("SELECT id, key FROM pages WHERE rev > 0 ORDER BY id").fetchall():
            bundle = stored(p["id"])
            # A page none of whose crops is live has no page view, and its facts are not published again.
            live = m.atlas.execute("SELECT 1 FROM crops WHERE id >= ? AND id < ? LIMIT 1", (p["id"] * PAGE, (p["id"] + 1) * PAGE)).fetchone()
            if live and (page := bundle.get("page")) and page.get("attribution") in credits:
                credited[p["key"]] = with_credit({k: v for k, v in page.items() if k not in LINKS})
            for e in bundle["crops"]:
                if e.get("attribution") in credits:
                    m.touched_pages[p["id"]][e["slot"]] = (with_credit({k: v for k, v in e.items() if k != "slot"}), False)
                    crops += 1
        print(f"credits: {crops} crops and {len(credited)} pages", flush=True)

    # Corpus glyphs flagged for a person, in the order the catalogue names them, after the crops above.
    # Each is the Worker's admin flag (`flagCorpus`): its finding, its first corpus row and an event of
    # kind `flag` with the wrong-character issue under a submission of the publisher, which moves the
    # crop, its review overlay and its tally cells as `cropChanges` does.
    # One time for every flag of the publish, by which the read-back knows its events.
    flag_sql, flags, at = [], defaultdict(list), int(time.time() * 1000)
    if "corpus_flags" in tables:
        flagged = m.code("state", "flagged")
        kind, issue = (m.atlas.execute("SELECT code FROM codes WHERE field=? AND key=?", key).fetchone() for key in
                       (("kind", "flag"), ("issue", "character")))
        if kind is None or issue is None:
            sys.exit("the local copy has no code for the flag event; apply migration 0010 to it first")
        entries = list(src.execute("SELECT id, character, finding, realigned, transcribed FROM corpus_flags ORDER BY rowid"))
        # The Worker's limits on a flag request; one value past them would stop the whole D1 part.
        if long := [r["id"] for r in entries if not r["finding"] or len(r["finding"]) > 64 or not r["character"]
                    or any(len(r[k] or "") > 16 for k in ("character", "realigned", "transcribed"))]:
            sys.exit(f"{len(long)} corpus_flags rows have no finding or character, or one past the Worker's limits "
                     f"(finding 64, characters 16), e.g. {long[0]}; nothing published")
        if dry and not applied("glyph-atlas-v3", f"build:{m.build}"):
            sys.exit(f"glyph-atlas-v3 was not loaded from build {m.build}; the flags cannot be judged on it")
        # Each glyph is judged on D1's row, as the Worker judges it: the site moves a corpus glyph's
        # character by itself (a form decision's follow), which the local copy learns only later.
        named, d1 = sorted({cid for r in entries if (cid := m.known(r["id"])) is not None}), {}
        for i in range(0, len(named), 200):
            d1.update((row["id"], row) for row in query(
                "glyph-atlas-v3", "SELECT c.*, g.text, EXISTS(SELECT 1 FROM corpus_rows r WHERE r.crop=c.id) AS held FROM crops c "
                f"LEFT JOIN graphemes g ON g.id=c.char WHERE c.id IN ({','.join(map(str, named[i:i + 200]))})"))
        drift = [cid for cid, row in d1.items()
                 if tuple(row[c] for c in CROP_COLS) != tuple(m.atlas.execute(f"SELECT {','.join(CROP_COLS)} FROM crops WHERE id=?",
                                                                               (cid,)).fetchone() or ())]
        if drift:
            print(f"corpus flags: {len(drift)} named glyphs differ in the local copy; D1's rows decide, and the read-back "
                  "takes them", flush=True)
        listed = []
        for r in entries:
            cid = m.known(r["id"])
            row = d1.get(cid)
            if not row:
                flags["missing"].append(r["id"])
            elif row["kind"] != 1 or row["held"]:
                flags["held"].append(r["id"])
            elif row["text"] != r["character"]:
                flags["changed"].append(r["id"])
            elif not row["quiz"]:
                flags["unshowable"].append(r["id"])
            else:
                flags["flagged"].append(r["id"])
                listed.append((cid, row, r))
        gen = "(SELECT gen FROM generation WHERE id=0)"
        actor = f"(SELECT id FROM actors WHERE key={lit(PUBLISHER)})"
        # One submission names one finding and at most FLAG_MAX glyphs, as the Worker's request does.
        by_finding = defaultdict(list)
        for item in listed:
            by_finding[item[2]["finding"]].append(item)
        chunks = [(finding, items[k:k + FLAG_MAX]) for finding, items in by_finding.items() for k in range(0, len(items), FLAG_MAX)]
        for number, (finding, chunk) in enumerate(chunks):
            key = f"{PUBLISHER}:{stamp}:{number}"
            glyphs = [{"id": r["id"], "character": r["character"], "realigned": r["realigned"], "transcribed": r["transcribed"]}
                      for _, _, r in chunk]
            submission = f"(SELECT id FROM submissions WHERE key={lit(key)})"
            group = [f"INSERT OR IGNORE INTO actors(key,user,via,at) VALUES({lit(PUBLISHER)},NULL,{lit(PUBLISHER)},{at});",
                     (f"INSERT INTO submissions(key,actor,request,response,at) VALUES({lit(key)},{actor},"
                      f"{lit(json.dumps({'target': '@flags', 'input': {'finding': finding, 'glyphs': glyphs}}, ensure_ascii=False))},"
                      f"{lit(json.dumps({'flagged': [g['id'] for g in glyphs]}, ensure_ascii=False))},{at});")]
            for cid, row, r in chunk:
                rev, fresh = row["revision"], f"NOT EXISTS (SELECT 1 FROM corpus_rows WHERE crop={cid})"
                mine = f"EXISTS (SELECT 1 FROM corpus_flags WHERE crop={cid} AND at={at})"
                event = f"EXISTS (SELECT 1 FROM events WHERE crop={cid} AND submission={submission})"
                # A function, so the catalogue's name in `event` never passes through str.format.
                def tally(n, rev, cid=cid, event=event):
                    return ("INSERT INTO tally(gen,kind,char,family,book,production,style,state,quiz,decade,n) SELECT "
                            f"{gen},{TALLY_CELL},{n} FROM crops c WHERE c.id={cid} AND c.revision={rev} AND {event} "
                            "ON CONFLICT DO UPDATE SET n=n+excluded.n;")
                # Each waits on the one before, so a glyph reviewed or named since keeps the site's rows.
                group += [
                    (f"INSERT OR REPLACE INTO corpus_flags(crop,finding,realigned,transcribed,at) SELECT {cid},{lit(r['finding'])},"
                     f"{lit(r['realigned'])},{lit(r['transcribed'])},{at} WHERE EXISTS (SELECT 1 FROM crops WHERE id={cid} "
                     f"AND revision={rev} AND kind=1 AND quiz=1 AND char=(SELECT id FROM graphemes WHERE text={lit(r['character'])})) "
                     f"AND {fresh};"),
                    f"INSERT INTO corpus_rows(crop,seq) SELECT {cid},(SELECT coalesce(max(seq),0)+1 FROM corpus_rows) WHERE {mine} AND {fresh};",
                    ("INSERT INTO events(crop,revision,cut,gen,actor,submission,at,kind,label,state,issue,shown) "
                     f"SELECT c.id,c.revision+1,c.cut,{gen},{actor},{submission},{at},{kind[0]},c.char,{flagged},{issue[0]},c.char "
                     f"FROM crops c WHERE c.id={cid} AND c.revision={rev} AND {mine};"),
                    tally(-1, rev),
                    ("INSERT INTO reviews(crop,gen,at,char,state,style,quiz,x,y,w,h,base_char,base_state,base_style,base_quiz) "
                     f"SELECT c.id,{gen},{at},c.char,{flagged},c.style,c.quiz,r.x,r.y,r.w,r.h,c.char,c.state,c.style,c.quiz "
                     f"FROM crops c LEFT JOIN reviews r ON r.crop=c.id WHERE c.id={cid} AND c.revision={rev} AND {event} "
                     "ON CONFLICT(crop) DO UPDATE SET gen=excluded.gen,at=excluded.at,char=excluded.char,state=excluded.state,"
                     "quiz=excluded.quiz,x=excluded.x,y=excluded.y,w=excluded.w,h=excluded.h;"),
                    f"UPDATE crops SET state={flagged},revision={rev + 1} WHERE id={cid} AND revision={rev} AND {event};",
                    tally(1, rev + 1)]
                m.atlas.execute("UPDATE crops SET state=?, revision=? WHERE id=?", (flagged, rev + 1, cid))
                m.guarded.append(cid)
                n += 1
            # The submission names only the glyphs D1 flagged under it, and goes when it flagged none.
            values = ",".join(f"({cid},{lit(g['id'])},{lit(json.dumps(g, ensure_ascii=False))})"
                              for (cid, _, _), g in zip(chunk, glyphs, strict=True))
            took = "EXISTS (SELECT 1 FROM events e WHERE e.crop=t.crop AND e.submission=submissions.id)"
            group += [
                (f"WITH t(crop, id, g) AS (VALUES {values}) UPDATE submissions SET "
                 f"request=json_set(request,'$.input.glyphs',(SELECT json_group_array(json(g)) FROM t WHERE {took})),"
                 f"response=json_object('flagged',(SELECT json_group_array(id) FROM t WHERE {took})) WHERE key={lit(key)};"),
                f"DELETE FROM submissions WHERE key={lit(key)} AND NOT EXISTS (SELECT 1 FROM events e WHERE e.submission=submissions.id);"]
            flag_sql.append(group)
    # Collected crops flagged for a person with an issue (a bad cut, a merge...), as `issues.py` writes them,
    # in the order the catalogue names them. Each is an event of kind `flag` with its issue under a
    # submission of the publisher, which moves the crop to `flagged` one revision on with its review
    # overlay and tally cells, as a reviewer's flag does; a flag is no review, so no person's counts move.
    if "crop_issues" in tables:
        # A crop no one reviewed: pending, or shown by a round and left as it was.
        flagged, unread = m.code("state", "flagged"), (m.code("state", "pending"), m.code("state", "seen"))
        kind = m.atlas.execute("SELECT code FROM codes WHERE field='kind' AND key='flag'").fetchone()
        issues = dict(m.atlas.execute("SELECT key, code FROM codes WHERE field='issue'").fetchall())
        if kind is None:
            sys.exit("the local copy has no code for the flag event; apply migration 0010 to it first")
        entries = list(src.execute("SELECT id, character, issue FROM crop_issues ORDER BY rowid"))
        # An issue that names a character needs that character; these flag a crop as it is.
        if bad := [r["id"] for r in entries if r["issue"] not in set(issues) - {"character", "reading"} or not r["character"]
                   or len(r["character"]) > 16]:
            sys.exit(f"{len(bad)} crop_issues rows have no character, one past 16 characters, or an issue the site "
                     f"cannot flag a crop with as it is, e.g. {bad[0]}; nothing published")
        if dry and not applied("glyph-atlas-v3", f"build:{m.build}"):
            sys.exit(f"glyph-atlas-v3 was not loaded from build {m.build}; the flags cannot be judged on it")
        # Each crop is judged on D1's row: a reviewer may have read it since the local copy was taken.
        named, d1 = sorted({cid for r in entries if (cid := m.known(r["id"])) is not None}), {}
        for i in range(0, len(named), 200):
            d1.update((row["id"], row) for row in query(
                "glyph-atlas-v3", "SELECT c.*, g.text FROM crops c LEFT JOIN graphemes g ON g.id=c.char "
                f"WHERE c.id IN ({','.join(map(str, named[i:i + 200]))})"))
        listed = []
        for r in entries:
            cid = m.known(r["id"])
            row = d1.get(cid)
            if not row:
                flags["missing"].append(r["id"])
            elif row["kind"] != 0:
                flags["held"].append(r["id"])
            elif row["text"] != r["character"]:
                flags["changed"].append(r["id"])
            elif row["state"] not in unread:
                flags["reviewed"].append(r["id"])
            else:
                flags["flagged"].append(r["id"])
                listed.append((cid, row, r))
        gen = "(SELECT gen FROM generation WHERE id=0)"
        actor = f"(SELECT id FROM actors WHERE key={lit(PUBLISHER)})"
        by_issue = defaultdict(list)
        for item in listed:
            by_issue[item[2]["issue"]].append(item)
        chunks = [(issue, items[k:k + FLAG_MAX]) for issue, items in by_issue.items() for k in range(0, len(items), FLAG_MAX)]
        for number, (issue, chunk) in enumerate(chunks):
            key = f"{PUBLISHER}:{stamp}:issue:{number}"
            glyphs = [{"id": r["id"], "character": r["character"]} for _, _, r in chunk]
            submission = f"(SELECT id FROM submissions WHERE key={lit(key)})"
            group = [f"INSERT OR IGNORE INTO actors(key,user,via,at) VALUES({lit(PUBLISHER)},NULL,{lit(PUBLISHER)},{at});",
                     (f"INSERT INTO submissions(key,actor,request,response,at) VALUES({lit(key)},{actor},"
                      f"{lit(json.dumps({'target': '@flags', 'input': {'finding': issue, 'glyphs': glyphs}}, ensure_ascii=False))},"
                      f"{lit(json.dumps({'flagged': [g['id'] for g in glyphs]}, ensure_ascii=False))},{at});")]
            for cid, row, r in chunk:
                rev = row["revision"]
                event = f"EXISTS (SELECT 1 FROM events WHERE crop={cid} AND submission={submission})"

                def tally(n, rev, cid=cid, event=event):
                    return ("INSERT INTO tally(gen,kind,char,family,book,production,style,state,quiz,decade,n) SELECT "
                            f"{gen},{TALLY_CELL},{n} FROM crops c WHERE c.id={cid} AND c.revision={rev} AND {event} "
                            "ON CONFLICT DO UPDATE SET n=n+excluded.n;")
                # The event waits on the row D1 was read at, so a crop reviewed or relabelled since keeps the site's rows.
                group += [
                    ("INSERT INTO events(crop,revision,cut,gen,actor,submission,at,kind,label,state,issue,shown,was_state,was_issue) "
                     f"SELECT c.id,c.revision+1,c.cut,{gen},{actor},{submission},{at},{kind[0]},c.char,{flagged},{issues[r['issue']]},c.char,"
                     "c.state,(SELECT coalesce(p.kept_issue,p.issue) FROM events p WHERE p.crop=c.id ORDER BY p.revision DESC LIMIT 1) "
                     f"FROM crops c WHERE c.id={cid} AND c.revision={rev} AND c.kind=0 AND c.state IN {unread} "
                     f"AND c.char=(SELECT id FROM graphemes WHERE text={lit(r['character'])});"),
                    tally(-1, rev),
                    ("INSERT INTO reviews(crop,gen,at,char,state,style,quiz,x,y,w,h,base_char,base_state,base_style,base_quiz) "
                     f"SELECT c.id,{gen},{at},c.char,{flagged},c.style,c.quiz,r.x,r.y,r.w,r.h,c.char,c.state,c.style,c.quiz "
                     f"FROM crops c LEFT JOIN reviews r ON r.crop=c.id WHERE c.id={cid} AND c.revision={rev} AND {event} "
                     "ON CONFLICT(crop) DO UPDATE SET gen=excluded.gen,at=excluded.at,char=excluded.char,state=excluded.state,"
                     "quiz=excluded.quiz,x=excluded.x,y=excluded.y,w=excluded.w,h=excluded.h;"),
                    f"UPDATE crops SET state={flagged},revision={rev + 1} WHERE id={cid} AND revision={rev} AND {event};",
                    tally(1, rev + 1)]
                m.atlas.execute("UPDATE crops SET state=?, revision=? WHERE id=?", (flagged, rev + 1, cid))
                m.guarded.append(cid)
                n += 1
            values = ",".join(f"({cid},{lit(g['id'])},{lit(json.dumps(g, ensure_ascii=False))})"
                              for (cid, _, _), g in zip(chunk, glyphs, strict=True))
            took = "EXISTS (SELECT 1 FROM events e WHERE e.crop=t.crop AND e.submission=submissions.id)"
            group += [
                (f"WITH t(crop, id, g) AS (VALUES {values}) UPDATE submissions SET "
                 f"request=json_set(request,'$.input.glyphs',(SELECT json_group_array(json(g)) FROM t WHERE {took})),"
                 f"response=json_object('flagged',(SELECT json_group_array(id) FROM t WHERE {took})) WHERE key={lit(key)};"),
                f"DELETE FROM submissions WHERE key={lit(key)} AND NOT EXISTS (SELECT 1 FROM events e WHERE e.submission=submissions.id);"]
            flag_sql.append(group)
    # A book's confirmed style, on each of its crops whose style differs and that no review gave a style
    # of its own, after the crops above. Each chunk moves the tally cells of the crops it changes, then
    # changes them, all under the same guard, so a crop reviewed since keeps its row and its count.
    restyled, unbooked, based_pairs = defaultdict(list), [], []
    if m.has_locks and not args.force_override_human:
        own = f"NOT {OWN_STYLE} AND {field_writable_sql('c', Field.STYLE)}"
        local_style_guard = f" AND {field_writable_sql('c', Field.STYLE)}"
    elif args.force_override_human:
        own = "1"
        local_style_guard = ""
    else:
        own = f"NOT {OWN_STYLE}"
        local_style_guard = ""
    if "book_styles" in tables:
        for r in src.execute("SELECT document, style FROM book_styles ORDER BY document"):
            book = m.ids.execute("SELECT id FROM books WHERE key=?", (r["document"],)).fetchone()
            if book is None:
                unbooked.append(r["document"])
                continue
            code = m.code("style", r["style"])
            # In tally order, so a chunk's crops share few cells and its tally statements write few rows.
            found = m.atlas.execute(f"SELECT c.* FROM crops c WHERE c.book=? AND c.kind<2 AND c.style IS NOT ?{local_style_guard} "
                                    "ORDER BY c.kind, c.char, c.family, c.production, c.style, c.state, c.quiz, c.year, c.id",
                                    (book[0], code)).fetchall()
            restyled[code] += [(c["id"], c["revision"], tuple(tally_cell(c))) for c in found]
            # Its crops a reviewer gave a style keep theirs; the book's is what taking it back returns to.
            # Combined into chunked UPDATE ... FROM statements so `reviews` is scanned once per chunk, not once per book.
            based_pairs.append((book[0], code))
            if book_style_stamp := m._stage_stamp("style"):
                m.atlas.executemany(
                    f"UPDATE crops SET style=?, {book_style_stamp[0]}=? WHERE id=?",
                    [(code, book_style_stamp[1], c["id"]) for c in found],
                )
            else:
                m.atlas.executemany("UPDATE crops SET style=? WHERE id=?", [(code, c["id"]) for c in found])
            m.guarded += [c["id"] for c in found]
            n += len(found)
    style_sql, gen, tally_rows = [], "(SELECT gen FROM generation WHERE id=0)", 0
    for code, crops in sorted(restyled.items()):
        for i in range(0, len(crops), RESTYLE):
            chunk = crops[i:i + RESTYLE]
            # The rows its two tally statements write: one per old cell and one per new cell.
            tally_rows += len({cell for _, _, cell in chunk}) + len({(*cell[:5], code, *cell[6:]) for _, _, cell in chunk})
            values = ",".join(f"({cid},{rev})" for cid, rev, _ in chunk)
            changing = (f"FROM crops c JOIN (VALUES {values}) AS v ON c.id=v.column1 AND c.revision=v.column2 "
                        f"WHERE c.style IS NOT {code} AND {own}")
            restyle_cell = TALLY_CELL.replace("coalesce(c.style,-1)", str(code))
            tally = "INSERT INTO tally(gen,kind,char,family,book,production,style,state,quiz,decade,n) SELECT"
            override_stmts = []
            if m.has_locks and args.force_override_human:
                at = round(time.time() * 1000)
                override_stmts = [
                    (f"INSERT INTO field_lock_audit(crop,field,action,old_cut,new_cut,old_value,new_value,actor,submission,reason,at) "
                     f"SELECT l.crop,l.field,'override',l.cut,NULL,l.verified_value,NULL,'publish',l.submission,json_object('reason','book-style','by',l.actor,'at',l.at),{at} "
                     f"FROM crop_field_locks l WHERE l.field={int(Field.STYLE)} AND l.crop IN (SELECT c.id {changing});"),
                    f"DELETE FROM crop_field_locks WHERE field={int(Field.STYLE)} AND crop IN (SELECT c.id {changing});",
                ]
            style_sql.append([
                *override_stmts,
                f"{tally} {gen},{TALLY_CELL},-count(*) {changing} GROUP BY {TALLY_CELL} ON CONFLICT DO UPDATE SET n=n+excluded.n;",
                f"{tally} {gen},{restyle_cell},count(*) {changing} GROUP BY {TALLY_CELL} ON CONFLICT DO UPDATE SET n=n+excluded.n;",
                # A book's style is a fact about the document, not a review's: no revision moves.
                f"UPDATE crops SET style={code}"
                + (f",{book_style_stamp[0]}={book_style_stamp[2]}" if (book_style_stamp := m._stage_stamp("style")) else "")
                + f" WHERE id IN (SELECT c.id {changing});"])
    if based_pairs:
        based_sql = []
        for i in range(0, len(based_pairs), RESTYLE):
            pairs = ",".join(f"({bid},{code})" for bid, code in based_pairs[i:i + RESTYLE])
            based_sql.append(
                f"UPDATE reviews AS r SET base_style=b.column2 "
                f"FROM crops c JOIN (VALUES {pairs}) AS b ON b.column1=c.book "
                f"WHERE r.crop=c.id AND c.kind<2 AND r.base_style IS NOT b.column2 AND {OWN_STYLE};"
            )
        style_sql.append(based_sql)

    # Replacements are numbered once every crop of the catalogue has its id. None removes the field.
    for cid, text_id in naming:
        target = m.known(replacing[text_id]) if replacing[text_id] else None
        retiring_now = m.touched_pages.get(cid // PAGE, {}).get(cid % PAGE)
        if retiring_now:
            retiring_now[0]["replaced_by"] = target
        elif entry(cid).get("replaced_by") != target:
            # Already retired: a replacement named since, or one the entry holds as a text id, is set.
            m.touched_pages[cid // PAGE][cid % PAGE] = ({"id": text_id, "retired": True, "replaced_by": target}, True)

    # Runs: those starting at this catalogue's crops follow it; those touching a retired crop go. A run
    # with a crop a grapheme claim reads as another grapheme is filed under it, as the Worker files it
    # when the claim is made. The local copy first takes D1's rows of the runs the Worker moved. A run of
    # a claimed or moved crop is taken out and put in whatever key a claim files it under by the time
    # the part lands, and `reconcile` files it from the claims as they then stand.
    runs_note, scope, texts, heads, claimed = "", {"books": set(), "shards": set()}, {}, {}, set()
    recut_ids = {m.known(t) for t in recut}
    if not args.no_runs and (crop_ids or retired):
        claimed = take_moves(m.runs)
        heads = claimed_heads(m.atlas, recut_ids)
        claimed |= set(heads)
    # A crop the catalogue names in `runless` starts no run now: its runs go (relabel.py, a くの字点's lower half).
    # One left out as it stands keeps its runs.
    runless = {m.known(i) for (i,) in src.execute("SELECT id FROM runless") if i not in kept} - {None} if (not args.no_runs and "runless" in tables) else set()
    if not args.no_runs and ((crop_ids and "unit_ngrams" in tables) or retired):
        want, seen_firsts, missing = {}, set(), 0
        behind_set = set(behind_site) if "behind_site" in locals() else set()
        kept_as = {}
        for i in kept:
            cid = m.known(i)
            if i in behind_set and cid in m.held:
                live_char = m.held[cid]["char"]
                kept_as[cid] = (m.atlas.execute(
                    "SELECT g.text, h.text FROM graphemes g JOIN graphemes h ON h.id=coalesce(g.head, g.id) WHERE g.text=?",
                    (live_char,)).fetchone() if live_char is not None else None)
            else:
                kept_as[cid] = m.atlas.execute(
                    "SELECT g.text, h.text FROM crops c JOIN graphemes g ON g.id=c.char JOIN graphemes h ON h.id=coalesce(g.head, g.id) WHERE c.id=?",
                    (cid,)).fetchone()
        # A crop whose runs hold a removal left out, or a crop left out that has no character, keeps its runs whole: the
        # catalogue's pass over the first, and spell the second by a label that may not be the site's.
        whole = sorted({cid for cid, label in kept_as.items() if not label} | {m.known(i) for i in kept_gone})
        as_they_are = {first for i in range(0, len(whole), 300) for marks in [",".join(map(str, whole[i:i + 300]))]
                       for (first,) in m.runs.execute(f"SELECT first FROM runs WHERE first IN ({marks}) OR second IN ({marks}) OR third IN ({marks})")}
        runless -= as_they_are
        if "unit_ngrams" in tables:
            horizontal(src.execute("SELECT vertical FROM unit_ngrams"))
            for r in src.execute("SELECT * FROM unit_ngrams WHERE vertical"):
                first = crop_ids.get(r["first"])
                if first is None or first in as_they_are:
                    continue
                seen_firsts.add(first)
                members = [first, crop_ids.get(r["second"]) or m.known(r["second"])]
                if r["third"]:
                    members.append(crop_ids.get(r["third"]) or m.known(r["third"]))
                if None in members:
                    missing += 1
                    continue
                if retired & set(members):
                    continue
                spelt, text = as_kept(r["graphemes"] or "", r["text"], members, kept_as)
                graphemes = refolded(spelt, members, heads)
                # Unlabelled runs (graphemes == "") are never searchable on /atlas/runs; omit them
                # from D1 to avoid 30-45% wasted write amplification while keeping `seen_firsts`
                # so an anchor that becomes unlabelled still removes its prior labelled rows.
                if not graphemes:
                    continue
                key = (r["size"], graphemes, r["hand_order"], shuffle(first), first)
                want[key] = (members[1], members[2] if len(members) > 2 else None, m.book(r["document"]))
                if text is not None:
                    texts[(first, r["size"])] = text
                m.runs_seen.add(key)
        if missing:
            sys.exit(f"{missing} runs name crops with no id; nothing published")
        # A crop's runs are replaced only when the catalogue lists runs for it: an incomplete table
        # must not read as "this crop has no runs".
        firsts = sorted(seen_firsts | retired | runless)
        have = {}
        for i in range(0, len(firsts), 500):
            chunk = firsts[i:i + 500]
            marks = ",".join("?" * len(chunk))
            sql = f"SELECT * FROM runs WHERE first IN ({marks})"
            query_args = chunk
            gone = sorted(retired & set(chunk))
            if gone:
                sql += f" OR second IN ({','.join('?' * len(gone))}) OR third IN ({','.join('?' * len(gone))})"
                query_args = chunk + gone + gone
            for r in m.runs.execute(sql, query_args):
                have[tuple(r[k] for k in RUN_KEY)] = (r["second"], r["third"], r["book"])
        # Every run is written down the page, so each counts once in `n` and in `down`.
        delta = defaultdict(int)

        def touch(key, value):
            if key[1]:
                scope["books"].add(value[2])
                scope["shards"].add((key[0], ord(key[1][0])))
        for key, value in have.items():
            if key not in want:
                texts.setdefault((key[4], key[0]), None)
                # Whatever key a claim filed it under since it was read.
                # One element, so a part boundary cannot fall between a statement and the count it guards.
                m.runs_sql.append("\n".join(removal_sql(key[4], key[0])))
                touch(key, value)
        for key, value in want.items():
            old = have.get(key)
            if old is None:
                if claimed & {key[4], *value[:2]}:
                    m.runs_sql.append("\n".join(removal_sql(key[4], key[0]) + addition_sql(key, value)))
                else:
                    m.runs_sql.append(insert("runs", (*RUN_KEY, "second", "third", "book"), (*key, *value)))
                    delta[key[:2]] += 1
            elif old != value:
                # The same run with other crops or another book: only what changed is written.
                changed = ", ".join(f"{c}={lit(v)}" for c, v, w in zip(("second", "third", "book"), value, old) if v != w)
                m.runs_sql.append(f"UPDATE runs SET {changed} WHERE first={key[4]} AND size={key[0]};")
                touch(key, old)
            else:
                continue
            touch(key, value)
        # A run written anew counts again in its shard, though its row is unchanged.
        has_texts = m.runs.execute("SELECT 1 FROM sqlite_master WHERE name='run_text'").fetchone()
        for key in want:
            text = texts.get((key[4], key[0]))
            held_text = m.runs.execute("SELECT text FROM run_text WHERE first=? AND size=?", (key[4], key[0])).fetchone() if has_texts else None
            if key[1] and text != (held_text[0] if held_text else None):
                scope["shards"].add((key[0], ord(key[1][0])))
        for (size, graphemes), dn in delta.items():
            if dn:
                m.runs_sql.append(f"INSERT INTO run_stats(size,graphemes,n,down) VALUES({size},{lit(graphemes)},{dn},{dn}) "
                                  "ON CONFLICT(size,graphemes) DO UPDATE SET n=n+excluded.n, down=down+excluded.down;")
                if dn < 0:
                    m.runs_sql.append(f"DELETE FROM run_stats WHERE size={size} AND graphemes={lit(graphemes)} AND n<=0;")
    if m.runs_sql:
        runs_note = f", {len(m.runs_sql)} run statements"
    # How this catalogue's crops are written: a crop written apart from its family head has its row in
    # run_written, and the runs it is in are counted again in the answers. A crop with no character (a
    # corpus glyph known by its label) keeps its row, which only runs.py derives.
    published = sorted((set(crop_ids.values()) | retired) - {None})
    if not args.no_runs and published and not m.runs.execute("SELECT 1 FROM sqlite_master WHERE name='run_written'").fetchone():
        sys.exit("the local runs have no written crops yet; runs.py --send loads them first")
    if not args.no_runs and published:
        written, held = {}, {}
        for i in range(0, len(published), 500):
            chunk = published[i:i + 500]
            marks = ",".join("?" * len(chunk))
            written.update(m.atlas.execute(f"{WRITTEN} AND c.id IN ({marks})", chunk).fetchall())
            # A claimed crop is written apart from the head its claim reads, whatever its own family.
            for c, char in m.atlas.execute(f"SELECT c.id, g.text FROM crops c JOIN graphemes g ON g.id = c.char WHERE c.id IN ({marks})", chunk):
                if c in heads:
                    if char != heads[c]:
                        written[c] = char
                    else:
                        written.pop(c, None)
            named = {r[0] for r in m.atlas.execute(f"SELECT id FROM crops WHERE char IS NOT NULL AND id IN ({marks})", chunk)}
            held.update((c, w) for c, w in m.runs.execute(f"SELECT crop, char FROM run_written WHERE crop IN ({marks})", chunk)
                        if c in named or c in retired)
        moved = sorted(c for c in held.keys() | written.keys() if held.get(c) != written.get(c))
        m.runs_sql += [f"DELETE FROM run_written WHERE crop={c};" if c not in written else
                       f"INSERT INTO run_written(crop,char) VALUES({c},{lit(written[c])}) ON CONFLICT(crop) DO UPDATE "
                       "SET char=excluded.char WHERE char<>excluded.char;" for c in moved]
        for i in range(0, len(moved), 300):
            chunk = moved[i:i + 300]
            marks = ",".join("?" * len(chunk))
            for size, graphemes in m.runs.execute(f"SELECT size, graphemes FROM runs WHERE first IN ({marks}) OR second IN ({marks}) "
                                                  f"OR third IN ({marks})", chunk * 3):
                if graphemes:
                    scope["shards"].add((size, ord(graphemes[0])))
    # Runs this catalogue cannot rebuild: a relabelled crop that is the second or third of a run
    # anchored on a crop outside the catalogue keeps that run's old text until its first is published.
    if not args.no_runs:
        rebuilt = {k[4] for k in m.runs_seen} | runless
        behind = []
        for i in range(0, len(m.relabelled), 500):
            chunk = m.relabelled[i:i + 500]
            marks = ",".join("?" * len(chunk))
            behind += [r[0] for r in m.runs.execute(f"SELECT first FROM runs WHERE second IN ({marks}) OR third IN ({marks})", chunk + chunk)
                       if r[0] not in rebuilt]
        if behind:
            (run / "runs-behind.json").write_text(json.dumps(sorted(set(behind))))
            runs_note += f"; {len(set(behind))} runs keep an old text until their first crop is published"
    else:
        runs_note = " (runs skipped)"
        (run / "no-runs").write_text("1\n")

    # Pages: those whose crops or facts changed get the next revision, the bundle merged onto the last.
    # A catalogue knows the pages of its own crops alone, so a page's links to its neighbours are set here, over
    # every page of its book the site holds once this publish lands; links a catalogue carries are dropped.
    facts = {r["id"]: {k: v for k, v in json.loads(r["data"]).items() if k not in LINKS}
             for r in src.execute("SELECT id, data FROM pages")} if "pages" in tables else {}
    facts.update(credited)
    # The books whose pages may change: those the catalogue carries a page of, a page new to the site among them,
    # and those a page of which gained or lost a crop in this run, since a page that lost its last one leaves the chain.
    books = {row["book"] for key in facts if (row := m.atlas.execute("SELECT book FROM pages WHERE key=?", (key,)).fetchone())}
    books |= {row["book"] for pid in m.touched_pages if (row := m.atlas.execute("SELECT book FROM pages WHERE id=?", (pid,)).fetchone())}
    books = sorted(books)
    # The facts each changed page is published with, its links among them, and how many pages published
    # before take other neighbours.
    page_facts, relinked = {}, 0
    for i in range(0, len(books), 500):
        chunk, members = books[i:i + 500], defaultdict(list)
        for p in m.atlas.execute(f"SELECT id, key, book FROM pages WHERE book IN ({','.join('?' * len(chunk))})", chunk).fetchall():
            held = published_facts(p["id"])
            base = None if held is None else {k: v for k, v in held.items() if k not in LINKS}
            record = facts.get(p["key"], base)
            if (
                base is not None
                and p["key"] in facts
                and isinstance(base.get("crops"), list)
                and isinstance(record.get("crops"), list)
            ):
                seen = set(record["crops"])
                record = {**record, "crops": [*record["crops"], *(cid for cid in base["crops"] if cid not in seen)]}
            # A page with no facts (crops with no page, corpus glyphs) has no page view, and one whose crops are all
            # retired shows none, so nothing links to either; such a page keeps the links it has.
            if record is not None and m.atlas.execute("SELECT 1 FROM crops WHERE id >= ? AND id < ? LIMIT 1",
                                                      (p["id"] * PAGE, (p["id"] + 1) * PAGE)).fetchone():
                members[p["book"]].append((p["id"], p["key"], record, held, record != base))
        for pages in members.values():
            links = page_links([(key, record.get("page_number")) for _, key, record, _, _ in pages])
            for pid, key, record, held, changed in pages:
                # Facts published without a link name no neighbour, as a null does.
                moved = links[key] != tuple((held or {}).get(k) for k in LINKS)
                if changed or moved:
                    page_facts[pid] = {**record, **dict(zip(LINKS, links[key], strict=True))}
                    m.touched_pages.setdefault(pid, {})
                    relinked += bool(moved and held is not None)
    # A hosted photograph leaves the image key map when its page stops naming it: the page's facts name
    # another or none, or the page has no live crop left, retired or withdrawn.
    files, unmapped, photos_leaving = [], set(), defaultdict(set)
    for pid, entries in m.touched_pages.items():
        p = m.atlas.execute("SELECT * FROM pages WHERE id=?", (pid,)).fetchone()
        previous = bundle_of(pid)
        merged = dict(previous["by_slot"])
        touched = pid in page_facts
        for slot, (new_entry, row_changed) in entries.items():
            old = merged.get(slot, {})
            # A crop's new record replaces its old one, so a field the record no longer has goes. A
            # retired crop keeps its record; an image keeps its pack place when the catalogue could
            # not look it up.
            new = {k: v for k, v in {**old, **new_entry, "slot": slot}.items() if v is not None} \
                if new_entry.get("retired") and not new_entry.get("withdrawn") else {"slot": slot, **new_entry}
            if new_entry.get("withdrawn"):
                unmapped |= image_keys(old) - shared
            for field in ("image", "context_image"):
                if field + "_place" not in new and field + "_place" in old and new.get(field) == old.get(field):
                    new[field + "_place"] = old[field + "_place"]
            # A crop's earlier cuts stay, and when its cut was recorded; a record that names cuts sets those it
            # names, and a re-cut its new time.
            if "cuts" in old and not new.get("retired"):
                new["cuts"] = merged_cuts(old["cuts"], new.get("cuts"))
            if "cut_at" not in new and not new.get("retired"):
                new.update({k: old[k] for k in ("cut_at", "encodings") if k in old and k not in new})
            touched = touched or row_changed or new != merged.get(slot)
            merged[slot] = new
        if not touched:
            continue
        rev = p["rev"] + 1
        shown = page_facts.get(pid, previous.get("page"))
        if photo_key(shown) and all(e.get("retired") or e.get("withdrawn") for e in merged.values()):
            shown = {k: v for k, v in shown.items() if k != "photo"}
        if (held := photo_key(previous.get("page"))) and held != photo_key(shown):
            photos_leaving[p["book"]].add((pid, held))
        body = {"key": p["key"], "book": p["book"], "rev": rev, "page": shown,
                "crops": sorted(merged.values(), key=lambda e: e["slot"])}
        path = run / "pages" / f"{pid}-{rev}.json.gz"
        path.write_bytes(gzip.compress(json.dumps(body, ensure_ascii=False).encode()))
        files.append(path)
        next_slot = m.ids.execute("SELECT next_slot FROM pages WHERE id=?", (pid,)).fetchone()[0]
        # The revision moves in the same part as the page's rows, so a reader sees the old page or the new.
        m.page_sql[pid].append(f"UPDATE pages SET rev={rev}, next_slot=max(next_slot,{next_slot}) WHERE id={pid};")
        m.atlas.execute("UPDATE pages SET rev=?, next_slot=max(next_slot,?) WHERE id=?", (rev, next_slot, pid))
    shown_now = {int(f.name.split("-")[0]): photo_key(json.loads(gzip.decompress(f.read_bytes()))["page"]) for f in files} \
        if photos_leaving else {}
    for book, leaving in photos_leaving.items():
        # A photograph another page of the book still shows stays mapped. A photograph's key names its
        # document (`export_cloudflare.PagePhotos`), so no page of another book shows it.
        kept = {shown_now[row["id"]] if row["id"] in shown_now else photo_key(published_facts(row["id"]))
                for row in m.atlas.execute("SELECT id FROM pages WHERE book=?", (book,)).fetchall()}
        unmapped |= {key for _, key in leaving} - kept
    stray = [pid for pid, statements in m.page_sql.items() if statements and pid not in {int(f.name.split("-")[0]) for f in files}]
    if stray:
        sys.exit(f"pages {stray[:5]} have row changes but no new bundle; nothing published")

    # The publication's style of each crop it speaks for, kept for the crops a reviewer gave one, which only D1 knows.
    # It changes no page, and writes only the overlay rows of those crops whose base differs.
    if "base_styles" in tables:
        # The publication's style beside a reviewer's that comes back (undo.py), which the crop's own row no longer says.
        base = {m.known(r["id"]): m.code("style", r["style"]) for r in src.execute("SELECT id, style FROM base_styles")}
        m.base_styles = [(cid, code) for cid, code in m.base_styles if cid not in base] + sorted(base.items())
    based_sql = [f"UPDATE reviews AS r SET base_style=v.column2 FROM (VALUES {','.join(f'({cid},{lit(code)})' for cid, code in m.base_styles[i:i + BASE_CHUNK])}) "
                 f"AS v WHERE r.crop=v.column1 AND r.base_style IS NOT v.column2 AND (SELECT {OWN_STYLE} FROM crops c WHERE c.id=r.crop);"
                 for i in range(0, len(m.base_styles), BASE_CHUNK)]
    if "restores" in tables and m.has_locks:
        fields = {name: field for field, name in FIELD_NAMES.items()}
        for r in src.execute("SELECT id, field, value, actor, submission, at FROM restores ORDER BY id, field"):
            cid = m.known(r["id"])
            row = cid is not None and m.atlas.execute("SELECT char, cut FROM crops WHERE id=?", (cid,)).fetchone()
            if row:
                m.restore_lock(cid, fields[r["field"]], {"value": r["value"], "by": r["actor"], "submission": r["submission"], "at": r["at"]}, row["char"], row["cut"])
    groups = ([m.head] + [m.page_sql[pid] for pid in sorted(m.page_sql)] + flag_sql + style_sql
              + [m.style_rows[i:i + BASE_CHUNK] for i in range(0, len(m.style_rows), BASE_CHUNK)] + ([based_sql] if based_sql else [])
              + ([m.restore_sql] if m.restore_sql else []))
    atlas_parts = write_parts(run, "atlas", [g for g in groups if g])
    runs_parts = write_parts(run, "runs", [[s] for s in m.runs_sql]) if m.runs_sql else 0
    (run / "guarded.json").write_text(json.dumps(m.guarded))
    if m.replaced:
        for e in m.replaced:
            row = m.atlas.execute("SELECT revision FROM crops WHERE id=?", (e["crop"],)).fetchone()
            e["left_at"] = row["revision"] + (e["crop"] in m.unmarked) if row else None
        (run / "replaced.json").write_text(json.dumps(m.replaced, ensure_ascii=False, indent=1))
        counts = Counter(e["change"] for e in {(e["id"], e["change"]): e for e in m.replaced}.values())
        people = {e["by"] for e in m.replaced if e["by"]}
        print(f"replaces values {len(people)} people set on {len({e['id'] for e in m.replaced})} crops: "
              + ", ".join(f"{count} {field}" for field, count in sorted(counts.items()))
              + f" (each crop, its earlier value, who set it and when in {run.name}/replaced.json)", flush=True)
        for e in m.replaced[:20]:
            print(f"  {e['id']} {e['change']}: " + (f"{e['from'] or 'none'} -> {e['to'] or 'none'}" if "to" in e else f"held {e['field']}")
                  + ({"review": " (flagged)", "forms": " (forms issue)"}.get(e.get("flag"), "")), flush=True)
    if cut_again:
        (run / "recut.json").write_text(json.dumps(cut_again))
    (run / "run-answers.json").write_text(json.dumps({"books": sorted(scope["books"]), "shards": sorted(scope["shards"]),
                                                      "texts": [[*k, v] for k, v in sorted(texts.items())]}))
    statements = sum(len(g) for g in groups)
    (run / "stale.json").write_text(json.dumps(m.stale))
    voted = [votes.write(run / "votes", pid, m.votes[pid]) for pid in sorted(m.voted)
             if votes.encode(m.votes[pid]) != ((OUT / "votes" / f"{pid}.json.gz").read_bytes()
                                              if (OUT / "votes" / f"{pid}.json.gz").exists() else None)]
    print(f"{n} crops read, {statements} statements in {atlas_parts} parts{runs_note} in {runs_parts} parts, "
          f"{len(files)} pages, {len(voted)} vote objects -> {run}", flush=True)
    for held, title in m.retitled.values():
        print(f"title: {held} -> {title}", flush=True)
    if relinked:
        print(f"{relinked} pages published before take other neighbours in their book", flush=True)
    if unmapped:
        (run / "unmapped.json").write_text(json.dumps(sorted(unmapped)))
        print(f"{len(unmapped)} images of withdrawn crops leave the image key map", flush=True)
    if pack_ends:
        (run / "image-packs.json").write_text(json.dumps(pack_ends))
    if fresh_media:
        (run / "media.json").write_text(json.dumps(fresh_media))
    if flags:
        (run / "flags.json").write_text(json.dumps({**flags, "at": at}))
        print("flags to send: " + ", ".join(f"{len(v)} {k}" for k, v in sorted(flags.items())) + f" (ids in {run.name}/flags.json)",
              flush=True)
    styled_crops = sum(map(len, restyled.values()))
    if styled_crops:
        (run / "restyled.json").write_text(json.dumps(sorted(cid for crops in restyled.values() for cid, _, _ in crops)))
        moved = style_index_entries(m.atlas, [cid for crops in restyled.values() for cid, _, _ in crops])
        (run / "styles.json").write_text(json.dumps({"crops": styled_crops, "index_entries": moved, "tally_rows": tally_rows}))
        print(f"styles: {styled_crops} crop rows change style; index entries holding style that move: "
              + ", ".join(f"{k} {v}" for k, v in sorted(moved.items())) + f" ({sum(moved.values())} in all); "
              f"{tally_rows} tally row writes. D1 writes about {styled_crops + sum(moved.values()) + tally_rows} rows "
              f"(up to {styled_crops + 2 * sum(moved.values()) + tally_rows} if it counts an index entry's move as two)", flush=True)
    if unbooked:
        print(f"{len(unbooked)} styled documents are no book of the layout, e.g. {unbooked[0]}", flush=True)
    if unresolved:
        (run / "unreplaced.txt").write_text("\n".join(unresolved) + "\n")
        print(f"{len(unresolved)} retired crops have no live crop on their redirect chain and name no replacement "
              f"(all in {run.name}/unreplaced.txt), for example: " + "; ".join(unresolved[:5]), flush=True)
    if m.stale:
        print(f"{len(m.stale)} crops have a newer review on the site than in this catalogue; their review columns were "
              f"left as published (ids in {run.name}/stale.json)", flush=True)
    # The local copy takes the changes only from the part files, after D1 has taken them.
    m.atlas.rollback()
    m.runs.rollback()
    if dry:
        m.ids.rollback()
        mark(run, "dry run")
        print("dry run: nothing allocated, sent or changed")
        return
    if withdraw_refused:
        (run / "refused-withdrawals.txt").write_text("\n".join(withdraw_refused) + "\n")
    if styled_crops and args.approve_styles != styled_crops:
        m.ids.rollback()
        mark(run, "styles not approved")
        sys.exit(f"{styled_crops} crops would change style; nothing sent. Send with --approve-styles {styled_crops} once the "
                 "owner has approved the dry run's figures")
    try:
        verify_media_packs(pack_ends, send_catalogue_packs(pack_ends, catalogue.parent if catalogue else None))
    except SystemExit:
        m.ids.rollback()
        mark(run, "packs missing")
        raise
    if args.no_runs:
        owed = None
    else:
        m.runs.execute(ANSWERS_OWED)
        owed = m.runs.execute("SELECT 1 FROM answers_owed LIMIT 1").fetchone()
    if not atlas_parts and not runs_parts and not voted and not withdraw_refused and (args.no_runs or not pending()) and not owed:
        m.ids.rollback()
        mark(run, "nothing to send")
        # Nothing else is written, so the new image keys go into the local shards here.
        if fresh_media:
            media_map.merge(fresh_media)
        media_map.send(upload)
        print("nothing changed")
        return
    # The allocation and the record that this publish is pending are one transaction.
    m.ids.execute("INSERT INTO pending VALUES(?)", (run.name,))
    m.ids.commit()
    mark(run, "allocated")
    deliver(m, run, no_runs=args.no_runs)
    print(f"published {stamp}")
    answer()
    refuse_withdrawals(run)
    if D1_QUERY_META["queries"]:
        print(
            f"d1 queries: {D1_QUERY_META['queries']} "
            f"({D1_QUERY_META['rows_read']:,} rows read, {D1_QUERY_META['rows_written']:,} rows written)",
            flush=True,
        )


def answer():
    """The publication's answers, so the counts follow this publish (answers.py); the lock is held."""
    import answers
    answers.publication(False)


if __name__ == "__main__":
    main()
