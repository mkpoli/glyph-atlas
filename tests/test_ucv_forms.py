import gzip
import json
import re
from pathlib import Path

from glyph_atlas import custom_parts, ucv_forms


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
    data = json.load(gzip.open(root / "data/vocab/han-component-ucv-ids.json.gz", "rt", encoding="utf-8"))
    outlines = json.load(gzip.open(root / "apps/review/src/lib/hostOutlines.json.gz", "rt", encoding="utf-8"))
    assert data["source"]["project"] == "ids-input"
    assert data["source"]["commit"]
    for char, forms in data["forms"].items():
        assert forms, char
        for _, text in forms:
            for reference in re.findall(r"&GW-[^;]+;", text):
                assert reference in outlines["records"], (char, text, reference)
            # Other named parts are the site's custom parts; they must all be known.
            remainder = re.sub(r"&(?:GW-[^;]+|CDP-8DC1);", "", text)
            assert custom_parts.unknown(remainder) == [], (char, text, custom_parts.unknown(remainder))


def test_forms_are_unique_per_character():
    for char in ("乗", "害", "侮", "鬼"):
        forms = [form["text"] for form in ucv_forms.ucv_forms(char)]
        assert len(forms) == len(set(forms))
