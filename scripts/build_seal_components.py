"""Build `data/vocab/seal-ids.tsv` from the ids-input open-seal release.

`data/vocab/seal-ids.tsv`, one row per Unicode 18.0 Small Seal character (U+3D000-U+3FC3F) with a
Small Seal Ideographic Description Sequence from `ids.mkpo.li/data/open-seal/seal-ids.tsv.gz`.
Each row keeps its provenance tier (`editorial` or `derived`), basis, cut similarity score, and
modern Han correspondence so downstream consumers never discard metadata.

    uv sync --extra data
    .venv/bin/python scripts/build_seal_components.py

Downloads are cached under `cache/components/`; `--refresh` fetches the archive again.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
from pathlib import Path

import yaml

from glyph_atlas.han_components import TOKEN, _parse
from glyph_atlas.net import download

ROOT = Path(__file__).resolve().parents[1]
VOCAB = ROOT / "data" / "vocab"
SOURCES = ROOT / "data" / "sources"

SEAL_IDS_URL = "https://ids.mkpo.li/data/open-seal/seal-ids.tsv.gz"
SEAL_IDS_SHA256 = "d7bb6363d051051b03f2e47a322b6c849313a84467c4110f9b2f71b2680f128b"
SEAL_BLOCK = range(0x3D000, 0x3FC40)


def seal_ids_rows(text: str) -> list[tuple[str, str, str, str, str, str, str]]:
    """(code_point, char, sequences, tier, basis, min_sim, modern) for each valid Small Seal row."""
    lines = text.lstrip("\ufeff").splitlines()
    format_header = next((line for line in lines if line.startswith("# format=")), "")
    if format_header != "# format=ids-input/seal-ids@1":
        raise ValueError(f"unsupported seal-ids format header: {format_header!r}")

    data_lines = [line for line in lines if line.strip() and not line.startswith("#")]
    if not data_lines or data_lines[0].split("\t")[:6] != ["char", "ids", "tier", "basis", "min_sim", "modern"]:
        raise ValueError(f"unexpected seal-ids column header: {data_lines[0] if data_lines else None!r}")

    rows: list[tuple[str, str, str, str, str, str, str]] = []
    seen: set[str] = set()
    for line in data_lines[1:]:
        parts = line.rstrip("\r").split("\t")
        if len(parts) < 6:
            raise ValueError(f"short seal-ids row: {line!r}")
        char, sequences, tier, basis, min_sim, modern = parts[:6]
        if len(char) != 1 or ord(char) not in SEAL_BLOCK:
            raise ValueError(f"non-Small-Seal character in seal-ids: {char!r}")
        if char in seen:
            raise ValueError(f"duplicate character in seal-ids: {char!r}")
        seen.add(char)
        for seq in sequences.split(" "):
            tokens = TOKEN.findall(seq)
            try:
                node, end = _parse(tokens)
            except IndexError as exc:
                raise ValueError(f"unreadable Small Seal IDS for U+{ord(char):04X}: {seq!r}") from exc
            if end != len(tokens) or node[0] == "leaf":
                raise ValueError(f"unreadable Small Seal IDS for U+{ord(char):04X}: {seq!r}")
        rows.append((f"U+{ord(char):04X}", char, sequences, tier, basis, min_sim, modern))
    return rows


def header(title: str, source_ids: list[str], extra: list[str]) -> list[str]:
    lines = [f"# {title}; see scripts/build_seal_components.py."]
    for source_id in source_ids:
        meta = yaml.safe_load((SOURCES / f"{source_id}.yaml").read_text(encoding="utf-8"))
        lines.append(
            f"# source {source_id}: {meta['name']}; {meta['licence']} ({meta['url']}); {meta['attribution']}"
        )
    return lines + extra


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, default=ROOT / "cache")
    parser.add_argument("--out", type=Path, default=VOCAB)
    parser.add_argument("--refresh", action="store_true")
    args = parser.parse_args(argv)

    dest = args.cache / "components" / "seal-ids.tsv.gz"
    if args.refresh and dest.exists():
        dest.unlink()
    if not dest.exists():
        download(SEAL_IDS_URL, dest)

    actual = digest(dest)
    if actual != SEAL_IDS_SHA256:
        raise ValueError(f"seal-ids.tsv.gz sha256 mismatch: expected {SEAL_IDS_SHA256}, got {actual}")

    text = gzip.decompress(dest.read_bytes()).decode("utf-8")
    rows = seal_ids_rows(text)

    args.out.mkdir(parents=True, exist_ok=True)
    lines = header(
        "Ideographic Description Sequences of Unicode 18.0 Small Seal characters, one row per character",
        ["ids-input-open-seal"],
        [
            f"#   ids-input-open-seal: {SEAL_IDS_URL}, format ids-input/seal-ids@1, sha256:{actual[:16]}",
            "# sequences: space-separated all-Small-Seal IDS descriptions.",
            "# columns: code_point, char, sequences, tier, basis, min_sim, modern",
            f"# rows: {len(rows)}",
            "code_point\tchar\tsequences\ttier\tbasis\tmin_sim\tmodern",
        ],
    )
    (args.out / "seal-ids.tsv").write_text(
        "\n".join(lines + ["\t".join(row) for row in rows]) + "\n", encoding="utf-8"
    )
    print(f"{len(rows)} Small Seal characters -> {args.out / 'seal-ids.tsv'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
