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

Store all returned candidates, including the review queue. For body scoring, select active cuts with role `headword` or `gloss`. Each source-pixel rectangle rounds outward to cover the predicted extent.

| Field | Meaning |
| --- | --- |
| `score` | Center score, with a proposal threshold of 0.4 by default |
| `role_score` | Confidence in the predicted role |
| `joint_score` | Center score times confidence in the winning role |
| `body_score` | Combined probability of headword and gloss |
| `body_joint` | Center score times body probability on body proposals from the page |
| `detected_box` | Original rectangle when the active crop gains an edge |
| `view` | Whole page, cropped leaf or reduced page (`page`, `leaf`, `reduced`) |
| `review` | `None` for active text, otherwise `non_body`, `low_confidence`, `overlap`, `seam`, `separator`, `banxin` or `blank` |

Use `front_matter=True` on known preface or contents pages to label ordinary text as `other_text`. The checkpoint has no page-type classifier. Headings remain active as `heading` and folds, rulers and separators stay separate as `banxin` or `mark`.

A body proposal on the page needs a winning body role and at least 0.9 combined body probability. The normal joint threshold is 0.4. A secondary body center within 0.2 pitch can confirm a split reading when both center scores reach 0.4 and their mean times the page body probability reaches 0.4. The second view needs a center score of 0.6 or the same role with at least 0.7 confidence.

Previously accepted page centers take priority over recoveries. The higher body joint score resolves competing recoveries. A second view can fill uncovered locations at joint score 0.5. When a nearby page proposal has less than 0.9 body probability, the secondary reading also needs 0.9 role confidence. Intersecting proposals within 0.45 pitch of an active page center stay available for review.

The separator check flags isolated rings above headwords. After layout, the decoder checks for repeated rings of similar size above different entries, including rings at a column boundary against the frame. Each qualifying gloss crop moves to `separator` review as a `mark` with its original box and detected role, even when several crops show the same ring.

Where another view supports an extension and ink reaches an edge, the crop may expand symmetrically by up to 5% of a pitch on each side. This symmetric adjustment cannot increase overlap with another active box.

A printed fish-tail beside a vertical frame line identifies the fold on single leaves. The decoder flags proposals beyond the line as `banxin` and checks for stacked title characters near the tops of columns. A wide numeral prefix can also indicate a heading on other scans. The output uses `role` for the effective classification and `detected_role` for any superseded model reading. Confidence scores refer to the original reading.

For pitches of 96 pixels or more, a stroke reaching the edge can extend a box to a nearby blank line within 10% of a pitch. The expanded box must avoid the inner 80% of each other active box. Faint strokes and ink belonging to a neighbor can still be ambiguous.

### Printed rhyme numbers

A short, isolated column can contain a numbered rhyme title followed by a smaller annotation on the right. After checking the column rules, spacing, blank left lane and absence of entry separators, the decoder checks for a numeral above the rhyme name. It compares unfamiliar shapes to the three 40×40 reference masks in `rhyme-numerals.png` with a three-pixel translation allowance and a minimum normalized correlation of 0.80.

Each grayscale panel averages the binary `_glyph_mask` results for the listed 廣韻・四庫全書・原本 v2.5 proposals, multiplied by 255 and rounded to the nearest integer. The panels run from left to right in table order.

| Numeral | Source page / proposal index |
| --- | --- |
| 四 | 0394/142, 0476/38, 0486/87, 0575/64, 0606/85, 0634/75, 0664/154, 0838/182 |
| 五 | 0163/105, 0495/202, 0500/70, 0686/63 |
| 八 | 0290/171, 0406/169, 0467/172, 0589/121, 0612/168 |

### Terminal 同用

An isolated rhyme note ending in 同 may have a final 用 in low-confidence review. The page and one secondary view must agree on the same gloss box, with detector scores of at least 0.55 in both and 0.75 in one. A competing box in the interior, a separator, ink in the other lane or text in the trailing gap blocks recovery.

The decoder checks both characters against `rhyme-ending.png` using the same normalization and matching threshold as the numerals. The central stem distinguishes 用 from 同. Only the page cut becomes an active heading, with its original role and review reason recorded in `detected_role` and `previous_review`.

| 廣韻・四庫全書・原本 v2.5 | Source page / 同 index / 用 index |
| --- | --- |
| 0031–0290 | 0031/244/291, 0121/85/113, 0153/181/121, 0163/186/82, 0263/259/280, 0284/101/380, 0290/142/141 |
| 0329–0467 | 0329/95/107, 0392/154/16, 0400/95/125, 0434/158/82, 0448/92/61, 0458/143/116, 0467/75/86 |
| 0476–0612 | 0476/88/137, 0495/97/183, 0500/132/291, 0559/102/74, 0589/69/93, 0597/148/183, 0612/128/96 |
| 0634–0838 | 0634/92/140, 0686/142/128, 0753/186/108, 0763/104/166, 0811/309/109, 0838/187/38 |

### Layout

Pass `layout=predictor(page)` to use an upright scan's layout. The predictor supplies a two-dimensional body probability mask (`frame`), spread probability (`spread`), seam confidence (`support`) and normalized seam x coordinates at the top and bottom (`line`). The layout model and its weights are external to this trainer.

The body rectangle includes one pitch of context. A confident seam splits the rectangle into overlapping leaves. Center ownership follows the slope of the binding. If two views disagree at the seam, the higher joint score breaks the tie. When there is no usable crop, inference makes a second full-page pass at 80% scale.

An optional `banxin` probability mask shares the `frame` grid. A confident spread needs fold evidence near the fitted seam (vertical or sloped) and weak body evidence there. This includes titles printed on the fold, even when their initial role is heading or other_text. Fold proposals retain any earlier review reason in `previous_review`.

Two active glosses can send a covering headword to overlap review when they occupy the same row, each has a stronger joint score and together they cover at least 75% of the headword. A continuous ink bridge protects a compound headword.

Within a column, a weak gloss can cover part of one glyph or straddle two stacked glyphs. It goes to overlap review only when the second view confirms the stronger active reading or pair and those boxes cover at least 85% of the weak proposal. On pages or nearby columns where most glosses are wider than tall, short readings stay active.

A low-confidence left gloss on blank paper beside a printed right gloss immediately above a headword goes to `blank` review. The ink check leaves about one sixth of each side outside the core. An isolated stroke at the rim still counts, while ink from a neighboring character can extend over the crop boundary.

A note with an odd number of characters leaves the last left cell unprinted, and the detector can still complete the pair. A left gloss with a joint score below 0.75, at the end of its lane and above a headword or the column's end, goes to `blank` review when the middle of the cell outside every other accepted cut is empty. A stroke, dot or group of specks darker than the paper's own grain keeps the cut active, as does a flat stroke under the box of the character above. Show-through, stains and red notes therefore leave some empty cells active.

A straight rule on an otherwise empty gloss can trigger `blank` review anywhere on the page. It must span the full outer edge or continue alongside the crop. A padded frame corner needs a joint score below 0.65, evidence of both lines outside the crop and a detached, broken trace inside. Faint ink and broken rulings can still be ambiguous.

## Training

The detector fuses strides 32, 16, 8 and 4 at P2. Box regression uses generalized IoU in pitch units, with penalties for clipped area, the largest fractional edge shortfall and center offset. Heading and mark targets receive three times their usual role weight. Scale jitter spans 0.5× to 2× with changes to color, contrast and bleed-through.

The normalized RGB pages, padded targets and eight windows per batch must fit in GPU memory. The checkpoint records the manifest hash, ordered roles and step with the lowest sampled development loss.
