"""A publication stores image OCR for every crop it ships."""
import importlib
import json
import sqlite3
from pathlib import Path

import pytest
from PIL import Image

from glyph_atlas.review import suggestions

SCHEMA = "\n".join(p.read_text() for p in sorted(Path("apps/cloudflare/migrations").glob("*.sql")))
ENGINES = [{"name": "NDLkotenOCR", "sha256": "x", "provider": "CUDAExecutionProvider"}]
READY = {"status": "ready", "candidates": [{"text": "天"}], "engines": ENGINES}


class Media:
    def __init__(self, directory):
        self.directory = directory

    def materialize(self, key):
        path = self.directory / (key + ".webp")
        Image.new("RGB", (8, 8), "white").save(path)
        return path


class Model:
    reads = 0

    def __init__(self, provider="CUDAExecutionProvider"):
        self.engines = [{**ENGINES[0], "provider": provider}]

    def read(self, image):
        Model.reads += 1
        return {"status": "ready", "candidates": [{"text": "大"}], "engines": self.engines}


@pytest.fixture
def export(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path("scripts").resolve()))
    module = importlib.import_module("export_cloudflare")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GLYPH_ATLAS_CACHE", str(tmp_path / "cache"))
    db = sqlite3.connect(":memory:")
    db.executescript(SCHEMA)
    older = {**READY, "engines": [{**ENGINES[0], "sha256": "old"}]}
    for identity, visual in (("unread", {"status": "unavailable", "candidates": []}), ("read", READY),
                             ("older", older)):
        data = json.dumps({"image": f"/atlas/media/{identity[0] * 64}.webp"})
        db.execute("INSERT INTO units(id,origin,character,family,visual_group,production,category,state,revision,quiz,priority,shuffle,data,snapshot,context,visual,document) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (
            identity, "local", "天", None, None, "print", "han", "pending", 0, 1, 1, 0,
            data, "{}", "{}", json.dumps(visual), None))
    Model.reads = 0
    return module, db, Media(tmp_path)


def visual(db, identity):
    return json.loads(db.execute("SELECT visual FROM units WHERE id=?", (identity,)).fetchone()[0])


def test_unread_crops_are_read_once_and_cached(export, monkeypatch):
    module, db, media = export
    monkeypatch.setattr(suggestions, "Recognizer", Model)
    module.read_crops(db, media)
    assert visual(db, "unread")["candidates"] == [{"text": "大"}]
    assert visual(db, "read") == READY
    assert visual(db, "older")["candidates"] == [{"text": "大"}]
    store, = Path("cache/cloudflare-suggestions").glob("*.sqlite")
    with sqlite3.connect(store) as readings:
        assert readings.execute("SELECT count(*) FROM readings").fetchone() == (2,)
    db.execute("UPDATE units SET visual='{\"status\":\"unavailable\",\"candidates\":[]}' WHERE id='unread'")
    module.read_crops(db, media)
    assert Model.reads == 2 and visual(db, "unread")["status"] == "ready"


def test_publication_refuses_without_cuda(export, monkeypatch):
    module, db, media = export
    monkeypatch.setattr(suggestions, "Recognizer", lambda: Model("CPUExecutionProvider"))
    with pytest.raises(RuntimeError):
        module.read_crops(db, media)


def test_stored_results_take_the_current_order(export, monkeypatch):
    module, db, media = export
    monkeypatch.setattr(suggestions, "Recognizer", Model)
    old = [{"text": "大", "engine": "NDLkotenOCR"}, {"text": "天", "engine": "Atlas classifier"}]
    db.execute("UPDATE units SET visual=? WHERE id='read'", (json.dumps({**READY, "candidates": old}),))
    module.read_crops(db, media)
    assert [c["text"] for c in visual(db, "read")["candidates"]] == ["天", "大"]


def test_non_cjk_scripts_skip_visual_ocr_and_clear_stale_votes(export, monkeypatch):
    module, db, media = export
    monkeypatch.setattr(suggestions, "Recognizer", Model)
    for identity, script, category, prev in (
        ("tangut-unread", "tangut", "tangut", {"status": "unavailable", "candidates": []}),
        ("tangut-stale", "tangut", "tangut", READY),
        ("tangut-unknown-script", "unknown", "tangut", READY),
        ("hangul-unread", "hangul", "hangul", {"status": "unavailable", "candidates": []}),
    ):
        data = json.dumps({"image": f"/atlas/media/{identity[0] * 64}.webp", "script": script})
        db.execute("INSERT INTO units(id,origin,character,family,visual_group,production,category,state,revision,quiz,priority,shuffle,data,snapshot,context,visual,document) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (
            identity, "local", "𘂆", None, None, "print", category, "pending", 0, 1, 1, 0,
            data, "{}", "{}", json.dumps(prev), None))
    module.read_crops(db, media)
    assert Model.reads == 2  # only the two unread/older Han crops
    for identity in ("tangut-unread", "tangut-stale", "tangut-unknown-script", "hangul-unread"):
        assert visual(db, identity) == {"status": "unavailable", "candidates": []}


def test_a_missing_store_stops_the_export_before_it_reads_many_crops(export, monkeypatch, tmp_path):
    module, db, media = export
    monkeypatch.setattr(suggestions, "Recognizer", Model)
    monkeypatch.setattr(module, "UNSTORED_READS", 1)
    with pytest.raises(SystemExit, match="--new-store"):
        module.read_crops(db, media)
    assert Model.reads == 0 and not (tmp_path / "cache").exists()
    module.read_crops(db, media, new_store=True)
    assert Model.reads == 2


def test_a_worktree_shares_the_cache_and_models_of_the_main_checkout(export, monkeypatch, tmp_path):
    module, _, _ = export
    names = ("GLYPH_ATLAS_CACHE", "ATLAS_OCR_MODEL_DIR", "ATLAS_CLASSIFIER_MODEL")
    main, tree = tmp_path / "main", tmp_path / "worktrees" / "topic"
    (main / ".git" / "worktrees" / "topic").mkdir(parents=True)
    tree.mkdir(parents=True)
    (tree / ".git").write_text(f"gitdir: {main}/.git/worktrees/topic\n")
    monkeypatch.setattr(module.os, "environ", {"GLYPH_ATLAS_CACHE": ""})
    module.share_main_checkout(main)
    assert module.os.environ == {"GLYPH_ATLAS_CACHE": ""}, "the main checkout has its own"
    module.share_main_checkout(tree)
    assert [module.os.environ[name] for name in names] == [
        str(main / "cache"), str(main / "cache/models/ndlkotenocr-lite"),
        str(main / "models/classifier/artifacts/classifier.onnx")]
    own = tree / "models/classifier/artifacts/classifier.onnx"
    own.parent.mkdir(parents=True)
    own.write_bytes(b"")
    monkeypatch.setattr(module.os, "environ", {"GLYPH_ATLAS_CACHE": "elsewhere"})
    module.share_main_checkout(tree)
    assert module.os.environ["GLYPH_ATLAS_CACHE"] == "elsewhere"
    assert "ATLAS_CLASSIFIER_MODEL" not in module.os.environ, "a worktree's own model is kept"
