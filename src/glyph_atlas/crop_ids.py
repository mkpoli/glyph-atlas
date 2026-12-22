"""Canonical Atlas v3 crop ID encoding, decoding, and URL formatting.

Mirrors `apps/cloudflare/src/atlas3.ts` (`cropId`, `pageOf`, `slotOf`, `publicId`, `cropOf`):
- Every v3 crop's identity is the integer `page_id * 2**24 + slot` (below `2**53`).
- Public URLs (`/crop/<id>`) always use the lower-case Crockford base32 encoding of that integer.
- Text IDs (`ex:...`, `hk:...`, `hl-gap:...`) stored as `entry["id"]` in page bundles and
  `mirror.sqlite.ids.text` are internal publisher ingestion keys; `v3/aliases/` is a closed
  pre-cutover redirect map, so post-cutover text IDs return 404 on `/crop/<id>`.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

PAGE_SHIFT = 24
PAGE = 1 << PAGE_SHIFT
SLOT_MASK = PAGE - 1
MAX_SAFE_INT = (1 << 53) - 1

CROCKFORD = "0123456789abcdefghjkmnpqrstvwxyz"
_CROCKFORD_VAL = {ch: idx for idx, ch in enumerate(CROCKFORD)}


def crop_id(page: int, slot: int) -> int:
    """Pack `(page, slot)` into an integer v3 crop ID."""
    if not isinstance(page, int) or isinstance(page, bool) or page <= 0:
        raise ValueError(f"page must be a positive integer, got {page!r}")
    if not isinstance(slot, int) or isinstance(slot, bool) or not (0 <= slot < PAGE):
        raise ValueError(f"slot must be in [0, {PAGE}), got {slot!r}")
    cid = (page << PAGE_SHIFT) | slot
    if cid > MAX_SAFE_INT:
        raise ValueError(f"crop id out of safe JS integer range: {cid}")
    return cid


def page_of(cid: int) -> int:
    """Return the integer page ID of a v3 crop ID."""
    return cid >> PAGE_SHIFT


def slot_of(cid: int) -> int:
    """Return the 0-based page slot of a v3 crop ID."""
    return cid & SLOT_MASK


def public_id(cid: int) -> str:
    """Encode a non-negative integer v3 crop ID in lower-case Crockford base32."""
    if not isinstance(cid, int) or isinstance(cid, bool) or cid < 0 or cid > MAX_SAFE_INT:
        raise ValueError(f"invalid crop id: {cid!r}")
    if cid == 0:
        return "0"
    digits: list[str] = []
    n = cid
    while n:
        n, rem = divmod(n, 32)
        digits.append(CROCKFORD[rem])
    return "".join(reversed(digits))


def crop_of(text: str) -> int:
    """Decode a Crockford base32 public crop ID into its integer v3 crop ID."""
    if not isinstance(text, str):
        raise TypeError(f"invalid crop_id {text!r}")
    normalized = text.strip().lower().replace("o", "0").replace("i", "1").replace("l", "1")
    if not normalized or len(normalized) > 11 or normalized[0] == "0":
        raise ValueError(f"invalid crop_id {text!r}")
    value = 0
    for ch in normalized:
        digit = _CROCKFORD_VAL.get(ch)
        if digit is None:
            raise ValueError(f"invalid Crockford base-32 character {ch!r} in {text!r}")
        value = value * 32 + digit
    if value > MAX_SAFE_INT or page_of(value) <= 0:
        raise ValueError(f"crop_id out of range: {text!r}")
    return value


def bundle_public_id(page: int, entry: Mapping[str, Any]) -> str:
    """Return the public Crockford base32 ID for a page-bundle crop entry.

    Uses `(page, entry["slot"])` and ignores `entry["id"]` (the internal ingestion key).
    """
    return public_id(crop_id(page, entry["slot"]))


def crop_url(
    cid: int | str,
    *,
    lang: str | None = "en",
    origin: str = "https://glyphatlas.org",
) -> str:
    """Build a canonical public `/crop/<public_id>` URL.

    Refuses legacy colon-delimited text IDs (e.g. `hl-gap:...`) so post-cutover crops
    cannot silently produce 404 links.
    """
    if isinstance(cid, str):
        if ":" in cid:
            raise ValueError(
                f"refusing legacy text crop ID {cid!r} in public URL; pass integer crop_id or Crockford public_id"
            )
        pid = public_id(crop_of(cid))
    else:
        if not isinstance(cid, int) or isinstance(cid, bool) or page_of(cid) <= 0 or cid > MAX_SAFE_INT:
            raise ValueError(f"invalid v3 crop id for public URL: {cid!r}")
        pid = public_id(cid)
    base = origin.rstrip("/")
    prefix = f"/{lang.strip('/')}" if lang else ""
    return f"{base}{prefix}/crop/{pid}"
