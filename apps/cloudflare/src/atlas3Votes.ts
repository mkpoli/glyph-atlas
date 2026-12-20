// Model votes on the new storage layout: one object per page, `v3/votes/<build>/<page>.json.gz`
// (scripts/atlas3/votes.py), holding each slot's readings and the cut they were made on. A reading of
// another cut than the crop's is not answered: the crop was re-cut since, and its next publish reads it again.
// An object replaced by a publish shows within about ten minutes (the edge and the isolate each keep it five).

import { pageOf, slotOf } from './atlas3';
import { heldShards } from './atlas3Media';

type Json = any;
export type StoredVotes = { cut: number; models: number | null; loaded?: true; visual?: Json; context?: Json; edition?: Json };
const votesObject = heldShards<Record<string, StoredVotes>>();
// Objects sit under the build that numbered the crops, so a rebuilt layout never reads another build's.
export const votesKey = (build: string, page: number) => `v3/votes/${build}/${page}.json.gz`;
const CONTEXT_ENGINE = 'Nearby transcription';
const EDITION_ENGINE = 'Same-lineage edition';
// Visual recognisers trained only on Japanese Han/kana have no classes for these scripts.
const CJK_ONLY_ENGINES = new Set(['NDLkotenOCR', 'Atlas classifier', 'Atlas visual form', 'Separated symbol OCR']);
const NON_CJK_VISUAL_SCRIPTS = new Set(['tangut', 'hangul', 'gugyeol', 'seal']);

// The layout's build id (`codes` field 'build'); an isolate reads it again after BUILD_HELD milliseconds.
const BUILD_HELD = 60_000;
let build: { at: number; value: string } | null = null;
export async function layoutBuild(env: Env, now = Date.now()): Promise<string> {
  if (build && now - build.at < BUILD_HELD) return build.value;
  const row = await env.ATLAS.prepare(`SELECT key FROM codes WHERE field='build' AND code=0`).first<{ key: string }>();
  if (!row) throw new Error('glyph-atlas-v3 names no build');
  if (!build || build.at <= now) build = { at: now, value: row.key };
  return row.key;
}

// The crop's readings when they were made on its cut `cut` (its `crops.cut`), else null.
export async function cropVotes(env: Env, id: number, cut: number, ctx?: ExecutionContext, now = Date.now()): Promise<StoredVotes | null> {
  const slot = String(slotOf(id));
  const found = await votesObject(env, votesKey(await layoutBuild(env, now), pageOf(id)),
    page => Object.hasOwn(page, slot) ? page[slot] : undefined, ctx, now);
  return found && found.cut === cut ? found : null;
}

// What the suggestions routes answer from a crop's readings (null for none) and the engines its
// `models` code names, as votes.py's `restore`. CJK/kana-only visual engines are omitted when the
// crop's script lies outside their alphabets, while transcription context and edition hints remain.
export function restoreVotes(engines: { name: string }[] | null, found: StoredVotes | null, script?: string | null) {
  const unavailable = { status: 'unavailable', candidates: [] as Json[] };
  const out: { visual: Json; context: Json; edition?: Json } = { visual: unavailable, context: { ...unavailable, basis: 'transcription' } };
  if (found?.visual && engines) {
    const names = engines.map(e => e.name);
    const named = (items: Json[]) => items.map(c => typeof c.engine === 'number' ? { ...c, engine: names[c.engine] } : c);
    const allCandidates = named(found.visual.candidates ?? []);
    const allVotes = named(found.visual.votes ?? []);
    if (script && NON_CJK_VISUAL_SCRIPTS.has(script)) {
      const keptEngines = engines.filter(e => !CJK_ONLY_ENGINES.has(e.name));
      const keptCandidates = allCandidates.filter(c => !CJK_ONLY_ENGINES.has(c.engine) && c.basis !== 'symbol-parts');
      const keptVotes = allVotes.filter(v => !CJK_ONLY_ENGINES.has(v.engine));
      if (keptEngines.length || keptCandidates.length || keptVotes.length) {
        const { symbol_partition: _dropped, ...rest } = found.visual;
        out.visual = { ...rest, status: 'ready', engines: keptEngines, verified: false,
          candidates: keptCandidates, votes: keptVotes };
      }
    } else {
      out.visual = { ...found.visual, status: 'ready', engines, verified: false,
        candidates: allCandidates, votes: allVotes };
    }
  }
  if (found?.context) out.context = { ...found.context, status: 'ready', basis: 'transcription',
    candidates: found.context.candidates.map(([text, offset, before, after]: Json[]) =>
      ({ text, engine: CONTEXT_ENGINE, offset, before, after })) };
  if (Array.isArray(found?.edition?.candidates) && found.edition.candidates.length) {
    const items = found.edition.candidates
      .filter((c: Json) => Array.isArray(c) ? Boolean(c[0]) : Boolean(c && typeof c === 'object' && c.text))
      .map((c: Json) => Array.isArray(c)
        ? { text: c[0], source_edition: c[1], source_crop_id: c[2], match_kind: c[3] ?? 'exact-anchor', engine: EDITION_ENGINE }
        : { ...c, engine: c.engine ?? EDITION_ENGINE });
    if (items.length) out.edition = { status: 'ready', basis: 'same-lineage', candidates: items };
  }
  return out;
}
