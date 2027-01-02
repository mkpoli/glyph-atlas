# Licensing

The dataset licence is CC BY-SA 4.0. It covers the annotations and the compilation made here. Each
record also carries the rights of its image and of its text, because the upstream terms differ and
because a scan of a public-domain page may carry no copyright of its own.

## How upstream terms compose

| Upstream terms | In a CC BY-SA 4.0 release |
| --- | --- |
| Public domain, PDM 1.0 | included; the record keeps the public-domain mark, which describes a status and is never replaced by the dataset licence |
| CC0 1.0 | included; a waiver, recorded as such |
| CC BY 4.0 | included with attribution |
| CC BY-SA 4.0 | included with attribution |
| CC BY-SA 3.0 | included as an adaptation, attribution and the 3.0 notice kept |
| CC BY-SA 2.1 JP (MJ table, NINJAL images) | included as an adaptation: article 5 of that licence allows derivative works under a newer version or another jurisdiction's licence with the same elements; notices and modifications recorded |
| 공공누리 제1유형(출처표시), KOGL Type 1 (국립한글박물관) | included with the source named; the record keeps the KOGL notice, and the image itself is never described as CC BY-SA |
| Bespoke free-reuse terms (京都大学 RMDA, 国立公文書館, 木簡庫) | included when the terms allow copying, modification and redistribution; the terms URI and the obligations are stored on the record, and the image itself is never described as CC BY-SA |
| NC, ND, research-only, permission-required or unstated, on a flat reproduction of a work dated up to 1900 or undated | included as public domain (see below); the holder's statement is kept in `holder_terms`. A photograph of an object or an editorial drawing is not a flat reproduction and keeps the terms |
| NC, ND, research-only, permission-required or unstated, on a flat reproduction of a work dated after 1900 | never in a release build; the record may exist with coordinates and no crop, provided the text and metadata it carries are themselves clear |

## Image holders seen in the upstreams

| Holder | Terms | Evidence |
| --- | --- | --- |
| 国立国会図書館, インターネット公開（保護期間満了） | free use, no application | https://www.ndl.go.jp/jp/use/reproduction/index.html |
| 国文学研究資料館 (国書データベース) | per item: PDM, CC BY, CC BY-SA, CC BY-NC, CC BY-NC-SA, CC BY-ND, CC BY-NC-ND, RightsStatements labels, all rights reserved | https://kokusho.nijl.ac.jp/page/terms.html |
| CODH 日本古典籍データセット | CC BY-SA 4.0 | http://codh.rois.ac.jp/pmjt/ |
| CODH 篆書字体データセット | per book: CC BY-SA 4.0, or CC BY-NC-SA 4.0 for 選集漢印分韻 and 朝陽閣字鑑 (TE00040–TE00058); a derived dataset ships the list of image providers and holders | https://codh.rois.ac.jp/tensho/ |
| 東京大学史料編纂所 くずし字データセット | CC BY 4.0 | https://lab.hi.u-tokyo.ac.jp/datasets/kuzushiji |
| 漢字字体規範史データセット（HNG）基本データセット | CC BY-SA 4.0, or GPL-2.0-or-later at the user's choice; the atlas takes CC BY-SA 4.0 | https://github.com/chise/hng-basic-data/blob/e2174a30844b8100c34af1c0dbe1e301f186883e/README.md |
| HNG `daijiten-data`（上田万年等編『大字典』、啓成社、1917年） | Public domain: all five co-editors died by 1962 (expired in Japan 2012-12-31; pre-1923 in the US; NDL `info:ndljp/pid/950498` marked PDM). Flat headword crops and factual index mappings | https://dl.ndl.go.jp/info:ndljp/pid/950498 |
| 京都大学貴重資料デジタルアーカイブ | free reuse with credit, change notice and link; some holdings need approval; a bulk crop package is to be confirmed with the library | https://rmda.kulib.kyoto-u.ac.jp/reuse |
| Gallica (Bibliothèque nationale de France) | non-commercial reuse free with the source line; commercial reuse under a paid licence; metadata Etalab open licence | https://gallica.bnf.fr/edit/und/conditions-dutilisation-des-contenus-de-gallica |
| 国立公文書館デジタルアーカイブ | free reuse; metadata CC0 | https://www.digital.archives.go.jp/secondary-use |
| ADEAC (会津若松市立会津図書館, 岡山市立図書館 and other municipal archives) | per item, stated in the IIIF manifest's `rights` and 権利関係 metadata; the items seen are CC BY 4.0 with the holder as `requiredStatement`. 岡山市立図書館 asks to be told of use in publications, broadcasts, exhibitions and products, and for a copy of any publication; items marked 独自規定あり need an enquiry | https://adeac.jp/okayama-city/terms-of-use |
| e国宝 (国立文化財機構) | private use only; licensing through the image office of the institution holding the object | https://emuseum.nich.go.jp/about |
| 琉球大学附属図書館 貴重資料 | own holdings: secondary use without application so far as it infringes no copyright; 阪巻・宝玲文庫 belongs to the University of Hawaiʻi at Mānoa Library, which the page names for enquiries | https://www.lib.u-ryukyu.ac.jp/okinawa/valuable-reference/ |
| 早稲田大学古典籍総合データベース | permission required | https://www.waseda.jp/library/user/using-images/ |
| 慶應義塾大学 | all rights reserved | https://dcollections.lib.keio.ac.jp/ja/about |
| 奈良文化財研究所 木簡庫 | images surveyed by 奈良文化財研究所: free reuse including commercial, with a source line and a modification notice; other institutions' tablets follow their own terms | https://mokkanko.nabunken.go.jp/ja/?c=help |
| 국립한글박물관 아카이브 | per record in `koglCdId`; `CD00167` is 공공누리 제1유형(출처표시), and only those records are collected | https://archives.hangeul.go.kr/ko/M000000614/html/view |
| 서울대학교 규장각한국학연구원 | its FAQ permits free use of material published on its website with attribution to the institute; verify individual records before collection | https://kyu.snu.ac.kr/news/faq/ |
| 국가유산청 국가유산 검색 Open API | per photograph in `imageNuri`; `A` is 공공누리 제1유형(출처표시), and only those photographs are collected | https://www.khs.go.kr/html/HtmlPage.do?pg=/publicinfo/pbinfo3_0202.jsp&mn=NS_04_04_02 |
| British Library, Endangered Archives Programme (EAP140, the Tangut collection of the Institute of Oriental Manuscripts, RAS) | each IIIF manifest's `requiredStatement`: "Except as otherwise permitted under your national copyright law this material may not be copied or distributed further"; the catalogue's user condition is "For research purposes only"; recorded as `restricted` | https://eap.bl.uk/archive-file/EAP140-1-52/manifest |
| 俄藏黑水城文獻 (上海古籍出版社, 1996–; Institute of Oriental Manuscripts, RAS) | a printed photographic edition with no reuse terms read; its plates reproduce Western Xia prints and manuscripts, so they are recorded as public domain with the publisher's terms kept as `restricted`. Only plate pages are used, never the editors' text | https://ndlsearch.ndl.go.jp/books/R100000002-Ia0000020350 |
| 국립중앙도서관 디지털도서관 원문보기 | no 공공누리 mark; `[관외이용-무료]` means copyright has expired or the rightsholder gave permission to read outside the library, not that reuse beyond viewing and printing is licensed; recorded as `restricted` | https://www.nl.go.kr/NL/contents/N70600000000.do |

Honkoku-Lines' provider table lists 29 institutions with the licence of each
(https://huggingface.co/datasets/yuta1984/honkoku-lines); it is the reference for holders reached
through みんなで翻刻.

## Text

- みんなで翻刻 transcriptions: CC BY-SA 4.0, stated in the honkoku-data README and on the project wiki.
  No terms page exists on the application itself.
- Honkoku-Lines transcriptions and metadata: CC BY-SA 4.0; construction code MIT.
- NDL古典籍OCR学習用データセット: CC BY-SA 4.0.
- NIJL「日本古典籍体現系オープンデータセット」(`gitlab.nijl.ac.jp/Kokusho`): machine-generated NDL Kotenseki OCR v3 line text over pre-modern books in 国書データベース, recorded as public domain (`PD`) with attribution to 国文学研究資料館; page images follow each book's 国書データベース manifest terms.
- HDIC KRM, KTB and TSJ (観智院本類聚名義抄, 高山寺本篆隷萬象名義, 天治本新撰字鏡): CC BY-SA 4.0, stated
  in the repositories' READMEs and in each TSV's header. The page images they are placed on are NDL
  facsimiles, all marked PDM.
- 青雀古籍 (YingdaZhao), 龍龕手鏡 table: CC BY-SA 4.0 for the project's own work; its README says the origin and licence of
  the first transcription could not be traced. It places and labels crops of the 宋刻本, which is public domain on
  Wikimedia Commons, and is not republished.
- nk2028 tshet-uinh-data (廣韻 of the 澤存堂本: entries, and each entry's leaf, column and place): CC0 1.0,
  stated in the repository's LICENSE. nk2028's photographs of the printing name 韻典網 as their source
  and neither a holder nor terms; they reproduce flat printed pages, so the rule above records them as
  public domain with `unknown` kept as the holder's terms. 東京大學東洋文化研究所's scan of the same
  printing is marked public domain on Wikimedia Commons.
- Unicode data files and the IVD: Unicode License v3, notice and text in `LICENSES/Unicode-3.0.txt` and reproduced in
  `ATTRIBUTION.md`. `data/vocab/han-component-ucv-grid.tsv` and `data/vocab/han-component-ucv-figures.tsv` list IVD
  sequences with the cell each figure was read into.
- GlyphWiki glyphs: free for any use without attribution, per the site's licence page.
- Parts no code point names (`data/vocab/custom-parts.tsv`, record `data/sources/ids-input-custom-parts.yaml`):
  ids-input's table of BabelStone's numbered parts (public domain), CHISE IDS entities and zi.tools stroke chains,
  each with the identifier ids-input gives the shape. Which shape a part is, and which name another source gives it,
  are facts; the table holds those facts and no text of CHISE's GPL-2.0-or-later files, and credits every source.
- UCV forms and GlyphWiki outlines (`data/vocab/han-component-ucv-forms.json`,
  `apps/review/src/lib/ucvOutlines.json.gz`, record `data/sources/ids-input-ucv-forms.yaml`): ids-input's
  IRG UCV/NUCV form table (Unicode Terms of Use) and GlyphWiki's form outlines
  (GlyphWiki-License). The atlas uses the form references and draws the outlines without attribution,
  as the licence permits, and credits the sources in the record.
- IDS search (`apps/cloudflare/src/idsStructural.generated.js`, `apps/review/static/data/ids-search.txt.gz`,
  record `data/sources/ids-input-structural-search.yaml`): ids-input's structural search (MIT) and the rows of its
  corpus from BabelStone (public domain), Yi Bai's IDS (Copyright (c) 2021 Yi Bai, MIT, `LICENSES/MIT-yi-bai-ids.txt`)
  and ids-input itself (MIT). No row from CHISE's GPL-2.0-or-later files is taken.
- Component tables (`data/vocab/han-ids.tsv`, `data/vocab/han-component-forms.tsv`,
  `data/vocab/han-component-ucv.tsv`, `data/vocab/han-component-ucv-unified.tsv`): BabelStone
  IDS.TXT, whose header states that IDS sequences are facts not eligible for copyright and waives any
  claim to the file's format, used as public domain and credited; Unicode's
  EquivalentUnifiedIdeograph.txt (Unicode License v3); cjkvi-variants `radical-variants.txt`, used as
  public domain like the rest of that database; the IRG's lists of unifiable and non-unifiable
  component variations from the IWDS data files, which state no licence and are used as public
  domain, each row being a fact about two shapes. BabelStone's data descends in part from Kawabata
  Taichi's IDS, which derives from CHISE; the atlas reads only BabelStone's file.
- IDS parts palette (`apps/review/static/palette/ids-parts.json`, record `data/sources/ids-parts.yaml`):
  the components of BabelStone's sequences (public domain), the ones hfhchan/ids v1.0.2 leaves
  undecomposed (MIT, `LICENSES/MIT-hfhchan-ids.txt`), stroke counts and the 常用漢字 and 通用规范汉字表 sets from
  Unihan 18.0.0 (Unicode License v3), and each part's first-stroke class from KanjiVG r20260714. That
  column adapts KanjiVG and is shared alike under CC BY-SA 3.0 with the 3.0 notice kept, so the file is
  released under CC BY-SA 3.0. Its two webfont subsets, Plangothic and Noto Sans CJK JP, are under the
  SIL Open Font License 1.1 (`apps/review/static/fonts/README.md`).
- 異体字 relations (`data/vocab/kanji-variants.tsv`): Unihan, UnicodeData and SealSources (Unicode License v3),
  Wikidata P5475 (CC0), yitizi (CC0), OpenCC (Apache-2.0), MJ縮退マップ (CC BY-SA 2.1 JP), HNG
  (CC BY-SA 4.0) and cjkvi-variants. A variant relation between two characters is a fact without
  creative expression, so a relation table that states no licence (cjkvi-variants) is used as public
  domain, and Wikidata's statements are used under CC0 whichever dictionary they cite.
- 通用规范汉字表 附件1 (`data/vocab/tongyong-guifan-forms.tsv`): a law of the People's Republic of China, outside copyright
  (著作权法第五条), in mandel59's transcription (CC0) of Wikisource's (public domain).
- Headwords of the 說文解字 and the 廣韻 (`data/vocab/headword-readings.tsv`): shuowen.org's data (Apache-2.0,
  `LICENSES/Apache-2.0.txt`) and nk2028's tshet-uinh-data (CC0). Of shuowen.org's entries the table keeps the 親字, the 重文
  and the 反切, rearranged one row a reading; neither its repository nor OpenCC's holds a NOTICE file.
- 通用规范汉字表 (`data/vocab/tongyong-guifan.tsv`): the positions of its 8,105 characters, from Unihan 18.0.0 kTGH
  (Unicode License v3). The labels of graphemes (`apps/cloudflare/src/graphemeLabels.json`) draw on it, on Unihan's
  simplified forms and on the 常用漢字表's older forms as CJKVI gives them.

## Composer drawings

The IDS editor previews a description with a port of han-compose (https://github.com/mkpoli/han-compose,
MIT) that draws from the composer's web export, served from R2 under `/atlas/composer/<version>/`.
The export's `manifest.json` lists its sources and their terms, and the export carries the licence
texts it needs (`OFL.txt`, `MIT-hfhchan-ids.txt`):

- Glyph outlines and the pieces cut from them: Noto Sans CJK JP 2.004 (© 2014-2021 Adobe, with
  Reserved Font Name 'Source') and Plangothic P1 and P2 (Copyright (c) 2024 Fitzgerald P.
  Köeingsegg, no Reserved Font Name declared), all under the SIL Open Font License 1.1. A drawing is
  made from those outlines and is never offered under a font's name.
- Pieces cut along KanjiVG's component groups, and the hand forms of 𠂇: KanjiVG r20260714,
  Copyright (C) 2009-2013 Ulrich Apel, CC BY-SA 3.0 (https://kanjivg.tagaini.net/). A drawing that
  uses them adapts KanjiVG's data and is shared alike under CC BY-SA 3.0 with this notice.
- Sequences: BabelStone IDS (Andrew West, file date 2025-06-27), public domain as its header states,
  with han-compose's own replacements (MIT); positional forms from cjkvi-variants
  `radical-variants.txt` (川幡太一), public domain; the list of characters drawn whole from
  hfhchan/ids v1.0.2 (Copyright (c) 2021 Henry Chan, MIT).
- The port (`apps/review/src/lib/composer/`) is MIT, as is the rest of the code.

The editor names the fonts and KanjiVG beside its preview and links here. Drawings stored under
`/atlas/ids/` are made by the same composer and carry the same terms.

## Character finder

`/cutter` finds characters with a small network (`apps/review/src/lib/cutter/small_net.bin`). Its weights are under
CC BY-SA 4.0 after the pages they were trained on; glyph-cutter's `small/README.md` lists them.

- 『日本古典籍くずし字データセット』, ROIS-DS Center for Open Data in the Humanities, CC BY-SA 4.0,
  https://doi.org/10.20676/00000340.
- AncientDoc, ByteDance, CC0 1.0, https://huggingface.co/datasets/ByteDance/AncientDoc.
- 開源古籍, 北行日錄, CC BY-SA 4.0, https://www.openguji.com/about.
- Headword boxes of dictionaries on Glyph Atlas, CC BY-SA 4.0.

## Attribution

Each release carries `ATTRIBUTION.md`, generated from the rights fields: one entry per source and per
holder present in the release, with the attribution string the holder asks for. The CODH string is
『日本古典籍くずし字データセット』（国文研ほか所蔵／CODH加工）doi:10.20676/00000340. Where a source's licence asks that a copy
carry its text (Apache-2.0, Unicode License v3), the text in `LICENSES/` follows in full, and the tables of `data/vocab/`
made from such a source are distributed with that folder. The Creative Commons licences and KOGL ask for a credit and a
link, and CC0 and public-domain sources for nothing.

## Copyright in crops

A faithful photograph of a flat original is not a work under Article 2 of the Japanese Copyright
Act: the Tokyo District Court held so for photographs reproducing prints (東京地判平成10年11月30日,
版画写真事件; summary at https://ja.wikipedia.org/wiki/版画写真事件 and
https://iplaw.hatenadiary.org/entry/19981130/p1). A scan of a page of a pre-modern book, and a
rectangle cut from it by coordinates, is such a reproduction of a public-domain work, so it carries
no copyright of its own. In the EU, Article 14 of Directive (EU) 2019/790 states the same for
reproductions of public-domain visual works.

The dataset therefore records the page images of its books as public domain whatever terms their
holder attaches to the photographs. `Document` applies the rule: where `image_rights` holds a
restricting statement (NC, ND, RS-NOC-CR, restricted or unstated), `licence` becomes PD and the
statement moves to `holder_terms`, where it stays as evidence of what the holder asks. A document
dated after 1900 may be a work still in copyright and keeps its holder's terms; an undated document
is taken as pre-modern, which is the dataset's scope. Holder terms are contractual and bind those who
accepted them; the attribution and source lines holders ask for are kept on every record.

The rule covers flat originals. A photograph of a three-dimensional object may carry a
photographer's own rights whatever the age of the object, and an editorial drawing may be a modern
work; neither is treated as a reproduction that carries no copyright of its own. `Document.image_kind` marks such records, and they
keep the licence and terms they state. The Tangut coin source
(`data/sources/babelstone-tangut-coins.yaml`) records four photographs of Western Xia coins; the
article states no licence or photographer credit, so their records say `unknown`. The article's seven
drawings are excluded: they set the characters in type over a white field, so they are not images of
the coins' ink.

### Hosted page photographs

The page view prioritizes the site's own hosted copy of a page's photograph (a WebP of at most
3,000 pixels a side served with the page's credit) when one is packed, and falls back to the
holder's IIIF image service otherwise. Corpus-only books served by an IIIF image service use IIIF
directly without packing duplicate whole-page copies in R2. A non-IIIF page's photograph (and any
regular exported page with a cached scan) is hosted by default whenever:

- its pages are flat reproductions of a public-domain work, so the rule above applies to the whole
  page as it does to a crop;
- its image licence is one the site serves crops under (`PROXYABLE`), which the export checks;
- a cached copy of the page scan is available locally; and
- the source or document has not intentionally opted out in `data/sources/<id>.yaml` (via
  `host_pages: false` for the whole source, or `unhosted_pages` for individual document ids).

Withdrawing a document (`data/vocab/withdrawn.yaml`) takes its page photographs off the site with
its crops, and opting a source or document out removes its photographs at the next publication.
Opted out so far: `ecang-heishuicheng` (`host_pages: false`), whose scans of 俄藏黑水城文獻 were
supplied privately by a reader.

### Linked page images

A source whose holder serves every page image at a stable HTTPS URL can set `link_pages: true` in
`data/sources/<id>.yaml`. Its crops are still cut and hosted, but their context is the holder's own
whole-page image, linked from the page's `image` URL (`context_basis: page_photo`), so no context cut
or page photograph is packed and the holder's server carries the page images. The publication refuses
any other unhosted image. Linked so far: `open-guji`, whose half-leaf PNGs at `blob.open-guji.com` are
the very images its boxes were drawn on.

A compilation may be protected under Articles 12 and 12-2. CC BY-SA 4.0 claims nothing over material
that needs no permission (its section 2(a)(2)). The dataset states its own rights as applying to the
annotations and the compilation. Contributors agree to CC BY-SA 4.0 for their annotations; a
correction and withdrawal procedure for holders and contributors is in `CONTRIBUTING.md`.
