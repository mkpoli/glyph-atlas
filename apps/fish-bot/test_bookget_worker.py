from __future__ import annotations

import datetime as dt
from pathlib import Path

import bookget_worker as bw


class FakeHub:
    def __init__(self, issues=None, working=None):
        self.issues = list(issues or [])
        self.working = list(working or [])
        self.transitions = []
        self.comments = []
        self.labels_by_issue: dict[int, set[str]] = {}
        for it in self.issues + self.working:
            num = int(it["number"])
            lbls = set()
            for item in it.get("labels") or []:
                lbls.add(item["name"] if isinstance(item, dict) else str(item))
            self.labels_by_issue[num] = lbls

    def labelled(self, repo, label):
        if label.endswith("-working"):
            return list(self.working)
        return list(self.issues)

    def transition(self, repo, number, *, add, remove):
        self.transitions.append((number, add, tuple(remove)))
        cur = self.labels_by_issue.setdefault(number, set())
        for r in remove:
            cur.discard(r)
        cur.add(add)

    def comment(self, repo, number, body):
        self.comments.append((number, body))


def fake_public_dns(host: str) -> list[str]:
    return ["93.184.216.34"]


def check_run_bookget_timeout(tmp_path, monkeypatch, timeout_minutes, duration_seconds, expected_rc):
    cfg = bw.Config(bookget=tmp_path / "bookget", out_dir=tmp_path / "out", state_dir=tmp_path / "state")
    if timeout_minutes is not None:
        cfg = bw.dataclasses.replace(cfg, timeout_minutes=timeout_minutes)
    dest = cfg.out_dir / "url-1"
    log_path = cfg.state_dir / "logs" / "issue.log"
    url = "https://guji.nlc.cn/resource/resourceDetail?id=1011216&type=ziyuan"
    waits = []
    killed = []
    url_files = []

    class FakeProcess:
        pid = 12345

        def wait(self, timeout=None):
            waits.append(timeout)
            if timeout is not None and duration_seconds > timeout:
                raise bw.subprocess.TimeoutExpired("bookget", timeout)
            return 0

    def popen(cmd, **kwargs):
        assert cmd[:-1] == [
            str(cfg.bookget), "-O", str(dest), "-c", "4", "--retries", "3", "--sleep", "3", "-I",
        ]
        url_file = Path(cmd[-1])
        assert url_file.read_text(encoding="utf-8") == url + "\n"
        url_files.append(url_file)
        assert kwargs["cwd"] == dest
        assert kwargs["start_new_session"] is True
        return FakeProcess()

    monkeypatch.setattr(bw.subprocess, "Popen", popen)
    monkeypatch.setattr(bw.os, "killpg", lambda pid, sig: killed.append((pid, sig)))
    assert bw.run_bookget(cfg, [url], dest, log_path) == expected_rc
    assert waits[0] == (timeout_minutes if timeout_minutes is not None else 360) * 60
    if expected_rc == 124:
        assert waits == [waits[0], None]
        assert killed == [(FakeProcess.pid, bw.signal.SIGKILL)]
    else:
        assert len(waits) == 1
        assert killed == []
    assert len(url_files) == 1
    assert not url_files[0].exists()


def test_run_bookget_allows_five_hour_download(tmp_path, monkeypatch):
    check_run_bookget_timeout(tmp_path, monkeypatch, None, 5 * 3600, 0)


def test_run_bookget_kills_download_after_six_hours(tmp_path, monkeypatch):
    check_run_bookget_timeout(tmp_path, monkeypatch, None, 7 * 3600, 124)


def test_run_bookget_respects_explicit_timeout(tmp_path, monkeypatch):
    check_run_bookget_timeout(tmp_path, monkeypatch, 10, 11 * 60, 124)


def test_extract_urls_enforces_allowlist_ssrf_and_credentials():
    issue = {
        "body": (
            "Please fetch:\n"
            "- https://guji.nlc.cn/resource/resourceDetail?id=1012130&type=ziyuan\n"
            "- https://user:secret@guji.nlc.cn/resource/resourceDetail?id=999\n"
            "- https://github.com/mkpoli/glyph-atlas/issues/2271\n"
            "- https://file.mkpo.li/abc\n"
            "- http://172.16.0.5/book\n"
            "- http://169.254.169.254/latest/meta-data\n"
            "- http://[fe80::1]/book\n"
            "- https://evil.example.com/book\n"
        ),
        "comments": [{"body": "Also https://dl.ndl.go.jp/pid/1234567。"}],
    }
    urls = bw.extract_urls(issue, resolver=fake_public_dns)
    assert urls == [
        "https://guji.nlc.cn/resource/resourceDetail?id=1012130&type=ziyuan",
        "https://dl.ndl.go.jp/pid/1234567",
    ]
    assert not bw.is_allowed_bookget_url(
        "https://guji.nlc.cn/book",
        resolver=lambda _h: ["172.16.0.10"],
    )
    assert not bw.is_allowed_bookget_url(
        "https://guji.nlc.cn/book",
        resolver=lambda _h: ["fc00::1"],
    )


def test_extract_urls_downgrades_read_nlc_https_to_http_and_deduplicates():
    issue = {
        "body": (
            "- https://read.nlc.cn/allSearch/searchDetail?searchType=all&showType=1&indexName=data_892&fid=412000002824\n"
            "- http://read.nlc.cn/allSearch/searchDetail?searchType=all&showType=1&indexName=data_892&fid=412000002824\n"
            "- https://guji.nlc.cn/resource/resourceDetail?id=1012130&type=ziyuan\n"
        ),
        "comments": [],
    }
    urls = bw.extract_urls(issue, resolver=fake_public_dns)
    assert urls == [
        "http://read.nlc.cn/allSearch/searchDetail?searchType=all&showType=1&indexName=data_892&fid=412000002824",
        "https://guji.nlc.cn/resource/resourceDetail?id=1012130&type=ziyuan",
    ]


def test_worker_retry_clears_failed_label_and_runs_per_url(tmp_path: Path):
    issue = {
        "number": 2271,
        "title": "bookget: 范文正公集",
        "body": "https://guji.nlc.cn/resource/resourceDetail?id=1011084&type=ziyuan",
        "comments": [],
        "labels": [{"name": "bookget"}, {"name": "bookget-failed"}],
    }
    hub = FakeHub([issue])
    calls = []

    def fake_runner(cfg, urls, dest, log_path):
        calls.append(list(urls))
        dest.mkdir(parents=True, exist_ok=True)
        (dest / "0001.jpg").write_bytes(b"x" * 2048)
        return 0

    cfg = bw.Config(out_dir=tmp_path / "out", state_dir=tmp_path / "state", min_free_gb=0)
    worker = bw.BookgetWorker(cfg, hub=hub, runner=fake_runner, resolver=fake_public_dns)
    assert worker.once() == 1
    assert calls == [["https://guji.nlc.cn/resource/resourceDetail?id=1011084&type=ziyuan"]]
    assert hub.labels_by_issue[2271] == {"bookget-done"}
    assert "complete" in hub.comments[-1][1]


def test_worker_fails_on_partial_multi_url_and_sanitizes_comment(tmp_path: Path):
    issue = {
        "number": 2299,
        "title": "bookget: two books",
        "body": "https://guji.nlc.cn/book1 https://dl.ndl.go.jp/pid/222",
        "comments": [],
        "labels": [{"name": "bookget"}],
    }
    hub = FakeHub([issue])

    def fake_runner(cfg, urls, dest, log_path):
        dest.mkdir(parents=True, exist_ok=True)
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_path.write_text("/home/secretuser/private token=SUPERSECRET\n", encoding="utf-8")
        if "book1" in urls[0]:
            (dest / "page1.jpg").write_bytes(b"ok")
        return 0  # bookget returns 0 even when second URL downloads nothing

    cfg = bw.Config(out_dir=tmp_path / "out", state_dir=tmp_path / "state", min_free_gb=0)
    worker = bw.BookgetWorker(cfg, hub=hub, runner=fake_runner, resolver=fake_public_dns)
    assert worker.process_issue(issue) == "failed"
    assert hub.labels_by_issue[2299] == {"bookget-failed"}
    comment = hub.comments[-1][1]
    assert "1/2 URL(s) succeeded" in comment
    assert "secretuser" not in comment
    assert "SUPERSECRET" not in comment


def test_worker_exception_does_not_strand_working_and_recovers_stale(tmp_path: Path):
    issue = {
        "number": 2300,
        "title": "bookget: crash",
        "body": "https://guji.nlc.cn/book1",
        "comments": [],
        "labels": [{"name": "bookget"}],
    }
    stale = {
        "number": 2301,
        "title": "bookget: stale",
        "body": "https://guji.nlc.cn/book2",
        "comments": [],
        "labels": [{"name": "bookget-working"}],
        "updatedAt": (dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=3)).isoformat(),
    }
    hub = FakeHub([issue], working=[stale])

    def crashing_runner(cfg, urls, dest, log_path):
        raise OSError("spawn failed")

    cfg = bw.Config(out_dir=tmp_path / "out", state_dir=tmp_path / "state", min_free_gb=0, stale_minutes=120)
    worker = bw.BookgetWorker(cfg, hub=hub, runner=crashing_runner, resolver=fake_public_dns)
    assert worker.once() == 1
    assert hub.labels_by_issue[2300] == {"bookget-failed"}
    assert hub.labels_by_issue[2301] == {"bookget-failed"}


def test_worker_reports_partial_files_on_timeout_and_rejects_incomplete_exit_zero(tmp_path: Path):
    # 1. Timeout (rc=124) after downloading partial pages must report actual new files/bytes, not 0.
    timeout_issue = {
        "number": 2301,
        "title": "bookget: 集韻",
        "body": "https://guji.nlc.cn/resource/resourceDetail?id=1011216&type=ziyuan",
        "comments": [],
        "labels": [{"name": "bookget"}],
    }
    hub1 = FakeHub([timeout_issue])

    def timeout_runner(cfg, urls, dest, log_path):
        dest.mkdir(parents=True, exist_ok=True)
        log_path.parent.mkdir(parents=True, exist_ok=True)
        (dest / "catalog.txt").write_text("toc", encoding="utf-8")
        for i in range(5):
            (dest / f"{i:04d}.jpg").write_bytes(b"x" * 1024)
        log_path.write_text("2026/12/15 12:45:03  1/10 volume, 84 pages \n", encoding="utf-8")
        return 124

    cfg1 = bw.Config(out_dir=tmp_path / "out1", state_dir=tmp_path / "state1", min_free_gb=0, max_stall_retries=0)
    w1 = bw.BookgetWorker(cfg1, hub=hub1, runner=timeout_runner, resolver=fake_public_dns)
    # A run that saved pages before timing out is queued again, since bookget skips saved pages.
    assert w1.process_issue(timeout_issue) == "continuing"
    assert hub1.labels_by_issue[2301] == {"bookget"}
    comment1 = hub1.comments[-1][1]
    assert "continues on the next run" in comment1
    assert "5 new file(s)" in comment1
    assert "timed out (5/84 pages)" in comment1

    # The next run times out without saving anything new: the source is stuck, so the issue fails.
    def stuck_runner(cfg, urls, dest, log_path):
        with log_path.open("a", encoding="utf-8") as out:
            out.write("2026/12/15 16:45:03  1/10 volume, 84 pages \n")
        return 124

    timeout_issue["labels"] = [{"name": "bookget"}]
    w1b = bw.BookgetWorker(cfg1, hub=hub1, runner=stuck_runner, resolver=fake_public_dns)
    assert w1b.process_issue(timeout_issue) == "failed"
    assert hub1.labels_by_issue[2301] == {"bookget-failed"}
    assert "timed out (5/84 pages)" in hub1.comments[-1][1]

    # A later run that exits cleanly with every page present is done even if it saved nothing new.
    def finishing_runner(cfg, urls, dest, log_path):
        for i in range(5, 84):
            (dest / f"{i:04d}.jpg").write_bytes(b"x" * 1024)
        with log_path.open("a", encoding="utf-8") as out:
            out.write("2026/12/15 17:45:03  1/1 volume, 84 pages \n")
        return 0

    def idle_runner(cfg, urls, dest, log_path):
        with log_path.open("a", encoding="utf-8") as out:
            out.write("2026/12/15 18:45:03  1/1 volume, 84 pages \n")
        return 0

    timeout_issue["labels"] = [{"name": "bookget-failed"}]
    w1c = bw.BookgetWorker(cfg1, hub=hub1, runner=finishing_runner, resolver=fake_public_dns)
    assert w1c.process_issue(timeout_issue) == "done"
    timeout_issue["labels"] = [{"name": "bookget-done"}]
    w1d = bw.BookgetWorker(cfg1, hub=hub1, runner=idle_runner, resolver=fake_public_dns)
    assert w1d.process_issue(timeout_issue) == "done"
    assert hub1.labels_by_issue[2301] == {"bookget-done"}

    # 2. Exit 0 with only 15/240 pages downloaded (like #2337) must NOT be marked bookget-done.
    partial_issue = {
        "number": 2337,
        "title": "bookget: 全補切義玉篇廣韻",
        "body": "https://guji.nlc.cn/resource/resourceDetail?id=1002618&type=ziyuan",
        "comments": [],
        "labels": [{"name": "bookget"}],
    }
    hub2 = FakeHub([partial_issue])

    def partial_exit_zero_runner(cfg, urls, dest, log_path):
        dest.mkdir(parents=True, exist_ok=True)
        log_path.parent.mkdir(parents=True, exist_ok=True)
        for i in range(15):
            (dest / f"{i:04d}.jpg").write_bytes(b"y" * 2048)
        log_path.write_text(
            "2026/12/15 15:00:24  1/4 volume, 62 pages \n"
            "2026/12/15 15:09:38  2/4 volume, 57 pages \n"
            "2026/12/15 15:22:53  3/4 volume, 52 pages \n"
            "2026/12/15 15:39:37  4/4 volume, 69 pages \n"
            "Download complete.\n",
            encoding="utf-8",
        )
        return 0

    cfg2 = bw.Config(out_dir=tmp_path / "out2", state_dir=tmp_path / "state2", min_free_gb=0, max_stall_retries=0)
    w2 = bw.BookgetWorker(cfg2, hub=hub2, runner=partial_exit_zero_runner, resolver=fake_public_dns)
    assert w2.process_issue(partial_issue) == "continuing"
    assert hub2.labels_by_issue[2337] == {"bookget"}
    comment2 = hub2.comments[-1][1]
    assert "15 new file(s)" in comment2
    assert "incomplete (15/240 pages)" in comment2
    # The same short result again saves nothing new, so the issue fails instead of looping.
    partial_issue["labels"] = [{"name": "bookget"}]
    (cfg2.state_dir / "logs" / "issue-2337.log").unlink()
    assert w2.process_issue(partial_issue) == "failed"
    assert hub2.labels_by_issue[2337] == {"bookget-failed"}
    assert "incomplete (15/240 pages)" in hub2.comments[-1][1]


def test_worker_takes_one_issue_a_run_least_recently_touched_first(tmp_path: Path):
    def issue(number, updated):
        return {"number": number, "title": f"bookget: {number}", "body": "https://guji.nlc.cn/x",
                "comments": [], "labels": [{"name": "bookget"}], "updatedAt": updated}

    listed = sorted(
        [issue(2301, "2026-12-18T02:00:00Z"), issue(2339, "2026-12-17T09:00:00Z")],
        key=lambda it: (str(it.get("updatedAt") or ""), int(it["number"])),
    )
    hub = FakeHub(listed)
    seen = []

    def runner(cfg, urls, dest, log_path):
        seen.append(dest.parent.name.split("-")[1])
        dest.mkdir(parents=True, exist_ok=True)
        (dest / "0001.jpg").write_bytes(b"x")
        return 0

    cfg = bw.Config(out_dir=tmp_path / "out", state_dir=tmp_path / "state", min_free_gb=0)
    worker = bw.BookgetWorker(cfg, hub=hub, runner=runner, resolver=fake_public_dns)
    assert worker.once() == 1
    assert seen == ["2339"]


def test_extract_urls_ignores_wikimedia_comments():
    issue = {
        "body": "https://guji.nlc.cn/resource/resourceDetail?id=1402677&type=ziyuan",
        "comments": [
            {"body": "Fallback on Commons: https://commons.wikimedia.org/wiki/File:ZHSY000538.pdf"},
        ],
    }
    urls = bw.extract_urls(issue, resolver=fake_public_dns)
    assert urls == ["https://guji.nlc.cn/resource/resourceDetail?id=1402677&type=ziyuan"]


def test_worker_retries_partial_stall_with_cooldown_and_yields_queue(tmp_path: Path, monkeypatch):
    clock = {"t": 1_000_000.0}
    monkeypatch.setattr(bw.time, "time", lambda: clock["t"])

    stalled = {
        "number": 2901,
        "title": "bookget: 鮑氏國策",
        "body": "https://guji.nlc.cn/resource/resourceDetail?id=1402677&type=ziyuan",
        "comments": [],
        "labels": [{"name": "bookget"}],
        "updatedAt": "2026-12-20T01:00:00Z",
    }
    other = {
        "number": 3000,
        "title": "bookget: 楝亭五種",
        "body": "https://guji.nlc.cn/resource/resourceDetail?id=9999999&type=ziyuan",
        "comments": [],
        "labels": [{"name": "bookget"}],
        "updatedAt": "2026-12-20T02:00:00Z",
    }
    hub = FakeHub([stalled, other])
    phase = {"2901": "partial"}
    ran: list[int] = []

    def runner(cfg, urls, dest, log_path):
        dest.mkdir(parents=True, exist_ok=True)
        log_path.parent.mkdir(parents=True, exist_ok=True)
        if "1402677" in urls[0]:
            ran.append(2901)
            if phase["2901"] == "partial":
                for i in range(5):
                    (dest / f"{i:04d}.jpg").write_bytes(b"img")
                with log_path.open("a", encoding="utf-8") as out:
                    out.write("2026/12/20 02:00:00  1/2 volume, 20 pages \n")
                return 0
            if phase["2901"] == "more":
                for i in range(5, 8):
                    (dest / f"{i:04d}.jpg").write_bytes(b"img")
                with log_path.open("a", encoding="utf-8") as out:
                    out.write("2026/12/20 03:00:00  1/2 volume, 20 pages \n")
                return 0
            # Simulated NLC 404 stall: 0 new files
            with log_path.open("a", encoding="utf-8") as out:
                out.write("获取目录结构失败: 服务器返回错误状态码: 404\n")
            return 0
        ran.append(3000)
        (dest / "0001.jpg").write_bytes(b"ok")
        return 0

    cfg = bw.Config(
        out_dir=tmp_path / "out",
        state_dir=tmp_path / "state",
        min_free_gb=0,
        max_stall_retries=2,
        stall_cooldown_minutes=30,
    )
    worker = bw.BookgetWorker(cfg, hub=hub, runner=runner, resolver=fake_public_dns)

    # Run 1: partial download makes progress (5/20 pages) -> continuing, no cooldown
    assert worker.once() == 1
    assert ran[-1] == 2901
    assert hub.labels_by_issue[2901] == {"bookget"}

    # Run 2: NLC 404 stall (0 new files, 5 existing) -> retry 1/2 with 30m cooldown
    phase["2901"] = "stall"
    assert worker.once() == 1
    assert ran[-1] == 2901
    assert hub.labels_by_issue[2901] == {"bookget"}
    assert "retry (1/2) after 30m cooldown" in hub.comments[-1][1]

    # While 2901 is cooling down, a fresh worker instance skips 2901 and runs #3000 instead
    worker2 = bw.BookgetWorker(cfg, hub=hub, runner=runner, resolver=fake_public_dns)
    assert worker2.once() == 1
    assert ran[-1] == 3000
    assert hub.labels_by_issue[3000] == {"bookget-done"}
    hub.issues = [stalled]

    # Still cooling down -> once() returns 0
    assert worker2.once() == 0

    # After 30m cooldown expires, renewed progress resets stall count to 0
    clock["t"] += 30 * 60 + 1
    phase["2901"] = "more"
    assert worker2.once() == 1
    assert ran[-1] == 2901
    assert worker2._stall_count(2901) == 0

    # Two consecutive stalls after cooldowns, then exhaustion -> bookget-failed
    phase["2901"] = "stall"
    assert worker2.once() == 1
    assert "retry (1/2) after 30m cooldown" in hub.comments[-1][1]
    clock["t"] += 30 * 60 + 1
    assert worker2.once() == 1
    assert "retry (2/2) after 60m cooldown" in hub.comments[-1][1]
    clock["t"] += 60 * 60 + 1
    assert worker2.once() == 1
    assert hub.labels_by_issue[2901] == {"bookget-failed"}
    assert worker2._stall_count(2901) == 0

    # If retries.json cannot be written, stall fails immediately instead of looping forever
    def broken_save(_data):
        raise OSError("disk full")

    monkeypatch.setattr(worker2, "_save_retries", broken_save)
    assert worker2.process_issue(stalled) == "failed"
    assert hub.labels_by_issue[2901] == {"bookget-failed"}
