"""Read a frozen dictionary corpus. Blind pages supply identities only."""

import hashlib
import json
from io import BytesIO
from pathlib import Path

import numpy as np
from PIL import Image

ROLES = ("gloss", "headword", "heading", "banxin", "mark")
PITCH = 22
CHARACTER = len(ROLES)  # Box supervision without a dictionary role.


def verified(path: Path, expected: str) -> bytes:
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError(f"Checksum mismatch for {path.name}")
    return data


def manifest(raw: bytes) -> dict[str, list[dict]]:
    data = json.loads(raw)
    if type(data["version"]) is not int or data["version"] != 1:
        raise ValueError("Unsupported dictionary dataset version")
    groups = {"train": [], "dev": [], "blind": []}
    pages, hashes = set(), set()
    for row in data["scans"]:
        page, digest = row["page"], row["sha256"]
        if not page or page in pages or digest in hashes:
            raise ValueError(f"Duplicate page or image at {page}")
        if len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
            raise ValueError(f"Invalid SHA256 for {page}")
        pages.add(page)
        hashes.add(digest)
        split = row["split"]
        if split not in groups:
            raise ValueError(f"Unknown split for {page}")
        if split == "blind" and ("labels" in row or "labels_sha256" in row):
            raise ValueError(f"Blind labels in training manifest for {page}")
        fields = ["edition", "image"]
        if split != "blind":
            fields.extend(["labels", "labels_sha256"])
        if not all(isinstance(row.get(k), str) and row[k] for k in fields):
            raise ValueError(f"Missing scan metadata for {page}")
        groups[split].append(row)
    if not all(groups.values()):
        raise ValueError("Expected nonempty train, dev and blind splits")
    return groups


def targets(scan: dict) -> tuple[np.ndarray, float]:
    """Keep all archive records on disk. Unresolved centers are ignored."""
    reviewed = []
    rows = []
    unresolved = []
    for cut in scan["cuts"]:
        x, y, r, b = cut["box"]
        if not (0 <= x < r <= scan["width"] and 0 <= y < b <= scan["height"]):
            raise ValueError(f"Invalid box on {scan['page']}")
        checked = cut.get("verified", False)
        if type(checked) is not bool:
            raise ValueError("Expected a boolean verified flag")
        if cut["role"] == "unknown":
            unresolved.append((x, y, r, b, -1, 0))
        else:
            role = CHARACTER if cut["role"] == "character" else ROLES.index(cut["role"])
            (reviewed if checked else rows).append((x, y, r, b, role, int(checked)))
    boxes = np.asarray(reviewed + rows + unresolved, dtype=np.float32).reshape(-1, 6)
    gloss = boxes[boxes[:, 4] == ROLES.index("gloss")]
    if not len(gloss):
        gloss = boxes[boxes[:, 4] == CHARACTER]
    if not (rows or reviewed):
        raise ValueError(f"No resolved targets for {scan['page']}")
    # Title and contents pages may lack small text. Use the same approximate
    # pitch as inference on unclassified pages until a column estimate is available.
    if len(gloss) < 12:
        return boxes, PITCH * 36 / scan["width"]
    areas = (gloss[:, 2] - gloss[:, 0]) * (gloss[:, 3] - gloss[:, 1])
    return boxes, PITCH / float(np.median(np.sqrt(areas)))


def normalize(image: Image.Image, scale: float) -> np.ndarray:
    import cv2

    size = (round(image.width * scale), round(image.height * scale))
    if min(size) < 1 or size[0] * size[1] > 16_000_000:
        raise ValueError("Check the pitch estimate before resizing")
    method = cv2.INTER_AREA if scale < 1 else cv2.INTER_CUBIC
    return cv2.resize(np.asarray(image.convert("RGB")), size, interpolation=method)


def sample(root: Path, row: dict) -> tuple[np.ndarray, np.ndarray]:
    def local(key):
        path = (root / row[key]).resolve()
        if Path(row[key]).is_absolute() or not path.is_relative_to(root.resolve()):
            raise ValueError(f"Expected a relative {key} path inside the dataset")
        return path

    if row["split"] not in ("train", "dev"):
        raise ValueError("Reserved scan")
    scan = json.loads(verified(local("labels"), row["labels_sha256"]))
    if any(row[key] != scan[key] for key in ("page", "edition", "sha256")):
        raise ValueError(f"Label identity mismatch for {row['page']}")
    boxes, scale = targets(scan)
    with Image.open(BytesIO(verified(local("image"), row["sha256"]))) as image:
        if image.size != (scan["width"], scan["height"]):
            raise ValueError(f"Dimension mismatch for {row['page']}")
        rgb = normalize(image, scale)
        boxes[:, [0, 2]] *= rgb.shape[1] / image.width
        boxes[:, [1, 3]] *= rgb.shape[0] / image.height
    return rgb, boxes
