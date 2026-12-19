import { ITERATION_MARK_CATEGORIES } from './odoriji';
import { drawnForm, formProblem, isSequence } from './representation';

// A label's category is its first character's script, as the migrations and publication scripts compute it.
// 구결자 have no Unicode script property, so they are tested by their Hanyang private-use range.
export const isGugyeol=(value:string)=>{const c=value.codePointAt(0)??-1;return c>=0xF67E&&c<=0xF77C};
// Small seal is the Seal block of Unicode 18.0; the runtime's regular expressions do not know the script yet.
export const isSeal=(value:string)=>{const c=value.codePointAt(0)??-1;return c>=0x3D000&&c<=0x3FC3F};
// CJK Unified Ideographs Extension J (Unicode 17.0); runtimes with older Unicode data do not match it with \p{Script=Han}.
export const isExtJ=(value:string)=>{const c=value.codePointAt(0)??-1;return c>=0x323B0&&c<=0x3347F};
export const isHan=(value:string)=>{const first=[...value][0]??'';return /\p{Script=Han}/u.test(first)||isExtJ(first)};
// A well-formed ideographic description sequence describes one Han character Unicode lacks.
export const idsCharacter = (value: string) => isSequence(value) && formProblem(value) === null;
// A drawn form (docs/decisions/0014-drawn-forms.md) is of the category of the grapheme it writes: its
// private-use code point has no script.
// An iteration mark (踊り字) takes the category of its script: kana marks kana, ideographic marks kanji.
export const categoryOf=(value:string):string=>{const first=[...value][0]??'';if(idsCharacter(value))return 'kanji';const drawn=drawnForm(value);if(drawn)return categoryOf(drawn.for);const mark=ITERATION_MARK_CATEGORIES.get(first);if(mark)return mark;return /[\p{Script=Hiragana}\p{Script=Katakana}]/u.test(first)?'kana':isHan(first)?'kanji':/\p{Script=Hangul}/u.test(first)?'hangul':/\p{Script=Tangut}/u.test(first)?'tangut':isSeal(first)?'seal':isGugyeol(first)?'gugyeol':'other'};

/** The statements that give gallery copies whose glyph a decision has moved to `character` its new
 * category. A copy is never removed here, so undoing the decision files it back. */
export function refiled(rows: { id: string; category: string | null; character: string | null }[]) {
  return rows.flatMap(row => {
    const category = categoryOf(row.character ?? '');
    return category === row.category ? [] : [{ sql: 'UPDATE corpus_gallery SET category=? WHERE id=?', values: [category, row.id] }];
  });
}
