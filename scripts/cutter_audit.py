"""Audit per-book cutter provenance across cut datasets and list books needing recut.

Reads `Document.meta["cutter"]` from `documents.parquet` inside each dataset directory under
`work/` (falling back to legacy `units.parquet` `meta["segmentation"]` / `meta["proposer"]` and
file mtime for datasets cut before provenance stamping).

Usage:
    # Summarize all cut datasets under work/:
    uv run python scripts/cutter_audit.py

    # List books missing the paper-sheet ruler guard or gloss-penalty guard:
    uv run python scripts/cutter_audit.py --stale --require-feature paper-sheet --require-feature gloss-penalty

    # Filter by cutter script and emit JSON:
    uv run python scripts/cutter_audit.py --script cut_stream_headwords --json
"""

from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from glyph_atlas.cutter_meta import glyph_cutter_version, is_stale


def _parse_meta_json(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str) and raw.strip():
        try:
            parsed = json.loads(raw)
            return parsed if isinstance(parsed, dict) else {}
        except json.JSONDecodeError:
            return {}
    return {}


def _infer_legacy_segmentation(dataset_dir: Path) -> str | None:
    units_path = dataset_dir / "units.parquet"
    if not units_path.exists():
        return None
    try:
        pf = pq.ParquetFile(units_path)
        if pf.metadata.num_rows == 0 or "meta" not in pf.schema_arrow.names:
            return None
        first_batch = next(pf.iter_batches(batch_size=16, columns=["meta"]), None)
        if first_batch is None:
            return None
        for raw in first_batch.column("meta").to_pylist():
            m = _parse_meta_json(raw)
            seg = m.get("segmentation") or m.get("proposer")
            if seg:
                return str(seg)
    except (OSError, pa.ArrowException):
        return None
    return None


def scan_datasets(
    root: Path,
    *,
    min_cutter_version: str | None = None,
    required_features: list[str] | tuple[str, ...] = (),
    script_filter: str | None = None,
    stale_only: bool = False,
) -> list[dict[str, Any]]:
    """Scan dataset directories under `root` and return per-dataset cutter provenance records."""
    rows: list[dict[str, Any]] = []
    if not root.exists():
        return rows

    candidates = [root] if (root / "documents.parquet").exists() else sorted(p.parent for p in root.glob("*/documents.parquet"))
    for ddir in candidates:
        doc_path = ddir / "documents.parquet"
        try:
            table = pq.read_table(doc_path, columns=[c for c in ("id", "title", "meta") if c in pq.read_schema(doc_path).names])
        except (OSError, pa.ArrowException):
            continue
        if table.num_rows == 0:
            continue
        metas = [_parse_meta_json(m) for m in table.column("meta").to_pylist()] if "meta" in table.column_names else [{}]
        cutter = next((m.get("cutter") for m in metas if isinstance(m.get("cutter"), dict)), None)
        stale, reasons = is_stale(
            cutter,
            min_cutter_version=min_cutter_version,
            required_features=required_features,
        )
        script = (cutter or {}).get("script")
        if script_filter and script != script_filter:
            continue
        if stale_only and not stale:
            continue
        legacy_seg = None if cutter else _infer_legacy_segmentation(ddir)
        mtime = datetime.fromtimestamp(doc_path.stat().st_mtime, UTC).strftime("%Y-%m-%d")
        units_count = 0
        units_path = ddir / "units.parquet"
        if units_path.exists():
            try:
                units_count = pq.ParquetFile(units_path).metadata.num_rows
            except (OSError, pa.ArrowException):
                units_count = 0
        rows.append(
            {
                "dataset": ddir.name,
                "documents": table.num_rows,
                "units": units_count,
                "script": script or "(legacy)",
                "segmentation": (cutter or {}).get("segmentation") or legacy_seg or "",
                "glyph_cutter_version": (cutter or {}).get("glyph_cutter_version") or "",
                "git_commit": (cutter or {}).get("git_commit") or "",
                "cut_at": (cutter or {}).get("cut_at") or mtime,
                "features": (cutter or {}).get("features") or [],
                "stale": stale,
                "reasons": reasons,
            }
        )
    return rows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("root", nargs="?", type=Path, default=Path("work"), help="Root directory containing cut datasets (default: work)")
    parser.add_argument("--stale", action="store_true", help="Show only datasets that need recutting")
    parser.add_argument("--min-version", default=None, help="Minimum required glyph-cutter version (default: installed version when --stale is set)")
    parser.add_argument("--require-feature", action="append", dest="features", default=[], help="Required cutter feature tag (repeatable)")
    parser.add_argument("--script", default=None, help="Filter to datasets cut by a specific script name")
    parser.add_argument("--json", action="store_true", dest="as_json", help="Emit JSON instead of a table")
    args = parser.parse_args(argv)

    min_ver = args.min_version or (glyph_cutter_version() if args.stale and not args.features else None)
    rows = scan_datasets(
        args.root,
        min_cutter_version=min_ver,
        required_features=args.features,
        script_filter=args.script,
        stale_only=args.stale,
    )
    if args.as_json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
        return 0

    print("| Dataset | Units | Script | Segmentation | Cutter | Cut At | Features | Stale |")
    print("| --- | ---: | --- | --- | --- | --- | --- | --- |")
    for r in rows:
        feats = ", ".join(r["features"]) if r["features"] else "-"
        status = ", ".join(r["reasons"]) if r["stale"] else "current"
        print(
            f"| {r['dataset']} | {r['units']} | {r['script']} | {r['segmentation'][:24]} | "
            f"{r['glyph_cutter_version'] or '-'} | {r['cut_at'][:10]} | {feats} | {status} |"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
