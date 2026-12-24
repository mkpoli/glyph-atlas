"""Import hosted reviews by their revision lineage, and the ledger as it stands."""
from __future__ import annotations

import json
import re
import sqlite3
from collections import Counter, defaultdict
from copy import deepcopy

from .. import evidence, recorded_terms, refs
from ..clusters import is_one_character
from ..evidence import crop_version
from ..schema import Review
from ..unit_scope import character_count
from .atlas import identity_text, script_of_identity
from .characters import _source_digest, written_identity
from .receipts import fingerprint
from .store import RECUT, _change, _review, advanced

#: A hosted review's id: the old journal's `cf:<uuid>`, which a review moved to the new storage layout
#: keeps, or `v3:<number>` for one saved since.
REMOTE_ID = re.compile(r"(?:cf:[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}|v3:[0-9]+)$", re.IGNORECASE)
#: A site user's id, which the Worker records as the actor of every write since accounts.
ACCOUNT_ID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", re.IGNORECASE)
POLICY = "cloudflare-import-v1"
#: The notes a publication sets on the site's row in place, leaving its revision where it is
#: (`repair` in `scripts/refresh_published_units.py`); locally each rewrite is a revision.
IN_PLACE_META = frozenset({"alignment_repair"})


class Rejected(ValueError):
    pass


class _PreviewRollback(Exception):
    pass


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


#: Fields of a publication record that say where its bytes are stored or how the crop's surroundings
#: are drawn. Reorganising storage rewrites them and no reviewer sees a difference.
_STORAGE = frozenset({"context_image", "context_box", "context_basis"})
_CUT_STORAGE = frozenset({"image_place", "context_image", "context_box", "context_image_place"})


def _publication_key(publication):
    """A publication record's identity: the same before and after its storage fields are rewritten."""
    if not isinstance(publication, dict) or not isinstance(publication.get("character"), dict):
        return _json(publication)
    character = {key: value for key, value in publication["character"].items() if key not in _STORAGE}
    for field in ("cuts", "encodings"):
        if isinstance(character.get(field), list):
            character[field] = [{key: value for key, value in item.items() if key not in _CUT_STORAGE}
                                if isinstance(item, dict) else item for item in character[field]]
    return _json({**publication, "character": character})


def _stored_key(text):
    """The identity of a publication record as an earlier import stored it, whole or already reduced."""
    return _publication_key(json.loads(text))


def _in_place_since(store, conn, target, published):
    """Whether every local event past the `published` revision only rewrote a note the site takes in place.

    Such a pass (a withheld crop released, a duplicate withheld) reaches the site without a new
    revision, so a review saved there against the published one still describes this crop.
    """
    row = conn.execute("SELECT base FROM revision_bases WHERE target_id=?", (target,)).fetchone()
    revision = row["base"] if row else 0
    reached = revision == published
    for event in map(_review, conn.execute("SELECT * FROM events WHERE target_id=? ORDER BY seq", (target,))):
        after = advanced(revision, event)
        if reached and after != revision:
            old, new = event.old if isinstance(event.old, dict) else {}, event.new
            if (event.role != "model" or event.field != "meta" or not isinstance(new, dict)
                    or {k: v for k, v in old.items() if k not in IN_PLACE_META}
                    != {k: v for k, v in new.items() if k not in IN_PLACE_META}):
                return False
        revision = after
        reached = reached or revision == published
    return reached and revision == store._revision(conn, target)


def _snapshot(record):
    evidence = json.loads(record["event"]["evidence"])
    snapshot = evidence["snapshot"]
    if snapshot != record.get("reviewed"):
        raise Rejected("event and exported snapshots disagree")
    return snapshot["character"], evidence


def _same_view(a, b):
    return all(a.get(key) == b.get(key) for key in
               ("id", "label", "box", "image_sha256", "page_id"))


def _answer(evidence, identity, snapshot=None):
    # A batch correction's event names its batch and records only the verdict it saved (#434): the
    # answer is that decision on the crop the snapshot shows, the character its correction wrote.
    if "batch" in evidence and "request" not in evidence:
        if evidence.get("kind") != "character-review":
            raise Rejected("a batch correction is recorded as an inspector review")
        # Since glyph-atlas-v3 a batch correction keeps each crop's own answer, with a line's redrawn box.
        if "answer" in evidence:
            if evidence["answer"].get("id") != identity:
                raise Rejected("batch answer names another occurrence")
            return evidence["answer"]
        shown = (snapshot or {}).get("character", {})
        answer = {"id": identity, "revision": shown.get("revision"), "image_sha256": shown.get("image_sha256"),
                  "verdict": evidence.get("verdict"), "issue": evidence.get("issue")}
        if evidence.get("suggested_character"):
            answer["character"] = evidence["suggested_character"]
        return answer
    # A round's event carries its own answer; one saved before that carried the whole round's request.
    if evidence.get("kind") == "visual-quiz" and "answer" in evidence:
        answer = evidence["answer"]
        if answer.get("id") != identity:
            raise Rejected("round answer names another occurrence")
        return answer
    request = evidence["request"]
    if evidence.get("kind") == "visual-quiz":
        answers = [item for item in request.get("answers", []) if item.get("id") == identity]
        if len(answers) != 1:
            raise Rejected("round does not identify exactly one answer")
        return answers[0]
    return request


def _same_reviewer(event, evidence):
    """Whether the request a review carries was made by the event's actor, as the Worker records one.

    Before accounts the Worker took the actor from the request's `client_id`, so the two are equal.
    Since then it takes the actor from the session, a user id, and the request names no reviewer. A
    request naming any other id disagrees: the export does not show which ids an account holds.
    """
    if "request" not in evidence:
        return True
    client = evidence["request"].get("client_id")
    if client is None:
        return bool(ACCOUNT_ID.fullmatch(event["actor"]))
    return client == event["actor"]


def _step(record, before):
    event = record["event"]
    shown, evidence = _snapshot(record)
    revision = record.get("expected_revision")
    if (type(revision) is not int or revision != before["revision"]
            or shown.get("revision") != revision or not _same_view(shown, before)):
        raise Rejected("remote revision chain or reviewed pixels changed")
    if (event.get("target_type") != "unit" or event.get("field") != "review"
            or event.get("role") != "reviewer" or not event.get("actor")
            or event.get("target_id") != before["id"]):
        raise Rejected("unsupported remote event")
    answer = _answer(evidence, before["id"], evidence.get("snapshot"))
    if (answer.get("revision") != revision or answer.get("image_sha256") != before["image_sha256"]
            or not _same_reviewer(event, evidence)):
        raise Rejected("request provenance disagrees with the reviewed occurrence")
    verdict, issue = answer.get("verdict"), answer.get("issue")
    if verdict != evidence.get("verdict") or issue != evidence.get("issue"):
        raise Rejected("request and saved decision disagree")
    issue = recorded_terms.issue(issue)
    if verdict not in ("match", "wrong") or (evidence.get("kind") == "visual-quiz" and verdict != "wrong"):
        raise Rejected("skipped or implicit round confirmations are not imported")
    if issue not in (None, "character", "merged", "crop", "blank", "removed", "other"):
        raise Rejected("unsupported issue")
    if verdict == "wrong" and not issue:
        raise Rejected("missing issue")
    written = identity_text(answer["character"]) if answer.get("character") else None
    if written and (not is_one_character(written) or verdict != "wrong"):
        raise Rejected("written identity does not match the decision")
    after = {**before, "revision": revision + 1}
    if written:
        after["label"] = written
    if answer.get("box") is not None:
        # A crop the site's reviewer redrew: the review fixes it, and the box is its new geometry,
        # cut from the same pixels the review names (checked above), on the next publication.
        box = answer["box"]
        if (not isinstance(box, dict) or set(box) != {"x", "y", "w", "h"}
                or not all(type(box[key]) is int for key in box) or box["x"] < 0 or box["y"] < 0
                or box["w"] < 2 or box["h"] < 2):
            raise Rejected("redrawn box is malformed")
        # A redrawn box is the crop's fix: on its own, or beside a wrong or joined character.
        beside = verdict == "wrong" and issue in ("character", "merged")
        if not (verdict == "match" and issue in (None, "character") and not written) and not beside:
            raise Rejected("a redrawn box is saved as the crop's fix")
        after["box"] = {key: box[key] for key in ("x", "y", "w", "h")}
        recrop = evidence.get("recrop")
        if recrop is not None and (recrop.get("from") != before["box"] or recrop.get("to") != after["box"]
                                   or recrop.get("pixels") != before["image_sha256"]):
            raise Rejected("the box claim names another crop or other pixels")
    correction = evidence.get("correction", {})
    if (correction.get("unicode") != " ".join(refs.to_code_points(after["label"]))
            or correction.get("box") != after["box"]):
        raise Rejected("saved effective state disagrees with the explicit correction")
    # A bad crop reported beside a wrong or joined character leaves the crop reported for its box, and a
    # batch confirmation leaves a crop reported for its box, a blank or a merge reported (`kept_issue`).
    kept = evidence.get("kept_issue")
    # It stands beside whatever the batch saved for the crop, which leaves it disputed.
    if kept is not None and recorded_terms.issue(kept) not in ("merged", "crop", "blank", "removed", "other"):
        raise Rejected("unsupported kept issue")
    resolved = (verdict == "match" or bool(issue == "character" and written)) and kept is None
    if event.get("new") != ("reviewed" if resolved else "disputed"):
        raise Rejected("review certainty exceeds the saved decision")
    return after


def _append(store, conn, remote, field, value, evidence, event_id, *, role="reviewer", actor=None):
    event = Review(id=event_id, target_type="unit", target_id=remote["target_id"], field=field,
                   new=value, role=role, actor=actor or remote["actor"], evidence=evidence, at=remote["at"])
    state = store._state_for(conn, event)
    change = _change(state, event, guard=False)
    event = change.event.model_copy(update={"id": event_id})
    change.event = event
    conn.execute("""INSERT INTO events(id,target_type,target_id,field,old,new,role,actor,evidence,at,
                    client_id,idempotency_key) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                 (event.id, event.target_type, event.target_id, event.field, _json(event.old), _json(event.new),
                  event.role, event.actor, event.evidence, event.at.isoformat(), event.actor, event_id))
    store._persist(conn, state, change)
    store._advance(conn, event)
    result = store._build_result(conn, event, change, state)
    conn.execute("UPDATE events SET result=? WHERE id=?", (_json(result), event.id))
    store._set_meta(conn, "state_seq", str(store._last_seq(conn)))
    return event.model_dump(mode="json")


def ingest_cloudflare(store, payload: dict, *, apply=False) -> tuple[dict, dict]:
    """Return locally bound feedback plus an import report; previews write nothing.

    A current review needs an unbroken path from the immutable publication snapshot
    or a previous import. Superseded records supply lineage only. Missing undo steps
    and unrelated local changes are conflicts, even when the pixels still match.
    """
    output, groups, report = [], defaultdict(list), []
    for record in payload.get("reviews", []):
        event = record.get("event", {})
        if record.get("origin", "local") != "local" or not str(event.get("id", "")).startswith(("cf:", "v3:")):
            output.append(record)
        else:
            groups[event.get("target_id")].append(record)
    if not groups:
        return payload, {"counts": {}, "items": []}
    try:
        with store._lock, store._connection() as conn, store._transaction(conn):
            conn.execute("""CREATE TABLE IF NOT EXISTS cloudflare_imports(
                remote_id TEXT PRIMARY KEY,target_id TEXT NOT NULL,fingerprint TEXT NOT NULL,
                publication TEXT NOT NULL,remote_revision INTEGER NOT NULL,local_revision INTEGER NOT NULL,
                remote_state TEXT NOT NULL,local_record TEXT NOT NULL)""")
            for target, records in groups.items():
                current = [record for record in records if record.get("current") is True]
                if not current:
                    report.append({"unit_id": target, "status": "not-current"})
                    continue
                item = {"unit_id": target, "event_id": current[-1]["event"]["id"], "status": "rejected"}
                report.append(item)
                conn.execute("SAVEPOINT remote_review")
                try:
                    if len(current) != 1 or len({r["event"]["id"] for r in records}) != len(records):
                        raise Rejected("ambiguous remote history")
                    record = current[0]
                    remote = record["event"]
                    if not all(REMOTE_ID.fullmatch(r["event"]["id"]) for r in records):
                        raise Rejected("invalid remote event identity")
                    source_fingerprint = fingerprint(record)
                    item["event_fingerprint"] = source_fingerprint
                    publication = record.get("publication_snapshot")
                    if not isinstance(publication, dict) or not isinstance(publication.get("character"), dict):
                        raise Rejected("immutable publication snapshot is missing")
                    publication_key = _publication_key(publication)
                    prior = conn.execute("SELECT * FROM cloudflare_imports WHERE remote_id=?", (remote["id"],)).fetchone()
                    if prior:
                        if prior["fingerprint"] != source_fingerprint or _stored_key(prior["publication"]) != publication_key:
                            raise Rejected("remote event ID was reused with different content")
                        bound = json.loads(prior["local_record"])
                        output.append(bound)
                        item.update(status="duplicate", local_event_fingerprint=fingerprint(bound))
                        continue
                    if conn.execute("SELECT 1 FROM events WHERE id=?", (remote["id"],)).fetchone():
                        raise Rejected("remote event ID already exists outside this importer")
                    unit = store._unit_row(conn, target)
                    if unit is None or not unit.active:
                        raise Rejected("local occurrence is absent or retired")
                    previous = conn.execute("SELECT * FROM cloudflare_imports WHERE target_id=? ORDER BY local_revision DESC LIMIT 1",
                                            (target,)).fetchone()
                    # A crop under another publication record since the last import starts its lineage anew
                    # from that record, checked below as a first publication: the store must stand at its
                    # revision and show its pixels, box and label. That holds for a recut the store asked for,
                    # and for the page bundle record glyph-atlas-v3 serves as the baseline of a crop whose
                    # earlier reviews were imported from the old site's export.
                    if previous and _stored_key(previous["publication"]) == publication_key:
                        before = json.loads(previous["remote_state"])
                        if not conn.execute("SELECT 1 FROM events WHERE id=?", (previous["remote_id"],)).fetchone():
                            raise Rejected("the imported journal was reset")
                        events = conn.execute("SELECT * FROM events WHERE target_id=? AND seq>(SELECT seq FROM events WHERE id=?)",
                                              (target, previous["remote_id"])).fetchall()
                        expected = previous["local_revision"]
                        for event in events:
                            expected = advanced(expected, _review(event))
                        if store._revision(conn, target) != expected:
                            raise Rejected("local revision history changed after import")
                        for event in events:
                            evidence = json.loads(event["evidence"] or "{}")
                            if event["role"] != "model" or evidence.get("source_event_id") != previous["remote_id"]:
                                raise Rejected("a later local decision must be preserved")
                    else:
                        before = deepcopy(publication["character"])
                        if type(before.get("revision")) is not int or (
                                store._revision(conn, target) != before["revision"]
                                and not _in_place_since(store, conn, target, before["revision"])):
                            raise Rejected("local revision differs from the published baseline")
                    actual = {"id": unit.id, "label": written_identity(unit),
                              "box": unit.box.model_dump() if unit.box else None, "page_id": unit.page_id,
                              "image_sha256": _source_digest(store, unit)}
                    if not actual["image_sha256"] or not _same_view(actual, before):
                        raise Rejected("local pixels, geometry, or identity changed")
                    # The chain is the reviews under the current one's publication: a crop put back, or published
                    # again, starts another, whose revisions may repeat the earlier one's.
                    chain = sorted((r for r in records if type(r.get("expected_revision")) is int
                                    and r["expected_revision"] >= before["revision"]
                                    and _publication_key(r.get("publication_snapshot")) == publication_key), key=lambda r: r["expected_revision"])
                    if not chain or chain[-1]["event"]["id"] != remote["id"]:
                        raise Rejected("current review has no complete remote lineage")
                    for link in chain:
                        # Each time the site took the crop back to unreviewed before this review is a
                        # revision that changed nothing else.
                        reopened = link.get("reopened", 0)
                        if type(reopened) is not int or reopened < 0:
                            raise Rejected("malformed count of reopened revisions")
                        # The publication the chain starts from may already count some of them.
                        if link is chain[0]:
                            reopened = min(reopened, link["expected_revision"] - before["revision"])
                        before = _step(link, {**before, "revision": before["revision"] + reopened})
                    if record.get("current_revision") != before["revision"]:
                        raise Rejected("the exported current revision is not the reviewed revision")
                    evidence = json.loads(remote["evidence"])
                    evidence["cloudflare_import"] = {"policy": POLICY, "publication": payload.get("publication"),
                        "remote_fingerprint": source_fingerprint, "remote_event": deepcopy(remote),
                        "remote_chain": [deepcopy(r["event"]) for r in chain], "publication_snapshot": publication}
                    # A hosted review names its identity explicitly. Do not run the normalizer's
                    # legacy identity inference on it.
                    evidence["layer"] = "review"
                    answer = _answer(evidence, target, evidence.get("snapshot"))
                    if evidence.get("kind") != "visual-quiz" and answer.get("character"):
                        answer["character"] = identity_text(answer["character"])
                    # A joined-text choice and an identity edit can coexist. Keep
                    # the explicit sequence available to the split assessor even
                    # though the identity has higher proposal precedence.
                    selected = answer.get("correction")
                    if evidence.get("issue") == "merged" and isinstance(selected, str) and character_count(selected) >= 2:
                        evidence["suggestions"] = [{"text": selected.strip(), "selected": True}]
                    encoded = _json(evidence)
                    values = {}
                    if before["label"] != actual["label"]:
                        values["unicode"] = " ".join(refs.to_code_points(before["label"]))
                        script = script_of_identity(before["label"])
                        if script != "unknown":
                            values["script"] = script
                    if before["box"] != actual["box"]:
                        page = store.page(unit.page_id) if unit.page_id else None
                        box = before["box"]
                        if (not page or box["x"] + box["w"] > page.width or box["y"] + box["h"] > page.height):
                            raise Rejected("redrawn box leaves the page")
                        values = {"box": box, **values}
                    for field, value in values.items():
                        if field == "box" or getattr(unit, field) != value:
                            _append(store, conn, remote, field, value, encoded, remote["id"] + ":" + field)
                    if before["box"] != publication["character"]["box"]:
                        # The site still shows the cut from the published box, at the revision the chain
                        # reached; the next publication cuts the crop from the redrawn box and must go past
                        # that revision. Every import while the cut waits moves it past the site again.
                        recut = {"box": before["box"], "published_revision": before["revision"],
                                 "crop_version": crop_version(unit.id, actual["image_sha256"], before["box"])}
                        _append(store, conn, remote, RECUT, recut,
                                _json({"policy": POLICY, "source_event_id": remote["id"]}),
                                remote["id"] + ":" + RECUT, role="model", actor=POLICY)
                    local_event = _append(store, conn, remote, "review", remote["new"], encoded, remote["id"])
                    merged_from = []
                    for link in chain:
                        link_ev = json.loads(link["event"]["evidence"])
                        if isinstance(link_ev.get("merged_from"), list):
                            merged_from.extend(link_ev["merged_from"])
                    for absorbed_id in dict.fromkeys(merged_from):
                        if not isinstance(absorbed_id, str) or not absorbed_id or absorbed_id == target:
                            continue
                        absorbed = store._unit_row(conn, absorbed_id)
                        if absorbed is not None and absorbed.active and absorbed.page_id == unit.page_id:
                            store._insert_unit(conn, absorbed.model_copy(update={"active": False, "merged_into": target}))
                    revision = store._revision(conn, target)
                    bound = {**deepcopy(record), "event": local_event, "current_revision": revision}
                    conn.execute("INSERT INTO cloudflare_imports VALUES(?,?,?,?,?,?,?,?)",
                                 (remote["id"], target, source_fingerprint, publication_key, before["revision"], revision,
                                  _json(before), _json(bound)))
                    if apply:
                        output.append(bound)
                    item.update(status="imported" if apply else "ready", local_event_fingerprint=fingerprint(bound))
                except (Rejected, KeyError, TypeError, ValueError) as error:
                    conn.execute("ROLLBACK TO remote_review")
                    item["reason"] = str(error) if isinstance(error, Rejected) else "invalid remote review structure"
                finally:
                    conn.execute("RELEASE remote_review")
            if not apply:
                raise _PreviewRollback()
    except _PreviewRollback:
        pass
    return {**payload, "reviews": output}, {"counts": dict(Counter(item["status"] for item in report)), "items": report}


#: The columns of a claim the site and this store must agree on for one id.
_CLAIM_COLUMNS = ("subject", "predicate", "scope", "slot", "object", "value", "alternative_set", "tier", "asserted_by",
                  "asserted_at", "confidence", "confidence_scheme", "method", "run", "legacy")
_ACTION_COLUMNS = ("assertion", "action", "actor", "at", "reason")


def merge_review_pages(pages: list[dict]) -> dict:
    """The pages of `/atlas/reviews`, read one after another (each `next` as the following `after`), as one export."""
    first = pages[0] if pages else {}
    return {"version": first.get("version", 1), "kind": first.get("kind", "atlas-character-reviews"),
            "reviews": [row for page in pages for row in page.get("reviews", [])], "publication": first.get("publication")}


def merge_ledger_pages(pages: list[dict]) -> dict:
    """The pages of `/atlas/ledger`, read one after another, as one payload."""
    return {"kind": "atlas-ledger", "assertions": [row for page in pages for row in page.get("assertions", [])],
            "actions": [row for page in pages for row in page.get("actions", [])]}


def ingest_ledger(store, payload: dict, *, apply=False) -> dict:
    """Copy the site's ledger rows about this dataset's crops into the store; previews write nothing.

    A claim names the evidence version it was made on, so it is copied as it stands whatever the
    local crop looks like now: the local resolution treats a claim on another version as not standing,
    as the site does. A row already here under its id is a duplicate when it agrees and is rejected when
    it does not. Rows about crops this dataset does not hold, and actions on claims it does not hold,
    are left to the store that does. The slots that gained rows are resolved again.
    """
    from . import ledger

    report = []
    try:
        with store._lock, store._connection() as conn, store._transaction(conn):
            subjects = set()
            for row in payload.get("assertions", []):
                item = {"id": row.get("id"), "kind": "claim", "status": "rejected"}
                report.append(item)
                # A claim lands whole or not at all: its evidence and premises with it.
                conn.execute("SAVEPOINT remote_claim")
                try:
                    if not REMOTE_ID.fullmatch(str(row.get("id", ""))):
                        raise Rejected("a claim id this importer did not make")
                    prior = ledger.assertion(conn, row["id"])
                    if prior is not None:
                        if any(prior[c] != row.get(c) for c in _CLAIM_COLUMNS):
                            raise Rejected("remote claim ID was reused with different content")
                        item["status"] = "duplicate"
                        continue
                    if store._unit_row(conn, row["subject"]) is None:
                        item["status"] = "elsewhere"
                        continue
                    conn.execute(f"INSERT INTO assertions(id,submission,{','.join(_CLAIM_COLUMNS)}) "
                                 f"VALUES(?,?,{','.join('?' * len(_CLAIM_COLUMNS))})",
                                 (row["id"], row.get("submission"), *(row.get(c) for c in _CLAIM_COLUMNS)))
                    for support in row.get("evidence", []):
                        conn.execute("INSERT INTO assertion_evidence(assertion,kind,ref,locator) VALUES(?,?,?,?)",
                                     (row["id"], support["kind"], support["ref"], support.get("locator")))
                    for premise in row.get("premises", []):
                        conn.execute("INSERT INTO assertion_premises(assertion,premise,role) VALUES(?,?,?)",
                                     (row["id"], premise["premise"], premise.get("role", "premise")))
                    subjects.add(row["subject"])
                    item["status"] = "imported" if apply else "ready"
                except Rejected as error:
                    conn.execute("ROLLBACK TO remote_claim")
                    item["reason"] = str(error)
                except (KeyError, TypeError, ValueError, sqlite3.IntegrityError):
                    conn.execute("ROLLBACK TO remote_claim")
                    item["reason"] = "invalid remote claim structure"
                finally:
                    conn.execute("RELEASE remote_claim")
            for row in payload.get("actions", []):
                item = {"id": row.get("id"), "kind": "action", "status": "rejected"}
                report.append(item)
                try:
                    if not REMOTE_ID.fullmatch(str(row.get("id", ""))):
                        raise Rejected("an action id this importer did not make")
                    prior = conn.execute(f"SELECT {','.join(_ACTION_COLUMNS)} FROM assertion_actions WHERE id=?",
                                         (row["id"],)).fetchone()
                    if prior is not None:
                        if tuple(prior) != tuple(row.get(c) for c in _ACTION_COLUMNS):
                            raise Rejected("remote action ID was reused with different content")
                        item["status"] = "duplicate"
                        continue
                    target = ledger.assertion(conn, row["assertion"])
                    if target is None:
                        item["status"] = "elsewhere"
                        continue
                    conn.execute(f"INSERT INTO assertion_actions(id,submission,{','.join(_ACTION_COLUMNS)}) "
                                 f"VALUES(?,?,{','.join('?' * len(_ACTION_COLUMNS))})",
                                 (row["id"], row.get("submission"), *(row.get(c) for c in _ACTION_COLUMNS)))
                    subjects.add(target["subject"])
                    item["status"] = "imported" if apply else "ready"
                except Rejected as error:
                    item["reason"] = str(error)
                except (KeyError, TypeError, ValueError, sqlite3.IntegrityError):
                    item["reason"] = "invalid remote action structure"

            def version_of(subject):
                unit = store._unit_row(conn, subject)
                return evidence.crop_version(unit.id, _source_digest(store, unit), unit.box) if unit and unit.active else None

            ledger.resolve(conn, ledger.slots(conn, subjects), version_of)
            if not apply:
                raise _PreviewRollback()
    except _PreviewRollback:
        pass
    return {"counts": dict(Counter(f"{item['kind']}:{item['status']}" for item in report)), "items": report}


def bind_remote_outcomes(result: dict, imports: dict) -> None:
    """Bind completed local refinement to original remote receipts without changing the journal."""
    originals = {item["event_id"]: item for item in imports["items"]
                 if item["status"] in ("imported", "duplicate")}
    for item in result.get("items", []):
        source = originals.get(item.get("event_id"))
        if source and item.get("event_fingerprint") == source.get("local_event_fingerprint"):
            item["local_event_fingerprint"] = item["event_fingerprint"]
            item["event_fingerprint"] = source["event_fingerprint"]
