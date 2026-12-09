"""Lightweight stdlib-only HTTP bridge exposing a local Codex CLI subscription for fish-bot vision tasks.

Run on the machine signed into the Codex subscription (e.g. over Tailscale):

    python3 codex_vision_bridge.py --host 127.0.0.1 --port 8791 --token-file /path/to/token

`fish-bot` calls POST /vision with JSON:
    {"question": "...", "images": [{"mime": "image/png", "data_b64": "..."}], "model": "gpt-6-astra", "effort": "high"}
"""

from __future__ import annotations

import argparse
import base64
import binascii
import hmac
import json
import os
import shutil
import subprocess
import tempfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

ALLOWED_EFFORTS = frozenset({"low", "medium", "high", "xhigh"})
MAX_IMAGES = 4
MAX_IMAGE_BYTES = 15 * 1024 * 1024
MAX_BODY_BYTES = 30 * 1024 * 1024


def run_codex_vision(
    question: str,
    images: list[tuple[bytes, str]],
    *,
    codex_bin: str = "codex",
    model: str = "gpt-6-astra",
    effort: str = "high",
    timeout: float = 180.0,
) -> str:
    """Invoke `codex exec` in read-only mode with attached image files and return the final answer."""
    if not images:
        raise ValueError("at least one image is required")
    if effort not in ALLOWED_EFFORTS:
        effort = "high"
    with tempfile.TemporaryDirectory(prefix="codex-vision-") as tmp_dir:
        tmp = Path(tmp_dir)
        out_path = tmp / "answer.txt"
        cmd = [
            codex_bin, "exec",
            "--model", model,
            "-c", f"model_reasoning_effort={effort}",
            "--sandbox", "read-only",
            "--skip-git-repo-check",
            "-o", str(out_path),
        ]
        for idx, (data, mime) in enumerate(images, 1):
            ext = ".png" if "png" in mime else ".webp" if "webp" in mime else ".jpg"
            img_path = tmp / f"image-{idx}{ext}"
            img_path.write_bytes(data)
            cmd.extend(["-i", str(img_path)])
        cmd.extend(["--", question])
        proc = subprocess.run(
            cmd,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        if out_path.is_file():
            text = out_path.read_text(encoding="utf-8", errors="replace").strip()
            if text:
                return text
        if proc.returncode != 0:
            err = ((proc.stderr or proc.stdout or "").strip().splitlines() or [f"exit {proc.returncode}"])[-1][:300]
            raise RuntimeError(f"codex exec failed: {err}")
        out = (proc.stdout or "").strip()
        if not out:
            raise RuntimeError("codex exec returned empty output")
        return out


def make_handler(
    *,
    token: str,
    codex_bin: str,
    default_model: str,
    default_effort: str,
    timeout: float,
) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def _json(self, status: int, payload: dict[str, Any]) -> None:
            raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self) -> None:
            if self.path == "/health":
                self._json(200, {"ok": True, "model": default_model, "effort": default_effort})
                return
            self._json(404, {"error": "not found"})

        def do_POST(self) -> None:
            if self.path != "/vision":
                self._json(404, {"error": "not found"})
                return
            if token:
                auth = self.headers.get("Authorization") or ""
                given = auth[7:].strip() if auth.startswith("Bearer ") else ""
                if not hmac.compare_digest(given, token):
                    self._json(401, {"error": "unauthorized"})
                    return
            try:
                length = int(self.headers.get("Content-Length") or "0")
            except ValueError:
                self._json(400, {"error": "invalid Content-Length"})
                return
            if length <= 0 or length > MAX_BODY_BYTES:
                self._json(413, {"error": "payload too large or empty"})
                return
            try:
                body = json.loads(self.rfile.read(length).decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                self._json(400, {"error": "invalid JSON"})
                return
            question = str(body.get("question") or "").strip()[:4000]
            raw_images = body.get("images") or []
            if not question or not isinstance(raw_images, list) or not (1 <= len(raw_images) <= MAX_IMAGES):
                self._json(400, {"error": f"question and 1..{MAX_IMAGES} images are required"})
                return
            images: list[tuple[bytes, str]] = []
            for item in raw_images:
                if not isinstance(item, dict) or not isinstance(item.get("data_b64"), str):
                    self._json(400, {"error": "each image needs data_b64"})
                    return
                try:
                    blob = base64.b64decode(item["data_b64"], validate=True)
                except binascii.Error:
                    self._json(400, {"error": "invalid base64 image"})
                    return
                if not blob or len(blob) > MAX_IMAGE_BYTES:
                    self._json(413, {"error": "image exceeds 15 MiB limit"})
                    return
                images.append((blob, str(item.get("mime") or "image/png")))
            model = str(body.get("model") or default_model).strip()[:80] or default_model
            effort = str(body.get("effort") or default_effort).strip().lower()
            if effort not in ALLOWED_EFFORTS:
                effort = default_effort
            try:
                answer = run_codex_vision(
                    question, images, codex_bin=codex_bin, model=model, effort=effort, timeout=timeout,
                )
            except subprocess.TimeoutExpired:
                self._json(504, {"error": "codex exec timed out"})
                return
            except Exception as err:
                self._json(502, {"error": str(err)[:300]})
                return
            self._json(200, {"ok": True, "answer": answer, "model": model, "effort": effort})

    return Handler


def main() -> None:
    parser = argparse.ArgumentParser(description="HTTP bridge for Codex CLI vision queries.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8791)
    parser.add_argument("--token-file", type=Path, default=None)
    parser.add_argument("--codex-bin", default=shutil.which("codex") or "codex")
    parser.add_argument("--model", default="gpt-6-astra")
    parser.add_argument("--effort", default="high", choices=sorted(ALLOWED_EFFORTS))
    parser.add_argument("--timeout", type=float, default=180.0)
    args = parser.parse_args()

    token = ""
    if args.token_file is not None:
        token = args.token_file.read_text(encoding="utf-8").strip()
    elif os.environ.get("CODEX_VISION_TOKEN"):
        token = os.environ["CODEX_VISION_TOKEN"].strip()

    server = ThreadingHTTPServer(
        (args.host, args.port),
        make_handler(
            token=token,
            codex_bin=args.codex_bin,
            default_model=args.model,
            default_effort=args.effort,
            timeout=args.timeout,
        ),
    )
    print(f"codex-vision-bridge listening on http://{args.host}:{args.port} (model={args.model}, effort={args.effort})", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
