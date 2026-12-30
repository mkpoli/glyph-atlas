import gzip
import sqlite3
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import publish_collection_status as module

SCHEMA = Path(__file__).resolve().parents[1] / "apps/cloudflare/migrations-atlas"


def test_push_writes_the_status_to_the_new_site_table(monkeypatch):
    calls = []
    monkeypatch.setattr(module, "status", lambda: {"crops": 3, "note": "it's"})
    monkeypatch.setattr(module.subprocess, "run", lambda cmd, **kw: calls.append(cmd) or subprocess.CompletedProcess(cmd, 0, "", ""))
    assert module.push()
    assert calls[0][4] == "glyph-atlas-v3"
    db = sqlite3.connect(":memory:")
    for path in sorted(SCHEMA.glob("*.sql")):
        db.executescript(path.read_text())
    for _ in range(2):  # a second push replaces the row
        db.execute(calls[0][-1])
    assert db.execute("SELECT key, value FROM site").fetchall() == [("collection", '{"crops":3,"note":"it\'s"}')]


def test_push_failure_is_logged_not_raised(monkeypatch, capsys):
    monkeypatch.setattr(module, "status", dict)
    monkeypatch.setattr(module.subprocess, "run", lambda cmd, **kw: subprocess.CompletedProcess(cmd, 1, "", "secret"))
    assert not module.push()
    err = capsys.readouterr().err
    assert "not written" in err and "secret" not in err


def test_push_survives_a_missing_wrangler(monkeypatch):
    def boom(cmd, **kw):
        raise FileNotFoundError(cmd[0])
    monkeypatch.setattr(module, "status", dict)
    monkeypatch.setattr(module.subprocess, "run", boom)
    assert not module.push()


def test_a_broken_download_leaves_the_corpus_page_index(monkeypatch, tmp_path, capsys):
    index = tmp_path / "corpus-pages" / "live-index.json.gz"
    sent = []

    def rclone(cmd, **kw):
        Path(cmd[-1]).write_bytes(sent[-1])
        return subprocess.CompletedProcess(cmd, 0, "", "")
    monkeypatch.setattr(module.subprocess, "run", rclone)
    good = gzip.compress(b'{"jiyun-song:1": 41}')
    bad_cases = (b"", good[:15] + b"xx", b"[1]", b"{}", b'{"jiyun-song:1": true}', b'{"jiyun-song:1": 0}', b'{"jiyun-song:1": -5}')
    for body, kept in ((good, good), *((b, good) for b in bad_cases), (b'{"jiyun-song:1": 42}', b'{"jiyun-song:1": 42}')):
        sent.append(body)
        pages, refreshed = module.refresh_corpus_pages(index)
        assert index.read_bytes() == kept
        assert refreshed == (body == kept)
        assert bool(pages)
        assert ("not an index" in capsys.readouterr().err) == (body != kept)
    assert [path.name for path in index.parent.iterdir()] == ["live-index.json.gz"]


def test_without_any_corpus_page_index_the_live_row_stays(monkeypatch, tmp_path, capsys):
    calls = []
    monkeypatch.setattr(module, "ROOT", tmp_path)
    monkeypatch.setattr(module.subprocess, "run", lambda cmd, **kw: calls.append(cmd[0]) or subprocess.CompletedProcess(cmd, 1, "", ""))
    assert not module.push()
    assert calls == ["rclone"]
    assert "left as published" in capsys.readouterr().err


def test_stale_incomplete_fallback_leaves_the_live_row_and_keeps_builder_index(monkeypatch, tmp_path, capsys):
    out = tmp_path / "work" / "atlas-v3" / "out"
    (out / "corpus-pages").mkdir(parents=True)
    builder = out / "corpus-pages" / "index.json.gz"
    builder.write_bytes(gzip.compress(b'{"jiyun-song:1": 41}'))
    with sqlite3.connect(out / "atlas.sqlite") as db:
        db.executescript("""
            CREATE TABLE books(id INTEGER PRIMARY KEY, key TEXT, title TEXT);
            CREATE TABLE pages(id INTEGER PRIMARY KEY, key TEXT, book INTEGER);
            INSERT INTO books VALUES (1, 'jiyun-song:1', 'Jiyun 1'), (2, 'yupian-songben:1', 'Yupian 1');
            INSERT INTO pages VALUES (1, 'corpus:jiyun-song:1:0', 1), (2, 'corpus:yupian-songben:1:0', 2);
        """)
    monkeypatch.setattr(module, "ROOT", tmp_path)
    monkeypatch.setattr(module.subprocess, "run", lambda cmd, **kw: subprocess.CompletedProcess(cmd, 1, "", ""))
    assert module.status() is None
    assert "misses 1 books" in capsys.readouterr().err
    assert builder.read_bytes() == gzip.compress(b'{"jiyun-song:1": 41}')


def test_a_folder_that_cannot_be_written_is_no_error(monkeypatch, tmp_path, capsys):
    (tmp_path / "file").write_text("")
    pages, refreshed = module.refresh_corpus_pages(tmp_path / "file" / "live-index.json.gz")
    assert not pages and not refreshed
    assert "not refreshed" in capsys.readouterr().err
