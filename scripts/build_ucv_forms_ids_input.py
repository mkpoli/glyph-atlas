"""Regenerate the UCV form table and outlines from an ids-input checkout.

    IDS_INPUT=/path/to/ids-input uv run python scripts/build_ucv_forms_ids_input.py

Writes data/vocab/han-component-ucv-ids.json.gz, copies ids-input's UCV outlines into
apps/review/src/lib/ucvOutlines.json.gz, and rebuilds the UCV parts table. The source commit and
licences are recorded in data/sources/ids-input-ucv-forms.yaml.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
IDS_INPUT = Path(os.environ.get("IDS_INPUT", ROOT.parent / "ids-input"))
OUT = ROOT / "data" / "vocab" / "han-component-ucv-ids.json.gz"
OUTLINES = ROOT / "apps" / "review" / "src" / "lib" / "ucvOutlines.json.gz"


def main() -> int:
    sys.path.insert(0, str(ROOT / "src"))
    from glyph_atlas import han_components, ucv_forms

    sequences = {char: found for char in han_components._sequences() if (found := ucv_forms._sequences(char))}
    with tempfile.TemporaryDirectory() as directory:
        file = Path(directory) / "sequences.json"
        file.write_text(json.dumps(sequences, ensure_ascii=False), encoding="utf-8")
        subprocess.run(
            ["bun", str(ROOT / "scripts" / "build_ucv_forms_ids_input.mjs"), str(file), str(IDS_INPUT), str(OUT)],
            check=True,
        )
    OUTLINES.write_bytes((IDS_INPUT / "data" / "ucv-outlines-sans.json.gz").read_bytes())
    from build_ucv_parts_data import main as parts

    return parts()


if __name__ == "__main__":
    raise SystemExit(main())
