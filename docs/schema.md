# Schema

Tables are Parquet files under `out/<release>/`; review logs are JSON Lines. The Pydantic models in
`src/glyph_atlas/schema.py` are the reference; this page explains the fields.

## Three layers

The hierarchy is grapheme → character → form.

| Layer | What it is | Where it lives |
| --- | --- | --- |
| Grapheme | The characters that write one character, such as 仮 and 假, or 時, 时 and 旹 | `Character.grapheme` points to its representative |
| Character | The written identity and its code point | `data/vocab/characters.tsv`, one row per code point |
| Form | A category of written appearance a crop is written in | the assertion ledger: a crop's `has_form` claim names a form, and a form's representations name it ([docs/design/form-model.md](design/form-model.md)) |

仮 (`U+4EEE`) and 假 (`U+5047`) share a family represented by 仮. Their individual
characters and occurrence counts remain separate. The 271 one-to-one Japanese
old/new pairs are cited in `graphemes.yaml`. `glyph_atlas.shape_families` adds the
rest from `kanji-variants.tsv`: characters a source defines as one character in
another shape, then the 異寫字, a simplified, 新字体 or other variant form that
writes one character only (时 for 時), then the forms the 通用规范汉字表 and the 常用漢字表
prescribe for one character (动 for 動, 状 for 狀). A form that writes two characters (寸 for 時
and 算, 后 for 後 and 后) stays a character of its own, and shared pronunciations
do not create browsing families. A small seal character is a form of the grapheme of
its Han character, Unicode's `kSEAL_MCJK`: 𽌇 belongs to 春 with 萅
([0015](decisions/0015-small-seal-forms.md)).

Kana retain their curated families. For example, ね, ネ and 𛄧 share `U+306D`.
The kanji 子 remains a separate character and family, while `Character.jibo` records
its derivation relation to 𛄧. A shared 字母 alone does not establish a family.
Small kana and ligatures retain distinct families.

A unit's `unicode` identifies the written character. The form its ink is written in is a claim of
the assertion ledger, and an MJ id, an IVS, a GlyphWiki name or an IDS is a representation of that
form. Grouping a character never rewrites these fields or the source transcription.

`/layers/graphemes/{code_point}` resolves either member to its family and lists
`characters`. Each character can be selected for exact occurrences; an explicit
`expand=grapheme` query returns occurrences across the family.

## Identifiers

Ids are strings, assigned once. Imported records take a deterministic id from the upstream identity,
so that re-importing a source changes nothing (CODH: `codh:{bid}:{image}:{block}:{char}`). Units that
the alignment pipeline creates take `{line_id}:{run}:{seq}`, where `run` is a short hash of the model
versions and the configuration, so a rerun with the same inputs produces the same ids. Units created
by a reviewer take `{line_id}:m{n}` with `n` counting up per line. When a unit is re-segmented, the
old record stays with `active` false and `split_into` or `merged_into` filled; its review state is
left as it was, since retirement says nothing about whether its labels were wrong.

## Tables

### Roadmap volume manifests (D1)

`roadmap_submission_manifests` stores each submission's ordered manifest URLs with a unique canonical URL and cascading deletion.
The submissions API returns `volume_manifests`; creation and metadata updates accept this array of public HTTPS manifest URLs (at most 50), always retaining the primary `manifest_url` first.
An edition's `year` is `1501`, a span `1573/1620`, or either with a trailing `?` when uncertain; creation, metadata updates and the `add_edition` and edition `patch` overrides accept it.
Without one, the Roadmap reads the date stated in the edition label, and places editions with neither at the end of their work.
Existing single-link submissions remain valid; volume links are independent of remarks and do not change the primary manifest's metadata or page count.

### sources

One row per upstream, from `data/sources/*.yaml`: `id`, `name`, `publisher`, `kind`, `url`, `licence`,
`attribution`, `version`, `doi`, `released`, `host_pages` (default `true`; set `false` to opt the
whole source out of hosted page photographs), and `unhosted_pages`: document ids opted out of hosted
page photographs (docs/licensing.md, Hosted page photographs).

### documents

One physical exemplar (a copy, a manuscript, an archival document).

| Field | Meaning |
| --- | --- |
| `id`, `title` | |
| `source_refs` | upstream ids by source: NIJL 書誌ID, NDL PID, みんなで翻刻 entry id, HI record id |
| `holder`, `shelfmark` | holding institution and its call number |
| `origin` | where the exemplar was made, from `data/vocab/origin.yaml`: `china`, `korea`, `japan`, `vietnam`, `other` or `unknown`; the place its letterforms were written, printed or cut, named by present-day territory, which is neither the language of its text nor the place that holds it. An importer sets it where its source states it: CODH, HI Lab, 古活字 and the Ainu records are `japan`, the 국립한글박물관, 국가유산청 and 규장각 collections `korea`, and HNG takes each source's category (a Chinese period, 日本 or 韓国; 大和寧 stays `unknown`) |
| `production` | a node of `data/vocab/production.yaml` written as its path, e.g. `handwritten`, `printed/woodblock`, `printed/type/metal/copper`; the deepest node the evidence states, with `data/vocab/production-overrides.yaml` citing more than a source says |
| `style` | style of the letterforms throughout, a value of `data/vocab/style.yaml`; `mixed` when pages differ, `unassessed` until someone judges it |
| `genre` | one or more ids from `data/vocab/genre.yaml` |
| `text_register` | `wabun`, `kanbun`, `kanbun-kundoku`, `sorobun`, `mixed`, `unknown` |
| `dating` | what the corpus's own source states, as its importer read it: each with `literal` as written (文政3), `start` and `end` years, `kind` (composition, copying, publication, impression), `evidence`. Every dated statement about a document, this one and those of other sources, becomes a claim in `dates` below |
| `hands` | free-text notes on scribes where known |
| `image_kind` | what the document's page images show: `flat-reproduction` (the default), `object-photograph`, `editorial-diagram` or `mixed`. Only a flat reproduction of a pre-modern work is taken as public domain; every other value keeps the stated terms. A reader older than version 7 drops the column and treats the images as flat, so it must not read a dataset whose manifest states a newer version (`docs/licensing.md`). Version 7 added the field; a table written before it reads as `flat-reproduction` |
| `image_rights`, `text_rights` | licence, holder, attribution string, evidence URL, date checked; `holder_terms` keeps the holder's own statement where the images of a public-domain work are recorded as PD (`docs/licensing.md`) |

### pages

| Field | Meaning |
| --- | --- |
| `id`, `document_id`, `seq` | |
| `canvas` | IIIF canvas id |
| `image` | IIIF image service base, or the URL of the full-size image |
| `width`, `height`, `sha256` | of the full-size image as fetched |
| `transcription` | source id, entry id and revision of the text used |
| `style` | style of the letterforms, a value of `data/vocab/style.yaml` such as `regular`, `cursive` or `ming`; `unassessed` takes the document's |
| `image_kind` | what this page's image shows: `flat-reproduction` (the default), `object-photograph` or `editorial-diagram`. A mixed document states each page's kind here; a table written before the field reads as `flat-reproduction` |

Coordinates of lines and units are pixels on this image. A page that is one half of a photographed
spread is still one page; the spread relation is recorded through `canvas`.

### lines

| Field | Meaning |
| --- | --- |
| `id`, `page_id`, `seq` | `seq` follows reading order |
| `box`, `vertical` | |
| `role` | `main`, `ruby`, `warigaki`, `note`, `marginal`, `title`, `other` |
| `text_raw` | the transcription line as written, markup included |
| `text` | plain text after markup removal |
| `match_method`, `match_confidence` | how the box was assigned to the text; the confidence is a similarity score in [0, 1], never a calibrated probability |
| `meta` | upstream fields with no column of their own (a split label, a detector score) |

Boxes a reviewer draws on a page photo go on one line per page with role `other`, `meta.scope`
`page` and the whole page as its box, created by the first box drawn on that page.
`atlas review propose-marks` puts the interlinear marks and circles it proposes on the same line, as
units with `method` `detect`, `review` `machine`, no character, and `meta.proposer` naming the
proposer's version. A reviewer names, keeps or removes each one. `atlas review propose-characters`
does the same with the character detector's boxes on pages that have no transcription, filed under
the script the source is written in (`--script tangut`). With `--split`, the page's boxes are refined
for text written in columns: a box lying inside a larger one is dropped as a part of that character,
a box that holds two stacked characters is cut at the row of least ink where the column's pitch puts
the cut, a box that is tall or wide against the page's own boxes is cut where a band of paper across
it leaves two parts of similar size, a box twice a character long is cut at its row of least ink
where the characters touch, and two boxes whose paper gap and combined height make one character are
joined. A unit with no character that is filed
under a script is a crop of the collection, grouped by that script and published with an empty
character; it counts towards its book, under no character, and is left out of review rounds until a
reader names it.

### units

One located unit: a character, a ligature, a mark, a gap, or a sequence awaiting segmentation.

| Field | Meaning |
| --- | --- |
| `id`, `document_id`, `page_id`, `line_id`, `seq` | `document_id` is always set; `page_id` is null for a standalone crop |
| `box` | rectangle on the page image; null for a standalone crop |
| `crop`, `crop_sha256` | URL or archive path of a standalone crop image, and its checksum |
| `granularity` | `char`, `sequence` (an unresolved run), `block` (a type block holding several characters) |
| `kind` | `char`, `sequence`, `ligature`, `iteration-mark`, `voicing-mark`, `punctuation`, `gap`, `unreadable` |
| `role` | structural role on the page, orthogonal to `kind`: `headword`, `gloss`, `main` (running text), `warichu` (split note), `ruby` (reading beside the text), `note`, `header`, `toc`, `heading`, `section-label`, `other`, or null when unspecified |
| `text_source` | the transcriber's string for this unit. When it writes a kana in a different script from the unit's character (`unicode`), such as ツ for つ, no other field of the unit records that choice; the form model ([#501](https://github.com/mkpoli/glyph-atlas/pull/501)) is to take it as a form proposal from the transcription |
| `unicode` | code point sequence, `U+1B002` or `U+304B U+3099`; null when no code point fits |
| `classification` | `unassessed`, `identified`, `ambiguous` (several candidates remain), `unencoded` (identified, no code point exists), `unidentified` |
| `script` | `hiragana`, `hentaigana`, `katakana`, `han`, `hangul`, `gugyeol`, `symbol`, `latin`, `unknown`; the character layer is the authority |
| `style` | style of this unit's letterforms, a value of `data/vocab/style.yaml`. `unassessed` takes the page's, then the document's; a `mixed` page or document passes nothing down, and the unit stays unassessed |
| `candidates` | scored alternatives `{unicode, p}` when `classification` is `ambiguous` |
| `antecedent_ids` | for an iteration mark, the units it repeats, across a line break if needed |
| `group_id` | 連綿 group |
| `voicing` | mark present on the page: `none`, `dakuten`, `handakuten` |
| `method` | `import`; `detect-align`, a detected box aligned to the transcription; `detect`, a box a detector proposed with no text aligned to it; `manual` |
| `confidence` | `detection`, `segmentation`, `text`, `jibo`, and the model that produced them |
| `review` | `machine`, `transcriber`, `reviewed`, `double-reviewed`, `adjudicated`, `disputed`, `rejected` |
| `upstream` | source id and upstream identifier |
| `active` | false once a split or merge retired the unit |
| `split_into`, `merged_into` | segmentation history |
| `meta` | fields with no column of their own, such as the audit sample the unit belongs to (`sample`, `p`, `stratum`, `predicted`, `hidden`) |

A hentaigana form of か derived from 可 has `unicode` U+1B019 (KA-3), `script` hentaigana, and, in
the character layer, 字母 可 and the kana か in `readings`.
U+1B01A (KA-4) derives from 可 as well; which shape a crop of the pair shows is its form claim. The
modern spelling is derived at export.

Schema version 5 removed `written_form` and `variants` from the unit: a table or a review store
that still holds them reads as without them while they are empty, and refuses a value, which
`scripts/migrate_written_forms.py` moves into the ledger.

### characters

One encoded character, from `data/vocab/characters.tsv`: the middle layer, and the only table of the
dataset that is not about an occurrence of anything. Built by `scripts/build_character_table.py`
from one Unicode release's `UnicodeData.txt`, `Blocks.txt`, `Scripts.txt`, `DerivedAge.txt`,
`NamesList.txt`, `Jamo.txt` and `confusables.txt`, with `data/vocab/mj-hentaigana.tsv` and
`data/vocab/graphemes.yaml` for the parts Unicode states for kana forms only.

| Field | Meaning |
| --- | --- |
| `code_point`, `char` | `U+1B127`, 𛄧; the code point is the identity, so the table needs no id of its own |
| `name`, `alias` | the Unicode name; a second name such as the MJ figure name, where it differs |
| `script` | the script property, with hentaigana named as this project names it and `Han` written `han` |
| `category`, `age`, `block` | the general category, the release that assigned the code point, the block |
| `jibo` | 字母: the kanji the form derives from; empty for a kanji, and for a kana or 구결자 whose derivation no source states |
| `readings` | what the character reads as, historical spelling kept; empty when it is not a kana or a 구결자; a Hangul compatibility jamo reads as itself, a syllable or conjoining jamo has none |
| `grapheme` | the representative of its family: a curated one, a kanji family of `grapheme-families.tsv`, or, for a small seal character, its Han character's; its own code point when no family is stated |
| `confusables` | the characters Unicode's confusables table pairs with this one, both directions |
| `variants` | list of `{scheme, id, version}` with scheme `mj`, `ivs`, `glyphwiki` or `local`, when a shape registry has an id for the character |

The table covers every kana of the kana blocks and every CJK unified ideograph, because the ideographs
are the 字母 the kana point at and the characters a source text is written in. It does not cover the
kana of Enclosed CJK Letters and Months (㋕ and the like), which are enclosed forms rather than text,
nor Kana Extended-B (the tone marks of Taiwanese kana), and a code point it does not hold is `None`
rather than an error.

It also holds the 255 구결자 that 한/글 places in the Private Use Area, U+F67E to U+F77C, from
`data/vocab/gugyeol.tsv`. Unicode encodes none of them, so the Hanyang private-use code point is their
identity here, as it is in the documents and fonts that use the convention. Their script is `gugyeol`;
their readings and 字母 stay empty until an openly licensed or cited source states them.

### page_texts

Whole-page transcriptions for pages without line records: `page_id`, `source`, `revision`,
`text_raw`.

### groups

連綿 groups: `id`, `page_id`, `box`, `unit_ids`.

### rubies

One reading field of a 振り仮名 in a line's transcription, with the units of the base it stands over.
`atlas rubies <dataset>` writes it from the lines and units (`glyph_atlas.rubies`).

| Field | Meaning |
| --- | --- |
| `id` | `{line_id}:ruby{n}:{side}`, `n` numbering the line's constructs in document order |
| `page_id`, `line_id` | where the ruby was transcribed |
| `base`, `base_start`, `base_end` | the base as typed, without what a 見せ消ち strikes out, and where it lies in `text_raw` |
| `base_unit_ids` | the units placed for the base, in reading order; empty when the aligner placed none |
| `side` | `right`, a reading; `left`, a 左訓, often a gloss or a second language |
| `text`, `reading` | the reading as typed; spaces removed and katakana mapped to hiragana, historical kana kept |
| `span` | `mono` when the base is one character; `group` when one reading covers a run |
| `source` | the markup: `振り仮名`, `ルビ`, `迎え仮名`, or `legacy` for `base（reading）` |
| `placement` | `unchecked` until a reviewer saw the ruby on the page over these units |

A base can carry two readings: `《振り仮名：鯡漁図｜ヘロキコイキ｜ニシントリ》` is two rows over the
same units. A nested ruby is a row of its own, so a unit can sit under a reading of its own and a
reading of its word; `rubies.by_unit` lists both. A run is never split into per-character readings,
since the markup does not say where one character's reading ends. Units are matched to the line's
tokens by their transcribed text, so a unit whose box was relabelled or whose text the aligner
did not place is left out of the base.

### reviews

Append-only log: `id`, `target_type`, `target_id`, `field`, `old`, `new` (JSON values, so a box or a
list can be recorded), `role` (model, transcriber, reviewer, adjudicator), `actor`, `evidence`, `at`.
When several reviewers work at once, the log is written by one service and exported; clients never
append to a shared file.

## Vocabularies

`data/vocab/genre.yaml` and `data/vocab/holders.yaml` hold the controlled values with Japanese
labels. `data/vocab/production.yaml` is a tree: an id is its path from the root
(`printed/type/wood`). It and `data/vocab/style.yaml` give each value an English label and a
definition. The site files each crop under one of three style groups, in the order its galleries
list them: running and cursive script; not assessed (with `mixed`); and the formal scripts (seal,
clerical, regular) with the print faces. A publication writes each crop's resolved style;
`scripts/atlas3/styles.py` writes the confirmed document styles into a catalogue whose publish
(`scripts/atlas3/publish.py`) gives them to the crops already published.

`refs.forms(reading)` is every character written for a reading, from the layer, and
`refs.candidates(reading)` is the same list ordered for a classifier and for a reviewer: the modern kana first, then the hentaigana in code point order, then the katakana. The
last group is where the Unicode 18.0 letters fall, so a mask over `candidates("ね")` can score the
alternate NE.
`data/vocab/characters.tsv` is the character layer above, generated
from one Unicode release by `scripts/build_character_table.py`; `data/vocab/hentaigana.tsv` lists
the kana of Kana Supplement and Kana Extended-A with their readings and 字母, generated from
Unicode's NamesList.txt by `scripts/build_hentaigana_table.py`, and `data/vocab/mj-hentaigana.tsv`
carries the MJ figure, 戸籍統一文字番号 and 学術用変体仮名番号 of the same code points.
`data/vocab/mj-kanji.tsv`, generated by `scripts/build_mj_kanji_table.py` from the MJ文字情報一覧表,
carries every MJ figure of the kanji list by the UCS code point it corresponds to (対応するUCS). A
character's `variants` lists an `mj` entry for every figure either table gives its code point,
several where the kanji table has several, each with the version in its table's first header line.
`data/vocab/han-ids.tsv` gives each ideograph's Ideographic Description Sequences from BabelStone's
IDS.TXT, and `data/vocab/han-component-forms.tsv` the component forms that stand for another character
(⺡ for 氵, 氵 for 水); `scripts/build_han_components.py` writes both, and search reads them to find a
character by its components. `data/vocab/han-component-ucv.tsv`, from the same script, lists the
component variations the IRG gives as unifiable or not (戶 户 戸), which the structure layer reads, and
`data/vocab/han-component-ucv-unified.tsv` the characters each entry lists as unified (東 柬 in 欄),
which `glyph_atlas.ucv_forms` reads alongside `data/vocab/han-component-ucv-forms.json` (unencoded
GlyphWiki and IDS shapes from ids-input, record `data/sources/ids-input-ucv-forms.yaml`) to offer a
character written with another unified shape (儻 with 黒, 鬼 with `&GW-twedu-a04683-023;`). The review
app draws `&GW-…;` UCV references from the UCV outlines in `hostOutlines.json.gz`.
`data/vocab/han-component-ucv-grid.tsv` lays out the shapes of UCV 187 (曾 曽) and 188 (會 㑹) as a grid, rows by what
stands over the box and columns by the box, and `data/vocab/han-component-ucv-figures.tsv` places each IVD figure of a
character holding them in its cell, both read by `glyph_atlas.ucv_grid` and edited by hand. `data/vocab/graphemes.yaml` states the curated kana assignments, 字母
overrides and cited orthographic families. A new value must state its source.
`data/vocab/words.tsv` and `data/vocab/word-spellings.tsv` record the characters cited as writing a
word (計, 許 and 斗 for the particle ばかり), one row per source statement; the spellings of a word are
read through the word, never as a pair of characters (decision 0004).

Refresh the cached Unicode files before rebuilding the character table; they live in `cache/ucd/`
and are not in git.

```sh
for f in UnicodeData.txt Blocks.txt Scripts.txt DerivedAge.txt NamesList.txt Jamo.txt; do
  curl -o cache/ucd/$f https://www.unicode.org/Public/18.0.0/ucd/$f
done
curl -o cache/ucd/confusables.txt https://www.unicode.org/Public/security/latest/confusables.txt
uv run python scripts/build_character_table.py cache/ucd
```

### dates

`atlas dates` collects every dated statement the sources make about each document as an attributed
claim (`DateClaim`, written to `work/dates/claims.jsonl`), and resolves what each document shows
(`resolved.jsonl`). On the site each claim is an assertion of the ledger (`docs/design/form-model.md`):
subject the document, predicate `date_<kind>`, the fields below but its id, kind, tier and source as its
value, asserted by `source:<id>` with an evidence row naming the source and the locator. What each
document shows is `document_dating` (migration 0052).

`--fetch` also reads linked Tokyo, Ryukyu and Kyoto catalogue date fields, cached in
`cache/date-catalogues/`, and the Honkoku v1 publication-year index for NDL training records.
Copied Honkoku metadata and Wikisource scan-index years retain their own source locators.
Records sharing an exact Honkoku entry identifier or IIIF manifest reuse those statements;
titles alone never establish identity. AMANE's embedded date fields are read as derived claims,
excluding its Western sort years. Mixed catalogue fields keep content, composition and copying
dates separate, with supplied copying dates marked uncertain.

| Field | Meaning |
| --- | --- |
| `id`, `document` | the claim's id, from its document, source, locator, text and kind |
| `kind` | `composed` (成立, the text itself), `copied` (書写, 補写 noted), `colophon` (奥書, 識語, 序, 跋, 刊記), `annotated` (加点), `printed` (刊行), `edition` (a later impression or edition), `exemplar` (the date of the copy it was copied from, 元奥書), `produced` (the holder dates the item and says no more), `other` (a date of the content, 内容年代) |
| `scope` | `witness` for this copy, `work` for the work it carries: 国書's work dates and every `composed` |
| `text` | the date as the source writes it, verbatim |
| `start`, `end` | first and last year in the Western calendar (Julian before 1582-10-15, Gregorian after, as HuTime's 101.1); one is null for `before` or `after` |
| `precision` | `day`, `month`, `year`, `years` (a range or an era span), `decade`, `century`, or `period`: words that name a time with no years read from them, a named period such as 江戸後期 or an era date HuTime could not convert, kept as written |
| `qualifier`, `uncertain` | `circa`, `before` or `after`; a question mark or 推定 in the source |
| `day`, `calendar`, `conversion` | the Western-calendar day of a dated day; whether the text is in the Japanese calendar; the HuTime request that converted it |
| `tier` | `attested` (a catalogue field states it), `derived` (read from a free-text note) |
| `source`, `locator`, `note` | the data/sources id, the record URL and its field (`#bpublish.0`, `#metadata=Publication Date`), and the note or work the date belongs to |

An era year is placed in the Western year its first day falls in (寛政3年, 1791-02-03 to
1792-01-23, is 1791); where the source writes the Western year beside the era, the source's stands.
A document with no claim that has years stays undated.

What a document shows (`dates.resolve`): on the witness axis, the first kind with a dated claim about
this copy, in the order copied, colophon, produced, annotated, printed, edition for handwriting and
edition, printed, produced, colophon, copied, annotated for print (a later impression dates the copy in hand more closely than the first printing); on the composed axis, its
composition. Within a kind, attested wins over derived, a holder's manifest over 国書 and
the aggregators, then the more precise claim. A claim that does not overlap the chosen one makes the
date `disputed`, and every claim stays listed.

## Exports

`atlas export` writes a release directory. Options select the licence set (`--licence CC-BY-SA-4.0`
keeps records whose image and text rights compose into that licence), the review states, and whether
crops are materialised. Every release directory holds `ATTRIBUTION.md`, generated from the rights
fields of the records it contains.

### Field provenance and verification status

The live collection (`glyph-atlas-v3`, migration `0054_field_provenance.sql`) tracks automated
provenance and human verification independently for four fields per crop: `bbox` (0), `grapheme`
(1), `form` (2), and `style` (3).

- `model_versions(id, stage, version, artifact_sha256, created_at)` and
  `pipeline_runs(id, model_version, recipe_hash, code_commit, source, started_at, finished_at)`
  store each automated stage's version and recipe once.
- `crops` carries four nullable integer run pointers (`bbox_run`, `grapheme_run`, `form_run`,
  `style_run`). A `NULL` pointer resolves to `legacy` at read time.
- `crop_field_locks(crop, field, cut, revision, verified_value, actor, submission, at)` is a sparse
  `WITHOUT ROWID` table where row presence means `human_verified` and absence means
  `machine_predicted`.
- `field_lock_audit` records lock carries, redraw invalidations, explicit releases, and each value of a
  person's that a publication replaced (`override`): the earlier and the new value, the submission that set
  the earlier one, and in `reason` the change, who set it and when, with `flag` (`review` or `forms`) where a flag or a forms issue held it.

Full Atlas Index and open-data Parquet/TSV exports (`schema_version: 2`) append eight optional
trailing columns: `bbox_status`, `grapheme_status`, `form_status`, `style_status`
(`machine_predicted` or `human_verified`), and `bbox_version`, `grapheme_version`, `form_version`,
`style_version` (resolved model version or `legacy`). Older `schema_version: 1` releases omit these
columns and read as `machine_predicted` / `legacy`. See
[decision record 0016](decisions/0016-field-provenance-locks.md).
