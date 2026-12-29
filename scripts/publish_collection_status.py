"""Write the collection status to glyph-atlas-v3's `site` table.

The Worker serves `site['collection']` as `/atlas/collection/status`. Each publication's answers
(`atlas3/answers.py`) write it too; this script refreshes it between publications, so the progress panel
shows a recent snapshot. `publish_honkoku.py` calls `push()` on every run.
"""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
CORPUS_PAGES = "r2:glyph-atlas/v3/corpus-pages/index.json.gz"


def quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def site_row(key: str, value) -> str:
    """The statement that sets one `site` value, as JSON."""
    text = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    return f"INSERT INTO site(key, value) VALUES({quote(key)}, {quote(text)}) ON CONFLICT(key) DO UPDATE SET value=excluded.value"


def refresh_corpus_pages(index: Path) -> bool:
    """Take the live index of corpus pages: page lists are uploaded apart from the crops, often by another session.
    The copy held here stays when the live one cannot be fetched or read. Returns whether a readable index is here."""
    from glyph_atlas.review.collection import read_corpus_pages
    try:
        index.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=index.parent) as folder:
            fresh = Path(folder) / index.name
            done = subprocess.run(["rclone", "copyto", CORPUS_PAGES, str(fresh)], capture_output=True, text=True, check=False, timeout=60)
            reason = f"rclone exited {done.returncode}" if done.returncode else "" if read_corpus_pages(fresh) else "not an index"
            if not reason:
                fresh.replace(index)
    except (OSError, subprocess.TimeoutExpired) as error:
        reason = type(error).__name__
    if reason:
        print(f"corpus page index not refreshed: {reason}", file=sys.stderr)
    return bool(read_corpus_pages(index))


def status() -> dict | None:
    """The collection status the progress panel shows, from the collection's working folders. None without a corpus page
    index, which would show every corpus book with no pages: the published row then stays as it is."""
    from export_cloudflare import public_status

    from glyph_atlas.review import collection
    if not refresh_corpus_pages(ROOT / "work" / "atlas-v3" / "out" / "corpus-pages" / "index.json.gz"):
        print("collection status left as published: no corpus page index here", file=sys.stderr)
        return None
    return public_status(collection.status((ROOT / "work").resolve()))


def push(timeout: int = 120) -> bool:
    """Write the row. A failure is logged to stderr and returned, never raised."""
    try:
        value = status()
        if value is None:
            return False
        result = subprocess.run(["bunx", "wrangler", "d1", "execute", "glyph-atlas-v3", "--remote", "--command",
                                 site_row("collection", value)],
                                cwd=ROOT / "apps" / "cloudflare", capture_output=True, text=True, check=False, timeout=timeout)
    except Exception as error:  # noqa: BLE001 - a status write must not stop a publication
        print(f"collection status not written: {type(error).__name__}", file=sys.stderr)
        return False
    if result.returncode:
        print(f"collection status not written: wrangler exited {result.returncode}", file=sys.stderr)
        return False
    return True


if __name__ == "__main__":
    raise SystemExit(0 if push() else 1)
