import gzip
import json
import re
from pathlib import Path

from glyph_atlas import custom_parts, han_components, representation, ucv_forms


def texts(char: str) -> set[str]:
    return {form["text"] for form in ucv_forms.ucv_forms(char)}


def test_ids_input_forms_are_served():
    # 乗 keeps the two UCV 303 shapes apart with the GlyphWiki glyph each names.
    assert texts("乗") == {"⿻禾&GW-u5eff-03;", "⿻禾&GW-u9fb7-03;"}
    # A single-shape entry's glyph variant is a form of its own (UCV 441).
    assert "&GW-twedu-a04683-023;" in texts("鬼")
    # The form of a character with a description-shaped entry (UCV 4) is the entry's form.
    assert "⿱宀丯" in texts("害")
    assert "⿳里八土" in texts("墨")


def test_every_form_names_a_drawn_part():
    root = Path(__file__).resolve().parents[1]
    with gzip.open(root / "data/vocab/han-component-ucv-ids.json.gz", "rt", encoding="utf-8") as source:
        data = json.load(source)
    with gzip.open(root / "apps/review/src/lib/hostOutlines.json.gz", "rt", encoding="utf-8") as source:
        outlines = json.load(source)
    assert data["source"]["project"] == "ids-input"
    assert data["source"]["commit"] == "a0eab3e814a8018ddfb41d1df767b4cea673ea4a"
    for char, forms in data["forms"].items():
        assert forms, char
        for _, text in forms:
            for reference in re.findall(r"&GW-[^;]+;", text):
                assert reference in outlines["records"], (char, text, reference)
            assert custom_parts.unknown(text) == [], (char, text, custom_parts.unknown(text))


def test_forms_are_unique_per_character():
    root = Path(__file__).resolve().parents[1]
    with gzip.open(root / "data/vocab/han-component-ucv-ids.json.gz", "rt", encoding="utf-8") as source:
        data = json.load(source)
    for char, forms in data["forms"].items():
        assert len(forms) == len({text for _, text in forms}), char


def test_every_form_entry_is_unifiable():
    rows = {row[0]: row for row in han_components.read_rows("han-component-ucv.tsv")}
    root = Path(__file__).resolve().parents[1]
    with gzip.open(root / "data/vocab/han-component-ucv-ids.json.gz", "rt", encoding="utf-8") as source:
        data = json.load(source)
    for forms in data["forms"].values():
        for entry, _ in forms:
            entries = rows.get(entry)
            assert entries, entry
            assert entries[1] == "unifiable", (entry, entries[1])


def test_a_ucv_glyph_reference_is_a_form():
    # The ids-input forms can be one named shape, not only a description with operators.
    assert representation.typed("&GW-u5eff-03;").scheme == "ids"
    assert representation.typed("⿻禾&GW-u5eff-03;").scheme == "ids"
    assert representation.typed("&CDP-8DC1;").scheme == "ids"
