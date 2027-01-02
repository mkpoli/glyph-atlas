import { DAMAGE_COLUMNS, DAMAGE_JOIN, damageFields, type DamageRow } from '../cropDamage';
// A crop's pages on glyph-atlas-v3: its record for the inspector with its form, word and book dates, its
// evidence versions, its citation, its neighbours on its line, its model votes, its image, and the source
// page it sits on. Crops are named by public id; an old text id or a retired crop's id redirects
// (`atlas3Crops.ts`).
import { bundle, cropOf, PAGE, publicId, pageOf, slotOf } from '../atlas3';
import { cropParam, movedPathResponse } from '../atlas3Crops';
import { catalogueKey, catalogueStamps, catalogueVersion, type CatalogueStamps } from '../atlas3Stamps';
import { cropVotes, restoreVotes } from '../atlas3Votes';
import { Problem } from '../busy';
import { corpusPageByKey, currentMixedCuts, mixedPages } from '../corpusPages';
import { applyPageOrder, getPageOrder, listPageCrops } from './pageCrops';
import { bibtex, citedVersion, cropEntry, csl, FORMATS, hayagriva, type Day, type Format } from '../citation';
import { axisOf } from '../dating';
import { honkokuPage } from '../honkoku';
import { ALL_PANEL_PREDICATES, cropFormsFromSlots, cropGraphemesFromSlots, cropSlotsQuery, cropStructuresFromSlots, cropWordsFromSlots, parseSlotRows } from '../cropPanels';
import { CROP_CHANGES_LIMIT, cropAssertionsQuery, cropChangesFromRows, cropEventsQuery } from '../cropChanges';
import { cropReadingsFromSlots, READING_PREDICATES } from '../cropReadings';
import { shadowRuns } from '../runPack';
import { lineRubies } from '../lineRubies';
import { keyHeads, RUN_MAX } from '../ledger';
import { MARKS, codePoints, cropVersion, cropVersions, foundCrop, hydrateCrop, pendingPreviewFromBundle, recordIssue, recordQuery, recordState, type FoundCrop, type RecordRow } from '../cropRecords';
import { readRecords, recordKey, type RecordPointer } from '../records';

type Json = Record<string, any>;
const json = (value: unknown, status = 200, headers: HeadersInit = {}) => Response.json(value, {
  status, headers: { 'cache-control': 'no-store', 'x-content-type-options': 'nosniff', ...headers },
});
const OPEN = { 'access-control-allow-origin': '*' };
const ABSENT = 'This character is not in the published collection.';

// A route's crop: the live crop it names, a redirect for an old or retired id, or a 404.
async function named(env: Env, ctx: ExecutionContext, url: URL, raw: string): Promise<FoundCrop | Response> {
  const param = await cropParam(env, raw, ctx);
  if (param && 'moved' in param) return movedPathResponse(url, raw, param.moved);
  const found = param && 'id' in param ? await foundCrop(env, param.id) : null;
  if (!found) throw new Problem(404, ABSENT);
  return found;
}

/** A book's dates on both axes with the claims they were resolved from, for the inspector. */
export const bookDatesQuery = () => `SELECT d.axis,d.kind,d.start,d.end,d.precision,d.qualifier,d.uncertain,d.text,d.label,d.status,d.calendar,
  d.conversion,d.source FROM books b JOIN book_dates d ON d.book=b.id WHERE b.key=?`;
// A book's date claims that stand: every `date_*` assertion its source has not retracted.
export const dateClaimsQuery = () => `SELECT a.id,a.predicate,a.value,a.tier,e.ref AS source,e.locator
  FROM assertions a LEFT JOIN assertion_evidence e ON e.assertion=a.id AND e.kind='source'
  WHERE a.subject=? AND substr(a.predicate,1,5)='date_'
    AND NOT EXISTS (SELECT 1 FROM assertion_actions x WHERE x.assertion=a.id AND x.action='retract')
  ORDER BY a.predicate,a.id`;
const parsed = (value: string | null) => { if (!value) return null; try { return JSON.parse(value) } catch { return null } };
function buildBookDates(axesRows: Json[], claimRows: Json[]): Json {
  const dating = Object.fromEntries(axesRows.map(row => [row.axis, axisOf(row)]));
  const dates = claimRows.map(row => {
    const value = parsed(row.value) ?? {};
    return { id: row.id, kind: String(row.predicate).slice(5), of: value.of, text: value.text, start: value.start, end: value.end,
      precision: value.precision, qualifier: value.qualifier ?? null, uncertain: Boolean(value.uncertain), day: value.day ?? null,
      calendar: value.calendar, hutime: value.conversion?.query ?? null, note: value.note ?? null, tier: row.tier,
      source: row.source, locator: row.locator };
  });
  return { dating, ...(dates.length ? { dates } : {}) };
}
const BOOK_DATES_HELD = 64;
const bookDatesByDb = new WeakMap<D1Database, Map<string, Json>>();
export async function bookDates(env: Env, document: string | null, stamps?: CatalogueStamps | null): Promise<Json> {
  if (!document) return { dating: {} };
  const cacheKey = stamps ? `${stamps.import ?? 0}:${stamps.ledger ?? 0}:${document}` : null;
  let cache = cacheKey ? bookDatesByDb.get(env.ATLAS) : undefined;
  if (cacheKey) {
    const hit = cache?.get(cacheKey);
    if (hit) { cache!.delete(cacheKey); cache!.set(cacheKey, hit); return hit; }
  }
  const [axes, claims] = await env.ATLAS.batch([env.ATLAS.prepare(bookDatesQuery()).bind(document), env.ATLAS.prepare(dateClaimsQuery()).bind(document)]);
  const value = buildBookDates(axes.results as Json[], claims.results as Json[]);
  if (cacheKey) {
    if (!cache) bookDatesByDb.set(env.ATLAS, cache = new Map());
    cache.set(cacheKey, value);
    while (cache.size > BOOK_DATES_HELD) cache.delete(cache.keys().next().value!);
  }
  return value;
}

// The book a record is dated by: a collected crop's book, a corpus glyph's source document.
const documentFor = ({ row, record }: FoundCrop): string | null => row.kind === 1 ? record.source?.document_id ?? null : row.document;

// The statuses of a grapheme slot that file its crop, as the galleries read them (`FILES`, atlas3Gallery.ts).
const FILING = new Set(['asserted', 'accepted', 'adjudicated']);
const READING_SET = new Set<string>(READING_PREDICATES);
const STYLE_CHOICES_QUERY = `SELECT key FROM codes WHERE field='style' AND key<>'unassessed' ORDER BY key`;
const CONTEXT_REACH = 4;
export const prevCropsQuery = (reach = CONTEXT_REACH) => `SELECT c.id,c.revision,g.text AS label,r.x,r.y,r.w,r.h FROM crops c LEFT JOIN graphemes g ON g.id=c.char LEFT JOIN reviews r ON r.crop=c.id WHERE c.id<?1 AND c.id>=?2 AND c.kind<2 ORDER BY c.id DESC LIMIT ${reach}`;
export const nextCropsQuery = (reach = CONTEXT_REACH) => `SELECT c.id,c.revision,g.text AS label,r.x,r.y,r.w,r.h FROM crops c LEFT JOIN graphemes g ON g.id=c.char LEFT JOIN reviews r ON r.crop=c.id WHERE c.id>?1 AND c.id<?2 AND c.kind<2 ORDER BY c.id ASC LIMIT ${reach}`;
type ContextRow = { id: number; revision?: number | null; label: string | null; x?: number | null; y?: number | null; w?: number | null; h?: number | null };
type ContextCrop = { id: string; label: string | null; image: string | null; tone: string | null; image_size: [number, number] | null; [key: string]: unknown };
type ContextCrops = { previous: ContextCrop[]; next: ContextCrop[] };
const placePointer = (place: unknown): RecordPointer | null =>
  Array.isArray(place) && place.length === 3 ? { object: place[0], offset: place[1], size: place[2] } : null;
async function buildContextCrops(
  env: Env,
  found: FoundCrop,
  prev: ContextRow[],
  next: ContextRow[],
  pageBundle: { page?: Json | null; bySlot: Map<number, Json> } | null,
  ctx?: ExecutionContext,
): Promise<ContextCrops | null> {
  const pointers: RecordPointer[] = [];
  for (const row of [...prev, ...next]) {
    const entry = pageBundle?.bySlot.get(slotOf(row.id));
    if (entry?.retired) continue;
    const pointer = placePointer(entry?.record_place);
    if (pointer) pointers.push(pointer);
  }
  const records = pointers.length ? await readRecords(env, pointers, ctx) : null;
  const sourcePageId = found.row.kind === 1 ? (found.record?.source?.page_id ?? null) : null;
  const toItem = (row: ContextRow): ContextCrop | null => {
    const entry = pageBundle?.bySlot.get(slotOf(row.id));
    if (entry?.retired) return null;
    const pointer = placePointer(entry?.record_place);
    const rec = pointer ? records?.get(recordKey(pointer)) ?? null : null;
    if (sourcePageId !== null && rec?.source?.page_id !== sourcePageId) return null;
    const base = rec ?? entry;
    const pendingBox = row.x != null && row.y != null && row.w != null && row.h != null
      ? { x: row.x, y: row.y, w: row.w, h: row.h } : null;
    const baseWithPage = pendingBox && !pageBundle?.page && found.record?.page_image && found.record?.page_box
      && (sourcePageId !== null ? rec?.source?.page_id === sourcePageId : true)
      ? { ...base, page_image: found.record.page_image, page_box: found.record.page_box }
      : base;
    let preview = pendingBox ? pendingPreviewFromBundle(baseWithPage, pageBundle?.page ?? null, pendingBox) : {};
    if (pendingBox && !Object.keys(preview).length && baseWithPage?.page_image && baseWithPage?.page_box) {
      preview = { page_image: baseWithPage.page_image, page_box: baseWithPage.page_box, ...(baseWithPage.source_scale ? { source_scale: baseWithPage.source_scale } : {}) };
    }
    const effectiveBox = pendingBox ?? base?.box ?? null;
    return {
      id: publicId(row.id),
      ...(row.revision != null ? { revision: row.revision } : {}),
      label: row.label ?? base?.written_character ?? base?.label ?? null,
      image: base?.image ?? null,
      tone: base?.tone ?? null,
      image_size: base?.image_size ?? null,
      ...(effectiveBox ? { box: effectiveBox } : {}),
      ...(pendingBox ? { box_pending: true, ...preview } : {}),
    };
  };
  const previous = [...prev].reverse().map(toItem).filter((item): item is ContextCrop => item !== null);
  const following = next.map(toItem).filter((item): item is ContextCrop => item !== null);
  return previous.length || following.length ? { previous, next: following } : null;
}
type Prefetched = { slots: Json[]; styles: string[]; events?: Json[]; assertions?: Json[]; prevRows?: ContextRow[]; nextRows?: ContextRow[]; dates?: { document: string | null; value: Json } };
/** A crop's record for its inspector, with its grapheme, form, structure, reading, word, book's dates and the claims they
 *  rest on. A grapheme claim that holds names the grapheme the crop is filed under, and `own_grapheme` is its character's. */
export async function inspected(env: Env, found: FoundCrop, ctx?: ExecutionContext, prefetched?: Prefetched): Promise<Json> {
  const id = found.row.id, document = documentFor(found);
  // The styles a reviewer may give it: those a publication has numbered (`setStyle`), read as they stand, since a
  // publication may number one after the isolate's code table was read.
  let slots: Json[], styles: string[], events: Json[], assertions: Json[], dates: Json | null = null;
  let prevRows: ContextRow[] = [], nextRows: ContextRow[] = [];
  if (prefetched) {
    slots = prefetched.slots;
    styles = prefetched.styles;
    events = prefetched.events ?? [];
    assertions = prefetched.assertions ?? [];
    prevRows = prefetched.prevRows ?? [];
    nextRows = prefetched.nextRows ?? [];
    if (prefetched.dates && prefetched.dates.document === document) dates = prefetched.dates.value;
  } else {
    const pageStart = pageOf(id) * PAGE, nextPageStart = (pageOf(id) + 1) * PAGE;
    const batch = [
      env.ATLAS.prepare(cropSlotsQuery(ALL_PANEL_PREDICATES.length)).bind(JSON.stringify([id]), ...ALL_PANEL_PREDICATES),
      env.ATLAS.prepare(STYLE_CHOICES_QUERY),
      env.ATLAS.prepare(cropEventsQuery()).bind(id, CROP_CHANGES_LIMIT),
      env.ATLAS.prepare(cropAssertionsQuery()).bind(id, CROP_CHANGES_LIMIT),
      env.ATLAS.prepare(prevCropsQuery()).bind(id, pageStart),
      env.ATLAS.prepare(nextCropsQuery()).bind(id, nextPageStart),
      ...(document ? [env.ATLAS.prepare(bookDatesQuery()).bind(document), env.ATLAS.prepare(dateClaimsQuery()).bind(document)] : []),
    ];
    const [slotRes, styleRes, evRes, asRes, prevRes, nextRes, axesRes, claimRes] = await env.ATLAS.batch(batch);
    slots = parseSlotRows(slotRes.results as Json[]);
    styles = (styleRes.results as { key: string }[]).map(row => row.key);
    events = evRes.results as Json[];
    assertions = asRes.results as Json[];
    prevRows = prevRes.results as ContextRow[];
    nextRows = nextRes.results as ContextRow[];
    dates = document ? buildBookDates(axesRes.results as Json[], claimRes.results as Json[]) : { dating: {} };
  }
  const graphemes = cropGraphemesFromSlots(slots.filter(r => r.predicate === 'has_grapheme'));
  const claim = graphemes.get(id) ?? null, filed = FILING.has(claim?.status) ? claim!.values[0]?.grapheme : null;
  // A claim of a key of its character's own grapheme, made before the two joined, reads it as no other. A record that
  // names no grapheme is of its character's.
  const character = found.record.grapheme ?? codePoints(found.record.written_character ?? found.record.label ?? '');
  const [forms, structures, readings, words, transcribed, resolvedDates, heads, changes, contextCrops] = await Promise.all([
    cropFormsFromSlots(env, slots.filter(r => r.predicate === 'has_form')),
    cropStructuresFromSlots(env, slots.filter(r => r.predicate === 'built_as')),
    cropReadingsFromSlots(env, slots.filter(r => READING_SET.has(r.predicate))),
    cropWordsFromSlots(env, slots.filter(r => r.predicate === 'writes_word')),
    // A pack that cannot be read leaves the crop without its transcription's rubies, and it still opens.
    lineRubies(env, found.record, ctx).catch(() => ({ here: null, elsewhere: [] })),
    dates ? Promise.resolve(dates) : bookDates(env, document),
    filed ? keyHeads(env, [filed, character]) : Promise.resolve(null),
    cropChangesFromRows(env, events as any, assertions as any),
    prevRows.length || nextRows.length
      ? bundle(env, pageOf(id), found.row.rev).then(pageBundle => buildContextCrops(env, found, prevRows, nextRows, pageBundle, ctx))
      : Promise.resolve(null),
  ]);
  const own = heads && (heads.get(filed!) === heads.get(character) ? filed : heads.get(character));
  const record = { ...found.record, ...(filed ? { grapheme: filed, own_grapheme: own } : {}), grapheme_claim: claim, form: forms.get(id) ?? null,
    structure: structures.get(id) ?? null, reading: readings.get(id) ?? null, word: words.get(id) ?? null,
    ...(changes.length ? { changes } : {}),
    ...(contextCrops ? { context_crops: contextCrops } : {}),
    ...(transcribed.here ? { transcribed_ruby: transcribed.here } : {}), ...(transcribed.elsewhere.length ? { ruby_elsewhere: transcribed.elsewhere } : {}), style_choices: styles };
  const honkoku = honkokuPage(record, document);
  return { ...record, ...(honkoku ? { honkoku_url: honkoku } : {}), ...resolvedDates };
}

/** Whether a suggestions request names the pixels the crop holds now: a corpus glyph by its source
 *  revision, a crop by its page hash, and a crop published without a hash by its image. */
export function samePixels(q: URLSearchParams, origin: string, data: Json): boolean {
  if (origin === 'corpus') return q.get('source_revision') === data.source_revision;
  return data.image_sha256 ? q.get('image_sha256') === data.image_sha256 : q.get('image') === data.image;
}
const modelEnginesByDb = new WeakMap<D1Database, Map<number, { name: string }[]>>();
async function modelEngines(env: Env, code: number): Promise<{ name: string }[] | null> {
  let cache = modelEnginesByDb.get(env.ATLAS);
  if (cache?.has(code)) return cache.get(code)!;
  const found = await env.ATLAS.prepare(`SELECT key FROM codes WHERE field='models' AND code=?`).bind(code).first<{ key: string }>();
  const parsed = found ? JSON.parse(found.key) as { name: string }[] : null;
  if (parsed) {
    if (!cache) modelEnginesByDb.set(env.ATLAS, cache = new Map());
    cache.set(code, parsed);
  }
  return parsed;
}
async function suggestions(env: Env, ctx: ExecutionContext, found: FoundCrop, q: URLSearchParams, context: boolean) {
  const { row, record } = found;
  // A client that read the crop before marks moved its revision still holds what is shown (`settled`).
  const revision = Number(q.get('revision') ?? NaN);
  if (!(Number.isSafeInteger(revision) && revision >= row.settled && revision <= row.revision) || !samePixels(q, row.kind === 1 ? 'corpus' : 'local', record)) throw new Problem(409, 'Character changed.');
  // The models read the published image, which a pending redraw has not replaced: its cut is `crops.cut`.
  const votes = await cropVotes(env, row.id, row.cut, ctx);
  const engines = votes?.models == null ? null : await modelEngines(env, votes.models);
  const script = record.script && record.script !== 'unknown' ? record.script : row.category ?? null;
  const restored = restoreVotes(engines, votes, script);
  const edition = restored.edition ? { edition: restored.edition } : {};
  if (!context && q.get('include') === 'context') return { ...restored.visual, context: restored.context, ...edition };
  return context ? restored.context : { ...restored.visual, ...edition };
}

// A citation of a crop at one of its evidence versions (`?v=`, as `versionToken` names it; the current one
// without), as CSL-JSON, BibTeX or Hayagriva (`?format=`). A token issued before the cutover names the
// version by the crop's old text id, and still finds it. It is read again once the catalogue version moves,
// and on each new day (in UTC), the date it was accessed.
const CITE_TTL = 3600;
const CITE_TYPES: Record<Format, string> = { csl: 'application/vnd.citationstyles.csl+json; charset=utf-8',
  bibtex: 'application/x-bibtex; charset=utf-8', hayagriva: 'application/yaml; charset=utf-8' };
async function cite(env: Env, ctx: ExecutionContext, url: URL, raw: string): Promise<Response> {
  let id: string;
  try { id = decodeURIComponent(raw) } catch { throw new Problem(404, 'Nothing is published at this address.') }
  const token = url.searchParams.get('v'), format = (url.searchParams.get('format') ?? 'csl') as Format;
  if (id.length > 512 || (token !== null && !/^[0-9a-z]{6}$/.test(token)) || !FORMATS.includes(format)) throw new Problem(422, 'Invalid citation address.');
  const crop = await named(env, ctx, url, raw);
  if (crop instanceof Response) {
    for (const [key, value] of Object.entries(OPEN)) crop.headers.set(key, value);
    return crop;
  }
  const name = publicId(crop.row.id);
  const now = new Date(), day: Day = [now.getUTCFullYear(), now.getUTCMonth() + 1, now.getUTCDate()];
  const key = new Request(`${url.origin}/atlas/cite/crop/${name}?v=${token ?? ''}&f=${format}&d=${day.join('-')}&c=${encodeURIComponent(await catalogueVersion(env))}&s=2`);
  const cached = await caches.default.match(key);
  if (cached) return new Response(cached.body, { headers: { ...Object.fromEntries(cached.headers), 'cache-control': 'no-cache' } });
  const { record, entry } = crop, document = documentFor(crop);
  const honkoku = honkokuPage(record, document);
  let version: string | null = record.crop_version ?? null;
  if (token !== null) {
    const versions = cropVersions(crop);
    version = citedVersion(name, token, versions.map(v => v.id));
    const old = version ? null : citedVersion(entry.id, token, versions.map(v => v.source));
    if (old) version = versions.find(v => v.source === old)!.id;
    if (!version) throw new Problem(404, 'This crop has no version by that name.');
  }
  const cited = cropEntry({ ...record, ...(honkoku ? { honkoku_url: honkoku } : {}) }, version);
  const body = format === 'bibtex' ? bibtex(cited, url.origin, day) + '\n' : format === 'hayagriva' ? hayagriva(cited, url.origin, day)
    : JSON.stringify([csl(cited, url.origin, day)], null, 2);
  // The edge keeps a copy for the day it is dated; a browser asks again, so a citation is never dated a day late.
  const headers = { 'content-type': CITE_TYPES[format], 'x-content-type-options': 'nosniff', ...OPEN };
  ctx.waitUntil(caches.default.put(key, new Response(body, { headers: { ...headers, 'cache-control': `public, max-age=${CITE_TTL}` } })));
  return new Response(body, { headers: { ...headers, 'cache-control': 'no-cache' } });
}

// Collected crops as a line or a page lists them: each crop's row with the revision the old site gave it
// (`recordQuery`), its page's revision, and the issue it
// stands flagged for, its last event's (`recordQuery`). One primary-key lookup per crop, and for a flagged
// one the last entry of its `events` (crop, revision) range.
export const listedCropsQuery = () => `SELECT c.id,${DAMAGE_COLUMNS},s.key AS state,c.revision-${MARKS('c')} AS revision,g.text AS char,pg.rev,r.x,r.y,r.w,r.h,
  CASE WHEN s.key='flagged' THEN (SELECT i.key FROM events e LEFT JOIN codes i ON i.field='issue' AND i.code=coalesce(e.kept_issue,e.issue)
    WHERE e.crop=c.id ORDER BY e.revision DESC LIMIT 1) END AS issue
  FROM json_each(?1) j JOIN crops c ON c.id=j.value AND c.kind=0 JOIN pages pg ON pg.id=c.id>>24
  LEFT JOIN codes s ON s.field='state' AND s.code=c.state LEFT JOIN graphemes g ON g.id=c.char LEFT JOIN reviews r ON r.crop=c.id
  ${DAMAGE_JOIN}`;
type Listed = DamageRow & { id: number; state: string | null; revision: number; char: string | null; rev: number; x: number | null; y: number | null;
  w: number | null; h: number | null; issue: string | null };
/** Each listed crop with its bundle entry and page metadata, by id; a crop not collected or not in its bundle is absent. */
async function listedCrops(env: Env, ids: number[]): Promise<Map<number, { row: Listed; entry: Json; page?: Json | null }>> {
  if (!ids.length) return new Map();
  const rows = (await env.ATLAS.prepare(listedCropsQuery()).bind(JSON.stringify(ids)).all<Listed>()).results;
  const pages = new Map(rows.map(row => [pageOf(row.id), row.rev]));
  const bundles = new Map(await Promise.all([...pages].map(async ([page, rev]) => [page, await bundle(env, page, rev)] as const)));
  return new Map(rows.flatMap(row => {
    const b = bundles.get(pageOf(row.id));
    const entry = b?.bySlot.get(slotOf(row.id));
    return entry && !entry.retired ? [[row.id, { row, entry, page: b?.page ?? null }] as const] : [];
  }));
}
export const listedCorpusCropsQuery = () => `SELECT c.id,c.book,c.kind,c.cut,${DAMAGE_COLUMNS},s.key AS state,c.revision-${MARKS('c')} AS revision,g.text AS char,pg.rev,r.x,r.y,r.w,r.h,
  CASE WHEN s.key='flagged' THEN (SELECT i.key FROM events e LEFT JOIN codes i ON i.field='issue' AND i.code=coalesce(e.kept_issue,e.issue)
    WHERE e.crop=c.id ORDER BY e.revision DESC LIMIT 1) END AS issue
  FROM json_each(?1) j JOIN crops c ON c.id=j.value AND c.kind<2 JOIN pages pg ON pg.id=c.id>>24
  LEFT JOIN codes s ON s.field='state' AND s.code=c.state LEFT JOIN graphemes g ON g.id=c.char LEFT JOIN reviews r ON r.crop=c.id
  ${DAMAGE_JOIN}`;
type CorpusRow = Listed & { book: number; kind: number; cut: number };
async function listedCorpusCrops(env: Env, ids: number[]): Promise<Map<number, CorpusRow>> {
  if (!ids.length) return new Map();
  const rows = (await env.ATLAS.prepare(listedCorpusCropsQuery()).bind(JSON.stringify(ids)).all<CorpusRow>()).results;
  return new Map(rows.map(row => [row.id, row]));
}
const boxOf = (row: Listed, entry: Json) => row.x !== null ? { x: row.x, y: row.y, w: row.w, h: row.h } : entry.box ?? null;

// A crop's neighbours on its line, in reading order: the pairs `runs` holds are followed forward by their
// first crop (`run_first`) and backward by their second (`run_second`), at most `reach` steps each way,
// one row a step. The size test is kept off the forward step's index (`+`), or the planner would read every
// pair of the size; the backward step repeats `run_second`'s condition, so its index is used.
const LINE_REACH = 4, LINE_REACH_MAX = RUN_MAX - 1;
export const lineQuery = (reach = LINE_REACH) => `WITH RECURSIVE ahead(id,d) AS (SELECT ?1,0 UNION ALL
    SELECT p.second,a.d+1 FROM ahead a CROSS JOIN runs p ON p.first=a.id AND +p.size=2 WHERE a.d<${reach}),
  behind(id,d) AS (SELECT ?1,0 UNION ALL
    SELECT p.first,b.d-1 FROM behind b CROSS JOIN runs p ON p.second=b.id AND p.size=2 WHERE b.d>-${reach})
  SELECT d,id FROM ahead UNION ALL SELECT d,id FROM behind WHERE d<0`;
// What the inspector's line strip needs of each neighbour: the crop as the review path judges it (revision
// and pixels), the version a claim on it names, its box on the page, the label it carries now, and what is painted in its place until it loads. A crop with no
// neighbours has an empty line.
export function lineItems(steps: { d: number; id: number }[], crops: Map<number, { row: Listed; entry: Json; page?: Json | null }>): Json[] {
  const seen = new Set<number>();
  const items = [...steps].sort((a, b) => a.d - b.d).flatMap(step => {
    const found = crops.get(step.id);
    if (!found || seen.has(step.id)) return [];
    seen.add(step.id);
    const { row, entry, page } = found;
    const box = boxOf(row, entry);
    const pending = row.x !== null && box ? { box_pending: true, ...pendingPreviewFromBundle(entry, page ?? null, box) } : {};
    return [{ id: publicId(row.id), offset: step.d, label: row.char ?? entry.label ?? null, image: entry.image ?? null, revision: row.revision,
      image_sha256: entry.image_sha256 ?? null, crop_version: cropVersion(publicId(row.id), { ...entry, box }), box, ...pending,
      state: recordState(row.state), issue: recordIssue(row.issue), tone: entry.tone ?? null, image_size: entry.image_size ?? null }];
  });
  return items.length > 1 ? items : [];
}
// The edge keeps a copy per catalogue version; a review or an undo makes a new key.
// `LINE_SHAPE` is part of its key: it moves when the answer gains or changes a field.
const LINE_SHAPE = 4;
async function line(env: Env, ctx: ExecutionContext, url: URL, id: number, name: string, reach: number) {
  const key = new Request(`${url.origin}${url.pathname}?r=${reach}&v=${encodeURIComponent(`${LINE_SHAPE}:${await catalogueVersion(env)}`)}`);
  const cached = await caches.default.match(key);
  if (cached) return await cached.json() as Json;
  const steps = (await env.ATLAS_RUNS.prepare(lineQuery(reach)).bind(id).all<{ d: number; id: number }>()).results;
  shadowRuns(env, ctx, 'line', async pack => {
    const expected = [...steps].sort((a, b) => a.d - b.d);
    const actual = await pack.line(id, reach);
    return expected.length === actual.length && expected.every((s, i) => s.d === actual[i].d && s.id === actual[i].id);
  });
  const body = { id: name, reach, items: lineItems(steps, await listedCrops(env, [...new Set(steps.map(s => s.id))])) };
  ctx.waitUntil(caches.default.put(key, Response.json(body, { headers: { 'cache-control': 'public, max-age=60' } })));
  return body;
}

// A page as the page view shows it: its published record with each of its collected crops as the site holds
// it now, label and box, so a review or a redrawn box shows on the page once the catalogue version moves. The
// record names its crops by source id in its order, which its bundle maps to slots; a crop retired or not on
// the page is left out. The photo is a request of the holder's IIIF image service, its longer side at most
// PAGE_IMAGE pixels and named alone (`w,` or `,h`), the one size request a level 1 service must answer, laid over the page pixels the boxes are given in; a page no service serves is shown
// from the site's own copy when its record names one (`photo`, an image of the key map), else as its
// boxes alone. Beside the record's own source fields (its manifest, canvas and the holder's catalogue
// record), a page carries its book's dates and its page on みんなで翻刻. A page is named by its key.
const PAGE_IMAGE = 3000;
// Part of the edge key of a page's answer: moves when the answer gains or changes a field.
const PAGE_SHAPE = 11;
// A hosted photo is named by its path among the site's images and by nothing else.
const hostedPhoto = (photo: unknown) => typeof photo === 'string' && /^\/atlas\/media\/[a-f0-9]{64}\.webp$/.test(photo) ? photo : null;
// A linked holder page image is an HTTPS URL served by the holder, not by this site.
const linkedPageImage = (link: unknown) => typeof link === 'string' && /^https:\/\//i.test(link) ? link : null;
function photoRequest(service: string, width: unknown, height: unknown) {
  const [w, h] = [Number(width), Number(height)];
  // A page whose size is not recorded can only be asked for as a box to fit, which level 2 services answer.
  if (!(w > 0 && h > 0)) return `${service}/full/!${PAGE_IMAGE},${PAGE_IMAGE}/0/default.jpg`;
  const side = Math.min(PAGE_IMAGE, Math.max(w, h));
  return `${service}/full/${w >= h ? `${side},` : `,${side}`}/0/default.jpg`;
}
export function pageView(record: Json, crops: { row: Listed; entry: Json }[]): Json {
  const { crops: _, service, photo, link, page_number, document, title, ...rest } = record;
  const honkoku = honkokuPage({ page_number }, document);
  const imageUrl = hostedPhoto(photo) ?? (service ? photoRequest(service, record.width, record.height) : linkedPageImage(link));
  const pageW = Number(record.width), pageH = Number(record.height);
  const fallbackPageBox = imageUrl && pageW > 0 && pageH > 0 ? { x: 0, y: 0, w: pageW, h: pageH } : null;
  return { ...rest, document_id: document, document_title: title, seq: page_number - 1, service: service ?? null,
    ...(honkoku ? { honkoku_url: honkoku } : {}),
    image_url: imageUrl, drawable: true,
    units: crops
      .filter(({ row }) => !(recordState(row.state) === 'flagged' && (recordIssue(row.issue) === 'blank' || recordIssue(row.issue) === 'removed')))
      .map(({ row, entry }) => {
        const box = boxOf(row, entry);
        let pending: Record<string, unknown> = {};
        if (row.x !== null && box) {
          let preview = pendingPreviewFromBundle(entry, record, box);
          if (!Object.keys(preview).length && fallbackPageBox
            && box.x >= 0 && box.y >= 0 && box.x + box.w <= fallbackPageBox.w && box.y + box.h <= fallbackPageBox.h) {
            preview = { page_image: imageUrl, page_box: fallbackPageBox };
          }
          pending = { box_pending: true, ...preview };
        }
        return { id: publicId(row.id), line_id: entry.line_id ?? null, box, ...pending, character: row.char,
          ...damageFields(row),
          ...(entry.source_damage ? { source_damage: entry.source_damage } : {}),
          ...(entry.role ? { role: entry.role } : {}),
          code_point: null, image: entry.image ?? null, state: recordState(row.state), issue: recordIssue(row.issue), tone: entry.tone ?? null, image_size: entry.image_size ?? null };
      }) };
}
async function mixedCuts(env: Env, ctx: ExecutionContext, document: string, book: number, key: string) {
  const mixed = await mixedPages(env, document, ctx);
  if (!mixed) return { cuts: [], complete: false };
  const entries = mixed.get(key) ?? [];
  const rows = await listedCorpusCrops(env, [...new Set(entries.map(entry => entry.id))]);
  for (const [id, row] of rows) {
    if (row.book !== book || row.kind !== 1) rows.delete(id);
  }
  const { cuts, complete } = await currentMixedCuts(env, entries, rows);
  return { complete, cuts: cuts.map(({ row, entry }) => ({ row, entry: { ...entry, image: hostedPhoto(entry.image) } })) };
}

async function sourcePage(env: Env, ctx: ExecutionContext, url: URL, key: string) {
  const stamps = await catalogueStamps(env);
  const cacheKey = new Request(`${url.origin}${url.pathname}?v=${encodeURIComponent(`${PAGE_SHAPE}:${catalogueKey(stamps)}`)}`);
  const [cached, manual, savedOrder] = await Promise.all([
    caches.default.match(cacheKey),
    listPageCrops(env, key),
    getPageOrder(env, key),
  ]);
  const withOverlays = (base: Json) => {
    const combined = manual.length ? [...(base.units ?? []), ...manual] : (base.units ?? []);
    const units = savedOrder ? applyPageOrder(combined, savedOrder.crop_ids) : combined;
    return {
      ...base,
      units,
      ...(savedOrder ? { ranked_ids: savedOrder.crop_ids } : {}),
      order_custom: Boolean(savedOrder),
      order_revision: savedOrder?.revision ?? 0,
    };
  };
  if (cached) return withOverlays(await cached.json() as Json);
  const page = await env.ATLAS.prepare('SELECT id,rev FROM pages WHERE key=?').bind(key).first<{ id: number; rev: number }>();
  const read = page ? await bundle(env, page.id, page.rev) : null;
  if (page && read?.page) {
    const slots = new Map([...read.bySlot.values()].map(entry => [entry.id, entry.slot]));
    const ids = ((read.page.crops ?? []) as string[]).flatMap(text => slots.has(text) ? [page.id * 2 ** 24 + slots.get(text)!] : []);
    const [crops, extra, dates] = await Promise.all([
      listedCrops(env, ids), mixedCuts(env, ctx, read.page.document, read.book, key),
      bookDates(env, read.page.document ?? null, stamps),
    ]);
    const ordered = ids.flatMap(id => crops.has(id) ? [crops.get(id)!] : []);
    const body = { ...pageView(read.page, [...ordered, ...extra.cuts]), ...dates, ...(extra.cuts.length ? { mixed: true } : {}) };
    if (extra.complete) ctx.waitUntil(caches.default.put(cacheKey, Response.json(body, { headers: { 'cache-control': 'public, max-age=60' } })));
    return withOverlays(body);
  }
  const corpus = await corpusPageByKey(env, key, ctx);
  if (!corpus) throw new Problem(404, 'This page is not in the published collection.');
  const { book, page: cp, previous, next } = corpus;
  const [rows, dates] = await Promise.all([
    listedCorpusCrops(env, cp.units.map(u => u[0])),
    bookDates(env, book.document, stamps),
  ]);
  const record: Json = {
    id: cp.id,
    document: book.document,
    title: book.title,
    page_number: cp.page_number,
    width: cp.width,
    height: cp.height,
    service: cp.service,
    photo: hostedPhoto(cp.photo),
    link: linkedPageImage(cp.link),
    source_url: cp.source_url,
    previous,
    next,
    holder: book.holder ?? null,
    shelfmark: book.shelfmark ?? null,
    production: book.production ?? null,
    attribution: book.attribution ?? null,
    licence: book.licence ?? null,
    rights_url: book.rights_url ?? null,
  };
  const crops = cp.units.flatMap(([id, x, y, w, h, lineId, role, source_damage]) => {
    const row = rows.get(id);
    if (!row) return [];
    const box = x !== null && y !== null && w !== null && h !== null ? { x, y, w, h } : null;
    return [{ row, entry: { line_id: lineId, box, role, source_damage } }];
  });
  const body = { ...pageView(record, crops), ...dates };
  ctx.waitUntil(caches.default.put(cacheKey, Response.json(body, { headers: { 'cache-control': 'public, max-age=60' } })));
  return withOverlays(body);
}

const segment = (raw: string, message: string) => { try { return decodeURIComponent(raw) } catch { throw new Problem(404, message) } };

// Part of the edge key of a crop's record: moves when the answer gains or changes a field.
const CROP_SHAPE = 6;
/** The answer of a crop route, or null for a path that is none of them. */
export async function cropRoute(env: Env, ctx: ExecutionContext, url: URL): Promise<Response | null> {
  const path = url.pathname, q = url.searchParams;
  const sample = path.match(/^\/layers\/visual-groups\/samples\/([^/]+)\/image$/);
  if (sample) {
    const found = await named(env, ctx, url, sample[1]);
    if (found instanceof Response) return found;
    if (!found.record.image) throw new Problem(404, 'Image not found.');
    return Response.redirect(new URL(found.record.image, url).href, 302);
  }
  const neighbours = path.match(/^\/atlas\/characters\/([^/]+)\/line$/);
  if (neighbours) {
    const raw = neighbours[1], text = segment(raw, ABSENT), param = await cropParam(env, raw, ctx);
    if (param && 'moved' in param) return movedPathResponse(url, raw, param.moved);
    const asked = Number(q.get('reach') ?? LINE_REACH), reach = Number.isSafeInteger(asked) && asked >= 1 ? Math.min(asked, LINE_REACH_MAX) : LINE_REACH;
    // An id that names no live crop has an empty line, as one with no neighbours.
    const body = param && 'id' in param ? await line(env, ctx, url, param.id, text, reach) : { id: text, reach, items: [] };
    return json(body, 200, { 'cache-control': 'no-cache' });
  }
  const shown = path.match(/^\/atlas\/pages\/([^/]+)$/);
  if (shown) return json(await sourcePage(env, ctx, url, segment(shown[1], 'This page is not in the published collection.')), 200, { 'cache-control': 'no-cache' });
  const cited = path.match(/^\/atlas\/cite\/crop\/([^/]+)$/);
  if (cited) return await cite(env, ctx, url, cited[1]);
  const versions = path.match(/^\/atlas\/characters\/([^/]+)\/versions$/);
  if (versions) {
    segment(versions[1], ABSENT);
    const found = await named(env, ctx, url, versions[1]);
    if (found instanceof Response) return found;
    const document = found.row.document;
    return json({ id: publicId(found.row.id), current: found.record.crop_version ?? null,
      versions: cropVersions(found).map(({ id, pixels, box, image, at }) => ({ id, pixels, box, document, image, at })) });
  }
  const character = path.match(/^\/atlas\/characters\/([^/]+)(\/suggestions(\/context)?)?$/);
  if (character) {
    const text = segment(character[1], ABSENT);
    const fastId = !text.includes(':') ? cropOf(text) : null;
    const canonical = fastId !== null && publicId(fastId) === text;
    if (canonical && !character[2]) {
      // Cache canonical crop records at the edge per catalogue version when CATALOGUE_LAG > 0
      // (a browser that wrote recently arrives with CATALOGUE_LAG=0 and reads D1 directly).
      const useEdge = Number(env.CATALOGUE_LAG) > 0;
      const stamps = useEdge ? await catalogueStamps(env) : null;
      const cacheKey = useEdge ? new Request(`${url.origin}/atlas/characters/${text}?v=${encodeURIComponent(`${CROP_SHAPE}:${catalogueKey(stamps)}`)}`) : null;
      if (cacheKey) {
        const cached = await caches.default.match(cacheKey);
        if (cached) return json(await cached.json());
      }
      const pageStart = pageOf(fastId) * PAGE, nextPageStart = (pageOf(fastId) + 1) * PAGE;
      const [rowRes, slotsRes, stylesRes, evRes, asRes, prevRes, nextRes] = await env.ATLAS.batch([
        env.ATLAS.prepare(recordQuery()).bind(fastId),
        env.ATLAS.prepare(cropSlotsQuery(ALL_PANEL_PREDICATES.length)).bind(JSON.stringify([fastId]), ...ALL_PANEL_PREDICATES),
        env.ATLAS.prepare(STYLE_CHOICES_QUERY),
        env.ATLAS.prepare(cropEventsQuery()).bind(fastId, CROP_CHANGES_LIMIT),
        env.ATLAS.prepare(cropAssertionsQuery()).bind(fastId, CROP_CHANGES_LIMIT),
        env.ATLAS.prepare(prevCropsQuery()).bind(fastId, pageStart),
        env.ATLAS.prepare(nextCropsQuery()).bind(fastId, nextPageStart),
      ]);
      const row = (rowRes.results as RecordRow[])[0];
      if (row) {
        const slots = parseSlotRows(slotsRes.results as Json[]);
        const styles = (stylesRes.results as { key: string }[]).map(r => r.key);
        const events = evRes.results as Json[];
        const assertions = asRes.results as Json[];
        const prevRows = prevRes.results as ContextRow[];
        const nextRows = nextRes.results as ContextRow[];
        const datesPromise = row.kind === 0 && row.document ? bookDates(env, row.document, stamps) : null;
        const [found, prefetchedDates] = await Promise.all([hydrateCrop(env, row), datesPromise]);
        if (!found) throw new Problem(404, ABSENT);
        const body = await inspected(env, found, ctx, {
          slots, styles, events, assertions, prevRows, nextRows,
          ...(prefetchedDates ? { dates: { document: row.document, value: prefetchedDates } } : {}),
        });
        if (cacheKey) ctx.waitUntil(caches.default.put(cacheKey, Response.json(body, { headers: { 'cache-control': 'public, max-age=60' } })));
        return json(body);
      }
    } else if (canonical && character[2]) {
      const fast = await foundCrop(env, fastId);
      if (fast) return json(await suggestions(env, ctx, fast, q, Boolean(character[3])));
    }
    const found = await named(env, ctx, url, character[1]);
    if (found instanceof Response) return found;
    if (character[2]) return json(await suggestions(env, ctx, found, q, Boolean(character[3])));
    return json(await inspected(env, found, ctx));
  }
  return null;
}
