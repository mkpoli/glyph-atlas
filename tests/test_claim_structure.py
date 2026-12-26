"""A form filed under a 構形: the claim, the group it joins, moving it and taking the claim back."""

from __future__ import annotations

import sqlite3
from urllib.parse import quote
from uuid import uuid4

from fastapi.testclient import TestClient
from test_review_atlas import dataset  # noqa: F401

from glyph_atlas import custom_parts, structures
from glyph_atlas.review.server import create_app

BESIDE, ABOVE = structures.for_character("峰"), structures.for_character("峯")
FORM = "⿰山夅"


def file(client: TestClient, form: str, *, reviewer: str = "ann", status: int = 200, **named) -> dict:
    response = client.post(
        "/atlas/forms/" + quote(form, safe="") + "/structure",
        json={"id": str(uuid4()), "client_id": reviewer, **named},
    )
    assert response.status_code == status, response.text
    return response.json()


def groups(client: TestClient, chars: str) -> list[dict]:
    return client.get("/layers/structures", params={"c": chars}).json()["items"]


def test_a_written_value_is_filed_under_a_structure_and_moves(dataset):  # noqa: F811
    client = TestClient(create_app(dataset))
    assert BESIDE.id != ABOVE.id
    # 峯 stands with 峰 once a reader files it there, whatever its description gives.
    assert [group["chars"] for group in groups(client, "峰峯")] == [["峰"], ["峯"]]
    first = file(client, "峯", char="峰", replace=True)
    assert first["structures"] == [{"structure": BESIDE.id, "label": BESIDE.label, "by": ["ann"]}]
    assert first["replaced"] == []
    assert groups(client, "峰峯") == [
        {"id": BESIDE.id, "label": BESIDE.label, "chars": ["峰", "峯"], "claimed": {"峯": ["ann"]}}
    ]
    # A description nobody chose gets its form with the claim, and a move takes the earlier claim back.
    assert file(client, FORM, char="峯")["structures"][0]["structure"] == ABOVE.id
    moved = file(client, FORM, char="峰", replace=True)
    assert moved["replaced"] == [ABOVE.id]
    assert [value["structure"] for value in moved["structures"]] == [BESIDE.id]
    # A structure a claim has named is named by its id; one no claim has named is refused. A form two
    # readers filed apart stands under one structure, and the other is listed.
    assert file(client, FORM, structure=ABOVE.id, reviewer="bob")["id"] == moved["id"]
    first, second = sorted([(BESIDE, "ann"), (ABOVE, "bob")], key=lambda pair: pair[0].id)
    answer = client.get("/layers/structures", params={"c": FORM}).json()
    assert answer["items"] == [{"id": first[0].id, "label": first[0].label, "chars": [FORM], "claimed": {FORM: [first[1]]}}]
    assert answer["filed"] == {FORM: [{"id": second[0].id, "label": second[0].label, "by": [second[1]]}]}
    file(client, FORM, structure="st:" + "0" * 32, status=422)
    # Only the reader's own claim is theirs to take back, and the form returns to what it is built as.
    file(client, "峯", structure=BESIDE.id, remove=True, reviewer="bob", status=409)
    assert file(client, "峯", structure=BESIDE.id, remove=True)["replaced"] == [BESIDE.id]
    assert [group["chars"] for group in groups(client, "峰峯")] == [["峰"], ["峯"]]


def test_a_filing_refuses_what_names_nothing(dataset):  # noqa: F811
    client = TestClient(create_app(dataset))
    file(client, "⿰山", char="峰", status=422)
    file(client, "峯", char="峰峯", status=422)
    file(client, "fm:" + "0" * 32, char="峰", status=404)


def test_a_regional_shape_has_its_characters_structure(dataset):  # noqa: F811
    """杮's K shape ⿰木市 stands under 杮's ⿰木巿; written alone it is 柿's."""
    client = TestClient(create_app(dataset))
    shingle, alone = structures.for_character("杮"), structures.for_ids("⿰木市")
    assert shingle.id != alone.id
    assert client.get("/layers/structures", params={"c": "⿰木市", "of": "杮"}).json()["items"] == [
        {"id": shingle.id, "label": shingle.label, "chars": ["⿰木市"]}]
    assert groups(client, "⿰木市")[0]["id"] == alone.id
    assert file(client, "⿰木市", char="⿰木市", of="杮")["structures"][0]["structure"] == shingle.id
    file(client, "⿰木市", char="⿱山夆", of="杮", status=422)


def fold(client: TestClient, source: dict, into: dict | None, *, reviewer: str = "ann", status: int = 200) -> dict:
    body = {"id": str(uuid4()), "client_id": reviewer, "from": source, **({"into": into} if into else {"remove": True})}
    response = client.post("/atlas/structures/folds", json=body)
    assert response.status_code == status, response.text
    return response.json()


def test_a_layout_stands_under_the_structure_it_is_one_of(dataset):  # noqa: F811
    """𽓻, the seal character of 遇, is ⿰辵禺 and stands under ⿺辶禺."""
    client = TestClient(create_app(dataset))
    meet, beside = structures.for_character("遇"), structures.for_character("𽓻")
    part = {"id": beside.id, "label": "⿰辵禺", "by": [], "chars": ["𽓻"]}
    assert groups(client, "遇𽓻") == [{"id": meet.id, "label": "⿺辶禺", "chars": ["遇", "𽓻"], "folded": [part]}]
    assert client.get("/layers/ids", params={"c": "𽓻"}).json()["structure"] == {
        "id": beside.id, "label": "⿰辵禺"}
    # A reader's filing of the seal character under the structure holds its place there.
    file(client, "𽓻", char="𽓻")
    assert groups(client, "遇𽓻")[0]["folded"] == [part]
    # The structure it stands under can be named by it, though no claim has named that one.
    assert file(client, "嵐", char="𽓻", head=True)["structures"][0]["structure"] == meet.id
    file(client, "嵐", char="遇", head=True, status=422)
    file(client, "嵐", char="𽓻", head=True, remove=True)
    # What stands there does not depend on what else is asked for.
    file(client, "峰", char="𽓻")
    assert [(group["id"], group["chars"]) for group in groups(client, "峰")] == [(meet.id, ["峰"])]
    # Folds and layouts are followed to one end: 遇's structure folded into ⿰辵丌, which stands under ⿺辶丌.
    fold(client, {"char": "遇"}, {"char": "\U0003ddb3"})
    end = structures.for_character("䢋")
    assert [(group["id"], group["chars"]) for group in groups(client, "遇𽓻")] == [(end.id, ["遇", "𽓻"])]
    # A reader's fold of 遇's structure is followed on, and one under the layout wins.
    fold(client, {"char": "遇"}, {"char": "嵐"})
    assert [(group["id"], group["chars"]) for group in groups(client, "嵐遇𽓻")] == [(structures.for_character("嵐").id, ["嵐", "遇", "𽓻"])]
    fold(client, {"char": "遇"}, {"char": "𽓻"})
    assert [(group["id"], group["chars"]) for group in groups(client, "遇𽓻")] == [(beside.id, ["遇", "𽓻"])]


def test_a_structure_folds_into_another_and_its_forms_join_that_group(dataset):  # noqa: F811
    client = TestClient(create_app(dataset))
    wind = structures.for_character("嵐")
    folded = fold(client, {"char": "峯"}, {"char": "峰"})
    assert folded == {"structure": ABOVE.id, "replaced": None,
                      "folds_into": {"id": BESIDE.id, "label": BESIDE.label, "by": ["ann"]}}
    assert groups(client, "峰峯") == [{
        "id": BESIDE.id, "label": BESIDE.label, "chars": ["峰", "峯"],
        "folded": [{"id": ABOVE.id, "label": ABOVE.label, "by": ["ann"], "chars": ["峯"]}],
    }]
    # Folds are followed to their end, and one that would lead back is refused.
    fold(client, {"structure": BESIDE.id}, {"char": "嵐"})
    assert [(group["id"], group["chars"]) for group in groups(client, "峰峯嵐")] == [(wind.id, ["峰", "峯", "嵐"])]
    fold(client, {"char": "嵐"}, {"char": "峯"}, status=409)
    fold(client, {"char": "峰"}, {"char": "峯"}, status=409)
    fold(client, {"char": "峰"}, {"char": "峰"}, status=422)
    assert fold(client, {"char": "峯"}, {"char": "峰"})["replaced"] is None
    # A reader's new fold replaces their earlier one; only their own fold is theirs to take back.
    assert fold(client, {"char": "峯"}, {"char": "嵐"})["replaced"] == BESIDE.id
    fold(client, {"structure": ABOVE.id}, None, reviewer="bob", status=409)
    assert fold(client, {"structure": ABOVE.id}, None)["folds_into"] is None
    assert fold(client, {"structure": BESIDE.id}, None)["folds_into"] is None
    assert [group["chars"] for group in groups(client, "峰峯嵐")] == [["峰"], ["峯"], ["嵐"]]
    # Another reader's fold replaces the one that stands.
    fold(client, {"char": "峯"}, {"char": "峰"})
    assert fold(client, {"char": "峯"}, {"char": "嵐"}, reviewer="bob") == {
        "structure": ABOVE.id, "replaced": BESIDE.id, "folds_into": {"id": wind.id, "label": wind.label, "by": ["bob"]}}
    assert [group["chars"] for group in groups(client, "峰峯嵐")] == [["峰"], ["峯", "嵐"]]


def test_a_reader_written_label_takes_the_canonical_structure(dataset):  # noqa: F811
    client = TestClient(create_app(dataset))
    custom = structures.custom("⿰木𡗗")
    assert custom.scheme == structures.SCHEME
    assert custom.policy == structures.POLICY
    # Variation selectors are dropped when reading the label.
    filed = file(client, "峯", label="⿰木\U000e0100𡗗", replace=True)
    assert filed["structures"] == [{"structure": custom.id, "label": "⿰木𡗗", "by": ["ann"]}]
    assert groups(client, "峯") == [{"id": custom.id, "label": "⿰木𡗗", "chars": ["峯"], "claimed": {"峯": ["ann"]}}]
    # A structure can fold into one named by a label, and one named by a label can fold into another.
    folded = fold(client, {"char": "峰"}, {"label": "⿰木𡗗"})
    assert folded == {"structure": BESIDE.id, "replaced": None, "folds_into": {"id": custom.id, "label": "⿰木𡗗", "by": ["ann"]}}
    another = structures.custom("⿱山丰")
    assert fold(client, {"label": "⿱山丰"}, {"char": "峰"})["structure"] == another.id
    # Non-IDS, approximate, subtracting, and malformed labels are refused.
    file(client, "峯", label="峰", status=422)
    file(client, "峯", label="〾⿻一乚", status=422)
    file(client, "峯", label="㇯鸟丶", status=422)
    file(client, "峯", label="⿰木", status=422)


def test_a_label_and_its_expanded_or_regional_shapes_are_one_structure(dataset):  # noqa: F811
    client = TestClient(create_app(dataset))
    target = structures.for_character("䁼")
    for label in ("⿰目墨", "⿰目⿱黑土", "⿰目⿱黒土"):
        filed = file(client, FORM, label=label, replace=True)
        assert filed["structures"] == [{"structure": target.id, "label": target.label, "by": ["ann"]}]
        derived = client.get("/layers/structures", params={"c": label, "derived": 1}).json()
        assert derived["items"] == [{"id": target.id, "label": target.label, "chars": [label]}]


def test_a_label_with_a_numbered_part_reads_the_canonical_structure(dataset):  # noqa: F811
    client = TestClient(create_app(dataset))
    for char, label in (("即", "⿰&X-00018;卩"), ("島", "⿹&X-00047;山"), ("鵖", "⿰&X-00018;鳥")):
        target = structures.for_character(char)
        filed = file(client, FORM, label=label, replace=True)
        assert filed["structures"] == [{"structure": target.id, "label": target.label, "by": ["ann"]}]
        derived = client.get("/layers/structures", params={"c": label, "derived": 1}).json()
        assert derived["items"] == [{"id": target.id, "label": custom_parts.normalise_tokens(target.label), "chars": [label]}]


def test_a_derived_label_keeps_its_own_structure_instead_of_its_layout(dataset):  # noqa: F811
    client = TestClient(create_app(dataset))
    beside = structures.for_ids("⿰辵禺")
    answer = client.get("/layers/structures", params={"c": "⿰辵禺", "derived": 1}).json()
    assert answer == {"items": [{"id": beside.id, "label": beside.label, "chars": ["⿰辵禺"]}]}


def test_a_legacy_custom_structure_keeps_its_id_and_claims(dataset):  # noqa: F811
    client = TestClient(create_app(dataset))
    legacy = structures._identity("⿰木𡗗", scheme=structures.CUSTOM_SCHEME, policy=structures.CUSTOM_POLICY)
    regional = structures._identity("⿰户木", scheme=structures.CUSTOM_SCHEME, policy=structures.CUSTOM_POLICY)
    with sqlite3.connect(dataset / "review.sqlite") as conn:
        conn.execute("INSERT INTO structures(id,label,scheme,version,policy,created_by,created_at) "
                     "VALUES(?,?,'custom-ids','1','custom-v1','reader','2026-12-06T00:00:00Z')", (legacy, "⿰木𡗗"))
        conn.execute("INSERT INTO structures(id,label,scheme,version,policy,created_by,created_at) "
                     "VALUES(?,?,'custom-ids','1','custom-v1','reader','2026-12-06T00:00:00Z')", (regional, "⿰户木"))
    assert client.get("/layers/structures", params={"c": "⿰木𡗗", "derived": 1}).json() == {
        "items": [{"id": legacy, "label": "⿰木𡗗", "chars": ["⿰木𡗗"]}]
    }
    filed = file(client, FORM, label="⿰木𡗗", replace=True)
    assert filed["structures"] == [{"structure": legacy, "label": "⿰木𡗗", "by": ["ann"]}]
    assert file(client, FORM, label="⿰木𡗗", remove=True)["structures"] == []
    assert client.get("/layers/structures", params={"c": "⿰户木", "derived": 1}).json() == {
        "items": [{"id": regional, "label": "⿰户木", "chars": ["⿰户木"]}]
    }
    regional_filed = file(client, FORM, label="⿰户木", replace=True)
    assert regional_filed["structures"] == [{"structure": regional, "label": "⿰户木", "by": ["ann"]}]
    assert file(client, FORM, label="⿰户木", remove=True)["structures"] == []


def test_encoded_for_ids_canonicalizes_exact_spellings_and_keeps_regional_shapes():
    assert structures.encoded_for_ids("⿰目墨") == "䁼"
    assert structures.encoded_for_ids("⿰目⿱黑土") == "䁼"
    assert structures.encoded_for_ids("⿰目⿱黒土") is None
    assert structures.encoded_for_ids("⿱黑土") is None
    assert structures.encoded_for_ids("⿱黒土") is None
    assert structures.encoded_for_ids("⿰&X-00018;卩") == "即"
    assert structures.encoded_for_ids("⿺辶\U000e0101禺\U000e0101") is None


def test_encoded_for_ids_reads_the_same_parts_grouped_otherwise():
    # apps/cloudflare/src/structureCanon.test.ts holds the same values.
    for ids in ("⿱策貝", "⿳𥫗朿貝", "⿱⿱𥫗朿貝", "⿱𥫗⿱朿貝", "⿱𥫗𧵩"):
        assert structures.encoded_for_ids(ids) == "𥴹", ids
    assert structures.encoded_for_ids("⿲𥫗朿貝") is None
    assert structures.encoded_for_ids("⿳朿𥫗貝") is None
