"""Write the tables the Worker reads to derive a description's 構形 as `glyph_atlas.structures` does.

Reads the same BabelStone descriptions, radical forms and IRG UCV list as `glyph_atlas.structures`,
and writes `apps/cloudflare/src/structureCanonData.ts`, a gzipped base64 JSON object the Worker decodes
when it first needs to derive a structure for a description the reference shards do not hold.

    uv run python scripts/build_structure_canon.py
"""

from __future__ import annotations

import base64
import gzip
import json
from pathlib import Path

from glyph_atlas import structures

ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / "apps" / "cloudflare" / "src" / "structureCanonData.ts"


def module() -> str:
    """The structure canonicalisation tables as a TypeScript data module."""
    data = structures.canon_data()
    data["mapped"] = {label: target for label, (_id, target) in data["mapped"].items()}
    raw = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode()
    encoded = base64.b64encode(gzip.compress(raw, mtime=0)).decode()
    lines = "\n".join(encoded[i:i + 160] for i in range(0, len(encoded), 160))
    return (
        "// Written by scripts/build_structure_canon.py from glyph_atlas.structures; edit neither here.\n"
        f"export const STRUCTURE_CANON_META = {{ scheme: {json.dumps(data['scheme'])}, "
        f"version: {json.dumps(data['version'])}, policy: {json.dumps(data['policy'])} }} as const;\n"
        "/** The structure derivation tables (gzipped base64 JSON), decoded on first use. */\n"
        f"export const STRUCTURE_CANON_BASE64 = `\n{lines}\n`;\n"
    )


def main() -> int:
    MODULE.write_text(module(), encoding="utf-8")
    print(f"wrote {MODULE.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
