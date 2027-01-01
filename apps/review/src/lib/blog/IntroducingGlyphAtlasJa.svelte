<script>
  let { onZoom = () => {} } = $props()

  const FIGURES = {
  "fig_10_timeline_ja": {
    "src": "/blog/introducing-glyph-atlas/ja/10-timeline-ja.webp",
    "w": 2880,
    "h": 1800,
    "alt": "字形大図譜のタイムラインと公開回数の推移",
    "caption": "字形大図譜のタイムラインと公開回数の推移"
  },
  "fig_03_books_ja": {
    "src": "/blog/introducing-glyph-atlas/ja/03-books-ja.webp",
    "w": 2880,
    "h": 1800,
    "alt": "典籍一覧と古辞書・字書・韻書の多版本収録状況",
    "caption": "典籍一覧と古辞書・字書・韻書の多版本収録状況"
  },
  "fig_01_home_ja": {
    "src": "/blog/introducing-glyph-atlas/ja/01-home-ja.webp",
    "w": 3200,
    "h": 1880,
    "alt": "字形大図譜のトップ画面（日本語UI）",
    "caption": "字形大図譜のトップ画面（日本語UI）"
  },
  "fig_02_character_long_ja": {
    "src": "/blog/introducing-glyph-atlas/ja/02-character-long-ja.webp",
    "w": 2880,
    "h": 1800,
    "alt": "単字ページ「龍」：字種・構形・字体・関連字の一覧",
    "caption": "単字ページ「龍」：字種・構形・字体・関連字の一覧"
  },
  "fig_02b_character_long_crops_ja": {
    "src": "/blog/introducing-glyph-atlas/ja/02b-character-long-crops-ja.webp",
    "w": 2880,
    "h": 1800,
    "alt": "「龍」の実物切り出し一覧（時代・文献横断）",
    "caption": "「龍」の実物切り出し一覧（時代・文献横断）"
  },
  "fig_02c_character_shou_ja": {
    "src": "/blog/introducing-glyph-atlas/ja/02c-character-shou-ja.webp",
    "w": 2880,
    "h": 1800,
    "alt": "「壽」の時代・地域横断切り出し一覧",
    "caption": "「壽」の時代・地域横断切り出し一覧"
  },
  "fig_11_crop_edit_ja": {
    "src": "/blog/introducing-glyph-atlas/ja/11-crop-edit-ja.webp",
    "w": 2880,
    "h": 1800,
    "alt": "切り出し詳細・編集画面：沢存堂本『広韻』巻二下平声第4頁「龍」",
    "caption": "切り出し詳細・編集画面：沢存堂本『広韻』巻二下平声第4頁「龍」"
  },
  "fig_12_forms_ja": {
    "src": "/blog/introducing-glyph-atlas/ja/12-forms-ja.webp",
    "w": 2880,
    "h": 1800,
    "alt": "字体クラスタリング画面：「の」字族44,415字形の字母別分布とクラスタ一覧",
    "caption": "字体クラスタリング画面：「の」字族44,415字形の字母別分布とクラスタ一覧"
  },
  "fig_13_chronology_ja": {
    "src": "/blog/introducing-glyph-atlas/ja/13-chronology-ja.webp",
    "w": 2880,
    "h": 1800,
    "alt": "単字編年画面：「龍」の500年〜1939年における字形推移",
    "caption": "単字編年画面：「龍」の500年〜1939年における字形推移"
  },
  "fig_14_stemma_ja": {
    "src": "/blog/introducing-glyph-atlas/ja/14-stemma-ja.webp",
    "w": 2880,
    "h": 1800,
    "alt": "版本系譜画面：『広韻』7版本のNeighbor-Joining系統樹と距離行列",
    "caption": "版本系譜画面：『広韻』7版本のNeighbor-Joining系統樹と距離行列"
  },
  "fig_14b_cross_book_stemma_ja": {
    "src": "/blog/introducing-glyph-atlas/ja/14b-cross-book-stemma-ja.webp",
    "w": 2880,
    "h": 1800,
    "alt": "跨書字頭系譜：22部53版本の古典辞書間における語彙系統樹とネットワーク",
    "caption": "跨書字頭系譜：22部53版本の古典辞書間における語彙系統樹とネットワーク"
  },
  "fig_04_review_ja": {
    "src": "/blog/introducing-glyph-atlas/ja/04-review-ja.webp",
    "w": 2880,
    "h": 1800,
    "alt": "クイックレビュー画面：「贋」字の各版本切り出し確認",
    "caption": "クイックレビュー画面：「贋」字の各版本切り出し確認"
  },
  "fig_15_ranking_ja": {
    "src": "/blog/introducing-glyph-atlas/ja/15-ranking-ja.webp",
    "w": 2880,
    "h": 1800,
    "alt": "レビュー参加者ランキング画面",
    "caption": "レビュー参加者ランキング画面"
  },
  "fig_05_roadmap_ja": {
    "src": "/blog/introducing-glyph-atlas/ja/05-roadmap-ja.webp",
    "w": 2880,
    "h": 1800,
    "alt": "収録計画の概要：85所蔵機関・391典籍・617版本とIIIF提案フォーム",
    "caption": "収録計画の概要：85所蔵機関・391典籍・617版本とIIIF提案フォーム"
  },
  "fig_05b_roadmap_editions_ja": {
    "src": "/blog/introducing-glyph-atlas/ja/05b-roadmap-editions-ja.webp",
    "w": 2880,
    "h": 1800,
    "alt": "収録計画の書目詳細：古辞書や西夏文献『音同』など各版本の進捗",
    "caption": "収録計画の書目詳細：古辞書や西夏文献『音同』など各版本の進捗"
  },
  "fig_06_datasets_ja": {
    "src": "/blog/introducing-glyph-atlas/ja/06-datasets-ja.webp",
    "w": 2880,
    "h": 1800,
    "alt": "オープンデータ画面：公開API v1・全量インデックス・Hugging Face連携",
    "caption": "オープンデータ画面：公開API v1・全量インデックス・Hugging Face連携"
  },
  "fig_07_rare_ja": {
    "src": "/blog/introducing-glyph-atlas/ja/07-rare-ja.webp",
    "w": 2880,
    "h": 2800,
    "alt": "珍字集覧：7,768件の未収録字・異体字レコードと実物図証",
    "caption": "珍字集覧：7,768件の未収録字・異体字レコードと実物図証"
  },
  "fig_08_ids": {
    "src": "/blog/introducing-glyph-atlas/08-ids.webp",
    "w": 2560,
    "h": 1640,
    "alt": "IDS工坊：部品組み立てと構造検索インターフェース",
    "caption": "IDS工坊：部品組み立てと構造検索インターフェース"
  },
  "fig_08b_han2ids": {
    "src": "/blog/introducing-glyph-atlas/08b-han2ids.webp",
    "w": 2880,
    "h": 1800,
    "alt": "han2idsブラウザ推論：未学習の合成字「⿱雨龍」のリアルタイム認識",
    "caption": "han2idsブラウザ推論：未学習の合成字「⿱雨龍」のリアルタイム認識"
  },
  "fig_08c_han2ids_benchmark": {
    "src": "/blog/introducing-glyph-atlas/08c-han2ids-benchmark.webp",
    "w": 2880,
    "h": 1800,
    "alt": "han2ids公開ベンチマーク（IDS OCR Leaderboard）",
    "caption": "han2ids公開ベンチマーク（IDS OCR Leaderboard）"
  },
  "fig_08d_glyph_style": {
    "src": "/blog/introducing-glyph-atlas/08d-glyph-style.webp",
    "w": 1600,
    "h": 900,
    "alt": "glyph-style：CJK単字書体分類とオープンベンチマーク",
    "caption": "glyph-style：CJK単字書体分類とオープンベンチマーク"
  },
  "fig_08e_han_compose_6fonts_ja": {
    "src": "/blog/introducing-glyph-atlas/ja/08e-han-compose-6fonts-ja.webp",
    "w": 2186,
    "h": 1448,
    "alt": "han-compose：6書体リアルタイム組字合成の例（「⿵門身」「⿱宁字」「⿰亻哥」）",
    "caption": "han-compose：6書体リアルタイム組字合成の例（「⿵門身」「⿱宁字」「⿰亻哥」）"
  },
  "fig_08f_glyph_cutter_guangyun_ja": {
    "src": "/blog/introducing-glyph-atlas/ja/08f-glyph-cutter-guangyun-ja.webp",
    "w": 2880,
    "h": 1800,
    "alt": "glyph-cutterの辞書切り出し例：沢存堂本『広韻』見開きページで642枠を自動検出",
    "caption": "glyph-cutterの辞書切り出し例：沢存堂本『広韻』見開きページで642枠を自動検出"
  },
  "fig_08g_tangut_input": {
    "src": "/blog/introducing-glyph-atlas/08g-tangut-input.webp",
    "w": 2880,
    "h": 1800,
    "alt": "西夏文字入力（tangut.mkpo.li）：倉頡・四角号碼・手書き・部品・反切など多角検索画面",
    "caption": "西夏文字入力（tangut.mkpo.li）：倉頡・四角号碼・手書き・部品・反切など多角検索画面"
  },
  "fig_09_contact_ja": {
    "src": "/blog/introducing-glyph-atlas/ja/09-contact-ja.webp",
    "w": 2880,
    "h": 1800,
    "alt": "お問い合わせとコミュニティページ（日本語UI・チャットプレビュー付き）",
    "caption": "お問い合わせとコミュニティページ（日本語UI・チャットプレビュー付き）"
  }
}
</script>

{#snippet figure(fig)}
  <figure class="blog-figure">
    <button
      type="button"
      class="blog-figure-btn"
      onclick={() => onZoom(fig)}
      aria-label={fig.alt}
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

<blockquote class="blog-epigraph"><p>夫文字之盛，自生民以來，倉頡造字，四海異俗，各有其書。或圓或方，或繁或簡，非一人所生，亦非一邦之物也。其形萬變，其用殊異，因時易制，古今遞襲，更替不斷，正俗互引，紛然莫可殫紀，何其宏富焉！</p><p>欲格其實，窮其義，究其源，明其道者，必先遍覽其跡，博攷其體，參稽古今，互證異同，然後庶幾得察其幽微，尋其脈絡矣。今盍盡集天下萬世之所書，旁搜衆證，網羅古今，比勘校讎，以爲廣觀乎？</p><p>——《字形大圖譜之思想》</p><p>（読み下し）それ文字の盛んなる、生民より以來、倉頡字を造り、四海俗を異にし、おのおのその書あり。或いは圓、或いは方、或いは繁、或いは簡にして、一人の生ずる所にあらず、また一邦の物にもあらざるなり。その形は萬變し、その用は殊異にして、時に因りて制を易へ、古今遞ひに襲ぎ、更替して斷えず、正俗互ひに引き、紛然として殫く紀すべからず、何ぞそれ宏富なるや。</p><p>その實を格し、その義を窮め、その源を究め、その道を明らかにせんと欲する者は、必ずまづ遍くその跡を覽、博くその體を攷へ、古今を參稽し、異同を互證して、然る後に庶幾はくはその幽微を察し、その脈絡を尋ぬるを得ん。今なんぞ盡く天下萬世の書する所を集め、旁く衆證を搜り、古今を網羅し、比勘校讎して、以つて廣觀と爲さざらんや。</p></blockquote>
<p>https://x.com/mkpoli/status/2130578996866019580</p>
<p>先日、Xにてこのような投稿をしました。</p>
<blockquote class="blog-epigraph"><p>【字形大図譜 Glyph Atlas】</p><p>あらゆる時代、あらゆる形式の文字を一つづつ切り出し
漢字文化圏を中心に、数え切れない字の様相を“視る”</p><p>そんな夢のプロジェクトをいよいよ始動しました！✨
https://glyphatlas.org/</p></blockquote>
<p>思った以上に色々な方に反応をいただけたので、この機会に<strong><a href="https://glyphatlas.org/ja" rel="noopener" target="_blank">字形大図譜（Glyph Atlas）</a></strong>とは何なのか、なぜ作っているのか、今どのくらいまで進んでいるのか、そして一緒に動かしている周辺の道具やコミュニティのことをまとめておこうと思います。</p>
<p>簡単に言えば、漢字文化圏（日本・中国・朝鮮半島・ベトナム）の前近代の文献から文字を一字ずつ切り出し、元のページや年代・書体と合わせて閲覧・検索・校勘できるようにしたオープンな字形データセットです。漢字だけでなく、変体仮名（字母付き）、小篆、西夏文字、ハングル、ベトナムのチュノムなども同じ基盤に載せています。</p>
<h2 id="why-build">なぜ自分で作り始めたのか</h2>
<p>くずし字や古い字形を調べるためのデータベースは、既に素晴らしいものがいくつもあります。CODHの『日本古典籍くずし字データセット』、東京大学史料編纂所のくずし字データセット、『みんなで翻刻』及び国立国会図書館のOCR学習用データ、国立国語研究所の変体仮名字形データベース、京都大学系の『漢字規範史（HNG）』、海外でも中国古籍のMTHv2や韓国AI Hubの朝鮮漢字データセットなど、日頃から本当にお世話になっています。</p>
<p>しかし、文字学の考証や書体制作、OCRモデルの検証などで実際に使ってみると、どうしても痒いところに手が届かない場面が出てきます。</p>
<p>例えば、くずし字データセットの殆どは変体仮名をすべて現代仮名に統合しているため、「乃」由来なのか「能」や「農」由来なのかといった字母情報が失われています。漢字でも旧字体が新字体にまとめられていたり、Unicodeに収録されていない異体字や俗字が最初から除外されていたりすることが少なくありません。書道字典や集字アプリは名筆の法帖が中心になるため、江戸の版本や古辞書に出てくるありふれた通行体を探しにくく、元の本のどの丁のどの行から採られたのかまで遡れないことも多いです。</p>
<p>また、日本・中国・韓国・ベトナムのデジタルアーカイブはそれぞれ別の機関が運営しているため、『類聚名義抄』と『玉篇』、『広韻』と『大南国音字彙』の同じ字を並べて比べるだけでも結構な手間がかかります。ライセンスも研究用途限定や国内機関限定などが混在しており、そのまま学習データや辞典の用例として再利用しづらいのも課題でした。</p>
<p>そこで、「それなら自分が欲しい形のものを自分で作ろう」と思って始めたのが字形大図譜です。</p>
<h2 id="design-principles">設計の基本方針</h2>
<p>字形大図譜では、辞書の見出し語から出発するのではなく、<strong>実際の書物の紙面上の切り出しそのもの</strong>を基本単位にしています。各レコードには書誌、ページ番号、切り出し座標、刊行や書写の年代、材質、体裁などが紐づいているため、どの字形からも実際に書かれていた元ページへそのまま戻ることができます。</p>
<p>また、収集においては「怪しい切り出しも捨てずに残す」方針（寧濫毋缺）を採っています。Unicodeに符号化されているかどうか、正字か俗字か、自動認識のスコアが高いか低いかによってデータを落とすことはしません。未収録字はIDS（漢字構成記述文字列）で構造を記し、誤認識や枠ずれは削除ではなくタグとして記録します。機械が間違えるのは前提として、モデルが賢くなったら後から一括で再処理できるようにしておき、人間の目は本当に判断が必要な異体字や難読字に集中できるようにしています。</p>
<p>文字の整理は、<strong>字種（Grapheme）・構形（Structure）・字様（Form）・字形（Glyph）</strong>の4階層に分け、<strong>書体（Style）</strong>を独立した次元として持たせています（詳細なルールは「<a href="https://glyphatlas.org/ja/hierarchy" rel="noopener" target="_blank">字種方針と字形階層</a>」をご覧ください）。</p>
<ul><li><strong>字種（Grapheme）</strong>：書かれた対象となる音義のまとまり。同一字の異体字コードポイント、同音価の平仮名・片仮名・変体仮名、対応する小篆、サイト独自の手描き草書字様をここにまとめます。</li><li><strong>構形（Structure）</strong>：部品とその配置のみを表す正規化部品木。部品や構造が違えば別構形（部品が異なる異構字、峰と峯のように配置が異なる異写字）、筆画の書きぶりだけが異なる場合は同一構形（異写字）として扱います。</li><li><strong>字様（Form）</strong>：筆画の連断や部品の変体、プロポーション、草化の度合いまで区別する具体的なデザイン単位。区別できる最も広い粒度で、統合漢字・IVD異体字シーケンス・IDS・私用領域の手描き字様によって名付けます。</li><li><strong>字形（Glyph）</strong>：文献のあるページに一度だけ現れた生の墨跡そのもの。楷書・行書・草書・木版・明朝などの<strong>書体</strong>は、この切り出しや文献に付く独立した属性として記録しています。</li></ul>
<p>なお、本サイトで作成したレコード及び注釈はCC BY-SA 4.0、ソースコードはMITで公開しています。元画像と翻刻テキストの権利情報は切り出し1件ごとに記載しているため、用途に合うライセンス条件のものだけを選んで取り出すことができます。</p>
<h2 id="use-cases">こういう用途に使えると考えています</h2>
<p>紙面全体を一字単位の座標付きデータにしておくと、これまで殆ど手作業だった作業が大きく変わってきます。</p>
<p>特に大きいと感じているのが、<strong>古辞書や古典籍を「見出し字」だけでなく「本文・割注」まで含めて横断検索できるようになること</strong>です。これまで古い字書から目的の字を探すには、本をめくるか、せいぜいページ索引で該当の葉を開いてから目視で一行ずつ追うしかありませんでした。まして割注の中にどんな字が使われているかを調べるのは、最初から最後まで通読しない限りほぼ不可能です。座標付きのデータになれば、複数の版本や別の辞書をまたいで即座に該当箇所へ飛ぶことができますし、コーパス全体を俯瞰する定量的な分析（遠読）も行えます。実際、複数版本の『広韻』を切り出して並べただけでも、従来の電子テキストに残っていた誤記や脱漏がいくつも見つかりました。</p>
<p>また、細かい違いを潰さずに書き分けられる設計にしているため、以下のような研究や制作にもそのまま活かせます。</p>
<ul><li><strong>仮名や異体字の細かな変遷の検証</strong>：例えば「の」一つとっても、乃・濃・能・農という字母の違いや草化の段階まで分けて記録できるため、仮名発達史や漢字の省画・偏旁変体の推移を実例ベースで追うことができます。</li><li><strong>漢字圏を横断した文字の源流比較</strong>：日本の古辞書や仮名、中国の字書・韻書、朝鮮半島文献、ベトナムのチュノム、西夏文字を同じ画面に並べて比較できます。</li><li><strong>書体制作や歴史的復刻</strong>：名筆の数例だけでなく、特定の時代や版本群における実際の字形バランスや高頻度の異体字をまとまった件数で参照できます。</li><li><strong>Unicode／IRG提案の典拠と古籍OCR検証</strong>：未収録字は姉妹サイトの「珍字集覧」と連携して一次典拠付きで残すことができ、権利条件を絞った実データは単字OCRの学習や精度検証にもそのまま使えます。</li></ul>
<h2 id="current-numbers">98日間の歩みと現在の規模</h2>
{@render figure(FIGURES.fig_10_timeline_ja)}
<p>最初のコミットを書いたのは<strong>2026年9月11日</strong>です。最初は北海道関係の資料やCODH・みんなで翻刻の切り出しパイプラインからちまちま作り始め、<strong>10月19日</strong>に最初の公開版を出しました。その後、チャット連携、IDS工坊、西夏文字『音同』、ボット「大肥魚」、IIIFによる収録計画、古辞書の連続収録、版本系譜と機能が増えていき、12月9日のX告知を経て現在に至ります。</p>
<p><strong>2026年12月17日時点</strong>（開始98日目）で累計<strong>5,435コミット・182回公開</strong>となっており、主な統計は次の通りです。</p>
<div tabindex="0" role="region" aria-labelledby="blog-metrics-caption" class="blog-table-wrapper"><table class="blog-metrics-table" style='--label-2: "件数（2026-12-17）"; --label-3: "備考";'><caption id="blog-metrics-caption">字形大図譜の収録規模（2026年12月17日時点）</caption><thead><tr><th scope="col">項目</th><th scope="col" class="num">数値（2026年12月17日時点）</th><th scope="col">備考</th></tr></thead><tbody><tr><th scope="row">公開切り出し字形</th><td class="num"><strong>4,374,923件</strong></td><td>20,158ページ・2,809冊（典籍一覧では1,494部として集約）</td></tr><tr><th scope="row">収録字種（Graphemes）</th><td class="num"><strong>146,070字種</strong></td><td>86の文献ソース・コーパスを横断</td></tr><tr><th scope="row">漢字／かな</th><td class="num"><strong>314.5万／91.4万</strong></td><td>変体仮名と字母情報を含む</td></tr><tr><th scope="row">小篆／西夏文字／ハングル</th><td class="num"><strong>2.3万／9,959／1,776</strong></td><td>『説文解字』、西夏『音同』などを収録</td></tr><tr><th scope="row">人手による確認・判定</th><td class="num"><strong>38,943件</strong></td><td>確認・指摘済み30,525字形（76名の協力者）</td></tr><tr><th scope="row">収録計画</th><td class="num"><strong>617版本・391典籍</strong></td><td>85機関を横断（うちコミュニティ提案290件）</td></tr></tbody></table></div>
{@render figure(FIGURES.fig_03_books_ja)}
<p>最近は特に<strong>古辞書・字書・韻書</strong>の多版本収録に力を入れています。現時点で27部・1,134冊・36,269ページ・997,196枠を取り込んでおり、版本比較ができるように同じ書物を複数版本まとめて収録しています。『広韻』は8版本（352,465枠）、『集韻』は4版本（102,710枠）、『大広益会玉篇』は7版本（81,612枠）、『類篇』は6版本（72,778枠）、『改併五音集韻』は4版本（72,039枠）、『龍龕手鏡』は5版本（67,111枠）が入っており、日本の古辞書も『類聚名義抄』『篆隷万象名義』『新撰字鏡』を収録しています。西夏の『音同』やベトナムの『大南国音字彙』も同じ一覧に並んでいます。</p>
<h2 id="touring-the-site">主な機能と画面</h2>
<h3>1. 探索と集字（Let's 集字!）</h3>
{@render figure(FIGURES.fig_01_home_ja)}
<p><a href="https://glyphatlas.org/ja" rel="noopener" target="_blank">glyphatlas.org/ja</a>を開くと、文献・文字種・書体・頻出字種や二字組／三字組からそのまま探索できます。元画像と白黒二値化の切り替えや、コラージュ／グリッド表示の切り替えができ、絞り込んだ字形一覧をそのまま「画像として保存」することも可能です。</p>
{@render figure(FIGURES.fig_02_character_long_ja)}
<p>例えば「<a href="https://glyphatlas.org/ja/character/U+9F8D" rel="noopener" target="_blank">龍</a>」を開くと、上部に字種メンバー（<code>龍竜龙</code>）、IDSによる構形グループ、字体ごとの出現数、関連する異体字や通仮字がまとまっています。下にスクロールすると、『類聚名義抄』『兼方本日本書紀』『徒然草』『雨月物語』『大南国史演歌』『大応国師語録』といった古籍の実物切り出しを書体別・年代別に並べることができます。</p>
{@render figure(FIGURES.fig_02b_character_long_crops_ja)}
<p>同様に「<a href="https://glyphatlas.org/ja/character/U+58FD" rel="noopener" target="_blank">壽</a>」では、460〜640年の『大品経』や675年の敦煌写本『妙法蓮華経』から、『兼方本日本書紀』『中原音韻韻譜』『字彙』『群書治要』『資治通鑑』、ベトナムの『大南国史演歌』までを一画面で見渡せます。</p>
{@render figure(FIGURES.fig_02c_character_shou_ja)}
<h3>2. 切り出し詳細と元ページ文脈の校勘</h3>
{@render figure(FIGURES.fig_11_crop_edit_ja)}
<p>どの字形をクリックしても、元ページの周囲の行といっしょに切り出し枠を見られる詳細画面へ進めます。下部に同じ行の前後の文字が並んでいるため文脈がすぐわかりますし、右側では字種・読み・構形・字体の選択、<code>+IDS</code>による未収録字の記述、虫損の記録、出典とライセンスの確認までまとめて行えます。</p>
<h3>3. 字体クラスタリング・編年推移・版本系譜</h3>
<p>単字検索に加えて、研究向けのビューも三つ作りました。</p>
<p><strong>字体クラスタリング（<a href="https://glyphatlas.org/ja/forms" rel="noopener" target="_blank">Forms</a>）</strong>では、133万件超の頻出字形を視覚的な類似度で12,817クラスタに分けています。「の」の字族44,415字形で乃・濃・能・農がそれぞれどのくらいの割合を占めているか、典型的な崩しと崩れの強い例がどう分かれるかを見ながら、クラスタ単位で一括確認できます。</p>
{@render figure(FIGURES.fig_12_forms_ja)}
<p><strong>単字編年（<a href="https://glyphatlas.org/ja/chronology/U+9F8D" rel="noopener" target="_blank">Chronology</a>）</strong>は、写本・刊本の年代または本文成立年代に沿って字形を時間軸に並べる画面です。年代ヒストグラムや書体フィルタと組み合わせることで、500年から20世紀にかけて字の姿がどう変わっていったかを追えます。</p>
{@render figure(FIGURES.fig_13_chronology_ja)}
<p><strong>版本系譜（<a href="https://glyphatlas.org/ja/stemma" rel="noopener" target="_blank">Stemma</a>）</strong>では、60.7万件の字書・韻書切り出しから『広韻』『大広益会玉篇』『類篇』『龍龕手鏡』『集韻』『康熙字典』など10部の多版本典籍について見出し字の順序逆転（Leitfehler）や分岐を計算し、系統樹と距離行列を描画しています。</p>
{@render figure(FIGURES.fig_14_stemma_ja)}
<p>更に「跨書系譜」タブへ切り替えると、22部・53版本の古典辞書どうしの見出し字の重なりから、辞書間の継承・引用ネットワークを可視化できます。『集韻』と『類篇』の近さや、『字彙』→『正字通』→『康熙字典』の系譜、日本古辞書のまとまりが切り出しデータからそのまま再現されていて面白いです。</p>
{@render figure(FIGURES.fig_14b_cross_book_stemma_ja)}
<h3>4. クイックレビューとランキング</h3>
{@render figure(FIGURES.fig_04_review_ja)}
<p>右上の「クイックレビュー」からは、誤認識や枠ずれのチェックに参加できます。同じ字の切り出しが並んでいるので、キーボードの<code>qwerty...</code>で問題のある枠だけを選んでEnterを押せば保存されます。保存された判定はCC BY-SA 4.0で公開され、履歴と<a href="https://glyphatlas.org/ja/ranking" rel="noopener" target="_blank">レビュー参加者ランキング</a>にクレジットが残ります。</p>
{@render figure(FIGURES.fig_15_ranking_ja)}
<h3>5. 収録計画とIIIFからのリクエスト</h3>
{@render figure(FIGURES.fig_05_roadmap_ja)}
<p>まだ収録されていない古籍を入れたい場合は、<a href="https://glyphatlas.org/ja/roadmap" rel="noopener" target="_blank">収録計画</a>から候補版本に投票できるほか、国立国会図書館や各大学図書館の<strong>IIIFマニフェストURL</strong>を貼って新規提案することもできます。経・史・子・集の四部分類で85機関・617版本が整理されており、提案者の名前もそのまま表示されます。</p>
{@render figure(FIGURES.fig_05b_roadmap_editions_ja)}
<h3>6. オープンデータと公開API</h3>
{@render figure(FIGURES.fig_06_datasets_ja)}
<p><a href="https://glyphatlas.org/ja/datasets" rel="noopener" target="_blank">オープンデータ</a>では全量インデックス（TSV.gz／Parquet）を配布しているほか、<code>Kanji / Han</code>と<code>Kana</code>の画像付きデータセットを<strong>Hugging Face</strong>と<strong>Kaggle</strong>にも公開しています。Pythonから1行で読み込めます。</p>
<pre class="blog-code"><code>from datasets import load_dataset
ds = load_dataset("mkpoli/glyph-atlas-kanji", split="train")</code></pre>
<p>認証不要・CORS/ETag対応の公開JSON API v1（OpenAPI 3.1仕様付き）も稼働しているため、辞書サイトのホバーカードや手元のスクリプトから単字サンプルを引くこともできます。</p>
<pre class="blog-code"><code>curl -s https://glyphatlas.org/api/v1/characters/U+6F22</code></pre>
<h2 id="companion-tools">周辺で作っている関連ツール</h2>
<p>字形大図譜を整備する過程で、「Unicodeにない字をどう入力するか」「ブラウザの豆腐表示をどうするか」「画像からIDSを逆引きしたい」「古籍PDFから自動で字を切り出したい」といった課題が出てきたため、いくつかの関連ツールもオープンソースで公開しています。</p>
<p><strong><a href="https://rare.glyphatlas.org/ja" rel="noopener" target="_blank">珍字集覧（Rare Character Compendium）</a></strong>は、Unicode未収録字・異体字・誤刻の証拠を集めるウィキです。2026年12月17日時点で<strong>7,768件</strong>（既符号化703件、既符号化字の異体1,544件、拡張K予定11件など）が登録されています。字形大図譜とアカウントが共通なので、閲覧中に見つけた珍しい字をそのまま図証付きで登録できます。</p>
{@render figure(FIGURES.fig_07_rare_ja)}
<p><strong><a href="https://ids.mkpo.li/" rel="noopener" target="_blank">IDS工坊（IDS Workshop / ids-input）</a></strong>は、103,828字のCJK漢字に加えてチュノム・西夏文字・水書も扱えるIDSエディタ兼部品検索ツールです。字形大図譜の検索窓やレビュー画面にもコンポーネントとして直接組み込んでいます。</p>
{@render figure(FIGURES.fig_08_ids)}
<p><strong><a href="https://ids.mkpo.li/ocr/" rel="noopener" target="_blank">han2ids</a></strong>（<a href="https://github.com/mkpoli/han2ids" rel="noopener" target="_blank">GitHub</a>）は、字形画像からIDSを直接読み取る視覚モデルです。ブラウザ上でONNX推論がそのまま動くため、辞書に載っていない合成字や古籍の異体字を投げると構造式を返してくれます。<a href="https://ids.mkpo.li/ocr/benchmark.html" rel="noopener" target="_blank">IDS OCR Leaderboard</a>では、<code>han2ids v0.7</code>が477画像・256字種のベンチマークで87.50%の完全一致を記録しています。</p>
{@render figure(FIGURES.fig_08b_han2ids)}
{@render figure(FIGURES.fig_08c_han2ids_benchmark)}
<p><strong><a href="https://github.com/mkpoli/glyph-style" rel="noopener" target="_blank">glyph-style</a></strong>は、単字切り出しから書体（篆書・隷書・楷書・行書・草書・仿宋・明朝・ゴシック）を分類するモデルとベンチマーク（<code>glyph-style-bench-v2</code>：13,365画像、書目グループ分離）です。<code>v0.7.0</code>のONNX重みはテストセットで90.3%の正答率を出し、字形大図譜の325万件超の書体フィルタを動かしています。</p>
{@render figure(FIGURES.fig_08d_glyph_style)}
<p><strong><a href="https://han.mkpo.li" rel="noopener" target="_blank">han-compose（漢字組字器）</a></strong>は、IDSやIVD異体字シーケンスからゴシック・明朝・木版・仿宋・楷書・ペン楷書の6書体でリアルタイムに字を合成するエンジンです。</p>
{@render figure(FIGURES.fig_08e_han_compose_6fonts_ja)}
<p><strong><a href="https://github.com/mkpoli/glyph-cutter" rel="noopener" target="_blank">glyph-cutter</a></strong>は、字形大図譜で学習した検出・分類・切り出しモデルを単体のCLIにまとめたツールです。翻刻なしのPDFや書影から正方形の単字画像とマニフェストを切り出せます。字書・韻書向けのモデルでは、下の沢存堂本『広韻』見開きページのように、見出し字70枠と割注572枠の計642枠を一括で切り分けられます。</p>
{@render figure(FIGURES.fig_08f_glyph_cutter_guangyun_ja)}
<p>このほか、部品・画数・反切・再構音などから引ける<a href="https://tangut.mkpo.li" rel="noopener" target="_blank">西夏文字入力（tangut.mkpo.li）</a>、<a href="https://khitan.mkpo.li" rel="noopener" target="_blank">契丹文字入力（khitan.mkpo.li）</a>、<a href="https://jurchen.mkpo.li" rel="noopener" target="_blank">女真文字入力（jurchen.mkpo.li）</a>も公開しています。</p>
{@render figure(FIGURES.fig_08g_tangut_input)}
<h2 id="live-conversation">「大肥魚」とリアルタイムのコミュニティ運用</h2>
<p>ちなみに、436万件の切り出しデータ以上に大切にしているのが、コミュニティでの雑談や指摘がそのままサイトへ反映されるリアルタイムの運用体制です。</p>
<p>チャットは自前のMatrixサーバ（<code>#glyphatlas:glyphatlas.org</code>、Web版<a href="https://chat.glyphatlas.org" rel="noopener" target="_blank">chat.glyphatlas.org</a>は字形大図譜のアカウントでそのままログイン可能）を軸に、<strong>Discord・Telegram・IRC（Libera.Chat）・QQ</strong>をすべてブリッジで繋いでいます。普段使っているアプリから話しかけても全プラットフォームへ同期されますし、日本語・中国語・韓国語・ベトナム語・英語の各部屋と、漢字・西夏・女真・契丹・奇字・開発などのテーマ別ルームを用意しています。チャットに流れたIDSを即座に字形カード画像へ変換してくれる<code>ids-bot</code>も常駐しています。</p>
{@render figure(FIGURES.fig_09_contact_ja)}
<p>そして各ルームを泳いでいるマスコット兼アシスタントが**大肥魚（<code>@bigfatfish</code>）**です。Unicode 18.0データやBabelStone IDS、<code>han2ids</code>画像認識、珍字集覧、文献学書庫、GitHubリポジトリと直結しており、日々こんなやり取りが回っています。</p>
<ul><li><strong>チャットで調べる・珍字集覧へ残す</strong>：古籍で見つけた不思議な字の画像を貼ると、大肥魚が構造の読み取りやコードポイントの確認を手伝ってくれます。根拠がそろった未収録字は、チャットからそのまま画像・出典付きで「珍字集覧」へ登録できます。日本語ルームでも、Xで話題になった「『廉』を『广』と書いた省画例」（<a href="https://x.com/jumanjikyo/status/2132073809520050556" rel="noopener" target="_blank">竹澤雅文さんの投稿</a>）のような発見が日々共有されています。</li><li><strong>会話の中の気づきが数分でIssueになる</strong>：2026年12月17日の中国語ルームでは、枠を移動保存したあとのプレビュー更新漏れを報告した数秒後に大肥魚がスクリーンショット付きで<a href="https://github.com/mkpoli/glyph-atlas/issues/2604" rel="noopener" target="_blank">Issue #2604</a>を起票しました。別のやり取りでは、<code>0・o・O・ㅇ・〇</code>の跨文字楷化をめぐる議論を受けて大肥魚がその場でUnicodeの<code>confusables.txt</code>を照合し、<a href="https://github.com/mkpoli/glyph-atlas/issues/2602" rel="noopener" target="_blank">Issue #2602</a>へ追記しています。東京大学総合図書館蔵『停雲館帖』第3冊のIIIFリンクが貼られたときも、そのまま収録計画の<a href="https://github.com/mkpoli/glyph-atlas/pull/2373" rel="noopener" target="_blank">PR #2373</a>として貢献者クレジット付きで取り込まれました。</li><li><strong>多言語ダイジェストで別ルームの発見も届く</strong>：起票された古籍リクエストは裏側の自動取得・切り出しキューへ回り、小さな不具合修正も確認後にすぐ本番へ反映されて同じルームに完了報告が返ります。毎朝、大肥魚が日本語・中国語・英語・ベトナム語などで各部屋のトピックと当日の更新をまとめたダイジェストを流しているため、他の言語の部屋で見つかった面白い異体字や版本の話も自然と目に入ってきます。</li></ul>
<p>かつて書簡の往復で何年もかかっていた字書の校勘や補遺が、チャットでの雑談から数時間、ときには数分でサイトに反映されていくのは、作っている側としてもかなり面白い体験です。</p>
<h2 id="join-in">参加とご支援について</h2>
<p>字形大図譜は、特に研究費や組織の後ろ盾があるわけではなく、個人でサーバ代を出しながらちまちま開発・運営しているオープンプロジェクトです。データもコードもすべて無料で公開しています。くずし字、古辞書、変体仮名、異体字、書体制作、OCRのどれか一つでもご興味がお有りでしたら、ぜひ気軽に覗いてみてください。</p>
<ul><li><strong>字形大図譜</strong>：https://glyphatlas.org/ja</li><li><strong>珍字集覧</strong>：https://rare.glyphatlas.org/ja</li><li><strong>IDS工坊</strong>：https://ids.mkpo.li/</li><li><strong>GitHub</strong>：https://github.com/mkpoli/glyph-atlas</li><li><strong>コミュニティチャット</strong>：<a href="https://chat.glyphatlas.org/#/room/#glyphatlas:glyphatlas.org" rel="noopener" target="_blank">Matrix（chat.glyphatlas.org）</a> ／ <a href="https://discord.gg/DR25YeAYSg" rel="noopener" target="_blank">Discord</a> ／ <a href="https://t.me/+Q4wiIzMijRwzOWE1" rel="noopener" target="_blank">Telegram</a> ／ <a href="https://qm.qq.com/q/bKrGelyYIE" rel="noopener" target="_blank">QQ</a> ／ <a href="https://web.libera.chat/#glyphatlas" rel="noopener" target="_blank">IRC（Libera.Chat）</a>（<a href="https://glyphatlas.org/ja/contact" rel="noopener" target="_blank">コミュニティページ</a>から中の様子も覗けます）</li><li><strong>関連コミュニティ</strong>：Discord「<a href="https://discord.gg/PMMRZ7Dw8D" rel="noopener" target="_blank">漢字泉 #集字厨ノ天下</a>」（日本語）、Telegram「<a href="https://t.me/+OH7sJST3huo1ODll" rel="noopener" target="_blank">互助認字</a>」（中国語）</li><li><strong>メール</strong>：<code>contact@glyphatlas.org</code></li></ul>
<p>もし研究や制作、開発の役に立ちましたら、サイトで数文字だけクイックレビューしてくださったり、入れてほしい古籍のIIIFを提案してくださるととても助かります。また、<strong><a href="https://ofuse.me/mkpoli" rel="noopener" target="_blank">OFUSE</a></strong>や<strong><a href="https://ko-fi.com/mkpoli" rel="noopener" target="_blank">Ko-fi</a></strong>からコーヒー一杯分の応援をいただけると、サーバ維持と今後の開発の大きな励みになります。</p>
<h3>参考リンク</h3>
<ul><li><a href="https://github.com/mkpoli/glyph-atlas" rel="noopener" target="_blank">字形大図譜（Glyph Atlas）GitHubリポジトリ</a></li><li><a href="https://x.com/mkpoli/status/2130578996866019580" rel="noopener" target="_blank">Xでの始動告知（2026年12月9日）</a></li><li><a href="https://github.com/mkpoli/glyph-atlas/blob/main/docs/api.md" rel="noopener" target="_blank">Glyph Atlas 公開API v1 ドキュメント</a></li><li><a href="https://rare.glyphatlas.org/ja" rel="noopener" target="_blank">珍字集覧（Rare Character Compendium）</a></li><li><a href="https://ids.mkpo.li/" rel="noopener" target="_blank">IDS工坊（IDS Workshop）</a></li><li><a href="https://github.com/mkpoli/han2ids" rel="noopener" target="_blank">han2ids</a> ／ <a href="https://ids.mkpo.li/ocr/benchmark.html" rel="noopener" target="_blank">IDS OCR Leaderboard</a></li><li><a href="https://github.com/mkpoli/glyph-style" rel="noopener" target="_blank">glyph-style</a></li><li><a href="https://github.com/mkpoli/glyph-cutter" rel="noopener" target="_blank">glyph-cutter</a></li></ul>
