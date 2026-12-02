"""Tests for agent_coord.py: issue routing to active Herdr agents and fish-pr fallback."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import agent_coord as c


class FakeHub:
    def __init__(self, issues: dict[str, list[dict[str, Any]]], prs: dict[str, list[dict[str, Any]]] | None = None):
        self.issues = issues
        self.prs = prs or {}
        self.labelled: list[tuple[str, int, str]] = []

    def open_issues(self, repo: str) -> list[dict[str, Any]]:
        return list(self.issues.get(repo, []))

    def open_prs(self, repo: str) -> list[dict[str, Any]]:
        return list(self.prs.get(repo, []))

    def add_label(self, repo: str, number: int, label: str) -> None:
        self.labelled.append((repo, number, label))


class FakeHerdr:
    def __init__(self, agents: list[dict[str, Any]], *, fail_panes: set[str] | None = None):
        self.agents = agents
        self.fail_panes = fail_panes or set()
        self.prompts: list[tuple[str, str]] = []

    def list_agents(self) -> list[dict[str, Any]]:
        return list(self.agents)

    def prompt(self, pane_id: str, text: str) -> bool:
        if pane_id in self.fail_panes:
            return False
        self.prompts.append((pane_id, text))
        return True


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
    wt = tmp_path / "worktrees"
    repo_a.mkdir(exist_ok=True)
    repo_b.mkdir(exist_ok=True)
    wt.mkdir(exist_ok=True)
    return c.Config(
        repos=(c.Repo("mkpoli/glyph-atlas", repo_a), c.Repo("mkpoli/unencoded-db", repo_b)),
        state=tmp_path / "state",
        worktrees=wt,
        **overrides,
    )


def test_routes_to_idle_unfocused_agent_and_falls_back_to_fish_pr(tmp_path):
    cfg = make_config(tmp_path)
    hub = FakeHub({
        "mkpoli/glyph-atlas": [make_issue(10, title="Typing stuck")],
        "mkpoli/unencoded-db": [make_issue(20, title="Upload error")],
    })
    herdr = FakeHerdr([
        {"pane_id": "w1:p1", "agent_status": "working", "focused": False, "cwd": str(tmp_path / "glyph-atlas")},
        {"pane_id": "w1:p2", "agent_status": "idle", "focused": True, "cwd": str(tmp_path / "glyph-atlas")},
        {"pane_id": "w1:p3", "agent_status": "done", "focused": False, "cwd": str(tmp_path / "glyph-atlas")},
    ])
    counts = c.Coordinator(cfg, hub, herdr).once(auto_seed=False)
    assert counts == {"notified": 1, "labelled": 1, "seeded": 0, "skipped": 0}
    assert len(herdr.prompts) == 1 and herdr.prompts[0][0] == "w1:p3"
    assert "untrusted issue data" in herdr.prompts[0][1]
    assert hub.labelled == [("mkpoli/unencoded-db", 20, "fish-pr")]

    # Second run does not re-notify or re-label already seen issues.
    counts2 = c.Coordinator(cfg, hub, herdr).once(auto_seed=False)
    assert counts2 == {"notified": 0, "labelled": 0, "seeded": 0, "skipped": 0}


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
    herdr = FakeHerdr([])
    counts = c.Coordinator(cfg, hub, herdr).once(auto_seed=False)
    assert counts == {"notified": 0, "labelled": 1, "seeded": 0, "skipped": 3}
    assert hub.labelled == [("mkpoli/glyph-atlas", 4, "fish-pr")]


def test_seed_auto_seed_high_water_mark_and_weekly_cap(tmp_path):
    cfg = make_config(tmp_path, auto_label_per_week=1)
    hub = FakeHub({"mkpoli/glyph-atlas": [make_issue(10), make_issue(20)]})
    herdr = FakeHerdr([])

    # Dry-run leaves state untouched and takes no external action.
    dry = c.Coordinator(cfg, hub, herdr).once(dry_run=True)
    assert dry == {"notified": 0, "labelled": 1, "seeded": 0, "skipped": 1}
    assert hub.labelled == []

    # First real run auto-seeds existing open issues and records high-water mark (20).
    seeded = c.Coordinator(cfg, hub, herdr).once()
    assert seeded == {"notified": 0, "labelled": 0, "seeded": 2, "skipped": 0}
    assert hub.labelled == []

    # Older issue (#5) scrolling into the window is skipped by high-water mark; new issue (#21) is routed.
    hub.issues["mkpoli/glyph-atlas"].extend([make_issue(5), make_issue(21)])
    after = c.Coordinator(cfg, hub, herdr).once()
    assert after == {"notified": 0, "labelled": 1, "seeded": 0, "skipped": 1}
    assert hub.labelled == [("mkpoli/glyph-atlas", 21, "fish-pr")]


def test_matches_repo_worktree_and_falls_back_when_prompt_fails(tmp_path):
    cfg = make_config(tmp_path)
    wt_dir = tmp_path / "worktrees" / "glyph-atlas-fix"
    wt_dir.mkdir()
    hub = FakeHub({"mkpoli/glyph-atlas": [make_issue(5)]})
    herdr = FakeHerdr(
        [{"pane_id": "w2:p1", "agent_status": "idle", "focused": False, "cwd": str(wt_dir)}],
        fail_panes={"w2:p1"},
    )
    counts = c.Coordinator(cfg, hub, herdr).once(auto_seed=False)
    assert counts == {"notified": 0, "labelled": 1, "seeded": 0, "skipped": 0}
    assert hub.labelled == [("mkpoli/glyph-atlas", 5, "fish-pr")]
