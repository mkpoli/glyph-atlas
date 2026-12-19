#!/usr/bin/env python3
"""Route new GitHub issues across Philology repositories to fish-pr.

Runs on a systemd user timer. For each newly opened issue by a trusted author that is not already
tracked by fish-pr or an open pull request, adds the `fish-pr` label (up to a weekly cap) so
`pr_worker.py` spawns an isolated sandboxed worker in a fresh worktree and opens a draft PR for
human review.

Never prompts interactive Herdr panes, and never merges or deploys; GitHub PRs remain the sole
human review interface.
"""
from __future__ import annotations

import argparse
import dataclasses
import datetime
import fcntl
import json
import logging
import os
import re
import subprocess
import sys
import time
import tomllib
from pathlib import Path
from typing import Any

log = logging.getLogger("agent-coord")

REPO_RE = re.compile(r"[\w.-]+/[\w.-]+")
LABEL_RE = re.compile(r"[a-z][a-z0-9-]{1,30}")
TRANSIENT_GH_RE = re.compile(r"TLS handshake timeout|EOF|connection reset|502|503|504|499", re.IGNORECASE)
RARE_RECORD_RE = re.compile(r"\bR\+[0-9A-F]{4}\b", re.IGNORECASE)
RARE_SITE_RE = re.compile(r"rare\.glyphatlas\.org|珍字集[覽览]", re.IGNORECASE)
OPEN_ENDED_TITLE_RE = re.compile(r"^(?:consider|evaluate|discuss|question)\b", re.IGNORECASE)
SKIP_TRIAGE_LABELS = frozenset({"needs-spec", "wontfix", "live-ops", "wrong-repo"})


def triage_issue(repo_name: str, issue: dict[str, Any], default_label: str) -> tuple[str, str]:
    """Classify an issue before labelling for fish-pr: returns (action, label_to_add)."""
    labels = {str(item.get("name", "")).strip().lower() for item in issue.get("labels") or [] if isinstance(item, dict)}
    if labels & SKIP_TRIAGE_LABELS:
        return "triaged_skip", ""
    title = str(issue.get("title") or "")
    body = str(issue.get("body") or "")
    combined = f"{title}\n{body}"
    if RARE_RECORD_RE.search(title) or (RARE_RECORD_RE.search(combined) and RARE_SITE_RE.search(combined)):
        return "live_ops", "live-ops"
    if (repo_name == "mkpoli/glyph-atlas" and RARE_SITE_RE.search(title)
            and "fish-bot" not in combined.lower() and "roadmap" not in title.lower()):
        return "wrong_repo", "wrong-repo"
    if OPEN_ENDED_TITLE_RE.search(title.strip()):
        return "needs_spec", "needs-spec"
    return "label", default_label


@dataclasses.dataclass(frozen=True)
class Repo:
    name: str
    path: Path


@dataclasses.dataclass(frozen=True)
class Config:
    repos: tuple[Repo, ...]
    state: Path
    label: str = "fish-pr"
    auto_label_per_week: int = 50
    trusted_authors: tuple[str, ...] = ("mkpoli",)
    status_dest: str = ""
    status_ssh_key: str = ""

    @classmethod
    def load(cls, path: Path) -> Config:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
        repos = tuple(Repo(str(item["name"]), Path(str(item["path"])).expanduser()) for item in raw.get("repos", []))
        if not repos or any(not REPO_RE.fullmatch(repo.name) for repo in repos):
            raise ValueError("repos must name owner/repository checkouts")
        label = str(raw.get("label", cls.label))
        if not LABEL_RE.fullmatch(label):
            raise ValueError("label must be a short lower-case name")
        authors_raw = raw.get("trusted_authors", list(cls.trusted_authors))
        if (not isinstance(authors_raw, list) or not authors_raw
                or any(not isinstance(a, str) or not a.strip() for a in authors_raw)):
            raise ValueError("trusted_authors must be a non-empty list of GitHub logins")
        return cls(
            repos=repos,
            state=Path(str(raw.get("state", "~/.local/state/agent-coord"))).expanduser(),
            label=label,
            auto_label_per_week=max(0, min(350, int(raw.get("auto_label_per_week", cls.auto_label_per_week)))),
            trusted_authors=tuple(a.strip().lower() for a in authors_raw),
            status_dest=str(raw.get("status_dest", "")).strip(),
            status_ssh_key=str(Path(str(raw["status_ssh_key"])).expanduser()) if raw.get("status_ssh_key") else "",
        )


def today() -> str:
    return datetime.datetime.now().astimezone().date().isoformat()


def this_week() -> str:
    iso = datetime.datetime.now().astimezone().isocalendar()
    return f"{iso.year}-W{iso.week:02d}"


def run(args: list[str], *, env: dict[str, str] | None = None, timeout: float = 60, check: bool = True) -> str:
    attempts = 3 if args and args[0] == "gh" else 1
    last_err = ""
    for attempt in range(attempts):
        done = subprocess.run(args, env=env, timeout=timeout, capture_output=True, text=True,
                              stdin=subprocess.DEVNULL, check=False)
        if done.returncode == 0 or not check:
            return done.stdout
        last_err = (done.stderr or done.stdout).strip()[-300:]
        if attempt + 1 < attempts and TRANSIENT_GH_RE.search(last_err):
            time.sleep(2.0 * (attempt + 1))
            continue
        break
    raise RuntimeError(f"{' '.join(args[:3])} failed: {last_err}")


class Hub:
    """GitHub queries and label updates through `gh`."""

    def open_issues(self, repo: str) -> list[dict[str, Any]]:
        raw = run(["gh", "issue", "list", "-R", repo, "--state", "open", "--limit", "30",
                   "--json", "number,title,body,labels,url,author,updatedAt"])
        found = json.loads(raw or "[]")
        return sorted(found, key=lambda issue: int(issue["number"]))

    def open_prs(self, repo: str) -> list[dict[str, Any]]:
        raw = run(["gh", "pr", "list", "-R", repo, "--state", "open", "--limit", "50",
                   "--json", "number,title,body,headRefName"])
        return json.loads(raw or "[]")

    def add_label(self, repo: str, number: int, label: str) -> None:
        run(["gh", "issue", "edit", str(number), "-R", repo, "--add-label", label])


def _match_project_repo(cwd: str, repos: tuple[Repo, ...]) -> str | None:
    """Return short project name if `cwd` is strictly inside one of `repos` (or its worktrees), else None."""
    if not cwd:
        return None
    try:
        resolved = Path(cwd).expanduser().resolve()
    except OSError:
        return None
    for repo in repos:
        short = repo.name.split("/", 1)[-1]
        base = repo.path.expanduser().resolve()
        if resolved == base or base in resolved.parents:
            return short
        wt_root = base.parent / "worktrees"
        if wt_root in resolved.parents:
            rel = resolved.relative_to(wt_root).parts
            if rel and rel[0].startswith(f"{short}-"):
                return short
    return None


def collect_project_agents(repos: tuple[Repo, ...], *, runner: Any = run) -> dict[str, Any]:
    """Collect sanitized status of running Herdr agents strictly inside configured project repos."""
    updated_at = datetime.datetime.now(datetime.UTC).isoformat(timespec="seconds")
    try:
        agents_raw = json.loads(runner(["herdr", "agent", "list"], timeout=15) or "{}")
    except (RuntimeError, ValueError, OSError, subprocess.SubprocessError):
        return {"updated_at": updated_at, "agents": []}
    agents_list = (agents_raw.get("result") or {}).get("agents") or []
    tab_labels: dict[str, str] = {}
    ws_ids = {str(a.get("workspace_id") or "") for a in agents_list if a.get("workspace_id")}
    for ws_id in sorted(ws_ids):
        try:
            tabs_raw = json.loads(runner(["herdr", "tab", "list", "--workspace", ws_id], timeout=15) or "{}")
            for tab in (tabs_raw.get("result") or {}).get("tabs") or []:
                tid = str(tab.get("tab_id") or "")
                lbl = str(tab.get("label") or "").strip()
                if tid and lbl:
                    tab_labels[tid] = lbl
        except (RuntimeError, ValueError, OSError, subprocess.SubprocessError):
            continue
    out: list[dict[str, str]] = []
    for agent in agents_list:
        cwd = str(agent.get("foreground_cwd") or agent.get("cwd") or "")
        project = _match_project_repo(cwd, repos)
        if not project:
            continue
        status = str(agent.get("agent_status") or "unknown")
        tab_id = str(agent.get("tab_id") or "")
        task_name = str(agent.get("name") or tab_labels.get(tab_id) or project).strip()
        out.append({"project": project, "task": task_name[:60], "status": status})
    out.sort(key=lambda item: (0 if item["status"] == "working" else 1, item["project"], item["task"]))
    return {"updated_at": updated_at, "agents": out}


def publish_agent_status(config: Config, *, runner: Any = run) -> None:
    """Write sanitized project-only agent snapshot locally and scp to status_dest when configured."""
    if not config.status_dest:
        return
    snapshot = collect_project_agents(config.repos, runner=runner)
    config.state.mkdir(parents=True, exist_ok=True)
    snap_path = config.state / "agents.json"
    snap_path.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.chmod(snap_path, 0o644)
    cmd = ["scp", "-q"]
    if config.status_ssh_key:
        cmd += ["-i", config.status_ssh_key]
    cmd += [str(snap_path), config.status_dest]
    try:
        runner(cmd, timeout=20)
    except (RuntimeError, OSError, subprocess.SubprocessError) as error:
        log.warning("could not publish agent status to %s: %s", config.status_dest, error)


def issue_has_pr(number: int, prs: list[dict[str, Any]]) -> bool:
    """Whether any open PR already references this issue number or its issue branch."""
    ref = re.compile(rf"(?<!\d)#{number}(?!\d)")
    branch_ref = re.compile(rf"(?:^|[-/])issue-{number}(?:$|[-/])", re.IGNORECASE)
    for pr in prs:
        if branch_ref.search(str(pr.get("headRefName", ""))):
            return True
        if ref.search(str(pr.get("title", ""))) or ref.search(str(pr.get("body", ""))):
            return True
    return False


class Coordinator:
    def __init__(self, config: Config, hub: Hub | None = None):
        self.config = config
        self.hub = hub or Hub()

    def _state_path(self) -> Path:
        return self.config.state / "seen.json"

    def _load_state(self) -> tuple[dict[str, Any], bool]:
        existed = self._state_path().exists()
        try:
            data = json.loads(self._state_path().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        if not isinstance(data, dict):
            data = {}
        data.setdefault("issues", {})
        data.setdefault("labelled", {})
        data.setdefault("min_issue", {})
        return data, existed

    def _save_state(self, data: dict[str, Any]) -> None:
        self.config.state.mkdir(parents=True, exist_ok=True)
        tmp = self.config.state / "seen.json.new"
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        tmp.replace(self._state_path())

    def once(self, *, dry_run: bool = False, seed: bool = False, auto_seed: bool = True) -> dict[str, int]:
        """Poll all configured repositories once and label new issues for fish-pr."""
        self.config.state.mkdir(parents=True, exist_ok=True)
        counts = {"labelled": 0, "seeded": 0, "skipped": 0}
        with (self.config.state / "lock").open("w") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                log.info("another coordinator run is under way")
                return counts
            state, existed = self._load_state()
            if not existed and auto_seed and not dry_run:
                seed = True
                log.info("no prior state found; seeding existing open issues first")
            seen: dict[str, Any] = state["issues"]
            min_issue: dict[str, int] = state["min_issue"]
            day = today()
            week = this_week()
            labelled_this_week = int(state["labelled"].get(week, 0))
            prefix = self.config.label
            for repo in self.config.repos:
                try:
                    issues = self.hub.open_issues(repo.name)
                    prs = [] if seed else self.hub.open_prs(repo.name)
                except (RuntimeError, ValueError, subprocess.SubprocessError) as error:
                    log.warning("skipping %s: %s", repo.name, error)
                    continue
                if seed:
                    highest = max((int(i["number"]) for i in issues), default=0)
                    min_issue[repo.name] = max(int(min_issue.get(repo.name, 0)), highest)
                floor = int(min_issue.get(repo.name, 0))
                for issue in issues:
                    number = int(issue["number"])
                    key = f"{repo.name}#{number}"
                    if key in seen:
                        continue
                    if seed:
                        seen[key] = {"action": "seeded", "at": day}
                        counts["seeded"] += 1
                        continue
                    if floor and number <= floor:
                        seen[key] = {"action": "older_than_seed", "at": day}
                        counts["skipped"] += 1
                        continue
                    labels = {str(item.get("name", "")) for item in issue.get("labels") or [] if isinstance(item, dict)}
                    if any(lbl == prefix or lbl.startswith(f"{prefix}-") for lbl in labels):
                        seen[key] = {"action": "already_labelled", "at": day}
                        counts["skipped"] += 1
                        continue
                    author = str((issue.get("author") or {}).get("login", "")).strip().lower()
                    if author not in self.config.trusted_authors:
                        counts["skipped"] += 1
                        continue
                    if issue_has_pr(number, prs):
                        seen[key] = {"action": "has_pr", "at": day}
                        counts["skipped"] += 1
                        continue
                    action, target_label = triage_issue(repo.name, issue, prefix)
                    if action != "label":
                        if target_label and not dry_run:
                            try:
                                self.hub.add_label(repo.name, number, target_label)
                            except (RuntimeError, subprocess.SubprocessError) as error:
                                log.info("could not add triage label %s to %s: %s", target_label, key, error)
                        seen[key] = {"action": action, "label": target_label, "at": day}
                        counts["skipped"] += 1
                        log.info("triaged %s as %s (not labelling %s)", key, action, prefix)
                        continue
                    if labelled_this_week >= self.config.auto_label_per_week:
                        log.info("weekly auto-label cap (%s) reached; %s waits", self.config.auto_label_per_week, key)
                        counts["skipped"] += 1
                        continue
                    if dry_run:
                        log.info("[dry-run] would label %s with %s", key, prefix)
                        labelled_this_week += 1
                        counts["labelled"] += 1
                        continue
                    try:
                        self.hub.add_label(repo.name, number, prefix)
                    except (RuntimeError, subprocess.SubprocessError) as error:
                        log.warning("could not label %s: %s", key, error)
                        counts["skipped"] += 1
                        continue
                    labelled_this_week += 1
                    seen[key] = {"action": "labelled", "label": prefix, "at": day}
                    counts["labelled"] += 1
                    state["labelled"] = {week: labelled_this_week}
                    self._save_state(state)
                    log.info("labelled %s with %s for pr_worker", key, prefix)
            if not dry_run:
                state["labelled"] = {week: labelled_this_week}
                self._save_state(state)
                publish_agent_status(self.config)
        return counts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", type=Path, default=Path("~/.config/agent-coord/config.toml").expanduser())
    parser.add_argument("--dry-run", action="store_true", help="log routing decisions without labelling")
    parser.add_argument("--seed", action="store_true", help="mark all currently open issues as seen without acting")
    options = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    config = Config.load(options.config)
    counts = Coordinator(config).once(dry_run=options.dry_run, seed=options.seed)
    log.info("summary: %s", json.dumps(counts))
    return 0


if __name__ == "__main__":
    os.umask(0o077)
    sys.exit(main())
