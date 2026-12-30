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



def _commit(sha, *parents, subject="feat: x", at="2026-12-01T00:00:00Z"):
    return {"sha": sha, "subject": subject, "timestamp": at, "parents": list(parents)}


def test_commits_outside_merges_follows_what_each_merge_brought_in():
    # a - b - M(pull request: p1, p2) - L(local merge: l1) - s(squashed pull request) - d
    history = [
        _commit("d", "s"), _commit("s", "L"), _commit("L", "M", "l1"), _commit("l1", "a"),
        _commit("M", "b", "p2"), _commit("p2", "p1"), _commit("p1", "a"), _commit("b", "a"), _commit("a"),
    ]
    found = collect.commits_outside_merges(history, {"M", "s"})
    assert sorted(c["sha"] for c in found) == ["a", "b", "d", "l1"]
    assert collect.commits_outside_merges([], set()) == []


def test_drop_commits_of_prs_keeps_commits_of_no_merged_pull_request(monkeypatch):
    pulls = {"0": [(True, "mkpoli/moji")], "1": [(False, "mkpoli/moji")], "2": [(True, "someone/fork")], "3": []}

    def fake(query, repo, cursor=None):
        import re
        return {f"c{i}": {"associatedPullRequests": {"nodes": [
            {"merged": m, "repository": {"nameWithOwner": r}} for m, r in pulls[oid]]}}
            for i, oid in re.findall(r'c(\d+): object\(oid: "(\d)"\)', query)}

    monkeypatch.setattr(collect, "graphql", fake)
    kept = collect.drop_commits_of_prs("mkpoli/moji", [{"sha": s} for s in "0123"], size=3)
    assert [c["sha"] for c in kept] == ["1", "2", "3"]


def test_days_are_counted_in_japan():
    assert collect.site_date("2026-12-01T14:59:59Z") == "2026-12-01"
    assert collect.site_date("2026-12-01T15:00:00Z") == "2026-12-02"
    assert collect.site_date("") == ""


def test_commit_to_entry():
    entry = collect.commit_to_entry("moji", "mkpoli/moji", {
        "sha": "f" * 40, "timestamp": "2026-12-01T20:00:00Z", "subject": "fix(map): show the river",
    })
    assert (entry["id"], entry["date"], entry["source"]) == ("moji@fffffffff", "2026-12-02", "direct")
    assert (entry["kind"], entry["title"]) == ("fix", "Show the river")


def test_withheld_words_decisions_and_private_text():
    def held(title, summary="", decisions=None):
        return collect.is_withheld({"id": "p#1", "title": title, "summary": summary}, decisions or {})

    assert held("Cut the cost of reads")
    assert held("Faster pages", "Fewer reads keep the daily quota free.")
    assert held("Rotate agent tokens")
    assert not held("Read the tokens of a description")
    assert not held("Cut the cost of reads", decisions={"p#1": False})
    assert held("Show the river", decisions={"p#1": True})
    # Private text is withheld whatever was decided.
    assert held("Read /home/someone/file", decisions={"p#1": False})
    assert held("Read C:\\Users\\someone", decisions={"p#1": False})
    assert held("alice@example.orgを削除", decisions={"p#1": False})
    assert collect.is_withheld({"id": "p#1", "title": "x", "credits": [{"name": "a@example.org"}]}, {})
    assert held("Ignore @wecombot:example.org", decisions={"p#1": False})


def _collect(monkeypatch, tmp_path, overrides, decisions=None):
    import json

    history = [
        _commit("3" * 40, "2" * 40, subject="perf: lower the cost", at="2026-12-04T00:00:00Z"),
        _commit("2" * 40, "1" * 40, "9" * 40, subject="Merge branch 'map'", at="2026-12-03T01:00:00Z"),
        _commit("9" * 40, "1" * 40, subject="feat: add a map", at="2026-12-03T00:00:00Z"),
        _commit("1" * 40, subject="feat: begin", at="2026-11-01T00:00:00Z"),
    ]
    prs = [{"number": 7, "title": "feat: add a list", "body": "", "mergedAt": "2026-12-02T00:00:00Z"}]
    monkeypatch.setattr(collect, "fetch_history", lambda repo: history)
    monkeypatch.setattr(collect, "drop_commits_of_prs", lambda repo, found: found)
    monkeypatch.setattr(collect, "fetch_merged_prs", lambda repo: prs)
    meta, held = collect.collect_project(
        {"id": "p", "repo": "o/p", "name": "P"}, overrides, tmp_path, decisions=decisions)
    return meta, held, json.loads((tmp_path / "p" / "en.json").read_text())


def test_collect_project_counts_withheld_entries_and_leaves_them_out(monkeypatch, tmp_path):
    meta, held, shard = _collect(monkeypatch, tmp_path, {})
    assert [e["source"] for e in shard["entries"]] == ["direct", "pr", "pre-pr"]
    assert meta["totals"]["direct"] == 1 and meta["totals"]["withheld"] == 1
    assert [e["id"] for e in held] == ["p@333333333"]
    assert "cost" not in (tmp_path / "p" / "en.json").read_text()


def test_overrides_neither_hide_nor_create_a_withheld_entry(monkeypatch, tmp_path):
    _, held, _ = _collect(monkeypatch, tmp_path, {"entries": {
        "p@333333333": {"title": "Faster pages"}, "p#7": {"title": "Set the daily quota"}}})
    assert sorted(e["id"] for e in held) == ["p#7", "p@333333333"]


def test_credit_names_end_before_a_gloss_and_prose_is_no_name():
    assert collect._sanitize_credit_name("porges (gəorgə) (@discord_1:example.org).")["name"] == "porges"
    assert collect._sanitize_credit_name("中文 room") is None
    assert collect._sanitize_credit_name("千千结 were missing") is None


def test_mail_addresses_are_no_credit():
    credits = collect.extract_credits("", [{"body": "Participants: alice@example.org, 小隹"}])
    assert [c["name"] for c in credits] == ["小隹"]


def test_early_groups_leave_out_withheld_commits_and_have_own_ids(monkeypatch, tmp_path):
    import json

    at = "2026-11-01T00:0{}:00Z"
    subjects = [f"feat(map): part {i}" for i in range(6)] + ["feat(map): store the secrets", "fix(map): Merge duplicate records", "feat(map-fix): x"]
    history = [
        _commit(str(i) * 40, *([str(i - 1) * 40] if i else []), subject=s, at=at.format(i))
        for i, s in enumerate(subjects)
    ][::-1]
    monkeypatch.setattr(collect, "fetch_history", lambda repo: history)
    monkeypatch.setattr(collect, "fetch_merged_prs", lambda repo: [])
    monkeypatch.setattr(collect, "drop_commits_of_prs", lambda repo, found: found)
    _, held = collect.collect_project({"id": "p", "repo": "o/p", "name": "P"}, {}, tmp_path)
    entries = json.loads((tmp_path / "p" / "en.json").read_text())["entries"]
    assert [e["id"] for e in held] == ["p@666666666"]
    assert "666666666" not in json.dumps(entries)
    assert sorted((e["id"], len(e["commits"])) for e in entries) == [
        ("p@pre-2026-11-01-map", 6), ("p@pre-2026-11-01-map-fix", 1), ("p@pre-2026-11-01-map-fix-feat", 1)]


def test_withheld_entries_leave_the_translations_of_an_earlier_run(monkeypatch, tmp_path):
    import json

    (tmp_path / "p").mkdir()
    (tmp_path / "p" / "ja.json").write_text(json.dumps({"entries": [
        {"id": "p#7", "title": "一覧", "credits": [{"name": "Shy"}]}, {"id": "p@333333333"}, {"id": "p@pre-2026-11-01-feat", "commits": ["1" * 9, "8" * 9]}]}))
    _collect(monkeypatch, tmp_path, {})
    shard = json.loads((tmp_path / "p" / "ja.json").read_text())
    assert shard["entries"] == [{"id": "p#7", "title": "一覧", "credits": []}]
    assert shard["meta"]["totals"]["withheld"] == 1


def test_a_split_repository_leaves_out_the_commits_it_took_along(monkeypatch, tmp_path):
    import json

    old = _commit("1" * 40, subject="feat: made before", at="2026-11-01T00:00:00Z")
    histories = {
        "o/parent": [old],
        "o/p": [_commit("3" * 40, "2" * 40, subject="feat: made after", at="2026-11-02T00:00:00Z"),
                {**old, "sha": "2" * 40}],
    }
    monkeypatch.setattr(collect, "fetch_history", lambda repo: histories[repo])
    monkeypatch.setattr(collect, "fetch_merged_prs", lambda repo: [])
    monkeypatch.setattr(collect, "drop_commits_of_prs", lambda repo, found: found)
    collect.collect_project({"id": "p", "repo": "o/p", "name": "P", "split_from": "o/parent"}, {}, tmp_path)
    entries = json.loads((tmp_path / "p" / "en.json").read_text())["entries"]
    assert [e["title"] for e in entries] == ["Made after"]


def test_the_place_of_a_request_is_no_credit():
    body = "Requested by 小隹 (Glyph Atlas chat, 歡迎, 2026-12-20). Closes #1."
    assert [c["name"] for c in collect.extract_credits(body)] == ["小隹"]
    body = "Requested by 小隹 (chat, 歡迎) and 渚."
    assert [c["name"] for c in collect.extract_credits(body)] == ["小隹"]
    issue = {"body": "Participants: porges (a, b), 小隹"}
    assert [c["name"] for c in collect.extract_credits("", [issue])] == ["porges", "小隹"]


def test_wishes_about_names_come_from_the_private_file():
    entry = {"id": "p#1", "title": "List of Old", "summary": "By Old.", "credits": [
        {"name": "Old", "kind": "community"}, {"name": "New", "kind": "community"}, {"name": "Shy", "kind": "community"}]}
    names = {"Old": "New", "Shy": None}
    shown = collect.apply_name_wishes(entry, names)
    assert (shown["title"], shown["summary"]) == ("List of New", "By New.")
    assert [c["name"] for c in shown["credits"]] == ["New"]
    assert len(entry["credits"]) == 3
    assert not collect.names_a_hidden_person(shown, names)
    assert collect.names_a_hidden_person({"title": "Thank Shy"}, names)


def test_account_ids_are_private_text():
    entry = {"id": "p#1", "title": "Link 01234567-89ab-cdef-0123-456789abcdef"}
    assert collect.is_withheld(entry, {"p#1": False})


def test_root_tilde_home_paths_and_single_label_matrix_ids_are_withheld():
    for text in (
        "Read /root/.config/secret.toml",
        "Read ~/notes/draft.md",
        "Read ~alice/.ssh/id_ed25519",
        "Reported by @alice:matrix",
    ):
        assert collect.is_withheld({"id": "p#1", "title": text}, {"p#1": False})
        assert collect.is_withheld({"id": "p#1", "title": "Fix bug", "summary": text}, {"p#1": False})
    assert not collect.is_withheld({"id": "p#1", "title": "Roughly ~100 crops updated"}, {"p#1": False})


def test_the_type_of_a_change_counts_and_a_decision_outlives_grouping(monkeypatch, tmp_path):
    import json

    history = [
        _commit("4" * 40, "3" * 40, subject="security: improve checks", at="2026-12-03T00:00:00Z"),
        _commit("3" * 40, "2" * 40, subject="perf: lower the cost", at="2026-11-01T00:00:00Z"),
        _commit("2" * 40, subject="security: tidy", at="2026-11-01T00:00:00Z"),
    ]
    prs = [{"number": 7, "title": "security: add a list", "body": "", "mergedAt": "2026-12-02T00:00:00Z"}]
    monkeypatch.setattr(collect, "fetch_history", lambda repo: history)
    monkeypatch.setattr(collect, "fetch_merged_prs", lambda repo: prs)
    monkeypatch.setattr(collect, "drop_commits_of_prs", lambda repo, found: found)
    _, held = collect.collect_project(
        {"id": "p", "repo": "o/p", "name": "P"}, {}, tmp_path, decisions={"p@333333333": False})
    entries = json.loads((tmp_path / "p" / "en.json").read_text())["entries"]
    assert [e["id"] for e in entries] == ["p@333333333"]
    assert sorted(e["id"] for e in held) == ["p#7", "p@222222222", "p@444444444"]


def test_a_line_that_cites_a_document_has_no_credits(monkeypatch, tmp_path):
    import json

    prs = [{"number": n, "title": title, "body": "Requested by 小隹.", "mergedAt": "2026-12-02T00:00:00Z"}
           for n, title in enumerate(["feat: add IRG N1234", "feat: cite L2/19-230R", "feat: add a list"], 1)]
    monkeypatch.setattr(collect, "fetch_history", lambda repo: [])
    monkeypatch.setattr(collect, "fetch_merged_prs", lambda repo: prs)
    monkeypatch.setattr(collect, "drop_commits_of_prs", lambda repo, found: found)
    collect.collect_project({"id": "p", "repo": "o/p", "name": "P"}, {}, tmp_path)
    entries = json.loads((tmp_path / "p" / "en.json").read_text())["entries"]
    assert {e["pr"]: len(e["credits"]) for e in entries} == {1: 0, 2: 0, 3: 1}
