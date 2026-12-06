import { test } from 'node:test'
import assert from 'node:assert/strict'
import { isReviewedItem, nextInspectIndex } from '../src/lib/inspectQueue.js'

test('isReviewedItem recognises checked, flagged, hard, and verified repair items', () => {
  assert.equal(isReviewedItem({ id: '1', state: 'pending' }), false)
  assert.equal(isReviewedItem({ id: '2', state: 'seen' }), false)
  assert.equal(isReviewedItem({ id: '3', state: 'checked' }), true)
  assert.equal(isReviewedItem({ id: '4', state: 'flagged' }), true)
  assert.equal(isReviewedItem({ id: '5', state: 'hard' }), true)
  assert.equal(isReviewedItem({ id: '6', state: 'pending', repair: { verified: true } }), true)
})

test('nextInspectIndex steps by one by default and skips reviewed items when enabled', () => {
  const queue = [
    { id: 'a', state: 'pending' },
    { id: 'b', state: 'checked' },
    { id: 'c', state: 'flagged' },
    { id: 'd', state: 'pending' },
    { id: 'e', state: 'hard' },
  ]
  assert.equal(nextInspectIndex(queue, 0, { skipReviewed: false }), 1)
  assert.equal(nextInspectIndex(queue, 0, { skipReviewed: true }), 3)
  assert.equal(nextInspectIndex(queue, 3, { skipReviewed: true }), -1)
  assert.equal(nextInspectIndex(queue, 4, { skipReviewed: false }), -1)
  assert.equal(nextInspectIndex(queue, 0, { skipReviewed: true, isReviewed: item => item.id !== 'e' }), 4)
})
