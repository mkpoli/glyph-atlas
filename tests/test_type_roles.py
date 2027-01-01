"""The type detector's roles, kept where the layout of the page bears them out."""

from glyph_atlas.schema import UnitRole
from glyph_atlas.type_roles import LINE, settle

COLUMN = [(x, 100 * i, 80, 80) for x in (1000, 800) for i in range(10)]
MAIN = ["main"] * len(COLUMN)


def of(boxes, roles):
    return settle(COLUMN + boxes, MAIN + roles)[len(COLUMN) :]


def test_ruby_stands_beside_text_on_either_side():
    right, left, under = (1085, 110, 30, 30), (965, 110, 30, 30), (1085, 1020, 30, 30)
    assert of([right, left, under], ["ruby"] * 3) == [UnitRole.RUBY] * 3


def test_ruby_in_a_frame_or_as_large_as_text_has_no_role():
    assert of([(1130, 110, 30, 30), (1085, 110, 70, 70)], ["ruby"] * 2) == [None, None]


def test_ruby_beside_a_crop_from_another_source():
    assert of([(400, 0, 80, 80), (485, 0, 30, 30)], [None, "ruby"]) == [None, UnitRole.RUBY]


def test_split_note_needs_its_other_half():
    note = [(x, 50 * i, 45, 45) for x in (600, 648) for i in range(5)]
    assert of([*note, (600, 250, 45, 45)], ["warichu"] * 11) == [UnitRole.WARICHU] * 11
    assert of([(600, 50 * i, 45, 45) for i in range(5)], ["warichu"] * 5) == [None] * 5


def test_page_of_unpaired_notes_was_misread():
    pair = [(600, 0, 45, 45), (648, 0, 45, 45)]
    lone = [(200, 200 * i, 45, 45) for i in range(4)]
    assert of([*pair, *lone], ["warichu"] * 6) == [None] * 6


def test_page_without_running_text_gives_no_roles():
    assert settle(COLUMN[:5], MAIN[:5]) == [None] * 5
    assert settle([], []) == []


def test_crop_of_a_transcribed_line_is_running_text_at_its_size():
    assert of([(600, 0, 50, 60), (600, 100, 12, 15)], [LINE, LINE]) == [UnitRole.MAIN, None]
    note = [(x, 50 * i, 45, 45) for x in (600, 648) for i in range(5)]
    assert of([*note, (600, 250, 40, 48), (400, 0, 60, 76)], ["warichu"] * 10 + [LINE] * 2)[10:] == [
        None,
        UnitRole.MAIN,
    ]


def test_header_stands_clear_of_the_text_columns():
    assert of([(1200, 1400, 60, 60), (1000, 1000, 80, 80)], ["header"] * 2) == [UnitRole.HEADER, None]
