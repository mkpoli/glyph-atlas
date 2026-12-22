import { describe, expect, it } from 'bun:test'
import {
  actionLabel,
  claimDetail,
  decodeGraphemeKey,
  describeCropChange,
  formDecisionLabel,
  formIssueLabel,
  formatClaimValue,
  isGlyphLabel,
  itemGlyph,
  manualPageLabel,
  predicateLabel,
} from '../src/lib/historyClaims.js'

const t = key => key

describe('historyClaims', () => {
  it('decodes U+XXXX keys into characters and leaves other text intact', () => {
    expect(decodeGraphemeKey('U+753A')).toBe('町')
    expect(decodeGraphemeKey('U+306B')).toBe('に')
    expect(decodeGraphemeKey('U+20000')).toBe('𠀀')
    expect(decodeGraphemeKey('fm:bf4a599b64cee968')).toBe('fm:bf4a599b64cee968')
    expect(decodeGraphemeKey('町')).toBe('町')
  })

  it('keeps internal IDs and IDS sequences out of the single-glyph column', () => {
    expect(isGlyphLabel('町')).toBe(true)
    expect(isGlyphLabel('に')).toBe(true)
    expect(isGlyphLabel('U+753A')).toBe(false)
    expect(isGlyphLabel('fm:bf4a599b64cee968')).toBe(false)
    expect(isGlyphLabel('st:f08e056f1e1f8473')).toBe(false)
    expect(isGlyphLabel('⿰女老')).toBe(false)
  })

  it('extracts readable glyphs from claims, ruby JSON, and form decisions', () => {
    expect(itemGlyph({ label: 'U+753A', object: 'U+753A' })).toBe('町')
    expect(itemGlyph({ label: 'fm:abc', subject_label: '旣', object_label: '既' })).toBe('旣')
    expect(itemGlyph({ label: null, value: '{"at":0,"ruby":["𛁠い"],"run":["鯛"]}' })).toBe('鯛')
    expect(itemGlyph({ label: 'U+306B', family: 'U+306B' })).toBe('に')
    expect(itemGlyph({ label: 'fm:abc', object: 'fm:abc', subject: 'hl-gap:1' })).toBeNull()
  })

  it('formats claim values without leaking raw JSON or internal IDs', () => {
    expect(formatClaimValue('{"at":0,"ruby":["𛁠い"],"run":["鯛"]}', t)).toBe('鯛（𛁠い）')
    expect(formatClaimValue('{"at":0,"reading":["たい"],"run":["鯛"]}', t)).toBe('鯛（たい）')
    expect(formatClaimValue('{"gloss":"herring"}', t)).toBe('herring')
    expect(formatClaimValue('{"text":"元禄十三年","start":1700}', t)).toBe('元禄十三年')
    expect(formatClaimValue('unresolved', t)).toBe('history.claim.state.unresolved')
    expect(formatClaimValue('unreadable', t)).toBe('history.claim.state.unreadable')
    expect(formatClaimValue('fm:abc123', t)).toBeNull()
  })

  it('builds readable claim details and never exposes internal IDs', () => {
    expect(claimDetail({ predicate: 'has_grapheme', object: 'U+753A', object_label: '町', subject_label: '町' }, t)).toEqual({ text: '町', asScript: true })
    expect(claimDetail({ predicate: 'has_grapheme', object: 'U+305B', object_label: 'せ', subject_label: 'セ' }, t)).toEqual({
      from: 'セ', to: 'せ', text: 'セ → せ', asScript: true,
    })
    expect(claimDetail({ predicate: 'has_form', object: 'fm:1', object_label: '旣' }, t)).toEqual({ text: '旣', asScript: true })
    expect(claimDetail({ predicate: 'has_form', object: 'fm:2', subject_label: '緫', object_label: '⿰糹怱' }, t)).toEqual({
      from: '緫', to: '⿰糹怱', text: '緫 → ⿰糹怱', asScript: true,
    })
    expect(claimDetail({ predicate: 'has_form', object: 'fm:missing', object_label: null, subject: 'ar:1' }, t)).toBeNull()
    expect(claimDetail({ predicate: 'has_form', target: '44g0034', object: 'fm:missing', object_label: null, subject: 'codh:1-3', subject_label: null }, t)).toBeNull()
    expect(claimDetail({ predicate: 'writes_word', target: '44g0034', object: 'ja/にしん/名詞', object_label: null, subject: 'ar:1', subject_label: null }, t)).toBeNull()
    expect(claimDetail({ predicate: 'has_structure', subject: 'fm:1', subject_label: '姥', object: 'st:1', object_label: '⿰女老' }, t)).toEqual({
      from: '姥', to: '⿰女老', text: '姥 → ⿰女老', asScript: true,
    })
    expect(claimDetail({ predicate: 'bears_ruby', value: '{"at":0,"ruby":["𛁠い"],"run":["鯛"]}' }, t)).toEqual({
      text: '鯛（𛁠い）', asScript: false,
    })
  })

  it('maps predicates, actions, and form decisions to localization keys', () => {
    expect(predicateLabel('has_grapheme', t)).toBe('crop.changes.claim.has_grapheme')
    expect(predicateLabel('has_form', t)).toBe('crop.changes.claim.has_form')
    expect(predicateLabel('bears_ruby', t)).toBe('history.claim.bears_ruby')
    expect(predicateLabel('date_copied', t)).toBe('history.claim.date')
    expect(actionLabel('accept', t)).toBe('crop.changes.action.accept')
    expect(formDecisionLabel('cluster', t)).toBe('history.formDecision.cluster')
    expect(formDecisionLabel('inherit', t)).toBe('forms.followCluster')
    const hasIssue = id => id === 'character'
    expect(formIssueLabel('crop', hasIssue, t)).toBe('forms.cluster.crop')
    expect(formIssueLabel('mixed', hasIssue, t)).toBe('forms.mixed')
    expect(formIssueLabel('character', hasIssue, t)).toBe('issue.character.title')
    expect(formIssueLabel('unknown', hasIssue, t)).toBeNull()
  })

  it('localizes CropChanges review rows (state, style, issue) and claims', () => {
    const hasIssue = id => ['character', 'merged', 'crop'].includes(id)
    expect(describeCropChange({ type: 'review', state: 'checked', label: '町', style: 'regular', issue: null }, hasIssue, t))
      .toBe('state.checked · 町 · style.kind.regular')
    expect(describeCropChange({ type: 'review', state: 'flagged', label: null, style: null, issue: 'character' }, hasIssue, t))
      .toBe('state.flagged · issue.character.title')
    expect(describeCropChange({ type: 'review', state: 'pending', label: null, style: 'cursive', issue: 'crop' }, hasIssue, t))
      .toBe('state.unchecked · style.kind.cursive · issue.crop.title')
    expect(describeCropChange({ type: 'review', state: 'flagged', label: null, style: null, issue: 'reading' }, hasIssue, t))
      .toBe('state.flagged · issue.character.title')
    expect(describeCropChange({ type: 'review', state: 'flagged', label: null, style: null, issue: 'unclear' }, hasIssue, t))
      .toBe('state.flagged · history.claim.state.unreadable')
    expect(describeCropChange({ type: 'review', state: 'flagged', label: null, style: null, issue: 'other' }, hasIssue, t))
      .toBe('state.flagged · issue.selected')
    expect(describeCropChange({ type: 'review', state: 'flagged', label: null, style: null, issue: 'removed' }, hasIssue, t))
      .toBe('state.flagged · pages.box.removed')
    expect(describeCropChange({ type: 'claim', kind: 'bears_ruby' }, hasIssue, t)).toBe('history.claim.bears_ruby')
    expect(describeCropChange({ type: 'action', kind: 'accept' }, hasIssue, t)).toBe('crop.changes.action.accept')
    expect(describeCropChange({ type: 'undo' }, hasIssue, t)).toBe('crop.changes.undo')
  })

  it('formats manual page-crop book title and page number without leaking raw slugs', () => {
    const tf = (key, vars) => (key === 'pages.pageNumber' ? `p. ${vars.number}` : key)
    expect(manualPageLabel({
      page: 'dainam-quac-am-tu-vi:1-561',
      document_id: 'dainam-quac-am-tu-vi:1',
      book_title: '大南國音字彙卷一',
    }, tf)).toBe('大南國音字彙卷一 · p. 561')
    expect(manualPageLabel({ page: 'codh:x:p12', document_id: 'codh:x', book_title: null }, tf)).toBe('p. 12')
    expect(manualPageLabel({ page: 'hk:a:0', document_id: 'hk:a', book_title: 'Honkoku' }, tf)).toBe('Honkoku')
    expect(manualPageLabel({ page: 'unknown-slug', document_id: null, book_title: null }, tf)).toBeNull()
  })
})
