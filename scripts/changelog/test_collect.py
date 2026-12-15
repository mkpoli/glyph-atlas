"""Unit tests for the multi-project changelog collector."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import collect


def test_classify_change_conventional_and_data_scopes():
    kind, scope, title, visible = collect.classify_change(
        "feat(ocr): support han2ids v0.13-zitools (#2181)"
    )
    assert (kind, scope, title, visible) == ("feat", "ocr", "Support han2ids v0.13-zitools", True)

    kind, scope, title, visible = collect.classify_change(
        "fix(roadmap): remove guessed description from 全補切義玉篇廣韻 (#2185) (#2186)"
    )
    assert (kind, scope, title, visible) == ("data", "roadmap", "Remove guessed description from 全補切義玉篇廣韻", True)

    kind, scope, title, visible = collect.classify_change("chore(deps): bump vite to 7.1.7")
    assert (kind, scope, title, visible) == ("internal", "deps", "Bump vite to 7.1.7", False)

    kind, scope, title, visible = collect.classify_change("perf(cloudflare): edge-cache full book dating")
    assert (kind, scope, title, visible) == ("perf", "cloudflare", "Edge-cache full book dating", True)


def test_extract_summary_prefers_tldr_and_strips_coderabbit():
    body = """**TL;DR:** **Support** CJK Extension J characters across search and character pages (#2176).

```mermaid
flowchart LR
  A --> B
```

<!-- coderabbit-ai-generated:v1 -->
## Summary by CodeRabbit
* noise
<!-- end -->
"""
    assert collect.extract_summary(body) == "Support CJK Extension J characters across search and character pages."


def test_extract_credits_from_fish_bot_participants_and_github_and_blocks_bridge_ids():
    issue = {
        "number": 2185,
        "author": {"login": "mkpoli"},
        "body": (
            "## Notes\n\n---\n"
            "From the Matrix discussion in [#中文](https://matrix.to/#/!abc) on 2026-12-11. "
            "Participants: 千千结, 玄晖allen, 大肥魚, IDS bot (@idsbot:glyphatlas.org), "
            "parenbot (@parenbot:glyphatlas.org), mkpoli (@mkpoli:glyphatlas.org), "
            "qq_12345678, @discord_999:glyphatlas.org."
        ),
    }
    ext_issue = {
        "number": 2100,
        "author": {"login": "porges"},
        "body": "Please add keyboard shortcuts.",
    }
    pr_body = (
        "Suggested by @alice-dev and 宇宙微光. Reported by telegram_424242. "
        "Flagged by uncertainty or component checks."
    )

    credits = collect.extract_credits(pr_body, [issue, ext_issue])
    names = [(c["name"], c["kind"]) for c in credits]
    assert ("千千结", "community") in names
    assert ("玄晖allen", "community") in names
    assert ("@porges", "github") in names
    assert ("@alice-dev", "github") in names
    assert ("宇宙微光", "community") in names
    # Bots, maintainer, prose fragments, and raw bridge IDs must never appear
    for c in credits:
        assert "qq_" not in c["name"]
        assert "discord_" not in c["name"]
        assert "telegram_" not in c["name"]
        assert "大肥魚" not in c["name"]
        assert "mkpoli" not in c["name"]
        assert "idsbot" not in c["name"].lower()
        assert "parenbot" not in c["name"].lower()
        assert "uncertainty" not in c["name"].lower()


def test_group_pre_pr_commits_by_day_and_scope():
    commits = [
        {"sha": "262a668ee111", "timestamp": "2026-09-11T09:00:00Z", "subject": "chore: set up Python project"},
        {"sha": "93433c64e222", "timestamp": "2026-09-11T10:00:00Z", "subject": "feat(schema): define record models"},
        {"sha": "bd7e2be2a333", "timestamp": "2026-09-11T11:00:00Z", "subject": "feat(schema): add typed tables"},
    ]
    entries = collect.group_pre_pr_commits("glyph-atlas", "mkpoli/glyph-atlas", commits)
    assert len(entries) == 2
    schema_entry = [e for e in entries if e.get("scope") == "schema"][0]
    assert schema_entry["source"] == "pre-pr"
    assert schema_entry["commits"] == ["93433c64e", "bd7e2be2a"]
    assert "(+1 more)" in schema_entry["title"]
    assert "compare/93433c64e~1...bd7e2be2a" in schema_entry["href"]
    assert schema_entry["user_visible"] is True

    chore_entry = [e for e in entries if e["kind"] == "internal"][0]
    assert chore_entry["user_visible"] is False


def test_apply_overrides_merges_credits_and_extra_entries():
    entries = [
        {
            "id": "glyph-atlas#100",
            "project": "glyph-atlas",
            "repo": "mkpoli/glyph-atlas",
            "date": "2026-10-01",
            "timestamp": "2026-10-01T12:00:00Z",
            "kind": "feat",
            "user_visible": True,
            "source": "pr",
            "pr": 100,
            "href": "https://github.com/mkpoli/glyph-atlas/pull/100",
            "title": "Add dark mode",
            "credits": [{"name": "Alice", "kind": "community"}],
        }
    ]
    overrides = {
        "entries": {
            "glyph-atlas#100": {
                "add_credits": [{"name": "@bob", "kind": "github", "href": "https://github.com/bob"}],
            }
        },
        "extra_entries": [
            {
                "id": "glyph-atlas@manual-launch",
                "project": "glyph-atlas",
                "repo": "mkpoli/glyph-atlas",
                "date": "2026-09-11",
                "timestamp": "2026-09-11T00:00:00Z",
                "kind": "feat",
                "user_visible": True,
                "source": "pre-pr",
                "href": "https://github.com/mkpoli/glyph-atlas",
                "title": "Project founded",
                "credits": [],
            }
        ],
    }
    merged = collect.apply_overrides(entries, "glyph-atlas", overrides)
    assert len(merged) == 2
    assert merged[0]["id"] == "glyph-atlas#100"
    assert len(merged[0]["credits"]) == 2
    assert merged[1]["id"] == "glyph-atlas@manual-launch"


def test_extract_credits_dedupes_aliases_and_strips_parentheticals():
    issue = {
        "number": 2201,
        "author": {"login": "syzygyyuan"},
        "body": (
            "From the Matrix discussion in [#中文](https://matrix.to/#/!abc) on 2026-12-12. "
            "Participants: クリス, クリス (Syzygy), NGWU YOH, Misura, 千千結, 雀師, porges (gəorgə), holding institutions."
        ),
    }
    pr_body = "Suggested by @qqj-jj and 苑師."
    credits = collect.extract_credits(pr_body, [issue])
    by_name = {c["name"]: c for c in credits}

    assert set(by_name) == {"Syzygy", "Misura", "千千结", "小隹", "porges"}
    assert by_name["Syzygy"]["user"] == "e75fdfb0-fbeb-435b-8762-7b009c718a28"
    assert by_name["Syzygy"]["github"] == "syzygyyuan"
    assert by_name["Syzygy"]["href"] == "https://github.com/syzygyyuan"
    assert by_name["千千结"]["user"] == "b336000a-b95b-44dc-aa07-6caa041d08e9"
    assert by_name["千千结"]["github"] == "qqj-jj"
    assert by_name["小隹"]["user"] == "c8983fcd-92f3-4474-891e-cd7a9325ef64"

    # Uncatalogued GitHub author + plain community mention must merge into one credit
    gh_and_plain = collect.extract_credits(
        "Suggested by porges.",
        [{"number": 2202, "author": {"login": "porges"}, "body": ""}],
    )
    assert len(gh_and_plain) == 1
    assert gh_and_plain[0]["name"] == "@porges"
    assert gh_and_plain[0]["kind"] == "github"


def test_identity_resolver_merges_sqlite_identities(tmp_path):
    import sqlite3

    db_path = tmp_path / "fish-bot.sqlite3"
    conn = sqlite3.connect(str(db_path))
    conn.execute(
        "CREATE TABLE identities (canonical TEXT PRIMARY KEY, github TEXT, account_id TEXT, aliases TEXT, mxids TEXT, updated_at INTEGER)"
    )
    conn.execute(
        "INSERT INTO identities VALUES (?, ?, ?, ?, ?, ?)",
        ("渚", "nagisa-dev", "acc-nagisa", '["Nagisa"]', '["@nagisa:glyphatlas.org"]', 1),
    )
    conn.commit()
    conn.close()

    resolver = collect.load_identity_resolver(sqlite_db=db_path)
    credits = collect.extract_credits("Suggested by Nagisa and @nagisa-dev", [], resolver)
    assert len(credits) == 1
    assert credits[0]["name"] == "渚"
    assert credits[0]["user"] == "acc-nagisa"
    assert credits[0]["github"] == "nagisa-dev"


def test_identity_resolver_keeps_conflicting_accounts_separate_and_blocks_date_noise():
    resolver = collect.IdentityResolver([
        {"canonical": "Alice", "github": "alice-a", "account_id": "acc-1", "aliases": ["Ali"]},
        {"canonical": "Alice Two", "github": "alice-b", "account_id": "acc-2", "aliases": ["Ali"]},
    ])
    assert resolver.resolve("acc-1")["canonical"] == "Alice"
    assert resolver.resolve("acc-2")["canonical"] == "Alice Two"

    # Secondary github handle on same person remains resolvable
    resolver.register({"canonical": "Alice", "github": "alice-alt", "account_id": "acc-1", "aliases": []})
    assert resolver.resolve("alice-alt")["canonical"] == "Alice"

    credits = collect.extract_credits(
        "Suggested by 2026-11-15, unpublished, another source, name, and @KanazawaKureha.",
        [],
    )
    assert [c["name"] for c in credits] == ["金沢呉羽"]
    assert credits[0]["user"] == "546c93de-36c6-40f2-9dde-b50371ab00f0"

