"""Hosted feedback is anchored to local pixels and never overwrites newer local decisions."""
import hashlib
import importlib.util
import json
from copy import deepcopy
from pathlib import Path
from uuid import uuid4

import pytest
from PIL import Image, ImageDraw

from glyph_atlas import evidence, tables
from glyph_atlas.review import cloudflare_import as bridge
from glyph_atlas.review.receipts import FeedbackReceipts, complete_batch, fingerprint
from glyph_atlas.review.refine import refine_feedback
from glyph_atlas.review.store import RECUT, BadRequest, ReviewRequest, Store
from glyph_atlas.schema import Box, Document, Line, Page, Unit

_spec = importlib.util.spec_from_file_location("refresh", Path(__file__).parents[1] / "scripts" / "refresh_published_units.py")
refresh = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(refresh)


@pytest.fixture
def store(tmp_path, monkeypatch):
    return make_store(tmp_path, monkeypatch)


def make_store(tmp_path, monkeypatch):
    """A dataset of one page and one unit `u` of 手, whose page image is in the cache."""
    root = tmp_path / "dataset"
    root.mkdir()
    cache = tmp_path / "cache"
    monkeypatch.setenv("GLYPH_ATLAS_CACHE", str(cache))
    image = tmp_path / "page.png"
    page = Image.new("RGB", (200, 200), "white")
    # Two characters' worth of ink inside `u` (y 10–50), a blank gap between.
    draw = ImageDraw.Draw(page)
    draw.rectangle((14, 13, 35, 26), fill="black")
    draw.rectangle((14, 34, 35, 47), fill="black")
    page.save(image)
    digest = hashlib.sha256(image.read_bytes()).hexdigest()
    path = cache / "images" / digest[:2] / (digest + ".png")
    path.parent.mkdir(parents=True)
    path.write_bytes(image.read_bytes())
    tables.write(root / "documents.parquet", [Document(id="d", title="Example")], Document)
    tables.write(root / "pages.parquet", [Page(id="p", document_id="d", seq=0, image="x",
                                             width=200, height=200, sha256=digest)], Page)
    tables.write(root / "lines.parquet", [Line(id="l", page_id="p", seq=0, text="手", text_raw="手")], Line)
    tables.write(root / "units.parquet", [Unit(id="u", document_id="d", page_id="p", line_id="l",
                 unicode="U+624B", text_source="手", box=Box(x=10, y=10, w=30, h=40))], Unit)
    return Store(root)


def baseline(store):
    unit = store.unit("u")
    return {"character": {"id": "u", "label": "手", "reading": "手", "revision": store.revision("u"),
                          "box": unit.box.model_dump(), "page_id": "p", "image_sha256": bridge._source_digest(store, unit)},
            "source_refs": {"book": "fixture"}}


def remote(publication, *, before=None, issue="character", character="を", correction=None,
           current=True, round_review=False, recorded_words=False):
    """A review as the Worker saves it. `recorded_words` saves it as the Worker did while crops carried
    a reading: the wrong-character issue named `reading`, typed characters as `suggested_reading`, and
    the reading the crop was left with in `correction`."""
    shown = deepcopy(before or publication["character"])
    request = {"id": str(uuid4()), "client_id": "reviewer-test", "revision": shown["revision"],
               "image_sha256": shown["image_sha256"], "verdict": "wrong", "issue": issue}
    if character:
        request["character"] = character
    if correction:
        request["correction"] = correction
    label = bridge.identity_text(character) if character else shown["label"]
    after = {**shown, "label": label, "revision": shown["revision"] + 1}
    snapshot = {**deepcopy(publication), "character": shown}
    evidence = {"kind": "character-review", "verdict": "wrong", "issue": issue, "request": request,
                "snapshot": snapshot, "suggested_character": " ".join(f"U+{ord(c):04X}" for c in after["label"]) if character else None,
                "suggested_text": correction,
                "correction": {"unicode": " ".join(f"U+{ord(c):04X}" for c in after["label"]), "box": after["box"]}}
    if recorded_words:
        evidence["suggested_reading"] = evidence.pop("suggested_text")
        evidence["correction"]["reading"] = shown.get("reading")
    if round_review == "batch":
        # As the Worker saves a batch correction: the event names its batch and keeps no request.
        evidence.pop("request")
        evidence["batch"] = str(uuid4())
    elif round_review == "answer":
        # As the Worker saves a round now: the event names its round and carries its own answer only.
        answer = {key: value for key, value in request.items() if key != "client_id"}
        evidence.pop("request")
        evidence.update(kind="visual-quiz", round=str(uuid4()), label=shown["label"], answer={**answer, "id": shown["id"]})
    elif round_review:
        # As rounds saved before: the round's whole request in every event.
        evidence.update(kind="visual-quiz", request={"id": str(uuid4()), "client_id": request["client_id"],
            "label": shown["label"], "answers": [{**request, "id": shown["id"]}]})
    resolved = bool(issue in ("character", "reading") and character)
    record = {"event": {"id": "cf:" + str(uuid4()), "target_type": "unit", "target_id": "u",
                        "field": "review", "old": "machine", "new": "reviewed" if resolved else "disputed",
                        "role": "reviewer", "actor": "reviewer-test", "evidence": json.dumps(evidence, ensure_ascii=False),
                        "at": "2026-09-22T00:00:00.000Z"},
              "reviewed": snapshot, "publication_snapshot": deepcopy(publication),
              "expected_revision": shown["revision"], "current": current, "current_revision": after["revision"]}
    return record, after


def payload(*records):
    return {"version": 1, "kind": "atlas-character-reviews", "publication": "fixture-publication", "reviews": list(records)}


def test_preview_import_refinement_and_original_receipts(store, tmp_path):
    record, _ = remote(baseline(store))
    source = payload(record)
    frozen = deepcopy(source)
    preview, report = bridge.ingest_cloudflare(store, source)
    assert report["counts"] == {"ready": 1} and preview["reviews"] == []
    assert not store.events() and store.revision("u") == 0
    bound, report = bridge.ingest_cloudflare(store, source, apply=True)
    assert report["counts"] == {"imported": 1}
    assert store.unit("u").unicode == "U+3092"
    assert "reading" not in {event.field for event in store.events()}
    assert store.events()[-1].id == record["event"]["id"]
    event = bound["reviews"][0]["event"]
    provenance = json.loads(event["evidence"])["cloudflare_import"]
    assert provenance["remote_event"] == record["event"]
    assert provenance["remote_fingerprint"] == fingerprint(record)
    assert source == frozen
    outcome = refine_feedback(store, bound, apply=True)
    assert outcome["counts"] == {"resolved": 1}
    bridge.bind_remote_outcomes(outcome, report)
    assert complete_batch(store.directory, source, {"feedback": outcome}, tmp_path / "report.json", apply=True) == {"marked": 1}
    assert FeedbackReceipts(store.directory).filter(source["reviews"])[0] == []
    count = len(store.events())
    retry, report = bridge.ingest_cloudflare(store, source, apply=True)
    assert report["counts"] == {"duplicate": 1} and len(store.events()) == count
    assert refine_feedback(store, retry, apply=True)["counts"] == {"already-processed": 1}


@pytest.mark.parametrize("change", ["revision", "pixels", "box", "label"])
def test_changed_local_occurrence_is_rejected(store, monkeypatch, change):
    record, _ = remote(baseline(store))
    if change == "pixels":
        monkeypatch.setattr(bridge, "_source_digest", lambda *_: "changed")
    elif change == "revision":
        store.record(ReviewRequest(target_id="u", field="review", new="reviewed", client_id="local"))
    else:
        field, value = {"box": ("box", {"x": 11, "y": 10, "w": 30, "h": 40}),
                        "label": ("unicode", "U+624B U+624B")}[change]
        store.record(ReviewRequest(target_id="u", field=field, new=value, client_id="local"))
    count = len(store.events())
    bound, report = bridge.ingest_cloudflare(store, payload(record), apply=True)
    assert not bound["reviews"] and report["counts"] == {"rejected": 1}
    assert len(store.events()) == count


def test_full_remote_chain_imports_only_current_review(store):
    publication = baseline(store)
    first, after = remote(publication, current=False)
    second, _ = remote(publication, before=after, issue="crop", character=None)
    bound, report = bridge.ingest_cloudflare(store, payload(first, second), apply=True)
    assert report["counts"] == {"imported": 1}
    assert len(bound["reviews"]) == 1 and bound["reviews"][0]["event"]["id"] == second["event"]["id"]
    assert first["event"]["id"] not in {event.id for event in store.events()}
    assert store.unit("u").unicode == "U+3092" and store.unit("u").review == "disputed"
    assert len(json.loads(store.events()[-1].evidence)["cloudflare_import"]["remote_chain"]) == 2


@pytest.mark.parametrize("round_review", [False, True, "answer", "batch"])
def test_site_character_correction_imports_as_reviewed(store, round_review):
    record, _ = remote(baseline(store), character="ナ", round_review=round_review)
    assert record["event"]["new"] == "reviewed"
    _, report = bridge.ingest_cloudflare(store, payload(record), apply=True)
    assert report["counts"] == {"imported": 1}
    unit = store.unit("u")
    assert (unit.unicode, unit.review) == ("U+30CA", "reviewed")
    assert "reading" not in {event.field for event in store.events()}


def test_a_character_named_on_the_site_for_an_unread_box_imports(tmp_path, monkeypatch):
    store = make_store(tmp_path, monkeypatch)
    tables.write(store.directory / "units.parquet", [Unit(id="u", document_id="d", page_id="p", script="tangut",
                 method="detect", box=Box(x=10, y=10, w=30, h=40))], Unit)
    store = Store(store.directory)
    publication = baseline(store)
    publication["character"].update(label="", reading="")
    record, _ = remote(publication, character="\U00017000")
    _, report = bridge.ingest_cloudflare(store, payload(record), apply=True)
    assert report["counts"] == {"imported": 1}
    unit = store.unit("u")
    assert (unit.unicode, unit.script, unit.review) == ("U+17000", "tangut", "reviewed")


@pytest.mark.parametrize("round_review", [False, "answer"])
def test_a_review_saved_with_the_recorded_reading_words_still_imports(store, round_review):
    record, _ = remote(baseline(store), issue="reading", character="ナ", round_review=round_review,
                       recorded_words=True)
    evidence = json.loads(record["event"]["evidence"])
    assert evidence["issue"] == "reading" and "suggested_reading" in evidence
    assert evidence["correction"]["reading"] == "手" and record["event"]["new"] == "reviewed"
    bound, report = bridge.ingest_cloudflare(store, payload(record), apply=True)
    assert report["counts"] == {"imported": 1}
    unit = store.unit("u")
    assert (unit.unicode, unit.review) == ("U+30CA", "reviewed")
    assert "reading" not in {event.field for event in store.events()}
    local = json.loads(bound["reviews"][0]["event"]["evidence"])
    assert json.loads(local["cloudflare_import"]["remote_event"]["evidence"]) == evidence



def test_batch_correction_keeps_its_batch_and_reviewer(store):
    record, _ = remote(baseline(store), character="ナ", round_review="batch")
    batch = json.loads(record["event"]["evidence"])["batch"]
    _, report = bridge.ingest_cloudflare(store, payload(record), apply=True)
    assert report["counts"] == {"imported": 1}
    local = [e for e in store.events() if e.target_id == "u" and e.field == "review"][-1]
    assert local.actor == "reviewer-test" and json.loads(local.evidence)["batch"] == batch


def test_batch_correction_of_another_crop_is_rejected(store):
    record, _ = remote(baseline(store), character="ナ", round_review="batch")
    evidence = json.loads(record["event"]["evidence"])
    evidence["snapshot"]["character"]["image_sha256"] = "0" * 64
    record["event"]["evidence"] = json.dumps(evidence, ensure_ascii=False)
    record["reviewed"] = evidence["snapshot"]
    _, report = bridge.ingest_cloudflare(store, payload(record), apply=True)
    assert report["counts"].get("imported", 0) == 0


def test_round_answer_for_another_occurrence_is_rejected(store):
    record, _ = remote(baseline(store), character="ナ", round_review="answer")
    evidence = json.loads(record["event"]["evidence"])
    evidence["answer"]["id"] = "someone-else"
    record["event"]["evidence"] = json.dumps(evidence, ensure_ascii=False)
    _, report = bridge.ingest_cloudflare(store, payload(record), apply=True)
    assert report["counts"].get("imported", 0) == 0
    assert report["items"][0]["reason"] == "round answer names another occurrence"


def test_character_correction_whose_saved_identity_is_not_the_workers_is_rejected(store):
    record, _ = remote(baseline(store), character="ナ")
    evidence = json.loads(record["event"]["evidence"])
    evidence["correction"]["unicode"] = "U+624B"
    record["event"]["evidence"] = json.dumps(evidence, ensure_ascii=False)
    _, report = bridge.ingest_cloudflare(store, payload(record), apply=True)
    assert report["items"][0]["reason"] == "saved effective state disagrees with the explicit correction"
    assert not store.events()


def test_two_review_site_chain_imports_in_order(store):
    publication = baseline(store)
    first, after = remote(publication, character="ナ", current=False)
    second, _ = remote(publication, before=after, character="ニ")
    _, report = bridge.ingest_cloudflare(store, payload(second, first), apply=True)
    assert report["counts"] == {"imported": 1}
    unit = store.unit("u")
    assert (unit.unicode, unit.review) == ("U+30CB", "reviewed")
    chain = json.loads(store.events()[-1].evidence)["cloudflare_import"]["remote_chain"]
    assert [event["id"] for event in chain] == [first["event"]["id"], second["event"]["id"]]


def test_site_chain_with_a_gap_is_rejected(store):
    publication = baseline(store)
    first, after = remote(publication, character="ナ", current=False)
    middle, after_middle = remote(publication, before=after, issue="crop", character=None, current=False)
    last, _ = remote(publication, before=after_middle, issue="crop", character=None)
    _, report = bridge.ingest_cloudflare(store, payload(first, last), apply=True)
    assert report["items"][0]["reason"] == "remote revision chain or reviewed pixels changed"
    assert not store.events()
    _, report = bridge.ingest_cloudflare(store, payload(middle, last), apply=True)
    assert report["items"][0]["reason"] == "remote revision chain or reviewed pixels changed"
    assert not store.events()


def test_a_crop_reopened_between_reviews_imports_its_later_review(store):
    """Skipping a checked crop on the site is a revision with no review of its own."""
    publication = baseline(store)
    first, after = remote(publication, character="ナ", current=False)
    second, _ = remote(publication, before={**after, "revision": after["revision"] + 1}, character="ニ")
    _, report = bridge.ingest_cloudflare(store, payload(first, second))
    assert report["items"][0]["reason"] == "remote revision chain or reviewed pixels changed"
    _, report = bridge.ingest_cloudflare(store, payload(first, {**second, "reopened": 1}), apply=True)
    assert report["counts"] == {"imported": 1}
    assert store.unit("u").unicode == "U+30CB"


def test_a_publication_that_counted_the_reopening_imports_the_review_after_it(store):
    publication = baseline(store)
    review, _ = remote(publication, character="ナ")
    _, report = bridge.ingest_cloudflare(store, payload({**review, "reopened": 1}), apply=True)
    assert report["counts"] == {"imported": 1}


def test_local_event_between_publication_and_site_chain_is_rejected(store):
    publication = baseline(store)
    first, after = remote(publication, character="ナ", current=False)
    second, _ = remote(publication, before=after, issue="crop", character=None)
    store.record(ReviewRequest(target_id="u", field="review", new="reviewed", client_id="local"))
    count = len(store.events())
    _, report = bridge.ingest_cloudflare(store, payload(first, second), apply=True)
    assert report["items"][0]["reason"] == "local revision differs from the published baseline"
    assert len(store.events()) == count and store.unit("u").unicode == "U+624B"


def model_meta(store, meta):
    store.record_batch([ReviewRequest(target_id="u", field="meta", new=meta, client_id="pass",
                                      base_revision=store.revision("u"))], role="model")


def test_a_repair_note_the_site_takes_in_place_does_not_block_its_review(store):
    publication = baseline(store)
    model_meta(store, {"alignment_repair": {"status": "uncertain", "quiz": False}})
    publication = baseline(store)
    model_meta(store, {"alignment_repair": {"status": "released", "quiz": True}})
    assert store.revision("u") == publication["character"]["revision"] + 1
    record, _ = remote(publication, character="ナ")
    _, report = bridge.ingest_cloudflare(store, payload(record), apply=True)
    assert report["counts"] == {"imported": 1}
    assert store.unit("u").unicode == "U+30CA"


def test_other_local_changes_after_the_publication_still_block_it(store):
    publication = baseline(store)
    model_meta(store, {"alignment_repair": {"status": "released"}, "note": "another key"})
    record, _ = remote(publication, character="ナ")
    _, report = bridge.ingest_cloudflare(store, payload(record), apply=True)
    assert report["items"][0]["reason"] == "local revision differs from the published baseline"
    assert store.unit("u").unicode == "U+624B"


def test_a_repair_note_then_a_local_review_blocks_it(store):
    publication = baseline(store)
    model_meta(store, {"alignment_repair": {"status": "released"}})
    store.record(ReviewRequest(target_id="u", field="review", new="reviewed", client_id="local"))
    record, _ = remote(publication, character="ナ")
    _, report = bridge.ingest_cloudflare(store, payload(record), apply=True)
    assert report["items"][0]["reason"] == "local revision differs from the published baseline"


def test_a_publication_ahead_of_the_store_is_refused(store):
    publication = baseline(store)
    publication["character"]["revision"] += 2
    record, _ = remote(publication, character="ナ")
    _, report = bridge.ingest_cloudflare(store, payload(record), apply=True)
    assert report["items"][0]["reason"] == "local revision differs from the published baseline"


def test_later_batch_can_follow_own_refinement_but_not_later_local_review(store):
    publication = baseline(store)
    first, after = remote(publication)
    bound, _ = bridge.ingest_cloudflare(store, payload(first), apply=True)
    refine_feedback(store, bound, apply=True)
    second, after_second = remote(publication, before=after, issue="crop", character=None)
    _, report = bridge.ingest_cloudflare(store, payload(second), apply=True)
    assert report["counts"] == {"imported": 1}
    store.record(ReviewRequest(target_id="u", field="review", new="reviewed", client_id="local"))
    third, _ = remote(publication, before=after_second, issue="crop", character=None)
    _, report = bridge.ingest_cloudflare(store, payload(third), apply=True)
    assert report["counts"] == {"rejected": 1}
    assert store.unit("u").review == "reviewed"


def test_missing_undo_step_and_withdrawn_review_do_not_import(store):
    publication = baseline(store)
    first, after = remote(publication, current=False)
    after["revision"] += 1
    second, _ = remote(publication, before=after, issue="crop", character=None)
    _, report = bridge.ingest_cloudflare(store, payload(first, second), apply=True)
    assert report["counts"] == {"rejected": 1} and not store.events()
    _, report = bridge.ingest_cloudflare(store, payload(first), apply=True)
    assert report["counts"] == {"not-current": 1} and not store.events()


def test_reused_remote_id_is_rejected(store):
    record, _ = remote(baseline(store))
    bridge.ingest_cloudflare(store, payload(record), apply=True)
    count = len(store.events())
    record["event"]["at"] = "2026-09-22T00:00:01Z"
    _, report = bridge.ingest_cloudflare(store, payload(record), apply=True)
    assert report["counts"] == {"rejected": 1} and len(store.events()) == count


def test_partial_unit_import_rolls_back_if_final_event_fails(store, monkeypatch):
    record, _ = remote(baseline(store))
    original = bridge._append
    def fail(store, conn, remote, field, *args):
        if field == "review":
            raise ValueError("simulated invalid event")
        return original(store, conn, remote, field, *args)
    monkeypatch.setattr(bridge, "_append", fail)
    _, report = bridge.ingest_cloudflare(store, payload(record), apply=True)
    assert report["counts"] == {"rejected": 1}
    assert not store.events() and store.unit("u").unicode == "U+624B" and store.revision("u") == 0


def test_corpus_and_existing_local_exports_pass_through(store):
    corpus = {"origin": "corpus", "event": {"id": "cf:" + str(uuid4()), "target_id": "corpus:u"}}
    local = {"event": {"id": "rv00000001", "target_id": "u"}}
    source = payload(corpus, local)
    assert bridge.ingest_cloudflare(store, source, apply=True) == (source, {"counts": {}, "items": []})


def beside_a_bad_crop(record):
    """A character named with the box still wrong: the Worker keeps the crop reported for its box."""
    evidence = json.loads(record["event"]["evidence"])
    evidence["kept_issue"] = "crop"
    evidence["request"]["bad_crop"] = True
    record["event"].update(new="disputed", evidence=json.dumps(evidence, ensure_ascii=False))


def test_a_character_named_beside_a_bad_crop_imports_disputed_with_its_character(store):
    record, _ = remote(baseline(store))
    beside_a_bad_crop(record)
    _, report = bridge.ingest_cloudflare(store, payload(record), apply=True)
    assert report["counts"].get("rejected") is None
    unit = store.unit("u")
    assert bridge.identity_text(unit.unicode) == "を" and unit.review == "disputed"


def test_a_character_named_beside_a_bad_crop_cannot_claim_confirmation(store):
    record, _ = remote(baseline(store))
    beside_a_bad_crop(record)
    record["event"]["new"] = "reviewed"
    _, report = bridge.ingest_cloudflare(store, payload(record), apply=True)
    assert report["counts"] == {"rejected": 1} and not store.events()


def test_crop_with_identity_edit_cannot_claim_confirmation(store):
    record, _ = remote(baseline(store), issue="crop")
    record["event"]["new"] = "reviewed"
    _, report = bridge.ingest_cloudflare(store, payload(record), apply=True)
    assert report["counts"] == {"rejected": 1} and not store.events()


def test_crop_with_identity_edit_stays_flagged_after_refinement(store):
    record, _ = remote(baseline(store), issue="crop")
    bound, report = bridge.ingest_cloudflare(store, payload(record), apply=True)
    assert report["counts"] == {"imported": 1}
    assert store.unit("u").unicode == "U+3092" and store.unit("u").review == "disputed"
    assert refine_feedback(store, bound, apply=True)["counts"] == {"withheld": 1}
    assert store.unit("u").unicode == "U+3092" and store.unit("u").review == "disputed"


@pytest.mark.parametrize("round_review", [False, True])
def test_joined_identity_and_sequence_reach_refinement_without_confirming_parent(store, round_review):
    record, _ = remote(baseline(store), issue="merged", correction="を手", round_review=round_review)
    bound, report = bridge.ingest_cloudflare(store, payload(record), apply=True)
    assert report["counts"] == {"imported": 1}
    result = refine_feedback(store, bound, apply=True)
    assert result["counts"] == {"split": 1} and result["items"][0]["decision"] == "joined"
    assert result["items"][0]["assessment"]["typed"] == "を手"
    parent = store.unit("u")
    assert parent.unicode == "U+3092" and parent.review == "disputed" and not parent.active
    assert all(store.unit(child).review == "machine" for child in parent.split_into)
    assert json.loads(bound["reviews"][0]["event"]["evidence"])["cloudflare_import"]["remote_event"] == record["event"]


def test_a_recorded_phonetic_correction_that_claimed_confirmation_is_rejected(store):
    record, _ = remote(baseline(store), issue="reading", character=None, correction="て", recorded_words=True)
    record["event"]["new"] = "reviewed"
    _, report = bridge.ingest_cloudflare(store, payload(record), apply=True)
    assert report["items"][0]["reason"] == "review certainty exceeds the saved decision"
    assert not store.events() and store.unit("u").unicode == "U+624B"


def test_joined_import_splits_by_the_typed_characters(store):
    record, _ = remote(baseline(store), issue="merged", correction="を手", round_review=True)
    bound, report = bridge.ingest_cloudflare(store, payload(record), apply=True)
    assert report["counts"] == {"imported": 1}
    result = refine_feedback(store, bound, apply=True)
    assert result["counts"] == {"split": 1}
    parent = store.unit("u")
    assert not parent.active
    children = [store.unit(identity) for identity in parent.split_into]
    assert [unit.text_source for unit in children] == ["を", "手"]
    assert all(unit.review == "machine" for unit in children)
    local_event = bound["reviews"][0]["event"]["id"]
    assert all(unit.meta["feedback_split"]["source_event_id"] == local_event for unit in children)


def test_encoded_identity_is_canonicalized_only_in_local_event(store):
    record, _ = remote(baseline(store), character="U+3092")
    bound, report = bridge.ingest_cloudflare(store, payload(record), apply=True)
    assert report["counts"] == {"imported": 1}
    assert refine_feedback(store, bound, apply=True)["counts"] == {"resolved": 1}
    assert store.unit("u").unicode == "U+3092"
    evidence = json.loads(bound["reviews"][0]["event"]["evidence"])
    assert evidence["request"]["character"] == "を"
    assert json.loads(evidence["cloudflare_import"]["remote_event"]["evidence"])["request"]["character"] == "U+3092"


def test_preview_retry_has_no_journal_or_receipt_changes(store):
    record, _ = remote(baseline(store))
    source = payload(record)
    for _ in range(2):
        assert bridge.ingest_cloudflare(store, source)[1]["counts"] == {"ready": 1}
    assert not store.events() and store.revision("u") == 0
    bound, _ = bridge.ingest_cloudflare(store, source, apply=True)
    events = store.events()
    retry, report = bridge.ingest_cloudflare(store, source)
    assert report["counts"] == {"duplicate": 1} and retry == bound
    assert refine_feedback(store, retry)["counts"] == {"resolved": 1}
    assert store.events() == events and not FeedbackReceipts(store.directory).processed()


def test_command_imports_before_refinement_and_acknowledges_both_exports(store, tmp_path, monkeypatch):
    import runpy
    import sys
    from pathlib import Path

    record, _ = remote(baseline(store))
    source = tmp_path / "reviews.json"
    source.write_text(json.dumps(payload(record)))
    report = tmp_path / "result.json"
    script = Path(__file__).resolve().parents[1] / "scripts/refine_feedback.py"
    monkeypatch.setattr(sys, "argv", [str(script), str(store.directory), str(source), "--output", str(report), "--apply"])
    runpy.run_path(str(script), run_name="__main__")
    result = json.loads(report.read_text())
    assert result["cloudflare_import"]["counts"] == {"imported": 1}
    assert result["feedback"]["counts"] == {"resolved": 1}
    receipts = FeedbackReceipts(store.directory).processed()
    assert fingerprint(record) in receipts
    assert result["feedback"]["items"][0]["local_event_fingerprint"] in receipts
    assert store.unit("u").unicode == "U+3092"


def test_receipt_failure_rolls_back_both_identities_and_retry_recovers(store, tmp_path, monkeypatch):
    import runpy
    import sqlite3
    import sys
    from pathlib import Path

    record, _ = remote(baseline(store))
    source = tmp_path / "reviews.json"
    source.write_text(json.dumps(payload(record)))
    report = tmp_path / "result.json"
    receipts = FeedbackReceipts(store.directory)
    receipts.mark([], batch="fixture")
    with sqlite3.connect(receipts.path) as db:
        db.execute("""CREATE TRIGGER fail_second BEFORE INSERT ON feedback_receipts
            WHEN (SELECT COUNT(*) FROM feedback_receipts)>0
            BEGIN SELECT RAISE(ABORT, 'simulated interrupted acknowledgement'); END""")
    script = Path(__file__).resolve().parents[1] / "scripts/refine_feedback.py"
    monkeypatch.setattr(sys, "argv", [str(script), str(store.directory), str(source), "--output", str(report), "--apply"])
    with pytest.raises(sqlite3.IntegrityError, match="interrupted acknowledgement"):
        runpy.run_path(str(script), run_name="__main__")
    assert report.exists() and not receipts.processed()
    events = store.events()
    with sqlite3.connect(receipts.path) as db:
        db.execute("DROP TRIGGER fail_second")
    runpy.run_path(str(script), run_name="__main__")
    assert store.events() == events
    result = json.loads(report.read_text())
    assert result["cloudflare_import"]["counts"] == {"duplicate": 1}
    assert result["feedback"]["counts"] == {"already-processed": 1}
    assert receipts.processed() == {fingerprint(record), result["feedback"]["items"][0]["local_event_fingerprint"]}


def redrawn(publication, box, *, before=None):
    """A site review that redraws the crop's box: a match, saved with the new box, as the Worker does."""
    record, after = remote(publication, before=before, character=None, issue="reading")
    evidence = json.loads(record["event"]["evidence"])
    evidence["request"].update(verdict="match", issue="reading", box=box)
    after = {**after, "box": box}
    evidence.update(verdict="match", issue="reading", correction={**evidence["correction"], "box": box},
                    recrop={"from": publication["character"]["box"], "to": box,
                            "pixels": publication["character"]["image_sha256"]})
    record["event"].update(evidence=json.dumps(evidence, ensure_ascii=False), new="reviewed")
    return record, after


def test_a_box_redrawn_on_the_site_imports_as_the_crops_new_box(store):
    box = {"x": 12, "y": 11, "w": 26, "h": 38}
    record, _ = redrawn(baseline(store), box)
    _, report = bridge.ingest_cloudflare(store, payload(record), apply=True)
    assert report["counts"] == {"imported": 1}, report
    unit = store.unit("u")
    assert unit.box.model_dump() == box and unit.review == "reviewed" and unit.unicode == "U+624B"
    fields = [event.field for event in store.events()[-3:]]
    assert fields == ["box", "recut", "review"]


@pytest.mark.parametrize("box", [{"x": 190, "y": 10, "w": 30, "h": 40}, {"x": 10, "y": 10, "w": 1, "h": 40},
                                 {"x": 10.5, "y": 10, "w": 30, "h": 40}, {"x": 10, "y": 10, "w": 30}])
def test_a_redrawn_box_off_the_page_or_malformed_is_refused(store, box):
    record, _ = redrawn(baseline(store), box)
    _, report = bridge.ingest_cloudflare(store, payload(record), apply=True)
    assert report["counts"] == {"rejected": 1}
    assert store.unit("u").box.model_dump() == {"x": 10, "y": 10, "w": 30, "h": 40}


def test_a_redrawn_box_with_a_reported_problem_is_refused(store):
    record, _ = redrawn(baseline(store), {"x": 12, "y": 11, "w": 26, "h": 38})
    evidence = json.loads(record["event"]["evidence"])
    evidence["request"].update(verdict="wrong", issue="crop")
    evidence.update(verdict="wrong", issue="crop")
    record["event"].update(evidence=json.dumps(evidence, ensure_ascii=False), new="disputed")
    _, report = bridge.ingest_cloudflare(store, payload(record), apply=True)
    assert report["counts"] == {"rejected": 1}


def test_a_review_after_a_redrawn_box_imports_on_the_new_box(store):
    box = {"x": 12, "y": 11, "w": 26, "h": 38}
    first, after = redrawn(baseline(store), box)
    first["current"] = False
    second, _ = remote(baseline(store), before=after, character="を")
    _, report = bridge.ingest_cloudflare(store, payload(first, second), apply=True)
    assert report["counts"] == {"imported": 1}, report
    unit = store.unit("u")
    assert unit.box.model_dump() == box and unit.unicode == "U+3092"


def catalogue_row(store):
    """The row an export writes for `u` as the store holds it: cut from its box, at its revision."""
    unit, revision = store.unit_snapshot("u")[0]
    box = unit.box.model_dump()
    data = {"image_sha256": bridge._source_digest(store, unit), "box": box, "crop_box": box,
            "image": "/atlas/media/new.webp", "revision": revision}
    return {"id": "u", "origin": "local", "character": "手", "family": None, "visual_group": None,
            "production": "unknown", "category": "手", "state": "checked", "quiz": 0, "priority": 0, "shuffle": 5,
            "revision": revision, "data": json.dumps(data), "snapshot": "{}", "context": "{}", "visual": "{}",
            "style": "unassessed"}


def site_row(publication, *, revision, box):
    """The row the Worker holds after a redrawn box: the new box pending, the old cut still shown."""
    shown = publication["character"]
    data = {"image_sha256": shown["image_sha256"], "box": box, "crop_box": shown["box"],
            "image": "/atlas/media/old.webp", "revision": revision, "box_pending": True}
    return {"revision": revision, "quiz": 0, "data": json.dumps(data), "style": "unassessed", "reviewed": True}


def test_a_redrawn_box_cut_again_is_published_past_the_site_and_the_next_review_imports(store):
    box = {"x": 12, "y": 11, "w": 26, "h": 38}
    publication = baseline(store)
    # Two steps on the site, as the crops waiting in the Ainu publication took: a report, then the redraw.
    first, after = remote(publication, issue="crop", character=None, current=False)
    second, after = redrawn(publication, box, before=after)
    _, report = bridge.ingest_cloudflare(store, payload(first, second), apply=True)
    assert report["counts"] == {"imported": 1}, report
    live = after["revision"]
    action, sql = refresh.plan(catalogue_row(store), site_row(publication, revision=live, box=box))
    revision = store.revision("u")
    assert action == "replace" and revision > live
    assert f"revision={revision} WHERE id='u' AND revision={live};" in sql
    # The revision is the journal's: a store rebuilt from its events has the same one.
    Store(store.directory, rebuilding=True).rebuild()
    assert Store(store.directory).revision("u") == revision
    # The site after the refresh: the new cut at the store's revision, every earlier review shown on it.
    republished = baseline(store)
    assert republished["character"]["revision"] == revision and republished["character"]["box"] == box
    earlier = [{**record, "publication_snapshot": deepcopy(republished), "current": False} for record in (first, second)]
    third, _ = remote(republished, character="を")
    _, report = bridge.ingest_cloudflare(store, payload(*earlier, third), apply=True)
    assert report["counts"] == {"imported": 1}, report
    unit = store.unit("u")
    assert (unit.unicode, unit.box.model_dump()) == ("U+3092", box) and store.revision("u") > revision


def test_a_new_publication_record_starts_a_lineage_only_where_the_store_stands(store):
    first, _ = remote(baseline(store), character="ナ")
    bridge.ingest_cloudflare(store, payload(first), apply=True)
    # Another record of the crop as the store holds it now (the page bundle's): the next review imports.
    second, _ = remote({"character": {**baseline(store)["character"], "label": "ナ", "tone": "#ab9d7c"}}, character="を")
    _, report = bridge.ingest_cloudflare(store, payload(second), apply=True)
    assert report["counts"] == {"imported": 1}, report
    assert store.unit("u").unicode == "U+3092"
    # A record at a revision the store has moved past is refused.
    stale = {"character": {**baseline(store)["character"], "label": "を", "revision": store.revision("u") - 1, "tone": "#000000"}}
    third, _ = remote(stale, character="ナ")
    _, report = bridge.ingest_cloudflare(store, payload(third), apply=True)
    assert report["items"][0]["reason"] == "local revision differs from the published baseline"
    assert store.unit("u").unicode == "U+3092"


def test_a_review_on_the_old_cut_after_a_redrawn_box_still_imports(store):
    box = {"x": 12, "y": 11, "w": 26, "h": 38}
    publication = baseline(store)
    first, after = redrawn(publication, box)
    bridge.ingest_cloudflare(store, payload(first), apply=True)
    first["current"] = False
    second, _ = remote(publication, before=after, character="を")
    _, report = bridge.ingest_cloudflare(store, payload(first, second), apply=True)
    assert report["counts"] == {"imported": 1}, report
    assert store.unit("u").unicode == "U+3092"


def test_reviews_on_the_old_cut_keep_the_recut_past_the_site(store):
    box = {"x": 12, "y": 11, "w": 26, "h": 38}
    publication = baseline(store)
    first, after = redrawn(publication, box)
    bridge.ingest_cloudflare(store, payload(first), apply=True)
    # Four more steps on the site while the cut waits, imported together as their last one.
    chain = [{**first, "current": False}]
    for _ in range(4):
        record, after = remote(publication, before=after, issue="crop", character=None, current=False)
        chain.append(record)
    chain[-1]["current"] = True
    _, report = bridge.ingest_cloudflare(store, payload(*chain), apply=True)
    assert report["counts"] == {"imported": 1}, report
    live = after["revision"]
    action, _ = refresh.plan(catalogue_row(store), site_row(publication, revision=live, box=box))
    assert action == "replace" and store.revision("u") > live


def test_a_client_cannot_record_a_recut(store):
    with pytest.raises(BadRequest):
        store.record(ReviewRequest(target_id="u", field=RECUT, new={"published_revision": 10**6}, client_id="local"))
    assert store.revision("u") == 0


#: A site user's id (anonymised), as the Worker records the actor of a signed-in write.
ACCOUNT = "0f2d6c1e-7a4b-4c3d-9e8f-1a2b3c4d5e6f"


def signed_in(record, *, actor=ACCOUNT, client_id=None):
    """The review as the Worker saves it since accounts: the actor is the session's user id, and the
    request names no reviewer (unless `client_id` puts one back)."""
    evidence = json.loads(record["event"]["evidence"])
    evidence["request"].pop("client_id")
    if client_id is not None:
        evidence["request"]["client_id"] = client_id
    record["event"].update(actor=actor, evidence=json.dumps(evidence, ensure_ascii=False), at="2026-10-02T23:57:02.136Z")
    return record


def test_a_signed_in_correction_imports_under_its_account(store):
    record = signed_in(remote(baseline(store), character="ナ")[0])
    _, report = bridge.ingest_cloudflare(store, payload(record), apply=True)
    assert report["counts"] == {"imported": 1}, report
    local = [e for e in store.events() if e.field == "review"][-1]
    assert local.actor == ACCOUNT and store.unit("u").unicode == "U+30CA"


def test_a_box_redrawn_while_signed_in_imports_as_the_crops_new_box(store):
    box = {"x": 12, "y": 11, "w": 26, "h": 38}
    record = signed_in(redrawn(baseline(store), box)[0])
    _, report = bridge.ingest_cloudflare(store, payload(record), apply=True)
    assert report["counts"] == {"imported": 1}, report
    assert store.unit("u").box.model_dump() == box


@pytest.mark.parametrize("actor, client_id", [
    (ACCOUNT, "reviewer-0a1b2c3d"),        # an old reviewer id, which the export cannot tie to the account
    (ACCOUNT, "1e2d3c4b-5a69-4788-97a6-b5c4d3e2f100"),  # another user
    ("reviewer-0a1b2c3d", None),           # an id from before accounts, whose requests always named it
])
def test_a_request_that_names_another_reviewer_is_rejected(store, actor, client_id):
    record = signed_in(remote(baseline(store), character="ナ")[0], actor=actor, client_id=client_id)
    _, report = bridge.ingest_cloudflare(store, payload(record), apply=True)
    assert report["items"][0]["reason"] == "request provenance disagrees with the reviewed occurrence"
    assert not store.events()


def test_a_box_claim_that_names_another_starting_box_is_refused(store):
    record, _ = redrawn(baseline(store), {"x": 12, "y": 11, "w": 26, "h": 38})
    evidence = json.loads(record["event"]["evidence"])
    evidence["recrop"]["from"] = {"x": 0, "y": 0, "w": 30, "h": 40}
    record["event"]["evidence"] = json.dumps(evidence, ensure_ascii=False)
    _, report = bridge.ingest_cloudflare(store, payload(record), apply=True)
    assert report["counts"] == {"rejected": 1}


def site_claim(store, *, subject="u", value="unreadable", version=None, **fields):
    unit = store.unit("u")
    version = version or evidence.crop_version("u", bridge._source_digest(store, unit), unit.box)
    return {"seq": 1, "id": "cf:" + str(uuid4()), "submission": "user-1:" + str(uuid4()), "subject": subject,
            "predicate": "has_form", "scope": "", "slot": "", "object": None, "value": json.dumps(value),
            "alternative_set": None, "tier": "observed", "asserted_by": "user-1", "asserted_at": "2026-10-02T00:00:00.000Z",
            "confidence": None, "confidence_scheme": None, "method": None, "run": None, "legacy": None,
            "evidence": [{"kind": "crop", "ref": version, "locator": None}], "premises": [], **fields}


def site_action(target, action="accept", actor="user-2"):
    return {"seq": 1, "id": "cf:" + str(uuid4()), "submission": actor + ":" + str(uuid4()), "assertion": target,
            "action": action, "actor": actor, "at": "2026-10-02T00:01:00.000Z", "reason": ""}


def test_the_site_ledger_imports_as_it_stands_and_resolves_here(store):
    made, elsewhere = site_claim(store), site_claim(store, subject="not-here")
    pages = [{"assertions": [made, elsewhere], "actions": []},
             {"assertions": [], "actions": [site_action(made["id"]), site_action("cf:" + str(uuid4()))]}]
    payload = bridge.merge_ledger_pages(pages)
    preview = bridge.ingest_ledger(store, payload)
    assert preview["counts"] == {"claim:ready": 1, "claim:elsewhere": 1, "action:ready": 1, "action:elsewhere": 1}
    version = made["evidence"][0]["ref"]
    assert store.claims("u", version)["history"] == [], "a preview writes nothing"
    applied = bridge.ingest_ledger(store, payload, apply=True)
    assert applied["counts"] == {"claim:imported": 1, "claim:elsewhere": 1, "action:imported": 1, "action:elsewhere": 1}
    [row] = store.claims("u", version)["current"]
    assert (row["status"], row["value"], row["supporting"]) == ("accepted", "unreadable", [made["id"]])
    again = bridge.ingest_ledger(store, payload, apply=True)
    assert again["counts"] == {"claim:duplicate": 1, "claim:elsewhere": 1, "action:duplicate": 1, "action:elsewhere": 1}
    reused = bridge.ingest_ledger(store, {"assertions": [{**made, "value": json.dumps("unresolved")}], "actions": []}, apply=True)
    assert reused["items"][0]["reason"] == "remote claim ID was reused with different content"
    assert store.claims("u", version)["current"][0]["value"] == "unreadable"


def test_a_site_claim_on_another_cut_is_kept_and_does_not_stand_here(store):
    unit = store.unit("u")
    other = evidence.crop_version("u", bridge._source_digest(store, unit), {**unit.box.model_dump(), "w": 31})
    report = bridge.ingest_ledger(store, {"assertions": [site_claim(store, version=other)], "actions": []}, apply=True)
    assert report["counts"] == {"claim:imported": 1}
    current = evidence.crop_version("u", bridge._source_digest(store, unit), unit.box)
    claims = store.claims("u", current)
    assert claims["current"] == [] and len(claims["history"]) == 1


def test_command_imports_the_ledger_with_the_reviews(store, tmp_path, monkeypatch):
    import runpy
    import sys
    from pathlib import Path

    source = tmp_path / "reviews.json"
    source.write_text(json.dumps({"version": 1, "kind": "atlas-character-reviews", "reviews": []}))
    page = tmp_path / "ledger-1.json"
    page.write_text(json.dumps({"assertions": [site_claim(store)], "actions": []}))
    report = tmp_path / "result.json"
    script = Path(__file__).resolve().parents[1] / "scripts/refine_feedback.py"
    monkeypatch.setattr(sys, "argv", [str(script), str(store.directory), str(source), "--output", str(report),
                                      "--ledger", str(page), "--apply"])
    runpy.run_path(str(script), run_name="__main__")
    assert json.loads(report.read_text())["ledger"]["counts"] == {"claim:imported": 1}


def test_a_malformed_site_claim_lands_not_at_all_and_the_rest_still_import(store):
    good = site_claim(store)
    torn = site_claim(store, evidence=[{"kind": "crop", "ref": "x"}, {"kind": "crop"}])
    doubled = site_claim(store, evidence=[{"kind": "crop", "ref": "x"}, {"kind": "crop", "ref": "x"}])
    report = bridge.ingest_ledger(store, {"assertions": [torn, doubled, good], "actions": []}, apply=True)
    assert [item["status"] for item in report["items"]] == ["rejected", "rejected", "imported"]
    with store._connection() as conn:
        assert [r[0] for r in conn.execute("SELECT id FROM assertions")] == [good["id"]]
        assert conn.execute("SELECT count(*) FROM assertion_evidence").fetchone()[0] == 1
