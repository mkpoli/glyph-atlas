// Forms of a component that readers add to the IDS editor's lists, in `component_forms` in ATLAS. Every
// reader sees them; an account adds one, and it or an admin takes it away. A form is any text Glyph
// Atlas can store as a part of a description: a character, a variation sequence, a named part or a description.
// A form added while a crop is open keeps that crop as its evidence.
import { currentItems, writtenCropField } from './atlas3Crops';
import { normaliseParts } from './customParts';
import { isSequence, typed } from './representation';
import { arity } from './idsOperators';
import type { Items } from './similar';

type Person = { id: string; admin: boolean };

export const FORMS_PER_ACCOUNT = 500;
// The editor reads the whole list at once.
export const FORMS_LISTED = 5000;

// The crops shown beside one component's forms.
export const EVIDENCE_LISTED = 60;

export const LIST_SQL = 'SELECT base, form, added_by, crop FROM component_forms ORDER BY base, form LIMIT ?1';
export const EVIDENCE_SQL = 'SELECT form, crop FROM component_forms WHERE base = ?1 AND crop IS NOT NULL ORDER BY form LIMIT ?2';
const CROP_SQL = 'SELECT 1 AS n FROM crops WHERE id = ?1';
const KEPT_SQL = 'SELECT added_by, crop FROM component_forms WHERE base = ?1 AND form = ?2';
export const HELD_SQL = 'SELECT count(*) AS n FROM component_forms WHERE added_by = ?1';

export class ComponentFormError extends Error {
  constructor(readonly status: number, message: string) { super(message) }
}

/** Every added form. `mine` marks those the reader may take away and `evidence`
 *  those with a crop; who added a form is not told. */
export async function componentForms(env: Env, me: Person | null) {
  const { results } = await env.ATLAS.prepare(LIST_SQL).bind(FORMS_LISTED).all<{ base: string; form: string; added_by: string | null; crop: number | null }>();
  return { forms: results.map(({ base, form, added_by, crop }) => ({ base, form, mine: Boolean(me && (me.admin || me.id === added_by)), evidence: crop !== null })) };
}

/** The component as the editor names it: its own character without a selector, whatever form storing it would pick. */
const baseOf = (value: string) => normaliseParts(value.trim()).replace(/[\uFE00-\uFE0F\u{E0100}-\u{E01EF}]/gu, '');

/** The crops the forms of one component were added with, as listing items. A crop the site no longer shows is left out. */
export async function formEvidence(env: Env, base: string, items: Items) {
  if (!base || base.length > 64) throw new ComponentFormError(422, 'Name a component.');
  const { results } = await env.ATLAS.prepare(EVIDENCE_SQL).bind(baseOf(base), EVIDENCE_LISTED).all<{ form: string; crop: number }>();
  const found = await currentItems(env, results.map(row => row.crop), items);
  return { evidence: results.flatMap(({ form, crop }) => found.has(crop) ? [{ form, item: found.get(crop)! }] : []) };
}

function written(value: unknown, name: string): string {
  const found = typeof value === 'string' && value.length <= 256 ? typed(value.trim()) : null;
  // A letter or a drawn form is stored on its own but is no part of a description.
  if (!found || typeof found !== 'object' || typeof typed('⿰木' + found.value) !== 'object') throw new ComponentFormError(422, `Glyph Atlas cannot write this ${name}.`);
  return found.value;
}

/** Add a form to a component (`added: true`), with the crop it was seen on (`crop`, a public id), or take it away (`added: false`). */
export async function setComponentForm(env: Env, me: Person, input: Record<string, unknown>, ctx?: ExecutionContext) {
  if (typeof input.added !== 'boolean') throw new ComponentFormError(422, 'Say whether the form is added.');
  const stored = written(input.base, 'component'), form = written(input.form, 'form');
  const base = baseOf(input.base as string);
  if (!input.added) {
    const gone = me.admin
      ? env.ATLAS.prepare('DELETE FROM component_forms WHERE base = ?1 AND form = ?2').bind(base, form)
      : env.ATLAS.prepare('DELETE FROM component_forms WHERE base = ?1 AND form = ?2 AND added_by = ?3').bind(base, form, me.id);
    await gone.run();
    return { base, form, added: false };
  }
  if (isSequence(base) && arity([...base][0])) throw new ComponentFormError(422, 'Add forms to a single component.');
  if (base === form || stored === form) throw new ComponentFormError(422, 'The form is the component itself.');
  const held = await env.ATLAS.prepare(HELD_SQL).bind(me.id).first<{ n: number }>();
  if ((held?.n ?? 0) >= FORMS_PER_ACCOUNT) throw new ComponentFormError(429, `You can add at most ${FORMS_PER_ACCOUNT} forms.`);
  const crop = input.crop == null ? null : await writtenCropField(env, input.crop, ctx);
  if (input.crop != null && (crop === null || !await env.ATLAS.prepare(CROP_SQL).bind(crop).first())) throw new ComponentFormError(404, 'This crop is not in the published collection.');
  await env.ATLAS.prepare('INSERT OR IGNORE INTO component_forms(base, form, added_by, created_at, crop) VALUES(?1, ?2, ?3, ?4, ?5)').bind(base, form, me.id, Date.now(), crop).run();
  // A form somebody else added meanwhile stays theirs, with the crop it came with.
  const kept = await env.ATLAS.prepare(KEPT_SQL).bind(base, form).first<{ added_by: string | null; crop: number | null }>();
  return { base, form, added: kept !== null, mine: kept !== null && (me.admin || kept.added_by === me.id), evidence: kept?.crop != null };
}
