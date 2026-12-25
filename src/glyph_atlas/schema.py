"""Records of the dataset.

Every image is addressed, never copied: a page is a IIIF image or a plain URL plus a checksum, and a
unit is a rectangle on that page. Crops are materialised only for releases. Labels sit in layers that
can be filled independently: the transcriber's text, the classification (code points, script,
variant), and the review state.

The three browsing layers retain different identities:

- Grapheme: a curated orthographic family, such as 仮 and 假.
- Character: one written character with its own encoded identity.
- Form: the exact ink of a source occurrence, represented by a Unit and its crop.

`Character.grapheme` points to the family's representative; `Unit.unicode` points
at the written character. The kana a character stands for is character data in
`Character.readings`. 字母 is character metadata in `Character.jibo`; sharing a 字母
alone does not establish a grapheme family.

"""

from __future__ import annotations

from datetime import date, datetime
from enum import StrEnum
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

from . import origin, production, style


class Licence(StrEnum):
    CC0 = "CC0-1.0"
    CC_BY_4 = "CC-BY-4.0"
    CC_BY_SA_3 = "CC-BY-SA-3.0"
    CC_BY_SA_4 = "CC-BY-SA-4.0"
    CC_BY_SA_2_1_JP = "CC-BY-SA-2.1-JP"
    CC_BY_NC_4 = "CC-BY-NC-4.0"
    CC_BY_ND_4 = "CC-BY-ND-4.0"
    CC_BY_ND_3_TW = "CC-BY-ND-3.0-TW"
    CC_BY_NC_SA_4 = "CC-BY-NC-SA-4.0"
    CC_BY_NC_ND_4 = "CC-BY-NC-ND-4.0"
    KOGL_1 = "KOGL-1"
    UNICODE = "Unicode-3.0"
    GLYPHWIKI = "GlyphWiki-License"
    MIT = "MIT"
    APACHE_2 = "Apache-2.0"
    PUBLIC_DOMAIN = "PD"
    PDM = "PDM-1.0"
    RS_NOC_CR = "RS-NOC-CR"
    BESPOKE_FREE = "bespoke-free"
    RESTRICTED = "restricted"
    UNKNOWN = "unknown"


class Box(BaseModel):
    """Pixel rectangle on the full-size page image, origin top-left."""

    x: int
    y: int
    w: int
    h: int

    def iiif_region(self) -> str:
        return f"{self.x},{self.y},{self.w},{self.h}"


class Rights(BaseModel):
    licence: Licence
    holder: str | None = None
    attribution: str
    evidence: str | None = Field(default=None, description="URL of the page that states the licence")
    checked: date | None = None
    holder_terms: Licence | None = Field(
        default=None,
        description="the holder's own statement, kept when `licence` records a reproduction of a "
        "public-domain work instead (see Document)",
    )


#: Holder statements that restrict reuse of an image. On a faithful reproduction of a public-domain
#: work they bind no one through copyright, since the reproduction has none of its own.
RESTRICTING = frozenset({
    Licence.CC_BY_NC_4, Licence.CC_BY_ND_4, Licence.CC_BY_ND_3_TW, Licence.CC_BY_NC_SA_4,
    Licence.CC_BY_NC_ND_4, Licence.RS_NOC_CR, Licence.RESTRICTED, Licence.UNKNOWN,
})

#: A document dated after this year may be a work still in copyright, and keeps its holder's terms.
PUBLIC_DOMAIN_UNTIL = 1900


class Source(BaseModel):
    id: str
    name: str
    publisher: str
    kind: Literal["character-dataset", "line-dataset", "transcription-corpus", "image-collection", "reference-table"]
    url: str
    licence: Licence
    attribution: str
    version: str | None = None
    doi: str | None = None
    released: date | None = None
    host_pages: bool = Field(
        default=True,
        description="whether the site may host whole-page photographs of this source's non-IIIF documents "
        "(docs/licensing.md, Hosted page photographs); set false to opt out the entire source",
    )
    unhosted_pages: list[str] = Field(
        default_factory=list,
        description="ids of this source's documents opted out of hosted whole-page photographs "
        "(docs/licensing.md, Hosted page photographs)",
    )
    link_pages: bool = Field(
        default=False,
        description="whether a crop's context is its holder's own whole-page image, linked at the page's "
        "HTTPS image URL, so that only the crop is hosted (docs/licensing.md, Linked page images)",
    )


#: A node of `data/vocab/production.yaml`, written as its path, e.g. `printed/type/metal/copper`.
Production = Annotated[str, AfterValidator(production.check)]

#: A node of `data/vocab/origin.yaml`: where the exemplar was made.
Origin = Annotated[str, AfterValidator(origin.check)]
#: A value of `data/vocab/style.yaml`, e.g. `regular`, `cursive` or `ming`.
Style = Annotated[str, AfterValidator(style.check)]


class Register(StrEnum):
    WABUN = "wabun"
    KANBUN = "kanbun"
    KANBUN_KUNDOKU = "kanbun-kundoku"
    SOROBUN = "sorobun"
    MIXED = "mixed"
    UNKNOWN = "unknown"


class Dating(BaseModel):
    """A date as the source states it and as an interval."""

    literal: str | None = Field(default=None, description="和暦 or other wording as written, e.g. 文政3")
    start: int | None = Field(default=None, description="earliest possible year (proleptic Gregorian)")
    end: int | None = None
    kind: Literal["composition", "copying", "publication", "impression", "unknown"] = "unknown"
    evidence: str | None = None


#: What a dated event is. `composed` dates the text itself; the others date this witness or, at
#: `scope` `work`, the work's printing history.
DateKind = Literal["composed", "copied", "colophon", "annotated", "printed", "edition", "exemplar", "produced",
                   "other"]


class DateClaim(BaseModel):
    """One attributed statement of when something about a document happened (`docs/schema.md`)."""

    model_config = ConfigDict(frozen=True)

    id: str
    document: str
    kind: DateKind
    scope: Literal["witness", "work"] = Field(description="this copy, or the work it carries")
    text: str = Field(description="the date as the source writes it, verbatim")
    start: int | None = Field(default=None, description="first year it can fall in, Western calendar (Julian, then Gregorian)")
    end: int | None = Field(default=None, description="last year it can fall in")
    precision: Literal["day", "month", "year", "years", "decade", "century", "period"]
    qualifier: Literal["circa", "before", "after"] | None = None
    uncertain: bool = False
    day: str | None = Field(default=None, description="the Western-calendar day, ISO 8601, for a dated day")
    calendar: Literal["japanese", "gregorian", "unstated"] = "unstated"
    conversion: dict[str, str] | None = Field(default=None, description="how a calendar date was read as years")
    tier: Literal["attested", "derived"]
    source: str = Field(description="id of the data/sources record")
    locator: str = Field(description="where in the source: a record URL and its field")
    note: str | None = None

    @model_validator(mode="after")
    def _ordered(self) -> DateClaim:
        if self.start is not None and self.end is not None and self.start > self.end:
            raise ValueError(f"{self.id}: starts {self.start} after it ends {self.end}")
        return self


class Document(BaseModel):
    model_config = ConfigDict(validate_assignment=True)

    id: str
    title: str
    source_refs: dict[str, str] = Field(default_factory=dict, description="upstream ids by source id")
    holder: str | None = None
    shelfmark: str | None = None
    production: Production = "unknown"
    origin: Origin = Field(default="unknown", description="where the exemplar was made, from data/vocab/origin.yaml")
    style: Style = Field(default=style.UNASSESSED, description="style of the letterforms throughout the document")
    genre: list[str] = Field(default_factory=list, description="terms from data/vocab/genre.yaml")
    text_register: Register = Register.UNKNOWN
    dating: list[Dating] = Field(default_factory=list, description="several dates may apply, e.g. composition and copying")
    hands: list[str] = Field(default_factory=list)
    image_kind: Literal["flat-reproduction", "object-photograph", "editorial-diagram", "mixed"] = Field(
        default="flat-reproduction",
        description="what the document's page images show: a flat original such as a book page or a "
        "print, a photograph of a three-dimensional object, an editorial drawing, or more than one of "
        "these. Only flat reproductions receive the public-domain reproduction rule; every other value "
        "keeps the terms it states. A table without the column reads as flat-reproduction.",
    )
    image_rights: Rights | None = None
    text_rights: Rights | None = None
    meta: dict[str, Any] = Field(default_factory=dict, description="upstream fields with no column of their own")

    @model_validator(mode="after")
    def _public_domain_reproduction(self) -> Document:
        """Record the page images of a public-domain work as public domain.

        The dataset's books are pre-modern, and a faithful photograph of a flat original is no work
        of its own (東京地判平成10年11月30日, 版画写真事件), so a holder's restriction on reusing
        the photograph carries no copyright. Where the holder states one, `licence` becomes PD and
        the statement moves to `holder_terms`. A document dated after `PUBLIC_DOMAIN_UNTIL` keeps
        its holder's terms; an undated one is taken as pre-modern, which is the dataset's scope.
        A photograph of an object and an editorial drawing are works of their own, so a document of
        those kinds keeps the terms it states. The rule runs again whenever a field is assigned, so
        rights set after construction follow it.
        """
        rights = self.image_rights
        if rights is None:
            return self
        if self.image_kind != "flat-reproduction":
            if rights.holder_terms is not None:
                self.__dict__["image_rights"] = rights.model_copy(
                    update={"licence": rights.holder_terms, "holder_terms": None}
                )
            return self
        ends = [dating.end or dating.start for dating in self.dating if dating.end or dating.start]
        if ends and max(ends) > PUBLIC_DOMAIN_UNTIL:
            if rights.holder_terms is not None:
                self.__dict__["image_rights"] = rights.model_copy(
                    update={"licence": rights.holder_terms, "holder_terms": None}
                )
            return self
        if rights.licence not in RESTRICTING:
            return self
        # Written to __dict__ so that the assignment does not run this validator again.
        self.__dict__["image_rights"] = rights.model_copy(
            update={"licence": Licence.PUBLIC_DOMAIN, "holder_terms": rights.licence}
        )
        return self


class Page(BaseModel):
    id: str
    document_id: str
    seq: int = Field(description="the page's position in its source's own order, counting from 0; every page "
                     "number shown is seq + 1. A page id keeps the source's own name or number.")
    canvas: str | None = Field(default=None, description="IIIF canvas id")
    image: str = Field(description="IIIF image service base or a direct URL of the full-size image")
    width: int
    height: int
    sha256: str | None = None
    transcription: dict[str, str] = Field(default_factory=dict, description="source id, entry id, revision")
    style: Style = Field(default=style.UNASSESSED, description="style of the letterforms on the page; unassessed takes the document's")
    image_kind: Literal["flat-reproduction", "object-photograph", "editorial-diagram"] = Field(
        default="flat-reproduction",
        description="what this page's image shows; a table without the column reads as flat-reproduction",
    )
    meta: dict[str, Any] = Field(default_factory=dict)


class PageText(BaseModel):
    """Whole-page transcription text, for pages that have no line records yet."""

    page_id: str
    source: str
    revision: str | None = None
    text_raw: str


class LineRole(StrEnum):
    MAIN = "main"
    RUBY = "ruby"
    WARIGAKI = "warigaki"
    NOTE = "note"
    MARGINAL = "marginal"
    TITLE = "title"
    OTHER = "other"


#: `Line.meta["scope"]` of the one line per page that boxes drawn on the page photo go on.
PAGE_SCOPE = "page"


class Line(BaseModel):
    id: str
    page_id: str
    seq: int
    box: Box | None = None
    vertical: bool = True
    role: LineRole = LineRole.MAIN
    text_raw: str = Field(description="transcription line as written, markup included")
    text: str = Field(description="plain text after markup removal")
    match_method: str | None = Field(default=None, description="how the box was assigned")
    match_confidence: float | None = Field(default=None, description="similarity of text and box in [0, 1]; a score, not a calibrated probability")
    meta: dict[str, Any] = Field(default_factory=dict)

    @property
    def page_scope(self) -> bool:
        """Whether this is the line that boxes drawn on the page photo go on. It spans the whole
        page and holds no transcription, so it is never a text line: not counted as one, not
        aligned against, not a sign that the page has been located."""
        return self.meta.get("scope") == PAGE_SCOPE


class UnitKind(StrEnum):
    CHAR = "char"
    SEQUENCE = "sequence"
    LIGATURE = "ligature"
    ITERATION_MARK = "iteration-mark"
    VOICING_MARK = "voicing-mark"
    PUNCTUATION = "punctuation"
    GAP = "gap"
    UNREADABLE = "unreadable"


class UnitRole(StrEnum):
    """Structural role of a unit on the page, orthogonal to `UnitKind`.

    Non-headword glyphs (such as initial labels / 聲母字, headers, headings,
    table-of-contents entries, or glosses) are kept and tagged by role rather
    than discarded. In a book that is not a dictionary, `main` is the running
    text, `warichu` a split note (割註) and `ruby` a reading beside the text (振り仮名).
    """

    HEADWORD = "headword"
    GLOSS = "gloss"
    MAIN = "main"
    WARICHU = "warichu"
    RUBY = "ruby"
    NOTE = "note"
    HEADER = "header"
    TOC = "toc"
    HEADING = "heading"
    SECTION_LABEL = "section-label"
    OTHER = "other"


class Script(StrEnum):
    """The script of a character, as the character layer states it.

    `han` is Unicode's name for the script of the kanji and is what `data/vocab/characters.tsv`
    holds. `hangul` is the Korean alphabet, its jamo and its precomposed syllables alike. `gugyeol`
    is a 구결자, which Unicode leaves unencoded and the character layer holds at its code point in
    the Hanyang private-use convention. `tangut` is the script of the Western Xia, Unicode's Tangut.
    `seal` is small seal (小篆), Unicode's Seal: a seal character is a character of its own and a form
    of the grapheme of the Han character it became.
    """

    HIRAGANA = "hiragana"
    HENTAIGANA = "hentaigana"
    KATAKANA = "katakana"
    HAN = "han"
    HANGUL = "hangul"
    GUGYEOL = "gugyeol"
    TANGUT = "tangut"
    SEAL = "seal"
    SYMBOL = "symbol"
    LATIN = "latin"
    UNKNOWN = "unknown"


class VariantRef(BaseModel):
    scheme: Literal["mj", "ivs", "glyphwiki", "local"]
    id: str
    version: str | None = Field(default=None, description="registry version the id was taken from")


class Ligature(BaseModel):
    """Two kana set as one character: the characters it is made of and what they read as.

    合略仮名 such as 𪜈 (ト + モ) are one encoded identity made of two characters. The relation is
    not the grapheme relation and not the 字母 relation: the components are characters of their own,
    and the ligature is not a form of either. It is stated by `data/vocab/ligatures.yaml`, because a
    Unicode name states it for ゟ and not for 𪜈, whose name is `CJK UNIFIED IDEOGRAPH-2A708`.

    `components` are code points, as everywhere else in the layer, in writing order.
    """

    components: list[str] = Field(description="the characters the ligature is made of, in writing order")
    reading: str | None = Field(default=None, description="what the components read as together")
    kind: Literal["katakana-ligature", "hiragana-ligature"] = "katakana-ligature"
    evidence: str | None = Field(default=None, description="what states the pair, one line")


class Character(BaseModel):
    """One encoded character: the middle layer of the three.

    A row of `data/vocab/characters.tsv`, keyed by its code point, which is the Unicode scalar value
    and needs no id of its own. The row states what the character *is*: its name, script, block, the
    age of the assignment, the 字母 it derives from, what it reads as, the grapheme it is a form of,
    and the characters it is confusable with. Nothing here is a property of one written occurrence,
    so no unit and no crop repeats it.

    A form that is two kana set as one character carries `ligature`, the characters it is made of:
    ゟ is not a form of よ or of り, it is made of them, and 𪜈 is ト and モ set as one character.

    `script` is `schema.Script`, and hentaigana is one of its values: a hentaigana is a kana form
    Unicode encodes under that name, not a script of its own.

    `jibo` can name several derivations. `grapheme` names the representative of
    an explicitly curated family; it never replaces the character's own identity.
    Kana families follow the vocabulary, while cited Japanese old/new orthographic
    pairs can share a family. Unstated characters represent themselves.

    """

    code_point: str = Field(description="U+XXXX, or a space-separated sequence of such code points")
    char: str = Field(description="the character itself")
    name: str | None = Field(default=None, description="the Unicode name, as UnicodeData.txt states it")
    alias: str | None = Field(default=None, description="a second name for the same code point, such as an MJ figure name")
    script: Script = Script.UNKNOWN
    category: str | None = Field(default=None, description="the Unicode general category, e.g. Lo")
    age: str | None = Field(default=None, description="the Unicode version that assigned the code point, e.g. 18.0")
    block: str | None = Field(default=None, description="the Unicode block name")
    jibo: list[str] = Field(default_factory=list, description="字母, the kanji the form derives from; empty when the form has none")
    readings: list[str] = Field(default_factory=list, description="what the character reads as, historical spelling kept; empty when it is not a kana")
    grapheme: str | None = Field(default=None, description="the representative code point of the curated grapheme family; null means itself")
    confusables: list[str] = Field(default_factory=list, description="code points Unicode's confusables table pairs this one with, both directions")
    ligature: Ligature | None = Field(default=None, description="the characters this one is made of, when it is two kana set as one; null when it is not a ligature")
    variants: list[VariantRef] = Field(default_factory=list, description="MJ, IVS, GlyphWiki or local shape ids")


class Classification(StrEnum):
    UNASSESSED = "unassessed"
    IDENTIFIED = "identified"
    AMBIGUOUS = "ambiguous"
    UNENCODED = "unencoded"
    UNIDENTIFIED = "unidentified"


class Candidate(BaseModel):
    """One scored alternative for a unit's code point."""

    unicode: str
    p: float
    jibo: str | None = None


class Confidence(BaseModel):
    detection: float | None = None
    segmentation: float | None = None
    text: float | None = None
    jibo: float | None = None
    model: str | None = Field(default=None, description="model and checkpoint that produced the scores")


class ReviewState(StrEnum):
    MACHINE = "machine"
    TRANSCRIBER = "transcriber"
    REVIEWED = "reviewed"
    DOUBLE_REVIEWED = "double-reviewed"
    ADJUDICATED = "adjudicated"
    DISPUTED = "disputed"
    REJECTED = "rejected"


#: Fields a unit had in an earlier schema version, with the value each held when unused. A record
#: written then still carries them; one that holds that value reads as without it, and one that holds
#: anything else is refused, so nothing it said is dropped unread. The form a crop is written in is a
#: claim of the assertion ledger now (`review.crop_forms`), and `scripts/migrate_written_forms.py`
#: moves a dataset's written forms there; a crop's MJ, IVS or GlyphWiki shape id names that form
#: (`glyph_atlas.representation`).
RETIRED_UNIT_FIELDS: dict[str, Any] = {"written_form": None, "variants": []}


class Unit(BaseModel):
    """One graphic unit on a page: usually a character, sometimes a ligature or a mark."""

    model_config = ConfigDict(extra="forbid")

    @model_validator(mode="before")
    @classmethod
    def _retired_fields(cls, data: Any) -> Any:
        if not isinstance(data, dict) or not RETIRED_UNIT_FIELDS.keys() & data.keys():
            return data
        data = dict(data)
        for name, unused in RETIRED_UNIT_FIELDS.items():
            if name in data and data.pop(name) not in (unused, None):
                raise ValueError(f"{name} is no field of a unit any more; move it with scripts/migrate_written_forms.py")
        return data

    id: str
    document_id: str | None = Field(default=None, description="set on every unit, so that a standalone crop still reaches its rights")
    page_id: str | None = Field(default=None, description="null for a standalone crop with no page placement")
    line_id: str | None = None
    seq: int | None = Field(default=None, description="position in the line, 0-based")
    box: Box | None = Field(default=None, description="rectangle on the page image; null for a standalone crop")
    crop: str | None = Field(default=None, description="URL or archive path of a standalone crop image")
    crop_sha256: str | None = None
    kind: UnitKind = UnitKind.CHAR
    role: UnitRole | None = Field(
        default=None,
        description="structural role on the page (e.g. headword, section-label, gloss); null when unspecified",
    )
    granularity: Literal["char", "sequence", "block"] = "char"
    text_source: str | None = Field(default=None, description="the transcriber's string for this unit")
    unicode: str | None = Field(
        default=None,
        description="code point sequence naming the character layer, e.g. U+1B002 or U+304B U+3099; "
        "U+1B127 and U+30CD are two characters, so the code point is what says which one was written",
    )
    classification: Classification = Classification.UNASSESSED
    script: Script = Script.UNKNOWN
    style: Style = Field(default=style.UNASSESSED, description="style of this unit's letterforms; unassessed takes the page's")
    candidates: list[Candidate] = Field(default_factory=list, description="scored alternatives when classification is ambiguous")
    antecedent_ids: list[str] = Field(default_factory=list, description="units an iteration mark repeats")
    group_id: str | None = Field(default=None, description="連綿 group this unit belongs to")
    voicing: Literal["none", "dakuten", "handakuten"] | None = Field(
        default=None, description="mark actually present on the page"
    )
    method: Literal["import", "detect-align", "detect", "manual"] = "import"
    confidence: Confidence | None = None
    review: ReviewState = ReviewState.MACHINE
    upstream: dict[str, str] = Field(default_factory=dict, description="source id and upstream identifier")
    active: bool = Field(default=True, description="false once a split or merge retired this unit")
    split_into: list[str] = Field(default_factory=list)
    merged_into: str | None = None
    meta: dict[str, Any] = Field(
        default_factory=dict,
        description="fields with no column of their own, such as the audit sample a unit belongs to",
    )


class Group(BaseModel):
    """Several units joined by continuous strokes (連綿)."""

    id: str
    page_id: str
    box: Box
    unit_ids: list[str]


class Ruby(BaseModel):
    """One reading field of a 振り仮名, with the units of the base it stands over (`glyph_atlas.rubies`)."""

    id: str
    page_id: str
    line_id: str
    base: str = Field(description="the base as typed, without what a 見せ消ち strikes out")
    base_start: int | None = Field(default=None, description="offset of the base's first character in the line's text_raw")
    base_end: int | None = Field(default=None, description="offset after the base's last character")
    base_unit_ids: list[str] = Field(default_factory=list, description="the units placed for the base, in reading order")
    side: Literal["right", "left"] = Field(description="right, a reading; left, a 左訓, often a gloss or a second language")
    text: str = Field(description="the reading as typed, spaces kept")
    reading: str = Field(description="spaces removed and katakana mapped to hiragana; historical kana kept")
    span: Literal["mono", "group"] = Field(description="mono when the base is one character; group when one reading covers a run")
    source: Literal["振り仮名", "ルビ", "迎え仮名", "legacy"] = Field(description="the markup: a bracket's name, or legacy for base（reading）")
    placement: Literal["unchecked", "checked"] = Field(
        default="unchecked", description="whether a reviewer saw the ruby on the page over these units")


class Review(BaseModel):
    """One reviewer's decision, appended to the review log."""

    id: str
    target_type: Literal["unit", "line", "page", "document", "group"] = "unit"
    target_id: str
    field: str
    old: Any = None
    new: Any = None
    role: Literal["model", "transcriber", "reviewer", "adjudicator"]
    actor: str | None = Field(default=None, description="model name or anonymous reviewer id")
    evidence: str | None = None
    at: datetime
