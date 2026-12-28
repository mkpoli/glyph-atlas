import { categoryOf } from './category';
import { describe, it, expect } from 'bun:test';
import { canonical, literal, hira, single, jamoSyllable, wroteLately, markWriter } from './index';
import { unified, writtenCharacter } from './input';
import { typed } from './representation';
import { describedCard, extJCard, jamoCard, substitutionKey } from './routes/character';
import { dealable, validBatch, validRound } from './routes/review';
import { ROUND_MAX } from './rounds';
import { held } from './held';
import { componentTerm, rankMatches } from './components';

describe('historical character identities', () => {
  it('keeps supplementary characters intact', () => {
    expect(literal('U+2A708')).toBe('𪜈');
    expect(single('𪜈')).toBe(true);
    expect(single('トモ')).toBe(false);
  });
  it('treats old Hangul jamo syllables as one character', () => {
    expect(literal('U+1112-U+119E')).toBe('ᄒᆞ');
    expect(single('ᄒᆞ')).toBe(true);
    expect(single('ᄃᆞᆯ')).toBe(true);
    expect(single('가')).toBe(true);
    expect(single('𛂞゙')).toBe(true);
    expect(single('가나')).toBe(false);
  });
  it('normalizes combining kana without rewriting written forms', () => {
    expect(literal('か\u3099')).toBe('が');
    expect(hira('トモ')).toBe('とも');
    expect(literal('假')).toBe('假');
    expect(literal('仮')).toBe('仮');
    expect(literal('〳')).toBe('〱');
    expect(literal('U+3035')).toBe('〱');
    expect(literal('〴〵')).toBe('〲');
    expect(literal('むら〳〵')).toBe('むら〱');
  });
  it('canonicalizes idempotency payloads independently of object key order', () => {
    expect(canonical({ id:'one', answers:[{ issue:'merged', correction:'トモ' }] }))
      .toBe(canonical({ answers:[{ correction:'トモ', issue:'merged' }], id:'one' }));
    expect(canonical({ character:'ム' })).not.toBe(canonical({ character:'厶' }));
  });
});

it('a compatibility ideograph stays the character it is, and a voiced kana still composes', () => {
  expect(literal('U+FA30')).toBe('侮')
  expect(literal('侮')).toBe('侮')
  expect(literal('が')).toBe('が')
})

it('a compatibility ideograph named as a crop\'s character is the unified ideograph it stands for', () => {
  // U+FA30 stands for 侮 U+4FAE; 﨑 U+FA11 is a unified ideograph of the compatibility block.
  expect(unified('U+FA30')).toBe('\u4fae')
  expect(writtenCharacter('\ufa30')).toBe('\u4fae')
  expect(writtenCharacter('\ufa11')).toBe('\ufa11')
  expect(writtenCharacter('か\u3099')).toBe('が')
  // A batch correction names the unified ideograph too.
  expect(validBatch({ character: '\ufa30', crops: [{ id: 'one' }] }).character).toBe('\u4fae')
  // A key and a form's text are kept as written.
  expect(literal('U+FA30')).toBe('\ufa30')
})

it('a character with no code point is named by its description', () => {
  expect(writtenCharacter('⿰礻密')).toBe('⿰礻密')
  // A part written by its CDP name is kept as forms store it.
  expect(writtenCharacter('⿰&CDP-8BD0;木')).toBe((typed('⿰&CDP-8BD0;木') as { value: string }).value)
  expect(writtenCharacter('⿰\uFA5E木')).toBe((typed('⿰\uFA5E木') as { value: string }).value)
  expect(validBatch({ character: '⿰礻密', crops: [{ id: 'one' }] }).character).toBe('⿰礻密')
  // One cut short, one with more after it and two characters are not one character.
  expect(writtenCharacter(' ⿰礻密 ')).toBe('⿰礻密')
  expect(writtenCharacter('⿰カ\u3099木')).toBe('⿰ガ木')
  for (const wrong of ['⿰礻', '⿰礻密規', '礻密']) expect(() => writtenCharacter(wrong)).toThrow('Choose one written character.')
})

describe('a round names flagged answers, seen crops, or both', () => {
  const hash = 'a'.repeat(64)
  it('accepts a round that only records seen crops', () => {
    expect(validRound({ seen: [{ id: 'one', image_sha256: hash }] }).seen).toHaveLength(1)
    expect(validRound({ seen: [{ id: 'one', image_sha256: hash }] }).answers).toHaveLength(0)
  })
  it('accepts a corpus glyph whose image is the long file address of its source', () => {
    const hng = 'https://raw.githubusercontent.com/chise/hng-basic-data/e2174a30844b8100c34af1c0dbe1e301f186883e/77_%E5%9B%9B%E5%88%86%E5%BE%8B%E5%8D%B7%E7%AC%AC%E5%8D%81%E5%85%AD%28%E6%AD%A3%E5%80%89%E9%99%A2%E4%BA%94%E6%9C%88%E4%B8%80%E6%97%A5%E7%B6%93%29/glyphs/BMP/0122.bmp'
    expect(hng.length).toBeGreaterThan(256)
    expect(validRound({ seen: [{ id: 'hng:1', source_revision: hash, image: hng }] }).seen).toHaveLength(1)
    expect(() => validRound({ seen: [{ id: 'hng:1', source_revision: hash, image: 'x'.repeat(2049) }] })).toThrow('crop image')
  })
  it('accepts a round of 144 crops', () => {
    expect(ROUND_MAX).toBe(144)
    const full = Array.from({ length: ROUND_MAX }, (_, i) => ({ id: `u${i}`, image_sha256: hash }))
    expect(validRound({ seen: full }).seen).toHaveLength(ROUND_MAX)
  })
  it('refuses an empty round, a crop named twice, or more than 144 crops', () => {
    expect(() => validRound({ answers: [], seen: [] })).toThrow('1–144')
    expect(() => validRound({ answers: [{ id: 'one' }], seen: [{ id: 'one', image_sha256: hash }] })).toThrow('1–144')
    const many = Array.from({ length: ROUND_MAX + 1 }, (_, i) => ({ id: `u${i}`, image_sha256: hash }))
    expect(() => validRound({ seen: many })).toThrow('1–144')
  })
  it('names a corpus glyph by its source revision', () => {
    expect(validRound({ skipped: [{ id: 'codh:1', source_revision: hash }] }).skipped).toHaveLength(1)
    expect(() => validRound({ seen: [{ id: 'codh:1', source_revision: 'nope' }] })).toThrow('image hash')
  })
  it('refuses a seen crop without an image hash, and seen crops outside a round', () => {
    expect(() => validRound({ seen: [{ id: 'one', image_sha256: 'nope' }] })).toThrow('image hash')
    expect(() => validRound({ seen: [{ id: 'one', image_sha256: hash }] }, 'one')).toThrow('Only a round')
  })
})

describe('categoryOf', () => {
  it('names a label by the script of its first character', () => {
    expect(['ア', '仮', 'ㅿ', 'ᄫ', '한', '', 'A', ''].map(categoryOf)).toEqual(['kana', 'kanji', 'hangul', 'hangul', 'hangul', 'gugyeol', 'other', 'other']);
  });
});


describe('a held value', () => {
  it('is read again only once the lag is out', async () => {
    const hold = held<number>()
    let reads = 0
    const read = async () => ++reads
    expect(await hold(read, 0, 60)).toBe(1)
    expect(await hold(read, 59_999, 60)).toBe(1)
    expect(await hold(read, 60_000, 60)).toBe(2)
    expect(await hold(read, 60_001, 0)).toBe(3)
  })
  it('shares no read still pending', async () => {
    const hold = held<number>()
    let reads = 0
    const read = async () => { await Promise.resolve(); return ++reads }
    expect(await Promise.all([hold(read, 0, 60), hold(read, 0, 60)])).toEqual([1, 2])
    expect(await hold(read, 1, 60)).toBe(2)
  })
  it('keeps the later read when an earlier one finishes after it', async () => {
    const hold = held<string>()
    let finish!: (value: string) => void
    const slow = hold(() => new Promise<string>(resolve => { finish = resolve }), 0, 60)
    expect(await hold(async () => 'new', 1, 0)).toBe('new')
    finish('old')
    expect(await slow).toBe('old')
    expect(await hold(async () => 'unread', 2, 60)).toBe('new')
  })
  it('drops a read that fails', async () => {
    const hold = held<number>()
    await expect(hold(() => Promise.reject(new Error('busy')), 0, 60)).rejects.toThrow('busy')
    expect(await hold(async () => 7, 1, 60)).toBe(7)
  })
})

describe('a writer reads the catalogue as it stands', () => {
  it('marks a browser whose write succeeded, for the lag', () => {
    expect(markWriter(Response.json({}), 60).headers.get('set-cookie')).toBe('atlas-wrote=1; Max-Age=60; Path=/; HttpOnly; Secure; SameSite=Lax')
    expect(markWriter(Response.json({}, { status: 409 }), 60).headers.get('set-cookie')).toBe(null)
    expect(markWriter(Response.json({}), 0).headers.get('set-cookie')).toBe(null)
    // A kept listing may stand a minute behind the stamps an isolate holds, so the mark lasts both.
    expect(markWriter(Response.json({}), 60, 60).headers.get('set-cookie')).toBe('atlas-wrote=1; Max-Age=120; Path=/; HttpOnly; Secure; SameSite=Lax')
  })
  it('keeps the cookies a response already sets', () => {
    const response = new Response('{}', { headers: [['set-cookie', 'session=a; Path=/']] })
    expect(markWriter(response, 60).headers.getSetCookie()).toEqual(['session=a; Path=/', 'atlas-wrote=1; Max-Age=60; Path=/; HttpOnly; Secure; SameSite=Lax'])
  })
  it('reads the mark among other cookies', () => {
    expect(wroteLately('session=a; atlas-wrote=1')).toBe(true)
    expect(wroteLately('atlas-wrote=10')).toBe(false)
    expect(wroteLately(null)).toBe(false)
  })
})

describe('a search of ideographs asks for the characters built from them', () => {
  it('reads two or more ideographs, radicals or strokes as components, counted', () => {
    expect(componentTerm('水骨')).toEqual(new Map([['水', 1], ['骨', 1]]))
    expect(componentTerm('⽔ 骨')).toEqual(new Map([['水', 1], ['骨', 1]]))
    expect(componentTerm('木木木')).toEqual(new Map([['木', 3]]))
    expect(componentTerm('⺡㇆')).toEqual(new Map([['⺡', 1], ['㇆', 1]]))
    expect(componentTerm('𽀒𽙻')).toEqual(new Map([['𽀒', 1], ['𽙻', 1]]))
  })
  it('leaves one character, kana and long terms to the other searches', () => {
    expect(componentTerm('骨')).toBe(null)
    expect(componentTerm('とも')).toBe(null)
    expect(componentTerm('水a')).toBe(null)
    expect(componentTerm('一二三四五六七八九')).toBe(null)
  })
  it('ranks top-level parts, then everyday characters, then simpler ones', () => {
    const rows = [{ code_point: 'U+80C4', tier: 0, size: 4, direct: 1 }, { code_point: 'U+2493C', tier: 2, size: 3, direct: 2 },
      { code_point: 'U+660E', tier: 0, size: 2, direct: 2 }, { code_point: 'U+3B0C', tier: 1, size: 2, direct: 2 }]
    expect(rankMatches(rows).map(r => r.code_point)).toEqual(['U+660E', 'U+3B0C', 'U+2493C', 'U+80C4'])
  })
})

describe('a character Unicode lacks, written as an ideographic description sequence', () => {
  it('is filed as kanji, and a stray description character is not', () => {
    expect(categoryOf('⿰亻胃')).toBe('kanji');
    expect(categoryOf('⿰亻⿱亠女')).toBe('kanji');
    expect(categoryOf('⿰亻')).toBe('other');
    expect(categoryOf('〾木')).toBe('kanji');
    expect(categoryOf('⿲木木')).toBe('other');
  });
  it('has a card of its own, its own grapheme', () => {
    const { data, detail } = describedCard('⿰亻胃');
    expect(data.code_point).toBe('U+2FF0 U+4EBB U+80C3');
    expect(data.grapheme.members).toEqual([{ code_point: 'U+2FF0 U+4EBB U+80C3', char: '⿰亻胃' }]);
    expect(detail.characters).toEqual([data]);
    expect(detail.visual_analysis.family).toBe('U+2FF0 U+4EBB U+80C3');
  });
  it('synthesizes a CJK Extension J card', () => {
    const { data, detail } = extJCard('𲴳');
    expect(data.code_point).toBe('U+32D33');
    expect(data.name).toBe('CJK UNIFIED IDEOGRAPH-32D33');
    expect(data.script).toBe('han');
    expect(data.kind).toBe('han');
    expect(data.age).toBe('17.0');
    expect(data.block).toBe('CJK Unified Ideographs Extension J');
    expect(data.grapheme.members).toEqual([{ code_point: 'U+32D33', char: '𲴳' }]);
    expect(detail.category).toBe('Lo');
    expect(detail.visual_analysis.family).toBe('U+32D33');
  });
  it('synthesizes an old Hangul jamo card', () => {
    const { data, detail } = jamoCard('ᄒᆞ');
    expect(data.code_point).toBe('U+1112 U+119E');
    expect(data.script).toBe('hangul');
    expect(data.kind).toBe('hangul');
    expect(data.grapheme.members).toEqual([{ code_point: 'U+1112 U+119E', char: 'ᄒᆞ' }]);
    expect(detail.category).toBe('Lo');
  });
  it('knows an old syllable by its NFC spelling and refuses one NFC would change', () => {
    expect(jamoSyllable(literal('U+1109-U+1168-U+11F0'))).toBe(true);
    expect(jamoSyllable('\u1100\u1161')).toBe(false);
    expect(jamoSyllable('가')).toBe(false);
    expect(jamoSyllable('ツ゚')).toBe(false);
  });
});

describe('derived substitutions', () => {
  it('spells a substitution as the export does, by code points rather than UTF-16 units', () => {
    expect(substitutionKey('𠬝', '反')).toEqual(['反', '𠬝']);
    expect(substitutionKey('矢', '失')).toEqual(['失', '矢']);
    expect(substitutionKey('龴', 'コ')).toEqual(['コ', '龴']);
    // U+FF1F sorts after a surrogate pair as UTF-16, before it as a code point.
    expect(substitutionKey('𠀀', '？')).toEqual(['？', '𠀀']);
    expect(substitutionKey('⿱口矢', '吴')).toEqual(['吴', '⿱口矢']);
  });
});


describe('dealing a local crop', () => {
  const box = { x: 1, y: 2, w: 3, h: 4 };
  it('withholds a box ainu-records measured almost no ink in, while the box is unchanged', () => {
    expect(dealable('local', { box, geometry: { flags: ['sparse-ink'], box } })).toBe(false);
    expect(dealable('local', { box: { ...box, h: 40 }, geometry: { flags: ['sparse-ink'], box } })).toBe(true);
    expect(dealable('local', { box, geometry: { flags: ['tall-crop', 'blank-band'], box } })).toBe(true);
    expect(dealable('local', { box, repair: { quiz: false } })).toBe(false);
  });
});
