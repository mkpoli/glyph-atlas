import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { createUcvIndex, partChoices, ucvComponentForms } from '../src/lib/idsUcv.js'
import { coveredEntries, chooseVariation, hasReviewedForms, placeAt, variationFamiliesOfPart, variationOutline, WALK_FORMS, walkRadical } from '../src/lib/idsVariations.js'
import { isComponent, isDescription, parse, write } from '../src/lib/ids.js'
import { ownFamily, walkFamily } from '../src/lib/idsForms.js'

const ucvData = JSON.parse(readFileSync(new URL('../static/palette/ucv.json', import.meta.url), 'utf8'))
const ucv = createUcvIndex(ucvData)

// 1. 扇 (⿸户羽): UCV 7 exposes 戶 and 戸 for 户 (and vice versa).
const huForms = ucvComponentForms('户', ucv)
assert.deepEqual(huForms.map(f => f.char), ['戶', '戸'], '户 should offer 戶 and 戸 via UCV 7')
assert.equal(huForms[0].entry, '7')
assert.equal(huForms[0].unifiable, true)

// 2. 礻 and 衤 3-form dot / vertical / bar switch (丶 / 丨 / 一).
{
  const tree = parse('⿰礻申', { open: true }).tree
  const families = variationFamiliesOfPart(tree)
  const shi = families.find(f => f.id === 'shi/top@0')
  assert.ok(shi, '⿰礻申 should expose shi/top@0 family')
  assert.deepEqual(shi.forms.map(f => f.id), ['dot', 'vertical', 'bar'])
  assert.equal(write(chooseVariation(tree, shi, 'dot')), '⿰&VR-793B-01;申')
  assert.equal(write(chooseVariation(tree, shi, 'vertical')), '⿰&VR-793B-03;申')
  assert.equal(write(chooseVariation(tree, shi, 'bar')), '⿰&VR-793B-02;申')
  assert.ok(isDescription('⿰&VR-793B-01;申'))
  assert.ok(isDescription('⿰&VR-793B-03;申'))
  assert.ok(isDescription('⿰&VR-793B-02;申'))
  assert.ok(variationOutline('&VR-793B-01;'))
  assert.ok(hasReviewedForms('⿰礻申'))
}
{
  const tree = parse('⿰衤由', { open: true }).tree
  const families = variationFamiliesOfPart(tree)
  const yi = families.find(f => f.id === 'yi/top@0')
  assert.ok(yi, '⿰衤由 should expose yi/top@0 family')
  assert.deepEqual(yi.forms.map(f => f.id), ['dot', 'vertical', 'bar'])
  assert.equal(write(chooseVariation(tree, yi, 'dot')), '⿰&VR-8864-01;由')
  assert.equal(write(chooseVariation(tree, yi, 'vertical')), '⿰&VR-8864-03;由')
  assert.equal(write(chooseVariation(tree, yi, 'bar')), '⿰&VR-8864-02;由')
  assert.ok(isDescription('⿰&VR-8864-03;由'))
  assert.ok(variationOutline('&VR-8864-02;'))
}

// 3. 幺 includes all 4 han-compose forms (&VR-5E7A-04;) + 么 (u4e48).
{
  const families = variationFamiliesOfPart('幺')
  const yao = families.find(f => f.occurrence?.kind === 'yao')
  assert.ok(yao)
  assert.ok(yao.forms.some(f => f.text === '&VR-5E7A-04;'), 'yao should include folded-returning &VR-5E7A-04;')
  assert.ok(yao.forms.some(f => f.id === 'u4e48' && f.text === '么'), 'yao should include 么')
  assert.ok(isComponent('&VR-5E7A-04;'))
  assert.equal(write(chooseVariation('幺', yao, 'u4e48')), '么')
}

// 4. 糸 bottom (UCV 46) and standalone 小/𡭔 hook switch.
{
  const families = variationFamiliesOfPart('糸')
  const silk = families.find(f => f.occurrence?.kind === 'silk')
  assert.ok(silk, '糸 should expose silk bottom family')
  assert.equal(families.some(f => f.occurrence?.kind === 'xiao'), false, 'xiao should not duplicate inside silk')
  const straight = chooseVariation('糸', silk, 'straight')
  assert.ok(write(straight).includes('&VR-7CF9-02;'))
  assert.ok(isDescription(write(straight)))
}
{
  const families = variationFamiliesOfPart('小')
  const xiao = families.find(f => f.occurrence?.kind === 'xiao')
  assert.ok(xiao, 'standalone 小 should expose xiao/hook family')
  assert.equal(write(chooseVariation('小', xiao, 'straight')), '𡭔')
}

// 5. 巳/己/已/㔾 (VR/5DF1, UCV 120).
{
  const families = variationFamiliesOfPart('巳')
  const si = families.find(f => f.occurrence?.kind === 'si')
  assert.ok(si, '巳 should expose si family')
  assert.deepEqual(si.forms.map(f => f.text), ['巳', '己', '已', '㔾'])
  assert.equal(write(chooseVariation('巳', si, 'ji')), '己')
}

// 6. 者/者 (UCV 241), including host expansion (都).
{
  const families = variationFamiliesOfPart('都')
  const zhe = families.find(f => f.occurrence?.kind === 'zhe')
  assert.ok(zhe, '都 should expose zhe/dot family')
  assert.equal(write(chooseVariation('都', zhe, 'dotted')), '⿰者\u{E0101}阝')
}

// 7. Grass head (艹/⺿/⻀, UCV 152) at any depth.
{
  const tree = parse('⿱艹化', { open: true }).tree
  const grass = variationFamiliesOfPart(tree).find(f => f.occurrence?.kind === 'grass')
  assert.ok(grass, '⿱艹化 should expose grass/head@0 family')
  assert.equal(write(chooseVariation(tree, grass, 'split')), '⿱艹\u{E0102}化')
}

// 8. Positional plain-character family (𥫗/竹 on top).
{
  const tree = parse('⿱竹天', { open: true }).tree
  assert.equal(placeAt(tree, [0]), 'top')
  const pos = variationFamiliesOfPart('竹', { place: 'top' }).find(f => f.id === 'position/top/竹')
  assert.ok(pos, '竹 on top should expose positional family with 𥫗')
  assert.equal(write(chooseVariation('竹', pos, '𥫗')), '𥫗')
}

// 9. Crossed shape family (㐅/乂/X/ㄨ/メ).
{
  const crossed = variationFamiliesOfPart('㐅').find(f => f.id === 'crossed/㐅')
  assert.ok(crossed, '㐅 should expose crossed family')
  assert.equal(write(chooseVariation('㐅', crossed, '乂')), '乂')
}

// 10. Frame-specific UCV part choices (里 ↔ &X-00067; above 灬).
{
  const tree = parse('⿱里灬', { open: true }).tree
  const choices = partChoices(tree, [0], null)
  assert.ok(choices.some(c => c.to === '&X-00067;'), '里 above 灬 should offer &X-00067;')
}

// A shape no character has is offered by its GlyphWiki name, and offers its character back.
assert.ok(ucvComponentForms('壬', ucv).some(form => form.char === '&GW-u58ec-t;'))
assert.ok(ucvComponentForms('&GW-u58ec-t;', ucv).some(form => form.char === '壬'))
assert.ok(ucvComponentForms('&GW-u820c-t;', ucv).some(form => form.char === '舌'))
// One registered as a variation sequence is offered as that sequence.
assert.ok(ucvComponentForms('工', ucv).some(form => form.char === '工\u{E0101}' && form.entry === '408'))
// A fragment without a spelling of its own is left out.
assert.ok(ucvComponentForms('罙', ucv).every(form => !form.char.startsWith('&GW-u2594d')))

// Each form of 夂 and 巳 names the UCV entries that list it.
{
  const { entries } = ucvData
  const bare = text => text.replace(/[\uFE00-\uFE0F\u{E0100}-\u{E01EF}]/gu, '')
  for (const [part, kind] of [['攵', 'sui'], ['巳', 'si']]) {
    const family = variationFamiliesOfPart(part).find(item => item.occurrence?.kind === kind)
    const covered = coveredEntries([family])
    for (const form of family.forms.filter(item => !item.text.startsWith('&'))) {
      const listing = entries.filter(entry => covered.has(entry.id) && entry.forms.some(item => item.text && bare(item.text) === form.text)).map(entry => entry.id)
      assert.deepEqual((form.ucv ?? '').split(', ').filter(Boolean).sort(), listing.sort(), `UCV entries of ${form.text}`)
    }
  }
}
// 夂/夊/攵/文/攴 (VR/5902, UCV 92) and the stem of 告 (UCV 70), also inside a character.
for (const [text, kind, form, expected] of [['⿰方攵', 'sui', 'sui-hooked', '⿰方&VR-5902-02;'], ['⿰氵告', 'gao', 'gap', '⿰氵&VR-544A-02;'], ['造', 'gao', 'joined', '⿺辶&VR-544A-03;']]) {
  const tree = parse(text, { open: true }).tree
  const family = variationFamiliesOfPart(tree).find(item => item.occurrence?.kind === kind)
  assert.equal(write(chooseVariation(tree, family, form)), expected)
  assert.ok(isDescription(expected), expected)
}
console.log('PASS ids-variations')

// The walking radical in any of its forms opens one list: one dot, two dots, bent.
{
  for (const walked of ['辶', '⻌', '⻍', '⻎', '辶\u{E0101}', '辶\uFE00', '\uFA66', '&GW-u8fb6-t;']) {
    assert.equal(walkRadical(walked), '辶', walked)
    assert.ok(!variationFamiliesOfPart(walked).length, walked)
  }
  for (const other of ['廴', '⿺辶首', '造', null]) assert.equal(walkRadical(other), '')
  const list = written => walkFamily(ownFamily('辶', { written, sequences: [{ char: '辶\u{E0101}' }], added: [{ char: '⿺乚首', base: '辶' }],
    entries: ['⻌', '⻎', '&GW-u8fb6-t;'].map(char => ({ char, entry: '245', unifiable: true })) }))
  // Each form once, without 辶 itself, and with what readers added.
  for (const written of ['辶', '⻌', '⻍']) assert.deepEqual(list(written).forms.map(form => [form.text, form.tag]), [['⻌', undefined], ['⻍', undefined], ['⻎', undefined], ['⿺乚首', undefined]])
  assert.equal(list('⻍').reset, '辶')
  assert.deepEqual(walkFamily(null).forms.map(form => form.text), WALK_FORMS)
  // The full form of the left radical keeps the choices of the part beside it.
  const beside = left => partChoices(parse(`⿰${left}⿱今云`, { open: true }).tree, [1]).map(choice => choice.to)
  assert.deepEqual(beside('阜'), beside('阝'))
  assert.ok(beside('阜').length)
  // So do the forms of 辶, which open as themselves.
  const within = walk => partChoices(parse(`⿺${walk}手`, { open: true }).tree, [1]).map(choice => choice.to)
  assert.ok(within('辶').length)
  for (const walk of ['⻌', '⻍']) { assert.deepEqual(within(walk), within('辶')); assert.ok(hasReviewedForms(walk)) }
}

// 忄 and the left 阝 offer their full forms, as 氵 does; the right 阝 is 邑.
{
  const forms = (part, place) => variationFamiliesOfPart(part, { place }).flatMap(f => f.forms.map(form => form.text))
  assert.deepEqual(forms('忄', 'left'), ['忄', '心'])
  assert.deepEqual(forms('阝', 'left'), ['阝', '阜'])
  assert.deepEqual(forms('阝', 'right'), ['阝', '邑'])
}
