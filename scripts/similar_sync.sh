#!/usr/bin/env bash
# Resumable continuous similarity sync wrapper for systemd timer execution.
# - Checks free GPU VRAM before launching heavy work (exits 75 for clean retry when busy).
# - Runs `atlas similar sync` against atlas-v3, bootstrapping legacy vectors if present.
set -euo pipefail

echo "similar_sync: code $(git -C "$(dirname "$0")" describe --always --dirty --abbrev=12)"

ROOT="${GLYPH_ATLAS_ROOT:-$(cd "$(dirname "$0")/.." && pwd -P)}"
ATLAS_OUT="${ATLAS3_OUT:-$ROOT/work/atlas-v3/out}"
STORE="${SIMILAR_STORE:-$ROOT/work/similar/v3}"
CHECKPOINT="${SIMILAR_CHECKPOINT:-$ROOT/models/classifier/artifacts/best.pt}"
MIN_FREE_VRAM_MB="${MIN_FREE_VRAM_MB:-6000}"

# Skip gracefully if GPU has less than MIN_FREE_VRAM_MB free (e.g. training job running).
if command -v nvidia-smi >/dev/null 2>&1; then
  free_mb="$(nvidia-smi --query-gpu=memory.free --format=csv,noheader,nounits | head -n1 | tr -d ' ')"
  if [ -n "$free_mb" ] && [ "$free_mb" -lt "$MIN_FREE_VRAM_MB" ]; then
    echo "similar_sync: only ${free_mb} MiB free VRAM (< ${MIN_FREE_VRAM_MB} MiB); deferring" >&2
    exit 75
  fi
fi

legacy_args=()
for rev in f80c9ee38c0adcf8 0a82edb62d862c2b; do
  if [ -d "$ROOT/work/similar/$rev" ]; then
    legacy_args+=(--legacy "$ROOT/work/similar/$rev")
  fi
done

exec "$ROOT/.venv/bin/atlas" similar sync \
  --store "$STORE" \
  --atlas-out "$ATLAS_OUT" \
  --checkpoint "$CHECKPOINT" \
  --work-root "$ROOT/work" \
  --max-minutes "${SIMILAR_MAX_MINUTES:-100}" \
  --max-embed "${SIMILAR_MAX_EMBED:-300000}" \
  "${legacy_args[@]}" \
  "$@"
