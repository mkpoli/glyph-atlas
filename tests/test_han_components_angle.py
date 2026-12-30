from glyph_atlas.han_components import _tree


def test_han_components_parses_turned_angle_ids():
    assert _tree("⿿[90]山") == ("⿿[90]", [("leaf", "山")])
    assert _tree("⿰亻⿿[-45]山") == ("⿰", [("leaf", "亻"), ("⿿[-45]", [("leaf", "山")])])
