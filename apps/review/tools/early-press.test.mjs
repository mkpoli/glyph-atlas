import { expect, test } from 'bun:test'
import { makeEarlyPress } from '../src/lib/earlyPress.js'

const button = more => ({ isConnected: true, disabled: false, pressed: 0, click() { this.pressed++ }, ...more })

test('a kept press is made once', () => {
  const from = { __earlyPress: button() }, pressed = from.__earlyPress
  makeEarlyPress(from)
  makeEarlyPress(from)
  expect(pressed.pressed).toBe(1)
})

test('a button gone or disabled by then is left alone, and so is no press', () => {
  for (const more of [{ isConnected: false }, { disabled: true }]) {
    const from = { __earlyPress: button(more) }, pressed = from.__earlyPress
    makeEarlyPress(from)
    expect(pressed.pressed).toBe(0)
  }
  expect(() => makeEarlyPress({})).not.toThrow()
})
