from glyph_atlas.ucv_grid import cells, figures, grid

# The Moji_Joho figures of 曾 (丷, 八, 八 with a bar) and of 會 and 㑹.
SOU_DOTS, SOU_EIGHT, SOU_BAR = "曾\U000E0102", "曾\U000E0103", "曾\U000E0101"
KAI_TEE, KAI_ROOF = "會\U000E0103", "會\U000E0102"
KAI2_APART, KAI2_TEE, KAI2_CROSS = "㑹\U000E0101", "㑹\U000E0100", "㑹\U000E0102"


def cell_map(char: str) -> dict[tuple[str, str], list[tuple[str, str]]]:
    found = grid(char)
    assert found is not None
    return {(row, col): [(value, kind) for value, kind, _ in forms] for row, col, forms in found["cells"]}


def test_each_entry_keeps_every_row_and_column():
    assert cells()["187"]["rows"] == ["丷", "八", "八+一", "八+二"]
    assert cells()["187"]["cols"] == ["曾", "曽"]
    assert cells()["188"]["rows"] == ["亼", "丁", "十", "𠆢"]
    assert cells()["188"]["cols"] == ["會", "㑹"]
    for char in "僧噲":
        found = grid(char)
        assert found is not None and len(found["cells"]) == 8


def test_a_cell_writes_the_component_as_its_figure():
    # 噲 is ⿰口會; 會 written with its 一 on the middle stroke is 會󠄃 (MJ013512).
    found = cell_map("噲")
    assert found[("亼", "會")] == [("噲", "char")]
    assert found[("丁", "會")] == [("⿰口" + KAI_TEE, "ids")]
    assert found[("𠆢", "會")] == [("⿰口" + KAI_ROOF, "ids")]
    assert found[("亼", "㑹")] == [("⿰口" + KAI2_APART, "ids")]
    assert found[("丁", "㑹")] == [("⿰口" + KAI2_TEE, "ids")]
    assert found[("十", "㑹")] == [("⿰口" + KAI2_CROSS, "ids")]
    # No figure has 會's box under 十, or 㑹's with no 一.
    assert found[("十", "會")] == [] and found[("𠆢", "㑹")] == []


def test_a_cell_that_names_an_encoded_character_offers_it():
    # 增 ⿰土曾 written with 曽 is 増.
    assert cell_map("增")[("丷", "曽")] == [("増", "char")]
    assert cell_map("増")[("丷", "曽")] == [("増", "char")]


def test_a_regional_shape_of_the_character_itself_stays_spelt_out():
    # 矰 is ⿰矢曾 alone, so ⿰矢曽 names no character; 憎 is ⿰忄曾 and, in J, ⿰忄曽, and its figure
    # 憎󠄂 stands in the 曽 cell.
    assert cell_map("矰")[("丷", "曽")] == [("⿰矢曽", "ids")]
    assert cell_map("憎")[("丷", "曽")] == [("憎\U000E0102", "figure")]
    # 膾 differs by region only in 月 (⿰⺼會 in HT), so its 會 cell is 膾 itself, as 噲's is 噲.
    assert cell_map("膾")[("亼", "會")] == [("膾", "char")]
    assert cell_map("噲")[("亼", "會")] == [("噲", "char")]


def test_the_characters_own_figures_stand_in_their_cells():
    # 僧󠄄 (JTAD9C) has 丷 over 曾's box; 僧󠄂 (JA3346) 丷 over 田; 僧󠄃 and 僧󠄅 八 under a bar.
    found = cell_map("僧")
    assert found[("丷", "曾")] == [("僧\U000E0104", "figure")]
    assert found[("丷", "曽")] == [("僧\U000E0102", "figure")]
    assert found[("八+一", "曾")] == [("僧\U000E0103", "figure"), ("僧\U000E0105", "figure")]
    # A cell no figure of 僧 stands in writes 曾 as the cell's figure.
    assert found[("八", "曾")] == [("⿰亻" + SOU_EIGHT, "ids")]
    # 甑󠄆 (FT1806) is 八 over 田, a cell no part fills.
    assert cell_map("甑")[("八", "曽")] == [("甑\U000E0106", "figure")]


def test_a_component_reached_inside_another_is_written_there():
    # 囎 is ⿰口贈 and 贈 ⿰貝曾; the 曾 cells write it two components down.
    assert cell_map("囎")[("丷", "曾")] == [("⿰口⿰貝" + SOU_DOTS, "ids")]


def test_a_part_offered_as_itself_keeps_its_figure_name():
    found = grid("曽")
    assert found is not None
    assert [form for row, col, forms in found["cells"] if (row, col) == ("丷", "曾") for form in forms] == [[SOU_DOTS, "figure", "MJ013502"]]


def test_only_figures_the_site_draws_are_offered():
    # 曾󠄄 (八 under two bars) is Hanyo-Denshi TK01039940 alone, with no Moji_Joho figure.
    assert all(sequence != "曾\U000E0104" for sequence, *_ in figures().get("曾", ()))
    assert cell_map("曾")[("八+二", "曾")] == []
    assert cell_map("曾")[("八+一", "曾")] == [(SOU_BAR, "figure")]


def test_a_character_without_the_shapes_has_no_grid():
    assert grid("黨") is None
    assert grid("一") is None
