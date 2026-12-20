"""Lightweight HTTP bridge exposing the latest local han2ids checkpoint for fish-bot.

Run on the GPU/CPU host that has the `han2ids` package and checkpoints (e.g. over Tailscale):

    uv --directory ~/projects/Philology/han2ids run python /path/to/han2ids_bridge.py \
        --host 127.0.0.1 --port 8792 --models-dir ~/projects/Philology/han2ids/models \
        --token-file /path/to/token

`fish-bot` calls POST /read with JSON:
    {"image_b64": "...", "mime": "image/png", "top_k": 5, "tta": true}
"""

from __future__ import annotations

import argparse
import base64
import binascii
import hmac
import io
import json
import os
import re
import threading
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

MAX_IMAGE_BYTES = 15 * 1024 * 1024
MAX_BODY_BYTES = 22 * 1024 * 1024
_VERSION_RE = re.compile(r"^han2ids-v(\d+)\.(\d+)(?:\.(\d+))?(?:[a-z0-9_-]*)\.pt$", re.IGNORECASE)


def find_latest_checkpoint(models_dir: Path) -> Path:
    """Pick the highest-version final han2ids-v*.pt checkpoint (skipping intermediate -epoch* files)."""
    candidates: list[tuple[tuple[int, int, int, float], Path]] = []
    for path in models_dir.glob("han2ids-v*.pt"):
        name = path.name
        if "-epoch" in name or not path.is_file():
            continue
        m = _VERSION_RE.match(name)
        if not m:
            continue
        ver = (int(m.group(1)), int(m.group(2)), int(m.group(3) or 0), path.stat().st_mtime)
        candidates.append((ver, path))
    if not candidates:
        raise FileNotFoundError(f"no han2ids-v*.pt checkpoints found in {models_dir}")
    candidates.sort(key=lambda item: item[0], reverse=True)
    return candidates[0][1]


def is_device_fault(error: BaseException) -> bool:
    """Whether a failed read left the GPU context unusable: every later read in this process fails
    the same way, so only a fresh process recovers."""
    text = str(error)
    return "CUDA error" in text or "cudaError" in text or type(error).__name__ == "AcceleratorError"


def make_handler(
    *,
    token: str,
    reader: Any,
    checkpoint_name: str,
    lock: threading.Lock,
    on_device_fault: Callable[[], None] | None = None,
) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: Any) -> None:
            return

        def _send_json(self, status: int, payload: dict[str, Any]) -> None:
            raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _authorized(self) -> bool:
            if not token:
                return True
            auth = self.headers.get("Authorization", "")
            return auth.startswith("Bearer ") and hmac.compare_digest(auth[7:].strip(), token)

        def do_GET(self) -> None:
            if self.path.rstrip("/") == "/health":
                self._send_json(200, {"ok": True, "checkpoint": checkpoint_name})
                return
            self._send_json(404, {"error": "not found"})

        def do_POST(self) -> None:
            if self.path.rstrip("/") != "/read":
                self._send_json(404, {"error": "not found"})
                return
            if not self._authorized():
                self._send_json(401, {"error": "unauthorized"})
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                self._send_json(400, {"error": "invalid content-length"})
                return
            if length <= 0 or length > MAX_BODY_BYTES:
                self._send_json(413, {"error": "request body too large or empty"})
                return
            try:
                body = json.loads(self.rfile.read(length).decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                self._send_json(400, {"error": "invalid json"})
                return
            if not isinstance(body, dict):
                self._send_json(400, {"error": "body must be a JSON object"})
                return
            raw_b64 = body.get("image_b64")
            if not isinstance(raw_b64, str) or not raw_b64.strip():
                self._send_json(400, {"error": "image_b64 is required"})
                return
            try:
                img_bytes = base64.b64decode(raw_b64, validate=True)
            except (binascii.Error, ValueError):
                self._send_json(400, {"error": "invalid base64 image"})
                return
            if not img_bytes or len(img_bytes) > MAX_IMAGE_BYTES:
                self._send_json(413, {"error": "image exceeds 15 MB limit"})
                return
            top_k = body.get("top_k", 5)
            if not isinstance(top_k, int) or isinstance(top_k, bool):
                top_k = 5
            top_k = max(1, min(10, top_k))
            tta = bool(body.get("tta", True))
            dialect = body.get("dialect")
            if not isinstance(dialect, str) or not dialect.strip():
                dialect = "zitools" if getattr(reader, "prefix_tokens", None) and "<zitools>" in reader.prefix_tokens else "raw"
            try:
                from PIL import Image

                with Image.open(io.BytesIO(img_bytes)) as opened:
                    image = opened.convert("RGB")
                with lock:
                    if top_k > 1:
                        readings = reader.read_topk(image, k=top_k, tta=tta, dialect=dialect)
                    else:
                        readings = [reader.read(image, tta=tta, dialect=dialect)]
            except Exception as err:
                if on_device_fault is not None and is_device_fault(err):
                    self._send_json(503, {"error": "the GPU reader is restarting; try again in a minute"})
                    self.wfile.flush()
                    on_device_fault()
                    return
                self._send_json(502, {"error": str(err)[:400]})
                return
            self._send_json(200, {
                "ok": True,
                "checkpoint": checkpoint_name,
                "readings": [
                    {
                        "ids": item.ids,
                        "confidence": round(float(item.confidence), 4),
                        "variant": getattr(item, "variant", ""),
                        "valid": bool(getattr(item, "valid", True)),
                    }
                    for item in readings
                ],
            })

    return Handler


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="HTTP bridge for fish-bot han2ids_read")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8792)
    parser.add_argument("--checkpoint", type=Path, default=None, help="explicit han2ids .pt checkpoint")
    parser.add_argument("--models-dir", type=Path, default=None, help="directory containing han2ids-v*.pt models")
    parser.add_argument("--token-file", type=Path, default=None)
    args = parser.parse_args(argv)

    token = os.environ.get("HAN2IDS_TOKEN", "").strip()
    if args.token_file is not None:
        token = args.token_file.read_text(encoding="utf-8").strip()

    checkpoint = args.checkpoint
    if checkpoint is None:
        env_ckpt = os.environ.get("HAN2IDS_MODEL", "").strip()
        if env_ckpt:
            checkpoint = Path(env_ckpt)
        elif args.models_dir is not None:
            checkpoint = find_latest_checkpoint(args.models_dir)
        else:
            raise SystemExit("Pass --checkpoint or --models-dir (or set HAN2IDS_MODEL)")

    from han2ids.infer import Han2IDS

    reader = Han2IDS(checkpoint)

    def restart() -> None:
        # The unit restarts on failure; a clean shutdown would leave the bridge down.
        print("han2ids_bridge: GPU fault, exiting for a restart", flush=True)
        os._exit(1)

    server = ThreadingHTTPServer(
        (args.host, args.port),
        make_handler(
            token=token,
            reader=reader,
            checkpoint_name=checkpoint.name,
            lock=threading.Lock(),
            on_device_fault=restart,
        ),
    )
    print(f"han2ids_bridge listening on http://{args.host}:{args.port} (checkpoint={checkpoint.name})", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
