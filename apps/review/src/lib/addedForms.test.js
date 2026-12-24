import { expect, test } from 'bun:test'
import { ownFamily } from './idsForms.js'
import { indexAdded } from './addedForms.js'

test('an added form is tagged under its component and lists the component as a way back', () => {
  const of = indexAdded([{ base: '壬', form: '⿱丿土', mine: true }, { base: '壬', form: '王' }])
  expect(ownFamily('壬', { entries: [{ char: '王', entry: '1', unifiable: true }], added: of.get('壬') }).forms)
    .toEqual([{ id: '壬', text: '壬' }, { id: '王', text: '王', tag: 'UCV 1' }, { id: '⿱丿土', text: '⿱丿土', added: true }])
  expect(ownFamily('⿱丿土', { added: of.get('⿱丿土') }).forms.map(form => [form.text, form.added])).toEqual([['⿱丿土', undefined], ['壬', undefined], ['王', true]])
})
