import { DAMAGE_COLUMNS, DAMAGE_JOIN, damageFields, type DamageRow } from './cropDamage';
import { fieldStatusFromLocked } from './fieldLocks';
// A crop's record on glyph-atlas-v3, as the inspector reads it: the bundle entry (a collected crop) or the
// published record its entry points to (a corpus glyph), under the crop's row and what reviews and form
// decisions have set since. The publisher leaves out of a bundle entry the fields a row, a review or a form
// decision holds and those the Worker computes (scripts/atlas3/build.py `ROW_FIELDS`); this puts them back.
import { bundle, publicId, pageOf, slotOf, type Entry } from './atlas3';
import { corpusPageByKey } from './corpusPages';
import { readRecords, recordKey } from './records';
import { formed, type UnitForm } from './forms';
import { categoryOf, isGugyeol, isHan, isSeal } from './category';
import { graphemeKey, keyText } from './ledger';
import { drawnForm } from './representation';

type Json = Record<string, any>;
export const codePoints = (value: string) => [...value].map(c => 'U+' + c.codePointAt(0)!.toString(16).toUpperCase().padStart(4, '0')).join(' ');

// The source pixels a reviewer may redraw a crop's box in, in page/source pixels: the context
// rectangle around the crop, when a context image and source coordinates are published.
export function redrawLimits(data: Json): { x: number; y: number; w: number; h: number } | null {
  const c = data?.context_box, s = data?.source_scale ?? [1, 1];
  if (data?.context === false || data?.proxyable === false || !c || !data?.crop_box || !data?.context_image) return null;
  if (!Array.isArray(s) || !(s[0] > 0) || !(s[1] > 0)) return null;
  return { x: Math.floor(c.x / s[0]), y: Math.floor(c.y / s[1]), w: Math.ceil((c.x + c.w) / s[0]) - Math.floor(c.x / s[0]), h: Math.ceil((c.y + c.h) / s[1]) - Math.floor(c.y / s[1]) };
}

/** Whether a crop record or bundle entry can be redrawn without reading its page bundle. */
export function isCropEditable(data: Json): boolean {
  if (redrawLimits(data)) return true;
  const s = data?.source_scale ?? [1, 1];
  return Boolean(
    (data?.context_basis === 'page_photo' || data?.context_basis === 'derived_viewport')
    && data?.context !== false
    && data?.proxyable !== false
    && data?.crop_box
    && Array.isArray(s) && s[0] > 0 && s[1] > 0,
  );
}
// A crop's evidence version: its id, its image checksum and its box in whole pixels; a box of anything
// else has none. A crop is named by its public id.
export function cropVersion(id: string, data: Json): string | null {
  const pixels = data.image_sha256 ?? data.source_revision ?? null;
  if (typeof pixels !== 'string') return null;
  const box = data.box;
  if (box == null) return `${id}@${pixels}@`;
  const values = ['x', 'y', 'w', 'h'].map(key => box[key]);
  return values.every(Number.isSafeInteger) ? `${id}@${pixels}@${values.join(',')}` : null;
}

// Entry fields that are the bundle's own bookkeeping, never the record's.
const INTERNAL = ['slot', 'id', 'image_place', 'context_image_place', 'record_place', 'cuts', 'cut_at', 'encodings', 'retired', 'replaced_by'];
// A mark (`seen`, `hard`) is the review queue's: the record of a marked crop is still pending.
const MARK_STATES = new Set(['seen', 'hard']);
// A review saved before the issue was renamed names it `reading`; a record calls it `character`.
export const recordIssue = (issue: string | null) => issue === 'reading' ? 'character' : issue;
/** The event kind a publication flags a crop with. */
export const FLAG_KIND = 6;
/**
 * What a flagged crop stands flagged for: `issues`, the main problem first and a bad crop beside it; the
 * characters written for a joined crop (`correction`); and for a flag no person has confirmed, `proposed`
 * and the publication's `note`. What a reviewer wrote with an answer stays with the review.
 *
 * `row.flag` holds the crop's answers, the latest first. A batch correction judges the character alone and
 * carries another problem on (`kept`), so the flag is the one of the answer before it, unless the batch
 * names that problem itself.
 */
export function standingFlag(row: Pick<RecordRow, 'state' | 'issue' | 'flag'>): Json | null {
  const issue = recordIssue(row.issue);
  if (row.state !== 'flagged' || !issue) return null;
  const answers = row.flag ? JSON.parse(row.flag) as Json[] : [], carried = (answer: Json) => Boolean(answer.batch) && answer.kept !== null && answer.kept !== answer.issue;
  const by = answers.find(answer => !carried(answer)) ?? null;
  const settled = answers.slice(0, by ? answers.indexOf(by) : 0).some(answer => answer.kind === 0 || answer.named !== null);
  // The crop's last event holds the open issue; an older flag that names another says nothing of it.
  if (!by || recordIssue(by.kept ?? by.issue) !== issue) return { issues: [issue] };
  const main = recordIssue(by.issue);
  // A wrong character or joined characters stay open beside the bad crop unless the answer named the character.
  const beside = by.kept === 'crop' && by.named === null && (main === 'merged' || main === 'character' && !settled);
  const issues = beside ? [main, 'crop'] : [issue];
  return { issues, ...(issues[0] === 'merged' && by.text ? { correction: by.text } : {}),
    ...(by.kind === FLAG_KIND ? { proposed: true, ...(by.note ? { note: by.note } : {}) } : {}) };
}
export const recordState = (state: string | null) => state === null || MARK_STATES.has(state) ? 'pending' : state;
// The values of `data/vocab/style.yaml`. A row may still carry a code from the old site (`formal`,
// `printed`); one the vocabulary cannot name is read as unassessed, as a crop with no style is.
const STYLE_KEYS = new Set(['seal', 'clerical', 'regular', 'running', 'cursive', 'ming', 'gothic', 'mixed', 'unassessed']);
const recordStyle = (style: string | null) => style !== null && STYLE_KEYS.has(style) ? style : 'unassessed';

export type RecordRow = DamageRow & { id: number; kind: number; book: number; state: string | null; revision: number; cut: number;
  category: string | null; char: string | null; head: string | null; production: string | null; rev: number; page_key: string;
  document: string; x: number | null; y: number | null; w: number | null; h: number | null; issue: string | null; flag: string | null;
  reviewed: number; written: number; relabelled?: number; settled: number; redrawn_at: number | null; cluster_key: string | null; form_row: number; glyph_set: number; form: string | null; form_issue: string | null;
  form_character: string | null; written_family: string | null; style: string | null; own_style: number | null; base_style: string | null;
  locked_fields?: string | null;
  bbox_version?: string | null; grapheme_version?: string | null; form_version?: string | null; style_version?: string | null };
// The event of a style a reviewer gave one crop (`style` set) or took back to its publication's (`style` null),
// and its submission's target: no review, so the export, a rejection and the counts leave it out.
export const STYLE_KIND = 9, STYLE_TARGET = '@style';
/** The request target of a checked crop taken back to unreviewed (`reopen`, routes/review.ts). */
export const REOPEN_TARGET = '@reopen';
// An event that only moved a mark: a round's seen or hard (kinds 3 and 4), or an undo (kind 5) of a round
// that took one away. The old site kept marks beside the crop and never moved its revision for them.
const MARKED = (e: string) => `(${e}.kind IN (3,4) OR (${e}.kind=5 AND coalesce((SELECT k.kind FROM events k WHERE k.id=${e}.reverses),3) IN (3,4)))`;
/** How many mark events follow a crop's last other event: its revision less these is the one the old site
 *  gave it (`settled`). Only trailing marks are taken off: a mark made before a later review or re-cut
 *  (kind 7) stays in the revision, so such a crop shows one more than the old site would have per earlier
 *  mark. Reviews compare revisions in the same terms (the review port's `standing`), so this is the
 *  revision a client must send back; it is not the old site's count for those crops. */
export const MARKS = (c: string) => `(SELECT count(*) FROM events e WHERE e.crop=${c}.id AND ${MARKED('e')} AND e.revision>coalesce((SELECT max(f.revision)
    FROM events f WHERE f.crop=${c}.id AND NOT ${MARKED('f')}),-1))`;
// Whether a standing review explicitly named the crop's written character.
export const WRITTEN = (crop: string) => `EXISTS(SELECT 1 FROM events e WHERE e.crop=${crop} AND e.named IS NOT NULL
  AND NOT EXISTS(SELECT 1 FROM events u WHERE u.reverses=e.id))`;
/** Whether the publisher filed the crop under another character than its source names (`relabel.py`). A corpus
 *  glyph's published record keeps the source's own transcription, so its row says what it is written as. */
export const RELABELLED = (c: string) => `EXISTS(SELECT 1 FROM pipeline_runs pr WHERE pr.id=${c}.grapheme_run AND pr.source GLOB '*relabel.py')`;
// One crop's row with everything its record takes from D1, every join a key lookup and every event read a
// range of `events` (crop, revision). Each event holds the crop's values after it, undos (`reverses`) included, so a
// flagged crop's issue is its last event's: the one a batch correction left it with (`kept_issue`), else its
// answer's. Only an event that sets a redrawn box carries x..h (a redraw, or an undo that restores one); a
// pending redraw is dated by the first that set its box on the crop's cut (`redrawn_at`), as the old site kept a
// version's first record; the same box drawn on an earlier cut was another version. A verdict (kind below 3: match, wrong, unsure, 0003) that no undo
// reverses gives the record its category; the latest such event that named a character (`named`) makes the
// crop's label its written character.
// A corpus glyph's forms tool decision, as `formRow` reads it: its own `form_glyphs` row (fg), else its cluster's (fc).
export const FORM_COLUMNS = `fc.key AS cluster_key,fg.crop IS NOT NULL AS form_row,fg.decision IS NOT fg.carried AS glyph_set,iif(fg.crop IS NULL,fc.form,fg.form) AS form,
  iif(fg.crop IS NULL,nullif(fc.issue,'mixed'),fg.issue) AS form_issue,iif(fg.crop IS NULL,fc.character,fg.character) AS form_character,
  iif(fg.crop IS NULL,fc.written_family,fg.written_family) AS written_family`;
export const FORM_JOINS = 'LEFT JOIN form_glyphs fg ON fg.crop=c.id LEFT JOIN form_clusters fc ON fc.id=coalesce(fg.cluster,c.cluster)';
export type FormColumns = Pick<RecordRow, 'id' | 'cluster_key' | 'form_row' | 'glyph_set' | 'form' | 'form_issue' | 'form_character' | 'written_family'>;
export const recordQuery = () => `SELECT c.id,${DAMAGE_COLUMNS},c.kind,c.book,s.key AS state,c.revision,c.cut,k.key AS category,g.text AS char,
  h.text AS head,p.key AS production,pg.rev,pg.key AS page_key,b.key AS document,r.x,r.y,r.w,r.h,
  CASE WHEN s.key='flagged' THEN (SELECT i.key FROM events e LEFT JOIN codes i ON i.field='issue' AND i.code=coalesce(e.kept_issue,e.issue)
    WHERE e.crop=c.id ORDER BY e.revision DESC LIMIT 1) END AS issue,
  CASE WHEN s.key='flagged' THEN (SELECT json_group_array(json_object('kind',j.kind,'issue',i.key,'kept',k.key,'named',j.named,'text',j.text,'note',iif(j.kind=${FLAG_KIND},j.note,NULL),
      'batch',(SELECT q.request LIKE '%"target":"@batch"}' FROM submissions q WHERE q.id=j.submission)))
    FROM (SELECT * FROM events e WHERE e.crop=c.id AND e.kind IN (0,1,2,${FLAG_KIND}) AND NOT EXISTS(SELECT 1 FROM events u WHERE u.reverses=e.id) ORDER BY e.revision DESC LIMIT 100) j
    LEFT JOIN codes i ON i.field='issue' AND i.code=j.issue LEFT JOIN codes k ON k.field='issue' AND k.code=j.kept_issue) END AS flag,
  CASE WHEN r.x IS NOT NULL THEN (SELECT min(e.at) FROM events e WHERE e.crop=c.id AND e.cut=c.cut AND e.x=r.x AND e.y=r.y AND e.w=r.w AND e.h=r.h)
    END AS redrawn_at,
  EXISTS(SELECT 1 FROM events e WHERE e.crop=c.id AND e.kind<3 AND NOT EXISTS(SELECT 1 FROM events u WHERE u.reverses=e.id)) AS reviewed,
  ${WRITTEN('c.id')} AS written,${RELABELLED('c')} AS relabelled,
  c.revision-${MARKS('c')} AS settled,
  ${FORM_COLUMNS},st.key AS style,
  (SELECT e.style IS NOT NULL FROM events e WHERE e.crop=c.id AND e.kind=${STYLE_KIND} ORDER BY e.revision DESC LIMIT 1) AS own_style,
  (SELECT b.key FROM codes b WHERE b.field='style' AND b.code=r.base_style) AS base_style,
  (SELECT json_group_array(field) FROM crop_field_locks WHERE crop=c.id) AS locked_fields,
  (SELECT m.version FROM pipeline_runs pr JOIN model_versions m ON m.id=pr.model_version WHERE pr.id=c.bbox_run) AS bbox_version,
  (SELECT m.version FROM pipeline_runs pr JOIN model_versions m ON m.id=pr.model_version WHERE pr.id=c.grapheme_run) AS grapheme_version,
  (SELECT m.version FROM pipeline_runs pr JOIN model_versions m ON m.id=pr.model_version WHERE pr.id=c.form_run) AS form_version,
  (SELECT m.version FROM pipeline_runs pr JOIN model_versions m ON m.id=pr.model_version WHERE pr.id=c.style_run) AS style_version
  FROM crops c JOIN pages pg ON pg.id=c.id>>24 JOIN books b ON b.id=c.book
  LEFT JOIN codes s ON s.field='state' AND s.code=c.state LEFT JOIN codes k ON k.field='category' AND k.code=c.category
  LEFT JOIN codes st ON st.field='style' AND st.code=c.style
  LEFT JOIN graphemes g ON g.id=c.char LEFT JOIN graphemes h ON h.id=g.head LEFT JOIN productions p ON p.id=c.production
  LEFT JOIN reviews r ON r.crop=c.id ${FORM_JOINS}
  ${DAMAGE_JOIN}
  WHERE c.id=?1 AND c.kind<2`;

// A corpus glyph's forms tool row, in the shape `formed` reads: its `form_glyphs` row (its own glyph
// decision, or a cluster decision of an earlier clustering it carries), else its cluster's.
export function formRow(row: FormColumns): UnitForm | null {
  if (row.cluster_key === null && !row.form_row) return null;
  return { id: publicId(row.id), cluster: row.cluster_key ?? '', clustered: row.cluster_key === null ? 0 : 1, form: row.form,
    glyph_set: row.glyph_set ? 1 : 0, cluster_form: null, issue: row.form_issue, issue_character: row.form_character,
    written_family: row.written_family };
}

const scriptOf = (written: string): string => drawnForm(written) ? drawnForm(written)!.script : /\p{Script=Katakana}/u.test(written) ? 'katakana' : /\p{Script=Hiragana}/u.test(written) ? 'hiragana'
  : isHan(written) ? 'han' : /\p{Script=Hangul}/u.test(written) ? 'hangul' : /\p{Script=Tangut}/u.test(written) ? 'tangut'
  : isSeal(written) ? 'seal' : isGugyeol(written) ? 'gugyeol' : 'symbol';

/** A human reading takes precedence over an older forms-tool decision. */
export function writtenRecord(record: Json, written: string, head: string | null, basis = 'human_review'): Json {
  return { ...record, label: written, char: written, code_point: codePoints(written), written_character: written,
    identity_status: 'assigned', identity_basis: basis, script: scriptOf(written),
    grapheme: codePoints(head ?? written), visual_group: null, category: categoryOf(written) };
}

/** A corpus glyph's published record under the character the publisher relabelled it to (`RELABELLED`), if it did. */
export const relabelledRecord = (record: Json, row: { char: string | null; head?: string | null; relabelled?: number } | null | undefined): Json =>
  row?.relabelled && row.char ? writtenRecord(record, row.char, row.head ?? null, 'relabel') : record;

// Texts of `graphemes` with the head each is filed under, null for one no table files yet.
export const filedQuery = () => `SELECT g.text,h.text AS head FROM graphemes g LEFT JOIN graphemes h ON h.id=g.head WHERE g.text IN (SELECT value FROM json_each(?))`;
/** Records that name a grapheme, each under the head it is filed under now: a record keeps the one its publication, or a
 *  forms decision, gave it, and a later table may file it elsewhere. A record is under the head of what it is written
 *  with, a glyph with no character under its label's, as its runs are filed. One written with its row's character has
 *  that head there (`head`); for the others the texts are looked up, one read for all. A form no table files (a
 *  description, a character named since the last reference load) is of the grapheme the record names, under its head. */
export async function underHeads(env: Env, found: { record: Json; char: string | null; head: string | null }[]): Promise<Json[]> {
  type Found = typeof found[number];
  const names = ({ record }: Found) => graphemeKey(record.grapheme);
  const written = ({ record }: Found): string | null => record.written_character ?? record.char ?? record.label ?? null;
  const own = (f: Found) => f.head !== null && f.char !== null && written(f) === f.char;
  const asked = [...new Set(found.filter(f => names(f) && !own(f)).flatMap(f => [written(f), keyText(f.record.grapheme)]).filter(text => text))];
  const heads = new Map(asked.length ? (await env.ATLAS.prepare(filedQuery()).bind(JSON.stringify(asked)).all<{ text: string; head: string | null }>()).results.map(r => [r.text, r.head]) : []);
  return found.map(f => {
    if (!names(f)) return f.record;
    const head = own(f) ? f.head : heads.get(written(f) ?? '') ?? heads.get(keyText(f.record.grapheme));
    return head ? { ...f.record, grapheme: codePoints(head) } : f.record;
  });
}

/** The style the crop is listed under: its publication's, or one a reviewer gave it (`unit`), which they may change.
 *  `style_inherited` is its publication's, the one it goes back to; an overlay keeps it while a reviewer's style stands. */
export const styleFields = (row: Pick<RecordRow, 'style' | 'own_style' | 'base_style'>) => ({ style: recordStyle(row.style),
  style_basis: row.own_style ? 'unit' : 'none', style_editable: true, style_inherited: recordStyle(row.own_style ? row.base_style : row.style) });

/** The record of a crop from its row and the published fields (`base`: the bundle entry, or the corpus
 *  glyph's published record). `source_id` is the id the crop had before the cutover, which listings carry
 *  too (`cropItems`), so an address written with it (a citation's version token) is still read. */
export function cropRecord(row: RecordRow, base: Json, source: string): Json {
  const corpus = row.kind === 1;
  let record: Json = Object.fromEntries(Object.entries(base).filter(([key]) => !INTERNAL.includes(key)));
  if (corpus) record = formed(relabelledRecord(record, row), formRow(row), { codePoints });
  Object.assign(record, { id: publicId(row.id), source_id: source, ...(corpus ? { origin: 'corpus' } : {}) });
  if (!corpus) Object.assign(record, { label: row.char ?? record.label, production: row.production ?? 'unknown', page_id: row.page_key });
  const fieldStatus = fieldStatusFromLocked(row.locked_fields);
  const state = recordState(row.state);
  const provStatus = (name: 'bbox' | 'grapheme' | 'form' | 'style') => {
    if (fieldStatus[name] === 'human_verified') return 'human_verified';
    if (name === 'grapheme' && state === 'flagged') return 'human_flagged';
    if (name === 'form' && row.form_issue) return 'human_flagged';
    return 'machine_predicted';
  };
  Object.assign(record, { state, revision: row.settled });
  Object.assign(record, styleFields(row), damageFields(row), {
    damage_revision: row.damage_revision ?? 0,
    field_status: fieldStatus,
    field_provenance: {
      bbox: { status: provStatus('bbox'), version: row.bbox_version ?? 'legacy' },
      grapheme: { status: provStatus('grapheme'), version: row.grapheme_version ?? 'legacy' },
      form: { status: provStatus('form'), version: row.form_version ?? 'legacy' },
      style: { status: provStatus('style'), version: row.style_version ?? 'legacy' },
    },
  });
  // A review keeps the crop's category on its record, and the issue it stands flagged for.
  if (row.reviewed) record.category = row.category ?? categoryOf(record.label ?? '');
  if (row.reviewed || row.issue !== null) record.issue = record.state !== 'flagged' ? null : recordIssue(row.issue);
  const flag = standingFlag(row);
  if (flag) record.flag = flag;
  if (row.written && row.char) record = writtenRecord(record, row.char, row.head);
  // A redrawn box is the crop's until the next publication cuts it; the image shown is still the old cut.
  if (row.x !== null) Object.assign(record, { box: { x: row.x, y: row.y, w: row.w, h: row.h }, box_pending: true });
  return { ...record, crop_version: cropVersion(record.id, record), crop_editable: Boolean(redrawLimits(record)) };
}

/** The cut a crop's claims name: its `crops.cut`, or the one the next publish gives it while a redrawn box
 *  is pending in `reviews` (an undone redraw clears it there). */
export const effectiveCut = (row: RecordRow) => row.cut + (row.x !== null ? 1 : 0);

// Shared context reach (3× across, 5× along the line; mirrors `src/glyph_atlas/context.py`).
const CONTEXT_REACH = [3, 5] as const;
const IIIF_CONTEXT_EDGE = 900;
const IIIF_INFO_TTL = 86400;
const IIIF_INFO_CAP = 256;
const IIIF_INFO_FAIL_TTL = 30_000;
const iiifInfoCache = new Map<string, Promise<{ width: number; height: number } | null>>();
const iiifInfoFailed = new Map<string, number>();

export function isPublicHttpsService(raw: unknown): raw is string {
  if (typeof raw !== 'string' || !raw.startsWith('https://')) return false;
  try {
    const u = new URL(raw);
    const host = u.hostname.toLowerCase();
    if (!host || host === 'localhost' || host.endsWith('.local') || host.endsWith('.internal')) return false;
    if (/^(\d+\.){3}\d+$/.test(host) || host.includes(':')) return false;
    return true;
  } catch {
    return false;
  }
}

const HOSTED_MEDIA_RE = /^\/atlas\/media\/[a-f0-9]{64}\.webp$/;
const FULL_PAGE_EDGE = 3000;

/** A crop's box in page pixels, which are the IIIF image service's pixels. A redrawn box replaces
 *  the cut's; a record that lacks one falls back to its source-pixel box through `source_scale`. */
function iiifBox(record: Json): Box | null {
  if (validBox(record?.box)) return record.box;
  if (!validBox(record?.crop_box)) return null;
  const s = record?.source_scale ?? [1, 1];
  if (!Array.isArray(s) || !(s[0] > 0) || !(s[1] > 0)) return null;
  return { x: record.crop_box.x / s[0], y: record.crop_box.y / s[1],
    w: record.crop_box.w / s[0], h: record.crop_box.h / s[1] };
}

/** The holder's direct IIIF Image API region URL for a crop, or null when its page has no public
 *  IIIF image service. A page's box is in page pixels, which differ from the service's native pixels
 *  when the page names a scaled image request, so the service's own dimensions scale it. The size is
 *  the region's own width, valid in Image API 2 and 3 alike. */
export async function iiifRegionFor(record: Json, page: Json | null): Promise<string | null> {
  const src = record?.source;
  const srcService = typeof src === 'object' && src ? src.image_service : null;
  const service = isPublicHttpsService(srcService) ? srcService : isPublicHttpsService(page?.service) ? page.service : null;
  if (!service) return null;
  const box = iiifBox(record);
  if (!box) return null;
  const pageW = Number(page?.width), pageH = Number(page?.height);
  const native = pageW > 0 || pageH > 0 ? await fetchIiifSize(service) : null;
  const scale = native
    ? (pageW > 0 ? native.width / pageW : native.height / pageH)
    : 1;
  const [x, y, w, h] = [box.x, box.y, box.w, box.h].map(value => Math.round(value * scale));
  if (![x, y, w, h].every(Number.isFinite) || x < 0 || y < 0 || w <= 0 || h <= 0) return null;
  const base = service.replace(/\/+$/, '');
  return `${base}/${x},${y},${w},${h}/${w},/0/default.jpg`;
}

/** Full-page photograph URL and source-pixel bounds for free panning in the crop viewer.
 *  Prefers the page bundle's hosted `page.photo`, falling back to its IIIF `service`. */
export function fullPageFor(
  record: Json,
  page: Json | null,
): { page_image: string; page_box: { x: number; y: number; w: number; h: number } } | null {
  if (record?.context === false || record?.proxyable === false || !record?.crop_box) return null;
  const pageW = Number(page?.width), pageH = Number(page?.height);
  if (!(pageW > 0) || !(pageH > 0)) return null;
  const s = record?.source_scale ?? [1, 1];
  if (!Array.isArray(s) || !(s[0] > 0) || !(s[1] > 0)) return null;
  const w = Math.round(pageW * s[0]), h = Math.round(pageH * s[1]);
  if (!(w > 0) || !(h > 0)) return null;
  const photo = page?.photo;
  if (typeof photo === 'string' && HOSTED_MEDIA_RE.test(photo)) {
    return { page_image: photo, page_box: { x: 0, y: 0, w, h } };
  }
  const srcService = record?.source?.image_service;
  const service = isPublicHttpsService(srcService) ? srcService : isPublicHttpsService(page?.service) ? page.service : null;
  if (!service) return null;
  const base = service.replace(/\/+$/, '');
  const side = Math.min(FULL_PAGE_EDGE, Math.max(pageW, pageH));
  const page_image = `${base}/full/${pageW >= pageH ? `${side},` : `,${side}`}/0/default.jpg`;
  return { page_image, page_box: { x: 0, y: 0, w, h } };
}

type Box = { x: number; y: number; w: number; h: number };
export const validBox = (b: unknown): b is Box =>
  Boolean(b && typeof b === 'object' && Number.isFinite((b as Box).x) && Number.isFinite((b as Box).y) && (b as Box).w > 0 && (b as Box).h > 0);
const boxInside = (inner: Box, outer: Box) =>
  inner.x >= outer.x && inner.y >= outer.y && inner.x + inner.w <= outer.x + outer.w && inner.y + inner.h <= outer.y + outer.h;

/** Minimal source-image bounds needed for thumbnails to render a pending redrawn box before re-cut. */
export function pendingPreviewFromBundle(
  record: Json | null | undefined,
  page: Json | null | undefined,
  box: Box | null | undefined,
): Record<string, unknown> {
  if (!record || !validBox(box) || record.context === false || record.proxyable === false) return {};
  const s = Array.isArray(record.source_scale) && record.source_scale[0] > 0 && record.source_scale[1] > 0 ? record.source_scale : null;
  const [sx, sy] = s ?? [1, 1];
  const target: Box = { x: box.x * sx, y: box.y * sy, w: box.w * sx, h: box.h * sy };
  // The box of the published image goes with the preview, so a page can tell a redraw onto something else.
  const drawn = { ...(s && (s[0] !== 1 || s[1] !== 1) ? { source_scale: s } : {}), ...(validBox(record.crop_box) ? { crop_box: record.crop_box } : {}) };

  if (typeof record.context_image === 'string' && record.context_image && validBox(record.context_box) && boxInside(target, record.context_box)) {
    return { context_image: record.context_image, context_box: record.context_box, ...drawn };
  }
  const full = fullPageFor(record, page ?? null);
  if (full && boxInside(target, full.page_box)) {
    return { page_image: full.page_image, page_box: full.page_box, ...drawn };
  }
  const pageW = Number(page?.width), pageH = Number(page?.height);
  if (record.origin !== 'corpus' && record.full_page_available !== false && typeof record.image_sha256 === 'string' && record.image_sha256 && pageW > 0 && pageH > 0) {
    const pageBox: Box = { x: 0, y: 0, w: Math.round(pageW * sx), h: Math.round(pageH * sy) };
    if (boxInside(target, pageBox)) {
      return { page_image: '/images/' + record.image_sha256, page_box: pageBox, ...drawn };
    }
  }
  return {};
}

/** Derive a full-page context viewport (`page_photo`) when a crop was exported without a packed
 *  `context_image`/`context_box` and its page bundle holds a hosted `page.photo`. */
export function pagePhotoContextFor(
  record: Json,
  page: Json | null,
): { context: true; context_box: { x: number; y: number; w: number; h: number }; context_image: string; context_basis: 'page_photo' } | null {
  if (record?.context === false || record?.proxyable === false) return null;
  if (record?.context_image && record?.context_box) return null;
  const photo = page?.photo;
  if (typeof photo !== 'string' || !HOSTED_MEDIA_RE.test(photo)) return null;
  const pageW = Number(page?.width), pageH = Number(page?.height);
  if (!(pageW > 0) || !(pageH > 0)) return null;
  const box = record?.crop_box;
  if (!box || !Number.isFinite(box.x) || !Number.isFinite(box.y) || !(box.w > 0) || !(box.h > 0)) return null;
  const s = record?.source_scale ?? [1, 1];
  if (!Array.isArray(s) || !(s[0] > 0) || !(s[1] > 0)) return null;
  const w = Math.round(pageW * s[0]), h = Math.round(pageH * s[1]);
  if (!(w > 0) || !(h > 0)) return null;
  return { context: true, context_box: { x: 0, y: 0, w, h }, context_image: photo, context_basis: 'page_photo' };
}

/** Derive a clamped IIIF context viewport (`derived_viewport`) when a proxyable IIIF crop was
 *  exported without a packed `context_image`/`context_box` (e.g. `honkoku-lines` with remote-only
 *  pages or an opted-out book with an IIIF service). */
export function iiifContextFor(
  record: Json,
  pageSize: { width: number; height: number } | null,
  fallbackService?: string | null,
): { context: true; context_box: { x: number; y: number; w: number; h: number }; context_image: string; context_basis: 'derived_viewport' } | null {
  if (record?.context === false || record?.proxyable === false) return null;
  if (record?.context_image && record?.context_box) return null;
  const service = record?.source?.image_service ?? fallbackService ?? null;
  const box = record?.crop_box;
  const s = record?.source_scale ?? [1, 1];
  if (!Array.isArray(s) || s[0] !== 1 || s[1] !== 1) return null;
  if (!isPublicHttpsService(service) || !box || !pageSize) return null;
  const { width: pageW, height: pageH } = pageSize;
  if (!(pageW > 0) || !(pageH > 0)) return null;
  if (!Number.isFinite(box.x) || !Number.isFinite(box.y) || !(box.w > 0) || !(box.h > 0)) return null;
  const size = Math.max(box.w, box.h);
  const x0 = Math.max(0, Math.trunc(box.x - size * CONTEXT_REACH[0]));
  const y0 = Math.max(0, Math.trunc(box.y - size * CONTEXT_REACH[1]));
  const x1 = Math.min(pageW, Math.trunc(box.x + box.w + size * CONTEXT_REACH[0]));
  const y1 = Math.min(pageH, Math.trunc(box.y + box.h + size * CONTEXT_REACH[1]));
  if (x1 <= x0 || y1 <= y0) return null;
  if (x0 === box.x && y0 === box.y && x1 === box.x + box.w && y1 === box.y + box.h) return null;
  const context_box = { x: x0, y: y0, w: x1 - x0, h: y1 - y0 };
  const base = service.replace(/\/+$/, '');
  const context_image = `${base}/${context_box.x},${context_box.y},${context_box.w},${context_box.h}/${IIIF_CONTEXT_EDGE},/0/default.jpg`;
  return { context: true, context_box, context_image, context_basis: 'derived_viewport' };
}

async function fetchIiifSize(service: string): Promise<{ width: number; height: number } | null> {
  const base = service.replace(/\/+$/, '');
  const hit = iiifInfoCache.get(base);
  if (hit) return hit;
  const failed = iiifInfoFailed.get(base);
  if (failed && failed > Date.now()) return null;
  if (failed) iiifInfoFailed.delete(base);
  const pending = (async () => {
    const cacheReq = new Request(`https://glyphatlas.org/_iiif_info/${encodeURIComponent(base)}`);
    const cache = typeof caches !== 'undefined' ? (caches as any).default : null;
    if (cache) {
      const cached = await cache.match(cacheReq).catch(() => null);
      if (cached) {
        const body = await cached.json().catch(() => null) as { width?: number; height?: number } | null;
        if (body && body.width! > 0 && body.height! > 0) return { width: body.width!, height: body.height! };
      }
    }
    try {
      const res = await fetch(`${base}/info.json`, { signal: AbortSignal.timeout(1500) });
      if (!res.ok) return null;
      const info = await res.json() as { width?: number; height?: number };
      const width = Number(info?.width), height = Number(info?.height);
      if (!(width > 0) || !(height > 0)) return null;
      const dims = { width, height };
      if (cache) {
        await cache.put(cacheReq, new Response(JSON.stringify(dims), {
          headers: { 'content-type': 'application/json', 'cache-control': `public, max-age=${IIIF_INFO_TTL}` },
        })).catch(() => {});
      }
      return dims;
    } catch {
      return null;
    }
  })();
  pending.then(dims => {
    if (!dims) {
      if (iiifInfoCache.get(base) === pending) iiifInfoCache.delete(base);
      if (iiifInfoFailed.size >= IIIF_INFO_CAP) iiifInfoFailed.delete(iiifInfoFailed.keys().next().value!);
      iiifInfoFailed.set(base, Date.now() + IIIF_INFO_FAIL_TTL);
    }
  });
  if (iiifInfoCache.size >= IIIF_INFO_CAP) iiifInfoCache.delete(iiifInfoCache.keys().next().value!);
  iiifInfoCache.set(base, pending);
  return pending;
}

/** Corpus records can point at a photograph held by a collected page in the same book. */
export async function collectedScan(env: Env, record: Json) {
  const key = record?.source?.page_id, document = record?.source?.document_id;
  if (!document || !key || typeof key !== 'string' || key.startsWith('corpus:')) return null;
  try {
    const scan = await env.ATLAS.prepare('SELECT id,rev FROM pages WHERE key=?').bind(key).first<{ id: number; rev: number }>();
    const page = scan ? (await bundle(env, scan.id, scan.rev))?.page : null;
    return page?.document === document && page.id === key ? page : null;
  } catch (error) {
    console.warn('Could not read the optional scan for a corpus crop', key, error);
    return null;
  }
}

async function resolveIiifPageSize(env: Env, row: RecordRow, record: Json, page: Json | null): Promise<{ width: number; height: number } | null> {
  if (page && page.width > 0 && page.height > 0) return { width: page.width, height: page.height };
  const sourcePageId = record?.source?.page_id;
  if (typeof sourcePageId === 'string' && sourcePageId && sourcePageId !== row.page_key) {
    const sibling = await env.ATLAS.prepare('SELECT id, rev FROM pages WHERE key = ?1').bind(sourcePageId).first<{ id: number; rev: number }>();
    if (sibling) {
      const sibBundle = await bundle(env, sibling.id, sibling.rev);
      const sp = sibBundle?.page;
      if (sp && sp.width > 0 && sp.height > 0) return { width: sp.width, height: sp.height };
    }
  }
  const service = record?.source?.image_service;
  return isPublicHttpsService(service) ? fetchIiifSize(service) : null;
}

/** Derive missing `context_image`/`context_box` from a hosted `page.photo` or IIIF `service`.
 *  Shared by inspector hydration and review box-redraw validation. */
export async function resolveDerivedContext(
  env: Env,
  record: Json,
  page: Json | null,
  pageKey?: string | null,
): Promise<{ context: true; context_box: { x: number; y: number; w: number; h: number }; context_image: string; context_basis: 'page_photo' | 'derived_viewport' } | null> {
  if (record?.context === false || record?.proxyable === false) return null;
  if ((record?.context_image && record?.context_box) || !record?.crop_box) return null;
  if (!page && !record.source?.image_service) page = await collectedScan(env, record);
  const derivedPage = pagePhotoContextFor(record, page);
  if (derivedPage) return derivedPage;
  const srcService = record.source?.image_service;
  const service = isPublicHttpsService(srcService) ? srcService : isPublicHttpsService(page?.service) ? page.service : null;
  if (!service) return null;
  const dims = await resolveIiifPageSize(env, { page_key: pageKey ?? '' } as RecordRow, record, page);
  return iiifContextFor(record, dims, service);
}

export type FoundCrop = { row: RecordRow; entry: Entry; base: Json; record: Json };
/** Hydrate a crop's bundle entry and record from an already-read `RecordRow`. */
export async function hydrateCrop(env: Env, row: RecordRow): Promise<FoundCrop | null> {
  const b = await bundle(env, pageOf(row.id), row.rev);
  const entry = b?.bySlot.get(slotOf(row.id));
  if (!entry || entry.retired) return null;
  let base: Json | undefined = entry;
  if (entry.record_place) {
    const pointer = { object: entry.record_place[0], offset: entry.record_place[1], size: entry.record_place[2] };
    base = (await readRecords(env, [pointer])).get(recordKey(pointer));
  }
  if (!base) return null;
  let record = cropRecord(row, base, entry.id);
  let effectivePage: Json | null = b?.page ?? null;
  if (!effectivePage && row.kind === 1) {
    const sourcePageId = record.source?.page_id;
    if (typeof sourcePageId === 'string' && sourcePageId && !sourcePageId.startsWith('corpus:')) {
      try {
        effectivePage = (await corpusPageByKey(env, sourcePageId))?.page ?? null;
      } catch (error) {
        console.warn('Could not read corpus-pages entry for crop', sourcePageId, error);
      }
      if (!effectivePage) effectivePage = await collectedScan(env, record);
      if (effectivePage) {
        record = {
          ...record,
          page_id: sourcePageId,
          ...(record.page_number == null && effectivePage.page_number != null ? { page_number: effectivePage.page_number } : {}),
        };
      }
    }
  }
  const derived = await resolveDerivedContext(env, record, effectivePage, row.page_key);
  if (derived) {
    record = { ...record, ...derived };
    record.crop_editable = Boolean(redrawLimits(record));
  }
  const fullPage = fullPageFor(record, effectivePage);
  if (fullPage) {
    record = { ...record, ...fullPage };
  }
  const region = await iiifRegionFor(record, effectivePage);
  if (region) record = { ...record, iiif_region_url: region };
  return { row, entry, base, record: row.written && row.char ? record : (await underHeads(env, [{ record, char: row.char, head: row.head }]))[0] };
}

/** A crop's row, bundle entry and record, or null for an id with no collected crop or corpus glyph, or one
 *  whose published record is missing. A storage error fails the call. */
export async function foundCrop(env: Env, id: number): Promise<FoundCrop | null> {
  const row = await env.ATLAS.prepare(recordQuery()).bind(id).first<RecordRow>();
  return row ? hydrateCrop(env, row) : null;
}

/** A crop's current evidence version as its record shows it, with its effective cut (`effectiveCut`), its kind and the source id its
 *  claims' `subject` names; null for no crop or one with no image. */
export async function cropVersionNow(env: Env, crop: number): Promise<{ cut: number; version: string; text: string; kind: number } | null> {
  const found = await foundCrop(env, crop);
  const version = found?.record.crop_version;
  return found && version ? { cut: effectiveCut(found.row), version, text: found.entry.id, kind: found.row.kind } : null;
}

/** Every evidence version of a crop, oldest first: its earlier cuts (the bundle entry's `cuts`), the other
 *  encodings of its published cut (`encodings`), that cut itself while a redrawn box is pending, then the
 *  version it has now. Each is named as `cropVersion` names it, by public id; `source` names it by the crop's
 *  id before the cutover. `at` is when the version was recorded: the old site's record or a publish's
 *  (`cut_at`), or the review that redrew the box. */
export function cropVersions(found: FoundCrop): { id: string; cut: number; pixels: string | null; box: string; image: string | null; at: string | null; source: string }[] {
  const { row, entry, base, record } = found, name = publicId(row.id);
  const pixelsOf = (v: Json) => v.pixels ?? v.image_sha256 ?? v.source_revision ?? null;
  const listed: { cut: number; pixels: string | null; box: Json; image: string | null; at: string | null }[] =
    [...(entry.cuts ?? []) as Json[]].sort((a, b) => a.cut - b.cut)
      .map(cut => ({ cut: cut.cut as number, pixels: pixelsOf(cut), box: cut.box, image: cut.image ?? null, at: cut.at ?? null }));
  for (const encoding of (entry.encodings ?? []) as Json[])
    listed.push({ cut: row.cut, pixels: encoding.pixels, box: base.box, image: encoding.image ?? base.image ?? null, at: encoding.at ?? null });
  const published = { cut: row.cut, pixels: pixelsOf(base), box: base.box, image: base.image ?? null, at: entry.cut_at ?? null };
  if (row.x === null) listed.push(published);
  else listed.push(published, { cut: effectiveCut(row), pixels: published.pixels, box: record.box, image: record.image ?? null,
    at: row.redrawn_at === null ? null : new Date(row.redrawn_at).toISOString() });
  return listed.flatMap(v => {
    const id = cropVersion(name, { image_sha256: v.pixels, box: v.box });
    return id ? [{ id, cut: v.cut, pixels: v.pixels, box: v.box ? ['x', 'y', 'w', 'h'].map(k => v.box[k]).join(',') : '', image: v.image, at: v.at,
      source: cropVersion(entry.id, { image_sha256: v.pixels, box: v.box })! }] : [];
  });
}
