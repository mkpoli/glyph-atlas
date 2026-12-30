"""Tells other sites which images they show have been taken off this one.

A withdrawal always goes through: nothing here stops a publish, and whatever fails becomes a warning. A publish
that takes images out of the image map names those another site shows (`outside_uses.py`) in its report, and
adds them to a running list that the site reads at its next build, to replace or drop them:

    v3/withdrawn-images/images.jsonl.gz   {"key": ..., "book": ..., "at": ..., "publish": ..., "shown_by": ["han-input"]}

`shown_by` is null when a site's list could not be read, and then every image that left is listed. An image can
come back, so a reader drops one only when the image map in the bucket lacks it: `v3/media/<first 3 digits>.json.gz`
holds the other 61 digits under `keys`. The address itself is no test, since it may answer from a cache.
"""

from __future__ import annotations

import contextlib
import gzip
import json
import os
import sys
import time
from collections import Counter
from collections.abc import Callable
from pathlib import Path

import outside_uses

PREFIX = "v3/withdrawn-images/"
NAME = "images.jsonl.gz"
ADDRESS = "https://glyphatlas.org/atlas/media/{}.webp"
NAMED = 20
# The lines of one publish in its run folder: noted, due once the images have left, sent.
NOTED, DUE, SENT = "outside-images.json", "outside-images.due.json", "outside-images.sent.json"


def warn(text: str) -> None:
    with contextlib.suppress(OSError, ValueError):
        print(f"WARNING: {text}", file=sys.stderr, flush=True)


def shown_now(sites: dict[str, str] | None = None) -> dict[str, set[str] | None]:
    """The images each site shows in its live release, or None for a site whose list cannot be read."""
    found: dict[str, set[str] | None] = {}
    for site, base in (outside_uses.SITES if sites is None else sites).items():
        try:
            found[site] = outside_uses.read_list(site, base).keys
        except Exception as error:  # noqa: BLE001 -- a withdrawal goes through whatever another site answers
            warn(f"cannot tell which withdrawn images {site} shows: {error}")
            found[site] = None
    return found


def notices(leaving: dict[str, str], publish: str, shown: dict[str, set[str] | None]) -> list[dict]:
    """A line for each image of `leaving` (key to book) that a site shows, or may show."""
    unknown = any(keys is None for keys in shown.values())
    lines = []
    for key, book in sorted(leaving.items(), key=lambda item: (item[1], item[0])):
        sites = [site for site, keys in shown.items() if keys is not None and key in keys]
        if sites or unknown:
            lines.append({"key": key, "book": book, "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "publish": publish,
                          "shown_by": None if unknown else sites})
    return lines


def report(lines: list[dict]) -> None:
    if not lines:
        return
    known = lines[0]["shown_by"] is not None
    sites = ", ".join(sorted({site for line in lines for site in line["shown_by"] or ()}))
    books = Counter(line["book"] for line in lines)
    warn(f"{len(lines)} withdrawn images " + (f"are still shown by {sites}" if known else "may still be shown by another site"))
    print("  books: " + ", ".join(f"{book} ({count})" for book, count in books.most_common()), file=sys.stderr)
    for line in lines[:NAMED]:
        print("  " + ADDRESS.format(line["key"]), file=sys.stderr)
    if len(lines) > NAMED:
        print(f"  and {len(lines) - NAMED} more", file=sys.stderr, flush=True)


def write(path: Path, data: bytes) -> None:
    part = path.with_name(path.name + ".part")
    part.write_bytes(data)
    os.replace(part, path)


def note(run: Path, leaving: dict[str, str]) -> None:
    """Report which of the images that leave (key to book) another site shows, and keep the lines with the run."""
    try:
        lines = notices(leaving, run.name, shown_now())
        if lines:
            write(run / NOTED, json.dumps(lines, ensure_ascii=False).encode())
        report(lines)
    except Exception as error:  # noqa: BLE001 -- see the module's first lines
        warn(f"the withdrawn images other sites show could not be noted: {error!r}")


def tell(folder: Path, run: Path, upload: Callable[[list[Path], str], None]) -> None:
    """Add what `run` noted to the running list in `folder` and send it. The lines of a run stay due until
    they are sent, so what fails goes with the next publish."""
    try:
        if (run / NOTED).exists():
            os.replace(run / NOTED, run / DUE)
        due = {}
        for path in sorted(run.parent.glob(f"*/{DUE}")):
            try:
                due[path] = json.loads(path.read_text())
            except (OSError, ValueError) as error:
                warn(f"{path.parent.name}/{DUE} cannot be read: {error}")
        if not due:
            return
        path = folder / NAME
        held = [json.loads(line) for line in gzip.decompress(path.read_bytes()).splitlines()] if path.exists() else []
        known = {(line["key"], line["publish"]) for line in held}
        held += [line for lines in due.values() for line in lines if (line["key"], line["publish"]) not in known]
        folder.mkdir(parents=True, exist_ok=True)
        write(path, gzip.compress("".join(json.dumps(line, ensure_ascii=False) + "\n" for line in held).encode()))
        upload([path], PREFIX)
        for sent in due:
            os.replace(sent, sent.with_name(SENT))
        print(f"the list of withdrawn images other sites show is sent ({PREFIX}{NAME})", flush=True)
    except (Exception, SystemExit) as error:  # noqa: BLE001 -- see the module's first lines
        warn(f"the list of withdrawn images could not be written or sent, the next publish tries again: {error}")
