"""Character catalogue, bounded image crops and durable visual review rounds."""

from __future__ import annotations

import hashlib
import io
import json
import logging
import random
import re
import threading
import unicodedata
from collections import Counter
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any, Literal
from urllib.parse import quote, urlsplit
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, HTTPException, Query
from fastapi.responses import JSONResponse, Response
from PIL import Image
from pydantic import BaseModel, ConfigDict, Field

from .. import ainu_geometry, drawn_forms, evidence, images, recorded_terms, refs
from .. import production as production_metadata
from .. import style as style_module
from ..clusters import is_one_character
from ..context import CONTEXT_REACH, reach
from ..damage import damage_fields
from ..production import production_info
from ..representation import TEXT_LONGEST, described, is_sequence
from ..schema import Box, ReviewState, Script, Unit
from . import ledger, quiz_shapes, quiz_suspects, status
from .request_cache import file_stamp, memoize
from .store import SEEN, BadRequest, ReviewRequest, Store

_IMAGE_SLOTS = threading.BoundedSemaphore(2)
CONFIRMED = {ReviewState.REVIEWED, ReviewState.DOUBLE_REVIEWED, ReviewState.ADJUDICATED}


def transcription(unit: Unit) -> str:
    """What the transcriber wrote for a unit, in NFC."""
    return unicodedata.normalize("NFC", unit.text_source or "").strip()


def review_state(decision: str | None) -> str:
    if decision in CONFIRMED:
        return "checked"
    if decision == ReviewState.DISPUTED:
        return "flagged"
    return "pending"


#: The value of a `seen` event that records a skip: shown in a round, and not judged.
SKIPPED = "skipped"
#: How long a crop a reviewer skipped stays out of that reviewer's own rounds.
SKIP_REST = timedelta(days=3)
_UNDO = "undo of "


def seen_boxes(events: Iterable[Any]) -> dict[str, dict | None]:
    """The box each unit was last shown in a quiz round without being flagged, oldest event first.

    A later `seen` event with no value is the undo of a round, and the unit is pending again. The box
    is kept because a crop that moved since is a different crop, and it has not been seen.
    """
    boxes: dict[str, dict | None] = {}
    skips: set[str] = set()
    for event in events:
        if event.field != SEEN:
            continue
        if event.new == SKIPPED:
            skips.add(event.id)
            continue
        if not event.new:
            if (event.evidence or "").removeprefix(_UNDO) not in skips:
                boxes.pop(event.target_id, None)
            continue
        try:
            boxes[event.target_id] = json.loads(event.evidence or "{}").get("box")
        except ValueError:
            continue
    return boxes


def skip_marks(events: Iterable[Any]) -> dict[str, dict[str, list[tuple[datetime, dict | None]]]]:
    """Every skip of each unit that still stands, by reviewer: when, and at which box.

    A skip is a `seen` event whose value is `skipped`: the reader was shown the crop and could not
    judge it. It is no decision and changes nothing about the unit. The undo of its round takes that
    one skip back, and an earlier skip by the same reviewer still stands.
    """
    marks: dict[str, dict[str, dict[str, tuple[datetime, dict | None]]]] = {}
    owners: dict[str, tuple[str, str]] = {}
    for event in events:
        if event.field != SEEN:
            continue
        if event.new == SKIPPED:
            try:
                box = json.loads(event.evidence or "{}").get("box")
            except ValueError:
                box = None
            actor = event.actor or ""
            marks.setdefault(event.target_id, {}).setdefault(actor, {})[event.id] = (event.at, box)
            owners[event.id] = (event.target_id, actor)
        elif not event.new and (event.evidence or "").startswith(_UNDO):
            undone = event.evidence.removeprefix(_UNDO)
            if undone in owners:
                target, actor = owners.pop(undone)
                marks[target][actor].pop(undone, None)
    return {target: {actor: list(skips.values()) for actor, skips in actors.items() if skips}
            for target, actors in marks.items() if any(actors.values())}


def reviewed_targets(events: Iterable[Any]) -> set[str]:
    """Units with a standing review from the character inspector (`/atlas/characters`, `/layers/units`).

    Only a `review` event whose evidence carries `kind: character-review` counts; a round's own
    `visual-quiz` verdict is a different question. An `undo of <event id>` event names the review it
    takes back, the same mark `Store` writes for any reversed decision.
    """
    reviews: dict[str, str] = {}
    undone: set[str] = set()
    for event in events:
        if event.field != "review":
            continue
        evidence = getattr(event, "evidence", None)
        if isinstance(evidence, str) and evidence.startswith("undo of "):
            undone.add(evidence[len("undo of "):])
            continue
        try:
            kind = json.loads(evidence or "{}").get("kind")
        except ValueError:
            continue
        if kind == "character-review":
            reviews[event.id] = event.target_id
    return {target for event_id, target in reviews.items() if event_id not in undone}


def grapheme_of(text: str) -> str | None:
    """The grapheme a label is filed under: its family's representative code point, or, for a label
    with no family (a symbol, ツ + U+309A), its own code points. A sequence the character layer
    holds (𛂞 + U+3099) is filed under its family like a character. Publication writes the same value."""
    if not text:
        return None
    own = " ".join(refs.to_code_points(text))
    return refs.grapheme(own) or own


GRAPHEME_KEY = r"^U\+[0-9A-F]{4,6}( U\+[0-9A-F]{4,6})*$"


def grapheme_key(value: str | None) -> str | None:
    """A grapheme's key as a request names it, upper-cased with single spaces, or None when it names none."""
    key = " ".join((value or "").upper().split())
    if key and (not re.fullmatch(GRAPHEME_KEY, key)
                or any(point > 0x10FFFF or 0xD800 <= point <= 0xDFFF for point in (int(one.removeprefix("U+"), 16) for one in key.split(" ")))):
        raise BadRequest("Invalid grapheme.")
    return key or None


def grapheme_members(key: str) -> list[str]:
    """The characters a grapheme is written as, by the character table: は's family is は, ハ and its
    hentaigana. A key that names no family is its own text alone, and so is one that names a family's
    member: its round is that member's, as on the hosted site."""
    key = grapheme_key(key) or ""
    info = refs.grapheme_info(key) if refs.grapheme(key) == key else None
    # The family's head first, as the character table lists its members.
    return [member["char"] for member in info["members"]] if info else [refs.from_code_points(key.split(" "))]


def single_character(text: str) -> bool:
    """One encoded character with its marks or one complete ideographic description."""
    return described(text) if is_sequence(text) else is_one_character(text)


def review_priority(unit: Unit) -> int:
    """Put measured uncertainty first; a sole transcription candidate is not confidence."""
    confidence = unit.confidence
    scores = [value for value in (confidence.text, confidence.segmentation)
              if value is not None] if confidence else []
    if scores and min(scores) < 0.9:
        return 0
    if scores and min(scores) >= 0.99:
        return 2
    return 1


#: The gallery group of a unit no one has read yet, by the script it was filed under.
SCRIPT_GROUPS = {Script.HIRAGANA: "kana", Script.HENTAIGANA: "kana", Script.KATAKANA: "kana", Script.HAN: "kanji",
                 Script.HANGUL: "hangul", Script.GUGYEOL: "gugyeol", Script.TANGUT: "tangut", Script.SEAL: "seal"}


def unread(unit: Unit) -> bool:
    """Whether a unit is a box no one has read yet: no transcription and no written character."""
    return not transcription(unit) and not written_identity(unit)


def character_group(unit: Unit) -> str:
    shown = written_identity(unit) or transcription(unit)
    if not shown:
        return SCRIPT_GROUPS.get(unit.script, "other")
    if unit.script is Script.SEAL and unit.meta.get("label_scope") == "grapheme":
        return "seal"
    if described(shown):
        return "kanji"
    # A drawn form is of the category of the grapheme it writes.
    char = drawn.written_for if (drawn := drawn_forms.drawn(shown)) else shown[0]
    # An iteration mark (踊り字) takes the group of its script.
    if char in refs.ITERATION_MARK_CATEGORIES:
        return refs.ITERATION_MARK_CATEGORIES[char]
    name = unicodedata.name(char, "") if char else ""
    if name.startswith(("HIRAGANA", "KATAKANA", "HENTAIGANA")):
        return "kana"
    if "HANGUL" in name or name.startswith(("PARENTHESIZED KOREAN", "CIRCLED KOREAN")):
        return "hangul"
    # 구결자 have no Unicode name; they are tested by their Hanyang private-use code point instead.
    if char and 0xF67E <= ord(char) <= 0xF77C:
        return "gugyeol"
    # Python names no Tangut ideograph, so the Tangut blocks decide (Khitan lies between them).
    if char and (ord(char) == 0x16FE0 or 0x17000 <= ord(char) <= 0x18AFF or 0x18D00 <= ord(char) <= 0x18DFF):
        return "tangut"
    # Small seal is one block, which Python may not name either.
    if char and 0x3D000 <= ord(char) <= 0x3FC3F:
        return "seal"
    return "kanji" if name.startswith("CJK") else "other"


#: The key the alignment-repair pass writes into `Unit.meta` (`glyph_atlas.repair.META_KEY`).
REPAIR_KEY = "alignment_repair"


def repair_of(unit: Unit) -> dict[str, Any] | None:
    """What the alignment-repair pass recorded about this occurrence, or `None` when it did not.

    A unit whose alignment was mended carries ``meta["alignment_repair"]``. Its own record says
    whether the pass was sure of the mended box, and a reader has to be able to see that: a crop
    that the pass could not vouch for is worth less than one it never touched, and nothing about it
    is a person's decision.
    """
    recorded = (unit.meta or {}).get(REPAIR_KEY)
    return recorded if isinstance(recorded, dict) else None


def repair_metadata(unit: Unit) -> dict[str, Any] | None:
    """The repair record reduced to what a view needs to mark uncertainty.

    `quiz` false is the pass saying a person should not be shown this crop as a quiz candidate; the
    reason is the point of the flag, because a view that hides a crop has to be able to say what the
    pass could not decide about it. Nothing here is a review state: a mended unit is still a machine
    placement, so it stays out of every human count. `None` means the pass did not touch this unit,
    and then the answer says nothing at all rather than saying "fine".
    """
    recorded = repair_of(unit)
    if recorded is None:
        return None
    return {
        "status": recorded.get("status"),
        "machine": bool(recorded.get("machine", True)),
        "verified": bool(recorded.get("verified", False)),
        "reliable": bool(recorded.get("reliable", False)),
        "withheld": bool(recorded.get("withheld", False)),
        "quiz": bool(recorded.get("quiz", True)),
        "reason": recorded.get("reason"),
    }


def repair_withheld(unit: Unit) -> bool:
    """Whether the repair pass withheld this occurrence from a quiz.

    Only an explicit `quiz: false` withholds. A unit the pass never touched, a unit it mended
    confidently, and a repaired unit a person has since settled are all quiz candidates: the flag is
    the pass's own statement about one crop, not a verdict on the character.
    """
    recorded = repair_of(unit)
    return bool(recorded and recorded.get("quiz") is False)


#: The CJK compatibility ideographs. NFC maps each to its unified twin, but here each is a character
#: of its own with its own row in the character layer, so identity text keeps it as written.
_COMPATIBILITY_IDEOGRAPHS = ((0xF900, 0xFAFF), (0x2F800, 0x2FA1F))


def _compose(text: str) -> str:
    """NFC, except that a compatibility ideograph stays the character it is."""
    parts: list[str] = []
    run: list[str] = []
    for char in text:
        if any(low <= ord(char) <= high for low, high in _COMPATIBILITY_IDEOGRAPHS):
            parts.append(unicodedata.normalize("NFC", "".join(run)))
            parts.append(char)
            run = []
        else:
            run.append(char)
    parts.append(unicodedata.normalize("NFC", "".join(run)))
    return "".join(parts)


def identity_text(value: str) -> str:
    """The characters a written identity names, composed: notation read out, or the input as it stands.

    One helper for both sides of a search, so a query and a recorded identity arrive at the same
    shape by the same route. An explicit `U+XXXX` — or several of them separated by spaces, which is
    how a character written with a combining mark is recorded — is read into characters; anything
    else is kept literally, so `A` is the letter and `1` is the digit rather than U+000A and U+0001.
    NFC then makes one character of either spelling of a voiced kana, so が, U+304C and か + U+3099
    are one value without any of them being re-encoded. A compatibility ideograph is the exception
    NFC would get wrong: U+FA10 is not U+585A, so it is kept. The halves of a くの字点 are the whole
    mark (`refs.fold_kunoji`).

    The notation is recognised before any case folding: upper-casing first would turn the `u` of
    `u+2a708` into a `U`, which is harmless, but it would also rewrite the hex digits of a literal
    query, so the points are matched case-insensitively as they are written instead.
    """
    term = value.strip()
    points = term.split()
    if points and all(point[:2].upper() == "U+" for point in points):
        try:
            # Base 16 explicitly: `base=0` reads only `0x`-prefixed literals and raises on `2A708`,
            # which would make every `U+XXXX` query match nothing at all.
            text = "".join(chr(int(point[2:], 16)) for point in points)  # noqa: FURB166
            return refs.fold_kunoji(_compose(text))
        except ValueError:
            return refs.fold_kunoji(_compose(term))
    return refs.fold_kunoji(_compose(term))


def search_term(q: str) -> str:
    """What a query asks for, as the characters it names, in NFC."""
    return identity_text(q)


def written_identity(unit: Unit) -> str:
    """The character a unit is recorded as having been written with, as characters, in NFC.

    `Unit.unicode` is the written identity and is the field a search for one character has to reach.
    A unit that carries no `unicode` falls back to its transcription when that is one character, which
    is a base and its marks when the source wrote a voiced kana as two code points.
    """
    recorded = (unit.unicode or "").strip()
    if recorded:
        return identity_text(recorded)
    return identity_text(one_character(transcription(unit)))


def one_character(text: str) -> str:
    """Keep one written character, including its marks or its full ideographic description."""
    return text if single_character(text) else ""


def canonical_identity(value: str) -> str:
    """The stored form of a written identity: `"𪜈"` and `"U+2A708"` both answer `"U+2A708"`.

    The same rule the layers route applies, stated here because a round names a written identity and
    the two must agree: an identity typed as a character and one pasted as a code point are one
    correction, not two. A character written with combining marks keeps its sequence, in the order it
    was written.
    """
    points = identity_text(value).split()
    if not points:
        raise BadRequest("A character correction needs a character or a code point.")
    return " ".join(refs.to_code_points(points[0])) if len(points) == 1 else " ".join(points)


def stored_identity(unit: Unit) -> str | None:
    """The identity already recorded on a unit, canonically spelled, or `None` when it has none.

    A recorded identity is read as the code points it is, not parsed like typed input: U+3000 is
    whitespace, and parsing it would leave nothing to compare a correction with.
    """
    if unit.unicode and unit.unicode.strip():
        return " ".join(point.upper() for point in unit.unicode.split())
    written = written_identity(unit)
    return " ".join(refs.to_code_points(written)) if written else None


def kana_of(identity: str) -> str | None:
    """The kana a character stands for, when the character layer states one.

    A kana with one stated value stands for that (リ for り), a ligature for its components (𪜈 for
    とも), and a kanji, which the layer gives no kana, for itself. A character with several stated
    values (𛄝: ん, む, も) stands for none of them alone.
    """
    character = refs.character(" ".join(refs.to_code_points(identity))) if identity else None
    if character is None:
        return None
    if character.ligature and character.ligature.reading:
        return refs.to_hiragana(character.ligature.reading)
    if len(character.readings) == 1:
        return character.readings[0]
    if not character.readings and character.script == Script.HAN:
        return character.char
    return None


def script_of_identity(text: str) -> str:
    """The script of a written identity: that of its base character, whatever marks it carries."""
    if described(text):
        return str(Script.HAN)
    if is_one_character(text):
        script = refs.script_of(text)
        if script != Script.UNKNOWN:
            return str(script)
    base = "".join(char for char in text if not unicodedata.combining(char))
    return str(refs.script_of(base)) if len(base) == 1 else "unknown"


def is_space_identity(text: str) -> bool:
    """Whether a written identity is only whitespace, which has no glyph to review or to find.

    The corpus records 1,220 U+3000 and 5 U+0020 units. They are real records and
    are kept, but they are not reviewable characters: their crops all show the same blank paper and a
    search for a space is a search for nothing.
    """
    return bool(text) and not text.strip()


def matches(records: list[tuple[Unit, int]], q: str) -> list[tuple[Unit, int]]:
    """The units recorded as having been written with the character the query names.

    The match is exact and on the written identity, which is what makes the answer trustworthy: a
    search for one character does not silently widen to every form that shares its kana or its
    字母. `refs.search` answers a different question — what the character layer knows about a kana
    — and is deliberately not used here.
    """
    wanted = search_term(q)
    if not wanted:
        return []
    return [(unit, revision) for unit, revision in records
            if written_identity(unit) == wanted]



def crop_bounds(image: Image.Image, box: Box | tuple[float, ...] | None,
                context: bool = False) -> tuple[int, int, int, int]:
    """The source pixels a crop is drawn from: the same bounds the thumbnail actually cuts.

    One function for the crop that is drawn and the region that is highlighted, because two
    derivations of the same rectangle is how a highlight drifts off its character: the crop is cut
    from the source image in source pixels, while a box recorded against the page is in page pixels,
    and an image cached at another size than its page makes those two different. Everything that
    needs to agree goes through here.
    """
    if box is None:
        return (0, 0, image.width, image.height)
    if isinstance(box, Box):
        x, y, w, h = box.x, box.y, box.w, box.h
    else:
        x, y, w, h = box
    bounds = reach(x, y, w, h, image.width, image.height, CONTEXT_REACH if context else (0.08, 0.08))
    if bounds[2] <= bounds[0] or bounds[3] <= bounds[1]:
        raise ValueError("The crop falls outside the image.")
    return bounds


def _pixels(path: Path) -> tuple[bool, tuple[int, int] | None]:
    """Whether a file is a whole image, and its size: header and end marker only, never a decode."""
    try:
        with Image.open(path) as image:
            size = image.size
            # The format decides what "whole" means, and it is read before the check rather than
            # assumed: the cache holds whatever a holder serves, and a PNG, GIF or WebP that is
            # perfectly good does not end with a JPEG's marker.
            kind = image.format
            image.verify()
    except (OSError, ValueError, Image.DecompressionBombError):
        return False, None
    if kind == "JPEG":
        try:
            total = path.stat().st_size
            with open(path, "rb") as handle:
                if total >= 2:
                    handle.seek(total - 2)
                    if handle.read(2) != b"\xff\xd9":
                        # A JPEG that does not end with its end-of-image marker is a download that
                        # stopped early. `verify()` accepts one — it checks the structure it can
                        # reach and reports nothing about the bytes that never arrived — while the
                        # decode that draws the crop raises, which is how a truncated cache file
                        # became a 500 in the reviewer. Two bytes read is the cost of not being
                        # surprised, and it is only read for the format that has such a marker.
                        return False, None
        except OSError:
            return False, None
    return True, size


def _checked_pixels(path: str, stamp: int) -> tuple[bool, tuple[int, int] | None]:
    """Keep completed image checks across restarts, keyed by file modification time."""
    # Hundreds of catalogue pages may live on a mounted Windows disk. Reopening
    # all of them before serving the first crop makes a cold start take minutes.
    key = hashlib.sha256(f"{path}\0{stamp}".encode()).hexdigest()
    target = images.cache_root() / "image-metadata-v1" / key[:2] / f"{key}.json"
    try:
        record = json.loads(target.read_text())
        valid, size = record["valid"], record["size"]
        if isinstance(valid, bool) and (size is None or (
                isinstance(size, list) and len(size) == 2
                and all(isinstance(n, int) and n > 0 for n in size))):
            return valid, tuple(size) if size else None
    except (OSError, ValueError, KeyError, TypeError):
        pass
    result = _pixels(Path(path))
    # A cache failure must never prevent displaying an otherwise valid image.
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        from .media import MediaCache
        MediaCache._write(target, json.dumps({"valid": result[0], "size": result[1]}).encode())
    except OSError:
        pass
    return result


@lru_cache(maxsize=4096)
def readable_image(path: str, stamp: int) -> bool:
    """Whether a cached file is an image a viewer can draw, judged once per content and change.

    A cache can hold a file a download left truncated, or one that is not an image at all, and a
    cache hit is not evidence that the bytes are usable. The check reads the header and the end
    marker and decodes nothing, so it stays cheap next to drawing the crop.

    Bounded by construction. The cache is keyed by the file's own path and modification time, so a
    file is judged once however many occurrences point at it, and a replaced file is judged again
    because its stamp moved.
    """
    return _checked_pixels(path, stamp)[0]


@lru_cache(maxsize=4096)
def image_size(path: str, stamp: int) -> tuple[int, int] | None:
    """The pixel size of a cached image, or `None` when it is not one a viewer can draw.

    The check `readable_image` makes and the header read `page_image` needs are the same read, so
    they are one function and one cache: a caller that asks for the size has already asked whether
    the file is a whole image.
    """
    return _checked_pixels(path, stamp)[1]


_LOSSLESS_FORMATS = frozenset({"PNG", "TIFF", "BMP", "GIF"})


def _is_bilevel_l(image: Image.Image) -> bool:
    """True when a lossless-container grayscale image holds only pure black/white (0 and/or 255)."""
    if image.mode != "L" or image.format not in _LOSSLESS_FORMATS:
        return False
    hist = image.histogram()
    return all(count == 0 for value, count in enumerate(hist) if value not in (0, 255))


@lru_cache(maxsize=3)
def decoded_image(path: str, stamp: int, matte: str | None = "white") -> Image.Image:
    """Reuse nearby crops without repeatedly decoding the same manuscript image.

    Genuine bilevel scans stay in mode `"1"` so display crops encode as lossless WebP
    instead of lossy RGB. Lossy containers (such as JPEG) are never thresholded, and any
    `tRNS` transparency metadata is stripped so bilevel outputs stay opaque.
    """
    with Image.open(path) as image:
        if matte and image.has_transparency_data:
            # A masked crop still stores the original scan under its transparent pixels.
            rgba = image.convert("RGBA")
            paper = Image.new("RGB", rgba.size, matte)
            paper.paste(rgba, mask=rgba.getchannel("A"))
            return paper
        if image.mode == "1":
            copy = image.copy()
            copy.info.pop("transparency", None)
            return copy
        if _is_bilevel_l(image):
            bilevel = image.point(lambda v: 255 if v else 0, mode="1")
            bilevel.info.pop("transparency", None)
            return bilevel
        return image.convert("RGB")


@lru_cache(maxsize=256)
def thumbnail(path: str, stamp: int, box: tuple[float, ...] | None, context: bool) -> bytes:
    """Two workers share a cache of three source images and 256 small JPEG crops."""
    with _IMAGE_SLOTS:
        image = decoded_image(path, stamp)
        if box:
            # The same bounds `crop_bounds` reports to the client, so the crop and the outline over
            # it are the same rectangle rather than two derivations that can drift apart.
            image = image.crop(crop_bounds(image, box, context))
        else:
            image = image.copy()
        if image.mode != "RGB":
            image = image.convert("RGB")
        image.thumbnail((640, 640) if context else (240, 280), Image.Resampling.LANCZOS)
        output = io.BytesIO()
        image.save(output, format="JPEG", quality=88)
        return output.getvalue()


class Answer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    revision: int = Field(ge=0)
    image_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    verdict: Literal["match", "wrong", "unsure"]
    issue: Literal["character", "crop", "merged", "blank", "removed", "unclear", "other"] | None = None
    #: The characters a joined crop holds, as the reviewer typed or chose them.
    correction: str | None = Field(default=None, max_length=32)
    #: The written identity the reviewer says this crop is, as a character or a `U+XXXX` sequence.
    character: str | None = Field(default=None, max_length=32)
    #: The box is wrong too, beside a wrong or joined character: the crop stays reported for it.
    bad_crop: bool = False


class Seen(BaseModel):
    """A crop the round showed and the reviewer left unflagged: seen, and nothing more."""

    model_config = ConfigDict(extra="forbid")
    id: str
    #: The crop's revision when the round was dealt.
    revision: int | None = Field(default=None, ge=0)
    image_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    #: The crop image the round showed. `image_sha256` names the page for a crop drawn from its page,
    #: so this is what tells a re-cut crop from the one the reader saw.
    image: str | None = Field(default=None, max_length=256)


class Round(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: UUID
    client_id: str = Field(min_length=1, max_length=128)
    #: The grapheme the round was dealt for; every crop it names is one of its characters.
    grapheme: str = Field(pattern=GRAPHEME_KEY, max_length=256)
    answers: list[Answer] = Field(default_factory=list, max_length=4096)
    #: The crops left unflagged. They are not answers: a crop nobody marked is not a confirmation,
    #: so it is recorded as seen, which keeps it out of the next round and out of every count.
    seen: list[Seen] = Field(default_factory=list, max_length=4096)
    #: The crops the reviewer skipped: shown and not judged. They are recorded against the reviewer, so
    #: the crop goes to other reviewers first and comes back to this one only after `SKIP_REST`.
    skipped: list[Seen] = Field(default_factory=list, max_length=4096)


class CorrectedCrop(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(min_length=1, max_length=512)
    revision: int = Field(ge=0)
    #: A crop names its page image; a corpus glyph, which this service does not hold, its source revision.
    image_sha256: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    source_revision: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")


class Correction(BaseModel):
    """Crops a reader selected in the collection view, all given one written character at once."""

    model_config = ConfigDict(extra="forbid")
    id: UUID
    client_id: str = Field(min_length=1, max_length=128)
    character: str = Field(min_length=1, max_length=32)
    crops: list[CorrectedCrop] = Field(min_length=1, max_length=144)


class Undo(BaseModel):
    model_config = ConfigDict(extra="forbid")
    client_id: str = Field(min_length=1, max_length=128)


class CharacterEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: UUID
    client_id: str = Field(min_length=1, max_length=128)
    revision: int = Field(ge=0)
    image_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    verdict: Literal["match", "wrong", "unsure"]
    issue: Literal["character", "crop", "merged", "blank", "removed", "unclear", "other"] | None = None
    #: The characters a joined crop holds, as the reviewer typed or chose them.
    correction: str | None = Field(default=None, max_length=32)
    note: str = Field(default="", max_length=2000)
    box: Box | None = None
    #: The box is wrong too, beside a wrong or joined character: the crop stays reported for it.
    bad_crop: bool = False


class DamageEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: UUID
    client_id: str = Field(min_length=1, max_length=128)
    damage_revision: int = Field(ge=0, strict=True)
    marked: bool = Field(strict=True)


class ReopenEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: UUID
    client_id: str = Field(min_length=1, max_length=128)
    revision: int = Field(ge=0)


class StyleEdit(BaseModel):
    """A reviewer's style for one crop; `unassessed` clears it, so the crop takes its page's or document's."""

    model_config = ConfigDict(extra="forbid")
    id: UUID
    client_id: str = Field(min_length=1, max_length=128)
    revision: int = Field(ge=0)
    style: str = Field(min_length=1, max_length=64)


class ClaimMember(BaseModel):
    """One value of a claim: an entity it names, or a typed value, with its confidence."""

    model_config = ConfigDict(extra="forbid")
    object: str | None = Field(default=None, min_length=1, max_length=128)
    #: A listed value, or a typed one such as a gloss (`{"gloss": "herring"}`); the catalogue checks which.
    value: str | dict[str, str] | None = Field(default=None, min_length=1, max_length=64)
    # A number, as the Worker takes it: a numeric string is refused.
    confidence: float | None = Field(default=None, strict=True)
    confidence_scheme: str | None = Field(default=None, min_length=1, max_length=64)


class ClaimEvidence(BaseModel):
    """What a claim rests on besides the crop: a `page` locator, or a `source` row such as `rubies:<id>`."""

    model_config = ConfigDict(extra="forbid")
    kind: str = Field(min_length=1, max_length=16)
    ref: str = Field(min_length=1, max_length=512)
    locator: str | None = Field(default=None, max_length=512)


class ClaimEdit(BaseModel):
    """A reviewer's claim about one crop, made on the evidence version they saw (`crop_version`). Several
    values make one alternative set ("F or G")."""

    model_config = ConfigDict(extra="forbid")
    id: UUID
    client_id: str = Field(min_length=1, max_length=128)
    subject: str = Field(min_length=1, max_length=512)
    predicate: str = Field(min_length=1, max_length=64)
    scope: str = Field(default="", max_length=128)
    crop_version: str | None = Field(default=None, max_length=1024)
    claims: list[ClaimMember] = Field(min_length=1, max_length=8)
    method: str | None = Field(default=None, max_length=64)
    evidence: list[ClaimEvidence] = Field(default_factory=list, max_length=8)


class ClaimAction(BaseModel):
    """An accept, reject or retraction of one claim. An adjudication is the site's admins' to make."""

    model_config = ConfigDict(extra="forbid")
    id: UUID
    client_id: str = Field(min_length=1, max_length=128)
    action: Literal["accept", "reject", "retract", "adjudicate"]
    reason: str = Field(default="", max_length=500)


class FormEdit(BaseModel):
    """A reviewer's form for one crop, picked or typed, on the evidence version they saw; `None` clears
    their own."""

    model_config = ConfigDict(extra="forbid")
    id: UUID
    client_id: str = Field(min_length=1, max_length=128)
    crop_version: str = Field(min_length=1, max_length=1024)
    form: str | None = Field(default=None, max_length=TEXT_LONGEST)


class CropStructureEdit(BaseModel):
    """A reviewer's structure for one crop whose shape no form names, on the evidence version they saw; with
    none named their own is cleared."""

    model_config = ConfigDict(extra="forbid")
    id: UUID
    client_id: str = Field(min_length=1, max_length=128)
    crop_version: str = Field(min_length=1, max_length=1024)
    char: str | None = Field(default=None, min_length=1, max_length=256)
    of: str | None = Field(default=None, min_length=1, max_length=8)
    head: bool = False
    structure: str | None = Field(default=None, pattern=r"^st:[0-9a-f]{32}$")
    label: str | None = Field(default=None, min_length=1, max_length=640)
    state: str | None = Field(default=None, min_length=1, max_length=32)


class WrittenForEdit(BaseModel):
    """A reviewer saying that a form is written for a grapheme, or taking their own claim back."""

    model_config = ConfigDict(extra="forbid")
    id: UUID
    client_id: str = Field(min_length=1, max_length=128)
    grapheme: str = Field(pattern=r"^U\+[0-9A-F]{4,6}( U\+[0-9A-F]{4,6}){0,3}$", max_length=64)
    remove: bool = False


class StructureEdit(BaseModel):
    """A reviewer filing a form under a structure, or taking their own claim back."""

    model_config = ConfigDict(extra="forbid")
    id: UUID
    client_id: str = Field(min_length=1, max_length=128)
    char: str | None = Field(default=None, min_length=1, max_length=256)
    of: str | None = Field(default=None, min_length=1, max_length=8)
    head: bool = False
    structure: str | None = Field(default=None, pattern=r"^st:[0-9a-f]{32}$")
    label: str | None = Field(default=None, min_length=1, max_length=640)
    remove: bool = False
    replace: bool = False


class StructureName(BaseModel):
    """A structure as a write names it: by a character or description, by a custom label, or by its id."""

    model_config = ConfigDict(extra="forbid")
    char: str | None = Field(default=None, min_length=1, max_length=256)
    of: str | None = Field(default=None, min_length=1, max_length=8)
    head: bool = False
    structure: str | None = Field(default=None, pattern=r"^st:[0-9a-f]{32}$")
    label: str | None = Field(default=None, min_length=1, max_length=640)


class FoldEdit(BaseModel):
    """A reviewer folding one structure into another, or taking their own fold back."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)
    id: UUID
    client_id: str = Field(min_length=1, max_length=128)
    source: StructureName = Field(alias="from")
    into: StructureName | None = None
    remove: bool = False


def router(store: Store, *, corpus_reviews=None, media=None) -> APIRouter:
    from .server import cached_image

    api = APIRouter()
    image_root = images.images_root()
    inference_failures: set[str] = set()

    @lru_cache(maxsize=2)
    def url_index(stamp: int) -> dict:
        return {record.url: record for record in images.index(image_root) if not record.superseded_by}

    @memoize
    def index_stamp() -> int:
        path = image_root / "index.parquet"
        return file_stamp(path) or 0

    @lru_cache(maxsize=512)
    def page_file(page_id: str, stamp: int) -> Path | None:
        """The cached file a page is drawn from, or `None` when there is not one to draw.

        The lookup is cached on the page and the index's stamp, and deliberately says nothing about
        whether the file is usable: a value that carried its size or its validity would be answered
        from the cache after the file behind it changed, which is how a replaced or damaged file stays
        invisible. What the file *is* is judged separately, per file and per change.
        """
        page = store.page(page_id)
        if page is None:
            return None
        path = cached_image(page.sha256) if page.sha256 else None
        if path is None:
            # A IIIF image is cached under its service base; a page may name a sized request of it
            # (`.../full/1495,/0/default.jpg`), which is the same image.
            index = url_index(stamp)
            record = index.get(page.image) or index.get(images.service_of(page.image) or "")
            path = cached_image(record.sha256) if record else None
        return path

    @memoize
    def page_image(page_id: str, stamp: int) -> tuple[Path, float, float] | None:
        """The cached file for a page and the pixels it holds per pixel the page records.

        The scale is measured from the file rather than assumed: a page may name the checksum of an
        image that is not the size the page records — a reduced copy, or a record whose dimensions
        came from a service — and a box in page pixels drawn onto it without the scale would be in
        the wrong place by exactly that factor.
        """
        path = page_file(page_id, stamp)
        if path is None:
            return None
        # Measured now, not remembered: `image_size` is itself cached per file *and modification
        # time*, so a file that changed under a cached page record is measured again.
        modified = file_stamp(path)
        size = image_size(str(path), modified) if modified is not None else None
        if size is None:
            # A file the cache cannot produce an image from is not a source. Returning `None` makes
            # the occurrence unavailable, which is what it is; raising here would take the catalogue
            # down for every page because one cached file is damaged.
            return None
        page = store.page(page_id)
        if page is None:
            return None
        width, height = size
        if not page.width or not page.height:
            return path, 1, 1
        return path, width / page.width, height / page.height

    def image_source(unit: Unit) -> tuple[Path, tuple[float, ...] | None, tuple[float, float]] | None:
        """The file a unit's image is cut from, the box in *its* pixels, and pixels per page pixel.

        A unit whose image is a pre-cut crop file has no page behind it, so its box is the whole file
        and the scale is one. Everything that draws or measures a crop goes through here, so the crop
        and the region around it cannot be cut from different places.
        """
        if unit.crop_sha256:
            path = cached_image(unit.crop_sha256)
            # A pre-cut crop is used only if it is an image. A damaged one falls through to the page
            # the unit came from rather than being drawn, and a unit with no page behind it then has
            # no source at all, which leaves it out of the collection instead of 500ing in it.
            modified = file_stamp(path) if path else None
            if modified is not None and readable_image(str(path), modified):
                return path, None, (1.0, 1.0)
        source = page_image(unit.page_id, index_stamp()) if unit.page_id else None
        if source and unit.box:
            path, sx, sy = source
            b = unit.box
            scaled = (b.x * sx, b.y * sy, b.w * sx, b.h * sy)
            modified = file_stamp(path)
            size = image_size(str(path), modified) if modified is not None else None
            x, y, w, h = scaled
            if (size is None or w <= 0 or h <= 0 or x >= size[0] or y >= size[1]
                    or x + w <= 0 or y + h <= 0):
                return None
            return path, scaled, (sx, sy)
        return None

    def shown(unit: Unit) -> str:
        """What a row is labelled with: the character the record was written with.

        The written character is what the collection is made of and what the find box matches. A
        record that names no character falls back to its transcription.
        """
        written = written_identity(unit)
        return written if single_character(written) else transcription(unit)

    def eligible(unit: Unit) -> bool:
        """Whether a unit is a crop of the collection: one character, or a box filed under a script
        that waits for a reader to name it, or an unread damaged character."""
        readable = single_character(transcription(unit)) or (
            not transcription(unit) and single_character(written_identity(unit))
            and not is_space_identity(written_identity(unit))
        ) or (unread(unit) and (unit.script in SCRIPT_GROUPS or "source_damage" in unit.meta))
        return unit.active and unit.granularity == "char" and bool(readable) and bool(
            unit.crop_sha256 or (unit.page_id and unit.box and unit.box.w > 0 and unit.box.h > 0)
        ) and image_source(unit) is not None

    def quizzable(unit: Unit) -> bool:
        """Whether an occurrence may be put in front of a reader as a quiz candidate.

        `eligible` is about whether there is something to look at; this adds the alignment-repair
        pass's own statement that a reader should not be asked about this crop. A withheld unit keeps
        its transcription and its page and stays readable, and is simply not dealt into a round: asking
        a person to judge ink the pass could not align spends their attention on a known-bad crop and
        then records their answer against it.
        """
        return eligible(unit) and not unread(unit) and not repair_withheld(unit) and not ainu_geometry.out_of_quiz(geometry(unit))

    def geometry(unit: Unit) -> dict | None:
        """The geometry flags ainu-records measured on the unit's current box (`ainu_geometry`)."""
        return ainu_geometry.current(ainu_geometry.load(store.directory).get(unit.id), unit.box.model_dump() if unit.box else None)

    def crop_url(unit: Unit, revision: int, source=None) -> str:
        """The URL of the crop as it stands: a new cut of the unit gives a new URL.

        The media key hashes the source file and the box, and the fallback carries the revision,
        which a box change moves. `image_sha256` cannot tell cuts apart when a crop is drawn from its
        page, because it names the page.
        """
        source = source if source is not None else image_source(unit)
        digest = source[0].stem if source else None
        return (media.local(source[0], source[1]) if source and media else
                f"/atlas/characters/{quote(unit.id, safe='')}/image?revision={revision}"
                + (f"&image_sha256={digest}" if digest else ""))

    def item(unit: Unit, revision: int, state: str | None = None) -> dict:
        if state is None:
            standing = status.unit_reviews([unit], store.events())[unit.id]
            state = review_state(standing.human_review)
        source = image_source(unit)
        # Page-backed crops share a source checksum; revision and box pin the crop itself.
        digest = source[0].stem if source else None
        document_id = unit.document_id
        if not document_id and unit.page_id:
            page = store.page(unit.page_id)
            document_id = page.document_id if page else None
        production = production_info(store.document(document_id) if document_id else None)
        image_url = crop_url(unit, revision, source)
        return {"id": unit.id, "label": shown(unit),
                **production,
                **damage_fields(unit.meta),
                **({"role": unit.role} if unit.role is not None else {}),
                "script": unit.script, "jibo": refs.jibo_of_unit(unit.unicode), "revision": revision,
                **({"source_label_scope": "grapheme", "written_character": None, "identity_status": "unassigned"}
                   if unit.meta.get("label_scope") == "grapheme" and unit.review not in CONFIRMED else {}),
                "state": state, "page_id": unit.page_id, "line_id": unit.line_id,
                # A mended alignment is an uncertainty about the crop, so it travels with the item
                # rather than staying in the table: `None` for a unit the pass never touched, so a
                # view can tell "not repaired" from "repaired and fine".
                "repair": repair_metadata(unit),
                # How extraction let the crop through: `consensus` when both visual models read it,
                # `unconfirmed` when the classifier has no class for it; None for other crops.
                "gate": (unit.meta.get("extraction") or {}).get("gate"),
                "box": unit.box.model_dump() if unit.box else None,
                "image_sha256": digest,
                "image": image_url,
                # Where this crop sits among its character's crops by shape; a round is shown in
                # this order so that a crop unlike its neighbours stands out.
                "shape_order": quiz_shapes.load(store.directory).get(unit.id),
                # The classifier's doubt about the label (`quiz_suspects`): a round can show only these.
                "suspect": quiz_suspects.current(quiz_suspects.load(store.directory).get(unit.id), shown(unit),
                                                 unit.box.model_dump() if unit.box else None),
                # What ainu-records measured on this box: `{flags, box}`, or None.
                "geometry": geometry(unit)}

    @lru_cache(maxsize=256)
    def iiif_service_width(service: str) -> int | None:
        """A IIIF service's native pixel width, briefly cached; None when it cannot be read."""
        try:
            described = images.info(service, pause=0.0, timeout=1.5, retries=1)
        except Exception:
            return None
        width = described.get("width")
        return width if isinstance(width, int) and width > 0 else None

    def iiif_region_url(page: Any, box: Box | None) -> str | None:
        """The holder's direct IIIF Image API region URL, in the page's own pixels."""
        if page is None or box is None or box.w <= 0 or box.h <= 0 or box.x < 0 or box.y < 0:
            return None
        service = images.service_of(page.image or "")
        if not service or not service.startswith("https://"):
            return None
        host = (urlsplit(service).hostname or "").lower()
        if (not host or host == "localhost" or host.endswith((".local", ".internal"))
                or host.replace(".", "").isdigit() or ":" in host):
            return None
        scale = 1.0
        if page.width and page.width > 0:
            width = iiif_service_width(service)
            if width:
                scale = width / page.width
        x, y, w, h = (max(0, round(value * scale)) for value in (box.x, box.y, box.w, box.h))
        if w <= 0 or h <= 0:
            return None
        return f"{service.rstrip('/')}/{x},{y},{w},{h}/{w},/0/default.jpg"

    def one(unit_id: str) -> tuple[Unit, int]:
        records = store.unit_snapshot(unit_id)
        if not records or not records[0][0].active:
            raise HTTPException(404, "This character is no longer available.")
        return records[0]

    def snapshot(unit: Unit, revision: int) -> dict:
        page = store.page(unit.page_id) if unit.page_id else None
        document_id = unit.document_id or (page.document_id if page else None)
        document = store.document(document_id) if document_id else None
        source = image_source(unit)
        return {"character": item(unit, revision), "source_refs": document.source_refs if document else {},
                "canvas": page.canvas if page else None, "page_index": page.seq if page else None,
                "image_sha256": source[0].stem if source else None}

    @lru_cache(maxsize=1)
    def catalogue_snapshot(generation):
        # Row parsing and review-journal decoding are shared across shuffles.
        # Source files are still checked by eligible() on every request.
        units = store.unit_snapshot()
        events = store.events()
        standing = status.unit_reviews([u for u, _ in units], events)
        seen = seen_boxes(events)
        reviewed = reviewed_targets(events)
        documents = {doc.id: doc for doc in store.documents()}
        productions = {key: production_info(doc)["production"] for key, doc in documents.items()}
        pages = store.pages()
        kinds, books = {}, {}
        for unit, _ in units:
            page = pages.get(unit.page_id)
            document_id = unit.document_id or (page.document_id if page else None)
            kinds[unit.id] = productions.get(document_id, "unknown")
            books[unit.id] = document_id
        states = {key: review_state(value.human_review) for key, value in standing.items()}
        marks = skip_marks(events)
        # The skips that still apply: those made at the crop's current box.
        skips: dict[str, dict[str, datetime]] = {}
        for unit, _ in units:
            box = unit.box.model_dump(mode="json") if unit.box else None
            current = {}
            for actor, made in marks.get(unit.id, {}).items():
                times = [at for at, at_box in made if at_box == box]
                if times:
                    current[actor] = max(times)
            if current:
                skips[unit.id] = current
            if states.get(unit.id) != "pending":
                continue
            # Two reviewers who could not judge a crop make it hard: it leaves the rounds for its own list.
            if len(current) >= 2:
                states[unit.id] = "hard"
            elif unit.id in seen and seen[unit.id] == box:
                states[unit.id] = "seen"
        titles = {key: doc.title for key, doc in documents.items()}
        return units, states, kinds, books, titles, skips, reviewed

    @api.get("/atlas")
    def catalogue(
        character: str | None = None,
        q: str | None = None,
        group: Literal["all", "kana", "kanji", "hangul", "gugyeol", "tangut", "seal", "not:seal"] = "all",
        state: Literal["all", "pending", "seen", "checked", "flagged", "hard", "skipped", "attention"] = "all",
        reviewer: str | None = Query(default=None, max_length=128),
        purpose: Literal["browse", "review"] = "browse",
        production: Annotated[str | None, Query(description="`all`, a production node, or `not:` and a node")] = None,
        reported: Literal["show", "hide"] = "show",
        document: Annotated[str | None, Query(max_length=256)] = None,
        grapheme: Annotated[str | None, Query(max_length=256, description="A grapheme's code point(s), `U+4EEE`")] = None,
        seed: int = 0,
        limit: Annotated[int, Query(ge=0, le=96)] = 60,
        offset: Annotated[int, Query(ge=0)] = 0,
        cursor: Annotated[int | None, Query(ge=0)] = None,
    ) -> dict:
        """One listing, two questions, and they are not the same question.

        Browsing asks *what is in this collection*. A crop the alignment-repair pass withheld is
        still an occurrence with a transcription and a page, and leaving it out would make the
        collection misreport its own contents; it carries `repair` metadata instead, so a viewer can
        mark the uncertainty.

        A round asks *what should this person be shown to judge*. The pass's own `quiz: false` is an
        answer to that: a known-bad crop spends a reviewer's attention and then records their answer
        against ink nobody could align. So `purpose=review` is the narrower list.

        The default is `browse`, because this endpoint is a catalogue before it is a queue, and a
        caller that wants the queue says so.
        """
        considered = quizzable if purpose == "review" else eligible
        try:
            scope = production_metadata.check_scope(production or (production_metadata.REVIEW_SCOPE if purpose == "review" else "all"))
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        generation = (file_stamp(store.path), file_stamp(Path(str(store.path) + "-wal")),
                      file_stamp(production_metadata.OVERRIDES))
        units, all_states, kinds, books, titles, skips, reviewed = catalogue_snapshot(generation)
        document = document or None
        grapheme = grapheme_key(grapheme)
        # A listing under a member's key is its grapheme's, and a small seal character's is its own, as on the hosted site.
        if grapheme and purpose != "review" and not refs.is_small_seal(refs.from_code_points(grapheme.split(" "))):
            grapheme = refs.grapheme(grapheme) or grapheme
        exclude_group = group[4:] if group.startswith("not:") else None
        # A round names its grapheme, and deals every character the character table files under it.
        members = grapheme_members(grapheme) if purpose == "review" and grapheme else None
        if members is not None and exclude_group == "seal":
            members = [m for m in members if not refs.is_small_seal(m)]
        records = [(u, rev) for u, rev in units
                   if production_metadata.in_scope(kinds[u.id], scope) and considered(u)
                   and (not (purpose == "review" and exclude_group) or character_group(u) != exclude_group)]
        states = {u.id: all_states[u.id] for u, _ in records}
        if reviewer:
            # A crop this reviewer skipped lately is `skipped` for them: it is not dealt back yet.
            rested = datetime.now(UTC) - SKIP_REST
            for u, _ in records:
                at = skips.get(u.id, {}).get(reviewer)
                if states[u.id] == "pending" and at is not None and at > rested:
                    states[u.id] = "skipped"
        categories: dict[str, Counter] = {}
        # The books the crops come from, counted like the characters: `document` picks one.
        shelves: dict[str, Counter] = {}
        for unit, _ in records:
            # An unread box is no character's crop, and counts only towards its book.
            groups = [] if unread(unit) else [categories.setdefault(shown(unit), Counter())]
            if books[unit.id]:
                groups.append(shelves.setdefault(books[unit.id], Counter()))
            for counts in groups:
                counts["total"] += 1
                counts[states[unit.id]] += 1
        counts = Counter(states[u.id] for u, _ in records)
        searched = matches(records, q) if q else records
        families = {name: grapheme_of(name) for name in categories}
        # A member's key, of a round or a small seal character, names that character alone.
        alone = grapheme if grapheme and refs.grapheme(grapheme) not in (None, grapheme) else None
        selected = [(u, rev) for u, rev in searched if (character is None or shown(u) == character)
                    and (grapheme is None or (" ".join(refs.to_code_points(shown(u))) == alone if alone else families.get(shown(u)) == grapheme))
                    and (document is None or books[u.id] == document)
                    and (group == "all" or (character_group(u) != exclude_group if exclude_group else character_group(u) == group))
                    and (state == "all" or states[u.id] == state
                         # The Flagged view: every crop waiting for a person, flagged or hard to read.
                         or (state == "attention" and states[u.id] in ("flagged", "hard")))]
        random.Random(seed).shuffle(selected)
        if purpose == "review" and seed % 5:
            # Keep one in five shuffles as a random audit. The other rounds show uncertain
            # measurements first, with ties retaining their seeded order and stable pagination.
            selected.sort(key=lambda row: review_priority(row[0]))
        if purpose == "review":
            # A crop another reviewer skipped comes first: it needs a second pair of eyes.
            selected.sort(key=lambda row: not any(actor != reviewer for actor in skips.get(row[0].id, {})))
        reported_count = 0
        if state in ("flagged", "attention"):
            # A flagged crop someone already looked at in the inspector queues behind the ones
            # nobody has reviewed yet, keeping the earlier order among ties.
            selected.sort(key=lambda row: row[0].id in reviewed)
            reported_count = sum(1 for u, _ in selected if u.id in reviewed)
            # The Flagged view hides those crops by default; `reported=show` (the default for every
            # other caller) leaves them in.
            if reported == "hide":
                selected = [(u, rev) for u, rev in selected if u.id not in reviewed]
        # Explore follows the returned cursor to find matches beyond a filtered batch.
        if cursor is not None:
            offset = cursor
        return {"total": len(selected), "available": len(records), "counts": dict(counts),
                **({"next": str(offset + limit)} if limit and offset + limit < len(selected) else {}),
                # Which question this answer is: a caller reading `available` has to know whether it
                # counts the collection or only the queue.
                "purpose": purpose, "production": scope, "review_epoch": store.review_epoch(),
                "query": q or None, "matched": len(searched) if q else None,
                **({"grapheme": {"code_point": grapheme, "char": refs.from_code_points(grapheme.split(" ")),
                                 "members": members}} if members is not None else {"head": grapheme} if grapheme else {}),
                "categories": [{"label": name, "grapheme": families[name], **{key: c[key] for key in
                                  ("total", "pending", "seen", "checked", "flagged", "hard", "skipped")}}
                               for name, c in sorted(categories.items(), key=lambda x: (-x[1]["total"], x[0]))],
                "documents": [{"id": key, "title": titles.get(key), **{name: c[name] for name in
                                ("total", "pending", "seen", "checked", "flagged", "hard", "skipped")}}
                              for key, c in sorted(shelves.items(), key=lambda x: (-x[1]["total"], titles.get(x[0]) or "", x[0]))],
                "reported_count": reported_count,
                "items": with_forms([item(u, rev, states[u.id]) for u, rev in selected[offset:offset + limit]])}

    @api.get("/atlas/groups/stats")
    def group_stats() -> dict:
        """Crop counts per script group (`all`, `kana`, `kanji`, `hangul`, `gugyeol`, `tangut`, `seal`, `other`)."""
        generation = (file_stamp(store.path), file_stamp(Path(str(store.path) + "-wal")),
                      file_stamp(production_metadata.OVERRIDES))
        units, all_states, *_ = catalogue_snapshot(generation)
        order = ("all", "kana", "kanji", "hangul", "gugyeol", "tangut", "seal", "other")
        empty_scope = lambda: {"total": 0, "pending": 0, "seen": 0, "checked": 0, "flagged": 0, "hard": 0, "withheld": 0}
        buckets = {name: empty_scope() for name in order}
        for u, _ in units:
            if not eligible(u):
                continue
            grp = character_group(u)
            if grp not in buckets:
                grp = "other"
            state = all_states.get(u.id, "pending")
            if state not in ("pending", "seen", "checked", "flagged", "hard"):
                state = "pending"
            withheld = repair_withheld(u)
            for target in ("all", grp):
                b = buckets[target]
                b["total"] += 1
                b[state] += 1
                if withheld:
                    b["withheld"] += 1
        zero = {"total": 0, "reviewed": 0, "checked": 0, "need_fixing": 0,
                "flagged": 0, "hard": 0, "seen": 0, "pending": 0, "withheld": 0}
        groups = []
        for name in order:
            b = buckets[name]
            need_fixing = b["flagged"] + b["hard"]
            collected = {**b, "need_fixing": need_fixing, "reviewed": b["checked"] + need_fixing}
            groups.append({"group": name, **collected, "collected": collected, "corpus": dict(zero)})
        return {"groups": groups}

    @api.get("/atlas/characters/{unit_id}")
    def character(unit_id: str) -> dict:
        unit, revision = one(unit_id)
        result = item(unit, revision)
        line = store.line(unit.line_id) if unit.line_id else None
        page = store.page(unit.page_id) if unit.page_id else None
        document = store.document(unit.document_id or page.document_id) if (unit.document_id or page) else None
        value, basis = style_module.resolve(unit, page, document)
        # The style the unit takes when it states none of its own.
        inherited, _ = style_module.resolve_values(
            None, page.style if page else None, document.id if document else None, document.style if document else None)
        result.update({"context_image": result["image"] + "&context=true",
                       "style": value, "style_basis": basis, "style_editable": True, "style_inherited": inherited,
                       "text": line.text if line else "", "source": document.title if document else "",
                       "page_number": page.seq + 1 if page else None,
                       "line": line.model_dump(mode="json") if line else None})
        region = iiif_region_url(page, unit.box)
        if region:
            result["iiif_region_url"] = region
        source = image_source(unit)
        if source and media:
            result["context_image"] = media.local(source[0], source[1], context=True)
        # The context is the character's own surroundings, cut from the same source with the same
        # scale the crop is cut with, and the outline is reported as the fraction of that rectangle
        # the character occupies. A unit whose image is a pre-cut crop file has no surroundings to
        # show, so it is reported as none rather than presenting the same crop twice.
        result["context_box"] = None
        result["context"] = False
        result["source_scale"] = [1.0, 1.0]
        if source and source[1] is not None:
            path, scaled, (sx, sy) = source
            with Image.open(path) as opened:
                bounds = crop_bounds(opened, scaled, context=True)
            left, top, right, bottom = bounds
            x, y, w, h = scaled
            result["context"] = True
            # The source image's pixels per page pixel: a cached image may be a different size than
            # the page it came from, so a box given in source pixels has to be divided by these to
            # become a page box again, which is what an edit is stored as.
            result["source_scale"] = [sx, sy]
            result["context_box"] = {"x": left, "y": top, "w": right - left, "h": bottom - top}
            result["crop_box"] = {"x": x, "y": y, "w": w, "h": h}
        # The pixels a claim made in this inspector is about, named as the Worker names them.
        result["crop_version"] = evidence.record_version(result)
        result.update(store.damage_for([unit_id]).get(unit_id, {"damage_revision": 0}))
        result["form"] = store.forms_for({unit_id: result["crop_version"]}).get(unit_id)
        result["structure"] = store.built_as(unit_id, result["crop_version"])
        return result

    def crop_now(subject: str) -> str | None:
        """A crop's current evidence version: a unit of this dataset, or a corpus glyph; None for neither."""
        records = store.unit_snapshot(subject)
        if records:
            unit = records[0][0]
            source = image_source(unit) if unit.active else None
            return evidence.crop_version(unit.id, source[0].stem if source else None, unit.box) if source else None
        if corpus_reviews is not None:
            try:
                return evidence.record_version(corpus_reviews.source(subject))
            except HTTPException:
                return None
        return None

    def with_forms(items: list[dict]) -> list[dict]:
        """Listing items with the form each crop holds on the version it is listed with."""
        forms = store.forms_for({entry["id"]: evidence.record_version(entry) for entry in items})
        damage = store.damage_for(entry["id"] for entry in items)
        return [{**entry, **damage.get(entry["id"], {}), "form": forms.get(entry["id"])} for entry in items]

    def ledger_call(write, **arguments):
        try:
            return write(**arguments)
        except ledger.LedgerError as error:
            raise HTTPException(error.status, str(error)) from error

    @api.post("/atlas/claims")
    def make_claim(edit: ClaimEdit) -> dict:
        """Record a claim about one crop, as the Worker's `/atlas/claims` does, and return its slot.

        The crop is a unit of this dataset or a corpus glyph, and the claim names the evidence version
        the reviewer saw; one made after the crop was recut is refused. A retry answers with the first
        response, and the same id sent with anything else is refused.
        """
        key, request = f"{edit.client_id}:{edit.id}", edit.model_dump(mode="json")
        previous = ledger_call(store.claim_submission, key=key, request=request)
        if previous is not None:
            return previous
        spec = ledger.PREDICATES.get(edit.predicate)
        if spec is None:
            raise HTTPException(422, f"Unknown predicate {edit.predicate!r}.")
        if spec["subject"] != "crop":
            raise HTTPException(422, f"{edit.predicate} has no subject this service can check yet.")
        version = crop_now(edit.subject)
        if version is None:
            raise HTTPException(404, "This crop is not in the collection, or has no image to make a claim about.")
        if edit.crop_version != version:
            raise HTTPException(409, "This crop was cut again. Reload it.")
        members = [ledger.Claim(object=m.object, value=m.value, confidence=m.confidence, confidence_scheme=m.confidence_scheme)
                   for m in edit.claims]
        # An object this route can name is a word of the vocabulary.
        known = refs.words()
        objects = {m.object: "word" for m in members if m.object in known}
        # References are trimmed, as the Worker trims them.
        items = [ledger.Evidence(item.kind.strip(), item.ref.strip(), item.locator.strip() if item.locator else None)
                 for item in edit.evidence]
        return ledger_call(store.write_claims, key=key, actor=edit.client_id, request=request, subject=edit.subject,
                           predicate=edit.predicate, scope=edit.scope, claims=members, crop_version=version, method=edit.method,
                           objects=objects, evidence=items)

    @api.post("/atlas/claims/{assertion}/actions")
    def act_on_claim(assertion: str, edit: ClaimAction) -> dict:
        """Accept, reject or retract one claim, and return its slot as it now resolves."""
        key, request = f"{edit.client_id}:{edit.id}", {"target": assertion, "input": edit.model_dump(mode="json")}
        previous = ledger_call(store.claim_submission, key=key, request=request)
        if previous is not None:
            return previous
        return ledger_call(store.act_on_claim, key=key, actor=edit.client_id, request=request, target=assertion,
                           action=edit.action, reason=edit.reason, version_of=crop_now)

    @api.get("/atlas/claims")
    def claims_of(subject: Annotated[str, Query(min_length=1, max_length=512)]) -> dict:
        """A subject's resolved slots on its current version, and every claim made about it."""
        return store.claims(subject, crop_now(subject))

    @api.get("/atlas/characters/{unit_id}/image")
    def crop(unit_id: str, revision: int, context: bool = False,
             image_sha256: str | None = None) -> Response:
        unit, current = one(unit_id)
        if revision != current:
            raise HTTPException(409, "This crop changed. Reload the character.")
        source = image_source(unit)
        if source is None:
            raise HTTPException(404, "The character image is not cached.")
        path, box, _scale = source
        if image_sha256 is not None and image_sha256 != path.stem:
            raise HTTPException(409, "The source image changed. Reload this character.")
        try:
            content = thumbnail(str(path), path.stat().st_mtime_ns, box, context)
        except (OSError, ValueError, Image.DecompressionBombError):
            raise HTTPException(422, "The character image could not be opened.") from None
        return Response(content, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=3600"})

    @api.get("/lines/{line_id}")
    def line_record(line_id: str) -> dict:
        line = store.line(line_id)
        if line is None:
            raise HTTPException(404, "This line is unavailable.")
        return {**line.model_dump(mode="json"), "revision": store.revision(line_id)}

    @api.get("/atlas/characters/{unit_id}/suggestions")
    def suggestions(unit_id: str, revision: int, image_sha256: str) -> dict:
        unit, current = one(unit_id)
        source = image_source(unit)
        if current != revision or not source or source[0].stem != image_sha256:
            raise HTTPException(409, "This crop changed. Reload the character.")
        try:
            from .suggestions import infer, supports_script
            raw_script = unit.script.value if hasattr(unit.script, "value") else unit.script
            script = raw_script if raw_script and raw_script != "unknown" else character_group(unit)
            if not supports_script(script):
                return {"status": "unavailable", "candidates": [], "engines": [],
                        "revision": revision, "image_sha256": image_sha256}
            path, box, _scale = source
            result = infer(str(path), path.stat().st_mtime_ns, box)
        except Exception as error:  # noqa: BLE001 — optional inference must not block review
            kind = type(error).__name__
            if kind not in inference_failures:
                inference_failures.add(kind)
                # Log a diagnostic once without exception text, which can contain private paths.
                logging.getLogger(__name__).warning("OCR suggestions unavailable (%s)", kind)
            return {"status": "unavailable", "candidates": [], "engines": []}
        return {**result, "revision": revision, "image_sha256": image_sha256}

    @api.get("/atlas/characters/{unit_id}/suggestions/context")
    def contextual_suggestions(unit_id: str, revision: int, image_sha256: str) -> dict:
        unit, current = one(unit_id)
        source = image_source(unit)
        if current != revision or not source or source[0].stem != image_sha256:
            raise HTTPException(409, "This crop changed. Reload the character.")
        from .context_suggestions import context_guesses
        line = store.line(unit.line_id) if unit.line_id else None
        neighbors = store.units_of_line(unit.line_id) if line else []
        result = context_guesses(unit, line, neighbors)
        return {**result, "revision": revision, "image_sha256": image_sha256,
                "line_revision": store.revision(line.id) if line else None}

    def correction_text(value: str | None, issue: str | None) -> str | None:
        """The characters typed for a joined crop; a single character is a `character` instead."""
        text = unicodedata.normalize("NFC", value.strip()) if value else None
        if text and issue != "merged":
            raise BadRequest("Typed characters belong to a joined-character issue; name one character as `character`.")
        return text

    def identity_correction(value: str | None, issue: str | None) -> str | None:
        """The written identity an answer proposes, canonically, or `None` when it proposes none.

        A written identity is what the character *is*, so it is one character and nothing else — a
        ligature is one code point too, which is why 𪜈 is accepted here where the two kana it reads as
        are not. It belongs to the character issue, and it is stored the way the layers route stores
        one, so a round and the character editor cannot record two spellings of one correction.
        """
        if not value:
            return None
        if issue != "character":
            raise BadRequest("A written character belongs to a wrong-character issue.")
        identity = canonical_identity(value)
        if not is_one_character(identity_text(identity)):
            raise BadRequest(
                "A character correction is one character; a ligature is one code point too.")
        return identity

    def repeat(previous: list[dict]) -> dict:
        return {"results": [{**r, "duplicate": True} for r in previous]}

    @api.post("/atlas/rounds")
    def submit(round: Round) -> dict:
        ids = ([answer.id for answer in round.answers] + [crop.id for crop in round.seen]
               + [crop.id for crop in round.skipped])
        if not ids:
            raise BadRequest("A round needs at least one answer, one seen crop or one skipped crop.")
        if len(set(ids)) != len(ids):
            raise BadRequest("A character can appear only once in a round.")
        # A round of one member is the family's, and holds that member's crops.
        grapheme = refs.grapheme(round.grapheme) or round.grapheme
        prefix = f"quiz:{round.id}:"
        previous = store.submission_results(round.client_id, prefix)
        if previous:
            reviews = [r for r in previous if r["field"] == "review"]
            if {r["target_id"] for r in reviews} != {a.id for a in round.answers}:
                raise BadRequest("This round was already submitted with different characters.")
            for answer in round.answers:
                old = json.loads(next(r for r in reviews if r["target_id"] == answer.id)["review"]["evidence"])
                if ((refs.grapheme(old.get("grapheme") or "") or old.get("grapheme")) != grapheme or old["verdict"] != answer.verdict
                        or old.get("issue") != answer.issue
                        or old.get("suggested_text") != correction_text(answer.correction, answer.issue)
                        or old.get("suggested_character") != identity_correction(answer.character, answer.issue)
                        or old["snapshot"]["image_sha256"] != answer.image_sha256):
                    raise BadRequest("This round was already saved with different answers.")
            return {"id": str(round.id), **repeat(previous)}
        members = grapheme_members(round.grapheme)
        requests = []
        for answer in round.answers:
            unit, revision = one(answer.id)
            if not eligible(unit):
                raise BadRequest("This character has no available crop to review.")
            if repair_withheld(unit):
                raise BadRequest("This character's alignment was withheld from review; "
                                 "correct the crop on its own page instead.")
            if answer.image_sha256 != image_source(unit)[0].stem:
                raise HTTPException(409, "The source image changed. Reload this round.")
            if shown(unit) not in members:
                raise HTTPException(409, "A character changed. Reload this round.")
            correction = correction_text(answer.correction, answer.issue)
            identity = identity_correction(answer.character, answer.issue)
            if answer.verdict == "match" and (answer.issue or correction or identity):
                raise BadRequest("A matching character cannot also have an unresolved issue.")
            if identity and identity == stored_identity(unit):
                raise BadRequest("Choose a different character or mark the character as matching.")
            written = bool(identity)
            base = answer.revision
            evidence = json.dumps({"kind": "visual-quiz", "round": str(round.id), "grapheme": grapheme,
                                   "label": shown(unit), "verdict": answer.verdict, "issue": answer.issue,
                                   **({"kept_issue": "crop"} if answer.bad_crop else {}),
                                   "suggested_text": correction,
                                   "suggested_character": identity,
                                   "snapshot": snapshot(unit, revision),
                                   "correction": {"unicode": identity if written else stored_identity(unit),
                                                  "box": unit.box.model_dump() if unit.box else None}},
                                  ensure_ascii=False)
            if written:
                requests.append(ReviewRequest(
                    target_type="unit", target_id=answer.id, field="unicode", new=identity,
                    base_revision=base, client_id=round.client_id,
                    idempotency_key=prefix + answer.id + ":character", evidence=evidence,
                ))
                base += 1
            requests.append(ReviewRequest(
                target_type="unit", target_id=answer.id, field="review",
                new="reviewed" if (answer.verdict == "match" or written) and not answer.bad_crop else "disputed",
                base_revision=base, client_id=round.client_id,
                idempotency_key=prefix + answer.id, evidence=evidence,
            ))
        for crop, value in [(crop, True) for crop in round.seen] + [(crop, SKIPPED) for crop in round.skipped]:
            try:
                unit, current = one(crop.id)
            except HTTPException:
                continue
            # A crop that cannot be dealt any more, or that was re-cut, changed or whose pixels changed since
            # the round was drawn, was not seen as it stands; it is skipped rather than failing the
            # round. The image the round showed is what tells cuts of one page apart.
            if not eligible(unit) or repair_withheld(unit) or image_source(unit)[0].stem != crop.image_sha256:
                continue
            if crop.image is not None and crop.image != crop_url(unit, current):
                continue
            if crop.revision is not None and crop.revision != current:
                continue
            if shown(unit) not in members:
                continue
            requests.append(ReviewRequest(
                target_type="unit", target_id=crop.id, field=SEEN, new=value, base_revision=None,
                client_id=round.client_id, idempotency_key=prefix + crop.id + (":seen" if value is True else ":skip"),
                evidence=json.dumps({"kind": "visual-quiz-seen" if value is True else "visual-quiz-skip",
                                     "round": str(round.id), "grapheme": grapheme,
                                     "label": shown(unit), "image_sha256": crop.image_sha256,
                                     "box": unit.box.model_dump() if unit.box else None},
                                    ensure_ascii=False),
            ))
        results = store.record_batch(requests)
        return {"id": str(round.id), "results": results}

    @api.post("/atlas/corrections", response_model=None)
    def correct(correction: Correction) -> dict | JSONResponse:
        """Crops a reader selected, given one written character, with the site's rules: every crop that
        changed or that a person already checked as another character is named and nothing is saved; a
        crop already written as the character is confirmed, or left alone if a person checked it; a crop
        reported for its box, a blank or a merge keeps that report."""
        ids = [crop.id for crop in correction.crops]
        if len(set(ids)) != len(ids):
            raise BadRequest("A crop can appear only once in a correction.")
        identity = identity_correction(correction.character, "character")
        prefix = f"correction:{correction.id}:"
        # A retry is the same request, compared whole, as the Worker compares its submissions.
        signature = hashlib.sha256(json.dumps(correction.model_dump(mode="json"), sort_keys=True,
                                              ensure_ascii=False).encode()).hexdigest()
        previous = store.submission_results(correction.client_id, prefix)
        if previous:
            old = {json.loads(r["review"]["evidence"]).get("request_sha256") for r in previous if r["field"] == "review"}
            if old != {signature}:
                raise HTTPException(409, "This correction was already saved with different crops.")
            return {"id": str(correction.id), **repeat(previous)}
        open_issue: dict[str, str | None] = {}
        for event in store.events():
            if event.field == "review" and event.target_id in ids:
                try:
                    evidence = json.loads(event.evidence) if event.evidence else {}
                except ValueError:
                    evidence = {}
                open_issue[event.target_id] = (recorded_terms.issue(evidence.get("kept_issue") or evidence.get("issue")) if isinstance(evidence, dict) else None) \
                    if event.new == ReviewState.DISPUTED else None
        refused, chosen, unchanged = [], [], []
        for crop in correction.crops:
            try:
                unit, revision = one(crop.id)
            except HTTPException:
                refused.append({"id": crop.id, "reason": "missing"})
                continue
            if crop.revision != revision or crop.image_sha256 != image_source(unit)[0].stem:
                refused.append({"id": crop.id, "reason": "changed"})
                continue
            state = review_state(unit.review)
            same = identity == stored_identity(unit) or (not unit.unicode and identity_text(identity) == transcription(unit))
            if same and state == "checked":
                unchanged.append(crop.id)
            elif state == "checked":
                refused.append({"id": crop.id, "reason": "checked"})
            else:
                chosen.append((crop, unit, revision, same))
        if refused:
            return JSONResponse({"detail": "Some of these crops changed or were already checked. Reload them.",
                                 "targets": refused}, status_code=409)
        requests = []
        for crop, unit, revision, same in chosen:
            kept = open_issue.get(crop.id)
            kept = kept if kept not in (None, "character") else None
            evidence = json.dumps({"kind": "character-review", "batch": str(correction.id), "request_sha256": signature,
                                   "verdict": "match" if same else "wrong", "issue": kept or (None if same else "character"),
                                   "suggested_character": None if same else identity,
                                   "snapshot": snapshot(unit, revision),
                                   "correction": {"unicode": identity,
                                                  "box": unit.box.model_dump() if unit.box else None}},
                                  ensure_ascii=False)
            base = revision
            if not same:
                requests.append(ReviewRequest(target_type="unit", target_id=crop.id, field="unicode", new=identity,
                                              base_revision=base, client_id=correction.client_id,
                                              idempotency_key=prefix + crop.id + ":character", evidence=evidence))
                base += 1
            requests.append(ReviewRequest(target_type="unit", target_id=crop.id, field="review",
                                          new="disputed" if kept else "reviewed",
                                          base_revision=base, client_id=correction.client_id,
                                          idempotency_key=prefix + crop.id, evidence=evidence))
        return {"id": str(correction.id), "results": store.record_batch(requests), "unchanged": unchanged}

    @api.post("/atlas/corrections/{round_id}/undo")
    def undo_correction(round_id: UUID, request: Undo) -> dict:
        return undo_submission(round_id, request, "correction")

    @api.post("/atlas/rounds/{round_id}/undo")
    def undo(round_id: UUID, request: Undo) -> dict:
        return undo_submission(round_id, request, "quiz")

    def undo_submission(round_id: UUID, request: Undo, kind: str) -> dict:
        previous = store.submission_results(request.client_id, f"{kind}:{round_id}:")
        if not previous:
            raise HTTPException(404, "No saved round belongs to this reviewer.")
        revisions = {r["target_id"]: r["revision"] for r in previous}
        requests = []
        for r in reversed(previous):
            target = r["target_id"]
            requests.append(ReviewRequest(
                target_type="unit", target_id=target, field=r["field"], new=r["review"]["old"],
                # A seen record changed nothing, so its undo has nothing to be stale against.
                base_revision=None if r["field"] == SEEN else revisions[target], client_id=request.client_id,
                idempotency_key=f"{kind}-undo:{round_id}:{r['id']}", evidence=f"undo of {r['id']}",
            ))
            if r["field"] != SEEN:
                revisions[target] += 1
        return {"id": str(round_id), "results": store.record_batch(requests)}

    @api.post("/atlas/characters/{unit_id}")
    def edit(unit_id: str, edit: CharacterEdit, background: BackgroundTasks) -> dict:
        previous = store.submission_results(edit.client_id, f"edit:{edit.id}:")
        if previous:
            old = json.loads(next(r for r in previous if r["field"] == "review")["review"]["evidence"])
            if old.get("request") != edit.model_dump(mode="json"):
                raise BadRequest("This edit was already saved with different values.")
            return repeat(previous)
        unit, current_revision = one(unit_id)
        correction = correction_text(edit.correction, edit.issue)
        if not eligible(unit):
            raise BadRequest("This character has no available crop to review.")
        if edit.image_sha256 != image_source(unit)[0].stem:
            raise HTTPException(409, "The source image changed. Reload this character.")
        if edit.verdict == "match" and (edit.issue or correction):
            raise BadRequest("A matching character cannot also have an issue.")
        if edit.verdict == "wrong" and not edit.issue:
            raise BadRequest("Choose an issue.")
        requests = []
        revision = edit.revision
        if edit.box is not None:
            page = store.page(unit.page_id) if unit.page_id else None
            if (not page or edit.box.w <= 0 or edit.box.h <= 0 or edit.box.x < 0 or edit.box.y < 0
                    or edit.box.x + edit.box.w > page.width or edit.box.y + edit.box.h > page.height):
                raise BadRequest("The crop must stay inside the source image.")
            requests.append(ReviewRequest(
                target_type="unit", target_id=unit_id, field="box", new=edit.box.model_dump(),
                base_revision=revision, client_id=edit.client_id, idempotency_key=f"edit:{edit.id}:box",
                evidence=edit.note or "Crop adjusted in character review",
            ))
            revision += 1
        evidence = json.dumps({"kind": "character-review", "verdict": edit.verdict,
                               "issue": edit.issue, "note": edit.note, "suggested_text": correction,
                               **({"kept_issue": "crop"} if edit.bad_crop else {}),
                               "request": edit.model_dump(mode="json"),
                               "snapshot": snapshot(unit, current_revision),
                               "correction": {"box": edit.box.model_dump()
                                              if edit.box else unit.box.model_dump() if unit.box else None}},
                              ensure_ascii=False)
        requests.append(ReviewRequest(
            target_type="unit", target_id=unit_id, field="review",
            new="reviewed" if edit.verdict == "match" else "disputed",
            base_revision=revision, client_id=edit.client_id, idempotency_key=f"edit:{edit.id}:review",
            evidence=evidence,
        ))
        results = store.record_batch(requests)
        if edit.issue == "merged":
            schedule_refinement(background, {unit_id})
        return {"results": results}

    @api.post("/atlas/characters/{unit_id}/insect-damage")
    def set_insect_damage(unit_id: str, edit: DamageEdit) -> dict:
        one(unit_id)
        store.set_insect_damage(unit_id, edit.client_id, str(edit.id), edit.damage_revision, edit.marked)
        return character(unit_id)

    @api.post("/atlas/characters/{unit_id}/reopen")
    def reopen(unit_id: str, edit: ReopenEdit) -> dict:
        """Take a checked crop back to unreviewed, its character and earlier reviews kept, and return it.

        A crop in any other state is returned as it stands.
        """
        unit, _ = one(unit_id)
        saved = store.submission_results(edit.client_id, f"reopen:{edit.id}")
        if not saved and review_state(unit.review) == "checked":
            store.record(ReviewRequest(
                target_type="unit", target_id=unit_id, field="review",
                new=(ReviewState.TRANSCRIBER if unit.text_source else ReviewState.MACHINE).value,
                base_revision=edit.revision, client_id=edit.client_id, idempotency_key=f"reopen:{edit.id}",
                evidence=json.dumps({"kind": "reopen", "request": edit.model_dump(mode="json")}, ensure_ascii=False),
            ))
        return character(unit_id)

    @api.post("/atlas/characters/{unit_id}/style")
    def set_style(unit_id: str, edit: StyleEdit) -> dict:
        """Record a reviewer's style for one crop as a `style` event, and return the crop as it now is.

        A request saved before under this id is answered with the crop as it now is, when it named
        the same crop and style; any other use of the id is refused, including a concurrent one the
        store answered with the first request's event.
        """
        def same(event: dict) -> bool:
            return (event["target_id"] == unit_id and event["new"] == edit.style
                    and json.loads(event["evidence"]).get("request") == edit.model_dump(mode="json"))

        previous = store.submission_results(edit.client_id, f"style:{edit.id}")
        if previous:
            if not same(previous[0]["review"]):
                raise BadRequest("This style was already saved with different values.")
            return character(unit_id)
        try:
            style_module.check(edit.style)
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        one(unit_id)
        result = store.record(ReviewRequest(
            target_type="unit", target_id=unit_id, field="style", new=edit.style,
            base_revision=edit.revision, client_id=edit.client_id, idempotency_key=f"style:{edit.id}",
            evidence=json.dumps({"kind": "style-review", "request": edit.model_dump(mode="json")}, ensure_ascii=False),
        ))
        if not same(result["review"]):
            raise BadRequest("This style was already saved with different values.")
        return character(unit_id)

    @api.post("/atlas/characters/{unit_id}/form")
    def set_form(unit_id: str, edit: FormEdit) -> dict:
        """Set or clear the reviewer's form for one crop, as the Worker's route does, and return its form.

        The crop is a unit of this dataset or a corpus glyph, and the save names the evidence version
        the reviewer saw; one made after the crop was recut is refused. Its character, grapheme, review
        and revision stay as they are. A retry answers with the crop's form.
        """
        key, request = f"{edit.client_id}:{edit.id}", {"crop": unit_id, "input": edit.model_dump(mode="json")}
        previous = ledger_call(store.claim_submission, key=key, request=request)
        if previous is not None:
            return {"id": unit_id, "form": store.forms_for({unit_id: crop_now(unit_id)}).get(unit_id),
                    "replaced": previous.get("replaced")}
        version = crop_now(unit_id)
        if version is None:
            raise HTTPException(404, "This crop is not in the collection, or has no image to make a claim about.")
        if edit.crop_version != version:
            raise HTTPException(409, "This crop was cut again. Reload it.")
        return ledger_call(store.set_form, key=key, actor=edit.client_id, request=request, crop=unit_id, crop_version=version,
                           form=identity_text(edit.form) if edit.form and edit.form.strip() else None)

    @api.post("/atlas/characters/{unit_id:path}/structure")
    def set_crop_structure(unit_id: str, edit: CropStructureEdit) -> dict:
        """Say what structure a crop is built as where no recorded form names its shape, as the Worker does."""
        key, request = f"{edit.client_id}:{edit.id}", edit.model_dump(mode="json")
        previous = ledger_call(store.claim_submission, key=key, request=request)
        if previous is None:
            version = crop_now(unit_id)
            if version is None:
                raise HTTPException(404, "This crop is not in the collection, or has no image to make a claim about.")
            if edit.crop_version != version:
                raise HTTPException(409, "This crop was cut again. Reload it.")
        return ledger_call(store.set_crop_structure, key=key, actor=edit.client_id, request=request, crop=unit_id,
                           crop_version=edit.crop_version, char=edit.char, of=edit.of, head=edit.head, structure=edit.structure,
                           label=edit.label, state=edit.state)

    @api.post("/atlas/forms/{form}/written_for")
    def set_written_for(form: str, edit: WrittenForEdit) -> dict:
        """Say a form is written for a grapheme, or take back the reader's own claim, as the Worker does.

        A form can be written for several graphemes, and the claim is not about a crop, so it names no
        evidence version and no recut takes it back. The answer names the graphemes the form writes now.
        """
        key, request = f"{edit.client_id}:{edit.id}", edit.model_dump(mode="json")
        previous = ledger_call(store.claim_submission, key=key, request=request)
        if previous is not None:
            return {"id": form, "grapheme": refs.grapheme(edit.grapheme) or edit.grapheme, "written_for": store.written_for(form)}
        return ledger_call(store.set_written_for, key=key, actor=edit.client_id, request=request, form=form,
                           grapheme=edit.grapheme, remove=edit.remove)

    @api.post("/atlas/forms/{form}/structure")
    def set_structure(form: str, edit: StructureEdit) -> dict:
        """File a form under a 構形, or take back the reader's own claim, as the Worker does.

        The form is named by its id or by its written value, the structure by a character or
        description that has it, a regional shape of the character `of` (which has that character's),
        with `head` the structure that one is a layout of, or by its id. The answer names the structures the form stands under now.
        """
        key, request = f"{edit.client_id}:{edit.id}", {"form": form, "structure": edit.model_dump(mode="json")}
        return ledger_call(store.set_structure, key=key, actor=edit.client_id, request=request, form=form,
                           char=edit.char, of=edit.of, head=edit.head, structure=edit.structure, label=edit.label, remove=edit.remove, replace=edit.replace)

    @api.post("/atlas/structures/folds")
    def set_fold(edit: FoldEdit) -> dict:
        """Fold one 構形 into another, or take back the reader's own fold, as the Worker does. The
        answer names where the structure stands now."""
        key, request = f"{edit.client_id}:{edit.id}", {"fold": edit.model_dump(mode="json", by_alias=True)}
        return ledger_call(store.set_fold, key=key, actor=edit.client_id, request=request,
                           source=edit.source.model_dump(), into=edit.into.model_dump() if edit.into else None, remove=edit.remove)

    def schedule_refinement(background: BackgroundTasks, unit_ids: set[str]) -> None:
        from .refine import background_refine

        payload = review_export()
        payload["reviews"] = [r for r in payload["reviews"] if r["event"]["target_id"] in unit_ids]
        background.add_task(background_refine, store, payload)

    def judgement_info(event: Any) -> dict[str, Any]:
        """What a reviewer `review` event decided, read from its evidence.

        One reader for both shapes of evidence a `review` event carries: a round's `visual-quiz`
        and the character editor's `character-review`. Neither always carries every field, so a
        caller sees `None` for what that event never recorded.
        """
        try:
            evidence = json.loads(event.evidence) if event.evidence else {}
        except ValueError:
            evidence = {}
        if not isinstance(evidence, dict):
            evidence = {}
        crop_label = evidence.get("label")
        if crop_label is None:
            crop_label = ((evidence.get("snapshot") or {}).get("character") or {}).get("label")
        points = evidence.get("suggested_character")
        return {
            "label": crop_label,
            "verdict": evidence.get("verdict"),
            "issue": recorded_terms.issue(evidence.get("issue")),
            "character": identity_text(points) if points else None,
            "text": recorded_terms.typed_text(evidence),
            "round": evidence.get("round"),
            "batch": evidence.get("batch"),
        }

    def history_entry(seq: int, event: Any, by_id: dict[str, Any]) -> dict[str, Any]:
        evidence = event.evidence or ""
        if evidence.startswith(_UNDO):
            undone_id = evidence.removeprefix(_UNDO)
            undone = by_id.get(undone_id)
            info = judgement_info(undone) if undone is not None else {}
            kind, undoes = "undo", undone_id
        else:
            info = judgement_info(event)
            kind, undoes = "review", None
        return {"id": event.id, "at": event.at.isoformat(), "actor": event.actor,
                "target": event.target_id, "label": info.get("label"), "kind": kind,
                "verdict": info.get("verdict"), "issue": info.get("issue"),
                "character": info.get("character"), "text": info.get("text"),
                "round": info.get("round"), "undoes": undoes}

    @api.get("/atlas/history")
    def history(
        limit: Annotated[int, Query(ge=1, le=100)] = 40,
        before: str | None = None,
        actor: str | None = None,
        label: str | None = None,
    ) -> dict:
        """A reviewer's own decisions, newest first: one item per `review` event, undos included.

        The cursor is the event's own place in the log (its `seq`), so paging keeps working while
        new reviews are recorded. `actor` and `label` narrow it to one reviewer or one crop's
        judgements; an undo is matched by the judgement it undoes.
        """
        cursor: int | None = None
        if before is not None:
            try:
                cursor = int(before)
            except ValueError:
                raise HTTPException(400, "Bad cursor.") from None
        items: list[dict[str, Any]] = []
        # A label filter is checked after reading, so a page is read in batches until it fills.
        # Batches are bounded, and so is the number read per request.
        read, reached = 0, cursor
        while len(items) < limit and read < 5000:
            batch = store.reviewer_judgements(before=reached, actor=actor, limit=200)
            if not batch:
                reached = None
                break
            read += len(batch)
            undone = store.events_by_id(
                event.evidence.removeprefix(_UNDO) for _, event in batch
                if (event.evidence or "").startswith(_UNDO))
            for seq, event in batch:
                reached = seq
                entry = history_entry(seq, event, undone)
                if label is None or entry["label"] == label:
                    items.append(entry)
                    if len(items) == limit:
                        break
            else:
                if len(batch) < 200:
                    reached = None
                    break
        # `reached` is the last event read, or None once the log ran out.
        return {"items": items, "next": str(reached) if reached is not None else None}

    def review_export(*, include_processed: bool = False) -> dict:
        """Every character review the journal holds, with what each one saw and whether it stands.

        One builder for both doors: the JSON route a script reads and the attachment route the
        browser saves. Two builders would eventually disagree about what a review record is.
        """
        all_events = store.events()
        latest = {e.target_id: e.id for e in all_events if e.field == "review"
                  and not (e.evidence and '"kind": "feedback-reconciliation"' in e.evidence)}
        events = [e for e in all_events if e.field == "review" and e.evidence and
                  ('"kind": "visual-quiz"' in e.evidence or '"kind": "character-review"' in e.evidence)]
        records = {u.id: (u, revision) for u, revision in store.unit_snapshot()}
        output = []
        for event in events:
            record = records.get(event.target_id)
            if not record:
                continue
            unit, revision = record
            evidence = json.loads(event.evidence)
            observed = evidence.get("snapshot")
            correction = evidence.get("correction", {})
            expected_box = correction.get("box", observed["character"]["box"] if observed else None)
            # The identity the review left the crop with: a round and a batch record it as
            # `correction.unicode`, the layers route as `layer_correction`. Both name `Unit.unicode`,
            # in two spellings, so each goes through the same canonicaliser. A review that recorded no
            # identity is held to the character it was shown.
            layer = evidence.get("layer_correction") or {}
            recorded = correction.get("unicode") or layer.get("code_point") or layer.get("character")
            try:
                expected_unicode = canonical_identity(str(recorded)) if recorded else None
            except BadRequest:
                expected_unicode = None
            shown_label = evidence.get("label")
            if shown_label is None and observed:
                shown_label = (observed.get("character") or {}).get("label")
            # A refinement that applied this review's own proposal leaves the review standing.
            repair = unit.meta.get("feedback_repair") or {}
            applied = repair.get("source_event_id") == event.id and repair.get("result") == "resolved"
            same_identity = applied or (stored_identity(unit) == expected_unicode if expected_unicode
                                        else shown(unit) == shown_label)
            image = image_source(unit)
            current = bool(unit.active and observed and latest.get(unit.id) == event.id and same_identity
                           and image and image[0].stem == observed["image_sha256"]
                           and (unit.box.model_dump() if unit.box else None) == expected_box)
            processing = unit.meta.get("feedback_repair")
            if unit.split_into:
                split = next((e for e in reversed(all_events) if e.target_id == unit.id
                              and e.field == "segmentation"), None)
                processing = {"result": "split", "children": unit.split_into,
                              "event_id": split.id if split else None, "automated": bool(split and split.role == "model")}
            output.append({"event": event.model_dump(mode="json"), "reviewed": observed,
                           "current": current, "current_revision": revision,
                           **({"processing": processing} if processing else {})})
        if corpus_reviews is not None:
            output.extend(corpus_reviews.exports())
        from .receipts import FeedbackReceipts

        pending, counts = FeedbackReceipts(store.directory).filter(output)
        return {"version": 1, "kind": "atlas-character-reviews",
                "reviews": output if include_processed else pending,
                "scope": "history" if include_processed else "unprocessed", "counts": counts}

    @api.get("/atlas/reviews")
    def export_reviews(include_processed: bool = False) -> dict:
        """The reviews as JSON, for a client that reads them."""
        return review_export(include_processed=include_processed)

    @api.get("/atlas/reviews.json")
    def export_reviews_file(include_processed: bool = False) -> Response:
        """The same payload as a download, so the browser saves it rather than a script does."""
        body = json.dumps(review_export(include_processed=include_processed), ensure_ascii=False, indent=2) + "\n"
        return Response(
            content=body, media_type="application/json",
            headers={"Content-Disposition": 'attachment; filename="atlas-character-reviews.json"'})

    return api
