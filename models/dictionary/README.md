# Dictionary character detector

Train on whole scans with a frozen page split and a local CUDA device.

```sh
uv run --extra detector python -m models.dictionary.train manifest.json cells.safetensors --steps 4800
```

## Manifest

Use a JSON object with `version` set to 1 and a `scans` array. All three splits must be present.

| Field | Meaning |
| --- | --- |
| page | Unique page ID across editions |
| edition | Edition ID |
| sha256 | Lowercase SHA-256 of the source image, unique across all splits |
| split | train, dev or blind |
| image | Image path relative to the manifest |
| labels | Path to one scan JSON object, omitted on blind pages |
| labels_sha256 | SHA-256 of the label file, omitted on blind pages |

Use the [dictionary benchmark](../benchmark/dictionary.py) scan fields and source-pixel boxes, with an additional training role for `banxin`. Each training or development page needs at least one resolved cut. Source and review metadata may accompany the cuts.

| Role | Content |
| --- | --- |
| headword | 字頭 |
| gloss | 內文小字 |
| heading | 標題 or 韻目 |
| banxin | 版心 material |
| mark | Punctuation or separators |
| unknown | Unresolved candidate, center ignored for training unless a resolved target shares its cell |

Duplicate detection covers page IDs and identical bytes. Group alternate encodings and crops of the same scan before splitting. Locations without any annotation contribute to background loss. One window in four samples the whole page to include margins and blank regions.

## Inference

```python
from PIL import Image
from models.dictionary.predict import load, predict

model = load("cells.safetensors")
with Image.open("page.png") as page:
    candidates = predict(model, page, pitch=45)
```

Supply the estimated small-character size in source pixels. Training uses the median square root of gloss box area, falling back to page width divided by 36 when fewer than 12 gloss boxes exist. Use the same estimate from an initial pass or column layout at inference.

Predictions contain source-pixel boxes, roles, center scores and role scores. Store them as a separate candidate layer. Evaluate body characters against exhaustive annotations with the dictionary benchmark before promotion.

Training samples equal numbers of windows per scan in expectation. The normalized images and padded targets must fit in GPU memory. The checkpoint records the manifest hash, ordered roles and step with the lowest sampled development loss.
