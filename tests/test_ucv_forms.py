from glyph_atlas.ucv_forms import part_rows, ucv_forms


def texts(char: str) -> dict[str, str]:
    return {form["text"]: form["ucv"] for form in ucv_forms(char)}


def test_a_unified_shape_is_written_at_any_depth():
    # 儻 is ⿰亻黨 and 黨 is ⿱𫩠黑: UCV 184 writes 黑 as 黒 two components down.
    assert texts("儻") == {"⿰亻⿱𫩠黒": "184"}
    assert texts("嫼") == {"⿰女黒": "184"}
    assert {"text": "⿰黒攵", "ucv": "184", "was": "黑", "became": "黒"} in ucv_forms("𪐫")


def test_a_component_keeps_the_regional_shape_its_own_description_gives():
    # 墨 is ⿱黑土 and in J ⿱黒土, so 嚜 is offered 墨 with 黒, spelt out.
    assert texts("嚜") == {"⿰口⿱黒土": "184"}
    assert texts("墨") == {}


def test_two_shapes_differing_in_one_part_give_that_part_in_its_frame():
    assert ("184", "{68}", "里") in {row[:3] for row in part_rows()}
    # 𭴬 is ⿱里火: 火 is 灬 written in full, so the top of 黑 stands for 里.
    assert ucv_forms("𭴬") == ({"text": "⿱&X-00067;火", "ucv": "184", "was": "里", "became": "&X-00067;"},)
    assert texts("㸃") == {"⿱⿰里占灬": "184"}


def test_a_shape_beside_the_frame_is_left_alone():
    # 里 in 理 stands in no ⿱⬚灬 frame.
    assert texts("理") == {}
    assert texts("野") == {}


def test_a_level_2_entry_holds_only_in_the_characters_it_lists():
    # UCV 186 unifies 東 and 柬 in 練 (and 欄, 煉, whose J shapes already write 東); 棟 and 楝 are
    # encoded apart.
    assert texts("練").get("⿰糹東") == "186"
    assert "186" not in texts("棟").values()
    assert "186" not in texts("凍").values()


def test_a_form_already_among_the_shapes_or_another_characters_is_left_out():
    # 練 is ⿰糸東 in J; 欄 with 東 is ⿰木䦨, which is 𣟬 and 欄's own J shape.
    assert "⿰糸東" not in texts("練")
    assert "186" not in texts("欄").values()
    assert all(form["text"] != "⿰木東" for form in ucv_forms("楝"))


def test_an_entry_stays_out_of_a_component_that_is_one_of_its_shapes():
    # UCV 239 unifies 大 and 犬 in 臭; 犬 is ⿺大丶, and its 大 is no 犬.
    assert texts("臭") == {}


def test_an_entry_stays_out_of_a_character_it_lists_as_encoded_apart():
    # UCV 149 lists 召 and 𠮥 (⿱⺈口) apart, and UCV 98 歃 and 㰱.
    assert texts("召") == {}
    assert "98" not in texts("歃").values() and "98" not in texts("㰱").values()


def test_a_form_is_offered_once_however_its_parts_are_grouped_or_spelt():
    # 契 is ⿱⿰⿻三丨刀大 in H and T; ⿻彡丨 is 丯, and 害's ⿱⿱宀丯口 is ⿳宀丯口.
    assert texts("契")["⿱⿰丯刀大"] == "5"
    assert "⿱⿰⿻彡丨刀大" not in texts("契")
    assert texts("害") == {"⿳宀丯口": "5", "⿳宀主口": "201"}
