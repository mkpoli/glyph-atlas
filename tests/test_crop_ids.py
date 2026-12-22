"""Tests for canonical Atlas v3 crop ID encoding, decoding, and URL formatting."""

from __future__ import annotations

import pytest

from glyph_atlas.crop_ids import (
    MAX_SAFE_INT,
    PAGE,
    bundle_public_id,
    crop_id,
    crop_of,
    crop_url,
    page_of,
    public_id,
    slot_of,
)


def test_public_id_parity_with_atlas3_ts() -> None:
    assert public_id(0) == "0"
    assert public_id(31) == "z"
    assert public_id(32) == "10"
    assert public_id(PAGE) == "g0000"
    assert public_id(3 * PAGE + 31) == "1g000z"
    assert public_id((10 << 24) | 1) == "500001"
    # Real post-cutover hl-gap crop (page=776, slot=64 -> 13019119680 -> c400020)
    assert crop_id(776, 64) == 13019119680
    assert public_id(13019119680) == "c400020"
    assert page_of(13019119680) == 776
    assert slot_of(13019119680) == 64


def test_crop_of_roundtrip_and_crockford_aliases() -> None:
    for page, slot in [(1, 0), (776, 64), (12345, 6789)]:
        cid = crop_id(page, slot)
        pid = public_id(cid)
        assert crop_of(pid) == cid
        assert crop_of(pid.upper()) == cid
    # Crockford aliases: i/l -> 1, o -> 0
    assert crop_of("1g000z") == crop_of("IgOOOz") == crop_of("lgoo0z") == 3 * PAGE + 31


@pytest.mark.parametrize(
    "bad",
    [
        "",
        "0g0000",
        "Og0000",
        "123456789012",
        "u00000",
        "hl-gap:hl:0BF54928A12160BBB94AC0E487D2F2BF:16:107",
        "z",  # page_of == 0
    ],
)
def test_crop_of_rejects_invalid(bad: str) -> None:
    with pytest.raises(ValueError):
        crop_of(bad)


def test_bundle_public_id_uses_slot_not_legacy_text_id() -> None:
    entry = {"id": "hl-gap:hl:0BF54928A12160BBB94AC0E487D2F2BF:16:107", "slot": 64}
    assert bundle_public_id(776, entry) == "c400020"


def test_crop_url_accepts_public_ids_and_rejects_legacy_text_ids() -> None:
    assert crop_url(13019119680) == "https://glyphatlas.org/en/crop/c400020"
    assert crop_url("C400020", lang="ja") == "https://glyphatlas.org/ja/crop/c400020"
    assert crop_url(13019119680, lang=None) == "https://glyphatlas.org/crop/c400020"
    with pytest.raises(ValueError, match="legacy text crop ID"):
        crop_url("hl-gap:hl:0BF54928A12160BBB94AC0E487D2F2BF:16:107")
    with pytest.raises(ValueError):
        crop_url(0)
    with pytest.raises(ValueError):
        crop_url(MAX_SAFE_INT + 1)
