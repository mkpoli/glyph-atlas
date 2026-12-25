// Forms of a component that readers add to the IDS editor's lists, in `component_forms` in ATLAS. Every
// reader sees them; an account adds one, and it or an admin takes it away. A form is any text Glyph
// Atlas can store as a part of a description: a character, a variation sequence, a named part or a description.
import { normaliseParts } from './customParts';
import { isSequence, typed } from './representation';
import { arity } from './idsOperators';

type Person = { id: string; admin: boolean };

export const FORMS_PER_ACCOUNT = 500;
// The editor reads the whole list at once.
export const FORMS_LISTED = 5000;

export const LIST_SQL = 'SELECT base, form, added_by FROM component_forms ORDER BY base, form LIMIT ?1';
export const HELD_SQL = 'SELECT count(*) AS n FROM component_forms WHERE added_by = ?1';

export class ComponentFormError extends Error {
  constructor(readonly status: number, message: string) { super(message) }
}

/** Every added form. `mine` marks those the reader may take away; who added a form is not told. */
export async function componentForms(env: Env, me: Person | null) {
  const { results } = await env.ATLAS.prepare(LIST_SQL).bind(FORMS_LISTED).all<{ base: string; form: string; added_by: string | null }>();
  return { forms: results.map(({ base, form, added_by }) => ({ base, form, mine: Boolean(me && (me.admin || me.id === added_by)) })) };
}

function written(value: unknown, name: string): string {
  const found = typeof value === 'string' && value.length <= 256 ? typed(value.trim()) : null;
  // A letter or a drawn form is stored on its own but is no part of a description.
  if (!found || typeof found !== 'object' || typeof typed('⿰木' + found.value) !== 'object') throw new ComponentFormError(422, `Glyph Atlas cannot write this ${name}.`);
  return found.value;
}

/** Add a form to a component (`added: true`) or take it away (`added: false`). */
export async function setComponentForm(env: Env, me: Person, input: Record<string, unknown>) {
  if (typeof input.added !== 'boolean') throw new ComponentFormError(422, 'Say whether the form is added.');
  // The component as the editor names it: its own character without a selector, whatever form storing it would pick.
  const stored = written(input.base, 'component'), form = written(input.form, 'form');
  const base = normaliseParts((input.base as string).trim()).replace(/[\uFE00-\uFE0F\u{E0100}-\u{E01EF}]/gu, '');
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
  await env.ATLAS.prepare('INSERT OR IGNORE INTO component_forms(base, form, added_by, created_at) VALUES(?1, ?2, ?3, ?4)').bind(base, form, me.id, Date.now()).run();
  return { base, form, added: true };
}
