// The date of a roadmap edition: a year (`1501`), a span (`1573/1620`), either with a trailing `?` when
// the source leaves it uncertain (a dated preface, 約, 頃). It dates the printing or manuscript whose
// characters are shown; the year of a modern photographic reproduction is not an edition date.

const YEAR_RE = /^(\d{1,4})(?:\/(\d{1,4}))?(\?)?$/

/** @returns {{ start: number, end: number, uncertain: boolean } | null} */
export function parseEditionYear(value) {
  const match = YEAR_RE.exec(String(value ?? '').trim())
  if (!match) return null
  const start = Number(match[1])
  const end = match[2] ? Number(match[2]) : start
  if (start < 1 || end < start || end > 2100) return null
  return { start, end, uncertain: Boolean(match[3]) }
}

export function formatEditionYear(value) {
  const year = parseEditionYear(value)
  if (!year) return ''
  return `${year.start}${year.end === year.start ? '' : `–${year.end}`}${year.uncertain ? '?' : ''}`
}

/**
 * The date typed as a first year, an optional last year and a doubt mark: `''` when no year is typed, null when
 * the years are no date (a last year alone, or one before the first).
 */
export function composeEditionYear(first, last, doubtful) {
  const [from, to] = [first, last].map(part => String(part ?? '').normalize('NFKC').trim())
  if (!from && !to) return ''
  const value = `${from}${to && to !== from ? `/${to}` : ''}${doubtful ? '?' : ''}`
  return parseEditionYear(value) ? value : null
}

/**
 * Editions oldest first, undated ones last. A span is placed by its closing year, so a copy known only by
 * its era or dynasty (明刊本) follows the dated copies of that period. Equal dates keep the given order.
 */
export function sortEditionsByYear(editions) {
  return editions
    .map(edition => ({ edition, year: parseEditionYear(edition.year) }))
    .sort((a, b) => {
      if (!a.year || !b.year) return Number(!a.year) - Number(!b.year)
      return a.year.end - b.year.end || a.year.start - b.year.start
    })
    .map(({ edition }) => edition)
}

// Era names with their first and last years. Names used in more than one country or period are read as
// the one the roadmap's labels mean; 至元 is dated only when marked 前 or 後.
const ERAS = new Map(`
開成836-840 建隆960-963 乾德963-968 開寶968-976 太平興國976-984 雍熙984-987 端拱988-989 淳化990-994 至道995-997
咸平998-1003 景德1004-1007 大中祥符1008-1016 天禧1017-1021 乾興1022-1022 天聖1023-1032 明道1032-1033 景祐1034-1038
寶元1038-1040 康定1040-1041 慶曆1041-1048 皇祐1049-1054 至和1054-1056 嘉祐1056-1063 治平1064-1067 熙寧1068-1077
元豐1078-1085 元祐1086-1094 紹聖1094-1098 元符1098-1100 崇寧1102-1106 大觀1107-1110 政和1111-1118 重和1118-1119
宣和1119-1125 靖康1126-1127 建炎1127-1130 紹興1131-1162 隆興1163-1164 乾道1165-1173 淳熙1174-1189 紹熙1190-1194
慶元1195-1200 嘉泰1201-1204 開禧1205-1207 嘉定1208-1224 寶慶1225-1227 紹定1228-1233 端平1234-1236 嘉熙1237-1240
淳祐1241-1252 寶祐1253-1258 開慶1259-1259 景定1260-1264 咸淳1265-1274 德祐1275-1276
大定1161-1189 明昌1190-1196 承安1196-1200 泰和1201-1208 崇慶1212-1213 貞祐1213-1217
中統1260-1264 前至元1264-1294 元貞1295-1297 大德1297-1307 至大1308-1311 皇慶1312-1313 延祐1314-1320 至治1321-1323
泰定1324-1328 至順1330-1333 後至元1335-1340 至正1341-1368
洪武1368-1398 建文1399-1402 永樂1403-1424 洪熙1425-1425 宣德1426-1435 正統1436-1449 景泰1450-1457 天順1457-1464
成化1465-1487 弘治1488-1505 正德1506-1521 嘉靖1522-1566 隆慶1567-1572 萬曆1573-1620 泰昌1620-1620 天啟1621-1627 崇禎1628-1644
順治1644-1661 康熙1662-1722 雍正1723-1735 乾隆1736-1795 嘉慶1796-1820 道光1821-1850 咸豐1851-1861 同治1862-1874
光緒1875-1908 宣統1909-1911 民國1912-1949
永仁1293-1299 應安1368-1375 應永1394-1428 文安1444-1449 文明1469-1487 明應1492-1501 永正1504-1521 天文1532-1555
永祿1558-1570 天正1573-1592 文祿1592-1596 慶長1596-1615 元和1615-1624 寬永1624-1644 正保1644-1648
慶安1648-1652 承應1652-1655 明曆1655-1658 萬治1658-1661 寬文1661-1673 延寶1673-1681 天和1681-1684 貞享1684-1688
元祿1688-1704 寶永1704-1711 享保1716-1736 元文1736-1741 寬保1741-1744 延享1744-1748 寬延1748-1751 寶曆1751-1764
明和1764-1772 安永1772-1781 天明1781-1789 寬政1789-1801 享和1801-1804 文化1804-1818 文政1818-1831 天保1831-1845
弘化1845-1848 嘉永1848-1855 安政1855-1860 萬延1860-1861 文久1861-1864 元治1864-1865 慶應1865-1868
明治1868-1912 大正1912-1926 昭和1926-1989
`.trim().split(/\s+/).map(entry => {
  const [, name, start, end] = entry.match(/^(\D+)(\d+)-(\d+)$/)
  return [name, { start: Number(start), end: Number(end) }]
}))

const VARIANTS = { 万: '萬', 暦: '曆', 历: '曆', 寛: '寬', 宽: '寬', 徳: '德', 応: '應', 应: '應', 宝: '寶', 啓: '啟', 启: '啟', 庆: '慶', 禄: '祿', 煕: '熙', 熈: '熙', 豊: '豐', 丰: '豐', 绪: '緒', 顺: '順', 贞: '貞', 乐: '樂', 统: '統', 祯: '禎', 绍: '紹', 圣: '聖', 观: '觀', 国: '國', 为: '為', 间: '間', 复: '複', 倣: '仿', 据: '據', 拠: '據' }
const DIGITS = '〇一二三四五六七八九'
const STEMS = '甲乙丙丁戊己庚辛壬癸'
const BRANCHES = '子丑寅卯辰巳午未申酉戌亥'

function parseOrdinal(text) {
  if (text === '元') return 1
  if (/^\d+$/.test(text)) return Number(text)
  const [tens, ones] = text.includes('十') ? text.split('十') : ['', text]
  const ten = text.includes('十') ? (tens ? DIGITS.indexOf(tens) : 1) : 0
  return ten * 10 + (ones ? DIGITS.indexOf(ones) : 0)
}

const ERA_NAMES = [...ERAS.keys()].sort((a, b) => b.length - a.length).join('|')
const ORDINAL = '元|\\d{1,2}|[一二三四五六七八九]?十[一二三四五六七八九]?|[一二三四五六七八九]'
const NUMBERED_RE = new RegExp(`(${ERA_NAMES})(${ORDINAL})年?(?:(?:至|[–-])(${ORDINAL})年)?(?<=年)`)
const CYCLICAL_RE = new RegExp(`(${ERA_NAMES})([${STEMS}])([${BRANCHES}])`)
// An era alone dates a copy only next to a dynasty or a word for making it (明萬曆, 慶長刊本, 明治間).
const ERA_ONLY_RE = new RegExp(`(?:(?<=[唐宋金元明清])(${ERA_NAMES})(?!字|大)|(${ERA_NAMES})(?=年間|時期|[間中初末]|古?活字|[刊刻序寫写]))`)

const DYNASTIES = {
  唐: [618, 907], 北宋: [960, 1127], 南宋: [1127, 1279], 宋: [960, 1279], 金: [1115, 1234], 元: [1271, 1368],
  明: [1368, 1644], 清: [1644, 1911], 朝鮮: [1392, 1897], 鎌倉: [1185, 1333], 室町: [1336, 1573], 江戸: [1603, 1868], 江戶: [1603, 1868],
}
const DYNASTY_RE = /(?<=^|[\s（(，,、》藏]|敦煌)(北宋|南宋|宋(?!濂)|唐|金(?=[刻刊本])|元(?![和文祿])|明(?![治德和曆])|清(?![雅江真畏])|朝鮮|鎌倉|室町|江[戸戶])(?=[^，,、（）()《》\s]*(?:[刊刻寫写抄鈔稿拓搨]|活字|[監殿]本|本(?:$|[（(，,\s])))/

const COMMON_RE = /(?:(?<=^|[（(〔[，,、・錄録約]|年)|(?<![\d.\-/])(?=\d{4}年))(\d{4})(?:年?\s*(?:[–—~〜-]|至)\s*(\d{4}|\d{2})(?!\d))?(?=$|[年）)〕\]，,、・刊刻寫写抄鈔印])/g
const COMMON_SHORT_RE = /[（(〔](\d{3})年?[）)〕]/
// What follows one of these words describes the copy's model, not the copy.
// 景 also opens era names (景泰).
const MODEL_RE = /[覆翻仿據影]|景(?![德祐定泰])|写本影写/
const REPAIR_RE = /遞修|递修|修補|修补/
const REPRODUCTION_RE = /影印|複製|影本|再造善本|叢刊|丛刊|百衲本/
const PHOTOGRAPHY_FROM = 1870

/**
 * Read the date an edition label states outright: a year, an era or a dynasty; null when it states none.
 * A photographic reproduction is dated by its original when the label names it, never by its own year.
 */
export function statedEditionYear(label) {
  const normal = [...String(label ?? '')].map(char => VARIANTS[char] ?? char).join('')
  const reproduction = REPRODUCTION_RE.test(normal)
  const readable = reproduction ? normal.replace(/影印本?|影本|景(?![宋元刊鈔抄德祐定泰])/g, ' ') : normal
  const text = readable.split(MODEL_RE)[0]
  const usable = date => date && date.end >= date.start && date.start <= 2100 && !(reproduction && date.start >= PHOTOGRAPHY_FROM)
  const at = (match, start, end = start) => match && ({ index: match.index, length: match[0].length, start, end })

  const common = [...text.matchAll(COMMON_RE)].map(match => {
    const start = Number(match[1])
    const tail = match[2]
    return at(match, start, !tail ? start : Number(tail.length === 2 ? match[1].slice(0, 2) + tail : tail))
  }).find(date => date.start >= 600 && usable(date))
  const short = common ? null : COMMON_SHORT_RE.exec(text)
  const stated = common ?? (short ? at(short, Number(short[1])) : null)
  const date = printedBefore(stated, text, readable, at, usable) ?? stated ?? periodDate(text, readable, at, usable)
  if (!date) return null

  const after = readable.slice(date.index + date.length).replace(/^[年間）)〕\]]*/, '')
  if (/^(?:以[後来來降前]|內府藏)/.test(after)) return null
  const uncertain = /^[序頃?？]/.test(after) || /約$/.test(readable.slice(0, date.index))
  return `${date.start}${date.end === date.start ? '' : `/${date.end}`}${uncertain ? '?' : ''}`
}

// In a repaired copy (至大間刊後至元二年（1336）遞修) a year after the printing's own period dates the repair.
function printedBefore(stated, text, readable, at, usable) {
  if (!stated || !REPAIR_RE.test(readable)) return null
  const period = periodDate(text, readable, at, usable)
  return period && period.index < stated.index && period.end < stated.start ? period : null
}

function periodDate(text, readable, at, usable) {
  const era = eraDate(text, at, usable)
  const dynasty = dynastyDate(readable, at)
  if (!era || !dynasty) return era ?? dynasty
  return REPAIR_RE.test(readable) && dynasty.index < era.index && era.start > dynasty.end ? dynasty : era
}

function eraDate(text, at, usable) {
  const numbered = NUMBERED_RE.exec(text)
  const cyclical = CYCLICAL_RE.exec(text)
  const alone = ERA_ONLY_RE.exec(text)
  const found = []
  if (numbered) {
    const era = ERAS.get(numbered[1])
    const first = era.start + parseOrdinal(numbered[2]) - 1
    const last = numbered[3] ? era.start + parseOrdinal(numbered[3]) - 1 : first
    if (last <= era.end) found.push(at(numbered, first, last))
  }
  if (cyclical) {
    const era = ERAS.get(cyclical[1])
    for (let year = era.start; year <= era.end; year++) {
      if (STEMS[(year + 6) % 10] === cyclical[2] && BRANCHES[(year + 8) % 12] === cyclical[3]) {
        found.push(at(cyclical, year))
        break
      }
    }
  }
  // `明萬曆` also opens `明萬曆十年`; the era alone counts only where no year follows it.
  if (alone && !found.some(date => date.index === alone.index)) {
    const era = ERAS.get(alone[1] ?? alone[2])
    found.push(at(alone, era.start, era.end))
  }
  return found.filter(usable).sort((a, b) => a.index - b.index)[0] ?? null
}

function dynastyDate(text, at) {
  const match = DYNASTY_RE.exec(text)
  return match ? at(match, ...DYNASTIES[match[1]]) : null
}
