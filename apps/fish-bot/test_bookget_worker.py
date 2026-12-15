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
