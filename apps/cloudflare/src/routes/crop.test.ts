import { nextPage } from './fixtures/pageIds';
import { afterEach, beforeEach, describe, expect, it } from 'bun:test';
import { Database } from 'bun:sqlite';
import { createHash } from 'node:crypto';
import { readdirSync, readFileSync } from 'node:fs';
import { gzipSync } from 'node:zlib';
import { d1 } from '../forms.test';
import { bundleKey, cropId, publicId } from '../atlas3';
import { votesKey } from '../atlas3Votes';
import { versionToken } from '../citation';
import { ALL_PANEL_PREDICATES, cropSlotsQuery, formNamesQuery, wordMethodsQuery, wordNamesQuery } from '../cropPanels';
import { cropVersion, cropVersionNow, recordQuery, redrawLimits } from '../cropRecords';
import { bookDatesQuery, dateClaimsQuery, lineQuery, listedCorpusCropsQuery, listedCropsQuery, nextCropsQuery, pageView, prevCropsQuery, samePixels } from './crop';
import { corpusBookKey, corpusMapKey, corpusPageShard } from '../corpusPages';
import worker from '../index';

// The Workers cache.
const edge = new Map<string, Response>();
(globalThis as any).caches = { default: {
  match: async (request: Request) => edge.get(request.url)?.clone(),
  put: async (request: Request, response: Response) => { edge.set(request.url, response.clone()); },
} };
beforeEach(() => edge.clear());
const databases: Database[] = [];
afterEach(() => { for (const db of databases.splice(0)) db.close(); });

function schema(folder: string) {
  const db = new Database(':memory:'); databases.push(db);
  const dir = new URL(`../../${folder}/`, import.meta.url);
  for (const file of readdirSync(dir).filter(f => f.endsWith('.sql')).sort()) db.exec(readFileSync(new URL(file, dir), 'utf8'));
  return db;
}
function atlasSchema() {
  const db = schema('migrations-atlas');
  return db;
}

// What build.py leaves out of a bundle entry (`ROW_FIELDS`), and null values.
const ROW_FIELDS = new Set(['id', 'state', 'revision', 'production', 'category', 'style', 'quiz', 'suspect', 'page_id', 'visual_group', 'issue',
  'char', 'code_point', 'written_character', 'grapheme', 'identity_status', 'identity_basis', 'form_decision', 'form_cluster', 'crop_version', 'crop_editable']);
const bundleEntry = (data: Record<string, any>) => Object.fromEntries(Object.entries(data).filter(([k, v]) => v !== null && !ROW_FIELDS.has(k)));
const withoutNulls = (data: Record<string, any>) => Object.fromEntries(Object.entries(data).filter(([, v]) => v !== null));

const hash = 'a'.repeat(64), other = 'b'.repeat(64);
// A collected crop's record as the old database held it (`units.data`).
const old = (id: string, label: string, x: number, extra: object = {}) => ({ id, label, production: 'handwritten', production_label: 'Handwritten',
  production_evidence: [], script: 'han', jibo: null, revision: 0, state: 'pending', page_id: 'hk:0123456789abcdef0123456789abcdef:4',
  line_id: 'hk:0123456789abcdef0123456789abcdef:4:L1', repair: null, box: { x, y: 10, w: 20, h: 30 }, image_sha256: hash,
  image: `/atlas/media/${label.codePointAt(0)}.webp`, context_image: '/atlas/media/ctx.webp', source: 'Book', text: '一二三', page_number: 5,
  context: true, context_box: { x: 0, y: 0, w: 400, h: 400 }, line: null, source_scale: [1, 1], crop_editable: false,
  crop_box: { x, y: 10, w: 20, h: 30 }, licence: 'CC-BY-4.0', holder: 'Holder', attribution: 'Holder', rights_url: null,
  full_page_available: false, tone: '#c7b9a2', image_size: [20, 30], ...extra });

// An isolate holds the layout's build id for a minute; every test file names the same one.
const BUILD = '20261020T120000';
const damage = { cause: 'insect', unrecoverable: true, attribution: 'Editor',
  reconstruction: { reading: '鼓', witness: 'Copy B', locator: '3-020' } };

function setup() {
  const db = atlasSchema(), runs = schema('migrations-atlas-runs');
  const page = nextPage(), corpusPage = nextPage(), book = 'hk:0123456789abcdef0123456789abcdef', pageKey = `${book}:4`;
  const [a, b, c, d, r, x] = [0, 1, 2, 3, 4, 5].map(slot => cropId(page, slot));
  const glyph = cropId(corpusPage, 0);
  const text = { a: `hk:${page}:a`, b: `hk:${page}:b`, c: `hk:${page}:c`, d: `hk:${page}:d`, r: `hk:${page}:r`, x: `hk:${page}:x`, glyph: `codh:${page}:g` };
  const records = { a: old(text.a, '一', 10), b: old(text.b, '二', 40), c: old(text.c, 'ム', 70), d: old(text.d, '四', 100) };
  db.exec(`INSERT INTO books(id,key,title) VALUES(1,'${book}','Book'),(2,'codh:200014685','南総里見八犬伝');
    INSERT INTO pages(id,key,book,rev,next_slot) VALUES(${page},'${pageKey}',1,3,6),(${corpusPage},'corpus:codh:x:0',2,1,1);
    INSERT INTO productions(id,key) VALUES(1,'handwritten'),(2,'printed');
    INSERT INTO graphemes(id,text,head) VALUES(1,'一',NULL),(2,'二',NULL),(3,'む',NULL),(4,'ム',3),(5,'四',NULL),(6,'翁',NULL),(7,'三',NULL);
    INSERT INTO codes(field,code,key) VALUES('state',0,'pending'),('state',1,'checked'),('state',2,'flagged'),('category',1,'kanji'),
      ('models',3,'[{"name":"NDLkotenOCR","sha256":"fd75"}]');
    INSERT INTO crops(id,kind,book,char,production,category,style,state,quiz,shuffle,cut,revision) VALUES
      (${a},0,1,1,1,1,0,0,1,1,1,0),(${b},0,1,2,1,1,0,2,1,2,0,2),(${c},0,1,4,1,1,0,1,1,3,0,1),(${d},0,1,5,1,1,0,3,1,4,0,2),
      (${x},2,1,7,1,1,0,0,1,6,0,0),(${glyph},1,2,6,2,NULL,0,1,1,5,0,1);
    INSERT INTO book_dates(book,axis,kind,start,end,precision,text,label,status,calendar,conversion,source)
      VALUES(1,'witness','copied',1790,1790,'year','寛政二年','1790','single','japanese','{"query":"q"}','src');
    INSERT INTO assertions(id,subject,predicate,value,tier,asserted_by,asserted_at) VALUES
      ('d1','${book}','date_copied','{"of":"witness","text":"寛政二年","start":1790,"end":1790,"precision":"year","calendar":"japanese"}','attested','x','t');
    INSERT INTO assertion_evidence(assertion,kind,ref,locator) VALUES('d1','source','src','p. 1');
    INSERT INTO forms(id,anchor,created_by,created_at) VALUES('form:1','rep:1','x','t');
    INSERT INTO representations(id,scheme,value) VALUES('rep:1','unicode','弌');
    INSERT INTO words(id,language,reading,class) VALUES('ja/いち','ja','いち','noun');
    INSERT INTO assertions(id,subject,crop,cut,predicate,object,tier,asserted_by,asserted_at,method) VALUES
      ('w1','${text.a}',${a},1,'writes_word','ja/いち','observed','x','t','ruby');
    INSERT INTO current_claims(subject,predicate,scope,slot,crop,cut,status,members,supporting,claims,resolver,at) VALUES
      ('${text.a}','has_form','','',${a},1,'single','[{"object":"form:1","value":null,"confidence":null,"assertion":"f1"}]','["f1"]',
        '[{"asserted_by":"x","members":[{"assertion":"f1"}]}]','r','t'),
      ('${text.d}','has_form','','',${d},1,'single','[{"object":"form:1","value":null,"confidence":null,"assertion":"f2"}]','["f2"]','[]','r','t'),
      ('${text.b}','has_form','','',${b},5,'single','[{"object":"form:0","value":null,"confidence":null,"assertion":"f0"}]','["f0"]','[]','r','t'),
      ('${text.a}','writes_word','','',${a},1,'single','[{"object":"ja/いち","value":null,"confidence":null,"assertion":"w1"}]','["w1"]',
        '[{"asserted_by":"x","members":[{"assertion":"w1"}]}]','r','t');
    -- b: flagged for its crop, then marked unclear, then that undone: its issue is its last event's.
    INSERT INTO events(id,crop,revision,cut,gen,actor,submission,at,kind,label,state,issue) VALUES
      (1,${b},1,0,0,1,1,1,1,2,2,2),(2,${b},2,0,0,1,2,2,1,2,2,5),(3,${b},3,0,0,1,3,3,5,2,2,2);
    UPDATE events SET reverses=2 WHERE id=3;
    -- c: written as ム in review, and a later match keeps it.
    INSERT INTO events(id,crop,revision,cut,gen,actor,submission,at,kind,label,state,issue,named) VALUES (4,${c},1,0,0,1,4,4,1,4,1,0,4);
    INSERT INTO events(id,crop,revision,cut,gen,actor,submission,at,kind,label,state) VALUES (5,${glyph},1,0,0,1,5,5,0,6,1);
    -- d: a review redrew its box, then a round marked it seen, which moved its revision; the old site's
    -- revision did not count marks.
    INSERT INTO events(id,crop,revision,cut,gen,actor,submission,at,kind,label,state,x,y,w,h) VALUES
      (8,${d},0,-1,0,1,8,1750000000000,0,5,0,101,11,22,33),(7,${d},1,0,0,1,7,1760000000000,0,5,0,101,11,22,33),(6,${d},2,0,0,1,6,1760000100000,3,5,3,NULL,NULL,NULL,NULL);
    INSERT INTO reviews(crop,gen,at,state,x,y,w,h) VALUES(${d},1,1,3,101,11,22,33);
    INSERT INTO form_clusters(id,key,family,label,count,coherence,shape_position,size_position,list,form,issue,character,written_family,decision)
      VALUES(9,'U+7FC1:35ced6e49b','U+7FC1','翁',1,1,0,0,'9-x','𦐈',NULL,NULL,'U+7FC1','dec');
    UPDATE crops SET cluster=9 WHERE id=${glyph};`);
  runs.exec(`INSERT INTO runs(size,graphemes,hand,shuffle,first,second,book) VALUES
    (2,'一二',0,1,${a},${b},1),(2,'二ム',0,2,${b},${c},1),(2,'ム四',0,3,${c},${d},1)`);
  // The corpus glyph's published record, in a pack.
  const corpus = { id: text.glyph, unit_id: text.glyph, char: '翁', label: '翁', code_point: 'U+7FC1', box: { x: 1, y: 2, w: 3, h: 4 },
    image: '/atlas/media/glyph.webp', source: { corpus: 'codh-full', document_id: 'codh:200014685', title: '南総里見八犬伝' },
    source_revision: 'rev1', written_character: '翁', identity_basis: 'normalized_transcription', identity_status: 'assigned', grapheme: 'U+7FC1',
    visual_group: null, origin: 'corpus', state: 'pending', revision: 0, proxyable: true, licence: 'CC-BY-SA-4.0' };
  const packed = new TextEncoder().encode('xx' + JSON.stringify(corpus));
  const cutA = { cut: 0, box: { x: 5, y: 10, w: 20, h: 30 }, image_sha256: other, image: '/atlas/media/old.webp', at: '2026-10-03T15:27:32.712Z' };
  const encodingA = { pixels: 'c'.repeat(64), image: '/atlas/media/enc.webp', at: '2026-10-05T00:00:00.000Z' };
  const pageFacts = { id: pageKey, document: book, title: 'Book', page_number: 5, width: 400, height: 400, service: 'https://x.org/iiif/p',
    previous: `${book}:3`, next: null, manifest: 'https://x.org/iiif/m.json', canvas: 'https://x.org/iiif/c5', canvas_index: 4,
    catalogue_url: 'https://x.org/record', crops: [text.c, text.a, 'hk:gone', text.r, text.b, text.x] };
  const objects = new Map<string, Uint8Array>([
    [bundleKey(page, 3), gzipSync(JSON.stringify({ key: pageKey, book: 1, rev: 3, page: pageFacts, crops: [
      { slot: 0, id: text.a, ...bundleEntry(records.a), cuts: [cutA], encodings: [encodingA], cut_at: '2026-10-13T16:53:07.985Z', image_place: ['packs/p', 0, 1] },
      { slot: 1, id: text.b, ...bundleEntry(records.b) }, { slot: 2, id: text.c, ...bundleEntry({ ...records.c, label: 'ム', role: 'gloss', source_damage: damage }) },
      { slot: 3, id: text.d, ...bundleEntry(records.d), cut_at: '2026-10-01T00:00:00.000Z' }, { slot: 4, id: text.r, retired: true, replaced_by: a, ...bundleEntry(old(text.r, '五', 130)) },
      { slot: 5, id: text.x, ...bundleEntry(old(text.x, '三', 160)) }] }))],
    [bundleKey(corpusPage, 1), gzipSync(JSON.stringify({ key: 'corpus:codh:x:0', book: 2, rev: 1, page: null,
      crops: [{ slot: 0, id: text.glyph, label: '翁', record_place: ['packs/records', 2, packed.length - 2] }] }))],
    ['packs/records', packed],
    [votesKey(BUILD, page), gzipSync(JSON.stringify({ 0: { cut: 1, models: 3,
      visual: { candidates: [{ text: '一', score: 0.9, engine: 0 }], votes: [] },
      context: { line_id: 'l', anchor: 1, source_text: '一', candidates: [['一', 0, '', '二']] } } }))],
  ]);
  edge.set(`https://glyphatlas.org/_iiif_info/${encodeURIComponent('https://x.org/iiif/p')}`,
    Response.json({ width: 400, height: 400 }));
  const alias = (t: string) => `v3/aliases/${createHash('sha256').update(t).digest('hex').slice(0, 3)}.json.gz`;
  const shards = new Map<string, Record<string, number>>();
  for (const [t, id] of [[text.a, a], [text.r, r], [text.glyph, glyph]] as const) shards.set(alias(t), { ...shards.get(alias(t)), [t]: id });
  for (const [name, shard] of shards) objects.set(name, gzipSync(JSON.stringify(shard)));
  db.exec(`INSERT INTO codes(field,code,key) VALUES('build',0,'${BUILD}')`);
  const MEDIA = { get: async (name: string, options?: { range?: { offset: number; length: number } }) => {
    const whole = objects.get(name);
    if (!whole) return null;
    const bytes = options?.range ? whole.slice(options.range.offset, options.range.offset + options.range.length) : whole;
    return { body: new Response(bytes).body!, arrayBuffer: async () => new Uint8Array(bytes).buffer, json: async () => JSON.parse(new TextDecoder().decode(bytes)) };
  } };
  const env = { ATLAS: d1(db), ATLAS_RUNS: d1(runs), MEDIA, CATALOGUE_LAG: '0' } as unknown as Env;
  const waits: Promise<unknown>[] = [];
  const ctx = { waitUntil: (p: Promise<unknown>) => waits.push(p), passThroughOnException() {} } as unknown as ExecutionContext;
  const get = async (path: string) => { const response = await worker.fetch(new Request('https://glyphatlas.org' + path), env, ctx); await Promise.all(waits); return response; };
  return { db, runs, env, get, objects, ids: { a, b, c, d, r, x, glyph }, text, records, pageKey, book };
}

describe('a crop\'s record', () => {
  it('is the old record field for field, apart from its public id and the null fields a bundle leaves out', async () => {
    const { get, ids, records, book } = setup();
    const response = await get(`/atlas/characters/${publicId(ids.a)}`);
    expect(response.status).toBe(200);
    const pub = publicId(ids.a);
    const want = { ...withoutNulls(records.a), damage_revision: 0, id: pub, source_id: records.a.id, crop_version: `${pub}@${hash}@10,10,20,30`, crop_editable: true,
      // The style it is listed under, which a reviewer may change.
      style: 'unassessed', style_basis: 'none', style_editable: true, style_inherited: 'unassessed', style_choices: [],
      field_status: { bbox: 'machine_predicted', grapheme: 'machine_predicted', form: 'machine_predicted', style: 'machine_predicted' },
      field_provenance: {
        bbox: { status: 'machine_predicted', version: 'legacy' },
        grapheme: { status: 'machine_predicted', version: 'legacy' },
        form: { status: 'machine_predicted', version: 'legacy' },
        style: { status: 'machine_predicted', version: 'legacy' },
      },
      grapheme_claim: null, form: { status: 'single', values: [{ form: 'form:1', scheme: 'unicode', text: '弌', confidence: null }], supporting: ['f1'], by: ['x'] },
      reading: null, structure: null,
      word: { status: 'single', values: [{ word: 'ja/いち', reading: 'いち', class: 'noun', form: null }], methods: ['ruby'], supporting: ['w1'], by: ['x'] },
      context_crops: { previous: [], next: [
        { id: publicId(ids.b), revision: 2, label: '二', image: '/atlas/media/20108.webp', tone: '#c7b9a2', image_size: [20, 30], box: { x: 40, y: 10, w: 20, h: 30 } },
        { id: publicId(ids.c), revision: 1, label: 'ム', image: '/atlas/media/12512.webp', tone: '#c7b9a2', image_size: [20, 30], box: { x: 70, y: 10, w: 20, h: 30 } },
        { id: publicId(ids.d), revision: 2, label: '四', image: '/atlas/media/22235.webp', tone: '#c7b9a2', image_size: [20, 30],
          box: { x: 101, y: 11, w: 22, h: 33 }, box_pending: true, context_image: '/atlas/media/ctx.webp', context_box: { x: 0, y: 0, w: 400, h: 400 },
          crop_box: { x: 100, y: 10, w: 20, h: 30 } },
      ] },
      honkoku_url: `https://app.honkoku.org/transcription/${book.slice(3)}/5`,
      page_image: 'https://x.org/iiif/p/full/400,/0/default.jpg',
      page_box: { x: 0, y: 0, w: 400, h: 400 },
      iiif_region_url: 'https://x.org/iiif/p/10,10,20,30/20,/0/default.jpg',
      dating: { witness: { kind: 'copied', start: 1790, end: 1790, precision: 'year', qualifier: null, uncertain: false, text: '寛政二年',
        label: '1790', status: 'single', calendar: 'japanese', source: 'src', hutime: 'q' } },
      dates: [{ id: 'd1', kind: 'copied', of: 'witness', text: '寛政二年', start: 1790, end: 1790, precision: 'year', qualifier: null,
        uncertain: false, day: null, calendar: 'japanese', hutime: null, note: null, tier: 'attested', source: 'src', locator: 'p. 1' }] };
    expect(await response.json()).toEqual(want);
  });

  it('names its character\'s grapheme beside the one a claim files it under', async () => {
    const { db, get, ids, text } = setup();
    const claim = (crop: number, subject: string, grapheme: string) => db.exec(`INSERT INTO current_claims(subject,predicate,scope,slot,crop,cut,status,object,members,supporting,claims,resolver,at)
      SELECT '${subject}','has_grapheme','','',id,cut,'asserted','${grapheme}','[{"object":"${grapheme}","assertion":"g"}]','["g"]','[{"asserted_by":"x","members":[{"assertion":"g","object":"${grapheme}"}]}]','r','t' FROM crops WHERE id=${crop}`);
    claim(ids.a, text.a, 'U+56DB');
    expect(await (await get(`/atlas/characters/${publicId(ids.a)}`)).json()).toMatchObject({ grapheme: 'U+56DB', own_grapheme: 'U+4E00' });
    // ム is filed under む: a claim of its own character reads it as no other grapheme.
    claim(ids.c, text.c, 'U+30E0');
    expect(await (await get(`/atlas/characters/${publicId(ids.c)}`)).json()).toMatchObject({ grapheme: 'U+30E0', own_grapheme: 'U+30E0' });
    expect(await (await get(`/atlas/characters/${publicId(ids.d)}`)).json()).not.toHaveProperty('own_grapheme');
  });

  it('carries the style its row is listed under', async () => {
    const { db, get, ids } = setup();
    db.exec(`INSERT OR IGNORE INTO codes(field,code,key) VALUES('style',90,'regular'); UPDATE crops SET style=90 WHERE id IN (${ids.a},${ids.glyph})`);
    for (const path of [`/atlas/characters/${publicId(ids.a)}`, `/atlas/characters/${publicId(ids.glyph)}`])
      expect(await (await get(path)).json()).toMatchObject({ style: 'regular', style_basis: 'none', style_inherited: 'regular' });
  });

  it('names no style the vocabulary lacks', async () => {
    const { db, get, ids } = setup();
    db.exec(`INSERT OR IGNORE INTO codes(field,code,key) VALUES('style',91,'printed'); UPDATE crops SET style=91 WHERE id=${ids.a}`);
    expect(await (await get(`/atlas/characters/${publicId(ids.a)}`)).json()).toMatchObject({ style: 'unassessed', style_basis: 'none' });
  });

  it('includes contextual previous and next crops on the same page in slot order', async () => {
    const { get, ids } = setup();
    const b = await (await get(`/atlas/characters/${publicId(ids.b)}`)).json() as any;
    const d = await (await get(`/atlas/characters/${publicId(ids.d)}`)).json() as any;
    expect(b.context_crops.previous.map((c: any) => [c.id, c.label])).toEqual([[publicId(ids.a), '一']]);
    expect(b.context_crops.next.map((c: any) => [c.id, c.label])).toEqual([[publicId(ids.c), 'ム'], [publicId(ids.d), '四']]);
    expect(d.context_crops.previous.map((c: any) => [c.id, c.label])).toEqual([[publicId(ids.a), '一'], [publicId(ids.b), '二'], [publicId(ids.c), 'ム']]);
    expect(d.context_crops.next).toEqual([]);
  });

  it('takes a flagged crop\'s issue from its last event, an undo included', async () => {
    const { get, ids } = setup();
    const record = await (await get(`/atlas/characters/${publicId(ids.b)}`)).json() as any;
    expect([record.state, record.issue, record.revision, record.category]).toEqual(['flagged', 'crop', 2, 'kanji']);
    // A form claimed on another cut than the crop's is not live.
    expect(record.form).toBeNull();
  });

  it('says why a publication flagged a crop, and keeps a reviewer\'s note with the review', async () => {
    const { db, get, ids } = setup();
    db.exec("UPDATE events SET note='seen by a reader' WHERE id=3");
    const read = async () => await (await get(`/atlas/characters/${publicId(ids.b)}`)).json() as any;
    expect((await read()).flag).not.toHaveProperty('note');
    db.exec("UPDATE events SET kind=6,reverses=NULL,issue=3,note='Empty page: no character in this box.' WHERE id=3");
    expect(await read()).toMatchObject({ state: 'flagged', issue: 'blank',
      flag: { issues: ['blank'], proposed: true, note: 'Empty page: no character in this box.' } });
  });

  it('names both problems a reviewer left open, and not a character the answer settled', async () => {
    const { db, get, ids } = setup();
    const flag = async () => (await (await get(`/atlas/characters/${publicId(ids.b)}`)).json() as any).flag;
    // Joined characters written out, beside a bad crop.
    db.exec("UPDATE events SET kind=1,reverses=NULL,issue=1,kept_issue=2,text='アカ' WHERE id=3");
    expect(await flag()).toEqual({ issues: ['merged', 'crop'], correction: 'アカ' });
    db.exec('UPDATE events SET issue=0,text=NULL,named=4 WHERE id=3');
    expect(await flag()).toEqual({ issues: ['crop'] });
    db.exec('UPDATE events SET named=NULL WHERE id=3');
    expect(await flag()).toEqual({ issues: ['character', 'crop'] });
    // A batch that names or confirms the character carries the bad crop on, as whoever reported it left it.
    db.exec(`INSERT INTO submissions(id,key,actor,request,response,at) VALUES(900,'u:batch',1,'{"input":{},"target":"@batch"}','{}',9);
      INSERT INTO events(id,crop,revision,cut,gen,actor,submission,at,kind,label,state,kept_issue) SELECT 900,crop,revision+1,cut,gen,1,900,9,0,label,state,2 FROM events WHERE id=3;
      UPDATE crops SET revision=revision+1 WHERE id=${ids.b}`);
    expect(await flag()).toEqual({ issues: ['crop'] });
    db.exec("UPDATE events SET kind=6,issue=2,kept_issue=NULL,note='Cut off' WHERE id=3; UPDATE events SET kind=1,issue=0,named=4 WHERE id=900");
    expect(await flag()).toEqual({ issues: ['crop'], proposed: true, note: 'Cut off' });
    // A line correction that reports the same problem is a person's word for it.
    db.exec('UPDATE events SET issue=2,named=NULL WHERE id=900');
    expect(await flag()).toEqual({ issues: ['crop'] });
  });

  it('keeps the issue a batch correction left a reported crop with', async () => {
    const { db, get, ids } = setup();
    db.exec('UPDATE events SET kept_issue=3 WHERE id=3');
    expect((await (await get(`/atlas/characters/${publicId(ids.b)}`)).json() as any).issue).toBe('blank');
    const line = await (await get(`/atlas/characters/${publicId(ids.b)}/line`)).json() as any;
    expect(line.items.find((item: any) => item.id === publicId(ids.b)).issue).toBe('blank');
  });

  it('shows a character a review wrote as its written identity', async () => {
    const { get, ids } = setup();
    const record = await (await get(`/atlas/characters/${publicId(ids.c)}`)).json() as any;
    expect(record).toMatchObject({ label: 'ム', char: 'ム', code_point: 'U+30E0', written_character: 'ム', identity_status: 'assigned',
      identity_basis: 'human_review', script: 'katakana', grapheme: 'U+3080', visual_group: null, state: 'checked', issue: null });
  });

  it('shows a marked crop as pending at the revision before its mark, with its redrawn box until a publication cuts it', async () => {
    const { get, ids } = setup();
    const record = await (await get(`/atlas/characters/${publicId(ids.d)}`)).json() as any;
    const pub = publicId(ids.d);
    expect(record).toMatchObject({ state: 'pending', revision: 1, box: { x: 101, y: 11, w: 22, h: 33 }, box_pending: true, crop_version: `${pub}@${hash}@101,11,22,33` });
    // Its claims name the cut the redraw will be: the next one.
    expect(record.form?.values[0].form).toBe('form:1');
  });

  it('reads a corpus glyph\'s published record under its row and its cluster\'s form', async () => {
    const { get, ids, text } = setup();
    const record = await (await get(`/atlas/characters/${publicId(ids.glyph)}`)).json() as any;
    expect(record).toMatchObject({ id: publicId(ids.glyph), unit_id: text.glyph, state: 'checked', revision: 1, origin: 'corpus',
      form_cluster: { id: 'U+7FC1:35ced6e49b' }, form_decision: { form: '𦐈', basis: 'form_cluster' }, written_character: '𦐈', label: '𦐈',
      identity_basis: 'form_cluster', crop_editable: false, crop_version: `${publicId(ids.glyph)}@rev1@1,2,3,4`, dating: {} });
    expect(record.honkoku_url).toBeUndefined();
  });

  it('names the grapheme a corpus glyph\'s character is filed under now, whatever its record was published with', async () => {
    const { get, ids, db } = setup();
    const named = async () => (await (await get(`/atlas/characters/${publicId(ids.glyph)}`)).json() as any).grapheme;
    expect(await named()).toBe('U+7FC1');
    // A later table files 翁 under 四, then under its own head again.
    db.exec('UPDATE graphemes SET head=5 WHERE id=6');
    expect(await named()).toBe('U+56DB');
    db.exec('UPDATE graphemes SET head=6 WHERE id=6');
    expect(await named()).toBe('U+7FC1');
    // A glyph with no character is under the head of the grapheme its record names.
    db.exec(`UPDATE crops SET char=NULL,cluster=NULL WHERE id=${ids.glyph}`);
    expect(await named()).toBe('U+7FC1');
    db.exec('UPDATE graphemes SET head=5 WHERE id=6');
    expect(await named()).toBe('U+56DB');
    // A collected crop's record names none, and gains none.
    expect((await (await get(`/atlas/characters/${publicId(ids.b)}`)).json() as any).grapheme).toBeUndefined();
  });

  it('keeps the grapheme of a form no table files, under the head it is filed under now', async () => {
    const { get, ids, db } = setup();
    const named = async () => { const r = await (await get(`/atlas/characters/${publicId(ids.glyph)}`)).json() as any; return [r.written_character, r.grapheme]; };
    // Decided as a description, or as a character no reference load has filed, within 翁's family: the row it takes has no head.
    for (const form of ['⿰公羽', '𦐈']) {
      db.exec(`UPDATE form_clusters SET form='${form}'; INSERT OR IGNORE INTO graphemes(text) VALUES('${form}');
        UPDATE crops SET char=(SELECT id FROM graphemes WHERE text='${form}') WHERE id=${ids.glyph}`);
      expect(await named()).toEqual([form, 'U+7FC1']);
      db.exec('UPDATE graphemes SET head=5 WHERE id=6');
      expect(await named()).toEqual([form, 'U+56DB']);
      db.exec('UPDATE graphemes SET head=6 WHERE id=6');
    }
    // Once a load files it, it is under its own head.
    db.exec(`UPDATE graphemes SET head=2 WHERE text='𦐈'`);
    expect(await named()).toEqual(['𦐈', 'U+4E8C']);
    // A reviewed glyph keeps its row's character, 一, while its form says 𦐈: the record is written 𦐈, so it is of 𦐈's
    // grapheme, as its tile and its page say, and neither of its row's nor of the one its decision was made in.
    db.exec(`UPDATE crops SET char=1 WHERE id=${ids.glyph}; UPDATE graphemes SET head=1 WHERE id=1`);
    expect(await named()).toEqual(['𦐈', 'U+4E8C']);
  });

  it('is of the grapheme its label is filed under, where the label is all that names it, as its runs are', async () => {
    const { get, ids, db, env } = setup();
    // A glyph its source calls 备, under 留 when it was published, that no row gives a character.
    db.exec(`INSERT INTO graphemes(id,text,head) VALUES(20,'留',20),(21,'备',20),(22,'備',22); UPDATE crops SET char=NULL,cluster=NULL WHERE id=${ids.glyph}; UPDATE graphemes SET head=20 WHERE id=6`);
    const named = async () => { const r = await (await get(`/atlas/characters/${publicId(ids.glyph)}`)).json() as any; return [r.written_character, r.grapheme]; };
    expect(await named()).toEqual(['翁', 'U+7559']);
    db.exec('UPDATE graphemes SET head=22 WHERE id=6');
    expect(await named()).toEqual(['翁', 'U+5099']);
    // One with no written form of its own is under its label's too; its record names 翁, which heads itself.
    db.exec('UPDATE graphemes SET head=6 WHERE id=6');
    const { underHeads } = await import('../cropRecords');
    const unassigned = { written_character: null, char: '备', label: '备', identity_status: 'unassigned', grapheme: 'U+7559' };
    const of = async (record: object, char: string | null = null, head: string | null = null) => (await underHeads(env, [{ record, char, head }]))[0].grapheme;
    expect(await of(unassigned)).toBe('U+7559');
    db.exec('UPDATE graphemes SET head=22 WHERE id=21');
    expect(await of(unassigned)).toBe('U+5099');
    // A reviewed glyph whose row keeps 留, its form decided 备 when 备 was under it.
    expect(await of({ written_character: '备', char: '备', label: '备', grapheme: 'U+7559' }, '留', '留')).toBe('U+5099');
    // A key or a text the table lacks stays as it is named, and what names no grapheme gains none.
    expect(await of({ written_character: '⿰未未', grapheme: 'U+9999' })).toBe('U+9999');
    expect(await of({ written_character: '备' })).toBeUndefined();
  });

  it('claims a described form’s grapheme over the one the form is of', async () => {
    const { get, ids, db, text } = setup();
    db.exec(`UPDATE form_clusters SET form='⿰公羽'; INSERT INTO graphemes(text) VALUES('⿰公羽');
      UPDATE crops SET char=(SELECT id FROM graphemes WHERE text='⿰公羽') WHERE id=${ids.glyph};
      INSERT INTO current_claims(subject,predicate,scope,slot,crop,cut,status,object,members,supporting,claims,resolver,at) VALUES
        ('${text.glyph}','has_grapheme','','',${ids.glyph},0,'asserted','U+7FC1','[{"object":"U+7FC1","value":null,"confidence":null,"assertion":"g"}]','["g"]','[]','r','t')`);
    const record = await (await get(`/atlas/characters/${publicId(ids.glyph)}`)).json() as any;
    expect([record.grapheme, record.own_grapheme]).toEqual(['U+7FC1', 'U+7FC1']);
  });

  it('always marks corpus glyphs with origin even when a pack omits it', async () => {
    const bareId = cropId(880001, 0);
    const bare = { id: 'codh:bare:0', unit_id: 'codh:bare:0', char: '翁', label: '翁', code_point: 'U+7FC1', box: { x: 1, y: 2, w: 3, h: 4 },
      image: '/atlas/media/glyph.webp', source: { corpus: 'codh-full', title: 'Test' }, source_revision: 'rev1', licence: 'CC-BY-SA-4.0' };
    const { cropRecord } = await import('../cropRecords');
    expect(cropRecord({ id: bareId, kind: 1, state: 2, settled: 0, style: 0, own_style: 0, production: null, category: null, issue: 2,
      reviewed: 0, written: 0, char: null, head: null, form: null, written_form: null, form_issue: null, form_char: null,
      cluster_id: null, cluster_key: null, cluster_label: null, cluster_coherence: null, cluster_shape: null, cluster_size: null,
      cluster_form: null, cluster_issue: null, cluster_char: null, cluster_decision: null, carried_form: null, carried_issue: null,
      carried_char: null, x: null, y: null, w: null, h: null, page_key: 'corpus:bare:0' } as any, bare, 'codh:bare:0').origin).toBe('corpus');
  });

  it('reads a corpus glyph outside the clustering under the cluster decision it carries from an earlier one', async () => {
    const { db, get, ids } = setup();
    db.exec(`UPDATE crops SET cluster=NULL WHERE id=${ids.glyph};
      INSERT INTO form_glyphs(crop,family,cluster,form,issue,character,written_family,decision,carried)
        VALUES(${ids.glyph},'U+7FC1',NULL,'𦐈',NULL,NULL,'U+7FC1','old','old')`);
    const record = await (await get(`/atlas/characters/${publicId(ids.glyph)}`)).json() as any;
    expect(record).toMatchObject({ form_decision: { form: '𦐈', basis: 'form_cluster' }, written_character: '𦐈', label: '𦐈',
      identity_status: 'assigned', identity_basis: 'form_cluster', grapheme: 'U+7FC1' });
    expect(record.form_cluster).toBeUndefined();
  });

  it('marks a corpus crop with source context editable and surfaces a pending redrawn box', async () => {
    const { db, get, objects } = setup();
    const corpusPage = nextPage(), gid = cropId(corpusPage, 0), pub = publicId(gid);
    const { cropRecord } = await import('../cropRecords');
    const withCtx = { id: 'hdic:krm:1', unit_id: 'hdic:krm:1', char: '翁', label: '翁', code_point: 'U+7FC1',
      box: { x: 10, y: 20, w: 30, h: 40 }, crop_box: { x: 10, y: 20, w: 30, h: 40 },
      context_box: { x: 0, y: 0, w: 200, h: 200 }, context_image: 'https://example.org/iiif/0,0,200,200/full/0/default.jpg',
      image: 'https://example.org/iiif/10,20,30,40/full/0/default.jpg',
      source: { corpus: 'hdic-krm', title: 'Test' }, source_revision: 'rev1', proxyable: true, licence: 'CC-BY-SA-4.0' };
    expect(cropRecord({ id: gid, kind: 1, state: 0, settled: 0, style: 0, own_style: 0, production: null, category: null, issue: null,
      reviewed: 0, written: 0, char: null, head: null, form: null, written_form: null, form_issue: null, form_char: null,
      cluster_id: null, cluster_key: null, cluster_label: null, cluster_coherence: null, cluster_shape: null, cluster_size: null,
      cluster_form: null, cluster_issue: null, cluster_char: null, cluster_decision: null, carried_form: null, carried_issue: null,
      carried_char: null, x: null, y: null, w: null, h: null, page_key: 'corpus:krm:0' } as any, { ...withCtx, context: false }, 'hdic:krm:1').crop_editable).toBe(false);
    const packed = new TextEncoder().encode(JSON.stringify(withCtx));
    objects.set('packs/krm', packed);
    objects.set(bundleKey(corpusPage, 1), gzipSync(JSON.stringify({ key: 'corpus:krm:0', book: 2, rev: 1, page: null,
      crops: [{ slot: 0, id: 'hdic:krm:1', label: '翁', record_place: ['packs/krm', 0, packed.length] }] })));
    db.exec(`INSERT INTO pages(id,key,book,rev,next_slot) VALUES(${corpusPage},'corpus:krm:0',2,1,1);
      INSERT INTO crops(id,kind,book,char,production,category,style,state,quiz,shuffle,cut,revision) VALUES(${gid},1,2,6,2,NULL,0,1,1,9,0,1);
      INSERT INTO events(crop,revision,cut,gen,actor,submission,at,kind,label,state,x,y,w,h) VALUES(${gid},1,0,0,1,99,1760000000000,0,6,1,12,22,32,42);
      INSERT INTO reviews(crop,gen,at,state,x,y,w,h) VALUES(${gid},0,1760000000000,1,12,22,32,42)`);
    const record = await (await get(`/atlas/characters/${pub}`)).json() as any;
    expect(record).toMatchObject({ id: pub, origin: 'corpus', crop_editable: true, box: { x: 12, y: 22, w: 32, h: 42 },
      box_pending: true, crop_version: `${pub}@rev1@12,22,32,42` });
    expect(redrawLimits({ context: true, context_box: { x: 0, y: 0, w: 200, h: 200 }, crop_box: { x: 10, y: 10, w: 20, h: 20 } })).toBeNull();
    expect(redrawLimits({ proxyable: false, context_image: 'https://example.org/ctx.jpg', context_box: { x: 0, y: 0, w: 200, h: 200 }, crop_box: { x: 10, y: 10, w: 20, h: 20 } })).toBeNull();
    expect(redrawLimits({ proxyable: true, context_image: 'https://example.org/ctx.jpg', context_box: { x: 0, y: 0, w: 200, h: 200 }, crop_box: { x: 10, y: 10, w: 20, h: 20 } }))
      .toEqual({ x: 0, y: 0, w: 200, h: 200 });
    const versions = await (await get(`/atlas/characters/${pub}/versions`)).json() as any;
    expect(versions.current).toBe(`${pub}@rev1@12,22,32,42`);
    expect(versions.versions.map((v: any) => v.id)).toEqual([`${pub}@rev1@10,20,30,40`, `${pub}@rev1@12,22,32,42`]);
    const [cited] = await (await get(`/atlas/cite/crop/${pub}`)).json() as any[];
    expect(cited.URL).toBe(`https://glyphatlas.org/crop/${pub}?v=${versionToken(pub, `${pub}@rev1@12,22,32,42`)}`);
  });

  it('derives clamped IIIF context for proxyable corpus crops exported without context_image', async () => {
    const { db, objects, get } = setup();
    const { iiifContextFor } = await import('../cropRecords');
    const service = 'https://iiif.dl.itc.u-tokyo.ac.jp/iiif/2/erilibsc%2FL000053%2FL000053_47.tif';
    const baseRecord = {
      origin: 'corpus',
      proxyable: true,
      crop_box: { x: 3016, y: 959, w: 239, h: 65 },
      context_box: null,
      context_image: null,
      source: { corpus: 'honkoku-lines', page_id: 'hl:9d4189b32a46c402aab4a99774c2e3bb:46', image_service: service },
    };
    expect(iiifContextFor(baseRecord, { width: 5436, height: 4080 })).toEqual({
      context: true,
      context_box: { x: 2299, y: 0, w: 1673, h: 2219 },
      context_image: `${service}/2299,0,1673,2219/900,/0/default.jpg`,
      context_basis: 'derived_viewport',
    });
    expect(iiifContextFor({ ...baseRecord, context: false }, { width: 5436, height: 4080 })).toBeNull();
    expect(iiifContextFor({ ...baseRecord, proxyable: false }, { width: 5436, height: 4080 })).toBeNull();
    expect(iiifContextFor({ ...baseRecord, source: { image_service: 'http://127.0.0.1/iiif' } }, { width: 5436, height: 4080 })).toBeNull();
    expect(iiifContextFor({ ...baseRecord, source_scale: [2, 2] }, { width: 5436, height: 4080 })).toBeNull();

    // End-to-end hydration resolves sibling page dimensions from the local page bundle without network calls.
    const siblingPage = nextPage(), corpusPage = nextPage(), gid = cropId(corpusPage, 0), pub = publicId(gid);
    const corpusDoc = {
      id: 'hl:9d4189b32a46c402aab4a99774c2e3bb:46:5',
      unit_id: 'hl:9d4189b32a46c402aab4a99774c2e3bb:46:5',
      char: 'の',
      label: 'の',
      code_point: 'U+306E',
      box: { x: 3016, y: 959, w: 239, h: 65 },
      crop_box: { x: 3016, y: 959, w: 239, h: 65 },
      context_box: null,
      context_image: null,
      image: `${service}/3016,959,239,65/480,/0/default.jpg`,
      source: { corpus: 'honkoku-lines', page_id: 'hl:9d4189b32a46c402aab4a99774c2e3bb:46', image_service: service },
      source_revision: 'rev-hl',
      proxyable: true,
      licence: 'PD',
    };
    const packed = new TextEncoder().encode(JSON.stringify(corpusDoc));
    objects.set('packs/hl', packed);
    objects.set(bundleKey(siblingPage, 4), gzipSync(JSON.stringify({
      key: 'hl:9d4189b32a46c402aab4a99774c2e3bb:46', book: 2, rev: 4,
      page: { width: 5436, height: 4080 }, crops: [],
    })));
    objects.set(bundleKey(corpusPage, 1), gzipSync(JSON.stringify({
      key: 'corpus:hl:9d4189b32a46c402aab4a99774c2e3bb:46', book: 2, rev: 1, page: null,
      crops: [{ slot: 0, id: corpusDoc.id, label: 'の', record_place: ['packs/hl', 0, packed.length] }],
    })));
    db.exec(`INSERT INTO pages(id,key,book,rev,next_slot) VALUES
      (${siblingPage},'hl:9d4189b32a46c402aab4a99774c2e3bb:46',2,4,0),
      (${corpusPage},'corpus:hl:9d4189b32a46c402aab4a99774c2e3bb:46',2,1,1);
      INSERT INTO crops(id,kind,book,char,production,category,style,state,quiz,shuffle,cut,revision)
      VALUES(${gid},1,2,6,2,NULL,0,0,1,9,0,0)`);

    const record = await (await get(`/atlas/characters/${pub}`)).json() as any;
    expect(record).toMatchObject({
      id: pub,
      origin: 'corpus',
      context: true,
      context_basis: 'derived_viewport',
      context_box: { x: 2299, y: 0, w: 1673, h: 2219 },
      context_image: `${service}/2299,0,1673,2219/900,/0/default.jpg`,
      crop_editable: true,
    });
  });

  it('derives page_photo context for local crops exported without context_image when page.photo is hosted', async () => {
    const { db, objects, get } = setup();
    const { pagePhotoContextFor } = await import('../cropRecords');
    const photo = `/atlas/media/${'b'.repeat(64)}.webp`;
    const localBase = {
      origin: 'local',
      proxyable: true,
      context: true,
      crop_box: { x: 200, y: 300, w: 80, h: 100 },
      source_scale: [2, 2],
      context_box: null,
      context_image: null,
    };
    expect(pagePhotoContextFor(localBase, { photo, width: 1500, height: 2000 })).toEqual({
      context: true,
      context_box: { x: 0, y: 0, w: 3000, h: 4000 },
      context_image: photo,
      context_basis: 'page_photo',
    });
    expect(pagePhotoContextFor({ ...localBase, context: false }, { photo, width: 1500, height: 2000 })).toBeNull();
    expect(pagePhotoContextFor({ ...localBase, proxyable: false }, { photo, width: 1500, height: 2000 })).toBeNull();
    expect(pagePhotoContextFor(localBase, { photo: 'https://example.org/page.jpg', width: 1500, height: 2000 })).toBeNull();

    const p = nextPage(), cid = cropId(p, 0), pub = publicId(cid);
    objects.set(bundleKey(p, 1), gzipSync(JSON.stringify({
      key: `doc:p${p}`, book: 1, rev: 1,
      page: { width: 1500, height: 2000, photo },
      crops: [{
        slot: 0, id: `doc:p${p}:0`, label: 'あ', char: 'あ', code_point: 'U+3042',
        box: { x: 100, y: 150, w: 40, h: 50 },
        crop_box: { x: 200, y: 300, w: 80, h: 100 },
        source_scale: [2, 2],
        context: true, context_image: null, context_box: null,
        image: `/atlas/media/${'c'.repeat(64)}.webp`,
        image_sha256: hash, proxyable: true, licence: 'PD',
      }],
    })));
    db.exec(`INSERT INTO pages(id,key,book,rev,next_slot) VALUES(${p},'doc:p${p}',1,1,1);
      INSERT INTO crops(id,kind,book,char,production,category,style,state,quiz,shuffle,cut,revision)
      VALUES(${cid},0,1,1,1,1,1,0,1,42,0,0)`);

    const record = await (await get(`/atlas/characters/${pub}`)).json() as any;
    expect(record).toMatchObject({
      id: pub,
      context: true,
      context_basis: 'page_photo',
      context_box: { x: 0, y: 0, w: 3000, h: 4000 },
      context_image: photo,
      page_image: photo,
      page_box: { x: 0, y: 0, w: 3000, h: 4000 },
      crop_editable: true,
    });
  });

  it('attaches IIIF page_image and page_box for legacy crops on unhosted IIIF pages so the viewer can pan freely', async () => {
    const { db, objects, get } = setup();
    const service = 'https://iiif.dl.itc.u-tokyo.ac.jp/iiif/2/erilibsc%2FL000386%2FL000386_02.tif';
    const p = nextPage(), cid = cropId(p, 0), pub = publicId(cid);
    objects.set(bundleKey(p, 1), gzipSync(JSON.stringify({
      key: `hl:page${p}`, book: 1, rev: 1,
      page: { width: 5951, height: 4324, photo: null, service },
      crops: [{
        slot: 0, id: `hl:page${p}:0`, label: '山', char: '山', code_point: 'U+5C71',
        box: { x: 1385, y: 1798, w: 95, h: 75 },
        crop_box: { x: 1385, y: 1798, w: 95, h: 75 },
        source_scale: [1, 1],
        context: true,
        context_image: `/atlas/media/${'d'.repeat(64)}.webp`,
        context_box: { x: 1100, y: 1323, w: 665, h: 1025 },
        image: `/atlas/media/${'e'.repeat(64)}.webp`,
        image_sha256: hash, proxyable: true, licence: 'PD',
      }],
    })));
    db.exec(`INSERT INTO pages(id,key,book,rev,next_slot) VALUES(${p},'hl:page${p}',1,1,1);
      INSERT INTO crops(id,kind,book,char,production,category,style,state,quiz,shuffle,cut,revision)
      VALUES(${cid},0,1,1,1,1,1,0,1,43,0,0)`);

    const record = await (await get(`/atlas/characters/${pub}`)).json() as any;
    expect(record).toMatchObject({
      id: pub,
      page_image: `${service}/full/3000,/0/default.jpg`,
      page_box: { x: 0, y: 0, w: 5951, h: 4324 },
      crop_editable: true,
    });
  });

  it('exposes the holder\'s IIIF Image API region in page pixels, not the cached source pixels', async () => {
    const { iiifRegionFor } = await import('../cropRecords');
    expect(await iiifRegionFor({ box: { x: 10, y: 20, w: 30, h: 40 } }, { service: 'https://iiif.example/p' }))
      .toBe('https://iiif.example/p/10,20,30,40/30,/0/default.jpg');
    expect(await iiifRegionFor({
      box: { x: 100, y: 200, w: 300, h: 400 },
      crop_box: { x: 50, y: 100, w: 150, h: 200 },
      source_scale: [0.5, 0.5],
    }, { service: 'https://iiif.example/p' })).toBe('https://iiif.example/p/100,200,300,400/300,/0/default.jpg');
    expect(await iiifRegionFor({
      crop_box: { x: 50, y: 100, w: 150, h: 200 },
      source_scale: [0.5, 0.5],
    }, { service: 'https://iiif.example/p' })).toBe('https://iiif.example/p/100,200,300,400/300,/0/default.jpg');
    expect(await iiifRegionFor({ box: { x: 10, y: 20, w: 30, h: 40 }, source: { image_service: 'https://iiif.example/c' } }, null))
      .toBe('https://iiif.example/c/10,20,30,40/30,/0/default.jpg');
    expect(await iiifRegionFor({ box: { x: 10, y: 20, w: 30, h: 40 } }, { service: 'http://127.0.0.1/iiif' })).toBeNull();
    expect(await iiifRegionFor({ box: { x: 0, y: 0, w: 0, h: 10 } }, { service: 'https://iiif.example/p' })).toBeNull();
    expect(await iiifRegionFor({ box: { x: 10, y: 20, w: 30, h: 40 } }, { service: 'https://iiif.example/p/' }))
      .toBe('https://iiif.example/p/10,20,30,40/30,/0/default.jpg');
    edge.set(`https://glyphatlas.org/_iiif_info/${encodeURIComponent('https://iiif.example/large')}`,
      Response.json({ width: 1600, height: 1200 }));
    expect(await iiifRegionFor(
      { box: { x: 50, y: 100, w: 25, h: 40 } },
      { service: 'https://iiif.example/large', width: 800, height: 600 },
    )).toBe('https://iiif.example/large/100,200,50,80/50,/0/default.jpg');
  });

  it('derives page_photo context and page_image for corpus crops from v3/corpus-pages hosted photo', async () => {
    const { db, objects, get } = setup();
    const corpusPage = nextPage(), gid = cropId(corpusPage, 0), pub = publicId(gid);
    const photo = `/atlas/media/${'f'.repeat(64)}.webp`;
    const corpusPageKey = `jiyun-hosted:${corpusPage}`;
    const docKey = `jiyun-hosted-doc-${corpusPage}`;
    const corpusDoc = {
      id: `hng:${corpusPage}:0`,
      unit_id: `hng:${corpusPage}:0`,
      char: '山',
      label: '山',
      code_point: 'U+5C71',
      box: { x: 400, y: 500, w: 80, h: 90 },
      crop_box: { x: 400, y: 500, w: 80, h: 90 },
      context_box: null,
      context_image: null,
      context_basis: 'page_photo',
      image: `/atlas/media/${'1'.repeat(64)}.webp`,
      source: { corpus: 'hng', document_id: docKey, page_id: corpusPageKey },
      source_revision: 'rev-jiyun',
      proxyable: true,
      licence: 'PD',
    };
    const packed = new TextEncoder().encode(JSON.stringify(corpusDoc));
    objects.set('packs/jiyun-ctx', packed);
    objects.set(bundleKey(corpusPage, 1), gzipSync(JSON.stringify({
      key: `corpus:jiyun:${corpusPage}`, book: 2, rev: 1, page: null,
      crops: [{ slot: 0, id: corpusDoc.id, label: '山', record_place: ['packs/jiyun-ctx', 0, packed.length] }],
    })));
    objects.set(corpusMapKey(corpusPageShard(corpusPageKey)), gzipSync(JSON.stringify({ [corpusPageKey]: docKey })));
    objects.set(corpusBookKey(docKey), gzipSync(JSON.stringify({
      document: docKey, title: '集韻託管測試',
      pages: [{ id: corpusPageKey, seq: 0, page_number: 1, width: 2400, height: 3000, service: null, photo, source_url: null, units: [] }],
    })));
    db.exec(`INSERT INTO pages(id,key,book,rev,next_slot) VALUES(${corpusPage},'corpus:jiyun:${corpusPage}',2,1,1);
      INSERT INTO crops(id,kind,book,char,production,category,style,state,quiz,shuffle,cut,revision)
      VALUES(${gid},1,2,6,2,NULL,0,0,1,11,0,0)`);

    const record = await (await get(`/atlas/characters/${pub}`)).json() as any;
    expect(record).toMatchObject({
      id: pub,
      origin: 'corpus',
      page_id: corpusPageKey,
      page_number: 1,
      context: true,
      context_basis: 'page_photo',
      context_box: { x: 0, y: 0, w: 2400, h: 3000 },
      context_image: photo,
      page_image: photo,
      page_box: { x: 0, y: 0, w: 2400, h: 3000 },
      crop_editable: true,
    });
  });

  it('redirects an old text id and a retired crop to the crop\'s public id, and answers 404 for a candidate or nothing', async () => {
    const { get, ids, text } = setup();
    const moved = await get(`/atlas/characters/${encodeURIComponent(text.a)}`);
    expect([moved.status, moved.headers.get('location')]).toEqual([302, `https://glyphatlas.org/atlas/characters/${publicId(ids.a)}`]);
    expect((await get(`/atlas/characters/${publicId(ids.r)}/versions`)).headers.get('location'))
      .toBe(`https://glyphatlas.org/atlas/characters/${publicId(ids.a)}/versions`);
    const corpusMoved = await get(`/atlas/characters/${encodeURIComponent(text.glyph)}`);
    expect([corpusMoved.status, corpusMoved.headers.get('location')]).toEqual([302, `https://glyphatlas.org/atlas/characters/${publicId(ids.glyph)}`]);
    for (const id of [publicId(ids.x), 'zzzzzz', 'hk:none', '%E0'])
      expect(await (await get(`/atlas/characters/${id}`)).json()).toEqual({ detail: 'This character is not in the published collection.' });
  });

  it('gives the claims port the version and cut a claim is checked against', async () => {
    const { env, ids, text } = setup();
    expect(await cropVersionNow(env, ids.a)).toEqual({ cut: 1, version: `${publicId(ids.a)}@${hash}@10,10,20,30`, text: text.a, kind: 0 });
    expect((await cropVersionNow(env, ids.d))?.cut).toBe(1);
    expect(await cropVersionNow(env, ids.x)).toBeNull();
  });
});

describe('a crop\'s versions', () => {
  it('lists its earlier cuts, then the one it has now', async () => {
    const { get, ids, book } = setup();
    const pub = publicId(ids.a);
    expect(await (await get(`/atlas/characters/${pub}/versions`)).json()).toEqual({ id: pub, current: `${pub}@${hash}@10,10,20,30`, versions: [
      { id: `${pub}@${other}@5,10,20,30`, pixels: other, box: '5,10,20,30', document: book, image: '/atlas/media/old.webp', at: '2026-10-03T15:27:32.712Z' },
      { id: `${pub}@${'c'.repeat(64)}@10,10,20,30`, pixels: 'c'.repeat(64), box: '10,10,20,30', document: book, image: '/atlas/media/enc.webp', at: '2026-10-05T00:00:00.000Z' },
      { id: `${pub}@${hash}@10,10,20,30`, pixels: hash, box: '10,10,20,30', document: book, image: '/atlas/media/19968.webp', at: '2026-10-13T16:53:07.985Z' }] });
  });
  it('lists a pending redraw after the cut it was drawn on, dated by its review', async () => {
    const { get, ids } = setup();
    const pub = publicId(ids.d), body = await (await get(`/atlas/characters/${pub}/versions`)).json() as any;
    expect(body.current).toBe(`${pub}@${hash}@101,11,22,33`);
    expect(body.versions.map((v: any) => [v.id, v.at])).toEqual([[`${pub}@${hash}@100,10,20,30`, '2026-10-01T00:00:00.000Z'],
      [`${pub}@${hash}@101,11,22,33`, new Date(1760000000000).toISOString()]]);
    // A citation of the cut before the redraw still resolves.
    const [cited] = await (await get(`/atlas/cite/crop/${pub}?v=${versionToken(pub, `${pub}@${hash}@100,10,20,30`)}`)).json() as any[];
    expect(cited.version).toBe(versionToken(pub, `${pub}@${hash}@100,10,20,30`));
  });
});

describe('a crop\'s citation', () => {
  it('cites the current version, an earlier one by its new token or one issued under the old text id', async () => {
    const { get, ids, text } = setup();
    const pub = publicId(ids.a);
    const current = versionToken(pub, `${pub}@${hash}@10,10,20,30`)!, earlier = `${pub}@${other}@5,10,20,30`;
    const response = await get(`/atlas/cite/crop/${pub}`);
    expect([response.status, response.headers.get('access-control-allow-origin'), response.headers.get('cache-control')]).toEqual([200, '*', 'no-cache']);
    const [item] = await response.json() as any[];
    expect([item.version, item.URL, item.title]).toEqual([current, `https://glyphatlas.org/crop/${pub}?v=${current}`, '一']);
    const [first] = await (await get(`/atlas/cite/crop/${pub}?v=${versionToken(pub, earlier)}`)).json() as any[];
    expect([first.version, first.title]).toEqual([versionToken(pub, earlier), pub]);
    const issued = versionToken(text.a, cropVersion(text.a, { image_sha256: other, box: { x: 5, y: 10, w: 20, h: 30 } }))!;
    const [again] = await (await get(`/atlas/cite/crop/${pub}?v=${issued}`)).json() as any[];
    expect(again.version).toBe(versionToken(pub, earlier));
    expect((await get(`/atlas/cite/crop/${pub}?v=zzzzzz`)).status).toBe(404);
    expect((await get(`/atlas/cite/crop/${pub}?v=2c9afc05d11e-1`)).status).toBe(422);
    expect(await (await get(`/atlas/cite/crop/${pub}?format=bibtex`)).text()).toStartWith(`@misc{glyphatlas-一-${current},`);
    const moved = await get(`/atlas/cite/crop/${encodeURIComponent(text.a)}?v=${issued}`);
    expect([moved.status, moved.headers.get('location'), moved.headers.get('access-control-allow-origin')])
      .toEqual([302, `https://glyphatlas.org/atlas/cite/crop/${pub}?v=${issued}`, '*']);
  });
});

describe('a crop\'s line', () => {
  it('reads its neighbours in reading order, as the review path judges them', async () => {
    const { get, ids } = setup();
    const body = await (await get(`/atlas/characters/${publicId(ids.b)}/line`)).json() as any;
    expect(body.id).toBe(publicId(ids.b));
    expect(body.items.map((i: any) => [i.offset, i.label, i.state, i.issue])).toEqual([[-1, '一', 'pending', null], [0, '二', 'flagged', 'crop'],
      [1, 'ム', 'checked', null], [2, '四', 'pending', null]]);
    expect(body.items[3].revision).toBe(1);
    expect(body.items[0]).toEqual({ id: publicId(ids.a), offset: -1, label: '一', image: '/atlas/media/19968.webp', revision: 0, image_sha256: hash,
      crop_version: `${publicId(ids.a)}@${hash}@10,10,20,30`, box: { x: 10, y: 10, w: 20, h: 30 }, state: 'pending', issue: null, tone: '#c7b9a2', image_size: [20, 30] });
    // A neighbour's version is its own record's, a box redrawn and not yet cut included.
    for (const [item, id] of [[body.items[0], ids.a], [body.items[3], ids.d]]) expect(item.crop_version).toBe((await (await get(`/atlas/characters/${publicId(id)}`)).json() as any).crop_version);
    expect(body.items[0].box_pending).toBeUndefined();
    expect(body.items[3]).toMatchObject({
      box: { x: 101, y: 11, w: 22, h: 33 },
      box_pending: true,
      context_image: '/atlas/media/ctx.webp',
      context_box: { x: 0, y: 0, w: 400, h: 400 },
    });
  });
  it('reaches as far as it is asked, within the longest run', async () => {
    const { get, ids } = setup();
    const line = async (reach: string) => await (await get(`/atlas/characters/${publicId(ids.b)}/line?reach=${reach}`)).json() as any;
    expect((await line('1')).items.map((i: any) => i.offset)).toEqual([-1, 0, 1]);
    for (const [asked, reach] of [['99', 11], ['0', 4], ['x', 4], ['-3', 4]]) expect((await line(asked as string)).reach).toBe(reach);
  });
  it('is empty for a crop with no neighbour or no crop, and redirects an old id', async () => {
    const { get, ids, text } = setup();
    expect(await (await get(`/atlas/characters/${publicId(ids.glyph)}/line`)).json()).toEqual({ id: publicId(ids.glyph), reach: 4, items: [] });
    expect(await (await get('/atlas/characters/zzzzzz/line')).json()).toEqual({ id: 'zzzzzz', reach: 4, items: [] });
    expect((await get(`/atlas/characters/${encodeURIComponent(text.a)}/line`)).status).toBe(302);
  });
});

describe('a source page', () => {
  it('holds its collected crops in the record\'s order, as the site has them now', async () => {
    const { db, get, ids, pageKey, book } = setup();
    db.exec(`INSERT INTO crop_damage VALUES(1,${ids.c},1,'clear',0,0,1),(2,${ids.a},1,'mark',0,1,1)`);
    const view = await (await get(`/atlas/pages/${encodeURIComponent(pageKey)}`)).json() as any;
    expect(view.units.map((u: any) => [u.id, u.character, u.state])).toEqual([[publicId(ids.c), 'ム', 'checked'], [publicId(ids.a), '一', 'pending'],
      [publicId(ids.b), '二', 'flagged']]);
    expect(view.units.map((u: any) => u.insect_damage)).toEqual([false, true, undefined]);
    expect(view.units.map((u: any) => u.source_damage)).toEqual([damage, undefined, undefined]);
    expect(view.units.map((u: any) => u.role)).toEqual(['gloss', undefined, undefined]);
    expect(view.units[2]).toMatchObject({ issue: 'crop', box: { x: 40, y: 10, w: 20, h: 30 }, line_id: `${book}:4:L1`, code_point: null });
    expect(view).toMatchObject({ id: pageKey, document_id: book, document_title: 'Book', seq: 4, previous: `${book}:3`, next: null, drawable: true,
      image_url: 'https://x.org/iiif/p/full/400,/0/default.jpg' });
    expect(view.crops).toBeUndefined();
  });
  it('returns ranked_ids whenever a saved custom page order exists, even on non-mixed pages', async () => {
    const { db, get, ids, pageKey, book } = setup();
    const ranked = [publicId(ids.b), publicId(ids.a)];
    db.exec(`INSERT INTO page_order(page_key, document_id, crop_ids, actor, user, revision, updated_at)
      VALUES('${pageKey}', '${book}', '${JSON.stringify(ranked)}', 1, 'u1', 2, 1700000000)`);
    const view = await (await get(`/atlas/pages/${encodeURIComponent(pageKey)}`)).json() as any;
    expect(view.mixed).toBeUndefined();
    expect(view.order_custom).toBe(true);
    expect(view.order_revision).toBe(2);
    expect(view.ranked_ids).toEqual(ranked);
    expect(view.units.map((u: any) => u.id)).toEqual([publicId(ids.b), publicId(ids.a), publicId(ids.c)]);
  });
  it('attaches pending preview bounds only for redrawn units on collected and corpus pages', () => {
    const photo = `/atlas/media/${'b'.repeat(64)}.webp`;
    const facts = { id: 'doc:p1', document: 'doc', title: 'Book', page_number: 1, width: 1000, height: 1000, service: null, photo, crops: [] };
    const pendingCollected = {
      row: { id: 2 ** 24 + 1, state: 'pending', revision: 1, char: '一', rev: 1, x: 120, y: 120, w: 40, h: 50, issue: null, insect_damage: null, insect_damage_revision: null },
      entry: { id: 'u1', image: '/atlas/media/old1.webp', box: { x: 100, y: 100, w: 40, h: 50 }, crop_box: { x: 100, y: 100, w: 40, h: 50 }, context_image: '/atlas/media/ctx1.webp', context_box: { x: 50, y: 50, w: 200, h: 200 } },
    };
    const pendingCorpus = {
      row: { id: 2 ** 24 + 2, state: 'checked', revision: 1, char: '二', rev: 1, x: 500, y: 500, w: 60, h: 70, issue: null, insect_damage: null, insect_damage_revision: null },
      entry: { id: 'u2', image: '/atlas/media/old2.webp', box: { x: 400, y: 400, w: 60, h: 70 } },
    };
    const untouched = {
      row: { id: 2 ** 24 + 3, state: 'pending', revision: 0, char: '三', rev: 1, x: null, y: null, w: null, h: null, issue: null, insect_damage: null, insect_damage_revision: null },
      entry: { id: 'u3', image: '/atlas/media/old3.webp', box: { x: 10, y: 10, w: 20, h: 20 }, context_image: '/atlas/media/ctx3.webp', context_box: { x: 0, y: 0, w: 100, h: 100 } },
    };
    const view = pageView(facts, [pendingCollected, pendingCorpus, untouched]);
    expect(view.units[0]).toMatchObject({ box: { x: 120, y: 120, w: 40, h: 50 }, box_pending: true, context_image: '/atlas/media/ctx1.webp', context_box: { x: 50, y: 50, w: 200, h: 200 } });
    expect(view.units[1]).toMatchObject({ box: { x: 500, y: 500, w: 60, h: 70 }, box_pending: true, page_image: photo, page_box: { x: 0, y: 0, w: 1000, h: 1000 } });
    expect(view.units[2].box_pending).toBeUndefined();
    expect(view.units[2].context_image).toBeUndefined();
    expect(view.units[2].page_image).toBeUndefined();
  });
  it('omits crops retired as blank or removed on the page view while keeping other flagged crops (#2084, #3161)', async () => {
    const { get, db, ids, pageKey } = setup();
    // Flag crop b with issue=blank; crop b should disappear from /atlas/pages/:key.
    db.exec(`INSERT OR IGNORE INTO codes(field,code,key) VALUES('issue',3,'blank'),('issue',7,'removed');
      UPDATE events SET issue=3, kept_issue=NULL WHERE crop=${ids.b}`);
    const blankView = await (await get(`/atlas/pages/${encodeURIComponent(pageKey)}`)).json() as any;
    expect(blankView.units.map((u: any) => u.id)).toEqual([publicId(ids.c), publicId(ids.a)]);
    // Flag crop b with issue=removed (page-editor box removal); crop b should also disappear.
    db.exec(`UPDATE events SET issue=7, kept_issue=NULL WHERE crop=${ids.b}`);
    const removedView = await (await get(`/atlas/pages/${encodeURIComponent(pageKey)}`)).json() as any;
    expect(removedView.units.map((u: any) => u.id)).toEqual([publicId(ids.c), publicId(ids.a)]);
  });
  it('prioritizes the site\'s own hosted copy and falls back to IIIF service when absent', () => {
    const facts = { id: 'codh-tensho:TE00039:p017', document: 'codh-tensho:TE00039', title: '說文解字', page_number: 17, width: 4110, height: 3440,
      service: null, crops: [] };
    const photo = `/atlas/media/${'a'.repeat(64)}.webp`;
    const view = pageView({ ...facts, photo }, []);
    expect([view.image_url, view.service, view.photo]).toEqual([photo, null, undefined]);
    expect(pageView(facts, []).image_url).toBeNull();
    // Hosted photo takes priority over IIIF service while preserving `service`; invalid photo falls back to IIIF.
    const both = pageView({ ...facts, photo, service: 'https://x.org/iiif/p' }, []);
    expect([both.image_url, both.service]).toEqual([photo, 'https://x.org/iiif/p']);
    expect(pageView({ ...facts, photo: 'https://elsewhere.example/p.jpg', service: 'https://x.org/iiif/p' }, []).image_url).toBe('https://x.org/iiif/p/full/3000,/0/default.jpg');
    // The longer side alone is named, never beyond the image's own size; without a size, a box to fit.
    expect(pageView({ ...facts, width: 1200, height: 2000, service: 'https://x.org/iiif/p' }, []).image_url).toBe('https://x.org/iiif/p/full/,2000/0/default.jpg');
    expect(pageView({ ...facts, width: null, height: null, service: 'https://x.org/iiif/p' }, []).image_url).toBe('https://x.org/iiif/p/full/!3000,3000/0/default.jpg');
    expect(pageView({ ...facts, photo: 'https://elsewhere.example/p.jpg' }, []).image_url).toBeNull();
    // A linked holder page image is shown when neither our copy nor a service exists, and only over HTTPS.
    const linked = 'https://blob.open-guji.example/sha256/aa/page.png';
    expect(pageView({ ...facts, service: null, link: linked }, []).image_url).toBe(linked);
    expect(pageView({ ...facts, photo, service: null, link: linked }, []).image_url).toBe(photo);
    expect(pageView({ ...facts, service: 'https://x.org/iiif/p', link: linked }, []).image_url).toBe('https://x.org/iiif/p/full/3000,/0/default.jpg');
    expect(pageView({ ...facts, service: null, link: 'http://blob.open-guji.example/page.png' }, []).image_url).toBeNull();
  });
  it('says where the page can be opened at its source, and when its book was made', async () => {
    const { get, pageKey, book } = setup();
    const view = await (await get(`/atlas/pages/${encodeURIComponent(pageKey)}`)).json() as any;
    expect(view).toMatchObject({ manifest: 'https://x.org/iiif/m.json', canvas: 'https://x.org/iiif/c5', canvas_index: 4,
      catalogue_url: 'https://x.org/record', honkoku_url: `https://app.honkoku.org/transcription/${book.slice(3)}/5`,
      dating: { witness: { kind: 'copied', start: 1790, label: '1790' } } });
    expect(view.dates.map((d: any) => d.id)).toEqual(['d1']);
  });
  it('answers 404 for a page it does not hold, or one with no page record', async () => {
    const { get, objects } = setup();
    objects.set(corpusMapKey(corpusPageShard('constructor')), gzipSync(JSON.stringify({})));
    expect((await get('/atlas/pages/nope')).status).toBe(404);
    expect((await get('/atlas/pages/constructor')).status).toBe(404);
    expect((await get('/atlas/pages/corpus:codh:x:0')).status).toBe(404);
  });
  it('serves the original page and retries an unreadable archive on the next visit', async () => {
    const { get, objects, book, pageKey } = setup();
    const key = `v3/mixed-pages/${book}.json.gz`;
    const url = '/atlas/pages/' + encodeURIComponent(pageKey);
    objects.set(key, new Uint8Array([0]));
    const first = await get(url);
    expect(first.status).toBe(200);
    expect((await first.json() as any).units).toHaveLength(3);
    expect([...edge.keys()].some(key => key.includes('/atlas/pages/') || key.includes('mixed-pages'))).toBe(false);
    objects.set(key, gzipSync(JSON.stringify({ document: book, pages: {} })));
    expect((await get(url)).status).toBe(200);
    expect([...edge.keys()].some(key => key.includes('mixed-pages'))).toBe(true);
  });
  it('retries a failed storage revision check without caching the partial page', async () => {
    const { get, db, objects, book, pageKey } = setup();
    const page = nextPage(), id = cropId(page, 0);
    db.exec(`INSERT INTO pages(id,key,book,rev) VALUES(${page},'corpus:retry:0',1,2);
      INSERT INTO crops(id,kind,book,state,quiz,shuffle) VALUES(${id},1,1,0,1,11);`);
    const place = ['packs/check', 1, 2];
    objects.set(`v3/mixed-pages/${book}.json.gz`, gzipSync(JSON.stringify({
      document: book, pages: { [pageKey]: [{ id, place, cut: 0, rev: 1, box: { x: 20, y: 40, w: 25, h: 25 } }] },
    })));
    const url = '/atlas/pages/' + encodeURIComponent(pageKey);
    for (const corrupt of [false, true]) {
      if (corrupt) objects.set(bundleKey(page, 2), new Uint8Array([1]));
      expect((await (await get(url)).json() as any).units).toHaveLength(3);
      expect([...edge.keys()].some(key => key.includes('/atlas/pages/'))).toBe(false);
    }
    objects.set(bundleKey(page, 2), gzipSync(JSON.stringify({ key: 'corpus:retry:0', book: 1, rev: 2,
      crops: [{ id: 'old', slot: 0, record_place: place }] })));
    expect((await (await get(url)).json() as any).units.at(-1).id).toBe(publicId(id));
    expect([...edge.keys()].some(key => key.includes('/atlas/pages/'))).toBe(true);
  });
  it('combines a scan with its live corpus cuts while retaining the scan and the reviewed boxes', async () => {
    const { get, db, objects, book, pageKey, ids } = setup();
    const id = cropId(nextPage(), 1), image = '/atlas/media/' + 'c'.repeat(64) + '.webp';
    db.exec(`INSERT INTO pages(id,key,book,rev) VALUES(${Math.floor(id / 2 ** 24)},'corpus:mixed:0',1,2);
      INSERT INTO crops(id,kind,book,char,production,state,quiz,shuffle,cut,revision)
      VALUES(${id},1,1,5,2,1,1,10,0,1);
      INSERT INTO reviews(crop,gen,at,state,x,y,w,h) VALUES(${id},1,1,1,131,50,35,35);`);
    const item = { id, cut: 0, rev: 2, image, box: { x: 130, y: 50, w: 35, h: 35 }, role: 'headword', source_damage: damage };
    objects.set(`v3/mixed-pages/${book}.json.gz`, gzipSync(JSON.stringify({
      document: book, pages: { [pageKey]: [
        { ...item, cut: 9 }, { ...item, rev: 1, image: null }, item, item, { ...item, id: ids.a }, { ...item, id: ids.glyph }, { ...item, id: 1 },
      ] },
    })));
    const view = await (await get('/atlas/pages/' + encodeURIComponent(pageKey))).json() as any;
    expect(view.units.map((u: any) => u.id)).toEqual([ids.c, ids.a, ids.b, id].map(publicId));
    expect(view.units.at(-1)).toMatchObject({ character: '四', image, role: 'headword', source_damage: damage,
      box: { x: 131, y: 50, w: 35, h: 35 } });
    expect(view.image_url).toContain('https://x.org/iiif/p/full/');
  });
  it('serves a corpus page from v3/corpus-pages with IIIF image_url and live D1 crop state', async () => {
    const { get, objects, ids, db } = setup();
    const corpusPageKey = 'codh:x:p1';
    objects.set(corpusMapKey(corpusPageShard(corpusPageKey)), gzipSync(JSON.stringify({ [corpusPageKey]: 'codh:x' })));
    objects.set(corpusBookKey('codh:x'), gzipSync(JSON.stringify({
      document: 'codh:x',
      title: 'Corpus Test',
      holder: 'CODH',
      licence: 'CC-BY-SA',
      pages: [{
        id: 'codh:x:p0',
        seq: 0,
        page_number: 1,
        width: 2400,
        height: 3600,
        service: 'https://codh.example/iiif/p0',
        source_url: null,
        units: [],
      }, {
        id: corpusPageKey,
        seq: 1,
        page_number: 2,
        width: 2400,
        height: 3600,
        service: 'https://codh.example/iiif/p1',
        source_url: 'https://codh.example/canvas/1',
        units: [[ids.glyph, 100, 200, 50, 60, 'l-corpus', 'gloss', damage]],
      }, {
        id: 'codh:x:p2',
        seq: 2,
        page_number: 3,
        width: 2400,
        height: 3600,
        service: 'https://codh.example/iiif/p2',
        source_url: null,
        units: [],
      }],
    })));
    const res = await get(`/atlas/pages/${encodeURIComponent(corpusPageKey)}`);
    expect(res.status).toBe(200);
    const view = await res.json() as any;
    expect(view).toMatchObject({
      id: corpusPageKey,
      document_id: 'codh:x',
      document_title: 'Corpus Test',
      seq: 1,
      previous: 'codh:x:p0',
      next: 'codh:x:p2',
      holder: 'CODH',
      licence: 'CC-BY-SA',
      image_url: 'https://codh.example/iiif/p1/full/,3000/0/default.jpg',
    });
    expect(view.units).toEqual([expect.objectContaining({
      id: publicId(ids.glyph),
      line_id: 'l-corpus', role: 'gloss', source_damage: damage,
      box: { x: 100, y: 200, w: 50, h: 60 },
    })]);
    const plan = (db.query(`EXPLAIN QUERY PLAN ${listedCorpusCropsQuery()}`).all(JSON.stringify([ids.glyph])) as { detail: string }[])
      .map(r => r.detail).join(' | ');
    expect(plan).toContain('SEARCH c USING INTEGER PRIMARY KEY');
    expect(plan).not.toMatch(/SCAN c\b/);
  });
  it('serves a non-IIIF corpus page with a hosted photo, and returns image_url: null when neither is valid', async () => {
    const { get, objects, ids } = setup();
    const hostedKey = 'nlc:book:p1', plainKey = 'nlc:book:p2', badPhotoKey = 'nlc:book:p3';
    const hostedMedia = `/atlas/media/${'c'.repeat(64)}.webp`;
    for (const key of [hostedKey, plainKey, badPhotoKey]) {
      const shard = corpusPageShard(key);
      const prev = objects.has(corpusMapKey(shard))
        ? JSON.parse(Bun.gunzipSync(objects.get(corpusMapKey(shard))!).toString())
        : {};
      objects.set(corpusMapKey(shard), gzipSync(JSON.stringify({ ...prev, [key]: 'nlc:book' })));
    }
    objects.set(corpusBookKey('nlc:book'), gzipSync(JSON.stringify({
      document: 'nlc:book',
      title: 'NLC Hosted Test',
      holder: 'NLC',
      licence: 'PD',
      pages: [{
        id: hostedKey,
        seq: 0,
        page_number: 1,
        width: 2400,
        height: 3600,
        service: null,
        photo: hostedMedia,
        source_url: 'https://nlc.example/p1',
        units: [[ids.glyph, 10, 20, 30, 40, 'l-nlc']],
      }, {
        id: plainKey,
        seq: 1,
        page_number: 2,
        width: 2400,
        height: 3600,
        service: null,
        source_url: null,
        units: [],
      }, {
        id: badPhotoKey,
        seq: 2,
        page_number: 3,
        width: 2400,
        height: 3600,
        service: null,
        photo: 'https://evil.example/scan.jpg',
        source_url: null,
        units: [],
      }],
    })));

    const hostedRes = await get(`/atlas/pages/${encodeURIComponent(hostedKey)}`);
    expect(hostedRes.status).toBe(200);
    expect(await hostedRes.json()).toMatchObject({
      id: hostedKey,
      document_id: 'nlc:book',
      service: null,
      image_url: hostedMedia,
      previous: null,
      next: plainKey,
    });

    const plainRes = await get(`/atlas/pages/${encodeURIComponent(plainKey)}`);
    expect(plainRes.status).toBe(200);
    expect(await plainRes.json()).toMatchObject({
      id: plainKey,
      document_id: 'nlc:book',
      service: null,
      image_url: null,
      previous: hostedKey,
      next: badPhotoKey,
    });

    const badRes = await get(`/atlas/pages/${encodeURIComponent(badPhotoKey)}`);
    expect(badRes.status).toBe(200);
    expect(await badRes.json()).toMatchObject({
      id: badPhotoKey,
      document_id: 'nlc:book',
      service: null,
      image_url: null,
    });
  });
  it('serves a corpus page whose holder image is linked, and rejects a non-HTTPS link', async () => {
    const { get, objects } = setup();
    const linkedKey = 'open-guji:linked:p1', badLinkKey = 'open-guji:linked:p2';
    const link = 'https://blob.open-guji.example/sha256/aa/page.png';
    for (const key of [linkedKey, badLinkKey]) {
      const shard = corpusPageShard(key);
      const prev = objects.has(corpusMapKey(shard))
        ? JSON.parse(Bun.gunzipSync(objects.get(corpusMapKey(shard))!).toString())
        : {};
      objects.set(corpusMapKey(shard), gzipSync(JSON.stringify({ ...prev, [key]: 'open-guji:linked' })));
    }
    objects.set(corpusBookKey('open-guji:linked'), gzipSync(JSON.stringify({
      document: 'open-guji:linked',
      title: 'Linked Holder Page',
      holder: 'Holder',
      licence: 'PD',
      pages: [{
        id: linkedKey,
        seq: 0,
        page_number: 1,
        width: 2801,
        height: 2343,
        service: null,
        link,
        source_url: 'https://data.openguji.example/canvas/1',
        units: [],
      }, {
        id: badLinkKey,
        seq: 1,
        page_number: 2,
        width: 2801,
        height: 2343,
        service: null,
        link: 'http://blob.open-guji.example/sha256/bb/page.png',
        source_url: null,
        units: [],
      }],
    })));

    const linkedRes = await get(`/atlas/pages/${encodeURIComponent(linkedKey)}`);
    expect(linkedRes.status).toBe(200);
    expect(await linkedRes.json()).toMatchObject({
      id: linkedKey,
      document_id: 'open-guji:linked',
      service: null,
      image_url: link,
      source_url: 'https://data.openguji.example/canvas/1',
      next: badLinkKey,
    });

    const badRes = await get(`/atlas/pages/${encodeURIComponent(badLinkKey)}`);
    expect(badRes.status).toBe(200);
    expect(await badRes.json()).toMatchObject({
      id: badLinkKey,
      document_id: 'open-guji:linked',
      service: null,
      image_url: null,
    });
  });
});

describe('a crop\'s model votes', () => {
  it('are answered for the pixels the crop holds now, with their engines named', async () => {
    const { get, ids } = setup();
    const pub = publicId(ids.a), q = `?revision=0&image_sha256=${hash}`;
    expect(await (await get(`/atlas/characters/${pub}/suggestions${q}`)).json()).toEqual({ status: 'ready',
      engines: [{ name: 'NDLkotenOCR', sha256: 'fd75' }], verified: false, candidates: [{ text: '一', score: 0.9, engine: 'NDLkotenOCR' }], votes: [] });
    expect(await (await get(`/atlas/characters/${pub}/suggestions/context${q}`)).json()).toEqual({ status: 'ready', basis: 'transcription',
      line_id: 'l', anchor: 1, source_text: '一', candidates: [{ text: '一', engine: 'Nearby transcription', offset: 0, before: '', after: '二' }] });
    expect(await (await get(`/atlas/characters/${pub}/suggestions${q}&include=context`)).json()).toEqual({ status: 'ready',
      engines: [{ name: 'NDLkotenOCR', sha256: 'fd75' }], verified: false, candidates: [{ text: '一', score: 0.9, engine: 'NDLkotenOCR' }], votes: [],
      context: { status: 'ready', basis: 'transcription', line_id: 'l', anchor: 1, source_text: '一',
        candidates: [{ text: '一', engine: 'Nearby transcription', offset: 0, before: '', after: '二' }] } });
    expect((await get(`/atlas/characters/${pub}/suggestions?revision=1&image_sha256=${hash}`)).status).toBe(409);
    // A marked crop is asked for at its revision before the mark, or after it.
    for (const revision of [1, 2]) expect((await get(`/atlas/characters/${publicId(ids.d)}/suggestions?revision=${revision}&image_sha256=${hash}`)).status).toBe(200);
    expect((await get(`/atlas/characters/${publicId(ids.d)}/suggestions?revision=0&image_sha256=${hash}`)).status).toBe(409);
    expect(await (await get(`/atlas/characters/${publicId(ids.b)}/suggestions?revision=2&image_sha256=${hash}`)).json())
      .toEqual({ status: 'unavailable', candidates: [] });
  });
  it('are asked for by the pixels a crop or a corpus glyph holds', () => {
    expect(samePixels(new URLSearchParams({ image_sha256: hash }), 'local', { image_sha256: hash })).toBe(true);
    expect(samePixels(new URLSearchParams({ image: '/i.webp' }), 'local', { image_sha256: null, image: '/i.webp' })).toBe(true);
    expect(samePixels(new URLSearchParams({ source_revision: 'r1' }), 'corpus', { source_revision: 'r2' })).toBe(false);
  });
});

describe('a visual group sample\'s image', () => {
  it('redirects to the crop\'s image', async () => {
    const { get, ids } = setup();
    const response = await get(`/layers/visual-groups/samples/${publicId(ids.glyph)}/image`);
    expect([response.status, response.headers.get('location')]).toEqual([302, 'https://glyphatlas.org/atlas/media/glyph.webp']);
  });
});

describe('the crop routes\' queries', () => {
  // Only json_each and the recursive walk's own steps may be scanned; every table is read by a key.
  const plan = (db: Database, sql: string, ...args: unknown[]) => {
    const q = db.query(`EXPLAIN QUERY PLAN ${sql}`);
    const rows = (q.all(...(args as any[])) as { detail: string }[]).map(r => r.detail); q.finalize();
    return rows.filter(d => /TEMP B-TREE FOR (?!ORDER BY.*events)|AUTOMATIC/.test(d) || (/^SCAN /.test(d) && !/^SCAN (j|json_each|CONSTANT ROW|ahead|behind|a|b)\b/.test(d)));
  };
  it('read keys only', () => {
    const { db, runs } = setup();
    expect(plan(db, recordQuery(), 1)).toEqual([]);
    expect(plan(db, listedCropsQuery(), '[1]')).toEqual([]);
    expect(plan(db, cropSlotsQuery(), '[1]', 'has_form')).toEqual([]);
    expect(plan(db, cropSlotsQuery(3), '[1]', 'read_as', 'bears_ruby', 'bears_left_ruby')).toEqual([]);
    expect(plan(db, cropSlotsQuery(ALL_PANEL_PREDICATES.length), '[1]', ...ALL_PANEL_PREDICATES)).toEqual([]);
    expect(plan(db, formNamesQuery(), '[]')).toEqual([]);
    expect(plan(db, wordNamesQuery(), '[]')).toEqual([]);
    expect(plan(db, wordMethodsQuery(), '[]')).toEqual([]);
    expect(plan(db, bookDatesQuery(), 'b')).toEqual([]);
    expect(plan(db, prevCropsQuery(), 10, 0)).toEqual([]);
    expect(plan(db, nextCropsQuery(), 10, 100)).toEqual([]);
    // A book's few date claims are sorted by predicate after the subject's range is read.
    expect(plan(db, dateClaimsQuery(), 'b')).toEqual(['USE TEMP B-TREE FOR LAST TERM OF ORDER BY']);
    expect(plan(runs, lineQuery(), 1)).toEqual([]);
    const line = (runs.query(`EXPLAIN QUERY PLAN ${lineQuery()}`).all(1) as { detail: string }[]).map(r => r.detail).join('\n');
    expect(line).toContain('run_first');
    expect(line).toContain('run_second');
  });

  it('batches a canonical crop read without a separate standing query', async () => {
    const { env, ids } = setup();
    let roundTrips = 0;
    const sqls: string[] = [];
    const base = env.ATLAS;
    const counted = {
      prepare(sql: string) {
        sqls.push(sql);
        const stmt = base.prepare(sql);
        return {
          bind(...args: unknown[]) {
            const bound = stmt.bind(...args);
            return {
              ...bound,
              first: (...a: unknown[]) => { roundTrips++; return bound.first(...a); },
              all: (...a: unknown[]) => { roundTrips++; return bound.all(...a); },
              run: (...a: unknown[]) => { roundTrips++; return bound.run(...a); },
              _raw: bound,
            };
          },
          first: (...a: unknown[]) => { roundTrips++; return stmt.first(...a); },
          all: (...a: unknown[]) => { roundTrips++; return stmt.all(...a); },
          run: (...a: unknown[]) => { roundTrips++; return stmt.run(...a); },
          _raw: stmt,
        };
      },
      batch(stmts: any[]) {
        roundTrips++;
        return base.batch(stmts.map(s => s._raw ?? s));
      },
    };
    const response = await worker.fetch(new Request(`https://glyphatlas.org/atlas/characters/${publicId(ids.b)}`), { ...env, ATLAS: counted } as any, { waitUntil() {} } as any);
    expect(response.status).toBe(200);
    // Batch 1: record + all panel slots + styles; Batch 2 (parallel with bundle): book dates.
    expect(roundTrips).toBe(2);
    expect(sqls.some(s => s.includes('AS live'))).toBe(false);
  });

  it('edge-caches canonical crop reads and reuses book dates across crops of the same book', async () => {
    const { env, ids } = setup();
    let roundTrips = 0;
    const base = env.ATLAS;
    const counted = {
      prepare(sql: string) {
        const stmt = base.prepare(sql);
        return {
          bind(...args: unknown[]) {
            const bound = stmt.bind(...args);
            return {
              ...bound,
              first: (...a: unknown[]) => { roundTrips++; return bound.first(...a); },
              all: (...a: unknown[]) => { roundTrips++; return bound.all(...a); },
              run: (...a: unknown[]) => { roundTrips++; return bound.run(...a); },
              _raw: bound,
            };
          },
          first: (...a: unknown[]) => { roundTrips++; return stmt.first(...a); },
          all: (...a: unknown[]) => { roundTrips++; return stmt.all(...a); },
          run: (...a: unknown[]) => { roundTrips++; return stmt.run(...a); },
          _raw: stmt,
        };
      },
      batch(stmts: any[]) {
        roundTrips++;
        return base.batch(stmts.map(s => s._raw ?? s));
      },
    };
    const waits: Promise<unknown>[] = [];
    const ctx = { waitUntil: (p: Promise<unknown>) => waits.push(p) } as any;
    const cachedEnv = { ...env, ATLAS: counted, CATALOGUE_LAG: '60' } as any;
    // First read of crop b: stamps (if cold) + batch 1 + bookDates batch.
    const r1 = await worker.fetch(new Request(`https://glyphatlas.org/atlas/characters/${publicId(ids.b)}`), cachedEnv, ctx);
    await Promise.all(waits.splice(0));
    expect(r1.status).toBe(200);
    // Second read of crop b: edge cache hit -> 0 D1 round-trips!
    roundTrips = 0;
    const r2 = await worker.fetch(new Request(`https://glyphatlas.org/atlas/characters/${publicId(ids.b)}`), cachedEnv, ctx);
    expect(r2.status).toBe(200);
    expect(roundTrips).toBe(0);
    // First read of crop c (same book, different crop, no claims): bookDates hit isolate cache -> only 1 D1 batch!
    roundTrips = 0;
    const r3 = await worker.fetch(new Request(`https://glyphatlas.org/atlas/characters/${publicId(ids.c)}`), cachedEnv, ctx);
    await Promise.all(waits.splice(0));
    expect(r3.status).toBe(200);
    expect(roundTrips).toBe(1);
  });

  it('hydrates corpus context_crops from record_place and excludes neighbors from other source pages', async () => {
    const { db, get, objects } = setup();
    const corpusBatch = nextPage();
    const [g0, g1, g2] = [0, 1, 2].map(slot => cropId(corpusBatch, slot));
    const rec0 = { id: `codh:${corpusBatch}:0`, unit_id: `codh:${corpusBatch}:0`, char: '一', label: '一', code_point: 'U+4E00',
      box: { x: 1, y: 2, w: 3, h: 4 }, image: '/atlas/media/c0.webp', tone: '#d0c4b0', image_size: [24, 28],
      source: { corpus: 'codh-full', document_id: 'codh:200014685', page_id: 'codh:200014685:p1', title: '南総里見八犬伝' },
      source_revision: 'r0', written_character: '一', identity_basis: 'normalized_transcription', identity_status: 'assigned',
      grapheme: 'U+4E00', visual_group: null, origin: 'corpus', state: 'pending', revision: 0, proxyable: true, licence: 'CC-BY-SA-4.0' };
    const rec1 = { ...rec0, id: `codh:${corpusBatch}:1`, unit_id: `codh:${corpusBatch}:1`, char: '二', label: '二', code_point: 'U+4E8C',
      image: '/atlas/media/c1.webp', source_revision: 'r1', written_character: '二', grapheme: 'U+4E8C' };
    const rec2 = { ...rec0, id: `codh:${corpusBatch}:2`, unit_id: `codh:${corpusBatch}:2`, char: '四', label: '四', code_point: 'U+56DB',
      image: '/atlas/media/c2.webp', source_revision: 'r2', written_character: '四', grapheme: 'U+56DB',
      source: { ...rec0.source, page_id: 'codh:200014685:p2' } };
    const enc = new TextEncoder();
    const b0 = enc.encode(JSON.stringify(rec0));
    const b1 = enc.encode(JSON.stringify(rec1));
    const b2 = enc.encode(JSON.stringify(rec2));
    const pack = new Uint8Array(b0.length + b1.length + b2.length);
    pack.set(b0, 0);
    pack.set(b1, b0.length);
    pack.set(b2, b0.length + b1.length);
    const packKey = `packs/corpus-${corpusBatch}`;
    objects.set(packKey, pack);
    objects.set(bundleKey(corpusBatch, 1), gzipSync(JSON.stringify({
      key: `corpus:codh:batch:${corpusBatch}`, book: 2, rev: 1, page: null,
      crops: [
        { slot: 0, id: rec0.id, label: '一', record_place: [packKey, 0, b0.length] },
        { slot: 1, id: rec1.id, label: '二', record_place: [packKey, b0.length, b1.length] },
        { slot: 2, id: rec2.id, label: '四', record_place: [packKey, b0.length + b1.length, b2.length] },
      ],
    })));
    db.exec(`INSERT INTO pages(id,key,book,rev,next_slot) VALUES(${corpusBatch},'corpus:codh:batch:${corpusBatch}',2,1,3);
      INSERT INTO crops(id,kind,book,char,production,category,style,state,quiz,shuffle,cut,revision) VALUES
        (${g0},1,2,1,2,NULL,0,0,1,10,0,0),(${g1},1,2,2,2,NULL,0,0,1,11,0,0),(${g2},1,2,5,2,NULL,0,0,1,12,0,0);`);
    const body = await (await get(`/atlas/characters/${publicId(g1)}`)).json() as any;
    expect(body.context_crops).toEqual({
      previous: [{ id: publicId(g0), revision: 0, label: '一', image: '/atlas/media/c0.webp', tone: '#d0c4b0', image_size: [24, 28], box: { x: 1, y: 2, w: 3, h: 4 } }],
      next: [],
    });
  });
});
