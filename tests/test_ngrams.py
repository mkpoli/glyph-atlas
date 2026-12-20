import sqlite3
from pathlib import Path

from glyph_atlas import ngrams, tables
from glyph_atlas.ngrams import Glyph, Run, adjacent_ngrams, ngram_statements
from glyph_atlas.review.store import Store
from glyph_atlas.schema import Box, Line, Unit, UnitKind

MIGRATIONS = sorted((Path(__file__).resolve().parents[1] / "apps/cloudflare/migrations").glob("*.sql"))


def unit(seq, y=None, line="L1", **fields):
    y = seq * 40 if y is None else y
    return Unit(id=f"{line}:{seq}{fields.pop('suffix', '')}", line_id=line, seq=seq,
                box=Box(x=0, y=y, w=36, h=36), **fields)


def catalogue():
    """`units`, `corpus_units` and `characters` with the columns the ngram migrations' triggers read."""
    db = sqlite3.connect(":memory:")
    columns = ("character TEXT, document TEXT, production TEXT NOT NULL DEFAULT 'unknown', style TEXT NOT NULL DEFAULT 'unassessed', "
               "style_order INTEGER NOT NULL DEFAULT 1, shuffle INTEGER NOT NULL DEFAULT 0")
    db.execute(f"CREATE TABLE units (id TEXT PRIMARY KEY, origin TEXT, {columns})")
    db.execute(f"CREATE TABLE corpus_units (id TEXT PRIMARY KEY, {columns})")
    db.execute("CREATE TABLE characters (code_point TEXT PRIMARY KEY, character TEXT UNIQUE, data TEXT)")
    return db


def site(units):
    """A D1 catalogue with `units` as (id, origin, character, document) rows and the ngram migrations applied."""
    db = catalogue()
    db.execute("CREATE TABLE unit_pairs (first TEXT PRIMARY KEY, second TEXT NOT NULL, text TEXT, document TEXT)")
    for migration in MIGRATIONS:
        if "ngram" in migration.name:
            db.executescript(migration.read_text())
    db.executemany("INSERT INTO units(id,origin,character,document) VALUES(?,?,?,?)", units)
    return db


def ids(runs):
    return sorted(run.units for run in runs)


def test_runs_follow_positions_on_a_line():
    units = [unit(0), unit(1), unit(2), unit(0, line="L2"), unit(1, line="L2")]
    assert ids(adjacent_ngrams(units)) == [
        ("L1:0", "L1:1"), ("L1:0", "L1:1", "L1:2"), ("L1:1", "L1:2"), ("L2:0", "L2:1")]


def test_a_position_without_one_unit_breaks_the_run():
    # Position 2 has no crop, and position 5 has two.
    units = [unit(0), unit(1), unit(3), unit(4), unit(5), unit(5, suffix="b"), unit(6), unit(7)]
    assert ids(adjacent_ngrams(units)) == [("L1:0", "L1:1"), ("L1:3", "L1:4"), ("L1:6", "L1:7")]


def test_marks_gaps_runs_and_retired_units_are_never_part_of_one():
    units = [unit(0), unit(1, kind=UnitKind.GAP), unit(2), unit(3, granularity="sequence"),
             unit(4), unit(5, active=False), unit(6), unit(7).model_copy(update={"box": None}),
             unit(8), unit(9, kind=UnitKind.PUNCTUATION), unit(10), unit(11, kind=UnitKind.VOICING_MARK)]
    assert adjacent_ngrams(units) == []


def test_iteration_marks_join_adjacent_runs():
    units = [unit(0), unit(1, kind=UnitKind.ITERATION_MARK), unit(2)]
    assert ids(adjacent_ngrams(units)) == [
        ("L1:0", "L1:1"), ("L1:0", "L1:1", "L1:2"), ("L1:1", "L1:2")]


def test_a_trigram_needs_both_neighbours_near():
    # 36-pixel boxes: centres 57 pixels apart are neighbours, 58 are not (1.6 × 36 = 57.6).
    assert ids(adjacent_ngrams([unit(0, y=0), unit(1, y=57)])) == [("L1:0", "L1:1")]
    assert adjacent_ngrams([unit(0, y=0), unit(1, y=58)]) == []
    # The third crop is too far from the second: the first two still pair, the last two do not.
    assert ids(adjacent_ngrams([unit(0, y=0), unit(1, y=40), unit(2, y=100)])) == [("L1:0", "L1:1")]
    # Near the second, though far from the first: a trigram.
    assert ("L1:0", "L1:1", "L1:2") in ids(adjacent_ngrams([unit(0, y=0), unit(1, y=57), unit(2, y=114)]))


def test_a_line_spaced_wider_than_its_boxes_reaches_by_its_usual_step():
    # 諺解 text: each 36-pixel character has its reading under it, so neighbours stand 100 pixels apart.
    spaced = [unit(seq, y=seq * 100) for seq in range(4)]
    assert ("L1:0", "L1:1", "L1:2") in ids(adjacent_ngrams(spaced))
    # Twice the usual step is a character no unit covers.
    gap = [*spaced, unit(4, y=500)]
    assert ("L1:3", "L1:4") not in ids(adjacent_ngrams(gap))
    # Under three steps, a line has no usual step to go by.
    assert adjacent_ngrams([unit(0, y=0), unit(1, y=100), unit(2, y=200)]) == []


def test_long_steps_do_not_set_a_line_usual_step():
    # Packed at 40 pixels, with a character missed after 1 and after 2: those two steps are 80 long.
    missed = [unit(0, y=0), unit(1, y=40), unit(2, y=120), unit(3, y=200)]
    assert ids(adjacent_ngrams(missed)) == [("L1:0", "L1:1")]
    # A CODH block wraps to the next column's head after every two characters; its short steps keep
    # the reach, and a character missed inside a column still breaks the run.
    block = [Unit(id=f"B:{seq}", line_id="B", seq=seq, box=Box(x=x, y=y, w=36, h=36))
             for seq, (x, y) in enumerate([(400, 0), (400, 40), (300, 0), (300, 40), (200, 0), (200, 120)])]
    assert ids(adjacent_ngrams(block, blocks={"B"})) == [("B:0", "B:1"), ("B:2", "B:3")]


def test_a_line_spacing_is_its_own_and_counts_in_box_sizes():
    # Five steps, one of them across a missed character: the short ones still set the spacing.
    missed = [unit(0, y=0), unit(1, y=40), unit(2, y=120), unit(3, y=160), unit(4, y=200), unit(5, y=240)]
    assert ("L1:1", "L1:2") not in ids(adjacent_ngrams(missed))
    # Small glyphs after large ones: a gap of two small glyphs breaks, whatever the large ones step.
    sized = [Unit(id=f"M:{seq}", line_id="M", seq=seq, box=Box(x=x, y=y, w=w, h=w)) for seq, (x, y, w) in
             enumerate([(0, 0, 100), (0, 100, 100), (0, 200, 100), (0, 300, 100), (0, 400, 100), (40, 540, 20),
                        (40, 580, 20)])]
    assert ("M:5", "M:6") not in ids(adjacent_ngrams(sized))
    # Large glyphs after small ones set apart: a gap the small ones' pitch calls a missed glyph breaks.
    pitched = [Unit(id=f"P:{seq}", line_id="P", seq=seq, box=Box(x=40 - w // 2, y=y - w // 2, w=w, h=w))
               for seq, (y, w) in enumerate([(20, 20), (60, 20), (100, 20), (140, 20), (180, 20), (220, 36), (300, 36)])]
    assert ("P:5", "P:6") not in ids(adjacent_ngrams(pitched))
    # A block reaches by its boxes alone: neither its wraps nor a widely spaced column lend reach.
    block = [Unit(id=f"W:{seq}", line_id="W", seq=seq, box=Box(x=x, y=y, w=36, h=36)) for seq, (x, y) in
             enumerate([(500, 0), (500, 40), (400, 0), (300, 0), (200, 0), (100, 0), (100, 80)])]
    assert ids(adjacent_ngrams(block, blocks={"W"})) == [("W:0", "W:1")]
    columns = [Unit(id=f"C:{seq}", line_id="C", seq=seq, box=Box(x=x, y=y, w=36, h=36)) for seq, (x, y) in
               enumerate([(100, 0), (100, 100), (100, 200), (100, 300), (0, 0), (0, 40), (0, 120)])]
    assert ids(adjacent_ngrams(columns, blocks={"C"})) == [("C:4", "C:5")]


def test_a_run_is_written_the_way_its_line_is():
    across = [Unit(id=f"H:{i}", line_id="H", seq=i, box=Box(x=i * 40, y=0, w=36, h=36)) for i in range(3)]
    runs = adjacent_ngrams([*across, unit(0), unit(1)], horizontal={"H"})
    assert sorted(runs) == [Run(("H:0", "H:1"), False), Run(("H:0", "H:1", "H:2"), False), Run(("H:1", "H:2"), False),
                            Run(("L1:0", "L1:1"), True)]
    # A line no one recorded as written across is read down the page, as `Line.vertical` defaults.
    assert {run.vertical for run in adjacent_ngrams(across)} == {True}


def test_d1_runs_take_the_site_labels_and_follow_them():
    db = site([("a", "local", "申", "book"), ("b", "local", "候", "book"), ("c", "local", "也", "book"),
               ("d", "corpus", "之", None)])
    # A run whose crop the site does not hold as its own is left out; one already recorded is kept.
    runs = [Run(("a", "b"), True), Run(("a", "b", "c"), False), Run(("b", "c"), True), Run(("b", "c", "d"), True),
            Run(("x", "a"), True)]
    for statement in ngram_statements(["a", "b", "x"], runs) * 2:
        db.execute(statement)
    assert db.execute("SELECT first,size,second,third,text,document,vertical FROM unit_ngrams ORDER BY first,size").fetchall() == [
        ("a", 2, "b", None, "申候", "book", 1), ("a", 3, "b", "c", "申候也", "book", 0), ("b", 2, "c", None, "候也", "book", 1)]
    db.execute("UPDATE units SET character='中' WHERE id='a'")
    db.execute("UPDATE units SET character='條', document='other' WHERE id='b'")
    db.execute("UPDATE units SET character='乎' WHERE id='c'")
    assert db.execute("SELECT text,document FROM unit_ngrams ORDER BY first,size").fetchall() == [
        ("中條", "book"), ("中條乎", "book"), ("條乎", "other")]
    db.execute("DELETE FROM units WHERE id='c'")
    assert db.execute("SELECT first,size FROM unit_ngrams").fetchall() == [("a", 2)]
    db.execute("DELETE FROM units WHERE id='b'")
    assert db.execute("SELECT count(*) FROM unit_ngrams").fetchone() == (0,)


def test_a_later_publication_replaces_a_units_runs():
    db = site([(i, "local", c, "book") for i, c in zip("abcd", "申候也之")])
    for statement in ngram_statements("abc", [Run(("a", "b"), True), Run(("a", "b", "c"), True), Run(("b", "c"), True)]):
        db.execute(statement)
    # Resegmented: a is now followed by c, and b has no successor.
    for statement in ngram_statements("abc", [Run(("a", "c"), True), Run(("a", "c", "d"), True)]):
        db.execute(statement)
    assert db.execute("SELECT first,second,third,text FROM unit_ngrams ORDER BY first,size").fetchall() == [
        ("a", "c", None, "申也"), ("a", "c", "d", "申也之")]


def test_the_pairs_recorded_before_carry_over():
    db = catalogue()
    for migration in MIGRATIONS:
        if migration.name.startswith("0028"):
            db.executescript(migration.read_text())
    db.execute("INSERT INTO unit_pairs VALUES('a','b','申候','book')")
    for migration in MIGRATIONS:
        if "ngram" in migration.name:
            db.executescript(migration.read_text())
    assert db.execute("SELECT first,size,second,third,text,document,vertical FROM unit_ngrams").fetchall() == [
        ("a", 2, "b", None, "申候", "book", 1)]
    assert not db.execute("SELECT 1 FROM sqlite_master WHERE name LIKE 'unit_pair%'").fetchall()


def test_the_review_store_names_the_lines_written_across(tmp_path):
    tables.write(tmp_path / "lines.parquet", [Line(id="H", page_id="P", seq=0, text_raw="ab", text="ab", vertical=False),
                                              Line(id="V", page_id="P", seq=1, text_raw="cd", text="cd")], Line)
    assert Store(tmp_path).horizontal_lines() == {"H"}


def test_a_run_is_placed_by_how_its_first_letterforms_were_made():
    db = site([])
    rows = [("w", "printed/woodblock", "unassessed"), ("c", "unknown", "cursive"), ("u", "unknown", "unassessed"),
            ("m", "mixed", "regular"), ("t", "printed/type/wood", "running"), ("s", "inscribed/stone", "unassessed"),
            ("p", "printed", "unassessed"), ("d", "printed/digital", "unassessed")]
    db.executemany("INSERT INTO units(id,origin,character,production,style) VALUES(?,'local','字',?,?)", rows)
    db.executemany("INSERT INTO unit_ngrams(first,size,second,text) VALUES(?,2,'x','字字')", [(i,) for i, *_ in rows])
    placed = lambda: dict(db.execute("SELECT first,hand_order FROM unit_ngrams"))
    assert placed() == {"w": 0, "c": 0, "u": 1, "m": 1, "t": 2, "s": 0, "p": 0, "d": 2}
    # A publication rewrites a crop's production in place; a corpus glyph without a row follows its published one.
    db.execute("UPDATE units SET production='printed/type' WHERE id='w'")
    db.execute("INSERT INTO corpus_units(id,character,production) VALUES('k','字','handwritten')")
    db.execute("INSERT INTO unit_ngrams(first,size,second,text) VALUES('k',2,'x','字字')")
    db.execute("UPDATE corpus_units SET production='printed/type' WHERE id='k'")
    assert (placed()["w"], placed()["k"]) == (2, 2)


def test_a_block_of_columns_runs_only_down_one_column():
    # CODH 100241706_00020_2, block B0001: C0018 heads the next column, up and to the left of C0017.
    glyph = lambda seq, x, y: Glyph.of({"id": f"B1:C{seq}", "line_id": "B1", "seq": seq, "box": {"x": x, "y": y, "w": 230, "h": 230}})
    column = [glyph(16, 400, 370), glyph(17, 400, 600), glyph(18, 183, 317), glyph(19, 183, 560)]
    assert ids(adjacent_ngrams(column, blocks={"B1"})) == [("B1:C16", "B1:C17"), ("B1:C18", "B1:C19")]
    # A short column whose neighbour's head stands lower than its foot: down, but a column aside.
    assert ids(adjacent_ngrams([glyph(1, 400, 100), glyph(2, 140, 160)], blocks={"B1"})) == []
    # A tall box, two characters merged, above a short one: the centre is above, the top is not.
    tall = Glyph.of({"id": "B1:C1", "line_id": "B1", "seq": 1, "box": {"x": 400, "y": 0, "w": 230, "h": 600}})
    assert ids(adjacent_ngrams([tall, glyph(2, 400, 250)], blocks={"B1"})) == [("B1:C1", "B1:C2")]
    # A line of one column is left to the distance test, which these boxes pass.
    assert ("B1:C17", "B1:C18") in ids(adjacent_ngrams(column))


def test_a_run_is_folded_to_its_members_graphemes():
    db = site([("a", "local", "ん", "book"), ("b", "local", "𛁅", "book"), ("c", "local", "ネ", "book")])
    db.executemany("INSERT INTO characters VALUES(?,?,?)", [("U+3057", "し", '{"grapheme":{"code_point":"U+3057"}}'),
                                                           ("U+1B045", "𛁅", '{"grapheme":{"code_point":"U+3057"}}')])
    for statement in ngram_statements(["a", "b"], [Run(("a", "b"), True), Run(("b", "c"), True)]):
        db.execute(statement)
    # 𛁅 folds to し; ん and ネ, which the table does not hold, stand for themselves.
    assert db.execute("SELECT first,text,graphemes FROM unit_ngrams ORDER BY first").fetchall() == [("a", "ん𛁅", "んし"), ("b", "𛁅ネ", "しネ")]
    db.execute("UPDATE units SET character='し' WHERE id='b'")
    assert db.execute("SELECT text,graphemes FROM unit_ngrams WHERE first='a'").fetchone() == ("んし", "んし")


def test_a_half_of_a_kunojiten_is_spelt_as_the_whole_mark():
    # A glyph with no character keys its runs by its label: the halves fold as the characters they stand for.
    assert [ngrams.fold(c) for c in "〳〴〵"] == ["〱", "〲", "〱"]


def test_a_republication_leaves_the_runs_it_already_holds_unwritten():
    db = site([(i, "local", c, "book") for i, c in zip("abcd", "申候也之")])
    runs = [Run(("a", "b"), True), Run(("a", "b", "c"), True), Run(("b", "c"), True), Run(("c", "d"), False)]
    for statement in ngram_statements("abcd", runs):
        db.execute(statement)
    held = db.execute("SELECT * FROM unit_ngrams ORDER BY first,size").fetchall()
    before = db.total_changes
    for statement in ngram_statements("abcd", runs):
        db.execute(statement)
    assert db.total_changes == before, "D1 bills every row, index entry and trigger write"
    # c's run turns across the page: that run alone is written again.
    for statement in ngram_statements("abcd", [*runs[:3], Run(("c", "d"), True)]):
        db.execute(statement)
    assert db.execute("SELECT * FROM unit_ngrams ORDER BY first,size").fetchall()[:3] == held[:3]
    assert db.execute("SELECT first,vertical FROM unit_ngrams ORDER BY first,size").fetchall() == [
        ("a", 1), ("a", 1), ("b", 1), ("c", 1)]


def test_a_kunojiten_cut_as_its_two_halves_runs_as_one_mark():
    halves = {2: "〴", 3: "〵"}
    units = [unit(seq, text_source=halves.get(seq, "x"), kind=UnitKind.ITERATION_MARK if seq in halves else UnitKind.CHAR)
             for seq in range(5)]
    assert ids(adjacent_ngrams(units)) == [
        ("L1:0", "L1:1"), ("L1:0", "L1:1", "L1:2"), ("L1:1", "L1:2"), ("L1:1", "L1:2", "L1:4"), ("L1:2", "L1:4")]


def test_a_lower_half_on_its_own_is_a_mark_of_its_run():
    units = [unit(0, text_source="か"), unit(1, text_source="〵", kind=UnitKind.ITERATION_MARK), unit(2, text_source="く")]
    assert ids(adjacent_ngrams(units)) == [("L1:0", "L1:1"), ("L1:0", "L1:1", "L1:2"), ("L1:1", "L1:2")]


def test_a_transcribed_voiced_kunojiten_cut_as_two_crops_runs_as_tsure_and_the_mark():
    from glyph_atlas import align, refs

    line = Line(id="hl:l", page_id="hl:p", seq=0, box=Box(x=0, y=0, w=40, h=200), text_raw="つれ〴〵", text="つれ〴〵")
    tokens = align.tokens_of(line)
    units = [unit(seq, line="hl:l", text_source=t.text, unicode=t.unicode, kind=t.kind) for seq, t in enumerate(tokens)]
    by_id = {u.id: refs.to_char(u.unicode) for u in units}
    runs = {"".join(by_id[i] for i in run.units) for run in adjacent_ngrams(units)}
    assert "つれ〲" in runs and "れ〲" in runs
    assert not any("〱" in text for text in runs)
    assert [u.text_source for u in units] == ["つ", "れ", "〴", "〵"]
