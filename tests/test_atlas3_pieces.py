import gzip
import importlib
import json
import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "atlas3"))
pieces = importlib.import_module("pieces")

PAGE = 7 << 24
WHOLE, LEFT, RIGHT, STAIN, OTHER = (PAGE + n for n in range(5))
FAR = 8 << 24
TEXTS = {WHOLE: "ex:whole", LEFT: "ex:left", RIGHT: "ex:right", STAIN: "ex:stain", OTHER: "ex:other", FAR: "ex:far"}


@pytest.fixture
def site(tmp_path, monkeypatch):
    """A site of six crops on two pages, its files imported whole or not at all."""
    db = sqlite3.connect(":memory:", isolation_level=None)
    db.row_factory = sqlite3.Row
    for path in sorted((ROOT / "apps/cloudflare/migrations-atlas").glob("*.sql")):
        db.executescript(path.read_text())
    db.executescript(f"""INSERT OR REPLACE INTO generation VALUES(0,1);
        INSERT INTO books(id,key) VALUES(1,'b'); INSERT INTO graphemes(id,text,head) VALUES(1,'林',1),(2,'木',2);
        INSERT INTO pages(id,key,book,rev,next_slot) VALUES(7,'b:7',1,1,5),(8,'b:8',1,1,1);
        INSERT INTO crops(id,kind,book,char,style,state,quiz,shuffle,cut,revision,year) VALUES
          ({WHOLE},0,1,1,0,0,1,1,1,2,1700),({LEFT},0,1,2,0,0,1,2,0,0,1700),({RIGHT},0,1,2,0,3,1,3,0,1,1700),
          ({STAIN},0,1,NULL,NULL,0,0,4,0,0,NULL),({OTHER},0,1,2,0,1,1,5,0,4,1700),({FAR},0,1,1,0,0,1,6,0,0,1700);
        INSERT INTO reviews(crop,gen,at,char,state,style,quiz,x,y,w,h) VALUES({RIGHT},1,5,2,3,0,1,1,2,3,4);""")
    db.execute(f"INSERT INTO tally(gen,kind,char,family,book,production,style,state,quiz,decade,n) SELECT 1,{pieces.TALLY_CELL},count(*) "
               f"FROM crops c GROUP BY {pieces.TALLY_CELL}")
    out = tmp_path / "out"
    out.mkdir()
    (out / "pages").mkdir()
    for page in (7, 8):
        entries = {"crops": [{"slot": n % pieces.publish.PAGE, "id": t} for n, t in TEXTS.items() if n // pieces.publish.PAGE == page]}
        (out / "pages" / f"{page}-1.json.gz").write_bytes(gzip.compress(json.dumps(entries).encode()))
    ids = sqlite3.connect(out / "mirror.sqlite")
    ids.execute("CREATE TABLE ids(text TEXT PRIMARY KEY, id INTEGER)")
    ids.executemany("INSERT INTO ids VALUES(?,?)", [(t, n) for n, t in TEXTS.items()])
    ids.commit()

    def send(_, file, stamp):
        if db.execute("SELECT 1 FROM imports WHERE stamp=?", (stamp,)).fetchone():
            return True
        try:
            db.executescript("BEGIN;" + Path(file).read_text() + "COMMIT;")
        except sqlite3.Error:
            db.execute("ROLLBACK")
            return False
        return True

    monkeypatch.setattr(pieces.publish, "OUT", out)
    monkeypatch.setattr(pieces.publish, "query", lambda _, sql: [dict(r) for r in db.execute(sql)])
    monkeypatch.setattr(pieces.publish, "send", send)
    return db


def planned(tmp_path, entries, *more, name="t"):
    (tmp_path / "list.json").write_text(json.dumps(entries))
    pieces.main(["plan", str(tmp_path / "list.json"), str(tmp_path / name), "--name", name, *more])
    return tmp_path / name


def table(db, name, without=()):
    return [{k: v for k, v in dict(r).items() if k not in without} for r in db.execute(f"SELECT * FROM {name} ORDER BY 1")]


def counts(db):
    """The counts the site keeps, and the crops counted afresh."""
    kept = {tuple(r)[:-1]: r["n"] for r in db.execute("SELECT kind,char,family,book,production,style,state,quiz,decade,sum(n) AS n "
                                                      "FROM tally GROUP BY 1,2,3,4,5,6,7,8,9") if r["n"]}
    cell = pieces.TALLY_CELL
    return kept, {tuple(r)[:-1]: r["n"] for r in db.execute(f"SELECT {cell},count(*) AS n FROM crops c GROUP BY {cell}")}


LIST = [{"id": "ex:left", "into": "ex:whole"}, {"id": "ex:right", "into": pieces.public_id(WHOLE)}, {"id": "ex:stain"}]


def test_pieces_go_and_come_back(site, tmp_path):
    crops, reviews = table(site, "crops", ["revision"]), table(site, "reviews")
    whole = table(site, "crops")[0]
    folder = planned(tmp_path, LIST)
    assert table(site, "crops", ["revision"]) == crops
    pieces.main(["apply", str(folder)])
    assert [r["id"] for r in table(site, "crops")] == [WHOLE, STAIN, OTHER, FAR]
    assert table(site, "crops")[0] == whole
    assert [tuple(r) for r in site.execute("SELECT absorbed,target,undone FROM crop_merges ORDER BY absorbed")] == [
        (LEFT, WHOLE, 0), (RIGHT, WHOLE, 0)]
    snapshot = json.loads(site.execute("SELECT snapshot FROM crop_merges WHERE absorbed=?", (RIGHT,)).fetchone()[0])
    assert snapshot["crop"]["id"] == RIGHT and snapshot["review"]["w"] == 3 and snapshot["merge_revision"] == 2
    assert (snapshot["source_id"], snapshot["target_source_id"]) == ("ex:right", "ex:whole")
    assert tuple(site.execute("SELECT state,revision FROM crops WHERE id=?", (STAIN,)).fetchone()) == (pieces.FLAGGED, 1)
    assert site.execute("SELECT issue FROM events WHERE crop=?", (STAIN,)).fetchone()[0] == pieces.REMOVED
    assert {r["crop"] for r in site.execute("SELECT crop FROM touched")} == {LEFT, RIGHT, STAIN}
    kept, fresh = counts(site)
    assert kept == fresh

    pieces.main(["undo", str(folder)])
    assert table(site, "crops", ["revision"]) == crops
    assert [r for r in table(site, "reviews") if r["crop"] == RIGHT] == reviews
    assert [r["revision"] for r in table(site, "crops")] == [2, 2, 3, 2, 4, 0]
    assert [r["undone"] for r in site.execute("SELECT undone FROM crop_merges")] == [1, 1]
    kept, fresh = counts(site)
    assert kept == fresh
    after = "\n".join(site.iterdump())
    site.executescript("\n".join(line for line in (folder / "undo.sql").read_text().splitlines() if "INTO imports" not in line))
    assert "\n".join(site.iterdump()) == after


def test_nothing_is_taken_when_one_piece_changed_since_the_plan(site, tmp_path):
    folder = planned(tmp_path, LIST)
    site.execute("UPDATE crops SET revision=revision+1 WHERE id=?", (STAIN,))
    before = "\n".join(site.iterdump())
    with pytest.raises(SystemExit, match="did not apply"):
        pieces.main(["apply", str(folder)])
    assert "\n".join(site.iterdump()) == before
    with pytest.raises(SystemExit, match="not applied"):
        pieces.main(["undo", str(folder)])


@pytest.mark.parametrize(("entry", "why"), [
    ({"id": "ex:none"}, "not on the site"), ({"id": "ex:left", "into": "ex:none"}, "ex:none is not on the site"),
    ({"id": "ex:left", "into": "ex:far"}, "not another crop of its page"), ({"id": "ex:left", "into": "ex:left"}, "not another crop"),
    ({"id": "ex:other"}, "already checked"), ({"id": "ex:stain", "into": "ex:right"}, "is on the list too"),
    ({"id": "ex:right"}, "listed twice")])
def test_a_list_with_a_doubtful_piece_writes_nothing(site, tmp_path, entry, why):
    with pytest.raises(SystemExit, match=why):
        planned(tmp_path, [{"id": "ex:right", "into": "ex:whole"}, entry])
    assert not (tmp_path / "t").exists()


def test_a_removed_piece_reviewed_since_stays_as_reviewed(site, tmp_path, capsys):
    folder = planned(tmp_path, [*LIST, {"id": "ex:other"}], "--reviewed")
    pieces.main(["apply", str(folder)])
    # A publication names the stain's box only; a person checks the other crop again.
    for crop, kind, state, published in ((STAIN, 8, pieces.FLAGGED, 8), (OTHER, 0, pieces.CHECKED, None)):
        site.execute("INSERT INTO events(crop,revision,cut,gen,actor,submission,at,kind,state,published) "
                     "SELECT id,revision+1,cut,1,1,1,9,?,?,? FROM crops WHERE id=?", (kind, state, published, crop))
        site.execute("UPDATE crops SET revision=revision+1,state=? WHERE id=?", (state, crop))
    site.execute("DELETE FROM tally")
    pieces.main(["undo", str(folder)])
    assert f"{pieces.public_id(OTHER)}: changed since" in capsys.readouterr().out
    rows = {r["id"]: r for r in table(site, "crops")}
    assert (rows[STAIN]["state"], rows[STAIN]["revision"], rows[OTHER]["revision"]) == (0, 3, 6)


def test_an_earlier_merge_follows_the_piece_and_returns_to_it(site, tmp_path):
    first = planned(tmp_path, [{"id": "ex:left", "into": "ex:right"}], name="first")
    pieces.main(["apply", str(first)])
    second = planned(tmp_path, [{"id": "ex:right", "into": "ex:whole"}], name="second")
    pieces.main(["apply", str(second)])
    target = "SELECT target FROM crop_merges WHERE absorbed=? AND undone=0"
    assert site.execute(target, (LEFT,)).fetchone()[0] == WHOLE
    pieces.main(["undo", str(second)])
    assert site.execute(target, (LEFT,)).fetchone()[0] == RIGHT
    pieces.main(["undo", str(first)])
    assert len(table(site, "crops")) == 6
    kept, fresh = counts(site)
    assert kept == fresh


@pytest.mark.parametrize("published", [None, 2, 63])
def test_a_state_a_publication_set_since_stays(site, tmp_path, capsys, published):
    folder = planned(tmp_path, LIST)
    pieces.main(["apply", str(folder)])
    site.execute("INSERT INTO events(crop,revision,cut,gen,actor,submission,at,kind,published) VALUES(?,2,0,1,1,1,9,8,?)", (STAIN, published))
    site.execute("UPDATE crops SET revision=2 WHERE id=?", (STAIN,))
    pieces.main(["undo", str(folder)])
    assert f"{pieces.public_id(STAIN)}: changed since" in capsys.readouterr().out
    assert tuple(site.execute("SELECT state,revision FROM crops WHERE id=?", (STAIN,)).fetchone()) == (pieces.FLAGGED, 2)


def test_a_long_list_keeps_every_statement_short():
    rows = {PAGE + n: {"revision": 0, "cut": 0, "state": 0} for n in range(5000)}
    out = pieces.apply_sql("publish:pieces:t", [(crop, None) for crop in rows], rows, {}, ["id"], ["crop"])
    assert max(len(s.encode()) for s in out) < pieces.publish.STATEMENT_BYTES
    assert sum(s.startswith("INSERT INTO submissions") for s in out) == 53


def restored(site, crop, revision, x):
    """The piece as somebody else put it back: its row, the event of that, and a review with a box of its own."""
    submission = site.execute("SELECT submission FROM events WHERE crop=? AND kind=10", (crop,)).fetchone()[0]
    site.execute("INSERT INTO crops(id,kind,book,char,style,state,quiz,shuffle,cut,revision,year) VALUES(?,0,1,2,0,1,1,3,1,?,1700)", (crop, revision))
    site.execute("INSERT INTO events(crop,revision,cut,gen,actor,submission,at,kind) VALUES(?,?,1,1,1,?,5,5)", (crop, revision, submission))
    site.execute("INSERT INTO reviews(crop,gen,at,char,state,style,quiz,x,y,w,h) VALUES(?,1,5,2,1,0,1,?,2,20,4)", (crop, x))
    site.execute(f"INSERT INTO tally(gen,kind,char,family,book,production,style,state,quiz,decade,n) SELECT 1,{pieces.TALLY_CELL},1 FROM crops c "
                 "WHERE c.id=? ON CONFLICT DO UPDATE SET n=n+1", (crop,))


def test_a_piece_put_back_by_somebody_keeps_its_review_and_count(site, tmp_path):
    folder = planned(tmp_path, LIST)
    pieces.main(["apply", str(folder)])
    restored(site, RIGHT, 3, 10)
    pieces.main(["undo", str(folder)])
    assert tuple(site.execute("SELECT x,w,state FROM reviews WHERE crop=?", (RIGHT,)).fetchone()) == (10, 20, 1)
    assert site.execute("SELECT count(*) FROM crops").fetchone()[0] == 6
    kept, fresh = counts(site)
    assert kept == fresh


def test_a_removal_reversed_by_somebody_is_not_counted_twice(site, tmp_path):
    folder = planned(tmp_path, LIST)
    pieces.main(["apply", str(folder)])
    flag = site.execute("SELECT id,submission FROM events WHERE crop=? AND kind=6", (STAIN,)).fetchone()
    cell = f"INSERT INTO tally(gen,kind,char,family,book,production,style,state,quiz,decade,n) SELECT 1,{pieces.TALLY_CELL},%d FROM crops c WHERE c.id={STAIN} ON CONFLICT DO UPDATE SET n=n+excluded.n"
    site.execute(cell % -1)
    site.execute("INSERT INTO events(crop,revision,cut,gen,actor,submission,at,kind,state,reverses) VALUES(?,2,0,1,1,?,5,5,0,?)", (STAIN, flag["submission"], flag["id"]))
    site.execute("UPDATE crops SET state=0,revision=2 WHERE id=?", (STAIN,))
    site.execute(cell % 1)
    pieces.main(["undo", str(folder)])
    kept, fresh = counts(site)
    assert kept == fresh


def test_nothing_is_undone_once_a_publication_retired_a_piece(site, tmp_path):
    folder = planned(tmp_path, LIST)
    pieces.main(["apply", str(folder)])
    before = "\n".join(site.iterdump())
    path = pieces.publish.OUT / "pages" / "7-1.json.gz"
    page = json.loads(gzip.decompress(path.read_bytes()))
    next(e for e in page["crops"] if e["id"] == "ex:left")["retired"] = True
    path.write_bytes(gzip.compress(json.dumps(page).encode()))
    with pytest.raises(SystemExit, match="retired by a publication since"):
        pieces.main(["undo", str(folder)])
    assert "\n".join(site.iterdump()) == before


def test_corpus_pieces_go_by_the_page_their_record_names(site, tmp_path, monkeypatch):
    site.execute("UPDATE crops SET kind=1 WHERE id IN (?,?,?)", (WHOLE, LEFT, RIGHT))
    site.execute("DELETE FROM tally")
    site.execute(f"INSERT INTO tally(gen,kind,char,family,book,production,style,state,quiz,decade,n) SELECT 1,{pieces.TALLY_CELL},count(*) "
                 f"FROM crops c GROUP BY {pieces.TALLY_CELL}")
    pages = {"ex:whole": "b:p1", "ex:left": "b:p1", "ex:right": "b:p2"}
    path = pieces.publish.OUT / "pages" / "7-1.json.gz"
    page = json.loads(gzip.decompress(path.read_bytes()))
    for e in page["crops"]:
        e["record_place"] = [e["id"], 0, 1]
    path.write_bytes(gzip.compress(json.dumps(page).encode()))
    monkeypatch.setattr(pieces, "fetch_record", lambda place: {"source": {"page_id": pages[place[0]]}})
    with pytest.raises(SystemExit, match="ex:whole is not another crop of its page"):
        planned(tmp_path, [{"id": "ex:right", "into": "ex:whole"}])
    before = table(site, "crops", ["revision"])
    folder = planned(tmp_path, [{"id": "ex:left", "into": "ex:whole"}, {"id": "ex:right"}])
    pieces.main(["apply", str(folder)])
    assert LEFT not in [r["id"] for r in table(site, "crops")]
    kept, fresh = counts(site)
    assert kept == fresh
    pieces.main(["undo", str(folder)])
    assert table(site, "crops", ["revision"]) == before
    kept, fresh = counts(site)
    assert kept == fresh


def test_a_publication_between_the_look_and_the_write_stops_the_undo(site, tmp_path, monkeypatch):
    folder = planned(tmp_path, LIST)
    pieces.main(["apply", str(folder)])
    looked = pieces.retired

    def then_published(prefix):
        found = looked(prefix)
        site.execute("UPDATE pages SET rev=2 WHERE id=7")
        return found

    monkeypatch.setattr(pieces, "retired", then_published)
    with pytest.raises(SystemExit, match="did not apply"):
        pieces.main(["undo", str(folder)])
    assert LEFT not in [r["id"] for r in table(site, "crops")]


def test_an_earlier_merge_returns_to_a_piece_somebody_put_back(site, tmp_path):
    site.execute("INSERT INTO crop_merges(absorbed,target,submission,actor,at,snapshot) VALUES(?,?,99,1,1,'{}')", (FAR + 1, RIGHT))
    folder = planned(tmp_path, LIST)
    pieces.main(["apply", str(folder)])
    where = "SELECT target FROM crop_merges WHERE absorbed=?"
    assert site.execute(where, (FAR + 1,)).fetchone()[0] == WHOLE
    restored(site, RIGHT, 3, 10)
    pieces.main(["undo", str(folder)])
    assert site.execute(where, (FAR + 1,)).fetchone()[0] == RIGHT
