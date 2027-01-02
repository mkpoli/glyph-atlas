"""How far the vectors two versions of the embedding step made are apart: python3 same_vectors.py FIRST SECOND [DIM]"""

import json
import sys

import numpy as np

dim = int(sys.argv[3]) if len(sys.argv) > 3 else 512
a, b = (np.fromfile(path, np.float16).reshape(-1, dim).astype(np.float32) for path in sys.argv[1:3])
cosine = (a * b).sum(axis=1) / np.linalg.norm(a, axis=1) / np.linalg.norm(b, axis=1)
print(json.dumps({"vectors": len(a), "byte for byte the same": int((a == b).all(axis=1).sum()), "largest difference of a number": float(np.abs(a - b).max()),
                  "lowest cosine": round(float(cosine.min()), 6), "scores (x1000) that could move": int((cosine < 0.9995).sum())}))
