"""Freeze a part of the similar-glyph store, so that two versions can be run on the same input.

    python3 tools/similar-sync/bench/freeze.py STORE OUTPUT --waiting 8192

Every embedded crop stays in the gallery; `--waiting` of them, spread evenly over the vectors, are marked as
waiting for their neighbours. The vectors are linked, the neighbour lists copied. STORE is only read.
"""

import argparse
import shutil
from pathlib import Path

from glyph_atlas.similar_sync import open_inventory


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("store", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--waiting", type=int, default=8192)
    args = parser.parse_args()
    args.output.mkdir(parents=True)
    (args.output / "vectors.f16").symlink_to((args.store / "vectors.f16").resolve())
    shutil.copytree(args.store / "neighbours", args.output / "neighbours")
    db = open_inventory(args.output)
    db.execute("ATTACH ? AS held", (str(args.store / "inventory.sqlite"),))
    db.execute("INSERT INTO meta SELECT key, value FROM held.meta WHERE key IN ('dim', 'encoder')")
    db.execute("""INSERT INTO crops(crop_id, page_id, kind, label, vector_row, dirty_vec, dirty_nb, dirty_pub, updated_at)
                  SELECT crop_id, page_id, kind, label, vector_row, 0, 0, 0, 0 FROM held.crops
                  WHERE status='active' AND vector_row IS NOT NULL""")
    rows = [crop for crop, in db.execute("SELECT crop_id FROM crops ORDER BY vector_row")]
    step = len(rows) / args.waiting
    db.executemany("UPDATE crops SET dirty_nb=1 WHERE crop_id=?", [(rows[int(n * step)],) for n in range(args.waiting)])
    db.commit()
    print(len(rows), "crops,", db.execute("SELECT count(*) FROM crops WHERE dirty_nb=1").fetchone()[0], "waiting")


if __name__ == "__main__":
    main()
