from pathlib import Path

import pytest

from glyph_atlas import representation
from glyph_atlas.representation import Representation


@pytest.mark.parametrize("value", ["𮟃", "還", "が", "葛\U000E0100", "⿺辶𦊷", "⿰氵⿱冖月", "⿲木木木", "⿱⿰口口⿰口口",
                                   "〾⿰木？", "⿰木", "⿰⺡骨"])
def test_a_character_or_a_description_is_a_form_a_reviewer_may_type(value):
    assert representation.check_text(value) == value


@pytest.mark.parametrize("value", ["", " 還", "還還", "⿰木", "⿰木木木", "⿲木木", "⿰木a", "⿰木 木", "゙",
                                   "⿰", "x" * 65, "⿰木\u200b", "⿰木あ", "⿰木ー"])
def test_anything_else_is_refused(value):
    with pytest.raises(ValueError):
        representation.check_text(value)


def test_what_is_typed_takes_the_scheme_it_is_written_in():
    assert representation.typed("𮟃") == Representation("unicode", "𮟃")
    assert representation.typed("⿺辶𦊷") == Representation("ids", "⿺辶𦊷")
    assert representation.typed("葛\U000E0100") == Representation("ivs", "葛\U000E0100")
    with pytest.raises(ValueError, match="namespace"):
        representation.typed("")


@pytest.mark.parametrize("bad", [Representation("mj", "MJ12345"), Representation("glyphwiki", "U2E7C3"),
                                 Representation("pua", ""), Representation("pua", "", "example"),
                                 Representation("pua", "木", "example", "1"), Representation("ids", "木"),
                                 Representation("ivs", "葛"), Representation("unicode", "葛\U000E0100"),
                                 Representation("unicode", "⿰木木"), Representation("lsk", "x")])
def test_each_scheme_refuses_a_value_it_cannot_hold(bad):
    with pytest.raises(ValueError):
        representation.check(bad)


def test_the_registries_and_a_namespaced_private_use_form_are_held():
    for good in (Representation("mj", "MJ012345", version="006.01"), Representation("glyphwiki", "u2e7c3-j"),
                 Representation("pua", "", "example", "1")):
        assert representation.check(good) is good


def test_a_text_names_its_characters_and_descriptions_one_after_another():
    # apps/cloudflare/src/representation.test.ts holds the same values.
    assert representation.written("說⿰月兊説") == ["說", "⿰月兊", "説"]
    assert representation.written("⿰氵⿵戊天⿱𥫗冊") == ["⿰氵⿵戊天", "⿱𥫗冊"]
    assert representation.written("葛\U000E0100峰") == ["葛\U000E0100", "峰"]
    assert representation.written("峰⿰山") == ["峰"]
    assert representation.written("⿰山a峰") == []
    assert representation.written("") == []
    assert representation.written("峰" + "〾" * 2000 + "山峯") == ["峰"]


def test_ids_are_what_the_worker_derives_for_the_same_names():
    # The Worker's representation.test.ts holds the same values.
    vectors = {"𮟃": ("rp:b78a8585df2e755ac741ca9c16c933f4", "fm:9a7e168e47aef52e2958cff4ba7cf858"),
               "⿺辶𦊷": ("rp:4fd4eff3084f8bbbe5489e119eea2862", "fm:9c8fb02868fdcbc3357a0b63ab17f5f4"),
               "葛\U000E0100": ("rp:e3640385ca612cd97bec3b1e527fd705", "fm:8b7650bbf9099669cfa0f0132a3bd18a")}
    for value, (rep, form) in vectors.items():
        typed = representation.typed(value)
        assert (typed.id, representation.anchored_form(typed)) == (rep, form)
    assert Representation("pua", "", "example", "1").id != Representation("pua", "", "example", "2").id


def test_a_compatibility_ideograph_stands_for_a_unified_one_and_the_blocks_unified_ideographs_do_not():
    # 說 U+F96F and U+F9A1 stand for 說 U+8AAA, 突 U+FA55 for 突 U+7A81, 杓 U+2F8DC for 杓 U+6753.
    assert all(representation.compatibility(char) for char in "\uf96f\uf9a1\ufa55\U0002f8dc")
    # 﨑 U+FA11 and 﨟 U+FA1F are unified ideographs; a sequence and a description are no code point.
    assert not any(representation.compatibility(text) for text in ("說", "\ufa11", "\ufa1f", "說︀", "⿰言兌", "が", ""))


def test_a_typed_compatibility_ideograph_is_its_registered_figure_or_its_unified_ideograph():
    # 突 U+FA55 implements MJ030283, 突 U+7A81 U+E0103; 說 U+F96F has no registered figure.
    assert representation.typed("\ufa55") == representation.Representation("ivs", "突\U000e0103")
    assert representation.typed("\uf96f") == representation.Representation("unicode", "說")
    assert representation.stands_for("\ufa11") == "\ufa11"
    # With an explicit selector, only the base is unified; inside a description, a registered figure
    # keeps its IVS (艹 U+FA5D -> 艹+E0103, 艹 U+FA5E -> 艹+E0104) while an unregistered one unifies.
    assert representation.typed("\ufa55\U000e0103") == representation.Representation("ivs", "\u7a81\U000e0103")
    assert representation.typed("⿰\ufa55木") == representation.Representation("ids", "⿰\u7a81\U000e0103木")
    assert representation.typed("⿱艹化") == representation.Representation("ids", "⿱艹\U000e0103化")
    assert representation.typed("⿱艹化") == representation.Representation("ids", "⿱艹\U000e0104化")
    assert representation.typed("⿰\uf96f木") == representation.Representation("ids", "⿰說木")
    assert len(representation.figures()) == 89
    assert all(representation.compatibility(char) and len(sequence) == 2 for char, sequence in representation.figures().items())


def test_the_workers_figures_are_those_of_the_mj_table():
    import importlib.util
    path = Path(__file__).resolve().parents[1] / "scripts" / "build_han_compatibility.py"
    spec = importlib.util.spec_from_file_location("build_han_compatibility", path)
    build = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(build)
    assert build.MODULE.read_text(encoding="utf-8") == build.module()


def test_a_form_holding_a_part_no_code_point_names_is_typed_in_its_one_spelling():
    one = Representation("ids", "⿱&X-00087;龴")
    assert representation.typed("⿱{88}龴") == representation.typed("⿱⿵𠆢一龴") == representation.typed("⿱&X-00087;龴") == one
    assert representation.typed("⿱&X-00087;龴").id == one.id
    assert representation.described("⿱&X-00087;龴") and representation.written("⿱&X-00087;龴令") == ["⿱&X-00087;龴", "令"]
    # A part is one component however long its identifier: sixteen of them fit in a form.
    assert representation.check_text("⿰" * 15 + "&X-00087;" * 16)
    with pytest.raises(ValueError, match="no such part"):
        representation.typed("⿱{999}龴")
    for stale in ("⿱&X-01653;龴", "⿱&X-99999;龴", "⿱&CDP-8BD0;龴"):
        with pytest.raises(ValueError):
            representation.check(Representation("ids", stale))


def test_a_part_takes_no_variation_selector_and_a_long_form_fits_a_request():
    with pytest.raises(ValueError):
        representation.typed("⿱&X-00087;︀木")
    assert representation.typed("⿱⿵𠆢一木︀").value == "⿱&X-00087;木︀"
    longest = "⿰" * 31 + "&X-00087;" * 32
    assert representation.described(longest) and len(longest) <= representation.TEXT_LONGEST


def test_written_yao_forms_preserve_each_operand():
    assert representation.typed("&GW-u5e7a-j;") == Representation("ivs", "幺󠄀")
    assert representation.typed("&VR-5E7A-03;") == Representation("ids", "&VR-5E7A-03;")
    text = "⿰𦃃⿳亠⿴&X-00011;&VR-5E7A-02;十"
    assert representation.typed("⿰𦃃⿳亠⿴{11}&GW-u5e7a-t;十") == Representation("ids", text)
    assert representation.written("水" + text + "木") == ["水", text, "木"]
    with pytest.raises(ValueError):
        representation.typed("⿰木&VR-unknown;")


def test_curated_lossless_ids_component_folds_normalize_subtrees_conservatively():
    # apps/cloudflare/src/representation.test.ts holds the same cases.
    assert representation.typed("⿱⿰口口命") == representation.typed("⿱吅命") == Representation("ids", "⿱吅命")
    assert representation.typed("⿰亻⿱口⿰口口") == Representation("ids", "⿰亻品")
    assert representation.typed("⿰亻⿱⿰口口⿰口口") == Representation("ids", "⿰亻㗊")
    # Chaining into custom-part folds: ⿰口口 -> 吅, then ⿻土吅 -> &X-00746;.
    assert representation.typed("⿰亻⿻土⿰口口") == Representation("ids", "⿰亻&X-00746;")
    # The whole top-level IDS is never replaced with a single character.
    assert representation.typed("⿰口口") == Representation("ids", "⿰口口")
    assert representation.typed("⿱口⿰口口") == Representation("ids", "⿱口吅")
    # Subtrees with variation selectors or design-distinct parts stay unfolded.
    assert representation.typed("⿱⿰口\ufe00口命") == Representation("ids", "⿱⿰口\ufe00口命")
    assert representation.typed("⿱⿰十十早") == Representation("ids", "⿱⿰十十早")
    assert representation.typed("⿱⿰口口命").id == representation.typed("⿱吅命").id
    assert representation.typed("⿱⿰亻匕木") == Representation("ids", "⿱⿰亻匕木")
    assert representation.typed("⿰木⿱口口") == Representation("ids", "⿰木⿱口口")
    # Asymmetric lossless folds (太, 犬, 𫩏): ⿳吅⿱大丶吅 -> ⿳吅太吅 and ⿳吅太⿴口丨 -> ⿳吅太𫩏,
    # while ⿻大丶 and ⿻口丨 stay unfolded.
    assert representation.typed("⿳吅⿱大丶吅") == representation.typed("⿳吅⿵大丶吅") == Representation("ids", "⿳吅太吅")
    assert representation.typed("⿳吅太⿴囗丨") == representation.typed("⿳吅太⿴口丨") == Representation("ids", "⿳吅太𫩏")
    assert representation.typed("⿳吅⿺大丶𫩏") == Representation("ids", "⿳吅犬𫩏")
    assert representation.typed("⿳𫩏⿻大丶𫩏") == Representation("ids", "⿳𫩏⿻大丶𫩏")
    assert representation.typed("⿰木⿻口丨") == Representation("ids", "⿰木⿻口丨")


def test_the_workers_ids_folds_match_the_vocab_table():
    import importlib.util
    path = Path(__file__).resolve().parents[1] / "scripts" / "build_ids_folds.py"
    spec = importlib.util.spec_from_file_location("build_ids_folds", path)
    build = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(build)
    assert build.MODULE.read_text(encoding="utf-8") == build.module()


# Two spellings of one character each, both of which sources use.
ONE_CHARACTER = (
    ("⿰⿰冫丨又", "⿰丬又"), ("⿰⿱⿱一巛⿸厂一充", "⿰⿳一巛⿸厂一充"), ("⿰⿱⿱一巛⿸厂二充", "⿰⿳一巛⿸厂二充"),
    ("⿰⿱⿱一巛⿸厂二少", "⿰⿳一巛⿸厂二少"), ("⿰⿱⿱一巛⿸厂二欠", "⿰⿳一巛⿸厂二欠"), ("⿰土⿱山是", "⿰土𪩃"),
    ("⿰扌⿱穴犮", "⿰扌𥥛"), ("⿰日⿱而火", "⿰日䎡"), ("⿰氵⿱丁灬", "⿰氵𭴀"), ("⿰禾⿰句攵", "⿰禾敂"), ("⿰革⿱免免", "⿰革𭀰"),
    ("⿱⿰土东土", "⿱𪣆土"), ("⿱⿰臣又見", "⿱臤見"), ("⿱日⿰月月", "⿱日朋"), ("⿱艹⿰立旬", "⿱艹𮄮"), ("⿱艹⿱歮糸", "⿱蕋糸"),
    ("⿱見⿰見見", "⿱見覞"), ("⿵門⿱一口", "⿵門𠮛"),
)
# Pairs that look alike and are not settled as one character.
TWO_CHARACTERS = (("⿰氵⿱厽尒", "⿰氵㕘"), ("⿰金⿱厽尒", "⿰金㕘"), ("⿰氵⿳亡罒⿰羘几", "⿰氵𮊵"), ("⿱艹夻", "⿱芖口"), ("⿱雨⿱田八", "⿳雨田八"))


@pytest.mark.parametrize("source, kept", ONE_CHARACTER)
def test_two_spellings_of_one_character_come_to_one(source, kept):
    assert representation.one_spelling(source) == representation.one_spelling(kept) == kept


@pytest.mark.parametrize("one, other", TWO_CHARACTERS)
def test_an_unsettled_pair_stays_two(one, other):
    assert (representation.one_spelling(one), representation.one_spelling(other)) == (one, other)


def test_the_editor_s_name_for_a_plain_part_is_that_part():
    assert representation.typed("&GW-u5929-g;") == representation.typed("天")
    assert representation.one_spelling("⿰&GW-u5929-g;木") == "⿰天木"
    assert representation.one_spelling("⿰&GW-u5929-g;\U000e0100木") is None


def test_only_a_well_formed_description_has_one_spelling():
    for value in (None, "", "木", "⿰木", "⿰木木木", "木\U000e0100"):
        assert representation.one_spelling(value) is None


def test_every_ids_fold_is_settled_and_unambiguous():
    from glyph_atlas import custom_parts, ids_folds

    folds = ids_folds.table()
    assert folds
    for sequence, component in folds.items():
        folded = custom_parts.spelt(f"⿰{sequence}木")
        assert folded == f"⿰{component}木"
        assert custom_parts.spelt(folded) == folded
        # A whole description becomes another description, never a character.
        assert custom_parts.spelt(sequence) == (component if representation.is_sequence(component) else sequence)


def test_compose_keeps_compatibility_ideographs_and_form_text_reads_them_as_stored():
    # 䕃 U+4543 U+E0103 (MJ004167) is described with 艹 U+FA5E, the split grass head; NFC joins it.
    split = "⿱\ufa5e隂\U000e0100"
    assert representation.compose(split) == split
    assert representation.compose("か\u3099\ufa66") == "が\ufa66"
    assert representation.form_text("⿱\ufa5e隂") == "⿱艹\U000e0104隂"
    assert representation.form_text("⿰\uf96f木") == "⿰說木"


def test_hooked_you_spelling_accepted_standalone_and_in_compounds() -> None:
    assert representation.described("#(-㇝x1㇇)")
    assert representation.described("⿰口#(-㇝x1㇇)")
    assert representation.typed("#(-㇝x1㇇)").value == "#(-㇝x1㇇)"
    assert representation.typed("#(㇝㇇^,0x1)").value == "#(-㇝x1㇇)"
    assert representation.typed("⿰口#(-㇝x1㇇)").value == "⿰口#(-㇝x1㇇)"


def test_variant_operands_are_accepted_standalone_and_in_compounds() -> None:
    parts = [f"&VR-{host}-0{n};" for host in ("793B", "8864", "7CF9") for n in (1, 2, 3)] + ["&VR-5E7A-04;", "&VR-5902-02;", "&VR-5902-06;", "&VR-544A-03;"]
    for part in parts:
        assert representation.typed(part) == Representation("ids", part)
        assert representation.typed(f"⿰{part}申") == Representation("ids", f"⿰{part}申")
    assert not representation.described("⿰&VR-793B-09;申")
