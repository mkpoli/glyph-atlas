import { describe, expect, it } from 'bun:test'
import { blankBatches, blankBody, blankPlan, confirmationOutcome } from './corrections.js'

describe('marking crops as not a character', () => {
  const crop = { id: 'a', revision: 3, image_sha256: 'h', state: 'pending', label: '字' }
  const glyph = { id: 'b', revision: 1, origin: 'corpus', source_revision: 'r1', proxyable: true, image: 'b.png', state: 'flagged' }
  const shut = { id: 'c', revision: 1, origin: 'corpus', proxyable: false, image: 'c.png' }
  const checked = { id: 'd', revision: 2, state: 'checked', label: '字' }

  it('sends every crop not yet confirmed, unlabelled ones too, and reports the rest by reason', () => {
    const { crops, report } = blankPlan([crop, glyph, shut, checked, { id: 'e', revision: 0 }])
    expect(crops.map(item => item.id)).toEqual(['a', 'b', 'e'])
    expect(report).toEqual([{ id: 'c', reason: 'unavailable' }, { id: 'd', reason: 'checked' }])
  })

  it('sends each crop at its revision and pixels as no character, in a line correction', () => {
    const [batch] = blankBatches([crop, glyph], 50)
    expect(blankBody(batch)).toEqual({ id: batch.id, line: true, crops: [
      { id: 'a', revision: 3, issue: 'blank', image_sha256: 'h' },
      { id: 'b', revision: 1, issue: 'blank', source_revision: 'r1' },
    ] })
  })

  it('names the same crops again with the same submission, and apart from a confirmation of them', () => {
    expect(blankBatches([crop], 50)[0].id).toBe(blankBatches([crop], 50)[0].id)
    expect(blankBatches([crop, glyph, checked], 2).map(batch => batch.crops.length)).toEqual([2, 1])
  })

  it('reads the site’s answer: marked crops saved as flagged, skipped ones by their reason', () => {
    const [batch] = blankBatches([crop, glyph], 50)
    const outcome = confirmationOutcome([{ item: batch, result: { results: [{ target_id: 'a', revision: 4, state: 'flagged' }], skipped: [{ id: 'b', reason: 'changed' }] } }])
    expect([...outcome.saved]).toEqual([['a', { revision: 4, state: 'flagged' }]])
    expect(outcome.report).toEqual([{ id: 'a', reason: 'flagged' }, { id: 'b', reason: 'changed' }])
  })
})
