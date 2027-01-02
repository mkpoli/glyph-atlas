import { describe, expect, it } from 'bun:test';
import { charactersOfDescription, encodedOfDescription, structureOfCharacter, structureOfDescription } from './structureCanon';
import { structureId } from './structureId';

const SOURCE = { scheme: 'babelstone-ids', version: '2025-06-27', policy: 'structure-v1' };

describe('deriving a structure from a written description', () => {
  it('reads components, radicals, named parts and the character a description spells as the review service does', async () => {
    // tests/test_structures.py and tests/test_claim_structure.py hold the same values.
    expect(await structureOfDescription('⿰户今', SOURCE)).toEqual({
      id: 'st:f933964681dafe68e6f488af9d54363a', label: '⿰戶今' });
    expect(await structureOfDescription('⿱⿰亻匕木', SOURCE)).toEqual({
      id: await structureId('⿱化木', SOURCE.scheme, SOURCE.policy), label: '⿱化木' });
    expect(await structureOfDescription('⿱自大', SOURCE)).toEqual({
      id: 'st:24288acb255547d3981d87f91985a6bf', label: '⿱自犬' });
    expect(await structureOfDescription('⿰氵骨', SOURCE)).toEqual({
      id: 'st:76da637d51dd3fa8c2692cfa10742c81', label: '⿰水骨' });
    expect(await structureOfDescription('⿰亻？', SOURCE)).toEqual({
      id: await structureId('⿰人？', SOURCE.scheme, SOURCE.policy), label: '⿰人？' });
    expect(await structureOfDescription('⿰葛\u{E0100}木', SOURCE)).toEqual(
      await structureOfDescription('⿰葛木', SOURCE));
  });

  it('keeps a stroke chain whole, wherever it stands', async () => {
    // tests/test_structures.py holds the same labels.
    for (const text of ['#(-◟-◞◜◝-◟-◞)', '⿰木#(HS一)', '⿰木#(㇀x1丿)', '⿰#(HS一)木']) {
      expect(await structureOfDescription(text, SOURCE)).toEqual({ id: await structureId(text, SOURCE.scheme, SOURCE.policy), label: text });
    }
    expect(await structureOfDescription('⿰木#(-丨𠃍-一z)', SOURCE)).toEqual(await structureOfDescription('⿰木口', SOURCE));
    expect((await structureOfDescription('⿱⿰力乚#(-◟-◞◜◝-◟-◞)', SOURCE))?.label).toBe('⿱劜#(-◟-◞◜◝-◟-◞)');
  });

  it('names no structure for an approximate or malformed description, or tables of another source', async () => {
    expect(await structureOfDescription('〾⿰山夆', SOURCE)).toBeNull();
    expect(await structureOfDescription('㇯鸟丶', SOURCE)).toBeNull();
    expect(await structureOfDescription('⿰山', SOURCE)).toBeNull();
    expect(await structureOfDescription('峰', SOURCE)).toBeNull();
    expect(await structureOfDescription('⿰山今', { ...SOURCE, policy: 'structure-v0' })).toBeNull();
    expect(await structureOfDescription('⿰山今', { ...SOURCE, version: '2026-01-01' })).toBeNull();
  });

  it('reads an IDS, its expanded name and its regional component shape as one structure', async () => {
    const one = { id: await structureId('⿰目墨', SOURCE.scheme, SOURCE.policy), label: '⿰目墨' };
    expect(await structureOfDescription('⿰目墨', SOURCE)).toEqual(one);
    expect(await structureOfDescription('⿰目⿱黑土', SOURCE)).toEqual(one);
    expect(await structureOfDescription('⿰目⿱黒土', SOURCE)).toEqual(one);
  });

  it('reads a custom-part identifier as the BabelStone number the canonical tables use', async () => {
    expect(await structureOfDescription('⿰&X-00018;卩', SOURCE)).toEqual({
      id: await structureId('⿰{18}卩', SOURCE.scheme, SOURCE.policy), label: '⿰{18}卩' });
    expect(await structureOfDescription('⿹&X-00047;山', SOURCE)).toEqual({
      id: await structureId('⿹{47}山', SOURCE.scheme, SOURCE.policy), label: '⿹{47}山' });
    // The named part joins the character whose own structure the tables spell differently.
    expect(await structureOfDescription('⿰&X-00018;鳥', SOURCE)).toEqual({
      id: await structureId('⿰皀鳥', SOURCE.scheme, SOURCE.policy), label: '⿰皀鳥' });
  });

  it('canonicalizes exact primary IDS spellings to their encoded character while keeping regional shapes separate', async () => {
    expect(await encodedOfDescription('⿰目墨')).toBe('䁼');
    expect(await encodedOfDescription('⿰目⿱黑土')).toBe('䁼');
    expect(await encodedOfDescription('⿰目⿱黒土')).toBeNull();
    expect(await encodedOfDescription('⿱黑土')).toBeNull();
    expect(await encodedOfDescription('⿱黒土')).toBeNull();
    expect(await encodedOfDescription('⿰&X-00018;卩')).toBe('即');
    expect(await encodedOfDescription('⿺辶\u{E0101}禺\u{E0101}')).toBeNull();
  });

  it('names the character whose description groups the same parts otherwise along one axis', async () => {
    // tests/test_claim_structure.py holds the same values.
    for (const ids of ['⿱策貝', '⿳𥫗朿貝', '⿱⿱𥫗朿貝', '⿱𥫗⿱朿貝', '⿱𥫗𧵩']) {
      expect(await encodedOfDescription(ids)).toBe('𥴹');
      expect(await charactersOfDescription(ids)).toEqual(['𥴹']);
    }
    expect(await encodedOfDescription('⿲𥫗朿貝')).toBeNull();
    expect(await encodedOfDescription('⿳朿𥫗貝')).toBeNull();
    expect(await charactersOfDescription('⿱黑土')).toEqual(['墨']);
    const started = performance.now();
    expect(await charactersOfDescription('⿱穴⿰林'.repeat(40) + '⿻木金')).toEqual([]);
    expect(performance.now() - started).toBeLessThan(2000);
  });

  it('derives structures for supplemental Extension J and Small Seal characters from the bundled canon', async () => {
    expect(await structureOfCharacter('\u{33053}', SOURCE)).toEqual({
      id: await structureId('⿸𬼀見', SOURCE.scheme, SOURCE.policy), label: '⿸𬼀見' });
    expect(await structureOfCharacter('\u{33059}', SOURCE)).toEqual({
      id: await structureId('⿰雐見', SOURCE.scheme, SOURCE.policy), label: '⿰雐見' });
    expect(await structureOfCharacter('\u{3E8BD}', SOURCE)).toEqual({
      id: await structureId('⿰雚見', SOURCE.scheme, SOURCE.policy), label: '⿰雚見' });
    expect(await structureOfCharacter('\u{3E8BE}', SOURCE)).toBeNull();
  });
});
