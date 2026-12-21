#!/usr/bin/env python3
"""Local bookget download worker: watches GitHub issues labelled `bookget`, fetches digitized books
with `~/.local/bin/bookget` into the maintainer's incoming directory, and reports status back on the issue."""

from __future__ import annotations

import argparse
import contextlib
import dataclasses
import datetime as dt
import ipaddress
import json
import logging
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import urllib.parse
from pathlib import Path
from typing import Any, Callable

log = logging.getLogger("bookget_worker")

URL_RE = re.compile(r"https?://[^\s<>\"'\]\)\u3000-\u303f\uff00-\uffef]+", re.IGNORECASE)
DENIED_HOSTS = frozenset({
    "github.com",
    "raw.githubusercontent.com",
    "gist.github.com",
    "matrix.to",
    "file.mkpo.li",
    "glyphatlas.org",
    "rare.glyphatlas.org",
    "ids.mkpo.li",
    "han.mkpo.li",
    "tangut.mkpo.li",
    "khitan.mkpo.li",
    "jurchen.mkpo.li",
    "library.mkpo.li",
    "localhost",
    "127.0.0.1",
})
ALLOWED_HOST_SUFFIXES = (
    "nlc.cn",
    "ndl.go.jp",
    "digital.archives.go.jp",
    "kokusho.nijl.ac.jp",
    "nijl.ac.jp",
    "archive.org",
    "hathitrust.org",
    "bnf.fr",
    "nypl.org",
    "ncl.edu.tw",
    "npm.gov.tw",
    "digitale-sammlungen.de",
    "bodleian.ox.ac.uk",
    "cudl.lib.cam.ac.uk",
    "lib.harvard.edu",
    "lib.keio.ac.jp",
    "kulib.kyoto-u.ac.jp",
    "wul.waseda.ac.jp",
    "dl.itc.u-tokyo.ac.jp",
    "snu.ac.kr",
    "aks.ac.kr",
    "library.sh.cn",
    "lib.szd.cn",
    "guji.lzu.edu.cn",
    "cnbksy.com",
    "ctext.org",
    "kanripo.org",
    "e-codices.unifr.ch",
    "digi.vatlib.it",
    "bl.uk",
    "loc.gov",
    "princeton.edu",
    "columbia.edu",
    "stanford.edu",
    "berkeley.edu",
    "yale.edu",
    "uchicago.edu",
    "cornell.edu",
    "umich.edu",
    "ucla.edu",
)
IGNORED_FILENAMES = frozenset({"bookget.log", "urls.txt", "manifest.json", "catalog.txt", ".DS_Store"})
VOLUME_PAGES_RE = re.compile(r"\b\d+/\d+\s+volume,\s+(\d+)\s+pages\b")
HTTP_ONLY_HOSTS = frozenset({"read.nlc.cn"})
MIN_FREE_GB = 10


@dataclasses.dataclass(frozen=True)
class Config:
    repo: str = "mkpoli/glyph-atlas"
    label: str = "bookget"
    bookget: Path = dataclasses.field(default_factory=lambda: Path("~/.local/bin/bookget").expanduser())
    out_dir: Path = dataclasses.field(default_factory=lambda: Path("/mnt/m/Received/bookget"))
    state_dir: Path = dataclasses.field(default_factory=lambda: Path("~/.local/state/bookget-worker").expanduser())
    concurrent: int = 4
    sleep_seconds: int = 3
    retries: int = 3
    # One run works on one issue for at most this long per URL; a slow source is continued by later runs.
    # Page-heavy books get six hours, below the service's eight-hour limit for a single URL.
    timeout_minutes: int = 360
    stale_minutes: int = 420
    min_free_gb: int = MIN_FREE_GB
    max_stall_retries: int = 3
    stall_cooldown_minutes: int = 30


def status_labels(base: str) -> tuple[str, ...]:
    return (base, f"{base}-working", f"{base}-done", f"{base}-failed")


def run_gh(args: list[str], *, timeout: float = 120, check: bool = True) -> str:
    done = subprocess.run(
        ["gh", *args],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )
    if done.returncode != 0 and check:
        raise RuntimeError(f"gh {' '.join(args[:3])} failed (exit {done.returncode})")
    return done.stdout


class Hub:
    def labelled(self, repo: str, label: str) -> list[dict[str, Any]]:
        raw = run_gh([
            "issue", "list", "-R", repo, "--label", label, "--state", "open",
            "--limit", "20", "--json", "number,title,body,comments,url,labels,updatedAt",
        ])
        items = json.loads(raw or "[]")
        # Least recently touched first, so issues that are continued take turns.
        return sorted(items, key=lambda it: (str(it.get("updatedAt") or ""), int(it["number"])))

    def transition(self, repo: str, number: int, *, add: str, remove: tuple[str, ...]) -> None:
        args = ["issue", "edit", str(number), "-R", repo, "--add-label", add]
        for label in remove:
            if label != add:
                args += ["--remove-label", label]
        run_gh(args)

    def comment(self, repo: str, number: int, body: str) -> None:
        run_gh(["issue", "comment", str(number), "-R", repo, "--body", body])

    def ensure_labels(self, repo: str, label: str) -> None:
        for name, desc, color in (
            (label, "Queued for local bookget download", "0E8A16"),
            (f"{label}-working", "bookget download in progress", "FBCA04"),
            (f"{label}-done", "bookget download completed", "1D76DB"),
            (f"{label}-failed", "bookget download failed", "D93F0B"),
        ):
            run_gh(["label", "create", name, "-R", repo, "--description", desc, "--color", color, "--force"])


def _default_resolve_ips(host: str) -> list[str]:
    infos = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    return list({info[4][0] for info in infos if info[4]})


def _host_matches_allowlist(host: str, suffixes: tuple[str, ...]) -> bool:
    return any(host == suffix or host.endswith(f".{suffix}") for suffix in suffixes)


def is_allowed_bookget_url(
    url: str,
    *,
    resolver: Callable[[str], list[str]] | None = _default_resolve_ips,
    allowed_suffixes: tuple[str, ...] = ALLOWED_HOST_SUFFIXES,
) -> bool:
    try:
        parts = urllib.parse.urlsplit(url.strip())
    except ValueError:
        return False
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return False
    if parts.username is not None or parts.password is not None:
        return False
    host = parts.hostname.rstrip(".").lower()
    if host in DENIED_HOSTS or host.endswith((".local", ".internal", ".ts.net")):
        return False
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        ip = None
    if ip is not None:
        return False  # require allowlisted domain names, never raw IPs
    if not _host_matches_allowlist(host, allowed_suffixes):
        return False
    if resolver is not None:
        try:
            ips = resolver(host)
        except OSError:
            return False
        if not ips:
            return False
        for raw_ip in ips:
            try:
                parsed_ip = ipaddress.ip_address(raw_ip)
            except ValueError:
                return False
            if not parsed_ip.is_global:
                return False
    return True


def normalize_bookget_url(url: str) -> str:
    """Downgrade known HTTP-only library hosts (e.g. read.nlc.cn, where port 443 times out) to http://."""
    try:
        parts = urllib.parse.urlsplit(url)
    except ValueError:
        return url
    host = (parts.hostname or "").rstrip(".").lower()
    if parts.scheme == "https" and host in HTTP_ONLY_HOSTS and parts.port is None:
        return urllib.parse.urlunsplit(("http", parts.netloc, parts.path, parts.query, parts.fragment))
    return url


def extract_urls(
    issue: dict[str, Any],
    *,
    resolver: Callable[[str], list[str]] | None = _default_resolve_ips,
) -> list[str]:
    texts = [str(issue.get("body") or "")]
    for comment in issue.get("comments") or []:
        if isinstance(comment, dict):
            texts.append(str(comment.get("body") or ""))
    seen: set[str] = set()
    urls: list[str] = []
    for text in texts:
        for raw in URL_RE.findall(text):
            cleaned = normalize_bookget_url(raw.rstrip(".,;:!?`'\"）)】》」』"))
            if cleaned not in seen and is_allowed_bookget_url(cleaned, resolver=resolver):
                seen.add(cleaned)
                urls.append(cleaned)
    return urls


def slugify(title: str, limit: int = 48) -> str:
    cleaned = re.sub(r"[\\/:*?\"<>|\s]+", "_", title.strip()).strip("._")
    return (cleaned[:limit] or "book").strip("._") or "book"


def snapshot_files(root: Path) -> dict[Path, int]:
    snap: dict[Path, int] = {}
    if not root.exists():
        return snap
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        if path.name.startswith(".") or path.name in IGNORED_FILENAMES:
            continue
        with contextlib.suppress(OSError):
            size = path.stat().st_size
            if size > 0:
                snap[path] = size
    return snap


def run_bookget(config: Config, urls: list[str], dest: Path, log_path: Path) -> int:
    dest.mkdir(parents=True, exist_ok=True)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".txt", delete=False) as tmp:
        tmp.write("\n".join(urls) + "\n")
        url_file = Path(tmp.name)
    cmd = [
        str(config.bookget),
        "-O", str(dest),
        "-c", str(config.concurrent),
        "--retries", str(config.retries),
        "--sleep", str(config.sleep_seconds),
        "-I", str(url_file),
    ]
    try:
        with log_path.open("a", encoding="utf-8") as out:
            proc = subprocess.Popen(
                cmd,
                cwd=dest,
                stdin=subprocess.DEVNULL,
                stdout=out,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
            try:
                return proc.wait(timeout=config.timeout_minutes * 60)
            except subprocess.TimeoutExpired:
                with contextlib.suppress(ProcessLookupError, OSError):
                    os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()
                return 124
    finally:
        url_file.unlink(missing_ok=True)


def _expected_pages_from_log(log_path: Path, offset: int) -> int:
    """Sum declared page counts from bookget volume headers written since `offset`."""
    if not log_path.exists():
        return 0
    try:
        with log_path.open("rb") as fh:
            fh.seek(offset)
            chunk = fh.read().decode("utf-8", errors="ignore")
    except OSError:
        return 0
    return sum(int(m.group(1)) for m in VOLUME_PAGES_RE.finditer(chunk))


def _issue_label_names(issue: dict[str, Any]) -> set[str]:
    names: set[str] = set()
    for item in issue.get("labels") or []:
        if isinstance(item, dict) and item.get("name"):
            names.add(str(item["name"]))
        elif isinstance(item, str):
            names.add(item)
    return names


class BookgetWorker:
    def __init__(
        self,
        config: Config,
        hub: Hub | None = None,
        runner: Callable[[Config, list[str], Path, Path], int] = run_bookget,
        resolver: Callable[[str], list[str]] | None = _default_resolve_ips,
    ) -> None:
        self.config = config
        self.hub = hub or Hub()
        self.runner = runner
        self.resolver = resolver

    def _transition(self, number: int, target: str, known_labels: set[str] | None = None) -> None:
        all_status = status_labels(self.config.label)
        if known_labels is not None:
            remove = tuple(lbl for lbl in all_status if lbl != target and lbl in known_labels)
            if not remove and self.config.label != target:
                remove = (self.config.label,)
        else:
            remove = tuple(lbl for lbl in all_status if lbl != target)
        self.hub.transition(self.config.repo, number, add=target, remove=remove)

    def _retries_path(self) -> Path:
        return self.config.state_dir / "retries.json"

    def _load_retries(self) -> dict[str, dict[str, Any]]:
        path = self._retries_path()
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def _save_retries(self, data: dict[str, dict[str, Any]]) -> None:
        path = self._retries_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(data), encoding="utf-8")
        os.replace(tmp, path)

    def _clear_retry(self, number: int) -> None:
        data = self._load_retries()
        if data.pop(str(number), None) is not None:
            with contextlib.suppress(OSError):
                self._save_retries(data)

    def _stall_count(self, number: int) -> int:
        entry = self._load_retries().get(str(number))
        if not isinstance(entry, dict):
            return 0
        try:
            return max(0, int(entry.get("stalls") or 0))
        except (TypeError, ValueError):
            return 0

    def _record_stall(self, number: int, *, now: float | None = None) -> tuple[int, int] | None:
        data = self._load_retries()
        entry = data.get(str(number))
        prev = 0
        if isinstance(entry, dict):
            with contextlib.suppress(TypeError, ValueError):
                prev = max(0, int(entry.get("stalls") or 0))
        stalls = prev + 1
        wait_min = self.config.stall_cooldown_minutes * stalls
        retry_after = (time.time() if now is None else now) + wait_min * 60
        data[str(number)] = {"stalls": stalls, "retry_after": retry_after}
        try:
            self._save_retries(data)
        except OSError:
            log.warning("could not persist stall retry state for #%s; failing instead of looping", number)
            return None
        return stalls, wait_min

    def _is_cooling_down(self, number: int, *, now: float | None = None) -> bool:
        entry = self._load_retries().get(str(number))
        if not isinstance(entry, dict):
            return False
        try:
            retry_after = float(entry.get("retry_after") or 0.0)
        except (TypeError, ValueError):
            return False
        return retry_after > (time.time() if now is None else now)

    def _fail(self, number: int, reason: str, known_labels: set[str] | None = None) -> str:
        self._clear_retry(number)
        with contextlib.suppress(Exception):
            self._transition(number, f"{self.config.label}-failed", known_labels)
        with contextlib.suppress(Exception):
            self.hub.comment(self.config.repo, number, f"bookget worker: {reason}")
        return "failed"

    def process_issue(self, issue: dict[str, Any]) -> str:
        number = int(issue["number"])
        title = str(issue.get("title") or f"issue-{number}")
        label = self.config.label
        known = _issue_label_names(issue) | {label}
        self._transition(number, f"{label}-working", known)
        known = (known - set(status_labels(label))) | {f"{label}-working"}

        try:
            urls = extract_urls(issue, resolver=self.resolver)
            if not urls:
                return self._fail(number, "no allowed downloadable source URLs found in this issue.", known)

            self.config.out_dir.mkdir(parents=True, exist_ok=True)
            free_gb = shutil.disk_usage(self.config.out_dir).free / (1024 ** 3)
            if free_gb < self.config.min_free_gb:
                return self._fail(
                    number,
                    f"skipped because free disk space ({free_gb:.1f} GB) is below {self.config.min_free_gb} GB.",
                    known,
                )

            slug = slugify(title)
            dest = self.config.out_dir / f"issue-{number}-{slug}"
            log_path = self.config.state_dir / "logs" / f"issue-{number}.log"
            started = time.monotonic()
            total_new_files = 0
            total_new_bytes = 0
            succeeded = 0
            unfinished_new_files = 0
            unfinished_existing_files = 0
            failed_details: list[str] = []

            for idx, url in enumerate(urls, start=1):
                url_dest = dest / f"url-{idx}"
                before = snapshot_files(url_dest)
                log_offset = log_path.stat().st_size if log_path.exists() else 0
                rc = self.runner(self.config, [url], url_dest, log_path)
                after = snapshot_files(url_dest)
                added = {p: sz for p, sz in after.items() if p not in before or before[p] != sz}
                total_new_files += len(added)
                total_new_bytes += sum(added.values())
                expected_pages = _expected_pages_from_log(log_path, log_offset)
                host = urllib.parse.urlsplit(url).hostname or "source"
                # A continued run may find every counted page already saved; without a count only new files prove a download.
                if rc == 0 and (len(after) >= expected_pages if expected_pages > 0 else bool(added)):
                    succeeded += 1
                    continue
                unfinished_new_files += len(added)
                unfinished_existing_files += len(after)
                if rc == 0 and after and expected_pages > 0:
                    failed_details.append(f"URL {idx} ({host}): incomplete ({len(after)}/{expected_pages} pages)")
                else:
                    reason = "timed out" if rc == 124 else (f"exit {rc}" if rc != 0 else "no new files downloaded")
                    if expected_pages > 0 and after:
                        reason += f" ({len(after)}/{expected_pages} pages)"
                    elif added:
                        reason += f" ({len(added)} partial file(s))"
                    failed_details.append(f"URL {idx} ({host}): {reason}")

            elapsed = int(time.monotonic() - started)
            size_mb = total_new_bytes / (1024 * 1024)

            if succeeded == len(urls):
                self._clear_retry(number)
                self._transition(number, f"{label}-done", known)
                self.hub.comment(
                    self.config.repo,
                    number,
                    f"bookget download complete ({succeeded}/{len(urls)} URL(s), {total_new_files} new file(s), {size_mb:.1f} MB in {elapsed}s).\n"
                    f"Saved under `bookget/issue-{number}-{slug}`.",
                )
                return "done"

            summary = "; ".join(failed_details[:5])
            if unfinished_new_files:
                # bookget skips pages it already saved, so an unfinished URL that got somewhere is worth another run.
                self._clear_retry(number)
                self._transition(number, label, known)
                self.hub.comment(
                    self.config.repo,
                    number,
                    f"bookget worker: download continues on the next run ({succeeded}/{len(urls)} URL(s) complete, "
                    f"{total_new_files} new file(s), {size_mb:.1f} MB in {elapsed}s). So far: {summary}.",
                )
                return "continuing"
            if unfinished_existing_files and self._stall_count(number) < self.config.max_stall_retries:
                recorded = self._record_stall(number)
                if recorded is not None:
                    stalls, wait_min = recorded
                    self._transition(number, label, known)
                    self.hub.comment(
                        self.config.repo,
                        number,
                        f"bookget worker: temporary stall ({succeeded}/{len(urls)} URL(s) complete, 0 new file(s) in {elapsed}s); "
                        f"will retry ({stalls}/{self.config.max_stall_retries}) after {wait_min}m cooldown. So far: {summary}.",
                    )
                    return "continuing"
            return self._fail(
                number,
                f"download incomplete ({succeeded}/{len(urls)} URL(s) succeeded, {total_new_files} new file(s), {size_mb:.1f} MB in {elapsed}s). "
                f"Failures: {summary}. Full log saved locally on the worker.",
                known,
            )
        except Exception as err:
            log.exception("error processing #%s", number)
            return self._fail(number, f"internal worker error ({type(err).__name__}); see local worker logs.", known)

    def recover_stale_working(self, now: dt.datetime | None = None) -> int:
        working_label = f"{self.config.label}-working"
        issues = self.hub.labelled(self.config.repo, working_label)
        current = now or dt.datetime.now(dt.timezone.utc)
        cutoff = dt.timedelta(minutes=self.config.stale_minutes)
        recovered = 0
        for issue in issues:
            raw_ts = str(issue.get("updatedAt") or "")
            if not raw_ts:
                continue
            try:
                updated = dt.datetime.fromisoformat(raw_ts.replace("Z", "+00:00"))
            except ValueError:
                continue
            if current - updated >= cutoff:
                number = int(issue["number"])
                known = _issue_label_names(issue) | {working_label}
                self._fail(
                    number,
                    f"job exceeded {self.config.stale_minutes} minutes in `{working_label}` and was marked failed; re-add `{self.config.label}` to retry.",
                    known,
                )
                recovered += 1
        return recovered

    def once(self) -> int:
        self.recover_stale_working()
        issues = self.hub.labelled(self.config.repo, self.config.label)
        now = time.time()
        ready = [it for it in issues if not self._is_cooling_down(int(it["number"]), now=now)]
        # One issue a run keeps the run inside the service's time limit; the timer starts the next.
        for issue in ready[:1]:
            status = self.process_issue(issue)
            log.info("%s#%s: %s", self.config.repo, issue["number"], status)
        return min(len(ready), 1)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Poll GitHub issues labelled `bookget` and fetch books locally.")
    parser.add_argument("--repo", default="mkpoli/glyph-atlas")
    parser.add_argument("--label", default="bookget")
    parser.add_argument("--bookget", type=Path, default=Path("~/.local/bin/bookget").expanduser())
    parser.add_argument("--out-dir", type=Path, default=Path("/mnt/m/Received/bookget"))
    parser.add_argument("--ensure-labels", action="store_true")
    opts = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    cfg = Config(repo=opts.repo, label=opts.label, bookget=opts.bookget, out_dir=opts.out_dir)
    if opts.ensure_labels:
        Hub().ensure_labels(cfg.repo, cfg.label)
        return 0
    if not cfg.bookget.exists():
        log.error("bookget binary not found at %s", cfg.bookget)
        return 1
    BookgetWorker(cfg).once()
    return 0


if __name__ == "__main__":
    sys.exit(main())
