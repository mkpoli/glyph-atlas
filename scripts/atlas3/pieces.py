"""Take the pieces of split characters off the site, with a way back.

    python3 scripts/atlas3/pieces.py plan <list.json> <folder> --name <name> [--reviewed]
    python3 scripts/atlas3/pieces.py apply <folder>
    python3 scripts/atlas3/pieces.py undo <folder>

`list.json` holds one object per piece, `{"id": …, "into": …}`: the crop to take off, and the crop of the
whole character it belongs to. A piece without `into` belongs to none (a stain, a rule, a second box on the
same character). Ids are text ids or the ids of the public URLs.

A piece with `into` is merged as the page editor merges crops (`mergeCrops` in routes/review.ts): its row
leaves `crops` and stays in `crop_merges` as a snapshot, and its old number leads to the whole character. The
whole character keeps its box and its review state, since nobody judged it here. A piece without `into` is
flagged with the issue `removed`, as a box taken away in the page editor is, and the page no longer draws it.

`plan` reads D1 and writes `apply.sql` and `undo.sql`; it sends nothing. It stops, with nothing written, when
a piece cannot be taken off, and when a person already checked or flagged one, unless `--reviewed` says that
the list was made with that in view. `apply` sends the first file and `undo` the second, each whole or not at
all; `apply` changes nothing when a piece changed since the plan. `undo` brings back every piece except a
removed one whose state a review or a publication set since, which it lists. Nothing is
undone once a publication has retired the number of a merged piece.
"""
import argparse
import gzip
import json
import re
import sqlite3
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import publish
from publish import PUBLISHER, TALLY_CELL, lit
from unlisted import fetch_record

from glyph_atlas.crop_ids import CROCKFORD, page_of, public_id

DATABASE = "glyph-atlas-v3"
# The numbers of migrations 0001, 0003, 0010, 0056 and 0058.
CHECKED, FLAGGED = 1, 2
UNDO, FLAG, MERGE = 5, 6, 10
REMOVED = 7
# Events that leave a crop's state as it is: marks, styles, and publications that name other fields only
# (`published`, whose bit 2 is the state; NULL is every field).
PASSING = "(e.kind IN (3,4,9) OR (e.kind=8 AND coalesce(e.published,2)&2=0))"
# The removed pieces one submission names, as the Worker's requests hold.
CHUNK = 96
GEN = "(SELECT gen FROM generation WHERE id=0)"
ACTOR = f"(SELECT id FROM actors WHERE key={lit(PUBLISHER)})"
TALLY = "INSERT INTO tally(gen,kind,char,family,book,production,style,state,quiz,decade,n)"
ADDED = "ON CONFLICT DO UPDATE SET n=n+excluded.n;"
LISTED = "ON CONFLICT(crop) DO UPDATE SET gen=excluded.gen WHERE touched.gen<>excluded.gen;"
LAST_ISSUE = "(SELECT coalesce(p.kept_issue,p.issue) FROM events p WHERE p.crop=c.id AND p.revision<=c.revision ORDER BY p.revision DESC LIMIT 1)"


def number(text, ids):
    """The number of a crop named by its text id or its public id, or None."""
    if ":" in text:
        row = ids.execute("SELECT id FROM ids WHERE text=?", (text,)).fetchone()
        return row[0] if row else None
    if not re.fullmatch(f"[{CROCKFORD[1:]}][{CROCKFORD}]{{0,10}}", text):
        return None
    cid = 0
    for ch in text:
        cid = cid * 32 + CROCKFORD.index(ch)
    return cid


def entry_of(crop, rev):
    """The entry of a crop in its page's bundle at that revision, {} when there is none, or None when the bundle is
    not on this machine."""
    path = publish.OUT / "pages" / f"{page_of(crop)}-{rev}.json.gz"
    if not path.exists():
        return None
    return next((e for e in json.loads(gzip.decompress(path.read_bytes()))["crops"] if e["slot"] == crop % publish.PAGE), {})


def pages_of(rows):
    """The page each crop stands on. The storage page of a corpus crop holds crops of many pages, so its own
    record names the page, as the site reads it."""
    def page(crop):
        if rows[crop]["kind"] != 1:
            return page_of(crop)
        place = (entry_of(crop, rows[crop]["rev"]) or {}).get("record_place")
        record = fetch_record(place) if place else {}
        return (record.get("source") or {}).get("page_id") or record.get("page_id")

    with ThreadPoolExecutor(8) as pool:
        return dict(zip(rows, pool.map(page, rows), strict=True))


def judge(entries, ids, rows, pages, reviewed=False):
    """The pieces of a list as (crop, target or None), and why any of them cannot be taken off."""
    pieces, wrong, seen = [], [], set()
    for e in entries:
        crop = number(e["id"], ids)
        into = e.get("into")
        target = number(into, ids) if into else None
        row = rows.get(crop)
        if crop in seen:
            wrong.append(f"{e['id']}: listed twice")
        elif row is None:
            wrong.append(f"{e['id']}: not on the site")
        elif row["kind"] not in (0, 1):
            wrong.append(f"{e['id']}: neither a collected nor a corpus crop")
        elif into and rows.get(target) is None:
            wrong.append(f"{e['id']}: {into} is not on the site")
        elif into and (target == crop or rows[target]["kind"] != row["kind"] or pages[crop] is None or pages[target] != pages[crop]):
            wrong.append(f"{e['id']}: {into} is not another crop of its page")
        elif row["state"] in (CHECKED, FLAGGED) and not reviewed:
            wrong.append(f"{e['id']}: a person already {'checked' if row['state'] == CHECKED else 'flagged'} it")
        else:
            pieces.append((crop, target))
        seen.add(crop)
    taken = {crop for crop, _ in pieces}
    wrong += [f"{public_id(crop)}: its whole character {public_id(target)} is on the list too"
              for crop, target in pieces if target in taken]
    return pieces, wrong


def under(key):
    return f"(SELECT id FROM submissions WHERE key={lit(key)})"


def submission(key, request, response):
    dump = [json.dumps(v, ensure_ascii=False, separators=(",", ":")) for v in (request, response)]
    return (f"INSERT INTO submissions(key,actor,request,response,at) VALUES({lit(key)},{ACTOR},{lit(dump[0])},{lit(dump[1])},"
            "unixepoch()*1000);")


def event_revision(crop, row, also="1"):
    """The revision a change moves the crop to. NULL, which `events` refuses, when the crop is no longer as the
    plan read it, so the whole file is taken back."""
    return (f"(SELECT x.revision+1 FROM crops x WHERE x.id={crop} AND x.revision={row['revision']} AND x.cut={row['cut']} "
            f"AND x.state={row['state']} AND {also})")


def object_of(alias, columns):
    return "json_object(" + ",".join(f"'{c}',{alias}.{c}" for c in columns) + ")"


def merge_sql(key, crop, target, row, texts, crop_columns, review_columns):
    """One piece merged into its character, by the statements of `mergeCrops`."""
    one = f"FROM crops c WHERE c.id={crop}"
    review = f"(SELECT {object_of('r', review_columns)} FROM reviews r WHERE r.crop=c.id)"
    earlier = "(SELECT json_group_array(m.id) FROM crop_merges m WHERE m.target=c.id AND m.undone=0)"
    return [
        ("INSERT INTO events(crop,revision,cut,gen,actor,submission,at,kind,label,state,shown) "
         f"VALUES({crop},{event_revision(crop, row, f'EXISTS (SELECT 1 FROM crops t WHERE t.id={target})')},{row['cut']},{GEN},{ACTOR},"
         f"{under(key)},unixepoch()*1000,{MERGE},(SELECT c.char {one}),(SELECT c.state {one}),(SELECT c.char {one}));"),
        (f"INSERT INTO crop_merges(absorbed,target,submission,actor,at,undone,snapshot) SELECT c.id,{target},{under(key)},{ACTOR},"
         f"unixepoch()*1000,0,json_object('crop',{object_of('c', crop_columns)},'review',json({review}),"
         f"'merge_revision',c.revision+1,'was_issue',{LAST_ISSUE},'source_id',{lit(texts.get(crop))},"
         f"'target_source_id',{lit(texts.get(target))},'repointed_merges',json({earlier})) {one};"),
        f"UPDATE crop_merges SET target={target} WHERE target={crop} AND undone=0;",
        f"{TALLY} SELECT {GEN},{TALLY_CELL},-1 {one} {ADDED}",
        f"DELETE FROM reviews WHERE crop={crop};",
        f"DELETE FROM crops WHERE id={crop};",
        f"INSERT INTO touched(crop,gen) VALUES({crop},{GEN}) {LISTED}",
    ]


def remove_sql(key, crop, row):
    """One piece flagged as removed, as publish.py flags a crop with an issue."""
    one = f"FROM crops c WHERE c.id={crop}"
    return [
        ("INSERT INTO events(crop,revision,cut,gen,actor,submission,at,kind,label,state,issue,shown,was_state,was_issue) "
         f"SELECT {crop},{event_revision(crop, row)},{row['cut']},{GEN},{ACTOR},{under(key)},unixepoch()*1000,{FLAG},"
         f"(SELECT c.char {one}),{FLAGGED},{REMOVED},(SELECT c.char {one}),(SELECT c.state {one}),(SELECT {LAST_ISSUE} {one});"),
        f"{TALLY} SELECT {GEN},{TALLY_CELL},-1 {one} {ADDED}",
        ("INSERT INTO reviews(crop,gen,at,char,state,style,quiz,x,y,w,h,base_char,base_state,base_style,base_quiz) "
         f"SELECT c.id,{GEN},unixepoch()*1000,c.char,{FLAGGED},c.style,c.quiz,r.x,r.y,r.w,r.h,c.char,c.state,c.style,c.quiz "
         f"FROM crops c LEFT JOIN reviews r ON r.crop=c.id WHERE c.id={crop} "
         "ON CONFLICT(crop) DO UPDATE SET gen=excluded.gen,at=excluded.at,state=excluded.state;"),
        f"UPDATE crops SET state={FLAGGED},revision=revision+1 WHERE id={crop};",
        f"{TALLY} SELECT {GEN},{TALLY_CELL},1 {one} {ADDED}",
        f"INSERT INTO touched(crop,gen) VALUES({crop},{GEN}) {LISTED}",
    ]


def apply_sql(prefix, pieces, rows, texts, crop_columns, review_columns):
    """The statements that take the pieces off: one submission for each whole character, one for the removed."""
    out = [f"INSERT OR IGNORE INTO actors(key,user,via,at) VALUES({lit(PUBLISHER)},NULL,{lit(PUBLISHER)},unixepoch()*1000);"]
    merged = {}
    for crop, target in pieces:
        if target is not None:
            merged.setdefault(target, []).append(crop)
    for n, (target, crops) in enumerate(merged.items()):
        key, names = f"{prefix}:merge:{n}", [public_id(c) for c in crops]
        out.append(submission(key, {"target": "@merge", "target_id": public_id(target), "sources": names},
                              {"target_id": public_id(target), "merged": names}))
        for crop in crops:
            out += merge_sql(key, crop, target, rows[crop], texts, crop_columns, review_columns)
    removed = [crop for crop, target in pieces if target is None]
    for n in range(0, len(removed), CHUNK):
        key, names = f"{prefix}:removed:{n // CHUNK}", [public_id(c) for c in removed[n:n + CHUNK]]
        out.append(submission(key, {"target": "@flags", "input": {"finding": "removed", "glyphs": [{"id": n} for n in names]}},
                              {"flagged": names}))
        for crop in removed[n:n + CHUNK]:
            out += remove_sql(key, crop, rows[crop])
    return out


def undo_sql(prefix, crop_columns, review_columns):
    """The statements that bring the pieces back, judged by what D1 holds when they run. The last one closes the
    submissions they start from, so a second run finds none."""
    # ':' and ';' are neighbours, so the range holds every submission of the plan and of no other.
    mine = f"IN (SELECT id FROM submissions WHERE key>{lit(prefix + ':')} AND key<{lit(prefix + ';')} AND undone=0)"
    # A piece this run brings back is marked 2 until the end. One whose number has a row again, by a publication
    # or another repair, is there already and keeps that row, its review and its count.
    held = f"FROM crop_merges m WHERE m.submission {mine} AND m.undone=2"

    def of(part, column):
        return f"json_extract(m.snapshot,'$.{part}.{column}')"

    revision = "json_extract(m.snapshot,'$.merge_revision')+1"
    crop_values = ",".join(revision if c == "revision" else of("crop", c) for c in crop_columns)
    review_values = ",".join(of("review", c) for c in review_columns)
    flagged = f"FROM events f JOIN crops c ON c.id=f.crop WHERE f.submission {mine} AND f.kind={FLAG}"
    standing = (f"c.state={FLAGGED} AND NOT EXISTS (SELECT 1 FROM events e WHERE e.crop=f.crop AND e.revision>f.revision "
                f"AND NOT {PASSING})")
    undone = f"FROM events f JOIN events u ON u.crop=f.crop AND u.reverses=f.id JOIN crops c ON c.id=f.crop WHERE f.submission {mine} AND f.kind={FLAG}"
    return [
        f"UPDATE crop_merges SET undone=2 WHERE submission {mine} AND undone=0 AND NOT EXISTS (SELECT 1 FROM crops c WHERE c.id=absorbed);",
        ("INSERT INTO events(crop,revision,cut,gen,actor,submission,at,kind,label,state,issue,shown,reverses) "
         f"SELECT m.absorbed,{revision},{of('crop', 'cut')},{GEN},{ACTOR},m.submission,unixepoch()*1000,{UNDO},{of('crop', 'char')},"
         f"{of('crop', 'state')},json_extract(m.snapshot,'$.was_issue'),{of('crop', 'char')},(SELECT e.id FROM events e WHERE "
         f"e.crop=m.absorbed AND e.submission=m.submission AND e.kind={MERGE}) {held};"),
        f"INSERT INTO crops({','.join(crop_columns)}) SELECT {crop_values} {held};",
        (f"INSERT OR REPLACE INTO reviews({','.join(review_columns)}) SELECT {review_values} {held} "
         "AND json_type(m.snapshot,'$.review')='object';"),
        (f"{TALLY} SELECT {GEN},{TALLY_CELL},1 FROM crops c JOIN crop_merges m ON m.absorbed=c.id WHERE m.submission {mine} "
         f"AND m.undone=2 {ADDED}"),
        f"INSERT INTO touched(crop,gen) SELECT m.absorbed,{GEN} {held} AND 1 {LISTED}",
        # What had been merged into a piece before leads to the piece again.
        ("UPDATE crop_merges SET target=(SELECT m.absorbed " + held.replace("=2", "<>1") + " AND EXISTS (SELECT 1 FROM "
         "json_each(m.snapshot,'$.repointed_merges') j WHERE j.value=crop_merges.id)) WHERE undone=0 AND id IN "
         f"(SELECT j.value FROM crop_merges m, json_each(m.snapshot,'$.repointed_merges') j WHERE m.submission {mine} AND m.undone<>1);"),
        f"UPDATE crop_merges SET undone=1 WHERE submission {mine} AND undone<>1;",
        ("INSERT INTO events(crop,revision,cut,gen,actor,submission,at,kind,label,state,issue,shown,reverses) "
         f"SELECT c.id,c.revision+1,c.cut,{GEN},{ACTOR},f.submission,unixepoch()*1000,{UNDO},c.char,f.was_state,f.was_issue,c.char,f.id "
         f"{flagged} AND {standing};"),
        f"{TALLY} SELECT {GEN},{TALLY_CELL},-1 {undone} AND u.revision=c.revision+1 {ADDED}",
        f"{TALLY} SELECT {GEN},{TALLY_CELL.replace('c.state', 'u.state')},1 {undone} AND u.revision=c.revision+1 {ADDED}",
        (f"UPDATE reviews SET gen={GEN},at=unixepoch()*1000,state=(SELECT f.was_state {undone} AND u.revision=c.revision+1 "
         f"AND c.id=reviews.crop) WHERE crop IN (SELECT c.id {undone} AND u.revision=c.revision+1);"),
        f"INSERT INTO touched(crop,gen) SELECT c.id,{GEN} {undone} AND u.revision=c.revision+1 {LISTED}",
        (f"UPDATE crops SET (state,revision)=(SELECT u.state,u.revision FROM events u WHERE u.crop=crops.id AND "
         f"u.revision=crops.revision+1) WHERE id IN (SELECT c.id {undone} AND u.revision=c.revision+1);"),
        f"UPDATE submissions SET undone=1 WHERE id {mine};",
    ]


def columns(table):
    return [r["name"] for r in publish.query(DATABASE, f"SELECT name FROM pragma_table_info({lit(table)}) ORDER BY cid")]


def plan(args):
    entries = json.loads(args.list.read_text())
    if args.folder.exists():
        sys.exit(f"{args.folder} exists; a plan is written into a new folder")
    if not re.fullmatch(r"[a-z0-9-]+", args.name):
        sys.exit("a name holds lower-case letters, digits and hyphens")
    prefix = f"{PUBLISHER}:pieces:{args.name}"
    if publish.query(DATABASE, f"SELECT 1 AS n FROM submissions WHERE key>{lit(prefix + ':')} AND key<{lit(prefix + ';')} LIMIT 1"):
        sys.exit(f"the name {args.name} was used before")
    ids = sqlite3.connect(f"file:{publish.OUT / 'mirror.sqlite'}?mode=ro", uri=True)
    named = sorted({n for e in entries for t in (e["id"], e.get("into")) if t and (n := number(t, ids)) is not None})
    rows = {}
    for i in range(0, len(named), 200):
        rows.update((r["id"], r) for r in publish.query(
            DATABASE, f"SELECT c.id,c.kind,c.state,c.cut,c.revision,p.rev FROM crops c JOIN pages p ON p.id=c.id/{publish.PAGE} WHERE c.id IN ({','.join(map(str, named[i:i + 200]))})"))
    pieces, wrong = judge(entries, ids, rows, pages_of(rows), args.reviewed)
    if wrong or not pieces:
        sys.exit("\n".join([*wrong, f"{len(wrong)} of {len(entries)} pieces cannot be taken off; nothing written"]))
    texts = {n: row[0] for n in named if (row := ids.execute("SELECT text FROM ids WHERE id=?", (n,)).fetchone())}
    crop_columns, review_columns = columns("crops"), columns("reviews")
    args.folder.mkdir(parents=True)
    for name, body in (("apply", apply_sql(prefix, pieces, rows, texts, crop_columns, review_columns)),
                       ("undo", undo_sql(prefix, crop_columns, review_columns))):
        body.append(f"INSERT INTO imports(stamp,at) VALUES({lit(f'{prefix}:{name}')},unixepoch());")
        (args.folder / f"{name}.sql").write_text("\n".join(body) + "\n")
    (args.folder / "plan.json").write_text(json.dumps(
        {"prefix": prefix, "pieces": [{"id": public_id(c), "into": t and public_id(t)} for c, t in pieces]}, indent=1) + "\n")
    print(f"{sum(t is not None for _, t in pieces)} pieces to merge, {sum(t is None for _, t in pieces)} to remove -> {args.folder}")


def retired(prefix):
    """The merged pieces with the revision of their page, and those whose number a publication has retired since: a
    row alone would count them and never show them."""
    held = publish.query(DATABASE, "SELECT m.absorbed AS crop,p.rev FROM crop_merges m JOIN submissions s ON s.id=m.submission "
                         f"JOIN pages p ON p.id=m.absorbed/{publish.PAGE} WHERE m.undone=0 AND s.key>{lit(prefix + ':')} AND s.key<{lit(prefix + ';')} ORDER BY 1")
    out = []
    for r in held:
        entry = entry_of(r["crop"], r["rev"])
        if entry is None:
            out.append((r["crop"], "the entries of its page are not on this machine"))
        elif entry.get("retired"):
            out.append((r["crop"], "retired by a publication since"))
    return held, out


def deliver(args):
    prefix = json.loads((args.folder / "plan.json").read_text())["prefix"]
    if args.command == "undo" and not publish.applied(DATABASE, f"{prefix}:apply"):
        sys.exit("this plan was not applied; nothing to undo")
    file = args.folder / f"{args.command}.sql"
    if args.command == "undo":
        held, gone = retired(prefix)
        if gone:
            sys.exit("\n".join([*(f"{public_id(c)}: {why}" for c, why in gone), "nothing undone; a publication has to put these back"]))
        # A publication between that look and the write moves the page on: the stamp, there already, is then refused.
        moved = " OR ".join(f"(id={page_of(r['crop'])} AND rev<>{r['rev']})" for r in {page_of(r["crop"]): r for r in held}.values())
        file = args.folder / "undo-now.sql"
        file.write_text((f"INSERT INTO imports(stamp,at) SELECT {lit(f'{prefix}:apply')},0 FROM pages WHERE {moved} LIMIT 1;\n" if moved else "")
                        + (args.folder / "undo.sql").read_text())
    if not publish.send(DATABASE, file, f"{prefix}:{args.command}"):
        sys.exit(f"{args.command}.sql did not apply; D1 is as it was. If a piece changed since the plan, make a new one")
    if args.command == "undo":
        kept = publish.query(DATABASE, "SELECT f.crop FROM events f JOIN submissions s ON s.id=f.submission WHERE "
                             f"s.key>{lit(prefix + ':')} AND s.key<{lit(prefix + ';')} AND f.kind={FLAG} AND NOT EXISTS "
                             "(SELECT 1 FROM events u WHERE u.crop=f.crop AND u.reverses=f.id)")
        for r in kept:
            print(f"{public_id(r['crop'])}: changed since, left as it is")
    print(f"{args.command}: done")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    one = commands.add_parser("plan")
    one.add_argument("list", type=Path)
    one.add_argument("folder", type=Path)
    one.add_argument("--name", required=True)
    one.add_argument("--reviewed", action="store_true")
    for name in ("apply", "undo"):
        commands.add_parser(name).add_argument("folder", type=Path)
    args = parser.parse_args(argv)
    plan(args) if args.command == "plan" else deliver(args)


if __name__ == "__main__":
    main()
