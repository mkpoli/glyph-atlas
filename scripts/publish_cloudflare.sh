#!/usr/bin/env bash
# Upload a sealed publication: every object to R2 first, then the SQL parts to D1 in order.
# Nothing reaches D1 unless every object is in R2, so no row names a pack that is missing.
set -euo pipefail
publication="$(cd "$1" && pwd)"
cd "$(dirname "$0")/../apps/cloudflare"
# A manifest without SQL parts (a full seal keeps its SQL in catalogue.sql) is refused before any upload.
mapfile -t parts < <(jq -er '.sql[]' "$publication/publication.json")
[ "${#parts[@]}" -gt 0 ] || { echo "no SQL parts in $publication/publication.json" >&2; exit 1; }

# Each object put is recorded, so a rerun after a failed or interrupted upload sends only the rest.
# Objects are content-addressed, so sending one twice is harmless.
uploaded="$publication/uploaded.txt"
touch "$uploaded"
jq -r '.objects[].key' "$publication/publication.json" > "$publication/keys.txt"
total=$(wc -l < "$publication/keys.txt")
for round in 1 2 3 4; do
  jq -r '.objects[] | "\(.key) \(.file)"' "$publication/publication.json" |
    while read -r key file; do grep -qxF "$key" "$uploaded" || echo "$key $file"; done > "$publication/pending.txt"
  [ -s "$publication/pending.txt" ] || break
  echo "r2 round $round: $(wc -l < "$publication/pending.txt") of $total objects to send"
  # Each finished put prints how many of the publication's objects are in R2 and how large it was.
  xargs -P 4 -L 1 sh -c 'rclone copyto "'"$publication"'/$1" "b2:glyph-atlas/$0" --no-check-dest \
    --header-upload "Content-Type: application/octet-stream" >/dev/null 2>&1 && echo "$0" >> "'"$uploaded"'" &&
    echo "r2 $(sort -u "'"$uploaded"'" | grep -cxFf "'"$publication/keys.txt"'")/'"$total"' $(du -h "'"$publication"'/$1" | cut -f1) $0" ||
    echo "r2 failed $0 (retried next round)"' \
    < "$publication/pending.txt" || true
done
missing=$(jq -r '.objects[].key' "$publication/publication.json" | grep -cvxFf "$uploaded" || true)
[ "$missing" -eq 0 ] || { echo "$missing objects did not upload; rerun to send them" >&2; exit 1; }

# A part fails whole and changes nothing, and D1 takes one import at a time, so a refused part is
# retried; every part is written to be applied again safely. d1_import.sh confirms each part by a
# stamp it reads back, since wrangler can report an applied import as failed.
for part in "${parts[@]}"; do
  echo "d1 $part"
  ../../scripts/d1_import.sh "$publication/$part" || { echo "$part did not apply; rerun to continue" >&2; exit 1; }
done
# The homepage gallery deals copies of published records; bring them up to date with the rows just
# written. The parts go beside the publication, in a directory of their own for each run.
gallery="$publication/gallery-$(date -u +%Y%m%dT%H%M%SZ)"
uv run ../../scripts/fill_corpus_gallery.py "$gallery"
for part in "$gallery"/*.sql; do
  echo "d1 $part"
  ../../scripts/d1_import.sh "$part" || { echo "$part did not apply; rerun the gallery refill" >&2; exit 1; }
done
echo "published"
