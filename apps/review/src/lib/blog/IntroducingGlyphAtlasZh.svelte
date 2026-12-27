<script>
  let { onZoom = () => {} } = $props()

  const FIGURES = {
  "fig_10_timeline": {
    "src": "/blog/introducing-glyph-atlas/zh/10-timeline.webp",
    "w": 2560,
    "h": 1640,
    "alt": "字形大图谱时间线与增长曲线",
    "caption": "字形大图谱时间线与增长曲线"
  },
  "fig_03_books": {
    "src": "/blog/introducing-glyph-atlas/zh/03-books.webp",
    "w": 2560,
    "h": 1640,
    "alt": "书籍页面与小学类字书韵书多版本汇总",
    "caption": "书籍页面与小学类字书韵书多版本汇总"
  },
  "fig_01_cover": {
    "src": "/blog/introducing-glyph-atlas/zh/01-cover.webp",
    "w": 2000,
    "h": 1105,
    "alt": "字形大图谱首页探索界面：436.8万裁切按文献、文字与书体浏览",
    "caption": "字形大图谱首页探索界面：436.8万裁切按文献、文字与书体浏览"
  },
  "fig_02_character_long": {
    "src": "/blog/introducing-glyph-atlas/zh/02-character-long.webp",
    "w": 2560,
    "h": 1640,
    "alt": "单字详情页：「龍」的字种、构形、字样与相关字",
    "caption": "单字详情页：「龍」的字种、构形、字样与相关字"
  },
  "fig_02b_character_long_crops": {
    "src": "/blog/introducing-glyph-atlas/zh/02b-character-long-crops.webp",
    "w": 2560,
    "h": 1640,
    "alt": "单字实拍裁切：「龍」字跨时代、跨文献字形并置",
    "caption": "单字实拍裁切：「龍」字跨时代、跨文献字形并置"
  },
  "fig_02d_character_by_books": {
    "src": "/blog/introducing-glyph-atlas/zh/02d-character-by-books.webp",
    "w": 2880,
    "h": 1800,
    "alt": "按书籍分组与由古至今排序：以「龍」字为例的筛选与跨书对照视图",
    "caption": "按书籍分组与由古至今排序：以「龍」字为例的筛选与跨书对照视图"
  },
  "fig_02c_character_shou": {
    "src": "/blog/introducing-glyph-atlas/zh/02c-character-shou.webp",
    "w": 2880,
    "h": 1800,
    "alt": "单字实拍裁切：「壽」字跨时代多文献字形并置",
    "caption": "单字实拍裁切：「壽」字跨时代多文献字形并置"
  },
  "fig_11_crop_edit": {
    "src": "/blog/introducing-glyph-atlas/zh/11-crop-edit.webp",
    "w": 2880,
    "h": 1800,
    "alt": "裁切详情与编辑页：泽存堂本《广韵》卷二下平声第4页「龍」字",
    "caption": "裁切详情与编辑页：泽存堂本《广韵》卷二下平声第4页「龍」字"
  },
  "fig_12_forms": {
    "src": "/blog/introducing-glyph-atlas/zh/12-forms.webp",
    "w": 2880,
    "h": 1800,
    "alt": "字样聚类页：「の」字族44,415个字形按字母与视觉聚类分布",
    "caption": "字样聚类页：「の」字族44,415个字形按字母与视觉聚类分布"
  },
  "fig_13_chronology": {
    "src": "/blog/introducing-glyph-atlas/zh/13-chronology.webp",
    "w": 2880,
    "h": 1800,
    "alt": "单字编年页：「龍」字公元500—1939年字形演变时间轴",
    "caption": "单字编年页：「龍」字公元500—1939年字形演变时间轴"
  },
  "fig_14_stemma": {
    "src": "/blog/introducing-glyph-atlas/zh/14-stemma.webp",
    "w": 2880,
    "h": 1800,
    "alt": "版本系谱页：《广韵》7个版本的Neighbor-Joining系统树、距离矩阵与关键版本差异",
    "caption": "版本系谱页：《广韵》7个版本的Neighbor-Joining系统树、距离矩阵与关键版本差异"
  },
  "fig_14b_cross_book_stemma": {
    "src": "/blog/introducing-glyph-atlas/zh/14b-cross-book-stemma.webp",
    "w": 2880,
    "h": 1840,
    "alt": "跨书系谱（辞书引证关系图）：22部古典辞书、53个版本之间的收字与渊源关系",
    "caption": "跨书系谱（辞书引证关系图）：22部古典辞书、53个版本之间的收字与渊源关系"
  },
  "fig_04_review": {
    "src": "/blog/introducing-glyph-atlas/zh/04-review.webp",
    "w": 2560,
    "h": 1640,
    "alt": "快速审阅界面：「赝」字各版本裁切核对",
    "caption": "快速审阅界面：「赝」字各版本裁切核对"
  },
  "fig_15_ranking": {
    "src": "/blog/introducing-glyph-atlas/zh/15-ranking.webp",
    "w": 2880,
    "h": 1800,
    "alt": "审阅者排行页：社区贡献者的审阅次数、字样判定与成就徽章",
    "caption": "审阅者排行页：社区贡献者的审阅次数、字样判定与成就徽章"
  },
  "fig_05_roadmap": {
    "src": "/blog/introducing-glyph-atlas/zh/05-roadmap.webp",
    "w": 2560,
    "h": 1640,
    "alt": "收录计划总览：85家典藏机构、391部典籍、617个版本及IIIF提议入口",
    "caption": "收录计划总览：85家典藏机构、391部典籍、617个版本及IIIF提议入口"
  },
  "fig_05b_roadmap_editions": {
    "src": "/blog/introducing-glyph-atlas/zh/05b-roadmap-editions.webp",
    "w": 2880,
    "h": 1800,
    "alt": "收录计划书目详情：同一典籍并列多个善本与馆藏来源",
    "caption": "收录计划书目详情：同一典籍并列多个善本与馆藏来源"
  },
  "fig_05c_roadmap_votes": {
    "src": "/blog/introducing-glyph-atlas/zh/05c-roadmap-votes.webp",
    "w": 2880,
    "h": 1800,
    "alt": "收录计划按票数排序：社区投票与用户提议的典籍列表",
    "caption": "收录计划按票数排序：社区投票与用户提议的典籍列表"
  },
  "fig_06_datasets": {
    "src": "/blog/introducing-glyph-atlas/zh/06-datasets.webp",
    "w": 2560,
    "h": 1640,
    "alt": "开放数据页面：公开API、全量索引与Hugging Face数据集",
    "caption": "开放数据页面：公开API、全量索引与Hugging Face数据集"
  },
  "fig_07_rare": {
    "src": "/blog/introducing-glyph-atlas/zh/07-rare.webp",
    "w": 2880,
    "h": 2800,
    "alt": "珍字集览：7,370条未编码字与异体字书证记录及实拍图证",
    "caption": "珍字集览：7,370条未编码字与异体字书证记录及实拍图证"
  },
  "fig_08_ids": {
    "src": "/blog/introducing-glyph-atlas/08-ids.webp",
    "w": 2560,
    "h": 1640,
    "alt": "IDS工坊：交互式部件拼字与结构检索",
    "caption": "IDS工坊：交互式部件拼字与结构检索"
  },
  "fig_08b_han2ids": {
    "src": "/blog/introducing-glyph-atlas/08b-han2ids.webp",
    "w": 2880,
    "h": 1800,
    "alt": "han2ids浏览器端实时识别：以未见新字「⿱雨龍」为例",
    "caption": "han2ids浏览器端实时识别：以未见新字「⿱雨龍」为例"
  },
  "fig_08c_han2ids_benchmark": {
    "src": "/blog/introducing-glyph-atlas/08c-han2ids-benchmark.webp",
    "w": 2880,
    "h": 1800,
    "alt": "han2ids公开评测榜（IDS OCR Leaderboard）",
    "caption": "han2ids公开评测榜（IDS OCR Leaderboard）"
  },
  "fig_08d_glyph_style": {
    "src": "/blog/introducing-glyph-atlas/08d-glyph-style.webp",
    "w": 1600,
    "h": 900,
    "alt": "glyph-style：CJK单字书体分类与开源基准（Glyph Style Bench）",
    "caption": "glyph-style：CJK单字书体分类与开源基准（Glyph Style Bench）"
  },
  "fig_08e_han_compose_6fonts": {
    "src": "/blog/introducing-glyph-atlas/zh/08e-han-compose-6fonts.webp",
    "w": 2186,
    "h": 1448,
    "alt": "汉字组字器（han-compose）：「⿵門身」「⿱宁字」与未编码字「⿰亻哥」六种字体实时合成对比",
    "caption": "汉字组字器（han-compose）：「⿵門身」「⿱宁字」与未编码字「⿰亻哥」六种字体实时合成对比"
  },
  "fig_08f_glyph_cutter_guangyun": {
    "src": "/blog/introducing-glyph-atlas/zh/08f-glyph-cutter-guangyun.webp",
    "w": 2880,
    "h": 1800,
    "alt": "glyph-cutter字典切字器实拍：泽存堂本《广韵》完整对开页自动区分70个字头与572个注文单字",
    "caption": "glyph-cutter字典切字器实拍：泽存堂本《广韵》完整对开页自动区分70个字头与572个注文单字"
  },
  "fig_08g_tangut_input": {
    "src": "/blog/introducing-glyph-atlas/08g-tangut-input.webp",
    "w": 2880,
    "h": 1800,
    "alt": "西夏文输入法（tangut.mkpo.li）：部件与笔画检索、音义对照界面",
    "caption": "西夏文输入法（tangut.mkpo.li）：部件与笔画检索、音义对照界面"
  },
  "fig_09_contact": {
    "src": "/blog/introducing-glyph-atlas/zh/09-contact.webp",
    "w": 2560,
    "h": 1640,
    "alt": "联系与社区页面及中文频道大肥鱼实时对话预览",
    "caption": "联系与社区页面及中文频道大肥鱼实时对话预览"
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

<blockquote class="blog-epigraph"><p>夫文字之盛，自生民以來，倉頡造字，四海異俗，各有其書。或圓或方，或繁或簡，非一人所生，亦非一邦之物也。其形萬變，其用殊異，因時易制，古今遞襲，更替不斷，正俗互引，紛然莫可殫紀，何其宏富焉！</p><p>欲格其實，窮其義，究其源，明其道者，必先遍覽其跡，博攷其體，參稽古今，互證異同，然後庶幾得察其幽微，尋其脈絡矣。今盍盡集天下萬世之所書，旁搜衆證，網羅古今，比勘校讎，以爲廣觀乎？</p><p>——《字形大圖譜之思想》</p></blockquote>
<p><strong><a href="https://glyphatlas.org" rel="noopener" target="_blank">字形大图谱（Glyph Atlas）</a></strong>是一个面向汉字文化圈前近代文献的开放字形数据集与在线浏览、校勘平台。它把各个时代、各种形式的古籍文字逐个裁切出来，覆盖中国、日本、朝鲜半岛与越南的汉字、假名（含变体假名）、小篆、西夏文、谚文、喃字等文字。</p>
<p>本文介绍一下这个项目为什么值得做、目前已经做到什么规模、怎么上手使用、它背后的实时社区校勘工作流，以及围绕它生长出的一系列关联工具。</p>
<h2 id="why-build">一、为什么还要做一个「字形大图谱」？</h2>
<p>查历史字形，市面上其实早有不少好工具和数据库：书法集字有「以观书法」和各类电子书法字典，学术研究有「汉字规范史（HNG）」数据库、日本国语研的变体假名字形数据库，面向OCR与数字人文的则有日本CODH的《日本古典籍くずし字データセット》、东京大学史料编纂所草书数据集、中文古籍的MTHv2，以及韩国AI Hub的朝鲜汉字库等。</p>
<p>但实际做文字学考证、字体参考或模型训练时，这些库各自都有用起来不顺手的地方。「以观书法」这类书法工具偏重名家碑帖和审美范字，较少收录普通刻本、写本和传统字书里的通行写法，也常缺少原页上下文和精确页码，不太好拿来做版本溯源；「汉字规范史」考订很细，但覆盖范围偏重特定时期的写本，体量有限，难以直接扩展或批量下载；至于CODH、MTHv2、AI Hub这类大规模数据集，有的为了省事把变体假名全部折成现代假名（丢掉了字母信息）、把旧字并入常用新字，有的直接跳过Unicode未收录的生僻字，有的缺少年代、材质与版本元数据，还有的在许可协议上限制仅限非商用科研或仅限特定国家机构访问，中日韩越的数据更是各自为政。</p>
<p>字形大图谱就是冲着这几个空档去的。它的做法很直接：从古籍书页本身出发，把每一条裁切连同书目、页码、页面坐标框、成书或刊印年代、材质与体裁一起记下来，保证每个字都能回溯到原书那一页。采集时坚持「宁滥毋缺」，不管Unicode收没收、字形正不正、模型识别置信度高不高，裁切一律保留，未编码字通过IDS（表意文字描述序列）记录构形并沉淀书证。</p>
<p>数据结构上，全站自上而下采用<strong>字种—构形—字样—字形</strong>四层体系，并将<strong>书体</strong>作为独立维度记录（详见站内「<a href="https://glyphatlas.org/zh-Hans/hierarchy" rel="noopener" target="_blank">字种方针与字形层级说明</a>」）：</p>
<ul><li><strong>字种（Grapheme）</strong>：所书写的音义单位，把同一字的异体码位、同音价假名与变体假名、对应小篆及本站手绘草书字样归入同一字种；</li><li><strong>构形（Structure）</strong>：规范化部件树，只记部件与组合方式（部件不同的异构字、部件相同而布局不同的异写字（如峰与峯）分属不同构形，仅笔画或偏旁写法有别则同属一构形）；</li><li><strong>字样（Form）</strong>：具体的书写设计，区分笔画连断、部件变体、比例与草化程度，按能区分的最宽层级以统一汉字码位、IVD变体序列、IDS描述式或本站PUA绘制字样命名；</li><li><strong>字形（Glyph）</strong>：文献页面上单次出现的具体墨迹裁片，关联原图、裁切框与出处元数据；</li><li><strong>书体（Style，独立维度）</strong>：楷、行、草、篆、隶、宋、黑等书体属性，挂在裁片或文献上，本身不决定字种或构形。</li></ul>
<p>把汉籍字书韵书（如《广韵》《玉篇》《龙龛手镜》）、日本古辞书与古典籍（如《类聚名义抄》及带字母标注的变体假名）、朝鲜半岛文献、越南汉喃文献（如《大南国音字彙》）与西夏文放进这套框架后，跨版本比勘和文字演变对照都清晰了许多。前期靠切框、对齐和识别模型铺量，同时如实保留每条裁切的来源、状态与置信度，错漏通过标签记录，不做物理删除，等模型升级后可整批回溯修复，人的精力留给站内审阅和真正需要人工判断的异体与疑难字。本站产出的记录与标注采用CC BY-SA 4.0、代码采用MIT，每条裁切单独写明原图与释文的来源机构与许可条款，方便不同场景按许可条件筛出合规子集。</p>
<h3>这些数据将来能用来做什么？</h3>
<p>把原页坐标、书目年代、四层字形标注与逐条版权放在一起，能支撑起不少具体应用方向：</p>
<ul><li><strong>远读（宏观定量分析）与跨书横断检索</strong>：以前想在传统字书或古籍里查一个<strong>字头</strong>，大多只能翻书，顶多借助按页编制的索引——翻到那一页之后，还是得靠人眼在密密麻麻的版面上逐行找字；至于想查<strong>内文注文</strong>里某个字怎么写，除了从头到尾通读一遍，几乎无从下手。把整部古籍做成逐字定位的结构化数据之后，无论字头还是注文单字，都能直接定位到原页坐标，跨多部典籍一次性横向检索（横断检索），也能对整批文献做宏观的统计分析（数字人文中的「远读」）。比如把多版本《广韵》逐字切框、对齐成数据后，立刻就能检出过去通行《广韵》数字化资料里遗留的不少误录与脱漏，并把不同版本并排对照校勘。</li><li><strong>汉字、方言字、汉字衍生文字与泛汉字文字的演变源流探究</strong>：把汉字、各地俗字与方言字、变体假名、喃字、谚文、小篆、西夏文放进同一套坐标系，可以跨时代、跨地域追踪字符如何派生、借用与定型。</li><li><strong>辞书版本学校勘与异体字编码参考</strong>：多版本《广韵》《玉篇》《类篇》《龙龛手镜》等字书韵书同屏对校，还能跨书量化不同字书之间的收字重合与引证渊源，结合原页定位和「珍字集览」沉淀下来的出处与图证，直接为Unicode/IRG加字提案与异体字编码提供可复核的一手书证。</li><li><strong>面向细微字形差异的深入学术研究（能细则细）</strong>：站内标注坚持「能细则细」，依托四层字形体系、IVD变体序列、IDS构形描述与手绘草书字样，有足够的表达能力去区分传统字库往往抹平的细微差异——比如同一假名在不同字母来源（如「の」源自乃、濃、能、農）与草化程度上的分野，或是汉字偏旁笔画连断、局部省笔的微妙差别。只有先把这些细微差异如实留下来，后续更精细的文字学、文献学与书体演变研究才有了扎实的数据基础。</li><li><strong>古代书写习惯与汉字写法来源研究</strong>：借助年代轴、地域/版本元数据、字样聚类与数字版本系谱，可以定量统计特定俗字、省笔写法与偏旁变体在不同朝代的消长，追溯现代字形与异体写法的历史来源。</li><li><strong>字体制作与历史复刻</strong>：做明朝体、古籍复刻字或异体字形设计时，可以直接查阅某时期刻本、活字本或写本的成批真实字样分布，参考笔画比例、部件写法与高频异体，不必只靠零散碑帖拼凑。</li><li><strong>古籍精确识别与单字OCR验证</strong>：利用逐条标注版权的开源子集，既可以训练古籍切框（<code>glyph-cutter</code>）、书体分类（<code>glyph-style</code>）和以图识IDS（<code>han2ids</code>）模型，也能拿带原页坐标的实拍裁切做跨书目、跨年代的单字OCR验证与误差分析。</li></ul>
<h2 id="current-numbers">二、98天、436万个裁切：项目是怎么长出来的？</h2>
{@render figure(FIGURES.fig_10_timeline)}
<p>项目从<strong>2026年9月11日</strong>写下第一行代码起步，最早从日本古籍（CODH、东京大学史料编纂所、みんなで翻刻、国立国会图书馆等）的切字对齐管线做起；<strong>10月19日</strong>完成第一次线上发布；随后一路扩展到聊天互通、QQ桥接、IDS工坊接入、西夏文语料库、大肥鱼机器人、社区收录计划、大规模小学类字书韵书收录和版本系谱。</p>
<p>截至<strong>2026年12月17日</strong>（创立第98天），全站累计<strong>5,435次代码提交</strong>、<strong>182次公开发布</strong>，核心数据如下：</p>
<div tabindex="0" role="region" aria-labelledby="blog-metrics-caption" class="blog-table-wrapper"><table class="blog-metrics-table" style='--label-2: "数量（2026-12-17）"; --label-3: "说明";'><caption id="blog-metrics-caption">字形大图谱语料规模统计（截至2026年12月17日）</caption><thead><tr><th scope="col">指标</th><th scope="col" class="num">数值（截至2026年12月17日）</th><th scope="col">备注</th></tr></thead><tbody><tr><th scope="row">已发布裁切</th><td class="num"><strong>4,367,918</strong></td><td>涵盖20,158页、2,809册（书籍页按典籍聚合为1,494部）</td></tr><tr><th scope="row">收录字种（Graphemes）</th><td class="num"><strong>146,070</strong></td><td>覆盖86个文献来源与语料库</td></tr><tr><th scope="row">汉字裁切</th><td class="num"><strong>315.2万</strong></td><td>含中日韩越各时期刻本、写本、活字本</td></tr><tr><th scope="row">假名裁切</th><td class="num"><strong>90.1万</strong></td><td>保留变体假名及字母信息</td></tr><tr><th scope="row">小篆 / 西夏文 / 谚文</th><td class="num"><strong>2.3万 / 9,959 / 1,776</strong></td><td>含《说文解字》、西夏《音同》等，并预留口诀体系</td></tr><tr><th scope="row">人工学术判断</th><td class="num"><strong>38,943</strong></td><td>已审阅30,498个裁切，来自76位贡献者</td></tr><tr><th scope="row">社区收录提议</th><td class="num"><strong>290</strong></td><td>收录计划已规划85家典藏机构、391部典籍、617个版本</td></tr></tbody></table></div>
{@render figure(FIGURES.fig_03_books)}
<p>其中，<strong>小学类（字书・韵书・训诂书）</strong>是最近重点推进的板块，目前已收录<strong>27部书、1,134册、36,269页、997,196个框</strong>，并且刻意对同一典籍收录多个版本以便跨版本校勘：</p>
<ul><li><strong>《广韵》</strong>：8个版本、38册、3,123页、352,465个框</li><li><strong>《集韵》</strong>：4个版本、37册、2,107页、102,710个框</li><li><strong>《大广益会玉篇》</strong>：7个版本、210册、1,247页、81,612个框</li><li><strong>《类篇》</strong>：6个版本、255册、2,931页、72,778个框</li><li><strong>《改併五音集韵》</strong>：4个版本、43册、471页、72,039个框</li><li><strong>《龙龛手镜》</strong>：5个版本、19册、1,019页、67,111个框</li><li>此外还有《字汇》《正字通》《康熙字典》《新修絫音引证群籍玉篇》《刊谬补缺切韵（唐写本王三）》《洪武正韵》《说文解字》，日本古辞书《类聚名义抄》《篆隶万象名义》《新撰字镜》，西夏韵书《音同》，以及越南喃字辞书《大南国音字彙》等。</li></ul>
<h2 id="touring-the-site">三、怎么用？核心功能速览</h2>
<h3>1. 探索与集字（Let's 集字!）</h3>
{@render figure(FIGURES.fig_01_cover)}
<p>打开<a href="https://glyphatlas.org" rel="noopener" target="_blank">glyphatlas.org</a>，首页即可按文献、文字、书体、常见字种或二字组/三字组直接浏览。界面支持<strong>原始扫描图/黑白二值化</strong>一键切换、<strong>拼贴/网格</strong>视图切换，还可以把筛出来的字形直接<strong>保存为图片</strong>，写论文配图或书法集字都很顺手。</p>
{@render figure(FIGURES.fig_02_character_long)}
<p>点进任意单字页面（例如「<a href="https://glyphatlas.org/zh-Hans/character/U+9F8D" rel="noopener" target="_blank">龍</a>」），顶部会清晰展开该字种的繁简与异体成员（<code>龍竜龙</code>）、按IDS归纳出的各类构形、具体字样频次和相关异体/通假字；往下滚动则是从6世纪到近世、按年代或书体排列的数百枚实拍古籍裁切——《类聚名义抄》《兼方本日本书纪》《徒然草》《雨月物语》《大南国史演歌》《大应国师语录》同屏并置。</p>
{@render figure(FIGURES.fig_02b_character_long_crops)}
<p>页面下方还提供多维筛选与分组工具：可以按<strong>书体</strong>（楷/宋/行/草/篆）、<strong>年代区间</strong>、<strong>字头/非字头</strong>筛选，也能一键切换为<strong>按书籍分组</strong>并<strong>由古至今</strong>排序，把同一部古籍里的字形收拢在一起逐部对照。</p>
{@render figure(FIGURES.fig_02d_character_by_books)}
<p>再比如「<a href="https://glyphatlas.org/zh-Hans/character/U+58FD" rel="noopener" target="_blank">壽</a>」字页，从公元460—640年的《大品经》、675年的敦煌写本《妙法莲华经》，到《兼方本日本书纪》《中原音韵韵谱》《字彙》《群书治要》《资治通鉴》与越南喃字本《大南国史演歌》，同一字在不同地域和书体下的写法一目了然。</p>
{@render figure(FIGURES.fig_02c_character_shou)}
<h3>2. 单字裁切详情与原书上下文校勘</h3>
{@render figure(FIGURES.fig_11_crop_edit)}
<p>点击任意一枚字图，就能进入它的裁切详情与编辑页。左侧直接亮出原书扫描页的局部上下文与定位框，下方排开同列前后相邻的单字条，确认上下文释文一目了然；右侧则集中了字种、读音、所有构形与字样候选、<code>+IDS</code>输入、「虫损」开关，以及这条裁切的精确出处与版权条款。</p>
<h3>3. 字样聚类、编年演变与数字版本系谱</h3>
<p>除了查单字，站内还针对文字学与版本学研究做了三组专门视图：</p>
<ul><li><strong>字样聚类（<a href="https://glyphatlas.org/zh-Hans/forms" rel="noopener" target="_blank">Forms</a>）</strong>：把133万余枚高频字形按视觉相似度聚成12,817组，方便一眼辨析变体假名的不同字母（比如「の」字族44,415个字形中「乃」「濃」「能」「農」各自的占比与形态分布），也支持按组批量核对。</li></ul>
{@render figure(FIGURES.fig_12_forms)}
<ul><li><strong>单字编年（<a href="https://glyphatlas.org/zh-Hans/chronology/U+9F8D" rel="noopener" target="_blank">Chronology</a>）</strong>：按抄本/刊本年代或正文成书年代把同一个字铺在时间轴上，配合年代分布直方图与书体/制作方式筛选，直接观察一个字从公元500年到20世纪的写法流变。</li></ul>
{@render figure(FIGURES.fig_13_chronology)}
<ul><li><strong>版本系谱（<a href="https://glyphatlas.org/zh-Hans/stemma" rel="noopener" target="_blank">Stemma</a>）</strong>：基于60.7万枚字书韵书裁切，对《广韵》《大广益会玉篇》《类篇》《龙龛手镜》《集韵》《康熙字典》等10部多版本典籍自动计算字头次序颠倒（Leitfehler）与支序分裂谱，绘制版本系统树与距离矩阵，用定量方式辅助传统版本校勘。</li></ul>
{@render figure(FIGURES.fig_14_stemma)}
<p>切换到「跨书系谱」视图，还能把22部传统字书韵书（共53个版本）放在同一张图里，直观查看各部辞书之间的收字重合与引证承继关系：</p>
{@render figure(FIGURES.fig_14b_cross_book_stemma)}
<h3>4. 快速审阅与审阅者排行</h3>
{@render figure(FIGURES.fig_04_review)}
<p>如果你想顺手帮这个开源字库变得更准，点击右上角「快速审阅」即可进入校勘界面。屏幕上会把同一个字在不同古籍（如《集韵》《龙龛手镜》《类篇》《改併五音集韵》）里的裁切摆在一起，用键盘快捷键（<code>qwerty...</code>）勾选出切偏、含多余字或误识的裁切，按回车即可提交。你保存的每一条标注都会以CC BY-SA 4.0发布，并在编辑历史与<a href="https://glyphatlas.org/zh-Hans/ranking" rel="noopener" target="_blank">审阅者排行</a>中为你署名。</p>
{@render figure(FIGURES.fig_15_ranking)}
<h3>5. 收录计划与IIIF自助提议</h3>
{@render figure(FIGURES.fig_05_roadmap)}
<p>想看某部古籍但站里还没有？打开「<a href="https://glyphatlas.org/zh-Hans/roadmap" rel="noopener" target="_blank">收录计划</a>」，整张书单按经、史、子、集等四部分类展开，目前已规划85家典藏机构、391部典籍、617个版本（仅小学类就列了225部典籍、400个版本）。</p>
{@render figure(FIGURES.fig_05b_roadmap_editions)}
<p>任何人都可以直接给已有候选书目投票决定收录优先级，也可以在页面顶部直接粘贴图书馆的<strong>IIIF清单或目录网址</strong>提交新文献。系统会自动解析画布页数与馆藏信息，并把提议者的署名挂到计划表上。</p>
{@render figure(FIGURES.fig_05c_roadmap_votes)}
<h3>6. 开放数据与公开API</h3>
{@render figure(FIGURES.fig_06_datasets)}
<p>在「<a href="https://glyphatlas.org/zh-Hans/datasets" rel="noopener" target="_blank">开放数据</a>」页面，所有数据打包直接下载：</p>
<ul><li><strong>Full Atlas Index</strong>（2026-12-13版）：3,948,067条字形索引，提供TSV.gz（328 MiB）与Parquet（263 MiB）下载。</li><li><strong>专题图像子集</strong>：<code>Kanji / Han</code>（357,503字形）与<code>Kana</code>（253,690字形）已同步上架<strong>Hugging Face</strong>与<strong>Kaggle</strong>，Python里一行代码即可拉取：</li></ul>
<pre class="blog-code"><code>from datasets import load_dataset
ds = load_dataset("mkpoli/glyph-atlas-kanji", split="train")</code></pre>
<ul><li><strong>公开只读JSON API v1</strong>：免鉴权、支持CORS与ETag，附OpenAPI 3.1规范，方便词典网站、浏览器插件或个人脚本做单字悬停卡片：</li></ul>
<pre class="blog-code"><code>curl -s https://glyphatlas.org/api/v1/characters/U+6F22</code></pre>
<h2 id="companion-tools">四、不止一个网站：围绕字形大图谱的关联项目</h2>
<p>在搭建字形大图谱的过程中，为了解决「未编码字怎么输入」「生僻字怎么渲染」「图片怎么反查IDS」「古籍PDF怎么切单字」这些绕不开的问题，陆续衍生出一组互相咬合的开源工具：</p>
<ul><li><strong><a href="https://rare.glyphatlas.org" rel="noopener" target="_blank">珍字集览（Rare Character Compendium）</a></strong>：面向Unicode尚未收录的生僻字、异体字、误印与疑难字形的证据维基。截至2026年12月17日已收录<strong>7,370条</strong>记录（其中Unicode未收录6,667条、已编码字异体1,544条、IRG工作集15条）。它与字形大图谱账号互通，站内发现的奇字裁切可以直接送入珍字集览建档，沉淀下来的书证可自由用于IRG编码提案。</li></ul>
{@render figure(FIGURES.fig_07_rare)}
<ul><li><strong><a href="https://ids.mkpo.li/" rel="noopener" target="_blank">IDS工坊（IDS Workshop / ids-input）</a></strong>：交互式IDS表意文字描述序列编辑器与部件检索引擎，索引103,828个CJK汉字，支持喃字、西夏文、水书等，同时也作为编辑组件直接嵌入在字形大图谱的检索和审阅流程中。</li></ul>
{@render figure(FIGURES.fig_08_ids)}
<ul><li><strong><a href="https://ids.mkpo.li/ocr/" rel="noopener" target="_blank">han2ids</a></strong>（<a href="https://github.com/mkpoli/han2ids" rel="noopener" target="_blank">GitHub</a>）：开源的「以图识IDS」视觉模型，支持直接在浏览器里通过ONNX运行，喂进一张字图即可输出IDS结构序列（例如未见新字<code>⿱雨龍</code>），专门用来对付字典里查不到的生僻字和古籍字形。配套的<a href="https://ids.mkpo.li/ocr/benchmark.html" rel="noopener" target="_blank">公开评测榜（IDS OCR Leaderboard）</a>上，<code>han2ids v0.7</code>在477张测试图、256个字种的基准上达到87.50%精确匹配，位列第一。</li></ul>
{@render figure(FIGURES.fig_08b_han2ids)}
{@render figure(FIGURES.fig_08c_han2ids_benchmark)}
<ul><li><strong><a href="https://github.com/mkpoli/glyph-style" rel="noopener" target="_blank">glyph-style</a></strong>：面向单字裁切的CJK书体（篆、隶、楷、行、草、仿宋、宋/明朝、黑体）分层分类模型与开源基准（<code>glyph-style-bench-v2</code>，含13,365张开源汉字裁切、570个书目互斥分组），<code>v0.7.0</code>开源ONNX权重在测试集上达到90.3%准确率，直接驱动着字形大图谱325万余枚历史裁切的书体筛选。</li></ul>
{@render figure(FIGURES.fig_08d_glyph_style)}
<ul><li><strong><a href="https://han.mkpo.li" rel="noopener" target="_blank">汉字组字器（han-compose）</a></strong>：把IDS结构与IVD异体字序列实时合成为清晰字形，支持黑体、宋体、刻本、仿宋、正楷、文楷六种字体风格，用来解决浏览器里缺字显示「豆腐块」的老毛病。</li></ul>
{@render figure(FIGURES.fig_08e_han_compose_6fonts)}
<ul><li><strong><a href="https://github.com/mkpoli/glyph-cutter" rel="noopener" target="_blank">glyph-cutter</a></strong>：把字形大图谱自训的古籍文字检测、分类与方框裁切模型打包成独立命令行工具，丢进扫描版PDF或书页图，无需释文即可自动切出方框单字与清单。针对传统字书、韵书的专用字典切字器还能在完整对开书页（见开页）上自动区分大字字头与双行小字注文——例如下面这页泽存堂本《广韵》整幅对开页，模型一次切出642个框，将70个字头（青绿色框）与572个注文单字（橙色框）清楚分开。</li></ul>
{@render figure(FIGURES.fig_08f_glyph_cutter_guangyun)}
<ul><li><strong>多文字输入法工具</strong>：<a href="https://tangut.mkpo.li" rel="noopener" target="_blank">西夏文输入法（tangut.mkpo.li）</a>（支持按部件、笔画反查西夏字并附音义与书写练习）、<a href="https://khitan.mkpo.li" rel="noopener" target="_blank">契丹文输入法（khitan.mkpo.li）</a>、<a href="https://jurchen.mkpo.li" rel="noopener" target="_blank">女真文输入法（jurchen.mkpo.li）</a>。</li></ul>
{@render figure(FIGURES.fig_08g_tangut_input)}
<h2 id="live-conversation">五、核心工作流：把「校勘」变成一场实时群聊</h2>
<p>除了436万张古籍裁切本身，这个项目最核心的设计是一条由**「大肥鱼（<code>@bigfatfish</code>）」**驱动的实时反馈工作流。</p>
<p>先说聊天架构：我们在自建的开源聊天服务器上搭起了一个多语社区空间，并与QQ群等多个海内外主流聊天平台全线桥接（完整入口见站内「<a href="https://glyphatlas.org/zh-Hans/contact" rel="noopener" target="_blank">联系与社区</a>」页面）。不管你习惯用哪个软件，发出去的消息都会跨平台同步。空间内分设中、日、韩、越、英五个语言频道，以及汉字、西夏、女真、契丹、奇字、开发等专题房间，还有能把聊天里的IDS实时渲染成字形卡片的<code>ids-bot</code>。</p>
{@render figure(FIGURES.fig_09_contact)}
<p>驻守在群里的吉祥物兼助手叫**大肥鱼（<code>fish-bot</code>）**。它直接连着知识库、珍字集览和GitHub仓库，承担了社区协作者的角色：</p>
<p>1. <strong>群里随时问知识、识奇字、记书证</strong>：大肥鱼背后接了Unicode 18.0.0数据、BabelStone IDS、<code>han2ids</code>识图模型、文献学书库与珍字集览MCP接口。群友随手发一张古籍里的怪字截图，它可以帮忙拆结构、查码位和异体来源；考证清楚的未编码字，直接在群里喊一声，它就能连图带出处录入「珍字集览」。 2. <strong>随口提的bug和讨论，几分钟内变成正式Issue</strong>：就拿上面截图中2026年12月17日下午刚刚发生的真实对话来说——</p>
<ul><li>群友在QQ群里提了一个bug：「调整裁切框位置至字头位置后，下方图片和主页缩图没有同步更新，见图中『鈭』字」，大肥鱼几秒钟就附带截图开出了<a href="https://github.com/mkpoli/glyph-atlas/issues/2604" rel="noopener" target="_blank">Issue #2604</a>；</li><li>另一边，Roysama老师和群友讨论要不要把<code>0、o、O、ㅇ、〇</code>一并收进跨文字楷化家族，大肥鱼当场去查了Unicode的<code>confusables.txt</code>，核实出<code>U+3007 〇</code>确实与<code>O / o / 0</code>互为易混淆字形、韩文<code>ㅇ</code>不在其中，随即把完整考证补记进<a href="https://github.com/mkpoli/glyph-atlas/issues/2602" rel="noopener" target="_blank">Issue #2602</a>；</li><li>前几天群友Syzygy在群里分享了东京大学综合图书馆藏《停云馆帖》第三册的IIIF链接，很快就变成了<a href="https://github.com/mkpoli/glyph-atlas/pull/2373" rel="noopener" target="_blank">PR #2373</a>合入收录计划，连同贡献者头像和署名一起上了线。</li></ul>
<p>3. <strong>从Issue到抓书、改代码、上线的完整链路</strong>：大肥鱼建好的Issue不会躺在列表里吃灰——古籍收录单会自动进入后台拉取与切字队列，站点小修正与功能需求也会在审核后迅速合并部署，上线结果再回到同一个聊天室通知大家。每天大肥鱼还会用中、日、英、越、韩多语发布社区日报，把中文群里聊到的版本鉴别、日语推友发现的省笔异体、英语频道的讨论和当天上线的新功能串在一起。</p>
<p>过去古籍校勘与字书补录靠书信往来，动辄耗时数年；在这里，一次群聊里的随口吐槽或灵感，往往几小时甚至几分钟后就会变成网站上的真实变化。</p>
<h2 id="join-in">六、欢迎加入与支持</h2>
<p>字形大图谱由笔者个人在业余时间维护，没有机构资助，数据和代码全部开源免费。如果你对汉字、古籍、异体字、变体假名、西夏/契丹/女真/喃字、字体设计或古籍OCR感兴趣，欢迎来逛逛：</p>
<ul><li><strong>主站</strong>：<a href="https://glyphatlas.org" rel="noopener" target="_blank">https://glyphatlas.org</a></li><li><strong>珍字集览</strong>：<a href="https://rare.glyphatlas.org" rel="noopener" target="_blank">https://rare.glyphatlas.org</a></li><li><strong>IDS工坊</strong>：<a href="https://ids.mkpo.li" rel="noopener" target="_blank">https://ids.mkpo.li</a></li><li><strong>开源仓库</strong>：<a href="https://github.com/mkpoli/glyph-atlas" rel="noopener" target="_blank">https://github.com/mkpoli/glyph-atlas</a></li><li><strong>社区聊天（多端互通）</strong>：<a href="https://qm.qq.com/q/bKrGelyYIE" rel="noopener" target="_blank">QQ群</a>，其余多平台入口与实时聊天预览见<a href="https://glyphatlas.org/zh-Hans/contact" rel="noopener" target="_blank">联系与社区页</a></li><li><strong>邮件联系</strong>：<code>contact@glyphatlas.org</code></li></ul>
<p>如果这个项目对你的研究、设计或开发有帮助，除了来站里随手审阅几个字、提一本想看的书之外，也欢迎通过下方<strong>微信赞赏码</strong>请笔者喝杯咖啡，给服务器和后续开发续续命：</p>
<blockquote class="blog-epigraph"><p>【此处插入微信赞赏码图片】</p></blockquote>
<h3>参考链接</h3>
<ul><li><a href="https://github.com/mkpoli/glyph-atlas" rel="noopener" target="_blank">Glyph Atlas 项目源码与设计文档</a></li><li><a href="https://github.com/mkpoli/glyph-atlas/blob/main/docs/api.md" rel="noopener" target="_blank">Glyph Atlas 公开API v1 文档</a></li><li><a href="https://rare.glyphatlas.org" rel="noopener" target="_blank">珍字集览 Rare Character Compendium</a></li><li><a href="https://ids.mkpo.li/" rel="noopener" target="_blank">IDS Workshop（ids-input）</a></li><li><a href="https://github.com/mkpoli/han2ids" rel="noopener" target="_blank">han2ids：古籍与生僻字图像转IDS模型</a> · <a href="https://ids.mkpo.li/ocr/benchmark.html" rel="noopener" target="_blank">IDS OCR Leaderboard</a></li><li><a href="https://github.com/mkpoli/glyph-style" rel="noopener" target="_blank">glyph-style：CJK单字书体分类与开源基准</a></li><li><a href="https://github.com/mkpoli/glyph-cutter" rel="noopener" target="_blank">glyph-cutter：古籍单字自动切图工具</a></li></ul>
