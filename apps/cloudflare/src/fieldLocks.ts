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

/** SQL condition an automated field update adds to its WHERE clause. */
export const fieldWritableSql = (crop: string, field: Field) =>
  `(NOT ${fieldLockedSql(crop, field)} AND NOT ${negativeVerdictSql(crop)})`;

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
