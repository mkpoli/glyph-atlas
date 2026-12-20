from __future__ import annotations

import importlib.machinery
import importlib.util
import os
import sys
import time
from pathlib import Path

import pytest

DAY = 86400


@pytest.fixture
def prune(tmp_path, monkeypatch):
    loader = importlib.machinery.SourceFileLoader("chat_media_prune", str(Path(__file__).with_name("chat-media-prune")))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    media = tmp_path / "media"
    media.mkdir()
    token = tmp_path / "token"
    token.write_text("secret\n")
    monkeypatch.setattr(module, "MEDIA", media)
    monkeypatch.setattr(module, "ARCHIVED_UNTIL", tmp_path / "archived-until")
    monkeypatch.setattr(module, "TOKEN", token)
    monkeypatch.setattr(module, "state_media", lambda token: {"avatar"})
    monkeypatch.setattr(module, "read_media", lambda ids, token: 0)
    return module


def put(module, name: str, *, age_days: float, read_days: float) -> Path:
    path = module.MEDIA / name
    path.write_bytes(b"x" * 10)
    now = time.time()
    os.utime(path, (now - read_days * DAY, now - age_days * DAY))
    return path


def run(module, monkeypatch, *args: str) -> int:
    monkeypatch.setattr(sys, "argv", ["chat-media-prune", *args])
    return module.main()


def test_removes_only_archived_old_unread_uploads(prune, monkeypatch, capsys):
    now = time.time()
    prune.ARCHIVED_UNTIL.write_text(str(int(now - 2 * DAY)))
    old = put(prune, "old", age_days=40, read_days=35)
    read_lately = put(prune, "read-lately", age_days=40, read_days=3)
    recent = put(prune, "recent", age_days=10, read_days=10)
    assert run(prune, monkeypatch) == 0
    assert not old.exists()
    assert read_lately.exists() and recent.exists()
    assert "removed 1 upload(s)" in capsys.readouterr().out


def test_keeps_an_old_upload_that_no_archive_holds(prune, monkeypatch):
    prune.ARCHIVED_UNTIL.write_text(str(int(time.time() - 60 * DAY)))
    unarchived = put(prune, "unarchived", age_days=40, read_days=35)
    assert run(prune, monkeypatch) == 0
    assert unarchived.exists()


def test_removes_nothing_without_an_archive_record_or_on_a_dry_run(prune, monkeypatch, capsys):
    old = put(prune, "old", age_days=40, read_days=35)
    assert run(prune, monkeypatch) == 0
    assert old.exists()
    prune.ARCHIVED_UNTIL.write_text(str(int(time.time())))
    assert run(prune, monkeypatch, "--dry-run") == 0
    assert old.exists()
    assert "would remove 1 upload(s)" in capsys.readouterr().out


def test_removes_nothing_when_uploads_in_use_cannot_be_read(prune, monkeypatch):
    prune.ARCHIVED_UNTIL.write_text(str(int(time.time())))
    old = put(prune, "old", age_days=40, read_days=35)
    def unread(ids, token):
        raise OSError("timed out")

    monkeypatch.setattr(prune, "read_media", unread)
    with pytest.raises(OSError):
        run(prune, monkeypatch)
    assert old.exists()

    def unreachable(token):
        raise OSError("homeserver down")

    monkeypatch.setattr(prune, "state_media", unreachable)
    with pytest.raises(OSError):
        run(prune, monkeypatch)
    assert old.exists()


def test_seeding_gives_old_uploads_a_grace_period_and_keeps_their_age(prune, monkeypatch):
    now = time.time()
    old = put(prune, "old", age_days=60, read_days=0)
    young = put(prune, "young", age_days=5, read_days=0)
    assert run(prune, monkeypatch, "--seed-last-read", "7") == 0
    assert abs(old.stat().st_mtime - (now - 60 * DAY)) < 5
    assert abs(old.stat().st_atime - (now - 23 * DAY)) < 5
    assert abs(young.stat().st_atime - (now - 5 * DAY)) < 5
    prune.ARCHIVED_UNTIL.write_text(str(int(now)))
    assert run(prune, monkeypatch) == 0
    assert old.exists() and young.exists()


def test_reading_in_use_uploads_tolerates_only_a_gone_upload_and_a_refused_thumbnail(prune, monkeypatch):
    import io
    import urllib.error

    monkeypatch.undo()
    asked: list[str] = []

    def answer(status_by_fragment):
        def request(path, token, **kwargs):
            asked.append(path)
            for fragment, status in status_by_fragment.items():
                if fragment in path:
                    raise urllib.error.HTTPError(path, status, "refused", {}, io.BytesIO())
            return io.BytesIO(b"bytes")
        return request

    monkeypatch.setattr(prune, "request", answer({}))
    assert prune.read_media({"pic"}, "t") == 0
    assert len(asked) == 1 + len(prune.THUMBNAILS)

    monkeypatch.setattr(prune, "request", answer({"/download/": 404}))
    assert prune.read_media({"gone"}, "t") == 1

    monkeypatch.setattr(prune, "request", answer({"/thumbnail/": 400}))
    assert prune.read_media({"pdf"}, "t") == 0

    for fragment, status in (("/download/", 500), ("/thumbnail/", 502), ("/download/", 403)):
        monkeypatch.setattr(prune, "request", answer({fragment: status}))
        with pytest.raises(urllib.error.HTTPError):
            prune.read_media({"x"}, "t")
