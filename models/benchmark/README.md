# Single-crop recognizer benchmark

`bench.py` measures how well a recognizer names the character in one crop, the way the review
panel uses it: up to five answers, best first. A crop counts at k when its character is among the
first k answers; a character the recognizer cannot name counts as a miss. `family` also accepts
the other form of a 新字・旧字 pair, because CODH merged those forms.

## Sets

| set | crops | what it is |
| --- | ---: | --- |
| `codh-test` | 45,981 | CODH's four test books (`data/splits/codh.tsv`): every kanji crop and 12,000 of the others |
| `hilab-test` | 37,606 | HI Lab crops in the held-out tenth of `hilab_split`, drawn by blocks of 200 ids |
| `atlas-reviewed` | 260 | crops whose character a person confirmed (124) or corrected (136) on the review site (`reviewed.py`) |

The crops the atlas extracted from transcriptions (`ex:` ids) are not a test set. The extraction
kept a crop only when the recognizers agreed with the transcription
(`glyph_atlas.extraction_queue`), so those labels favour the models that chose them.

`atlas-reviewed` is small and drawn from the site's own crops (85 `ex:`, 58 `ar:`, 44 `hk:` and 37 `hl:` crops, and 36 CODH and
Hanja glyphs),
so it serves as a check on those images rather than a ranking. The sections below dated before
2026-09-29 were measured on its first 168 crops. Its `corrected` group holds the crops a person relabelled, where
a suggestion matters most.

## Models

- `atlas`: the served Atlas classifier (`models/classifier/artifacts/classifier.onnx`).
- `ndl`: NDLkotenOCR-Lite's PARSeq line model reading one crop; `ndl-pad` pads the crop onto a
  line-shaped canvas instead of stretching it.
- `metom`: SakanaAI's Metom (https://huggingface.co/SakanaAI/Metom, Apache-2.0), a ViT over 2,703
  CODH characters. It was trained on a random split of all of CODH, so it has seen crops of CODH's
  test books; its `codh-test` score is not a held-out measure.
- `soramaru`: Soramaru's classifier (https://huggingface.co/yuta1984/soramaru_kuzushiji_ai,
  CC BY-SA 4.0), a ConvNeXt-tiny at 384×384 over 3,673 characters by Yuta Hashimoto (yuta1984),
  trained on the Kaggle Kuzushiji Recognition pages and the HI Lab crops. Its README states no split
  of the HI Lab crops, so `hilab-test` may overlap its training data. The Kaggle data differs from
  CODH's dataset (https://codh.rois.ac.jp/competition/kaggle/), so whether `codh-test` overlaps it
  is uncertain. `soramaru` crops the centre square, as its demo does; `soramaru-pad` pads to a white
  square instead.
- `onnx:PATH`: any exported classifier with its `classes.json` beside it.
- Merged lists: `served` is NDL's answers followed by the classifier's (the panel's order before
  `suggestions.rank`); `interleave` alternates the classifier's and NDL's, classifier first (the
  order `rank` gives); `atlas+metom` and `atlas+soramaru` alternate the classifier's answers
  with Metom's or Soramaru's.

```
uv run python models/benchmark/bench.py --set codh-test --limit 8000 --model atlas ndl served interleave
METOM=path/to/snapshot uv run --with einops python models/benchmark/bench.py --set hilab-test --model metom
```

## Results (2026-09-26)

Top-1 / top-5, percent. `results/` holds every breakdown by script.

| model | codh-test (8,000) | hilab-test | atlas-reviewed | corrected (49) |
| --- | --- | --- | --- | --- |
| `atlas` | 88.4 / 92.9 | 46.7 / 59.8 | 83.3 / 86.3 | 55.1 / 63.3 |
| `ndl` | 52.6 / 61.4 | 16.3 / 21.3 (8,000) | 70.8 / 75.0 | 49.0 / 61.2 |
| `ndl-pad` | 44.0 / 50.4 | | | |
| `served` | 52.6 / 94.7 | 16.3 / 59.2 (8,000) | 70.8 / 91.1 | 49.0 / 79.6 |
| `interleave` | 88.4 / 94.9 | 46.6 / 59.9 (8,000) | 83.3 / 91.1 | 55.1 / 79.6 |
| `metom` | 95.5 / 98.4 (seen in training, all 45,981) | 41.4 / 61.3 | 81.5 / 94.6 | 67.3 / 85.7 |
| `atlas+metom` | | 46.7 / 64.4 | 83.3 / 93.5 | 55.1 / 81.6 |

## Backbones (2026-09-26)

Each backbone trained on the same CODH + HI Lab manifests (`models/classifier/build_combined.py`,
3,428 classes) for two epochs of half the training crops each, with the same optimiser and
brightness-contrast jitter, then measured here. Top-1 / top-5, percent; `atlas-reviewed` had 168
crops, 49 of them corrected.

| backbone | licence | input | codh-test | hilab-test | atlas-reviewed | corrected |
| --- | --- | ---: | --- | --- | --- | --- |
| ConvNeXt-tiny, `fb_in22k_ft_in1k` | Apache-2.0 | 96 | 88.2 / 95.9 | 71.4 / 86.9 | 84.5 / 93.5 | 67.3 / 83.7 |
| ConvNeXt-tiny, `fb_in22k_ft_in1k` | Apache-2.0 | 128 | 88.8 / 96.2 | 72.4 / 87.6 | 87.5 / 94.0 | 71.4 / 85.7 |
| ConvNeXt V2-tiny, `fcmae_ft_in22k_in1k` | CC BY-NC 4.0 | 96 | 88.8 / 96.0 | 72.6 / 87.9 | 86.9 / 94.0 | 67.4 / 85.7 |
| ConvNeXt-tiny, `dinov3_lvd1689m` | DINOv3 Licence | 96 | 90.0 / 96.6 | 73.9 / 88.7 | 87.5 / 93.5 | 71.4 / 83.7 |
| DINOv2 ViT-S/14 reg4, `lvd142m` | Apache-2.0 | 112 | 89.2 / 96.3 | 72.0 / 87.8 | 86.9 / 94.6 | 69.4 / 85.7 |
| EVA-02 Small, `mim_in22k` | MIT | 112 | 88.6 / 96.1 | 70.8 / 86.8 | 86.9 / 93.5 | 71.4 / 83.7 |
| DeiT III Small, `fb_in22k_ft_in1k` | Apache-2.0 | 128 | 88.4 / 96.0 | 69.9 / 86.5 | 83.3 / 93.5 | 69.4 / 85.7 |
| CAFormer-S18, `sail_in22k_ft_in1k` | Apache-2.0 | 96 | 89.5 / 96.5 | 73.4 / 88.7 | 88.1 / 94.0 | 73.5 / 85.7 |
| CAFormer-S36, `sail_in22k_ft_in1k` | Apache-2.0 | 96 | 89.7 / 96.5 | 74.6 / 89.1 | 86.9 / 92.3 | 69.4 / 79.6 |
| CAFormer-S18, `sail_in22k_ft_in1k` | Apache-2.0 | 128 | 90.1 / 96.7 | 74.2 / 88.9 | 87.5 / 94.6 | 67.3 / 83.7 |

ConvNeXt V2's weights forbid commercial use and the DINOv3 licence requires a "Built with DINOv3"
notice, so neither is served. The CAFormer-S18 at 128, trained for ten full epochs, is the served
classifier (`models/classifier/README.md`); its results are in `results/final-caformer128-*.json`:
92.3 / 97.1 on `codh-test`, 80.9 / 91.7 on `hilab-test`, 89.9 / 95.2 on `atlas-reviewed` and
69.4 / 85.7 on its corrected crops.

## Soramaru (2026-09-27)

The served CAFormer (`atlas`) against Soramaru, top-1 / top-5, percent:

| model | codh-test | hilab-test | atlas-reviewed | corrected (49) |
| --- | --- | --- | --- | --- |
| `atlas` | 92.3 / 97.1 | 80.9 / 91.7 | 89.9 / 95.2 | 69.4 / 85.7 |
| `soramaru` | 86.2 / 95.0 | 94.4 / 98.0 (may overlap its training) | 84.5 / 94.6 | 59.2 / 87.8 |
| `soramaru-pad` | | | 75.0 / 86.9 | 49.0 / 73.5 |
| `atlas+soramaru` | 92.3 / 98.3 | 80.9 / 98.1 | 89.9 / 95.8 | 69.4 / 87.8 |

On `codh-test` hiragana, `atlas` reads 93.2 / 99.5 and `soramaru` 77.6 / 94.6. The full breakdowns
are in `results/soramaru-*.json`.

## Reviewed crops (2026-09-29)

`atlas-reviewed` refreshed from the site's reviews: 260 crops, 136 of them corrected. Top-1 / top-5,
percent; `results/reviewed-2026-09-29-atlas-reviewed.json` holds the breakdowns.

| model | all (260) | corrected (136) | han (169) | hiragana (48) | katakana (42) |
| --- | --- | --- | --- | --- | --- |
| `atlas` | 85.4 / 94.6 | 74.3 / 91.2 | 93.5 / 98.2 | 68.8 / 91.7 | 71.4 / 83.3 |
| `soramaru` | 82.3 / 93.5 | 71.3 / 90.4 | 89.9 / 97.6 | 79.2 / 87.5 | 54.8 / 83.3 |
| `atlas+soramaru` | 85.4 / 95.8 | 74.3 / 93.4 | 93.5 / 99.4 | 68.8 / 93.8 | 71.4 / 83.3 |
| `ndl` | 63.1 / 70.4 | 48.5 / 61.8 | 65.1 / 69.2 | 70.8 / 75.0 | 45.2 / 69.0 |
| `interleave` | 85.4 / 95.0 | 74.3 / 91.9 | 93.5 / 98.8 | 68.8 / 89.6 | 71.4 / 85.7 |

Soramaru leads on hiragana at top-1 (79.2 against 68.8), the script where `atlas` also trails on
`codh-test` and `hilab-test`.

## Cuts (2026-11-14)

`cuts.py` measures a cutter, where `bench.py` measures a recognizer. It gives the cutter what the
collection's extraction has, a page image and each line's box and transcription, on pages of CODH's
held-out books, and compares the box the cutter returns for each character with CODH's. A character
is cut when the two boxes reach IoU 0.5; yield is the share of characters cut and accepted, precision
the share of accepted boxes that are cut. The lines are put together from CODH's boxes in reading
order, each widened by 12% of its width; `--slack` also lengthens them.

```
python models/benchmark/cuts.py build
python models/benchmark/cuts.py run --cutter lattice --split test --pages 40
```

160 pages of the four `test` books, 44,194 characters (`results/cuts-*-test.json`):

| cutter | boxed | cut | yield | precision | mean IoU | s/page |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `consensus` | 95.9% | 89.4% | 37.1% | 99.7% | 0.892 | 27.6 |
| `lattice` | 95.1% | 91.4% | 63.3% | 99.8% | 0.886 | 3.6 |

`consensus` is the extraction policy `single-character-consensus-v3`: whole detector boxes aligned by
`glyph_atlas.align`, published when the classifier and NDLkotenOCR both read the character. It
withheld 16,408 characters for a reading that disagreed and 9,708 at the alignment; 98.7% and 55.6%
of those boxes were cut. `lattice` is `glyph_atlas.cut` (`models/cutter/README.md`).

`run --shrink 0.5` resizes every page and its boxes to half, as a scan of small writing would be.
There `lattice` publishes 60.7% at 99.8%, and `lattice-own`, the same cutter with the detector kept
at the page's own size, 42.2% at 99.8% (`results/cuts-lattice-test-shrink0.5.json`,
`cuts-lattice-own-test-shrink0.5.json`).


## Counts (2026-11-15)

`counts.py` measures a cutter of pages that have no transcription. `counts/kyujanggak.json` lists
268 boxes the detector drew on eight pages of the Kyujanggak land registers of 1722 and 1904
(서울대학교 규장각한국학연구원), each with the number of characters it holds, counted by eye once and
not by a reviewer; 250 have a count, 18 hold part of a character, none, or a number that could not
be told. A cutter is right about a box when it makes as many boxes of it as it holds characters; a
box joined with another is part of a box for each. Where the cuts fall is not checked.

```
python models/benchmark/counts.py --cutter segment
```

The boxes of a page were drawn from the long or large ones and from the rest apart, so the report
weighs them back to 100 boxes of a page that hold whole characters (`results/counts-*.json`):

| cutter | right | one character, cut | one character, lost or joined | several characters, wrong count |
| --- | ---: | ---: | ---: | ---: |
| `detector` | 73.2 | 0.0 | 0.0 | 26.8 |
| `split` | 76.1 | 1.7 | 1.2 | 21.1 |
| `segment` | 84.2 | 1.1 | 0.6 | 14.2 |

`detector` is the detector's boxes as they are, `split` the geometric pass of
`character_proposals.split_boxes`, `segment` is `glyph_atlas.segment`. The pages of sample `first`
were looked at while `segment` was being changed; those of `second` were drawn afterwards.

With `--scale 1.5` the page is enlarged before detection (`Detector.boxes_at`) and each cutter works
from those boxes (`results/counts-*-x1.5.json`):

| cutter | right | one character, cut | one character, lost or joined | several characters, wrong count |
| --- | ---: | ---: | ---: | ---: |
| `detector` | 89.1 | 2.3 | 0.4 | 8.2 |
| `split` | 83.0 | 6.8 | 0.4 | 9.8 |
| `segment` | 83.3 | 7.0 | 0.7 | 8.9 |

On the four pages of `second` the enlarged detector alone is right about 93.5 in 100.

`--fill 2` adds the boxes of the page enlarged twice where the others left none. The counted boxes
score the same, 89.1, as they are boxes the detector drew at the page's own size; a character it
drew no box for there is outside the count. On the eight pages the fill adds 45 boxes, about 36 of
them on a character that had none, looked at once. `--fill 1.25 2` scores 89.8, all of the gain on
the pages of `first`.

`--ink` drops the boxes of `--scale 1.5 --fill 2` that hold none of the page's ink
(`glyph_atlas.pigment`), 41 on the eight pages, none of them a counted box: 89.1
(`results/counts-detector-x1.5-fill2-ink.json`).

## Dictionary separator review

For vertical dictionaries with two lanes of smaller 內文, run a separate pass on the
predicted roles before refining crop boundaries. Use a fresh output directory and the original scan cache.

```sh
uv run --extra ocr python models/benchmark/refine_dictionary.py --separators-only predictions.jsonl cache/images work/separators
uv run python models/benchmark/dictionary.py references.jsonl work/separators/predictions.jsonl
```

The pass looks above 字頭 for a printed circle boxed as 內文. It skips scans with median
字頭 width outside the open interval (34, 230) pixels. Review 一, 口, faint strokes
and touching characters in the original scan before accepting any change.

| File | Separator review |
| --- | --- |
| `predictions.jsonl` | Proposed `mark` roles and ring bounds on the original IDs |
| `unflagged.jsonl` | All input cuts with their original roles and bounds |
| `review.jsonl` | Before and after roles and boxes, nearby 字頭 ID and ring correlation |

Only unambiguous proposals appear in the review file. Multiple matches leave the original cuts intact.
Correlation measures a template match. It does not estimate the probability that a
cut is correct. The command reads no transcriptions or reference annotations.

## Dictionary crop boundaries

Run the optional ink pass after assigning roles. It uses the original scan pixels and
needs no reference annotations. Install the OCR extra and use a fresh output directory.

```sh
uv run --extra ocr python models/benchmark/refine_dictionary.py predictions.jsonl cache/images work/ink
uv run python models/benchmark/dictionary.py references.jsonl work/ink/unflagged.jsonl
uv run python models/benchmark/dictionary.py references.jsonl work/ink/predictions.jsonl
```

Input lines follow the dictionary scorer's scan format. Each cached file must match
the scan dimensions and SHA-256 at `cache/images/<first two hex digits>/<sha256>.<extension>`.
Both outputs preserve every page, cut ID and role. Only 字頭 and 內文 can change bounds.
The output directory appears after every scan passes validation.

| Output | Contents |
| --- | --- |
| `unflagged.jsonl` | Original coordinates for every flagged cut, proposed coordinates for the rest |
| `predictions.jsonl` | All proposed coordinates, including trims for review |
| `review.jsonl` | Page, ID, role, original and proposed bounds, and flags for every changed or flagged cut |

Review `circle` for a proposed trim above a 字頭, `neighbor` for a blocked extension
into another candidate, `touching` for ambiguous components and `unclear` for
insufficient ink. Faint or detached strokes can still be missed. An unflagged box
still needs independent validation before publication.

For ruled columns, pass `--trim-rules` to propose narrower boxes where a thin vertical
line continues above and below the crop and a blank column separates it from the glyph.
The `rule` flag in `review.jsonl` covers these trims and margins stopped by ruling
lines. Check the original scan for faint strokes or vertical components before accepting a trim.

```sh
uv run --extra ocr python models/benchmark/refine_dictionary.py predictions.jsonl cache/images work/ruled --trim-rules
uv run python models/benchmark/dictionary.py references.jsonl work/ruled/predictions.jsonl
```

### Visible ink in dictionary cuts

Use the same traced pages for both baseline cutters and each candidate. Freeze the
traces before examining predictions. Keep development and previously inspected pages
separate from whole works held out of training and tuning.

```sh
uv run python models/benchmark/dictionary.py references.jsonl baseline.jsonl --ink traces --opaque
uv run python models/benchmark/dictionary.py references.jsonl proposed.jsonl --ink traces --alpha visibility
```

Save each array with `np.save(plane_path(directory, scan), array)` using
`plane_path` and `read_scans` from `dictionary.py`. The filename binds the array to
the scan metadata and its ordered cuts. Include empty pages in both inputs.

| Directory | Scan | Array |
| --- | --- | --- |
| `traces` | Reference | Integer array of shape `(height, width)`. Each traced pixel holds the one-based position of its cut, including headings and marks. Zero denotes background or excluded material. Each cut must tightly bound all its pixels. |
| `visibility` | Prediction | Flat `uint8` array. Concatenate the row-major alpha bytes of **every** crop in order, including other roles. Use 255 throughout an opaque crop. For a page without crops save an empty array. |

The original `roles` scores measure box coverage. The following stricter scores
use the same role checks, geometric exclusions and denominators.

| Score | Required for one credit |
| --- | --- |
| `complete` | Every traced target pixel remains fully opaque. |
| `isolated` | A complete crop contains no visible pixel traced to another cut. |

For duplicates, credit the crop with the fewest dimmed target pixels, breaking ties
by the fewest visible foreign pixels and then cut ID. The pixel totals and issue IDs describe only
the selected geometric matches. Inspect clipped, merged and unmatched boxes separately.
Even a single disputed pixel can change the result. Preserve the frozen trace when
documenting uncertain boundaries.

### Stroke ownership proposals

Use `--strokes` for densely spaced characters with overlapping boxes. This experimental
pass estimates the typical character size from 內文, then compares connected ink at
two contrast levels. It extends boxes toward short stroke tips and proposes masks for
neighboring ink and suspected separator circles. Unknown cuts compete for ink
but cannot trigger a mask in another crop. Scans without 內文 retain their
original boxes. The contrast and scale thresholds were developed on one scan
of the 澤存堂本廣韻 (2-007). Test other layouts independently.

```sh
uv run --extra ocr python models/benchmark/refine_dictionary.py predictions.jsonl cache/images work/strokes --strokes
uv run python models/benchmark/dictionary.py references.jsonl work/strokes/predictions.jsonl --ink traces --opaque
uv run python models/benchmark/dictionary.py references.jsonl work/strokes/predictions.jsonl --ink traces --alpha work/strokes/visibility
uv run python models/benchmark/dictionary.py references.jsonl work/strokes/unflagged.jsonl --ink traces --opaque
```

The scores compare all boxes with and without masks, then unflagged changes alone.
The visibility arrays belong only to `predictions.jsonl` and start from opaque
source scans. Existing crop transparency is outside the input format. `mask`
flags a transparency change, `circle` flags a suspected separator and
`hidden_pixels` in the review log counts all proposed transparent pixels.
The scorer counts only traced target pixels hidden on matched cuts.
In this mode, `neighbor` flags growth into another box, `touching` flags contested
ink or strokes reaching the search limit, and `unclear` flags weak evidence or
an excessive mask. `unflagged.jsonl` keeps the original bounds for every flag. Inspect the difference
between scores before using a mask, since touching strokes can lose ink.

### Shared ink in overlapping crops

Use the `marks` extra for this optional pass. It reads original scans from the
image cache and estimates which character owns a connected stroke. A proposal
can hide peripheral ink only where a second crop keeps the same scan pixels
fully opaque. Competing claims on a dark stroke block the proposal.

A faint connection outside the crop can link otherwise separate characters.
The pass checks the fragment again inside the crop. It needs a single dark
stroke crossing the edge, a separate stroke in the crop interior and no faint
path back into that interior. The 12% limit for these extra tips includes ink
already hidden in the crop. Large overlaps remain unresolved.
Pages without gloss crops pass through unchanged. The pass leaves partially
transparent pixels alone.

```sh
uv run --extra marks python models/benchmark/shared_ink.py predictions.jsonl cache/images trial --alpha visibility --protect protected.jsonl
uv run python models/benchmark/dictionary.py references.jsonl predictions.jsonl --ink traces --alpha trial
```

Use `--opaque` in place of `--alpha visibility` for unmasked inputs. The optional
protection file has one JSON object per line, for example
`{"page":"book:7","id":"crop-12"}`. Include reviewed or otherwise locked crops.
Protected crops retain their visibility and can supply evidence for adjacent cuts.

The fresh output directory contains the visibility planes, the same ordered
predictions in `predictions.jsonl` and `changes.jsonl`.
Each change gives the page, crop ID and an `owners` mapping from the other crop's
ID to zero-based row-major pixel offsets in the changed crop. Use the original
predictions with either set of visibility planes. Compare complete and isolated
scores separately, since a misplaced box can still lead to incorrect attribution.

### Recover clipped strokes

This optional trial follows connected ink across a crop edge. An extension needs
a single interior claim and enough contrast to distinguish the stroke from the
paper. A component touching an existing transparency mask is ineligible. The
input rectangle retains its visibility byte for byte. Only the accepted stroke
pixels are visible outside it.

An extension can reach up to two pixels beyond the original crop when
one adjacent body margin covers it. Existing overlap does not count toward
that limit. The connected tip must be short, have strong contrast and stay
fully visible there. The neighbour needs separate visible interior ink.
A competing interior claim, a protected neighbour or partial coverage vetoes
the extension. Both crops retain their original pixels.

The trial checks for broken page rules parallel to the crop edges. A long,
straight line of ink on both sides of a proposed tip blocks the connected
stroke, even if small gaps separate it from the rule. Faint, short, slanted or curved
rules can escape this check. Dense aligned text can prevent a genuine extension.

```sh
uv run --extra marks python models/benchmark/recover_ink.py predictions.jsonl cache/images expanded --alpha visibility --protect protected.jsonl
uv run python models/benchmark/dictionary.py references.jsonl expanded/predictions.jsonl --ink traces --alpha expanded
```

Use the same inputs and protection file format as the shared ink pass. Use
`--opaque` only for inputs without masks. Pair the revised boxes in
`expanded/predictions.jsonl` with the new planes. Each line of
`expanded/changes.jsonl` records the page, crop ID, old and new boxes (`was`,
`box`), and zero-based row-major offsets of newly visible pixels (`added`)
within the new box.

Keep proposals separate from published cuts. Faint connections, nearby rules
and strokes touching a neighbour can mislead the ownership check. Compare
complete and isolated cuts and inspect changed pixels on the original scans.

The trial uses two contrast windows. Thin cuts, marks and headings can block a
claim, and a proposed pixel cannot lie inside any other input box. The pass
also checks each protruding piece for weak contrast, rejects red extensions and
looks for enclosed loops near the boundary. Broken circles can still escape
these checks. A veto can leave a real stroke clipped.

### Circular entry marks

Run this optional trial on vertical dictionary pages with small hollow circles
above headwords. It estimates scale from the median headword width and searches
the original page for detached rings. Each accepted proposal appends a `mark`
and masks its overlap with the following headword or preceding gloss. An
unassigned ring in the gap can receive its own cut without changing a character.

```sh
uv run --extra marks python models/benchmark/separate_rings.py predictions.jsonl cache/images rings --alpha visibility --protect protected.jsonl
```

Use the shared ink pass input format. For fully opaque inputs replace
`--alpha visibility` with `--opaque`. The trial writes `predictions.jsonl`,
visibility planes and `changes.jsonl` in a fresh directory. Each record gives
the page, mark ID and box, following headword ID, search method, template correlation and
`hidden` pixel offsets by source crop ID (zero-based row-major order). Keep
the original masks to restore partial transparency.

Protected cuts, existing mark boxes and competing claims block a proposal.
Broken circles can go undetected and a detached round component can resemble
a mark. Inspect the original context and score visible ink before accepting a
trial. A template correlation measures shape similarity only.

The `wide` search covers centres up to 40% of the median headword width
above the box. If it finds no ring, the `compact` search scores a tighter
area around the rim. It retries above the box and extends up to 26% of the
median width inside it, leaving at least 45% below the centre. It checks
the centre and surrounding strokes again at the wider contrast scale.
Compare scores only within the same method.

The trial skips pages without headwords and median widths outside
40–220 pixels. The log lists proposals only. An empty log gives no assurance
that a page has no marks. A scan pixel already hidden or dimmed in every crop
covering it blocks the proposal.

The character benchmark gives no credit for marks. On traced pages, check
each appended mask against the ownership plane separately. Count a mark
once if the mask contains every pixel of a single reference mark and no
other labelled ink. Report the count against both proposals and all reference
marks for the edition, including marks outside this search.

### Trim printed rules at crop edges

```sh
uv run --extra marks python models/benchmark/trim_frames.py predictions.jsonl cache/images trimmed --alpha visibility --protect protected.jsonl
```

Use the stroke recovery input format and original RGB or grayscale page scans.
Use `--opaque` in place of `--alpha visibility` for cuts without visibility masks.
Read the revised `trimmed/predictions.jsonl` together with its visibility planes.
The original directory remains available for comparison and rollback.

The pass proposes smaller boxes for headwords and glosses where a straight
rule continues outside the crop. It checks for a gap before the character,
local thickening, coloured marks and faint ink. It copies the retained
rectangle of the original visibility mask exactly.

Each line of `trimmed/changes.jsonl` gives the page, ID, previous and proposed
bounds (`was`, `box`), sampled paper brightness (`paper`) and minimum run length
in pixels (`run`). Compare proposals on the original scans. A stroke printed
directly over a rule can be indistinguishable from the rule itself.

The detector skips crops narrower or shorter than 10 pixels and crops whose
longer side exceeds half the run length. Curved, broken and touching rules
can remain. An unchanged box still needs the usual completeness checks.
