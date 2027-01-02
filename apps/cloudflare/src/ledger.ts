// The assertion ledger on the site (docs/design/form-model.md), in glyph-atlas-v3 (migration
// 0003_history, decision record 0006). A claim and each action on it are rows written in one D1 batch
// with the resolution of their slot, so `current_claims` always holds what the ledger says. A claim on a
// crop keeps the crop's text id in `subject`, as the moved ledger has it, and names the crop by `crop`
// and its evidence by `(crop, cut)`; a claim on a book, form or word keeps its key in `subject`. The
// catalogue and the resolver are `data/ledger.json`, which the review service reads too.
import catalogue from '../../../data/ledger.json';
import { publicId } from './atlas3';
import { catalogueStamps, headsKey } from './atlas3Stamps';
import { idsCharacter } from './category';
import { single } from './input';
import { units } from './idsOperators';
import { FORM_LONGEST, FORM_TEXT_LONGEST, drawnForm, isSequence } from './representation';

type Json = Record<string, any>;
type Predicate = { label: string; subject: string; objects: string[]; values?: string[]; value_shape?: string; cardinality: 'one' | 'many';
  alternatives?: boolean; methods?: string[]; confidence?: Record<string, Record<string, number>> };
export const RESOLVER: string = catalogue.resolver;
export const PREDICATES: Record<string, Predicate> = catalogue.predicates as Record<string, Predicate>;
const ACTIONS = new Set<string>(catalogue.actions);
const COLUMNS = 'subject,predicate,scope,slot,status,object,value,members,supporting,claims,crop,cut,resolver,at';
const sqlOf = (lines: string[]) => lines.filter(line => !line.trimStart().startsWith('--')).join('\n');
const BODY = sqlOf(catalogue.resolve);

/** A crop's cut as a claim on it sees it: the published cut, or the next one while a redrawn box waits
 *  in `reviews` for the publication that cuts it (which gives the crop that cut). Two key lookups. */
export const effectiveCut = (crop: string) => `(SELECT c.cut+EXISTS(SELECT 1 FROM reviews rv WHERE rv.crop=c.id AND rv.x IS NOT NULL)
    FROM crops c WHERE c.id=${crop})`;
// The catalogue's resolver compares a claim's crop evidence with the crop's current version, which its
// caller gives as `crop_now`. Here the crop's version is read with its page (`cropNow`) and its box is the
// redrawn one while it waits, as the batch finds it (`holds` of `data/ledger.json`); a slot names its crop
// and the crop's effective cut beside its key, so a reader finds the slots that hold by the cut alone.
const SLOT_CROP = `(SELECT a.crop FROM assertions a WHERE a.subject=k.subject AND a.predicate=k.predicate AND a.scope=k.scope
    AND a.slot=k.slot AND a.crop IS NOT NULL LIMIT 1)`;
const CROP_PARTS: [string, string][] = [
  ['e.ref IS NOT (SELECT c.version FROM crop_now c WHERE c.unit=a.subject)',
    `NOT ${sqlOf(catalogue.holds)}`],
  ['(SELECT c.version FROM crop_now c WHERE c.unit=k.subject) AS crop_version,',
    `${SLOT_CROP} AS crop,\n  ${effectiveCut(SLOT_CROP)} AS cut,`],
];
const RESOLVE = CROP_PARTS.reduce((sql, [from, to]) => {
  if (sql.split(from).length !== 2) throw new Error(`data/ledger.json's resolver changed: ${from}`);
  return sql.replace(from, to);
}, BODY);
if (RESOLVE.includes('crop_now')) throw new Error("data/ledger.json's resolver names crop_now where it is not replaced");
// By key: the slots are rows of `current_claims`' primary key, each found by it.
export const resolveClearQuery = () => `DELETE FROM current_claims WHERE (subject,predicate,scope,slot) IN
  (SELECT json_extract(value,'$[0]'),json_extract(value,'$[1]'),json_extract(value,'$[2]'),json_extract(value,'$[3]') FROM json_each(?1))`;
export const resolveWriteQuery = () => `INSERT INTO current_claims(${COLUMNS}) WITH shown(crop,cut,pixels,box) AS (
  SELECT json_extract(value,'$[0]'),json_extract(value,'$[1]'),json_extract(value,'$[2]'),json_extract(value,'$[3]') FROM json_each(?2)),
${RESOLVE}`;
// At most this many members in one alternative set, and this many claims and actions in a subject's history.
const MEMBERS_MAX = 8, HISTORY_MAX = 200;
// The evidence a claim may name beside its crop, which the ledger writes itself; at most this many items.
const EVIDENCE_KINDS = new Set(['page', 'source']), EVIDENCE_MAX = 8, GLOSS_MAX = 200;
export type Evidence = { kind: string; ref: string; locator: string | null };

/** A crop as a claim on it rests on: its cut now, its evidence version as its record shows it (null
 *  for a crop with no image), its text id (the ledger's subject), its kind and the line its source gives;
 *  `published` is what its page's record gives it apart from a redrawn box: its cut, and its pixels, in each
 *  encoding of that cut, and its box as a version ends (`@<pixels>`, `@<x,y,w,h>`). */
export type CropNow = { id: number; cut: number; version: string | null; text: string; kind: number; line?: string | null;
  published: { cut: number; pixels: string[] | null; box: string | null } };
export type LedgerTools = {
  fail: (status: number, message: string, extra?: Json) => never;
  text: (value: unknown, max: number, name: string, required?: boolean) => string | null;
  canonical: (value: unknown) => string;
  // The crop a write names, as its route resolved it, with its version now.
  crop: (env: Env, named: unknown) => Promise<CropNow>;
  // A crop by its integer id as it stands, or null; `afresh` where it has changed since it was read.
  now: (crop: number, afresh?: boolean) => Promise<CropNow | null>;
  // The actor keys one user holds (`actors`), as SQL.
  owned: (user: string) => string;
  // The crop an old text id names, through the alias map, or null.
  alias: (text: string) => Promise<number | null>;
  // Files a crop's runs under the grapheme it is read as now, after a write moved its grapheme claim;
  // never throws, since the claim is saved by then.
  refile?: (crop: number) => Promise<void>;
};
export type Member = { object: string | null; value: unknown; confidence: number | null; confidence_scheme: string | null };

/** The actor keys a user holds in glyph-atlas-v3, as SQL; `actor_user` finds them. */
export const ownedActors = (user: string) => `(SELECT key FROM actors WHERE user='${user.replaceAll("'", "''")}')`;

// A value a predicate takes besides its listed ones. A `gloss` is {gloss: text}, the sense in words where no word
// row fits yet, with no space around it and at most GLOSS_MAX code points. A `reading` is {run, at, reading} and a
// `ruby` {run, at, ruby}: the characters read together, which of them the crop is, and the text over each of them or
// one text over them all. The review service checks the same shapes.
const isGloss = (value: Json) => Object.keys(value).join() === 'gloss' && typeof value.gloss === 'string' && value.gloss === value.gloss.trim()
  && value.gloss.length > 0 && [...value.gloss].length <= GLOSS_MAX;
export const RUN_MAX = 12, RUN_PART_MAX = 8, OVER_MAX = 32;
const runPart = (part: unknown) => typeof part === 'string' && part.length > 0 && [...part].length <= RUN_PART_MAX && part === part.normalize('NFC')
  && !/[\p{Z}\p{Cc}\p{Cf}\p{Cs}]/u.test(part);
// Letters and marks alone, so a reading never holds a space or punctuation; the hentaigana are letters as the page writes them.
const over = (text: unknown) => typeof text === 'string' && [...text].length <= OVER_MAX && text === text.normalize('NFC') && /^[\p{L}\p{M}\p{Sk}]*$/u.test(text);
const HENTAIGANA = /[\u{1B002}-\u{1B11E}]/u;
const isRun = (value: Json, field: 'reading' | 'ruby') => {
  const { run, at, [field]: texts } = value;
  return Object.keys(value).sort().join() === ['at', field, 'run'].sort().join() && Array.isArray(run) && run.length >= 1 && run.length <= RUN_MAX && run.every(runPart)
    && Number.isSafeInteger(at) && at >= 0 && at < run.length && Array.isArray(texts) && (texts.length === run.length || texts.length === 1)
    && texts.every(over) && texts.some(text => text !== '') && (field === 'ruby' || !texts.some(text => HENTAIGANA.test(text)));
};
const shaped = (shape: string | undefined, value: unknown) => {
  if (typeof value !== 'object' || value === null || Array.isArray(value)) return false;
  return shape === 'gloss' ? isGloss(value) : shape === 'reading' || shape === 'ruby' ? isRun(value, shape) : false;
};

/** Refuse members the catalogue does not allow; `kinds` gives the kind of each named entity. A predicate
 *  that lists `methods` takes one of them, and one that lists `confidence` schemes a confidence at one of their levels. */
export function checkClaims(predicate: string, members: Member[], kinds: Record<string, string>, fail: LedgerTools['fail'],
  method: string | null = null, evidence: Evidence[] = []) {
  const spec = PREDICATES[predicate];
  if (!spec) fail(422, `Unknown predicate ${predicate}.`);
  if (!members.length) fail(422, 'A claim names a value.');
  if (spec.methods && !spec.methods.includes(method as string)) fail(422, `${predicate} names how it is known: one of ${spec.methods.join(', ')}.`);
  if (evidence.length > EVIDENCE_MAX || evidence.some(e => !EVIDENCE_KINDS.has(e.kind) || !e.ref)) fail(422, `Evidence is at most ${EVIDENCE_MAX} pages or sources, each with a reference.`);
  if (new Set(evidence.map(e => JSON.stringify([e.kind, e.ref]))).size < evidence.length) fail(422, 'Each item of evidence is named once.');
  const schemes = spec.confidence;
  if (members.length > 1 && !(spec.alternatives && spec.cardinality === 'one')) fail(422, `${predicate} takes one value a claim.`);
  const seen = new Set<string>();
  for (const m of members) {
    if ((m.object === null) === (m.value === null)) fail(422, 'A claim names an object or a value.');
    if (m.object !== null && !spec.objects.includes(kinds[m.object])) fail(422, `${m.object} cannot be the object of ${predicate}.`);
    if (m.object === null && !(spec.values ?? []).includes(m.value as string) && !shaped(spec.value_shape, m.value)) fail(422, `${JSON.stringify(m.value)} is not a value of ${predicate}.`);
    if ((m.confidence === null) !== (m.confidence_scheme === null)) fail(422, 'A confidence names its scheme.');
    if (schemes && !Object.values(schemes[m.confidence_scheme as string] ?? {}).includes(m.confidence as number))
      fail(422, `${predicate} takes a confidence at one of these levels (${Object.entries(schemes).map(([n, l]) => `${n}: ${Object.keys(l).join(', ')}`).join('; ')}).`);
    if (m.confidence !== null && !Number.isFinite(m.confidence)) fail(422, 'A confidence is a number.');
    const key = JSON.stringify([m.object, m.value]);
    if (seen.has(key)) fail(422, 'The alternatives of a claim differ.');
    seen.add(key);
  }
}
const slotOf = (predicate: string, m: Member, canonical: LedgerTools['canonical']) =>
  PREDICATES[predicate].cardinality === 'one' ? '' : m.object ?? canonical(m.value);

/** The statements that resolve these slots again, to run after the rows that changed them; `crops` are the crops
 *  they are about, as they stand. */
export function resolveSlots(env: Env, keys: [string, string, string, string][], crops: (CropNow | null)[] = []): D1PreparedStatement[] {
  const bound = JSON.stringify(keys);
  return [env.ATLAS.prepare(resolveClearQuery()).bind(bound), env.ATLAS.prepare(resolveWriteQuery()).bind(bound, shownList(crops))];
}
const shownList = (crops: (CropNow | null)[]) => JSON.stringify(crops.flatMap(crop => crop ? [[crop.id, crop.published.cut, crop.published.pixels, crop.published.box]] : []));
// Every slot of these crops, as the batch finds them: by `assertion_crop` and `current_claim_crop`.
const KEYS = "SELECT DISTINCT json_extract(value,'$[0]'),json_extract(value,'$[1]'),json_extract(value,'$[2]'),json_extract(value,'$[3]') FROM json_each(?1)";
if (RESOLVE.split(KEYS).length !== 2) throw new Error("data/ledger.json's resolver changed: its keys");
const CROPS = "SELECT json_extract(value,'$[0]') FROM json_each(?1)";
export const resolveCropsClearQuery = () => `DELETE FROM current_claims WHERE crop IN (${CROPS})`;
// ?1 and ?2 are both the crops, as `shown` reads them.
export const resolveCropsWriteQuery = () => resolveWriteQuery().replace(KEYS,
  "SELECT DISTINCT a.subject,a.predicate,a.scope,a.slot FROM json_each(?1) j JOIN assertions a ON a.crop=json_extract(j.value,'$[0]')");
/** The statements that resolve every claim on these crops again, to run after the rows that changed them. A grapheme claim
 *  that holds is dated `at`, for the publisher's filing. */
export function resolveCrops(env: Env, crops: (CropNow | null)[], at: string): D1PreparedStatement[] {
  const shown = shownList(crops);
  return [env.ATLAS.prepare(resolveCropsClearQuery()).bind(shown), env.ATLAS.prepare(resolveCropsWriteQuery()).bind(shown, shown),
    env.ATLAS.prepare(`UPDATE current_claims SET at=?2 WHERE crop IN (${CROPS}) AND predicate='has_grapheme'`).bind(shown, at),
    env.ATLAS.prepare(`INSERT INTO site(key,value)
      SELECT 'claims_rev','1' FROM json_each(?1) j JOIN current_claims c INDEXED BY current_claim_crop
        ON c.crop=json_extract(j.value,'$[0]') AND c.predicate='has_grapheme' LIMIT 1
      ON CONFLICT(key) DO UPDATE SET value=CAST(value AS INTEGER)+1`).bind(shown)];
}
// A crop of `shown` that a publication has cut again since it was read; a write that finds one is refused whole.
const CUT_SINCE = (list: string) => `EXISTS(SELECT 1 FROM json_each(${list}) j JOIN crops c ON c.id=json_extract(j.value,'$[0]') WHERE c.cut<>json_extract(j.value,'$[1]'))`;
/** Whether a claim made on evidence `version` at `cut` rests on a crop as it stands, as `holds` reads it for a slot. */
export function restsOn(crop: CropNow, cut: number, version: string | null) {
  const { published } = crop, { pixels } = published, waits = crop.cut !== published.cut, box = crop.version?.slice(crop.version.lastIndexOf('@')) ?? null;
  const ends = (end: string | null) => end !== null && version !== null && version.endsWith(end);
  const same = pixels !== null && box !== null && pixels.some(image => ends(image + box));
  return !waits && (box === null || crop.kind === CORPUS) ? cut === crop.cut || same
    : same || (crop.kind === CORPUS || pixels === null) && ends(box) && cut === crop.cut;
}

// Crops leave the ledger by public id: a crop claim's subject is its crop, and every crop column is.
const outRow = (row: Json) => row.crop == null ? row : { ...row, subject: publicId(row.crop), crop: publicId(row.crop) };
const outEvidence = (items: Json[]) => items.map(e => e.crop == null ? e : { ...e, crop: publicId(e.crop) });
const parseRow = (row: Json) => outRow({ ...row, value: row.value === null ? null : JSON.parse(row.value),
  members: JSON.parse(row.members), supporting: JSON.parse(row.supporting), claims: JSON.parse(row.claims) });

/** A subject the ledger reads: a crop, by its integer id, or a book, form or word, by its key. */
export type Subject = { crop: number } | { subject: string };
// A subject's resolved slots that hold now; a crop's rows resolved on another cut do not. A crop's are
// one range of `current_claim_crop`, another subject's one of the primary key.
export const currentCropClaimsQuery = () => `SELECT c.* FROM current_claims c WHERE c.crop=?1
  AND c.cut IS ${effectiveCut('?1')} ORDER BY c.predicate,c.scope,c.slot`;
export const currentClaimsQuery = () => `SELECT c.* FROM current_claims c WHERE c.subject=? AND c.crop IS NULL
  ORDER BY c.predicate,c.scope,c.slot`;
async function currentOf(env: Env, of: Subject) {
  const statement = 'crop' in of ? env.ATLAS.prepare(currentCropClaimsQuery()).bind(of.crop) : env.ATLAS.prepare(currentClaimsQuery()).bind(of.subject);
  return (await statement.all<Json>()).results.map(parseRow);
}
async function repeat(env: Env, key: string, signature: string, fail: LedgerTools['fail']) {
  const saved = await env.ATLAS.prepare('SELECT request,response FROM ledger_submissions WHERE id=?').bind(key).first<{ request: string; response: string }>();
  if (saved && saved.request !== signature) fail(409, 'This submission was already saved with different values.');
  return saved ? JSON.parse(saved.response) as Json : null;
}
export function submissionId(input: Json, tools: Pick<LedgerTools, 'text' | 'fail'>) {
  const id = tools.text(input.id, 64, 'submission id', true)!;
  if (!/^[0-9a-f-]{36}$/i.test(id)) tools.fail(422, 'Invalid submission id.');
  return id;
}
// A saved response names its crop by integer id and cut (`crop`, `cut`), its other subject by key
// (`subject`); out of the Worker, a crop's subject is its public id.
const subjectOf = (saved: Json): Subject => saved.crop != null ? { crop: saved.crop } : { subject: saved.subject };
const answered = (saved: Json) => {
  const { crop, cut: _cut, ...rest } = saved;
  return crop == null ? rest : { ...rest, subject: publicId(crop) };
};
/** A saved response with its crop: one saved before the cutover that lacks it names its crop by text
 *  id, read through the alias map; a subject the map lacks is no crop. */
export async function withCrop(env: Env, saved: Json, alias: (text: string) => Promise<number | null>): Promise<Json> {
  if (saved.crop != null || typeof saved.subject !== 'string' || !saved.subject.includes(':')) return saved;
  const crop = await alias(saved.subject);
  return crop === null ? saved : { ...saved, crop };
}

// A random id in the shape of a UUID, made in SQL for rows a batch writes by selecting them.
export const SQL_UUID = `lower(hex(randomblob(4)))||'-'||lower(hex(randomblob(2)))||'-'||lower(hex(randomblob(2)))||'-'||lower(hex(randomblob(2)))||'-'||lower(hex(randomblob(6)))`;
/** The statement that retracts `actor`'s earlier live claims in a single-valued slot, run in the same
 *  batch after their new claim (`by`), so a concurrent claim of theirs is retracted too. */
export function retractOwn(env: Env, own: { key: string; actor: string; subject: string; predicate: string; scope: string; at: string; by: string; owned: string }) {
  return env.ATLAS.prepare(`INSERT INTO assertion_actions(id,submission,assertion,action,actor,at,reason)
    SELECT 'cf:'||${SQL_UUID},?,a.id,'retract',?,?,? FROM assertions a WHERE a.subject=? AND a.predicate=? AND a.scope=? AND a.slot=''
    AND (a.asserted_by=? OR a.asserted_by IN ${own.owned}) AND a.submission IS NOT ? AND NOT EXISTS (SELECT 1 FROM assertion_actions x WHERE x.assertion=a.id AND x.action='retract')`)
    .bind(own.key, own.actor, own.at, 'superseded by ' + own.by, own.subject, own.predicate, own.scope, own.actor, own.key);
}

type Slot = [string, string, string, string];
/** Rows one write adds, the slots they fall in, to be resolved in the same batch, and the crops they are about. */
export type Plan = { statements: D1PreparedStatement[]; keys: Slot[]; crops?: number[] };

// The first claim on a corpus glyph records when the glyph was first written, as its first review
// would (`corpus_rows`, the order the old `units` rows kept).
export const corpusRowQuery = () => 'INSERT OR IGNORE INTO corpus_rows(crop,seq) SELECT ?,coalesce(max(seq),0)+1 FROM corpus_rows';
const CORPUS = 1;

/** The rows of one claim on a crop by `actor` (several members make an alternative set), and the
 *  retraction of the actor's own earlier claims in a slot that takes one value. The claim rests on the
 *  crop's cut now, whose version the caller has checked is the one its reviewer saw. */
export async function planClaim(env: Env, claim: { key: string; actor: string; crop: CropNow; predicate: string; scope: string;
  members: Member[]; tier?: string; method?: string | null; evidence?: Evidence[]; at: string }, tools: LedgerTools) {
  const { key, actor, crop, predicate, scope, members, at } = claim, subject = crop.text;
  const set = members.length > 1 ? 'cf:' + crypto.randomUUID() : null, ids = members.map(() => 'cf:' + crypto.randomUUID());
  const statements: D1PreparedStatement[] = [];
  if (crop.kind === CORPUS) statements.push(env.ATLAS.prepare(corpusRowQuery()).bind(crop.id));
  members.forEach((m, i) => {
    statements.push(env.ATLAS.prepare(`INSERT INTO assertions(id,submission,subject,crop,cut,predicate,scope,slot,object,value,alternative_set,tier,asserted_by,asserted_at,confidence,confidence_scheme,method)
      VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)`).bind(ids[i], key, subject, crop.id, crop.cut, predicate, scope, slotOf(predicate, m, tools.canonical), m.object,
      m.value === null ? null : tools.canonical(m.value), set, claim.tier ?? 'observed', actor, at, m.confidence, m.confidence_scheme, claim.method ?? null));
    statements.push(env.ATLAS.prepare(`INSERT INTO assertion_evidence(assertion,kind,ref,crop,cut) VALUES(?1,'crop',iif(${CUT_SINCE('?5')},NULL,?2),?3,?4)`)
      .bind(ids[i], crop.version, crop.id, crop.cut, shownList([crop])));
    for (const e of claim.evidence ?? []) statements.push(env.ATLAS.prepare('INSERT INTO assertion_evidence(assertion,kind,ref,locator) VALUES(?,?,?,?)')
      .bind(ids[i], e.kind, e.ref, e.locator));
  });
  if (PREDICATES[predicate].cardinality === 'one') statements.push(retractOwn(env, { key, actor, subject, predicate, scope, at, by: ids[0], owned: tools.owned(actor) }));
  const keys = [...new Set(members.map(m => slotOf(predicate, m, tools.canonical)))].map((slot): Slot => [subject, predicate, scope, slot]);
  return { statements, keys, crops: [crop.id], assertions: ids };
}

/** The rows of one claim about a subject that is no crop: a form, a grapheme or a book. It rests on no
 *  evidence version, so nothing is checked against a cut, and no crop row is written. */
export async function planSubjectClaim(env: Env, claim: { key: string; actor: string; subject: string; predicate: string;
  scope: string; members: Member[]; tier?: string; method?: string | null; at: string }, tools: LedgerTools) {
  const { key, actor, subject, predicate, scope, members, at } = claim;
  const set = members.length > 1 ? 'cf:' + crypto.randomUUID() : null, ids = members.map(() => 'cf:' + crypto.randomUUID());
  const statements = members.map((m, i) => env.ATLAS.prepare(`INSERT INTO assertions(id,submission,subject,predicate,scope,slot,object,value,alternative_set,tier,asserted_by,asserted_at,confidence,confidence_scheme,method)
    VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)`).bind(ids[i], key, subject, predicate, scope, slotOf(predicate, m, tools.canonical), m.object,
    m.value === null ? null : tools.canonical(m.value), set, claim.tier ?? 'observed', actor, at, m.confidence, m.confidence_scheme, claim.method ?? null));
  if (PREDICATES[predicate].cardinality === 'one') statements.push(retractOwn(env, { key, actor, subject, predicate, scope, at, by: ids[0], owned: tools.owned(actor) }));
  const keys = [...new Set(members.map(m => slotOf(predicate, m, tools.canonical)))].map((slot): Slot => [subject, predicate, scope, slot]);
  return { statements, keys, assertions: ids };
}

/** The rows of one action by `actor` on claim `target`: a retraction is the asserter's (under any id
 *  they hold), an accept or a reject anyone else's, an adjudication an admin's; retracting one
 *  alternative retracts its set. A verdict on a claim taken back would count for nothing, so it is refused,
 *  with the claims that now stand in the slot for its asserter (`standing`): they may say otherwise than
 *  the one judged, so the verdict is not carried over to them. */
export async function planAction(env: Env, act: { key: string; actor: string; target: string; action: string; reason: string;
  admin: boolean; at: string }, tools: LedgerTools) {
  const { key, actor, target, action, reason, at } = act;
  if (!ACTIONS.has(action)) tools.fail(422, 'Unknown action.');
  const found = await env.ATLAS.prepare(`SELECT a.*,a.asserted_by IN ${tools.owned(actor)} OR a.asserted_by=? AS mine FROM assertions a WHERE a.id=?`)
    .bind(actor, target).first<Json>() ?? tools.fail(404, 'No such claim.');
  if (action === 'retract' && !found.mine) tools.fail(403, 'Only the person who made a claim can retract it.');
  if ((action === 'accept' || action === 'reject') && found.mine) tools.fail(422, 'A claim is already its asserter\'s own; retract it instead.');
  if (action === 'adjudicate' && !act.admin) tools.fail(403, 'Only an adjudicator can decide between claims.');
  if (action !== 'retract') await refuseRetracted(env, found, tools.fail);
  const members = action === 'retract' && found.alternative_set
    ? (await env.ATLAS.prepare('SELECT id FROM assertions WHERE alternative_set=? ORDER BY rowid').bind(found.alternative_set).all<{ id: string }>()).results.map(r => r.id)
    : [target];
  const open = action === 'retract' ? (await env.ATLAS.prepare(`SELECT value AS id FROM json_each(?) WHERE NOT EXISTS
    (SELECT 1 FROM assertion_actions x WHERE x.assertion=json_each.value AND x.action='retract')`).bind(JSON.stringify(members)).all<{ id: string }>()).results.map(r => r.id) : members;
  if (!open.length) tools.fail(409, 'This claim was already retracted.');
  const ids = open.map(() => 'cf:' + crypto.randomUUID());
  // A verdict names its claim only while nobody has taken it back: taken back since it was read, the row names none, which the
  // table refuses, and the batch with it.
  const statements = open.map((one, i) => env.ATLAS.prepare(`INSERT INTO assertion_actions(id,submission,assertion,action,actor,at,reason) VALUES(?1,?2,
    ${action === 'retract' ? '?3' : "CASE WHEN EXISTS(SELECT 1 FROM assertion_actions x WHERE x.assertion=?3 AND x.action='retract') THEN NULL ELSE ?3 END"},?4,?5,?6,?7)`)
    .bind(ids[i], key, one, action, actor, at, reason));
  const subject: Subject = found.crop != null ? { crop: found.crop } : { subject: found.subject };
  return { statements, keys: [[found.subject, found.predicate, found.scope, found.slot]] as Slot[], crops: found.crop != null ? [found.crop as number] : [],
    actions: ids, subject, claim: found };
}

/** The claims of `claim`'s asserter that stand in its slot: what they say there since they took it back. */
export const standingQuery = () => `SELECT a.id FROM assertions a WHERE a.subject=?1 AND a.predicate=?2 AND a.scope=?3 AND a.slot=?4
  AND (a.asserted_by=?5 OR a.asserted_by IN (SELECT o.key FROM actors o JOIN actors w ON w.user=o.user WHERE w.key=?5 AND w.user IS NOT NULL))
  AND NOT EXISTS (SELECT 1 FROM assertion_actions x WHERE x.assertion=a.id AND x.action='retract') ORDER BY a.rowid`;
async function refuseRetracted(env: Env, claim: Json, fail: LedgerTools['fail']) {
  if (!await env.ATLAS.prepare("SELECT 1 FROM assertion_actions x WHERE x.assertion=? AND x.action='retract'").bind(claim.id).first()) return;
  const standing = (await env.ATLAS.prepare(standingQuery()).bind(claim.subject, claim.predicate, claim.scope, claim.slot, claim.asserted_by).all<{ id: string }>()).results;
  fail(409, 'This claim was taken back.', { standing: standing.map(row => row.id) });
}

/** The response saved for submission `key`, or null; a reuse of its id with another request is refused. */
export async function savedSubmission(env: Env, key: string, signature: string, fail: LedgerTools['fail']) {
  return repeat(env, key, signature, fail);
}

/** Write a submission's rows, the resolution of their slots and the submission itself in one batch,
 *  and answer with the response saved, which names the claims the batch retracted (only the batch
 *  knows them). A batch that fails because the same submission landed meanwhile answers with that one.
 *  A write that moves a crop's grapheme claim then files the crop's runs again (`refile`). A crop cut again since it
 *  was read is read again, for an action on a claim; a claim made on it is refused. */
export async function commitPlan(env: Env, submission: { key: string; actor: string; signature: string; at: string },
  plan: Plan, response: Json, tools: LedgerTools): Promise<Json> {
  const ids = [...new Set(plan.crops ?? [])];
  let crops = await Promise.all(ids.map(crop => tools.now(crop)));
  for (let attempt = 0; ; attempt++) {
    const statements = [...plan.statements, ...resolveSlots(env, [...new Map(plan.keys.map(k => [JSON.stringify(k), k])).values()], crops),
      env.ATLAS.prepare(`INSERT INTO ledger_submissions(id,actor,request,response,at) VALUES(?1,?2,iif(${CUT_SINCE('?6')},NULL,?3),json_set(?4,'$.retracted',
        json((SELECT json_group_array(assertion) FROM assertion_actions WHERE submission=?1 AND action='retract'))),?5)`)
        .bind(submission.key, submission.actor, submission.signature, JSON.stringify(response), submission.at, shownList(crops))];
    try { await env.ATLAS.batch(statements); break } catch (error) {
      const again = await repeat(env, submission.key, submission.signature, tools.fail);
      if (again) { await refiled(plan, tools); return again }
      if (/NOT NULL constraint failed: assertion_evidence\.ref/.test(String(error))) tools.fail(409, 'This crop was cut again. Reload it.');
      const read = await Promise.all(ids.map(crop => tools.now(crop, true)));
      if (attempt > 1 || read.every((crop, i) => crop?.published.cut === crops[i]?.published.cut)) throw error;
      crops = read;
    }
  }
  await refiled(plan, tools);
  return (await repeat(env, submission.key, submission.signature, tools.fail))!;
}

async function refiled(plan: Plan, tools: LedgerTools) {
  if (tools.refile && plan.keys.some(key => key[1] === 'has_grapheme')) for (const crop of plan.crops ?? []) await tools.refile(crop);
}

// A grapheme is named by its code points (`U+5F8C`, at most four, or a well-formed IDS description),
// as the site's character keys are.
export const GRAPHEME_KEY = /^U\+[0-9A-F]{4,6}( U\+[0-9A-F]{4,6})*$/;
export const keyText = (key: string) => key.split(' ').map(point => String.fromCodePoint(parseInt(point.slice(2), 16))).join('');
// A Unicode scalar value: within the code space, and no surrogate.
const scalar = (point: string) => { const n = parseInt(point.slice(2), 16); return n <= 0x10FFFF && (n < 0xD800 || n > 0xDFFF) };
const keyOf = (text: string) => [...text].map(c => 'U+' + c.codePointAt(0)!.toString(16).toUpperCase().padStart(4, '0')).join(' ');
/** Whether `key` names a grapheme as the site writes its keys: `U+5F8C`, never `U+005F8C`. */
export const graphemeKey = (key: unknown): key is string => {
  if (typeof key !== 'string' || !GRAPHEME_KEY.test(key)) return false;
  const points = key.split(' ');
  if (!points.every(scalar)) return false;
  const text = keyText(key);
  return units(text).length <= FORM_LONGEST && keyOf(text) === key && (points.length <= 4 || idsCharacter(text));
};
/** Whether `text` may be added as a new grapheme: one grapheme cluster or a well-formed IDS,
 *  with no control, format, surrogate, or whitespace characters and no leading combining mark. */
export const validGraphemeText = (text: string): boolean => {
  if (!text || /[\p{Cc}\p{Cf}\p{Cs}\p{Z}]/u.test(text) || /^\p{M}/u.test(text)) return false;
  return isSequence(text) ? idsCharacter(text) : single(text);
};
/** Resolve a grapheme key to the head of its family. If the character is not in `graphemes` yet
 *  and is a valid grapheme (or a drawn form whose grapheme is resolved), returns `{ head, create: true }`
 *  so the caller can insert it atomically in the same batch as the claim. */
export async function resolveGrapheme(env: Env, key: unknown): Promise<{ head: string; create: boolean } | null> {
  if (!graphemeKey(key)) return null;
  let head = (await keyHeads(env, [key], { fresh: true })).get(key)!;
  if ((await headKeys(env, [head])).length) return { head, create: false };
  const text = keyText(head);
  const drawn = drawnForm(text);
  if (drawn) {
    const forKey = keyOf(drawn.for);
    head = (await keyHeads(env, [forKey], { fresh: true })).get(forKey)!;
    if ((await headKeys(env, [head])).length) return { head, create: false };
    return validGraphemeText(keyText(head)) ? { head, create: true } : null;
  }
  return validGraphemeText(text) ? { head, create: true } : null;
}
/** Statement that adds a newly claimed grapheme to `graphemes` as its own family head. */
export const ensureGraphemeStatement = (env: Env, key: string) =>
  env.ATLAS.prepare('INSERT OR IGNORE INTO graphemes(text) VALUES(?)').bind(keyText(key));
/** The key of the grapheme that heads the family each of `keys` is filed under now; a key the table
 *  does not hold heads itself. Uses `JOIN json_each` instead of an `IN` subquery to avoid a temp B-tree. */
export const keyHeadsQuery = () => `SELECT g.text,coalesce(h.text,g.text) AS head FROM json_each(?) j
  JOIN graphemes g ON g.text=j.value LEFT JOIN graphemes h ON h.id=g.head`;
const KEY_HEADS_MAX = 16_384;
let keyHeadsSeq = 0;
// Keep only settled key->head mappings per `(env.ATLAS, headsKey)` for at most `CATALOGUE_LAG` seconds
// when `CATALOGUE_LAG > 0` (never cross-request in-flight promises, which belong to their request in workerd).
// Bounding entries by `CATALOGUE_LAG` ensures async `drawnHeads` updates in `followCorpus` never linger past lag.
const keyHeadsHeld = new WeakMap<D1Database, { scope: string; map: Map<string, string>; seq: number; until: number }>();
export type KeyHeadsOptions = { fresh?: boolean; scope?: string; now?: number };
export async function keyHeads(env: Env, keys: string[], options?: KeyHeadsOptions): Promise<Map<string, string>> {
  const wanted = [...new Set(keys.filter(graphemeKey))];
  if (!wanted.length) return new Map(keys.map(key => [key, key]));

  const now = options?.now ?? Date.now();
  const lag = Number(env.CATALOGUE_LAG);
  const keep = !options?.fresh && Number.isFinite(lag) && lag > 0;
  let resolvedScope = options?.scope;
  if (keep && !resolvedScope) {
    try { resolvedScope = headsKey(await catalogueStamps(env, now)); } catch { resolvedScope = undefined; }
  }
  const canCache = keep && Boolean(resolvedScope);
  const seq = canCache ? ++keyHeadsSeq : 0;
  const cached = canCache ? keyHeadsHeld.get(env.ATLAS) : undefined;
  const cachedMap = cached && cached.scope === resolvedScope && cached.until > now ? cached.map : undefined;
  const missing = cachedMap ? wanted.filter(k => !cachedMap.has(k)) : wanted;

  const heads = new Map<string, string>();
  if (cachedMap) {
    for (const k of wanted) {
      const hit = cachedMap.get(k);
      if (hit !== undefined) heads.set(k, hit);
    }
  }
  if (missing.length) {
    const rows = (await env.ATLAS.prepare(keyHeadsQuery()).bind(JSON.stringify(missing.map(keyText))).all<{ text: string; head: string }>()).results;
    const found = new Map(rows.map(r => [keyOf(r.text), keyOf(r.head)]));
    for (const k of missing) heads.set(k, found.get(k) ?? k);
    if (canCache) {
      const latest = keyHeadsHeld.get(env.ATLAS);
      let target: Map<string, string> | null = null;
      if (latest && latest.scope === resolvedScope && latest.until > now) {
        target = latest.map;
      } else if (seq > (latest?.seq ?? 0)) {
        target = new Map<string, string>();
        keyHeadsHeld.set(env.ATLAS, { scope: resolvedScope!, map: target, seq, until: now + lag * 1000 });
      }
      if (target) {
        for (const k of missing) {
          if (target.size >= KEY_HEADS_MAX && !target.has(k)) break;
          target.set(k, heads.get(k)!);
        }
      }
    }
  }
  return new Map(keys.map(key => [key, heads.get(key) ?? key]));
}
export const headsQuery = () => 'SELECT text FROM graphemes WHERE text IN (SELECT value FROM json_each(?)) AND coalesce(head,id)=id';
/** The keys among `named` of graphemes that head their family: a `has_grapheme` claim names one. */
export async function headKeys(env: Env, named: string[]): Promise<string[]> {
  const keys = named.filter(graphemeKey);
  if (!keys.length) return [];
  const heads = new Set((await env.ATLAS.prepare(headsQuery()).bind(JSON.stringify(keys.map(keyText))).all<{ text: string }>()).results.map(r => r.text));
  return keys.filter(key => heads.has(keyText(key)));
}

/** Refuse a write on a crop its reviewer saw at another version: it was cut again, or its box redrawn. */
export function sameVersion(crop: CropNow, seen: unknown, fail: LedgerTools['fail']) {
  if (!crop.version) fail(409, 'This crop has no image to make a claim about.');
  if (seen !== crop.version) fail(409, 'This crop was cut again. Reload it.');
}

/** Record one claim about a crop (several members make an alternative set) as `actor`. The claim names
 *  the evidence version its reviewer saw (`crop_version`), and one made after the crop was recut is
 *  refused. A new claim in a slot that takes one value retracts the actor's own earlier ones there. */
export async function writeClaim(env: Env, input: Json, actor: string, tools: LedgerTools) {
  const id = submissionId(input, tools), key = actor + ':' + id, signature = tools.canonical(input);
  const found = await repeat(env, key, signature, tools.fail);
  if (found) {
    const previous = await withCrop(env, found, tools.alias);
    // A submission sent again files its crop's runs again, in case the first send stopped before it did.
    if (input.predicate === 'has_grapheme' && previous.crop != null) await tools.refile?.(previous.crop);
    return { ...answered(previous), current: await currentOf(env, subjectOf(previous)) };
  }
  const predicate = tools.text(input.predicate, 64, 'predicate', true)!;
  const spec = PREDICATES[predicate] ?? tools.fail(422, `Unknown predicate ${predicate}.`);
  const scope = tools.text(input.scope ?? '', 128, 'scope') ?? '';
  const raw = input.claims;
  if (!Array.isArray(raw) || raw.length < 1 || raw.length > MEMBERS_MAX) tools.fail(422, `A claim names 1–${MEMBERS_MAX} values.`);
  const members: Member[] = raw.map((m: Json) => ({ object: m?.object == null ? null : tools.text(m.object, FORM_TEXT_LONGEST, 'object', true),
    value: m?.value ?? null, confidence: m?.confidence ?? null, confidence_scheme: m?.confidence_scheme == null ? null : tools.text(m.confidence_scheme, 64, 'confidence scheme', true) }));
  // An object this route can name is a form or a word the site holds, or a grapheme: the head of the family
  // its key is filed under now (or a new grapheme added with the claim), so a claim kept under a key that
  // has joined another family is the head's.
  const heads = await keyHeads(env, members.flatMap(m => m.object === null ? [] : [m.object]), { fresh: true });
  for (const m of members) if (m.object !== null) m.object = heads.get(m.object)!;
  const named = members.flatMap(m => m.object === null ? [] : [m.object]);
  const kinds: Record<string, string> = named.length ? Object.fromEntries((await env.ATLAS.prepare(`SELECT id,'form' AS kind FROM forms WHERE id IN (SELECT value FROM json_each(?1))
    UNION ALL SELECT id,'word' FROM words WHERE id IN (SELECT value FROM json_each(?1))`).bind(JSON.stringify(named)).all<{ id: string; kind: string }>()).results.map(r => [r.id, r.kind])) : {};
  for (const key of await headKeys(env, named)) kinds[key] = 'grapheme';
  const newGraphemes = new Set<string>();
  if (spec.objects.includes('grapheme')) {
    for (const m of members) {
      if (m.object === null || kinds[m.object]) continue;
      const resolved = await resolveGrapheme(env, m.object);
      if (!resolved) continue;
      m.object = resolved.head;
      kinds[resolved.head] = 'grapheme';
      if (resolved.create) newGraphemes.add(resolved.head);
    }
  }
  const method = tools.text(input.method ?? null, 64, 'method');
  if (input.evidence != null && !Array.isArray(input.evidence)) tools.fail(422, 'Evidence is a list.');
  const evidence: Evidence[] = (input.evidence ?? []).map((e: Json) => ({ kind: tools.text(e?.kind, 16, 'evidence kind', true)!,
    ref: tools.text(e?.ref, 512, 'evidence reference', true)!, locator: tools.text(e?.locator ?? null, 512, 'evidence locator') }));
  checkClaims(predicate, members, kinds, tools.fail, method, evidence);
  if (spec.subject !== 'crop') tools.fail(422, `${predicate} has no subject the site can check yet.`);
  const crop = await tools.crop(env, tools.text(input.subject, 512, 'subject', true));
  sameVersion(crop, input.crop_version, tools.fail);
  const at = new Date().toISOString();
  const plan = await planClaim(env, { key, actor, crop, predicate, scope, members, at, method, evidence }, tools);
  for (const grapheme of newGraphemes) plan.statements.unshift(ensureGraphemeStatement(env, grapheme));
  const saved = await commitPlan(env, { key, actor, signature, at }, plan, { submission: key, crop: crop.id, cut: crop.cut, assertions: plan.assertions }, tools);
  return { ...answered(saved), current: await currentOf(env, { crop: crop.id }) };
}

/** Accept, reject, retract or adjudicate one claim as `actor` (`planAction`). */
export async function actOnClaim(env: Env, input: Json, target: string, actor: string, admin: boolean, tools: LedgerTools) {
  const id = submissionId(input, tools), key = actor + ':' + id, signature = tools.canonical({ target, input });
  const found = await repeat(env, key, signature, tools.fail);
  if (found) {
    const previous = await withCrop(env, found, tools.alias);
    // An action sent again files its crop's runs again, in case the first send stopped before it did; a
    // crop whose runs are filed as its claims read writes nothing.
    if (previous.crop != null) await tools.refile?.(previous.crop);
    return { ...answered(previous), current: await currentOf(env, subjectOf(previous)) };
  }
  const at = new Date().toISOString();
  const plan = await planAction(env, { key, actor, target, action: tools.text(input.action, 16, 'action', true)!,
    reason: tools.text(input.reason ?? '', 500, 'reason') ?? '', admin, at }, tools);
  let saved: Json;
  try { saved = await commitPlan(env, { key, actor, signature, at }, plan, { submission: key, ...plan.subject, actions: plan.actions }, tools) } catch (error) {
    // The claim may have been taken back between the read and the batch, which then refuses the verdict.
    if (input.action !== 'retract') await refuseRetracted(env, plan.claim, tools.fail);
    throw error;
  }
  return { ...answered(saved), current: await currentOf(env, plan.subject) };
}

// A subject's latest claims, oldest first, each with its evidence and the actions taken on it: one
// range of `assertion_crop` or `assertion_slot` read backwards, and each claim's rows by their own keys.
const CLAIM_PARTS = `(SELECT json_group_array(json_object('kind',e.kind,'ref',e.ref,'locator',e.locator,'crop',e.crop,'cut',e.cut)) FROM assertion_evidence e WHERE e.assertion=a.id) AS evidence,
  (SELECT json_group_array(json_object('assertion',p.premise,'role',p.role)) FROM assertion_premises p WHERE p.assertion=a.id) AS premises,
  (SELECT json_group_array(json_object('id',x.id,'action',x.action,'actor',x.actor,'at',x.at,'reason',x.reason)) FROM assertion_actions x WHERE x.assertion=a.id) AS actions`;
export const claimHistoryQuery = (by: 'crop' | 'subject') => `SELECT * FROM (SELECT a.*,${CLAIM_PARTS}
  FROM assertions a WHERE ${by === 'crop' ? 'a.crop=?' : 'a.subject=? AND a.crop IS NULL'} ORDER BY a.asserted_at DESC,a.id DESC LIMIT ${HISTORY_MAX})
  ORDER BY asserted_at,id`;
const parseClaim = (row: Json) => outRow({ ...row, value: row.value === null ? null : JSON.parse(row.value),
  evidence: outEvidence(JSON.parse(row.evidence)), premises: JSON.parse(row.premises), actions: JSON.parse(row.actions) });
/** A subject's claims and its current slots; a crop's subject is its public id. */
export async function claimsOf(env: Env, of: Subject) {
  const statement = 'crop' in of ? env.ATLAS.prepare(claimHistoryQuery('crop')).bind(of.crop) : env.ATLAS.prepare(claimHistoryQuery('subject')).bind(of.subject);
  const history = (await statement.all<Json>()).results.map(parseClaim);
  return { subject: 'crop' in of ? publicId(of.crop) : of.subject, resolver: RESOLVER, current: await currentOf(env, of), history };
}

// The ledger for `glyph_atlas.review.cloudflare_import`, a page at a time in the order it was written:
// claims after rowid `after`, actions after rowid `actions_after`, each with its evidence and premises.
const EXPORT_MAX = 500;
export const ledgerClaimsQuery = () => `SELECT a.rowid AS seq,a.*,
  (SELECT json_group_array(json_object('kind',e.kind,'ref',e.ref,'locator',e.locator,'crop',e.crop,'cut',e.cut)) FROM assertion_evidence e WHERE e.assertion=a.id) AS evidence,
  (SELECT json_group_array(json_object('premise',p.premise,'role',p.role)) FROM assertion_premises p WHERE p.assertion=a.id) AS premises
  FROM assertions a WHERE a.rowid>? ORDER BY a.rowid LIMIT ?`;
export const ledgerActionsQuery = () => 'SELECT rowid AS seq,* FROM assertion_actions WHERE rowid>? ORDER BY rowid LIMIT ?';
export async function ledgerPage(env: Env, q: URLSearchParams, integer: (q: URLSearchParams, key: string, fallback: number, max?: number) => number) {
  const after = integer(q, 'after', 0, Number.MAX_SAFE_INTEGER), actionsAfter = integer(q, 'actions_after', 0, Number.MAX_SAFE_INTEGER);
  const limit = Math.max(1, integer(q, 'limit', EXPORT_MAX, EXPORT_MAX));
  const [claims, actions] = await env.ATLAS.batch<Json>([env.ATLAS.prepare(ledgerClaimsQuery()).bind(after, limit),
    env.ATLAS.prepare(ledgerActionsQuery()).bind(actionsAfter, limit)]);
  const assertions: Json[] = claims.results.map(row => outRow({ ...row, evidence: outEvidence(JSON.parse(row.evidence)), premises: JSON.parse(row.premises) }));
  return { version: 1, kind: 'atlas-ledger', resolver: RESOLVER, assertions, actions: actions.results,
    next: { after: assertions.at(-1)?.seq ?? after, actions_after: actions.results.at(-1)?.seq ?? actionsAfter },
    done: assertions.length < limit && actions.results.length < limit };
}
