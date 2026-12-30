import { RELABELLED, WRITTEN, pendingPreviewFromBundle, relabelledRecord, resolveDerivedContext, underHeads, writtenRecord } from './cropRecords';
import { cropForms } from './cropPanels';
import { validBox } from './cropRecords';
// Listing items on the new storage layout: each crop's bundle record under its row's values
// (`cropItems`), with what the site has said of it since. A corpus glyph shows the form the forms tool
// decided for it or its cluster, every crop the form a person named for its cut (`has_form`), and every
// crop its book's dating.
import { bundle, codeNames, cropItems, pageOf, publicId, slotOf, type CropReads } from './atlas3';
import { corpusPageByKey } from './corpusPages';
import { readRecords, recordKey, type RecordPointer } from './records';
import { codePoints } from './atlas3Answers';
import { catalogueStamps, publicationKey } from './atlas3Stamps';
import { axisOf } from './dating';
import { formed, type UnitForm } from './forms';

type Json = any;

// A corpus glyph's forms-tool decision: its `form_glyphs` row (its own glyph decision, or a cluster
// decision of an earlier clustering it carries) when it has one, else its cluster's (`crops.cluster`); a
// cluster issue 'mixed' gives its glyphs no issue. One primary-key read per glyph and per cluster.
export const corpusFormsQuery = () => `SELECT c.id,c.cluster IS NOT NULL AS clustered,g.crop IS NOT NULL AS held,g.decision IS NOT g.carried AS glyph_set,k.key AS cluster,
  k.form AS cluster_form,g.form AS glyph_form,g.issue AS glyph_issue,g.character AS glyph_character,g.written_family AS glyph_family,
  k.issue AS cluster_issue,k.character AS cluster_character,k.written_family AS cluster_family
  FROM json_each(?) j JOIN crops c ON c.id=j.value LEFT JOIN form_glyphs g ON g.crop=c.id
  LEFT JOIN form_clusters k ON k.id=coalesce(c.cluster,g.cluster) WHERE c.cluster IS NOT NULL OR g.crop IS NOT NULL`;
type CorpusForm = { id: number; clustered: number; held: number; glyph_set: number; cluster: string | null; cluster_form: string | null;
  glyph_form: string | null; glyph_issue: string | null; glyph_character: string | null; glyph_family: string | null;
  cluster_issue: string | null; cluster_character: string | null; cluster_family: string | null };
const unitForm = (row: CorpusForm): UnitForm => {
  const held = Boolean(row.held);
  return { id: publicId(row.id), cluster: row.cluster ?? '', clustered: row.clustered, glyph_set: row.glyph_set,
    cluster_form: row.cluster_form, form: held ? row.glyph_form : row.cluster_form,
    issue: held ? row.glyph_issue : row.cluster_issue === 'mixed' ? null : row.cluster_issue,
    issue_character: held ? row.glyph_character : row.cluster_character,
    written_family: held ? row.glyph_family : row.cluster_family };
};

// Each book's dating on both axes, by book key: one unique-key and one primary-key probe per book.
export const datingQuery = () => `SELECT b.key AS document,d.axis,d.kind,d.start,d.end,d.precision,d.qualifier,d.uncertain,
  d.text,d.label,d.status,d.calendar,d.conversion,d.source FROM json_each(?) j JOIN books b ON b.key=j.value
  JOIN book_dates d ON d.book=b.id`;
export const allDatingQuery = () => `SELECT b.key AS document,d.axis,d.kind,d.start,d.end,d.precision,d.qualifier,d.uncertain,
  d.text,d.label,d.status,d.calendar,d.conversion,d.source FROM book_dates d JOIN books b ON b.id=d.book`;
// `book_dates` is read-only between publications/imports (`publicationKey`), so cached reads hold the
// full map in Cloudflare's edge cache (24h) and in isolate memory per `(env.ATLAS, pubKey)` when
// `CATALOGUE_LAG > 0`. Keep only settled values (never cross-request in-flight promises).
let datingSeq = 0;
const datingHeld = new WeakMap<D1Database, { pub: string; map: Map<string, Json>; seq: number }>();
const pickDating = (map: Map<string, Json>, docs: string[]): Map<string, Json> => {
  const out = new Map<string, Json>();
  for (const doc of docs) {
    const hit = map.get(doc);
    if (hit) out.set(doc, hit);
  }
  return out;
};
const groupDating = (rows: Json[]): Map<string, Json> => {
  const map = new Map<string, Json>();
  for (const row of rows) map.set(row.document, { ...map.get(row.document), [row.axis]: axisOf(row) });
  return map;
};
/** Each named book's axes, or none for a book no source dates. */
export async function datingOf(env: Env, documents: (string | null | undefined)[], pubKey?: string): Promise<Map<string, Json>> {
  const wanted = [...new Set(documents.filter((d): d is string => Boolean(d)))];
  if (!wanted.length) return new Map();

  const lag = Number(env.CATALOGUE_LAG);
  const keep = Number.isFinite(lag) && lag > 0;
  const seq = keep ? ++datingSeq : 0;
  let resolvedPub = pubKey;
  if (keep && !resolvedPub) {
    try { resolvedPub = publicationKey(await catalogueStamps(env)); } catch { resolvedPub = undefined; }
  }
  const canCache = keep && Boolean(resolvedPub);
  if (!canCache) {
    const rows = (await env.ATLAS.prepare(datingQuery()).bind(JSON.stringify(wanted)).all<Json>()).results;
    return groupDating(rows);
  }
  const mem = datingHeld.get(env.ATLAS);
  if (mem && mem.pub === resolvedPub) return pickDating(mem.map, wanted);

  const remember = (map: Map<string, Json>) => {
    if (seq > (datingHeld.get(env.ATLAS)?.seq ?? 0)) {
      datingHeld.set(env.ATLAS, { pub: resolvedPub!, map, seq });
    }
    return map;
  };
  const edgeCache = typeof caches !== 'undefined' ? caches.default : null;
  const edge = new Request(`https://glyphatlas.org/_book_dates/${encodeURIComponent(resolvedPub!)}`);
  const kept = edgeCache
    ? await edgeCache.match(edge).then(hit => hit ? hit.json() as Promise<unknown> : null).catch(() => null)
    : null;
  if (Array.isArray(kept) && kept.every(e => Array.isArray(e) && typeof e[0] === 'string' && e[1] !== null && typeof e[1] === 'object' && !Array.isArray(e[1]))) {
    return pickDating(remember(new Map(kept as [string, Json][])), wanted);
  }

  const rows = (await env.ATLAS.prepare(allDatingQuery()).all<Json>()).results;
  const map = remember(groupDating(rows));
  if (edgeCache) {
    await edgeCache.put(edge, Response.json([...map.entries()], { headers: { 'cache-control': 'public, max-age=86400' } })).catch(() => {});
  }
  return pickDating(map, wanted);
}

// What reviews have set on a crop since its cut: a redrawn box (`reviews`), which the crop shows until the
// next publication cuts it, and the issue its last event flagged it with. One primary-key probe and one
// `events` (crop, revision) range per crop.
export const reviewedQuery = () => `SELECT j.value AS crop,r.x,r.y,r.w,r.h,g.text AS char,h.text AS head,${WRITTEN('c.id')} AS written,${RELABELLED('c')} AS relabelled,
  (SELECT coalesce(e.kept_issue,e.issue) FROM events e WHERE e.crop=j.value ORDER BY e.revision DESC LIMIT 1) AS issue
  FROM json_each(?) j JOIN crops c ON c.id=j.value LEFT JOIN reviews r ON r.crop=c.id
  LEFT JOIN graphemes g ON g.id=c.char LEFT JOIN graphemes h ON h.id=g.head`;
type Reviewed = { crop: number; x: number | null; y: number | null; w: number | null; h: number | null; issue: number | null; char: string | null; head: string | null; written: number; relabelled: number };
// A review saved before the issue was renamed names it `reading`; a record calls it `character`.
const issueName = (name: string | undefined) => name === 'reading' ? 'character' : name ?? null;

export const pendingReviewRowsQuery = () => `SELECT r.crop AS id,r.x,r.y,r.w,r.h,pg.rev,pg.key AS page_key
  FROM json_each(?) j JOIN reviews r ON r.crop=j.value AND r.x IS NOT NULL
  JOIN crops c ON c.id=r.crop JOIN pages pg ON pg.id=c.id>>24`;
type PendingRow = { id: number; x: number; y: number; w: number; h: number; rev: number; page_key: string };

async function resolvePendingPreviews(
  env: Env,
  pageRows: PendingRow[],
  { given, ctx }: { given?: Map<number, Json>; ctx?: ExecutionContext } = {},
): Promise<Map<number, Record<string, unknown>>> {
  const previews = new Map<number, Record<string, unknown>>();
  if (!pageRows.length) return previews;
  const pages = new Map(pageRows.map(row => [pageOf(row.id), row.rev]));
  const bundles = new Map(await Promise.all([...pages].map(async ([page, rev]) => [page, await bundle(env, page, rev)] as const)));
  const pointers: RecordPointer[] = [];
  for (const row of pageRows) {
    const entry = bundles.get(pageOf(row.id))?.bySlot.get(slotOf(row.id)) ?? given?.get(row.id);
    if (entry?.record_place) pointers.push({ object: entry.record_place[0], offset: entry.record_place[1], size: entry.record_place[2] });
  }
  const records = pointers.length ? await readRecords(env, pointers, ctx) : null;
  const unresolved: { row: PendingRow; whole: Json; page: Json | null; box: { x: number; y: number; w: number; h: number } }[] = [];
  const siblingKeys = new Set<string>();
  for (const row of pageRows) {
    const b = bundles.get(pageOf(row.id));
    const entry = b?.bySlot.get(slotOf(row.id)) ?? given?.get(row.id);
    if (!entry || entry.retired) continue;
    const whole = entry.record_place
      ? records?.get(recordKey({ object: entry.record_place[0], offset: entry.record_place[1], size: entry.record_place[2] }))
      : entry;
    if (!whole) continue;
    const box = { x: row.x, y: row.y, w: row.w, h: row.h };
    const preview = pendingPreviewFromBundle(whole, b?.page ?? null, box);
    if (Object.keys(preview).length) {
      previews.set(row.id, preview);
    } else {
      unresolved.push({ row, whole, page: b?.page ?? null, box });
      const sourcePageId = whole.source?.page_id;
      if (!b?.page && typeof sourcePageId === 'string' && sourcePageId && sourcePageId !== row.page_key && !sourcePageId.startsWith('corpus:')) {
        siblingKeys.add(sourcePageId);
      }
    }
  }
  const siblingPages = new Map<string, Json | null>();
  if (siblingKeys.size) {
    const sibRows = (await env.ATLAS.prepare(
      `SELECT key,id,rev FROM pages WHERE key IN (SELECT value FROM json_each(?))`,
    ).bind(JSON.stringify([...siblingKeys])).all<{ key: string; id: number; rev: number }>()).results;
    await Promise.all(sibRows.map(async s => {
      siblingPages.set(s.key, (await bundle(env, s.id, s.rev))?.page ?? null);
    }));
    const missingKeys = [...siblingKeys].filter(key => !siblingPages.get(key));
    if (missingKeys.length) {
      await Promise.all(missingKeys.map(async key => {
        const corpus = await corpusPageByKey(env, key, ctx);
        if (corpus?.page) {
          siblingPages.set(key, {
            id: corpus.page.id,
            width: corpus.page.width,
            height: corpus.page.height,
            photo: corpus.page.photo,
            service: corpus.page.service,
          });
        }
      }));
    }
  }
  await Promise.all(unresolved.map(async ({ row, whole, page, box }) => {
    const sourcePageId = typeof whole.source?.page_id === 'string' ? whole.source.page_id : null;
    const sib = !page && sourcePageId ? (siblingPages.get(sourcePageId) ?? null) : null;
    const effectivePage = page ?? sib;
    let preview = effectivePage ? pendingPreviewFromBundle(whole, effectivePage, box) : {};
    if (!Object.keys(preview).length && (effectivePage || whole.source?.image_service)) {
      // Avoid re-querying D1 for a sibling page already checked above.
      const probe = !effectivePage && sourcePageId && siblingKeys.has(sourcePageId)
        ? { ...whole, source: { ...whole.source, page_id: null } }
        : whole;
      const derived = await resolveDerivedContext(env, probe, effectivePage, row.page_key);
      if (derived) preview = pendingPreviewFromBundle({ ...whole, ...derived }, effectivePage, box);
    }
    // With no picture to show the redraw on, the published image's box still tells what its readings are of.
    if (!Object.keys(preview).length && validBox(whole.crop_box))
      preview = { crop_box: whole.crop_box, ...(Array.isArray(whole.source_scale) ? { source_scale: whole.source_scale } : {}) };
    if (Object.keys(preview).length) previews.set(row.id, preview);
  }));
  return previews;
}

/** Pending redraw fields (`box`, `box_pending`, and covering source bounds) for any redrawn crops in `cropIds`. */
export async function pendingPreviewsFor(
  env: Env,
  cropIds: number[],
  ctx?: ExecutionContext,
): Promise<Map<number, Record<string, unknown>>> {
  const unique = [...new Set(cropIds.filter(id => Number.isSafeInteger(id) && id > 0))];
  if (!unique.length) return new Map();
  const rows = (await env.ATLAS.prepare(pendingReviewRowsQuery()).bind(JSON.stringify(unique)).all<PendingRow>()).results;
  if (!rows.length) return new Map();
  const bounds = await resolvePendingPreviews(env, rows, { ctx });
  return new Map(rows.map(row => [row.id, {
    box: { x: row.x, y: row.y, w: row.w, h: row.h },
    box_pending: true,
    ...(bounds.get(row.id) ?? {}),
  }]));
}

/** The listing items of `ids`, in that order, with what reviews set since the cut (a redrawn box, a
 *  flagged crop's issue), their forms and dating. A crop `cropItems` leaves out is left out here. */
export async function listingItems(env: Env, ids: number[], reads: CropReads = {}): Promise<Json[]> {
  const { timing } = reads;
  const timed = <T>(name: string, work: Promise<T>) => timing ? timing.beside(name, work) : work;
  const items = await timed('crops', cropItems(env, ids, { given: reads.given, timing, ctx: reads.ctx }));
  if (!items.length) return items;
  const crops = new Map(ids.map(id => [publicId(id), id]));
  const listed = items.map(item => crops.get(item.id)!);
  const corpus = items.filter(item => item.origin === 'corpus').map(item => crops.get(item.id)!);
  const [decided, claimed, dating, reviewed] = await timed('reviews', Promise.all([
    corpus.length ? env.ATLAS.prepare(corpusFormsQuery()).bind(JSON.stringify(corpus)).all<CorpusForm>().then(r => r.results) : [],
    cropForms(env, listed),
    datingOf(env, items.map(item => item.document)),
    env.ATLAS.prepare(reviewedQuery()).bind(JSON.stringify(listed)).all<Reviewed>(),
  ]));
  const forms = new Map(decided.map(row => [row.id, unitForm(row)]));
  const claims = claimed;
  const since = new Map(reviewed.results.map(row => [row.crop, row]));
  let names = await codeNames(env);
  if (reviewed.results.some(row => row.issue !== null && !names.has(`issue:${row.issue}`))) names = await codeNames(env, true);
  const shown = items.map((item, i) => item.origin === 'corpus' ? formed(relabelledRecord(item, since.get(listed[i])), forms.get(listed[i]) ?? null, { codePoints }) : item);
  const filed = await underHeads(env, shown.map((record, i) => ({ record, char: since.get(listed[i])?.char ?? null, head: since.get(listed[i])?.head ?? null })));
  const pendingRows = reviewed.results.filter(row => row.x !== null);
  let pendingPreviews = new Map<number, Record<string, unknown>>();
  if (pendingRows.length) {
    const pendingIds = pendingRows.map(row => row.crop);
    const pageRows = (await env.ATLAS.prepare(
      `SELECT c.id,pg.rev,pg.key AS page_key FROM json_each(?) j JOIN crops c ON c.id=j.value JOIN pages pg ON pg.id=c.id>>24`,
    ).bind(JSON.stringify(pendingIds)).all<{ id: number; rev: number; page_key: string }>()).results;
    const withBox: PendingRow[] = pageRows.flatMap(row => {
      const r = since.get(row.id);
      return r && r.x !== null ? [{ id: row.id, x: r.x, y: r.y!, w: r.w!, h: r.h!, rev: row.rev, page_key: row.page_key }] : [];
    });
    pendingPreviews = await resolvePendingPreviews(env, withBox, { given: reads.given, ctx: reads.ctx });
  }
  return items.map((item, i) => {
    const id = listed[i], r = since.get(id);
    return { ...(r?.written && r.char ? writtenRecord(shown[i], r.char, r.head) : filed[i]),
      ...(r && r.x !== null ? { box: { x: r.x, y: r.y, w: r.w, h: r.h }, box_pending: true, ...(pendingPreviews.get(id) ?? {}) } : {}),
      issue: item.state === 'flagged' && r?.issue != null ? issueName(names.get(`issue:${r.issue}`)) : null,
      form: claims.get(id) ?? null, dating: dating.get(item.document) ?? {} };
  });
}

// The doubt about a crop's label, the classifier's or its neighbours' (`basis`), and the quiz's shape
// order: one primary-key probe each. The doubt is held against the crop as it shows now (`suspectOf`),
// never read from `crops.flags`.
export const marksQuery = () => `SELECT j.value AS crop,s.p,s.reads_as,s.label,s.box,s.basis,h.shape_order FROM json_each(?) j
  LEFT JOIN suspects s ON s.crop=j.value LEFT JOIN shapes h ON h.crop=j.value`;
export type Suspect = { p: number; reads_as: string | null; label: string; box: Json | null; basis?: string | null };
// A mark holds while the crop keeps the label and box the classifier was shown; a crop relabelled,
// re-cut or redrawn since is no longer what it judged. A mark from the crop's neighbours (`form`)
// names no box: it is given on a first cut, the table drops it when the crop is cut again, and a box a
// reviewer has redrawn (`box_pending`) hides it until then. A doubt about the cut itself (`cut`,
// `atlas review cut-suspects`) is given on the current box and hides while a redrawn box is pending.
export function suspectOf(mark: Suspect | null | undefined, item: Json): Json | null {
  if (!mark || mark.label !== item.label) return null;
  if (mark.basis === 'form') return item.box_pending ? null : { p: mark.p, reads_as: mark.reads_as, basis: 'form' };
  const a = mark.box, b = item.box ?? null;
  const same = a === null || b === null ? a === b : ['x', 'y', 'w', 'h'].every(k => Math.abs(Number(a[k]) - Number(b[k])) < 1e-6);
  if (mark.basis === 'cut') return item.box_pending || !same ? null : { p: mark.p, reads_as: mark.reads_as, basis: 'cut' };
  return same ? { p: mark.p, reads_as: mark.reads_as } : null;
}
/** Each crop's suspect mark (as `suspectOf` holds it against the item) and shape order. */
export async function marksOf(env: Env, ids: number[]): Promise<Map<number, { suspect: Suspect | null; shape_order: number | null }>> {
  if (!ids.length) return new Map();
  const rows = (await env.ATLAS.prepare(marksQuery()).bind(JSON.stringify(ids)).all<{ crop: number; p: number | null; reads_as: string | null;
    label: string | null; box: string | null; basis: string | null; shape_order: number | null }>()).results;
  return new Map(rows.map(row => [row.crop, { shape_order: row.shape_order,
    suspect: row.label === null ? null : { p: row.p!, reads_as: row.reads_as, label: row.label, box: row.box === null ? null : JSON.parse(row.box), basis: row.basis } }]));
}
