"""Run the Python comparing step on a copy of a frozen store and say where its time goes.

    python3 tools/similar-sync/bench/compare_python.py FROZEN COPY [--waiting N]
"""

import argparse
import json
import resource
import shutil
import time
from collections import defaultdict
from pathlib import Path

from glyph_atlas import similar_sync as sync


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("frozen", type=Path)
    parser.add_argument("copy", type=Path)
    args = parser.parse_args()
    shutil.copytree(args.frozen, args.copy, symlinks=True)
    spent: dict[str, list[float]] = defaultdict(lambda: [0.0, 0.0])

    def timed(name, function):
        def run(*a, **k):
            wall, cpu = time.perf_counter(), time.process_time()
            try:
                return function(*a, **k)
            finally:
                spent[name][0] += time.perf_counter() - wall
                spent[name][1] += time.process_time() - cpu
        return run

    sync._Gallery.__init__ = timed("load the gallery", sync._Gallery.__init__)
    sync._Gallery.__call__ = timed("score, all", sync._Gallery.__call__)
    sync._Gallery._torch = timed("score, on the GPU", sync._Gallery._torch)
    sync._merge_candidates = timed("merge into lists", sync._merge_candidates)
    wall, cpu = time.perf_counter(), time.process_time()
    result = sync.update_neighbours(args.copy)
    spent["whole step"] = [time.perf_counter() - wall, time.process_time() - cpu]
    spent["score, join on the CPU"] = [a - b for a, b in zip(spent.pop("score, all"), spent["score, on the GPU"], strict=True)]
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 2**20
    print(json.dumps({**result, "peak_gib": round(peak, 2),
                      "seconds": {name: {"wall": round(w, 1), "cpu": round(c, 1)} for name, (w, c) in spent.items()}}, indent=1))


if __name__ == "__main__":
    main()
