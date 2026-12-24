import assert from 'node:assert/strict'
import { ownFamily } from '../src/lib/idsForms.js'

const texts = family => family?.forms.map(form => form.text) ?? null
const other = '扇\u{E0101}'
assert.equal(ownFamily('木'), null, 'a component with no form but itself has none to choose')
assert.equal(ownFamily('木', { sequences: [{ char: '木' }], figures: [{ char: '木' }] }), null)

const fan = ownFamily('扇', { sequences: [{ char: '扇' }, { char: other }], figures: [{ char: other, mj: 'MJ000001' }] })
assert.deepEqual(texts(fan), ['扇', other], 'the bare character comes first and a figure is listed once')
assert.equal(fan.forms[1].mj, 'MJ000001')

const door = ownFamily('戸', { entries: [{ char: '戶', entry: '7', unifiable: true }, { char: '尸', entry: '900', unifiable: false }], frame: [{ to: '户', entry: '7' }, { to: '戶', entry: '7' }] })
assert.deepEqual(texts(door), ['戸', '戶', '尸', '户'])
assert.deepEqual(door.forms.map(form => form.tag), [undefined, 'UCV 7', 'NUCV 900', 'UCV 7'])

const families = [{ forms: [{ text: '戸' }, { text: '戶' }] }]
assert.equal(ownFamily('戸', { families, entries: [{ char: '戶', entry: '7', unifiable: true }] }), null, 'a form a family beside it offers is not repeated')
const grass = '艹\u{E0102}'
assert.deepEqual(texts(ownFamily('艹', { written: grass, families: [{ forms: [{ text: grass }] }] })), ['艹'], 'a part in one of its forms can go back to the plain character')
console.log('PASS ids-forms')
