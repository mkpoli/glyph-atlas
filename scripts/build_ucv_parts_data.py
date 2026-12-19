"""Write the UCV part names the site's IDS reader and Worker recognise.

The GlyphWiki references come from ids-input's UCV outlines (committed at
apps/review/src/lib/ucvOutlines.json.gz); a form may name one of them as `&GW-…;`. Some UCV forms
name a CHISE reference whose outline the same file holds under the GlyphWiki name.
"""

from __future__ import annotations

import gzip
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUTLINES = ROOT / "apps" / "review" / "src" / "lib" / "ucvOutlines.json.gz"
FORMS = ROOT / "data" / "vocab" / "han-component-ucv-ids.json.gz"
OUT = ROOT / "apps" / "cloudflare" / "src" / "ucvPartsData.ts"


def main() -> int:
    outlines = json.load(gzip.open(OUTLINES, "rt", encoding="utf-8"))["records"]
    forms = json.load(gzip.open(FORMS, "rt", encoding="utf-8"))["forms"]
    names = {name: name[1:-1] for name in outlines}
    for rows in forms.values():
        for text in (write for _, write in rows):
            for reference in re.findall(r"&[A-Za-z][A-Za-z0-9+_-]*;", text):
                if reference in names or not reference.startswith("&CDP-"):
                    continue
                glyph = f"&GW-{reference[1:-1].lower()};"
                if glyph in outlines:
                    names[reference] = reference[1:-1]
    ordered = dict(sorted(names.items()))
    OUT.write_text(
        "// Written from ids-input's UCV outlines by scripts/build_ucv_parts_data.py; edit neither here.\n"
        "/** The GlyphWiki references the IRG UCV and NUCV forms name, each with its reference as a part key. */\n"
        f"export const UCV_PART_NAMES: Record<string, string> = {json.dumps(ordered, ensure_ascii=False, separators=(',', ':'))};\n"
        f"export const UCV_PARTS: readonly string[] = {json.dumps(list(ordered), ensure_ascii=False, separators=(',', ':'))};\n",
        encoding="utf-8",
    )
    print(f"{len(ordered)} UCV parts -> {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
