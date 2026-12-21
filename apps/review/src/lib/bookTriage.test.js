import { describe, expect, it } from 'bun:test'
import { decisionFromCrop, triageVerdictRequest } from './bookTriage.js'

describe('triageVerdictRequest', () => {
  const item = {
    id: 'c_abc123',
    revision: 4,
    image_sha256: 'a'.repeat(64),
    label: '東',
  }

  it('targets /atlas/characters/:id with match verdict for ok', () => {
    expect(triageVerdictRequest(item, 'ok', 'sub-1')).toEqual({
      route: '/atlas/characters/c_abc123',
      body: {
        id: 'sub-1',
        revision: 4,
        image_sha256: 'a'.repeat(64),
        verdict: 'match',
      },
    })
  })

  it('targets /atlas/characters/:id with wrong/crop and wrong/merged issues', () => {
    expect(triageVerdictRequest(item, 'crop', 'sub-2')).toEqual({
      route: '/atlas/characters/c_abc123',
      body: {
        id: 'sub-2',
        revision: 4,
        image_sha256: 'a'.repeat(64),
        verdict: 'wrong',
        issue: 'crop',
      },
    })
    expect(triageVerdictRequest(item, 'merged', 'sub-3')).toEqual({
      route: '/atlas/characters/c_abc123',
      body: {
        id: 'sub-3',
        revision: 4,
        image_sha256: 'a'.repeat(64),
        verdict: 'wrong',
        issue: 'merged',
      },
    })
  })

  it('targets /atlas/characters/:id with unsure verdict for illegible', () => {
    expect(triageVerdictRequest(item, 'illegible', 'sub-4')).toEqual({
      route: '/atlas/characters/c_abc123',
      body: {
        id: 'sub-4',
        revision: 4,
        image_sha256: 'a'.repeat(64),
        verdict: 'unsure',
      },
    })
  })

  it('includes source_revision and shown for corpus glyphs', () => {
    const corpusItem = {
      id: 'g_1',
      origin: 'corpus',
      revision: 2,
      source_revision: 'b'.repeat(64),
      written_character: '時',
    }
    expect(triageVerdictRequest(corpusItem, 'ok', 'sub-5')).toEqual({
      route: '/atlas/characters/g_1',
      body: {
        id: 'sub-5',
        revision: 2,
        source_revision: 'b'.repeat(64),
        verdict: 'match',
        shown: '時',
      },
    })
  })

  it('returns null for unknown verdict kinds', () => {
    expect(triageVerdictRequest(item, 'unknown', 'sub-6')).toBeNull()
  })
})

describe('decisionFromCrop', () => {
  it('marks ok when checked with unchanged label', () => {
    expect(decisionFromCrop({ state: 'checked', label: '時', insect_damage: false, damage_revision: 0 }, '時')).toEqual({
      verdict: 'ok',
      label: undefined,
      damaged: false,
      damageRevision: 0,
    })
  })

  it('marks label change when checked with a new written character', () => {
    expect(decisionFromCrop({ state: 'checked', label: '時', written_character: '待', insect_damage: false, damage_revision: 0 }, '時')).toEqual({
      verdict: 'label',
      label: '待',
      damaged: false,
      damageRevision: 0,
    })
  })

  it('maps flagged issues to triage tile verdicts', () => {
    expect(decisionFromCrop({ state: 'flagged', issue: 'crop' }, '時')?.verdict).toBe('crop')
    expect(decisionFromCrop({ state: 'flagged', issue: 'merged' }, '時')?.verdict).toBe('merged')
    expect(decisionFromCrop({ state: 'flagged', issue: 'unclear' }, '時')?.verdict).toBe('illegible')
    expect(decisionFromCrop({ state: 'flagged', issue: null }, '時')?.verdict).toBe('illegible')
  })

  it('tracks insect damage updates on changed callbacks without clobbering existing verdicts', () => {
    expect(decisionFromCrop({ insect_damage: true, damage_revision: 2 }, '時', null, 'changed')).toEqual({
      verdict: 'damaged',
      damaged: true,
      damageRevision: 2,
    })
    expect(decisionFromCrop({ insect_damage: false, damage_revision: 3 }, '時', { verdict: 'damaged', damaged: true, damageRevision: 2 }, 'changed')).toBeNull()
    expect(decisionFromCrop({ insect_damage: true, damage_revision: 2 }, '時', { verdict: 'ok' }, 'changed')).toEqual({
      verdict: 'ok',
      damaged: true,
      damageRevision: 2,
    })
  })
})
