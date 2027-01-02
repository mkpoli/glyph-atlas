"""Compare the neighbour lists two versions of the comparing step wrote.

    python3 tools/similar-sync/bench/same_lists.py PYTHON RUST
"""

import json
import sqlite3
import sys
from pathlib import Path

import numpy as np

K, PART = 20, 400_000


def main() -> None:
    first, second = (Path(p) for p in sys.argv[1:3])
    marks = [sqlite3.connect(f"file:{p / 'inventory.sqlite'}?mode=ro", uri=True).execute(
        "SELECT crop_id, vector_row, status, dirty_nb, dirty_pub FROM crops ORDER BY crop_id") for p in (first, second)]
    report = {"marks that differ": sum(a != b for a, b in zip(*marks, strict=True))}
    for kind in ("sim", "diff"):
        ids = [np.memmap(p / f"neighbours/{kind}_ids.u64", np.uint64, "r").reshape(-1, K) for p in (first, second)]
        scores = [np.memmap(p / f"neighbours/{kind}_scores.i16", np.int16, "r").reshape(-1, K) for p in (first, second)]
        found = {"rows": len(ids[0]), "rows that differ": 0, "rows whose scores differ": 0, "largest score difference": 0,
                 "rows with other crops than ties at the end": 0, "examples": []}
        for start in range(0, len(ids[0]), PART):
            a, b = (np.asarray(x[start:start + PART]) for x in ids)
            p, q = (np.asarray(x[start:start + PART]).astype(np.int32) for x in scores)
            other = np.flatnonzero(((a != b) | (p != q)).any(axis=1))
            moved = np.flatnonzero((p != q).any(axis=1))
            found["rows that differ"] += len(other)
            found["rows whose scores differ"] += len(moved)
            if len(moved):
                found["largest score difference"] = max(found["largest score difference"], int(np.abs(p - q)[moved].max()))
            for row in other:
                # A crop in one list alone is a tie when its score is the last score of both lists.
                alone = [int(s) for x, y, s in ((a[row], b[row], p[row]), (b[row], a[row], q[row])) for s in s[~np.isin(x, y)]]
                if any(s != p[row, -1] or s != q[row, -1] for s in alone):
                    found["rows with other crops than ties at the end"] += 1
                if len(found["examples"]) < 3:
                    at = int(np.flatnonzero((a[row] != b[row]) | (p[row] != q[row]))[0])
                    found["examples"].append({"row": start + int(row), "place": at, "first": [int(a[row, at]), int(p[row, at])], "second": [int(b[row, at]), int(q[row, at])]})
        report[kind] = found
    print(json.dumps(report, indent=1))


if __name__ == "__main__":
    main()
