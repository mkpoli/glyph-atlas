"""Build data/vocab/han-strokes.json, the stroke count of each ideograph, which Explore lists by.

The counts are Unihan's `kTotalStrokes` (Unihan_IRGSources.txt), one value a character in Unicode
18.0. The table keeps them as runs of consecutive code points: each run is its first code point and a
string with one letter a code point, the letter's code less 0x20 being the count (a space for a code
point Unihan gives none). The Worker reads it at `apps/cloudflare/src/strokes.ts`.

    uv run python scripts/build_han_strokes.py
"""

from __future__ import annotations

import argparse
import hashlib
import json
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UNICODE_VERSION = "18.0.0"
UNIHAN_URL = f"https://www.unicode.org/Public/{UNICODE_VERSION}/ucd/Unihan.zip"
UNIHAN_SHA256 = "4c93ea9c1f636451729a840978f1667a53886af37ba854fdcce109721c63d43e"
CACHE = ROOT / "cache" / "variants" / UNICODE_VERSION / "Unihan.zip"
OUT = ROOT / "data" / "vocab" / "han-strokes.json"
# Code points apart by more than this start a new run.
GAP = 32
# A count is written as the letter 0x20 above it, so the highest count must stay within ASCII.
OFFSET = 0x20


def unihan(path: Path) -> Path:
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        with urllib.request.urlopen(UNIHAN_URL, timeout=120) as response:
            path.write_bytes(response.read())
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    if digest != UNIHAN_SHA256:
        raise SystemExit(f"{path} has SHA-256 {digest}, expected {UNIHAN_SHA256}")
    return path


def stroke_counts(path: Path) -> dict[int, int]:
    counts: dict[int, int] = {}
    with zipfile.ZipFile(path) as archive:
        for line in archive.read("Unihan_IRGSources.txt").decode("utf-8").splitlines():
            cells = line.split("\t")
            if len(cells) == 3 and cells[1] == "kTotalStrokes":
                values = cells[2].split()
                if len(values) != 1:
                    raise SystemExit(f"{cells[0]} has {len(values)} kTotalStrokes values")
                counts[int(cells[0].removeprefix("U+"), 16)] = int(values[0])
    return counts


def runs(counts: dict[int, int]) -> list[list[int | str]]:
    points = sorted(counts)
    if max(counts.values()) + OFFSET > 0x7E:
        raise SystemExit("a stroke count does not fit one ASCII letter")
    out: list[list[int | str]] = []
    start = previous = points[0]
    for point in points[1:] + [None]:
        if point is None or point - previous > GAP:
            text = "".join(chr(OFFSET + counts.get(cp, 0)) for cp in range(start, previous + 1))
            out.append([start, text])
            if point is not None:
                start = point
        if point is not None:
            previous = point
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    counts = stroke_counts(unihan(CACHE))
    document = {"source": f"Unihan {UNICODE_VERSION} kTotalStrokes", "offset": OFFSET, "runs": runs(counts)}
    args.out.write_text(json.dumps(document, ensure_ascii=True, separators=(",", ":")) + "\n", encoding="utf-8")
    print(f"{len(counts)} characters in {len(document['runs'])} runs → {args.out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
