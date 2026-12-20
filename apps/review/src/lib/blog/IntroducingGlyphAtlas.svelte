<script>
  import { localize } from '$lib/i18n.svelte.js'

  let { onZoom = () => {} } = $props()

  const FIGURES = {
    timeline: {
      src: '/blog/introducing-glyph-atlas/10-timeline-en.webp',
      w: 2880,
      h: 1800,
      alt: 'Glyph Atlas timeline and publication growth',
      caption: 'Timeline and publication growth from September to December 2026.',
    },
    books: {
      src: '/blog/introducing-glyph-atlas/03-books-en.webp',
      w: 2880,
      h: 1800,
      alt: 'Books catalog and multi-edition classical dictionaries',
      caption: 'Books catalog featuring multi-edition classical dictionaries and historical manuscripts.',
    },
    home: {
      src: '/blog/introducing-glyph-atlas/01-home-en.webp',
      w: 3200,
      h: 1880,
      alt: 'Glyph Atlas English homepage',
      caption: 'Explore view: filter by book, script, style, or n-gram sequence, toggle binarized scans, and export as an image.',
    },
    charLong: {
      src: '/blog/introducing-glyph-atlas/02-character-long-en.webp',
      w: 2880,
      h: 1800,
      alt: 'Character page for 龍: grapheme, structures, forms, and related characters',
      caption: 'Character page for 龍 (U+9F8D): grapheme members, IDS-grouped structures, form counts, and related variants.',
    },
    charLongCrops: {
      src: '/blog/introducing-glyph-atlas/02b-character-long-crops-en.webp',
      w: 2880,
      h: 1800,
      alt: 'Historical crops of 龍 across centuries and editions',
      caption: 'Historical crops of 龍 across Chinese, Japanese, and Vietnamese editions from the 6th century to the modern era.',
    },
    cropEdit: {
      src: '/blog/introducing-glyph-atlas/11-crop-edit-en.webp',
      w: 2880,
      h: 1800,
      alt: 'Crop inspector for 龍 on leaf 4 of the Zecuntang Guangyun',
      caption: 'Crop inspector on leaf 4 of the Zecuntang Guangyun: original scan context, neighbouring characters, and structured editing controls.',
    },
    forms: {
      src: '/blog/introducing-glyph-atlas/12-forms-en.webp',
      w: 2880,
      h: 1800,
      alt: 'Forms clustering view for の (44,415 glyphs)',
      caption: 'Forms clustering for の (44,415 glyphs), grouping visual variants across its jibo origins.',
    },
    chronology: {
      src: '/blog/introducing-glyph-atlas/13-chronology-en.webp',
      w: 2880,
      h: 1800,
      alt: 'Chronology view for 龍 from 500 to 1939',
      caption: 'Chronology view for 龍 from 500 to 1939, with century distribution histogram and style filters.',
    },
    stemma: {
      src: '/blog/introducing-glyph-atlas/14-stemma-en.webp',
      w: 2880,
      h: 1800,
      alt: 'Digital stemmatology of 7 Guangyun editions',
      caption: 'Digital stemmatology of 7 Guangyun editions computed from headword order inversions and parsimony splits.',
    },
    crossStemma: {
      src: '/blog/introducing-glyph-atlas/14b-cross-book-stemma-en.webp',
      w: 2880,
      h: 1800,
      alt: 'Cross-book lexical phylogeny across 22 classical dictionaries and 53 editions',
      caption: 'Cross-book lexical phylogeny across 22 classical dictionaries and 53 editions.',
    },
    review: {
      src: '/blog/introducing-glyph-atlas/04-review-en.webp',
      w: 2880,
      h: 1800,
      alt: 'Quick review interface',
      caption: 'Quick Review keyboard-driven verification workspace.',
    },
    ranking: {
      src: '/blog/introducing-glyph-atlas/15-ranking-en.webp',
      w: 2880,
      h: 1800,
      alt: 'Reviewer ranking leaderboard',
      caption: 'Reviewer leaderboard crediting human verification decisions under CC BY-SA 4.0.',
    },
    roadmap: {
      src: '/blog/introducing-glyph-atlas/05-roadmap-en.webp',
      w: 2880,
      h: 1800,
      alt: 'Roadmap and IIIF proposal interface',
      caption: 'Public ingestion roadmap with voting and direct IIIF manifest proposals.',
    },
    datasets: {
      src: '/blog/introducing-glyph-atlas/06-datasets-en.webp',
      w: 2880,
      h: 1800,
      alt: 'Open Data and Public API v1 page',
      caption: 'Open Data downloads (TSV.gz, Parquet, Hugging Face, Kaggle) and Public API v1.',
    },
    rare: {
      src: '/blog/introducing-glyph-atlas/07-rare-en.webp',
      w: 2880,
      h: 2800,
      alt: 'Rare Character Compendium with 7,768 records and photo witnesses',
      caption: 'Rare Character Compendium (珍字集覽): 7,768 documented rare, variant, and unencoded characters with photo witnesses.',
    },
    ids: {
      src: '/blog/introducing-glyph-atlas/08-ids.webp',
      w: 2560,
      h: 1640,
      alt: 'IDS Workshop interactive editor',
      caption: 'IDS Workshop (ids-input): interactive Ideographic Description Sequence editor and component search.',
    },
    han2ids: {
      src: '/blog/introducing-glyph-atlas/08b-han2ids.webp',
      w: 2880,
      h: 1800,
      alt: 'han2ids live browser ONNX recognition on unseen compound ⿱雨龍',
      caption: 'han2ids running ONNX inference directly in the browser on an unseen compound character.',
    },
    han2idsBench: {
      src: '/blog/introducing-glyph-atlas/08c-han2ids-benchmark.webp',
      w: 2880,
      h: 1800,
      alt: 'IDS OCR Leaderboard benchmark',
      caption: 'Public IDS OCR Leaderboard: han2ids v0.7 at 87.50% exact match across 477 test images.',
    },
    glyphStyle: {
      src: '/blog/introducing-glyph-atlas/08d-glyph-style.webp',
      w: 1600,
      h: 900,
      alt: 'glyph-style benchmark and taxonomy preview',
      caption: 'glyph-style hierarchical script/typeface taxonomy and book-disjoint benchmark.',
    },
    hanCompose: {
      src: '/blog/introducing-glyph-atlas/08e-han-compose-6fonts-en.webp',
      w: 2186,
      h: 1434,
      alt: 'han-compose 6-style real-time synthesis for ⿵門身, ⿱宁字, and unencoded ⿰亻哥',
      caption: 'han-compose synthesizing ⿵門身, ⿱宁字, and unencoded ⿰亻哥 across six typeface styles on the fly.',
    },
    glyphCutter: {
      src: '/blog/introducing-glyph-atlas/08f-glyph-cutter-guangyun-en.webp',
      w: 2880,
      h: 1800,
      alt: 'glyph-cutter full woodblock spread of Zecuntang Guangyun with 642 detected boxes',
      caption: 'glyph-cutter detecting 642 boxes (70 headwords and 572 double-column gloss characters) on a full Zecuntang Guangyun woodblock spread.',
    },
    tangut: {
      src: '/blog/introducing-glyph-atlas/08g-tangut-input.webp',
      w: 2880,
      h: 1800,
      alt: 'Tangut Input multi-method lookup interface',
      caption: 'Tangut Input: Cangjie, Four-corner, Draw, Parts, Fanqie, Rhyme Chart, and seven reconstruction systems.',
    },
    contact: {
      src: '/blog/introducing-glyph-atlas/09-contact-en.webp',
      w: 2880,
      h: 1800,
      alt: 'Community and Contact page with live chat preview',
      caption: 'Community & Contact page with bridged Matrix/Discord/Telegram/QQ/IRC rooms and live chat previews.',
    },
  }
</script>

{#snippet figure(fig)}
  <figure class="blog-figure">
    <button
      type="button"
      class="blog-figure-btn"
      onclick={() => onZoom(fig)}
      aria-label={`Enlarge image: ${fig.alt}`}
    >
      <img
        src={fig.src}
        alt={fig.alt}
        width={fig.w}
        height={fig.h}
        loading="lazy"
        decoding="async"
      />
    </button>
    <figcaption>{fig.caption}</figcaption>
  </figure>
{/snippet}

<blockquote class="blog-epigraph">
  <p lang="lzh">
    夫文字之盛，自生民以來，倉頡造字，四海異俗，各有其書。或圓或方，或繁或簡，非一人所生，亦非一邦之物也。其形萬變，其用殊異，因時易制，古今遞襲，更替不斷，正俗互引，紛然莫可殫紀，何其宏富焉！
  </p>
  <p lang="lzh">
    欲格其實，窮其義，究其源，明其道者，必先遍覽其跡，博攷其體，參稽古今，互證異同，然後庶幾得察其幽微，尋其脈絡矣。今盍盡集天下萬世之所書，旁搜衆證，網羅古今，比勘校讎，以爲廣觀乎？
  </p>
  <p class="blog-epigraph-en">
    “Writing has flourished since people first walked the earth: Cangjie fashioned characters, and across the four seas each land formed its own script—round or square, dense or spare—belonging to no single person and no single state. Their forms shift endlessly and their uses diverge, changing with the times, inherited and replaced without pause, orthodox and vulgar drawing on one another until no count can exhaust them. Whoever wishes to examine their reality, exhaust their meaning, trace their origin, and clarify their course must first survey every surviving trace, compare their forms widely, cross-check past and present, and verify likeness against difference. Why not gather everything written across the ages, collect every witness, collate them side by side, and open them to broad view?”
  </p>
</blockquote>

<p>
  <strong><a href={localize('/')}>Glyph Atlas</a></strong> (<span lang="zh-Hant">字形大圖譜</span>) is an open dataset and online collation workspace for historical writing across the Sinosphere. It cuts individual character forms out of pre-modern books from China, Japan, Korea, and Vietnam—covering Han characters, kana (including hentaigana with their source <em>jibo</em>), small seal script, Tangut, Hangul, and Chữ Nôm—and links every crop back to the exact page and bounding box it came from.
</p>

<p>
  I started building it on September 11, 2026, on my own with no institutional funding. Ninety-eight days and 5,435 commits later, it holds 4.37 million character crops across 2,809 volumes and 146,070 graphemes, alongside a small suite of open-source tools for describing, synthesizing, classifying, and cutting historical characters.
</p>

<h2 id="why-build">Why build another historical character archive?</h2>

<p>
  Several large character datasets already exist. For Japanese classical books, CODH maintains the <em>Kuzushiji Dataset</em> (1.08M crops) and the <em>Kokatsuji Dataset</em>, the Historiographical Institute at the University of Tokyo publishes 325k cursive crops, <em>Minna de Honkoku</em> and the National Diet Library provide line-level transcriptions, and NINJAL runs a hentaigana database. For Chinese and Korean material, there is the <em>HNG</em> (Kanji Normative History) database, MTHv2 (1.08M characters), and AI Hub’s 10M-character Joseon Hanja corpus.
</p>

<p>
  If you actually use those datasets for palaeography, type design, dictionary collation, or OCR evaluation, you run into recurring gaps:
</p>

<ul>
  <li>
    <strong>Lost distinctions.</strong> Large OCR corpora routinely fold hentaigana into modern kana (dropping which kanji <em>jibo</em> each form derives from), merge traditional forms into modern Japanese <em>shinjitai</em>, or silently drop characters that Unicode has not encoded yet.
  </li>
  <li>
    <strong>Missing provenance.</strong> Calligraphy dictionaries favor famous masterpieces over everyday woodblock prints and reference dictionaries, and rarely preserve the surrounding page context or exact leaf coordinates needed to verify a reading.
  </li>
  <li>
    <strong>National silos and restrictive licences.</strong> Chinese, Japanese, Korean, and Vietnamese archives sit in separate systems, making it tedious to compare the same character across the <em>Guangyun</em>, <em>Yupian</em>, <em>Longkan Shoujing</em>, <em>Ruiju Myōgishō</em>, and <em>Đại Nam Quốc Âm Tự Vị</em>. Several large sets are restricted to non-commercial research or domestic institutions.
  </li>
</ul>

<p>
  Glyph Atlas flips the starting point. Dictionaries and Unicode treat writing as a set of standards; Glyph Atlas starts from the written page. Every crop keeps its book metadata, page number, bounding box, date range, production method, and genre, so any character can be traced back to the page where it was written.
</p>

<h2 id="keep-every-cut">Keep every cut, and separate the layers</h2>

<p>Two design decisions shape the entire database.</p>

<p>
  First, ingestion follows a strict <strong>“keep every cut” (<span lang="zh-Hant">寧濫毋缺</span>)</strong> policy. Whether Unicode encodes a character, whether a form looks standard or eccentric, or whether an automated aligner has low confidence decides nothing about inclusion. Low-confidence, doubtful, and unlabelled crops stay in the dataset with their provenance and status recorded; errors are tagged rather than deleted. Because nothing is discarded, improved detection and recognition models can re-run over existing books in batches while human reviewers focus on genuine variants and unencoded forms.
</p>

<p>
  Second, the data model separates four top-down layers and tracks <strong>style</strong> as an independent dimension (documented in full at <a href={localize('/hierarchy')}><code>/hierarchy</code></a>):
</p>

<ul>
  <li>
    <strong>Grapheme</strong>: the linguistic character unit, grouping variant code points, kana and hentaigana of the same sound value, corresponding small seal forms, and custom drawn cursive forms.
  </li>
  <li>
    <strong>Structure</strong>: the normalized component tree—components and layout only, ignoring stroke styling.
  </li>
  <li>
    <strong>Form</strong>: the concrete graphic design, distinguishing stroke connections, component variants, proportion, and degree of cursivization, named by the broadest distinguishing key (unified code point, IVD sequence, IDS string, or a site private-use drawn form).
  </li>
  <li>
    <strong>Glyph</strong>: a single ink occurrence cut from a specific page, tied to its image coordinates and source attribution.
  </li>
  <li>
    <strong>Style</strong> <em>(independent dimension)</em>: regular, running, cursive, seal, clerical, Song/Mincho, or Gothic, attached to crops or books without altering grapheme or structure identity.
  </li>
</ul>

<p>
  All annotations and dataset records produced by Glyph Atlas are released under <strong>CC BY-SA 4.0</strong>, and the code under <strong>MIT</strong>. Upstream image and transcription rights are recorded per crop, so researchers, font designers, and ML engineers can filter out the exact subset whose licence fits their work.
</p>

<h3>What this unlocks in practice</h3>

<p>Turning whole historical books into per-character positioned data opens up workflows that were impractical before:</p>

<ul>
  <li>
    <strong>Distant reading and cross-book search—down to body glosses.</strong> Finding a headword in a traditional dictionary used to mean flipping pages or consulting a page index and scanning columns by eye; finding a character inside double-column body glosses was nearly impossible without reading cover to cover. Once every character on the page is boxed and indexed, both headwords and gloss characters are searchable across dozens of editions at once. Simply cutting and aligning multiple editions of the <em>Guangyun</em> immediately surfaced transcription errors and omissions in widely used digital <em>Guangyun</em> texts.
  </li>
  <li>
    <strong>Fine-grained palaeography and kana history.</strong> Because the four-layer model preserves fine distinctions instead of flattening them, you can trace how <em>no</em> (<code>の</code>) splits across its four <em>jibo</em> origins (<em>乃, 濃, 能, 農</em>) and degrees of cursivization, or track abbreviated and regional kanji forms across centuries.
  </li>
  <li>
    <strong>Type design and historical revivals.</strong> Rather than relying on a handful of calligraphy exemplars, type designers can inspect real distributions of woodblock, movable-type, and manuscript forms for a given period.
  </li>
  <li>
    <strong>Unicode / IRG evidence.</strong> Unencoded characters and variants flow directly into the companion <em>Rare Character Compendium</em> with original page citations, ready to support IRG proposals.
  </li>
  <li>
    <strong>Per-character OCR training and benchmarking.</strong> Licence-filtered subsets with ground-truth page coordinates support training and cross-book evaluation for cutters, style classifiers, and IDS recognizers.
  </li>
</ul>

<h2 id="current-numbers">98 days in: current numbers</h2>

{@render figure(FIGURES.timeline)}

<p>
  The first commit landed on <strong>September 11, 2026</strong>, starting with alignment pipelines for Japanese classical books (CODH, HI Lab, Honkoku, NDL). The first public release went live on <strong>October 19</strong>, followed by bridged community chat, IDS Workshop integration, the Tangut <em>Tongyin</em> rhyme book, the <code>bigfatfish</code> community bot, IIIF roadmap proposals, multi-edition classical dictionaries, and digital stemmatology.
</p>

<p>As of <strong>December 17, 2026</strong> (day 98, 5,435 commits, 182 releases):</p>

<div tabindex="0" role="region" aria-labelledby="blog-metrics-caption" class="blog-table-wrapper">
  <table class="blog-metrics-table">
    <caption id="blog-metrics-caption">Glyph Atlas corpus statistics as of December 17, 2026</caption>
    <thead>
      <tr>
        <th scope="col">Metric</th>
        <th scope="col" class="num">Count (2026-12-17)</th>
        <th scope="col">Notes</th>
      </tr>
    </thead>
    <tbody>
      <tr>
        <th scope="row">Published crops</th>
        <td class="num"><strong>4,374,923</strong></td>
        <td>20,158 pages across 2,809 volumes (1,494 grouped works)</td>
      </tr>
      <tr>
        <th scope="row">Graphemes</th>
        <td class="num"><strong>146,070</strong></td>
        <td>Across 86 corpora and library sources</td>
      </tr>
      <tr>
        <th scope="row">Han / Kana crops</th>
        <td class="num"><strong>3.15M / 914k</strong></td>
        <td>Includes hentaigana with <em>jibo</em> attribution</td>
      </tr>
      <tr>
        <th scope="row">Small Seal / Tangut / Hangul</th>
        <td class="num"><strong>23k / 9,959 / 1,776</strong></td>
        <td>Includes <em>Shuowen Jiezi</em> and Tangut <em>Tongyin</em></td>
      </tr>
      <tr>
        <th scope="row">Human review decisions</th>
        <td class="num"><strong>38,943</strong></td>
        <td>30,525 crops reviewed by 76 contributors</td>
      </tr>
      <tr>
        <th scope="row">Roadmap</th>
        <td class="num"><strong>617 editions · 391 works</strong></td>
        <td>Spanning 85 holding institutions (290 community proposals)</td>
      </tr>
    </tbody>
  </table>
</div>

{@render figure(FIGURES.books)}

<p>
  A major recent focus has been multi-edition classical dictionaries (<em>philology / xiaoxue</em>): 27 works, 1,134 volumes, 36,269 pages, and 997,196 character boxes so far. Key works are intentionally ingested in multiple editions for collation—8 editions of <em>Guangyun</em> (352k boxes), 4 of <em>Jiyun</em> (102k), 7 of <em>Daguangyi Hui Yupian</em> (81k), 6 of <em>Leipian</em> (72k), 4 of <em>Gaibing Wuyin Jiyun</em> (72k), and 5 of <em>Longkan Shoujing</em> (67k)—alongside Japanese dictionaries (<em>Ruiju Myōgishō</em>, <em>Tenrei Banshō Meigi</em>, <em>Shinsen Jikyō</em>), Tangut <em>Tongyin</em>, and the Vietnamese Nôm dictionary <em>Đại Nam Quốc Âm Tự Vị</em>.
</p>

<h2 id="touring-the-site">Touring the site</h2>

<h3>1. Explore and character views</h3>

{@render figure(FIGURES.home)}

<p>
  The home page at <a href={localize('/')}>glyphatlas.org</a> lets you filter by book, script, style, frequent graphemes, or 2-/3-character sequences, toggle between original scans and binarized black-and-white, switch between collage and grid layouts, and export any filtered view as a single image.
</p>

{@render figure(FIGURES.charLong)}

<p>
  Opening a character such as <a href={localize('/character/U+9F8D')}><code>龍</code> (<code>U+9F8D</code>)</a> displays its grapheme members (<code>龍竜龙</code>), IDS-grouped structures, form counts, and related variants at the top, followed by hundreds of actual book crops spanning the 6th century to the modern era across Chinese, Japanese, and Vietnamese editions.
</p>

{@render figure(FIGURES.charLongCrops)}

<h3>2. Crop inspection and original-page collation</h3>

{@render figure(FIGURES.cropEdit)}

<p>
  Clicking any crop opens its inspector: the original scan context and bounding box on the left, the neighbouring characters in the same column below, and editing controls on the right for grapheme, reading, structure, form, <code>+IDS</code> entry, worm-damage flags, and exact provenance/licence.
</p>

<h3>3. Visual clustering, chronology, and digital stemmatology</h3>

<p>Beyond single-character lookup, three views target deeper comparative research:</p>

<ul>
  <li>
    <strong>Forms clustering (<a href={localize('/forms')}><code>/forms</code></a>)</strong>: clusters 1.33M frequent glyphs into 12,817 visual groups so reviewers can inspect <em>jibo</em> distributions (such as the 44,415 instances of <code>の</code> split across <em>乃, 濃, 能, 農</em>) and verify whole clusters at once.
  </li>
</ul>

{@render figure(FIGURES.forms)}

<ul>
  <li>
    <strong>Chronology (<a href={localize('/chronology/U+9F8D')}><code>/chronology/U+9F8D</code></a>)</strong>: lays a character out on a century-by-century timeline (by edition date or composition date) with a histogram and style/production filters.
  </li>
</ul>

{@render figure(FIGURES.chronology)}

<ul>
  <li>
    <strong>Digital Stemmatology (<a href={localize('/stemma')}><code>/stemma</code></a>)</strong>: uses 607k dictionary crops across 10 multi-edition works to compute headword order inversions (<em>Leitfehler</em>), parsimony-informative splits, Neighbor-Joining trees, and distance matrices.
  </li>
</ul>

{@render figure(FIGURES.stemma)}

<p>
  Switching to the <strong>Cross-Book Phylogeny</strong> tab compares 22 classical dictionaries (53 editions) in one view—automatically recovering the <em>Jiyun</em>–<em>Leipian</em> pair, the <em>Zihui</em>–<em>Zhengzitong</em>–<em>Kangxi</em> lineage, and the Japanese classical dictionary cluster purely from headword data.
</p>

{@render figure(FIGURES.crossStemma)}

<h3>4. Quick review, roadmap, and open data</h3>

{@render figure(FIGURES.review)}

<p>
  Anyone can help verify cuts through <strong>Quick Review</strong> using keyboard shortcuts (<code>qwerty…</code>), with every saved decision credited under CC BY-SA 4.0 on the <a href={localize('/ranking')}>reviewer leaderboard</a>.
</p>

{@render figure(FIGURES.ranking)}

<p>
  On the <a href={localize('/roadmap')}>Roadmap</a>, readers can vote on queued editions or paste any library <strong>IIIF manifest URL</strong> to propose a new book directly.
</p>

{@render figure(FIGURES.roadmap)}

<p>
  Bulk releases—including the 3.95M-row Full Atlas Index (TSV.gz / Parquet) and image-bundled <code>Kanji / Han</code> and <code>Kana</code> subsets—are published on <a href={localize('/datasets')}><code>/datasets</code></a>, <strong>Hugging Face</strong>, and <strong>Kaggle</strong>, alongside an unauthenticated, CORS/ETag-enabled JSON API v1 (with OpenAPI 3.1 spec):
</p>

{@render figure(FIGURES.datasets)}

<pre class="blog-code"><code>from datasets import load_dataset
ds = load_dataset("mkpoli/glyph-atlas-kanji", split="train")</code></pre>

<pre class="blog-code"><code>curl -s https://glyphatlas.org/api/v1/characters/U+6F22</code></pre>

<h2 id="companion-tools">Companion open-source tools</h2>

<p>
  Building Glyph Atlas surfaced several recurring problems—entering unencoded characters, rendering them without missing-glyph tofu boxes, reading IDS from images, classifying styles, and cutting raw book scans—which spun off into standalone tools:
</p>

<ul>
  <li>
    <strong><a href="https://rare.glyphatlas.org/en" rel="noopener" target="_blank">Rare Character Compendium</a></strong> (<span lang="zh-Hant">珍字集覽</span>): an evidence wiki for unencoded characters, variants, misprints, and uncertain forms (7,768 records as of Dec 17, 2026), sharing accounts with Glyph Atlas so unusual crops can be documented directly as IRG evidence.
  </li>
</ul>

{@render figure(FIGURES.rare)}

<ul>
  <li>
    <strong><a href="https://ids.mkpo.li/" rel="noopener" target="_blank">IDS Workshop (<code>ids-input</code>)</a></strong>: an interactive Ideographic Description Sequence editor and component search engine indexing 103,828 CJK characters plus Chữ Nôm, Tangut, and Shuishu—also embedded inside Glyph Atlas.
  </li>
</ul>

{@render figure(FIGURES.ids)}

<ul>
  <li>
    <strong><a href="https://ids.mkpo.li/ocr/" rel="noopener" target="_blank">han2ids</a></strong> (<a href="https://github.com/mkpoli/han2ids" rel="noopener" target="_blank">GitHub</a>): an open vision model that reads an IDS directly from a glyph image, running via ONNX in the browser. On the public <a href="https://ids.mkpo.li/ocr/benchmark.html" rel="noopener" target="_blank">IDS OCR Leaderboard</a>, <code>han2ids v0.7</code> ranks #1 at 87.50% exact match across 477 test images (256 characters).
  </li>
</ul>

{@render figure(FIGURES.han2ids)}
{@render figure(FIGURES.han2idsBench)}

<ul>
  <li>
    <strong><a href="https://github.com/mkpoli/glyph-style" rel="noopener" target="_blank">glyph-style</a></strong>: a hierarchical CJK script/typeface classifier and book-disjoint benchmark (<code>glyph-style-bench-v2</code>, 13,365 crops across 570 book groups). Its open <code>v0.7.0</code> ONNX weights reach 90.3% test accuracy and power style filtering across 3.25M+ crops on Glyph Atlas.
  </li>
</ul>

{@render figure(FIGURES.glyphStyle)}

<ul>
  <li>
    <strong><a href="https://han.mkpo.li" rel="noopener" target="_blank">han-compose</a></strong>: synthesizes arbitrary IDS and IVD sequences on the fly across six styles (Sans, Serif, Woodblock, Fangsong, Regular/Kai, and Pen).
  </li>
</ul>

{@render figure(FIGURES.hanCompose)}

<ul>
  <li>
    <strong><a href="https://github.com/mkpoli/glyph-cutter" rel="noopener" target="_blank">glyph-cutter</a></strong>: packages the project’s trained detector, classifier, and square-box cutter into a standalone CLI—feed it a PDF or scanned leaves with no transcription required. Its dictionary-cutting model separates large headwords from double-column glosses across a full woodblock spread (642 boxes on one <em>Guangyun</em> leaf: 70 headwords and 572 gloss characters).
  </li>
</ul>

{@render figure(FIGURES.glyphCutter)}

<ul>
  <li>
    <strong>Historical script input tools</strong>: <a href="https://tangut.mkpo.li" rel="noopener" target="_blank">Tangut Input</a> (Cangjie, Four-corner, Draw, Parts, Fanqie, Rhyme Chart, and 7 reconstruction systems), <a href="https://khitan.mkpo.li" rel="noopener" target="_blank">Khitan Input</a>, and <a href="https://jurchen.mkpo.li" rel="noopener" target="_blank">Jurchen Input</a>.
  </li>
</ul>

{@render figure(FIGURES.tangut)}

<h2 id="live-conversation">Turning collation into a live conversation</h2>

<p>Just as central as the 4.37M crops is the real-time community feedback loop that keeps the site evolving.</p>

<p>
  The community runs on a self-hosted Matrix space (<code>#glyphatlas:glyphatlas.org</code>, with SSO web login at <a href="https://chat.glyphatlas.org" rel="noopener" target="_blank">chat.glyphatlas.org</a>), bridged to <strong>Discord, Telegram, IRC (Libera.Chat), and QQ</strong> so a message sent in any app reaches everyone. Rooms are organized by language (English, Chinese, Japanese, Korean, Vietnamese) and topic (Sinographs, Tangut, Jurchen, Khitan, Curiosities, Dev), with <code>ids-bot</code> rendering IDS strings into inline glyph cards on the fly.
</p>

{@render figure(FIGURES.contact)}

<p>
  Swimming through the rooms is <strong><code>@bigfatfish</code></strong>, a community bot wired to Unicode 18.0 data, BabelStone IDS, <code>han2ids</code> image recognition, the Rare Character Compendium, our philology library, and the GitHub tracker:
</p>

<ul>
  <li>
    <strong>Ask questions, read images, log evidence from chat.</strong> Drop a crop of an unfamiliar character and <code>@bigfatfish</code> helps read its structure, look up code points and variants, and—once verified—log it directly into the Rare Character Compendium with its image and source.
  </li>
  <li>
    <strong>Chat observations become tracked issues within minutes.</strong> On December 17, 2026, a user reported that moving a crop box on <code>鈭</code> didn’t refresh the preview thumbnail—seconds later <code>@bigfatfish</code> filed <a href="https://github.com/mkpoli/glyph-atlas/issues/2604" rel="noopener" target="_blank">Issue #2604</a> with the screenshot attached. In a parallel thread about cross-script assimilation of <code>0 / o / O / ㅇ / 〇</code>, the bot checked Unicode’s <code>confusables.txt</code> on the spot and appended the findings to <a href="https://github.com/mkpoli/glyph-atlas/issues/2602" rel="noopener" target="_blank">Issue #2602</a>. When a contributor dropped a University of Tokyo IIIF link for <em>Tingyunguan Tie</em>, it landed in the roadmap as <a href="https://github.com/mkpoli/glyph-atlas/pull/2373" rel="noopener" target="_blank">PR #2373</a> with full contributor attribution.
  </li>
  <li>
    <strong>Cross-language daily digests.</strong> Queued book requests enter the automated acquisition and cutting pipeline, small fixes deploy and report back to the same room, and every morning <code>@bigfatfish</code> posts multilingual digests in English, Japanese, Chinese, and Vietnamese so interesting discoveries in one language room surface across the whole community.
  </li>
</ul>

<p>Collation that once took years of correspondence now happens in hours, sometimes minutes.</p>

<h2 id="join-in">Join in or support the project</h2>

<p>
  Glyph Atlas is maintained independently with no institutional funding, and all data and code are free and open. If you work on—or simply enjoy—CJK palaeography, classical dictionaries, hentaigana, typography, Unicode, or historical OCR, drop by:
</p>

<ul>
  <li><strong>Main site</strong>: <a href={localize('/')}>glyphatlas.org</a></li>
  <li><strong>Rare Character Compendium</strong>: <a href="https://rare.glyphatlas.org/en" rel="noopener" target="_blank">rare.glyphatlas.org</a></li>
  <li><strong>IDS Workshop</strong>: <a href="https://ids.mkpo.li/" rel="noopener" target="_blank">ids.mkpo.li</a></li>
  <li><strong>GitHub</strong>: <a href="https://github.com/mkpoli/glyph-atlas" rel="noopener" target="_blank">github.com/mkpoli/glyph-atlas</a></li>
  <li>
    <strong>Community chat (bridged)</strong>:
    <a href="https://chat.glyphatlas.org/#/room/#glyphatlas:glyphatlas.org" rel="noopener" target="_blank">Matrix</a> ·
    <a href="https://discord.gg/DR25YeAYSg" rel="noopener" target="_blank">Discord</a> ·
    <a href="https://t.me/+Q4wiIzMijRwzOWE1" rel="noopener" target="_blank">Telegram</a> ·
    <a href="https://qm.qq.com/q/bKrGelyYIE" rel="noopener" target="_blank">QQ</a> ·
    <a href="https://web.libera.chat/#glyphatlas" rel="noopener" target="_blank">IRC (Libera.Chat)</a>
    (live previews at <a href={localize('/contact')}><code>/contact</code></a>)
  </li>
  <li><strong>Email</strong>: <a href="mailto:contact@glyphatlas.org"><code>contact@glyphatlas.org</code></a></li>
</ul>

<p>
  If Glyph Atlas is useful in your research, type design, or engineering work, reviewing a few crops, proposing a book via IIIF, or leaving a tip on <strong><a href="https://ko-fi.com/mkpoli" rel="noopener" target="_blank">Ko-fi</a></strong> (or <strong><a href="https://ofuse.me/mkpoli" rel="noopener" target="_blank">OFUSE</a></strong>) helps cover server costs and gives me time to keep building it.
</p>
