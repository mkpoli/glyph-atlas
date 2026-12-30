#!/usr/bin/env bash
# Incremental multi-project changelog updater:
#   collect -> fast-exit if unchanged -> upload fresh English shards -> incremental translate -> upload translated shards
# Safe to run from a frequent systemd timer (uses flock to prevent overlapping runs).
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
PROJECTS_ROOT="${CHANGELOG_PROJECTS_ROOT:-$(cd "$REPO_ROOT/.." && pwd)}"
DATA_DIR="${CHANGELOG_DATA_DIR:-$REPO_ROOT/data/changelog}"
LOCK_FILE="${CHANGELOG_LOCK_FILE:-$DATA_DIR/.update.lock}"
STAMP_FILE="$DATA_DIR/.last-published.sha256"
TRANSLATE_LANE="${CHANGELOG_TRANSLATE_LANE:-codex}"
TRANSLATE_LIMIT="${CHANGELOG_TRANSLATE_LIMIT:-80}"
SKIP_TRANSLATE="${CHANGELOG_SKIP_TRANSLATE:-0}"
FORCE_PUBLISH="${CHANGELOG_FORCE_PUBLISH:-0}"

mkdir -p "$DATA_DIR"

# Acquire non-blocking lock if not already held by the systemd ExecStart wrapper.
if [[ "${CHANGELOG_FLOCK_HELD:-0}" != "1" ]]; then
  exec 9>"$LOCK_FILE"
  if ! flock -n 9; then
    echo "changelog update already running ($LOCK_FILE); exiting." >&2
    exit 75
  fi
fi

cd "$REPO_ROOT"

echo "[changelog] Collecting PRs across Philology projects..." >&2
python3 scripts/changelog/collect.py \
  --all-projects \
  --projects-root "$PROJECTS_ROOT" \
  --out "$DATA_DIR"

compute_digest() {
  python3 - "$DATA_DIR" <<'PY'
import hashlib, pathlib, sys
root = pathlib.Path(sys.argv[1])
h = hashlib.sha256()
for p in sorted(root.rglob("*.json")):
    rel = p.relative_to(root).as_posix()
    h.update(rel.encode())
    h.update(b"\0")
    h.update(p.read_bytes())
    h.update(b"\0")
print(h.hexdigest())
PY
}

NEW_DIGEST="$(compute_digest)"
OLD_DIGEST="$(cat "$STAMP_FILE" 2>/dev/null || true)"

if [[ "$FORCE_PUBLISH" != "1" && "$NEW_DIGEST" == "$OLD_DIGEST" ]]; then
  echo "[changelog] No changes since last publish ($NEW_DIGEST); skipping translate & upload." >&2
  exit 0
fi

# Publish fresh English shards immediately so newly merged PRs appear on /changelog right away.
echo "[changelog] Publishing updated shards to R2..." >&2
python3 scripts/changelog/publish.py --data-dir "$DATA_DIR" --upload

if [[ "$SKIP_TRANSLATE" != "1" ]]; then
  PROJECTS="$(python3 -c "import json; print(' '.join(p['id'] for p in json.load(open('scripts/changelog/projects.json'))['projects']))")"
  for proj in $PROJECTS; do
    if [[ ! -f "$DATA_DIR/$proj/en.json" ]]; then
      continue
    fi
    echo "[changelog] Incremental translate for $proj (lane=$TRANSLATE_LANE, limit=$TRANSLATE_LIMIT)..." >&2
    python3 scripts/changelog/translate.py \
      --project "$proj" \
      --all-langs \
      --lane "$TRANSLATE_LANE" \
      --user-visible-only \
      --limit "$TRANSLATE_LIMIT" \
      --data-dir "$DATA_DIR" || echo "[changelog] Warning: translate failed for $proj (continuing)" >&2
  done

  POST_DIGEST="$(compute_digest)"
  if [[ "$POST_DIGEST" != "$NEW_DIGEST" ]]; then
    echo "[changelog] Publishing translated shards to R2..." >&2
    python3 scripts/changelog/publish.py --data-dir "$DATA_DIR" --upload
    NEW_DIGEST="$POST_DIGEST"
  fi
fi

printf '%s\n' "$NEW_DIGEST" > "$STAMP_FILE"
echo "[changelog] Done (digest=$NEW_DIGEST)." >&2
