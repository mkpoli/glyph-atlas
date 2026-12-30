// The sources the atlas plans to take in, one row per printing or manuscript: which copy is processed,
// who holds it, and how far it has come. A work with no edition listed has none chosen yet.
//
// Titles, edition statements and holders are written as their catalogues give them, so they are not
// translated; a holder no source names is left empty. `href` opens the holder's scan, or, once a copy is published, its books on this site
// (`book`: the word the book list is searched by).
//
// `aliases` on a work are other titles a reader may search for it by. They make no claim that the titles name one work.
//
// Status: 'published' (crops are on the site), 'underway' (pages collected or being cut), 'planned'.
//
// `year` dates the printing or manuscript shown (grammar in editionYear.js). An entry without one is undated;
// `year: null` marks a label whose stated year belongs to a modern reproduction or to another copy.
// `stone` (same grammar) is the year the stone behind a rubbing was cut. It is shown and never sorted by, since the
// rubbing is later; the stone classics, editions in themselves, give that year as `year` too.
//
// `part` names the one part of the book that is taken in (`隸書序`), and `pages` gives its images in the linked scan,
// counted from 1 (`3-8`, `3-8,12`). It stands beside the whole book from the same scan, and its work stays unfinished.
//
// Editions were checked against each holder's catalogue record or manifest on 2026-11-20
// (calligraphy entries on 2026-11-30 and 2026-12-01).

import { foldCjkForSearch } from './cjkSearchFold.js'
import { sortEditionsByYear, statedEditionYear } from './editionYear.js'

const ndl = pid => `https://dl.ndl.go.jp/pid/${pid}`
const ndlIiif = pid => `https://dl.ndl.go.jp/api/iiif/${pid}/manifest.json`
const naj = file => `https://www.digital.archives.go.jp/file/${file}`
const commons = title => `https://commons.wikimedia.org/wiki/File:${encodeURIComponent(title.replaceAll(' ', '_'))}`
const archive = id => `https://archive.org/details/${id}`
const harvard = urn => `https://nrs.lib.harvard.edu/URN-3:FHCL:${urn}`
const cave17 = item => `https://cave17.e-dunhuang.com/item/${item}@WX.Chs.html`
const colbase = path => `https://colbase.nich.go.jp/collection_items/${path}`

const NDL = '国立国会図書館'
const NAJ = '国立公文書館（内閣文庫）'
const WUL = '早稲田大学図書館'
const TNM = '東京国立博物館'
const KNM = '京都国立博物館'
const NNM = '奈良国立博物館'
const KYU = '九州国立博物館'
const NLK = '국립중앙도서관'
const NCL = '國家圖書館（臺北）'
const NPM = '國立故宮博物院'
const PM = '故宮博物院'
const NLC = '中國國家圖書館'
const HYL = 'Harvard-Yenching Library'
const PKU = '北京大學圖書館'
const ZHSY = '國家圖書館出版社（中華再造善本）'
const BL = 'British Library'
const BNF = 'Bibliothèque nationale de France'
const IOM = 'Institute of Oriental Manuscripts, Russian Academy of Sciences'

/** @typedef {{ edition: string, year?: string | null, stone?: string, holder: string, href?: string, iiif?: string, links?: { label: string, href: string }[], aliases?: string[], book?: string, source?: string, credit?: string, creditImage?: string | null, creditUser?: string | null, pageCount?: number | null, volumes?: string, part?: string, pages?: string, totalVolumes?: number, brief?: string, note?: string, sources?: string[], status: 'published' | 'underway' | 'planned' }} Edition */
/** @typedef {{ title: string, aliases?: string[], by?: string, lang?: string, volumes?: string, desc?: string, sources?: string[], credit?: string, creditImage?: string | null, creditUser?: string | null, editions: Edition[] }} Work */

/** @type {{ key: string, defaultCredit?: string, works: Work[] }[]} */
export const STAGES = [
  { key: 'dictionaries', works: [
    { title: '類聚名義抄', lang: 'ja', volumes: '11巻', desc: '平安時代末期成立の漢和辞書。仏・法・僧の三篇に分かち、漢字の字音・和訓・異体字を収める。', credit: 'mkpoli', editions: [
      { edition: '観智院本（貴重図書複製会、1937）', holder: NDL, book: '類聚名義抄', source: 'hdic-krm', brief: '改編本系の完本。鎌倉時代中期写本（天理大学附属天理図書館蔵）の複製。', status: 'published' },
      { edition: '図書寮本（宮内庁書陵部複製、1950，残闕）', holder: '宮内庁書陵部', href: ndl(2458012), credit: 'allen', sources: ['#2251 (玄晖allen)'], status: 'planned' },
      { edition: '西念寺本（三宝類聚名義抄）', holder: '正宗文庫', href: 'https://kokusho.nijl.ac.jp/biblio/300098834/1?ln=ja', iiif: 'https://kokusho.nijl.ac.jp/biblio/300098834/manifest', credit: 'allen', sources: ['#2251 (玄晖allen)'], status: 'planned' },
      { edition: '高山寺本（栂尾高山寺本三宝類字集）', holder: '正宗文庫', href: 'https://kokusho.nijl.ac.jp/biblio/300098835/1?ln=ja', iiif: 'https://kokusho.nijl.ac.jp/biblio/300098835/manifest', credit: 'allen', sources: ['#2251 (玄晖allen)'], status: 'planned' }] },
    { title: '篆隷萬象名義', by: '空海', lang: 'ja', volumes: '30巻', desc: '平安時代初期に空海が顧野王『原本玉篇』を抄録して編纂した日本現存最古の漢和辞書。', credit: 'mkpoli', editions: [
      { edition: '高山寺本（崇文叢書、1926–1927）', year: '1114', holder: NDL, book: '篆隷萬象名義', source: 'hdic-ktb', brief: '永久二年（1114）書写の高山寺蔵孤本（国宝）の影印。', status: 'published' }] },
    { title: '新撰字鏡', by: '昌住', lang: 'ja', volumes: '12巻', desc: '平安時代前期（寛平・昌泰年間）成立の部首別漢和辞書。万葉仮名による和訓と国字を多く収める。', credit: 'mkpoli', editions: [
      { edition: '天治本（六合館、1916）', year: '1124', holder: NDL, book: '新撰字鏡', source: 'hdic-tsj', brief: '天治元年（1124）写本の複製。完本に近い十二巻本系統。', status: 'published' }] },
    { title: '和名類聚抄', by: '源順', lang: 'ja', volumes: '10巻／20巻', desc: '平安時代中期成立の分類体漢和辞書。漢語に万葉仮名の和訓と出典を付す。', editions: [
      { edition: '十巻本系 天文本（写本、榊原家旧蔵）', holder: NDL, href: ndl(2605380), credit: 'allen', status: 'planned' },
      { edition: '十巻本系 京本（文政四年写本）', year: '1821', holder: NDL, href: ndl(2605646), credit: 'allen', status: 'planned' },
      { edition: '二十巻本系 元和三年（1617）頃那波道円古活字版', year: '1617?', holder: NDL, href: ndl(2606770), credit: 'allen', brief: '元和三年林羅山序・道円凡例付、榊原芳野旧蔵、曼殊院蔵書印あり。', status: 'planned' },
      { edition: '二十巻本系 慶安元年（1648）刊本', year: '1648', holder: '神戸大学附属図書館', href: 'https://kokusho.nijl.ac.jp/biblio/100390164/1?ln=ja', iiif: 'https://kokusho.nijl.ac.jp/biblio/100390164/manifest', pageCount: 451, credit: 'allen', sources: ['#2457 (玄晖allen, 2026-12-15)'], status: 'planned' },
      { edition: '二十巻本系 寛文七年（1667）村上勘兵衛刊本', year: '1667', holder: '広島大学図書館', href: 'https://kokusho.nijl.ac.jp/biblio/100302154/1?ln=ja', iiif: 'https://kokusho.nijl.ac.jp/biblio/100302154/manifest', pageCount: 444, credit: 'allen', sources: ['#2457 (玄晖allen, 2026-12-15)'], status: 'planned' },
      { edition: '二十巻本系 寛文七年村上勘兵衛刊本（慶安元年本後印、巻1–4貞享五年本補配）', year: '1667', holder: NDL, href: ndl(2605230), credit: 'allen', brief: '白井光太郎「白井氏蔵書」印あり。', status: 'planned' },
      { edition: '箋注倭名類聚抄（狩谷棭斎箋注、上・下巻及校譌総索引）', holder: NDL, href: ndl(1872112), links: [{ label: '上巻', href: ndl(1872112) }, { label: '下巻', href: ndl(1175217) }, { label: '校譌・異体字弁・総索引', href: ndl(1871488) }], status: 'planned' }] },
    { title: '字鏡（世尊寺本）', lang: 'ja', credit: '千千结', sources: ['#2231 (千千结, 玄晖allen)'], desc: '鎌倉時代に『新撰字鏡』を増補改編した部首分類の漢和字書。世尊寺流の筆跡を伝える古写本。', editions: [
      { edition: '世尊寺本（貴重図書影本刊行会複製、1933、二冊、請求記号813.2-Z27）', year: '1185/1333', holder: NDL, href: ndl(8799776), iiif: ndlIiif(8799776), links: [{ label: '本体1', href: ndl(8799776) }, { label: '本体2', href: ndl(8799777) }], aliases: [ndl(8799777), ndlIiif(8799777)], volumes: '2冊', credit: '千千结', sources: ['国立国会図書館書誌: 岩崎文庫所蔵鎌倉時代写本のコロタイプ複製', '#2231 (千千结, 玄晖allen)'], status: 'planned' }] },
    { title: '音訓篇立', lang: 'ja', credit: '千千结', sources: ['#2231 (千千结)'], desc: '室町時代末期に『字鏡』系字書をもとに編まれた部首分類の漢和字書。字音と和訓を並記する。', editions: [] },
    { title: '下學集', by: '東麓破衲', lang: 'ja', volumes: '2巻', sources: ['#2245 (玄晖allen, 2026-12-13)'], credit: 'allen', desc: '文安元年（1444）に東麓破衲が編んだ室町時代の分類体辞書。天地・時節など十八門に分かち漢語・俗語を収める。', editions: [
      { edition: '元和三年（1617）刊本（2巻，請求記号 837-80）', year: '1617', holder: NDL, href: ndl(2538644), credit: 'allen', sources: ['#2245 (玄晖allen, 2026-12-13)'], status: 'planned' },
      { edition: '室町末期写本（2巻，亀田文庫旧蔵，WA16-121）', year: '1336/1573', holder: NDL, href: ndl(2532290), credit: 'allen', sources: ['#2245 (玄晖allen, 2026-12-13)'], status: 'planned' },
      { edition: '写本（2巻，榊原家旧蔵，請求記号 に-19）', holder: NDL, href: ndl(2533068), credit: 'allen', sources: ['#2245 (玄晖allen, 2026-12-13)'], status: 'planned' },
      { edition: '春林本（写本，2巻，榊原家旧蔵，請求記号 は-40）', holder: NDL, href: ndl(2533037), credit: 'allen', sources: ['#2245 (玄晖allen, 2026-12-13)'], status: 'planned' },
      { edition: '天文十年写本影写本（2巻，亀田文庫旧蔵・三井寺日光院蔵本影写，請求記号 813.1-Ka155-(s)）', year: null, holder: NDL, href: ndl(13706497), credit: 'allen', sources: ['#2245 (玄晖allen, 2026-12-13)'], status: 'planned' },
      { edition: '東京教育大本（室町時代中期写本，請求記号 チ320-7）', year: '1336/1573', holder: '筑波大学附属図書館', href: 'https://dc.tulips.tsukuba.ac.jp/s/pub_ja/document/rb_10076700088', iiif: 'https://dc.tulips.tsukuba.ac.jp/iiif/3/rb_10076700088/manifest', aliases: ['https://kokusho.nijl.ac.jp/biblio/100000565'], volumes: '2巻1冊', pageCount: 83, credit: 'allen', sources: ['#2302 (玄晖allen, 2026-12-15)', '筑波大学附属図書館, rb_10076700088 (2026-12-15): https://dc.tulips.tsukuba.ac.jp/s/pub_ja/document/rb_10076700088'], status: 'planned' },
      { edition: '文明十一年本（写本，請求記号 104函51架 18604）', year: '1479?', holder: '静嘉堂文庫', href: 'https://kokusho.nijl.ac.jp/biblio/300082458', iiif: 'https://kokusho.nijl.ac.jp/biblio/300082458/manifest', volumes: '2巻1冊', pageCount: 65, credit: 'allen', sources: ['#2302 (玄晖allen, 2026-12-15)', '国文学研究資料館, 国書DB 300082458, DIG-SEKD-72935 (2026-12-15): https://kokusho.nijl.ac.jp/biblio/300082458', '#2302: 1479–1505 attributed to 日本国語大辞典; dating uncertain, not independently verified'], status: 'planned' },
      { edition: '文明十七年本（写本，請求記号 チ320-8）', year: '1485?', holder: '筑波大学附属図書館', href: 'https://kokusho.nijl.ac.jp/biblio/100001020', iiif: 'https://kokusho.nijl.ac.jp/biblio/100001020/manifest', volumes: '下巻1冊', pageCount: 47, credit: 'allen', sources: ['#2302 (玄晖allen, 2026-12-15)', '国文学研究資料館, 国書DB 100001020 (2026-12-15): https://kokusho.nijl.ac.jp/biblio/100001020', 'IIIF: 47 digital images; catalogue: 46 microfilm frames'], status: 'planned' }] },
    { title: '節用文字', lang: 'ja', desc: '『色葉字類抄』の異本とされるいろは引きの字書。', sources: ['submission 2dc3d377 (allen, 2026-12-18)'], credit: 'allen', editions: [
      { edition: '古典保存会複製（1932、一帖、請求記号232-337）', holder: NDL, href: ndl(1190227), iiif: ndlIiif(1190227), volumes: '1帖', pageCount: 67, credit: 'allen', status: 'planned' }] },
    { title: '古本節用集（伊勢本）', lang: 'ja', desc: '室町中期成立のいろは引国語辞書群のうち、イ部巻頭語に「伊勢」を置く伊勢本系諸本。', credit: 'mkpoli', editions: [
      { edition: '文明本（室町中期写本，〔雑字類書〕，WA16-21）', year: '1336/1573', holder: NDL, href: ndl(1286982), credit: 'allen', sources: ['#2275 (玄晖allen)'], status: 'planned' },
      { edition: '饅頭屋本（室町末期・林宗二刊，WA6-71）', year: '1336/1573', holder: NDL, href: ndl(2532120), brief: '伊勢本系古版本の代表。奈良の饅頭屋林宗二刊と伝える。', status: 'planned' },
      { edition: '天正十八年本（1590堺刊，岩崎文庫蔵本・貴重図書影本刊行会複製，1937）', year: '1590', holder: NDL, href: ndl(1185934), brief: '伊勢本系（堺本）の刊記ある最古期版本。岡田希雄解説・便利堂コロタイプ複製。', status: 'planned' },
      { edition: '伊京集（室町末期写本，WA16-18）', year: '1336/1573', holder: NDL, href: ndl(2540645), brief: '伊勢本系の古写本（乱丁あり）。', status: 'planned' },
      { edition: '室町末期写本（国立国会図書館蔵，WA16-22）', year: '1336/1573', holder: NDL, href: ndl(2532232), brief: '伊勢本系に属する独自系統の古写本。', status: 'planned' },
      { edition: '明応五年本（写本、二巻二冊，WA16-124）', year: '1496?', holder: NDL, href: ndl(2607001), aliases: [ndl(2545061), ndl(2545062)], credit: 'allen', brief: '伊勢本系の古写本（1496は下巻見返墨書識語年）。', sources: ['#2035 (玄晖allen)'], status: 'planned' }] },
    { title: '古本節用集（印度本）', lang: 'ja', desc: '室町中期成立のいろは引国語辞書群のうち、イ部巻頭語に「印度」を置く印度本系諸本。', credit: '小隹', editions: [
      { edition: '黒本本（尊経閣文庫蔵室町写本・尊経閣叢刊複製，1937）', holder: NDL, href: ndl(3439535), brief: '印度本系の代表古写本。前田育徳会尊経閣文庫蔵本のコロタイプ複製。', status: 'planned' },
      { edition: '弘治二年本（1556写本・南葵文庫蔵）', year: '1556', holder: '東京大学総合図書館', href: 'https://da.dl.itc.u-tokyo.ac.jp/portal/assets/acc771a6-06c4-2429-4cfc-3906ad806a1b', aliases: ['https://da.dl.itc.u-tokyo.ac.jp/portal/repo/iiif/acc771a6-06c4-2429-4cfc-3906ad806a1b/manifest'], credit: 'allen', brief: '印度本系の重要古写本。', status: 'planned' },
      { edition: '永禄二年本（室町末期写本）', year: '1565/1573?', holder: '大阪府立中之島図書館', href: 'https://kokusho.nijl.ac.jp/biblio/300086181', aliases: ['https://kokusho.nijl.ac.jp/biblio/300086181/1', 'https://kokusho.nijl.ac.jp/biblio/300086181/1?ln=ja', 'https://kokusho.nijl.ac.jp/biblio/300086181/manifest'], credit: 'allen', brief: '巻末識語により永禄二年本と称されるが、実書写は永禄八年（1565）以降と推定（上田万年・橋本進吉『古本節用集の研究』）。', sources: ['#1995 (玄晖allen)'], status: 'planned' },
      { edition: '永禄五年本（1562写本）', year: '1562', holder: '広島大学図書館', href: 'https://kokusho.nijl.ac.jp/biblio/100270211', aliases: ['https://kokusho.nijl.ac.jp/biblio/100270211/1', 'https://kokusho.nijl.ac.jp/biblio/100270211/1?ln=ja', 'https://kokusho.nijl.ac.jp/biblio/100270211/manifest'], credit: 'allen', brief: '永禄二年本と収載語順をほぼ同じくする印度本系古写本。', sources: ['#1995 (玄晖allen)'], status: 'planned' }] },
    { title: '古本節用集（乾本）', lang: 'ja', desc: '室町末期成立のいろは引国語辞書群のうち、乾坤門から始まる乾本系諸本。近世節用集の祖となった。', credit: '小隹', editions: [
      { edition: '易林本（慶長二年・1597刊，日本古典全集複製，1929）', year: '1597', holder: NDL, href: ndl(1112421), brief: '乾本系の代表版本。近世節用集の祖となった。', status: 'planned' }] },
    { title: '温故知新書', by: '大伴広公', lang: 'ja', volumes: '3巻', desc: '文明十六年（1484）成立の国語辞書。語を五十音順に排列する。', sources: ['#zh (玄晖allen, 2026-12-18)', 'submission 5beaba7b (allen, 2026-12-18)'], credit: 'allen', editions: [
      { edition: '尊経閣叢刊（侯爵前田家育徳財団複製、1939、三冊、請求記号303-108）', holder: NDL, href: ndl(1144163), iiif: ndlIiif(1144163), volume_manifests: [ndlIiif(1144163), ndlIiif(1144167), ndlIiif(1144171)], links: [{ label: '上', href: ndl(1144163) }, { label: '中', href: ndl(1144167) }, { label: '下', href: ndl(1144171) }], aliases: [ndl(1144167), ndlIiif(1144167), ndl(1144171), ndlIiif(1144171)], volumes: '3冊', pageCount: 145, credit: 'allen', sources: ['#2735 (玄晖allen, 2026-12-18)'], status: 'planned' }] },
    { title: '合類節用集', by: '若耶三胤子', lang: 'ja', volumes: '8巻（10冊）', desc: '江戸前期・延宝八年（1680）刊の増補節用集。', sources: ['#2026 (玄晖allen)', '#2054 (玄晖allen)'], credit: 'allen', editions: [
      { edition: '延宝八年（1680）村上勘兵衛刊本（巻之一〜八，十冊，DIG-RKIL-10051）', year: '1680', holder: '立教大学池袋図書館', href: 'https://kokusho.nijl.ac.jp/biblio/300070548', aliases: ['https://kokusho.nijl.ac.jp/biblio/300070548/1', 'https://kokusho.nijl.ac.jp/biblio/300070548/manifest'], credit: 'allen', sources: ['#2026 (玄晖allen)', '#2054 (玄晖allen)'], status: 'planned' }] },
    { title: '和漢音釈書言字考節用集', by: '槙島昭武', lang: 'ja', volumes: '10巻', desc: '江戸中期・槙島昭武編の増補節用集（別名『合類大節用集』）。近世漢字字体と和訓を豊富に収める。', sources: ['#2025 (玄晖allen)', '#2054 (玄晖allen)'], credit: '小隹', editions: [
      { edition: '享保二年（1717）刊本（請求番号 208-0007）', year: '1717', holder: NAJ, href: naj(1226569), credit: 'allen', sources: ['#2025 (玄晖allen)', '#2054 (玄晖allen)'], status: 'planned' },
      { edition: '享保二年（1717）刊本（合類大節用集）', year: '1717', holder: '立教大学池袋図書館', href: 'https://kokusho.nijl.ac.jp/biblio/100296176', aliases: ['https://kokusho.nijl.ac.jp/biblio/100296176/manifest'], credit: '小隹', sources: ['#2054 (玄晖allen)'], status: 'planned' }] },
    { title: '色葉字類抄', by: '橘忠兼', lang: 'ja', volumes: '3巻', desc: '平安時代末期に橘忠兼が編纂したいろは引・意義分類併用の古辞書。前田本・黒川本などの三巻本系統を伝える。', sources: ['#1961 (玄晖allen)'], credit: 'allen', editions: [
      { edition: '前田本（尊経閣叢刊，三巻本存上下二冊・缺中巻）', holder: NDL, href: ndl(1885583), aliases: [ndl(1885605)], credit: 'allen', brief: '三巻本系統代表写本。', sources: ['#1961 (玄晖allen)'], status: 'planned' },
      { edition: '黒川本（日本古典全集，全三冊）', holder: NDL, href: ndl(3438233), aliases: [ndl(3438234), ndl(3438235)], credit: 'allen', brief: '三巻本系統の完本。', sources: ['#1961 (玄晖allen)'], status: 'planned' }] },
    { title: '新式 節用辞典', by: '山田武太郎', lang: 'ja', volumes: '1冊', desc: '明治中期のいろは引国語辞書。近代初期の漢字字体と仮名遣いを反映する。', credit: 'mkpoli', editions: [
      { edition: '春陽堂（1892）', year: '1892', holder: NDL, href: ndl(2938260), status: 'underway' }] },
    { title: '大字典', by: '上田萬年、岡田正之、飯島忠夫、榮田猛猪、飯田伝一', lang: 'ja', volumes: '1冊', desc: '大正六年（1917）啓成社刊の漢和字典。親字約一万四千九百字を部首順に収め、近代日本漢字字体の基準資料となった。', credit: 'mkpoli', editions: [
      { edition: '啓成社（1917）', year: '1917', holder: '', source: 'daijiten', status: 'published' }] },
    { title: '聚分韻略', by: '虎關師錬', lang: 'ja', volumes: '5巻', desc: '鎌倉時代後期に虎関師錬が編纂した漢詩作法用の韻書。韻目ごとに意義分類を施し、室町・江戸期に広く翻刻された。', credit: '小隹', editions: [
      { edition: '文明十三年（1481年）薩陽和泉莊本', year: '1481', holder: NDL, href: ndl(2532112), credit: '小隹', status: 'planned' },
      { edition: '延寶二年（1674年）洛下書林本', year: '1674', holder: '筑波大学附属図書館', href: 'https://kokusho.nijl.ac.jp/biblio/100334589/', credit: '小隹', status: 'planned' }] },
    { title: '音同', volumes: '1巻', desc: '西夏文同音字字典，按聲母九品編排，用於檢索西夏文字音與字形。', credit: 'mkpoli', editions: [
      { edition: '甲種本（Инв. № 207），《俄藏黑水城文獻》第7冊', holder: IOM, book: '音同（甲種本）', source: 'ecang-heishuicheng:inv-207', brief: '西夏刻本甲種，保留早期編排體例。', status: 'published' },
      { edition: '乙種本（Инв. № 208, 209, 4775），《俄藏黑水城文獻》第7冊', holder: IOM, book: '音同（乙種本）', source: 'ecang-heishuicheng:inv-208', brief: '西夏刻本乙種，合三件殘卷拼合。', status: 'published' }] },
    { title: '番漢合時掌中珠', by: '骨勒茂才', volumes: '1巻', desc: '西夏乾祐二十一年（1190）編纂的西夏文、漢文對照分類詞書，附漢字與西夏字雙向注音。', credit: 'Misura', editions: [
      { edition: '1924年羅福成手摹石印本（CNTS-00047969697）', year: '1924', holder: NLK, href: commons('CNTS-00047969697 番漢合時掌中珠.pdf'), sources: ['#2052'], status: 'planned' },
      { edition: '俄藏黑水城文獻本（IOM Tang 13，《俄藏黑水城文獻》冊10 pp. 1–37）', holder: IOM, sources: ['#2052'], status: 'planned' }] },
    { title: '龍龕手鏡', by: '釋行均', volumes: '4卷', desc: '遼統和十五年（997）成書的佛經音義字書，按部首與四聲排列，廣收俗體與異體字。', credit: '千千结', editions: [
      { edition: '高麗本（京城帝國大學法文學部影印，1928–1929，卷一・三・四）', holder: NDL, href: ndl(1194507), links: [{ label: '冊一／卷一（1928）', href: ndl(1194507) }, { label: '冊二／卷三・四（1929）', href: ndl(1194520) }], source: 'longkan-goryeo', credit: 'allen', brief: '高麗刻本保留原題《龍龕手鏡》，1928年影印卷一、1929年影印卷三・四，保留大量遼代俗字形。', sources: ['#2052'], status: 'published' },
      { edition: '宋刻本（四卷五冊，卷二配清初毛氏汲古閣影宋抄本，索書號09589）', year: '960/1279', holder: NLC, href: 'https://guji.nlc.cn/resource/resourceDetail?id=1011206&type=ziyuan', volumes: '5冊', source: 'longkan-song', brief: '避宋太祖祖父趙敬諱改題《龍龕手鑒》；國家珍貴古籍名錄號00354，23.8×33.5cm，10行，白口，左右雙邊。', sources: ['#2051', '#2052 (玄晖allen)', '#2271 (玄晖allen, 2026-12-15)'], status: 'published' },
      { edition: '宋高宗時浙江刻本（六冊，故善001281–001286）', year: '1127/1162', holder: NPM, source: 'longkan-npm', credit: 'allen', sources: ['#2052 (玄晖allen)', '#2150 (玄晖allen)'], status: 'published' },
      { edition: '増廣龍龕手鑑八卷（元和年間古活字印本，八冊，27.8×20.1cm，WA7-110）', year: '1615/1624', holder: NDL, href: ndl(2605561), iiif: ndlIiif(2544303), links: Array.from({ length: 8 }, (_, i) => ({ label: `冊${i + 1}`, href: ndl(2544303 + i) })), aliases: [ndlIiif(2544304), ndlIiif(2544305), ndlIiif(2544306), ndlIiif(2544307), ndlIiif(2544308), ndlIiif(2544309), ndlIiif(2544310)], credit: 'allen', sources: ['#2233'], status: 'planned' },
      { edition: '宋本（日本古典全集刊行會影印，1934）', year: '960/1279', holder: NDL, href: ndl(1126592), source: 'longkan-koten', status: 'published' },
      { edition: '(新修)龍龕手鑑（三冊，CNTS-00047969657）', year: '960/1279', holder: NLK, href: commons('CNTS-00047969657_1_(新修)龍龕手鑑.pdf'), volumes: '3冊', source: 'longkan-cnts', sources: ['#2230 (玄晖allen, 2026-12-15)', '牌記（掃描第3頁）: 上海涵芬樓景印江安傅氏雙鑑樓藏宋刊本，原書板高二十六公分寬十九公分'], status: 'published' },
      { edition: '彩繪舊抄本（四卷）', holder: '上海圖書館', href: commons('Shanghai_龍龕手鑑四卷.pdf'), source: 'longkan-shanghai', status: 'published' }] },
    { title: '改併五音類聚四聲篇海', by: '韓孝彥、韓道昭', volumes: '15卷', desc: '金代編纂的大型部首字書，分444部，以三十六字母統攝部首，收字逾五萬。', credit: '千千结', editions: [
      { edition: '泰和五音新改併類聚四聲篇 金崇慶間刊元修補本（故善004077-004086）', year: '1212/1213', holder: NPM, source: 'pianhai-npm-jin', credit: 'allen', brief: '金崇慶間刊本經元代修補，為現存早期善本。', status: 'published' },
      { edition: '元前至元間刊本', year: '1264/1294', holder: NCL, href: commons('NCL-01089 改併五音類聚四聲篇.pdf'), status: 'planned' },
      { edition: '明成化丁亥（1467）重刊本', year: '1467', holder: PKU, href: archive('02076727.cn'), status: 'planned' },
      { edition: '明成化丁亥（1467）至庚寅（1470）金臺大隆福寺集貲刊本（故善012372-012376）', year: '1467/1470', holder: NPM, credit: 'allen', brief: '明北京大隆福寺集貲重刻本，版面清晰。', source: 'pianhai-npm-chenghua', status: 'published' },
      { edition: '明成化內府刊本（故善012362-012371）', year: '1465/1487', holder: NPM, href: 'https://rarebooks-maps.npm.edu.tw/index.php?act=Display/image/159396mUPaYqf', credit: 'allen', brief: '明成化內府刊本，臺北故宮藏本闕卷首序文；另濰坊圖書館藏同版（國圖古籍資源庫1012419）。', sources: ['#3059 (玄晖allen, 2026-12-21)', 'Reference ID: 094265c9-7180-4769-b11b-fffd4b7a8e8c-改併五音類聚四聲篇.明成化內府刊本.故善012362-012371.pdf', 'Reference ID: c79adc96-9595-49ac-ace6-d309ee2b8518-篇海成化内府本原书与切框数据.zip', '中國國家圖書館古籍資源庫（濰坊圖書館藏本）: https://guji.nlc.cn/resource/resourceDetail?id=1012419&type=ziyuan'], source: 'pianhai-npm-neifu', status: 'published' },
      { edition: '明正德十年（1515）刊本（附正德十一年《切韻指南》）', year: '1515', holder: '京都大学人文科学研究所', href: 'http://kanji.zinbun.kyoto-u.ac.jp/db-machine/toho/html/A040menu.html', credit: 'allen', source: 'pianhai-zinbun-zhengde', status: 'published' },
      { edition: '明萬曆己丑（1589）重刊本（芝山開元寺）', year: '1589', holder: NDL, href: ndl(2552924), status: 'planned' },
      { edition: '明萬曆十七年（1589）刊本（近衛文庫）', year: '1589', holder: '京都大学附属図書館', href: 'https://rmda.kulib.kyoto-u.ac.jp/item/rb00008716', status: 'planned' }] },
    { title: '字學大全', by: '王三聘', volumes: '32卷', desc: '明嘉靖間陝西盩厔王三聘據《五音篇海》系統增訂重刊之大型字書，兼收篇海與切韻貫珠。', credit: 'allen', sources: ['#3163 (玄晖allen, 2026-12-14)'], editions: [
      { edition: '明嘉靖陝西刻本（國圖古籍資源庫1012130）', year: '1522/1566', holder: NLC, href: 'https://guji.nlc.cn/resource/resourceDetail?id=1012130&type=ziyuan', credit: 'allen', brief: '嘉靖間陝西覆刻《篇海》系統字書。', sources: ['#3163 (玄晖allen, 2026-12-14)'], status: 'planned' }] },
    { title: '新修累音引證群籍玉篇', by: '邢準', volumes: '30卷', desc: '金代改編本《玉篇》，增補引證群籍與累音注音。', credit: '千千结', editions: [
      { edition: '金刻本（中華再造善本影印）', year: '1115/1234', holder: ZHSY, href: commons('ZHSY000526 新修絫音引證群籍玉篇 十二冊 金邢準撰 金刻本.pdf'), source: 'yupian-jin', status: 'published' },
      { edition: '金刻本（十二冊，存二十九卷，國圖索書號11540，珍貴古籍00355）', year: '1115/1234', holder: NLC, source: 'yupian-jin-nlc', credit: 'allen', brief: '14行，小字雙行38字，白口，四周雙邊；存卷一至二十、二十二至三十，陳昂批註。國圖平台有一葉重複致缺一葉，可據中華再造善本補齊。', sources: ['#2273 (玄晖allen, 2026-12-14)'], status: 'published' }] },
    { title: '原本玉篇殘卷', by: '顧野王', volumes: '原30卷（殘存數卷）', desc: '南朝梁大同九年（543）顧野王原撰字書殘卷，今僅存日本古寫本數卷，保存大量六朝古訓與楷書字形。', credit: 'Syzygy', editions: [
      { edition: '續修四庫全書本（經部第228冊，影印東方文化叢書第六七卷，部分據古逸叢書本補配）', holder: '', credit: 'Syzygy', brief: '頁碼對照：早稻田大學藏唐寫本245–321、334–373；神宮廳庫延喜四年抄本455–567；高山寺唐寫本575–640；石山寺唐寫本641–672。黎本（古逸叢書覆刻）有改字與補刻「釆」字；羅振玉民國六年珂羅版僅收卷九崇蘭館藏本影抄，均作參照註記。', sources: ['#2316 (Syzygy, 2026-12-15)', 'Reference ID: c5d7ab32-7fd8-441f-b1b8-03c88acf92b6-原本玉篇殘卷（續四庫）.pdf'], status: 'planned' },
      { edition: '得能良介翻刻本（卷廿七，明治十六年・1883印刷局藏版，題箋「玉篇零本高山寺本」，34丁，R823-Ko11ウ）', year: '1883', holder: NDL, href: ndl(1087734), iiif: ndlIiif(1087734), pageCount: 37, credit: 'Syzygy', brief: '收卷廿七前半（系部「系」字至「孃」字），以照相法刊刻，底本為京都高山寺藏唐寫本（日本國寶）；NDL書目題「玉篇. 第27巻」，和裝（26cm）。', sources: ['#2317 (Syzygy, 2026-12-15)', '国立国会図書館デジタルコレクション, NDLBibID 000000547281, DOI 10.11501/1087734 (2026-12-15): https://dl.ndl.go.jp/pid/1087734'], status: 'planned' }] },
    { title: '像文玉篇', by: '釋慧力', volumes: '原30卷（殘存數片）', desc: '唐釋慧力增廣《玉篇》而成，原書已佚；呂浩（2025）據「標文示象」體例推定敦煌唐寫《玉篇》殘片當屬此書。', sources: ['#2581 (Syzygy, 2026-12-17)'], credit: 'Syzygy', editions: [
      { edition: 'S.6311 髟部殘片（貼於《善惡因果經》紙背）', holder: BL, credit: 'Syzygy', brief: '存髟部「翳」「鬚」二字；呂浩（2025）考與俄藏Дх.1399+2844屬同一寫本。', sources: ['#2581 (Syzygy, 2026-12-17)'], status: 'planned' },
      { edition: 'Дх.1399+2844 殘卷', holder: IOM, credit: 'Syzygy', brief: '存彡部、須部等二十餘行，背面為《論語・鄉黨》何晏集解。', sources: ['#2581 (Syzygy, 2026-12-17)'], status: 'planned' },
      { edition: '舊編國圖洪字第三十號殘片（現藏歷史博物館）', holder: '中國國家博物館', credit: 'Syzygy', brief: '高田時雄（2016）指出已不在國圖，《敦煌遺書總目索引新編》記為「空號，現存歷史博物館」，未見公開影印。', sources: ['#2581 (Syzygy, 2026-12-17)'], status: 'planned' }] },
    { title: '大廣益會玉篇', by: '顧野王撰、孫強增字、陳彭年等重修', volumes: '30卷', desc: '北宋大中祥符六年（1013）官修重訂本《玉篇》，分542部，為宋元明清最通行之部首字書。', credit: '千千结', editions: [
      { edition: '宋刊本（元版補刻，三冊，慶應斯道文庫影印）', year: '960/1279', holder: '宮内庁書陵部', href: 'https://db2.sido.keio.ac.jp/kanseki/bib_detail?bibid=043739', source: 'yupian-shoryobu', credit: 'allen', brief: '南宋寧宗時期浙刊本（元代補版），現存最早宋版系統之一。', status: 'published' },
      { edition: '宋刊本（殘本）', year: '960/1279', holder: NAJ, href: naj(3003219), iiif: 'https://www.digital.archives.go.jp/api/iiif/3218419/manifest.json', aliases: ['https://www.digital.archives.go.jp/api/iiif/3218801/manifest.json', 'https://www.digital.archives.go.jp/api/iiif/3218802/manifest.json'], pageCount: 176, credit: '千千结', brief: '內閣文庫藏宋刊殘本，缺卷缺頁且版面蟲蝕較重。', sources: ['玄晖allen (2026-12-15)', naj(3003219)], status: 'planned' },
      { edition: '欽定四庫全書薈要本（清乾隆間摛藻堂寫本影印，三十卷，七冊）', year: '1736/1795', holder: '', href: commons('玉篇卷一~卷三.pdf'), source: 'yupian-songben', sources: ['#1640 (玄晖allen)'], status: 'published' },
      { edition: '清康熙四十三年（1704）序張氏澤存堂刊本', year: '1704?', holder: '東京大學東洋文化研究所', href: commons('IOC.UTokyo-000112_大廣益會玉篇三十卷康熙四十三年序張氏澤存堂刊本_卷首.pdf'), source: 'yupian-zecuntang', credit: 'allen', brief: '張士俊澤存堂據宋本精刻，為清代以來最通行之定本。', status: 'published' },
      { edition: '元延祐二年（1315）圓沙書院刻本（索書號07319）', year: '1315', holder: NLC, href: commons('ZHSY000524 大廣益會玉篇 六冊 南朝·梁顧野生撰 唐孫強增字 宋陳彭年等重修 元延祐二年圓沙書院刻本.pdf'), source: 'yupian-yuan', totalVolumes: 30, brief: '元建陽圓沙書院刻本，三十卷俱用國圖彩色掃描；部分字頭尚待釋讀。', sources: ['#2288 (玄晖allen, 2026-12-14)', 'Reference ID: e25fb6c1-60d8-4999-be5d-a472c7489994-大广益会玉篇 三十卷 玉篇广韵指南 一卷 元延祐二至三年 圆沙书院 07319.zip'], status: 'underway' },
      { edition: '明宣德六年（1431）清江書堂刊本', year: '1431', holder: NDL, href: ndl(2592019), source: 'yupian-ming', status: 'published' },
      { edition: '明宣德十年（1435）圓沙書院覆元泰定二年刊本（三十卷，八冊）', year: '1435', holder: NCL, href: commons('NCL-00969 大廣益會玉篇.pdf'), source: 'yupian-ncl-yuansha', status: 'published' },
      { edition: '元詹氏進德書堂刻本（三十卷，附玉篇廣韻指南一卷，有抄配，索書號10506）', year: '1271/1368', holder: NLC, href: 'https://guji.nlc.cn/resource/resourceDetail?id=1011118&type=ziyuan', volumes: '4冊', credit: 'allen', brief: '國家珍貴古籍名錄號07009；12行20字，小字雙行28字，黑口，四周雙邊；17.6×30.3cm；清袁芳瑛跋，董文渙、於騰題款。', sources: ['#2652 (allen, 2026-12-17)', '#2701 (allen, 2026-12-18)', 'Reference ID: 84b5f40e-6fd5-487c-8bac-ed5bfba9fcb3-大广益会玉篇 三十卷 玉篇广韵指南 一卷 元 詹氏进德书堂 10506.zip'], status: 'planned' },
      { edition: '明正德十四年（1519）詹氏進德堂刊後代修補本（三十卷，四冊，索書號110.2 00970）', year: '1519', holder: NCL, href: commons('NCL-00970 大廣益會玉篇.pdf'), brief: '卷首附《玉篇廣韻指南》；卷末有清陸心源癸酉仲冬手書題記，記明萬曆間詹氏購舊板補刻印行，惜妄改篇題、誤舛不一。', sources: ['#2652 (allen, 2026-12-17)'], status: 'planned' },
      { edition: '明司禮監刊本（三十卷，十冊，故善012346-012353）', year: '1368/1644', holder: NPM, href: 'https://rarebooks-maps.npm.edu.tw/index.php?act=Display/image/159394rBQsGTe', brief: '明代內府司禮監刻本，字大行疏，刻工精整。', credit: 'allen', sources: ['#zh (allen, 2026-12-20)', '#2907 (allen, 2026-12-20)', 'Reference ID: 00fbea1d-a383-459d-b119-397bbb4072bc-大广益会玉篇 明司礼监刊本 故善012346-012353.zip'], status: 'underway' }] },
    { title: '倭玉篇', lang: 'ja', volumes: '3巻', desc: '『大広益会玉篇』を母胎に室町時代から江戸前期にかけて日本で独自に発展した部首別漢和辞書（別称『和玉篇』『篇目次第』）。音訓・国字・中世以降の通行字体を豊富に伝える。', credit: '千千结', editions: [
      { edition: '篇目次第（室町写本，十一冊，請求番号 特094-0001）', year: '1336/1573', holder: NAJ, href: commons('NAJDA-特094-0001 篇目次第1.pdf'), aliases: Array.from({ length: 10 }, (_, i) => commons(`NAJDA-特094-0001 篇目次第${i + 2}.pdf`)), credit: 'allen', brief: '《倭玉篇》系統の重要室町写本。', status: 'planned' },
      { edition: '米沢文庫本 和玉篇（室町末期〜江戸初期写本，2巻1冊，98丁，米沢善本180）', year: null, holder: '市立米沢図書館', href: 'https://www.library.yonezawa.yamagata.jp/dg/AA180.html', credit: 'allen', brief: '室町末期から江戸初期の写本（「米沢蔵書」印）。字音を右傍、和訓を下に片仮名で並記する。', sources: ['#1999 (玄晖allen)'], status: 'planned' },
      { edition: '慶長古活字版 和玉篇（三巻三冊，WA7-13）', year: '1596/1615', holder: NDL, href: ndl(2543703), aliases: [ndl(2543704), ndl(2543705)], status: 'planned' },
      { edition: '慶長十五年（1610）刊本（三巻三冊，請求番号 特115-0013）', year: '1610', holder: NAJ, href: commons('NAJDA-特115-0013 倭玉篇1.pdf'), iiif: 'https://www.digital.archives.go.jp/api/iiif/1271653/manifest.json', aliases: [commons('NAJDA-特115-0013 倭玉篇2.pdf'), commons('NAJDA-特115-0013 倭玉篇3.pdf')], credit: 'allen', status: 'planned' },
      { edition: '慶長十八年（1613）刊本（三巻）', year: '1613', holder: '西尾市岩瀬文庫', href: 'https://kokusho.nijl.ac.jp/biblio/100067284/', status: 'planned' },
      { edition: '寛永七年（1630）杉田良庵玄与刊本（京都刊，小泉吉永旧蔵）', year: '1630', holder: '国文学研究資料館', href: 'https://kokusho.nijl.ac.jp/biblio/100276421/', status: 'planned' },
      { edition: '江戸前期刊本 倭玉篇（三巻，WB1-5）', year: '1603/1868', holder: NDL, href: ndl(2532372), status: 'planned' },
      { edition: '延宝二年（1674）松会刊 新刊画引和玉篇（三巻，わ813-31）', year: '1674', holder: NDL, href: ndl(13392541), brief: '画引索引を備えた江戸前期刊本。', status: 'planned' }] },
    { title: '增續大廣益會玉篇大全', by: '毛利貞斎', lang: 'ja', volumes: '10巻（首1巻，12冊）', desc: '元禄四年（1691）毛利貞斎が『大広益会玉篇』に音訓・増字を施して編纂した江戸期の代表的漢和字典。干支題簽十二冊本として広く翻刻された。', credit: 'allen', editions: [
      { edition: '安永九年（1780）浪速書林刊本（會玉篇大全）', year: '1780', holder: '高知県立高知城歴史博物館', href: 'https://kokusho.nijl.ac.jp/biblio/100064614/', status: 'planned' },
      { edition: '天保五年（1834）刊本', year: '1834', holder: '筑波大学附属図書館', href: 'https://kokusho.nijl.ac.jp/biblio/100334604/', status: 'planned' }] },
    { title: '日本大玉篇', by: '石川鴻斎', lang: 'ja', volumes: '3巻（上・中・下）', desc: '明治二十四年（1891）石川鴻斎編・博文館刊の漢和字典（『増訂篆文詳註 日本大玉篇』）。篆文・字音・詳註を併録し近代初期の漢字字体を伝える。', credit: 'allen', editions: [
      { edition: '明治二十四年（1891）銅版 篆文詳註日本大玉篇（請求番号 199-0391，全3冊）', year: '1891', holder: NAJ, href: 'https://www.digital.archives.go.jp/item/4984644', iiif: 'https://www.digital.archives.go.jp/api/iiif/4984644/manifest.json', aliases: ['https://www.digital.archives.go.jp/api/iiif/4984645/manifest.json', 'https://www.digital.archives.go.jp/api/iiif/4984646/manifest.json'], credit: 'allen', sources: ['#1963 (玄晖allen)'], status: 'planned' },
      { edition: '早稲田大学図書館蔵本（ホ04 01805，全3冊）', year: '1891', holder: WUL, href: commons('WUL-ho04 01805 日本大玉篇 1.pdf'), sources: ['早稲田大学図書館書誌: 東京 : 博文館, 明治24[1891]'], status: 'planned' }] },
    { title: '改正増補新撰字林玉篇', by: '橋爪貫一', lang: 'ja', desc: '明治期に橋爪貫一が編纂した字林・玉篇系の漢和字典。', sources: ['#2004 (千千结)'], credit: '千千结', editions: [
      { edition: '明治間刊本', year: '1868/1912', holder: NAJ, href: naj(1236681), credit: '千千结', sources: ['#2004 (千千结)', '#2330 (玄晖allen, 2026-12-15)'], status: 'planned' }] },
    { title: '広益字林大成', by: '赤沢常道', lang: 'ja', desc: '明治期に赤沢常道が編纂した字林系の漢和字典。', sources: ['#2004 (千千结)'], credit: '千千结', editions: [
      { edition: '明治間刊本', year: '1868/1912', holder: NAJ, href: naj(1236685), iiif: 'https://www.digital.archives.go.jp/api/iiif/5237108/manifest.json', aliases: ['https://www.digital.archives.go.jp/api/iiif/5237109/manifest.json', 'https://www.digital.archives.go.jp/api/iiif/5237110/manifest.json', 'https://www.digital.archives.go.jp/api/iiif/5237111/manifest.json', 'https://www.digital.archives.go.jp/api/iiif/5237112/manifest.json'], pageCount: 560, credit: '千千结', sources: ['#2004 (千千结)', '玄晖allen (2026-12-15)'], status: 'planned' }] },
    { title: '四声音訓明治字林玉篇大成', by: '飯沼守一', lang: 'ja', desc: '明治期に飯沼守一が編纂した四声・音訓併載の漢和字典。', sources: ['#2004 (千千结)'], credit: '千千结', editions: [
      { edition: '明治間刊本', year: '1868/1912', holder: NAJ, href: naj(1236682), iiif: 'https://www.digital.archives.go.jp/api/iiif/1236682/manifest.json', pageCount: 520, credit: '千千结', sources: ['#2004 (千千结)', '玄晖allen (2026-12-15)'], status: 'planned' }] },
    { title: '類篇', by: '司馬光等', volumes: '45卷（目錄1卷）', desc: '北宋治平三年（1066）成書的官修字書，與《集韻》相表裏，依《說文》540部編排，收字三萬餘。', credit: '千千结', editions: [
      { edition: '明鈔本（故善014139-014145）', year: '1368/1644', holder: NPM, volumes: '7冊', pageCount: 1127, source: 'leipian-npm', credit: 'Syzygy', brief: '明影鈔本，有三百餘處剜改；馮先思（2021）認為剜改出自清人，底本是明代宮廷所藏金刻本。', sources: ['#3162 (玄晖allen, 2026-12-06)', '馮先思《臺北故宮藏明鈔本〈類篇〉考略》，《文獻語言學》第十二輯（中華書局，2021），https://mp.weixin.qq.com/s/-5iTFATfbPCh1nwEfEZgtg'], status: 'published' },
      { edition: '清初毛氏汲古閣影宋抄本（中華再造善本影印）', year: '1644/1911', holder: '上海圖書館', source: 'leipian-zhsy', brief: '上海圖書館藏本的影印，首葉徐乃昌題記與藏印相同。', sources: ['首葉題記與藏印比對（ZHSY100362、Commons Shanghai 類篇十五卷.pdf，2026-12-29）', '馮先思《臺北故宮藏明鈔本〈類篇〉考略》，《文獻語言學》第十二輯（中華書局，2021），https://mp.weixin.qq.com/s/-5iTFATfbPCh1nwEfEZgtg'], status: 'published' },
      { edition: '清康熙四十五年（1706）揚州詩局刻本', year: '1706', holder: '天津圖書館', href: commons('NLC892-GBZX0301012293-286461 類篇四十五卷 十卷 第1冊.pdf'), source: 'leipian-qing', credit: 'allen', brief: '曹寅揚州詩局刻本，清代通行本之祖；馮先思（2021）認為底本是明鈔本。', sources: ['馮先思《臺北故宮藏明鈔本〈類篇〉考略》，《文獻語言學》第十二輯（中華書局，2021），https://mp.weixin.qq.com/s/-5iTFATfbPCh1nwEfEZgtg'], status: 'published' },
      { edition: '清康熙四十五年（1706）揚州詩局刻本（二十四冊）', year: '1706', holder: NAJ, href: commons('NAJDA-278-0093_類篇1.pdf'), source: 'leipian-naj', status: 'published' },
      { edition: '清光緒二年（1876）歸安姚覲元川東官舍刻本', year: '1876', holder: NLC, href: archive('nlc-892-312002104694-328181'), source: 'leipian-guangxu', status: 'published' },
      { edition: '清初毛氏汲古閣影宋抄本（十五卷，上海圖書館藏）', year: '1644/1911', holder: '上海圖書館', href: commons('Shanghai 類篇十五卷.pdf'), source: 'leipian-shanghai', brief: '首葉徐乃昌題記稱「汲古閣毛氏精景寫宋本」「怡府藏書」。', sources: ['#zh (千千结, 2026-12-19)', '#zh (玄晖allen, 2026-12-19)', '馮先思《臺北故宮藏明鈔本〈類篇〉考略》，《文獻語言學》第十二輯（中華書局，2021），https://mp.weixin.qq.com/s/-5iTFATfbPCh1nwEfEZgtg', 'Reference ID: 47787c6a-d8de-41d5-b9e1-f9fd61846993-类篇十五卷 清抄本 汲古阁影宋抄本 829142-63.zip'], status: 'published' }] },
    { title: '切韻', by: '陸法言', volumes: '5卷', desc: '隋仁壽元年（601）成書的中古音韻書，原書已佚，今存敦煌唐寫本殘卷。', credit: 'mkpoli', editions: [
      { edition: 'S.2071（切三）', holder: BL, href: 'https://idp.bl.uk/collection/7F4760132FFA4017ABBD62A5572DBDAF/', iiif: 'https://data.idp.bl.uk/iiif/3/manifest/7F4760132FFA4017ABBD62A5572DBDAF', sources: ['#2332 (玄晖allen, 2026-12-15)'], status: 'planned' },
      { edition: 'S.2055（切二）', holder: BL, status: 'planned' },
      { edition: 'P.2017', holder: BNF, href: 'https://gallica.bnf.fr/ark:/12148/btv1b8300638b', status: 'planned' }] },
    { title: '刊謬補缺切韻', by: '王仁昫', volumes: '5卷', desc: '唐神龍二年（706）王仁昫增訂本《切韻》，為現存最完整之唐寫本《切韻》系韻書。', credit: 'mkpoli', editions: [
      { edition: 'P.2011（王一）', holder: BNF, href: 'https://gallica.bnf.fr/ark:/12148/btv1b8300232g', iiif: 'https://gallica.bnf.fr/iiif/ark:/12148/btv1b8300232g/manifest.json', sources: ['#2333 (玄晖allen, 2026-12-15)'], status: 'planned' },
      { edition: '裴務齊正字本（王二）', holder: PM, status: 'planned' },
      { edition: '宋濂跋本（王三）', holder: PM, href: 'https://github.com/nk2028/tshet-uinh-images/tree/main/王三/蘇教版', source: 'qieyun-wangsan-gugong', brief: '故宮藏唐寫全本，首尾完具，字體工整。', status: 'published' }] },
    { title: '唐韻', by: '孫愐', volumes: '5卷', desc: '唐天寶十載（751）孫愐增修之《切韻》系韻書，原書已佚，今存蔣斧舊藏唐寫本去・入聲殘卷。', sources: ['#2578 (千千结, 2026-12-17)'], credit: '千千结', editions: [
      { edition: '蔣斧舊藏唐寫本殘卷（王國維跋，國圖影印本 A02143）', year: '618/907', holder: NLC, href: commons('NLC892-412000002838-151823 唐寫本唐韻殘卷.pdf'), pageCount: 52, credit: '千千结', brief: '存去聲殘部及入聲全卷，每葉23行，有直格。', sources: ['#2578 (千千结, 2026-12-17)'], status: 'planned' },
      { edition: '蔣斧舊藏唐寫本殘卷（清光緒三十四年〔1908〕影印本）', year: '618/907', holder: '國家哲學社會科學文獻中心', href: commons('NCPSSD-70065175 唐寫本唐韻不分卷 第一册.pdf'), pageCount: 53, credit: '千千结', sources: ['#2578 (千千结, 2026-12-17)'], status: 'planned' }] },
    { title: '廣韻', by: '陳彭年、丘雍等', volumes: '5卷', desc: '北宋景德四年（1007）勅修、大中祥符元年（1008）頒行之官修韻書，分206韻，收字26,194。', credit: '千千结', editions: [
      { edition: '北宋殘本（黑水城文獻）', year: '960/1127', holder: IOM, credit: 'Syzygy', status: 'planned' },
      { edition: '南宋高宗時期刊本', year: '1127/1162', holder: '静嘉堂文庫', credit: 'Syzygy', brief: '南宋早期獨立宋本見證。', status: 'planned' },
      { edition: '南宋高宗紹興間刊本（存三卷：卷一・二・四，國圖藏11277）', year: '1131/1162', holder: NLC, href: 'https://guji.nlc.cn/resource/resourceDetail?id=1011109&type=ziyuan', volumes: '3冊', source: 'guangyun-shaoxing', credit: 'allen', brief: '國家珍貴古籍名錄號11432；10行20字，小字雙行26–27字，白口，左右雙邊；19.2×28.9cm；沈曾植題詩。', sources: ['#2023 (玄晖allen)', '#2335 (玄晖allen, 2026-12-15)'], status: 'published' },
      { edition: '元泰定二年（1325）圓沙書院刻本（五卷，五冊，善0175）', year: '1325', holder: '山東省圖書館', href: 'https://guji.nlc.cn/resource/resourceDetail?id=1402007&type=ziyuan', volumes: '5冊', credit: 'allen', brief: '國家珍貴古籍名錄號00371；半葉十二行，行字不等，細黑口，四周雙邊。', sources: ['#zh (玄晖allen, 2026-12-19)', '#2762', 'Reference ID: b3f32192-19b0-4e23-a961-6751fb35154f-广韵 五卷 元泰定二年圆沙书院刻本 山东省图书馆 善0175.zip'], status: 'planned' },
      { edition: '明刊本（五卷，五冊，請求番号経044-0011）', year: '1368/1644', holder: NAJ, href: naj(1071823), iiif: 'https://www.digital.archives.go.jp/api/iiif/4755085/manifest.json', aliases: ['https://www.digital.archives.go.jp/api/iiif/4755086/manifest.json', 'https://www.digital.archives.go.jp/api/iiif/4755087/manifest.json', 'https://www.digital.archives.go.jp/api/iiif/4755088/manifest.json', 'https://www.digital.archives.go.jp/api/iiif/4755089/manifest.json'], volumes: '5冊', pageCount: 262, credit: '千千结', brief: '紅葉山文庫舊藏；館方著錄「刊本：明」。', sources: ['#zh (千千结, 2026-12-19)', 'submission 4b34d470 (qqj-jj, 2026-12-18)'], status: 'planned' },
      { edition: '清康熙四十三年（1704）序張氏澤存堂刊本', year: '1704?', holder: '東京大學東洋文化研究所', href: commons('IOC.UTokyo-000145 廣韻五卷康熙四十三年序張氏澤存堂刊本 卷首.pdf'), source: 'guangyun-ioc', brief: '據南宋繁本系統精刻。', status: 'published' },
      { edition: '清康熙四十五年（1706）揚州使院刻楝亭五種本（楝亭本）', year: '1706', holder: '', credit: '小隹', brief: '曹寅揚州使院《楝亭五種》刻本，前四卷據宋略注本、卷五配詳注本。', sources: ['#zh (小隹, 2026-12-17)'], status: 'planned' },
      { edition: '清光緒十年（1884）遵義黎氏《古逸叢書》覆宋本《重修廣韻》（五卷，校札一卷）', year: '1884', holder: '', href: commons('SSID-12339033 古逸叢書 （宋）廣韻 24.pdf'), aliases: [commons('SSID-12339034 古逸叢書 （宋）廣韻 25.pdf')], pageCount: 574, credit: 'mkpoli', brief: '封面題「覆宋本重修廣韻」，附〈宋本廣韻校札〉；《古逸叢書》之十二。', sources: ['#2931 (mkpoli, 2026-12-20)'], status: 'planned' },
      { edition: '清光緒十年（1884）遵義黎氏《古逸叢書》覆元泰定本《廣韻》（五卷）', year: '1884', holder: '', href: commons('SSID-12339035 古逸叢書 （元）廣韻 26.pdf'), aliases: [commons('SSID-12339036 古逸叢書 （元）廣韻 27.pdf')], pageCount: 376, credit: 'mkpoli', brief: '據元泰定二年（1325）圓沙書院刊本覆刻，封面題「覆元泰定本廣韻」；《古逸叢書》之十三。', sources: ['#2931 (mkpoli, 2026-12-20)'], status: 'planned' },
      { edition: '清康熙四十三年（1704）序張氏澤存堂刊本（韻典網照片）', year: '1704?', holder: WUL, href: commons('WUL-ho04 01757 廣韻 1.pdf'), aliases: [commons('WUL-ho04 01757 廣韻 2.pdf'), commons('WUL-ho04 01757 廣韻 3.pdf'), commons('WUL-ho04 01757 廣韻 4.pdf'), commons('WUL-ho04 01757 廣韻 5.pdf')], source: 'guangyun-photographs', brief: '韻典網照片出自早稲田大学図書館藏本，請求番号ホ04 01757（WUL-ho04 01757），五冊；維基共享有全五冊掃描（WUL-ho04 01757 廣韻 1–5.pdf）。', status: 'published' },
      { edition: '大宋重修廣韻 宋刊本', year: '960/1279', holder: NDL, href: ndl(2545272), source: 'guangyun-song', brief: '日本國會圖書館藏宋刊中箱本。', status: 'published' },
      { edition: '鉅宋廣韻 宋乾道五年（1169）建寧府黃三八郎刻本（中華再造善本影印，卷四配元刻本）', year: '1169', holder: '上海圖書館', href: commons('ZHSY000074 鉅宋廣韻五卷 (宋)陳彭年等 撰 宋乾道五年建寧府黃三八郎刻本.pdf'), source: 'guangyun-jusong', brief: '南宋建陽略注本代表，卷四以元刻本配補。', status: 'published' },
      { edition: '鉅宋廣韻 宋乾道五年（1169）建寧府黃三八郎刻本', year: '1169', holder: '国立公文書館（内閣文庫）', href: 'https://www.digital.archives.go.jp/file/2324014', volumes: '5冊', pageCount: 194, source: 'guangyun-naj', brief: '內閣文庫藏完本；另收玄晖allen人工校對切框數據（194頁正文、25,333字頭、25,232字條）。', sources: ['#3162 (玄晖allen, 2026-12-20)'], status: 'published' },
      { edition: '大宋重修廣韻（四庫全書本，五卷）', year: '1780', holder: '', href: commons('重修廣韻卷一.pdf'), source: 'guangyun-chongxiu', sources: ['書前提要（掃描第7頁）: 乾隆四十五年六月恭校上', '#1735'], status: 'published' },
      { edition: '原本廣韻（四庫全書本，五卷）', year: '1780', holder: '', href: commons('原本廣韻卷一.pdf'), source: 'guangyun-siku', brief: '四庫全書所收略注本系統，題《原本廣韻》。', sources: ['書前提要（掃描第8頁）: 乾隆四十五年二月初二日恭校上', '#1623 (玄晖allen)'], status: 'published' }] },
    { title: '集韻', by: '丁度等', volumes: '10卷', desc: '北宋景祐四年（1037）奉勅編纂、治平四年（1067）刊行的大型官修韻書，收字逾五萬，廣收異體。', credit: '千千结', editions: [
      { edition: '宋刻本（十卷十冊，索書號12357）', year: '960/1279', holder: NLC, href: 'https://guji.nlc.cn/resource/resourceDetail?id=1011216&type=ziyuan', volumes: '10冊', source: 'jiyun-song', brief: '國家珍貴古籍名錄號00375，10行，大小字不等，白口，左右雙邊；國圖藏南宋刻本，現存最早完整宋版見證之一。', sources: ['#2271 (玄晖allen, 2026-12-15)', '#2700 (allen, 2026-12-18)', 'Reference ID: d846bf5f-0805-4ecf-87cb-141a37998ea0-集韵 十卷 宋 12357.zip'], status: 'published' },
      { edition: '宋刻金州本', year: '960/1279', holder: '宮内庁書陵部', href: 'https://db2.sido.keio.ac.jp/kanseki/bib_detail?bibid=006679', credit: 'Syzygy', brief: '慶應斯道文庫著錄之宋刻金州本。', status: 'planned' },
      { edition: '宋明州刻本（南宋初年刻本，十卷十冊，索書號863326-35）', year: '1127/1279', holder: '上海圖書館', href: 'https://gj.library.sh.cn/org/info/shl?uri=http://data.library.sh.cn/gj/resource/instance/vdujma85yq9uqfll', volumes: '10冊', credit: 'allen', brief: '南宋中期修補印本，11行約20餘字，白口左右雙邊，版心下記刻工；虞山錢曾遵王、翁斌孫等遞藏。', sources: ['#2597 (allen, 2026-12-17)', 'Reference ID: 1b46fee3-1a53-42eb-847a-d83b4df14b44-集韵十卷 南宋初年刻本 863326-35.zip'], status: 'planned' },
      { edition: '清初錢曾述古堂影宋抄本（十卷十冊，索書號828866-75）', year: '1644/1911', holder: '上海圖書館', volumes: '10冊', credit: 'allen', brief: '11行23字，黑格，17.7×24.6cm；欄外上方題「虞山錢遵王述古堂藏書」，結一廬、朱澂等遞藏。', sources: ['#zh (allen, 2026-12-17)', 'Reference ID: 7619863f-c751-455a-a74b-26c0530fb2b8-集韵十卷 清初抄本 828866-75.zip'], status: 'planned' },
      { edition: '清影宋抄本', year: '1644/1911', holder: '天一閣博物院', href: commons('Tianyige-330000-1705-0000003 集韻十卷 宋丁度等脩定 清影宋抄本.pdf'), source: 'jiyun-tianyige', credit: 'allen', status: 'published' },
      { edition: '清康熙四十五年（1706）揚州使院刊本（十卷，請求番號ホ04 00021）', year: '1706', holder: WUL, href: commons('WUL-ho04_00021 集韻 01.pdf'), source: 'jiyun-wul', credit: 'allen', brief: '曹寅揚州使院刻本，為清代以後最通行之本。', status: 'published' }] },
    { title: '集韻考正', by: '方成珪', volumes: '10卷', desc: '清道光間方成珪校勘《集韻》諸本訛脫而成之考訂專著。', sources: ['#2019 (千千结)', '#2479 (千千结, 2026-12-16)'], credit: '千千结', editions: [
      { edition: '清光緒五年刊本（十卷）', year: '1879', holder: '', credit: '千千结', sources: ['#2019 (千千结)', '#2479 (千千结, 2026-12-16)'], status: 'planned' }] },
    { title: '改併五音集韻', by: '韓道昭', volumes: '15卷', desc: '金崇慶元年（1212）成書的韻書，將《廣韻》206韻併為160韻，並依三十六字母次序重編韻目小韻。', credit: '千千结', editions: [
      { edition: '金崇慶元年（1212）荊珍刻本', year: '1212', holder: NLC, href: commons('NLC892-412004000251-401912 崇慶新雕改併五音集韻 十五卷 第1冊.pdf'), source: 'wuyin-jiyun-jin', brief: '金代初刻系統，珍貴早期見證。', status: 'published' },
      { edition: '元前至元二十六年（1289）琴臺張仁刊本', year: '1289', holder: NCL, href: commons('NCL-01097 改併五音集韻.pdf'), source: 'wuyin-jiyun-yuan', status: 'published' },
      { edition: '明成化六年至七年（1470–1471）金臺大隆福寺刊本', year: '1470/1471', holder: NCL, href: commons('NCL-01099 改併五音集韻.pdf'), source: 'wuyin-jiyun-ming', status: 'published' },
      { edition: '明成化間金臺大隆福寺集貲刊本（故善012377-012381）', year: '1465/1487', holder: NPM, source: 'wuyin-jiyun-npm-chenghua', credit: 'allen', status: 'published' },
      { edition: '明正德十年（1515）刊本（篇韻合訂）', year: '1515', holder: '京都大学人文科学研究所', href: 'http://kanji.zinbun.kyoto-u.ac.jp/db-machine/toho/html/A040menu.html', credit: 'Syzygy', sources: ['#2244 (Syzygy, 玄晖allen, 2026-12-13)'], status: 'planned' },
      { edition: '明萬曆刊本', year: '1573/1620', holder: NAJ, href: naj(1071824), credit: 'allen', sources: ['#2022 (玄晖allen)'], status: 'planned' }] },
    { title: '古今字韻全書集韻', by: '韓道昭', volumes: '15卷', desc: '金韓道昭《改併五音集韻》之明刻別題本，分15卷，依三十六字母編次韻目小韻。', sources: ['#2091 (Syzygy, 千千结)'], credit: 'Syzygy', editions: [
      { edition: '明刊本（十五卷十冊，紅葉山文庫舊藏，請求番號 経044-0015）', year: '1368/1644', holder: NAJ, href: naj(1071826), iiif: 'https://www.digital.archives.go.jp/api/iiif/2318507/manifest.json', credit: 'Syzygy', sources: ['#2091 (Syzygy, 千千结)'], status: 'planned' }] },
    { title: '古今韻會舉要', by: '黃公紹編、熊忠舉要', volumes: '30卷', desc: '元大德元年（1297）熊忠刪節黃公紹《古今韻會》而成，分107韻，以字母韻攝系統反映宋末元初語音。', credit: '千千结', editions: [
      { edition: '元刊本', year: '1271/1368', holder: NAJ, href: naj(3003216), brief: '內閣文庫藏元刊本，可與國圖元刻本、臺圖明覆元刊本三本對校版式與字頭。', sources: ['#1846 (玄晖allen, Syzygy)'], status: 'planned' },
      { edition: '元刻本（三十卷，附禮部韻略七音三十六母通考一卷，三十二冊，索書號00863）', year: '1271/1368', holder: NLC, href: 'https://guji.nlc.cn/resource/resourceDetail?id=1011219&type=ziyuan', volumes: '32冊', source: 'yunhui-zhsy', totalVolumes: 30, brief: '國家珍貴古籍名錄號00385，15.5×23.7cm，8行，小字雙行23字，黑口，左右雙邊；目前已切29卷，尚缺卷三十及全卷補齊。', sources: ['#1846 (Syzygy)', '#2271 (玄晖allen, 千千结, 2026-12-15)'], status: 'underway' },
      { edition: '明覆元刊本（二十二冊）', year: '1368/1644', holder: NCL, href: commons('NCL-01113_01_古今韻會舉要.pdf'), source: 'yunhui-ncl', totalVolumes: 30, brief: '臺圖藏明覆元刊本，目前已切29卷，尚缺卷三十及全卷補齊。', sources: ['#1846 (Syzygy, 玄晖allen)'], status: 'underway' }] },
    { title: '古今韻會舉要小補', by: '方日升', volumes: '30卷', credit: '千千结', sources: ['#2231 (千千结)'], desc: '明萬曆間方日升撰。增補元熊忠《古今韻會舉要》之音義與字例。', editions: [
      { edition: 'CADAL掃描分冊本', year: '1606?', holder: '', href: commons('CADAL02046483 古今韻會舉要小補（一）.djvu'), credit: '千千结', sources: ['#2231 (千千结)', '周士顯《韻會小補引》（掃描第33頁）: 爲梓於建昜……萬曆丙午上元日雲杜周士顯書於建昜之日涉園'], status: 'planned' }] },
    { title: '韻補', by: '吳棫', volumes: '5卷', credit: '千千结', sources: ['#2231 (千千结)'], desc: '南宋吳棫撰，五卷。中國最早系統考訂古韻通轉之專書。', editions: [
      { edition: '宋刻本', year: '960/1279', holder: NLC, href: 'http://read.nlc.cn/allSearch/searchDetail?searchType=10024&showType=1&indexName=data_892&fid=0117', credit: '千千结', sources: ['#2231 (千千结)', '玄晖allen (2026-12-15)'], status: 'planned' }] },
    { title: '增修互注禮部韻略', by: '毛晃增注、毛居正校勘重增', volumes: '5卷', desc: '南宋紹興間毛晃據《禮部韻略》增注、子毛居正重增，為宋元科舉與音韻考據要籍。', credit: 'allen', editions: [
      { edition: '宋刻本（線善754016-21）', year: '960/1279', holder: '上海圖書館', credit: 'Syzygy', brief: '宋杭州刻元公文紙印本（五卷六冊）。', sources: ['#1725 (Syzygy)', '#2054 (玄晖allen)'], status: 'underway' },
      { edition: '元至正十五年（1355）刊本（五卷）', year: '1355', holder: NAJ, href: commons('NAJDA-別049-0003 増修互註礼部韻略 巻1.pdf'), status: 'planned' }] },
    { title: '附釋文互註禮部韻略', by: '宋 丁度等', volumes: '五卷，附韻略條式一卷', desc: '宋代官修韻書《禮部韻略》的附釋文互註本，五卷，並附《韻略條式》一卷。', credit: 'allen', sources: ['#3228 (allen, 2026-12-23)'], editions: [
      { edition: '宋紹定三年（1230）刻本（五卷，韻略條式一卷，六冊）', year: '1230', holder: NLC, href: 'https://guji.nlc.cn/resource/resourceDetail?id=1011217&type=ziyuan', volumes: '6冊', brief: '國家珍貴古籍名錄號00380，索書號06589；10行，大小字不等，小字雙行33～34字，白口，左右雙邊，23.9×36.0cm。', credit: 'allen', sources: ['#3228 (allen, 2026-12-23)'], status: 'planned' },
      { edition: '清光緒二年（1876）川東官舍刻本（五冊）', year: '1876', holder: '早稻田大學圖書館', href: commons('WUL-ho04 00047 附釋文互註禮部韻略 1.pdf'), aliases: [commons('WUL-ho04 00047 附釋文互註禮部韻略 2.pdf'), commons('WUL-ho04 00047 附釋文互註禮部韻略 3.pdf'), commons('WUL-ho04 00047 附釋文互註禮部韻略 4.pdf'), commons('WUL-ho04 00047 附釋文互註禮部韻略 5.pdf')], links: [1, 2, 3, 4, 5].map(n => ({ label: `冊${n}`, href: commons(`WUL-ho04 00047 附釋文互註禮部韻略 ${n}.pdf`) })), volumes: '5冊', brief: '索書號ホ04 00047。', credit: 'allen', sources: ['#3228 (allen, 2026-12-23)'], status: 'planned' },
      { edition: '《四部叢刊續編》影印本（三冊）', year: '960/1279', holder: '', href: commons('Sibu Congkan Xubian075-闕名-附釋文互註禮部韻略-3-1.djvu'), aliases: [commons('Sibu Congkan Xubian076-闕名-附釋文互註禮部韻略-3-2.djvu'), commons('Sibu Congkan Xubian077-闕名-附釋文互註禮部韻略-3-3.djvu')], volumes: '3冊', credit: 'allen', sources: ['#3228 (allen, 2026-12-23)', '牌記（掃描第3頁）: 上海涵芬樓景印常熟瞿氏鐵琴銅劍樓藏宋刊本'], status: 'planned' }] },
    { title: '重校經史海篇直音', volumes: '10卷', desc: '明代直音系海篇類字書，據明成化本《改併四聲篇海》改編而成，卷首〈背篇列部之字〉與〈重編增改雜部〉猶保留聲類標記。', sources: ['#2147 (大岩本幸次 2004)', '#2622 (郭敬燕 2014)'], credit: 'allen', editions: [
      { edition: '十卷（十冊）', year: '1368/1644', holder: '浙江圖書館', href: commons('ZJLib-6264eb840aa54158f3941151-1 重校經史海篇直音十卷 第1冊.pdf'), sources: ['浙江圖書館著錄: 明刻本'], status: 'planned' }] },
    { title: '新校經史海篇直音', volumes: '5卷', desc: '明正德至嘉靖初據成化本《篇海》及《重校經史海篇直音》改編而成之全直音商業字書，沿用三十六字母分部，將近四萬處反切盡改直音，卷首載〈背篇列部之字引〉。', sources: ['#2147 (大岩本幸次 2004)', '#2622 (韋樂・韋一心 2015)', '#2622 (郭敬燕 2014)'], credit: '千千结', editions: [
      { edition: '明初刊藍印本', year: '1368/1644', holder: NCL, href: commons('NCL-01012 經史海篇直音.pdf'), status: 'planned' },
      { edition: '明刊本', year: '1368/1644', holder: HYL, href: harvard(4006515), status: 'planned' },
      { edition: '明刊本', year: '1368/1644', holder: NAJ, href: naj(1072081), status: 'planned' },
      { edition: '天一閣藏本', holder: '天一閣博物院', href: 'https://gj.tianyige.com.cn/#/SearchPage/eb9122734a2bd487ead993c983958cd7', credit: '千千结', status: 'planned' }] },
    { title: '重校全補海篇直音', by: '題李廷機校正、蔡崳輯', volumes: '12卷（首3卷）', desc: '明萬曆二十三年（1595）刊，題李廷機校正、蔡崳輯書；承《重校經史海篇直音》字母分部而卷首增補字體字音雜法，並於長訓中酌補別義與出處。', sources: ['#2147 (大岩本幸次 2004)'], credit: 'allen', editions: [
      { edition: '十二卷首三卷；附新集背篇列部之字一卷（六冊）', year: '1595', holder: '浙江圖書館', href: commons('ZJLib-6264eb860aa54158f3941167-1 重校全補海篇直音十二卷首三卷；附新集背篇列部之字一卷 第1冊.pdf'), sources: ['浙江圖書館著錄: 明萬曆二十三年，書林鄭世豪刻本，卷十二末牌記「萬曆乙未年孟夏月書林鄭氏雲竹繡梓」'], status: 'planned' }] },
    { title: '翰林重攷字義韻律大版海篇', by: '題劉孔當重訂、彭應起校錄', volumes: '20卷（首1卷）', desc: '明萬曆二十四年（1596）刊，題劉孔當重訂、彭應起校錄；在《翰林筆削字義韻律鰲頭海篇心鏡》基礎上增補首卷雜法（含諸家篆式、夷字音釋等）。', sources: ['#2147 (大岩本幸次 2004)'], credit: '千千结', editions: [
      { edition: '明萬曆二十四年（1596）書林葉天熹刊本（二十卷首一卷，八冊）', year: '1596', holder: HYL, href: commons('Harvard drs 15865148 翰林重攷字義韻律大版海篇心鏡 v.1.pdf'), status: 'planned' },
      { edition: '明萬曆葉會廷刊本（二十卷八冊，経049-0010）', year: '1573/1620', holder: NAJ, href: naj(1072000), credit: '千千结', sources: ['#2126 (千千结)', '#2136 (千千结)'], status: 'planned' },
      { edition: '明刊本（八冊）', year: '1368/1644', holder: NAJ, href: naj(1071134), iiif: 'https://www.digital.archives.go.jp/api/iiif/4457274/manifest.json', credit: '千千结', sources: ['#2126 (千千结)', '#2136 (千千结)'], status: 'planned' }] },
    { title: '海篇羣玉', by: '題黃道周', volumes: '20卷', desc: '明崇禎間（1639–1641）題黃道周編纂之《遵古本正韻石齋海篇》主體部分（二十卷，全題《新刻洪武元韻勘正切字海篇群玉》），與《海篇玉鑑》相近而刪簡歌訣與反切。', sources: ['#2147 (大岩本幸次 2004)'], credit: '千千结', editions: [
      { edition: '明崇禎間書林劉欽恩藜光堂刻本', year: '1628/1644', holder: HYL, href: harvard(4319337), volumes: '20卷', credit: '千千结', brief: '合收《海篇群玉》二十卷、《篆林肆考》十五卷、《大藏直音》三卷。', sources: ['#2215 (千千结, 2026-12-12)', commons('Harvard drs 17560195 新刻洪武元韻勘正切字海篇群玉 v.2.pdf')], status: 'planned' }] },
    { title: '重校古本五音類聚四聲切韻直音海篇大全', by: '託名韓孝彥重校', desc: '明萬曆三十年（1602）刊，託名金韓孝彥重校；據明版《五音篇海》編纂，字書本編並記反切與直音，雜法多收書道筆法與字體圖式。', sources: ['#2147 (大岩本幸次 2004)'], credit: '千千结', editions: [
      { edition: '明刊本（現存七冊，有缺卷）', year: '1368/1644', holder: NAJ, href: naj(1070302), iiif: 'https://www.digital.archives.go.jp/api/iiif/4051197/manifest.json', credit: '千千结', sources: ['#2126 (千千结)', '#2136 (千千结)'], status: 'planned' },
      { edition: '明刊本（bsb00067064）', year: '1368/1644', holder: 'Bayerische Staatsbibliothek', href: 'https://ostasien.digitale-sammlungen.de/view/bsb00067064?locale=zh_TW&page=1', iiif: 'https://api.digitale-sammlungen.de/iiif/presentation/v2/bsb00067064/manifest', credit: 'allen', sources: ['#2188 (玄晖allen)'], status: 'planned' }] },
    { title: '刻太古遺蹤海篇集韻大全', by: '題鄒德溥彙集、夏從仁補遺', volumes: '31卷', desc: '明萬曆十七年（1589）刊，題鄒德溥彙集、夏從仁補遺（三十一卷）；採門類分部而不分上下欄，部首內再分〈經史切韻意義〉與〈諸書難字切義〉，多附反切。', sources: ['#2147 (大岩本幸次 2004)'], credit: '千千结', editions: [
      { edition: '明萬曆十七年（1589）書林陳孫安刊本（六冊，ホ04 02056）', year: '1589', holder: WUL, href: commons('WUL-ho04 02056 刻太古遺踪海篇集韻大全 1.pdf'), credit: 'allen', sources: ['#2187 (玄晖allen)', '#2191 (千千结)'], status: 'planned' }] },
    { title: '玉堂釐正字義韻律海篇心鏡', desc: '明萬曆三十一年（1603）刊，卷首題朱之蕃序；本編承《大板海篇心鏡》，雜法以楷、大篆、摹印三體《秦漢篆千文》為主，上欄增設〈字母切韻法〉等目。', sources: ['#2147 (大岩本幸次 2004)'], credit: '千千结', editions: [
      { edition: '明刊本（NCL-01042）', year: '1368/1644', holder: NCL, href: commons('NCL-01042 玉堂釐正字義韻律海篇心鏡.pdf'), status: 'planned' }] },
    { title: '翰林筆削字義韻律鰲頭海篇心鏡', by: '題蕭良有編纂、余應奎校訂', desc: '明萬曆十年（1582）序刊，題蕭良有編纂、余應奎校訂，為心鏡系海篇之早期代表；改字母分部為天文、地理等門類分部，採上下二欄，上欄附韻書與經書難字。', sources: ['#2147 (大岩本幸次 2004)'], credit: '千千结', editions: [
      { edition: '明刊本（loc.2012402854）', year: '1368/1644', holder: 'Library of Congress', href: 'https://www.loc.gov/item/2012402854/', iiif: 'https://www.loc.gov/item/2012402854/manifest.json', credit: '千千结', sources: ['#2143 (千千结, 玄晖allen)'], status: 'planned' }] },
    { title: '鼎鍥木天考正鼇頭海篇栖鵠', by: '題凌霄鳳輯訂', volumes: '15卷（首1卷）', desc: '明刊心鏡系海篇字書，題凌霄鳳輯訂（十五卷首一卷）；雜法多與《四明海篇》相通而更詳，本編大幅精簡收字但釋義較詳。', sources: ['#2147 (大岩本幸次 2004)'], credit: '千千结', editions: [
      { edition: '明刊本（五冊）', year: '1368/1644', holder: NAJ, href: naj(1070068), iiif: 'https://www.digital.archives.go.jp/api/iiif/4051436/manifest.json', credit: '千千结', sources: ['#2126 (千千结)', '#2136 (千千结)'], status: 'planned' }] },
    { title: '鼎刻台閣攷正遵古韻律海篇大成', by: '題曾六德輯攷', volumes: '20卷', desc: '明萬曆三十二年（1604）刊，題曾六德輯攷（二十卷）；字書本編與《海篇正宗》同，卷一雜法以《海篇正宗》為基並據正德本《五音集韻》附錄增補。', sources: ['#2147 (大岩本幸次 2004)'], credit: '千千结', editions: [
      { edition: '明刊本（十一冊，請求番号278-0207）', year: '1368/1644', holder: NAJ, href: naj(1071409), iiif: 'https://www.digital.archives.go.jp/api/iiif/4031490/manifest.json', credit: '千千结', sources: ['#2126 (千千结)', '#2136 (千千结)', '#2165 (千千结)'], status: 'planned' }] },
    { title: '新鍥閣老台山葉先生訂釋龍頭切韻海篇心鏡', by: '題葉向高撰、鄒啟元校、朱鼎臣輯', volumes: '19卷', desc: '明刊心鏡系海篇字書，題葉向高撰、鄒啟元校、朱鼎臣輯（十九卷，或題《海篇星鏡》）；據《海篇正宗》改編，上欄雜法多收〈初學入門筆法〉等書道條目。', sources: ['#2147 (大岩本幸次 2004)'], credit: '千千结', editions: [
      { edition: '明刊本（十冊，請求番号278-0187）', year: '1368/1644', holder: NAJ, href: naj(1071072), iiif: 'https://www.digital.archives.go.jp/api/iiif/4051610/manifest.json', credit: '千千结', sources: ['#2126 (千千结)', '#2136 (千千结)'], status: 'planned' }] },
    { title: '新鍥玉堂補訂海篇正鵠', by: '唐文獻', credit: 'allen', sources: ['#2408 (玄晖allen, 2026-12-15)'], desc: '明萬曆間刊行之海篇系字書，依部首編排並附直音釋義。', editions: [
      { edition: '明萬曆元年濬發堂余祥我刊本', year: '1573', holder: NDL, href: ndl(14902584), iiif: ndlIiif(14902896), links: Array.from({ length: 10 }, (_, i) => ({ label: `冊${i + 1}`, href: ndl(14902896 + i) })), aliases: Array.from({ length: 10 }, (_, i) => ndlIiif(14902896 + i)), volumes: '10冊', credit: 'allen', brief: '請求記号181-323。', sources: ['#2408 (玄晖allen, 2026-12-15)'], status: 'planned' }] },
    { title: '新刻黃石齋先生彙輯辯疑正韻海篇犀炤', by: '黃道周彙輯', volumes: '15卷（首1卷）', credit: 'allen', sources: ['#2409 (玄晖allen, 2026-12-15)'], desc: '明崇禎間刊行之海篇系字書，題黃道周彙輯，兼辨正字形與字音。', editions: [
      { edition: '明崇禎十七年序鄭尚玄刊本', year: '1644?', holder: NDL, href: ndl(14902593), iiif: ndlIiif(14902906), links: [{ label: '冊1', href: ndl(14902906) }, { label: '冊2', href: ndl(14902907) }], aliases: [ndlIiif(14902906), ndlIiif(14902907)], volumes: '2冊', credit: 'allen', brief: '崇禎十七年（1644）序人瑞堂鄭尚玄刊，請求記号222-31；NDL著錄作「海篇犀照」，依原書作「炤」。', sources: ['#2409 (玄晖allen, 2026-12-15)'], status: 'planned' }] },
    { title: '篇海類編', by: '題宋濂撰', volumes: '20卷', desc: '明代篇海系字書，託名宋濂詮次、屠隆訂正；字書義訓全承《重刊詳校篇海》而改為天文、地理等門類分部，附錄雜法疑自《五侯鯖字海》等書摘錄。', sources: ['#2147 (大岩本幸次 2004)'], credit: '千千结', editions: [
      { edition: '明刻本（十二冊）', year: '1368/1644', holder: NLC, href: commons('NLC892-411999032211-163685 篇海類編 第1冊.pdf'), status: 'planned' },
      { edition: '明刊本（內閣文庫藏）', year: '1368/1644', holder: NAJ, href: naj(1070069), credit: 'allen', sources: ['#2024 (玄晖allen)'], status: 'planned' }] },
    { title: '重刊詳校篇海', by: '李登編、趙年伯訂', volumes: '5卷', desc: '明萬曆三十六年（1608）序刊，趙欽湯編纂、李登校訂；承《五音篇海》字母分部而刪簡冗訓、參補《洪武正韻》等書，並兼用反切與《海篇直音》直音。', sources: ['#1765 (Syzygy)', '#2147 (大岩本幸次 2004)'], credit: 'Syzygy', editions: [
      { edition: '明萬曆三十六年（1608）序刊本（唐大十冊）', year: '1608?', holder: NDL, href: ndl(2609259), credit: 'allen', sources: ['#1765 (玄晖allen)'], status: 'planned' }] },
    { title: '五侯鯖字海', by: '湯顯祖校訂', volumes: '20卷', desc: '明末字海系字書，託名湯顯祖編纂；雜法項目順序與《海篇正宗》一致，字書本編仍採字母分部，內容大抵同於《重校全補海篇直音》。', sources: ['#2147 (大岩本幸次 2004)'], credit: 'Kushim Jiang', editions: [
      { edition: '明刊本（請求番号 278-0107）', year: '1368/1644', holder: NAJ, href: commons('NAJDA-278-0107 精刻海若湯先生校訂音釈五侯鯖字海1.pdf'), credit: 'allen', status: 'planned' }] },
    { title: '鐫玉堂釐正竜頭字林備攷韻海全書', by: '李廷機', volumes: '16卷（首1卷）', desc: '明萬曆二十三年（1595）序刊，題李廷機修輯、林一新校閱；心鏡系海篇字書，雜法特重音韻條目（含〈切字指掌〉等），並直接參酌明版《五音篇海》。', sources: ['#2004 (千千结)', '#2147 (大岩本幸次 2004)'], credit: '千千结', editions: [
      { edition: '明刊本', year: '1368/1644', holder: NAJ, href: naj(1071465), volumes: '8冊', credit: '千千结', brief: '十六卷首一卷，八冊，昌平坂学問所旧蔵，請求番号278-0210。', sources: ['#2004 (千千结)', '#2392 (千千结, 2026-12-15)'], status: 'planned' }] },
    { title: '全補切義玉篇廣韻', by: '題梁 顧野王', volumes: '30卷（首1卷）', sources: ['#2004 (千千结)', '#2185 (千千结, 玄晖allen)'], credit: '千千结', editions: [
      { edition: '明刊本（國圖ID 312002104666）', year: '1368/1644', holder: NLC, href: 'https://guji.nlc.cn/resource/resourceDetail?id=1002618&type=ziyuan', volumes: '4冊', source: 'yupian-quanbu', credit: '千千结', brief: '12行大小字不一，白口，四周單邊，雙魚尾，卷三有抄配。', sources: ['#2004 (千千结)', '#2337 (玄晖allen, 2026-12-15)'], status: 'published' }] },
    { title: '直音篇', by: '章黼', volumes: '7卷', desc: '明正統間章黼撰部首直音字書，與《併音連聲韻學集成》相表裏。', credit: '千千结', editions: [
      { edition: '題韻直音篇 明成化間刻本（自序署天順四年）', year: '1465/1487', holder: 'Library of Congress', href: 'https://www.loc.gov/item/2012402113/', iiif: 'https://www.loc.gov/item/2012402113/manifest.json', volumes: '7冊', pageCount: 674, credit: 'allen', brief: '依《說文》部次，共474部，末附雜字；音用直音，間用反切；卷內有「亦政堂藏書」印記。', sources: ['#2232 (千千结, 玄晖allen, 2026-12-12)', '#3162 (玄晖allen, 2026-12-13)'], status: 'planned' },
      { edition: '明成化十七年（1481）刻，嘉靖二十四年、萬曆九年遞修本', year: '1481', holder: HYL, href: harvard(2530911), status: 'planned' },
      { edition: '明萬曆六年（1578）資政左室刊本', year: '1578', holder: NAJ, href: naj(1071459), credit: 'allen', status: 'planned' }] },
    { title: '經史通用古今直音', by: '邵真人', credit: '千千结', sources: ['#2231 (千千结)'], desc: '明代直音字書，收錄經史常用字並以直音注讀。', editions: [] },
    { title: '元聲韻學大成', by: '濮陽淶', volumes: '4卷', credit: '千千结', sources: ['#2231 (千千结)'], desc: '明萬曆間濮陽淶撰韻書，四卷，以音韻部次收字釋音。', editions: [
      { edition: '明萬曆刊本', year: '1573/1620', holder: NAJ, href: naj(1071829), iiif: 'https://www.digital.archives.go.jp/api/iiif/4421246/manifest.json', volumes: '4冊', pageCount: 416, credit: '千千结', brief: '四卷四冊，紅葉山文庫舊藏，請求番号経045-0001。', sources: ['#2231 (千千结)', '#2391 (千千结, 2026-12-15)'], status: 'planned' }] },
    { title: '字學集要', by: '陶承學、毛曾', volumes: '4卷', credit: '千千结', sources: ['#2231 (千千结)'], desc: '明萬曆間陶承學選、毛曾編字書，四卷，分部辨析字形音義。', editions: [
      { edition: '明萬曆刊本', year: '1573/1620', holder: NAJ, href: naj(1070354), iiif: 'https://www.digital.archives.go.jp/api/iiif/4421528/manifest.json', volumes: '4冊', pageCount: 383, credit: '千千结', brief: '四卷四冊，陶承學選、周恪校訂，紅葉山文庫舊藏，請求番号経050-0003。', sources: ['#2231 (千千结)', '#2391 (千千结, 2026-12-15)'], status: 'planned' }] },
    { title: '字學正本', by: '李京', volumes: '5卷', credit: '千千结', sources: ['千千结 (2026-12-15)'], desc: '清康熙間李京撰字書，五卷，辨正俗寫與正體字形。', editions: [
      { edition: 'CADAL掃描分冊本（五冊）', year: '1669?', holder: PKU, href: commons('CADAL02046438 字學正本（一）.djvu'), volumes: '5冊', credit: '千千结', sources: ['千千结 (2026-12-15)', '高夢說序（掃描第11頁）: 康熙八年歲次己酉仲夏'], status: 'planned' }] },
    { title: '字學一覽', by: '裘君弼、徐錦', volumes: '5卷', credit: '千千结', sources: ['#zh (千千结, 2026-12-17)', naj(1072160)], desc: '清嘉慶間裘君弼、徐錦合撰字書，按平上去入分韻排字頭，各注反切、字義與出處。', editions: [
      { edition: '清嘉慶刊本（五卷十二冊，請求番号 278-0145）', year: '1796/1820', holder: NAJ, href: naj(1072160), iiif: 'https://www.digital.archives.go.jp/api/iiif/4050888/manifest.json', aliases: [4050889, 4050891, 4050892, 4050893, 4050894, 4050895, 4050896, 4050897, 4050898, 4050899, 4050900].map(id => `https://www.digital.archives.go.jp/api/iiif/${id}/manifest.json`), pageCount: 456, credit: '千千结', brief: '舊藏昌平坂學問所。', sources: ['#zh (千千结, 2026-12-17)', naj(1072160)], status: 'planned' }] },
    { title: '字學三正', by: '郭一經', volumes: '4卷', credit: 'Syzygy', sources: ['Syzygy (2026-12-13)', '千千结 (2026-12-15)'], desc: '明萬曆二十九年（1601）郭一經撰，四卷，分體製、音韻、訓詁三正以辨字學。', editions: [
      { edition: '明萬曆二十九年（1601）山東曹縣公署刊本', year: '1601', holder: NCL, href: commons('NCL-01202 字學三正.pdf'), volumes: '8冊', pageCount: 386, credit: 'Syzygy', brief: '四卷八冊，索書號110.2 01202。', sources: ['Syzygy (2026-12-13)', '千千结 (2026-12-15)'], status: 'planned' },
      { edition: '明萬曆刻本', year: '1573/1620', holder: NLC, href: commons('NLC892-0146-208551 字學三正 第1冊.pdf'), volumes: '4冊', credit: 'Syzygy', brief: '善本書號CBM0517，九行二十一字。', sources: ['Syzygy (2026-12-13)', '千千结 (2026-12-15)'], status: 'planned' }] },
    { title: '字學指南', by: '朱光家', credit: '千千结', sources: ['千千结 (2026-12-15)'], desc: '明朱光家撰字書，辨析字形正俗與書寫規範。', editions: [
      { edition: 'CADAL掃描分冊本', year: '1601?', holder: PKU, href: commons('CADAL02046193 字學指南（一）.djvu'), credit: '千千结', sources: ['千千结 (2026-12-15)', '王學詩序（掃描第5頁）: 萬曆辛丑歲十一月朔'], status: 'planned' }] },
    { title: '隸書正譌', by: '吳元滿', credit: '千千结', sources: ['千千结 (2026-12-15)'], desc: '明吳元滿撰，考辨隸書點畫之正誤與流變。', editions: [
      { edition: '清光緒間刻本（二卷二冊）', year: '1875/1908', holder: NLC, href: 'https://commons.wikimedia.org/wiki/Category:%E9%9A%B8%E6%9B%B8%E6%AD%A3%E8%A8%9B', volumes: '2冊', credit: 'allen', sources: ['#zh (玄晖allen, 2026-12-24)'], status: 'planned' }] },
    { title: '六書正義', by: '吳元滿', volumes: '12卷', credit: '千千结', sources: ['千千结 (2026-12-15)'], desc: '明吳元滿撰，十二卷，依六書體例考釋篆文與楷書形義。', editions: [
      { edition: '明刊本（十二卷，十二冊）', year: '1368/1644', holder: NLC, href: commons('NLC892-312002101283-313686 六書正義 十二卷 第1冊.pdf'), volumes: '12冊', credit: '千千结', sources: ['千千结 (2026-12-15)'], status: 'planned' }] },
    { title: '六書溯原直音', by: '吳元滿', credit: '千千结', sources: ['千千结 (2026-12-15)'], desc: '明吳元滿撰，兼論六書源流並附直音注讀。', editions: [] },
    { title: '諧聲指南', by: '吳元滿', credit: '千千结', sources: ['千千结 (2026-12-15)'], desc: '明吳元滿撰，專論漢字諧聲偏旁與音義關係。', editions: [
      { edition: 'CADAL掃描本', year: '1583?', holder: PKU, href: commons('CADAL02046248 諧聲指南.djvu'), pageCount: 90, credit: '千千结', sources: ['千千结 (2026-12-15)', '吳元滿識（掃描第3頁）: 萬曆癸未孟冬日'], status: 'planned' }] },
    { title: '音聲紀元', by: '吳繼仕', credit: '千千结', sources: ['千千结 (2026-12-15)'], desc: '明萬曆間吳繼仕撰，論音韻聲調與字音源流。', editions: [
      { edition: '明萬曆間重刊本', year: '1573/1620', holder: NCL, href: commons('NCL-01153 音聲紀元.pdf'), pageCount: 158, credit: '千千结', sources: ['千千结 (2026-12-15)'], status: 'planned' }] },
    { title: '聲韻雜著', by: '桑紹良', credit: '千千结', sources: ['千千结 (2026-12-15)', '#3160 (千千结, 2026-12-20)'], desc: '明桑紹良撰音韻學著作，論聲韻字音。', editions: [
      { edition: '明刊本（原題《聲韻襍箸》，一冊）', year: '1368/1644', holder: PKU, href: commons('聲韻襍箸.djvu'), aliases: [archive('02077215.cn')], volumes: '1冊', pageCount: 95, credit: '千千结', sources: ['#3160 (千千结, 2026-12-20)', archive('02077215.cn')], status: 'planned' }] },
    { title: '文韻考衷六聲會編', by: '桑紹良', credit: '千千结', sources: ['千千结 (2026-12-15)'], desc: '明桑紹良撰韻書，分六聲考訂字音與韻部。', editions: [
      { edition: 'CADAL掃描分冊本', holder: PKU, href: commons('CADAL02046522 文韻考衷六聲會編（一）.djvu'), credit: '千千结', sources: ['千千结 (2026-12-15)'], status: 'planned' }] },
    { title: '五先堂字學元元', by: '袁子讓', credit: '千千结', sources: ['千千结 (2026-12-15)'], desc: '明袁子讓撰字學著作，考論六書與音韻之旨。', editions: [
      { edition: 'CADAL掃描分冊本', holder: PKU, href: commons('CADAL02046466 五先堂字學元元（一）.djvu'), credit: '千千结', sources: ['千千结 (2026-12-15)'], status: 'planned' }] },
    { title: '字孿', by: '葉秉敬', volumes: '4卷', credit: '千千结', sources: ['千千结 (2026-12-15)'], desc: '明葉秉敬撰，四卷，專辨音同或形近之字。', editions: [
      { edition: '江戶寫本', year: '1603/1868', holder: NAJ, href: commons('NAJDA-278-0113 字孿1.pdf'), credit: '千千结', brief: '請求番号278-0113。', sources: ['千千结 (2026-12-15)'], status: 'planned' }] },
    { title: '韻表', by: '葉秉敬', credit: '千千结', sources: ['千千结 (2026-12-15)', '#3160 (千千结, 2026-12-20)'], desc: '明葉秉敬撰音韻表譜，條列聲韻配合。', editions: [
      { edition: '明萬曆三十三年（1605）序刊本（十冊，請求番号 278-0232）', year: '1605?', holder: NAJ, href: commons('NAJDA-278-0232 韻表1.pdf'), aliases: ['https://commons.wikimedia.org/wiki/Category:%E9%9F%BB%E8%A1%A8', ...Array.from({ length: 9 }, (_, i) => commons(`NAJDA-278-0232 韻表${i + 2}.pdf`))], volumes: '10冊', credit: '千千结', brief: '豊後佐伯藩主毛利高標献上本。', sources: ['#3160 (千千结, 2026-12-20)'], status: 'planned' },
      { edition: '明刊本（十四冊）', year: '1368/1644', holder: PKU, href: commons('韻表(一).djvu'), aliases: [archive('02077229.cn'), ...['二', '三', '四', '五', '六', '七', '八', '九', '十', '十一', '十二', '十三', '十四'].map(n => commons(`韻表(${n}).djvu`))], volumes: '14冊', pageCount: 1530, credit: '千千结', sources: ['#3160 (千千结, 2026-12-20)', archive('02077229.cn')], status: 'planned' }] },
    { title: '聲表', by: '葉秉敬', credit: '千千结', sources: ['千千结 (2026-12-15)', '#3160 (千千结, 2026-12-20)'], desc: '明葉秉敬撰聲母音韻表譜。', editions: [
      { edition: '明刊本（二冊）', year: '1368/1644', holder: PKU, href: commons('聲表(一).djvu'), aliases: [commons('聲表(二).djvu'), archive('02077243.cn'), archive('02077244.cn')], volumes: '2冊', pageCount: 241, credit: '千千结', sources: ['#3160 (千千结, 2026-12-20)', archive('02077243.cn')], status: 'planned' }] },
    { title: '元韻譜', by: '喬中和', credit: '千千结', sources: ['千千结 (2026-12-15)', '#3160 (千千结, 2026-12-20)'], desc: '明喬中和撰韻書，依音韻分部收字。', editions: [
      { edition: '明刊本（二十五冊，缺冊二十）', year: '1368/1644', holder: PKU, href: commons('元韻譜(一).djvu'), aliases: [archive('02077245.cn'), ...['二', '三', '四', '五', '六', '七', '八', '九', '十', '十一', '十二', '十三', '十四', '十五', '十六', '十七', '十八', '十九', '二十一', '二十二', '二十三', '二十四', '二十五', '二十六'].map(n => commons(`元韻譜(${n}).djvu`))], volumes: '25冊', pageCount: 2315, credit: '千千结', brief: 'Commons收錄冊一至十九、冊二十一至二十六（缺冊二十）。', sources: ['#3160 (千千结, 2026-12-20)', archive('02077245.cn')], status: 'planned' }] },
    { title: '從古正文', by: '黃諫', credit: '千千结', sources: ['千千结 (2026-12-15)'], desc: '明黃諫撰，據《說文》與古文考辨楷書正體。', editions: [
      { edition: '明嘉靖十五年（1536）李宗樞石疊山房刻本（五冊，善本書號A00032）', year: '1536', holder: NLC, href: commons('NLC892-412000000023-231023 從古正文 第1冊.pdf'), aliases: [commons('NLC892-412000000023-231024 從古正文 第2冊.pdf'), commons('NLC892-412000000023-230979 從古正文 第3冊.pdf'), commons('NLC892-412000000023-230980 從古正文 第4冊.pdf'), commons('NLC892-412000000023-230981 從古正文 第5冊.pdf')], volumes: '5冊', pageCount: 144, credit: 'allen', sources: ['#zh (玄晖allen, 2026-12-19)'], status: 'planned' }] },
    { title: '六書索隱', by: '楊慎', volumes: '5卷', credit: '千千结', sources: ['千千结 (2026-12-15)'], desc: '明楊慎撰，五卷，蒐輯古文奇字並依韻編次。', editions: [
      { edition: '清抄本（五卷，二冊）', year: '1644/1911', holder: NLC, href: commons('NLC892-312002104732-313252 六書索隱 五卷 第1冊.pdf'), aliases: [commons('NLC892-312002104732-313253 六書索隱 五卷 第2冊.pdf')], volumes: '2冊', pageCount: 176, credit: '千千结', status: 'planned' },
      { edition: '清抄本（五卷）', year: '1644/1911', holder: '上海圖書館', href: commons('Shanghai 六書索隱五卷.pdf'), pageCount: 173, credit: '千千结', status: 'planned' }] },
    { title: '轉注古音略', by: '楊慎', volumes: '5卷', credit: '千千结', sources: ['千千结 (2026-12-15)'], desc: '明楊慎撰，五卷，考釋漢字轉注與古音通假。', editions: [
      { edition: '明嘉靖間李元陽校刊本（五卷，二冊，NCL-01145）', year: '1522/1566', holder: NCL, href: commons('NCL-01145 轉注古音略.pdf'), volumes: '2冊', pageCount: 111, credit: '千千结', brief: '半葉九行，行二十字；有錢謙益、孫星衍印記。', sources: ['#zh (千千结, 2026-12-19)'], status: 'planned' }] },
    { title: '石鼓文正誤', by: '陶滋', credit: '千千结', sources: ['千千结 (2026-12-15)'], desc: '明陶滋撰，考釋先秦石鼓文並辨訂舊釋之誤。', editions: [
      { edition: '明嘉靖刻本（善本書號13908）', year: '1522/1566', holder: NLC, href: commons('NLC892-411999023474-41004 石鼓文正誤.pdf'), pageCount: 51, credit: '千千结', brief: '半葉九行，行二十字，白口，四周單邊。', sources: ['#zh (千千结, 2026-12-19)'], status: 'planned' }] },
    { title: '字考啟蒙', by: '周宇', volumes: '16卷', credit: '千千结', sources: ['千千结 (2026-12-15)'], desc: '明周宇撰字學啟蒙書，辨正字形音義。', editions: [
      { edition: '明萬曆間關中周氏家塾刊本（十六卷，NCL-01026）', year: '1573/1620', holder: NCL, href: commons('NCL-01026 字考啟蒙.pdf'), pageCount: 419, credit: '千千结', status: 'planned' }] },
    { title: '古今字考', by: '呂一奏', volumes: '6卷', credit: '千千结', sources: ['千千结 (2026-12-15)', '#3160 (千千结, 2026-12-20)'], desc: '明呂一奏撰字書，考辨古今字形異同。', editions: [
      { edition: 'CADAL掃描本（六冊）', year: '1629?', holder: PKU, href: commons('CADAL02033103 古今字考（一）.djvu'), aliases: ['https://commons.wikimedia.org/wiki/Category:%E5%8F%A4%E4%BB%8A%E5%AD%97%E8%80%83', commons('CADAL02033104 古今字考（二）.djvu'), commons('CADAL02033105 古今字考（三）.djvu'), commons('CADAL02033106 古今字考（四）.djvu'), commons('CADAL02033107 古今字考（五）.djvu'), commons('CADAL02033108 古今字考（六）.djvu')], volumes: '6冊', pageCount: 965, credit: '千千结', sources: ['#3160 (千千结, 2026-12-20)', '書前序（掃描第12頁）: 皇明崇禎己巳孟春'], status: 'planned' }] },
    { title: '字辨', by: '熊文登', volumes: '7卷', credit: '千千结', sources: ['千千结 (2026-12-15)', '#3160 (千千结, 2026-12-20)'], desc: '清熊文登撰字書，辨析形近易混之字。', editions: [
      { edition: '清順治六年（1649）刻本（七卷，三冊）', year: '1649', holder: PKU, href: commons('CADAL02046387 字辨（一）.djvu'), aliases: [commons('CADAL02046388 字辨（二）.djvu'), commons('CADAL02046389 字辨（三）.djvu')], volumes: '3冊', pageCount: 376, credit: '千千结', sources: ['#3160 (千千结, 2026-12-20)'], status: 'planned' }] },
    { title: '古今文字通釋', by: '呂世宜', credit: '千千结', sources: ['千千结 (2026-12-15)'], desc: '清呂世宜撰，考釋古今篆隸楷書文字形義。', editions: [] },
    { title: '字辨證篆', by: '易本烺', credit: '千千结', sources: ['千千结 (2026-12-15)'], desc: '清易本烺撰，以篆文印證楷書字形正俗。', editions: [] },
    { title: '隸通', by: '錢慶曾', volumes: '2卷', credit: '千千结', sources: ['千千结 (2026-12-15)'], desc: '清錢慶曾撰，二卷，考訂漢碑隸書與《說文》篆文之通變。', editions: [
      { edition: '抄本（二卷）', holder: '上海圖書館', href: commons('Shanghai 隸通二卷.pdf'), pageCount: 59, credit: '千千结', status: 'planned' }] },
    { title: '六書音韻表', by: '段玉裁', volumes: '5表', credit: '千千结', sources: ['千千结 (2026-12-15)'], desc: '清段玉裁撰，五表，論證古韻十七部與諧聲系統。', editions: [
      { edition: '清刊本（五卷，二冊）', year: '1644/1911', holder: '', href: commons('SSID-11568422 段氏說文解字注 六書音韻表 1-4.pdf'), links: [{ label: '卷一至四', href: commons('SSID-11568422 段氏說文解字注 六書音韻表 1-4.pdf') }, { label: '卷五', href: commons('SSID-11568423 段氏說文解字注 六書音韻表 5.pdf') }], credit: '千千结', sources: ['千千结 (2026-12-15)'], status: 'planned' }] },
    { title: '六書類纂', by: '吳錦章', volumes: '8卷', credit: '千千结', sources: ['千千结 (2026-12-15)'], desc: '清吳錦章撰，依六書分類編纂字形。', editions: [
      { edition: '清光緒二十三年（1897）崇雅精舍刻本（八卷，六冊）', year: '1897', holder: NLC, href: commons('NLC892-312002107078-312954 六書類纂 八卷 第1冊.pdf'), aliases: [commons('NLC892-312002107078-312955 六書類纂 八卷 第2冊.pdf'), commons('NLC892-312002107078-312957 六書類纂 八卷 第3冊.pdf'), commons('NLC892-312002107078-312956 六書類纂 八卷 第4冊.pdf'), commons('NLC892-312002107078-312958 六書類纂 八卷 第5冊.pdf'), commons('NLC892-312002107078-312959 六書類纂 八卷 第6冊.pdf')], volumes: '6冊', pageCount: 423, credit: '千千结', brief: '半葉九行，行二十二字，小字雙行同。', status: 'planned' }] },
    { title: '字學尋源', by: '吳錦章', credit: '千千结', sources: ['千千结 (2026-12-15)'], desc: '清吳錦章撰，溯源漢字形體演變。', editions: [
      { edition: '清刊本（單冊掃描）', year: '1644/1911', holder: '', href: commons('字学寻源.djvu'), credit: '千千结', sources: ['千千结 (2026-12-15)'], status: 'planned' }] },
    { title: '漢隸辨體', by: '尹彭壽', credit: '千千结', sources: ['千千结 (2026-12-15)'], desc: '清尹彭壽撰，辨析漢代碑刻隸書字體異同。', editions: [] },
    { title: '古籀餘論', by: '孫詒讓', volumes: '3卷', credit: '千千结', sources: ['千千结 (2026-12-15)'], desc: '清孫詒讓撰，三卷，考釋商周青銅器銘文古籀文字。', editions: [
      { edition: '民國十八年（1929）燕京大學刻本（三卷，二冊）', year: '1929', holder: '溫州市圖書館', href: commons('WZLib-DB-213508 古籀餘論三卷（第一冊卷一至二）.pdf'), aliases: [commons('WZLib-DB-213509 古籀餘論三卷（第二冊卷三）.pdf')], volumes: '2冊', pageCount: 224, credit: '千千结', brief: '末卷後附〈古籀餘論正誤〉。', status: 'planned' }] },
    { title: '古籀拾遺', by: '孫詒讓', volumes: '3卷', credit: '千千结', sources: ['千千结 (2026-12-15)'], desc: '清孫詒讓撰，三卷，補釋薛氏《鐘鼎款識》等書所錄金文。', editions: [
      { edition: '清光緒十四至十六年（1888–1890）刻本（三卷）', year: '1888/1890', holder: NLC, href: commons('NLC892-002310972-362682 古籀拾遺 三卷.pdf'), pageCount: 120, credit: '千千结', brief: '半葉十一行，行二十二字。', status: 'planned' }] },
    { title: '倉頡篇輯本', by: '孫星衍', volumes: '3卷', credit: '千千结', sources: ['千千结 (2026-12-15)'], desc: '清孫星衍輯，三卷，從群書古注輯錄秦漢小學書《倉頡篇》佚文。', editions: [] },
    { title: '倉頡篇補本', by: '孫星衍', credit: '千千结', sources: ['千千结 (2026-12-15)'], desc: '清孫星衍補輯《倉頡篇》佚文。', editions: [] },
    { title: '欽定音韻述微', by: '梁國治等', volumes: '106卷', credit: '千千结', sources: ['千千结 (2026-12-15)'], desc: '清乾隆間梁國治等奉敕撰，一百零六卷，承《音韻闡微》體例增廣收字與音切。', editions: [] },
    { title: '音韻闡微', by: '李光地', volumes: '18卷（附韻譜1卷）', credit: 'allen', sources: ['#2429 (玄晖allen, 2026-12-15)'], desc: '清雍正間李光地、王蘭生等奉敕撰，十八卷附韻譜一卷，改良反切合聲法。', editions: [
      { edition: '清雍正間武英殿刻本', year: '1723/1735', holder: NLC, href: 'https://guji.nlc.cn/resource/resourceDetail?id=1002531&type=ziyuan', volumes: '10冊', credit: 'allen', brief: '十八卷附韻譜一卷，十冊，索書號FGPG 字158。', sources: ['#2429 (玄晖allen, 2026-12-15)'], status: 'planned' }] },
    { title: '韻徵', by: '安吉', credit: '千千结', sources: ['千千结 (2026-12-15)'], desc: '清安吉撰音韻學著作，考論古今韻部。', editions: [] },
    { title: '古韻譜', by: '王念孫', credit: '千千结', sources: ['千千结 (2026-12-15)'], desc: '清王念孫撰，考訂先秦古韻二十一部之音韻譜表。', editions: [] },
    { title: '書文音義便考私編', by: '李登', volumes: '5卷', credit: '千千结', sources: ['#2231 (千千结)'], desc: '明李登撰，五卷，按韻編錄字形正俗與音義。', editions: [] },
    { title: '韻略易通', by: '蘭茂', volumes: '2卷', credit: '千千结', sources: ['#2231 (千千结)'], desc: '明正統間蘭茂撰，二卷，反映明代早期官話音系之韻書。', editions: [
      { edition: '明萬曆三十七年（1609）吳允中校集義堂刻本（二卷）', year: '1609', holder: 'Library of Congress', href: 'https://www.loc.gov/item/2014514473/', credit: '千千结', sources: ['#2231 (千千结)'], status: 'planned' }] },
    { title: '併音連聲韻學集成', by: '章黼', volumes: '13卷', desc: '明成化間刊行之韻書，分76韻，與《直音篇》合行。', credit: '千千结', editions: [
      { edition: '新編 明成化十七年（1481）刻，嘉靖二十四年、萬曆九年遞修本', year: '1481', holder: HYL, href: harvard(2530911), status: 'planned' },
      { edition: '新編 明刊本（十三卷，十三冊，請求番号 278-0222）', year: '1368/1644', holder: NAJ, href: naj(1070355), iiif: 'https://www.digital.archives.go.jp/api/iiif/4031960/manifest.json', aliases: Array.from({ length: 12 }, (_, i) => `https://www.digital.archives.go.jp/api/iiif/${4031961 + i}/manifest.json`), volumes: '13冊', credit: 'allen', brief: '簿冊標題《新編併音連声韻学集成》，高野山釈迦文院旧蔵。', sources: ['#3163 (玄晖allen, 2026-12-13)', naj(1070355)], status: 'planned' },
      { edition: '重訂 明萬曆三十四年（1606）練川明德書院刊本', year: '1606', holder: NAJ, href: naj(1071464), status: 'planned' }] },
    { title: '合併字學篇韻便覽', by: '徐孝輯、張元善校刊', volumes: '10卷（附聲領率譜1卷）', desc: '明萬曆間成書的字韻合編工具書，上編字學篇海、下編韻學集韻。', credit: '千千结', editions: [
      { edition: '明萬曆三十四年（1606）永城張元善校刊本（《合併字學集韻》，臺圖藏原書 NCL-01151，國圖藏北平圖書館舊藏縮微膠片 CBM0512）', year: '1606', holder: '西北師範大學圖書館', href: commons('CADAL02046203 合併字學篇韻便覽（一）.djvu'), credit: 'Syzygy', brief: '國圖著錄作「明嘉靖間」者實為北平圖書館舊藏同本縮微膠片，原書今藏臺圖，與西北師大藏本同屬1606年張元善刻本。', sources: ['#1826 (Syzygy)'], status: 'planned' },
      { edition: '朝鮮宣祖四十一年（1608）木板重刊本（《合併字學集篇》，奎中4205-v.1-9，存9卷9冊）', year: '1608', holder: '서울대학교 규장각한국학연구원', href: 'https://kyudb.snu.ac.kr/book/view.do?book_cd=GC04205_00', credit: '千千结', brief: '奎章閣藏徐孝・張元善校刊重刻本，收《集篇》；原全10卷，今存9卷9冊（缺卷十及拾遺），擬與1606年本並收對校。', sources: ['#1977 (千千结, 玄晖allen)', '#1985 (玄晖allen)'], status: 'planned' },
      { edition: '明萬曆三十六年（1608）木板重刊本（《合併字學集韻》，奎中3569-v.1-5，5冊）', year: '1608', holder: '서울대학교 규장각한국학연구원', href: 'https://kyudb.snu.ac.kr/book/view.do?book_cd=GC03569_00', credit: 'allen', brief: '奎章閣藏《合併字學集韻》5冊，與奎中4205《集篇》對讀互參。', sources: ['#1988 (玄晖allen)'], status: 'planned' }] },
    { title: '音韻正訛', by: '孫耀', volumes: '4卷', desc: '明代孫耀撰音韻正字之書，辨析字音與字形訛誤。', credit: '千千结', editions: [
      { edition: '明刊本（二冊）', year: '1368/1644', holder: NAJ, href: naj(1071462), credit: 'allen', status: 'planned' }] },
    { title: '書學正韻', by: '楊桓', volumes: '36卷', desc: '元代楊桓撰大型篆書韻書，以小篆、古文歸入韻部並釋其六書構造。', credit: '千千结', editions: [
      { edition: '元刻明修本（三十六卷，十六冊，清丁丙跋）', year: '1271/1368', holder: '南京圖書館', href: 'https://guji.nlc.cn/resource/resourceDetail?id=1401372&type=ziyuan', volumes: '16冊', credit: 'allen', brief: '擬作裁切底本；缺葉與斷版之字以静嘉堂文庫本補，上平三第十五、十六葉以中華再造善本補。', sources: ['#zh (玄晖allen, 2026-12-28)', '#2339'], status: 'planned' },
      { edition: '元至大間刊後至元二年（1336）余謙修本（明印，三十六冊，SBL164）', year: '1308/1311', holder: '静嘉堂文庫', href: commons('SBL164 書學正韻.pdf'), volumes: '36冊', pageCount: 1741, brief: '擬補南京圖書館本的缺葉與斷版之字。', sources: ['#zh (玄晖allen, 2026-12-28)', '#2339'], status: 'planned' },
      { edition: '元刻明修本（中華再造善本影印，二十四冊）', year: '1271/1368', holder: ZHSY, href: commons('ZHSY000538 書學正韻 二十四冊 元楊桓撰 元刻明修本.pdf'), volumes: '24冊', pageCount: 1616, credit: 'allen', brief: '擬補上平三第十五、十六葉。', sources: ['#zh (玄晖allen, 2026-12-18)', '#zh (玄晖allen, 2026-12-19)', '#2339'], status: 'planned' },
      { edition: '元至大間江浙行省刊後至元二年（1336）余謙及明代遞修本（存三卷，三冊）', year: '1308/1311', holder: NCL, href: commons('NCL-01122 書學正韻.pdf'), status: 'planned' }] },
    { title: '大明同文集舉要', desc: '具體底本待核。', sources: ['#2214 (千千结, 2026-12-12)'], credit: '千千结', editions: [] },
    { title: '同文備考', by: '王應電', volumes: '8卷（首3卷，附聲韻會通・韻要粗釋4卷）', desc: '明嘉靖間王應電撰，依六書體例析論篆體並附《聲韻會通》《韻要粗釋》。', credit: '千千结', editions: [
      { edition: '同文備攷八卷首三卷 聲韻會通 韻要粗釋四卷 明嘉靖刻本', year: '1522/1566', holder: '天一閣博物院', href: commons('Tianyige-330000-1705-0000321 同文備攷八卷首三卷聲韻會通 韻要粗釋四卷 明王應電撰 明嘉靖刻本.pdf'), credit: '千千结', brief: '缺卷六、卷七、卷八下。', sources: ['#1876 (千千结, 玄晖allen)', '#2216 (千千结, 2026-12-12)'], status: 'planned' },
      { edition: '內閣文庫藏本', holder: NAJ, href: naj(1072002), iiif: 'https://www.digital.archives.go.jp/api/iiif/4440277/manifest.json', aliases: ['https://www.digital.archives.go.jp/api/iiif/4440278/manifest.json', 'https://www.digital.archives.go.jp/api/iiif/4440279/manifest.json', 'https://www.digital.archives.go.jp/api/iiif/4440280/manifest.json', 'https://www.digital.archives.go.jp/api/iiif/4440282/manifest.json'], pageCount: 596, credit: '千千结', sources: ['#2216 (千千结, 2026-12-12)', '#2327 (玄晖allen, 2026-12-15)'], status: 'planned' }] },
    { title: '古文奇字', by: '朱謀㙔', volumes: '2卷', desc: '明萬曆間朱謀㙔輯錄古文奇字並加考釋。', credit: '千千结', editions: [
      { edition: '明萬曆刻本（中華再造善本影印）', year: '1573/1620', holder: ZHSY, href: commons('ZHSY100333 古文奇字 明萬曆刻本.pdf'), status: 'planned' }] },
    { title: '字義總略', by: '顧充', volumes: '4卷', desc: '明萬曆間顧充撰字書，分門辨析形似、音同與偏旁易混之字。', credit: '千千结', editions: [
      { edition: '明萬曆三十六年（1608）古虞顧氏重刊本（四卷，四冊）', year: '1608', holder: NCL, href: commons('NCL-01031 字義總略.pdf'), status: 'planned' },
      { edition: '清康熙四十二年（1703）古虞顧氏刻本（四卷，四冊）', year: '1703', holder: NLC, href: commons('NLC892-312002104731-327379 重刊字義總略 四卷 第1冊.pdf'), status: 'planned' }] },
    { title: '音韻日月燈', by: '呂維祺', volumes: '64卷', desc: '明崇禎間呂維祺撰、弟呂維祮詮釋，合《韻母》《同文鐸》《韻鑰》三編，統論等韻與韻書。', credit: '千千结', editions: [
      { edition: '明崇禎刻本（六十四卷，十二冊）', year: '1628/1644', holder: '天一閣博物院', href: commons('Tianyige-330000-1705-0000323 音韻日月燈六十四卷 明呂維祺著 明呂維祮詮 明崇禎刻本.pdf'), status: 'planned' }] },
    { title: '字韻合璧', by: '朱孔陽', volumes: '20卷', desc: '明末朱孔陽輯字韻合編工具書（《新刻瑞樟軒訂正字韻合璧》）。', credit: '千千结', editions: [
      { edition: '明崇禎刻本（新刻瑞樟軒訂正字韻合璧二十卷，CADAL掃描分冊）', year: '1628/1644', holder: '湖南圖書館', href: commons('CADAL02046346 新刻瑞樟軒訂正字韻合璧（一）.djvu'), credit: 'Syzygy', status: 'planned' }] },
    { title: '字孳補', volumes: '2卷', desc: '清同治九年（1870）刻本字書；奧地利國家圖書館（ÖNB）與Google Books均見掃描，後者疑有錯簡。', sources: ['#1720 (Syzygy, 玄晖allen)'], credit: '千千结', editions: [
      { edition: '同治九年（1870）刻本（二卷）', year: '1870', holder: 'Österreichische Nationalbibliothek', href: 'https://data.onb.ac.at/rep/10387DB9', credit: 'allen', status: 'planned' }] },
    { title: '古今韻略', by: '邵長蘅', volumes: '5卷', desc: '清康熙間邵長蘅據平水韻編撰之詩韻書，兼採《廣韻》《集韻》考訂字義。', credit: '千千结', editions: [
      { edition: '清康熙三十五年（1696）宋犖刻本（五卷，十冊，善201/2）', year: '1696', holder: '杭州圖書館', href: commons('ZJLib-638dbc6512527e24117d03a0-1 古今韻略五卷 第1冊.pdf'), status: 'planned' }] },
    { title: '古今通韻', by: '毛奇齡', volumes: '12卷', desc: '清康熙間毛奇齡撰古音韻書，主張古韻五部三聲兩界通轉之說。', credit: '千千结', editions: [
      { edition: '清康熙二十三年（1684）史館新刊本（十二卷）', year: '1684', holder: HYL, href: commons('Harvard drs 17656432 康熙甲子史館新刊古今通韻 v.1.pdf'), status: 'planned' }] },
    { title: '字彙', by: '梅膺祚', volumes: '12集（首末各1卷）', desc: '明萬曆四十三年（1615）成書，首創214部首並按筆畫檢字，開《正字通》《康熙字典》體例先河。', credit: '千千结', editions: [
      { edition: '明萬曆四十三年（1615）刊本', year: '1615', holder: HYL, href: harvard(3964984), source: 'zihui-hyl', brief: '初刻本系統。', status: 'published' },
      { edition: '明刊清印本（十四冊）', year: '1368/1644', holder: NAJ, href: commons('NAJDA-278-0100_字彙1.pdf'), source: 'zihui-naj', status: 'published' },
      { edition: '天明七年（1787）和刻本（十四冊）', year: '1787', holder: NAJ, href: commons('NAJDA-278-0094_字彙1.pdf'), source: 'zihui-edo', brief: '江戶時期日本覆刻本。', status: 'published' },
      { edition: '明刊本（十二卷首尾各一卷，十四冊，請求番号 経047-0007）', year: '1368/1644', holder: NAJ, href: naj(1070075), credit: '小隹', status: 'planned' },
      { edition: '明萬曆四十三年（1615）刻本（十四冊，善000851）', year: '1615', holder: '浙江圖書館', href: commons('ZJLib-6264eb850aa54158f394115f-1 字彙十二集首一卷末一卷韻法直圖一卷；韻法橫圖一卷 第1冊.pdf'), credit: 'Syzygy', brief: '浙圖藏萬曆初刻本，附韻法直圖、橫圖各一卷。', sources: ['#1724 (Syzygy)'], status: 'planned' },
      { edition: '清康熙十八年（1679）刻本（十二集卷首一卷，十四冊）', year: '1679', holder: NLC, href: commons('NLC892-312002104736-327383 字彙 十二集，卷首一卷 清康熙十八年刻本 第1冊.pdf'), aliases: Array.from({ length: 13 }, (_, i) => commons(`NLC892-312002104736-${327384 + i} 字彙 十二集，卷首一卷 清康熙十八年刻本 第${i + 2}冊.pdf`)), volumes: '14冊', credit: '千千结', brief: '8行12字，小字雙行24字，白口，左右雙邊。', sources: ['#zh (千千结, 2026-12-18)', '#2718 (千千结, 2026-12-18)', 'Reference ID: a37b7a79-0bf3-4c76-b79c-b3491c08878b-字彙.十二集.卷首一卷.明.梅膺祚撰.清康熙18年312002104736.pdf'], status: 'planned' },
      { edition: '清康熙刻本（十四冊，馮善0474）', year: '1662/1722', holder: '天一閣博物院', href: commons('Tianyige-330000-1705-0004110 字彙十二卷首 末 附韻法直圖 韻法橫圖 明梅膺祚音釋 清康熙刻本.pdf'), volumes: '14冊', pageCount: 1307, credit: '千千结', brief: '馮貞群舊藏，館方著錄序署「康熙歲次己卯」；附《韻法直圖》《韻法橫圖》。PDF第336–338、510–511頁有書損。', sources: ['#zh (千千结, 2026-12-18)', '#2718 (千千结, 2026-12-18)', 'Reference ID: 9daab8d0-0775-4ad3-b00b-2a36a1faa836-字彙十二卷首.末.附韻法直圖.韻法橫圖.明梅膺祚音釋.清康熙刻本.pdf'], status: 'planned' },
      { edition: '明萬曆四十三年（1615）鹿角山房藏版刻本（綫裝改洋裝二冊，PPN334366863X）', year: '1615', holder: 'Staatsbibliothek zu Berlin', href: 'https://digital.staatsbibliothek-berlin.de/werkansicht?PPN=PPN334366863X', iiif: 'https://content.staatsbibliothek-berlin.de/dc/334366863X/manifest', credit: 'allen', brief: '十二集首末各一卷，附《韻法直圖》《韻法橫圖》，李世澤參與。', sources: ['#2196 (玄晖allen, Syzygy)'], status: 'planned' }] },
    { title: '正字通', by: '張自烈', volumes: '12集', desc: '明末張自烈撰、清初廖文英刊行之大型字書，承襲《字彙》214部首而詳加考辨訂補。', credit: '千千结', editions: [
      { edition: '清白鹿書院刊本', year: '1644/1911', holder: NAJ, href: commons('NAJDA-278-0124_正字通1.pdf'), source: 'zhengzitong-naj', status: 'published' },
      { edition: '清畏堂刊本 康熙二十四年（1685）序', year: '1685?', holder: HYL, href: harvard(4322345), source: 'zhengzitong-hyl', status: 'published' },
      { edition: '清畏堂 清康熙間刻本', year: '1662/1722', holder: NLC, href: archive('nlc-892-312002104797-327428'), source: 'zhengzitong-nlc', status: 'published' }] },
    { title: '字林考逸', by: '任大椿撰、陶方琦補本、諸可寶補附錄', volumes: '8卷（附錄1卷、補本1卷、附錄1卷）', desc: '清任大椿輯錄晉呂忱《字林》佚文與反切（陶方琦續補、諸可寶補附錄），取自《原本玉篇》殘卷、《經典釋文》及《一切經音義》等古籍引文。', sources: ['#1877 (Syzygy)'], credit: 'Syzygy', editions: [
      { edition: '清光緒十六年（1890）江蘇書局刊本（Wikimedia Commons分冊）', year: '1890', holder: '華東師範大學圖書館', href: commons('字林考逸(一).djvu'), status: 'planned' }] },
    { title: '說文解字', by: '許慎', volumes: '15卷（540部）', desc: '東漢永元十二年（100）許慎撰，中國首部按部首系統分析小篆字形與本義之字書，今通行北宋徐鉉校定大徐本。', credit: 'Kushim Jiang', editions: [
      { edition: '同治十二年（1873）番禺陳昌治校刊本', year: '1873', holder: '京都大学人文科学研究所', book: '說文解字', source: 'codh-tensho:TE00039', credit: 'mkpoli', brief: '陳昌治一篆一行本，據孫星衍平津館本改刻，為近代最便檢閱之大徐本。', status: 'published' },
      { edition: '同治十二年（1873）番禺陳昌治校刊本（十五卷）', year: '1873', holder: NLC, href: commons('NLC892-312002098744-312888 說文解字 十五卷 第1冊.pdf'), credit: 'allen', status: 'planned' },
      { edition: '大徐本 額勒布舊藏宋本（十五卷，元修本，索書號09588）', year: '960/1279', holder: NLC, credit: 'allen', brief: '北宋原刻大徐本元修本，為清孫星衍、藤花榭覆刻之祖本。', status: 'underway' },
      { edition: '唐寫本說文解字木部箋異（光緒十三年長洲張氏儀許廬刊本，ホ04 00621 0002）', year: '1887', holder: WUL, credit: 'allen', brief: '清莫友芝據唐寫本木部殘卷所作箋異，保存未經二徐改訂之唐代《說文》舊貌。', status: 'underway' },
      { edition: '唐寫本說文解字木部箋異（莫友芝箋異）', year: '1862/1874', holder: NCL, href: commons('NCL-00958 唐寫本說文解字木部箋異.pdf'), credit: 'Misura', sources: ['國家圖書館（臺北）著錄: 清同治間原刊本'], status: 'planned' }] },
    { title: '說文解字繫傳', by: '徐鍇', volumes: '40卷', desc: '南唐徐鍇撰小徐本《說文》，含通釋三十卷及部敘、通論、祛妄等十卷。', credit: 'allen', editions: [
      { edition: '小徐本 述古堂抄本前三十卷配殘宋本後十卷', holder: '', status: 'planned' },
      { edition: '說文解字繫傳通釋四十卷', holder: '國立公共資訊圖書館', href: commons('NLPI-31120002350113 說文解字繫傳通釋(一); 40卷.pdf'), status: 'planned' }] },
    { title: '說文長箋', by: '趙宧光', volumes: '100卷', desc: '明末趙宧光撰《說文》箋釋，偏重六書字形流變與篆草俗體辨析。', credit: '千千结', editions: [
      { edition: '明萬曆丙午（1606）趙宧光初刻本（殘本，存六十四卷：卷一至五十、卷七十七至八十五、卷九十二至九十六）', year: '1606', holder: '四川省圖書館', credit: 'Syzygy', brief: '初刻殘本，作校勘本。', sources: ['#1831 (Syzygy)'], status: 'planned' },
      { edition: '明崇禎四年（1631）趙均小宛堂重刻本', year: '1631', holder: NAJ, href: naj(1070655), credit: 'Syzygy', brief: '通行完本，北圖、北大、故宮、天一閣等廣藏，擬作裁切底本。', sources: ['#1831 (Syzygy)', '#2308 (玄晖allen, 2026-12-15)'], status: 'planned' },
      { edition: '明崇禎六年（1633）徐氏介石居刊本（原江蘇省立國學圖書館藏一部八十册，今未見著録，存疑）', year: '1633', holder: '', credit: 'Syzygy', brief: '舊錄著錄八十冊，今全國善本書目未見，待核。', sources: ['#1831 (Syzygy)'], status: 'planned' },
      { edition: '清康熙甲申（1704）程氏刻本', year: '1704', holder: '', credit: 'Syzygy', status: 'planned' }] },
    { title: '說文通詁', by: '杜肇綸', volumes: '14卷', desc: '杜肇綸仿《爾雅》釋詁、釋言之例，類聚《說文》同訓之字並加疏證，分七百四十目。', credit: '千千结', editions: [
      { edition: '稿本（十四卷，四冊，原件編號 GJ2312758）', year: '1949/1958', holder: '上海圖書館', href: commons('Shanghai 說文通詁十四卷.pdf'), volumes: '4冊', pageCount: 346, credit: '千千结', brief: '自序署「歲在屠維赤奮若寎月」（1949年農曆三月）。卷首杜鎬撰事略記杜肇綸字德椿、號經侯，松江人，生於光緒九年（1883），卒於戊戌正月（1958）。館藏著錄作民國稿本。', sources: ['#zh (千千结, 2026-12-08)', '#zh (Syzygy, 2026-12-08)', '杜鎬《先叔父經侯公事略》, 本書卷首 (第3–5頁)', 'Wikimedia Commons 著錄 (2026-12-27): 杜肇綸撰, 民國稿本, 上海圖書館 GJ2312758'], status: 'planned' }] },
    { title: '說文解字攷異', by: '姚文田、嚴可均撰，姚覲元校補', volumes: '15卷', desc: '清姚覲元校勘《說文》諸本異文之作；另王仁俊《三編》僅存稿本未見公開影像。', sources: ['#1829 (Syzygy)'], credit: '千千结', editions: [
      { edition: '清光緒初姚氏咫進齋刊本', year: '1875/1908', holder: '', credit: 'Syzygy', brief: '唯一完整通行刊本，擬作裁切底本；其餘稿本與抄本多為殘帙，供校勘對讀。', sources: ['#1829 (Syzygy)'], status: 'planned' },
      { edition: '清稿本（十五卷，八冊，善000816）', year: '1644/1911', holder: '浙江圖書館', href: commons('ZJLib-6264eb880aa54158f3941193-1 說文解字攷異十五卷 第1冊.pdf'), status: 'planned' },
      { edition: '稿本（二部）', holder: NLC, credit: 'Syzygy', status: 'planned' },
      { edition: '清姚覲元批校稿本（殘存四卷，卷一至四）', year: '1644/1911', holder: '浙江圖書館', credit: 'Syzygy', status: 'planned' },
      { edition: '稿本（殘一卷，卷四上）', holder: '旅順圖書館', credit: 'Syzygy', status: 'planned' },
      { edition: '清道光十三年（1833）許槤跋自抄本', year: '1833', holder: '上海圖書館', credit: 'Syzygy', status: 'planned' },
      { edition: '清葉名灃寶芸齋抄本，清沈樹鏞校（殘存十三卷，缺卷七、八）', year: '1644/1911', holder: NLC, credit: 'Syzygy', status: 'planned' }] },
    { title: '說文解字注', by: '段玉裁', volumes: '30卷', desc: '清嘉慶二十年（1815）經韻樓刻成，集乾嘉小學之大成，詳考字形、本義、引申與古音。', credit: '千千结', editions: [
      { edition: '民國十九年（1930）上海商務印書館影印經韻樓本（十八冊，CADAL掃描分冊）', year: '1815', holder: '武漢大學圖書館', href: commons('CADAL09010233 說文解字注·（一）.djvu'), status: 'planned' }] },
    { title: '說文段注訂', by: '鈕樹玉', volumes: '8卷', desc: '清鈕樹玉訂正段玉裁《說文解字注》之專書，具體底本待核。', sources: ['#2019 (千千结)'], credit: '千千结', editions: [] },
    { title: '說文句讀', by: '王筠', volumes: '30卷', desc: '清道光間王筠彙集段、桂、嚴諸家說折衷釋讀《說文》，具體底本待核。', sources: ['#2019 (千千结)'], credit: '千千结', editions: [] },
    { title: '說文新附', by: '徐鉉', desc: '北宋徐鉉校定大徐本《說文》時附錄於各部末之402個後起字，具體底本待核。', sources: ['#2019 (千千结)'], credit: '千千结', editions: [] },
    { title: '說文新附考', by: '鈕樹玉', volumes: '6卷', desc: '清鈕樹玉考辨徐鉉《說文》新附字之本字與源流，具體底本待核。', sources: ['#2019 (千千结)'], credit: '千千结', editions: [] },
    { title: '說文通訓定聲', by: '朱駿聲', volumes: '18卷', desc: '清道光間朱駿聲以古韻十八部統攝《說文》諸字並析本義、轉注、假借之專書。', sources: ['#2019 (千千结)'], credit: '千千结', editions: [
      { edition: '說文通訓定聲（Wikimedia Commons分冊）', year: '1848?', holder: '', href: commons('說文通訓定聲(一).djvu'), credit: '千千结', sources: ['#2019 (千千结)', '羅惇衍序（掃描第6頁）: 道光二十有八年歲在著雍涒灘元月'], status: 'planned' }] },
    { title: '說文解字義證', by: '桂馥', volumes: '50卷', credit: '千千结', sources: ['#2231 (千千结)'], desc: '清桂馥撰，五十卷，廣徵先秦兩漢典籍用例以證《說文》本義。', editions: [
      { edition: '說文解字義證（Wikimedia Commons分冊）', year: '1852?', holder: '', href: commons('說文解字義證(一).djvu'), credit: '千千结', sources: ['#2231 (千千结)', '版心: 連筠簃叢書 靈石楊氏栞；刊年據CiNii影印本注記「清咸豊二年(1852) 連筠簃叢書の影印」 https://ci.nii.ac.jp/ncid/BA40310856'], status: 'planned' }] },
    { title: '說文解字音韻表', by: '江沅', volumes: '17卷', credit: '千千结', sources: ['#2231 (千千结)'], desc: '清江沅撰，十七卷，按古韻十七部編排《說文》諸字。', editions: [] },
    { title: '說文諧聲孳生述', by: '陳立', credit: '千千结', sources: ['#2231 (千千结)'], desc: '清陳立撰，考述《說文》諧聲字之聲符孳乳系統。', editions: [] },
    { title: '重刊許氏說文解字五音韻譜', by: '李燾', volumes: '12卷', desc: '南宋李燾依《集韻》韻次重編《說文》540部以便檢字，宋元明間廣為流行。', credit: 'allen', editions: [
      { edition: '宋刻元明遞修本（中國書店藏）', year: '960/1279', holder: '中國書店', status: 'planned' },
      { edition: '明內府刻本（十二卷，八冊，善000804）', year: '1368/1644', holder: '浙江圖書館', href: commons('ZJLib-6264eb870aa54158f394117c-1 重刊許氏說文解字五音韻譜十二卷 第1冊.pdf'), credit: 'Syzygy', sources: ['#1770 (Syzygy)'], status: 'planned' },
      { edition: '明內府刻本（請求番号 021-37-12）', year: '1368/1644', holder: '龍谷大学図書館', credit: 'Syzygy', status: 'planned' },
      { edition: '明天啓七年（1627）世裕堂刻本', year: '1627', holder: 'Bayerische Staatsbibliothek', credit: '千千结', status: 'planned' },
      { edition: '重刊許氏說文解字五音韻譜（十二卷）', holder: PKU, href: commons('CADAL02046041 重刊許氏說文解字五音韻譜（一）.djvu'), status: 'planned' }] },
    { title: '說文解字韻譜', by: '徐鍇', volumes: '10卷', desc: '南唐徐鍇將《說文》篆文改依四聲韻次編排，便於以音檢篆。', credit: 'allen', editions: [
      { edition: '十卷本 康熙五十五年（1716）常熟陸琪抄本', year: '1716', holder: NCL, status: 'planned' },
      { edition: '說文解字韻譜十卷', year: '1864', holder: NLC, href: commons('NLC892-002278579-313682 說文解字韻譜 十卷 第1冊.pdf'), sources: ['中國國家圖書館著錄: 吳縣馮桂芬清同治3年[1864]刻本'], status: 'planned' }] },
    { title: '干祿字書', by: '顏元孫', volumes: '1卷', desc: '唐顏元孫撰正字字書，依四聲編次，分「俗」「通」「正」三體以規範科舉書寫。', editions: [
      { edition: '干祿字書一卷刻本', year: '1817', holder: NDL, href: commons('NDL2539641 干祿字書1卷.pdf'), source: 'ganlu-zishu-ndl', sources: ['国立国会図書館書誌: 文化14刊(官版)'], status: 'published' },
      { edition: '宋重刻石拓本（紫禁城出版社影印，張瑋舊藏本）', year: '1142', holder: PM, href: 'https://www.dpm.org.cn/Uploads/pdf/1927/T00071_00.pdf#page=1', credit: 'Syzygy', brief: '南宋紹興十二年（1142）重刻湖州石本之張瑋舊藏拓本（故宮院刊圖1）。', sources: ['#1844 (Syzygy)', '#2052'], status: 'planned' },
      { edition: '宋重刻石拓本（河北教育出版社影印，國圖02622）', year: '960/1279', holder: NLC, href: 'https://oss.clcn.net.cn/bjgujibaohu/Editor/server/upload/uploadfiles/2014-02-20-03f1aa5744-3965-4b0d-a864-93742c560c9f.pdf#page=22', credit: 'Syzygy', sources: ['#2052'], status: 'planned' },
      { edition: '宋重刻石拓本（殘泐不全）', year: '960/1279', holder: NLK, credit: 'Syzygy', status: 'planned' }] },
    { title: '五經文字', by: '張參', volumes: '3卷', desc: '唐大曆十一年（776）張參奉勅刊定五經字樣，分160部，正定經典楷體。', editions: [
      { edition: '五經文字三卷刻本', year: '1810', holder: WUL, href: commons('WUL-ro12_00250_五經文字_1.pdf'), source: 'wujing-wenzi-wul', sources: ['早稲田大学図書館書誌: 文化7[1810]'], status: 'published' },
      { edition: '唐開成石經本（京大人文研石刻拓本TOU1544A–J）', year: '837', stone: '837', holder: '京都大学人文科学研究所', href: 'http://kanji.zinbun.kyoto-u.ac.jp/db-machine/imgsrv/takuhon/type_a/html/tou1544a.html', credit: 'Syzygy', brief: '屬原石系統（與早稻田藏刻本同屬原石系統）；開成二年（837）刻石，拓本反映嘉靖地震後石刻現狀。', sources: ['#2365 (Syzygy, 2026-12-15)'], status: 'planned' },
      { edition: '清初席氏釀華艸堂影宋抄本（中華再造善本影印，ZHSY100012）', year: '1644/1911', holder: ZHSY, href: commons('ZHSY100012 五經文字 唐張參撰 清初席氏釀華艸堂影宋抄本.pdf'), pageCount: 85, credit: 'Syzygy', sources: ['#3163 (Misura, Syzygy, 2026-12-08)'], status: 'planned' }] },
    { title: '九經字樣', by: '唐玄度', volumes: '1卷', desc: '唐開成二年（837）唐玄度撰，補《五經文字》未備，與《五經文字》同刻於開成石經。', editions: [
      { edition: '新加九經字樣一卷刻本', holder: WUL, href: commons('WUL-i04_01919_0805_新加九經字樣.pdf'), source: 'jiujing-ziyang-wul', status: 'published' },
      { edition: '唐開成石經本（京大人文研石刻拓本TOU1544A–J）', year: '837', stone: '837', holder: '京都大学人文科学研究所', href: 'http://kanji.zinbun.kyoto-u.ac.jp/db-machine/imgsrv/takuhon/type_a/html/tou1544a.html', credit: 'Syzygy', brief: '屬原石系統（與早稻田藏刻本同屬原石系統）；開成二年（837）刻石，拓本反映嘉靖地震後石刻現狀。', sources: ['#2365 (Syzygy, 2026-12-15)'], status: 'planned' },
      { edition: '清抄本（底本待補）', year: '1644/1911', holder: '', credit: 'Syzygy', brief: '清代抄本系統，公開掃描連結待補。', sources: ['#3163 (Misura, Syzygy, 2026-12-08)'], status: 'planned' }] },
    { title: '佩觿', by: '郭忠恕', volumes: '3卷', desc: '北宋郭忠恕撰正字辨似專書，辨析形近、音近易混之字。', editions: [
      { edition: '佩觿三卷刻本', year: '1710', holder: NLC, href: commons('NLC892-411999016491-35201 佩觿.pdf'), source: 'peixi-nlc', sources: ['中國國家圖書館著錄: 張士俊清康熙49年[1710]刻本，澤存堂五種本'], status: 'published' }] },
    { title: '復古編', by: '張有', volumes: '2卷', desc: '北宋張有撰正字專書，據《說文》正定俗字訛體，附葛鳴陽校正與附錄。', credit: '千千结', sources: ['#2231 (千千结)'], editions: [
      { edition: '刻本（附葛鳴陽校正一卷、附錄一卷，二冊）', year: '1781', holder: '浙江圖書館', href: commons('ZJLib-6264eb830aa54158f394113c-1 復古編二卷；復古編校正一卷；復古編附錄一卷 第1冊.pdf'), volumes: '2冊', brief: '5行16字，小字雙行16字，白口，四周單邊，含篆字大字。', sources: ['浙江圖書館著錄: 清乾隆四十六年安邑葛鳴陽刻本，牌記「乾隆辛丑安邑葛氏借新安程氏舊寫本登板」'], status: 'planned' }] },
    { title: '字鑑', by: '李文仲', volumes: '5卷', desc: '元代李文仲撰正字書，按四聲分韻辨析正、俗、通、訛字形。', credit: '千千结', sources: ['#2231 (千千结)'], editions: [
      { edition: '民國二十一年（1932）陳氏袌殷堂石印本（五卷五冊，索書號005984）', year: '1932', holder: '溫州市圖書館', href: commons('WZLib-DB-213506 字鑑五卷（第一冊卷一）.pdf'), volumes: '5冊', status: 'planned' }] },
    { title: '字通', by: '李從周', volumes: '1卷', credit: '千千结', sources: ['#2231 (千千结)'], desc: '南宋李從周撰，一卷，依《說文》考辨楷書偏旁正俗。', editions: [] },
    { title: '倭楷正訛', by: '太宰春台', lang: 'ja', volumes: '1巻', desc: '江戸中期に太宰春台が著した字様書（宝暦三年・1753初刊）。日本通用の俗字・訛字や省文・略体を掲げて正楷を弁正する。', sources: ['#2633 (千千结, 2026-12-17)'], credit: '千千结', editions: [
      { edition: '明和三年（1766）刊本（1冊、請求記号W52-2/D49）', year: '1766', holder: '国立国語研究所', href: 'https://dglb01.ninjal.ac.jp/ninjaldl/bunken.php?title=wakaiseika', iiif: 'https://dglb01.ninjal.ac.jp/ninjaldl/wakaiseika/001/manifest.json', volumes: '1冊', pageCount: 72, credit: '小隹', sources: ['国立国語研究所著録: 1766[明和3]年刊、資料ID 1002364311', '小隹, 2026-12-28'], status: 'planned' }] },
    { title: '正楷録', by: '近藤篤（西涯）', lang: 'ja', volumes: '3巻', desc: '江戸中期に近藤西涯が著した字様書（寛延三年・1750序刊）。正字・俗字・異体字の用例を広く収めて楷書字形を弁別する。', sources: ['#2633 (千千结, 2026-12-17)'], credit: '千千结', editions: [] },
    { title: '同文通考', by: '新井白石', lang: 'ja', volumes: '4巻', desc: '新井白石が著した文字論書。没後、新井白蛾の序（宝暦十年・1760）を付して刊行された。', sources: ['#zh (千千结, 2026-12-18)'], credit: '千千结', editions: [
      { edition: '宝暦十年（1760）刊本（四冊、請求番号207-0370）', year: '1760', holder: NAJ, href: naj(1237647), iiif: 'https://www.digital.archives.go.jp/api/iiif/4361291/manifest.json', aliases: ['https://www.digital.archives.go.jp/api/iiif/4361292/manifest.json', 'https://www.digital.archives.go.jp/api/iiif/4361293/manifest.json', 'https://www.digital.archives.go.jp/api/iiif/4361294/manifest.json'], volumes: '4冊', pageCount: 159, credit: 'allen', sources: ['#zh (玄晖allen, 2026-12-18)'], status: 'planned' },
      { edition: '写本（書写年不明、7冊、請求記号ホ02 00107）', holder: WUL, href: commons('WUL-ho02 00107 同文通考 1.pdf'), aliases: Array.from({ length: 6 }, (_, i) => commons(`WUL-ho02 00107 同文通考 ${i + 2}.pdf`)), volumes: '7冊', pageCount: 215, credit: '千千结', sources: ['submission 0e88f891 (qqj-jj, 2026-12-18)'], status: 'planned' }] },
    { title: '漢隸字源', by: '婁機', volumes: '5卷', desc: '南宋婁機輯錄漢代碑刻隸書字形，按四聲分韻排比並附碑目。', credit: '千千结', sources: ['#2231 (千千结)'], editions: [
      { edition: '宋慶元間刊嘉定五年修補本（六冊，索書號110.2 00988）', year: '1195/1200', holder: NCL, href: commons('NCL-00988 漢隸字源.pdf'), volumes: '6冊', pageCount: 375, status: 'planned' },
      { edition: '明末虞山毛氏汲古閣刊本（五卷附碑目一卷，六冊，索書號110.2 00989）', year: '1368/1644', holder: NCL, href: commons('NCL-00989 漢隸字源.pdf'), volumes: '6冊', status: 'planned' }] },
    { title: '隸辨', by: '顧藹吉', volumes: '8卷', desc: '清代顧藹吉輯考漢碑隸書異體，依韻編次並附偏旁與碑考。', editions: [
      { edition: '日本寬政四年（1792）和刻本（CNTS-00047690708）', year: '1792', holder: NLK, href: commons('CNTS-00047690708 隸辨.pdf'), status: 'planned' }] },
    { title: '汗簡', by: '郭忠恕', volumes: '7卷', desc: '北宋郭忠恕輯錄傳世石刻與古文典籍之古文奇字，依《說文》部首編排。', editions: [
      { edition: '汗簡七卷刻本', year: '1703?', holder: NAJ, href: commons('NAJDA-278-0085 汗簡1.pdf'), sources: ['国立公文書館書誌: 刊本（序刊），清康煕42年'], status: 'planned' }] },
    { title: '古文四聲韻', by: '夏竦', volumes: '5卷', desc: '北宋夏竦輯錄古文奇字，按四聲韻部排列。', editions: [
      { edition: '新集古文四聲韻五卷刻本（四冊，WUL-ho04 00037）', year: '1779?', holder: WUL, href: commons('WUL-ho04_00037_新集古文四聲韻_1.pdf'), source: 'guwen-sishengyun-wul', totalVolumes: 5, brief: '早稲田大学図書館藏清代刻本（五卷四冊），目前已切卷三至卷五部分葉面，尚待補齊全卷。', sources: ['早稲田大学図書館書誌: 乾隆44[1779]跋'], status: 'underway' },
      { edition: '集古文韻（殘卷）', holder: '', credit: 'allen', sources: ['#2300 (玄晖allen, 2026-12-15)'], status: 'planned' }] },
    { title: '集篆古文韻海', by: '杜從古', volumes: '5卷', desc: '宋代杜從古輯錄歷代篆書與古文奇字，按四聲韻部排列。', credit: 'Syzygy', editions: [
      { edition: '清嘉慶元年（1796）項世英抄本（二冊）', year: '1796', holder: NLC, href: commons('NLC892-411999014686-116138 集篆古文韻海 第1冊.pdf'), status: 'planned' }] },
    { title: '集鐘鼎古文韻選', by: '釋道泰', volumes: '5卷', desc: '明代釋道泰輯錄鐘鼎彝器古文，按四聲韻次編排。', credit: 'Syzygy', editions: [] },
    { title: '金石韻府', by: '朱雲輯篆、俞顯謨校正', volumes: '5卷', desc: '明代朱雲輯錄鐘鼎碑刻古文奇字，按平上去入韻次編排，為清《訂正六書通》之重要底本。', credit: 'Syzygy', editions: [
      { edition: '明雲間俞顯謨校正明刻本（五卷）', year: '1368/1644', holder: '天一閣博物院', credit: '千千结', sources: ['#2014 (千千结)'], status: 'planned' },
      { edition: '明雲間俞顯謨刊朱印本（五卷）', year: '1368/1644', holder: NCL, href: commons('NCL-01023 金石韻府.pdf'), volumes: '2冊', pageCount: 270, credit: '千千结', brief: '索書號110.2 01023。', sources: ['#2014 (千千结)', '國家圖書館著錄（NCL-01023，Wikimedia Commons）：明雲間俞顯謨刊朱印本'], status: 'planned' }] },
    { title: '廣金石韻府', by: '林尚葵輯、李根校正', volumes: '5卷', desc: '明末清初林尚葵增廣明朱雲《金石韻府》而成之古文篆書韻書（已有明崇禎九年1636蓮菴本、清康熙九年1670賴古堂本等），按平上去入韻次排列。', sources: ['#2014 (千千结)', '#2052'], credit: '千千结', editions: [
      { edition: '清抄本（五冊，原件編號 GJ2303956）', year: '1644/1911', holder: '上海圖書館', href: commons('Shanghai_廣金石韻府五卷.pdf'), volumes: '5冊', pageCount: 252, credit: '千千结', brief: '26.5×17.7cm，黑格白口，四周單邊；藏印有烏程周氏夢坡室所藏、錫保堂等。', sources: ['#2014 (千千结)', '#2052', '#2353 (玄晖allen, 2026-12-15)'], status: 'planned' }] },
    { title: '增廣金石韻府', by: '朱時望編、林尚葵廣輯、周亮工鑑定、張鳳藻增訂並篆刊', volumes: '不分卷（附玉篇字略1卷）', desc: '清咸豐間巴郡張鳳藻據《廣金石韻府》增訂篆刊之金石篆字韻書，附《玉篇字略》一卷。', sources: ['#2014 (千千结)'], credit: '千千结', editions: [
      { edition: '清咸豐七年（1857）巴郡張鳳藻理董軒刊本（理董軒增廣金石韻府，不分卷，附玉篇字略一卷）', year: '1857', holder: '', credit: '千千结', sources: ['#2014 (千千结)'], status: 'planned' }] },
    { title: '奇字韻', by: '楊慎', volumes: '5卷', desc: '明楊慎撰古文奇字韻書，按四聲韻部輯錄經史碑刻異體與古文。', sources: ['#2085 (千千结)'], credit: '千千结', editions: [
      { edition: '清刻本（李調元校定，二冊，索書號 FGPG 字139 75603）', year: '1644/1911', holder: NLC, href: 'https://guji.nlc.cn/resource/resourceDetail?id=1002486&type=ziyuan', volumes: '2冊', credit: '千千结', brief: '10行20字，小字雙行同，白口，四周雙邊，單魚尾。', sources: ['#2085 (千千结)', '#2346 (玄晖allen, 2026-12-15)'], status: 'planned' }] },
    { title: '奇字名', by: '李調元', volumes: '12卷', desc: '清李調元撰，收於所編叢書《函海》。', sources: ['#2755 (千千结, 2026-12-18)'], credit: '千千结', editions: [
      { edition: '《函海》本（卷一至八，請求番号子276-0001）', holder: NAJ, href: 'https://www.digital.archives.go.jp/item/621300', iiif: 'https://www.digital.archives.go.jp/api/iiif/621300/manifest.json', links: [{ label: '一至八', href: 'https://www.digital.archives.go.jp/item/621300' }, { label: '七至十二', href: 'https://www.digital.archives.go.jp/item/588599' }], aliases: ['https://www.digital.archives.go.jp/img/621300', 'https://www.digital.archives.go.jp/item/588599'], pageCount: 82, credit: '千千结', brief: '卷七至十二見另一部《函海》（請求番号371-0042，昌平坂學問所舊藏），館方未公開影像。', sources: ['#2755 (千千结, 2026-12-18)', 'submission b538d05d (qqj-jj, 2026-12-18)'], status: 'planned' }] },
    { title: '通志·六書略', by: '鄭樵', volumes: '5卷', desc: '南宋鄭樵《通志》二十略之一，論六書與文字構造；別出單行。', sources: ['#2729 (千千结, 2026-12-18)'], credit: '千千结', editions: [
      { edition: '享保十六年（1731）京師刊本《通志六書略七音略》（一冊）', year: '1731', holder: '東北大学附属図書館', href: 'https://touda.tohoku.ac.jp/portal/item/10050020000421', iiif: 'https://touda.tohoku.ac.jp/collection/iiif/metadata/10050020000421/manifest.json', volumes: '1冊', credit: '千千结', brief: '六書略、七音略合刊，25丁＋7丁；題簽作「上」。', sources: ['#2729 (千千结, 2026-12-18)'], status: 'planned' }] },
    { title: '六書故', by: '戴侗', volumes: '33卷', desc: '宋末元初戴侗撰，依九類（數、天文、地理、人、動物、植物、工事、雜、疑）重編《說文》並參引鐘鼎古文。', editions: [
      { edition: '六書故三十三卷刻本', year: '1271/1368', holder: NLC, href: commons('NLC892-412004000220-141165 六書故 六書通釋 第1冊.pdf'), sources: ['中國國家圖書館著錄: 元[1271-1368]刻本'], status: 'planned' },
      { edition: '清影元抄本（二十冊，善000080，帶補配）', year: '1644/1911', holder: '溫州市圖書館', volumes: '20冊', credit: 'Syzygy', brief: '（宋）戴侗撰、（元）戴隆校；7行17字，小字雙行17字，白口，左右雙邊。', sources: ['#2213 (玄晖allen, Syzygy, 2026-12-12)', 'Reference ID: 5d62bc9e-75da-4c6b-bbaf-fe967cd5b4b1-六书故三十三卷六书通释一卷 清影元抄本 温州市图书馆 善000080.zip'], status: 'planned' }] },
    { title: '六書統', by: '楊桓', volumes: '20卷', desc: '元大德間楊桓撰，依六書分類統攝古文、大篆、小篆字形。', credit: '千千结', editions: [
      { edition: '元至大元年（1308）江浙行省儒學刻元明遞修本（善本書號03294，十六冊）', year: '1308', holder: NLC, href: commons('NLC892-412004000216-117813 六書統 第1冊.pdf'), credit: 'allen', sources: ['#1855 (玄晖allen)', '#1905 (玄晖allen)'], status: 'planned' },
      { edition: '元至大元年（1308）江浙行省儒學刻元明遞修本（二十卷）', year: '1308', holder: '南京圖書館', href: commons('NJlib-0112127-0001_六書統二十卷.pdf'), credit: 'allen', brief: '與國圖藏本同屬至大刻元明遞修本，可據補缺葉。', sources: ['#1892 (玄晖allen)'], status: 'planned' },
      { edition: '明刊本（十三冊，請求番号 経049-0001，紅葉山文庫舊藏）', year: '1368/1644', holder: NAJ, href: naj(1070016), credit: '千千结', status: 'planned' }] },
    { title: '六書統溯源', by: '楊桓', volumes: '12卷', credit: '千千结', sources: ['#2231 (千千结)'], desc: '元楊桓撰，十二卷，溯源六書構形體例，與《六書統》並行。', editions: [] },
    { title: '六書正譌', by: '周伯琦', volumes: '5卷', desc: '元至正十一年（1351）周伯琦撰，按平上去入韻次以小篆正定俗體訛字。', credit: '千千结', editions: [
      { edition: '明崇禎七年（1634）胡正言十竹齋刻本（五卷，胡正言篆刻）', year: '1634', holder: NCL, href: commons('NCL-01009 六書正譌.pdf'), volumes: '6冊', pageCount: 310, credit: '千千结', brief: '掃描為國家圖書館（臺北）藏本，索書號110.2 01009，附說文字原一卷；南京圖書館亦藏。胡正言十竹齋篆刻本；另存元至正十五年（1355）平江郡守高德基刊本及內閣文庫藏本。', sources: ['#1855 (千千结, Syzygy)', '國家圖書館著錄（NCL-01009，Wikimedia Commons）：明崇禎甲戌(七年, 1634)海陽胡氏十竹齋刊本'], status: 'planned' },
      { edition: '華盛頓大學圖書館藏本（HathiTrust wau.39352044208189）', holder: 'University of Washington Libraries', href: 'https://babel.hathitrust.org/cgi/pt?id=wau.39352044208189', credit: 'allen', sources: ['#1855 (玄晖allen)'], status: 'planned' }] },
    { title: '六書彙編', volumes: '24卷', desc: '二十四卷本六書字形彙編，收錄歷代古文篆隸字體。', sources: ['#1945 (千千结)'], credit: '千千结', editions: [
      { edition: '上海圖書館藏本（二十四卷，Wikimedia Commons分冊PDF）', holder: '上海圖書館', href: commons('Shanghai 六書彙編二十四卷 part 01.pdf'), sources: ['#1945 (千千结)'], status: 'planned' }] },
    { title: '六書精蘊', by: '魏校', volumes: '6卷（附音釋1卷）', desc: '明正德嘉靖間魏校撰，以六書析論古文大篆字源，附徐官《音釋》一卷。', sources: ['#1945 (千千结)'], credit: '千千结', editions: [
      { edition: '明刊本（六卷，請求番号 278-0102，六冊）', year: '1368/1644', holder: NAJ, href: commons('NAJDA-278-0102 六書精薀1.pdf'), aliases: [naj(1070018), ...Array.from({ length: 5 }, (_, i) => commons(`NAJDA-278-0102 六書精薀${i + 2}.pdf`))], credit: 'allen', brief: '全六冊（天一閣本僅存卷四、卷五）。', sources: ['#1945 (玄晖allen, 千千结)'], status: 'planned' }] },
    { title: '六書通', by: '閔齊伋撰、畢弘述訂', volumes: '10卷', desc: '清順治間閔齊伋輯、畢弘述增訂之篆文字典，按韻編排歷代印篆、古文異體。', sources: ['#1945 (千千结)'], credit: '千千结', editions: [
      { edition: '訂正六書通（十卷，CADAL掃描本）', holder: '', href: commons('CADAL3006632 訂正六書通.djvu'), brief: '另有中國人民大學圖書館藏清康熙五十九年（1720）基聞堂刻本（勝於乾隆刻本）。', sources: ['#1945 (千千结)'], status: 'planned' },
      { edition: '明治二十七年（1894）刊本（上・中・下三冊）', year: '1894', holder: NDL, href: ndl(853280), aliases: [ndl(853281), ndl(853282)], credit: 'allen', sources: ['#1945 (千千结, 玄晖allen)'], status: 'planned' }] },
    { title: '六書賦音義', by: '張士佩', volumes: '20卷', desc: '明萬曆間張士佩撰，以賦體分類排比字形並附音義訓釋，保存明代字書俗字與正體對照。', credit: '千千结', editions: [
      { edition: '明萬曆三十三年（1605）序刊本（二十卷，請求番号 278-0191，八冊）', year: '1605?', holder: NAJ, href: commons('NAJDA-278-0191 六書賦音義1.pdf'), aliases: Array.from({ length: 7 }, (_, i) => commons(`NAJDA-278-0191 六書賦音義${i + 2}.pdf`)), credit: '千千结', status: 'planned' }] },
    { title: '六書本義', by: '趙撝謙', volumes: '12卷（首1卷，附童蒙習句1卷）', desc: '明洪武間趙撝謙撰六書專書，析論象形、指事、會意、諧聲、轉注、假借源流。', sources: ['#1964 (玄晖allen)'], credit: 'allen', editions: [
      { edition: '明萬曆間見過齋刻本（請求番号 経049-0004，與《俗書刊誤》合刻，六冊）', year: '1573/1620', holder: NAJ, href: naj(1071998), credit: 'allen', sources: ['#1964 (玄晖allen)'], status: 'planned' }] },
    { title: '洪武正韻', by: '樂韶鳳等', volumes: '16卷', desc: '明洪武八年（1375）奉勅編纂的官修韻書，定本76韻，另有早期80韻本存世。', editions: [
      { edition: '欽定四庫全書本（清乾隆間寫本影印）', year: '1736/1795', holder: '', href: commons('洪武正韻卷一.pdf'), source: 'hongwu-zhengyun-commons', brief: '七十六韻定本系統。', status: 'published' },
      { edition: '八十韻本 明初刊本（十六卷，卷四至六配明抄本，索書號16636）', year: '1368/1644', holder: NLC, credit: 'allen', brief: '明初八十韻本孤罕見證，卷四至六配明抄本。', sources: ['#1834 (玄晖allen)'], status: 'underway' },
      { edition: '明刊本（十六卷，附李畿《玉鍵釋義》二卷，請求番号 経044-0019，八冊）', year: '1368/1644', holder: NAJ, href: naj(1071828), iiif: 'https://www.digital.archives.go.jp/api/iiif/2318950/manifest.json', aliases: Array.from({ length: 7 }, (_, i) => `https://www.digital.archives.go.jp/api/iiif/${2318951 + i}/manifest.json`), pageCount: 708, credit: 'allen', brief: '紅葉山文庫舊藏，第七至八冊附李畿《玉鍵釋義》二卷。', sources: ['#zh (allen, 2026-12-17)', naj(1071828)], status: 'planned' },
      { edition: '明嘉靖四十年（1561）劉以節刊本（十六卷）', year: '1561', holder: HYL, credit: '千千结', sources: ['#zh (千千结, 2026-12-17)', 'Reference ID: 72dccf67-682a-40d8-9880-58de621c25a0-洪武正韵.十六卷.明.乐韶凤等奉敕撰.明嘉靖四十年刘以节刊本.pdf'], status: 'planned' },
      { edition: '明萬曆刻本（十六卷）', year: '1573/1620', holder: '天一閣博物院', pageCount: 478, credit: '千千结', sources: ['#zh (千千结, 2026-12-17)', '#2718 (千千结, 2026-12-18)', '#3162 (千千结, 2026-12-18)'], status: 'planned' }] },
    { title: '洪武正韻彙編', by: '周家棟', volumes: '4卷', desc: '明萬曆三十年（1602）周家棟依《洪武正韻》改編之字書，部首與部內字俱按筆畫排列。', sources: ['#zh (allen, 2026-12-17)'], credit: 'allen', editions: [
      { edition: '明萬曆刻本（四卷四冊）', year: '1573/1620', holder: '浙江圖書館', href: commons('ZJLib-6264eb860aa54158f3941171-1 洪武正韻彙編四卷 第1冊.pdf'), aliases: Array.from({ length: 3 }, (_, i) => commons(`ZJLib-6264eb860aa54158f3941171-${i + 2} 洪武正韻彙編四卷 第${i + 2}冊.pdf`)), credit: 'allen', sources: ['#zh (allen, 2026-12-17)'], status: 'planned' }] },
    { title: '洪武正韻玉鍵', by: '張士佩', volumes: '1卷', desc: '明萬曆間張士佩為《洪武正韻》所編檢字索引，以部首統字、部內仍循韻序，後另有李畿增補《洪武正韻玉鍵釋義》。', sources: ['#zh (allen, 2026-12-17)'], credit: 'allen', editions: [] },
    { title: '中原音韻', by: '周德清', volumes: '2卷', desc: '元泰定元年（1324）成書的北曲韻書，分19韻部，反映早期近代北方官話音系。', credit: 'mkpoli', editions: [
      { edition: '明刻本（明王文璧增註，二卷）', year: '1368/1644', holder: '南京圖書館', href: commons('NJlib-0117745-0001_中原音韻二卷.pdf'), source: 'zhongyuan-yinyun-njlib', status: 'published' }] },
    { title: '蒙古字韻', by: '朱宗文校訂', volumes: '2卷', desc: '元代朱宗文校訂的八思巴字對音韻書，分15韻部；大英圖書館藏清抄本為唯一存世底本，壺井義正（1956，續修四庫覆印）、羅常培・蔡美彪及韓國學中央研究院諸影印本皆源出此本。', sources: ['#1825 (Syzygy)'], credit: 'mkpoli', editions: [] },
    { title: '字彙補', by: '吳任臣', volumes: '12集', desc: '清康熙五年（1666）吳任臣撰，補收《字彙》未載之僻字、俗字與古文萬餘字。', editions: [
      { edition: '清康熙五年（1666）刊本（十二冊）', year: '1666', holder: PKU, href: archive('02076801.cn'), source: 'zihuibu-hyl', brief: '現用掃描僅切出部分字頭，多未識讀，待以較清晰之掃描重切。', sources: ['#3436'], status: 'underway' }] },
    { title: '增補字彙', by: '梅膺祚原輯、張自烈增補', volumes: '12集（首1卷）', desc: '明張自烈增補梅膺祚《字彙》，清湯學紳等訂正，康熙二十九年（1690）繡谷振鄴堂刊行；卷首題名或作《字彙補》。', sources: ['#2753 (玄晖allen, 2026-12-18)'], credit: 'allen', editions: [
      { edition: '清康熙二十九年（1690）振鄴堂刊本（卷首一冊、十二集十二冊，奎中4420）', year: '1690', holder: '首爾大學奎章閣', href: 'https://kyudb.snu.ac.kr/book/view.do?book_cd=GC04420_00', volumes: '13冊', credit: 'allen', brief: '8行13字，小字雙行26字，四周雙邊，花口，上下向黑魚尾；湯學紳序署康熙乙卯（1675）。', sources: ['#2753 (玄晖allen, 2026-12-18)', 'Reference ID: f5daa4e2-c659-4145-9bf2-d62056623022-增补字汇 康熙29 奎中4420-v.1-13.zip'], status: 'planned' }] },
    { title: '字彙數求聲', sources: ['#2201 (千千结, 2026-12-11)'], credit: '千千结', desc: '清康熙間撰韻字書，依筆畫與聲部編排。', editions: [] },
    { title: '諧聲品字箋', by: '虞德升', sources: ['#2201 (千千结, 2026-12-11)'], credit: '千千结', desc: '清虞德升撰字書，以部首諧聲編次收字釋義。', editions: [] },
    { title: '字貫', by: '王錫侯', volumes: '40卷', sources: ['#2283 (你家胡妹, 2026-12-14)', '#2283 (玄晖allen, 2026-12-14)'], credit: 'mkpoli', desc: '清乾隆間王錫侯撰，四十卷，依天文、地理等類改編《康熙字典》字目。', editions: [
      { edition: '江戸刊本（10冊，請求番号 278-0122）', year: '1603/1868', holder: NAJ, href: naj(1070253), volumes: '40卷', brief: '簿冊標題：字貫；関連事項：字貫提要。', credit: 'allen', sources: ['#2283 (玄晖allen, 2026-12-14)', naj(1070253)], status: 'planned' },
      { edition: '清乾隆刊本（40冊，請求番号 経048-0003）', year: '1736/1795', holder: NAJ, href: naj(1070262), volumes: '40卷（検具12卷・首1卷）', brief: '旧蔵者：豊後佐伯藩主毛利高標献上本。', credit: 'allen', sources: ['#2283 (玄晖allen, 2026-12-14)', naj(1070262)], status: 'planned' }] },
    { title: '康熙字典', by: '張玉書等', volumes: '42卷（12集）', desc: '清康熙五十五年（1716）內府勅修，沿用214部首，收字47,035，為清代官定字形標準。', editions: [
      { edition: '清坊刻本（題道光七年重刊，三十二冊）', year: '1827?', holder: WUL, href: commons('WUL-ho04_02491_康熙字典_01.pdf'), source: 'kangxi-zidian-wul', status: 'published' },
      { edition: '清康熙五十五年（1716）內府刻本（A02130，故宮同版，巳集上缺第百十三葉）', year: '1716', holder: NLC, href: commons('NLC892-412000002824-15244 康熙字典十二集 第1冊.pdf'), aliases: [commons('NLC892-412000002824-15284 康熙字典十二集 第2冊.pdf'), commons('NLC892-412000002824-15281 康熙字典十二集 第3冊.pdf'), commons('NLC892-412000002824-15282 康熙字典十二集 第4冊.pdf'), commons('NLC892-412000002824-15283 康熙字典十二集 第5冊.pdf'), commons('NLC892-412000002824-15323 康熙字典十二集 第6冊.pdf'), commons('NLC892-412000002824-15320 康熙字典十二集 第7冊.pdf'), commons('NLC892-412000002824-15321 康熙字典十二集 第8冊.pdf'), commons('NLC892-412000002824-15322 康熙字典十二集 第9冊.pdf'), commons('NLC892-412000002824-15368 康熙字典十二集 第10冊.pdf'), commons('NLC892-412000002824-15365 康熙字典十二集 第11冊.pdf'), commons('NLC892-412000002824-15366 康熙字典十二集 第12冊.pdf'), commons('NLC892-412000002824-15367 康熙字典十二集 第13冊.pdf'), commons('NLC892-412000002824-15414 康熙字典十二集 第14冊.pdf'), commons('NLC892-412000002824-15411 康熙字典十二集 第15冊.pdf'), commons('NLC892-412000002824-15412 康熙字典十二集 第16冊.pdf'), commons('NLC892-412000002824-15413 康熙字典十二集 第17冊.pdf'), commons('NLC892-412000002824-15454 康熙字典十二集 第18冊.pdf'), commons('NLC892-412000002824-15451 康熙字典十二集 第19冊.pdf'), commons('NLC892-412000002824-15452 康熙字典十二集 第20冊.pdf'), commons('NLC892-412000002824-15453 康熙字典十二集 第21冊.pdf'), commons('NLC892-412000002824-14836 康熙字典十二集 第22冊.pdf'), commons('NLC892-412000002824-14833 康熙字典十二集 第23冊.pdf'), commons('NLC892-412000002824-14834 康熙字典十二集 第24冊.pdf'), commons('NLC892-412000002824-14835 康熙字典十二集 第25冊.pdf'), commons('NLC892-412000002824-14877 康熙字典十二集 第26冊.pdf'), commons('NLC892-412000002824-14874 康熙字典十二集 第27冊.pdf'), commons('NLC892-412000002824-14875 康熙字典十二集 第28冊.pdf'), commons('NLC892-412000002824-14876 康熙字典十二集 第29冊.pdf'), commons('NLC892-412000002824-14919 康熙字典十二集 第30冊.pdf'), commons('NLC892-412000002824-14920 康熙字典十二集 第31冊.pdf'), commons('NLC892-412000002824-14921 康熙字典十二集 第32冊.pdf'), commons('NLC892-412000002824-14922 康熙字典十二集 第33冊.pdf'), commons('NLC892-412000002824-14960 康熙字典十二集 第34冊.pdf'), commons('NLC892-412000002824-14957 康熙字典十二集 第35冊.pdf'), commons('NLC892-412000002824-14958 康熙字典十二集 第36冊.pdf'), commons('NLC892-412000002824-14959 康熙字典十二集 第37冊.pdf'), commons('NLC892-412000002824-14999 康熙字典十二集 第38冊.pdf'), 'http://read.nlc.cn/allSearch/searchDetail?searchType=all&showType=1&indexName=data_892&fid=412000002824'], volumes: '38冊', credit: 'Syzygy', brief: '康熙殿版初刻本，與故宮藏本同版。', sources: ['#2311 (玄晖allen, 2026-12-15)', '#2310 (玄晖allen, 2026-12-18)'], status: 'planned' },
      { edition: '清刻本（四十冊）', year: '1644/1911', holder: NLK, href: commons('CNTS-00047968173_1_康熙字典.pdf'), source: 'kangxi-zidian-nlk', status: 'published' },
      { edition: '文久三年（1863）和刻本（三十九冊，上欄附篆文）', year: '1863', holder: NLK, href: commons('CNTS-00047969701_1_康熙字典.pdf'), source: 'kangxi-zidian-nlk2', brief: '韓國國立中央圖書館著錄年代1863年（文久三年），發行者不明；序言比對似與日本文久三年考槃莊藏梓《唐本翻刻篆字附鐫康熙字典》同板。', sources: ['#2314 (Syzygy, 2026-12-15)'], status: 'published' },
      { edition: '安永九年（1780）和刻本（安永本，附《字典啄屑》）', year: '1780', holder: '', credit: 'Syzygy', brief: '江戶時代和刻《康熙字典》代表本，附都賀庭鐘《字典啄屑》。', sources: ['#2448 (Syzygy, 2026-12-15)'], status: 'planned' },
      { edition: '明治十八年（1885）渡部溫訂正本（渡部溫本）', year: '1885', holder: '', credit: 'Syzygy', brief: '日本明治間渡部溫據王引之《字典考證》等訂正刊行之銅版和刻本。', sources: ['#2448 (Syzygy, 2026-12-15)'], status: 'planned' }] },
    { title: '字典考證', by: '王引之', volumes: '12冊', desc: '清道光十一年（1831）王引之奉敕撰，考訂《康熙字典》引書與字形訛誤凡二千五百八十八條。', credit: '千千结', sources: ['#2448 (千千结, 2026-12-15)'], editions: [
      { edition: '清道光十一年（1831）刊本（第一冊）', year: '1831', holder: '', href: commons('CADAL02040855 字典考證（一）.djvu'), credit: '千千结', sources: ['#2448 (千千结, 2026-12-15)'], status: 'planned' }] },
    { title: '康熙字典考異正誤', by: '渡部溫', lang: 'ja', desc: '明治期に渡部温が著した『康熙字典』の校勘書。王引之『字典考証』を補い引書・字形の誤りを正す。', credit: '千千结', sources: ['#2448 (千千结, 2026-12-15)'], editions: [] },
    { title: '字典校錄', by: '英浩', volumes: '1卷（首1卷）', desc: '清光緒十九年（1893）長白英浩（字慕純）撰，增補《康熙字典》漏收之字與義項。', credit: '脱缰凯喵', sources: ['#2640 (脱缰凯喵, 2026-12-17)'], editions: [
      { edition: '清光緒十九年（1893）紅格抄本', year: '1893', holder: NLC, credit: '脱缰凯喵', sources: ['#2640 (脱缰凯喵, 2026-12-17)'], status: 'planned' },
      { edition: '清光緒十九年（1893）慕純氏刻朱印本', year: '1893', holder: '湖北省圖書館', credit: '脱缰凯喵', brief: '北京大學圖書館亦藏同版。', sources: ['#2640 (脱缰凯喵, 2026-12-17)'], status: 'planned' }] },
    { title: '康熙字典音讀訂誤', by: '王力', desc: '王力撰，專訂《康熙字典》反切與注音訛誤之校勘著作。', credit: '千千结', sources: ['#2448 (千千结, 2026-12-15)'], editions: [] },
    { title: '東國正韻', by: '申叔舟等奉教撰', lang: 'ko', volumes: '6卷', desc: '朝鮮世宗三十年（1448）刊行之官修諺文注音韻書。', credit: 'allen', sources: ['#2206 (玄晖allen, 千千结)'], editions: [
      { edition: '國寶第142號（1972年建國大出版部影印本，禮・樂・射・御・書・數六冊）', year: '1448', holder: NLK, volumes: '6冊', credit: 'allen', sources: ['#2206 (玄晖allen, 千千结)', 'Reference ID: 0548334c-be39-4683-9ec6-fa745f80f363-Files'], status: 'planned' }] },
    { title: '訓蒙字會', by: '崔世珍', lang: 'ko', volumes: '3卷', desc: '朝鮮中宗二十二年（1527）刊行之漢字蒙書，收字3,360字並附諺文訓音。', credit: '千千结', sources: ['#3163 (千千结, 2026-12-11)'], editions: [
      { edition: '木板本（CNTS-00092710491）', holder: NLK, href: commons('CNTS-00092710491 訓蒙字會.pdf'), pageCount: 229, status: 'planned' },
      { edition: '朝鮮光文會石版本（1913，三卷一冊，CNTS-00047985050）', year: '1913', holder: NLK, href: commons('CNTS-00047985050 訓蒙字會.pdf'), volumes: '3卷1冊', pageCount: 236, status: 'planned' }] },
    { title: '三韻聲彙', by: '洪啓禧', lang: 'ko', volumes: '3卷', desc: '朝鮮英祖二十七年（1751）刊行之三聲通檢韻書，《奎章全韻》前身。', editions: [
      { edition: '英祖二十七年（1751）芸閣木板本（CNTS-00047982044）', year: '1751', holder: NLK, href: commons('CNTS-00047982044 1 三韻聲彙.pdf'), status: 'planned' },
      { edition: '完營刊本（上・下・補三冊，請求記号ホ04 01090）', holder: WUL, href: commons('WUL-ho04 01090 三韻聲彙 1.pdf'), volumes: '3冊', status: 'planned' }] },
    { title: '奎章全韻', by: '李德懋等奉教編', volumes: '2卷', desc: '朝鮮正祖二十年（1796）刊行之官修韻書，分四聲並列排印並附諺文注音。', credit: 'Misura', editions: [
      { edition: '朝鮮正祖十八年（1794）朝鮮內閣刊本（二卷，一冊）', year: '1794', holder: NCL, href: commons('NCL-01179 奎章全韻.pdf'), status: 'planned' },
      { edition: '朝鮮刊本（御定奎章全韻）', year: '1392/1897', holder: NLK, href: commons('CNTS-00047982686 (御定)奎章全韻.pdf'), status: 'planned' },
      { edition: '朝鮮刊本（御定奎章全韻）', year: '1392/1897', holder: WUL, href: commons('WUL-ho04 02035 御定奎章全韻.pdf'), status: 'planned' }] },
    { title: '全韻玉篇', volumes: '2卷', desc: '朝鮮正祖朝依《奎章全韻》字頭按214部首重編的漢韓字書。', credit: 'allen', editions: [
      { edition: '朝鮮舊刊本（楊紹和舊藏，二冊）', year: '1392/1897', holder: NCL, href: commons('NCL-01060 全韻玉篇.pdf'), credit: 'Syzygy', brief: '年代明確早於1879年，擬優先採用。', sources: ['#2052 (Syzygy)'], status: 'planned' },
      { edition: '己卯新刊春坊藏板系統（1819或1879印次待核，二冊）', year: '1819/1879?', holder: WUL, href: commons('WUL-ho04 00990 全韻玉篇 1.pdf'), credit: 'Syzygy', brief: '卷首數葉比對與春坊藏板同版，具體印年（1819或1879）待核。', sources: ['#2052 (Syzygy)'], status: 'planned' },
      { edition: '乙巳新刊完山藏板（1905，二冊）', year: '1905', holder: NLK, href: commons('CNTS-00047969688 1 全韻玉篇.pdf'), aliases: [commons('CNTS-00047969688 2 全韻玉篇.pdf')], sources: ['#2052'], status: 'planned' }] },
    { title: '字典釋要', by: '池錫永', volumes: '2卷', desc: '1909年刊行的近代朝鮮漢韓字典，承接《全韻玉篇》與《康熙字典》並影響《新字典》的漢字訓音系統。', sources: ['#1899 (Syzygy)'], credit: 'Syzygy', editions: [
      { edition: '1909年刊本（CNTS-00047982683）', year: '1909', holder: NLK, href: commons('CNTS-00047982683 字典釋要.pdf'), status: 'planned' }] },
    { title: '新字典', by: '朝鮮光文會編（崔南善主編）', volumes: '1冊', desc: '1915年朝鮮光文會初版之近代漢韓字典，為現代韓國漢字訓音系統的重要源頭。', sources: ['#1899 (Syzygy)'], credit: 'Syzygy', editions: [
      { edition: '新文館刊本（1928年印，259頁）', year: '1928', holder: NDL, href: ndl(1086132), credit: 'Syzygy', brief: '1915年初版系統。', sources: ['#1899 (Syzygy, 玄晖allen)'], status: 'planned' }] },
    { title: '指南玉音解義', lang: 'vi', desc: '十七世紀越南漢喃對照韻文辭書，以分類條目並列漢字與喃字釋義。', editions: [
      { edition: '十七世紀刊本（1641，Internet Archive）', year: '1641', holder: '', href: archive('chi-nam-ngoc-am-giai-nghia-hia'), status: 'planned' }] },
    { title: 'Dictionarium Anamitico-Latinum', by: 'Pigneaux de Béhaine, J.-L. Taberd', lang: 'vi', desc: '1838年於塞蘭坡刊行之越南語拉丁語辭典，並列國語字與活字喃字。', editions: [
      { edition: '1838年Serampore刊本（Internet Archive）', year: '1838', holder: '', href: archive('DictionariumAnamiticoLatinumPigneaux'), status: 'planned' }] },
    { title: '大南國音字彙', by: 'Huình-Tịnh Paulus Của', lang: 'vi', volumes: '2卷', desc: '1895–1896年於西貢刊行之首部越南國語字單語辭典，兼附漢字與喃字對照。', credit: 'mkpoli', editions: [
      { edition: '西貢 Rey, Curiol & Cie 鉛印本（1895–1896，二卷）', year: '1895/1896', holder: '', href: commons('Đại_Nam_quấc_âm_tự_vị_1.pdf'), source: 'dainam-quac-am-tu-vi', status: 'published' }] },
    { title: '草書韻會', by: '張天錫', volumes: '5卷', desc: '金代張天錫編纂之草書韻書，按韻彙輯歷代名家草書字形。', credit: '宇宙微光', sources: ['#3163 (宇宙微光, 2026-12-19)'], editions: [
      { edition: '日本舊刊本（五卷，NCL-00997）', holder: NCL, href: commons('NCL-00997 草書韻會.pdf'), pageCount: 138, credit: '宇宙微光', sources: ['#3163 (宇宙微光, 2026-12-19)'], status: 'planned' },
      { edition: '江戶初期刊本（五冊，請求番号 278-0171）', year: '1603/1868', holder: NAJ, href: commons('NAJDA-278-0171 草書韻会1.pdf'), aliases: [commons('NAJDA-278-0171 草書韻会2.pdf'), commons('NAJDA-278-0171 草書韻会3.pdf'), commons('NAJDA-278-0171 草書韻会4.pdf'), commons('NAJDA-278-0171 草書韻会5.pdf')], volumes: '5冊', pageCount: 133, credit: '宇宙微光', sources: ['#3163 (宇宙微光, 2026-12-19)'], status: 'planned' }] },
    { title: '草字彙', by: '石梁集', volumes: '12集', desc: '清乾隆間石梁輯錄歷代名家草書字形，依《康熙字典》部首編次為十二集。', credit: '宇宙微光', sources: ['#3163 (宇宙微光, 2026-12-19)'], editions: [
      { edition: '明治十三年（1880）東京刊本（六冊）', year: '1880', holder: NDL, href: commons('NDL852863 草字彙 1.pdf'), aliases: [commons('NDL852864 草字彙 2.pdf'), commons('NDL852865 草字彙 3.pdf'), commons('NDL852866 草字彙 4.pdf'), commons('NDL852867 草字彙 5.pdf'), commons('NDL852862 草字彙 6.pdf')], volumes: '6冊', pageCount: 461, credit: '宇宙微光', sources: ['#3163 (宇宙微光, 2026-12-19)'], status: 'planned' }] },
    { title: '同文千字文', by: '汪以成輯', desc: '明代輯錄多體古文與篆隸字形之《千字文》字學本。', credit: 'Syzygy', sources: ['#2480 (Syzygy, 2026-12-16)'], editions: [
      { edition: '明萬曆十年（1582）刊本', year: '1582', holder: NDL, href: 'https://ndlsearch.ndl.go.jp/books/R100000002-I000007537078', credit: 'Syzygy', sources: ['#2480 (Syzygy, 2026-12-16)'], status: 'planned' }] },
    { title: '平民字典', by: '馬瀛、方毅', desc: '民國時期面向大眾的通行鉛印字典，反映1920至1930年代常用漢字字形與注音。', credit: '渚', sources: ['#3116 (渚, 2026-12-21)', 'Reference ID: d2b05109-0412-47e5-8ba1-82529d1dce27-Files'], editions: [
      { edition: '1927年初版鉛印本', year: '1927', holder: '', pageCount: 645, credit: '渚', sources: ['#3116 (渚, 2026-12-21)', 'Reference ID: d2b05109-0412-47e5-8ba1-82529d1dce27-Files'], status: 'planned' },
      { edition: '1933年再版鉛印本', year: '1933', holder: '', pageCount: 642, credit: '渚', sources: ['#3116 (渚, 2026-12-21)', 'Reference ID: d2b05109-0412-47e5-8ba1-82529d1dce27-Files'], status: 'planned' }] },
    { title: '國音常用字彙', by: '教育部國語統一籌備委員會', desc: '1932年教育部公布之國音標準字彙，收字萬餘並標注注音符號與羅馬字拼音。', credit: '渚', sources: ['#3116 (渚, 2026-12-21)', 'Reference ID: d2b05109-0412-47e5-8ba1-82529d1dce27-Files'], editions: [
      { edition: '1932年鉛印本', year: '1932', holder: '', pageCount: 200, credit: '渚', sources: ['#3116 (渚, 2026-12-21)', 'Reference ID: d2b05109-0412-47e5-8ba1-82529d1dce27-Files'], status: 'planned' }] },
    { title: '國民大字典', by: '馮家勳', desc: '1945年軍民書店印行之通行鉛印字典，反映抗戰末期鉛字字形面貌。', credit: '渚', sources: ['#3116 (渚, 2026-12-21)', 'Reference ID: d2b05109-0412-47e5-8ba1-82529d1dce27-Files'], editions: [
      { edition: '1945年軍民書店第2版鉛印本', year: '1945', holder: '', pageCount: 402, credit: '渚', sources: ['#3116 (渚, 2026-12-21)', 'Reference ID: d2b05109-0412-47e5-8ba1-82529d1dce27-Files'], status: 'planned' }] },
    { title: '寫話求解兩用字典', by: '林漢達', desc: '1949年新中國書局印行之兩用字典，兼顧查音寫字與查形求解。', credit: '渚', sources: ['#3116 (渚, 2026-12-21)', 'Reference ID: d2b05109-0412-47e5-8ba1-82529d1dce27-Files'], editions: [
      { edition: '1949年新中國書局鉛印本', year: '1949', holder: '', pageCount: 505, credit: '渚', sources: ['#3116 (渚, 2026-12-21)', 'Reference ID: d2b05109-0412-47e5-8ba1-82529d1dce27-Files'], status: 'planned' }] },
    { title: '萬字學生字典', by: '董文', desc: '1949年印行之學生鉛印字典，收字約萬餘。', credit: '渚', sources: ['#3116 (渚, 2026-12-21)', 'Reference ID: d2b05109-0412-47e5-8ba1-82529d1dce27-Files'], editions: [
      { edition: '1949年鉛印本', year: '1949', holder: '', pageCount: 786, credit: '渚', sources: ['#3116 (渚, 2026-12-21)', 'Reference ID: d2b05109-0412-47e5-8ba1-82529d1dce27-Files'], status: 'planned' }] },
    { title: '漢英韻府', by: '衛三畏（S. Wells Williams）', desc: '清同治十三年（1874）衛三畏據《五方元音》音序編纂之漢英辭典，兼注北京、廣州、廈門、上海方音，由上海美華書館鉛印。', credit: 'mkpoli', sources: ['#zh (你家胡妹, 2026-12-23)'], editions: [
      { edition: '同治十三年（1874）上海美華書館鉛印本（初版）', year: '1874', holder: 'University of California Libraries', href: archive('syllabicdictiona00willrich'), iiif: 'https://iiif.archive.org/iiif/syllabicdictiona00willrich/manifest.json', pageCount: 1346, credit: 'mkpoli', sources: ['#zh (你家胡妹, 2026-12-23)'], status: 'planned' }] },
  ] },
  { key: 'glossaries', works: [
    { title: '經子難字', by: '楊慎', volumes: '2卷', credit: '千千结', sources: ['千千结 (2026-12-15)'], desc: '明楊慎撰，二卷，摘錄經傳諸子中之難字並注音釋義。', editions: [
      { edition: '明山陰祁氏淡生堂藍格鈔本（二卷，NCL-01022）', year: '1368/1644', holder: NCL, href: commons('NCL-01022 經子難字.pdf'), pageCount: 140, credit: '千千结', status: 'planned' }] },
    { title: '經籍纂詁', by: '阮元', volumes: '106卷', credit: '千千结', sources: ['千千结 (2026-12-15)'], desc: '清嘉慶間阮元主編，一百零六卷，按平水韻彙輯唐以前經傳古注訓詁。', editions: [
      { edition: '清嘉慶十七年（1812）揚州阮元刻本（80冊）', year: '1812', holder: NLC, href: 'https://guji.nlc.cn/resource/resourceDetail?id=1003376&type=ziyuan', volumes: '80冊', credit: '千千结', brief: '一百六卷，卷首一卷；綫裝，8行20字，小字雙行同，白口，左右雙邊，單魚尾。索書號FGPG 字129 8655。', sources: ['千千结 (2026-12-15)', '#zh (玄晖allen, 2026-12-24)'], status: 'planned' }] },
    { title: '難字直音', by: '李登', credit: '千千结', sources: ['#2231 (千千结)'], desc: '明李登撰，摘錄難字並以直音注讀。', editions: [] },
    { title: '爾雅', volumes: '3卷（19篇）', desc: '中國現存最早的分類訓詁詞典，分釋詁、釋言、釋訓等十九篇，列為十三經之一。', editions: [
      { edition: '南宋國子監本（故善003311-003313）', year: '1127/1279', holder: NPM, credit: 'allen', status: 'underway' },
      { edition: '明南監本 爾雅注疏（十一卷）', year: '1522/1566?', holder: NCL, href: commons('NCL-00862 爾雅注疏.pdf'), credit: 'Syzygy', brief: '南京國子監據宋元舊版修補刷印，約當嘉靖年間；經部書版刻變遷觀察樣本。', sources: ['#1880 (Syzygy)'], status: 'planned' },
      { edition: '明北監本 爾雅注疏（萬曆十二年（1584）奉敕開雕，二十一年（1593）刻成）', year: '1586/1593', holder: '福建省圖書館', href: 'https://guji.nlc.cn/resource/resourceDetail?id=1402132&type=ziyuan', volumes: '4冊', credit: 'Syzygy', brief: '北京國子監刻十三經注疏之一；經部書版刻變遷觀察樣本。全帙一百二十冊，索書號甲11/1。', sources: ['#1880 (Syzygy)', '#zh (玄晖allen, 2026-12-24)', '福建省圖書館《十三經注疏》著錄（甲11/1，古籍普查登記號350000-2001-0000516，allen提供）：明萬曆十四年至二十一年（1586-1593）北京國子監刻本'], status: 'planned' },
      { edition: '清武英殿本 十三經注疏附考證 爾雅注疏（十一卷，乾隆四年（1739））', year: '1739', holder: '', credit: 'Syzygy', brief: '乾隆四年武英殿校刻，卷末附考證；經部書版刻變遷觀察樣本。', sources: ['#1880 (Syzygy)'], status: 'planned' },
      { edition: '清末廣東書局、廣雅書局覆刻殿本 爾雅注疏（同治至光緒間）', year: '1871', holder: '浙江大學圖書館', href: commons('CADAL06210040 十三經注疏：爾雅.djvu'), links: [{ label: '一', href: commons('CADAL06210040 十三經注疏：爾雅.djvu') }, { label: '二', href: commons('CADAL06210041 十三經注疏：爾雅.djvu') }, { label: '三', href: commons('CADAL06210042 十三經注疏：爾雅.djvu') }, { label: '四', href: commons('CADAL06210043 十三經注疏：爾雅.djvu') }, { label: '五', href: commons('CADAL06210044 十三經注疏：爾雅.djvu') }, { label: '六', href: commons('CADAL06210045 十三經注疏：爾雅.djvu') }], volumes: '6冊', pageCount: 756, credit: 'Syzygy', brief: '清末官書局覆刻武英殿本；經部書版刻變遷觀察樣本。掃描為廣東書局本，卷末附考證。', sources: ['#1880 (Syzygy)', '版心（各冊掃描）：乾隆四年校刊、同治十年重刊', 'CADAL著錄（06210040，Wikimedia Commons）：廣東書局，同治十年'], status: 'planned' }] },
    { title: '爾雅義疏', by: '郝懿行', volumes: '20卷', credit: '千千结', sources: ['#2231 (千千结)'], desc: '清郝懿行撰，二十卷，博引經傳古注與方言名物疏證《爾雅》。', editions: [
      { edition: '爾雅郭注義疏（Wikimedia Commons分冊）', year: '1856?', holder: '', href: commons('爾雅郭注義疏(一).djvu'), credit: '千千结', sources: ['#2231 (千千结)', '宋翔鳳記（掃描第5頁）: 咸豐六年八月；胡珽識（掃描第7頁）: 咸豐六年丙辰七月'], status: 'planned' }] },
    { title: '方言', by: '揚雄', volumes: '13卷', desc: '西漢揚雄採錄各地殊語編纂之《輶軒使者絕代語釋別國方言》，晉郭璞作注。', editions: [
      { edition: '輶軒使者絕代語釋別國方言 宋慶元六年（1200）尋陽郡齋刻本（十三卷，索書號11274）', year: '1200', holder: NLC, href: 'https://guji.nlc.cn/resource/resourceDetail?id=1011202&type=ziyuan', volumes: '2冊', credit: 'allen', brief: '國家珍貴古籍名錄號00343；8行17字，小字雙行同，白口，四周雙邊；20.1×29.6cm；沈曾植、鄧邦述、袁克文、繆荃孫跋。', sources: ['#2344 (玄晖allen, 2026-12-15)'], status: 'underway' }] },
    { title: '方言箋疏', by: '錢繹', volumes: '13卷', credit: '千千结', sources: ['#2231 (千千结)'], desc: '清錢繹撰，十三卷，詳加箋釋漢揚雄《方言》與晉郭璞注。', editions: [] },
    { title: '方言疏證', by: '戴震', volumes: '13卷', desc: '清乾隆間戴震據《永樂大典》本參校諸書而成之《方言》集釋定本。', credit: '千千结', editions: [
      { edition: '微波榭刻本（清乾隆間曲阜孔繼涵刻，十行二十一字白口四周雙邊單魚尾）', year: '1736/1795', holder: NLC, href: commons('NLC892-312002085598-327789 輶軒使者絕代語釋別國方言 十三卷 曲阜孔繼涵微波榭清乾隆間刻本 第1冊.pdf'), credit: 'Syzygy', brief: '孔繼涵微波榭原刻底本；另見光緒八年汗青簃本、民國四川大學重修本及四部備要本。', sources: ['#1835 (Syzygy, 玄晖allen)'], status: 'planned' },
      { edition: '聚珍倣宋版（1936，十三卷）', year: '1936', holder: NCL, href: commons('NCL-002512090 方言疏證 十三卷 v.1.pdf'), status: 'planned' }] },
    { title: '續方言', by: '杭世駿', volumes: '2卷', desc: '清乾隆間杭世駿輯錄先秦至漢魏古籍中所見方言俗語，以續揚雄《方言》。', credit: '千千结', editions: [
      { edition: '清乾隆間刻本（二卷）', year: '1736/1795', holder: NLC, href: commons('NLC892-312002085607-327793 續方言 二卷.pdf'), status: 'planned' },
      { edition: '清光緒間思賢講舍刻本（二卷，程際盛纂補一卷）', year: '1875/1908', holder: NLC, href: commons('NLC892-312002085610-327794 續方言 二卷 一卷.pdf'), status: 'planned' }] },
    { title: '續方言新校補', by: '張慎儀', volumes: '2卷', desc: '清光緒間張慎儀校訂增補杭世駿《續方言》。', credit: '千千结', editions: [
      { edition: '清光緒間刻本（二卷）', year: '1875/1908', holder: NLC, status: 'planned' }] },
    { title: '續方言又補', by: '徐乃昌', volumes: '2卷', desc: '清光緒二十一年（1895）徐乃昌續補《續方言》所未收之古籍方言詞條。', credit: '千千结', editions: [
      { edition: '清光緒二十一年（1895）南陵徐氏刻本（二卷）', year: '1895', holder: NLC, href: commons('NLC892-312002085616-327798 續方言又補 二卷.pdf'), pageCount: 24, sources: ['中國國家圖書館著錄（Wikimedia Commons）：南陵徐氏，清光緒21年[1895]', '陳慶年序（掃描第4頁）：光緒乙未七月'], status: 'planned' }] },
    { title: '續方言疏證', by: '沈齡', volumes: '2卷', desc: '清光緒間沈齡為杭世駿《續方言》逐條疏通考證。', credit: '千千结', editions: [
      { edition: '清光緒十二年（1886）刻本（二卷，二冊）', year: '1886', holder: NLC, href: commons('NLC892-312002085613-327796 續方言疏證 二卷 第1冊.pdf'), aliases: [archive('nlc-892-312002085613-327796'), commons('NLC892-312002085613-327797 續方言疏證 二卷 第2冊.pdf')], sources: ['#2052'], status: 'planned' }] },
    { title: '廣續方言', by: '程先甲', volumes: '4卷', desc: '清光緒間程先甲推廣杭氏《續方言》體例，續輯歷代古籍方言詞語。', credit: '千千结', editions: [
      { edition: '清光緒二十三年（1897）木活字本（四卷，二冊）', year: '1897', holder: NLC, href: commons('NLC892-312002085618-327799 廣續方言 四卷 第1冊.pdf'), aliases: [archive('nlc-892-312002085618-327799'), commons('NLC892-312002085618-327800 廣續方言 四卷 第2冊.pdf')], sources: ['#2052'], status: 'planned' }] },
    { title: '蜀方言', by: '張慎儀', volumes: '2卷', desc: '清末張慎儀輯錄四川方言俗語並考其古籍淵源。', credit: '千千结', editions: [
      { edition: '清刻本（二卷）', year: '1644/1911', holder: NLC, href: commons('NLC892-312002115670-327824 蜀方言 二卷.pdf'), pageCount: 52, sources: ['中國國家圖書館著錄（Wikimedia Commons）：清[1644-1911]，刻本'], status: 'planned' }] },
    { title: '吳下方言考', by: '胡文英', volumes: '12卷', desc: '清乾隆間胡文英輯錄吳地方言俗語並溯其古籍出處。', sources: ['#2019 (千千结)'], credit: '千千结', editions: [
      { edition: '佛蘭草堂鈔本（十二卷，NCL-00909）', holder: NCL, href: commons('NCL-00909 吳下方言考.pdf'), pageCount: 247, credit: '千千结', status: 'planned' },
      { edition: '鈔本（十二卷，NCL-00910）', holder: NCL, href: commons('NCL-00910 吳下方言考.pdf'), pageCount: 219, credit: '千千结', status: 'planned' }] },
    { title: '越諺', by: '范寅', volumes: '3卷（附賸語2卷）', desc: '清范寅輯錄紹興方言俗語、謠諺與名物詞彙。', sources: ['#2802 (千千结, 2026-12-19)'], credit: '千千结', editions: [
      { edition: '清光緒八年（1882）谷應山房刻本（三冊）', year: '1882', holder: NLC, href: commons('NLC892-312002085662-327820 越諺 三卷，賸語二卷 第1冊.pdf'), aliases: [commons('NLC892-312002085662-327821 越諺 三卷，賸語二卷 第2冊.pdf'), commons('NLC892-312002085662-327822 越諺 三卷，賸語二卷 第3冊.pdf')], volumes: '3冊', pageCount: 189, credit: '千千结', status: 'planned' }] },
    { title: '新方言', by: '章太炎', volumes: '11卷', desc: '清末章太炎撰，以古音訓詁考證當代各地方言詞語本字。', sources: ['#2019 (千千结)'], credit: '千千结', editions: [
      { edition: '清光緒三十四年（1908）鉛印本（十一卷）', year: '1908', holder: NLC, href: commons('NLC892-312002085644-327861 新方言 十一卷.pdf'), pageCount: 120, credit: '千千结', brief: '半葉十二行，行三十一字。', status: 'planned' }] },
    { title: '釋名', by: '劉熙', volumes: '8卷（27篇）', desc: '東漢末劉熙撰聲訓專著，以同音或近音字推求事物得名之由。', editions: [
      { edition: '明嘉靖間翻宋臨安府陳道人書籍鋪刻本（善09257，與善07310同版）', year: '1522/1566', holder: NLC, href: commons('NLC892-411999013576-39730 釋名 第1冊.pdf'), credit: 'Syzygy', brief: '明嘉靖翻宋本二系之一，Commons掃描（1524刻本，卷一至四）即國圖07310，與09257同版；二系互為覆刻，底本待定。', sources: ['#1838 (Syzygy)'], status: 'planned' },
      { edition: '明嘉靖間翻宋臨安府陳道人書籍鋪刻本（善04994，湖南圖書館藏同版；四部叢刊影印本多呂柟序）', year: '1522/1566', holder: NLC, href: 'http://read.nlc.cn/allSearch/searchDetail?searchType=all&showType=1&indexName=data_892&fid=411999010864', aliases: [commons('NLC892-411999010864-33654 釋名.pdf')], credit: 'Syzygy', brief: '明嘉靖翻宋本另一刻版系統，湖南圖書館藏同版。', sources: ['#1838 (Syzygy)', '#2307 (玄晖allen, 2026-12-15)'], status: 'planned' }] },
    { title: '廣雅', by: '張揖', volumes: '10卷', desc: '三國魏太和間張揖依《爾雅》體例增廣漢魏訓詁而成，隋代避煬帝諱改稱《博雅》。', editions: [
      { edition: '博雅 明正德刻本（八行十五字，平館藏書縮微品 CBM2188）', year: '1506/1521', holder: NLC, href: commons('NLC892-0132-205749 博雅.pdf'), credit: 'Syzygy', brief: '國圖館藏著錄作《博雅》明正德刻本（114頁），擬為正德十五年（1520）皇甫錄世業堂刻本，尚待核實。', sources: ['#1840 (Syzygy)'], status: 'planned' }] },
    { title: '廣雅疏證', by: '王念孫', volumes: '10卷', desc: '清乾嘉間王念孫以聲求義疏證張揖《廣雅》之訓詁名著。', sources: ['#2019 (千千结)'], credit: '千千结', editions: [
      { edition: '廣雅疏證（Wikimedia Commons分冊）', year: '1796?', holder: '', href: commons('廣雅疏證(一).djvu'), credit: '千千结', sources: ['#2019 (千千结)', '王念孫敘（掃描第9頁）: 嘉慶元年正月'], status: 'planned' }] },
    { title: '博雅音', by: '曹憲', volumes: '10卷', credit: '千千结', sources: ['#2231 (千千结)'], desc: '隋曹憲撰，十卷，為三國魏張揖《廣雅》注音釋字。', editions: [] },
    { title: '駢雅訓纂', by: '朱謀㙔撰、魏茂林訓纂', volumes: '16卷', desc: '明朱謀㙔輯聯綿詞與古雅複音詞《駢雅》，清魏茂林詳加訓纂考釋。', credit: '千千结', editions: [
      { edition: '清光緒十二年（1886）虞山後知不足齋刊本', year: '1886', holder: WUL, href: commons('WUL-ho04 02010 駢雅訓纂 1.pdf'), status: 'planned' }] },
    { title: '經典釋文', by: '陸德明', volumes: '30卷', desc: '唐初陸德明音注《周易》《尚書》《毛詩》等十四部經傳子書，保存漢魏六朝大量古音與異文。', editions: [
      { edition: '宋元遞修本（三十卷，索書號12353）', year: '960/1279', holder: NLC, credit: 'allen', status: 'underway' }] },
    { title: '一切經音義', by: '玄應', volumes: '25卷', desc: '唐貞觀間釋玄應撰佛經音義，引據眾多已佚魏晉六朝字書訓詁。', editions: [
      { edition: '高麗藏本（增上寺三大藏，十四冊）', holder: '増上寺', href: 'https://jodoshuzensho.jp/zojoji/koryo/viewer/094/459/1030/094_459_1030.html', iiif: 'https://jodoshuzensho.jp/zojoji/koryo/manifests/094/459/1030/koryo_094_459_1030.json', credit: 'allen', status: 'planned' }] },
    { title: '一切經音義', by: '慧琳', volumes: '100卷', desc: '唐貞元至元和間釋慧琳編纂的大型佛經音義，彙集玄應、窺基諸家音義並反映唐代秦音。', editions: [
      { edition: '高麗藏本（京城帝國大學法文學部影印，1931，百卷，二十五冊）', holder: NDL, href: ndl(1240226), credit: 'allen', status: 'planned' },
      { edition: '高麗藏本（增上寺三大藏）', holder: '増上寺', href: 'https://jodoshuzensho.jp/zojoji/koryo/viewer/122/630/1333/122_630_1333.html', iiif: 'https://jodoshuzensho.jp/zojoji/koryo/manifests/122/630/1333/koryo_122_630_1333.json', credit: 'allen', status: 'planned' }] },
    { title: '續一切經音義', by: '希麟', volumes: '10卷', desc: '遼代釋希麟撰，續補慧琳《一切經音義》所未及之新譯佛經音義。', credit: 'allen', editions: [
      { edition: '高麗藏本（增上寺三大藏，三冊）', holder: '増上寺', href: 'https://jodoshuzensho.jp/zojoji/koryo/viewer/121/629/1330/121_629_1330.html', iiif: 'https://jodoshuzensho.jp/zojoji/koryo/manifests/121/629/1330/koryo_121_629_1330.json', status: 'planned' }] },
    { title: '新集藏經音義隨函錄', by: '可洪', volumes: '30卷', desc: '後晉可洪撰佛經音義，又稱《可洪音義》，天福五年（940）成書，依藏經函次逐經摘錄難字，辨析寫本俗字與異體。', sources: ['#1887 (千千结, 玄晖allen)', '#2052'], credit: '千千结', editions: [
      { edition: '高麗藏本（增上寺三大藏）', holder: '増上寺', href: 'https://jodoshuzensho.jp/zojoji_sandaizo/50list/', sources: ['#2052'], status: 'planned' }] },
    { title: '四分律音義', desc: '佛典律部《四分律》音義專書，保存唐宋佛經字音與俗字形。', sources: ['#2052'], editions: [
      { edition: '宮內廳書陵部藏古寫本（請求番号 405・10）', holder: '宮内庁書陵部', href: 'https://shoryobu.kunaicho.go.jp/Toshoryo/Detail/1000075050000', brief: '書陵部藏405・10（國書DB 100231873），表頁為正文、裏頁為後人批注，擬分開標記。', sources: ['#2052'], status: 'planned' }] },
    { title: '四分律名義標釋', by: '釋弘贊', volumes: '40卷', desc: '明代釋弘贊輯釋《四分律》名相與字義之專書。', credit: '小隹', editions: [] },
    { title: '新譯大方廣佛華嚴經音義', by: '釋慧苑', volumes: '2卷', credit: '千千结', sources: ['#2231 (千千结)'], desc: '唐釋慧苑撰，二卷，專釋實叉難陀新譯八十卷《華嚴經》字音詞義。', editions: [] },
    { title: '紹興重雕大藏音', by: '柳豫', credit: '千千结', sources: ['#2231 (千千结)'], desc: '南宋柳豫編，隨藏經逐卷音釋佛典難字。', editions: [
      { edition: '明永樂刻正德遞修嘉靖補刻萬曆續刻永樂南藏本', year: '1403/1424', holder: '山東省圖書館', href: 'https://dzj.sdlib.cn/#/homeDetails/1-6246/0508010410', credit: 'allen', brief: '山東省圖書館明代大藏經數據庫收錄。', sources: ['#2961 (allen, 2026-12-20)'], status: 'planned' },
      { edition: '明永樂十九年至正統五年刻萬曆續刻永樂北藏本', year: '1421/1440', holder: '山東省圖書館', href: 'https://dzj.sdlib.cn/#/homeDetails/2-6128/0508010511', credit: 'allen', brief: '山東省圖書館明代大藏經數據庫收錄。', sources: ['#2961 (allen, 2026-12-20)'], status: 'planned' }] },
    { title: '班馬字類', by: '婁機', volumes: '5卷', credit: '千千结', sources: ['#2231 (千千结)'], desc: '南宋婁機撰，五卷，按韻彙錄《史記》《漢書》古字、異體與通假字。', editions: [
      { edition: '四庫全書本（CADAL掃描分冊）', year: '1777', holder: '', href: commons('CADAL06052858 班馬字類·卷一.djvu'), credit: '千千结', sources: ['書前提要（掃描第7頁）: 乾隆四十一年十二月恭校上（公曆1777年）', '#2231 (千千结)'], status: 'planned' }] },
    { title: '通俗編', by: '翟灝', volumes: '38卷', desc: '清乾隆間翟灝撰，三十八卷，分類考釋歷代俗語成語與方言用字出處。', credit: 'Syzygy', sources: ['#3163 (Syzygy, 2026-12-12)'], editions: [
      { edition: '清乾隆間無不宜齋刻本（三十八卷，六冊）', year: '1736/1795', holder: NLC, href: archive('nlc-892-002314803-402606'), iiif: 'https://iiif.archive.org/iiif/nlc-892-002314803-402606/manifest.json', pageCount: 124, volumes: '6冊', links: [{ label: '一', href: archive('nlc-892-002314803-402606') }, { label: '二', href: archive('nlc-892-002314803-402605') }, { label: '三', href: archive('nlc-892-002314803-402602') }, { label: '四', href: archive('nlc-892-002314803-402607') }, { label: '五', href: archive('nlc-892-002314803-402603') }, { label: '六', href: archive('nlc-892-002314803-402604') }], credit: 'Syzygy', status: 'planned' }] },
    { title: '漢書古字類', by: '郭夢星', volumes: '1卷', desc: '清郭夢星輯，彙錄《漢書》顏師古注所見古字異體並引諸家音釋。', sources: ['#2796 (千千结, 2026-12-19)'], credit: '千千结', editions: [
      { edition: '清末刻本（一卷一冊，NCPSSD-70042200）', year: '1644/1911', holder: '中國社會科學院圖書館', href: commons('NCPSSD-70042200 漢書古字類一卷 第一册.pdf'), volumes: '1冊', pageCount: 26, source: 'hanshu-guzilei', status: 'published' }] },
  ] },
  { key: 'vulgarForms', works: [
    { title: '異体字弁', by: '中根璋（中根元圭）', lang: 'ja', volumes: '2巻', desc: '江戸時代前期の異体字字典。正字・俗字・訛字を対照して挙げる。', editions: [
      { edition: '元禄五年（1692）刊本（二冊、請求番号198-0227）', year: '1692', holder: NAJ, href: commons('NAJDA-198-0227 異体字弁1.pdf'), links: [{ label: '1', href: commons('NAJDA-198-0227 異体字弁1.pdf') }, { label: '2', href: commons('NAJDA-198-0227 異体字弁2.pdf') }], volumes: '2冊', status: 'planned' }] },
    { title: '經典文字辨證書', by: '畢沅', volumes: '5卷', credit: '千千结', sources: ['千千结 (2026-12-15)'], desc: '清畢沅撰，五卷，依《說文》部首列舉正、通、俗字以辨經籍用字。', editions: [
      { edition: '清抄本（五卷）', year: '1644/1911', holder: '上海圖書館', href: commons('Shanghai 經典文字辨證書五卷.pdf'), pageCount: 102, credit: '千千结', sources: ['千千结 (2026-12-15)'], status: 'planned' }] },
    { title: '金石文字辨異', by: '邢澍', volumes: '12卷', credit: '千千结', sources: ['千千结 (2026-12-15)'], desc: '清邢澍撰，十二卷，按韻編排漢魏至唐宋金石碑刻異體字。', editions: [
      { edition: '清刊本（第一冊）', year: '1644/1911', holder: '', href: commons('金石文字辨異(一).djvu'), credit: '千千结', sources: ['千千结 (2026-12-15)'], status: 'planned' }] },
    { title: '六朝別字記', by: '趙之謙', volumes: '1卷', credit: '千千结', sources: ['千千结 (2026-12-15)'], desc: '清趙之謙撰，一卷，輯錄六朝碑誌造像題記中之別字異體。', editions: [] },
    { title: '古俗字略', by: '陳士元', volumes: '7卷', desc: '明萬曆間陳士元撰，輯錄古文奇字與民間俗體，按韻編排。', credit: '千千结', editions: [
      { edition: '明刊本', year: '1368/1644', holder: NAJ, href: naj(1072003), status: 'planned' },
      { edition: '歸雲別集本 清道光十三年（1833）寶善堂', year: '1833', holder: '清華大學圖書館', href: commons('CADAL01024820 歸雲別集·古俗字略.djvu'), status: 'planned' }] },
    { title: '俗書刊誤', by: '焦竑', volumes: '12卷', desc: '明萬曆間焦竑撰正字專書，分平上去入辨正通行俗字、字畫及讀音訛誤。', credit: '千千结', editions: [
      { edition: '明萬曆間見過齋刻本（請求番号 経049-0004，與《六書本義》合刻，六冊）', year: '1573/1620', holder: NAJ, href: naj(1071998), credit: 'Syzygy', brief: '明萬曆見過齋刻本，內閣文庫著錄取首書名「六書本義」，合訂12卷首1卷・俗書刊誤12卷・童蒙習句1卷。', sources: ['#1959 (Syzygy, 玄晖allen)'], status: 'planned' },
      { edition: '清抄四庫全書本（十二卷，一冊，善000857）', year: '1644/1911', holder: '浙江圖書館', href: commons('ZJLib-6264eb840aa54158f394114b 俗書刊誤十二卷.pdf'), status: 'planned' }] },
    { title: '字體辨訛', by: '萬青銓', volumes: '1卷', desc: '清道光十三年（1833）萬青銓撰正字辨訛書，辨正日常通行字形訛誤。', credit: '脱缰凯喵', sources: ['#zh (脱缰凯喵, 2026-12-17)'], editions: [
      { edition: '清道光十三年（1833）刻本', year: '1834?', holder: '天津圖書館', href: commons('NLC892-GBZX0301013058-259496 字體辨訛 一卷.pdf'), volumes: '1冊', pageCount: 76, credit: '脱缰凯喵', brief: '掃描為芋栗園藏版重加增訂本，封面題甲午（1834）冬杪；北京師範大學圖書館小學文獻資源庫另有道光十三年刻本線上預覽。', sources: ['#zh (脱缰凯喵, 2026-12-17)', '封面（掃描第2頁）：道光癸巳年，甲午冬杪重加增訂，芋栗園藏版', '中國國家圖書館著錄（Wikimedia Commons）：清道光十三年（1833）芋栗園刻本，天津圖書館藏'], status: 'planned' }] },
    { title: '正名要錄', by: '郎知本', credit: '千千结', sources: ['#2231 (千千结)'], desc: '唐郎知本撰，敦煌寫本僅存，分類辨析正字、俗字與通行字形。', editions: [
      { edition: '敦煌寫本（Or.8210/S.388）', holder: BL, href: 'https://idp.bl.uk/collection/835AF4522AE74C76B4D302750FB55298/', iiif: 'https://data.idp.bl.uk/iiif/3/manifest/835AF4522AE74C76B4D302750FB55298', pageCount: 72, credit: 'allen', brief: '大英圖書館藏斯坦因敦煌寫本Or.8210/S.388（IDP 72幅）。', sources: ['#2231 (千千结)', '#2398 (玄晖allen, Syzygy, 2026-12-15)'], status: 'planned' }] },
    { title: '字庫·異體字表', by: '鍾紀主編，謝唯敬、吳楚、徐秉丞編輯', desc: '《字庫》附錄異體字表（pp. 421–452），按筆畫自二畫至三十三畫編排並標註古、本、同、通、俗、借、簡、畧八類。', credit: '渚', sources: ['#3117 (渚, 2026-12-21)', 'Reference ID: f8147423-4786-4551-ba4a-602685dcda59-Files'], editions: [
      { edition: '上海建新出版社鉛印本（1952年10月第五版，附錄pp. 421–452，17張彩色掃描）', year: '1952', holder: '', pageCount: 17, credit: '渚', sources: ['#3117 (渚, 2026-12-21)', 'Reference ID: f8147423-4786-4551-ba4a-602685dcda59-Files', '版權頁照片 (渚, 2026-12-27)', '国立国会図書館 XP-A-74157（1952年12月印本，編者著錄）: https://ndlsearch.ndl.go.jp/books/R100000002-IaS200525349'], status: 'planned' }] },
    { title: '宋元以來俗字譜', by: '劉復、李家瑞', desc: '1930年國立中央研究院歷史語言研究所編印，輯錄十二種宋元明清刻本中之俗體與簡化字形。', credit: '渚', sources: ['#3116 (渚, 2026-12-21)', 'Reference ID: d2b05109-0412-47e5-8ba1-82529d1dce27-Files'], editions: [
      { edition: '1930年鉛印本（原色掃描）', year: '1930', holder: '', pageCount: 174, credit: '渚', sources: ['#3116 (渚, 2026-12-21)', 'Reference ID: d2b05109-0412-47e5-8ba1-82529d1dce27-Files'], status: 'planned' },
      { edition: '1930年鉛印本（黑白掃描）', year: '1930', holder: '', pageCount: 168, credit: '渚', sources: ['#3116 (渚, 2026-12-21)', 'Reference ID: d2b05109-0412-47e5-8ba1-82529d1dce27-Files'], status: 'planned' }] },
    { title: '字辨（顧雄藻）', by: '顧雄藻', desc: '1933年顧雄藻編撰的民國正字辨析工具書，辨別形近、音近及正俗異體用字。', credit: '渚', sources: ['#3116 (渚, 2026-12-21)', 'Reference ID: d2b05109-0412-47e5-8ba1-82529d1dce27-Files'], editions: [
      { edition: '1933年3月初版鉛印本', year: '1933', holder: '', pageCount: 219, credit: '渚', sources: ['#3116 (渚, 2026-12-21)', 'Reference ID: d2b05109-0412-47e5-8ba1-82529d1dce27-Files'], status: 'planned' },
      { edition: '1933年8月再版鉛印本', year: '1933', holder: '', pageCount: 253, credit: '渚', sources: ['#3116 (渚, 2026-12-21)', 'Reference ID: d2b05109-0412-47e5-8ba1-82529d1dce27-Files'], status: 'planned' }] },
    { title: '小朋友字辨', by: '費潔心', desc: '1934年兒童書局印行之兒童識字辨誤工具書，對照常見誤寫與正俗字形。', credit: '渚', sources: ['#3116 (渚, 2026-12-21)', 'Reference ID: d2b05109-0412-47e5-8ba1-82529d1dce27-Files'], editions: [
      { edition: '1934年兒童書局鉛印本', year: '1934', holder: '', pageCount: 221, credit: '渚', sources: ['#3116 (渚, 2026-12-21)', 'Reference ID: d2b05109-0412-47e5-8ba1-82529d1dce27-Files'], status: 'planned' }] },
    { title: '白話字辨', by: '周天籟', desc: '1934年華文書店印行之白話正字工具書，辨析常用易混字與俗寫異體。', credit: '渚', sources: ['#3116 (渚, 2026-12-21)', 'Reference ID: d2b05109-0412-47e5-8ba1-82529d1dce27-Files'], editions: [
      { edition: '1934年華文書店鉛印本', year: '1934', holder: '', pageCount: 377, credit: '渚', sources: ['#3116 (渚, 2026-12-21)', 'Reference ID: d2b05109-0412-47e5-8ba1-82529d1dce27-Files'], status: 'planned' }] },
    { title: '字別辭典', by: '陶友白', desc: '1936年三江書店印行之別字正字辭典，收錄民國通行字形與常見別字辨析。', credit: '渚', sources: ['#3116 (渚, 2026-12-21)', 'Reference ID: d2b05109-0412-47e5-8ba1-82529d1dce27-Files'], editions: [
      { edition: '1936年三江書店鉛印本', year: '1936', holder: '', pageCount: 297, credit: '渚', sources: ['#3116 (渚, 2026-12-21)', 'Reference ID: d2b05109-0412-47e5-8ba1-82529d1dce27-Files'], status: 'planned' }] },
    { title: '簡體字典', by: '容庚', desc: '1936年容庚編印之簡體字典，彙錄四千餘常用簡體字與正體對照。', credit: '渚', sources: ['#3116 (渚, 2026-12-21)', 'Reference ID: d2b05109-0412-47e5-8ba1-82529d1dce27-Files'], editions: [
      { edition: '1936年印本', year: '1936', holder: '', pageCount: 60, credit: '渚', sources: ['#3116 (渚, 2026-12-21)', 'Reference ID: d2b05109-0412-47e5-8ba1-82529d1dce27-Files'], status: 'planned' }] },
    { title: '簡體字表', by: '國立北平研究院字體研究會', desc: '1937年國立北平研究院字體研究會編印之簡體字彙表，分部對照正簡字形。', credit: '渚', sources: ['#3116 (渚, 2026-12-21)', 'Reference ID: d2b05109-0412-47e5-8ba1-82529d1dce27-Files'], editions: [
      { edition: '1937年國立北平研究院印本', year: '1937', holder: '', pageCount: 189, credit: '渚', sources: ['#3116 (渚, 2026-12-21)', 'Reference ID: d2b05109-0412-47e5-8ba1-82529d1dce27-Files'], status: 'planned' }] },
    { title: '少年字典', by: '白動生', desc: '1947年印行之學生字典，兼收常用字與簡俗異體。', credit: '渚', sources: ['#3116 (渚, 2026-12-21)', 'Reference ID: d2b05109-0412-47e5-8ba1-82529d1dce27-Files'], editions: [
      { edition: '1947年鉛印本', year: '1947', holder: '', pageCount: 540, credit: '渚', sources: ['#3116 (渚, 2026-12-21)', 'Reference ID: d2b05109-0412-47e5-8ba1-82529d1dce27-Files'], status: 'planned' }] },
    { title: '實用大眾字典', by: '張雁', desc: '1948年東北書店印行之大眾字典，保留解放區時期常用簡化字與鉛字字形。', credit: '渚', sources: ['#3116 (渚, 2026-12-21)', 'Reference ID: d2b05109-0412-47e5-8ba1-82529d1dce27-Files'], editions: [
      { edition: '1948年東北書店鉛印本', year: '1948', holder: '', pageCount: 449, credit: '渚', sources: ['#3116 (渚, 2026-12-21)', 'Reference ID: d2b05109-0412-47e5-8ba1-82529d1dce27-Files'], status: 'planned' }] },
    { title: '大眾字典', by: '王貽泰', desc: '1949年再版之大眾鉛印字典，收字豐富並兼注常用簡俗字形。', credit: '渚', sources: ['#3116 (渚, 2026-12-21)', 'Reference ID: d2b05109-0412-47e5-8ba1-82529d1dce27-Files'], editions: [
      { edition: '1949年再版鉛印本', year: '1949', holder: '', pageCount: 909, credit: '渚', sources: ['#3116 (渚, 2026-12-21)', 'Reference ID: d2b05109-0412-47e5-8ba1-82529d1dce27-Files'], status: 'planned' }] },
    { title: '人民新字典', by: '梁君度、錢公俠', desc: '1951年印行之小型鉛印字典，記錄1950年代初簡化方案公布前夕之通行字形。', credit: '渚', sources: ['#3116 (渚, 2026-12-21)', 'Reference ID: d2b05109-0412-47e5-8ba1-82529d1dce27-Files'], editions: [
      { edition: '1951年鉛印本', year: '1951', holder: '', pageCount: 218, credit: '渚', sources: ['#3116 (渚, 2026-12-21)', 'Reference ID: d2b05109-0412-47e5-8ba1-82529d1dce27-Files'], status: 'planned' }] },
    { title: '大眾語字典', by: '婁冰、孫銓', desc: '1951年印行之大眾語字典，兼收常用簡體與異體字形。', credit: '渚', sources: ['#3116 (渚, 2026-12-21)', 'Reference ID: d2b05109-0412-47e5-8ba1-82529d1dce27-Files'], editions: [
      { edition: '1951年鉛印本', year: '1951', holder: '', pageCount: 170, credit: '渚', sources: ['#3116 (渚, 2026-12-21)', 'Reference ID: d2b05109-0412-47e5-8ba1-82529d1dce27-Files'], status: 'planned' }] },
    { title: '常用簡體字彙', by: '黃若舟', desc: '1951年初版之常用簡體字彙編，並列正簡字形對照。', credit: '渚', sources: ['#3116 (渚, 2026-12-21)', 'Reference ID: d2b05109-0412-47e5-8ba1-82529d1dce27-Files', 'Reference ID: 97c8a630-0e30-4247-be51-09f869073d3d-Files'], editions: [
      { edition: '1951年初版鉛印本', year: '1951', holder: '', pageCount: 27, credit: '渚', sources: ['#3116 (渚, 2026-12-21)', 'Reference ID: d2b05109-0412-47e5-8ba1-82529d1dce27-Files', 'Reference ID: 97c8a630-0e30-4247-be51-09f869073d3d-Files'], status: 'planned' }] },
    { title: '簡筆字', by: '上海學習出版社', desc: '1951年上海學習出版社編印之簡筆字小冊，彙錄通行簡體字表。', credit: '渚', sources: ['#3116 (渚, 2026-12-21)', 'Reference ID: d2b05109-0412-47e5-8ba1-82529d1dce27-Files', 'Reference ID: 97c8a630-0e30-4247-be51-09f869073d3d-Files'], editions: [
      { edition: '1951年上海學習出版社鉛印本', year: '1951', holder: '', pageCount: 27, credit: '渚', sources: ['#3116 (渚, 2026-12-21)', 'Reference ID: d2b05109-0412-47e5-8ba1-82529d1dce27-Files', 'Reference ID: 97c8a630-0e30-4247-be51-09f869073d3d-Files'], status: 'planned' }] },
    { title: '學文化字典', by: '黎錦熙、北京師範大學中國大辭典編纂處', desc: '1952年北京師範大學中國大辭典編纂處編纂之工農速成識字字典，收錄大量通行簡俗字。', credit: '渚', sources: ['#3116 (渚, 2026-12-21)', 'Reference ID: d2b05109-0412-47e5-8ba1-82529d1dce27-Files'], editions: [
      { edition: '1952年鉛印本', year: '1952', holder: '', pageCount: 487, brief: '來件含兩份487頁掃描檔。', credit: '渚', sources: ['#3116 (渚, 2026-12-21)', 'Reference ID: d2b05109-0412-47e5-8ba1-82529d1dce27-Files'], status: 'planned' }] },
    { title: '大眾學習字典', by: '朱翊新、江強、陳綠葑', desc: '1952年增訂一版之大眾學習字典，反映1950年代初期鉛印常用字形與簡體寫法。', credit: '渚', sources: ['#3116 (渚, 2026-12-21)', 'Reference ID: d2b05109-0412-47e5-8ba1-82529d1dce27-Files'], editions: [
      { edition: '1952年增訂一版鉛印本', year: '1952', holder: '', pageCount: 244, credit: '渚', sources: ['#3116 (渚, 2026-12-21)', 'Reference ID: d2b05109-0412-47e5-8ba1-82529d1dce27-Files'], status: 'planned' }] },
  ] },
  { key: 'corpora', works: [
    { title: '日本古典籍くずし字データセット', lang: 'ja', desc: 'CODH公開の江戸期以前古典籍くずし字単字画像データセット。', credit: 'mkpoli', editions: [
      { edition: 'CODH くずし字データセット', holder: '人文学オープンデータ共同利用センター（CODH）', href: 'https://codh.rois.ac.jp/char-shape/', source: 'codh', status: 'published' }] },
    { title: '古活字データセット', lang: 'ja', desc: 'CODH公開の慶長・元和期古活字版単字画像データセット。', credit: 'mkpoli', editions: [
      { edition: 'CODH 古活字データセット', holder: '人文学オープンデータ共同利用センター（CODH）', href: 'https://codh.rois.ac.jp/kokatsuji/', source: 'codh-omt', status: 'published' }] },
    { title: '篆書字体データセット', lang: 'ja', desc: 'CODH公開の篆書字形画像データセット（『説文解字』等を含む）。', credit: 'mkpoli', editions: [
      { edition: 'CODH 篆書字体データセット', holder: '人文学オープンデータ共同利用センター（CODH）', href: 'https://codh.rois.ac.jp/tensho/', source: 'codh-tensho', status: 'published' }] },
    { title: 'みんなで翻刻', lang: 'ja', desc: '歴史資料の市民参加型翻刻プロジェクトによる行・文字データ。', credit: 'mkpoli', editions: [
      { edition: 'Honkoku-Lines', holder: 'みんなで翻刻', href: 'https://honkoku.org/', source: 'hl', status: 'published' },
      { edition: 'みんなで翻刻データ', holder: 'みんなで翻刻', href: 'https://honkoku.org/', source: 'hk', status: 'published' }] },
    { title: 'くずし字データセット（HI Lab）', lang: 'ja', desc: '東京大学史料編纂所が公開する古文書くずし字文字画像データセット。', credit: 'mkpoli', editions: [
      { edition: '東京大学史料編纂所 HI Lab くずし字データセット', holder: '東京大学史料編纂所', href: 'https://www.hi.u-tokyo.ac.jp/', source: 'hi', status: 'published' }] },
    { title: '漢字字体規範史データセット（HNG）', lang: 'ja', desc: '六朝・唐・宋から日本古写経・古刊本に至る時代別漢字字体の規範史データベース。', credit: 'mkpoli', editions: [
      { edition: '基本データセット', holder: '漢字字体規範史データセット保存会', href: 'https://hng-data.org/', source: 'hng', status: 'published' },
      { edition: '切り出しデータ', holder: '漢字字体規範史データセット保存会', href: 'https://hng-data.org/', source: 'hng-kiridashi', status: 'published' }] },
    { title: 'Wikisource', lang: 'en', desc: 'Community-proofread historical texts paired with page scans on Wikisource.', credit: 'mkpoli', editions: [
      { edition: 'Wikisource digitized texts', holder: 'Wikimedia Foundation', href: 'https://wikisource.org/', source: 'ws', status: 'published' }] },
    { title: '국립중앙도서관 디지털도서관', lang: 'ko', desc: '국립중앙도서관 원문 디지털 컬렉션의 고문헌·근대 자료.', credit: 'mkpoli', editions: [
      { edition: '원문보기 디지털 컬렉션', holder: NLK, href: 'https://www.nl.go.kr/', source: 'nlk', status: 'published' }] },
    { title: '古典中国語コーパス共同研究班', lang: 'ja', desc: '古典中国語・漢文資料のテキストと画像を紐づけた研究コーパス。', credit: 'mkpoli', editions: [
      { edition: 'Linked kanbun corpora', holder: '古典中国語コーパス共同研究班', source: 'kyodokenkyu', status: 'published' }] },
    { title: 'The Tangut Collection (EAP140)', lang: 'en', desc: 'Endangered Archives Programme digitized Tangut manuscripts and prints.', credit: 'mkpoli', editions: [
      { edition: 'Endangered Archives Programme EAP140', holder: BL, href: 'https://eap.bl.uk/project/EAP140', source: 'eap140', status: 'published' }] },
    { title: 'IRG Working Set 2024', lang: 'en', desc: 'ISO/IEC JTC 1/SC 2/WG 2 IRG Working Set 2024 candidate ideograph glyphs (Extension K review).', credit: 'mkpoli', editions: [
      { edition: 'IRG Working Set 2024 (WS2024)', holder: 'ISO/IEC JTC 1/SC 2/WG 2 IRG', href: 'https://hc.jsecs.org/irg/ws2024/app/chart.php', source: 'irg-ws2024', status: 'published' }] },
    { title: 'IRG Working Sets Archive (WS2017 & WS2021)', lang: 'en', desc: 'Archived ISO/IEC JTC 1/SC 2/WG 2 IRG Working Set 2017 and 2021 candidate ideograph evidence glyphs.', credit: 'mkpoli', editions: [
      { edition: 'IRG Working Sets Archive (WS2017 & WS2021)', holder: 'ISO/IEC JTC 1/SC 2/WG 2 IRG', source: 'irg-ws-archive', status: 'published' }] },
    { title: '珍字集覽', lang: 'zh', desc: '收錄罕用字、未編碼漢字與歷史字形目擊證據的開放字形資料集。', credit: 'mkpoli', editions: [
      { edition: 'Rare Character Compendium Sightings', holder: 'Glyph Atlas', href: 'https://rare.glyphatlas.org/', source: 'rare-compendium', status: 'published' }] },
    { title: 'Nom OCR Dataset', lang: 'vi', desc: 'CC-BY-4.0 Hán-Nôm historical text OCR training corpus of page images and character annotations.', credit: 'mkpoli', editions: [
      { edition: 'Aerbote88/nom-ocr-data (CC BY 4.0)', holder: 'Albert Errickson', href: 'https://huggingface.co/datasets/Aerbote88/nom-ocr-data', source: 'nom-ocr-data', status: 'published' }] },
    { title: '開源古籍', lang: 'zh', desc: '開源古籍從書影整理的逐字定字與字框，含四庫全書總目、全唐文、文淵閣本四史等十部書。', credit: 'mkpoli', editions: [
      { edition: 'open-guji/book-text (CC BY-SA 4.0)', holder: '開源古籍項目組', href: 'https://github.com/open-guji/book-text', source: 'open-guji', status: 'underway' }] },
    { title: 'Unicode IVD (Ideographic Variation Database)', lang: 'en', desc: 'Ideographic Variation Sequences and representative glyph collections registered with the Unicode Consortium.', credit: '渚', sources: ['#2447 (渚, 2026-12-15)'], editions: [
      { edition: 'Unicode Ideographic Variation Database (IVD)', holder: 'Unicode Consortium', href: 'https://www.unicode.org/ivd/', credit: '渚', sources: ['#2447 (渚, 2026-12-15)'], status: 'planned' }] },
  ] },
  { key: 'calligraphy', works: [
    { title: '高野切', by: '伝紀貫之', lang: 'ja', desc: '平安時代中期書写の『古今和歌集』最古の写本断簡。三種の筆跡に分かれ、かな書道の規範とされる。', editions: [
      { edition: '第一種（清雅堂、1944）', year: null, holder: NDL, href: ndl(1139769), status: 'underway' },
      { edition: '第二種（清雅堂、1944）', year: null, holder: NDL, href: ndl(1139775), status: 'underway' },
      { edition: '第三種（清雅堂、1944）', year: null, holder: NDL, href: ndl(1139783), status: 'underway' },
      { edition: '古今和歌集巻十九断簡（高野切）', year: '1001/1100', holder: TNM, href: colbase('tnm/B-2983'), sources: ['ColBase B-2983: 平安時代・11世紀'], status: 'planned' },
      { edition: '手鑑「藻塩草」 古今和歌集巻第二断簡（高野切）', holder: KNM, href: colbase('kyohaku/B%E7%94%B2414-125'), status: 'planned' }] },
    { title: '風信帖', by: '空海', lang: 'ja', desc: '空海が最澄に宛てた三通の尺牘。王羲之書法を消化した平安初期三筆の代表作。', editions: [
      { edition: '弘法大師風信帖・灌頂記（日本書道学院、1944）', year: null, holder: NDL, href: ndl(1139763), status: 'underway' }] },
    { title: '久隔帖', by: '最澄', lang: 'ja', desc: '最澄が弟子の泰範に宛てた現存唯一の真跡尺牘。温和で謹厳な行書体を伝える。', editions: [
      { edition: '最澄筆 尺牘（久隔帖）', year: '801/900', holder: NNM, href: colbase('narahaku/648-0'), sources: ['ColBase 648-0: 9世紀'], status: 'planned' }] },
    { title: '智証大師諡号勅書', by: '小野道風', lang: 'ja', desc: '延長五年（927）円珍に智証大師の諡号を贈った勅書。小野道風壮年期の代表作。', editions: [
      { edition: '円珍贈法印大和尚位並智証大師諡号勅書', year: '927', holder: TNM, href: colbase('tnm/B-2405-1'), status: 'planned' }] },
    { title: '秋萩帖', by: '伝小野道風・伝藤原行成', lang: 'ja', desc: '平安時代中期の草仮名による古筆。万葉仮名から平仮名への過渡期の書体を伝える。', editions: [
      { edition: '秋萩帖', year: '1001/1200', holder: TNM, href: colbase('tnm/B-2532-1'), sources: ['ColBase B-2532-1: 平安時代・11～12世紀'], status: 'planned' }] },
    { title: '白氏詩巻', by: '藤原行成', lang: 'ja', desc: '藤原行成が白居易の詩八首を墨書した詩巻。和様書道の完成を示す代表作。', editions: [
      { edition: '白氏詩巻（寛仁2年、1018）', year: '1018', holder: TNM, href: colbase('tnm/B-2533'), status: 'planned' }] },
    { title: '寸松庵色紙', by: '伝紀貫之', lang: 'ja', desc: '『古今和歌集』四季歌を散らし書きした平安中期の色紙。三色紙の一。', editions: [
      { edition: '寸松庵色紙「秋のつき」', year: '1001/1100', holder: TNM, href: colbase('tnm/B-2750'), sources: ['ColBase B-2750: 平安時代・11世紀'], status: 'planned' },
      { edition: '寸松庵色紙（清雅堂、1943）', year: null, holder: NDL, href: ndl(1140623), status: 'underway' }] },
    { title: '継色紙', by: '伝小野道風', lang: 'ja', desc: '二枚の色紙を継ぎ合わせて和歌を記した平安中期の古筆。三色紙の一。', editions: [
      { edition: '継色紙', year: '901/1000', holder: TNM, href: colbase('tnm/B-3256'), sources: ['ColBase B-3256: 平安時代・10世紀'], status: 'planned' }] },
    { title: '升色紙', by: '伝藤原行成', lang: 'ja', desc: '正方形に近い料紙に『古今和歌集』を散らし書きした平安後期の古筆。三色紙の一。', editions: [
      { edition: '升色紙', year: '1001/1100', holder: TNM, href: colbase('tnm/B-1325'), sources: ['ColBase B-1325: 平安時代・11世紀'], status: 'planned' }] },
    { title: '関戸本古今和歌集', by: '伝藤原行成', lang: 'ja', desc: '平安時代中期書写の『古今和歌集』冊子本断簡。端正で流麗なかな書風を示す。', editions: [
      { edition: '古今和歌集巻第一断簡（関戸本）', year: '1001/1100', holder: TNM, href: colbase('tnm/B-3448'), sources: ['ColBase B-3448: 平安時代・11世紀'], status: 'planned' }] },
    { title: '元永本古今和歌集', by: '伝源俊頼', lang: 'ja', desc: '元永三年（1120）書写の装飾料紙本『古今和歌集』。完本として伝わる最古の古今集写本。', editions: [
      { edition: '古今和歌集（元永本）', year: '1120', holder: TNM, href: colbase('tnm/B-2814'), status: 'planned' }] },
    { title: '石山切', by: '伝藤原公任', lang: 'ja', desc: '『本願寺本三十六人家集』のうち『貫之集下』『伊勢集』の断簡。装飾料紙に優美なかなを記す。', editions: [
      { edition: '伊勢集断簡（石山切）', year: '1101/1200', holder: TNM, href: colbase('tnm/B-1301'), sources: ['ColBase B-1301: 平安時代・12世紀'], status: 'planned' }] },
    { title: '小島切', by: '伝小野道風', lang: 'ja', desc: '平安時代中期書写の『斎宮女御集』断簡。のびやかな連綿による古筆の名品。', editions: [
      { edition: '斎宮女御集断簡（小島切）', year: '1001/1200', holder: TNM, href: colbase('tnm/B-3031'), sources: ['ColBase B-3031: 平安時代・11～12世紀'], status: 'planned' }] },
    { title: '香紙切', by: '伝小大君', lang: 'ja', desc: '平安時代後期書写の『麗花集』断簡。香染めの料紙に細身の優雅なかなを記す。', editions: [
      { edition: '麗花集（香紙切）', year: '1001/1100', holder: TNM, href: colbase('tnm/B-2755'), sources: ['ColBase B-2755: 平安時代・11世紀'], status: 'planned' }] },
    { title: '屏風土代', by: '小野道風', lang: 'ja', desc: '延長六年（928）大江朝綱作の漢詩を屏風に書くために小野道風が記した下書き。和様漢字の確立を示す。', editions: [
      { edition: '延長六年（928）墨跡（三の丸尚蔵館 SZK003024）', year: '928', holder: '皇居三の丸尚蔵館', href: 'https://collection.shozokan.nich.go.jp/object/SZK003024', sources: ['#2052'], status: 'planned' }] },
    { title: '離洛帖', by: '藤原佐理', lang: 'ja', desc: '正暦二年（991）藤原佐理が大宰府へ赴く途次、下関から京へ送った尺牘。奔放な行草体の名品。', editions: [
      { edition: '正暦二年（991）墨跡（畠山記念館蔵）', year: '991', holder: '畠山記念館', href: 'https://www.hatakeyama-museum.org/collection/writing/000026.html', sources: ['#2052'], status: 'planned' }] },
    { title: '本願寺本三十六人家集', lang: 'ja', desc: '平安時代後期制作の三十六歌仙家集の装飾写本群。多数の能書家によるかな書風の集成。', editions: [
      { edition: '三十六人家集写真帖（後奈良天皇恩賜）', holder: NDL, href: ndl(852360), status: 'planned' }] },
    { title: '廣開土大王陵碑', desc: '高句麗長壽王二年（414）立碑，隸楷過渡期方整渾厚書風，為高句麗石刻代表作。', editions: [
      { edition: '廣開土王碑拓本', year: '1920/1938?', stone: '414', holder: KYU, href: colbase('kyuhaku/P15015'), sources: ['ColBase P15015: 碑:414年、採拓:1920年頃～1938年頃'], status: 'planned' }] },
    { title: '石峯千字文', by: '韓濩', desc: '朝鮮宣祖十六年（1583）韓濩（石峯）奉命書寫的楷書千字文，為朝鮮時代習字範本。', editions: [
      { edition: '筆寫本（三中堂書店，1943）', year: null, holder: NLK, href: commons('CNTS-00047985113 千字文.pdf'), status: 'planned' }] },
    { title: '歲寒圖', by: '金正喜', desc: '朝鮮憲宗十年（1844）金正喜（秋史）謫居濟州時所繪並題跋，反映清代碑學與秋史體書風。', editions: [] },
    { title: '石鼓文', desc: '先秦秦國刻石，凡十鼓，為現存最早石刻大篆文字，上承金文、下啟小篆。', editions: [
      { edition: '石鼓文拓本', holder: TNM, href: colbase('tnm/TB-851'), status: 'planned' }] },
    { title: '散氏盤', desc: '西周晚期青銅禮器，內底銘文三百五十餘字，記夨、散二國田界契約，為金文奇古書風代表。', editions: [
      { edition: '周散氏盤 冊', holder: NPM, href: commons('NPM-故書000967 周散氏盤 冊.pdf'), status: 'planned' }] },
    { title: '泰山刻石', by: '李斯', desc: '秦始皇二十八年（前219）封禪泰山所立小篆刻石，相傳李斯書，為秦代標準小篆範本。', editions: [
      { edition: '泰山刻石', holder: TNM, href: colbase('tnm/TB-764'), status: 'planned' }] },
    { title: '嶧山刻石', by: '李斯', desc: '秦始皇二十八年（前219）東巡鄒嶧山所立刻石，原石已毀，今傳北宋徐鉉摹刻本，呈現典雅小篆字形。', editions: [
      { edition: '嶧山刻石', stone: '993', holder: TNM, href: colbase('tnm/TB-60'), sources: ['ColBase TB-60: 原石：秦時代・前219年、北宋時代・淳化4年(993)'], status: 'planned' }] },
    { title: '琅邪臺刻石', by: '李斯', desc: '秦始皇二十八年（前219）刻石並附二世詔書，為現存原石存字較多之秦代小篆碑刻。', editions: [] },
    { title: '石門頌', desc: '東漢建和二年（148）摩崖刻石，書風奔放舒展，為漢隸摩崖之傑作。', editions: [
      { edition: '石門頌', stone: '148', holder: TNM, href: colbase('tnm/TB-233'), sources: ['ColBase TB-233: 後漢時代・建和2年(148)'], status: 'planned' }] },
    { title: '乙瑛碑', desc: '東漢永興元年（153）立於曲阜孔廟，記魯相乙瑛請置百石卒史事，為漢隸方整典雅之代表。', editions: [
      { edition: '漢乙瑛碑 軸', stone: '153', holder: NPM, href: commons('NPM-故帖000111 漢乙瑛碑 軸.pdf'), sources: ['ColBase TB-1349（同碑）: 後漢時代・永興元年(153)'], status: 'planned' },
      { edition: '乙瑛碑', year: '960/1279?', stone: '153', holder: TNM, href: colbase('tnm/TB-1349'), sources: ['ColBase TB-1349: 後漢時代・永興元年(153)', 'TNM 拓本―３館同時開催による名品展（2004）作品リスト TB-1349: 魯相乙瑛碑（伝宋拓）'], status: 'planned' }] },
    { title: '禮器碑', desc: '東漢永壽二年（156）立於曲阜孔廟，記韓敕造孔廟禮器事，結體瘦勁精嚴，譽為漢隸第一。', editions: [
      { edition: '禮器碑', year: '1368/1644', stone: '156', holder: TNM, href: colbase('tnm/TB-882'), sources: ['ColBase TB-882: 後漢時代・永寿2年(156)', 'TNM 展示作品リスト TB-882: 孔廟礼器碑（明拓）'], status: 'planned' }] },
    { title: '史晨碑', desc: '東漢建寧二年（169）刻於曲阜孔廟，分前後碑，法度謹嚴，為漢隸成熟期標準範本。', editions: [
      { edition: '漢史晨碑 冊', stone: '169', holder: NPM, href: commons('NPM-故帖000069 漢史晨碑 冊.pdf'), sources: ['ColBase TB-886（同碑）: 後漢時代・建寧2年(169)'], status: 'planned' },
      { edition: '史晨碑', stone: '169', holder: TNM, href: colbase('tnm/TB-886'), sources: ['ColBase TB-886: 後漢時代・建寧2年(169)'], status: 'planned' }] },
    { title: '西狹頌', desc: '東漢建寧四年（171）摩崖刻石，頌揚武都太守李翕修治西狹棧道，隸書方整雄渾。', editions: [
      { edition: '西狹頌摩崖（京大人文研石刻拓本KAN0036X）', holder: '京都大学人文科学研究所', href: 'http://kanji.zinbun.kyoto-u.ac.jp/db-machine/imgsrv/takuhon/type_a/html/kan0036x.html', status: 'planned' }] },
    { title: '曹全碑', desc: '東漢中平二年（185）立於郃陽，紀縣令曹全事蹟，波磔秀逸圓潤，為漢隸秀美一路代表。', editions: [
      { edition: '曹全碑', stone: '185', holder: TNM, href: colbase('tnm/TB-880'), sources: ['ColBase TB-880: 後漢時代・中平2年(185)'], status: 'planned' }] },
    { title: '張遷碑', desc: '東漢中平三年（186）立，紀穀城長張遷政績，筆致方勁古樸，為漢隸朴拙一路代表。', editions: [
      { edition: '張遷碑', stone: '186', holder: TNM, href: colbase('tnm/TB-236'), sources: ['ColBase TB-236: 後漢時代・中平3年(186)'], status: 'planned' }] },
    { title: '宣示表', by: '鍾繇', desc: '三國魏鍾繇小楷名作，結體寬博古雅，仍存隸意，開後世楷書法度之先河。', editions: [
      { edition: '魏鍾繇宣示表', holder: KNM, href: colbase('kyohaku/B%E4%B9%99275'), status: 'planned' }] },
    { title: '天發神讖碑', desc: '三國吳天璽元年（276）立石，以隸筆作篆，方折峻拔，為漢晉之際奇特石刻書風。', editions: [
      { edition: '天發神讖碑', stone: '276', holder: TNM, href: colbase('tnm/TB-1375'), sources: ['ColBase TB-1375: 呉時代・天璽元年(276)'], status: 'planned' }] },
    { title: '平復帖', by: '陸機', desc: '西晉陸機致友人信札，為現存年代最早的名人墨跡真本，呈現章草向今草過渡面貌。', editions: [
      { edition: '平復帖卷', holder: PM, status: 'planned' }] },
    { title: '蘭亭序', by: '王羲之', desc: '東晉永和九年（353）王羲之於會稽蘭亭修禊所作序文，譽為「天下第一行書」。', editions: [
      { edition: '定武蘭亭序（獨孤本）', year: '960/1279', holder: TNM, href: colbase('tnm/TB-1351'), sources: ['TNM 拓本―３館同時開催による名品展（2004）作品リスト TB-1351: 定武蘭亭叙－独孤本－（宋拓）'], status: 'planned' },
      { edition: '馮承素摹本（神龍本）', holder: PM, status: 'planned' }] },
    { title: '快雪時晴帖', by: '王羲之', desc: '東晉王羲之行楷書尺牘，筆法圓勁溫潤，與《中秋帖》《伯遠帖》並稱「三希」。', editions: [
      { edition: '晉王羲之快雪時晴帖 冊', holder: NPM, href: commons('NPM-故書000141 晉王羲之快雪時晴帖 冊.pdf'), status: 'planned' }] },
    { title: '十七帖', by: '王羲之', desc: '東晉王羲之晚年草書尺牘彙集，因首帖以「十七日」起首得名，為歷代草書範本。', editions: [
      { edition: '舊榻十七帖 冊', holder: NPM, href: commons('NPM-故帖000062 舊榻十七帖 冊.pdf'), status: 'planned' },
      { edition: '十七帖（宋拓）', year: '960/1279', holder: KNM, href: colbase('kyohaku/B%E7%94%B2336'), status: 'planned' }] },
    { title: '喪亂帖', by: '王羲之', desc: '東晉王羲之行草尺牘唐摹本，含〈喪亂〉〈二謝〉〈得示〉三帖，情感激越、筆勢縱橫。', editions: [
      { edition: '唐摹本（喪亂・二謝・得示帖）', year: '618/907', holder: '皇居三の丸尚蔵館', href: commons('王羲之 喪亂二謝得示帖.jpg'), status: 'planned' }] },
    { title: '樂毅論', by: '王羲之', desc: '東晉王羲之小楷名作，錄三國夏侯玄〈樂毅論〉，法度精嚴，為小楷正宗。', editions: [
      { edition: '樂毅論', holder: KNM, href: colbase('kyohaku/B%E4%B9%99277'), status: 'planned' }] },
    { title: '黃庭經', by: '王羲之', desc: '東晉王羲之小楷名作，書道教〈黃庭內景經〉，筆勢恬淡清逸。', editions: [
      { edition: '黃庭經', holder: TNM, href: colbase('tnm/TB-1361'), status: 'planned' }] },
    { title: '中秋帖', by: '傳王獻之', desc: '傳為東晉王獻之草書尺牘（宋米芾臨本），一筆書連綿流暢，清內府列為「三希」之一。', editions: [
      { edition: '中秋帖卷', holder: PM, status: 'planned' }] },
    { title: '洛神賦十三行', by: '王獻之', desc: '東晉王獻之小楷書曹植〈洛神賦〉，今僅存十三行（碧玉版本），秀美流麗。', editions: [
      { edition: '洛神賦十三行', holder: TNM, href: colbase('tnm/TB-1360'), status: 'planned' }] },
    { title: '爨寶子碑', desc: '東晉義熙元年（405）立於雲南曲靖，隸楷參半、體勢奇倔，反映邊疆漢晉書體過渡。', editions: [
      { edition: '爨寶子碑', stone: '405', holder: TNM, href: colbase('tnm/TB-626'), sources: ['ColBase TB-626: 東晋時代・義熙元年(405)'], status: 'planned' }] },
    { title: '爨龍顏碑', desc: '南朝劉宋大明二年（458）立於雲南陸良，書風雄強峻茂，與《爨寶子碑》並稱「二爨」。', editions: [
      { edition: '劉宋爨龍顏碑拓本', holder: KNM, href: colbase('kyohaku/B%E4%B9%99305'), status: 'planned' }] },
    { title: '龍門二十品', desc: '北魏洛陽龍門石窟造像題記精選二十種，方筆峻利、結體險絕，為魏碑楷書代表。', editions: [
      { edition: '龍門二十品精拓（京大人文研石刻拓本NAN0712A–F）', holder: '京都大学人文科学研究所', href: 'http://kanji.zinbun.kyoto-u.ac.jp/db-machine/imgsrv/takuhon/type_a/html/nan0712a.html', status: 'planned' }] },
    { title: '鄭文公碑', by: '鄭道昭', desc: '北魏永平四年（511）鄭道昭刻於山東摩崖，分上下碑，筆力圓厚寬博，為北碑圓筆代表。', editions: [
      { edition: '滎陽鄭文公碑（明拓）', year: '1368/1644', holder: KNM, href: colbase('kyohaku/B%E7%94%B2409'), status: 'planned' }] },
    { title: '張猛龍碑', desc: '北魏正光三年（522）立於曲阜孔廟，頌魯郡太守張猛龍興學德政，為魏碑正宗典範。', editions: [
      { edition: '明至清初早拓本（底本待選）', year: null, holder: '', credit: 'Syzygy', brief: '擬補收明或清初早拓本作為主要字形見證。', sources: ['#2047 (Syzygy)'], status: 'planned' },
      { edition: '民國時期整拓本（張猛龍碑）', year: '1912/1949', holder: TNM, href: colbase('tnm/TB-453'), sources: ['#2047 (Syzygy)'], status: 'planned' }] },
    { title: '瘞鶴銘', desc: '南朝梁摩崖楷書石刻，刻於鎮江焦山，筆勢寬博飛動，譽為「大字之祖」。', editions: [
      { edition: '瘞鶴銘', stone: '514', holder: TNM, href: colbase('tnm/TB-65'), sources: ['ColBase TB-65: 梁時代・天監13年(514)'], status: 'planned' }] },
    { title: '真草千字文', by: '智永', desc: '隋僧智永以真書、草書二體並寫《千字文》，承二王法乳，為隋唐楷草過渡重要範本。', editions: [
      { edition: '墨拓智永書真草千文 冊', holder: NPM, href: commons('NPM-故帖000004 墨拓智永書真草千文 冊.pdf'), status: 'planned' },
      { edition: '宋拓智永真草千字文', year: '960/1279', holder: KNM, href: colbase('kyohaku/B%E7%94%B2338'), status: 'planned' }] },
    { title: '篆書千字文殘卷', by: '舊題徐鉉', credit: 'Syzygy', sources: ['#2480 (Syzygy, 2026-12-16)'], desc: '舊題宋徐鉉書小篆《千字文》殘卷孤本，存錄五代宋初小篆寫本字形樣貌。', editions: [
      { edition: '偽託徐鉉篆書寫本殘卷（孤本）', holder: '黑龍江省博物館', credit: 'Syzygy', sources: ['#2480 (Syzygy, 2026-12-16)'], status: 'planned' }] },
    { title: '孔子廟堂碑', by: '虞世南', desc: '唐武德年間虞世南撰並書，筆法外柔內剛、清雅含蓄，為初唐楷書四大家代表作之一。', editions: [
      { edition: '宋搨夫子廟堂碑 冊', year: '960/1279', holder: NPM, href: commons('NPM-故帖000041 宋搨夫子廟堂碑 冊.pdf'), status: 'planned' },
      { edition: '虞世南孔子廟堂碑（日本書道學院，1944）', year: null, holder: NDL, href: ndl(1139431), status: 'planned' }] },
    { title: '九成宮醴泉銘', by: '歐陽詢', desc: '唐貞觀六年（632）魏徵撰、歐陽詢書，結構險絕森嚴，譽為「天下第一楷書」。', editions: [
      { edition: '昭和十五年（1940）清雅堂影印端方舊藏南宋拓本（NDL1145008，27丁）', year: '1127/1279', holder: NDL, href: commons('NDL1145008 九成宮醴泉銘 - 海内第一唐拓本.pdf'), credit: 'Syzygy', sources: ['#2043 (Syzygy)'], status: 'planned' },
      { edition: '北宋拓李祺本（原石早拓底本候選）', year: '960/1127', holder: PM, href: 'https://www.dpm.org.cn/collection/impres/234546.html', credit: 'Syzygy', brief: '北京故宮藏北宋拓李祺本，作原石早拓底本候選。', sources: ['#2042 (Syzygy)', '#2052 (Syzygy)'], status: 'planned' },
      { edition: '清順治十三年（1656）翻刻本〔參考〕（故帖000075）', year: '1656', holder: NPM, href: commons('NPM-故帖000075 九成宮醴泉銘 冊.pdf'), credit: 'Syzygy', brief: '順治十三年翻刻本，字形瘦硬，僅作參考。', sources: ['#2042 (Syzygy)', '#2052'], status: 'planned' },
      { edition: '九成宮醴泉銘', stone: '632', holder: TNM, href: colbase('tnm/TB-75'), sources: ['ColBase TB-75: 唐時代・貞観6年(632)'], status: 'planned' }] },
    { title: '皇甫誕碑', by: '歐陽詢', desc: '唐于志寧撰、歐陽詢早年書，結體緊勁峭拔，兼存隋碑遺意。', editions: [
      { edition: '北宋拓皇甫明公碑（大正二年油谷博文堂影印劉健之舊藏本，NDL1185445）', year: '960/1127', holder: NDL, href: commons('NDL1185445 北宋拓皇甫明公碑.pdf'), aliases: [ndl(1185445)], credit: 'Syzygy', brief: '劉健之舊藏北宋拓本影印，作為辨別存字之早拓基準。', sources: ['#2041 (Syzygy)'], status: 'planned' },
      { edition: '清道光以後剪裱墨拓本〔晚拓參考〕（贈拓000302）', stone: '627/641', holder: NPM, href: commons('NPM-贈拓000302 唐歐陽詢書皇甫誕府君碑墨拓本 冊.pdf'), credit: 'Syzygy', sources: ['ColBase TB-351（同碑）: 唐時代・貞観元～15年(627～641)', '#2041 (Syzygy)'], status: 'planned' },
      { edition: '清道光以後整拓本〔晚拓參考〕（TB-351）', stone: '627/641', holder: TNM, href: colbase('tnm/TB-351'), credit: 'Syzygy', sources: ['ColBase TB-351: 唐時代・貞観元～15年(627～641)', '#2041 (Syzygy)'], status: 'planned' }] },
    { title: '化度寺碑', by: '歐陽詢', desc: '唐貞觀五年（631）李百藥撰、歐陽詢書，記化度寺僧邕禪師塔銘，楷法精嚴秀勁。', editions: [
      { edition: '敦煌唐拓殘卷（Pelliot chinois 4510）', year: '618/907', holder: BNF, credit: 'Syzygy', sources: ['#2044 (Syzygy)'], status: 'planned' },
      { edition: '敦煌唐拓殘卷（Stein 5791）', year: '618/907', holder: BL, credit: 'Syzygy', sources: ['#2044 (Syzygy)'], status: 'planned' },
      { edition: '宋拓化度寺碑 冊', year: '960/1279', holder: NPM, href: commons('NPM-故帖000020 宋拓化度寺碑 冊.pdf'), status: 'planned' },
      { edition: '化度寺碑', stone: '631', holder: TNM, href: colbase('tnm/TB-74'), sources: ['ColBase TB-74: 唐時代・貞観5年(631)'], status: 'planned' }] },
    { title: '虞恭公溫彥博碑', by: '歐陽詢', credit: 'Syzygy', sources: ['#3163 (Syzygy, 2026-12-10)'], desc: '唐貞觀十一年（637）岑文本撰、歐陽詢晚年楷書，法度平正清穆，為歐楷晚年代表作。', editions: [
      { edition: '宋搨虞恭公碑（西東書房影印，1926，NDL1182115）', year: '960/1279', holder: NDL, href: commons('NDL1182115 宋搨虞恭公碑.pdf'), aliases: [ndl(1182115)], pageCount: 55, credit: 'Syzygy', sources: ['#3163 (Syzygy, 2026-12-10)'], status: 'planned' }] },
    { title: '溫泉銘', by: '李世民', desc: '唐貞觀二十二年（648）唐太宗李世民撰並書，以行書入碑，開唐代行書刻碑之先河。', editions: [
      { edition: '敦煌唐拓殘卷（Pelliot chinois 4508）', year: '618/907', holder: BNF, href: 'https://gallica.bnf.fr/ark:/12148/btv1b8303120v', credit: 'Syzygy', brief: '唐貞觀二十二年（648）李世民撰並書行書碑唐拓殘卷。', sources: ['#2135 (Syzygy)'], status: 'planned' }] },
    { title: '雁塔聖教序', by: '褚遂良', desc: '唐永徽四年（653）褚遂良書太宗〈聖教序〉與高宗〈述聖記〉，筆致靈動秀逸，為褚楷代表。', editions: [
      { edition: '清初拓本（徐梧生舊藏，剪裱本）', year: '1644/1911', holder: TNM, credit: 'Syzygy', brief: '徐梧生舊藏剪裱本（靈字已損），與館藏整拓本（TB-354）分屬二件。', sources: ['#2134 (Syzygy)'], status: 'planned' },
      { edition: '雁塔聖教序（清光緒拓本）', year: '1875/1908', holder: TNM, href: colbase('tnm/TB-354'), brief: '清光緒拓本（末二行「與乾坤而永大」下道光四年題刻已鑿去）；早本以清初拓為善。', status: 'planned' },
      { edition: '雁塔聖教序（書學院，1941）', year: null, holder: NDL, href: ndl(1184056), status: 'planned' }] },
    { title: '孟法師碑', by: '褚遂良', desc: '唐貞觀十六年（642）岑文本撰、褚遂良書，兼融虞歐筆法而清麗剛勁。', editions: [
      { edition: '影印本（影印剪裱唐拓本）', holder: NDL, href: commons('NDL924688 孟法師碑.pdf'), aliases: [ndl(924688)], credit: 'Syzygy', sources: ['#2294 (Syzygy, 2026-12-15)'], status: 'planned' }] },
    { title: '集王聖教序', by: '王羲之集字、懷仁', desc: '唐咸亨三年（672）弘福寺僧懷仁集王羲之行書刻石，完整保存王氏行書字形面貌。', editions: [
      { edition: '宋拓聖教序 冊（南宋拓，故帖000012）', year: '960/1279', holder: NPM, href: commons('NPM-故帖000012 宋拓聖教序 冊.pdf'), brief: '「聖慈」之「慈」字首三筆及「勝緣」之「緣」字左下以墨描補，仿北宋拓本特徵，使用宜慎。', sources: ['#2291 (Syzygy, 2026-12-14; 展覽說明20081012，轉引)', 'https://commons.wikimedia.org/wiki/File:NPM-%E6%95%85%E5%B8%96000012_%E5%AE%8B%E6%8B%93%E8%81%96%E6%95%99%E5%BA%8F_%E5%86%8A.pdf'], status: 'planned' },
      { edition: '集王聖教序', year: '960/1279', stone: '672', holder: TNM, href: colbase('tnm/TB-1633'), sources: ['ColBase TB-1633: 唐時代・咸亨3年(672)', 'TNM 拓本―３館同時開催による名品展（2004）作品リスト TB-1633: 懐仁集王聖教序（宋拓）'], status: 'planned' }] },
    { title: '書譜', by: '孫過庭', desc: '唐垂拱三年（687）孫過庭撰並草書，既是重要書學理論名著，亦為唐代今草典範。', editions: [
      { edition: '唐孫過庭書譜 卷', year: '687', holder: NPM, href: commons('NPM-故書000058 唐孫過庭書譜 卷.pdf'), status: 'underway' },
      { edition: '宋拓孫過庭書譜（太清樓本，北宋大觀年間內府刻，文物號 新00166130）', year: '1107/1110', holder: '故宮博物院', href: 'https://www.dpm.org.cn/collection/impres/234584.html', credit: 'Syzygy', brief: '上卷殘本，存十四頁，每頁八行、行十至十四字；首行至第二行比墨跡多十七字，有張伯英、羅惇曧、林志均、馬敘倫、齊燕銘等跋。', sources: ['Syzygy (2026-12-15)', 'https://www.dpm.org.cn/collection/impres/234584.html'], status: 'planned' },
      { edition: '停雲館帖本（明嘉靖三十七年（1558）文徵明刻，卷三，購帖000009・文物號P29264，31開）', year: '1558', holder: PM, credit: 'Syzygy', brief: '卷末題「嘉靖三十七年秋七月長洲文氏停雲館摹勒上石」，可作原刻參照；前半卷同曹、薛本而刪殘字與「卷上」題，後半自「約理瞻」起同墨跡本，「心不厭精」後三十字據曹、薛本補成。', sources: ['#2363 (Syzygy, 玄晖allen, 2026-12-15)'], status: 'planned' },
      { edition: '停雲館帖本（停雲館帖十二巻・卷三，請求記号A006100-03）', holder: '東京大学附属図書館', href: 'https://da.dl.itc.u-tokyo.ac.jp/portal/assets/0a6affac-a19f-40ed-b0c8-9aa4fb18a800', iiif: 'https://da.dl.itc.u-tokyo.ac.jp/portal/repo/iiif/0a6affac-a19f-40ed-b0c8-9aa4fb18a800/manifest', pageCount: 28, credit: 'Syzygy', brief: '東京大學附屬圖書館藏《停雲館帖》卷三拓本（28幅），先行作為採圖底本。', sources: ['#2371 (Syzygy, 2026-12-15)', 'https://www.shuge.org/meet/topic/135598/'], status: 'planned' }] },
    { title: '古詩四帖', by: '張旭', desc: '唐張旭狂草名作，錄庾信、謝靈運古詩四首，筆勢連綿飛動、氣勢磅礴。', editions: [
      { edition: '草書古詩四帖卷', holder: '遼寧省博物館', href: commons('張旭 古詩四帖.jpg'), status: 'planned' }] },
    { title: '三墳記', by: '李陽冰', desc: '唐大曆二年（767）李季卿撰、李陽冰書小篆，線條圓勁瘦長，為唐代玉箸篆代表。', editions: [
      { edition: '三墳記拓本', holder: TNM, href: colbase('tnm/TB-113'), status: 'planned' }] },
    { title: '祭姪文稿', by: '顏真卿', desc: '唐乾元元年（758）顏真卿悼念安史之亂殉難從姪顏季明所書草稿，譽為「天下第二行書」。', editions: [
      { edition: '唐顏真卿祭姪文稿 卷', year: '758', holder: NPM, href: commons('NPM-故書000060 唐顏真卿祭姪文稿 卷.pdf'), status: 'planned' }] },
    { title: '爭座位稿', by: '顏真卿', desc: '唐廣德二年（764）顏真卿致郭英乂書稿，行草相間、筆力蒼勁，與《祭姪文稿》並稱雙璧。', editions: [
      { edition: '爭座位稿', holder: TNM, href: colbase('tnm/TB-1635'), status: 'planned' }] },
    { title: '多寶塔碑', by: '顏真卿', desc: '唐天寶十一年（752）岑勳撰、顏真卿早年書，點畫規整、結構嚴密，為顏楷早期代表。', editions: [
      { edition: '宋拓多寶佛塔碑 冊', year: '960/1279', holder: NPM, href: commons('NPM-故帖000019 宋拓多寶佛塔碑 冊.pdf'), status: 'planned' },
      { edition: '顏真卿多寶塔碑（日本書道學院，1944）', year: null, holder: NDL, href: ndl(1139185), status: 'planned' }] },
    { title: '麻姑仙壇記', by: '顏真卿', desc: '唐大曆六年（771）顏真卿撰並書，分大字、小字兩本，雄渾厚重，為顏楷成熟期名作。', editions: [
      { edition: '唐搨顏真卿麻姑仙壇記 卷', year: '618/907', holder: NPM, href: commons('NPM-故帖000003 唐搨顏真卿麻姑仙壇記 卷.pdf'), status: 'planned' },
      { edition: '麻姑仙壇記', year: '960/1279', holder: TNM, href: colbase('tnm/TB-1372'), sources: ['亜東書店 9787550834637（TNM本影印）: 宋拓横木刻本', 'TNM 拓本―３館同時開催による名品展（2004）作品リスト TB-1372: 麻姑仙壇碑（宋拓）'], status: 'planned' }] },
    { title: '顏勤禮碑', by: '顏真卿', desc: '唐大曆十四年（779）顏真卿為曾祖顏勤禮所撰並書神道碑，近代出土，字口清晰完好。', editions: [
      { edition: '顏勤禮碑拓本（Wikimedia Commons分冊）', holder: '', href: commons('SSID-13034969 顏勤禮碑 1.pdf'), links: [{ label: '1', href: commons('SSID-13034969 顏勤禮碑 1.pdf') }, { label: '2', href: commons('SSID-13034970 顏勤禮碑 2.pdf') }], status: 'planned' }] },
    { title: '顏氏家廟碑', by: '顏真卿', desc: '唐建中元年（780）顏真卿晚年為父顏惟貞立碑，寬博厚重，集顏體楷書之大成。', editions: [
      { edition: '顏氏家廟碑 一 冊', stone: '780', holder: NPM, href: commons('NPM-故帖000072 顏氏家廟碑 一 冊.pdf'), sources: ['ColBase TB-366（同碑）: 唐時代・建中元年(780)'], status: 'planned' },
      { edition: '顏氏家廟碑', stone: '780', holder: TNM, href: colbase('tnm/TB-366'), sources: ['ColBase TB-366: 唐時代・建中元年(780)'], status: 'planned' }] },
    { title: '自敘帖', by: '懷素', desc: '唐大曆十二年（777）懷素狂草長卷，錄諸家贈詩自敘書學歷程，筆走龍蛇、圓轉奔逸。', editions: [
      { edition: '唐懷素自敘帖 卷', year: '777', holder: NPM, href: commons('NPM-故書000381 唐懷素自敘帖 卷.pdf'), status: 'planned' }] },
    { title: '玄秘塔碑', by: '柳公權', desc: '唐會昌元年（841）裴休撰、柳公權書，骨力遒勁、結體緊嚴，為「柳體」楷書代表作。', editions: [
      { edition: '玄秘塔碑', stone: '841', holder: TNM, href: colbase('tnm/TB-205'), sources: ['ColBase TB-205: 唐時代・会昌元年(841)'], status: 'planned' },
      { edition: '玄秘塔碑（明治十二年一月九日章盛館翻刻本，小林久兵衛，1879）', year: '1879', holder: NDL, href: ndl(852279), sources: ['#2138 (Syzygy)'], status: 'planned' }] },
    { title: '神策軍碑', by: '柳公權', desc: '唐會昌三年（843）崔鉉撰、柳公權奉敕書，原石久佚，今存北宋拓本孤本，展現柳楷精嚴風貌。', editions: [
      { edition: '宋拓神策軍碑（Wikimedia Commons）', year: '960/1279', holder: NLC, href: commons('唐 柳公权 神策军碑.pdf'), status: 'planned' }] },
    { title: '金剛般若波羅蜜經（柳書金剛經）', by: '柳公權', desc: '唐長慶四年（824）柳公權早年小楷刻石，敦煌唐拓孤本，筆法清勁俐落。', editions: [
      { edition: '敦煌唐拓孤本（Pelliot chinois 4503）', year: '618/907', holder: BNF, href: 'https://gallica.bnf.fr/ark:/12148/btv1b83032540', credit: 'Syzygy', brief: '唐長慶四年（824）柳公權書楷書唐拓卷子本。', sources: ['#2135 (Syzygy)'], status: 'planned' }] },
    { title: '韭花帖', by: '楊凝式', desc: '五代楊凝式行楷書謝饋韭花尺牘，布白疏朗空靈，承唐啟宋，影響北宋尚意書風。', editions: [
      { edition: '清乾隆內府藏本', holder: '無錫博物院', href: commons('韭花帖 清乾隆内府藏本 26×28.5 无锡博物院藏.jpg'), status: 'planned' },
      { edition: '影印本（張好好詩・韭花帖・墨蹟・月儀帖）', holder: NDL, href: ndl(1104824), status: 'planned' }] },
    { title: '寒食帖', by: '蘇軾', desc: '北宋元豐五年（1082）蘇軾貶居黃州寒食節所書詩卷，沉鬱頓挫，譽為「天下第三行書」。', editions: [
      { edition: '北宋蘇東坡書黃州寒食詩 卷', year: '1082', holder: NPM, href: commons('NPM-購書001001 北宋蘇東坡書黃州寒食詩 卷.pdf'), status: 'planned' }] },
    { title: '前赤壁賦', by: '蘇軾', desc: '北宋元豐六年（1083）蘇軾自書〈前赤壁賦〉墨跡卷，行楷豐腴穩健，為蘇書成熟代表。', editions: [
      { edition: '宋蘇軾書前赤壁賦 卷', year: '1083', holder: NPM, href: commons('NPM-故書000068 宋蘇軾書前赤壁賦 卷.pdf'), status: 'planned' }] },
    { title: '豐樂亭記', by: '歐陽修撰、蘇軾書', credit: 'Syzygy', sources: ['#3163 (Syzygy, 2026-12-10)'], desc: '北宋歐陽修撰文、元祐六年（1091）蘇軾大楷書丹刻石，筆勢圓厚莊安。', editions: [
      { edition: '明治十三年（1880）小林久兵衛刊本（NDL853167）', year: '1880', holder: NDL, href: commons('NDL853167 豊楽亭記.pdf'), aliases: [ndl(853167)], pageCount: 25, credit: 'Syzygy', sources: ['#3163 (Syzygy, 2026-12-10)'], status: 'planned' }] },
    { title: '醉翁亭記', by: '歐陽修撰、蘇軾書', credit: 'Syzygy', sources: ['#3163 (Syzygy, 2026-12-10)'], desc: '北宋歐陽修撰文、元祐六年（1091）蘇軾書丹刻石，行楷流麗雄健。', editions: [
      { edition: '蘇軾醉翁亭記碑拓本（SSID-12800254）', holder: '', href: commons('SSID-12800254 蘇軾醉翁亭記碑.pdf'), pageCount: 83, credit: 'Syzygy', sources: ['#3163 (Syzygy, 2026-12-10)'], status: 'planned' },
      { edition: '蘇東坡醉翁亭記碑拓本（SSID-12800255）', holder: '', href: commons('SSID-12800255 蘇東坡醉翁亭記碑.pdf'), pageCount: 85, credit: 'Syzygy', sources: ['#3163 (Syzygy, 2026-12-10)'], status: 'planned' }] },
    { title: '松風閣詩卷', by: '黃庭堅', desc: '北宋崇寧元年（1102）黃庭堅遊鄂州松風閣所書行書詩卷，長槍大戟、結構奇崛。', editions: [
      { edition: '宋黃庭堅自書松風閣詩 卷', year: '1102', holder: NPM, href: commons('NPM-故書000069 宋黃庭堅自書松風閣詩 卷.pdf'), status: 'planned' }] },
    { title: '蜀素帖', by: '米芾', desc: '北宋元祐三年（1088）米芾於蜀素絹上書自作詩八首，八面出鋒、痛快淋漓，為米書代表。', editions: [
      { edition: '宋米芾蜀素帖 卷', year: '1088', holder: NPM, href: commons('NPM-故書000071 宋米芾蜀素帖 卷.pdf'), status: 'planned' }] },
    { title: '苕溪詩卷', by: '米芾', desc: '北宋元祐三年（1088）米芾行書自作詩卷，風神瀟灑、筆致靈動。', editions: [
      { edition: '苕溪詩卷', year: '1088', holder: PM, status: 'planned' }] },
    { title: '虹縣詩卷', by: '米芾', desc: '北宋米芾晚年大字行書詩卷，筆力沉著老辣、氣勢宏闊。', editions: [
      { edition: '行書虹縣詩卷', year: '1106?', holder: TNM, href: colbase('tnm/TB-1459'), sources: ['ColBase TB-1459: 北宋時代・崇寧5年(1106)頃'], status: 'planned' }] },
    { title: '洛神賦卷', by: '趙孟頫', desc: '元趙孟頫行書曹植〈洛神賦〉，筆致流美圓熟，體現元代復古二王書風。', editions: [
      { edition: '行書洛神賦卷', holder: '天津博物館', href: commons('趙孟頫洛神賦.jpg'), status: 'planned' }] },
    { title: '玄妙觀重修三門記', by: '趙孟頫', desc: '元趙孟頫大字楷書代表作，結體端莊寬博、用筆圓潤勁健。', editions: [
      { edition: '楷書玄妙觀重修三門記卷', year: '1301/1368', holder: TNM, href: colbase('tnm/TB-1461'), sources: ['ColBase TB-1461: 元時代・14世紀'], status: 'planned' }] },
    { title: '膽巴碑', by: '趙孟頫', desc: '元延祐三年（1316）趙孟頫奉敕撰並書帝師膽巴碑，為趙氏晚年楷書精嚴典範。', editions: [
      { edition: '膽巴碑卷', year: '1316', holder: PM, status: 'planned' }] },
    { title: '蕭山大成殿記', by: '趙孟頫', credit: 'Syzygy', sources: ['#3163 (Syzygy, 2026-12-10)'], desc: '元大德三年（1299）張伯淳撰文、趙孟頫書《蕭山縣學重建大成殿記》碑，為趙楷成熟期代表作。', editions: [
      { edition: '尚古山房石版本（CNTS-00047978095）', holder: NLK, href: commons('CNTS-00047978095 趙松雪蕭山大成殿記.pdf'), pageCount: 41, credit: 'Syzygy', sources: ['#3163 (Syzygy, 2026-12-10)'], status: 'planned' },
      { edition: '日本書道學院影印本（NDL1141308）', holder: NDL, href: commons('NDL1141308 趙子昂大成殿記.pdf'), aliases: [ndl(1141308)], pageCount: 33, credit: 'Syzygy', sources: ['#3163 (Syzygy, 2026-12-10)'], status: 'planned' }] },
    { title: '大般涅槃經', credit: '老赵', desc: '隋代敦煌寫經楷書卷子，保存隋唐之際寫經體楷書與俗體字形。', editions: [
      { edition: '隋代敦煌寫經楷書卷（F1982.2）', year: '581/618', holder: 'Freer Gallery of Art', href: 'https://asia-archive.si.edu/object/F1982.2/', status: 'planned' }] },
    { title: '薛廷珪撰潁川郡王韓遜生祠文', by: '薛廷珪', desc: '敦煌寫本，十世紀寫卷，記潁川郡王韓遜生祠事；題名依中國國家圖書館定名。', sources: ['#2726 (Syzygy, 2026-12-18)'], credit: 'Syzygy', editions: [
      { edition: '敦煌寫本 P.5043（三紙，四十六行）', holder: BNF, credit: 'Syzygy', sources: ['#2726 (Syzygy, 2026-12-18)'], status: 'planned' }] },
    { title: '王勃集巻第二十九残巻', by: '王勃', lang: 'ja', volumes: '1巻', credit: 'Syzygy', desc: '唐代書寫之《王勃集》卷二十九古寫本殘卷，保存初唐寫本楷行書字形與俗字。', editions: [
      { edition: '唐時代・7～8世紀 紙本墨書（重要文化財，TB-1571）', year: '618/800', holder: TNM, href: 'https://emuseum.nich.go.jp/detail?langId=ja&content_base_id=100857&content_part_id=001', iiif: 'https://emuseum.nich.go.jp/iiifapi/100857001/manifest.json', pageCount: 1, credit: 'Syzygy', brief: 'e国宝；與卷二十八（個人藏）、卷二十九・三十（東京国立博物館）為同卷僚卷。', status: 'planned' }] },
    { title: 'AncientDoc 子部・藝術類（刻本）', volumes: '9種', desc: '《書譜》《定本正續書譜》《墨池編》《歷代名畫記》《畫禪室隨筆》《芥子圖畫傳》等書畫論著明清刻本。', credit: 'mkpoli', editions: [
      { edition: 'AncientDoc 刻本（9種）', holder: 'ByteDance AncientDoc', source: 'ancientdoc-yishu', status: 'published' }] },
  ] },
  { key: 'collections', works: [
    { title: '朱文公校昌黎先生集', by: '韓愈撰、朱熹考異、王伯大音釋', volumes: '40卷、外集10卷、遺文1卷', desc: '唐韓愈文集，宋朱熹據諸本作考異，王伯大散入正文並附音釋。', credit: 'Syzygy', sources: ['#zh (Syzygy, 2026-12-19)'], editions: [
      { edition: '《朱文公校昌黎先生文集》（四部叢刊初編景上海涵芬樓藏元刊本，八冊）', year: '1271/1368', holder: '', href: commons('Sibu Congkan0677-韓愈-朱文公校昌黎先生文集-8-1.djvu'), aliases: [commons('Sibu Congkan0678-韓愈-朱文公校昌黎先生文集-8-2.djvu'), commons('Sibu Congkan0679-韓愈-朱文公校昌黎先生文集-8-3.djvu'), commons('Sibu Congkan0680-韓愈-朱文公校昌黎先生文集-8-4.djvu'), commons('Sibu Congkan0681-韓愈-朱文公校昌黎先生文集-8-5.djvu'), commons('Sibu Congkan0682-韓愈-朱文公校昌黎先生文集-8-6.djvu'), commons('Sibu Congkan0683-韓愈-朱文公校昌黎先生文集-8-7.djvu'), commons('Sibu Congkan0684-韓愈-朱文公校昌黎先生文集-8-8.djvu')], volumes: '8冊', pageCount: 1150, credit: 'Syzygy', status: 'planned' }] },
    { title: '昌黎先生集', by: '韓愈', volumes: '40卷（外集10卷、遺文1卷、集傳1卷）', desc: '唐韓愈詩文集，南宋咸淳間廖瑩中世綵堂校刻本與《河東先生集》並稱宋刻雙璧。', credit: 'Syzygy', sources: ['#3163 (Syzygy, 2026-12-19)'], editions: [
      { edition: '宋咸淳廖氏世綵堂刻本（中華再造善本影印，ZHSY000304）', year: '1265/1274', holder: ZHSY, href: commons('ZHSY000304 昌黎先生集四十卷外集十卷遺文一卷朱子校昌黎先生集傳一卷 (唐)韓愈 撰(宋)廖瑩中 校正 宋咸淳廖氏世綵堂刻本.pdf'), pageCount: 1304, credit: 'Syzygy', sources: ['#3163 (Syzygy, 2026-12-19)'], status: 'planned' }] },
    { title: '河東先生集', by: '柳宗元', volumes: '45卷（外集2卷）', desc: '唐柳宗元詩文集，南宋咸淳間廖瑩中世綵堂校刻本，為宋代別集刻本代表。', credit: 'Syzygy', sources: ['#3163 (Syzygy, 2026-12-19)'], editions: [
      { edition: '宋咸淳廖氏世綵堂刻本（中華再造善本影印，ZHSY000311）', year: '1265/1274', holder: ZHSY, href: commons('ZHSY000311 河東先生集四十五卷外集二卷 (唐)柳宗元 撰 宋咸淳廖氏世綵堂刻本.pdf'), pageCount: 1252, credit: 'Syzygy', sources: ['#3163 (Syzygy, 2026-12-19)'], status: 'planned' }] },
    { title: '歐陽文忠公集', by: '歐陽修', volumes: '153卷（年譜1卷、附錄5卷）', desc: '北宋歐陽修詩文全集，南宋慶元二年周必大據諸本參校刊刻，為宋代別集善本代表。', credit: '千千结', sources: ['#3163 (千千结, 2026-12-19)'], editions: [
      { edition: '宋慶元二年（1196）周必大刻本（中華再造善本影印，ZHSY000347）', year: '1196', holder: ZHSY, href: commons('ZHSY000347 歐陽文忠公集一百五十三卷年譜一卷附錄五卷 (宋)歐陽修 撰 宋慶元二年周必大刻本.pdf'), aliases: ['https://commons.wikimedia.org/wiki/File:ZHSY000347_%E6%AD%90%E9%99%BD%E6%96%87%E5%BF%A0%E5%85%AC%E9%9B%86%E4%B8%80%E7%99%BE%E4%BA%94%E5%8D%81%E4%B8%89%E5%8D%B7%E5%B9%B4%E8%AD%9C%E4%B8%80%E5%8D%B7%E9%99%84%E9%8C%84%E4%BA%94%E5%8D%B7_%28%E5%AE%8B%29%E6%AD%90%E9%99%BD%E4%BF%AE_%E6%92%B0_%E5%AE%8B%E6%85%B6%E5%85%83%E4%BA%8C%E5%B9%B4%E5%91%A8%E5%BF%85%E5%A4%A7%E5%88%BB%E6%9C%AC.pdf'], pageCount: 3238, credit: '千千结', sources: ['#3163 (千千结, 2026-12-19)'], status: 'planned' },
      { edition: '明嘉靖三十九年（1560）何遷刻本（二十四冊，DRS 50451256）', year: '1560', holder: HYL, href: commons('Harvard drs 50451256 歐陽文忠公集 v.1 序 本傳 年譜 總目 居士集.pdf'), volumes: '24冊', credit: '千千结', sources: ['#3163 (千千结, 2026-12-19)'], status: 'planned' }] },
    { title: '成実論 : 天長点', lang: 'ja', desc: '平安初期・天長五年（828）加点の古訓点資料。奈良・平安期の写経体漢字と初期仮名点を伝える。', credit: 'mkpoli', editions: [
      { edition: '天長点（貴重図書複製会）', holder: NDL, href: ndl(1014828), source: 'ndl', status: 'published' }] },
    { title: '平家物語 : 真字熱田本', lang: 'ja', volumes: '12巻', desc: '室町期書写の真名（漢字専用）表記による『平家物語』諸本。中世の当て字・異体字資料。', credit: 'mkpoli', editions: [
      { edition: '真字熱田本（十二巻）', holder: NDL, href: 'https://ndlsearch.ndl.go.jp/books/R100000002-I000000703325', status: 'underway' }] },
    { title: '李太白文集', by: '李白', volumes: '30卷', desc: '唐李白詩文集，北宋宋敏求編次三十卷，南宋蜀刻本為現存最古完整刻本系統。', credit: '千千结', editions: [
      { edition: '南宋蜀刻本（三十卷，A01021／國圖01025，卷十五至二十四為後配）', year: '1127/1279', holder: NLC, href: 'https://commons.wikimedia.org/wiki/Category:%E6%9D%8E%E5%A4%AA%E7%99%BD%E6%96%87%E9%9B%86', brief: '國圖善本01025（A01021，掃描組412004001072）；卷十五至二十四為後配卷，收宋本字形時宜分別標記。', sources: ['#2052'], status: 'planned' }] },
    { title: '范文正公集', by: '范仲淹', volumes: '20卷', desc: '北宋范仲淹詩文集。', editions: [
      { edition: '北宋刻本', year: '960/1127', holder: NLC, href: 'https://guji.nlc.cn/resource/resourceDetail?id=1011084&type=ziyuan', volumes: '9冊', credit: 'Syzygy', brief: '著錄題名《范文正公文集》二十卷；北宋（960–1127）刻本，卷一抄配。國家珍貴古籍名錄號01079，索書號11393；線裝，19.2×30.5cm；9行18字，白口，左右雙邊。', sources: ['#1885 (Syzygy)', '#2287 (Syzygy, 2026-12-14)', '#2287 (玄晖allen, 2026-12-14)'], status: 'planned' }] },
    { title: '陵陽先生詩', by: '韓駒', volumes: '4卷', desc: '宋韓駒詩集，清沈曾植合輯入《西江詩派韓饒二集》。', sources: ['#2090 (宇宙微光, 千千结)'], credit: '宇宙微光', editions: [
      { edition: '清宣統二年（1910）姚埭沈氏仿宋刊本（《西江詩派韓饒二集》本）', year: '1910', holder: NLC, href: commons('NLC892-411999024375-38574 陵陽先生詩.pdf'), pageCount: 71, credit: '宇宙微光', brief: '善本書號14618，章鈺校並跋；京都大學人文科學研究所亦藏。', sources: ['#2090 (宇宙微光, 千千结)', '中國國家圖書館著錄（善本書號14618，Wikimedia Commons）：沈曾植，清宣統2年[1910]，刻本', '牌記（掃描第4頁）：宣統庚戌姚埭沈氏仿宋重刻'], status: 'planned' }] },
    { title: '倚松老人詩集', by: '饒節', volumes: '2卷', desc: '宋饒節詩集，清沈曾植合輯入《西江詩派韓饒二集》。', sources: ['#2090 (宇宙微光, 千千结)'], credit: '宇宙微光', editions: [
      { edition: '清宣統二年（1910）姚埭沈氏仿宋刊本（《西江詩派韓饒二集》本）', year: '1910', holder: '京都大学人文科学研究所', credit: '宇宙微光', sources: ['#2090 (宇宙微光, 千千结)'], status: 'planned' }] },
    { title: '稼軒長短句', by: '辛棄疾', volumes: '12卷', desc: '南宋辛棄疾詞集十二卷，元大德三年鉛山廣信書院刻本為現存重要早本。', sources: ['#2090 (宇宙微光, 千千结)'], credit: '宇宙微光', editions: [
      { edition: '元大德三年（1299）鉛山廣信書院刊本（十二卷）', year: '1299', holder: '', credit: '宇宙微光', sources: ['#2090 (宇宙微光, 千千结)'], status: 'planned' }] },
    { title: '東坡集', by: '蘇軾', volumes: '40卷（存23卷）', desc: '北宋蘇軾詩文集，南宋杭州刊本存二十三卷。', sources: ['#2090 (宇宙微光, 千千结)'], credit: '宇宙微光', editions: [
      { edition: '南宋杭州刊本（四十卷存二十三卷）', year: '1127/1279', holder: NAJ, credit: '宇宙微光', sources: ['#2090 (宇宙微光, 千千结)'], status: 'planned' }] },
    { title: '芙蓉洞全傳', volumes: '10卷', desc: '明清白話小說十卷本（看典古籍OCR四種收錄，底本版次待核）。', sources: ['#2090 (宇宙微光, 千千结)'], credit: '宇宙微光', editions: [
      { edition: '十卷本（版次待核）', holder: '', credit: '宇宙微光', sources: ['#2090 (宇宙微光, 千千结)'], status: 'planned' }] },
    { title: '雁門集', by: '薩都剌', volumes: '4卷', credit: 'Syzygy', sources: ['#2403 (Syzygy, 2026-12-15)'], desc: '元薩都剌撰詩文別集，文瀾閣等四庫寫本存錄清代館閣楷書樣本。', editions: [
      { edition: '清乾隆間寫文溯閣四庫全書本（四卷）', year: '1736/1795', holder: '九州大学附属図書館', href: commons('KUL202358691 雁門集四卷 清乾隆間寫文溯閣四庫全書本.pdf'), credit: 'Syzygy', sources: ['#2403 (Syzygy, 2026-12-15)'], status: 'planned' }] },
    { title: '長沙馬王堆漢墓簡帛集成', volumes: '第一冊', credit: 'Syzygy', desc: '長沙馬王堆三號漢墓出土帛書《老子》甲本、乙本及卷前古佚書高清圖版，呈現西漢初期篆隸過渡字形。', editions: [
      { edition: '第一冊 圖版（老子甲本・老子乙本及卷前古佚書襯頁）', holder: '', href: commons('長沙馬王堆漢墓簡帛集成 第一冊 老子甲本 圖版.pdf'), links: [{ label: '老子甲本', href: commons('長沙馬王堆漢墓簡帛集成 第一冊 老子甲本 圖版.pdf') }, { label: '老子乙本及古佚書', href: commons('長沙馬王堆漢墓簡帛集成 第一冊 老子乙本及卷前古佚書襯頁 圖版.pdf') }], credit: 'Syzygy', status: 'planned' }] },
    { title: '杜工部集', by: '杜甫撰、王洙編', volumes: '20卷（補遺1卷）', desc: '北宋王洙編定的杜甫詩文集。', sources: ['#2788 (千千结, 2026-12-19)'], credit: '千千结', editions: [
      { edition: '影鈔宋紹興間刊本（二十卷補遺一卷，十六冊，索書號402.42 09514）', holder: NCL, href: commons('NCL-09514 杜工部集.pdf'), volumes: '16冊', pageCount: 568, credit: '千千结', brief: '10行20字，左右雙欄，版心線黑口。', sources: ['#2788 (千千结, 2026-12-19)'], status: 'planned' }] },
    { title: '杜工部草堂詩箋', by: '杜甫撰、蔡夢弼會箋', volumes: '40卷（年譜2卷）', desc: '南宋蔡夢弼會箋的杜甫詩注本。', sources: ['#2788 (千千结, 2026-12-19)'], credit: '千千结', editions: [
      { edition: '元大德間桂軒陳氏翻宋刊本（十冊，請求番号別041-0002）', year: '1297/1307', holder: NAJ, href: naj(3006673), volumes: '10冊', credit: '千千结', brief: '外集缺；林羅山舊藏。', sources: ['#2788 (千千结, 2026-12-19)'], status: 'planned' }] },
    { title: '分門集註杜工部詩', by: '杜甫撰', volumes: '25卷（年譜1卷）', desc: '宋人分門類編集注的杜甫詩集，附呂大防、蔡興宗、魯訔所撰年譜。', sources: ['#2788 (千千结, 2026-12-19)'], credit: '千千结', editions: [
      { edition: '宋刻本', year: '960/1279', holder: '上海圖書館', href: commons('Shanghai 分門集註杜工部詩二十五卷年譜一卷.pdf'), pageCount: 867, credit: '千千结', status: 'planned' },
      { edition: '四部叢刊影南海潘氏藏宋刊本（十冊）', year: '960/1279', holder: '', href: commons('Sibu Congkan0634-杜甫-分門集註杜工部詩-10-01.djvu'), aliases: Array.from({ length: 9 }, (_, i) => commons(`Sibu Congkan${String(635 + i).padStart(4, '0')}-杜甫-分門集註杜工部詩-10-${String(i + 2).padStart(2, '0')}.djvu`)), volumes: '10冊', credit: '千千结', sources: ['#2788 (千千结, 2026-12-19)'], status: 'planned' }] },
    { title: '蘇文定公文集', by: '蘇轍', volumes: '存2卷', credit: '宇宙微光', sources: ['#2909 (宇宙微光, 2026-12-20)'], desc: '北宋蘇轍別集；宋孝宗時眉山刊大字本為現存珍貴蜀刻大字別集樣本。', editions: [
      { edition: '宋孝宗時（1163–1189）眉山刊大字本（存二卷，一冊，NCL-10234）', year: '1163/1189', holder: NCL, href: commons('NCL-10234 蘇文定公文集.pdf'), volumes: '1冊', pageCount: 86, credit: '宇宙微光', brief: '索書號402.52 10234；9行15字，左右雙欄，白口單魚尾；沈曾植舊藏。', sources: ['#2909 (宇宙微光, 2026-12-20)'], status: 'planned' }] },
    { title: 'AncientDoc 集部・別集類（刻本）', volumes: '10種', desc: '《昌黎先生集》《東坡全集》《安陽集》《高適集》等歷代別集明清刻本。', credit: 'mkpoli', editions: [
      { edition: 'AncientDoc 刻本（10種）', holder: 'ByteDance AncientDoc', source: 'ancientdoc-bieji', status: 'published' }] },
  ] },
  { key: 'anthologies', works: [
    { title: '皇霸文紀', by: '梅鼎祚', volumes: '13卷', desc: '明梅鼎祚輯《文紀》（《歷代文紀》）之《皇霸文紀》。', credit: '千千结', sources: ['#3121 (千千结, 2026-12-22)', '法式善《陶廬雜錄》卷四，維基文庫轉錄（2026-12-22查閱）: https://zh.wikisource.org/wiki/陶廬雜錄/卷4', '候選本（#3121）：CADAL06070502–06070506分卷DjVu，刊本及藏所待核；Wikimedia Commons文件目錄（2026-12-22查閱）: https://commons.wikimedia.org/wiki/Commons:Library_back_up_project/file_list/CADAL/15', '候選本（#3121）：國圖NLC892-411999011166分冊PDF；天一閣藏崇禎本；書目及影像完整性待核。國圖第3冊線索（IRG WS2024 03534，2026-12-22查閱）: https://hc.jsecs.org/irg/ws2024/app/?id=03534'], editions: [
      { edition: '明崇禎刻本（《文紀》冊1–5）', year: '1628/1644', holder: HYL, href: 'https://id.lib.harvard.edu/alma/990077779540203941/catalog', credit: '千千结', brief: '合訂本DRS 49682944存六種，各冊影像對應待核。', sources: ['Harvard-Yenching Library書目，Wikimedia Commons轉錄（2026-12-22查閱）: https://commons.wikimedia.org/wiki/File:Harvard_drs_49682944_文紀_v.22.pdf', '合訂本影像: https://iiif.lib.harvard.edu/manifests/view/drs:49682944'], status: 'planned' }] },
    { title: '西漢文紀', by: '梅鼎祚', volumes: '24卷', desc: '明梅鼎祚輯《文紀》（《歷代文紀》）之《西漢文紀》。', credit: '千千结', sources: ['#3121 (千千结, 2026-12-22)', '法式善《陶廬雜錄》卷四，維基文庫轉錄（2026-12-22查閱）: https://zh.wikisource.org/wiki/陶廬雜錄/卷4'], editions: [
      { edition: '明崇禎刻本（《文紀》冊6–13）', year: '1628/1644', holder: HYL, href: 'https://id.lib.harvard.edu/alma/990077779560203941/catalog', credit: '千千结', brief: '合訂本DRS 49682944存六種，各冊影像對應待核。', sources: ['Harvard-Yenching Library書目，Wikimedia Commons轉錄（2026-12-22查閱）: https://commons.wikimedia.org/wiki/File:Harvard_drs_49682944_文紀_v.22.pdf', '合訂本影像: https://iiif.lib.harvard.edu/manifests/view/drs:49682944'], status: 'planned' }] },
    { title: '東漢文紀', by: '梅鼎祚', volumes: '32卷', desc: '明梅鼎祚輯《文紀》（《歷代文紀》）之《東漢文紀》。', credit: '千千结', sources: ['#3121 (千千结, 2026-12-22)', '法式善《陶廬雜錄》卷四，維基文庫轉錄（2026-12-22查閱）: https://zh.wikisource.org/wiki/陶廬雜錄/卷4', '四庫本全文線索（#3121，底本影像待核）: https://zh.wikisource.org/wiki/東漢文紀_(四庫全書本)'], editions: [] },
    { title: '三國文紀', by: '梅鼎祚', volumes: '魏18卷、蜀漢2卷、吳4卷', desc: '明梅鼎祚輯《文紀》（《歷代文紀》）之《三國文紀》。', credit: '千千结', sources: ['#3121 (千千结, 2026-12-22)', '法式善《陶廬雜錄》卷四，維基文庫轉錄（2026-12-22查閱）: https://zh.wikisource.org/wiki/陶廬雜錄/卷4'], editions: [
      { edition: '明崇禎刻本（《文紀》冊14–25）', year: '1628/1644', holder: HYL, href: 'https://id.lib.harvard.edu/alma/990077779570203941/catalog', credit: '千千结', brief: '合訂本DRS 49682944存六種，各冊影像對應待核。', sources: ['Harvard-Yenching Library書目，Wikimedia Commons轉錄（2026-12-22查閱）: https://commons.wikimedia.org/wiki/File:Harvard_drs_49682944_文紀_v.22.pdf', '合訂本影像: https://iiif.lib.harvard.edu/manifests/view/drs:49682944'], status: 'planned' }] },
    { title: '西晉文紀', by: '梅鼎祚', volumes: '20卷', desc: '明梅鼎祚輯《文紀》（《歷代文紀》）之《西晉文紀》。', credit: '千千结', sources: ['#3121 (千千结, 2026-12-22)', '法式善《陶廬雜錄》卷四，維基文庫轉錄（2026-12-22查閱）: https://zh.wikisource.org/wiki/陶廬雜錄/卷4'], editions: [
      { edition: '明崇禎刻本（《文紀》冊26–45）', year: '1628/1644', holder: HYL, href: 'https://id.lib.harvard.edu/alma/990077779580203941/catalog', credit: '千千结', brief: '合訂本DRS 49682944存六種，各冊影像對應待核。', sources: ['Harvard-Yenching Library書目，Wikimedia Commons轉錄（2026-12-22查閱）: https://commons.wikimedia.org/wiki/File:Harvard_drs_49682944_文紀_v.22.pdf', '合訂本影像: https://iiif.lib.harvard.edu/manifests/view/drs:49682944'], status: 'planned' }] },
    { title: '宋文紀', by: '梅鼎祚', volumes: '18卷', desc: '明梅鼎祚輯《文紀》（《歷代文紀》）之《宋文紀》。', credit: '千千结', sources: ['#3121 (千千结, 2026-12-22)', '法式善《陶廬雜錄》卷四，維基文庫轉錄（2026-12-22查閱）: https://zh.wikisource.org/wiki/陶廬雜錄/卷4', '四庫本全文線索（#3121，底本影像待核）: https://zh.wikisource.org/wiki/宋文紀_(四庫全書本)'], editions: [] },
    { title: '南齊文紀', by: '梅鼎祚', volumes: '10卷', desc: '明梅鼎祚輯《文紀》（《歷代文紀》）之《南齊文紀》。', credit: '千千结', sources: ['#3121 (千千结, 2026-12-22)', '法式善《陶廬雜錄》卷四，維基文庫轉錄（2026-12-22查閱）: https://zh.wikisource.org/wiki/陶廬雜錄/卷4', '四庫本全文線索（#3121，底本影像待核）: https://zh.wikisource.org/wiki/南齊文紀_(四庫全書本)'], editions: [] },
    { title: '梁文紀', by: '梅鼎祚', volumes: '14卷', desc: '明梅鼎祚輯《文紀》（《歷代文紀》）之《梁文紀》。', credit: '千千结', sources: ['#3121 (千千结, 2026-12-22)', '法式善《陶廬雜錄》卷四，維基文庫轉錄（2026-12-22查閱）: https://zh.wikisource.org/wiki/陶廬雜錄/卷4'], editions: [
      { edition: '明崇禎刻本（《文紀》冊46–57）', year: '1628/1644', holder: HYL, href: 'https://id.lib.harvard.edu/alma/990077779600203941/catalog', credit: '千千结', brief: '合訂本DRS 49682944存六種，各冊影像對應待核。', sources: ['Harvard-Yenching Library書目，Wikimedia Commons轉錄（2026-12-22查閱）: https://commons.wikimedia.org/wiki/File:Harvard_drs_49682944_文紀_v.22.pdf', '合訂本影像: https://iiif.lib.harvard.edu/manifests/view/drs:49682944'], status: 'planned' }] },
    { title: '陳文紀', by: '梅鼎祚', volumes: '8卷', desc: '明梅鼎祚輯《文紀》（《歷代文紀》）之《陳文紀》。', credit: '千千结', sources: ['#3121 (千千结, 2026-12-22)', '法式善《陶廬雜錄》卷四，維基文庫轉錄（2026-12-22查閱）: https://zh.wikisource.org/wiki/陶廬雜錄/卷4', '四庫本全文線索（#3121，底本影像待核）: https://zh.wikisource.org/wiki/陳文紀_(四庫全書本)'], editions: [] },
    { title: '北齊文紀', by: '梅鼎祚', volumes: '3卷', desc: '明梅鼎祚輯《文紀》（《歷代文紀》）之《北齊文紀》。', credit: '千千结', sources: ['#3121 (千千结, 2026-12-22)', '法式善《陶廬雜錄》卷四，維基文庫轉錄（2026-12-22查閱）: https://zh.wikisource.org/wiki/陶廬雜錄/卷4', '四庫本全文線索（#3121，底本影像待核）: https://zh.wikisource.org/wiki/北齊文紀_(四庫全書本)'], editions: [] },
    { title: '後周文紀', by: '梅鼎祚', volumes: '8卷', desc: '明梅鼎祚輯《文紀》（《歷代文紀》）之《後周文紀》。', credit: '千千结', sources: ['#3121 (千千结, 2026-12-22)', '法式善《陶廬雜錄》卷四，維基文庫轉錄（2026-12-22查閱）: https://zh.wikisource.org/wiki/陶廬雜錄/卷4', '四庫本全文線索（#3121，底本影像待核）: https://zh.wikisource.org/wiki/後周文紀_(四庫全書本)'], editions: [] },
    { title: '隋文紀', by: '梅鼎祚', volumes: '8卷', desc: '明梅鼎祚輯《文紀》（《歷代文紀》）之《隋文紀》。', credit: '千千结', sources: ['#3121 (千千结, 2026-12-22)', '法式善《陶廬雜錄》卷四，維基文庫轉錄（2026-12-22查閱）: https://zh.wikisource.org/wiki/陶廬雜錄/卷4'], editions: [
      { edition: '明崇禎刻本（《文紀》冊58–63）', year: '1628/1644', holder: HYL, href: 'https://id.lib.harvard.edu/alma/990077779610203941/catalog', credit: '千千结', brief: '合訂本DRS 49682944存六種，各冊影像對應待核。', sources: ['Harvard-Yenching Library書目，Wikimedia Commons轉錄（2026-12-22查閱）: https://commons.wikimedia.org/wiki/File:Harvard_drs_49682944_文紀_v.22.pdf', '合訂本影像: https://iiif.lib.harvard.edu/manifests/view/drs:49682944'], status: 'planned' }] },
    { title: '釋文紀', by: '梅鼎祚', volumes: '45卷', desc: '明梅鼎祚別輯佛教文獻總集，與《文紀》（《歷代文紀》）相關。', credit: '千千结', sources: ['#3121 (千千结, 2026-12-22)', '法式善《陶廬雜錄》卷四，維基文庫轉錄（2026-12-22查閱）: https://zh.wikisource.org/wiki/陶廬雜錄/卷4'], editions: [] },
    { title: '全上古三代秦漢三國六朝文', by: '嚴可均', volumes: '741卷', desc: '清嚴可均輯上古至隋代散文總集，分十五代，廣泛輯錄正史、類書與金石所載古文。', credit: '千千结', sources: ['#3097 (千千结, 2026-12-21)'], editions: [] },
    { title: '元曲選', by: '臧懋循', volumes: '100卷', desc: '明萬曆間臧懋循輯元代雜劇總集，收錄關漢卿、馬致遠等作家雜劇百種，為元雜劇最重要選本。', credit: '千千结', sources: ['#3097 (千千结, 2026-12-21)'], editions: [] },
    { title: '明詩綜', by: '朱彝尊', volumes: '100卷', desc: '清朱彝尊編明代詩歌總集，收錄明代詩人三千四百餘家，每家附小傳並輯錄《靜志居詩話》。', credit: '千千结', sources: ['#3097 (千千结, 2026-12-21)'], editions: [] },
    { title: '晚晴簃詩匯', by: '徐世昌等', volumes: '200卷', desc: '民國徐世昌主持編纂之清代詩歌總集（又名《清詩匯》），收錄清代詩人六千一百餘家，附詩話小傳。', credit: '千千结', sources: ['#3097 (千千结, 2026-12-21)'], editions: [] },
    { title: '中州集', by: '元好問', volumes: '10卷（附《中州樂府》1卷）', desc: '金元好問編金代詩歌總集，以詩存史，收錄金代詩人二百四十餘家並附小傳與詩評。', credit: '千千结', sources: ['#3097 (千千结, 2026-12-21)'], editions: [] },
    { title: '列朝詩集', by: '錢謙益', volumes: '81卷', desc: '清錢謙益編明代詩歌總集，分乾、甲、乙、丙、丁、閏六集，以詩存史，每家附錄小傳。', credit: '千千结', sources: ['#3077 (千千结, 2026-12-21)'], editions: [
      { edition: '清順治九年（1652）毛氏汲古閣刻本（《中華再造善本》影印，六函三十六冊）', year: '1652', holder: NLC, href: commons('ZHSY100164_列朝詩集_清錢謙益輯_清順治九年毛氏汲古閣刻本.pdf'), aliases: ['https://upload.wikimedia.org/wikipedia/commons/1/1b/ZHSY100164_%E5%88%97%E6%9C%9D%E8%A9%A9%E9%9B%86_%E6%B8%85%E9%8C%A2%E8%AC%99%E7%9B%8A%E8%BC%AF_%E6%B8%85%E9%A0%86%E6%B2%BB%E4%B9%9D%E5%B9%B4%E6%AF%9B%E6%B0%8F%E6%B1%B2%E5%8F%A4%E9%96%A3%E5%88%BB%E6%9C%AC.pdf'], volumes: '36冊', credit: '千千结', brief: '《中華再造善本》清代編影印國圖藏汲古閣初刻本，共3081頁。', sources: ['#3077 (千千结, 2026-12-21)'], status: 'planned' },
      { edition: '清順治九年（1652）毛氏汲古閣刊本（國分本，四十冊）', year: '1652', holder: '宮内庁書陵部', volumes: '40冊', credit: '千千结', brief: '宮內廳書陵部圖書寮文庫藏國分本；線上數位連結待補。', sources: ['#3077 (千千结, 2026-12-21)'], status: 'planned' }] },
    { title: '玉臺新詠', by: '徐陵', volumes: '10卷', desc: '南朝陳徐陵編詩歌總集，收錄漢魏至梁代詩歌，保存《古詩為焦仲卿妻作》等早期五言詩。', credit: '千千结', sources: ['#3073 (千千结, 2026-12-21)'], editions: [
      { edition: '唐寫本殘卷（敦煌，Pelliot chinois 2503）', year: '618/907', holder: BNF, href: 'https://gallica.bnf.fr/ark:/12148/btv1b83041131', credit: '千千结', brief: '存卷二殘卷，首尾俱缺。', sources: ['#3073 (千千结, 2026-12-21; Gallica link: allen)', 'International Dunhuang Programme, Pelliot chinois 2503 (accessed 2026-12-21): https://idp.bl.uk/references/PelliotChinois_II/', 'Gallica catalogue and IIIF manifest returned HTTP 403 on 2026-12-21; digital record identity uncertain: https://gallica.bnf.fr/iiif/ark:/12148/btv1b83041131/manifest.json'], status: 'planned' },
      { edition: '明崇禎六年（1633）趙均刊本（十卷，二冊，T 5237.0329 74b）', year: '1633', holder: HYL, href: commons('Harvard drs 48743770 玉臺新詠 v.1卷一至卷五.pdf'), aliases: [commons('Harvard drs 48743770 玉臺新詠 v.2卷六至卷十.pdf'), 'https://id.lib.harvard.edu/alma/990080981430203941/catalog', 'https://iiif.lib.harvard.edu/manifests/view/drs:48743770'], links: [{ label: '卷一至卷五', href: commons('Harvard drs 48743770 玉臺新詠 v.1卷一至卷五.pdf') }, { label: '卷六至卷十', href: commons('Harvard drs 48743770 玉臺新詠 v.2卷六至卷十.pdf') }, { label: 'HOLLIS書目', href: 'https://id.lib.harvard.edu/alma/990080981430203941/catalog' }], volumes: '2冊', pageCount: 93, credit: '千千结', brief: '哈佛燕京圖書館藏明崇禎六年趙均刊本，DRS 48743770；維基共享備份兩冊PDF（44、49頁）。', sources: ['#zh (千千结, 2026-12-21)', 'Harvard-Yenching Library書目（2026-12-22查閱）: https://id.lib.harvard.edu/alma/990080981430203941/catalog', 'Harvard DRS檢視頁: https://iiif.lib.harvard.edu/manifests/view/drs:48743770'], status: 'planned' }] },
    { title: '元文類', by: '蘇天爵', volumes: '70卷（目錄3卷）', desc: '元蘇天爵編元代詩文總集，原名《國朝文類》，按文體分類選錄。', sources: ['#zh (千千结, 2026-12-18)', '#2759'], credit: '千千结', editions: [
      { edition: '元至正間西湖書院刊本（三十六冊）', year: '1341/1368', holder: '静嘉堂文庫', href: commons('SBL249 國朝文類.pdf'), volumes: '36冊', pageCount: 1806, credit: '千千结', status: 'planned' }] },
    { title: '松陵集', by: '皮日休、陸龜蒙', volumes: '10卷', desc: '晚唐皮日休、陸龜蒙唱和詩集，弘治蘇州刻本為嘉靖蘇式刻本之先聲。', sources: ['#2033 (Syzygy)'], credit: 'Syzygy', editions: [
      { edition: '明弘治十五年（1502）吳江縣知縣劉澤刻本（國圖17182）', year: '1502', holder: NLC, href: commons('NLC892-411999029156-15758 松陵集 第1冊.pdf'), volumes: '5冊', pageCount: 231, credit: 'Syzygy', brief: '弘治蘇州刊本代表，嘉靖蘇式刻本之先聲。', sources: ['#2033 (Syzygy)', '中國國家圖書館著錄（善本書號17182，Wikimedia Commons）：劉濟民，明弘治15年[1502]，刻本'], status: 'planned' }] },
    { title: '漢魏六朝一百三家集', by: '張溥', volumes: '118卷', credit: 'Syzygy', sources: ['#2403 (Syzygy, 2026-12-15)'], desc: '明張溥輯，彙編漢魏六朝文人別集一百零三家，為中古文獻字形大宗。', editions: [
      { edition: '清乾隆間寫文瀾閣四庫全書本（卷40）', year: '1736/1795', holder: NDL, href: commons('NDL2545999 文瀾閣四庫全書零本 集部 漢魏六朝一百三家集卷40.pdf'), credit: 'Syzygy', sources: ['#2403 (Syzygy, 2026-12-15)'], status: 'planned' }] },
    { title: '文選', by: '蕭統編', volumes: '60卷', credit: '千千结', sources: ['#2879 (千千结, 2026-12-20)'], desc: '南朝梁蕭統編，六十卷，現存最早詩文總集，收先秦至齊梁詩賦文章，按體分類。', editions: [
      { edition: '敦煌寫本 P.2493（陸士衡演連珠）', holder: BNF, href: cave17('FRA.BNF.Pel@2493'), credit: 'Syzygy', brief: '與《金剛般若經旨讚》同卷。', sources: ['#3528 (Syzygy, 2026-12-20)'], status: 'planned' },
      { edition: '敦煌寫本 P.2525（卷第廿五）', holder: BNF, href: cave17('FRA.BNF.Pel@2525'), credit: 'Syzygy', sources: ['#3528 (Syzygy, 2026-12-20)'], status: 'planned' },
      { edition: '敦煌寫本 P.2527（答客難、解嘲）', holder: BNF, href: cave17('FRA.BNF.Pel@2527'), credit: 'Syzygy', sources: ['#3528 (Syzygy, 2026-12-20)', '饒宗頤編《敦煌吐魯番本文選》（中華書局，2000）'], status: 'planned' },
      { edition: '敦煌寫本 P.2528（卷第二，西京賦，李善注）', year: '681', holder: BNF, href: cave17('FRA.BNF.Pel@2528'), credit: 'Syzygy', brief: '卷末題「永隆年二月十九日弘濟寺寫」，學者定為永隆二年（681）。', sources: ['#3528 (Syzygy, 2026-12-20)'], status: 'planned' },
      { edition: '敦煌寫本 P.2542（王文憲集序）', holder: BNF, href: cave17('FRA.BNF.Pel@2542'), credit: 'Syzygy', sources: ['#3528 (Syzygy, 2026-12-20)'], status: 'planned' },
      { edition: '敦煌寫本 P.2543（王元長三月三日曲水詩序、王文憲集序）', holder: BNF, href: cave17('FRA.BNF.Pel@2543'), credit: 'Syzygy', sources: ['#3528 (Syzygy, 2026-12-20)'], status: 'planned' },
      { edition: '敦煌寫本 P.2554（短歌行、會吟行、樂府八首）', holder: BNF, href: cave17('FRA.BNF.Pel@2554'), credit: 'Syzygy', sources: ['#3528 (Syzygy, 2026-12-20)', '饒宗頤編《敦煌吐魯番本文選》（中華書局，2000）'], status: 'planned' },
      { edition: '敦煌寫本 P.2645（李蕭遠運命論）', holder: BNF, href: cave17('FRA.BNF.Pel@2645'), credit: 'Syzygy', sources: ['#3528 (Syzygy, 2026-12-20)'], status: 'planned' },
      { edition: '敦煌寫本 P.2658（殘卷）', holder: BNF, href: cave17('FRA.BNF.Pel@2658'), credit: 'Syzygy', sources: ['#3528 (Syzygy, 2026-12-20)'], status: 'planned' },
      { edition: '敦煌寫本 P.2707（王元長三月三日曲水詩序）', holder: BNF, href: cave17('FRA.BNF.Pel@2707'), credit: 'Syzygy', sources: ['#3528 (Syzygy, 2026-12-20)'], status: 'planned' },
      { edition: '敦煌寫本 P.3345（卷第廿九）', holder: BNF, href: cave17('FRA.BNF.Pel@3345'), credit: 'Syzygy', sources: ['#3528 (Syzygy, 2026-12-20)'], status: 'planned' },
      { edition: '敦煌寫本 P.3480（詩文集，存登樓賦）', holder: BNF, href: cave17('FRA.BNF.Pel@3480'), credit: 'Syzygy', sources: ['#3528 (Syzygy, 2026-12-20)'], status: 'planned' },
      { edition: '敦煌寫本 P.3778（陽給事誄、陶徵士誄篇題）', holder: BNF, href: cave17('FRA.BNF.Pel@3778'), credit: 'Syzygy', sources: ['#3528 (Syzygy, 2026-12-20)'], status: 'planned' },
      { edition: '敦煌寫本 P.4884（顏延年、王元長三月三日曲水詩序）', holder: BNF, href: cave17('FRA.BNF.Pel@4884'), credit: 'Syzygy', sources: ['#3528 (Syzygy, 2026-12-20)', '饒宗頤編《敦煌吐魯番本文選》（中華書局，2000）'], status: 'planned' },
      { edition: '敦煌寫本 P.4900（尚書序）', holder: BNF, href: cave17('FRA.BNF.Pel@4900.1'), credit: 'Syzygy', sources: ['#3528 (Syzygy, 2026-12-20)', '饒宗頤編《敦煌吐魯番本文選》（中華書局，2000）'], status: 'planned' },
      { edition: '敦煌寫本 P.5036（陸佐公石闕銘并序）', holder: BNF, href: cave17('FRA.BNF.Pel@5036'), credit: 'Syzygy', sources: ['#3528 (Syzygy, 2026-12-20)'], status: 'planned' },
      { edition: '敦煌寫本 敦研356（運命論）', holder: '敦煌研究院', href: cave17('CHN.DHA.Dy@356'), credit: 'Syzygy', sources: ['#3528 (Syzygy, 2026-12-20)'], status: 'planned' },
      { edition: '敦煌寫本 S.3663（嘯賦）', holder: BL, credit: 'Syzygy', sources: ['#3528 (Syzygy, 2026-12-20)', '饒宗頤編《敦煌吐魯番本文選》（中華書局，2000）'], status: 'planned' },
      { edition: '敦煌寫本 S.5550（晉紀總論）', holder: BL, credit: 'Syzygy', sources: ['#3528 (Syzygy, 2026-12-20)', '饒宗頤編《敦煌吐魯番本文選》（中華書局，2000）'], status: 'planned' },
      { edition: '敦煌寫本 S.6150（答臨淄侯牋）', holder: BL, credit: 'Syzygy', sources: ['#3528 (Syzygy, 2026-12-20)', '饒宗頤編《敦煌吐魯番本文選》（中華書局，2000）'], status: 'planned' },
      { edition: '敦煌寫本 S.9504（恨賦）', holder: BL, credit: 'Syzygy', sources: ['#3528 (Syzygy, 2026-12-20)', '饒宗頤編《敦煌吐魯番本文選》（中華書局，2000）'], status: 'planned' },
      { edition: '敦煌寫本 S.10179（吳趨行、塘上行）', holder: BL, credit: 'Syzygy', sources: ['#3528 (Syzygy, 2026-12-20)', '饒宗頤編《敦煌吐魯番本文選》（中華書局，2000）'], status: 'planned' },
      { edition: '敦煌寫本 L.1452（補亡詩、述祖德詩、諷諫詩、勵志詩）', holder: IOM, credit: 'Syzygy', sources: ['#3528 (Syzygy, 2026-12-20)', '饒宗頤編《敦煌吐魯番本文選》（中華書局，2000）'], status: 'planned' },
      { edition: '敦煌寫本 L.1502（吳都賦）', holder: IOM, credit: 'Syzygy', sources: ['#3528 (Syzygy, 2026-12-20)', '饒宗頤編《敦煌吐魯番本文選》（中華書局，2000）'], status: 'planned' },
      { edition: '敦煌寫本 Дх.1551（七命）', holder: IOM, credit: 'Syzygy', sources: ['#3528 (Syzygy, 2026-12-20)', '饒宗頤編《敦煌吐魯番本文選》（中華書局，2000）'], status: 'planned' },
      { edition: '北宋天聖明道間刻遞修本（天聖七年〔1029〕板成，李善注，殘本合著錄）', year: '1029', holder: '中國國家圖書館・國立故宮博物院', credit: 'Syzygy', brief: '現存最早李善單注刻本，版心無魚尾、避宋諱至真宗；國圖藏周叔弢舊藏存24卷，臺北故宮藏平圖018205–018208、006905–006906合存13卷，待補公開掃描。', sources: ['#2960 (Syzygy, 2026-12-20)'], status: 'planned' },
      { edition: '明萬曆二年（1574）崔孔昕新都刊本（六臣註文選六十卷，六十冊）', year: '1574', holder: NCL, href: commons('NCL-13556 01 六臣註文選.pdf'), aliases: [...Array.from({ length: 20 }, (_, i) => commons(`NCL-13556 ${String(i + 2).padStart(2, '0')} 六臣註文選.pdf`))], volumes: '60冊', pageCount: 2979, brief: '掃描分21個PDF。', status: 'planned' },
      { edition: '明萬曆六年（1578）徐成位重修本（六臣註文選六十卷，三十冊）', year: '1578', holder: HYL, href: commons('Harvard drs 48353716 六臣註文選 v.1目录见seq.24-60.pdf'), aliases: [...Array.from({ length: 29 }, (_, i) => commons(`Harvard drs 48353716 六臣註文選 v.${i + 2}.pdf`))], volumes: '30冊', pageCount: 3104, status: 'planned' },
      { edition: '《四部叢刊》影印本（六臣注文選六十卷，三十冊）', year: '960/1279', holder: NLC, href: commons('NLC016-HWRB201836298-3004 六臣注文選 六十卷 第1冊.pdf'), aliases: [commons('NLC016-HWRB201836298-3018 六臣注文選 六十卷 第2冊.pdf'), commons('NLC016-HWRB201836298-3007 六臣注文選 六十卷 第3冊.pdf'), commons('NLC016-HWRB201836298-2995 六臣注文選 六十卷 第4冊.pdf'), commons('NLC016-HWRB201836298-2999 六臣注文選 六十卷 第5冊.pdf'), commons('NLC016-HWRB201836298-3009 六臣注文選 六十卷 第6冊.pdf'), commons('NLC016-HWRB201836298-3022 六臣注文選 六十卷 第7冊.pdf'), commons('NLC016-HWRB201836298-2997 六臣注文選 六十卷 第8冊.pdf'), commons('NLC016-HWRB201836298-3013 六臣注文選 六十卷 第9冊.pdf'), commons('NLC016-HWRB201836298-3008 六臣注文選 六十卷 第10冊.pdf'), commons('NLC016-HWRB201836298-3019 六臣注文選 六十卷 第11冊.pdf'), commons('NLC016-HWRB201836298-3006 六臣注文選 六十卷 第12冊.pdf'), commons('NLC016-HWRB201836298-3017 六臣注文選 六十卷 第13冊.pdf'), commons('NLC016-HWRB201836298-3021 六臣注文選 六十卷 第14冊.pdf'), commons('NLC016-HWRB201836298-3024 六臣注文選 六十卷 第15冊.pdf'), commons('NLC016-HWRB201836298-3012 六臣注文選 六十卷 第16冊.pdf'), commons('NLC016-HWRB201836298-3003 六臣注文選 六十卷 第17冊.pdf'), commons('NLC016-HWRB201836298-3005 六臣注文選 六十卷 第18冊.pdf'), commons('NLC016-HWRB201836298-3002 六臣注文選 六十卷 第19冊.pdf'), commons('NLC016-HWRB201836298-3010 六臣注文選 六十卷 第20冊.pdf'), commons('NLC016-HWRB201836298-3023 六臣注文選 六十卷 第21冊.pdf'), commons('NLC016-HWRB201836298-2996 六臣注文選 六十卷 第22冊.pdf'), commons('NLC016-HWRB201836298-3001 六臣注文選 六十卷 第23冊.pdf'), commons('NLC016-HWRB201836298-3000 六臣注文選 六十卷 第24冊.pdf'), commons('NLC016-HWRB201836298-3016 六臣注文選 六十卷 第25冊.pdf'), commons('NLC016-HWRB201836298-3020 六臣注文選 六十卷 第26冊.pdf'), commons('NLC016-HWRB201836298-3015 六臣注文選 六十卷 第27冊.pdf'), commons('NLC016-HWRB201836298-3011 六臣注文選 六十卷 第28冊.pdf'), commons('NLC016-HWRB201836298-2998 六臣注文選 六十卷 第29冊.pdf'), commons('NLC016-HWRB201836298-3014 六臣注文選 六十卷 第30冊.pdf')], volumes: '30冊', pageCount: 2409, brief: '日本永青文庫捐贈本。', sources: ['牌記（掃描第4頁）: 上海涵芬樓藏宋刊本'], status: 'planned' },
      { edition: '民國二十五年（1936）上海中華書局本（文選李善注六十卷，附考異十卷）', year: '1936', holder: NCL, href: commons('NCL-9900010424 文選李善注 六十卷, 附考異十卷 v.1.pdf'), aliases: [...Array.from({ length: 21 }, (_, i) => commons(`NCL-${9900010425 + i} 文選李善注 六十卷, 附考異十卷 v.${i + 2}.pdf`))], volumes: '22冊', pageCount: 2856, brief: '胡克家撰考異。', status: 'planned' }] },
    { title: '文選音', credit: 'Syzygy', desc: '摘《文選》字詞注音之書，敦煌寫本僅存殘卷。', sources: ['#3528 (Syzygy, 2026-12-20)'], editions: [
      { edition: '敦煌寫本 P.2833', holder: BNF, href: cave17('FRA.BNF.Pel@2833'), credit: 'Syzygy', sources: ['#3528 (Syzygy, 2026-12-20)'], status: 'planned' }] },
    { title: '楚辭章句', by: '王逸注', volumes: '17卷', credit: 'Syzygy', desc: '東漢王逸為《楚辭》作注，為現存最早之《楚辭》全注本。', editions: [
      { edition: '明刻本（1465–1620，吳門白玉堂梓，扉頁題《楚辭朱註》，4冊，T 5240 1133）', year: '1465/1620', holder: HYL, href: harvard(13696146), source: 'ancientdoc-chuci:chuci-zhuzhu', volumes: '4冊', brief: 'ByteDance/AncientDoc 著錄作「楚辭朱註」，扉頁題「楚辭朱註，合訂七十二家評林，吳門白玉堂梓」，附明正德戊寅（1518）王鏊序。', sources: ['#3620 (Syzygy, 2026-12-30)', 'Harvard Library HOLLIS 990077790690203941 (https://id.lib.harvard.edu/alma/990077790690203941/catalog)'], status: 'published' },
      { edition: '清乾隆間寫文津閣四庫全書本（卷一至二）', year: '1736/1795', holder: NLC, href: commons('WDL3020-4 楚辞章句卷一至二 清乾隆間寫文津閣四庫全書本.pdf'), credit: 'Syzygy', status: 'planned' }] },
    { title: '楚辭集註', by: '朱熹撰', volumes: '8卷', credit: 'mkpoli', desc: '南宋朱熹據王逸、洪興祖舊注刪定重注之《楚辭》注本。', editions: [
      { edition: '明刻本（1465–1620，張肇林校讐，2冊，朱筆句讀，T 5240 2943）', year: '1465/1620', holder: HYL, href: harvard(13610983), source: 'ancientdoc-chuci:chuci-jizhu', volumes: '2冊', sources: ['#3620 (Syzygy, 2026-12-30)', 'Harvard Library HOLLIS 990077794380203941 (https://id.lib.harvard.edu/alma/990077794380203941/catalog)'], status: 'published' }] },
    { title: '楚辭新註', by: '屈復評註', volumes: '8卷', credit: 'mkpoli', desc: '清蒲城屈復評註《楚辭》，參酌王逸、洪興祖、朱熹、林西仲諸家之說。', editions: [
      { edition: '清乾隆三年（1738）居易堂刻本（4冊，T 5240 7724）', year: '1738', holder: HYL, href: harvard(13694276), source: 'ancientdoc-chuci:chuci-xinzhu', volumes: '4冊', sources: ['#3620 (Syzygy, 2026-12-30)', 'Harvard Library HOLLIS 990080703310203941 (https://id.lib.harvard.edu/alma/990080703310203941/catalog)'], status: 'published' }] },
    { title: 'AncientDoc 集部・總集類（刻本）', volumes: '10種', desc: '《唐詩紀事》《古樂府》《河嶽英靈集》《真文忠公續文章正宗》等詩文總集明清刻本。', credit: 'mkpoli', editions: [
      { edition: 'AncientDoc 刻本（10種）', holder: 'ByteDance AncientDoc', source: 'ancientdoc-zongji', status: 'published' }] },
  ] },
  { key: 'criticism', works: [
    { title: '觀林詩話', by: '吳聿', volumes: '1卷', credit: '千千结', sources: ['#2462 (千千结, 2026-12-15)'], desc: '宋吳聿撰詩話，一卷，評品唐宋詩句用字與聲律。', editions: [
      { edition: '清乾隆間寫文淵閣四庫全書本（《影印文淵閣四庫全書》第1480冊）', year: '1736/1795', holder: '', href: commons('文淵閣四庫全書 1480冊.djvu'), pageCount: 823, credit: '千千结', brief: '集部詩文評類，整冊掃描。', sources: ['#3042 (千千结, 2026-12-20)'], status: 'planned' }] },
    { title: '隨園詩話', by: '袁枚', volumes: '16卷（補遺10卷）', credit: '千千结', sources: ['#2462 (千千结, 2026-12-15)'], desc: '清袁枚撰詩話，正編十六卷附補遺十卷，倡性靈說，廣錄清代詩壇掌故。', editions: [
      { edition: '清乾隆五十七年（1792）刊本（十冊，請求番号363-0152）', year: '1792', holder: NAJ, href: commons('NAJDA-363-0152 随園詩話 巻1-2.pdf'), aliases: [commons('NAJDA-363-0152 随園詩話 巻3-4.pdf'), commons('NAJDA-363-0152 随園詩話 巻5-6.pdf'), commons('NAJDA-363-0152 随園詩話 巻7-8.pdf'), commons('NAJDA-363-0152 随園詩話 巻9.pdf'), commons('NAJDA-363-0152 随園詩話 巻10-11.pdf'), commons('NAJDA-363-0152 随園詩話 巻12-13.pdf'), commons('NAJDA-363-0152 随園詩話 巻14-15.pdf'), commons('NAJDA-363-0152 随園詩話 補遺巻1-2.pdf'), commons('NAJDA-363-0152 随園詩話 補遺巻3-4.pdf')], volumes: '10冊', pageCount: 642, credit: '千千结', brief: '林家大學頭舊藏；附補遺卷一至四。', sources: ['#3042 (千千结, 2026-12-20)'], status: 'planned' }] },
    { title: '唐詩紀事', by: '計有功', volumes: '81卷', credit: '千千结', sources: ['#2865 (千千结, 2026-12-19)'], desc: '南宋計有功撰，八十一卷，錄唐代詩人詩作及本事。', editions: [
      { edition: '明嘉靖清平山堂洪楩校訂刊本（十二冊，請求番号363-0103）', year: '1522/1566', holder: NAJ, href: commons('NAJDA-363-0103 唐詩紀事 序・目録・巻1-4.pdf'), aliases: [commons('NAJDA-363-0103 唐詩紀事 巻5-10.pdf'), commons('NAJDA-363-0103 唐詩紀事 巻11-17.pdf'), commons('NAJDA-363-0103 唐詩紀事 巻18-23.pdf'), commons('NAJDA-363-0103 唐詩紀事 巻24-29.pdf'), commons('NAJDA-363-0103 唐詩紀事 巻30-35.pdf'), commons('NAJDA-363-0103 唐詩紀事 巻36-42.pdf'), commons('NAJDA-363-0103 唐詩紀事 巻43-48.pdf'), commons('NAJDA-363-0103 唐詩紀事 巻49-55.pdf'), commons('NAJDA-363-0103 唐詩紀事 巻56-62.pdf'), commons('NAJDA-363-0103 唐詩紀事 巻63-69.pdf'), commons('NAJDA-363-0103 唐詩紀事 巻70-81.pdf')], volumes: '12冊', pageCount: 1289, status: 'planned' }] },
    { title: '漁洋詩話', by: '王士禛', volumes: '3卷', credit: '千千结', sources: ['#2865 (千千结, 2026-12-19)'], desc: '清王士禛撰，三卷，論詩主神韻說，記詩壇掌故與評騭。', editions: [
      { edition: '清乾隆間寫文淵閣四庫全書本（《影印文淵閣四庫全書》第1483冊）', year: '1736/1795', holder: '', href: commons('文淵閣四庫全書 1483冊.djvu'), pageCount: 933, brief: '集部詩文評類，與《歷代詩話》等同冊。', status: 'planned' }] },
    { title: '滄浪詩話', by: '嚴羽', volumes: '1卷（附《滄浪吟》1卷）', credit: '千千结', sources: ['#3210 (千千结, 2026-12-23)'], desc: '南宋嚴羽撰詩話，一卷，以禪喻詩並倡「妙悟」「興趣」說，為宋代影響最深遠之詩論專著。', editions: [
      { edition: '閩杉易一石軒刊後印本（一卷附《滄浪吟》一卷，二冊）', year: '1654?', holder: HYL, href: harvard(11691885), iiif: 'https://nrs.lib.harvard.edu/URN-3:FHCL:11691885:MANIFEST:2', aliases: ['https://iiif.lib.harvard.edu/manifests/drs:47750194', 'https://iiif.lib.harvard.edu/manifests/view/drs:47750194', commons('Harvard drs 47750194 滄浪詩話 v.1滄浪詩話目录见seq.16.pdf'), commons('Harvard drs 47750194 滄浪詩話 v.2滄浪吟目录见seq.73.pdf')], links: [{ label: '冊1（滄浪詩話）', href: commons('Harvard drs 47750194 滄浪詩話 v.1滄浪詩話目录见seq.16.pdf') }, { label: '冊2（滄浪吟）', href: commons('Harvard drs 47750194 滄浪詩話 v.2滄浪吟目录见seq.73.pdf') }], volumes: '2冊', pageCount: 136, credit: '千千结', brief: '約1654年刊後印本，卷首有周亮工等編訂；DRS 47750194。', sources: ['#3210 (千千结, 2026-12-23)'], status: 'planned' }] },
    { title: '原詩', by: '葉燮', volumes: '4卷', credit: '千千结', sources: ['#3210 (千千结, 2026-12-23)'], desc: '清康熙間葉燮撰詩論專著，四卷，分內外篇系統論述詩歌流變與「理、事、情」及「才、膽、識、力」。', editions: [
      { edition: '清康熙二棄草堂刻本《己畦集》所附《原詩》（四卷，善本書號01896）', year: '1662/1722', holder: NLC, href: 'http://read.nlc.cn/allSearch/searchDetail?searchType=all&showType=1&indexName=data_892&fid=411999004456', aliases: [commons('NLC892-411999004456-104684 已畦集 第1冊.pdf'), commons('NLC892-411999004456-104685 已畦集 第2冊.pdf'), commons('NLC892-411999004456-104728 已畦集 第3冊.pdf'), commons('NLC892-411999004456-104775 已畦集 第4冊.pdf')], links: [{ label: '冊1', href: commons('NLC892-411999004456-104684 已畦集 第1冊.pdf') }, { label: '冊2', href: commons('NLC892-411999004456-104685 已畦集 第2冊.pdf') }, { label: '冊3', href: commons('NLC892-411999004456-104728 已畦集 第3冊.pdf') }, { label: '冊4', href: commons('NLC892-411999004456-104775 已畦集 第4冊.pdf') }], volumes: '4冊', credit: '千千结', brief: '《己畦集》存第1至21卷，《原詩》四卷全；另見北京大學CADAL掃描本及《續修四庫全書》第1698冊。', sources: ['#3210 (千千结, 2026-12-23)'], status: 'planned' }] },
    { title: 'AncientDoc 集部・詩文評類（哈佛藏刻本）', volumes: '20冊', desc: '哈佛燕京圖書館藏《文心雕龍》《六一詩話》《唐詩品彙》《隨園詩話》《增修詩話總龜》等詩文評明清刻本。', credit: 'mkpoli', editions: [
      { edition: 'AncientDoc 哈佛藏刻本（20冊）', holder: HYL, source: 'ancientdoc-shiwenping', status: 'published' }] },
  ] },
  { key: 'miscellanies', works: [
    { title: '永樂大典', by: '解縉、姚廣孝等奉敕纂', volumes: '原22,877卷（殘存數百卷）', desc: '明永樂間敕纂大型類書，按《洪武正韻》韻目編排，今存嘉靖重錄本殘卷，呈現明代宮廷館閣正楷手寫字形。', credit: 'Syzygy', sources: ['#3163 (Syzygy, 2026-12-15)'], editions: [
      { edition: '明嘉靖重錄本彩色掃描（各館原色掃描彙編）', year: '1522/1566', holder: '', href: commons('永樂大典 00489-00490.pdf'), links: [{ label: '原色掃描分類', href: 'https://commons.wikimedia.org/wiki/Category:Yongle_Encyclopedia_(original_scans)' }], credit: 'Syzygy', brief: '收錄國圖、臺圖、哈佛等館藏《永樂大典》高清彩色原件掃描諸冊。', sources: ['#3163 (Syzygy, 2026-12-15)'], status: 'planned' }] },
    { title: '方氏墨譜', by: '方于魯', volumes: '6卷', desc: '明萬曆間徽州方于魯編刻之墨譜名著，收錄墨模圖式與篆隸楷題識，為明代徽派版刻代表。', credit: '宇宙微光', sources: ['#3163 (宇宙微光, 2026-12-19)'], editions: [
      { edition: '明萬曆刊本（六卷）', year: '1573/1620', holder: NDL, href: ndl(2592385), iiif: ndlIiif(2592385), credit: '宇宙微光', sources: ['#3163 (宇宙微光, 2026-12-19)'], status: 'planned' },
      { edition: 'CADAL掃描本（五冊）', year: '1589?', holder: '', href: commons('CADAL02055880 方氏墨譜（一）.djvu'), aliases: [commons('CADAL02055881 方氏墨譜（二）.djvu'), commons('CADAL02055882 方氏墨譜（三）.djvu'), commons('CADAL02055883 方氏墨譜（四）.djvu'), commons('CADAL02055884 方氏墨譜（五）.djvu')], volumes: '5冊', pageCount: 633, credit: '宇宙微光', sources: ['#3163 (宇宙微光, 2026-12-19)', '王穉登序（掃描第34頁）: 萬曆己丑二月初五日'], status: 'planned' }] },
    { title: '神奇秘譜', by: '朱權', volumes: '3卷', desc: '明朱權編纂之現存最早古琴專譜，分《太古神品》《霞外神品》，以減字譜保存大量唐宋古曲。', credit: '宇宙微光', sources: ['#zh (宇宙微光, 2026-12-21)'], editions: [
      { edition: '明刻本（三冊，十行本）', year: '1368/1644', holder: NLC, href: commons('NLC892-1274-206126 臞仙神奇秘譜 第1冊.pdf'), links: [{ label: '冊1', href: commons('NLC892-1274-206126 臞仙神奇秘譜 第1冊.pdf') }, { label: '冊2', href: commons('NLC892-1274-206127 臞仙神奇秘譜 第2冊.pdf') }, { label: '冊3', href: commons('NLC892-1274-206157 臞仙神奇秘譜 第3冊.pdf') }], aliases: [commons('NLC892-1274-206127 臞仙神奇秘譜 第2冊.pdf'), commons('NLC892-1274-206157 臞仙神奇秘譜 第3冊.pdf')], volumes: '3冊', credit: '宇宙微光', brief: '平館藏書，縮微品CBM2162；書中含大量古琴減字譜，暫緩切字待減字譜技術適配。', sources: ['#zh (宇宙微光, 2026-12-21)'], status: 'planned' }] },
    { title: '太平廣記', by: '李昉等', volumes: '500卷（目錄10卷）', desc: '北宋太平興國年間敕修類書體小說總集，分九十二大類，保存大量漢至宋初筆記與傳奇文獻。', credit: '千千结', sources: ['#3097 (千千结, 2026-12-21)'], editions: [] },
    { title: '御定駢字類編', by: '張廷玉等', volumes: '240卷', desc: '清康熙敕撰分類辭書，以二字詞頭按部編排，廣引經史子集書證。', credit: '千千结', sources: ['#2234 (千千结)'], editions: [
      { edition: '四庫全書本', holder: '', totalVolumes: 240, status: 'planned' }] },
    { title: '雅余', volumes: '8卷', desc: '明萬曆間滋蘭館刊行之雜記文集，保留明代書坊刻工字體特徵。', credit: '宇宙微光', editions: [
      { edition: '明萬曆二十五年（1597）滋蘭館刊本（八卷）', year: '1597', holder: NAJ, href: naj(1078963), source: 'yayu-zilanguan', status: 'published' }] },
    { title: '龍筋鳳髓判', by: '張鷟', volumes: '4卷', desc: '唐張鷟撰駢文判詞集，弘治蘇州刻本為嘉靖蘇式刻本之先聲。', sources: ['#2033 (Syzygy)'], credit: 'Syzygy', editions: [
      { edition: '明弘治十七年（1504）沈津刻本（國圖06913）', year: '1504', holder: NLC, credit: 'Syzygy', brief: '弘治蘇州刊本代表，嘉靖蘇式刻本之先聲。', sources: ['#2033 (Syzygy)'], status: 'planned' }] },
    { title: '賈誼新書', by: '賈誼', volumes: '10卷', desc: '西漢賈誼政論著作，弘治蘇州沈頡刻本為嘉靖蘇式刻本之先聲。', sources: ['#2033 (Syzygy)'], credit: 'Syzygy', editions: [
      { edition: '明弘治十八年（1505）沈頡刻本', year: '1505', holder: '上海圖書館', href: commons('Shanghai 賈誼新書十卷.pdf'), pageCount: 134, credit: 'Syzygy', brief: '弘治蘇州刊本代表，嘉靖蘇式刻本之先聲。', sources: ['#2033 (Syzygy)', '目錄後沈頡誌（掃描第4頁）：弘治乙丑'], status: 'planned' }] },
    { title: '新序', by: '劉向', volumes: '10卷', credit: '千千结', sources: ['#2865 (千千结, 2026-12-19)'], desc: '西漢劉向編，十卷，採列國至秦漢史事與傳說以明義理。', editions: [
      { edition: '宋刻本（十卷，五冊）', year: '960/1279', holder: NLC, href: commons('NLC892-412004000703-405427 新序 十卷 宋刻本 第1冊.pdf'), aliases: [commons('NLC892-412004000703-405425 新序 十卷 宋刻本 第2冊.pdf'), commons('NLC892-412004000703-405424 新序 十卷 宋刻本 第3冊.pdf'), commons('NLC892-412004000703-405428 新序 十卷 宋刻本 第4冊.pdf'), commons('NLC892-412004000703-405426 新序 十卷 宋刻本 第5冊.pdf')], volumes: '5冊', pageCount: 131, brief: '十一行二十字，白口，左右雙邊，單魚尾。', status: 'planned' }] },
    { title: '說苑', by: '劉向', volumes: '20卷', credit: '千千结', sources: ['#2879 (千千结, 2026-12-20)'], desc: '西漢劉向編，二十卷，分君道、臣術、立節等二十篇，採先秦至漢軼事格言按類編次。', editions: [
      { edition: '明刻本（一包，善2142）', year: '1368/1644', holder: '天一閣博物院', href: commons('Tianyige-330000-1705-0007248 劉向說苑二十卷 漢劉向撰 明刻本.pdf'), pageCount: 256, brief: '天一閣原藏。', status: 'planned' },
      { edition: '明刻本（八冊，馮善1336）', year: '1368/1644', holder: '天一閣博物院', href: commons('Tianyige-330000-1705-0004174 劉向說苑二十卷 漢劉向撰 明刻本.pdf'), volumes: '8冊', pageCount: 366, brief: '馮貞群舊藏。', status: 'planned' },
      { edition: '明刻本（四冊，善2144）', year: '1368/1644', holder: '天一閣博物院', href: commons('Tianyige-330000-1705-0004571 劉向說苑二十卷 劉向 漢劉向撰 明刻本.pdf'), volumes: '4冊', pageCount: 289, brief: '朱鼎煦舊藏。', status: 'planned' },
      { edition: '《叢書集成初編》本（三冊）', holder: '', href: commons('叢書集成初編0526 說苑（一）.djvu'), aliases: [commons('叢書集成初編0527 說苑（二）.djvu'), commons('叢書集成初編0528 說苑（三）.djvu')], volumes: '3冊', pageCount: 222, status: 'planned' }] },
    { title: '邇言', by: '劉炎', volumes: '12卷', credit: '千千结', sources: ['#2879 (千千结, 2026-12-20)'], desc: '南宋劉炎撰，十二卷，分性、存心、立志、踐行等十二章，修身治世語錄。', editions: [
      { edition: '《四庫全書》本（十二卷）', year: '1777', holder: '', href: commons('CADAL06051809 邇言·卷一~卷十二.djvu'), pageCount: 173, brief: '四庫全書子部儒家類。', sources: ['書前提要（掃描第7頁）: 乾隆四十二年九月恭校上'], status: 'planned' }] },
    { title: '孝順事實', by: '明太宗朱棣', volumes: '10卷', desc: '明永樂間敕撰勸孝之書，內府刊本為明代京式本代表。', sources: ['#2034 (Syzygy)'], credit: 'Syzygy', editions: [
      { edition: '明永樂十八年（1420）內府刊本（十卷）', year: '1420', holder: NCL, href: commons('NCL-05562 孝順事實.pdf'), volumes: '10冊', pageCount: 277, credit: 'Syzygy', brief: '明代京式本（內府刊本）代表樣本。', sources: ['#2034 (Syzygy)', '國家圖書館著錄（NCL-05562，Wikimedia Commons）：明永樂十八年(1420)內府刊本，索書號301 05562'], status: 'planned' }] },
    { title: '六藝之一錄', by: '倪濤', volumes: '406卷（續編14卷）', desc: '清康熙間倪濤輯錄歷代文字、音韻、書學典籍之大型彙編（《四庫總目》子部藝術類），保存多部明代小學文獻。', sources: ['#2056 (Syzygy)', '#2402 (Syzygy, 2026-12-15)', '#2442 (Syzygy, 2026-12-15)'], credit: 'Syzygy', editions: [
      { edition: '清乾隆間寫文淵閣四庫全書本（四庫全書珍本初集影印，180冊）', year: '1736/1795', holder: '', href: commons('SSID-12326985 六藝之一錄 1.pdf'), volumes: '180冊', credit: 'Syzygy', brief: '民國二十三年上海商務印書館《四庫全書珍本初集》影印本，分冊SSID-12326985至12327164共180冊。', sources: ['#2402 (Syzygy, 2026-12-15)'], status: 'planned' },
      { edition: '清抄本', year: '1644/1911', holder: '上海圖書館', href: commons('Shanghai_六藝之一錄四百六卷續編十四卷.pdf'), pageCount: 85, credit: 'Syzygy', brief: '四百六卷續編十四卷，索書號GJ2305437。', sources: ['#2442 (Syzygy, 2026-12-15)'], status: 'planned' }] },
    { title: '珞琭子賦注', credit: 'Syzygy', sources: ['#2403 (Syzygy, 2026-12-15)'], desc: '宋代星命術數注本，文瀾閣四庫寫本存錄清代館閣楷書樣本。', editions: [
      { edition: '清乾隆間寫文瀾閣四庫全書本（卷上）', year: '1736/1795', holder: NDL, href: commons('NDL2545997 文瀾閣四庫全書零本 子部 珞琭子賦注卷上.pdf'), credit: 'Syzygy', sources: ['#2403 (Syzygy, 2026-12-15)'], status: 'planned' }] },
    { title: '瑟譜', by: '熊朋來', volumes: '6卷', credit: 'Syzygy', sources: ['#2403 (Syzygy, 2026-12-15)'], desc: '元熊朋來撰，六卷，記古瑟制度與樂譜，文溯閣四庫寫本存錄館閣楷書樣本。', editions: [
      { edition: '清乾隆間寫文溯閣四庫全書本（六卷）', year: '1736/1795', holder: '九州大学附属図書館', href: commons('KUL202358674 瑟譜六卷 清乾隆間寫文溯閣四庫全書本.pdf'), credit: 'Syzygy', sources: ['#2403 (Syzygy, 2026-12-15)'], status: 'planned' }] },
    { title: '揚子法言', by: '揚雄', volumes: '10卷', credit: 'Syzygy', sources: ['#2403 (Syzygy, 2026-12-15)'], desc: '漢揚雄撰，十卷，仿《論語》體裁論學，文源閣四庫寫本存錄館閣楷書樣本。', editions: [
      { edition: '清乾隆間寫文源閣四庫全書本（十卷）', year: '1736/1795', holder: 'Russian State Library', href: commons('RSL01008469722 揚子法言十卷 清乾隆間寫文源閣四庫全書本.pdf'), credit: 'Syzygy', sources: ['#2403 (Syzygy, 2026-12-15)'], status: 'planned' }] },
    { title: '群芳譜', by: '王象晉', volumes: '30卷', credit: '千千结', sources: ['#2428 (千千结, 2026-12-15)'], desc: '明王象晉撰，三十卷，全稱《二如亭群芳譜》，分類記述草木花果名物。', editions: [] },
    { title: '廣群芳譜', by: '汪灝等', volumes: '100卷', credit: '千千结', sources: ['#2428 (千千结, 2026-12-15)'], desc: '清康熙間汪灝等奉敕增修，一百卷，全稱《佩文齋廣群芳譜》。', editions: [] },
    { title: '抱朴子', by: '葛洪', volumes: '內篇20卷、外篇50卷', credit: '千千结', sources: ['#2462 (千千结, 2026-12-15)'], desc: '東晉葛洪撰，分內外篇，內篇論神仙丹藥養生，外篇論政治得失與世俗是非。', editions: [
      { edition: '明嘉靖四十四年（1565）魯藩承訓書院刊本（內篇二十卷，外篇五十卷，NCL-09147）', year: '1565', holder: NCL, href: commons('NCL-09147 抱朴子.pdf'), pageCount: 573, credit: '千千结', sources: ['#2462 (千千结, 2026-12-15)'], status: 'planned' }] },
    { title: '博物志', by: '舊題張華', volumes: '10卷', credit: '千千结', sources: ['#2462 (千千结, 2026-12-15)'], desc: '舊題西晉張華撰，十卷，輯錄山川地理、異域奇物、草木鳥獸與方術雜說。', editions: [
      { edition: '明弘治十八年（1505）賀志同刊本（十卷，NCL-08563）', year: '1505', holder: NCL, href: commons('NCL-08563 博物志.pdf'), pageCount: 67, credit: '千千结', sources: ['#2462 (千千结, 2026-12-15)'], status: 'planned' }] },
    { title: '夢溪筆談', by: '沈括', volumes: '26卷（附補筆談、續筆談）', credit: '千千结', sources: ['#2462 (千千结, 2026-12-15)'], desc: '北宋沈括撰筆記體雜著，涵蓋典制、象數、曆法、工藝與醫藥名物。', editions: [
      { edition: '明覆刊宋乾道二年（1166）本（二十六卷，NCL-07266）', year: '1368/1644', holder: NCL, href: commons('NCL-07266 夢溪筆談.pdf'), pageCount: 324, credit: '千千结', sources: ['#2462 (千千结, 2026-12-15)'], status: 'planned' },
      { edition: '明崇禎四年（1631）嘉定馬元調刊本（二十六卷，補筆談三卷，續筆談一卷，NCL-07271）', year: '1631', holder: NCL, href: commons('NCL-07271 夢溪筆談.pdf'), pageCount: 431, credit: '千千结', sources: ['#2462 (千千结, 2026-12-15)'], status: 'planned' }] },
    { title: '物類相感志', by: '舊題蘇軾', volumes: '1卷', credit: '千千结', sources: ['#2865 (千千结, 2026-12-19)'], desc: '舊題宋蘇軾撰，一卷，雜記物類相感之事。', editions: [
      { edition: '明萬曆間（1573–1620）繡水沈氏尚白齋刊本（一卷，NCL-15308-0113）', year: '1573/1620', holder: NCL, href: commons('NCL-15308-0113 物類相感志.pdf'), pageCount: 42, brief: '子部雜家類；索書號 308 15308-0113。', status: 'planned' }] },
    { title: '北夢瑣言', by: '孫光憲', volumes: '20卷', credit: '千千结', sources: ['#2462 (千千结, 2026-12-15)'], desc: '五代孫光憲撰筆記，二十卷，記錄唐代與五代朝野軼聞掌故。', editions: [
      { edition: '明萬曆元年（1573）括蒼山人鈔本（二十卷，NCL-08286）', year: '1573', holder: NCL, href: commons('NCL-08286 北夢瑣言.pdf'), pageCount: 253, credit: '千千结', sources: ['#2462 (千千结, 2026-12-15)'], status: 'planned' },
      { edition: '清乾隆間德州盧氏刊雅雨堂叢書本（二十卷，NCL-08288）', year: '1736/1795', holder: NCL, href: commons('NCL-08288 北夢瑣言.pdf'), pageCount: 265, credit: '千千结', sources: ['#2462 (千千结, 2026-12-15)'], status: 'planned' }] },
    { title: '酉陽雜俎', by: '段成式', volumes: '前集20卷、續集10卷', desc: '唐段成式撰筆記，記仙佛鬼怪、動植物產與異聞雜事。', sources: ['#2802 (千千结, 2026-12-19)'], credit: '千千结', editions: [
      { edition: '明萬曆間新都汪士賢校刊本（二十卷，四冊，NCL-08569）', year: '1573/1620', holder: NCL, href: commons('NCL-08569 酉陽雜俎.pdf'), volumes: '4冊', pageCount: 255, credit: '千千结', status: 'planned' },
      { edition: '明末虞山毛氏汲古閣刊《津逮秘書》本（二十卷，續集存八卷，六冊，NCL-08570）', year: '1368/1644', holder: NCL, href: commons('NCL-08570 酉陽雜俎.pdf'), volumes: '6冊', pageCount: 427, credit: '千千结', brief: '缺續集卷九、卷十。', status: 'planned' },
      { edition: '四部叢刊初編景上海涵芬樓藏明刊本（四冊）', year: '1368/1644', holder: '', href: commons('Sibu Congkan0468-段成式-唐段少卿酉陽雜俎-4-1.djvu'), aliases: [commons('Sibu Congkan0469-段成式-唐段少卿酉陽雜俎-4-2.djvu'), commons('Sibu Congkan0470-段成式-唐段少卿酉陽雜俎-4-3.djvu'), commons('Sibu Congkan0471-段成式-唐段少卿酉陽雜俎-4-4.djvu')], volumes: '4冊', pageCount: 654, credit: '千千结', status: 'planned' }] },
    { title: '世說新語', by: '劉義慶編、劉孝標注', volumes: '3卷', credit: '千千结', sources: ['#2865 (千千结, 2026-12-19)'], desc: '南朝宋劉義慶編，梁劉孝標注，記東漢末至東晉士人言行逸事。', editions: [
      { edition: '明凌瀛初刻本（世說新語注，四冊，善本09962）', year: '1368/1644', holder: NLC, href: commons('NLC892-411999017548-40311 世說新語注 第1冊.pdf'), aliases: [commons('NLC892-411999017548-40312 世說新語注 第2冊.pdf'), commons('NLC892-411999017548-40313 世說新語注 第3冊.pdf'), commons('NLC892-411999017548-40364 世說新語注 第4冊.pdf')], volumes: '4冊', pageCount: 355, brief: '9行20字，小字雙行同，細黑口，左右雙邊。', status: 'planned' }] },
    { title: '唐語林', by: '王讜', volumes: '8卷', credit: '千千结', sources: ['#2879 (千千结, 2026-12-20)'], desc: '宋王讜編，八卷，仿《世說新語》分門輯錄唐代軼事、典章故實。', editions: [
      { edition: '明嘉靖二年（1523）齊之鸞刻本（二卷）', year: '1523', holder: '上海圖書館', href: commons('Shanghai 唐語林二卷.pdf'), pageCount: 174, status: 'planned' },
      { edition: '《墨海金壺》本（清嘉慶十三年至十六年張海鵬刻本，四冊）', year: '1808/1811', holder: NLC, href: commons('NLC892-412000005065-5556 墨海金壺 第144冊.pdf'), aliases: [commons('NLC892-412000005065-5534 墨海金壺 第145冊.pdf'), commons('NLC892-412000005065-5535 墨海金壺 第146冊.pdf'), commons('NLC892-412000005065-5536 墨海金壺 第147冊.pdf')], volumes: '4冊', pageCount: 285, brief: '11行23字，黑口，左右雙邊。', status: 'planned' }] },
    { title: '隋唐嘉話', by: '劉餗', volumes: '3卷', credit: '千千结', sources: ['#2879 (千千结, 2026-12-20)'], desc: '唐劉餗撰筆記，記南北朝至唐玄宗朝朝野軼聞、君臣言行與文人趣事。', editions: [
      { edition: '抄本（三卷）', holder: '上海圖書館', href: commons('Shanghai 隋唐嘉話三卷.pdf'), pageCount: 37, status: 'planned' },
      { edition: '明末刊本（一卷，索書號501 15325-0030）', year: '1368/1644', holder: NCL, href: commons('NCL-15325-0030 隋唐嘉話.pdf'), pageCount: 35, status: 'planned' }] },
    { title: '草木子', by: '葉子奇', volumes: '4卷', credit: '千千结', sources: ['#2462 (千千结, 2026-12-15)'], desc: '明初葉子奇撰筆記，四卷，雜記天文地理、草木蟲魚與元末明初史事。', editions: [
      { edition: '明正德十一年（1516）葉溥刊本（四卷，卷首、卷尾）', year: '1516', holder: '東京大學東洋文化研究所', href: commons('IOC.UTokyo-000239 草木子四卷正德十一年葉溥刊本 卷首.pdf'), aliases: [commons('IOC.UTokyo-000240 草木子四卷正德十一年葉溥刊本 卷一.pdf'), commons('IOC.UTokyo-000241 草木子四卷正德十一年葉溥刊本 卷二.pdf'), commons('IOC.UTokyo-000242 草木子四卷正德十一年葉溥刊本 卷三.pdf'), commons('IOC.UTokyo-000243 草木子四卷正德十一年葉溥刊本 卷四.pdf'), commons('IOC.UTokyo-000244 草木子四卷正德十一年葉溥刊本 卷尾.pdf')], pageCount: 153, credit: '千千结', sources: ['#2462 (千千结, 2026-12-15)'], status: 'planned' }] },
    { title: '吹劍錄', by: '俞文豹', volumes: '1卷（外集、續錄、三錄）', credit: '千千结', sources: ['#2462 (千千结, 2026-12-15)'], desc: '南宋俞文豹撰隨筆筆記，評論詩文史事與宋代名物風俗。', editions: [
      { edition: '明抄本（清許心扆、周叔弢跋）', year: '1368/1644', holder: NLC, href: commons('NLC892-411999014932-34758 吹劍錄.pdf'), pageCount: 56, credit: '千千结', sources: ['#2462 (千千结, 2026-12-15)'], status: 'planned' },
      { edition: '明藍格鈔本（NCL-07335）', year: '1368/1644', holder: NCL, href: commons('NCL-07335 吹劍錄.pdf'), pageCount: 41, credit: '千千结', sources: ['#2462 (千千结, 2026-12-15)'], status: 'planned' }] },
    { title: '十駕齋養新錄', by: '錢大昕', volumes: '20卷（餘錄3卷）', credit: '千千结', sources: ['#2866 (千千结, 2026-12-19)'], desc: '清錢大昕撰，二十卷附餘錄三卷，考證經史、小學、輿地與典制之札記。', editions: [
      { edition: '清嘉慶間刻本（二十卷，餘錄三卷）', year: '1796/1820', holder: NLC, href: commons('NLC892-312002012371-403206 十駕齋養新錄 二十卷，餘錄三卷 清嘉慶間刻本 第1冊.pdf'), aliases: [commons('NLC892-312002012371-403205 十駕齋養新錄 二十卷，餘錄三卷 清嘉慶間刻本 第2冊.pdf'), commons('NLC892-312002012371-403203 十駕齋養新錄 二十卷，餘錄三卷 清嘉慶間刻本 第3冊.pdf'), commons('NLC892-312002012371-403207 十駕齋養新錄 二十卷，餘錄三卷 清嘉慶間刻本 第4冊.pdf'), commons('NLC892-312002012371-403204 十駕齋養新錄 二十卷，餘錄三卷 清嘉慶間刻本 第5冊.pdf')], volumes: '5冊', pageCount: 592, brief: '10行23字，小字雙行同，白口，四周單邊，單魚尾。', status: 'planned' }] },
    { title: '老子', by: '河上公章句', volumes: '81章', desc: '道家經典，又名《道德經》，分道經、德經。', sources: ['#2812 (千千结, 2026-12-19)'], credit: '千千结', editions: [
      { edition: '《老子道德經》河上公章句（四部叢刊初編景常熟瞿氏鐵琴銅劍樓藏宋刊本，一冊）', year: '960/1279', holder: '', href: commons('Sibu Congkan0532-河上公-老子道德經-1-1.djvu'), volumes: '1冊', pageCount: 93, credit: '千千结', status: 'planned' }] },
    { title: '列子', by: '張湛注', volumes: '8卷', desc: '舊題列禦寇撰道家典籍，又稱《沖虛至德真經》；晉張湛注。', sources: ['#2812 (千千结, 2026-12-19)'], credit: '千千结', editions: [
      { edition: '《沖虛至德真經》張湛注（四部叢刊初編景常熟瞿氏鐵琴銅劍樓藏北宋刊本，一冊）', year: '960/1127', holder: '', href: commons('Sibu Congkan0533-張湛-沖虛至德真經-1-1.djvu'), volumes: '1冊', pageCount: 127, credit: '千千结', status: 'planned' }] },
    { title: '荀子', by: '荀況撰、楊倞注', volumes: '20卷', desc: '戰國荀況撰儒家典籍，三十二篇；唐楊倞注。', sources: ['#2812 (千千结, 2026-12-19)'], credit: '千千结', editions: [
      { edition: '楊倞注本（四部叢刊初編景上海涵芬樓藏黎氏景宋刊本，六冊）', holder: '', href: commons('Sibu Congkan0312-楊倞-荀子-6-1.djvu'), aliases: [commons('Sibu Congkan0313-楊倞-荀子-6-2.djvu'), commons('Sibu Congkan0314-楊倞-荀子-6-3.djvu'), commons('Sibu Congkan0315-楊倞-荀子-6-4.djvu'), commons('Sibu Congkan0316-楊倞-荀子-6-5.djvu'), commons('Sibu Congkan0317-楊倞-荀子-6-6.djvu')], volumes: '6冊', pageCount: 908, credit: '千千结', status: 'planned' }] },
    { title: '墨子', by: '墨翟', volumes: '15卷', desc: '戰國墨翟及其後學著述，墨家典籍。', sources: ['#2812 (千千结, 2026-12-19)'], credit: '千千结', editions: [
      { edition: '明嘉靖癸丑唐堯臣刊本（四部叢刊初編景上海涵芬樓藏本，四冊）', year: '1553', holder: '', href: commons('Sibu Congkan0412-墨子-墨子-4-1.djvu'), aliases: [commons('Sibu Congkan0413-墨子-墨子-4-2.djvu'), commons('Sibu Congkan0414-墨子-墨子-4-3.djvu'), commons('Sibu Congkan0415-墨子-墨子-4-4.djvu')], volumes: '4冊', pageCount: 604, credit: '千千结', status: 'planned' }] },
    { title: '韓非子', by: '韓非', volumes: '20卷', desc: '戰國韓非撰法家典籍。', sources: ['#2812 (千千结, 2026-12-19)'], credit: '千千结', editions: [
      { edition: '景宋鈔校本（四部叢刊初編景上海涵芬樓藏本，三冊）', holder: '', href: commons('Sibu Congkan0350-韓非-韓非子-3-1.djvu'), aliases: [commons('Sibu Congkan0351-韓非-韓非子-3-2.djvu'), commons('Sibu Congkan0352-韓非-韓非子-3-3.djvu')], volumes: '3冊', pageCount: 447, credit: '千千结', status: 'planned' }] },
    { title: '商君書', by: '商鞅', volumes: '5卷', credit: '千千结', sources: ['#2865 (千千结, 2026-12-19)'], desc: '戰國商鞅及其後學撰，法家著作，今本五卷二十四篇；清嚴可均校。', editions: [
      { edition: '清光緒刻本（五卷，附攷一卷，清嚴可均校）', year: '1875/1908', holder: '天一閣博物院', href: commons('Tianyige-330000-1705-0001176 商君書五卷附攷 清嚴可均校 清光緒刻本.pdf'), pageCount: 71, status: 'planned' }] },
    { title: '孫子', by: '孫武', volumes: '13篇', desc: '春秋孫武撰兵書，又稱《孫子兵法》。', sources: ['#2812 (千千结, 2026-12-19)'], credit: '千千结', editions: [
      { edition: '《孫子集注》（宋吉天保編，四部叢刊初編景江南圖書館藏明嘉靖乙卯刊本，四冊）', year: '1555', holder: '', href: commons('Sibu Congkan0339-吉天保-孫子集注-4-1.djvu'), aliases: [commons('Sibu Congkan0340-吉天保-孫子集注-4-2.djvu'), commons('Sibu Congkan0341-吉天保-孫子集注-4-3.djvu'), commons('Sibu Congkan0342-吉天保-孫子集注-4-4.djvu')], volumes: '4冊', pageCount: 728, credit: '千千结', status: 'planned' }] },
    { title: '素書', by: '舊題黃石公', volumes: '1卷', credit: '千千结', sources: ['#2865 (千千结, 2026-12-19)'], desc: '舊題秦黃石公撰，一卷，分原始、正道、求人之志、本德宗道、遵義、安禮六篇。', editions: [
      { edition: '明萬曆刻本（一卷，善本04904）', year: '1573/1620', holder: NLC, href: commons('NLC892-411999010719-33949 素書.pdf'), pageCount: 19, brief: '9行16字，小字雙行同，白口，左右雙邊；清林報曾、翁斌孫跋。', status: 'planned' }] },
    { title: '管子', by: '舊題管仲', volumes: '24卷', credit: '千千结', sources: ['#2462 (千千结, 2026-12-15)'], desc: '戰國齊國稷下學者託名管仲所撰先秦諸子彙編，二十四卷，兼涉法政、經濟與名物。', editions: [
      { edition: '宋刻本（唐房玄齡注，中華再造善本影印，ZHSY000197）', year: '960/1279', holder: ZHSY, href: commons('ZHSY000197 管子二十四卷 (唐)房玄齡 注 宋刻本.pdf'), pageCount: 339, credit: '千千结', sources: ['#zh (千千结, 2026-12-19)'], status: 'planned' }] },
    { title: '淮南子', by: '劉安', volumes: '21卷', credit: '千千结', sources: ['#2462 (千千结, 2026-12-15)', '#2803 (千千结, 2026-12-19)'], desc: '西漢淮南王劉安招致賓客合撰，二十一卷，融匯道儒法陰陽諸家思想與古語奇字。', editions: [
      { edition: '《淮南鴻烈解》明萬曆八年（1580）茅一桂刻本（許慎、高誘注，四庫底本，中華再造善本影印，ZHSY100076）', year: '1580', holder: ZHSY, href: commons('ZHSY100076 淮南鴻烈解 漢劉安撰，漢許慎高誘注 明萬歴(曆)八年茅一桂刻本〔四庫底本〕.pdf'), pageCount: 489, credit: '千千结', sources: ['#2803 (千千结, 2026-12-19)'], status: 'planned' },
      { edition: '四部叢刊初編景上海涵芬樓藏景鈔北宋本（許慎注，四冊）', holder: '', href: commons('Sibu Congkan0425-劉安-淮南子-4-1.djvu'), aliases: [commons('Sibu Congkan0426-劉安-淮南子-4-2.djvu'), commons('Sibu Congkan0427-劉安-淮南子-4-3.djvu'), commons('Sibu Congkan0428-劉安-淮南子-4-4.djvu')], volumes: '4冊', pageCount: 661, credit: '千千结', sources: ['#2803 (千千结, 2026-12-19)'], status: 'planned' },
      { edition: '清莊逵吉校刻本（高誘注，二十一卷）', year: '1644/1911', holder: '上海圖書館', href: commons('Shanghai 淮南子二十一卷.pdf'), pageCount: 398, credit: '千千结', sources: ['#2803 (千千结, 2026-12-19)'], status: 'planned' },
      { edition: '王念孫《讀書雜志·淮南內篇》二十二卷補遺一卷（清同治九年（1870）金陵書局刻本，第十八至二十二冊）', year: '1870', holder: '天津圖書館', href: commons('NLC892-GBZX0301011622-283953 讀書雜志 十種八十二卷 第18冊.pdf'), aliases: [commons('NLC892-GBZX0301011622-284009 讀書雜志 十種八十二卷 第19冊.pdf'), commons('NLC892-GBZX0301011622-284010 讀書雜志 十種八十二卷 第20冊.pdf'), commons('NLC892-GBZX0301011622-284069 讀書雜志 十種八十二卷 第21冊.pdf'), commons('NLC892-GBZX0301011622-284066 讀書雜志 十種八十二卷 第22冊.pdf')], volumes: '5冊', pageCount: 495, credit: '千千结', sources: ['#2803 (千千结, 2026-12-19)'], status: 'planned' },
      { edition: '劉文典《淮南鴻烈集解》（商務印書館，1931，六冊）', year: '1931', holder: NLC, href: commons('NLC511-027032013020374-14198 淮南鴻烈集解 第1卷.pdf'), aliases: [commons('NLC511-027032013020374-14199 淮南鴻烈集解 第2卷.pdf'), commons('NLC511-027032013020374-14194 淮南鴻烈集解 第3卷.pdf'), commons('NLC511-027032013020374-14195 淮南鴻烈集解 第4卷.pdf'), commons('NLC511-027032013020374-14196 淮南鴻烈集解 第5卷.pdf'), commons('NLC511-027032013020374-14197 淮南鴻烈集解 第6卷.pdf')], volumes: '6冊', pageCount: 683, credit: '千千结', sources: ['#2803 (千千结, 2026-12-19)'], status: 'planned' }] },
    { title: '穆天子傳', by: '郭璞注', volumes: '6卷', credit: '千千结', sources: ['#2462 (千千结, 2026-12-15)'], desc: '西晉汲冢出土戰國竹書，晉郭璞注，六卷，記周穆王西巡史事與古地名。', editions: [
      { edition: '明萬曆十年（1582）盱眙李宗城青蓮閣刊本（晉郭璞註，NCL-08482）', year: '1582', holder: NCL, href: commons('NCL-08482 穆天子傳.pdf'), volumes: '1冊', pageCount: 49, credit: '千千结', sources: ['#zh (千千结, 2026-12-19)'], status: 'planned' }] },
    { title: '禽經', by: '舊題師曠撰、張華注', volumes: '1卷', credit: '千千结', sources: ['#2462 (千千结, 2026-12-15)'], desc: '舊題師曠撰、晉張華注，一卷，專記鳥類形狀習性與異名之譜錄書。', editions: [
      { edition: '明天啟間語溪呂氏刊本（一卷，NCL-06905）', year: '1621/1627', holder: NCL, href: commons('NCL-06905 禽經.pdf'), pageCount: 62, credit: '千千结', sources: ['#zh (千千结, 2026-12-19)'], status: 'planned' }] },
    { title: '山海經', by: '郭璞注', volumes: '18卷', credit: '千千结', sources: ['#2462 (千千结, 2026-12-15)', '#2524 (千千结, 2026-12-17)'], desc: '先秦古籍，十八卷，漢劉歆校定、晉郭璞注，記山川地理、神話異物與罕見名物字。', editions: [
      { edition: '宋淳熙七年（1180）池陽郡齋刻本', year: '1180', holder: NLC, href: 'https://guji.nlc.cn/resource/resourceDetail?id=1&type=ziyuan', credit: 'allen', brief: '十八卷，晉郭璞注，10行21–23字，白口，左右雙邊。', sources: ['#2462 (玄晖allen, 2026-12-15)'], status: 'planned' },
      { edition: '清乾隆五十一年（1786）金閶書業堂刻本（吳任臣《山海經廣注》，五冊）', year: '1786', holder: WUL, href: 'https://www.wul.waseda.ac.jp/kotenseki/html/bunko19/bunko19_f0033/index.html', volumes: '5冊', credit: '千千结', sources: ['#2524 (千千结, 2026-12-17)'], status: 'planned' },
      { edition: '清嘉慶十四年（1809）阮氏琅嬛僊館刻本（郝懿行《山海經箋疏》，附《圖贊》《訂訛》《敘錄》，四冊）', year: '1809', holder: WUL, href: 'https://www.wul.waseda.ac.jp/kotenseki/html/bunko19/bunko19_f0034/index.html', volumes: '4冊', credit: '千千结', sources: ['#2524 (千千结, 2026-12-17)'], status: 'planned' },
      { edition: '清光緒三年（1877）浙江書局刻本（畢沅《山海經新校正》，三冊）', year: '1877', holder: WUL, href: 'https://www.wul.waseda.ac.jp/kotenseki/html/bunko19/bunko19_f0032/index.html', volumes: '3冊', credit: '千千结', sources: ['#2524 (千千结, 2026-12-17)'], status: 'planned' }] },
    { title: '雲笈七籤', by: '張君房', volumes: '122卷', credit: '千千结', sources: ['#2462 (千千结, 2026-12-15)'], desc: '北宋張君房奉敕編纂之道教類書，一百二十二卷，輯錄宋以前道藏要典。', editions: [
      { edition: '明萬曆間張氏清真館刊本（一百二十二卷，NCL-09182）', year: '1573/1620', holder: NCL, href: commons('NCL-09182 01 雲笈七籤.pdf'), aliases: [commons('NCL-09182 02 雲笈七籤.pdf'), commons('NCL-09182 03 雲笈七籤.pdf'), commons('NCL-09182 04 雲笈七籤.pdf'), commons('NCL-09182 05 雲笈七籤.pdf'), commons('NCL-09182 06 雲笈七籤.pdf'), commons('NCL-09182 07 雲笈七籤.pdf'), commons('NCL-09182 08 雲笈七籤.pdf'), commons('NCL-09182 09 雲笈七籤.pdf'), commons('NCL-09182 10 雲笈七籤.pdf'), commons('NCL-09182 11 雲笈七籤.pdf'), commons('NCL-09182 12 雲笈七籤.pdf'), commons('NCL-09182 13 雲笈七籤.pdf'), commons('NCL-09182 14 雲笈七籤.pdf')], pageCount: 2551, credit: '千千结', sources: ['#zh (千千结, 2026-12-19)'], status: 'planned' }] },
    { title: '雲麓漫鈔', by: '趙彥衛', volumes: '15卷', credit: '千千结', sources: ['#2462 (千千结, 2026-12-15)'], desc: '南宋趙彥衛撰筆記，十五卷，考訂典章制度、金石文字與地理方俗。', editions: [
      { edition: '清抄本（十五卷）', year: '1644/1911', holder: '上海圖書館', href: commons('Shanghai 雲麓漫鈔十五卷.pdf'), pageCount: 248, credit: '千千结', sources: ['#zh (千千结, 2026-12-19)'], status: 'planned' }] },
    { title: '明清試卷', desc: '明清殿試卷與科舉試帖手寫文獻，收錄作近代實用楷行書字形樣本。', credit: 'Syzygy', sources: ['#2315 (Syzygy, 2026-12-15)', '#2420 (Syzygy, 2026-12-15)'], editions: [
      { edition: '明翁正春殿試卷', year: '1592', holder: '上海圖書館', href: commons('Shanghai_翁正春殿試卷.pdf'), pageCount: 13, credit: 'Syzygy', sources: ['#2420 (Syzygy, 2026-12-15)', '卷首履歷（掃描第10頁）: 應萬曆貳拾年會試中式，今應殿試'], status: 'planned' },
      { edition: '清順治六年蕭世蕡殿試卷', year: '1649', holder: 'UCLA Library', href: 'https://digital.library.ucla.edu/catalog/ark:/21198/zz0019p79f', iiif: 'https://iiif.library.ucla.edu/ark%3A%2F21198%2Fzz0019p79f/manifest', pageCount: 4, credit: '小隹', brief: '清順治六年（1649）殿試卷，Han Yu-Shan Collection。', sources: ['小隹 (2026-12-15)'], status: 'planned' },
      { edition: '清乾隆十九年紀昀殿試卷', year: '1754', holder: '上海圖書館', href: commons('Shanghai_清乾隆十九年紀昀殿試卷.pdf'), pageCount: 15, credit: 'Syzygy', sources: ['#2420 (Syzygy, 2026-12-15)'], status: 'planned' },
      { edition: '清乾隆五十四年桂馥殿試卷', year: '1789', holder: '上海圖書館', href: commons('Shanghai_清乾隆五十四年桂馥殿試卷.pdf'), pageCount: 11, credit: 'Syzygy', sources: ['#2420 (Syzygy, 2026-12-15)'], status: 'planned' },
      { edition: '清道光十五年殿試卷', year: '1835', holder: WUL, href: commons('WUL-ri08_07648_道光十五年殿試卷.pdf'), pageCount: 17, credit: 'Syzygy', brief: '請求記号リ08 07648。', sources: ['#2420 (Syzygy, 2026-12-15)'], status: 'planned' },
      { edition: '清顧厚焜殿試策', year: '1883', holder: '上海圖書館', href: commons('Shanghai_顧厚焜殿試策.pdf'), pageCount: 12, credit: 'Syzygy', sources: ['#2420 (Syzygy, 2026-12-15)', '卷首履歷（掃描第2頁）: 應光緒玖年會試中式，今應殿試'], status: 'planned' },
      { edition: '清光緒五科狀元殿試策', year: '1875/1908', holder: '上海圖書館', href: commons('Shanghai_光緒五科狀元殿試策.pdf'), pageCount: 89, credit: 'Syzygy', sources: ['#2420 (Syzygy, 2026-12-15)'], status: 'planned' },
      { edition: '清光緒二十四年（1898）夏壽田殿試卷（首段單幅掃描）', year: '1898', holder: '', pageCount: 1, credit: 'Syzygy', brief: '清光緒二十四年（1898）戊戌科第一甲第二名榜眼夏壽田殿試卷首段（5535×1691 px單幅掃描，含封面、履歷、策文起首及印卷官鈐印）。', sources: ['#2315 (Syzygy, 2026-12-15)', '#3162 (Syzygy, 2026-12-15)'], status: 'planned' }] },
    { title: '內閣大庫奏檔', desc: '清代內閣大庫官私奏摺檔案寫本。', credit: 'Syzygy', sources: ['#2397 (Syzygy, 2026-12-15)'], editions: [
      { edition: '清寫本（第1冊）', year: '1644/1911', holder: NLC, href: commons('NLC892-411999002843-138138 內閣大庫奏檔 第1冊.pdf'), pageCount: 4, credit: 'Syzygy', brief: '不分卷，善本書號00838；Commons分類共101冊，先行收錄第1冊。', sources: ['#2397 (Syzygy, 2026-12-15)'], status: 'planned' }] },
    { title: '八譜', by: '海上随鷗', lang: 'ja', volumes: '6冊', desc: '江戸後期・海上随鷗の写本資料。多数の新造字・奇字を収める。', credit: 'MethylOrange', editions: [
      { edition: '写本（六冊，国書データベース 300083291）', holder: '静嘉堂文庫', href: 'https://kokusho.nijl.ac.jp/biblio/300083291/1?ln=ja', status: 'planned' }] },
    { title: '解観左券', by: '海上随鷗', lang: 'ja', volumes: '1冊（38頁）', desc: '江戸後期・海上随鷗の写本。『八譜』と関連し多数の新造字・異体字を含む。', sources: ['#1603 (MethylOrange, 玄晖allen)', '#2052'], credit: 'MethylOrange', editions: [
      { edition: '写本（請求記号 SC/851/Ka，国書データベース 300080902，38頁）', holder: '国際日本文化研究センター（宗田文庫）', href: 'https://kokusho.nijl.ac.jp/biblio/300080902/1?ln=ja', credit: 'allen', sources: ['#2052'], status: 'planned' }] },
    { title: '陸海軍人へ勅諭寫（軍人勅諭）', lang: 'ja', volumes: '1幅', desc: '明治十五年（1882）発布の軍人勅諭を大阪鎮臺參謀部御用銅石版所が石版印刷した一枚摺。明治初期の楷書石版字体と変体仮名を伝える。', credit: 'zeb', editions: [
      { edition: '明治十五年（1882）一月四日勅諭・大阪鎮臺參謀部御用銅石版所水口臥龍舘石版', year: '1882', holder: '個人蔵（zeb寄贈）', source: 'gunjin-chokuyu', status: 'underway' }] },
    { title: '越縵堂日記', by: '李慈銘', volumes: '8冊', credit: 'Syzygy', desc: '清咸豐至光緒間李慈銘手寫日記稿本，存錄晚清文人行楷手跡。', editions: [
      { edition: '清咸豐四年三月稿本（八分冊，GJ2311459）', year: '1854', holder: '上海圖書館', href: commons('Shanghai 越縵堂日記（清咸豐四年三月） part 1.pdf'), pageCount: 1486, volumes: '8冊', credit: 'Syzygy', status: 'planned' }] },
    { title: '莊子注', by: '郭象注', volumes: '10卷（存卷1–2）', credit: 'Syzygy', desc: '西晉郭象注《莊子》，清乾隆間文津閣四庫寫本存錄清代館閣楷書樣本。', editions: [
      { edition: '清乾隆間寫文津閣四庫全書本（卷一至二）', year: '1736/1795', holder: NLC, href: commons('WDL3020-3 莊子注卷一至二 清乾隆間寫文津閣四庫全書本.pdf'), credit: 'Syzygy', status: 'planned' }] },
    { title: '南京條約', volumes: '1冊（43頁）', credit: 'Syzygy', desc: '清道光二十二年（1842）中英簽署之《南京條約》中英文原本，存錄晚清官方外交楷書手寫字形。', editions: [
      { edition: '清道光二十二年（1842）原本（43頁）', year: '1842', holder: NPM, href: 'https://commons.wikimedia.org/wiki/File:Treaty_of_Perpetual_Peace_and_Friendship_between_China_and_Great_Britain_(Treaty_of_Nanking).pdf', pageCount: 43, credit: 'Syzygy', status: 'planned' }] },
    { title: '中日講和條約（馬關條約）', volumes: '2冊', credit: 'Syzygy', desc: '清光緒二十一年（1895）中日簽署之《馬關條約》漢日文正約與日皇核簽本，存錄清末近代外交文書楷書字形。', editions: [
      { edition: '清光緒二十一年（1895）日皇核簽本・漢文簽署本（910000115001–910000115002）', year: '1895', holder: '中華民國外交部', href: 'https://commons.wikimedia.org/wiki/File:NPM%E5%A4%96%E4%BA%A4%E9%83%A8%E5%AF%84%E5%AD%98%E6%A2%9D%E7%B4%84%E5%BD%B1%E5%83%8F_910000115001_%E4%B8%AD%E6%97%A5%E8%AC%9B%E5%92%8C%E6%A2%9D%E7%B4%84%EF%BC%88%E9%A6%AC%E9%97%9C%E6%A2%9D%E7%B4%84%EF%BC%89_001%E6%97%A5%E7%9A%87%E6%A0%B8%E7%B0%BD%E6%9C%AC(%E5%90%AB%E6%BC%A2%E6%97%A5%E6%96%87%E6%AD%A3%E7%B4%84%E5%8F%8A%E5%8F%A6%E7%B4%84%E5%89%AF%E6%9C%AC).pdf', links: [{ label: '日皇核簽本', href: 'https://commons.wikimedia.org/wiki/File:NPM%E5%A4%96%E4%BA%A4%E9%83%A8%E5%AF%84%E5%AD%98%E6%A2%9D%E7%B4%84%E5%BD%B1%E5%83%8F_910000115001_%E4%B8%AD%E6%97%A5%E8%AC%9B%E5%92%8C%E6%A2%9D%E7%B4%84%EF%BC%88%E9%A6%AC%E9%97%9C%E6%A2%9D%E7%B4%84%EF%BC%89_001%E6%97%A5%E7%9A%87%E6%A0%B8%E7%B0%BD%E6%9C%AC(%E5%90%AB%E6%BC%A2%E6%97%A5%E6%96%87%E6%AD%A3%E7%B4%84%E5%8F%8A%E5%8F%A6%E7%B4%84%E5%89%AF%E6%9C%AC).pdf' }, { label: '漢文簽署本', href: 'https://commons.wikimedia.org/wiki/File:NPM%E5%A4%96%E4%BA%A4%E9%83%A8%E5%AF%84%E5%AD%98%E6%A2%9D%E7%B4%84%E5%BD%B1%E5%83%8F_910000115002_%E4%B8%AD%E6%97%A5%E8%AC%9B%E5%92%8C%E6%A2%9D%E7%B4%84%EF%BC%88%E9%A6%AC%E9%97%9C%E6%A2%9D%E7%B4%84%EF%BC%89_002%E6%BC%A2%E6%96%87%E7%B0%BD%E7%BD%B2%E6%9C%AC(%E8%93%8B%E6%9C%89%E3%80%8C%E7%9A%87%E5%B8%9D%E4%B9%8B%E5%AF%B6%E3%80%8D%E5%8D%B0).pdf' }], credit: 'Syzygy', brief: '國立故宮博物院寄存條約影像；日皇核簽本51頁、漢文簽署本36頁。', status: 'planned' }] },
    { title: '丹鉛總錄', by: '楊慎', volumes: '27卷', credit: 'Syzygy', sources: ['Syzygy (2026-12-16)'], desc: '明楊慎撰、梁佐類編，二十七卷，考證經史名物、字形音韻與訓詁異同，為明代考據筆記要籍。', editions: [
      { edition: '明嘉靖三十三年（1554）梁佐福建刊本（二十七卷，十二冊，NCL-07165）', year: '1554', holder: NCL, href: commons('NCL-07165 丹鉛總錄.pdf'), pageCount: 554, volumes: '12冊', credit: 'Syzygy', sources: ['Syzygy (2026-12-16)'], status: 'planned' }] },
    { title: '元包經傳', by: '衛元嵩撰，蘇源明傳，張行成釋', volumes: '5卷', credit: '宇宙微光', sources: ['#2909 (宇宙微光, 2026-12-20)'], desc: '北周衛元嵩仿《太玄》撰易學數理書，唐蘇源明傳、宋張行成釋。', editions: [
      { edition: '明覆刊宋紹興三十一年（1161）蜀大字本（五卷，四冊，NCL-06419）', year: '1368/1644', holder: NCL, href: commons('NCL-06419 元包經傳.pdf'), volumes: '4冊', pageCount: 116, credit: '宇宙微光', brief: '索書號306.1 06419；附政和元年楊楫序與紹興三十一年張洸跋。', sources: ['#2909 (宇宙微光, 2026-12-20)'], status: 'planned' }] },
    { title: '大應國師語錄', by: '南浦紹明', lang: 'ja', desc: '鎌倉時代臨済宗の禅僧・南浦紹明（大応国師）の語録。応安五年（1372）西京龍翔禅寺刊の五山版で、中世日本漢籍・禅籍刻本の字体を伝える。', credit: 'mkpoli', editions: [
      { edition: '應安五年（1372）西京龍翔禪寺刊（五山版，谷村文庫藏）', year: '1372', holder: '京都大学附属図書館', source: 'daio-kokushi-goroku', status: 'published' }] },
    { title: 'AncientDoc 子部・儒家類（哈佛藏刻本）', volumes: '11種', desc: '哈佛燕京圖書館藏《孔子家語》《鹽鐵論》《二程全書》《揚子法言》《近思錄集解》《菜根譚》等儒家明清刻本。', credit: 'mkpoli', editions: [
      { edition: 'AncientDoc 哈佛藏刻本（11種）', holder: HYL, source: 'ancientdoc-rujia', status: 'published' }] },
    { title: 'AncientDoc 子部・兵家類（刻本、鈔本）', volumes: '10種', desc: '《武經七書講義全彙合參》《武經開宗》《兵鏡》《戰守全書》等兵家明清刻本與鈔本。', credit: 'mkpoli', editions: [
      { edition: 'AncientDoc 刻本6種、鈔本4種', holder: 'ByteDance AncientDoc', source: 'ancientdoc-bingjia', status: 'published' }] },
    { title: 'AncientDoc 子部・雜家類（刻本）', volumes: '10種', desc: '《淮南子》《輟耕錄》《清異錄》《徐氏筆精》等雜家明清刻本。', credit: 'mkpoli', editions: [
      { edition: 'AncientDoc 刻本（10種）', holder: 'ByteDance AncientDoc', source: 'ancientdoc-zajia', status: 'published' }] },
    { title: '藝文類聚', by: '歐陽詢等撰', volumes: '100卷', credit: 'mkpoli', desc: '唐武德七年（624）歐陽詢等奉敕編纂之官修類書，凡一百卷，分四十六部，輯錄唐以前典籍詩文。', editions: [
      { edition: '明嘉靖六至七年（1527–1528）胡纘宗・陸采刻本（100卷，20冊，T 9296 7870）', year: '1527/1528', holder: HYL, href: harvard(27853494), source: 'ancientdoc-leishu:yiwenleiju', volumes: '20冊', sources: ['#3620 (Syzygy, 2026-12-30)', 'Harvard Library HOLLIS 990079059000203941 (https://id.lib.harvard.edu/alma/990079059000203941/catalog)'], status: 'published' }] },
    { title: '冊府元龜', by: '王欽若等修', volumes: '1000卷', credit: 'mkpoli', desc: '北宋景德至大中祥符間王欽若、楊億等奉敕編纂之大型政史類書，凡一千卷。', editions: [
      { edition: '清乾隆十九年（1754）金陵丁序賢重校刻本（黃國琦較釋，1000卷，201冊合200冊，T 9297 1184）', year: '1754', holder: HYL, href: harvard(27893059), source: 'ancientdoc-leishu:cefuyuangui', volumes: '201冊合200冊', sources: ['#3620 (Syzygy, 2026-12-30)', 'Harvard Library HOLLIS 990080842120203941 (https://id.lib.harvard.edu/alma/990080842120203941/catalog)'], status: 'published' }] },
    { title: '玉海纂', by: '劉鴻訓纂', volumes: '22卷', credit: 'mkpoli', desc: '明劉鴻訓節錄宋王應麟《玉海》要語編成，凡二十二卷，四素山房纂定。', editions: [
      { edition: '清順治四年（1647？）刻本（22卷，16冊，T 9297 1100.7）', year: '1647?', holder: HYL, href: harvard(27868221), source: 'ancientdoc-leishu:yuhaizuan', volumes: '16冊', sources: ['#3620 (Syzygy, 2026-12-30)', 'Harvard Library HOLLIS 990080845150203941 (https://id.lib.harvard.edu/alma/990080845150203941/catalog)'], status: 'published' }] },
    { title: '博雅備考', by: '張彥琦纂述', volumes: '2冊', credit: 'mkpoli', desc: '清彭城張彥琦纂述、門人杭文鳳校訂之經史類考。', editions: [
      { edition: '清雍正四年（1726？）刻本（2冊，T 9155 1301）', year: '1726?', holder: HYL, href: harvard(27829415), source: 'ancientdoc-leishu:boyabeikao', volumes: '2冊', sources: ['#3620 (Syzygy, 2026-12-30)', 'Harvard Library HOLLIS 990080818550203941 (https://id.lib.harvard.edu/alma/990080818550203941/catalog)'], status: 'published' }] },
    { title: 'AncientDoc 子部・譜錄類（刻本）', volumes: '10種', desc: '《方氏墨譜》《香乘》《硯譜》《茶具圖贊》《食譜》等譜錄明清刻本。', credit: 'mkpoli', editions: [
      { edition: 'AncientDoc 刻本（10種）', holder: 'ByteDance AncientDoc', source: 'ancientdoc-pulu', status: 'published' }] },
    { title: 'AncientDoc 子部・小說家類（哈佛藏刻本）', volumes: '7種', desc: '哈佛燕京圖書館藏《山海經廣註》《笑林廣記》《西青散記》《明朝小史》等小說筆記明清刻本。', credit: 'mkpoli', editions: [
      { edition: 'AncientDoc 哈佛藏刻本（7種）', holder: HYL, source: 'ancientdoc-xiaoshuo', status: 'published' }] },
    { title: '耶蘇降世伝', by: '慕維廉（William Muirhead）', volumes: '1冊', desc: '基督教福音書的淺文理譯本，述耶穌生平，同治九年（1870）上海美華書館鉛印。', credit: 'mkpoli', sources: ['#zh (mkpoli, 你家胡妹, 2026-12-23)'], editions: [
      { edition: '同治九年（1870）上海美華書館鉛印本（Sinica 1789）', year: '1870', holder: 'Bodleian Library, University of Oxford', volumes: '1冊', brief: '前40丁用舊二號活字，第41丁起改用姜別利新二號活字；牛津大學博德利圖書館藏本（Sinica 1789，線裝1冊，60頁）。', credit: 'mkpoli', sources: ['#zh (mkpoli, 你家胡妹, 2026-12-23)'], status: 'planned' }] },
  ] },
  { key: 'medicine', works: [
    { title: '病名集', by: '田中尚房', lang: 'ja', desc: '江戸期の医書・病名語彙写本。近世医学用語の漢字表記を伝える。', credit: 'mkpoli', editions: [
      { edition: '田中叢書 第7冊（写本）', holder: NDL, href: ndl(2538234), status: 'underway' }] },
    { title: '飲膳正要', by: '忽思慧', volumes: '3卷', desc: '元忽思慧撰宮廷飲食營養醫書，明景泰內府刊本為明代京式本代表。', sources: ['#2034 (Syzygy)'], credit: 'Syzygy', editions: [
      { edition: '民國十九年（1930）中華學藝社影印靜嘉堂藏明景泰七年（1456）內府刊本（三卷）', year: '1456', holder: '静嘉堂文庫', credit: 'Syzygy', brief: '明代京式本（內府刊本）代表樣本。', sources: ['#2034 (Syzygy)'], status: 'planned' }] },
    { title: '本草綱目', by: '李時珍', volumes: '52卷', credit: '千千结', sources: ['#2427 (千千结, 2026-12-15)'], desc: '明李時珍撰，五十二卷，明代藥學博物巨著，收錄大量名物專字。', editions: [] },
    { title: '黃帝內經', volumes: '《素問》24卷、《靈樞》12卷', desc: '中醫理論經典，分《素問》《靈樞》兩部分。', sources: ['#2813 (千千结, 2026-12-19)'], credit: '千千结', editions: [
      { edition: '《重廣補注黃帝內經素問》（唐王冰注，宋林億等校正，四部叢刊初編景上海涵芬樓藏明翻北宋本，五冊）', year: '1368/1644', holder: '', href: commons('Sibu Congkan0357-王冰-重廣補注黃帝內經素問-5-1.djvu'), aliases: [commons('Sibu Congkan0358-王冰-重廣補注黃帝內經素問-5-2.djvu'), commons('Sibu Congkan0359-王冰-重廣補注黃帝內經素問-5-3.djvu'), commons('Sibu Congkan0360-王冰-重廣補注黃帝內經素問-5-4.djvu'), commons('Sibu Congkan0361-王冰-重廣補注黃帝內經素問-5-5.djvu')], volumes: '5冊', pageCount: 818, credit: '千千结', status: 'planned' },
      { edition: '《黃帝素問靈樞經》（四部叢刊初編景上海涵芬樓藏明趙府居敬堂刊本，四冊）', year: '1368/1644', holder: '', href: commons('Sibu Congkan0362-黃帝-黃帝素問靈樞經-4-1.djvu'), aliases: [commons('Sibu Congkan0363-黃帝-黃帝素問靈樞經-4-2.djvu'), commons('Sibu Congkan0364-黃帝-黃帝素問靈樞經-4-3.djvu'), commons('Sibu Congkan0365-黃帝-黃帝素問靈樞經-4-4.djvu')], volumes: '4冊', pageCount: 544, credit: '千千结', status: 'planned' }] },
    { title: '傷寒雜病論', by: '張仲景', volumes: '16卷', desc: '東漢張仲景撰醫書，後世分為《傷寒論》與《金匱要略》傳世。', sources: ['#2813 (千千结, 2026-12-19)'], credit: '千千结', editions: [
      { edition: '《注解傷寒論》（金成無己注，明汪濟川校，四部叢刊初編景上海涵芬樓藏明嘉靖乙巳刊本，四冊）', year: '1545', holder: '', href: commons('Sibu Congkan0370-張仲景-注解傷寒論-4-1.djvu'), aliases: [commons('Sibu Congkan0371-張仲景-注解傷寒論-4-2.djvu'), commons('Sibu Congkan0372-張仲景-注解傷寒論-4-3.djvu'), commons('Sibu Congkan0373-張仲景-注解傷寒論-4-4.djvu')], volumes: '4冊', pageCount: 629, credit: '千千结', status: 'planned' },
      { edition: '《金匱要略方論》（四部叢刊初編，二冊）', year: '1368/1644', holder: '', href: commons('Sibu Congkan0368-張仲景-金匱要略方論-2-1.djvu'), aliases: [commons('Sibu Congkan0369-張仲景-金匱要略方論-2-2.djvu')], volumes: '2冊', pageCount: 264, credit: '千千结', sources: ['書名頁後（掃描第3頁）: 上海涵芬樓影印明刊古今醫統正脈本'], status: 'planned' },
      { edition: '《傷寒論注解》元刊本（存七卷）', year: '1271/1368', holder: '静嘉堂文庫', href: commons('SBL195 傷寒論注解.pdf'), volumes: '1冊', pageCount: 78, credit: '千千结', brief: '金成無己注解；缺卷一至三。', status: 'planned' }] },
    { title: '難經', by: '秦越人（扁鵲）', volumes: '1卷', credit: '千千结', sources: ['#2897 (千千结, 2026-12-20)'], desc: '中醫經典，以問難形式論脈法、經絡、臟腑與針灸。', editions: [
      { edition: '明初刊大字本（一卷，NCL-06244）', year: '1368/1644', holder: NCL, href: commons('NCL-06244-0001 難經.pdf'), volumes: '1卷', pageCount: 41, status: 'planned' }] },
    { title: '圖註八十一難經', by: '秦越人述，張世賢圖註', volumes: '8卷', credit: '宇宙微光', sources: ['#3603 (宇宙微光, 2026-12-29)'], desc: '明張世賢註《難經》，每難附圖；書名亦作《圖注八十一難經》。', editions: [
      { edition: '明正德五年（1510）揚州呂邦佑刊本（Asian Rare-4 no.92）', year: '1510', holder: '不列顛哥倫比亞大學圖書館', href: 'https://open.library.ubc.ca/collections/chineserare/items/1.0368541', links: [{ label: '卷一至二', href: 'https://open.library.ubc.ca/collections/chineserare/items/1.0368541' }, { label: '卷三至四', href: 'https://open.library.ubc.ca/collections/chineserare/items/1.0368542' }, { label: '卷五至六', href: 'https://open.library.ubc.ca/collections/chineserare/items/1.0368522' }, { label: '卷七至八', href: 'https://open.library.ubc.ca/collections/chineserare/items/1.0368536' }], volumes: '4冊', pageCount: 344, brief: '龐鏡塘舊藏。首冊有序及目錄。', status: 'planned' }] },
    { title: '神農本草經', by: '舊題神農撰', volumes: '3卷', credit: '千千结', sources: ['#2897 (千千结, 2026-12-20)'], desc: '中國現存最早藥物學著作，分上中下三品，後世有多家輯本。', editions: [
      { edition: '清乾隆六十年（1795）孫星衍抄校本（三卷，二冊）', year: '1795', holder: '馮平山圖書館', href: commons('FPSLRBO B17766692 神農本草經.三卷 册0001.pdf'), aliases: [commons('FPSLRBO B17766692 神農本草經.三卷 册0002.pdf')], volumes: '2冊', pageCount: 360, status: 'planned' },
      { edition: '清孫星衍、孫馮翼輯江戶寫本（三卷）', year: '1603/1868', holder: NDL, href: commons('NDL2535673 神農本草經3卷.pdf'), pageCount: 142, sources: ['国立国会図書館書誌: 江戸寫'], status: 'planned' }] },
    { title: '本草經集注', by: '陶弘景', volumes: '7卷', credit: '千千结', sources: ['#2897 (千千结, 2026-12-20)'], desc: '南朝梁陶弘景整理《神農本草經》並增補；原書已佚，敦煌殘卷與後人輯本存世。', editions: [
      { edition: '暫無公開掃描（敦煌殘卷及後人輯本）', holder: '', status: 'planned' }] },
    { title: '新修本草', by: '蘇敬等', volumes: '54卷', credit: '千千结', sources: ['#2897 (千千结, 2026-12-20)'], desc: '唐顯慶間蘇敬等奉敕編修，中國第一部官修本草，存殘卷與後世輯本。', editions: [
      { edition: '日本寫本殘卷（卷3–5、12、14–15、17–20，附記一卷，十一冊，NDL2558121）', year: '1868/1912', holder: NDL, href: commons('NDL2558121 新修本草卷3-5,12,14,15,17-20附記1卷.(1).pdf'), sources: ['国立国会図書館書誌: 明治寫'], status: 'planned' },
      { edition: '清光緒十五年（1889）傅雲龍纂喜廬叢書刻本', year: '1889', holder: NDL, href: commons('NDL2557929 新修本草.(2).pdf'), pageCount: 54, status: 'planned' }] },
    { title: '備急千金要方', by: '孫思邈', volumes: '30卷', credit: '千千结', sources: ['#2897 (千千结, 2026-12-20)'], desc: '唐孫思邈撰，三十卷，分科收方論醫。', editions: [
      { edition: '元刻本（重刊孫真人備急千金要方，三十二冊，中華再造善本影印，ZHSY000616）', year: '1271/1368', holder: ZHSY, href: commons('ZHSY000616 重刊孫真人備急千金要方 三十二冊 唐孫思邈撰 元刻本.pdf'), volumes: '32冊', pageCount: 1279, status: 'planned' }] },
    { title: '千金翼方', by: '孫思邈', volumes: '30卷', credit: '千千结', sources: ['#2897 (千千结, 2026-12-20)'], desc: '唐孫思邈撰，三十卷，為《備急千金要方》之補編。', editions: [
      { edition: '明萬曆三十三年（1605）王肯堂刊本（二十四冊）', year: '1605', holder: NAJ, href: 'https://www.digital.archives.go.jp/file/1084107', volumes: '24冊', status: 'planned' },
      { edition: '明萬曆三十三年（1605）王肯堂刊本（NCL-06135）', year: '1605', holder: NCL, href: commons('NCL-06135 01 千金翼方.pdf'), aliases: [...Array.from({ length: 30 }, (_, i) => commons(`NCL-06135 ${String(i + 2).padStart(2, '0')} 千金翼方.pdf`))], pageCount: 1121, status: 'planned' }] },
    { title: '外臺秘要方', by: '王燾', volumes: '40卷', credit: '千千结', sources: ['#2903 (千千结, 2026-12-20)'], desc: '唐王燾撰，四十卷，集唐以前醫方與醫論。', editions: [
      { edition: '宋紹興兩浙東路茶鹽司刻本（四十卷，三十六冊，中華再造善本影印，ZHSY000202）', year: '1131/1162', holder: ZHSY, href: commons('ZHSY000202 外臺秘要方四十卷 (唐)王燾 撰 宋紹興兩浙東路茶鹽司刻本.pdf'), volumes: '36冊', pageCount: 1543, status: 'planned' }] },
    { title: '小兒藥證直訣', by: '錢乙撰，閻孝忠集', volumes: '3卷', credit: '千千结', sources: ['#2903 (千千结, 2026-12-20)'], desc: '宋錢乙撰、閻孝忠集，三卷附方，兒科診治專書。', editions: [
      { edition: '清康熙刻本（三卷附方，天一閣藏）', year: '1662/1722', holder: '天一閣博物院', href: commons('Tianyige-330000-1705-0004768 錢氏小兒藥證直訣三卷附方 宋閻孝忠集 錢仲陽傳 劉跂撰 清康熙刻本.pdf'), pageCount: 167, status: 'planned' },
      { edition: '清福建翻刻聚珍版叢書本（NCL-06151）', year: '1644/1911', holder: NCL, href: commons('NCL-06151 小兒藥證直訣.pdf'), pageCount: 99, status: 'planned' }] },
    { title: '婦人大全良方', by: '陳自明', volumes: '24卷', credit: '千千结', sources: ['#2903 (千千结, 2026-12-20)'], desc: '南宋陳自明撰，二十四卷，婦科方書。', editions: [
      { edition: '《四庫全書》本（十冊）', year: '1778', holder: '浙江大學圖書館', href: commons('CADAL06045116 婦人大全良方·卷一.djvu'), links: [{ label: '各冊掃描', href: 'https://commons.wikimedia.org/wiki/Category:婦人大全良方' }], volumes: '10冊', pageCount: 2866, sources: ['書前提要（掃描第44頁）: 乾隆四十三年三月恭校上'], status: 'planned' }] },
    { title: '洗冤集錄', by: '宋慈', volumes: '5卷', credit: '千千结', sources: ['#2903 (千千结, 2026-12-20)'], desc: '南宋宋慈撰，法醫檢驗專書。', editions: [
      { edition: '元刻本（一冊，中華再造善本影印，ZHSY000600）', year: '1271/1368', holder: ZHSY, href: commons('ZHSY000600 宋提刑洗冤集錄 一冊 宋宋慈撰 元刻本.pdf'), volumes: '1冊', pageCount: 45, status: 'planned' }] },
    { title: '太平聖惠方', by: '王懷隱等', volumes: '100卷', credit: '千千结', sources: ['#2903 (千千结, 2026-12-20)'], desc: '北宋王懷隱等奉敕編修，一百卷，大型方書。', editions: [
      { edition: '烏絲欄抄本（一百卷，六冊，NCL-06139）', holder: NCL, href: commons('NCL-06139 1 太平聖惠方.pdf'), aliases: [commons('NCL-06139 2 太平聖惠方.pdf'), commons('NCL-06139 3 太平聖惠方.pdf'), commons('NCL-06139 4 太平聖惠方.pdf'), commons('NCL-06139 5 太平聖惠方.pdf'), commons('NCL-06139 6 太平聖惠方.pdf')], volumes: '6冊', pageCount: 5209, status: 'planned' }] },
    { title: '聖濟總錄', by: '宋徽宗敕編', volumes: '200卷', credit: '千千结', sources: ['#2908 (千千结, 2026-12-20)'], desc: '北宋政和年間宋徽宗敕編，二百卷，大型方書。', editions: [
      { edition: '明烏絲欄鈔本（NCL-05925）', year: '1368/1644', holder: NCL, href: commons('NCL-05925 01 聖濟總錄.pdf'), aliases: [...Array.from({ length: 9 }, (_, i) => commons(`NCL-05925 ${String(i + 2).padStart(2, '0')} 聖濟總錄.pdf`))], pageCount: 442, status: 'planned' },
      { edition: '1962年人民衛生出版社排印本（SSID-12688171）', year: '1962', holder: '', href: commons('SSID-12688171 聖濟總錄.pdf'), pageCount: 149, status: 'planned' }] },
    { title: '普濟方', by: '朱橚等', volumes: '426卷', credit: '千千结', sources: ['#2908 (千千结, 2026-12-20)'], desc: '明周定王朱橚等編，四百二十六卷，收《四庫全書》子部醫家類。', editions: [
      { edition: '《四庫全書》本（CADAL 分冊，九十二冊）', year: '1779', holder: '浙江大學圖書館', href: commons('CADAL06041508 普濟方·卷一~卷二.djvu'), links: [{ label: '各冊掃描', href: 'https://commons.wikimedia.org/wiki/Category:普濟方' }], volumes: '92冊', pageCount: 14561, sources: ['書前提要（掃描第5頁）: 乾隆四十四年正月恭校上'], status: 'planned' }] },
    { title: '醫宗金鑑', by: '吳謙等', volumes: '90卷', credit: '千千结', sources: ['#2908 (千千结, 2026-12-20)'], desc: '清乾隆四年（1739）吳謙等奉敕編，九十卷。', editions: [
      { edition: '《四庫全書》本（CADAL 分冊，五十九冊）', year: '1778', holder: '浙江大學圖書館', href: commons('CADAL06067015 御纂醫宗金鑑·卷一.djvu'), links: [{ label: '各冊掃描', href: 'https://commons.wikimedia.org/wiki/Category:御纂醫宗金鑑' }], volumes: '59冊', pageCount: 9098, sources: ['書前提要（掃描第8頁）: 乾隆四十三年五月恭校上'], status: 'planned' },
      { edition: '御纂醫宗金鑑首卷（SSID-12151722）', year: '1876', holder: '', href: commons('SSID-12151722 御纂醫宗金鑑首卷.pdf'), pageCount: 98, sources: ['牌記（掃描第3頁）: 光緒二年丙子季秋月江西書局敬謹重修'], status: 'planned' }] },
    { title: '針灸甲乙經', by: '皇甫謐', volumes: '12卷', credit: '千千结', sources: ['#2908 (千千结, 2026-12-20)'], desc: '魏晉皇甫謐輯，十二卷，針灸專書。', editions: [
      { edition: '清光緒十年（1884）陸潤庠抄本（四冊，善本書號11702）', year: '1884', holder: NLC, href: commons('NLC892-411999020537-87577 針灸甲乙經 第1冊.pdf'), aliases: [commons('NLC892-411999020537-87578 針灸甲乙經 第2冊.pdf'), commons('NLC892-411999020537-87614 針灸甲乙經 第3冊.pdf'), commons('NLC892-411999020537-87615 針灸甲乙經 第4冊.pdf')], volumes: '4冊', pageCount: 348, brief: '陸潤庠校；十行二十字，黑格，白口，四周雙邊，雙魚尾。', status: 'planned' }] },
    { title: '針灸大成', by: '楊繼洲', volumes: '10卷', credit: '千千结', sources: ['#2908 (千千结, 2026-12-20)'], desc: '明楊繼洲撰，十卷，針灸專書。', editions: [
      { edition: '明萬曆二十九年（1601）刊本（九冊，CADAL02093067–02093075）', year: '1601', holder: '北京大學圖書館', href: commons('CADAL02093067 針灸大成（一）.djvu'), aliases: [commons('CADAL02093068 針灸大成（二）.djvu'), commons('CADAL02093069 針灸大成（三）.djvu'), commons('CADAL02093070 針灸大成（四）.djvu'), commons('CADAL02093071 針灸大成（五）.djvu'), commons('CADAL02093072 針灸大成（六）.djvu'), commons('CADAL02093073 針灸大成（七）.djvu'), commons('CADAL02093074 針灸大成（八）.djvu'), commons('CADAL02093075 針灸大成（九）.djvu')], volumes: '9冊', pageCount: 1308, status: 'planned' }] },
    { title: '遵生八牋', by: '高濂', volumes: '19卷', credit: '千千结', sources: ['#2908 (千千结, 2026-12-20)'], desc: '明高濂撰，十九卷，養生雜著。', editions: [
      { edition: '《四庫全書》本（CADAL 分冊，十六冊）', year: '1781', holder: '浙江大學圖書館', href: commons('CADAL06063330 遵生八牋·卷一.djvu'), links: [{ label: '各冊掃描', href: 'https://commons.wikimedia.org/wiki/Category:遵生八牋' }], volumes: '16冊', pageCount: 2309, sources: ['書前提要（掃描第5頁）: 乾隆四十六年十月恭校上'], status: 'planned' }] },
    { title: 'AncientDoc 子部・醫家類（刻本）', volumes: '10種', desc: '《醫門法律》《太醫院校註婦人良方大全》《新刻保生心鑑》《溫疫方論》等醫家明清刻本。', credit: 'mkpoli', editions: [
      { edition: 'AncientDoc 刻本（10種）', holder: 'ByteDance AncientDoc', source: 'ancientdoc-yijia', status: 'published' }] },
  ] },
  { key: 'agriculture', works: [
    { title: '農政全書', by: '徐光啟', volumes: '60卷', credit: '千千结', sources: ['#2462 (千千结, 2026-12-15)'], desc: '明徐光啟撰、陳子龍等編定，六十卷，集古代農學、水利、田制與草木物產之大成。', editions: [
      { edition: '清道光二十三年（1843）上海曙海樓刊本', year: '1843', holder: '', href: commons('CADAL01021326 農政全書.djvu'), credit: '千千结', sources: ['#2462 (千千结, 2026-12-15)'], status: 'planned' }] },
    { title: '三農紀', by: '張宗法', volumes: '10卷', desc: '清乾隆間張宗法撰農書，收入《續修四庫全書》子部農家類。', sources: ['#2802 (千千结, 2026-12-19)'], credit: '千千结', editions: [
      { edition: '九冊本（CADAL，版本未詳）', year: '1760?', holder: '', href: commons('CADAL02092581 三農紀（一）.djvu'), aliases: [commons('CADAL02092582 三農紀（二）.djvu'), commons('CADAL02092583 三農紀（三）.djvu'), commons('CADAL02092584 三農紀（四）.djvu'), commons('CADAL02092585 三農紀（五）.djvu'), commons('CADAL02092586 三農紀（六）.djvu'), commons('CADAL02092587 三農紀（七）.djvu'), commons('CADAL02092588 三農紀（八）.djvu'), commons('CADAL02092589 三農紀（九）.djvu')], volumes: '9冊', pageCount: 1020, credit: '千千结', sources: ['自敘（掃描第5頁）: 大清乾隆二十五年歲次庚辰冬至日'], status: 'planned' },
      { edition: '《續修四庫全書》第975冊影印清乾隆刻本', year: '1736/1795', holder: '上海古籍出版社', href: commons('續修四庫全書第0975冊.pdf'), credit: '千千结', brief: '同冊另收農書十一種。', status: 'planned' }] },
    { title: '齊民要術', by: '賈思勰', volumes: '10卷', desc: '北魏賈思勰撰農書，記農作、園藝、畜牧與食品加工。', sources: ['#2813 (千千结, 2026-12-19)'], credit: '千千结', editions: [
      { edition: '明鈔本（十卷，NCL-05841）', year: '1368/1644', holder: NCL, href: commons('NCL-05841 齊民要術.pdf'), pageCount: 307, credit: '千千结', status: 'planned' },
      { edition: '明萬曆間胡震亨刊《秘冊彙函》本（十卷，NCL-05840）', year: '1573/1620', holder: NCL, href: commons('NCL-05840 齊民要術.pdf'), pageCount: 352, credit: '千千结', status: 'planned' }] },
    { title: '農書', by: '王禎', volumes: '36卷', desc: '元王禎撰農書，分農桑通訣、百穀譜、農器圖譜三部分。', sources: ['#2813 (千千结, 2026-12-19)'], credit: '千千结', editions: [
      { edition: '明嘉靖九年（1530）山東布政司刊本（三十六卷，NCL-05843）', year: '1530', holder: NCL, href: commons('NCL-05843 農書.pdf'), pageCount: 489, credit: '千千结', status: 'planned' }] },
    { title: '氾勝之書', by: '氾勝之', desc: '西漢氾勝之撰農書，原書已佚，今存後人輯本。', sources: ['#2813 (千千结, 2026-12-19)'], credit: '千千结', editions: [] },
    { title: '四民月令', by: '崔寔撰，嚴可均輯', volumes: '1卷', credit: '千千结', sources: ['#2910 (千千结, 2026-12-20)'], desc: '東漢崔寔撰，清嚴可均輯，一卷，按月記農事與民俗。', editions: [
      { edition: '清手稿本（一卷，上海圖書館藏，GJ2300390）', year: '1644/1911', holder: '上海圖書館', href: commons('Shanghai 四民月令一卷.pdf'), pageCount: 4, status: 'planned' }] },
    { title: '耒耜經', by: '陸龜蒙', volumes: '1卷', credit: '千千结', sources: ['#2910 (千千结, 2026-12-20)'], desc: '唐陸龜蒙撰，一卷，記農具形制與耕作方法。', editions: [
      { edition: '明萬曆間（1573–1620）金陵荊山書林刊本（NCL-15275-0076）', year: '1573/1620', holder: NCL, href: commons('NCL-15275-0076 耒耜經.pdf'), pageCount: 4, brief: '索書號213.82 15275-0076；史部政書類農事。', status: 'planned' },
      { edition: '《叢書集成初編》本（民國二十四至二十六年商務印書館排印，與《農說》《沈氏農書》合刊）', year: '1935/1937', holder: '', href: commons('叢書集成初編1468 農說 沈氏農書 耒耜經.djvu'), pageCount: 49, status: 'planned' }] },
    { title: '四時纂要', by: '韓鄂', volumes: '5卷', credit: '千千结', sources: ['#2910 (千千结, 2026-12-20)'], desc: '唐韓鄂撰，五卷，按月記農事。', editions: [
      { edition: '明萬曆十八年（1590）朝鮮刻本（二冊，CADAL02092565–02092566）', year: '1590', holder: '北京大學圖書館', href: commons('CADAL02092565 四時纂要（一）.djvu'), aliases: [commons('CADAL02092566 四時纂要（二）.djvu')], volumes: '2冊', pageCount: 179, brief: '農家類；收入《續修四庫全書》第975冊。', status: 'planned' }] },
    { title: '欽定授時通考', by: '鄂爾泰、張廷玉等', volumes: '78卷', credit: '千千结', sources: ['#2978 (千千结, 2026-12-20)'], desc: '清乾隆七年（1742）勅修大型官修農書，分天時、土宜、穀種、功作、勸課、蓄聚、農餘、蠶桑八門。', editions: [
      { edition: '清乾隆初（1736–1755）江西撫署刊、清末江西書局修補印本（七十八卷，二十四冊，NCL-22070）', year: '1736/1755', holder: NCL, href: commons('NCL-22070 1 欽定授時通考.pdf'), aliases: [commons('NCL-22070 2 欽定授時通考.pdf')], volumes: '24冊', pageCount: 1750, brief: '索書號213.82 22070；維基共享收兩冊PDF。', status: 'planned' }] },
    { title: '植物名實圖考', by: '吳其濬', volumes: '38卷', credit: '千千结', sources: ['#2978 (千千结, 2026-12-20)'], desc: '清道光間吳其濬撰植物圖譜，著錄植物千七百餘種並附工筆插圖。', editions: [
      { edition: '十六冊本（CADAL02095434–02095449）', year: '1848?', holder: '北京大學圖書館', href: commons('CADAL02095434 植物名實圖考（一）.djvu'), aliases: [commons('CADAL02095435 植物名實圖考（二）.djvu'), commons('CADAL02095436 植物名實圖考（三）.djvu'), commons('CADAL02095437 植物名實圖考（四）.djvu'), commons('CADAL02095438 植物名實圖考（五）.djvu'), commons('CADAL02095439 植物名實圖考（六）.djvu'), commons('CADAL02095440 植物名實圖考（七）.djvu'), commons('CADAL02095441 植物名實圖考（八）.djvu'), commons('CADAL02095442 植物名實圖考（九）.djvu'), commons('CADAL02095443 植物名實圖考（十）.djvu'), commons('CADAL02095444 植物名實圖考（十一）.djvu'), commons('CADAL02095445 植物名實圖考（十二）.djvu'), commons('CADAL02095446 植物名實圖考（十三）.djvu'), commons('CADAL02095447 植物名實圖考（十四）.djvu'), commons('CADAL02095448 植物名實圖考（十五）.djvu'), commons('CADAL02095449 植物名實圖考（十六）.djvu')], volumes: '16冊', sources: ['陸應穀序（掃描第9頁）: 道光二十有八年歲次戊申三月'], status: 'planned' },
      { edition: '民國二十五年（1936）上海商務印書館影印本（附《植物名實圖考長編》，CADAL09000977起）', holder: '武漢大學圖書館', href: commons('CADAL09000977 植物名實圖考·（一）.djvu'), volumes: '18冊', status: 'planned' }] },
    { title: '補農書', by: '沈氏撰，張履祥補', volumes: '2卷', credit: '千千结', sources: ['#2978 (千千结, 2026-12-20)'], desc: '明末沈氏《農書》與清初張履祥續補合編，詳記杭嘉湖地區農桑經營。', editions: [
      { edition: '清光緒二十三年（1897）然藜閣刊本', year: '1897', holder: '京都大學附屬圖書館', brief: '目前僅見館藏書目著錄，尚無線上圖像。', status: 'planned' }] },
  ] },
  { key: 'astronomy', works: [
    { title: '玉函山房輯佚書', by: '馬國翰輯', credit: '千千结', sources: ['#3126 (千千结, 2026-12-22)', 'https://zh.wikisource.org/wiki/玉函山房叢書 (維基文庫目錄，2026-12-22查閱)'], desc: '清馬國翰輯佚叢書；子編天文類收張衡《靈憲》《渾儀》。', editions: [
      { edition: 'CADAL掃描本（刊本待考）', year: '1874?', holder: '', href: commons('CADAL02097567 玉函山房輯佚書（一）.djvu'), links: [{ label: '各冊掃描', href: 'https://commons.wikimedia.org/wiki/Category:玉函山房輯佚書' }], sources: ['https://commons.wikimedia.org/wiki/Commons:Library_back_up_project/file_list/CADAL/10 (Wikimedia Commons，2026-12-22查閱)', '匡源序（掃描第7頁）: 同治十有三年秋九月'], status: 'planned' }] },
    { title: '崇玄曆', by: '邊岡', desc: '唐邊岡撰，景福元年曆成，賜名崇玄，亦稱《景福崇玄曆》。', sources: ['#3124 (千千结, 2026-12-22)', '歐陽修、宋祁等，《新唐書》卷三十下〈曆六下〉（維基文庫點校本，2026-12-22核對）: https://zh.wikisource.org/wiki/新唐書/卷030下'], credit: '千千结', editions: [
      { edition: '《新唐書》百衲本二十四史（商務印書館，1936，v.17 no.5）', year: '960/1279', holder: '國立臺灣大學圖書館', href: commons('NTUL-9910008931 新唐書 二百二十五卷 v.17 no.5.pdf'), brief: '未見單行本；文本見《新唐書》卷三十下〈曆六下〉「景福崇玄曆」。', sources: ['Wikimedia Commons，NTUL-9910008931書目（2026-12-22核對）: https://commons.wikimedia.org/wiki/File:NTUL-9910008931_新唐書_二百二十五卷_v.17_no.5.pdf', '同書第一冊牌記（NTUL-9910008927掃描第3頁）: 上海涵芬樓影印中華學藝社借照日本岩崎氏靜嘉文庫藏北宋嘉祐刊本，闕卷以北平圖書館、江安傅氏雙鑑樓藏宋本配補'], credit: '千千结', status: 'planned' }] },
    { title: '周髀算經', by: '趙爽注', volumes: '2卷', desc: '古代天文曆算典籍，述蓋天說與勾股測量；漢趙爽注，北周甄鸞重述，唐李淳風等注釋。', sources: ['#2813 (千千结, 2026-12-19)'], credit: '千千结', editions: [
      { edition: '明趙開美刊本（二卷附音義一卷，NCL-06250）', year: '1368/1644', holder: NCL, href: commons('NCL-06250 周髀算經.pdf'), pageCount: 145, credit: '千千结', status: 'planned' },
      { edition: '四部叢刊初編景南陵徐氏積學齋藏明刊本（二冊）', year: '1368/1644', holder: '', href: commons('Sibu Congkan0388-趙爽-周髀算經-2-1.djvu'), aliases: [commons('Sibu Congkan0389-趙爽-周髀算經-2-2.djvu')], volumes: '2冊', pageCount: 286, credit: '千千结', status: 'planned' }] },
    { title: 'AncientDoc 子部・天文算法類（刻本、活字本、鈔本）', volumes: '8種', desc: '《靈臺儀象志》《御製律呂正義》《天文圖說》《高弧日景表細草》等天文曆算明清刻本、活字本與鈔本。', credit: 'mkpoli', editions: [
      { edition: 'AncientDoc 刻本5種、活字本1種、鈔本2種', holder: 'ByteDance AncientDoc', source: 'ancientdoc-tianwen', status: 'published' }] },
  ] },
  { key: 'mathematics', works: [
    { title: '九章算術', by: '劉徽注', volumes: '9卷', desc: '漢代成書之算學經典，分方田、粟米至勾股九章；魏劉徽注，唐李淳風等注釋。', sources: ['#2813 (千千结, 2026-12-19)'], credit: '千千结', editions: [
      { edition: '四部叢刊初編景上海涵芬樓藏微波榭刊本（三冊）', year: '1736/1795', holder: '', href: commons('Sibu Congkan0390-劉徽-九章算術-3-1.djvu'), aliases: [commons('Sibu Congkan0391-劉徽-九章算術-3-2.djvu'), commons('Sibu Congkan0392-劉徽-九章算術-3-3.djvu')], volumes: '3冊', pageCount: 422, credit: '千千结', sources: ['牌記（掃描第3頁）: 上海涵芬樓景印微波榭本', '微波榭年代據中國國家圖書館《輶軒使者絕代語釋別國方言》書目: 曲阜孔繼涵微波榭清乾隆間刻本（NLC892-312002085598）'], status: 'planned' }] },
    { title: '海島算經', by: '劉徽撰，李淳風等注釋', volumes: '1卷', desc: '三國魏劉徽撰，一卷，重差測望專著，列《算經十書》之一。', sources: ['#2958 (千千结, 2026-12-20)'], credit: '千千结', editions: [
      { edition: '清乾隆四十二年（1777）本（WUL-ni02 00649）', year: '1777', holder: WUL, href: commons('WUL-ni02 00649 海島算經.pdf'), pageCount: 26, credit: '千千结', status: 'planned' }] },
    { title: '孫子算經', by: '李淳風等注釋', volumes: '3卷', desc: '南北朝算學經典，三卷，記籌算與「物不知數」等名題，列《算經十書》之一。', sources: ['#2958 (千千结, 2026-12-20)'], credit: '千千结', editions: [
      { edition: '清武英殿聚珍版（清李銳校，善本書號14855）', year: '1736/1795', holder: NLC, href: commons('NLC892-411999024764-43765 孫子算經.pdf'), pageCount: 56, credit: '千千结', sources: ['中國國家圖書館著錄: 武英殿清乾隆[1736-1795]活字印本'], status: 'planned' }] },
    { title: '張丘建算經', by: '張丘建撰，甄鸞注，李淳風等注釋', volumes: '3卷', desc: '北魏張丘建撰，三卷，以「百雞術」等算題著稱，列《算經十書》之一。', sources: ['#2958 (千千结, 2026-12-20)'], credit: '千千结', editions: [
      { edition: '宋刻本（三卷，GJ2312292）', year: '960/1279', holder: '上海圖書館', href: commons('Shanghai 張丘建算經三卷.pdf'), credit: '千千结', status: 'planned' }] },
    { title: '五曹算經', by: '甄鸞撰，李淳風等注釋', volumes: '5卷', desc: '北周甄鸞撰，五卷，分田曹、兵曹、集曹、倉曹、金曹記實用算法，列《算經十書》之一。', sources: ['#2958 (千千结, 2026-12-20)'], credit: '千千结', editions: [
      { edition: '《四庫全書》本（CADAL06057487）', year: '1782', holder: '北京大學圖書館', href: commons('CADAL06057487 五曹算經·卷一~卷五.djvu'), pageCount: 54, credit: '千千结', sources: ['書前提要（掃描第7頁）: 乾隆四十七年四月恭校上'], status: 'planned' }] },
    { title: '測圓海鏡', by: '李冶', volumes: '12卷', desc: '元李冶撰，十二卷，以天元術論勾股容圓問題。', sources: ['#2959 (千千结, 2026-12-20)'], credit: '千千结', editions: [
      { edition: '《四庫全書》本（四冊，CADAL06057499–06057502）', year: '1781', holder: '浙江大學圖書館', href: commons('CADAL06057499 測圓海鏡·卷一~卷三.djvu'), aliases: [commons('CADAL06057500 測圓海鏡·卷四~卷六.djvu'), commons('CADAL06057501 測圓海鏡·卷七~卷九.djvu'), commons('CADAL06057502 測圓海鏡·卷十~卷十二.djvu')], volumes: '4冊', credit: '千千结', sources: ['書前提要（掃描第7頁）: 乾隆四十六年二月恭校上'], status: 'planned' }] },
    { title: '益古演段', by: '李冶', volumes: '3卷', desc: '元李冶撰，三卷，以條段法配合天元術闡釋方圓相容算題。', sources: ['#2959 (千千结, 2026-12-20)'], credit: '千千结', editions: [
      { edition: '清光緒二十四年（1898）算學書局《古今算學叢書》本（CADAL01020166）', year: '1898', holder: '清華大學圖書館', href: commons('CADAL01020166 古今算學叢書第三·益古演段.djvu'), credit: '千千结', status: 'planned' }] },
    { title: '詳解九章算法', by: '楊輝', volumes: '12卷', desc: '南宋楊輝撰，闡釋《九章算術》並載「開方作法本源」圖等。', sources: ['#2959 (千千结, 2026-12-20)'], credit: '千千结', editions: [
      { edition: '三冊本（CADAL02094041–02094043）', year: '1843?', holder: '北京大學圖書館', href: commons('CADAL02094041 詳解九章算法（一）.djvu'), aliases: [commons('CADAL02094042 詳解九章算法（二）.djvu'), commons('CADAL02094043 詳解九章算法（三）.djvu')], volumes: '3冊', credit: '千千结', sources: ['宜稼堂叢書本；京都大學藏同叢書本見返: 道光壬寅臘月開雕（1843年1月） https://rmda.kulib.kyoto-u.ac.jp/en/item/rb00028658'], status: 'planned' }] },
    { title: '四元玉鑑', by: '朱世傑', volumes: '3卷', desc: '元朱世傑撰，三卷，以四元術解多元高次方程組，中國古代代數學代表作。', sources: ['#2959 (千千结, 2026-12-20)'], credit: '千千结', editions: [
      { edition: '《宛委別藏》第六十九冊《新編四元玉鑑》（江蘇古籍出版社1988影印）', holder: '', href: commons('宛委別藏 069 新編四元玉鑑 (元)朱世傑撰.pdf'), credit: '千千结', status: 'planned' }] },
    { title: '幾何原本', by: '歐幾里得撰，利瑪竇口譯，徐光啟筆受', volumes: '6卷', desc: '明萬曆三十五年（1607）利瑪竇與徐光啟合譯歐幾里得《幾何原本》前六卷。', sources: ['#2959 (千千结, 2026-12-20)'], credit: '千千结', editions: [
      { edition: '明萬曆三十五年（1607）序刊本（卷一至六，四冊，イ16 01173）', year: '1607?', holder: WUL, href: commons('WUL-i16 01173 幾何原本 1.pdf'), aliases: [commons('WUL-i16 01173 幾何原本 2.pdf'), commons('WUL-i16 01173 幾何原本 3.pdf'), commons('WUL-i16 01173 幾何原本 4.pdf')], volumes: '4冊', credit: '千千结', status: 'planned' }] },
    { title: '同文算指', by: '利瑪竇授，李之藻演', volumes: '10卷', desc: '明李之藻據利瑪竇所授西洋筆算法編撰，分前編二卷、通編八卷。', sources: ['#2959 (千千结, 2026-12-20)'], credit: '千千结', editions: [
      { edition: '《廣州大典》影印《海山仙館叢書》本（前編二卷、通編八卷，GZDD050237004）', year: '1849', holder: '', href: commons('GZDD050237004 同文算指前編二卷同文算指通編八卷.pdf'), credit: '千千结', sources: ['書名頁（掃描第1頁）: 道光己酉鐫'], status: 'planned' }] },
    { title: '數理精蘊', by: '允祿、梅穀成、何國宗等奉勅編', volumes: '53卷', desc: '清康熙間官修大型數學全書《御製數理精蘊》，分上編、下編與對數表。', sources: ['#2959 (千千结, 2026-12-20)'], credit: '千千结', editions: [
      { edition: '清光緒八年（1882）刻本（四十冊，NLC892-312001033266）', year: '1882', holder: NLC, href: commons('NLC892-312001033266-280649 御製數理精蘊 第1冊.pdf'), volumes: '40冊', credit: '千千结', brief: '維基共享收全四十冊PDF。', status: 'planned' }] },
  ] },
  { key: 'engineering', works: [
    { title: '天工開物', by: '宋應星', volumes: '3卷', desc: '明宋應星撰，記農業與手工業技術並附插圖。', sources: ['#2813 (千千结, 2026-12-19)'], credit: '千千结', editions: [
      { edition: '明崇禎十年（1637）自刻本（六冊）', year: '1637', holder: NLC, href: commons('NLC892-411999010751-35245 天工開物 第1冊.pdf'), aliases: [commons('NLC892-411999010751-35278 天工開物 第2冊.pdf'), commons('NLC892-411999010751-35275 天工開物 第3冊.pdf'), commons('NLC892-411999010751-35276 天工開物 第4冊.pdf'), commons('NLC892-411999010751-35277 天工開物 第5冊.pdf'), commons('NLC892-411999010751-35279 天工開物 第6冊.pdf'), commons('ZHSY100082 天工開物 明宋應星著 明崇禎十年自刻本.pdf')], links: [{ label: '中國國家圖書館', href: commons('NLC892-411999010751-35245 天工開物 第1冊.pdf') }, { label: '中華再造善本', href: commons('ZHSY100082 天工開物 明宋應星著 明崇禎十年自刻本.pdf') }], volumes: '6冊', pageCount: 245, credit: '千千结', brief: '善本書號04915；半葉九行，行二十一字。', status: 'planned' }] },
    { title: '營造法式', by: '李誡', volumes: '34卷', desc: '北宋李誡奉敕編修之官式建築規範，崇寧二年（1103）刊行。', sources: ['#2813 (千千结, 2026-12-19)'], credit: '千千结', editions: [
      { edition: '影宋朱絲欄鈔本（三十四卷，NCL-04882）', holder: NCL, href: commons('NCL-04882 營造法式.pdf'), pageCount: 639, credit: '千千结', status: 'planned' },
      { edition: '宋元重修刻本', year: '960/1279', holder: NLC, href: commons('NLC892-412004000655-405423 營造法式 三十四卷 宋元重修刻本.pdf'), pageCount: 39, credit: '千千结', brief: '存三十九頁。', status: 'planned' }] },
  ] },
  { key: 'technical', works: [
    { title: '河防通議', by: '瞻思（沙克什）', volumes: '2卷', credit: '千千结', sources: ['#2891 (千千结, 2026-12-20)'], desc: '元瞻思（沙克什）編，二卷，分河議、制度等門類記黃河河防與水利制度。', editions: [
      { edition: '清傳鈔四庫全書本（二卷，二冊，索書號210.531 03972）', year: '1644/1911', holder: NCL, href: commons('NCL-03972 河防通議.pdf'), volumes: '2冊', pageCount: 65, brief: '8行21字，小字雙行，雙欄，白口，單魚尾。', status: 'planned' },
      { edition: '民國間抄本（二卷，一冊，地721/465）', year: '1912/1949', holder: NLC, href: commons('NLC403-312001072391-26448 河防通議 卷一.pdf'), aliases: [commons('NLC403-312001072391-16267 河防通議 卷二.pdf')], volumes: '1冊', pageCount: 53, status: 'planned' }] },
    { title: '中國化學會歐洲支會記錄', volumes: '1冊', desc: '清光緒三十四年（1908）印行之近代早期化學術語與造字史料。', credit: 'MethylOrange', sources: ['#3162 (MethylOrange, 2026-12-06)'], editions: [
      { edition: '清光緒三十四年（1908）印本（一冊）', year: '1908', holder: NLC, href: commons('NLC416-13jh009201-62277 中國化學會歐洲支會記錄.pdf'), pageCount: 70, credit: 'allen', sources: ['#3162 (MethylOrange, 2026-12-06)'], status: 'planned' }] },
    { title: '有機化學命名例', by: '李景鎬譯訂', volumes: '1冊', desc: '清宣統二年（1910）中國化學會歐洲支會印行之有機化學譯名與造字專書，分前後卷並附新譯名列對照表。', credit: 'MethylOrange', sources: ['#3162 (MethylOrange, 2026-12-06)'], editions: [
      { edition: '清宣統二年（1910）中國化學會歐洲支會石印本（一冊）', year: '1910', holder: '上海圖書館', pageCount: 113, credit: 'MethylOrange', brief: '上海圖書館藏書（索書號A541 212 0018 24118），收錄近代早期有機化學術語及大量新造漢字。', sources: ['#3162 (MethylOrange, 2026-12-06)'], status: 'planned' }] },
  ] },
  { key: 'classics', works: [
    { title: '開成石經', volumes: '十二經', desc: '唐開成二年（837）長安國子監刊刻之十二經標準楷書石經。', editions: [
      { edition: '京大人文研石刻拓本整拓', year: '837', stone: '837', holder: '京都大学人文科学研究所', href: 'http://kanji.zinbun.kyoto-u.ac.jp/db-machine/imgsrv/takuhon/t_menu.html', credit: 'Syzygy', brief: '開成石經整拓基準來源；拓本反映明嘉靖地震後石刻現狀。', sources: ['#2365 (Syzygy, 2026-12-15)'], status: 'planned' },
      { edition: '唐開成石經儀禮碑墨拓本（購拓000237）', year: '837', stone: '837', holder: NPM, href: commons('NPM-購拓000237 唐開成石經儀禮碑墨拓本.pdf'), pageCount: 17, status: 'planned' }] },
    { title: '三體石經', desc: '曹魏正始年間（240–248）刻立於洛陽太學之石經（又稱《正始石經》），每字並列古文、小篆、隸書三體。', credit: 'Misura', sources: ['#3163 (Misura, Syzygy, 2026-12-08)'], editions: [
      { edition: '魏三體石經墨拓本尚書傳 一 軸（購拓000441）', year: '240/248', stone: '240/248', holder: NPM, href: commons('NPM-購拓000441 魏三體石經墨拓本尚書傳 一 軸.pdf'), pageCount: 10, credit: 'Misura', sources: ['#3163 (Misura, Syzygy, 2026-12-08)'], status: 'planned' }] },
    { title: '漢石經集存', by: '馬衡', desc: '馬衡輯考東漢熹平石經殘石拓本彙編（1957年科學出版社初版），彙集漢隸石經字形。', credit: 'Misura', sources: ['#3163 (Misura, Syzygy, 2026-12-08)'], editions: [] },
    { title: '孝經', volumes: '1卷（18章）', desc: '儒家論孝道之經典，凡十八章，列為十三經之一。', editions: [
      { edition: '唐開成石經本（唐開成二年（837）刻石，京大人文研石刻拓本TOU1549A–B）', year: '837', stone: '837', holder: '京都大学人文科学研究所', href: 'http://kanji.zinbun.kyoto-u.ac.jp/db-machine/imgsrv/takuhon/type_a/html/tou1549a.html', links: [{ label: '一', href: 'http://kanji.zinbun.kyoto-u.ac.jp/db-machine/imgsrv/takuhon/type_a/html/tou1549a.html' }, { label: '二', href: 'http://kanji.zinbun.kyoto-u.ac.jp/db-machine/imgsrv/takuhon/type_a/html/tou1549b.html' }], credit: 'Syzygy', brief: '唐開成石經本（九經並孝經論語爾雅），楷書上石，供唐代定本字形參照。', sources: ['#2365 (Syzygy, 2026-12-15)'], status: 'planned' },
      { edition: '北宋刻本', year: '960/1127', holder: '', credit: 'Syzygy', sources: ['#1885 (Syzygy)'], status: 'planned' },
      { edition: '永仁五年（1297）寫本《古文孝經》（舊題孔安國傳，一冊，函架番号503.168）', year: '1297', holder: '宮内庁書陵部', href: 'https://db2.sido.keio.ac.jp/kanseki/bib_detail?bibid=044820', iiif: 'https://db2.sido.keio.ac.jp/iiif/manifests/kanseki/044820/044820-001/manifest.json', volumes: '1冊', pageCount: 52, credit: 'Syzygy', brief: '刊寫事項作「永仁5年寫（宋錢塘吳三郎入道）」。', sources: ['submission 1edd6419 (Zhiyu Yuan, 2026-12-18)'], status: 'planned' },
      { edition: '敦煌寫本 P.3382（佚名注）', holder: BNF, credit: 'Syzygy', sources: ['#2740 (Syzygy, 2026-12-18)'], status: 'planned' },
      { edition: '敦煌寫本 P.3428（鄭玄注，與P.2674綴合）', holder: BNF, credit: 'Syzygy', sources: ['#2740 (Syzygy, 2026-12-18)'], status: 'planned' },
      { edition: '敦煌寫本 P.3378＋S.6177（佚名注，綴合卷）', holder: BNF, credit: 'Syzygy', brief: 'S.6177藏British Library。', sources: ['#2740 (Syzygy, 2026-12-18)'], status: 'planned' }] },
    { title: '毛詩詁訓傳', by: '毛亨傳、鄭玄箋', volumes: '20卷', desc: '《詩經》漢毛亨傳、鄭玄箋本，附唐陸德明釋文。', credit: '千千结', editions: [
      { edition: '宋刻本（十冊，索書號09585）', year: '960/1279', holder: NLC, href: commons('NLC892-412004001778-405144 毛詩 二十卷 宋刻本 第1冊.pdf'), aliases: [commons('NLC892-412004001778-405141 毛詩 二十卷 宋刻本 第2冊.pdf'), commons('NLC892-412004001778-405140 毛詩 二十卷 宋刻本 第3冊.pdf'), commons('NLC892-412004001778-405145 毛詩 二十卷 宋刻本 第4冊.pdf'), commons('NLC892-412004001778-405142 毛詩 二十卷 宋刻本 第5冊.pdf'), commons('NLC892-412004001778-405146 毛詩 二十卷 宋刻本 第6冊.pdf'), commons('NLC892-412004001778-405147 毛詩 二十卷 宋刻本 第7冊.pdf'), commons('NLC892-412004001778-405143 毛詩 二十卷 宋刻本 第8冊.pdf'), commons('NLC892-412004001778-405148 毛詩 二十卷 宋刻本 第9冊.pdf'), commons('NLC892-412004001778-405139 毛詩 二十卷 宋刻本 第10冊.pdf')], volumes: '10冊', pageCount: 337, credit: '千千结', brief: '國家珍貴古籍名錄00235；半葉十行，行十七字，小字雙行二十二字，白口，左右雙邊或四周雙邊。', sources: ['#zh (玄晖allen, 2026-12-19)', 'Reference ID: ac5b2313-d4bf-4323-9627-18f498d6bc88-毛诗诂训传 二十卷 宋 09585.zip'], status: 'planned' },
      { edition: '清道光刻本（三十卷）', year: '1821/1850', holder: '天一閣博物院', href: commons('Tianyige-330000-1705-0001069 毛詩故訓傳三十卷 漢毛亨傳 漢毛萇撰 鄭氏詩譜 漢鄭玄箋 清道光刻本.pdf'), pageCount: 369, credit: '千千结', sources: ['submission 633af3a1 (qqj-jj, 2026-12-19)'], status: 'planned' }] },
    { title: '論語', by: '孔子弟子及再傳弟子', volumes: '20篇', desc: '記孔子及其弟子言行，二十篇；四書之一。', sources: ['#2812 (千千结, 2026-12-19)'], credit: '千千结', editions: [
      { edition: '《論語集解》（何晏集解，四部叢刊初編景長沙葉氏觀古堂藏日本正平刊本，二冊）', year: '1364', holder: '', href: commons('Sibu Congkan0037-何晏-論語-2-1.djvu'), aliases: [commons('Sibu Congkan0038-何晏-論語-2-2.djvu')], volumes: '2冊', pageCount: 378, credit: '千千结', sources: ['第二冊卷末（掃描第195頁）: 正平甲辰五月吉日謹誌'], status: 'planned' },
      { edition: '元盱郡覆宋廖氏本《論語集解》（何晏集解，民國二十年故宮博物院影印《天祿琳琅叢書》本，二冊）', year: '1271/1368', holder: '', volumes: '2冊', credit: 'Syzygy', sources: ['#2884 (Syzygy, 2026-12-20)', 'Reference ID: ff708aea-fa38-4587-854d-f3e589855aa6-Files', 'Reference ID: 27352b9f-9040-48b2-86c9-29bcf6d57226-元盱郡覆宋本論語何晏集解（下） 天祿琳琅叢書之一 中華民國二十年故宮博物院影印..djvu'], status: 'planned' }] },
    { title: '孟子', by: '孟軻', volumes: '7篇', desc: '記孟子言行，七篇；四書之一。', sources: ['#2812 (千千结, 2026-12-19)'], credit: '千千结', editions: [
      { edition: '趙岐注本（四部叢刊初編景清內府藏宋刊大字本，三冊）', year: '960/1279', holder: '', href: commons('Sibu Congkan0039-趙岐-孟子-3-1.djvu'), aliases: [commons('Sibu Congkan0040-趙岐-孟子-3-2.djvu'), commons('Sibu Congkan0041-趙岐-孟子-3-3.djvu')], volumes: '3冊', pageCount: 502, credit: '千千结', sources: ['牌記（掃描第3頁）: 上海涵芬樓借清內府藏宋刊本景印'], status: 'planned' },
      { edition: '元盱郡重刊宋廖氏本《孟子趙注》（趙岐注，民國二十年故宮博物院影印《天祿琳琅叢書》本，四冊）', year: '1271/1368', holder: '', volumes: '4冊', credit: 'Syzygy', sources: ['#2884 (Syzygy, 2026-12-20)', 'Reference ID: ff708aea-fa38-4587-854d-f3e589855aa6-Files'], status: 'planned' }] },
    { title: '大學', by: '朱熹章句', volumes: '1卷', desc: '本為《禮記》一篇，宋朱熹分經傳、作章句，列為四書之首。', sources: ['#2812 (千千结, 2026-12-19)'], credit: '千千结', editions: [
      { edition: '《大學章句》一卷或問一卷（明正統十二年（1447）司禮監刊本）', year: '1447', holder: NCL, href: commons('NCL-00788-0001 大學章句.pdf'), pageCount: 75, credit: '千千结', status: 'planned' },
      { edition: '《大學章句》（元至正十六年（1356）翠巖精舍刊本，元王侗箋注）', year: '1356', holder: NCL, href: commons('NCL-00774 大學章句.pdf'), pageCount: 58, credit: '千千结', status: 'planned' }] },
    { title: '中庸', by: '朱熹章句', volumes: '1卷', desc: '本為《禮記》一篇，宋朱熹作章句，列入四書。', sources: ['#2812 (千千结, 2026-12-19)'], credit: '千千结', editions: [
      { edition: '《中庸章句》一卷或問一卷（明正統十二年（1447）司禮監刊本）', year: '1447', holder: NCL, href: commons('NCL-00788-0002 中庸章句.pdf'), pageCount: 117, credit: '千千结', status: 'planned' },
      { edition: '《中庸章句》（元至正十六年（1356）翠巖精舍刊本，元王侗箋注）', year: '1356', holder: NCL, href: commons('NCL-00781 中庸章句.pdf'), pageCount: 89, credit: '千千结', status: 'planned' }] },
    { title: '禮記', by: '戴聖編、鄭玄注', volumes: '49篇', desc: '西漢戴聖編秦漢以前儒家禮論，四十九篇；漢鄭玄注。', sources: ['#2812 (千千结, 2026-12-19)'], credit: '千千结', editions: [
      { edition: '《纂圖互註禮記》（鄭玄注，陸德明音義，四部叢刊初編景上海涵芬樓藏宋刊本，五冊）', year: '960/1279', holder: '', href: commons('Sibu Congkan0020-鄭玄-纂圖互註禮記-5-1.djvu'), aliases: [commons('Sibu Congkan0021-鄭玄-纂圖互註禮記-5-2.djvu'), commons('Sibu Congkan0022-鄭玄-纂圖互註禮記-5-3.djvu'), commons('Sibu Congkan0023-鄭玄-纂圖互註禮記-5-4.djvu'), commons('Sibu Congkan0024-鄭玄-纂圖互註禮記-5-5.djvu')], volumes: '5冊', pageCount: 647, credit: '千千结', status: 'planned' }] },
    { title: '春秋左傳', by: '杜預集解', volumes: '30卷', desc: '《春秋》經與左氏傳合編，晉杜預集解，附唐陸德明釋文。', credit: 'Syzygy', sources: ['#zh (Syzygy, 2026-12-19)'], editions: [
      { edition: '宋刻本（三十卷，附《春秋總要》一卷，三十冊，索書號08641）', year: '960/1279', holder: NLC, href: 'https://guji.nlc.cn/resource/resourceDetail?id=1011115&type=ziyuan', aliases: [commons('ZHSY000042 春秋經傳集解三十卷 (晉)杜預 撰(唐)陸德明 釋文 宋刻本.pdf')], volumes: '30冊', credit: '千千结', brief: '國家珍貴古籍名錄號09926；開本18.7×31.4cm，8行15～16字，小字雙行21字，白口或細黑口，四周雙邊。', sources: ['#3622 (allen, 2026-12-30)', '中國國家圖書館古籍資源庫 id=1011115（國家珍貴古籍名錄09926，索書號08641）'], status: 'planned' },
      { edition: '元相臺岳氏荊谿家塾刻本（三十卷，中華再造善本影印，ZHSY000496）', year: '1271/1368', holder: ZHSY, href: commons('ZHSY000496 春秋經傳集解 三十二冊 晉杜預注 唐陸德明釋文 元相台嶽氏荊溪家塾刻本.pdf'), volumes: '32冊', pageCount: 1315, credit: 'Syzygy', status: 'planned' },
      { edition: '元岳氏荊谿家塾刊本（存卷十六至三十，配明覆岳氏刊本）', year: '1271/1368', holder: '静嘉堂文庫', href: commons('SBL140 春秋經傳集解.pdf'), volumes: '8冊', pageCount: 596, credit: 'Syzygy', status: 'planned' },
      { edition: '明覆刊元相臺岳氏本（三十卷，NCL-00586）', year: '1368/1644', holder: NCL, href: commons('NCL-00586 1 春秋經傳集解.pdf'), aliases: [commons('NCL-00586 2 春秋經傳集解.pdf')], pageCount: 1170, credit: 'Syzygy', status: 'planned' }] },
    { title: '春秋公羊傳', by: '何休解詁', volumes: '11卷', desc: '闡釋《春秋》經義之傳，舊題公羊高傳；漢何休解詁。', sources: ['#2812 (千千结, 2026-12-19)'], credit: '千千结', editions: [
      { edition: '《春秋公羊經傳解詁》（陸德明音義，四部叢刊初編景常熟瞿氏鐵琴銅劍樓藏宋建安餘氏刊本，三冊）', year: '960/1279', holder: '', href: commons('Sibu Congkan0031-何休-春秋公羊經傳解詁-3-1.djvu'), aliases: [commons('Sibu Congkan0032-何休-春秋公羊經傳解詁-3-2.djvu'), commons('Sibu Congkan0033-何休-春秋公羊經傳解詁-3-3.djvu')], volumes: '3冊', pageCount: 419, credit: '千千结', status: 'planned' }] },
    { title: '春秋穀梁傳', by: '范甯集解', volumes: '12卷', desc: '闡釋《春秋》經義之傳，舊題穀梁赤傳；晉范甯集解。', sources: ['#2812 (千千结, 2026-12-19)'], credit: '千千结', editions: [
      { edition: '范甯集解本（陸德明音義，四部叢刊初編景常熟瞿氏鐵琴銅劍樓藏宋建安餘氏刊本，二冊）', year: '960/1279', holder: '', href: commons('Sibu Congkan0034-范甯-春秋穀梁傳-2-1.djvu'), aliases: [commons('Sibu Congkan0035-范甯-春秋穀梁傳-2-2.djvu')], volumes: '2冊', pageCount: 336, credit: '千千结', status: 'planned' }] },
    { title: '仿宋相臺五經', by: '岳濬輯（舊題岳珂）', volumes: '96卷（附考證）', desc: '清乾隆四十八年（1783）武英殿仿刻相臺岳氏本《周易》《尚書》《毛詩》《禮記》《春秋經傳集解》五經，附考證。', credit: 'Syzygy', sources: ['#2852 (Syzygy, 2026-12-19)'], editions: [
      { edition: '清乾隆四十八年（1783）武英殿刻本（五十四冊）', year: '1783', holder: '浙江圖書館', href: commons('ZJLib-631aa107504e722bfaf23b39-1 仿宋相臺五經附考證九十六卷 第1冊.pdf'), aliases: [commons('ZJLib-631aa107504e722bfaf23b39-2 仿宋相臺五經附考證九十六卷 第2冊.pdf'), commons('ZJLib-631aa107504e722bfaf23b39-3 仿宋相臺五經附考證九十六卷 第3冊.pdf'), commons('ZJLib-631aa107504e722bfaf23b39-4 仿宋相臺五經附考證九十六卷 第4冊.pdf'), commons('ZJLib-631aa107504e722bfaf23b39-5 仿宋相臺五經附考證九十六卷 第5冊.pdf'), commons('ZJLib-631aa107504e722bfaf23b39-6 仿宋相臺五經附考證九十六卷 第6冊.pdf'), commons('ZJLib-631aa107504e722bfaf23b39-7 仿宋相臺五經附考證九十六卷 第7冊.pdf'), commons('ZJLib-631aa107504e722bfaf23b39-8 仿宋相臺五經附考證九十六卷 第8冊.pdf'), commons('ZJLib-631aa107504e722bfaf23b39-9 仿宋相臺五經附考證九十六卷 第9冊.pdf'), commons('ZJLib-631aa107504e722bfaf23b39-10 仿宋相臺五經附考證九十六卷 第10冊.pdf'), commons('ZJLib-631aa107504e722bfaf23b39-11 仿宋相臺五經附考證九十六卷 第11冊.pdf'), commons('ZJLib-631aa107504e722bfaf23b39-12 仿宋相臺五經附考證九十六卷 第12冊.pdf'), commons('ZJLib-631aa107504e722bfaf23b39-13 仿宋相臺五經附考證九十六卷 第13冊.pdf'), commons('ZJLib-631aa107504e722bfaf23b39-14 仿宋相臺五經附考證九十六卷 第14冊.pdf'), commons('ZJLib-631aa107504e722bfaf23b39-15 仿宋相臺五經附考證九十六卷 第15冊.pdf'), commons('ZJLib-631aa107504e722bfaf23b39-16 仿宋相臺五經附考證九十六卷 第16冊.pdf'), commons('ZJLib-631aa107504e722bfaf23b39-17 仿宋相臺五經附考證九十六卷 第17冊.pdf'), commons('ZJLib-631aa107504e722bfaf23b39-18 仿宋相臺五經附考證九十六卷 第18冊.pdf'), commons('ZJLib-631aa107504e722bfaf23b39-19 仿宋相臺五經附考證九十六卷 第19冊.pdf'), commons('ZJLib-631aa107504e722bfaf23b39-20 仿宋相臺五經附考證九十六卷 第20冊.pdf'), commons('ZJLib-631aa107504e722bfaf23b39-21 仿宋相臺五經附考證九十六卷 第21冊.pdf'), commons('ZJLib-631aa107504e722bfaf23b39-22 仿宋相臺五經附考證九十六卷 第22冊.pdf'), commons('ZJLib-631aa107504e722bfaf23b39-23 仿宋相臺五經附考證九十六卷 第23冊.pdf'), commons('ZJLib-631aa107504e722bfaf23b39-24 仿宋相臺五經附考證九十六卷 第24冊.pdf'), commons('ZJLib-631aa107504e722bfaf23b39-25 仿宋相臺五經附考證九十六卷 第25冊.pdf'), commons('ZJLib-631aa107504e722bfaf23b39-26 仿宋相臺五經附考證九十六卷 第26冊.pdf'), commons('ZJLib-631aa107504e722bfaf23b39-27 仿宋相臺五經附考證九十六卷 第27冊.pdf'), commons('ZJLib-631aa107504e722bfaf23b39-28 仿宋相臺五經附考證九十六卷 第28冊.pdf'), commons('ZJLib-631aa107504e722bfaf23b39-29 仿宋相臺五經附考證九十六卷 第29冊.pdf'), commons('ZJLib-631aa107504e722bfaf23b39-30 仿宋相臺五經附考證九十六卷 第30冊.pdf'), commons('ZJLib-631aa107504e722bfaf23b39-31 仿宋相臺五經附考證九十六卷 第31冊.pdf'), commons('ZJLib-631aa107504e722bfaf23b39-32 仿宋相臺五經附考證九十六卷 第32冊.pdf'), commons('ZJLib-631aa107504e722bfaf23b39-33 仿宋相臺五經附考證九十六卷 第33冊.pdf'), commons('ZJLib-631aa107504e722bfaf23b39-34 仿宋相臺五經附考證九十六卷 第34冊.pdf'), commons('ZJLib-631aa107504e722bfaf23b39-35 仿宋相臺五經附考證九十六卷 第35冊.pdf'), commons('ZJLib-631aa107504e722bfaf23b39-36 仿宋相臺五經附考證九十六卷 第36冊.pdf'), commons('ZJLib-631aa107504e722bfaf23b39-37 仿宋相臺五經附考證九十六卷 第37冊.pdf'), commons('ZJLib-631aa107504e722bfaf23b39-38 仿宋相臺五經附考證九十六卷 第38冊.pdf'), commons('ZJLib-631aa107504e722bfaf23b39-39 仿宋相臺五經附考證九十六卷 第39冊.pdf'), commons('ZJLib-631aa107504e722bfaf23b39-40 仿宋相臺五經附考證九十六卷 第40冊.pdf'), commons('ZJLib-631aa107504e722bfaf23b39-41 仿宋相臺五經附考證九十六卷 第41冊.pdf'), commons('ZJLib-631aa107504e722bfaf23b39-42 仿宋相臺五經附考證九十六卷 第42冊.pdf'), commons('ZJLib-631aa107504e722bfaf23b39-43 仿宋相臺五經附考證九十六卷 第43冊.pdf'), commons('ZJLib-631aa107504e722bfaf23b39-44 仿宋相臺五經附考證九十六卷 第44冊.pdf'), commons('ZJLib-631aa107504e722bfaf23b39-45 仿宋相臺五經附考證九十六卷 第45冊.pdf'), commons('ZJLib-631aa107504e722bfaf23b39-46 仿宋相臺五經附考證九十六卷 第46冊.pdf'), commons('ZJLib-631aa107504e722bfaf23b39-47 仿宋相臺五經附考證九十六卷 第47冊.pdf'), commons('ZJLib-631aa107504e722bfaf23b39-48 仿宋相臺五經附考證九十六卷 第48冊.pdf'), commons('ZJLib-631aa107504e722bfaf23b39-49 仿宋相臺五經附考證九十六卷 第49冊.pdf'), commons('ZJLib-631aa107504e722bfaf23b39-50 仿宋相臺五經附考證九十六卷 第50冊.pdf'), commons('ZJLib-631aa107504e722bfaf23b39-51 仿宋相臺五經附考證九十六卷 第51冊.pdf'), commons('ZJLib-631aa107504e722bfaf23b39-52 仿宋相臺五經附考證九十六卷 第52冊.pdf'), commons('ZJLib-631aa107504e722bfaf23b39-53 仿宋相臺五經附考證九十六卷 第53冊.pdf'), commons('ZJLib-631aa107504e722bfaf23b39-54 仿宋相臺五經附考證九十六卷 第54冊.pdf')], volumes: '54冊', pageCount: 6426, credit: 'Syzygy', status: 'planned' },
      { edition: '清乾隆四十八年（1783）武英殿刻本（五十五冊）', year: '1783', holder: HYL, href: commons('Harvard drs 17209687 仿宋相臺五經 v.1.pdf'), aliases: [commons('Harvard drs 17209687 仿宋相臺五經 v.2.pdf'), commons('Harvard drs 17209687 仿宋相臺五經 v.3.pdf'), commons('Harvard drs 17209687 仿宋相臺五經 v.4.pdf'), commons('Harvard drs 17209687 仿宋相臺五經 v.5.pdf'), commons('Harvard drs 17209687 仿宋相臺五經 v.6.pdf'), commons('Harvard drs 17209687 仿宋相臺五經 v.7.pdf'), commons('Harvard drs 17209687 仿宋相臺五經 v.8.pdf'), commons('Harvard drs 17209687 仿宋相臺五經 v.9.pdf'), commons('Harvard drs 17209687 仿宋相臺五經 v.10.pdf'), commons('Harvard drs 17209687 仿宋相臺五經 v.11.pdf'), commons('Harvard drs 17209687 仿宋相臺五經 v.12.pdf'), commons('Harvard drs 17209687 仿宋相臺五經 v.13.pdf'), commons('Harvard drs 17209687 仿宋相臺五經 v.14.pdf'), commons('Harvard drs 17209687 仿宋相臺五經 v.15.pdf'), commons('Harvard drs 17209687 仿宋相臺五經 v.16.pdf'), commons('Harvard drs 17209687 仿宋相臺五經 v.17.pdf'), commons('Harvard drs 17209687 仿宋相臺五經 v.18.pdf'), commons('Harvard drs 17209687 仿宋相臺五經 v.19.pdf'), commons('Harvard drs 17209687 仿宋相臺五經 v.20.pdf'), commons('Harvard drs 17209687 仿宋相臺五經 v.21.pdf'), commons('Harvard drs 17209687 仿宋相臺五經 v.22.pdf'), commons('Harvard drs 17209687 仿宋相臺五經 v.23.pdf'), commons('Harvard drs 17209687 仿宋相臺五經 v.24.pdf'), commons('Harvard drs 17209687 仿宋相臺五經 v.25.pdf'), commons('Harvard drs 17209687 仿宋相臺五經 v.26.pdf'), commons('Harvard drs 17209687 仿宋相臺五經 v.27.pdf'), commons('Harvard drs 17209687 仿宋相臺五經 v.28.pdf'), commons('Harvard drs 17209687 仿宋相臺五經 v.29.pdf'), commons('Harvard drs 17209687 仿宋相臺五經 v.30.pdf'), commons('Harvard drs 17209687 仿宋相臺五經 v.31.pdf'), commons('Harvard drs 17209687 仿宋相臺五經 v.32.pdf'), commons('Harvard drs 17209687 仿宋相臺五經 v.33.pdf'), commons('Harvard drs 17209687 仿宋相臺五經 v.34.pdf'), commons('Harvard drs 17209687 仿宋相臺五經 v.35.pdf'), commons('Harvard drs 17209687 仿宋相臺五經 v.36.pdf'), commons('Harvard drs 17209687 仿宋相臺五經 v.37.pdf'), commons('Harvard drs 17209687 仿宋相臺五經 v.38.pdf'), commons('Harvard drs 17209687 仿宋相臺五經 v.39.pdf'), commons('Harvard drs 17209687 仿宋相臺五經 v.40.pdf'), commons('Harvard drs 17209687 仿宋相臺五經 v.41.pdf'), commons('Harvard drs 17209687 仿宋相臺五經 v.42.pdf'), commons('Harvard drs 17209687 仿宋相臺五經 v.43.pdf'), commons('Harvard drs 17209687 仿宋相臺五經 v.44.pdf'), commons('Harvard drs 17209687 仿宋相臺五經 v.45.pdf'), commons('Harvard drs 17209687 仿宋相臺五經 v.46.pdf'), commons('Harvard drs 17209687 仿宋相臺五經 v.47.pdf'), commons('Harvard drs 17209687 仿宋相臺五經 v.48.pdf'), commons('Harvard drs 17209687 仿宋相臺五經 v.49.pdf'), commons('Harvard drs 17209687 仿宋相臺五經 v.50.pdf'), commons('Harvard drs 17209687 仿宋相臺五經 v.51.pdf'), commons('Harvard drs 17209687 仿宋相臺五經 v.52.pdf'), commons('Harvard drs 17209687 仿宋相臺五經 v.53.pdf'), commons('Harvard drs 17209687 仿宋相臺五經 v.54.pdf'), commons('Harvard drs 17209687 仿宋相臺五經 v.55.pdf')], volumes: '55冊', pageCount: 3159, credit: 'Syzygy', status: 'planned' },
      { edition: '清光緒二年（1876）江南書局刻本（三十二冊）', year: '1876', holder: '天津圖書館', href: commons('NLC892-GBZX0301012164-287123 仿宋相臺五經 第1冊.pdf'), aliases: [commons('NLC892-GBZX0301012164-287185 仿宋相臺五經 第2冊.pdf'), commons('NLC892-GBZX0301012164-287186 仿宋相臺五經 第3冊.pdf'), commons('NLC892-GBZX0301012164-287187 仿宋相臺五經 第4冊.pdf'), commons('NLC892-GBZX0301012164-287188 仿宋相臺五經 第5冊.pdf'), commons('NLC892-GBZX0301012164-287246 仿宋相臺五經 第6冊.pdf'), commons('NLC892-GBZX0301012164-287247 仿宋相臺五經 第7冊.pdf'), commons('NLC892-GBZX0301012164-287248 仿宋相臺五經 第8冊.pdf'), commons('NLC892-GBZX0301012164-287307 仿宋相臺五經 第9冊.pdf'), commons('NLC892-GBZX0301012164-287308 仿宋相臺五經 第10冊.pdf'), commons('NLC892-GBZX0301012164-287309 仿宋相臺五經 第11冊.pdf'), commons('NLC892-GBZX0301012164-286357 仿宋相臺五經 第12冊.pdf'), commons('NLC892-GBZX0301012164-286354 仿宋相臺五經 第13冊.pdf'), commons('NLC892-GBZX0301012164-286355 仿宋相臺五經 第14冊.pdf'), commons('NLC892-GBZX0301012164-286356 仿宋相臺五經 第15冊.pdf'), commons('NLC892-GBZX0301012164-286415 仿宋相臺五經 第16冊.pdf'), commons('NLC892-GBZX0301012164-286416 仿宋相臺五經 第17冊.pdf'), commons('NLC892-GBZX0301012164-286417 仿宋相臺五經 第18冊.pdf'), commons('NLC892-GBZX0301012164-286418 仿宋相臺五經 第19冊.pdf'), commons('NLC892-GBZX0301012164-286419 仿宋相臺五經 第20冊.pdf'), commons('NLC892-GBZX0301012164-286470 仿宋相臺五經 第21冊.pdf'), commons('NLC892-GBZX0301012164-286471 仿宋相臺五經 第22冊.pdf'), commons('NLC892-GBZX0301012164-286472 仿宋相臺五經 第23冊.pdf'), commons('NLC892-GBZX0301012164-286525 仿宋相臺五經 第24冊.pdf'), commons('NLC892-GBZX0301012164-286526 仿宋相臺五經 第25冊.pdf'), commons('NLC892-GBZX0301012164-286527 仿宋相臺五經 第26冊.pdf'), commons('NLC892-GBZX0301012164-286523 仿宋相臺五經 第27冊.pdf'), commons('NLC892-GBZX0301012164-286524 仿宋相臺五經 第28冊.pdf'), commons('NLC892-GBZX0301012164-286582 仿宋相臺五經 第29冊.pdf'), commons('NLC892-GBZX0301012164-286583 仿宋相臺五經 第30冊.pdf'), commons('NLC892-GBZX0301012164-286584 仿宋相臺五經 第31冊.pdf'), commons('NLC892-GBZX0301012164-286585 仿宋相臺五經 第32冊.pdf')], volumes: '32冊', pageCount: 2896, credit: 'Syzygy', brief: '翻刻武英殿本。', status: 'planned' }] },
    { title: '尚書大傳', by: '舊題伏生撰、鄭玄注', volumes: '5卷', credit: '千千结', sources: ['#2865 (千千结, 2026-12-19)'], desc: '舊題漢伏生撰、鄭玄注，解釋《尚書》的今文經說，今本為清人輯本。', editions: [
      { edition: '清惠氏紅豆齋抄本（尚書大傳注四卷，補卷五，善本11266）', year: '1644/1911', holder: NLC, href: commons('NLC892-411999019943-226805 尚書大傳注.pdf'), pageCount: 60, brief: '鄭玄撰，清翁方綱校；9行17字，黑口，四周雙邊。', status: 'planned' }] },
    { title: '周易', by: '王弼注、韓康伯注', volumes: '9卷', credit: '千千结', sources: ['#2865 (千千结, 2026-12-19)'], desc: '六十四卦經傳，魏王弼注，晉韓康伯注《繫辭》等傳，附王弼《周易略例》。', editions: [
      { edition: '慶長中古活字印本（九卷，附略例）', year: '1596/1615', holder: '東京大學東洋文化研究所', href: commons('IOC.UTokyo-000773 周易九卷慶長中古活字印本 卷一.pdf'), aliases: [commons('IOC.UTokyo-000774 周易九卷慶長中古活字印本 卷二.pdf'), commons('IOC.UTokyo-000775 周易九卷慶長中古活字印本 卷三.pdf'), commons('IOC.UTokyo-000776 周易九卷慶長中古活字印本 卷四.pdf'), commons('IOC.UTokyo-000777 周易九卷慶長中古活字印本 卷五.pdf'), commons('IOC.UTokyo-000778 周易九卷慶長中古活字印本 卷六.pdf'), commons('IOC.UTokyo-000779 周易九卷慶長中古活字印本 卷七.pdf'), commons('IOC.UTokyo-000780 周易九卷慶長中古活字印本 卷八.pdf'), commons('IOC.UTokyo-000781 周易九卷慶長中古活字印本 卷九.pdf'), commons('IOC.UTokyo-000782 周易九卷慶長中古活字印本 略例序.pdf'), commons('IOC.UTokyo-000783 周易九卷慶長中古活字印本 卷十.pdf')], pageCount: 231, status: 'planned' }] },
    { title: '考工記', desc: '先秦官營手工業技術文獻，西漢時補入《周禮》為〈冬官〉。', sources: ['#2813 (千千结, 2026-12-19)'], credit: '千千结', editions: [
      { edition: '《周禮》鄭玄注本（陸德明音義，四部叢刊初編景長沙葉氏觀古堂藏明翻宋岳氏刊本，六冊）', year: '1368/1644', holder: '', href: commons('Sibu Congkan0009-鄭玄-周禮-6-1.djvu'), aliases: [commons('Sibu Congkan0010-鄭玄-周禮-6-2.djvu'), commons('Sibu Congkan0011-鄭玄-周禮-6-3.djvu'), commons('Sibu Congkan0012-鄭玄-周禮-6-4.djvu'), commons('Sibu Congkan0013-鄭玄-周禮-6-5.djvu'), commons('Sibu Congkan0014-鄭玄-周禮-6-6.djvu')], volumes: '6冊', pageCount: 938, credit: '千千结', brief: '〈冬官考工記〉在書末。', status: 'planned' }] },
    { title: '春秋地名考略', by: '高士奇', volumes: '14卷', credit: 'Syzygy', sources: ['#2403 (Syzygy, 2026-12-15)'], desc: '清高士奇撰，十四卷，考訂《春秋》經傳地名，文瀾閣四庫寫本存錄館閣楷書樣本。', editions: [
      { edition: '清乾隆間寫文瀾閣四庫全書本（卷6–8）', year: '1736/1795', holder: NDL, href: commons('NDL3191995 文瀾閣四庫全書零本 經部 春秋地名考略卷6-8.pdf'), credit: 'Syzygy', sources: ['#2403 (Syzygy, 2026-12-15)'], status: 'planned' }] },
    { title: '韶舞九成樂補', by: '余載', volumes: '1卷', credit: 'Syzygy', sources: ['#2403 (Syzygy, 2026-12-15)'], desc: '元余載撰，一卷，論古樂舞制，文瀾閣四庫寫本存錄館閣楷書樣本。', editions: [
      { edition: '清乾隆間寫文溯閣四庫全書本（一卷）', year: '1736/1795', holder: '九州大学附属図書館', href: commons('KUL202358666 韶舞九成樂補一卷 清乾隆間寫文溯閣四庫全書本.pdf'), credit: 'Syzygy', sources: ['#2403 (Syzygy, 2026-12-15)'], status: 'planned' }] },
    { title: '毛詩講義', by: '林岊', volumes: '12卷（存卷1–2）', credit: 'Syzygy', desc: '南宋林岊撰《詩經》講義，清乾隆間文津閣四庫寫本存錄清代館閣楷書樣本。', editions: [
      { edition: '清乾隆間寫文津閣四庫全書本（卷一至二）', year: '1736/1795', holder: NLC, href: commons('WDL3020-1 毛詩講義卷一至二 清乾隆間寫文津閣四庫全書本.pdf'), credit: 'Syzygy', status: 'planned' }] },
    { title: '周禮', by: '鄭玄注', volumes: '存2卷', credit: '宇宙微光', sources: ['#2909 (宇宙微光, 2026-12-20)'], desc: '儒家三禮之一，漢鄭玄注；靜嘉堂藏南宋蜀大字本存卷九至十。', editions: [
      { edition: '南宋刊蜀大字本（存卷九至十，二冊，SBL004）', year: '1127/1279', holder: '静嘉堂文庫', href: commons('SBL004 周禮.pdf'), volumes: '2冊', pageCount: 72, credit: '宇宙微光', sources: ['#2909 (宇宙微光, 2026-12-20)'], status: 'planned' }] },
    { title: '孟子音義', by: '孫奭', volumes: '2卷', credit: '宇宙微光', sources: ['#2909 (宇宙微光, 2026-12-20)'], desc: '北宋孫奭撰，二卷，專釋《孟子》音切字義。', editions: [
      { edition: '《吉石庵叢書》影印覆宋蜀大字本（二卷，民國六年〔1917〕）', holder: '', href: commons('吉石庵叢書2-4 復宋蜀大字本孟子音義二卷.pdf'), pageCount: 48, credit: '宇宙微光', sources: ['#2909 (宇宙微光, 2026-12-20)'], status: 'planned' }] },
  ] },
  { key: 'histories', works: [
    { title: '漢書', by: '班固', volumes: '100卷', desc: '東漢班固撰紀傳體斷代史，記西漢一代史事。', sources: ['#2796 (千千结, 2026-12-19)'], credit: '千千结', editions: [
      { edition: '敦煌寫本 P.2485（蕭望之傳）', holder: BNF, href: cave17('FRA.BNF.Pel@2485'), credit: 'Syzygy', brief: '顏師古注。', sources: ['#3528 (Syzygy, 2026-12-20)', '潘銘基〈《群書治要》所錄《漢書》及其注解研究〉（成大中文學報68，2020）'], status: 'planned' },
      { edition: '敦煌寫本 P.2513（王莽傳）', holder: BNF, href: cave17('FRA.BNF.Pel@2513'), credit: 'Syzygy', brief: '顏師古注。', sources: ['#3528 (Syzygy, 2026-12-20)', '潘銘基〈《群書治要》所錄《漢書》及其注解研究〉（成大中文學報68，2020）'], status: 'planned' },
      { edition: '敦煌寫本 P.2973（蕭何曹參傳、張良傳）', holder: BNF, href: cave17('FRA.BNF.Pel@2973.1'), credit: 'Syzygy', brief: '王重民定為顏遊秦注。', sources: ['#3528 (Syzygy, 2026-12-20)', '潘銘基〈《群書治要》所錄《漢書》及其注解研究〉（成大中文學報68，2020）'], status: 'planned' },
      { edition: '敦煌寫本 P.3557（刑法志第三）', holder: BNF, href: cave17('FRA.BNF.Pel@3557'), credit: 'Syzygy', brief: '蔡謨集解，與P.3669同卷。', sources: ['#3528 (Syzygy, 2026-12-20)', '潘銘基〈《群書治要》所錄《漢書》及其注解研究〉（成大中文學報68，2020）'], status: 'planned' },
      { edition: '敦煌寫本 P.3669（刑法志）', holder: BNF, href: cave17('FRA.BNF.Pel@3669'), credit: 'Syzygy', brief: '蔡謨集解，與P.3557同卷。', sources: ['#3528 (Syzygy, 2026-12-20)', '潘銘基〈《群書治要》所錄《漢書》及其注解研究〉（成大中文學報68，2020）'], status: 'planned' },
      { edition: '敦煌寫本 P.5009（項羽傳）', holder: BNF, href: cave17('FRA.BNF.Pel@5009'), credit: 'Syzygy', brief: '蔡謨集解。', sources: ['#3528 (Syzygy, 2026-12-20)', '潘銘基〈《群書治要》所錄《漢書》及其注解研究〉（成大中文學報68，2020）'], status: 'planned' },
      { edition: '敦煌寫本 S.20（匡衡傳）', holder: BL, href: cave17('GBR.BL.S@20'), credit: 'Syzygy', brief: '蔡謨集解。', sources: ['#3528 (Syzygy, 2026-12-20)', '潘銘基〈《群書治要》所錄《漢書》及其注解研究〉（成大中文學報68，2020）'], status: 'planned' },
      { edition: '敦煌寫本 S.2053（蕭望之傳）', holder: BL, credit: 'Syzygy', brief: '蔡謨集解。', sources: ['#3528 (Syzygy, 2026-12-20)', '潘銘基〈《群書治要》所錄《漢書》及其注解研究〉（成大中文學報68，2020）'], status: 'planned' },
      { edition: '敦煌寫本 S.10591（王商史丹傅喜傳）', holder: BL, credit: 'Syzygy', sources: ['#3528 (Syzygy, 2026-12-20)', '潘銘基〈《群書治要》所錄《漢書》及其注解研究〉（成大中文學報68，2020）'], status: 'planned' },
      { edition: '敦煌寫本 Дх.3131（天文志）', holder: IOM, credit: 'Syzygy', brief: '或為蔡謨集解。', sources: ['#3528 (Syzygy, 2026-12-20)', '潘銘基〈《群書治要》所錄《漢書》及其注解研究〉（成大中文學報68，2020）'], status: 'planned' },
      { edition: '上野本《揚雄傳》（卷五十七，初唐寫本，國寶）', year: '618/907', holder: '京都国立博物館', href: 'https://emuseum.nich.go.jp/detail?langId=ja&webView=&content_base_id=101356&content_part_id=0', iiif: 'https://emuseum.nich.go.jp/iiifapi/101356000/manifest.json', volumes: '1卷', pageCount: 57, credit: '千千结', brief: '顏師古注本，尾題「楊雄傳第五十七」，天曆二年（948）藤原良佐奧書；館藏番號B甲1113，HNG H14。', status: 'planned' }] },
    { title: '後漢書', by: '范曄撰、李賢注', volumes: '120卷', desc: '南朝宋范曄撰紀傳體斷代史，記東漢史事；唐李賢注紀傳，志三十卷取晉司馬彪《續漢書》，梁劉昭注。', sources: ['#2796 (千千结, 2026-12-19)'], credit: '千千结', editions: [
      { edition: '宋慶元四年（1198）建安黃善夫刻本（國寶，六十冊）', year: '1198', holder: '国立歴史民俗博物館', volumes: '60冊', credit: '千千结', brief: '國寶「宋版後漢書（慶元刊本）」，古典研究會叢書影印（汲古書院，1999–2000）。HNG H31《後漢書光武帝紀》為慶元四年南宋版。', sources: ['#2796 (千千结, 2026-12-19)', 'CiNii BA42093453'], status: 'planned' },
      { edition: '宋慶元四年（1198）建安黃善夫刻本（中華再造善本影印，ZHSY000093）', year: '1198', holder: '北京大學圖書館', href: commons('ZHSY000093 後漢書九十卷志三十卷 (南朝宋)范曄(西晉)司馬彪 撰(唐)李賢(南朝梁)劉昭 注 宋慶元四年建安黃善夫刻本.pdf'), volumes: '60冊', pageCount: 2732, credit: '千千结', status: 'planned' }] },
    { title: '三國志', by: '陳壽撰、裴松之注', volumes: '65卷', desc: '西晉陳壽撰紀傳體史書，記魏、蜀、吳三國史事，南朝宋裴松之作注，為「前四史」之一。', credit: 'Syzygy', editions: [
      { edition: '明南京國子監《二十一史》本（南監本）', holder: HYL, href: commons('Harvard_drs_18213008_三國志_v.1.pdf'), credit: 'Syzygy', brief: '嘉靖以後以宋元舊版修補印行，後經馮夢禎在南京國子監任內校刊；哈佛藏本（DRS 18213008）第一葉見刻工吳廷。', sources: ['#1882 (Syzygy)', '#2439 (Syzygy, 2026-12-15)'], status: 'planned' },
      { edition: '明萬曆間北京國子監刻本（北監本）', year: '1600', holder: NCL, href: commons('NCL-01436 三國志.pdf'), credit: 'Syzygy', brief: '存魏志三十卷，八冊，索書號201.231 01436。', sources: ['#1882 (Syzygy)', '國家圖書館著錄（NCL-01436，Wikimedia Commons）：明萬曆二十八年(1600)北京國子監刊本；版心上方記刊年「萬曆二十八年刊」'], status: 'planned' },
      { edition: '明毛氏汲古閣刻《十七史》本', year: '1644', holder: HYL, href: commons('Harvard drs 17829674 三國志 v.1.pdf'), volumes: '12冊', pageCount: 893, credit: 'Syzygy', sources: ['#1882 (Syzygy)', '刊記（第1冊掃描第4頁）：皇明崇禎十有七年歲在閼逢涒灘如月花朝琴川毛氏開雕', 'Harvard-Yenching Library著錄（DRS 17829674）：明崇禎至清順治間（1628–1661）'], status: 'planned' },
      { edition: '清乾隆四年（1739）武英殿刻《二十四史》本（殿本）', year: '1739', holder: 'Harvard Library', href: 'https://iiif.lib.harvard.edu/manifests/view/drs:24091909', credit: 'Syzygy', brief: '據北監本校刻，並附考證。', sources: ['#1882 (Syzygy)', '#2248 (Syzygy)'], status: 'planned' },
      { edition: '清同治間金陵書局活字本', year: '1867', holder: NLC, href: commons('NLC892-411999000033-306421 三國志 第1冊.pdf'), volumes: '20冊', pageCount: 1943, credit: 'Syzygy', brief: '清末官辦書局本，據南監馮夢禎本排印；傅增湘校並跋。', sources: ['#1882 (Syzygy)', '中國國家圖書館著錄（善本書號00029，Wikimedia Commons）：金陵書局，清同治六年[1867]，活字本'], status: 'planned' },
      { edition: '清五省官書局合刻《二十四史》本（江南書局刻）', year: '1644/1911', holder: '首爾大學奎章閣', href: 'https://kyudb.snu.ac.kr/book/view.do?book_cd=GG43710_00', links: [{ label: '首爾大學奎章閣', href: 'https://kyudb.snu.ac.kr/book/view.do?book_cd=GG43710_00' }, { label: 'HathiTrust', href: 'https://catalog.hathitrust.org/Record/100057428' }], credit: 'Syzygy', brief: '清末官辦書局本，底本為汲古閣本。', sources: ['#1882 (Syzygy)', '#2249 (Syzygy, 2026-12-13)'], status: 'planned' }] },
    { title: '晉書', by: '房玄齡等', volumes: '130卷', desc: '唐房玄齡等奉敕撰紀傳體正史，記兩晉史事，並以載記敘十六國。', sources: ['#zh (千千结, 2026-12-18)', '#2759'], credit: '千千结', editions: [
      { edition: '宋刻本（中華再造善本影印，ZHSY000096）', year: '960/1279', holder: NLC, href: commons('ZHSY000096 晉書一百三十卷 (唐)房玄齡等 撰 宋刻本（卷九十九第九葉，卷一百六第十一葉，卷一百十一第九葉精抄配補）.pdf'), volumes: '36冊', pageCount: 1813, credit: '千千结', brief: '卷九十九第九葉、卷一百六第十一葉、卷一百十一第九葉精抄配補。', status: 'planned' }] },
    { title: '北齊書', by: '李百藥', volumes: '50卷', credit: '千千结', sources: ['#2879 (千千结, 2026-12-20)'], desc: '唐李百藥撰，五十卷，紀傳體斷代史，二十四史之一，記東魏、北齊一朝。', editions: [
      { edition: '南宋前期刊宋元明遞修本（五十卷，八冊）', year: '1127/1279', holder: '静嘉堂文庫', href: commons('SBL032 北齊書.pdf'), volumes: '8冊', pageCount: 738, brief: '南宋前期刊，宋、元、明初至明嘉靖8–10年遞修。', status: 'planned' },
      { edition: '南宋初期刊宋元遞修九行本（五冊，索書號201.2396 01509）', year: '1127/1279', holder: NCL, href: commons('NCL-01509 北齊書.pdf'), volumes: '5冊', pageCount: 249, brief: '九行本。', status: 'planned' }] },
    { title: '梁書', by: '姚思廉', volumes: '56卷', desc: '唐姚思廉撰紀傳體正史，記南朝梁一代史事。', sources: ['#zh (千千结, 2026-12-18)', '#2759'], credit: '千千结', editions: [
      { edition: '宋刻宋元明遞修本（中華再造善本影印，ZHSY000099）', year: '960/1279', holder: '上海圖書館', href: commons('ZHSY000099 梁書五十六卷 (唐)姚思廉 撰 宋刻宋元明遞修本.pdf'), volumes: '10冊', pageCount: 1005, credit: '千千结', status: 'planned' }] },
    { title: '陳書', by: '姚思廉', volumes: '36卷', credit: '宇宙微光', sources: ['#2909 (宇宙微光, 2026-12-20)'], desc: '唐姚思廉撰，三十六卷，紀傳體斷代史，二十四史之一，記南朝陳一朝。', editions: [
      { edition: '宋蜀大字本（南宋前期刊宋元修，三十六卷，十六冊）', year: '1127/1279', holder: '静嘉堂文庫', href: commons('SBL030 陳書.pdf'), volumes: '16冊', pageCount: 594, brief: '宋、元遞修。', status: 'planned' },
      { edition: '宋刻宋元遞修本（三十六卷，十冊，中華再造善本影印，ZHSY000100）', year: '960/1279', holder: NLC, href: commons('ZHSY000100 陳書三十六卷 (唐)姚思廉 撰 宋刻宋元遞修本.pdf'), volumes: '10冊', pageCount: 588, status: 'planned' }] },
    { title: '周書', by: '令狐德棻等', volumes: '50卷', credit: '宇宙微光', sources: ['#2909 (宇宙微光, 2026-12-20)'], desc: '唐令狐德棻等奉敕撰，五十卷，紀傳體斷代史，二十四史之一，記西魏、北周一朝。', editions: [
      { edition: '宋蜀大字本（南宋前期刊宋元明遞修，五十卷，十冊）', year: '1127/1279', holder: '静嘉堂文庫', href: commons('SBL033 周書.pdf'), volumes: '10冊', pageCount: 904, brief: '宋、元、明初至明嘉靖8–10年遞修。', status: 'planned' },
      { edition: '宋刻宋元明遞修本（五十卷，二十四冊，中華再造善本影印，ZHSY000103）', year: '960/1279', holder: '北京大學圖書館', href: commons('ZHSY000103 周書五十卷 (唐)令狐德棻 撰 宋刻宋元明遞修本.pdf'), volumes: '24冊', pageCount: 984, status: 'planned' },
      { edition: '元明遞修本（五十卷，四冊）', year: null, holder: '天一閣博物院', href: commons('Tianyige-330000-1705-0006486 周書五十卷 唐令狐德棻等撰 宋南宋元明遞修本.pdf'), volumes: '4冊', pageCount: 344, status: 'planned' }] },
    { title: '隋書', by: '魏徵等', volumes: '85卷', desc: '唐魏徵等奉敕撰紀傳體正史，記隋代史事；志三十卷原為《五代史志》。', sources: ['#2801 (千千结, 2026-12-19)'], credit: '千千结', editions: [
      { edition: '元大德饒州路儒學刊元明遞修本（二十冊）', year: '1297/1307', holder: '静嘉堂文庫', href: commons('SBL167 隋書.pdf'), volumes: '20冊', pageCount: 1760, credit: '千千结', brief: '元、明正德十年、嘉靖八年及十年遞修。', status: 'planned' }] },
    { title: '南史', by: '李延壽', volumes: '80卷', desc: '唐李延壽撰紀傳體正史，記南朝宋、齊、梁、陳四代史事。', sources: ['#2799 (千千结, 2026-12-19)'], credit: '千千结', editions: [
      { edition: '宋刻本（中華再造善本影印，ZHSY000104）', year: '960/1279', holder: NLC, href: commons('ZHSY000104 南史八十卷 (唐)李延壽 撰 宋刻本.pdf'), volumes: '29冊', pageCount: 1293, credit: '千千结', status: 'planned' }] },
    { title: '北史', by: '李延壽', volumes: '100卷', desc: '唐李延壽撰紀傳體正史，記北魏至隋北方諸朝史事。', sources: ['#zh (千千结, 2026-12-18)', '#2759'], credit: '千千结', editions: [
      { edition: '宋刻本（中華再造善本影印，ZHSY000105）', year: '960/1279', holder: NLC, href: commons('ZHSY000105 北史一百卷 (唐)李延壽 撰 宋刻本.pdf'), volumes: '13冊', pageCount: 983, credit: '千千结', status: 'planned' }] },
    { title: '舊唐書', by: '劉昫等', volumes: '200卷', desc: '後晉劉昫等奉敕修紀傳體正史，記唐代史事。', sources: ['#2799 (千千结, 2026-12-19)'], credit: '千千结', editions: [
      { edition: '明嘉靖十七年（1538）聞人詮吳郡刊本（四十八冊，NCL-01535）', year: '1538', holder: NCL, href: commons('NCL-01535 01 舊唐書.pdf'), aliases: [commons('NCL-01535 02 舊唐書.pdf'), commons('NCL-01535 03 舊唐書.pdf'), commons('NCL-01535 04 舊唐書.pdf'), commons('NCL-01535 05 舊唐書.pdf'), commons('NCL-01535 06 舊唐書.pdf'), commons('NCL-01535 07 舊唐書.pdf'), commons('NCL-01535 08 舊唐書.pdf'), commons('NCL-01535 09 舊唐書.pdf'), commons('NCL-01535 10 舊唐書.pdf'), commons('NCL-01535 11 舊唐書.pdf'), commons('NCL-01535 12 舊唐書.pdf'), commons('NCL-01535 13 舊唐書.pdf'), commons('NCL-01535 14 舊唐書.pdf'), commons('NCL-01535 15 舊唐書.pdf'), commons('NCL-01535 16 舊唐書.pdf'), commons('NCL-01535 17 舊唐書.pdf'), commons('NCL-01535 18 舊唐書.pdf'), commons('NCL-01535 19 舊唐書.pdf'), commons('NCL-01535 20 舊唐書.pdf'), commons('NCL-01535 21 舊唐書.pdf'), commons('NCL-01535 22 舊唐書.pdf')], volumes: '48冊', pageCount: 3207, credit: '千千结', brief: '半葉十四行，行二十六字；前有聞人詮、楊循吉、文徵明序。', status: 'planned' }] },
    { title: '新唐書', by: '歐陽修、宋祁', volumes: '225卷', desc: '北宋歐陽修、宋祁等奉敕重修紀傳體正史，記唐代史事。', sources: ['#2799 (千千结, 2026-12-19)'], credit: '千千结', editions: [
      { edition: '百衲本二十四史（商務印書館，1936，四十冊）', year: '960/1279', holder: '國立臺灣大學圖書館', href: commons('NTUL-9910008927 新唐書 二百二十五卷 v.17 no.1.pdf'), aliases: [commons('NTUL-9910008928 新唐書 二百二十五卷 v.17 no.2.pdf'), commons('NTUL-9910008929 新唐書 二百二十五卷 v.17 no.3.pdf'), commons('NTUL-9910008930 新唐書 二百二十五卷 v.17 no.4.pdf'), commons('NTUL-9910008931 新唐書 二百二十五卷 v.17 no.5.pdf'), commons('NTUL-9910008932 新唐書 二百二十五卷 v.17 no.6.pdf'), commons('NTUL-9910008933 新唐書 二百二十五卷 v.17 no.7.pdf'), commons('NTUL-9910008934 新唐書 二百二十五卷 v.17 no.8.pdf'), commons('NTUL-9910008935 新唐書 二百二十五卷 v.17 no.9.pdf'), commons('NTUL-9910008936 新唐書 二百二十五卷 v.17 no.10.pdf'), commons('NTUL-9910008937 新唐書 二百二十五卷 v.17 no.11.pdf'), commons('NTUL-9910008938 新唐書 二百二十五卷 v.17 no.12.pdf'), commons('NTUL-9910008939 新唐書 二百二十五卷 v.17 no.13.pdf'), commons('NTUL-9910008940 新唐書 二百二十五卷 v.17 no.14.pdf'), commons('NTUL-9910008941 新唐書 二百二十五卷 v.17 no.15.pdf'), commons('NTUL-9910008942 新唐書 二百二十五卷 v.17 no.16.pdf'), commons('NTUL-9910008943 新唐書 二百二十五卷 v.17 no.17.pdf'), commons('NTUL-9910008944 新唐書 二百二十五卷 v.17 no.18.pdf'), commons('NTUL-9910008945 新唐書 二百二十五卷 v.17 no.19.pdf'), commons('NTUL-9910008946 新唐書 二百二十五卷 v.17 no.20.pdf'), commons('NTUL-9910008947 新唐書 二百二十五卷 v.17 no.21.pdf'), commons('NTUL-9910008948 新唐書 二百二十五卷 v.17 no.22.pdf'), commons('NTUL-9910008949 新唐書 二百二十五卷 v.17 no.23.pdf'), commons('NTUL-9910008950 新唐書 二百二十五卷 v.17 no.24.pdf'), commons('NTUL-9910008951 新唐書 二百二十五卷 v.17 no.25.pdf'), commons('NTUL-9910008952 新唐書 二百二十五卷 v.17 no.26.pdf'), commons('NTUL-9910008953 新唐書 二百二十五卷 v.17 no.27.pdf'), commons('NTUL-9910008954 新唐書 二百二十五卷 v.17 no.28.pdf'), commons('NTUL-9910008955 新唐書 二百二十五卷 v.17 no.29.pdf'), commons('NTUL-9910008956 新唐書 二百二十五卷 v.17 no.30.pdf'), commons('NTUL-9910008957 新唐書 二百二十五卷 v.17 no.31.pdf'), commons('NTUL-9910008958 新唐書 二百二十五卷 v.17 no.32.pdf'), commons('NTUL-9910008959 新唐書 二百二十五卷 v.17 no.33.pdf'), commons('NTUL-9910008960 新唐書 二百二十五卷 v.17 no.34.pdf'), commons('NTUL-9910008961 新唐書 二百二十五卷 v.17 no.35.pdf'), commons('NTUL-9910008962 新唐書 二百二十五卷 v.17 no.36.pdf'), commons('NTUL-9910008963 新唐書 二百二十五卷 v.17 no.37.pdf'), commons('NTUL-9910008964 新唐書 二百二十五卷 v.17 no.38.pdf'), commons('NTUL-9910008965 新唐書 二百二十五卷 v.17 no.39.pdf'), commons('NTUL-9910008966 新唐書 二百二十五卷 v.17 no.40.pdf')], volumes: '40冊', pageCount: 6563, credit: '千千结', sources: ['牌記（掃描第3頁）: 上海涵芬樓影印中華學藝社借照日本岩崎氏靜嘉文庫藏北宋嘉祐刊本，闕卷以北平圖書館、江安傅氏雙鑑樓藏宋本配補'], status: 'planned' }] },
    { title: '舊五代史', by: '薛居正等', volumes: '150卷（存卷1–2）', credit: 'Syzygy', desc: '北宋薛居正等奉敕撰五代紀傳體正史，清乾隆間自《永樂大典》輯佚成書，文津閣四庫寫本存錄清代館閣楷書樣本。', editions: [
      { edition: '清乾隆間寫文津閣四庫全書本（卷一至二）', year: '1736/1795', holder: NLC, href: commons('WDL3020-2 舊五代史卷一至二 清乾隆間寫文津閣四庫全書本.pdf'), credit: 'Syzygy', status: 'planned' }] },
    { title: '宋史', by: '脫脫等', volumes: '496卷', desc: '元脫脫等奉敕修紀傳體正史，記宋代史事，為二十四史中卷帙最多者。', sources: ['#2799 (千千结, 2026-12-19)'], credit: '千千结', editions: [
      { edition: '中華再造善本金元編影印本（六十三冊，ZHSY000547）', year: '1346', holder: ZHSY, href: commons('ZHSY000547 宋史 六十三冊 元脫脫等撰1.pdf'), aliases: [commons('ZHSY000547 宋史 六十三冊 元脫脫等撰2.pdf')], volumes: '63冊', pageCount: 2841, credit: '千千结', sources: ['牌記（掃描第4頁）: 據中國國家圖書館藏元至正六年江浙等處行中書省刻本影印'], status: 'planned' },
      { edition: '元至正六年（1346）江浙等處行中書省刻本（存十六卷，A01172）', part: '宗室世系表（卷234）', year: '1346', holder: NLC, href: commons('NLC892-412004000420-216067 宋史 第7冊.pdf'), volumes: '全11冊', pageCount: 27, credit: '黄俊亮', brief: '宗室世系表二十（表卷第二十五）在第7冊。10行22字，小字雙行同，細黑口，四周雙邊。', sources: ['#zh (黄俊亮, 2026-12-29)'], status: 'planned' },
      { edition: '朝鮮刊本（請求番号 史017-0001）', part: '宗室世系表', year: '1392/1897', holder: NAJ, href: commons('NAJDA-史017-0001 宋史 表第4-6.pdf'), links: [{ label: '卷213–215', href: commons('NAJDA-史017-0001 宋史 表第4-6.pdf') }, { label: '卷216–219', href: commons('NAJDA-史017-0001 宋史 表第7-10.pdf') }, { label: '卷220–223', href: commons('NAJDA-史017-0001 宋史 表第11-14.pdf') }, { label: '卷224–226', href: commons('NAJDA-史017-0001 宋史 表第15-17.pdf') }, { label: '卷230–232', href: commons('NAJDA-史017-0001 宋史 表第21-23.pdf') }, { label: '卷233–235', href: commons('NAJDA-史017-0001 宋史 表第24-26.pdf') }, { label: '卷236–238', href: commons('NAJDA-史017-0001 宋史 表第27-29.pdf') }, { label: '卷239–241', href: commons('NAJDA-史017-0001 宋史 表第30-32.pdf') }], volumes: '全136冊', pageCount: 912, credit: '黄俊亮', brief: '內閣文庫著錄「刊本，朝鮮」，豊後佐伯藩主毛利高標獻上本。宗室世系表為表第六至三十二（卷二百十五至二百四十一），首冊併收宰輔表四、五。卷二百二十七至二百二十九為抄配，不收。', sources: ['#zh (黄俊亮, 2026-12-25)', '#zh (黄俊亮, 2026-12-29)'], status: 'planned' },
      { edition: '《永樂大典》卷13017–13020引《宋史》（明嘉靖重錄本）', part: '宗室', year: '1522/1566', holder: `${NLC}、${NPM}、東洋文庫`, href: commons('永樂大典13017.pdf'), links: [{ label: '卷13017', href: commons('永樂大典13017.pdf') }, { label: '卷13018', href: commons('永樂大典13018.pdf') }, { label: '卷13019', href: commons('永樂大典13019.pdf') }, { label: '卷13020', href: commons('永樂大典 13020.pdf') }], volumes: '4卷', pageCount: 159, credit: '黄俊亮', brief: '一送韻「宋」字宗室十八至二十一。卷13017–13019為影印本黑白掃描，卷13020為故宮藏原件彩色掃描；卷13019分藏中國國家圖書館與東洋文庫。', sources: ['#zh (黄俊亮, 2026-12-25)', 'zh.wikipedia.org 永樂大典存目列表'], status: 'planned' },
      { edition: '明成化十六年（1480）兩廣巡撫朱英刊嘉靖間南監修補本（01592）', part: '宗室世系表（卷227–228）', year: '1480', holder: NCL, href: commons('NCL-01592 34 宋史.pdf'), volumes: '全120冊', pageCount: 288, credit: '黄俊亮', brief: '宗室世系表十三、十四在第34檔，自第154頁起；檔內另有前後諸卷，並雜嘉靖補刊葉。', sources: ['#zh (黄俊亮, 2026-12-25)'], status: 'planned' }] },
    { title: '金史', by: '脫脫等', volumes: '135卷', desc: '元脫脫等奉敕修紀傳體正史，記金朝史事。', sources: ['#zh (千千结, 2026-12-18)', '#2759'], credit: '千千结', editions: [
      { edition: '元至正五年（1345）江浙等處行中書省刻本（中華再造善本影印，ZHSY000548）', year: '1345', holder: ZHSY, href: commons('ZHSY000548 金史 元至正五年江浙等處行中書省刻本.pdf'), pageCount: 1143, credit: '千千结', status: 'planned' }] },
    { title: '元史', by: '宋濂等', volumes: '210卷（目錄2卷）', credit: '千千结', sources: ['#zh (千千结, 2026-12-20)'], desc: '明宋濂等奉敕撰，二百一十卷，紀傳體斷代史，記元代史事，二十四史之一。', editions: [
      { edition: '明洪武三年（1370）內府刻本（中華再造善本影印，ZHSY100511）', year: '1370', holder: ZHSY, href: commons('ZHSY100511 元史 明宋濂等撰 明洪武三年內府刻本1.pdf'), aliases: [commons('ZHSY100511 元史 明宋濂等撰 明洪武三年內府刻本2.pdf')], volumes: '2冊', pageCount: 4413, status: 'planned' },
      { edition: '明洪武刻本（存一冊，善0573）', year: '1368/1398', holder: '天一閣博物院', href: commons('Tianyige-330000-1705-0006494 元史二百十卷目錄二卷 明宋濂 王禕等修 明洪武刻本.pdf'), pageCount: 499, brief: '天一閣原藏。', status: 'planned' },
      { edition: '清光緒二十九年（1903）五洲同文書局石印本（二十四史本，五十一冊）', year: '1903', holder: '清華大學圖書館', href: commons('CADAL01027890 二十四史·元史.djvu'), aliases: [...Array.from({ length: 50 }, (_, i) => commons(`CADAL0${1027890 + i + 1} 二十四史·元史.djvu`))], volumes: '51冊', pageCount: 8812, status: 'planned' },
      { edition: '《四庫全書》本（二百十卷，七十四冊）', year: '1789', holder: '浙江大學圖書館', href: commons('CADAL06056871 元史·卷一~卷二.djvu'), aliases: [commons('CADAL06056872 元史·卷三~卷五.djvu'), commons('CADAL06056873 元史·卷六~卷八.djvu'), commons('CADAL06056874 元史·卷九~卷十.djvu'), commons('CADAL06056875 元史·卷十一~卷十三.djvu'), commons('CADAL06056876 元史·卷十四~卷十六.djvu'), commons('CADAL06056877 元史·卷十七~卷十九.djvu'), commons('CADAL06056878 元史·卷二十~卷二十一.djvu'), commons('CADAL06056879 元史·卷二十二~卷二十三.djvu'), commons('CADAL06056880 元史·卷二十四~卷二十五.djvu'), commons('CADAL06056881 元史·卷二十七~卷二十九.djvu'), commons('CADAL06056882 元史·卷三十~卷三十二.djvu'), commons('CADAL06056883 元史·卷三十三~卷三十四.djvu'), commons('CADAL06056884 元史·卷三十五~卷三十八.djvu'), commons('CADAL06056885 元史·卷三十九~卷四十一.djvu'), commons('CADAL06056886 元史·卷四十二~卷四十四.djvu'), commons('CADAL06056887 元史·卷四十五~卷四十六.djvu'), commons('CADAL06056888 元史·卷四十七~卷四十八.djvu'), commons('CADAL06056889 元史·卷四十九~卷五十.djvu'), commons('CADAL06056890 元史·卷五十一~卷五十二.djvu'), commons('CADAL06056891 元史·卷五十三~卷五十四.djvu'), commons('CADAL06056892 元史·卷五十五~卷五十六.djvu'), commons('CADAL06056893 元史·卷五十七~卷五十八.djvu'), commons('CADAL06056894 元史·卷五十九~卷六十.djvu'), commons('CADAL06056895 元史·卷六十一~卷六十二.djvu'), commons('CADAL06056896 元史·卷六十三~卷六十四.djvu'), commons('CADAL06056897 元史·卷六十五~卷六十六.djvu'), commons('CADAL06056898 元史·卷六十七~卷六十九.djvu'), commons('CADAL06056899 元史·卷七十~卷七十二.djvu'), commons('CADAL06056900 元史·卷七十三~卷七十四.djvu'), commons('CADAL06056901 元史·卷七十五~卷七十六.djvu'), commons('CADAL06056902 元史·卷七十七~卷七十九.djvu'), commons('CADAL06056903 元史·卷八十~卷八十二.djvu'), commons('CADAL06056904 元史·卷八十三~卷八十四.djvu'), commons('CADAL06056905 元史·卷八十五~卷八十六.djvu'), commons('CADAL06056906 元史·卷八十七~卷八十八.djvu'), commons('CADAL06056907 元史·卷八十九~卷九十.djvu'), commons('CADAL06056908 元史·卷九十一~卷九十三.djvu'), commons('CADAL06056909 元史·卷九十四~卷九十五.djvu'), commons('CADAL06056910 元史·卷九十六~卷九十七.djvu'), commons('CADAL06056911 元史·卷九十八~卷九十九.djvu'), commons('CADAL06056912 元史·卷一百~卷一百一.djvu'), commons('CADAL06056913 元史·卷一百二~卷一百三.djvu'), commons('CADAL06056914 元史·卷一百四~卷一百五.djvu'), commons('CADAL06056915 元史·卷一百六~卷一百十.djvu'), commons('CADAL06056916 元史·卷一百十一~卷一百十三.djvu'), commons('CADAL06056917 元史·卷一百十四~卷一百十八.djvu'), commons('CADAL06056918 元史·卷一百十九~卷一百二十一.djvu'), commons('CADAL06056919 元史·卷一百二十二~卷一百二十四.djvu'), commons('CADAL06056920 元史·卷一百二十五~卷一百二十七.djvu'), commons('CADAL06056921 元史·卷一百二十八~卷一百三十.djvu'), commons('CADAL06056922 元史·卷一百三十一~卷一百三十四.djvu'), commons('CADAL06056923 元史·卷一百三十五~卷一百三十七.djvu'), commons('CADAL06056924 元史·卷一百三十八~卷一百四十.djvu'), commons('CADAL06056925 元史·卷一百四十一~卷一百四十六.djvu'), commons('CADAL06056926 元史·卷一百四十七~卷一百四十八.djvu'), commons('CADAL06056927 元史·卷一百四十九~卷一百五十.djvu'), commons('CADAL06056928 元史·卷一百五十一~卷一百五十三.djvu'), commons('CADAL06056929 元史·卷一百五十四~卷一百五十六.djvu'), commons('CADAL06056930 元史·卷一百五十七~卷一百五十九.djvu'), commons('CADAL06056931 元史·卷一百六十~卷一百六十二.djvu'), commons('CADAL06056932 元史·卷一百六十三~卷一百六十五.djvu'), commons('CADAL06056933 元史·卷一百六十六~卷一百六十八.djvu'), commons('CADAL06056934 元史·卷一百六十九~卷一百七十二.djvu'), commons('CADAL06056935 元史·卷一百七十三~卷一百七十五.djvu'), commons('CADAL06056936 元史·卷一百七十六~卷一百七十八.djvu'), commons('CADAL06056937 元史·卷一百七十九~卷一百八十二.djvu'), commons('CADAL06056938 元史·卷一百八十三~卷一百八十六.djvu'), commons('CADAL06056939 元史·卷一百八十七~卷一百八十九.djvu'), commons('CADAL06056940 元史·卷一百九十~卷一百九十三.djvu'), commons('CADAL06056941 元史·卷一百九十四~卷一百九十七.djvu'), commons('CADAL06056942 元史·卷一百九十八~卷二百一.djvu'), commons('CADAL06056943 元史·卷二百二~卷二百五.djvu'), commons('CADAL06056944 元史·卷二百六~卷二百十.djvu')], volumes: '74冊', pageCount: 11227, brief: '四庫全書史部，掃描分七十四冊。', sources: ['書前提要（掃描第14頁）: 乾隆五十四年正月恭校上'], status: 'planned' }] },
    { title: '明史', by: '張廷玉等', volumes: '332卷（目錄4卷）', desc: '清張廷玉等奉敕修紀傳體正史，記明代史事。', sources: ['#2800 (千千结, 2026-12-19)'], credit: '千千结', editions: [
      { edition: '影印清乾隆武英殿本（商務印書館，1916，一百十二冊）', year: '1736/1795', holder: NLC, href: commons('NLC016-HWRB201817024-2418 明史 三百三十二卷目錄四卷 第1冊.pdf'), aliases: [commons('NLC016-HWRB201817024-2471 明史 三百三十二卷目錄四卷 第2冊.pdf'), commons('NLC016-HWRB201817024-2430 明史 三百三十二卷目錄四卷 第3冊.pdf'), commons('NLC016-HWRB201817024-2382 明史 三百三十二卷目錄四卷 第4冊.pdf'), commons('NLC016-HWRB201817024-2405 明史 三百三十二卷目錄四卷 第5冊.pdf'), commons('NLC016-HWRB201817024-2432 明史 三百三十二卷目錄四卷 第6冊.pdf'), commons('NLC016-HWRB201817024-2487 明史 三百三十二卷目錄四卷 第7冊.pdf'), commons('NLC016-HWRB201817024-2395 明史 三百三十二卷目錄四卷 第8冊.pdf'), commons('NLC016-HWRB201817024-2459 明史 三百三十二卷目錄四卷 第9冊.pdf'), commons('NLC016-HWRB201817024-2431 明史 三百三十二卷目錄四卷 第10冊.pdf'), commons('NLC016-HWRB201817024-2473 明史 三百三十二卷目錄四卷 第11冊.pdf'), commons('NLC016-HWRB201817024-2425 明史 三百三十二卷目錄四卷 第12冊.pdf'), commons('NLC016-HWRB201817024-2469 明史 三百三十二卷目錄四卷 第13冊.pdf'), commons('NLC016-HWRB201817024-2486 明史 三百三十二卷目錄四卷 第14冊.pdf'), commons('NLC016-HWRB201817024-2492 明史 三百三十二卷目錄四卷 第15冊.pdf'), commons('NLC016-HWRB201817024-2453 明史 三百三十二卷目錄四卷 第16冊.pdf'), commons('NLC016-HWRB201817024-2417 明史 三百三十二卷目錄四卷 第17冊.pdf'), commons('NLC016-HWRB201817024-2423 明史 三百三十二卷目錄四卷 第18冊.pdf'), commons('NLC016-HWRB201817024-2414 明史 三百三十二卷目錄四卷 第19冊.pdf'), commons('NLC016-HWRB201817024-2441 明史 三百三十二卷目錄四卷 第20冊.pdf'), commons('NLC016-HWRB201817024-2490 明史 三百三十二卷目錄四卷 第21冊.pdf'), commons('NLC016-HWRB201817024-2394 明史 三百三十二卷目錄四卷 第22冊.pdf'), commons('NLC016-HWRB201817024-2413 明史 三百三十二卷目錄四卷 第23冊.pdf'), commons('NLC016-HWRB201817024-2410 明史 三百三十二卷目錄四卷 第24冊.pdf'), commons('NLC016-HWRB201817024-2466 明史 三百三十二卷目錄四卷 第25冊.pdf'), commons('NLC016-HWRB201817024-2479 明史 三百三十二卷目錄四卷 第26冊.pdf'), commons('NLC016-HWRB201817024-2465 明史 三百三十二卷目錄四卷 第27冊.pdf'), commons('NLC016-HWRB201817024-2452 明史 三百三十二卷目錄四卷 第28冊.pdf'), commons('NLC016-HWRB201817024-2401 明史 三百三十二卷目錄四卷 第29冊.pdf'), commons('NLC016-HWRB201817024-2462 明史 三百三十二卷目錄四卷 第30冊.pdf'), commons('NLC016-HWRB201817024-2483 明史 三百三十二卷目錄四卷 第31冊.pdf'), commons('NLC016-HWRB201817024-2437 明史 三百三十二卷目錄四卷 第32冊.pdf'), commons('NLC016-HWRB201817024-2407 明史 三百三十二卷目錄四卷 第33冊.pdf'), commons('NLC016-HWRB201817024-2397 明史 三百三十二卷目錄四卷 第34冊.pdf'), commons('NLC016-HWRB201817024-2400 明史 三百三十二卷目錄四卷 第35冊.pdf'), commons('NLC016-HWRB201817024-2389 明史 三百三十二卷目錄四卷 第36冊.pdf'), commons('NLC016-HWRB201817024-2381 明史 三百三十二卷目錄四卷 第37冊.pdf'), commons('NLC016-HWRB201817024-2435 明史 三百三十二卷目錄四卷 第38冊.pdf'), commons('NLC016-HWRB201817024-2476 明史 三百三十二卷目錄四卷 第39冊.pdf'), commons('NLC016-HWRB201817024-2384 明史 三百三十二卷目錄四卷 第40冊.pdf'), commons('NLC016-HWRB201817024-2478 明史 三百三十二卷目錄四卷 第41冊.pdf'), commons('NLC016-HWRB201817024-2426 明史 三百三十二卷目錄四卷 第42冊.pdf'), commons('NLC016-HWRB201817024-2488 明史 三百三十二卷目錄四卷 第43冊.pdf'), commons('NLC016-HWRB201817024-2468 明史 三百三十二卷目錄四卷 第44冊.pdf'), commons('NLC016-HWRB201817024-2416 明史 三百三十二卷目錄四卷 第45冊.pdf'), commons('NLC016-HWRB201817024-2443 明史 三百三十二卷目錄四卷 第46冊.pdf'), commons('NLC016-HWRB201817024-2442 明史 三百三十二卷目錄四卷 第47冊.pdf'), commons('NLC016-HWRB201817024-2444 明史 三百三十二卷目錄四卷 第48冊.pdf'), commons('NLC016-HWRB201817024-2404 明史 三百三十二卷目錄四卷 第49冊.pdf'), commons('NLC016-HWRB201817024-2406 明史 三百三十二卷目錄四卷 第50冊.pdf'), commons('NLC016-HWRB201817024-2427 明史 三百三十二卷目錄四卷 第51冊.pdf'), commons('NLC016-HWRB201817024-2491 明史 三百三十二卷目錄四卷 第52冊.pdf'), commons('NLC016-HWRB201817024-2415 明史 三百三十二卷目錄四卷 第53冊.pdf'), commons('NLC016-HWRB201817024-2464 明史 三百三十二卷目錄四卷 第54冊.pdf'), commons('NLC016-HWRB201817024-2484 明史 三百三十二卷目錄四卷 第55冊.pdf'), commons('NLC016-HWRB201817024-2434 明史 三百三十二卷目錄四卷 第56冊.pdf'), commons('NLC016-HWRB201817024-2411 明史 三百三十二卷目錄四卷 第57冊.pdf'), commons('NLC016-HWRB201817024-2482 明史 三百三十二卷目錄四卷 第58冊.pdf'), commons('NLC016-HWRB201817024-2439 明史 三百三十二卷目錄四卷 第59冊.pdf'), commons('NLC016-HWRB201817024-2477 明史 三百三十二卷目錄四卷 第60冊.pdf'), commons('NLC016-HWRB201817024-2391 明史 三百三十二卷目錄四卷 第61冊.pdf'), commons('NLC016-HWRB201817024-2429 明史 三百三十二卷目錄四卷 第62冊.pdf'), commons('NLC016-HWRB201817024-2448 明史 三百三十二卷目錄四卷 第63冊.pdf'), commons('NLC016-HWRB201817024-2422 明史 三百三十二卷目錄四卷 第64冊.pdf'), commons('NLC016-HWRB201817024-2383 明史 三百三十二卷目錄四卷 第65冊.pdf'), commons('NLC016-HWRB201817024-2387 明史 三百三十二卷目錄四卷 第66冊.pdf'), commons('NLC016-HWRB201817024-2388 明史 三百三十二卷目錄四卷 第67冊.pdf'), commons('NLC016-HWRB201817024-2420 明史 三百三十二卷目錄四卷 第68冊.pdf'), commons('NLC016-HWRB201817024-2440 明史 三百三十二卷目錄四卷 第69冊.pdf'), commons('NLC016-HWRB201817024-2467 明史 三百三十二卷目錄四卷 第70冊.pdf'), commons('NLC016-HWRB201817024-2392 明史 三百三十二卷目錄四卷 第71冊.pdf'), commons('NLC016-HWRB201817024-2398 明史 三百三十二卷目錄四卷 第72冊.pdf'), commons('NLC016-HWRB201817024-2461 明史 三百三十二卷目錄四卷 第73冊.pdf'), commons('NLC016-HWRB201817024-2481 明史 三百三十二卷目錄四卷 第74冊.pdf'), commons('NLC016-HWRB201817024-2458 明史 三百三十二卷目錄四卷 第75冊.pdf'), commons('NLC016-HWRB201817024-2386 明史 三百三十二卷目錄四卷 第76冊.pdf'), commons('NLC016-HWRB201817024-2393 明史 三百三十二卷目錄四卷 第77冊.pdf'), commons('NLC016-HWRB201817024-2449 明史 三百三十二卷目錄四卷 第78冊.pdf'), commons('NLC016-HWRB201817024-2457 明史 三百三十二卷目錄四卷 第79冊.pdf'), commons('NLC016-HWRB201817024-2480 明史 三百三十二卷目錄四卷 第80冊.pdf'), commons('NLC016-HWRB201817024-2412 明史 三百三十二卷目錄四卷 第81冊.pdf'), commons('NLC016-HWRB201817024-2390 明史 三百三十二卷目錄四卷 第82冊.pdf'), commons('NLC016-HWRB201817024-2447 明史 三百三十二卷目錄四卷 第83冊.pdf'), commons('NLC016-HWRB201817024-2399 明史 三百三十二卷目錄四卷 第84冊.pdf'), commons('NLC016-HWRB201817024-2446 明史 三百三十二卷目錄四卷 第85冊.pdf'), commons('NLC016-HWRB201817024-2424 明史 三百三十二卷目錄四卷 第86冊.pdf'), commons('NLC016-HWRB201817024-2428 明史 三百三十二卷目錄四卷 第87冊.pdf'), commons('NLC016-HWRB201817024-2474 明史 三百三十二卷目錄四卷 第88冊.pdf'), commons('NLC016-HWRB201817024-2451 明史 三百三十二卷目錄四卷 第89冊.pdf'), commons('NLC016-HWRB201817024-2456 明史 三百三十二卷目錄四卷 第90冊.pdf'), commons('NLC016-HWRB201817024-2421 明史 三百三十二卷目錄四卷 第91冊.pdf'), commons('NLC016-HWRB201817024-2475 明史 三百三十二卷目錄四卷 第92冊.pdf'), commons('NLC016-HWRB201817024-2402 明史 三百三十二卷目錄四卷 第93冊.pdf'), commons('NLC016-HWRB201817024-2385 明史 三百三十二卷目錄四卷 第94冊.pdf'), commons('NLC016-HWRB201817024-2470 明史 三百三十二卷目錄四卷 第95冊.pdf'), commons('NLC016-HWRB201817024-2436 明史 三百三十二卷目錄四卷 第96冊.pdf'), commons('NLC016-HWRB201817024-2472 明史 三百三十二卷目錄四卷 第97冊.pdf'), commons('NLC016-HWRB201817024-2396 明史 三百三十二卷目錄四卷 第98冊.pdf'), commons('NLC016-HWRB201817024-2485 明史 三百三十二卷目錄四卷 第99冊.pdf'), commons('NLC016-HWRB201817024-2489 明史 三百三十二卷目錄四卷 第100冊.pdf'), commons('NLC016-HWRB201817024-2463 明史 三百三十二卷目錄四卷 第101冊.pdf'), commons('NLC016-HWRB201817024-2454 明史 三百三十二卷目錄四卷 第102冊.pdf'), commons('NLC016-HWRB201817024-2445 明史 三百三十二卷目錄四卷 第103冊.pdf'), commons('NLC016-HWRB201817024-2403 明史 三百三十二卷目錄四卷 第104冊.pdf'), commons('NLC016-HWRB201817024-2433 明史 三百三十二卷目錄四卷 第105冊.pdf'), commons('NLC016-HWRB201817024-2455 明史 三百三十二卷目錄四卷 第106冊.pdf'), commons('NLC016-HWRB201817024-2438 明史 三百三十二卷目錄四卷 第107冊.pdf'), commons('NLC016-HWRB201817024-2419 明史 三百三十二卷目錄四卷 第108冊.pdf'), commons('NLC016-HWRB201817024-2408 明史 三百三十二卷目錄四卷 第109冊.pdf'), commons('NLC016-HWRB201817024-2460 明史 三百三十二卷目錄四卷 第110冊.pdf'), commons('NLC016-HWRB201817024-2450 明史 三百三十二卷目錄四卷 第111冊.pdf'), commons('NLC016-HWRB201817024-2409 明史 三百三十二卷目錄四卷 第112冊.pdf')], volumes: '112冊', pageCount: 7929, credit: '千千结', brief: '日本永青文庫捐贈本，二十四史之一。', status: 'planned' },
      { edition: '清乾隆四年（1739）刻本（存第二十一、七十九冊）', year: '1739', holder: '', href: commons('SSID-14217080 明史三百三十二卷目錄四卷 第21冊 清乾隆四年刻本.pdf'), aliases: [commons('SSID-14217138 明史三百三十二卷目錄四卷 第79冊 清乾隆四年刻本.pdf')], volumes: '2冊', pageCount: 235, credit: '千千结', status: 'planned' }] },
    { title: '清史稿', by: '趙爾巽等', volumes: '536卷', desc: '民國趙爾巽主持清史館編纂之紀傳體史稿，記清代史事，1928年刊行。', sources: ['#2800 (千千结, 2026-12-19)'], credit: '千千结', editions: [
      { edition: '民國十七年（1928）清史館本（一百六十三冊，CADAL）', year: '1928', holder: '', href: commons('CADAL02078262 清史稿（一）.djvu'), aliases: [commons('CADAL02078263 清史稿（二）.djvu'), commons('CADAL02078264 清史稿（三）.djvu'), commons('CADAL02078265 清史稿（四）.djvu'), commons('CADAL02078266 清史稿（五）.djvu'), commons('CADAL02078267 清史稿（六）.djvu'), commons('CADAL02078268 清史稿（七）.djvu'), commons('CADAL02078269 清史稿（八）.djvu'), commons('CADAL02078270 清史稿（九）.djvu'), commons('CADAL02078271 清史稿（十）.djvu'), commons('CADAL02078272 清史稿（十一）.djvu'), commons('CADAL02078273 清史稿（十二）.djvu'), commons('CADAL02078274 清史稿（十三）.djvu'), commons('CADAL02078275 清史稿（十四）.djvu'), commons('CADAL02078276 清史稿（十五）.djvu'), commons('CADAL02078277 清史稿（十六）.djvu'), commons('CADAL02078278 清史稿（十七）.djvu'), commons('CADAL02078279 清史稿（十八）.djvu'), commons('CADAL02078280 清史稿（十九）.djvu'), commons('CADAL02078281 清史稿（二十）.djvu'), commons('CADAL02078282 清史稿（二十一）.djvu'), commons('CADAL02078283 清史稿（二十二）.djvu'), commons('CADAL02078284 清史稿（二十三）.djvu'), commons('CADAL02078285 清史稿（二十四）.djvu'), commons('CADAL02078286 清史稿（二十五）.djvu'), commons('CADAL02078287 清史稿（二十六）.djvu'), commons('CADAL02078288 清史稿（二十七）.djvu'), commons('CADAL02078289 清史稿（二十八）.djvu'), commons('CADAL02078290 清史稿（二十九）.djvu'), commons('CADAL02078291 清史稿（三十）.djvu'), commons('CADAL02078292 清史稿（三十一）.djvu'), commons('CADAL02078293 清史稿（三十二）.djvu'), commons('CADAL02078294 清史稿（三十三）.djvu'), commons('CADAL02078295 清史稿（三十四）.djvu'), commons('CADAL02078296 清史稿（三十五）.djvu'), commons('CADAL02078297 清史稿（三十六）.djvu'), commons('CADAL02078298 清史稿（三十七）.djvu'), commons('CADAL02078299 清史稿（三十八）.djvu'), commons('CADAL02078300 清史稿（三十九）.djvu'), commons('CADAL02078301 清史稿（四十）.djvu'), commons('CADAL02078302 清史稿（四十一）.djvu'), commons('CADAL02078303 清史稿（四十二）.djvu'), commons('CADAL02078304 清史稿（四十三）.djvu'), commons('CADAL02078305 清史稿（四十四）.djvu'), commons('CADAL02078306 清史稿（四十五）.djvu'), commons('CADAL02078307 清史稿（四十六）.djvu'), commons('CADAL02078308 清史稿（四十七）.djvu'), commons('CADAL02078309 清史稿（四十八）.djvu'), commons('CADAL02078310 清史稿（四十九）.djvu'), commons('CADAL02078311 清史稿（五十）.djvu'), commons('CADAL02078312 清史稿（五十一）.djvu'), commons('CADAL02078313 清史稿（五十二）.djvu'), commons('CADAL02078314 清史稿（五十三）.djvu'), commons('CADAL02078315 清史稿（五十四）.djvu'), commons('CADAL02078316 清史稿（五十五）.djvu'), commons('CADAL02078317 清史稿（五十六）.djvu'), commons('CADAL02078318 清史稿（五十七）.djvu'), commons('CADAL02078319 清史稿（五十八）.djvu'), commons('CADAL02078320 清史稿（五十九）.djvu'), commons('CADAL02078321 清史稿（六十）.djvu'), commons('CADAL02078322 清史稿（六十一）.djvu'), commons('CADAL02078323 清史稿（六十二）.djvu'), commons('CADAL02078324 清史稿（六十三）.djvu'), commons('CADAL02078325 清史稿（六十四）.djvu'), commons('CADAL02078326 清史稿（六十五）.djvu'), commons('CADAL02078327 清史稿（六十六）.djvu'), commons('CADAL02078328 清史稿（六十七）.djvu'), commons('CADAL02078329 清史稿（六十八）.djvu'), commons('CADAL02078330 清史稿（六十九）.djvu'), commons('CADAL02078331 清史稿（七十）.djvu'), commons('CADAL02078332 清史稿（七十一）.djvu'), commons('CADAL02078333 清史稿（七十二）.djvu'), commons('CADAL02078334 清史稿（七十三）.djvu'), commons('CADAL02078335 清史稿（七十四）.djvu'), commons('CADAL02078336 清史稿（七十五）.djvu'), commons('CADAL02078337 清史稿（七十六）.djvu'), commons('CADAL02078338 清史稿（七十七）.djvu'), commons('CADAL02078339 清史稿（七十八）.djvu'), commons('CADAL02078340 清史稿（七十九）.djvu'), commons('CADAL02078341 清史稿（八十）.djvu'), commons('CADAL02078342 清史稿（八十一）.djvu'), commons('CADAL02078343 清史稿（八十二）.djvu'), commons('CADAL02078344 清史稿（八十三）.djvu'), commons('CADAL02078345 清史稿（八十四）.djvu'), commons('CADAL02078346 清史稿（八十五）.djvu'), commons('CADAL02078347 清史稿（八十六）.djvu'), commons('CADAL02078348 清史稿（八十七）.djvu'), commons('CADAL02078349 清史稿（八十八）.djvu'), commons('CADAL02078350 清史稿（八十九）.djvu'), commons('CADAL02078351 清史稿（九十）.djvu'), commons('CADAL02078352 清史稿（九十一）.djvu'), commons('CADAL02078353 清史稿（九十二）.djvu'), commons('CADAL02078354 清史稿（九十三）.djvu'), commons('CADAL02078355 清史稿（九十四）.djvu'), commons('CADAL02078356 清史稿（九十五）.djvu'), commons('CADAL02078357 清史稿（九十六）.djvu'), commons('CADAL02078358 清史稿（九十七）.djvu'), commons('CADAL02078359 清史稿（九十八）.djvu'), commons('CADAL02078360 清史稿（九十九）.djvu'), commons('CADAL02078361 清史稿（一百）.djvu'), commons('CADAL02078362 清史稿（一百一）.djvu'), commons('CADAL02078363 清史稿（一百二）.djvu'), commons('CADAL02078364 清史稿（一百三）.djvu'), commons('CADAL02078365 清史稿（一百四）.djvu'), commons('CADAL02078366 清史稿（一百五）.djvu'), commons('CADAL02078367 清史稿（一百六）.djvu'), commons('CADAL02078368 清史稿（一百七）.djvu'), commons('CADAL02078369 清史稿（一百八）.djvu'), commons('CADAL02078370 清史稿（一百九）.djvu'), commons('CADAL02078371 清史稿（一百十）.djvu'), commons('CADAL02078372 清史稿（一百十一）.djvu'), commons('CADAL02078373 清史稿（一百十二）.djvu'), commons('CADAL02078374 清史稿（一百十三）.djvu'), commons('CADAL02078375 清史稿（一百十四）.djvu'), commons('CADAL02078376 清史稿（一百十五）.djvu'), commons('CADAL02078377 清史稿（一百十六）.djvu'), commons('CADAL02078378 清史稿（一百十七）.djvu'), commons('CADAL02078379 清史稿（一百十八）.djvu'), commons('CADAL02078380 清史稿（一百十九）.djvu'), commons('CADAL02078381 清史稿（一百二十）.djvu'), commons('CADAL02078382 清史稿（一百二十一）.djvu'), commons('CADAL02078383 清史稿（一百二十二）.djvu'), commons('CADAL02078384 清史稿（一百二十三）.djvu'), commons('CADAL02078385 清史稿（一百二十四）.djvu'), commons('CADAL02078386 清史稿（一百二十五）.djvu'), commons('CADAL02078387 清史稿（一百二十六）.djvu'), commons('CADAL02078388 清史稿（一百二十七）.djvu'), commons('CADAL02078389 清史稿（一百二十八）.djvu'), commons('CADAL02078390 清史稿（一百二十九）.djvu'), commons('CADAL02078391 清史稿（一百三十）.djvu'), commons('CADAL02078392 清史稿（一百三十一）.djvu'), commons('CADAL02078393 清史稿（一百三十二）.djvu'), commons('CADAL02078394 清史稿（一百三十三）.djvu'), commons('CADAL02078395 清史稿（一百三十四）.djvu'), commons('CADAL02078396 清史稿（一百三十五）.djvu'), commons('CADAL02078397 清史稿（一百三十六）.djvu'), commons('CADAL02078398 清史稿（一百三十七）.djvu'), commons('CADAL02078399 清史稿（一百三十八）.djvu'), commons('CADAL02078400 清史稿（一百三十九）.djvu'), commons('CADAL02078401 清史稿（一百四十）.djvu'), commons('CADAL02078402 清史稿（一百四十一）.djvu'), commons('CADAL02078403 清史稿（一百四十二）.djvu'), commons('CADAL02078404 清史稿（一百四十三）.djvu'), commons('CADAL02078405 清史稿（一百四十四）.djvu'), commons('CADAL02078406 清史稿（一百四十五）.djvu'), commons('CADAL02078407 清史稿（一百四十六）.djvu'), commons('CADAL02078408 清史稿（一百四十七）.djvu'), commons('CADAL02078409 清史稿（一百四十八）.djvu'), commons('CADAL02078410 清史稿（一百四十九）.djvu'), commons('CADAL02078411 清史稿（一百五十）.djvu'), commons('CADAL02078412 清史稿（一百五十一）.djvu'), commons('CADAL02078413 清史稿（一百五十二）.djvu'), commons('CADAL02078414 清史稿（一百五十三）.djvu'), commons('CADAL02078415 清史稿（一百五十四）.djvu'), commons('CADAL02078416 清史稿（一百五十五）.djvu'), commons('CADAL02078417 清史稿（一百五十六）.djvu'), commons('CADAL02078418 清史稿（一百五十七）.djvu'), commons('CADAL02078419 清史稿（一百五十八）.djvu'), commons('CADAL02078420 清史稿（一百五十九）.djvu'), commons('CADAL02078421 清史稿（一百六十）.djvu'), commons('CADAL02078422 清史稿（一百六十一）.djvu'), commons('CADAL02078423 清史稿（一百六十二）.djvu'), commons('CADAL02078424 清史稿（一百六十三）.djvu')], volumes: '163冊', pageCount: 15449, credit: '千千结', brief: '卷首有金梁校刻記。', status: 'planned' }] },
  ] },
  { key: 'annals', works: [
    { title: '資治通鑑', by: '司馬光', volumes: '294卷', desc: '北宋司馬光主編編年體通史，記戰國至五代史事；元胡三省音注。', credit: 'Syzygy', sources: ['#2975 (Syzygy, 2026-12-20)'], editions: [
      { edition: '元刻十行本（胡三省音注，初印本，一百五十冊，國家珍貴古籍名錄00447）', year: '1271/1368', holder: '上海圖書館', href: 'https://mp.weixin.qq.com/s/4lOA0f1RV0XsEd4vMlvdwA', volumes: '150冊', credit: 'Syzygy', brief: '郭立暄考訂為元刻最初印本；書格釋出彩色PDF（31.7G）與黑白版（1.94G）。', sources: ['#2975 (Syzygy, 2026-12-20)'], status: 'planned' }] },
    { title: '資治通鑑殘稿', by: '司馬光', volumes: '1卷', desc: '北宋司馬光手書《資治通鑑》草稿殘卷，存東晉元帝永昌元年事，為傳世宋人手稿要跡。', credit: 'Syzygy', sources: ['#2394 (Syzygy, 2026-12-15)'], editions: [
      { edition: '北宋司馬光手稿本', year: '960/1127', holder: NLC, href: 'https://www.shuge.org/view/zi_zhi_tong_jian_can_gao/', credit: 'Syzygy', brief: '紙本橫卷，正文存29行約465字，後附司馬光《謝人惠物狀》及名家題跋；學界亦稱作《通志》稿。', sources: ['#2394 (Syzygy, 2026-12-15)', 'https://www.shuge.org/view/zi_zhi_tong_jian_can_gao/'], status: 'planned' }] },
    { title: '續資治通鑑', by: '畢沅', volumes: '220卷', desc: '清畢沅主持編纂之編年體史書，上接《資治通鑑》，記宋、遼、金、元四朝史事。', sources: ['#zh (千千结, 2026-12-18)', '#2759'], credit: '千千结', editions: [
      { edition: '清嘉慶刊本（二百二十卷，請求番号史023-0003）', year: '1796/1820', holder: NAJ, href: naj(1068184), iiif: 'https://www.digital.archives.go.jp/api/iiif/2318122/manifest.json', aliases: ['https://www.digital.archives.go.jp/api/iiif/2319469/manifest.json', 'https://www.digital.archives.go.jp/api/iiif/2319471/manifest.json', 'https://www.digital.archives.go.jp/api/iiif/2853264/manifest.json', 'https://www.digital.archives.go.jp/api/iiif/2851507/manifest.json', 'https://www.digital.archives.go.jp/api/iiif/2318124/manifest.json', 'https://www.digital.archives.go.jp/api/iiif/2318125/manifest.json', 'https://www.digital.archives.go.jp/api/iiif/2318126/manifest.json', 'https://www.digital.archives.go.jp/api/iiif/2318127/manifest.json', 'https://www.digital.archives.go.jp/api/iiif/2851517/manifest.json', 'https://www.digital.archives.go.jp/api/iiif/2851520/manifest.json', 'https://www.digital.archives.go.jp/api/iiif/4405752/manifest.json', 'https://www.digital.archives.go.jp/api/iiif/4406670/manifest.json', 'https://www.digital.archives.go.jp/api/iiif/4406673/manifest.json'], credit: '千千结', brief: '紅葉山文庫舊藏。', sources: ['submission 0d579d0a (qqj-jj, 2026-12-18)'], status: 'planned' }] },
    { title: '明紀', by: '陳鶴撰、陳克家參訂', volumes: '60卷', credit: '千千结', sources: ['#2865 (千千结, 2026-12-19)'], desc: '清陳鶴撰，陳克家參訂，六十卷，編年體明史。', editions: [
      { edition: '清同治十年（1871）江蘇書局刻本（六十卷，二十冊）', year: '1871', holder: '天津圖書館', href: commons('NLC892-GBZX0301015609-296992 明紀 六十卷 第1冊.pdf'), aliases: [commons('NLC892-GBZX0301015609-296989 明紀 六十卷 第2冊.pdf'), commons('NLC892-GBZX0301015609-296990 明紀 六十卷 第3冊.pdf'), commons('NLC892-GBZX0301015609-296991 明紀 六十卷 第4冊.pdf'), commons('NLC892-GBZX0301015609-297056 明紀 六十卷 第5冊.pdf'), commons('NLC892-GBZX0301015609-297053 明紀 六十卷 第6冊.pdf'), commons('NLC892-GBZX0301015609-297054 明紀 六十卷 第7冊.pdf'), commons('NLC892-GBZX0301015609-297055 明紀 六十卷 第8冊.pdf'), commons('NLC892-GBZX0301015609-297118 明紀 六十卷 第9冊.pdf'), commons('NLC892-GBZX0301015609-297115 明紀 六十卷 第10冊.pdf'), commons('NLC892-GBZX0301015609-297116 明紀 六十卷 第11冊.pdf'), commons('NLC892-GBZX0301015609-297117 明紀 六十卷 第12冊.pdf'), commons('NLC892-GBZX0301015609-296163 明紀 六十卷 第13冊.pdf'), commons('NLC892-GBZX0301015609-296160 明紀 六十卷 第14冊.pdf'), commons('NLC892-GBZX0301015609-296161 明紀 六十卷 第15冊.pdf'), commons('NLC892-GBZX0301015609-296162 明紀 六十卷 第16冊.pdf'), commons('NLC892-GBZX0301015609-296227 明紀 六十卷 第17冊.pdf'), commons('NLC892-GBZX0301015609-296224 明紀 六十卷 第18冊.pdf'), commons('NLC892-GBZX0301015609-296225 明紀 六十卷 第19冊.pdf'), commons('NLC892-GBZX0301015609-296226 明紀 六十卷 第20冊.pdf')], volumes: '20冊', pageCount: 1915, status: 'planned' }] },
    { title: '漢紀', by: '荀悅', volumes: '30卷', credit: '千千结', sources: ['#2865 (千千结, 2026-12-19)'], desc: '又稱《前漢紀》，東漢荀悅撰，三十卷，編年體西漢史。', editions: [
      { edition: '《四部叢刊》影印本（民國八至十一年上海商務印書館，六冊）', year: '1548?', holder: NLC, href: commons('NLC016-HWRB201836027-1790 前漢紀 三十卷 第1冊.pdf'), aliases: [commons('NLC016-HWRB201836027-1793 前漢紀 三十卷 第2冊.pdf'), commons('NLC016-HWRB201836027-1791 前漢紀 三十卷 第3冊.pdf'), commons('NLC016-HWRB201836027-1788 前漢紀 三十卷 第4冊.pdf'), commons('NLC016-HWRB201836027-1789 前漢紀 三十卷 第5冊.pdf'), commons('NLC016-HWRB201836027-1792 前漢紀 三十卷 第6冊.pdf')], volumes: '6冊', pageCount: 466, brief: '日本永青文庫捐贈，館藏號 SBYL 20085:88-93。', sources: ['牌記（掃描第4頁）: 上海涵芬樓用無錫孫氏小綠天藏明嘉靖本影印；黃姬水刻兩漢紀序（掃描第6頁）: 嘉靖歲戊申（1548）夏四月朔日'], status: 'planned' }] },
    { title: '竹書紀年', by: '舊題沈約注', volumes: '2卷', credit: '千千结', sources: ['#zh (千千结, 2026-12-20)'], desc: '又稱《今本竹書紀年》，二卷，編年體先秦史，舊題梁沈約注。', editions: [
      { edition: '明嘉靖中四明范氏天一閣刊本（二卷，二冊）', year: '1522/1566', holder: '東京大學東洋文化研究所', href: commons('IOC.UTokyo-002591 竹書紀年二卷嘉靖中四明范氏天一閣刊本 卷上.pdf'), aliases: [commons('IOC.UTokyo-002592 竹書紀年二卷嘉靖中四明范氏天一閣刊本 卷下.pdf')], volumes: '2冊', pageCount: 84, brief: '1帙2冊。', status: 'planned' },
      { edition: '明萬曆吳琯輯校本（二卷）', year: '1573/1620', holder: '', href: commons('竹書紀年(吴琯辑校-明万历刻本).djvu'), pageCount: 124, brief: 'CADAL掃描。', status: 'planned' }] },
  ] },
  { key: 'otherHistories', works: [
    { title: '古史', by: '蘇轍', volumes: '60卷', credit: 'Syzygy', sources: ['#2403 (Syzygy, 2026-12-15)'], desc: '北宋蘇轍撰，六十卷，自三皇五帝至秦紀傳體史書，文瀾閣四庫寫本存錄館閣楷書樣本。', editions: [
      { edition: '清乾隆間寫文瀾閣四庫全書本（卷28–31）', year: '1736/1795', holder: NDL, href: commons('NDL2545998 文瀾閣四庫全書零本 史部 古史卷28-31.pdf'), credit: 'Syzygy', sources: ['#2403 (Syzygy, 2026-12-15)'], status: 'planned' }] },
    { title: '路史', by: '羅泌', volumes: '47卷', desc: '南宋羅泌撰上古史，分前紀、後紀、國名紀、發揮、餘論五部分。', sources: ['#2731 (千千结, 2026-12-18)'], credit: '千千结', editions: [
      { edition: '明嘉靖洪楩校刊本（十五冊）', year: '1522/1566', holder: '天一閣博物館', href: commons('Tianyige-330000-1705-0006561 路史四十七卷 宋羅泌撰 宋羅苹註 明洪楩校刊 明嘉靖刻本.pdf'), volumes: '15冊', pageCount: 1076, credit: '千千结', brief: '宋羅苹注。', sources: ['#zh (千千结, 2026-12-19)'], status: 'planned' }] },
    { title: '逸周書', by: '孔晁注', volumes: '10卷', desc: '本名《周書》，彙錄周代誥誓辭命，晉孔晁注；四庫入史部別史類。', sources: ['#2802 (千千结, 2026-12-19)'], credit: '千千结', editions: [
      { edition: '清盧氏抱經堂刊本（十卷，二冊，NCL-02034）', year: '1644/1911', holder: NCL, href: commons('NCL-02034 逸周書.pdf'), volumes: '2冊', pageCount: 199, credit: '千千结', brief: '有朱筆批校。', status: 'planned' },
      { edition: '清抱經堂刊本（二冊，請求番号285-0071）', year: '1644/1911', holder: NAJ, href: commons('NAJDA-285-0071 逸周書1.pdf'), iiif: 'https://www.digital.archives.go.jp/api/iiif/4260437/manifest.json', aliases: ['https://www.digital.archives.go.jp/api/iiif/4260438/manifest.json', commons('NAJDA-285-0071 逸周書2.pdf')], volumes: '2冊', pageCount: 185, brief: '昌平坂學問所舊藏。', status: 'planned' }] },
    { title: '國語', by: '左丘明撰，韋昭注', volumes: '21卷', credit: 'Syzygy', sources: ['#2893 (Syzygy, 2026-12-20)', '#zh (Zhiyu Yuan, 2026-12-20)'], desc: '春秋左丘明撰，三國吳韋昭注，二十一卷，記周及魯、齊、晉、鄭、楚、吳、越等國事。', editions: [
      { edition: '明弘治十五年（1502）刊本（卷首有李士實《重刊國語序》，殘存卷十六至卷十八，一冊，索書號204.21 02041）', year: '1502', holder: NCL, href: commons('NCL-02041 國語.pdf'), volumes: '1冊', pageCount: 46, brief: '存卷十六至卷十八；10行20字，小字雙行，雙欄，黑口，三黑魚尾。', status: 'planned' },
      { edition: '明嘉靖七年（1528）金李澤遠堂刻本（二十一卷，四冊，善本書號 XD20）', year: '1528', holder: NLC, href: commons('NLC892-312002008995-363850 國語解 二十一卷 金李澤遠堂明嘉靖七年一五二刻 第1冊.pdf'), aliases: [commons('NLC892-312002008995-363851 國語解 二十一卷 金李澤遠堂明嘉靖七年一五二刻 第2冊.pdf'), commons('NLC892-312002008995-363852 國語解 二十一卷 金李澤遠堂明嘉靖七年一五二刻 第3冊.pdf'), commons('NLC892-312002008995-363853 國語解 二十一卷 金李澤遠堂明嘉靖七年一五二刻 第4冊.pdf')], volumes: '4冊', pageCount: 321, brief: '《四部叢刊》所據本；10行20字，小字雙行同，白口，左右雙邊。', status: 'planned' },
      { edition: '清嘉慶五年（1800）黃丕烈讀未見書齋重雕明道本（二十一卷，附札記一卷，四冊，善本書號 A03814）', year: '1800', holder: NLC, href: commons('NLC892-412000012935-137851 國語解 第1冊.pdf'), aliases: [commons('NLC892-412000012935-137903 國語解 第2冊.pdf'), commons('NLC892-412000012935-137904 國語解 第3冊.pdf'), commons('NLC892-412000012935-137953 國語解 第4冊.pdf')], volumes: '4冊', pageCount: 268, brief: '天聖明道本系統；11行20字，小字雙行31字，白口，左右雙邊。', status: 'planned' }] },
    { title: '戰國策', by: '劉向編訂，鮑彪校注、吳師道重校', volumes: '10卷', credit: '千千结', sources: ['#2865 (千千结, 2026-12-19)'], desc: '西漢劉向編訂，記戰國縱橫家言行與謀略。', editions: [
      { edition: '宋紹熙二年（1191）會稽郡齋刻本（鮑氏國策，十卷，八冊，索書號06596）', year: '1191', holder: NLC, href: 'https://guji.nlc.cn/resource/resourceDetail?id=1402677&type=ziyuan', volumes: '8冊', pageCount: 842, credit: 'allen', brief: '宋鮑彪校注；卷末紹熙辛亥王信跋：「余得其本，刊之會稽郡齋」；國家珍貴古籍名錄號00480。', sources: ['#2901 (玄晖allen, 2026-12-19)'], status: 'planned' },
      { edition: '明萬曆刻本（十卷，八冊）', year: '1573/1620', holder: '天一閣博物院', href: commons('Tianyige-330000-1705-0000651 戰國策十卷 宋鮑彪校注 元吳師道重校 明萬曆刻本.pdf'), volumes: '8冊', pageCount: 599, brief: '卷首有明萬曆九年張一鯤刻戰國策序。', status: 'planned' }] },
    { title: '十六國春秋', by: '崔鴻', volumes: '100卷', credit: '千千结', sources: ['#2866 (千千结, 2026-12-19)'], desc: '北魏崔鴻撰，一百卷，紀傳體十六國史，記前趙至北涼等國事。', editions: [
      { edition: '明萬曆三十七年（1609）屠氏蘭暉堂刻本（一百卷，二十一冊，善本17496）', year: '1609', holder: NLC, href: commons('NLC892-411999029551-15745 十六國春秋 第1冊.pdf'), aliases: [commons('NLC892-411999029551-15787 十六國春秋 第2冊.pdf'), commons('NLC892-411999029551-15785 十六國春秋 第3冊.pdf'), commons('NLC892-411999029551-15786 十六國春秋 第4冊.pdf'), commons('NLC892-411999029551-15833 十六國春秋 第5冊.pdf'), commons('NLC892-411999029551-15831 十六國春秋 第6冊.pdf'), commons('NLC892-411999029551-15832 十六國春秋 第7冊.pdf'), commons('NLC892-411999029551-15871 十六國春秋 第8冊.pdf'), commons('NLC892-411999029551-15872 十六國春秋 第9冊.pdf'), commons('NLC892-411999029551-15873 十六國春秋 第10冊.pdf'), commons('NLC892-411999029551-15914 十六國春秋 第11冊.pdf'), commons('NLC892-411999029551-15915 十六國春秋 第12冊.pdf'), commons('NLC892-411999029551-15957 十六國春秋 第13冊.pdf'), commons('NLC892-411999029551-15958 十六國春秋 第14冊.pdf'), commons('NLC892-411999029551-15959 十六國春秋 第15冊.pdf'), commons('NLC892-411999029551-16001 十六國春秋 第16冊.pdf'), commons('NLC892-411999029551-16002 十六國春秋 第17冊.pdf'), commons('NLC892-411999029551-16042 十六國春秋 第18冊.pdf'), commons('NLC892-411999029551-16043 十六國春秋 第19冊.pdf'), commons('NLC892-411999029551-16088 十六國春秋 第20冊.pdf'), commons('NLC892-411999029551-16089 十六國春秋 第21冊.pdf')], volumes: '21冊', pageCount: 1715, brief: '9行18字，白口，左右雙邊。', status: 'planned' }] },
    { title: '南疆逸史', by: '溫睿臨', volumes: '20卷', credit: '千千结', sources: ['#zh (千千结, 2026-12-19)'], desc: '清溫睿臨撰，二十卷，紀傳體南明史。', editions: [
      { edition: '清鈔本（二十卷，十冊，索書號201.26 01662）', year: '1644/1911', holder: NCL, href: commons('NCL-01662 南疆逸史.pdf'), volumes: '10冊', pageCount: 324, brief: '八行二十二字，註文小字雙行，單欄，白口；朱筆校。', status: 'planned' }] },
    { title: '通志', by: '鄭樵', volumes: '200卷', desc: '南宋鄭樵撰紀傳體通史，紹興三十一年（1161）成書；二十略為其精華。', sources: ['#2729 (千千结, 2026-12-18)'], credit: '千千结', editions: [
      { edition: '元至治間福州三山郡學刊明萬曆修本（一百十八冊，請求番号285-0080）', year: '1321/1323', holder: NAJ, href: naj(1075264), volumes: '118冊', credit: '千千结', brief: '缺卷五十八、五十九、九十三。', sources: ['#2729 (千千结, 2026-12-18)'], status: 'planned' }] },
    { title: '蠻書', by: '樊綽', volumes: '10卷', desc: '唐樊綽撰，記南詔及雲南史地風俗，又名《雲南志》。', sources: ['#2731 (千千结, 2026-12-18)'], credit: '千千结', editions: [
      { edition: '清乾隆武英殿聚珍版活字印本（十卷）', year: '1736/1795', holder: '哈佛大學圖書館', href: commons('蛮书.十卷.唐.樊绰撰.清乾隆时期武英殿活字印本.哈佛大学图书馆藏.pdf'), pageCount: 85, credit: '千千结', sources: ['#zh (千千结, 2026-12-19)'], status: 'planned' }] },
    { title: '御製大誥', by: '明太祖敕撰', volumes: '續編・三編各1卷', desc: '明洪武間明太祖頒行之律令訓誡，洪武內府刊本為明代京式本早期代表。', sources: ['#2034 (Syzygy)'], credit: 'Syzygy', editions: [
      { edition: '明洪武時期內府刊本（續編・三編各一卷，有鈔補）', year: '1368/1398', holder: '', credit: 'Syzygy', brief: '明代京式本（內府刊本）代表樣本。', sources: ['#2034 (Syzygy)'], status: 'planned' }] },
    { title: 'AncientDoc 史部・傳記類（刻本）', volumes: '10種', desc: '《晏子春秋》《歷代小史》《諸葛忠武侯全書》《諸史將略》等史部傳記及合集明清刻本。', credit: 'mkpoli', editions: [
      { edition: 'AncientDoc 刻本（10種）', holder: 'ByteDance AncientDoc', source: 'ancientdoc-zhuanji', status: 'published' }] },
  ] },
  { key: 'geography', works: [
    { title: '法顯傳', by: '法顯', volumes: '1卷', credit: '千千结', sources: ['#2880 (千千结, 2026-12-20)'], desc: '東晉法顯撰，記自長安經西域至天竺、由師子國泛海東歸的行程，又稱《佛國記》《高僧法顯傳》。', editions: [
      { edition: '《學津討原》本（清嘉慶照曠閣刊本，子100-0001）', year: '1796/1820', holder: NAJ, href: naj(1087635), brief: '紅葉山文庫舊藏；學津討原全三百冊。', status: 'planned' },
      { edition: '《學津討原》本（清嘉慶中照曠閣刊，清光山西嚴寺藏）', year: '1796/1820', holder: '清光山西嚴寺', href: 'https://kokusho.nijl.ac.jp/biblio/100354755/1?ln=ja', iiif: 'https://kokusho.nijl.ac.jp/biblio/100354755/manifest', brief: '國書データベース著錄。', status: 'planned' },
      { edition: '《四庫全書》本（佛國記一卷）', year: '1781', holder: '', href: commons('CADAL06044621 佛國記.djvu'), pageCount: 92, brief: '四庫全書史部地理類。', sources: ['書前提要（掃描第7頁）: 乾隆四十六年二月恭校上'], status: 'planned' }] },

    { title: '洛陽伽藍記', by: '楊衒之', volumes: '5卷', credit: '千千结', sources: ['#2880 (千千结, 2026-12-20)'], desc: '北魏楊衒之撰，五卷，以洛陽佛寺為綱記寺院興廢、園林人物與朝野掌故。', editions: [
      { edition: '明末毛氏汲古閣《津逮秘書》本（四卷）', year: '1628/1644', holder: HYL, href: commons('Harvard drs 28523628 洛陽伽藍記.pdf'), volumes: '4卷', pageCount: 106, brief: '哈佛燕京圖書館藏。', sources: ['哈佛大學圖書館著錄（Harvard drs 28523628，Wikimedia Commons 檔案頁）: 明末, between 1628 and 1644'], status: 'planned' },
      { edition: '清王謨刊《漢魏叢書》本（五卷，二冊，NCL-03839）', year: '1644/1911', holder: NCL, href: commons('NCL-03839 洛陽伽藍記.pdf'), volumes: '2冊', pageCount: 96, brief: '葉德輝舊藏，朱筆點校。', status: 'planned' },
      { edition: '明如隱堂刻本（二冊）', year: '1368/1644', holder: NLC, href: commons('SSID-12473323 明如隱堂本洛陽伽藍記 上.pdf'), aliases: [commons('SSID-12473324 明如隱堂本洛陽伽藍記 下.pdf')], volumes: '2冊', pageCount: 211, status: 'planned' }] },

    { title: '元和郡縣圖志', by: '李吉甫', volumes: '40卷（缺6卷）', credit: '千千结', sources: ['#2880 (千千结, 2026-12-20)'], desc: '唐李吉甫撰，四十卷（今缺六卷），現存最早且較完整的地理總志，圖已佚。', editions: [
      { edition: '《岱南閣叢書》本（清嘉慶刊本，十二冊，史119-0001）', year: '1796/1820', holder: NAJ, href: naj(1067497), volumes: '12冊', brief: '孫星衍校；闕卷逸文一卷附元和郡縣補志。', status: 'planned' },
      { edition: '清范品金手鈔本（存三十四卷，十冊，索書號210.1 03177）', year: '1644/1911', holder: NCL, href: commons('NCL-03177 元和郡縣圖志.pdf'), volumes: '10冊', pageCount: 808, brief: '原缺卷十九、二十、二十三至二十六。', status: 'planned' },
      { edition: '木板本（中國，1880，四十卷八冊，附補志九卷八冊）', year: '1880', holder: NLK, href: commons('CNTS-00047969594 1 元和郡縣圖志.pdf'), aliases: [commons('CNTS-00047969594 2 元和郡縣圖志.pdf'), commons('CNTS-00047969594 3 元和郡縣圖志.pdf'), commons('CNTS-00047969594 4 元和郡縣圖志.pdf'), commons('CNTS-00047969594 5 元和郡縣圖志.pdf'), commons('CNTS-00047969594 6 元和郡縣圖志.pdf'), commons('CNTS-00047969594 7 元和郡縣圖志.pdf'), commons('CNTS-00047969594 8 元和郡縣圖志.pdf')], volumes: '8冊', pageCount: 1565, brief: '韓國國立中央圖書館藏。', status: 'planned' }] },

    { title: '大唐西域記', by: '玄奘述、辯機筆受', volumes: '12卷', credit: '千千结', sources: ['#2880 (千千结, 2026-12-20)'], desc: '唐玄奘述、辯機筆受，十二卷，記玄奘西行親歷及傳聞諸國的地理、物產、風俗與佛教故事。', editions: [
      { edition: '江戶初期古活字版（十二卷，六冊，請求記號WA7-226）', year: '1603/1868', holder: NDL, href: commons('NDL2544711 大唐西域記 12卷.(1).pdf'), aliases: [commons('NDL2544713 大唐西域記 12卷.(2).pdf'), commons('NDL2544714 大唐西域記 12卷.(3).pdf'), commons('NDL2544715 大唐西域記 12卷.(4).pdf'), commons('NDL2544716 大唐西域記 12卷.(5).pdf'), commons('NDL2544717 大唐西域記 12卷.(6).pdf')], volumes: '6冊', pageCount: 310, brief: '無刊記，版心書名「西域記」。', status: 'planned' },
      { edition: '日本承應二年（1653）中野五郎刊本（十二卷，六冊，索書號210.7 04120）', year: '1653', holder: NCL, href: commons('NCL-04120 大唐西域記.pdf'), volumes: '6冊', pageCount: 315, brief: '10行20字，單欄，小字雙行。', status: 'planned' }] },

    { title: '括地志', by: '李泰等', volumes: '8卷（補遺1卷）', credit: '千千结', sources: ['#2880 (千千结, 2026-12-20)'], desc: '唐李泰等撰，原五百五十卷，今存清人輯本八卷補遺一卷。', editions: [
      { edition: '清光緒十二年（1886）朱氏家塾刊《槐廬叢書》本（八卷，補遺一卷）', year: '1886', holder: NDL, brief: '暫無公開掃描。', status: 'planned' }] },
    { title: '太平寰宇記', by: '樂史', volumes: '200卷', credit: '千千结', sources: ['#2887 (千千结, 2026-12-20)'], desc: '北宋樂史撰，二百卷，太平興國年間成書的全國地理總志；今缺卷四、卷一百十九，卷一百十四僅存半卷。', editions: [
      { edition: '清光緒刻本（二百卷，目錄二卷）', year: '1875/1908', holder: '天一閣博物院', href: commons('Tianyige-330000-1705-0018539 太平寰宇記二百卷目録二卷 宋樂史撰 清光緒刻本(1).pdf'), pageCount: 2809, status: 'planned' },
      { edition: '清金溪趙承恩紅杏山房刻本（清末，四十八冊）', year: '1644/1911', holder: NLC, href: commons('NLC403-312001056844-92224 太平寰宇記 卷一.pdf'), links: [{ label: '各卷掃描', href: 'https://commons.wikimedia.org/wiki/Category:太平寰宇記' }], brief: '國圖分卷掃描，共202卷檔案。', status: 'planned' },
      { edition: '《四庫全書》本（四十六冊）', year: '1782', holder: '浙江大學圖書館', href: commons('CADAL06057343 太平寰宇記·卷一~卷五.djvu'), aliases: [commons('CADAL06057344 太平寰宇記·卷六~卷九.djvu'), commons('CADAL06057345 太平寰宇記·卷十~卷十二.djvu'), commons('CADAL06057346 太平寰宇記·卷十三~卷十六.djvu'), commons('CADAL06057347 太平寰宇記·卷十七~卷十九.djvu'), commons('CADAL06057348 太平寰宇記·卷二十~卷二十三.djvu'), commons('CADAL06057349 太平寰宇記·卷二十四~卷二十七.djvu'), commons('CADAL06057350 太平寰宇記·卷二十八~卷三十一.djvu'), commons('CADAL06057351 太平寰宇記·卷三十二~卷三十五.djvu'), commons('CADAL06057352 太平寰宇記·卷三十六~卷三十九.djvu'), commons('CADAL06057353 太平寰宇記·卷四十~卷四十四.djvu'), commons('CADAL06057354 太平寰宇記·卷四十五~卷四十七.djvu'), commons('CADAL06057355 太平寰宇記·卷四十八~卷五十一.djvu'), commons('CADAL06057356 太平寰宇記·卷五十二~卷五十六.djvu'), commons('CADAL06057357 太平寰宇記·卷五十七~卷五十九.djvu'), commons('CADAL06057358 太平寰宇記·卷六十~卷六十四.djvu'), commons('CADAL06057359 太平寰宇記·卷六十五~卷六十九.djvu'), commons('CADAL06057360 太平寰宇記·卷七十~卷七十二.djvu'), commons('CADAL06057361 太平寰宇記·卷七十三~卷七十七.djvu'), commons('CADAL06057362 太平寰宇記·卷七十八~卷八十一.djvu'), commons('CADAL06057363 太平寰宇記·卷八十二~卷八十八.djvu'), commons('CADAL06057364 太平寰宇記·卷八十九~卷九十二.djvu'), commons('CADAL06057365 太平寰宇記·卷九十三~卷九十六.djvu'), commons('CADAL06057366 太平寰宇記·卷九十七~卷一百一.djvu'), commons('CADAL06057367 太平寰宇記·卷一百二~卷一百六.djvu'), commons('CADAL06057368 太平寰宇記·卷一百七~卷一百一十.djvu'), commons('CADAL06057369 太平寰宇記·卷一百十一~卷一百二十.djvu'), commons('CADAL06057370 太平寰宇記·卷一百二十一~卷一百二十五.djvu'), commons('CADAL06057371 太平寰宇記·卷一百二十六~卷一百二十九.djvu'), commons('CADAL06057372 太平寰宇記·卷一百三十~卷一百三十四.djvu'), commons('CADAL06057373 太平寰宇記·卷一百三十五~卷一百三十九.djvu'), commons('CADAL06057374 太平寰宇記·卷一百四十~卷一百四十四.djvu'), commons('CADAL06057375 太平寰宇記·卷一百四十五~卷一百四十八.djvu'), commons('CADAL06057376 太平寰宇記·卷一百四十九~卷一百五十二.djvu'), commons('CADAL06057377 太平寰宇記·卷一百五十三~卷一百五十七.djvu'), commons('CADAL06057378 太平寰宇記·卷一百五十八~卷一百六十一.djvu'), commons('CADAL06057379 太平寰宇記·卷一百六十二~卷一百六十五.djvu'), commons('CADAL06057380 太平寰宇記·卷一百六十六~卷一百六十九.djvu'), commons('CADAL06057381 太平寰宇記·卷一百七十~卷一百七十三.djvu'), commons('CADAL06057382 太平寰宇記·卷一百七十四~卷一百七十七.djvu'), commons('CADAL06057383 太平寰宇記·卷一百七十八~卷一百八十二.djvu'), commons('CADAL06057384 太平寰宇記·卷一百八十三~卷一百八十五.djvu'), commons('CADAL06057385 太平寰宇記·卷一百八十六~卷一百八十九.djvu'), commons('CADAL06057386 太平寰宇記·卷一百九十~卷一百九十二.djvu'), commons('CADAL06057387 太平寰宇記·卷一百九十三~卷一百九十六.djvu'), commons('CADAL06057388 太平寰宇記·卷一百九十七~卷二百.djvu')], volumes: '46冊', pageCount: 6150, sources: ['書前提要（掃描第6頁）: 乾隆四十六年十二月恭校上（公曆1782年）'], status: 'planned' }] },

    { title: '元豐九域志', by: '王存等', volumes: '10卷', credit: '千千结', sources: ['#2887 (千千结, 2026-12-20)'], desc: '北宋王存等奉敕撰，十卷，按元豐時十九路分記府州軍沿革、戶口、土貢、山川與鎮寨。', editions: [
      { edition: '清初影宋抄本（善06265，四冊）', year: '1644/1911', holder: NLC, href: commons('NLC892-411999012444-136483 元豐九域志 第1冊.pdf'), aliases: [commons('NLC892-411999012444-136480 元豐九域志 第2冊.pdf'), commons('NLC892-411999012444-136481 元豐九域志 第3冊.pdf'), commons('NLC892-411999012444-136482 元豐九域志 第4冊.pdf')], volumes: '4冊', pageCount: 416, brief: '7行11字，小字雙行15字，白口，左右雙邊。', status: 'planned' },
      { edition: '清抄本（善08075，五冊，陳鱣校）', year: '1644/1911', holder: NLC, href: commons('NLC892-411999014778-116262 元豐九域志 第1冊.pdf'), aliases: [commons('NLC892-411999014778-116306 元豐九域志 第2冊.pdf'), commons('NLC892-411999014778-116307 元豐九域志 第3冊.pdf'), commons('NLC892-411999014778-116308 元豐九域志 第4冊.pdf'), commons('NLC892-411999014778-116352 元豐九域志 第5冊.pdf')], volumes: '5冊', pageCount: 432, brief: '7行11字，注雙行15、16字。', status: 'planned' },
      { edition: '舊鈔本（五冊，NCL-03182）', holder: NCL, href: commons('NCL-03182 元豐九域志.pdf'), volumes: '5冊', pageCount: 253, status: 'planned' },
      { edition: '《四庫全書》本（五冊）', year: '1781', holder: '浙江大學圖書館', href: commons('CADAL06061225 元豐九域志·卷首~卷一.djvu'), aliases: [commons('CADAL06061226 元豐九域志·卷二~卷三.djvu'), commons('CADAL06061227 元豐九域志·卷四~卷五.djvu'), commons('CADAL06061228 元豐九域志·卷六~卷七.djvu'), commons('CADAL06061229 元豐九域志·卷八~卷十.djvu')], volumes: '5冊', pageCount: 914, sources: ['書前提要（掃描第7頁）: 乾隆四十六年十月恭校上'], status: 'planned' },
      { edition: '抄本（十卷，GJ2303664）', holder: '上海圖書館', href: commons('Shanghai 元豐九域志十卷.pdf'), pageCount: 251, status: 'planned' }] },

    { title: '輿地廣記', by: '歐陽忞', volumes: '38卷', credit: '千千结', sources: ['#2887 (千千结, 2026-12-20)'], desc: '題北宋歐陽忞撰，三十八卷，前四卷敘歷代疆域，其後按路分記宋代郡縣沿革。', editions: [
      { edition: '宋刻遞修本（十二冊，中華再造善本影印，ZHSY000152）', year: '960/1279', holder: ZHSY, href: commons('ZHSY000152 輿地廣記三十八卷 (宋)歐陽忞 撰 宋刻遞修本.pdf'), volumes: '12冊', pageCount: 417, status: 'planned' },
      { edition: '清嘉慶間王士和手鈔本（四冊，NCL-03186）', year: '1796/1820', holder: NCL, href: commons('NCL-03186 輿地廣記.pdf'), volumes: '4冊', pageCount: 370, brief: '黃丕烈題記。', status: 'planned' },
      { edition: '《四庫全書》本（八冊）', year: '1782', holder: '浙江大學圖書館', href: commons('CADAL06061230 輿地廣記·卷一~卷五.djvu'), aliases: [commons('CADAL06061231 輿地廣記·卷六~卷九.djvu'), commons('CADAL06061232 輿地廣記·卷十~卷十三.djvu'), commons('CADAL06061233 輿地廣記·卷十四~卷十八.djvu'), commons('CADAL06061234 輿地廣記·卷十九~卷二十三.djvu'), commons('CADAL06061235 輿地廣記·卷二十四~卷二十九.djvu'), commons('CADAL06061236 輿地廣記·卷三十~卷三十四.djvu'), commons('CADAL06061237 輿地廣記·卷三十五~卷三十八.djvu')], volumes: '8冊', pageCount: 1144, sources: ['書前提要（掃描第4頁）: 乾隆四十六年十二月恭校上（公曆1782年）'], status: 'planned' }] },

    { title: '通鑑地理通釋', by: '王應麟', volumes: '14卷', credit: '千千结', sources: ['#2887 (千千结, 2026-12-20)'], desc: '南宋王應麟撰，十四卷，考訂《資治通鑑》所見地名異同、沿革與險要。', editions: [
      { edition: '明崇禎刻本（毛晉閱，六冊）', year: '1628/1644', holder: '天一閣博物院', href: commons('Tianyige-330000-1705-0000563 通鑑地理通釋十四卷 宋王應麟著 明毛晉閱 明崇禎刻本.pdf'), volumes: '6冊', pageCount: 455, status: 'planned' },
      { edition: '元後至元七年（1340）慶元路儒學刊玉海附刻本（七冊，NCL-01747）', year: '1340', holder: NCL, href: commons('NCL-01747 通鑑地理通釋.pdf'), volumes: '7冊', pageCount: 366, status: 'planned' },
      { edition: '清抄本（十四卷，GJ2300997）', year: '1644/1911', holder: '上海圖書館', href: commons('Shanghai 通鑑地理通釋十四卷.pdf'), pageCount: 457, status: 'planned' }] },

    { title: '島夷志略', by: '汪大淵', volumes: '1卷', credit: '千千结', sources: ['#2887 (千千结, 2026-12-20)'], desc: '元汪大淵撰，一卷，記其所歷東南亞、南亞、阿拉伯至東非各地的風土、物產與貿易。', editions: [
      { edition: '清彭氏知聖道齋抄本（一卷，善08103）', year: '1644/1911', holder: NLC, href: commons('NLC892-411999014806-116353 島夷志略.pdf'), pageCount: 47, brief: '清彭元瑞校；10行24字，黑格，白口，四周單邊。', status: 'planned' },
      { edition: '民國二十五年（1936）北平文殿閣書莊本（島夷志略校注，藤田豐八校注）', year: '1936', holder: '國立臺灣大學圖書館', href: commons('NTUL-9900013369 島夷志略校注.pdf'), pageCount: 186, status: 'planned' },
      { edition: '《國學文庫》本（島夷志略校注，藤田豐八校注，文殿閣書店）', year: '1936', holder: NLC, href: commons('NLC511-01052849-74154 國學文庫·島夷志略校注.pdf'), pageCount: 182, sources: ['封底（掃描第182頁）: 中華民國二十五年二月重印'], status: 'planned' }] },
    { title: '徐霞客遊記', by: '徐弘祖', volumes: '不分卷', credit: '千千结', sources: ['#2891 (千千结, 2026-12-20)'], desc: '明徐弘祖撰，記其遍遊山川的行程與地理觀察。', editions: [
      { edition: '清嘉慶十三年（1808）江陰葉廷甲水心齋刻本（地800/785.2）', year: '1808', holder: NLC, href: commons('NLC403-312001066878-5128 徐霞客遊記 卷一.pdf'), links: [{ label: '各卷掃描', href: 'https://commons.wikimedia.org/wiki/Category:徐霞客遊記' }], brief: '國圖分卷掃描。', status: 'planned' },
      { edition: '清鮑氏知不足齋抄本（五冊，善本書號11031）', year: '1644/1911', holder: NLC, href: commons('NLC892-411999019309-38764 徐霞客遊記 第1冊.pdf'), aliases: [commons('NLC892-411999019309-38765 徐霞客遊記 第2冊.pdf'), commons('NLC892-411999019309-38766 徐霞客遊記 第3冊.pdf'), commons('NLC892-411999019309-38805 徐霞客遊記 第4冊.pdf'), commons('NLC892-411999019309-38806 徐霞客遊記 第5冊.pdf')], volumes: '5冊', pageCount: 467, brief: '清鮑廷博校，吳騫、唐翰題跋；10行23或24字，黑格，黑口，左右雙邊。', status: 'planned' },
      { edition: '清鮑氏知不足齋抄本（中華再造善本影印，ZHSY100244）', year: '1644/1911', holder: ZHSY, href: commons('ZHSY100244 徐霞客遊記 明徐弘祖撰 清鮑氏知不足齋抄本.pdf'), pageCount: 450, status: 'planned' }] },
    { title: '讀史方輿紀要', by: '顧祖禹', volumes: '130卷', credit: '千千结', sources: ['#2891 (千千结, 2026-12-20)'], desc: '清顧祖禹撰，一百三十卷，附輿圖要覽四卷，按地域考訂古今地理沿革與形勢。', editions: [
      { edition: '清嘉慶刻本（一百三十卷，附輿圖要覽四卷，四十八冊）', year: '1796/1820', holder: '天一閣博物院', href: commons('Tianyige-330000-1705-0002090 讀史方輿紀要一百三十卷輿圖要覽四卷 清顧祖禹輯著 清彭元瑞校定 清龍萬育校刊 清嘉慶刻本.pdf'), volumes: '48冊', pageCount: 5191, brief: '清彭元瑞校定，清龍萬育校刊。', status: 'planned' },
      { edition: '清錦裏龍萬育刻本（一百三十卷，附輿圖要覽，六十四冊，索書號地88/822.4）', year: '1644/1911', holder: NLC, href: commons('NLC403-312001054604-15902 讀史方輿紀要 卷一.pdf'), links: [{ label: '各卷掃描', href: 'https://commons.wikimedia.org/wiki/Category:讀史方輿紀要' }], volumes: '64冊', brief: '國圖分卷掃描。', status: 'planned' }] },
    { title: '天下郡國利病書', by: '顧炎武', volumes: '120卷', credit: '千千结', sources: ['#2891 (千千结, 2026-12-20)'], desc: '清顧炎武撰，一百二十卷，輯錄明代各省郡國利病、賦役、水利與邊防資料。', editions: [
      { edition: '清光緒五年（1879）蜀南桐花書屋薛氏家塾刻本（一百二十卷，五十四冊，索書號地88/8226.2）', year: '1879', holder: NLC, href: commons('NLC403-312001057452-1411 天下郡國利病書 卷一.pdf'), links: [{ label: '各卷掃描', href: 'https://commons.wikimedia.org/wiki/Category:天下郡國利病書' }], volumes: '54冊', brief: '國圖分卷掃描。', status: 'planned' }] },
    { title: '海國圖志', by: '魏源', volumes: '100卷', credit: '千千结', sources: ['#2891 (千千结, 2026-12-20)'], desc: '清魏源撰，一百卷，採輯中外資料記世界各國地理、政制、海防與貿易。', editions: [
      { edition: '清光緒二年（1876）平慶涇固道署重刊本（一百卷，二十四冊）', year: '1876', holder: WUL, href: commons('WUL-ru01 03176 海國圖志 01.pdf'), aliases: [...Array.from({ length: 23 }, (_, i) => commons(`WUL-ru01 03176 海國圖志 ${String(i + 2).padStart(2, '0')}.pdf`))], volumes: '24冊', pageCount: 2461, brief: '早稻田大學圖書館藏。', status: 'planned' },
      { edition: '清光緒刻本（一百卷，首一卷，二十四冊）', year: '1875/1908', holder: '天一閣博物院', href: commons('Tianyige-330000-1705-0018877 海國圖志一百卷首 清魏源撰 清光緒刻本.pdf'), volumes: '24冊', pageCount: 2378, status: 'planned' }] },
    { title: '越絕書', by: '舊題袁康撰', volumes: '15卷', credit: '千千结', sources: ['#2891 (千千结, 2026-12-20)'], desc: '舊題漢袁康撰，十五卷，記吳越史地、人物與傳說。', editions: [
      { edition: '明嘉靖二十四年（1545）孔天胤刊本（十五卷，二冊，索書號204.21 02107）', year: '1545', holder: NCL, href: commons('NCL-02107 越絕書.pdf'), volumes: '2冊', pageCount: 147, brief: '9行16字，左右雙欄，白口，單魚尾。', status: 'planned' },
      { edition: '明嘉靖三十三年（1554）張佳胤雙柏堂刊本（十五卷，二冊，索書號204.21 02111）', year: '1554', holder: NCL, href: commons('NCL-02111 越絕書.pdf'), volumes: '2冊', pageCount: 159, brief: '8行17字，雙欄，白口，單魚尾。', status: 'planned' },
      { edition: '明萬曆十四年（1586）馮念祖臥龍山房刊本（十五卷，二冊，索書號204.21 02112）', year: '1586', holder: NCL, href: commons('NCL-02112 越絕書.pdf'), volumes: '2冊', pageCount: 170, brief: '8行17字，左右雙欄，白口，單魚尾。', status: 'planned' },
      { edition: '明嘉靖刻本（十五卷）', year: '1522/1566', holder: '天一閣博物院', href: commons('Tianyige-330000-1705-0000147 越絕書十五卷 漢袁康撰 明嘉靖刻本.pdf'), pageCount: 129, status: 'planned' }] },
    { title: '華陽國志', by: '常璩', volumes: '12卷', credit: '千千结', sources: ['#2894 (千千结, 2026-12-20)'], desc: '東晉常璩撰，十二卷，記巴蜀歷史地理與人物。', editions: [
      { edition: '明末武林何允中刊《漢魏叢書》本（十二卷，二冊，索書號203.1 01975）', year: '1368/1644', holder: NCL, href: commons('NCL-01975 華陽國志.pdf'), volumes: '2冊', pageCount: 285, status: 'planned' }] },
    { title: '景定建康志', by: '周應合撰，馬光祖修', volumes: '50卷', credit: '千千结', sources: ['#2894 (千千结, 2026-12-20)'], desc: '南宋景定二年（1261）周應合撰、馬光祖主修，五十卷，記建康府城地理、建置與人物。', editions: [
      { edition: '清嘉慶六年（1801）金陵孫忠愍祠刻本（五十卷，十六冊，索書號地220.11/259）', year: '1801', holder: NLC, href: 'https://commons.wikimedia.org/wiki/File:NLC403-312001076160-152458_%E6%99%AF%E5%AE%9A%E5%BB%BA%E5%BA%B7%E5%BF%97_%E6%B8%85%E5%98%89%E6%85%B66%E5%B9%B4%281801%29_%E5%8D%B7%E4%B8%80.pdf', links: [{ label: '各卷掃描', href: 'https://commons.wikimedia.org/wiki/Category:景定建康志' }], volumes: '16冊', brief: '國圖分卷掃描。', status: 'planned' }] },
    { title: '嶺外代答', by: '周去非', volumes: '10卷', credit: '千千结', sources: ['#2894 (千千结, 2026-12-20)'], desc: '南宋周去非撰，十卷，記嶺外地理、外國、風土與物產。', editions: [
      { edition: '民國二十六年（1937）鉛活字本（十卷）', year: '1937', holder: NLK, href: commons('CNTS-00047696697 嶺外代答.pdf'), pageCount: 172, brief: '韓國國立中央圖書館藏。', status: 'planned' }] },
    { title: '瀛涯勝覽', by: '馬歡', volumes: '1卷', credit: '千千结', sources: ['#2894 (千千结, 2026-12-20)'], desc: '明馬歡撰，一卷，記隨鄭和出使西洋所歷各國與地區的風土物產。', editions: [
      { edition: '國學圖書館傳抄本（民國，一卷）', holder: '南京圖書館', href: commons('NJlib-0097038-0001 瀛涯勝覽一卷.pdf'), pageCount: 102, status: 'planned' }] },
    { title: '星槎勝覽', by: '費信', volumes: '2卷', credit: '千千结', sources: ['#2894 (千千结, 2026-12-20)'], desc: '明費信撰，二卷，記隨鄭和下西洋所見各國風土。', editions: [
      { edition: '民國十七年（1928）中山大學語言歷史學研究所鉛印本（二卷）', year: '1928', holder: NLC, href: commons('NLC403-312001072097-14331 星槎勝覽 卷一.pdf'), aliases: [commons('NLC403-312001072097-7657 星槎勝覽 卷二.pdf')], volumes: '2卷', brief: '國圖分卷掃描。', status: 'planned' }] },
    { title: '西洋番國志', by: '鞏珍', volumes: '1卷', credit: '千千结', sources: ['#2894 (千千结, 2026-12-20)'], desc: '明鞏珍撰，一卷，記隨鄭和下西洋所至諸國風土。', editions: [
      { edition: '清彭元瑞知聖道齋抄本（一卷）', year: '1644/1911', holder: NLC, href: commons('NLC892-411999014807-116354 西洋番國志.pdf'), pageCount: 38, brief: '清彭元瑞校。', status: 'planned' }] },
    { title: '水經注', by: '酈道元', volumes: '40卷', credit: '千千结', sources: ['#2462 (千千结, 2026-12-15)'], desc: '北魏酈道元為《水經》作注，四十卷，詳記全國水道地理、古地名與碑刻文獻。', editions: [
      { edition: '四部叢刊初編景上海涵芬樓藏武英殿聚珍版本（十二冊）', year: '1774?', holder: '', href: commons('Sibu Congkan0289-酈道元-水經注-12-01.djvu'), aliases: [commons('Sibu Congkan0290-酈道元-水經注-12-02.djvu'), commons('Sibu Congkan0291-酈道元-水經注-12-03.djvu'), commons('Sibu Congkan0292-酈道元-水經注-12-04.djvu'), commons('Sibu Congkan0293-酈道元-水經注-12-05.djvu'), commons('Sibu Congkan0294-酈道元-水經注-12-06.djvu'), commons('Sibu Congkan0295-酈道元-水經注-12-07.djvu'), commons('Sibu Congkan0296-酈道元-水經注-12-08.djvu'), commons('Sibu Congkan0297-酈道元-水經注-12-09.djvu'), commons('Sibu Congkan0298-酈道元-水經注-12-10.djvu'), commons('Sibu Congkan0299-酈道元-水經注-12-11.djvu'), commons('Sibu Congkan0300-酈道元-水經注-12-12.djvu')], volumes: '12冊', pageCount: 2130, credit: '千千结', sources: ['#zh (千千结, 2026-12-19)', '書前提要（掃描第54頁）: 乾隆三十九年十月恭校上'], status: 'planned' }] },
    { title: '嘉慶重修一統志', by: '穆彰阿等', volumes: '560卷', credit: '千千结', sources: ['#zh (千千结, 2026-12-20)'], desc: '清穆彰阿等奉敕重修，五百六十卷，清代官修全國總志。', editions: [
      { edition: '《四部叢刊續編》影印本（景清史館藏進呈鈔本，二百冊，附索引十冊）', year: '1644/1911', holder: '', href: commons('Sibu Congkan Xubian099-穆彰阿-嘉慶重修一統志-200-001.djvu'), aliases: [...Array.from({ length: 199 }, (_, i) => commons(`Sibu Congkan Xubian${String(100 + i).padStart(3, '0')}-穆彰阿-嘉慶重修一統志-200-${String(i + 2).padStart(3, '0')}.djvu`)), ...Array.from({ length: 10 }, (_, i) => commons(`Sibu Congkan Xubian${299 + i}-穆彰阿-嘉慶重修一統志索引-10-${String(i + 1).padStart(2, '0')}.djvu`))], volumes: '210冊', pageCount: 29318, brief: '景清史館藏進呈鈔本，附索引十卷。', status: 'planned' }] },
  ] },
  { key: 'gazetteers', works: [
    { title: '震澤編', by: '蔡昇撰、王鏊修', volumes: '8卷', desc: '明弘治間修撰之蘇州太湖方志，弘治蘇州刻本為嘉靖蘇式刻本之先聲。', sources: ['#2033 (Syzygy)'], credit: 'Syzygy', editions: [
      { edition: '明弘治十八年（1505）蘇州知府林世遠刻本（臺圖04004）', year: '1505', holder: NCL, credit: 'Syzygy', brief: '弘治蘇州刊本代表，嘉靖蘇式刻本之先聲。', sources: ['#2033 (Syzygy)'], status: 'planned' }] },
    { title: '宛署雜記', by: '沈榜', volumes: '20卷', credit: '千千结', sources: ['#2865 (千千结, 2026-12-19)'], desc: '明沈榜撰，二十卷，記明代宛平縣地理沿革、風俗、賦役與街巷名物。', editions: [
      { edition: '明萬曆二十一年（1593）刻本（二十卷）', year: '1593', holder: '尊経閣文庫', brief: '暫無公開掃描。', status: 'planned' }] },
  ] },
  { key: 'institutions', works: [
    { title: '通典', by: '杜佑', volumes: '200卷', desc: '唐杜佑撰，貞元十七年（801）成書，分食貨、選舉、職官、禮、樂、兵、刑、州郡、邊防九門，為典章制度通史之祖（《四庫總目》史部政書類）。', editions: [
      { edition: '北宋刻本', year: '960/1127', holder: '', credit: 'Syzygy', sources: ['#1885 (Syzygy)'], status: 'planned' }] },
    { title: '文獻通考', by: '馬端臨', volumes: '348卷', credit: '千千结', sources: ['#2462 (千千结, 2026-12-15)'], desc: '宋末元初馬端臨編纂，三百四十八卷、二十四門，通考歷代典章制度與經籍。', editions: [
      { edition: '明嘉靖三年（1524）司禮監刻本（三百四十八卷，一百冊，善本書號08868）', year: '1524', holder: NLC, href: commons('NLC892-411999015552-1551 文獻通考 第1冊.pdf'), links: [{ label: '各冊掃描（100冊）', href: 'https://commons.wikimedia.org/wiki/Category:%E6%96%87%E7%8D%BB%E9%80%9A%E8%80%83' }], volumes: '100冊', credit: 'Syzygy', brief: '10行20字，小字雙行同，黑口，四周雙邊；維基共享收全套100冊PDF（NLC892-411999015552）。', sources: ['#zh (Syzygy, 2026-12-20)', 'Wikimedia Commons NLC書目（2026-12-22查閱）: https://commons.wikimedia.org/wiki/File:NLC892-411999015552-1551_%E6%96%87%E7%8D%BB%E9%80%9A%E8%80%83_%E7%AC%AC1%E5%86%8A.pdf'], status: 'planned' }] },
    { title: '經世大典', volumes: '880卷', desc: '元文宗朝敕修之政書，仿唐宋會要體記元代典章制度；原書已佚，今存輯本。', sources: ['#zh (千千结, 2026-12-18)', '#2759'], credit: '千千结', editions: [
      { edition: '清文廷式抄本《經世大典集本》（不分卷）', year: '1644/1911', holder: '上海圖書館', href: commons('Shanghai 經世大典集本不分卷.pdf'), pageCount: 163, credit: '千千结', status: 'planned' }] },
    { title: '皇明經世實用編', aliases: ['皇明経世実用編'], by: '馮應京輯、戴任校', volumes: '28卷續集2卷', credit: '小隹', sources: ['#3463 (小隹, 2026-12-04)', 'https://www.digital.archives.go.jp/file/1068379'], desc: '明馮應京輯經世致用之文，戴任校。卷二十四論書學，錄草、篆、隸三體字樣。', editions: [
      { edition: '明萬曆三十二年（1604）序刊本（子014-0011，第2冊）', part: '卷二十四書學', pages: '2-59', year: '1604', holder: NAJ, href: 'https://www.digital.archives.go.jp/img/4406867', iiif: 'https://www.digital.archives.go.jp/api/iiif/4406867/manifest.json', credit: '小隹', brief: '草訣、篆法、隸書字樣。卷末戴任識語署萬曆三十一年（1603）。', status: 'planned' }] },
  ] },
]

/** The language a holder's name is written in, where it is not Chinese. */
export const HOLDER_LANG = { [NDL]: 'ja', '国立国語研究所': 'ja', [NAJ]: 'ja', [WUL]: 'ja', [TNM]: 'ja', [KNM]: 'ja', [NNM]: 'ja', [KYU]: 'ja', [NLK]: 'ko', '서울대학교 규장각한국학연구원': 'ko', '京都大学附属図書館': 'ja', '筑波大学附属図書館': 'ja', '京都大学人文科学研究所': 'ja', '宮内庁書陵部': 'ja', '静嘉堂文庫': 'ja', '尊経閣文庫': 'ja', '西尾市岩瀬文庫': 'ja', '高知県立高知城歴史博物館': 'ja', '国文学研究資料館': 'ja', '国際日本文化研究センター（宗田文庫）': 'ja', '皇居三の丸尚蔵館': 'ja', '畠山記念館': 'ja', '人文学オープンデータ共同利用センター（CODH）': 'ja', 'みんなで翻刻': 'ja', '東京大学史料編纂所': 'ja', '東京大学総合図書館': 'ja', '立教大学池袋図書館': 'ja', '漢字字体規範史データセット保存会': 'ja', '古典中国語コーパス共同研究班': 'ja', 'Wikimedia Foundation': 'en', [HYL]: 'en', [IOM]: 'en', [BL]: 'en', [BNF]: 'fr', 'Freer Gallery of Art': 'en', 'Österreichische Nationalbibliothek': 'de', 'University of Washington Libraries': 'en', '東京大學東洋文化研究所': 'ja', '個人蔵（zeb寄贈）': 'ja' }

function normalizeUrl(raw) {
  if (!raw) return ''
  try {
    const u = new URL(raw)
    const hashRoute = u.hash.startsWith('#/') ? u.hash.replace(/\/+$/, '') : ''
    u.hash = ''
    const host = u.hostname.toLowerCase().replace(/^www\./, '')
    if (host === 'dl.ndl.go.jp') {
      const m = u.pathname.match(/\/(?:api\/iiif|info:ndljp\/pid|pid)\/(\d+)/)
      if (m) return `https://dl.ndl.go.jp/pid/${m[1]}`
    }
    if (host === 'commons.wikimedia.org' && u.pathname.startsWith('/wiki/File:')) {
      try {
        return `https://commons.wikimedia.org/wiki/File:${encodeURIComponent(decodeURIComponent(u.pathname.slice('/wiki/File:'.length)).replaceAll(' ', '_'))}`
      } catch {
        // fall through on malformed percent-encoding
      }
    }
    if (host === 'commons.wikimedia.org' && u.pathname.startsWith('/wiki/Special:FilePath/')) {
      try {
        return `https://commons.wikimedia.org/wiki/File:${encodeURIComponent(decodeURIComponent(u.pathname.slice('/wiki/Special:FilePath/'.length)).replaceAll(' ', '_'))}`
      } catch {
        return `https://commons.wikimedia.org/wiki/File:${u.pathname.slice('/wiki/Special:FilePath/'.length)}`
      }
    }
    return u.origin.toLowerCase() + u.pathname.replace(/\/+$/, '') + u.search + hashRoute
  } catch {
    return String(raw).trim().replace(/\/+$/, '')
  }
}

function hydrateAccount(target, accounts) {
  if (!target?.credit || !accounts) return
  const acc = accounts[target.credit]
  if (!acc) return
  target.credit = acc.name || target.credit
  if (!target.creditImage && acc.image) target.creditImage = acc.image
  if (!target.creditUser && acc.user) target.creditUser = acc.user
}

function isIiifManifestUrl(raw) {
  if (!raw || typeof raw !== 'string') return false
  return /\/manifest(?:\.json)?(?:[?#]|$)|\/api\/iiif\/|\/manifests\/[^?#]+\.json(?:[?#]|$)/i.test(raw)
}

function catalogueUrlFromIiif(raw) {
  if (!raw || typeof raw !== 'string') return null
  try {
    const u = new URL(raw)
    const host = u.hostname.toLowerCase().replace(/^www\./, '')
    if (host === 'digital.archives.go.jp') {
      const m = u.pathname.match(/\/api\/iiif\/(\d+)/)
      if (m) return `https://www.digital.archives.go.jp/item/${m[1]}`
    }
    if (host === 'dl.ndl.go.jp') {
      const m = u.pathname.match(/\/api\/iiif\/(\d+)/)
      if (m) return `https://dl.ndl.go.jp/pid/${m[1]}`
    }
    if (host === 'kokusho.nijl.ac.jp') {
      const m = u.pathname.match(/\/biblio\/(\d+)\/manifest/)
      if (m) return `https://kokusho.nijl.ac.jp/biblio/${m[1]}/1`
    }
    if (host === 'jodoshuzensho.jp') {
      const m = u.pathname.match(/\/zojoji\/koryo\/manifests\/(\d+)\/(\d+)\/(\d+)\/koryo_\1_\2_\3\.json$/)
      if (m) return `https://jodoshuzensho.jp/zojoji/koryo/viewer/${m[1]}/${m[2]}/${m[3]}/${m[1]}_${m[2]}_${m[3]}.html`
    }
    if (host === 'content.staatsbibliothek-berlin.de') {
      const m = u.pathname.match(/^\/dc\/(?:PPN)?([0-9A-Za-z]+)\/manifest(?:\.json)?$/i)
      if (m) return `https://digital.staatsbibliothek-berlin.de/werkansicht?PPN=PPN${m[1].toUpperCase()}`
    }
    if (host === 'api.digitale-sammlungen.de') {
      const m = u.pathname.match(/^\/iiif\/presentation\/v2\/(bsb[0-9]+)\/manifest(?:\.json)?$/i)
      if (m) return `https://www.digitale-sammlungen.de/view/${m[1].toLowerCase()}`
    }
  } catch { /* fall through */ }
  return null
}

/** The twenty-four standard histories in their canonical sequence, with 清史稿 after 明史. */
export const ZHENGSHI_ORDER = ['史記', '漢書', '後漢書', '三國志', '晉書', '宋書', '南齊書', '梁書', '陳書', '魏書', '北齊書', '周書', '隋書', '南史', '北史',
  '舊唐書', '新唐書', '舊五代史', '新五代史', '宋史', '遼史', '金史', '元史', '明史', '清史稿']

/** Position of a title in ZHENGSHI_ORDER, by exact name or longest leading name; unknown titles rank last. */
export function zhengshiRank(title) {
  let best = ZHENGSHI_ORDER.length
  let bestLength = 0
  ZHENGSHI_ORDER.forEach((name, index) => {
    if ((title === name || title?.startsWith(name)) && name.length > bestLength) {
      best = index
      bestLength = name.length
    }
  })
  return best
}

/** Keep 正史 to the standard histories in canonical order; other titles filed there move to 其他史籍. */
function arrangeHistories(stages) {
  const histories = stages.find(stage => stage.key === 'histories')
  if (!histories) return stages
  const others = stages.find(stage => stage.key === 'otherHistories')
  const strays = others ? histories.works.filter(work => zhengshiRank(work.title) === ZHENGSHI_ORDER.length) : []
  if (strays.length) others.works.push(...strays)
  histories.works = histories.works
    .filter(work => !strays.includes(work))
    .map((work, index) => ({ work, index }))
    .sort((a, b) => zhengshiRank(a.work.title) - zhengshiRank(b.work.title) || a.index - b.index)
    .map(({ work }) => work)
  return stages
}

/** Date editions whose entry carries no `year` from their label, then list each work's editions oldest first. */
function arrangeEditions(stages) {
  for (const stage of stages) {
    for (const work of stage.works) {
      for (const edition of work.editions) {
        if (edition.year === undefined) edition.year = statedEditionYear(edition.edition)
      }
      work.editions = sortEditionsByYear(work.editions)
    }
  }
  return stages
}

/**
 * Merge live `/api/roadmap/submissions` rows into their matching stage tables,
 * deduplicating against static `STAGES` editions by `source_key` or normalized URL,
 * and hydrating static contributor handles with live account profiles when linked.
 */
const URL_OR_DOMAIN_RE = /^(?:https?:\/\/|mxc:\/\/|www\.|[a-z0-9-]+(?:\.[a-z0-9-]+)+(?:\/|$))/i

function isUrlLikeHolder(value) {
  if (!value || typeof value !== 'string') return false
  const trimmed = value.trim()
  return URL_OR_DOMAIN_RE.test(trimmed) || /https?:\/\//i.test(trimmed)
}

function normalizeSubmissionHolder(value) {
  if (!value || typeof value !== 'string') return ''
  const trimmed = value.trim()
  if (!trimmed || isUrlLikeHolder(trimmed)) return ''
  if (/^national archives of japan$/i.test(trimmed)) return NAJ
  return trimmed
}

function isTemporaryUploadHost(value) {
  if (!value || typeof value !== 'string') return false
  const trimmed = value.trim()
  if (/^file\.mkpo\.li$/i.test(trimmed)) return true
  try {
    return new URL(trimmed).hostname.toLowerCase() === 'file.mkpo.li'
  } catch {
    return false
  }
}

function isTemporaryUploadSubmission(item) {
  return isTemporaryUploadHost(item.holder)
    || isTemporaryUploadHost(item.source_url)
    || isTemporaryUploadHost(item.manifest_url)
    || isTemporaryUploadHost(item.canonical_url)
}

/** Give a work its other titles, leaving out its own; none removes the field. */
function setAliases(work, aliases) {
  const others = [...new Set(aliases ?? [])].filter(alias => alias !== work.title)
  if (others.length) work.aliases = others
  else delete work.aliases
}

/** What an edition takes in: '' for the whole book, else its part. The same scan may be listed once for each. */
const extentOf = edition => edition.part || edition.pages || ''

/** An edition's label with its part, which tells it from the whole book under the same label. */
const partLabel = edition => `${edition.edition}（${extentOf(edition)}）`

/** The editions a label or link of an override names, by the closest kind of match that finds any. The whole book
 *  answers before a part of it does. */
function matchingEditions(editions, matchStr) {
  const m = String(matchStr || '').trim()
  if (!m) return []
  const url = normalizeUrl(m)
  const tests = [
    e => e.edition === m,
    e => isPartOfBook(e) && partLabel(e) === m,
    e => url && (normalizeUrl(e.href) === url || normalizeUrl(e.iiif) === url),
    e => typeof e.edition === 'string' && e.edition.includes(m),
  ]
  for (const test of tests) {
    const found = editions.filter(test)
    const whole = found.filter(e => !isPartOfBook(e))
    if (found.length) return whole.length ? whole : found
  }
  return []
}

export function applyRoadmapOverrides(stages, overrides = []) {
  if (!Array.isArray(overrides) || !overrides.length) return stages
  const byStage = new Map(stages.map(stage => [stage.key, stage]))
  const findWork = (title) => {
    for (const stage of stages) {
      const idx = stage.works.findIndex(w => w.title === title)
      if (idx !== -1) return { stage, idx, work: stage.works[idx] }
    }
    return null
  }
  const matchEditionIdx = (editions, matchStr) => editions.indexOf(matchingEditions(editions, matchStr)[0])

  for (const ov of overrides) {
    if (!ov || typeof ov !== 'object') continue
    const patch = (ov.patch && typeof ov.patch === 'object') ? ov.patch : {}
    const found = findWork(ov.work_title)
    if (ov.target_type === 'work' && ov.op === 'add_work') {
      if (found || !ov.work_title) continue
      const targetStage = byStage.get(patch.stage)
      if (!targetStage) continue
      const created = { title: ov.work_title, editions: [] }
      for (const key of ['by', 'volumes', 'desc', 'credit', 'lang']) {
        if (Object.hasOwn(patch, key) && patch[key]) created[key] = patch[key]
      }
      setAliases(created, patch.aliases)
      targetStage.works.push(created)
      continue
    }
    if (!found) continue
    if (ov.target_type === 'work') {
      if (ov.op === 'delete') {
        found.stage.works.splice(found.idx, 1)
      } else if (ov.op === 'merge_work') {
        const dest = findWork(patch.merge_into)
        if (dest && dest.work !== found.work) {
          for (const ed of found.work.editions) {
            const u = normalizeUrl(ed.href)
            const listed = dest.work.editions.some(e => extentOf(e) === extentOf(ed)
              && ((u && normalizeUrl(e.href) === u) || e.edition === ed.edition))
            if (!listed) dest.work.editions.push(ed)
          }
          setAliases(dest.work, [...(dest.work.aliases ?? []), ...(found.work.aliases ?? [])])
          found.stage.works.splice(found.idx, 1)
        }
      } else if (ov.op === 'patch') {
        for (const key of ['title', 'by', 'volumes', 'desc', 'credit', 'lang']) {
          if (Object.hasOwn(patch, key)) {
            if (patch[key]) found.work[key] = patch[key]
            else delete found.work[key]
          }
        }
        // A new title may be one of the other titles.
        setAliases(found.work, Object.hasOwn(patch, 'aliases') ? patch.aliases : found.work.aliases)
        if (Object.hasOwn(patch, 'stage') && patch.stage && patch.stage !== found.stage.key) {
          const nextStage = byStage.get(patch.stage)
          if (nextStage) {
            found.stage.works.splice(found.idx, 1)
            nextStage.works.push(found.work)
          }
        }
      }
    } else if (ov.target_type === 'edition') {
      if (ov.op === 'add_edition') {
        const created = {
          edition: patch.edition || '',
          holder: patch.holder ?? '',
          status: patch.status || 'planned',
        }
        for (const key of ['year', 'href', 'iiif', 'brief', 'volumes', 'part', 'pages', 'credit']) {
          if (Object.hasOwn(patch, key) && patch[key]) created[key] = patch[key]
        }
        if (!created.credit && found.work.credit) created.credit = found.work.credit
        const normHref = normalizeUrl(created.href)
        const dup = found.work.editions.some(
          e => extentOf(e) === extentOf(created)
            && ((normHref && normalizeUrl(e.href) === normHref) || (created.edition && e.edition === created.edition)),
        )
        if (!dup && (created.edition || created.href || created.iiif)) {
          found.work.editions.push(created)
        }
        continue
      }
      const edIdx = matchEditionIdx(found.work.editions, ov.edition_match)
      if (edIdx === -1) {
        const matchStr = String(ov.edition_match || '').trim()
        const isOpenPlaceholder = !matchStr || matchStr === '(版本待定)' || matchStr === '版本待定'
        if (ov.op === 'patch' && found.work.editions.length === 0 && isOpenPlaceholder) {
          const created = {
            edition: patch.edition || '',
            holder: patch.holder ?? '',
            status: patch.status || 'planned',
          }
          for (const key of ['year', 'href', 'iiif', 'brief', 'volumes', 'part', 'pages', 'credit']) {
            if (Object.hasOwn(patch, key) && patch[key]) created[key] = patch[key]
          }
          if (!created.credit && found.work.credit) created.credit = found.work.credit
          if (created.edition || created.href || created.iiif) found.work.editions.push(created)
        }
        continue
      }
      if (ov.op === 'delete') {
        found.work.editions.splice(edIdx, 1)
      } else if (ov.op === 'patch') {
        applyEditionPatch(found.work.editions[edIdx], patch)
      }
    }
  }
  return stages
}

/**
 * Where a new date for each edition is saved: its own submission, or an override of the catalogue entry named by its
 * label, by the label with its part, or by its scan link. An edition none of them names alone has no entry.
 * @returns {Map<object, { key: string, submission?: string, work_title?: string, edition_match?: string }>}
 */
export function editionYearTargets(stages) {
  const targets = new Map()
  const titles = new Set()
  for (const work of stages.flatMap(stage => stage.works)) {
    // An override finds its work by title, the first of that name.
    const reached = !titles.has(work.title)
    titles.add(work.title)
    const entries = work.editions.filter(edition => !edition.submissionId)
    for (const edition of work.editions) {
      if (edition.submissionId) {
        targets.set(edition, { key: `submission:${edition.submissionId}`, submission: edition.submissionId })
        continue
      }
      if (!reached) continue
      // The Worker keeps 300 characters of a name.
      const names = [edition.edition, isPartOfBook(edition) ? partLabel(edition) : '', edition.href].map(name => (name ?? '').slice(0, 300))
      const match = names.find((name) => {
        const named = matchingEditions(entries, name)
        return named.length === 1 && named[0] === edition
      })
      if (match) targets.set(edition, { key: `edition:${work.title}:${match}`, work_title: work.title, edition_match: match })
    }
  }
  return targets
}

function applyEditionPatch(ed, patch) {
  const wasWhole = !isPartOfBook(ed)
  for (const key of ['edition', 'holder', 'href', 'iiif', 'brief', 'volumes', 'part', 'pages', 'credit', 'status']) {
    if (Object.hasOwn(patch, key)) {
      if (patch[key] || key === 'holder') ed[key] = patch[key]
      else delete ed[key]
    }
  }
  if (wasWhole && isPartOfBook(ed)) ed.narrowed = true
  // An emptied year marks the edition undated; a relabelled edition follows the date its new label states.
  if (Object.hasOwn(patch, 'year')) ed.year = patch.year || null
  else if (patch.edition && ed.year !== null) ed.year = statedEditionYear(patch.edition) ?? ed.year
}

export function editionManifests(edition) {
  return [...new Set([edition.iiif, ...(edition.volume_manifests ?? [])].filter(Boolean))]
}

export function mergeSubmissions(stages = STAGES, submissions = [], accounts = null, overrides = []) {
  const cloned = stages.map(stage => ({
    ...stage,
    works: stage.works.map(work => {
      const w = {
        ...work,
        credit: work.credit ?? stage.defaultCredit,
        editions: work.editions.map(ed => {
          const e = { ...ed }
          hydrateAccount(e, accounts)
          return e
        }),
      }
      hydrateAccount(w, accounts)
      return w
    }),
  }))

  applyRoadmapOverrides(cloned, overrides)
  if (accounts) {
    for (const stage of cloned) {
      for (const work of stage.works) {
        hydrateAccount(work, accounts)
        for (const ed of work.editions) hydrateAccount(ed, accounts)
      }
    }
  }

  if (!Array.isArray(submissions) || !submissions.length) return arrangeHistories(arrangeEditions(cloned))

  const byStage = new Map(cloned.map(stage => [stage.key, stage]))
  const bySource = new Map()
  const byUrl = new Map()
  const byTitleEdition = new Map()
  const byTitle = new Map()
  const byWorkTitle = new Map()
  for (const stage of cloned) {
    for (const work of stage.works) {
      // Nor does it stand for a work listed by its parts only: the whole book gets its own row there.
      const partsOnly = work.editions.length && work.editions.every(e => isPartOfBook(e) && !e.narrowed)
      if (!partsOnly) byTitle.set(`${stage.key}\0${work.title}`, work)
      if (!byWorkTitle.has(work.title)) byWorkTitle.set(work.title, work)
      for (const edition of work.editions) {
        // A submission is a whole book, so it never stands for a part from the same scan, unless that entry was the
        // whole book until an override narrowed it.
        if (isPartOfBook(edition) && !edition.narrowed) continue
        if (edition.source) bySource.set(edition.source, edition)
        const norm = normalizeUrl(edition.href)
        if (norm) byUrl.set(norm, edition)
        for (const manifest of editionManifests(edition)) byUrl.set(normalizeUrl(manifest), edition)
        for (const alias of edition.aliases ?? []) {
          const normAlias = normalizeUrl(alias)
          if (normAlias) byUrl.set(normAlias, edition)
        }
        for (const link of edition.links ?? []) {
          const normLink = normalizeUrl(link.href)
          if (normLink) byUrl.set(normLink, edition)
        }
        if (edition.edition) byTitleEdition.set(`${stage.key}\0${work.title}\0${edition.edition}`, edition)
      }
    }
  }

  for (const item of submissions) {
    if (!item || item.status === 'rejected' || isTemporaryUploadSubmission(item)) continue
    const manifests = item.volume_manifests?.length > 1
      ? item.volume_manifests : [item.manifest_url].filter(isIiifManifestUrl)
    const creditName = item.credit?.name ?? null
    const creditImage = item.credit?.image ?? null
    const isBackfill = typeof item.id === 'string' && (item.id.startsWith('static-') || item.id.startsWith('backfill-'))
    const submittedAt = !isBackfill && item.created_at ? item.created_at : null

    const matched = (item.source_key && bySource.get(item.source_key))
      || byUrl.get(normalizeUrl(item.source_url))
      || byUrl.get(normalizeUrl(item.manifest_url))
      || byUrl.get(normalizeUrl(item.canonical_url))
      || (item.edition ? byTitleEdition.get(`${item.stage}\0${item.title}\0${item.edition}`) : null)
      || (!item.edition ? byTitle.get(`${item.stage}\0${item.title}`) : null)
      || null

    if (matched) {
      if (matched.year === undefined && item.year) matched.year = item.year
      if (!matched.iiif && isIiifManifestUrl(item.manifest_url)) matched.iiif = item.manifest_url
      matched.volume_manifests = [...new Set([...editionManifests(matched), ...manifests])]
      for (const manifest of manifests) byUrl.set(normalizeUrl(manifest), matched)
      if (!matched.credit && creditName) {
        matched.credit = creditName
        hydrateAccount(matched, accounts)
      }
      if (!matched.creditImage && creditImage && (!matched.credit || matched.credit === creditName)) {
        matched.creditImage = creditImage
      }
      if (!isBackfill && item.note && !matched.note) matched.note = item.note
      if (submittedAt && (!matched.submittedAt || submittedAt > matched.submittedAt)) {
        matched.submittedAt = submittedAt
      }
      continue
    }
    // Backfilled rows mirror the static catalogue; once the catalogue row is gone, do not bring it back.
    if (isBackfill) continue

    const stage = byStage.get(item.stage) ?? byStage.get('dictionaries')
    if (!stage) continue

    const iiif = isIiifManifestUrl(item.manifest_url) ? item.manifest_url : undefined
    const catalogueHref = item.source_url || (iiif ? catalogueUrlFromIiif(iiif) : item.manifest_url) || undefined
    const newEdition = {
      edition: item.edition || 'IIIF',
      year: item.year || undefined,
      holder: normalizeSubmissionHolder(item.holder),
      href: catalogueHref,
      iiif,
      volume_manifests: manifests,
      source: item.source_key || undefined,
      credit: creditName || undefined,
      creditImage,
      pageCount: item.page_count ?? null,
      note: item.note || undefined,
      submittedAt,
      submissionId: item.id || undefined,
      status: item.status === 'published' || item.status === 'underway' ? item.status : 'planned',
    }
    const existingWork = stage.works.find(w => w.title === item.title) ?? byWorkTitle.get(item.title)
    // Apply edition-level patch/delete overrides recorded after this live submission so edits stick,
    // matching against the full work's editions to preserve exact-match precedence over substring matches.
    if (Array.isArray(overrides) && overrides.length) {
      let removed = false
      let patched = false
      const pool = existingWork ? [...existingWork.editions, newEdition] : [newEdition]
      for (const ov of overrides) {
        if (!ov || ov.target_type !== 'edition' || (ov.op !== 'patch' && ov.op !== 'delete')) continue
        if (ov.work_title !== item.title) continue
        if (ov.updated_at && item.created_at && ov.updated_at < item.created_at) continue
        if (!matchingEditions(pool, ov.edition_match).includes(newEdition)) continue
        if (ov.op === 'delete') {
          removed = true
          break
        }
        applyEditionPatch(newEdition, ov.patch && typeof ov.patch === 'object' ? ov.patch : {})
        patched = true
      }
      if (removed) continue
      if (patched && (byUrl.has(normalizeUrl(newEdition.href))
        || (newEdition.edition && byTitleEdition.has(`${item.stage}\0${item.title}\0${newEdition.edition}`)))) {
        continue
      }
    }
    hydrateAccount(newEdition, accounts)

    if (existingWork) {
      existingWork.editions.push(newEdition)
      if (submittedAt && (!existingWork.submittedAt || submittedAt > existingWork.submittedAt)) {
        existingWork.submittedAt = submittedAt
      }
    } else {
      const created = {
        title: item.title,
        credit: creditName || undefined,
        creditImage,
        submittedAt,
        editions: [newEdition],
      }
      // Overrides ran before this work was here, so its other titles are read from them now.
      setAliases(created, overrides?.findLast?.(ov => ov?.target_type === 'work' && ov.op === 'patch'
        && ov.work_title === item.title && ov.patch?.aliases)?.patch.aliases)
      hydrateAccount(created, accounts)
      stage.works.push(created)
      if (!byWorkTitle.has(item.title)) byWorkTitle.set(item.title, created)
    }
    if (newEdition.source) bySource.set(newEdition.source, newEdition)
    for (const u of [newEdition.href, item.source_url, item.manifest_url, item.canonical_url, ...manifests]) {
      const norm = normalizeUrl(u)
      if (norm) byUrl.set(norm, newEdition)
    }
  }

  return arrangeHistories(arrangeEditions(cloned))
}

/** Split a community note into readable text and links for generated volume-URL lines. */
export function parseCommunityNote(raw) {
  const lines = String(raw ?? '').trim().split(/\r?\n/)
  const kept = []
  const links = []
  for (const line of lines) {
    const match = line.match(/^(?:Additional volumes \((\d+) total\)|(\d+) volumes?):\s*(.+)$/)
    if (match) {
      const parts = match[3].split(/,\s+/).map(url => url.trim()).filter(Boolean)
      if (parts.length && parts.every(url => /^https?:\/\//i.test(url))) {
        const start = match[1] ? 2 : 1
        const urls = [...new Set(parts)]
        urls.forEach((href, index) => links.push({ label: String(start + index), href }))
        continue
      }
    }
    kept.push(line)
  }
  return { text: kept.join('\n').trim(), links }
}

/** How many rows stand at each status; a work with no edition chosen is one planned row. */
export function tally(stages = STAGES) {
  const count = { published: 0, underway: 0, planned: 0 }
  for (const stage of stages) for (const work of stage.works) {
    if (!work.editions.length) count.planned++
    for (const edition of work.editions) count[edition.status]++
  }
  return count
}

/** Whether an edition takes in one part of its book only. */
export function isPartOfBook(edition) {
  return Boolean(edition.part || edition.pages)
}

/** Detailed edition, work, holder and per-stage counts for the roadmap summary. */
export function detailedTally(stages = STAGES) {
  const editions = { published: 0, underway: 0, planned: 0, chosen: 0, open: 0, total: 0 }
  const works = { published: 0, underway: 0, planned: 0, total: 0 }
  const holders = new Set()
  /** @type {Record<string, { editions: { published: number, underway: number, planned: number, chosen: number, open: number, total: number }, works: { published: number, underway: number, planned: number, total: number } }>} */
  const byStage = {}

  for (const stage of stages) {
    const se = { published: 0, underway: 0, planned: 0, chosen: 0, open: 0, total: 0 }
    const sw = { published: 0, underway: 0, planned: 0, total: 0 }
    for (const work of stage.works) {
      sw.total++
      works.total++
      if (!work.editions.length) {
        se.planned++; se.open++; se.total++
        editions.planned++; editions.open++; editions.total++
        sw.planned++; works.planned++
        continue
      }
      let hasPublished = false
      let hasUnderway = false
      for (const edition of work.editions) {
        se[edition.status]++; se.chosen++; se.total++
        editions[edition.status]++; editions.chosen++; editions.total++
        if (edition.holder) holders.add(edition.holder)
        // A published part leaves the rest of the work open.
        if (edition.status === 'published' && !isPartOfBook(edition)) hasPublished = true
        else if (edition.status !== 'planned') hasUnderway = true
      }
      const wStatus = hasPublished ? 'published' : hasUnderway ? 'underway' : 'planned'
      sw[wStatus]++
      works[wStatus]++
    }
    byStage[stage.key] = { editions: se, works: sw }
  }
  return { editions, works, holders: holders.size, byStage }
}

/** Look up live published counts (`{ books, pages, crops }`) for one roadmap edition from `/atlas/collection/status`. */
export function editionStats(edition, published) {
  if (!edition?.source || !published) return null
  return published.by_book?.[edition.source] ?? published.by_prefix?.[edition.source] ?? null
}

/** Aggregate live published volumes, pages and crops across all roadmap editions that have live counts. */
export function publishedTotals(stages = STAGES, published = null) {
  const totals = { editions: 0, books: 0, pages: 0, crops: 0 }
  if (!published) return totals
  for (const stage of stages) {
    for (const work of stage.works) {
      for (const edition of work.editions) {
        const stats = editionStats(edition, published)
        if (!stats) continue
        totals.editions++
        totals.books += stats.books ?? 0
        totals.pages += stats.pages ?? 0
        totals.crops += stats.crops ?? 0
      }
    }
  }
  return totals
}

/** A key over 240 characters keeps its start and ends in a checksum (FNV-1a) of the whole, so that two long ones differ. */
function shortened(key) {
  if (key.length <= 240) return key
  let sum = 0x811c9dc5
  for (let i = 0; i < key.length; i++) sum = Math.imul(sum ^ key.charCodeAt(i), 0x01000193)
  return `${key.slice(0, 231)}#${(sum >>> 0).toString(16).padStart(8, '0')}`
}

/** Stable, bounded vote key for a roadmap row (chosen edition or open work). */
export function roadmapItemKey(work, edition = null) {
  let raw
  if (edition) {
    if (edition.source) raw = `src:${edition.source}`
    else if (edition.href) {
      let norm = normalizeUrl(edition.href)
      try { norm = decodeURIComponent(norm) } catch {}
      raw = `url:${work?.title ?? ''}|${norm}`
    } else raw = `ed:${work?.title ?? ''}|${edition.edition ?? ''}|${edition.holder ?? ''}`
    const extent = extentOf(edition)
    if (extent) raw = shortened(`part:${extent}|${raw}`)
  } else {
    raw = `work:${work?.title ?? ''}${work?.by ? `|${work.by}` : ''}`
  }
  return raw.replace(/[\u0000-\u001f\u007f]/g, '').trim().slice(0, 240)
}

/** Total priority votes across a work's non-published rows. */
export function workVoteTotal(work, voteCounts = null) {
  if (!voteCounts || !work) return 0
  if (!work.editions?.length) return Number(voteCounts[roadmapItemKey(work)] ?? 0)
  let total = 0
  for (const edition of work.editions) {
    if (edition.status === 'published') continue
    total += Number(voteCounts[roadmapItemKey(work, edition)] ?? 0)
  }
  return total
}

/** Return works sorted descending by priority vote count, preserving original order on ties. */
export function sortWorksByVotes(works, voteCounts = null) {
  if (!voteCounts || !works?.length) return works
  return works
    .map((work, index) => ({ work, index, votes: workVoteTotal(work, voteCounts) }))
    .sort((a, b) => (b.votes - a.votes) || (a.index - b.index))
    .map(entry => entry.work)
}

/** Return works sorted newest-first by latest community submission timestamp, preserving original order for un-timestamped works. */
export function sortWorksByNewest(works) {
  if (!works?.length) return works
  return works
    .map((work, index) => {
      let latest = work.submittedAt ?? ''
      for (const ed of work.editions ?? []) {
        if (ed.submittedAt && ed.submittedAt > latest) latest = ed.submittedAt
      }
      return { work, index, latest }
    })
    .sort((a, b) => {
      if (a.latest && b.latest) return b.latest.localeCompare(a.latest) || (a.index - b.index)
      if (a.latest) return -1
      if (b.latest) return 1
      return a.index - b.index
    })
    .map(entry => entry.work)
}

/** Filter roadmap stages and editions by status ('published' | 'underway' | 'planned' | 'open'). */
export function filterStagesByStatus(stages = STAGES, statusFilter = null) {
  if (!statusFilter) return stages
  const out = []
  for (const stage of stages) {
    const works = []
    for (const work of stage.works) {
      if (statusFilter === 'open') {
        if (!work.editions.length) works.push(work)
        continue
      }
      if (!work.editions.length) {
        if (statusFilter === 'planned') works.push(work)
        continue
      }
      const matched = work.editions.filter(ed => ed.status === statusFilter)
      if (matched.length) works.push({ ...work, editions: matched })
    }
    if (works.length) out.push({ ...stage, works })
  }
  return out
}

/**
 * Filter roadmap stages and works by a free-text keyword query across work title, other titles, author,
 * description, edition label, holder, and brief (space-separated tokens must all match).
 */
export function filterStagesByQuery(stages = STAGES, query = '') {
  const tokens = foldCjkForSearch(query).trim().split(/\s+/).filter(Boolean)
  if (!tokens.length) return stages
  const out = []
  for (const stage of stages) {
    const works = []
    for (const work of stage.works) {
      const haystack = foldCjkForSearch([
        work.title,
        ...(work.aliases ?? []),
        work.by,
        work.desc,
        ...(work.editions ?? []).flatMap(ed => [ed.edition, ed.part, ed.holder, ed.brief]),
      ].filter(Boolean).join(' '))
      if (tokens.every(tok => haystack.includes(tok))) works.push(work)
    }
    if (works.length) out.push({ ...stage, works })
  }
  return out
}

const VOLUME_COLLATOR = new Intl.Collator(undefined, { numeric: true, sensitivity: 'base' })

/**
 * Filter, naturally sort, and label per-volume `/atlas/books` rows for one roadmap edition.
 * Duplicate short labels (e.g. multi-fascicle radical sections) are disambiguated with their ID suffix.
 */
export function editionVolumes(books = [], source = '', workTitle = '') {
  if (!source || !Array.isArray(books) || !books.length) return []
  const exact = source.includes(':')
  const prefix = `${source}:`
  const matched = books
    .filter(b => b?.id && (exact ? b.id === source : b.id.startsWith(prefix)))
    .map(b => {
      const suffix = b.id.includes(':') ? b.id.slice(b.id.indexOf(':') + 1) : b.id
      let base = String(b.title ?? '').split('（')[0].trim()
      if (!base.includes('(') || base === b.title) {
        const paren = base.indexOf('(')
        if (paren > 0) base = base.slice(0, paren).trim()
      }
      if (workTitle && base.startsWith(workTitle)) {
        base = base.slice(workTitle.length).replace(/^[\s　·:：]+/, '').trim()
      }
      const label = base || suffix
      return {
        id: b.id,
        suffix,
        label,
        title: b.title || b.id,
        pages: Number(b.page_count ?? 0),
        crops: Number(b.box_count ?? 0),
      }
    })
    .sort((a, b) => VOLUME_COLLATOR.compare(a.suffix, b.suffix))

  const counts = new Map()
  for (const item of matched) counts.set(item.label, (counts.get(item.label) ?? 0) + 1)
  return matched.map(({ suffix, label, ...rest }) => ({
    ...rest,
    label: (counts.get(label) ?? 0) > 1 ? `${label} (${suffix})` : label,
  }))
}

/**
 * Top-level roadmap divisions following the 《中國古籍總目》 四部 (經・史・子・集) hierarchy,
 * with modern digital corpora grouped separately at the end.
 */
export const DIVISIONS = [
  { key: 'jing', stages: ['dictionaries', 'glossaries', 'vulgarForms', 'classics'], defaultOpen: true },
  { key: 'shi', stages: ['histories', 'annals', 'otherHistories', 'geography', 'gazetteers', 'institutions'], defaultOpen: false },
  { key: 'zi', stages: ['calligraphy', 'medicine', 'agriculture', 'astronomy', 'mathematics', 'engineering', 'technical', 'miscellanies'], defaultOpen: false },
  { key: 'ji', stages: ['collections', 'anthologies', 'criticism'], defaultOpen: false },
  { key: 'corpora', stages: ['corpora'], defaultOpen: false },
]

/** Group roadmap stages into top-level 四部 divisions with aggregate edition/work counts. */
export function groupStagesByDivision(stages = STAGES, summary = null) {
  const stageMap = new Map(stages.map(s => [s.key, s]))
  const assigned = new Set()
  const out = []

  for (const div of DIVISIONS) {
    const matchedStages = []
    for (const key of div.stages) {
      const stage = stageMap.get(key)
      if (stage) {
        matchedStages.push(stage)
        assigned.add(key)
      }
    }
    if (!matchedStages.length) continue
    let works = 0
    let published = 0
    let underway = 0
    let planned = 0
    let total = 0
    for (const s of matchedStages) {
      const st = summary?.byStage?.[s.key]
      if (st) {
        works += st.works.total
        published += st.editions.published
        underway += st.editions.underway
        planned += st.editions.planned
        total += st.editions.total
      } else {
        works += s.works.length
        for (const w of s.works) {
          if (!w.editions.length) {
            planned += 1
            total += 1
          } else {
            for (const ed of w.editions) {
              total += 1
              if (ed.status === 'published') published += 1
              else if (ed.status === 'underway') underway += 1
              else planned += 1
            }
          }
        }
      }
    }
    out.push({
      key: div.key,
      defaultOpen: div.defaultOpen,
      stages: matchedStages,
      stats: { works, editions: { published, underway, planned, total } },
    })
  }

  const leftovers = stages.filter(s => !assigned.has(s.key))
  if (leftovers.length) {
    const zi = out.find(d => d.key === 'zi')
    if (zi) zi.stages.push(...leftovers)
    else out.push({ key: 'zi', defaultOpen: false, stages: leftovers, stats: { works: 0, editions: { published: 0, underway: 0, planned: 0, total: 0 } } })
  }
  return out
}
