import pytest

from glyph_atlas.edition_tags import book_edition_tags, edition_search_terms


@pytest.mark.parametrize("book", ["guangyun-siku:1", "hongwu-zhengyun-commons:16"])
def test_siku_editions_have_a_shared_label_and_search_aliases(book):
    assert book_edition_tags(book) == ["siku"]
    terms = edition_search_terms(book)
    for alias in ["四庫", "四库", "四庫本", "四库版", "siku quanshu"]:
        assert alias in " ".join(terms).lower()


@pytest.mark.parametrize("book", ["guangyun-song:1", "guangyun-siku-other:1", "hongwu-zhengyun:1", ""])
def test_other_editions_are_not_tagged(book):
    assert book_edition_tags(book) == []
    assert edition_search_terms(book) == []
