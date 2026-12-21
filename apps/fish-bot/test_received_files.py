import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fish_bot


class _FakeResponse:
    def __init__(self, payload: dict) -> None:
        self._data = json.dumps(payload).encode("utf-8")

    def read(self, limit: int = -1) -> bytes:
        return self._data if limit < 0 else self._data[:limit]

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def test_list_received_files_reference_id_and_ellipsis_prefix(tmp_path: Path, monkeypatch):
    calls: list[tuple[str, str]] = []

    def fake_urlopen(req, timeout=15.0):
        calls.append((req.full_url, req.get_header("Authorization")))
        return _FakeResponse({
            "files": [
                {
                    "key": "f8147423-4786-4551-ba4a-602685dcda59-Files/《字库·异体字表》01.png",
                    "size": 28966328,
                    "uploaded": "2026-12-21T12:40:00Z",
                },
                {
                    "key": "f8147423-4786-4551-ba4a-602685dcda59-Files/《字库·异体字表》02.png",
                    "size": 10902846,
                    "uploaded": "2026-12-21T12:40:05Z",
                },
                {
                    "key": "f8147423-4786-4551-ba4a-602685dcda59-Files/",
                    "size": 0,
                    "uploaded": "2026-12-21T12:39:59Z",
                },
            ],
            "prefixes": [],
            "truncated": False,
        })

    monkeypatch.setattr(fish_bot.urllib.request, "urlopen", fake_urlopen)
    lookup = fish_bot.Lookup(
        None,
        None,
        fish_bot.Store(tmp_path / "recv.sqlite3"),
        owner="mkpoli",
        file_receiver_url="https://file.mkpo.li",
        file_receiver_token="pull-secret",
    )
    assert any(spec["name"] == "list_received_files" for spec in lookup.specs())

    res = lookup.run("list_received_files", {"query": "Reference ID: f8147423…-Files", "limit": 10})
    assert res["mode"] == "reference"
    assert res["prefix"] == "f8147423"
    assert res["total_files"] == 2
    assert res["total_bytes"] == 28966328 + 10902846
    assert res["batches"] == ["f8147423-4786-4551-ba4a-602685dcda59-Files"]
    assert [f["name"] for f in res["files"]] == ["《字库·异体字表》01.png", "《字库·异体字表》02.png"]
    assert calls == [
        ("https://file.mkpo.li/api/files?prefix=f8147423&limit=1000", "Bearer pull-secret")
    ]


def test_list_received_files_top_level_and_keyword_filter(tmp_path: Path, monkeypatch):
    def fake_urlopen(req, timeout=15.0):
        assert "delimiter=%2F" in req.full_url
        return _FakeResponse({
            "files": [
                {
                    "key": "00fbea1d-a383-459d-b119-397bbb4072bc-大广益会玉篇.zip",
                    "size": 120207666,
                    "uploaded": "2026-12-20T01:00:00Z",
                },
                {
                    "key": "0bf0c8fd-ef6b-4a57-8fab-c89c3d8f3b79-钜宋广韵.zip",
                    "size": 149821412,
                    "uploaded": "2026-12-21T02:00:00Z",
                },
            ],
            "prefixes": [
                "f8147423-4786-4551-ba4a-602685dcda59-Files/",
            ],
            "truncated": False,
        })

    monkeypatch.setattr(fish_bot.urllib.request, "urlopen", fake_urlopen)
    lookup = fish_bot.Lookup(
        None,
        None,
        fish_bot.Store(tmp_path / "recv2.sqlite3"),
        owner="mkpoli",
        file_receiver_url="https://file.mkpo.li",
        file_receiver_token="pull-secret",
    )

    all_res = lookup.run("list_received_files", {})
    assert all_res["mode"] == "list"
    assert all_res["total_files"] == 2
    assert all_res["total_batches"] == 1
    # Sorted newest-first
    assert all_res["files"][0]["key"].endswith("钜宋广韵.zip")
    assert all_res["batches"] == ["f8147423-4786-4551-ba4a-602685dcda59-Files/"]

    filtered = lookup.run("list_received_files", {"query": "玉篇"})
    assert filtered["total_files"] == 1
    assert filtered["files"][0]["key"].endswith("大广益会玉篇.zip")
    assert filtered["total_batches"] == 0


def test_list_received_files_hidden_when_unconfigured_and_token_file_parsing(tmp_path: Path):
    lookup = fish_bot.Lookup(
        None,
        None,
        fish_bot.Store(tmp_path / "recv3.sqlite3"),
        owner="mkpoli",
    )
    assert all(spec["name"] != "list_received_files" for spec in lookup.specs())

    raw_tok = tmp_path / "tok1"
    raw_tok.write_text("  my-secret-token  \n", encoding="utf-8")
    assert fish_bot._read_token_file(raw_tok) == "my-secret-token"

    env_tok = tmp_path / "pull.env"
    env_tok.write_text("# comment\nPULL_TOKEN=env-secret-123==\n", encoding="utf-8")
    assert fish_bot._read_token_file(env_tok) == "env-secret-123=="

    # Base64-padded raw token must not be split on '='.
    b64_tok = tmp_path / "b64"
    b64_tok.write_text("YWJjZA==\n", encoding="utf-8")
    assert fish_bot._read_token_file(b64_tok) == "YWJjZA=="


def test_list_received_files_preserves_batch_suffix_case_and_exposes_next_cursor(tmp_path: Path, monkeypatch):
    seen_urls: list[str] = []

    def fake_urlopen(req, timeout=15.0):
        seen_urls.append(req.full_url)
        return _FakeResponse({
            "files": [{"key": "f8147423-4786-4551-ba4a-602685dcda59-Files/01.png", "size": 100}],
            "prefixes": [],
            "truncated": True,
            "cursor": f"c{len(seen_urls)}",
        })

    monkeypatch.setattr(fish_bot.urllib.request, "urlopen", fake_urlopen)
    lookup = fish_bot.Lookup(
        None,
        None,
        fish_bot.Store(tmp_path / "recv4.sqlite3"),
        owner="mkpoli",
        file_receiver_url="https://file.mkpo.li",
        file_receiver_token="tok",
    )
    res = lookup.run("list_received_files", {"query": "F8147423-4786-4551-BA4A-602685DCDA59-Files/"})
    assert res["prefix"] == "f8147423-4786-4551-ba4a-602685dcda59-Files/"
    assert res["truncated"] is True
    assert res["next_cursor"] == "c5"
    assert len(seen_urls) == 5
