"""The assertion ledger: competing claims, retraction, adjudication, alternatives, evidence versions, replay."""
import sqlite3
import uuid

import pytest

from glyph_atlas.review import ledger
from glyph_atlas.review.ledger import Claim, LedgerError

CROP, V1, V2 = "hk:1", "hk:1@" + "a" * 64 + "@1,2,3,4", "hk:1@" + "a" * 64 + "@1,2,3,5"


@pytest.fixture
def conn():
    db = sqlite3.connect(":memory:", isolation_level=None)
    # The crops the ledger's rows are about; a claim about a crop may go only once the crop has.
    db.execute("CREATE TABLE units (id TEXT PRIMARY KEY)")
    db.execute("INSERT INTO units VALUES(?)", (CROP,))
    ledger.schema(db)
    return db


class Crop:
    """A crop whose current version a test can recut."""

    def __init__(self):
        self.version = V1

    def __call__(self, unit):
        return self.version if unit == CROP else None


def claim(conn, actor, *values, version=V1, key=None, request=None, at=None, **extra):
    members = [v if isinstance(v, Claim) else Claim(value=v) for v in values]
    key = key or f"{actor}:{uuid.uuid4()}"
    return ledger.write_claims(conn, key=key, actor=actor, request=request or {"values": [repr(m) for m in members], **extra},
                               subject=CROP, predicate="has_form", claims=members, crop_version=version, at=at)


def act(conn, actor, target, action, crop=None, **extra):
    return ledger.act(conn, key=f"{actor}:{uuid.uuid4()}", actor=actor, request={"target": target, "action": action},
                      target=target, action=action, version_of=crop or (lambda unit: V1 if unit == CROP else None), **extra)


def now(conn, version=V1):
    rows = ledger.current(conn, CROP, version)
    return rows[0] if rows else None


def test_a_claim_stands_on_its_own_and_an_acceptance_marks_it_accepted(conn):
    made = claim(conn, "ann", "unresolved")
    row = now(conn)
    assert (row["status"], row["value"], row["object"], row["supporting"]) == ("asserted", "unresolved", None, made["assertions"])
    assert row["members"] == [{"assertion": made["assertions"][0], "object": None, "value": "unresolved",
                               "confidence": None, "scheme": None}]
    assert row["resolver"] == ledger.RESOLVER and row["crop_version"] == V1
    act(conn, "bob", made["assertions"][0], "accept")
    assert now(conn)["status"] == "accepted"


def test_two_people_who_disagree_both_stay_and_the_slot_is_disputed(conn):
    first = claim(conn, "ann", "unresolved")["assertions"][0]
    second = claim(conn, "bob", "unreadable")["assertions"][0]
    row = now(conn)
    assert (row["status"], row["value"], row["members"], row["supporting"]) == ("disputed", None, [], [])
    assert [c["claim"] for c in row["claims"]] == [first, second]
    # A third person agreeing with one does not settle it: only an adjudication does.
    act(conn, "cat", first, "accept")
    assert now(conn)["status"] == "disputed"
    with pytest.raises(LedgerError) as refused:
        act(conn, "cat", second, "adjudicate")
    assert refused.value.status == 403
    act(conn, "dan", second, "adjudicate", adjudicator=True)
    row = now(conn)
    assert (row["status"], row["value"], row["supporting"]) == ("adjudicated", "unreadable", [second])
    assert len(row["claims"]) == 2, "the losing claim stays in the slot's record"
    # A later adjudication decides again; the latest one counts.
    act(conn, "dan", first, "adjudicate", adjudicator=True)
    assert now(conn)["value"] == "unresolved"
    # An adjudicated claim its asserter retracts decides nothing; the latest adjudication of a live
    # claim is the earlier one again.
    act(conn, "ann", first, "retract")
    assert (now(conn)["status"], now(conn)["value"], now(conn)["supporting"]) == ("adjudicated", "unreadable", [second])


def test_agreeing_people_support_one_value(conn):
    a = claim(conn, "ann", "unreadable")["assertions"][0]
    b = claim(conn, "bob", "unreadable")["assertions"][0]
    row = now(conn)
    assert (row["status"], row["value"], row["supporting"]) == ("asserted", "unreadable", [a, b])


def test_a_new_claim_retracts_the_asserters_own_earlier_one(conn):
    first = claim(conn, "ann", "unresolved")["assertions"][0]
    second = claim(conn, "ann", "unreadable")
    assert second["retracted"] == [first]
    row = now(conn)
    assert (row["status"], row["value"], row["supporting"]) == ("asserted", "unreadable", second["assertions"])
    retraction = ledger.history(conn, CROP)[0]["actions"]
    assert [(a["action"], a["actor"], a["reason"]) for a in retraction] == [("retract", "ann", "superseded by " + second["assertions"][0])]
    # Someone else's claim is theirs: ann's new claim does not touch it.
    other = claim(conn, "bob", "unreadable")["assertions"][0]
    claim(conn, "ann", "unreadable")
    assert other in now(conn)["supporting"]


def test_a_retraction_is_the_asserters_and_leaves_the_crop_unsorted(conn):
    made = claim(conn, "ann", "unresolved")["assertions"][0]
    with pytest.raises(LedgerError) as refused:
        act(conn, "bob", made, "retract")
    assert refused.value.status == 403
    with pytest.raises(LedgerError):
        act(conn, "ann", made, "accept")
    act(conn, "ann", made, "retract")
    assert now(conn) is None, "no live claim: the slot has no row"
    with pytest.raises(LedgerError) as again:
        act(conn, "ann", made, "retract")
    assert again.value.status == 409
    assert len(ledger.history(conn, CROP)) == 1, "the claim itself stays in the ledger"


def test_a_verdict_on_a_claim_taken_back_is_refused(conn):
    first = claim(conn, "ann", "unresolved")["assertions"][0]
    second = claim(conn, "ann", "unreadable")["assertions"][0]
    for action in ("accept", "reject", "adjudicate"):
        with pytest.raises(LedgerError, match="This claim was taken back.") as refused:
            act(conn, "bob", first, action, adjudicator=True)
        assert refused.value.status == 409
    assert conn.execute("SELECT count(*) FROM assertion_actions WHERE action<>'retract'").fetchone() == (0,)
    act(conn, "bob", second, "accept")
    assert now(conn)["status"] == "accepted"


def test_rejections_outnumbering_support_leave_the_candidate_rejected(conn):
    made = claim(conn, "ann", "unresolved")["assertions"][0]
    act(conn, "bob", made, "reject")
    assert now(conn)["status"] == "rejected", "one rejection against the asserter's own word"
    act(conn, "cat", made, "accept")
    assert now(conn)["status"] == "accepted"
    # A person's latest word counts once: bob accepting after rejecting is one acceptance.
    act(conn, "dan", made, "reject")
    act(conn, "eve", made, "reject")
    assert now(conn)["status"] == "rejected"
    act(conn, "eve", made, "accept")
    assert now(conn)["status"] == "accepted"
    row = now(conn)
    assert (row["claims"][0]["accepts"], row["claims"][0]["rejects"]) == (2, 2)


def test_an_alternative_set_is_one_claim_with_each_alternative_and_its_confidence(conn):
    made = claim(conn, "ann", Claim(value="unresolved", confidence=0.7, confidence_scheme="reviewer-weight"),
                 Claim(value="unreadable", confidence=0.3, confidence_scheme="reviewer-weight"))
    row = now(conn)
    assert (row["status"], row["object"], row["value"]) == ("asserted", None, None)
    assert [(m["value"], m["confidence"], m["scheme"]) for m in row["members"]] == [
        ("unreadable", 0.3, "reviewer-weight"), ("unresolved", 0.7, "reviewer-weight")]
    assert sorted(row["supporting"]) == sorted(made["assertions"])
    # Someone accepting one alternative accepts the set; retracting one member retracts the set.
    act(conn, "bob", made["assertions"][1], "accept")
    assert now(conn)["status"] == "accepted"
    retracted = act(conn, "ann", made["assertions"][0], "retract")
    assert len(retracted["actions"]) == 2 and now(conn) is None


def test_a_claim_on_an_earlier_evidence_version_no_longer_stands(conn):
    crop = Crop()
    old = claim(conn, "ann", "unreadable")["assertions"][0]
    crop.version = V2
    ledger.resolve(conn, ledger.slots(conn, [CROP]), crop)
    assert now(conn, V2) is None, "the recut crop is unsorted until someone looks at it again"
    assert ledger.history(conn, CROP)[0]["evidence"] == [{"kind": "crop", "ref": V1, "locator": None}]
    renewed = claim(conn, "bob", "unreadable", version=V2)["assertions"][0]
    row = now(conn, V2)
    assert (row["value"], row["supporting"], row["crop_version"]) == ("unreadable", [renewed], V2)
    # Back on the first cut, the first claim would stand again and the second would not.
    crop.version = V1
    ledger.resolve(conn, ledger.slots(conn, [CROP]), crop)
    assert now(conn, V1)["supporting"] == [old]


def test_a_retry_answers_with_the_first_response_and_a_reused_id_is_refused(conn):
    first = claim(conn, "ann", "unresolved", key="ann:1", request={"value": "unresolved"})
    again = claim(conn, "ann", "unresolved", key="ann:1", request={"value": "unresolved"})
    assert again == first
    assert conn.execute("SELECT count(*) FROM assertions").fetchone()[0] == 1
    with pytest.raises(LedgerError) as refused:
        claim(conn, "ann", "unreadable", key="ann:1", request={"value": "unreadable"})
    assert refused.value.status == 409


def test_a_rebuild_replays_the_ledger_to_the_same_rows(conn):
    crop = Crop()
    a = claim(conn, "ann", "unresolved", at="2026-10-01T00:00:00.000Z")["assertions"][0]
    b = claim(conn, "bob", "unreadable", at="2026-10-01T00:01:00.000Z")["assertions"][0]
    act(conn, "cat", a, "reject", at="2026-10-01T00:02:00.000Z")
    act(conn, "dan", b, "adjudicate", adjudicator=True, at="2026-10-01T00:03:00.000Z")
    before = conn.execute("SELECT * FROM current_claims").fetchall()
    assert before[0][-1] == "2026-10-01T00:03:00.000Z", "a row is dated by the latest row it was resolved from"
    assert ledger.rebuild(conn, crop) == 1
    assert conn.execute("SELECT * FROM current_claims").fetchall() == before


def test_the_catalogue_refuses_what_a_predicate_does_not_take(conn):
    for members, status in [([Claim(value="legible")], 422), ([Claim(object="fm:x")], 422),
                            ([Claim(value="unresolved", confidence=0.5)], 422),
                            ([Claim(value="unresolved"), Claim(value="unresolved")], 422)]:
        with pytest.raises(LedgerError) as refused:
            ledger.write_claims(conn, key=f"ann:{uuid.uuid4()}", actor="ann", request={}, subject=CROP,
                                predicate="has_form", claims=members, crop_version=V1)
        assert refused.value.status == status
    with pytest.raises(LedgerError):
        ledger.write_claims(conn, key="ann:x", actor="ann", request={}, subject=CROP, predicate="reads_as",
                            claims=[Claim(value="x")], crop_version=V1)
    with pytest.raises(LedgerError) as no_image:
        ledger.write_claims(conn, key="ann:y", actor="ann", request={}, subject=CROP, predicate="has_form",
                            claims=[Claim(value="unresolved")], crop_version=None)
    assert no_image.value.status == 409
    assert conn.execute("SELECT count(*) FROM assertions").fetchone()[0] == 0


def test_ledger_rows_are_never_changed_and_go_only_with_their_crop(conn):
    made = claim(conn, "ann", "unresolved")["assertions"][0]
    act(conn, "bob", made, "accept")
    for sql in ("UPDATE assertions SET value='\"unreadable\"'", "DELETE FROM assertions",
                "UPDATE assertion_actions SET action='reject'", "DELETE FROM assertion_actions",
                "UPDATE assertion_evidence SET ref='x'", "DELETE FROM assertion_evidence"):
        with pytest.raises(sqlite3.IntegrityError, match="ledger_immutable"):
            conn.execute(sql)
    # Once the crop has left (a withdrawn document), its claims may go, and then what rests on them.
    conn.execute("DELETE FROM units")
    for sql in ("DELETE FROM assertion_actions", "DELETE FROM assertion_evidence"):
        with pytest.raises(sqlite3.IntegrityError, match="ledger_immutable"):
            conn.execute(sql)
    for sql in ("DELETE FROM assertions", "DELETE FROM assertion_actions", "DELETE FROM assertion_evidence"):
        conn.execute(sql)
    assert conn.execute("SELECT count(*) FROM assertions").fetchone()[0] == 0


def test_the_resolver_names_its_version():
    assert f"'{ledger.RESOLVER}' AS resolver" in ledger.RESOLVE_BODY


def test_a_publication_carries_the_rows_made_here_and_resolves_their_slots_on_the_site(conn):
    import json
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).parents[1] / "scripts"))
    from cloudflare_schema import schema

    site = sqlite3.connect(":memory:", isolation_level=None)
    schema(site)
    site.execute("INSERT INTO units(id,origin,character,production,category,state,revision,quiz,priority,shuffle,data,snapshot,context,visual) "
                 "VALUES(?,'local','仮','unknown','kanji','pending',0,1,1,1,?,'{}','{}','{}')",
                 (CROP, json.dumps({"id": CROP, "image_sha256": "a" * 64, "box": {"x": 1, "y": 2, "w": 3, "h": 4}})))
    # bob's claim was made on the site, and the import brought it here.
    made = ledger.write_claims(site, key="bob:1", actor="bob", request={}, subject=CROP, predicate="has_form",
                               claims=[Claim(value="unreadable")], crop_version=V1, prefix="cf",
                               at="2026-10-01T00:00:00.000Z")["assertions"][0]
    for table, column in (("assertions", "id"), ("assertion_evidence", "assertion")):
        rows = site.execute(f"SELECT * FROM {table} WHERE {column}=?", (made,)).fetchall()
        conn.executemany(f"INSERT INTO {table} VALUES({','.join('?' * len(rows[0]))})", rows)
    # Here, ann agrees and cat accepts bob's claim.
    mine = claim(conn, "ann", "unreadable", at="2026-10-01T00:01:00.000Z")["assertions"][0]
    act(conn, "cat", made, "accept", at="2026-10-01T00:02:00.000Z")
    catalogue = sqlite3.connect(":memory:", isolation_level=None)
    schema(catalogue)
    slots = ledger.copy_published(conn, catalogue)
    assert slots == [(CROP, "has_form", "", "")]
    assert [r[0] for r in catalogue.execute("SELECT id FROM assertions ORDER BY asserted_at")] == [made, mine], \
        "the site's claim comes along with the action on it"
    for _ in range(2):
        for table in ledger.TABLES:
            for row in catalogue.execute(f"SELECT * FROM {table}"):
                site.execute(f"INSERT OR IGNORE INTO {table} VALUES({','.join('?' * len(row))})", row)
        site.executescript("".join(ledger.d1_resolve_statements(slots)))
        row = ledger.current_row(site.execute(f"SELECT {','.join(ledger.COLUMNS)} FROM current_claims").fetchone())
        assert (row["status"], row["value"], row["supporting"], row["crop_version"]) == ("accepted", "unreadable", [made, mine], V1)
    assert site.execute("SELECT count(*) FROM assertions").fetchone()[0] == 2, "publishing twice adds nothing"


def test_a_reason_over_several_lines_is_published_as_one_statement_a_line(conn):
    made = claim(conn, "ann", "unresolved")["assertions"][0]
    act(conn, "bob", made, "reject", reason="blurry\nsee page 2\r\n'twice'")
    statements = ledger.insert_statements(conn, "assertion_actions")
    assert all(statement.count("\n") == 1 and statement.endswith(";\n") for statement in statements)
    copy = sqlite3.connect(":memory:", isolation_level=None)
    copy.execute("CREATE TABLE units (id TEXT PRIMARY KEY)")
    ledger.schema(copy)
    copy.executescript("".join(statements))
    assert copy.execute("SELECT reason FROM assertion_actions").fetchone()[0] == "blurry\nsee page 2\r\n'twice'"


WORD = "ja/にしん/名詞"


def attest(conn, actor, *members, method="ruby", evidence=(), objects=None):
    return ledger.write_claims(conn, key=f"{actor}:{uuid.uuid4()}", actor=actor, request={"members": [repr(m) for m in members]},
                               subject=CROP, predicate="writes_word", claims=list(members), crop_version=V1, method=method,
                               evidence=evidence, objects=objects or {WORD: "word"})


def test_an_attestation_names_its_word_its_evidence_and_how_sure_the_form_is(conn):
    ruby = ledger.Evidence("source", "rubies:l1:ruby0:right")
    made = attest(conn, "ann", Claim(object=WORD, confidence=0.5, confidence_scheme="form"), evidence=[ruby])
    row = ledger.current(conn, CROP, V1)[0]
    assert (row["predicate"], row["object"], row["status"]) == ("writes_word", WORD, "asserted")
    assert conn.execute("SELECT method FROM assertions WHERE id=?", made["assertions"]).fetchone() == ("ruby",)
    assert set(conn.execute("SELECT kind,ref FROM assertion_evidence WHERE assertion=?", made["assertions"])) == {
        ("crop", V1), ("source", "rubies:l1:ruby0:right")}
    # Agreeing on the word while judging the form differently is agreement, not a dispute.
    attest(conn, "bob", Claim(object=WORD, confidence=1, confidence_scheme="form"), method="context")
    assert ledger.current(conn, CROP, V1)[0]["status"] == "asserted"


def test_an_attestation_without_a_word_row_names_a_gloss(conn):
    attest(conn, "ann", Claim(value={"gloss": "herring"}, confidence=1, confidence_scheme="form"), method="gloss")
    assert ledger.current(conn, CROP, V1)[0]["value"] == {"gloss": "herring"}
    # A gloss is counted in code points, as the Worker counts it.
    attest(conn, "ann", Claim(value={"gloss": "𠀀" * 200}, confidence=1, confidence_scheme="form"), method="gloss")


def test_a_reading_names_its_run_and_the_crops_place_in_it(conn):
    run = {"run": ["諸", "器"], "at": 1}

    def refused(predicate, value, method=None):
        with pytest.raises(LedgerError, match="is not a value"):
            ledger.check(predicate, [Claim(value=value)], method=method)

    ledger.check("read_as", [Claim(value={**run, "reading": ["しょ", "き"]})], method="ruby")
    ledger.check("read_as", [Claim(value={**run, "reading": ["しょき"]})], method="context")
    ledger.check("bears_ruby", [Claim(value={**run, "ruby": ["𛁈よ", "き"]})])
    ledger.check("bears_left_ruby", [Claim(value={**run, "ruby": ["もろもろのうつわ"]})])
    for reading in ([], ["", ""], ["し", "よ", "き"], ["し よ", "き"], ["𛁈よ", "き"]):
        refused("read_as", {**run, "reading": reading}, "ruby")
    refused("read_as", {"run": ["諸", "器"], "at": 2, "reading": ["き"]}, "ruby")
    refused("read_as", {"run": ["諸", "器 "], "at": 1, "reading": ["き"]}, "ruby")
    refused("bears_ruby", {**run, "reading": ["き"]})


@pytest.mark.parametrize("members, method, evidence, message", [
    ([Claim(object=WORD, confidence=1, confidence_scheme="form")], None, (), "names how it is known"),
    ([Claim(object=WORD, confidence=1, confidence_scheme="form")], "guess", (), "names how it is known"),
    ([Claim(object=WORD)], "ruby", (), "levels"),
    ([Claim(object=WORD, confidence=0.7, confidence_scheme="form")], "ruby", (), "levels"),
    ([Claim(value="disputed", confidence=1, confidence_scheme="form")], "ruby", (), "is not a value"),
    ([Claim(value={"gloss": ""}, confidence=1, confidence_scheme="form")], "ruby", (), "is not a value"),
    ([Claim(object=WORD, confidence=1, confidence_scheme="form")], "ruby", [ledger.Evidence("crop", "x")], "Evidence is"),
    ([Claim(object=WORD, confidence=1, confidence_scheme="form")], "ruby",
     [ledger.Evidence("page", "p1", "a"), ledger.Evidence("page", "p1", "b")], "named once"),
    ([Claim(object=WORD, confidence=1, confidence_scheme="form")], "ruby", [ledger.Evidence("page", f"p{n}") for n in range(9)],
     "at most 8"),
    ([Claim(value={"gloss": "herring "}, confidence=1, confidence_scheme="form")], "ruby", (), "is not a value"),
    ([Claim(value={"gloss": "𠀀" * 201}, confidence=1, confidence_scheme="form")], "ruby", (), "is not a value"),
])
def test_the_catalogue_refuses_an_attestation_it_does_not_take(conn, members, method, evidence, message):
    with pytest.raises(LedgerError, match=message):
        attest(conn, "ann", *members, method=method, evidence=evidence)


def test_built_as_and_has_grapheme_accept_unresolved(conn):
    import sqlite3
    from glyph_atlas.review import crop_forms

    conn.row_factory = sqlite3.Row
    ledger.check("has_grapheme", [Claim(value="unresolved")])
    ledger.check("built_as", [Claim(value="unresolved")])

    crop_forms.set_form(conn, key="ann:f1", actor="ann", request={"form": "峰"}, crop=CROP, crop_version=V1, form="峰")
    res = crop_forms.set_crop_structure(conn, key="ann:s1", actor="ann", request={"state": "unresolved"},
                                        crop=CROP, crop_version=V1, state="unresolved")
    assert res["replaced"] is None
    assert res["form"] == "峰"
    assert crop_forms.forms_for(conn, {CROP: V1}) == {}
    assert crop_forms.built_as(conn, CROP, V1) == {
        "status": "asserted",
        "by": ["ann"],
        "values": [{"state": "unresolved", "by": ["ann"]}],
    }

    cleared = crop_forms.set_crop_structure(conn, key="ann:s2", actor="ann", request={}, crop=CROP, crop_version=V1)
    assert cleared["replaced"] == "unresolved"
    assert crop_forms.built_as(conn, CROP, V1) is None
