#!/usr/bin/env python3
"""Collect every change of the public projects into structured changelog shards.

A change is a merged pull request, or a commit on the default branch that belongs to none.
Everything is read from GitHub, so no checkout is needed.

Usage:
  python3 scripts/changelog/collect.py --project glyph-atlas --out data/changelog
  python3 scripts/changelog/collect.py --all-projects --out data/changelog
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import tempfile
import time
from typing import Any

SUPPORTED_LANGS = ("en", "zh-Hant", "zh-Hans", "ja", "ko", "vi")

IGNORED_ACTORS = {
    "mkpoli",
    "coderabbitai",
    "coderabbit",
    "dependabot",
    "dependabot[bot]",
    "github-actions",
    "github-actions[bot]",
    "renovate",
    "renovate[bot]",
    "pre-commit-ci",
    "pre-commit-ci[bot]",
    "大肥魚",
    "大肥鱼",
    "肥魚",
    "肥鱼",
    "bigfatfish",
    "big fat fish",
    "fish-bot",
    "fishbot",
    "ids bot",
    "idsbot",
    "parenbot",
    "qqbot",
    "wecombot",
    "discordbot",
    "telegrambot",
    "heisenbridge",
    "claude",
    "codex",
    "copilot",
    "gemini",
    "bot",
    "ghost",
    "others",
    "other",
    "community",
    "users",
    "user",
    "maintainers",
    "reviewers",
}

NON_PERSON_WORDS = {
    "or", "the", "a", "an", "to", "for", "with", "from", "into", "using",
    "checks", "check", "metadata", "recording", "uncertainty", "component",
    "components", "pipeline", "script", "worker", "server", "client", "test",
    "tests", "ci", "api", "ui", "bot", "holding", "institution", "institutions",
    "unpublished", "another", "source", "sources", "name", "date", "file",
    "page", "line", "book", "entry", "item", "record", "issue", "commit",
    "branch", "version", "release", "room", "rooms", "users", "belong", "missing", "were", "was", "are",
}
DATE_OR_NUM_RE = re.compile(r"^(?:\d{4}-\d{2}-\d{2}|\d+)$")

DEFAULT_IDENTITIES_PATH = Path(__file__).resolve().parents[2] / "data" / "identities.json"


class IdentityResolver:
    """Resolve contributor names, handles, and aliases to canonical identities."""

    def __init__(self, identities: list[dict[str, Any]] | None = None) -> None:
        self._by_key: dict[str, dict[str, Any]] = {}
        for item in identities or []:
            self.register(item)

    def register(self, item: dict[str, Any]) -> None:
        canonical = str(item.get("canonical") or "").strip()
        if not canonical:
            return
        github = str(item.get("github") or "").strip().lstrip("@")
        account_id = str(item.get("account_id") or "").strip()
        maintainer = bool(item.get("maintainer", False))
        aliases = [str(a).strip() for a in (item.get("aliases") or []) if str(a).strip()]
        mxids = [str(m).strip() for m in (item.get("mxids") or []) if str(m).strip()]

        # Merge with any existing record matching canonical, github, account_id, or alias
        existing = self.resolve(canonical)
        if existing is None and github:
            existing = self.resolve(github)
        if existing is None and account_id:
            existing = self.resolve(account_id)
        if existing is None:
            for probe in (*aliases, *mxids):
                existing = self.resolve(probe)
                if existing is not None:
                    break

        if existing is not None and account_id and existing["account_id"] and existing["account_id"] != account_id:
            existing = None

        extra_keys: list[str] = []
        if existing is not None:
            record = existing
            if github:
                if not record["github"]:
                    record["github"] = github
                elif self._norm(github) != self._norm(record["github"]):
                    extra_keys.extend((github, f"@{github}"))
            if account_id:
                if not record["account_id"]:
                    record["account_id"] = account_id
                elif self._norm(account_id) != self._norm(record["account_id"]):
                    extra_keys.append(account_id)
            if maintainer:
                record["maintainer"] = True
            for a in (canonical, *aliases):
                if a and a not in record["aliases"]:
                    record["aliases"].append(a)
            for m in mxids:
                if m and m not in record["mxids"]:
                    record["mxids"].append(m)
        else:
            record = {
                "canonical": canonical,
                "github": github,
                "account_id": account_id,
                "maintainer": maintainer,
                "aliases": list(dict.fromkeys(aliases)),
                "mxids": list(dict.fromkeys(mxids)),
            }

        keys = [
            record["canonical"],
            record["github"],
            f"@{record['github']}" if record["github"] else "",
            record["account_id"],
            *record["aliases"],
            *record["mxids"],
            *extra_keys,
        ]
        for k in keys:
            norm = self._norm(k)
            if norm:
                self._by_key[norm] = record

    @staticmethod
    def _norm(value: str) -> str:
        s = value.strip()
        if not s:
            return ""
        s = s.removeprefix("https://github.com/").removeprefix("http://github.com/").removeprefix("github.com/")
        return s.lstrip("@").rstrip("/").casefold()

    def resolve(self, raw: str) -> dict[str, Any] | None:
        norm = self._norm(raw)
        return self._by_key.get(norm) if norm else None

    def canonical_credit(self, credit: dict[str, Any]) -> dict[str, Any] | None:
        """Canonicalize a credit dict using the identity DB; return None for maintainers."""
        name = str(credit.get("name") or "").strip()
        if not name:
            return None
        probes = [name]
        if credit.get("github"):
            probes.append(str(credit["github"]))
        if credit.get("user"):
            probes.append(str(credit["user"]))
        # Also try parenthetical alias if present, e.g. "クリス (Syzygy)" or "クリス (Syzygy"
        paren = re.search(r"\(([^)]+)\)?", name)
        if paren:
            probes.append(paren.group(1).strip())
            probes.append(name.split("(", 1)[0].strip())

        ident: dict[str, Any] | None = None
        for probe in probes:
            ident = self.resolve(probe)
            if ident is not None:
                break

        if ident is not None:
            if ident.get("maintainer"):
                return None
            out: dict[str, Any] = {
                "name": ident["canonical"],
                "kind": credit.get("kind") or ("github" if ident["github"] and name.startswith("@") else "community"),
            }
            if ident["github"]:
                out["github"] = ident["github"]
                out["href"] = f"https://github.com/{ident['github']}"
            elif credit.get("href"):
                out["href"] = str(credit["href"])
            if ident["account_id"]:
                out["user"] = ident["account_id"]
            elif credit.get("user"):
                out["user"] = str(credit["user"])
            return out

        out = {"name": name, "kind": str(credit.get("kind") or "community")}
        if credit.get("github"):
            out["github"] = str(credit["github"])
        if credit.get("href"):
            out["href"] = str(credit["href"])
        if credit.get("user"):
            out["user"] = str(credit["user"])
        return out


def load_identity_resolver(
    identities_path: Path | None = None,
    sqlite_db: Path | None = None,
) -> IdentityResolver:
    """Load canonical identities from data/identities.json and optionally merge fish-bot's SQLite DB."""
    path = identities_path or DEFAULT_IDENTITIES_PATH
    items: list[dict[str, Any]] = []
    if path.exists():
        data = json.loads(path.read_text(encoding="utf-8"))
        items.extend(data.get("identities") or [])

    resolver = IdentityResolver(items)
    if sqlite_db and sqlite_db.exists():
        conn = sqlite3.connect(str(sqlite_db))
        conn.row_factory = sqlite3.Row
        try:
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if "identities" in tables:
                cols = {r["name"] for r in conn.execute("PRAGMA table_info(identities)")}
                has_acc = "account_id" in cols
                sql = (
                    "SELECT canonical, github, account_id, aliases, mxids FROM identities"
                    if has_acc
                    else "SELECT canonical, github, '' AS account_id, aliases, mxids FROM identities"
                )
                for row in conn.execute(sql):
                    resolver.register({
                        "canonical": row["canonical"],
                        "github": row["github"],
                        "account_id": row["account_id"],
                        "aliases": json.loads(str(row["aliases"] or "[]")),
                        "mxids": json.loads(str(row["mxids"] or "[]")),
                    })
        finally:
            conn.close()
    return resolver


DEFAULT_RESOLVER = load_identity_resolver()

BRIDGE_ID_RE = re.compile(
    r"^(?:@?(?:qq|discord|telegram|tg|wecom|irc|matrix|line|kakao|slack)_[A-Za-z0-9_.:-]+|@[^:\s]+:[^\s]+)$",
    re.IGNORECASE,
)

CONVENTIONAL_RE = re.compile(
    r"^(?P<type>[a-zA-Z]+)(?:\((?P<scope>[^)]+)\))?(?P<bang>!)?:\s*(?P<rest>.+)$"
)
TRAILING_PR_REF_RE = re.compile(r"\s*\(#\d+\)\s*$")
HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
FENCED_BLOCK_RE = re.compile(r"```.*?```", re.DOTALL)
MD_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]+\)")
INLINE_CODE_RE = re.compile(r"`([^`]+)`")
BOLD_ITALIC_RE = re.compile(r"\*\*([^*]+)\*\*|__([^_]+)__|\*([^*]+)\*")

PARTICIPANTS_RE = re.compile(
    r"(?:^|\n)\s*(?:From the Matrix discussion[^\n]*?Participants:|Participants:)\s*([^\n]+)",
    re.IGNORECASE,
)
CREDIT_MENTION_RE = re.compile(
    r"(?:^|[\s(])(?:Suggested|Reported|Requested|Proposed|Flagged|Noticed|Spotted|Submitted)\s+by\s+([^\n.;)\]]+)"
    r"|(?:^|\n)\s*(?:Credits?|Thanks to|h/t)\s*:\s*([^\n.;)\]]+)",
    re.IGNORECASE,
)
ISSUE_REF_RE = re.compile(r"(?:Closes|Fixes|Resolves|Refs?)\s+#(\d+)|\(#(\d+)\)", re.IGNORECASE)

DATA_SCOPES = {
    "data", "corpora", "corpus", "roadmap", "cut", "cutting", "import", "importers",
    "dataset", "datasets", "export", "exports", "dictionary", "dictionaries",
    "ainu", "tangut", "khitan", "jurchen", "guangyun", "shuowen", "hng", "codh",
    "honkoku", "wikisource", "stemma", "catalogue", "catalog",
}

# Changes about costs, permissions or security are counted and never described.
WITHHELD_WORDS_RE = re.compile(
    r"\b(?:costs?|quotas?|spend(?:ing)?|billing|budgets?|auth|authenticat\w+|authoriz\w+|sign-?in|permissions?|"
    r"secrets?|credentials?|security|vulnerab\w+|exploit\w*|xss|csrf|ssrf|HTTP 402|402)\b"
    r"|\b(?:api|access|agent|bot|bearer|moderator|session)[ -]tokens?\b",
    re.IGNORECASE,
)
# Home folders, chat account IDs and mail addresses.
PRIVATE_TEXT_RE = re.compile(
    r"[/\\](?:home|Users)[/\\]\w+|(?<![\w/\\])[/\\]root(?:[/\\]|(?=\s|$))|(?<![\w/\\])~(?:\w+)?[/\\]"
    r"|@[\w.=/-]+:[\w-]+(?:\.[\w-]+)*|\b[\w.+-]+@[\w-]+(?:\.[a-z]{2,})+"
    r"|\b[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\b",
    re.IGNORECASE,
)
# Documents of standards bodies, such as L2/19-230R, IRG N2645 or WG2 N5100. Credits do not stand beside them.
DOCUMENT_RE = re.compile(r"\bL2/\d{2}-\d+|\b(?:IRG|WG ?2) ?N ?\d+", re.IGNORECASE)
SITE_TIMEZONE = timezone(timedelta(hours=9))

INTERNAL_TYPES = {"chore", "ci", "test", "tests", "refactor", "build", "style", "revert"}

GRAPHQL_MERGED_PRS = """
query($owner: String!, $name: String!, $cursor: String) {
  repository(owner: $owner, name: $name) {
    pullRequests(states: MERGED, first: 100, after: $cursor, orderBy: {field: UPDATED_AT, direction: DESC}) {
      pageInfo {
        hasNextPage
        endCursor
      }
      nodes {
        number
        title
        body
        url
        mergedAt
        mergeCommit {
          oid
        }
        author {
          login
        }
        labels(first: 10) {
          nodes {
            name
          }
        }
        closingIssuesReferences(first: 10) {
          nodes {
            number
            title
            body
            author {
              login
            }
          }
        }
      }
    }
  }
}
"""


GRAPHQL_VISIBILITY = """
query($owner: String!, $name: String!) {
  repository(owner: $owner, name: $name) {
    visibility
  }
}
"""

GRAPHQL_COMMIT_PULLS = """
query($owner: String!, $name: String!) {
  repository(owner: $owner, name: $name) {
%s
  }
}
"""
GRAPHQL_ONE_COMMIT_PULLS = (
    '    c%d: object(oid: "%s") { ... on Commit { associatedPullRequests(first: 50) '
    "{ nodes { merged repository { nameWithOwner } } } } }"
)


def site_date(timestamp: str) -> str:
    """The day of a change in Japan, where the sites count their days."""
    if not timestamp:
        return ""
    return datetime.fromisoformat(timestamp).astimezone(SITE_TIMEZONE).strftime("%Y-%m-%d")


def _strip_markdown(text: str) -> str:
    text = HTML_COMMENT_RE.sub("", text)
    text = FENCED_BLOCK_RE.sub("", text)
    text = MD_LINK_RE.sub(r"\1", text)
    text = INLINE_CODE_RE.sub(r"\1", text)
    text = BOLD_ITALIC_RE.sub(lambda m: m.group(1) or m.group(2) or m.group(3) or "", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def classify_change(raw_title: str, labels: list[str] | None = None) -> tuple[str, str | None, str, bool]:
    """Return (kind, scope, clean_title, user_visible)."""
    title = TRAILING_PR_REF_RE.sub("", raw_title.strip()).strip()
    # Strip repeated trailing (#123) refs like "(#2147) (#2179)"
    while TRAILING_PR_REF_RE.search(title):
        title = TRAILING_PR_REF_RE.sub("", title).strip()

    commit_type = ""
    scope: str | None = None
    body_title = title

    m = CONVENTIONAL_RE.match(title)
    if m:
        commit_type = m.group("type").lower()
        scope = (m.group("scope") or "").strip().lower() or None
        body_title = m.group("rest").strip()

    if body_title and body_title[0].islower():
        # Capitalize leading ASCII word without touching CJK or mixed identifiers like han2ids
        first_word = body_title.split(" ", 1)[0]
        if first_word.isascii() and all(ch.isalpha() or ch == "-" for ch in first_word):
            body_title = body_title[0].upper() + body_title[1:]

    label_set = {lbl.lower() for lbl in (labels or [])}

    if commit_type in INTERNAL_TYPES:
        kind = "internal"
        user_visible = False
    elif scope in DATA_SCOPES or "data" in label_set or "corpora" in label_set:
        kind = "data"
        user_visible = True
    elif commit_type == "perf":
        kind = "perf"
        user_visible = True
    elif commit_type == "docs" or "documentation" in label_set:
        kind = "docs"
        user_visible = True
    elif commit_type == "fix" or "bug" in label_set:
        kind = "fix"
        user_visible = True
    elif commit_type == "feat" or "enhancement" in label_set:
        kind = "feat"
        user_visible = True
    else:
        kind = "feat"
        user_visible = True

    return kind, scope, body_title or title, user_visible


def extract_summary(body: str, max_chars: int = 240) -> str:
    """Extract a clean 1-2 sentence user-facing summary from a PR body."""
    if not body:
        return ""
    cleaned = HTML_COMMENT_RE.sub("", body)
    cleaned = FENCED_BLOCK_RE.sub("", cleaned)

    # Prefer **TL;DR:** line, then ELI5 section
    tldr = re.search(r"(?:^|\n)\s*(?:\*\*TL;DR:?\*\*|#{1,3}\s*TL;DR)\s*([^\n]+)", cleaned, re.IGNORECASE)
    candidate = ""
    if tldr:
        candidate = _strip_markdown(tldr.group(1))
    else:
        eli5 = re.search(
            r"(?:^|\n)\s*(?:#{1,3}\s*ELI5|\*\*ELI5:?\*\*)\s*\n*([^\n#]+)",
            cleaned,
            re.IGNORECASE,
        )
        if eli5:
            candidate = _strip_markdown(eli5.group(1))

    if not candidate:
        return ""

    # Trim trailing issue refs and clamp cleanly at sentence boundary
    candidate = re.sub(r"\s*\(#\d+\)\.?\s*$", ".", candidate).strip()
    if len(candidate) <= max_chars:
        return candidate
    cut = candidate[:max_chars]
    last_stop = max(cut.rfind(". "), cut.rfind("。"), cut.rfind("; "))
    if last_stop > max_chars // 2:
        return cut[: last_stop + 1].strip()
    return cut.rsplit(" ", 1)[0].rstrip(",;:") + "…"


def _sanitize_credit_name(
    raw: str,
    resolver: IdentityResolver | None = None,
) -> dict[str, Any] | None:
    """Validate, resolve aliases, and classify a single credit candidate or return None."""
    active_resolver = resolver or DEFAULT_RESOLVER
    cleaned = re.sub(r"[\u200e\u200f\u2066-\u2069]", "", raw)

    # Check if raw text contains a parenthetical MXID or alias we can resolve directly
    paren_match = re.search(r"\(([^)]*)(?:\)|$)", cleaned)
    paren_inner = paren_match.group(1).strip() if paren_match else ""
    if paren_inner:
        by_paren = active_resolver.resolve(paren_inner)
        if by_paren is not None:
            return active_resolver.canonical_credit({"name": by_paren["canonical"], "kind": "community"})

    # Strip parenthetical Matrix MXIDs, code handles, or dangling unclosed parens
    cleaned = re.sub(r"\s*\(@[^)]*(?:\)|$)", "", cleaned)
    cleaned = re.sub(r"\s*\(`[^)]*(?:\)|$)", "", cleaned)
    cleaned = cleaned.rstrip(" .,;:")
    if "(" in cleaned:
        # Strip trailing ASCII parenthetical glosses like "クリス (Syzygy)" or dangling "porges (gəorgə"
        before_paren = cleaned.split("(", 1)[0].strip()
        if before_paren and (")" not in cleaned or re.search(r"\([^)]*\)\s*$", cleaned)):
            cleaned = before_paren

    name = cleaned.strip().strip(".,;:!?\"'()[]<>`*")
    if not name or len(name) > 40 or "`" in name:
        return None
    if BRIDGE_ID_RE.match(name) or DATE_OR_NUM_RE.match(name) or PRIVATE_TEXT_RE.search(name):
        return None
    lowered = name.lstrip("@").lower()
    if (
        lowered in IGNORED_ACTORS
        or "まくぽり" in lowered
        or lowered.endswith("[bot]")
        or lowered.endswith("-bot")
        or lowered.endswith(" bot")
        or lowered.endswith("bot") and lowered.isascii() and len(lowered) <= 16
    ):
        return None
    # Reject URLs or English prose fragments
    if "://" in name or "/" in name or len(name.split()) > 4:
        return None
    words = [w.lower() for w in re.findall(r"[A-Za-z]+", name)]
    if words and any(w in NON_PERSON_WORDS for w in words):
        return None

    if name.startswith("@"):
        handle = name[1:]
        if re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})", handle):
            candidate: dict[str, Any] = {
                "name": f"@{handle}",
                "kind": "github",
                "github": handle,
                "href": f"https://github.com/{handle}",
            }
            return active_resolver.canonical_credit(candidate)
        if re.fullmatch(r"[A-Za-z0-9_.-]{1,39}", handle):
            return active_resolver.canonical_credit({"name": f"@{handle}", "kind": "community"})
        return None
    return active_resolver.canonical_credit({"name": name, "kind": "community"})


def _credit_key(credit: dict[str, Any]) -> str:
    if credit.get("user"):
        return f"u:{credit['user']}"
    if credit.get("github"):
        return f"n:{str(credit['github']).lstrip('@').casefold()}"
    return f"n:{str(credit.get('name') or '').lstrip('@').casefold()}"


def _merge_credit(found: dict[str, dict[str, Any]], credit: dict[str, Any]) -> None:
    key = _credit_key(credit)
    existing = found.get(key)
    if existing is None:
        found[key] = dict(credit)
        return
    if existing.get("kind") != "github" and credit.get("kind") == "github":
        existing["kind"] = "github"
        if not existing.get("user") and credit.get("name", "").startswith("@"):
            existing["name"] = credit["name"]
    for field in ("user", "github", "href"):
        if not existing.get(field) and credit.get(field):
            existing[field] = credit[field]


def _split_credit_list(raw: str) -> list[str]:
    # Stop at trailing metadata clauses like "in #zh" or "on 2026-12-11"
    raw = re.split(r"\s+(?:in|on|via|from)\s+", raw, maxsplit=1)[0]
    # A bracket left open by the match holds the place and date of the request.
    raw = re.sub(r"\([^()]*$", "", raw)
    parts = re.split(r"(?:[,，、&]+|\band\b)(?![^()]*\))", raw)
    return [p.strip() for p in parts if p.strip()]


def extract_credits(
    pr_body: str,
    closing_issues: list[dict[str, Any]] | None = None,
    resolver: IdentityResolver | None = None,
) -> list[dict[str, Any]]:
    """Extract sanitized, alias-deduplicated suggester/reporter credits from linked issues and PR body."""
    found: dict[str, dict[str, Any]] = {}

    for issue in closing_issues or []:
        author = ((issue.get("author") or {}).get("login") or "").strip()
        if author:
            sanitized = _sanitize_credit_name(f"@{author}", resolver)
            if sanitized:
                _merge_credit(found, sanitized)
        issue_body = issue.get("body") or ""
        for match in PARTICIPANTS_RE.finditer(issue_body):
            for token in _split_credit_list(match.group(1)):
                sanitized = _sanitize_credit_name(token, resolver)
                if sanitized:
                    _merge_credit(found, sanitized)

    cleaned_pr = HTML_COMMENT_RE.sub("", pr_body or "")
    cleaned_pr = FENCED_BLOCK_RE.sub("", cleaned_pr)
    for match in CREDIT_MENTION_RE.finditer(cleaned_pr):
        segment = match.group(1) or match.group(2) or ""
        for token in _split_credit_list(segment):
            sanitized = _sanitize_credit_name(token, resolver)
            if sanitized:
                _merge_credit(found, sanitized)

    return list(found.values())


def extract_issue_numbers(pr_title: str, pr_body: str, closing_issues: list[dict[str, Any]] | None = None) -> list[int]:
    nums: set[int] = set()
    for issue in closing_issues or []:
        if isinstance(issue.get("number"), int):
            nums.add(issue["number"])
    for text in (pr_title or "", pr_body or ""):
        for m in ISSUE_REF_RE.finditer(text):
            val = m.group(1) or m.group(2)
            if val:
                nums.add(int(val))
    return sorted(nums)


def pr_to_entry(
    project_id: str,
    repo: str,
    pr: dict[str, Any],
    resolver: IdentityResolver | None = None,
) -> dict[str, Any]:
    number = int(pr["number"])
    raw_title = pr.get("title") or ""
    body = pr.get("body") or ""
    merged_at = pr.get("mergedAt") or ""
    date = site_date(merged_at)
    labels = [n["name"] for n in ((pr.get("labels") or {}).get("nodes") or []) if n and n.get("name")]
    closing_issues = [n for n in ((pr.get("closingIssuesReferences") or {}).get("nodes") or []) if n]

    kind, scope, title, user_visible = classify_change(raw_title, labels)
    summary = extract_summary(body)
    credits = extract_credits(body, closing_issues, resolver)
    issues = [n for n in extract_issue_numbers(raw_title, body, closing_issues) if n != number]

    merge_oid = ((pr.get("mergeCommit") or {}).get("oid") or "")[:9]
    entry: dict[str, Any] = {
        "id": f"{project_id}#{number}",
        "project": project_id,
        "repo": repo,
        "date": date,
        "timestamp": merged_at,
        "kind": kind,
        "user_visible": user_visible,
        "source": "pr",
        "pr": number,
        "href": pr.get("url") or f"https://github.com/{repo}/pull/{number}",
        "title": title,
        "credits": credits,
    }
    if summary:
        entry["summary"] = summary
    if scope:
        entry["scope"] = scope
    if merge_oid:
        entry["commits"] = [merge_oid]
    if issues:
        entry["issues"] = issues
    return entry


def group_pre_pr_commits(
    project_id: str,
    repo: str,
    commits: list[dict[str, str]],
) -> list[dict[str, Any]]:
    """Group pre-PR git commits by (date, kind, scope) into readable changelog entries."""
    buckets: dict[tuple[str, str, str], list[dict[str, Any]]] = defaultdict(list)
    for commit in commits:
        subject = (commit.get("subject") or "").strip()
        if not subject:
            continue
        kind, scope, clean_title, user_visible = classify_change(subject)
        date = site_date(commit.get("timestamp") or "")
        if not date:
            continue
        buckets[(date, kind, scope or "")].append({
            "sha": commit["sha"][:9],
            "timestamp": commit["timestamp"],
            "title": clean_title,
            "user_visible": user_visible,
        })

    entries: list[dict[str, Any]] = []
    used: set[str] = set()
    for (date, kind, scope), items in sorted(buckets.items(), key=lambda kv: (kv[0][0], kv[1][0]["timestamp"])):
        shas = [it["sha"] for it in items]
        lead = items[0]
        last = items[-1]
        if len(items) == 1:
            title = lead["title"]
            summary = ""
            href = f"https://github.com/{repo}/commit/{lead['sha']}"
        else:
            title = f"{lead['title']} (+{len(items) - 1} more)"
            extras = [it["title"] for it in items[1:5]]
            if len(items) > 5:
                extras.append(f"and {len(items) - 5} more commits")
            summary = "Also: " + "; ".join(extras) + "."
            href = f"https://github.com/{repo}/compare/{lead['sha']}~1...{last['sha']}"

        slug = scope or kind
        while f"{date}-{slug}" in used:
            slug = f"{slug}-{kind}"
        used.add(f"{date}-{slug}")
        entry: dict[str, Any] = {
            "id": f"{project_id}@pre-{date}-{slug}",
            "project": project_id,
            "repo": repo,
            "date": date,
            "timestamp": last["timestamp"],
            "kind": kind,
            "user_visible": any(it["user_visible"] for it in items),
            "source": "pre-pr",
            "commits": shas,
            "href": href,
            "title": title,
            "credits": [],
        }
        if summary:
            entry["summary"] = summary
        if scope:
            entry["scope"] = scope
        entries.append(entry)
    return entries


def commit_to_entry(project_id: str, repo: str, commit: dict[str, str]) -> dict[str, Any]:
    """One entry for a commit that reached the default branch without a pull request."""
    kind, scope, title, user_visible = classify_change(commit["subject"])
    entry: dict[str, Any] = {
        "id": f"{project_id}@{commit['sha'][:9]}",
        "project": project_id,
        "repo": repo,
        "date": site_date(commit["timestamp"]),
        "timestamp": commit["timestamp"],
        "kind": kind,
        "user_visible": user_visible,
        "source": "direct",
        "commits": [commit["sha"][:9]],
        "href": f"https://github.com/{repo}/commit/{commit['sha']}",
        "title": title,
        "credits": [],
    }
    if scope:
        entry["scope"] = scope
    return entry


def is_withheld(entry: dict[str, Any], decisions: dict[str, bool], raw_title: str = "") -> bool:
    """Whether an entry is only counted. A decision made by a person goes before the word list.

    `raw_title` still has the type of the change, such as `security:`, which the title has lost.
    """
    text = f"{entry.get('title') or ''}\n{entry.get('summary') or ''}\n{entry.get('scope') or ''}\n{raw_title}"
    names = "\n".join(c.get("name") or "" for c in entry.get("credits") or [])
    if PRIVATE_TEXT_RE.search(f"{text}\n{names}"):
        return True
    decided = decisions.get(entry["id"])
    return bool(WITHHELD_WORDS_RE.search(text)) if decided is None else decided


def apply_overrides(
    entries: list[dict[str, Any]],
    project_id: str,
    overrides: dict[str, Any],
    resolver: IdentityResolver | None = None,
) -> list[dict[str, Any]]:
    """Apply manual overrides (credits, title, summary, kind, user_visible, extra_entries)."""
    active_resolver = resolver or DEFAULT_RESOLVER
    entry_overrides = overrides.get("entries") or {}
    out: list[dict[str, Any]] = []
    for entry in entries:
        patch = entry_overrides.get(entry["id"])
        if patch:
            if patch.get("hidden"):
                continue
            entry = {**entry}
            for field in ("title", "summary", "kind", "user_visible", "scope", "milestone_id"):
                if field in patch:
                    entry[field] = patch[field]
            if "credits" in patch:
                deduped: dict[str, dict[str, Any]] = {}
                for credit in patch["credits"]:
                    resolved = active_resolver.canonical_credit(credit)
                    if resolved:
                        _merge_credit(deduped, resolved)
                entry["credits"] = list(deduped.values())
            elif "add_credits" in patch:
                deduped = {}
                for credit in [*entry.get("credits", []), *patch["add_credits"]]:
                    resolved = active_resolver.canonical_credit(credit)
                    if resolved:
                        _merge_credit(deduped, resolved)
                entry["credits"] = list(deduped.values())
        out.append(entry)

    for extra in overrides.get("extra_entries") or []:
        if extra.get("project") == project_id:
            out.append(extra)

    out.sort(key=lambda e: (e.get("timestamp") or e.get("date") or "", e.get("id") or ""), reverse=True)
    return out


def graphql(query: str, repo: str, cursor: str | None = None) -> dict[str, Any]:
    owner, name = repo.split("/", 1)
    cmd = ["gh", "api", "graphql", "-f", f"query={query}", "-f", f"owner={owner}", "-f", f"name={name}"]
    if cursor:
        cmd.extend(["-f", f"cursor={cursor}"])
    for attempt in range(4):
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode == 0:
            return json.loads(proc.stdout)["data"]["repository"]
        if attempt < 3:
            time.sleep(2 ** attempt)
    raise subprocess.CalledProcessError(proc.returncode, cmd, proc.stdout, proc.stderr)


def fetch_merged_prs(repo: str) -> list[dict[str, Any]]:
    prs: list[dict[str, Any]] = []
    cursor: str | None = None
    while True:
        conn = graphql(GRAPHQL_MERGED_PRS, repo, cursor)["pullRequests"]
        prs.extend(node for node in conn["nodes"] if node and node.get("mergedAt"))
        if not conn["pageInfo"]["hasNextPage"]:
            return prs
        cursor = conn["pageInfo"]["endCursor"]


def commits_outside_merges(history: list[dict[str, Any]], merge_oids: set[str]) -> list[dict[str, str]]:
    """Commits that no pull request's merge commit brought in, without merges, oldest first.

    `history` starts at the head of the default branch. Each commit of the main line brings in
    what was not reachable before it.
    """
    by_sha = {c["sha"]: c for c in history}
    line: list[str] = []
    sha = history[0]["sha"] if history else None
    while sha:
        line.append(sha)
        parents = by_sha[sha]["parents"]
        sha = parents[0] if parents else None
    seen: set[str] = set()
    found: list[dict[str, str]] = []
    for tip in reversed(line):
        stack = [tip]
        while stack:
            sha = stack.pop()
            if sha in seen:
                continue
            seen.add(sha)
            commit = by_sha[sha]
            stack.extend(commit["parents"])
            if tip not in merge_oids and len(commit["parents"]) < 2:
                found.append({k: commit[k] for k in ("sha", "timestamp", "subject")})
    return sorted(found, key=lambda c: (c["timestamp"], c["sha"]))


def belongs_to_pr(repo: str, commit: dict[str, Any]) -> bool:
    return any(
        p["merged"] and p["repository"]["nameWithOwner"].casefold() == repo.casefold()
        for p in commit["associatedPullRequests"]["nodes"]
    )


def drop_commits_of_prs(repo: str, commits: list[dict[str, str]], size: int = 40) -> list[dict[str, str]]:
    """Ask GitHub about each commit, since a rebased pull request leaves several commits and one merge commit."""
    kept: list[dict[str, str]] = []
    for start in range(0, len(commits), size):
        batch = commits[start:start + size]
        fields = "\n".join(GRAPHQL_ONE_COMMIT_PULLS % (i, c["sha"]) for i, c in enumerate(batch))
        answer = graphql(GRAPHQL_COMMIT_PULLS % fields, repo)
        kept.extend(c for i, c in enumerate(batch) if not belongs_to_pr(repo, answer[f"c{i}"]))
    return kept


def fetch_history(repo: str) -> list[dict[str, Any]]:
    """The commits of the default branch, head first; refuse a repository that is not public."""
    if graphql(GRAPHQL_VISIBILITY, repo)["visibility"] != "PUBLIC":
        raise ValueError(f"{repo} is not public")
    env = {
        **os.environ, "TZ": "UTC", "GIT_NO_LAZY_FETCH": "1",
        # Background upkeep would still write while the folder is removed.
        "GIT_CONFIG_COUNT": "2",
        "GIT_CONFIG_KEY_0": "maintenance.auto", "GIT_CONFIG_VALUE_0": "false",
        "GIT_CONFIG_KEY_1": "gc.auto", "GIT_CONFIG_VALUE_1": "0",
    }
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        # Commits only, without trees and files.
        subprocess.run(
            ["git", "clone", "--quiet", "--bare", "--filter=tree:0", "--single-branch",
             f"https://github.com/{repo}.git", folder],
            check=True, env=env,
        )
        log = subprocess.run(
            ["git", "-C", folder, "log", "--topo-order", "--date=format-local:%Y-%m-%dT%H:%M:%SZ",
             "--format=%H%x1f%P%x1f%cd%x1f%s"],
            check=True, capture_output=True, text=True, env=env,
        ).stdout
    rows = (row.split("\x1f", 3) for row in log.split("\n") if row)
    return [
        {"sha": sha, "parents": parents.split(), "timestamp": at, "subject": subject or f"Commit {sha[:9]}"}
        for sha, parents, at, subject in rows
    ]


def summarize_project(
    project_meta: dict[str, Any], entries: list[dict[str, Any]], withheld: int = 0
) -> dict[str, Any]:
    credit_counts: Counter[str] = Counter()
    credit_meta: dict[str, dict[str, Any]] = {}
    for e in entries:
        for c in e.get("credits") or []:
            key = _credit_key(c)
            credit_counts[key] += 1
            _merge_credit(credit_meta, c)

    top_credits = [
        {**credit_meta[key], "count": count}
        for key, count in credit_counts.most_common(30)
    ]
    dates = [e["date"] for e in entries if e.get("date")]
    return {
        "id": project_meta["id"],
        "repo": project_meta["repo"],
        "name": project_meta["name"],
        "site": project_meta.get("site"),
        "founded": project_meta.get("founded") or (min(dates) if dates else None),
        "latest": max(dates) if dates else None,
        "totals": {
            "all": len(entries),
            "user_visible": sum(1 for e in entries if e.get("user_visible")),
            "internal": sum(1 for e in entries if not e.get("user_visible")),
            "prs": sum(1 for e in entries if e.get("source") == "pr"),
            "pre_pr": sum(1 for e in entries if e.get("source") == "pre-pr"),
            "direct": sum(1 for e in entries if e.get("source") == "direct"),
            "withheld": withheld,
            "credits": len(credit_counts),
        },
        "top_credits": top_credits,
    }


def apply_name_wishes(entry: dict[str, Any], names: dict[str, str | None]) -> dict[str, Any]:
    """Write people as they wish: under another name, or, with None, not among the credits."""
    if not names:
        return entry
    entry = {**entry}
    credits: dict[str, dict[str, Any]] = {}
    for credit in entry.get("credits") or []:
        name = names.get(credit["name"], credit["name"])
        if name:
            _merge_credit(credits, {**credit, "name": name})
    entry["credits"] = list(credits.values())
    for field in ("title", "summary"):
        for old, new in names.items():
            if new and entry.get(field):
                entry[field] = entry[field].replace(old, new)
    return entry


def names_a_hidden_person(entry: dict[str, Any], names: dict[str, str | None]) -> bool:
    text = f"{entry.get('title') or ''}\n{entry.get('summary') or ''}"
    return any(new is None and old in text for old, new in names.items())


def update_translations(proj_dir: Path, meta: dict[str, Any], entries: list[dict[str, Any]]) -> None:
    """Bring the translated shards of an earlier run in line: what is no longer shown, or now
    stands for other commits, leaves them, and the names are those of this run."""
    shown = {e["id"]: e for e in entries}
    for path in proj_dir.glob("*.json"):
        if path.name == "en.json":
            continue
        shard = json.loads(path.read_text(encoding="utf-8"))
        shard["entries"] = [
            {**e, "credits": shown[e["id"]]["credits"]}
            for e in shard["entries"]
            if e["id"] in shown and e.get("commits") == shown[e["id"]].get("commits")
        ]
        shard["meta"] = meta
        path.write_text(json.dumps(shard, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def collect_project(
    project_meta: dict[str, Any],
    overrides: dict[str, Any],
    out_dir: Path,
    resolver: IdentityResolver | None = None,
    decisions: dict[str, bool] | None = None,
    names: dict[str, str | None] | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    project_id = project_meta["id"]
    repo = project_meta["repo"]

    history = fetch_history(repo)
    # A repository split out of another repeats its commits; they count where they were made.
    parent = project_meta.get("split_from")
    made_elsewhere = {(c["timestamp"], c["subject"]) for c in fetch_history(parent)} if parent else set()
    prs = fetch_merged_prs(repo)
    pr_entries = [pr_to_entry(project_id, repo, pr, resolver) for pr in prs]

    merge_oids = {pr["mergeCommit"]["oid"] for pr in prs if pr.get("mergeCommit")}
    commits = [
        c for c in commits_outside_merges(history, merge_oids)
        if (c["timestamp"], c["subject"]) not in made_elsewhere
    ]
    commits = drop_commits_of_prs(repo, commits)
    earliest_pr = min((e["timestamp"] for e in pr_entries), default=None)
    decided = decisions or {}
    collected = list(pr_entries)
    raw_titles = {e["id"]: pr.get("title") or "" for e, pr in zip(pr_entries, prs, strict=True)}
    early: list[dict[str, str]] = []
    for commit in commits:
        entry = commit_to_entry(project_id, repo, commit)
        raw_titles[entry["id"]] = commit["subject"]
        # An early commit is judged alone, since a group shows only some of its subjects.
        if (
            earliest_pr and commit["timestamp"] >= earliest_pr
            or entry["id"] in decided
            or is_withheld(entry, decided, commit["subject"])
        ):
            collected.append(entry)
        else:
            early.append(commit)
    collected.extend(group_pre_pr_commits(project_id, repo, early))

    # The words are checked both as collected and as overridden.
    held = {e["id"] for e in collected if is_withheld(e, decided, raw_titles.get(e["id"], ""))}
    entries = apply_overrides(collected, project_id, overrides, resolver)
    entries = [apply_name_wishes(e, names or {}) for e in entries]
    for entry in entries:
        if DOCUMENT_RE.search(f"{entry.get('title') or ''}\n{entry.get('summary') or ''}"):
            entry["credits"] = []
    held |= {e["id"] for e in entries if is_withheld(e, decided) or names_a_hidden_person(e, names or {})}
    withheld = [e for e in entries if e["id"] in held]
    entries = [e for e in entries if e["id"] not in held]
    generated_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    meta = summarize_project(project_meta, entries, len(withheld))

    proj_dir = out_dir / project_id
    proj_dir.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema_version": 1,
        "project": project_id,
        "lang": "en",
        "generated_at": generated_at,
        "meta": meta,
        "entries": entries,
    }
    (proj_dir / "en.json").write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    update_translations(proj_dir, meta, entries)
    return meta, withheld


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Collect multi-project changelog data from GitHub PRs and git history.")
    parser.add_argument("--project", help="Single project ID from projects.json")
    parser.add_argument("--all-projects", action="store_true", help="Collect all projects in projects.json")
    parser.add_argument("--out", type=Path, default=Path("data/changelog"), help="Output directory for changelog shards")
    parser.add_argument("--identities-db", type=Path, help="Optional fish-bot SQLite database with runtime identity aliases")
    parser.add_argument(
        "--decisions", type=Path,
        help='Private JSON: "entries" {id: true to withhold, false to show}, "names" {name: other name or null}',
    )
    parser.add_argument("--withheld-out", type=Path, help="Private file for the entries that are only counted")
    args = parser.parse_args(argv)
    for private in (args.decisions, args.withheld_out):
        if private and private.resolve().is_relative_to(args.out.resolve()):
            parser.error(f"{private} is inside the published folder")

    script_dir = Path(__file__).resolve().parent
    registry = json.loads((script_dir / "projects.json").read_text(encoding="utf-8"))
    overrides = json.loads((script_dir / "overrides.json").read_text(encoding="utf-8"))
    resolver = load_identity_resolver(sqlite_db=args.identities_db)
    decisions = json.loads(args.decisions.read_text(encoding="utf-8")) if args.decisions else {}
    withheld: list[dict[str, Any]] = []
    projects = registry["projects"]

    if args.project:
        selected = [p for p in projects if p["id"] == args.project]
        if not selected:
            print(f"Unknown project: {args.project}", file=sys.stderr)
            return 2
    elif args.all_projects:
        selected = projects
    else:
        parser.error("Specify --project <id> or --all-projects")

    args.out.mkdir(parents=True, exist_ok=True)
    manifest_path = args.out / "manifest.json"
    existing_manifest: dict[str, dict[str, Any]] = {}
    if manifest_path.exists():
        old = json.loads(manifest_path.read_text(encoding="utf-8"))
        for p in old.get("projects") or []:
            existing_manifest[p["id"]] = p

    for proj in selected:
        print(f"Collecting {proj['id']} ({proj['repo']})...", file=sys.stderr)
        meta, held = collect_project(proj, overrides, args.out, resolver, decisions.get("entries"), decisions.get("names"))
        withheld.extend(held)
        existing_manifest[proj["id"]] = meta
        t = meta["totals"]
        print(
            f"  -> {t['all']} entries ({t['prs']} PRs, {t['pre_pr']} pre-PR, {t['direct']} direct, {t['withheld']} withheld, "
            f"{t['user_visible']} user-visible, {t['credits']} credited contributors)",
            file=sys.stderr,
        )

    if args.withheld_out:
        args.withheld_out.write_text(json.dumps(withheld, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")

    ordered = [existing_manifest[p["id"]] for p in projects if p["id"] in existing_manifest]
    manifest = {
        "schema_version": 1,
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "languages": list(SUPPORTED_LANGS),
        "projects": ordered,
    }
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
