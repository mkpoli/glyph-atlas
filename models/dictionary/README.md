# Dictionary character detector

Detector v2 trains a [ResNet-18](https://docs.pytorch.org/vision/stable/models/generated/torchvision.models.resnet18.html) feature pyramid on 512×512 RGB windows. The first training run downloads the ImageNet-1K weights into the Torch cache. Inference loads a local v2 checkpoint offline.

```sh
uv run --extra detector python -m models.dictionary.train manifest.json cells-v2-run1.safetensors --steps 4800
```

Choose a fresh checkpoint path for each training run. The trainer refuses to overwrite an existing file.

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

Use the [dictionary benchmark](../benchmark/dictionary.py) scan fields and source-pixel boxes, with training roles for `banxin` and `character`. Each training or development page needs at least one resolved cut. Source and review metadata may accompany the cuts.

| Role | Content |
| --- | --- |
| headword | 字頭 |
| gloss | 內文小字 |
| heading | 標題 or 韻目 |
| banxin | 版心 material |
| mark | Punctuation or separators |
| character | Known character box without a dictionary role, supervised for center and geometry only |
| unknown | Unresolved candidate, center ignored for training unless a resolved target shares its cell |

Mark a cut with `"verified": true` only after checking its annotation. One in four training windows focuses on a uniformly chosen verified target when available. Verified boxes take priority when centers share a stride-4 cell. Their box and role losses carry 24 times the provisional weight during training. Validation uses equal weights.

For historical texts with different editorial conventions, use `character` for aligned character boxes. Preserve lane and provenance metadata in the source layer. Main text in an ordinary book does not establish a dictionary headword.

Duplicate detection covers page IDs and identical bytes. Group alternate encodings and crops of the same scan before splitting. Locations without any annotation contribute to background loss. One window in four samples the whole page to include margins and blank regions.

## Inference

```python
from PIL import Image
from models.dictionary.predict import load, predict

model = load("cells-v2-run1.safetensors")
with Image.open("page.png") as page:
    candidates = predict(model, page, pitch=45)
    active = [cut for cut in candidates if cut["review"] is None]
```

Supply the estimated small-character size in source pixels. Training uses the median square root of gloss box area. On pages without glosses, it uses role-free character boxes. With fewer than 12 boxes in the selected group, it uses page width divided by 36. Use the same estimate from an initial pass or column layout at inference.

Store all returned candidates, including the review queue. Use the active subset for body scoring. Each source-pixel rectangle rounds outward to cover the predicted extent.

| Field | Meaning |
| --- | --- |
| `score` | Center score, with a proposal threshold of 0.4 by default |
| `role_score` | Confidence in the predicted role |
| `joint_score` | Product of the center and role scores |
| `view` | Whole page, cropped leaf or reduced page (`page`, `leaf`, `reduced`) |
| `review` | `None` for active body cuts, otherwise `non_body`, `low_confidence`, `overlap` or `seam` |

The whole page supplies body cuts at joint scores of at least 0.4. A second view can fill gaps at scores of at least 0.5 unless an active page box intersects the candidate and their centers lie within 0.45 pitch. Suppression within each view is role-specific.

### Layout

Pass `layout=predictor(page)` to use an upright scan's layout. The predictor supplies a two-dimensional body probability mask (`frame`), spread probability (`spread`), seam confidence (`support`) and normalized seam x coordinates at the top and bottom (`line`). The layout model and its weights are external to this trainer.

The body rectangle includes one pitch of context. A confident seam splits the rectangle into overlapping leaves. Center ownership follows the slope of the binding. If two views disagree at the seam, the higher joint score breaks the tie. When there is no usable crop, inference makes a second full-page pass at 80% scale.

## Training

The detector fuses strides 32, 16, 8 and 4 at P2. Box regression uses generalized IoU in pitch units, with penalties for clipped target area and center offset. Scale jitter spans 0.5× to 2× with changes to color, contrast and bleed-through.

The normalized RGB pages, padded targets and eight windows per batch must fit in GPU memory. The checkpoint records the manifest hash, ordered roles and step with the lowest sampled development loss.
