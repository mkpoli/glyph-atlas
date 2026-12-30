"""Read-only progress for the background book collector."""
from __future__ import annotations

import fcntl
import gzip
import json
import shutil
import sqlite3
import zlib
from datetime import UTC, datetime, timedelta
from pathlib import Path

from fastapi import APIRouter


def _json(path: Path) -> dict:
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return {}


def worker_active(path: Path) -> bool:
    try:
        with path.open("r") as handle:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return True
            fcntl.flock(handle, fcntl.LOCK_UN)
    except FileNotFoundError:
        pass
    return False


def _honkoku_status(root: Path) -> dict:
    collection = root / "honkoku-collection"
    saved = _json(collection / "status.json")
    active = worker_active(collection / "worker.lock")
    free = shutil.disk_usage(collection if collection.exists() else root).free
    result = {"status": "idle", "phase": "collecting", "total": 0, "completed": 0,
              "pending": 0, "failed": 0, "current": None, "last_completed": None,
              "next_at": None, "pause_seconds": saved.get("book_pause", 60),
              "pages": 0, "text_pages": 0, "disk_free_bytes": free,
              "pause_reason": None, "updated_at": saved.get("updated_at"), "additions": [],
              "id": "honkoku", "name": "Honkoku", "discovery_complete": False,
              "character_crops": 0, "published_books": 0}
    for path in root.glob("*/MANIFEST.json"):
        summary = _json(path).get("collection")
        if isinstance(summary, dict) and summary.get("title"):
            result["additions"].append(summary)
    db = collection / "queue.sqlite"
    if not db.exists():
        return result
    connection = sqlite3.connect(db.as_uri() + "?mode=ro", uri=True, timeout=2)
    connection.row_factory = sqlite3.Row
    try:
        counts = dict(connection.execute("SELECT state, count(*) FROM books GROUP BY state"))
        total = sum(counts.values())
        result.update(total=total, completed=counts.get("done", 0),
                      pending=counts.get("pending", 0) + counts.get("in_progress", 0),
                      failed=sum(counts.get(s, 0) for s in ("failed", "missing", "skipped")))
        current = connection.execute("SELECT entry_id AS id, label AS title FROM books WHERE state='in_progress' LIMIT 1").fetchone()
        last = connection.execute("SELECT entry_id AS id, label AS title, finished_at FROM books WHERE state='done' ORDER BY finished_at DESC LIMIT 1").fetchone()
        pages = connection.execute("SELECT coalesce(sum(pages),0), coalesce(sum(transcriptions),0) FROM books WHERE state='done'").fetchone()
        result.update(current=dict(current) if current else None, last_completed=dict(last) if last else None,
                      pages=pages[0], text_pages=pages[1])
        discovery = connection.execute("SELECT count(*) FROM projects WHERE state IN ('pending','failed')").fetchone()[0]
        discovery += connection.execute("SELECT count(*) FROM collections WHERE state IN ('pending','failed')").fetchone()[0]
        result["phase"] = "discovering" if discovery else "collecting" if result["pending"] else "complete"
        result["discovery_complete"] = not discovery
        result["status"] = "running" if active and (current or discovery) else "waiting" if active else "idle"
        if last and last["finished_at"]:
            when = datetime.fromisoformat(last["finished_at"]) + timedelta(seconds=result["pause_seconds"])
            if active and when > datetime.now(UTC):
                result["next_at"] = when.isoformat()
                if not discovery:
                    result["status"] = "waiting"
        if free < saved.get("min_free_bytes", 5 * 1024**3):
            result.update(status="paused", pause_reason="Less than 5 GiB free on disk")
    finally:
        connection.close()
    result["published_books"] = _json(collection / "published.json").get("published", 0)
    return result


def _wikisource_status(root: Path) -> dict:
    collection = root / "wikisource-collection"
    saved = _json(collection / "status.json")
    active = worker_active(collection / "worker.lock")
    works = saved.get("works", {})
    pages = saved.get("page_states", {})
    complete = bool(saved.get("discovery_complete"))
    pending = works.get("pending", 0) + works.get("in_progress", 0)
    free = shutil.disk_usage(collection if collection.exists() else root).free
    result = {"id": "wikisource", "name": "Japanese Wikisource", "total": sum(works.values()),
              "completed": works.get("done", 0), "pending": pending, "failed": works.get("failed", 0),
              "current": saved.get("current"), "pages": saved.get("pages", 0),
              "text_pages": saved.get("text_pages", 0), "discovered_pages": sum(pages.values()),
              "completed_pages": pages.get("done", 0), "discovery_complete": complete,
              "published_books": _json(collection / "published.json").get("published", 0),
              "character_crops": 0, "disk_free_bytes": free, "pause_seconds": saved.get("book_pause", 60),
              "pause_reason": None, "next_at": None, "updated_at": saved.get("updated_at"),
              "phase": "discovering" if not complete else "collecting" if pending else "complete",
              "status": "running" if active and (not complete or saved.get("current")) else "waiting" if active else "idle"}
    if free < saved.get("min_free_bytes", 5 * 1024**3):
        result.update(status="paused", pause_reason="Less than 5 GiB free on collection storage")
    return result


DICTIONARY_PREFIXES = (
    "hdic-", "ecang-heishuicheng", "longkan-", "yupian-",
    "leipian-", "guangyun-", "jiyun-", "wuyin-jiyun-", "yunhui-",
)


def _is_dictionary_prefix(prefix: str) -> bool:
    return any(prefix == item or prefix.startswith(item) for item in DICTIONARY_PREFIXES)


def read_corpus_pages(index: Path) -> dict[str, int]:
    """Scanned pages of each corpus book, from the index the page lists are published with; empty when it cannot be read.
    The store sends the file compressed or, honouring its encoding, as plain JSON."""
    try:
        raw = index.read_bytes()
        found = json.loads(gzip.decompress(raw) if raw[:2] == b"\x1f\x8b" else raw)
    except (OSError, EOFError, ValueError, zlib.error):
        return {}
    if not isinstance(found, dict) or not found:
        return {}
    if not all(isinstance(k, str) and type(n) is int and n > 0 for k, n in found.items()):
        return {}
    return found


def corpus_only_books(root: Path) -> list[str]:
    """Book keys in the published atlas that have only `corpus:` shelf rows (no scanned page rows)."""
    db = root / "atlas-v3" / "out" / "atlas.sqlite"
    if not db.is_file():
        return []
    connection = sqlite3.connect(db.as_uri() + "?mode=ro", uri=True, timeout=2)
    try:
        rows = connection.execute("""
            SELECT b.key
            FROM books b
            WHERE EXISTS (SELECT 1 FROM pages p WHERE p.book = b.id AND substr(p.key, 1, 7) = 'corpus:')
              AND NOT EXISTS (SELECT 1 FROM pages p WHERE p.book = b.id AND substr(p.key, 1, 7) != 'corpus:')
            ORDER BY b.key
        """).fetchall()
        return [key for (key,) in rows]
    except sqlite3.Error:
        return []
    finally:
        connection.close()


def _published_status(root: Path, corpus_pages: dict[str, int] | None = None) -> dict | None:
    """Summarize the live published atlas SQLite database (books, pages, crops, graphemes, prefixes).

    A `corpus:` row of `pages` is a shelf that stores up to a few hundred crops of a book, not a page of it. A book with
    such rows alone takes its page count from the corpus index, as `/atlas/books` does (`routes/books.ts`)."""
    db = root / "atlas-v3" / "out" / "atlas.sqlite"
    if not db.is_file():
        return None
    connection = sqlite3.connect(db.as_uri() + "?mode=ro", uri=True, timeout=2)
    try:
        books = connection.execute("""
            WITH p AS (
                SELECT book, count(*) AS pages FROM pages WHERE substr(key, 1, 7) != 'corpus:' GROUP BY book
            ),
            c AS (
                SELECT book, count(*) AS crops FROM crops GROUP BY book
            )
            SELECT b.key, coalesce(p.pages, 0), coalesce(c.crops, 0)
            FROM books b
            LEFT JOIN p ON p.book = b.id
            LEFT JOIN c ON c.book = b.id
            ORDER BY b.key
        """).fetchall()
        graphemes = connection.execute("SELECT count(*) FROM graphemes").fetchone()[0]
        agreed = connection.execute("SELECT count(*) FROM agreed").fetchone()[0]
    except sqlite3.Error:
        return None
    finally:
        connection.close()

    if corpus_pages is not None:
        corpus = corpus_pages
    else:
        corpus_dir = root / "atlas-v3" / "out" / "corpus-pages"
        corpus = {**read_corpus_pages(corpus_dir / "index.json.gz"), **read_corpus_pages(corpus_dir / "live-index.json.gz")}
    by_prefix: dict[str, dict] = {}
    by_book: dict[str, dict] = {}
    for key, pages, crops in books:
        one = {"books": 1, "pages": int(pages or corpus.get(key, 0)), "crops": int(crops)}
        prefix = key.partition(":")[0]
        total = by_prefix.setdefault(prefix, dict.fromkeys(one, 0))
        for name, count in one.items():
            total[name] += count
        if key.startswith("ecang-heishuicheng:") or (key.startswith("ancientdoc-") and ":" in key):
            by_book[key] = one
    by_prefix = dict(sorted(by_prefix.items(), key=lambda item: -item[1]["crops"]))
    dict_entries = [
        (key, stats) for key, stats in by_prefix.items()
        if _is_dictionary_prefix(key) and key != "ecang-heishuicheng"
    ] + [
        (key, stats) for key, stats in by_book.items()
        if key.startswith("ecang-heishuicheng:")
    ]
    dictionaries = {
        "editions": len(dict_entries),
        "books": sum(stats["books"] for _, stats in dict_entries),
        "pages": sum(stats["pages"] for _, stats in dict_entries),
        "crops": sum(stats["crops"] for _, stats in dict_entries),
    }
    updated = datetime.fromtimestamp(db.stat().st_mtime, tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {
        "books": sum(stats["books"] for stats in by_prefix.values()),
        "pages": sum(stats["pages"] for stats in by_prefix.values()),
        "crops": sum(stats["crops"] for stats in by_prefix.values()),
        "graphemes": int(graphemes),
        "agreed": int(agreed),
        "dictionaries": dictionaries,
        "by_prefix": by_prefix,
        "by_book": by_book,
        "updated_at": updated,
    }


def status(root: Path, corpus_pages: dict[str, int] | None = None) -> dict:
    """Read saved progress only; expensive archive counts are built by the publisher."""
    honkoku = _honkoku_status(root)
    wikisource = _wikisource_status(root)
    archive = _json(root / "corpus-index" / "archive.json")
    published = _published_status(root, corpus_pages=corpus_pages)
    result = {**honkoku, "sources": [honkoku, wikisource]}
    extraction = _json(root / "character-extraction" / "status.json")
    if extraction:
        result["extraction"] = extraction
    if archive:
        result["archive"] = archive
        counts = archive.get("sources", {})
        honkoku["character_crops"] = sum(counts.get(name, {}).get("character_crops", 0)
                                            for name in ("honkoku-lines", "ainu-records"))
        wikisource["character_crops"] = counts.get("wikisource", {}).get("character_crops", 0)
    if published:
        result["published"] = published
        by_prefix = published["by_prefix"]
        hl_crops = sum(by_prefix.get(name, {}).get("crops", 0) for name in ("hl", "hk", "honkoku-platform"))
        if hl_crops:
            honkoku["character_crops"] = hl_crops
        ws_crops = by_prefix.get("ws", {}).get("crops", 0)
        if ws_crops:
            wikisource["character_crops"] = ws_crops
        result["archive"] = {
            **(archive or {}),
            "character_crops": published["crops"],
            "works_with_crops": published["books"],
            "updated_at": published["updated_at"],
        }
    for source in result["sources"]:
        source["import_geometry"] = "page_text_only"
        source["alignment_included"] = False
        collection = root / f"{source['id']}-collection"
        if worker_active(collection / "publish.lock"):
            source.update(phase="publishing", status="running")
    return result


def router(root: Path) -> APIRouter:
    routes = APIRouter()

    @routes.get("/atlas/collection/status")
    def progress():
        return status(root.resolve())

    return routes
