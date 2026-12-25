// Field-level human locks and standing issue guards for the shared D1 crop tables.
//
// The four independently owned fields are bbox (0), grapheme (1), form (2) and style (3). An
// automated writer changes a field only when it has no `crop_field_locks` row and the crop has no
// standing negative/issue verdict. A human judgement writes a lock row. The Python publisher uses
// the same SQL predicates in `src/glyph_atlas/field_locks.py`.

export const FIELD = { bbox: 0, grapheme: 1, form: 2, style: 3 } as const;
export type Field = 0 | 1 | 2 | 3;
export const FIELDS: readonly Field[] = [0, 1, 2, 3];
export const FIELD_NAMES: Record<Field, string> = {
  0: 'bbox', 1: 'grapheme', 2: 'form', 3: 'style',
};
export const FIELD_BY_NAME: Record<string, Field> = {
  bbox: 0, grapheme: 1, form: 2, style: 3,
};
export type FieldStatusMap = {
  bbox: VerificationStatus;
  grapheme: VerificationStatus;
  form: VerificationStatus;
  style: VerificationStatus;
};
export type Stage = 'cutter' | 'ocr' | 'form' | 'style';
export const STAGES: readonly Stage[] = ['cutter', 'ocr', 'form', 'style'];
export const FIELD_STAGES: Record<Field, Stage> = {
  0: 'cutter', 1: 'ocr', 2: 'form', 3: 'style',
};
export const MACHINE_PREDICTED = 'machine_predicted' as const;
export const HUMAN_VERIFIED = 'human_verified' as const;
export type VerificationStatus = typeof MACHINE_PREDICTED | typeof HUMAN_VERIFIED;
/** A `null` pipeline run resolves to this tag, without rewriting the crop row. */
export const LEGACY = 'legacy';
export const LOCK_ACTIONS = ['lock', 'release', 'invalidate', 'carry', 'override', 'backfill'] as const;
export type LockAction = typeof LOCK_ACTIONS[number];

/** Whether a crop's field has a human lock, whatever cut it is anchored to. */
export const fieldLockedSql = (crop: string, field: Field) =>
  `EXISTS (SELECT 1 FROM crop_field_locks _fl WHERE _fl.crop=${crop}.id AND _fl.field=${field})`;

/**
 * Standing negative or issue verdicts, as the current crop row and effective forms row hold them.
 * A glyph with its own form row uses that row's issue; other clustered glyphs take the cluster's
 * issue, where `mixed` is not a reported glyph.
 */
export const negativeVerdictSql = (crop: string) =>
  `(${crop}.state=(SELECT code FROM codes WHERE field='state' AND key='flagged')` +
  ` OR EXISTS (SELECT 1 FROM crops _fv` +
  ` LEFT JOIN form_glyphs _fg ON _fg.crop=_fv.id` +
  ` LEFT JOIN form_clusters _fc ON _fc.id=COALESCE(_fg.cluster,_fv.cluster)` +
  ` WHERE _fv.id=${crop}.id AND (` +
  `(_fg.crop IS NOT NULL AND _fg.issue IS NOT NULL)` +
  ` OR (_fg.crop IS NULL AND _fc.issue IS NOT NULL AND _fc.issue<>'mixed'))))`;

const blankSql = (crop: string): Record<Field, string> => ({
  0: '0',
  1: `${crop}.char IS NULL`,
  2: `${crop}.form IS NULL`,
  3: `(${crop}.style IS NULL OR ${crop}.style IS (SELECT code FROM codes WHERE field='style' AND key='unassessed'))`,
});

/** Whether a field holds no value and no person's lock names one. A crop always has a box. */
export const fieldEmptySql = (crop: string, field: Field) =>
  `(${blankSql(crop)[field]} AND NOT EXISTS (SELECT 1 FROM crop_field_locks _fe` +
  ` WHERE _fe.crop=${crop}.id AND _fe.field=${field} AND _fe.verified_value IS NOT NULL))`;

/** SQL condition an automated field update adds to its WHERE clause. An empty field is always open. */
export const fieldWritableSql = (crop: string, field: Field) =>
  `(${fieldEmptySql(crop, field)} OR (NOT ${fieldLockedSql(crop, field)} AND NOT ${negativeVerdictSql(crop)}))`;

/**
 * SQL condition for an automated box or cut change. Changing the pixels invalidates every
 * verification made on the old image, so no field may be locked.
 */
export const cutWritableSql = (crop: string) =>
  `(NOT EXISTS (SELECT 1 FROM crop_field_locks _fl WHERE _fl.crop=${crop}.id)` +
  ` AND NOT ${negativeVerdictSql(crop)})`;

/** Canonical JSON for `verified_value`, matching `encode_lock_value` in Python. */
export function encodeLockValue(value: unknown): string | null {
  if (value === undefined || value === null) return null;
  const sorted = (item: unknown): unknown => {
    if (Array.isArray(item)) return item.map(sorted);
    if (item && typeof item === 'object') {
      const record = item as Record<string, unknown>;
      return Object.fromEntries(Object.keys(record).sort().map(key => [key, sorted(record[key])]));
    }
    return item;
  };
  return JSON.stringify(sorted(value));
}

export type FieldLockInput = {
  crop: number; field: Field; cut: number; revision: number; value?: unknown;
  actor: string; submission?: string | null; at: number;
};

/** A human judgement on one field. The caller puts it in the same batch as the value change. */
export function lockFieldStatement(env: Env, lock: FieldLockInput): D1PreparedStatement {
  return env.ATLAS.prepare(`INSERT INTO crop_field_locks(crop,field,cut,revision,verified_value,actor,submission,at)
    VALUES(?,?,?,?,?,?,?,?)
    ON CONFLICT(crop,field) DO UPDATE SET cut=excluded.cut,revision=excluded.revision,
      verified_value=excluded.verified_value,actor=excluded.actor,submission=excluded.submission,at=excluded.at`)
    .bind(lock.crop, lock.field, lock.cut, lock.revision, encodeLockValue(lock.value), lock.actor,
      lock.submission ?? null, lock.at);
}

/** Remove a human lock, for a human clearing the field back to its automated value. */
export function releaseFieldLockStatement(env: Env, crop: number, field: Field): D1PreparedStatement {
  return env.ATLAS.prepare('DELETE FROM crop_field_locks WHERE crop=? AND field=?').bind(crop, field);
}

export type LockAuditInput = {
  crop: number; field: Field; action: LockAction; oldCut?: number | null; newCut?: number | null;
  oldValue?: unknown; newValue?: unknown; actor?: string | null; submission?: string | null;
  reason?: string | null; at: number;
};

/** Append a lock change that has no ordinary review/form submission of its own. */
export function auditLockStatement(env: Env, audit: LockAuditInput): D1PreparedStatement {
  return env.ATLAS.prepare(`INSERT INTO field_lock_audit
    (crop,field,action,old_cut,new_cut,old_value,new_value,actor,submission,reason,at)
    VALUES(?,?,?,?,?,?,?,?,?,?,?)`)
    .bind(audit.crop, audit.field, audit.action, audit.oldCut ?? null, audit.newCut ?? null,
      encodeLockValue(audit.oldValue), encodeLockValue(audit.newValue), audit.actor ?? null,
      audit.submission ?? null, audit.reason ?? null, audit.at);
}

export const fieldLocksQuery = () =>
  `SELECT field,cut,revision,verified_value,actor,submission,at FROM crop_field_locks WHERE crop=? ORDER BY field`;

/** Map a JSON array of locked field codes (from `json_group_array(field)`) to per-field status. */
export function fieldStatusFromLocked(lockedJson: string | null | undefined): FieldStatusMap {
  const locked = new Set<number>();
  if (lockedJson) {
    try {
      const parsed = JSON.parse(lockedJson);
      if (Array.isArray(parsed)) {
        for (const value of parsed) if (typeof value === 'number') locked.add(value);
      }
    } catch { /* ignore malformed JSON */ }
  }
  return {
    bbox: locked.has(FIELD.bbox) ? HUMAN_VERIFIED : MACHINE_PREDICTED,
    grapheme: locked.has(FIELD.grapheme) ? HUMAN_VERIFIED : MACHINE_PREDICTED,
    form: locked.has(FIELD.form) ? HUMAN_VERIFIED : MACHINE_PREDICTED,
    style: locked.has(FIELD.style) ? HUMAN_VERIFIED : MACHINE_PREDICTED,
  };
}

const MACHINE_KEYS = new Set([
  'publish', 'system', 'model', 'models', 'import', 'imports', 'auto',
  'dict-gloss', 'dict-gloss-llm',
]);
const MACHINE_PREFIXES = [
  'source:', 'model:', 'models:', 'run:', 'import:', 'import/', 'deploy-check-',
  'ocr-', 'cutter-', 'glyph-style', 'dict-',
];

/** Whether an actor key is a human reviewer (not a known automated/machine actor). */
export function isHumanActor(key: string | null | undefined, via?: string | null): boolean {
  if (!key) return false;
  if (via === 'publish' || MACHINE_KEYS.has(key)) return false;
  if (MACHINE_PREFIXES.some(prefix => key.startsWith(prefix))) return false;
  return true;
}

/** Upsert a field lock using the crop's current revision in D1 (for claim/form writes that do not bump revision). */
export function lockFieldAtCurrentRevisionStatement(
  env: Env,
  lock: Omit<FieldLockInput, 'revision'>,
): D1PreparedStatement {
  return env.ATLAS.prepare(`INSERT INTO crop_field_locks(crop,field,cut,revision,verified_value,actor,submission,at)
    SELECT c.id,?2,?3,c.revision,?4,?5,?6,?7 FROM crops c WHERE c.id=?1
    ON CONFLICT(crop,field) DO UPDATE SET cut=excluded.cut,revision=excluded.revision,
      verified_value=excluded.verified_value,actor=excluded.actor,submission=excluded.submission,at=excluded.at`)
    .bind(lock.crop, lock.field, lock.cut, encodeLockValue(lock.value), lock.actor, lock.submission ?? null, lock.at);
}

/** Upsert one field lock for many crops at their current cut and revision (for forms tool decisions). */
export function bulkLockFieldStatement(
  env: Env,
  { crops, field, value, actor, submission, at, excludeOwnFormGlyph = false }: {
    crops: number[]; field: Field; value: unknown; actor: string; submission: string | null; at: number;
    excludeOwnFormGlyph?: boolean;
  },
): D1PreparedStatement {
  const filter = excludeOwnFormGlyph ? ' AND NOT EXISTS (SELECT 1 FROM form_glyphs fg WHERE fg.crop=c.id)' : '';
  return env.ATLAS.prepare(`INSERT INTO crop_field_locks(crop,field,cut,revision,verified_value,actor,submission,at)
    SELECT c.id,?2,c.cut+(r.x IS NOT NULL),c.revision,?3,?4,?5,?6
    FROM json_each(?1) j JOIN crops c ON c.id=j.value LEFT JOIN reviews r ON r.crop=c.id
    WHERE 1${filter}
    ON CONFLICT(crop,field) DO UPDATE SET cut=excluded.cut,revision=excluded.revision,
      verified_value=excluded.verified_value,actor=excluded.actor,submission=excluded.submission,at=excluded.at`)
    .bind(JSON.stringify(crops), field, encodeLockValue(value), actor, submission, at);
}

function graphemeCodePointText(value: string): string {
  if (!value.startsWith('U+')) return value;
  try {
    return value.split(' ').filter(p => p.startsWith('U+'))
      .map(p => String.fromCodePoint(parseInt(p.slice(2), 16))).join('');
  } catch {
    return value;
  }
}

function isoMs(value: string | number | null | undefined): number {
  if (typeof value === 'number') return Number.isFinite(value) ? value : 0;
  if (!value) return 0;
  const parsed = Date.parse(value);
  return Number.isFinite(parsed) ? parsed : 0;
}

type Evidence = { cut: number; revision: number; value: unknown; actor: string; submission: string | null; at: number };

export type ReconcileOptions = {
  excludeEventIds?: ReadonlySet<number>;
  postState?: ReadonlyMap<number, {
    revision: number;
    charText: string | null;
    box: { x: number; y: number; w: number; h: number } | null;
  }>;
  guardRevision?: boolean;
};

/**
 * Compute `crop_field_locks` upsert/delete statements for the given crops and fields from surviving
 * standing human evidence (review events, claims, and form decisions), respecting explicit release
 * watermarks in `field_lock_audit` and human acceptance/adjudication of machine claims.
 */
export async function planReconcileFieldLocks(
  env: Env,
  cropIds: number[],
  fields: readonly Field[] = FIELDS,
  options: ReconcileOptions = {},
): Promise<D1PreparedStatement[]> {
  const uniqueCrops = [...new Set(cropIds)];
  const fieldSet = new Set(fields);
  if (!uniqueCrops.length || !fieldSet.size) return [];

  const list = JSON.stringify(uniqueCrops);
  const needBbox = fieldSet.has(FIELD.bbox);
  const needGrapheme = fieldSet.has(FIELD.grapheme);
  const needForm = fieldSet.has(FIELD.form);
  const needStyle = fieldSet.has(FIELD.style);
  const excludeEvents = options.excludeEventIds;
  const postState = options.postState;
  const guardRevision = options.guardRevision ?? !postState;

  type CropState = {
    id: number; cut: number; revision: number; char_text: string | null; style_key: string | null;
    x: number | null; y: number | null; w: number | null; h: number | null;
    fg_exists: number; fg_form: string | null; fg_issue: string | null;
    fg_character: string | null; fg_style: string | null; fg_decision: string | null;
    fg_actor: string | null; fg_at: string | null;
    fc_form: string | null; fc_issue: string | null; fc_character: string | null;
    fc_style: string | null; fc_decision: string | null; fc_actor: string | null; fc_at: string | null;
  };
  type ExistingLock = { crop: number; field: number; cut: number };
  type ReleaseRow = { crop: number; field: number; released_at: number };
  type EventRow = {
    id: number; crop: number; kind: number; cut: number; revision: number; at: number;
    label_text: string | null; named_text: string | null; style_key: string | null;
    x: number | null; y: number | null; w: number | null; h: number | null;
    actor_key: string | null; actor_via: string | null; submission_key: string | null;
  };
  type ClaimRow = {
    crop: number; cut: number; predicate: string; status: string; object: string | null;
    form_text: string | null; claims: string; at: string | null;
    human_action_actor: string | null; human_action_at: string | null; human_action_id: string | null;
  };

  const formCols = (needGrapheme || needForm || needStyle)
    ? `,fg.crop IS NOT NULL AS fg_exists,
        fg.form AS fg_form,fg.issue AS fg_issue,fg.character AS fg_character,fg.style AS fg_style,
        fg.decision AS fg_decision,fd.actor AS fg_actor,fd.at AS fg_at,
        fc.form AS fc_form,fc.issue AS fc_issue,fc.character AS fc_character,fc.style AS fc_style,
        fc.decision AS fc_decision,cd.actor AS fc_actor,cd.at AS fc_at`
    : `,0 AS fg_exists,NULL AS fg_form,NULL AS fg_issue,NULL AS fg_character,NULL AS fg_style,
        NULL AS fg_decision,NULL AS fg_actor,NULL AS fg_at,
        NULL AS fc_form,NULL AS fc_issue,NULL AS fc_character,NULL AS fc_style,
        NULL AS fc_decision,NULL AS fc_actor,NULL AS fc_at`;
  const formJoins = (needGrapheme || needForm || needStyle)
    ? `LEFT JOIN form_glyphs fg ON fg.crop=c.id
      LEFT JOIN form_decisions fd ON fd.id=fg.decision
      LEFT JOIN form_clusters fc ON fc.id=coalesce(fg.cluster,c.cluster)
      LEFT JOIN form_decisions cd ON cd.id=fc.decision`
    : '';

  const reads: D1PreparedStatement[] = [
    env.ATLAS.prepare(`SELECT c.id,c.cut,c.revision,g.text AS char_text,k.key AS style_key,r.x,r.y,r.w,r.h${formCols}
      FROM json_each(?) j JOIN crops c ON c.id=j.value
      LEFT JOIN graphemes g ON g.id=c.char
      LEFT JOIN codes k ON k.field='style' AND k.code=c.style
      LEFT JOIN reviews r ON r.crop=c.id
      ${formJoins}`).bind(list),
    env.ATLAS.prepare(`SELECT l.crop,l.field,l.cut FROM json_each(?) j JOIN crop_field_locks l ON l.crop=j.value`).bind(list),
    env.ATLAS.prepare(`SELECT a.crop,a.field,max(a.at) AS released_at
      FROM json_each(?) j JOIN field_lock_audit a ON a.crop=j.value
      WHERE a.action='release' GROUP BY a.crop,a.field`).bind(list),
  ];

  const eventIdx = (needBbox || needGrapheme || needStyle) ? reads.length : -1;
  if (eventIdx >= 0) {
    reads.push(env.ATLAS.prepare(`SELECT e.id,e.crop,e.kind,e.cut,e.revision,e.at,
        gl.text AS label_text,gn.text AS named_text,ks.key AS style_key,e.x,e.y,e.w,e.h,
        a.key AS actor_key,a.via AS actor_via,s.key AS submission_key
      FROM json_each(?) j JOIN events e ON e.crop=j.value
      LEFT JOIN graphemes gl ON gl.id=e.label
      LEFT JOIN graphemes gn ON gn.id=e.named
      LEFT JOIN codes ks ON ks.field='style' AND ks.code=e.style
      LEFT JOIN actors a ON a.id=e.actor
      LEFT JOIN submissions s ON s.id=e.submission
      WHERE e.actor<>0 AND e.kind IN (0,1,2,6,9)
        AND NOT EXISTS (SELECT 1 FROM events u WHERE u.reverses=e.id)
      ORDER BY e.crop,e.revision,e.id`).bind(list));
  }

  const claimIdx = (needGrapheme || needForm) ? reads.length : -1;
  if (claimIdx >= 0) {
    reads.push(env.ATLAS.prepare(`SELECT cc.crop,cc.cut,cc.predicate,cc.status,cc.object,r.value AS form_text,cc.claims,cc.at,
        (SELECT x.actor FROM assertion_actions x JOIN assertions a ON a.id=x.assertion
          WHERE a.crop=cc.crop AND a.predicate=cc.predicate AND x.action IN ('accept','adjudicate')
          ORDER BY x.rowid DESC LIMIT 1) AS human_action_actor,
        (SELECT x.at FROM assertion_actions x JOIN assertions a ON a.id=x.assertion
          WHERE a.crop=cc.crop AND a.predicate=cc.predicate AND x.action IN ('accept','adjudicate')
          ORDER BY x.rowid DESC LIMIT 1) AS human_action_at,
        (SELECT x.submission FROM assertion_actions x JOIN assertions a ON a.id=x.assertion
          WHERE a.crop=cc.crop AND a.predicate=cc.predicate AND x.action IN ('accept','adjudicate')
          ORDER BY x.rowid DESC LIMIT 1) AS human_action_id
      FROM json_each(?) j JOIN current_claims cc ON cc.crop=j.value
      LEFT JOIN forms f ON cc.predicate='has_form' AND f.id=cc.object
      LEFT JOIN representations r ON r.id=f.anchor
      WHERE cc.predicate IN ('has_grapheme','has_form') AND cc.scope='' AND cc.slot=''
        AND cc.status IN ('asserted','accepted','adjudicated')`).bind(list));
  }

  const results = await env.ATLAS.batch(reads);
  const crops = new Map<number, CropState>();
  for (const r of results[0].results as CropState[]) {
    const post = postState?.get(r.id);
    if (post) {
      crops.set(r.id, {
        ...r,
        revision: post.revision,
        char_text: post.charText,
        x: post.box ? post.box.x : null,
        y: post.box ? post.box.y : null,
        w: post.box ? post.box.w : null,
        h: post.box ? post.box.h : null,
      });
    } else {
      crops.set(r.id, r);
    }
  }
  const existing = new Map<string, ExistingLock>();
  for (const r of results[1].results as ExistingLock[]) existing.set(`${r.crop}:${r.field}`, r);
  const releasedAt = new Map<string, number>();
  for (const r of results[2].results as ReleaseRow[]) releasedAt.set(`${r.crop}:${r.field}`, r.released_at);

  const reviewBbox = new Map<number, Evidence>();
  const reviewGrapheme = new Map<number, Evidence | null>();
  const graphemeClearAt = new Map<number, number>();
  const reviewStyle = new Map<number, Evidence | null>();
  const styleClearAt = new Map<number, number>();

  if (eventIdx >= 0) {
    for (const r of results[eventIdx].results as EventRow[]) {
      if (excludeEvents?.has(r.id)) continue;
      const crop = crops.get(r.crop);
      if (!crop || !isHumanActor(r.actor_key, r.actor_via)) continue;
      const actor = r.actor_key!;
      const submission = r.submission_key;
      if (needGrapheme && (r.kind === 0 || r.kind === 1 || r.kind === 2 || r.kind === 6)) {
        const value = r.kind === 1 ? r.named_text : (r.label_text ?? r.named_text);
        if ((r.kind === 0 || r.kind === 1) && value != null && !(r.kind === 1 && r.named_text == null)) {
          reviewGrapheme.set(r.crop, {
            cut: crop.x !== null ? crop.cut + 1 : crop.cut,
            revision: crop.revision,
            value,
            actor,
            submission,
            at: r.at,
          });
        } else {
          reviewGrapheme.set(r.crop, null);
          graphemeClearAt.set(r.crop, Math.max(graphemeClearAt.get(r.crop) ?? -1, r.at));
        }
      } else if (needStyle && r.kind === 9) {
        if (r.style_key != null) {
          reviewStyle.set(r.crop, {
            cut: crop.x !== null ? crop.cut + 1 : crop.cut,
            revision: crop.revision,
            value: r.style_key,
            actor,
            submission,
            at: r.at,
          });
        } else {
          reviewStyle.set(r.crop, null);
          styleClearAt.set(r.crop, Math.max(styleClearAt.get(r.crop) ?? -1, r.at));
        }
      }
      if (needBbox && r.x !== null && r.y !== null && r.w !== null && r.h !== null) {
        if (crop.x !== null && r.cut === crop.cut && r.x === crop.x && r.y === crop.y && r.w === crop.w && r.h === crop.h) {
          reviewBbox.set(r.crop, {
            cut: crop.cut + 1,
            revision: crop.revision,
            value: { x: r.x, y: r.y, w: r.w, h: r.h },
            actor,
            submission,
            at: r.at,
          });
        }
      }
    }
  }

  const best = new Map<string, Evidence>();
  const consider = (crop: number, field: Field, candidate: Evidence) => {
    const key = `${crop}:${field}`;
    const rel = releasedAt.get(key);
    if (rel !== undefined && candidate.at <= rel) return;
    const prev = best.get(key);
    if (!prev || candidate.at >= prev.at) best.set(key, candidate);
  };

  for (const [cropId, crop] of crops) {
    if (needBbox) {
      const ev = reviewBbox.get(cropId);
      if (ev) consider(cropId, FIELD.bbox, ev);
    }
    if (needGrapheme) {
      const ev = reviewGrapheme.get(cropId);
      if (ev && (crop.char_text === null || ev.value === crop.char_text)) {
        consider(cropId, FIELD.grapheme, ev);
      }
    }
    if (needStyle) {
      const ev = reviewStyle.get(cropId);
      if (ev && (crop.style_key === null || ev.value === crop.style_key)) {
        consider(cropId, FIELD.style, ev);
      }
    }
  }

  if (claimIdx >= 0) {
    for (const r of results[claimIdx].results as ClaimRow[]) {
      const crop = crops.get(r.crop);
      if (!crop || !r.object) continue;
      const effectiveCut = crop.cut + (crop.x !== null ? 1 : 0);
      if (r.cut !== effectiveCut) continue;
      let parsed: { standing?: boolean; asserted_by?: string; at?: string; claim?: string }[] = [];
      try { parsed = JSON.parse(r.claims); } catch { continue; }
      const human = parsed.filter(c => c && c.standing && isHumanActor(c.asserted_by));
      let actor: string | null = null;
      let submission: string | null = null;
      let at = 0;
      if (human.length) {
        const latest = human.reduce((a, b) => isoMs(b.at ?? r.at) >= isoMs(a.at ?? r.at) ? b : a);
        actor = latest.asserted_by!;
        submission = latest.claim ?? null;
        at = isoMs(latest.at ?? r.at);
      } else if ((r.status === 'accepted' || r.status === 'adjudicated') && isHumanActor(r.human_action_actor)) {
        actor = r.human_action_actor!;
        submission = r.human_action_id ?? null;
        at = isoMs(r.human_action_at ?? r.at);
      }
      if (!actor) continue;
      if (r.predicate === 'has_grapheme' && needGrapheme) {
        const clear = graphemeClearAt.get(r.crop) ?? -1;
        if (at >= clear) {
          consider(r.crop, FIELD.grapheme, {
            cut: effectiveCut,
            revision: crop.revision,
            value: graphemeCodePointText(r.object),
            actor,
            submission,
            at,
          });
        }
      } else if (r.predicate === 'has_form' && needForm && r.form_text != null) {
        consider(r.crop, FIELD.form, {
          cut: effectiveCut,
          revision: crop.revision,
          value: r.form_text,
          actor,
          submission,
          at,
        });
      }
    }
  }

  if (needGrapheme || needForm || needStyle) {
    for (const [cropId, r] of crops) {
      const effectiveCut = r.cut + (r.x !== null ? 1 : 0);
      const useGlyph = Boolean(r.fg_exists);
      const form = useGlyph ? r.fg_form : r.fc_form;
      const issue = useGlyph ? r.fg_issue : r.fc_issue;
      const character = useGlyph ? r.fg_character : r.fc_character;
      const actor = useGlyph ? r.fg_actor : r.fc_actor;
      const decision = useGlyph ? r.fg_decision : r.fc_decision;
      const at = isoMs(useGlyph ? r.fg_at : r.fc_at);
      if (isHumanActor(actor) && decision) {
        if (needForm && form != null && issue == null) {
          consider(cropId, FIELD.form, {
            cut: effectiveCut, revision: r.revision, value: form,
            actor: actor!, submission: `form:${decision}`, at,
          });
        }
        if (needGrapheme && character != null && character === r.char_text) {
          const clear = graphemeClearAt.get(cropId) ?? -1;
          if (at >= clear) {
            consider(cropId, FIELD.grapheme, {
              cut: effectiveCut, revision: r.revision, value: character,
              actor: actor!, submission: `form:${decision}`, at,
            });
          }
        }
      }
      if (needStyle) {
        const styleVal = r.fg_style ?? r.fc_style;
        const styleActor = r.fg_style != null ? r.fg_actor : r.fc_actor;
        const styleDecision = r.fg_style != null ? r.fg_decision : r.fc_decision;
        const styleAt = isoMs(r.fg_style != null ? r.fg_at : r.fc_at);
        const clear = styleClearAt.get(cropId) ?? -1;
        if (styleVal != null && isHumanActor(styleActor) && styleDecision && styleAt >= clear) {
          consider(cropId, FIELD.style, {
            cut: effectiveCut, revision: r.revision, value: styleVal,
            actor: styleActor!, submission: `form:${styleDecision}`, at: styleAt,
          });
        }
      }
    }
  }

  const writes: D1PreparedStatement[] = [];
  for (const [cropId, crop] of crops) {
    for (const field of fields) {
      const key = `${cropId}:${field}`;
      const ev = best.get(key);
      if (ev) {
        if (guardRevision) {
          writes.push(env.ATLAS.prepare(`INSERT INTO crop_field_locks(crop,field,cut,revision,verified_value,actor,submission,at)
            SELECT c.id,?2,?3,c.revision,?4,?5,?6,?7 FROM crops c WHERE c.id=?1 AND c.revision=?8
            ON CONFLICT(crop,field) DO UPDATE SET cut=excluded.cut,revision=excluded.revision,
              verified_value=excluded.verified_value,actor=excluded.actor,submission=excluded.submission,at=excluded.at`)
            .bind(cropId, field, ev.cut, encodeLockValue(ev.value), ev.actor, ev.submission ?? null, ev.at, crop.revision));
        } else {
          writes.push(lockFieldStatement(env, {
            crop: cropId, field, cut: ev.cut, revision: ev.revision,
            value: ev.value, actor: ev.actor, submission: ev.submission, at: ev.at,
          }));
        }
      } else if (existing.has(key)) {
        // Keep a settled bbox lock anchored to the current published cut when no pending redraw exists.
        if (field === FIELD.bbox && crop.x === null && existing.get(key)!.cut === crop.cut) continue;
        if (guardRevision) {
          writes.push(env.ATLAS.prepare(
            `DELETE FROM crop_field_locks WHERE crop=?1 AND field=?2
              AND EXISTS (SELECT 1 FROM crops c WHERE c.id=?1 AND c.revision=?3)`,
          ).bind(cropId, field, crop.revision));
        } else {
          writes.push(releaseFieldLockStatement(env, cropId, field));
        }
      }
    }
  }
  return writes;
}

/**
 * Recompute `crop_field_locks` for the given crops and fields from surviving standing human evidence
 * (review events, claims, and form decisions). Used after claim retraction and form-inherit actions.
 */
export async function reconcileFieldLocks(
  env: Env,
  cropIds: number[],
  fields: readonly Field[] = FIELDS,
): Promise<void> {
  const writes = await planReconcileFieldLocks(env, cropIds, fields, { guardRevision: true });
  if (writes.length) await env.ATLAS.batch(writes);
}
