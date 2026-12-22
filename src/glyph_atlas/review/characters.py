"""The character layer as a service: identity, grapheme, 字母, ligature and the ink that carries them.

Three layers, and this module is the only place that answers all of them together:

- **Grapheme** — a curated orthographic family, including 仮 and 假.
- **Character** — a distinct written identity and code point, with readings and 字母 metadata.
- **Form / occurrence** — the exact ink, source position and variant identifiers of one unit.

The routes are read-only except for one write, and that write keeps the layers apart on purpose:

    GET  /layers/summary
    GET  /layers/search?q=&expand=none|grapheme&limit=&offset=
    GET  /layers/characters/{code_point}?expand=&state=&limit=&offset=
    GET  /layers/occurrences?code_point=&expand=&state=&limit=&after=
    GET  /layers/graphemes?q=&group=&forms=&limit=&offset=
    GET  /layers/graphemes/{code_point}
    GET  /layers/ligatures
    GET  /layers/candidates?code_point=&limit=&after=
    POST /layers/units/{unit_id}

Search is exact by default: a query that names a character answers that character and nothing else,
so searching 𛄧 does not quietly answer ネ or 子. Widening to the other forms of the grapheme is a
second request the reader makes on purpose (`expand=grapheme`), and every added row says which
expansion produced it. A character the corpus never used is still a character: searching 𪜈 answers
its identity, its components ト + モ and its reading even when the occurrence index is empty, and the
occurrence count is reported as zero rather than as an error.

The write, `POST /layers/units/{unit_id}`, records a **character** correction and a **crop**
correction as separate review events, on `unicode` and on `box`. A corrected identity is stored where
the layer that owns it lives: `Unit.unicode`, which is what every other view derives the character
from. When the new identity is a character the table knows, the unit's `script` follows the layer,
because the layer is its authority. Each event's evidence names its own layer, so the log says which
one a reviewer changed.

The corpus is read, never rebuilt here: `/layers/candidates` and the counts on every candidate row
come from the corpus index through `corpus_source`, which calls the corpus worker's own in-process
`CorpusAPI`. This module never scans a corpus and names no source, so the Ainu records, the Honkoku
lines and the next corpus all arrive the same way.
"""

from __future__ import annotations

import json
import unicodedata
from functools import lru_cache
from threading import RLock
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field

from .. import (
    custom_parts,
    evidence,
    han_components,
    images,
    refs,
    representation,
    structures,
    visual_families,
    written_with,
)
from ..clusters import is_one_character
from ..damage import damage_fields
from ..production import production_info
from ..representation import TEXT_LONGEST, written
from ..schema import Box, Character, Document, Page, Unit
from . import corpus_source, status
from .atlas import (
    canonical_identity,
    identity_text,
    review_state,
    script_of_identity,
    single_character,
    stored_identity,
    transcription,
    written_identity,
)
from .ledger import LedgerError
from .request_cache import file_stamp, lookup_scope, memoize
from .store import BadRequest, ReviewRequest, Store, StoreError


def character_corpus_counts(char: str) -> dict[str, Any] | None:
    """One character's corpus counts, or `None`; a fault is recorded on the summary, not raised."""
    counts, fault = corpus_source.safe(corpus_source.counts, [char])
    row = (counts or {}).get(char)
    return {**(row or {}), "fault": fault} if fault else row


def fault_of(live: dict[str, Any] | None) -> str | None:
    """What the corpus read said, when it did not answer: `error`, `not-loaded`, or nothing."""
    if live is None:
        return "not-loaded"
    return live.get("fault")


def candidate_summary(char: str, *, live: dict[str, Any] | None = None, local: int = 0) -> dict[str, Any]:
    """What the corpus index holds for one character, with the evidence kinds kept apart.

    `glyphs` is the corpus's own `n_glyphs`: located character units, the only thing that may be drawn
    as a crop. `lines` and `pages` are text matches, shown where they were read and never as the
    character's picture. A count the index does not state is `None` — unknown — and `imported` is how
    many occurrences of the character this dataset already holds.
    """
    from_service = corpus_source.summary(live)
    known = [value for value in (from_service["glyphs"], from_service["lines"], from_service["pages"])
             if value is not None]
    fault = fault_of(live)
    return {
        "status": fault or ("ok" if live is not None else "not-loaded"),
        # A fault means the counts are not known, so nothing here reads as a corpus that holds none.
        "known": live is not None and fault is None,
        "glyphs": from_service["glyphs"],
        "lines": from_service["lines"],
        "pages": from_service["pages"],
        "total": sum(known) if known else None,
        "sources": from_service["corpora"],
        "counts_kind": (live or {}).get("counts_kind"),
        "requires_family_scope": bool((live or {}).get("requires_family_scope")),
        "source_glyphs": from_service["glyphs"],
        "family_glyphs": from_service.get("family_glyphs"),
        "imported": local,
    }


class LayerEdit(BaseModel):
    """A correction to one layer of one occurrence, and to no other layer.

    `character` is the encoded written identity — a character or a `U+XXXX` sequence — and is stored
    in `Unit.unicode`. `box` is the ink the crop is cut from. A request that carries both writes two
    events, and a request that carries one leaves the other alone.
    """

    model_config = ConfigDict(extra="forbid")

    id: UUID
    client_id: str = Field(min_length=1, max_length=128)
    revision: int = Field(ge=0)
    image_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    character: str | None = Field(default=None, max_length=64,
                                  description="the character or U+XXXX sequence the source printed")
    box: Box | None = Field(default=None, description="a corrected crop, in page pixels")
    note: str = Field(default="", max_length=2000)
    verdict: Literal["match", "wrong", "unsure"] = "wrong"
    issue: Literal["character", "crop", "merged", "blank", "removed", "unclear", "other"] = "character"
    #: The box is wrong too, beside a wrong or joined character: the crop stays reported for it.
    bad_crop: bool = False
    #: A form claimed with the character it is a form of, on the evidence version the reviewer saw.
    form: str | None = Field(default=None, min_length=1, max_length=TEXT_LONGEST)
    crop_version: str | None = Field(default=None, min_length=1, max_length=1024)


def _form_of(edit: LayerEdit) -> str | None:
    """The form a correction claims, checked against the character it names, as the Worker checks it."""
    if edit.form is None:
        return None
    if edit.character is None or edit.crop_version is None:
        raise BadRequest("A form is claimed with the character it is a form of, on the crop it was seen on.")
    form = identity_text(edit.form)
    try:
        named = representation.typed(form)
    except ValueError as error:
        raise BadRequest(str(error)) from error
    character = identity_text(canonical_identity(edit.character))
    written = {"ids": character, "ivs": named.value[0]}.get(named.scheme, named.value)
    if written != character:
        raise BadRequest("This form is another character's.")
    return form


def _source_digest(store: Store, unit: Unit) -> str | None:
    """The checksum of the file this occurrence's crop is cut from, as the collection reports it."""
    from .server import cached_image

    if unit.crop_sha256:
        path = cached_image(unit.crop_sha256)
        return path.stem if path else None
    page = _page(store, unit.page_id) if unit.page_id else None
    return page_digest(page) if page is not None else None


def page_digest(page: Page) -> str | None:
    """The checksum of a page's image: its own when cached, else the one the image index holds for its URL."""
    from .server import cached_image

    if page.sha256 and cached_image(page.sha256):
        return page.sha256
    record = _url_index(_index_stamp()).get(page.image)
    return record.sha256 if record else None


def _item(store: Store, unit: Unit, revision: int) -> dict[str, Any]:
    """One occurrence as the collection reports it, for the snapshot a correction has to carry.

    The review export compares a saved review against the record as it now stands, so a correction
    from this module records the same shape the character editor does; two shapes would make one of
    the two look stale forever.
    """
    page = _page(store, unit.page_id) if unit.page_id else None
    document_id = unit.document_id or (page.document_id if page else None)
    document = store.document(document_id) if document_id else None
    standing = status.unit_reviews([unit], store.events())[unit.id]
    digest = _source_digest(store, unit)
    return {
        "id": unit.id,
        **damage_fields(unit.meta),
        **({"role": unit.role} if unit.role is not None else {}),
        "label": written_identity(unit) or transcription(unit),
        "script": str(unit.script),
        "jibo": refs.jibo_of_unit(unit.unicode),
        "revision": revision,
        "state": review_state(standing.human_review),
        "page_id": unit.page_id,
        "line_id": unit.line_id,
        "box": unit.box.model_dump() if unit.box else None,
        "image_sha256": digest,
        "image": f"/atlas/characters/{unit.id}/image?revision={revision}"
                 + (f"&image_sha256={digest}" if digest else ""),
        "document_id": document_id,
        "document_title": document.title if document else None,
    }


def to_row(character: Character | None) -> dict[str, Any]:
    """A character named inside another row, so a card links without a second request."""
    if character is None:
        return {}
    return {"code_point": character.code_point, "char": character.char, "name": character.name,
            "script": str(character.script)}


def _ligature_row(ligature) -> dict[str, Any]:
    components = []
    for code_point in ligature.components:
        row = refs.character(code_point)
        components.append(to_row(row) or {"code_point": code_point, "char": refs.to_char(code_point)})
    return {"components": components, "reading": ligature.reading, "kind": str(ligature.kind),
            "evidence": ligature.evidence}


def kind_of(character: Character) -> str:
    """What a character is to the interface: a ligature, or the script it is written in, kana by default."""
    if character.ligature:
        return "ligature"
    script = str(character.script)
    return script if script in ("han", "hangul", "gugyeol", "tangut", "seal") else "kana"


def _row(character: Character, counts: dict[str, int], *, reason: str | None = None) -> dict[str, Any]:
    """One character as a compact row: what it is, and how much ink the corpus has of it."""
    row: dict[str, Any] = {
        "code_point": character.code_point,
        "char": character.char,
        "name": character.name,
        "script": str(character.script),
        "age": character.age,
        "block": character.block,
        "readings": list(character.readings),
        # A character that is two kana set as one reads as the two of them: the Unicode name of a
        # digraph states the reading and the character table's `readings` column, which is built from
        # kana names, does not hold it, so the ligature layer is where the reading comes from.
        "reading": (character.readings[0] if character.readings
                    else character.ligature.reading if character.ligature else None),
        "jibo": [to_row(refs.character(refs.to_code_point(letter))) for letter in character.jibo],
        "ligature": _ligature_row(character.ligature) if character.ligature else None,
        "occurrence_count": counts.get(character.code_point, 0),
        "url": f"/layers/characters/{character.code_point}",
        "grapheme": _grapheme_head(character, counts),
        # A small seal character's crops are never the normalised ones the family scope is for.
        "default_scope": ("grapheme" if _family(character)["relation"] == "shinjitai-kyujitai"
                          and not refs.is_small_seal(character.char) else "character"),
    }
    if reason:
        row["reason"] = reason
    return row


def form_row(character: Character, counts: dict[str, int]) -> dict[str, Any]:
    """A member of the family a card is about: its row without the family's evidence, which the
    card states once as its own `grapheme`. A family of 26 forms would otherwise repeat it 26 times."""
    row = _row(character, counts)
    row["grapheme"] = {key: value for key, value in row["grapheme"].items() if key != "evidence"}
    return row


def _forms(code_point: str) -> list[str]:
    """Every code point that is a form of the same grapheme, the character itself first and the small
    seal characters last."""
    grapheme = refs.grapheme(code_point)
    if grapheme is None:
        return [code_point]
    forms = sorted(refs.graphemes().get(grapheme, []), key=lambda point: refs.is_small_seal(refs.to_char(point)))
    return [code_point] + [other for other in forms if other != code_point]


class Layers:
    """The occurrence side of the layer: the units of one dataset, indexed once per request.

    An occurrence is a record and not a glyph: a unit whose written identity is the character, with a
    crop that can be drawn. `refs` answers what a character *is*; this answers where it was printed.

    The router builds this index before serving requests, then rebuilds it when the journal changes.
    """

    def __init__(self, store: Store) -> None:
        self.store = store
        # Startup also builds outside HTTP middleware. Share page and image lookups while
        # indexing thousands of occurrences from the same small set of scans.
        with lookup_scope():
            self._records = [(unit, revision) for unit, revision in store.unit_snapshot()
                             if unit.active and _showable(store, unit)]
        standing = status.unit_reviews([unit for unit, _ in self._records], store.events())
        self._states = {key: review_state(value.human_review) for key, value in standing.items()}
        self._by_identity: dict[str, list[int]] = {}
        self._by_code_point: dict[str, list[int]] = {}
        for index, (unit, _) in enumerate(self._records):
            identity = written_identity(unit)
            if not identity or not single_character(identity):
                continue
            self._by_identity.setdefault(identity, []).append(index)
            self._by_code_point.setdefault(" ".join(refs.to_code_points(identity)), []).append(index)
        self._counts: dict[str, int] | None = None

    @property
    def per_character(self) -> dict[str, int]:
        """Occurrences per code point, the exact written identity and nothing widened."""
        if self._counts is None:
            self._counts = {" ".join(refs.to_code_points(identity)): len(indexes)
                            for identity, indexes in self._by_identity.items()}
        return self._counts

    def state(self, unit_id: str) -> str:
        return self._states.get(unit_id, "pending")

    def rows(self, code_point: str, *, expand: str = "none", state: str = "all"
             ) -> list[tuple[Unit, int, str, bool]]:
        """The units written with a character: `(unit, revision, form, exact)`.

        `exact` is a row of the character the reader asked for; a row with `exact` false is a form of
        the same grapheme and appears only when the reader asked for the expansion.
        """
        chosen = split_expansions(expand)
        wanted = _forms(code_point) if "grapheme" in chosen else [code_point]
        if "variants" in chosen:
            wanted = [*wanted, *(point for point in variant_code_points(code_point) if point not in wanted)]
        rows: list[tuple[Unit, int, str, bool]] = []
        for form in wanted:
            for index in self._by_code_point.get(form, ()):
                unit, revision = self._records[index]
                if state != "all" and self.state(unit.id) != state:
                    continue
                rows.append((unit, revision, form, form == code_point))
        rows.sort(key=lambda row: (row[0].document_id or "", row[0].page_id or "", row[0].seq or 0, row[0].id))
        return rows

    def counts(self, code_point: str, *, expand: str = "none") -> dict[str, Any]:
        """How much ink one character has, by review state, by document and by form."""
        rows = self.rows(code_point, expand=expand)
        states = [self.state(unit.id) for unit, _, _, _ in rows]
        sources: dict[str, dict[str, Any]] = {}
        forms: dict[str, int] = {}
        for unit, _, form, _ in rows:
            document = _document(self.store, unit.document_id) if unit.document_id else None
            entry = sources.setdefault(unit.document_id or "", {
                "document_id": unit.document_id,
                "title": document.title if document else None,
                "holder": document.holder if document else None,
                "count": 0,
            })
            entry["count"] += 1
            forms[form] = forms.get(form, 0) + 1
        exact = len(rows) if "grapheme" not in split_expansions(expand) else len(self.rows(code_point))
        return {
            "total": len(rows),
            "exact_total": exact,
            "checked": states.count("checked"),
            "pending": states.count("pending"),
            "flagged": states.count("flagged"),
            "by_source": sorted(sources.values(), key=lambda entry: (-entry["count"], entry["document_id"] or "")),
            "by_character": [{"code_point": form, "count": count} for form, count in sorted(forms.items())],
            "expanded": "grapheme" in split_expansions(expand),
        }

    def item(self, unit: Unit, revision: int, form: str, exact: bool) -> dict[str, Any]:
        """One occurrence as the collection lists it: the crop, and where the crop was printed.

        `machine` is true for a record no person has confirmed — an alignment or a classifier wrote
        it — so a view can say "machine proposal" instead of showing it as a verified example. The
        distinction is the review state's, not this module's: `state` is checked, pending or flagged.
        """
        document = _document(self.store, unit.document_id) if unit.document_id else None
        page = _page(self.store, unit.page_id) if unit.page_id else None
        path = f"/atlas/characters/{unit.id}/image?revision={revision}"
        state = self.state(unit.id)
        return {
            "id": unit.id,
            **damage_fields(unit.meta),
            **({"role": unit.role} if unit.role is not None else {}),
            "label": written_identity(unit) or transcription(unit) or form,
            "written_character": written_identity(unit) or None,
            "code_point": form,
            "grapheme": _grapheme_head(refs.character(form), self.per_character) if refs.character(form) else None,
            "exact": exact,
            "kind": str(unit.kind),
            "granularity": unit.granularity,
            "classification": str(unit.classification),
            "method": unit.method,
            "review": str(unit.review),
            "machine": state != "checked",
            "state": state,
            "revision": revision,
            "image": path,
            "context_image": path + "&context=true",
            "document_id": unit.document_id,
            "document_title": document.title if document else None,
            **production_info(document),
            "holder": document.holder if document else None,
            "source_refs": dict(document.source_refs) if document else {},
            "page_id": unit.page_id,
            "page_number": page.seq + 1 if page else None,
            "line_id": unit.line_id,
            "box": unit.box.model_dump() if unit.box else None,
        }


@lru_cache(maxsize=2)
def _url_index(stamp: int) -> dict:
    return {record.url: record for record in images.index(images.images_root()) if not record.superseded_by}


@memoize
def _index_stamp() -> int:
    return file_stamp(images.images_root() / "index.parquet") or 0


@memoize
def _page(store: Store, page_id: str) -> Page | None:
    return store.page(page_id)


@memoize
def _document(store: Store, document_id: str) -> Document | None:
    return store.document(document_id)


def _showable(store: Store, unit: Unit) -> bool:
    """Whether a unit has an image that can be drawn: a cached crop, or a cached page behind a box.

    The rule the collection uses, stated once here so that a count in the layer view and a tile in
    the collection cannot disagree about whether an occurrence exists.
    """
    from .server import cached_image

    if unit.crop_sha256:
        return cached_image(unit.crop_sha256) is not None
    if not (unit.page_id and unit.box and unit.box.w > 0 and unit.box.h > 0):
        return False
    page = _page(store, unit.page_id)
    if page is None:
        return False
    if page.sha256 and cached_image(page.sha256):
        return True
    record = _url_index(_index_stamp()).get(page.image)
    return bool(record and cached_image(record.sha256))


def _grapheme_head(character: Character, counts: dict[str, int]) -> dict[str, Any]:
    info = _family(character)
    return {
        **info,
        "is_self": info["code_point"] == character.code_point,
        "occurrence_count": sum(counts.get(member["code_point"], 0) for member in info["members"]),
    }


def _family_usage(members: list[dict[str, Any]], counts: dict[str, int]) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """A family's forms, each with the crops filed under it here and the corpus glyphs recorded for it,
    and the family's totals.

    The card states each form's images in its 字体 row and the grapheme's in its 字種 row, as the
    Worker's does; a corpus that does not answer leaves its numbers at zero.
    """
    corpus, _ = corpus_source.safe(corpus_source.counts, [member["char"] for member in members])
    forms = [{**member, "count": counts.get(member["code_point"], 0),
              "corpus_count": int(((corpus or {}).get(member["char"]) or {}).get("n_glyphs") or 0)}
             for member in members]
    return forms, {"count": sum(form["count"] for form in forms),
                   "corpus_count": sum(form["corpus_count"] for form in forms)}


def _family(character: Character) -> dict[str, Any]:
    """The grapheme family of a character, or a family of itself when no grapheme names it."""
    return refs.grapheme_info(character.code_point) or _own_family(character)


def _own_family(character: Character) -> dict[str, Any]:
    """The family of a character no grapheme names, such as ツ + U+309A: itself alone."""
    return {"code_point": character.code_point, "char": character.char, "name": character.name,
            "script": str(character.script), "label": character.char,
            "members": [{"code_point": character.code_point, "char": character.char}],
            "character_count": 1, "relation": "self", "evidence": [], "url": None}


def character_view(character: Character, layer: Layers, *, expand: str = "none", state: str = "all",
                   limit: int = 24, offset: int = 0) -> dict[str, Any]:
    """One character in full: what it is, the shape it belongs to, and the ink that carries it.

    The dictionary side and the ink side are separate keys, never one list: `layers` are the facts of
    the character — identity, reading, 字母, grapheme, ligature, confusables — while `occurrences` and
    `samples` are where it was printed. A font glyph is not an occurrence and never enters `samples`.
    """
    counts = layer.per_character
    rows = layer.rows(character.code_point, expand=expand, state=state)
    window = rows[offset:offset + limit] if limit else rows
    forms = [refs.character(code_point) for code_point in _forms(character.code_point)]
    written_as = [refs.character(code_point) for code_point in refs.derived(character.char)]
    candidates = candidate_summary(character.char, live=character_corpus_counts(character.char),
                                   local=counts.get(character.code_point, 0))
    row = _row(character, counts)
    head = _grapheme_head(character, counts)
    members, images = _family_usage(head["members"], counts)
    return {
        **row,
        "default_scope": "grapheme" if candidates["requires_family_scope"] else row["default_scope"],
        "alias": character.alias,
        "category": character.category,
        "confusables": [to_row(refs.character(code_point)) for code_point in character.confusables],
        "grapheme": {**head, "members": members, **images},
        # A modern kana's 字源, from its Japanese Wikipedia articles: where its shape came from, which
        # is not a 字母 (the kanji a hentaigana is a form of) and is shown apart from one.
        "origin": refs.origin_of(character.code_point),
        "characters": [form_row(row, counts) for row in forms if row is not None],
        "visual_analysis": visual_families.family_analysis(character.code_point),
        # The widenings this character offers, with the one the request already applied marked
        # enabled: a card is what a reader navigates the three layers from, so it carries the same
        # choices the search answer does.
        "expansions": _expansions(character, counts, expand=expand),
        # The other direction of the 字母 relation: the kana a reader writes as this kanji. 子 is not
        # a form of them and they are not forms of 子, which is why they are a list of their own.
        "derived": [_row(row, counts) for row in written_as if row is not None],
        "occurrences": {**layer.counts(character.code_point, expand=expand), "filtered": len(rows)},
        "samples": [layer.item(unit, revision, form, exact) for unit, revision, form, exact in window],
        "candidates": candidates,
        "variants": variant_card(character.char, counts),
        "words": word_card(character.char),
    }


def _ruby_of(locator: str) -> str | None:
    """The 振り仮名 a row counts, from its locator (`ruby-spellings.tsv なと 抔`), or None."""
    return locator.split(" ")[1] if locator.startswith("ruby-spellings.tsv ") else None


def word_card(char: str) -> dict[str, Any]:
    """The words `char` is cited as writing, each with every spelling cited for it (decision 0004).

    Words come by id. A spelling lists the sources that cite it, each with its tier and, for
    transcribers' 振り仮名, the reading counted (抔 under など and under なと), with document and occurrence counts for
    transcriptions and crop claims; spellings
    come most sources first, then most documents in all, then by code point. The Worker's card returns
    the same shape. Nothing here widens the gallery.
    """
    rows = refs.word_spellings()
    found = sorted({row["word"] for row in rows if row["spelling"] == char})
    items, used = [], set()
    for word in found:
        spellings: dict[str, list[dict[str, Any]]] = {}
        for row in rows:
            if row["word"] == word:
                spellings.setdefault(row["spelling"], []).append(row)
                used.add(row["source"])
        entries = [{
            "spelling": spelling,
            "code_point": refs.to_code_point(spelling) if len(spelling) == 1 else None,
            "current": spelling == char,
            "sources": [{"source": r["source"], "tier": r["tier"], "ruby": _ruby_of(r["locator"]),
                         "documents": r.get("documents"), "occurrences": r.get("occurrences")} for r in cited],
        } for spelling, cited in spellings.items()]
        entries.sort(key=lambda e: (-len({s["source"] for s in e["sources"]}),
                                    -sum((s["documents"] or 0) for s in e["sources"]), e["spelling"]))
        info = refs.words()[word]
        items.append({"id": word, "reading": info["reading"], "class": info["class"], "spellings": entries})
    cited = {**refs.word_sources(), **refs.word_spelling_sources()}
    return {"items": items, "sources": {source: cited[source] for source in sorted(used)}}


#: Each row of a card's variants lists at most this many, the most attested first; the gallery widens
#: to exactly the first row (the Worker's VARIANTS_SHOWN).
VARIANTS_SHOWN = 32


def _attested(entry: dict[str, Any]) -> tuple[int, int]:
    """Most sources first, then by code point: the order the card, the Worker and the widening share."""
    return (-len({r["source"] for r in entry["relations"]}), ord(entry["char"][0]))


def variant_pairs(char: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The characters `char` shares an edge of the 異体字 graph with: those a gallery widens to (a pair
    with one widening edge), then the rest, each most attested first. Every edge of a pair is kept;
    `written` marks a pair one of whose edges says one may be written for the other."""
    by_char: dict[str, dict[str, Any]] = {}
    for edge in refs.variant_edges_of(char):
        other = edge["b"] if edge["a"] == char else edge["a"]
        if other == char:
            continue
        entry = by_char.setdefault(other, {"char": other, "code_point": refs.to_code_point(other),
                                           "edges": [], "relations": []})
        entry["edges"].append(edge)
        entry["relations"].append({"relation": edge["relation"], "source": edge["source"], "detail": edge["detail"]})
    for entry in by_char.values():
        edges = entry.pop("edges")
        entry["widens"], entry["written"] = refs.widens(edges), any(edge["written"] for edge in edges)
    ordered = sorted(by_char.values(), key=_attested)
    return [e for e in ordered if e["widens"]], [e for e in ordered if not e["widens"]]


def variant_code_points(code_point: str) -> list[str]:
    """The characters a gallery widened to its variants deals with this one: the card's first row."""
    row = refs.character(code_point)
    return [entry["code_point"] for entry in variant_pairs(row.char)[0][:VARIANTS_SHOWN]] if row else []


#: A gallery widened to its variants pages this far at most (the Worker's WIDENED_CAP).
WIDENED_CAP = 2000


def _widened_corpus(chars: list[str], limit: int, offset: int, visual_group: str | None) -> tuple[dict[str, Any] | None, str | None]:
    """The corpus glyphs of several characters, in the Worker's order (character, then id), from one
    read per character of the corpus index service, which answers one character at a time."""
    items, total, fault = [], 0, None
    for char in sorted(chars):
        payload, fault_here = corpus_source.safe(corpus_source.candidates, char, min(offset + limit, WIDENED_CAP), 0,
                                                 scope="character", visual_group=visual_group)
        if fault_here == "error":
            return None, "error"
        fault = fault or fault_here
        payload = payload or {}
        items += sorted(payload.get("items", []), key=lambda item: str(item.get("id", "")))
        total += int(payload.get("total") or 0)
    return {"items": items[offset:offset + limit], "total": min(total, WIDENED_CAP)}, fault


def grapheme_forms(point: str) -> dict[str, Any]:
    """The forms a crop of a grapheme with no character of its own may be, as the Worker's
    `/layers/graphemes/{head}/forms` answers: every member with its regional shapes, and the characters
    attested as variants of any member, related otherwise or derived, with the members they are one of."""
    info = refs.grapheme_info(point) or {}
    head = refs.to_char(info.get("code_point") or point)
    members = [m for m in info.get("members") or [{"code_point": point, "char": head}]
               if unicodedata.normalize("NFC", m["char"]) == m["char"]]
    family = {m["char"] for m in members}
    shapes = {m["char"]: structures.encoded_shapes(m["char"], refs.regional_shapes(m["char"])) for m in members}
    described = {char: {*refs.ids_sequences(char), *(shape["text"] for shape in shapes[char])} for char in shapes}

    def base(char: str, shape: dict[str, Any]) -> str | None:
        # A member of one shape has no regional shapes, and its descriptions alone say it is written so.
        shared = any(other != char and (shape["text"] in described[other] or other in shape.get("chars", ())) for other in described)
        return None if shared else char

    lent = [writer.char for writer in written_with.writers(head)]
    variants: dict[str, dict[str, Any]] = {}
    related: dict[str, dict[str, Any]] = {}
    derived: dict[str, dict[str, Any]] = {}

    def join(rows: dict[str, dict[str, Any]], char: str, via: str, **extra: Any) -> None:
        if char not in family and unicodedata.normalize("NFC", char) == char:
            found = rows.setdefault(char, {"char": char, "via": [], "code_point": refs.to_code_point(char) if len(char) == 1 else None, **extra})
            if via not in found["via"]:
                found["via"].append(via)

    for member in members:
        char, code_point = member["char"], member["code_point"]
        widening, other = variant_pairs(char)
        writers = {*lent, *(w["char"] for w in (refs.grapheme_info(code_point) or {}).get("writers", []))}
        lends = written_with.writes(char)
        writes = {*map(refs.to_char, refs.also_writes(code_point)), *([lends.grapheme] if lends else [])}
        rows = [*widening[:VARIANTS_SHOWN], *other[:VARIANTS_SHOWN], *({"char": c, "widens": False, "written": True} for c in lent)]
        for row in sorted(rows, key=lambda row: row["char"] not in writers):
            if (row["widens"] or row["written"] or row["char"] in writers) and row["char"] not in writes:
                join(variants, row["char"], char)
        for row in rows:
            if not (row["widens"] or row["written"] or row["char"] in writers) or row["char"] in writes:
                join(related, row["char"], char)
        for row in refs.derived_variants(char):
            join(derived, row["char"], char, encoded=row["encoded"], route=[[step["was"], step["became"]] for step in row["routes"][0]])
    related = {char: row for char, row in related.items() if char not in variants}
    derived = {char: row for char, row in derived.items() if char not in variants and char not in related}
    return {"head": head, "variants": [*variants.values()], "related": [*related.values()], "derived": [*derived.values()],
            "members": [{"char": m["char"], "code_point": m["code_point"], "script": m.get("script") or "",
                         "shapes": [{**shape, "base": base(m["char"], shape)} for shape in shapes[m["char"]]]}
                        for m in members]}


def _write_families(point: str, counts: dict[str, int], extra: tuple[str, ...] = ()) -> list[dict[str, Any]]:
    """The graphemes besides its own that a reduced form writes, each with its family's images;
    `extra` are those the table of `written_with` adds for a character of another script.

    A grapheme is a family of characters: the 字種 row states what the whole family holds here and in
    the corpus, as the Worker's does.
    """
    heads = [*refs.also_writes(point), *(head for head in extra if head not in refs.also_writes(point))]
    families = {head: (refs.grapheme_info(head) or {}).get("members")
                or [{"code_point": head, "char": refs.to_char(head)}] for head in heads}
    corpus, _ = corpus_source.safe(corpus_source.counts,
                                   list(dict.fromkeys(m["char"] for members in families.values() for m in members)))
    return [{"code_point": head, "char": refs.to_char(head),
             "count": sum(counts.get(m["code_point"], 0) for m in members),
             "corpus_count": sum(int(((corpus or {}).get(m["char"]) or {}).get("n_glyphs") or 0) for m in members)}
            for head, members in families.items()]


def variant_card(char: str, counts: dict[str, int]) -> dict[str, Any]:
    """The characters `char` is related to in the 異体字 graph, as the Worker's card lists them.

    `items` are the variants a gallery widens to, `related` the rest (simplified, borrowed, …), at most
    VARIANTS_SHOWN each; `derived` is the `derived-ids` tier, forms up to two component substitutions
    may write the character as, no gallery widening to them. Every edge keeps its relation, source and
    claims; `sources` cites each source used, and a card with a derived row cites `derived-ids` too.
    `writes` are the graphemes besides its own that `char`, a reduced form of several characters,
    writes (后: 後), and `writers` the forms of that kind that write its grapheme (後: 后), each `shared`
    when it writes something else too. `own` is
    false for a form with no character of its own, whose 字種 are the graphemes it writes (𠮮: 后, 𠯑).
    """
    widening, other = variant_pairs(char)
    shown = [*widening[:VARIANTS_SHOWN], *other[:VARIANTS_SHOWN]]
    derived = refs.derived_variants(char)
    point = refs.to_code_point(char)
    # Characters of another script the table gives as writing this grapheme (事: ヿ), and for such a
    # character the grapheme it also writes: rows of the graph the variant tables do not hold.
    head = refs.to_char((refs.grapheme_info(point) or {}).get("code_point") or point)
    listed = {e["char"] for e in shown}
    lent = [writer for writer in written_with.writers(head) if writer.char != char and writer.char not in listed]
    lends = written_with.writes(char)
    shown += [{"char": writer.char, "code_point": writer.code_point, "widens": False, "written": True,
               "relations": writer.relations} for writer in lent]
    corpus_counts, _ = corpus_source.safe(
        corpus_source.counts,
        [e["char"] for e in shown] + [e["char"] for e in derived if e["encoded"]],
    )
    cited = {**refs.variant_sources(), **refs.component_variant_sources(), **written_with.sources()}
    rows = [{**e, "sources": sorted({r["source"] for r in e["relations"]}),
             "count": counts.get(e["code_point"], 0),
             "corpus_count": int(((corpus_counts or {}).get(e["char"]) or {}).get("n_glyphs") or 0)} for e in shown]
    predictions = [{**{k: v for k, v in e.items() if k != "ids"},
                    "routes": [[{**sub, "was": custom_parts.normalise_tokens(sub["was"]), "became": custom_parts.normalise_tokens(sub["became"])}
                                for sub in route] for route in e["routes"]],
                    "count": counts.get(e["code_point"], 0),
                    "corpus_count": int(((corpus_counts or {}).get(e["char"]) or {}).get("n_glyphs") or 0)}
                   for e in derived]
    used = {source for row in rows for source in row["sources"]}
    # The grapheme a character of another script also writes is cited on its own card too.
    if lends:
        used |= {source for source, _ in lends.evidence}
    if predictions:
        used |= {source for row in predictions for source in row["sources"]} | {refs.DERIVED_IDS}
    return {"items": [r for r in rows if r["widens"]], "related": [r for r in rows if not r["widens"]],
            "derived": predictions, "total": len(widening) + len(other) + len(lent),
            "writes": _write_families(point, counts, (refs.to_code_point(lends.grapheme),) if lends else ()),
            "writers": [*({**writer, "shared": refs.own_grapheme(writer["code_point"])
                           or len(refs.also_writes(writer["code_point"])) > 1}
                          for writer in (refs.grapheme_info(point) or {}).get("writers", [])),
                        # A character of another script has its own grapheme too, so it is a shared form.
                        *({"code_point": writer.code_point, "char": writer.char, "shared": True} for writer in lent)],
            "own": refs.own_grapheme(point),
            "sources": {source: cited.get(source, source) for source in sorted(used)}}


def _expansions(character: Character, counts: dict[str, int], *, expand: str) -> list[dict[str, Any]]:
    """The widenings a reader may choose, with what each would add. Never applied silently.

    Two relations widen an exact search, and neither is the same as the other:

    - `grapheme` — the other characters written with this shape. ね adds ネ and the hentaigana of the
      same 音価; 仮 adds 假 through its cited orthographic family.
    - `jibo` — the kana written as this kanji. 子 adds 𛂘 and 𛄧, which are kana and not forms of 子.
    """
    chosen = split_expansions(expand)
    options = []
    grapheme = refs.grapheme(character.code_point)
    others = [code_point for code_point in _forms(character.code_point) if code_point != character.code_point]
    if others and grapheme is not None:
        row = refs.character(grapheme)
        options.append({
            "key": "grapheme",
            "label": f"Other characters in the {row.char if row else grapheme} family",
            "code_point": grapheme,
            "count": len(others),
            "occurrence_count": sum(counts.get(code_point, 0) for code_point in others),
            "enabled": "grapheme" in chosen,
        })
    written_as = refs.derived(character.char)
    if written_as:
        options.append({
            "key": "jibo",
            "label": f"Also the kana written as {character.char}",
            "code_point": None,
            "count": len(written_as),
            "occurrence_count": sum(counts.get(code_point, 0) for code_point in written_as),
            "enabled": "jibo" in chosen,
        })
    return options


def split_expansions(expand: str) -> set[str]:
    """`"grapheme,jibo"` as its parts; `"none"` and the empty string as none of them.

    The expansion is a list rather than a mode so that a reader can ask for both relations at once
    without a third name for the pair, and an unknown part is refused rather than ignored: a typo
    would otherwise look like a relation the layer does not have.
    """
    parts = {part.strip() for part in expand.split(",") if part.strip()}
    unknown = parts - {"none", "grapheme", "jibo", "variants"}
    if unknown:
        raise BadRequest(f"unknown expansion {sorted(unknown)}; the layer has grapheme, jibo and variants")
    return parts - {"none"}


def _reason(character: Character, term: str) -> str:
    """Why a row is in the answer to a query that named no single character."""
    literal = identity_text(term)
    if literal and refs.to_hiragana(literal) in [refs.to_hiragana(reading) for reading in character.readings]:
        return f"reads {literal}"
    if literal in character.jibo:
        return f"derives from {literal}"
    if len(literal) == 1 and refs.grapheme(character.code_point) == refs.to_code_point(literal):
        return f"a form of {literal}"
    if character.ligature:
        spelled = "".join(refs.to_char(point) for point in character.ligature.components)
        if literal in (character.ligature.reading, spelled):
            return f"the ligature {character.ligature.reading}"
    if literal and literal.lower() in (character.name or "").lower():
        return "name"
    return "in the character layer"


def search(term: str, layer: Layers, *, expand: str = "none") -> dict[str, Any]:
    """What a query names, exact first, and the expansion the reader asked for.

    A single character or a `U+XXXX` code point names a character: the answer is that character and
    no other, whatever the corpus holds. Only `expand="grapheme"` widens it, and then every added row
    says which form it is. Any other query is answered by `refs.search`, which knows names, readings,
    字母 and ligatures, and each row says why it is there.
    """
    term = term.strip()
    if not term:
        return {"query": None, "expand": expand, "terms": None, "match": None, "results": [],
                "total": 0, "available": 0, "expansions": [],
                "hint": "Type a character, a code point, a reading, a 字母 or a name."}

    literal = identity_text(term)
    points = literal.split()
    kind = "term"
    exact: Character | None = None
    if points and all(point[:2].upper() == "U+" for point in points):
        kind = "code_point"
    elif len(literal) == 1:
        kind = "character"
    if kind in ("code_point", "character") and len(literal) == 1:
        exact = refs.character(refs.to_code_point(literal))
    if exact is None and kind in ("code_point", "character"):
        return {"query": term, "expand": expand,
                "terms": {"text": literal, "kind": kind, "code_points": [refs.to_code_point(c) for c in literal]},
                "match": None, "results": [], "total": 0, "available": 0, "expansions": [],
                "hint": f"{literal} is not in the character table. The layer holds every kana of the kana "
                        f"blocks and every CJK unified ideograph."}

    counts = layer.per_character
    if exact is not None:
        grapheme = refs.grapheme(exact.code_point) or exact.code_point
        chosen = split_expansions(expand)
        rows = []
        for code_point in (_forms(exact.code_point) if "grapheme" in chosen else [exact.code_point]):
            row = refs.character(code_point)
            if row is None:
                continue
            reason = ("the character searched for" if code_point == exact.code_point
                      else f"a form of {refs.to_char(grapheme)} ({grapheme})")
            rows.append(_row(row, counts, reason=reason))
        if "jibo" in chosen:
            for code_point in refs.derived(exact.char):
                row = refs.character(code_point)
                if row is not None:
                    rows.append(_row(row, counts, reason=f"written as {exact.char}"))
        return {"query": term, "expand": expand,
                "terms": {"text": literal, "kind": kind, "code_points": [exact.code_point]},
                "match": character_view(exact, layer,
                                        expand="grapheme" if "grapheme" in chosen else "none"),
                "results": rows, "total": len(rows), "available": len(rows),
                "expansions": _expansions(exact, counts, expand=expand), "hint": None}

    found = refs.search(term, limit=96)
    rows = [_row(row, counts, reason=_reason(row, term)) for row in found]
    return {"query": term, "expand": expand,
            "terms": {"text": literal, "kind": kind,
                      "code_points": [refs.to_code_point(char) for char in literal]},
            "match": None, "results": rows, "total": len(rows), "available": len(rows), "expansions": [],
            "hint": None if rows else f"Nothing in the character layer answers {term!r}."}


def suggest(term: str, layer: Layers, *, limit: int = 8) -> dict[str, Any]:
    """The characters a query could name, ranked, each with its own counts. The search box's list.

    A reader types what they see and does not always know what it is. トモ is two characters and the
    text is written with one, 𪜈; ネ is a character and the Meiji page used 𛄧; 子 is a kanji and a
    kana derives from it. This answers all of them in one list, and every row says why it is there:

    0. the character the query literally is, or the code point it names;
    1. a ligature the query spells or reads as (トモ -> 𪜈, ヨリ -> ゟ and 𛄦, コト -> ヿ and 𛄣);
    2. the kana written as the kanji the query names (子 -> 𛂘, 𛄧);
    3. the layer's own search: readings, names, 字母, and the word a multi-character query spells;
    4. the other forms of the shape, so ネ leads to 𛄧 and ね to its 変体仮名;
    5. when nothing above answers, the characters built from the ideographs the query names (水骨 and
       氵骨 -> 滑), in `han_components.search`'s order, which the hosted site's search keeps too.

    The counts on a row belong to that row's character and to nothing else: a ト followed by a モ
    counts under ト and under モ, and it is not 𪜈, so it counts under no ligature. Located crops and
    text matches stay apart — a row reads *2 crops · 212 line matches*, never *214 characters* — and a
    count the corpus does not state stays unknown instead of becoming a zero.
    """
    term = term.strip()
    corpus = {"ready": corpus_source.ready()}
    if not term:
        return {"query": None, "items": [], "total": 0, "status": "idle", "corpus": corpus,
                "hint": "Type a character, a reading, a ligature, a 字母 or a name."}
    literal = identity_text(term)
    counts = layer.per_character
    ranked: dict[str, tuple[int, str]] = {}

    def keep(code_point: str | None, rank: int, reason: str) -> None:
        if not code_point or refs.character(code_point) is None:
            return
        if code_point not in ranked or rank < ranked[code_point][0]:
            ranked[code_point] = (rank, reason)

    if len(literal) == 1:
        keep(refs.to_code_point(literal), 0, "the character itself")
    spelled = refs.to_hiragana(literal)
    for code_point, ligature in refs.ligatures().items():
        keys = {ligature.reading or "", refs.from_code_points(ligature.components)}
        if literal in keys or spelled in {refs.to_hiragana(key) for key in keys}:
            keep(code_point, 1, f"ligature, read {ligature.reading}")
    if len(literal) == 1:
        for code_point in refs.derived(literal):
            keep(code_point, 2, f"written as {literal}")
    name_like = " " in literal and literal.isascii()
    for row in refs.search(term, limit=48):
        if len(literal) > 1 and not name_like:
            # A multi-character kana query names what it spells, not each of its characters: トモ is
            # 𪜈 — the ligature above — and is not と, も, ト and モ with their forms and counts.
            readings = {refs.to_hiragana(reading) for reading in row.readings}
            if spelled not in readings:
                continue
        keep(row.code_point, 4, _reason(row, term))
    if len(literal) == 1:
        # The other forms of the shape: the alternate katakana of a kana come first, because a reader
        # looking at a Meiji page is looking for 𛄧 when they type ネ and not for a hentaigana, and a
        # katakana query is answered with katakana before the hiragana forms of the same 音価.
        asked = refs.character(refs.to_code_point(literal))
        asked_script = str(asked.script) if asked else ""
        forms = _forms(refs.to_code_point(literal))[1:]
        alternates = [point for point in forms
                      if (row := refs.character(point)) and str(row.script) == asked_script
                      and (row.name or "").startswith("KATAKANA LETTER ALTERNATE ")]
        same_script = [point for point in forms
                       if point not in alternates and (row := refs.character(point))
                       and str(row.script) == asked_script]
        rest = [point for point in forms if point not in alternates and point not in same_script]
        for code_point in alternates:
            age = refs.character(code_point).age
            keep(code_point, 2, f"the alternate {literal}" + (f" of Unicode {age}" if age else ""))
        for code_point in same_script:
            keep(code_point, 5, f"a form of {literal}")
        for code_point in rest:
            keep(code_point, 6, f"a form of {literal}")

    ordered = sorted(ranked.items(), key=lambda item: (item[1][0], -counts.get(item[0], 0), item[0]))
    if not ranked:
        wanted = han_components.query(literal)
        for char in han_components.search(literal):
            keep(refs.to_code_point(char), 7, "built from " + " ".join(sorted(wanted, key=literal.find)))
        ordered = list(ranked.items())
    # The 異体字 of a character the table holds, after everything above and in the card's order (most
    # attested first): a reader who types 鯡 is shown 𩹉. Related pairs are not variants and stay out.
    variant_of: dict[str, str] = {}
    if len(literal) == 1 and refs.to_code_point(literal) in ranked:
        for entry in variant_pairs(literal)[0]:
            if entry["code_point"] not in ranked and refs.character(entry["code_point"]) is not None:
                variant_of[entry["code_point"]] = literal
                ordered.append((entry["code_point"], (6, f"a variant of {literal}")))
    window = ordered[:max(limit, 1)]
    live, fault = corpus_source.safe(corpus_source.counts,
                                     [refs.to_char(code_point) for code_point, _ in window])
    live = live or {}
    items = []
    for code_point, (rank, reason) in window:
        row = refs.character(code_point)
        item = _row(row, counts, reason=reason)
        item["rank"] = rank
        item["kind"] = kind_of(row)
        if code_point in variant_of:
            item["variant_of"] = variant_of[code_point]
        item["candidates"] = {**candidate_summary(
            row.char, live=live.get(row.char), local=counts.get(code_point, 0)),
            **({"status": fault} if fault else {})}
        items.append(item)
    return {"query": term, "items": items, "total": len(ordered), "status": "ok", "corpus": corpus,
            "more": max(0, len(ordered) - len(window)),
            "hint": None if items else f"Nothing in the character layer answers {term!r}."}


@lru_cache(maxsize=8)
def _grapheme_rows(group: str, forms: str, wanted: str) -> tuple[dict[str, Any], ...]:
    """The shapes of the layer, without their occurrence counts: the table does not change per request."""
    rows = []
    for code_point, members in refs.graphemes().items():
        row = refs.character(code_point)
        if row is None or (forms == "multiple" and len(members) < 2):
            continue
        script = str(row.script)
        if group == "kana" and script not in ("hiragana", "katakana", "hentaigana"):
            continue
        if group == "han" and script != "han":
            continue
        if wanted and not any(wanted in member.char or wanted.lower() in (member.name or "").lower()
                              for point in members if (member := refs.character(point))):
            continue
        rows.append(refs.grapheme_info(code_point))
    return tuple(rows)


def graphemes(group: str = "all", forms: str = "multiple", q: str = "") -> list[dict[str, Any]]:
    """The grapheme rows, without occurrence counts: what the gallery shows above the numbers."""
    return [{**row, "occurrence_count": 0} for row in _grapheme_rows(group, forms, identity_text(q))]


def router(store: Store) -> APIRouter:
    """The character-layer routes, mounted beside the collection on the same service."""
    api = APIRouter()
    # Counting the ink walks every unit and checks whether its crop can be drawn, which is far too
    # much work per keystroke. The index is built once and reused until the store changes: an event
    # is appended by every correction, so the length of the journal is the stamp that says when the
    # counts a reader sees are out of date.
    recent: dict[str, tuple[tuple[int, int], Layers]] = {}
    index_lock = RLock()

    def stamp() -> tuple[int, int]:
        return len(store.events()), store.import_generation()

    def layer() -> Layers:
        with index_lock:
            key = str(store.directory)
            now = stamp()
            hit = recent.get(key)
            if hit and hit[0] == now:
                return hit[1]
            current = Layers(store)
            recent[key] = (now, current)
            return current

    # Startup pays for the vocabulary and occurrence index, before image requests compete with the
    # first keystroke. Subsequent queries read these small indexes rather than walking the dataset.
    layer()
    refs.graphemes()
    refs.search("トモ")

    def cached_layer() -> Layers | None:
        """Refresh an existing index after reviews or background source publication."""
        hit = recent.get(str(store.directory))
        return layer() if hit else None

    def known(code_point: str) -> Character:
        row = refs.character(code_point)
        if row is not None:
            return row
        # A character written with a mark, such as ツ + U+309A, has no row of its own in the table,
        # but once a unit records it the layer holds it, and it is browsed like any other.
        current = cached_layer()
        key = " ".join(point.upper() for point in code_point.split())
        if current is not None and key in current.per_character:
            text = refs.from_code_points(key.split())
            return Character(code_point=key, char=text, script=script_of_identity(text))
        raise HTTPException(404, f"{refs.normalise(code_point)} is not in the character table.")

    @api.get("/layers/summary")
    def summary() -> dict[str, Any]:
        """What the layer holds, in counts, so a page can say it without loading the table."""
        current = cached_layer()
        counts = current.per_character if current else {}
        characters = refs.characters()
        used = {code_point for code_point, count in counts.items() if count}
        return {
            "characters": len(characters),
            "graphemes": len(refs.graphemes()),
            "ligatures": len(refs.ligatures()),
            "kana": sum(1 for row in characters if str(row.script) in ("hiragana", "katakana", "hentaigana")),
            "han": sum(1 for row in characters if str(row.script) == "han"),
            # Counted only when the occurrence index is already in hand; otherwise the page reports
            # the layer alone rather than making every reader wait for a walk over the units.
            "occurrences": None if current is None else {
                "total": sum(counts.values()), "characters_used": len(used),
                "characters_unused": len(characters) - len(used)},
            "corpus": {"ready": corpus_source.ready()},
            "layers": [
                {"key": "grapheme", "label": "Grapheme", "states": "a curated family of written characters"},
                {"key": "character", "label": "Character", "states": "one written character, with its own code point"},
                {"key": "occurrence", "label": "Form", "states": "the exact ink in a source occurrence"},
            ],
        }

    @api.get("/layers/search")
    def find(
        q: str = "",
        expand: str = Query("none", pattern=r"^(none|grapheme|jibo|variants)(,(grapheme|jibo|variants))*$"),
        limit: Annotated[int, Query(ge=1, le=96)] = 24,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> dict[str, Any]:
        """The characters a query names; exact unless the reader asks for the grapheme expansion."""
        answer = search(q, layer(), expand=expand)
        answer["results"] = answer["results"][offset:offset + limit]
        answer["available"] = len(answer["results"])
        return answer

    @api.get("/layers/suggest")
    def suggestions(
        q: str = "",
        limit: Annotated[int, Query(ge=1, le=48)] = 8,
    ) -> dict[str, Any]:
        """The candidate list the search box shows while a reader types.

        Exact search is a separate request on purpose: this list is for finding the character, and
        the occurrence gallery is exact once one is chosen. Selecting a row is not a widening of any
        search, it is a change of which character is being looked at.
        """
        return suggest(q, layer(), limit=limit)

    @api.get("/layers/structures")
    def structures(c: str = "", of: str = "", derived: bool = False) -> dict[str, Any]:
        """The 構形 groups of the characters named, as the Worker answers it. A regional shape of `of`
        has that character's 構形; with `derived`, what the descriptions derive is kept apart from
        reader claims and folds."""
        if not written(c):
            raise HTTPException(422, "Name a character.")
        if derived:
            found = refs.structure_groups(c, {}, None, of=of, standing=False)
            for item in found["items"]:
                legacy = store.legacy_structure(item["label"], item["id"], item["chars"])
                if legacy is not None:
                    item["id"] = legacy["id"]
                    item["label"] = custom_parts.normalise_tokens(legacy["label"])
            return found
        return refs.structure_groups(c, store.claimed_structures(list(dict.fromkeys(written(c)))[:refs.STRUCTURE_CHARS]), store.folds_of,
                                     of=of)

    @api.get("/layers/ids")
    def ids(c: str = "") -> dict[str, Any]:
        """What the form picker's IDS editor starts from: the character's descriptions and the
        substitutes of every component they name, as the Worker answers it."""
        if len(c) != 1:
            raise HTTPException(422, "Name one character.")
        return refs.ids_of(c)

    @api.get("/layers/characters/{code_point}")
    def character(
        code_point: str,
        expand: str = Query("none", pattern=r"^(none|grapheme|jibo|variants)(,(grapheme|jibo|variants))*$"),
        state: Literal["all", "pending", "checked", "flagged"] = "all",
        limit: Annotated[int, Query(ge=1, le=96)] = 24,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> dict[str, Any]:
        """One character: its layers, the forms of its grapheme, and the ink that carries it."""
        row = known(code_point)
        view = character_view(row, layer(), expand=expand, state=state, limit=limit, offset=offset)
        # A described form a crop of this grapheme carries joins its 字体 row and is derived no more, as
        # on the Worker's card. A form the card already lists as a member or a variant is not listed twice.
        grapheme = (view.get("grapheme") or {}).get("code_point")
        if grapheme:
            listed = {member["char"] for member in (view.get("grapheme") or {}).get("members", [])}
            for group in ("items", "related"):
                listed |= {entry["char"] for entry in view["variants"].get(group, []) if entry.get("char")}
            grapheme_rows = layer().rows(row.code_point, expand="grapheme")
            boxes = {unit.id: evidence.box_text(unit.box) for unit, *_ in grapheme_rows}
            char_of = {unit.id: form for unit, _rev, form, _exact in grapheme_rows}
            finer_ids = store.finer_form_crops(boxes, char_of)
            if finer_ids:
                by_char: dict[str, int] = {}
                for unit, _rev, form, _exact in grapheme_rows:
                    if unit.id in finer_ids:
                        by_char[form] = by_char.get(form, 0) + 1
                for member in (view.get("grapheme") or {}).get("members", []):
                    drop = by_char.get(member["char"], 0)
                    if drop:
                        member["count"] = max(0, member.get("count", 0) - drop)
            forms = [form for form in store.carried_forms(boxes) if form["char"] not in listed]
            carried = {form["char"] for form in forms}
            view["variants"] = {**view["variants"], "forms": forms,
                                "derived": [entry for entry in view["variants"]["derived"] if entry["char"] not in carried]}
        return {"query": row.code_point, "expand": expand, **view}

    @api.get("/layers/graphemes/{code_point}/forms")
    def forms_of_grapheme(code_point: str) -> dict[str, Any]:
        """The forms a crop of a grapheme may be (`grapheme_forms`), with those its crops carry."""
        row = known(code_point)
        found = grapheme_forms(row.code_point)
        boxes = {unit.id: evidence.box_text(unit.box) for unit, *_ in layer().rows(row.code_point, expand="grapheme")}
        listed = {item["char"] for item in [*found["members"], *found["variants"]]}
        return {**found, "forms": [form for form in store.carried_forms(boxes) if form["char"] not in listed]}

    @api.get("/layers/occurrences")
    def occurrences(
        code_point: str,
        expand: str = Query("none", pattern=r"^(none|grapheme|jibo|variants)(,(grapheme|jibo|variants))*$"),
        state: Literal["all", "pending", "checked", "flagged"] = "all",
        limit: Annotated[int, Query(ge=1, le=96)] = 48,
        after: Annotated[str | None, Query(pattern=r"^\d{1,9}$")] = None,
    ) -> dict[str, Any]:
        """The ink of one character, paged: the tiles the collection draws, filtered by form. A page
        starts where the page before said its `next` one does, as the site's galleries page."""
        offset = int(after or 0)
        row = known(code_point)
        current = layer()
        rows = current.rows(row.code_point, expand=expand, state=state)
        counts = current.counts(row.code_point, expand=expand)
        if expand == "none" and rows:
            boxes = {unit.id: evidence.box_text(unit.box) for unit, *_ in rows}
            char_of = {unit.id: form for unit, _rev, form, _exact in rows}
            finer_ids = store.finer_form_crops(boxes, char_of)
            if finer_ids:
                rows = [entry for entry in rows if entry[0].id not in finer_ids]
                counts = {**counts, "exact": max(0, counts.get("exact", 0) - len(finer_ids)),
                          "total": max(0, counts.get("total", 0) - len(finer_ids))}
        counts["filtered"] = len(rows)
        page = rows[offset:offset + limit]
        # Each crop's form, on the version it is listed with (`crop_forms`).
        forms = store.forms_for({unit.id: evidence.crop_version(unit.id, _source_digest(store, unit), unit.box)
                                 for unit, *_ in page})
        return {"query": row.code_point, "expand": expand, "counts": counts,
                "items": [{**current.item(unit, revision, form, exact), "form": forms.get(unit.id)}
                          for unit, revision, form, exact in page],
                "next": str(offset + limit) if offset + limit < len(rows) else None}

    @api.get("/layers/graphemes")
    def grapheme_list(
        q: str = "",
        group: Literal["all", "kana", "han"] = "all",
        forms: Literal["multiple", "all"] = "multiple",
        limit: Annotated[int, Query(ge=1, le=512)] = 120,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> dict[str, Any]:
        """The shapes of the layer: one row per grapheme, with how many forms and occurrences it has.

        The spine of the gallery. A reader who does not know a code point starts from the shape they
        are looking at — ね — and gets the nine other forms of it. `forms=multiple` keeps the shapes
        that have more than one character, which is what a grapheme with forms means; `forms=all`
        adds characters that represent their own families.
        """
        counts = layer().per_character
        rows = [{**row, "occurrence_count": sum(counts.get(member["code_point"], 0) for member in row["members"])}
                for row in _grapheme_rows(group, forms, identity_text(q))]
        rows.sort(key=lambda item: (-item["occurrence_count"], item["code_point"]))
        return {"total": len(rows), "available": len(rows), "items": rows[offset:offset + limit]}

    @api.get("/layers/graphemes/{code_point}")
    def grapheme(code_point: str) -> dict[str, Any]:
        """One grapheme and every form of it, each with what the corpus wrote it as."""
        row = known(code_point)
        head = refs.character(refs.grapheme(row.code_point) or row.code_point) or row
        current = layer()
        counts = current.per_character
        forms = [refs.character(form) for form in _forms(head.code_point)]
        return {**_grapheme_head(head, counts),
                "characters": [_row(form, counts) for form in forms if form is not None]}

    @api.get("/layers/ligatures")
    def ligatures() -> dict[str, Any]:
        """Every character of the layer that is two kana set as one, with the ink that carries it.

        𪜈, ゟ, ヿ and the four digraphs of Unicode 18.0: characters a reader meets in a Meiji-period
        text and cannot look up in a modern dictionary, because the shape is two kana and the code
        point is one character.
        """
        counts = layer().per_character
        live, fault = corpus_source.safe(corpus_source.counts,
                                         [refs.to_char(code_point) for code_point in refs.ligatures()])
        live = live or {}
        del fault
        rows = []
        for code_point, ligature in refs.ligatures().items():
            row = refs.character(code_point)
            if row is None:
                continue
            rows.append({**_row(row, counts),
                         "components": _ligature_row(ligature)["components"],
                         "reading": ligature.reading, "kind": str(ligature.kind),
                         "evidence": ligature.evidence,
                         "candidates": candidate_summary(
                             row.char, live=live.get(row.char), local=counts.get(code_point, 0))})
        rows.sort(key=lambda item: (-item["occurrence_count"], item["code_point"]))
        return {"total": len(rows), "items": rows}

    @api.get("/layers/candidates")
    def candidates(
        code_point: str,
        limit: Annotated[int, Query(ge=1, le=200)] = 24,
        after: Annotated[str | None, Query(pattern=r"^\d{1,9}$")] = None,
        scope: Literal["character", "grapheme", "variants"] = "character",
        visual_group: Annotated[str | None, Query(max_length=160)] = None,
    ) -> dict[str, Any]:
        """What the corpus index holds for one character: located glyphs, and the counts by kind.

        Reads the glyph reading and the cached character summary only. The text matches a corpus
        holds are counted here but not fetched — reading them walks every occurrence in every indexed
        transcription — and a reader who wants to see them asks `/layers/candidates/hits`. A page
        starts where the page before said its `next` one does.
        """
        offset = int(after or 0)
        row = known(code_point)
        current = layer()
        counts, _ = corpus_source.safe(corpus_source.counts, [row.char])
        summary = candidate_summary(row.char, live=(counts or {}).get(row.char),
                                    local=current.per_character.get(row.code_point, 0))
        if scope == "variants":
            if offset > WIDENED_CAP:
                raise HTTPException(404, "A widened gallery does not page this far.")
            chars = [row.char, *(refs.character(point).char for point in variant_code_points(row.code_point))]
            payload, fault = _widened_corpus(chars, limit, offset, visual_group)
        else:
            payload, fault = corpus_source.safe(corpus_source.candidates, row.char, limit, offset,
                                                scope=scope, visual_group=visual_group)
        if fault == "error":
            # Not an empty corpus: the reader is told the index could not be read and can retry,
            # while the counts that are already known stay in the answer.
            raise HTTPException(502, "The corpus index could not be read. Retry, or open the record "
                                     "at its holder.")
        glyphs = (payload or {}).get("items", [])
        payload = payload or {}
        return {"code_point": row.code_point, **summary, "status": fault or summary["status"],
                "scope": scope, "visual_group": visual_group,
                "glyphs": payload.get("total", summary["glyphs"]),
                "total": payload.get("total", summary["glyphs"]),
                "family_total": payload.get("family_total"),
                "assigned_count": payload.get("assigned_count"),
                "unassigned_count": payload.get("unassigned_count"),
                "visual_analysis": visual_families.family_analysis(row.code_point),
                "retry": fault == "not-loaded", "available": len(glyphs),
                "glyph_items": glyphs, "items": glyphs,
                "next": str(offset + len(glyphs)) if glyphs and offset + len(glyphs) < payload.get("total", 0) else None}

    @api.get("/layers/visual-groups/samples/{identity:path}/image")
    def visual_sample(identity: str) -> FileResponse:
        path = visual_families.get_sample_image(identity)
        if path is None:
            raise HTTPException(404, "This visual sample is unavailable.")
        return FileResponse(path)

    @api.get("/layers/gallery")
    def gallery(
        limit: Annotated[int, Query(ge=1, le=60)] = 24,
        seed: Annotated[int, Query(ge=0, le=2**53)] = 0,
    ) -> dict[str, Any]:
        """A bounded corpus glyph sample for the unfiltered homepage, with its attribution.

        No character is named, so this reads the sample the corpus keeps rather than scanning: the
        homepage mixes these rows with the collection's own. A corpus that cannot answer says so and
        the page shows its own rows alone.
        """
        payload, fault = corpus_source.safe(corpus_source.gallery, limit, seed=seed)
        if payload is None:
            return {"status": fault or "not-loaded", "total": None, "items": [], "available": 0}
        items = payload["items"]
        return {"status": "ok", "total": payload["total"], "available": len(items), "items": items}

    @api.get("/layers/candidates/hits")
    def candidate_hits(
        code_point: str,
        limit: Annotated[int, Query(ge=1, le=100)] = 24,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> dict[str, Any]:
        """The corpus's text matches for one character, paged, and only when asked for.

        A separate route because it is the expensive read: bounded by `limit`, and the counts stay on
        `/layers/candidates` so a gallery never pays for it.
        """
        row = known(code_point)
        payload, fault = corpus_source.safe(corpus_source.source_hits, row.char, limit, offset)
        if fault == "error":
            raise HTTPException(502, "The corpus index could not be read. Retry.")
        if payload is None:
            return {"code_point": row.code_point, "status": "not-loaded", "total": None,
                    "items": [], "available": 0}
        items = payload["items"]
        return {"code_point": row.code_point, "total": payload["total"],
                "total_kind": payload["total_kind"], "available": len(items),
                "items": items}

    def claim_form(edit: LayerEdit, unit_id: str, *, check: bool = False) -> None:
        """Claim a correction's form on the crop as the correction leaves it, with the box it redraws; a
        repeat claims nothing more. With `check`, refuse what the claim would refuse and write nothing."""
        if (form := _form_of(edit)) is None:
            return
        submission = {"key": f"{edit.client_id}:{edit.id}", "request": {"layer": edit.model_dump(mode="json")}}
        try:
            if check:
                store.claim_submission(**submission)
                return
            version = evidence.crop_version(unit_id, edit.image_sha256, edit.box) if edit.box else edit.crop_version
            store.set_form(**submission, actor=edit.client_id, crop=unit_id, crop_version=version, form=form)
        except LedgerError as error:
            raise HTTPException(error.status, str(error)) from error

    @api.post("/layers/units/{unit_id}")
    def correct(unit_id: str, edit: LayerEdit) -> dict[str, Any]:
        """Correct the character or the crop of one occurrence — each in its own layer.

        The layers are separate events with separate evidence: `unicode` is the encoded written
        identity, `box` is the ink the crop is cut from, and `script` follows the character layer
        because the layer is its authority.

        The evidence carries the same shape the character editor writes (`kind: character-review`,
        `snapshot`, `correction.box`), so `/atlas/reviews` reports a correction from here exactly as it
        reports one from there, and adds `layer_correction` for the layer that changed.
        """
        records = store.unit_snapshot(unit_id)
        if not records or not records[0][0].active:
            raise HTTPException(404, "This occurrence is no longer available.")
        unit, current = records[0]

        # Idempotency is decided before anything is compared with the record as it stands now. A
        # client that retries a request it never saw the answer to sends the same id with the same
        # body, and that body names the revision it was written against; answering 409 because the
        # occurrence has moved on since would make a lost response unrecoverable, and the first
        # request's answer is still the answer. The same id with a *different* body is a client bug.
        previous = store.submission_results(edit.client_id, f"layer:{edit.id}:")
        if any(row["review"]["target_id"] != unit_id for row in previous):
            raise HTTPException(409, "This submission id was already used for another occurrence.")
        if previous:
            recorded = next((json.loads(row["review"]["evidence"]) for row in previous
                             if row["field"] == "review" and row["review"]["evidence"]), {})
            if recorded.get("request") != edit.model_dump(mode="json"):
                raise StoreError("This submission id was already used for a different correction.")
            claim_form(edit, unit_id)
            correction = recorded.get("layer_correction", {})
            return {"results": previous, "duplicate": True, "resolved": bool(recorded.get("resolved")),
                    "changed": correction.get("changed", []),
                    "layers": {key: value for key, value in correction.items() if key != "changed"}}

        if edit.revision != current:
            raise HTTPException(409, "This occurrence changed. Reload it before correcting it.")
        if not _showable(store, unit):
            raise BadRequest("This occurrence has no available crop to correct.")
        digest = _source_digest(store, unit)
        if edit.image_sha256 != digest:
            raise HTTPException(409, "The source image changed. Reload this occurrence.")
        if _form_of(edit) is not None and edit.crop_version != evidence.crop_version(unit.id, digest, unit.box):
            raise HTTPException(409, "This crop was cut again. Reload it.")

        if edit.box is not None:
            page = _page(store, unit.page_id) if unit.page_id else None
            if (not page or edit.box.w <= 0 or edit.box.h <= 0 or edit.box.x < 0 or edit.box.y < 0
                    or edit.box.x + edit.box.w > page.width or edit.box.y + edit.box.h > page.height):
                raise BadRequest("The crop must stay inside the source image.")

        before = {"code_point": stored_identity(unit), "character": written_identity(unit),
                  "script": str(unit.script), "box": unit.box.model_dump() if unit.box else None}
        evidence_base = {"kind": "character-review", "request": edit.model_dump(mode="json"),
                         "issue": edit.issue, "note": edit.note, "before": before,
                         **({"kept_issue": "crop"} if edit.bad_crop else {}),
                         "snapshot": {"character": _item(store, unit, current), "image_sha256": digest},
                         "image_sha256": edit.image_sha256, "revision": current}
        requests: list[ReviewRequest] = []
        revision = edit.revision
        changed: list[str] = []
        identity: str | None = None

        if edit.box is not None and edit.box.model_dump() != before["box"]:
            requests.append(ReviewRequest(
                target_type="unit", target_id=unit_id, field="box", new=edit.box.model_dump(),
                base_revision=revision, client_id=edit.client_id, idempotency_key=f"layer:{edit.id}:box",
                evidence=json.dumps({**evidence_base, "layer": "crop", "from": before["box"],
                                     "to": edit.box.model_dump()}, ensure_ascii=False),
            ))
            revision += 1
            changed.append("crop")

        if edit.character is not None:
            identity = canonical_identity(edit.character)
            if not is_one_character(identity_text(identity)):
                raise BadRequest("A character correction is one character; a ligature is one code point too.")
            if identity != stored_identity(unit):
                requests.append(ReviewRequest(
                    target_type="unit", target_id=unit_id, field="unicode", new=identity,
                    base_revision=revision, client_id=edit.client_id,
                    idempotency_key=f"layer:{edit.id}:character",
                    evidence=json.dumps({**evidence_base, "layer": "character", "from": unit.unicode,
                                         "to": identity, "char": identity_text(identity),
                                         "jibo": refs.jibo_of(identity)},
                                        ensure_ascii=False),
                ))
                revision += 1
                changed.append("character")
                # The script of an occurrence is a fact of the character layer, so it is corrected by
                # correcting the character, not by typing a script into a unit.
                script = script_of_identity(identity_text(identity))
                if script != "unknown" and str(unit.script) != script:
                    requests.append(ReviewRequest(
                        target_type="unit", target_id=unit_id, field="script", new=str(script),
                        base_revision=revision, client_id=edit.client_id,
                        idempotency_key=f"layer:{edit.id}:script",
                        evidence=json.dumps({**evidence_base, "layer": "script", "from": str(unit.script),
                                             "to": str(script), "authority": "character layer"},
                                            ensure_ascii=False),
                    ))
                    revision += 1
                    changed.append("script")

        if not requests:
            raise BadRequest("Nothing changed: the character and the crop are already recorded that way.")

        # An explicit wrong-character correction *with a character that differs from the one on the
        # record* resolves the occurrence: the identity is now what the reviewer says it is, so the
        # record is checked rather than left flagged. Everything else stays disputed — a crop, joined
        # characters, a blank, `unclear` — and so does a wrong-character issue
        # whose character is the one already stored, which is a contradiction and not a correction.
        resolved = (edit.verdict == "wrong" and edit.issue == "character" and "character" in changed
                    and not edit.bad_crop)

        written = identity if "character" in changed else stored_identity(unit)
        correction = {
            "code_point": written if written and len(identity_text(written)) == 1 else None,
            "character": identity_text(written) if written else None,
            "box": (edit.box.model_dump() if "crop" in changed else before["box"]),
            "jibo": refs.jibo_of(written),
            "script": script_of_identity(identity_text(written)) if written else before["script"],
        }
        requests.append(ReviewRequest(
            target_type="unit", target_id=unit_id, field="review",
            new="reviewed" if edit.verdict == "match" or resolved else "disputed",
            base_revision=revision, client_id=edit.client_id, idempotency_key=f"layer:{edit.id}:review",
            evidence=json.dumps({**evidence_base, "layer": "review", "verdict": edit.verdict,
                                 "resolved": resolved,
                                 "correction": {"box": correction["box"]},
                                 "layer_correction": {"changed": changed, **correction}},
                                ensure_ascii=False),
        ))
        # A review and its claim are written apart, so the claim is checked before the review is.
        claim_form(edit, unit_id, check=True)
        results = store.record_batch(requests)
        claim_form(edit, unit_id)
        # The counts a reader sees next must be the counts after this correction, which the journal
        # stamp already says: nothing else to invalidate.

        return {"results": results, "changed": changed, "resolved": resolved, "layers": correction}

    return api
