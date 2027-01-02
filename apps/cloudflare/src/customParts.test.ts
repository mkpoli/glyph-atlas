import { describe, expect, it } from 'bun:test';
import { customPart, drawnWith, spelt, unknownParts } from './customParts';

describe('parts no code point names', () => {
  it('names one identifier by every spelling', () => {
    expect(customPart('{88}')).toBe('X-00087');
    expect(customPart('&X-00087;')).toBe('X-00087');
    expect(customPart('{73}')).toBe('X-00072');
    expect(customPart('&CDP-8BD0;')).toBe('X-00007');
    expect(customPart('{999}')).toBeNull();
    expect(customPart('&X-99999;')).toBeNull();
  });
  it('answers a retired identifier with the one it went into', () => {
    expect(customPart('&X-01653;')).toBe('X-00026');
    expect(customPart('&X-01612;')).toBeNull();
  });
  it('writes every such part as its identifier', () => {
    expect(spelt('⿱{88}龴')).toBe('⿱&X-00087;龴');
    expect(spelt('⿰&CDP-8BD0;寸')).toBe('⿰&X-00007;寸');
    expect(spelt('⿱&X-01653;一')).toBe('⿱&X-00026;一');
    expect(spelt('⿱{999}一')).toBe('⿱{999}一');
    expect(unknownParts('⿱{999}{88}')).toEqual(['{999}']);
  });
  it('writes a description in encoded characters where every part has a drawing', () => {
    expect(drawnWith('⿱&X-00087;龴')).toBe('⿱⿵𠆢一龴');
    expect(drawnWith('令')).toBe('令');
    expect(drawnWith('⿰{5}又')).toBeNull();
    expect(drawnWith('&X-01548;')).toBe('⿰⺀⺀');
    expect(drawnWith('&CDP-8C78;')).toBe('コ');
    expect(unknownParts('{１２}')).toEqual([]);
  });
  it('knows the glyph references of the IRG UCV forms', () => {
    expect(customPart('&GW-u7cf8-g;')).toBe('GW-u7cf8-g');
    expect(customPart('&GW-twedu-a04683-023;')).toBe('GW-twedu-a04683-023');
    expect(spelt('⿰&GW-u7cf8-g;柬')).toBe('⿰&GW-u7cf8-g;柬');
    expect(unknownParts('⿰&GW-u7cf8-g;柬')).toEqual([]);
  });
});

describe('the one spelling', () => {
  it('writes a part of a description that draws one named part as that part', () => {
    expect(spelt('⿱⿵𠆢一龴')).toBe('⿱&X-00087;龴');
    expect(spelt('⿵𠆢一')).toBe('⿵𠆢一');
    expect(spelt('⿱⿴𠀃三八')).toBe('⿱⿴𠀃三八');
    expect(spelt('⿱⿻日乚一')).toBe('⿱⿻日乚一');
  });
  it('writes a part known only as a description as it', () => {
    expect(spelt('⿱&X-01542;一')).toBe('⿱⿰&X-01485;&X-01481;一');
    expect(spelt('⿱⿰#(㇇◝◞)#(◟◜◟◜-一)一')).toBe('⿱⿰&X-01485;&X-01481;一');
    expect(spelt('⿱&X-01788;一')).toBe('⿱&X-00001;一');
    expect(spelt('⿱⿹⿺㇉一灬一')).toBe('⿱&X-00001;一');
  });
  it('spells two descriptions of one character alike, and leaves an unsettled pair', () => {
    for (const [source, kept] of [['⿱日⿰月月', '⿱日朋'], ['⿰日⿱而火', '⿰日䎡'], ['⿰⿱⿱一巛⿸厂二欠', '⿰⿳一巛⿸厂二欠'], ['⿱艹⿱歮糸', '⿱蕋糸']]) {
      expect(spelt(source)).toBe(kept);
      expect(spelt(kept)).toBe(kept);
    }
    for (const text of ['⿰氵⿱厽尒', '⿰金⿱厽尒', '⿰氵⿳亡罒⿰羘几', '⿱艹夻', '⿱雨⿱田八', '⿱而火']) expect(spelt(text)).toBe(text);
  });
});
