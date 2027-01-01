import gzip
import json
import sqlite3

from glyph_atlas.review.collection import status, worker_active


def test_progress_distinguishes_import_from_extraction(tmp_path, monkeypatch):
    from types import SimpleNamespace
    monkeypatch.setattr("glyph_atlas.review.collection.shutil.disk_usage", lambda path: SimpleNamespace(free=10*1024**3))
    directory = tmp_path / "honkoku-collection"
    directory.mkdir()
    with sqlite3.connect(directory / "queue.sqlite") as db:
        db.executescript("CREATE TABLE books(entry_id,label,state,finished_at,pages,transcriptions);"
                         "CREATE TABLE projects(state); CREATE TABLE collections(state);")
        db.execute("INSERT INTO books VALUES('one','One','done','2026-01-01T00:00:00Z',10,8)")
        db.execute("INSERT INTO books VALUES('two','Two','pending',NULL,NULL,NULL)")
    result = status(tmp_path)
    assert result["total"] == 2
    assert result["completed"] == 1
    assert result["pending"] == 1
    assert result["pages"] == 10
    assert result["text_pages"] == 8
    assert result["status"] == "idle"
    assert result["current"] is None
    assert not worker_active(directory / "worker.lock")
    assert [source["id"] for source in result["sources"]] == ["honkoku", "wikisource"]
    assert result["sources"][0]["discovery_complete"] is True
    assert result["sources"][1]["discovery_complete"] is False


def test_progress_without_queue_keeps_registered_heike(tmp_path):
    book = tmp_path / "heike"
    book.mkdir()
    (book / "MANIFEST.json").write_text(json.dumps({"collection": {"title":"Heike", "volumes":12,"pages":576}}))
    result = status(tmp_path)
    assert result["total"] == 0
    assert result["additions"][0]["pages"] == 576


def test_wikisource_discovery_and_archive_counts_are_separate(tmp_path, monkeypatch):
    from types import SimpleNamespace
    monkeypatch.setattr("glyph_atlas.review.collection.shutil.disk_usage", lambda path: SimpleNamespace(free=10*1024**3))
    collection = tmp_path / "wikisource-collection"
    collection.mkdir()
    (collection / "status.json").write_text(json.dumps({"works": {"pending": 8, "done": 2},
        "page_states": {"pending": 50, "done": 10}, "pages": 10, "text_pages": 9,
        "discovery_complete": False}))
    (collection / "published.json").write_text(json.dumps({"published": 1}))
    index = tmp_path / "corpus-index"
    index.mkdir()
    (index / "archive.json").write_text(json.dumps({"character_crops": 100, "works_with_crops": 3,
        "text_works": 12, "sources": {"honkoku-lines": {"character_crops": 40}}}))
    result = status(tmp_path)
    ws = result["sources"][1]
    assert ws["total"] == 10 and ws["completed"] == 2 and ws["published_books"] == 1
    assert ws["discovered_pages"] == 60 and ws["text_pages"] == 9
    assert ws["character_crops"] == 0 and ws["phase"] == "discovering"
    assert result["archive"]["character_crops"] == 100


def test_disk_floor_checks_external_collection_storage(tmp_path, monkeypatch):
    from types import SimpleNamespace
    collection = tmp_path / "wikisource-collection"
    collection.mkdir()
    def storage(path):
        return SimpleNamespace(free=100*1024**3 if path == collection else 1)
    monkeypatch.setattr("glyph_atlas.review.collection.shutil.disk_usage", storage)
    assert status(tmp_path)["sources"][1]["status"] == "idle"


def test_published_atlas_updates_totals_and_dictionaries(tmp_path, monkeypatch):
    from types import SimpleNamespace
    monkeypatch.setattr("glyph_atlas.review.collection.shutil.disk_usage", lambda path: SimpleNamespace(free=10*1024**3))
    out = tmp_path / "atlas-v3" / "out"
    out.mkdir(parents=True)
    with sqlite3.connect(out / "atlas.sqlite") as db:
        db.executescript("""
            CREATE TABLE books(id INTEGER PRIMARY KEY, key TEXT, title TEXT);
            CREATE TABLE pages(id INTEGER PRIMARY KEY, key TEXT, book INTEGER);
            CREATE TABLE crops(id INTEGER PRIMARY KEY, book INTEGER, char INTEGER);
            CREATE TABLE graphemes(id INTEGER PRIMARY KEY);
            CREATE TABLE agreed(id INTEGER PRIMARY KEY);
            INSERT INTO books VALUES (1, 'hl:1', 'Honkoku Book'),
                                     (2, 'ws:1', 'Wikisource Book'),
                                     (3, 'jiyun-song:1', 'Jiyun Vol 1'),
                                     (4, 'ecang-heishuicheng:inv-207', 'Yintong A'),
                                     (5, 'ecang-heishuicheng:inv-208', 'Yintong B'),
                                     (6, 'ancientdoc-chuci:chuci-jizhu', '楚辭集註');
            INSERT INTO pages VALUES (1, 'hl:1:0', 1), (2, 'ws:1:0', 2), (3, 'corpus:jiyun-song:1:0', 3),
                                     (6, 'corpus:jiyun-song:1:1', 3),
                                     (4, 'ecang-heishuicheng:inv-207:0', 4), (5, 'ecang-heishuicheng:inv-208:0', 5),
                                     (7, 'ancientdoc-chuci:chuci-jizhu:0', 6);
            INSERT INTO crops VALUES (1, 1, 1), (2, 1, 2), (3, 2, 1), (4, 3, 1), (5, 4, 2), (6, 5, 3), (7, 6, 1);
            INSERT INTO graphemes VALUES (1), (2), (3);
            INSERT INTO agreed VALUES (1), (2);
        """)
    index = out / "corpus-pages" / "index.json.gz"
    index.parent.mkdir()
    index.write_bytes(gzip.compress(json.dumps({"jiyun-song:1": 41, "hl:1": 9}).encode()))
    # Manifest without title should be skipped in additions.
    untitled = tmp_path / "ecang"
    untitled.mkdir()
    (untitled / "MANIFEST.json").write_text(json.dumps({"collection": {"source": "ecang-heishuicheng", "pages": 54}}))

    result = status(tmp_path)
    pub = result["published"]
    assert pub["books"] == 6 and pub["pages"] == 46 and pub["crops"] == 7
    assert pub["graphemes"] == 3 and pub["agreed"] == 2
    assert pub["dictionaries"] == {"editions": 3, "books": 3, "pages": 43, "crops": 3}
    assert pub["by_prefix"]["jiyun-song"] == {"books": 1, "pages": 41, "crops": 1}
    assert pub["by_book"]["ecang-heishuicheng:inv-207"] == {"books": 1, "pages": 1, "crops": 1}
    assert pub["by_book"]["ancientdoc-chuci:chuci-jizhu"] == {"books": 1, "pages": 1, "crops": 1}
    assert result["sources"][0]["character_crops"] == 2
    assert result["sources"][1]["character_crops"] == 1
    assert result["archive"]["character_crops"] == 7
    assert result["additions"] == []
