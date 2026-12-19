"""Per-book cutter provenance metadata (`Document.meta["cutter"]`) and staleness checks.

Stamps each cut dataset's `Document` records with the cutter script, segmentation tag, installed
`glyph-cutter` version, `glyph-atlas` git commit, timestamp, and active guard features so we can
query which books need recutting after a cutter upgrade.
"""

from __future__ import annotations

import importlib.metadata
import re
import subprocess
from collections.abc import Iterable, Sequence
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from typing import Any

from glyph_atlas.schema import Document

_REPO_ROOT = Path(__file__).resolve().parents[2]


@lru_cache(maxsize=1)
def glyph_cutter_version() -> str | None:
    """Return the installed `glyph-cutter` package version, or None if unavailable."""
    try:
        return importlib.metadata.version("glyph-cutter")
    except importlib.metadata.PackageNotFoundError:
        return None


@lru_cache(maxsize=1)
def git_short_commit() -> str | None:
    """Return the current `glyph-atlas` short HEAD commit hash, or None outside a git repo."""
    try:
        out = subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=_REPO_ROOT,
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=5,
        ).strip()
        return out or None
    except (OSError, subprocess.SubprocessError):
        return None


def build_cutter_meta(
    script: str,
    *,
    segmentation: str | None = None,
    layout: bool | None = None,
    features: Iterable[str] = (),
    extra: dict[str, Any] | None = None,
    cut_at: str | None = None,
) -> dict[str, Any]:
    """Build a structured cutter-provenance dict suitable for `Document.meta["cutter"]`."""
    meta: dict[str, Any] = {
        "script": script,
        "glyph_cutter_version": glyph_cutter_version(),
        "git_commit": git_short_commit(),
        "cut_at": cut_at or datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    if segmentation is not None:
        meta["segmentation"] = segmentation
    if layout is not None:
        meta["layout"] = bool(layout)
    clean_features = sorted({str(f) for f in features if f})
    if clean_features:
        meta["features"] = clean_features
    if extra:
        meta.update(extra)
    return meta


def stamp_documents(documents: Sequence[Document], cutter_meta: dict[str, Any]) -> list[Document]:
    """Return copies of `documents` with `doc.meta["cutter"]` set to `cutter_meta`."""
    stamped: list[Document] = []
    for doc in documents:
        new_meta = dict(doc.meta)
        new_meta["cutter"] = dict(cutter_meta)
        stamped.append(doc.model_copy(update={"meta": new_meta}))
    return stamped


def parse_version(version: str | None) -> tuple[int, ...]:
    """Parse numeric components from a semver-like version string (`0.4.1` -> `(0, 4, 1)`)."""
    if not version:
        return ()
    parts = re.findall(r"\d+", version)
    return tuple(int(p) for p in parts[:4])


def is_stale(
    cutter_meta: dict[str, Any] | None,
    *,
    min_cutter_version: str | None = None,
    required_features: Iterable[str] = (),
) -> tuple[bool, list[str]]:
    """Return `(stale, reasons)` describing whether a book's cutter provenance is outdated."""
    if not isinstance(cutter_meta, dict) or not cutter_meta.get("script"):
        return True, ["no cutter provenance"]
    reasons: list[str] = []
    if min_cutter_version:
        have = parse_version(cutter_meta.get("glyph_cutter_version"))
        need = parse_version(min_cutter_version)
        if not have:
            reasons.append("missing glyph_cutter_version")
        elif have < need:
            reasons.append(f"glyph-cutter {cutter_meta.get('glyph_cutter_version')} < {min_cutter_version}")
    have_features = set(cutter_meta.get("features") or ())
    for feat in required_features:
        if feat not in have_features:
            reasons.append(f"missing feature:{feat}")
    return bool(reasons), reasons
