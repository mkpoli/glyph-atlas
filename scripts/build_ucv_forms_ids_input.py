"""Regenerate the UCV form table and outlines from an ids-input checkout.

    IDS_INPUT=/path/to/ids-input uv run python scripts/build_ucv_forms_ids_input.py

Writes data/vocab/han-component-ucv-forms.json, copies the referenced GlyphWiki outlines into
apps/review/src/lib/ucvOutlines.json.gz, and rebuilds the UCV parts table. The source commit and
licences are recorded in data/sources/ids-input-ucv-forms.yaml.
"""

from __future__ import annotations

import gzip
import json
import os
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
IDS_INPUT = Path(os.environ.get("IDS_INPUT", ROOT.parent / "ids-input"))
OUT = ROOT / "data" / "vocab" / "han-component-ucv-forms.json"
OUTLINES = ROOT / "apps" / "review" / "src" / "lib" / "ucvOutlines.json.gz"

IVS_RE = re.compile(r"[\U000E0100-\U000E01EF]")
POS_RE = re.compile(r"-(?:0[1-9]|v0[1-9])(?:-|$)")
GW_RE = re.compile(r"&GW-[A-Za-z0-9+_-]+;")
CDP_RE = re.compile(r"&CDP-[A-Za-z0-9+_-]+;")


def _git_commit(repo: Path) -> str | None:
    if commit := os.environ.get("IDS_INPUT_COMMIT"):
        return commit
    try:
        return subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def main() -> int:
    ucv_data = json.loads((IDS_INPUT / "data" / "ucv.json").read_text(encoding="utf-8"))
    spellings: dict[str, str] = json.loads((IDS_INPUT / "data" / "ucv-spellings.json").read_text(encoding="utf-8"))
    raw_outlines = json.loads(gzip.decompress((IDS_INPUT / "data" / "ucv-outlines-sans.json.gz").read_bytes()))
    all_records: dict[str, dict] = raw_outlines.get("records", {})

    raw_entries = ucv_data["entries"] if isinstance(ucv_data, dict) and "entries" in ucv_data else ucv_data
    forms_by_entry: dict[str, list[str]] = {}
    referenced_gw: set[str] = set()

    for entry in raw_entries:
        if entry.get("kind") != "unifiable":
            continue
        comp_chars = set(entry.get("components", ""))
        seen: set[str] = set()
        forms: list[str] = []
        for form in entry.get("forms", ()):
            # Skip part glyphs tagged with `of` pointing to a host character outside the entry's
            # own components (e.g. UCV 4 u5bb3-03-itaiji-007 of 害, UCV 5 u34de-03 of 㓞).
            host_of = form.get("of")
            if host_of and host_of not in comp_chars:
                continue
            text = form.get("text")
            glyph = form.get("glyph")
            if text:
                if "⬚" in text or IVS_RE.search(text):
                    continue
                if len(text) == 1 and "\u2ff0" <= text <= "\u2fff":
                    continue
                spelling = text
            elif glyph:
                spelling = spellings.get(glyph, f"&GW-{glyph};")
                if "⬚" in spelling or IVS_RE.search(spelling):
                    continue
                if spelling.startswith("&GW-"):
                    rec = all_records.get(spelling)
                    if not rec or not rec.get("G"):
                        continue
                    # Skip partial-box positional GlyphWiki fragments (e.g. -03 top-only cuts)
                    # that collide when composed in non-top positions or overlays.
                    if POS_RE.search(glyph):
                        x0, y0, x1, y1 = rec["G"]["b"]
                        if (y1 - y0) < 500 or (x1 - x0) < 500:
                            continue
            else:
                continue
            if spelling in seen:
                continue
            seen.add(spelling)
            forms.append(spelling)
            for ref in GW_RE.findall(spelling):
                if ref in all_records:
                    referenced_gw.add(ref)
            for ref in CDP_RE.findall(spelling):
                gw = f"&GW-{ref[1:-1].lower()};"
                if gw in all_records:
                    referenced_gw.add(gw)
        if len(forms) > 1:
            forms_by_entry[entry["id"]] = forms

    payload = {
        "source": {
            "project": "ids-input",
            "commit": _git_commit(IDS_INPUT),
            "data": "data/ucv.json (IWDS UCV/NUCV list)",
        },
        "entries": forms_by_entry,
    }
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    filtered_outlines = {
        **{k: v for k, v in raw_outlines.items() if k != "records"},
        "records": {k: all_records[k] for k in sorted(referenced_gw)},
    }
    OUTLINES.write_bytes(gzip.compress(json.dumps(filtered_outlines, ensure_ascii=False, separators=(",", ":")).encode("utf-8")))
    print(f"{len(forms_by_entry)} entries, {sum(len(v) for v in forms_by_entry.values())} forms -> {OUT}")
    print(f"{len(referenced_gw)} UCV outlines -> {OUTLINES}")

    from build_ucv_parts_data import main as parts

    return parts()


if __name__ == "__main__":
    raise SystemExit(main())
