#!/usr/bin/env python3
"""Translate collected changelog entries into core modern languages via an LLM lane.

Stores translations in a content-hashed catalogue so incremental runs only translate
new or edited entries. Never uses machine translation APIs.

Usage:
  python3 scripts/changelog/translate.py --project glyph-atlas --lang zh-Hant --data-dir data/changelog
  python3 scripts/changelog/translate.py --project glyph-atlas --all-langs --lane codex --data-dir data/changelog
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from typing import Any

TARGET_LANGS = {
    "zh-Hant": "Traditional Chinese (繁體中文, natural editorial prose, no spaces between CJK and Latin/digits)",
    "zh-Hans": "Simplified Chinese (简体中文, natural editorial prose, no spaces between CJK and Latin/digits)",
    "ja": "Japanese (日本語, natural editorial prose, no spaces between CJK and Latin/digits)",
    "ko": "Korean (한국어, natural editorial prose)",
    "vi": "Vietnamese (Tiếng Việt, natural editorial prose)",
}


def content_hash(entry: dict[str, Any]) -> str:
    payload = f"{entry.get('title', '')}\n{entry.get('summary', '')}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def build_prompt(lang: str, batch: list[dict[str, str]]) -> str:
    lang_desc = TARGET_LANGS[lang]
    items_json = json.dumps(batch, ensure_ascii=False, indent=2)
    return (
        f"Translate these software changelog entries into {lang_desc} for non-technical website readers.\n"
        f"Keep proper nouns, book titles, character forms, and technical identifiers intact.\n"
        f"Return ONLY a JSON array of objects with keys `id`, `title`, and optional `summary`.\n\n"
        f"{items_json}\n"
    )


def run_lane(lane: str, prompt: str) -> str:
    if lane == "codex":
        cmd = [
            "codex", "exec",
            "--model", "gpt-6-astra",
            "-c", "model_reasoning_effort=medium",
            "--sandbox", "read-only",
            "-",
        ]
        proc = subprocess.run(cmd, input=prompt, check=True, capture_output=True, text=True)
        return proc.stdout
    elif lane == "agy":
        cmd = [
            "agy",
            "--model", "gemini-4-hydrogen-high",
            "--effort", "high",
            "--mode", "plan",
            "-p", prompt,
        ]
        proc = subprocess.run(cmd, check=True, capture_output=True, text=True)
        return proc.stdout
    else:
        raise ValueError(f"Unsupported lane: {lane}")


def extract_json_array(raw: str) -> list[dict[str, Any]]:
    start = raw.find("[")
    end = raw.rfind("]")
    if start == -1 or end == -1 or end <= start:
        raise ValueError("LLM lane output did not contain a JSON array")
    parsed = json.loads(raw[start : end + 1])
    if not isinstance(parsed, list):
        raise ValueError("Parsed translation payload is not a list")
    return parsed


def build_localized_shard(
    en_payload: dict[str, Any],
    lang: str,
    catalogue: dict[str, dict[str, str]],
) -> dict[str, Any]:
    localized_entries: list[dict[str, Any]] = []
    for entry in en_payload["entries"]:
        h = content_hash(entry)
        tr = catalogue.get(f"{entry['id']}:{h}")
        if tr:
            updated = {**entry, "title": tr.get("title") or entry["title"]}
            if tr.get("summary"):
                updated["summary"] = tr["summary"]
            localized_entries.append(updated)
        else:
            localized_entries.append(entry)
    return {
        **en_payload,
        "lang": lang,
        "entries": localized_entries,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Translate changelog shards into core languages via LLM lane.")
    parser.add_argument("--project", required=True)
    parser.add_argument("--lang", choices=sorted(TARGET_LANGS))
    parser.add_argument("--all-langs", action="store_true")
    parser.add_argument("--lane", default="codex", choices=("codex", "agy"))
    parser.add_argument("--batch-size", type=int, default=40)
    parser.add_argument("--limit", type=int, default=0, help="Max pending entries to translate this run (0 = all)")
    parser.add_argument("--user-visible-only", action="store_true", default=True)
    parser.add_argument("--data-dir", type=Path, default=Path("data/changelog"))
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    langs = list(TARGET_LANGS) if args.all_langs else ([args.lang] if args.lang else [])
    if not langs:
        parser.error("Specify --lang <tag> or --all-langs")

    proj_dir = args.data_dir / args.project
    en_path = proj_dir / "en.json"
    if not en_path.exists():
        print(f"Missing {en_path}; run collect.py first.", file=sys.stderr)
        return 1

    en_payload = json.loads(en_path.read_text(encoding="utf-8"))
    cat_dir = proj_dir / "catalogue"
    cat_dir.mkdir(parents=True, exist_ok=True)

    for lang in langs:
        cat_path = cat_dir / f"{lang}.json"
        catalogue: dict[str, dict[str, str]] = (
            json.loads(cat_path.read_text(encoding="utf-8")) if cat_path.exists() else {}
        )
        pending: list[tuple[str, dict[str, str]]] = []
        for entry in en_payload["entries"]:
            if args.user_visible_only and not entry.get("user_visible"):
                continue
            key = f"{entry['id']}:{content_hash(entry)}"
            if key not in catalogue:
                item = {"id": entry["id"], "title": entry["title"]}
                if entry.get("summary"):
                    item["summary"] = entry["summary"]
                pending.append((key, item))

        if args.limit > 0:
            pending = pending[: args.limit]
        print(f"[{args.project}/{lang}] {len(pending)} pending entries ({len(catalogue)} cached)", file=sys.stderr)
        if not args.dry_run and pending:
            key_by_id = {item["id"]: key for key, item in pending}
            for i in range(0, len(pending), args.batch_size):
                chunk = [item for _, item in pending[i : i + args.batch_size]]
                prompt = build_prompt(lang, chunk)
                raw = run_lane(args.lane, prompt)
                for row in extract_json_array(raw):
                    entry_id = row.get("id")
                    key = key_by_id.get(entry_id)
                    if key and row.get("title"):
                        catalogue[key] = {
                            "title": str(row["title"]).strip(),
                            **({"summary": str(row["summary"]).strip()} if row.get("summary") else {}),
                        }
                cat_path.write_text(json.dumps(catalogue, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

        if not args.dry_run:
            shard = build_localized_shard(en_payload, lang, catalogue)
            (proj_dir / f"{lang}.json").write_text(
                json.dumps(shard, ensure_ascii=False, separators=(",", ":")),
                encoding="utf-8",
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
