"""The IDS bot: which descriptions it reads, what it answers, and how it keeps its place in the stream."""

from __future__ import annotations

import json
import logging
import struct
import zlib

import ids_bot

USER = "@idsbot:example"
ROOM = "!room:example"
SAMPLE_PNG = ids_bot.PNG_MAGIC + struct.pack(">I4sII", 13, b"IHDR", 1200, 630) + b"\x08\x06\x00\x00\x00"


def make_png(width: int, height: int, rgba: tuple[int, int, int, int], *, row0_filter: int = 0) -> bytes:
    """Build a valid 8-bit RGBA PNG of solid color `rgba` for stitching tests."""
    bpp = 4
    pixel = bytes(rgba)
    row = pixel * width
    if row0_filter == 0:
        first = b"\x00" + row
    elif row0_filter in (1, 4):
        filt = bytearray(row)
        for i in range(len(filt) - 1, bpp - 1, -1):
            filt[i] = (filt[i] - filt[i - bpp]) & 0xFF
        first = bytes([row0_filter]) + bytes(filt)
    elif row0_filter == 2:
        first = b"\x02" + row
    elif row0_filter == 3:
        filt = bytearray(row)
        for i in range(len(filt) - 1, bpp - 1, -1):
            filt[i] = (filt[i] - (filt[i - bpp] >> 1)) & 0xFF
        first = b"\x03" + bytes(filt)
    else:
        raise ValueError(row0_filter)
    raw = first + (b"\x00" + row) * (height - 1)
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return (
        ids_bot.PNG_MAGIC
        + ids_bot._png_chunk(b"IHDR", ihdr)
        + ids_bot._png_chunk(b"IDAT", zlib.compress(raw))
        + ids_bot._png_chunk(b"IEND", b"")
    )


def message(body: str, sender: str = "@reader:example", msgtype: str = "m.text", **content):
    return {"type": "m.room.message", "sender": sender, "event_id": "$event", "room_id": ROOM,
            "content": {"msgtype": msgtype, "body": body, **content}}


class Fake:
    """A Matrix that answers from a queue and records every call."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.calls = []
        self.uploads = []

    def call(self, method, path, *, params=None, body=None, timeout=None):
        self.calls.append((method, path, params, body))
        if not self.answers:
            raise AssertionError(f"no answer left for {method} {path}")
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    def upload(self, data, content_type, filename, *, timeout=None):
        self.uploads.append((data, content_type, filename))
        if not self.answers:
            raise AssertionError(f"no answer left for upload {filename}")
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


def fake_card(_sequence: str) -> bytes:
    return SAMPLE_PNG


def test_reads_each_description_in_a_message():
    assert ids_bot.sequences("⿱⿻韦丷吋 ⿳⿻韦丷一吋") == ["⿱⿻韦丷吋", "⿳⿻韦丷一吋"]


def test_leaves_the_prose_around_a_description_alone():
    assert ids_bot.sequences("how about ⿰木木?") == ["⿰木木"]
    assert ids_bot.sequences("⿰木木、是林") == ["⿰木木"]
    assert ids_bot.sequences("（⿰木木）") == ["⿰木木"]
    assert ids_bot.sequences("⿰木木 ") == ["⿰木木"]


def test_needs_a_description_to_stand_as_a_word_of_its_own():
    assert ids_bot.sequences("用⿰表示左右结构") == []
    assert ids_bot.sequences("⿱は上下構造を表す") == []
    assert ids_bot.sequences("⿰木木是林") == []


def test_ignores_prose_brackets_and_quotes_after_lone_operators():
    assert ids_bot.sequences("您是说组字器不认 ⿽（U+2FFD，右下包围）吧？") == []
    assert ids_bot.sequences("⿽(U+2FFD) is surround from lower right") == []
    assert ids_bot.sequences("「⿰」和「⿱」都是常用符号") == []
    assert ids_bot.sequences("⿽⟨U+2FFD⟩") == []
    assert ids_bot.sequences("写的「⿽大⺀」的") == ["⿽大⺀"]
    assert ids_bot.sequences("⿰木#(「)") == ["⿰木#(「)"]
    assert ids_bot.sequences("⿰⟨⟩") == ["⿰⟨⟩"]


def test_reads_each_description_once():
    assert ids_bot.sequences("⿰木木 and ⿰木木") == ["⿰木木"]


def test_reads_a_variation_selector_with_its_component():
    assert ids_bot.sequences("⿰木\uFE0F木") == ["⿰木\uFE0F木"]


def test_reads_the_zi_tools_modifier_after_an_operator():
    assert ids_bot.sequences("⿻[1:]丨日") == ["⿻[1:]丨日"]
    assert ids_bot.sequences("⿻[1.]丨日") == ["⿻[1.]丨日"]


def test_reads_adjacent_descriptions_without_a_break_between_them():
    assert ids_bot.sequences("⿰木木⿰日曰") == ["⿰木木", "⿰日曰"]
    assert ids_bot.sequences("大肥魚 順便加下 ⿰土蘇⿰土格𡔔") == ["⿰土蘇", "⿰土格"]


def test_needs_a_complete_description():
    assert ids_bot.sequences("⿰") == []
    assert ids_bot.sequences("⿰木") == []
    assert ids_bot.sequences("⿱⿻韦") == []
    assert ids_bot.sequences("⿰ 木 木") == []


def test_leaves_fragments_of_an_incomplete_operator_run_alone():
    for text in ("按⿰⿱⿴排字", "⿰⿱⿴排字", "（⿰⿱⿴排字）", "⿰⿾木"):
        assert ids_bot.sequences(text) == []
        assert ids_bot.wanted(message(text), USER) == []


def test_reads_separate_descriptions_around_an_incomplete_operator_run():
    for separator in (" ", "\n", "\u3000"):
        text = "⿰木木" + separator + "⿰⿱⿴排字" + separator + "⿱日月"
        assert ids_bot.sequences(text) == ["⿰木木", "⿱日月"]
    assert ids_bot.sequences("⿰⿱⿴排字木木⿱日月") == ["⿰⿱⿴排字木木", "⿱日月"]


def test_composes_descriptions_with_punctuation_components_and_safe_links():
    assert ids_bot.sequences("⿱⿲0.9魚") == ["⿱⿲0.9魚"]
    assert ids_bot.sequences("⿱⿲0.⿱.9魚") == ["⿱⿲0.⿱.9魚"]
    assert ids_bot.link("⿱⿲0.9魚") == "https://ids.mkpo.li/%E2%BF%B1%E2%BF%B20.9%E9%AD%9A"
    for seq in ("⿲木/木", "⿲木?木", "⿲木#木", "⿲木%木"):
        assert ids_bot.sequences(seq) == [seq]
        assert ids_bot.link(seq).startswith("https://ids.mkpo.li/?ids=")


def test_reads_hangul_jamo_clusters_and_korean_tone_marks():
    assert ids_bot.sequences("⿰\u1100\u1161木") == ["⿰\u1100\u1161木"]
    assert ids_bot.sequences("⿰\ua960\ud7b0\ud7cb木") == ["⿰\ua960\ud7b0\ud7cb木"]
    assert ids_bot.sequences("⿰가\u302e木") == ["⿰가\u302e木"]
    assert ids_bot.sequences("⿰\u1100\u1161\u302f木") == ["⿰\u1100\u1161\u302f木"]
    assert ids_bot.sequences("⿰木{1}\u302e") == ["⿰木{1}\u302e"]


def test_reads_trailing_loose_marks():
    assert ids_bot.sequences("⿰亻木ˊ") == ["⿰亻木ˊ"]
    assert ids_bot.sequences("（⿰ㄅㄚˇ）") == ["⿰ㄅㄚˇ"]
    assert ids_bot.sequences("⿻[1:]丨日ˊ") == ["⿻[1:]丨日ˊ"]
    assert ids_bot.sequences("⿰木木゛") == ["⿰木木゛"]
    assert ids_bot.sequences("⿰木木\u3099") == ["⿰木木\u3099"]
    assert ids_bot.sequences("⿰木木\u0897") == ["⿰木木\u0897"]
    assert ids_bot.sequences("⿰木木²") == ["⿰木木²"]
    assert ids_bot.sequences("⿰木木ˊ是林") == []


def test_reads_multi_codepoint_emoji_components():
    assert ids_bot.sequences("⿰👩🏽木") == ["⿰👩🏽木"]
    assert ids_bot.sequences("⿰👩\u200d👧木") == ["⿰👩\u200d👧木"]
    assert ids_bot.sequences("⿰😀\u0301木") == ["⿰😀\u0301木"]
    assert ids_bot.sequences("⿰🇯🇵🇺🇸") == ["⿰🇯🇵🇺🇸"]
    assert ids_bot.sequences("⿰1️⃣木") == ["⿰1️⃣木"]
    assert ids_bot.sequences("⿰1\u20e3\u0301木") == ["⿰1\u20e3\u0301木"]
    assert ids_bot.sequences("⿰☺\ufe0f\u3099木") == ["⿰☺\ufe0f\u3099木"]
    assert ids_bot.sequences("⿰👩\u200d👧\u0301木") == ["⿰👩\u200d👧\u0301木"]
    assert ids_bot.sequences("⿰🇯\u200d木") == ["⿰🇯\u200d木"]
    assert ids_bot.sequences("⿰😀\u200c木") == ["⿰😀\u200c木"]
    assert ids_bot.sequences("⿰😀\u0e33木") == ["⿰😀\u0e33木"]
    assert ids_bot.sequences("⿰❤\uff9e木") == ["⿰❤\uff9e木"]


def test_reads_an_emoji_newer_than_python_as_a_break():
    assert ids_bot.sequences("⿰木木\U0001fae9") == ["⿰木木"]
    assert ids_bot.sequences("\U0001fae9⿰木木") == ["⿰木木"]


def test_reads_no_hangul_filler_or_ignorable_as_a_component():
    for filler in "\u115f\u1160\u3164\uffa0\u034f":
        assert ids_bot.sequences("⿰木" + filler) == []


def test_reads_a_long_run_after_many_operators_quickly():
    import time

    for run in ("😀" + "\u0301" * 32000, "1" + "\u20e3" * 32000, "木" + "\u302e" * 32000):
        started = time.monotonic()
        ids_bot.sequences("⿰" * 150 + run)
        assert time.monotonic() - started < 0.2
    assert ids_bot.sequences("⿰🏴󠁧󠁢󠁥󠁮󠁧󠁿木") == ["⿰🏴󠁧󠁢󠁥󠁮󠁧󠁿木"]


def test_reads_custom_components_and_literal_braces_fallback():
    max_entity = "⿾&" + "a" * 47 + ";"
    assert ids_bot.sequences("⿰木{53}") == ["⿰木{53}"]
    assert ids_bot.sequences("⿾{1}") == ["⿾{1}"]
    assert ids_bot.sequences("⿰木&CDP-8BD0;") == ["⿰木&CDP-8BD0;"]
    assert ids_bot.sequences(max_entity) == [max_entity]
    assert ids_bot.sequences("⿾&1;") == []
    assert ids_bot.sequences("how about ⿳{1}?") == ["⿳{1}"]
    assert ids_bot.sequences("⿳{1}abc") == []
    assert ids_bot.sequences("⿰#(-𠃌㇉)木") == ["⿰#(-𠃌㇉)木"]
    assert ids_bot.link("⿰#(-𠃌㇉)木").startswith("https://ids.mkpo.li/?ids=")


def test_leaves_unassigned_ideographs_joined_to_prose_and_incomplete_slots_alone():
    assert ids_bot.sequences("用⿰𽀀木") == []
    assert ids_bot.sequences("⿰木𽀀𽀁") == []
    assert ids_bot.sequences("⿰木木\U0002ebf0") == []
    assert ids_bot.sequences("\U00018e00⿰木木") == []
    assert ids_bot.sequences("⿰㇀🏽") == ["⿰㇀🏽"]
    assert ids_bot.sequences("⿱艹⬚") == []
    assert ids_bot.sequences("⿰木⬚\ufe0f") == []
    assert ids_bot.sequences("⿰❤\u20e3") == []
    assert ids_bot.sequences("⿰木⿱\ufe0f木") == []
    assert ids_bot.sequences("⿱左右") == ["⿱左右"]
    assert ids_bot.sequences("小隹") == []


def test_reads_no_description_longer_than_the_workshop_does():
    longest = "⿾" * (ids_bot.LONGEST - 1) + "木"
    assert len(longest) == ids_bot.LONGEST
    assert ids_bot.sequences(longest) == [longest]
    assert ids_bot.sequences("⿾" * ids_bot.LONGEST) == []
    assert ids_bot.sequences("⿾" * (ids_bot.LONGEST - 1) + "木゛") == []
    assert ids_bot.sequences("⿾" * (ids_bot.LONGEST - 3) + "{53}") == []
    assert ids_bot.sequences("⿾" * (ids_bot.LONGEST - 3) + "⿰{1}木") == []


def test_skips_a_long_description_whole_and_links_no_fragment_of_it():
    chain = "木"
    for _ in range(100):
        chain = "⿰木" + chain
    assert len(chain) > ids_bot.LONGEST
    assert ids_bot.sequences(chain) == []
    pyramid = "⿰" + "⿰木木" + "⿱" * 255 + "木" * 256
    assert len(pyramid) == 515
    assert ids_bot.sequences(pyramid) == []


def test_leaves_its_own_messages_and_edits_alone():
    assert ids_bot.wanted(message("⿰木木"), USER) == ["⿰木木"]
    assert ids_bot.wanted(message("⿰木木", sender=USER), USER) == []
    edit = message("⿰木木", **{"m.new_content": {"msgtype": "m.text", "body": "⿰木木"},
                                "m.relates_to": {"rel_type": "m.replace", "event_id": "$old"}})
    assert ids_bot.wanted(edit, USER) == []


def test_leaves_messages_that_already_link_the_workshop_alone():
    assert ids_bot.wanted(message("see https://ids.mkpo.li/⿰木木"), USER) == []


def test_answers_below_a_quoted_reply():
    assert ids_bot.wanted(message("> <@reader:example> ⿰木木\n\n⿱日曰"), USER) == ["⿱日曰"]
    assert ids_bot.wanted(message("> <@idsbot:example> https://ids.mkpo.li/⿰木木\n\n⿱日曰"), USER) == ["⿱日曰"]


def test_leaves_malformed_content_alone():
    assert ids_bot.wanted({"type": "m.room.message", "sender": "@reader:example", "content": []}, USER) == []
    assert ids_bot.wanted({"type": "m.room.message", "sender": "@reader:example",
                           "content": {"msgtype": "m.text", "body": "⿰木木", "m.relates_to": "x"}}, USER) == ["⿰木木"]


def test_answers_at_most_ten_descriptions_of_one_message():
    body = " ".join("⿰" + chr(0x4E00 + i) + "木" for i in range(11))
    assert len(ids_bot.wanted(message(body), USER)) == 10


def test_reads_text_and_emotes_but_not_notices():
    assert ids_bot.wanted(message("⿰木木", msgtype="m.emote"), USER) == ["⿰木木"]
    assert ids_bot.wanted(message("⿰木木", msgtype="m.notice"), USER) == []
    assert ids_bot.wanted({"type": "m.room.member", "sender": "@reader:example"}, USER) == []
    assert ids_bot.wanted({"type": "m.room.message", "sender": "@reader:example",
                           "content": {"msgtype": "m.text", "body": 3}}, USER) == []


def test_answers_with_percent_encoded_fallback_links():
    content = ids_bot.reply_content(["⿰木木", "⿱日曰"], "$event")
    assert content["body"] == (
        "⿰木木 https://ids.mkpo.li/%E2%BF%B0%E6%9C%A8%E6%9C%A8\n"
        "⿱日曰 https://ids.mkpo.li/%E2%BF%B1%E6%97%A5%E6%9B%B0"
    )
    assert content["formatted_body"] == (
        '⿰木木 <a href="https://ids.mkpo.li/%E2%BF%B0%E6%9C%A8%E6%9C%A8">'
        "https://ids.mkpo.li/%E2%BF%B0%E6%9C%A8%E6%9C%A8</a>"
        '<br />⿱日曰 <a href="https://ids.mkpo.li/%E2%BF%B1%E6%97%A5%E6%9B%B0">'
        "https://ids.mkpo.li/%E2%BF%B1%E6%97%A5%E6%9B%B0</a>"
    )
    assert content["m.relates_to"] == {"m.in_reply_to": {"event_id": "$event"}}


def test_builds_image_reply_with_sequence_caption_and_dimensions():
    content = ids_bot.image_reply_content(
        "⿳宀大寸",
        "mxc://example/card1",
        size=len(SAMPLE_PNG),
        width=1200,
        height=630,
        event_id="$event",
    )
    url = "https://ids.mkpo.li/%E2%BF%B3%E5%AE%80%E5%A4%A7%E5%AF%B8"
    assert content["msgtype"] == "m.image"
    assert content["body"] == f"⿳宀大寸\n{url}"
    assert content["filename"] == ids_bot.card_filename("⿳宀大寸")
    assert content["filename"].isascii() and content["filename"].endswith(".png")
    assert content["formatted_body"] == f'⿳宀大寸<br /><a href="{url}">{url}</a>'
    assert content["url"] == "mxc://example/card1"
    assert content["info"] == {"mimetype": "image/png", "size": len(SAMPLE_PNG), "w": 1200, "h": 630}
    assert content["m.relates_to"] == {"m.in_reply_to": {"event_id": "$event"}}


def test_reads_png_dimensions_and_rejects_invalid_bytes():
    assert ids_bot.png_dimensions(SAMPLE_PNG) == (1200, 630)
    for bad in (b"", b"not a png", ids_bot.PNG_MAGIC + b"\x00" * 16):
        try:
            ids_bot.png_dimensions(bad)
        except ids_bot.CardError:
            pass
        else:
            raise AssertionError(f"accepted invalid PNG bytes: {bad!r}")


def test_names_the_same_transaction_for_the_same_message():
    assert ids_bot.transaction_id("$event") == ids_bot.transaction_id("$event")
    assert ids_bot.transaction_id("$event") != ids_bot.transaction_id("$other")
    assert ids_bot.transaction_id("$event", 0) != ids_bot.transaction_id("$event", 1)
    assert ids_bot.transaction_id("$event", 0) != ids_bot.transaction_id("$event", "fallback")


def test_waits_out_a_rate_limit_on_upload_and_send():
    matrix = Fake(
        ids_bot.MatrixError(429, "slow upload", 0),
        "mxc://example/card1",
        ids_bot.MatrixError(429, "slow send", 0),
        {"event_id": "$answer"},
    )
    bot = ids_bot.Bot(matrix, ids_bot.State(), fetch_card=fake_card)
    bot.user_id = USER
    bot.answer(ROOM, message("⿰木木"))
    assert len(matrix.uploads) == 2
    assert [call[0] for call in matrix.calls] == ["PUT", "PUT"]


def test_combines_multiple_descriptions_into_one_list_image():
    fetched = []
    card_a = make_png(12, 10, (255, 0, 0, 255), row0_filter=1)
    card_b = make_png(12, 10, (0, 255, 0, 255), row0_filter=4)

    def fetch(seq: str) -> bytes:
        fetched.append(seq)
        return card_a if seq == "⿱⿻韦丷吋" else card_b

    matrix = Fake(
        "mxc://example/list0",
        {"event_id": "$answer0"},
    )
    bot = ids_bot.Bot(matrix, ids_bot.State(), fetch_card=fetch)
    bot.user_id = USER
    bot.answer(ROOM, message("⿱⿻韦丷吋 ⿳⿻韦丷一吋"))
    assert fetched == ["⿱⿻韦丷吋", "⿳⿻韦丷一吋"]
    assert len(matrix.uploads) == 1
    assert len(matrix.calls) == 1
    method, path, _, body = matrix.calls[0]
    assert method == "PUT"
    assert path == (
        f"/_matrix/client/v3/rooms/%21room%3Aexample/send/m.room.message/{ids_bot.transaction_id('$event', 'list')}"
    )
    assert body["msgtype"] == "m.image"
    assert body["url"] == "mxc://example/list0"
    assert body["info"]["w"] == 12 and body["info"]["h"] == 10 + 8 + 10
    assert body["body"] == (
        f"⿱⿻韦丷吋 {ids_bot.link('⿱⿻韦丷吋')}\n"
        f"⿳⿻韦丷一吋 {ids_bot.link('⿳⿻韦丷一吋')}"
    )


def test_stack_pngs_reconstructs_all_row0_filters_and_falls_back_on_mismatch():
    cards = [make_png(8, 4, (10 * f, 20 * f, 30 * f, 255), row0_filter=f) for f in range(5)]
    combined = ids_bot.stack_pngs(cards, divider=2)
    w, h, bd, ct, raw = ids_bot._parse_png(combined)
    assert (w, h, bd, ct) == (8, 5 * 4 + 4 * 2, 8, 6)
    stride = 1 + w * 4
    # First row of each card should have filter 0 and exact reconstructed RGBA bytes.
    for idx in range(5):
        y = idx * (4 + 2)
        row = raw[y * stride:(y + 1) * stride]
        assert row[0] == 0
        assert row[1:5] == bytes((10 * idx, 20 * idx, 30 * idx, 255))

    # Mismatched widths raise CardError, and Bot gracefully falls back to individual cards.
    wide = make_png(10, 4, (1, 2, 3, 255))
    narrow = make_png(8, 4, (4, 5, 6, 255))
    matrix = Fake("mxc://example/c0", {"event_id": "$a0"}, "mxc://example/c1", {"event_id": "$a1"})
    bot = ids_bot.Bot(matrix, ids_bot.State(), fetch_card=lambda s: wide if s == "⿰木木" else narrow)
    bot.user_id = USER
    bot.answer(ROOM, message("⿰木木 ⿱日曰"))
    assert len(matrix.uploads) == 2 and len(matrix.calls) == 2
    matrix.answers.extend([{}, {}])
    bot.answer(ROOM, message("⿰木木 ⿱日曰") | {"event_id": "$again"})
    assert len(matrix.uploads) == 2
    assert [call[3]["url"] for call in matrix.calls[2:]] == ["mxc://example/c0", "mxc://example/c1"]


def test_falls_back_to_link_when_card_fetch_or_upload_fails():
    def fetch(seq: str) -> bytes:
        if seq == "⿱日曰":
            raise ids_bot.CardError("502: bad gateway")
        return SAMPLE_PNG

    matrix = Fake(
        "mxc://example/card0",
        {"event_id": "$answer0"},
        {"event_id": "$fallback"},
    )
    bot = ids_bot.Bot(matrix, ids_bot.State(), fetch_card=fetch)
    bot.user_id = USER
    bot.answer(ROOM, message("⿰木木 ⿱日曰"))
    assert len(matrix.calls) == 2
    assert matrix.calls[0][3]["msgtype"] == "m.image"
    assert matrix.calls[0][3]["body"] == f"⿰木木\n{ids_bot.link('⿰木木')}"
    assert matrix.calls[1][3]["msgtype"] == "m.text"
    assert matrix.calls[1][3]["body"] == "⿱日曰 https://ids.mkpo.li/%E2%BF%B1%E6%97%A5%E6%9B%B0"
    assert matrix.calls[1][1].endswith(f"/{ids_bot.transaction_id('$event', 'fallback')}")
    matrix.answers.append({})
    bot.answer(ROOM, message("⿰木木") | {"event_id": "$again"})
    assert len(matrix.uploads) == 1
    assert matrix.calls[2][3]["url"] == "mxc://example/card0"


def test_answers_nothing_to_a_message_without_a_description():
    matrix = Fake()
    bot = ids_bot.Bot(matrix, ids_bot.State(), fetch_card=fake_card)
    bot.user_id = USER
    bot.answer(ROOM, message("nothing here"))
    assert matrix.calls == []
    assert matrix.uploads == []


def test_one_malformed_event_does_not_stop_the_batch():
    matrix = Fake("mxc://example/card0", {"event_id": "$answer"})
    bot = ids_bot.Bot(matrix, ids_bot.State(), fetch_card=fake_card)
    bot.user_id = USER
    events = [{"type": "m.room.message", "sender": "@reader:example", "content": []}, message("⿰木木")]
    bot.process({"rooms": {"join": {ROOM: {"timeline": {"events": events}}}}})
    assert [call[0] for call in matrix.calls] == ["PUT"]


def test_warns_when_a_timeline_is_cut(caplog):
    matrix = Fake()
    bot = ids_bot.Bot(matrix, ids_bot.State(), fetch_card=fake_card)
    bot.user_id = USER
    with caplog.at_level(logging.WARNING, logger="ids-bot"):
        bot.process({"rooms": {"join": {ROOM: {"timeline": {"limited": True, "events": []}}}}})
    assert "cut" in caplog.text


def test_cycle_answers_the_batch_and_keeps_its_token(tmp_path):
    state = ids_bot.State(tmp_path / "state.json")
    matrix = Fake(
        {"next_batch": "s1", "rooms": {"join": {ROOM: {"timeline": {"events": [message("⿰木木")]}}}}},
        "mxc://example/card0",
        {"event_id": "$answer"},
    )
    bot = ids_bot.Bot(matrix, state, fetch_card=fake_card)
    bot.user_id = USER
    assert bot.cycle("s0") == "s1"
    method, path, params, _ = matrix.calls[0]
    assert (method, path) == ("GET", "/_matrix/client/v3/sync")
    assert params["since"] == "s0"
    assert params["timeout"] == str(ids_bot.SYNC_TIMEOUT_MS)
    assert json.loads(state.path.read_text(encoding="utf-8")) == {"since": "s1"}


def test_the_first_sync_is_read_without_answering_it(tmp_path):
    state = ids_bot.State(tmp_path / "state.json")
    matrix = Fake({"next_batch": "s1", "rooms": {"join": {ROOM: {"timeline": {"events": [message("⿰木木")]}}}}})
    bot = ids_bot.Bot(matrix, state)
    bot.user_id = USER
    assert bot.initial_sync() == "s1"
    assert [call[0] for call in matrix.calls] == ["GET"]
    assert json.loads(state.path.read_text(encoding="utf-8")) == {"since": "s1"}


def test_a_sync_answer_without_a_token_is_an_error():
    matrix = Fake({})
    bot = ids_bot.Bot(matrix, ids_bot.State())
    try:
        bot._token({})
    except ids_bot.MatrixError as error:
        assert "next_batch" in str(error)
    else:
        raise AssertionError("a sync answer without next_batch was accepted")


def test_joins_every_public_room_of_its_server():
    matrix = Fake(
        {"joined_rooms": ["!joined:example"]},
        {"chunk": [{"room_id": "!public:example"}, {"room_id": "!joined:example"}, {"room_id": "!private:example"},
                   {"room_id": "!broken:example"}], "next_batch": "p2"},
        {"room_id": "!public:example"},
        ids_bot.MatrixError(403, "forbidden"),
        ids_bot.MatrixError(500, "busy"),
        {"chunk": [{"room_id": "!later:example"}]},
        {"room_id": "!later:example"},
    )
    bot = ids_bot.Bot(matrix, ids_bot.State())
    bot.user_id = USER
    bot.join_public_rooms()
    joins = [path for method, path, _, _ in matrix.calls if method == "POST"]
    assert joins == [
        "/_matrix/client/v3/join/%21public%3Aexample",
        "/_matrix/client/v3/join/%21private%3Aexample",
        "/_matrix/client/v3/join/%21broken%3Aexample",
        "/_matrix/client/v3/join/%21later%3Aexample",
    ]
    pages = [params for method, path, params, _ in matrix.calls if path == "/_matrix/client/v3/publicRooms"]
    assert [page.get("since") for page in pages] == [None, "p2"]


def test_keeps_the_sync_token_in_a_file(tmp_path):
    state = ids_bot.State(tmp_path / "nested" / "state.json")
    assert state.load() is None
    state.save("s1")
    assert state.load() == "s1"
    state.path.write_text("not json", encoding="utf-8")
    assert state.load() is None
    state.forget()
    assert not state.path.exists()


def test_reads_the_token_from_its_file(tmp_path):
    path = tmp_path / "token"
    path.write_text("secret\n", encoding="utf-8")
    assert ids_bot.read_token(path) == "secret"


def test_retries_transient_startup_errors_before_initial_sync(tmp_path, monkeypatch):
    sleeps = []
    monkeypatch.setattr(ids_bot.time, "sleep", sleeps.append)

    class StopLoop(Exception):
        pass

    matrix = Fake(
        ids_bot.MatrixError(None, "[Errno 111] Connection refused"),
        {"user_id": USER},
        {"joined_rooms": []},
        {"chunk": []},
        ids_bot.MatrixError(502, "bad gateway"),
        {"next_batch": "s1"},
        StopLoop(),
    )
    bot = ids_bot.Bot(matrix, ids_bot.State(tmp_path / "state.json"), fetch_card=fake_card)
    try:
        bot.run()
    except StopLoop:
        pass
    assert bot.user_id == USER
    assert sleeps == [1, 1]
    assert json.loads((tmp_path / "state.json").read_text(encoding="utf-8")) == {"since": "s1"}


def test_raises_auth_errors_on_startup():
    matrix = Fake(ids_bot.MatrixError(401, "unauthorized"))
    bot = ids_bot.Bot(matrix, ids_bot.State(), fetch_card=fake_card)
    try:
        bot.run()
    except ids_bot.MatrixError as error:
        assert error.status == 401
    else:
        raise AssertionError("auth error during startup should not be retried")


def test_fetch_card_requests_revalidation(monkeypatch):
    from io import BytesIO

    def fetch(request, *, timeout):
        assert request.get_header("Cache-control") == "no-cache"
        return BytesIO(SAMPLE_PNG)

    monkeypatch.setattr(ids_bot.urllib.request, "urlopen", fetch)
    assert ids_bot.fetch_card("⿰木木") == SAMPLE_PNG


def test_fetch_card_wraps_incomplete_read_as_card_error(monkeypatch):
    import http.client

    class BrokenResponse:
        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            return False

        def read(self, _limit):
            raise http.client.IncompleteRead(b"partial", 100)

    monkeypatch.setattr(ids_bot.urllib.request, "urlopen", lambda *_a, **_kw: BrokenResponse())
    try:
        ids_bot.fetch_card("⿰木木")
    except ids_bot.CardError:
        pass
    else:
        raise AssertionError("IncompleteRead should be wrapped as CardError")


def test_rechecks_the_workshop_before_reusing_a_card():
    old = make_png(8, 4, (0, 0, 0, 255))
    new = make_png(8, 4, (1, 2, 3, 255))
    images = iter([old, new, new])
    matrix = Fake("mxc://example/old", {}, "mxc://example/new", {}, {})
    bot = ids_bot.Bot(matrix, ids_bot.State(), fetch_card=lambda _: next(images))
    bot.user_id = USER
    for index in range(3):
        bot.answer(ROOM, message("⿱吅⿹⿷尤口口") | {"event_id": f"$event{index}"})
    assert [upload[0] for upload in matrix.uploads] == [old, new]
    assert [call[3]["url"] for call in matrix.calls] == [
        "mxc://example/old", "mxc://example/new", "mxc://example/new",
    ]


def test_reuses_a_combined_upload_until_one_image_changes():
    first = make_png(8, 4, (1, 2, 3, 255))
    second = make_png(8, 4, (4, 5, 6, 255))
    changed = make_png(8, 4, (7, 8, 9, 255))
    images = iter([first, second, first, second, first, changed])
    matrix = Fake("mxc://example/list", {}, {}, "mxc://example/revised", {})
    bot = ids_bot.Bot(matrix, ids_bot.State(), fetch_card=lambda _: next(images))
    bot.user_id = USER
    for index in range(3):
        bot.answer(ROOM, message("⿱吅⿹⿷尤口口 ⿱吅⿹⿷尢口口") | {"event_id": f"$list{index}"})
    assert [upload[0] for upload in matrix.uploads] == [
        ids_bot.stack_pngs([first, second]), ids_bot.stack_pngs([first, changed]),
    ]
    assert [call[3]["url"] for call in matrix.calls] == [
        "mxc://example/list", "mxc://example/list", "mxc://example/revised",
    ]


def test_failed_refresh_uses_a_link_and_retries_the_next_upload():
    old = make_png(8, 4, (1, 2, 3, 255))
    new = make_png(8, 4, (4, 5, 6, 255))
    images = iter([old, b"invalid", new, new])
    matrix = Fake("mxc://example/old", {}, {}, ids_bot.MatrixError(503, "busy"), {}, "mxc://example/new", {})
    bot = ids_bot.Bot(matrix, ids_bot.State(), fetch_card=lambda _: next(images))
    bot.user_id = USER
    for index in range(4):
        bot.answer(ROOM, message("⿰木木") | {"event_id": f"$event{index}"})
    assert [upload[0] for upload in matrix.uploads] == [old, new, new]
    assert [call[3]["msgtype"] for call in matrix.calls] == ["m.image", "m.text", "m.text", "m.image"]
    assert matrix.calls[-1][3]["url"] == "mxc://example/new"


def test_upload_cache_evicts_the_least_recently_used_image(monkeypatch):
    monkeypatch.setattr(ids_bot, "CARD_CACHE_SIZE", 2)
    a, b, c = [make_png(8, 4, (v, 0, 0, 255)) for v in range(3)]
    images = iter([a, b, a, c, a, b])
    matrix = Fake(
        "mxc://example/a", {}, "mxc://example/b", {}, {},
        "mxc://example/c", {}, {}, "mxc://example/b2", {},
    )
    bot = ids_bot.Bot(matrix, ids_bot.State(), fetch_card=lambda _: next(images))
    bot.user_id = USER
    for index in range(6):
        bot.answer(ROOM, message("⿰木木") | {"event_id": f"$event{index}"})
    assert [upload[0] for upload in matrix.uploads] == [a, b, c, b]


def test_suppresses_recent_bot_echo_in_same_room_but_renders_new_ids():
    matrix = Fake("mxc://example/card0", {"event_id": "$a1"}, {"event_id": "$a2"})
    bot = ids_bot.Bot(matrix, ids_bot.State(), fetch_card=lambda _s: SAMPLE_PNG, dedup_seconds=90.0)
    bot.user_id = USER

    bot.answer(ROOM, message("⿴🐟🐋"))
    echo = message("⿴🐟🐋 這回輪到小魚把本鯨圈進肚子裏了", sender="@bigfatfish:glyphatlas.org")
    echo["event_id"] = "$fish1"
    bot.answer(ROOM, echo)
    assert len(matrix.calls) == 1

    fresh = message("⿰木功", sender="@bigfatfish:glyphatlas.org")
    fresh["event_id"] = "$fish2"
    bot.answer(ROOM, fresh)
    assert len(matrix.calls) == 2
    assert len(matrix.uploads) == 1
    assert matrix.calls[1][3]["body"].startswith("⿰木功\n")


def test_reads_all_seventeen_zi_tools_abbreviations():
    cases = [
        ("LR木木", "⿰木木"),
        ("LL亻木木", "⿲亻木木"),
        ("UD艹木", "⿱艹木"),
        ("UU艹冖子", "⿳艹冖子"),
        ("RD广木", "⿸广木"),
        ("RU辶木", "⿺辶木"),
        ("LD勹米", "⿹勹米"),
        ("LU大⺀", "⿽大⺀"),
        ("OD冂木", "⿵冂木"),
        ("OR匚木", "⿷匚木"),
        ("OU凵木", "⿶凵木"),
        ("OL𠃌木", "⿼𠃌木"),
        ("OC囗玉", "⿴囗玉"),
        ("XX十口", "⿻十口"),
        ("MI木", "⿾木"),
        ("RO日", "⿿日"),
        ("SU木一", "㇯木一"),
    ]
    for raw, expected in cases:
        assert ids_bot.sequences(raw) == [expected], raw


def test_prefers_literal_ids_over_zi_tools_abbreviations_as_backup():
    assert ids_bot.sequences("⿱UD") == ["⿱UD"]
    assert ids_bot.sequences("（⿱UD）") == ["⿱UD"]
    assert ids_bot.sequences("⿰LR") == ["⿰LR"]
    assert ids_bot.sequences("⿲木UD") == ["⿲木UD"]
    assert ids_bot.sequences("⿱MI") == ["⿱MI"]
    assert ids_bot.sequences("⿱UD and LR木木") == ["⿱UD", "⿰木木"]
    # When literal parsing leaves un-delimited operands, abbreviations act as backup.
    assert ids_bot.sequences("⿱UD木木火") == ["⿱⿱木木火"]
    assert ids_bot.sequences("⿰木木⿱UD木木火") == ["⿰木木", "⿱⿱木木火"]
    assert ids_bot.sequences("⿱木LR木木") == ["⿱木⿰木木"]
    assert ids_bot.sequences("⿱MI木火") == ["⿱⿾木火"]
    assert ids_bot.sequences("UD艹LR木木") == ["⿱艹⿰木木"]
    assert ids_bot.sequences("UDXX韦丷吋") == ["⿱⿻韦丷吋"]
    assert ids_bot.sequences("LR木木 and ⿰木木") == ["⿰木木"]


def test_reads_zi_tools_abbreviations_with_modifiers_customs_emoji_and_marks():
    assert ids_bot.sequences("XX[1:]丨日") == ["⿻[1:]丨日"]
    assert ids_bot.sequences("LR木{53}") == ["⿰木{53}"]
    assert ids_bot.sequences("MI{1}") == ["⿾{1}"]
    assert ids_bot.sequences("LR木&CDP-8BD0;") == ["⿰木&CDP-8BD0;"]
    assert ids_bot.sequences("LR#(-𠃌㇉)木") == ["⿰#(-𠃌㇉)木"]
    assert ids_bot.sequences("OC🐟🐋") == ["⿴🐟🐋"]
    assert ids_bot.sequences("LR亻㇀") == ["⿰亻㇀"]
    assert ids_bot.sequences("LR木\ufe0f木") == ["⿰木\ufe0f木"]
    assert ids_bot.sequences("（LRㄅㄚˇ）") == ["⿰ㄅㄚˇ"]
    assert ids_bot.sequences("LR\u1100\u1161木") == ["⿰\u1100\u1161木"]
    assert ids_bot.sequences("how about LR木木?") == ["⿰木木"]
    assert ids_bot.sequences("LR木木、是林") == ["⿰木木"]


def test_avoids_false_positives_on_prose_acronyms_and_incomplete_abbr_runs():
    false_positives = (
        # Lowercase / mixed-case must not trigger
        "lr木木", "Ud日月", "or的字", "su一下", "mi了", "ro水",
        # Pure-ASCII English words, acronyms, and codes
        "MIT", "MIX", "MID", "ROC", "ROM", "ROD", "ROW",
        "SUDO", "OLED", "LDAP", "RDMA", "UDHR", "OCSP", "ODBC",
        "ORAL", "SURE", "RULE", "LUCK", "XXXX", "XXII", "LLAMA",
        "LD50", "MI9", "OR12",
        # Punctuation and math/arrow/currency symbols after abbreviations
        "MI?", "RO.", "OR...", "MI。", "RO？", "XX……", "MI→⿾", "RO→⿿", "MI￥", "MI+",
        "MI‼", "RO⁉", "MI↔", "MI©", "MI™",
        # URLs containing abbreviations
        "https://example.org/search?q=LR木木", "https://zh.wikipedia.org/wiki/OR邏輯",
        # Acronyms written against other script
        "OCR과", "OCR과 사전", "OCR字", "OCRで読む", "SUV車", "XXL號", "LRU快取", "ORM層", "UUID值",
        "OCR과 LLM은", "MI6的人", "⿱UD木木R火",
        # Embedded in prose or words
        "PRO木", "用LR木木", "LR木木是林", "aLR木木",
        # Incomplete operator runs (must not leak inner fragments)
        "LRUD排字", "⿰UD排字", "⿰MI木", "用⿰LR木木", "⿱LR木木", "XX[1:]LR木木", "⿻[1:]LR木木",
        # Malformed zi.tools entries / unsupported modifiers on non-modifiable operators
        "yi-bai/ids 裏面確實是好像有 ⿰氵.再(.);⿰氵.⿱[:-1]一.冉K(J),",
        "lv0 洅    ⿰氵.再(.);⿰氵.⿱[:-1]一.冉K(J))",
        "⿰[:-1]丿飞", "⿻于⿰[:-1]丿飞",
        # RP replacement is not supported by the Workshop card renderer
        "RP林木火", "RP[1]林木火",
    )
    for text in false_positives:
        assert ids_bot.sequences(text) == [], text


def test_skips_overly_long_abbreviated_description_whole():
    exact = "MI" * (ids_bot.LONGEST - 1) + "木"
    assert ids_bot.sequences(exact) == ["⿾" * (ids_bot.LONGEST - 1) + "木"]
    assert ids_bot.sequences("MI" * ids_bot.LONGEST + "木") == []
    assert ids_bot.sequences("LR" * 100 + "木" * 101) == []
    assert ids_bot.sequences("LR木木 " + "MI" * 250 + "木 UD日月") == ["⿰木木", "⿱日月"]




def _corpus(extra_rows=()):
    return {
        "format": "ids-input/ids-corpus",
        "sources": [
            {"id": "babelstone"},
            {"id": "ids-project"},
            {"id": "chise-IDS-UCS-Ext-J.txt"},
            {"id": "yibai-lv0"},
            {"id": "yibai-lv1"},
        ],
        "descriptions": {
            "columns": ["subject", "text", "resolved", "prov", "regions", "role", "status"],
            "rows": [
                ["ucs:4E00", "一", None, [0], "GHTJKPV", "source", "ready"],
                ["ucs:6797", "⿰木木", None, [0], "GHTJKPV", "source", "ready"],
                ["ucs:2D6DD", "⿰彳ヱ", None, [0], "J", "source", "ready"],
                ["ucs:2DA21", "⿰書史", None, [0], "G", "source", "ready"],
                ["ucs:4E0E", "⿹{22}一", None, [0], "GHTKV", "source", "ready"],
                ["ucs:4E0E", "⿻{22}一", None, [0], "J", "source", "ready"],
                ["ucs:32402", "⿱二.山", None, [3], "", "source", "ready"],
                ["ucs:32402", "⿱二山", None, [2, 4], "", "source", "ready"],
                *extra_rows,
            ],
        },
    }


IDS_CORPUS = _corpus()


def test_reads_ids_corpus_rows_including_ext_j():
    rows = list(ids_bot.ids_corpus_rows(IDS_CORPUS))
    assert ("⿰書史", "𭨡") in rows
    assert ("⿹{22}一", "与") in rows and ("⿻{22}一", "与") in rows
    assert ("⿱二山", "𲐂") in rows
    assert all("." not in seq for seq, _ in rows)
    assert all(char != "一" for _, char in rows)
    extra = _corpus([["ucs:2F000", "⿰書史", None, [2], "", "source", "ready"]])
    lookup = ids_bot.Lookup(fetch_corpus=lambda: extra)
    lookup.refresh()
    assert lookup.encoded("⿰書史") == ["𭨡", "𯀀"]
    assert lookup.encoded("⿱二山") == ["𲐂"]


def rare(answers):
    """A fake /api/match: `answers` maps `ids=…` or `code=…` to the record ids it names."""
    asked = []

    def fetch(params):
        asked.append(params)
        key = next(f"{k}={v}" for k, v in params.items())
        answer = answers.get(key, [])
        if isinstance(answer, Exception):
            raise answer
        return [{"id": record, "ids": None, "layout": None, "cover_key": None} for record in answer]

    fetch.asked = asked
    return fetch


def test_finds_the_encoded_character_and_the_records_a_description_names():
    fetch = rare({"code=U+2D6DD": [1], "ids=⿰彳ヱ": [1, 0x2A]})
    lookup = ids_bot.Lookup(fetch_corpus=lambda: IDS_CORPUS, fetch_rare=fetch)
    lookup.refresh()
    found = lookup.find("⿰彳ヱ")
    assert found == ids_bot.Found(["𭛝"], [(1, "𭛝"), (0x2A, "")])
    assert found.text() == (
        "→「𭛝」U+2D6DD / 「𭛝」R+0001 https://rare.glyphatlas.org/R+0001"
        " / R+002A https://rare.glyphatlas.org/R+002A"
    )
    assert ids_bot.Lookup(fetch_corpus=lambda: IDS_CORPUS, fetch_rare=rare({})).find("⿰木水") == ids_bot.Found()


def test_captions_an_encoded_description_with_its_character_and_code():
    lookup = ids_bot.Lookup(fetch_corpus=lambda: IDS_CORPUS, fetch_rare=rare({}))
    lookup.refresh()
    found = lookup.find("⿰書史")
    content = ids_bot.image_reply_content(
        "⿰書史", "mxc://example/card1", size=1, width=1, height=1, event_id="$event", found=found,
    )
    url = "https://ids.mkpo.li/%E2%BF%B0%E6%9B%B8%E5%8F%B2"
    assert content["body"] == f"⿰書史→「𭨡」U+2DA21\n{url}"
    assert content["formatted_body"] == f'⿰書史→「𭨡」U+2DA21<br /><a href="{url}">{url}</a>'


def test_links_each_record_in_the_html_caption():
    found = ids_bot.Found([], [(0x2A, "")])
    assert found.html() == (
        '→R+002A <a href="https://rare.glyphatlas.org/R+002A">https://rare.glyphatlas.org/R+002A</a>'
    )
    content = ids_bot.reply_content(["⿰木木", "⿱日曰"], "$event", {"⿰木木": ids_bot.Found(["林"])})
    assert content["body"].splitlines()[0] == "⿰木木→「林」U+6797 https://ids.mkpo.li/%E2%BF%B0%E6%9C%A8%E6%9C%A8"
    assert content["body"].splitlines()[1].startswith("⿱日曰 https://")


def test_skips_the_rcc_for_a_while_after_it_fails():
    fetch = rare({"code=U+2D6DD": OSError("down")})
    lookup = ids_bot.Lookup(fetch_corpus=lambda: IDS_CORPUS, fetch_rare=fetch)
    lookup.refresh()
    assert lookup.find("⿰彳ヱ") == ids_bot.Found(["𭛝"])
    assert lookup.find("⿰書史") == ids_bot.Found(["𭨡"])
    assert len(fetch.asked) == 1


def test_bot_captions_the_card_with_what_the_description_names():
    matrix = Fake("mxc://example/card1", {"event_id": "$answer"})
    lookup = ids_bot.Lookup(fetch_corpus=lambda: IDS_CORPUS, fetch_rare=rare({"ids=⿰書史": [3]}))
    lookup.refresh()
    bot = ids_bot.Bot(matrix, ids_bot.State(), fetch_card=fake_card, lookup=lookup)
    bot.user_id = USER
    bot.answer(ROOM, message("⿰書史"))
    content = matrix.calls[0][3]
    assert content["body"].startswith("⿰書史→「𭨡」U+2DA21 / R+0003 https://rare.glyphatlas.org/R+0003\n")


def offline():
    raise OSError("offline")


def test_keeps_the_downloaded_index_and_reads_it_back(tmp_path):
    path = tmp_path / "ids.sqlite3"
    ids_bot.Lookup(path, fetch_corpus=lambda: IDS_CORPUS).refresh()
    assert path.exists() and not path.with_suffix(".sqlite3.tmp").exists()
    lookup = ids_bot.Lookup(path, fetch_corpus=offline)
    lookup.refresh()
    assert lookup.encoded("⿰書史") == ["𭨡"]
    assert lookup.encoded("⿱二山") == ["𲐂"]


def test_rebuilds_legacy_babelstone_index_without_meta_version(tmp_path):
    import sqlite3

    path = tmp_path / "ids.sqlite3"
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE ids (sequence TEXT NOT NULL, char TEXT NOT NULL, UNIQUE (sequence, char))")
    db.execute("INSERT INTO ids VALUES ('⿰書史', '𭨡')")
    db.commit()
    db.close()

    lookup = ids_bot.Lookup(path, fetch_corpus=lambda: IDS_CORPUS)
    lookup.refresh()
    assert lookup.encoded("⿱二山") == ["𲐂"]


def test_a_stale_index_is_built_again_and_kept_when_that_fails(tmp_path):
    path = tmp_path / "ids.sqlite3"
    ids_bot.Lookup(path, fetch_corpus=lambda: IDS_CORPUS).refresh()
    for fetch in (offline, lambda: {"format": "invalid"}):
        lookup = ids_bot.Lookup(path, fetch_corpus=fetch, max_age=0)
        lookup.refresh()
        assert lookup.encoded("⿰書史") == ["𭨡"]
    updated = _corpus()
    updated["descriptions"]["rows"][3] = ["ucs:2DA21", "⿰书史", None, [0], "G", "source", "ready"]
    lookup = ids_bot.Lookup(path, fetch_corpus=lambda: updated, max_age=0)
    lookup.refresh()
    assert lookup.encoded("⿰書史") == [] and lookup.encoded("⿰书史") == ["𭨡"]


def test_finds_nothing_without_a_table():
    lookup = ids_bot.Lookup(fetch_corpus=offline, fetch_rare=rare({}))
    lookup.refresh()
    assert lookup.find("⿰書史") == ids_bot.Found()


def test_an_index_that_cannot_be_written_leaves_the_bot_running(tmp_path):
    blocked = tmp_path / "file"
    blocked.write_text("", encoding="utf-8")
    lookup = ids_bot.Lookup(blocked / "ids.sqlite3", fetch_corpus=lambda: IDS_CORPUS, fetch_rare=rare({}))
    lookup.refresh()
    assert lookup.find("⿰書史") == ids_bot.Found()


def test_opens_an_index_whose_path_needs_quoting(tmp_path):
    path = tmp_path / "a?b#c%d" / "ids.sqlite3"
    ids_bot.Lookup(path, fetch_corpus=lambda: IDS_CORPUS).refresh()
    lookup = ids_bot.Lookup(path, fetch_corpus=offline)
    lookup.refresh()
    assert lookup.encoded("⿰書史") == ["𭨡"]
