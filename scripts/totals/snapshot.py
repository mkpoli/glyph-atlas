#!/usr/bin/env python3
"""Write the totals of all public projects at one moment, each with its source and time of counting.

    python3 scripts/totals/snapshot.py --out data/totals                         # now
    python3 scripts/totals/snapshot.py --out data/totals --at 2026-11-28         # rebuilt
    python3 scripts/totals/snapshot.py --compare OLD.json NEW.json

Numbers come from the public files and pages of the projects; no database is read.
A number that cannot be counted is null with a reason, never an estimate.
"""

from __future__ import annotations

import argparse
import gzip
import io
import json
import re
import subprocess
import sys
import tarfile
import urllib.error
import urllib.request
from collections.abc import Callable
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "changelog"))
import collect

JAPAN = timezone(timedelta(hours=9))
Row = dict[str, Any]


def now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def moment(text: str) -> str:
    """A day means its first minute in Japan."""
    at = datetime.fromisoformat(text)
    if at.tzinfo is None:
        at = at.replace(tzinfo=JAPAN)
    return at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def fetch(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "totals-snapshot", "Accept-Encoding": "gzip"})
    with urllib.request.urlopen(request, timeout=120) as response:
        return unpack(response.read())


def unpack(body: bytes) -> bytes:
    while body[:2] == b"\x1f\x8b":
        body = gzip.decompress(body)
    return body


def leaves(data: Any, path: str) -> list[Any]:
    """What a dotted path reaches; `*` stands for every member of a list or an object.

    Every branch must have the path: a part left out in silence would give a number that looks whole.
    """
    found = [data]
    for key in path.split("."):
        if key == "*":
            if not all(isinstance(d, dict | list) for d in found):
                raise ValueError(f"no list at * of {path}")
            found = [v for d in found for v in (d.values() if isinstance(d, dict) else d)]
        else:
            if not all(isinstance(d, dict) and key in d for d in found):
                raise ValueError(f"no {key} of {path}")
            found = [d[key] for d in found]
    return found


def count(body: bytes, recipe: dict[str, Any]) -> int:
    """The number a recipe asks for; a file that no longer has the shape is an error, not a zero."""
    if lines := recipe.get("lines"):
        if body.lstrip()[:1] == b"<":
            raise ValueError("a web page instead of the table")
        rows = [row for row in body.decode().splitlines() if row and not row.startswith("#")]
        if isinstance(lines, str):
            rows = [row for row in rows if re.search(lines, row)]
        total = len(rows) - recipe.get("header", 0)
        # Only a table that still has its header is known to be empty.
        if total < 0 or total == 0 and not recipe.get("header"):
            raise ValueError("no lines counted")
        return total
    return count_json(json.loads(body), recipe)


def count_json(data: Any, recipe: dict[str, Any]) -> int:
    path = recipe["path"]
    found = leaves(data, path)
    if path.endswith("*"):
        return len(found)
    if len(found) != 1 or not isinstance(found[0], int) or isinstance(found[0], bool):
        raise ValueError(f"no number at {path}")
    return found[0]


def row_of(recipe: dict[str, Any], **values: Any) -> Row:
    return {"id": recipe["id"], "project": recipe["project"], "counts": recipe["counts"], "value": None, **values}


def reason(error: Exception) -> str:
    return f"not counted: {type(error).__name__}: {error}"[:200]


def site_rows(site: dict[str, Any], get: Callable[[str], bytes] = fetch) -> list[Row]:
    read_at = now()
    try:
        body = get(site["url"])
        data = json.loads(body) if any("path" in r for r in site["rows"]) else None
        counted_at = leaves(data, site["counted_at"])[0] if site.get("counted_at") else None
    except (OSError, ValueError, LookupError, TypeError) as error:
        return [row_of(r, source=site["url"], read_at=read_at, note=reason(error)) for r in site["rows"]]
    rows = []
    for recipe in site["rows"]:
        row = row_of(recipe, source=site["url"], counted_at=counted_at, read_at=read_at)
        try:
            row["value"] = count_json(data, recipe) if "path" in recipe else count(body, recipe)
        except (ValueError, LookupError, TypeError) as error:
            row["note"] = reason(error)
        rows.append(row)
    return rows


def head_at(history: list[dict[str, Any]], at: str | None) -> dict[str, Any] | None:
    """The head of the default branch at that moment, following first parents only.

    None means that the project had not begun; a gap in the history is an error.
    """
    commits = {c["sha"]: c for c in history}
    commit = history[0]
    while commit and at and commit["timestamp"] > at:
        commit = commits[commit["parents"][0]] if commit["parents"] else None
    return commit


def file_row(recipe: dict[str, Any], repo: str, commit: dict[str, Any] | None, rebuilt: bool,
             get: Callable[[str], bytes] = fetch) -> Row:
    row = row_of(recipe, read_at=now(), **({"rebuilt": True} if rebuilt else {}))
    if commit is None and recipe.get("earlier") == "unknown":
        return {**row, "note": "unknown: the table was kept elsewhere or not counted then"}
    if commit is None:
        return {**row, "value": 0, "note": "the project had not begun"}
    name = recipe.get("file")
    row |= {"source": f"https://github.com/{repo}/blob/{commit['sha']}/{name}", "counted_at": commit["timestamp"]}
    raw = f"https://raw.githubusercontent.com/{repo}/{commit['sha']}/"
    try:
        if name:
            row["value"] = count(get(raw + name), recipe)
        else:
            row["source"] = f"https://github.com/{repo}/tree/{commit['sha']}"
            # One archive instead of a request for each file.
            with tarfile.open(fileobj=io.BytesIO(get(f"https://codeload.github.com/{repo}/tar.gz/{commit['sha']}"))) as tar:
                names = [m for m in tar if m.isfile() and re.search(recipe["files"], m.name.partition("/")[2])]
                row["value"] = sum(count(tar.extractfile(m).read(), recipe) for m in names)
            if not names and rebuilt and recipe.get("earlier") != "unknown":
                row["note"] = "the table had not begun"
            elif not names:
                row |= {"value": None, "note": "not counted: no such files"}
    except urllib.error.HTTPError as error:
        if error.code == 404 and rebuilt and recipe.get("earlier") != "unknown":
            row |= {"value": 0, "note": "the table had not begun"}
        elif error.code == 404 and rebuilt:
            row["note"] = "unknown: the table was kept elsewhere or not counted then"
        else:
            row["note"] = reason(error)
    except (OSError, ValueError, LookupError, TypeError, tarfile.TarError) as error:
        row["note"] = reason(error)
    return row


def release_row(recipe: dict[str, Any], repo: str, at: str | None) -> Row:
    row = row_of(recipe, source=f"https://github.com/{repo}/releases", read_at=now())
    try:
        listed = subprocess.run(
            ["gh", "api", "--paginate", f"repos/{repo}/releases?per_page=100",
             "--jq", ".[] | select(.draft | not) | .published_at"],
            check=True, capture_output=True, text=True,
        ).stdout.split()
    except (OSError, subprocess.CalledProcessError) as error:
        return {**row, "note": reason(error)}
    row["value"] = sum(1 for published in listed if not at or published <= at)
    return row | ({"rebuilt": True} if at else {"counted_at": row["read_at"]})


def created_row(recipe: dict[str, Any], data: Any, url: str, at: str) -> Row:
    row = row_of(recipe, source=url, read_at=now(), rebuilt=True)
    try:
        dates = [datetime.fromisoformat(d) for d in leaves(data, f"{recipe['path']}.{recipe['created']}")]
        value = sum(1 for date in dates if date <= datetime.fromisoformat(at))
    except (ValueError, TypeError) as error:
        return {**row, "note": reason(error)}
    return {**row, "value": value,
            "note": "by date of creation; records joined or removed since are not in it"}


def rebuilt_site_rows(sources: dict[str, Any], at: str, get: Callable[[str], bytes] = fetch) -> list[Row]:
    known = {(r["id"], r["at"]): r for r in sources["rebuilt"]}
    rows = []
    for site in sources["sites"]:
        data = None
        if any("created" in r for r in site["rows"]):
            try:
                data = json.loads(get(site["url"]))
            except (OSError, ValueError):
                data = None
        for recipe in site["rows"]:
            if fact := known.get((recipe["id"], at)):
                row = row_of(recipe, rebuilt=True, note=fact["how"], read_at=now())
                rows.append(row | {k: fact[k] for k in ("value", "low", "high") if k in fact})
            elif data is not None and "created" in recipe:
                rows.append(created_row(recipe, data, site["url"], at))
            else:
                rows.append(row_of(recipe, rebuilt=True, read_at=now(), note="unknown: no record of that time"))
    return rows


def snapshot(sources: dict[str, Any], repos: dict[str, str], at: str | None = None) -> dict[str, Any]:
    rows = rebuilt_site_rows(sources, at) if at else [r for site in sources["sites"] for r in site_rows(site)]
    heads: dict[str, dict[str, Any] | None | Exception] = {}
    for recipe in sources["files"]:
        repo = repos[recipe["project"]]
        if repo not in heads:
            try:
                heads[repo] = head_at(collect.fetch_history(repo), at)
            except (OSError, ValueError, LookupError, subprocess.CalledProcessError) as error:
                heads[repo] = error
        head = heads[repo]
        if isinstance(head, Exception):
            rows.append(row_of(recipe, read_at=now(), note=reason(head), **({"rebuilt": True} if at else {})))
        else:
            rows.append(file_row(recipe, repo, head, bool(at)))
    rows += [release_row(r, repos[r["project"]], at) for r in sources["releases"]]
    return {"schema": 1, "at": at or now(), "read_at": now(), "rebuilt": bool(at), "rows": rows}


def compare(old: dict[str, Any], new: dict[str, Any]) -> list[Row]:
    before = {r["id"]: r for r in old["rows"]}
    return [
        {"id": r["id"], "counts": r["counts"], "before": b, "after": r["value"],
         "rebuilt": bool(before.get(r["id"], {}).get("rebuilt") or r.get("rebuilt")),
         "difference": r["value"] - b if b is not None and r["value"] is not None else None}
        for r in new["rows"] for b in [before.get(r["id"], {}).get("value")]
    ]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--at", help="Day or time to rebuild; a day begins at midnight in Japan")
    parser.add_argument("--compare", nargs=2, type=Path, metavar=("OLD", "NEW"))
    args = parser.parse_args()
    if args.compare:
        old, new = (json.loads(p.read_text(encoding="utf-8")) for p in args.compare)
        for row in compare(old, new):
            numbers = ("unknown" if row[k] is None else str(row[k]) for k in ("before", "after", "difference"))
            print(row["counts"], *numbers, "rebuilt" if row["rebuilt"] else "", sep="\t")
        return
    if not args.out:
        parser.error("--out is needed")
    sources = json.loads((HERE / "sources.json").read_text(encoding="utf-8"))
    projects = json.loads((HERE.parent / "changelog" / "projects.json").read_text(encoding="utf-8"))["projects"]
    result = snapshot(sources, {p["id"]: p["repo"] for p in projects}, moment(args.at) if args.at else None)
    day = datetime.fromisoformat(result["at"]).astimezone(JAPAN).date()
    args.out.mkdir(parents=True, exist_ok=True)
    path = args.out / f"{day}.json"
    path.write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    missing = [r for r in result["rows"] if r["value"] is None and "low" not in r]
    print(f"{path}: {len(result['rows'])} numbers, {len(missing)} unknown", file=sys.stderr)
    for row in missing:
        print(f"  {row['id']}: {row.get('note')}", file=sys.stderr)
    if not args.at and missing:
        sys.exit(1)


if __name__ == "__main__":
    main()
