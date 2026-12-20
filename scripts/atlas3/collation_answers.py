"""Record answers given on the local 篇海 collation bench as one user's on the site (`collation_answers`).

    python3 scripts/atlas3/collation_answers.py --admin [--send | --local]
    python3 scripts/atlas3/collation_answers.py --user <user id> [--send | --local]

The answers are `data/collation/pianhai-owner-answers.json` (`--answers` for another file of the same
shape: `id`, `label`, `style`, `wrong`, `t` in milliseconds). `--admin` names the site's one admin
account, read from glyph-atlas-accounts; with more than one admin it lists them and stops, and
`--user` names the account instead.

Each answer is written as the site writes one (`src/collation.ts` UPSERT_SQL): it replaces only an
older answer of the same user to the same pair, so a second run writes nothing. Without `--send` the
statements are only written to `work/collation-answers.sql` and counted. `--local` applies them to the
local glyph-atlas-v3 instead. One row and one index entry per answer.
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CF = ROOT / "apps/cloudflare"
ANSWERS = ROOT / "data/collation/pianhai-owner-answers.json"
PAIRS = CF / "src/collationPairs.json"
SQL = ROOT / "work/collation-answers.sql"
WORK = "pianhai"
LABELS = {"err", "wrongchar", "repl", "diff", "ucv", "stroke", "carve", "none", "pair", "crop", "added", "unpaired", "skip"}
BUNX = shutil.which("bunx") or "bunx"


def wrangler(*args):
    return subprocess.run([BUNX, "wrangler", *args], cwd=CF, capture_output=True, text=True, check=False)


def admins():
    out = wrangler("d1", "execute", "glyph-atlas-accounts", "--remote", "--json", "--command",
                   """SELECT id, name FROM "user" WHERE role = 'admin'""")
    if out.returncode:
        sys.exit(f"cannot read the admins: {out.stderr.strip() or out.stdout.strip()}")
    return json.loads(out.stdout)[0]["results"]


def literal(value):
    if value is None:
        return "NULL"
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, int):
        return str(value)
    return "'" + str(value).replace("'", "''") + "'"


def statements(answers, user):
    pairs = set(json.loads(PAIRS.read_text()))
    out = []
    for a in answers:
        if a["id"] not in pairs:
            sys.exit(f"unknown pair {a['id']}")
        if a["label"] is not None and a["label"] not in LABELS:
            sys.exit(f"unknown label {a['label']} on {a['id']}")
        if a.get("wrong") not in (None, "c", "z"):
            sys.exit(f"wrong side {a['wrong']} on {a['id']}")
        values = ", ".join(literal(v) for v in (WORK, a["id"], user, a["label"], bool(a.get("style")), a.get("wrong"), int(a["t"]), int(a["t"])))
        out.append("INSERT INTO collation_answers (work, pair, user_id, label, style, wrong, created_at, updated_at) "
                   f"VALUES ({values}) ON CONFLICT (work, pair, user_id) DO UPDATE SET label = excluded.label, "
                   "style = excluded.style, wrong = excluded.wrong, updated_at = excluded.updated_at "
                   "WHERE excluded.updated_at > collation_answers.updated_at;")
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    who = parser.add_mutually_exclusive_group(required=True)
    who.add_argument("--user", help="the account the answers are recorded as")
    who.add_argument("--admin", action="store_true", help="the site's one admin account")
    parser.add_argument("--answers", type=Path, default=ANSWERS)
    where = parser.add_mutually_exclusive_group()
    where.add_argument("--send", action="store_true", help="write to glyph-atlas-v3 on Cloudflare")
    where.add_argument("--local", action="store_true", help="write to the local glyph-atlas-v3")
    args = parser.parse_args()
    user = args.user
    if args.admin:
        found = admins()
        if len(found) != 1:
            sys.exit("not one admin; name the account with --user:\n" + "\n".join(f"  {r['id']}  {r['name']}" for r in found))
        user = found[0]["id"]
        print(f"recording as {found[0]['name']} ({user})")
    answers = json.loads(args.answers.read_text())
    sql = statements(answers, user)
    SQL.parent.mkdir(exist_ok=True)
    SQL.write_text("\n".join(sql) + "\n")
    print(f"{len(sql)} answers -> {SQL.relative_to(ROOT)}")
    if not (args.send or args.local):
        return
    done = wrangler("d1", "execute", "glyph-atlas-v3", "--remote" if args.send else "--local", "--yes", "--file", str(SQL))
    if done.returncode:
        sys.exit(done.stderr.strip() or done.stdout.strip())
    print(done.stdout.strip().splitlines()[-1] if done.stdout.strip() else "sent")


if __name__ == "__main__":
    main()
