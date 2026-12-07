"""Tests for agent_coord.py: issue routing directly to fish-pr."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import agent_coord as c


class FakeHub:
    def __init__(self, issues: dict[str, list[dict[str, Any]]], prs: dict[str, list[dict[str, Any]]] | None = None,
                 *, fail_issues: set[tuple[str, int]] | None = None):
        self.issues = issues
        self.prs = prs or {}
        self.fail_issues = fail_issues or set()
        self.labelled: list[tuple[str, int, str]] = []

    def open_issues(self, repo: str) -> list[dict[str, Any]]:
        return list(self.issues.get(repo, []))

    def open_prs(self, repo: str) -> list[dict[str, Any]]:
        return list(self.prs.get(repo, []))

    def add_label(self, repo: str, number: int, label: str) -> None:
        if (repo, number) in self.fail_issues:
            raise RuntimeError("gh edit failed")
        self.labelled.append((repo, number, label))


def make_issue(number: int, *, title: str = "Fix bug", body: str = "Details", author: str = "mkpoli",
               labels: list[str] | None = None) -> dict[str, Any]:
    return {
        "number": number,
        "title": title,
        "body": body,
        "url": f"https://github.com/mkpoli/glyph-atlas/issues/{number}",
        "author": {"login": author},
        "labels": [{"name": name} for name in (labels or [])],
    }


def make_config(tmp_path: Path, **overrides: Any) -> c.Config:
    repo_a = tmp_path / "glyph-atlas"
    repo_b = tmp_path / "unencoded-db"
    repo_a.mkdir(exist_ok=True)
    repo_b.mkdir(exist_ok=True)
    return c.Config(
        repos=(c.Repo("mkpoli/glyph-atlas", repo_a), c.Repo("mkpoli/unencoded-db", repo_b)),
        state=tmp_path / "state",
        **overrides,
    )


def test_routes_new_issues_to_fish_pr_without_re_labelling(tmp_path):
    cfg = make_config(tmp_path)
    hub = FakeHub({
        "mkpoli/glyph-atlas": [make_issue(10, title="Typing stuck")],
        "mkpoli/unencoded-db": [make_issue(20, title="Upload error")],
    })
    counts = c.Coordinator(cfg, hub).once(auto_seed=False)
    assert counts == {"labelled": 2, "seeded": 0, "skipped": 0}
    assert hub.labelled == [
        ("mkpoli/glyph-atlas", 10, "fish-pr"),
        ("mkpoli/unencoded-db", 20, "fish-pr"),
    ]

    # Second run does not re-label already seen issues.
    counts2 = c.Coordinator(cfg, hub).once(auto_seed=False)
    assert counts2 == {"labelled": 0, "seeded": 0, "skipped": 0}


def test_skips_untrusted_authors_existing_prs_and_fish_pr_labels(tmp_path):
    cfg = make_config(tmp_path, trusted_authors=("mkpoli",))
    hub = FakeHub(
        {
            "mkpoli/glyph-atlas": [
                make_issue(1, author="stranger"),
                make_issue(2, labels=["fish-pr-opened"]),
                make_issue(3, title="Already has PR"),
                make_issue(4, title="Valid new issue"),
            ],
        },
        prs={"mkpoli/glyph-atlas": [{"number": 99, "title": "Fix #3", "body": "", "headRefName": "fix/3"}]},
    )
    counts = c.Coordinator(cfg, hub).once(auto_seed=False)
    assert counts == {"labelled": 1, "seeded": 0, "skipped": 3}
    assert hub.labelled == [("mkpoli/glyph-atlas", 4, "fish-pr")]


def test_seed_auto_seed_high_water_mark_and_weekly_cap(tmp_path):
    cfg = make_config(tmp_path, auto_label_per_week=1)
    hub = FakeHub({"mkpoli/glyph-atlas": [make_issue(10), make_issue(20)]})

    # Dry-run leaves state untouched and takes no external action.
    dry = c.Coordinator(cfg, hub).once(dry_run=True)
    assert dry == {"labelled": 1, "seeded": 0, "skipped": 1}
    assert hub.labelled == []

    # First real run auto-seeds existing open issues and records high-water mark (20).
    seeded = c.Coordinator(cfg, hub).once()
    assert seeded == {"labelled": 0, "seeded": 2, "skipped": 0}
    assert hub.labelled == []

    # Older issue (#5) scrolling into the window is skipped by high-water mark; new issue (#21) is routed.
    hub.issues["mkpoli/glyph-atlas"].extend([make_issue(5), make_issue(21)])
    after = c.Coordinator(cfg, hub).once()
    assert after == {"labelled": 1, "seeded": 0, "skipped": 1}
    assert hub.labelled == [("mkpoli/glyph-atlas", 21, "fish-pr")]


def test_label_failure_skips_without_marking_seen(tmp_path):
    cfg = make_config(tmp_path)
    hub = FakeHub({"mkpoli/glyph-atlas": [make_issue(5)]}, fail_issues={("mkpoli/glyph-atlas", 5)})
    counts = c.Coordinator(cfg, hub).once(auto_seed=False)
    assert counts == {"labelled": 0, "seeded": 0, "skipped": 1}
    assert hub.labelled == []

    # Transient failure can succeed on the next run.
    hub.fail_issues.clear()
    counts2 = c.Coordinator(cfg, hub).once(auto_seed=False)
    assert counts2 == {"labelled": 1, "seeded": 0, "skipped": 0}
    assert hub.labelled == [("mkpoli/glyph-atlas", 5, "fish-pr")]


def test_config_load_ignores_legacy_herdr_keys(tmp_path):
    cfg_file = tmp_path / "config.toml"
    cfg_file.write_text(
        'state = "~/state"\n'
        'worktrees = "~/worktrees"\n'
        'herdr_socket = "~/.config/herdr/herdr.sock"\n'
        'notify_idle_only = true\n'
        '[[repos]]\n'
        'name = "mkpoli/glyph-atlas"\n'
        'path = "~/projects/Philology/glyph-atlas"\n',
        encoding="utf-8",
    )
    cfg = c.Config.load(cfg_file)
    assert cfg.label == "fish-pr"
    assert len(cfg.repos) == 1 and cfg.repos[0].name == "mkpoli/glyph-atlas"


def test_triage_routes_live_ops_wrong_repo_and_open_ended_issues():
    assert c.triage_issue("mkpoli/glyph-atlas", {"title": "Update rare.glyphatlas.org R+148E to U+314A9"}, "fish-pr") == ("live_ops", "live-ops")
    assert c.triage_issue("mkpoli/glyph-atlas", {"title": "Support linking one evidence to multiple rare.glyphatlas.org entries"}, "fish-pr") == ("wrong_repo", "wrong-repo")
    assert c.triage_issue("mkpoli/glyph-atlas", {"title": "Evaluate 明内府本《说文解字五音韵谱》 for roadmap"}, "fish-pr") == ("needs_spec", "needs-spec")
    assert c.triage_issue("mkpoli/glyph-atlas", {"title": "Avoid IME conflict for Next shortcut in glyph review"}, "fish-pr") == ("label", "fish-pr")
    assert c.triage_issue("mkpoli/unencoded-db", {"title": "Support linking one evidence to multiple rare.glyphatlas.org entries"}, "fish-pr") == ("label", "fish-pr")


def test_collect_project_agents_strictly_filters_to_configured_repos(tmp_path):
    ga = tmp_path / "Philology" / "glyph-atlas"
    udb = tmp_path / "Philology" / "unencoded-db"
    other = tmp_path / "Fonts" / "sealie"
    wt = tmp_path / "Philology" / "worktrees" / "glyph-atlas-roadmap"
    for p in (ga, udb, other, wt):
        p.mkdir(parents=True)
    repos = (c.Repo("mkpoli/glyph-atlas", ga), c.Repo("mkpoli/unencoded-db", udb))

    def fake_run(args, timeout=15):
        if args[:3] == ["herdr", "agent", "list"]:
            return c.json.dumps({"result": {"agents": [
                {"cwd": str(ga), "workspace_id": "wP", "tab_id": "wP:tS", "agent_status": "working"},
                {"cwd": str(wt), "workspace_id": "wP", "tab_id": "wP:t2", "name": "policy", "agent_status": "done"},
                {"cwd": str(other), "workspace_id": "w47", "tab_id": "w47:t1", "name": "sealie", "agent_status": "working"},
            ]}})
        if args[:3] == ["herdr", "tab", "list"]:
            return c.json.dumps({"result": {"tabs": [{"tab_id": "wP:tS", "label": "roadmap"}]}})
        return "{}"

    snap = c.collect_project_agents(repos, runner=fake_run)
    assert snap["agents"] == [
        {"project": "glyph-atlas", "task": "roadmap", "status": "working"},
        {"project": "glyph-atlas", "task": "policy", "status": "done"},
    ]


