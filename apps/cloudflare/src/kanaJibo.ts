// Attested 字母 / 字源 kanji for hiragana, katakana, and hentaigana:
// - hentaigana letters from `data/vocab/characters.tsv` / `hentaigana.tsv`
// - modern hiragana and katakana source kanji from `data/vocab/kana-origins.tsv`
// - four archaic/alternate kana carrying a 字母 in `data/vocab/characters.tsv`
// Shinjitai entries matching a hentaigana's kyūjitai 字母 (曽/曾, 祢/禰, 与/與, 礼/禮, 為/爲, 衛/衞)
// are unified under the kyūjitai form so modern kana and hentaigana from the same kanji group together.

const HENTAIGANA_PAIRS = [
  '𛀂安𛀃愛𛀄阿𛀅惡', '𛀆以𛀇伊𛀈意𛀉移', '𛀊宇𛀋宇𛀌憂𛀍有𛀎雲',
  '𛀏盈𛀐縁𛀑衣𛀒衣𛀓要', '𛀔於𛀕於𛀖隱', '𛀗佳𛀘加𛀙可𛀚可𛀛嘉𛀜我𛀝歟𛀞賀𛀟閑𛀠香𛀡駕𛀢家',
  '𛀣喜𛀤幾𛀥幾𛀦支𛀧木𛀨祈𛀩貴𛀪起', '𛀫久𛀬久𛀭九𛀮供𛀯倶𛀰具𛀱求', '𛀲介𛀳介𛀴希𛀵氣𛀶計𛀷遣',
  '𛀸古𛀹故𛀺許𛀻期', '𛀼乍𛀽佐𛀾佐𛀿左𛁀差𛁁散𛁂斜𛁃沙', '𛁄之𛁅之𛁆事𛁇四𛁈志𛁉新',
  '𛁊受𛁋壽𛁌數𛁍數𛁎春𛁏春𛁐須𛁑須', '𛁒世𛁓世𛁔世𛁕勢𛁖聲', '𛁗所𛁘所𛁙曾𛁚曾𛁛楚𛁜蘇𛁝處',
  '𛁞堂𛁟多𛁠多𛁡當', '𛁢千𛁣地𛁤智𛁥知𛁦知𛁧致𛁨遲', '𛁩川𛁪川𛁫津𛁬都𛁭徒',
  '𛁮亭𛁯低𛁰傳𛁱天𛁲天𛁳天𛁴帝𛁵弖𛁶轉', '𛁷土𛁸度𛁹東𛁺登𛁻登𛁼砥𛁽等', '𛁾南𛁿名𛂀奈𛂁奈𛂂奈𛂃菜𛂄那𛂅那𛂆難',
  '𛂇丹𛂈二𛂉仁𛂊兒𛂋爾𛂌爾𛂍耳𛂎而', '𛂏努𛂐奴𛂑怒', '𛂒年𛂓年𛂔年𛂕根𛂖熱𛂗禰𛂘子',
  '𛂙乃𛂚濃𛂛能𛂜能𛂝農', '𛂞八𛂟半𛂠婆𛂡波𛂢盤𛂣盤𛂤破𛂥者𛂦者𛂧葉𛂨頗', '𛂩悲𛂪日𛂫比𛂬避𛂭非𛂮飛𛂯飛',
  '𛂰不𛂱婦𛂲布', '𛂳倍𛂴弊𛂵弊𛂶遍𛂷邊𛂸邊𛂹部', '𛂺保𛂻保𛂼報𛂽奉𛂾寶𛂿本𛃀本𛃁豐',
  '𛃂万𛃃末𛃄末𛃅滿𛃆滿𛃇萬𛃈麻', '𛃉三𛃊微𛃋美𛃌美𛃍美𛃎見𛃏身', '𛃐武𛃑無𛃒牟𛃓舞𛄝无𛄞无',
  '𛃔免𛃕面𛃖馬', '𛃗母𛃘毛𛃙毛𛃚毛𛃛茂𛃜裳', '𛃝也𛃞也𛃟屋𛃠耶𛃡耶𛃢夜',
  '𛃣游𛃤由𛃥由𛃦遊', '𛃧代𛃨余𛃩與𛃪與𛃫與𛃬餘', '𛃭羅𛃮良𛃯良𛃰良',
  '𛃱利𛃲利𛃳李𛃴梨𛃵理𛃶里𛃷離', '𛃸流𛃹留𛃺留𛃻留𛃼累𛃽類', '𛃾禮𛃿禮𛄀連𛄁麗',
  '𛄂呂𛄃呂𛄄婁𛄅樓𛄆路𛄇露', '𛄈倭𛄉和𛄊和𛄋王𛄌王', '𛄍井𛄎井𛄏居𛄐爲𛄑遺',
  '𛄒惠𛄓衞𛄔衞𛄕衞', '𛄖乎𛄗乎𛄘尾𛄙緒𛄚越𛄛遠𛄜遠',
].join('');

const KANA_ORIGIN = [
  'あ安ア阿い以イ伊う宇ウ宇え衣エ江お於オ於',
  'か加カ加き幾キ幾く久ク久け計ケ介こ己コ己',
  'さ左サ散し之シ之す寸ス須せ世セ世そ曾ソ曾',
  'た太タ多ち知チ千つ州ツ州て天テ天と止ト止',
  'な奈ナ奈に仁ニ二ぬ奴ヌ奴ね禰ネ禰の乃ノ乃',
  'は波ハ八ひ比ヒ比ふ不フ不へ部ヘ部ほ保ホ保',
  'ま末マ万み美ミ三む武ム牟め女メ女も毛モ毛',
  'や也ヤ也ゆ由ユ弓よ與ヨ與',
  'ら良ラ良り利リ利る留ル流れ禮レ禮ろ呂ロ呂',
  'わ和ゐ爲ヰ井ゑ惠ヱ衞を遠ヲ乎ん无',
  // Archaic / alternate kana with explicit jibo in data/vocab/characters.tsv
  '𛀁江𛄟汙𛄧子𛄨井',
].join('');

const SMALL_TO_BASE = new Map([
  ['ぁ', 'あ'], ['ぃ', 'い'], ['ぅ', 'う'], ['ぇ', 'え'], ['ぉ', 'お'],
  ['っ', 'つ'], ['ゃ', 'や'], ['ゅ', 'ゆ'], ['ょ', 'よ'], ['ゎ', 'わ'],
  ['ァ', 'ア'], ['ィ', 'イ'], ['ゥ', 'ウ'], ['ェ', 'エ'], ['ォ', 'オ'],
  ['ッ', 'ツ'], ['ャ', 'ヤ'], ['ュ', 'ユ'], ['ョ', 'ヨ'], ['ヮ', 'ワ'],
]);

const CANONICAL_JIBO = new Map([
  ['曽', '曾'], ['祢', '禰'], ['与', '與'], ['礼', '禮'], ['為', '爲'], ['衛', '衞'],
]);

export const canonicalJibo = (kanji: string) => CANONICAL_JIBO.get(kanji) ?? kanji;

const pairs = (text: string): [string, string][] =>
  [...text].flatMap((ch, i, all) => (i % 2 ? [] : [[ch, canonicalJibo(all[i + 1])]]));

/** Map from base kana character to its attested 字母 / 字源 kanji. */
export const JIBO_OF = new Map<string, string>([
  ...pairs(KANA_ORIGIN),
  ...pairs(HENTAIGANA_PAIRS),
]);

const BY_JIBO = new Map<string, string[]>();
for (const [kana, kanji] of JIBO_OF) {
  let list = BY_JIBO.get(kanji);
  if (!list) BY_JIBO.set(kanji, list = []);
  list.push(kana);
}

/**
 * The attested 字母 / 字源 kanji of a kana character (hiragana, katakana, hentaigana, voiced/semi-voiced,
 * or small kana), or null when the character is not a kana with a known source kanji.
 */
export function jiboOf(char: string | null | undefined): string | null {
  if (typeof char !== 'string' || !char) return null;
  const stripped = char.normalize('NFD').replace(/\p{M}+/gu, '');
  if ([...stripped].length !== 1) return null;
  const base = SMALL_TO_BASE.get(stripped) ?? stripped;
  return JIBO_OF.get(base) ?? null;
}

/** All base kana characters attested under `kanji` as their 字母 / 字源. */
export function kanaForJibo(kanji: string): string[] {
  if (!kanji) return [];
  return [...(BY_JIBO.get(canonicalJibo(kanji)) ?? [])];
}
