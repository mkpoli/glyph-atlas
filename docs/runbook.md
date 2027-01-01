# Runbook

The commands that build the dataset from the upstreams, in the order they run, with what each one
costs and what it leaves behind. Everything below was run on 2026-09-11; the counts are the ones it
printed. Downloads and intermediate tables stay out of git (`cache/`, `work/`, `out/`).

## 1. Reference tables

```sh
uv sync --group dev --extra data     # pytest, ruff, odfpy
python scripts/build_hentaigana_table.py     # data/vocab/hentaigana.tsv   (287 rows)
python scripts/build_mj_table.py             # data/vocab/mj-hentaigana.tsv (299 rows, 286 with a code point)
python scripts/build_kanji_equivalents.py    # data/vocab/kanji-equivalents.tsv (2,026 rows)
python scripts/build_mj_kanji_table.py       # data/vocab/mj-kanji.tsv (58,862 rows, 58,859 with a code point)
python scripts/build_kanji_variants.py       # data/vocab/kanji-variants.tsv (176,296 rows; needs mj-kanji.tsv)
python scripts/build_han_components.py       # data/vocab/han-ids.tsv (97,680 rows), han-component-forms.tsv (567 rows), han-component-ucv.tsv (613 rows), han-component-ucv-unified.tsv (284 rows)
# data/vocab/han-component-ucv-forms.json and apps/review/src/lib/ucvOutlines.json.gz come from ids-input at the commit in data/sources/ids-input-ucv-forms.yaml
python scripts/build_ucv_parts_data.py       # data/vocab/ucv-parts.tsv, apps/cloudflare/src/ucvPartsData.ts (UCV parts and the known &GW-…; names)
python scripts/build_regional_outlines.py    # apps/review/src/lib/hostOutlines.json.gz, with the UCV outlines merged from ucvOutlines.json.gz
bun scripts/build_ids_search.mjs ../ids-input  # apps/cloudflare/src/idsStructural.generated.{js,d.ts}, apps/review/static/data/ids-search.txt.gz; ids-input at the commit the script names
python scripts/build_structure_canon.py      # apps/cloudflare/src/structureCanonData.ts
```

The generated tables are committed and byte-identical on a rerun; the scripts are only needed when
the upstream release changes.

**Running the tests behind a proxy.** The suite serves its own pages from `127.0.0.1`, and `httpx`
reads the proxy environment. A machine that sets `all_proxy` to a SOCKS URL needs the proxy variables
cleared for the run, or `httpx` reaches for a SOCKS transport it may not have installed; one that
puts a bracketed IPv6 entry such as `[::1]` in `NO_PROXY` fails earlier, because `httpx` parses it as
a port and raises `InvalidURL` before any test starts. Neither is a defect in this repository:

```sh
env -u HTTP_PROXY -u HTTPS_PROXY -u ALL_PROXY -u http_proxy -u https_proxy -u all_proxy \
    -u NO_PROXY -u no_proxy .venv/bin/python -m pytest -q
```

## 2. Imports

Each importer is a command, and each validates afterwards. The zips and clones they read are
fetched by `glyph_atlas.net`, which waits 1 s between requests to CODH and Hugging Face and 3 s
between requests to any other host.

```sh
atlas import codh --all                 --out work/codh-full      # 44 books, 61 min
atlas import honkoku-lines              --out work/honkoku-lines  # 1.17M lines, 4 min
atlas import kokatsuji                  --out work/kokatsuji      # 36,869 units, 7 s
atlas import ndl-minhon                 --out work/ndl-minhon     # 641,632 lines, 2 min
atlas import hilab                      --out work/hilab          # listing only, 25 s
atlas import honkoku-data --clone cache/honkoku-data --out work/honkoku-data   # 7,584 documents, 16 min
atlas import honkoku-collection         --out work/honkoku-user   # 167 documents, 942 pages, 12,296 lines, 2 s
atlas import hng                        --out work/hng            # 49,786 crops, 63 documents, 19 s
atlas import hng-kiridashi              --out work/hng-kiridashi  # 10,307 boxes on 26 Gallica pages, 2 s
atlas coverage                          --out work/coverage.tsv
for d in codh-full honkoku-lines kokatsuji ndl-minhon hilab honkoku-data honkoku-user hng hng-kiridashi; do
  atlas tables validate work/$d
done
```

`atlas import viet-dien` imports Hán-Nôm page text and scan links from
[Việt Điển](https://viet-dien.com/ai). The default selects ten pages of one work.
A complete ten-page work can be collected with:

```sh
atlas import viet-dien --text-id 856 --page-limit 0 --out work/viet-dien
atlas tables validate work/viet-dien
```

Repeat `--text-id` to select several works. Explicit selection reads the catalogue
to retain the same metadata as a catalogue import. Without explicit ids, `--limit 0`
selects the whole catalogue; `--page-limit 0` selects every page of each work.
For the whole corpus, use the whole-book text exports:

```sh
atlas import viet-dien --bulk-text --limit 0 --page-limit 0 --out work/viet-dien
```

The bulk path validates every export's identity and page markers against the
detail response, including empty pages. It preserves text whitespace and records
the export hash on each page. Exports omit scan URLs and correction flags:
those pages have no scan URL, `corrected: null`, and `text_status: unknown`.
Original page citations and holding-library manifest links remain available.
Use the per-page mode when scan URLs and correction evidence are needed.

Requests run sequentially at five-second intervals. For the 768 works and 98,027
pages listed on 2026-10-20, bulk collection requires about 1,544 requests (at least
2.2 hours, excluding transfer time and retries); per-page collection takes at
least 137 hours. Cached responses resume interrupted collection without repeating requests.
`--offline` reads only the cache and fails on the first response missing from it.
A cached response that is not a JSON object or a `full.txt` export is deleted and
the import stops, naming the file; the next online run fetches it again.
Use a new `--cache` directory for a fresh upstream snapshot. Output tables replace
the selected snapshot; use separate output directories for separate samples.
`UPSTREAM.json` records response hashes, expected/imported page counts and the
first and last day the responses were cached. Tables are staged and validated
beside the corpus root, in the directory above it, before replacing the output
directory. If the process is killed during the replacement, the previous snapshot
remains there in `.<output>-<temporary-id>-previous` for recovery. Corpus
discovery skips dot-folders, so a staging folder never counts as a corpus.

Build a fresh corpus index after collection, including its per-character occurrence
files, so matches include the imported text and page citations. The corpus index
discovers `viet-dien` beneath its configured corpus root. Imported
text supports page-level matches. The API supplies no glyph rectangles. Page
metadata retains the correction flag when supplied and a `/read/<id>/<page>`
citation. Document identities use the API text id because separate volumes can
share the same library `item_id` and page numbering. The library identifier is
retained in source references, including when several volumes share it.
Volumes can also share the Hán title, so a document's title is `title_han · title`,
both verbatim; the romanised title carries the volume (quyển thượng, hạ);
processing status such as `complete` does not establish that OCR was corrected.
The OCR transcribes pre-modern works and is public domain (`PD`), credited to
Việt Điển. Its stated terms (attributed research use) stay as `holder_terms`. A work
the catalogue dates after 1900 keeps a `restricted` text licence. Scan permissions
remain unstated until checked against the holding library. API access supplies no
reuse licence for the images.

`atlas import hilab --download` extracts the 325,261 crops instead of only listing them; it is needed
before a release can materialise HI Lab crops.

`atlas rare-chars` reads the same みんなで翻刻 clone and lists the Han characters attested in at most
`--max-documents` entries, one row per example line with the 振り仮名 the transcriber gave and, where
Honkoku-Lines holds the line, its line box. Transcribers type modern forms, so the list is a review
queue: a rare row can be a typing error, and a rare form on the page can hide under a common character.

`atlas ruby-spellings` reads the same clone and writes `data/vocab/ruby-spellings.tsv`: for each
reading of `ruby_spellings.WORDS` (the words of `data/vocab/words.tsv` and the forms transcribers type
for them; `--word` names others), every spelling the transcribers' 振り仮名 give it, counted by
documents and occurrences, with one example location per entry. 斗（ばかり）
is a transcriber's statement that this 斗 reads ばかり, so the table lists 計, 許 and 斗 under ばかり.
A reading is a kana string, not a word: のみ also collects 飲 and 蚤.

The two HNG importers read clones at the commits their source files pin, and refuse a clone at any
other commit. `atlas import hng-kiridashi` also reads `cache/hng-basic-data` (or `--basic`) to link
each box to its representative crop:

```sh
git clone https://github.com/chise/hng-basic-data cache/hng-basic-data
git -C cache/hng-basic-data checkout e2174a30844b8100c34af1c0dbe1e301f186883e
git clone https://github.com/chise/hng-kiridashi-data cache/hng-kiridashi-data
git -C cache/hng-kiridashi-data checkout 346bc74071b9a8393b841b171bbdd6c8e82774a7
```

Headwords of Heian dictionaries are cut from NDL facsimiles and labelled from HDIC's databases, at
the commits their source files pin: the 観智院本類聚名義抄 (`data/sources/hdic-krm.yaml`, on the
貴重図書複製会 edition), the 高山寺本篆隷萬象名義 (`hdic-ktb.yaml`, on the 崇文叢書 edition, with
HDIC's own boxes around its seal-script forms) and the 天治本新撰字鏡 (`hdic-tsj.yaml`, on the 六合館
edition). The script fetches each frame HDIC names into the
image cache and runs the detector, the classifier and NDLkotenOCR on CUDA; `glyph_atlas.hdic` says
how a headword is placed and when it is left out:

```sh
git clone https://github.com/shikeda/krm cache/krm
git -C cache/krm checkout 9fc4f644674f307891442f1f39b3e436528c2392
uv run scripts/cut_hdic_headwords.py krm work/hdic-krm --clone cache/krm --report work/hdic-krm.report.json   # 20,662 units on 563 frames, 1.5 h with downloads
git clone https://github.com/shikeda/HDIC cache/hdic
git -C cache/hdic checkout bf93470cc5a65ea0f191188c3f768cbbf170615f
uv run scripts/cut_hdic_headwords.py ktb work/hdic-ktb --clone cache/hdic --report work/hdic-ktb.report.json
uv run scripts/cut_hdic_headwords.py tsj work/hdic-tsj --clone cache/hdic --report work/hdic-tsj.report.json
```

Headwords of the 澤存堂本 廣韻 are cut from images of its openings and labelled from nk2028's tables
(`data/sources/guangyun-zecuntang.yaml`), which give every headword's leaf, column and place in the
column. One run cuts one copy of the printing: nk2028's photographs, or 東京大學東洋文化研究所's scan
on Wikimedia Commons, whose PDF files go in one folder under their Commons names.
`glyph_atlas.leaf_text` says how a headword is placed and the script when it is kept:

```sh
git clone https://github.com/nk2028/tshet-uinh-data cache/tshet-uinh-data
git -C cache/tshet-uinh-data checkout 258da558e9427d3e65703f85f733a4eeb2da7b08
git clone --filter=blob:none --no-checkout https://github.com/nk2028/tshet-uinh-images cache/tshet-uinh-images
git -C cache/tshet-uinh-images sparse-checkout set --no-cone '/廣韻/澤存堂本/volume*/p*.jpg'
git -C cache/tshet-uinh-images checkout 54ebf944fb7cb73eaafe563a68fc77f2d6740b24
uv run scripts/cut_guangyun_headwords.py photographs work/guangyun-photographs --table cache/tshet-uinh-data --images cache/tshet-uinh-images --report work/guangyun-photographs.report.json
uv run scripts/cut_guangyun_headwords.py ioc work/guangyun-ioc --table cache/tshet-uinh-data --images cache/commons/guangyun-ioc --report work/guangyun-ioc.report.json
uv run scripts/cut_guangyun_headwords.py song work/guangyun-song --table cache/tshet-uinh-data --report work/guangyun-song.report.json
```

龍龕手鏡's headwords are cut from the 宋刻本 and 新修絫音引證群籍玉篇's from the 金刻本 (both 中國國家圖書館藏, 中華再造善本影印,
on Wikimedia Commons), labelled from 青雀古籍's tables (`data/sources/longkan-shoujing.yaml`, `data/sources/xinxiu-yupian.yaml`),
which give each entry's half-leaf and its order on it and no column. `glyph_atlas.tape` places the headwords of a
half-leaf along its columns read as one tape, anchored on the likeness of each crop to its character drawn in a
font, and `scripts/cut_table_headwords.py` says when one is kept. Each source names the module that reads its table
(`glyph_atlas.longkan`, `glyph_atlas.yupian`) and the sizes its print is fitted at. Headwords the table itself makes
doubtful (`glyph_atlas.longkan.unsettled`) are left out, except that of a run written with one character the crop
that alone looks like it is kept (`glyph_atlas.longkan.leads`). The serif CJK font comes first: a headword with no
drawing has no likeness to anchor it.

```sh
for t in 龙龛手镜 新修玉篇; do mkdir -p cache/qingque-data/data/古辞书综合 && curl -L -o "cache/qingque-data/data/古辞书综合/$t.csv" \
  "https://raw.githubusercontent.com/yingdazhao/qingque-data/2ca2e417a71038da2a34a3c9f0fba2991b4e57d5/data/古辞书综合/$t.csv"; done
F=<serif CJK font>,cache/fonts/PlangothicP1-Regular.ttf,cache/fonts/PlangothicP2-Regular.ttf
uv run scripts/cut_table_headwords.py longkan-shoujing song work/longkan-song --table cache/qingque-data --pdf <folder of the Commons PDF> \
  --fonts "$F" --report work/longkan-song.report.json
uv run scripts/cut_table_headwords.py longkan-shoujing goryeo work/longkan-goryeo --table cache/qingque-data \
  --fonts "$F" --report work/longkan-goryeo.report.json
uv run scripts/cut_table_headwords.py longkan-shoujing koten work/longkan-koten --table cache/qingque-data \
  --fonts "$F" --report work/longkan-koten.report.json
uv run scripts/cut_table_headwords.py xinxiu-yupian jin work/yupian-jin --table cache/qingque-data --pdf <folder of the Commons PDF> \
  --fonts "$F" --report work/yupian-jin.report.json
```

## 3. Images

```sh
atlas images info  work/codh-full/pages.parquet          # 6,151 pages sized from info.json
atlas images fetch work/codh-full/pages.parquet          # ~5 GB, bounded by --limit/--document/--pages
atlas images crop  work/kokatsuji/units.parquet --out out/crops
```

The cache is `cache/images/<sha256[:2]>/<sha256>.<ext>` with an index beside it; a fetch never
rewrites a page it already holds.

## 4. Detector data and the models

```sh
python scripts/build_codh_split.py                       # data/splits/codh.tsv: 4 test, 2 val books
python scripts/build_detector_data.py --materialise      # 53,238 tiles, 7.8 GB, 7.5 min
uv run python models/detector/train.py                   # RT-DETR, config models/detector/config.yaml
uv run python models/detector/train.py --test --weights models/detector/artifacts/best.pt
uv run python models/detector/export_onnx.py             # ONNX for detect.py
python models/classifier/build_manifests.py              # 917,309 / 44,782 / 124,196 crops
uv run python models/classifier/train.py                 # ConvNeXt-tiny, 96x96 grey
uv run python models/classifier/export_onnx.py           # ONNX for classify.py
```

`models/detector/SPIKE.md` records why the detector is RT-DETR: mmdetection has no mmcv wheel for
this interpreter and its source build fails on a C++ standard older than the installed torch asks
for. The GPU is 16 GB; the detector peaks at 7.9 GiB and the classifier at 1.2 GiB, and they are run
one at a time.

### Per-half-page deskewing for book cuts

Bound spreads and microfilm scans frequently carry independent tilt on the left and right leaves
(typically 0.5°–2.5°). Cutting a slanted spread directly degrades character recall and warichū
column separation on the tilted leaf. Preprocess each leaf independently and map predictions back to
the original scan's coordinates so stored crops stay aligned with existing annotations and media
assets without saving rotated copies of page images:

1. **Split by leaf:** Partition the spread at the gutter (`W // 2` or the fitted layout seam) into
   separate left and right leaf images.
2. **Estimate leaf skew:** Crop the inner text area (`x ∈ [0.12W, 0.88W]`, `y ∈ [0.15H, 0.85H]`) to
   exclude outer scan borders, downsample 2×, and binarise against `max(30, p85 - 35)`. Sweep
   rotation angles over `[-4.0°, +4.0°]` (0.25° coarse step, then 0.05° fine step around the peak)
   and pick the angle that maximizes vertical ink-projection variance `np.var(rot.sum(axis=0))`.
3. **Rotate for inference:** Deskew each leaf with `cv2.warpAffine(..., flags=cv2.INTER_CUBIC)`
   using the leaf's 85th-percentile RGB paper colour as the border fill, then run the character
   detector (such as `models.dictionary.predict.predict(model, rot_img, pitch=...)`) on each upright
   leaf.
4. **Invert back to original spread coordinates:** Apply the inverse 2D affine matrix
   (`cv2.getRotationMatrix2D(center, -angle, 1.0)`) to each predicted box center `(cx, cy)`, add the
   leaf's horizontal offset `x_off`, reconstruct `[cx - w/2, cy - h/2, cx + w/2, cy + h/2]`, and
   clamp to `[0, W] × [0, H]`.
5. **Bootstrap verified training/benchmark cuts:** When using a zero-shot checkpoint (for example,
   running Dictionary Detector v2 on movable-type spreads to seed ground-truth labels), drop any
   spurious covering `headword` box that encloses 2+ `gloss` boxes, inspect the rendered overlays,
   fix remaining edge cases manually, and freeze the resulting `verified: true` cuts into
   `train / dev / blind` manifests.

## 5. Alignment

```sh
atlas align work/honkoku-lines --run pilot-v1 --pages hl:...:0,hl:...:1
```

The run configuration names the two ONNX exports, the equivalence policy and the transition weights;
its fingerprint is part of every unit id it writes, so a rerun with a changed configuration adds
units rather than overwriting them, and units a reviewer wrote are never touched.

Transcription whitespace retains a token without a box and cannot consume a detection through
matching or splitting. The algorithm version participates in the run fingerprint, so corrected
placements have distinct ids from historical crops. Rerunning an older configuration adds the new
run's units while preserving the old run and its review evidence. Historical bad crops still need
quality filtering or an explicit repair; a rerun alone does not retire them.

## 6. Pilot

```sh
atlas pilot images work/honkoku-lines --group calibration          # the 20 calibration pages
atlas pilot images work/honkoku-lines --group heldout --per-item 10
atlas pilot export /tmp/pilot-calibration --group calibration      # one package per page
atlas review serve /tmp/pilot-calibration/hl_..._0 --port 8770     # the interface and the API
atlas review apply /tmp/pilot-calibration/hl_..._0                 # tables and reviews.jsonl
atlas review replay /tmp/pilot-calibration/hl_..._0                # rebuild the state and check it
atlas eval alignment --truth data/pilot/truth/heldout --pred work/honkoku-lines
```

A package holds the page image, `page.json`, `lines.parquet` and `units.parquet`; the review service
loads one directly, and its page record carries the checksum of the image the package ships, so the
service answers with the local file.

## 7. Rights and release

```sh
atlas rights resolve    work/honkoku-lines --limit 40      # manifest evidence, bounded fetches
atlas rights kokusho    work/honkoku-lines                 # 国書データベース records of NIJL books, cached
atlas rights report     work/honkoku-lines --out out/rights.md
atlas rights attribution work/honkoku-lines --out ATTRIBUTION.md
atlas export work/kokatsuji work/hilab --out out/0.1 --crops --review transcriber --include-machine
```

`atlas export` merges the inputs, applies the licence, review and crop filters, appends the
normalisation policy's columns and writes `ATTRIBUTION.md`, `COUNTS.md`, `datasheet.md`, `README.md`,
`zenodo.json`, `CHECKSUMS.txt` and `MANIFEST.json`. A release with no admitted unit fails loudly
rather than writing an empty directory. The default review filter admits only reviewed units, of
which there are none until the pilot is annotated.

A document listed in `data/vocab/withdrawn.yaml` keeps its records but gives no crop: extraction
withdraws its queued pages, and the Cloudflare exports, `prepare_publication.py` and `atlas export`
leave its crops out. What the site already holds goes with a withdrawal publish:
`scripts/atlas3/withdraw.py <file>` writes a catalogue naming every crop on the document's pages,
and `scripts/atlas3/publish.py <file>` deletes them in glyph-atlas-v3 and reads the deletion back.
Each crop D1 no longer holds is retired, keeps only its id and cut in its page bundle, and its images
leave the image key map unless another crop names them. The publish also puts those images on the list the
Worker reads before it answers from Cloudflare's cache (`withdrawn_list.py`), so their addresses answer 404
everywhere within about five minutes. A reader's own browser may show a picture it already holds for up to a
day, or up to a year when it was loaded before the Worker began to say a day. Preview cards that show a crop
stay for up to a day. Their reviews and claims stay with the
crops' numbers. A crop reviewed on the site since stays live, and the publish stops listing it; write
the catalogue again to take it at its new revision.

## 8. Audit

```sh
atlas audit sample work/<run> --n 2000 --strata document,script --seed 0 --run <name>
atlas audit report work/<run> --sample <sample id> --out work/<run>/audit-<sample id>.md
```

A sampled unit carries its inclusion probability and the machine fields the interface must hide; a
unit in a sample is never drawn again and is documented as unusable for tuning.

### Reverting a batch correction

A batch correction (`POST /atlas/corrections`) gives up to 144 crops one written character; its
events carry the batch id in their evidence. To find recent batches and who made them:

```sh
bunx wrangler d1 execute glyph-atlas --remote --command "SELECT submission, actor, count(*) AS crops, min(at) AS at \
  FROM events WHERE kind='review' AND json_extract(json_extract(event,'$.evidence'),'$.batch') IS NOT NULL \
  GROUP BY submission ORDER BY at DESC LIMIT 20"
```

The submission is `<actor>:<batch id>`. The batch is undone as its reviewer would undo it, which
refuses if a later review changed one of its crops:

```sh
curl -X POST https://glyphatlas.org/atlas/corrections/<batch id>/undo \
  -H 'content-type: application/json' -H 'origin: https://glyphatlas.org' -d '{"client_id":"<actor>"}'
```

## 9. Release

`CITATION.cff` has no `doi` yet: the concept DOI is minted at the first Zenodo deposit. The steps:

1. Run `atlas export` for the first release and check the release directory, including
   `MANIFEST.json`, `CHECKSUMS.txt` and the datasheet.
2. Deposit the release directory on Zenodo. The upload carries the dataset licence CC BY-SA 4.0 and
   the metadata JSON that `atlas export` writes; Zenodo mints a DOI for the version and a concept
   DOI for the record that covers later versions.
3. Add the concept DOI to `CITATION.cff` as `doi:`, and add the version DOI to the release notes and
   to the Zenodo metadata JSON of the following build.
4. Run `.venv/bin/cffconvert --validate` and commit `CITATION.cff`.

## What each step costs

| Step | Wall clock | Disk |
| --- | --- | --- |
| `import codh --all` | 61 min (44 downloads) | 7.5 GB of zips, then 5.1 GB of cached page images |
| `import honkoku-lines` | 4 min, 2.6 GB peak RSS | 178 MB |
| HNG basic dataset clone | minutes, network-bound | 3.1 GB checkout, 1.5 GB history |
| `build_detector_data --materialise` | 7.5 min | 7.8 GB |
| detector training, one epoch | 28–38 min | 241 MB a checkpoint |
| classifier training, one epoch | ~11 min | 116 MB a checkpoint |
| `atlas export --crops`, 36,869 units | ~20 min | 41 MB |
