"""The form a crop is written in, as the 字形 picker sets it (docs/design/form-model.md).

What a reviewer picks or types names a representation (`glyph_atlas.representation`) and that value's
broad form. The first choice of a value creates the form, together with the reviewer's claim that
the representation names it; the crop then gets a `has_form` claim on the evidence version the reviewer
saw. Clearing retracts the reviewer's own claim. The Worker's `cropForms.ts` does the same.

Every function runs inside its caller's transaction on the caller's connection.
"""

from __future__ import annotations

import json
import sqlite3
from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from typing import Any
import unicodedata
import uuid

from .. import custom_parts, refs, representation
from ..structures import Structure
from . import ledger
from .ledger import Claim, LedgerError

METHOD = "form-picker"
#: The statuses of a slot whose claim holds.
FILED = ("asserted", "accepted", "adjudicated")
#: The state values `built_as` takes when the grapheme is known but the structure cannot be determined.
STRUCTURE_STATES = frozenset(ledger.PREDICATES["built_as"].get("values", ()))


def ensure_structure(conn: sqlite3.Connection, structure: Structure, *, actor: str, at: str) -> str:
    """Write a structure's row if it is new and return its id.

    The id is derived from the canonical text, the scheme and the policy, so two reviewers who derive
    the same structure name one row. Rows are immutable; a policy change makes a new id.
    """
    conn.execute(
        "INSERT OR IGNORE INTO structures(id,label,scheme,version,policy,created_by,created_at) "
        "VALUES(?,?,?,?,?,?,?)",
        (structure.id, structure.label, structure.scheme, structure.version, structure.policy, actor, at),
    )
    return structure.id


def legacy_structure(conn: sqlite3.Connection, label: str, canonical_id: str | None = None,
                     extra: Iterable[str] = ()) -> Structure | None:
    """The `custom-ids` row a reader-written label made before the canonical structure took over its
    identity, when no row of the canonical id stands yet. Looked up by primary key."""
    from .. import structures

    labels = list(dict.fromkeys(
        candidate
        for text in (label, *extra) if text
        for candidate in (text, custom_parts.normalise_tokens(text))
    ))
    legacy_ids = [
        ident for ident in (
            structures._identity(text, scheme=structures.CUSTOM_SCHEME, policy=structures.CUSTOM_POLICY)
            for text in labels
        ) if ident != canonical_id
    ]
    query_ids = [canonical_id, *legacy_ids] if canonical_id else legacy_ids
    if not query_ids:
        return None
    placeholders = ",".join("?" for _ in query_ids)
    rows = {
        row["id"]: row["label"]
        for row in conn.execute(f"SELECT id,label FROM structures WHERE id IN ({placeholders})", query_ids).fetchall()
    }
    if canonical_id and canonical_id in rows:
        return None
    for ident in legacy_ids:
        if ident in rows:
            stored = rows[ident]
            return Structure(id=ident, label=stored, tree=stored, scheme=structures.CUSTOM_SCHEME,
                             version=structures.CUSTOM_VERSION, policy=structures.CUSTOM_POLICY)
    return None


def _canonical_form(named: representation.Representation) -> representation.Representation:
    """Canonicalize an IDS form that unambiguously spells an encoded character using only primary
    component descriptions (preserving distinct regional shapes and IVS forms)."""
    from .. import structures

    if named.scheme != "ids":
        return named
    encoded = structures.encoded_for_ids(named.value)
    return representation.Representation("unicode", encoded) if encoded else named


def ensure_form(conn: sqlite3.Connection, named: representation.Representation, *, key: str, actor: str, at: str,
                prefix: str = "lc", mint: Callable[[], str] | None = None) -> str:
    """The id of the broad form `named` is the encoded name of, created with its naming claim the first time."""
    form = representation.anchored_form(named)
    conn.execute("INSERT OR IGNORE INTO representations(id,scheme,value,namespace,version) VALUES(?,?,?,?,?)",
                 (named.id, named.scheme, named.value, named.namespace, named.version))
    if conn.execute("SELECT 1 FROM forms WHERE id=?", (form,)).fetchone() is None:
        conn.execute("INSERT INTO forms(id,anchor,created_by,created_at) VALUES(?,?,?,?)", (form, named.id, actor, at))
        ledger.write_claims(conn, key=f"{key}/represented_by", actor=actor, request={"form": form, "representation": named.id},
                            subject=form, predicate="represented_by", claims=[Claim(object=named.id)], tier="observed",
                            method=METHOD, objects={named.id: "representation"}, prefix=prefix, at=at, mint=mint)
    return form


def set_form(conn: sqlite3.Connection, *, key: str, actor: str, request: Mapping[str, Any], crop: str, crop_version: str,
             form: str | None, at: str | None = None, prefix: str = "lc", legacy: str | None = None,
             method: str = METHOD, version_of: Callable[[str], str | None] | None = None,
             mint: Callable[[], str] | None = None) -> dict:
    """Set (or with `form` None, clear) `actor`'s form for one crop, and return the submission.

    `crop_version` is the evidence version the reviewer saw, which the caller has checked is the crop's
    current one. The response names in `replaced` the value of the actor's own claim the save took
    back, or None. A repeat of `key` with the same request answers with the first response.
    """
    signature = ledger.canonical(request)
    saved = ledger.previous(conn, key, signature)
    if saved is not None:
        return saved
    at = at or ledger.now()
    own = conn.execute(
        "SELECT a.id, r.value FROM assertions a LEFT JOIN forms f ON f.id=a.object LEFT JOIN representations r ON r.id=f.anchor "
        "WHERE a.subject=? AND a.predicate='has_form' AND a.scope='' AND a.slot='' AND a.asserted_by=? "
        "AND NOT EXISTS (SELECT 1 FROM assertion_actions x WHERE x.assertion=a.id AND x.action='retract') "
        "ORDER BY a.rowid DESC LIMIT 1", (crop, actor)).fetchone()
    if form is None:
        if own is None:
            raise LedgerError(409, "You have no form on this crop to clear.")
        ledger.act(conn, key=f"{key}/retract", actor=actor, request={"target": own[0], "action": "retract"}, target=own[0],
                   action="retract", reason="cleared", version_of=version_of or (lambda unit: crop_version if unit == crop else None),
                   prefix=prefix, at=at, mint=mint)
    else:
        try:
            named = _canonical_form(representation.typed(form))
        except ValueError as error:
            raise LedgerError(422, str(error)) from error
        chosen = ensure_form(conn, named, key=key, actor=actor, at=at, prefix=prefix, mint=mint)
        ledger.write_claims(conn, key=f"{key}/has_form", actor=actor, request={"crop": crop, "form": chosen}, subject=crop,
                            predicate="has_form", claims=[Claim(object=chosen)], crop_version=crop_version,
                            method=method, legacy=legacy, objects={chosen: "form"}, prefix=prefix, at=at, mint=mint)
    response = {"submission": key, "subject": crop, "replaced": own[1] if own else None}
    conn.execute("INSERT INTO ledger_submissions(id,actor,request,response,at) VALUES(?,?,?,?,?)",
                 (key, actor, signature, ledger.canonical(response), at))
    return response


def set_crop_structure(conn: sqlite3.Connection, *, key: str, actor: str, request: Mapping[str, Any], crop: str, crop_version: str,
                       char: str | None = None, of: str | None = None, head: bool = False, structure: str | None = None,
                       label: str | None = None, state: str | None = None,
                       at: str | None = None, prefix: str = "lc", mint: Callable[[], str] | None = None) -> dict:
    """Say what structure one crop is built as where no recorded form names its shape, or `state='unresolved'`
    when the structure itself is unknown, or with none named take back the reader's own claim. The reader's
    own form on the crop is taken back by the same save, and a form chosen later leaves the structure. The
    Worker's `setCropStructure` does the same."""
    signature = ledger.canonical(request)
    saved = ledger.previous(conn, key, signature)
    if saved is not None:
        return saved
    at = at or ledger.now()

    def own_of(predicate: str) -> list[sqlite3.Row]:
        return conn.execute(
            "SELECT a.id,a.object,a.value,r.value AS text FROM assertions a LEFT JOIN forms f ON f.id=a.object LEFT JOIN representations r ON r.id=f.anchor "
            "WHERE a.subject=? AND a.predicate=? AND a.scope='' AND a.slot='' AND a.asserted_by=? "
            "AND NOT EXISTS (SELECT 1 FROM assertion_actions x WHERE x.assertion=a.id AND x.action='retract') "
            "ORDER BY a.rowid DESC", (crop, predicate, actor)).fetchall()

    def take_back(target: str, part: str, reason: str) -> None:
        ledger.act(conn, key=f"{key}/{part}", actor=actor, request={"target": target, "action": "retract"}, target=target, action="retract",
                   reason=reason, version_of=lambda unit: crop_version if unit == crop else None, prefix=prefix, at=at, mint=mint)

    if state is not None:
        if state not in STRUCTURE_STATES:
            raise LedgerError(422, f"{state!r} is not a value of built_as.")
        if char is not None or structure is not None or label is not None:
            raise LedgerError(422, "Name a structure or a state, not both.")

    own, forms = next(iter(own_of("built_as")), None), own_of("has_form")
    clear = char is None and structure is None and label is None and state is None
    if clear:
        if own is None:
            raise LedgerError(409, "You have no structure on this crop to clear.")
        take_back(own["id"], "retract", "cleared")
    elif state is not None:
        ledger.write_claims(conn, key=f"{key}/claim", actor=actor, request=request, subject=crop, predicate="built_as",
                            claims=[Claim(value=state)], crop_version=crop_version, method=METHOD,
                            prefix=prefix, at=at, mint=mint)
        for i, form in enumerate(forms):
            take_back(form["id"], f"form/{i}", "replaced")
    else:
        named, derived = _named_structure(conn, {"char": char, "of": of, "head": head, "structure": structure, "label": label}, known=True)
        if derived is not None:
            ensure_structure(conn, derived, actor=actor, at=at)
        ledger.write_claims(conn, key=f"{key}/claim", actor=actor, request=request, subject=crop, predicate="built_as",
                            claims=[Claim(object=named)], objects={named: "structure"}, crop_version=crop_version, method=METHOD,
                            prefix=prefix, at=at, mint=mint)
        for i, form in enumerate(forms):
            take_back(form["id"], f"form/{i}", "replaced")
    prev = None if own is None else (own["object"] if own["object"] is not None else json.loads(own["value"]) if own["value"] is not None else None)
    response = {"submission": key, "subject": crop, "replaced": prev,
                "form": forms[0]["text"] if forms and not clear else None}
    conn.execute("INSERT INTO ledger_submissions(id,actor,request,response,at) VALUES(?,?,?,?,?)",
                 (key, actor, signature, ledger.canonical(response), at))
    return response


def built_as(conn: sqlite3.Connection, crop: str, version: str | None) -> dict | None:
    """The structures or states a crop is said to be built as on this version, each with its label and who
    says so; each competing one's while people disagree."""
    found = conn.execute(f"SELECT {','.join(ledger.COLUMNS)} FROM current_claims WHERE subject=? AND predicate='built_as' AND scope='' AND slot=''",
                         (crop,)).fetchone()
    row = ledger.current_row(found) if found is not None else None
    if row is None or row["crop_version"] != version:
        return None
    standing = [claim for claim in row["claims"] if (claim["standing"] if row["status"] == "disputed"
                else any(member["assertion"] in row["supporting"] for member in claim["members"]))]
    vals = _values(row)
    ids = list(dict.fromkeys(value["object"] for value in vals if value.get("object")))
    states = list(dict.fromkeys(value["value"] for value in vals if not value.get("object") and isinstance(value.get("value"), str)))
    labels = dict(conn.execute("SELECT id,label FROM structures WHERE id IN (SELECT value FROM json_each(?))", (json.dumps(ids),)).fetchall()) if ids else {}
    entries = [
        {"structure": one, "label": labels.get(one, ""),
         "by": list(dict.fromkeys(claim["asserted_by"] for claim in standing
                                  if any(member.get("object") == one for member in claim["members"])))}
        for one in ids
    ] + [
        {"state": st,
         "by": list(dict.fromkeys(claim["asserted_by"] for claim in standing
                                  if any(not member.get("object") and member.get("value") == st for member in claim["members"])))}
        for st in states
    ]
    return {"status": row["status"], "by": list(dict.fromkeys(claim["asserted_by"] for claim in standing)),
            "values": entries}


def head_of(grapheme: str) -> str:
    """The grapheme a new claim names: the head its key is filed under, so a claim kept under a key that
    has joined another family is the head's. No such character where the site does not hold it."""
    head = refs.grapheme(grapheme)
    if head is None and grapheme not in refs.graphemes():
        raise LedgerError(422, "No such character.")
    return head or grapheme


def written_for(conn: sqlite3.Connection, form: str) -> list[dict]:
    """The graphemes a form is written for, each with who says so now: one row each. A slot people
    disagree on holds no grapheme until it is adjudicated."""
    rows = conn.execute("SELECT object,status,members,claims FROM current_claims "
                        "WHERE subject=? AND predicate='written_for' AND scope=''", (form,)).fetchall()
    found = []
    for row in rows:
        if row["status"] not in FILED:
            continue
        by = sorted({claim["asserted_by"] for claim in json.loads(row["claims"]) if claim["standing"]})
        for grapheme in sorted({member["object"] for member in json.loads(row["members"]) if member.get("object")}):
            found.append({"grapheme": grapheme, "char": refs.from_code_points(grapheme.split()), "by": by})
    return found


def finer_form_crops(conn: sqlite3.Connection, boxes: Mapping[str, str | None],
                     char_of: Mapping[str, str] | None = None) -> set[str]:
    """The crop ids in `boxes` that currently carry a distinct finer `ids`/`ivs` form (excluding
    IDS descriptions that unambiguously spell the crop's own encoded character)."""
    from .. import structures

    if not boxes:
        return set()
    rows = conn.execute(
        "SELECT c.subject,c.crop_version,r.scheme,r.value FROM current_claims c "
        "JOIN forms f ON f.id=c.object JOIN representations r ON r.id=f.anchor "
        "WHERE c.subject IN (SELECT value FROM json_each(?)) AND c.predicate='has_form' AND c.scope='' AND c.slot='' "
        "AND r.scheme IN ('ids','ivs') AND c.status IN ('asserted','accepted','adjudicated')",
        (json.dumps(list(boxes)),)).fetchall()
    out: set[str] = set()
    for row in rows:
        subject = row["subject"]
        box = boxes.get(subject)
        if box is None or not (row["crop_version"] or "").endswith("@" + box):
            continue
        if row["scheme"] == "ids":
            encoded = structures.encoded_for_ids(row["value"])
            if encoded and (char_of is None or char_of.get(subject) == encoded):
                continue
        out.add(subject)
    return out


def carried_forms(conn: sqlite3.Connection, boxes: Mapping[str, str | None]) -> list[dict]:
    """The described forms and registered figures these crops are claimed to have, the most used first.

    A form a reviewer writes as an IDS, or a registered figure written as a variation sequence (突󠄃),
    has no character of its own, so no card row holds it; it is one of the 字体 of the grapheme whose
    crops carry it. `boxes` gives each crop's box as its evidence version writes it (`evidence.box_text`):
    a claim made on another box does not hold."""
    from .. import structures

    rows = conn.execute(
        "SELECT c.subject,c.crop_version,c.object AS form,r.scheme,r.value FROM current_claims c "
        "JOIN forms f ON f.id=c.object JOIN representations r ON r.id=f.anchor "
        "WHERE c.subject IN (SELECT value FROM json_each(?)) AND c.predicate='has_form' AND c.scope='' AND c.slot='' "
        "AND r.scheme IN ('ids','ivs') AND c.status IN ('asserted','accepted','adjudicated')",
        (json.dumps(list(boxes)),)).fetchall()
    held = [row for row in rows if (box := boxes[row["subject"]]) is not None
            and (row["crop_version"] or "").endswith("@" + box)
            and not (row["scheme"] == "ids" and structures.encoded_for_ids(row["value"]))]
    counts = Counter(row["form"] for row in held)
    found = {row["form"]: {"char": row["value"], "code_point": None, "form": row["form"], "scheme": row["scheme"],
                           "count": counts[row["form"]], "corpus_count": 0} for row in held}
    return sorted(found.values(), key=lambda form: (-form["count"], form["char"]))


def set_written_for(conn: sqlite3.Connection, *, key: str, actor: str, request: Mapping[str, Any], form: str, grapheme: str,
                    remove: bool = False, at: str | None = None, prefix: str = "lc",
                    mint: Callable[[], str] | None = None) -> dict:
    """Say that a form is written for a grapheme (`remove` false), or take back the reader's own claim.

    A form can be written for several graphemes; each is a claim of its own, and removing one leaves the
    others. A retry answers with the first response. The claim is not about a crop, so it names no
    evidence version and no recut can take it back.
    """
    signature = ledger.canonical(request)
    saved = ledger.previous(conn, key, signature)
    if saved is not None:
        return saved
    at = at or ledger.now()
    if conn.execute("SELECT 1 FROM forms WHERE id=?", (form,)).fetchone() is None:
        raise LedgerError(404, "No such form.")

    def own_of(key: str) -> sqlite3.Row | None:
        return conn.execute(
            "SELECT a.id FROM assertions a WHERE a.subject=? AND a.predicate='written_for' AND a.scope='' AND a.slot=? "
            "AND a.asserted_by=? AND NOT EXISTS (SELECT 1 FROM assertion_actions x WHERE x.assertion=a.id AND x.action='retract') "
            "ORDER BY a.rowid DESC LIMIT 1", (form, key, actor)).fetchone()

    if remove:
        # A claim is taken back by the key it was recorded under, or by one that key heads.
        grapheme = grapheme if own_of(grapheme) else refs.grapheme(grapheme) or grapheme
    else:
        grapheme = head_of(grapheme)
    own = own_of(grapheme)
    linked = any(value["grapheme"] == grapheme for value in written_for(conn, form))
    if remove and own is None:
        raise LedgerError(409, f"You have not said this form writes {refs.from_code_points(grapheme.split())}.")
    # A claim already standing is not made again; a picker that lost the answer is told what holds.
    if not remove and own is not None and linked:
        response = {"submission": key, "subject": form}
        conn.execute("INSERT OR IGNORE INTO ledger_submissions(id,actor,request,response,at) VALUES(?,?,?,?,?)",
                     (key, actor, signature, ledger.canonical(response), at))
        return response
    if own is not None:
        ledger.act(conn, key=f"{key}/retract", actor=actor, request={"target": own[0], "action": "retract"}, target=own[0],
                   action="retract", reason="cleared" if remove else "replaced", version_of=lambda _unit: None,
                   prefix=prefix, at=at, mint=mint)
    if not remove:
        ledger.write_claims(conn, key=key, actor=actor, request=request, subject=form, predicate="written_for",
                            claims=[Claim(object=grapheme)], objects={grapheme: "grapheme"}, method=METHOD,
                            prefix=prefix, at=at, mint=mint)
        return {"submission": key, "subject": form}
    # The retraction is its own submission; this one answers the request and names the form.
    response = {"submission": key, "subject": form}
    conn.execute("INSERT INTO ledger_submissions(id,actor,request,response,at) VALUES(?,?,?,?,?)",
                 (key, actor, signature, ledger.canonical(response), at))
    return response


def structures_of(conn: sqlite3.Connection, form: str) -> list[dict]:
    """The structures a form is filed under, each with its label and who says so now."""
    rows = conn.execute("SELECT c.object,c.status,c.claims,s.label FROM current_claims c LEFT JOIN structures s ON s.id=c.object "
                        "WHERE c.subject=? AND c.predicate='has_structure' AND c.scope='' ORDER BY c.object", (form,)).fetchall()
    return [{"structure": row["object"], "label": row["label"] or "",
             "by": sorted({claim["asserted_by"] for claim in json.loads(row["claims"]) if claim["standing"]})}
            for row in rows if row["status"] in FILED and row["object"]]


def claimed_structures(conn: sqlite3.Connection, names: Iterable[str]) -> dict[str, list[dict]]:
    """The 構形 readers filed each of these written values under, each with who says so now: first the
    one most readers name, the lowest id among equals. A value nobody filed is not in the answer."""
    found: dict[str, list[dict]] = {}
    for name in names:
        try:
            form = representation.anchored_form(_canonical_form(representation.typed(name)))
        except ValueError:
            continue
        filed = sorted(structures_of(conn, form), key=lambda value: (-len(value["by"]), value["structure"]))
        if filed:
            found[name] = [{"id": value["structure"], "label": value["label"], "by": value["by"]} for value in filed]
    return found


def _named_structure(conn: sqlite3.Connection, named: Mapping[str, Any], *, known: bool) -> tuple[str, Structure | None]:
    """The structure a write names, by `char` (a character or description, derived here; with `of`, a
    regional shape of that character, which has its structure; with `head`, the structure that one
    stands under as a layout of it) or by `structure`, the id of one a
    claim has named before, which `known` requires to have its row. Answers its id, and the structure
    itself when it was derived."""
    from .. import structures

    if named.get("structure") is not None:
        if known and conn.execute("SELECT 1 FROM structures WHERE id=?", (named["structure"],)).fetchone() is None:
            raise LedgerError(422, "No claim has named this structure.")
        return named["structure"], None
    if named.get("label") is not None:
        try:
            derived = structures.custom(named["label"])
        except ValueError as error:
            raise LedgerError(422, str(error)) from error
        cleaned = structures.SELECTORS.sub("", unicodedata.normalize("NFC", named["label"].strip()))
        raw_label = representation.typed(cleaned).value
        legacy = legacy_structure(conn, derived.label, derived.id if derived.scheme == structures.SCHEME else None, (raw_label,))
        if legacy is not None:
            return legacy.id, legacy
        return derived.id, derived
    char = named.get("char")
    if not char or representation.written(char) != [char]:
        raise LedgerError(422, "Name one character or description.")
    try:
        derived = structures.for_shape(char, named["of"]) if named.get("of") else structures.for_name(char)
    except ValueError as error:
        raise LedgerError(422, str(error)) from error
    if derived is None:
        raise LedgerError(422, f"No structure is known for {char}.")
    if named.get("head"):
        derived = structures.whole(derived)
        if derived is None:
            raise LedgerError(422, f"{char} is no layout of another structure.")
    return derived.id, derived


def set_structure(conn: sqlite3.Connection, *, key: str, actor: str, request: Mapping[str, Any], form: str,
                  char: str | None = None, of: str | None = None, head: bool = False, structure: str | None = None,
                  label: str | None = None, remove: bool = False,
                  replace: bool = False,
                  at: str | None = None, prefix: str = "lc", mint: Callable[[], str] | None = None) -> dict:
    """File a form under the structure of a character or a description, or take back the reader's own claim.

    The form is named by its id or by its written value; a value nobody has chosen yet gets its form
    here. The structure is named by `char`, or by `structure`, the id of one a claim has named before.
    With `replace` the reader's claims of the form's other structures are taken back in the same save,
    so the form moves. The response lists in `replaced` the structures of the claims taken back. The
    Worker's `setStructure` does the same, deriving a written description where its shard has none.
    """
    signature = ledger.canonical(request)
    saved = ledger.previous(conn, key, signature)
    if saved is not None:
        return saved
    at = at or ledger.now()
    named = None
    if not form.startswith("fm:"):
        try:
            named = _canonical_form(representation.typed(form))
        except ValueError as error:
            raise LedgerError(422, str(error)) from error
        form = representation.anchored_form(named)
    exists = conn.execute("SELECT 1 FROM forms WHERE id=?", (form,)).fetchone() is not None
    if not exists and named is None:
        raise LedgerError(404, "No such form.")
    structure, derived = _named_structure(conn, {"char": char, "of": of, "head": head, "structure": structure, "label": label}, known=not remove)
    mine = conn.execute(
        "SELECT a.id,a.slot FROM assertions a WHERE a.subject=? AND a.predicate='has_structure' AND a.scope='' AND a.asserted_by=? "
        "AND NOT EXISTS (SELECT 1 FROM assertion_actions x WHERE x.assertion=a.id AND x.action='retract') "
        "ORDER BY a.rowid DESC", (form, actor)).fetchall()
    live = conn.execute(
        "SELECT a.id,a.slot FROM assertions a WHERE a.subject=? AND a.predicate='has_structure' AND a.scope='' "
        "AND NOT EXISTS (SELECT 1 FROM assertion_actions x WHERE x.assertion=a.id AND x.action='retract') "
        "ORDER BY a.rowid DESC", (form,)).fetchall() if replace and not remove else []
    own = next((row for row in mine if row["slot"] == structure), None)
    others = [row for row in live if row["slot"] != structure] if replace and not remove else []
    held = any(value["structure"] == structure for value in structures_of(conn, form))
    if remove and own is None:
        raise LedgerError(409, "You have not said this form has this structure.")
    again = own is not None and not (held and not remove)
    if others:
        for claim in others:
            identity = (mint or (lambda: f"{prefix}:{uuid.uuid4()}"))()
            conn.execute("INSERT INTO assertion_actions(id,submission,assertion,action,actor,at,reason) VALUES(?,?,?,?,?,?,?)",
                         (identity, f"{key}/retract", claim["id"], "retract", actor, at, "replaced"))
        ledger.resolve(conn, [(form, "has_structure", "", slot) for slot in sorted({row["slot"] for row in others})],
                       lambda _unit: None)
    if again:
        ledger.act(conn, key=f"{key}/retract/own", actor=actor, request={"target": own["id"], "action": "retract"},
                   target=own["id"], action="retract", reason="cleared" if remove else "replaced",
                   version_of=lambda _unit: None, prefix=prefix, at=at, mint=mint)
    if not remove and (own is None or again):
        if named is not None:
            ensure_form(conn, named, key=key, actor=actor, at=at, prefix=prefix, mint=mint)
        if derived is not None:
            ensure_structure(conn, derived, actor=actor, at=at)
        ledger.write_claims(conn, key=f"{key}/claim", actor=actor, request=request, subject=form, predicate="has_structure",
                            claims=[Claim(object=structure)], objects={structure: "structure"}, method=METHOD,
                            prefix=prefix, at=at, mint=mint)
    response = {"submission": key, "subject": form,
                "replaced": [structure] if remove else sorted({row["slot"] for row in others})}
    conn.execute("INSERT INTO ledger_submissions(id,actor,request,response,at) VALUES(?,?,?,?,?)",
                 (key, actor, signature, ledger.canonical(response), at))
    return response


def folds_of(conn: sqlite3.Connection, ids: Iterable[str]) -> dict[str, dict]:
    """Where each of these structures stands now: the structure at the end of its folds, with who
    folded it (its own fold) and the structures its folds pass through, the end among them (`path`).
    A structure that folds nowhere is not in the answer; folds that lead round stop at the lowest id
    among them. The Worker's `foldsOf` answers the same."""
    def step(structure: str) -> sqlite3.Row | None:
        row = conn.execute("SELECT c.object,c.status,c.claims,s.label FROM current_claims c LEFT JOIN structures s ON s.id=c.object "
                           "WHERE c.subject=? AND c.predicate='folds_into' AND c.scope='' AND c.slot=''", (structure,)).fetchone()
        return row if row is not None and row["status"] in FILED and row["object"] else None

    found: dict[str, dict] = {}
    for structure in dict.fromkeys(ids):
        first = step(structure)
        if first is None:
            continue
        seen, labels, row = [structure], {}, first
        while row is not None and row["object"] not in seen:
            labels[row["object"]] = row["label"] or ""
            seen.append(row["object"])
            row = step(row["object"])
        if row is not None:
            labels[row["object"]] = row["label"] or ""
            end = min(seen[seen.index(row["object"]):])
        else:
            end = seen[-1]
        if end != structure:
            found[structure] = {"head": {"id": end, "label": labels.get(end, "")}, "path": seen[1:],
                                "by": sorted({claim["asserted_by"] for claim in json.loads(first["claims"]) if claim["standing"]})}
    return found


def set_fold(conn: sqlite3.Connection, *, key: str, actor: str, request: Mapping[str, Any], source: Mapping[str, Any],
             into: Mapping[str, Any] | None = None, remove: bool = False, at: str | None = None, prefix: str = "lc",
             mint: Callable[[], str] | None = None) -> dict:
    """Fold one structure into another (`source`, `into`: each named as `set_structure` names one), or
    take back the reader's own fold of `source`. A fold that would lead back is refused, and a reader's
    new fold of a structure replaces their earlier one. The response names in `replaced` the structure
    the reader's own earlier fold named. The Worker's `setFold` does the same."""
    signature = ledger.canonical(request)
    saved = ledger.previous(conn, key, signature)
    if saved is not None:
        return saved
    at = at or ledger.now()
    subject, derived = _named_structure(conn, source, known=False)
    own = conn.execute(
        "SELECT a.id,a.object FROM assertions a WHERE a.subject=? AND a.predicate='folds_into' AND a.scope='' AND a.slot='' "
        "AND a.asserted_by=? AND NOT EXISTS (SELECT 1 FROM assertion_actions x WHERE x.assertion=a.id AND x.action='retract') "
        "ORDER BY a.rowid DESC LIMIT 1", (subject, actor)).fetchone()
    if remove:
        if own is None:
            raise LedgerError(409, "You have not folded this structure.")
        ledger.act(conn, key=f"{key}/retract", actor=actor, request={"target": own["id"], "action": "retract"}, target=own["id"],
                   action="retract", reason="cleared", version_of=lambda _unit: None, prefix=prefix, at=at, mint=mint)
    else:
        head, built = _named_structure(conn, into or {}, known=True)
        if head == subject:
            raise LedgerError(422, "A structure folds into another.")
        if subject in folds_of(conn, [head]).get(head, {}).get("path", ()):
            raise LedgerError(409, "That structure already stands under this one.")
        if derived is None and conn.execute("SELECT 1 FROM structures WHERE id=?", (subject,)).fetchone() is None:
            raise LedgerError(422, "No claim has named this structure.")
        live_folds = conn.execute(
            "SELECT a.id,a.object FROM assertions a WHERE a.subject=? AND a.predicate='folds_into' AND a.scope='' AND a.slot='' "
            "AND NOT EXISTS (SELECT 1 FROM assertion_actions x WHERE x.assertion=a.id AND x.action='retract') "
            "ORDER BY a.rowid DESC", (subject,)).fetchall()
        conflicting = [row for row in live_folds if row["object"] != head]
        if own is not None and own["object"] == head and not conflicting:
            replaced_fold = None
        else:
            if conflicting:
                for claim in conflicting:
                    identity = (mint or (lambda: f"{prefix}:{uuid.uuid4()}"))()
                    conn.execute("INSERT INTO assertion_actions(id,submission,assertion,action,actor,at,reason) VALUES(?,?,?,?,?,?,?)",
                                 (identity, f"{key}/retract", claim["id"], "retract", actor, at, "replaced"))
                ledger.resolve(conn, [(subject, "folds_into", "", "")], lambda _unit: None)
            if own is None or own["object"] != head:
                for one in (derived, built):
                    if one is not None:
                        ensure_structure(conn, one, actor=actor, at=at)
                ledger.write_claims(conn, key=f"{key}/claim", actor=actor, request=request, subject=subject, predicate="folds_into",
                                    claims=[Claim(object=head)], objects={head: "structure"}, method=METHOD, prefix=prefix, at=at, mint=mint)
            replaced_fold = own["object"] if (own is not None and own["object"] != head) else (conflicting[0]["object"] if conflicting else None)
    response = {"submission": key, "subject": subject,
                "replaced": (own["object"] if own is not None else None) if remove else replaced_fold}
    conn.execute("INSERT INTO ledger_submissions(id,actor,request,response,at) VALUES(?,?,?,?,?)",
                 (key, actor, signature, ledger.canonical(response), at))
    return response


def _values(row: dict) -> list[dict]:
    """The values a slot holds: its current members, or, disputed, each standing claim's."""
    if row["members"]:
        return row["members"]
    if row["status"] == "disputed":
        return [member for claim in row["claims"] if claim["standing"] for member in claim["members"]]
    return []


def forms_for(conn: sqlite3.Connection, versions: Mapping[str, str | None]) -> dict[str, dict]:
    """Each crop's form as a page shows it, for crops given with their current evidence versions.

    A form claim made on another version of the crop does not hold. The answer names the status of the
    slot, the forms and states it holds now (all the competing ones when people disagree), each form's
    name, and the claims it rests on.
    """
    wanted = [unit for unit, version in versions.items() if version is not None]
    rows = []
    for start in range(0, len(wanted), 500):
        part = wanted[start:start + 500]
        rows += [ledger.current_row(row) for row in conn.execute(
            f"SELECT {','.join(ledger.COLUMNS)} FROM current_claims WHERE subject IN (SELECT value FROM json_each(?)) "
            "AND predicate='has_form' AND scope='' AND slot=''", (json.dumps(part),))]
    rows = [row for row in rows if row["crop_version"] == versions.get(row["subject"])]
    forms = sorted({value["object"] for row in rows for value in _values(row) if value.get("object")})
    names = {}
    for start in range(0, len(forms), 500):
        for identity, scheme, value in conn.execute(
                "SELECT f.id,r.scheme,r.value FROM forms f JOIN representations r ON r.id=f.anchor "
                "WHERE f.id IN (SELECT value FROM json_each(?))", (json.dumps(forms[start:start + 500]),)):
            names[identity] = {"scheme": scheme, "text": value}
    found = {}
    for row in rows:
        values = [{"form": v["object"], **names.get(v["object"], {"scheme": None, "text": None}), "confidence": v["confidence"]}
                  if v.get("object") else {"state": v["value"], "confidence": v["confidence"]} for v in _values(row)]
        # Who made the claims the slot holds now (each competing one's, when people disagree), so a
        # reader can be offered to clear their own.
        holding = [claim for claim in row["claims"] if (claim["standing"] if row["status"] == "disputed"
                   else any(member["assertion"] in row["supporting"] for member in claim["members"]))]
        found[row["subject"]] = {"status": row["status"], "values": values, "supporting": row["supporting"],
                                 "by": list(dict.fromkeys(claim["asserted_by"] for claim in holding))}
    return found


def with_forms(conn: sqlite3.Connection, items: Iterable[dict], version_of: Callable[[dict], str | None]) -> list[dict]:
    """`items` with the form each holds, `version_of` naming each item's current evidence version."""
    items = list(items)
    forms = forms_for(conn, {item["id"]: version_of(item) for item in items})
    return [{**item, "form": forms.get(item["id"])} for item in items]
