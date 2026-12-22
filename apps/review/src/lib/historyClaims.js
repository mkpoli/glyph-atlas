// Human-readable formatting for non-review history rows (claims, rulings, form decisions) so
// internal identifiers (`fm:...`, `st:...`, `U+XXXX`, raw JSON values, snake_case predicates)
// never leak directly to readers.

const GRAPHEME_KEY = /^U\+[0-9A-F]{4,6}(?: U\+[0-9A-F]{4,6})*$/
const INTERNAL_ID = /^(?:[A-Za-z][A-Za-z0-9._-]*:.+|[a-z]{2,3}\/[^/]+\/[^/]+)$/
const IDS_OP = /^[\u2FF0-\u2FFF]/

const PREDICATE_KEYS = {
  has_form: 'crop.changes.claim.has_form',
  has_grapheme: 'crop.changes.claim.has_grapheme',
  has_structure: 'crop.changes.claim.has_structure',
  built_as: 'crop.changes.claim.has_structure',
  read_as: 'crop.changes.claim.has_reading',
  writes_word: 'crop.changes.claim.in_word',
  bears_ruby: 'history.claim.bears_ruby',
  bears_left_ruby: 'history.claim.bears_left_ruby',
  written_for: 'history.claim.written_for',
  folds_into: 'history.claim.folds_into',
}

const ACTION_KEYS = {
  accept: 'crop.changes.action.accept',
  reject: 'crop.changes.action.reject',
  adjudicate: 'crop.changes.action.adjudicate',
  retract: 'crop.changes.action.retract',
}

const DECISION_KEYS = {
  cluster: 'history.formDecision.cluster',
  glyph: 'history.formDecision.glyph',
  inherit: 'forms.followCluster',
}

const STATE_KEYS = {
  unresolved: 'history.claim.state.unresolved',
  unreadable: 'history.claim.state.unreadable',
}

const CROP_STATE_KEYS = {
  checked: 'state.checked',
  flagged: 'state.flagged',
  hard: 'state.hard',
  pending: 'state.unchecked',
  unchecked: 'state.unchecked',
  seen: 'history.decision.match',
}

const STYLE_KINDS = new Set([
  'clerical', 'cursive', 'gothic', 'ming', 'mixed', 'regular', 'running', 'seal', 'unassessed',
])

/** Decode a Unicode key (`U+753A`) into its character (`町`); leave other strings unchanged. */
export function decodeGraphemeKey(text) {
  if (typeof text !== 'string' || !GRAPHEME_KEY.test(text)) return text
  try {
    return text.split(' ').map(cp => String.fromCodePoint(parseInt(cp.slice(2), 16))).join('')
  } catch {
    return text
  }
}

export const isInternalId = text => typeof text === 'string' && INTERNAL_ID.test(text)

/** Whether `text` fits in the 40px single-glyph column (excludes ASCII IDs and IDS sequences). */
export function isGlyphLabel(text) {
  if (typeof text !== 'string' || !text) return false
  if (isInternalId(text) || GRAPHEME_KEY.test(text) || IDS_OP.test(text)) return false
  if (/^[A-Za-z0-9_+:-]+$/.test(text)) return false
  return [...text].length <= 2
}

/** Extract the single character at `at` from a ruby/reading JSON value, if present. */
export function runCharFromValue(value) {
  if (typeof value !== 'string' || !value.startsWith('{')) return null
  try {
    const parsed = JSON.parse(value)
    if (Array.isArray(parsed?.run) && Number.isSafeInteger(parsed.at)) {
      const ch = parsed.run[parsed.at]
      if (typeof ch === 'string' && ch) return ch
    }
  } catch {}
  return null
}

/** Format a claim's `value` (state keyword or structured JSON) for human readers. */
export function formatClaimValue(value, t) {
  if (typeof value !== 'string' || !value) return null
  if (STATE_KEYS[value]) return t(STATE_KEYS[value])
  if (value.startsWith('{')) {
    try {
      const parsed = JSON.parse(value)
      if (parsed && typeof parsed === 'object') {
        if (Array.isArray(parsed.run)) {
          const base = parsed.run.join('')
          const over = Array.isArray(parsed.ruby) ? parsed.ruby.join('')
            : Array.isArray(parsed.reading) ? parsed.reading.join('')
            : ''
          if (base && over) return `${base}（${over}）`
          if (over) return over
          if (base) return base
        }
        if (typeof parsed.gloss === 'string' && parsed.gloss) return parsed.gloss
        if (typeof parsed.text === 'string' && parsed.text) return parsed.text
        if (parsed.start != null || parsed.end != null) {
          if (parsed.start != null && parsed.end != null && parsed.start !== parsed.end) return `${parsed.start}–${parsed.end}`
          return String(parsed.start ?? parsed.end)
        }
      }
    } catch {}
    return null
  }
  return isInternalId(value) ? null : decodeGraphemeKey(value)
}

export function predicateLabel(predicate, t) {
  if (!predicate) return null
  if (PREDICATE_KEYS[predicate]) return t(PREDICATE_KEYS[predicate])
  if (predicate.startsWith('date_')) return t('history.claim.date')
  return predicate
}

export function actionLabel(action, t) {
  if (!action) return null
  return ACTION_KEYS[action] ? t(ACTION_KEYS[action]) : action
}

export function formDecisionLabel(decision, t) {
  if (!decision) return null
  return DECISION_KEYS[decision] ? t(DECISION_KEYS[decision]) : decision
}

export function formIssueLabel(issue, hasIssueTitle, t) {
  if (!issue) return null
  if (issue === 'crop') return t('forms.cluster.crop')
  if (issue === 'mixed') return t('forms.mixed')
  if (hasIssueTitle(issue)) return t(`issue.${issue}.title`)
  return null
}

/** Localize a single row in `CropChanges` (undo, action, claim, or review event). */
export function describeCropChange(item, hasIssueTitle, t) {
  if (item.type === 'undo') return t('crop.changes.undo')
  if (item.type === 'action') return actionLabel(item.kind, t) ?? item.kind
  if (item.type === 'claim') return predicateLabel(item.kind, t) ?? item.kind
  const parts = []
  if (Array.isArray(item.merged_from) && item.merged_from.length) {
    parts.push(t('crop.changes.merged', { ids: item.merged_from.join(', ') }))
    if (item.label) parts.push(decodeGraphemeKey(item.label))
    return parts.join(' · ')
  }
  if (item.state) parts.push(CROP_STATE_KEYS[item.state] ? t(CROP_STATE_KEYS[item.state]) : item.state)
  if (item.label) parts.push(decodeGraphemeKey(item.label))
  if (item.style) parts.push(STYLE_KINDS.has(item.style) ? t(`style.kind.${item.style}`) : item.style)
  if (item.issue) {
    const issueId = item.issue === 'reading' ? 'character' : item.issue
    const issueText = hasIssueTitle(issueId) ? t(`issue.${issueId}.title`)
      : issueId === 'removed' ? t('pages.box.removed')
      : issueId === 'unclear' ? t('history.claim.state.unreadable')
      : issueId === 'other' ? t('issue.selected')
      : formIssueLabel(issueId, hasIssueTitle, t)
    if (issueText) parts.push(issueText)
  }
  return parts.join(' · ') || t('crop.changes.review')
}

/** Split a manual page-crop row into book title and localized page number without leaking the raw page slug. */
export function manualPageParts(item, t) {
  let pageNumber = null
  const page = typeof item.page === 'string' ? item.page : ''
  if (page) {
    let suffix = ''
    if (item.document_id && (page.startsWith(`${item.document_id}-`) || page.startsWith(`${item.document_id}:`))) {
      suffix = page.slice(item.document_id.length + 1)
    } else {
      const m = page.match(/(?:[:-]p?)(\d+)$/)
      if (m) suffix = m[1]
    }
    const numMatch = suffix.match(/^p?(\d+)$/i)
    if (numMatch) {
      const n = Number(numMatch[1])
      if (n > 0) pageNumber = n
    }
  }
  const bookTitle = item.book_title || null
  const pageText = pageNumber !== null && Number.isFinite(pageNumber) ? t('pages.pageNumber', { number: pageNumber }) : null
  return { bookTitle, pageText }
}

export function manualPageLabel(item, t) {
  const { bookTitle, pageText } = manualPageParts(item, t)
  return [bookTitle, pageText].filter(Boolean).join(' · ') || null
}

/** Resolve the readable glyph for the 40px label column of any non-review history item. */
export function itemGlyph(item) {
  const candidates = [item.character, item.label, item.subject_label, item.object_label, runCharFromValue(item.value)]
  for (const raw of candidates) {
    if (!raw) continue
    const decoded = decodeGraphemeKey(raw)
    if (isGlyphLabel(decoded)) return decoded
  }
  return null
}

/** Build the readable detail for a claim or ruling (never exposing internal IDs or raw JSON). */
export function claimDetail(item, t) {
  const objectText = item.object_label ?? (
    item.predicate !== 'writes_word' && item.object && !isInternalId(item.object) ? decodeGraphemeKey(item.object) : null
  )
  const subjectText = item.subject_label ?? (
    !item.target && item.subject && !isInternalId(item.subject) ? decodeGraphemeKey(item.subject) : null
  )
  if (
    item.predicate === 'has_grapheme' || item.predicate === 'has_form'
    || item.predicate === 'has_structure' || item.predicate === 'written_for' || item.predicate === 'folds_into'
  ) {
    if (subjectText && objectText && subjectText !== objectText) {
      return { from: subjectText, to: objectText, text: `${subjectText} → ${objectText}`, asScript: true }
    }
  }
  if (objectText) {
    return { text: objectText, asScript: item.predicate !== 'writes_word' }
  }
  const formattedValue = formatClaimValue(item.value, t)
  if (formattedValue) return { text: formattedValue, asScript: false }
  if (subjectText) return { text: subjectText, asScript: !item.predicate?.startsWith('date_') }
  return null
}
