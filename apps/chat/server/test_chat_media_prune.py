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
    monkeypatch.setattr(prune, "state_media", lambda token: {"a", "b", "c"})
    monkeypatch.setattr(prune, "read_media", lambda ids, token: 2)
    assert run(prune, monkeypatch) == 1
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
