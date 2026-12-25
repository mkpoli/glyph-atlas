"""Write the catalogue that sends collected crops a person found at fault to the site's Flagged view.

    python3 scripts/atlas3/issues.py ISSUES.json <issues.sqlite>
    python3 scripts/atlas3/publish.py <issues.sqlite> --dry-run
    python3 scripts/atlas3/publish.py <issues.sqlite>

ISSUES.json lists `{"id": text id, "character": the character the site shows, "issue": key}`, the issue one
the site flags a crop with as it stands: `crop` (a bad cut), `merged`, `blank`, `unclear` or `other`. A
`blank` crop with no character has `"character": null`. An optional `"note"` says why, and is kept with the
flag's event. Each becomes a `crop_issues` row. Of these a
corpus crop takes `blank` alone. The publish flags a crop only while D1 shows it unreviewed under that
character, so a list published again writes nothing.
"""
import argparse
import json
import sqlite3
import sys
from pathlib import Path

ISSUES = ("crop", "merged", "blank", "unclear", "other")
COLUMNS = ("id", "character", "issue", "note")


def rows(entries: list[dict]) -> list[tuple]:
    """The listed crops' rows, each crop once."""
    found, seen = [], set()
    for entry in entries:
        crop, character, issue = entry.get("id"), entry.get("character"), entry.get("issue")
        unlabelled = character is None and issue == "blank"
        if not crop or not unlabelled and (not character or character.startswith("U+")):
            raise ValueError(f"{crop}: no crop id or no shown character ({character!r})")
        if issue not in ISSUES:
            raise ValueError(f"{crop}: {issue!r} is not one of {', '.join(ISSUES)}")
        note = entry.get("note")
        if note is not None and (not isinstance(note, str) or not 0 < len(note) <= 2000):
            raise ValueError(f"{crop}: a note is text of 1 to 2000 characters")
        if crop in seen:
            raise ValueError(f"{crop} is listed twice")
        seen.add(crop)
        found.append((crop, character, issue, note))
    return found


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("issues", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args(argv)
    if args.output.exists():
        sys.exit(f"{args.output} exists; the issues are written into a new file")
    found = rows(json.loads(args.issues.read_text()))
    db = sqlite3.connect(args.output)
    db.execute("CREATE TABLE crop_issues(id TEXT PRIMARY KEY, character TEXT, issue TEXT NOT NULL, note TEXT)")
    db.executemany(f"INSERT INTO crop_issues({','.join(COLUMNS)}) VALUES({','.join('?' * len(COLUMNS))})", found)
    db.commit()
    print(f"{len(found)} crops -> {args.output}", flush=True)


if __name__ == "__main__":
    main()
